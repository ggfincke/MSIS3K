# zones/hidden-palace/events/theft.py
# follow the retreat, move the stolen emerald with the crane, then open the lower gallery

from engine.core.animate import cx, cy
from engine.core.blocks import V, broadcast, call, clamp, floor, procedure, sin, when
from zones.hidden_palace.bosses import duel
from zones.hidden_palace.bosses.duel import AGE, DX, DY, MOVE, TURN
from zones.hidden_palace.events.route import (
    CHASE, FALL, GALLERY, KX, KY, PHASE, POSE, PURSUIT, SHOCK, THEFT, TIME,
    capture, enter, hold_players, lock_controls, release, rest,
)
from zones.hidden_palace.world.world import floor_tiles

SHIP_X, SHIP_Y, EXTEND = V.hpz_ship_x, V.hpz_ship_y, V.hpz_cable
# post-landing hpz_age starts at 1 on landing. byte_6680A runs 76 dizzy frames before loc_643A4
BURST_START = 1 + 1 + 3 * 4 + 64
STAND = BURST_START + 128
# loc_643BE waits 16 ticks & loc_643EA 8, so loc_64422 takes its first running step on the next one
RUN_START = STAND + 16 + 8 + 1
PAN_END = cx(0x17D0)
# loc_64D1A starts the climb & crane together. loc_650D4 retracts on the closing tick
LOWER = (0x1580 - 0x1430) // 2
CLAW_CLOSE = LOWER + 53 * 2
RAISED = CLAW_CLOSE + 53 * 2
CRUISE = RAISED + 1 + 65
STUN = 0x30
SHIP_HURT = PHASE.eq(PURSUIT) & (V.hpz_ship_stun > 0)
# loc_64F38 ends the odd-numbered cruise at $1891, including one stop
CRUISE_TICKS = (0x1891 - 0x1681) // 2 + STUN
ALTAR, CROUCH, LEAP, BALANCE, RUN, READY, STRIKE, BOUNCE, CHASE_GEM, REACH, HANG = range(11)
# sub_6628C keeps turning through the delay. at +/-46, loc_6549A accepts the two-unit gap on its first tick
ARC_CONTACT = 4 * 60 + (0x48 + 1) + 1
DROP = ARC_CONTACT + 60
# byte_667E7 runs 172 frames after loc_648B8, loc_648EA sets routine $42, then loc_648E2 checks lineup
SHOCK_RECOVER = 1 + 3 * 4 + 128 + 32 + 2


def _retreat():
    age = V.hpz_age
    return [
        when(age.eq(0), [
            when(TIME > 1, [
                duel._stop_at_wall(), *duel._fall(),
                when(~(DY > 0) & duel._below_floor(), [
                    duel._stand_on_floor(), age.set(1), broadcast('sfx_door_move'),
                ]),
            ]),
        ], else_=[
            age.change(1),
            when(age < 14, [POSE.set(259 + floor((age - 2) / 4))]),
            when(age.eq(14), [POSE.set(260)]),
            when(age.eq(BURST_START), [V.hpz_shake.set(20)]),
            # loc_6438A checks V_int_run_count & $1F across all 128 ticks ($7F through -1) for four collapse sounds
            when((age > BURST_START) & (age < STAND + 1), [
                when((V.stage_ticks % 32).eq(0), [broadcast('sfx_collapse'), V.hpz_shake.set(16)]),
            ]),
            when(age.eq(STAND), [POSE.set(262)]),
            # loc_643F2 holds pose $56 right-facing for 8 ticks (loc_643EA) then loc_64450 hands off to loc_64422
            when(age.eq(STAND + 16), [POSE.set(0x56), V.hpz_face.set(1), DX.set(0), DY.set(0)]),
            when(age > RUN_START - 1, [
                when(DX + 1 / 16 < 4, [DX.change(1 / 16)]),
                # byte_66824 loops 7, 8, 1..6 at five ticks each. Animate_RawCheckResult steps first, so 8 opens the run
                KX.change(DX), POSE.set(1 + (floor((age - RUN_START) / 5) + 7) % 8),
                when(floor(KX) > 0x1260, [
                    *enter(CHASE), V.s3k_boss_camera_lock.set(0), V.s3k_cam_max_x.set(cx(0x1880)),
                    V.s3k_cam_max_y.set(-180), V.s3k_cam_min_y.set(cy(0xB20)),
                    # loc_64472 replaces only the high words
                    KX.change(0x1620 - floor(KX)), KY.change(floor(0 - KY) - 0x3AC), POSE.set(266), age.set(0),
                ]),
            ]),
        ]),
    ]


def _approach():
    return [
        *enter(THEFT), *capture(), V.s3k_boss_camera_lock.set(1), V.facing.set(1),
        V.s3k_cam_min_y.set(cy(0x300)), V.s3k_cam_max_y.set(cy(0x300)),
        V.hpz_pan.set(cx(0x1430)), SHIP_X.set(0x1640), SHIP_Y.set(-0x2D0),
        V.hpz_face.set(1), EXTEND.set(0), V.hpz_ship_stun.set(0),
    ]


def _wait_at_altar():
    # byte_6687B alternates grab frames 10 & 9 every eight ticks
    return [POSE.set(266 - floor(AGE / 8) % 2), AGE.change(1)]


def _jump(move, dx, dy):
    # loc_645B0 & loc_647EC leave the crouch or running frame in place until the first airborne step
    return [
        MOVE.set(move), AGE.set(0), DX.set(dx) if dx is not None else [], DY.set(dy),
        POSE.set(0x9A) if move in (ALTAR, STRIKE, BOUNCE) else [], broadcast('sfx_sk_jump'),
    ]


def _start_run(move):
    return [MOVE.set(move), AGE.set(0), DX.set(0), DY.set(0), POSE.set(7)]


def _run():
    # loc_64610 & loc_64758 use the faster byte_6682F
    return [
        POSE.set(1 + (floor((AGE - 1) / 4) + 7) % 8),
        DX.change(0xC / 256), when(DX > 3, [DX.set(3)]), KX.change(DX),
    ]


def _altar():
    y = floor(0 - KY)
    return [
        when(TURN.eq(ALTAR), [
            duel._animate('jump'), *duel._fall(),
            # the altar top is $378. ObjCheckFloorDist counts from the pixel above it w/ radius $13
            when(~(DY > 0) & (y > 0x364), [
                KY.change(y - 0x364), MOVE.set(CROUCH), AGE.set(0), POSE.set(0xD6),
            ]),
        ]),
        when(TURN.eq(CROUCH) & AGE.eq(9), _jump(LEAP, -0.75, 5)),
        when(TURN.eq(LEAP), [
            duel._animate('jump'), *duel._fall(),
            when(~(DY > 0) & (y > 0x338), [
                KY.change(y - 0x339), MOVE.set(BALANCE), AGE.set(0), POSE.set(266),
            ]),
        ]),
        when(TURN.eq(BALANCE), [
            when(AGE.eq(128), _start_run(RUN), else_=[POSE.set(268 - floor((AGE - 1) / 6) % 2)]),
        ]),
    ]


def _in_range(target_y, left, right, top, bottom):
    # Check_InTheirRange includes the top & left edges only
    dx = floor(KX) - SHIP_X
    dy = floor(0 - KY) - target_y
    return ~(dx < left) & (dx < right) & ~(dy < top) & (dy < bottom)


def _strike():
    return [
        when(TURN.eq(RUN), [
            *_run(), when(floor(KX) > 0x165F, [MOVE.set(READY), AGE.set(0), POSE.set(269)]),
        ]),
        when(TURN.eq(READY) & AGE.eq(30), _jump(STRIKE, 3, 5)),
        when(TURN.eq(STRIKE), [
            duel._animate('jump'), *duel._fall(),
            when(_in_range(floor(0 - SHIP_Y), -32, 32, -32, 32), [
                V.hpz_ship_stun.set(STUN), *_jump(BOUNCE, -2, 2),
            ]),
        ]),
        when(TURN.eq(BOUNCE), [
            duel._animate('jump'), *duel._fall(),
            when(~(DY > 0) & (floor(0 - KY) > 0x3AA), [
                KY.change(floor(0 - KY) - 0x3AB), *_start_run(CHASE_GEM),
            ]),
        ]),
    ]


def _catch():
    # loc_6510C places the emerald 24 pixels below the raised claw
    gem_y = floor(0 - SHIP_Y) + 35 + 24
    gap = SHIP_X - floor(KX)
    return [
        when(TURN.eq(CHASE_GEM), [
            *_run(),
            when(~(gap < 0) & (gap < 48), _jump(REACH, None, 6)),
        ]),
        when(TURN.eq(REACH), [
            duel._animate('jump'), *duel._fall(),
            when(_in_range(gem_y, -16, 80, 0, 16), [MOVE.set(HANG), AGE.set(0), POSE.set(256)]),
        ]),
        # loc_6482A falls straight through to the attachment on the tick of contact
        when(MOVE.eq(HANG), [
            KX.change(SHIP_X - 12 - floor(KX)), KY.change(floor(0 - KY) - gem_y),
        ]),
    ]


def _guardian():
    return [
        TURN.set(MOVE), when(~TURN.eq(HANG), [AGE.change(1)]),
        when(TURN < RUN, [call('hpz_climb')], else_=[
            when(TURN < CHASE_GEM, [call('hpz_strike')], else_=[call('hpz_catch')]),
        ]),
    ]


def _grab():
    return [
        V.player_x.change(3), clamp('player_x', 0x14D0, 0x15A8), V.player_y.set(-0x3B5),
        when(V.player_x < 0x15A8, [V.player_pose.set('run')], else_=[V.player_pose.set('idle')]),
        when((TIME > 16) & (TIME < 72), [
            V.player_pose.set('jump'), V.player_y.change(48 * sin((TIME - 16) * 180 / 56)),
        ]),
        # loc_64CE2 holds animation 7 ($c4 for sonic, $b0 for tails) after the approach jump
        when(V.player_pose.eq('idle'), [V.s3k_look_state.set(1), V.s3k_look_ticks.set(TIME)]),
        when(TIME.eq(72), [V.s3k_music_override.set('miniboss'), broadcast('boss_music_start')]),
        V.hpz_pan.change(2), clamp('hpz_pan', cx(0x1430), cx(0x1580)),
        when(TIME < LOWER, _wait_at_altar()),
        when(TIME.eq(LOWER), _jump(ALTAR, 0.75, 6)),
        when((TIME > LOWER - 1) & (TIME < CLAW_CLOSE), [EXTEND.set(floor((TIME - LOWER + 1) / 2))]),
        when(TIME.eq(CLAW_CLOSE), [V.hpz_shake.set(20), broadcast('sfx_big_rumble')]),
        when((TIME > CLAW_CLOSE - 1) & (TIME < RAISED), [EXTEND.set(floor((RAISED - 1 - TIME) / 2))]),
        when(TIME > RAISED + 1, [SHIP_X.change(1), SHIP_Y.change(-1.5)]),
        when(TIME > LOWER, [call('hpz_guardian_jump')]),
        when(TIME.eq(CRUISE), enter(PURSUIT)),
    ]


def _bob(ticks):
    # Swing_UpAndDown repeats each turning speed. sum the 11..-11 sixteenths over a 23-tick half cycle
    step = ticks % 23
    direction = (floor(ticks / 23) % 2) * 2 - 1
    return SHIP_Y.set(-0x331 - 0.5 + direction * step * (23 - step) / 32)


def _follow():
    # loc_64D38 sees the strike on the next tick & enables movement for the one after that
    chasing = (MOVE > STRIKE) | (MOVE.eq(STRIKE) & (AGE > 0))
    steps = (V.hpz_pan - cx(0x1580)) / 3 + 1
    return [
        when(V.s3k_transition_lock.eq(2) & chasing, [
            V.s3k_look_state.set(0), V.s3k_look_ticks.set(0),
            V.player_x.change(3), V.player_pose.set('run'), V.player_y.set(-0x3B5),
            when(steps < 105, [
                V.player_pose.set('jump'), V.player_y.change(88 * sin(steps * 180 / 105)),
            ]),
            V.hpz_pan.change(3),
            when(~(V.hpz_pan < PAN_END), [
                V.hpz_pan.set(PAN_END), V.s3k_cam_min_x.set(PAN_END), V.s3k_cam_max_x.set(PAN_END),
                *release(running=True),
            ]),
        ]),
        _bob(TIME),
        when(SHIP_HURT, [
            when(V.hpz_ship_stun.eq(STUN), [broadcast('sfx_boss_hit')]), V.hpz_ship_stun.change(-1),
        ], else_=[when(SHIP_X < 0x1890, [SHIP_X.change(2)])]),
        call('hpz_guardian_jump'),
        when((SHIP_X > 0x188F) & V.s3k_transition_lock.eq(0), [
            *enter(SHOCK), V.hpz_lineup.set(0),
        ]),
    ]


def _shock():
    # loc_648B8 signals the ship and the player controller on landing, then runs byte_667E7 before loc_648E2
    age = V.hpz_age
    return [
        _bob(CRUISE_TICKS + TIME),
        when(TIME < DROP, [
            # the final leap can finish in this phase
            call('hpz_guardian_jump'),
            when(TIME > ARC_CONTACT, [
                POSE.set(256 + (V.stage_ticks % 2) * (1 - V.opt_flash)),
                when(~(V.stage_ticks % 4).eq(0), [broadcast('sfx_gravity_machine')]),
            ]),
        ]),
        # loc_64846 counts 59 down through zero. underflow skips attachment & sets up the fall
        when(TIME.eq(DROP), [DX.set(-1), DY.set(1)]),
        when(TIME > DROP, [
            when(age.eq(0), [
                POSE.set(256 + (V.stage_ticks % 2) * (1 - V.opt_flash)),
                KX.change(DX), KY.change(DY), DY.change(-0x20 / 256),
                when(floor(0 - KY) > 0x3AC, [
                    KY.change(floor(0 - KY) - 0x3AC), DX.set(0), DY.set(0), age.set(1), *lock_controls(),
                ]),
            ], else_=[
                age.change(1),
                SHIP_X.change(0x190 / 256),
                when(age < 14, [POSE.set(259 + floor((age - 2) / 4))]),
                when(age.eq(14), [POSE.set(260)]),
                when(V.grounded & V.s3k_transition_lock.eq(0), hold_players()),
            ]),
        ]),
        when(V.s3k_transition_lock.eq(2), [
            when(V.hpz_lineup < 65, [
                V.hpz_lineup.change(1),
                V.player_x.change((0x1892 - V.player_x) / 8), V.player_y.change((-0x3B5 - V.player_y) / 8),
                when(V.hpz_lineup.eq(65), [
                    V.player_x.set(0x1892), V.player_y.set(-0x3B5), V.facing.set(-1),
                ]),
            ]),
            when(V.hpz_lineup.eq(65) & ~(age < SHOCK_RECOVER), [
                *enter(FALL), V.player_x.set(0x1892), V.player_y.set(-0x3B5), V.facing.set(-1),
                V.hpz_shake.set(20), broadcast('sfx_big_rumble'), V.s3k_cam_min_y.set(cy(0x5C0)),
            ]),
        ]),
    ]


def _fall():
    return [
        SHIP_X.change(0x190 / 256),
        # rows copy POSE before this runs, so loc_64964's frame 2 is set a tick early to show as the floor opens
        when(TIME.eq(16), [POSE.set(258)]),
        when(TIME.eq(17), [
            *floor_tiles(True), V.hpz_open.set(1), V.hpz_shake.set(20), broadcast('sfx_collapse'),
            V.s3k_boss_camera_lock.set(0), *release(), V.s3k_ctrl_locked.set(1),
            V.hpz_dy.set(0), V.s3k_cam_max_y.set(-180),
        ]),
        when(TIME > 16, [
            KY.change(V.hpz_dy), V.hpz_dy.change(-0x38 / 256),
            when(KY < -0x66D, [KY.set(-0x66D)]),
            when((V.player_y < -0x580) & V.grounded, [
                *enter(GALLERY), V.hpz_lineup.set(0), KY.set(-0x66D), V.s3k_ctrl_locked.set(0),
                V.s3k_cam_min_x.set(cx(0x1520)),
                V.s3k_cam_max_y.set(cy(0x5C0)), V.hpz_face.set(-1),
            ]),
        ]),
    ]


def _gallery():
    return [
        when(TIME < 96, [POSE.set(258 + floor(TIME / 4) % 4)]),
        when((TIME > 95) & (TIME < 125), [
            KX.change((0x1810 - KX) / 4), POSE.set(0x56 + floor(TIME / 3) % 8),
        ]),
        when((TIME > 124) & (TIME < 155), [V.hpz_face.set(1), POSE.set(270 + floor((TIME - 125) / 6))]),
        when(TIME.eq(144), [V.hpz_shake.set(12), broadcast('sfx_collapse')]),
        when(TIME > 154, [when(KX.eq(0x161C), [call('hpz_rest')], else_=[
            V.hpz_face.set(-1), KX.change(-4), POSE.set(1 + floor(TIME / 4) % 8),
            when(KX < 0x16C0, [KY.set(-0x66D + (0x16C0 - KX)), clamp('hpz_knuckles_y', -0x66D, -0x62C)]),
            when(~(KX > 0x161C), [KX.set(0x161C), KY.set(-0x62C), *rest()]),
        ])]),
        when(V.player_x < 0x16A0, [V.s3k_cam_max_x.set(cx(0x1600))]),
    ]


def procedures():
    return [
        procedure('hpz_retreat', _retreat(), label='recover and run to the altar',
                  comment='Wait for a real landing, run 77 dizzy ticks, then fire 16 explosions eight ticks apart.'),
        procedure('hpz_chase', [*_wait_at_altar(), when(V.player_x > 0x14CF, _approach())],
                  label='approach the Master Emerald'),
        procedure('hpz_grab', _grab(), label='lower the claw and lift the emerald',
                  comment='The crane unwinds half a pixel per tick. The emerald follows the jaw only after it closes.'),
        procedure('hpz_guardian_jump', _guardian(), label='chase the stolen emerald',
                  comment='Take one action per tick after the crane moves. The last jump can outlast the camera pan.'),
        procedure('hpz_climb', _altar(), label='jump onto the altar',
                  comment='Keep the fraction below each whole pixel on landing. It changes when Knuckles hits the ship.'),
        procedure('hpz_strike', _strike(), label='spring off the ship',
                  comment='Check the moving hull after gravity. The ship feels the blow on its next turn.'),
        procedure('hpz_catch', _catch(), label='grab the emerald',
                  comment='Jump within 48 pixels and catch the lower edge before following the crane.'),
        procedure('hpz_follow', _follow(), label='follow the escaping ship',
                  comment='A hit stops forward motion for 48 ticks. The ship keeps bobbing, reversing every 23 ticks.'),
        procedure('hpz_shock', _shock(), label='shock the guardian',
                  comment='When Knuckles lands, the ship leaves. Wait for both the player landing and his recovery.'),
        procedure('hpz_fall', _fall(), label='drop through the cracked floor',
                  comment='Both chunks change together. Release the player before gravity takes over.'),
        procedure('hpz_gallery', _gallery(), label='break the passage to the last pad'),
    ]
