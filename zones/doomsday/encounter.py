# zones/doomsday/encounter.py
# guide the ship into view, break its cockpit and catch the escaping robot

from engine.core.animate import signed_swing
from engine.core.blocks import L, V, broadcast, call, clamp, floor, held, list_, procedure, when
from zones.doomsday.shots import CLOSING, WHOLE_X, WHOLE_Y, explosion, in_span

PHASE, AGE, HP = V.obj_boss_phase, V.ddz_age, V.obj_boss_hp
X, Y, LEFT, TOP = V.ddz_hull_x, V.ddz_hull_y, V.ddz_left, V.ddz_top
DASH = V.ddz_dash_x
SWING_PERIOD = 46
# the rescue clock ends on tick 129. it waits far below zero until the view closes in, then the hull sinks from tick -25
SINKING, HANDOFF = -25, 129


def swing_table():
    # swing_setup1 starts downward at $c0. both reversals keep the old velocity for a tick
    speed, down, displacement = 0xC0, 0, 0
    offsets = []
    for _ in range(SWING_PERIOD):
        speed, down, _ = signed_swing(speed, down, 0xC0, 0x10)
        displacement -= speed
        offsets.append(displacement / 256)
    return list_('ddz_swing', offsets)


def _swing_step():
    return L.ddz_swing[(AGE - 1) % SWING_PERIOD + 1] - L.ddz_swing[(AGE - 2) % SWING_PERIOD + 1]


def _drop_to(y):
    # loc_81a28 and loc_81a9c write only the whole pixels, so the ship's leftover fraction stays w/ the robot
    return Y.set(y - (0 - Y) % 1)


def _phase(number):
    return [PHASE.set(number), AGE.set(0)]


def arrive():
    # obj_ddzendboss is a layout trigger, separate from the scrolling foreground it positions. objects load
    # before the view scrolls, so its setup waits for the encounter later on this tick
    return [*_phase(2), AGE.set(-1), V.obj_boss_started.set(1), HP.set(8)]


def _opening():
    return [
        V.player_x.change(4),
        when(AGE < 25, [
            V.air_boost_ticks.set(0), V.player_pose.set('roll'), V.player_y.change((1 - AGE) / 8),
        ], else_=[V.player_y.change((AGE - 24) / 8 - 3)]),
        when(AGE.eq(24), [broadcast('sfx_whistle')]),
        # the palette fade returns control 26 ticks after the whistle
        when(AGE.eq(50), [*_phase(1), V.ddz_flight.set(1), V.s3k_ctrl_locked.set(0)]),
    ]


def _trail():
    # sub_830c0 answers sonic's steering, or skips the whole step at the end of its range
    push = floor(0 - floor(DASH) / 2)
    return when(held('right'), [
        when(X + push - 2 > V.ddz_low + 304, [X.change(push - 2)]),
    ], else_=[when(X + push + 2 < V.ddz_high + 352, [X.change(push + 2)])])


def _cockpit():
    # a missile only marks the hit. loc_82d18 / loc_82d5c answers on the next tick while super, then
    # loc_818b4 breaks the ship up a tick later even if sonic loses his last ring on that tick
    cool = V.ddz_cool
    return when(HP.eq(0) & cool.eq(31), [
        *_phase(3), cool.set(0), V.ddz_wreck_x.set(X), V.ddz_wreck_y.set(Y),
    ], else_=[
        when((cool > 0) & ~V.ddz_fall, [
            cool.change(-1),
            when(cool.eq(31), [when(HP > 0, [broadcast('sfx_thump_boss')], else_=[V.score.change(1000)])]),
        ]),
    ])


def _ship():
    # the hull and its launcher move together. the player must pass the launcher to draw a salvo
    return [
        when(AGE < 1, [X.set(floor(LEFT) + 320), Y.set(-160)], else_=[
            when(AGE.eq(1), [V.ddz_anchor.set(floor(LEFT))]),
            # the guns fire from where the hull left them on the last tick
            call('ddz_cannons'), Y.change(_swing_step()),
            when(AGE < 145, [X.change(-1)], else_=[_trail()]),
            _cockpit(), call('ddz_fly_missiles'),
        ]),
    ]


def _breakup():
    return [
        # play_sfx_continuous checks the global frame, independent of when the last hit landed
        when((AGE > 300) & (V.stage_ticks % 16).eq(0), [broadcast('sfx_rumble_2')]),
        # the missile ahead of the launcher goes a tick late, and with no rings left sub_82b06 lets them all fly on
        _trail(), call('ddz_fly_missiles'),
        when(AGE > 300, [X.change(-3), Y.change(-1)]),
        # loc_83004 starts a subtype $1c explosion every third tick until the sinking hull disappears
        when(WHOLE_Y < -496, [*_phase(4), explosion('sfx_boss_explosion')], else_=[
            when((AGE > 299) & (AGE % 3).eq(0), [explosion()]),
        ]),
    ]


def _escape():
    return [
        X.change((AGE - 1) / 16), when(WHOLE_Y < 0 - TOP - 32, [Y.change(2)]),
        when(AGE.eq(96), [broadcast('sfx_blast')]),
        when(WHOLE_X > floor(LEFT) + 447, [
            # the arm swings on through each new phase clock
            V.ddz_arm.change(AGE), *_phase(6), HP.set(8), X.set(WHOLE_X), _drop_to(-192), V.ddz_shot.set(0),
            V.ddz_cool.set(0),
        ]),
    ]


def _ram():
    return [
        HP.change(-1),
        when(HP.eq(0), [
            # loc_82e2c locks the pad, but the chase keeps scrolling and sonic drifts back
            V.ddz_sink.set(_swing_step()),
            V.ddz_arm.change(AGE - CLOSING), *_phase(7), AGE.set(CLOSING), V.s3k_ctrl_locked.set(1),
            V.obj_boss_defeated.set(1), V.score.change(1000), DASH.set(-4), V.ddz_dash_y.set(0),
            explosion('sfx_boss_explosion'),
        ], else_=[
            # the hit tick already counts against the flash
            broadcast('sfx_boss_hit'), V.ddz_cool.set(31), V.ddz_stun.set(90), DASH.set(-16),
            V.ddz_scroll.change(-3), clamp('ddz_scroll', 1, 8),
        ]),
    ]


def _robot():
    # loc_81b26 stops outright at the far end of its range, so an open lead costs the robot its shots too
    push = floor(0 - floor(DASH) / 2) * (DASH < 0)
    return [
        Y.change(_swing_step()),
        when(held('right'), [
            when(X + push - 2 > floor(LEFT) + 96, [X.change(push - 2)]), call('ddz_robot_charge'),
        ], else_=[
            when(X + push + 2 < floor(LEFT) + 384, [X.change(push + 2), call('ddz_robot_charge')]),
        ]),
        call('ddz_fly_rockets'),
    ]


def _charge():
    # loc_81b82 adds seven world pixels, or fifteen during the hit flash. scroll catches up on a dash
    return [
        X.change(7 + 8 * (V.ddz_cool > 0)),
        clamp('ddz_hull_x', floor(LEFT) + 96, floor(LEFT) + 432),
        # sub_8307c still fires with the robot exactly 320 px across the view
        when(X < floor(LEFT) + 321, [
            V.ddz_shot.change(-1),
            when(V.ddz_shot < 1, [V.ddz_shot.set(131), call('ddz_launch_barrage')]),
        ]),
        when(~V.ddz_fall, [
            when(V.ddz_cool > 0, [V.ddz_cool.change(-1)], else_=[
                when(in_span(floor(V.player_x) - X, 32, 64)
                     & in_span(floor(0 - V.player_y) + WHOLE_Y, 32, 64), _ram()),
            ]),
        ]),
    ]


def _rescue():
    emerald = V.ddz_wreck_x
    return [
        when(AGE < SINKING, [
            when(((AGE - CLOSING) % 32).eq(0) & (AGE < CLOSING + 65), [explosion('sfx_boss_explosion')]),
            # loc_81bf2 pushes the view one extra pixel a tick until the robot is 64 px in
            LEFT.change(1), when(~(floor(LEFT) + 64 < X), [V.ddz_arm.change(AGE), AGE.set(SINKING)]),
        ], else_=[
            when((AGE < 41) & (V.stage_ticks % 8).eq(0), [explosion('sfx_boss_explosion')]),
            when(AGE < 98, [V.ddz_sink.change(-1 / 16), Y.change(V.ddz_sink)]),
        ]),
        X.change(V.ddz_step), call('ddz_fly_rockets'),
        when(AGE < SINKING + 1, [emerald.set(X + 128), V.ddz_wreck_y.set(Y)]),
        when(~(AGE < SINKING), [
            # loc_81d4a leaves the emerald behind the robot, and sonic takes it along as he passes
            when(emerald < floor(V.player_x), [emerald.set(floor(V.player_x))]), emerald.change(V.ddz_step),
        ]),
        when(AGE.eq(HANDOFF), [call('s3k_start_new_level')]),
    ]


def procedures():
    # dispatch backwards so the next routine always starts on the following simulation tick.
    # rescue hands off to s3k_start_new_level, which resets boss phase to 0, so keep it out of opening
    return [
        procedure('ddz_encounter', [
            AGE.change(1),
            when(PHASE.eq(7), [call('ddz_rescue')], else_=[
                when(PHASE.eq(6), [call('ddz_robot')]),
                when(PHASE.eq(5), [call('ddz_escape')]),
                when(PHASE.eq(4) & AGE.eq(32), [
                    # the view holds still from here until the robot is off its right edge
                    *_phase(5), X.set(floor(LEFT) - 128), _drop_to(0 - TOP - 224), V.ddz_anchor.set(TOP),
                    V.ddz_arm.set(47),
                ]),
                when(PHASE.eq(3), [call('ddz_breakup')]),
                when(PHASE.eq(2), [call('ddz_ship')]),
                when(PHASE.eq(0), [call('ddz_opening')]),
            ]),
        ], label='advance the chase',
            comment='Dispatch from phase 7 down so transitions start on the next tick; rescue stays '
                    'separate because handing off to the ending resets boss phase to 0.'),
        procedure('ddz_opening', _opening(), label='fly into orbit'),
        procedure('ddz_ship', _ship(), label='pursue the missile ship',
                  comment='Fly ahead of the nose, then lead the returning missiles into the cockpit.'),
        procedure('ddz_breakup', _breakup(), label='bring down the ship',
                  comment='The wreck requests its first ten explosions in ship slot order. After five seconds '
                          'the sinking hull rumbles before its trailing explosions.'),
        procedure('ddz_escape', _escape(), label='launch the escape robot'),
        procedure('ddz_robot', _robot(), label='catch the fleeing robot',
                  comment='Each hit knocks Sonic back. Hold right and dash to close the gap.'),
        procedure('ddz_robot_charge', _charge(), label='fly on, fire and take a hit'),
        procedure('ddz_rescue', _rescue(), label='recover the Master Emerald'),
    ]
