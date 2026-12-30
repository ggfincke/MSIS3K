# zones/flying-battery/game.py
# restore airship events at star posts and advance the map and boss clocks once per simulation tick

from engine.core.acts import dispatch_act, for_act
from engine.core.animate import cx, cy
from engine.core.blocks import V, call, floor, procedure, when
from engine.game import bound_left, bound_right, create_game, level_bound
from engine.player.characters import characters_live
from engine.world.shake import shake_tick, view_shake
from zones.flying_battery import transition
from zones.flying_battery.bosses import encounters
from zones.flying_battery.manifest import manifest
from zones.flying_battery.objects import cages, machinery
from zones.flying_battery.world.world import layout_procedures

SAVED = ('switches', 'mines', 'cork', 'laser_done', 'outside', 'clock',
         'panel_1', 'panel_2', 'panel_3', 'panel_4', 'panel_6')
WORK = ('phase', 'time', 'step', 'wait', 'aim', 'aim_y', 'side', 'angle', 'burn', 'hull_x', 'hull_y', 'lift',
        'breached', 'power', 'pressed', 'region', 'song', 'shake', 'blast', 'blast_x', 'blast_y',
        'blast2', 'blast2_x', 'blast2_y',
        # gapsule's arms & eyes
        'slot', 'slide', 'out', 'hold', 'claim', 'lunge', 'struck', 'reach_x', 'reach_y', 'look_x', 'look_y',
        # the laser's posts & the end boss
        'gap', 'body_x', 'body_y', 'left', 'right', 'spin', 'pace', 'scorch', 'ember', 'near', 'near_side', 'near_stood')
STATE = [*SAVED, *WORK, *('saved_' + field for field in SAVED), 'revision', 'copy_at', 'from', 'bg_x', 'bg_y']


def _bounds(c, act, *, fresh=True):
    return [
        V.s3k_cam_min_x.set(c['half']), V.s3k_cam_max_x.set(cx(0x2E60 if act == 1 else 0x32B8)),
        V.s3k_cam_max_y.set(-180), V.s3k_cam_min_y.set(cy(0xB00)) if fresh else [], V.s3k_boss_camera_lock.set(0),
        when(V.fbz_laser_done, [
            # FBZ2_BackgroundInit starts the shake w/o the beam's rumble object; Tails alone lowers the ceiling 4 px
            V.fbz_phase.set(3), V.s3k_cam_min_x.set(cx(0x2C40)), V.s3k_cam_max_y.set(encounters.boss_top(c, 0x3C)),
            V.fbz_shake.set(1), V.s3k_shake_mute.set(1),
        ], else_=[V.s3k_shake_mute.set(0)]) if act == 2 else [],
    ]


def _restore(c, act, *, fresh=True):
    return [
        [V['fbz_' + field].set(0) for field in WORK],
        V.fbz_power.set(floor(V.fbz_clock / 256) % 2), V.s3k_music_override.set(''),
        V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), V.obj_boss_hp.set(0),
        _bounds(c, act, fresh=fresh), call(f'fbz_{act}_restore'),
        encounters.shaft(False) if act == 2 else [],
    ]


def _load(c, act):
    return [
        *[V['fbz_' + field].set(0) for field in SAVED],
        V.fbz_panel_6.set(int(act == 1)), V.fbz_outside.set(int(act == 1)),
        *_restore(c, act),
    ]


def _checkpoint_load(c):
    return [
        [V['fbz_' + key].set(V['fbz_saved_' + key]) for key in SAVED],
        dispatch_act(c['acts'], lambda act: _restore(c, act, fresh=False)),
    ]


def _procedures(c, decoded):
    procs = [*transition.procedures(c), *encounters.procedures(c)]
    for act in c['acts']:
        procs.extend(layout_procedures(act, decoded[f'act{act}']))
    procs.append(procedure('fbz_screen', [
        dispatch_act(c['acts'], lambda act: [call(f'fbz_{act}_cutaways')]),
        for_act(c['acts'], 1, [call('fbz_miniboss')], [
            call('fbz_laser'), call('fbz_rise'), call('fbz_swing'),
        ]),
        when(V.s3k_boss_camera_lock | (V.fbz_phase > 0), level_bound(bound_left(), bound_right())),
        V.obj_boss_phase.set(V.fbz_phase),
    ], label='update the airship',
        comment='Check the cutaways before moving the boss camera or lifting the hull.'))
    return procs


def _shake(c):
    return [when(V.s3k_act.eq(2), [when(V.fbz_shake, [V.s3k_shake_hold.set(1)]), shake_tick()])] if c['has'](2) else []


def create_fbz_game(*, decoded, **kwargs):
    zone = {
        **transition.SIGN['game'], 'titleCard': True, 'controlLock': True, 'playerHold': True, 'killFromBound': True,
        'stageState': lambda c: {'fbz_' + field: 0 for field in STATE},
        'stageStart': lambda c: [V.obj_checkpoint_number.set(0), V.s3k_card_at.set(0)],
        'gameProcedures': lambda c: _procedures(c, decoded),
        'sidekickMove': cages.sidekick_move,
        'afterPlayers': lambda c: [
            *machinery.clear_fly_in(characters_live(c['view'])),
            when(V.s3k_dead.eq(0), [
                call('fbz_auto_spins'),
                V.fbz_clock.change(1), V.fbz_power.set(floor(V.fbz_clock / 256) % 2),
                call('fbz_effects'), when(V.s3k_transition_state.eq(0), [call('fbz_screen')]),
            ]),
        ],
        'gradualBounds': True, 'cameraTick': _shake, 'viewShake': lambda c: view_shake() if c['has'](2) else [],
        # the hull & the robot's stamped parts move beside blended rows
        'blend': lambda c: {'scalars': ['fbz_' + name for name in (
            'hull_x', 'hull_y', 'body_x', 'body_y', 'left', 'right', 'angle')] if c['has'](2) else []},
        'loadExtra': _load,
        'checkpointSave': lambda c: [V['fbz_saved_' + key].set(V['fbz_' + key]) for key in SAVED],
        'checkpointLoad': _checkpoint_load,
        'resultsDone': transition.results_done, 'transitionTail': transition.tail,
        'startNewLevel': True,
    }
    return create_game(zone=zone, manifest=manifest, **kwargs)
