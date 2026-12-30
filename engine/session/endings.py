# engine/session/endings.py
# freeze a terminal clear and advance the rescue, restoration, staff roll and final pose at 60 hz

from engine.core.blocks import L, V, add, block, broadcast, call, key, when
from engine.core.maps import BY_ID

# the campaign uses the seven chaos emerald bits for restoration, including the solo routes
ALL_EMERALDS = BY_ID['doomsday']['requiredEmeralds']
LAND_AT = 96
# the supplied wind pass lasts 0.380 seconds, or 23 simulation ticks
WIND_TICKS = 23
ISLAND_AT = 240
CREDITS_AT = ISLAND_AT + 300
CREDIT_TICKS = 180
CREDIT_PAGES = 23
POSE_AT = CREDITS_AT + CREDIT_PAGES * CREDIT_TICKS
END_AT = POSE_AT + 300
ENDING_STATE = {'s3k_ending_ticks': 0, 's3k_ending_character': 0, 's3k_ending_complete': 0}


def ending_state(c):
    return ENDING_STATE.copy()


def ending_start(c):
    """Enter after the engine has consumed the exit, cleared the code and stopped all sounds."""
    # kill clear releases machinery, the character's moves, shields and the zone's own holds without spending a life
    # both sky sanctuary and the death egg arena hold map 2 and support tails. doomsday has no flock
    return [
        V.s3k_ending_ticks.set(0), V.s3k_ending_character.set(V.s3k_character),
        V.s3k_ending_complete.set(add(0, V.s3k_emeralds.eq(ALL_EMERALDS))),
        call('s3k_kill_clear'), V.vy.set(0), V.s3k_sidekick.set(0), V.s3k_assist.set(0),
        V.s3k_assist_trigger.set(0), call('s3k_birds_clear') if c['has'](2) else [],
        V.s3k_gravity.set(1), V.s3k_last_gravity.set(1) if c['has'](3) else [],
        V.s3k_ctrl_locked.set(0), V.s3k_player_hold.set(0) if c['playerHold'] else [],
        V.s3k_boss_camera_lock.set(0), V.obj_boss_started.set(0), V.obj_boss_phase.set(0),
        V.obj_player_pose.set(''), V.obj_tunnel.set(0), V.hit_request.set(0),
        V.pending_load.set(0), V.s3k_map_pending.set(0) if c['has'](3) else [],
        V.s3k_over.set(0), V.s3k_transition_ticks.set(0), V.s3k_music_override.set(''),
        V.s3k_boost_fx_was.set(0), V.s3k_boost_fx_age.set(99),
        L.obj_nearby.clear(), L.obj_nearby_paths.clear(), L.obj_slots.clear(), L.obj_platforms.clear(),
        L.obj_win_roam.clear(),
        # music_once stops the previous worker itself. a separate audio_stop could cancel the credits
        V.s3k_music_once_name.set('credits'), broadcast('music_once'),
    ]


def ending_tick(c):
    # the input poll records edges through the opening second, so holding the last jump never skips the ending
    ticks = V.s3k_ending_ticks
    skip = V.confirm_edge | (key('q') & ~V.menu_q_prev) | (key('enter') & ~V.enter_prev)
    if c['view']['gamepad']:
        skip = skip | (V.s3k_pad_start & ~V.menu_start_prev)
    return [
        ticks.change(1),
        when((ticks < LAND_AT) & ((LAND_AT - ticks) % WIND_TICKS).eq(0), [broadcast('s3k_ending_wind')]),
        when(ticks.eq(LAND_AT), [broadcast('s3k_ending_land')]),
        when((ticks > END_AT - 1) | ((ticks > 59) & skip), [
            block('sound_stopallsounds'), V.s3k_music_once_name.set(''), V.title_ticks.set(0),
            [V[name].set(value) for name, value in ENDING_STATE.items()],
            call('s3k_return_title'),
        ]),
    ]


ENDING_PART = {'stageState': ending_state, 'endingStart': ending_start, 'endingTick': ending_tick, 'controlLock': True}
