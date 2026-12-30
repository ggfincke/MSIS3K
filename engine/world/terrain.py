# engine/world/terrain.py
# the hidden-stamper sprite shape, the cell tiler, a build's terrain & the animation & cell tables every zone's world sprites share

import math
from collections.abc import Callable
from typing import Required, TypedDict

from engine.core.acts import act_names, for_act
from engine.core.blocks import L, V, call, declare, floor, join, list_, procedure, receive, repeat, sub, until, when
from engine.core.blocks import mod as mod_block
from engine.core.fence import stamper
from engine.core.js_compat import js_entries, js_number_text, js_string, js_truthy, keyed, ordered_unique


# a missing key's value in a thrown message, as js concatenates undefined
def _text(value):
    return 'undefined' if value is None else js_string(value)


# the clock sets mode_active to 1 for play, pause & clear right before the render broadcasts
def active():
    return V.mode_active.eq(1)


# the low detail option skips the backgrounds', water surface's & extra effects' stamps; any state they own still updates
def detailed():
    return ~V.opt_detail


# each script's body runs as one warp procedure the script calls
def sprite(id, name, declarations, scripts, costumes=None, properties=None):
    procedures = [
        procedure(source['id'] + '_warp', source['file']['root']['body']['blocks'],
                  comment=source.get('editorComment'))
        for source in scripts
    ]
    # each script keeps its hat & other metadata, its body swapped for the call & any note moved to its warp procedure
    calls = [
        {**{key: value for key, value in source.items() if key != 'editorComment'},
         'file': {**source['file'], 'root': {**source['file']['root'], 'body': {'blocks': [call(warp['id'])]}}}}
        for source, warp in zip(scripts, procedures)
    ]
    return {
        'id': id,
        'name': name,
        'declarations': declarations,
        'procedures': procedures,
        'costumes': [] if costumes is None else costumes,
        'properties': {'visible': False, 'x': 0, 'y': 0, 'size': 100, 'direction': 90, 'rotationStyle': "don't rotate",
                       **({} if properties is None else properties)},
        'scripts': calls,
    }


# the 1 px costume engine/presentation/stage.py emits, which a sprite w/o art & an empty group draw
BLANK_COSTUME = 'hydro-blank'


# a group's costume names, one per tick of its source timing; an empty group draws the blank
def _timeline(entry):
    animation = entry.get('animation') if entry is not None else None
    frames = animation.get('frames') if animation is not None else None
    if frames is None:
        name = entry.get('name') if entry is not None else None
        frames = [BLANK_COSTUME if name is None else name]
    durations = animation.get('durationsTicks') if animation is not None else None
    if durations is None:
        durations = [1]
    # a frame past the durations, or one whose duration is missing, holds one tick
    names = []
    for i, name in enumerate(frames):
        duration = durations[i] if i < len(durations) else None
        names += [name] * max(1, 1 if duration is None else duration)
    return names


# a group slot's costume number in the sprite that draws it: costumes(slot) lists that sprite's costume names in the
# order the build adds them, so the number never reaches the fence the build appends after them
def costume_number(costumes, slot, name):
    names = costumes(slot)
    if name not in names:
        raise ValueError(f'Animation table costume {js_string(name)} (group {js_string(slot)}) is not in its sprite')
    return names.index(name) + 1


# animation tables retain source timing while a cell only indexes the current pose; each entry is a costume number,
# so the switch never scans the sprite's costume names; number(slot, name) is a name's costume number in the slot's sprite
def animation_tables(groups, prefix, number):
    offsets, periods, numbers = [], [], []
    for slot, entry in enumerate(groups):
        offsets.append(len(numbers) + 1)
        names = _timeline(entry)
        periods.append(len(names))
        numbers += [number(slot, name) for name in names]
    return [list_(prefix + '_offset', offsets), list_(prefix + '_period', periods), list_(prefix + '_index', numbers)]


# the intro palette swaps a few static groups for one costume each: a group slot's number, or 0 to keep its timeline;
# number(slot, name) is a name's costume number in the slot's sprite
def intro_overrides(groups, intro_groups, id, number):
    def override(slot, entry):
        # * the same group object (or both empty) keeps its timeline, as the js compares by identity; a slot past the
        # intro groups is js's undefined, which matches nothing & draws the blank
        held = slot < len(intro_groups)
        intro = intro_groups[slot] if held else None
        if held and intro is entry:
            return 0
        names = ordered_unique(_timeline(intro))
        if len(names) != 1:
            raise ValueError(f'Intro palette group {slot} must be one static costume')
        return number(slot, names[0])

    return list_(id, [override(slot, entry) for slot, entry in enumerate(groups)])


# a sprite's art: one costume per distinct image (rgbaSha256, width, height & pivot) in first-appearance order, the
# blank (if any) last; names lists the costumes' names & number(name) maps every entry's name, merged ones included, to
# its number
def art_list(entries, blank=None):
    kept, by_image, numbers = [], {}, {}
    for entry in entries:
        if entry['name'] in numbers:
            raise ValueError(f"Art list repeats {entry['name']}")
        if not js_truthy(entry.get('rgbaSha256')):
            raise ValueError(f"Art list entry {entry['name']} has no rgbaSha256")
        image = (entry['rgbaSha256'], entry.get('width'), entry.get('height'), entry['pivot']['x'], entry['pivot']['y'])
        if image not in by_image:
            kept.append(entry)
            by_image[image] = len(kept)
        numbers[entry['name']] = by_image[image]
    if js_truthy(blank):
        kept.append(blank)
        numbers[blank['name']] = len(kept)

    def number(name):
        if name not in numbers:
            raise ValueError(f'Art list has no costume {js_string(name)}')
        return numbers[name]

    return {'entries': kept, 'names': [e['name'] for e in kept], 'number': number}


# the terrain passes, low then high priority
PASSES = ('low', 'high')


# a cellTable's entries (None, a static cell's record name or {bank, animation}) as one list per pass, low then
# high: slot (chunk * variants + variant) * cellsPerChunk + cell for chunk ids 0 to chunk_count - 1, None where the
# table has no pass
def cell_slots(table, chunk_count):
    n, variants = table['cellsPerChunk'], table['variants']
    stride = len(variants) * n
    cells_a_chunk = (128 / table['cellSize']) ** 2
    if n != cells_a_chunk:
        raise ValueError(f'A cell table of {js_number_text(table["cellSize"])} px cells must hold '
                         f'{js_number_text(cells_a_chunk)} cells a chunk')
    passes = [[None] * (chunk_count * stride) for _ in PASSES]
    for id, by_pass in js_entries(table['chunks']):
        if not 0 <= int(id) < chunk_count:
            raise ValueError(f'Cell table chunk {id} is past the {js_number_text(chunk_count)} chunk ids')
        for pass_, by_variant in js_entries(by_pass):
            for variant, cells in js_entries(by_variant):
                p = PASSES.index(pass_) if pass_ in PASSES else -1
                w = variants.index(variant) if variant in variants else -1
                if p < 0 or w < 0 or len(cells) != n:
                    raise ValueError(f'Cell table chunk {id} has a bad {pass_} {variant} row')
                start = (int(id) * len(variants) + w) * n
                passes[p][start:start + n] = cells
    return passes


# a patched cell (opt-in): a static base (or None) under one animated patch per bank that changes it, each on its own
# sequence, as tools/media/s3k_assets.py emit_cell_pass writes a cell several banks animate
def is_patched(entry):
    return isinstance(entry, dict) and 'patches' in entry


# the record names one act's pass entries draw, in first-appearance order: each static cell & its intro twin
# (intro(name) names one, or None; opt-in), each animated cell's frames & each patched cell's base & patch frames
def cell_names(entries, intro=None):
    names = []
    for e in entries:
        if e is None:
            continue
        if isinstance(e, str):
            names.append(e)
            if intro is not None and js_truthy(intro(e)):
                names.append(intro(e))
        elif is_patched(e):
            names += [e['base']] if e.get('base') is not None else []
            for patch in e['patches']:
                names += patch['animation']['frames']
        else:
            names += e['animation']['frames']
    return ordered_unique(names)


# the cell tables of one terrain pass (prefix_slot, _cell, _start, _period, _frames & _intro / _clock when asked) from
# cell_slots' pass entries (n cells a chunk & variant) & the pass sprite's art_list (its blank last)
# table layout & patched cells: engine/NOTES.md#cell_tables
def cell_tables(entries, n, prefix, art, intro=None, clocks=None):
    return _CellTables(n, prefix, art, intro, clocks).build(entries)


class _CellTables:
    """One cell_tables run, whose cell values share the tables they number sequences & groups into."""

    def __init__(self, n, prefix, art, intro, clocks):
        self.n, self.prefix, self.art, self.intro, self.clocks = n, prefix, art, intro, clocks
        self.blank, self.number = len(art['names']), art['number']
        self.slot, self.cell, self.start, self.period, self.frames, self.clock = [], [], [], [], [], []
        self.rows, self.sequences = {}, {}
        self.group, self.group_start, self.group_count, self.groups = [], [], [], {}
        self.twins = {} if intro is not None else None

    # the entry's table value: a static cell's costume, an animated cell's -sequence, a patched cell's blank + group
    def value(self, entry):
        if entry is None:
            return self.blank
        if isinstance(entry, str):
            return self._static(entry)
        if is_patched(entry):
            return self._patched(entry)
        return self._animated(entry)

    def _static(self, entry):
        intro = self.intro
        costume = self.number(entry)
        twin = self.number(intro(entry)) if intro is not None and js_truthy(intro(entry)) else 0
        if self.twins is not None:
            if self.twins.get(costume, twin) != twin:
                raise ValueError(f'Costume {costume} of {self.prefix} has two intro twins')
            self.twins[costume] = twin
        return costume

    # a patched cell's group: its base then each patch's sequence, shared by every cell w/ the same parts
    def _patched(self, entry):
        clocks = self.clocks
        parts = [self.number(entry['base'])] if entry.get('base') is not None else []
        for patch in entry['patches']:
            if js_truthy(clocks) and '+' in str(patch.get('bank')) and any(
                    bank in clocks for bank in str(patch['bank']).split('+')):
                raise ValueError(f'Joint patch {patch["bank"]} of {self.prefix} joins a bank on its own clock')
            parts.append(self._animated(patch))
        key = tuple(parts)
        if key not in self.groups:
            self.groups[key] = len(self.group_start) + 1
            self.group_start.append(len(self.group) + 1)
            self.group_count.append(len(parts))
            self.group.extend(parts)
        return self.blank + self.groups[key]

    def _animated(self, entry):
        clocks = self.clocks
        if not js_truthy(entry.get('animation')):
            raise ValueError(f'Cell entry of {self.prefix} is neither a name nor an animation')
        numbers = [self.number(name) for name in _timeline(entry)]
        if len(numbers) != entry['animation'].get('periodTicks'):
            raise ValueError(f'Cell entry {entry["animation"]["frames"][0]} timeline is not its period')
        # a bank on its own clock never shares a sequence w/ the same frames on another clock
        own = clocks.index(entry['bank']) + 1 if js_truthy(clocks) and entry.get('bank') in clocks else 0
        key = (tuple(numbers), own)
        if key not in self.sequences:
            self.sequences[key] = len(self.start) + 1
            self.start.append(len(self.frames) + 1)
            self.period.append(len(numbers))
            self.frames.extend(numbers)
            self.clock.append(own)
        return -self.sequences[key]

    def build(self, entries):
        prefix, n = self.prefix, self.n
        for at in range(0, len(entries), n):
            values = [self.value(entry) for entry in entries[at:at + n]]
            key = tuple(values)
            if key not in self.rows:
                self.rows[key] = len(self.cell)
                self.cell.extend(values)
            self.slot.append(self.rows[key])
        tables = [list_(prefix + '_slot', self.slot), list_(prefix + '_cell', self.cell),
                  list_(prefix + '_start', self.start), list_(prefix + '_period', self.period),
                  list_(prefix + '_frames', self.frames)]
        if self.intro is not None:
            tables.append(list_(prefix + '_intro', [self.twins.get(costume, 0)
                                                    for costume in range(1, self.blank + 1)]))
        if js_truthy(self.clocks):
            tables.append(list_(prefix + '_clock', self.clock))
        if self.group:
            tables += [list_(prefix + '_group', self.group), list_(prefix + '_group_start', self.group_start),
                       list_(prefix + '_group_count', self.group_count)]
        return tables


# the occupied runs of one terrain pass, as lists prefix_run_row & _runs: a row's runs are its maximal spans of occupied
# columns, each one item from * RUN_SPAN + to (to exclusive), closed by a sentinel past any column; item row + 1 of
# P_run_row is the row's first run
RUN_SPAN = 1000


def _run_span(columns):
    return max(RUN_SPAN, columns + 2)


def cell_runs(occupied, rows, columns, prefix):
    span = _run_span(columns)
    first, runs = [], []
    for r in range(rows):
        first.append(len(runs) + 1)
        for c in range(columns):
            # a run starts at an occupied column whose left neighbour is empty
            if not js_truthy(occupied(r, c)) or c > 0 and js_truthy(occupied(r, c - 1)):
                continue
            end = c + 1
            while end < columns and js_truthy(occupied(r, end)):
                end += 1
            runs.append(c * span + end)
        runs.append(span * span - 1)
    return [list_(prefix + '_run_row', first), list_(prefix + '_runs', runs)]


def _animated_frame(prefix, index):
    return L[prefix + '_index'][L[prefix + '_offset'][index] + V.stage_ticks % L[prefix + '_period'][index]]


# a cell's costume number: the timeline's, replaced by the group's intro costume while the intro palette shows
# * the palette test comes first, on its own, so play past the intro reads no override
def intro_index(prefix, intro, lookup, put):
    return [
        put('index', _animated_frame(prefix, lookup)),
        when(V.s3k_intro_palette, [when(L[intro][lookup] > 0, [put('index', L[intro][lookup])])]),
    ]


# a terrain band: a range of view px from the view's top, tiled from its own camera centre
class TerrainBand(TypedDict):
    top: int
    bottom: int
    # the band's camera centre, reporters or literals
    x: object
    y: object


class TerrainParams(TypedDict, total=False):
    stampCell: Callable | None
    """The params of terrain_passes, each of which engine/NOTES.md#terrain_passes describes."""

    act: Required[int]
    id_prefix: Required[str]
    rows: Required[int]
    columns: int
    mutable: bool
    locals_: Required[list[str]]
    blanks: Required[list[int]]
    cell: Required[Callable[..., list] | None]
    view: Required[dict]
    acts: Required[list[int]]
    cell_size: Required[int]
    row: Callable[..., list] | None
    intro: bool
    clock: object
    clocks: list | None
    wrap_rows: bool
    bands: list[TerrainBand] | None
    key: list | None
    patched: tuple[bool, bool] | list[bool]
    table_prefix: str
    map_row: Callable[[object], object] | None
    renders: tuple[str, str] | list[str] | None
    camera: tuple[object, object] | None
    active: object


# an offset plane can move completely offscreen. never scan beyond its end-of-row sentinel
def _bounded_row(params, get, put, view_columns, body):
    if 'columns' not in params:
        return body
    width = params['columns']
    if not params.get('camera') and params.get('bands') is None and width + view_columns < _run_span(width) - 1:
        return body
    return [when(get('first_column') < width, [when(get('end') > width, [put('end', width)]), body])]


# one act's terrain as two stamping scripts, low then high priority, tiling the view w/ cell_size px cells off
# cell_tables' & cell_runs' lists; params, bands & the stamp cache key: engine/NOTES.md#terrain_passes
# * cell runs once per chunk a row visits, so it may read the column only through its chunk column (floor(column / k))
# ! x, y & clock come from the caller & may be literals, so the blocks that take them first use the explicit sub & mod
def terrain_passes(params: TerrainParams):
    act, id_prefix, rows, locals_, blanks = (params[n] for n in ('act', 'id_prefix', 'rows', 'locals_', 'blanks'))
    cell, view, acts, cell_size = params['cell'], params['view'], params['acts'], params['cell_size']
    intro, wrap_rows, bands = params.get('intro', False), params.get('wrap_rows', False), params.get('bands')
    patched = params.get('patched', (False, False))
    row = params.get('row')
    row = (lambda *_: []) if row is None else row
    clock = params.get('clock')
    clock = V.stage_ticks if clock is None else clock
    clocks = params.get('clocks')
    clocks = [] if clocks is None else clocks
    key = params.get('key')
    key = [] if key is None else key
    # a plane's opt-ins (_act_cells planes): another id's cell tables, a row map, its own renders, camera & condition
    table_prefix, map_row, renders = params.get('table_prefix', id_prefix), params.get('map_row'), params.get('renders')
    camera, shown = params.get('camera') or (V.camera_x, V.camera_y), params.get('active')
    draw = stamper(view)
    # a cell's left or top edge sits up to cell_size - 1 px before the view's, so these many columns & rows cover it; k
    # cells span a 128 px chunk
    columns, k = math.ceil(view['width'] / cell_size) + 1, 128 / cell_size
    span = _run_span(params.get('columns', 0))
    mutable = params.get('mutable', False)
    view_bands = [{'top': 0, 'bottom': view['height'], 'x': camera[0], 'y': camera[1]}] if bands is None else bands

    def stamper_pass(pass_, priority):
        id = id_prefix + '_terrain_' + pass_
        tables_id = table_prefix + '_terrain_' + pass_

        def get(n):
            return V[id + '_' + n]

        def put(n, value):
            return get(n).set(value)

        # the runs are the pass's own, every other table its table prefix's
        def table(n, index):
            return L[(id if n in ('run_row', 'runs') else tables_id) + '_' + n][index]

        # the map row the view row reads: its runs, its chunk row & the map bound go by it, its drawn y by the view row
        def at_row():
            return get('row') if map_row is None else get('map_row')

        def run_from():
            return floor(get('span') / span)

        next_run = [get('run').change(1), put('span', table('runs', get('run')))]
        # an animated cell's frame on its sequence's clock: the stage clock, or its bank's own
        tick = [
            put('tick', clock),
            [when(table('clock', get('sequence')).eq(i + 1), [put('tick', own)]) for i, own in enumerate(clocks)],
        ] if clocks else []

        # each band keeps its own stamp cache: one item per stamp, its costume & its world x; one item per animated
        # stamp, its place in the stamps & its sequence; one item per row that stamps, its world y & its stamp count;
        # every name lives on the pass sprite
        cache_lists = ['stamp_costume', 'stamp_x', 'anim_at', 'anim_sequence', 'line_y', 'line_count']

        def band_names(b):
            suffix = '' if bands is None else '_' + str(b)
            return {n: id + '_' + n + suffix for n in ['key', *cache_lists]}

        # the cell value in index as one stamp in the cache: an animated cell's costume is its frame, which the replay
        # writes each render; a static cell takes its intro twin (twin) here, as the palette is in the cache key
        def stamp(names, twin):
            costumes, xs = L[names['stamp_costume']], L[names['stamp_x']]
            return [
                when(get('index') < 0, [
                    L[names['anim_at']].append(costumes.length + 1),
                    L[names['anim_sequence']].append(0 - get('index')),
                ], else_=[when(V.s3k_intro_palette, [
                    when(table('intro', get('index')) > 0, [put('index', table('intro', get('index')))]),
                ])] if twin else None),
                costumes.append(get('index')),
                xs.append(get('column') * cell_size + cell_size / 2),
            ]

        # one view row of cells into the cache: from the first run that ends past the view's first column, each run's
        # columns up to the view's end, each cell's stamp at the cell's centre, its y on the unwrapped row
        def record_row(names):
            costumes, xs = L[names['stamp_costume']], L[names['stamp_x']]
            return [
                row(get, put, priority),
                put('row_part', at_row() % k * k + 1),
                put('column', get('first_column')),
                put('run', table('run_row', (at_row() % rows if wrap_rows else at_row()) + 1)),
                put('span', table('runs', get('run'))),
                until(get('span') % span > get('column'), next_run),
                put('chunk_end', -1),
                put('line_from', costumes.length),
                until(~(run_from() < get('end')), [
                    when(run_from() > get('column'), [put('column', run_from())]),
                    put('stop', get('span') % span),
                    when(get('stop') > get('end'), [put('stop', get('end'))]),
                    repeat(get('stop') - get('column'), [
                        # one slot lookup per chunk: the cell hook & its slot hold until the run leaves the chunk
                        when(get('column') > get('chunk_end'), [
                            cell(get, put, priority),
                            put('slot_base', table('slot', get('lookup')) + get('row_part')),
                            put('chunk_end', get('column') - get('column') % k + (k - 1)),
                        ]),
                        put('index', table('cell', get('slot_base') + get('column') % k)),
                        # only an empty static cell is the blank: an animated frame & an intro twin never are
                        when(~get('index').eq(blanks[priority]), [
                            # a patched cell stamps its group's parts, base first, each as a cell of its own
                            when(get('index') > blanks[priority], [
                                put('part', table('group_start', get('index') - blanks[priority])),
                                repeat(table('group_count', get('index') - blanks[priority]), [
                                    put('index', table('group', get('part'))),
                                    stamp(names, False),
                                    get('part').change(1),
                                ]),
                            ], else_=stamp(names, intro)) if patched[priority] else stamp(names, intro),
                        ]),
                        get('column').change(1),
                    ]),
                    *next_run,
                ]),
                when(costumes.length > get('line_from'), [
                    L[names['line_y']].append(get('row') * -cell_size - cell_size / 2),
                    L[names['line_count']].append(costumes.length - get('line_from')),
                ]),
            ]

        # the band from its cache: each animated stamp's costume, its frame on its sequence's clock & its intro twin
        # while the palette shows (the palette test comes first, on its own, so play past the intro reads no override),
        # then every stamp in the order it was recorded, at its world position less the band's camera
        def replay(band, names):
            x, y = band['x'], band['y']
            costumes, xs, ys = L[names['stamp_costume']], L[names['stamp_x']], L[names['line_y']]
            frames = [
                get('stamp').change(1),
                put('sequence', L[names['anim_sequence']][get('stamp')]),
                tick,
                put('index', table('frames', table('start', get('sequence'))
                                   + mod_block(get('tick') if clocks else clock, table('period', get('sequence'))))),
                when(V.s3k_intro_palette, [
                    when(table('intro', get('index')) > 0, [put('index', table('intro', get('index')))]),
                ]) if intro else [],
                costumes.replace(L[names['anim_at']][get('stamp')], get('index')),
            ]

            stamp_cell = params.get('stampCell')
            def paint(x, y, costume):
                return stamp_cell(draw, x, y, costume, priority) if stamp_cell is not None else draw(x, y, costume)

            line = [
                get('line').change(1),
                put('draw_y', ys[get('line')] - y),
                repeat(L[names['line_count']][get('line')], [
                    get('stamp').change(1),
                    paint(xs[get('stamp')] - x, get('draw_y'), costumes[get('stamp')]),
                ]),
            ]
            return [
                put('stamp', 0),
                repeat(L[names['anim_at']].length, frames),
                put('stamp', 0),
                put('line', 0),
                repeat(ys.length, line),
            ]

        # a band's first row holds its top edge; an explicit band skips a row whose top is past its bottom edge
        # * the cache rebuilds only when its key changes (cell origin, an explicit band's top, intro palette, zone key),
        #   which fixes every stamp's cell value & world position; clocks & the in-cell camera apply at the replay
        def band_body(band, b):
            names = band_names(b)
            top, body = sub(0, band['y']) - 180, _bounded_row(params, get, put, columns, record_row(names))
            in_map = body if wrap_rows else when(~(at_row() < 0) & (at_row() < rows), body)
            if map_row is not None:
                in_map = [put('map_row', map_row(get('row'))), in_map]
            parts = [get('first_row'), *([top] if bands is not None else []), *([V.s3k_intro_palette] if intro else []),
                     *key]
            # one join per statement, so a long zone key never nests past the toolkit's json depth
            key_now = [put('key_now', get('first_column')),
                       [put('key_now', join(join(get('key_now'), ','), part)) for part in parts]]
            record = [
                [L[n].clear() for n in (names[n] for n in cache_lists)],
                put('end', get('first_column') + columns),
                put('row', get('first_row')),
                repeat(math.ceil((band['bottom'] - band['top']) / cell_size) + 1, [
                    when(get('row') * cell_size - top < band['bottom'], [in_map]) if bands is not None else in_map,
                    put('row', get('row') + 1),
                ]),
                V[names['key']].set(get('key_now')),
            ]
            return [
                put('first_column', floor(sub(band['x'], view['halfWidth']) / cell_size)),
                put('first_row', floor((top + band['top'] if js_truthy(band['top']) else top) / cell_size)),
                key_now,
                record if mutable and not key else when(~get('key_now').eq(V[names['key']]), record),
                replay(band, names),
            ]

        own = ['column', 'row', 'row_part', 'end', 'run', 'span', 'stop', 'lookup', 'sequence', 'index',
               *(['tick'] if clocks else []), 'first_column', 'first_row', 'key_now', 'chunk_end', 'slot_base',
               'line_from', 'stamp', 'line', 'draw_y', *(['part'] if patched[priority] else []),
               *(['map_row'] if map_row is not None else []), *locals_]
        declarations = [declare(id + '_' + n) for n in own]
        for b in range(len(view_bands)):
            names = band_names(b)
            declarations += [declare(names['key']), *(list_(names[n], []) for n in cache_lists)]
        drawn = [band_body(band, b) for b, band in enumerate(view_bands)]
        message = 'terrain_' + pass_ + '_render' if renders is None else renders[priority]
        render = receive(id + '_render', message, [
            when(active(), [for_act(acts, act, drawn if shown is None else [when(shown, drawn)])]),
        ])
        # a retry can restore an older layout and rewind its change counter to the last cached value
        stale = [V[band_names(b)['key']].set('') for b in range(len(view_bands))] if mutable and key else []
        return {'declarations': declarations, 'script': render, 'invalidate': stale}

    return [stamper_pass(pass_, priority) for priority, pass_ in enumerate(PASSES)]


class ActCellHooks(TypedDict, total=False):
    """A zone's terrain hooks for one act, in js keys, since the dict is data passed through.

    locals, row, cell, clock, bands & key pass through to terrain_passes, whose params they are.
    """

    # (chunk row, chunk column) -> the chunk the act draws there (past the map's right edge too, when columns widens it)
    chunkAt: Required[Callable[[int, int], int]]
    # the cell_slots chunk count (default one past the largest chunk id the map or the table holds)
    stampCell: Callable
    active: object
    chunkCount: Callable[[], int]
    # (entries, k): edits the slots before their art is listed
    prune: Callable[[list, int], None]
    # (record) -> the act's intro twins as name -> twin name or None, or None for none
    intro: Callable[[Callable[[str], dict]], Callable[[str], str | None] | None]
    # chunk -> every chunk a placed chunk can draw as (default just it)
    drawn: Callable[[int], list[int]]
    # (chunk row, chunk column) -> the extra chunks play can write at that map cell (default none), each through drawn
    drawnAt: Callable[[int, int], list[int]]
    # the extra planes the act's passes draw from its cell art (default none)
    planes: list['TerrainPlane']
    # the map cells the runs span (default the map's width)
    columns: Callable[[], int]
    locals: Required[list[str]]
    row: Callable[..., list]
    cell: Callable[..., list]
    clock: object
    bands: list[TerrainBand]
    camera: tuple[object, object]
    key: list
    # animation bank name -> its own clock reporter, in both helpers
    clocks: dict[str, object]


class TerrainPlane(TypedDict, total=False):
    """A plane of its own layout an act's two pass sprites also draw, from the act's cell tables (opt-in).

    It reads the act's tables under the act's id & keeps its runs, locals & stamp cache under its own id, as one more
    script per pass. Its use & its interface: engine/NOTES.md#TerrainPlane.
    """

    # its ids' prefix (its pass ids are id+'_terrain_'+pass), apart from every act's
    id: Required[str]
    # the zone's list of its chunk ids, width a row, row-major, which the zone declares & may rewrite in play
    layout: Required[str]
    # (chunk row, chunk column) -> the chunk layout holds at the build, which its runs read
    chunkAt: Required[Callable[[int, int], int]]
    # (chunk row, chunk column) -> the extra chunks play can write there (default none), each through the act's drawn
    drawnAt: Callable[[int, int], list[int]]
    width: Required[int]
    height: Required[int]
    # the broadcasts its low & high pass stamp on
    renders: Required[tuple[str, str] | list[str]]
    # its camera centre in its own px, y up w/ its top edge at 0 (camera_x & camera_y over the act's map)
    x: Required[object]
    y: Required[object]
    bands: list[TerrainBand]
    # zero-based live variant in the act's shared cell table
    variant: object
    # (the view's cell row) -> the plane's cell row it shows (default itself); a row past the plane draws nothing
    row: Callable[[object], object]
    # it draws only while this holds (default whenever its act is live)
    active: object
    # every other value its row map or layout reads that can change in play, which its stamp cache keys on
    key: list


def _none_at(_row, _column):
    return []


# the chunks a hook names at each cell of a height x width chunk map must be ids the act's cell table numbers
def _check_extra(where, extra, height, width, count):
    if any(not 0 <= chunk < count for r in range(height) for c in range(width) for chunk in extra(r, c)):
        raise ValueError(f"{where} can draw a chunk past its cell table's ids")


# (chunk row, column) -> the chunks that can draw at a map cell: the placed one & each extra, all through drawn
# * extra is asked only inside the height x width map, as an act's columns() may run its runs past the right edge
def _can_draw(chunk_of, extra, height, width, drawn):
    def at(r, c):
        more = extra(r, c) if r < height and c < width else []
        return [d for chunk in [chunk_of(r, c), *more] for d in drawn(chunk)]

    return at


# an act's planes, each w/ an id apart from the act's & every other plane's (they share its pass sprites) & two renders
def _checked_planes(where, act_id, planes):
    ids = [plane['id'] for plane in planes]
    if len({*ids, act_id}) != len(ids) + 1 or any(len(plane['renders']) != 2 for plane in planes):
        raise ValueError(f"{where} planes need ids apart from the act's and each other's and two renders each")
    return planes


# a plane's chunks at each of its cells (can_draw over its own chunkAt & drawnAt), its ids checked like the act's
def _plane_chunks(plane, where, count, can_draw):
    where = f'{where} plane {plane["id"]}'
    height, width = plane['height'], plane['width']
    _check_extra(where, lambda r, c: [plane['chunkAt'](r, c)], height, width, count)
    return can_draw(where, plane['chunkAt'], plane.get('drawnAt') or _none_at, height, width)


# a plane's own terrain_passes params: its ids, rows, row map, renders, camera & key over the act's tables (table_id);
# its row & cell read its layout list at its mapped row, a water act's dry variant
def _plane_params(plane, table_id, k, variants):
    width, layout = plane['width'], plane['layout']
    key = list(plane.get('key') or [])
    if 'variant' in plane and (key or not (plane.get('drawnAt') or plane.get('row'))):
        key.append(plane['variant'])

    def row(get, put, _priority=None):
        return [put('row_base', floor(get('map_row') / k) * width + 1)]

    def cell(get, put, _priority=None):
        chunk = L[layout][get('row_base') + floor(get('column') / k)]
        slot = chunk * variants + 1 if variants > 1 else chunk + 1
        return [put('lookup', slot + plane['variant'] if 'variant' in plane else slot)]

    return {
        'id_prefix': plane['id'], 'table_prefix': table_id, 'rows': plane['height'] * k, 'locals_': ['row_base'],
        'columns': width * k, 'bands': plane.get('bands'),
        'mutable': bool(plane.get('drawnAt') or plane.get('row')),
        'row': row, 'cell': cell, 'key': key, 'map_row': plane.get('row') or (lambda r: r),
        'renders': plane['renders'], 'camera': (plane['x'], plane['y']), 'active': plane.get('active'),
    }


# each map's cells use its internal suffix, even when it shares the previous map's displayed act
# finish(art) gives each pass's tables, runs & terrain_passes scripts (the act's, then each plane's); a wrapping act
# (the manifest act's wrap) wraps its rows. what it returns: engine/NOTES.md#_act_cells
def _act_cells(act, *, manifest, section, view, acts, hooks: ActCellHooks):
    chunk_at, chunk_count = hooks['chunkAt'], hooks.get('chunkCount')
    prune = hooks.get('prune') or (lambda *_: None)
    intro_of = hooks.get('intro')
    drawn = hooks.get('drawn') or (lambda chunk: [chunk])
    columns, clocks = hooks.get('columns'), hooks.get('clocks')
    bank_names = [name for name, _ in js_entries(clocks)] if clocks is not None else None
    bank_clocks = [own for _, own in js_entries(clocks)] if clocks is not None else []
    act_size = keyed(manifest['acts'], act)
    width_chunks, height_chunks, wrap = act_size['widthChunks'], act_size['heightChunks'], act_size.get('wrap')
    id = manifest['prefix'] + act_names(act)['suffix']
    records = {e['name']: e for e in section['terrain']}

    def record(name):
        if name not in records:
            raise ValueError(f'{manifest["label"]} act {act} terrain has no record {js_string(name)}')
        return records[name]

    # * cell_slots checks the cells tile a chunk before anything reads k, so the division is exact (terrain_passes keeps
    # js's float quotient, since its k only reaches the blocks)
    table = section['cellTable']
    k = 128 // table['cellSize']
    rows = height_chunks * k
    placed = [chunk_at(i // width_chunks, i % width_chunks) for i in range(height_chunks * width_chunks)]
    table_ids = [int(chunk_id) for chunk_id, _ in js_entries(table['chunks'])]
    count = chunk_count() if chunk_count else max(placed + table_ids) + 1
    if min(placed) < 0 or max(placed) >= count:
        raise ValueError(f"{manifest['label']} act {act} places a chunk past its cell table's ids")
    entries = cell_slots(table, count)
    prune(entries, k)
    # the intro palette swaps a static cell for its intro twin, one costume on the cell's box
    intro = intro_of(record) if intro_of else None
    if intro is not None:
        named = ordered_unique(e for slots in entries for e in slots if isinstance(e, str) and js_truthy(intro(e)))
        for name in named:
            e, twin = record(name), record(intro(name))
            if (twin['width'], twin['height'], twin['pivot']['x'], twin['pivot']['y']) != (
                    e['width'], e['height'], e['pivot']['x'], e['pivot']['y']):
                raise ValueError(f"Intro twin {twin['name']} does not share its cell's box")
    # a pass's runs over the map's cells: a cell is occupied when any chunk that can draw there has art there in any
    # variant
    # ! a slot past the pass reads as occupied, as js's undefined !== null
    variants = len(table['variants'])

    # the act's or a plane's _can_draw, its extra chunks (drawnAt: any play writes there) checked first
    def can_draw(where, chunk_of, extra, height, width):
        _check_extra(where, extra, height, width, count)
        return _can_draw(chunk_of, extra, height, width, drawn)

    def occupied(slots, chunks):
        def at(r, c):
            def has_art(chunk, w):
                index = (chunk * variants + w) * k * k + r % k * k + c % k
                return index >= len(slots) or slots[index] is not None

            return any(has_art(chunk, w) for chunk in chunks(r // k, c // k) for w in range(variants))

        return at

    act_chunks = can_draw(f"{manifest['label']} act {act}", chunk_at, hooks.get('drawnAt') or _none_at,
                          height_chunks, width_chunks)
    planes = [(plane, _plane_chunks(plane, f"{manifest['label']} act {act}", count, can_draw))
              for plane in _checked_planes(f"{manifest['label']} act {act}", id, hooks.get('planes') or [])]

    def finish(art):
        declarations = []
        width = columns() if columns else width_chunks * k
        for p, pass_ in enumerate(PASSES):
            prefix = id + '_terrain_' + pass_
            declarations += cell_tables(entries[p], table['cellsPerChunk'], prefix, art[p], intro, bank_names)
            declarations += cell_runs(occupied(entries[p], act_chunks), rows, width, prefix)
        for plane, chunks in planes:
            for p, pass_ in enumerate(PASSES):
                declarations += cell_runs(occupied(entries[p], chunks), plane['height'] * k, plane['width'] * k,
                                          plane['id'] + '_terrain_' + pass_)
        shared = TerrainParams(
            act=act, blanks=[len(a['entries']) for a in art], view=view, acts=acts, cell_size=table['cellSize'],
            intro=intro is not None, clock=hooks.get('clock'), clocks=bank_clocks,
            patched=[any(is_patched(e) for e in slots) for slots in entries],
        )
        passes = terrain_passes(TerrainParams(
            **shared, id_prefix=id, rows=rows, locals_=hooks['locals'], row=hooks.get('row'), cell=hooks.get('cell'),
            bands=hooks.get('bands'), key=hooks.get('key'), wrap_rows=js_truthy(wrap), stampCell=hooks.get('stampCell'),
            active=hooks.get('active'), camera=hooks.get('camera'), columns=width,
            mutable=bool(hooks.get('drawnAt') or hooks.get('drawn')),
        ))
        plane_passes = [terrain_passes(TerrainParams(**shared, **_plane_params(plane, id, k, variants)))
                        for plane, _ in planes]
        return declarations, [[part, *(each[p] for each in plane_passes)] for p, part in enumerate(passes)]

    return {'records': [[record(name) for name in cell_names(slots, intro)] for slots in entries], 'finish': finish,
            'prefixes': [id, *(plane['id'] for plane, _ in planes)]}


# a boss arena may reuse the preceding map's named tiles. only identical images on the same box can share a name.
def _terrain_art(cells, priority, blank):
    records = {}
    for cell in cells:
        for record in cell['records'][priority]:
            earlier = records.setdefault(record['name'], record)
            if earlier is not record and any(earlier.get(key) != record.get(key)
                                             for key in ('rgbaSha256', 'width', 'height', 'pivot')):
                raise ValueError(f'Conflicting terrain art for {record["name"]}')
    return art_list(records.values(), blank)


# the terrain of the acts a build holds, held listing each one's (act, catalog section, hooks) (_act_cells names the
# hooks): every act's cell tables & runs, act by act, and one hidden stamper per pass, low then high, w/ every held
# act's scripts for that pass, its planes' after its own (only the live act's stamp); the zone puts the three arrays
# ahead of its backgrounds
# * a pass sprite is id prefix+'_terrain_'+pass & name label+' Terrain '+pass whichever acts the build holds, so every
# archive of a zone names its stampers alike
# * its art is every held act's records for the pass in act order, merged by image (art_list), so a cell image both
# acts draw ships once; the first held act's costume numbers are its own art's & the blank stays last
# * the passes draw at 200%, since their art ships at bitmap resolution 2 (tools/build/build.mjs checks the pair)
def terrain_acts(held, *, manifest, view, acts, blank):
    if not js_truthy(manifest.get('prefix')) or not js_truthy(manifest.get('label')):
        raise ValueError(f'Zone manifest {_text(manifest.get("id"))} needs a prefix and a label')
    held = sorted(held, key=lambda one: one[0])
    if [act for act, _, _ in held] != sorted(set(acts)):
        raise ValueError(f'{manifest["label"]} terrain must cover each requested map exactly once')
    cells = [_act_cells(act, manifest=manifest, section=section, view=view, acts=acts, hooks=hooks)
             for act, section, hooks in held]
    prefixes = [prefix for c in cells for prefix in c['prefixes']]
    if len(set(prefixes)) != len(prefixes):
        raise ValueError(f'{manifest["label"]} maps and planes must have distinct terrain prefixes')
    art = [_terrain_art(cells, p, blank) for p in range(len(PASSES))]
    declarations, scripts = [], [[] for _ in PASSES]
    for c in cells:
        tables, passes = c['finish'](art)
        declarations += tables
        for p, parts in enumerate(passes):
            scripts[p] += parts
    # a build w/o any of the zone's acts has no terrain
    names = [manifest['label'] + ' Terrain ' + pass_ for pass_ in PASSES] if cells else []

    def scripts_for(p, pass_):
        resets = [block for part in scripts[p] for block in part['invalidate']]
        draws = [part['script'] for part in scripts[p]]
        if resets:
            draws.append(receive(manifest['prefix'] + '_terrain_' + pass_ + '_reset', 'stage_load', resets))
        return draws

    return {
        'declarations': declarations,
        'targets': [sprite(manifest['prefix'] + '_terrain_' + pass_, name,
                           [d for part in scripts[p] for d in part['declarations']],
                           scripts_for(p, pass_), [], {'size': 200})
                    for p, (pass_, name) in enumerate(zip(PASSES, names))],
        'media': [{'targetName': name, 'entries': art[p]['entries'], 'bitmapResolution': 2}
                  for p, name in enumerate(names)],
    }
