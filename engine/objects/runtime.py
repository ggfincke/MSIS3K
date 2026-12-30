# engine/objects/runtime.py
# run a zone's original object & ring placements & stamp the rows near the camera

from engine.core.tables import read_table
import hashlib
import math as pymath
import operator
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import reduce
from pathlib import Path
from typing import TYPE_CHECKING, NotRequired, TypedDict

from engine.player import assist, super_forms, tails
from engine.objects import monitor
from engine.core.acts import act_dir, dispatch_act
from engine.core.maps import zone_maps
from engine.objects.animals import ANIMAL_KIND, animal_rows, animal_state_kinds, create_animals
from engine.core.animate import flicker
from engine.core.blocks import (HISTORICAL, L, V, add, block, broadcast, call, clamp, costume, floor, held, list_, math,
                           nest_and_procedure, or_, procedure, receive, repeat, scalar, stamp, stop, sub, until, when)
from scratch_agent.procedures import define, number_param
from engine.player.characters import CHAR, characters_live, source_radius
from engine.player.knuckles import SLIDE
from engine.core.fence import placer
from engine.objects.giant_ring import create_giant_ring
from engine.core.js_compat import (coalesce, js_and, js_dumps, js_entries, js_loads, js_string, js_truthy, keyed,
                              ordered_unique)
from engine.objects.dispatch import (KindDispatch, _inputs, _list_id, _literal,
                                     _variable_id, check_kind_writes, list_writes, statement_nodes)
from engine.objects.draw import SLOTS_PER_FRAME, draw_alias_of, object_draw_tables, wet_cuts
from engine.objects.kinds import (BOSS_STATE, CARRIER_STATE, default_boss_state, default_carrier, draw_position,
                                 engine_kinds, starpost_ball)
from engine.objects.rows import abs_, all_, any_, by_act, damage, get, near, on_screen, put, standing_carry
from engine.objects.terrain import FLOOR, OBJECT_TERRAIN, object_tile_point
from engine.presentation.raster import png, read_png
from engine.player.tiles import ray_probe
from engine.world.terrain import art_list

if TYPE_CHECKING:
    from engine.core.blocks import Block
    from engine.objects.draw import DrawPolicy

# the decoded directories are relative to the repo root
ROOT = Path(__file__).resolve().parents[2]


# a scratch.mit.edu archive (tools/build/build.mjs enforces site === (tier === 'site'))
def is_site(view):
    return view['runtimeTarget']['runtime'] == 'scratch-official'


# define a typed warp custom block under msis3's historical boolean policy (zones import it here for the layer rule)
def define_block(id, parts, body=None, *, warp=True, comment=None):
    return define(id, parts, body, warp=warp, comment=comment, builder=HISTORICAL)


# step row obj_i by its velocity, sharing one warp block on site builds
def row_step(site=False):
    return [call('s3k_object_step')] if site else [put('x', get('x') + get('vx')), put('y', get('y') + get('vy'))]


# damage sonic from row obj_i's x, sharing one warp block on site builds
def row_damage(site=False):
    return [call('s3k_object_damage')] if site else damage()


# a descriptor hook's answer, or None where the zone leaves the hook out (holder.field?.(...))
def _call(holder, field, *args, **kwargs):
    hook = holder.get(field)
    return None if hook is None else hook(*args, **kwargs)


# a fragment field's blocks for c, or [] where the zone leaves it out (zone.field?.(c) ?? [])
def _fragment(holder, field, c):
    return coalesce(_call(holder, field, c), [])


# js's unary minus: -0 for a zero, which python's int negation cannot make
def _negate(n):
    return -float(n) if n == 0 else -n


# ToNumber for an operand of a bit op: a number as is, a boolean as 0 or 1, a numeric string by its value, anything
# else (undefined, null, other strings) as 0 or NaN, which ToInt32 takes to 0 alike
def _number(value):
    if isinstance(value, (bool, int, float)):
        return int(value) if isinstance(value, bool) else value
    if isinstance(value, str):
        try:
            return float(value.strip() or 0)
        except ValueError:
            return 0
    return 0


# Object.is on the values a row column holds: -0 apart from 0, NaN equal to itself, booleans apart from numbers
def _same_value(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if a != a or b != b:
            return a != a and b != b
        return a == b and (a != 0 or pymath.copysign(1, a) == pymath.copysign(1, b))
    return type(a) is type(b) and a == b


# [blocks].flat(Infinity).length > 0: a fragment w/ any entry at all, falsy ones included (no filter(Boolean))
def _some(blocks):
    if isinstance(blocks, (list, tuple)):
        return any(not isinstance(b, (list, tuple)) or _some(b) for b in blocks)
    return True


# an act's original object & ring placements from its directory under the zone's decoded root (engine/core/acts.py act_dir),
# w/ the act's entries of the zone's placement patches applied (read_placement_patches)
def read_placements(decoded, act, patches=None):
    def source(name):
        return js_loads((ROOT / act_dir(decoded, act) / name).read_text(encoding='utf-8'))

    placements = {'objects': source('objects.json'), 'rings': source('rings.json')}
    for patch in patches or []:
        if patch['act'] != act:
            continue
        rows = placements[patch['list']]
        index = patch['index']
        o = rows[index] if 0 <= index < len(rows) else None
        # * each patch names the placement it expects, so a re-decode that moves the source rows fails here
        if o is None or [o['x'], o['y']] != patch['at'] or (patch['list'] == 'objects' and o.get('index') != index):
            raise ValueError(f"placement patch act {act} {patch['list']} {index} does not find its placement at "
                             f"{patch['at']}")
        rows[index] = ({**o, 'x': patch['to'][0], 'y': patch['to'][1]} if 'to' in patch else
                       {**o, 'parked': True, 'reason': patch.get('reason')})
    return placements


# a zone's placement patches (zones/<id>/placement-patches.json, opt-in): the source placements a zone corrects on
# purpose, each w/ its reason. a patch moves a placement (to) or parks it (park), which keeps its row, so the row
# numbers & the pin stay, but the row starts & reloads inactive: it never draws, touches or pays
def read_placement_patches(zone_id):
    path = ROOT / 'zones' / zone_id / 'placement-patches.json'
    if not path.exists():
        return []
    patches = js_loads(path.read_text(encoding='utf-8'))['patches']
    for patch in patches:
        if set(patch) - {'act', 'list', 'index', 'at', 'to', 'park', 'reason'} or patch['list'] not in ('objects', 'rings') \
                or ('to' in patch) == js_truthy(patch.get('park')) or not js_truthy(patch.get('reason')):
            raise ValueError(f'{path.name} entry {js_dumps(patch)} needs act, list, index, at, a reason & to or park')
    return patches


# * the row pin (a zone's rows.pin.json): tapes & expect blocks name rows by number, so a change that adds, drops or
# moves a row fails the compose; re-pin w/ engine/compose.py --write-pin (row_pin_text writes, _check_row_pin compares)

# a field as js's string concatenation reads it: a missing one is 'undefined'
def _text(holder, key):
    return js_string(holder[key]) if key in holder else 'undefined'


# Array.prototype.join: null & undefined (None) join as ''
def _join(values, separator):
    return separator.join('' if value is None else js_string(value) for value in values)


def _pinned_rows(rows):
    return [_text(row, 'kind') + ' ' + _text(row, 'source') for row in rows]


def _pin_sha(found):
    return hashlib.sha256('\n'.join(found).encode('utf-8')).hexdigest()


def read_row_pin(url):
    return js_loads(Path(url).read_text(encoding='utf-8'))


def row_pin_text(rows, acts):
    found = _pinned_rows(rows)
    return ('{\n"schemaVersion": 1,\n"acts": [' + _join(acts, ', ') + '],\n"count": '
            + str(len(found)) + ',\n"sha256": "' + _pin_sha(found) + '",\n"rows": [\n'
            + ',\n'.join(js_dumps(row) for row in found) + '\n]\n}\n')


def _check_row_pin(rows, pin, manifest):
    name, id = _text(manifest, 'name'), _text(manifest, 'id')
    if pin['sha256'] != _pin_sha(pin['rows']):
        raise ValueError(name + " rows.pin.json is inconsistent: its sha256 is not its rows'; re-pin deliberately w/ "
                         'uv run --locked --project "$SA3_TOOLKIT" python engine/compose.py --write-pin ' + id)
    found = _pinned_rows(rows)
    if pin['sha256'] == _pin_sha(found):
        return
    pinned = pin['rows']
    at = next((i for i, row in enumerate(found) if i >= len(pinned) or row != pinned[i]), -1)

    # a list's entry at `at` or 'none' past either end (js reads list[-1] as undefined)
    def entry(rows_text, i):
        return rows_text[i] if 0 <= i < len(rows_text) and rows_text[i] is not None else 'none'

    raise ValueError(f'{name} object rows differ from rows.pin.json at row {at + 1} ({entry(pinned, at)} -> '
                     f'{entry(found, at)}; {js_string(pin["count"])} -> {len(found)} rows): rows are frozen; re-pin '
                     f'deliberately w/ uv run --locked --project "$SA3_TOOLKIT" python engine/compose.py --write-pin {id}')


# the engine kinds that never draw, the solid kinds that stop sonic on every face, and the face hazards that share the
# spring & spike sweep; a zone's own sets join these
_INVISIBLE_KINDS = ['path', 'invisible-block', 'hurt', 'hurt-h', 'hurt-v', 'special-ring', 'unsupported']
_ENGINE_SOLID_KINDS = ['monitor', 'invisible-block']
_ENGINE_FACE_KINDS = ['spring', 'spikes', 'hurt-h', 'hurt-v']
# the pools & paths keep their rows when the window leaves them; a zone's retained test joins this
_RETAINED_KINDS = {'projectile', 'scattered-ring', 'path'}


def _sq(n):
    return n * n


# the face a spring or spike row is active on (2 right, 3 bottom, 4 left; the caller's default is 1, the top), from
# read(name), its row's field; the sweep and the contact pass both read it
def _spring_face(read):
    return [
        when(read('state').eq(1), [V.obj_face_active.set(2), when(read('flip').eq(-1), [V.obj_face_active.set(4)])]),
        when(any_(read('state').eq(2), read('state').eq(4)), [V.obj_face_active.set(3)]),
    ]


def _spike_face(read):
    return [
        when(~(read('frame') < 4), [V.obj_face_active.set(4), when(read('flip').eq(-1), [V.obj_face_active.set(2)])]),
        when(read('flip_y').eq(-1), [V.obj_face_active.set(3)]),
    ]


# standing on an object's top at y on row clears airborne state like a tile landing
# * RideObject_SetRide runs Player_TouchFloor only out of the air, so a rider grounded at the substep's start (each
# substep lands a stander again) keeps his ball
def _land_on(y, row):
    return [
        V.player_y.set(y), V.grounded.set(1), V.surface_angle.set(0), V.ground_speed.set(V.vx), V.vy.set(0),
        V.obj_standing.set(row), V.air_action_used.set(0), V.air_boost_used.set(0), V.stomp_active.set(0),
        V.homing_active.set(0),
        when(~V.s3k_step_was_grounded, [V.rolling.set(held('down') & (abs_(V.ground_speed) > 0.7))]),
        V.jump_cut_possible.set(0), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
    ]


# an object sunk into the floor steps up a pixel at a time, at most 16, until the point radius below its centre is no
# floor on the main path; get_y() reads its y & put_y(y) writes it
# * the caller's reporters may be literals, so the arithmetic stays explicit
def settle_on_floor(get_y, put_y, radius):
    return repeat(16, [
        V.s3k_probe_y.set(sub(get_y(), radius)), object_tile_point(FLOOR),
        when(V.s3k_probe_solid, [put_y(add(floor(get_y()), 1))]),
    ])


# the zone's own hold state (its poseReset) clears first
def _reset_pose(zone_holds):
    return [
        zone_holds, V.obj_player_pose.set(''), V.obj_player_pose_ticks.set(0), V.obj_player_pose_facing.set(V.facing),
        V.obj_player_pose_object.set(0), V.obj_player_anchor_x.set(V.player_x), V.obj_player_anchor_y.set(V.player_y),
    ]


# a zone's poses hold sonic to an object row w/ a facing & an anchor
def hold_pose(name, row, face, anchor_x, anchor_y):
    return [
        V.obj_player_pose.set(name), V.obj_player_pose_object.set(row), V.obj_player_pose_facing.set(face),
        V.obj_player_anchor_x.set(anchor_x), V.obj_player_anchor_y.set(anchor_y),
    ]


# a fragment field: the objects context c -> the blocks (or procedures, rows) the runtime splices where the zone's code
# sits, or None for none
type ObjectFragment = Callable[[dict], list | None]


# a module field's result (machinery, boss, story & boss2)
class ObjectModule(TypedDict):
    declarations: list
    procedures: list
    # the boss slot's hit points, which each objects_reset starts w/
    hp: NotRequired[int]
    # true when the zone's carrier sets obj_tunnel_previous for rides that skip TouchResponse
    touchless: NotRequired[bool]


# the zone's extra draw passes: the row test and the receivers before & after pass 0's
class DrawPasses(TypedDict, total=False):
    condition: Block
    before: list
    after: list


class ObjectStamp(TypedDict):
    """A stamping zone's own per-row draw, which replaces the costume table (engine/NOTES.md#create_objects)."""

    # where the draw table's lists would go, after the row columns
    declarations: list
    # first in every s3k_objects_draw call, before the mode test
    begin: list
    # each live row of the pass, in place of the costume table's blocks
    row: list
    # last in every call, after the mode test
    end: list
    # the receipt's drawTable
    metadata: dict


class ObjectDescriptor(TypedDict, total=False):
    """A zone's object descriptor (OBJECT_FIELDS, js keys); every field is optional and any other key throws.

    Where each fragment runs & what the module fields fall back on: engine/NOTES.md#create_objects.
    """

    # placement id -> kind
    kinds: dict[int | str, str]
    enemies: list[str]
    invisible: list[str]
    # joined w/ the engine's
    solidKinds: list[str]
    # joined w/ the engine's
    faceKinds: list[str]
    # face kinds whose top spans the box plus sonic's width (SolidObjectFull's d1)
    fullTopKinds: list[str]
    # face kind -> its SolidObjSloped2 height map, one top height per 2 px across the box plus sonic's width
    faceSlopes: dict[str, list[int]]
    # joined w/ the engine's
    platformKinds: list[str]
    # kinds homing may target beside enemies, springs & monitors
    targetKinds: list[str]
    draw: DrawPolicy
    # (c) -> extra receipt fields
    metadata: Callable[[dict], dict | None]
    # (o, act, state) -> a placement's kind, or None to skip it
    kindOf: Callable[[dict, int, dict], str | None]
    # a skipped or deliberately inactive placement needs its own source-backed reason
    nonGameplay: Callable[[dict, int], str | None]
    # name the procedure that handles the kind or writes its fixed row
    behavior: dict[str, str]
    # per-kind world positions before contacts, or custom hit rules for super tails' birds
    positions: dict[str, Callable]
    tileLayer: dict
    ringRelease: ObjectFragment
    birdTargets: Callable[[dict], dict]
    # initRow(row, o, act, rows=, assets=) may push rows that precede the row
    initRow: Callable[..., None]
    # childRows(row, o, act, rows=) may push rows that follow it
    childRows: Callable[..., None]
    pools: ObjectFragment
    # act 2 builds only
    tailRows: ObjectFragment
    # row -> its [left, right] x span, or None for the engine's
    reach: Callable[[dict], list | None]
    # (row, rows) -> whether the row never resets when the window leaves it
    retained: Callable[[dict, list[dict]], bool]
    # (copies, zeros): checks the columns obj_rows_fill rebuilds
    checkFill: Callable[[list[str], list[str]], None]
    # (c), once the rows exist -> c['z']
    setup: Callable[[dict], dict | None]
    declarationsAfterSprings: ObjectFragment
    # engine/objects/cutscene_knuckles.py knuckles_state
    knuckles: dict[str, list]
    machinery: Callable[[dict], ObjectModule]
    poses: ObjectFragment
    homeResets: ObjectFragment
    resetState: ObjectFragment
    poseReset: ObjectFragment
    resetTail: ObjectFragment
    spawnProjectile: ObjectFragment
    # (c) -> condition under which s3k_spawn_projectile emits sfx_projectile, or None for always
    projectileSfx: Callable[[dict], Block | None]
    spawnEffectHead: ObjectFragment
    spawnEffectTail: ObjectFragment
    proceduresAfterEffects: ObjectFragment
    enemyMotion: ObjectFragment
    machineryContactP2: ObjectFragment
    platformCrushContact: ObjectFragment
    platformBottomContact: ObjectFragment
    platformTopContact: Callable[[dict, object, object], object]
    platformSideContact: ObjectFragment
    machineryContact: ObjectFragment
    # (c, K), K being engine_kinds
    machineryMotion: Callable[[dict, dict], list]
    boss: Callable[[dict], ObjectModule]
    respawnHead: ObjectFragment
    respawnTail: ObjectFragment
    rowEach: ObjectFragment
    projectileHead: ObjectFragment
    projectileTail: ObjectFragment
    nearMotion: ObjectFragment
    afterWindow: ObjectFragment
    platformContactHead: ObjectFragment
    # wrap a confirmed platform landing when a zone needs the incoming player state
    platformLanding: Callable[[dict, list], list]
    story: Callable[[dict], ObjectModule | None]
    targetExclusions: ObjectFragment
    recheckTargetExclusions: bool
    boss2: Callable[[dict], ObjectModule | None]
    proceduresAfterContacts: ObjectFragment
    damageKinds: ObjectFragment
    contactsHead: ObjectFragment
    enemyContact: ObjectFragment
    # the cpu sidekick's pass runs this in enemyContact's place where the zone sets it (a touch that keeps its player)
    enemyContactP2: ObjectFragment
    contactsDrop: ObjectFragment
    afterContacts: ObjectFragment
    # detached boss hazards can reach the sidekick even when their parent is out of his contact box
    afterContactsP2: ObjectFragment
    drawPasses: Callable[[dict], DrawPasses | None]
    # row -> truthy for the rows drawPasses sends to the front pass (the build-time obj_front column)
    front: Callable[[dict], object]
    # (c) -> fields added to the result
    zoneRows: Callable[[dict], dict | None]
    stamp: Callable[[dict], ObjectStamp | None]
    # the byte_2C7BA pair [{type, art}, {type, art}] (engine/objects/animals.py)
    animals: list[dict]


# every field an object descriptor may set (ObjectDescriptor); any other throws
# * three are push slots that add whole entries where they sit: declarationsAfterSprings (after the spring profiles),
# proceduresAfterEffects (after s3k_spawn_effect) & proceduresAfterContacts (after the contact pass)
OBJECT_FIELDS = (
    'kinds', 'enemies', 'invisible', 'solidKinds', 'faceKinds', 'fullTopKinds', 'faceSlopes', 'platformKinds',
    'targetKinds', 'draw', 'metadata',
    'kindOf', 'nonGameplay', 'behavior', 'positions', 'tileLayer', 'ringRelease', 'birdTargets',
    'initRow', 'childRows', 'pools', 'tailRows', 'reach', 'retained', 'checkFill', 'setup',
    'declarationsAfterSprings', 'knuckles', 'machinery', 'poses', 'homeResets', 'resetState', 'poseReset', 'resetTail',
    'spawnProjectile', 'projectileSfx', 'spawnEffectHead', 'spawnEffectTail', 'proceduresAfterEffects',
    'enemyMotion', 'machineryContact', 'machineryContactP2', 'machineryMotion', 'boss', 'respawnHead', 'respawnTail',
    'rowEach', 'platformSideContact', 'platformBottomContact', 'platformCrushContact', 'platformTopContact',
    'projectileHead', 'projectileTail', 'nearMotion',
    'afterWindow', 'platformContactHead', 'platformLanding', 'story', 'targetExclusions', 'recheckTargetExclusions',
    'boss2', 'proceduresAfterContacts',
    'damageKinds', 'contactsHead', 'enemyContact', 'enemyContactP2', 'contactsDrop', 'afterContacts', 'afterContactsP2',
    'drawPasses', 'front', 'zoneRows', 'stamp', 'animals',
)

# the fragment fields join_families concatenates as they are, each family's blocks (or conditions, procedures) in order
_FAMILY_FRAGMENTS = [
    'rowEach', 'nearMotion', 'resetTail', 'respawnHead', 'respawnTail', 'poses', 'afterWindow', 'platformContactHead',
    'spawnProjectile', 'spawnEffectHead', 'spawnEffectTail', 'projectileHead', 'projectileTail', 'enemyMotion',
    'enemyContact', 'machineryContact', 'machineryContactP2', 'contactsDrop', 'afterContacts', 'afterContactsP2', 'damageKinds',
    'targetExclusions',
    'proceduresAfterEffects', 'proceduresAfterContacts',
]
# every field a family may set: the descriptor's sets & hooks, its travel & motion kinds, & the fragments
_FAMILY_FIELDS = [
    'kinds', 'enemies', 'invisible', 'solidKinds', 'faceKinds', 'faceSlopes', 'platformKinds', 'targetKinds',
    'motionKinds', 'travel', 'initRow', 'childRows', 'retained', 'machineryMotion', 'homeResets',
    'declarationsAfterSprings', *_FAMILY_FRAGMENTS,
]


# a motion gate: the machinery motion behind one read of a per-kind flag list
class MotionGate(TypedDict):
    # (c) -> the flag list's declaration, which the zone places
    declaration: Callable[[dict], object]
    # (c, K) -> the engine's checkpoint & spring, then the families' motion, behind the gate
    machineryMotion: Callable[[dict, dict], list]


class JoinedFamilies(TypedDict):
    """The families join_families joined; initRow, childRows & retained run each family's."""

    # merged over base
    kinds: dict[int | str, str]
    # (field) -> a fragment field's blocks from every family
    concat: Callable[[str], ObjectFragment]
    # (field) -> a data set from every family w/o repeats
    union: Callable[[str], list]
    # kind -> its rows' extra reach
    travel: dict[str, int]
    faceSlopes: dict[str, list[int]]
    # the descriptor's data sets: the unions & faceSlopes
    sets: ObjectDescriptor
    initRow: Callable[..., None]
    childRows: Callable[..., None]
    retained: Callable[[dict, list[dict]], bool]
    # (c, K) -> each family's machinery motion blocks, one entry per family
    machineryMotion: Callable[[dict, dict], list]
    # row -> its x span widened by its kind's travel (a path's by its range)
    reach: Callable[[dict], list]
    # (list_id) -> the gate over the engine's checkpoint & spring & the families' motionKinds
    motionGate: Callable[[str], MotionGate]
    # the fragment fields the zone takes, as concat leaves them
    fragments: dict[str, ObjectFragment]


# a zone's object families (each a partial descriptor) joined field by field in the families' order: kinds merged over
# base (an id w/ two kinds throws), data sets unioned, hooks & fragments run each family's on context(c) (the engine's
# c w/ what the zone adds); a field no family may set throws
# * initRow & childRows pass their row context on as keywords, as ObjectDescriptor's do
def join_families(families, *, kinds=None, context=None) -> JoinedFamilies:
    base = {} if kinds is None else kinds
    for family in families:
        for field, _ in js_entries(family):
            if field not in _FAMILY_FIELDS:
                raise ValueError('Unknown object family field ' + js_string(field))
    joined_kinds = dict(base)
    for family in families:
        for id, kind in js_entries(coalesce(family.get('kinds'), {})):
            if js_truthy(keyed(joined_kinds, id)):
                raise ValueError('Object id ' + js_string(id) + ' has two kinds')
            joined_kinds[id] = kind
    return _FamilyJoin(families, context).joined(joined_kinds)


class _FamilyJoin:
    """One join_families run, whose joined hooks & sets share the families & the zone's context."""

    def __init__(self, families, context):
        self.families = families
        self.context = (lambda c: c) if context is None else context
        self.travel, self.face_slopes = {}, {}
        for family in families:
            self.travel.update(coalesce(family.get('travel'), {}))
            self.face_slopes.update(coalesce(family.get('faceSlopes'), {}))

    # [result].flat() per family: a list's entries join, anything else is one entry; a family w/o the field is skipped,
    # context and all
    def concat(self, field):
        def fragment(c):
            blocks = []
            for family in self.families:
                hook = family.get(field)
                result = [] if hook is None else coalesce(hook(self.context(c)), [])
                if isinstance(result, (list, tuple)):
                    blocks.extend(result)
                else:
                    blocks.append(result)
            return blocks

        return fragment

    def union(self, field):
        values = []
        for family in self.families:
            value = coalesce(family.get(field), [])
            if isinstance(value, (list, tuple)):
                values.extend(value)
            else:
                values.append(value)
        return ordered_unique(values)

    # each family's machinery motion blocks as one entry (a family w/o any gives [])
    def machinery_motion(self, c, K):
        motions = []
        for family in self.families:
            hook = family.get('machineryMotion')
            motions.append([] if hook is None else coalesce(hook(self.context(c), K), []))
        return motions

    def init_row(self, row, o, act, **row_context):
        for family in self.families:
            _call(family, 'initRow', row, o, act, **row_context)

    def child_rows(self, row, o, act, **row_context):
        for family in self.families:
            _call(family, 'childRows', row, o, act, **row_context)

    def retained(self, row, rows):
        return any(js_truthy(_call(family, 'retained', row, rows)) for family in self.families)

    def reach(self, row):
        extra = self.travel.get(row['kind'])
        if extra is None:
            extra = row['range'] if row['kind'] == 'path' else 0
        return [row['home_x'] - row['width'] - extra, row['home_x'] + row['width'] + extra]

    # * the gate is a per-kind flag list read by the kind's number, not a search of the kind names
    def motion_gate(self, list_id):
        def gated_motion(c, K):
            return [when(c['inKinds'](list_id), [
                K['checkpoint']['motion'](c), K['spring']['motion'](c), *self.machinery_motion(c, K),
            ])]

        return {
            'declaration': lambda c: c['kindList'](list_id, ['checkpoint', 'spring', *self.union('motionKinds')]),
            'machineryMotion': gated_motion,
        }

    def joined(self, joined_kinds) -> JoinedFamilies:
        union = self.union
        return {
            'kinds': joined_kinds, 'concat': self.concat, 'union': union, 'travel': self.travel,
            'faceSlopes': self.face_slopes,
            'sets': {
                'enemies': union('enemies'), 'solidKinds': union('solidKinds'), 'faceKinds': union('faceKinds'),
                'faceSlopes': self.face_slopes, 'platformKinds': union('platformKinds'),
                'targetKinds': union('targetKinds'), 'invisible': union('invisible'),
            },
            'initRow': self.init_row, 'childRows': self.child_rows, 'retained': self.retained,
            'machineryMotion': self.machinery_motion, 'reach': self.reach, 'motionGate': self.motion_gate,
            'fragments': {field: self.concat(field) for field in _FAMILY_FRAGMENTS},
        }


# a placement id's kind in the zone's kinds, which js keys by string (a python twin may key by int)
def _kind_of_id(kinds, id):
    return coalesce(keyed(kinds, id), 'unsupported')


# the obj_* columns, in declaration order; the home_ columns hold each row's layout state, which s3k_object_home
# restores; kind_id is the kind's number (engine/objects/dispatch.py) & win_roaming is 1 while the row may be in
# obj_win_roam, so a row entering the window skips the roam list's search when it is 0
_COLUMNS = [
    'home_x', 'home_y', 'home_flip', 'home_frame', 'home_state', 'kind', 'kind_id', 'x', 'y', 'origin_x', 'origin_y',
    'subtype', 'flip', 'flip_y', 'active', 'cooldown', 'state', 'timer', 'frame', 'vx', 'vy', 'dx', 'dy', 'parent',
    'enemy', 'visible', 'width', 'top', 'range', 'contact_face', 'contact_tick', 'sheet', 'is_platform', 'is_solid',
    'is_face', 'is_target', 'win_roaming',
]
# the runtime's scalars, in declaration order
_VARIABLES = [
    'obj_i', 'obj_j', 'obj_n', 'obj_current_kind', 'obj_current_kind_id', 'obj_player_dx', 'obj_player_dy',
    'obj_distance', 'obj_ax', 'obj_ay', 'obj_phase', 'obj_new_x', 'obj_new_y', 'obj_ray_step', 'obj_ray_blocked',
    'obj_ray_count', 'obj_ray_dx', 'obj_ray_dy', 'obj_ray_empty', 'obj_target_best', 'obj_target_score', 'obj_aim_y',
    'obj_aim_length',
    'obj_projectile_slot',
    'obj_standing', 'obj_platform_i', 'obj_platform_row', 'obj_platform_top', 'obj_trigger_bits', 'obj_previous_input',
    'obj_homing_hits', 'obj_enemy_defeats', 'obj_platform_ticks', 'obj_effect_type', 'obj_shield',
    's3k_player_priority', 'obj_checkpoint_priority', 'obj_checkpoint_number', 'obj_path_cursor', 'obj_path_saved_row', 'obj_path_side',
    'obj_path_plane', 'obj_solid_ox', 'obj_solid_oy', 'obj_solid_dy',
]
_RING_SCALARS = ['obj_ring_row', 'obj_ring_count', 'obj_ring_spawned', 'obj_ring_recovered', 'obj_ring_ticks',
                 'obj_ring_accum', 'obj_ring_floor_y', 'obj_ring_step_y', 'obj_ring_saved_plane']
_FACE_SCALARS = ['obj_face_row', 'obj_face_kind', 'obj_face_result', 'obj_face_active', 'obj_face_dx', 'obj_face_dy',
                 'obj_face_step_x', 'obj_face_step_y', 'obj_face_half_x', 'obj_face_top_x', 'obj_face_top',
                 'obj_face_bottom', 'obj_face_ox', 'obj_face_oy', 'obj_face_time', 'obj_face_best', 'obj_face_x',
                 'obj_face_y', 'obj_face_index', 'obj_face_n']
_POSE_SCALARS = ['obj_player_pose', 'obj_player_pose_ticks', 'obj_player_pose_facing', 'obj_player_pose_object',
                 'obj_player_anchor_x', 'obj_player_anchor_y', 'obj_previous_pose', 'obj_previous_pose_object']
# skdisasm's $288 seed emits mirrored pairs at speed 4, then repeats the spokes at speed 2
_RING_SPOKES = read_table('assets/tables/engine-objects-runtime.json', '_RING_SPOKES', list, 8)
_RING_VELOCITIES = [pair for scale in (1, .5) for x, y in _RING_SPOKES for pair in ((x * scale, y * scale),
                                                                                      (-x * scale, y * scale))]
# the original byte_21D78/byte_21D94 diagonal spring faces, one height per 2 px
_SPRING_UP_PROFILE = read_table('assets/tables/engine-objects-runtime.json', '_SPRING_UP_PROFILE', list, 28)
_SPRING_DOWN_PROFILE = read_table('assets/tables/engine-objects-runtime.json', '_SPRING_DOWN_PROFILE', list, 28)


def create_objects(*, zone: ObjectDescriptor | None = None, manifest, view, acts, placements=None,  # noqa: PLR0913
                   assets=None, act2_assets=None, pin=None, tier=None, art_root=None, oneup=None, bird_art=None):
    """Builds the object runtime for one zone: the obj_* row table, the camera window, engine kinds, contacts & draw.

    `placements` holds each act's read_placements result by act number, and `pin` (opt-in) is the zone's row pin, which
    a build holding its acts must match. `oneup` is the catalog's oneUp section (player 1's 1-up face). Zones & tools
    call it w/ these keywords, hence the noqa. More on the hooks & params: engine/NOTES.md#create_objects.
    """
    objects = _ObjectsBuilder(zone, manifest, view, acts, placements, bird_art)
    return objects.build(assets, act2_assets, pin, tier, art_root, oneup)


class _ObjectsBuilder:
    """One create_objects run, whose steps share the zone, the rows & the context c the zone's hooks read.

    The steps keep create_objects' order, since the zone's hooks & the kind dispatch number what they emit as they
    are called.
    """

    def __init__(self, zone, manifest, view, acts, placements, bird_art=None):
        self.zone = {} if zone is None else zone
        self.placements = {} if placements is None else placements
        for key, _ in js_entries(self.zone):
            if key not in OBJECT_FIELDS:
                raise ValueError('Unknown object descriptor field ' + js_string(key))
        self.manifest, self.view, self.acts = manifest, view, acts
        zone_id = manifest['id']
        self.sk = super_forms.enabled(zone_id)
        self.birds = False
        self.bird_art = bird_art
        if self.sk:
            maps = [entry for entry in zone_maps(zone_id) if entry['act'] in acts]
            if not maps or [entry['act'] for entry in maps] != list(acts):
                raise ValueError(f'{zone_id} needs held internal maps in order, got {acts}')
            self.birds = any(2 in entry['modes'] for entry in maps)
        self.inverts = super_forms.inverted_zone(zone_id)
        self.layer = self.zone.get('tileLayer', {})
        self.wrap = 'wrapHeight' in self.layer or any(js_truthy(keyed(manifest['acts'], act).get('wrap')) for act in acts)
        self.period = self.layer.get('wrapHeight', V.s3k_wrap_px)
        self.path_wrap = self.wdy if self.sk and self.wrap else None
        self.place = placer(view)
        self.both = len(acts) > 1
        # the playable characters' sidekick (engine/player/characters.py), turbowarp only
        self.chars = characters_live(view)
        self.site = is_site(view)

    # the steps in order, then the result & its receipt
    def build(self, assets, act2_assets, pin, tier, art_root, oneup):  # noqa: PLR0913
        self._split_art(assets, act2_assets)
        self._read_sets()
        self._add_rows()
        self._window_tables()
        self._kind_helpers()
        self._art_frames()
        self._draw_tables()
        self._wet_cut(tier, art_root)
        self._oneup_art(oneup)
        self._fill_columns(pin)
        self._declare()
        self._head_procedures()
        self._home_and_reset()
        self._spawn_procedures()
        self._machinery_procedures()
        self._row_procedures()
        self._face_and_story_procedures()
        self._contact_procedures()
        self._finish_procedures()
        return self._result(self._objects_target())

    # a y difference across a wrapping act's seam: d - P*round(d/P) w/ P = s3k_wrap_px, the nearest of d's copies one
    # act height apart; an act that does not wrap has P = 1e9, which leaves d as it is
    def wdy(self, d):
        if not self.wrap:
            return d
        return sub(d, self.period * block('operator_round', {'NUM': d / self.period}))

    # |d| < r for a draw admission, which a wrapping act tests as (d + r) mod P < 2r w/o folding d first
    def within(self, d, r):
        return (d + r) % self.period < 2 * r if self.wrap else abs_(d) < r

    def has(self, act):
        return act in self.acts

    # the giant ring frames draw on their own sprite (engine/objects/giant_ring.py), so they never join the objects sprite's
    # costumes
    def _split_art(self, asset_input, act2_assets):
        asset_input = {} if asset_input is None else asset_input
        self.act2_assets = [] if act2_assets is None else act2_assets
        intake = asset_input if isinstance(asset_input, (list, tuple)) else coalesce(asset_input.get('objects'), [])
        self.giant_art = [a for a in intake if _giant_ring_art(a)]
        self.assets = [a for a in intake if not _giant_ring_art(a)]
        if self.birds:
            if self.bird_art is None:
                birds = [a for a in self.assets if a.get('kind') == 'super-tails-bird'
                         and not a.get('wet') and not a.get('paletteVariant')]
                self.bird_art = sorted(birds, key=lambda a: a['frame'])
            self.assets = [a for a in self.assets if a.get('kind') != 'super-tails-bird']
            frames = [a.get('frame', i) for i, a in enumerate(self.bird_art)]
            if frames != list(range(4 if self.inverts else 2)):
                raise ValueError('Super Tails needs both bird frames in order, plus both inverted frames in Death Egg')
        zone = self.zone
        # a stamping zone draws its rows itself, so the costume-table policy & any objects sprite art would go unread
        if js_truthy(zone.get('stamp')) and js_truthy(zone.get('draw')):
            raise ValueError('An object descriptor sets stamp or draw, not both')
        if js_truthy(zone.get('stamp')) and (self.assets or self.act2_assets):
            raise ValueError("A stamping object descriptor takes no object art but the giant ring's")

    # the zone's kind sets joined w/ the engine's, the empty row table & the context c
    def _read_sets(self):
        zone = self.zone
        self.kinds = coalesce(zone.get('kinds'), {})
        self.enemies = ordered_unique(coalesce(zone.get('enemies'), []))
        self.enemy_kinds = set(self.enemies)
        self.invisible = {*_INVISIBLE_KINDS, *coalesce(zone.get('invisible'), [])}
        self.solid_kinds = {*_ENGINE_SOLID_KINDS, *coalesce(zone.get('solidKinds'), [])}
        self.face_slopes = coalesce(zone.get('faceSlopes'), {})
        self.slope_kinds = [kind for kind, _ in js_entries(self.face_slopes)]
        self.face_kinds = {*_ENGINE_FACE_KINDS, *coalesce(zone.get('faceKinds'), []), *self.slope_kinds}
        self.full_top_kinds = coalesce(zone.get('fullTopKinds'), [])
        self.target_kinds = {'spring', 'monitor', *coalesce(zone.get('targetKinds'), [])}
        self.rows = []
        # each act's object & ring row spans, which the camera window walks
        self.spans = {}
        self.placements_by_map = {}
        self.positions = zone.get('positions', {})
        # what the zone's hooks & fragments read; it fills in as the rows & the runtime take shape; c['wdy'](d) folds a
        # zone kind's own y difference across a wrapping act's seam (identity in a build w/o one)
        self.c = {'view': self.view, 'acts': self.acts, 'has': self.has, 'both': self.both, 'site': self.site,
                  'rows': self.rows, 'spans': self.spans, 'place': self.place, 'wdy': self.wdy,
                  'gravity': V.s3k_gravity if self.inverts else 1, 'inverts': self.inverts, 'chars': self.chars,
                  'zoneId': self.manifest['id'], 'tileLayer': self.layer}
        # a parked placement's row (read_placement_patches) by number, which s3k_object_home keeps inactive
        self.parked_rows = []

    # ---- the row table: each act's placed objects & rings, the shared pools, act 2's rows & the zone's tail ----

    def _park(self, row):
        row['active'] = 0
        self.parked_rows.append(len(self.rows))

    # one placed object's row, or None where the zone's kindOf skips the placement
    def _placement_row(self, o, act, state):
        zone = self.zone
        kind = zone['kindOf'](o, act, state) if zone.get('kindOf') is not None else _kind_of_id(self.kinds, o['id'])
        if self.sk and kind == 'unsupported':
            raise ValueError(f"{self.manifest['id']} map {act} has unknown placement {o}")
        if kind is None:
            return None
        y = _negate(o['y'])
        row = {
            'kind': kind, 'x': o['x'], 'y': y, 'origin_x': o['x'], 'origin_y': y, 'subtype': o.get('subtype'),
            'flip': -1 if js_truthy(o.get('flipX')) else 1, 'flip_y': -1 if js_truthy(o.get('flipY')) else 1,
            'active': 1, 'cooldown': 0, 'state': 0, 'timer': 0, 'frame': 0, 'vx': 0, 'vy': 0, 'dx': 0, 'dy': 0,
            'parent': 0, 'enemy': 1 if kind in self.enemy_kinds else 0, 'visible': 0 if kind in self.invisible else 1,
            'width': 16, 'top': 8, 'range': 0, 'source': o.get('index'),
        }
        # a placement field js reads as undefined stays out of the row, as JSON.stringify & the pin text leave it
        for key, field in (('subtype', 'subtype'), ('source', 'index')):
            if field not in o:
                del row[key]
        init = engine_kinds.get(kind, {}).get('init')
        if init is not None:
            init(row, o, act)
        return row

    def _add_placements(self, placement, act):
        rows, zone = self.rows, self.zone
        state, objects_first = {}, len(rows) + 1
        records = self.placements_by_map[act] = []
        for index, o in enumerate(placement['objects']):
            if self.sk and o.get('index') != index:
                raise ValueError(f'Map {act} expected source object {index}, got {o}')
            first = len(rows)
            row = self._placement_row(o, act, state)
            if row is None:
                if self.sk:
                    reason = _call(zone, 'nonGameplay', o, act)
                    records.append(_excluded(o, reason))
                continue
            # the zone's initRow may push rows that precede this one, and its childRows the rows that follow it
            _call(zone, 'initRow', row, o, act, rows=rows, assets=self.assets)
            rows.append(row)
            root = len(rows)
            if o.get('parked'):
                self._park(row)
            _call(zone, 'childRows', row, o, act, rows=rows)
            if self.sk:
                record = _placement_record(o, row, root, first, len(rows))
                if reason := _call(zone, 'nonGameplay', o, act):
                    if row['active'] or row['visible'] or record['children']:
                        raise ValueError(f'Only a dormant placement can use a non-gameplay reason: {o}')
                    record.update(_excluded(o, reason))
                    if not o.get('parked'):
                        self.parked_rows.append(root)
                records.append(record)
            if o.get('parked') and rows[-1] is not row:
                raise ValueError('a parked placement has no children: act ' + str(act) + ' object ' + str(o['index']))
        objects_last = len(rows)
        for o in placement['rings']:
            if self.sk and o.get('parked') and not str(o.get('reason') or '').strip():
                raise ValueError(f'Map {act} has an unexplained parked ring {o}')
            y = _negate(o['y'])
            rows.append({'kind': 'ring', 'x': o['x'], 'y': y, 'origin_x': o['x'], 'origin_y': y, 'active': 1,
                         'visible': 1, 'source': -1})
            if o.get('parked'):
                self._park(rows[-1])
        self.spans[act] = {'objects': [objects_first, objects_last], 'rings': [objects_last + 1, len(rows)]}

    def _add_rows(self):
        rows, zone, c = self.rows, self.zone, self.c
        if self.has(1):
            self._add_placements(keyed(self.placements, 1), 1)
        self.first_projectile = first_projectile = len(rows) + 1
        rows.extend({'kind': 'projectile', 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'source': -2} for _ in range(16))
        # spilled rings keep their own bounded rows so enemy shots and collection sparkles cannot evict them
        self.first_scattered_ring = len(rows) + 1
        rows.extend({'kind': 'scattered-ring', 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'width': 8, 'top': 8,
                     'source': -3} for _ in range(32))
        c['firstProjectile'], c['firstScatteredRing'] = first_projectile, self.first_scattered_ring
        # a zone's own pools follow the spilled rings, then the animal pool of a zone w/ animals (engine/objects/animals.py)
        pool_rows = [*_fragment(zone, 'pools', c), *(animal_rows() if js_truthy(zone.get('animals')) else [])]
        rows.extend(pool_rows)
        self.pool_kinds = ordered_unique(row['kind'] for row in pool_rows)
        # * act 2's range starts at the shared pools so both acts loop over the projectile, ring & pool slots
        self.act1_count = len(rows)
        self.tail_rows, self.first_tail = [], 0
        self.row_ranges = {}
        for act in self.acts:
            # the original two ranges include the adjacent pool. a later arena gets its own disjoint
            # range and a separate pool walk, so it never resets or renders the preceding map.
            start = 1 if act == 1 else first_projectile if act == 2 or not self.has(2) else len(rows) + 1
            if act != 1:
                self._add_placements(keyed(self.placements, act), act)
            if act == 2:
                self.tail_rows = _fragment(zone, 'tailRows', c)
                self.first_tail = len(rows) + 1 if self.tail_rows else 0
                rows.extend(self.tail_rows)
            span = {'start': start, 'count': len(rows) - start + 1, **self.spans[act]}
            if any(row.get('cameraRelative') for row in rows[start - 1:]):
                span['cameraRelative'] = True
            self.row_ranges[f'act{act}'] = span
        _set_homes(rows)

    # ---- the camera window's build-time tables ----

    # Load_Sprites keeps only the layout near the camera; a row's reach is the absolute x span it can occupy, its home x
    # +- width (a path's widened to its range, a zone kind's to its travel), and a child shares its parent's so a group
    # never straddles the window edge
    # * js fills a sparse array, so a parent that is not yet reached (or out of range) reads as undefined (None); only
    # span rows' reaches are read below
    def _row_reaches(self):
        rows = self.rows
        reach = [None] * len(rows)
        for i, row in enumerate(rows):
            if row.get('cameraRelative'):
                if row['kind'] not in self.positions:
                    raise ValueError(f"Camera-relative row {i + 1} has no position hook")
                reach[i] = [-10**9, 10**9]
                continue
            if js_truthy(row.get('parent')):
                parent = row['parent'] - 1
                reach[i] = reach[parent] if 0 <= parent < len(rows) else None
                continue
            own = _call(self.zone, 'reach', row)
            if own is None:
                extra = row.get('range') if row['kind'] == 'path' else 0
                own = [row['home_x'] - row['width'] - extra, row['home_x'] + row['width'] + extra]
            reach[i] = own
        return reach

    def _window_tables(self):
        reach = self._row_reaches()
        self.c['cameraRelative'] = any(row.get('cameraRelative') for row in self.rows)
        self.max_before, self.min_after = _reach_bounds(self.spans, reach)
        # rows a global reads by number or that hold a one-way trigger never reset when the window leaves them
        self.unloads = [0 if row['kind'] in _RETAINED_KINDS or js_truthy(_call(self.zone, 'retained', row, self.rows))
                        else 1 for row in self.rows]

    # ---- the kind helpers the zone's fragments read through c ----

    def live(self, kind):
        return kind in self.present

    def on_kind(self, kind, body):
        return when(self.dispatch.test(kind), body) if self.live(kind) else []

    def is_(self, *names):
        return self.dispatch.test(*names)

    # the shared enemy-hit test: homing, a hit pending from this tick's arrival (whatever row it names, so a badnik
    # beside the target is hit too), a roll, a stomp, boost or invincibility; a characters build adds the character's
    # attack (engine/player/characters.py s3k_char_attack): 1 knuckles' glide & slide, 2 tails' flying cone (attack_cone)
    def attacking(self):
        tests = [V.hit_request > 0, V.homing_active, V.rolling, V.stomp_active, V.boost_active,
                 V.air_boost_ticks > 0, V.obj_invincibility_ticks > 0]
        if self.sk:
            tests.append(V.s3k_super_active.eq(1) & V.s3k_p2_pass.eq(0) if self.chars else V.s3k_super_active.eq(1))
        if characters_live(self.view):
            cone = tails.attack_cone(self.c)
            tests += [V.s3k_char_attack.eq(1), *([V.s3k_char_attack.eq(2) & cone] if cone is not None else [])]
        return any_(*tests)

    def _kind_helpers(self):
        rows, c = self.rows, self.c
        # a kind's blocks are emitted only when this build has a row of it
        self.present = {row['kind'] for row in rows}
        # * the kind tests compare kind numbers (s3k_object_delta sets obj_current_kind_id beside obj_current_kind): a
        # number compares w/o scratch's string casts, and the numbers index the flag lists that gate whole chains
        self.dispatch = dispatch = KindDispatch(rows)
        for row in rows:
            row['kind_id'] = dispatch.id(row['kind'])
        # kindId(kind) is a kind's number; rowIs(*kinds, index=) tests a row's kind_id column where s3k_object_delta has
        # not run; kindList(list_id, kinds) declares a per-kind flag list & inKinds(list_id, index=) tests the current
        # kind (or the kind number index) against it
        c.update({'act1Count': self.act1_count, 'rowRanges': self.row_ranges, 'live': self.live,
                  'onKind': self.on_kind, 'is': self.is_, 'attacking': self.attacking, 'kindId': dispatch.id,
                  'rowIs': dispatch.row_test, 'kindList': dispatch.flag_list, 'inKinds': dispatch.in_list})
        c['z'] = coalesce(_call(self.zone, 'setup', c), {})
        self.giant = create_giant_ring(view=self.view, acts=self.acts, rows=rows, row_ranges=self.row_ranges,
                                       giant_art=self.giant_art, wdy=self.wdy, zone_id=self.manifest['id'],
                                       palette_sets=(self.zone.get('draw') or {}).get('paletteSets', []))

    # ---- the art: which frames this build carries, & the draw table (or the zone's own stamp) ----

    def _drawn_kind(self, row):
        return coalesce(self.draw_alias.get(row['kind']), row['kind'])

    # the frames of every kind an act 2 row draws whose art the act 2 intake re-emitted under an h2- name
    # * a kind's frames keep their first-seen order (js's Map of Sets), as dict keys
    def _act2_frames(self):
        if any(act != 1 for act in self.acts):
            act2_draw_kinds = {self._drawn_kind(row) for row in self.rows[self.first_projectile - 1:]}
        else:
            act2_draw_kinds = set()
        act2_frames = {}
        for a in self.act2_assets:
            if (not js_truthy(a.get('wet')) and not js_truthy(a.get('paletteVariant')) and 'piece' not in a
                    and a.get('kind') in act2_draw_kinds):
                act2_frames.setdefault(a['kind'], {})[a.get('frame')] = None
        return act2_frames

    # a build without act 1 carries only the act 1 art its rows draw (h2- art winning) & the effect pool's; act 2's
    # intake rides along w/ act 2, and the zone's cross-act art (act 1's end sign) is the only act 2 art an act 1 build
    # draws
    def _art_frames(self):
        zone = self.zone
        self.draw = draw = coalesce(zone.get('draw'), {})
        self.draw_alias = draw_alias_of(draw)
        self.act2_frames = act2_frames = self._act2_frames()
        self.animal_kinds = animal_state_kinds(zone['animals']) if js_truthy(zone.get('animals')) else None
        drawn_art = {kind for kind in [
            *(self._drawn_kind(row) for row in self.rows), *coalesce(draw.get('effectArt'), []), 'ring', 'explosion',
            'boss-explosion', *(self.animal_kinds or {}).values(),
        ] if kind not in act2_frames}
        self.drawn = drawn = self.assets if self.has(1) else [a for a in self.assets if a.get('kind') in drawn_art]
        cross_act_art = coalesce(draw.get('crossActArt'), [])
        later = any(act != 1 for act in self.acts)
        drawn2 = [a for a in self.act2_assets if (self.has(1) if a.get('kind') in cross_act_art else later)]
        self.frame_set = {}
        for a in drawn:
            if not any(js_truthy(a.get(key)) for key in ('wet', 'paletteCyclePhase', 'paletteVariant')):
                self.frame_set.setdefault(a.get('kind'), {})[a.get('frame')] = None
        # the sprite keeps one costume per distinct image (engine/world/terrain.py art_list), so frames w/ equal pixels share
        # one
        self.entries = [*drawn, *drawn2, *(self.bird_art if self.birds else [])]
        self.art = art_list(self.entries)

    # a stamping zone's draw (zone['stamp']) stands in for the draw table
    def _draw_tables(self):
        self.native = _call(self.zone, 'stamp', self.c)
        self.stamping = js_truthy(self.native)
        if self.stamping:
            self.draw_tables = None
            return
        # both private arenas use the preceding act's palette bank. their own mappings have distinct kinds
        map_banks = {act: 2 if act == 3 else act for act in self.acts}
        self.draw_tables = object_draw_tables(rows=self.rows, row_ranges=self.row_ranges,
                                              acts=ordered_unique(map_banks.values()),
                                              map_banks=map_banks if self.sk and not self.site and self.both else None,
                                              entries=self.entries, number=self.art['number'], drawn=self.drawn,
                                              act2_frames=self.act2_frames, frame_set=self.frame_set, policy=self.draw,
                                              flash_rows=coalesce(_call(self.draw, 'flashRows', self.c), {}),
                                              animal_kinds=self.animal_kinds)

    # the wet cut's parts join the sprite after every other costume, so the table's numbers stay as they are; the
    # lighter art leaves it out (the scratch archives' project.json has no room for its costume records)
    def _wet_cut(self, tier, art_root):
        draw, draw_tables = self.draw, self.draw_tables
        split_wet = [] if draw_tables is None else coalesce(draw.get('splitWet'), [])
        split_acts = [act for act in self.acts if act in draw.get('splitWetActs', self.acts)]
        self.cut = None
        if not split_wet or not split_acts:
            return
        if not isinstance((tier or {}).get('liteArt'), bool) or (not tier['liteArt'] and art_root is None):
            raise ValueError("A split wet draw takes the archive tier's levers (tools/core/tiers.mjs) and an art root")
        if tier['liteArt']:
            return
        # a cut draws upright rows at their unfolded y, so its acts cannot wrap and its sheets cannot turn
        wraps = any(js_truthy(keyed(self.manifest['acts'], act).get('wrap')) for act in split_acts)
        if wraps or js_truthy(draw.get('turned')) or any(
                draw_tables['sheets'][id - 1].kind in split_wet
                for id in [*draw_tables['ids']['spikes'], *draw_tables['ids']['spring']]):
            raise ValueError('A wet cut needs upright rows in an act that does not wrap')
        unknown = set(split_wet) - {a.get('kind') for a in [*self.assets, *self.act2_assets]}
        if unknown:
            raise ValueError('Wet cut kinds ' + ', '.join(sorted(unknown)) + ' have no art')
        self.cut = cut = wet_cuts(draw_tables=draw_tables, kinds=split_wet, entries=self.entries,
                                  number=self.art['number'], art_root=art_root,
                                  read_art=lambda entry: read_png((ROOT / entry['path']).read_bytes()), encode=png)
        cut['acts'] = split_acts if split_acts != self.acts else []
        self.art = art = art_list([*self.entries, *cut['entries']])
        draw_tables['lists'].update(cut['lists'], cut_table=[art['number'](name) for name in cut['names']])

    # a characters build's 1-up faces (the catalog's oneUp zones, tools/media/prepare-oneup-assets.py) join the sprite after
    # every other costume, so the table's numbers stay; each monitor sheet group holds its (dry, wet) costume numbers
    # per character, resolving paletteVariants[label] twins (e.g. death-egg's flip-y) when the catalog supplies them
    def _oneup_art(self, oneup):
        self.oneup = None
        frames = coalesce(coalesce(oneup, {}).get('zones'), {}).get(self.manifest['id'])
        sheets = ([] if self.draw_tables is None
                  else [sheet for sheet in self.draw_tables['sheets'] if sheet.kind == 'monitor'])
        if not self.chars or frames is None or not sheets:
            return
        images = {image['name']: image for image in oneup['images']}
        palette_sets = ['intro'] if self.draw.get('paletteSets') is None else self.draw['paletteSets']

        def variant(name, sheet):
            if not sheet.set:
                return name
            twin = (images[name].get('paletteVariants') or {}).get(palette_sets[sheet.set - 1])
            return twin if twin in images else name

        by_sheet = [
            (sheet.id, tuple(tuple(variant(name, sheet) for name in frames[character])
                             for character in ('tails', 'knuckles')))
            for sheet in sheets
        ]
        used = ordered_unique([
            *(name for character in ('tails', 'knuckles') for name in frames[character]),
            *(name for _, pair in by_sheet for names in pair for name in names),
        ])
        records = [images[name] for name in used]
        self.art = art = art_list([*self.entries, *(self.cut['entries'] if self.cut else []), *records])
        groups = {}
        for sheet_id, pair in by_sheet:
            costumes = tuple((art['number'](names[0]), art['number'](names[-1])) for names in pair)
            groups.setdefault(costumes, []).append(sheet_id)
        self.oneup = {
            'sheets': [sheet.id for sheet in sheets],
            'groups': [{'sheets': ids, 'costumes': [list(pair) for pair in costumes]}
                       for costumes, ids in groups.items()],
        }

    # ---- the row columns ----

    # a column's items, a missing or null field as 0
    def _items_of(self, name):
        return [coalesce(row.get(name), 0) for row in self.rows]

    # build-time class columns stand in for the hot kind chains: the kinds that join the standing list, the solid boxes,
    # the faces the spring & spike sweep tests, and what homing may target
    def _class_columns(self):
        platform_kinds = {*coalesce(self.zone.get('platformKinds'), []), *self.solid_kinds, *self.face_kinds}
        # a zone's front(row) (opt-in) adds obj_front, 1 for the rows its drawPasses condition sends to the front pass
        front = self.zone.get('front')
        self.columns = [*_COLUMNS, *(['front'] if front else [])]
        for i, row in enumerate(self.rows):
            enemy = row.get('enemy')
            row.update({
                'sheet': 0 if self.stamping else self.draw_tables['rowSheets'][i],
                'is_platform': int(row['kind'] in platform_kinds),
                'is_solid': int(row['kind'] in self.solid_kinds),
                'is_face': int(row['kind'] in self.face_kinds),
                'is_target': int((enemy == 1 and not isinstance(enemy, bool)) or row['kind'] in self.target_kinds),
                **({'front': int(bool(front(row)))} if front else {}),
            })

    # * the columns that start as a copy of their home_ twin or as all zeros ship empty, and obj_rows_fill rebuilds them
    # at the flag, which keeps their items out of project.json; a save after a flag stores them filled, as before
    def _fill_columns(self, pin):
        self._class_columns()
        columns = self.columns
        items = {name: self._items_of(name) for name in columns}
        self.copies = [name for name in columns if 'home_' + name in items
                       and all(_same_value(a, b) for a, b in zip(items[name], items['home_' + name]))]
        self.zeros = [name for name in columns
                      if not name.startswith('home_') and all(_same_value(v, 0) for v in items[name])]
        if js_truthy(pin) and _join(pin['acts'], ',') == _join(self.acts, ','):
            _check_row_pin(self.rows, pin, self.manifest)
        _call(self.zone, 'checkFill', self.copies, self.zeros)
        # * the kind names ship once each (obj_kind_names, by kind number) and obj_rows_fill writes each row's name from
        # its kind_id, so the long string column stays out of project.json too
        self.filled = ordered_unique([*self.copies, *self.zeros, 'kind'])

    # ---- the declarations, in the order the stage holds them ----

    # the row columns, the draw table's lists (or the stamp's), the window's lists & the runtime's scalars
    def _declare_rows(self):
        self.declarations = declarations = [list_('obj_' + name, [] if name in self.filled else self._items_of(name))
                                            for name in self.columns]
        declarations.append(list_('obj_kind_names', list(self.dispatch.row_kinds)))
        if self.stamping:
            declarations.extend(self.native['declarations'])
        else:
            declarations.extend(list_('obj_' + name, items) for name, items in js_entries(self.draw_tables['lists']))
        declarations.extend(list_(id, []) for id in ('obj_nearby', 'obj_nearby_paths', 'obj_slots', 'obj_platforms'))
        declarations.extend(monitor.declarations())
        # the sidekick's own side of each plane switcher (_path_reset_p2)
        if self.chars:
            declarations.append(list_('s3k_p2_path_side', []))
        # the window's build-time cursor bounds & reset flags, and the rows that left it while still inside it
        # (engine/game.py holds its scalars)
        declarations.extend([
            list_('obj_win_max_before', self.max_before), list_('obj_win_min_after', self.min_after),
            list_('obj_win_unload', self.unloads), list_('obj_win_roam', []),
        ])
        declarations.extend(scalar(id) for id in _VARIABLES)
        if self.c['cameraRelative']:
            declarations.extend([
                scalar('obj_motion_camera_x'), scalar('obj_motion_camera_y'),
                list_('obj_camera_relative', [int(bool(row.get('cameraRelative'))) for row in self.rows]),
            ])
        declarations.append(scalar('obj_invincibility_ticks'))
        # a zone that lists palette sets owns its selector's value: 0 draws the base art, k the k-th set's twins
        if js_truthy(self.draw.get('paletteSets')):
            declarations.append(scalar('obj_palette_set'))
        # Enemy_points (x10) by the chain's length
        declarations.append(list_('s3k_chain_points', read_table('assets/tables/engine-objects-runtime.json', 'chain_points', list, 4)))

    # then the animals, the giant ring, the ring spill, the faces & springs, the zone's slot, knuckles & the pose
    def _declare(self):
        self._declare_rows()
        zone, declarations = self.zone, self.declarations
        # the freed animals' pool runtime, which a zone w/ animals declares here
        self.animals = animals = create_animals(self.c, zone['animals']) if js_truthy(zone.get('animals')) else None
        self.first_animal = next((i for i, row in enumerate(self.rows) if row['kind'] == ANIMAL_KIND), -1) + 1
        declarations.extend(animals['declarations'] if animals else [])
        if self.birds:
            declarations.extend(_bird_declarations())
        declarations.extend(self.giant['declarations'])
        declarations.extend(scalar(id) for id in _RING_SCALARS)
        declarations.extend([
            list_('obj_ring_launch_x', [x for x, _ in _RING_VELOCITIES]),
            list_('obj_ring_launch_y', [y for _, y in _RING_VELOCITIES]),
        ])
        declarations.extend(scalar(id) for id in _FACE_SCALARS)
        declarations.extend([list_('obj_spring_up_profile', _SPRING_UP_PROFILE),
                             list_('obj_spring_down_profile', _SPRING_DOWN_PROFILE)])
        declarations.extend(list_('obj_face_slope_' + kind, heights) for kind, heights in js_entries(self.face_slopes))
        declarations.extend(_fragment(zone, 'declarationsAfterSprings', self.c))
        # a zone w/ the cutscene knuckles (engine/objects/cutscene_knuckles.py knuckles_state) declares its state here
        self.knuckles = coalesce(zone.get('knuckles'), {})
        declarations.extend(coalesce(self.knuckles.get('declarations'), []))
        declarations.extend(scalar(id) for id in _POSE_SCALARS)

    # ---- the procedures, in the order the stage holds them ----

    # the fill, the zone's carrier & the pose, then the window's row spans checked & its ring rows sorted
    def _head_procedures(self):
        self.procedures = procedures = [_rows_fill(self.filled, self.copies, self.zeros)]
        self.chain = self.dispatch.chain
        # the zone's carrier owns s3k_machinery_reset, s3k_machinery_controlled & s3k_controlled_tick; the engine
        # declares the carrier vocabulary its physics & pose read
        self.machinery = machinery = coalesce(self.zone.get('machinery'), default_carrier)(self.c)
        self.declarations.extend([*(scalar(id) for id in CARRIER_STATE), *machinery['declarations']])
        procedures.extend(machinery['procedures'])
        # a characters build's tails assist hangs sonic in the carried pose (engine/player/assist.py), over any zone pose
        poses = _fragment(self.zone, 'poses', self.c)
        if self.chars:
            poses = [poses, when(V.s3k_assist.eq(assist.CARRYING) & V.obj_boss_controlled,
                                 hold_pose('carried', 0, V.facing, V.player_x, V.player_y))]
        procedures.append(_pose_update(poses))
        self._window_spans()

    # the camera window: per span, obj_win_*_lo..hi bracket the rows whose reach meets [obj_win_left, obj_win_right]
    def _window_spans(self):
        rows, spans = self.rows, self.spans
        self.pools = pools = [self.first_projectile, self.act1_count]
        cursor = 1
        for act in self.acts:
            if act != 1 and cursor == pools[0]:
                cursor = pools[1] + 1
            first, last = spans[act]['objects']
            rings, end = spans[act]['rings']
            if first != cursor or rings != last + 1:
                raise ValueError(f'Object row spans are out of order on map {act}')
            cursor = end + 1 + (len(self.tail_rows) if act == 2 else 0)
        if (pools[1] + 1 if cursor == pools[0] else cursor) != len(rows) + 1:
            raise ValueError('Object row spans are out of their expected order')
        self.has_window_paths = any(
            row['kind'] == 'path' for act in self.acts for row in rows[spans[act]['objects'][0] - 1:spans[act]['objects'][1]]
        )
        if self.site:
            self.unload_row, self.unload_ring = [call('s3k_object_unload')], [call('s3k_ring_unload')]
        else:
            self.unload_row, self.unload_ring = _unload_row(), _unload_row(sparkles=True)
        # * a ring span holds only ring rows & no row's kind changes, so its window ticks them through s3k_ring_row
        # (s3k_object_row specialized for a ring) w/o a kind test; a roaming ring still ticks through s3k_object_row
        self.ring_span_rows = [row for span in spans.values() for row in rows[span['rings'][0] - 1:span['rings'][1]]]
        if any(row['kind'] != 'ring' for row in self.ring_span_rows):
            raise ValueError('A ring span holds a row of another kind')
        # * only s3k_ring_row ticks a collected ring's sparkle (active 2), so a ring outside the ring spans (marble
        # garden act 2's stray Obj_Ring) sparkles in an effect slot, as Ani_RingSparkle does in its object slot
        self.stray_rings = [n for n, row in enumerate(rows, 1) if row['kind'] == 'ring'
                            and not any(span['rings'][0] <= n <= span['rings'][1] for span in spans.values())]
        self.ring_row = 's3k_ring_row' if self.ring_span_rows else 's3k_object_row'

    # one act's window pass: the cursors, then the windowed rows & the pools in row order (act 1 objects, rings, pools;
    # act 2 pools, objects, rings, tail)
    def _window_act(self, act):
        objects, rings = self.spans[act]['objects'], self.spans[act]['rings']
        row_test, pools, first_animal = self.dispatch.row_test, self.pools, self.first_animal
        paths = any(row['kind'] == 'path' for row in self.rows[objects[0] - 1:objects[1]])
        if self.site and self.both:
            cursors = [self.walk_objects_proc.call(objects[0], objects[1]),
                       self.walk_rings_proc.call(rings[0], rings[1])]
        elif self.site:
            load_obj = [call('s3k_object_load')] if paths else None
            cursors = [_walk(objects, 'obj_win_obj_lo', 'obj_win_obj_hi', False, self.unload_row, row_test,
                             load_row=load_obj),
                       _walk(rings, 'obj_win_ring_lo', 'obj_win_ring_hi', False, self.unload_ring, row_test)]
        else:
            load = _load_row(paths, row_test, self.path_wrap)
            cursors = [_walk(objects, 'obj_win_obj_lo', 'obj_win_obj_hi', paths, self.unload_row, row_test, load_row=load),
                       _walk(rings, 'obj_win_ring_lo', 'obj_win_ring_hi', False, self.unload_ring, row_test)]
        windowed = [_tick_rows(V[f'obj_win_{name}_lo'], V[f'obj_win_{name}_hi'] - V[f'obj_win_{name}_lo'] + 1, row)
                    for name, row in (('obj', 's3k_object_row'), ('ring', self.ring_row))]
        scattered, zone_pools = self.first_scattered_ring, self.first_scattered_ring + 32
        # a drop onto a full bank renews every timer without restarting the spill clock. the last slot then keeps a
        # positive timer until all live slots expire, even if picked up early, since pickup leaves its timer in place
        check_spill = (V.obj_ring_ticks > 0) | (get('timer', zone_pools - 1) > 0)
        last = first_animal if self.animals else pools[1] + 1
        pool = [
            _tick_pool_rows(pools[0], scattered - pools[0]),
            when(check_spill, _tick_rows(scattered, 32), else_=[V.obj_i.set(zone_pools)]),
            _tick_pool_rows(zone_pools, last - zone_pools) if last > zone_pools else [],
        ]
        # * the animal rows close the pools; each runs its motion before its row tick, near sonic or not, as source
        # objects do, so one left behind is still deleted off screen, and no other row pays a kind test for it
        if self.animals:
            animals = [V.obj_i.set(first_animal), repeat(pools[1] - first_animal + 1, [
                when(get('active') > 0, [call('s3k_animal_motion')]), when(_pool_row_busy(), [call('s3k_object_row')]),
                V.obj_i.change(1),
            ])]
            # lava reef's flying capsule moves before its waiting children refresh their offsets
            if act == 3 and self.manifest['id'] == 'lava-reef':
                return [cursors, pool, windowed, animals]
            pool.extend(animals)
        if act == 1:
            return [cursors, windowed, pool]
        tail = _tick_rows(self.first_tail, len(self.tail_rows)) if self.tail_rows and act == 2 else []
        return [cursors, pool, windowed, tail]

    def _arena_pools(self, blocks):
        if not self.has(2) or not any(act > 2 for act in self.acts):
            return []
        return [when(V.s3k_act > 2, [
            V.obj_i.set(self.pools[0]), repeat(self.pools[1] - self.pools[0] + 1, [blocks, V.obj_i.change(1)]),
        ])]

    def _reset_checkpoint(self):
        clear = [V.obj_checkpoint_priority.set(0), V.obj_checkpoint_number.set(0), V.s3k_player_priority.set(0)]
        if self.sk:
            return when(V.s3k_restoring_post.eq(1), [V.s3k_player_priority.set(V.obj_checkpoint_priority)], else_=clear)
        return clear

    # s3k_object_home, the roam list's pair, the zone's boss & objects_reset
    def _home_and_reset(self):
        zone, c, procedures, spans = self.zone, self.c, self.procedures, self.spans
        reload_inactive = self.dispatch.row_test('projectile', 'scattered-ring', *self.pool_kinds)
        if self.sk:
            reload_inactive = ~(V.obj_i < self.pools[0]) & ~(V.obj_i > self.pools[1])
        if self.parked_rows:
            reload_inactive = any_(reload_inactive, any_(*(V.obj_i.eq(n) for n in self.parked_rows)))
        procedures.append(_object_home(_fragment(zone, 'homeResets', c), reload_inactive))
        procedures.extend([_object_roam(), _object_unroam()])
        if self.site:
            procedures.extend([
                procedure('s3k_object_unload', [_unload_row()], label='unload object row'),
                procedure('s3k_ring_unload', [_unload_row(sparkles=True)], label='unload ring row'),
            ])
            if self.has_window_paths:
                procedures.append(procedure('s3k_object_load', _load_row(True, self.dispatch.row_test, self.path_wrap),
                                            label='load object row'))
            if self.both:
                load_obj = [call('s3k_object_load')] if self.has_window_paths else None
                self.walk_objects_proc = define_block(
                    's3k_window_walk_objects',
                    ['walk object window from', number_param('first', key='a'), 'to', number_param('last', key='b')],
                    lambda first, last: _walk((first, last), 'obj_win_obj_lo', 'obj_win_obj_hi', False,
                                              self.unload_row, self.dispatch.row_test, load_row=load_obj),
                )
                self.walk_rings_proc = define_block(
                    's3k_window_walk_rings',
                    ['walk ring window from', number_param('first', key='a'), 'to', number_param('last', key='b')],
                    lambda first, last: _walk((first, last), 'obj_win_ring_lo', 'obj_win_ring_hi', False,
                                              self.unload_ring, self.dispatch.row_test),
                )
                procedures.extend([self.walk_objects_proc, self.walk_rings_proc])
        # the zone's boss (or the default boss state), whose declarations & procedures are pushed after the shared
        # motion's
        self.boss = boss = coalesce(zone.get('boss'), default_boss_state)(c)
        self.pose_reset = _fragment(zone, 'poseReset', c)
        # * the shield & invincibility are sonic's, cleared by begin_stage through physics_reset, so the seamless
        # act switch keeps both (HCZ1BGE_DoTransition & MGZ1BGE_Transition leave them alone)
        procedures.append(procedure('objects_reset', [
            monitor.clear_icons(),
            call('s3k_birds_clear') if self.birds else [],
            self._arena_pools(call('s3k_object_home')),
            V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [call('s3k_object_home'), V.obj_i.change(1)]),
            _fragment(zone, 'resetState', c), self._reset_checkpoint(),
            V.obj_boss_hp.set(boss['hp']) if 'hp' in boss else [], V.obj_boss_phase.set(0), V.obj_boss_started.set(0),
            V.obj_boss_defeated.set(0), V.obj_standing.set(0), V.obj_trigger_bits.set(0),
            coalesce(self.knuckles.get('reset'), []),
            [V[id].set(0) for id in ('obj_homing_hits', 'obj_enemy_defeats', 'obj_platform_ticks', 'obj_tunnel_ticks',
                                     'obj_tunnel_entries', 'obj_ring_spawned', 'obj_ring_recovered')],
            call('s3k_scattered_ring_reset'), _reset_pose(self.pose_reset), call('s3k_machinery_reset'),
            call('s3k_path_reset'), call('s3k_boss_reset'), _fragment(zone, 'resetTail', c), self.giant['reset'](),
            # the sidekick's sides are seeded again on his next tick (engine/player/sidekick.py)
            V.s3k_sidekick_was.set(0) if self.chars else [],
            # the window starts empty at each span's first row, w/ nothing roaming, so the closing pass loads it from
            # scratch
            dispatch_act(self.acts, lambda act: _window_seed(spans[act])),
            L.obj_win_roam.clear(),
            # the act switch comes after this tick's own pass, which already counted invincibility down once
            when(V.obj_invincibility_ticks > 0, [V.obj_invincibility_ticks.change(1)]),
            call('objects_motion'),
        ]))

    # the ring spill, the row delta, the shield's ring pull & the shot & effect spawners
    def _spawn_procedures(self):
        zone, c, procedures, first_projectile = self.zone, self.c, self.procedures, self.first_projectile
        first_scattered_ring = self.first_scattered_ring
        procedures.extend([
            *OBJECT_TERRAIN,
            _scattered_ring_reset(first_scattered_ring),
            _scatter_rings(first_scattered_ring, self.inverts),
            _attracted_ring_drop(first_scattered_ring, self.view, self.within),
            _scattered_ring_motion(first_scattered_ring, self.inverts),
            _object_delta(self.wrap, self.wdy),
            *([
                procedure('s3k_object_step', [put('x', get('x') + get('vx')), put('y', get('y') + get('vy'))],
                          label='move row by velocity'),
                procedure('s3k_object_damage', damage(), label='damage player from row'),
            ] if self.site else []),
            *([procedure('s3k_shield_object_motion',
                         self.chain('s3k_shield_object_motion', [engine_kinds['ring']['motion'](c)]))]
              if self.live('ring') else []),
            _spawn_projectile(first_projectile, _fragment(zone, 'spawnProjectile', c),
                              _call(zone, 'projectileSfx', c)),
        ])
        effect_head = _fragment(zone, 'spawnEffectHead', c)
        procedures.append(_spawn_effect(first_projectile, effect_head, _fragment(zone, 'spawnEffectTail', c)))
        # the push slot after the effect spawner, then the animal pool's procedures
        procedures.extend([*_fragment(zone, 'proceduresAfterEffects', c),
                           *(self.animals['procedures'] if self.animals else [])])

    # the zone owns both motion bodies; a zone w/o its own machinery still animates the engine's checkpoints & springs
    # * an empty shell body does not compile, so a zone w/o enemy motion or machinery contacts drops that shell & its
    # call
    def _machinery_procedures(self):
        zone, c, procedures, chain = self.zone, self.c, self.procedures, self.chain
        self.enemy_motion = _fragment(zone, 'enemyMotion', c)
        self.machinery_contact = _fragment(zone, 'machineryContact', c)
        if _some(self.enemy_motion):
            procedures.append(procedure('s3k_enemy_motion', chain('s3k_enemy_motion', self.enemy_motion)))
        # a build w/ a moving spike row (subtype low nybble 1) moves it after the zone's machinery, & its away fragment
        # runs on every window row (s3k_object_row)
        moves = (1, 2) if self.sk else (1,)
        self.moving_spikes = any(row['kind'] == 'spikes' and js_and(_number(row.get('subtype')), 15) in moves
                                 for row in self.rows)
        if zone.get('machineryMotion') is not None:
            machinery_motion = zone['machineryMotion'](c, engine_kinds)
        else:
            machinery_motion = [engine_kinds['checkpoint']['motion'](c), engine_kinds['spring']['motion'](c)]
        motion = [machinery_motion, engine_kinds['spikes']['motion'](c) if self.moving_spikes else []]
        self.has_machinery_motion = _some(motion)
        if self.has_machinery_motion:
            procedures.append(procedure('s3k_machinery_motion', chain('s3k_machinery_motion', motion)))
        procedures.extend(self.giant['procedures'](self._ring_release()))
        # the engine declares the boss vocabulary objects_reset, the physics, game & audio read
        self.declarations.extend([*(scalar(id) for id in BOSS_STATE), *self.boss['declarations']])
        procedures.extend(self.boss['procedures'])
        respawn_head = _fragment(zone, 'respawnHead', c)
        if self.birds:
            respawn_head = [call('s3k_birds_clear'), respawn_head]
        if self.sk and self.animals:
            # the saved layout excludes freed animals, their capsule links and floating score labels
            respawn_head = [respawn_head, V.obj_i.set(self.first_animal), repeat(self.pools[1] - self.first_animal + 1, [
                call('s3k_object_home'), put('range', 0), put('parent', 0), put('subtype', 0), V.obj_i.change(1),
            ])]
        procedures.append(_respawn_sync(respawn_head, self.pose_reset, _fragment(zone, 'respawnTail', c),
                                        _relist(c, self.within, self._arena_pools)))

    # a giant ring's award frees sonic from a zone carrier through the zone's s3k_machinery_reset, but only where that
    # reset is the player's alone: one that writes rows (hydrocity's fans & water walls) or calls on would reset the
    # stage under a ring. a boss's hold (or the tails assist's) is not the zone's carrier
    def _ring_release(self):
        rider = V.obj_controlled & ~V.obj_boss_controlled
        if self.sk and 'ringRelease' in self.zone:
            release = _fragment(self.zone, 'ringRelease', self.c)
            if not _some(release):
                raise ValueError('A carrier release must detach the rider')
            return [when(rider, release)]
        resets = [entry for entry in self.machinery['procedures'] if entry['id'] == 's3k_machinery_reset']
        calls = any(node.get('nodeKind') == 'procedureCall' for entry in resets
                    for node in statement_nodes(entry['file']['body']['blocks']))
        if not resets or calls or list_writes(resets):
            if self.sk and self.live('special-ring'):
                raise ValueError("A carrier with a stage reset needs a player-only ringRelease")
            return []
        return [when(rider, [call('s3k_machinery_reset')])]

    def _positions(self):
        steps = []
        for kind, locate in self.positions.items():
            if self.live(kind):
                x, y = locate(self.c)
                steps.append(when(self.dispatch.row_test(kind), [
                    V.obj_ax.set(x), V.obj_ay.set(y), put('x', V.obj_ax), put('y', V.obj_ay),
                ]))
        return steps

    # s3k_object_row & objects_motion, which runs each act's window pass
    def _row_procedures(self):
        zone, c, procedures = self.zone, self.c, self.procedures
        row_each = _fragment(zone, 'rowEach', c)
        spikes_away = engine_kinds['spikes']['away'](c) if self.moving_spikes else []
        projectile_head = _fragment(zone, 'projectileHead', c)
        projectile_tail = _fragment(zone, 'projectileTail', c)
        near_motion = _fragment(zone, 'nearMotion', c)
        self.row_params = _RowParams(
            view=self.view, within=self.within, wrap=self.wrap, wdy=self.wdy, on_kind=self.on_kind, is_=self.is_,
            gate_runs=self.dispatch.gate_runs, row_each=row_each, positions=self._positions(), sk=self.sk,
            spikes_away=spikes_away, projectile_head=projectile_head, projectile_tail=projectile_tail,
            enemy_motion=_some(self.enemy_motion), near_motion=near_motion, giant_motion=self.giant['motion'](c),
            site=self.site, machinery_motion=self.has_machinery_motion, ring_motion=self.live('ring'),
        )
        procedures.append(_object_row(self.row_params))
        procedures.append(monitor.rise_icons(inverts=self.inverts))
        windows = {act: self._window_act(act) for act in self.acts}
        sparkling = all_(get('active').eq(2), self.dispatch.row_test('ring')) if self.ring_span_rows else None
        after_window = _fragment(zone, 'afterWindow', c)
        if self.birds:
            after_window = [after_window, _retire_birds()]
        # machinery can reverse gravity after the input sample. detach before standing_carry reads the old row
        if self.inverts:
            after_window = [after_window, super_forms.sync_gravity()]
        procedures.append(_objects_motion(c=c, within=self.within, windows=windows,
                                          after_window=after_window,
                                          first_scattered_ring=self.first_scattered_ring, sparkling=sparkling))

    # the faces, solids & platforms, the zone's set pieces, homing's target pick & the zone's second boss
    def _face_and_story_procedures(self):
        zone, c, procedures, declarations = self.zone, self.c, self.procedures, self.declarations
        dispatch = self.dispatch
        procedures.extend([
            _directional_face(wrap=self.wrap, wdy=self.wdy, kind_id=dispatch.id, full_top_kinds=self.full_top_kinds,
                              face_slopes=self.face_slopes, slope_kinds=self.slope_kinds, c=c),
            _directional_sweep(),
            _directional_solid(dispatch.id, self.chars, self.inverts),
            _platform_contact(wrap=self.wrap, wdy=self.wdy, row_is=dispatch.row_test,
                              zone=zone, c=c, chars=self.chars),
            _platform_land(zone, c),
        ])
        # the zone's set pieces, e.g. hydrocity act 2's wall chase & knuckles cutscene
        story = coalesce(_call(zone, 'story', c), {'declarations': [], 'procedures': []})
        declarations.extend(story['declarations'])
        procedures.extend(story['procedures'])
        procedures.append(_target_los(self.layer))
        self.target_exclusions = _fragment(zone, 'targetExclusions', c)
        procedures.append(_choose_target(view=self.view, wrap=self.wrap, wdy=self.wdy,
                                         exclusions=self.target_exclusions,
                                         recheck_exclusions=zone.get('recheckTargetExclusions', False)))
        boss2 = coalesce(_call(zone, 'boss2', c), {'declarations': [], 'procedures': []})
        declarations.extend(boss2['declarations'])
        procedures.extend(boss2['procedures'])

    # the defeat & path procedures, the zone's slot after the contact pass, & the contact pass itself
    def _contact_procedures(self):
        zone, c, procedures = self.zone, self.c, self.procedures
        procedures.extend([
            *_defeat_procedures(self.animals is not None, self.birds),
            *_path_procedures(self.rows, self.row_ranges, self.dispatch.row_test, self.site and self.live('path'),
                              self.path_wrap),
            _path_contact(self.path_wrap), _path_tick(self.chars, deferred=self.manifest['id'] == 'sandopolis'),
        ])
        if self.chars:
            procedures.extend([_path_reset_p2(self.rows, self.row_ranges, self.path_wrap),
                               _path_contact_p2(self.path_wrap)])
        # the push slot after the contact pass
        procedures.extend(_fragment(zone, 'proceduresAfterContacts', c))
        if _some(self.machinery_contact):
            procedures.append(procedure('s3k_machinery_contact',
                                        self.chain('s3k_machinery_contact', self.machinery_contact)))
        # * a row hurts sonic at most once a tick: the shot & hurt-box tests are kinds of their own, and a zone's touch
        # tests name other kinds or shot states (marble garden's arrow is a state 2 shot)
        damage_kinds = _fragment(zone, 'damageKinds', c)
        contacts_head = _fragment(zone, 'contactsHead', c)
        if self.birds:
            rules = _call(zone, 'birdTargets', c) or {}
            procedures.extend(_bird_procedures(c, rules, self.target_exclusions))
            contacts_head = [contacts_head, call('s3k_birds_tick')]
        enemy_contact = _fragment(zone, 'enemyContact', c)
        # a zone w/o its own sidekick fragment touches him as it touches sonic
        enemy_contact_p2 = _fragment(zone, 'enemyContactP2', c) if 'enemyContactP2' in zone else enemy_contact
        contacts_drop = _fragment(zone, 'contactsDrop', c)
        giant_contact = self.giant['contact'](c)
        after_contacts = _fragment(zone, 'afterContacts', c)
        if self.birds:
            after_contacts = [after_contacts, _retire_birds()]
        params = _ContactParams(
            head=contacts_head, live=self.live, on_kind=self.on_kind, is_=self.is_, dispatch=self.dispatch,
            attacking=self.attacking, enemy_contact=enemy_contact, enemy_contact_p2=enemy_contact_p2,
            contacts_drop=contacts_drop,
            giant_contact=giant_contact, damage_kinds=damage_kinds, machinery_contact=_some(self.machinery_contact),
            after_contacts=after_contacts, stray_rings=self.stray_rings, chars=self.chars, site=self.site,
            inverts=self.inverts, sk=self.sk,
            touchless=self.live(_TOUCHLESS_TUNNEL) or bool(self.machinery.get('touchless')),
        )
        procedures.extend(_object_contacts(params))
        if self.chars:
            procedures.extend(_object_contacts_p2(params, self._sidekick_box(), self.wdy,
                                                  _fragment(zone, 'machineryContactP2', c),
                                                  _fragment(zone, 'afterContactsP2', c)))

    # the sidekick's contact box: past the widest & tallest row's half extent (80 px at least, past the zones' own
    # touch boxes) by a body (tails' 8 px half width & 11 px radius plus a step's travel)
    def _sidekick_box(self):
        def widest(field):
            return max((_number(row.get(field)) or 0 for row in self.rows if row['kind'] != 'path'), default=0)

        return max(widest('width'), 80) + 48, max(widest('top'), widest('contactHeight'), 80) + 48

    # the gates' flag lists & the ring row, once every gated chain is built, then the kind write check & scratch's nest
    def _finish_procedures(self):
        dispatch, procedures = self.dispatch, self.procedures
        self.declarations.extend(dispatch.gate_declarations())
        if self.sk:
            for entry in procedures:
                if not entry['file'].get('body', {}).get('blocks'):
                    raise ValueError(f"Empty object procedure {entry['id']}")
        # the ring row follows the row it specializes, once every procedure its calls reach is built
        if self.ring_row != 's3k_object_row':
            at = next(i for i, entry in enumerate(procedures) if entry['id'] == 's3k_object_row') + 1
            procedures.insert(at, _ring_row(dispatch, self.rows, _object_row(self.row_params, sparkle=True),
                                            procedures))
        check_kind_writes(procedures)
        if self.sk:
            self._check_placements()
        # * vanilla scratch-vm doesn't short-circuit and, so a scratch build's object ifs on an and nest instead (after
        # the dispatch's proofs, which read the ifs as built)
        self.vanilla = self.site
        if self.vanilla:
            # the two-player contact loops already approach the editor's json depth limit
            flat = {'object_contacts', 'object_contacts_p2'} if self.chars else set()
            self.procedures = [entry if entry['id'] in flat else nest_and_procedure(entry) for entry in procedures]

    # ---- the objects sprite: the slot walk & its row draw ----

    def _objects_target(self):
        native = self.native
        # the walk's locals, then the costume table's (a stamping zone's row reads only the walk's)
        costume_locals = [] if self.stamping else ['obj_costume_sheet', 'obj_costume_frame', 'obj_costume_effect',
                                                   'obj_costume_boss', 'obj_screen_x', 'obj_screen_y',
                                                   *(['obj_cut_slot', 'obj_cut_d'] if self.cut else [])]
        local = [scalar(id) for id in ['obj_draw_slot', 'obj_row', 'obj_draw_pass', *costume_locals]]
        # every row draws in pass 0 unless the zone adds passes: their row test & the receivers before & after pass 0's
        passes = _call(self.zone, 'drawPasses', self.c)
        # a stamping zone's begin & end sit outside the mode test, so they run in every call, drawn or not
        if self.stamping:
            draw_body = [native['begin'], _slot_walk(native['row'], passes), native['end']]
        else:
            drawn_row = _costume_row(draw_tables=self.draw_tables, draw=self.draw, c=self.c, wdy=self.wdy,
                                     place=self.place, cut=self.cut, oneup=self.oneup)
            draw_body = [_slot_walk(drawn_row, passes)]
        if self.birds:
            frames = [self.art['number'](a['name']) for a in self.bird_art]
            local.extend([scalar('bird_draw_slot'), list_('bird_costumes', frames)])
            draw_body.append(_draw_birds(self.c))
        render = procedure('s3k_objects_draw', draw_body)
        if self.vanilla:
            render = nest_and_procedure(render)
        # the sprite stays hidden: every row it draws is a stamp; its art ships at bitmap resolution 2, so it draws at
        # 200%
        passes_of = coalesce(passes, {})
        return {
            'id': 's3k_objects', 'name': 'S3K objects', 'declarations': local,
            'properties': {'visible': False, 'size': 200, 'rotationStyle': 'left-right'},
            'scripts': [
                *coalesce(passes_of.get('before'), []),
                receive('s3k_objects_render', 'objects_render', [V.obj_draw_pass.set(0), call('s3k_objects_draw')]),
                *coalesce(passes_of.get('after'), []),
            ],
            'procedures': [render],
        }

    # ---- the result & its receipt ----

    def _check_placements(self):
        bodies = {p['id']: p['file']['body']['blocks'] for p in self.procedures}
        owners = self.zone.get('behavior', {})
        subtypes = self._items_of('subtype')
        for act, records in self.placements_by_map.items():
            coverage = _PlacementCoverage(self.dispatch, bodies, act, records, subtypes)
            for record in records:
                if 'reason' in record:
                    continue
                kind, row = record['kind'], record['row']
                owner = owners.get(kind)
                if owner is not None and row in coverage.handlers.get(owner, ()):
                    record['procedure'] = owner
                    continue
                if owner is None and (self.rows[row - 1]['is_platform'] or row in coverage.handled):
                    continue
                raise ValueError(f"Map {act} object {record['index']} ({kind}) has no runtime behavior")

    def _accounting(self):
        if not self.sk:
            return {}
        pools = Counter(row['kind'] for row in self.rows[self.pools[0] - 1:self.pools[1]])
        maps = {}
        total = sum(pools.values()) + len(self.tail_rows)
        for act, records in self.placements_by_map.items():
            layout = keyed(self.placements, act)
            children = sum(record.get('children', 0) for record in records)
            roots = sum('row' in record for record in records)
            rings = len(layout['rings'])
            total += roots + children + rings
            maps[f'act{act}'] = {
                'placements': len(records), 'roots': roots, 'children': children, 'rings': rings,
                'nonGameplay': sum('reason' in record for record in records), 'records': records,
                'parkedRings': [{'index': i, 'reason': ring['reason']} for i, ring in enumerate(layout['rings'])
                                if ring.get('parked')],
            }
        if total != len(self.rows):
            raise ValueError(f'Accounted for {total} of {len(self.rows)} object rows')
        return {'placementAccounting': {'maps': maps, 'pools': dict(pools), 'tail': len(self.tail_rows),
                                        'birdSlots': 4 if self.birds else 0}}

    # the same id can change roles between maps. use each resolved kind where the intake records it
    def _source_counts(self):
        counts, unsupported = {}, {}
        for act in self.acts if self.sk else (1, 2):
            placement = keyed(self.placements, act)
            if placement is None:
                continue
            prefix = f'act{act}' if act != 1 else ''
            counts[prefix + 'OriginalObjects' if prefix else 'originalObjects'] = len(placement['objects'])
            counts[prefix + 'OriginalRings' if prefix else 'originalRings'] = len(placement['rings'])
            if self.sk:
                ids = sorted({r['id'] for r in self.placements_by_map[act]
                              if 'reason' not in r and r.get('kind') in (None, 'unsupported')})
            else:
                ids = _unsupported(self.kinds, placement)
            unsupported[prefix + 'UnsupportedOriginalIds' if prefix else 'unsupportedOriginalIds'] = ids
        return counts, unsupported

    # the receipt: the draw table's, the window's, the placement counts, the ring spill's & the zone's own fields
    def _receipt(self, zone_metadata):
        rows = self.rows
        counts, unsupported = self._source_counts()
        # the receipt's objectWindow.wallRow names the first tail row
        return {
            'drawTable': self.native['metadata'] if self.stamping else self.draw_tables['metadata'],
            'objectWindow': {
                'chunk': 128, 'leftMargin': 1024, 'rightMargin': 1152, 'pools': self.pools, 'wallRow': self.first_tail,
                'retainedRows': self.unloads.count(0),
                'source': 'sonic3k.asm Load_Sprites (window per 128 px chunk, unload clears the respawn bit) and '
                          'Obj_PathSwap; rows keep their numbers and order, the window brackets them with monotone '
                          'reach cursors',
            },
            **counts,
            'stateRows': len(rows), 'rowRanges': self.row_ranges, 'projectileSlots': 16,
            'ringSpill': {
                'slots': 32, 'lifetimeTicks': 255, 'pickupDelayTicks': 64, 'gravity': 24 / 256, 'floorRebound': .75,
                'source': 'skdisasm Obj_Bouncing_Ring; explicit pickup delay and per-tick floor sweep adapted',
            },
            'enemyCounts': {kind: sum(1 for row in rows if row['kind'] == kind) for kind in self.enemies},
            **unsupported,
            **zone_metadata,
            **self._accounting(),
            'rows': [{key: row[key] for key in ('kind', 'source', 'x', 'y', 'subtype') if key in row} for row in rows],
        }

    # giantMedia is the giant ring sprite's art assignment, which tools/build/build.mjs assigns beside media
    def _result(self, target):
        zone_rows = coalesce(_call(self.zone, 'zoneRows', self.c), {})
        zone_metadata = coalesce(_call(self.zone, 'metadata', self.c), {})
        giant = self.giant
        targets = [target, giant['target']]
        # native pages already own the separate screen poses. the other zones get their crops from stage.py
        if not self.stamping and self.live('monitor'):
            wet = any(entry['name'] == 'monitor-2-wet' for entry in self.assets)
            targets.append(monitor.icon_target(chars=self.chars, place=self.place, wdy=self.wdy, wet=wet,
                                               interpolated=self.view['interpolated'], inverts=self.inverts))
        return {
            'declarations': self.declarations, 'procedures': self.procedures, 'rowsFill': 'obj_rows_fill',
            'targets': targets, 'fencedTargets': [sprite['name'] for sprite in targets],
            'compactTargets': [target['name']],
            'media': {'targetName': target['name'], 'entries': self.art['entries'], 'bitmapResolution': 2},
            'giantMedia': giant['media'],
            **zone_rows,
            'metadata': self._receipt(zone_metadata),
        }


_ROW_LISTS = {'obj_' + name for name in _COLUMNS}
_COMPARISONS = {'operator_equals': operator.eq, 'operator_lt': operator.lt, 'operator_gt': operator.gt}
_ARITHMETIC = {'operator_add': operator.add, 'operator_subtract': operator.sub, 'operator_multiply': operator.mul}
_CURSOR_LISTS = frozenset({'obj_nearby', 'obj_win_roam', 'bird_candidates', 'obj_platforms', 'obj_nearby_paths'})
_CURSOR_START_VARS = frozenset({'obj_win_obj_lo', 'obj_row_start'})
_KIND_SCALARS = frozenset({'obj_current_kind', 'obj_current_kind_id'})
_JS_SPACE = (' \t\n\r\v\f\xa0\ufeff\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007'
             '\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000')
# unique hashable sentinels for scratch values whose python identity would collide (NaN != NaN, True == 1)
_NAN = object()
_BOOL_TRUE = ('bool', True)
_BOOL_FALSE = ('bool', False)
_MAX_SUBTYPE_VALUES = 16
_MAX_OVERRIDES = 8
_MAX_ATOM_VARIANTS = 16
_MAX_BOUND_PAD = 4096
_MAX_PAIR_CROSS = 2048


@dataclass(frozen=True)
class _CoverageState:
    # possible (val, tag, overrides, pinned) atoms for obj_i:
    # val is a canonical scratch scalar or None; tag is None (unknown), '' (unplaced), or kind name;
    # overrides holds path-local (row_int, subtype_val_or_None) writes; pinned keeps surviving group leaders
    rows: frozenset
    # 0 unselected, 1 cursor-addressed (row writes validate), 2 guard-selected (any action validates)
    mode: int
    # tracked cursor aliases: (var_id, values_frozenset, mode)
    env: frozenset
    # canonical affine differences across obj_i & env: (var, leader, delta) where val(var) - val(leader) == delta
    relations: frozenset = frozenset()


_EMPTY_COVERAGE = _CoverageState(frozenset(), 0, frozenset())


# ---- scratch scalar semantics (mirrors scratch-vm util/cast.js & scratch3_operators.js) ----

def _norm_val(raw):
    if raw is None or raw is _NAN or raw is _BOOL_TRUE or raw is _BOOL_FALSE:
        return raw
    if isinstance(raw, bool):
        return _BOOL_TRUE if raw else _BOOL_FALSE
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        if pymath.isnan(raw):
            return _NAN
        if raw == 0.0:
            return 0
        if pymath.isfinite(raw) and raw.is_integer() and abs(raw) < 2 ** 53:
            return int(raw)
        return raw
    return raw if isinstance(raw, str) else None


def _is_finite_num(val):
    return isinstance(val, int) or (isinstance(val, float) and pymath.isfinite(val))


def _js_string_number(raw):
    text = raw.strip(_JS_SPACE)
    if not text:
        return 0.0
    if not text.isascii() or '_' in text:
        return pymath.nan
    if text in ('Infinity', '+Infinity'):
        return pymath.inf
    if text == '-Infinity':
        return -pymath.inf
    if text[:2].lower() in ('0x', '0b', '0o'):
        if len(text) <= 2 or text[2] in '+-':
            return pymath.nan
        try:
            return float(int(text, 0))
        except ValueError:
            return pymath.nan
        except OverflowError:
            return pymath.inf
    if any(ch in text.lower() for ch in 'in'):
        return pymath.nan
    try:
        return float(text)
    except ValueError:
        return pymath.nan


def _js_number(val):
    if val is _NAN:
        return pymath.nan
    if val is _BOOL_TRUE:
        return 1.0
    if val is _BOOL_FALSE:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    return _js_string_number(val) if isinstance(val, str) else 0.0


def _cast_number(val):
    num = _js_number(val)
    return 0.0 if pymath.isnan(num) else num


def _cast_string(val):
    if val is _NAN:
        return 'NaN'
    if val is _BOOL_TRUE:
        return 'true'
    if val is _BOOL_FALSE:
        return 'false'
    return val if isinstance(val, str) else js_string(val)


def _cast_compare(a, b):
    n1 = pymath.nan if isinstance(a, str) and not a.strip(_JS_SPACE) else _js_number(a)
    n2 = pymath.nan if isinstance(b, str) and not b.strip(_JS_SPACE) else _js_number(b)
    if pymath.isnan(n1) or pymath.isnan(n2):
        s1, s2 = _cast_string(a).lower(), _cast_string(b).lower()
        return -1 if s1 < s2 else 1 if s1 > s2 else 0
    return 0 if n1 == n2 else (-1 if n1 < n2 else 1)


def _cast_bool(val):
    if val is _BOOL_TRUE:
        return True
    if val is _BOOL_FALSE or val is _NAN:
        return False
    if isinstance(val, str):
        return val not in ('', '0') and val.lower() != 'false'
    return bool(val)


def _to_repeat_count(val):
    num = _cast_number(val)
    if num < .5:
        return 0
    if num > 2 ** 53:
        return pymath.inf
    whole = pymath.floor(num)
    return whole + (num - whole >= .5)


def _list_index(val, total_rows):
    if type(val) is int:
        return val if 1 <= val <= total_rows else None
    if val is None:
        return None
    if isinstance(val, str) and val == 'last':
        return total_rows if total_rows > 0 else None
    num = _cast_number(val)
    if not pymath.isfinite(num):
        return None
    idx = pymath.floor(num)
    return idx if 1 <= idx <= total_rows else None


def _eval_binary(op, a, b):
    na, nb = _cast_number(a), _cast_number(b)
    if op in _ARITHMETIC:
        return _norm_val(_ARITHMETIC[op](na, nb))
    if op == 'operator_divide':
        if nb == 0.0:
            return _NAN if na == 0.0 else (pymath.inf if na > 0 else -pymath.inf)
        return _norm_val(na / nb)
    if op == 'operator_mod':
        if nb == 0.0 or not pymath.isfinite(na):
            return _NAN
        return _norm_val(na if pymath.isinf(nb) else na % nb)
    return None


def _eval_mathop(fn, a):
    na = _cast_number(a)
    if fn == 'abs':
        return _norm_val(abs(na))
    if fn == 'floor':
        return _norm_val(pymath.floor(na) if pymath.isfinite(na) else na)
    if fn == 'ceiling':
        return _norm_val(pymath.ceil(na) if pymath.isfinite(na) else na)
    if fn == 'sqrt':
        return _norm_val(pymath.sqrt(na)) if na >= 0 else _NAN
    return None


# ---- canonical affine variable relations ----

def _rel_map(relations):
    return {var: (leader, delta) for var, leader, delta in relations}


def _rel_canon(mapping):
    groups = {}
    for var, (group, offset) in mapping.items():
        groups.setdefault(group, []).append((var, offset))
    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        leader, base = min(members, key=lambda item: item[0])
        for var, offset in members:
            out.append((var, leader, _norm_val(offset - base)))
    return frozenset(out)


def _rel_drop(relations, var):
    if not relations:
        return relations
    rm = _rel_map(relations)
    if var not in rm:
        return relations
    rm.pop(var)
    return _rel_canon(rm)


def _rel_shift(relations, var, step):
    if not relations:
        return relations
    rm = _rel_map(relations)
    if var not in rm:
        return relations
    if not _is_finite_num(step):
        rm.pop(var)
        return _rel_canon(rm)
    leader, delta = rm[var]
    rm[var] = (leader, _norm_val(delta + step))
    return _rel_canon(rm)


def _rel_link(relations, var, target, delta):
    if var == target:
        return _rel_shift(relations, var, delta)
    if not _is_finite_num(delta):
        return _rel_drop(relations, var)
    rm = _rel_map(relations)
    rm.pop(var, None)
    leader, base = rm.get(target, (target, 0))
    rm[target] = (leader, base)
    rm[var] = (leader, _norm_val(base + delta))
    return _rel_canon(rm)


def _rel_diff(rm, vals_of, u, v):
    if u == v:
        return 0
    if u in rm and v in rm and rm[u][0] == rm[v][0]:
        return _norm_val(rm[v][1] - rm[u][1])
    su, sv = vals_of(u), vals_of(v)
    if len(su) == 1 and len(sv) == 1:
        xu, xv = next(iter(su)), next(iter(sv))
        if _is_finite_num(xu) and _is_finite_num(xv):
            return _norm_val(xv - xu)
    return None


def _rel_join(a_rel, a_vals, b_rel, b_vals, shared):
    if len(shared) < 2:
        return frozenset()
    rma, rmb = _rel_map(a_rel), _rel_map(b_rel)
    vars_list = sorted(shared)
    adj = {v: [] for v in vars_list}
    for i, u in enumerate(vars_list):
        for v in vars_list[i + 1:]:
            diff = _rel_diff(rma, a_vals, u, v)
            if diff is not None and diff == _rel_diff(rmb, b_vals, u, v):
                adj[u].append((v, diff))
                adj[v].append((u, _norm_val(-diff)))
    mapping = {}
    for root in vars_list:
        if root in mapping or not adj[root]:
            continue
        mapping[root] = (root, 0)
        stack = [root]
        while stack:
            cur = stack.pop()
            _, cur_off = mapping[cur]
            for nxt, d in adj[cur]:
                if nxt not in mapping:
                    mapping[nxt] = (root, _norm_val(cur_off + d))
                    stack.append(nxt)
    return _rel_canon(mapping)


# ---- static AST inspection helpers ----

def _list_read(value):
    if isinstance(value, dict) and value.get('valueKind') == 'block' and value['value'].get('opcode') == 'data_itemoflist':
        return _list_id(value['value']), _inputs(value['value'])['INDEX']
    return None, None


# direct variable references in arithmetic/comparison trees (never list subscripts like obj_n in obj_nearby[obj_n])
def _expr_vars(value, *, include_subtype_index=False):
    if not isinstance(value, dict) or value.get('valueKind') != 'block':
        return ()
    node = value['value']
    op = node.get('opcode')
    if op == 'data_variable':
        vid = node['fields'][0]['value']['value']['id']
        return () if vid == 's3k_act' or vid in _KIND_SCALARS else (vid,)
    if op in _ARITHMETIC or op in ('operator_divide', 'operator_mod'):
        inp = _inputs(node)
        return _expr_vars(inp['NUM1'], include_subtype_index=include_subtype_index) + _expr_vars(
            inp['NUM2'], include_subtype_index=include_subtype_index)
    if op in ('operator_round', 'operator_mathop'):
        return _expr_vars(_inputs(node)['NUM'], include_subtype_index=include_subtype_index)
    if op in _COMPARISONS or op in ('operator_and', 'operator_or'):
        inp = _inputs(node)
        return _expr_vars(inp['OPERAND1'], include_subtype_index=include_subtype_index) + _expr_vars(
            inp['OPERAND2'], include_subtype_index=include_subtype_index)
    if op == 'operator_not':
        return _expr_vars(_inputs(node)['OPERAND'], include_subtype_index=include_subtype_index)
    if include_subtype_index and op == 'data_itemoflist' and _list_id(node) == 'obj_subtype':
        return _expr_vars(_inputs(node)['INDEX'], include_subtype_index=True)
    return ()


# affine cursor variable references (v, v +- literal, literal + v) for cursor-alias discovery
def _cursor_expr_vars(value):
    if not isinstance(value, dict) or value.get('valueKind') != 'block':
        return ()
    node = value['value']
    op = node.get('opcode')
    if op == 'data_variable':
        return (node['fields'][0]['value']['value']['id'],)
    if op in ('operator_add', 'operator_subtract'):
        inp = _inputs(node)
        a, b = inp['NUM1'], inp['NUM2']
        if b.get('valueKind') == 'literal':
            return _cursor_expr_vars(a)
        if op == 'operator_add' and a.get('valueKind') == 'literal':
            return _cursor_expr_vars(b)
    return ()


def _add_val(val, step):
    if type(val) is int and type(step) is int:
        return val + step
    return _eval_binary('operator_add', val, step)


def _rel_translate(var, src, src_val, rm):
    if var == src:
        return src_val
    if src_val is None or var not in rm or src not in rm or rm[var][0] != rm[src][0]:
        return None
    diff = _norm_val(rm[var][1] - rm[src][1])
    if diff == 0:
        return src_val
    return _add_val(src_val, diff) if _is_finite_num(src_val) else None


def _collect_cursor_refs(bodies):
    tracked, used, set_edges, all_edges = set(), set(), [], []
    for blocks in bodies.values():
        for node in statement_nodes(blocks):
            op = node.get('opcode', '')
            if op in ('data_setvariableto', 'data_changevariableby'):
                vid = node['fields'][0]['value']['value']['id']
                rhs = _cursor_expr_vars(_inputs(node)['VALUE'])
                if vid == 'obj_i':
                    tracked.update(rhs)
                elif rhs:
                    all_edges.append((vid, rhs))
                    if op == 'data_setvariableto':
                        set_edges.append((vid, rhs))
            elif op in ('data_itemoflist', 'data_replaceitemoflist') and _list_id(node) in _ROW_LISTS:
                tracked.update(_cursor_expr_vars(_inputs(node)['INDEX']))
            elif op in _COMPARISONS:
                sides = tuple(_inputs(node).values())
                for val in sides:
                    used.update(_expr_vars(val))
                for this, other in ((sides[0], sides[1]), (sides[1], sides[0])):
                    if _variable_id(this) == 'obj_i' and (ov := _variable_id(other)):
                        tracked.add(ov)
            elif op == 'control_repeat':
                used.update(_expr_vars(_inputs(node).get('TIMES', {})))
    return tracked, used, set_edges, all_edges


# follow row indices through copies (including nested cursor aliases used only in guards or repeat counts)
def _cursor_vars(bodies):
    tracked, used, set_edges, all_edges = _collect_cursor_refs(bodies)
    derived = (tracked - _CURSOR_START_VARS) | {'obj_i'}
    changed = True
    while changed:
        changed = False
        for vid, rhs in set_edges:
            if vid not in derived and vid not in _CURSOR_START_VARS and (set(rhs) & derived):
                derived.add(vid)
                changed = True
    tracked.update(derived & used)
    tracked -= {'obj_i', *_CURSOR_START_VARS}
    changed = True
    while changed:
        changed = False
        for vid, rhs in all_edges:
            if vid in tracked:
                more = set(rhs) - tracked - {'obj_i', *_CURSOR_START_VARS}
                if more:
                    tracked.update(more)
                    changed = True
    return frozenset(tracked)


def _always_stops(bodies, blocks, *, caller_halt=False, seen=frozenset()):
    for node in blocks:
        if node.get('nodeKind') == 'procedureCall':
            pid = node['procedureId']
            if pid in bodies and pid not in seen and _always_stops(bodies, bodies[pid], caller_halt=True,
                                                                   seen=seen | {pid}):
                return True
            continue
        op = node.get('opcode', '')
        if op == 'control_stop':
            option = node['fields'][0]['value']['value']
            if option == 'all' or (not caller_halt and option == 'this script'):
                return True
        elif op == 'control_forever':
            if not caller_halt or not _has_script_stop(_inputs(node)['SUBSTACK']['value']['blocks']):
                return True
        elif op == 'control_if_else':
            inp = _inputs(node)
            if (_always_stops(bodies, inp['SUBSTACK']['value']['blocks'], caller_halt=caller_halt, seen=seen)
                    and _always_stops(bodies, inp['SUBSTACK2']['value']['blocks'], caller_halt=caller_halt, seen=seen)):
                return True
    return False


def _has_script_stop(blocks):
    return any(node.get('opcode') == 'control_stop' and node['fields'][0]['value']['value'] == 'this script'
               for node in statement_nodes(blocks))


def _expr_reads_kind(value, written):
    for node in statement_nodes([value]) if isinstance(value, dict) and value.get('valueKind') != 'block' else (
            statement_nodes([value['value']]) if isinstance(value, dict) else ()):
        if node.get('opcode') == 'data_variable':
            vid = node['fields'][0]['value']['value']['id']
            if (vid == 'obj_current_kind' and not written[0]) or (vid == 'obj_current_kind_id' and not written[1]):
                return True
    return False


# check if blocks can read obj_current_kind / obj_current_kind_id before writing them
def _reads_kind_before_write(bodies, blocks, written=(False, False), seen=frozenset()):
    for node in blocks:
        if node.get('nodeKind') == 'procedureCall':
            pid = node['procedureId']
            if pid in bodies and pid not in seen:
                reads, written = _reads_kind_before_write(bodies, bodies[pid], written, seen | {pid})
                if reads:
                    return True, written
            continue
        op, inp = node.get('opcode', ''), _inputs(node)
        if any(val.get('valueKind') != 'statementSequence' and _expr_reads_kind(val, written) for val in inp.values()):
            return True, written
        if op == 'data_setvariableto':
            vid = node['fields'][0]['value']['value']['id']
            written = (written[0] or vid == 'obj_current_kind', written[1] or vid == 'obj_current_kind_id')
        elif op == 'control_if_else':
            r1, w1 = _reads_kind_before_write(bodies, inp['SUBSTACK']['value']['blocks'], written, seen)
            r2, w2 = (True, written) if r1 else _reads_kind_before_write(
                bodies, inp['SUBSTACK2']['value']['blocks'], written, seen)
            if r1 or r2:
                return True, written
            written = (w1[0] and w2[0], w1[1] and w2[1])
        elif 'SUBSTACK' in inp:
            if _reads_kind_before_write(bodies, inp['SUBSTACK']['value']['blocks'], written, seen)[0]:
                return True, written
    return False, written


def _reachable_procs(bodies, root):
    seen, stack = set(), [root]
    while stack:
        pid = stack.pop()
        if pid in seen or pid not in bodies:
            continue
        seen.add(pid)
        for node in statement_nodes(bodies[pid]):
            if node.get('nodeKind') == 'procedureCall' and node['procedureId'] in bodies:
                stack.append(node['procedureId'])
    return seen


def _ov_set(overrides, row, val):
    updated = dict(overrides)
    updated[row] = val
    if len(updated) > _MAX_OVERRIDES:
        return frozenset()
    return frozenset(updated.items())


def _narrow_vals_by_delta(vals, kept, delta):
    has_none = None in kept
    if delta == 0:
        return frozenset(v for v in vals if v in kept or (has_none and v is None))
    if not has_none and all(_is_finite_num(x) for x in kept):
        targets = {_add_val(x, delta) for x in kept}
        return frozenset(v for v in vals if v in targets or v is None)
    return vals


class _PlacementCoverage:
    """Follow gameplay calls with correlated cursor values, aliases, and per-path subtype overrides."""

    def __init__(self, dispatch, bodies, act, records, subtypes):
        self.dispatch, self.bodies, self.act = dispatch, bodies, act
        self.total_rows = len(subtypes)
        self.kinds = {r['row']: r['kind'] for r in records if 'reason' not in r}
        self.cursor_vars = _cursor_vars(bodies)
        self.lo_bound, self.hi_bound = self._cursor_bounds()
        self.row_reads_incoming_kind = (
            _reads_kind_before_write(bodies, bodies['s3k_object_row'])[0] if 's3k_object_row' in bodies else False
        )
        self.row_unplaced_guards = self._row_unplaced_guards()
        self.handled, self.handlers = set(), {}
        self.returns = []
        self.subtypes = {row: {_norm_val(subtypes[row - 1])} for row in self.kinds}
        # a reachable write can enable another branch on a later tick. only revisit
        # the map when a new pair appears, never widen unrelated rows or entire columns
        while True:
            before = sum(len(s) for s in self.subtypes.values())
            self.visited = {}
            initial_rows = frozenset((row, None, frozenset(), frozenset()) for row in self.kinds)
            entry = _CoverageState(initial_rows, 0, frozenset())
            for root in ('objects_motion', 'object_contacts', 'object_contacts_p2', 's3k_platform_contact',
                         's3k_machinery_controlled', 's3k_controlled_tick'):
                self._visit(root, entry)
            if sum(len(s) for s in self.subtypes.values()) == before:
                break

    def _cursor_bounds(self):
        lo, hi = 0, self.total_rows + 1
        tracked = self.cursor_vars | {'obj_i'}
        for blocks in self.bodies.values():
            for node in statement_nodes(blocks):
                if node.get('opcode') not in _COMPARISONS:
                    continue
                inp = _inputs(node)
                sides = (inp['OPERAND1'], inp['OPERAND2'])
                if not any(set(_cursor_expr_vars(side)) & tracked for side in sides):
                    continue
                for side in sides:
                    val = self._eval_const(side)
                    if _is_finite_num(val):
                        if -_MAX_BOUND_PAD <= val < lo:
                            lo = pymath.floor(val) - 1
                        if hi < val <= self.total_rows + _MAX_BOUND_PAD:
                            hi = pymath.ceil(val) + 1
        return lo, hi

    def _row_unplaced_guards(self):
        if 's3k_object_row' not in self.bodies:
            return frozenset()
        targets = set()
        for pid in _reachable_procs(self.bodies, 's3k_object_row'):
            for node in statement_nodes(self.bodies[pid]):
                if node.get('opcode') not in _COMPARISONS:
                    continue
                inp = _inputs(node)
                sides = (inp['OPERAND1'], inp['OPERAND2'])
                if not any('obj_i' in _expr_vars(side) for side in sides):
                    continue
                for side in sides:
                    val = self._eval_const(side)
                    if _is_finite_num(val):
                        row = _list_index(val, self.total_rows)
                        if row is not None and row not in self.kinds:
                            targets.add(row)
        return frozenset(targets)

    def _eval_const(self, value):
        if not isinstance(value, dict):
            return None
        kind = value.get('valueKind')
        if kind == 'literal':
            return _norm_val(value['value'])
        if kind != 'block':
            return None
        node = value['value']
        op, inp = node.get('opcode'), _inputs(node)
        if op == 'data_variable':
            return self.act if _variable_id(value) == 's3k_act' else None
        if op in _ARITHMETIC or op in ('operator_divide', 'operator_mod'):
            a, b = self._eval_const(inp['NUM1']), self._eval_const(inp['NUM2'])
            return None if a is None or b is None else _eval_binary(op, a, b)
        if op == 'operator_round':
            a = self._eval_const(inp['NUM'])
            if a is None:
                return None
            num = _cast_number(a)
            if not pymath.isfinite(num):
                return _norm_val(num)
            whole = pymath.floor(num)
            return _norm_val(whole + (num - whole >= .5))
        if op == 'operator_mathop':
            a = self._eval_const(inp['NUM'])
            return None if a is None else _eval_mathop(node['fields'][0]['value']['value'], a)
        return None

    # ---- state helpers & join ----

    @staticmethod
    def _env_map(state):
        return {v: (vals, mode) for v, vals, mode in state.env}

    @staticmethod
    def _vals_of(state):
        env = {v: vals for v, vals, _ in state.env}
        obj_vals = frozenset(a[0] for a in state.rows)
        return lambda var: obj_vals if var == 'obj_i' else env.get(var, frozenset())

    def _clean_pins(self, rows, env_keys, relations):
        if not any(a[3] for a in rows):
            return rows
        rm = _rel_map(relations)
        obj_group = rm['obj_i'][0] if 'obj_i' in rm else None
        return frozenset((
            val, tag, ov,
            frozenset(
                (v, pv) for v, pv in pinned
                if ov and v in env_keys and (obj_group is None or rm.get(v, (None,))[0] != obj_group)
            ) if pinned else pinned,
        ) for val, tag, ov, pinned in rows)

    def _compact_rows(self, rows):
        # bound per-(val, tag) override branching so conditional loops cannot grow 2^k atoms
        if len(rows) <= _MAX_ATOM_VARIANTS or not any(a[2] or a[3] for a in rows):
            return rows
        by_key = {}
        for val, tag, ov, pin in rows:
            by_key.setdefault((val, tag), []).append((ov, pin))
        if all(len(variants) <= _MAX_ATOM_VARIANTS for variants in by_key.values()):
            return rows
        out = set()
        for (val, tag), variants in by_key.items():
            if len(variants) <= _MAX_ATOM_VARIANTS:
                out.update((val, tag, ov, pin) for ov, pin in variants)
            else:
                common_ov = frozenset.intersection(*(ov for ov, _ in variants))
                out.add((val, tag, common_ov, frozenset()))
        return frozenset(out)

    def _join(self, a, b):
        if not a.rows:
            return b
        if not b.rows or a == b:
            return a
        ea, eb = self._env_map(a), self._env_map(b)
        shared_env = ea.keys() & eb.keys()
        env = frozenset((v, ea[v][0] | eb[v][0], min(ea[v][1], eb[v][1])) for v in shared_env)
        need_rel = bool(shared_env) and (
            bool(a.relations) or bool(b.relations)
            or any(len(ea[v][0]) == 1 and len(eb[v][0]) == 1 for v in shared_env)
        )
        relations = (
            _rel_join(a.relations, self._vals_of(a), b.relations, self._vals_of(b), shared_env | {'obj_i'})
            if need_rel else frozenset()
        )
        rows = self._compact_rows(self._clean_pins(a.rows | b.rows, shared_env, relations))
        return _CoverageState(rows, min(a.mode, b.mode), env, relations)

    def _join_all(self, states):
        # combine long cursor walks in pairs instead of copying every prefix
        while len(states) > 1:
            pending = iter(states)
            states = [self._join(first, next(pending, _EMPTY_COVERAGE)) for first in pending]
        return states[0] if states else _EMPTY_COVERAGE

    def _mark(self, name, rows):
        targets = {idx for val, _, _, _ in rows if (idx := _list_index(val, self.total_rows)) in self.kinds}
        if targets:
            self.handlers.setdefault(name, set()).update(targets)
            self.handled.update(targets)

    # ---- procedure & statement walk ----

    def _visit(self, name, state):
        # unloading can call home from motion, but initial state alone isn't gameplay
        if name in ('s3k_object_home', 's3k_ring_row'):
            return state
        if name not in self.bodies:
            if state.mode == 2:
                self._mark(name, state.rows)
            return state
        entry = replace(state, mode=0) if name == 's3k_object_row' and state.mode == 1 else state
        key = name, entry
        if key not in self.visited:
            self.visited[key] = _EMPTY_COVERAGE
            # stop this script returns from the innermost custom block to its caller
            self.returns.append([])
            after = self._walk(name, self.bodies[name], entry)
            returned = self.returns.pop()
            self.visited[key] = self._join_all([after, *returned])
        return self.visited[key]

    def _walk(self, name, blocks, state):
        for node in blocks:
            if not state.rows:
                break
            opcode = node.get('opcode', '')
            if node.get('nodeKind') == 'procedureCall':
                state = self._visit(node['procedureId'], state)
            elif opcode.startswith('control_'):
                state = self._control(name, node, state)
            elif opcode in ('data_setvariableto', 'data_changevariableby'):
                vid = node['fields'][0]['value']['value']['id']
                state = self._assign_obj_i(node, state) if vid == 'obj_i' else self._assign_var(name, vid, node, state)
            else:
                state = self._effect(name, node, state)
        return state

    # ---- unified Scratch expression evaluation ----

    def _is_evaluable(self, value, env_keys):
        if not isinstance(value, dict):
            return False
        kind = value.get('valueKind')
        if kind == 'literal':
            return True
        if kind != 'block':
            return False
        node = value['value']
        op, inp = node.get('opcode'), _inputs(node)
        if op == 'data_variable':
            vid = _variable_id(value)
            return vid in ('s3k_act', 'obj_i', 'obj_current_kind', 'obj_current_kind_id') or vid in env_keys
        if op == 'data_itemoflist':
            return _list_id(node) == 'obj_subtype' and self._is_evaluable(inp['INDEX'], env_keys)
        if op in _ARITHMETIC or op in ('operator_divide', 'operator_mod'):
            return self._is_evaluable(inp['NUM1'], env_keys) and self._is_evaluable(inp['NUM2'], env_keys)
        if op == 'operator_round':
            return self._is_evaluable(inp['NUM'], env_keys)
        if op == 'operator_mathop':
            return (node['fields'][0]['value']['value'] in ('abs', 'floor', 'ceiling', 'sqrt')
                    and self._is_evaluable(inp['NUM'], env_keys))
        if op in _COMPARISONS or op in ('operator_and', 'operator_or'):
            return self._is_evaluable(inp['OPERAND1'], env_keys) and self._is_evaluable(inp['OPERAND2'], env_keys)
        if op == 'operator_not':
            return self._is_evaluable(inp['OPERAND'], env_keys)
        return False

    def _resolve_related(self, var, atom, extra, rm):
        if atom is not None:
            for pv, pval in atom[3]:
                if (val := _rel_translate(var, pv, pval, rm)) is not None:
                    return (val,)
            if (val := _rel_translate(var, 'obj_i', atom[0], rm)) is not None:
                return (val,)
        if extra:
            for ev, eval_ in extra.items():
                if (val := _rel_translate(var, ev, eval_, rm)) is not None:
                    return (val,)
        return None

    def _resolve_var(self, var, state, atom, extra, env=None, rm=None):
        if var == 's3k_act':
            return (self.act,)
        if var == 'obj_i':
            if atom is not None:
                return None if atom[0] is None else (atom[0],)
            vals = {a[0] for a in state.rows}
            return None if None in vals or not vals else tuple(vals)
        if var == 'obj_current_kind':
            return (atom[1],) if atom is not None and atom[1] is not None else None
        if var == 'obj_current_kind_id':
            return (self.dispatch.ids.get(atom[1], 0),) if atom is not None and atom[1] is not None else None
        if rm is None:
            rm = _rel_map(state.relations)
        if (related := self._resolve_related(var, atom, extra, rm)) is not None:
            return related
        if env is None:
            env = self._env_map(state)
        if var in env:
            vals = env[var][0]
            if len(vals) == 1:
                only = next(iter(vals))
                return None if only is None else (only,)
            if atom is None and extra is None and None not in vals and len(vals) <= 64:
                return tuple(vals)
        return None

    def _read_subtype_values(self, row, atom):
        if row is None:
            return ('',)
        if atom is not None:
            for r, v in atom[2]:
                if r == row:
                    return None if v is None else (v,)
        if row in self.kinds:
            subs = self.subtypes[row]
            return None if None in subs else tuple(subs)
        return None

    def _eval_list_read(self, node, state, atom, extra, ctx):
        if _list_id(node) != 'obj_subtype':
            return None
        idx_vals = self._eval_values(_inputs(node)['INDEX'], state, atom, extra, ctx)
        if idx_vals is None:
            return None
        out = []
        for iv in idx_vals:
            subs = self._read_subtype_values(_list_index(iv, self.total_rows), atom)
            if subs is None:
                return None
            out.extend(subs)
        return tuple(dict.fromkeys(out))

    def _eval_bool_op(self, op, inp, state, atom, extra, ctx):
        if op == 'operator_not':
            la = self._eval_values(inp['OPERAND'], state, atom, extra, ctx)
            return None if la is None else tuple(dict.fromkeys(_BOOL_FALSE if _cast_bool(a) else _BOOL_TRUE for a in la))
        la = self._eval_values(inp['OPERAND1'], state, atom, extra, ctx)
        lb = self._eval_values(inp['OPERAND2'], state, atom, extra, ctx)
        if la is None or lb is None or len(la) * len(lb) > 64:
            return None
        if op in _COMPARISONS:
            cmp_op = _COMPARISONS[op]
            return tuple(dict.fromkeys(
                _BOOL_TRUE if cmp_op(_cast_compare(a, b), 0) else _BOOL_FALSE for a in la for b in lb
            ))
        is_and = op == 'operator_and'
        return tuple(dict.fromkeys(
            _BOOL_TRUE if ((_cast_bool(a) and _cast_bool(b)) if is_and else (_cast_bool(a) or _cast_bool(b)))
            else _BOOL_FALSE for a in la for b in lb
        ))

    def _eval_values(self, value, state, atom=None, extra=None, ctx=None):
        if not isinstance(value, dict):
            return None
        kind = value.get('valueKind')
        if kind == 'literal':
            val = _norm_val(value['value'])
            return None if val is None else (val,)
        if kind != 'block':
            return None
        node = value['value']
        op, inp = node.get('opcode'), _inputs(node)
        if op == 'data_variable':
            env, rm = ctx if ctx is not None else (None, None)
            return self._resolve_var(_variable_id(value), state, atom, extra, env, rm)
        if op in _ARITHMETIC or op in ('operator_divide', 'operator_mod'):
            la = self._eval_values(inp['NUM1'], state, atom, extra, ctx)
            lb = self._eval_values(inp['NUM2'], state, atom, extra, ctx)
            if la is None or lb is None or len(la) * len(lb) > 64:
                return None
            return tuple(dict.fromkeys(_eval_binary(op, a, b) for a in la for b in lb))
        if op == 'operator_round':
            la = self._eval_values(inp['NUM'], state, atom, extra, ctx)
            if la is None:
                return None
            return tuple(dict.fromkeys(
                _norm_val(n) if not pymath.isfinite(n := _cast_number(a))
                else _norm_val(pymath.floor(n) + (n - pymath.floor(n) >= .5)) for a in la
            ))
        if op == 'operator_mathop':
            la = self._eval_values(inp['NUM'], state, atom, extra, ctx)
            if la is None:
                return None
            res = [_eval_mathop(node['fields'][0]['value']['value'], a) for a in la]
            return None if any(r is None for r in res) else tuple(dict.fromkeys(res))
        if op == 'data_itemoflist':
            return self._eval_list_read(node, state, atom, extra, ctx)
        if op in _COMPARISONS or op in ('operator_not', 'operator_and', 'operator_or'):
            return self._eval_bool_op(op, inp, state, atom, extra, ctx)
        return None

    # extract (src_var_or_None, delta, exact_copy) for affine cursor expressions
    def _affine_source(self, value, state):
        const = self._eval_const(value)
        if const is not None:
            return None, const, True
        var = _variable_id(value)
        if var == 'obj_i' or var in self._env_map(state):
            return var, 0, True
        if isinstance(value, dict) and value.get('valueKind') == 'block':
            node = value['value']
            op = node.get('opcode')
            if op in ('operator_add', 'operator_subtract'):
                inp = _inputs(node)
                a, b = inp['NUM1'], inp['NUM2']
                cb = self._eval_const(b)
                if cb is not None and _is_finite_num(cb):
                    src = self._affine_source(a, state)
                    if src is not None and src[0] is not None:
                        step = cb if op == 'operator_add' else -cb
                        return src[0], _norm_val(src[1] + step), False
                if op == 'operator_add':
                    ca = self._eval_const(a)
                    if ca is not None and _is_finite_num(ca):
                        src = self._affine_source(b, state)
                        if src is not None and src[0] is not None:
                            return src[0], _norm_val(src[1] + ca), False
        return None

    def _shift_val(self, val, delta, exact_copy):
        if val is None:
            return None
        return val if exact_copy and delta == 0 else _add_val(val, delta)

    def _pin_before_leave(self, rows, leaving_var, relations):
        rm = _rel_map(relations)
        if leaving_var not in rm:
            return rows
        group, leave_off = rm[leaving_var]
        peers = [v for v, (g, _) in rm.items() if g == group and v != leaving_var]
        if not peers:
            return rows
        new_leader = min(peers)
        delta = _norm_val(rm[new_leader][1] - leave_off)
        if leaving_var == 'obj_i':
            if not any(a[2] for a in rows):
                return rows
            return frozenset((
                val, tag, ov,
                frozenset({**dict(pin), new_leader: self._shift_val(val, delta, delta == 0)}.items())
                if ov and val is not None and (delta == 0 or _is_finite_num(val)) else pin,
            ) for val, tag, ov, pin in rows)
        if not any(a[3] for a in rows):
            return rows
        out = set()
        for val, tag, ov, pin in rows:
            pdict = dict(pin)
            if leaving_var in pdict:
                old_val = pdict.pop(leaving_var)
                if old_val is not None and (delta == 0 or _is_finite_num(old_val)):
                    pdict[new_leader] = self._shift_val(old_val, delta, delta == 0)
                pin = frozenset(pdict.items())
            out.add((val, tag, ov, pin))
        return frozenset(out)

    def _retag_atoms(self, atoms):
        tags = {tag for _, tag, _, _ in atoms}
        vals = {val for val, _, _, _ in atoms}
        if len(tags) > 1 and len(vals) > 1:
            return frozenset((val, None, ov, pin) for val, _, ov, pin in atoms)
        return atoms

    def _assign_obj_i_change(self, value, state):
        step = self._eval_const(value)
        if step is not None and _is_finite_num(step):
            if step == 0 and all(_is_finite_num(a[0]) for a in state.rows):
                return state
            rows = frozenset(
                (_add_val(val, step) if val is not None else None, tag, ov, pin) for val, tag, ov, pin in state.rows
            )
            return replace(state, rows=rows, relations=_rel_shift(state.relations, 'obj_i', step))
        rows = self._pin_before_leave(state.rows, 'obj_i', state.relations)
        out = set()
        for atom in rows:
            deltas = self._eval_values(value, state, atom)
            if deltas is None or atom[0] is None:
                out.add((None, atom[1], atom[2], atom[3]))
            else:
                out.update((_add_val(atom[0], d), atom[1], atom[2], atom[3]) for d in deltas)
        new_mode = state.mode if all(a[0] is not None for a in out) else 0
        return replace(state, rows=frozenset(out), mode=new_mode, relations=_rel_drop(state.relations, 'obj_i'))

    def _assign_obj_i_affine(self, aff, state):
        src, delta, exact_copy = aff
        if src is None:
            rows = self._pin_before_leave(state.rows, 'obj_i', state.relations)
            return replace(state, rows=frozenset((delta, tag, ov, pin) for _, tag, ov, pin in rows),
                           mode=1, relations=_rel_drop(state.relations, 'obj_i'))
        if src == 'obj_i':
            new_rows = frozenset((self._shift_val(val, delta, exact_copy), tag, ov, pin) for val, tag, ov, pin in state.rows)
            can_link = exact_copy or all(_is_finite_num(a[0]) for a in state.rows)
            rel = _rel_shift(state.relations, 'obj_i', delta) if can_link else _rel_drop(state.relations, 'obj_i')
            return replace(state, rows=new_rows, relations=rel)
        env = self._env_map(state)
        src_vals, src_mode = env[src]
        rm = _rel_map(state.relations)
        if src in rm and 'obj_i' in rm and rm[src][0] == rm['obj_i'][0]:
            total_step = _norm_val(rm[src][1] - rm['obj_i'][1] + delta)
            new_rows = frozenset(
                (self._shift_val(val, total_step, exact_copy and total_step == 0), tag, ov, pin)
                for val, tag, ov, pin in state.rows
            )
            can_link = (exact_copy and total_step == 0) or all(_is_finite_num(a[0]) for a in state.rows)
            rel = _rel_shift(state.relations, 'obj_i', total_step) if can_link else _rel_drop(state.relations, 'obj_i')
            return replace(state, rows=new_rows, mode=src_mode, relations=rel)
        rows = self._pin_before_leave(state.rows, 'obj_i', state.relations)
        out, unpinned = set(), []
        for _, tag, ov, pin in rows:
            matched_pin = next((v for pv, pval in pin if (v := _rel_translate(src, pv, pval, rm)) is not None), None)
            if matched_pin is not None:
                out.add((self._shift_val(matched_pin, delta, exact_copy), tag, ov, pin))
            else:
                unpinned.append((tag, ov, pin))
        if unpinned:
            distinct_ctx = {(tag, ov, pin) for tag, ov, pin in unpinned}
            if len(distinct_ctx) * len(src_vals) <= 64:
                out.update(
                    (self._shift_val(sv, delta, exact_copy), tag, ov, pin)
                    for tag, ov, pin in distinct_ctx for sv in src_vals
                )
            else:
                tags = {tag for tag, _, _ in distinct_ctx}
                tag = next(iter(tags)) if len(tags) == 1 else None
                common_ov = frozenset.intersection(*(ov for _, ov, _ in distinct_ctx))
                out.update((self._shift_val(sv, delta, exact_copy), tag, common_ov, frozenset()) for sv in src_vals)
        can_link = exact_copy or all(_is_finite_num(sv) for sv in src_vals)
        rel = _rel_link(state.relations, 'obj_i', src, delta) if can_link else _rel_drop(state.relations, 'obj_i')
        return replace(state, rows=self._clean_pins(self._retag_atoms(frozenset(out)), env.keys(), rel),
                       mode=src_mode, relations=rel)

    def _assign_obj_i(self, node, state):
        value = _inputs(node)['VALUE']
        if node['opcode'] == 'data_changevariableby':
            return self._assign_obj_i_change(value, state)
        var = _variable_id(value)
        if var == 'obj_i':
            return state
        if var in _CURSOR_START_VARS or (
            isinstance(value, dict) and value.get('valueKind') == 'block'
            and value['value'].get('opcode') == 'data_itemoflist' and _list_id(value['value']) in _CURSOR_LISTS
        ):
            rows = self._pin_before_leave(state.rows, 'obj_i', state.relations)
            tags = {tag for _, tag, _, _ in rows}
            tag = next(iter(tags)) if len(tags) == 1 else None
            # keep only subtype overrides agreed by every incoming path to avoid N x M explosion on list loads
            common_ov = frozenset.intersection(*(ov for _, _, ov, _ in rows)) if rows else frozenset()
            new_rows = frozenset((r, tag, common_ov, frozenset()) for r in self.kinds)
            return replace(state, rows=new_rows, mode=0, relations=_rel_drop(state.relations, 'obj_i'))
        if (aff := self._affine_source(value, state)) is not None:
            return self._assign_obj_i_affine(aff, state)
        if not self._is_evaluable_state(value, state):
            rows = self._pin_before_leave(state.rows, 'obj_i', state.relations)
            return replace(state, rows=frozenset((None, tag, ov, pin) for _, tag, ov, pin in rows),
                           mode=0, relations=_rel_drop(state.relations, 'obj_i'))
        rows = self._pin_before_leave(state.rows, 'obj_i', state.relations)
        ctx = (self._env_map(state), _rel_map(state.relations))
        out = set()
        for atom in rows:
            vals = self._eval_values(value, state, atom, None, ctx)
            if vals is None:
                out.add((None, atom[1], atom[2], atom[3]))
            else:
                out.update((v, atom[1], atom[2], atom[3]) for v in vals)
        has_known = any(a[0] is not None for a in out)
        evars = _expr_vars(value)
        new_mode = state.mode if has_known and 'obj_i' in evars else (1 if has_known and not evars else 0)
        return replace(state, rows=frozenset(out), mode=new_mode, relations=_rel_drop(state.relations, 'obj_i'))

    def _assign_var(self, name, vid, node, state):
        value = _inputs(node)['VALUE']
        if vid == 'obj_current_kind_id':
            return self._sync_kind_scalar(value, state)
        if vid not in self.cursor_vars:
            if state.mode == 2 and vid != 'obj_current_kind':
                self._mark(name, state.rows)
            return state
        env = self._env_map(state)
        rows = state.rows
        rel = state.relations
        if node['opcode'] == 'data_changevariableby':
            step = self._eval_const(value)
            if vid in env and step is not None and _is_finite_num(step):
                vals, mode = env[vid]
                new_vals = frozenset(_eval_binary('operator_add', v, step) if v is not None else None for v in vals)
                env[vid] = (new_vals, mode)
                rel = _rel_shift(rel, vid, step)
                rows = frozenset((
                    val, tag, ov,
                    frozenset((pv, _eval_binary('operator_add', pval, step) if pv == vid else pval) for pv, pval in pin),
                ) for val, tag, ov, pin in rows)
            else:
                rows = self._pin_before_leave(rows, vid, rel)
                env.pop(vid, None)
                rel = _rel_drop(rel, vid)
            return replace(state, rows=self._clean_pins(rows, env.keys(), rel),
                           env=frozenset((v, vs, m) for v, (vs, m) in env.items()), relations=rel)

        # data_setvariableto
        aff = self._affine_source(value, state)
        if aff is not None:
            src, delta, exact_copy = aff
            if src is None:
                rows = self._pin_before_leave(rows, vid, rel)
                env[vid] = (frozenset({delta}), 1)
                rel = _rel_drop(rel, vid)
            else:
                if src == 'obj_i':
                    src_vals, src_mode = frozenset(a[0] for a in rows), state.mode
                else:
                    src_vals, src_mode = env[src]
                if src != vid:
                    rows = self._pin_before_leave(rows, vid, rel)
                new_vals = frozenset(self._shift_val(v, delta, exact_copy) for v in src_vals)
                if new_vals and new_vals != {None}:
                    env[vid] = (new_vals, src_mode)
                    can_link = exact_copy or all(_is_finite_num(v) for v in src_vals)
                    rel = _rel_link(rel, vid, src, delta) if can_link else _rel_drop(rel, vid)
                else:
                    env.pop(vid, None)
                    rel = _rel_drop(rel, vid)
        elif _variable_id(value) in _CURSOR_START_VARS or (
            isinstance(value, dict) and value.get('valueKind') == 'block'
            and value['value'].get('opcode') == 'data_itemoflist' and _list_id(value['value']) in _CURSOR_LISTS
        ):
            rows = self._pin_before_leave(rows, vid, rel)
            env[vid] = (frozenset(self.kinds), 0)
            rel = _rel_drop(rel, vid)
        else:
            rows = self._pin_before_leave(rows, vid, rel)
            rel = _rel_drop(rel, vid)
            vals = self._eval_over_state(value, state)
            if vals:
                mode = 1 if not _expr_vars(value, include_subtype_index=True) else (
                    state.mode if 'obj_i' in _expr_vars(value) else 0)
                env[vid] = (frozenset(vals), mode)
            else:
                env.pop(vid, None)
        return replace(state, rows=self._clean_pins(rows, env.keys(), rel),
                       env=frozenset((v, vs, m) for v, (vs, m) in env.items()), relations=rel)

    def _is_evaluable_state(self, expr, state):
        env_keys = {v for v, _, _ in state.env} if state.env else ()
        return self._is_evaluable(expr, env_keys)

    def _eval_over_state(self, expr, state):
        if not self._is_evaluable_state(expr, state):
            return None
        ctx = (self._env_map(state), _rel_map(state.relations))
        out = set()
        for atom in state.rows:
            vals = self._eval_values(expr, state, atom, None, ctx)
            if vals is None:
                return None
            out.update(vals)
        return out if out and None not in out else None

    def _sync_kind_scalar(self, value, state):
        col, idx_expr = _list_read(value)
        if col == 'obj_kind_id' and _variable_id(idx_expr) == 'obj_i':
            return replace(state, rows=frozenset(
                (val, self.kinds.get(_list_index(val, self.total_rows), ''), ov, pin)
                for val, _, ov, pin in state.rows
            ))
        out = set()
        for atom in state.rows:
            val, _, ov, pin = atom
            tag = None
            if col == 'obj_kind_id':
                idx_vals = self._eval_values(idx_expr, state, atom) or self._eval_values(idx_expr, state)
                if idx_vals is not None:
                    ks = {self.kinds.get(_list_index(iv, self.total_rows), '') for iv in idx_vals}
                    tag = next(iter(ks)) if len(ks) == 1 else None
            else:
                vals = self._eval_values(value, state, atom)
                if vals is not None and len(vals) == 1:
                    num = next(iter(vals))
                    if _is_finite_num(num):
                        ks = {k for k, cid in self.dispatch.ids.items() if cid == num} or {''}
                        tag = next(iter(ks)) if len(ks) == 1 else None
            out.add((val, tag, ov, pin))
        return replace(state, rows=self._retag_atoms(frozenset(out)))

    # ---- effects & row/subtype writes ----

    def _effect(self, name, node, state):
        if node.get('opcode') == 'data_replaceitemoflist' and _list_id(node) in _ROW_LISTS:
            return self._row_write(name, node, state)
        if state.mode == 2:
            self._mark(name, state.rows)
        return state

    def _index_mode_and_targets(self, index, state):
        aff = self._affine_source(index, state)
        rm = _rel_map(state.relations)
        env = self._env_map(state)
        if aff is not None:
            src, delta, exact_copy = aff
            if src is None:
                idx = _list_index(delta, self.total_rows)
                return ({idx} if idx in self.kinds else set()), 1, False
            if src == 'obj_i':
                targets = {
                    idx for val, _, _, _ in state.rows
                    if (idx := _list_index(self._shift_val(val, delta, exact_copy), self.total_rows)) in self.kinds
                }
                return targets, state.mode, True
            src_vals, src_mode = env[src]
            linked = src in rm and 'obj_i' in rm and rm[src][0] == rm['obj_i'][0]
            targets = {
                idx for sv in src_vals
                if (idx := _list_index(self._shift_val(sv, delta, exact_copy), self.total_rows)) in self.kinds
            }
            return targets, src_mode, linked
        vals = self._eval_over_state(index, state)
        if vals is not None:
            targets = {idx for v in vals if (idx := _list_index(v, self.total_rows)) in self.kinds}
            evars = set(_expr_vars(index))
            linked = 'obj_i' in evars
            mode = state.mode if linked else (1 if not evars else 0)
            return targets, mode, linked
        return set(), 0, False

    def _row_write(self, name, node, state):
        inputs = _inputs(node)
        index = inputs['INDEX']
        is_subtype = _list_id(node) == 'obj_subtype'
        if _variable_id(index) == 'obj_i':
            if state.mode >= 1:
                self._mark(name, state.rows)
        else:
            targets, idx_mode, linked = self._index_mode_and_targets(index, state)
            if targets and (idx_mode >= 1 or (linked and state.mode == 2)):
                self.handlers.setdefault(name, set()).update(targets)
                self.handled.update(targets)
        return self._subtype_write(state, index, inputs['ITEM']) if is_subtype else state

    def _record_subtype(self, row, val):
        if row not in self.kinds:
            return
        subs = self.subtypes[row]
        if None in subs:
            return
        subs.add(val)
        if len(subs) > _MAX_SUBTYPE_VALUES:
            subs.clear()
            subs.add(None)

    def _unlinked_groups(self, exprs, state):
        evars = set()
        for expr in exprs:
            evars.update(_expr_vars(expr, include_subtype_index=True))
        rm = _rel_map(state.relations)
        env = self._env_map(state)
        obj_group = rm['obj_i'][0] if 'obj_i' in rm else None
        groups = {}
        for v in evars:
            if v == 'obj_i' or v not in env or len(env[v][0]) <= 1:
                continue
            leader = rm[v][0] if v in rm else v
            if obj_group is not None and leader == obj_group:
                continue
            groups.setdefault(leader, env[leader][0])
        return groups

    def _subtype_write(self, state, index, item):
        unlinked = self._unlinked_groups((index, item), state)
        env = self._env_map(state)
        ctx = (env, _rel_map(state.relations))
        # avoid cartesian atom fanout on unlinked pool slots (e.g. s3k_animal_spawn writing subtype on 16 pool slots)
        targets, _, _ = self._index_mode_and_targets(index, state) if unlinked else (set(), 0, False)
        out = set()
        for atom in state.rows:
            val, tag, ov, pin = atom
            pin_vars = {pv for pv, _ in pin}
            open_leaders = [leader for leader in unlinked if leader not in pin_vars]
            if not open_leaders:
                self._apply_subtype_write(state, atom, index, item, None, ctx, out)
            elif (len(open_leaders) == 1 and targets
                  and len(state.rows) * len(env[open_leaders[0]][0]) <= 64):
                leader = open_leaders[0]
                for lv in env[leader][0]:
                    if lv is None:
                        out.add((val, tag, frozenset(), pin))
                    else:
                        self._apply_subtype_write(state, atom, index, item, {leader: lv}, ctx, out)
            else:
                for r in targets:
                    if (item_vals := self._eval_values(item, state, atom, None, ctx)) is not None:
                        for sv in item_vals:
                            self._record_subtype(r, sv)
                cleaned = frozenset((r, v) for r, v in ov if r not in targets) if targets else ov
                out.add((val, tag, cleaned, pin if cleaned else frozenset()))
        return replace(state, rows=frozenset(out))

    def _apply_subtype_write(self, state, atom, index, item, extra, ctx, out):
        val, tag, ov, pin = atom
        idx_vals = self._eval_values(index, state, atom, extra, ctx)
        if idx_vals is None:
            out.add((val, tag, frozenset(), pin))
            return
        item_vals = self._eval_values(item, state, atom, extra, ctx)
        new_pin = pin
        if extra:
            pdict = dict(pin)
            pdict.update(extra)
            new_pin = frozenset(pdict.items())
        for iv in idx_vals:
            row = _list_index(iv, self.total_rows)
            if row is None or row not in self.kinds:
                # out-of-range writes are no-ops; unplaced pool/child rows stay unknown
                out.add(atom)
                continue
            if item_vals is None:
                out.add((val, tag, _ov_set(ov, row, None), new_pin))
            else:
                for sv in item_vals:
                    self._record_subtype(row, sv)
                    out.add((val, tag, _ov_set(ov, row, sv), new_pin))

    # ---- control flow & loops ----

    def _window_converged(self, cur, nxt, entry_has_ov, seen_vals):
        if cur.mode or nxt.mode or nxt.env != cur.env or nxt.relations != cur.relations:
            return False
        if entry_has_ov:
            return False
        if any(a[3] or any(r in self.kinds and v is None for r, v in a[2]) for a in nxt.rows):
            return False
        if self.row_reads_incoming_kind:
            return nxt.rows <= cur.rows
        for v in {a[0] for a in nxt.rows} - seen_vals:
            row = _list_index(v, self.total_rows)
            if row in self.kinds or row in self.row_unplaced_guards:
                return False
        return True

    def _control(self, name, node, state):
        opcode, inputs = node['opcode'], _inputs(node)
        if opcode == 'control_stop':
            option = node['fields'][0]['value']['value']
            if option == 'this script':
                self.returns[-1].append(state)
            return _EMPTY_COVERAGE if option in ('this script', 'all') else state
        if 'SUBSTACK' not in inputs:
            return state
        body = inputs['SUBSTACK']['value']['blocks']
        if opcode in ('control_if', 'control_if_else'):
            return self._control_if(name, inputs, body, state)
        if opcode == 'control_repeat_until':
            return self._iterate_loop(name, body, state, cond=inputs['CONDITION'])
        if opcode == 'control_forever':
            return self._iterate_loop(name, body, state)
        # the camera window walks lo..hi in row order; stop early only once cross-iteration state converges
        if (name == 'objects_motion' and not state.mode and len(body) == 2
                and body[0].get('procedureId') == 's3k_object_row'
                and js_dumps(node) == js_dumps(_tick_rows(V.obj_win_obj_lo, V.obj_win_obj_hi - V.obj_win_obj_lo + 1)[1])
                and self.kinds.keys() <= {a[0] for a in state.rows}):
            return self._iterate_window(name, body, state)
        return self._control_repeat(name, inputs.get('TIMES', {}), body, state)

    def _iterate_window(self, name, body, state):
        seen, exits, visited_by_ctx = set(), [], {}
        entry_has_ov = any(a[2] or a[3] for a in state.rows)
        limit = max(self.hi_bound - self.lo_bound + 256, 4096)
        while state.rows and state not in seen:
            seen.add(state)
            exits.append(state)
            seen_vals = visited_by_ctx.setdefault((state.env, state.relations), set())
            seen_vals.update(a[0] for a in state.rows)
            nxt = self._walk(name, body, state)
            if self._window_converged(state, nxt, entry_has_ov, seen_vals):
                exits.append(nxt)
                break
            state = self._bound_state(nxt, widen=len(seen) >= limit)
        return self._join_all(exits)

    def _control_if(self, name, inputs, body, state):
        yes, positive = self._guard(inputs['CONDITION'], True, state)
        no, negative = self._guard(inputs['CONDITION'], False, state)
        other = inputs['SUBSTACK2']['value']['blocks'] if 'SUBSTACK2' in inputs else []
        yes_in = replace(yes, mode=max(yes.mode, 2)) if positive and yes.rows else yes
        no_in = replace(no, mode=max(no.mode, 2)) if negative and no.rows else no
        left = self._walk(name, body, yes_in)
        right = self._walk(name, other, no_in)
        # only a real stop in the other arm extends a kind guard past the conditional
        if not left.rows:
            if yes.rows or not negative or _always_stops(self.bodies, body):
                return right
            return replace(right, mode=min(right.mode, state.mode))
        if not right.rows:
            if no.rows or not positive or _always_stops(self.bodies, other):
                return left
            return replace(left, mode=min(left.mode, state.mode))
        return self._join(left, right)

    def _control_repeat(self, name, times, body, state):
        const = self._eval_const(times)
        if const is not None:
            return self._repeat(name, body, state, _to_repeat_count(const))
        if not self._is_evaluable_state(times, state):
            return self._repeat(name, body, state, None)
        unlinked = self._unlinked_groups((times,), state)
        ctx = (self._env_map(state), _rel_map(state.relations))
        if not unlinked:
            # repeat evaluates TIMES once per entry atom before the body can advance the cursor
            groups = {}
            for atom in state.rows:
                vals = self._eval_values(times, state, atom, None, ctx)
                if vals is None:
                    groups.setdefault(None, set()).add(atom)
                else:
                    for v in vals:
                        groups.setdefault(_to_repeat_count(v), set()).add(atom)
            if len(groups) == 1:
                only_count = next(iter(groups))
                return self._repeat(name, body, state, only_count)
            return self._join_all([
                self._repeat(name, body, self._narrow_rows(state, frozenset(atoms)), count)
                for count, atoms in groups.items()
            ])
        if len(unlinked) == 1 and not ('obj_i' in _expr_vars(times, include_subtype_index=True)):
            leader, lvals = next(iter(unlinked.items()))
            groups = {}
            for lv in lvals:
                vals = None if lv is None else self._eval_values(times, state, None, {leader: lv}, ctx)
                if vals is None:
                    groups.setdefault(None, set()).add(lv)
                else:
                    for v in vals:
                        groups.setdefault(_to_repeat_count(v), set()).add(lv)
            if len(groups) == 1:
                return self._repeat(name, body, state, next(iter(groups)))
            env = self._env_map(state)
            return self._join_all([
                self._repeat(name, body, self._narrow_var(state, leader, frozenset(vs), env[leader][1])[0], count)
                for count, vs in groups.items()
            ])
        return self._repeat(name, body, state, None)

    def _repeat(self, name, body, state, count):
        if count is None or count == pymath.inf:
            return self._iterate_loop(name, body, state, repeat=count is None)
        seen = {}
        while count and state.rows:
            if state in seen:
                count %= seen[state] - count
                if not count:
                    break
            seen[state] = count
            state = self._walk(name, body, state)
            count -= 1
        return state

    def _bound_val(self, val):
        if _is_finite_num(val) and not (self.lo_bound <= val <= self.hi_bound):
            return None
        return val

    def _bound_state(self, state, *, widen=False):
        if not state.rows:
            return state
        if widen:
            rows = frozenset((None, None, frozenset(), frozenset()) for _ in (0,))
            return _CoverageState(rows, 0, frozenset())
        lo, hi = self.lo_bound, self.hi_bound
        row_oob = any(_is_finite_num(a[0]) and not (lo <= a[0] <= hi) for a in state.rows)
        env_oob = any(any(_is_finite_num(x) and not (lo <= x <= hi) for x in vals) for _, vals, _ in state.env)
        if not row_oob and not env_oob:
            return state
        rel = state.relations
        new_rows = state.rows
        if row_oob:
            rel = _rel_drop(rel, 'obj_i')
            new_rows = frozenset((self._bound_val(val), tag, ov, pin) for val, tag, ov, pin in state.rows)
        new_env = state.env
        if env_oob:
            built = []
            for v, vals, mode in state.env:
                bvals = frozenset(self._bound_val(x) for x in vals)
                if None in bvals and None not in vals:
                    rel = _rel_drop(rel, v)
                if bvals != {None}:
                    built.append((v, bvals, mode))
            new_env = frozenset(built)
        env_keys = {v for v, _, _ in new_env}
        return _CoverageState(self._clean_pins(new_rows, env_keys, rel), state.mode, new_env, rel)

    def _iterate_loop(self, name, body, state, *, repeat=False, cond=None):
        # only a completed iteration can reach the next guard. extrapolating a stride
        # skips stops and can admit rows beyond the first successful until test
        seen, exits = set(), []
        limit = max(self.hi_bound - self.lo_bound + 256, 4096)
        while state.rows and state not in seen:
            seen.add(state)
            if repeat:
                exits.append(state)
            elif cond is not None:
                leave, selected = self._guard(cond, True, state)
                if leave.rows:
                    exits.append(replace(leave, mode=2) if selected else leave)
                state, selected = self._guard(cond, False, state)
                if not state.rows:
                    break
                if selected:
                    state = replace(state, mode=2)
            state = self._bound_state(self._walk(name, body, state), widen=len(seen) >= limit)
        return self._join_all(exits)

    # ---- guards, comparisons & narrowing ----

    def _narrow_rows(self, state, kept):
        if not kept:
            return _EMPTY_COVERAGE
        if kept == state.rows:
            return state
        rm = _rel_map(state.relations)
        env = self._env_map(state)
        if 'obj_i' in rm:
            group, obj_off = rm['obj_i']
            kept_vals = {a[0] for a in kept}
            for var, (g, off) in rm.items():
                if var != 'obj_i' and g == group and var in env:
                    vvals, vmode = env[var]
                    nvals = _narrow_vals_by_delta(vvals, kept_vals, _norm_val(off - obj_off))
                    env[var] = (nvals or vvals, vmode)
        return replace(state, rows=kept, env=frozenset((v, vs, m) for v, (vs, m) in env.items()))

    def _filter_pinned_atoms(self, rows, var, kept, rm):
        if not any(a[3] for a in rows):
            return rows
        return frozenset(
            atom for atom in rows
            if all((v := _rel_translate(var, pv, pval, rm)) is None or v in kept for pv, pval in atom[3])
        )

    def _narrow_var(self, state, var, kept, mode):
        if not kept:
            return _EMPTY_COVERAGE, False
        rm = _rel_map(state.relations)
        env = self._env_map(state)
        env[var] = (kept, mode)
        rows = state.rows
        if var in rm:
            group, var_off = rm[var]
            for peer, (g, off) in rm.items():
                if peer == var or g != group:
                    continue
                delta = _norm_val(off - var_off)
                if peer == 'obj_i':
                    allowed = _narrow_vals_by_delta({a[0] for a in rows}, kept, delta)
                    rows = frozenset(a for a in rows if a[0] in allowed)
                elif peer in env:
                    pvals, pmode = env[peer]
                    env[peer] = (_narrow_vals_by_delta(pvals, kept, delta), pmode)
        rows = self._filter_pinned_atoms(rows, var, kept, rm)
        if not rows or any(not vs for vs, _ in env.values()):
            return _EMPTY_COVERAGE, False
        return replace(state, rows=rows, env=frozenset((v, vs, m) for v, (vs, m) in env.items())), False

    # an unknown runtime condition leaves both branches open, but neither proves selection
    def _guard(self, value, truth, state):
        if not state.rows:
            return _EMPTY_COVERAGE, False
        if value.get('valueKind') != 'block':
            val = _norm_val(_literal(value))
            return (state, False) if _cast_bool(val) == truth else (_EMPTY_COVERAGE, False)
        node = value['value']
        opcode, inputs = node.get('opcode'), _inputs(node)
        if opcode == 'operator_not':
            return self._guard(inputs['OPERAND'], not truth, state)
        if opcode in ('operator_and', 'operator_or'):
            if (opcode == 'operator_and') == truth:
                left, first = self._guard(inputs['OPERAND1'], truth, state)
                right, second = self._guard(inputs['OPERAND2'], truth, left)
                return right, first or second
            left, first = self._guard(inputs['OPERAND1'], truth, state)
            right, second = self._guard(inputs['OPERAND2'], truth, state)
            if not left.rows:
                return right, second
            if not right.rows:
                return left, first
            return self._join(left, right), first and second
        if opcode not in _COMPARISONS:
            return state, False
        return self._comparison(node, inputs['OPERAND1'], inputs['OPERAND2'], truth, state)

    def _comparison(self, node, left, right, truth, state):
        compare = _COMPARISONS[node['opcode']]
        # kind tests first (handles obj_kind_id[expr], obj_kind[expr], flag lists, and kind scalars)
        if compare is operator.eq:
            target, kinds = self._kind_target(node, left, right, state)
            if kinds is not None:
                return self._filter_kind(target, kinds, truth, state)

        # quick O(1) reject when either operand reads an untracked runtime value (e.g. obj_x, player_x, stage_ticks)
        env_keys = {v for v, _, _ in state.env} if state.env else ()
        if not (self._is_evaluable(left, env_keys) and self._is_evaluable(right, env_keys)):
            return state, False

        # check if both sides are pure constants
        lconst, rconst = self._eval_const(left), self._eval_const(right)
        if lconst is not None and rconst is not None:
            return (state, False) if compare(_cast_compare(lconst, rconst), 0) == truth else (_EMPTY_COVERAGE, False)

        unlinked = self._unlinked_groups((left, right), state)
        lvars = set(_expr_vars(left, include_subtype_index=True))
        rvars = set(_expr_vars(right, include_subtype_index=True))
        all_vars = lvars | rvars
        rm = _rel_map(state.relations)
        obj_group = rm['obj_i'][0] if 'obj_i' in rm else None
        touches_obj = 'obj_i' in all_vars or any(v in rm and rm[v][0] == obj_group for v in all_vars)

        # case 1: depends only on obj_i (and vars linked to obj_i / singletons / subtype reads)
        if not unlinked:
            return self._compare_on_atoms((left, right), compare, truth, state, (lconst, rconst))

        # case 2: depends on one unlinked env group and not obj_i (e.g. b == 2, saved == 1, subtype[saved] == 0)
        if len(unlinked) == 1 and not touches_obj:
            return self._compare_on_var_group((left, right), compare, truth, state, next(iter(unlinked)), (lconst, rconst))

        # case 3: obj_i compared directly against one unlinked env var/group (e.g. saved == obj_i, obj_i < saved)
        if len(unlinked) == 1 and touches_obj:
            return self._compare_obj_and_group(left, right, compare, truth, state, next(iter(unlinked)))

        return state, False

    def _subtype_narrow_atom(self, atom, expr, other_vals, compare, truth, reverse, state):
        col, idx_expr = _list_read(expr)
        if col != 'obj_subtype':
            return None
        idx_vals = self._eval_values(idx_expr, state, atom)
        if idx_vals is None or len(idx_vals) != 1:
            return None
        row = _list_index(idx_vals[0], self.total_rows)
        if row is None or row not in self.kinds or any(r == row for r, _ in atom[2]):
            return None
        subs = self.subtypes[row]
        if None in subs or len(subs) <= 1:
            return None
        kept = [
            sv for sv in subs
            if any(compare(_cast_compare(ov, sv) if reverse else _cast_compare(sv, ov), 0) == truth for ov in other_vals)
        ]
        if not kept:
            return []
        if len(kept) == 1:
            return [(atom[0], atom[1], _ov_set(atom[2], row, kept[0]), atom[3])]
        return [atom]

    def _compare_on_atoms(self, sides, compare, truth, state, consts):
        left, right = sides
        lconst, rconst = consts
        lvars = set(_expr_vars(left, include_subtype_index=True))
        rvars = set(_expr_vars(right, include_subtype_index=True))
        ctx = (self._env_map(state), _rel_map(state.relations))
        # cursor equality against a constant (or constant-valued var independent of obj_i) proves selection
        one_const = (lconst is not None and bool(rvars)) or (rconst is not None and bool(lvars))
        l_sub = _list_read(left)[0] == 'obj_subtype'
        r_sub = _list_read(right)[0] == 'obj_subtype'
        if not one_const and compare is operator.eq and truth and not (l_sub or r_sub):
            l_single = not ('obj_i' in lvars) and 'obj_i' in rvars and (lv := self._eval_values(left, state, None, None, ctx)) and len(lv) == 1
            r_single = not ('obj_i' in rvars) and 'obj_i' in lvars and (rv := self._eval_values(right, state, None, None, ctx)) and len(rv) == 1
            one_const = bool(l_single or r_single)
        selects = truth and compare is operator.eq and one_const and not (l_sub or r_sub)
        kept = set()
        any_unknown_expr = False
        for atom in state.rows:
            lvals = self._eval_values(left, state, atom, None, ctx)
            rvals = self._eval_values(right, state, atom, None, ctx)
            if lvals is None or rvals is None:
                if atom[0] is None and selects:
                    continue
                if atom[0] is not None:
                    any_unknown_expr = True
                kept.add(atom)
                continue
            if l_sub and not r_sub:
                narrowed = self._subtype_narrow_atom(atom, left, rvals, compare, truth, False, state)
                if narrowed is not None:
                    kept.update(narrowed)
                    continue
            if r_sub and not l_sub:
                narrowed = self._subtype_narrow_atom(atom, right, lvals, compare, truth, True, state)
                if narrowed is not None:
                    kept.update(narrowed)
                    continue
            if any(compare(_cast_compare(lv, rv), 0) == truth for lv in lvals for rv in rvals):
                kept.add(atom)
        if not kept:
            return _EMPTY_COVERAGE, False
        return self._narrow_rows(state, frozenset(kept)), (selects and not any_unknown_expr)

    def _compare_on_var_group(self, sides, compare, truth, state, leader, consts):
        left, right = sides
        lconst, rconst = consts
        env = self._env_map(state)
        lvals_all, lmode = env[leader]
        selects = truth and compare is operator.eq and (lconst is not None or rconst is not None) and (
            _list_read(left)[0] != 'obj_subtype' and _list_read(right)[0] != 'obj_subtype'
        )
        has_sub = _list_read(left)[0] == 'obj_subtype' or _list_read(right)[0] == 'obj_subtype'
        kept_vals = set()
        for lv in lvals_all:
            if lv is None:
                if not selects:
                    kept_vals.add(None)
                continue
            extra = {leader: lv}
            if has_sub and any(a[2] for a in state.rows):
                matched = False
                for atom in state.rows:
                    if any(pv == leader and pval != lv for pv, pval in atom[3]):
                        continue
                    la = self._eval_values(left, state, atom, extra)
                    lb = self._eval_values(right, state, atom, extra)
                    if la is None or lb is None or any(compare(_cast_compare(a, b), 0) == truth for a in la for b in lb):
                        matched = True
                        break
                if matched:
                    kept_vals.add(lv)
            else:
                la = self._eval_values(left, state, None, extra)
                lb = self._eval_values(right, state, None, extra)
                if la is None or lb is None or any(compare(_cast_compare(a, b), 0) == truth for a in la for b in lb):
                    kept_vals.add(lv)
        if not kept_vals:
            return _EMPTY_COVERAGE, False
        target_var = _variable_id(right if lconst is not None else left)
        new_mode = 2 if (selects and target_var == leader) else lmode
        state, _ = self._narrow_var(state, leader, frozenset(kept_vals), new_mode)
        if selects and target_var and target_var != leader and target_var in self._env_map(state):
            env2 = self._env_map(state)
            env2[target_var] = (env2[target_var][0], 2)
            state = replace(state, env=frozenset((v, vs, m) for v, (vs, m) in env2.items()))
        return state, False

    def _compare_obj_and_group(self, left, right, compare, truth, state, leader):
        env = self._env_map(state)
        lvals_all, lmode = env[leader]
        # fast O(N) path for direct obj_i == var (common in contact/target tests on large maps)
        vl, vr = _variable_id(left), _variable_id(right)
        if compare is operator.eq and ((vl == 'obj_i' and vr in env) or (vr == 'obj_i' and vl in env)):
            other = vr if vl == 'obj_i' else vl
            ovals, omode = env[other]
            if truth:
                if None in ovals or any(a[0] is None for a in state.rows):
                    return state, False
                kept_rows = frozenset(a for a in state.rows if a[0] in ovals)
                kept_o = frozenset(v for v in ovals if any(a[0] == v for a in kept_rows))
                if not kept_rows or not kept_o:
                    return _EMPTY_COVERAGE, False
                state = self._narrow_rows(state, kept_rows)
                state, _ = self._narrow_var(state, other, kept_o, omode)
                rel = _rel_link(state.relations, 'obj_i', other, 0)
                return replace(state, relations=rel), (omode == 2)
            return state, False
        if len(state.rows) * len(lvals_all) > _MAX_PAIR_CROSS:
            return state, False
        kept_rows, kept_vals = set(), set()
        for atom in state.rows:
            for lv in lvals_all:
                if lv is None:
                    kept_rows.add(atom)
                    kept_vals.add(None)
                    continue
                extra = {leader: lv}
                la = self._eval_values(left, state, atom, extra)
                lb = self._eval_values(right, state, atom, extra)
                if la is None or lb is None or any(compare(_cast_compare(a, b), 0) == truth for a in la for b in lb):
                    kept_rows.add(atom)
                    kept_vals.add(lv)
        if not kept_rows or not kept_vals:
            return _EMPTY_COVERAGE, False
        state = self._narrow_rows(state, frozenset(kept_rows))
        state, _ = self._narrow_var(state, leader, frozenset(kept_vals), lmode)
        return state, False

    def _kind_target(self, node, left, right, state):
        kinds = self.dispatch._test_kinds(node)
        if kinds is not None:
            return 'scalar', kinds
        for operand, other in ((left, right), (right, left)):
            const = self._eval_const(other)
            if const is None:
                continue
            num = const if _is_finite_num(const) else None
            if _variable_id(operand) == 'obj_current_kind_id' and num is not None:
                return 'scalar', {kind for kind, code in self.dispatch.ids.items() if code == num}
            col, idx_expr = _list_read(operand)
            if col == 'obj_kind_id' and num is not None:
                return idx_expr, {kind for kind, code in self.dispatch.ids.items() if code == num}
            if col == 'obj_kind' and isinstance(const, str):
                return idx_expr, {const.lower()}
            if col in self.dispatch.lists and const in (1, '1'):
                sub_col, sub_idx = _list_read(idx_expr)
                if sub_col == 'obj_kind_id':
                    return sub_idx, set(self.dispatch.lists[col])
        return None, None

    def _filter_kind(self, target, kinds, truth, state):
        if target == 'scalar':
            if truth:
                kept = frozenset(a for a in state.rows if (a[1] in kinds) or (a[1] is None and bool(kinds)))
                selects = bool(kept) and all(
                    a[1] is not None and self.kinds.get(_list_index(a[0], self.total_rows)) in kinds for a in kept
                )
            else:
                kept = frozenset(a for a in state.rows if a[1] is None or a[1] not in kinds)
                selects = False
            return (self._narrow_rows(state, kept), selects) if kept else (_EMPTY_COVERAGE, False)
        var = _variable_id(target)
        if var == 'obj_i':
            match = frozenset(a for a in state.rows if self.kinds.get(_list_index(a[0], self.total_rows)) in kinds)
            kept = match if truth else state.rows - match
            return (self._narrow_rows(state, kept), truth) if kept else (_EMPTY_COVERAGE, False)
        env = self._env_map(state)
        if var in env:
            vvals, vmode = env[var]
            match = frozenset(v for v in vvals if self.kinds.get(_list_index(v, self.total_rows)) in kinds)
            kept = match if truth else vvals - match
            return self._narrow_var(state, var, kept, 2 if truth else vmode)
        const = self._eval_const(target)
        if const is not None:
            row = _list_index(const, self.total_rows)
            if row in self.kinds:
                return (state, False) if ((self.kinds[row] in kinds) == truth) else (_EMPTY_COVERAGE, False)
            return (state, False) if (not truth) else (_EMPTY_COVERAGE, False)
        # computed index expression (e.g. obj_kind_id[i + 1] == ...)
        kept = set()
        for atom in state.rows:
            vals = self._eval_values(target, state, atom)
            if vals is None:
                kept.add(atom)
            elif any((self.kinds.get(_list_index(v, self.total_rows)) in kinds) == truth for v in vals):
                kept.add(atom)
        return (self._narrow_rows(state, frozenset(kept)), False) if kept else (_EMPTY_COVERAGE, False)


def _excluded(o, reason):
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(f'Non-gameplay placement needs a reason: {o}')
    return {'index': o['index'], 'id': o['id'], 'reason': reason}


def _placement_record(o, row, root, first, last):
    kind = row['kind']
    if not kind or kind == 'unsupported':
        raise ValueError(f'No object kind after initRow for {o}')
    record = {'index': o['index'], 'id': o['id'], 'kind': kind, 'row': root, 'children': last - first - 1}
    if o.get('parked'):
        record.update(_excluded(o, o.get('reason')))
    elif kind == 'still-sprite':
        if o.get('label') != 'Obj_StillSprite':
            raise ValueError(f'Unexpected fixed decoration {o}')
        record.update(_excluded(o, 'Obj_StillSprite draws a fixed mapping without collision.'))
    return record


def _giant_ring_art(a):
    kind = a.get('kind')
    return isinstance(kind, str) and kind.startswith('giant-ring')


# each row's home_ columns from its layout state, w/ the engine's width & flip where the row sets none
def _set_homes(rows):
    for row in rows:
        row['home_x'] = row['x']
        row['home_y'] = row['y']
        row['home_flip'] = coalesce(row.get('flip'), 1)
        row['home_frame'] = coalesce(row.get('frame'), 0)
        row['home_state'] = coalesce(row.get('state'), 0)
        if row.get('width') is None:
            row['width'] = 6 if row['kind'] == 'projectile' else 16
        if row.get('flip') is None:
            row['flip'] = 1


# * per span, max_before[i] is the furthest right any row up to i reaches & min_after[i] the furthest left any row
# from i on reaches; both rise w/ i, so the rows meeting a window are one run the cursors bracket (others hold 0)
def _reach_bounds(spans, reach):
    max_before, min_after = [0] * len(reach), [0] * len(reach)
    for span in spans.values():
        for first, last in (span['objects'], span['rings']):
            furthest = -pymath.inf
            for r in range(first, last + 1):
                furthest = max(furthest, reach[r - 1][1])
                max_before[r - 1] = furthest
            furthest = pymath.inf
            for r in range(last, first - 1, -1):
                furthest = min(furthest, reach[r - 1][0])
                min_after[r - 1] = furthest
    return max_before, min_after


# an act's placed ids the zone's kinds leave unsupported, or None where the act has no placements
def _unsupported(kinds, placement):
    if placement is None:
        return None
    ids = ordered_unique(o['id'] for o in placement['objects'] if _kind_of_id(kinds, o['id']) == 'unsupported')
    return sorted(ids)


# ---- the procedures create_objects assembles; each takes the zone's fragments it splices, already built ----

# the flag's first statement: each copy appends its twin's item at its own next index, each zero column the sum
# 0 + 0, a number where a literal 0 would be the string turbowarp types it as, and the kind column its row's name
def _rows_fill(filled, copies, zeros):
    return procedure('obj_rows_fill', [
        [L['obj_' + name].clear() for name in filled],
        repeat(L.obj_home_x.length, [
            [L['obj_' + name].append(L['obj_home_' + name][L['obj_' + name].length + 1]) for name in copies],
            [L['obj_' + name].append(add(0, 0)) for name in zeros],
            L.obj_kind.append(L.obj_kind_names[L.obj_kind_id[L.obj_kind.length + 1]]),
        ]),
    ])


# finalize one stable pose after all contacts; the zone's poses set it, w/ grips taking precedence over wind
def _pose_update(poses):
    same_pose = V.obj_player_pose.eq(V.obj_previous_pose) & V.obj_player_pose_object.eq(V.obj_previous_pose_object)
    return procedure('s3k_player_pose_update', [
        V.obj_previous_pose.set(V.obj_player_pose), V.obj_previous_pose_object.set(V.obj_player_pose_object),
        V.obj_player_pose.set(''), V.obj_player_pose_object.set(0), V.obj_player_pose_facing.set(V.facing),
        V.obj_player_anchor_x.set(V.player_x), V.obj_player_anchor_y.set(V.player_y),
        poses,
        when(V.obj_player_pose.eq(''), [V.obj_player_pose_ticks.set(0)], else_=[
            when(same_pose, [V.obj_player_pose_ticks.change(1)], else_=[V.obj_player_pose_ticks.set(1)]),
        ]),
    ])


# ---- the camera window ----

def _window_seed(span):
    return [
        V.obj_win_obj_lo.set(span['objects'][0]), V.obj_win_obj_hi.set(span['objects'][0] - 1),
        V.obj_win_ring_lo.set(span['rings'][0]), V.obj_win_ring_hi.set(span['rings'][0] - 1),
    ]


def _in_window(x):
    return ~(x < V.obj_win_left) & ~(x > V.obj_win_right)


# a live row leaving the window roams on while its x is inside it, else reloads at home unless retained; destroyed,
# collected & touched rows (active 0 or 2) stay put, the source's respawn bit. the ring walk (sparkles) also ends a
# sparkling ring as collected, 1,024 px or more off the camera, so it never resumes when the window returns
def _unload_row(sparkles=False):
    return when(get('active').eq(1), [
        when(_in_window(get('x')), [call('s3k_object_roam')],
             else_=[when(get('win_unload').eq(1), [call('s3k_object_home')])]),
    ], else_=[when(get('active').eq(2), [put('active', 0)])] if sparkles else None)


# row obj_i joins the roam list
# * the roam list stays in row order so a parent still ticks before its children; a roaming row's win_roaming is 1.
# one procedure serves the walks' unloads, which keeps the project small
def _object_roam():
    roam_i = V.obj_win_roam_i
    past_roam = (roam_i > L.obj_win_roam.length) | (L.obj_win_roam[roam_i] > V.obj_i)
    return procedure('s3k_object_roam', [
        roam_i.set(1), until(past_roam, [roam_i.change(1)]),
        L.obj_win_roam.insert(roam_i, V.obj_i), put('win_roaming', 1),
    ])


def _path_y(wdy, y, player=V.player_y):
    return player + wdy(y - player) if wdy else y


# Obj_PathSwap: a path entering the window takes sonic's current side; an entering row stops roaming
def _load_row(paths, row_is, wdy=None):
    path_side = when(row_is('path'), [
        put('timer', ~(V.player_x < get('x'))),
        when(get('state'), [put('timer', ~(V.player_y > _path_y(wdy, get('y'))))]),
    ])
    return [path_side if paths else [], call('s3k_object_unroam')]


# row obj_i leaves the roam list as it enters the window; one procedure serves all the walks' loads, which keeps the
# project small
# * win_roaming 0 means the row is not in the roam list, so only a flagged row searches it; objects_reset empties the
# list w/o clearing the flags, so a stale 1 just searches & finds nothing
def _object_unroam():
    return procedure('s3k_object_unroam', [when(get('win_roaming').eq(1), [
        V.obj_win_roam_i.set(L.obj_win_roam.index_of(V.obj_i)),
        when(V.obj_win_roam_i > 0, [L.obj_win_roam.remove(V.obj_win_roam_i)]), put('win_roaming', 0),
    ])])


# unloads run first (lo forward past runs ending left of the window, hi back past runs starting right of it), then
# loads; a row changes state only when inside lo..hi, so a jump across a gap leaves the rows in between at home
# * every until test is bounded by the span's first & last row: reading past a span yields another span's value or ''
def _walk(span, lo_id, hi_id, paths, unload_row, row_is, *, load_row=None):
    first, last = span
    lo, hi = V[lo_id], V[hi_id]
    max_before, min_after = L.obj_win_max_before, L.obj_win_min_after
    load = _load_row(paths, row_is) if load_row is None else load_row
    return [
        until((lo > last) | ~(max_before[lo] < V.obj_win_left), [
            when(~(lo > hi), [V.obj_i.set(lo), unload_row]), lo.change(1),
        ]),
        until((hi < first) | ~(min_after[hi] > V.obj_win_right), [
            when(~(hi < lo), [V.obj_i.set(hi), unload_row]), hi.change(-1),
        ]),
        until(lo.eq(first) | (max_before[lo - 1] < V.obj_win_left), [
            lo.change(-1), when(~(lo > hi), [V.obj_i.set(lo), load]),
        ]),
        until(hi.eq(last) | (min_after[hi + 1] > V.obj_win_right), [
            hi.change(1), when(~(hi < lo), [V.obj_i.set(hi), load]),
        ]),
    ]


def _tick_rows(start, count, row='s3k_object_row'):
    return [V.obj_i.set(start), repeat(count, [call(row), V.obj_i.change(1)])]


# an idle pool slot's row tick only counts its cooldown down & clears a face's contact, so a slot that is neither live,
# cooling down nor a face skips it, as S3K's object loop skips an empty slot. no zone pools a face today; the test keeps
# the skip exact if one does
def _pool_row_busy():
    return (get('active') > 0) | (get('cooldown') > 0) | get('is_face').eq(1)


def _tick_pool_rows(start, count):
    return [V.obj_i.set(start), repeat(count, [when(_pool_row_busy(), [call('s3k_object_row')]), V.obj_i.change(1)])]


# reload row obj_i at its layout origin w/ fresh state: objects_reset does this for every row, and the window for a row
# it drops, as Load_Sprites deletes an object leaving the camera & recreates it from the layout; inactive tests the
# kinds that reload inactive (the pools) & the parked rows
def _object_home(home_resets, inactive):
    return procedure('s3k_object_home', [
        put('x', get('home_x')), put('y', get('home_y')), put('flip', get('home_flip')),
        put('frame', get('home_frame')), put('state', get('home_state')), put('active', 1), put('cooldown', 0),
        put('timer', 0), put('vx', 0), put('vy', 0), put('dx', 0), put('dy', 0), put('contact_face', 0),
        put('contact_tick', -1),
        home_resets,
        when(inactive, [put('active', 0)]),
    ])


# ---- the spilled rings ----

def _ring_data(name):
    return get(name, V.obj_ring_row)


def _ring_put(name, value):
    return put(name, value, V.obj_ring_row)


def _scattered_ring_reset(first):
    return procedure('s3k_scattered_ring_reset', [
        V.obj_ring_ticks.set(0), V.obj_ring_accum.set(0), V.obj_ring_row.set(first), repeat(32, [
            _ring_put('active', 0), _ring_put('timer', 0), _ring_put('cooldown', 0), V.obj_ring_row.change(1),
        ]),
    ])


# the damage routine calls this only after an unshielded hit has transferred the ring count
def _scatter_rings(first, inverts):
    spoke = V.obj_ring_row - first + 1
    return procedure('s3k_scatter_rings', [
        call('s3k_scattered_ring_reset'), V.obj_ring_count.set(V.ring_loss),
        when(V.obj_ring_count > 32, [V.obj_ring_count.set(32)]),
        V.obj_ring_ticks.set(255), V.obj_ring_row.set(first), repeat(V.obj_ring_count, [
            _ring_put('active', 1), _ring_put('timer', 255), _ring_put('cooldown', 64), _ring_put('state', 0),
            _ring_put('frame', 0), _ring_put('x', V.player_x), _ring_put('y', V.player_y),
            _ring_put('vx', L.obj_ring_launch_x[spoke]), _ring_put('vy', _vertical(L.obj_ring_launch_y[spoke], inverts)),
            V.obj_ring_spawned.change(1), V.obj_ring_row.change(1),
        ]),
    ])


# Obj_Attracted_Ring (loc_1A88C): a pulled ring w/o the lightning shield becomes Obj_Bouncing_Ring at routine 2, here
# in a free spill slot, & Ring_spill_anim_counter's restart at 255 renews every live spilled ring. adaptation: it is
# collectible at once (the source waits only on sonic's hurt timer) & lost when every slot is taken
def _attracted_ring_drop(first, view, within):
    slot = V.obj_j
    on_screen = all_(abs_(get('x') - V.camera_x) < view['halfWidth'] + 80,
                     within(get('y') - V.camera_y, view['height'] / 2 + 70))
    return procedure('s3k_attracted_ring_drop', [
        slot.set(0), V.obj_ring_row.set(first), repeat(32, [
            when(_ring_data('active') > 0, [_ring_put('timer', 255)],
                 else_=[when(slot.eq(0), [slot.set(V.obj_ring_row)])]),
            V.obj_ring_row.change(1),
        ]),
        when(slot > 0, [
            V.obj_ring_ticks.set(255),
            put('active', 1, slot), put('timer', 255, slot), put('cooldown', 0, slot), put('state', 0, slot),
            put('frame', floor(V.obj_ring_accum / 512) % 4, slot),
            put('x', get('x'), slot), put('y', get('y'), slot), put('vx', get('vx'), slot), put('vy', get('vy'), slot),
            # the ring still draws this tick, as the source's object does across the swap
            when(on_screen, [L.obj_slots.append(slot)]),
        ]),
        put('active', 0),
    ])


# negative floor distance recovers a ring that crosses sideways into a rising tile
# * RingCheckFloorDist feels for floors on the main path, whichever path sonic spilled them from; his own is put back
# after the walk, & every physics sensor caller supplies fresh query params
def _scattered_ring_motion(first, inverts):
    step_y = V.obj_ring_step_y
    floor_sweep = [
        V.s3k_sensor_x.set(_ring_data('x')), V.s3k_sensor_y.set(V.obj_ring_floor_y),
        V.s3k_sensor_direction.set(1 - V.s3k_gravity if inverts else 0), V.s3k_sensor_mask.set(FLOOR),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0 - step_y + .25), call('s3k_sensor'),
        when(V.s3k_sensor_found & ~(V.s3k_sensor_distance > 0 - step_y), [
            _ring_put('y', V.obj_ring_floor_y - _vertical(V.s3k_sensor_distance, inverts) + _vertical(8, inverts)),
            _ring_put('vy', _ring_data('vy') * -.75),
        ]),
    ]
    ring_tick = [
        _ring_put('timer', _ring_data('timer') - 1), V.obj_ring_floor_y.set(_ring_data('y') - _vertical(8, inverts)),
        step_y.set(_vertical(_ring_data('vy'), inverts)), _ring_put('x', _ring_data('x') + _ring_data('vx')),
        _ring_put('y', _ring_data('y') + _ring_data('vy')),
        _ring_put('vy', _ring_data('vy') - _vertical(24 / 256, inverts)),
        when(step_y < 0, floor_sweep),
        _ring_put('frame', floor(V.obj_ring_accum / 512) % 4), when(_ring_data('timer') < 1, [_ring_put('active', 0)]),
    ]
    return procedure('s3k_scattered_ring_motion', [
        V.obj_ring_saved_plane.set(V.s3k_collision_plane),
        when(V.obj_ring_ticks > 0, [
            V.s3k_collision_plane.set(0),
            V.obj_ring_accum.set((V.obj_ring_accum + V.obj_ring_ticks) % 65536), V.obj_ring_ticks.change(-1),
            V.obj_ring_row.set(first),
            repeat(32, [when(_ring_data('active') > 0, ring_tick), V.obj_ring_row.change(1)]),
        ]),
        V.s3k_collision_plane.set(V.obj_ring_saved_plane),
    ])


# ---- row obj_i's delta to sonic, & the shot & effect slots ----

# the row's kind & its offset from sonic, all that s3k_object_row's consumers read (the near tests, gates & kind tests)
def _row_delta(wrap, wdy):
    return [
        V.obj_current_kind.set(get('kind')), V.obj_current_kind_id.set(get('kind_id')),
        V.obj_player_dx.set(get('x') - V.player_x),
        V.obj_player_dy.set(get('y') - V.player_y),
        V.obj_player_dy.set(wdy(V.obj_player_dy)) if wrap else [],
    ]


# the full delta adds the squared distance homing & the contact pass read
def _object_delta(wrap, wdy):
    return procedure('s3k_object_delta', [
        *_row_delta(wrap, wdy),
        V.obj_distance.set(_sq(V.obj_player_dx) + _sq(V.obj_player_dy)),
    ])


# the first of count slots from row first w/ active 0 into obj_projectile_slot (0 when all are busy): the 16 shot &
# effect slots, or a zone's own bubble slots (engine/objects/bubbler.py)
def free_slot_search(first, count=16):
    slot = V.obj_projectile_slot
    return [
        V.obj_j.set(first), slot.set(0), repeat(count, [
            when(slot.eq(0) & get('active', V.obj_j).eq(0), [slot.set(V.obj_j)]), V.obj_j.change(1),
        ]),
    ]


# the slot obj_projectile_slot starts effect obj_effect_type at the current row's place, at rest & unflipped
def effect_slot_start():
    slot = V.obj_projectile_slot
    return [
        put('active', 1, slot), put('state', V.obj_effect_type, slot), put('x', get('x'), slot),
        put('y', get('y'), slot), put('vx', 0, slot), put('vy', 0, slot), put('flip', 1, slot),
    ]


def _spawn_projectile(first_projectile, zone_shot, sfx_when=None):
    slot = V.obj_projectile_slot
    sound = broadcast('sfx_projectile') if sfx_when is None else when(sfx_when, [broadcast('sfx_projectile')])
    return procedure('s3k_spawn_projectile', [
        *free_slot_search(first_projectile),
        when(slot > 0, [
            put('active', 1, slot), put('parent', V.obj_i, slot), put('timer', 180, slot), put('state', 0, slot),
            put('x', get('x') - 20 * get('flip'), slot), put('y', get('y') + 7, slot),
            put('vx', -2 * get('flip'), slot), put('vy', 1, slot), put('frame', 2, slot),
            zone_shot, sound,
        ]),
    ])


# a busy slot's claim to keep it from an explosion: its ticks left, & a shot's 1,000 more (no shot lives that long)
def _effect_key(j):
    return get('timer', j) + 1000 * (get('state', j) < 2)


# effect states 3-5 are a spill ring's sparkle (a layout ring draws its own, _ring_sparkle) & the two explosions; the
# timers hold each effect's drawn ticks + 1, stepped in s3k_object_row: the sparkle's 23 (sub_E994's frames 4-7),
# Obj_Explosion's 35 (loc_1E626) & AniRaw_BossExplosion's 22. the zone's effect states sit around them
def _spawn_effect(first_projectile, head, tail):
    slot, j, effect = V.obj_projectile_slot, V.obj_j, V.obj_effect_type
    state = get('state', j)
    # an engine effect (3-5) or a shot (0 & 1) w/ fewer ticks left than the slot taken so far
    evictable = all_(any_(state < 2, state.eq(3), state.eq(4), state.eq(5)),
                     slot.eq(0) | (_effect_key(j) < _effect_key(slot)))
    return procedure('s3k_spawn_effect', [
        *free_slot_search(first_projectile),
        # Touch_EnemyNormal turns the badnik's own slot into Obj_Explosion, so an explosion is never lost: w/ all 16
        # busy it takes the engine effect (3-5), else the shot (0 & 1), w/ fewest ticks left, never a zone effect; the
        # taken slot leaves this tick's draw list (no old frame drawn or blended) & a shot's contact sees the explosion
        when(slot.eq(0) & effect.eq(4), [
            j.set(first_projectile), repeat(16, [when(evictable, [slot.set(j)]), j.change(1)]),
            when(L.obj_slots.index_of(slot) > 0, [L.obj_slots.remove(L.obj_slots.index_of(slot))]),
        ]),
        when(slot > 0, [
            *effect_slot_start(),
            head,
            when(effect.eq(3), [put('timer', 24, slot), put('frame', 4, slot)]),
            when(effect.eq(4), [put('timer', 36, slot), put('frame', 0, slot)]),
            when(effect.eq(5), [put('timer', 23, slot), put('frame', 0, slot)]),
            tail,
        ]),
    ])


# the draw list around the camera w/o a motion pass: every live, visible row of the act in view, in row order
# * a row the window has not reached is at home, where its first tick finds it, so the picture is the next pass's; no
# row moves or counts a tick here
def _relist(c, within, arena_pools):
    view = c['view']
    x, y = draw_position(c, V.obj_i, get('x'), get('y'))
    shown = all_(get('active') > 0, get('visible').eq(1), abs_(x - V.camera_x) < view['halfWidth'] + 80,
                 within(y - V.camera_y, view['height'] / 2 + 70))
    admit = when(shown, [L.obj_slots.append(V.obj_i)])
    return [L.obj_slots.clear(), arena_pools(admit), V.obj_i.set(V.obj_row_start),
            repeat(V.obj_row_count, [admit, V.obj_i.change(1)])]


# the respawn (engine/game.py s3k_dead_respawn) frees sonic from every object at the checkpoint
# * it lists the rows there last (relist): this tick's own pass ran around the death spot, & the frame would draw
# that list. objects_reset's closing pass does it for a stage start, where every row is home & a tick costs nothing
def _respawn_sync(head, pose_reset, tail, relist):
    return procedure('s3k_object_respawn_sync', [
        monitor.clear_icons(),
        call('s3k_boss_reset'), call('s3k_scattered_ring_reset'),
        V.obj_invincibility_ticks.set(0),
        head,
        V.obj_standing.set(0), V.obj_shield.set(0), V.s3k_player_priority.set(V.obj_checkpoint_priority),
        _reset_pose(pose_reset), call('s3k_machinery_reset'), call('s3k_path_reset'),
        tail,
        relist,
    ])


# ---- the per-row tick & the objects pass ----

# the pieces _ObjectsBuilder._row_procedures hands _object_row
class _RowParams(TypedDict):
    view: dict
    sk: bool
    positions: list
    # (d, r) -> |d| < r for a draw admission, wrapping or not
    within: Callable[..., object]
    wrap: bool
    wdy: Callable[..., object]
    on_kind: Callable[..., object]
    is_: Callable[..., object]
    gate_runs: Callable[..., object]
    # the zone's rowEach fragment
    row_each: object
    # the spikes' away motion, [] w/o moving spikes
    spikes_away: object
    # the zone's projectileHead & projectileTail fragments
    projectile_head: object
    projectile_tail: object
    # whether an enemy motion exists (s3k_enemy_motion is called only then)
    enemy_motion: bool
    machinery_motion: bool
    ring_motion: bool
    # the zone's nearMotion fragment & the giant ring's motion
    near_motion: object
    giant_motion: object
    site: bool


# one row's tick: contact reset, cooldown, motion while near sonic, and draw admission while near the camera; sparkle
# builds the ring variant s3k_ring_row specializes (a ring at active 2 draws its own sparkle, _ring_sparkle)
# * the hottest procedure in the game: every window, busy pool & roaming row runs it every tick, so its kind-tested runs
# (the kind ticks after the delta, the motion chains near sonic) sit behind gate_runs' flag tests
def _object_row(params: _RowParams, *, sparkle=False):
    view, within, wrap, wdy = params['view'], params['within'], params['wrap'], params['wdy']
    on_kind, is_, gate_runs = params['on_kind'], params['is_'], params['gate_runs']
    row_each, spikes_away = params['row_each'], params['spikes_away']
    projectile_head, projectile_tail = params['projectile_head'], params['projectile_tail']
    enemy_motion, near_motion, giant_motion = params['enemy_motion'], params['near_motion'], params['giant_motion']
    # a spill ring's sparkle (state 3) steps its frames as sub_E994 does a layout ring's & retires undrawn;
    # the explosion holds frame 0 3 ticks & 1-4 8 each, the boss explosion's frames hold AniRaw_BossExplosion's
    # delays + 1
    boss_frames_shown = reduce(
        lambda a, b: a + b,
        (get('timer') > n for n in read_table('assets/tables/engine-objects-runtime.json', 'boss_explosion_thresholds', tuple, 5)),
    )
    # projectile & effect slots tick everywhere so shots and bubbles left offscreen still expire
    projectile = when(is_('projectile'), [
        put('timer', get('timer') - 1), row_step(params['site']),
        projectile_head,
        when(get('state').eq(3), [put('frame', 4 + floor((24 - get('timer')) / 6))]),
        when(get('state').eq(4), [put('frame', floor((40 - get('timer')) / 8))]),
        when(get('state').eq(5), [put('frame', 5 - boss_frames_shown)]),
        projectile_tail,
        when(get('timer') < 1, [put('active', 0)]),
    ])
    # * the path branch below & near_sonic make this one test, so obj_nearby_paths holds exactly obj_nearby's paths
    def nearby():
        return near(800, 560)

    remember = [V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y'))]
    dy = get('y') - V.obj_new_y
    near_sonic = when(nearby(), gate_runs([
        L.obj_nearby.append(V.obj_i), [] if params['positions'] else remember,
        call('s3k_enemy_motion') if enemy_motion else [],
        call('s3k_machinery_motion') if params['machinery_motion'] else [], near_motion, giant_motion,
        call('s3k_shield_object_motion') if params['ring_motion'] else [],
        put('dx', get('x') - V.obj_new_x), put('dy', wdy(dy) if params['sk'] else dy),
        when(get('is_platform').eq(1), [L.obj_platforms.append(V.obj_i)]),
    ]))
    # draw admission: 80 px past each side of the view & 70 px past its top and bottom (|dx| < 400, |dy| < 250 at 640
    # wide)
    drawn = all_(
        ~is_('scattered-ring'), get('visible').eq(1),
        abs_(get('x') - V.camera_x) < view['halfWidth'] + 80, within(get('y') - V.camera_y, view['height'] / 2 + 70),
    )
    live = [
        [remember, params['positions']] if params['positions'] else [],
        # the light delta inline: no consumer here reads obj_distance, & everything that does (choose_target,
        # object_contacts) runs the full s3k_object_delta on its own row first
        *_row_delta(wrap, wdy),
        *gate_runs([
            row_each, spikes_away,
            # retained triggers track their side outside the streamed collision neighborhood too; a near one joins
            # obj_nearby_paths, which s3k_path_tick walks instead of every nearby row (near_sonic below makes the
            # same test w/ the same delta, so the list keeps obj_nearby's order of the paths)
            on_kind('path', [when(~nearby(), [
                put('timer', ~(V.player_x < get('x'))),
                when(get('state'), [put('timer', ~(V.obj_player_dy < 0) if params['sk'] and wrap
                                        else ~(V.player_y > get('y')))]),
            ], else_=[L.obj_nearby_paths.append(V.obj_i)])]),
            projectile,
            near_sonic,
            when(drawn, [L.obj_slots.append(V.obj_i)]),
        ]),
    ]
    # * a ring row's active is 0, 1 or 2, so its live test is active 1 & a collected ring's else pays one more test
    ticks = (when(get('active').eq(1), live, else_=[when(get('active').eq(2), _ring_sparkle(view, within))]) if sparkle
             else when(get('active') > 0, live))
    return procedure('s3k_object_row', [
        when(get('is_face').eq(1), [put('contact_face', 0), put('contact_tick', -1)]),
        when(get('cooldown') > 0, [put('cooldown', get('cooldown') - 1)]),
        ticks,
    ])


# a collected layout ring's sparkle in its own row (loc_EAC6 & sub_E994 step it in
# Ring_consumption_table): object_contacts sets active 2 & timer 24, which runs out to active 0, the respawn bit. no
# slot search or eviction, as the source's table never competes w/ objects
# * the kind scalars still name the previous row here (the delta is the live branch's), so the admission tests no kind
def _ring_sparkle(view, within):
    return [
        put('timer', get('timer') - 1), put('frame', 4 + floor((24 - get('timer')) / 6)),
        when(get('timer') < 1, [put('active', 0)], else_=[when(all_(
            abs_(get('x') - V.camera_x) < view['halfWidth'] + 80, within(get('y') - V.camera_y, view['height'] / 2 + 70),
        ), [L.obj_slots.append(V.obj_i)])]),
    ]


# the columns s3k_ring_row may read as constants: the kind's name & number & the class columns, each where every ring
# row holds one value & no procedure but obj_rows_fill (which refills them w/ those values at the flag) writes it.
# * the class columns are written only by the zones' object fragments, which all build into these procedures
_RING_COLUMNS = ('kind', 'kind_id', 'is_face', 'is_platform', 'is_solid', 'is_target')


# s3k_object_row's ring variant (_object_row w/ sparkle) partially evaluated for a ring row (engine/objects/dispatch.py
# KindDispatch.specialize): its kind, class & gate tests fold away, while a live ring writes exactly what
# s3k_object_row writes
def _ring_row(dispatch, rows, object_row, procedures):
    written = list_writes([entry for entry in procedures if entry['id'] != 'obj_rows_fill'])
    columns = {}
    for name in _RING_COLUMNS:
        values = {js_dumps(row[name]): row[name] for row in rows if row['kind'] == 'ring'}
        if len(values) == 1 and 'obj_' + name not in written:
            columns['obj_' + name] = next(iter(values.values()))
    if 'obj_kind_id' not in columns or 'obj_kind' not in columns:
        raise ValueError("A ring row's kind is rewritten at runtime, so the ring spans can't skip the kind test")
    body = dispatch.specialize(object_row['file']['body']['blocks'], 'ring', columns=columns, procedures=procedures)
    return procedure('s3k_ring_row', body)


# windows holds each act's window pass (engine/objects/runtime.py create_objects window_act), [] for an act the build lacks
# sparkling tests a roaming row for a collected ring's sparkle (None in a build w/o ring rows)
def _objects_motion(*, c, within, windows, after_window, first_scattered_ring, sparkling):
    view, acts = c['view'], c['acts']
    ring_shown = all_(
        _ring_data('active') > 0, abs_(_ring_data('x') - V.camera_x) < view['halfWidth'] + 80,
        within(_ring_data('y') - V.camera_y, view['height'] / 2 + 70),
    )
    roam_i = V.obj_win_roam_i
    dropped = [L.obj_win_roam.remove(roam_i), put('win_roaming', 0)]
    return procedure('objects_motion', [
        when(L.obj_monitor_rows.length > 0, [call('s3k_raise_monitor_icons')]),
        when(V.obj_invincibility_ticks > 0, [V.obj_invincibility_ticks.change(-1)]),
        call('s3k_scattered_ring_motion'),
        L.obj_nearby.clear(), L.obj_nearby_paths.clear(), L.obj_slots.clear(), L.obj_platforms.clear(),
        # admit the damage spill first so nearby scenery cannot hide its recovery window
        when(V.obj_ring_ticks > 0, [V.obj_ring_row.set(first_scattered_ring), repeat(32, [
            when(ring_shown, [L.obj_slots.append(V.obj_ring_row)]), V.obj_ring_row.change(1),
        ])]),
        # Load_Sprites: the window spans 128 px chunks from 1,024 px left of the leftmost of camera centre & sonic to
        # 1,152 px right of the rightmost, which covers near()'s 800 px w/ slack and the draw admission's half width +
        # 80 (500 at 840)
        V.obj_win_left.set(V.camera_x), when(V.player_x < V.obj_win_left, [V.obj_win_left.set(V.player_x)]),
        V.obj_win_right.set(V.camera_x), when(V.player_x > V.obj_win_right, [V.obj_win_right.set(V.player_x)]),
        V.obj_win_left.set(floor(V.obj_win_left / 128) * 128 - 1024),
        V.obj_win_right.set(floor(V.obj_win_right / 128) * 128 + 1152),
        # * rows tick in row order (act 1 objects, rings, pools; act 2 pools, objects, rings, tail) so slots, standing
        # and first-wins arbitration keep their order; roaming rows tick last
        [V.obj_motion_camera_x.set(V.camera_x), V.obj_motion_camera_y.set(V.camera_y)] if c['cameraRelative'] else [],
        dispatch_act(acts, windows.__getitem__),
        # a roaming row drops out once it ends or leaves the window, reloading at home unless retained; a ring a
        # lightning shield pulled in & sonic collected while it roamed stays on to finish its sparkle, which stays in
        # the window (it does not move, & the window keeps 1,024 px past the camera & sonic)
        roam_i.set(1), repeat(L.obj_win_roam.length, [
            V.obj_i.set(L.obj_win_roam[roam_i]),
            when(get('active').eq(1), [
                call('s3k_object_row'),
                when(_in_window(get('x')), [roam_i.change(1)], else_=[
                    when(get('win_unload').eq(1), [call('s3k_object_home')]), L.obj_win_roam.remove(roam_i),
                    put('win_roaming', 0),
                ]),
            ], else_=[when(sparkling, [call('s3k_ring_row'), roam_i.change(1)], else_=dropped)
                      if sparkling is not None else dropped]),
        ]),
        # the zone's rows that move once a tick by row number go here, before the standing carry reads their deltas
        after_window,
        standing_carry(),
    ], comment=('The pool updates active slots, cooling slots and faces. It skips the 32 spill slots once the spill '
                'clock and the last slot timer have both expired. A drop onto a full pool renews all 32 slot timers '
                'without restarting the clock, and collecting a ring leaves its timer in place.'))


# ---- the directional faces: springs, spikes, hurt blocks & the zone's face kinds ----

def _face(name):
    return get(name, V.obj_face_row)


# the four entry planes share a swept segment; the earliest crossing owns a corner contact
def _cross_face(face, axis, edge, increasing):
    previous = V.previous_x if axis == 'x' else V.previous_y
    current = V.player_x if axis == 'x' else V.player_y
    step = V['obj_face_step_' + axis]
    crossed = all_(
        step > 0 if increasing else step < 0,
        ~(previous > edge) if increasing else ~(previous < edge),
        ~(current < edge) if increasing else ~(current > edge),
    )
    # the crossing point must lie on the face: within the top's (or the box's) half width across a top or bottom, &
    # clear of the top & bottom lips along a side
    if axis == 'y':
        on_face = (over_top(_face('x'), V.obj_face_top_x, V.obj_face_x) if face == 1
                   else abs_(V.obj_face_x - _face('x')) < V.obj_face_half_x)
    else:
        on_face = all_(V.obj_face_y > V.obj_face_bottom + 4, V.obj_face_y < V.obj_face_top - 4)
    return when(crossed, [
        V.obj_face_time.set((edge - previous) / step),
        V.obj_face_x.set(V.previous_x + V.obj_face_step_x * V.obj_face_time),
        V.obj_face_y.set(V.previous_y + V.obj_face_step_y * V.obj_face_time),
        when(all_(V.obj_face_time < V.obj_face_best, on_face), [
            V.obj_face_best.set(V.obj_face_time), V.obj_face_result.set(face),
        ]),
    ])


# the prefilter before s3k_directional_face; read(name) reads the face row's field. the swept segment [a, b] meets
# [x - m, x + m] when |a + b - 2x| < |a - b| + 2m. why each result needs it: engine/NOTES.md#_face_reach
# * every nonzero result needs sonic's swept x (previous_x to player_x) within half_x + 1 of the face row's x, & a
# failing face writes only the obj_face_ scratch, so skipping it is exact
def _face_reach(read):
    return (abs_(V.previous_x + V.player_x - 2 * read('x'))
            < abs_(V.previous_x - V.player_x) + 2 * (read('width') + V.collision_radius + 2))


# a characters build's stamp is this pass's (stage_ticks + s3k_contact_stamp, 0.5 in the sidekick's pass), & the
# sidekick's first touch of a tick replaces sonic's, which sonic's contacts already read
def _directional_face(*, wrap, wdy, kind_id, full_top_kinds, face_slopes, slope_kinds, c):
    chars, inverts = c['chars'], c['inverts']
    foot_face = 2 - V.s3k_gravity if inverts else 1
    kind = V.obj_face_kind
    result = V.obj_face_result
    radius = V.collision_radius

    # the face row's y in sonic's frame, once obj_face_dy holds the wrap-aware difference
    def face_y():
        return V.player_y - V.obj_face_dy if wrap else _face('y')

    # the zone's full-top kinds stand sonic anywhere over their box plus his width, as s3 SolidObjectFull's d1 does;
    # springs and spikes keep their narrower top
    full_top = when(reduce(or_, (kind.eq(kind_id(k)) for k in full_top_kinds)), [
        V.obj_face_top_x.set(V.obj_face_half_x),
    ]) if full_top_kinds else []
    spring = when(kind.eq(kind_id('spring')), [
        *_spring_face(_face),
        # these are the original byte_21D78/byte_21D94 sloped faces, sampled every two pixels
        when(any_(_face('state').eq(3), _face('state').eq(4)), [
            V.obj_face_index.set(floor((V.obj_face_dx * _face('flip') + 27) / 2) + 1), clamp('obj_face_index', 1, 28),
            when(_face('state').eq(3), [
                V.obj_face_top.set(face_y() + (L.obj_spring_up_profile[V.obj_face_index] + radius)),
            ], else_=[V.obj_face_bottom.set(face_y() + L.obj_spring_down_profile[V.obj_face_index] - radius)]),
        ]),
    ])
    # sub_1DD0E: a sloped face's top & bottom follow its height map, sampled every 2 px from the box's left edge (its
    # right edge X-flipped), and its top spans the whole box
    slopes = [when(kind.eq(kind_id(slope_kind)), [
        V.obj_face_index.set(floor((V.obj_face_half_x + V.obj_face_dx * _face('flip') - (_face('flip') < 0)) / 2) + 1),
        clamp('obj_face_index', 1, len(heights)),
        V.obj_face_top_x.set(V.obj_face_half_x),
        V.obj_face_top.set(face_y() + (L['obj_face_slope_' + slope_kind][V.obj_face_index] + radius)),
        V.obj_face_bottom.set(V.obj_face_top - 2 * (_face('top') + radius)),
    ]) for slope_kind, heights in js_entries(face_slopes)]
    # one pixel of contact tolerance preserves a pushed-out or standing player; shallow lips stay vertical
    inside = all_(
        result.eq(0), abs_(V.obj_face_dx) < V.obj_face_half_x + 1, V.player_y > V.obj_face_bottom - 1,
        V.player_y < V.obj_face_top + 1,
    )
    push_out = [
        V.obj_face_ox.set(V.obj_face_half_x + 1 - abs_(V.obj_face_dx)),
        V.obj_face_oy.set(V.obj_face_top - V.player_y + 1),
        when(V.player_y - V.obj_face_bottom < V.obj_face_top - V.player_y, [
            V.obj_face_oy.set(V.player_y - V.obj_face_bottom + 1),
        ]),
        when(~(V.obj_face_oy > 5) | (V.obj_face_oy < V.obj_face_ox), [
            when(V.obj_face_top - V.player_y < V.player_y - V.obj_face_bottom, [
                when(all_(~(V.obj_face_step_y > 0), abs_(V.obj_face_dx) < V.obj_face_top_x), [result.set(1)]),
            ], else_=[when(~(V.obj_face_step_y < 0), [result.set(3)])]),
        ], else_=[result.set(4), when(V.obj_face_dx > 0, [result.set(2)])]),
    ]
    # SolidObject_cont's addq.w #4 reaches a spring's top 4 px above its face, so a sonic standing on a floor up to that
    # far above a buried spring (one under a broken rock) lands on it and loc_1E154 rides him onto the top unless he is
    # rising; the sloped diagonal springs keep their profiles
    above = V.player_y - V.obj_face_top
    if inverts:
        above = above + (V.s3k_gravity < 0) * (V.obj_face_bottom - V.player_y - above)
    buried_spring = all_(
        result.eq(0), kind.eq(kind_id('spring')), _face('state') < 3, over_top(_face('x'), V.obj_face_top_x),
        ~(above < 1) if inverts else ~(V.player_y < V.obj_face_top + 1),
        ~(above > 4) if inverts else ~(V.player_y > V.obj_face_top + 4), ~(_vertical(V.vy, inverts) > 0),
    )
    # SolidObjSloped2: a stander still grounded over the box rides its top wherever the map takes it, down the slope too
    slope_rider = when(all_(
        reduce(or_, (kind.eq(kind_id(k)) for k in slope_kinds)), V.obj_standing.eq(V.obj_face_row),
        V.s3k_step_was_grounded,
        abs_(V.obj_face_dx) < V.obj_face_half_x,
    ), [result.set(foot_face)]) if slope_kinds else []
    def pass_stamp():
        return V.stage_ticks + V.s3k_contact_stamp if chars else V.stage_ticks

    fresh = _face('contact_face').eq(0)
    if chars:
        fresh = fresh | (V.s3k_p2_pass & ~_face('contact_tick').eq(pass_stamp()))
    return procedure('s3k_directional_face', [
        kind.set(_face('kind_id')), result.set(0), V.obj_face_best.set(2), V.obj_face_active.set(1),
        V.obj_face_dx.set(V.player_x - _face('x')), V.obj_face_dy.set(wdy(V.player_y - _face('y'))),
        V.obj_face_step_x.set(V.player_x - V.previous_x), V.obj_face_step_y.set(V.player_y - V.previous_y),
        V.obj_face_half_x.set(_face('width') + radius),
        V.obj_face_top_x.set(_face('width')), full_top,
        V.obj_face_top.set(face_y() + (_face('top') + radius)),
        V.obj_face_bottom.set(face_y() - (_face('top') + radius)),
        spring,
        when(kind.eq(kind_id('spikes')), _spike_face(_face)),
        *slopes,
        _cross_face(1, 'y', V.obj_face_top, False), _cross_face(3, 'y', V.obj_face_bottom, True),
        _cross_face(4, 'x', _face('x') - V.obj_face_half_x, True),
        _cross_face(2, 'x', _face('x') + V.obj_face_half_x, False),
        when(inside, push_out),
        when(buried_spring, [result.set(foot_face)]),
        slope_rider,
        when((result > 0) & fresh, [
            put('contact_face', result, V.obj_face_row), put('contact_tick', pass_stamp(), V.obj_face_row),
            # up-diagonal springs only release past the original four-pixel launch-side threshold
            when(all_(kind.eq(kind_id('spring')), _face('state').eq(3), result.eq(1),
                      ~(V.obj_face_dx * _face('flip') > -4)), [
                put('contact_face', 5, V.obj_face_row),
            ]),
        ]),
    ])


# ducts bypass support but still record every directional hazard crossing in their substeps
def _directional_sweep():
    return procedure('s3k_directional_sweep', [
        V.obj_face_n.set(1), repeat(L.obj_nearby.length, [
            V.obj_face_row.set(L.obj_nearby[V.obj_face_n]),
            when(all_(_face('active') > 0, _face('is_face').eq(1), _face_reach(_face)), [call('s3k_directional_face')]),
            V.obj_face_n.change(1),
        ]),
    ])


# sonic's attack is locked on the row or has just arrived at it
def _homing_claims(row):
    return any_(V.homing_active & V.target_index.eq(row), V.hit_request.eq(row))


# the sweep stamps world faces even when the player's feet meet the underside
def _vertical(value, inverts):
    return value * V.s3k_gravity if inverts else value


def _directional_solid(kind_id, chars, inverts):
    result = V.obj_face_result
    # a horizontal spring sends sonic out along its facing, through the whole box after a rear approach; the sidekick
    # still meets it as a solid
    leaves_sideways = all_(_face('state').eq(1), V.vx * _face('flip') > 0)
    if chars:
        leaves_sideways = leaves_sideways & V.s3k_p2_pass.eq(0)
    # the selected spring lets homing reach its center from any side before consuming the arrival request, and the
    # spring a homing hit launched (its timer 1) lets him out of its box while its cooldown runs: the arrival leaves
    # him inside it, and sub_22F98's launch sets only y_vel, so he keeps his arrival x w/o a snap to an edge
    spring_passes = all_(V.obj_face_kind.eq(kind_id('spring')), any_(
        all_(_face('cooldown').eq(0), _homing_claims(V.obj_face_row)),
        all_(_face('timer').eq(1), _face('cooldown') > 0, any_(_vertical(V.vy, inverts) > 0, leaves_sideways)),
    ))
    support, head = V.obj_face_top, V.obj_face_bottom
    if inverts:
        support = V.obj_face_top - (V.s3k_gravity < 0) * (V.obj_face_top - V.obj_face_bottom)
        head = V.obj_face_bottom + (V.s3k_gravity < 0) * (V.obj_face_top - V.obj_face_bottom)
    return procedure('s3k_directional_solid', [
        call('s3k_directional_face'),
        when(~spring_passes, [
            when(result.eq(2 - V.s3k_gravity if inverts else 1), _land_on(support, V.obj_face_row)),
            # buttons are solid boxes like s3's SolidObjectFull: running into one stops sonic so the natural hop
            # presses it
            when(result.eq(2 + V.s3k_gravity if inverts else 3), [
                V.player_y.set(head), when(_vertical(V.vy, inverts) > 0, [V.vy.set(0)]), V.grounded.set(0),
                V.homing_active.set(0),
            ]),
            when(any_(result.eq(2), result.eq(4)), [
                V.obj_ax.set(_face('x') - V.obj_face_half_x),
                when(result.eq(2), [V.obj_ax.set(_face('x') + V.obj_face_half_x)]), V.player_x.set(V.obj_ax),
                when((result.eq(4) & (V.vx > 0)) | (result.eq(2) & (V.vx < 0)), [
                    V.vx.set(0), V.ground_speed.set(0), V.s3k_push_side.set(result - 3),
                ]),
                V.homing_active.set(0),
            ]),
        ]),
    ])


# ---- the platforms sonic stands on & the solid boxes ----

def _platform(name):
    return get(name, V.obj_platform_row)


# whether sonic, or the point at, is over a top reaching half px either side of x: its left edge holds him & its right
# edge doesn't (loc_1E42E's & loc_1E154's bmi & bhs), so tops that meet leave no gap & never share him
def over_top(x, half, at=V.player_x):
    return ~(at < x - half) & (at < x + half)


# whether tails is carrying the player at hand, who is then under object_control 3
def carried_by_tails():
    return V.s3k_assist.eq(assist.CARRYING) & V.obj_boss_controlled


# whether sonic's feet were over a top a substep ago. a carried sonic has no substeps, so there a deck takes them where
# they are, up to 12 px under its top, as loc_1E45A takes anyone's; a solid box measures that itself (_solid_box)
def reaches_top(row, top, chars, *, inverts=False):
    was_over = V.previous_y - V.collision_radius > top - 4
    feet = V.player_y - V.collision_radius > top - 13
    if inverts:
        was_over = (V.previous_y - top) * V.s3k_gravity > V.collision_radius - 4
        feet = (V.player_y - top) * V.s3k_gravity > V.collision_radius - 13
    if not chars:
        return was_over
    return was_over | all_(carried_by_tails(), get('is_solid', row).eq(0), feet)


# SolidObject's side push (loc_1E042), which sets Status_Push (s3k_push_side): sonic goes to the edge at obj_ax & stops
# only while he moves into the box or stands. a duplicate invisible face cannot replace a valid tile curve's normal
# support with a box-side stop
def _solid_side(direction, face, row_is):
    curve_support = all_(
        row_is('invisible-block', index=V.obj_platform_row), V.grounded, V.s3k_ground_attached,
        (floor((V.surface_angle + 45) / 90) % 4).eq(direction), abs_(V.s3k_ground_x - face) < 2, V.s3k_probe_solid,
        V.s3k_probe_solidity > 1,
    )
    into = ~(V.vx < 0) if direction == 1 else ~(V.vx > 0)
    return [
        V.s3k_probe_x.set(face + (0.25 if direction == 1 else -0.25)), V.s3k_probe_y.set(V.player_y),
        call('s3k_tile_point'),
        when(~curve_support, [
            V.player_x.set(V.obj_ax), when(into, [V.vx.set(0), V.ground_speed.set(0)]), V.homing_active.set(0),
            V.s3k_push_side.set(1 if direction == 1 else -1),
        ]),
    ]


# SolidObject_cont (loc_1DFFE) for a solid row sonic doesn't stand on: it measures his overlap from the positions, so a
# box that moves into him or a fall past its top corner can't leave him inside, & pushes him out along the shallower
# axis; the measures, the 16 px landing & the crush: engine/NOTES.md#_solid_box
def _solid_box(*, platform_y, settles, land, row_is, chars, inverts, side_contact, bottom_contact=(), crush_contact=()):  # noqa: PLR0913
    radius = V.collision_radius
    ox, oy, dy = V.obj_solid_ox, V.obj_solid_oy, V.obj_solid_dy
    half_x = _platform('width') + radius
    half_y = _platform('top') + radius
    side = when(V.player_x > _platform('x'), [
        V.obj_ax.set(_platform('x') + half_x), _solid_side(3, V.obj_ax - radius, row_is),
    ], else_=[V.obj_ax.set(_platform('x') - half_x), _solid_side(1, V.obj_ax + radius, row_is)])
    if _some(side_contact):
        side = [side_contact, when(_platform('active') > 0, [side])]
    # loc_1E154 lands him within 12 px under the top over the top's span; the source's 4 px reach above it & its
    # rising sonic's snap are left to lands
    top = when(all_(oy < 16, over_top(_platform('x'), _platform('width') + 8), settles), land)
    # loc_1E0E0: a grounded sonic still in y (loc_1E126) is crushed 16 px or more inside & pushed aside if shallower, a
    # sinking one (loc_1E10E) is left alone (ox 0), and any other head under the bottom goes to it w/ y speed 0, an
    # airborne one's ground speed 0 too (loc_1E0F6). a vertical result clears ox, so the side push below serves all
    cause = V.s3k_death_cause.set('crush')
    crush = [
        V.obj_current_kind.set(_platform('kind')), V.obj_current_kind_id.set(_platform('kind_id')),
        call('physics_respawn'), when(V.s3k_p2_pass.eq(0), [cause]) if chars else cause, ox.set(0), crush_contact,
    ]
    bump = [
        V.player_y.set(platform_y - _vertical(half_y, inverts)), V.vy.set(0), when(~V.grounded, [V.ground_speed.set(0)]),
        V.homing_active.set(0), ox.set(0),
    ]
    rise = _vertical(V.vy, inverts)
    bottom = when(V.grounded & ~(rise > 0), [ox.set(ox * V.vy.eq(0)), when(~(ox < 16), crush)], else_=bump)
    if _some(bottom_contact):
        # loc_1E10E also returns an underside hit for a grounded player moving down, without the bump
        sinking = V.grounded & (rise < 0)
        bottom = when(sinking, [ox.set(0), bottom_contact], else_=[
            when(V.grounded & V.vy.eq(0), [when(~(ox < 16), crush)], else_=[bump, bottom_contact]),
        ])
    live = all_(_platform('active') > 0, _platform('is_solid').eq(1), ~V.obj_standing.eq(V.obj_platform_row),
                V.s3k_dead.eq(0))
    return when(live, [
        ox.set(half_x - abs_(V.player_x - _platform('x'))),
        when(ox > 0, [
            dy.set(_vertical(V.player_y - platform_y, inverts)), oy.set(half_y + 4 - dy),
            when(dy < 4, [oy.set(half_y + dy), when(V.rolling, [oy.change(5)])]),
            when(all_(abs_(dy) < half_y, oy > 4), [
                when(ox > oy, [when(dy < 4, [bottom], else_=[top, ox.set(0)])]),
                when(ox > 0, [side]),
            ]),
        ]),
    ])


# the landing on the platform row's top (obj_platform_top), one copy for the contact's two landings: hydrocity's two-act
# scratch project.json sits at the upload cap
def _platform_land(zone, c):
    land = _land_on(V.obj_platform_top + _vertical(V.collision_radius, c['inverts']), V.obj_platform_row)
    return procedure('s3k_platform_land', zone['platformLanding'](c, land) if 'platformLanding' in zone else land)


def _platform_contact(*, wrap, wdy, row_is, zone, c, chars):
    radius = V.collision_radius
    top = V.obj_platform_top
    inverts = c['inverts']
    height = _vertical(_platform('top'), inverts)

    # the platform row's y in sonic's frame, once obj_platform_top holds its wrap-aware top
    def platform_y():
        return top - height if wrap else _platform('y')

    platform_y_now = V.player_y + wdy(_platform('y') - V.player_y) if wrap else _platform('y')
    # an attacking sonic passes through a monitor to break it, as does a gliding or sliding knuckles
    # (SolidObject_Monitor_SonicKnux); SolidObject_Monitor_Tails keeps it solid for the sidekick
    attacks = [V.rolling, V.homing_active, V.stomp_active, V.boost_active, V.air_boost_ticks > 0]
    breaks_monitor = row_is('monitor', index=V.obj_platform_row) & any_(
        *attacks, *([V.s3k_char_attack.eq(1)] if chars else []),
    )
    if chars:
        breaks_monitor = breaks_monitor & V.s3k_p2_pass.eq(0)
    # a falling sonic lands even on a faster-descending platform; landing clears airborne state like tile landings
    rise = _vertical(V.vy, inverts)
    settles = ~(rise > _vertical(_platform('dy'), inverts)) | ~(rise > 0)
    close = (V.player_y - top) * V.s3k_gravity < radius + 3 if inverts else V.player_y - radius < top + 3
    lands = all_(
        _platform('active') > 0, over_top(_platform('x'), _platform('width') + 8),
        settles, reaches_top(V.obj_platform_row, top, chars, inverts=inverts), close,
    )
    land = call('s3k_platform_land')
    top_contact = when(lands, land)
    if 'platformTopContact' in zone:
        top_contact = zone['platformTopContact'](c, top_contact, land)
    solid_box = _solid_box(platform_y=platform_y(), settles=settles, land=land, row_is=row_is, chars=chars,
                           inverts=inverts,
                           side_contact=_fragment(zone, 'platformSideContact', c),
                           bottom_contact=_fragment(zone, 'platformBottomContact', c),
                           crush_contact=_fragment(zone, 'platformCrushContact', c))
    return procedure('s3k_platform_contact', [
        V.obj_platform_i.set(1), repeat(L.obj_platforms.length, [
            V.obj_platform_row.set(L.obj_platforms[V.obj_platform_i]), top.set(platform_y_now + height),
            _fragment(zone, 'platformContactHead', c),
            when(_platform('is_face').eq(1), [
                V.obj_face_row.set(V.obj_platform_row), when(_face_reach(_platform), [call('s3k_directional_solid')]),
            ], else_=[when(~breaks_monitor, [top_contact, solid_box])]),
            V.obj_platform_i.change(1),
        ]),
    ])


# ---- homing: line of sight & the target choice ----

# a pixel-step ray from sonic to row obj_i that returns at its first solid point; ray_probe looks a cell up once per
# empty cell it crosses, so a ray pays the lookup ~once per 16 px instead of every pixel
def _target_los(layer):
    step = V.obj_ray_step
    return procedure('s3k_target_los', [
        V.obj_ray_blocked.set(0), V.obj_ray_count.set(math('ceiling', math('sqrt', V.obj_distance))), step.set(1),
        V.obj_ray_empty.set(0),
        V.obj_ray_dx.set(V.obj_player_dx / V.obj_ray_count), V.obj_ray_dy.set(V.obj_player_dy / V.obj_ray_count),
        repeat(V.obj_ray_count - 1, [
            V.s3k_probe_x.set(V.player_x + step * V.obj_ray_dx),
            V.s3k_probe_y.set(V.player_y + step * V.obj_ray_dy),
            ray_probe('obj_ray_empty', layer=layer),
            when(V.s3k_probe_solid, [V.obj_ray_blocked.set(1), stop('this script')]),
            step.change(1),
        ]),
    ])


def _choose_target(*, view, wrap, wdy, exclusions, recheck_exclusions=False):
    distance, dx, dy, aim_y = V.obj_distance, V.obj_player_dx, V.obj_player_dy, V.obj_aim_y

    # the candidate's y in sonic's frame, once s3k_object_delta has set obj_player_dy; target_y stays in that frame
    def target_y():
        return V.player_y + dy if wrap else get('y')

    # arrow intent nudges distance scoring without extending range or bypassing obstruction
    aim_score = distance * (1 - 0.18 * ((dx * V.input_axis + dy * aim_y) / (math('sqrt', distance) * V.obj_aim_length)))
    # neutral aim avoids distant floors; an explicit matching vertical arrow permits a small extra reach; the zone
    # excludes the targets it cannot hit yet
    candidate = all_(
        get('active').eq(1), get('cooldown').eq(0), *exclusions, distance < 224 * 224,
        any_(~(abs_(dy) > 96), all_(dy * aim_y > 0, ~(abs_(dy) > 128))),
        V.obj_target_score < V.obj_target_best,
        (V.input_axis.eq(0) & ~aim_y.eq(0)) | (dx * V.facing > -12),
        abs_(get('x') - V.camera_x) < view['halfWidth'] - 14,
        target_y() > V.camera_y - 166, target_y() < V.camera_y + 134,
    )
    pick = [
        V.target_valid.set(1), V.target_index.set(V.obj_i), V.target_x.set(get('x')), V.target_y.set(target_y()),
        V.obj_target_best.set(V.obj_target_score),
    ]
    choose = [
        aim_y.set(held('up') - held('down')), V.obj_aim_length.set(math('sqrt', _sq(V.input_axis) + _sq(aim_y))),
        V.target_valid.set(0), V.obj_target_best.set(224 * 224 * 1.18), V.obj_n.set(1), repeat(L.obj_nearby.length, [
            V.obj_i.set(L.obj_nearby[V.obj_n]),
            # only a target's delta & score are read (by candidate), so a row that cannot be one skips both
            when(get('is_target').eq(1), [
                call('s3k_object_delta'), V.obj_target_score.set(distance),
                when((V.obj_aim_length > 0) & (distance > 0), [V.obj_target_score.set(aim_score)]),
                when(candidate, [call('s3k_target_los'), when(V.obj_ray_blocked.eq(0), pick)]),
            ]),
            V.obj_n.change(1),
        ]),
        # the walk's last row keeps its delta, as when every row took one (the walk moves no row & not sonic)
        when(L.obj_nearby.length > 0, [call('s3k_object_delta')]),
    ]
    # a homing sonic follows his target while it stays live
    target = V.target_index
    follow_guard = get('active', target).eq(1)
    if recheck_exclusions:
        follow_guard = all_(follow_guard, *exclusions)
    # hydrocity brakes a refused lock before the old dash velocity can carry sonic into its hazard
    cancel = [V.target_valid.set(0), V.homing_active.set(0)]
    if recheck_exclusions:
        cancel.append(when(get('active', target).eq(1), [
            V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
        ]))
    follow = when(follow_guard, [
        V.target_x.set(get('x', target)),
        V.target_y.set(V.player_y + wdy(get('y', target) - V.player_y) if wrap else get('y', target)),
    ], else_=cancel)
    follow_body = [*([V.obj_i.set(target), call('s3k_object_delta')] if recheck_exclusions else []), follow]
    return procedure('choose_target', [when(V.homing_active.eq(0), choose, else_=follow_body)], comment=(
        'Only target rows take a delta during the walk. The last nearby row takes its delta afterwards, so the delta '
        'variables end as they would if every row had taken one.'))


# Touch_EnemyNormal: each enemy in a landing's chain pays Enemy_Points' next step, holding its last, & 10,000 from the
# 16th; monitors pay nothing & count no enemy defeat (obj_enemy_defeats feeds the voice streak). an enemy's
# Obj_Explosion frees its animal (loc_1E5F6) off the chain before this defeat counts; monitors (loc_1E61A) free none
def _defeat_procedures(animals, birds):
    chain = V.s3k_chain
    rewards = [
        V.obj_effect_type.set(4), call('s3k_spawn_effect'),
        when(get('enemy').eq(1), [
            call('s3k_animal_spawn') if animals else [],
            when(chain < 3, [V.score.change(L.s3k_chain_points[chain + 1])], else_=[
                when(chain < 15, [V.score.change(L.s3k_chain_points[4])], else_=[V.score.change(10000)]),
            ]),
            chain.change(1), V.obj_enemy_defeats.change(1),
        ]),
    ]
    procedures = []
    if birds:
        note = 'Direct and ranged hits use the same enemy chain. '
        procedures.append(procedure('s3k_defeat_rewards', rewards, label='explode the object and award points',
                                    comment=note + 'Only direct hits can bounce the player or refill boost.'))
        rewards = [call('s3k_defeat_rewards')]
    procedures.append(procedure('s3k_object_defeat', [
        *rewards,
        when(V.homing_active | (V.hit_request > 0), [V.obj_homing_hits.change(1)]), put('active', 0),
        call('physics_enemy_hit'), V.hit_request.set(0), broadcast('sfx_hit'),
    ]))
    return procedures


# ---- super tails' birds (Obj_SuperTailsBirds) ----

_BIRD_FIELDS = ('x', 'y', 'vx', 'vy', 'target', 'delay')
_BIRD_SLOTS = 4


def _bird_declarations():
    return [
        *(list_('bird_' + field, [0] * _BIRD_SLOTS) for field in _BIRD_FIELDS),
        list_('bird_candidates', []), list_('bird_hits', []),
        *(scalar('bird_' + name) for name in ('active', 'slot', 'cursor', 'age', 'dx', 'dy', 'valid', 'owner',
                                               'saved_row', 'direction', 'response')),
    ]


def _birds_live():
    return all_(V.s3k_super_active.eq(1), V.s3k_character.eq(2), V.s3k_dead.eq(0), V.obj_boss_defeated.eq(0),
                V.s3k_transition_state.eq(0), V.s3k_over.eq(0), V.s3k_time_over.eq(0))


def _retire_birds():
    return when(V.bird_active, [when(~_birds_live(), [call('s3k_birds_clear')])])


def _bird_reset():
    slot = V.bird_slot
    return [
        V.bird_active.set(0), V.bird_age.set(0), L.bird_candidates.clear(), L.bird_hits.clear(),
        slot.set(1), repeat(_BIRD_SLOTS, [
            *(L['bird_' + field].replace(slot, 0) for field in _BIRD_FIELDS), slot.change(1),
        ]),
    ]


def bird_defeat():
    """Retire the current ordinary enemy after its zone-specific child and slot cleanup."""
    return [when(get('active').eq(1) & get('enemy').eq(1), [
        call('s3k_defeat_rewards'), put('active', 0), broadcast('sfx_hit'),
        when(V.s3k_char_state.eq(1), [V.tails_chain.change(1)]),
    ])]


def shift_birds(dx, dy):
    """Move the flock with a looping arena's shift_frame before contacts run."""
    return when(V.bird_active, [
        column.replace(slot, column[slot] + delta)
        for column, delta in ((L.bird_x, dx), (L.bird_y, dy))
        if not isinstance(delta, (int, float)) or delta != 0
        for slot in range(1, _BIRD_SLOTS + 1)
    ])


# bosses and multi-hit enemies own their vulnerability, shared hit timer and defeat transitions.
# ordinary enemies use the live homing flag. nothing else is a default target.
def _bird_responses(c, rules, exclusions):
    custom = {kind: rule for kind, rule in rules.items() if c['live'](kind)}
    default = all_(get('enemy').eq(1), get('visible').eq(1), get('is_target').eq(1), *exclusions)
    response = V.bird_response
    hit = [when(response.eq(0), bird_defeat())] if custom else bird_defeat()
    check = [V.bird_valid.set(add(0, default)), response.set(0) if custom else []]
    for number, (kind, rule) in enumerate(custom.items(), 1):
        if not rule['hit'] or not _some(rule['hit']):
            raise ValueError(f'No bird hit response for {kind}')
        if any(node.get('procedureId') in ('s3k_object_defeat', 'physics_enemy_hit')
               for node in statement_nodes(rule['hit'])):
            raise ValueError(f'Bird hit on {kind} would rebound Tails')
        matches = c['rowIs'](kind)
        check.append(when(matches, [
            response.set(number), V.bird_valid.set(add(0, rule['vulnerable'])),
            V.bird_owner.set(rule.get('owner', V.obj_i)),
        ]))
        hit.append(when(response.eq(number), rule['hit']))
    live = all_(get('active').eq(1), get('cooldown').eq(0), on_screen(c, get('width'), get('top')))
    return [
        procedure('s3k_bird_check', [
            V.bird_valid.set(0), V.bird_owner.set(V.obj_i),
            when(live, [
                call('s3k_object_delta') if custom or exclusions else [], check,
                when(L.bird_hits.index_of(V.bird_owner) > 0, [V.bird_valid.set(0)]),
            ]),
        ], label='check if a bird can hit this row'),
        procedure('s3k_bird_hit', [L.bird_hits.append(V.bird_owner), hit], label='strike without bouncing Tails',
                  comment='The first strike spends the shared hit for this tick. A boss owns its own hurt timer.'),
    ]


def _bird_search(c, rules):
    cursor = V.bird_cursor
    possible = get('enemy').eq(1)
    if rules:
        possible = possible | c['rowIs'](*rules)
    return [
        L.bird_candidates.clear(), L.bird_hits.clear(), cursor.set(1), repeat(L.obj_nearby.length, [
            V.obj_i.set(L.obj_nearby[cursor]),
            when(possible, [
                call('s3k_bird_check'), when(V.bird_valid, [L.bird_candidates.append(V.obj_i)]),
            ]),
            cursor.change(1),
        ]),
    ]


def _bird_aim(c):
    slot, cursor = V.bird_slot, V.bird_cursor
    target, delay = L.bird_target[slot], L.bird_delay[slot]
    angle = (V.bird_age * 2 + (slot - 1) * 64) * (360 / 256)
    dx, dy = V.bird_dx, V.bird_dy
    release = [L.bird_target.replace(slot, 0), L.bird_delay.replace(slot, 120)]
    orbit = [
        dx.set(V.player_x + floor(32 * math('sin', angle)) - L.bird_x[slot]),
        dy.set(c['wdy'](V.player_y + 32 * c['gravity'] - floor(16 * math('cos', angle)) - L.bird_y[slot])),
    ]
    claim = [
        cursor.set(1), until((cursor > L.bird_candidates.length) | (target > 0), [
            V.obj_i.set(L.bird_candidates[cursor]),
            when(L.bird_target.index_of(V.obj_i).eq(0), [
                call('s3k_bird_check'), when(V.bird_valid, [L.bird_target.replace(slot, V.obj_i)]),
            ]),
            cursor.change(1),
        ]),
    ]
    pursue = [
        V.obj_i.set(target), call('s3k_bird_check'),
        when(V.bird_valid & (L.bird_candidates.index_of(target) > 0), [
            dx.set(get('x') - L.bird_x[slot]), dy.set(c['wdy'](get('y') - L.bird_y[slot])),
            when((abs_(dx) < 12) & (abs_(dy) < 12), [call('s3k_bird_hit'), release]),
        ], else_=[release, orbit]),
    ]
    return [
        when(delay > 0, [L.bird_delay.replace(slot, delay - 1)], else_=[when(target.eq(0), claim)]),
        when(target > 0, pursue, else_=orbit),
    ]


def _bird_move(c):
    slot = V.bird_slot

    def steer(axis):
        speeds = L['bird_v' + axis]
        direction = V.bird_direction
        return [
            direction.set(1 - 2 * (V['bird_d' + axis] < 0)),
            speeds.replace(slot, speeds[slot] + direction * (0.125 + 0.375 * (speeds[slot] * direction < 0))),
        ]

    y = L.bird_y[slot] + L.bird_vy[slot]
    return [
        steer('x'), steer('y'),
        when(abs_(L.bird_vy[slot]) > 16, [L.bird_vy.replace(slot, 16 - 32 * (L.bird_vy[slot] < 0))]),
        L.bird_x.replace(slot, L.bird_x[slot] + L.bird_vx[slot]),
        L.bird_y.replace(slot, V.player_y + c['wdy'](y - V.player_y)),
    ]


def _bird_procedures(c, rules, exclusions):
    slot = V.bird_slot
    start = [
        V.bird_active.set(1), slot.set(1), repeat(_BIRD_SLOTS, [
            L.bird_x.replace(slot, V.player_x - 192), L.bird_y.replace(slot, V.player_y + 192), slot.change(1),
        ]),
    ]
    fly = [
        when(V.bird_active.eq(0), start), V.bird_saved_row.set(V.obj_i), call('s3k_bird_search'),
        slot.set(1), repeat(_BIRD_SLOTS, [call('s3k_bird_aim'), call('s3k_bird_move'), slot.change(1)]),
        V.bird_age.change(1), V.obj_i.set(V.bird_saved_row),
        when(V.obj_i > 0, [call('s3k_object_delta')]) if rules or exclusions else [],
    ]
    return [
        procedure('s3k_birds_clear', _bird_reset(), label='send the birds away'),
        procedure('s3k_birds_tick', [
            when(_birds_live(), [when(V.mode.eq('play') & V.s3k_ring_hold.eq(0), fly)],
                 else_=[when(V.bird_active, [call('s3k_birds_clear')])]),
        ], label='fly the four birds', comment='Only Super Tails calls the flock. Each bird owns its own target and '
                                              'velocity. The flock leaves immediately when the form ends.'),
        procedure('s3k_bird_search', _bird_search(c, rules), label='find targets for the flock'),
        *_bird_responses(c, rules, exclusions),
        procedure('s3k_bird_aim', _bird_aim(c), label='choose a free target or circle Tails',
                  comment='Recheck the target before striking. A hit or lost target starts a two second rest.'),
        procedure('s3k_bird_move', _bird_move(c), label='steer the bird',
                  comment='Accelerate by one eighth of a pixel per tick. Turn four times faster when reversing.'),
    ]


def _draw_birds(c):
    slot = V.bird_draw_slot
    x, y = L.bird_x[slot] - V.camera_x, c['wdy'](L.bird_y[slot] - V.camera_y)
    frame = 1 + (floor(V.bird_age / 2) % 2) * (1 - V.opt_detail)
    if c['inverts']:
        frame = frame + 2 * (V.s3k_gravity < 0)
    shown = (abs_(x) < c['view']['halfWidth'] + 8) & (abs_(y) < c['view']['height'] / 2 + 8)
    return when(all_(V.obj_draw_pass.eq(0), V.bird_active, _birds_live()), [
        block('motion_setrotationstyle', {}, {'STYLE': 'left-right'}),
        slot.set(1), repeat(_BIRD_SLOTS, [
            when(shown, [
                costume(L.bird_costumes[frame]),
                block('motion_pointindirection', {'DIRECTION': 90 - 180 * (L.bird_vx[slot] < 0)}),
                c['place'](x, y), stamp(),
            ]), slot.change(1),
        ]),
    ])


# ---- the plane switchers (Obj_PathSwap) ----

def _path_sides(rows, row_ranges, side):
    if set(row_ranges) <= {'act1', 'act2'}:
        return by_act(rows, row_ranges, side)
    acts = [int(key[3:]) for key in row_ranges]

    def sides(act):
        first, last = row_ranges[f'act{act}']['objects']
        return [side(rows[n - 1], n) for n in range(first, last + 1)]

    return dispatch_act(acts, sides)


# the parameter saves the caller's row without changing any simulated scratch variable
def _path_procedures(rows, row_ranges, row_is, shared, wdy):
    if not any(row['kind'] == 'path' for row in rows):
        return [procedure('s3k_path_reset', [L.obj_nearby_paths.clear()])]
    if shared:
        def walk(saved):
            return [
                V.obj_i.set(V.obj_row_start),
                repeat(V.obj_row_count, [
                    when(row_is('path'), [
                        when(get('state'), [put('timer', V.player_y < _path_y(wdy, get('y')))],
                             else_=[put('timer', V.player_x > get('x'))]),
                    ]),
                    V.obj_i.change(1),
                ]),
                V.obj_i.set(saved),
            ]

        reset = define_block('s3k_reset_paths', ['reset paths then return to row', number_param('row', key='r')], walk)
        return [reset, procedure('s3k_path_reset', [reset.call(V.obj_i)])]

    def side(row, n):
        if row['kind'] != 'path':
            return []
        crossed = V.player_y < _path_y(wdy, row['y']) if js_truthy(row.get('state')) else V.player_x > row['x']
        return [put('timer', crossed, n)]

    return [procedure('s3k_path_reset', [_path_sides(rows, row_ranges, side)])]


# a characters build's sidekick keeps his own side of each trigger in s3k_p2_path_side (Obj_PathSwap's per-player
# bit), sized to the table & seeded from his stored position, outside the swap (engine/player/sidekick.py)
def _path_reset_p2(rows, row_ranges, wdy):
    def side(row, n):
        if row['kind'] != 'path':
            return []
        path_y = _path_y(wdy, row['y'], V.s3k_p2_player_y)
        crossed = V.s3k_p2_player_y < path_y if js_truthy(row.get('state')) else V.s3k_p2_player_x > row['x']
        return [L.s3k_p2_path_side.replace(n, crossed)]

    return procedure('s3k_path_reset_p2', [
        L.s3k_p2_path_side.clear(), repeat(L.obj_x.length, [L.s3k_p2_path_side.append(0)]),
        _path_sides(rows, row_ranges, side),
    ])


# one trigger's crossing; read() & write(value) are the player's stored side (sonic's timer column, the sidekick's
# s3k_p2_path_side)
def _path_contact(wdy, id='s3k_path_contact', read=lambda: get('timer'), write=lambda value: put('timer', value)):
    side = V.obj_path_side
    y = _path_y(wdy, get('y'))
    # a vertical trigger (state 0) spans its range up & down, a horizontal one (state 1) across
    in_range = any_(
        all_(get('state').eq(0), abs_(y - V.player_y) < get('range'), abs_(get('x') - V.player_x) < 64),
        all_(get('state').eq(1), abs_(get('x') - V.player_x) < get('range'), abs_(y - V.player_y) < 64),
    )
    return procedure(id, [
        side.set(~(V.player_x < get('x'))),
        when(get('state'), [side.set(~(V.player_y > y))]),
        when(~side.eq(read()), [
            write(side),
            when(((get('subtype') < 128) | V.grounded) & in_range, [
                V.obj_path_plane.set(V.s3k_collision_plane),
                when(side, [
                    when(get('flip').eq(1), [V.s3k_collision_plane.set(floor(get('subtype') / 8) % 2)]),
                    V.s3k_player_priority.set(floor(get('subtype') / 32) % 2),
                ], else_=[
                    when(get('flip').eq(1), [V.s3k_collision_plane.set(floor(get('subtype') / 16) % 2)]),
                    V.s3k_player_priority.set(floor(get('subtype') / 64) % 2),
                ]),
                when(~V.obj_path_plane.eq(V.s3k_collision_plane), [
                    V.s3k_path_changed.set(1), V.s3k_path_changes.change(1),
                ]),
            ]),
        ]),
    ])


def _path_contact_p2(wdy):
    return _path_contact(wdy, 's3k_path_contact_p2', lambda: L.s3k_p2_path_side[V.obj_i],
                         lambda value: L.s3k_p2_path_side.replace(V.obj_i, value))


# switches run before each collision resolution, the sidekick's (a characters build) w/ his own sides
# * s3k_object_row lists the near paths in obj_nearby_paths in obj_nearby's order, so this walks only them, w/o a kind
# test per nearby row
def _path_tick(chars=False, *, deferred=False):
    cursor = V.obj_path_cursor
    # sand switches run after movement. keep their pending change for the next probe of this rider only
    changed = 0 + V.s3k_path_changed.eq(2) if deferred else 0

    def walk(contact):
        return repeat(L.obj_nearby_paths.length, [V.obj_i.set(L.obj_nearby_paths[cursor]), call(contact), cursor.change(1)])

    return procedure('s3k_path_tick', [
        V.obj_path_saved_row.set(V.obj_i), cursor.set(1), V.s3k_path_changed.set(changed),
        when(V.s3k_p2_pass, [walk('s3k_path_contact_p2')], else_=[walk('s3k_path_contact')]) if chars
        else walk('s3k_path_contact'),
        V.obj_i.set(V.obj_path_saved_row),
    ])


# ---- the contact pass ----

# the pieces _ObjectsBuilder._contact_procedures hands _object_contacts
class _ContactParams(TypedDict):
    inverts: bool
    sk: bool
    # the zone's contactsHead fragment
    head: object
    live: Callable[..., object]
    on_kind: Callable[..., object]
    is_: Callable[..., object]
    dispatch: KindDispatch
    attacking: Callable[..., object]
    # the zone's enemyContact & contactsDrop fragments
    enemy_contact: object
    contacts_drop: object
    # the sidekick pass's enemy contact: the zone's enemyContactP2, else its enemyContact
    enemy_contact_p2: object
    # a characters build, whose tails may carry sonic (_carried_solids)
    chars: bool
    # the giant ring's contact
    giant_contact: object
    # the zone's damageKinds fragment
    damage_kinds: object
    # whether a machinery contact exists (s3k_machinery_contact is called only then)
    machinery_contact: bool
    # the zone's afterContacts fragment
    after_contacts: object
    # the object ids that sparkle in an effect slot when collected
    stray_rings: object
    site: bool
    # whether TouchResponse skips players who began this tick in a touchless ride
    touchless: bool


# a ring's pickup: a layout ring becomes its own sparkle (s3k_ring_row's _ring_sparkle) & leaves the draw list, a spill
# or stray object ring's sparkle takes an effect slot; boost false is the sidekick's (no gauge, & a ring sonic took this
# tick, active 2, is spent). detail: engine/NOTES.md#object_contacts_p2
def _ring_pickup(on_kind, stray_rings, *, boost=True):
    own_sparkle = [put('active', 2), put('timer', 24), put('flip', 1), L.obj_slots.remove(L.obj_slots.index_of(V.obj_i))]
    slot_sparkle = [V.obj_effect_type.set(3), call('s3k_spawn_effect'), put('active', 0)]
    return on_kind('ring', [when(near(18, 24) if boost else get('active').eq(1) & near(18, 24), [
        when(any_(*(V.obj_i.eq(n) for n in stray_rings)), slot_sparkle, else_=own_sparkle) if stray_rings
        else own_sparkle,
        V.rings.change(1), [V.boost.change(8), when(V.boost > 100, [V.boost.set(100)])] if boost else [],
        broadcast('sfx_ring'),
    ])])


# same_life (sonic's kill tick ends his walk) is None for the sidekick, whose own kill ends his
def _lived(*conditions):
    return all_(*(condition for condition in conditions if condition is not None))


def _scattered_ring_pickup(on_kind, same_life):
    return on_kind('scattered-ring', [when(_lived(get('cooldown').eq(0), near(18, 24), same_life), [
        V.obj_effect_type.set(3), call('s3k_spawn_effect'), put('active', 0), V.rings.change(1),
        V.obj_ring_recovered.change(1), broadcast('sfx_ring'),
    ])])


# where a player stands in sub_2326C's second launch range: along it in x, & apart from the spring in y
def _spring_range(chars, inverts):
    # the range starts at the spring, or $28 px left of it when X-flipped
    along = 40 * (get('flip') < 0) - V.obj_player_dx
    # for the same feet the source's centre is higher by the radii's difference
    return along, V.obj_player_dy - _vertical(source_radius(chars) - V.collision_radius, inverts)


# sub_2326C: a grounded player not moving back into a horizontal spring launches from up to $28 px out along its facing
# & within $18 px of its y, so one recessed in a wall fires w/o a side contact
# * a sliding knuckles keeps Status_InAir. the port's departures: engine/README.md#player-and-water-presentation
def _recessed_spring(launch, chars, *, second):
    held = any_(V.obj_controlled, *([V.s3k_char_state.eq(SLIDE)] if chars else []))
    moving_back = V.ground_speed * get('flip') < 0

    def steps(along, apart):
        return [when(get('state').eq(1) & V.grounded, [when(~(held | moving_back), [
            when(~(along < 0) & (along < 40), [when(~(apart < -24) & (apart < 24), [
                # sub_23190's pull; adaptation: face & homing launches keep his x
                V.player_x.change(-8 * get('flip')), call(launch),
            ])]),
        ])])]

    return define_block('s3k_recessed_spring' + ('_p2' if second else ''), [
        'try a recessed spring for player ' + ('2' if second else '1') + ' at distance', number_param('distance', key='x'),
        'and height', number_param('height', key='y'),
    ], steps, comment='A horizontal spring also launches a grounded player up to 40 pixels away, so one set back in a '
                      'wall still fires. It first pulls him 8 closer.')


# the launch each way into a spring shares. homing() is a fresh test of sonic's homing arrival, None for the sidekick, &
# spent what the launch leaves behind: sonic's the row's cooldown, the sidekick's his own, so neither spends the other's
def _spring_launch(homing, spent, inverts):
    subtype = get('subtype')
    return [
        V.obj_ax.set(0), V.obj_ay.set(get('range')),
        when(get('state').eq(1), [V.obj_ax.set(get('range') * get('flip')), V.obj_ay.set(0)]),
        when(get('state').eq(2), [V.obj_ay.set(-1 * get('range'))]),
        when(any_(get('state').eq(3), get('state').eq(4)), [
            V.obj_ax.set(get('range') * get('flip')), when(get('state').eq(4), [V.obj_ay.set(-1 * get('range'))]),
        ]),
        # adaptation: a homing hit keeps a horizontal spring's launch & drops the dive's or the arrival's vy, even when
        # it meets the pointed face short of the arrival; any other spring launches an arrival straight up
        # * timer 1 marks the spring so its solid lets him out (s3k_directional_solid)
        when(all_(get('state').eq(1), _homing_claims(V.obj_i)), [V.vy.set(0), put('timer', 1)], else_=[
            when(homing(), [
                V.obj_ax.set(0), V.obj_ay.set(_vertical(get('range'), inverts)), V.vx.set(0),
                V.ground_speed.set(0), put('timer', 1),
            ], else_=[put('timer', 0)]),
        ]) if homing else [],
        when((floor(subtype / 128) % 2).eq(1), [
            when(get('state').eq(1), [V.vy.set(0)], else_=[V.vx.set(0), V.ground_speed.set(0)]),
        ]),
        # spring launch owns boost cancellation, while horizontal launches preserve support & vertical speed
        V.launch_spring_horizontal.set(get('state').eq(1)),
        V.launch_preserve_vx.set(V.obj_ax.eq(0)),
        V.launch_vx.set(V.obj_ax / V.environment_speed), V.launch_vy.set(V.obj_ay / V.environment_speed),
        call('physics_spring_launch'),
        when(~V.obj_ax.eq(0), [V.facing.set(1 - 2 * (V.vx < 0))]),
        V.obj_standing.set(0), *spent, broadcast('sfx_spring'),
        # subtype bits 2-3 pick the collision plane like the source spring routines (loc_216C6 & siblings); without this
        # hydrocity's plane-b ramp after a ceiling spring never opens
        when((floor(subtype / 4) % 4).eq(1), [V.s3k_collision_plane.set(0)]),
        when((floor(subtype / 4) % 4).eq(2), [V.s3k_collision_plane.set(1)]),
    ]


# a spring launches from its stamped face or a homing arrival, else as a recessed one; ready is its cooldown & life test
# * its two procedures join the pass's helpers
def _spring_contact(helpers, *, ready, touched, homing, spent, params, second=False):
    chars = params['chars']
    launch = 's3k_spring_launch' + ('_p2' if second else '')
    recessed = _recessed_spring(launch, chars, second=second)
    helpers.extend([
        procedure(launch, _spring_launch(homing, spent, params['inverts']),
                  label='launch player ' + ('2' if second else '1') + ' from spring'),
        recessed,
    ])
    return [V.obj_face_active.set(1), *_spring_face(get), when(ready, [
        when(any_(touched, *([homing()] if homing else [])), [call(launch)],
             else_=[recessed.call(*_spring_range(chars, params['inverts']))]),
    ])]


# spikes hurt through the face their contact stamp (stamp(), this pass's) names
def _spikes_contact(stamp, same_life, *, site=False):
    return [
        V.obj_face_active.set(1), *_spike_face(get),
        when(_lived(get('contact_tick').eq(stamp()), get('contact_face').eq(V.obj_face_active), same_life),
             row_damage(site)),
    ]


# the invisible hurt blocks act through one solid face: top by default, the sides when X-flipped, the bottom when
# flipped in y; the horizontal kind hurts (sub_228EC) and the vertical kind kills (sub_1D3B2 -> Kill_Character)
def _hurt_blocks(live, is_, stamp, same_life):
    hurt_kinds = [kind for kind in ('hurt-h', 'hurt-v') if live(kind)]
    face = get('contact_face')
    solid_face = any_(
        all_(get('flip').eq(-1), any_(face.eq(2), face.eq(4))),
        all_(get('flip').eq(1), get('flip_y').eq(-1), face.eq(3)),
        all_(get('flip').eq(1), get('flip_y').eq(1), face.eq(1)),
    )
    return when(is_(*hurt_kinds), [when(_lived(get('contact_tick').eq(stamp()), same_life, solid_face), [
        V.damage_source_x.set(get('x')), when(is_('hurt-v'), [call('physics_respawn')], else_=[call('physics_damage')]),
    ])]) if hurt_kinds else []


# shots keep their box
def _shot_damage(*, site=False):
    return when(all_(get('state') < 2, get('cooldown').eq(0), near(get('width'), 22)), row_damage(site))


# hurt boxes keep their box; the zone adds its own touch hazards, each its own kind's
def _box_hazards(on_kind, damage_kinds, *, site=False):
    hurt = on_kind('hurt', [when(near(get('width'), 22), row_damage(site))])
    return hurt, when(any_(*damage_kinds), row_damage(site)) if damage_kinds else []


# the kind whose ride holds a player w/ object_control $81 (Obj_AutomaticTunnel); obj_tunnel then names its row
# * hydrocity's water tunnels set obj_tunnel too but leave TouchResponse running, so the guard needs this kind's rows
#   or a zone carrier's touchless opt-in (ObjectModule.touchless)
_TOUCHLESS_TUNNEL = 'automatic-tunnel'


# Sonic_Control & Tails_Control skip TouchResponse while object_control & $A0, read before the ride's own turn: the hold
# a tick began w/ decides, so capture touches & release doesn't. contacts that test the player themselves still run
# * in a zone w/ touchless rides the touches become the helper procedure name, whose note tells of the skip
def _touch_response(helpers, touchless, touches, *, name, label, note, dispatch=None):
    if not touchless:
        return touches
    body = [when(V.obj_tunnel_previous.eq(0), dispatch.gate_runs(touches) if dispatch else touches)]
    # kept as chain keeps its bodies, so the pass's gates read the call as the kinds it acts on
    if dispatch:
        dispatch.bodies[name], dispatch.body_kinds[name] = body, dispatch.kinds_of(body[0])
    helpers.append(procedure(name, body, label=label, comment=note))
    return call(name)


_TOUCH_NOTE = ('A player who began this tick riding an automatic tunnel skips these. The capture tick still touches '
               'them; the release tick does not.')
_HAZARD_NOTE = 'Shots and hurt boxes also skip a player who began this tick riding an automatic tunnel.'


# the ring count has just earned the 100 or 200 ring life, which s3k_progress_tick (engine/session/progress.py) gives w/ its
# jingle later this tick; the same test of Extra_life_flags' bits 1 & 2
def _ring_life_due():
    def lacks(bit):
        return V.s3k_life_flags % (bit * 2) < bit

    return ~(V.rings < 100) & (lacks(2) | (~(V.rings < 200) & lacks(4)))


# a sonic tails carries still meets the solid rows (object_control 3: SolidObject_cont skips only bit 7), which his own
# substeps no longer sweep: the solid pass where he hangs stamps the faces the touches below read, & a landing or a
# push-out lets go as Tails_Carry_Sonic does (the assist's cooldown). detail: engine/NOTES.md#assist (Carrying)
def _carried_solids(inverts):
    pushed = ~V.player_x.eq(V.previous_x)
    moved = any_(V.grounded, pushed, ~V.player_y.eq(V.previous_y))
    # loc_1445A: a changed x speed leaves him rising at $100; a landing is Player_TouchFloor's, a bump keeps its speeds
    release = when(V.grounded, [call('s3k_air_landing')], else_=[when(pushed, [V.vy.set(_vertical(1, inverts))])])
    # * no substep ran, so the pass sets what s3k_platform_contact reads of one: no sweep, & begun in the air
    return when(carried_by_tails(), [
        V.previous_x.set(V.player_x), V.previous_y.set(V.player_y), V.s3k_step_was_grounded.set(0),
        call('s3k_platform_contact'),
        when(moved, [V.obj_boss_controlled.set(0), release]),
    ])


def _object_contacts(params: _ContactParams):
    head, live, on_kind, is_ = params['head'], params['live'], params['on_kind'], params['is_']
    dispatch, attacking, enemy_contact = params['dispatch'], params['attacking'], params['enemy_contact']
    contacts_drop, giant_contact = params['contacts_drop'], params['giant_contact']
    machinery_contact, after_contacts = params['machinery_contact'], params['after_contacts']
    site = params['site']
    subtype = get('subtype')
    same_life = V.deaths.eq(V.deaths_before)
    helpers = []
    invincibility = subtype.eq(8)
    shoes = [V.s3k_shoes_ticks.set(1200)]
    if params['sk']:
        invincibility = invincibility & V.s3k_super_active.eq(0)
        shoes.extend(super_forms.pickup_shoes())
    break_monitor = on_kind('monitor', [when(near(22, 24) | V.hit_request.eq(V.obj_i), [
        when(attacking(), [
            monitor.release_icon(),
            when(subtype.eq(1), [call('s3k_extra_life')]),
            # Monitor_Give_Rings ends in sfx_RingRight, or in the 1-up alone when the ten earn a ring life
            when(subtype.eq(3), [V.rings.change(10), when(~_ring_life_due(), [broadcast('sfx_ring')])]),
            # speed shoes: Monitor_Give_SpeedShoes' $4B0 ticks
            when(subtype.eq(4), shoes),
            when(any_(subtype.eq(5), subtype.eq(6), subtype.eq(7)), [
                V.obj_shield.set(subtype), V.s3k_shield_used.set(0), V.s3k_shield_action.set(0),
                V.s3k_shield_ticks.set(0),
                when(subtype.eq(5), [broadcast('sfx_fire_shield')]),
                when(subtype.eq(6), [broadcast('sfx_lightning_shield')]),
                when(subtype.eq(7), [broadcast('sfx_bubble_shield')]),
            ]),
            when(invincibility, [
                V.obj_invincibility_ticks.set(1200), V.s3k_monitor_stars.set(1) if params['sk'] else [],
                broadcast('sfx_checkpoint'),
            ]),
            call('s3k_object_defeat'),
            # Monitor_Give_Eggman: the broken subtype 2 monitor hurts sonic through sub_228EC instead of rewarding him
            when(subtype.eq(2), row_damage(site)),
        ]),
    ])])

    def homing_arrival():
        return V.hit_request.eq(V.obj_i) | all_(V.homing_active, V.target_index.eq(V.obj_i), V.obj_distance < 14 * 14)

    touched_face = all_(get('contact_tick').eq(V.stage_ticks), get('contact_face').eq(V.obj_face_active))
    spring = on_kind('spring', _spring_contact(
        helpers, ready=get('cooldown').eq(0) & same_life, touched=touched_face, homing=homing_arrival,
        spent=[put('cooldown', 24), V.hit_request.set(0)], params=params,
    ))
    # the touch tick stays in timer for the ball's orbit & the blink (engine/objects/kinds.py checkpoint, starpost_ball)
    # * sub_2D028 saves only at a post numbered above Last_star_post_hit (obj_checkpoint_number), so a lower one
    # reached later never moves the checkpoint back; its motion lights it instead
    unhit = V.obj_checkpoint_number < subtype
    checkpoint = on_kind('checkpoint', [when(all_(get('active').eq(1), near(20, 42), unhit), [
        V.obj_checkpoint_number.set(subtype),
        put('active', 2), put('frame', 1), put('timer', V.stage_ticks), V.checkpoint_x.set(get('x')),
        V.checkpoint_y.set(get('y') + _vertical(24, params['inverts'])), V.s3k_checkpoint_plane.set(V.s3k_collision_plane),
        V.obj_checkpoint_priority.set(V.s3k_player_priority), V.s3k_checkpoint_timer.set(V.s3k_timer_ticks),
        broadcast('sfx_checkpoint'),
    ])])
    # elemental shields reflect incoming enemy shots before body damage can consume the shield
    incoming = get('vx') * V.obj_player_dx + get('vy') * V.obj_player_dy < 0
    projectile = on_kind('projectile', [
        when(all_(get('state') < 2, V.obj_shield > 0, get('cooldown').eq(0), near(24, 24), incoming), [
            V.obj_distance.set(math('sqrt', V.obj_distance)), when(V.obj_distance < 1, [V.obj_distance.set(1)]),
            put('vx', V.obj_player_dx / V.obj_distance * 4), put('vy', V.obj_player_dy / V.obj_distance * 4),
            put('cooldown', 8),
        ]),
        _shot_damage(site=site),
    ])
    hurt, zone_hazards = _box_hazards(on_kind, params['damage_kinds'], site=site)
    # a dead sonic touches nothing (Kill_Character's routine 6 skips TouchResponse); a kill partway through the walk
    # ends it for the rows after. adaptation: nor does a held one, though the giant ring's object_control $53 leaves
    # S3K's TouchResponse running, since here the hold ends back in the act instead of in a special stage
    # * each touch tests its own kinds, so gate_runs skips the runs a nearby row's kind never meets
    touches = [
        call('s3k_object_delta'),
        *dispatch.gate_runs([
            _touch_response(helpers, params['touchless'], [
                _ring_pickup(on_kind, params['stray_rings']), _scattered_ring_pickup(on_kind, same_life), enemy_contact,
                break_monitor,
            ], name='s3k_touch_rings_and_enemies', label='touch rings, monitors and enemies', note=_TOUCH_NOTE,
                dispatch=dispatch),
            spring, on_kind('spikes', _spikes_contact(lambda: V.stage_ticks, same_life, site=site)),
            _hurt_blocks(live, is_, lambda: V.stage_ticks, same_life), contacts_drop, giant_contact, checkpoint,
            _touch_response(helpers, params['touchless'], [projectile, hurt, zone_hazards],
                            name='s3k_touch_shots_and_hazards', label='touch shots and hurt boxes',
                            note=_HAZARD_NOTE, dispatch=dispatch),
            call('s3k_machinery_contact') if machinery_contact else [],
        ]),
    ]
    touching = V.s3k_dead.eq(0) & V.s3k_ring_hold.eq(0)
    return [*helpers, procedure('object_contacts', [
        head,
        when(touching, [
            _carried_solids(params['inverts']) if params['chars'] else [],
            V.obj_n.set(1), repeat(L.obj_nearby.length, [
                V.obj_i.set(L.obj_nearby[V.obj_n]), when((get('active') > 0) & V.s3k_dead.eq(0), touches),
                V.obj_n.change(1),
            ]),
        ]),
        after_contacts,
        V.hit_request.set(0), call('s3k_player_pose_update'), V.obj_previous_input.set(V.input_axis),
    ])]


# the cpu sidekick's contact pass inside the swap: the nearby rows in a box (x, y) around tails touch as sonic's do,
# less what takes Player_1 alone, w/ this pass's stamps. detail: engine/NOTES.md#object_contacts_p2
def _object_contacts_p2(params: _ContactParams, box, wdy, machinery_contact, after_contacts):
    live, on_kind, is_ = params['live'], params['on_kind'], params['is_']
    same_life = None
    helpers = []

    # the stamp s3k_directional_face wrote in his pass (engine/player/sidekick.py sets the offset)
    def stamp():
        return V.stage_ticks + V.s3k_contact_stamp

    touched_face = all_(get('contact_tick').eq(stamp()), get('contact_face').eq(V.obj_face_active))
    spring = on_kind('spring', _spring_contact(
        helpers, ready=~V.s3k_sidekick_spring_row.eq(V.obj_i), touched=touched_face, homing=None,
        spent=[V.s3k_sidekick_spring_row.set(V.obj_i), V.s3k_sidekick_spring_ticks.set(24)], params=params,
        second=True,
    ))
    hurt, zone_hazards = _box_hazards(on_kind, params['damage_kinds'])
    touches = [
        call('s3k_object_delta'),
        _touch_response(helpers, params['touchless'], [
            _ring_pickup(on_kind, params['stray_rings'], boost=False), _scattered_ring_pickup(on_kind, same_life),
            params['enemy_contact_p2'],
        ], name='s3k_touch_rings_and_enemies_p2', label='touch rings and enemies as player 2', note=_TOUCH_NOTE),
        spring, on_kind('spikes', _spikes_contact(stamp, same_life)),
        _hurt_blocks(live, is_, stamp, same_life),
        _touch_response(helpers, params['touchless'], [on_kind('projectile', [_shot_damage()]), hurt, zone_hazards],
                        name='s3k_touch_shots_and_hazards_p2', label='touch shots and hurt boxes as player 2',
                        note=_HAZARD_NOTE),
        machinery_contact,
    ]
    near_tails = all_(get('active') > 0, abs_(get('x') - V.player_x) < box[0], abs_(wdy(get('y') - V.player_y)) < box[1])
    # a kill (physics_respawn's sidekick branch) sends him to the fly-in & ends the walk; the tails assist's carry (4)
    # walks as the cpu (1) does
    walking = V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(assist.CARRY)
    return [*helpers, procedure('object_contacts_p2', [
        V.obj_n.set(1), repeat(L.obj_nearby.length, [
            V.obj_i.set(L.obj_nearby[V.obj_n]), when(near_tails & walking, touches), V.obj_n.change(1),
        ]),
        when(walking, after_contacts) if _some(after_contacts) else [],
        V.hit_request.set(0),
    ])]


# ---- the draw ----

# * each pass stamps its live rows in slot order, so a pass draws its last slot on top
def _slot_walk(row, passes):
    live_row = get('active', V.obj_row) > 0
    return when(V.mode_active.eq(1), [V.obj_draw_slot.set(1), repeat(L.obj_slots.length, [
        V.obj_row.set(L.obj_slots[V.obj_draw_slot]),
        when(live_row & passes['condition'] if js_truthy(passes) else live_row, row),
        V.obj_draw_slot.change(1),
    ])])


# the 1-up monitor's face hook: while player 1 is tails or knuckles (s3k_char), Map_Monitor's frame 2 swaps to that
# character's whole frame (PLC_07 & PLC_05 load his life icon where PLC_01 loads sonic's), dry or wet as the row's slot
# * a characters build only (oneup None otherwise), and a sonic run never takes it, so its costumes & trace hold
def _oneup_face(oneup, sheet_is, frame, under_water):
    if oneup is None:
        return []

    def face(dry, wet):
        return costume(dry if dry == wet else dry + under_water * (wet - dry))

    groups = oneup['groups']

    def branch(index):
        tails, knuckles = groups[index]['costumes']
        pick = [when(V.s3k_char.eq(CHAR['tails']), [face(*tails)], else_=[face(*knuckles)])]
        if index == len(groups) - 1:
            return pick
        return [when(sheet_is(groups[index]['sheets']), pick, else_=branch(index + 1))]

    return when(all_(V.s3k_char > 0, sheet_is(oneup['sheets']), frame.eq(2)), branch(0))


# the draw table's row: its costume, facing & turn, then the stamp
def _costume_row(*, draw_tables, draw, c, wdy, place, cut, oneup):  # noqa: PLR0913
    ids, ids_of, palette = draw_tables['ids'], draw_tables['idsOf'], draw_tables['palette']
    row = V.obj_row

    def sheet():
        return V.obj_costume_sheet

    def frame():
        return V.obj_costume_frame

    def flash_row():
        return V.obj_costume_boss

    def sheet_is(sheet_ids):
        return any_(*(sheet().eq(id) for id in sheet_ids))

    # sonic 3 holds each ring frame & palette phase for eight ticks
    def clock():
        return floor(V.stage_ticks / 8) % 4

    # upside-down spikes & sideways-down springs turn all around; a build w/o either sheet leaves its test out. a zone
    # may add its own turn conditions (draw's turned) for rows whose art has no flipped frames, e.g. a y-flipped boss
    # only an upright spike frame (below 4) turns: a y-flipped sideways one keeps pointing its x-flip's way
    ball = starpost_ball(V.obj_row)
    ball_x, ball_y = draw_position(c, row, ball['x'], ball['y'])
    x, y = draw_position(c, row, get('x', row), get('y', row))
    turned = [
        *([all_(sheet_is(ids['spikes']), get('flip_y', row).eq(-1), get('frame', row) < 4)] if ids['spikes'] else []),
        *([all_(sheet_is(ids['spring']), any_(get('state', row).eq(2), get('state', row).eq(4)))]
          if ids['spring'] else []),
        *coalesce(_call(draw, 'turned', c=c, ids_of=ids_of, sheet_is=sheet_is, row=lambda: V.obj_row), []),
    ]
    # a palette set's twin sheet while its selector is on (engine/objects/draw.py)
    if palette is not None and js_truthy(palette.get('pair')):
        selector = V[palette['selector']]
        palette_swap = when(selector & sheet().eq(palette['pair'][0]), [V.obj_costume_sheet.set(palette['pair'][1])])
    elif palette is not None:
        selector = V[palette['selector']]
        palette_swap = when(selector > 0, [
            V.obj_costume_sheet.set(L.obj_sheet_twin[(selector - 1) * palette['sheets'] + sheet()]),
        ])
    else:
        palette_swap = []
    # sub_6AC48 & sub_6BBC4 leave the restore row in the palette from a boss's first hit on, so a hit boss draws its
    # post-hit costumes in slot 1 between flashes
    flashing = all_(~V.obj_boss_defeated, get('cooldown', flash_row()) > 0,
                    flicker(c['view'], get('cooldown', flash_row())).eq(0), ~V.opt_flash)
    boss_flash = [V.obj_costume_boss.set(L.obj_sheet_flash[sheet()]), when(flash_row() > 0, [
        when(V.obj_boss_hit, [V.obj_costume_effect.set(1)]) if draw_tables['hit'] else [],
        when(flashing, [V.obj_costume_effect.set(4)]),
    ])] if draw_tables['flash'] else []
    under_water = y < V.s3k_water_visual_y
    slot = L.obj_sheet_base[sheet()] + frame() * SLOTS_PER_FRAME + under_water + 2 * V.obj_costume_effect
    # a split sheet's row on the line (engine/objects/draw.py wet_cuts) stamps its rows on the line's other side again
    # from the other palette, as the source's h-int splits the sprite at the line: d is the pivot's whole rows over the
    # line, and the slot's cut set holds a part for each d it reaches (the sprite is already in place)
    can_cut = L.obj_sheet_cut[sheet()] > 0
    if cut and cut['acts']:
        can_cut = can_cut & any_(*(V.s3k_act.eq(act) for act in cut['acts']))
    wet_cut = [when(can_cut, [
        V.obj_cut_slot.set(L.obj_sheet_cut[sheet()] + frame() * SLOTS_PER_FRAME + under_water
                           + 2 * V.obj_costume_effect),
        V.obj_cut_d.set(math('ceiling', y - V.s3k_water_visual_y)),
        when(~(abs_(V.obj_cut_d) > L.obj_cut_reach[V.obj_cut_slot]), [
            costume(L.obj_cut_table[L.obj_cut_first[V.obj_cut_slot] + V.obj_cut_d]), stamp(),
        ]),
    ])] if cut else []
    # a touched post's ball ($200) stamps right after it, over the post & under sonic: its sheet's frame 2 in the post's
    # facing (no act places a flipped post; the source ball is never flipped); obj_screen_y holds its world y till the
    # place
    ball_slot = L.obj_sheet_base[sheet()] + 2 * SLOTS_PER_FRAME + (V.obj_screen_y < V.s3k_water_visual_y)
    starpost_ball_stamp = when(sheet_is(ids['checkpoint']), [when(ball['shown'], [
        V.obj_screen_x.set(ball_x - V.camera_x), V.obj_screen_y.set(ball_y),
        costume(L.obj_draw_table[ball_slot]),
        place(V.obj_screen_x, wdy(V.obj_screen_y - V.camera_y)), stamp(),
    ])]) if ids['checkpoint'] else []
    return [
        # a row draws from its build-time sheet & a projectile slot from its state's
        V.obj_costume_sheet.set(get('sheet', row)),
        when(sheet().eq(0), [V.obj_costume_sheet.set(L.obj_sheet_by_state[get('state', row) + 1])]),
        V.obj_costume_frame.set(get('frame', row)),
        # a layout ring runs the clock, but its sparkle (frames 4-7, _ring_sparkle) draws its own frame
        when(sheet_is(ids['clock']), [when(frame() < 4, [V.obj_costume_frame.set(clock())])]),
        palette_swap,
        # a frame outside the sheet draws its first frame, as the catalog clamp did
        when((frame() < 0) | (frame() > L.obj_sheet_max[sheet()]), [
            V.obj_costume_frame.set(L.obj_sheet_first[sheet()]),
        ]),
        # the effect slot: a cycling sheet's palette phase, or 4 for a boss hit flash, which sub_49A06 draws by
        # whitening palette line 2 on even ticks of the $20 hit cooldown (the zone's flashName picks the frames that
        # flash); the reduce-flashing option draws every boss hit unflashed
        V.obj_costume_effect.set(L.obj_sheet_cycle[sheet()] * clock() if draw_tables['cycle'] else 0),
        boss_flash,
        costume(L.obj_draw_table[slot]),
        _oneup_face(oneup, sheet_is, frame(), under_water),
        block('motion_setrotationstyle', {}, {'STYLE': 'left-right'}),
        block('motion_pointindirection', {'DIRECTION': 90 * get('flip', row)}),
        when(any_(*turned), [
            block('motion_setrotationstyle', {}, {'STYLE': 'all around'}),
            block('motion_pointindirection', {'DIRECTION': -90}),
        ]) if turned else [],
        V.obj_screen_x.set(x - V.camera_x), V.obj_screen_y.set(wdy(y - V.camera_y)),
        place(V.obj_screen_x, V.obj_screen_y), stamp(),
        wet_cut,
        starpost_ball_stamp,
    ]
