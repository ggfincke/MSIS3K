# zones/hydrocity/world/world.py
# hydrocity's terrain & background sprites for each act, over the engine's cell tiler

import math as pymath
from typing import TYPE_CHECKING

from engine.core.acts import for_act
from engine.core.blocks import L, V, declare, floor, list_, math, procedure, receive, repeat, scalar, set_, until, when
from engine.core.fence import stamper
from engine.core.js_compat import js_string, js_truthy
from engine.world.water import prune_water, water_reach
from engine.world.terrain import active, animation_tables, art_list, detailed, intro_index, intro_overrides, sprite, terrain_acts
from zones.hydrocity.manifest import manifest

if TYPE_CHECKING:
    from engine.presentation.stage import PresentationContext, ZoneWorld


# js's array.join(separator) of numbers
def _joined(values, separator=','):
    return separator.join(js_string(value) for value in values)


# an act's cell table water lines are the manifest water's resting lines, each on a cell boundary, so a resting line never
# splits a cell
def _check_water_lines(table, lines, act):
    if _joined(table['waterLines']) != _joined(lines) or any(y % table['cellSize'] for y in lines):
        raise ValueError(f"Act {act} cell table water lines {_joined(table['waterLines'], ', ')} are not the manifest "
                         f"water's {_joined(lines, ', ')} on {js_string(table['cellSize'])} px cells")


# the row work picks the chunk row's layout start & the water state, the dry or wet slot of a chunk by the cell's own
# top (wet once it sits at or below the line), and the cell picks its chunk's slot
def _wet_row(get, put, cell_size):
    return [put('variant', 0), when(~(get('row') * -cell_size > V.s3k_water_visual_y), [put('variant', 1)])]


# the terrain's stamp cache key: _wet_row's test (row * -cell_size not above the line) holds exactly from row
# ceil(-line / cell_size) down, so the key moves only when the line crosses a cell edge, not w/ each pixel it rises
def _wet_key(cell_size):
    return [math('ceiling', (0 - V.s3k_water_visual_y) / cell_size)]


# each world sprite is a hidden stamper of its plane's cells the view meets, & only the live act's stamp; only the
# held acts join, collision their decoded data by 'act1' & 'act2'
# terrain art (engine/world/terrain.py terrain_acts) ships at bitmap resolution 2, drawn at 200%: a quarter the texture memory
# * each world sprite's art is its one media entry, catalog art then the blank, so the tables' costume numbers follow it
def create_world(c: PresentationContext, collision) -> ZoneWorld:
    catalog, view, acts, blank = c['catalog'], c['view'], c['acts'], c['blank']
    parts = {'declarations': [], 'targets': [], 'media': [], 'procedures': []}
    # each held act adds its background & hands back its terrain's (act, section, hooks)
    held = []
    if 1 in acts:
        held.append(_act1(catalog, view, acts, blank, collision['act1'], parts))
    if 2 in acts:
        held.append(_act2(catalog['act2'], view, acts, blank, collision['act2'], parts))
    terrain = terrain_acts(held, manifest=manifest, view=view, acts=acts, blank=blank)
    for key in ('declarations', 'targets', 'media'):
        parts[key] = terrain[key] + parts[key]
    return parts


def _act1(catalog, view, acts, blank, map1, parts):
    draw = stamper(view)
    # * terrain_acts checks the cells tile a chunk, so the division is exact
    table = catalog['cellTable']
    k = 128 // table['cellSize']
    width = manifest['acts']['1']['widthChunks']
    water1 = manifest['water']['1']
    # * act 1's runs go a view's width past the map's right edge, where the arena wall continues as the level's own
    # brick fill chunks (the manifest water's fill, consecutive ids), so chunk column 112 repeats the left wall's 108
    fill = water1['fill']
    if any(chunk != fill[0] + i for i, chunk in enumerate(fill)):
        raise ValueError('Act 1 fill chunks must be consecutive ids')

    # no layout write or redirect changes a hydrocity chunk at run time, so a cell's runs need no other drawn chunk
    def chunk_at(row, column):
        return map1['layout'][row * width + column] if column < width else fill[(row + column) % len(fill)]

    def prune(entries, k):
        # the first level is physics-only (the manifest water's drawFrom), so the drawn lines are the later ones
        _check_water_lines(table, [level['y'] for level in water1['levels'][1:]], 1)
        prune_water(entries, k, water_reach(water1, map1, view, table['cellSize']), 1)

    def intro(record):
        return lambda name: (record(name).get('paletteVariants') or {}).get('intro')

    def row(get, put, _priority=None):
        return [
            put('chunk_row', floor(get('row') / k)),
            put('row_base', get('chunk_row') * width + 1),
            _wet_row(get, put, table['cellSize']),
        ]

    def cell(get, put, _priority=None):
        return [
            put('chunk_column', floor(get('column') / k)),
            # * only the widened boss camera sees past the map's right edge, as fill above
            when(get('chunk_column') < width, [put('chunk', L.act1_layout[get('row_base') + get('chunk_column')])], else_=[
                put('chunk', fill[0] + (get('chunk_row') + get('chunk_column')) % len(fill)),
            ]),
            put('lookup', get('chunk') * 2 + get('variant') + 1),
        ]

    terrain = (1, catalog, {
        # act 1's decoded chunk table holds 244 chunks, past the ids its layout places
        'chunkCount': lambda: 244,
        'chunkAt': chunk_at,
        'columns': lambda: width * k + pymath.ceil(view['width'] / table['cellSize']) + 1,
        'prune': prune,
        'intro': intro,
        'locals': ['chunk_row', 'row_base', 'variant', 'chunk_column', 'chunk'],
        'row': row,
        'cell': cell,
        'key': _wet_key(table['cellSize']),
    })

    # the background's static strips by slot (strip, then 32 more for the wet ones) & their intro palette twins
    background = catalog['background']
    bg_groups = [None] * 64
    for entry in background:
        if entry.get('strip') is not None and entry.get('frame') == 0 and not js_truthy(entry.get('paletteVariant')):
            bg_groups[entry['strip'] + (32 if js_truthy(entry.get('wet')) else 0)] = entry

    def intro_group(entry):
        intro_name = ((entry or {}).get('paletteVariants') or {}).get('intro')
        twin = next((a for a in background if a.get('name') == intro_name), None)
        return entry if twin is None else twin

    intro_bg_groups = [intro_group(entry) for entry in bg_groups]
    # the strips' art merged by image, so the tables' numbers name shared costumes
    bg_art = art_list([e for e in background if e.get('strip') is not None], blank)

    def bg_number(slot, name):
        return bg_art['number'](name)

    parts['declarations'] += [*animation_tables(bg_groups, 'hcz_bg_anim', bg_number),
                              intro_overrides(bg_groups, intro_bg_groups, 'hcz_bg_intro_index', bg_number)]
    # the plane's 512x32 strips hang from their top-left corner; the first row's top sits up to 31 px above the view's
    # and the first column's left edge up to 511 px left of it, so these many rows & columns cover the view
    bg_rows, bg_columns = pymath.ceil((view['height'] + 31) / 32), pymath.ceil(view['width'] / 512) + 1
    bg = 'hcz_background'

    def b(n):
        return V[bg + '_' + n]

    def bs(n, value):
        return set_(bg + '_' + n, value)

    # each row's strip, art & wobble hold across its columns
    wobble = math('sin', V.stage_ticks * 6 + b('row') * 18) * 2
    strip_row = [
        bs('strip', b('row') % 32), bs('water', ~(b('row') * -32 > V.s3k_water_visual_y)),
        bs('lookup', b('strip') + b('water') * 32 + 1), intro_index('hcz_bg_anim', 'hcz_bg_intro_index', b('lookup'), bs),
        bs('offset', 0), when(b('water'), [bs('offset', wobble)]),
        bs('column', floor((V.camera_x * 0.18 - view['halfWidth']) / 512)),
        repeat(bg_columns, [
            draw(b('column') * 512 - V.camera_x * 0.18 + b('offset'), b('row') * -32 - V.camera_y, b('index')),
            bs('column', b('column') + 1),
        ]),
        bs('row', b('row') + 1),
    ]
    render = receive(bg + '_render', 'background_render', [when(active() & detailed(), [for_act(acts, 1, [
        bs('row', floor((0 - V.camera_y - 180) / 32)),
        repeat(bg_rows, strip_row),
    ])])])
    names = ['column', 'row', 'strip', 'water', 'offset', 'lookup', 'index']
    parts['targets'].append(sprite(bg, 'Hydrocity Background', [declare(bg + '_' + n) for n in names], [render], [],
                                   {'size': 200}))
    parts['media'].append({'targetName': 'Hydrocity Background', 'entries': bg_art['entries'], 'bitmapResolution': 2})
    return terrain


def _act2(act2, view, acts, blank, map2, parts):
    # act 2 cells: 223 chunk ids x {dry, wet} x 16 cells, a pass each
    table2 = act2['cellTable']
    k2 = 128 // table2['cellSize']
    layout2, width2 = map2['layout'], map2['widthChunks']
    water2 = manifest['water']['2']

    def prune(entries, k):
        # water_reach wets only the rows below the manifest water's act 2 top, so act 2's start & its resting level must
        # not rise above it
        top, rest, bottom = water2['top'], water2['levels'][0]['y'], water2['levels'][1]['y']
        _check_water_lines(table2, [top, bottom], 2)
        if not all(top <= y <= bottom for y in [-manifest['acts']['2']['water'], rest]):
            raise ValueError('Act 2 water start and rest must lie within the manifest water act 2 top..bottom')
        reach = water_reach(water2, {'layout': layout2, 'widthChunks': width2}, view, table2['cellSize'])
        prune_water(entries, k, reach, 2)

    def row(get, put, _priority=None):
        return [
            put('row_base', floor(get('row') / k2) * width2 + 1),
            _wet_row(get, put, table2['cellSize']),
        ]

    def cell(get, put, _priority=None):
        return [
            put('lookup', L.act2_layout[get('row_base') + floor(get('column') / k2)] * 2 + get('variant') + 1),
        ]

    terrain = (2, act2, {
        'chunkAt': lambda row, column: layout2[row * width2 + column],
        'prune': prune,
        'locals': ['row_base', 'variant'],
        'row': row,
        'cell': cell,
        'key': _wet_key(table2['cellSize']),
    })

    _act2_background(act2, view, acts, blank, parts)
    return terrain


# act 2's background sprite & its wall: the strip rows over the repeating plane, & the wall half the chase draws
def _act2_background(act2, view, acts, blank, parts):
    draw = stamper(view)
    # act 2's plane repeats every 512 px across and 1,024 px down in strips that never cross an HCZ2_BGDeformArray band
    background = act2['background']
    strips = sorted([e for e in background if e.get('strip') is not None and not js_truthy(e.get('wet'))],
                    key=lambda e: e['strip'])
    wrap = act2['backgroundBands']['wrapWidth']
    plane_height = strips[-1]['top'] + strips[-1]['height']
    if any(e['strip'] != i or e['width'] != wrap or e.get('speedDenominator') != 16 for i, e in enumerate(strips)):
        raise ValueError('Act 2 background strips must be contiguous, ' + js_string(wrap) + ' px wide and in sixteenths')

    # the rows cover the most strips any view-tall window of the repeating plane meets
    def strips_meeting(y):
        return sum(1 for e in strips if any(e['top'] + o < y + view['height'] and e['top'] + o + e['height'] > y
                                            for o in [0, plane_height]))

    strip_rows = max(strips_meeting(y) for y in range(plane_height))
    bg_columns = pymath.ceil(view['width'] / wrap) + 1
    # the sprite's costume numbers, its art merged by image: strip s draws its dry art from item 2s + 1 of
    # hcz2_bg_index & its wet art from 2s + 2
    bg2_art = art_list(background, blank)

    def bg2_number(slot, name):
        return bg2_art['number'](name)

    strip_index = [bg2_number(e['strip'], f"h2-bg-strip-{e['strip'] // 10}{e['strip'] % 10}-{water}")
                   for e in strips for water in ['dry', 'wet']]
    parts['declarations'] += [
        *(list_('hcz2_bg_strip_' + name, [e[key] for e in strips])
          for name, key in [('top', 'top'), ('height', 'height'), ('speed', 'speedNumerator')]),
        list_('hcz2_bg_index', strip_index), scalar('hcz_bg2_y'), scalar('hcz_bg2_first_strip'),
    ]
    # * the js builds these two once & every use shares them
    cam_left, cam_top = V.camera_x - view['halfWidth'], 0 - V.camera_y - 180

    def first_strip():
        return V.hcz_bg2_first_strip + 1

    # HCZ2_Deform moves the plane by camera y / 4; HCZ2_WallMove holds it at camera y - $500
    first_shown = L.hcz2_bg_strip_top[first_strip()] + L.hcz2_bg_strip_height[first_strip()] > V.hcz_bg2_y % plane_height
    parts['procedures'].append(procedure('hcz_bg2_scroll', [for_act(acts, 2, [
        when(V.s3k_wall_mode, [V.hcz_bg2_y.set(cam_top - 1280)], else_=[
            V.hcz_bg2_y.set(floor(cam_top / act2['backgroundBands']['cameraYDivisor'])),
        ]),
        V.hcz_bg2_first_strip.set(0),
        until(first_shown, [V.hcz_bg2_first_strip.change(1)]),
    ])]))
    bg2 = 'hcz2_background'

    def g(n):
        return V[bg2 + '_' + n]

    def gs(n, value):
        return set_(bg2 + '_' + n, value)

    def wall_half(part):
        return next((e for e in background
                     if e.get('mode') == 'wall' and e.get('wallPart') == part and not js_truthy(e.get('wet'))), None)

    wall_top, wall_bottom = wall_half('top'), wall_half('bottom')
    if wall_top is None or wall_bottom is None or wall_bottom['top'] != wall_top['top'] + wall_top['height']:
        raise ValueError('Act 2 wall halves must stack')

    # a drawn piece is wet when its top sits at or below the water line on screen, like act 1's strips
    def wet_at(y):
        return ~(180 - y > V.s3k_water_visual_y - V.camera_y)

    strip_row = [
        # y is the strip top's depth below the view top; rows past the last strip continue from the first
        gs('strip', V.hcz_bg2_first_strip + g('row')), gs('y', 0),
        when(g('strip') > len(strips) - 1, [gs('strip', g('strip') - len(strips)), gs('y', plane_height)]),
        gs('y', g('y') + L.hcz2_bg_strip_top[g('strip') + 1] - V.hcz_bg2_y % plane_height),
        # bands scroll at their HCZ2_BGDeformIndex speed; wall mode scrolls the whole plane at camera x - $200 + offset
        when(V.s3k_wall_mode, [gs('x', cam_left - 512 + V.s3k_wall_offset)], else_=[
            gs('x', floor(cam_left * L.hcz2_bg_strip_speed[g('strip') + 1] / 16)),
        ]),
        gs('index', L.hcz2_bg_index[g('strip') * 2 + wet_at(g('y')) + 1]),
        gs('column', 0),
        repeat(bg_columns, [
            draw(-view['halfWidth'] + g('column') * wrap - g('x') % wrap, 180 - g('y'), g('index')),
            gs('column', g('column') + 1),
        ]),
        gs('row', g('row') + 1),
    ]
    render = receive(bg2 + '_render', 'background_render', [when(active() & detailed(), [for_act(acts, 2, [
        gs('row', 0),
        repeat(strip_rows, strip_row),
    ])])])

    # the wall half's dry or wet costume, drawn by its own top
    def wall_draw(half):
        def at(water):
            return bg2_number(0, 'h2-bg-wall-' + half['wallPart'] + '-' + water)

        return [
            gs('y', half['top'] - V.hcz_bg2_y),
            when(wet_at(g('y')), [draw(g('x') - view['halfWidth'], 180 - g('y'), at('wet'))], else_=[
                draw(g('x') - view['halfWidth'], 180 - g('y'), at('dry')),
            ]),
        ]

    # the moving wall is drawn at its own place in the plane under the same scroll; its chunks are all high priority, so like
    # plane b's high tiles it covers the low terrain, while objects, sonic & the high terrain still draw over it
    # * the catalog cuts the wall at the $700 water line it straddles: the top half & the bottom half each draw dry
    # or wet by their own top like the strips
    wall_render = receive(bg2 + '_wall_render', 'wall_render', [when(active() & V.s3k_wall_mode, [for_act(acts, 2, [
        gs('x', 512 - (cam_left - 512 + V.s3k_wall_offset)),
        [wall_draw(half) for half in [wall_top, wall_bottom]],
    ])])])
    names = ['row', 'column', 'strip', 'y', 'x', 'index']
    parts['targets'].append(sprite(bg2, 'Hydrocity Background 2', [declare(bg2 + '_' + n) for n in names],
                                   [render, wall_render], [], {'size': 200}))
    parts['media'].append({'targetName': 'Hydrocity Background 2', 'entries': bg2_art['entries'], 'bitmapResolution': 2})
