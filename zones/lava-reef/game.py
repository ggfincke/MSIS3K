# zones/lava-reef/game.py
# checkpoint the live cavern, carry the run across the cooled tunnel and tally each public act once

from engine.core.acts import dispatch_act
from engine.core.blocks import L, V, broadcast, call, floor, procedure, when
from engine.game import create_game
from engine.player.characters import characters_live
from engine.player.sidekick_ai import ROUTINE
from zones.lava_reef.bosses import encounters
from zones.lava_reef.events import chase
from zones.lava_reef.manifest import manifest
from zones.lava_reef.objects import hazards, machinery, rides
from zones.lava_reef.objects.registry import SIGN
from zones.lava_reef.world import world

SAVED = ('knuckles', 'west', 'east', 'switches', 'hot', 'phase', 'left', 'top', 'leg',
         'basin', 'offset', 'velocity', 'rising')
TRANSIENT = ('frame', 'ignition', 'glow', 'tint', 'arena', 'redraw', 'scroll_x', 'scroll_y',
             'ticks', 'shake', 'immune', 'hits', 'lava', 'current', 'drift', 'spacing', 'boulder', 'armed', 'opened')


def _state(c):
    return {
        **dict.fromkeys(['lrz_revision', 'lrz_shield', 'lrz_boss_awarded',
                         *('lrz_' + key for key in (*SAVED, *TRANSIENT)),
                         *('lrz_saved_' + key for key in SAVED)], 0),
        'lrz_pal_ticks': -22,
    }


def _reset(c):
    sidekick_free = [
        V.s3k_p2_s3k_player_hold.set(0),
        when(V.s3k_sidekick.eq(3), [V.s3k_sidekick.set(1)]),
        when(V.s3k_cpu_routine.eq(chase.LOCKED_P2), [V.s3k_cpu_routine.set(ROUTINE['init'])]),
    ] if characters_live(c['view']) else []
    return [L.lrz_shots.clear() if c['has'](1) else [],
            *[V['lrz_' + key].set(0) for key in TRANSIENT], V.lrz_pal_ticks.set(-22),
            V.s3k_player_hold.set(0), V.s3k_ctrl_locked.set(0), V.obj_boss_started.set(0),
            V.obj_boss_defeated.set(0), V.s3k_boss_camera_lock.set(0), V.s3k_hud_timer.set(1), *sidekick_free]


def _start(c):
    return [
        *_reset(c), [V['lrz_' + key].set(0) for key in SAVED],
        V.lrz_boss_awarded.set(0),
        V.lrz_knuckles.set(1 * V.s3k_character.eq(3)), V.lrz_hot.set(1 * V.s3k_act.eq(1)),
        V.obj_checkpoint_number.set(0), V.obj_checkpoint_priority.set(0),
        when(V.s3k_act.eq(1) & V.lrz_knuckles, [
            V.checkpoint_x.set(16), V.checkpoint_y.set(-1965),
        ]),
        call('lrz_restore_cavern'),
    ]


def _save(c):
    return [V['lrz_saved_' + key].set(V['lrz_' + key]) for key in SAVED]


def _load(c):
    return [
        *_reset(c), V.lrz_shield.set(0), V.s3k_music_override.set(''),
        [V['lrz_' + key].set(V['lrz_saved_' + key]) for key in SAVED],
        V.s3k_cam_min_x.set(160), V.s3k_cam_max_x.set(V.s3k_width_px - 160), V.s3k_cam_max_y.set(-180),
        when(V.s3k_act.eq(2) & (V.checkpoint_x > 0x9DF), [V.s3k_cam_min_x.set(0x9E0)]),
        when(V.lrz_basin, [V.lrz_lava.set(floor(V.lrz_offset) - 0x91C)]),
        when(V.s3k_act.eq(3) & (V.obj_checkpoint_number > 0), [
            V.checkpoint_x.set(0x9C0), V.checkpoint_y.set(-0x36C),
            V.lrz_phase.set(1), V.lrz_hot.set(1), V.lrz_leg.set(4),
            V.lrz_left.set(0x920), V.lrz_top.set(0x2F0), V.lrz_ticks.set(-45),
            V.s3k_cam_min_x.set(0x9C0), V.s3k_cam_max_x.set(0x9C0),
            V.s3k_cam_min_y.set(-0x360), V.s3k_cam_max_y.set(-0x360),
        ]),
        call('lrz_restore_cavern'),
    ]


def _swap(c):
    # loc_56CAA leaves the player in the entrance corridor. the next death starts at act 2's own entrance
    return [
        *_start(c), V.checkpoint_x.set(2528), V.checkpoint_y.set(-1900), V.pending_load.set(1),
        V.s3k_checkpoint_timer.set(0), V.s3k_timer_ticks.set(0),
        V.s3k_checkpoint_plane.set(0), V.s3k_collision_plane.set(0), V.s3k_player_priority.set(0),
        V.rings.set(0), V.s3k_life_flags.set(0), V.s3k_card_at.set(V.stage_ticks),
        call('s3k_checkpoint_save'), V.s3k_music_override.set(''), broadcast('music_start'),
    ]


def _done(c, clear):
    finish = [V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0)]
    # loc_78AA8 waits for End_of_level_flag before cooling act 1's lava palette
    swap = [*finish, V.lrz_hot.set(0), call('s3k_act_swap')] if c['has'](1) and c['has'](2) else [
        *finish, V.lrz_hot.set(0), *clear,
    ]
    leave = [*finish, call('s3k_start_new_level')]
    if c['has'](3):
        # loc_799E0 unlocks controls, opens max X gradually to $EC0 (+$A0 = $F60) and fades into mus_LRZ2
        leave = [when(V.s3k_act.eq(3), [
            *finish, V.lrz_phase.set(5), V.lrz_ticks.set(0), V.s3k_boss_camera_lock.set(0),
            V.s3k_cam_min_x.set(0xAA0), V.s3k_cam_max_x.set(0xAA0),
            V.s3k_cam_min_y.set(-0x5D0), V.s3k_cam_max_y.set(-0x5D0),
            V.s3k_inc_end_x.set(0xF60), V.s3k_inc_end_x_ticks.set(0),
            V.s3k_music_override.set('fade'), broadcast('boss_music_fade'),
        ], else_=leave)]
    return [when(V.s3k_act.eq(1), swap, else_=leave)]


def _ignition():
    # loc_85E74 starts immediately at 85. loc_79486 sees the eighth pulse's delete flag on 114.
    # loc_85EF8 starts w/ a 3-count delay that tick, so it subtracts on 117, 121, ... 145.
    age, glow, tint = V.lrz_ignition, V.lrz_glow, V.lrz_tint
    return [
        when(age < 30, [
            when(((age - 1) % 4).eq(0) & (glow < 7), [glow.change(1), tint.change(1)]),
        ], else_=[
            when(age.eq(31), [glow.set(8)]),
            # AnPal_LRZ3 can replace all four lava colours before the same frame's fade toward Pal_LRZBossFire
            when((age > 30) & ((V.lrz_pal_ticks - 1) % 16).eq(0), [tint.set(0)]),
            when((age > 32) & (age < 62) & ((age - 1) % 4).eq(0), [
                when(glow < 15, [glow.change(1)]),
                when(tint > 0, [tint.change(1)], else_=[tint.change(-1)]),
            ]),
            when((age > 60) & tint.eq(0), [glow.set(0)]),
        ]),
    ]


def _camera_tick(c):
    if not c['has'](3):
        return []
    # loc_59CD8 starts at $f. count the current call too, including call 16 which releases the old origin.
    # the camera hook runs once per simulation tick, even if a display frame skips or repeats the draw.
    return [when(V.s3k_act.eq(3), [
        when(V.lrz_redraw > 0, [V.lrz_redraw.change(-1)]),
        when(V.lrz_redraw.eq(0), [
            when(V.camera_native_y > -0x500 - 112, [
                when(V.lrz_arena, [V.lrz_arena.set(0), V.lrz_redraw.set(16)]),
            ], else_=[
                V.lrz_arena.set(1),
                V.lrz_scroll_x.set(floor(V.camera_x - 160) - 0x700),
                V.lrz_scroll_y.set(floor(0 - V.camera_y - 112) - 0x500),
            ]),
        ]),
    ])]


def _update(c):
    # LevelLoop calls Animate_Palette before Process_Sprites: 22-tick Palette_fade_timer,
    # then AnPal_LRZ3 unless suspended by loc_79416..loc_79486 ($80 -> 1) or stopped by loc_7A100
    live = V.s3k_dead.eq(0) & V.s3k_transition_state.eq(0) & V.s3k_ring_hold.eq(0)
    age = V.lrz_ignition
    pal_tick = [when(V.s3k_act.eq(3), [
        V.lrz_frame.change(1),
        when(V.lrz_pal_ticks < 0, [V.lrz_pal_ticks.change(1)], else_=[
            when(V.lrz_opened.eq(0) & (age.eq(0) | (age > 29)), [V.lrz_pal_ticks.change(1)]),
        ]),
        when((age > 0) | (live & V.lrz_phase.eq(0) & V.lrz_armed.eq(2) & V.lrz_ticks.eq(84)), [
            age.change(1),
            when(age.eq(1) | (V.lrz_glow > 0), [call('lrz_ignite')]),
        ]),
    ])] if c['has'](3) else []
    return [
        encounters.move_shots() if c['has'](1) else [],
        *machinery.settle_breaks(c),
        *pal_tick,
        when(live, [
            when(V.lrz_shake > 0, [V.lrz_shake.change(-1)]),
            when(V.lrz_immune > 0, [V.lrz_immune.change(-1)]),
            dispatch_act(c['acts'], lambda act: [call(f'lrz_event_{act}')]),
        ]),
    ]


def _procedures(c, decoded):
    def reload_map(act):
        return world.restore(act, decoded[f'act{act}']['collision'])

    return [
        procedure('lrz_restore_cavern', [dispatch_act(c['acts'], reload_map)], label='restore the cavern floor',
                  comment='Write the checkpoint layout before the first floor probe. Both terrain passes read this list.'),
        *([procedure('lrz_ignite', _ignition(), label='light the cavern',
                     comment='Brighten every fourth tick. The lava cycle resumes during the fade back from white. '
                             'Negative tint counts fade steps since the last lava colour change.')] if c['has'](3) else []),
        *chase.procedures(c),
    ]


def _shake(c):
    amount = 2 - 4 * (V.stage_ticks % 2)
    return [when(V.mode.eq('play') & V.s3k_dead.eq(0) & V.opt_shake & (V.lrz_shake > 0), [
        V.s3k_shake_y.change(amount), V.camera_y.change(amount),
    ])]


def _contacts(c, normal, *, sidekick=False):
    # inside the tunnel test, so a tunnel rider's shield turns nothing away
    return rides.contacts(c, [*hazards.before_contacts(c), *normal], sidekick=sidekick)


def create_lrz_game(*, decoded, **options):
    zone = {
        **SIGN['game'], 'sidekickMove': rides.sidekick, 'playerContacts': _contacts,
        'stageState': _state, 'stageStart': lambda c: [*_start(c), V.lrz_shield.set(0), V.s3k_card_at.set(0)],
        'loadExtra': lambda c, act: [V.s3k_cam_min_x.set(160), V.s3k_cam_max_x.set(V.s3k_width_px - 160)],
        'checkpointSave': _save, 'checkpointLoad': _load, 'mapStart': _start,
        'actSwap': _swap, 'resultsDone': _done, 'startNewLevel': True, 'checkpointAct': True,
        'gradualBounds': True, 'blend': lambda c: {'scalars': ['lrz_lava', 'lrz_current']},
        'playerHold': True, 'titleCard': True, 'controlLock': True, 'starPostHit': True, 'levelStarted': True,
        'afterPlayers': _update, 'cameraLock': chase.camera, 'cameraTick': _camera_tick, 'viewShake': _shake,
        'gameProcedures': lambda c: _procedures(c, decoded),
    }
    return create_game(zone=zone, manifest=manifest, **options)
