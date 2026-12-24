# zones/carnival-night/world/world.py
# carnival night's terrain layers & banded background sprites for each act, over the engine's cell tiler

from engine.core.tables import read_table
import math as pymath

import engine.world.terrain as engine_world
from engine.core.acts import for_act
from engine.core.blocks import L, V, declare, floor, list_, math, receive, until, when
from engine.core.blocks import mod as mod_block
from engine.core.fence import stamper
from engine.core.js_compat import js_truthy
from engine.world.water import water_reach
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.carnival_night.game import WATER
from zones.carnival_night.manifest import manifest

# * view-mapping (marble garden's world.py NATIVE): the 320x224 screen's centre -> the view's, so a band's plane x at
# the view's left is its native scroll from camera_x - 160, plus 160 - halfWidth; the top row is native bg y + 112 - 180
NATIVE = {'halfWidth': 160, 'halfHeight': 112}
TERRAIN_STATE = 'cnz2_terrain_state'
BACKGROUND_NAME = 'Carnival Night Background'
# whether engine/world/terrain.py has terrain planes (TerrainPlane: an act's planes & drawnAt); w/o them the arena plane
# & the copy's drawnAt stay off & act 1's strips always draw
PLANES = hasattr(engine_world, 'TerrainPlane')


# act 2's variant lists (intake_world.py _StateRows): item lights * 4 + line2 + 1 of TERRAIN_STATE is that palette
# state's dry variant, and of each cut list the cut variant for a line resting its offset into a cell row in that
# state (the state's dry variant where the intake cut none); returns the lists & the (cut list, offset) pairs
def _variant_lists(table):
    names = table['variants']
    state = [names.index(s['variant']) for s in sorted(table['states'], key=lambda s: s['lights'] * 4 + s['line2'])]
    lists, cuts = {TERRAIN_STATE: state}, []
    for offset in sorted({cut['offset'] for cut in table['cuts']}):
        cut_at = {cut['lights'] * 4 + cut['line2']: names.index(cut['variant']) for cut in table['cuts']
                  if cut['offset'] == offset}
        cuts.append(('cnz2_terrain_cut' + str(offset), offset))
        lists[cuts[-1][0]] = [cut_at.get(s, variant) for s, variant in enumerate(state)]
    return lists, cuts


# * act 2's slots: an unreachable wet slot draws dry (engine/world/water.py prune_water's rule), and a state or cut slot the
# intake left out draws dry, so a state shows its twins only where its reach holds them
def _prune_variants(entries, k, reachable, act, variants):
    n, count, wet = k * k, len(variants), variants.index('wet')
    for pass_, slots in zip(('low', 'high'), entries):
        for at in range(0, len(slots), count * n):
            for c in range(n):
                dry = slots[at + c]
                for w in range(1, count):
                    i = at + w * n + c
                    if w != wet:
                        slots[i] = dry if slots[i] is None else slots[i]
                    elif not reachable(at // (count * n), c // k):
                        slots[i] = dry
                    elif dry is not None and slots[i] is None:
                        raise ValueError(f'Act {act} chunk {at // (count * n)} {pass_} cell {c} can show wet art but has none')


# the row work picks the chunk row's layout start & act 2's variant: wet once the cell's top sits at or below the line
# (hydrocity's _wet_row), a cut variant where the line rests inside the row, else the palette state's dry variant;
# act 1 is dry
def _terrain_hooks(act, table, placed, view, cuts):
    width = manifest['acts'][str(act)]['widthChunks']
    layout = 'act1_layout' if act == 1 else 'act2_layout'
    size, k = table['cellSize'], 128 // table['cellSize']
    variants = len(table['variants'])
    line = V.s3k_water_visual_y

    def row(get, put, _priority=None):
        return [
            put('row_base', floor(get('row') / k) * width + 1),
            *([put('state', V.cnz_lights * 4 + V.cnz_line2 + 1), put('variant', L[TERRAIN_STATE][get('state')]),
               when(~(get('row') * -size > line), [put('variant', table['variants'].index('wet'))], else_=[
                   when((get('row') * -size - offset).eq(line), [put('variant', L[name][get('state')])])
                   for name, offset in cuts
               ])]
              if variants > 1 else []),
        ]

    def cell(get, put, _priority=None):
        chunk = L[layout][get('row_base') + floor(get('column') / k)]
        return [put('lookup', chunk * variants + get('variant') + 1 if variants > 1 else chunk + 1)]

    hooks = {
        'chunkAt': lambda r, column: placed[r * width + column],
        # the decoded chunk table's 252 chunks, past the ids either layout places
        'chunkCount': lambda: 252,
        'locals': ['row_base', 'variant', 'state'] if variants > 1 else ['row_base'],
        'row': row, 'cell': cell,
        'key': [V.cnz_layout_epoch],
    }
    if variants > 1:
        hooks['prune'] = lambda entries, k_: _prune_variants(entries, k_, water_reach(
            WATER[act], {'layout': placed, 'widthChunks': width}, view, size), act, table['variants'])
        # the line's cell row, whether it rests at a cut's offset, & the palette state pick every row's variant
        offsets = sorted({cut['offset'] for cut in table['cuts']})
        hooks['key'] = [math('ceiling', (0 - line) / size),
                        *(mod_block(0 - line, size).eq(offset) for offset in offsets),
                        V.cnz_lights, V.cnz_line2, V.cnz_layout_epoch]
        # CutsceneKnux_CNZ2B's layout write: the chunks a drawn one can turn into
        hooks['drawn'] = lambda chunk: read_table('zones/carnival-night/assets/tables/world-world.json', 'CNZ2B_DRAWN_CHUNKS', dict, 3).get(chunk, [chunk])
    return hooks


# act 1's arena: while cnz_arena_palette is on the floor chunks draw their palette twins (the synthetic
# chunks intake_world.py emit_arena_twins makes, + 3 on cnz_arena_flash's ticks); the background plane (CNZ1_BossLevel
# Scroll) & the BG->FG copy's cells draw from the act's cell art once the engine's planes exist
def _arena_hooks(section, hooks, parts):
    table = section['cellTable']
    twins = table['arenaTwins']
    count = max(int(chunk) for chunk in table['chunks']) + 1
    twin_of = [0] * count
    for i, chunk in enumerate(twins['chunks']):
        twin_of[chunk] = twins['first'][0] + i + 1
    step = twins['first'][1] - twins['first'][0]
    parts['declarations'].append(list_('cnz_arena_twin', twin_of))
    placed_cell = hooks['cell']

    def cell(get, put, _priority=None):
        twin = L.cnz_arena_twin[get('lookup')]
        return [*placed_cell(get, put), when(V.cnz_arena_palette > 0, [
            when(twin > 0, [put('lookup', twin + V.cnz_arena_flash * step)]),
        ])]

    hooks.update(chunkCount=lambda: count, cell=cell,
                 key=[*hooks['key'], V.cnz_arena_palette, V.cnz_arena_flash, V.cnz_arena_art])
    if PLANES:
        hooks.update(_arena_plane(section, parts))


# the floor's 48 cells are one image, so the cell tables share one row among its chunks & their twins; a hole
# (events.py) blanks one cell, so each floor chunk & twin gets its own copy of its row at the end of the low pass's
# cell list. lists for the holes: zones/carnival-night/docs/NOTES.md#arena_rows
def _arena_rows(declarations, twins, blank):
    lists = {d['id']: d['initialItems'] for d in declarations if d.get('kind') == 'list'}
    slot, cell = lists['cnz_terrain_low_slot'], lists['cnz_terrain_low_cell']
    first, saved = [], []
    for chunk in [*twins['chunks'], *(start + i for start in twins['first'] for i in range(len(twins['chunks'])))]:
        row = cell[slot[chunk]:slot[chunk] + 16]
        slot[chunk] = len(cell)
        first.append(len(cell) + 1)
        cell.extend(row)
        saved.extend(row)
    return [list_('cnz_arena_cells', first), list_('cnz_arena_saved', saved), list_('cnz_arena_blank', [blank])]


# the arena plane (engine/world/terrain.py TerrainPlane): the background layout list cnz_arena_bg (events.py writes the scroll
# init's column 4), camera (camera x - $2F80, camera y + $100 - cnz_bg_offset), routine 8's 256 px loop & its renders
# (background, then zone_mid over the fg low pass); & the copy's cells as drawnAt on act 1's map
def _arena_plane(section, parts):
    plane, copy = section['arenaPlane'], {(c['fgRow'], c['fgColumn']): c['chunk'] for c in section['arenaCopy']['cells']}
    width, items, loop = plane['widthChunks'], plane['layout'], plane['loop']
    rewrite = {(w['row'], w['column']): w['chunk'] for w in plane['rewrite']}
    parts['declarations'].append(list_('cnz_arena_bg', items))

    def row(r):
        return r + V.cnz_bg.eq(8) * (loop['firstRow'] + mod_block(r - loop['firstRow'], loop['rows']) - r)

    return {
        'planes': [{
            'id': 'cnz_arena', 'layout': 'cnz_arena_bg', 'chunkAt': lambda r, c: items[r * width + c],
            'drawnAt': lambda r, c: [rewrite[r, c]] if (r, c) in rewrite else [],
            'width': width, 'height': plane['heightChunks'], 'renders': ('background_render', 'zone_mid_render'),
            'x': V.camera_x - plane['origin']['x'], 'y': V.camera_y - plane['origin']['y'] - V.cnz_bg_offset,
            'row': row, 'active': V.cnz_bg > 0, 'key': [V.cnz_bg.eq(8), V.cnz_layout_epoch],
        }],
        'drawnAt': lambda r, c: [copy[r, c]] if (r, c) in copy else [],
    }


# acts lists the acts this build holds; decoded is the entry's decoded acts (index.py), c is engine/presentation/stage.py's
# context (its catalog, view, acts & blank)
# * the terrain passes hold every held act's cells merged by image (engine/world/terrain.py terrain_acts): static, animated, or
# a static base under per-bank patch stamps on their banks' timelines; art ships at bitmap resolution 2, drawn at 200%
def create_world(c, decoded):
    catalog, view, acts, blank = c['catalog'], c['view'], c['acts'], c['blank']
    parts = {'declarations': [], 'targets': [], 'media': [], 'procedures': []}
    held, sections = [], [catalog if act == 1 else catalog['act2'] for act in acts]
    # one background sprite holds both acts' strips merged by image, since act 2 draws every strip act 1 does
    background = art_list([r for section in sections for r in section['background']], blank)
    background_locals, background_scripts = [], []
    for act, section in zip(acts, sections, strict=True):
        table = section['cellTable']
        lists, cuts = _variant_lists(table) if 'states' in table else ({}, [])
        parts['declarations'] += [list_(name, items) for name, items in lists.items()]
        hooks = _terrain_hooks(act, table, decoded['act' + str(act)]['collision']['layout'], view, cuts)
        if 'arenaTwins' in table:
            _arena_hooks(section, hooks, parts)
        held.append((act, section, hooks))
        names, script = _background(act, section, view, acts, background, parts)
        background_locals += names
        background_scripts.append(script)
    parts['targets'].append(sprite('cnz_background', BACKGROUND_NAME, background_locals, background_scripts, [],
                                   {'size': 200}))
    parts['media'].append({'targetName': BACKGROUND_NAME, 'entries': background['entries'], 'bitmapResolution': 2})
    # the terrain sprites go ahead of the backgrounds
    terrain = terrain_acts(held, manifest=manifest, view=view, acts=acts, blank=blank)
    if 1 in acts and 'arenaTwins' in catalog['cellTable']:
        parts['declarations'] += _arena_rows(terrain['declarations'], catalog['cellTable']['arenaTwins'],
                                             len(terrain['media'][0]['entries']))
    parts['declarations'] = [*terrain['declarations'], *parts['declarations']]
    for key in ('targets', 'media'):
        parts[key] = terrain[key] + parts[key]
    return parts


# CNZ1_Deform's banded plane (both acts): 512 px strips, each a static base & its palette patches, stamped across the
# view from its band's plane x, & the $308 camera tiles as 8x8 stamps in the 7/16 band
# CNZ1_Deform takes Screen_shake_offset off before the 13/128 & adds it back (s3air): act 2's shaken drawn camera
# moves the background 1:1 (story.py's shake, declared in act 2 builds only)
def _bg_top(act, view_top):
    shake = V.s3k_shake_offset * V.opt_shake if act == 2 else 0
    return floor((0 - (V.camera_y + shake) - NATIVE['halfHeight']) * (13 / 128)) + shake - view_top


# one act's background script & its locals, over the art_list both acts' share
def _background(act, section, view, acts, art, parts):
    draw = stamper(view)
    bands = section['backgroundBands']
    camera = bands['camera']
    prefix = 'cnz' if act == 1 else 'cnz2'
    bg = prefix + '_background'
    half_height = view['height'] / 2
    view_top = half_height - NATIVE['halfHeight']
    wet_line = act == 2

    def get(n):
        return V[bg + '_' + n]

    def put(n, value):
        return get(n).set(value)

    # the patch timelines: one costume number per tick, sequence s at item start[s] + clock mod period[s]
    frames, starts, periods = [], [], []

    def sequence(patch):
        starts.append(len(frames) + 1)
        periods.append(patch['periodTicks'])
        for name, ticks in zip(patch['frames'], patch['durationsTicks']):
            frames.extend([art['number'](name)] * ticks)
        return len(starts)

    # one plane row's 512 px pieces across the view from its plane x at the view's left
    def stamp_row(left, y, costume):
        return [
            put('column_x', -view['halfWidth'] - left % 512),
            until(~(get('column_x') < view['halfWidth']), [
                draw(get('column_x'), y, costume), get('column_x').change(512),
            ]),
        ]

    def band_left(band):
        return floor(get('source') * (band['speedNumerator'] / band['speedDenominator'])) + (
            NATIVE['halfWidth'] - view['halfWidth'])

    strips = {}
    for entry in bands['strips']:
        strips.setdefault(entry['strip'], {})[entry['variant']] = entry

    # act 2's palette states: item (strip order) * 12 + state of _state_base is a dry strip's base in
    # that state, its own where the intake twinned it; state is lights * 4 + line2 + 1
    states, state_bases = act == 2, []

    def dry_base(variants):
        if not states:
            return art['number'](variants['dry']['base'])
        by_state = {v['lights'] * 4 + v['line2']: v for v in variants.values() if 'lights' in v}
        state_bases.extend(art['number']((by_state.get(i) or variants['dry'])['base']) for i in range(12))
        return L[bg + '_state_base'][len(state_bases) - 12 + get('state')]

    # a patch is cropped to its pixels' box, so it stamps that far right of & below its strip's corner
    def strip_draw(variant_entry, base=None):
        band = bands['bands'][variant_entry['band']]
        y = get('y')
        base = art['number'](variant_entry['base']) if base is None else base
        blocks = [put('left', band_left(band)), stamp_row(get('left'), y, base)]
        for patch in variant_entry['patches']:
            s = sequence(patch)
            blocks += [put('costume', L[bg + '_frames'][starts[s - 1] + mod_block(V.stage_ticks, patch['periodTicks'])]),
                       stamp_row(get('left') - patch['left'], y - patch['top'], get('costume'))]
        return blocks

    script = [
        put('source', V.camera_x - NATIVE['halfWidth']),
        # Camera_Y_pos_BG_copy from the native camera's top, & the plane row at the view's top
        put('top', _bg_top(act, view_top)),
        *([put('state', V.cnz_lights * 4 + V.cnz_line2 + 1)] if states else []),
    ]
    for s in sorted(strips):
        variants = strips[s]
        top, height = variants['dry']['top'], variants['dry']['height']
        place = [put('y', half_height - (top - get('top')))]
        if 'wet' in variants:
            # the water palette's raster split: a strip whose top sits at or below the drawn water line draws wet
            body = when(when_wet(get('y')), strip_draw(variants['wet']),
                        else_=strip_draw(variants['dry'], dry_base(variants)))
        else:
            body = strip_draw(variants['dry'], dry_base(variants))
        script.append(when((get('top') < top + height) & ~(get('top') + view['height'] < top), [*place, body]))
    # the camera tiles: AnimateTiles_CNZ's phase from the native band speeds, each place's source tile & palA phase
    places, kinds = camera['places'], camera['kinds']
    sheet = [art['number'](name) for name in camera['sheet']]
    per_variant = kinds * 256 * 16
    band3 = bands['bands'][3]
    cam_top, cam_bottom = min(p['y'] for p in places), max(p['y'] for p in places) + 8
    # a dry tile's sheet in each palette state (dry 0, wet 1, then the intake's state sheets), as item state of _cam_state
    cam_state = [0] * 12
    for sheet_state in camera.get('states', []):
        cam_state[sheet_state['lights'] * 4 + sheet_state['line2']] = sheet_state['sheet'] * per_variant
    wet_offset = (get('cam_dry') + when_wet(get('y')) * (per_variant - get('cam_dry')) if states
                  else when_wet(get('y')) * per_variant if wet_line else 0)
    cam = [
        *([put('cam_dry', L[bg + '_cam_state'][get('state')])] if states else []),
        put('phase', (floor(get('source') * (5 / 16)) - floor(get('source') * (7 / 16))) % 64),
        put('palette', floor(mod_block(V.stage_ticks, 64) / 4)),
        put('left', band_left(band3)),
        put('row_y', half_height - (0 - get('top'))),
        put('place', 0),
        until(get('place').eq(len(places)), [
            get('place').change(1),
            put('x', mod_block(L[bg + '_cam_x'][get('place')] - get('left'), 512) - view['halfWidth']),
            put('y', get('row_y') - L[bg + '_cam_y'][get('place')]),
            # the water palette's raster split, per tile: wet once its top sits at or below the drawn line
            put('costume', L[bg + '_cam_sheet'][
                (L[bg + '_cam_kind'][get('place')] * 256
                 + (get('phase') % 8) * 32 + (L[bg + '_cam_j'][get('place')] + floor(get('phase') / 8) * 4) % 32) * 16
                + get('palette') + wet_offset + 1]),
            until(~(get('x') < view['halfWidth']), [draw(get('x'), get('y'), get('costume')), get('x').change(512)]),
        ]),
    ]
    script.append(when((get('top') < cam_bottom) & ~(get('top') + view['height'] < cam_top), cam))
    # the act 1 strips stand down while CNZ1_BackgroundEvent draws the arena plane (cnz_bg past 0)
    shown = [when(V.cnz_bg.eq(0), script)] if act == 1 and PLANES else script
    declarations = [
        list_(bg + '_frames', frames),
        list_(bg + '_cam_x', [p['x'] for p in places]), list_(bg + '_cam_y', [p['y'] for p in places]),
        list_(bg + '_cam_j', [p['vramTile'] - 0x308 for p in places]), list_(bg + '_cam_kind', [p['kind'] for p in places]),
        list_(bg + '_cam_sheet', sheet),
        *([list_(bg + '_state_base', state_bases), list_(bg + '_cam_state', cam_state)] if states else []),
    ]
    names = ['source', 'top', 'y', 'left', 'column_x', 'costume', 'phase', 'palette', 'row_y', 'place', 'x',
             *(['state', 'cam_dry'] if states else [])]
    parts['declarations'] += declarations
    return [declare(bg + '_' + n) for n in names], receive(bg + '_render', 'background_render', [
        when(active() & detailed(), [for_act(acts, act, shown)]),
    ])


# a view y (a strip's or tile's top edge) at or below the drawn water line, as a 0/1 reporter
def when_wet(y):
    return ~((y + V.camera_y) > V.s3k_water_visual_y)
