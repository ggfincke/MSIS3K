# zones/angel-island/objects/native_draw.py
# resolve object rows to ordered native art components at draw time & stamp them through a baton of page runs

from engine.core.tables import read_table
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from engine.core.blocks import (L, V, append, block, broadcast, call, change, clear, eq, floor, item, join, length, list_,
                           procedure, receive, repeat, replace, scalar, set_, until, when)
from engine.core.fence import stamper
from engine.core.js_compat import js_dumps, js_entries, js_string, js_truthy
from engine.objects.kinds import starpost_ball
from engine.objects.monitor import icon_y
from engine.objects.rows import get
from zones.angel_island.manifest import manifest
from zones.angel_island.objects.native_oneup import OneupSwap, oneup_twins
from zones.angel_island.objects.object_render import pose_key, resolve_pose

if TYPE_CHECKING:
    from engine.objects.runtime import ObjectStamp

# the dispatch vocabulary the objects sprite, the page targets & the game's render tail share
NATIVE_COMPLETE = 'aiz_native_complete'
# the frame's run ordinals: runs past the last count a fault & go unstamped
NATIVE_RUNS = 128


# a page's own messages: the start of a pass whose first run it owns, & its slot-th run of the frame. each message has
# one receiver, so a run starts one thread (not one per page) & every broadcast in the project scans 4 + 66 hats a page
# instead of 128
def start_message(page, pass_):
    return 'aiz_native_start_' + js_string(page) + '_' + js_string(pass_)


def run_message(page, slot):
    return 'aiz_native_run_' + js_string(page) + '_' + js_string(slot)


# a row's source priority word ($000-$380, Draw_Sprite's priority(a0)); families write it w/ replace at runtime
NATIVE_PRIORITY = 'aiz_native_priority'
# a row's VDP priority bit (art_tile bit 15), 0 or 1; families write it w/ replace where the source flips it at runtime
NATIVE_HIGH = 'aiz_native_high'
# the four draw passes (obj_draw_pass 0-3) in frame order, each w/ the render id the game sends it on (pass 0 is
# objects_render) & the message its baton ends on, where the game resumes the frame; their slots around sonic:
# detail: zones/angel-island/docs/NOTES.md#RENDER_ORDER
NATIVE_LOW_FRONT_RENDER, NATIVE_LOW_FRONT_COMPLETE = 'aiz_native_low_front_render', 'aiz_native_low_front_complete'
NATIVE_HIGH_RENDER, NATIVE_HIGH_COMPLETE = 'aiz_native_high_render', 'aiz_native_high_complete'
NATIVE_FRONT_RENDER, NATIVE_FRONT_COMPLETE = 'aiz_native_front_render', 'aiz_native_front_complete'
PASS_COMPLETE = [NATIVE_COMPLETE, NATIVE_LOW_FRONT_COMPLETE, NATIVE_HIGH_COMPLETE, NATIVE_FRONT_COMPLETE]
# * a page owns at most (NATIVE_RUNS + 4) / 2 dispatched runs, and no start or slot hat runs twice a frame
# detail: zones/angel-island/docs/NOTES.md#NATIVE_PAGE_RUNS
NATIVE_PAGE_RUNS = (NATIVE_RUNS + len(PASS_COMPLETE)) // 2
# the palette state the policy's palette kinds draw in: 0 their own (normal) art, else 1 + its index in the policy's
# palette states, which name pose palette states beside the world scenes (the bosses' line 2 words, boss.py)
NATIVE_PALETTE = 'aiz_native_palette'
# part stamps: the extra sprites one row draws beside its own pose (the policy's parts, each w/ its own source priority
# word & bit), each at its own place & frame of the row's sheet in the row's facing while its on item is 1; the row is
# aiz_native_part_row (0 none), and a part's bucket entry is its row + part * PART_BASE
NATIVE_PART_ROW = 'aiz_native_part_row'
NATIVE_PART = {'x': 'aiz_native_part_x', 'y': 'aiz_native_part_y', 'frame': 'aiz_native_part_frame', 'on': 'aiz_native_part_on'}
PART_BASE = 100000

# the native art targets the stamp draws: the objects pages & the Story page (the opening's and the act 2 story actors)
PREFIX, MAX_LIST, TARGETS, COSTUME_CEILING = 'aiz_native_', 100000, {'S3K objects', 'Angel Island Story'}, 2048


def _f(name):
    return PREFIX + name


def _r(name):
    return V[_f(name)]


def _put(name, value):
    return set_(_f(name), value)


# the running pass's message (aiz_native_pass, which the page targets read as the objects sprite's pass is its own)
def _pass_complete(pass_):
    rest = [broadcast(PASS_COMPLETE[-1])]
    for p in range(len(PASS_COMPLETE) - 2, -1, -1):
        rest = [when(pass_.eq(p), [broadcast(PASS_COMPLETE[p])], else_=rest)]
    return rest


# the ids of the pages that stamp (every component sits on one, _Tables.component)
def _native_page_ids(library):
    return [page['id'] for page in library['pages'] if page['target'] in TARGETS]


# a binary branch over the sorted page ids on aiz_native_next_page, leaf(id) at each (a broadcast names its message at
# build time)
def _page_branch(ids, leaf):
    if len(ids) == 1:
        return leaf(ids[0])
    middle = len(ids) // 2
    return when(~(_r('next_page') > ids[middle - 1]), _page_branch(ids[:middle], leaf), else_=_page_branch(ids[middle:], leaf))


# aiz_native_run holds its ordinal as text, the value a literal ordinal sets
def _set_run(ordinal):
    return _put('run', join(ordinal, ''))


# hand run aiz_native_run on to its page's slot receiver
def _dispatch_run(ids):
    def slots(page, first, last):
        if first == last:
            return broadcast(run_message(page, first))
        middle = (first + last) // 2
        return when(~(_r('next_slot') > middle), slots(page, first, middle), else_=slots(page, middle + 1, last))

    return [
        _put('next_page', item(_f('run_page'), _r('run'))), _put('next_slot', item(_f('run_slot'), _r('run'))),
        _page_branch(sorted(ids), lambda page: slots(page, 1, NATIVE_PAGE_RUNS)),
    ]


# the engine's own row kinds & pool states, which the families' policy extends
DRAW_ALIAS = {'scattered-ring': 'ring', 'aiz-log': 'falling-log', 'aiz-log-splash': 'falling-log-splash'}
STATE_KINDS = {'projectile': {3: 'ring', 4: 'explosion', 5: 'boss-explosion'},
               'aiz-piece': {0: 'collapse-fragment', 1: 'cork-fragment', 2: 'rock-debris'}}
# layout rings run the engine's ring clock (floor(stage_ticks / 8) mod 4) instead of their frame column, but for a
# collected ring's sparkle frames 4-7 (engine/objects/runtime.py _ring_sparkle)
CLOCK_KIND = 'ring'
# source priority words: Render_Rings writes the layout rings & sparkle before every Sprite_table_input level, so
# they sit in front of all objects (-$80); the rest are each object's priority(a0)
# detail: zones/angel-island/docs/NOTES.md#ROW_PRIORITY
ROW_PRIORITY = read_table('zones/angel-island/assets/tables/objects-native_draw.json', 'ROW_PRIORITY', dict, 6)
# sub_2D028's starpost ball, a low $200 object drawn as its post's frame 2
BALL_PRIORITY, BALL_FRAME = 0x200, 2
LIBRARY_PRIORITY = read_table('zones/angel-island/assets/tables/objects-native_draw.json', 'LIBRARY_PRIORITY', dict, 7)


# word_2B968's subtype 5 bridge post is high, its other still sprites low
def _still_sprite_high(row):
    return 1 if row is not None and row.get('subtype') == 5 else 0


# the VDP priority bit (art_tile bit 15) by row or library kind, from each object's source art_tile: 1, 0, or a rule of
# the build-time row; a kind not listed is low, as are the layout rings (CMap_Ring), monitors, springs, spikes,
# starposts, the giant ring & its flash, the badniks but the caterkiller jr & badnik animals
# * Obj_Explosion keeps the killed object's bit (andi #high_priority), so a caterkiller jr's is high; the engine's
# projectile explosion draws low, as from every other badnik & a monitor's fresh slot
HIGH_KINDS = {
    **read_table('zones/angel-island/assets/tables/objects-native_draw.json', 'HIGH_KINDS', dict, 19),
    'still-sprite': _still_sprite_high,
}
# $280, the source's most common priority word, for a kind w/o its own: every drawn family kind & pool state sets its
# word, so only art-less rows & unused state slots fall back to it
DEFAULT_PRIORITY = 0x280
# a priority word's level bucket, floor(word / $80) + 2 clamped: 1 in front (the rings) to 9 at the back (level 7); a
# high row's bucket is its level's + 9, so pass 0 sorts every row into one of 18
LEVELS = 9
BUCKETS = 2 * LEVELS
# sonic's priority(a0) ($100, Sonic_Init); Player_1 is the first slot Process_Sprites runs, so his Draw_Sprite call
# leads his level and every row at $100 or behind is behind him in the sprite list
PLAYER_PRIORITY = 0x100


def _level_of(word):
    return min(LEVELS, max(1, math.floor(word / 0x80) + 2))


PLAYER_LEVEL = _level_of(PLAYER_PRIORITY)


# a row's pass from its word & bit: low rows behind sonic in the list draw in pass 0 & ahead of him in pass 1, high
# rows behind him in pass 2 & ahead of him in pass 3
def _pass_of(word, high):
    return (2 if high else 0) + (1 if _level_of(word) < PLAYER_LEVEL else 0)


# each pass's buckets, back to front
_BEHIND = [LEVELS - i for i in range(LEVELS - PLAYER_LEVEL + 1)]
_AHEAD = [PLAYER_LEVEL - 1 - i for i in range(PLAYER_LEVEL - 1)]
PASS_BUCKETS = [_BEHIND, _AHEAD, [b + LEVELS for b in _BEHIND], [b + LEVELS for b in _AHEAD]]


def _library_of(catalog):
    library = catalog.get('nativeObjects')
    if library is None or library.get('schemaVersion') != 1:
        raise ValueError('AIZ native draw requires nativeObjects schema 1')
    return library


# * the periods are ints, so the js division a / gcd is exact
def _lcm(a, b):
    def gcd(x, y):
        return gcd(y, x % y) if y else x

    return a // gcd(a, b) * b


# a bank's frame index per tick of its period, as object_render.py _bank_frame steps its durations
def _bank_timeline(bank):
    return [index for index, ticks in enumerate(bank['durationsTicks']) for _ in range(ticks)]


# a key as a js object stores it: numbers by their String text
def _key_text(key):
    return key if isinstance(key, str) else js_string(key)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class _TableSet:
    """The native draw's build-time lists: lists past 100,000 items split into shards (world.py data)."""

    def __init__(self):
        self.declarations, self.shards, self.items = [], {}, {}

    def data(self, id, values):
        names = []
        # a list that fits keeps its plain id, so a family can write it by name
        if len(values) <= MAX_LIST:
            names.append(_f(id))
            self.declarations.append(list_(_f(id), values))
        else:
            for start in range(0, len(values), MAX_LIST):
                name = _f(id) + '_' + str(len(names))
                names.append(name)
                self.declarations.append(list_(name, values[start:start + MAX_LIST]))
        self.shards[id], self.items[id] = names, values

    # one item of table id into the scalar dest
    def pull(self, dest, id, index):
        names = self.shards.get(id)
        if names is None:
            raise ValueError('AIZ native draw reads an undeclared table ' + id)
        if len(names) == 1:
            return _put(dest, item(names[0], index))
        return [when((index > part * MAX_LIST) & ~(index > (part + 1) * MAX_LIST),
                     [_put(dest, item(name, index - part * MAX_LIST if part else index))])
                for part, name in enumerate(names)]


class NativePalette(TypedDict):
    # the library kinds that draw in NATIVE_PALETTE's state
    kinds: list[str]
    # the pose palette states it names
    states: list[str]


# one NATIVE_PART stamp's class
class NativePart(TypedDict):
    priority: int
    # 0 or 1
    high: int


class NativeDrawPolicy(TypedDict, total=False):
    """The native draw policy objects.py joins from the families' draw fields; _merge_policy fills the defaults.

    priority & high serve rows w/o row['priority'] / row['high'], keyed by kind, or by 'pool:state' or a library kind
    for state-drawn rows.
    """

    # row kind -> library kind
    drawAlias: dict[str, str]
    # pool kind -> state -> library kind, joined over the engine's projectile 3-5 & the aiz-piece 0-2 states
    stateKinds: dict[str, dict[int | str, str]]
    # orientation rules, rule(c=, get=, draws=) -> a condition or a list (get reads the drawn row's column, draws(kind)
    # is true while the row draws that library kind)
    flipped: list[Callable[..., object]]
    # key -> the source priority word
    priority: dict[str, int]
    # key -> the art_tile priority bit, 0/1 or a rule of the build-time row
    high: dict[str, int | Callable[[dict], int]]
    palette: NativePalette | None
    parts: list[NativePart] | None


# * state keys are kept as js stores them (their String text), so a twin's int keys & a json case's string keys read
# alike
def _merge_policy(policy: NativeDrawPolicy) -> NativeDrawPolicy:
    state_kinds = {pool: {_key_text(state): kind for state, kind in states.items()} for pool, states in STATE_KINDS.items()}
    for pool, states in js_entries(policy.get('stateKinds') or {}):
        for state, kind in js_entries(states):
            own = state_kinds.setdefault(pool, {})
            state = _key_text(state)
            if state in own and own[state] != kind:
                raise ValueError(f'AIZ native draw state {pool} {state} is already {own[state]}')
            own[state] = kind
    palette = policy.get('palette')
    return {
        'drawAlias': {**DRAW_ALIAS, **(policy.get('drawAlias') or {})},
        'stateKinds': state_kinds,
        'flipped': policy.get('flipped') or [],
        'priority': policy.get('priority') or {},
        'high': policy.get('high') or {},
        'palette': {'kinds': [], 'states': []} if palette is None else palette,
        'parts': policy.get('parts') or [],
    }


def _bit(value, row):
    b = value(row) if callable(value) else value
    if not _is_number(b) or b not in (0, 1):
        kind = None if row is None else row.get('kind')
        raise ValueError('AIZ native high bit for ' + ('a state' if kind is None else js_string(kind)) + ' is '
                         + ('undefined' if b is None else js_string(b)) + ', not 0 or 1')
    return b


# one sheet frame to look up: the sheet k of an act, the frame asked for (the clock's by stage ticks), & whether it is
# the high pass of a mixed sheet
@dataclass(frozen=True)
class _EntryProbe:
    act: int
    k: int
    frame: int
    stage_ticks: int = 0
    split: bool = False


class _Tables:
    """Every build-time table the native draw reads and the Python twin of its runtime lookup.

    A sheet is a library kind drawn one way (its frames or the ring clock), numbered k; per act a it resolves to the
    pose list of that act's poses, or the other act's when the act has none (a receipt fallback). Every pose holds one
    entry per (scene, orientation): its dry base & AnPal bank components and the water record of its orientation.
    Components are deduplicated (page, costume, offset, x flip) records.
    """

    def __init__(self, *, catalog, library, acts, rows, row_ranges, policy):
        self.poses = [pose for pose in library['poses'] if pose['target'] in TARGETS]
        self.by_kind = {}
        for pose in self.poses:
            self.by_kind.setdefault(js_string(pose['act']) + ':' + pose['kind'], {})[pose['frame']] = pose
        self.page_targets = {page['id']: page['target'] for page in library['pages']}
        self.late_keys = set(library.get('latePoses') or [])
        self.policy = policy
        self._sheets(rows)
        self._pose_lists(acts, row_ranges)
        self._scenes(catalog)
        self._entries()
        self._priorities(rows)

    def frames_of(self, act, kind):
        return self.by_kind.get(js_string(act) + ':' + kind)

    def known(self, kind):
        return self.frames_of(1, kind) is not None or self.frames_of(2, kind) is not None

    # sheets: a library kind & its variant ('' its frame column, 'clock' the ring clock)
    def sheet_of(self, kind, variant=''):
        key = kind + '@' + js_string(variant)
        if key not in self.sheet_keys:
            self.sheet_keys[key] = len(self.sheets)
            self.sheets.append({'kind': kind, 'variant': variant})
        return self.sheet_keys[key]

    def _row_sheet(self, row):
        policy = self.policy
        if row['kind'] in self.classes:
            return -(self.classes.index(row['kind']) + 1)
        if row['kind'] == CLOCK_KIND:
            return self.sheet_of(CLOCK_KIND, 'clock')
        kind = policy['drawAlias'].get(row['kind'])
        kind = row['kind'] if kind is None else kind
        return self.sheet_of(kind) if self.known(kind) else 0

    def _sheets(self, rows):
        policy = self.policy
        self.sheets, self.sheet_keys = [None], {}
        self.classes = list(policy['stateKinds'])
        self.state_count = max(1, *[int(n) + 1 for states in policy['stateKinds'].values() for n in states])
        # each row's drawing: k > 0 a sheet, -class a state-drawn pool row, 0 nothing
        self.row_sheet = [self._row_sheet(row) for row in rows]
        self.state_sheet = [0] * (len(self.classes) * self.state_count)
        for index, pool in enumerate(self.classes):
            for state, kind in js_entries(policy['stateKinds'][pool]):
                if not self.known(kind):
                    raise ValueError(f'AIZ native draw state {pool} {state} names {kind}, which has no native pose')
                self.state_sheet[index * self.state_count + int(state)] = self.sheet_of(kind)
        self.icon_sheet = self.sheet_of('monitor-content')
        self.K = len(self.sheets) - 1

    # per act & sheet: the pose act (own or fallback), the frame range & the frame -> pose list
    def pose_id(self, pose):
        if pose['key'] not in self.pose_ids:
            self.pose_ids[pose['key']] = len(self.pose_list)
            self.pose_list.append(pose)
        return self.pose_ids[pose['key']]

    def _pose_lists(self, acts, row_ranges):
        # the sheets an act's rows (its own range, the shared pools included) or any pool state can draw
        state_drawn = set(self.state_sheet)
        reached_by_rows = {}
        for act in [1, 2]:
            span = row_ranges.get('act' + str(act))
            sheets = set()
            if span:
                sheets = {sheet for i, sheet in enumerate(self.row_sheet) if span['start'] <= i + 1 < span['start'] + span['count']}
            reached_by_rows[act] = sheets
        self.pose_ids, self.pose_list, self.fallbacks, late = {}, [None], [], {}
        self.sheet_base, self.sheet_first, self.sheet_max, self.frame_pose, self.sheet_acts = [], [], [], [], []
        for act in [1, 2]:
            for k in range(1, self.K + 1):
                kind, variant = self.sheets[k]['kind'], self.sheets[k]['variant']
                other = 3 - act
                own = self.frames_of(act, kind) if act in acts else None
                source = act if own is not None else other if act in acts and self.frames_of(other, kind) is not None else 0
                if source and source != act and (k in state_drawn or k in reached_by_rows[act]):
                    self.fallbacks.append({'act': act, 'sheet': kind + ('' if variant == '' else '@' + js_string(variant)),
                                           'from': source})
                self.sheet_acts.append(source)
                if not source:
                    self.sheet_base.append(0)
                    self.sheet_first.append(0)
                    self.sheet_max.append(-1)
                    continue
                frames = self.frames_of(source, kind)
                first = min(frames)
                # absent & excluded frames clamp to the sheet's first
                poses = [frames.get(f, frames[first]) for f in range(max(frames) + 1)]
                self.sheet_base.append(len(self.frame_pose))
                self.sheet_first.append(first)
                self.sheet_max.append(len(poses) - 1)
                # a late pose holds its key until it is numbered below
                for pose in poses:
                    if pose['key'] in self.late_keys:
                        late.setdefault(pose['key'], pose)
                    self.frame_pose.append(pose['key'] if pose['key'] in self.late_keys else self.pose_id(pose))
        # a mixed pose's high pieces (the intake's '<kind>-high' pose w/ highPiecesOf, Map - Monkey Dude.asm frames 0-2):
        # pose_high names it for every pose that has one, and a sheet w/ any is mixed, so its low rows draw in a high pass
        # too
        self.companions = {}
        for pose in self.poses:
            if pose.get('highPiecesOf'):
                self.companions[js_string(pose['act']) + ':' + js_string(pose['highPiecesOf']) + ':' + js_string(pose['frame'])] = pose
        self.pose_high = []
        for pose in self.pose_list[1:]:
            companion = self.companion_of(pose)
            self.pose_high.append(0 if companion is None else self.pose_id(companion))
        # the library's latePoses (intake_objects.py LATE_POSES) take the last ids, after every companion, so a pose the
        # library gained later renumbers none before it
        for key, pose in late.items():
            if self.companion_of(pose) is not None:
                raise ValueError('AIZ native late pose ' + key + ' has high pieces, which pose_high cannot number last')
            self.pose_id(pose)
        self.frame_pose = [self.pose_ids[pose] if isinstance(pose, str) else pose for pose in self.frame_pose]
        self.pose_high.extend([0] * (len(self.pose_list) - 1 - len(self.pose_high)))
        mixed_kinds = {pose['kind'] for pose in self.poses if self.companion_of(pose) is not None}
        self.sheet_mixed = [1 if sheet['kind'] in mixed_kinds else 0 for sheet in self.sheets[1:]]

    def companion_of(self, pose):
        return self.companions.get(js_string(pose['act']) + ':' + pose['kind'] + ':' + js_string(pose['frame']))

    # scenes: every world state name of either act, in first-appearance order; a state id maps to its scene per act
    def _scenes(self, catalog):
        act2 = catalog.get('act2')
        self.world_states = {1: catalog['worldStates'], 2: [] if act2 is None else act2.get('worldStates') or []}
        self.world_scenes = list(dict.fromkeys(state['name'] for state in [*self.world_states[1], *self.world_states[2]]))
        # the policy's palette states follow the world scenes; a palette kind's pose draws one of them while
        # NATIVE_PALETTE names it
        self.palette_states = self.policy['palette']['states']
        if any(state in self.world_scenes for state in self.palette_states):
            raise ValueError('AIZ native palette states share a name w/ a world scene')
        self.scenes = [*self.world_scenes, *self.palette_states]
        self.max_states = max(len(self.world_states[1]), len(self.world_states[2]))
        self.scene_of_state = [self.scenes.index(states[i]['name']) + 1 if i < len(states) else 0
                               for states in (self.world_states[1], self.world_states[2]) for i in range(self.max_states)]

    # components, banks & water records, each deduplicated by its content
    def component(self, ref):
        if not js_truthy(ref):
            return 0
        if js_truthy(ref.get('stampFlipY')):
            raise ValueError('AIZ native component ' + js_string(ref['image']) + ' needs a vertical stamp flip, which pages cannot draw')
        if self.page_targets.get(ref['page']) not in TARGETS:
            raise ValueError(f'AIZ native component {js_string(ref["image"])} sits on page {js_string(ref["page"])}, not a native art page')
        record = [ref['page'], ref['costume'] + 1, ref['sourceLocalOffset']['x'], ref['sourceLocalOffset']['y'],
                  -1 if js_truthy(ref.get('stampFlipX')) else 1]
        key = tuple(record)
        if key not in self.component_keys:
            self.component_keys[key] = len(self.components)
            self.components.append(record)
        return self.component_keys[key]

    def bank_id(self, bank):
        timeline = [self.component(bank['frames'][index] if index < len(bank['frames']) else None)
                    for index in _bank_timeline(bank)]
        if len(timeline) != bank['periodTicks']:
            raise ValueError('AIZ native bank ' + js_string(bank['bank']) + ' timeline is not its period')
        key = tuple(timeline)
        if key not in self.bank_keys:
            self.bank_keys[key] = len(self.banks)
            self.banks.append({'start': len(self.bank_frames) + 1, 'period': len(timeline)})
            self.bank_frames.extend(timeline)
        return self.bank_keys[key]

    def water_id(self, pose, orientation):
        wet = (pose['water']['orientations'].get('normal') or {}).get(orientation)
        pivot_y = pose['height'] - pose['pivot']['y'] if orientation == 'flipped' else pose['pivot']['y']
        if js_truthy(wet):
            record = {'wet': 1, 'full': self.component(wet.get('fullScreenWet')), 'firstCut': wet['firstCut'],
                      'patches': [self.component(patch) for patch in wet['patches']], 'height': pose['height'], 'pivotY': pivot_y}
        else:
            record = {'wet': 0, 'full': 0, 'firstCut': 0, 'patches': [], 'height': pose['height'], 'pivotY': pivot_y}
        key = (record['wet'], record['full'], record['firstCut'], tuple(record['patches']), record['height'], pivot_y)
        if key not in self.water_keys:
            self.water_keys[key] = len(self.waters)
            self.waters.append({**record, 'patchStart': len(self.patches)})
            self.patches.extend(record['patches'])
        return self.water_keys[key]

    # the dry art a pose draws in a scene & orientation, or None
    # * a pose w/ its own palette draws its normal art in every world scene & in a policy palette state it has no art
    # for (object_render.py); so does a world-palette pose in a world scene its act lacks (an act fallback)
    def dry_of(self, pose, scene, orientation):
        dry_states = pose['dry']
        source_normal = js_truthy(dry_states.get('source-normal'))
        in_world = scene in self.world_scenes
        foreign = in_world and source_normal and not js_truthy(dry_states.get(scene))
        dry = (dry_states.get(scene) or {}).get(orientation)
        if dry is None and (((in_world or scene in self.palette_states) and not source_normal) or foreign):
            dry = (dry_states.get('normal') or {}).get(orientation)
        return dry

    def _entries(self):
        self.components, self.component_keys = [None], {}
        self.banks, self.bank_keys, self.bank_frames = [None], {}, []
        self.waters, self.water_keys, self.patches = [None], {}, []
        self.entries, self.entry_keys, self.bank_list, self.entry_of = [None], {}, [], []
        for pose in self.pose_list[1:]:
            for scene in self.scenes:
                for orientation in ['normal', 'flipped']:
                    dry = self.dry_of(pose, scene, orientation)
                    if not js_truthy(dry):
                        self.entry_of.append(0)
                        continue
                    record = {'base': self.component(dry.get('base')), 'banks': [self.bank_id(bank) for bank in dry['banks']],
                              'water': self.water_id(pose, orientation)}
                    key = (record['base'], tuple(record['banks']), record['water'])
                    if key not in self.entry_keys:
                        self.entry_keys[key] = len(self.entries)
                        self.entries.append({**record, 'bankFirst': len(self.bank_list) + 1})
                        self.bank_list.extend(record['banks'])
                    self.entry_of.append(self.entry_keys[key])

    # priorities: a row's own word (row.priority), else the policy's or the engine's for its kind, else the default
    def priority_of(self, kind):
        word = self.policy['priority'].get(kind)
        if word is None:
            word = LIBRARY_PRIORITY.get(kind)
        return DEFAULT_PRIORITY if word is None else word

    def high_of(self, kind, row=None):
        if kind in self.policy['high']:
            return _bit(self.policy['high'][kind], row)
        if kind in HIGH_KINDS:
            return _bit(HIGH_KINDS[kind], row)
        return None

    def _priorities(self, rows):
        policy, sheets = self.policy, self.sheets
        # a state-drawn row holds -1 (its state's word) until an effect spawn overrides it (effectHigh)
        self.row_priority = [self._row_word(i, row) for i, row in enumerate(rows)]
        self.state_priority = [self._state_word(i, k) for i, k in enumerate(self.state_sheet)]
        self.row_high = [self._row_bit(i, row) for i, row in enumerate(rows)]
        # * Render_Sprites adds a piece's word to art_tile, so a high piece on high art carries out of bit 15 & draws low
        for i, high in enumerate(self.row_high):
            if high and self.sheet_mixed[self.row_sheet[i] - 1]:
                raise ValueError(f'row {i + 1} ({rows[i]["kind"]}) is high but draws a mixed-priority sheet')
        self.state_high = [self._state_bit(i, k) for i, k in enumerate(self.state_sheet)]
        # each sheet's palette rule (1 for the policy's palette kinds) & each palette state's scene number
        self.sheet_palette = [1 if sheet['kind'] in policy['palette']['kinds'] else 0 for sheet in sheets[1:]]
        # a screen row (row.screen, the opening's Obj_AIZPlaneIntro & its children) holds view coordinates, drawn w/o the
        # camera
        self.row_screen = [1 if js_truthy(row.get('screen')) else 0 for row in rows]
        self.palette_scene = [self.scenes.index(state) + 1 for state in self.palette_states]
        self.parts = policy['parts']
        self.clock_sheet = self.sheet_keys.get(CLOCK_KIND + '@clock', 0)
        self.spring_sheet = self.sheet_keys.get('spring@', 0)
        self.checkpoint_sheet = self.sheet_keys.get('checkpoint@', 0)

    def _row_word(self, i, row):
        if self.row_sheet[i] < 0:
            return -1
        for word in (row.get('priority'), self.policy['priority'].get(row['kind']), ROW_PRIORITY.get(row['kind'])):
            if word is not None:
                return word
        return DEFAULT_PRIORITY

    def _state_word(self, i, k):
        if not k:
            return DEFAULT_PRIORITY
        word = self.policy['priority'].get(self.classes[i // self.state_count] + ':' + str(i % self.state_count))
        return self.priority_of(self.sheets[k]['kind']) if word is None else word

    # the priority bit: a row's own (row.high), else the policy's or the engine's for its kind (a value or a rule of the
    # row), else low; an aliased row falls back to its library kind's
    def _row_bit(self, i, row):
        k = self.row_sheet[i]
        if k <= 0:
            return 0
        if 'high' in row:
            return _bit(row['high'], row)
        for high in (self.high_of(row['kind'], row), self.high_of(self.sheets[k]['kind'], row)):
            if high is not None:
                return high
        return 0

    # a state-drawn row's bit comes from its state's own rule, else its library kind's
    def _state_bit(self, i, k):
        if not k:
            return 0
        state_kind = self.classes[i // self.state_count] + ':' + str(i % self.state_count)
        for high in (self.high_of(state_kind), self.high_of(self.sheets[k]['kind'])):
            if high is not None:
                return high
        return 0

    # the python twin of the runtime row resolution: the same table walk, from a sheet & frame to the queued components
    # (each (page, costume, dx, dy, dir)) & whether the draw faulted; the parts that hold for every tick & water case
    # (lookup_entry), then those cases (lookup_draw)
    def lookup_entry(self, probe, *, world_state, orient, palette=0):
        act, k, frame = probe.act, probe.k, probe.frame
        if k == self.clock_sheet and frame < 4:
            frame = math.floor(probe.stage_ticks / 8) % 4
        s = (act - 1) * self.K + k - 1
        if frame < 0 or frame > self.sheet_max[s]:
            frame = self.sheet_first[s]
        pose = self.frame_pose[self.sheet_base[s] + frame]
        # a low row of a mixed sheet in a high pass draws its pose's high pieces, or nothing
        if probe.split:
            pose = self.pose_high[pose - 1]
            if not pose:
                return None
        if palette and self.sheet_palette[k - 1]:
            scene = self.palette_scene[palette - 1]
        else:
            scene = self.scene_of_state[(act - 1) * self.max_states + world_state - 1]
        # an index past the table reads undefined, which faults as an absent entry does
        index = (pose - 1) * len(self.scenes) * 2 + (scene - 1) * 2 + orient
        return self.entry_of[index] if 0 <= index < len(self.entry_of) else 0

    def lookup_draw(self, entry, tick, water):
        if entry is None:
            return 0, []
        if not entry > 0:
            return 1, []
        e = self.entries[entry]
        w = self.waters[e['water']]
        comps, fault = [], 0

        def dry():
            if e['base']:
                comps.append(e['base'])
            for b in range(len(e['banks'])):
                bank = self.banks[self.bank_list[e['bankFirst'] - 1 + b]]
                comp = self.bank_frames[bank['start'] - 1 + tick % bank['period']]
                if comp:
                    comps.append(comp)

        if water['enabled'] and water.get('submerged'):
            if w['wet']:
                comps.append(w['full'])
            else:
                fault = 1
                dry()
        else:
            dry()
            if water['enabled']:
                cut = water['level'] - math.floor(-water['y']) + w['pivotY']
                if cut < w['height']:
                    if w['wet']:
                        cut = max(cut, w['firstCut'])
                        at = w['patchStart'] + cut - w['firstCut']
                        comp = self.patches[at] if at < len(self.patches) else None
                        if comp:
                            comps.append(comp)
                    else:
                        fault = 1
        return fault, [self.components[comp] for comp in comps]


# the reference draw object_render.py resolves for one replay slot as (page, costume, x, y, direction) tuples, or None
# where it throws (js's catch, for any error)
def _reference(pose, slot):
    key = pose_key(slot)
    if pose['key'] != key:
        return None
    try:
        refs = resolve_pose(pose, key, slot)
    except Exception:
        return None
    return [(ref['page'], ref['costume'], ref['sourceX'], ref['sourceY'], ref['direction']) for ref in refs]


def _drawn_text(fault, drawn):
    return js_dumps({'fault': fault, 'drawn': [dict(zip(('page', 'costume', 'x', 'y', 'direction'), d)) for d in drawn]})


def _expected_text(fault, expected):
    return js_dumps({'fault': fault, 'expected': [dict(zip(('page', 'costume', 'x', 'y', 'direction'), d)) for d in expected]})


# the replay: every drawn sheet & pool state in each act, frames two past each end, both orientations & facings, every
# world state, palette ticks over one period, water off, submerged & every cut, against object_render.py resolve_pose
# * where the reference throws for water, a pose that needs wet art (submerged, or a cut above its bottom) must fault &
# draw dry; one that does not reach the water draws dry w/o a fault
# * a (state, orientation, facing) block's checks depend only on the reference pose, the table's pose, orientation,
# facing & the entries both draw from, so a block whose key passed before is counted once & reused
_REPLAY_X, _REPLAY_LEVEL = 1000, 1300


# a replayed frame: its table lookup key, the sheet's kind, & the reference's act (source) & frame (expect)
@dataclass(frozen=True)
class _ReplayFrame:
    probe: _EntryProbe
    kind: str
    source: int
    expect: int


# a replayed frame's pose, w/ the ticks its banks repeat over & its wet art
@dataclass(frozen=True)
class _ReplayPose:
    frame: _ReplayFrame
    pose: dict
    period: int
    wet: dict | None


# the replay's table-twin vs reference draws, counting its cases & the faults among them
class _Replay:
    def __init__(self, T):
        self.T = T
        self.cases = 0
        self.faults = 0
        self.passed = {}
        self.scene_index = {scene: index + 1 for index, scene in enumerate(T.scenes)}

    def run(self, acts):
        T = self.T
        used = list(dict.fromkeys([*[k for k in T.row_sheet if k > 0], *[k for k in T.state_sheet if k]]))
        for act in acts:
            for k in used:
                self._sheet(act, k)
        return {'cases': self.cases, 'faultCases': self.faults}

    def _sheet(self, act, k):
        T = self.T
        s = (act - 1) * T.K + k - 1
        source = T.sheet_acts[s]
        kind, variant = T.sheets[k]['kind'], T.sheets[k]['variant']
        if not source:
            return
        frames = T.frames_of(source, kind)
        for frame, stage_ticks, expect in _frame_tests(variant, frames):
            for split in ([False, True] if T.sheet_mixed[k - 1] else [False]):
                probe = _EntryProbe(act, k, frame, stage_ticks, split)
                self._pose_frame(_ReplayFrame(probe, kind, source, expect), frames)

    def _pose_frame(self, replay_frame, frames):
        T = self.T
        probe, kind, source, expect = replay_frame.probe, replay_frame.kind, replay_frame.source, replay_frame.expect
        pose = T.companion_of(frames[expect]) if probe.split else frames.get(expect)
        if probe.split and pose is None:
            entry = T.lookup_entry(probe, world_state=1, orient=0)
            if T.lookup_draw(entry, 0, {'enabled': False})[1]:
                raise ValueError(f'AIZ native replay: {kind} frame {js_string(probe.frame)} draws high pieces it does '
                                 f'not have')
            self.cases += 1
            return
        if pose is None:
            raise ValueError(f'AIZ native replay: {kind} has no frame {js_string(expect)} in act {js_string(source)}')
        period = 1
        for orientations in pose['dry'].values():
            for dry in orientations.values():
                for bank in dry['banks']:
                    period = _lcm(period, bank['periodTicks'])
        replay_pose = _ReplayPose(replay_frame, pose, period, pose['water']['orientations'].get('normal'))
        self._world_blocks(replay_pose)
        # a palette kind in each policy palette state (its poses are dry art w/o water)
        if T.sheet_palette[probe.k - 1]:
            self._palette_cases(replay_pose)

    # the table's pose id for the pose being replayed, if the table holds this very pose
    def _own_id(self, pose):
        own_id = self.T.pose_ids.get(pose['key'])
        return own_id if own_id is not None and self.T.pose_list[own_id] is pose else None

    def _world_blocks(self, replay_pose):
        T = self.T
        probe, pose = replay_pose.frame.probe, replay_pose.pose
        own_id = self._own_id(pose)
        for index, state in enumerate(T.world_states[probe.act]):
            for orient in [0, 1]:
                entry = T.lookup_entry(probe, world_state=index + 1, orient=orient)
                if own_id is None:
                    own_entry = ('dry', id(T.dry_of(pose, state['name'], 'flipped' if orient else 'normal')))
                else:
                    scene = self.scene_index[state['name']]
                    own_entry = T.entry_of[(own_id - 1) * len(T.scenes) * 2 + (scene - 1) * 2 + orient]
                for flip in [1, -1]:
                    key = (probe.act, probe.k, id(pose), probe.split, entry, own_entry, orient, flip)
                    counted = self.passed.get(key)
                    if counted is None:
                        counted = self._block(replay_pose, state, orient, flip, entry)
                        self.passed[key] = counted
                    self.cases += counted[0]
                    self.faults += counted[1]

    def _palette_cases(self, replay_pose):
        probe = replay_pose.frame.probe
        for p, state in enumerate(self.T.palette_states):
            for orient in [0, 1]:
                entry = self.T.lookup_entry(probe, world_state=1, orient=orient, palette=p + 1)
                for flip in [1, -1]:
                    self._palette_flip(replay_pose, state, orient, flip, entry)

    def _palette_flip(self, replay_pose, state, orient, flip, entry):
        X, LEVEL = _REPLAY_X, _REPLAY_LEVEL
        replay_frame, pose = replay_pose.frame, replay_pose.pose
        probe = replay_frame.probe
        slot = {'act': replay_frame.source, 'kind': pose['kind'], 'frame': replay_frame.expect, 'paletteState': state,
                'tick': 0, 'sourceX': X, 'sourceY': LEVEL, 'flipX': flip < 0, 'flipY': bool(orient)}
        reference = _reference(pose, slot)
        expected, fault = ([], 1) if reference is None else (reference, 0)
        got_fault, comps = self.T.lookup_draw(entry, 0, {'enabled': False})
        drawn = _drawn_of(comps, flip, LEVEL)
        if got_fault != fault or drawn != expected:
            raise ValueError(f'AIZ native replay differs for act {probe.act} {replay_frame.kind} frame '
                             f'{js_string(probe.frame)} palette {state} orient {orient} flip {flip}: table '
                             f'{_drawn_text(got_fault, drawn)} vs reference {_expected_text(fault, expected)}')
        self.cases += 1
        self.faults += fault

    # one (state, orientation, facing) block: palette ticks over a period dry, submerged, & (unflipped) every water cut
    # from one above the pose's first to two past its bottom; returns its (cases, faults)
    def _block(self, replay_pose, state, orient, flip, entry):
        X, LEVEL = _REPLAY_X, _REPLAY_LEVEL
        replay_frame, pose, wet = replay_pose.frame, replay_pose.pose, replay_pose.wet
        probe = replay_frame.probe
        orientation = 'flipped' if orient else 'normal'
        pivot_y = pose['height'] - pose['pivot']['y'] if orient else pose['pivot']['y']
        first_cut = ((wet or {}).get(orientation) or {}).get('firstCut')
        first_cut = -16 if first_cut is None else first_cut
        water_cases = [(tick, {'enabled': False}) for tick in range(replay_pose.period)]
        water_cases.append((0, {'enabled': True, 'submerged': True, 'level': LEVEL}))
        if flip == 1:
            water_cases.extend((0, {'enabled': True, 'submerged': False, 'level': LEVEL, 'cut': first_cut - 1 + i})
                               for i in range(pose['height'] - first_cut + 2))
        cases = faults = 0
        for tick, water in water_cases:
            source_y = LEVEL if 'cut' not in water else LEVEL + pivot_y - water['cut']
            slot = {'act': replay_frame.source, 'kind': pose['kind'], 'frame': replay_frame.expect,
                    'paletteState': 'normal', 'scene': state['name'], 'tick': tick, 'sourceX': X, 'sourceY': source_y,
                    'flipX': flip < 0, 'flipY': bool(orient)}
            if water['enabled']:
                slot['water'] = {'enabled': True, 'level': LEVEL, 'fullScreenWet': water['submerged']}
            expected, fault = _reference(pose, slot), 0
            if expected is None and water['enabled']:
                slot.pop('water')
                dry = _reference(pose, slot)
                fault = 1 if water['submerged'] or water['cut'] < pose['height'] else 0
                expected = [] if dry is None else dry
                if dry is None:
                    fault = 1
            elif expected is None:
                expected, fault = [], 1
            got_fault, comps = self.T.lookup_draw(entry, tick, {**water, 'y': -source_y})
            drawn = _drawn_of(comps, flip, source_y)
            if got_fault != fault or drawn != expected:
                raise ValueError(f'AIZ native replay differs for act {probe.act} {replay_frame.kind}'
                                 f'{" (high pieces)" if probe.split else ""} frame {js_string(probe.frame)} state '
                                 f'{state["name"]} {orientation} flip {flip} tick {tick} water {js_dumps(water)}: '
                                 f'table {_drawn_text(got_fault, drawn)} vs reference '
                                 f'{_expected_text(fault, expected)}')
            cases += 1
            faults += fault
        return cases, faults


# a sheet's frames to replay as (frame, stage ticks, expected frame): the clock's four frames, & a collected ring's
# sparkle frames 4-7, which draw as they are; else each frame from two before the first to two past the last
def _frame_tests(variant, frames):
    first, last = min(frames), max(frames)
    if variant == 'clock':
        return [*[(0, ticks, math.floor(ticks / 8) % 4) for ticks in [0, 8, 16, 24]],
                *[(frame, 0, frame) for frame in range(4, 8)]]
    tests = []
    for i in range(last - first + 5):
        frame = first - 2 + i
        expect = first if frame < 0 or frame > last or frame not in frames else frame
        tests.append((frame, 0, expect))
    return tests


# a lookup's components as the reference's (page, costume, x, y, direction) tuples, placed at a facing & source y
def _drawn_of(comps, flip, source_y):
    return [(c[0], c[1] - 1, _REPLAY_X + c[2] * flip, source_y + c[3], 90 * flip * c[4]) for c in comps]


# js's strict === against a number: a bool never equals one
def _is(value, number):
    return _is_number(value) and value == number


# the pass replay: every (priority word, bit) a row or pool state can draw, alone & in pairs, w/ sonic absent, low or
# high & w/ or w/o a high plane pixel, painted as the frame paints them, must show the VDP's pixel
# detail: zones/angel-island/docs/NOTES.md#_pass_replay
# * one case differs & is counted, never thrown: a low sprite ahead of a high one masks it on the VDP, which the
# painter can't (low sprite > high sprite > high plane > low sprite is a cycle)
def _pass_replay(T):
    classes = {}

    def add_class(word, high):
        classes[js_string(word) + ':' + js_string(high)] = {'word': word, 'high': high}

    for i, k in enumerate(T.row_sheet):
        if k > 0:
            add_class(T.row_priority[i], T.row_high[i])
    for i, k in enumerate(T.state_sheet):
        if k:
            add_class(T.state_priority[i], 0)
            add_class(T.state_priority[i], 1)
    for word in EFFECT_PRIORITY:
        add_class(word, 0)
        add_class(word, 1)
    for part in T.parts:
        add_class(part['priority'], part['high'])
    sprites_list = list(classes.values())

    # the runtime's bucket (floor(word / $80) + 2 clamped, + 9 when high), its pass & its place in that pass
    def place_of(sprite):
        b = min(LEVELS, max(1, math.floor(sprite['word'] / 128) + 2)) + (LEVELS if sprite['high'] else 0)
        pass_ = next(p for p, buckets in enumerate(PASS_BUCKETS) if b in buckets)
        return pass_, PASS_BUCKETS[pass_].index(b)

    counts = {'cases': 0, 'masked': 0}
    pairs = [*[[a] for a in sprites_list], *[[a, b] for a in sprites_list for b in sprites_list]]
    for sonic in [None, 0, 1]:
        for plane in [0, 1]:
            for pair in pairs:
                # natives in slot order; sonic leads his level
                natives = [{**sprite, 'slot': slot, 'id': 'row' + str(slot)} for slot, sprite in enumerate(pair)]
                player = [] if sonic is None else [{'word': PLAYER_PRIORITY, 'high': sonic, 'slot': -1, 'id': 'sonic'}]
                sprites = sorted([*natives, *player], key=lambda s: (_level_of(s['word']), s['slot']))
                winner = sprites[0]
                vdp = winner['id'] if js_truthy(winner['high']) or not plane else 'plane'

                # back to front: a pass's buckets in order, later slots first within one
                def painted_pass(p):
                    placed = [(place_of(n), n) for n in natives]
                    inside = sorted(((place, n) for place, n in placed if place[0] == p), key=lambda pn: (pn[0][1], -pn[1]['slot']))
                    return [n['id'] for _, n in inside]

                band, group = ['plane'] if plane else [], [n['id'] for n in player]
                high_band = [*painted_pass(1), *band, *painted_pass(2)]
                order = ['low', *painted_pass(0), *([*high_band, *group] if sonic else [*group, *high_band]), *painted_pass(3)]
                painted = order[-1]
                counts['cases'] += 1
                if painted == vdp:
                    continue
                if not js_truthy(winner['high']) and any(js_truthy(s['high']) for s in sprites):
                    counts['masked'] += 1
                else:
                    raise ValueError(f'AIZ native pass replay: {js_dumps(sprites)} w/ plane {plane} paints {painted}, the VDP shows {vdp}')
    return {'classes': [{'word': c['word'], 'high': c['high'], 'pass': _pass_of(c['word'], c['high'])} for c in sprites_list],
            **counts}


# the coverage: every visible row draws a pose in each of its acts (its starting frame, normal scene), a placed y-flip
# or a down spring has a flipped orientation there, & no page passes its costume ceiling
def _coverage(T, *, rows, row_ranges, library):
    def acts_of(i):
        acts = []
        for act in [1, 2]:
            span = row_ranges.get('act' + str(act))
            if span and span['start'] <= i + 1 < span['start'] + span['count']:
                acts.append(act)
        return acts

    for i, row in enumerate(rows):
        k = T.row_sheet[i]
        if k < 0 or (not _is(row.get('visible'), 1) and k == 0):
            continue
        if k == 0:
            raise ValueError(f'row {i + 1} ({row["kind"]}) is visible but has no native pose')
        for act in acts_of(i):
            s = (act - 1) * T.K + k - 1
            if not T.sheet_acts[s]:
                raise ValueError(f'row {i + 1} ({row["kind"]}) is visible but has no native pose in act {act}')
            frame = 0 if k == T.clock_sheet else row.get('frame')
            frame = 0 if frame is None else frame
            if frame < 0 or frame > T.sheet_max[s]:
                frame = T.sheet_first[s]
            pose = T.pose_list[T.frame_pose[T.sheet_base[s] + frame]]
            normal = pose['dry'].get('normal') or {}
            if not js_truthy(normal.get('normal')):
                raise ValueError(f'row {i + 1} ({row["kind"]}) is visible but has no native pose in the normal scene')
            flipped = _is(row.get('flip_y'), -1) or (k == T.spring_sheet and (_is(row.get('state'), 2) or _is(row.get('state'), 4)))
            if flipped and not js_truthy(normal.get('flipped')):
                raise ValueError(f'row {i + 1} ({row["kind"]}) is y-flipped but {pose["key"]} has no flipped native orientation')
    pages = []
    for page in library['pages']:
        if page['target'] not in TARGETS:
            continue
        _check_page(page, library)
        pages.append({'name': page['name'], 'images': len(page['images']), 'reserved': library['reservationsPerPage']})
    return {'pages': pages}


def _check_page(page, library):
    images = len(page['images'])
    if images > library['pageCapacity'] or images + library['reservationsPerPage'] > COSTUME_CEILING:
        raise ValueError('AIZ native page exceeds the retained costume ceiling: ' + page['name'])


# every giant ring's pose box (its tallest formed or flash frame) ends above its act's water line at its x; act 2's
# line drops to the latch's from its left edge on (the source's AIZ2 water)
def _giant_ring_reach(*, rows, spans, library):
    # js's Math.max of nothing is -Infinity
    reach = max((pose['height'] - pose['pivot']['y'] for pose in library['poses'] if pose['kind'].startswith('giant-ring')),
                default=-math.inf)

    def line(act, x):
        water = manifest['water'][js_string(act)]
        latch = water.get('latch')
        if latch and x >= latch['fromLeft']:
            return latch['y']
        levels = [level for level in water['levels'] if level['fromLeft'] <= x]
        return water.get('top') if not levels or levels[-1].get('y') is None else levels[-1]['y']

    checked = []
    for act, span in js_entries(spans):
        act = int(act)
        for r in range(span['objects'][0], span['objects'][1] + 1):
            row = rows[r - 1]
            if row['kind'] != 'special-ring':
                continue
            bottom, water = -row['y'] + reach, line(act, row['x'])
            if bottom > water:
                raise ValueError(f'giant ring row {r} (act {act}) reaches y {js_string(bottom)}, past the water line '
                                 f'{js_string(water)}: its sprite draws dry art only')
            checked.append({'act': act, 'row': r, 'bottom': bottom, 'water': water})
    return checked


DISPATCH = ('nonwait baton: each page has one receiver hat per pass start and per slot (its nth run of the frame); the '
            'owner page stamps its run then broadcasts the next run\'s page and slot; four passes a frame number their runs '
            'on from one another, each ends on its own message')
ORDER = ('priority buckets back to front (rings, then source levels 0-7), later obj_slots first within a bucket; low rows '
         'behind sonic in pass 0, low rows in front of him in pass 1 (first in the high band), high rows behind him in pass '
         '2 (last in the high band), high rows in front of him in pass 3 (after the band and the player group)')


def _sheet_name(sheet):
    return sheet['kind'] + ('' if sheet['variant'] == '' else '@' + js_string(sheet['variant']))


# the OBJECT stamp field (engine/objects/runtime.py ObjectStamp) over the merged family draw policy; rows bucket by source
# priority word & bit, each pass walks its buckets back to front
# detail: zones/angel-island/docs/NOTES.md#native_stamp
def native_stamp(*, catalog, acts, policy: NativeDrawPolicy | None = None) -> Callable[[dict], ObjectStamp]:
    library, merged = _library_of(catalog), _merge_policy({} if policy is None else policy)

    def stamp(c):
        return _Stamp(c, catalog=catalog, library=library, acts=acts, merged=merged).build()

    return stamp


class _Stamp:
    """One build's native draw: its tables, checks and the row, begin & end block lists."""

    def __init__(self, c, *, catalog, library, acts, merged):
        self.c, self.library, self.merged = c, library, merged
        rows, row_ranges = c['rows'], c['rowRanges']
        self.wdy = c['wdy']
        self.T = T = _Tables(catalog=catalog, library=library, acts=acts, rows=rows, row_ranges=row_ranges, policy=merged)
        self.pages = _coverage(T, rows=rows, row_ranges=row_ranges, library=library)['pages']
        self.giant_rings = _giant_ring_reach(rows=rows, spans=c['spans'], library=library)
        self.replayed, self.passes = _Replay(T).run(acts), _pass_replay(T)
        self.tables = _TableSet()
        self.palettes, self.parts, self.screens = 1 in T.sheet_palette, T.parts, 1 in T.row_screen
        self.page_ids = _native_page_ids(library)
        # player 1's 1-up face (native_oneup.py), a characters build only
        twins = oneup_twins(catalog=catalog, library=library, view=c['view'], ceiling=COSTUME_CEILING)
        self.oneup = OneupSwap(twins, T, library) if twins else None
        if self.oneup is not None and not self.oneup.count:
            self.oneup = None

    def g(self, name):
        return get(name, _r('row'))

    def pull(self, dest, id, index):
        return self.tables.pull(dest, id, index)

    def declare_tables(self):
        T, data = self.T, self.tables.data
        data('row_sheet', T.row_sheet)
        data(NATIVE_PRIORITY[len(PREFIX):], T.row_priority)
        data(NATIVE_HIGH[len(PREFIX):], T.row_high)
        data('state_sheet', T.state_sheet)
        data('state_priority', T.state_priority)
        data('state_high', T.state_high)
        data('sheet_base', T.sheet_base)
        data('sheet_first', T.sheet_first)
        data('sheet_max', T.sheet_max)
        data('frame_pose', T.frame_pose)
        data('scene_of_state', T.scene_of_state)
        data('entry_of', T.entry_of)
        data('pose_high', T.pose_high)
        data('sheet_mixed', T.sheet_mixed)
        entries = T.entries[1:]
        data('e_base', [e['base'] for e in entries])
        data('e_water', [e['water'] for e in entries])
        data('e_bank_first', [e['bankFirst'] for e in entries])
        data('e_bank_count', [len(e['banks']) for e in entries])
        data('e_bank_list', T.bank_list)
        data('bank_start', [b['start'] for b in T.banks[1:]])
        data('bank_period', [b['period'] for b in T.banks[1:]])
        data('bank_frames', T.bank_frames)
        for field, name in [['wet', 'w_wet'], ['full', 'w_full'], ['firstCut', 'w_first_cut'], ['height', 'w_height'],
                            ['pivotY', 'w_pivot']]:
            data(name, [w[field] for w in T.waters[1:]])
        data('w_patch_start', [w['patchStart'] for w in T.waters[1:]])
        data('patches', T.patches)
        for f, field in enumerate(['page', 'costume', 'dx', 'dy', 'dir']):
            data('c_' + field, [record[f] for record in T.components[1:]])
        if self.palettes:
            data('sheet_palette', T.sheet_palette)
            data('palette_scene', T.palette_scene)
        if self.screens:
            data('row_screen', T.row_screen)

    def declarations(self):
        runtime_lists = ['order', 'comps', 'q_costume', 'q_x', 'q_y', 'q_dir', 'run_page', 'run_start', 'run_end',
                         *['level_' + str(b + 1) for b in range(BUCKETS)]]
        scalars = ['k', 'p', 'b', 'h', 'i', 'n', 'row', 'state', 'frame', 'sheet', 'base', 'max', 'first', 'pose', 'scene',
                   'orient', 'entry', 'water', 'wet', 'cut', 'height', 'pivot', 'comp', 'bank', 'bank_i', 'bank_n', 'bank_at',
                   'bank_len', 'ci', 'page', 'last_page', 'dx', 'stamps', 'runs', 'faults', 'run', 'cursor', 'end', 'pass',
                   'pass_first', 'm', 'split', 'ball', 'at_x', 'at_y']
        if self.palettes:
            scalars.extend(['palette', 'pscene', 'rscene'])
        if self.parts:
            scalars.extend(['part', 'part_row'])
        if self.screens:
            scalars.extend(['cam_x', 'cam_y', 'screen'])
        messages = [*PASS_COMPLETE, *[start_message(page, p) for page in self.page_ids for p in range(len(PASS_COMPLETE))],
                    *[run_message(page, slot + 1) for page in self.page_ids for slot in range(NATIVE_PAGE_RUNS)]]
        return [
            *self.tables.declarations, *[list_(_f(name), []) for name in runtime_lists], *[scalar(_f(name)) for name in scalars],
            *([list_(id, [0 for _ in self.parts]) for id in NATIVE_PART.values()] if self.parts else []),
            *[{'id': id, 'kind': 'broadcast', 'name': id} for id in messages],
            # the dispatch's: each run's slot on its page, each page's runs so far this frame (by page id) & the next run's
            # page & slot
            list_(_f('run_slot'), []), list_(_f('page_runs'), [0 for _ in range(max(self.page_ids))]),
            scalar(_f('next_page')), scalar(_f('next_slot')),
            *(self.oneup.declarations() if self.oneup else []),
        ], [*runtime_lists, 'run_slot']

    # a state-drawn row's state-table index; a state past the table draws nothing
    def state_index(self, k):
        return (0 - k - 1) * self.T.state_count + (_r('state') + 1)

    def state_ok(self):
        return ~(_r('state') < 0) & (_r('state') < self.T.state_count)

    # * the bucket append is a binary branch on b, so a row costs five tests whatever its bucket
    def bucket(self, start, end):
        if start == end:
            return append(_f('level_' + str(start)), V.obj_row)
        middle = (start + end) // 2
        return when(~(_r('b') > middle), self.bucket(start, middle), else_=self.bucket(middle + 1, end))

    def row_blocks(self):
        T, pull = self.T, self.pull
        # the starpost ball of the walked row (pass 0's bucketing)
        ball = starpost_ball(V.obj_row)
        state_drawn = [
            set_(_f('state'), get('state', V.obj_row)),
            when(self.state_ok(), [pull('p', 'state_priority', self.state_index(_r('k'))),
                                   pull('h', 'state_high', self.state_index(_r('k')))],
                 else_=[_put('p', DEFAULT_PRIORITY), _put('h', 0)]),
            # a pool row's own word overrides its state's once an effect spawn sets one (effectHigh)
            when(~(item(NATIVE_PRIORITY, V.obj_row) < 0), [_put('p', item(NATIVE_PRIORITY, V.obj_row))]),
            # a pool row's own bit is set only by effectHigh, for an effect that inherits its spawner's art_tile
            when(item(NATIVE_HIGH, V.obj_row).eq(1), [_put('h', 1)]),
        ]
        mixed = when((_r('k') > 0) & _r('h').eq(0), [
            pull('m', 'sheet_mixed', _r('k')),
            when(_r('m').eq(1), [change(_f('b'), LEVELS), self.bucket(1, BUCKETS)]),
        ]) if 1 in T.sheet_mixed else []
        # a touched post's ball (engine/objects/kinds.py starpost_ball) joins its own level's low bucket as the negated post
        # row, so it draws over the $280 post & under sonic
        post_ball = when(_r('k').eq(T.checkpoint_sheet), [
            when(ball['shown'], [append(_f('level_' + str(_level_of(BALL_PRIORITY))), 0 - V.obj_row)]),
        ]) if T.checkpoint_sheet else []
        # the part row's lit parts join their own buckets after it, so at its level they sit behind it, as the children of
        # a later slot do
        lit_parts = when(V.obj_row.eq(V[NATIVE_PART_ROW]), [
            when(item(NATIVE_PART['on'], i + 1).eq(1), [
                append(_f('level_' + str(_level_of(part['priority']) + (LEVELS if part['high'] else 0))), V.obj_row + (i + 1) * PART_BASE),
            ]) for i, part in enumerate(self.parts)
        ]) if self.parts else []
        return [
            pull('k', 'row_sheet', V.obj_row),
            when(_r('k') < 0, state_drawn, else_=[pull('p', 'priority', V.obj_row), pull('h', 'high', V.obj_row)]),
            _put('b', floor(_r('p') / 128) + 2), when(_r('b') < 1, [_put('b', 1)]), when(_r('b') > LEVELS, [_put('b', LEVELS)]),
            when(_r('h').eq(1), [change(_f('b'), LEVELS)]),
            self.bucket(1, BUCKETS),
            # a low row of a mixed sheet also joins its level's high bucket, for its high pieces
            mixed,
            post_ball,
            lit_parts,
        ]

    def draws(self, kind):
        k = next((k for k, sheet in enumerate(self.T.sheets) if sheet is not None and sheet['kind'] == kind and sheet['variant'] == ''), -1)
        # the literal on the left takes the explicit eq
        return _r('k').eq(k) if k > 0 else eq(1, 0)

    def flipped_test(self):
        T, g = self.T, self.g
        rules = []
        for rule in self.merged['flipped']:
            result = rule(c=self.c, get=g, draws=self.draws)
            rules.extend(value for value in (result if isinstance(result, list) else [result]) if js_truthy(value))
        spring = [_r('k').eq(T.spring_sheet) & (g('state').eq(2) | g('state').eq(4))] if T.spring_sheet else []
        tests = [g('flip_y').eq(-1), *spring, *rules]
        test = tests[0]
        for other in tests[1:]:
            test = test | other
        return test

    # one row's components in source order: the full-screen wet image alone, or the dry base, its banks & the water patch
    def components(self):
        T, pull = self.T, self.pull
        keep = [when(_r('comp') > 0, [append(_f('comps'), _r('comp'))])]
        # a 1-up pose's base, full-screen wet image & patches swap to player 1's face (native_oneup.py)
        oneup = self.oneup
        swap = oneup.base_swap(_f('comp')) if oneup else []
        patch_at = _r('base') + (_r('cut') - _r('first')) + 1
        patch_swap = oneup.patch_swap(patch_at, _f('comp')) if oneup else []

        def dry_comps():
            banks = [
                pull('bank_i', 'e_bank_first', _r('entry')), pull('bank_n', 'e_bank_count', _r('entry')), repeat(_r('bank_n'), [
                    pull('bank', 'e_bank_list', _r('bank_i')), pull('bank_at', 'bank_start', _r('bank')),
                    pull('bank_len', 'bank_period', _r('bank')),
                    pull('comp', 'bank_frames', _r('bank_at') + V.aiz_world_palette_ticks % _r('bank_len')), keep,
                    change(_f('bank_i'), 1),
                ]),
            ] if len(T.banks) > 1 else []
            return [pull('comp', 'e_base', _r('entry')), swap, keep, banks]

        water_patch = when(_r('cut') < _r('height'), [when(_r('wet').eq(1), [
            pull('first', 'w_first_cut', _r('water')), when(_r('cut') < _r('first'), [_put('cut', _r('first'))]),
            pull('base', 'w_patch_start', _r('water')), pull('comp', 'patches', patch_at), patch_swap, keep,
        ], else_=[change(_f('faults'), 1)])])
        return [
            clear(_f('comps')), pull('water', 'e_water', _r('entry')), pull('wet', 'w_wet', _r('water')),
            when(V.aiz_world_water_enabled & V.aiz_world_submerged, [
                when(_r('wet').eq(1), [pull('comp', 'w_full', _r('water')), swap, keep], else_=[change(_f('faults'), 1), dry_comps()]),
            ], else_=[
                dry_comps(),
                when(V.aiz_world_water_enabled, [
                    pull('height', 'w_height', _r('water')), pull('pivot', 'w_pivot', _r('water')),
                    _put('cut', V.aiz_world_water - floor(0 - _r('at_y')) + _r('pivot')),
                    water_patch,
                ]),
            ]),
        ]

    # one component record field into a scalar; a 1-up twin's (native_oneup.py) reads the swap's lists
    def comp_field(self, dest, field):
        normal = self.pull(dest, 'c_' + field, _r('comp'))
        return normal if self.oneup is None else self.oneup.field(_f(dest), field, normal, _f('comp'))

    # each component joins the queue; a page change opens a new run
    def emit(self):
        pull, g = self.comp_field, self.g
        camera_x = _r('cam_x') if self.screens else V.camera_x
        camera_y = _r('cam_y') if self.screens else V.camera_y
        return [_put('ci', 1), repeat(length(_f('comps')), [
            _put('comp', item(_f('comps'), _r('ci'))), pull('page', 'page'),
            when(~_r('page').eq(_r('last_page')), [
                when(length(_f('run_end')) < _r('runs'), [append(_f('run_end'), length(_f('q_costume')))]),
                append(_f('run_page'), _r('page')), append(_f('run_start'), length(_f('q_costume')) + 1), change(_f('runs'), 1),
                _put('last_page', _r('page')),
                replace(_f('page_runs'), _r('page'), item(_f('page_runs'), _r('page')) + 1),
                append(_f('run_slot'), item(_f('page_runs'), _r('page'))),
            ]),
            pull('dx', 'costume'), append(_f('q_costume'), _r('dx')),
            pull('dx', 'dx'), append(_f('q_x'), _r('at_x') + _r('dx') * g('flip') - camera_x),
            pull('dx', 'dy'), append(_f('q_y'), self.wdy(_r('at_y') - _r('dx') - camera_y)),
            pull('dx', 'dir'), append(_f('q_dir'), 90 * g('flip') * _r('dx')),
            change(_f('ci'), 1),
        ])]

    # a negated row is its post's ball: the post's sheet at frame 2 & the ball's place, in the post's facing (no act
    # places a flipped post; the source ball is never flipped)
    # a part's entry is its row + part * PART_BASE: the row's sheet & facing at the part's place & frame
    def resolve(self, flipped_test, components, emit):
        T, pull, g, parts, checkpoint = self.T, self.pull, self.g, self.parts, self.T.checkpoint_sheet
        # the starpost ball of the resolved row
        ball_at = starpost_ball(_r('row'))
        scene_name = 'rscene' if self.palettes else 'scene'
        entry_index = (_r('pose') - 1) * (len(T.scenes) * 2) + (_r(scene_name) - 1) * 2 + (_r('orient') + 1)
        palette_scene = [
            _put('rscene', _r('scene')),
            when(V[NATIVE_PALETTE] > 0, [pull('m', 'sheet_palette', _r('k')), when(_r('m').eq(1), [_put('rscene', _r('pscene'))])]),
        ] if self.palettes else []
        drawn = [
            _put('frame', g('frame')),
            when(_r('ball').eq(1), [_put('frame', BALL_FRAME)]) if checkpoint else [],
            when(_r('part') > 0, [_put('frame', item(NATIVE_PART['frame'], _r('part')))]) if parts else [],
            # a layout ring runs the clock, but its sparkle (frames 4-7, engine/objects/runtime.py _ring_sparkle) its own frame
            when(_r('k').eq(T.clock_sheet), [
                when(_r('frame') < 4, [_put('frame', floor(V.stage_ticks / 8) % 4)]),
            ]) if T.clock_sheet else [],
            _put('sheet', (V.s3k_act - 1) * T.K + _r('k')),
            pull('base', 'sheet_base', _r('sheet')), pull('max', 'sheet_max', _r('sheet')), pull('first', 'sheet_first', _r('sheet')),
            when((_r('frame') < 0) | (_r('frame') > _r('max')), [_put('frame', _r('first'))]),
            pull('pose', 'frame_pose', _r('base') + _r('frame') + 1),
            when(_r('split').eq(1), [pull('pose', 'pose_high', _r('pose'))]),
            when(_r('pose') > 0, [
                _put('orient', 0), when(flipped_test, [_put('orient', 1)]),
                # a palette kind draws NATIVE_PALETTE's state over the world scene
                palette_scene,
                pull('entry', 'entry_of', entry_index),
                # the wider ship view reaches arena logs outside the repeating $4600-$47ff plane window
                # keep their rows alive; release and respawn restore drawing through the existing scroll flag
                when(_r('entry') > 0, [when(~(V.s3k_act.eq(2) & V.s3k_autoscroll & self.draws('still-sprite') &
                                            (g('x') > 0x47ff)), [components, emit])],
                     else_=[change(_f('faults'), 1)]),
            ]),
        ]
        return [
            [_put('part', 0), when(_r('row') > PART_BASE - 1, [
                _put('part', floor(_r('row') / PART_BASE)), _put('row', _r('row') - _r('part') * PART_BASE),
            ])] if parts else [],
            [_put('ball', 0), when(_r('row') < 0, [_put('row', 0 - _r('row')), _put('ball', 1)])] if checkpoint else [],
            _put('at_x', g('x')), _put('at_y', g('y')),
            when(_r('ball').eq(1), [_put('at_x', ball_at['x']), _put('at_y', ball_at['y'])]) if checkpoint else [],
            [_put('cam_x', V.camera_x), _put('cam_y', V.camera_y), pull('screen', 'row_screen', _r('row')),
             when(_r('screen').eq(1), [_put('cam_x', 0), _put('cam_y', 0)])] if self.screens else [],
            # a part stamps at its offset from the row's drawn place (boss.py place_parts)
            when(_r('part') > 0, [change(_f('at_x'), item(NATIVE_PART['x'], _r('part'))),
                                  change(_f('at_y'), item(NATIVE_PART['y'], _r('part')))]) if parts else [],
            pull('k', 'row_sheet', _r('row')),
            # a low sheet row in a high pass is there for its pose's high pieces
            _put('split', 0),
            when((_r('k') > 0) & (_r('pass') > 1), [when(item(NATIVE_HIGH, _r('row')).eq(0), [_put('split', 1)])]) if 1 in T.sheet_mixed else [],
            # only the rising icon can submit an inactive monitor. keep its frame, but draw the whole high pose
            when(self.draws('monitor') & g('active').eq(0), [
                _put('k', T.icon_sheet), _put('split', 0),
                _put('at_y', icon_y(L.obj_monitor_rows.index_of(_r('row')), self.c['view']['interpolated'])),
            ]),
            when(_r('k') < 0, [set_(_f('state'), g('state')),
                               when(self.state_ok(), [pull('k', 'state_sheet', self.state_index(_r('k')))], else_=[_put('k', 0)])]),
            when(_r('k') > 0, drawn, else_=[change(_f('faults'), 1)]),
        ]

    # the pass's first run goes to its page's start receiver for the pass
    def start(self):
        rest = None
        for p in range(len(PASS_COMPLETE) - 1, -1, -1):
            branch = _page_branch(sorted(self.page_ids), lambda page, p=p: broadcast(start_message(page, p)))
            rest = [branch] if rest is None else [when(_r('pass').eq(p), [branch], else_=rest)]
        return [_set_run(_r('pass_first')), _put('next_page', item(_f('run_page'), _r('run'))), rest]

    def build(self):
        T = self.T
        self.declare_tables()
        declarations, runtime_lists = self.declarations()
        if T.checkpoint_sheet:
            for act in [1, 2]:
                source = T.sheet_acts[(act - 1) * T.K + T.checkpoint_sheet - 1]
                if source and BALL_FRAME not in T.frames_of(source, 'checkpoint'):
                    raise ValueError('AIZ native draw has no starpost ball frame ' + str(BALL_FRAME))
        row = self.row_blocks()
        # pass 0 starts the frame: it empties the queue, the runs, the page slots & the buckets its walk fills for all four
        # passes; every pass opens its own runs, numbered on from the frame's earlier passes' & each on its page's next
        # slot, so no receiver runs twice a frame
        frame_lists = [name for name in runtime_lists if name not in ('order', 'comps')]
        begin = [
            _put('pass', V.obj_draw_pass), clear(_f('order')), clear(_f('comps')),
            when(_r('pass').eq(0), [*[clear(_f(name)) for name in frame_lists], _put('runs', 0), _put('stamps', 0),
                                    *[replace(_f('page_runs'), page, 0) for page in self.page_ids]]),
            _put('last_page', 0), _put('pass_first', _r('runs') + 1),
        ]
        resolve = self.resolve(self.flipped_test(), self.components(), self.emit())

        # the pass's message: the game resumes the frame from it
        def done():
            return _pass_complete(_r('pass'))

        def walk_buckets(buckets):
            walked = []
            for b in buckets:
                level = _f('level_' + str(b))
                walked.append([_put('i', length(level)), repeat(length(level), [append(_f('order'), item(level, _r('i'))), change(_f('i'), -1)])])
            return walked

        palettes = self.palettes
        end = [
            # counting sort: the pass's back bucket first, each bucket's rows from its last slot to its first
            [when(_r('pass').eq(p), walk_buckets(buckets)) for p, buckets in enumerate(PASS_BUCKETS)],
            # the high sprite band behind the player carries the rising screen
            when(_r('pass').eq(2) & V.mode_active.eq(1), [
                _put('i', 1), repeat(L.obj_monitor_rows.length, [
                    append(_f('order'), L.obj_monitor_rows[_r('i')]), change(_f('i'), 1),
                ]),
            ]),
            self.pull('scene', 'scene_of_state', (V.s3k_act - 1) * T.max_states + V.aiz_world_state),
            when(V[NATIVE_PALETTE] > 0, [self.pull('pscene', 'palette_scene', V[NATIVE_PALETTE])]) if palettes else [],
            _put('n', 1), repeat(length(_f('order')), [_put('row', item(_f('order'), _r('n'))), resolve, change(_f('n'), 1)]),
            when(length(_f('run_end')) < _r('runs'), [append(_f('run_end'), length(_f('q_costume')))]),
            _put('stamps', length(_f('q_costume'))),
            # * every pass hands off: an empty pass (every pass outside play) completes at once, and one whose first run is
            # past the last ordinal (the frame's earlier passes overflowed) counts a fault & completes
            when(_r('runs') < _r('pass_first'), done(), else_=[
                when(_r('pass_first') > NATIVE_RUNS, [change(_f('faults'), 1), done()], else_=self.start()),
            ]),
        ]
        items = self.tables.items
        sheets = T.sheets[1:]
        metadata = {
            'representation': self.library.get('representation'), 'dispatch': DISPATCH, 'order': ORDER,
            'runOrdinals': NATIVE_RUNS, 'pageRuns': NATIVE_PAGE_RUNS,
            'hats': len(self.pages) * (len(PASS_COMPLETE) + NATIVE_PAGE_RUNS),
            'sheets': [_sheet_name(sheet) for sheet in sheets], 'poses': len(T.pose_list) - 1, 'entries': len(T.entries) - 1,
            'components': len(T.components) - 1, 'banks': len(T.banks) - 1, 'waterRecords': len(T.waters) - 1,
            'patchItems': len(T.patches), 'listItems': sum(len(values) for values in items.values()),
            'lists': {id: len(values) for id, values in items.items()},
            'declarations': len(declarations), 'fallbacks': T.fallbacks, 'scenes': T.scenes, 'stateClasses': T.classes,
            'replay': self.replayed, 'passes': self.passes, 'pages': self.pages, 'giantRings': self.giant_rings,
            'palette': {'states': T.palette_states, 'sheets': [sheet['kind'] for k, sheet in enumerate(sheets) if T.sheet_palette[k]]},
            'parts': T.parts, 'highRows': sum(T.row_high),
            'mixedSheets': [_sheet_name(sheet) for k, sheet in enumerate(sheets) if T.sheet_mixed[k]],
            'highStates': [T.classes[i // T.state_count] + ':' + str(i % T.state_count)
                           for i, k in enumerate(T.state_sheet) if k and T.state_high[i]],
            'controls': {'stamps': _f('stamps'), 'runs': _f('runs'), 'faults': _f('faults'), 'priority': NATIVE_PRIORITY,
                         'high': NATIVE_HIGH},
        }
        return {'declarations': declarations, 'begin': begin, 'row': row, 'end': end, 'metadata': metadata}


# Obj_Explosion & a bouncing ring's sparkle take over the object's slot, art_tile & all, so an effect slot inherits
# the spawner's bit for effect types 3 & 4 & a scattered ring's sparkle takes loc_1A7C2's priority $80
# detail: zones/angel-island/docs/NOTES.md#EFFECT_PRIORITY
EFFECT_PRIORITY = read_table('zones/angel-island/assets/tables/objects-native_draw.json', 'EFFECT_PRIORITY', list, 1)


def effect_high():
    slot = V.obj_projectile_slot
    return [
        when(V.obj_effect_type.eq(3) | V.obj_effect_type.eq(4), [replace(NATIVE_HIGH, slot, item(NATIVE_HIGH, V.obj_i))],
             else_=[replace(NATIVE_HIGH, V.obj_projectile_slot, 0)]),
        when(V.obj_effect_type.eq(3) & get('kind', V.obj_i).eq('scattered-ring'),
             [replace(NATIVE_PRIORITY, V.obj_projectile_slot, EFFECT_PRIORITY[0])],
             else_=[replace(NATIVE_PRIORITY, V.obj_projectile_slot, -1)]),
    ]


def projectile_high():
    return [replace(NATIVE_HIGH, V.obj_projectile_slot, 0), replace(NATIVE_PRIORITY, V.obj_projectile_slot, -1)]


# the OBJECT drawPasses field: pass 0's walk on objects_render buckets every live row for all four passes, so the later
# passes walk no rows and only resolve their buckets & run their batons
def native_passes(c=None):
    passes = [[NATIVE_LOW_FRONT_RENDER, 1], [NATIVE_HIGH_RENDER, 2], [NATIVE_FRONT_RENDER, 3]]
    return {
        'condition': V.obj_draw_pass.eq(0),
        'after': [receive(_f('objects_pass_' + str(pass_)), message, [V.obj_draw_pass.set(pass_), call('s3k_objects_draw')])
                  for message, pass_ in passes],
    }


def _object_records(catalog):
    act2 = catalog.get('act2')
    return {record['name']: record for record in [*catalog['objects'], *(act2.get('objects') or [] if act2 else [])]}


# the four ordered native pages: each holds the blank (costume 1, so a catalog costume n is number n + 1), its images &
# the fence the build appends, and its own receivers, one per pass start & per slot, each stamping run aiz_native_run
def native_pages(*, catalog, view, blank=None):
    library = _library_of(catalog)
    if not js_truthy(blank):
        raise ValueError('AIZ native pages need the presentation blank as costume 1')
    records = _object_records(catalog)
    draw, targets, media = stamper(view), [], []
    page_ids = _native_page_ids(library)
    # a characters build's 1-up twins follow their page's own images (native_oneup.py)
    twins = oneup_twins(catalog=catalog, library=library, view=view, ceiling=COSTUME_CEILING)
    for page in library['pages']:
        if page['target'] not in TARGETS:
            continue
        _check_page(page, library)
        entries = []
        for name in page['images']:
            record = records.get(name)
            if record is None:
                raise ValueError('AIZ native page has missing image ' + name)
            entries.append(record)
        if twins and page['id'] == twins['page']:
            entries.extend(twins['entries'])
        page_id = js_string(page['id'])
        proc, next_proc = _f('stamp_page_' + page_id), _f('next_page_' + page_id)

        # the sender sets aiz_native_run before it broadcasts, so a receiver's run is the one its message names; the last
        # ordinal's run completes the pass, counting a fault when the frame opened more
        next_run = procedure(next_proc, [
            when(_r('run') < NATIVE_RUNS, [
                when(_r('run') < _r('runs'), [_set_run(_r('run') + 1), _dispatch_run(page_ids)],
                     else_=[_pass_complete(_r('pass'))]),
            ], else_=[when(_r('runs') > NATIVE_RUNS, [change(_f('faults'), 1)]), _pass_complete(_r('pass'))]),
        ])
        receivers = [
            *[(_f('page_' + page_id + '_start_' + str(p)), start_message(page['id'], p)) for p in range(len(PASS_COMPLETE))],
            *[(_f('page_' + page_id + '_run_' + str(slot)), run_message(page['id'], slot))
              for slot in range(1, NATIVE_PAGE_RUNS + 1)],
        ]

        stamp_run = procedure(proc, [
            _put('cursor', item(_f('run_start'), _r('run'))), _put('end', item(_f('run_end'), _r('run'))),
            until(_r('cursor') > _r('end'), [
                block('motion_pointindirection', {'DIRECTION': item(_f('q_dir'), _r('cursor'))}),
                draw(item(_f('q_x'), _r('cursor')), item(_f('q_y'), _r('cursor')), item(_f('q_costume'), _r('cursor'))),
                change(_f('cursor'), 1),
            ]),
        ])
        targets.append({
            'id': _f('page_' + page_id), 'name': page['name'],
            'properties': {'visible': False, 'size': 200, 'rotationStyle': 'left-right'},
            'procedures': [stamp_run, next_run],
            'scripts': [receive(id, message, [call(proc), call(next_proc)]) for id, message in receivers],
        })
        media.append({'targetName': page['name'], 'entries': [blank, *entries], 'bitmapResolution': 2})
    names = [target['name'] for target in targets]
    return {'declarations': [], 'targets': targets, 'media': media, 'fencedTargets': names if view['fencing'] else [],
            'compactTargets': names}


# the engine giant-ring sprite's art: the dry normal-scene bases of giant-ring 0-11 & giant-ring-flash 0-3, each
# record's pivot moved by its source-local offset, so the sprite's left-right flip mirrors about the source origin
def giant_ring_art(catalog):
    library = _library_of(catalog)
    records = _object_records(catalog)
    poses = {}
    for pose in library['poses']:
        poses.setdefault((pose['act'], pose['kind'], pose['frame']), pose)
    art = []
    for kind, count in [['giant-ring', 12], ['giant-ring-flash', 4]]:
        for frame in range(count):
            one, two = poses.get((1, kind, frame)), poses.get((2, kind, frame))

            def normal_base(pose):
                normal = ((pose['dry'].get('normal') or {}).get('normal') or {}) if pose is not None else {}
                return normal.get('base')

            base = normal_base(one)
            if not js_truthy(base):
                raise ValueError(f'AIZ giant ring art has no dry {kind} frame {frame}')
            if two is not None and js_dumps(normal_base(two)) != js_dumps(base):
                raise ValueError(f'AIZ giant ring {kind} frame {frame} differs between the acts')
            if js_truthy(base.get('stampFlipX')) or js_truthy(base.get('stampFlipY')):
                raise ValueError(f'AIZ giant ring {kind} frame {frame} is a flipped stamp')
            record = records.get(base['image'])
            if record is None:
                raise ValueError('AIZ giant ring art names missing record ' + js_string(base['image']))
            pivot = {'x': record['pivot']['x'] - base['sourceLocalOffset']['x'],
                     'y': record['pivot']['y'] - base['sourceLocalOffset']['y']}
            if pivot['x'] != one['pivot']['x'] or pivot['y'] != one['pivot']['y']:
                raise ValueError(f'AIZ giant ring {kind} frame {frame} folds to pivot {js_string(pivot["x"])},'
                                 f'{js_string(pivot["y"])}, not its pose\'s')
            art.append({**record, 'kind': kind, 'frame': frame, 'pivot': pivot})
    return art
