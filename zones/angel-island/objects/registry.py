# zones/angel-island/objects/registry.py
# angel island's object descriptor: the engine kinds, the families joined in one order, pools & the native draw

from engine.core.tables import read_table
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from engine.core.acts import act_names
from engine.core.js_compat import js_entries, js_truthy
from engine.objects.runtime import create_objects, join_families
from zones.angel_island.bosses import fire_breath
from zones.angel_island.events import act1_story, act2_events, act2_ship, opening
from zones.angel_island.bosses import act2_boss
from zones.angel_island.objects import badniks
from zones.angel_island.objects import traversal_a, traversal_b
from zones.angel_island.objects.common import PIECE_ROW, piece_declarations, piece_reset, piece_tick, rows_of
from zones.angel_island.objects.machinery import create_aiz_machinery
from zones.angel_island.manifest import manifest
from zones.angel_island.objects.native_draw import effect_high, giant_ring_art, native_passes, native_stamp, projectile_high

if TYPE_CHECKING:
    from zones.angel_island.objects.native_draw import NativeDrawPolicy


# what each family module (kinds/*.py & boss.py) exports
class FamilyModule(Protocol):
    # the source object ids it owns
    owns: list[int]
    # its partial object descriptor (engine/objects/runtime.py join_families' fields)
    family: dict
    # its part of NativeDrawPolicy, w/ flipped one rule rather than a list
    draw: dict
    # (o, act) -> the reason a placement gets no row, or None
    exclude: Callable[..., str | None]
    # {'names': [...]}: the carried poses its carriers hold sonic in (engine/presentation/stage.py object_pose_branch)
    player_poses: dict[str, list[str]]


# the fire breath (boss.py) follows the act 1 story, whose encounter moves before its pieces, then the opening & act
# 2's ending in its steps: bombership, end boss, then act2_events (capsule, knuckles & button) so the capsule spawns
# in the end boss's tick
# * every field joins the families in this order (engine/objects/runtime.py join_families), so a family landing never moves
# another's blocks
FAMILIES: list[FamilyModule] = [traversal_a, traversal_b, badniks, act1_story, fire_breath, opening, act2_ship,
                                act2_boss, act2_events]
# the engine kinds by original id (Object pointers - SK Set 1); rings come from rings.json, and the giant rings
# (Obj_SSEntryRing) draw on the engine's giant ring sprite
ENGINE_IDS = {0x01: 'monitor', 0x02: 'path', 0x07: 'spring', 0x08: 'spikes', 0x28: 'invisible-block',
              0x34: 'checkpoint', 0x85: 'special-ring'}
# * frozen: the pool rows after the projectile & scattered-ring slots, each owned by one family;
# a size change shifts every act 2 row, & the engine's animal pool (engine/objects/animals.py) follows them
POOL_LAYOUT = [('aiz-piece', 48), ('aiz-log', 8), ('aiz-log-splash', 8)]
# act 2's tail rows, appended in order so none shifts an earlier row: the fire breath (boss.py; AIZ2_SonicResize2
# spawns it, waiting unseen), the opening's story rows (kinds/opening.py, run by act 1 on its own
# clock), then the rows of kinds/act2_ship.py, act2_boss.py & act2_events.py
TAIL_LAYOUT = [
    {'kind': fire_breath.FIGHT_KIND,
     **read_table('zones/angel-island/assets/tables/objects-registry.json', 'FIRE_BREATH_ROW', dict, 13)},
    *opening.OPENING_ROWS, *act2_ship.SHIP_ROWS, *act2_boss.BOSS_ROWS, *act2_events.ENDING_ROWS,
]


# a draw policy field only one family may set
def _one(field):
    found = [m.draw[field] for m in FAMILIES if js_truthy(m.draw.get(field))]
    if len(found) > 1:
        raise ValueError('Angel Island draw policy ' + field + ' has two families')
    return found[0] if found else None


# the families' fields merged in FAMILIES order (Object.assign: a later family's key wins in the first one's place)
def _merged(field):
    merged = {}
    for m in FAMILIES:
        merged.update(m.draw.get(field) or {})
    return merged


# merged per pool kind, so two families describing states of one pool keep both; a state two families name throws
def _state_kinds():
    merged = {}
    for m in FAMILIES:
        for pool, states in js_entries(m.draw.get('stateKinds') or {}):
            for state, kind in js_entries(states):
                if js_truthy(merged.get(pool, {}).get(state)):
                    raise ValueError('Angel Island pool ' + pool + ' state ' + str(state) + ' has two kinds')
                merged.setdefault(pool, {})[state] = kind
    return merged


# the native draw policy (native_draw.py native_stamp) the families' draw fields join into
def _draw_policy() -> NativeDrawPolicy:
    return {
        'drawAlias': _merged('drawAlias'),
        'stateKinds': _state_kinds(),
        'flipped': [m.draw['flipped'] for m in FAMILIES if js_truthy(m.draw.get('flipped'))],
        'priority': _merged('priority'),
        'high': _merged('high'),
        # the line 2 palette kinds & states and the part stamps, each one family's (boss.py)
        'palette': _one('palette'), 'parts': _one('parts'),
    }


# a fresh pool row per slot, each its own dict
def _pools(c=None):
    return [{'kind': kind, **PIECE_ROW} for kind, count in POOL_LAYOUT for _ in range(count)]


def _tail_rows(c=None):
    return [{**row} for row in TAIL_LAYOUT]


# the pool rows the families read by number (0 where the build has none)
def _setup(c):
    def of(kind):
        return rows_of({'rows': c['rows']}, kind)

    def first(kind):
        found = of(kind)
        return found[0] if found else 0

    return {'firstPiece': first('aiz-piece'), 'pieceCount': len(of('aiz-piece')), 'firstLog': first('aiz-log'),
            'firstSplash': first('aiz-log-splash')}


def _check_family_kinds():
    owned = set(ENGINE_IDS)
    for module in FAMILIES:
        kinds = module.family.get('kinds') or {}
        for key in kinds:
            if int(key) not in module.owns:
                raise ValueError(f'An Angel Island family has a kind for id ${int(key):x} it does not own')
        for object_id in module.owns:
            if object_id in owned:
                raise ValueError(f'Angel Island object id ${object_id:x} has two owners')
            if not js_truthy(kinds.get(object_id)):
                raise ValueError(f'Angel Island object id ${object_id:x} is owned but has no kind')
            owned.add(object_id)


# builds angel island's objects on engine/objects/runtime.py, joining the family modules (kinds/*.py & boss.py) per field in
# FAMILIES order; every owned id must declare a kind. drawing goes through native_draw.py's stamp field; decoded holds
# each act's placements & collision, pin is rows.pin.json's
def create_aiz_objects(*, view, acts, catalog, decoded, pin=None):
    placements = {act: decoded[act_names(act)['key']]['placements'] for act in acts}
    _check_family_kinds()

    # the families' c: engine/objects/runtime.py's w/ the zone's catalog & decoded acts
    def of_zone(c):
        return {**c, 'catalog': catalog, 'decoded': decoded}

    joined = join_families([m.family for m in FAMILIES], kinds=ENGINE_IDS, context=of_zone)
    concat, fragments = joined['concat'], joined['fragments']
    kinds = joined['kinds']
    excluded = []
    # every kind w/ machinery motion in one list, whose lookup gates the whole motion, so no family test runs on rings or
    # other kinds
    motion = joined['motionGate']('aiz_motion_kinds')

    # * every placed id has a kind; an id nobody owns is an error, not an unsupported row
    def kind_of(o, act, state=None):
        # every family's exclude runs, as the js maps them all before it finds the first reason
        reasons = [m.exclude(o, act) for m in FAMILIES]
        reason = next((r for r in reasons if js_truthy(r)), None)
        if reason is not None:
            excluded.append({'act': act, 'index': o['index'], 'id': o['id'], 'reason': reason})
            return None
        if js_truthy(kinds.get(o['id'])):
            return kinds[o['id']]
        raise ValueError('Angel Island object id $' + format(o['id'], 'x') + ' has no kind and no owning family')

    def init_row(row, o, act, **row_context):
        # the three square stops under the hollow tree poke through the inside of the loop.
        # keep their solid cores clear of the curved tile surface so a spring launch keeps its speed
        if act == 1 and row['kind'] == 'invisible-block' and (o['x'], o['y']) in read_table(
            'zones/angel-island/assets/tables/objects-registry.json', 'HOLLOW_TREE_STOPS', tuple, 3
        ):
            row['width'] = row['top'] = 8
        joined['initRow'](row, o, act, **row_context)

    def declarations_after_springs(c):
        return [motion['declaration'](c), *piece_declarations(), *concat('declarationsAfterSprings')(c)]

    zone = {
        'kinds': kinds,
        'kindOf': kind_of,
        **joined['sets'],
        'initRow': init_row,
        'childRows': joined['childRows'],
        'pools': _pools,
        'tailRows': _tail_rows,
        # the badniks' Obj_Animal & Obj_EnemyScore on the engine's pool
        'animals': badniks.animals,
        'reach': joined['reach'],
        'retained': joined['retained'],
        'setup': _setup,
        'metadata': lambda c=None: {'parked': {}, 'excluded': excluded, 'parkedIds': []},
        'declarationsAfterSprings': declarations_after_springs,
        'machinery': lambda c: create_aiz_machinery(of_zone(c)),
        # the fire breath's reset, motion, explosions, pieces & contacts, w/ act 1's encounter
        'boss': lambda c: fire_breath.create_aiz_boss(of_zone(c), encounter=act1_story.encounter),
        # the engine's checkpoint blink & spring compress (its default machinery motion) before the families'
        'machineryMotion': motion['machineryMotion'],
        'homeResets': concat('homeResets'),
        **fragments,
        # the families' piece-state animations, then the pool's one motion (kinds/common.py piece_tick), so a piece
        # revealed this tick also moves this tick, as the source's single routine does
        'afterWindow': lambda c: [*fragments['afterWindow'](c), piece_tick(c)],
        # a new run empties the pool before the families' own resets
        'resetTail': lambda c: [*piece_reset(), *fragments['resetTail'](c)],
        # an explosion or ring sparkle keeps its spawner's priority bit, any other effect or shot is low (native_draw.py)
        'spawnEffectHead': lambda c: [*effect_high(), *fragments['spawnEffectHead'](c)],
        'spawnProjectile': lambda c: [*projectile_high(), *fragments['spawnProjectile'](c)],
        'stamp': native_stamp(catalog=catalog, acts=acts, policy=_draw_policy()),
        # the low-front, high & front native passes, in the high terrain band & after the player group (native_draw.py)
        'drawPasses': native_passes,
    }
    return create_objects(zone=zone, manifest=manifest, view=view, acts=acts, placements=placements,
                          assets=giant_ring_art(catalog), pin=pin)
