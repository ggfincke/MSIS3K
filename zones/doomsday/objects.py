# zones/doomsday/objects.py
# stream row 24, replenish its repeat section and split large asteroids into smaller hazards

from engine.core.blocks import V, call, procedure, when
from engine.core.tables import read_table
from engine.objects.rows import get, put
from engine.objects.runtime import create_objects
from engine.session.progress import route_allowed
from zones.doomsday import encounter, field, game, shots
from zones.doomsday.manifest import manifest

KINDS = {182: 'missile-ship', 183: 'asteroid', 184: 'missile'}
DRIFT = read_table('zones/doomsday/assets/tables/chase.json', 'DRIFT', tuple, 6)
ROCK_BOXES = read_table('zones/doomsday/assets/tables/chase.json', 'ROCK_BOXES', tuple, 3)


def _init(row, placement, act, **context):
    if row['kind'] == 'asteroid':
        size, drift = divmod(row['subtype'], 16)
        width, top = ROCK_BOXES[size]
        row.update(width=width, top=top, frame=38 + size, range=DRIFT[drift] / 256)
    if row['kind'] == 'missile':
        row.update(width=36, top=24, frame=14, range=-2)


def _pools(c):
    return [
        {'kind': kind, 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'source': -7,
         'range': i, 'width': 32 if kind == 'fragment' else 16, 'top': 32 if kind == 'fragment' else 16,
         'frame': frame}
        for kind, amount, frame in [('fragment', field.FRAGMENTS, 39), *shots.POOLS]
        for i in range(amount)
    ]


def _motion(c):
    return [
        field.motion(c),
        when(c['rowIs']('missile-ship') & V.obj_boss_phase.eq(1) & (V.obj_i < field.FRONT), encounter.arrive()),
    ]


def _contact(c):
    # the field walk handles rocks and missiles. it reads a cleared visible as a rocket that hit sonic
    return [
        *shots.contact(c['is']), when(c['is']('barrage') & get('active').eq(0), [put('visible', 0)]),
    ]


def _procedures(c):
    first = c['firstScatteredRing'] + 32
    weapons = first + field.FRAGMENTS
    return [
        *field.procedures(first),
        procedure('ddz_wrap', field.wrap(c, first), label='repeat the last stretch',
                  comment='Move the chase back 8192 pixels. Restore the ring and rock formations behind the ship.'),
        *shots.procedures(weapons, interpolated=c['view']['interpolated']),
    ]


def _retry(c):
    # no star posts. reload the whole field after physics_reset without spending a second entry token
    earned = V.s3k_ddz_active.eq(1) & route_allowed(manifest['id'], V.s3k_character, V.s3k_emeralds)
    return [when(earned, [call('objects_reset')], else_=[call('s3k_return_title')])]


def create_ddz_objects(*, view, acts, catalog, decoded, pin):
    aliases = {kind: 'ddz' for kind in ['asteroid', 'missile', 'fragment', *(pool[0] for pool in shots.POOLS)]}
    zone = {
        'kinds': KINDS, 'invisible': ['missile-ship'], 'initRow': _init, 'pools': _pools,
        'rowEach': lambda c: [when(V.ddz_flight & V.s3k_dead.eq(0), _motion(c))],
        'afterWindow': field.after_window, 'machineryContact': _contact, 'afterContacts': lambda c: [call('ddz_field')],
        'proceduresAfterContacts': _procedures,
        'declarationsAfterSprings': lambda c: [
            encounter.swing_table(), *shots.declarations(c), *field.declarations(),
        ],
        'behavior': dict.fromkeys(KINDS.values(), 's3k_object_row'),
        'resetTail': lambda c: [game.launch(c), shots.reset(), field.reset()],
        'respawnTail': _retry,
        'draw': {'drawAlias': aliases}, 'drawPasses': shots.draw_passes,
    }
    return create_objects(
        zone=zone, manifest=manifest, view=view, acts=acts, placements={1: decoded['act1']['placements']},
        assets=[a for a in catalog['objects'] if a['kind'] not in ('ending', 'hull', 'master-emerald')],
        pin=pin, oneup=(catalog.get('polish') or {}).get('oneUp'),
    )
