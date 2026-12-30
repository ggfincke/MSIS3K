# zones/death-egg/world.py
# share the breakable floor cells between the terrain passes and sensors, and scroll the arena hull separately

import json
from pathlib import Path

from engine.core.blocks import L, V, abs_, declare, floor, list_, receive, repeat, when
from engine.core.fence import stamper
from engine.player.tiles import read_collision_data
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.death_egg.manifest import manifest
from zones.death_egg.objects.bosses import BLAST, BLAST_END, COVER, EXPOSED, FALLING

ROOT = Path(__file__).resolve().parents[2] / manifest['decoded']
CHANGES = {1: {(5, 110): 0xBD}, 2: {(14, 1): 0xD7, (14, 2): 0xDC, (14, 3): 0xD7, (6, 107): 0xBC}, 3: {}}


def collision_data(act):
    data = read_collision_data(decoded=manifest['decoded'], code='DEZ', act=act)
    if act == 3:
        # the level layout is a sprite plane here. Obj_5A7C8 and Obj_5A872 supply the only footing
        data['layout'] = [0] * len(data['layout'])
    return data


def details(act):
    return {'background': json.loads((ROOT / f'act{act}/layout.json').read_bytes())['background']['rows']}


def change(act, data, *, restore=False, launch=False):
    width = data['widthChunks']
    writes = []
    if restore and act != 3:
        # checkpoint_load runs inside dead_respawn. a normal hold ends before the clock increment,
        # time over after it (the 60-tick hold never counted down). loading the next act keeps the clock
        writes.append(when(V.s3k_dead.eq(2), [
            V.dez_art_start.set(V.presentation_ticks + V.s3k_dead_ticks.eq(0)),
        ]))
    for (row, column), chunk in CHANGES[act].items():
        if restore or (act == 2 and row == 14) == launch:
            index = row * width + column
            writes.append(L[f'act{act}_layout'].replace(index + 1, data['layout'][index] if restore else chunk))
    return [*writes, V.dez_revision.change(1)]


def _colours(act, tick):
    # loc_593ec overwrites both cycles after animate_palette. stage tick 1 draws that load, then each
    # bank stays at its load colour until its own next write, even if the other has already changed
    def cycling(period):
        live = ~(tick < 0) & ~V.opt_flash
        return live & (V.stage_ticks > tick % period + 1) if act == 2 else live

    # presentation_ticks survives the seamless switch. a fresh start clears the respawn count
    # and ignores the previous run's checkpoint origin
    return [
        V.dez_tile_tick.set(V.presentation_ticks - V.dez_art_start * (V.s3k_respawns > 0)),
        tick.set(V.dez_tile_tick - 23),
        when(cycling(5), [V.dez_lamp_tick.set(tick % 60)], else_=[V.dez_lamp_tick.set(50 if act == 1 else 60)]),
        when(cycling(20), [V.dez_panel.set(2 - abs_(floor(tick / 20) % 4 - 2))],
             else_=[V.dez_panel.set(1 if act == 1 else 0)]),
    ]


def _hooks(act, data):
    width, layout = data['widthChunks'], data['layout']

    def row(get, put, _priority=None):
        return [put('base', floor(get('row') / 4) * width + 1)]

    def cell(get, put, _priority=None):
        chunk = L[f'act{act}_layout'][get('base') + floor(get('column') / 4)]
        return [put('lookup', chunk * 3 + V.dez_panel + 1 if act != 3 else chunk + 1)]

    hooks = {
        'chunkAt': lambda r, c: layout[r * width + c],
        'drawnAt': lambda r, c: [CHANGES[act][r, c]] if (r, c) in CHANGES[act] else [],
        'locals': ['base'], 'row': row, 'cell': cell, 'key': [V.dez_revision],
    }
    if act != 3:
        hooks['clock'] = V.dez_tile_tick
        hooks['clocks'] = {'pal-12-1': V.dez_lamp_tick}
        hooks['key'].append(V.dez_panel)
    return hooks


def _laser_art(number):
    # the thinnest beam leaves both top chunks unchanged
    costumes = [number(chunk, 0 if phase == 1 and chunk in (3, 27) else phase)
                for chunk in (3, 9, 27, 28) for phase in range(1, 5)]
    return [list_('dez_laser_art', costumes), declare('dez_laser_phase'), declare('dez_laser_x')]


def _laser(draw, x, y, right):
    # byte_81397 widens the beam for 1, 2, 3 and 4 ticks, then narrows it for 2, 3 and 4
    tick = COVER - BLAST
    phase, column, art = V.dez_laser_phase, V.dez_laser_x, L.dez_laser_art
    return [
        phase.set(1 + ((tick > 0) & (tick < 15)) + ((tick > 2) & (tick < 12)) + ((tick > 5) & (tick < 10))),
        draw(x + 256, y, art[phase]), draw(x + 256, y - 128, art[phase + 4]),
        column.set(x + 384),
        repeat(5, [
            when(column < right, [
                when(phase > 1, [draw(column, y, art[phase + 8])]),
                draw(column, y - 128, art[phase + 12]),
            ]),
            column.change(128),
        ]),
    ]


def _hull(draw, number, right):
    x, y = V.dez_boss_x - V.camera_x - 192, V.dez_boss_y - V.camera_y + 128

    def plane(chunks):
        return [draw(x + i % 3 * 128, y - i // 3 * 128, number(chunk)) for i, chunk in enumerate(chunks)]

    # sub_5A76C selects the side view for boarding and the core. the front view carries the hands.
    front = V.dez_phase.eq(1) | (V.dez_phase.eq(2) & ~V.dez_turned)
    cockpit = when(V.dez_phase.eq(0) & (V.dez_time < 177), [
        draw(x + 128, y, number(2)),
    ], else_=[draw(x + 128, y, number(26))])
    # loc_5a696 swaps the right column on four hatch events. destruction prevents another hatch event,
    # so the sinking hull keeps the pair active on the killing tick: (3, 9) while open or (3, 6) while closing
    # loc_80584 clears the laser on the tick after a killing hit
    firing = (V.dez_phase.eq(3) | (FALLING & V.dez_time.eq(0))) & (COVER > BLAST - 1) & (COVER < BLAST_END)
    hatch = when((V.dez_phase.eq(3) | FALLING) & (COVER > 0), [
        draw(x + 256, y, number(3)),
        when(EXPOSED, [draw(x + 256, y - 128, number(9))], else_=[draw(x + 256, y - 128, number(6))]),
    ], else_=[draw(x + 256, y, number(7)), draw(x + 256, y - 128, number(8))])
    return when((V.dez_phase < 4) | FALLING, [
        when(front, plane([10, 15, 11, 12, 13, 14]), else_=[
            draw(x, y, number(1)), cockpit, draw(x, y - 128, number(4)), draw(x + 128, y - 128, number(5)),
            when(firing, _laser(draw, x, y, right), else_=[hatch]),
        ]),
    ])


def _background(c, act, section, grid, parts):
    view = c['view']
    art = art_list(section['background'], c['blank'])
    prefix, title = f'dez{act}_sky', f'Death Egg backdrop {act}'
    draw = stamper(view)

    def number(chunk, phase=0):
        suffix = f'-p{phase}' if phase else ''
        return art['number'](f'dez{act}-bg-{chunk}{suffix}')

    if act == 3:
        # DEZ3_ScreenInit / sub_5A508 keep the upper vista fixed (HScroll_table+$008 = 0) and track vertical shake
        vista = [draw(-160 + col * 128, 0 - V.camera_y - r * 128, number(grid[r][col]))
                 for r in range(2) for col in range(3)]
        render = when(active() & V.s3k_act.eq(act), [when(detailed(), vista), _hull(draw, number, view['halfWidth'])])
        parts['targets'].append(sprite(prefix, title, _laser_art(number), [
            receive(prefix + '_render', 'background_render', [render]),
        ], [], {'size': 200}))
        parts['media'].append({'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2})
        return

    phases = 4 if act == 1 else 1
    costumes = [number(n, phase) for phase in range(phases) for row in grid for n in row]
    parts['declarations'].append(list_(prefix, costumes))
    local = [prefix + '_' + name for name in ('left', 'x', 'y', 'column', 'row', 'palette_tick')]
    left, x, y, column, row, tick = [V[name] for name in local]
    slot = row % len(grid) * len(grid[0]) + column % len(grid[0]) + 1
    select = []
    if act == 1:
        local.append(prefix + '_offset')
        offset = V[prefix + '_offset']
        select = [offset.set(0), when(~(tick < 0) & ~V.opt_flash, [
            offset.set((3 - abs_(floor(tick / 16) % 6 - 3)) * (len(grid) * len(grid[0]))),
        ])]
        slot = slot + offset
    half = view['halfWidth']
    script = [
        *_colours(act, tick),
        when(detailed(), [
            *select,
            left.set(160 - half), row.set(-1), y.set(240),
            repeat(4, [
                column.set(floor(left / 128)), x.set(0 - half - left % 128),
                repeat(view['width'] // 128 + 2, [
                    draw(x, y, L[prefix][slot]),
                    x.change(128), column.change(1),
                ]),
                y.change(-128), row.change(1),
            ]),
        ]),
    ]
    render = when(active() & V.s3k_act.eq(act), script)
    parts['targets'].append(sprite(prefix, title, [declare(name) for name in local], [
        receive(prefix + '_render', 'background_render', [render], comment=(
            'Set both terrain passes even on low detail. Tiles run once before the 22 fade ticks. '
            'The palette starts on the next tick. Both clocks survive the act switch and restart after death. '
            'Reduced flashing holds the loaded colours while tiles keep moving.'
        )),
    ], [], {'size': 200}))
    parts['media'].append({'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2})


def create_world(c, decoded):
    held = []
    parts = {'targets': [], 'media': [], 'declarations': [], 'procedures': []}
    parts['declarations'] += [declare('dez_' + field) for field in ('art_start', 'tile_tick', 'lamp_tick', 'panel')]
    for act in c['acts']:
        section = c['catalog'] if act == 1 else c['catalog'][f'act{act}']
        data = decoded[f'act{act}']
        held.append((act, section, _hooks(act, data['collision'])))
        _background(c, act, section, data['background'], parts)
    terrain = terrain_acts(held, manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    for key in ('targets', 'media', 'declarations'):
        parts[key] += terrain[key]
    return parts
