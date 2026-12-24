# zones/launch-base/objects/grapples.py
# move the rail trolley and telescoping chain and hold each rider at the handle

from engine.core.tables import read_table
from engine.core.blocks import L, V, broadcast, call, floor, held, list_, procedure, repeat, scalar, when
from engine.player.characters import CHAR, P2, characters_live
from engine.objects.rows import abs_, all_, by_act, get, put
from engine.objects.runtime import hold_pose
from engine.player.physics import carried_tick, reset_air_moves
from zones.launch_base.world.sine import read_sine

RIDE = 'ride-grapple'
LOWER = 'lowering-grapple'
LINK = 'grapple-link'
HANDLE = 'grapple-handle'
LOWER_GRIP = 'lowering-grip'
NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {}
# lbzridegrapple_range lists absolute native x bounds by path id in both acts
RAILS = read_table('zones/launch-base/assets/tables/objects-grapples.json', 'RAILS', tuple, 13)
# one slot per parent; the two wait bytes belong to different players on the same object
SLOTS = ('angle', 'swing_speed', 'swing_back', 'direction', 'eject', 'exit_speed', 'wait1', 'wait2')
HELD_ROW = V.lbz_grapple_row


def _init(row, placement, act, *, rows, **_):
    kind = row['kind']
    if kind not in (RIDE, LOWER):
        return
    slot = 1 + sum(other['kind'] in (RIDE, LOWER) for other in rows)
    row.update(range=slot, width=16, top=32 if kind == RIDE else 128, flip=1, flip_y=1)
    subtype = placement['subtype']
    if kind == LOWER and subtype & 128:
        depth = (subtype & 127) * 8
        row.update(y=row['origin_y'] - depth, frame=1 + depth // 16)


def _children(row, placement, act, *, rows, **_):
    if row['kind'] == LOWER:
        rows.append({**row, 'kind': LOWER_GRIP, 'parent': len(rows), 'source': -1, 'subtype': 0, 'frame': 0,
                     'y': row['y'] - 112, 'origin_y': row['origin_y'] - 112})
    elif row['kind'] == RIDE:
        parent = len(rows)
        for kind in (*([LINK] * 6), HANDLE):
            rows.append({**row, 'kind': kind, 'parent': parent, 'source': -1, 'subtype': 0})


def _list(name):
    return L['lbz_grapple_' + name]


def _read(name, row=None):
    return _list(name)[get('range', row)]


def _write(name, value, row=None):
    return _list(name).replace(get('range', row), value)


def _declarations(c):
    parents = sum(row['kind'] in (RIDE, LOWER) for row in c['rows'])
    sine = read_sine()
    return [
        *(scalar('lbz_grapple_' + name) for name in ('row', 'dx', 'dy', 'link', 'angle_byte', 'occupied')),
        *(list_('lbz_grapple_' + name, [int(name == 'direction')] * parents) for name in SLOTS),
        list_('lbz_grapple_sine', list(sine)), list_('lbz_grapple_left', [a for a, _ in RAILS]),
        list_('lbz_grapple_right', [b for _, b in RAILS]),
        list_('lbz_grapple_hang_cells', read_table('zones/launch-base/assets/tables/objects-grapples.json', 'HANG_CELLS', list, 16)),
    ]


def _signed_word(value):
    return (value + 32768) % 65536 - 32768


def _drive():
    speed = get('vx')
    x = get('x')
    direction = _read('direction')
    path = get('subtype') % 128 + 1

    def end(bound, outward):
        return [
            put('x', bound + x % 1),
            when(get('subtype') < 128, [_write('eject', 1), _write('exit_speed', speed),
                                        V.lbz_grapple_occupied.set(0)]),
            when(outward, [put('vx', 0)]),
        ]

    left, right = L.lbz_grapple_left[path], L.lbz_grapple_right[path]
    return [
        put('x', x + speed), put('vx', speed + direction * 0.125),
        when(((direction > 0) & (speed < 0)) | ((direction < 0) & ~(speed < 0)),
             [put('vx', speed + direction * 0.375)]),
        when(~(floor(x) > left), end(left, speed < 0)),
        when(~(floor(x) < right), end(right, ~(speed < 0))),
    ]


def _swing():
    angle, spin, back = _read('angle'), _read('swing_speed'), _read('swing_back')
    target = _signed_word(get('vx') * -1024)
    stationary = [
        _write('swing_speed', _signed_word(spin + 64 * (1 - 2 * back))),
        _write('angle', _signed_word(angle + spin)), _write('swing_back', ~(angle < 0)),
    ]
    moving = [
        when((target < angle) & (angle > -0x3000), [_write('angle', angle - 0x180)],
             else_=[when(angle < 0x3000, [_write('angle', angle + 0x180)])]),
        _write('swing_back', get('vx') < 0), _write('swing_speed', 0),
    ]
    return when(get('vx').eq(0), stationary, else_=moving)


def _links():
    angle = V.lbz_grapple_angle_byte
    link = V.lbz_grapple_link
    dx, dy = V.lbz_grapple_dx, V.lbz_grapple_dy
    spacing = get('timer') * 51 / 65536
    return [
        angle.set(floor(_read('angle') % 65536 / 256)),
        dx.set(L.lbz_grapple_sine[angle + 1] * spacing),
        dy.set(L.lbz_grapple_sine[angle + 65] * spacing), link.set(0),
        repeat(6, [
            put('x', floor(get('x') + link * dx), V.obj_i + link + 1),
            put('y', get('y') - floor(link * dy), V.obj_i + link + 1), link.change(1),
        ]),
        put('x', get('x', V.obj_i + 6), V.obj_i + 7), put('y', get('y', V.obj_i + 6), V.obj_i + 7),
    ]


def _ride_motion():
    length = get('timer')
    return [
        _write('eject', 0), when(get('state'), [call('lbz_drive_grapple')]),
        when(V.lbz_grapple_occupied, [when(length < 40, [put('timer', length + 1)])], else_=[
            when(length > 0, [put('timer', length - 1)]),
            when(length.eq(0), [put('state', 0), put('vx', 0), _write('angle', 0),
                                _write('swing_speed', 0), _write('swing_back', 0)]),
        ]),
        call('lbz_swing_grapple'), call('lbz_place_grapple_links'),
        when(length.eq(40) & V.lbz_grapple_occupied, [put('state', 1)]),
    ]


def _lower_motion():
    limit = (get('subtype') % 128) * 8
    depth = get('origin_y') - get('y')
    extend = ~V.lbz_grapple_occupied.eq(get('subtype') > 127)
    return [
        when(extend, [when(depth < limit, [put('y', get('y') - 2)])],
             else_=[when(depth > 0, [put('y', get('y') + 2)])]),
        put('frame', (depth > 0) * (1 + floor(depth / 16))),
        put('y', get('y') - 112, V.obj_i + 1),
    ]


def _motion(c, kinds):
    occupied = HELD_ROW.eq(V.obj_i)
    if characters_live(c['view']):
        occupied = occupied | (V.s3k_sidekick.eq(1) & P2.lbz_grapple_row.eq(V.obj_i))
    setup = [
        V.lbz_grapple_occupied.set(occupied),
        *(when(_read(wait) > 0, [_write(wait, _read(wait) - 1)]) for wait in ('wait1', 'wait2')),
    ]
    return [c['onKind'](RIDE, [*setup, call('lbz_move_ride_grapple')]),
            c['onKind'](LOWER, [*setup, *_lower_motion()])]


def _procedures(c):
    return [
        procedure('lbz_move_ride_grapple', _ride_motion(), label='move ride grapple'),
        procedure('lbz_drive_grapple', _drive(), label='drive along rail',
                  comment='Move at the old speed, then accelerate toward the direction the rider last faced.'),
        procedure('lbz_swing_grapple', [_swing()], label='swing grapple chain'),
        procedure('lbz_place_grapple_links', _links(), label='place grapple links',
                  comment='Six links start at the trolley. The handle sits on the sixth link.'),
    ]


def _pin(c, anchor, drop):
    target = get('y', anchor) - drop
    return [V.player_x.set(floor(get('x', anchor))), V.player_y.change(c['wdy'](target - V.player_y))]


def _grab(c, kind, wait):
    ride = kind == RIDE
    dx = V.player_x - floor(get('x'))
    dy = c['wdy'](get('y') - V.player_y)
    top = 24 if ride else 136
    free = all_(HELD_ROW.eq(0), V.obj_controlled.eq(0), V.s3k_ring_hold.eq(0), ~V.obj_boss_controlled,
                V.s3k_transition_lock.eq(0), ~V.hurt_active, V.s3k_dead.eq(0), _read(wait).eq(0))
    box = all_(~(dx < -16), dx < 16, ~(dy < top), dy < top + 24)
    # the first pin uses the trolley itself; subsequent ticks pin to its moving handle
    return c['onKind'](kind, [when(free & box, [
        *reset_air_moves(),
        HELD_ROW.set(V.obj_i), V.obj_controlled.set(1), V.obj_standing.set(0), V.grounded.set(0),
        V.rolling.set(0), V.spin_charge.set(0), V.ground_speed.set(0), V.vx.set(0), V.vy.set(0),
        V.player_pose.set('fall'),
        *_pin(c, V.obj_i, top + 12),
        _remember_direction(c) if ride else broadcast('sfx_switch'),
        V.edge_z.set(0), V.z_prev.set(held('jump')),
        [call('s3k_player_pose_update')] if wait == 'wait2' else [],
    ])])


def _remember_direction(c):
    write = _write('direction', V.facing, HELD_ROW)
    if characters_live(c['view']):
        # sub_26694 processes player one last; his direction wins when both steer
        return when(~V.s3k_p2_pass | ~V.s3k_p1_lbz_grapple_row.eq(HELD_ROW), [write])
    return write


def _wait(c, ticks):
    if characters_live(c['view']):
        return when(V.s3k_p2_pass, [_write('wait2', ticks, HELD_ROW)], else_=[_write('wait1', ticks, HELD_ROW)])
    return _write('wait1', ticks, HELD_ROW)


def _release(c, *, endpoint=False):
    ride = c['rowIs'](RIDE, index=HELD_ROW)
    direction = held('left') | held('right') | held('up') | held('down')
    if endpoint:
        launch = [V.vx.set(_read('exit_speed', HELD_ROW)), V.vy.set(0), V.rolling.set(0), V.player_pose.set('fall')]
    else:
        launch = [when(ride, [V.vx.set(get('vx', HELD_ROW))], else_=[
            V.vx.set(0), when(held('left'), [V.vx.set(-2)]), when(held('right'), [V.vx.set(2)]),
        ]), V.vy.set(3.5), V.rolling.set(1), V.s3k_jumping.set(1), V.jump_cut_possible.set(1),
            V.player_pose.set('jump')]
    # sub_26654 sets 60 before sub_26694 consumes the endpoint release tick
    return [*launch, _wait(c, 59 if endpoint else 18 + 42 * direction),
            V.grounded.set(0), V.obj_controlled.set(0), HELD_ROW.set(0)]


def controlled_tick(c):
    ride = c['rowIs'](RIDE, index=HELD_ROW)
    pin = when(ride, [
        when(held('left'), [V.facing.set(-1)]), when(held('right'), [V.facing.set(1)]),
        _remember_direction(c), *_pin(c, HELD_ROW + 7, 36),
    ], else_=_pin(c, HELD_ROW, 148))
    return carried_tick([
        when(ride & _read('eject', HELD_ROW), _release(c, endpoint=True),
             else_=[when(V.edge_z, _release(c), else_=[pin])]),
    ])


def reset_rider():
    return [when(HELD_ROW > 0, [HELD_ROW.set(0), V.obj_controlled.set(0)])]


def select_rider(c):
    # combine this with the other families' control selection before the shared player tick
    on_screen = all_(abs_(V.player_x - V.camera_x) < c['view']['halfWidth'] + 16,
                     abs_(c['wdy'](V.player_y - V.camera_y)) < c['view']['height'] / 2 + 32)
    return [when(HELD_ROW > 0, [
        when(V.hurt_active | V.obj_boss_controlled | ~on_screen | ~get('active', HELD_ROW).eq(1),
             [_wait(c, 60), *reset_rider()], else_=[V.obj_controlled.set(1)]),
    ])]


def sidekick_move(c, ordinary_movement):
    return [call('s3k_machinery_controlled'), when(HELD_ROW > 0, [
        call('physics_sample_input'), call('s3k_cancel_air_moves'), call('s3k_controlled_tick'),
        call('s3k_char_carried_pose'), call('s3k_player_pose_update'),
    ], else_=ordinary_movement)]


def _poses(c):
    ride = c['rowIs'](RIDE, index=HELD_ROW)
    angle = floor(_read('angle', HELD_ROW) % 65536 / 256)
    cell = L.lbz_grapple_hang_cells[floor((angle * V.facing + 8) % 256 / 16) + 1]
    sonic = V.s3k_char.eq(CHAR['sonic']) if characters_live(c['view']) else 1
    return [when(HELD_ROW > 0, [
        *hold_pose('hang', HELD_ROW, V.facing, V.player_x, V.player_y + 21),
        when(ride & sonic, [V.obj_previous_pose.set('hang'), V.obj_previous_pose_object.set(HELD_ROW),
                            V.obj_player_pose_ticks.set(cell * 6 - 1)]),
    ])]


def _home(c):
    partner = []
    if characters_live(c['view']):
        partner = when(P2.lbz_grapple_row.eq(V.obj_i), _reset_partner(c))
    return [when(c['rowIs'](RIDE, LOWER), [
        *(_write(name, int(name == 'direction')) for name in SLOTS),
        when(HELD_ROW.eq(V.obj_i), reset_rider()), partner,
    ])]


def _reset_partner(c):
    if characters_live(c['view']):
        return [when(P2.lbz_grapple_row > 0, [
            P2.lbz_grapple_row.set(0), P2.obj_controlled.set(0), P2.obj_player_pose.set(''),
            P2.obj_player_pose_object.set(0), P2.obj_player_pose_ticks.set(0),
        ])]
    return []


def _partner_contact(c):
    # the scripted assist and catch-up flight own tails outside the ordinary cpu pass
    return [when(V.s3k_sidekick.eq(1), [_grab(c, kind, 'wait2') for kind in (RIDE, LOWER)])]


def _partner_left(c):
    if characters_live(c['view']):
        return [when(~V.s3k_sidekick.eq(1), _reset_partner(c))]
    return []


def _respawn(c):
    def home(row, number):
        if row['kind'] in (RIDE, LINK, HANDLE, LOWER, LOWER_GRIP):
            return [V.obj_i.set(number), call('s3k_object_home')]
        return []
    return [by_act(c['rows'], c['rowRanges'], home), *_reset_partner(c)]


family = {
    'kinds': {23: RIDE, 31: LOWER}, 'initRow': _init, 'childRows': _children,
    'motionKinds': [RIDE, LOWER], 'machineryMotion': _motion, 'homeResets': _home,
    'machineryContact': lambda c: [_grab(c, kind, 'wait1') for kind in (RIDE, LOWER)],
    'machineryContactP2': _partner_contact, 'afterWindow': _partner_left,
    'poses': _poses, 'declarationsAfterSprings': _declarations, 'proceduresAfterEffects': _procedures,
    'resetTail': _reset_partner, 'respawnTail': _respawn,
}
