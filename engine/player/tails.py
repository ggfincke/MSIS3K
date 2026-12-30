# engine/player/tails.py
# tails' flight, swim, flying attack & animation behind the character seams (engine/player/characters.py)

from engine.core.blocks import V, broadcast, call, floor, held, when
from engine.player import super_forms
from engine.player.physics import abs_, clamp
from engine.player.tails_carry import CARRYING

# the animations tails.pose picks (tails_anim holds the index), each drawn from the catalog's tails_<name>
# detail: engine/NOTES.md#tails
ANIMS = ['idle', 'walk', 'run', 'roll', 'spindash', 'skid', 'push', 'duck', 'look_up', 'fly', 'fly_tired', 'swim',
         'swim_tired', 'hurt']
ANIM = {name: index for index, name in enumerate(ANIMS)}
# double_jump_property's $F0 (8 s), counted down on odd frames, so 480 ticks of flaps
FLIGHT_TIMER = (8 * 60) // 2

# tails' own record scalars w/ their initial values (tails_* ids), declared w/ the player's state so the swap keeps them
STATE = {
    # the flap (double_jump_flag's count: 1 gliding, 2 to $1F flapping)
    'tails_flap': 0,
    # the animation (an ANIMS index), its ticks & its speed phase
    'tails_anim': 0, 'tails_anim_ticks': 0, 'tails_anim_phase': 0,
    # the last tick's vertical speed & enemy chain, for a flying attack's bounce (Touch_EnemyNormal, Touch_Monitor)
    'tails_vy': 0, 'tails_chain': 0,
}

def _sk(c):
    return super_forms.enabled(c['view'].get('zoneId'))


def _inverted(c):
    return super_forms.inverted_zone(c['view'].get('zoneId'))


def _clear_solo_move():
    return [V.s3k_char_state.set(0), V.s3k_char_timer.set(0), V.s3k_char_attack.set(0), V.tails_flap.set(0)]


# Render_Sprites' on-screen bit, which Tails_Set_Flying_Animation's sounds need: inside the view by tails' $18 width
def _on_screen(view):
    dy = V.player_y - V.camera_y
    if super_forms.enabled(view.get('zoneId')):
        dy = dy - V.s3k_sidekick_fold_y * V.s3k_p2_pass
    return (abs_(V.player_x - V.camera_x) < view['halfWidth'] + 0x18) & (abs_(dy) < view['height'] / 2 + 0x18)


# Tails_Set_Flying_Animation's sounds: sfx_Flying (sfx_FlyTired once the timer is out) every 16th frame on screen,
# none underwater
def _flight_sound(c):
    cadence = ((V.stage_ticks + 8) % 16).eq(0)
    return when(~V.in_water & cadence & _on_screen(c['view']), [
        when(V.s3k_char_timer > 0, [broadcast('sfx_char_fly')], else_=[broadcast('sfx_char_fly_tired')]),
    ])


# input uses local up for speed, but player and camera positions stay in world space
def _flight_ceiling(view):
    inset = view['height'] / 2 - 0x10
    ceiling = ~(V.player_y < V.s3k_cam_max_y + inset)
    if super_forms.inverted_zone(view.get('zoneId')):
        inverted = V.s3k_gravity < 0
        ceiling = (~inverted & ceiling) | (inverted & ~(V.player_y > V.s3k_cam_min_y - inset))
    return when(ceiling & (V.vy > 0), [V.vy.set(0)])


# Tails_Move_FlySwim: the timer counts down on odd frames; a flap lifts $20 a frame until he rises past $100 or the
# flag reaches $20, else he glides down at $8 a frame & a fresh press (rising at most $100, timer left) flaps again;
# the top bound's view top less $10 (Camera_min_Y_pos + $10) stops a rise
def _fly_swim(c):
    # underwater, a carry (the tails assist's s3k_assist 2, Flying_carrying_Sonic_flag) refuses the flap
    carry_sinks = V.in_water & V.s3k_assist.eq(CARRYING)
    return [
        when((V.stage_ticks % 2).eq(1) & (V.s3k_char_timer > 0), [V.s3k_char_timer.change(-1)]),
        when(~V.tails_flap.eq(1), [
            when(V.vy > 1, [V.tails_flap.set(1)], else_=[
                V.vy.change(0x20 / 256), V.tails_flap.change(1), when(V.tails_flap.eq(0x20), [V.tails_flap.set(1)]),
            ]),
        ], else_=[
            when(V.edge_z & ~(V.vy > 1) & (V.s3k_char_timer > 0) & ~carry_sinks, [V.tails_flap.set(2)]),
            V.vy.change(-8 / 256),
        ]),
        _flight_ceiling(c['view']),
    ]


# Tails_InputAcceleration_Freespace on the port's air steering (engine/player/physics.py _dash_or_steer), its apex drag
# (x_vel/32 while rising at most $400) & the air clamps
def _freespace():
    return [
        when(~V.input_axis.eq(0) & (V.vx * V.input_axis < V.s3k_air_cap * V.environment_speed), [
            V.vx.change(V.input_axis * (0.09 * V.s3k_speed_mul) * V.environment_speed),
        ]),
        when((V.vy > 0) & ~(V.vy > 4), [V.vx.change(0 - V.vx / 32)]),
        clamp('vx', -48, 48), clamp('vy', -24, 24), when(V.in_water & (V.vy < -12), [V.vy.set(-12)]),
    ]


# the bounce the port's physics_enemy_hit gives a flying tails (sonic's rebound, rolling) becomes the source's & the
# flight goes on: an enemy (its defeat counts on the chain) is Touch_EnemyNormal's $100 off the last tick's rise, or
# $100 up from a fall; a monitor is Touch_Monitor's negated y_vel
def _enemy_bounce():
    return when(V.rolling, [
        when(V.s3k_chain > V.tails_chain, [
            when(V.tails_vy > 0, [V.vy.set(V.tails_vy - 1)], else_=[V.vy.set(V.tails_vy + 1)]),
        ], else_=[V.vy.set(0 - V.tails_vy)]),
    ])


# s3k_char_tick's tails branch, run in place of the ground & air input while s3k_char_state > 0 (double_jump_flag):
# Tails_FlyingSwimming; a landing the seam missed or a scripted knockback drops the flight to the engine's own input
def tick(c):
    return [when(V.grounded | V.hurt_active, [
        call('s3k_char_clear'), when(V.grounded, [call('physics_ground_input')], else_=[call('physics_air_input')]),
    ], else_=[
        # the port's jump buffer would spend a flap's press as a jump on landing; the rom has no buffer, & a flying
        # tails never rolls, so the rebound's ball goes w/ its speed
        when(V.edge_z, [V.jump_buffer.set(0)]), _enemy_bounce(), V.rolling.set(0),
        *_fly_swim(c), *_freespace(), _flight_sound(c),
    ])]


# s3k_char_air_start's tails branch: the air press once no buffered jump fires (Tails_Test_For_Flight, from
# Tails_JumpHeight: a jump's press once he rises at most the cutoff; an enemy's rebound keeps player 1's jump). the cpu
# sidekick never flies on its own (Tails_CPU_idle_timer's second pad); flight unrolls him & arms the 8 s timer
def air_start(c):
    may_fly = V.edge_z & V.s3k_jumping & ~(V.vy > V.s3k_jump_cutoff) & V.s3k_p2_pass.eq(0)
    return [when(may_fly, [
        V.rolling.set(0), V.s3k_char_state.set(1), V.tails_flap.set(1), V.s3k_char_timer.set(FLIGHT_TIMER),
        V.jump_cut_possible.set(0), V.jump_buffer.set(0), _flight_sound(c),
    ])]


# s3k_char_after_steps' tails branch, after the tick's substeps: the bounce's record of the tick (Tails_Carry_Sonic
# is the tails assist's, engine/player/assist.py, after his pass)
def after_steps(c):
    return [
        when(V.s3k_char_state.eq(1) & ~V.in_water, [V.s3k_char_attack.set(2)], else_=[V.s3k_char_attack.set(0)]),
        V.tails_vy.set(V.vy), V.tails_chain.set(V.s3k_chain),
    ]


# Animate_Tails' frame rate for the speed animations: a walk or run frame per ($800 - |ground_vel|) >> 8 + 1 frames
# w/ speed shoes doubling the speed (status_secondary bit 7), the roll's from $400
def _phase_step(name):
    speed, limit = (abs_(V.ground_speed), 4) if name == 'roll' else (abs_(V.ground_speed) * V.s3k_speed_mul, 8)
    return when(speed < limit, [V.tails_anim_phase.change(1 / (floor(limit - speed) + 1))],
                else_=[V.tails_anim_phase.change(1)])


# animation name, restarted on a change as Animate_Tails' prev_anim test does; the walk & run are its one walk, so
# neither restarts the other
def _anim(name, *, step=None):
    same = V.tails_anim.eq(ANIM[name])
    if name in ('walk', 'run'):
        same = V.tails_anim.eq(ANIM['walk']) | V.tails_anim.eq(ANIM['run'])
    if step is None:
        step = _phase_step(name) if name in ('walk', 'run', 'roll') else []
    advance = [V.tails_anim_ticks.change(1), step]
    return when(same, [V.tails_anim.set(ANIM[name]), *advance], else_=[
        V.tails_anim.set(ANIM[name]), V.tails_anim_ticks.set(0), V.tails_anim_phase.set(0),
    ])


# the walk below $600 & the run above
def _walking():
    return when(abs_(V.ground_speed) * V.s3k_speed_mul < 6, [_anim('walk')], else_=[_anim('run')])


# Tails_Set_Flying_Animation's choice: fly or swim (underwater), each tired once the timer is out
def _flying():
    return when(V.in_water, [when(V.s3k_char_timer > 0, [_anim('swim')], else_=[_anim('swim_tired')])], else_=[
        when(V.s3k_char_timer > 0, [_anim('fly')], else_=[_anim('fly_tired')]),
    ])


# s3k_char_pose's tails branch, after the engine's pose & before the hurt pose overrides it: Tails_Move's duck & look
# up at a standstill, the spindash's rev, the roll, skid, push & walk (any speed) on the ground; flight, the roll or
# the walk (a fall off a ledge keeps anim 0) in the air
def pose(c):
    standing = when(held('down'), [_anim('duck')], else_=[
        when(held('up'), [_anim('look_up')], else_=[_anim('idle')]),
    ])
    ground = when(V.spin_charge > 0, [_anim('spindash')], else_=[when(V.rolling, [_anim('roll')], else_=[
        when(V.skid_active, [_anim('skid')], else_=[when(V.player_pose.eq('push'), [_anim('push')], else_=[
            when(V.ground_speed.eq(0), [standing], else_=[_walking()]),
        ])]),
    ])])
    air = when(V.s3k_char_state > 0, [_flying()], else_=[when(V.rolling, [_anim('roll')], else_=[_walking()])])
    return [when(V.hurt_active, [_anim('hurt')], else_=[when(V.grounded, [ground], else_=[air])])]


# s3k_char_carried_pose's tails branch, after a tick that ran no physics (a carrier, a hold, the results' lock): the
# animation follows the pose the carried tick left, so the results' stand is the idle (its victory), a ball the roll &
# anything else the walk, as his fall is
def carried_pose(c):
    pose = V.player_pose
    moving = _walking()
    if _sk(c):
        # scripted walk-ins clear ground_speed while setting player_pose 'run'
        moving = when(pose.eq('run') & V.ground_speed.eq(0),
                      [_anim('run', step=V.tails_anim_phase.change(0.5))], else_=[moving])
    anim = when(V.hurt_active, [_anim('hurt')], else_=[when(pose.eq('idle'), [_anim('idle')], else_=[
        when(V.rolling | pose.eq('roll') | pose.eq('jump'), [_anim('roll')], else_=[
            when(pose.eq('skid'), [_anim('skid')], else_=[moving]),
        ]),
    ])])
    if c['view'].get('zoneId') == 'flying-battery':
        charging = (V.fbz_cage_row > 0) & (V.spin_charge > 0) & ~V.hurt_active
        # loc_1534A clears prev_anim on each press, even at full charge
        anim = when(charging, [_anim('spindash'), when(V.edge_z, [V.tails_anim_ticks.set(0)])], else_=[anim])
    # loc_1384A clears double_jump_flag on every tick object_control holds him, so a ride ends his flight
    held = _sk(c)
    return [when(V.s3k_char_state > 0, _clear_solo_move()) if held else [], anim]


# s3k_char_landing's tails branch, at the end of s3k_air_landing: Tails_TouchFloor clears double_jump_flag
def landing(c):
    return [V.s3k_char_state.set(0), V.s3k_char_timer.set(0), V.s3k_char_attack.set(0), V.tails_flap.set(0)]


def _sync_clear_anim(c):
    # align tails_anim with the hurt, launch or reset that called s3k_char_clear so the same tick renders cleanly
    idle = [V.tails_anim.set(ANIM['idle']), V.tails_anim_ticks.set(0), V.tails_anim_phase.set(0)]
    moving = _walking()
    return [
        V.tails_vy.set(0), V.tails_chain.set(0),
        when(V.mode.eq('play') & V.hurt_active, [_anim('hurt')], else_=[
            when(V.rolling & (V.player_pose.eq('jump') | V.player_pose.eq('roll')), [_anim('roll')], else_=[
                when(V.mode.eq('play') & ~V.ground_speed.eq(0), [moving], else_=idle),
            ]),
        ]),
    ]


# s3k_char_clear's tails branch: a hit, launch, kill or reset drops tails' own move state
def clear(c):
    sync = _sync_clear_anim(c) if _sk(c) else []
    return [V.tails_flap.set(0), *sync]


# the flying attack's cone (s3k_char_attack 2) engine/objects/runtime.py attacking() ors in: Touch_Enemy's GetArcTan of tails
# from the enemy, less $20, under $40, so the enemy sits above him within 45 degrees of straight up; monitors take
# Touch_Monitor, which has no such test; c is the objects context
def attack_cone(c):
    dx, dy = V.obj_player_dx, V.obj_player_dy
    cone = (dy > 0) & ~(dx < 0 - dy) & (dx < dy)
    return cone & ~c['is']('monitor') if c['live']('monitor') else cone
