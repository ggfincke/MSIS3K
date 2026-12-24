# zones/launch-base/world/world.py
# stamp launch base's terrain cells and its band-deformed backgrounds for both acts

from engine.core.acts import for_act
from engine.core.blocks import L, V, declare, floor, list_, receive, scalar, set_, until, when
from engine.player.characters import characters_live
from engine.core.fence import stamper
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.launch_base.world import act2_layout, death_egg, water_render
from zones.launch_base.events import triggers as events
from zones.launch_base.manifest import manifest

NATIVE = {'halfWidth': 160, 'halfHeight': 112}
# LBZ2_Deform's cloud accumulator (HScroll_table+$1E2) gains $E00 (16.16) each tick, read before the add
CLOUD_STEP = 0xE00 / 65536
# the catalog layers each act's background sprite stamps; act 2 paints scanlines from its atlas pages, not the strips
BACKGROUND_LAYERS = {1: ('strip',), 2: ('water-lines', 'egg-band')}


def background_tick(c):
    """Advance act 2's cloud drift once a play tick (game.py's cameraTick calls it)."""
    return [V.lbz2_bg_drift.change(CLOUD_STEP)] if c['has'](2) else []


def _terrain_hooks(act, layout):
    size = manifest['acts'][str(act)]
    width = size['widthChunks']

    def row(get, put, _priority=None):
        blocks = [put('row_base', floor(get('row') / 4) * width + 1)]
        if act == 2:
            blocks.append(water_render.terrain_scene(get('row') * -32, put))
        return blocks

    def cell(get, put, _priority=None):
        chunk = L[f'act{act}_layout'][get('row_base') + floor(get('column') / 4)]
        lookup = chunk * 3 + get('scene') + 1 if act == 2 else chunk * 2 + V.lbz_knux_palette + 1
        return [put('lookup', lookup)]

    return {
        **({'active': ~V.lbz_egg_swapped, 'key': [V.s3k_water_visual_y, water_render.palette_cache_key()],
            'stampCell': water_render.stamp_cell} if act == 2 else {}),
        'chunkAt': lambda r, c: layout[r * width + c], 'locals': ['row_base', *(['scene'] if act == 2 else [])],
        **({'clocks': {'aniplc-0': V.lbz_alarm_clock}} if act == 1 else {}),
        'clock': V.stage_ticks, 'row': row, 'cell': cell, **(events.terrain_hooks(layout) if act == 1 else {}),
    }


def _pieces(section, art, label):
    """Flatten the catalog's band pieces into the draw tables: one costume run per piece, phase-major then column."""
    bands = section['backgroundBands']
    columns = bands['columns']
    costumes, firsts = [], []
    for piece in bands['pieces']:
        firsts.append(len(costumes) + 1)
        for frame in piece['art'][label]:
            if len(frame) != columns:
                raise ValueError('Launch Base background piece is missing a column')
            costumes.extend(art['number'](name) for name in frame)
    return costumes, firsts


def _piece_tables(bands, view):
    """Give each piece's draw fields; building them also checks every piece names its band's fields."""
    pieces = bands['pieces']

    def band(piece):
        return bands['bands'][piece['band']]

    return {
        'top': [p['top'] for p in pieces],
        'bottom': [p['top'] + p['height'] for p in pieces],
        'speed': [band(p)['speedNumerator'] / band(p)['speedDenominator'] for p in pieces],
        'drift': [band(p)['drift'] for p in pieces],
        'offset': [band(p)['offset'] + NATIVE['halfWidth'] - view['halfWidth'] for p in pieces],
        'phased': [int(p['phased']) for p in pieces],
    }


def _background(c, act, section, parts):
    view, blank = c['view'], c['blank']
    draw = stamper(view)
    half_height = view['height'] / 2
    view_top = half_height - NATIVE['halfHeight']
    bands = section['backgroundBands']
    pieces, columns, phases = bands['pieces'], bands['columns'], bands['phases']
    labels = ('dry', 'wet') if act == 2 else ('dry', 'knuckles')
    art = art_list([r for r in section['background'] if r.get('layer') in BACKGROUND_LAYERS[act]], blank)
    prefix = 'lbz' if act == 1 else 'lbz2'
    bg = prefix + '_background'
    target_name = 'Launch Base Background' + ('' if act == 1 else ' 2')

    def get(n):
        return V[bg + '_' + n]

    def put(n, value):
        return set_(bg + '_' + n, value)

    def at(key, p):
        return L[f'{bg}_piece_{key}'][p]

    # act 2 draws through the water renderer, so only act 1 ships the strips & their tables; act 2 checks its own
    # against the catalog
    strips = art if act == 1 else art_list([r for r in section['background'] if r.get('layer') == 'strip'])
    tables = {}
    for label in labels:
        tables[label] = _pieces(section, strips, label)
    piece_tables = _piece_tables(bands, view)
    if act == 1:
        declarations = [
            *(list_(f'{bg}_piece_{key}', values) for key, values in piece_tables.items()),
            *(list_(f'{bg}_{label}_first', tables[label][1]) for label in labels),
            *(list_(f'{bg}_{label}_costume', tables[label][0]) for label in labels),
        ]
    else:
        declarations = [scalar('lbz2_bg_drift')]

    # a piece's plane x at the view's left: its band's integer scroll
    def piece_left(p):
        return floor(get('source') * at('speed', p)) + at('offset', p)

    def stamp_piece(p, label):
        first = L[f'{bg}_{label}_first'][p] + at('phased', p) * get('phase') * columns
        return [
            put('left', piece_left(p)), put('column', floor(get('left') / 512)),
            put('column_x', -view['halfWidth'] - get('left') % 512),
            until(~(get('column_x') < view['halfWidth']), [
                draw(get('column_x'), half_height - (at('top', p) - get('top')),
                     L[f'{bg}_{label}_costume'][first + get('column') % columns]),
                V[bg + '_column_x'].change(512), V[bg + '_column'].change(1),
            ]),
        ]

    # the pieces the view shows, top down; the top and bottom pieces repeat past the plane's edges
    def draw_pieces(label):
        first_height, last = pieces[0]['height'], len(pieces)
        view_bottom = get('top') + view['height']
        return [
            when(get('top') < 0, [
                put('row', floor(get('top') / first_height) * first_height),
                until(~(get('row') < 0), [
                    put('shift', get('row')), *_shifted(put, get, stamp_piece(1, label)),
                    V[bg + '_row'].change(first_height),
                ]),
            ]),
            put('piece', 1),
            until((get('piece') > last) | (at('bottom', get('piece')) > get('top')), [V[bg + '_piece'].change(1)]),
            until((get('piece') > last) | ~(at('top', get('piece')) < view_bottom), [
                stamp_piece(get('piece'), label), V[bg + '_piece'].change(1),
            ]),
            when(view_bottom > bands['planeHeight'], [
                put('row', bands['planeHeight']),
                until(~(get('row') < view_bottom), [
                    put('shift', get('row') - pieces[-1]['top']), *_shifted(put, get, stamp_piece(last, label)),
                    V[bg + '_row'].change(pieces[-1]['height']),
                ]),
            ]),
        ]

    if act == 2:
        # the water renderer draws act 2's normal plane; the strip plane's height must still be in the catalog
        if 'planeHeight' not in bands:
            raise ValueError('Launch Base background bands have no plane height')
        surface = water_render.Background(c, section)
        script = [when(~V.lbz_egg_swapped, surface.script(), else_=death_egg.background(c))]
    else:
        native_top = 0 - V.camera_y - NATIVE['halfHeight']
        source = V.camera_x - NATIVE['halfWidth']
        # LBZ1_Deform: bg y is the camera's / 16; the tile phase (Events_bg+$10 - Camera_X_pos_BG_copy) & $1F
        locate = [put('top', floor((native_top - V.lbz_draw_shake) / 16) + V.lbz_draw_shake - view_top),
                  put('phase', (floor(source / 32) - floor(source / 16)) % phases)]
        dry = draw_pieces('dry')
        if characters_live(view):
            dry = [when(V.s3k_char.eq(2), draw_pieces('knuckles'), else_=dry)]
        script = [put('source', source), put('shift', 0), *locate, *dry]
    names = ['source', 'top', 'phase', 'piece', 'row', 'shift', 'left', 'column', 'column_x'] if act == 1 else []
    parts['declarations'] += declarations
    parts['targets'].append(sprite(bg, target_name, [declare(bg + '_' + n) for n in names], [
        receive(bg + '_render', 'background_render', [when(active() & detailed(), [for_act(c['acts'], act, script)])]),
    ], [], {'size': 200}))
    if act == 2:
        surface.install(parts['targets'][-1], art)
        death_egg.install_background(c, parts['targets'][-1], art)
    parts['media'].append({'targetName': target_name, 'entries': art['entries'], 'bitmapResolution': 2})


# a repeated piece stamps as its own piece moved down by the shift (its piece top - get('top') read through shift)
def _shifted(put, get, blocks):
    return [put('top', get('top') - get('shift')), *blocks, put('top', get('top') + get('shift'))]


def create_world(c, decoded):
    parts = {'targets': [], 'media': [], 'declarations': [], 'procedures': []}
    if 2 in c['acts']:
        # 0 the normal LBZ2_Deform plane; the death egg unit's modes take over the background past it
        parts['declarations'].append(scalar('lbz2_bg_mode'))
    held = []
    for act in c['acts']:
        section = c['catalog'] if act == 1 else c['catalog']['act2']
        layout = decoded[f'act{act}']['collision']['layout']
        hooks = _terrain_hooks(act, layout)
        if act == 1:
            events.tower_world(c, layout, parts)
        else:
            hooks = act2_layout.include_passage(hooks, layout)
            if len(c['acts']) > 1:
                parts['declarations'].append(act2_layout.handoff_cells(layout))
        held.append((act, section, hooks))
        _background(c, act, section, parts)
    terrain = terrain_acts(held, manifest=manifest, view=c['view'], acts=c['acts'], blank=c['blank'])
    if 2 in c['acts']:
        water_render.attach_terrain(terrain, c, c['catalog']['act2'])
    for key in ('targets', 'media', 'declarations'):
        parts[key] = terrain[key] + parts[key]
    death_egg.append_world(c, parts)
    return parts
