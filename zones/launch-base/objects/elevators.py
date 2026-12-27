# zones/launch-base/objects/elevators.py
# rotate and carry riders on launch base's cup lifts and one-way tube elevators

from engine.core.tables import read_table
from engine.core.blocks import L, V, broadcast, call, floor, held, list_, procedure, repeat, replace, scalar, when
from engine.player.assist import CARRY
from engine.player.characters import CHAR, MODE, P2, characters_live
from engine.objects.kinds import default_carrier
from engine.objects.rows import abs_, all_, any_, get, put
from engine.player.physics import carried_tick, knockback
from zones.launch_base.world.rider_layers import cup_layers
from zones.launch_base.world.sine import read_sine

CUP, ARM, BASE, POLE = 'cup-elevator', 'cup-arm', 'cup-base', 'cup-pole'
TUBE, INTERIOR = 'tube-elevator', 'tube-interior'
KINDS = {16: TUBE, 24: CUP, 25: POLE}
OWNER = 'lbz_elevator_rider'
SINE = 'lbz_elevator_sine'
# each parent's range indexes its own small set of working columns, including separate reboarding times
FIELDS = ('angle', 'speed', 'distance', 'axis', 'segment', 'bob', 'rest_y', 'far', 'p1_ready', 'p2_ready')
# source action offsets from LBZCupElevator_Action_Index and LBZTubeElevator_Index
UP_WAIT, UP, TOP, DOWN_WAIT, DOWN, BOTTOM, SPIN_UP, FLING1, FLING2, SPIN_DOWN, FLING3, FLICKER = range(0, 24, 2)
BOARD, START, TRAVEL, SLOW, EXIT, CLOSE, SHUT = range(0, 14, 2)
# AutoTunnel_Data: all forward routes reachable from the three placed active tubes, including tails' override

PATHS = read_table('zones/launch-base/assets/tables/objects-elevators.json', 'PATHS', dict, 4)


def _field(name, row=None):
    return L['lbz_elevator_' + name][get('range', row)]


def _set(name, value, row=None):
    return replace('lbz_elevator_' + name, get('range', row), value)


def _init(row, placement, act, *, rows, **_):
    kind = row['kind']
    if kind not in KINDS.values():
        return
    subtype = placement['subtype']
    if kind == POLE:
        row.update(width=8, top=96 if subtype & 63 else 48, frame=int(bool(subtype & 63)))
    if kind not in (CUP, TUBE):
        return
    row['range'] = 1 + sum(prior['kind'] in (CUP, TUBE) for prior in rows)
    if kind == CUP:
        row.update(x=row['origin_x'] - 64 * row['flip'], width=32, top=16,
                   state=DOWN_WAIT if subtype & 0x30 else UP_WAIT)
    else:
        if not subtype & 0x40 and subtype not in (16, 17, 18):
            raise ValueError(f'unknown active tube path in act {act}: {subtype:#x}')
        row.update(width=24, top=48 if subtype & 0x40 else -24,
                   frame=0 if subtype & 0x40 else 2, state=SHUT if subtype & 0x40 else BOARD)


def _children(row, placement, act, *, rows, **_):
    if row['kind'] == CUP:
        parts = [(ARM, row['origin_x'] - 24 * row['flip']), (BASE, row['origin_x'])]
    elif row['kind'] == TUBE and row['state'] == BOARD:
        parts = [(INTERIOR, row['x'] - 8)]
    else:
        return
    parent = len(rows)
    for kind, x in parts:
        rows.append({**row, 'kind': kind, 'parent': parent, 'source': -1, 'x': x,
                     'flip': 1, 'frame': 0, 'state': 0})


def _home(c):
    row_is = c['rowIs']
    angle = 128 * get('home_flip').eq(1)
    distance = 96 * (get('subtype') % 16) * get('home_state').eq(DOWN_WAIT)
    return [
        when(row_is(CUP, TUBE), [
            *(_set(key, 0) for key in FIELDS), put('visible', 1), put('is_platform', 1),
            _set('rest_y', get('home_y')), _set('axis', get('origin_x')),
            _set('p1_ready', -1), _set('p2_ready', -1),
            when(row_is(CUP), [_set('angle', angle), _set('distance', distance),
                               *cup_layers(V.obj_i, angle, 0)], else_=[
                _set('angle', 256 * get('home_frame')), put('top', -24 + 72 * get('home_state').eq(SHUT)),
            ]),
        ]),
        when(row_is(ARM, BASE, POLE, INTERIOR), [put('visible', 1)]),
        when(all_(row_is(CUP, POLE, ARM, BASE), (floor(get('subtype') / 64) % 2).eq(1),
                  V.s3k_character.eq(MODE['knuckles'])), [put('active', 0), put('visible', 0)])
        if characters_live(c['view']) else [],
    ]


def _occupied(c, *, standing=False):
    key = 'obj_standing' if standing else OWNER
    here = V[key].eq(V.obj_i)
    if characters_live(c['view']):
        here = here | (V.s3k_sidekick.eq(1) & P2[key].eq(V.obj_i))
    return here


def _cup_vertical(up):
    state, distance = get('state'), _field('distance')
    limit = (get('subtype') % 16) * 96
    base_angle = 128 * get('home_flip').eq(1)
    descending_start = get('home_state').eq(DOWN_WAIT)
    phase = base_angle + 128 * descending_start * (get('subtype') % 2)
    sign = 1 if up else -1
    return when(distance.eq(limit if up else 0), [
        when(get('subtype') > 127, [
            put('state', SPIN_UP if up else SPIN_DOWN),
            # loc_26C08 enters Spin1 even for a down-trip's first spin tick
            _set('speed', 0x610), _set('angle', (_field('angle') + 6) % 256), *_cup_depth(),
        ], else_=[put('state', state + 2), _set('far', 0)]),
    ], else_=[
        _set('distance', distance + sign * 4),
        _set('angle', (floor(distance * 0x155 / 256) + phase) % 256),
        put('y', get('home_y') - limit * descending_start + distance), *_cup_depth(),
    ])


def _cup_depth():
    far = _field('angle') < 128
    return [when(~_field('far').eq(1 * far), [broadcast('sfx_hoverpad')]), _set('far', 1 * far)]


def _spin_cup(down):
    angle, speed = _field('angle'), _field('speed')
    flipped = get('home_flip').eq(-1)
    offset = 0xB0 if down else 0x40 + flipped * 0x80
    return when(speed.eq(0x1000) & (((angle + offset) % 256) > 0xEF), [
        _set('angle', 0x40 if down else 0xC0 - flipped * 0x80),
        put('state', FLING3 if down else FLING1 + 2 * flipped),
        put('visible', 0, V.obj_i + 1),
    ], else_=[
        when(speed < 0x1000, [_set('speed', speed + 0x10)]),
        _set('angle', (angle + (-1 if down else 1) * floor(speed / 256)) % 256), *_cup_depth(),
    ])


def _fling_cup(stop_x, step, recoil):
    axis = _field('axis')
    arrived = ~(axis < stop_x) if step > 0 else ~(axis > stop_x)
    return when(arrived, [
        _set('axis', stop_x), put('state', FLICKER), put('vx', recoil),
        broadcast('sfx_lbz_elevator_break'),
    ], else_=[_set('axis', axis + step)])


def _cup_motion(c):
    # dispatch on the entry state so a transition does not run the next tick's routine early
    state, angle = V.lbz_elevator_action, _field('angle')
    cos = L[SINE][angle + 65]
    occupied = _occupied(c)
    turn = (angle > 31) & (angle < 96)
    return [
        state.set(get('state')),
        when(state.eq(UP_WAIT) | state.eq(DOWN_WAIT), [when(occupied, [put('state', state + 2)])]),
        when(state.eq(UP), [_cup_vertical(True)]), when(state.eq(DOWN), [_cup_vertical(False)]),
        when(state.eq(TOP) & ~occupied, [put('state', DOWN_WAIT)]),
        when(state.eq(BOTTOM) & ~occupied, [put('state', UP_WAIT)]),
        when(state.eq(SPIN_UP), [_spin_cup(False)]), when(state.eq(SPIN_DOWN), [_spin_cup(True)]),
        when(state.eq(FLING1), [_fling_cup(0x16C0, 16, -2)]),
        when(state.eq(FLING2), [_fling_cup(0x2AE0, -16, 2)]),
        when(state.eq(FLING3), [_fling_cup(0x2B20, 16, -2)]),
        when(state.eq(FLICKER), [
            put('x', get('x') + get('vx')), put('visible', (V.stage_ticks + 1) % 2),
            when(abs_(get('x') - V.camera_x) > c['view']['halfWidth'] + 32, [put('active', 0)]),
        ], else_=[
            put('x', _field('axis') + floor(cos / 4)),
            put('x', get('origin_x') + floor(3 * cos / 32), V.obj_i + 1),
            put('flip', 1 - 2 * (((angle - 64) % 256) > 127), V.obj_i + 1),
            put('y', get('y'), V.obj_i + 1), put('y', get('y'), V.obj_i + 2),
        ]),
        put('is_platform', 1 * (~turn & (get('state') < FLICKER))),
        *cup_layers(V.obj_i, angle, _field('far')),
    ]


def _route_columns():
    # AutoTunnel_CalcSpeed truncates the signed minor-axis 8.8 velocity and uses the high timer byte
    cols = {key: [] for key in ('x', 'y', 'dx', 'dy', 'ticks')}
    starts = {}
    for key, points in PATHS.items():
        starts[key] = len(cols['x']) + 1
        for i, (x, y) in enumerate(points):
            dx = dy = timer = 0
            if i + 1 < len(points):
                dx, dy = points[i + 1][0] - x, y - points[i + 1][1]
                timer = max(abs(dx), abs(dy)) * 16
                dx, dy = int(dx * 65536 / timer) / 256, int(dy * 65536 / timer) / 256
            for name, value in zip(cols, (x, -y, dx, dy, max(1, timer >> 8) if timer else 0), strict=True):
                cols[name].append(value)
    return starts, cols


STARTS, ROUTE = _route_columns()


def _route(name):
    return L['lbz_tube_path_' + name][_field('segment')]


def _start_route(c):
    subtype = get('subtype')
    return [
        _set('segment', STARTS[16]),
        when(subtype.eq(17), [_set('segment', STARTS[17])]),
        when(subtype.eq(18), [_set('segment', STARTS[18])]),
        when(subtype.eq(16) & V.s3k_character.eq(MODE['tails']), [_set('segment', STARTS[0])])
        if characters_live(c['view']) else [],
        put('x', _route('x')), put('y', _route('y')), put('timer', _route('ticks')),
        _set('bob', 0), put('state', TRAVEL),
    ]


def _travel():
    return [
        put('timer', get('timer') - 1),
        when(get('timer') > 0, [
            put('x', get('x') + _route('dx')), put('y', get('y') + _route('dy')),
        ], else_=[
            _set('segment', _field('segment') + 1),
            # move.w replaces each integer coordinate and preserves its native subpixel fraction
            put('x', _route('x') + get('x') % 1), put('y', _route('y') - (0 - get('y')) % 1),
            put('timer', _route('ticks')),
            when(get('timer').eq(0), [
                put('state', SLOW), _set('rest_y', get('y')), _set('bob', 0),
            ]),
        ]),
    ]


def _bob(spinning=False):
    angle = _field('bob')
    increment = _set('bob', (angle + 2) % 256)
    wave = L[SINE][angle + 1]
    if spinning:
        return [put('y', _field('rest_y') + floor(wave / 64)), increment]
    return [
        increment, when((angle > 0xAF) & (angle < 0xD0), [_set('bob', angle + 32)]),
        put('y', _field('rest_y') + floor((wave - wave.eq(256)) / 64)),
    ]


def _rotate_tube():
    angle = _field('angle')
    return [_set('angle', (angle - _field('speed')) % 0xC00), put('frame', floor(angle / 256) % 6)]


def _tube_motion(c):
    action = V.lbz_elevator_action
    speed = _field('speed')
    leading = V[OWNER].eq(V.obj_i)
    ridden = _occupied(c) | _occupied(c, standing=True)
    # byte_29E1C: the interior's x offset, the last frame before it sits right & the two frames it sits left
    shift, right, left, side = read_table('zones/launch-base/assets/tables/objects-elevators.json', 'TUBE_SHIFT', tuple, 4)
    return [
        action.set(get('state')),
        when(action.eq(BOARD), [
            when(leading, [put('state', START), action.set(START), broadcast('sfx_lbz_tube_spin')], else_=_bob()),
        ]),
        when(action.eq(START), [
            *_rotate_tube(),
            when(speed < 0x180, [_set('speed', speed + 2)], else_=_start_route(c)),
            *_bob(spinning=True),
        ]),
        when(action.eq(TRAVEL), [*_rotate_tube(), *_travel()]),
        when(action.eq(SLOW), [
            *_rotate_tube(),
            when(speed.eq(8), [when(get('frame').eq(2), [put('state', EXIT)])], else_=[_set('speed', speed - 4)]),
        ]),
        when(action.eq(SLOW) | action.eq(EXIT), [
            *_bob(), when(~ridden, [put('state', get('state') + 2), put('timer', 0)]),
        ]),
        when(action.eq(CLOSE), [
            when(get('timer').eq(0), [
                put('timer', 15), put('frame', (get('frame') + 1) % 6),
                when(get('frame').eq(0), [put('state', SHUT)]),
            ], else_=[put('timer', get('timer') - 1)]),
        ]),
        when(action.eq(CLOSE) | action.eq(SHUT), _bob()),
        put('is_platform', 1 * ~get('state').eq(TRAVEL)),
        put('top', -24 + 72 * (get('state').eq(START) | (get('state') > EXIT))),
        when(get('home_state').eq(SHUT), [
            when((V[OWNER] > 0) & c['rowIs'](TUBE, index=V[OWNER]), [put('active', 0), put('visible', 0)]),
        ], else_=[
            put('x', get('x') + shift * ((get('frame') > right) - (get('frame').eq(left) | get('frame').eq(side))),
                V.obj_i + 1),
            put('y', get('y'), V.obj_i + 1),
        ]),
    ]



def _cup_ready():
    x = floor(V.player_x) - floor(get('x'))
    state = get('state')
    return all_(V.obj_standing.eq(V.obj_i), get('is_platform').eq(1), state < FLICKER,
                any_(state.eq(UP), state.eq(DOWN), state > BOTTOM, ~(x < -8) & (x < 8)))


def _source_radius(c):
    return 19 - 4 * V.s3k_char.eq(CHAR['tails']) if characters_live(c['view']) else 19


def _tube_ready(c):
    x = floor(V.player_x) - floor(get('x')) + 3 + 10 * get('home_flip').eq(-1)
    native_dy = floor(0 - V.player_y) - floor(0 - get('y')) - _source_radius(c) + V.collision_radius
    inside = all_(~(x < 0), x < 16, ~(native_dy < -32), native_dy < 32, V.grounded)
    if characters_live(c['view']):
        inside = inside | all_(V.s3k_p2_pass, V.obj_standing.eq(V.obj_i), V.s3k_p1_lbz_elevator_rider.eq(V.obj_i))
    return (get('state') < EXIT) & inside


def _ready_at(c):
    if characters_live(c['view']):
        return (V.s3k_p2_pass & (V.stage_ticks > _field('p2_ready'))) | (
            ~V.s3k_p2_pass & (V.stage_ticks > _field('p1_ready')))
    return V.stage_ticks > _field('p1_ready')


def _anchor(c, row, tube):
    offset = -24 + V.collision_radius if tube else 16 - _source_radius(c) + V.collision_radius
    return [
        V.player_x.set(floor(get('x', row))), V.player_y.set(0 - floor(0 - get('y', row)) + offset),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
    ]


def _contact(c):
    free = all_(V[OWNER].eq(0), ~V.obj_controlled, ~V.obj_boss_controlled, ~V.hurt_active,
                V.s3k_transition_lock.eq(0), V.s3k_player_hold.eq(0))
    def board(tube):
        return [V[OWNER].set(V.obj_i), V.obj_controlled.set(1), call('s3k_cancel_air_moves'),
                V.grounded.set(1), V.obj_standing.set(V.obj_i), *_anchor(c, V.obj_i, tube)]

    return [
        c['onKind'](CUP, [when(all_(free, _cup_ready(), _ready_at(c)), board(False))]),
        c['onKind'](TUBE, [when(free & _tube_ready(c), board(True))]),
    ]


def _leave():
    return [V[OWNER].set(0), V.obj_controlled.set(0), V.obj_standing.set(0)]


def _grace(c, ticks):
    row = V[OWNER]
    until = V.stage_ticks + ticks
    lead = _set('p1_ready', until, row)
    if characters_live(c['view']):
        return when(V.s3k_p2_pass, [_set('p2_ready', until, row)], else_=[lead])
    return lead


def _jump(c):
    return [
        _grace(c, 18), *_leave(), V.grounded.set(0), V.rolling.set(1), V.vy.set(4.5), V.vx.set(0),
        when(held('left'), [V.vx.set(-2)]), when(held('right'), [V.vx.set(2)]),
        V.s3k_jumping.set(0), V.jump_cut_possible.set(0), V.player_pose.set('roll'),
    ]


def _cup_rider(c):
    row = V[OWNER]
    flipped = get('home_flip', row).eq(-1)
    recoil = -2 + 4 * flipped
    lift = 3 + V.s3k_p2_pass if characters_live(c['view']) else 3
    facing = V.facing + flipped * (-1 - V.facing)
    jump = V.edge_z & ~V.lbz_cutscene_lock if c['has'](1) else V.edge_z
    launch = [_grace(c, 18), *knockback(vx=recoil, vy=lift, facing=facing), *_leave()]
    return [
        when(get('state', row).eq(FLICKER), launch, else_=[
            when(jump, _jump(c), else_=_anchor(c, row, False)),
        ]),
    ]


def carrier_select(c):
    """Run before combining the zone's carrier ownership for this player."""
    row = V[OWNER]
    cup = c['rowIs'](CUP, index=row)
    offscreen = any_(abs_(V.player_x - V.camera_x) > c['view']['halfWidth'] + 16,
                     abs_(c['wdy'](V.player_y - V.camera_y)) > c['view']['height'] / 2 + 32)
    return when(row > 0, [
        when(any_(V.hurt_active, V.s3k_dead, ~get('active', row).eq(1), cup & offscreen),
             [when(cup, [_grace(c, 60)]), *_leave()]),
    ])


def carrier_tick(c):
    """Run instead of ordinary movement while this player's elevator owns the tick."""
    row = V[OWNER]
    tube = [
        *_anchor(c, row, True), V.grounded.set(1), V.obj_standing.set(row),
        when(get('state', row).eq(EXIT), [
            V.facing.set(-1), V[OWNER].set(0), V.obj_controlled.set(0),
        ]),
    ]
    return carried_tick([when(c['rowIs'](CUP, index=row), _cup_rider(c), else_=tube)])


def carrier_reset():
    """Include in the per-player machinery reset so the character swap includes the owner."""
    return [V[OWNER].set(0)]


def machinery(c):
    """Install the elevator carrier when it is the zone's only movement owner."""
    if not (c['live'](CUP) or c['live'](TUBE)):
        return default_carrier(c)
    return {'declarations': [], 'procedures': [
        procedure('s3k_machinery_reset', [
            *carrier_reset(), V.obj_controlled.set(0), V.obj_tunnel.set(0),
            V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0),
        ]),
        procedure('s3k_machinery_controlled', [
            carrier_select(c), V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel.set(0),
            V.obj_tunnel_fan.set(0), V.obj_controlled.set(V[OWNER] > 0),
        ]),
        procedure('s3k_controlled_tick', [
            when(V[OWNER] > 0, carrier_tick(c), else_=carried_tick([V.vx.set(0), V.vy.set(0)])),
        ]),
    ]}


def sidekick_move(c, default):
    return [
        when(V[OWNER] > 0, [call('s3k_machinery_controlled')]),
        when(V[OWNER] > 0, [
            call('physics_sample_input'), call('s3k_controlled_tick'), call('s3k_char_carried_pose'),
        ], else_=default),
    ]


def _reset_partner(c):
    if not characters_live(c['view']):
        return []
    return [when(P2[OWNER] > 0, [
        when(P2.obj_standing.eq(P2[OWNER]), [P2.obj_standing.set(0), P2.grounded.set(0)]),
        P2[OWNER].set(0), P2.obj_controlled.set(0),
    ])]


def _partner_left(c):
    if not characters_live(c['view']):
        return []
    return [when(~(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)), _reset_partner(c))]


def _respawn(c):
    # a checkpoint respawn can leave the same window loaded, so its lifts need their layout state back
    return [
        V.obj_i.set(V.obj_row_start),
        repeat(V.obj_row_count, [
            when(c['rowIs'](CUP, TUBE, ARM, BASE, INTERIOR, POLE), [call('s3k_object_home')]),
            V.obj_i.change(1),
        ]),
        *_reset_partner(c),
    ]


def _declarations(c):
    count = sum(row['kind'] in (CUP, TUBE) for row in c['rows'])
    sine = read_sine()
    return [
        scalar(OWNER), scalar('lbz_elevator_action'), list_(SINE, list(sine)),
        *(list_('lbz_elevator_' + key, [0] * count) for key in FIELDS),
        *(list_('lbz_tube_path_' + key, values) for key, values in ROUTE.items() if c['live'](TUBE)),
    ]


def _procedures(c):
    moves = []
    if c['live'](CUP):
        moves.append(procedure('lbz_move_cup', _cup_motion(c), label='turn the cup elevator',
                               comment='Each pole section adds 96 pixels of travel. A rider can jump off before the cup stops.'))
    if c['live'](TUBE):
        moves.append(procedure('lbz_move_tube', _tube_motion(c), label='move the tube elevator',
                               comment='The lead rider starts the spin. The doors unlock when the tube slows to its open frame.'))
    return moves


def _motion(c, _):
    return [c['onKind'](CUP, [call('lbz_move_cup')]), c['onKind'](TUBE, [call('lbz_move_tube')])]


NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {'sfx_lbz_elevator_break': 'death', 'sfx_lbz_tube_spin': 'roll', 'sfx_hoverpad': 'hoverpad'}
family = {
    'kinds': KINDS,
    'solidKinds': [CUP, TUBE],
    'motionKinds': [CUP, TUBE],
    'travel': {CUP: 784, TUBE: 1024},
    'initRow': _init, 'childRows': _children, 'homeResets': _home,
    'resetTail': _reset_partner, 'respawnTail': _respawn, 'afterWindow': _partner_left,
    'declarationsAfterSprings': _declarations, 'proceduresAfterContacts': _procedures,
    'machineryMotion': _motion, 'machineryContact': _contact, 'machineryContactP2': _contact,
}
