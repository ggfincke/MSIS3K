# zones/death-egg/objects/machinery.py
# animate the moving supports, electric hazards and enemy satellites before either player's contact pass

from engine.core.blocks import L, V, abs_, broadcast, call, cos, floor, procedure, repeat, sin, when
from engine.objects.kinds import replace_collision, zone_kinds
from engine.objects.rows import all_, damage, get, hit_request, near, on_screen, put, touch
from engine.objects.terrain import FLOOR, SIDE, object_sensor
from engine.player import sidekick
from zones.death_egg.objects.travel import LAUNCHED, PENDING, ROW, inside, touchable

TICK = V.stage_ticks
X, Y, SUB, FLIP, UP, N, TIME, STATE, PARENT = (
    get(key) for key in ('home_x', 'home_y', 'subtype', 'flip', 'flip_y', 'range', 'timer', 'state', 'parent')
)
DX, DY = V.obj_player_dx, V.obj_player_dy
STAND = V.obj_standing.eq(V.obj_i)
SECOND = sidekick.passing() & V.s3k_p2_obj_standing.eq(V.obj_i)
GRAVITY = V.s3k_gravity
RAY = V.s3k_sensor_distance


def _sense(x, y, direction, reach=0, *, deep=False):
    probe = [
        V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y), V.s3k_sensor_direction.set(direction),
        V.s3k_sensor_mask.set(FLOOR if direction == 0 else SIDE),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(reach), object_sensor(),
    ]
    if deep:
        # FindFloor & FindWall scan one tile deeper when the origin cell is already solid
        probe.append(when(~V.s3k_sensor_found & V.s3k_sensor_origin_inside, [
            V.s3k_sensor_min.set(-32), object_sensor(),
        ]))
    return probe


def _carrier():
    return [
        when(STATE.eq(2), [
            put('y', get('y') + get('vy')), put('vy', get('vy') + 8 / 256),
            *_sense(X, get('y') + 20, 2),
            when(V.s3k_sensor_found & (RAY < 0), [
                put('y', get('y') + RAY), put('vy', 0), put('state', 3), put('timer', SUB * 4),
            ]),
        ], else_=[when(TIME > 0, [put('x', get('x') + FLIP * 2), put('timer', TIME - 1)])]),
        # loc_46fc2 arms the lift one tick after player 1 grabs it, before loc_46ff2 first moves it
        when(STATE.eq(1), [put('state', 2)]),
    ]


def _on_span(standing, length):
    return ~(standing < STATE) & (standing < STATE + length)


def _tilt():
    # byte_46ED8 factors into the segment offset times the rider's weight (-4..-1, 1..4) in 16.16
    def weight(standing):
        slot = standing - STATE
        return slot - 4 + (slot > 3)

    torque = get('vx', STATE)
    phase = get('timer', STATE)
    velocity = get('vy')
    return [
        when(STATE.eq(V.obj_i), [
            when(TIME.eq(0), [
                put('vx', 0),
                when(_on_span(V.obj_standing, 8), [put('vx', weight(V.obj_standing))]),
                when(sidekick.passing() & _on_span(V.s3k_p2_obj_standing, 8), [
                    put('vx', torque + weight(V.s3k_p2_obj_standing)),
                ]),
                when(~(abs_(get('y') - Y) < 112), [put('timer', 1)]),
            ], else_=[when(TIME < 3, [put('timer', TIME + 1)])]),
        ]),
        put('x', X + N),
        when(phase < 2, [put('vy', velocity - N * torque / 131072)], else_=[
            when(phase.eq(2), [put('vy', velocity * 4)]), put('vy', velocity - 1 / 16),
        ]),
        put('y', get('y') + velocity),
        when(get('y') < V.s3k_cam_min_y - 160, [put('active', 0)]),
    ]


def _stair():
    # one clock per four adjacent rows. 1..31 waits, 32..159 deploys, then the steps stay in place
    age = get('timer', STATE)
    ridden = _on_span(V.obj_standing, 4) | (sidekick.passing() & _on_span(V.s3k_p2_obj_standing, 4))
    offset = (age - 31) * (1 - 2 * (SUB > 3))
    return [
        when(STATE.eq(V.obj_i), [
            when((TIME < 159) & ((TIME > 0) | ridden), [put('timer', TIME + 1)]),
        ]),
        when(age > 31, [put('y', Y - floor(offset * (4 - N) / 4))]),
    ]


def _pad_floor():
    x, y = get('x'), get('y')
    # ObjCheckFloorDist adds y_radius (15) to integer y_pos & measures to pixel top-1 -> y_word - 16
    y_word = 0 - floor(0 - y)
    return [
        when(STATE.eq(2), [
            *_sense(x - 48, y - 16, 0, 14, deep=True), put('vy', RAY),
            *_sense(x + 48, y - 16, 0, 14, deep=True), when(RAY < get('vy'), [put('vy', RAY)]),
            when(get('vy') < 15, [put('y', y - get('vy'))], else_=[put('state', 3)]),
            put('vy', 0),
        ], else_=[
            when(STATE.eq(1), [put('y', y - 1)], else_=[
                put('y', y + get('vy')), put('vy', get('vy') - 56 / 256),
                # loc_47BBA retires at y_pos >= Camera_max_Y_pos + $120 before checking floor
                when(~(y_word > V.s3k_cam_min_y - 176), [put('active', 0)]),
            ]),
            when(get('active') > 0, [
                *_sense(x, y_word - 16, 0, deep=True),
                when(V.s3k_sensor_found & (RAY < 0), [put('y', y_word - RAY), put('vy', 0), put('state', 2)]),
            ]),
        ]),
    ]


def _conveyor(c):
    x = get('x')
    reach = get('width') + 12
    # standing_carry runs after objects_motion, so match its grounded & span check against stale obj_standing
    p1 = all_(V.grounded, STAND, abs_(V.player_x - x) < reach)
    p2 = all_(SECOND, V.s3k_p2_grounded, abs_(V.s3k_p2_player_x - x) < reach)
    previous = get('vx')
    boarded = (p1 & (previous % 2).eq(0)) | (p2 & (previous < 2))
    sound = (TICK % 16).eq(0)
    return [
        when(STATE.eq(0), [when(p1 | p2, [put('state', 1)])], else_=[
            when(SUB.eq(0), [
                *_pad_floor(),
                when(get('active') > 0, [
                    put('x', x + FLIP),
                    # loc_47AC6 checks both left (-$40) & right (+$40, +1 for continuous tile edge) walls every tick
                    *_sense(x - 64, get('y'), 3, deep=True),
                    when(V.s3k_sensor_found & (RAY < 0), [put('x', x - RAY), put('flip', 0 - FLIP)]),
                    *_sense(x + 65, get('y'), 1, deep=True),
                    when(V.s3k_sensor_found & (RAY < 0), [put('x', x + RAY), put('flip', 0 - FLIP)]),
                    when(sound & on_screen(c, 64, 16), [broadcast('sfx_conveyor_platform')]),
                ]),
            ], else_=[put('vy', 2 * FLIP), when(TIME < (SUB % 128) * 8, [
                put('timer', TIME + 1), put('y', Y + TIME * (2 * (SUB > 127) - 1)),
                when(sound, [broadcast('sfx_conveyor_platform')]),
            ])]),
            when(get('active') > 0, [
                when(boarded, [put('flip', 0 - FLIP)]), put('vx', p1 + 2 * p2),
            ]),
        ]),
        put('frame', 1 + (floor(TICK / 2) % 3) * (STATE > 0) + 5 * (SUB > 0)),
    ]


def support_procedures(c):
    return [
        procedure('dez_room_contacts', [
            V.obj_n.set(1), repeat(L.obj_nearby.length, [
                V.obj_i.set(L.obj_nearby[V.obj_n]), V.obj_n.change(1),
                when((get('active') > 0) & c['rowIs']('bumper', 'puzzle', 'lamp'), [
                    call('s3k_object_delta'), *_room_solids(c),
                ]),
            ]),
        ], label='resolve gravity room impacts'),
        procedure('dez_move_lift', _lift(), label='swing the lift',
                  comment='The first rider starts the swing. Hold at the top until the first rider has been off '
                          'for 30 ticks. The two speed slots store the arm angle and its rate of turn.'),
        procedure('dez_tilt_bridge', _tilt(), label='tip the bridge',
                  comment='The first block combines both riders. Each block accelerates in proportion to its '
                          'distance from the pivot. When the left end moves 112 pixels, all eight blocks fall.'),
        procedure('dez_move_conveyor', _conveyor(c), label='move the conveyor',
                  comment='The narrow pad follows the higher of two floor readings. Either wall or a new rider '
                          'reverses it. The horizontal speed slot holds 1 for the first rider, 2 for the second or '
                          '3 for both.'),
    ]


def _energy(c):
    on = c['onKind']
    phase = (TICK + floor(SUB / 16) * N / 16) % N
    live = phase < (SUB % 4 + 2) * 32
    right = ~(V.player_x < X)

    def beam(width):
        return [
            put('visible', live * 1), put('frame', TICK % 4),
            replace_collision(c, live, width, 8, solid=False) if width == 64 else [],
            when(live & (TICK % 8).eq(0) & on_screen(c, width, 8), [broadcast('sfx_energy_zap')]),
        ]

    return [
        on('bridge', beam(64)), on('curve', beam(80)),
        on('lightning', [
            put('timer', (TIME + 1) % (SUB + 9)), put('visible', (TIME < 8) * 1), put('frame', 1 + floor(TIME / 2) % 4),
            when(TIME.eq(0) & on_screen(c, 8, 24), [broadcast('sfx_lightning')]),
        ]),
        on('switch', [
            when(TIME > 0, [
                # keep the depressed offset if player 2's pass was skipped on the trigger tick
                put('y', Y - 8 * UP),
                # the first player's weight holds it down until they step off
                when(STAND & (TIME < 21), [put('timer', 1)], else_=[put('timer', TIME - 1)]),
                when(TIME.eq(20), [GRAVITY.set(0 - GRAVITY), broadcast('sfx_gravity_machine')]),
                when(TIME.eq(0), [put('frame', 0), put('y', Y)]),
            ]),
            replace_collision(c, ~(TIME > 20), 16, 8),
        ]),
        on('swap', [
            # sub_49228 counts equality as crossing right and includes only the upper edge
            when(STATE.eq(0), [put('state', 1 + (V.player_x > X))]),
            when(all_(~STATE.eq(1 + right), ~(DY < -32), DY < 32), [
                GRAVITY.set(FLIP * (1 - 2 * right)),
            ]),
            put('state', 1 + right),
        ]),
    ]


def _launcher():
    return [
        when(TIME > 0, [
            when(TIME > 1, [put('x', get('x') + get('vx'))]),
            when(TIME > 8, [put('vx', get('vx') * 2)]), put('timer', TIME - 1),
            when(TIME.eq(0), [put('state', 1), put('vx', 0)]),
        ], else_=[when(STATE > 0, [
            when(get('x').eq(X), [put('state', 0)], else_=[put('state', 2), put('x', get('x') - FLIP)]),
        ])]),
    ]


def _lift():
    # sub_4757a reverses acceleration at byte angle $20. the stored angle keeps its fractional byte
    angle, speed = get('vx'), get('vy')
    return [
        when(TIME > 0, [when(~STAND, [put('timer', TIME - 1)])], else_=[
            when(STATE.eq(0) & STAND, [put('state', 1), broadcast('sfx_gravity_lift')]),
            when(STATE > 0, [
                put('vy', speed + 8 - 16 * STATE.eq(2)), put('vx', angle + speed),
                when(speed.eq(0), [
                    when(STATE.eq(2), [put('timer', 30)], else_=[put('state', 0)]),
                ], else_=[put('state', 1 + ~(angle < 0x2000))]),
            ]),
        ]),
        *_lift_position(get('vx'), (SUB % 16 + 1) * 16, -32 * FLIP),
    ]


def _lift_position(angle, radius, offset):
    # sub_4748e mirrors the arm about the pivot. the pad extends 32px beyond the last joint
    phase = floor(angle / 256)
    turn = phase + (64 - 2 * phase) * (SUB > 31)
    index = 128 * FLIP.eq(1) + FLIP * turn
    return [
        put('x', X + offset + floor(L.dez_lift_sine[(index + 64) % 256 + 1] * radius / 256)),
        put('y', Y - floor(L.dez_lift_sine[index % 256 + 1] * radius / 256)),
    ]


def _platforms(c):
    on = c['onKind']
    wave = FLIP * sin(TICK * 360 / 256)

    return [
        on('floating', [
            put('frame', TICK % 2),
            put('x', X + wave * (64 * SUB.eq(1) + 128 * SUB.eq(2))),
            put('y', Y + wave * (64 * SUB.eq(3) + 128 * SUB.eq(4))),
        ]),
        on('tilt', [call('dez_tilt_bridge')]), on('stair', _stair()),
        on('lift', [call('dez_move_lift')]), on('link', _lift_position(get('vx', PARENT), N * 16, 0)),
        on('carrier', _carrier()),
        on('launcher', _launcher()),
        on('conveyor', [call('dez_move_conveyor')]),
        on('retractor', [
            when(~(DY < 32) & (TIME < 32), [put('timer', TIME + 8)]),
            when((DY < -32) & (TIME > 0), [put('timer', TIME - 8)]),
            put('x', X - FLIP * UP * TIME), put('frame', 2 * (get('cooldown') > 6) + (get('cooldown') % 7 > 3)
                * (get('cooldown') < 7)),
        ]),
    ]


def _torpedo(c):
    slot = V.obj_projectile_slot
    return [
        when(on_screen(c, 8, 16), [
            put('timer', TIME + 1), when(TIME > 4 * SUB + 32, [
                put('timer', 0), put('frame', 8), call('s3k_spawn_projectile'),
                when(slot > 0, [
                    put('x', X, slot), put('y', Y, slot), put('vx', -4 * FLIP, slot), put('vy', 0, slot),
                    put('frame', 9, slot), put('flip', FLIP, slot), broadcast('sfx_chain_tension'),
                ]),
            ]),
            when((TIME % 4).eq(0) & (TIME > 0) & (get('frame') > 0), [put('frame', get('frame') - 1)]),
        ]),
    ]


def _enemies(c):
    on = c['onKind']
    orbit = TICK * 2.8125
    angle = N * 90 + orbit
    length = 20 + 76 * abs_(sin(TICK * 1.40625))
    return [
        on('torpedo', _torpedo(c)),
        on('spikebonker', [put('x', X + SUB * sin(orbit / 2)), put('flip', 1 - 2 * (DX < 0))]),
        on('bonker', [
            put('visible', get('active', PARENT)),
            put('x', get('x', PARENT) + 28 * sin(orbit)), put('y', Y - 24 * cos(orbit)),
            put('frame', 1 + floor(TICK / 8) % 3),
        ]),
        on('chainspike', [put('y', Y + 24 * sin(orbit / 2)), put('frame', floor(TICK / 12) % 2)]),
        on('spike-ball', [
            put('visible', get('active', PARENT)), put('x', X + length * cos(angle)),
            put('y', get('y', PARENT) + length * sin(angle)), put('frame', 2 + floor(TICK / 8) % 4),
        ]),
    ]


def wall(c):
    closed = ~V.dez_lamps.eq(63)
    return [when(SUB > 127, [put('visible', closed * 1), replace_collision(c, closed, 12, 32)])]


def _tunnel_launcher():
    # one count serves both riders. it never drops below 0 while the sidekick waits alone
    frame = get('frame')
    return [
        when(TIME > 0, [
            put('timer', TIME - 1),
            when(STATE.eq(LAUNCHED), [
                when(frame < 6, [put('frame', frame + 1)]),
                when(TIME.eq(0), [put('state', 0), put('frame', 0)]),
            ], else_=[
                put('frame', frame - 1), when(frame.eq(0), [put('frame', 2)]),
                when(TIME.eq(0), [put('timer', 60), when(STATE > 0, [
                    put('state', STATE - 1),
                    when(STATE.eq(LAUNCHED), [broadcast('sfx_launch_go')], else_=[broadcast('sfx_launch_ready')]),
                ])]),
            ]),
        ]),
        # the idle launcher's mapping has no pieces
        put('visible', (frame > 0) * 1),
    ]


def motion(c, common):
    on = c['onKind']
    return [
        common['spring']['motion'](c), common['checkpoint']['motion'](c), zone_kinds['door']['motion'](c),
        *_platforms(c), *_energy(c), *_enemies(c),
        on('hover', [put('frame', TICK % 2)]), on('satellite', [put('x', X + 32 * cos(TICK * 2.8125))]),
        on('puzzle', [put('y', Y - 64 * sin(TICK * 1.40625))]),
        on('lamp', [
            put('y', get('y', PARENT) + 32 - 32 * (N % 3)),
            put('visible', floor(V.dez_lamps / SUB) % 2),
        ]),
        on('bumper', wall(c)),
        on('tunnel', _tunnel_launcher()),
    ]


def halo(c):
    cursor = V.dez_trail - N * 4
    return L.dez_x[cursor], L.dez_y[cursor]


def halo_visibility(c):
    return c['onKind']('halo', [
        put('visible', (V.dez_route.eq(SUB) & (V.dez_trail - N * 4 > L.dez_first[SUB + 1])) * 1),
        put('frame', (TICK + N) % 14),
    ])


def enemies(c):
    return [c['onKind'](kind, [when(touchable(c) & (touch(12, 12) | hit_request()), [
        when(c['attacking'](), [call('s3k_object_defeat')], else_=damage()),
    ])]) for kind in ('spikebonker', 'chainspike')]


def _rebound():
    return [
        V.vx.set(12 * (1 - 2 * (DX > 0))), V.ground_speed.set(V.vx), V.grounded.set(0),
        V.obj_standing.set(0), V.s3k_jumping.set(0), broadcast('sfx_bumper'),
    ]


def room_center(c):
    # center the 1280px trigger so both ends fall inside the runtime's 800px proximity check
    return X + 640, Y


def _hover():
    # sub_4952A lifts the rider in place, tapering the column toward the edges
    height = 32 + floor(64 * cos(DX * 360 / 256))
    offset = DY - (DY * 3 + 2) * ~(DY < 0)
    return [when(all_(DX > -64, ~(DX > 64), DY < 32, ~(DY < 0 - height), ~V.hurt_active, ~V.obj_controlled), [
        V.player_y.change(0 - floor((0 - height - offset) / 16)),
        V.grounded.set(0), V.obj_standing.set(0), V.vy.set(0), V.s3k_jumping.set(0), V.rolling.set(1),
        when((TICK % 16).eq(0), [broadcast('sfx_magnetic_spike')]),
    ])]


def _room_solids(c):
    on = c['onKind']
    stamp = TICK + V.s3k_contact_stamp

    def side(row=None):
        face = get('contact_face', row)
        return get('contact_tick', row).eq(stamp) & (face.eq(2) | face.eq(4))

    column = (N < 3).eq(get('contact_face', PARENT).eq(4))
    band = ((N % 3).eq(0) | ~(DY < -16)) & ((N % 3).eq(2) | (DY < 16))
    return [
        on('bumper', [when(get('is_solid').eq(1) & side(), _rebound())]),
        on('lamp', [when(all_(side(PARENT), column, band, (floor(V.dez_lamps / SUB) % 2).eq(0)), [
            V.dez_lamps.change(SUB), put('visible', 1), broadcast('sfx_switch'),
        ])]),
        on('puzzle', [when(side(), _rebound())]),
    ]


# an underside bump never sets obj_standing, so it leaves this pass's stamp for the contact to read
def bottom_contact(c):
    row = V.obj_platform_row
    return [when(c['rowIs']('switch', index=row), [put('contact_tick', TICK + V.s3k_contact_stamp, row)])]


def _switch(c):
    # sub_48B40 captures both players' top/bottom hits before moving 8 px, but only player 1 triggers it
    touched = (V.grounded & STAND) | get('contact_tick').eq(TICK + V.s3k_contact_stamp)
    defer = all_(
        sidekick.passing(), ~V.s3k_p2_obj_controlled,
        abs_(V.s3k_p2_player_x - X) < 96, abs_(V.s3k_p2_player_y - Y) < 96,
    ) if c['chars'] else 0
    return [
        when(all_(V.s3k_p2_pass.eq(0), TIME.eq(0), touched), [
            put('timer', 25), put('frame', 1), broadcast('sfx_transporter'),
            when(~defer, [put('y', Y - 8 * UP)]),
        ]),
        when(TIME.eq(25) & ~V.obj_controlled, [
            when(touched, [V.player_y.change(-8 * UP)]),
            V.vx.set(0), V.ground_speed.set(0), V.vy.set(0), V.grounded.set(0), V.obj_standing.set(0),
            V.s3k_jumping.set(0), V.spin_charge.set(0),
        ]),
        when(V.s3k_p2_pass & TIME.eq(25), [put('y', Y - 8 * UP)]) if c['chars'] else [],
    ]


def contact(c):
    on = c['onKind']
    electric, open_ = ~V.obj_shield.eq(6), touchable(c)
    face = get('contact_face')
    stamp = V.stage_ticks + V.s3k_contact_stamp
    shock = (FLIP.eq(-1) & (face % 2).eq(0)) | (FLIP.eq(1) & face.eq(2 - UP))
    carried = (
        (V.s3k_p2_pass.eq(0) & (get('vx') % 2).eq(1)) | (V.s3k_p2_pass.eq(1) & (get('vx') > 1))
    ) if c['chars'] else (get('vx') % 2).eq(1)
    return [
        on('satellite', _hover()),
        # a drifting rider stamps the puzzle and bumpers only after ordinary projectile contacts
        when(~(PENDING & c['rowIs']('room', index=ROW)), _room_solids(c)),
        # sub_47F9C selects the second collision plane inside the live curved bridge
        on('curve', [when(get('visible').eq(1) & near(80, 48), [
            V.dez_curve.set(1), V.s3k_collision_plane.set(1),
        ], else_=[when(V.dez_curve, [
            V.dez_curve.set(0), V.s3k_collision_plane.set(0), when(~get('visible'), [V.grounded.set(0)]),
        ])])]),
        on('shock', [when(all_(electric, get('contact_tick').eq(stamp), shock), damage())]),
        on('lightning', [
            when(all_(electric, open_, get('frame').eq(3), get('visible').eq(1), touch(8, 24)), damage()),
        ]),
        on('spike-ball', [when(all_(open_, get('active', PARENT).eq(1), touch(8, 8)), damage())]),
        on('bonker', [when(all_(open_, get('active', PARENT).eq(1), touch(12, 12)), damage())]),
        on('belt', [when(V.grounded & inside(get('width'), 48), [V.player_x.change(2 * FLIP * (2 * (DY < 0) - 1))])]),
        # sub_47a96 carries the riders standing before SolidObjectFull & before the belt reverses
        on('conveyor', [when(carried & (SUB > 0), [V.player_x.change(get('vy') * GRAVITY)])]),
        on('launcher', [
            when(STAND & (STATE < 2), [
                V.player_x.set(get('x') + FLIP * 4), V.facing.set(FLIP),
                when(STATE.eq(1), [
                    V.vy.set(0), V.grounded.set(0), V.obj_standing.set(0),
                ], else_=[
                    V.vx.set(get('vx')), V.ground_speed.set(V.vx),
                    when(TIME.eq(0), [put('timer', 12), put('vx', FLIP), broadcast('sfx_floor_launcher')]),
                ]),
            ]),
        ]),
        on('switch', _switch(c)),
        on('retractor', [when(STAND, [
            # sub_22F98 presses the rider 8px into the spring first. both signs follow gravity, not the spring's flip
            put('cooldown', 12), V.obj_standing.set(0), V.player_y.change(-8 * GRAVITY), V.launch_vx.set(V.vx),
            V.launch_vy.set(10 * GRAVITY), V.launch_preserve_vx.set(1),
            call('physics_launch'), broadcast('sfx_spring'),
        ])]),
    ]
