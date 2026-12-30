# zones/lava-reef/world/world.py
# render both passes from the live sensor maps and scroll the caverns behind them

from bisect import bisect_left
import json
import math
from pathlib import Path

from engine.core.acts import for_act
from engine.core.blocks import L, V, call, clipping, declare, floor, list_, procedure, receive, repeat, until, when
from engine.core.fence import stamper
from engine.core.tables import read_table
from engine.player.tiles import read_collision_data
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.lava_reef.manifest import manifest

ROOT = Path(__file__).resolve().parents[3] / manifest['decoded']
# LRZ1_BackgroundInit / LRZ1_ScreenEvent, indexed in the original 128px layout
CUTS = {
    'knuckles': {(1, 4): 0xF6},
    'west': {(16, 10): 0x9C},
    'east': {(14, 29): 0x44, (14, 30): 0, (14, 31): 0x4A,
             (15, 29): 0x3E, (15, 30): 0, (15, 31): 0x4B},
}
# LRZ3_ScreenEvent removes the crust under the chase, then word_790D0's missile impacts
FLOOR = {(9, i): 0x16 - i % 2 for i in range(5)}
TARGETS = read_table('zones/lava-reef/assets/tables/world-world.json', 'TARGETS', tuple, 4)
# AIZ2_SOZ1_LRZ3_FGDeformDelta: 32-scanline repeating heat-haze table read by sub_59DDE
DEFORM_DELTA = read_table('zones/lava-reef/assets/tables/world-world.json', 'DEFORM_DELTA', list, 32)
BLASTS = {x: {(9, (x - 64) // 128 + i): 0x17 for i in range(2)} for x in TARGETS}
IMPACTS = {cell: chunk for pair in BLASTS.values() for cell, chunk in pair.items()}
CHANGES = {1: {cell: chunk for patch in CUTS.values() for cell, chunk in patch.items()},
           2: {}, 3: {**FLOOR, **IMPACTS}}


def lava_offset(x):
    # loc_59FDC steps HScroll_table+$100 by current/256 every two pixels from i=175 (right) or i=16 (left)
    return floor(V.lrz_current * (175 - 159 * (V.lrz_current < 0) - floor((x - 0x9E0) / 2)) / 256)


def lava_surface(x):
    # sub_79F30 and loc_79B22 sample HScroll_table+$100 against base $612
    return V.lrz_lava + lava_offset(x)


def lava_top(x):
    # Obj_59FC4 (loc_5A062) and sub_59DBC place the solid lava top and strip two pixels above $612
    return V.lrz_lava + 2 + lava_offset(x)


def collision_data(act):
    return read_collision_data(decoded=manifest['decoded'], code='LRZ', act=act)


def details(act):
    layout = json.loads((ROOT / f'act{act}/layout.json').read_bytes())
    return {'background': layout['background']['rows']}


def patch(act, cells):
    stride = manifest['acts'][str(act)]['widthChunks']
    return [*[L[f'act{act}_layout'].replace(y * stride + x + 1, chunk) for (y, x), chunk in cells.items()],
            V.lrz_revision.change(1)]


def restore(act, data):
    width = data['widthChunks']
    cells = {cell: data['layout'][cell[0] * width + cell[1]] for cell in CHANGES[act]}
    result = patch(act, cells)
    if act == 1:
        result.extend(when(V[f'lrz_{key}'].eq(1), patch(act, changes)) for key, changes in CUTS.items())
    if act == 3:
        result.append(when(V.lrz_hot.eq(1), [*patch(act, FLOOR), *patch(act, IMPACTS)]))
    return result


def _deform_runs(table):
    period = len(table)
    runs = []
    for i in range(period):
        val, length = table[i], 1
        while length < period and table[(i + length) % period] == val:
            length += 1
        runs.append(length)
    return runs


def _cooling_meta(section):
    cooling = section.get('animations', {}).get('cooling')
    variants = section.get('cellTable', {}).get('variants', ())
    if cooling and len(variants) > len(cooling['shades']) and variants[0] == 'cool' and variants[1] == 'hot':
        return cooling
    return None


def _lava_meta(section):
    # a catalog from before the shaded cells keeps the still first shade
    if 'lava-1' in section['cellTable']['variants']:
        return section['animations']['lava']
    return None


def _lava_cycle(section):
    # AnPal_LRZ3 runs before the fire too, so the list holds a row for each palette, cool then hot
    variants, lava = section['cellTable']['variants'], section['animations']['lava']
    return [variants.index(f'{label}-{shade}') if shade else first
            for first, label in ((0, 'cool-lava'), (1, 'lava')) for shade in lava['order']]


def _lava_step(lava):
    # reduced flash holds the first shade; lrz_pal_ticks <= 0 covers the 22-tick Palette_fade_timer
    count = len(lava['order'])
    return (V.lrz_pal_ticks > 0) * (floor((V.lrz_pal_ticks - 1) / lava['ticksPerStep']) % count) * ~V.opt_flash


def _lava_variant(lava):
    if lava is None:
        return V.lrz_hot
    count = len(lava['order'])
    return L.lrz3_lava_cycle[_lava_step(lava) + V.lrz_hot * count + 1]


def _cooling_bounds(cooling):
    order = cooling['order']
    final_shade = order[-1]
    final_slot = order.index(final_shade)
    pulse_end = max(i for i, shade in enumerate(order) if shade == 0) + 1
    return cooling['ticksPerStep'], final_slot, pulse_end, final_shade


def _select_variant(act, dst, step_var, cooling, lava=None):
    if act == 2:
        return [dst.set(0)]
    if cooling is None:
        return [dst.set(V.lrz_hot)]
    step_ticks, final_slot, pulse_end, final_shade = _cooling_bounds(cooling)
    lookup = [
        when(step_var < 0, [step_var.set(0)]),
        when(step_var < final_slot, [
            when(V.opt_flash & (step_var < pulse_end), [dst.set(1)], else_=[
                dst.set(L.lrz_cool_order[step_var + 1] + 1),
            ]),
        ], else_=[dst.set(final_shade + 1)]),
    ]
    if act == 1:
        return [when(V.lrz_hot.eq(1), [dst.set(1)], else_=[
            when(V.lrz_phase > 1, [step_var.set(floor(V.lrz_ticks / step_ticks)), *lookup], else_=[dst.set(0)]),
        ])]
    # act 3: phase 0 keeps Pal_LRZBoss (0), phases 1..4 keep hot (1), capsule opening runs word_78EAA to cooled (11)
    # AnPal_LRZ3 cycles the lava colours of the first two until the capsule opens
    live = _lava_variant(lava)
    return [when(V.lrz_hot.eq(1), [dst.set(live)], else_=[
        when(V.lrz_opened.eq(1) & V.lrz_phase.eq(4), [
            step_var.set(floor((V.lrz_spacing - (V.lrz_spacing > 0)) / step_ticks)), *lookup,
        ], else_=[when(V.lrz_opened.eq(1) | (V.lrz_phase > 1), [dst.set(final_shade + 1)], else_=[dst.set(live)])]),
    ])]


def _cool_key(act, cooling):
    step_ticks, final_slot, _, _ = _cooling_bounds(cooling)
    if act == 1:
        active_cool = V.lrz_hot.eq(0) & (V.lrz_phase > 1)
        step = floor(V.lrz_ticks / step_ticks)
    else:
        active_cool = V.lrz_hot.eq(0) & V.lrz_opened.eq(1) & V.lrz_phase.eq(4)
        step = floor((V.lrz_spacing - (V.lrz_spacing > 0)) / step_ticks)
    clamped = (step > 0) * ((step < final_slot) * step + ~(step < final_slot) * final_slot) + 1
    return active_cool * (clamped + V.opt_flash * (final_slot + 2))


def _tint(lava):
    # each cycle step owns 18 tints (-4..13), w/ zero in the fifth slot
    return L.lrz3_tints[_lava_step(lava) * 18 + V.lrz_tint + 5]


def _hooks(act, data, section, view):
    width = data['widthChunks']
    cooling = _cooling_meta(section)
    lava = _lava_meta(section)
    variants = len(section['cellTable']['variants'])
    hazed = act == 3 and not view['fencing']
    across = math.ceil(view['width'] / 32) + 1

    def row(get, put, _priority=None):
        blocks = [put('base', floor(get('row') / 4) * width + 1)]
        if variants > 1:
            blocks.extend(_select_variant(act, get('variant'), get('cool_step'), cooling, lava))
        if hazed:
            # the haze camera starts a pixel early, so a fractional camera needs one more column on the right
            blocks.append(put('end', get('first_column') + across + V.lrz3_haze))
        return blocks

    def cell(get, put, _priority=None):
        chunk = L[f'act{act}_layout'][get('base') + floor(get('column') / 4)]
        return [put('lookup', chunk * variants + (get('variant') if variants > 1 else 0) + 1)]

    key = [V.lrz_revision] if act == 2 else [V.lrz_revision, V.lrz_hot]
    if cooling is not None:
        if act == 3:
            key.extend([V.lrz_opened, (V.lrz_phase > 1) * 1])
        key.append(_cool_key(act, cooling))
    if lava is not None:
        # the shade changes at most every 16 ticks, and holds still once the lava cools
        key.append((V.lrz_hot.eq(1) | (V.lrz_phase < 2)) * _lava_variant(lava))
    hooks = {
        'chunkAt': lambda r, c: data['layout'][r * width + c],
        'drawnAt': lambda r, c: [cells[r, c] for cells in ([FLOOR, IMPACTS] if act == 3 else [CHANGES[act]])
                                 if (r, c) in cells],
        'locals': ['base', *(['variant', 'cool_step'] if variants > 1 else [])],
        'clock': V.stage_ticks, 'row': row, 'cell': cell, 'key': key,
    }
    if hazed:
        def stamp_cell(draw, x, y, costume_idx, priority):
            p = f'lrz3_deform_{priority}_'
            return [when(V.lrz3_haze, [
                V[p + 'x'].set(x - 1), V[p + 'y'].set(y), V[p + 'costume'].set(costume_idx),
                call(f'lrz3_deform_cell_{priority}'),
            ], else_=draw(x, y, costume_idx))]

        hooks['stampCell'] = stamp_cell
        # a shifted line shows the pixel left of the view, so the cells start there & stamp_cell takes it back off
        hooks['camera'] = (V.camera_x - V.lrz3_haze, V.camera_y)
        key.append(V.lrz3_haze)
    return hooks


def _attach_fg_deform(terrain, view):
    # sub_59DDE shifts act 3 foreground scanlines +1 px right on AIZ2_SOZ1_LRZ3_FGDeformDelta while heated
    half, height = view['halfWidth'], view['height']
    high, top_margin = height // 2, height // 2 - 112
    draw = stamper(view)
    for priority, (target, pass_) in enumerate(zip(terrain['targets'], ('low', 'high'), strict=True)):
        p = f'lrz3_deform_{priority}_'
        v = lambda name, prefix=p: V[prefix + name]  # noqa: E731
        fields = ('above', 'below', 'reach', 'phase', 'x', 'y', 'costume', 'line', 'end', 'bot', 'idx')
        target['declarations'].extend(declare(p + name) for name in fields)
        setup = [
            v('above').set(16), v('below').set(16), v('reach').set(16),
            V.lrz3_haze.set(V.lrz_hot.eq(1) & detailed()),
            when(V.lrz3_haze, [
                v('phase').set((floor(floor(0 - V.camera_y - 112) / 2) + V.lrz_frame - top_margin) % 32),
            ]),
        ]
        warp = next(proc for proc in target['procedures'] if proc['id'] == f'lrz3_terrain_{pass_}_render_warp')
        warp['file']['body']['blocks'][:0] = setup
        body = [
            v('line').set(floor(high - (v('y') + v('above')))),
            v('bot').set(0 - floor(0 - (high - (v('y') - v('below'))))),
            when(v('line') < 0, [v('line').set(0)]),
            when(v('bot') > height, [v('bot').set(height)]),
            when((v('line') < v('bot')) & (v('x') - v('reach') < half), [
                until(~(v('line') < v('bot')), [
                    v('idx').set((v('phase') + v('line')) % 32 + 1),
                    v('end').set(v('line') + L.lrz3_deform_run[v('idx')]),
                    when(v('end') > v('bot'), [v('end').set(v('bot'))]),
                    clipping.box(-half, high - v('end'), half, high - v('line')),
                    *draw(v('x') + L.lrz3_deform_delta[v('idx')], v('y'), v('costume')),
                    v('line').set(v('end')),
                ]),
                clipping.clear(),
            ]),
        ]
        target['procedures'].append(procedure(
            f'lrz3_deform_cell_{priority}', body, label='shimmer act 3 terrain cell',
            comment='Apply sub_59DDE heat haze (+1 px right on AIZ2_SOZ1_LRZ3_FGDeformDelta) while heated.',
        ))


def _fire_tables(terrain, section, priority, prefix, hazed):
    # the terrain pass already has its blank and cell numbers. append just this priority's cropped patches.
    costumes = terrain['media'][priority]['entries']
    tables = {}
    bounds = {}
    for entry in section['background']:
        if entry.get('role') != 'fire-patch' or entry['priority'] != priority:
            continue
        costumes.append(entry)
        for role, chunk, step in entry['patches']:
            tables.setdefault(role, {})[chunk, step] = len(costumes)
            top = entry['pivot']['y']
            bounds[role, chunk] = top, entry['height'] - top
    lookups = {}
    for role, table in tables.items():
        chunks = sorted({chunk for chunk, _ in table})
        count = max(step for _, step in table) + 1
        starts = {chunk: i + 1 for i, chunk in enumerate(chunks)}
        numbers = [table.get((chunk, step), 0) for chunk in chunks for step in range(count)]
        name = prefix + role
        terrain['declarations'].extend([
            list_(name, numbers),
            list_(name + '_start', [starts.get(i, 0) for i in range(max(map(int, section['cellTable']['chunks'])) + 1)]),
        ])
        lookups[role] = (name, count)
        if hazed:
            for index, edge in enumerate(('above', 'below')):
                terrain['declarations'].append(list_(name + '_' + edge, [bounds[role, n][index] for n in chunks]))
    return lookups


def _fire_pass(terrain, view, section, priority):
    prefix = f'lrz3_deform_{priority}_'
    target = terrain['targets'][priority]
    names = ['row', 'col', 'chunk', 'start', 'spark', 'shade']
    if view['fencing']:
        names += ['x', 'y', 'costume']
    target['declarations'].extend(declare(prefix + name) for name in names)
    row, col, chunk, start, spark, shade, x, y, costume = (
        V[prefix + name] for name in ('row', 'col', 'chunk', 'start', 'spark', 'shade', 'x', 'y', 'costume')
    )
    tables = _fire_tables(terrain, section, priority, prefix, not view['fencing'])
    draw = stamper(view)
    stamp = draw(x, y, costume)
    if not view['fencing']:
        stamp = [when(V.lrz3_haze, [call(f'lrz3_deform_cell_{priority}')], else_=stamp)]

    def layer(role, step):
        name, count = tables[role]
        crop = [
            V[prefix + edge].set(L[name + '_' + edge][start]) for edge in ('above', 'below')
        ] if not view['fencing'] else []
        paint = stamp
        if role == 'tint':
            # the filled lava repeats its 64 x 32 patch across a chunk
            paint = [when(chunk.eq(5), [
                repeat(4, [*stamp, x.change(64), *stamp, x.change(-64), y.change(-32)]), y.change(128),
            ], else_=stamp)]
        return [
            start.set(L[name + '_start'][chunk + 1]),
            when(start > 0, [
                costume.set(L[name][(start - 1) * count + step + 1]),
                when(costume > 0, [*crop, *paint]),
            ]),
        ]

    fire = section['animations']['fire']
    step = floor((V.lrz_ignition - 31) / fire['ticksPerStep']) % len(fire['order'])
    first = floor((V.camera_x - view['halfWidth'] - 1) / 128)
    stride = manifest['acts']['3']['widthChunks']
    patches = [
        when((V.lrz_glow > 0) & (V.lrz_glow < 15), layer('glow', V.lrz_glow - 1)),
        *([when(V.lrz_glow > 0, layer('tint', shade))] if 'tint' in tables else []),
        when(V.lrz_ignition > 30, layer('fire', spark)),
    ]
    return [
        spark.set(L.lrz3_fire[step + 1]),
        when(V.lrz_glow > 0, [shade.set(_tint(_lava_meta(section)))]),
        *([V[prefix + 'reach'].set(64)] if not view['fencing'] else []),
        row.set(floor((0 - V.camera_y - view['height'] / 2) / 128)),
        repeat(math.ceil(view['height'] / 128) + 1, [
            col.set(first), y.set(0 - row * 128 - 64 - V.camera_y),
            repeat(math.ceil(view['width'] / 128) + 2, [
                when((col > -1) & (col < stride), [
                    x.set(col * 128 + 64 - V.camera_x),
                    chunk.set(L.act3_layout[row * stride + col + 1]),
                    *patches,
                ]),
                col.change(1),
            ]),
            row.change(1),
        ]),
    ]


def _attach_fire(terrain, view, section):
    for priority, (target, name) in enumerate(zip(terrain['targets'], ('low', 'high'), strict=True)):
        warp = next(proc for proc in target['procedures'] if proc['id'] == f'lrz3_terrain_{name}_render_warp')
        enabled = active() & V.s3k_act.eq(3) & ~V.opt_flash & (V.lrz_ignition > 0)
        key = f'lrz3_fire_{name}'
        warp['file']['body']['blocks'].append(when(enabled, [call(key)]))
        target['procedures'].append(procedure(
            key, _fire_pass(terrain, view, section, priority), label='light the cavern walls',
            comment='Stamp only the colours that changed, in the same priority pass and heat haze as the floor.',
        ))


def _rock_costumes(act, section, art, frames):
    # keep static pairs together so only cycling frames reserve extra costume slots.
    rocks = [entry for entry in section['background'] if entry.get('role') == 'rock']
    costumes = {(entry['frame'], entry['hot'], entry.get('rockShade')): art['number'](entry['name'])
                for entry in rocks}
    cycling = {entry['frame'] for entry in rocks if 'rockShade' in entry}
    shades = range(len(section['animations']['rocks']['shades'])) if act == 1 else ()
    offsets, numbers = {}, []
    for frame in sorted(set(frames) - cycling):
        offsets[frame] = len(numbers) + 1
        numbers.append(costumes[frame, 0, None])
        if act == 1:
            numbers.append(costumes[frame, 1, None])
    static_count = len(numbers)
    for frame in sorted(cycling):
        offsets[frame] = len(numbers) + 1
        numbers.append(costumes[frame, 0, None])
        numbers.extend(costumes[frame, 1, shade] for shade in shades)
    if len(numbers) != len(rocks):
        raise ValueError(f'Unexpected Lava Reef act {act} rock variants')
    return offsets, numbers, static_count


def _rocks(c, act, section, art, parts):
    view = c['view']
    prefix = f'lrz{act}_rocks'
    frames, xs, ys = zip(*section['rockPlacements'], strict=True)
    offsets, numbers, static_count = _rock_costumes(act, section, art, frames)

    # Draw_LRZ_Special_Rock_Sprites keeps two pointers. index the candidate span by camera
    # column instead so a checkpoint jump or a reversed scroll always finds both ends.
    wide, high = view['halfWidth'] + 8, view['height'] / 2 + 8
    start, end = xs[0] - wide, xs[-1] + wide
    columns = range(start, end + 1, 128)
    parts['declarations'].extend([
        list_(prefix + '_first', [bisect_left(xs, x - wide) for x in columns]),
        list_(prefix + '_last', [bisect_left(xs, x + 128 + wide) for x in columns]),
        list_(prefix + '_x', list(xs)), list_(prefix + '_y', [-y for y in ys]),
        list_(prefix + '_frame', [offsets[frame] for frame in frames]),
        list_(prefix + '_costume', numbers),
    ])
    cave = f'lrz{act}_cave_'
    col, row, x, y = [V[cave + name] for name in ('column', 'row', 'x', 'y')]
    base = L[prefix + '_frame'][row]
    slot, setup, select = base, [], []
    comment = ('Stamp rocks over the riders and high terrain, earliest rows on top. '
               'The extra 8 pixels keep partially visible rocks at the edges.')
    if act == 1:
        cycle = section['animations']['rocks']
        parts['declarations'].append(list_(prefix + '_cycle', cycle['order']))
        step = floor(V.stage_ticks / cycle['ticksPerStep']) % len(cycle['order']) + 1
        glow, slot = V.lrz1_cave_glow, V.lrz1_cave_rock
        setup = [glow.set(0), when(V.lrz_hot & ~V.opt_flash, [glow.set(L[prefix + '_cycle'][step])])]
        select = [slot.set(base + V.lrz_hot), when(slot > static_count, [slot.change(glow)])]
        comment += (f' Only slots after {static_count} have glowing edges. Reduce flashing holds the first shade.'
                    ' Cooled rocks stay still.')
    draw = stamper(view)
    script = [
        *setup,
        col.set(floor((V.camera_x - start) / 128) + 1),
        row.set(L[prefix + '_last'][col]),
        repeat(row - L[prefix + '_first'][col], [
            y.set(L[prefix + '_y'][row] - V.camera_y),
            when((y > -high) & ~(y > high), [
                x.set(L[prefix + '_x'][row] - V.camera_x),
                when(~(x < -wide) & (x < wide), [*select, *draw(x, y, L[prefix + '_costume'][slot])]),
            ]),
            row.change(-1),
        ]),
    ]
    visible = active() & detailed() & (V.camera_x > start) & ~(V.camera_x > end)
    return receive(prefix + '_render', 'boss_bubble_front_render', [when(visible, [for_act(c['acts'], act, script)])],
                   comment=comment)


def _lava_shades(grid, frames, cool_frames, cooling, lava_frames):
    surface_id, depth_id = grid[2][6], grid[3][6]
    hot_s, hot_d = frames[surface_id, 1], frames[depth_id, 1]
    cool_s, cool_d = frames.get((surface_id, 0), hot_s), frames.get((depth_id, 0), hot_d)
    if cooling is None:
        return [cool_s, hot_s], [cool_d, hot_d]
    steps = range(1, len(cooling['shades']) - 1)
    # in the terrain's variant order, less its last rows: the strip only shows after the fire
    lava_s, lava_d = ([lava_frames[key] for key in sorted(lava_frames) if key[0] == chunk]
                      for chunk in (surface_id, depth_id))
    return (
        [cool_s, hot_s, *(cool_frames.get((surface_id, s), hot_s) for s in steps), cool_s, *lava_s],
        [cool_d, hot_d, *(cool_frames.get((depth_id, s), hot_d) for s in steps), cool_d, *lava_d],
    )


def _haze_bands(view, v, bounds, paint_base, paint_band, *, bare_right=False, paint_left=None):
    # rows below the 3 px wave crest are opaque, so one base pass covers every delta=0 scanline
    clip_lo, clip_hi = bounds
    half, height, high = view['halfWidth'], view['height'], view['height'] // 2
    line, end, solid, idx, delta, phase, y = (
        v[k] for k in ('line', 'end', 'row_end', 'idx', 'delta', 'phase', 'y')
    )
    bare_left = paint_left is not None
    base_lo = clip_lo + 1 if bare_left else clip_lo
    band_lo = clip_lo + delta if bare_left else clip_lo
    band_hi = clip_hi + delta if bare_right else clip_hi
    left_edge = [
        when((clip_lo > -half - 1) & (clip_lo < half), [
            clipping.box(clip_lo, high - end, clip_lo + 1, high - line),
            *paint_left(line, end),
        ]),
    ] if bare_left else []
    return [
        line.set(floor(high - (y - 16))),
        solid.set(line + 4),
        when(line < 0, [line.set(0)]),
        when(solid < 0, [solid.set(0)]),
        when(solid < height, [
            clipping.box(base_lo, -high, clip_hi, high - solid),
            *paint_base(solid),
        ]),
        until(~(line < height), [
            idx.set((phase + line) % 32 + 1),
            delta.set(L.lrz3_deform_delta[idx]),
            end.set(line + L.lrz3_deform_run[idx]),
            when(end > height, [end.set(height)]),
            when(delta.eq(1) | (line < solid), [
                when(delta.eq(0) & (end > solid), [end.set(solid)]),
                clipping.box(band_lo, high - end, band_hi, high - line),
                *paint_band(delta, line, end),
            ], else_=left_edge),
            line.set(end),
        ]),
    ]


def _deformed_lava_flat(view, v, draw, surface, depth):
    high, x, y = view['height'] // 2, v['x'], v['y']

    def base(_solid):
        return [x.set(0xA00 - v['view_x']), repeat(6, [draw(x, y, surface), draw(x, y - 128, depth), x.change(128)])]

    def band(delta, line, end):
        # bg col 5 left of 0xA00 and col 12 past 0xD00 are empty, so delta=1 shifts [0xA00,0xD00) to [0xA01,0xD01)
        return [
            x.set(0xA00 - v['view_x'] + delta),
            repeat(6, [
                when(high - line > y - 128, [draw(x, y, surface)]),
                when(high - end < y - 128, [draw(x, y - 128, depth)]),
                x.change(128),
            ]),
        ]

    def left_edge(line, end):
        return [
            x.set(0xA00 - v['view_x']),
            when(high - line > y - 128, [draw(x, y, surface)]),
            when(high - end < y - 128, [draw(x, y - 128, depth)]),
        ]

    return [
        y.set(V.lrz_lava + 2 - v['view_y'] + 16),
        *_haze_bands(view, v, (0xA00 - v['view_x'], 0xD00 - v['view_x']), base, band,
                     bare_right=True, paint_left=left_edge),
        clipping.clear(),
    ]


def _deformed_lava_sloped(view, v, draw, surface, depth):
    half, high = view['halfWidth'], view['height'] // 2
    left, col, x, y = (v[k] for k in ('left', 'column', 'x', 'y'))

    def col0_base(solid):
        return [
            x.set(col),
            when(high - solid > y - 128, [draw(x, y, surface)]),
            draw(x, y - 128, depth),
        ]

    def col0_band(delta, line, end):
        # col 0 starts at 0xA00 beside empty bg col 5, so delta=1 shifts it right without repeating chunk 32/15
        return [
            x.set(col + delta),
            when(high - line > y - 128, [draw(x, y, surface)]),
            when(high - end < y - 128, [draw(x, y - 128, depth)]),
        ]

    def col0_left(line, end):
        return [
            x.set(col),
            when(high - line > y - 128, [draw(x, y, surface)]),
            when(high - end < y - 128, [draw(x, y - 128, depth)]),
        ]

    def col_base(solid):
        return [
            x.set(col - ((left - 0xA00) % 64)),
            when(high - solid > y - 128, [draw(x, y, surface)]),
            draw(x, y - 128, depth),
        ]

    def col_band(delta, line, end):
        # chunks 32 & 15 repeat every 64 px, so mod 64 keeps full 16 px column coverage for delta 0 and 1
        return [
            x.set(col - ((left - 0xA00 - delta) % 64)),
            when(high - line > y - 128, [draw(x, y, surface)]),
            when(high - end < y - 128, [draw(x, y - 128, depth)]),
        ]

    def margin_base(solid):
        return [
            x.set(0xB00 - v['view_x']),
            repeat(4, [
                when(x < half, [when(high - solid > y - 128, [draw(x, y, surface)]), draw(x, y - 128, depth)]),
                x.change(128),
            ]),
        ]

    def margin_band(delta, line, end):
        return [
            x.set(0xB00 - v['view_x'] + delta),
            repeat(4, [
                when(x < half, [
                    when(high - line > y - 128, [draw(x, y, surface)]),
                    when(high - end < y - 128, [draw(x, y - 128, depth)]),
                ]),
                x.change(128),
            ]),
        ]

    return [
        col.set(0xA00 - v['view_x']),
        y.set(lava_top(0xA06) - v['view_y'] + 16),
        *_haze_bands(view, v, (col, col + 16), col0_base, col0_band, paint_left=col0_left),
        left.set(0xA10),
        repeat(19, [
            col.set(left - v['view_x']),
            y.set(lava_top(left + 6) - v['view_y'] + 16),
            *_haze_bands(view, v, (col, col + 16), col_base, col_band),
            left.change(16),
        ]),
        col.set(0xB40 - v['view_x']),
        when(col < half, _haze_bands(view, v, (col, 0xD00 - v['view_x']), margin_base, margin_band, bare_right=True)),
        clipping.clear(),
    ]


def _stock_lava_sloped(view, v, draw, period, still):
    half = view['halfWidth']
    left, col, y, shade = v['left'], v['column'], v['y'], v['step']
    slot = shade + floor((left - 0xA00) / 16) % period + 1
    # extend across the right margin up to 0xD00 at column 19's height without clipping
    margin = max(0, (half - 160 + 15) // 16)
    return [
        shade.set((v['pal'] > still) * (v['pal'] - still) * period),
        left.set(0xA00),
        repeat(20, [
            col.set(left - v['view_x']),
            y.set(lava_top(left + 6) - v['view_y'] + 16),
            *draw(col, y, L.lrz3_lava_cols[slot]),
            left.change(16),
        ]),
        *([repeat(margin, [
            col.set(left - v['view_x']),
            when((col < half) & (left < 0xD00), [
                *draw(col, y, L.lrz3_lava_cols[slot]),
            ]),
            left.change(16),
        ])] if margin else []),
    ]


def _tw_lava_branches(view, v, draw, plain_flat):
    half, high = view['halfWidth'], view['height'] // 2
    left, col, x, y, surface, depth = (v[k] for k in ('left', 'column', 'x', 'y', 'surface', 'depth'))
    top_margin = high - 112
    # sub_59DA2 sets Camera_Y_pos_BG_copy = Camera_Y_pos_copy - $500 across phases 2..5
    phase_setup = [v['phase'].set((floor((floor(0 - v['view_y'] - 112) - 0x500 + V.lrz_frame) / 2)
                                   - top_margin) % 32)]
    plain_sloped = [
        left.set(0xA00),
        repeat(20, [
            col.set(left - v['view_x']),
            x.set(col - ((left - 0xA00) % 128)),
            y.set(lava_top(left + 6) - v['view_y'] + 16),
            clipping.box(col, -high, col + 16, high),
            draw(x, y, surface), draw(x, y - 128, depth),
            left.change(16),
        ]),
        col.set(0xB40 - v['view_x']),
        when(col < half, [
            clipping.box(col, -high, half, high),
            x.set(0xB00 - v['view_x']),
            repeat(4, [when(x < half, [draw(x, y, surface), draw(x, y - 128, depth)]), x.change(128)]),
        ]),
        clipping.clear(),
    ]
    hot_haze = V.lrz_hot.eq(1) & detailed()
    flat_branch = [when(hot_haze, [*phase_setup, *_deformed_lava_flat(view, v, draw, surface, depth)], else_=plain_flat)]
    sloped_branch = [when(hot_haze, [*phase_setup, *_deformed_lava_sloped(view, v, draw, surface, depth)],
                          else_=plain_sloped)]
    return when(V.lrz_current.eq(0), flat_branch, else_=sloped_branch)


def _held_scroll():
    # loc_59C72 uses saved X as a sentinel for both coordinates
    return (V.lrz_redraw > 1) & ~V.lrz_scroll_x.eq(0)


def _arena_scroll():
    return (V.lrz_redraw.eq(0) & ~(V.camera_native_y > -0x500 - 112)) | _held_scroll()


def _lava_strip(view, act, bg, v, draw, parts):
    prefix = f'lrz{act}_cave'
    x, y = v['x'], v['y']
    if act == 1:
        # sub_56DAC draws chunk $FC top-left at offset - $908, 20 px above Obj_56EA0's solid top at offset - $91C
        surface, depth = bg['frames'][0xFC, 1], bg['frames'][0xFF, 1]
        return receive(prefix + '_lava', 'zone_back_render', [
            when(active() & V.s3k_act.eq(1) & V.lrz_basin, [
                x.set(0x1C00 - V.camera_x), y.set(V.lrz_lava - V.camera_y + 20),
                repeat(10, [draw(x, y, surface), draw(x, y - 128, depth), x.change(128)]),
            ]),
        ])
    # sub_59DBC draws twenty 16px VDP columns sampled at HScroll_table+$113 + 8*col across [0xA00, 0xB40)
    surf_shades, depth_shades = _lava_shades(bg['grid'], bg['frames'], bg['cool_frames'], bg['cooling'],
                                             bg['lava_frames'])
    parts['declarations'].extend([list_('lrz3_lava_surface', surf_shades), list_('lrz3_lava_depth', depth_shades)])
    pal, step, surface, depth = v['pal'], v['step'], v['surface'], v['depth']
    select_lava = [
        *_select_variant(3, pal, step, bg['cooling'], _lava_meta(bg['section'])),
        surface.set(L.lrz3_lava_surface[pal + 1]),
        depth.set(L.lrz3_lava_depth[pal + 1]),
    ]
    plain_flat = [
        x.set(0xA00 - v['view_x']), y.set(V.lrz_lava + 2 - v['view_y'] + 16),
        repeat(6, [draw(x, y, surface), draw(x, y - 128, depth), x.change(128)]),
    ]
    if view['fencing']:
        columns = sorted((entry for entry in bg['section']['background']
                          if entry.get('role') == 'lava-column' and entry.get('hot') == 1),
                         key=lambda entry: (entry.get('lavaShade', 0), entry['column']))
        if columns:
            period = len({entry['column'] for entry in columns})
            parts['declarations'].append(list_('lrz3_lava_cols', [bg['art']['number'](entry['name']) for entry in columns]))
            body = [*select_lava, when(V.lrz_current.eq(0), plain_flat,
                                       else_=_stock_lava_sloped(view, v, draw, period, len(bg['cooling']['shades'])))]
        else:
            body = [*select_lava, *plain_flat]
    else:
        body = [*select_lava, _tw_lava_branches(view, v, draw, plain_flat)]
    # loc_59CCA, loc_59D24 and loc_59D74 show the arena strip only once Camera_Y_pos reaches $500 (sub_59DA2)
    return receive(prefix + '_lava', 'zone_mid_render', [
        when(active() & V.s3k_act.eq(3) & (V.lrz_phase > 1) & _arena_scroll(), [
            when(_held_scroll(), [
                v['view_x'].set(V.lrz_scroll_x + 0x700 + 160), v['view_y'].set(0 - V.lrz_scroll_y - 0x500 - 112),
            ], else_=[v['view_x'].set(V.camera_x), v['view_y'].set(V.camera_y)]),
            *body,
        ]),
    ])


def _bg_numbers(act, grid, width, frames, cool_frames, cooling):
    if act == 2:
        return [frames[n, 0] for row in grid for n in row[:width]]
    numbers = [frames[n, hot] for hot in (0, 1) for row in grid for n in row[:width]]
    if cooling is not None:
        for step in range(1, len(cooling['shades'])):
            numbers.extend(cool_frames.get((n, step), frames[n, 1]) for row in grid for n in row[:width])
    return numbers


def _cavern_lava_info(section, art, parts):
    entries = {entry['lavaShade']: entry for entry in section['background'] if entry.get('role') == 'cavern-lava'}
    lava = _lava_meta(section)
    if not entries or lava is None:
        return None
    sample = entries[1]
    parts['declarations'].append(list_('lrz3_cavern_lava', [
        art['number'](entries[shade]['name']) if shade else 0 for shade in lava['order']
    ]))
    return {
        'lava': lava, 'left': sample['crop']['left'], 'top': sample['crop']['top'],
        'width': sample['width'], 'height': sample['height'],
    }


def _cavern_overlay(view, v, draw, info, shift=0, *, repeating=True):
    if info is None:
        return []
    half, x, y, left = view['halfWidth'], v['x'], v['y'], v['left']
    cl_left, cl_top, cl_w = info['left'], info['top'], info['width']
    stamp = when((x < half) & (x + cl_w > 0 - half), [draw(x, y - cl_top, v['lava'])])
    if repeating:
        return [
            x.set(0 - half - (left - shift) % 512 + cl_left),
            repeat(int(view['width'] // 512) + 2, [stamp, x.change(512)]),
        ]
    return [x.set(0 - half - (left - shift) + cl_left), stamp]


def _cavern_row(view, v, draw, prefix, slot, *, shift=0):
    half = view['halfWidth']
    left, x, y, col, row = (v[k] for k in ('left', 'x', 'y', 'column', 'row'))
    origin = left - shift if shift else left
    chunks = [
        col.set(floor(origin / 128)), x.set(0 - half - origin % 128),
        repeat(int(view['width'] // 128) + 2, [
            draw(x, y, L[prefix][slot]), x.change(128), col.change(1),
        ]),
    ]
    if 'glow_band' not in v:
        return chunks
    return [when((v['glow_band'] > 0) & (row < 3), [
        x.set(0 - half - (left - shift) % 512),
        repeat(int(view['width'] // 512) + 2, [
            draw(x, y, L.lrz3_glow[v['glow_band'] + (row > 0) * row]), x.change(512),
        ]),
    ], else_=chunks)]


def _deformed_bg(view, prefix, v, slot, draw, plain_grid, overlay_info):
    half, height, high = view['halfWidth'], view['height'], view['height'] // 2
    top_margin = high - 112
    top, y, row = v['top'], v['y'], v['row']
    line, end, row_end, bg_y, idx, phase = (
        v[k] for k in ('line', 'end', 'row_end', 'bg_y', 'idx', 'phase')
    )
    band_overlay = [when(
        (row > 0) & (row % 4).eq(2) & (v['lava'] > 0)
        & (bg_y % 128 < overlay_info['top'] + overlay_info['height'])
        & (bg_y % 128 + end - line > overlay_info['top']),
        _cavern_overlay(view, v, draw, overlay_info, shift=1, repeating=True),
    )] if overlay_info is not None else []
    return [
        # act 3 cavern chunks are opaque, so one unclipped grid covers all delta=0 lines (25 of 32)
        *plain_grid,
        phase.set((floor((top + top_margin + V.lrz_frame) / 2) - top_margin) % 32),
        line.set(0),
        until(~(line < height), [
            idx.set((phase + line) % 32 + 1),
            end.set(line + L.lrz3_deform_run[idx]),
            when(L.lrz3_deform_delta[idx].eq(1), [
                bg_y.set(top + line),
                row.set(floor(bg_y / 128)),
                y.set(high + top - row * 128),
                row_end.set(line + 128 - bg_y % 128),
                when(end > row_end, [end.set(row_end)]),
                when(end > height, [end.set(height)]),
                clipping.box(-half, high - end, half, high - line),
                *_cavern_row(view, v, draw, prefix, slot, shift=1),
                *band_overlay,
            ]),
            line.set(end),
        ]),
        clipping.clear(),
    ]


def _cavern_scroll(act, view, left, top):
    half, high = view['halfWidth'], view['height'] / 2
    if act == 3:
        # sub_59D82 scrolls from the 320x224 screen's corner, 16 px down
        return [left.set(floor((V.camera_x - 160) / 16) + 160 - half),
                top.set(floor((0 - V.camera_y - 112) / 16) + 16 + 112 - high)]
    return [left.set(floor(V.camera_x / 8) - half), top.set(floor((0 - V.camera_y) * (5 - act) / 32) - high)]


def _empty_plane(view, x, y, draw, empty):
    return [
        y.set(view['height'] / 2),
        repeat(math.ceil(view['height'] / 128), [
            x.set(0 - view['halfWidth']),
            repeat(math.ceil(view['width'] / 128), [draw(x, y, empty), x.change(128)]),
            y.change(-128),
        ]),
    ]


def _arena_bg(view, prefix, v, slot, draw, empty, overlay_info):
    # sub_59DA2 sets BG origin (Camera_X - $700, Camera_Y - $500): cols 0..3 hold cavern art on wide left edges
    half, height, high = view['halfWidth'], view['height'], view['height'] // 2
    top_margin = high - 112
    left, top, x, y, col, row = (v[k] for k in ('left', 'top', 'x', 'y', 'column', 'row'))
    row_overlay = [when(row.eq(2) & (v['lava'] > 0), _cavern_overlay(view, v, draw, overlay_info, repeating=False))] \
        if overlay_info is not None else []
    plain = [
        row.set(floor(top / 128)), y.set(high + top % 128),
        repeat(int(view['height'] // 128) + 2, [
            when((row > -2) & (row < 3), [
                col.set(floor(left / 128)), x.set(0 - half - left % 128),
                repeat(int(view['width'] // 128) + 2, [
                    when(~(col < 0) & (col < 4), [draw(x, y, L[prefix][slot])]),
                    x.change(128), col.change(1),
                ]),
                *row_overlay,
            ]),
            y.change(-128), row.change(1),
        ]),
    ]
    haze = []
    if not view['fencing']:
        line, end, idx, phase = (v[k] for k in ('line', 'end', 'idx', 'phase'))
        band_overlay = [when(row.eq(2) & (v['lava'] > 0),
                             _cavern_overlay(view, v, draw, overlay_info, shift=1, repeating=False))] \
            if overlay_info is not None else []
        stamp_row = [when((row > -2) & (row < 3), [
            col.set(floor((left - 1) / 128)), x.set(0 - half - (left - 1) % 128),
            repeat(int(view['width'] // 128) + 2, [
                when(~(col < 0) & (col < 4), [draw(x, y, L[prefix][slot])],
                     else_=[when(col.eq(-1) | col.eq(4), [draw(x, y, empty)])]),
                x.change(128), col.change(1),
            ]),
            *band_overlay,
        ])]
        haze = [when(V.lrz_hot.eq(1), [
            phase.set((floor((top + top_margin + V.lrz_frame) / 2) - top_margin) % 32),
            line.set(0),
            until(~(line < height), [
                idx.set((phase + line) % 32 + 1),
                end.set(line + L.lrz3_deform_run[idx]),
                when(end > height, [end.set(height)]),
                when(L.lrz3_deform_delta[idx].eq(1), [
                    clipping.box(-half, high - end, half, high - line),
                    row.set(floor((top + line) / 128)),
                    y.set(high + top - row * 128),
                    *stamp_row,
                    when(top + end > (row + 1) * 128, [
                        row.change(1), y.change(-128), *stamp_row,
                    ]),
                ]),
                line.set(end),
            ]),
            clipping.clear(),
        ])]
    return [
        *_empty_plane(view, x, y, draw, empty),
        when(_held_scroll(), [
            left.set(V.lrz_scroll_x + 160 - half), top.set(V.lrz_scroll_y + 112 - high),
        ], else_=[
            left.set(V.camera_x - half - 0x700), top.set(0 - V.camera_y - high - 0x500),
        ]),
        when((left < 513) & (left + view['width'] > 0), [*plain, *haze]),
    ]


def _background(c, act, grid, section, parts):
    view = c['view']
    prefix = f'lrz{act}_cave'
    title = f'Lava Reef caverns {act}'
    cooling = _cooling_meta(section)
    bg_entries = section['background']
    if act == 3:
        skip = {'fire-patch'} if view['fencing'] else {'fire-patch', 'lava-column'}
        bg_entries = [entry for entry in bg_entries if entry.get('role') not in skip]
    art = art_list(bg_entries, c['blank'])
    frames = {(entry['chunk'], entry['hot']): art['number'](entry['name'])
              for entry in bg_entries if 'chunk' in entry and 'hot' in entry}
    cool_frames = {(entry['chunk'], entry['coolStep']): art['number'](entry['name'])
                   for entry in bg_entries if entry.get('role') == 'cool-chunk'}
    lava_frames = {(entry['chunk'], entry['lavaShade']): art['number'](entry['name'])
                   for entry in bg_entries if entry.get('role') == 'lava-chunk'}
    overlay_info = _cavern_lava_info(section, art, parts) if act == 3 else None
    fire = act == 3 and 'fire' in section['animations']
    if fire:
        for role, name in [('cavern-tint', 'lrz3_cavern_tint'), ('cavern-glow', 'lrz3_glow')]:
            parts['declarations'].append(list_(name, [art['number'](e['name']) for e in bg_entries
                                                     if e.get('role') == role]))
    width = {1: 16, 2: 4, 3: 4}[act]
    grid = grid[:4]
    parts['declarations'].append(list_(prefix, _bg_numbers(act, grid, width, frames, cool_frames, cooling)))
    local_keys = ['left', 'top', 'x', 'y', 'column', 'row']
    if act == 1:
        local_keys.extend(['glow', 'rock', 'pal', 'step'])
    elif act == 3:
        local_keys.extend(['pal', 'step', 'surface', 'depth', 'view_x', 'view_y'])
        if fire:
            local_keys.append('glow_band')
        if overlay_info is not None:
            local_keys.append('lava')
        if not view['fencing']:
            local_keys.extend(['line', 'end', 'row_end', 'bg_y', 'idx', 'delta', 'phase'])
    names = [f'{prefix}_{k}' for k in local_keys]
    v = {k: V[f'{prefix}_{k}'] for k in local_keys}
    left, top, y, col, row = (v[k] for k in ('left', 'top', 'y', 'column', 'row'))
    high = view['height'] / 2
    draw = stamper(view)
    base = v['pal'] * (width * len(grid)) if act != 2 else 0
    # LRZ3_BackgroundInit points the last plane row at the first, so a tall view shows row 0 above it
    grid_row = (row > 0) * (row % len(grid)) if act == 3 else row % len(grid)
    slot = base + grid_row * width + col % width + 1
    pal_setup = _select_variant(act, v['pal'], v['step'], cooling) if act != 2 else []
    lava_setup = [
        v['lava'].set(0),
        when(V.lrz_hot.eq(1) | (V.lrz_opened.eq(0) & (V.lrz_phase < 2)), [
            v['lava'].set(L.lrz3_cavern_lava[_lava_step(overlay_info['lava']) + 1]),
        ]),
    ] if overlay_info is not None else []
    if fire:
        lava_setup.extend([
            v['glow_band'].set(0),
            when((V.lrz_glow > 0) & ~V.opt_flash, [
                v['lava'].set(L.lrz3_cavern_tint[_tint(overlay_info['lava']) + 1]),
                when(V.lrz_glow < 15, [v['glow_band'].set((V.lrz_glow - 1) * 3 + 1)]),
            ]),
        ])
    row_overlay = [when(grid_row.eq(2) & (v['lava'] > 0), _cavern_overlay(view, v, draw, overlay_info, repeating=True))] \
        if overlay_info is not None else []
    plain_grid = [
        row.set(floor(top / 128)), y.set(high + top % 128),
        repeat(int(view['height'] // 128) + 2, [
            *_cavern_row(view, v, draw, prefix, slot),
            *row_overlay,
            y.change(-128), row.change(1),
        ]),
    ]
    draw_bg = ([when(V.lrz_hot.eq(1), _deformed_bg(view, prefix, v, slot, draw, plain_grid, overlay_info),
                     else_=plain_grid)]
               if act == 3 and not view['fencing'] else plain_grid)
    if act == 3:
        cavern = [*_cavern_scroll(act, view, left, top), *draw_bg]
        arena = _arena_bg(view, prefix, v, slot, draw, frames[0, 0], overlay_info)
        script = [*pal_setup, *lava_setup, when(_arena_scroll(), arena, else_=cavern)]
    else:
        script = [*pal_setup, *_cavern_scroll(act, view, left, top), *draw_bg]
    render = when(active() & detailed(), [for_act(c['acts'], act, script)])
    scripts = [receive(prefix + '_render', 'background_render', [render])]
    if act < 3:
        scripts.append(_rocks(c, act, section, art, parts))
    if act != 2:
        bg_ctx = {'grid': grid, 'frames': frames, 'cool_frames': cool_frames,
                  'lava_frames': lava_frames, 'cooling': cooling, 'section': section, 'art': art}
        scripts.append(_lava_strip(view, act, bg_ctx, v, draw, parts))
    parts['targets'].append(sprite(prefix, title, [declare(name) for name in names], scripts, [], {'size': 200}))
    parts['media'].append({'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2})


def create_world(c, decoded):
    held = []
    parts = {'targets': [], 'media': [], 'declarations': [], 'procedures': []}
    cooling_order = None
    for act in c['acts']:
        section = c['catalog'] if act == 1 else c['catalog'][f'act{act}']
        data = decoded[f'act{act}']
        if cooling_order is None and (meta := _cooling_meta(section)):
            cooling_order = meta['order']
        if act == 3 and _lava_meta(section):
            parts['declarations'].append(list_('lrz3_lava_cycle', _lava_cycle(section)))
            if fire := section['animations'].get('fire'):
                parts['declarations'].extend([
                    list_('lrz3_tints', fire['tints']), list_('lrz3_fire', fire['order']),
                ])
        held.append((act, section, _hooks(act, data['collision'], section, c['view'])))
        _background(c, act, data['background'], section, parts)
    if cooling_order is not None:
        parts['declarations'].append(list_('lrz_cool_order', cooling_order))
    if 3 in c['acts'] and not c['view']['fencing']:
        parts['declarations'].extend([
            declare('lrz3_haze'), list_('lrz3_deform_delta', DEFORM_DELTA),
            list_('lrz3_deform_run', _deform_runs(DEFORM_DELTA)),
        ])
    terrain = terrain_acts(held, manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    if 3 in c['acts'] and not c['view']['fencing']:
        _attach_fg_deform(terrain, c['view'])
    if 3 in c['acts'] and 'fire' in c['catalog']['act3']['animations']:
        _attach_fire(terrain, c['view'], c['catalog']['act3'])
    for key in ('targets', 'media', 'declarations'):
        parts[key] += terrain[key]
    return parts
