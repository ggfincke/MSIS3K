# zones/death-egg/objects/travel.py
# carry each rider independently through the tubes, junctions, transporter pairs, light tunnels and gravity room

from engine.core.blocks import L, V, abs_, broadcast, call, floor, held, list_, math, named, procedure, repeat, when
from engine.core.tables import read_table
from engine.objects.rows import all_, get, put
from engine.player import super_forms
from engine.player.characters import CHAR
from engine.player.physics import carried_countdowns, clear_actions, record_input

RIDE = ('dez_ride', 'dez_age', 'dez_step', 'dez_speed', 'dez_pad', 'dez_roll_jump', 'dez_ride_pending')
# these outlast the ride, so a hit or a spring cannot clear them & let the same object catch the rider again
LOCKS = ('dez_last_hub', 'dez_grab_at', 'dez_last_teleporter')
ROW, AGE, STEP, SPEED, PAD, ROLL_JUMP, PENDING = [V[key] for key in RIDE]
LAST_HUB, GRAB_AT, LAST_TELEPORTER = [V[key] for key in LOCKS]
X, Y, SUB = (get(field, ROW) for field in ('x', 'y', 'subtype'))
P1 = V.s3k_p2_pass.eq(0)
# sub_48370's count: 10 to 8 before the launch, then 7 until the doors close
LAUNCHED = 7


def reset():
    return [*[V[key].set(0) for key in RIDE], V.obj_controlled.set(0), V.obj_tunnel.set(0),
            when(V.dez_curve, [V.s3k_collision_plane.set(0), V.dez_curve.set(0)])]


def hurt():
    return [call('dez_hurt_ride')]


def _available(c):
    free = all_(V.s3k_dead.eq(0), ~V.obj_boss_controlled, ~V.s3k_ctrl_locked, ~V.s3k_player_hold,
                V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0), V.s3k_transition_state.eq(0))
    return free & (P1 | ~V.s3k_sidekick.eq(2)) if c['chars'] else free


def _hurt_handoff(c):
    live = all_(ROW.eq(0), V.hurt_active, ~V.grounded, V.s3k_dead.eq(0), ~V.obj_boss_controlled,
                ~V.s3k_player_hold, V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0))
    return live & (P1 | ~V.s3k_sidekick.eq(2)) if c['chars'] else live


def _hurt_ride(c):
    tube = (ROW > 0) & c['rowIs']('tube', index=ROW)
    # a tube found earlier in this contact scan hasn't boarded the player yet
    entering = PENDING & AGE.eq(0)
    keep = c['rowIs']('room', 'hub', index=ROW) | (tube & (entering | (SUB > 127)))
    return [when(all_(ROW > 0, _available(c), keep), [
        # hurtcharacter leaves the object's standing bit and the orbit alone
        V.obj_controlled.set(1), V.obj_tunnel.set(ROW),
        when(tube & ~entering, [PAD.set(0), ROLL_JUMP.set(0), SPEED.set(0)]),
        when(c['rowIs']('room', index=ROW), [PAD.set(0)]),
    ], else_=[
        when(c['rowIs']('carrier', index=ROW), [GRAB_AT.set(V.stage_ticks + 61)]),
        when(c['rowIs']('teleporter', index=ROW), [LAST_TELEPORTER.set(ROW)]),
        when((tube & (SUB < 128)) | AGE.eq(-1), [
            # loc_48fa4 checks airborne status before the ends, even on the tick the rider crossed one
            *reset(), V.ground_speed.set(0), V.vy.set(0), V.s3k_last_gravity.set(V.s3k_gravity), AGE.set(-1),
        ], else_=reset()),
    ])]


def _take(speed=0, step=0):
    return [
        ROW.set(V.obj_i), AGE.set(0), SPEED.set(speed), STEP.set(step), V.obj_controlled.set(1),
        V.obj_standing.set(0), V.grounded.set(0), V.obj_tunnel_entries.change(1),
    ]


def _board(speed=0, step=0):
    return [*_take(speed, step), V.ground_speed.set(0), V.vx.set(0), V.vy.set(0)]


def _leave(vx, vy):
    return [
        V.vx.set(vx), V.vy.set(vy), V.obj_controlled.set(0),
        # exit velocities already use the current gravity, even if it changed during the ride
        V.s3k_last_gravity.set(V.s3k_gravity), V.surface_angle.set(0),
        V.obj_tunnel.set(0), ROW.set(0), PENDING.set(0), V.grounded.set(0),
        # dez_hurt_motion already stepped gravity; flag the handoff so physics_air_input won't step it twice
        when(V.hurt_active, [AGE.set(-2)]),
    ]


# the source's unsigned box tests keep the left & top edges and leave out the right & bottom ones
def inside(half, reach, dx=V.obj_player_dx):
    dy = V.obj_player_dy
    return all_(dx > 0 - half, ~(dx > half), ~(dy < 0 - reach), dy < reach)


# these rides set object_control's top bit, which skips TouchResponse until the tick after release
def _touchless(c):
    return (ROW > 0) & c['rowIs']('tunnel', 'teleporter', 'hub', index=ROW)


def touchable(c):
    return V.obj_tunnel_previous.eq(0)


def player_contacts(c, ordinary, *, sidekick=False):
    # both players run touchresponse before the object's turn, including on the entry tick
    return [*ordinary, when(PENDING, [call('dez_finish_ride'), PENDING.set(0)])]


def _join_launcher():
    count, frame = get('state'), get('frame')
    return [
        *_board(step=L.dez_first[get('subtype') + 1]), V.player_x.set(X), V.facing.set(get('flip')),
        # sidekick boarding on the launch tick matches player 1's first setup tick
        when(count.eq(LAUNCHED), [AGE.set(1)]),
        # only the first player starts the count. a sidekick alone waits for them at 0
        when(count.eq(0), [
            put('timer', 59), when(frame.eq(0), [put('frame', 6)]), broadcast('sfx_launch_grab'),
            when(P1, [put('state', 10), broadcast('sfx_launch_ready')]),
        ]),
    ]


def _touch_machine(c):
    # check the machine at the player's original position before the teleporter takes control
    if not c['has'](2):
        return []
    return [when(V.dez_machine > 0, [
        V.dez_slot_i.set(V.obj_i), V.obj_i.set(V.dez_machine), call('dez_touch_machine'),
        V.obj_i.set(V.dez_slot_i), call('s3k_object_delta'),
    ])]


def _hub_contact(c):
    free = all_(ROW.eq(0), ~V.obj_controlled, _available(c))
    return when(inside(32, 32), [
        when(free & V.obj_standing.eq(0) & ~LAST_HUB.eq(V.obj_i), _board()),
    ], else_=[when(LAST_HUB.eq(V.obj_i), [LAST_HUB.set(0)])])


def contact(c):
    on = c['onKind']
    sub, flip = get('subtype'), get('flip')
    away = get('x', LAST_TELEPORTER) - V.player_x
    entry = inside(8, 32, V.obj_player_dx + 5 * flip)
    free = all_(ROW.eq(0), ~V.obj_controlled, _available(c))
    ready = free & ~V.hurt_active
    dx, dy = V.obj_player_dx, V.obj_player_dy
    grab = all_(dx > -16, ~(dx > 16), ~(dy < 40), dy < 64, ~(V.stage_ticks < GRAB_AT))
    # Obj_DEZTunnelLauncher_Main checks both entrants before the launch decrement, never on later ticks
    launch_open = ~get('state').eq(LAUNCHED) | (~P1 & get('timer').eq(60))
    # running across an end can enter the next tube immediately. jumping or getting hit can't
    released = AGE.eq(-1) & (V.s3k_jumping | V.hurt_active)
    return [
        on('carrier', [when(ready & grab, [
            when(P1 & get('state').eq(0), [put('state', 1)]), *_board(),
            V.player_x.set(X), V.player_y.set(Y - 40), broadcast('sfx_switch'),
        ])]),
        on('teleporter', [
            # both ends share an x, so a rider has to walk 16px off it before either end takes them again
            when(~(away > -16) | (away > 16), [LAST_TELEPORTER.set(0)]),
            when(all_(ready, LAST_TELEPORTER.eq(0), V.grounded, entry, V.dez_phase < 2), [
                *_touch_machine(c),
                when(ready & V.grounded, [
                    # loc_48cb0 uncurls around the feet. the port uses the same radius in both poses
                    *_board(16 * get('flip_y'), V.s3k_gravity),
                    V.player_x.set(X), V.rolling.set(0), V.player_pose.set('idle'), broadcast('sfx_transporter'),
                ]),
            ]),
        ]),
        on('tunnel', [when(all_(ready, V.grounded, inside(8, 16), launch_open), _join_launcher())]),
        # the room keeps both components of the entry velocity
        on('room', [when(free & inside(640, 320), [*_take(), PAD.set(0), V.s3k_jumping.set(0)])]),
        on('hub', [_hub_contact(c)]),
        on('tube', [when(free & ~released & inside(get('width'), get('top')), _enter_tube(sub))]),
    ]


def _orbit(vertical):
    # the orbit replaces the whole word only, so air steering leaves its subpixel offset on exit
    cosine = L.dez_tube_cosine[STEP / 4 + 1]
    if vertical:
        return [V.player_x.set(X + floor(cosine / 16) + V.player_x % 1), STEP.set((STEP + 8) % 256)]
    large = SUB > 63
    return [
        V.player_y.set(Y - floor(cosine * (1 + 4 * large) / 16) - (0 - V.player_y) % 1),
        STEP.set((STEP + 8 - 4 * large) % 256),
    ]


def _enter_tube(sub):
    # sub_48f12 bins the entry height. sub_49090 starts the orbit immediately, on the side the rider entered
    large = sub > 63
    index = floor((V.obj_player_dy + get('top')) / (8 + 8 * large)) + 8 * large + 1
    return [
        # rideobject_setride and sub_33c34 touch the floor only on airborne entry
        when(~V.grounded, [V.rolling.set(0)]),
        V.surface_angle.set(0), V.s3k_jumping.set(0), ROLL_JUMP.set(0), PENDING.set(1),
        when(sub < 128, [
            PAD.set(0), *_take(step=L.dez_tube_entry[index]),
        ], else_=[
            PAD.set(2 * (V.obj_player_dy < 0) - 1),
            # ordinary hurt physics stores the last move. loc_122d8 adds gravity before loc_49102 reads it
            when(all_(V.hurt_active, V.s3k_hurt_ticks > 0, ~AGE.eq(-2)), [V.vy.change(-48 / 256 * V.s3k_gravity)]),
            *_take(step=128 * (V.obj_player_dx > 0)),
        ]),
    ]


def _exit_vertical(c):
    # both downstream hubs immediately follow their tube in placement order. release before the hub's turn
    return [
        V.obj_i.set(ROW + 1), *_leave(V.vx, V.vy),
        when(c['rowIs']('hub') & (get('active') > 0), [call('s3k_object_delta'), _hub_contact(c)]),
    ]


def _finish_tube(c):
    # rideobject_setride takes the post-hit x speed. only sub_49090 orbits on entry
    return [
        when(AGE.eq(0), [
            when(SUB < 128, [SPEED.set(V.vx), V.vy.set(0), *_tube_floor()], else_=[
                V.facing.set(1), SPEED.set(0 - PAD * V.vy * V.s3k_gravity),
                V.vx.set(0), V.ground_speed.set(SPEED), V.grounded.set(1),
            ]),
        ]),
        when((AGE > 0) | (SUB > 127), [
            # loc_49142 releases with the velocity from this tick's hit, before the next hurt move
            when(SUB < 128, _orbit(False), else_=[
                when(_in_tube(Y - V.player_y), _orbit(True), else_=_exit_vertical(c)),
            ]),
            when((ROW > 0) & c['rowIs']('tube', index=ROW) & (V.stage_ticks % 16).eq(0), [
                broadcast('sfx_gravity_tunnel'),
            ]),
        ]),
    ]


def _tube_floor():
    return [
        when(SPEED.eq(0), [SPEED.set(1 / 256)]),
        V.grounded.set(1), V.ground_speed.set(SPEED),
    ]


def _tube_limits():
    shoes = super_forms.shoes_active()
    transformed = V.s3k_super_active & ~shoes
    sonic = transformed & V.s3k_char.eq(CHAR['sonic'])
    cap = 6 + 6 * shoes + 2 * transformed + 2 * sonic
    accel = 12 / 256 * (1 + shoes + transformed + 2 * sonic)
    # loc_112fc and sonic_rollspeed restore ordinary friction while transformed, even after a fresh monitor
    friction = 12 / 256 * (1 + (shoes & ~V.s3k_super_active))
    return cap, accel, 0.5 + 0.25 * (transformed + sonic), friction


def _brake(amount):
    # braking through zero starts a half-pixel step in the new direction
    axis = V.input_axis
    return [
        SPEED.change(axis * amount),
        when((axis * SPEED > 0) | ((axis > 0) & SPEED.eq(0)), [SPEED.set(axis * 0.5)]),
    ]


def _coast(friction):
    return when(abs_(SPEED) > friction, [SPEED.change((2 * (SPEED < 0) - 1) * friction)], else_=[SPEED.set(0)])


def _steer():
    axis = V.input_axis
    cap, accel, brake, friction = _tube_limits()
    return [
        # sonic_rollspeed applies friction even when holding forward
        when(V.rolling, [
            when(V.move_lock.eq(0) & (axis * SPEED < 0), _brake(32 / 256)),
            _coast(friction / 2),
            when(abs_(SPEED) < 0.5, [V.rolling.set(0)]),
        ], else_=[
            when(axis.eq(0), [_coast(friction)], else_=[when(V.move_lock.eq(0), [
                when(axis * SPEED < 0, _brake(brake), else_=[when(abs_(SPEED) < cap, [
                    SPEED.change(axis * accel), when(abs_(SPEED) > cap, [SPEED.set(axis * cap)]),
                ])]),
            ])]),
            when(held('down') & ~held('left') & ~held('right') & ~(abs_(SPEED) < 1), [
                V.rolling.set(1), broadcast('sfx_roll'),
            ]),
        ]),
    ]


# sub_f61c checks one point ahead of the rider before loc_48ffe advances the orbit
def _tube_move():
    sign = 1 - 2 * (SPEED < 0)
    return [
        V.obj_ax.set(abs_(SPEED)),
        V.s3k_sensor_x.set(V.player_x + sign * 10), V.s3k_sensor_y.set(V.player_y - 8),
        V.s3k_sensor_direction.set(2 - sign),
        V.s3k_sensor_mask.set(2),
        V.s3k_sensor_min.set(-12),
        V.s3k_sensor_max.set(V.obj_ax),
        call('s3k_sensor'),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < V.obj_ax), [V.obj_ax.set(V.s3k_sensor_distance)]),
        when(V.s3k_sensor_origin_inside & ~V.s3k_sensor_found, [V.obj_ax.set(0)]),
        V.player_x.change(sign * V.obj_ax),
        when(V.obj_ax < abs_(SPEED), [SPEED.set(0)]), V.vx.set(SPEED),
    ]


def _vertical_air():
    # sonic_mdjump still steers and cuts the jump under object control $42. the orbit rewrites x until release
    axis = V.input_axis
    cap, accel, _, _ = _tube_limits()
    up = V.vy * V.s3k_gravity
    return [
        when(V.s3k_jumping, [
            when(held('jump'), [V.jump_cut_possible.set(1)], else_=[
                when(up > 4, [V.vy.set(4 * V.s3k_gravity)]),
            ]),
        ], else_=[when(up > 15.75, [V.vy.set(15.75 * V.s3k_gravity)])]),
        when(~ROLL_JUMP & ~axis.eq(0) & (V.vx * axis < cap), [
            V.vx.change(axis * 2 * accel), when(V.vx * axis > cap, [V.vx.set(axis * cap)]),
        ]),
        when((up > 0) & ~(up > 4), [V.vx.set(V.vx - floor(V.vx * 8) / 256)]),
        V.player_x.change(V.vx), V.player_y.change(V.vy), V.vy.change(-56 / 256 * V.s3k_gravity),
    ]


def _vertical_tube():
    # object_control $42 skips the wall check, not player movement. pad holds the sine of the entry angle
    # (+/- $40) until a jump or player_sloperepel puts the rider in the air
    downhill = (PAD.eq(1) & ~(SPEED < 0)) | (PAD.eq(-1) & (SPEED < 0))
    return [
        # the sidekick's ordinary gravity check is skipped during a ride
        super_forms.sync_gravity(),
        when(PAD.eq(0), _vertical_air(), else_=[when(V.edge_z, [
            ROLL_JUMP.set(V.rolling),
            V.surface_angle.set(-90 * PAD), V.ground_speed.set(SPEED), call('physics_jump'),
            V.vy.set(V.vy * V.s3k_gravity), PAD.set(0),
        ], else_=[
            when(V.rolling, [SPEED.change(PAD * (20 + 60 * downhill) / 256)], else_=[SPEED.change(PAD / 8)]),
            call('dez_steer_tube'), V.ground_speed.set(SPEED),
            V.vy.set(0 - PAD * SPEED * V.s3k_gravity), V.player_y.change(V.vy),
            when(V.move_lock > 0, [V.move_lock.change(-1)], else_=[
                when(abs_(SPEED) < 2.5, [V.move_lock.set(30), PAD.set(0)]),
            ]),
            V.grounded.set(~PAD.eq(0)),
        ])]),
    ]


def _in_tube(distance):
    extent = SUB % 64 * 8
    return ~(distance < 0 - extent) & (distance < extent)


def _tube():
    return [
        when(SUB < 128, [
            PAD.set(0), ROLL_JUMP.set(0),
            when(V.edge_z, [
                # loc_48ff6 cancels the vertical impulse. don't board again in this tick's contact pass
                V.ground_speed.set(V.vx), call('physics_jump'), *_leave(V.vx, 0), AGE.set(-1),
            ], else_=[
                call('dez_steer_tube'), when(V.move_lock > 0, [V.move_lock.change(-1)]),
                *_tube_move(),
                when(_in_tube(V.player_x - X), _tube_floor(), else_=[*_leave(V.vx, 0), AGE.set(-1)]),
            ]),
        ], else_=_vertical_tube()),
        when(~V.rolling, [V.player_pose.set('run')]),
    ]


def _hurt_tube():
    # on re-entry the tube cleared in-air, so sub_12318 stops the rider after one last move
    return [
        when(V.grounded, [
            V.hurt_active.set(0), V.invulnerable_ticks.set(120), V.vx.set(0), V.vy.set(0),
            V.ground_speed.set(0), SPEED.set(0), V.player_pose.set('run'),
        ]),
        when(SUB < 128, [
            when(_in_tube(V.player_x - X), _tube_floor(), else_=_leave(V.vx, 0)),
        ]),
    ]


def _hub():
    velocities = read_table('zones/death-egg/assets/tables/rides.json', 'hub', list, 8)
    directions = zip(('up', 'down', 'left', 'right'), velocities[::2], velocities[1::2], strict=True)

    def pull(position, target):
        return when(abs_(target - position) < 8, [position.set(target)], else_=[
            position.change(8 - 16 * (target < position)),
        ])

    def pressed(i, key):
        return held(key) & (floor(PAD / (1 << i)) % 2).eq(0) & (floor(SUB / (1 << i)) % 2).eq(1)

    return [
        # sub_492D4 centers the rider first, then only takes a direction pressed after that
        when(STEP.eq(0), [
            when((abs_(X - V.player_x) < 8) & (abs_(Y - V.player_y) < 8), [STEP.set(1)]),
            pull(V.player_x, X), pull(V.player_y, Y),
        ], else_=[when((ROW > 0) & pressed(i, key), [LAST_HUB.set(ROW), *_leave(vx / 256, -vy / 256 * V.s3k_gravity)])
                  for i, (key, vx, vy) in enumerate(directions)]),
        PAD.set(held('up') + 2 * held('down') + 4 * held('left') + 8 * held('right')),
    ]


def _light():
    return [
        V.facing.set(get('flip', ROW)),
        # the launcher counts for both riders, so each one's own clock starts at the launch
        when(AGE.eq(1) & ~get('state', ROW).eq(LAUNCHED), [AGE.set(0)]),
        when(AGE > 10, [
            V.player_x.set(L.dez_x[STEP]), V.player_y.set(L.dez_y[STEP]),
            when(P1, [V.dez_trail.set(STEP), V.dez_route.set(SUB)]),
            when(STEP.eq(L.dez_last[SUB + 1]), [
                when(P1, [V.dez_trail.set(0)]),
                *_leave(L.dez_exit_x[SUB + 1], L.dez_exit_y[SUB + 1] * V.s3k_gravity),
            ], else_=[STEP.change(1)]),
        ]),
    ]


def _teleport(c):
    distance = SUB % 128
    target_gravity = 1 - 2 * (SUB > 127)
    tails = V.s3k_char.eq(CHAR['tails']) if c['chars'] else 0
    same_gravity = P1 & PAD.eq(1)
    source_radius = 19 - 4 * tails
    # loc_48E2C adjusts y for character, subtype, flip & unchanged gravity, then converts source standing radius to port
    release = [
        when(SUB > 127, [
            when(SPEED > 0, [
                when(~same_gravity, [V.player_y.change(9 + 8 * tails)]),
            ], else_=[
                when(same_gravity, [V.player_y.change(-16)], else_=[V.player_y.change(-7 + 8 * tails)]),
            ]),
        ], else_=[
            when(SPEED < 0, [
                when(~same_gravity, [V.player_y.change(-9 - 8 * tails)]),
            ], else_=[
                when(same_gravity, [V.player_y.change(16)], else_=[V.player_y.change(7 - 8 * tails)]),
            ]),
        ]),
        # the source uses the last empty pixel above the floor and the first below the ceiling. the port uses edges
        # a gravity flip spans two radii, so half a pixel per radius closes the gap in either direction
        V.player_y.change((source_radius - V.collision_radius + 0.5) * (STEP - V.s3k_gravity)),
        LAST_TELEPORTER.set(ROW), *_leave(0, 0), V.player_pose.set('fall'),
    ]
    return [
        when(AGE.eq(96), [broadcast('sfx_super_transform')]),
        when(AGE > 96, [
            # 2 ticks of invulnerability hide the rider between the two ends
            V.invulnerable_ticks.set(2 * ((AGE > 102 + distance % 2) & (AGE < 93 + distance))),
            when(P1 & AGE.eq(97 + distance - floor(distance / 2)), [
                PAD.set(V.s3k_gravity.eq(target_gravity)), V.s3k_gravity.set(target_gravity),
            ]),
            when(AGE < 97 + distance, [V.player_y.change(SPEED)], else_=release),
        ]),
    ]


def _drift():
    # loc_496C8 stops the stick at 6px a tick but never slows a faster rider down to it
    speed = V.vy
    up, down = speed + 0.09375, speed - 0.09375
    return [
        V.vx.change(0.21875),
        when(held('up') & (speed < 6), [when(up < 6, [speed.set(up)], else_=[speed.set(6)])]),
        when(held('down') & (speed > -6), [when(down > -6, [speed.set(down)], else_=[speed.set(-6)])]),
        speed.change(floor(speed * -8) / 256),
    ]


def _move_with_contacts():
    return [
        V.step_count.set(math('ceiling', math('sqrt', V.vx * V.vx + V.vy * V.vy) / 4)),
        when(V.step_count < 1, [V.step_count.set(1)]),
        V.step_index.set(0), repeat(V.step_count, [V.step_index.change(1), call('physics_substep')]),
    ]


def _room():
    entry = V.player_x - get('home_x', ROW)
    return [
        # sub_12318 may have just landed the rider; the room's own collision stays airborne
        V.grounded.set(0), V.obj_standing.set(0),
        when(~(entry < 0) & (entry < 1280), [
            # loc_49730 uses movesprite2 even under reverse gravity. only this pass moves by local y speed
            V.vy.set(V.vy * V.s3k_gravity), *_drift(), *_move_with_contacts(), V.vy.set(V.vy * V.s3k_gravity),
            when((V.stage_ticks % 16).eq(0), [broadcast('sfx_turbine_hum')]),
        ], else_=_leave(V.vx, V.vy)),
        # touching a floor stops the fall but never lands the rider inside the room
        V.grounded.set(0), V.obj_standing.set(0), V.rolling.set(0),
        when(~V.hurt_active, [V.player_pose.set('fall')]),
    ]


def _hurt_motion(c):
    return [
        super_forms.sync_gravity(), V.s3k_hurt_ticks.change(1),
        when(V.grounded, [
            V.player_x.change(V.vx), V.player_y.change(V.vy),
        ], else_=[
            # sub_12318 resolves hurt floor landings even while the ride holds object_control
            V.obj_controlled.set(0), *_move_with_contacts(),
            # sub_12318 drops control on landing. the room still moves this rider after ordinary physics
            when(V.grounded & c['rowIs']('room', index=ROW), [PAD.set(1)], else_=[V.obj_controlled.set(ROW > 0)]),
            when(V.hurt_active, [V.vy.change(-48 / 256 * V.s3k_gravity)]),
        ]),
    ]


def room_gravity():
    # after a hurt landing the room uses MoveSprite before its own drift. save only ordinary gravity for that step
    return {
        'airGravity': [when(PENDING, [SPEED.set(V.s3k_air_gravity)], else_=[V.vy.change(V.s3k_air_gravity)])],
        'afterMotion': [when(PENDING & ~V.grounded, [V.vy.change(SPEED * V.s3k_gravity)])],
    }


def carrier(c):
    def riding(name):
        return (ROW > 0) & c['rowIs'](name, index=ROW)

    ride = [
        AGE.change(1), V.obj_tunnel_ticks.change(1), PENDING.set(c['rowIs']('tube', 'room', index=ROW)),
        # routine 4 moves before the object and holds the invulnerability timer until landing
        when(V.hurt_active, [
            call('dez_hurt_motion'), when(riding('tube'), _hurt_tube()),
        ], else_=[
            V.obj_ax.set(V.rolling), *clear_actions(), *carried_countdowns(),
            # the teleporter's spin is only an animation
            when(~riding('room'), [V.rolling.set(~riding('teleporter')), V.player_pose.set('roll')]),
            when(riding('tube'), [V.rolling.set(V.obj_ax), call('dez_ride_tube')]),
        ]),
        when(riding('carrier'), [
            when(V.edge_z, [
                GRAB_AT.set(V.stage_ticks + 19 + 42 * (held('left') | held('right') | held('up') | held('down'))),
                *_leave(2 * (held('right') - (~held('right') & held('left'))), 3.5 * V.s3k_gravity),
                V.rolling.set(1), V.s3k_jumping.set(1), V.player_pose.set('roll'),
            ], else_=[
                V.player_x.set(X), V.player_y.set(Y - 40), V.rolling.set(0), V.player_pose.set('idle'),
            ]),
        ]),
        when(riding('hub'), _hub()),
        when(riding('teleporter'), _teleport(c)), when(riding('tunnel'), _light()), call('s3k_path_tick'),
        when(V.hurt_active, [V.player_pose.set('hurt')]), call('physics_update_water'), *record_input(),
    ]
    recovered = riding('room') & PAD.eq(1)
    interrupted = ~_available(c) | (~V.obj_controlled & ~recovered)
    declarations = [
        *[named(key) for key in (*RIDE, *LOCKS, 'dez_curve')],
        list_('dez_tube_entry', read_table('zones/death-egg/assets/tables/rides.json', 'entry', list, 20)),
        list_('dez_tube_cosine', read_table('zones/death-egg/assets/tables/rides.json', 'cosine', list, 64)),
        list_('dez_lift_sine', read_table('zones/death-egg/assets/tables/lift.json', 'sine', list, 256)),
    ]
    return {'declarations': declarations, 'touchless': True, 'procedures': [
        procedure('dez_hurt_ride', _hurt_ride(c), label='handle a hit during a ride',
                  comment='A horizontal tube lets go at its pre-orbit height and cancels the upward kick. A vertical '
                          'tube keeps its orbit. A hanging carrier waits 60 full ticks before catching again.'),
        procedure('dez_hurt_motion', _hurt_motion(c), label='move a hurt rider',
                  comment='The hurt player moves and resolves floor landings before the object. The room adds its own '
                          'drift afterward. Boarding a tube counts as landing on the next player update.'),
        procedure('dez_steer_tube', _steer(), label='steer through the tube'),
        procedure('dez_ride_tube', _tube(), label='ride the gravity tube',
                  comment='Run or brake along the tube while the orbit moves you across it. A horizontal jump '
                          'releases you with no vertical speed. In a vertical tube the orbit lasts until the end.'),
        procedure('dez_finish_ride', [
            when(riding('tube'), _finish_tube(c)),
            when(riding('room'), [*_room(), call('dez_room_contacts')]),
        ], label='finish the ride after touches',
            comment='Shots and scattered rings use the position before the orbit or room drift. A horizontal hit '
                    'releases the rider first. After a hurt landing the room adds drift to ordinary movement.'),
        procedure('s3k_machinery_reset', [
            *reset(), *[V[key].set(0) for key in LOCKS], V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0),
        ]),
        procedure('s3k_machinery_controlled', [
            when(AGE < 0, [
                # loc_48ff6 zeroed y velocity, and hurt exits already stepped gravity; offset physics_air_input's step
                when(_hurt_handoff(c), [V.vy.change(48 / 256 * V.s3k_last_gravity)]), AGE.set(0),
            ]),
            when((ROW > 0) & interrupted, reset()), PENDING.set(recovered),
            when(PENDING, [SPEED.set(0)]),
            V.obj_controlled.set((ROW > 0) & ~PENDING), V.obj_tunnel.set(ROW),
            V.obj_tunnel_previous.set(ROW * _touchless(c)),
        ]),
        procedure('s3k_controlled_tick', ride, label='move the rider',
                  comment='Each rider tracks their own route. A hub can catch an airborne rider immediately, '
                          'then waits for that rider to leave its box before catching them again.'),
    ]}


def sidekick_move(c, normal):
    return [
        # refresh obj_tunnel_previous every pass so release or off-screen catch-up clears it immediately
        call('s3k_machinery_controlled'),
        when(V.obj_controlled, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'), call('s3k_controlled_tick'),
            call('s3k_char_carried_pose'),
        ], else_=normal),
    ]
