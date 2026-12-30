# zones/hidden-palace/world/world.py
# share the breakable floor between collision and both terrain passes, with two background origins

import json
from pathlib import Path

from engine.core.blocks import L, V, declare, floor, list_, receive, repeat, when
from engine.core.fence import stamper
from engine.player.tiles import read_collision_data
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.hidden_palace.manifest import manifest

WIDTH = manifest['acts']['1']['widthChunks']
FLOOR = (7 * WIDTH + 48, 7 * WIDTH + 49)


def collision_data(act):
    return read_collision_data(decoded=manifest['decoded'], code='HPZ', act=act)


def floor_tiles(opened):
    # HPZ_ScreenEvent replaces row 7 columns $30 and $31 on the first collapse
    return [L.act1_layout.replace(cell + 1, 0x61 if opened else 0x5F + i) for i, cell in enumerate(FLOOR)]


def _terrain(layout):
    if [layout[index] for index in FLOOR] != [0x5F, 0x60]:
        raise ValueError('Unexpected HPZ breakable floor')

    def row(get, put, _priority=None):
        return [put('base', floor(get('row') / 4) * WIDTH + 1)]

    def cell(get, put, _priority=None):
        chunk = L.act1_layout[get('base') + floor(get('column') / 4)]
        return [put('lookup', chunk * 2 + 1 + V.hpz_intro)]

    return {
        'chunkAt': lambda r, c: layout[r * WIDTH + c],
        'drawnAt': lambda r, c: [0x61] if r * WIDTH + c in FLOOR else [],
        'key': [V.hpz_intro, V.hpz_open], 'locals': ['base'], 'row': row, 'cell': cell, 'clock': V.stage_ticks,
    }


def _mural_table(art, bands):
    grid_path = Path(__file__).resolve().parents[3] / manifest['decoded'] / 'act1/layout.json'
    grid = json.loads(grid_path.read_bytes())['background']['rows']
    numbers = []
    for palette in ('dry', 'intro'):
        for bypass in (False, True):
            for band in bands:
                row, cut = divmod(band['top'] % 768, 128)
                tiles = grid[row].copy()
                # HPZ_BackgroundInit changes the two mural tiles in knuckles' route
                if bypass and row == 1:
                    tiles[3:5] = [0x8E, 0x8F]
                height = band['height']
                numbers.extend(art['number'](f'hpz-{palette}-{chunk}-{cut}-{height}') for chunk in tiles)
    return list_('hpz_mural', numbers)


def _background(c, parts):
    view = c['view']
    half, high = view['halfWidth'], view['height'] // 2
    art = art_list(c['catalog']['background'], c['blank'])
    data = c['catalog']['hpzBands']
    # include wrapped rows past both ends so the taller view never leaves a bottom gap in the gallery
    bands = [{**data[-1], 'top': -128}, *data, {**data[0], 'top': 768}, {**data[1], 'top': 896}]
    parts['declarations'].append(_mural_table(art, bands))
    for field in ('top', 'height', 'speed'):
        parts['declarations'].append(list_('hpz_band_' + field, [band[field] for band in bands]))
    keys = ['hpz_wall_' + name for name in ('left', 'top', 'x', 'y', 'row', 'column', 'base', 'offset')]
    left, top, x, y, row, col, base, offset = [V[k] for k in keys]
    draw = stamper(view)
    slot = base + (row - 1) * 32 + col % 32 + 1
    # sub_5A32C / sub_5A334 scroll the unshaken mural at 3/16 then apply screen shake 1:1
    right_room = floor(V.player_x) > 0xEBF
    script = [
        base.set((2 * V.hpz_intro + V.s3k_character.eq(3)) * (len(bands) * 32)),
        offset.set(V.camera_x - 160 - 0x348 - right_room * (0xE00 - 0x348)),
        top.set(floor((0 - V.camera_y + V.s3k_shake_y - 112 + right_room * 0x700) * 3 / 16)
                - V.s3k_shake_y + 112 - high),
        row.set(1), repeat(len(bands), [
            y.set(high + top - L.hpz_band_top[row]),
            when((y > -high) & (y < high + L.hpz_band_height[row]), [
                left.set(floor(offset * L.hpz_band_speed[row] / 16) + 160 - half),
                col.set(floor(left / 128)), x.set(0 - half - left % 128),
                repeat(view['width'] // 128 + 2, [draw(x, y, L.hpz_mural[slot]), col.change(1), x.change(128)]),
            ]),
            row.change(1),
        ]),
    ]
    title = 'Hidden Palace mural'
    parts['targets'].append(sprite('hpz_wall', title, [declare(k) for k in keys], [
        receive('hpz_wall_draw', 'background_render', [when(active() & detailed(), script)]),
    ], [], {'size': 200}))
    parts['media'].append({'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2})


def create_world(c, decoded):
    hooks = _terrain(decoded['act1']['collision']['layout'])
    parts = terrain_acts([(1, c['catalog'], hooks)], manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    parts['procedures'] = []
    _background(c, parts)
    return parts
