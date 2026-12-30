# zones/sky-sanctuary/events/routes.py
# follow the descending beam, bridge opening, arena gates and spiral escape

from engine.core.animate import cx, cy
from engine.core.blocks import L, V, abs_, broadcast, call, floor, when
from engine.core.tables import read_table
from engine.game import bound_left, bound_right, level_bound, shift_frame
from engine.player.characters import CHAR, P1, P2
from engine.player.physics import clear_actions
from engine.player.sidekick_ai import ROUTINE
from engine.player.tails import ANIM
from zones.sky_sanctuary.bosses.encounters import (
    ARENA_LEFT, ARENA_RIGHT, ARENA_SURFACE, BEAT, CRANE, ESCAPE, GHZ, LOCK, MECHA, MTZ, PAN, PAN_START, PHASE, RECHARGE,
    RESCUE, RESTART, SUPER, SUPER_FALL, THROW, TIME, X, Y, arena, ship_y, start,
)

INTRO = V.ssz_intro
BRIDGE = V.ssz_bridge
CLAW_TOP = -0x430 - 0x23
BEAM_X = 0x100
BEAM_Y = -0xC4E
ACT1_FLOOR = V.collision_radius - 0x680
ACT1_P2_FLOOR = P2.collision_radius - 0x680
ACT2_FLOOR = V.collision_radius - 0x4C0


def free_camera():
    return [
        V.s3k_cam_min_x.set(cx(0)), V.s3k_cam_max_x.set(cx(0x19A0)),
        V.s3k_cam_min_y.set(-1000000000), V.s3k_cam_max_y.set(1000000000),
        V.s3k_boss_camera_lock.set(0),
    ]


def _height_limits():
    # sub_575EA only installs a bound the native camera has reached on the correct side
    upper = read_table('zones/sky-sanctuary/assets/tables/events-routes.json', 'UPPER', tuple, 4)
    lower = read_table('zones/sky-sanctuary/assets/tables/events-routes.json', 'LOWER', tuple, 6)
    native = V.camera_native_y

    def bound(table, field, above):
        result = []
        for end, top in reversed(table):
            limit = cy(top)
            reached = native < limit + 1 if above else native > limit - 1
            result = [when(V.player_x < end, [when(reached, [field.set(limit)])], else_=result)]
        return result

    return [when((native > cy(0xE00)) & (native < cy(0x100) + 1), [
        bound(upper, V.s3k_cam_max_y, True), bound(lower, V.s3k_cam_min_y, False),
    ])]


def camera_lock(c):
    return [
        when(INTRO > 0, [V.camera_y.set(V.player_y - 11), V.camera_native_y.set(V.camera_y)]),
        # the drawn camera normally eases to a new bound at two pixels per tick
        when(PHASE.eq(ESCAPE) | PHASE.eq(PAN) | (PHASE.eq(SUPER_FALL) & (V.ssz_escape_step > 1)) | PHASE.eq(RESCUE), [
            V.camera_x.set(V.s3k_cam_min_x), V.camera_native_x.set(V.camera_x),
        ]),
        # loc_7C9F6 scrolls six pixels a tick to the second screen, ahead of the left bound
        when(PHASE.eq(RECHARGE) & (TIME > LOCK - 1), [
            V.camera_x.set(cx(ARENA_LEFT) + 6 * (TIME - LOCK)),
            when(V.camera_x > V.s3k_cam_max_x, [V.camera_x.set(V.s3k_cam_max_x)]), V.camera_native_x.set(V.camera_x),
        ]),
        when(PHASE.eq(ESCAPE) | (PHASE.eq(SUPER_FALL) & (V.ssz_escape_step > 1)) | PHASE.eq(RESCUE), [
            V.camera_y.set(V.s3k_cam_min_y), V.camera_native_y.set(V.camera_y),
        ]),
    ]


def hold(value):
    return [V.s3k_player_hold.set(value), V.s3k_ctrl_locked.set(value), V.obj_standing.set(0)]


def _float_lift(step):
    return 0 - floor(0 - step * (129 - step) / 64)


def _float_step(rider, counter, tails_test=None):
    # Gradual_SwingOffset($20000, $800) rises 65 pixels over 65 ticks from a rolled hold
    step = 65 - counter
    roll_tails = [rider.tails_anim.set(ANIM['roll']), rider.tails_anim_phase.set(V.stage_ticks / 2)]
    set_tails = roll_tails if tails_test is None else [when(tails_test, roll_tails)]
    return [
        when(step > 0, [
            rider.player_y.change(_float_lift(step) - _float_lift(step - 1)),
            rider.previous_y.set(rider.player_y),
        ]),
        rider.grounded.set(0), rider.rolling.set(1), rider.player_pose.set('jump'), *set_tails,
        counter.change(-1),
    ]


def _beam_partner():
    return when(V.s3k_sidekick > 0, [
        V.s3k_sidekick.set(5), P2.s3k_player_hold.set(1),
        P2.player_x.set(BEAM_X), P2.player_y.set(V.player_y),
        P2.previous_x.set(BEAM_X), P2.previous_y.set(V.player_y),
        P2.vx.set(0), P2.vy.set(0), P2.obj_standing.set(0),
    ])


def _start_partner_float():
    return [
        P2.player_x.set(BEAM_X), P2.player_y.set(BEAM_Y),
        when(V.kill_y > BEAM_Y, [P2.player_y.set(V.player_y)]),
        P2.previous_x.set(P2.player_x), P2.previous_y.set(P2.player_y),
        P2.vx.set(0), P2.vy.set(0), P2.ground_speed.set(0), P2.obj_standing.set(0),
        P2.obj_controlled.set(0), P2.obj_boss_controlled.set(0), P2.obj_tunnel.set(0),
        P2.s3k_player_hold.set(0), P2.invulnerable_ticks.set(0), P2.hurt_active.set(0),
        P2.facing.set(1), P2.s3k_collision_plane.set(0), P2.s3k_player_priority.set(0),
        V.s3k_sidekick.set(3), V.ssz_partner_float.set(65),
        *_float_step(P2, V.ssz_partner_float),
    ]


def _release_partner():
    # Obj_57DCC restores cpu follow once its 65-tick float reaches the top
    return [
        P2.previous_x.set(P2.player_x), P2.previous_y.set(P2.player_y),
        P2.vx.set(0), P2.vy.set(0), P2.ground_speed.set(0), P2.obj_standing.set(0),
        P2.s3k_player_hold.set(0), P2.grounded.set(0), P2.rolling.set(0), P2.player_pose.set('fall'),
        V.s3k_sidekick.set(1), V.s3k_cpu_routine.set(ROUTINE['follow']), V.s3k_cpu_flight_timer.set(0),
    ]


def partner_beam():
    return when(V.s3k_sidekick > 0, [
        when(V.ssz_partner_delay > 0, [
            V.ssz_partner_delay.change(-1),
            when(V.ssz_partner_delay.eq(0), _start_partner_float(), else_=[
                V.s3k_sidekick.set(5), P2.s3k_player_hold.set(1),
                P2.player_x.set(BEAM_X), P2.player_y.set(BEAM_Y),
                P2.previous_x.set(BEAM_X), P2.previous_y.set(BEAM_Y),
            ]),
        ], else_=[
            when(V.ssz_partner_float > 0, [
                V.s3k_sidekick.set(3), P2.s3k_player_hold.set(0),
                *_float_step(P2, V.ssz_partner_float),
                when(V.ssz_partner_float.eq(0), _release_partner()),
            ]),
        ]),
    ])


def arrival(act):
    # Obj_57C1E climbs 8 px/tick, then Obj_57D64 floats 65 px curled before releasing control
    arm_partner = when(V.s3k_sidekick > 0, [
        V.ssz_partner_delay.set(12), V.ssz_partner_float.set(0),
        V.s3k_sidekick.set(5), P2.s3k_player_hold.set(1),
        P2.player_x.set(BEAM_X), P2.player_y.set(BEAM_Y),
        P2.previous_x.set(BEAM_X), P2.previous_y.set(BEAM_Y),
        P2.vx.set(0), P2.vy.set(0), P2.obj_standing.set(0),
    ])
    start_float_act1 = [when(BRIDGE < 96, [V.s3k_cam_min_y.set(cy(0xBC0))]), arm_partner]
    start_float_act2 = [V.s3k_player_priority.set(1), arena(0, 0x400)]
    release_act2 = [start(CRANE, 'end-boss', 0x220, -0x4A0)]
    return [
        when(INTRO > 0, [
            INTRO.change(-1), V.player_y.change(8), V.previous_y.set(V.player_y), V.player_pose.set('jump'),
            _beam_partner() if act == 1 else [],
            when(INTRO.eq(0), [
                V.s3k_player_hold.set(0), V.obj_boss_controlled.set(1), V.s3k_ctrl_locked.set(1),
                V.obj_standing.set(0), V.grounded.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
                V.rolling.set(1), V.player_pose.set('jump'),
                when(V.s3k_char.eq(CHAR['tails']), [
                    V.tails_anim.set(ANIM['roll']), V.tails_anim_phase.set(V.stage_ticks / 2),
                ]),
                V.ssz_float.set(65),
                *(start_float_act1 if act == 1 else start_float_act2),
            ]),
        ], else_=[
            *_float_step(P1, V.ssz_float, V.s3k_char.eq(CHAR['tails'])),
            when(V.ssz_float.eq(0), [
                V.obj_boss_controlled.set(0), V.s3k_ctrl_locked.set(0),
                V.grounded.set(0), V.rolling.set(0), V.vx.set(0), V.vy.set(0), V.player_pose.set('fall'),
                *([] if act == 1 else release_act2),
            ]),
        ]),
    ]


def _island_swing():
    # loc_57B76 rocks the background islands 32 px each way, 257 ticks per half-cycle; positive lifts them
    beat = V.stage_ticks % 257
    return floor(beat * (257 - beat) / 512 * (1 - 2 * (floor(V.stage_ticks / 257) % 2)))


def _guide_float():
    # Obj_57E34 runs Gradual_SwingOffset($20000, $800) for 65 ticks from -$C4E to -$C0D
    step = 65 - V.ssz_guide_timer
    return [
        when(step > 0, [V.ssz_guide_y.change(_float_lift(step) - _float_lift(step - 1))]),
        V.ssz_guide_timer.change(-1),
        when(V.ssz_guide_timer.eq(0), [V.ssz_guide_phase.set(3), V.ssz_guide_vy.set(0)]),
    ]


def _guide_death_egg():
    # loc_659CC -> loc_65A30 ($100 wait) -> loc_65A4A rises 0.25 px/tick until clearing Camera_Y_pos - $38
    de_top = floor(0 - V.ssz_de_y) - floor(_island_swing() / 4)
    cam_cut = floor(0 - V.camera_native_y) - 0xA8
    return when(V.ssz_de_phase > 0, [
        when(V.ssz_de_phase.eq(1), [
            V.ssz_de_y.change(0.25), V.ssz_de_timer.change(-1),
            when(V.ssz_de_timer < 0, [V.ssz_de_phase.set(2)]),
        ], else_=[
            when((V.stage_ticks % 32).eq(0), [broadcast('sfx_missile_shoot')]),
            V.ssz_de_y.change(0.25),
            when(de_top < cam_cut, [
                V.ssz_de_phase.set(0), V.ssz_guide_phase.set(5), V.ssz_guide_timer.set(13),
            ]),
        ]),
    ])


def _guide_run():
    # loc_65814..loc_658F2: 13-tick pause, hop 1 to ($14A, -$C6C), run to $2A8, chasm leap to ($3A0, -$C64)
    phase = V.ssz_guide_phase
    return [
        when(phase.eq(5), [
            V.ssz_guide_timer.change(-1),
            when(V.ssz_guide_timer.eq(0), [phase.set(6), V.ssz_guide_vy.set(3)]),
        ], else_=[
            when(phase.eq(6), [
                V.ssz_guide_x.change(2), V.ssz_guide_y.change(V.ssz_guide_vy),
                V.ssz_guide_vy.change(-56 / 256),
                when(~(V.ssz_guide_vy > 0) & ~(V.ssz_guide_y > -0xC6D), [
                    V.ssz_guide_y.set(-0xC6C), V.ssz_guide_vy.set(0), phase.set(7),
                ]),
            ], else_=[
                when(phase.eq(7), [
                    V.ssz_guide_x.change(3),
                    when(~(V.ssz_guide_x < 0x2A8), [phase.set(8), V.ssz_guide_vy.set(6)]),
                ], else_=[
                    when(phase.eq(8), [
                        V.ssz_guide_x.change(4.5), V.ssz_guide_y.change(V.ssz_guide_vy),
                        V.ssz_guide_vy.change(-56 / 256),
                        when(~(V.ssz_guide_vy > 0) & ~(V.ssz_guide_x < 0x380) & ~(V.ssz_guide_y > -0xC65), [
                            V.ssz_guide_y.set(-0xC64), V.ssz_guide_vy.set(0), phase.set(9),
                        ]),
                    ]),
                ]),
            ]),
        ]),
    ]


def bridge_guide():
    # Obj_57E34 -> CutsceneKnux_SSZ (loc_65730..loc_6594A) gates Events_bg+$08 & exposes guide/death egg clock
    phase = V.ssz_guide_phase
    offscreen = (V.camera_native_x > 0x4C0) | (V.camera_native_y > -0xB54) | (V.camera_native_y < -0xD54)
    early = [
        when(phase.eq(1), [
            V.ssz_guide_timer.change(-1),
            when(V.ssz_guide_timer.eq(0), [
                phase.set(2), V.ssz_guide_timer.set(65),
                V.ssz_guide_x.set(BEAM_X), V.ssz_guide_y.set(BEAM_Y), *_guide_float(),
            ]),
        ], else_=[
            when(phase.eq(2), _guide_float(), else_=[
                when(phase.eq(3), [
                    # loc_65794 drops under MoveSprite_LightGravity ($20) with y_radius $33 to -$C4C
                    V.ssz_guide_y.change(V.ssz_guide_vy), V.ssz_guide_vy.change(-1 / 8),
                    when(~(V.ssz_guide_y > -0xC4D), [
                        V.ssz_guide_y.set(-0xC4C), V.ssz_guide_vy.set(0), phase.set(4),
                        V.ssz_de_phase.set(1), V.ssz_de_y.set(-0xC68), V.ssz_de_timer.set(0x100),
                    ]),
                ], else_=[
                    when((V.stage_ticks % 16).eq(0), [broadcast('sfx_death_egg_rise_quiet')]),
                ]),
            ]),
        ]),
    ]
    return [
        when(BRIDGE < 96, [
            when(phase.eq(0), [
                phase.set(1), V.ssz_guide_timer.set(96),
                V.ssz_guide_x.set(BEAM_X), V.ssz_guide_y.set(BEAM_Y), V.ssz_guide_vy.set(0),
            ]),
            when(phase < 5, early, else_=_guide_run()),
            _guide_death_egg(),
        ], else_=[when(phase.eq(9) & offscreen, [phase.set(0)])]),
    ]


def _bridge():
    return [
        BRIDGE.change(1),
        when(BRIDGE.eq(1), [broadcast('sfx_switch')]),
        when(BRIDGE.eq(45), [broadcast('sfx_door_open')]),
        when(BRIDGE.eq(96), [
            free_camera(), V.checkpoint_x.set(0x140), V.checkpoint_y.set(-0xC6C),
            # loc_44FBA clears Saved_timer alone, so the HUD clock runs on
            V.obj_checkpoint_number.set(1), V.s3k_checkpoint_timer.set(0),
        ]),
    ]


def _transport():
    # loc_456F4 lifts 0.5 px/tick for 60 ticks; loc_457BE ascends 16 px/tick; loc_4581C floats 65 px
    return [
        when(V.ssz_charge > 0, [
            V.ssz_charge.change(-1),
            when((V.ssz_charge > 0) & (V.ssz_charge < 61) & (V.ssz_charge % 2).eq(1), [
                V.player_y.change(1), V.previous_y.set(V.player_y),
            ]),
            when(V.ssz_charge.eq(0), [
                V.obj_boss_controlled.set(0), V.s3k_player_hold.set(1),
                broadcast('sfx_transporter'), free_camera(),
            ]),
        ], else_=[
            when(V.ssz_travel > 0, [
                when(V.ssz_travel > 1, [shift_frame(0, 16, with_sidekick=False)], else_=[
                    V.player_y.change(16), V.previous_y.change(16),
                ]),
                V.ssz_travel.change(-1),
                when(V.ssz_travel.eq(0), [
                    V.s3k_player_hold.set(0), V.obj_boss_controlled.set(1), V.s3k_ctrl_locked.set(1),
                    V.grounded.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
                    V.rolling.set(1), V.player_pose.set('jump'),
                    when(V.s3k_char.eq(CHAR['tails']), [
                        V.tails_anim.set(ANIM['roll']), V.tails_anim_phase.set(V.stage_ticks / 2),
                    ]),
                    V.ssz_float.set(65),
                ]),
            ], else_=[
                *_float_step(P1, V.ssz_float, V.s3k_char.eq(CHAR['tails'])),
                when(V.ssz_float.eq(0), [
                    V.ssz_pad.set(0), V.obj_boss_controlled.set(0), V.s3k_ctrl_locked.set(0),
                    V.grounded.set(0), V.rolling.set(0), V.vx.set(0), V.vy.set(0), V.player_pose.set('fall'),
                ]),
            ]),
        ]),
    ]


def _ruins():
    x, y = V.player_x, V.player_y
    return [
        free_camera(), _height_limits(),
        # sub_575EA pins the camera on the left and right approaches until their battles finish
        when(~V.ssz_ghz & (y > -0x880) & (y < -0x43F), [
            V.s3k_cam_min_x.set(cx(0x160)),
            when((x < 0x211) & (y < -0x7BF) & V.grounded, [
                arena(0x160, 0x7C0), start(GHZ, 'end-boss', 0x270, -0x780),
            ]),
        ]),
        when(~V.ssz_mtz & (y > -0x440), [
            V.s3k_cam_max_x.set(cx(0x1660)),
            when((x > 0x16EF) & (y < -0x41F) & V.grounded, [
                arena(0x1660, 0x380), start(MTZ, 'end-boss', 0x1700, -0x300),
            ]),
        ]),
        when((x > 0x1A2F) & (y > -0x680) & (y < -0x560), [
            arena(0x19A0, 0x5C0), start(MECHA, 'end-boss', 0x1B00, -0x660),
        ]),
    ]


def results_done(c, clear):
    if not c['has'](1):
        return clear
    return [when(V.s3k_act.eq(1), [
        V.s3k_transition_state.set(0), V.s3k_transition_lock.set(2), V.s3k_ctrl_locked.set(1),
        PHASE.set(ESCAPE), TIME.set(0), V.ssz_escape_step.set(0), V.ssz_escape_jump.set(0),
        V.ssz_escape_collapse.set(0), V.ssz_escape_turn.set(0),
    ], else_=clear)]


def _hide_riders(value):
    # object_control 3 parks both players on blank frame 0
    return [V.s3k_player_hold.set(value), V.s3k_p2_s3k_player_hold.set(value)]


def _clear_partner():
    return [
        P2.vx.set(0), P2.vy.set(0), P2.grounded.set(0), P2.ground_speed.set(0),
        P2.rolling.set(0), P2.spin_charge.set(0), P2.s3k_jumping.set(0),
        P2.obj_standing.set(0), P2.obj_controlled.set(0), P2.obj_boss_controlled.set(0),
        P2.obj_tunnel.set(0), P2.hurt_active.set(0), P2.invulnerable_ticks.set(0),
        P2.s3k_player_priority.set(0),
        P2.s3k_char_state.set(0), P2.s3k_char_timer.set(0), P2.s3k_char_attack.set(0), P2.tails_flap.set(0),
        P2.obj_player_pose.set(''),
    ]


def _escape_start():
    # loc_572CE reclaims both riders visibly and waits 30 ticks before panning camera y
    folded_p2_y = P2.player_y - V.s3k_sidekick_fold_y
    off_arena = (abs_(P2.player_x - 0x1A40) > 320) | (abs_(folded_p2_y - V.camera_y) > 192)
    lost = off_arena | (V.s3k_sidekick.eq(2) & V.s3k_cpu_routine.eq(ROUTINE['respawn']))
    return [
        arena(0x19A0, 0x5C0), V.ssz_partner_delay.set(0), V.ssz_partner_float.set(0),
        V.ssz_escape_step.set(1), V.ssz_escape_jump.set(0),
        V.ssz_escape_collapse.set(0), V.ssz_escape_turn.set(0),
        clear_actions(), call('s3k_char_clear'), V.vx.set(0), V.vy.set(0), V.s3k_jumping.set(0),
        V.obj_tunnel.set(0), V.obj_controlled.set(0), V.obj_boss_controlled.set(0),
        V.hurt_active.set(0), V.invulnerable_ticks.set(0), V.s3k_player_priority.set(0),
        V.s3k_assist.set(0), V.s3k_assist_trigger.set(0),
        when(V.obj_player_pose.eq('carried'), [V.obj_player_pose.set('')]),
        V.s3k_player_hold.set(0),
        when(V.s3k_sidekick > 0, [
            when(~V.s3k_sidekick_fold_y.eq(0), [
                P2.player_y.set(folded_p2_y), P2.previous_y.set(P2.player_y), V.s3k_sidekick_fold_y.set(0),
            ]),
            *_clear_partner(),
            when(lost, [
                P2.s3k_player_hold.set(1), P2.player_x.set(0x1A40), P2.player_y.set(ACT1_P2_FLOOR),
                P2.previous_x.set(P2.player_x), P2.previous_y.set(P2.player_y),
            ], else_=[
                P2.s3k_player_hold.set(0),
                P2.player_pose.set('idle'), P2.tails_anim.set(ANIM['idle']), P2.tails_anim_ticks.set(0),
            ]),
            V.s3k_sidekick.set(3),
        ]),
    ]


def _settle_escape_rider(rider, floor_y, tails_test=None):
    idle_tails = [rider.tails_anim.set(ANIM['idle']), rider.tails_anim_ticks.change(1)]
    set_tails = idle_tails if tails_test is None else [when(tails_test, idle_tails)]
    on_floor = [
        rider.player_y.set(floor_y), rider.vy.set(0), rider.grounded.set(1), rider.surface_angle.set(0),
        rider.player_pose.set('idle'), *set_tails,
    ]
    falling = [
        rider.player_pose.set('fall'), *set_tails,
        rider.player_y.change(rider.vy), rider.vy.change(-56 / 256),
        when(~(rider.player_y > floor_y), on_floor),
    ]
    sync = [rider.previous_x.set(rider.player_x), rider.previous_y.set(rider.player_y)] if rider is P2 else []
    return when(rider.s3k_player_hold.eq(0), [when(rider.player_y > floor_y, falling, else_=on_floor), *sync])


def _opening_jump(rider, start, tails_test=None):
    # sub_58002 jumps at $680 with $38 gravity, steers toward $1A40 while rising, and hides once upward motion ends
    elapsed = V.ssz_escape_jump - start
    rise = 6.5 - elapsed * 0.21875
    steer = when(rider.player_x < 0x1A3E, [rider.player_x.change(2), rider.vx.set(2), rider.facing.set(1)], else_=[
        when(rider.player_x > 0x1A42, [rider.player_x.change(-2), rider.vx.set(-2), rider.facing.set(-1)], else_=[
            rider.player_x.set(0x1A40), rider.vx.set(0),
        ]),
    ])
    spin = [rider.tails_anim.set(ANIM['roll']), rider.tails_anim_phase.set(TIME / 2)]
    tails_spin = spin if tails_test is None else [when(tails_test, spin)]
    sync = [rider.previous_x.set(rider.player_x), rider.previous_y.set(rider.player_y)] if rider is P2 else []
    return [
        when((elapsed > -1) & (elapsed < 30) & rider.s3k_player_hold.eq(0), [
            when(elapsed.eq(0), [broadcast('sfx_sk_jump')]),
            steer, rider.vy.set(rise), rider.player_y.change(rise), *sync,
            rider.grounded.set(0), rider.player_pose.set('jump'), rider.rolling.set(1), *tails_spin,
        ]),
        when(elapsed.eq(30), [rider.vx.set(0), rider.vy.set(0), rider.s3k_player_hold.set(1)]),
    ]


def _escape_wait():
    # loc_57ECA waits 30 ticks before falling through into loc_57EDC on tick 30
    return [
        when((V.stage_ticks % 16).eq(0), [broadcast('sfx_big_rumble')]),
        when(~(TIME < 30), [V.ssz_escape_step.set(2)], else_=[
            _settle_escape_rider(P1, ACT1_FLOOR, V.s3k_char.eq(CHAR['tails'])),
            when(V.s3k_sidekick > 0, [_settle_escape_rider(P2, ACT1_P2_FLOOR)]),
        ]),
    ]


def _escape_pan():
    # sub_57FC0 pans camera y down to $640; $600 starts sub_58002 jumps and $60C starts floor collapse
    return [
        when(V.s3k_cam_min_y > cy(0x618), [
            when(~(V.stage_ticks % 4).eq(0), [V.s3k_cam_min_y.change(-1)]),
        ], else_=[
            when((V.stage_ticks % 2).eq(1), [V.s3k_cam_min_y.change(-1)]),
        ]),
        when(V.s3k_cam_min_y < cy(0x640), [V.s3k_cam_min_y.set(cy(0x640))]),
        V.s3k_cam_max_y.set(V.s3k_cam_min_y),
        when(V.ssz_escape_collapse.eq(0) & (V.stage_ticks % 16).eq(0), [broadcast('sfx_big_rumble')]),
        when(V.s3k_cam_min_y > cy(0x600), [
            _settle_escape_rider(P1, ACT1_FLOOR, V.s3k_char.eq(CHAR['tails'])),
            when(V.s3k_sidekick > 0, [_settle_escape_rider(P2, ACT1_P2_FLOOR)]),
        ], else_=[
            V.ssz_escape_jump.change(1),
            *_opening_jump(P1, 1, V.s3k_char.eq(CHAR['tails'])),
            when(V.s3k_sidekick > 0, [
                when(V.ssz_escape_jump < 5, [_settle_escape_rider(P2, ACT1_P2_FLOOR)]),
                *_opening_jump(P2, 5),
            ]),
        ]),
        when(~(V.s3k_cam_min_y > cy(0x60C)), [
            V.ssz_escape_collapse.change(1),
            when(V.ssz_escape_collapse.eq(1), [broadcast('sfx_collapse')]),
        ]),
        when(~(V.s3k_cam_min_y > cy(0x640)), [*_hide_riders(1), V.ssz_escape_step.set(3)]),
    ]


def _escape_rise():
    # loc_57360 raises the tower after sub_5750C finishes, then loc_57F3E waits 15 ticks and pans up to $5BE
    return [
        V.ssz_escape_collapse.change(1),
        when(~(V.ssz_escape_collapse < 125) & V.ssz_tower.eq(0), [call('ssz_raise_tower')]),
        when(V.ssz_escape_collapse > 139, [
            when((V.stage_ticks % 16).eq(0), [broadcast('sfx_big_rumble')]),
            V.s3k_cam_min_y.change(2), V.s3k_cam_max_y.set(V.s3k_cam_min_y),
            when(V.s3k_cam_min_y > cy(0x5C0), [V.ssz_escape_step.set(4)]),
        ]),
    ]


def _spiral_rider(rider, step, turn, jump_at, tails_test=None):
    # sub_5806E uses byte_587B4 & byte_58824; feet sit 19 px under source centre for both sonic & tails
    slot = step % 112
    front = (slot < 28) | (slot > 83)
    run_tails = [rider.tails_anim.set(ANIM['run']), rider.tails_anim_phase.set(turn / 2)]
    roll_tails = [rider.tails_anim.set(ANIM['roll']), rider.tails_anim_phase.set(turn / 2)]
    sync = [rider.previous_x.set(rider.player_x), rider.previous_y.set(rider.player_y)] if rider is P2 else []
    return [
        when(turn < jump_at, [
            rider.player_x.set(0x1A40 + L.ssz_spiral_x[slot + 1]),
            rider.player_y.set(
                -0x570 + 112 * floor(step / 112) + L.ssz_spiral_y[slot + 1] - 19 + rider.collision_radius
            ),
            *sync,
            rider.facing.set(2 * front - 1),
            rider.s3k_player_priority.set(front * 1),
            rider.player_pose.set('run'), rider.rolling.set(0), rider.ground_speed.set(8),
            *(run_tails if tails_test is None else [when(tails_test, run_tails)]),
        ]),
        when(turn.eq(jump_at), [
            # sub_5806E preserves high_priority from the preceding front-of-tower step on takeoff
            rider.facing.set(1),
            rider.vx.set(4), rider.vy.set(6.5), rider.grounded.set(0),
            rider.player_pose.set('jump'), rider.rolling.set(1),
            *(roll_tails if tails_test is None else [when(tails_test, roll_tails)]),
            broadcast('sfx_sk_jump'),
        ]),
        when((turn > jump_at) & (turn < jump_at + 31), [
            rider.vx.set(4), rider.vy.set(6.5 - (turn - jump_at - 1) * 0.21875),
            rider.player_x.change(4), rider.player_y.change(rider.vy), *sync,
            rider.player_pose.set('jump'), rider.rolling.set(1),
            *(roll_tails if tails_test is None else [when(tails_test, roll_tails)]),
            when(turn.eq(jump_at + 30), [rider.vx.set(0), rider.vy.set(0), rider.s3k_player_hold.set(1)]),
        ]),
    ]


def _escape_spiral():
    # sub_58048 runs $70 ticks per lap with p2 eight steps behind p1, clamping camera y at $110
    turn = V.ssz_escape_turn
    jump = 9 * 112 + 16 - 8
    cam_target = -0x570 + turn + 9
    return [
        when(turn.eq(0), [
            V.s3k_player_hold.set(0), V.invulnerable_ticks.set(0),
            when(V.s3k_sidekick > 0, [
                V.s3k_sidekick.set(3), P2.s3k_player_hold.set(0), P2.invulnerable_ticks.set(0),
            ]),
        ]),
        when(turn < jump, [
            when(((V.stage_ticks + 8) % 16).eq(0), [broadcast('sfx_death_egg_rise_loud')]),
            when((V.stage_ticks % 16).eq(0), [broadcast('sfx_big_rumble')]),
        ]),
        *_spiral_rider(P1, turn + 9, turn, jump, V.s3k_char.eq(CHAR['tails'])),
        when(V.s3k_sidekick > 0, [V.s3k_sidekick.set(3), *_spiral_rider(P2, turn + 1, turn, jump + 8)]),
        when(cam_target > cy(0x110), [
            when(V.s3k_cam_min_y < cy(0x110), [
                V.s3k_cam_min_y.change(2),
                when(V.s3k_cam_min_y > cy(0x110), [V.s3k_cam_min_y.set(cy(0x110))]),
            ]),
        ], else_=[
            when(V.s3k_cam_min_y < cam_target, [
                V.s3k_cam_min_y.change(2),
                when(V.s3k_cam_min_y > cam_target, [V.s3k_cam_min_y.set(cam_target)]),
            ]),
        ]),
        V.s3k_cam_max_y.set(V.s3k_cam_min_y),
        when((turn > jump + 209) & V.s3k_act.eq(1) & (V.s3k_character < 3), [call('s3k_start_new_level')]),
        V.ssz_escape_turn.change(1),
    ]


def _escape():
    step = V.ssz_escape_step
    return [
        when(TIME.eq(1) | step.eq(0), _escape_start()),
        when(step.eq(1), _escape_wait()),
        when(step.eq(2), _escape_pan(), else_=[
            when(step.eq(4), _escape_spiral(), else_=[when(step.eq(3), _escape_rise())]),
        ]),
    ]


def ruins():
    return [
        when(PHASE.eq(0), [
            when(BRIDGE < 96, [
                # loc_57DA2 pins the top bound too once the camera is down at $BC0. the finished bridge frees both
                when(V.camera_native_y.eq(V.s3k_cam_min_y), [V.s3k_cam_max_y.set(V.s3k_cam_min_y)]),
                when(V.ssz_guide_phase.eq(9), _bridge()),
            ], else_=[
                when(V.ssz_pad > 0, _transport(), else_=[when(~V.s3k_boss_camera_lock, _ruins())]),
            ]),
        ]),
        when(~PHASE.eq(ESCAPE), level_bound(bound_left(), bound_right()), else_=_escape()),
    ]


def _seek(top, lift):
    # loc_7CAAA -> loc_7CD42 lowers claw to head height -> loc_7CD82 sweeps left & force-grabs at x <= 8
    claw, ship, step = V.ssz_claw_y, V.ssz_crane_x, V.ssz_crane_step
    # y_pos words drop the fraction, so the claw stays on whole pixels
    head = 16 - floor(0 - V.player_y)
    grab = [
        clear_actions(), call('s3k_char_clear'), V.obj_boss_controlled.set(1), V.s3k_ctrl_locked.set(1),
        V.s3k_jumping.set(0), V.hurt_active.set(0), V.invulnerable_ticks.set(0),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.player_pose.set('fall'),
        V.player_x.set(floor(ship)), *_hang(), V.facing.set(-1), broadcast('sfx_grab'),
    ]
    # loc_7CD82 reads the claw's own x, which is a tick behind the ship once it sweeps
    claw_x = floor(ship + step.eq(2) / 2)
    within = ~(V.player_x < claw_x - 12) & (V.player_x < claw_x + 12)
    return [
        when(~step.eq(1), [ship.change(-0.5)]),
        # loc_7CAAA moves before it tests, so the ship stops half a pixel under $120
        when(step.eq(0), [when(ship < 0x120, [step.set(1)], else_=[claw.set(top)])]),
        # the claw reaches head height & looks for him on the same tick, before the ship sweeps
        when(step.eq(1), [when(claw > head, [claw.change(lift - 1)], else_=[step.set(4)])]),
        when(step > 1, [
            claw.set(head), when(claw > top, [claw.set(top)]),
            when(claw < ship_y() - 0x7F, [claw.set(ship_y() - 0x7F)]),
            when((claw_x < 9) | within, grab), step.set(2),
        ]),
    ]


def _crane():
    claw, ship, step = V.ssz_claw_y, V.ssz_crane_x, V.ssz_crane_step
    # the claw hangs from the bobbing ship, so each tick's lift carries it
    top, lift = ship_y() - 0x23, ship_y() - ship_y(BEAT - 1)
    return [
        BEAT.change(1),
        when(V.obj_boss_controlled, [
            claw.change(lift),
            when(claw < top, [claw.change(1)], else_=[
                # loc_7CE1E holds one tick at the top, loc_7CAF8 turns back & loc_7CB28 tests $120 next tick
                when(step.eq(2), [step.set(3)], else_=[
                    V.facing.set(1), ship.change(0.5),
                    when(step.eq(3), [step.set(4)], else_=[
                        when(~(ship < 0x120), [
                            # loc_7B3AC spends the first tick at the far bound arming the jump animation
                            PHASE.set(PAN), TIME.set(0), V.ssz_escape_collapse.set(-1),
                            V.s3k_music_override.set('final-boss'), broadcast('boss_music_start'),
                        ]),
                    ]),
                ]),
            ]),
            V.player_x.set(floor(ship)), *_hang(),
        ], else_=_seek(top, lift)),
    ]


def _hang():
    return [V.player_y.set(V.ssz_claw_y - 0x16), V.previous_x.set(V.player_x), V.previous_y.set(V.player_y)]


def _drop():
    # loc_7CC68 moves on the throw tick too. loc_7CCC6 tests the carrier's $13 radius for negative distance
    fall = V.ssz_travel
    return [
        when(V.player_x < ARENA_LEFT + 0x120, [
            V.player_x.change(4), V.player_y.change(-0.5),
        ], else_=[
            V.player_y.change(0 - fall), fall.change(56 / 256),
            when(floor(0 - V.player_y) + 0x13 > ARENA_SURFACE, [
                V.player_y.set(ACT2_FLOOR), fall.set(0), V.grounded.set(1), V.surface_angle.set(0),
                V.obj_boss_controlled.set(0), V.s3k_ctrl_locked.set(0),
            ]),
        ]),
        V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
    ]


def _pan():
    # loc_7D11C scrolls to $100 before mecha moves. the crane reads his position before each leap step
    return [
        when((TIME > PAN_START - 1) & (V.s3k_cam_min_x < cx(ARENA_LEFT)), [
            V.s3k_cam_min_x.change(1), V.s3k_cam_max_x.set(V.s3k_cam_min_x),
        ]),
        when(V.obj_boss_controlled, [
            when(V.ssz_crane_step < THROW, _hang(), else_=_drop()),
        ]),
        when(V.ssz_escape_step.eq(7) & ~V.obj_boss_controlled, [
            PHASE.set(MECHA), TIME.set(0), V.ssz_open.set(1),
            V.ssz_escape_collapse.set(0), V.ssz_escape_jump.set(0),
        ]),
    ]


def _stop():
    # MoveSprite moves before it adds $38 but the engine adds it first, so an airborne stop carries one tick of it
    return [V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), when(~V.grounded, [V.vy.set(56 / 256)])]


def _charge():
    # loc_7B996 restarts the clock & music w/ knuckles still free. loc_7BA38 locks him 188 ticks later, loc_7C9F6's
    # sub_7D150 holds him still for the scroll & loc_7BBE0 lets go once the forced run reaches $2E0
    step = V.ssz_escape_step
    pan_ticks = 54
    # loc_7C964 sounds on flash 1 ($E88). word_7D842 loops after 137 ticks until bit 6 kills the child
    flash = TIME % 137
    spark = flash.eq(53) | flash.eq(61) | flash.eq(114) | flash.eq(0)
    return [
        when(TIME.eq(RESTART), [
            # the shared clock settles 129 to 1 this tick & counts from the next, as Update_HUD_timer does
            V.s3k_hud_timer.set(129), V.s3k_music_override.set('doomsday-act1'), broadcast('boss_music_start'),
        ]),
        when(TIME.eq(LOCK), [
            V.s3k_ctrl_locked.set(1), V.s3k_cam_max_x.set(cx(ARENA_RIGHT)),
            # a jump buffered on landing would fire on the next tick, after the lock took control
            V.spin_charge.set(0), V.jump_buffer.set(0),
            when(V.s3k_char_state > 0, [clear_actions(), call('s3k_char_clear')]),
        ]),
        when((TIME > LOCK - 1) & (TIME < LOCK + pan_ticks + 1), _stop()),
        # loc_7BB20 raises the left bound on mecha's landing
        when(step.eq(4), [V.s3k_cam_min_x.set(cx(ARENA_LEFT + 0xA0))]),
        when(step.eq(5) & ~(V.player_x < 0x2E0), [
            V.s3k_ctrl_locked.set(0), *_stop(),
            PHASE.set(SUPER), TIME.set(0), step.set(0), BEAT.set(0), V.obj_boss_hp.set(8), V.ssz_open.set(0),
        ]),
        # word_7D9EA holds main, flash 2 & flash 1 for 3, 2 & 1 ticks. loc_7BDD8 ends sparks on release
        when(PHASE.eq(RECHARGE) & (TIME > 0), [
            when((TIME < RESTART) & spark, [broadcast('sfx_mecha_spark')]),
            when((step.eq(4) & (BEAT > 0) & (BEAT % 6).eq(0)) | (step.eq(5) & ((BEAT + 27) % 6).eq(0)),
                 [broadcast('sfx_mecha_spark')]),
        ]),
    ]


def _rescue():
    # loc_7BCFC holds knuckles hidden on the shaking arena for 120 ticks before ending handoff
    return [
        when(TIME.eq(0), [
            clear_actions(), call('s3k_char_clear'), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
            V.s3k_jumping.set(0), V.hurt_active.set(0), V.invulnerable_ticks.set(0),
            V.s3k_player_hold.set(1), V.s3k_ctrl_locked.set(1), V.s3k_transition_lock.set(2),
        ]),
        # loc_8642E plays sfx_Rumble2 ($6F) every 16 ticks while the arena shakes
        when((V.stage_ticks % 16).eq(0), [broadcast('sfx_rumble_2')]),
    ]


def finale():
    return [
        # Player_LevelBound runs in his own slot, before the crane & mecha read where he is
        when(~V.obj_boss_controlled & V.s3k_player_hold.eq(0), level_bound(bound_left(), bound_right())),
        when(PHASE.eq(CRANE), _crane()), when(PHASE.eq(PAN), _pan()),
        when(PHASE.eq(RECHARGE), _charge()),
        when(PHASE.eq(SUPER_FALL) & (V.ssz_escape_step > 1), [
            # loc_8642E plays sfx_Rumble2 ($6F) every 16 ticks from super mecha's landing through the rescue
            when((V.stage_ticks % 16).eq(0), [broadcast('sfx_rumble_2')]),
        ]),
        when(PHASE.eq(RESCUE), _rescue()),
        when(PHASE.eq(RESCUE) & (TIME > 119) & V.s3k_character.eq(3) & V.s3k_act.eq(2),
             [call('s3k_start_new_level')]),
    ]
