# zones/lava-reef/events/chase.py
# trigger the boulder fall, steer the seven scroll legs and release the escape route

from engine.core.blocks import V, broadcast, call, floor, procedure, when
from engine.core.tables import read_table
from engine.player import assist, sidekick
from engine.player.characters import characters_live
from engine.player.sidekick_ai import ROUTINE
from zones.lava_reef.world.world import BLASTS, FLOOR, patch

PHASE, TICKS = V.lrz_phase, V.lrz_ticks
LEFT, TOP, LEG = V.lrz_left, V.lrz_top, V.lrz_leg
X, Y = V.player_x, V.player_y
# loc_797C6 loads 120 into Obj_Wait, which runs loc_797EC after decrementing below zero on tick 121
INTRO_TICKS = 121
# loc_79858..loc_7995E: 35 rise + 664 active + 128 drain + 64 sink + 64 submerged
CYCLE_TICKS = 955
SIDE = 1 - 2 * (floor((TICKS - INTRO_TICKS) / CYCLE_TICKS) % 2)
CYCLE = (TICKS - INTRO_TICKS) % CYCLE_TICKS
# Tails_CPU_routine $A skips CPU steering while keeping physics (loc_13830 Ctrl_2_locked < 0)
LOCKED_P2 = 10


def missile_tick(target):
    # loc_790D8 sees the new camera left. our object pass still reads the previous scroll tick
    return max(0, (target - 0x120) // 2 - 1)


def _pin(x, y):
    return [V.camera_x.set(x), V.camera_native_x.set(x), V.camera_y.set(y), V.camera_native_y.set(y)]


def camera(c):
    return [
        when(V.s3k_act.eq(1) & (PHASE > 0), _pin(0x2CA0, -0x780)),
        # sub_65F84 clears Scroll_lock once the boulder knocks either player down the shaft
        when(V.s3k_act.eq(2) & PHASE.eq(1), _pin(0x39B0, TOP)),
        when(V.s3k_act.eq(3), [
            when(PHASE.eq(0), [
                V.camera_x.set(160), V.camera_native_x.set(160),
                when(V.camera_native_y < -0x4A0, [V.camera_native_y.set(-0x4A0)]),
                when(V.camera_y < -0x4A0, [V.camera_y.set(-0x4A0)]),
            ]),
            when(PHASE.eq(1), _pin(floor(LEFT) + 160, 0 - floor(TOP) - 112)),
            when(PHASE.eq(2), [
                when(V.lrz_armed > 0, _pin(0xAA0, -0x5D0), else_=[
                    when(V.camera_native_x < 0xAA0, [
                        V.camera_x.set(0xAA0), V.camera_native_x.set(0xAA0),
                    ]),
                ]),
            ]),
            when(PHASE.eq(3) | PHASE.eq(4), _pin(0xAA0, -0x5D0)),
        ]),
    ]


def _basin():
    # word_56F88's three entrances switch the background to a moving, solid plane
    offset, velocity, rising = V.lrz_offset, V.lrz_velocity, V.lrz_rising
    bounds = read_table('zones/lava-reef/assets/tables/events-chase.json', 'ENTRANCES', tuple, 15)
    # each entrance lists its left, right, top and bottom edges, then the line the player crosses inside it
    gates = [bounds[i:i + 5] for i in range(0, 15, 5)]
    inside = [X > gates[0][4] - 1, X < gates[1][4], Y < 1 - gates[2][4]]
    return [
        *[when((X > left - 1) & (X < right + 1) & (Y < 1 - top) & (Y > -bottom),
               [V.lrz_basin.set(1 * crossed)])
          for (left, right, top, bottom, _), crossed in zip(gates, inside, strict=True)],
        when(V.lrz_basin, [
            offset.change(velocity),
            when(rising, [
                velocity.change(1 / 256),
                when(~(offset < 0), [offset.set(0), velocity.set(0.75), rising.set(0)]),
            ], else_=[
                velocity.change(-1 / 256),
                when(~(offset > 0), [offset.set(0), velocity.set(-0.75), rising.set(1)]),
            ]),
            V.lrz_lava.set(floor(offset) - 0x91C),
        ], else_=[offset.set(0), velocity.set(0.75), rising.set(0)]),
    ]


def _defeat(next_phase, shake, *, cool=True, ticks=0, sound='sfx_blast'):
    # BossDefeated_StopTimer pays 100 tens of points once. the defeat flag stops the shared clock
    return [
        PHASE.set(next_phase), TICKS.set(ticks),
        *([V.lrz_hot.set(0)] if cool else []),
        V.obj_boss_defeated.set(1),
        when(V.lrz_boss_awarded.eq(0), [V.lrz_boss_awarded.set(1), V.score.change(1000)]),
        V.lrz_shake.set(shake),
        *([broadcast(sound)] if sound else []),
    ]


def _p2_bounds(left, right):
    return when(sidekick.passing(), [
        when(V.s3k_p2_player_x < left + 16, [V.s3k_p2_player_x.set(left + 16)]),
        when(V.s3k_p2_player_x > right - 16, [V.s3k_p2_player_x.set(right - 16)]),
    ])


def _hand():
    return [
        *_basin(),
        when(PHASE.eq(0) & (X > 0x2C90) & (Y < -0x610), [
            PHASE.set(1), TICKS.set(-48), V.obj_boss_started.set(1), V.obj_boss_hp.set(6),
            V.s3k_boss_camera_lock.set(1), broadcast('boss_music_start'),
        ], else_=[
            when(PHASE.eq(1), [
                TICKS.change(1),
                # loc_787AE restarts at guns (0) or $1F + $4F wait (320 -> 432) once both guns break
                when(TICKS > 859, [TICKS.set(320 * V.lrz_hits.eq(2))]),
                # loc_78C60 / loc_78AA8 keeps lava hot until End_of_level_flag cools it after results
                when(V.obj_boss_hp.eq(0), _defeat(2, 20, cool=False)),
            ], else_=[
                # loc_78C60 / BossDefeated_StopTimer waits $3F + 1 ticks before Wait_FadeToLevelMusic -> Obj_EndSignControl
                when(PHASE.eq(2), [
                    TICKS.change(1),
                    when(TICKS.eq(64), [call('s3k_act_clear')]),
                ]),
            ]),
        ]),
        when(PHASE > 0, [*_bounds(V, 0x2C00, 0x2D40), _p2_bounds(0x2C00, 0x2D40)]),
    ]


def _boulder(c):
    chars = characters_live(c['view'])
    release_p2 = [
        V.s3k_p2_s3k_player_hold.set(0),
        when(V.s3k_sidekick.eq(3), [V.s3k_sidekick.set(1)]),
    ] if chars else []
    return [
        when(X > 0x9DF, [V.s3k_cam_min_x.set(0x9E0)]),
        when(V.lrz_knuckles, [
            # Obj_StartNewLevel jumps straight to StartNewLevel without act 2 results
            when(V.lrz_opened, [V.lrz_opened.set(0), call('s3k_start_new_level')]),
        ], else_=[
            when(PHASE.eq(0) & V.lrz_armed & ~(X < 0x39B0), [
                when(V.s3k_ctrl_locked.eq(0), [
                    # loc_63B9C stops sonic here. a pending grab or carry would pull him past the falling boulder
                    assist.drop() if chars else [],
                    V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.s3k_ctrl_locked.set(1),
                ], else_=[V.vx.set(0), V.ground_speed.set(0)]),
                when(V.grounded, [
                    PHASE.set(1), V.s3k_ctrl_locked.set(0), V.s3k_player_hold.set(1),
                    V.lrz_boulder.set(0x3A08), TOP.set(V.camera_native_y),
                    V.s3k_music_override.set('knuckles'), broadcast('boss_music_start'),
                ]),
            ], else_=[
                when(PHASE.eq(1), [
                    when(TOP < -0x100, [TOP.change(2)], else_=[TICKS.change(1)]),
                ], else_=[
                    when(PHASE.eq(2), [
                        TICKS.change(1),
                        # loc_63C14 hands off to LRZ3 once Player_1 reaches y_pos >= $4C0
                        when(~(Y > -0x4C0), [
                            V.lrz_shield.set(V.obj_shield), V.s3k_player_hold.set(0), *release_p2,
                            call('s3k_next_map'),
                        ]),
                    ]),
                ]),
            ]),
        ]),
    ]


def _bounds(player, left, right):
    return [
        when(player.player_x < left + 16, [player.player_x.set(left + 16)]),
        when(player.player_x > right - 16, [player.player_x.set(right - 16)]),
    ]


def _scroll(c):
    # loc_59E7A..loc_59F3C: pre-leg integer-word boundary checks with fallthrough and 16.16 steps
    dx, dy, p2_vel, left = V.obj_ax, V.obj_ay, V.obj_phase, V.obj_distance
    diag = 0x16A00 / 65536
    leg5_x, leg5_y = 0x1D900 / 65536, 0xC400 / 65536
    # loc_59F3C preserves d0/d2 across P1 with movem.w, sign-extending d2's low word for P2's asr.l #8
    diag_p2, leg5_p2 = 0x6A / 256, -0x27 / 256
    step_and_clamp = [
        dx.set(2), dy.set(0), p2_vel.set(0),
        when(LEG.eq(1) | LEG.eq(3), [dx.set(diag), dy.set(0 - diag), p2_vel.set(diag_p2)]),
        when(LEG.eq(5), [dx.set(leg5_x), dy.set(leg5_y), p2_vel.set(leg5_p2)]),
        when(LEG.eq(6) & ~(floor(LEFT) < 0xBBF), [dx.set(0), dy.set(0), p2_vel.set(0)]),
        LEFT.change(dx), TOP.change(dy), left.set(floor(LEFT)),
        # sub_59F82 clamps [left+$10, left+$120], sets leg ground_vel and crushes either pushing player
        when(X < left + 16, [
            when(~V.s3k_push_side.eq(0), [
                call('physics_respawn'), V.s3k_death_cause.set('crush'),
            ], else_=[X.set(left + 16), V.ground_speed.set(dx)]),
        ], else_=[when(~(X < left + 288), [X.set(left + 288)])]),
        *([when(sidekick.passing(), [
            when(V.s3k_p2_player_x < left + 16, [
                when(~V.s3k_p2_s3k_push_side.eq(0), [
                    call('s3k_p2_enter'), call('physics_respawn'), call('s3k_p2_leave'),
                ], else_=[V.s3k_p2_player_x.set(left + 16), V.s3k_p2_ground_speed.set(p2_vel)]),
            ], else_=[when(~(V.s3k_p2_player_x < left + 288), [V.s3k_p2_player_x.set(left + 288)])]),
        ])] if characters_live(c['view']) else []),
        when(Y < 0 - floor(TOP) - 240, [call('physics_respawn')]),
    ]
    return [
        when(LEG.eq(0) & ~(floor(LEFT) < 0x410), [LEG.set(1)]),
        when(LEG.eq(1) & ~(floor(TOP) > 0x330), [LEG.set(2)]),
        when(LEG.eq(2) & ~(floor(LEFT) < 0x650), [LEG.set(3)]),
        when(LEG.eq(3) & ~(floor(TOP) > 0x2F0), [LEG.set(4)]),
        when(LEG.eq(4) & ~(floor(LEFT) < 0x910), [LEG.set(5)]),
        when(LEG.eq(5) & ~(floor(TOP) < 0x320), [LEG.set(6)]),
        # loc_59F00 unlocks scroll into the escape shaft once Camera_X >= $BBF and Player_1 X >= $C50
        when(LEG.eq(6) & ~(floor(LEFT) < 0xBBF) & ~(floor(X) < 0xC50), [
            PHASE.set(2), TICKS.set(0), V.lrz_armed.set(0), V.lrz_lava.set(-0x612),
            V.s3k_cam_min_x.set(0xAA0), V.s3k_cam_max_x.set(0xC60),
            V.s3k_cam_min_y.set(-0x5D0), V.s3k_cam_max_y.set(-180),
        ], else_=step_and_clamp),
    ]


def _current():
    # loc_59FDC builds pressure to 128 across routine 4, then drains over 128 ticks before submerging
    flow, drift = V.lrz_current, V.lrz_drift
    return [
        when(TICKS > 120, [
            when(CYCLE.eq(35), [V.lrz_spacing.set(128)]),
            when((CYCLE > 34) & (CYCLE < 699), [
                when(flow * SIDE < 128, [flow.change(SIDE)]),
                drift.set((flow + SIDE * floor((CYCLE - 34) / 4)) / 128),
            ], else_=[
                when((CYCLE > 698) & (CYCLE < 827), [
                    when(~flow.eq(0), [flow.change(0 - SIDE)]), drift.set(flow / 128),
                ], else_=[flow.set(0), drift.set(0)]),
            ]),
        ]),
    ]


def _arena():
    # loc_59FFA drains Events_bg+$0A by 1 a tick until 0, then loc_59D66 switches to the flat lava plane
    drain = [
        when(V.lrz_current > 0, [V.lrz_current.change(-1)], else_=[
            when(V.lrz_current < 0, [V.lrz_current.change(1)]),
        ]),
        V.lrz_drift.set(V.lrz_current / 128),
    ]
    return [
        when(PHASE.eq(2), [
            TICKS.change(1),
            when(V.lrz_armed.eq(0), [
                *_bounds(V, 0xA00, 0xD00), _p2_bounds(0xA00, 0xD00),
                # loc_59C8C locks the arena only once Camera_X == $A00 and Camera_Y == Camera_max_Y ($560)
                when(V.camera_native_x.eq(0xAA0) & V.camera_native_y.eq(-0x5D0), [
                    V.lrz_armed.set(1), V.lrz_lava.set(-0x612),
                    V.lrz_current.set(0), V.lrz_drift.set(0), V.lrz_spacing.set(0), V.lrz_immune.set(0),
                    V.s3k_boss_camera_lock.set(1),
                    V.s3k_cam_min_x.set(0xAA0), V.s3k_cam_max_x.set(0xAA0),
                    V.s3k_cam_min_y.set(-0x5D0), V.s3k_cam_max_y.set(-0x5D0),
                ]),
            ], else_=[
                *_bounds(V, 0xA00, 0xB40), _p2_bounds(0xA00, 0xB40),
                V.lrz_lava.set(-0x612),
                # loc_797C6 waits until the claimed subtype-0 platform reaches $612 and sets _unkFA88 bit 0
                when(V.lrz_armed.eq(3), [
                    PHASE.set(3), TICKS.set(0), V.obj_boss_started.set(1), V.obj_boss_hp.set(14),
                    V.lrz_current.set(0), V.lrz_drift.set(0), V.lrz_spacing.set(0), V.lrz_immune.set(0),
                ]),
            ]),
        ], else_=[
            when(PHASE.eq(3), [
                TICKS.change(1), *_bounds(V, 0xA00, 0xB40), _p2_bounds(0xA00, 0xB40),
                V.lrz_lava.set(-0x612), *_current(),
                # loc_797C6 loads 120 into Obj_Wait, so loc_797EC switches to mus_EndBoss on tick 121
                when(TICKS.eq(121), [broadcast('boss_music_start')]),
                # loc_79F9A/loc_79FC6: keep lava hot and draining, keep camera locked, sink hull 127 ticks
                when(V.obj_boss_hp.eq(0), [
                    *_defeat(4, 30, cool=False, ticks=1, sound=None),
                    V.lrz_spacing.set(0), V.lrz_drift.set(V.lrz_current / 128),
                ]),
            ], else_=[
                when(PHASE.eq(4), [
                    TICKS.change(1), *drain, *_bounds(V, 0xA00, 0xB40), _p2_bounds(0xA00, 0xB40),
                    # sub_868F8 runs 65 decrements after the open tick (lrz_spacing=1 on open, 66 on T_hit+66)
                    when(V.lrz_opened, [
                        V.lrz_spacing.change(1),
                        when((V.lrz_spacing > 65) & V.grounded, [call('s3k_act_clear')]),
                    ]),
                ], else_=[
                    when(PHASE.eq(5), [
                        TICKS.change(1),
                        # loc_799E0 spawns Obj_Song_Fade_Transition for mus_LRZ2 (90 + 1 ticks)
                        when(TICKS.eq(91), [V.s3k_music_override.set('lava-reef-act2'), broadcast('music_start')]),
                        *_bounds(V, 0xA00, V.s3k_cam_max_x + 0xA0), _p2_bounds(0xA00, V.s3k_cam_max_x + 0xA0),
                        # Obj_StartNewLevel at ($FE8, $5E0) w/ word_86426 [-$10, $20, -$80, $100]
                        when(~(floor(X) < 0xFD8) & (floor(X) < 0xFF8)
                             & ~(floor(0 - Y) < 0x560) & (floor(0 - Y) < 0x660), [call('s3k_start_new_level')]),
                    ]),
                ]),
            ]),
        ]),
    ]


def _chase(c):
    chars = characters_live(c['view'])
    lock_p2 = [
        assist.drop(),
        when(V.s3k_sidekick.eq(1), [V.s3k_cpu_routine.set(LOCKED_P2), V.s3k_cpu_auto_jump.set(0)]),
    ] if chars else []
    unlock_p2 = [
        when(V.s3k_cpu_routine.eq(LOCKED_P2), [
            when(V.s3k_sidekick.eq(2), [V.s3k_cpu_routine.set(ROUTINE['respawn'])],
                 else_=[V.s3k_cpu_routine.set(ROUTINE['follow'])]),
        ]),
    ] if chars else []
    # Obj_LRZ3Autoscroll loads when Camera_Y >= $300 (-$370 center): loc_78F82 locks both controls for 60 ticks,
    # then loc_78FAE waits 55 ticks for loc_793E2/loc_85E64/loc_79486 before unlocking and starting the 480-tick wait
    return [
        when(PHASE.eq(0), [
            *_bounds(V, 0, 320), _p2_bounds(0, 320),
            # loc_59B78 locks Camera_min_Y_pos to $430 once Camera_Y_pos reaches $430 (-$4A0 center)
            when(~(V.camera_native_y > -0x4A0), [V.s3k_cam_max_y.set(-0x4A0), V.s3k_cam_min_y.set(-0x4A0)]),
            when(V.lrz_armed.eq(0), [
                *unlock_p2,
                when(~(V.camera_native_y > -0x370), [
                    V.lrz_armed.set(1), TICKS.set(0),
                ]),
            ], else_=[
                TICKS.change(1), V.s3k_ctrl_locked.set(1), *lock_p2,
                when(V.lrz_armed.eq(1) & TICKS.eq(60), [V.lrz_armed.set(2)]),
                # byte_7968C skips the first entry, then shows five frames for five ticks each
                when(TICKS.eq(85), [broadcast('sfx_super_transform')]),
                when(V.lrz_armed.eq(2) & TICKS.eq(115), [
                    PHASE.set(1), V.lrz_armed.set(0), V.lrz_hot.set(1), TOP.set(0x430), TICKS.set(-480),
                    V.s3k_ctrl_locked.set(0), *unlock_p2,
                    V.lrz_shake.set(30), broadcast('sfx_super_emerald'), *patch(3, FLOOR),
                ]),
            ]),
        ], else_=[
            when(PHASE.eq(1), [
                TICKS.change(1),
                when(TICKS > 0, [call('lrz_scroll')], else_=[
                    *_bounds(V, floor(LEFT), floor(LEFT) + 320), _p2_bounds(floor(LEFT), floor(LEFT) + 320),
                    when(LEG.eq(0) & TICKS.eq(-192), [broadcast('sfx_missile_shoot')]),
                ]),
                # loc_79072 resumes the siren after the wait. the ship drops out of the native view on scroll step 571
                when((LEG < 2) & ((TICKS < -191) | ((TICKS > 0) & (TICKS < 572)))
                     & ((V.stage_ticks + 1) % 16).eq(0), [broadcast('sfx_robotnik_siren')]),
                # loc_79118 blasts the floor pair on the tick after missile 2 impacts (objects_motion t0+125 -> TICKS t0+126)
                *[when(TICKS.eq(missile_tick(x) + 126) & LEG.eq(0), [
                    *patch(3, pair), V.lrz_shake.set(8), broadcast('sfx_boss_explosion'),
                ]) for x, pair in BLASTS.items()],
            ], else_=_arena()),
        ]),
    ]


def procedures(c):
    scripts = {1: ('fight the mechanical hand', _hand), 2: ('escape the boulder', lambda: _boulder(c)),
               3: ('cross the molten cavern', lambda: _chase(c))}
    result = [procedure(f'lrz_event_{act}', scripts[act][1](), label=scripts[act][0]) for act in c['acts']]
    if c['has'](3):
        result.append(procedure('lrz_scroll', _scroll(c), label='follow the missile path',
                                comment='Use the original 320 pixel camera for the chase limits, even in widescreen. '
                                        'Player 2 keeps loc_59F3C movem.w low-word ground speed sign extension.'))
    return result
