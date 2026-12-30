# engine/objects/draw.py
# resolve every costume a drawn object row can show into one build-time draw table

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from itertools import product
from typing import TypedDict

from engine.core.acts import act_names
from engine.objects.animals import ANIMAL_KIND, ANIMAL_STATE
from engine.core.js_compat import js_string, js_truthy, node_resolve

# a frame's slots in the draw table: dry & wet for each effect (none, palette phases 1-3, boss flash); a flashing sheet
# never cycles, so its phase 1 slots hold the boss's post-hit costumes
SLOTS_PER_FRAME = 10


class DrawPolicy(TypedDict, total=False):
    """A zone's object draw policy (the object descriptor's draw); every field is optional.

    object_draw_tables reads the sheet fields, engine/objects/runtime.py the art, flash-row, turn & wet-cut ones.
    """

    # row kind -> the kind whose art it draws
    drawAlias: dict[str, str]
    # row kind -> its sheet variant
    rowVariant: dict[str, str]
    # raw pool row kind -> internal maps that use it (shared unless listed)
    poolMaps: dict[str, list[int]]
    # (state, kind) -> a projectile state's sheet variant, or None
    stateVariant: Callable[[int, str], str | None]
    # costume frame suffixes in the order the debris sheet stores them
    pieceFrames: list[str]
    # (has, acts) -> the projectile states' kinds, by state
    stateKinds: Callable[..., dict[int | str, str]]
    # the kind a projectile state this build cannot reach draws as (default explosion)
    defaultShot: str
    # internal maps that use states falling back to defaultShot (shared unless listed)
    defaultShotMaps: list[int]
    # the boss flash rename: flashName(name, kind=, frame=, flash=, flash_of=, has=) -> name
    flashName: Callable[..., str]
    # the palette set labels, in selector order (default ['intro'])
    paletteSets: list[str]
    # a check over the built rows, which raises on a bad one
    checkRows: Callable[[list[dict]], None]
    # (c) -> flashing drawn kind -> the row whose hit cooldown drives its flash
    flashRows: Callable[[dict], dict[str, object]]
    # kinds a build w/o act 1 still carries the art of
    effectArt: list[str]
    # act 2 art kinds an act 1 build draws (act 1's end sign)
    crossActArt: list[str]
    # turned(c=, ids_of=, sheet_is=, row=) -> extra turn conditions for the costume table's row
    turned: Callable[..., list]
    # the drawn kinds whose straddling rows split at the water line (wet_cuts)
    splitWet: list[str]
    # the non-wrapping acts that can split rows, when a build also has a dry wrapping act
    splitWetActs: list[int]


# a costume name, then the same w/o its flash, then w/o its flash & wet: the order a missing costume falls back in
def _variants_of(name):
    unflashed = name.removesuffix('-flash')
    return [name, unflashed, unflashed.removesuffix('-wet')]


# a state-keyed map w/ its keys as ints (3 and '3' are one key in js), or {} for none
def _by_state(mapping):
    return {} if mapping is None else {int(state): kind for state, kind in mapping.items()}


# the row kinds that draw another kind's art: spilled rings draw the ring, the zone adds its own
def draw_alias_of(policy: DrawPolicy):
    return {'scattered-ring': 'ring', **(policy.get('drawAlias') or {})}


# a frame collection's first frame ([...frames][0], undefined (None) when empty); frame collections keep their
# insertion order
def _first(frames):
    return next(iter(frames), None)


# a frame in a costume name as a js template writes it: an undefined frame (None) reads 'undefined'
def _frame_text(frame):
    return 'undefined' if frame is None else js_string(frame)


@dataclass
class _Sheet:
    """One drawn kind's frame range in the draw table, with what the draw reads off its id.

    The key, kind, act, variant and palette set identify the sheet; the twins, frame bounds, effects and table base are
    filled in once every sheet exists.
    """

    id: int
    key: str
    kind: str
    act: int
    variant: str
    set: int
    drawn: str
    twins: list | None = None
    first: int = 0
    max: int = -1
    cycle: bool = False
    flash: int = 0
    hit: bool = False
    base: int = 0


@dataclass(frozen=True)
class _Effects:
    """The effect state the name chain renames a costume by, past its art, frame and wet side."""

    # floor(stage_ticks/8) mod 4, both the ring frame & the palette phase
    clock: int
    # drawn kind -> whether its boss flashes, in flash_rows order
    flash: dict
    # whether the boss has been hit (its post-hit costume)
    hit: bool
    # 0, or a palette set's 1-based place in the list
    palette_set: int


# a record that is neither a palette phase nor a variant of another
def _is_base(record):
    return not js_truthy(record.get('paletteCyclePhase')) and not js_truthy(record.get('paletteVariant'))


# each base record's costume under a catalog label (a palette set, or the boss's post-hit pose)
def _labelled(records, label):
    return {record['name']: record['paletteVariants'][label] for record in records
            if _is_base(record) and isinstance((record.get('paletteVariants') or {}).get(label), str)}


@dataclass(kw_only=True)
class _ObjectDrawBuilder:
    """Build state for object_draw_tables: its inputs, the name chain's lookups and the sheets made so far.

    Sheets are made on first use, so their ids follow the order build asks for them: row sheets, projectile state
    sheets, then palette set twins.
    """

    rows: list
    row_ranges: dict
    acts: list
    entries: list
    number: Callable
    drawn: list
    act2_frames: dict
    frame_set: dict
    policy: DrawPolicy | None = None
    flash_rows: dict | None = None
    animal_kinds: dict | None = None
    # internal map -> art bank for the web loader, including private maps sharing a bank
    map_banks: dict[int, int] | None = None

    # the name chain's lookups, from the catalog records & the zone's policy
    def __post_init__(self):
        self.policy = {} if self.policy is None else self.policy
        self.flash_rows = {} if self.flash_rows is None else self.flash_rows
        self.costume_index = {entry['name']: self.number(entry['name']) for entry in self.entries}
        if len(self.costume_index) != len(self.entries):
            raise ValueError('Object costume names must be unique')
        self.flash_of = {record['name'].removesuffix('-flash'): record['name'] for record in self.drawn
                         if record.get('paletteVariant') == 'boss-flash'}
        # a boss pose the flash routine's restore row recolours, drawn once the boss has been hit
        self.hit_of = _labelled(self.entries, 'boss-hit')
        self.cycle_of = {record['name']: record['paletteCycle']['frames'] for record in self.drawn
                         if _is_base(record) and (record.get('paletteCycle') or {}).get('frames')}
        self.palette_sets = ['intro'] if self.policy.get('paletteSets') is None else self.policy['paletteSets']
        self.set_of = [_labelled(self.drawn, label) for label in self.palette_sets]
        # the flash runs first, so a flipped mine needs the same palette switch on its lit frame
        for names in self.set_of:
            names.update({self.flash_of[base]: self.flash_of[twin] for base, twin in names.items()
                          if base in self.flash_of and twin in self.flash_of})
        self.draw_alias = draw_alias_of(self.policy)
        # a projectile slot's drawn kind follows its state; the engine's effect states are the ring sparkle & the two
        # explosions, and a state this build cannot reach draws as the zone's default shot; an animal row's states
        # follow the twelve projectile states
        # * js keys every object by string, so a state map keyed 3 or '3' names the same state; both read as ints here
        own_state_kinds = _by_state(self.policy['stateKinds'](self.has, self.acts) if self.policy.get('stateKinds')
                                    else None)
        # * a zone state the animals' states would hide draws as an animal; a zone state past them extends the list
        if self.animal_kinds is not None and set(own_state_kinds) & set(_by_state(self.animal_kinds)):
            raise ValueError('Object projectile states ' + str(sorted(own_state_kinds)) + " take an animal's state")
        shared = {3: 'ring', 4: 'explosion', 5: 'boss-explosion', **_by_state(self.animal_kinds)}
        self.zone_states = own_state_kinds.keys() - shared.keys()
        self.state_kinds = {**own_state_kinds, **shared}
        self.default_shot = 'explosion' if self.policy.get('defaultShot') is None else self.policy['defaultShot']
        # each flashing kind's flag, in flash_rows order
        self.flash_keys = list(self.flash_rows)
        self.sheets, self.sheet_by_key = [], {}

    def has(self, act):
        return act in self.acts

    def exists(self, name):
        return name in self.costume_index

    def state_drawn(self, kind):
        return kind == 'projectile' or (self.animal_kinds is not None and kind == ANIMAL_KIND)

    def kind_of(self, row_kind, state=None):
        if row_kind == 'projectile':
            kind = self.state_kinds.get(state)
            return self.default_shot if kind is None else kind
        alias = self.draw_alias.get(row_kind)
        return row_kind if alias is None else alias

    def flash_all(self, on):
        return {key: on for key in self.flash_keys}

    # the replaced chain from the drawn kind on: act 2's h2- art & its frame clamp, the catalog frame clamp, then the
    # -wet, -flash, post-hit, palette phase & palette set renames
    def name_of(self, kind, frame, *, act, wet, effects: _Effects):
        if act == 2 and kind in self.act2_frames:
            frames = self.act2_frames[kind]
            if frame not in frames:
                frame = _first(frames)
            kind = act_names(2)['art'] + kind
        frames = self.frame_set.get(kind)
        if frames is not None and frame not in frames:
            frame = _first(frames)
        name = f'{kind}-{_frame_text(frame)}' + ('-wet' if wet else '')
        if self.policy.get('flashName'):
            name = self.policy['flashName'](name, kind=kind, frame=frame, flash=effects.flash, flash_of=self.flash_of,
                                            has=self.has)
        if effects.hit:
            name = self.hit_of.get(name, name)
        cycle = self.cycle_of.get(name)
        if cycle is not None and effects.clock < len(cycle) and cycle[effects.clock] is not None:
            name = cycle[effects.clock]
        return self.set_of[effects.palette_set - 1].get(name, name) if effects.palette_set else name

    # a sheet is a drawn kind, whether act 2's h2- remap applies to it, and a distinction the draw reads off the sheet
    # id: ring rows run the ring clock, a zone's row variant may draw in its own pass and wall pieces encode piece K as
    # frame K
    def sheet_for(self, kind, act, variant='', palette_set=0):
        remap = act == 2 and kind in self.act2_frames
        set_label = self.palette_sets[palette_set - 1] if palette_set else ''
        key = '|'.join([kind, '2' if remap else '1', variant, set_label])
        if key not in self.sheet_by_key:
            self.sheet_by_key[key] = _Sheet(id=len(self.sheets) + 1, key=key, kind=kind, act=2 if remap else 1,
                                            variant=variant, set=palette_set,
                                            drawn=act_names(2)['art'] + kind if remap else kind)
            self.sheets.append(self.sheet_by_key[key])
        return self.sheet_by_key[key]

    def by_id(self, id):
        return self.sheets[id - 1]

    def ids_of(self, test):
        return [sheet.id for sheet in self.sheets if test(sheet)]

    def acts_of_row(self, n):
        return [1 if name == 'act1' else 2 for name, span in self.row_ranges.items()
                if span['start'] <= n < span['start'] + span['count']]

    def row_variant(self, kind):
        if kind == 'ring':
            return 'clock'
        variant = (self.policy.get('rowVariant') or {}).get(kind)
        return '' if variant is None else variant

    # a drawn row's sheet id, or 0 for a row that draws by state
    def row_sheet(self, i, row):
        if self.state_drawn(row['kind']):
            return 0
        # * a pool row ticks in both acts of a combined build, so its sheet must not depend on the act
        ids = list(dict.fromkeys(self.sheet_for(self.kind_of(row['kind']), act, self.row_variant(row['kind'])).id
                                 for act in self.acts_of_row(i + 1)))
        if len(ids) != 1:
            raise ValueError(f"Object row {i + 1} ({row['kind']}) draws from a different sheet in each act")
        return ids[0]

    def state_sheet(self, state):
        kind = self.kind_of('projectile', state)
        variant = self.policy['stateVariant'](state, kind) if self.policy.get('stateVariant') else None
        ids = list(dict.fromkeys(self.sheet_for(kind, act, '' if variant is None else variant).id for act in self.acts))
        if len(ids) != 1:
            raise ValueError(f'Object projectile state {state} draws from a different sheet in each act')
        return ids[0]

    def name_at(self, sheet, frame, wet, *, clock=0, flash=False, hit=False):
        name = self.policy['pieceFrames'][frame] if sheet.variant == 'piece' else frame
        return self.name_of(sheet.kind, name, act=sheet.act, wet=wet,
                            effects=_Effects(clock=clock, flash=self.flash_all(flash), hit=hit,
                                             palette_set=sheet.set))

    # a sheet's frames: its catalog clamp's (first is the clamp target), else every frame its art has
    def frames_of(self, sheet):
        if sheet.variant == 'piece':
            return [k for k, name in enumerate(self.policy['pieceFrames']) if self.exists(f'{sheet.drawn}-{name}')]
        frames = self.act2_frames.get(sheet.kind) if sheet.act == 2 else self.frame_set.get(sheet.drawn)
        if frames is None:
            return [entry.get('frame') for entry in self.entries
                    if entry['name'] == f"{sheet.drawn}-{_frame_text(entry.get('frame'))}"]
        return list(frames)

    # a row sheet's twin under each palette set (0 where the set renames none of its frames), in set order per sheet
    def twin_of(self, sheet, k):
        twin = replace(sheet, set=k + 1)
        renames = self.set_of[k] and any(self.name_at(sheet, f, wet) != self.name_at(twin, f, wet)
                                         for f in self.frames_of(sheet) for wet in [0, 1])
        return self.sheet_for(sheet.kind, sheet.act, sheet.variant, k + 1).id if renames else 0

    # whether an effect renames any of the sheet's slots
    def changes(self, sheet, frame_range, **options):
        return any(self.name_at(sheet, f, wet, **options) != self.name_at(sheet, f, wet)
                   for f in frame_range for wet in [0, 1])

    # the sheet's effects: palette cycle, boss flash (its hit cooldown's row) & post-hit pose
    def set_effects(self, sheet, frame_range):
        sheet.cycle = any(self.changes(sheet, frame_range, clock=clock) for clock in [1, 2, 3])
        if self.changes(sheet, frame_range, flash=True):
            row = self.flash_rows.get(sheet.drawn)
            sheet.flash = -1 if row is None else row
        else:
            sheet.flash = 0
        sheet.hit = self.changes(sheet, frame_range, hit=True)
        if sheet.flash < 0 or (sheet.cycle and sheet.flash) or (sheet.hit and not sheet.flash):
            raise ValueError(f'Object sheet {sheet.drawn} has an effect the draw cannot select')

    # a slot's costume is its name, or w/o art the unflashed then the dry costume, then the same at the first frame
    def slot(self, sheet, f, wet, effect):
        options = {'clock': effect if sheet.cycle and effect < 4 else 0, 'flash': effect == 4,
                   'hit': sheet.hit and effect == 1}
        candidates = [*_variants_of(self.name_at(sheet, f, wet, **options)),
                      *_variants_of(self.name_at(sheet, sheet.first, wet, **options))]
        name = next((name for name in candidates if self.exists(name)), None)
        if name is None:
            raise ValueError(f'Object sheet {sheet.drawn} has no costume for frame {f}')
        return name

    # every sheet's frame bounds, effects & table run
    # * a sheet w/o art (paths, hurt blocks & the like) holds rows that never draw, so its empty range takes no run of
    # the table; check_hidden holds those rows to visible 0
    def fill_table(self):
        self.table, self.table_names, bases = [], [], {}
        for sheet in self.sheets:
            frames = self.frames_of(sheet)
            sheet.first = frames[0] if frames else 0
            sheet.max = max(frames) if frames else -1
            frame_range = range(sheet.max + 1)
            self.set_effects(sheet, frame_range)
            slots = [self.slot(sheet, f, i % 2, i >> 1) for f in frame_range for i in range(SLOTS_PER_FRAME)]
            # sheets that draw the same costume names share one run of the table, which holds their numbers
            key = tuple(slots)
            if key not in bases:
                bases[key] = len(self.table) + 1
                self.table_names.extend(slots)
                self.table.extend(self.costume_index[name] for name in slots)
            sheet.base = bases[key]

    # the draw's palette swap: none w/o twins, one sheet test for a single set twinning one sheet (hcz1's bridge), else
    # obj_sheet_twin, set k's twin of sheet s at (k - 1) * sheets + s (the sheet itself where the set has none)
    def palette(self):
        twinned = [sheet for sheet in self.sheets if sheet.twins is not None and any(sheet.twins)]
        selector = 'obj_palette_set' if js_truthy(self.policy.get('paletteSets')) else 's3k_intro_palette'
        if not twinned:
            return None
        if len(self.palette_sets) == 1 and len(twinned) == 1:
            return {'selector': selector, 'pair': [twinned[0].id, twinned[0].twins[0]]}
        return {'selector': selector, 'sheets': len(self.sheets)}

    # the sheet ids the draw tests by name; the spike & spring sheets may be absent, and the draw then leaves out their
    # rotation test, & w/o a checkpoint sheet the starpost ball's stamp
    def named_ids(self):
        ids = {
            'clock': self.ids_of(lambda sheet: sheet.variant == 'clock' and not sheet.set),
            'spikes': self.ids_of(lambda sheet: sheet.drawn == 'spikes'),
            'spring': self.ids_of(lambda sheet: sheet.drawn == 'spring'),
            'checkpoint': self.ids_of(lambda sheet: sheet.drawn == 'checkpoint'),
        }
        if len(ids['clock']) != 1:
            raise ValueError('Objects expect one ring clock sheet')
        # the ball is the post's own frame 2 (Map_StarPost), which a frame-clamped slot would draw as the whole post
        for id in ids['checkpoint']:
            if 2 not in self.frames_of(self.by_id(id)):
                raise ValueError('Object sheet ' + self.by_id(id).drawn + ' has no starpost ball frame 2')
        return ids

    # every combination of the flashing kinds' flags
    # * each flag varies in flash_rows order inside the clock, so the fallbacks keep their first-seen order
    def flash_cases(self):
        cases = [{}]
        for key in self.flash_keys:
            cases = [{**flash, key: on} for flash in cases for on in [False, True]]
        return cases

    # each row kind's sheet per act, then each projectile state's, deduped by the first seen
    def draw_cases(self, row_sheets, state_sheets):
        cases = {}
        for i, row in enumerate(self.rows):
            if not self.state_drawn(row['kind']):
                for act in self.acts_of_row(i + 1):
                    cases[f"{row['kind']}|{act}"] = {'row_kind': row['kind'], 'state': None, 'act': act,
                                                     'sheet': row_sheets[i]}
        for act in self.acts:
            for state, sheet in enumerate(state_sheets):
                cases[f'projectile:{state}|{act}'] = {'row_kind': 'projectile', 'state': state, 'act': act,
                                                      'sheet': sheet}
        return cases

    # the runtime's lookup: sheet, ring clock, palette set twin, range clamp, then effect -> (sheet, frame, effect)
    def runtime_slot(self, id, frame, clock, flash, hit, palette_set):
        sheet = self.by_id(id)
        f = clock if sheet.variant == 'clock' else frame
        if palette_set and sheet.twins[palette_set - 1]:
            sheet = self.by_id(sheet.twins[palette_set - 1])
        if f < 0 or f > sheet.max:
            f = sheet.first
        if sheet.flash and flash.get(sheet.drawn):
            effect = 4
        elif sheet.flash and hit:
            effect = 1
        else:
            effect = clock if sheet.cycle else 0
        return sheet, f, effect

    # the costume the table must show for a chain name: the name itself, or where it has no costume the first
    # existing variant of it, then of the sheet's first frame
    def expected(self, old, sheet, wet, clock, effect):
        if self.exists(old):
            return old
        first = self.name_at(sheet, sheet.first, wet, clock=clock if sheet.cycle else 0, flash=effect == 4,
                             hit=sheet.hit and effect == 1)
        return next((name for name in [*_variants_of(old), *_variants_of(first)] if self.exists(name)), None)

    # replay one case's draw over every frame & effect against the replaced chain, recording each fallback the table
    # took where the chain named no costume (the previous one stayed)
    def replay(self, case, flash_cases, fallbacks):
        row_kind, state, act, id = case['row_kind'], case['state'], case['act'], case['sheet']
        kind, piece = self.kind_of(row_kind, state), self.by_id(id).variant == 'piece'
        frames = range(len(self.policy['pieceFrames'])) if piece else list(range(-2, max(self.by_id(id).max, 0) + 3))
        for frame, wet, clock, flash, hit, palette_set in product(frames, [0, 1], [0, 1, 2, 3], flash_cases,
                                                                  [False, True], range(len(self.palette_sets) + 1)):
            chain_frame = clock if row_kind == 'ring' else self.policy['pieceFrames'][frame] if piece else frame
            old = self.name_of(kind, chain_frame, act=act, wet=wet,
                               effects=_Effects(clock=clock, flash=flash, hit=hit and self.by_id(id).flash > 0,
                                                palette_set=palette_set))
            sheet, f, effect = self.runtime_slot(id, frame, clock, flash, hit, palette_set)
            if sheet.max < 0:
                continue
            shown = self.table_names[sheet.base - 1 + f * SLOTS_PER_FRAME + wet + 2 * effect]
            if shown != self.expected(old, sheet, wet, clock, effect):
                raise ValueError(
                    f'Object draw table names {shown} where the name chain drew {old} ({row_kind} '
                    f"state {'-' if state is None else state} act {act} frame {frame} wet {wet} clock {clock})")
            if not self.exists(old):
                fallbacks[old] = shown

    # rows on a sheet w/o art must start hidden; nothing that shows a row later (bosses, fans, hands) has such a sheet
    def check_hidden(self, row_sheets):
        for i, id in enumerate(row_sheets):
            if id and self.by_id(id).max < 0 and js_truthy(self.rows[i].get('visible')):
                raise ValueError(f"Object row {i + 1} ({self.rows[i]['kind']}) is visible but has no art")

    def map_mask(self, maps=None):
        return sum(1 << (act - 1) for act in self.map_banks if maps is None or act in maps)

    # the pool overlaps the first two ranges. when a build starts at act 2, it's still
    # the run before that map's first placement, also walked by the private arena
    def row_mask(self, n):
        mask = 0
        for act in self.map_banks:
            span = self.row_ranges[f'act{act}']
            if span['start'] <= n < span['start'] + span['count']:
                if mask or ('objects' in span and n < span['objects'][0]):
                    return self.map_mask(self.policy.get('poolMaps', {}).get(self.rows[n - 1]['kind']))
                mask = 1 << (act - 1)
        return mask

    # ask the same zone policy which states each bank needs on its own. engine effects, animals &
    # states only the combined build declares remain shared
    def state_maps(self, count):
        all_maps = self.map_mask()
        default_mask = self.map_mask(self.policy.get('defaultShotMaps'))
        masks = [all_maps if state in self.state_kinds else default_mask for state in range(count)]
        kinds = self.policy.get('stateKinds')
        if not kinds:
            return masks
        by_bank = {}
        for bank in self.acts:
            held = [bank]
            by_bank[bank] = _by_state(kinds(held.__contains__, held))
        for state in self.zone_states:
            mask = sum(1 << (act - 1) for act, bank in self.map_banks.items() if state in by_bank[bank])
            masks[state] = mask or all_maps
        return masks

    # a placement can share a pool's kind, and several kinds or states can draw the same
    # sheet. palette twins inherit every use of the base
    def sheet_maps(self, row_sheets, state_sheets):
        masks = [0] * len(self.sheets)
        for n, sheet in enumerate(row_sheets, 1):
            if sheet:
                masks[sheet - 1] |= self.row_mask(n)
        for sheet, mask in zip(state_sheets, self.state_maps(len(state_sheets)), strict=True):
            masks[sheet - 1] |= mask
        for sheet in self.sheets:
            for twin in sheet.twins or []:
                if twin:
                    masks[twin - 1] |= masks[sheet.id - 1]
        return masks

    # the draw's sheet & table lists, plus the twin list when the swap indexes it
    def lists(self, row_sheets, state_sheets, palette):
        sheets = self.sheets
        lists = {
            'sheet_base': [sheet.base for sheet in sheets],
            'sheet_first': [sheet.first for sheet in sheets],
            'sheet_max': [sheet.max for sheet in sheets],
            'sheet_cycle': [1 if sheet.cycle else 0 for sheet in sheets],
            'sheet_flash': [sheet.flash for sheet in sheets],
            'sheet_by_state': state_sheets,
            'draw_table': self.table,
        }
        if self.map_banks and len(self.map_banks) > 1:
            lists['sheet_maps'] = self.sheet_maps(row_sheets, state_sheets)
        if palette is not None and palette.get('sheets'):
            lists['sheet_twin'] = [(sheet.twins[k] if sheet.twins else 0) or sheet.id
                                   for k in range(len(self.palette_sets)) for sheet in sheets]
        return lists

    # the steps in the order their sheets & checks depend on: row & state sheets, twins, the table, then the replay
    def build(self):
        row_sheets = [self.row_sheet(i, row) for i, row in enumerate(self.rows)]
        if self.policy.get('checkRows'):
            self.policy['checkRows'](self.rows)
        state_count = max(ANIMAL_STATE['score'] + 1 if self.animal_kinds is not None else 12,
                          *(state + 1 for state in self.state_kinds))
        state_sheets = [self.state_sheet(state) for state in range(state_count)]
        for sheet in list(self.sheets):
            sheet.twins = [self.twin_of(sheet, k) for k in range(len(self.palette_sets))]
        self.fill_table()
        palette = self.palette()
        ids = self.named_ids()
        flash_cases, fallbacks = self.flash_cases(), {}
        for case in self.draw_cases(row_sheets, state_sheets).values():
            self.replay(case, flash_cases, fallbacks)
        self.check_hidden(row_sheets)
        sheets = self.sheets
        return {
            'rowSheets': row_sheets, 'ids': ids, 'idsOf': self.ids_of,
            'lists': self.lists(row_sheets, state_sheets, palette),
            'palette': palette, 'cycle': any(sheet.cycle for sheet in sheets),
            'flash': any(sheet.flash for sheet in sheets), 'hit': any(sheet.hit for sheet in sheets),
            'sheets': sheets, 'tableNames': self.table_names,
            'metadata': {'sheets': len(sheets), 'tableEntries': len(self.table), 'fallbacks': fallbacks},
        }


# builds the object draw table: every costume a drawn row can show, as a 1-based index of the objects sprite's
# costumes, checked against the name rule for every row kind, state, act, frame & variant at build time. sheets &
# palette sets: engine/NOTES.md#object_draw_tables
# * act2_frames & frame_set map a kind to its frames in first-seen order (js's Map of Sets): a dict of lists or of
# dict keys, never a python set, whose order the frame clamp's first frame would lose; state keys are ints
# map_banks is supplied only for multi-map &k desktop builds, keeping the extra list out of stock archives
def object_draw_tables(*, rows, row_ranges, acts, entries, number, drawn, act2_frames, frame_set,  # noqa: PLR0913
                       policy: DrawPolicy | None = None, flash_rows=None, animal_kinds=None, map_banks=None):
    return _ObjectDrawBuilder(rows=rows, row_ranges=row_ranges, acts=acts, entries=entries, number=number, drawn=drawn,
                              act2_frames=act2_frames, frame_set=frame_set, policy=policy, flash_rows=flash_rows,
                              animal_kinds=animal_kinds, map_banks=map_banks).build()


@dataclass(kw_only=True)
class _WetCuts:
    """Build state for wet_cuts: the costumes it reads, the parts and cut sets made so far, and the cut slot lists.

    Parts and their names are appended in the order the cut slots first ask for them.
    """

    by_name: dict
    number: Callable
    table_names: list
    art_root: str
    read_art: Callable
    encode: Callable
    images: dict = field(init=False, default_factory=dict)
    parts: list = field(init=False, default_factory=list)
    names: list = field(init=False, default_factory=list)
    sets: dict = field(init=False, default_factory=dict)
    checked: set = field(init=False, default_factory=set)
    first: list = field(init=False, default_factory=list)
    reach: list = field(init=False, default_factory=list)

    def image(self, name):
        if name not in self.images:
            self.images[name] = self.read_art(self.by_name[name])
        return self.images[name]

    # the rows top..bottom of a costume as a part on its full canvas, the rest clear; parts whose added rows are clear
    # come out pixel-equal, & art_list keeps one costume for them
    # ! a part keeps the costume's canvas & pivot, so both stamps place the same quad: a cropped part's own quad could
    # round a row apart from the whole costume's at a fractional place or under mediump vertex precision
    def part(self, name, top, bottom, label):
        source, entry = self.image(name), self.by_name[name]
        stride = source['width'] * 4
        data = bytearray(len(source['data']))
        data[top * stride:bottom * stride] = source['data'][top * stride:bottom * stride]
        encoded = self.encode({'width': source['width'], 'height': source['height'], 'data': data})
        self.parts.append({'name': f'{name}-{label}', 'path': node_resolve(self.art_root, f'{name}-{label}.png'),
                           'bytes': encoded, 'sha256': hashlib.sha256(encoded).hexdigest(),
                           'rgbaSha256': hashlib.sha256(data).hexdigest(), 'width': source['width'],
                           'height': source['height'], 'pivot': entry['pivot']})
        return self.parts[-1]['name']

    def check_pair(self, dry, wet):
        if (dry, wet) in self.checked:
            return
        self.checked.add((dry, wet))
        a, b = self.by_name[dry], self.by_name[wet]
        if (a['width'], a['height'], a['pivot']) != (b['width'], b['height'], b['pivot']):
            raise ValueError(f'Wet cut pair {dry} and {wet} differ in size or pivot')
        alpha_a, alpha_b = self.image(dry)['data'][3::4], self.image(wet)['data'][3::4]
        if alpha_a != alpha_b or any(value not in (0, 255) for value in alpha_a):
            raise ValueError(f'Wet cut pair {dry} and {wet} differ in their 0/255 alpha mask')

    # a stamped slot's set: (first, reach), its parts appended to names once per (other costume, side)
    def cut_set(self, dry, wet, stamped_wet):
        self.check_pair(dry, wet)
        key = (dry if stamped_wet else wet, stamped_wet)
        if key not in self.sets:
            height, py = self.by_name[dry]['height'], self.by_name[dry]['pivot']['y']
            start = len(self.names) + 1
            if stamped_wet:
                # dry rows above the line: the top k rows for k = 1..py, d = k - py
                self.names.extend(self.part(dry, 0, min(k, height), f'above-{k}') for k in range(1, py + 1))
                self.sets[key] = (start + py - 1, py - 1)
            else:
                # wet rows from the line down: rows k.. for k = py..height - 1, d = k - py
                self.names.extend(self.part(wet, max(k, 0), height, f'below-{k}') for k in range(py, height))
                self.sets[key] = (start, height - 1 - py)
        return self.sets[key]

    # a sheet's run of the draw table as cut slots, each slot's set beside its other-side costume (none where the dry &
    # wet costumes are one image)
    def add_run(self, sheet):
        for offset in range((sheet.max + 1) * SLOTS_PER_FRAME):
            shown = self.table_names[sheet.base - 1 + offset]
            other = self.table_names[sheet.base - 1 + (offset ^ 1)]
            stamped_wet = offset % 2 == 1
            dry, wet = (other, shown) if stamped_wet else (shown, other)
            if self.number(dry) == self.number(wet):
                self.first.append(0)
                self.reach.append(-1)
                continue
            at, most = self.cut_set(dry, wet, stamped_wet)
            self.first.append(at)
            self.reach.append(most)


# the art & lists of the wet cut (engine/objects/runtime.py _costume_row), which splits a straddling row of a listed kind's
# sheets at the water line as the h-int palette split does: the row stamps by its pivot's side, then restamps the rows
# past the line from the other palette. art_root is the parts' folder; table layout: engine/NOTES.md#wet_cuts
# * the overdraw is exact only where the two costumes share size, pivot & a 0/255 alpha mask, which the build checks
def wet_cuts(*, draw_tables, kinds, entries, number, art_root, read_art, encode):
    sheets = draw_tables['sheets']
    cuts = _WetCuts(by_name={entry['name']: entry for entry in entries}, number=number,
                    table_names=draw_tables['tableNames'], art_root=art_root, read_art=read_art, encode=encode)
    sheet_cut, runs = [0] * len(sheets), {}
    for sheet in [sheet for sheet in sheets if sheet.kind in kinds and sheet.max >= 0]:
        # sheets that share a run of the draw table share its cut slots
        if sheet.base not in runs:
            runs[sheet.base] = len(cuts.first) + 1
            cuts.add_run(sheet)
        sheet_cut[sheet.id - 1] = runs[sheet.base]
    return {'entries': cuts.parts, 'names': cuts.names,
            'lists': {'sheet_cut': sheet_cut, 'cut_first': cuts.first, 'cut_reach': cuts.reach}}
