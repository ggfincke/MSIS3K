# zones/flying-battery/transition.py
# drop the sign, tally once, shift both players and run off the hull after the final capsule

from engine.core.acts import dispatch_act
from engine.core.animate import cx, cy
from engine.core.blocks import V, broadcast, call, when
from engine.objects.end_sign import act_switch, end_sign, hidden_monitors
from engine.objects.runtime import shift_birds
from zones.flying_battery.manifest import manifest

DECK_TOP = -0x690 + 17
# loc_86334 presses A for a tick & holds it for $1F more
PRESS = 0x1F + 1
SHIFT = (manifest['actShift']['x'], manifest['actShift']['y'])
HIDDEN = hidden_monitors(rows=lambda c: [i for i, row in enumerate(c['rows'], 1)
                                         if row['kind'] == 'monitor' and row.get('range') == 2])
SIGN = end_sign(prefix='fbz', sign_x=lambda c: 0x2F00, shift=SHIFT,
                falling=HIDDEN['falling'], landed=HIDDEN['landed'])


def procedures(c):
    if not c['both']:
        return []
    return [act_switch(prefix='fbz', shift=SHIFT, free=True, keep=[
        shift_birds(*SHIFT),
        V.s3k_boss_camera_lock.set(0), V.obj_checkpoint_priority.set(0), V.obj_checkpoint_number.set(0),
        V.s3k_checkpoint_timer.set(0), V.s3k_life_flags.set(0), V.s3k_card_at.set(0),
    ], then=[call('s3k_checkpoint_save'), V.s3k_music_override.set(''), broadcast('music_start')])]


def results_done(c, clear):
    if not c['has'](2):
        return clear
    return SIGN['game']['resultsDone'](c, [
        # loc_708AA hands him back w/ right held (world.py's sampleInput) & the pad locked
        V.s3k_transition_state.set(4), V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(0),
        V.s3k_ctrl_locked.set(1), V.fbz_phase.set(8), V.fbz_wait.set(0), V.s3k_inc_end_x.set(cx(0x3738)),
        V.s3k_boss_camera_lock.set(0), V.s3k_music_override.set(''), broadcast('music_start'),
    ])


def _hop():
    # loc_86334 jumps him over whatever he pushes against. Status_Push needs the ground
    return [
        when(V.fbz_wait > 0, [V.fbz_wait.change(-1)]),
        when(V.grounded & ~V.s3k_push_side.eq(0), [V.fbz_wait.set(PRESS)]),
    ]


def _escape():
    # Do_ResizeEvents lets the view down 2 px a tick, 8 once a falling player pulls it to the bottom bound
    bottom = V.s3k_cam_min_y
    falling = ~V.grounded & ~(V.camera_native_y - 8 > bottom)
    return [
        *_hop(),
        when(bottom > cy(0x1000), [bottom.change(-2 - 6 * falling)]),
        when(V.camera_native_y < cy(0x720) + 1, [
            V.s3k_transition_state.set(0), V.s3k_ctrl_locked.set(0), call('s3k_start_new_level'),
        ]),
    ]


def tail(c):
    return [
        # the doorway checks stop through the sign, results & escape but the clouds don't
        dispatch_act(c['acts'], lambda act: [call(f'fbz_{act}_drift')]),
        when(V.s3k_transition_state.eq(3) & (V.s3k_transition_ticks > 120), [
            V.s3k_transition_state.set(0), V.s3k_transition_ticks.set(0),
        ]) if c['both'] else [],
        when(V.s3k_transition_state.eq(4), _escape()) if c['has'](2) else [],
    ]
