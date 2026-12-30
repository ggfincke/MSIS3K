# zones/sandopolis/game.py
# bind the desert arrival, pyramid clocks and both exits to the shared simulation tick

from engine.core.acts import for_act
from engine.core.blocks import DEFAULT_KEYS, V, broadcast, call, floor, procedure, when
from engine.game import create_game
from engine.player.tails import ANIM as TAILS_ANIM
from zones.sandopolis.bosses import encounters, repair
from zones.sandopolis.events import pyramid, transition
from zones.sandopolis.manifest import manifest
from zones.sandopolis.objects import machinery, traversal


def _spawn(c):
    # physics_reset runs for fresh starts and both retry paths, before the first render
    reset = [V.soz_wall_broken.set(0), V.soz_rock_p1.set(0), V.soz_rock_p2.set(0)]
    if not c['has'](1):
        return reset
    return [
        *reset,
        when(V.s3k_player_hold.eq(1), [
            V.s3k_ctrl_locked.set(1), V.player_pose.set('jump'), V.rolling.set(1),
            when(V.s3k_char.eq(1), [V.player_y.change(-4), V.previous_y.set(V.player_y)]),
        ]),
    ]


def _buried_input(c):
    # loc_420a6 reads the physical jump edge but leaves both logical pads empty for the cpu history
    return [when(V.s3k_player_hold.eq(3), [
        V.soz_jump_pressed.set(V.edge_z), V.edge_z.set(0), V.edge_x.set(0), V.edge_down.set(0),
        V.input_axis.set(0), V.s3k_raw_input_axis.set(0), V.facing.set(1),
        *(V['s3k_held_' + action].set(0) for action in DEFAULT_KEYS),
    ])] if c['has'](1) else []


def _arrival():
    # Obj_LevelIntro_PlayerFallIntoGround falls curled into the sand, waits for a jump, then leaps out upright
    phase, speed = V.s3k_player_hold, V.soz_entry_dy
    # loc_6b42 adds four pixels for tails. the unmodified start & speed land exactly on the splash word
    tails = V.s3k_char.eq(1)
    depth = floor(0 - V.player_y)
    curled = V.player_pose.eq('jump')
    return procedure('soz_arrive', [
        V.grounded.set(0), V.player_x.set(192), V.facing.set(1),
        when(phase.eq(1), [
            V.s3k_ctrl_locked.set(1),
            V.player_pose.set('jump'), V.player_y.change(speed), speed.change(-56 / 256),
            when(depth.eq(0x690 + 4 * tails), [broadcast('sfx_sand_splash')]),
            when(~(depth < 0x690 + 4 * tails), [phase.set(2)]),
        ], else_=[
            when(phase.eq(2), [
                V.s3k_ctrl_locked.set(1),
                V.player_pose.set('jump'), V.player_y.change(speed), speed.change(-56 / 256),
                when(~(depth < 0x6C0), [phase.set(3), V.s3k_ctrl_locked.set(0)]),
            ], else_=[
                when(phase.eq(3), [
                    V.player_pose.set('jump'),
                    when(V.soz_jump_pressed, [
                        speed.set(8), V.s3k_jumping.set(0), V.player_pose.set('fall'),
                        phase.set(4), V.s3k_ctrl_locked.set(1),
                    ]),
                ], else_=[
                    when(phase.eq(4), [
                        V.player_pose.set('fall'),
                        when(V.player_y > -0x6A8, [
                            phase.set(0), V.s3k_ctrl_locked.set(0), V.obj_controlled.set(0),
                            V.rolling.set(0), broadcast('sfx_sand_splash'),
                        ], else_=[
                            V.s3k_ctrl_locked.set(1), V.player_y.change(speed), speed.change(-56 / 256),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        V.vy.set(speed),
        when(tails & curled, [
            V.tails_anim.set(TAILS_ANIM['roll']),
            V.tails_anim_ticks.set(V.stage_ticks), V.tails_anim_phase.set(V.stage_ticks / 2),
        ]),
        when(V.s3k_sidekick > 0, [
            V.s3k_p2_player_x.set(160), V.s3k_p2_player_y.set(V.player_y - 4),
            V.s3k_p2_vy.set(V.vy), V.s3k_p2_grounded.set(0), V.s3k_p2_facing.set(1),
            V.s3k_p2_rolling.set(0), V.s3k_p2_s3k_jumping.set(0), V.s3k_p2_player_pose.set(V.player_pose),
            when(curled, [
                V.s3k_p2_tails_anim.set(TAILS_ANIM['roll']),
                V.s3k_p2_tails_anim_ticks.set(V.stage_ticks), V.s3k_p2_tails_anim_phase.set(V.stage_ticks / 2),
            ], else_=[
                V.s3k_p2_tails_anim.set(TAILS_ANIM['walk']),
                V.s3k_p2_tails_anim_ticks.set(0), V.s3k_p2_tails_anim_phase.set(0),
            ]),
        ]),
    ], label='jump out of the sand',
        comment='Runs after both players, like Obj_LevelIntro_PlayerFallIntoGround, so releasing the hold '
                'clears controls without giving either player a movement tick until the next frame.')


def _procedures(c, decoded):
    result = []
    if c['has'](1):
        result.extend([_arrival(), encounters.guardian()])
    if c['has'](2):
        result.extend([*pyramid.procedures(decoded['act2']['patches']), encounters.golem()])
    if c['both']:
        result.append(transition.enter(c))
    return result


def _events(c):
    return [
        traversal.settle_vines(),
        # * settle outside the guard so a death this tick still drops the queued hit, & before the golem moves
        encounters.settle_base_contact() if c['has'](2) else [],
        *machinery.settle_shared_solids(c),
        *repair.settle(c),
        when(V.s3k_dead.eq(0) & V.s3k_transition_state.eq(0), [
            for_act(c['acts'], 1, [
                # s3k_dead_respawn clears s3k_dead inside s3k_dead_tick; wait for the first living tick to fall
                when(V.s3k_player_hold > 0, [
                    when(V.deaths_before.eq(V.deaths), [call('soz_arrive')], else_=[V.s3k_ctrl_locked.set(1)]),
                ]),
                call('soz_guardian'),
            ], [
                when(~V.soz_arena, [call('soz_pyramid')]), call('soz_golem'),
                when(V.soz_arena & ((V.soz_exposed > 0) | V.obj_boss_phase.eq(3)), [call('soz_deform_armor')]),
            ]),
        ]),
    ]


def _clear(c):
    return for_act(c['acts'], 1, [V.s3k_transition_state.set(1), broadcast('boss_music_fade')],
                   [call('s3k_results_start')])


def create_soz_game(*, decoded, **kwargs):
    zone = {
        'titleCard': True, 'controlLock': True, 'playerHold': True, 'checkpointAct': True, 'startNewLevel': True,
        'killFromBound': True,
        'stageState': lambda c: {
            **pyramid.state(c), 'soz_base_touch': 0, 'soz_jump_pressed': 0,
            'soz_wall_broken': 0, 'soz_rock_p1': 0, 'soz_rock_p2': 0,
        },
        'loadExtra': pyramid.start, 'cameraReset': _spawn, 'playTail': _buried_input,
        'stageStart': lambda c: [V.obj_checkpoint_number.set(0), V.s3k_card_at.set(0),
                                 V.s3k_player_hold.set(0 + V.s3k_act.eq(1))],
        'checkpointSave': pyramid.save, 'checkpointLoad': pyramid.restore, 'playerContacts': pyramid.contacts,
        'sidekickMove': traversal.sidekick, 'gameProcedures': lambda c: _procedures(c, decoded),
        'afterPlayers': _events, 'actClear': _clear, 'transitionSign': transition.SIGN['game']['transitionSign'],
        'resultsDone': transition.results, 'transitionPlayer': transition.player, 'transitionTail': transition.tail,
    }
    return create_game(zone=zone, manifest=manifest, **kwargs)
