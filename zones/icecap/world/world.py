# zones/icecap/world/world.py
# stamp icecap's foreground and scrolling mountain and cavern backgrounds

from engine.core.tables import read_table
import math

from engine.core.acts import for_act
from engine.core.blocks import L, V, call, clipping, declare, floor, list_, procedure, receive, repeat, when
from engine.core.fence import stamper
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.icecap.manifest import manifest
from zones.icecap.world.scenery import ACT2_CAVE, ACT2_SEAM_PALETTE, CAVE_HEIGHTS, CAVE_SCROLL, MOUNTAIN_HEIGHTS, MOUNTAIN_SCROLL


OPENING_COLUMNS = range(49, 53)
AVALANCHE_COLUMNS = range(53, 56)
# one word per ripple phase from AIZ2_ALZ_BGDeformDelta in the lock-on screen events
RIPPLE_DELTAS = read_table('zones/icecap/assets/tables/world-world.json', 'RIPPLE_DELTAS', list, 32)


def scene_number(act):
    """Choose a palette from the native viewport so wider screens switch at the same doorway."""
    x = V.camera_native_x - 160
    if act == 1:
        return x > 0x393f
    indoor = V[ACT2_CAVE]
    return indoor + 2 * ((~indoor) & V[ACT2_SEAM_PALETTE])


def terrain_hooks(act, section, decoded):
    layout = decoded[f'act{act}']['collision']['layout']
    size = manifest['acts'][str(act)]
    width, height = size['widthChunks'], size['heightChunks']
    names = section['cellTable']['variants']
    variants = len(names)
    if act == 2:
        dry = ['open-air', 'underground', 'act-seam']
        surface = names.index('open-air-surface')
        if names[:3] != dry or names[surface:surface + 3] != [name + '-surface' for name in dry]:
            raise ValueError('Act 2 surface variants must follow the dry scene order')

    def row(get, put, priority=None):
        chunk_row = floor(get('row') / 4)
        palette = scene_number(act)
        if act == 1:
            chunk_row %= height
        blocks = [put('row_base', chunk_row * width + 1), put('scene', palette)]
        if act == 2:
            water_y = size['water']
            top = get('row') * -32
            blocks += [when(~(top > water_y), [put('scene', names.index('wet'))], else_=[
                when((top - (-water_y % 32)).eq(water_y), [
                    put('scene', surface + palette),
                ]),
            ])]
        return blocks

    return {
        'chunkAt': lambda r, c: layout[r * width + c], 'locals': ['row_base', 'scene'],
        'clock': V.stage_ticks, 'key': [scene_number(act)],
        'row': row,
        'cell': lambda get, put, priority=None: [put('lookup', L[f'act{act}_layout'][
            get('row_base') + floor(get('column') / 4)] * variants + get('scene') + 1)],
    }


def shared_crystals(entries):
    """Anchor every crystal patch at its own corner, so patches that differ only in place share one costume."""
    return [{**entry, 'pivot': {'x': 0, 'y': 0}} if entry.get('layer') == 'crystal-colours' else entry
            for entry in entries]


def crystal_colours(data, ids, art, pivots, tables, owner):
    """Index each indoor palette sequence, and its place in the chunk, by scenery chunk and camera phase."""
    layers = []
    for series in sorted({key for chunk in data['colours'].values() for key in chunk}):
        bank, number = series.split('-')
        timing = data['cycles'][number]
        stride = timing['count']
        name = 'colour_' + series.replace('-', '_')
        starts, frames, lefts, tops = [], [], [], []
        for chunk in ids:
            phases = data['colours'][str(chunk)].get(series, [])
            starts.append(len(lefts) + 1 if phases else 0)
            for phase in phases:
                frames.extend([art['number'](image) for image in phase] if phase else [0] * stride)
                place = pivots[phase[0]] if phase else {'x': 0, 'y': 0}
                if any(pivots[image] != place for image in phase):
                    raise ValueError(f'IceCap crystal colours {series} of chunk {chunk} move within a cycle')
                lefts.append(-place['x'])
                tops.append(-place['y'])
        tables[name] = starts
        tables[name + '_frames'] = frames
        tables[name + '_left'] = lefts
        tables[name + '_top'] = tops
        turn = [] if bank == 'fixed' else [V[f'{owner}_start'].change(V[f'{owner}_phase{bank}'])]
        layers.append((name, turn, stride, floor(V.stage_ticks / timing['ticks']) % stride))
    return layers


def bank_widths(chunks):
    widths = {}
    for scenes in chunks.values():
        for state in scenes.values():
            for bank, frames in state['banks'].items():
                if not frames or widths.setdefault(int(bank), len(frames)) != len(frames):
                    raise ValueError(f'Inconsistent IceCap scenery period for bank {bank}')
    if sorted(widths) != list(range(len(widths))):
        raise ValueError('IceCap scenery banks must be numbered consecutively')
    return [widths[bank] for bank in range(len(widths))]


def opening_art(section, blank):
    """Keep safe table slots for snowfield patterns outside the opening and avalanche columns."""
    data = section['scenery']
    outdoor = {row[col] for row in data['layout'] for col in (*OPENING_COLUMNS, *AVALANCHE_COLUMNS)}
    used = {data['sky'], *data['avalanche'].values()}
    chunks = {}
    for chunk, scenes in data['chunks'].items():
        chunks[chunk] = dict(scenes)
        for scene, state in scenes.items():
            if scene == 'snowfield' and int(chunk) not in outdoor:
                chunks[chunk][scene] = {
                    'base': blank['name'],
                    'banks': {bank: [None] * len(frames) for bank, frames in state['banks'].items()},
                }
            else:
                used.add(state['base'])
                used.update(name for frames in state['banks'].values() for name in frames if name)
    for layers in data['colours'].values():
        used.update(name for phases in layers.values() for phase in phases for name in phase)
    entries = [entry for entry in section['background'] if entry['name'] in used]
    return {**data, 'chunks': chunks}, art_list(shared_crystals(entries), blank)


def scenery_tables(section, data, art, widths, prefix):
    layout, chunks = data['layout'], data['chunks']
    # number the few chunk patterns densely so the frame lookup only holds patterns drawn on this plane
    ids = sorted(map(int, chunks))
    slots = {chunk: i for i, chunk in enumerate(ids)}
    variants = list(chunks[str(ids[0])])
    base, starts, frames = [], [[] for _ in widths], []
    for chunk in ids:
        for scene in variants:
            state = chunks[str(chunk)][scene]
            base.append(art['number'](state['base']))
            for bank, indices in enumerate(starts):
                values = state['banks'].get(str(bank), [])
                indices.append(len(frames) + 1 if values else 0)
                frames.extend(art['number'](value) if value else 0 for value in values)
    tables = {'layout': [slots[n] for r in layout for n in r], 'base': base, 'frames': frames,
              **{f'bank{i}': values for i, values in enumerate(starts)}}
    if 'avalanche' in data:
        overlays = data['avalanche']
        tables['avalanche'] = [art['number'](overlays[str(chunk)]) if str(chunk) in overlays else 0 for chunk in ids]
    pivots = {entry['name']: entry['pivot'] for entry in section['background']}
    colours = crystal_colours(data, ids, art, pivots, tables, prefix)
    return tables, colours, variants


def scenery_scroll(act, widths, var, left, top, indoor, avalanche):  # noqa: PLR0913
    if act == 1:
        scroll = [var('top').set(floor(top / 128)),
                  when(indoor, [var('left').set(floor(left / 2) - 0x1d80), var('top').set(floor(top / 2))]),
                  when(avalanche, [var('left').set(left - 0x1d40),
                                   var('top').set(top - 0x460 + V.icz_entry_snow_offset)])]
    else:
        scroll = [var('left').set(floor(left / 8)), var('top').set(0),
                  when(indoor, [var('left').set(floor(left / 4)), var('top').set(floor((top-0x700)/4) + 0x118)])]
    update_banks = []
    for bank, period in enumerate(widths):
        phase = floor(var('left') / 2) - var('left') if act == 1 else floor(left * 3/16) - var('left')
        if bank:
            y = floor(top / 4)
            phase = (y, floor(y/2) + floor(y/4), floor(y/2), floor(y/4))[bank-1] - var('top')
        if act == 1:
            phase *= indoor
        update_banks.append(var(f'phase{bank}').set(phase % period))
    return [*scroll, *update_banks]


def outdoor_deformation(prefix, view, columns, var, table, paint):
    """Stamp ICZ2_OutDeform's mountain, shoreline, ripples and lower water at their own scroll rates."""
    left = V.camera_x - 160
    margin = 160 - view['halfWidth']
    line, height, offset = var('band_line'), var('band_height'), var('band_left')
    low, high = var('band_low'), var('band_high')
    phase, drift = var('water_phase'), var('water_drift')
    draw_band = prefix + '_stamp_water_band'
    draw_row = prefix + '_stamp_water_tiles'
    width, half_height = view['halfWidth'], view['height'] / 2
    tiles = [
        clipping.box(-width, low, width, high),
        var('column').set(floor(offset / 128)), var('x').set(0 - width - offset % 128),
        repeat(columns, [var('col').set(var('column') % 4), *paint,
                         var('column').change(1), var('x').change(128)]),
    ]
    band = [
        high.set(var('y') - line), low.set(high - height),
        when(low < -half_height, [low.set(-half_height)]), when(high > half_height, [high.set(half_height)]),
        when(high > low, band_water(2, var, draw_row)), line.change(height),
    ]
    # the forty gradient entries are written backwards; sample eight-line bands at their midpoint
    waves = [
        line.set(0),
        when(var('row').eq(0), [
            height.set(90), offset.set(floor(left / 16) + margin), call(draw_band),
            height.set(38), offset.set(var('left')), call(draw_band),
        ], else_=[
            when(var('row').eq(1), [
                height.set(1), phase.set(floor(V.stage_ticks / 8)),
                repeat(8, [offset.set(var('left') + table('ripple')[(phase + line) % 32 + 1]), call(draw_band)]),
                height.set(8), drift.set(((left + floor(V.stage_ticks / 2)) / 2) % 128),
                repeat(5, [offset.set(floor(drift * (21 + line) / 64) + margin), call(draw_band)]),
            ]),
            height.set(128 - line), offset.set(floor(left * 3 / 4) + margin), call(draw_band),
        ]),
        clipping.clear(),
    ]
    return [
        procedure(draw_row, tiles, label='stamp outdoor scenery tiles'),
        procedure(draw_band, band, label='stamp outdoor scenery band'),
        procedure(prefix + '_deform_water', waves, label='scroll the outdoor scenery'),
    ]


def band_tables(act):
    heights, scroll = (MOUNTAIN_HEIGHTS, MOUNTAIN_SCROLL) if act == 1 else (CAVE_HEIGHTS, CAVE_SCROLL)
    edges = [0]
    for height in heights:
        edges.append(edges[-1] + height)
    # extend the end bands into any overscan added by the viewport
    return {'band_top': [-0x8000, *edges[1:]], 'band_bottom': [*edges[1:], 0x7fff],
            'band_rate': [rate for rate, _, _ in scroll],
            'band_drift': [drift for _, drift, _ in scroll],
            'band_bias': [bias for _, _, bias in scroll]}


def scenery_bands(act, view, var, table, prefix):
    """Clip each band to the viewport and stamp only the chunk rows it intersects."""
    half_height = view['height'] / 2
    camera_left = V.camera_x - 160
    band = var('band')
    low, high = var('band_low'), var('band_high')
    chunk_rows = var('band_rows')
    clip_draw = prefix + '_stamp_bands'
    draw = [
        clipping.box(-view['halfWidth'], low, view['halfWidth'], high),
        var('row').set(floor((var('top') + half_height - high) / 128)),
        var('y').set(half_height + var('top') - var('row') * 128),
        chunk_rows.set(0 - floor((low - var('y')) / 128)),
        repeat(chunk_rows, [call(prefix + '_stamp_band_row'), var('row').change(1), var('y').change(-128)]),
        clipping.clear(),
    ]
    render = [
        band.set(1),
        repeat(len(MOUNTAIN_SCROLL if act == 1 else CAVE_SCROLL), [
            low.set(half_height + var('top') - table('band_bottom')[band]),
            high.set(half_height + var('top') - table('band_top')[band]),
            when(low < -half_height, [low.set(-half_height)]),
            when(high > half_height, [high.set(half_height)]),
            when(high > low, [
                var('left').set(floor(floor(camera_left) * table('band_rate')[band] / 64
                                      + (V.stage_ticks * table('band_drift')[band] + table('band_bias')[band]) / 32)
                                + (0x1880 if act == 1 else 0) + 160 - view['halfWidth']),
                *band_water(act, var, clip_draw),
            ]),
            band.change(1),
        ]),
    ]
    scroll_bands = procedure(
        prefix + '_scroll_bands', render, label='scroll scenery bands',
        comment=('ICZ1_IntroDeform rates are in 64ths of camera X. Drift and fractional bias use 32nds of a pixel.'
                 if act == 1 else
                 'ICZ2_InDeform uses symmetric layers from half camera speed at the edges to a quarter in the center.'),
    )
    return call(scroll_bands['id']), procedure(clip_draw, draw, label='stamp clipped scenery rows'), scroll_bands


def band_water(act, var, clip_draw):
    if act == 1:
        return [call(clip_draw)]
    surface = V.s3k_water_visual_y - V.camera_y
    low, high = var('band_low'), var('band_high')
    return [
        var('row_scene').set(var('scene')),
        when(high > surface, [
            var('band_saved_low').set(low),
            when(low < surface, [low.set(surface)]),
            call(clip_draw),
            low.set(var('band_saved_low')),
        ]),
        when(low < surface, [
            when(high > surface, [high.set(surface)]),
            var('row_scene').set(var('wet_scene')),
            call(clip_draw),
        ]),
    ]


def scenery_layers(var, table, stamp, widths, colours):
    """Stamp the animated banks and crystal overlays for the selected chunk."""
    layers = []
    for bank in range(len(widths)):
        layers += [var('start').set(table(f'bank{bank}')[var('slot')]),
                   when(var('start') > 0, [var('image').set(table('frames')[var('start') + var(f'phase{bank}')]),
                                           when(var('image') > 0, stamp(var('x'), var('y'), var('image')))])]
    colour_draw = []
    # start counts camera phases from the chunk's first; each holds a costume per colour step & one place in the chunk
    for series, turn, stride, step in colours:
        colour_draw.extend([var('start').set(table(series)[var('pattern') + 1]),
                            when(var('start') > 0, [
                                *turn, var('image').set(table(series + '_frames')[(var('start') - 1) * stride + step + 1]),
                                when(var('image') > 0, stamp(var('x') + table(series + '_left')[var('start')],
                                                             var('y') - table(series + '_top')[var('start')],
                                                             var('image'))),
                            ])])
    return layers, colour_draw


def scenery_chunk_lookup(act, layout, var, table, indoor, avalanche):
    # the outdoor opening occupies the four chunks starting at background column 49
    col = var('column') % len(layout[0])
    start_col = [var('col').set(col)]
    if act == 1:
        start_col += [when(~indoor & ~avalanche, [var('col').set(OPENING_COLUMNS.start + (var('column') - OPENING_COLUMNS.start) % len(OPENING_COLUMNS))])]
    else:
        start_col += [when(~indoor, [var('col').set(var('column') % 4)])]
    tile = table('layout')[(var('row') % len(layout)) * len(layout[0]) + var('col') + 1]
    select_chunk = [var('pattern').set(tile)]
    if act == 1:
        outside = (var('column') < 0) | ~(var('column') < len(layout[0]))
        select_chunk.append(when(avalanche & outside, [var('pattern').set(0)]))
    return start_col, select_chunk


def scenery_row_palette(act, var, variants, view):
    row_scene = [var('row_scene').set(var('scene'))]
    if act == 2:
        below_water = ~(var('y') + V.camera_y > V.s3k_water_visual_y)
        screen_underwater = ~(V.s3k_water_visual_y - V.camera_y < view['height'] / 2)
        row_scene.append(when(below_water | screen_underwater, [
            var('row_scene').set(variants.index('wet')),
        ]))
    return row_scene


def background(c, act, section, parts):
    data = section['scenery']
    layout = data['layout']
    name, prefix = f'IceCap Act {act} Scenery', f'icz{act}_scenery'
    widths = bank_widths(data['chunks'])
    if act == 1:
        data, art = opening_art(section, c['blank'])
    else:
        art = art_list(shared_crystals(section['background']), c['blank'])
    tables, colours, variants = scenery_tables(section, data, art, widths, prefix)

    def var(n):
        return V[prefix + '_' + n]

    def table(n):
        return L[prefix + '_' + n]

    tables.update(band_tables(act))
    declarations = [list_(prefix + '_' + n, values) for n, values in tables.items()]
    view = c['view']
    stamp = stamper(view)
    columns, rows = math.ceil(view['width']/128)+1, math.ceil(view['height']/128)+1
    left, top = V.camera_x - 160, 0 - V.camera_y - 112
    indoor = var('scene').eq(1)
    avalanche = ~indoor & V.icz_entry_snow_active if act == 1 else None
    banded = ~indoor & ~avalanche if act == 1 else indoor
    start_col, select_chunk = scenery_chunk_lookup(act, layout, var, table, indoor, avalanche)
    row_scene = scenery_row_palette(act, var, variants, view)
    slot = var('pattern') * len(variants)
    draw_chunk = prefix + '_stamp_chunk'
    paint = [*select_chunk, var('slot').set(slot + var('row_scene') + 1), call(draw_chunk)]
    extra_procedures, band_locals = [], []
    sky_image = art['number'](data['sky'])
    if act == 2:
        sky_image += (art['number'](data['seamSky']) - sky_image) * var('scene').eq(2)
    sky = stamp(var('x'), var('y'), sky_image)
    sky_row = (~indoor) & (var('row') < 0)
    band_paint = [when(sky_row, sky, else_=paint)]
    if act == 2:
        declarations.append(list_(prefix + '_ripple', RIPPLE_DELTAS))
        band_locals = ['band_line', 'band_height', 'band_left', 'water_phase', 'water_drift']
        extra_procedures = outdoor_deformation(prefix, view, columns, var, table, paint)
    draw_band_row = prefix + '_stamp_band_row'

    def paint_row(body):
        return [
            var('column').set(floor(var('left') / 128)), var('x').set(0 - view['halfWidth'] - var('left') % 128),
            repeat(columns, [*start_col, *body, var('x').change(128), var('column').change(1)]),
        ]

    bands, clip_bands, scroll_bands = scenery_bands(act, view, var, table, prefix)
    extra_procedures += [scroll_bands, clip_bands, procedure(draw_band_row, paint_row(band_paint), label='stamp scenery band row')]
    band_locals += ['band', 'band_low', 'band_high', 'band_rows']
    wet_scene = [var('wet_scene').set(variants.index('wet'))] if act == 2 else []
    paint_regular = paint_row(band_paint)
    if act == 2:
        band_locals += ['wet_scene', 'band_saved_low']
        paint_regular = [when(sky_row, paint_row(sky), else_=[call(prefix + '_deform_water')])]
    draw = [
        var('scene').set(scene_number(act)), *wet_scene, *scenery_scroll(act, widths, var, left, top, indoor, avalanche),
        var('top').change(112 - view['height'] / 2),
        when(banded, [row_scene if act == 1 else [], bands], else_=[
            var('left').change(160 - view['halfWidth']),
            var('row').set(floor(var('top') / 128)), var('y').set(view['height'] / 2 + var('top') % 128),
            repeat(rows, [*row_scene, *paint_regular, var('row').change(1), var('y').change(-128)]),
        ]),
    ]
    render = [receive(prefix + '_render', 'background_render', [
        when(active() & detailed(), [for_act(c['acts'], act, draw)]),
    ])]
    if act == 1:
        overlay = [*select_chunk, var('image').set(table('avalanche')[var('pattern') + 1]),
                   when(var('image') > 0, stamp(var('x'), var('y'), var('image')))]
        render.append(receive(prefix + '_avalanche', 'zone_mid_render', [
            when(active() & detailed(), [for_act(c['acts'], act, [when(avalanche, [
                var('row').set(floor(var('top') / 128)), var('y').set(view['height'] / 2 + var('top') % 128),
                repeat(rows, [*paint_row(overlay), var('row').change(1), var('y').change(-128)]),
            ])])]),
        ]))
    locals_ = ['scene', 'row_scene', 'pattern', 'left', 'top', 'row', 'column', 'col', 'x', 'y', 'slot', 'start',
               'image', *band_locals, *[f'phase{i}' for i in range(len(widths))]]
    target = sprite(prefix, name, [*declarations, *[declare(prefix + '_' + n) for n in locals_]],
                    render, [], {'size': 200})
    shimmer = prefix + '_cycle_crystals'
    layers, colour_draw = scenery_layers(var, table, stamp, widths, colours)
    target['procedures'] += [
        *extra_procedures, procedure(shimmer, colour_draw, label=f'cycle act {act} crystal colours'),
        procedure(draw_chunk, [stamp(var('x'), var('y'), table('base')[var('slot')]), *layers,
                               when(var('row_scene').eq(1) & var('slot').eq(slot + 2), [call(shimmer)])]),
    ]
    parts['targets'].append(target)
    parts['media'].append({'targetName': name, 'entries': art['entries'], 'bitmapResolution': 2})


def create_world(c, decoded):
    held = []
    parts = {'targets': [], 'media': [], 'declarations': [], 'procedures': []}
    for act in c['acts']:
        section = c['catalog'] if act == 1 else c['catalog']['act2']
        held.append((act, section, terrain_hooks(act, section, decoded)))
        background(c, act, section, parts)
    terrain = terrain_acts(held, manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    for key in ('targets', 'media', 'declarations'):
        parts[key] = terrain[key] + parts[key]
    return parts
