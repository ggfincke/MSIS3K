# zones/flying-battery/world/world.py
# switch the airship cutaways in the same layout the tile sensors and terrain stamps read

import json
from pathlib import Path

from engine.core.acts import for_act
from engine.core.animate import animate_faster
from engine.core.blocks import L, V, call, declare, floor, list_, procedure, receive, repeat, scalar, when
from engine.core.fence import stamper
from engine.core.tables import read_table
from engine.player.characters import characters_live, source_radius
from engine.player.tiles import read_collision_data
from engine.world.shake import shake_scalars, shake_tables
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.flying_battery.bosses import encounters
from zones.flying_battery.manifest import manifest
from zones.flying_battery.transition import PRESS

ROOT = Path(__file__).resolve().parents[3] / manifest['decoded']
# the end boss's stamped flames, each a run of consecutive costumes
FLAMES = {
    'pilot': [f'swing-{n}' for n in range(4, 8)],
    'column': [f'boss-explosion-{n}' for n in range(6)],
    'plume': [f'burner-{n}' for n in range(5)],
}
# byte_70401: the laser's charge runs its strip & a gap from 11 ticks apart down to none
CHARGE = read_table('zones/flying-battery/assets/tables/world-world.json', 'CHARGE', tuple, 5)
# HScroll_table+$1FC moves the clouds $E00 a tick outside & $8000 beside the hull
OUTSIDE_DRIFT, HULL_DRIFT = 0xE00 / 65536, 0x8000 / 65536


def collision_data(act):
    return read_collision_data(decoded=manifest['decoded'], code='FBZ', act=act)


def details(act):
    root = ROOT / f'act{act}'
    return {
        'changes': json.loads((root / 'level.json').read_bytes())['layoutReplacements'],
        'background': json.loads((root / 'layout.json').read_bytes())['background']['rows'],
    }


def _crossings(act):
    x, y = V.fbz_at_x, V.fbz_at_y
    if act == 2:
        edge = (x < 0xE00) | (x > 0x1280)
        return [(edge & (y > 0xB0E), edge & ~(y > 0xAF2))]
    left = x < 0x1D80
    edge = (x < 0x2100) | (x > 0x2600)
    return [
        _split(x < 0xB00, x > 0x70A, y > 0xA0E, ~(x > 0x6F6), ~(y > 0x9F2)),
        _split(x < 0xC80, y < 0x1F2, x > 0x108A, ~(y < 0x20E), ~(x > 0x1076)),
        _split(x < 0x1880, x > 0x158A, y > 0xA0E, ~(x > 0x1576), ~(y > 0x9F2)),
        ((left & (x > 0x1C0A)) | (~left & (y < 0xF2)) | ~(x < 0x208A),
         (left & ~(x > 0x1BF6)) | (~left & (y > 0x10E) & (x < 0x2076))),
        (edge & (y < 0x172), edge & ~(y < 0x18E)),
        (y > 0x70E, ~(y > 0x6F2)),
    ]


def _split(left, first_out, second_out, first_in, second_in):
    return (left & first_out) | (~left & second_out), (left & first_in) | (~left & second_in)


def _outdoors(act):
    # FBZ1_BGChange1-6 & FBZ2_CheckBGChange move the sky at their own lines. +1 is outside, -1 inside & 0 the line itself
    x, y = V.fbz_at_x, V.fbz_at_y

    def below(line):
        return (y > line) * 1 - (y < line) * 1

    def above(line):
        return 0 - below(line)

    if act == 2:
        return [below(0xA40)]
    return [
        below(0x9C0 - 0xC0 * ~(x < 0xB00)), above(0x2C0 - 0x80 * ~(x < 0xC80)), below(0x9C0 - 0x80 * ~(x < 0x1880)),
        (y < 0x100) * ((x > 0x1B00) * 1 - (x < 0x1B00) * 1) + ~(y < 0x100) * above(0x1C0),
        above(0x240), below(0x640),
    ]


def _copy(act, rect, outside):
    stride = manifest['acts'][str(act)]['widthChunks']
    layout = L[f'act{act}_layout']
    width = rect['width']

    def start(pair):
        return pair[1] * stride + pair[0] + 1

    at = V.fbz_copy_at
    source = start(rect['indoors']['source'])
    delta = start(rect['outdoors']['source']) - source
    return [
        at.set(start(rect['destination'])), V.fbz_from.set(source + outside * delta),
        repeat(rect['height'], [
            repeat(width, [layout.replace(at, layout[V.fbz_from]), at.change(1), V.fbz_from.change(1)]),
            at.change(stride - width), V.fbz_from.change(stride - width),
        ]),
    ]


def _loaded(act, data):
    # the stage loads w/ a few chunks the stored indoor copies don't have. they stay until the first way out he takes
    layout, stride = data['collision']['layout'], data['collision']['widthChunks']
    cells = {}
    for region in data['changes'][:5]:
        for rect in region['copies']:
            x, y = rect['destination']
            cells.update({(y + dy) * stride + x + dx: chunk for dy, row in enumerate(rect['indoors']['rows'])
                          for dx, chunk in enumerate(row)})
    return [L[f'act{act}_layout'].replace(at + 1, layout[at]) for at, chunk in cells.items() if layout[at] != chunk]


def _restore(act, data, names):
    # Level clears Events_bg & reloads the layout. FBZ1_ScreenInit & FBZ1_BackgroundInit only start him outside by $180
    # Process_Sprites primes the bob before LevelLoop. the seamless swap keeps that object but restarts stage_ticks
    opened = V.fbz_opened
    # only a death keeps the tick count. begin_stage zeros it after loading the map
    previous = V.stage_ticks * (V.s3k_dead > 0) - 1
    restart = [call(f'fbz_{act}_drift'), V.fbz_drift_at.set(previous), V.fbz_bob.set(0)]
    if act == 2:
        # a pause restart loads the act before clearing the old transition state
        swapping = V.mode.eq('play') & V.s3k_transition_state.eq(3)
        restart = [when(swapping, [V.fbz_drift_at.set(-1)], else_=restart)]
    start = [opened.set((V.checkpoint_x < 0x180) * 1), V.fbz_region.set(6 * opened), call(names[4])] if act == 1 else []
    return [
        *restart, V.fbz_on_line.set(0), opened.set(0), [call(name) for name in names[:4]], _loaded(act, data),
        *start, V.fbz_outside.set(opened), V.fbz_drift_step.set(opened * OUTSIDE_DRIFT),
    ]


def _player_word_y():
    # FindFloor leaves the foot on the last clear pixel. the port's flat tile contact sits on the boundary instead
    feet = V.collision_radius - V.player_y
    on_floor = V.grounded & V.obj_standing.eq(0) & V.surface_angle.eq(0) & V.s3k_ground_y.eq(0 - feet)
    return floor(feet - source_radius(True) - on_floor)


def layout_procedures(act, data):
    # Events_bg+$00 holds the first region he enters until he leaves it, even where the next one overlaps
    # Events_bg+$02 is one flag for them all, so a way out of one can be answered by the way into another
    region_at, opened, x, y = V.fbz_region, V.fbz_opened, V.fbz_at_x, V.fbz_at_y
    picks, mods, skies, names, procs = [], [], [], [], []
    regions = zip(data['changes'], _crossings(act), _outdoors(act), strict=True)
    for i, (region, crossings, sky) in enumerate(regions, 1):
        # regions four and five both write the same two rectangles
        name = f'fbz_{act}_panel_{4 if act == 1 and i == 5 else i}'
        if name not in names:
            names.append(name)
            copies = [_copy(act, rect, opened) for rect in region['copies']]
            procs.append(procedure(name, [*copies, V.fbz_revision.change(1)], label=f'change airship section {act}.{i}',
                                   comment='Copy the stored indoor or outdoor chunks into the live collision map.'))
        x1, x2, y1, y2 = region['bounds']
        inside = ~(x < x1) & ~(x > x2) & ~(y < y1) & ~(y > y2)
        leave, enter = crossings
        picks.append(when(region_at.eq(0) & inside, [region_at.set(i)]))
        mods.append(when(region_at.eq(i), [when(inside, [
            when(opened.eq(0), [when(leave, [opened.set(1), call(name)])],
                 else_=[when(enter, [opened.set(0), call(name)])]),
        ], else_=[region_at.set(0)])]))
        # the background event runs after the screen event, so the sky already changes on the tick he comes in
        skies.append(when(region_at.eq(i), [V.fbz_copy_at.set(sky)]))
    side = V.fbz_copy_at
    outside = V.fbz_outside
    procs += [
        _drift(act),
        procedure(f'fbz_{act}_cutaways', [
            call(f'fbz_{act}_drift'), x.set(floor(V.player_x)), y.set(_player_word_y()),
            when(region_at.eq(0), picks, else_=mods),
            when(region_at > 0, [
                *skies, when(side.eq(0), [
                    when(~V.fbz_on_line & ~V.opt_flash, [outside.set(1 - outside)]),
                    V.fbz_on_line.set(1),
                ], else_=[V.fbz_on_line.set(0), outside.set((side > 0) * 1)]),
            ], else_=[V.fbz_on_line.set(0)]),
            V.fbz_drift_step.set(outside * OUTSIDE_DRIFT),
        ], label=f'check act {act} doorways',
            comment='The walls and sky use different crossing points. Switch the sky once on the line to avoid flashing. '
                    'With reduced flashing, wait until the player is across.'),
        procedure(f'fbz_{act}_restore', _restore(act, data, names), label=f'restore act {act} walls'),
    ]
    return procs


def _drift(act):
    # each tick adds the last one's step, since FBZ_Deform & FBZ2_CloudDeform draw the count before they raise it
    # a death stops FBZ_Deform but not the hull's clouds, so those also catch up on the ticks he spent falling
    ticks, at = V.stage_ticks, V.fbz_drift_at
    step = V.fbz_drift.change(V.fbz_drift_step)
    if act == 2:
        # checkpoint load has already reset fbz_phase. obj_boss_phase still holds the last live screen event
        hull = (V.fbz_phase > 2) | ((V.s3k_dead > 0) & (V.obj_boss_phase > 2))
        step = when(hull, [V.fbz_drift.change((ticks - at) * HULL_DRIFT)], else_=[step])
    return procedure(f'fbz_{act}_drift', [when(~at.eq(ticks), [step, V.fbz_bob.change(1), at.set(ticks)])],
                     label=f'drift the act {act} clouds',
                     comment='The clouds only drift while the sky is showing. They wait through the rooms and keep '
                             'their place across a retry. A second call in one tick adds nothing.')


def _hooks(act, data):
    layout = data['collision']['layout']
    width = data['collision']['widthChunks']
    variants = {}
    for region in data['changes']:
        for rect in region['copies']:
            x, y = rect['destination']
            for side in ('indoors', 'outdoors'):
                for dy, row in enumerate(rect[side]['rows']):
                    for dx, chunk in enumerate(row):
                        variants.setdefault((y + dy, x + dx), set()).add(chunk)
    if act == 2:
        for y in range(11, 15):
            for x in range(92, 112):
                variants[y, x] = {0}

    def row(get, put, _priority=None):
        return [put('base', floor(get('row') / 4) * width + 1)]

    def cell(get, put, _priority=None):
        chunk = L[f'act{act}_layout'][get('base') + floor(get('column') / 4)]
        return [put('lookup', chunk + 1)]

    return {
        'chunkAt': lambda r, c: layout[r * width + c],
        'drawnAt': lambda r, c: sorted(variants.get((r, c), ())),
        'locals': ['base'], 'clock': V.stage_ticks, 'row': row, 'cell': cell, 'key': [V.fbz_revision],
    }


def _bob():
    # Obj_FBZOutdoorBGMotion: Gradual_SwingOffset from $2800 & $80 rises first & turns every 161 ticks
    at = V.fbz_bob % 161
    return floor((1 - 2 * ((V.fbz_bob % 322) < 161)) * at * (161 - at) / 1024)


def _hull_left():
    # FBZ2_CloudDeform takes the lift's whole pixels off the camera, so a part of one rounds up
    return 0 - floor(0x2600 + V.fbz_hull_x - V.camera_x)


def _clouds(section, art, draw, at, view):
    # each slot samples a different horizontal scroll word and wraps on the original 512 x 256 plane
    # a wider view meets the plane's edge on screen, so it repeats the plane there
    x, y, right, down = at
    edge, low = view['halfWidth'] + 32, view['height'] / 2 + 12
    across, deep = -(-2 * edge // 512), int(-(-2 * low // 256))
    stamps = []
    shake = 0 - V.s3k_shake_y
    dx = _hull_left() - 160
    dy = 0 - V.camera_y - 112 - 0x300 + V.fbz_hull_y
    drift = V.fbz_drift + (V.stage_ticks - V.fbz_drift_at - 1) * HULL_DRIFT
    for left, top, frame, depth in section['clouds']:
        offset = dx * (4 + depth) / 64 + drift * (1 + depth) / 8
        stamps += [
            x.set((left - 204 + edge - floor(offset)) % 512 - edge + right),
            y.set(low - (top - 124 + low - floor((dy - shake) / 2) - shake + _bob()) % 256 - down),
            draw(x, y, art['number'](f'fbz2-cloud-{frame}')),
        ]
    return when((V.fbz_phase > 2) & detailed(), [
        down.set(0), repeat(deep, [right.set(0), repeat(across, [*stamps, right.change(512)]), down.change(256)]),
    ])


def _run(art, names):
    # consecutive costumes a frame number can index from the first
    numbers = [art['number'](name) for name in names]
    if numbers != list(range(numbers[0], numbers[0] + len(names))):
        raise ValueError('Flying Battery needs consecutive art for ' + names[0])
    return numbers[0]


def _flames(art, draw, at, clock):
    # nearest first: five boss explosions, then three burner plumes over a pilot flame
    x, y, step = at
    age = clock - 62 - 3 * step
    head = V.fbz_body_y + 40 - V.camera_y
    column = (age > 2) + (age > 5) + (age > 9) + (age > 14) + (age > 20)
    plume = (age > 2) + (age > 6) + (age > 11) + (age > 17)
    middle = V.fbz_body_x - V.camera_x
    return when(clock > 0, [
        when((clock > 2) & (clock < 67), [
            x.set(middle), y.set(head + 16),
            draw(x, y, _run(art, FLAMES['pilot']) + floor((clock - 3) / 4) % 4),
        ]),
        when((clock > 61) & (clock < 109), [
            step.set(encounters.lowest_flame(clock)),
            repeat(encounters.highest_flame(clock) - encounters.lowest_flame(clock) + 1, [
                x.set(middle - 8 * step.eq(5) + 8 * step.eq(6)), y.set(head + encounters.flame_height(step)),
                when(step < 5, [draw(x, y, _run(art, FLAMES['column']) + column)],
                     else_=[when(age < 25, [draw(x, y, _run(art, FLAMES['plume']) + plume)])]),
                step.change(1),
            ]),
        ]),
    ])


def _robot(art, draw, at):
    # the end boss has more parts than rows, so its chains, burner & flames are stamped here
    x, y, step = at
    body_x, body_y, ball_y = V.fbz_body_x, V.fbz_body_y, encounters.ball_y()
    chains = []
    for side, clamp in ((-1, V.fbz_left), (1, V.fbz_right)):
        chains += [step.set(1), repeat(4, [
            x.set(clamp + (body_x + 28 * side - clamp) * step / 4 - V.camera_x),
            y.set(ball_y + (body_y - 2 - ball_y) * step / 4 - V.camera_y),
            draw(x, y, art['number']('swing-2')), step.change(1),
        ])]
    return when(encounters.hanging(), [
        *chains, x.set(body_x - V.camera_x), y.set(body_y + 40 - V.camera_y), draw(x, y, art['number']('swing-3')),
        _flames(art, draw, at, V.fbz_burn), _flames(art, draw, at, V.fbz_ember),
    ])


def _background(c, act, data, section, parts):
    view, grid = c['view'], data['background']
    width = len(grid[0])
    robot = {'swing-2', 'swing-3', *(name for names in FLAMES.values() for name in names)} if act == 2 else ()
    entries = [*section['background'], *(entry for entry in c['catalog']['objects'] if entry['name'] in robot)]
    art = art_list(entries, c['blank'])
    numbers = [art['number'](f'fbz{act}-bg-{min(i // 4, 2)}-{n}') for row in grid for i, n in enumerate(row)]
    prefix = f'fbz{act}_sky'
    title = f'Flying Battery sky {act}'
    parts['declarations'].append(list_(prefix, numbers))
    locals_ = [prefix + '_' + name for name in ('left', 'top', 'x', 'y', 'column', 'row', 'base')]
    left, top, x, y, col, row, base = [V[name] for name in locals_]
    half = view['halfWidth']
    high = view['height'] / 2
    draw = stamper(view)
    source = [
        left.set(floor((V.camera_x - 160) / 4) + 160 - half),
        top.set(floor((0 - V.camera_y - 112) * 31 / 64) + 112 - high), base.set(0),
        when(V.fbz_outside, [
            base.set(4), top.set(0x16 + 112 - high + _bob()),
            left.set(floor((V.camera_x - 160) / 16 + V.fbz_drift) + 160 - half),
        ]),
    ]
    if act == 2:
        source.append(when(V.fbz_phase > 2, [
            base.set(8), left.set(_hull_left() - half),
            top.set(floor(0 - V.camera_y - 0x300 + V.fbz_hull_y) - high),
        ]))
    slot = row % len(grid) * width + base + col % 4 + 1
    if act == 2:
        slot = slot + (base.eq(8) * ((col - 8) % (width - 8) - col % 4))
    script = [
        *source, row.set(floor(top / 128)), y.set(high + top % 128),
        repeat(int(view['height'] // 128) + 2, [
            col.set(floor(left / 128)), x.set(0 - half - left % 128),
            repeat(int(view['width'] // 128) + 2, [
                draw(x, y, L[prefix][slot]), x.change(128), col.change(1),
            ]),
            y.change(-128), row.change(1),
        ]),
        [_clouds(section, art, draw, (x, y, left, top), view), _robot(art, draw, (x, y, col))] if act == 2 else [],
    ]
    # the hull supplies the deck art even after the arena's foreground chunks are cleared
    visible = detailed() | (V.fbz_phase > 2) if act == 2 else detailed()
    render = when(active() & visible, [for_act(c['acts'], act, script)])
    parts['targets'].append(sprite(prefix, title, [declare(name) for name in locals_], [
        receive(prefix + '_render', 'background_render', [render]),
    ], [], {'size': 200}))
    parts['media'].append({'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2})


def create_world(c, decoded):
    held = []
    parts = {'targets': [], 'media': [], 'procedures': [],
             'declarations': [*(scalar('fbz_' + name) for name in ('opened', 'at_x', 'at_y', 'bob', 'drift', 'drift_step')),
                              scalar('fbz_drift_at', -1), scalar('fbz_on_line')]}
    for act in c['acts']:
        section = c['catalog'] if act == 1 else c['catalog']['act2']
        data = decoded[f'act{act}']
        if act == 2:
            layout = data['collision']['layout']
            shaft = [layout[y * 126 + x] for y in range(11, 15) for x in range(92, 112)]
            strip = animate_faster(CHARGE, 5)['frames'][1:]
            parts['declarations'] += [list_('fbz_shaft', shaft),
                                      list_('fbz_hull', [n for row in data['background'] for n in row]),
                                      list_('fbz_strip', [int(frame == 5) for frame in strip]),
                                      *shake_tables(), *shake_scalars()]
        else:
            # gapsule's two mounts & the five links on each (bosses/encounters.py)
            parts['declarations'] += [list_('fbz_arm_' + name, [0] * 12) for name in encounters.ARM_FIELDS]
        held.append((act, section, _hooks(act, data)))
        _background(c, act, data, section, parts)
    terrain = terrain_acts(held, manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    for key in ('targets', 'media', 'declarations'):
        parts[key] += terrain[key]
    return parts


def _rising():
    return V.fbz_phase.eq(4) & (V.fbz_hull_y < 0x5D0)


def tile_layer(acts):
    if 2 not in acts:
        return {}
    # FBZ2_CloudDeform places the hull at ($2600,$300) plus the camera displacement
    x, y = V.fbz_bg_x, V.fbz_bg_y
    hull = [
        x.set(floor((V.s3k_probe_x - 0x2600 - V.fbz_hull_x) / 16)),
        y.set(floor((0 - V.s3k_probe_y - 0x300 + V.fbz_hull_y) / 16)),
        # keep the shifted origin even on a miss so a cached empty cell can't straddle the hull edge
        V.s3k_tile_x.set(x + (0x2600 + V.fbz_hull_x) / 16),
        V.s3k_tile_y.set(y + (0x300 - V.fbz_hull_y) / 16),
        when((x > 63) & (x < 296) & (y > -1) & (y < 96), [
            V.s3k_tile_chunk.set(L.fbz_hull[floor(y / 8) * 37 + floor(x / 8) + 1]),
            V.s3k_tile_word.set(L.act2_chunk_tiles[V.s3k_tile_chunk * 64 + y % 8 * 8 + x % 8 + 1]),
        ], else_=[V.s3k_tile_chunk.set(0), V.s3k_tile_word.set(0)]),
    ]
    return {'tileLayer': {'shiftedCells': True, 'secondLayer': {'act': 2, 'active': _rising(), 'read': hull}}}


def physics(acts, view):
    if 2 not in acts:
        return {}
    # loc_86334 writes player one's pad for the next tick. player two's is only shut, so the cpu still walks him
    run = V.fbz_phase.eq(8) & (V.s3k_transition_ticks > 0)
    if characters_live(view):
        run = run & V.s3k_p2_pass.eq(0)
    escape = [when(run, [
        V.input_axis.set(1), V.facing.set(1), V.s3k_held_right.set(1),
        when(V.fbz_wait > 0, [V.s3k_held_jump.set(1), V.edge_z.set(V.fbz_wait.eq(PRESS) * 1)]),
    ])]
    # sub_F846 tests the pixel 4 above the source centre. the rising deck kills a grounded rider it buries in a ceiling
    head = V.player_y - V.collision_radius + source_radius(characters_live(view)) + 4
    crushed = V.s3k_probe_solid & (V.s3k_probe_solidity > 1)
    return {**tile_layer(acts), 'sampleInput': escape, 'afterMotion': [when(_rising() & V.grounded, [
        V.s3k_probe_x.set(V.player_x), V.s3k_probe_y.set(head), call('s3k_tile_point'),
        when(crushed, [
            call('physics_respawn'), when(V.s3k_p2_pass.eq(0), [V.s3k_death_cause.set('crush')])
            if characters_live(view) else V.s3k_death_cause.set('crush'),
        ]),
    ])]}
