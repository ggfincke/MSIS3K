# zones/marble-garden/world/world.py
# marble garden's terrain & deformed background sprites for each act, over the engine's cell tiler, & the screen shake

from engine.core.tables import read_table
import math
from collections.abc import Callable
from typing import TYPE_CHECKING, NamedTuple, TypedDict

from engine.core.acts import for_act
from engine.core.blocks import L, V, declare, floor, list_, receive, scalar, set_, until, when
from engine.core.fence import stamper
from engine.core.js_compat import js_truthy
from engine.world.shake import SHAKE_REACH, shake_tables
from engine.world.shake import shake_tick as screen_shake
from engine.world.terrain import active, art_list, detailed, sprite, terrain_acts
from zones.marble_garden.bosses.miniboss import ARENA_Y
from zones.marble_garden.manifest import manifest

if TYPE_CHECKING:
    from engine.presentation.stage import PresentationContext, ZoneWorld

# the cloud drift accumulators' per-tick steps: MGZ1_Deform's $500 & MGZ2_BGDeform's $800 (16.16)
DRIFT_STEP = {1: 0x500 / 65536, 2: 0x800 / 65536}
# the closing fade's 16 steps (Pal_MGZFadeCNZ) begin these many ticks after the clear panel shows: word_4AE7C's delays,
# each lasting its delay + 1, the first at once
FADE_STARTS = read_table('zones/marble-garden/assets/tables/world-world.json', 'FADE_STARTS', list, 16)
FADE_TICKS = FADE_STARTS[-1] + 1
# the fade step each clear tick shows: the starts at or before the tick before it, less one
FADE_STEP = [sum(1 for start in FADE_STARTS if start <= max(t - 1, 0)) - 1 for t in range(FADE_TICKS + 1)]

# * the view mapping: the native 320x224 screen's centre maps to the view's centre, the bands at native speeds
# detail: zones/marble-garden/docs/NOTES.md#NATIVE
NATIVE = {'halfWidth': 160, 'halfHeight': 112}


# the body of mgz_shake_tick (game.py's cameraTick calls it last): engine/world/shake.py's ShakeScreen_Setup & Do_ShakeSound
# (moving only the drawn camera) & each act's cloud drift & terrain animation clock, since it runs once a play tick,
# sonic's death included (engine/game.py camera_dead_tick); reads c['has']
def shake_tick(c):
    has = c['has']
    return [
        # AnimateTiles_MGZ returns early while Boss_flag is set (obj_boss_started: the miniboss, each drill & the end boss)
        when(~V.obj_boss_started, [V.mgz_anim_ticks.change(1)]),
        screen_shake(),
        V.mgz_bg_drift.change(DRIFT_STEP[1]) if has(1) else [],
        # Events_bg+$0E stops act 2's drift, & MGZ2_BGEventTrigger clears it as it sets the flag
        when(V.mgz2_bg_drift_stop, [V.mgz2_bg_drift.set(0)], else_=[V.mgz2_bg_drift.change(DRIFT_STEP[2])])
        if has(2) else [],
    ]


# each act's sprites, tables & art join only a build holding it; decoded is the entry's decoded acts (index.py: each
# built act's placements & collision, by 'act1' & 'act2')
# * each world sprite's art is its catalog art then the blank, so the tables' costume numbers follow it; a terrain
# pass's art is the held acts' named cells merged by image (terrain_acts), at bitmap resolution 2 drawn at 200%
def create_world(c: PresentationContext, decoded) -> ZoneWorld:
    catalog, view, acts, blank = c['catalog'], c['view'], c['acts'], c['blank']
    parts = {'declarations': [], 'targets': [], 'media': [], 'procedures': []}
    seam = _seam(view, catalog, decoded) if 1 in acts and 2 in acts else None
    if seam is not None:
        parts['declarations'].append(list_('mgz_seam_chunks', seam['chunks']))
    held = []
    for act in acts:
        section = catalog if act == 1 else catalog['act2']
        held.append((act, section, _terrain_hooks(act, section, decoded['act' + str(act)]['collision']['layout'],
                                                  seam if act == 1 else None)))
        _background(act, section, view, acts, blank, parts)
    # the terrain sprites go ahead of the backgrounds
    terrain = terrain_acts(held, manifest=manifest, view=view, acts=acts, blank=blank)
    parts['declarations'] = [*shake_tables(), scalar('mgz_anim_ticks'), *terrain['declarations'],
                             *parts['declarations']]
    for key in ('targets', 'media'):
        parts[key] = terrain[key] + parts[key]
    return parts


class ActSeam(TypedDict):
    # act 1's chunk rows the held arena view shows
    rows: range
    # the seam's first chunk column & its column count
    first: int
    columns: int
    # act 2's chunk ids over those rows & columns, row by row
    chunks: list[int]


# the act swap's seam: story.py's act 1 results pan the arena camera to act 2's post-swap camera, so in the arena's
# rows act 1 draws act 2's chunks from the shift's column on and the swap shows the same picture. adaptation: S3K's
# 320 px screen only shows the shared first 320 px; the wider view sees act 2's start in act 1's unseen margin
# * a seam chunk must draw the same cells in both acts, since act 1 stamps it from its own cell table
def _seam(view, catalog, decoded) -> ActSeam:
    shift_x, shift_y = manifest['actShift']['x'], manifest['actShift']['y']
    if shift_x % 128 or shift_y % 128:
        raise ValueError('Marble Garden act shift must be whole chunks')
    first, row_shift = -shift_x // 128, shift_y // 128
    columns = math.ceil(view['width'] / 128)
    # the rows the held arena view shows (its native top $E10, boss.py ARENA_Y, less the taller view's margin) & one
    # more on each side
    top = -ARENA_Y - 0x70 + NATIVE['halfHeight'] - view['height'] / 2
    rows = range(math.floor(top / 128) - 1, math.floor((top + view['height'] - 1) / 128) + 2)
    act2 = decoded['act2']['collision']
    chunks = [act2['layout'][(row - row_shift) * act2['widthChunks'] + column] for row in rows for column in range(columns)]
    records = {1: {e['name']: e for e in catalog['terrain']}, 2: {e['name']: e for e in catalog['act2']['terrain']}}
    tables = {1: catalog['cellTable']['chunks'], 2: catalog['act2']['cellTable']['chunks']}

    # a chunk's cell entries w/ every image name (a static cell's or an animated frame's) read as its pixels
    def pixels(act, value):
        if isinstance(value, str):
            return records[act][value]['rgbaSha256'] if value in records[act] else value
        if isinstance(value, dict):
            return {key: pixels(act, item) for key, item in value.items()}
        return [pixels(act, item) for item in value] if isinstance(value, list) else value

    def cells(act, chunk):
        return pixels(act, tables[act].get(str(chunk), {}))

    if any(cells(1, chunk) != cells(2, chunk) for chunk in set(chunks)):
        raise ValueError('Marble Garden act swap seam chunks must draw alike in both acts')
    return {'rows': rows, 'first': first, 'columns': columns, 'chunks': chunks}


# an act's terrain hooks (engine/world/terrain.py terrain_acts): one slot per chunk id & cell of each pass from the cellTable:
# a static cell or the AniPLC frames animating it; act 2's run on to the quake images' ids, which mgz2_chunk_art
# points the quake's chunks at during a quake; an empty cell draws the blank
def _terrain_hooks(act, section, placed, seam: ActSeam | None = None):
    act_size = manifest['acts'][str(act)]
    width_chunks, height_chunks, wrap = act_size['widthChunks'], act_size['heightChunks'], act_size.get('wrap')
    layout = 'act1_layout' if act == 1 else 'act2_layout'
    # * terrain_acts checks the cells tile a chunk, so the division is exact
    k = 128 // section['cellTable']['cellSize']
    quake = section.get('quake')

    # a wrapping act's row runs past the map, so the row work reads the layout row mod the map height
    def layout_row(get):
        return floor(get('row') / k) % height_chunks if js_truthy(wrap) else floor(get('row') / k)

    def placed_chunk(get):
        return L[layout][get('row_base') + floor(get('column') / k)]

    # act 2's cell redirects the placed chunk through mgz2_chunk_art (identity until a quake) before its slot lookup
    def art_chunk(get):
        return L.mgz2_chunk_art[placed_chunk(get) + 1] if act == 2 else placed_chunk(get)

    # a cell's runs count every quake image's art over a quake chunk (the collapse only writes a chunk back or chunk
    # 0, which is empty)
    def drawn(chunk):
        if chunk not in quake['chunks']:
            return [chunk]
        return [chunk, *(quake['syntheticChunkBase'] + i for i in range(len(quake['images'])))]

    # act 2's play rewrites what a cell reads in two places, which key its terrain's stamp cache: the quake's
    # mgz2_chunk_art items & the collapse's layout cells
    # * boss2.py's MGZ2_LevelCollapse clears every cell of the catalog's collapse cells in one step & restores them in
    # one step, so its first cell (non-empty, so cleared & placed read apart) keys them all
    def quake_key():
        r, column = section['collapse']['cells'][0]
        return [*(L.mgz2_chunk_art[chunk + 1] for chunk in quake['chunks']), L[layout][r * width_chunks + column + 1]]

    quake_hooks = {
        'chunkCount': lambda: quake['syntheticChunkBase'] + len(quake['images']),
        'drawn': drawn,
        'key': quake_key(),
    } if act == 2 else {}
    if seam is None:
        return {
            **quake_hooks,
            'chunkAt': lambda row, column: placed[row * width_chunks + column],
            # the cells run on the terrain animation clock (mgz_anim_ticks, which stops during a boss & restarts w/ the
            # stage clock; story.py's loadExtra resets it)
            'clock': V.mgz_anim_ticks, 'locals': ['row_base'],
            'row': lambda get, put, _priority=None: [put('row_base', layout_row(get) * width_chunks + 1)],
            'cell': lambda get, put, _priority=None: [put('lookup', art_chunk(get) + 1)],
        }
    # act 1 w/ the act swap's seam (_seam): its rows draw act 2's chunks over the seam's columns, its runs reaching past
    # the map's right edge; seam_base is a seam row's first item in mgz_seam_chunks (0 off the seam's rows)
    rows, first, columns = seam['rows'], seam['first'], seam['columns']
    end = first + columns

    def chunk_at(row, column):
        if row in rows and first <= column < end:
            return seam['chunks'][(row - rows[0]) * columns + column - first]
        return placed[row * width_chunks + column] if column < width_chunks else 0

    def seam_row(get, put):
        r = layout_row(get)
        return [put('seam_base', 0), when(~(r < rows[0]) & (r < rows[-1] + 1), [
            put('seam_base', (r - rows[0]) * columns + 1),
        ])]

    def seam_cell(get, put):
        column = floor(get('column') / k)
        return when((get('seam_base') > 0) & ~(column < first) & (column < end), [
            put('lookup', L.mgz_seam_chunks[get('seam_base') + (column - first)] + 1),
        ], else_=[put('lookup', placed_chunk(get) + 1)])

    return {
        'chunkAt': chunk_at, 'columns': lambda: max(width_chunks, end) * k,
        'clock': V.mgz_anim_ticks, 'locals': ['row_base', 'seam_base'],
        'row': lambda get, put, _priority=None: [put('row_base', layout_row(get) * width_chunks + 1), seam_row(get, put)],
        'cell': lambda get, put, _priority=None: [seam_cell(get, put)],
    }


# the deformed plane as 512 px strips that never cross a band; the full plane image (layer full) is only the menu
# shot's, so it stays out of the media
def _background(act, section, view, acts, blank, parts):
    draw = stamper(view)
    half_height = view['height'] / 2
    view_top = half_height - NATIVE['halfHeight']
    bands = section['backgroundBands']
    strips = sorted([e for e in section['background'] if e.get('layer') == 'deformed'], key=lambda e: e['strip'])
    if bands['wrapWidth'] != 512 or any(
            e['strip'] != i or e['width'] != 512 or (i and e['top'] != strips[i - 1]['top'] + strips[i - 1]['height'])
            for i, e in enumerate(strips)):
        raise ValueError(f'Act {act} background strips must be contiguous & 512 px wide')
    if strips[-1]['top'] + strips[-1]['height'] != bands['deformedHeight']:
        raise ValueError(f'Act {act} background strips must cover the deformed plane')
    if bands.get('driftAccumulatorPerTick') != DRIFT_STEP[act]:
        raise ValueError(f"Act {act} cloud drift step differs from the catalog's")
    prefix = 'mgz' if act == 1 else 'mgz2'
    parts['declarations'].append(scalar(prefix + '_bg_drift'))
    bg = prefix + '_background'
    target_name = 'Marble Garden Background' + ('' if act == 1 else ' 2')

    def get(n):
        return V[bg + '_' + n]

    def put(n, value):
        return set_(bg + '_' + n, value)

    # one plane row's 512 px pieces across the view from its plane x at the view's left; costume(column) is the piece's
    # costume number for a plane column
    def stamp_row(left, y, costume):
        return [
            put('left', left), put('column', floor(get('left') / 512)),
            put('column_x', -view['halfWidth'] - get('left') % 512),
            until(~(get('column_x') < view['halfWidth']), [
                draw(get('column_x'), y, costume(get('column'))), V[bg + '_column_x'].change(512),
                V[bg + '_column'].change(1),
            ]),
        ]

    # each act's plane: its declarations, its render script under the act test, its own variables & its art
    plane = _act1_plane if act == 1 else _act2_plane
    declarations, script, names, art = plane(
        _PlaneInputs(section, view, blank, bands, strips, half_height, view_top, get, put, stamp_row))
    # the closing sequence needs the source scenery and palette fade even in low detail; reset owns these flags
    show_background = detailed() | (V.mgz_collapse > 0) | V.mgz_fade if act == 2 else detailed()
    parts['declarations'] += declarations
    parts['targets'].append(sprite(bg, target_name, [declare(bg + '_' + n) for n in names], [
        receive(bg + '_render', 'background_render', [when(active() & show_background, [for_act(acts, act, script)])]),
    ], [], {'size': 200}))
    parts['media'].append({'targetName': target_name, 'entries': art['entries'], 'bitmapResolution': 2})


# what a background plane builder reads from _background: the act's catalog section & view, the deformed strips, and
# the act's sprite variable helpers (get & put name its variables, stamp_row draws one plane row)
class _PlaneInputs(NamedTuple):
    section: dict
    view: dict
    blank: object
    bands: dict
    strips: list
    half_height: float
    view_top: float
    get: Callable
    put: Callable
    stamp_row: Callable


# MGZ1_Deform: background y is the shake alone, so each piece's view row is fixed; a band's scroll is
# floor(source x * speed + multiplier * accumulator + constant) + offset, w/ the accumulator s3 reads before this
# tick's $500, which mgz_shake_tick has already added
def _act1_plane(inputs):
    _, view, blank, bands, strips, half_height, view_top, get, put, stamp_row = inputs
    # the strips' art merged by image
    art = art_list(strips, blank)
    # the sky strip repeats up & the last strip down past the plane by the view's margin plus the largest shake
    # * the sky strip's last 2 rows carry the cloud tops' dither, so its copies step 2 px less than its height and
    # each one's dithered rows lie under the next copy (stamped after it) or under the plane's own strip
    top, bottom = strips[0], strips[-1]
    sky_step = top['height'] - 2
    above = math.ceil((view_top + SHAKE_REACH) / sky_step)
    below = math.ceil((view['height'] - view_top - bands['planeHeight'] + SHAKE_REACH) / bottom['height'])
    pieces = [
        *({'entry': top, 'row': -(above - k) * sky_step} for k in range(above)),
        *({'entry': e, 'row': e['top']} for e in strips),
        *({'entry': bottom, 'row': bands['planeHeight'] + k * bottom['height']} for k in range(below)),
    ]
    # * the js builds the source x once & every band's scroll shares it
    source = V.camera_x - NATIVE['halfWidth']

    def band_left(band):
        speed = band['speedNumerator'] / band['speedDenominator']
        drift = V.mgz_bg_drift * band['driftMultiplier'] + (band['driftConstant'] - band['driftMultiplier'] * DRIFT_STEP[1])
        return floor(source * speed + drift) + (band['offset'] + NATIVE['halfWidth'] - view['halfWidth'])

    # consecutive pieces of one band share its scroll
    runs = []
    for piece in pieces:
        if runs and runs[-1]['band'] == piece['entry']['band']:
            runs[-1]['pieces'].append(piece)
        else:
            runs.append({'band': piece['entry']['band'], 'pieces': [piece]})

    def run_rows(run):
        return [
            put('band_left', band_left(bands['bands'][run['band']])),
            [stamp_row(get('band_left'), (half_height - view_top - piece['row']) + get('shake'),
                       lambda column, entry=piece['entry']: art['number'](entry['name']))
             for piece in run['pieces']],
        ]

    script = [put('shake', V.s3k_shake_offset * V.opt_shake), [run_rows(run) for run in runs]]
    return [], script, ['shake', 'band_left', 'left', 'column', 'column_x'], art


# MGZ2_BGDeform: the 23 deformed bands (rows 0-511) wrap every 512 px; MGZ2_BGDrawArray draws rows 512-895 undeformed
# at the static x as 512x32 tiles across the 3,072 px plane, so a piece is a strip (1 tile) or a static row (6)
def _act2_plane(inputs):
    section, view, blank, bands, strips, half_height, view_top, get, put, stamp_row = inputs
    stat = bands['static']
    columns = stat['columns']

    def named(name):
        return next((e for e in section['background'] if e.get('name') == name), None)

    static_rows = [[named(n) for n in stat['tiles'][r * columns:(r + 1) * columns]] for r in range(stat['rows'])]
    static_tiles = [e for row in static_rows for e in row]
    if any(e is None or e.get('layer') != 'static' or e['top'] != stat['top'] + i // columns * stat['tileHeight']
           or e.get('left') != i % columns * 512 for i, e in enumerate(static_tiles)):
        raise ValueError("Act 2 static background tiles must be the plane's rows in order")
    # the closing fade's pieces, step by step: each strip, then each static row's column 0 tile, w/ that step's palette
    # line 4 (catalog fade)
    fade_steps, fade_count = bands['fade']['steps'], len(strips) + stat['rows']
    fade = sorted([e for e in section['background'] if e.get('layer') == 'fade'], key=lambda e: (e['fadeStep'], e['piece']))
    fade_tops = [e['top'] for e in [*strips, *(row[0] for row in static_rows)]]
    if len(fade) != fade_steps * fade_count or len(FADE_STARTS) != fade_steps or any(
            e['fadeStep'] != i // fade_count or e['piece'] != i % fade_count or e['top'] != fade_tops[i % fade_count]
            for i, e in enumerate(fade)):
        raise ValueError('Act 2 fade pieces must be every strip & static row for each fade step')
    # the pieces' tiles, strips then the static rows' tiles in order, then the fade's, & their art merged by image:
    # mgz2_bg_costume holds each tile's costume number & a piece's costume is its first tile's item there, so a static
    # row's tiles stay in consecutive items while their costumes may be shared
    tiles = [*strips, *static_tiles, *fade]
    art = art_list(tiles, blank)

    # a tile's 1-based item, found by identity as js's indexOf does
    def first(e):
        return next(i for i, tile in enumerate(tiles) if tile is e) + 1

    still = {'speedNumerator': 0, 'speedDenominator': 1, 'driftMultiplier': 0, 'offset': 0}
    pieces = [
        *({'top': e['top'], 'height': e['height'], 'band': bands['bands'][e['band']], 'static': 0, 'costume': first(e),
           'tiles': 1} for e in strips),
        *({'top': row[0]['top'], 'height': stat['tileHeight'], 'band': still, 'static': 1, 'costume': first(row[0]),
           'tiles': columns} for row in static_rows),
    ]
    plane_height = bands['planeHeight']
    if pieces[-1]['top'] + pieces[-1]['height'] != plane_height:
        raise ValueError('Act 2 background pieces must cover the plane')
    if any(js_truthy(band.get('driftConstant')) for band in bands['bands']):
        raise ValueError('Act 2 bands carry no drift constant')

    def field(key, f):
        return list_('mgz2_bg_piece_' + key, [f(p) for p in pieces])

    def scroll_offset(p):
        return p['band']['offset'] + NATIVE['halfWidth'] - view['halfWidth']

    declarations = [
        field('bottom', lambda p: p['top'] + p['height']), field('top', lambda p: p['top']),
        field('speed', lambda p: p['band']['speedNumerator'] / p['band']['speedDenominator']),
        field('drift', lambda p: p['band']['driftMultiplier']), field('offset', scroll_offset),
        field('static', lambda p: p['static']), field('costume', lambda p: p['costume']),
        field('tiles', lambda p: p['tiles']), list_('mgz2_bg_costume', [art['number'](e['name']) for e in tiles]),
        list_('mgz2_bg_fade_step', [step + 1 for step in FADE_STEP]),
    ]

    def at(key, p):
        return L['mgz2_bg_piece_' + key][p]

    # a band's scroll in whole px, as the source draws it; a smooth-motion build keeps the fraction (to 1/65536 px, the
    # grain) while the end boss's fly-by x blends, so the flight's bands move evenly at the display rate, as hydrocity's
    # wall does
    def whole_px(x):
        return floor(x * get('grain')) / get('grain') if view['interpolated'] else floor(x)

    # a piece's plane x at the view's left: its band's scroll (s3 reads act 2's accumulator after this tick's $800), plus
    # the static x for the lower plane's rows
    def piece_left(p):
        band_scroll = whole_px(get('source') * at('speed', p) + V.mgz2_bg_drift * at('drift', p)) + at('offset', p)
        return band_scroll + at('static', p) * get('static_x')

    # only the rising floor reads all six static columns; normal scenery repeats its first 512 px. adaptation: the
    # rising floor's static rows draw column 1 for column 0 (blank from $280 down), as the wider view reaches 160 px
    # left of the 320 px screen's plane x where the event starts
    # * a fading piece draws its step's art (static rows at column 0, as every mode but 8 draws them)
    first_fade = len(strips) + len(static_tiles)

    def piece_row(p, row):
        def costume(column):
            tile = column % get('tiles')
            return L.mgz2_bg_costume[at('costume', p) + tile + (tile.eq(0) & (get('tiles') > 1))]

        return [
            put('tiles', 1), when(V.mgz2_bg_mode.eq(8), [put('tiles', at('tiles', p))]),
            when(get('fade').eq(0), [stamp_row(piece_left(p), half_height - (row - get('top')), costume)], else_=[
                stamp_row(piece_left(p), half_height - (row - get('top')),
                          lambda column: L.mgz2_bg_costume[first_fade + (get('fade') - 1) * fade_count + p]),
            ]),
        ]

    # * the js builds the view's bottom once & every use shares it
    view_bottom = get('top') + view['height']

    # the native camera's top from a drawn camera y
    def native_top(camera_y):
        return 0 - camera_y - NATIVE['halfHeight']

    first_height, tile_height = pieces[0]['height'], stat['tileHeight']
    script = [
        put('shake', V.s3k_shake_offset * V.opt_shake),
        # loc_4AE36's step (1-based, 0 before the clear panel) once the clear panel shows w/ the capsule's fade set
        put('fade', 0),
        when(V.mgz_fade & V.mode.eq('clear'), [
            put('fade', L.mgz2_bg_fade_step[floor(V.clear_ticks) + 1]),
            when(V.clear_ticks > FADE_TICKS, [put('fade', fade_steps)]),
        ]),
        # the bands' x source: the camera, or the end boss's fly-by x (Events_bg+$0C under FG routine 8) while it is nonzero
        when(V.mgz2_bg_fly_x.eq(0), [put('source', V.camera_x - NATIVE['halfWidth'])], else_=[
            put('source', V.mgz2_bg_fly_x - NATIVE['halfWidth']),
        ]),
        [
            put('grain', 1), when(V.hfr_smooth & ~V.mgz2_bg_fly_x.eq(0), [put('grain', 65536)]),
        ] if view['interpolated'] else [],
        # mode 8 (the rising floor): bg y = shaken camera y - $8F0 + floor offset & static x = camera x - $3200; modes
        # 0 & $C: y = (unshaken camera y, less $500 in $C) * 3/16 + shake & static x 0; the fly-by (16) keeps $C's y
        # detail: zones/marble-garden/docs/NOTES.md#_act2_plane
        when(V.mgz2_bg_mode.eq(8), [
            put('static_x', V.camera_x - (NATIVE['halfWidth'] + 0x3200)),
            put('top', native_top(V.camera_y) - 0x8f0 + V.mgz2_bg_offset),
        ], else_=[
            put('static_x', 0),
            put('top', native_top(V.camera_y + get('shake'))),
            when(V.mgz2_bg_mode.eq(0xc) | V.mgz2_bg_mode.eq(16), [put('top', get('top') - 0x500)]),
            put('top', floor(get('top') * (3 / 16)) + get('shake') - view_top),
        ]),
        put('top', get('top') - view_top),
        # above the plane the top cloud strip repeats up
        when(get('top') < 0, [
            put('row', floor(get('top') / first_height) * first_height),
            until(~(get('row') < 0), [piece_row(1, get('row')), get('row').change(first_height)]),
        ]),
        put('piece', 1),
        until((get('piece') > len(pieces)) | (at('bottom', get('piece')) > get('top')), [get('piece').change(1)]),
        until((get('piece') > len(pieces)) | ~(at('top', get('piece')) < view_bottom), [
            piece_row(get('piece'), at('top', get('piece'))), get('piece').change(1),
        ]),
        # below the plane the last static row repeats down
        when(view_bottom > plane_height, [
            put('row', plane_height),
            when(get('top') > plane_height, [
                put('row', plane_height + floor((get('top') - plane_height) / tile_height) * tile_height),
            ]),
            until(~(get('row') < view_bottom), [piece_row(len(pieces), get('row')), get('row').change(tile_height)]),
        ]),
    ]
    names = ['shake', 'fade', 'source', 'static_x', 'top', 'piece', 'row', 'left', 'column', 'column_x', 'tiles',
             *(['grain'] if view['interpolated'] else [])]
    return declarations, script, names, art
