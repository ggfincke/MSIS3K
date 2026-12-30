# zones/sandopolis/world/world.py
# keep the moving sand's surface, sand slides, terrain variants and wrapped chunk stamps in world coordinates

import json
from pathlib import Path

from engine.core.acts import for_act
from engine.core.animate import flicker
from engine.core.blocks import L, V, block, broadcast, call, declare, floor, list_, repeat, receive, when
from engine.core.fence import stamper
from engine.core.tables import read_table
from engine.player.characters import source_radius
from engine.player.tiles import read_collision_data
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.sandopolis.manifest import manifest
from zones.sandopolis.objects import traversal

ROOT = Path(__file__).resolve().parents[3] / manifest['decoded']
# byte_74ac & byte_74bd: [chunk_id, signed_target_speed, mode] (0 whole, 1 left half, 2 right half, 3 by plane)
SLIDE_CHUNKS = read_table('zones/sandopolis/assets/tables/world-slides.json', 'SLIDE_CHUNKS', list, 17)
SLIDE_STATE = {'soz_slide_active': 0, 'soz_slide_target': 0}


def collision_data(act):
    return read_collision_data(decoded=manifest['decoded'], code='SOZ', act=act)


def details(act):
    if act == 1:
        return {}
    grid = json.loads((ROOT / 'act2/layout.json').read_bytes())['foreground']['rows']
    # sub_5622C copies from the stored right edge after either late cork breaks
    patches = {}
    for row, col, width in [(7, 149, 4), *((r, 140, 9) for r in range(10, 14))]:
        for i in range(width):
            if grid[row][col + i] != grid[row][171 + i]:
                patches[row, col + i] = (grid[row][col + i], grid[row][171 + i])
    return {'patches': patches}


def _slide_lookup():
    # sub_730c looks up the foreground chunk at (x, y + $14) in source coordinates & picks the target speed by mode
    x_in_chunk = floor(V.player_x) % 128
    chunk = V.s3k_tile_chunk
    target = V.soz_slide_target
    checks = []
    for chunk_id, speed, mode in SLIDE_CHUNKS:
        if mode == 0:
            body = [target.set(speed)]
        elif mode == 1:
            body = [when(x_in_chunk < 64, [target.set(speed)])]
        elif mode == 2:
            body = [when(~(x_in_chunk < 64), [target.set(speed)])]
        else:
            body = [target.set(8 - 16 * V.s3k_collision_plane.eq(0))]
        checks.append(when(chunk.eq(chunk_id), body))
    return [
        V.s3k_probe_x.set(V.player_x),
        # probe from the incoming source centre on entry. a slide keeps radius 14 even with roll cleared
        V.s3k_probe_y.set(V.player_y + source_radius(True) - V.collision_radius - 20),
        when(V.soz_slide_active, [V.s3k_probe_y.set(V.player_y - V.collision_radius - 6)]),
        chunk.set(0), call('s3k_tile_point'),
        *checks,
    ]


def _sand_slides():
    # loc_72fa / sub_730c: chunk-based sand slides for both acts & both riders, with entry braking & 5-tick exit lock
    target = V.soz_slide_target
    speed_byte = floor(V.ground_speed)
    on_terrain = V.grounded & V.obj_standing.eq(0) & ~V.obj_controlled & ~V.hurt_active
    slide = [
        when(~speed_byte.eq(0), [V.facing.set(1 - 2 * (speed_byte < 0))]),
        when(target < 0, [
            when(speed_byte > target, [
                V.ground_speed.change(-0.25),
                when(~V.soz_slide_active & ~(V.ground_speed < 0), [
                    V.ground_speed.set(traversal.half_speed(V.ground_speed)),
                    when(target.eq(-8), [V.ground_speed.set(0)]),
                ]),
            ]),
        ], else_=[
            when(speed_byte < target, [
                V.ground_speed.change(0.25),
                when(~V.soz_slide_active & (V.ground_speed < 0), [
                    V.ground_speed.set(traversal.half_speed(V.ground_speed)),
                    when(target.eq(8), [V.ground_speed.set(0)]),
                ]),
            ]),
        ]),
        V.rolling.set(0), V.soz_slide_active.set(1), V.player_pose.set('slide'),
        V.skid_active.set(1), V.skid_facing.set(V.facing), V.skid_ticks.set(0),
        when((V.stage_ticks % 16).eq(0), [broadcast('sfx_slide_skid_quiet')]),
    ]
    exit_slide = [when(V.soz_slide_active, [
        V.soz_slide_active.set(0), V.move_lock.set(5),
        V.skid_active.set(0), V.skid_ticks.set(0),
        when(V.grounded, [V.rolling.set(0)]),
    ])]
    return [
        target.set(0),
        when(on_terrain, _slide_lookup()),
        when(~target.eq(0), slide, else_=exit_slide),
    ]


def _clear_slide():
    return [V.soz_slide_active.set(0), V.soz_slide_target.set(0)]


def physics_zone():
    return {
        'state': SLIDE_STATE,
        'afterMotion': _sand_slides(),
        'releases': {
            'grip': traversal.hurt(),
            'reset': _clear_slide(),
            'kill': [traversal.hurt(), _clear_slide()],
            'hurt': _clear_slide(),
        },
    }


def _light(scale):
    return block('looks_seteffectto', {'VALUE': V.soz_darkness * scale}, {'EFFECT': 'BRIGHTNESS'})


def _terrain(act, data):
    collision = data['collision']
    width, grid = collision['widthChunks'], collision['layout']
    changes = data.get('patches', {})

    def row(get, put, priority):
        index = get('row') % 64 if act == 2 else get('row')
        return [put('base', floor(index / 4) * width + 1), _light(-5)]

    def cell(get, put, priority):
        chunk = L[f'act{act}_layout'][get('base') + floor(get('column') / 4)]
        return [put('lookup', chunk + 1)]

    return {
        'chunkAt': lambda r, c: grid[r * width + c], 'drawnAt': lambda r, c: list(changes.get((r, c), ())),
        'locals': ['base'], 'row': row, 'cell': cell, 'key': [V.soz_darkness, V.soz_open],
    }


def sand_profile(collision, rows):
    # first solid floor of each four-pixel strip in the rising background
    tiles, indices, heights = (collision[key] for key in ('tiles', 'indices', 'heights'))
    profile = []
    for x in range(0, len(rows[0]) * 128, 4):
        surface = -1
        for y in range(0, len(rows) * 128, 16):
            chunk = rows[y // 128][x // 128]
            word = tiles[chunk * 64 + y // 16 % 8 * 8 + x // 16 % 8]
            if not word & 0x1000:
                continue
            local = 15 - x % 16 if word & 1024 else x % 16
            height = heights[indices[word & 1023] * 16 + local]
            if height:
                surface = y + 16 - abs(height)
                break
        profile.append(surface)
    return profile


def _draw_grid(view, prefix, rows, layer, origin):
    left, top, phase = origin
    x, y, col, row, cell = (V[f'{prefix}_{name}'] for name in ('x', 'y', 'col', 'row', 'cell'))
    width, height = len(rows[0]), len(rows)
    half, high = view['halfWidth'], view['height'] / 2
    draw = stamper(view)
    at = row % height * width + phase * (width * height) + col % width + 1
    stamp = [cell.set(L[f'{prefix}_{layer}'][at]), when(cell > 0, [draw(x, y, cell)])]
    if layer != 'normal':
        stamp = [when((col > -1) & (col < width), stamp)]
    return [
        row.set(floor(top / 128)), y.set(high + top % 128),
        repeat(view['height'] // 128 + 2, [
            col.set(floor(left / 128)), x.set(0 - half - left % 128),
            repeat(view['width'] // 128 + 2, [*stamp, col.change(1), x.change(128)]),
            row.change(1), y.change(-128),
        ]),
    ]


def _origins(act, view):
    x, y = V.camera_x - view['halfWidth'], 0 - V.camera_y - view['height'] / 2
    factor = 16 if act == 1 else 2
    normal = (floor((x + 160) / factor), floor((y + 68) / factor), floor(V.stage_ticks / 4) % (32 if act == 1 else 7))
    if act == 1:
        boss = (x - 0x3CD0 - 11 * 128, y - 0x900 + V.soz_rise, 0)
        return {'normal': normal, 'boss': boss, 'open': boss}
    return {'normal': normal, 'sand': (x - 0x1930 - 1024, y + 0x2E0 + floor(V.soz_rise), 0)}


def _draw_golem(view):
    # sub_56706 maps ($1240, $488) to the body's position words. keep the drawn camera's subpixels
    x, y, band, flash = V.soz2_sky_x, V.soz2_sky_y, V.soz2_sky_row, V.soz2_sky_flash
    left = floor(V.soz_boss_x) - 64 - V.camera_x
    top = 72 - floor(0 - V.soz_boss_y) - V.camera_y
    # the ship moves (+2, +1) each escape tick, while events_bg keeps the last body position
    elapsed = (128 - V.soz_boss_wait) * V.obj_boss_phase.eq(3)
    draw = stamper(view)
    # loc_56926 signals completion after 55 delay ticks + 52 steps. loc_565de switches planes next tick
    visible = V.soz_arena.eq(1) & (V.obj_boss_phase < 4) & (elapsed < 108)
    # loc_781e4 flashes three line-4 entries on nonfatal cockpit hits; loc_777fa restores them when repair ends
    # encounters decrements soz_hit_wait after contacts on the same tick, so render sees 31, 29, ..., 1 on flash ticks
    flashing = ((V.obj_boss_phase > 0) & (V.obj_boss_phase < 3) & V.obj_boss_defeated.eq(0)
                & (V.soz_exposed > 0) & (V.soz_hit_wait > 0) & flicker(view, V.soz_hit_wait).eq(1) & ~V.opt_flash)
    return when(visible, [
        block('looks_seteffectto', {'VALUE': 0}, {'EFFECT': 'BRIGHTNESS'}),
        x.set(left - 2 * elapsed), y.set((top - elapsed + 1024) % 2048 - 1024),
        flash.set(12 * flashing), band.set(1),
        repeat(12, [
            draw(x + L.soz_armor_shift[band], y, L.soz2_sky_boss[band + flash]),
            y.change(-16), band.change(1),
        ]),
    ])


def _background(c, act, section, data, parts):
    view, layers = c['view'], section['backgroundLayers']
    prefix, title = f'soz{act}_sky', f'Sandopolis background {act}'
    art = art_list(section['background'], c['blank'])
    numbers = {(e['layer'], e['phase'], e['chunk']): art['number'](e['name'])
               for e in section['background'] if 'band' not in e}
    origins = _origins(act, view)
    visible = {'normal': detailed(), 'sand': V.soz_flood > 0}
    if act == 1:
        boss = V.soz_arena.eq(1)
        visible.update(boss=boss & V.soz_door.eq(0), open=boss & (V.soz_door > 0))
    else:
        profile = sand_profile(data['collision'], layers['sand'])
        parts['declarations'].append(list_('soz_sand_profile', profile))
    script = [_light(-9)]
    golem = None
    for layer, rows in layers.items():
        if act == 2 and layer == 'boss':
            bands = [art['number'](f'soz2-boss-band-{band}') for band in range(1, 13)]
            bands += [art['number'](f'soz2-boss-band-{band}-hit') for band in range(1, 13)]
            parts['declarations'].append(list_(f'{prefix}_boss', bands))
            golem = _draw_golem(view)
            continue
        if layer == 'normal' and act == 1:
            rows = rows[:4]
        count = max(phase for name, phase, _ in numbers if name == layer) + 1
        cells = [numbers[layer, phase, chunk] if chunk else 0
                 for phase in range(count) for row in rows for chunk in row]
        parts['declarations'].append(list_(f'{prefix}_{layer}', cells))
        script.append(when(visible[layer], _draw_grid(view, prefix, rows, layer, origins[layer])))
    keys = ('x', 'y', 'col', 'row', 'cell', *(['flash'] if golem is not None else []))
    locals_ = [declare(f'{prefix}_{key}') for key in keys]
    render = when(active(), [for_act(c['acts'], act, script)])
    scripts = [receive(prefix + '_render', 'background_render', [render])]
    if golem is not None:
        comment = ('Draw the high-priority Egg Golem bands over low terrain on zone_mid_render. The first band '
                   'starts 64 pixels left and 72 above the body center, undoing escape motion until tick 108. '
                   'Nonfatal cockpit hits swap to the 3-entry loc_781E4 flash bands unless Reduce Flashing is on.')
        scripts.append(receive(prefix + '_golem', 'zone_mid_render',
                               [when(active(), [for_act(c['acts'], act, [golem])])], comment=comment))
    parts['targets'].append(sprite(prefix, title, locals_, scripts, [], {'size': 200}))
    parts['media'].append({'targetName': title, 'entries': art['entries'], 'bitmapResolution': 2})


def create_world(c, decoded):
    parts = {'targets': [], 'media': [], 'declarations': [], 'procedures': []}
    held = []
    for act in c['acts']:
        data = decoded[f'act{act}']
        section = c['catalog'] if act == 1 else c['catalog']['act2']
        held.append((act, section, _terrain(act, data)))
        _background(c, act, section, data, parts)
    terrain = terrain_acts(held, manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    for key in ('targets', 'media', 'declarations'):
        parts[key].extend(terrain[key])
    return parts
