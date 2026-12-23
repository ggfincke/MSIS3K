# zones/icecap/objects/ride_children.py
# place and animate ice deck contacts, chain links and impact children

from engine.core.tables import read_table
from engine.core.blocks import V, floor, repeat, when
from engine.objects.rows import all_, get, put
from engine.player.physics import GROUND_GRACE_TICKS

BODY = 'swinging-platform'
DECK = 'swing-deck-contact'
TIP = 'swing-tip-contact'
CHAIN = 'swing-chain'
PATH = 'path-platform'
START_CHILD = 'path-start-child'
IMPACT = 'path-impact'
RADIUS = 128
OFFSETS = read_table('zones/icecap/assets/tables/objects-ride_children.json', 'OFFSETS', tuple, 6)
VELOCITIES = read_table('zones/icecap/assets/tables/objects-ride_children.json', 'VELOCITIES', tuple, 6)
DETACHED, GONE = 1, 2


def draw_pass(c):
    return (c['rowIs'](CHAIN, index=V.obj_row) + 3 * c['rowIs'](BODY, index=V.obj_row)
            + 2 * c['rowIs'](IMPACT, index=V.obj_row))


def _child(row, kind, parent, dx, dy, **fields):
    x, y = row['x'] + dx, row['y'] + dy
    return {**row, 'kind': kind, 'parent': parent, 'source': -1, 'subtype': 0,
            'x': x, 'origin_x': x, 'y': y, 'origin_y': y, **fields}


def append_rows(row, rows):
    parent = len(rows)
    if row['kind'] == BODY:
        rows.extend([
            _child(row, DECK, parent, 0, -8, width=32, visible=0),
            _child(row, TIP, parent, 28 * row['flip'], 8 * row['flip_y'], width=4, visible=0),
            *(_child(row, CHAIN, parent, 0, RADIUS - 16 * index, subtype=index, width=8) for index in range(8)),
        ])
    if row['kind'] == PATH and row['subtype'] == 0:
        rows.append(_child(row, START_CHILD, parent, -16, -16))
    if row['kind'] == PATH and row['subtype'] == 2:
        rows.extend(_child(row, IMPACT, parent, dx, dy, subtype=index, visible=0)
                    for index, (dx, dy) in enumerate(OFFSETS))
        spring_x, spring_y = read_table('zones/icecap/assets/tables/objects-ride_children.json', 'SPRING_AT', tuple, 2)
        rows.append(_child(row, 'spring', parent, spring_x - row['x'], spring_y - row['y'],
                           visible=0, active=0, width=16, top=8, range=16))


def swing_contact(tip=False):
    parent = get('parent')
    body_y = 0 - floor(0 - get('y', parent))
    return [
        put('x', floor(get('x', parent)) + (28 * get('flip', parent) if tip else 0)),
        put('y', body_y + (8 * get('flip_y', parent) if tip else -8)),
    ]


def step_onto_swing(c):
    row = V.obj_platform_row
    parent = get('parent', row)
    facing = get('flip', row)
    distance = (get('x', row) - V.player_x) * facing
    depth = V.obj_platform_top - (V.player_y - V.collision_radius)
    # the snowy lip can put grounded feet a pixel below the idle deck before the rider reaches its landing span
    # full ground grace distinguishes a run from an airborne side impact that touched terrain during this tick
    return when(c['rowIs'](DECK, index=row), [when(all_(
        get('state', parent).eq(0), V.grounded, V.coyote_ticks.eq(GROUND_GRACE_TICKS),
        V.obj_standing.eq(0), V.vx * facing > 0,
        distance > 0, distance < get('width', row) + V.collision_radius,
        depth > 0, depth < 4,
    ), [V.player_y.set(V.obj_platform_top + V.collision_radius)])])


def swing_chain(released):
    parent = get('parent')
    index = get('subtype')
    pivot_x, pivot_y = get('home_x', parent), get('home_y', parent) + RADIUS
    body_y = 0 - floor(0 - get('y', parent))
    intact = [
        put('x', pivot_x + floor((floor(get('x', parent)) - pivot_x) * index / 8)),
        put('y', pivot_y - floor((pivot_y - body_y) * index / 8)),
    ]
    # the pivot fragment starts at the fourth link when the anchor disappears
    speed = (index + 1) / 2
    return [
        when(get('state').eq(0), [
            when(get('state', parent) < released, intact, else_=[
                when(index.eq(0), [put('x', get('x', V.obj_i + 4)), put('y', get('y', V.obj_i + 4))]),
                put('vx', speed * get('flip', parent)), put('vy', speed),
                put('state', DETACHED), put('timer', 96),
            ]),
        ], else_=[when(get('state').eq(DETACHED), [
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            put('vy', get('vy') - 56 / 256), put('timer', get('timer') - 1),
            when(get('timer').eq(0), [put('state', GONE), put('visible', 0)]),
        ])]),
    ]


def path_start_child():
    return [
        when(get('state').eq(0), [
            when(get('state', get('parent')) > 0, [put('state', DETACHED), put('timer', 60)]),
        ], else_=[when(get('state').eq(DETACHED), [
            put('y', get('y') + get('vy')), put('vy', get('vy') - 56 / 256),
            put('timer', get('timer') - 1),
            when(get('timer').eq(0), [put('visible', 0), put('state', GONE)]),
        ])]),
    ]


def place_path_debris():
    child = V.icz_path_impact_row
    return [
        child.set(V.obj_i + 1),
        repeat(len(OFFSETS), [
            put('x', get('x') + get('home_x', child) - get('home_x'), child),
            put('y', get('y') + get('home_y', child) - get('home_y'), child),
            child.change(1),
        ]),
    ]


def path_impact(impact_state):
    index, parent = get('subtype'), get('parent')
    return [
        when(get('state').eq(0), [
            when(get('state', parent).eq(impact_state), [
                *(when(index.eq(i), [put('vx', vx), put('vy', vy)]) for i, (vx, vy) in enumerate(VELOCITIES)),
                put('visible', 1), put('state', DETACHED), put('timer', 12),
            ]),
        ], else_=[when(get('state').eq(DETACHED), [
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('timer', get('timer') - 1),
            when(get('timer').eq(0), [put('visible', 0), put('state', GONE)], else_=[
                put('frame', floor((12 - get('timer')) / 3)),
            ]),
        ])]),
    ]
