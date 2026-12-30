# zones/hidden-palace/events/route.py
# advance scene time once per simulation tick and release both players at the end of each carry

from engine.core.blocks import V, call, when
from engine.player import assist
from engine.player.characters import MODE, P1, P2
from engine.player.tails import ANIM

ENTRANCE, LIFT, HALL, DUEL, DIZZY, CHASE, THEFT, PURSUIT, SHOCK, FALL, GALLERY, EXIT, LEAVING = range(13)
PHASE, TIME = V.hpz_phase, V.hpz_time
KX, KY, POSE = V.hpz_knuckles_x, V.hpz_knuckles_y, V.hpz_pose
KNUCKLES = V.s3k_character.eq(MODE['knuckles'])
DUO = V.s3k_character.eq(MODE['sonic_tails'])


def enter(phase):
    return [PHASE.set(phase), TIME.set(0)]


def _valid_jump():
    # keep a plain airborne jump cuttable, but never preserve flight, carry, dashes or shield moves
    return (
        ~V.grounded & ~V.hurt_active & ~V.obj_controlled & ~V.obj_boss_controlled
        & ~V.s3k_assist.eq(assist.CARRYING) & ~V.s3k_jumping.eq(0)
        & V.s3k_char_state.eq(0) & V.tails_flap.eq(0)
        & V.air_dash_ticks.eq(0) & V.dash_recovery_ticks.eq(0) & V.air_boost_ticks.eq(0)
        & V.homing_active.eq(0) & V.stomp_active.eq(0) & V.s3k_shield_action.eq(0)
        & V.s3k_drop_armed.eq(0) & V.s3k_drop_ready.eq(0)
    )


def lock_controls(*, keep_jump=False):
    # a flight, assist or air move must yield to gravity while we wait for touchdown
    clear = [call('s3k_cancel_air_moves'), call('s3k_char_clear'), V.s3k_jumping.set(0)]
    if not keep_jump:
        return [assist.drop(), V.s3k_ctrl_locked.set(1), V.move_lock.set(0), *clear, V.coyote_ticks.set(0)]
    # loc_45ca2 clears input without clearing jumping, so Sonic_JumpHeight still caps the next rise
    keep = [
        V.s3k_drop_charge.set(0), V.s3k_spring_down_pending.set(0), V.s3k_shield_ticks.set(0),
        V.boost_active.set(0), V.s3k_boost_direction.set(0), V.jump_buffer.set(0),
    ]
    return [
        when(_valid_jump(), keep, else_=clear),
        assist.drop(), V.s3k_ctrl_locked.set(1), V.move_lock.set(0), V.coyote_ticks.set(0),
    ]


def hold_partner():
    # scripted tails skips the physics tick that normally counts down the hurt blink
    return [
        V.s3k_sidekick.set(3), P2.s3k_char_state.set(0), P2.s3k_char_timer.set(0),
        P2.s3k_char_attack.set(0), P2.tails_flap.set(0), P2.rolling.set(0),
        P2.spin_charge.set(0), P2.hurt_active.set(0), P2.invulnerable_ticks.set(0),
        P2.vx.set(0), P2.vy.set(0), P2.ground_speed.set(0), P2.obj_standing.set(0),
        P2.s3k_player_hold.set(0), P2.obj_player_pose.set(''), P2.player_pose.set('idle'),
        P2.tails_anim.set(ANIM['idle']), P2.tails_anim_ticks.set(0),
    ]


def hold_players():
    # the hold skips the physics tick that ends a skid, & a stale one draws its brake & dust over every scripted pose
    return [
        when(DUO, [call('hpz_hold_partner')]), V.skid_active.set(0), V.skid_ticks.set(0),
        V.s3k_transition_lock.set(2), V.obj_standing.set(0),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0), V.spin_charge.set(0),
        V.surface_angle.set(0), V.grounded.set(0), V.player_pose.set('idle'),
    ]


def capture():
    return [*lock_controls(), *hold_players()]


def _tails_pose(player):
    ball = player.player_pose.eq('jump') | player.player_pose.eq('roll')
    return [
        player.tails_anim_ticks.set(TIME), player.tails_anim_phase.set(TIME / 2),
        when(ball, [player.tails_anim.set(ANIM['roll'])], else_=[
            when(player.player_pose.eq('run'), [player.tails_anim.set(ANIM['run'])],
                 else_=[player.tails_anim.set(ANIM['idle'])]),
        ]),
        when(V.s3k_look_state.eq(1), [player.tails_anim.set(ANIM['look_up'])]),
    ]


def script_players():
    # the player's swing outlasts the beam. release before copying the scripted pose to a live partner
    held = V.s3k_transition_lock.eq(2)
    return [
        when(held & PHASE.eq(HALL) & (TIME > 0), [call('hpz_float')]),
        when(held, [
            when(DUO, [
                when(PHASE < EXIT, [
                    P2.player_x.set(V.player_x - 24), P2.player_y.set(V.player_y),
                    P2.s3k_player_hold.set(V.s3k_player_hold), P2.player_pose.set(V.player_pose),
                ]),
                P2.obj_player_pose.set(''), P2.surface_angle.set(0), P2.facing.set(V.facing), *_tails_pose(P2),
            ]),
            when(V.s3k_character.eq(MODE['tails']), _tails_pose(P1)),
        ]),
    ]


def release(*, running=False):
    speed = 3 if running else 0
    return [
        V.s3k_transition_lock.set(0), V.s3k_ctrl_locked.set(0), V.s3k_player_hold.set(0), V.obj_controlled.set(0),
        V.grounded.set(int(running)), V.rolling.set(0), V.player_pose.set('run' if running else 'idle'),
        V.vx.set(speed), V.ground_speed.set(speed), V.vy.set(0),
        V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
        when(DUO, [V.s3k_sidekick.set(1), call('s3k_sidekick_spawn'), V.s3k_cpu_seen_tick.set(-1)]),
    ]


def transfer():
    return [*enter(LEAVING), V.s3k_music_override.set(''), call('s3k_start_new_level')]


def rest():
    return [V.hpz_age.set(0), V.hpz_face.set(1), POSE.set(288)]
