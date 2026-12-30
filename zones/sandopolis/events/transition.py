# zones/sandopolis/events/transition.py
# drop the hidden-monitor sign, walk both players into the pyramid and leave through the lava reef shaft

from engine.core.blocks import V, abs_, broadcast, call, floor, procedure, when
from engine.game import shift_frame
from engine.objects.end_sign import end_sign, hidden_monitors
from engine.objects.rows import get, put
from engine.player import assist
from engine.player.sidekick import passing
from engine.player.tails import ANIM as TAILS_ANIM
from zones.sandopolis.manifest import manifest

HIDDEN = hidden_monitors(rows=lambda c: [i for i, row in enumerate(c['rows'], 1)
                                         if row['kind'] == 'monitor' and row.get('range') == 2])


_P2_CLEAR = (
    's3k_char_state', 's3k_char_timer', 's3k_char_attack', 'tails_flap',
    'hurt_active', 'rolling', 'obj_controlled', 'obj_standing',
    'obj_tunnel', 'obj_tunnel_previous', 'obj_player_pose_object', 'obj_player_pose_ticks',
)


def _clear_partner():
    return [*(V[f's3k_p2_{name}'].set(0) for name in _P2_CLEAR), V.s3k_p2_obj_player_pose.set('')]


def _claim_partner(ready=None):
    # no physics tick steps his animation from here, so a flight or a ball would freeze on him
    return when(passing() if ready is None else ready, [
        V.s3k_sidekick.set(3), V.obj_boss_controlled.set(0), *assist.reset(), *_clear_partner(),
        V.s3k_p2_tails_anim.set(TAILS_ANIM['walk']), V.s3k_p2_tails_anim_ticks.set(0), V.s3k_p2_tails_anim_phase.set(0),
    ])


def _free_for_partner():
    # both walks only feed player one's pad, so object_control stays clear & Tails_Catch_Up_Flying may start.
    # the transition lock sets obj_controlled every tick. drop it for the sidekick's tick & tail puts it back
    return when(V.s3k_sidekick.eq(2), [V.obj_controlled.set(0)])


def _release_partner():
    return when(V.s3k_sidekick.eq(3), [V.s3k_sidekick.set(1), V.s3k_cpu_routine.set(0)])


def _falling(c):
    # EndSign_CheckWall's sand floor also supports a sign bounced left over the pit
    return [
        HIDDEN['falling'](c),
        when(get('range').eq(1) & (get('x') < 0x4200) & ~(get('y') > -0x9F2) & (get('vy') < 0), [
            put('y', -0x9F2), put('vy', 0), put('range', 2), put('cooldown', 64), HIDDEN['landed'](c),
        ]),
    ]


SIGN = end_sign(prefix='soz', sign_x=lambda c: V.camera_native_x, apparent_act=True,
                falling=_falling, landed=HIDDEN['landed'])


def enter(c):
    # loc_55C84 takes the exact offset from player one. the two characters' standing radii differ
    return procedure('soz_enter', [
        V.soz_entry_dy.set(-0x3AC - V.player_y),
        shift_frame(manifest['actShift']['x'], V.soz_entry_dy),
        V.s3k_act.set(2), call('s3k_load_act'),
        V.s3k_transition_state.set(3), V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(0),
        V.s3k_transition_sign.set(0), V.s3k_boss_camera_lock.set(0), V.s3k_collision_plane.set(0),
        V.s3k_checkpoint_plane.set(0), V.checkpoint_facing.set(1), V.s3k_card_at.set(0),
        V.s3k_player_priority.set(0), V.s3k_p2_s3k_player_priority.set(0),
        V.s3k_timer_ticks.set(0), V.s3k_checkpoint_timer.set(0), V.stage_ticks.set(0), V.rings.set(0),
        V.camera_x.set(0x140), V.camera_native_x.set(0x140),
        V.camera_y.set(-0x3BC), V.camera_native_y.set(-0x3BC), V.s3k_camera_follow_y.set(-0x3BC),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.obj_standing.set(0),
        V.grounded.set(0), V.s3k_ground_attached.set(0),
        V.s3k_p2_vx.set(0), V.s3k_p2_vy.set(0), V.s3k_p2_ground_speed.set(0),
        V.s3k_p2_s3k_collision_plane.set(0), V.s3k_p2_grounded.set(0), *_clear_partner(),
        _release_partner(),
        call('objects_reset'), call('s3k_checkpoint_save'), V.pending_load.set(1),
        V.s3k_music_override.set(''), broadcast('music_start'),
    ], label='enter the pyramid', comment='Move both player records and the follow history before loading the new rows.')


def results(c, clear):
    first = [
        V.s3k_transition_state.set(4), V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(2),
        # loc_76E5C + ChildObjDat_773F4 restore the arena X bounds after the guardian sink lock
        V.s3k_cam_min_x.set(0x4220), V.s3k_cam_max_x.set(0x43B0),
        _claim_partner(),
    ]
    second = [
        V.s3k_transition_state.set(5), V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(2),
        V.s3k_cam_max_x.set(0x54E0), V.s3k_cam_min_y.set(-1e9), V.s3k_cam_max_y.set(1e9),
        V.s3k_boss_camera_lock.set(0), V.soz_entry_dy.set(0), _claim_partner(),
        V.s3k_music_override.set(''), broadcast('music_start'),
    ]
    return when(V.s3k_act.eq(1), first if c['both'] else clear, else_=second)


def _walk_partner(speed):
    # Animate_Tails (loc_1598A) at the scripted pace, independent of the easing distance to player one
    ticks = V.s3k_p2_tails_anim_ticks
    return [V.s3k_p2_player_pose.set('run'), ticks.change(1), V.s3k_p2_tails_anim_phase.set(ticks / (9 - speed))]


def _align():
    # loc_76E94 walks player one to the doorway. the ticks count from the one that lands him there
    movement = 2 * (1 - 2 * (V.player_x > 0x43A0))
    gap = V.player_x - 24 - V.s3k_p2_player_x
    return [
        _claim_partner(),
        when(abs_(V.player_x - 0x43A0) > 2, [
            V.player_pose.set('run'), V.facing.set(movement / 2), V.player_x.change(movement),
            V.s3k_transition_ticks.set(-1),
        ], else_=[V.player_x.set(0x43A0), V.facing.set(1), V.player_pose.set('idle')]),
        when(V.s3k_sidekick.eq(3), [
            V.s3k_p2_player_x.change(gap / 4),
            V.s3k_p2_player_y.change((V.player_y - V.s3k_p2_player_y) / 4),
            V.s3k_p2_facing.set(1 - 2 * (gap < -2)),
            when(abs_(gap) > 2, _walk_partner(2), else_=[
                V.s3k_p2_player_pose.set('idle'), V.s3k_p2_tails_anim_ticks.set(0), V.s3k_p2_tails_anim_phase.set(0),
            ]),
            V.s3k_p2_vx.set(0), V.s3k_p2_vy.set(0), V.s3k_p2_obj_tunnel.set(0),
        ]),
        _free_for_partner(),
    ]


def _close_door():
    ticks, frame = V.s3k_transition_ticks, V.stage_ticks + 1
    # loc_55B70 holds the count for a partner still outside. one parked at $7F00 passes, as in the source
    outside = (V.s3k_sidekick > 0) & ~(V.s3k_p2_player_x > 0x4378) & (V.s3k_p2_player_y > -0x9A8)
    return when(V.player_x.eq(0x43A0), [
        when(ticks.eq(1) & outside, [ticks.set(0)]),
        # loc_55BB4 waits $10 ticks. sub_560A2 moves the door 1 px a tick & 2 px on every fourth Level_frame_counter,
        # until its offset falls below 0
        when(ticks > 16, [
            when(V.soz_door.eq(88), [broadcast('sfx_door_open')]),
            V.soz_door.change(-1 - (frame % 4).eq(0)),
            when(V.soz_door < 0, [
                V.soz_door.set(0), V.s3k_transition_state.set(7), ticks.set(frame % 2 - 1),
            ]),
        ]),
    ])


def _fade_out():
    # Pal_ToBlack runs on odd frames, 22 times for the players' colors, then 8 ticks on 22 times for the level's.
    # adaptation: loc_55C84 also waits for act 2's art to decompress, which the port has loaded already
    ticks = V.s3k_transition_ticks
    return [
        # only the level darkens from here, black on the terrain at 20. act 2's load sets its own light
        when(ticks > 49, [V.soz_darkness.set(floor(ticks / 2) - 24)]),
        when(ticks > 92, [call('soz_enter')]),
    ]


def _exit():
    # loc_779FC drops the duo together at the shaft. loc_77A3E carries Knuckles straight past it
    return [
        when(V.s3k_transition_state.eq(5), [
            _claim_partner(),
            # loc_77986 takes control after the partner's tick on the crossing frame
            when(V.player_x < 0x5468, [_free_for_partner()]),
            V.player_pose.set('run'), V.player_x.change(4), V.facing.set(1),
            when(~(V.player_x < 0x5380) & (V.player_y > -0x735), [
                V.player_y.change(-4), when(V.player_y < -0x735, [V.player_y.set(-0x735)]),
            ]),
            when(~(V.player_x < 0x54C0) & ~V.s3k_character.eq(3), [
                V.player_x.set(0x54C0), V.soz_entry_dy.set(0),
                V.s3k_transition_state.set(6), V.s3k_transition_ticks.set(-1),
                # loc_77A6E takes player two in any cpu routine, even waiting off screen, & clears his priority
                _claim_partner(V.s3k_sidekick > 0),
                when(V.s3k_sidekick.eq(3), [
                    V.s3k_p2_s3k_player_priority.set(0), V.s3k_p2_grounded.set(0), V.s3k_p2_vx.set(0),
                    V.s3k_p2_facing.set(1), V.s3k_p2_player_pose.set('fall'),
                ]),
            ], else_=[when(V.s3k_sidekick.eq(3), [
                V.s3k_p2_player_x.change((V.player_x - 24 - V.s3k_p2_player_x) / 4),
                V.s3k_p2_player_y.change((V.player_y - V.s3k_p2_player_y) / 4),
                V.s3k_p2_facing.set(1), *_walk_partner(4),
                V.s3k_p2_vx.set(0), V.s3k_p2_vy.set(0), V.s3k_p2_obj_tunnel.set(0),
            ])]),
        ], else_=[when(V.s3k_transition_state.eq(6), [
            V.grounded.set(0), V.player_pose.set('fall'),
            # loc_77A02 clamps to $1000 before MoveSprite moves y then applies gravity ($38 = 0.21875)
            when(V.soz_entry_dy < -16, [V.soz_entry_dy.set(-16)]),
            V.vy.set(V.soz_entry_dy), V.player_y.change(V.vy), V.soz_entry_dy.change(-0.21875),
        ])]),
    ]


def player(c, hold):
    return [
        hold,
        when(V.s3k_transition_state.eq(4) | V.s3k_transition_state.eq(7), _align()) if c['both'] else [],
        _exit() if c['has'](2) else [],
    ]


def _shaft_partner(c):
    # loc_77A6E falls through to loc_77A98. copy both ends of the step after player one's wrap,
    # replacing the camera fold computed for the partner's old position
    return when(V.s3k_transition_state.eq(6) & V.s3k_sidekick.eq(3), [
        V.s3k_p2_player_x.set(V.player_x), V.s3k_p2_player_y.set(V.player_y + 32),
        V.s3k_p2_vy.set(V.vy), V.s3k_sidekick_fold_y.set(0),
        [V.hfr_prev_s3k_p2_player_x.set(V.hfr_prev_player_x),
         V.hfr_prev_s3k_p2_player_y.set(V.hfr_prev_player_y + 32)] if c['view']['interpolated'] else [],
    ])


def tail(c):
    return [
        when(V.s3k_transition_lock.eq(2), [V.obj_controlled.set(1)]),
        when(V.s3k_transition_state.eq(4), [_close_door()], else_=[
            when(V.s3k_transition_state.eq(7), _fade_out()),
        ]) if c['both'] else [],
        when(V.s3k_transition_state.eq(3) & (V.s3k_transition_ticks > 120), [V.s3k_transition_state.set(0)]),
        _shaft_partner(c) if c['has'](2) else [],
        when((V.s3k_transition_state.eq(5) & ~(V.player_x < 0x5560))
             | (V.s3k_transition_state.eq(6) & (V.s3k_transition_ticks > 127)), [
            _release_partner(),
            V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), call('s3k_start_new_level'),
        ]),
    ]
