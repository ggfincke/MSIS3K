# zones/launch-base/events/launch_intro.py
# launch both players through the opening pocket, then hand their upward speeds back to ordinary movement

from engine.core.blocks import V, broadcast, call, procedure, when
from engine.player.characters import CHAR, P1, P2, characters_live
from engine.player.sidekick_ai import ROUTINE

WAITING, RISING = 1, 2
HOLD, SPEED, GRAVITY, GROUND = 30, 0xB00 / 256, 0x38 / 256, 0x5C0
# the $fd terminator changes the animation but keeps its final mapping for that last tick
POSE_TICKS = DUST_TICKS = 49
STATE = dict.fromkeys(('lbz_intro', 'lbz_intro_t', 'lbz_intro_vy', 'lbz_intro_pose', 'lbz_intro_partner_pose',
                       'lbz_intro_dust', 'lbz_intro_dust_x', 'lbz_intro_dust_p2_x'), 0)


def _partner(c, blocks):
    return [when(V.s3k_sidekick.eq(3), blocks)] if characters_live(c['view']) else []


def start(c):
    if not c['has'](1):
        return []
    # camera_reset follows the ground probe and precedes the sidekick's record clone
    reset = [V[name].set(0) for name in STATE]
    players = []
    if characters_live(c['view']):
        players = [when(V.s3k_char.eq(CHAR['tails']), [V.player_y.change(-4)]),
                   when(V.s3k_sidekick > 0, [V.s3k_sidekick.set(3)])]
    fresh = V.s3k_act.eq(1) & V.obj_checkpoint_number.eq(0)
    return [*reset, when(fresh, [
        V.player_y.set(V.checkpoint_y), *players, V.previous_y.set(V.player_y),
        V.lbz_intro.set(WAITING), V.lbz_intro_t.set(HOLD), V.s3k_player_hold.set(1), V.s3k_ctrl_locked.set(1),
    ])]


def _launch(rec):
    return [rec.grounded.set(0), rec.s3k_jumping.set(0), rec.jump_cut_possible.set(0),
            rec.player_pose.set('fall'), rec.vy.set(SPEED)]


def _wait(c):
    align = [P2.player_y.set(V.player_y - 4), P2.previous_y.set(P2.player_y)]
    return [
        *_partner(c, [when(V.lbz_intro_t.eq(HOLD), align)]),
        V.lbz_intro_t.change(-1), when(V.lbz_intro_t.eq(0), [
            V.lbz_intro.set(RISING), V.lbz_intro_vy.set(SPEED), *_launch(P1), *_partner(c, _launch(P2)),
        ]),
    ]


def _move(rec):
    return [rec.previous_x.set(rec.player_x), rec.previous_y.set(rec.player_y),
            rec.player_x.change(rec.vx), rec.player_y.change(V.lbz_intro_vy), rec.vy.set(V.lbz_intro_vy - GRAVITY)]


def _rise(c):
    # sub_39B46 moves with the old velocity; the shared positive-up copy survives the engine's held-player tick
    release = [
        V.lbz_intro.set(0), V.s3k_player_hold.set(0), V.s3k_ctrl_locked.set(0),
        V.obj_controlled.set(0), V.vy.set(V.lbz_intro_vy),
        *_partner(c, [P2.obj_controlled.set(0), V.s3k_cpu_routine.set(ROUTINE['follow']),
                      V.s3k_cpu_flight_timer.set(0), V.s3k_sidekick.set(1)]),
    ]
    dust = [V.lbz_intro_dust.set(DUST_TICKS), V.lbz_intro_dust_x.set(V.player_x)]
    if characters_live(c['view']):
        dust = [when(~V.s3k_char.eq(CHAR['tails']), dust), *_partner(c, [V.lbz_intro_dust_p2_x.set(P2.player_x)])]
    return [when(V.player_y > -GROUND, [*dust, *release, broadcast('sfx_sand_splash')], else_=[
        when(V.lbz_intro_pose.eq(0), [V.lbz_intro_pose.set(POSE_TICKS),
                                      *_partner(c, [V.lbz_intro_partner_pose.set(POSE_TICKS)])]),
        *_move(P1), *_partner(c, _move(P2)), V.lbz_intro_vy.change(-GRAVITY),
    ])]


def _age(c, rec, timer):
    interrupted = rec.grounded | rec.hurt_active | rec.rolling | rec.boost_active | rec.stomp_active | rec.homing_active
    interrupted = interrupted | (rec.air_dash_ticks > 0) | (rec.air_boost_ticks > 0) | rec.obj_controlled
    if characters_live(c['view']):
        interrupted = interrupted | (rec.s3k_char_state > 0)
    if rec.prefix:
        interrupted = interrupted | ~V.s3k_sidekick.eq(1)
    return when(timer > 0, [timer.change(-1), when(V.lbz_intro.eq(0) & interrupted, [timer.set(0)])])


def procedures(c):
    if not c['has'](1):
        return []
    tick = [
        _age(c, P1, V.lbz_intro_pose),
        _age(c, P2, V.lbz_intro_partner_pose) if characters_live(c['view']) else [],
        when(V.lbz_intro_dust > 0, [V.lbz_intro_dust.change(-1)]),
        when(V.lbz_intro.eq(WAITING), _wait(c), else_=[when(V.lbz_intro.eq(RISING), _rise(c))]),
    ]
    return [procedure('lbz_intro_tick', tick, label='launch from the ground',
                      comment='Both players wait 30 ticks, then rise through the ground together. '
                              'The lead crossing the surface releases both with their remaining upward speed.')]


def tick(c):
    if not c['has'](1):
        return []
    running = (V.lbz_intro > 0) | (V.lbz_intro_pose > 0) | (V.lbz_intro_dust > 0)
    if characters_live(c['view']):
        running = running | (V.lbz_intro_partner_pose > 0)
    return [when(running, [call('lbz_intro_tick')])]
