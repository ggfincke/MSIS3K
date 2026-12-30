# zones/flying-battery/objects/machinery.py
# move platforms on the simulation clock and resolve each rider in the engine's current player record

from engine.core.acts import dispatch_act
from engine.core.blocks import L, V, abs_, broadcast, call, cos, floor, procedure, sin, when
from engine.objects.kinds import oscillator, replace_collision
from engine.objects.rows import all_, damage, get, near, on_screen, put, touch
from engine.objects.runtime import over_top
from engine.objects.terrain import FLOOR, SIDE, object_sensor
from engine.player.characters import CHAR, P1, P2, source_radius
from engine.player.sidekick_ai import ROUTINE
from engine.player.tails import ANIM as TAILS_ANIM
from zones.flying_battery.objects import cages

TICK = V.fbz_clock
SUB = get('subtype')
HOME_X, HOME_Y = get('home_x'), get('home_y')
STANDING = V.obj_standing.eq(V.obj_i)
# AnPal_FBZ toggles one latch on the low frame byte's wrap
POWER = V.fbz_power.eq(1)
# spin_dash_flag outside a rev, one per player: 1 rolls w/o a jump or unroll, $81 also skips input & friction
FORCED_ROLL = 'fbz_forced_roll'
OSCILLATORS = {'fbz_osc_0a': oscillator(2, 0x20), 'fbz_osc_1e': oscillator(4, 0x40)}


def reach(row):
    extra = {'floating': 128, 'rotor': 128, 'snake': 512, 'launcher': 160, 'chain': 512,
             'magnet': 48, 'pendulum': 160, 'crane': 384, 'flame': 80, 'blocks': 64, 'screw-door': 128, 'cage-ride': 192,
             'piston': 320, 'missile': 320, 'wall-missile': 320, 'gapsule': 160, 'laser': 200}.get(row['kind'])
    if extra is None:
        return None
    return [row['home_x'] - row['width'] - extra, row['home_x'] + row['width'] + extra]


def _occupied(c):
    riding = STANDING & V.s3k_dead.eq(0)
    if c['chars']:
        return riding | (V.s3k_sidekick.eq(1) & V.s3k_p2_obj_standing.eq(V.obj_i))
    return riding


def _vertical_snap(direction, mask, radius, sign):
    return [
        V.s3k_sensor_x.set(get('x')), V.s3k_sensor_y.set(get('y') + sign * radius),
        V.s3k_sensor_direction.set(direction), V.s3k_sensor_mask.set(mask),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
        when(V.s3k_sensor_found, [put('y', get('y') + sign * V.s3k_sensor_distance), put('vy', 0)]),
    ]


def _magnetic_motion(platform):
    # MoveSprite2 then accel ($18 up / $58 down). snap cleanly to ceiling, floor or chain limit
    radius = 15 if platform else 10
    limit = HOME_Y + SUB * 16 - 32
    ceiling = _vertical_snap(2, SIDE, radius, 1)
    if platform:
        ceiling = [when(~(get('y') < limit), [
            put('y', limit), put('vy', 0),
            when(get('state').eq(0), [put('state', 1), broadcast('sfx_chain_tension')]),
        ], else_=ceiling)]
    return [
        put('y', get('y') + get('vy')),
        when(POWER, [
            put('vy', get('vy') + 0x18 / 256), *ceiling,
        ], else_=[
            put('state', 0) if platform else [],
            put('vy', get('vy') - 0x58 / 256), *_vertical_snap(0, FLOOR, radius, -1),
        ]),
    ]


def _snake_dir():
    # FBZSnake_ChangeDir (loc_3B652): pick $140/256 (1.25 px/tick) along x, else y, else both
    index = get('state')
    target_x, target_y = L.fbz_snake_x[index], L.fbz_snake_y[index]
    x_word, y_word = floor(get('x')), 0 - floor(0 - get('y'))
    return [
        when(~x_word.eq(target_x), [
            put('vx', 1.25 * (1 - 2 * (target_x < x_word))), put('vy', 0),
        ], else_=[
            when(~y_word.eq(target_y), [
                put('vx', 0), put('vy', 1.25 * (1 - 2 * (target_y < y_word))),
            ], else_=[put('vx', 1.25), put('vy', -1.25)]),
        ]),
    ]


def _snake(c):
    # only the initial wait skips collision. stop/restart at the route's end still supports riders
    first = L.fbz_snake_first[SUB + 1]
    index = get('state')
    target_x, target_y = L.fbz_snake_x[index], L.fbz_snake_y[index]
    x_word, y_word = floor(get('x')), 0 - floor(0 - get('y'))
    return [
        when(index.eq(0), [
            put('state', first + 1), put('timer', get('range') * 24),
            put('x', L.fbz_snake_x[first]), put('y', L.fbz_snake_y[first]),
            V.obj_new_x.set(L.fbz_snake_x[first]), V.obj_new_y.set(L.fbz_snake_y[first]),
            *_snake_dir(),
            when(get('timer') > 0, replace_collision(c, 0, 12, 12, solid=False)),
        ]),
        when(get('timer') > 0, [put('timer', get('timer') - 1)], else_=[
            when(~get('is_platform'), replace_collision(c, 1, 12, 12, solid=False)),
            when(get('timer') < 0, [put('timer', get('timer') + 1)], else_=[
                put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
                when(x_word.eq(target_x) & y_word.eq(target_y), [
                    put('state', index + 1),
                    when(L.fbz_snake_x[index].eq(-1), [
                        when(L.fbz_snake_y[index] > 0, [put('timer', 1 - L.fbz_snake_y[index])]),
                        put('state', first + 1),
                        # move.w writes whole pixels only, preserving the subpixel fraction
                        put('x', L.fbz_snake_x[first] + get('x') % 1),
                        put('y', L.fbz_snake_y[first] - (0 - get('y')) % 1),
                    ]),
                    *_snake_dir(),
                ]),
            ]),
        ]),
        # MvSonicOnPtfm carries riders by whole-pixel steps; keep obj_x/y exact for the path
        V.obj_new_x.set(get('x') - (floor(get('x')) - floor(V.obj_new_x))),
        V.obj_new_y.set(get('y') - (floor(0 - V.obj_new_y) - floor(0 - get('y')))),
    ]


def snakes(c):
    # distant segments tick here w/o touching obj_player_dx/dy; nearby ones move in machineryMotion after
    # runtime.py remembers obj_new_x/y so Act 1-only builds still compute carry dx/dy
    return [c['onKind']('snake', [when(~near(800, 560), [call('fbz_snake_step')])])]


def auto_spins_loaded(c):
    # stamp loaded auto-spin rows during objects_motion so afterPlayers checks them once both players move
    return [c['onKind']('auto-spin', [put('contact_tick', V.stage_ticks)])] if c['live']('auto-spin') else []


def _press():
    bit = get('range')
    return [
        when((floor(V.fbz_switches / bit) % 2).eq(0), [V.fbz_switches.change(bit), broadcast('sfx_switch')]),
        put('frame', 1),
    ]


def _button(c):
    # all FBZ buttons are momentary. only the pressed button clears its bit on release
    bit = get('range')
    return [when(_occupied(c), _press(), else_=[
        when(get('frame').eq(1), [
            when((floor(V.fbz_switches / bit) % 2).eq(1), [V.fbz_switches.change(0 - bit)]),
            put('frame', 0),
        ]),
    ])]


def _door():
    # loc_3BC72 -> loc_3BC92: once triggered, finish opening to 128 even after the momentary button releases
    progress, direction = get('state'), 1 - 2 * (floor(SUB / 16) % 2)
    opened = (floor(V.fbz_switches / get('range')) % 2).eq(1)
    spin = direction * (2 * (SUB > 31) - 1)
    return [
        when((opened | (progress > 0)) & (progress < 128), [
            when(progress.eq(0), [broadcast('sfx_door_open')]), put('state', progress + 1),
        ]),
        when(SUB < 32, [put('y', HOME_Y - direction * get('state') / 2)],
             else_=[put('x', HOME_X + direction * get('state') / (2 - (SUB > 63)))]),
        put('frame', get('home_frame') + (spin * floor(get('state') / 2)) % 4),
    ]


def _launcher():
    # state 0: ready/accelerating, 1: 1-tick launch pulse for both riders, 2: returning without relaunch
    time = get('timer')
    return [
        when(get('state').eq(1), [put('state', 2)], else_=[
            when(time > 0, [
                when(time > 1, [put('x', get('x') + get('vx'))]),
                when(time > 8, [put('vx', get('vx') * 2)]),
                put('timer', time - 1),
                when(get('timer').eq(0), [put('state', 1)]),
            ], else_=[
                when(get('state').eq(2), [
                    put('x', get('x') - get('flip')),
                    when((get('x') - HOME_X) * get('flip') < 1, [put('state', 0), put('x', HOME_X), put('vx', 0)]),
                ]),
            ]),
        ]),
    ]


def _floating_lift(c):
    # loc_3A692..loc_3A740: idle bob -> finish half-cycle -> accel/decel vertical lift -> bob at new height
    target = (SUB % 16) * 2 + 39
    bob_step = [put('timer', (get('timer') + 1) % 256)]
    lift_y = HOME_Y - get('flip') * floor(get('vy') / 64)
    accel = [
        put('vx', get('vx') + 4), put('vy', get('vy') + get('vx')),
        when(~(floor(get('vy') / 256) < target), [put('state', 3)]),
        put('y', lift_y),
    ]
    decel = [
        put('vx', get('vx') - 4), put('vy', get('vy') + get('vx')),
        put('y', lift_y), when(get('vx').eq(0), [put('state', 4)]),
    ]
    return [
        when(get('state').eq(0) & _occupied(c), [put('state', 1)]),
        when(get('state').eq(0), [
            put('y', HOME_Y - floor(8 * sin(get('timer') * 360 / 256))), *bob_step,
        ], else_=[
            when(get('state').eq(1), [
                when((get('timer') % 128).eq(0), [put('timer', 0), put('state', 2), *accel],
                     else_=[put('y', HOME_Y - floor(8 * sin(get('timer') * 360 / 256))), *bob_step]),
            ], else_=[
                when(get('state').eq(2), accel, else_=[
                    when(get('state').eq(3), decel, else_=[
                        put('y', lift_y - floor(8 * sin(get('timer') * 360 / 256))), *bob_step,
                    ]),
                ]),
            ]),
        ]),
    ]


def _floating(c):
    # off_3A56C: 0x00 bob +-8, 0x10/0x20 vertical osc, 0x30/0x38 radius-64 circle, 0x4X standing vertical lift
    osc0a = L.fbz_osc_0a[TICK % len(OSCILLATORS['fbz_osc_0a']) + 1]
    osc1e = L.fbz_osc_1e[TICK % len(OSCILLATORS['fbz_osc_1e']) + 1]
    orbit = (TICK * get('flip') + (SUB % 16) * 16) * 360 / 256
    return [
        put('frame', floor(TICK / 2) % 3),
        when(SUB < 16, [
            put('y', HOME_Y - floor(8 * sin(get('timer') * 360 / 256))), put('timer', (get('timer') + 1) % 256),
        ], else_=[
            when(SUB < 32, [put('y', HOME_Y - get('flip') * (osc0a - 32))], else_=[
                when(SUB < 48, [put('y', HOME_Y - get('flip') * (osc1e - 64))], else_=[
                    when(SUB < 64, [
                        put('x', HOME_X + floor(64 * sin(orbit))), put('y', HOME_Y - floor(64 * cos(orbit))),
                    ], else_=_floating_lift(c)),
                ]),
            ]),
        ]),
    ]


def _piston():
    # Obj_FBZPiston (loc_3C2A6): linear 2 px/tick horizontal triangle wave left to home_x - sub*8
    limit = SUB * 8
    return [
        when(get('state').eq(0), [
            put('timer', get('timer') + 2),
            when(~(get('timer') < limit), [put('timer', limit), put('state', 1)]),
        ], else_=[
            put('timer', get('timer') - 2),
            when(~(get('timer') > 0), [put('timer', 0), put('state', 0)]),
        ]),
        put('x', HOME_X - get('timer')),
    ]


def _retracting_spring(c):
    # sub_23AB8: 8 px/tick across 32 px with 60-tick holds at each end
    return [
        when(get('timer') > 0, [
            put('timer', get('timer') - 1),
            when(get('timer').eq(0) & on_screen(c, 16, 16), [broadcast('sfx_spike_move')]),
        ], else_=[
            when(get('vy') > 0, [
                put('vx', get('vx') - 8),
                when(get('vx') < 0, [put('vx', 0), put('vy', 0), put('timer', 60)]),
            ], else_=[
                put('vx', get('vx') + 8),
                when(~(get('vx') < 32), [put('vx', 32), put('vy', 1), put('timer', 60)]),
            ]),
        ]),
        put('y', HOME_Y - get('vx')),
    ]


def _trap():
    # loc_3CB66 & Ani_FBZTrapSpring: open down (frame 0) when player is below, shut flat (frame 2) when above
    return [
        when(V.obj_player_dy > 31, [when(get('state').eq(0), [put('state', 1), put('timer', 4)])]),
        when(V.obj_player_dy < -16, [when(get('state').eq(1), [put('state', 0), put('timer', 4)])]),
        when(get('timer') > 0, [put('timer', get('timer') - 1), put('frame', 1)],
             else_=[put('frame', 2 - 2 * get('state'))]),
    ]


def _chain(c):
    # Obj_FBZChainLink (loc_3A84C): extend while an unhurt rider still holds this chain, else wind back
    length = get('state')
    p1_held = all_(
        V.fbz_cage_row.eq(V.obj_i), V.obj_controlled, ~V.hurt_active,
        ~V.obj_boss_controlled, V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0), V.s3k_dead.eq(0),
    )
    held = p1_held
    if c['chars']:
        p2_held = all_(
            V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(4),
            P2.fbz_cage_row.eq(V.obj_i), P2.obj_controlled, ~P2.hurt_active,
            ~P2.obj_boss_controlled, P2.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0),
        )
        held = p1_held | p2_held
    return [when(SUB < 128, [
        put('timer', 0),
        when(held, [when(length < SUB * 8, [put('state', length + 2)])],
             else_=[when(length > 0, [put('state', length - 2)])]),
        put('y', HOME_Y - length), put('frame', floor(length / 16) + (length > 0)),
    ])]


def elevators(c):
    # loc_3CA20 launches immediately on load and then every 96 ticks, even beyond the player's near box
    age = get('timer')
    passing = (age > 0) & ~(age > SUB * 8)
    return [c['onKind']('elevator', [
        when(get('state').eq(0), [put('state', 1), put('timer', 0 - get('range') * 96)]),
        put('timer', age + 1),
        # at exact multiples of 96 the old car retires on the same tick its slot launches again
        when(age > floor((SUB + 11) / 12) * 96, [*replace_collision(c, 0, 48, 16), put('timer', 1)]),
        put('visible', passing * 1),
        when(get('visible'), [
            when(age.eq(1), [V.obj_new_y.set(HOME_Y)]),
            put('y', HOME_Y + get('flip') * age), V.obj_player_dy.set(get('y') - V.player_y),
        ]),
        when(~get('is_platform').eq(get('visible')), replace_collision(c, passing, 48, 16, solid=False)),
    ])]


def _exit_door():
    # lock 2 skips both contact passes. test player one's rolling centre against the live $d7 box here
    dy = V.obj_player_dy - (14 - V.collision_radius)
    hit = (abs_(V.obj_player_dx) < 16) & (abs_(dy) < 19)
    return [when(V.fbz_phase.eq(8), [
        when(get('state').eq(0) & V.rolling & hit, [
            put('state', 1), V.fbz_breached.set(1), V.player_x.change(-8), broadcast('sfx_floor_thump'),
        ]),
        when(get('state'), [
            put('x', get('x') + 8), put('y', get('y') + get('vy')), put('vy', get('vy') - 0.125),
        ]),
    ])]


def motion(c):
    on = c['onKind']
    parent = get('parent')
    angle = TICK * 2.8125 * get('flip')
    radius = get('range')
    # all eleven FBZ placements have timing nibble 9, selecting a 512 tick period and 120 tick hold
    phase = (TICK + floor(SUB / 16) * 32) % 512
    solid = (phase > 5) & (phase < 127)
    height = get('y', parent) - get('home_y', parent)
    chain = floor((height + 24) / 32) + 1
    return [
        on('floating', _floating(c)), on('launcher', _launcher()),
        on('magnet', [
            when(SUB.eq(0), _magnetic_motion(False)),
            when(SUB.eq(128), [
                put('visible', POWER * 1), put('frame', 1 + TICK % 4),
                when(POWER & (TICK % 16).eq(0) & on_screen(c, 48, 8), [broadcast('sfx_magnetic_spike')]),
            ]),
            when(SUB.eq(129), [put('visible', POWER * (TICK % 2))]),
        ]),
        on('magnetic-platform', _magnetic_motion(True)),
        on('magnet-chain', [
            put('visible', (chain > radius) * 1),
            put('y', get('y', parent) + 8 - 32 * radius),
            put('frame', 2 - ((radius.eq(chain - 1)) & (((height - 8) % 32) < 16))),
        ]),
        on('chain', _chain(c)),
        on('snake', [call('fbz_snake_step')]),
        on('rotor', [put('x', HOME_X + radius * cos(angle / 2)),
                     put('y', HOME_Y - radius * sin(angle / 2))]),
        on('disappearing', [put('visible', (phase < 133) * 1), put('frame', 1 - solid),
                            *replace_collision(c, solid, 16, 17, solid=False)]),
        on('button', _button(c)), on('screw-door', _door()),
        on('blocks', [
            when((V.obj_player_dy > 31) & (get('state') < (SUB % 16) * 16), [put('state', get('state') + 8)]),
            when((V.obj_player_dy < -40) & (get('state') > 0), [put('state', get('state') - 8)]),
            put('x', HOME_X + get('state') * get('flip')),
        ]),
        on('piston', _piston()),
        on('bridge', [when(get('state') > 0, [
            put('state', get('state') + 1),
            when(get('state').eq(9), [broadcast('sfx_collapse')]),
            when(get('state') > 8, [put('vy', get('vy') - 0.21875), put('y', get('y') + get('vy'))]),
            when(get('state') > 90, [put('active', 0)]),
        ])]),
        on('retracting-spring', _retracting_spring(c)),
        on('plunger', [put('frame', 5 + 7 * (get('cooldown') > 0))]),
        on('trap', _trap()),
        on('exit-hall', [put('visible', (V.fbz_phase > 6) * 1)]),
        on('exit-door', _exit_door()),
    ]


def rider_span(row):
    # SolidObjectFull_1P keeps riders to the side face so the last three pixels can't shove them off the lip
    return over_top(get('x', row), get('width', row) + V.collision_radius)


def _release_at_floor():
    # SonicOnObjHitFloor uses the rider's path at the center of the feet. its distance zero is a pixel above the face
    # & any depth inside the floor reads negative, so both let him go
    return [
        V.s3k_sensor_x.set(V.player_x), V.s3k_sensor_y.set(V.player_y - V.collision_radius),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(FLOOR),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(1), call('s3k_sensor'),
        when(V.s3k_sensor_found | V.s3k_sensor_origin_inside, [V.obj_standing.set(0), V.grounded.set(0)]),
    ]


def _offset_side(x, span):
    # loc_1E042 leaves the speed alone while the edges only touch
    side = 1 - 2 * (V.player_x < x)
    return [
        V.player_x.set(x + side * span),
        when((V.obj_solid_ox > 0) & ~(V.vx * side > 0), [V.vx.set(0), V.ground_speed.set(0)]),
        V.s3k_push_side.set(0 - side), V.homing_active.set(0),
    ]


def _offset_bottom(c, bottom, side):
    # loc_1E126 pushes a shallow overlap sideways before it can crush a grounded rider
    cause = V.s3k_death_cause.set('crush')
    return when(V.grounded & ~(V.vy > 0), [
        when(V.vy.eq(0), [when(V.obj_solid_ox < 16, side, else_=[
            V.obj_current_kind.set(get('kind', V.obj_platform_row)),
            V.obj_current_kind_id.set(get('kind_id', V.obj_platform_row)),
            call('physics_respawn'), when(V.s3k_p2_pass.eq(0), [cause]) if c['chars'] else cause,
        ])]),
    ], else_=[
        V.player_y.set(bottom - V.collision_radius), V.vy.set(0), V.homing_active.set(0),
        when(~V.grounded, [V.ground_speed.set(0)]),
    ])


def _offset_hit(c, land, *, x=None):
    # loc_1DE8C and loc_1DECE measure from the shifted center. loc_1DFFE favors a side on equal penetration
    row, top = V.obj_platform_row, V.obj_platform_top
    x = get('x', row) if x is None else x
    width, depth = get('width', row), 2 * get('top', row)
    span = width + 11
    ox, oy, distance = V.obj_solid_ox, V.obj_solid_oy, V.obj_solid_dy
    total = depth + 2 * V.collision_radius
    side = _offset_side(x, span)
    return [
        distance.set(top + V.collision_radius + 4 - V.player_y),
        when(~(distance < 0) & (distance < total), [
            ox.set(span - abs_(V.player_x - x)), oy.set(distance),
            when(distance > total / 2, [oy.set(total + 4 - distance)]),
            when((ox > oy) | ~(oy > 4), [
                when(distance > total / 2, [_offset_bottom(c, top - depth, side)], else_=[
                    when(all_(distance < 16, over_top(x, width), ~(V.vy > 0)), [top.change(1), land]),
                ]),
            ], else_=side),
        ]),
    ]


def _snake_contact(c):
    # SolidObjectFull ($17, $C, $D): initial collision uses the 12 px box; standing & landing put feet 13 px up
    row, top = V.obj_platform_row, V.obj_platform_top
    land = call('s3k_platform_land')
    x, y = floor(get('x', row)), 0 - floor(0 - get('y', row))
    riding = V.obj_standing.eq(row)
    return [
        when(riding, [
            when(V.s3k_step_was_grounded & ~(V.vy > 0) & over_top(x, 23), [
                top.set(y + 13), land,
            ], else_=[
                V.obj_standing.set(0),
                when(~V.s3k_ground_attached, [V.grounded.set(0)]),
            ]),
        ], else_=[
            when(over_top(x, 23), [
                top.set(y + 12), *_offset_hit(c, land, x=x),
            ]),
        ]),
    ]


def platform_procedures(c):
    row, top = V.obj_platform_row, V.obj_platform_top
    land = call('s3k_platform_land')
    x, width = get('x', row), get('width', row)
    riding = V.obj_standing.eq(row)
    elevator = c['rowIs']('elevator', index=row)
    # the child only inherits travel direction. its slope always rises to the right
    sample = floor((V.player_x - x + 59) / 2) + 1
    height = [top.change(get('top', row) + 1)]
    release = []
    if c['has'](2):
        height = [when(elevator, [top.set(get('y', row) + L.fbz_elevator_height[sample])], else_=height)]
        release = [when(riding & elevator & (get('flip', row) < 0), _release_at_floor())]
    procs = [procedure('fbz_platform_contact', [
        when(over_top(x, width + 11), [
            *height,
            when(riding & V.s3k_step_was_grounded & ~(V.vy > 0), [land], else_=[
                when(riding, [V.obj_standing.set(0)]), *_offset_hit(c, land),
            ]),
            *release,
        ], else_=[when(riding, [V.obj_standing.set(0), V.grounded.set(0)])]),
    ], label='check airship platform faces',
        comment='The solid sits above the spinning blades. Elevator cars read a height every two pixels '
                'and let go when a descending rider reaches the floor.')]
    if c['live']('snake'):
        procs.append(procedure('fbz_snake_step', _snake(c), label='advance snake platform',
                               comment='Step a snake segment by 1.25 px and turn on whole-pixel corners, '
                                       'preserving subpixels.'))
        procs.append(procedure('fbz_snake_contact', _snake_contact(c), label='check snake platform faces',
                               comment='Resolve snake solids with the 12 px box and place riders 13 px above '
                                       'the whole-pixel center.'))
    if c['live']('auto-spin'):
        procs.extend(_auto_spin_procedures(c))
    return procs


def _button_contact(land):
    # SolidObjectTop accepts feet from three pixels above the face through twelve below
    row, top = V.obj_platform_row, V.obj_platform_top
    standing = V.obj_standing.eq(row)
    feet = V.player_y - V.collision_radius
    return when(over_top(get('x', row), 16) & ~(V.vy > 0), [
        when(standing & V.s3k_step_was_grounded, [land], else_=[
            when(~(feet > top + 3) & (feet > top - 13), [top.change(1), land]),
        ]),
    ], else_=[when(standing, [V.obj_standing.set(0)])])


def top_contact(c, ordinary, land):
    row = V.obj_platform_row
    riding = V.obj_standing.eq(row) & V.s3k_step_was_grounded
    on_top = (V.previous_y - V.collision_radius).eq(V.obj_platform_top)
    # SolidObjectTop (MvSonicOnPtfm) snaps a standing deck rider back to the face even after a 4 px curl drop
    deck_ride = when(riding & c['rowIs']('deck', index=row), [
        when(over_top(get('x', row), get('width', row) + 8) & ~(V.vy > 0), [land], else_=[V.obj_standing.set(0)]),
    ], else_=[ordinary]) if c['live']('deck') else ordinary
    fallback = when(riding & c['rowIs']('gapsule', 'boss-button', 'flame', index=row), [
        when(on_top & rider_span(row) & ~(V.vy > 0), [land], else_=[V.obj_standing.set(0)]),
    ], else_=[deck_ride])
    if c['live']('snake'):
        fallback = when(c['rowIs']('snake', index=row), [
            when(get('active', row) & V.s3k_dead.eq(0), [call('fbz_snake_contact')]),
        ], else_=[fallback])
    return when(c['rowIs']('floating', 'magnetic-platform', 'elevator', index=row), [
        when(get('active', row) & V.s3k_dead.eq(0), [call('fbz_platform_contact')]),
    ], else_=[when(c['rowIs']('button', index=row), [
        when(get('active', row) & V.s3k_dead.eq(0), [_button_contact(land)]),
    ], else_=[fallback])])


def _spring(power, plane=False):
    # clear obj_standing on launch and omit cooldown gating so both riders can launch on the same tick
    swap = [
        when((floor(SUB / 4) % 4).eq(1), [V.s3k_collision_plane.set(0)]),
        when((floor(SUB / 4) % 4).eq(2), [V.s3k_collision_plane.set(1)]),
    ] if plane else []
    return [when(STANDING, [
        put('cooldown', 12), V.obj_standing.set(0), V.launch_vy.set(power),
        V.launch_vx.set(V.vx), V.launch_preserve_vx.set(1),
        call('physics_launch'), V[FORCED_ROLL].set(0), *swap, broadcast('sfx_spring'),
    ])]


def _ride():
    return [
        when(STANDING & get('state').eq(0), [
            when(get('timer').eq(0), [put('timer', 12), put('vx', get('flip')), broadcast('sfx_floor_launcher')]),
            V.player_x.set(get('x') + get('flip') * 4), V.vx.set(get('vx')),
            V.ground_speed.set(V.vx), V.facing.set(get('flip')),
        ]),
        when(STANDING & get('state').eq(1), [
            V.vx.set(16 * get('flip')), V.vy.set(0), V.grounded.set(0), V.obj_standing.set(0),
            V.rolling.set(0), V.facing.set(get('flip')), V.player_pose.set('run'),
        ]),
    ]


def _end_char_move(player, live):
    # loc_13872 & loc_165BE dispatch airborne rolling characters to spin freespace instead of flight or glide
    if live:
        return [when(V.s3k_char_state > 0, [
            when(V.s3k_char.eq(CHAR['knuckles']) & V.s3k_char_state.eq(3) & V.move_lock.eq(1), [V.move_lock.set(0)]),
            call('s3k_char_clear'), V.s3k_jumping.set(0), V.jump_cut_possible.set(0),
        ])]
    # P2 is always tails; clear active flight scalars directly without swapping the live record
    return [when(player.s3k_char_state > 0, [
        player.s3k_char_state.set(0), player.s3k_char_timer.set(0), player.s3k_char_attack.set(0),
        player.tails_flap.set(0), player.tails_vy.set(0), player.tails_chain.set(0),
        player.s3k_jumping.set(0), player.jump_cut_possible.set(0),
    ])]


def _spin_crossing(player, latch, radius, chars, *, live=True):
    """Seed one player's side latch, then force or free his roll as he crosses inside the 32 px box.

    The latch holds 1 left of or above the line, 2 right of or below it, & 0 until the row loads. It follows him
    outside the box too, so coming back on the other side is no crossing.
    """
    side, level = get(latch), SUB.eq(4)
    # source y is the centre at his real radius & grows downward. its whole pixels put the line itself past
    x = player.player_x - get('x')
    y = player.player_y - player.collision_radius + radius - get('y')
    past = (level & ~(y > 0)) | (~level & ~(x < 0))
    beyond = (level & ~(y > -1)) | (~level & ~(x < 1))
    inside = (level & over_top(0, 32, x)) | (~level & (y > -32) & ~(y > 32))
    # loc_1E9C0 writes y_radius $E & adds 5 to y_pos for every character, dropping tails' 15 px feet 4 px
    tails_curl = [when(player.s3k_char.eq(CHAR['tails']), [
        player.player_y.change(-4),
        when(~player.hurt_active, [
            player.tails_anim.set(TAILS_ANIM['roll']),
            player.tails_anim_ticks.set(0), player.tails_anim_phase.set(0),
        ]),
    ])] if chars else []
    curl = [
        *(_end_char_move(player, live) if chars else []),
        *tails_curl,
        player.rolling.set(1),
        when(~player.hurt_active & player.obj_player_pose.eq(''), [
            when(player.grounded, [player.player_pose.set('roll')], else_=[player.player_pose.set('jump')]),
        ]),
        broadcast('sfx_roll'),
    ]
    enter = [
        player[FORCED_ROLL].set(1 + 128 * (SUB > 127)),
        when(~level, [player.ground_speed.set(5.5 * get('flip'))]),
        when(~player.rolling, curl),
    ]
    # Obj_AutoSpin seeds w/ a strict test & then runs the ordinary one, so a load on the line fires at once
    seed = when(side.eq(0), [put(latch, 1 + beyond)])
    return seed, when(~side.eq(1 + past), [
        put(latch, 1 + past),
        when(inside, [when((2 * past - 1).eq(get('flip')), enter, else_=[player[FORCED_ROLL].set(0)])]),
    ])


def _auto_spin_procedures(c):
    body = [*_spin_crossing(P1, 'state', source_radius(c['chars']), c['chars'], live=True)]
    if c['chars']:
        # Obj_AutoSpin seeds P2 on load even during fly-in, then skips crossing tests while Tails_CPU_routine == 4
        seed_p2, cross_p2 = _spin_crossing(P2, 'timer', 15 - P2.rolling, True, live=False)
        body.append(when(V.s3k_sidekick > 0, [
            seed_p2, when(~V.s3k_cpu_routine.eq(ROUTINE['fly_in']), [cross_p2]),
        ]))
    return [
        procedure('fbz_auto_spin_row', body, label='check auto-spin row',
                  comment='Run after both players and Tails carry move (Process_Sprites order). '
                          'Seeds P2 on load and skips P2 crossings during fly-in routine 4.'),
        procedure('fbz_auto_spins', _walk_auto_spins(c, 'fbz_auto_spin_row'), label='check auto-spin crossings',
                  comment='Walk active auto-spin rows in the live object window after both players move.'),
    ]


def _walk_auto_spins(c, proc_name):
    def each_act(act):
        first, last = c['spans'][act]['objects']
        rows = [i for i in range(first, last + 1) if c['rows'][i - 1]['kind'] == 'auto-spin']
        return [when(get('contact_tick', row).eq(V.stage_ticks) & get('active', row).eq(1), [
            V.obj_i.set(row), call(proc_name),
        ]) for row in rows]

    if len(c['acts']) == 1:
        return each_act(c['acts'][0])
    return dispatch_act(c['acts'], each_act)


def clear_fly_in(chars):
    # loc_13D4A & Tails_Catch_Up_Flying clear P2's spin_dash_flag immediately on entering fly-in (routine 4)
    return [when(V.s3k_sidekick.eq(2) & V.s3k_cpu_routine.eq(ROUTINE['fly_in']), [
        P2[FORCED_ROLL].set(0),
    ])] if chars else []


def free_arrival(chars):
    # also guard direct arrival from fly-in if P2 enters follow without a prior fly-in tick
    return [when(V.s3k_p2_pass & V.s3k_sidekick_was.eq(2), [V[FORCED_ROLL].set(0)])] if chars else []


def clear_up_spring():
    # Obj_Spring_Up (sub_22F98) clears spin_dash_flag; horizontal, downward and diagonal springs do not
    return [when(~V.launch_spring_horizontal & V.launch_vx.eq(0) & (V.launch_vy > 0), [V[FORCED_ROLL].set(0)])]


def contact(c):
    on = c['onKind']
    return [
        on('spikes', [when(SUB.eq(3) & V.grounded & (V.input_axis > 0) & (V.obj_player_dx > 0)
                            & near(get('width') + V.collision_radius + 3, 20) & (get('x') < HOME_X + 32), [
            when(get('timer') > 0, [put('timer', get('timer') - 1)], else_=[
                put('x', get('x') + 1), put('timer', 16), V.player_x.change(1),
            ]),
        ])]),
        on('launcher', _ride()), on('plunger', _spring(10)), on('trap', _spring(16 - 3 * SUB)),
        on('retracting-spring', _spring(16, plane=True)),
        on('bridge', [when(STANDING & get('state').eq(0), [put('state', 1)])]),
        on('button', [when(STANDING & V.grounded, _press())]),
        on('floating', [when(touch(20, 16) & (V.obj_player_dy > -4), damage())]),
        on('magnetic-platform', [when(touch(20, 8) & (V.obj_player_dy > 0), damage())]),
        *cages.contact(c),
        on('rotor', [when(get('frame').eq(1) & touch(16, 16), damage())]),
    ]
