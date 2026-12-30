# zones/sky-sanctuary/game.py
# keep the rematches and route state with each star post and hand terminal clears to the ending

from engine.core.acts import dispatch_act
from engine.core.animate import cx, cy
from engine.core.blocks import L, V, call, procedure, when
from engine.game import create_game
from engine.session.endings import ENDING_PART
from zones.sky_sanctuary.bosses import encounters
from zones.sky_sanctuary.events import routes
from zones.sky_sanctuary.manifest import manifest
from zones.sky_sanctuary.world.world import tower

SAVED = ('ghz', 'mtz', 'bridge', 'robos', 'intro')
WORK = ('phase', 'time', 'tower', 'pad', 'charge', 'travel', 'float', 'crane_x', 'claw_y',
        'crane_step', 'enemy_x', 'enemy_y', 'frame', 'open', 'partner_delay', 'partner_float',
        'guide_phase', 'guide_timer', 'guide_x', 'guide_y', 'guide_vy', 'de_phase', 'de_timer', 'de_y',
        'escape_step', 'escape_jump', 'escape_collapse', 'escape_turn')


def _state(c):
    fields = [*SAVED, *WORK, *('saved_' + name for name in SAVED)]
    return {**ENDING_PART['stageState'](c), **{'ssz_' + name: 0 for name in fields}}


def _restore(act):
    return [
        [V['ssz_' + key].set(0) for key in WORK],
        V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), V.obj_boss_hp.set(0), V.obj_boss_phase.set(0),
        V.obj_boss_controlled.set(0), V.s3k_hud_timer.set(1), V.s3k_music_override.set(''),
        routes.hold((V.ssz_intro > 0) * 1),
        [
            call('ssz_lower_tower'), routes.free_camera(),
            when(V.s3k_sidekick > 0, [V.s3k_sidekick.set(1 + 4 * (V.ssz_intro > 0))]),
            when(V.ssz_bridge < 96, [V.s3k_cam_max_x.set(cx(0x200))]),
            when(V.ssz_intro.eq(0) & (V.ssz_bridge < 96), [V.s3k_cam_min_y.set(cy(0xBC0))]),
        ] if act == 1 else [
            encounters.arena(0, 0x400), V.ssz_crane_x.set(0x180), V.ssz_claw_y.set(routes.CLAW_TOP),
        ],
    ]


def _load(c, act):
    return [
        [V['ssz_' + key].set(0) for key in SAVED],
        V.ssz_intro.set(0x6C if act == 1 else 0x44), V.checkpoint_x.set(0x100 if act == 1 else 0xA0),
        V.checkpoint_y.set(-0xFAE if act == 1 else -0x6AE), _restore(act),
    ]


def _reload(c):
    return [
        [V['ssz_' + key].set(V['ssz_saved_' + key]) for key in SAVED],
        dispatch_act(c['acts'], _restore),
    ]


def _tick(act):
    arriving = (V.ssz_intro > 0) | (V.ssz_pad.eq(0) & (V.ssz_float > 0))
    return [
        routes.partner_beam() if act == 1 else [],
        routes.bridge_guide() if act == 1 else [],
        when(arriving, routes.arrival(act), else_=[
            V.ssz_time.change(1), encounters.fight(act),
            routes.ruins() if act == 1 else routes.finale(),
        ]),
        V.obj_boss_phase.set(V.ssz_phase),
    ]


def _procedures(c, decoded):
    result = []
    if c['has'](1):
        result.extend([
            procedure('ssz_raise_tower', [V.ssz_tower.set(1), tower(decoded['act1'], True)],
                      label='raise the spiral tower', comment='Switch the six chunks in the same map the sensors read.'),
            procedure('ssz_lower_tower', tower(decoded['act1'], False), label='restore the tower'),
        ])
    for act in c['acts']:
        result.append(procedure(
            f'ssz_route_{act}', _tick(act),
            label='cross the ruins' if act == 1 else 'fight for the Master Emerald',
            comment=('The drawbridge waits for the Death Egg rise and guide run before opening. '
                     'The rematch gates stay shut until the bridge finishes.' if act == 1 else
                     'The crane sweeps left and force-grabs at x <= 8. The last 64 ticks of the pan cover the carry, '
                     'and the drop follows. Both defeats wait 128 ticks, drop under light gravity, and hold 192 ticks '
                     'before fading. The clock waits for control to return after Mecha recharges.'),
        ))
    return result


def _sidekick_move(c, normal):
    # clear any stale carrier when returning from a fly-in, kill or scripted mode
    was_passing = V.s3k_sidekick_was.eq(1) | V.s3k_sidekick_was.eq(4)
    return [
        when(~was_passing, [call('s3k_machinery_reset')]),
        call('s3k_machinery_controlled'),
        when(V.obj_controlled, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'),
            call('s3k_controlled_tick'), call('s3k_char_carried_pose'),
        ], else_=normal),
    ]


def _shake(c):
    # loc_572CE and loc_8642E shake the drawn camera during the tower escape and emerald rescue
    shaking = V.mode.eq('play') & V.opt_shake & V.s3k_dead.eq(0) & (
        V.ssz_phase.eq(encounters.ESCAPE)
        | (V.ssz_phase.eq(encounters.SUPER_FALL) & (V.ssz_escape_step > 1))
        | V.ssz_phase.eq(encounters.RESCUE)
    )
    offset = 0 - L.ssz_shake[V.stage_ticks % 64 + 1]
    return [when(shaking, [V.s3k_shake_y.change(offset), V.camera_y.change(offset)])]


def create_ssz_game(*, decoded, **kwargs):
    zone = {
        **ENDING_PART, 'playerHold': True, 'levelStarted': True, 'titleCard': True, 'killFromBound': True,
        'startNewLevel': True, 'bossPlayerTick': lambda c: [call('s3k_player_hold_tick')],
        'transitionPlayer': lambda c, hold: [when(V.s3k_transition_lock.eq(1), hold)],
        'resultsDone': routes.results_done,
        'renderOrder': {'sidekickOwnPriority': V.ssz_phase.eq(encounters.ESCAPE)},
        'stageState': _state, 'loadExtra': _load, 'cameraLock': routes.camera_lock, 'viewShake': _shake,
        'sidekickMove': _sidekick_move,
        'stageStart': lambda c: [V.obj_checkpoint_number.set(0), V.s3k_card_at.set(0)],
        'checkpointSave': lambda c: [V['ssz_saved_' + key].set(V['ssz_' + key]) for key in SAVED],
        'checkpointLoad': _reload,
        'gameProcedures': lambda c: _procedures(c, decoded),
        'afterPlayers': lambda c: [when(V.s3k_dead.eq(0) & V.s3k_transition_state.eq(0), [
            dispatch_act(c['acts'], lambda act: [call(f'ssz_route_{act}')]),
        ])],
    }
    return create_game(zone=zone, manifest=manifest, **kwargs)
