# zones/sky-sanctuary/world/world.py
# scroll the sky and switch the final tower in both terrain and collision

import json
from pathlib import Path
import struct

from engine.core.acts import for_act
from engine.core.animate import RANDOM_RESEED
from engine.core.blocks import L, V, declare, floor, list_, receive, repeat, when
from engine.core.fence import stamper
from engine.core.tables import read_table
from engine.player.tiles import read_collision_data
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.sky_sanctuary.manifest import manifest

ROOT = Path(__file__).resolve().parents[3] / manifest['decoded']
# loc_57360 swaps the last three chunks in the first two rows. keep the original bank intact for retries
TOWER = {(row, 51 + col): 235 + 3 * row + col for row in range(2) for col in range(3)}


def collision_data(act):
    data = read_collision_data(decoded=manifest['decoded'], code='SSZ', act=act)
    if act == 1:
        path = ROOT / 'act1/art/custom'
        chunks = (path / 'chunks/combined.bin').read_bytes()
        layout = json.loads((path / 'layout.json').read_bytes())['foreground']['rows']
        if len(data['tiles']) != 235 * 64 or [layout[y][x] for y, x in TOWER] != list(range(4, 10)):
            raise ValueError('Unexpected SSZ spiral tower layout')
        data['tiles'].extend(struct.unpack_from('>384H', chunks, 4 * 128))
    return data


def details(act):
    grid = json.loads((ROOT / f'act{act}/layout.json').read_bytes())
    return {'background': grid['background']['rows']}


def tower(data, raised):
    layout = data['collision']['layout']
    return [L.act1_layout.replace(y * 54 + x + 1, chunk if raised else layout[y * 54 + x])
            for (y, x), chunk in TOWER.items()]


def _hooks(act, data):
    grid = data['collision']
    width = grid['widthChunks']

    def row(get, put, _priority=None):
        return [put('base', floor(get('row') / 4) % (grid['height'] // 128) * width + 1)]

    def cell(get, put, _priority=None):
        chunk = L[f'act{act}_layout'][get('base') + floor(get('column') / 4)]
        return [put('lookup', chunk + 1)]

    return {
        'chunkAt': lambda r, c: grid['layout'][r * width + c],
        'drawnAt': lambda r, c: [TOWER[r, c]] if act == 1 and (r, c) in TOWER else [],
        'locals': ['base'], 'clock': V.stage_ticks, 'row': row, 'cell': cell, 'key': [V.ssz_tower],
    }


def island_swing():
    # loc_57B76 rocks the background islands 32 pixels each way, 257 ticks at a time. positive lifts them
    beat = V.stage_ticks % 257
    return floor(beat * (257 - beat) / 512 * (1 - 2 * (floor(V.stage_ticks / 257) % 2)))


def _ruins_scroll(view, names):
    # sub_579F0 pins the islands to the map outside $800 to $EFF, where sub_57A60 scrolls the cloud bank instead
    left, top, base, column, row, far = [V[name] for name in names]
    half, high = view['halfWidth'], view['height'] / 2
    native = floor(0 - V.camera_y) - 112
    pace = L.ssz1_sky_pace[row + 1]
    drift = V.stage_ticks * 5 / 256
    start = [
        far.set(((native > 0x7FF) & (native < 0xF00)) * 1),
        when(far.eq(1), [
            top.set(floor((native + floor(island_swing() / 2) - 0x800) / 2) + 0xA0 - (high - 112)),
        ], else_=[
            left.set(floor(V.camera_x) - half), top.set(native - (high - 112) + 0x180),
            # the final arena's islands stay still & line up with the map
            when(V.camera_x - 160 < 0x1800, [left.change(0x28), top.change(island_swing() - 0x20)]),
        ]),
    ]
    # the source splits the bank into 30 strips. whole chunks take the mean speed of the strips they cover
    each_row = [
        when(far.eq(1), [
            left.set(floor(pace * (V.camera_x - 160) / 32 + (pace + 0.5) * drift) - (half - 160)),
        ]),
        # the map repeats every 32 rows & only the first 22 hold chunks. the rest is open sky, like row 0
        base.set((row % 32 < 22) * (row % 32) * 60 + 1),
    ]
    return start, each_row, base + far * (56 + column % 4) + (1 - far) * (column > 0) * column


def _cloud_swings(count):
    # loc_57BB2 seeds $30(a0) via Random_Number (& $FFF + $C00) before Gradual_SwingOffset($1C00, $80)
    seed, swings = 0, []
    for _ in range(count):
        if (seed & 0xFFFF) == 0:
            seed = RANDOM_RESEED
        product = (seed * 41) & 0xFFFFFFFF
        low = product & 0xFFFF
        high = (low + (product >> 16)) & 0xFFFF
        seed = (high << 16) | low
        vel = (high & 0xFFF) + 0xC00
        pos, cur, turn = 0, vel, 0
        while True:
            turn += 1
            pos += cur
            if pos <= 0:
                break
            cur -= 0x80
        swings.append((vel, turn))
    return swings


def _roaming_clouds(c, art, prefix, parts):
    # SSZ1_ScreenInit, word_58758, sub_5758A & loc_57BB2/57BF6: five foreground clouds on a 512x256 torus
    view = c['view']
    clouds = read_table('zones/sky-sanctuary/assets/tables/world-sky-clouds.json', 'ROAMING_CLOUDS', tuple, 5)
    swings = _cloud_swings(len(clouds))
    parts['declarations'].extend([
        list_('ssz1_cloud_base_y', [row[0] for row in clouds]),
        list_('ssz1_cloud_start_x', [row[1] for row in clouds]),
        list_('ssz1_cloud_speed', [row[2] for row in clouds]),
        list_('ssz1_cloud_costume', [art['number'](f'ssz1-roaming-{row[3]}') for row in clouds]),
        list_('ssz1_cloud_init_vel', [vel for vel, _ in swings]),
        list_('ssz1_cloud_turn', [turn for _, turn in swings]),
    ])
    names = [prefix + '_cloud_' + name
             for name in ('slot', 'scroll_x', 'scroll_y', 'turn', 'step', 'beat', 'swing', 'x', 'y', 'costume')]
    slot, scroll_x, scroll_y, turn, step, beat, swing, x, y, costume = [V[name] for name in names]
    pad_x, pad_y = view['halfWidth'] + 48, int(view['height'] // 2) + 16
    draw = stamper(view)

    def stamp_row(draw_y):
        return [
            when(x > -pad_x, [draw(x, draw_y, costume)]),
            when(x + 512 < pad_x, [draw(x + 512, draw_y, costume)]),
        ]

    script = [
        scroll_x.set(floor((floor(V.camera_x - V.s3k_shake_x) - 160) * 5 / 4) + V.s3k_shake_x),
        scroll_y.set(floor((floor(V.s3k_shake_y - V.camera_y) - 112) * 5 / 4)
                     + floor(island_swing() * 5 / 8) - V.s3k_shake_y),
        slot.set(len(clouds)),
        repeat(len(clouds), [
            turn.set(L.ssz1_cloud_turn[slot]),
            when(V.stage_ticks < turn, [
                swing.set(floor((V.stage_ticks * L.ssz1_cloud_init_vel[slot]
                                 - 64 * V.stage_ticks * (V.stage_ticks - 1)) / 65536)),
            ], else_=[
                step.set(V.stage_ticks - turn),
                beat.set(step % 113),
                swing.set(floor(beat * (113 - beat) / 1024 * (2 * (floor(step / 113) % 2) - 1))),
            ]),
            x.set((floor(L.ssz1_cloud_start_x[slot] - V.stage_ticks * L.ssz1_cloud_speed[slot] / 65536)
                   - scroll_x + (pad_x - 208)) % 512 - pad_x),
            y.set(pad_y - ((L.ssz1_cloud_base_y[slot] + swing - scroll_y + (pad_y - 128)) % 256)),
            costume.set(L.ssz1_cloud_costume[slot]),
            when(y < pad_y, stamp_row(y)),
            when(y - 256 > -pad_y, stamp_row(y - 256)),
            slot.change(-1),
        ]),
    ]
    comment = ('Stamp the five roaming clouds in front of terrain and actors, below the HUD. '
               'Parallax runs at 1.25x unshaken camera plus half of 1.25x island swing, keeping shake at 1x. '
               'The 512x256 source plane tiles across wider and taller views so clouds never pop inside the edges.')
    render = when(active() & detailed(), [for_act(c['acts'], 1, script)])
    return names, [receive('ssz1_clouds_render', 'boss_bubble_front_render', [render], comment=comment)]


def _floating_island(c, art, prefix):
    # sub_58D3E, sub_58FBC & loc_59078: Plane B high-priority island fixed at BG X $5E, sinking $11B/65536 px/tick
    view = c['view']
    island_left = art['number']('ssz2-island-8')
    island_right = art['number']('ssz2-island-9')
    names = [prefix + '_island_' + name for name in ('armed', 'origin', 'sink', 'y')]
    armed, origin, sink, y = [V[name] for name in names]
    draw = stamper(view)
    # keep the sink clock synced even under low detail so toggling detail back on keeps the right altitude
    update_sink = when(V.ssz_phase.eq(0), [
        armed.set(0), sink.set(0),
    ], else_=[
        when(armed.eq(0) | (V.stage_ticks < origin), [
            origin.set(V.stage_ticks - V.ssz_time),
            when(origin < 0, [origin.set(0)]),
            armed.set(1),
        ]),
        sink.set(floor((V.stage_ticks - origin) * 0x11B / 65536)),
    ])
    script = [
        update_sink,
        when(detailed(), [
            y.set(-1048 - V.camera_y - sink),
            when((y > -180) & (y < 308), [
                draw(-126, y, island_left),
                draw(2, y, island_right),
            ]),
        ]),
    ]
    comment = ('Stamp Angel Island between low and high terrain at native screen X 34 and 162. '
               'Once the arena locks, sink by 283/65536 px per 60 Hz tick without per-line shear deformation.')
    render = when(active(), [for_act(c['acts'], 2, script)])
    reset = [armed.set(0), origin.set(0)]
    return names, [
        receive('ssz2_island_reset', 'stage_load', reset),
        receive('ssz2_island_render', 'zone_mid_render', [render], comment=comment),
    ]


def _sky(c, act, data, section, parts):
    view, grid = c['view'], data['background']
    used = ({f'ssz1-bg-{n}' for chunks in grid for n in chunks} | {'ssz1-roaming-1', 'ssz1-roaming-2'}
            if act == 1 else {'ssz2-bg-3', 'ssz2-island-8', 'ssz2-island-9'})
    art = art_list([entry for entry in section['background'] if entry['name'] in used], c['blank'])
    prefix = f'ssz{act}_sky'
    title = f'Sanctuary sky {act}'
    names = [prefix + '_' + name for name in ('left', 'top', 'base', 'column', 'row', 'far', 'x', 'y')]
    left, top, _base, column, row, _far, x, y = [V[name] for name in names]
    half, high = view['halfWidth'], view['height'] / 2
    draw = stamper(view)
    if act == 1:
        parts['declarations'].extend([
            list_(prefix, [art['number'](f'ssz1-bg-{n}') for chunks in grid for n in chunks]),
            list_(prefix + '_pace', [1.5] * 4 + [4, 4, 14.25, 6] + [6] * 4),
        ])
        start, each_row, slot = _ruins_scroll(view, names[:6])
        chunk = L[prefix][slot]
        extra_names, extra_scripts = _roaming_clouds(c, art, prefix, parts)
    else:
        # sub_58D3E shows only open sky here, apart from the distant island, which draws over the low terrain
        start, each_row, chunk = [left.set(0 - half), top.set(0 - high)], [], art['number']('ssz2-bg-3')
        extra_names, extra_scripts = _floating_island(c, art, prefix)
    script = [
        *start, row.set(floor(top / 128)), y.set(high + top % 128),
        repeat(int(view['height'] // 128) + 2, [
            *each_row, column.set(floor(left / 128)), x.set(0 - half - left % 128),
            repeat(int(view['width'] // 128) + 2, [draw(x, y, chunk), x.change(128), column.change(1)]),
            y.change(-128), row.change(1),
        ]),
    ]
    render = when(active() & detailed(), [for_act(c['acts'], act, script)])
    parts['targets'].append(sprite(prefix, title, [declare(name) for name in (*names, *extra_names)], [
        receive(prefix + '_render', 'background_render', [render]),
        *extra_scripts,
    ], [], {'size': 200}))
    parts['media'].append({'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2})


def create_world(c, decoded):
    held = []
    parts = {'targets': [], 'media': [], 'declarations': [], 'procedures': []}
    for act in c['acts']:
        section = c['catalog'] if act == 1 else c['catalog']['act2']
        data = decoded[f'act{act}']
        held.append((act, section, _hooks(act, data)))
        _sky(c, act, data, section, parts)
    terrain = terrain_acts(held, manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    for key in ('targets', 'media', 'declarations'):
        parts[key] += terrain[key]
    return parts
