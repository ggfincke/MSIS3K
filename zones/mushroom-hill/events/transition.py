# zones/mushroom-hill/events/transition.py
# hand act 1's map seamlessly to act 2 at -$4200 during results and relabel the act and checkpoint after tally

from engine.core.blocks import L, V, broadcast, call, procedure, when
from engine.objects.end_sign import _sign_place
from engine.objects.rows import all_, get, put
from engine.player.characters import characters_live
from zones.mushroom_hill.manifest import manifest
from zones.mushroom_hill.world.world import ACT2_LIMITS

# keep the sign and arena bounds in the same frame as the players after the $4200 shift
SHIFT_X = manifest['actShift']['x']
HANDOFF = V.mhz_mb_handoff
BOUND_EDGES = ('min_x', 'max_x', 'min_y', 'max_y')


def save_bounds():
    """Capture the current camera bounds before the Act 1 -> Act 2 swap."""
    return [V['mhz_mb_saved_' + edge].set(V['s3k_cam_' + edge]) for edge in BOUND_EDGES]


def restore_bounds():
    """Restore the camera bounds captured before the Act 1 -> Act 2 swap."""
    return [V['s3k_cam_' + edge].set(V['mhz_mb_saved_' + edge]) for edge in BOUND_EDGES]


def stage_state(c):
    """Declare the stage scalars owned by the Act 1 -> Act 2 handoff."""
    return {'mhz_mb_handoff': 0, **{f'mhz_mb_saved_{edge}': 0 for edge in BOUND_EDGES}}


def _act2(c):
    data = c['actData']
    return data[2] if 2 in data else data['2']


def _remember_sign(c):
    if not c['both']:
        return []
    return when(all_(V.s3k_act.eq(1), V.s3k_transition_state.eq(2), V.s3k_transition_lock.eq(1), HANDOFF.eq(0)), [
        V.s3k_transition_sign_x.set(get('x', V.s3k_transition_sign_row) + SHIFT_X),
        V.s3k_transition_sign_y.set(get('y', V.s3k_transition_sign_row)),
        *save_bounds(),
        HANDOFF.set(1),
    ])


def handoff_procedures(c):
    """Define the Act 1 -> Act 2 map handoff procedure run once Act 1 results lock the player."""
    if not c['both']:
        return []
    ready = all_(V.s3k_act.eq(1), V.s3k_transition_state.eq(2), V.s3k_transition_lock.eq(1),
                 V.s3k_dead.eq(0), HANDOFF.eq(1))
    return [procedure(
        'mhz_map_handoff', [when(ready, [call('s3k_act_swap')])],
        label='cross into act 2',
        comment='Once Act 1 results lock the player and capture the sign, load Act 2 under both players and shift 16896 px left.',
    )]


def handoff_play_tail(c):
    return [call('mhz_map_handoff')] if c['both'] else []


def act_swap(c):
    """Restore the shifted arena bounds and landed signpost after s3k_act_swap loads Act 2."""
    if not c['both']:
        return []
    slot = V.s3k_transition_sign_row
    face = V.s3k_char if characters_live(c['view']) else 0
    return when(HANDOFF.eq(1), [
        *restore_bounds(),
        V.s3k_cam_min_x.change(SHIFT_X),
        V.s3k_cam_max_x.change(SHIFT_X),
        when(V.s3k_cam_min_x < c['half'], [V.s3k_cam_min_x.set(c['half'])]),
        when(V.s3k_cam_max_x < V.s3k_cam_min_x, [V.s3k_cam_max_x.set(V.s3k_cam_min_x)]),
        *_sign_place(V.s3k_transition_sign_x, V.s3k_transition_sign_y, 3),
        when(slot > 0, [put('frame', face, slot), L.obj_slots.append(slot)]),
        when(V.obj_projectile_slot > 0, [L.obj_slots.append(V.obj_projectile_slot)]),
        V.s3k_transition_sign.set(3),
        V.pending_load.set(1),
        HANDOFF.set(2),
    ])


def results_done(c, clear):
    """Relabel apparent Act 1 to Act 2 after tally, reset checkpoint to Act 2 start, and fold Act 2's clear."""
    if not c['both']:
        return clear
    act2 = _act2(c)
    x, y = act2['start'][0], act2['start'][1]
    return when(HANDOFF.eq(2), [
        V.s3k_act_shown.set(2),
        V.s3k_transition_state.set(3), V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(0),
        V.rings.set(0), V.s3k_timer_ticks.set(0), V.s3k_life_flags.set(0),
        V.obj_boss_started.set(0), V.obj_boss_defeated.set(0),
        V.checkpoint_x.set(x), V.checkpoint_y.set(y), V.checkpoint_facing.set(1),
        V.s3k_checkpoint_timer.set(0), V.s3k_checkpoint_plane.set(0),
        V.obj_checkpoint_priority.set(0), V.obj_checkpoint_number.set(0),
        call('s3k_checkpoint_save'),
        V.s3k_saved_cam_min_y.set(ACT2_LIMITS['minY']), V.s3k_saved_water.set(act2['water']),
        V.s3k_music_override.set(''),
        HANDOFF.set(3),
        broadcast('music_start'),
    ], else_=clear)


def transition_tail(c):
    """Capture the landed sign at results lock and ease Act 2's camera bounds after the 120-tick title card."""
    if not c['both']:
        return []
    return [
        _remember_sign(c),
        when(all_(HANDOFF.eq(3), V.s3k_transition_state.eq(3), V.s3k_transition_ticks > 120), [
            V.s3k_transition_state.set(0), V.s3k_transition_ticks.set(0),
            V.s3k_cam_ease.set(1), HANDOFF.set(0),
        ]),
    ]
