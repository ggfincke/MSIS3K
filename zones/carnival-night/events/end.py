# zones/carnival-night/events/end.py
# act 2's end as a game part: the end boss arena's lock, bounds & music wait, the capsule results' outro & the next zone

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import cx, cy
from engine.core.blocks import V, add, broadcast, call, floor, procedure, when
from engine.game import act_bounds
from engine.objects.rows import all_
from zones.carnival_night.bosses.end_boss import (ARENA_LEFT, ARENA_RIGHT, ARENA_Y, CAPSULE_OUT, CANNON, DONE, END, LAUNCHED, LOCKED, OPEN,
                                                 RESULTS, START, WALK, edge_chunks, right_target)

# word_6E46E: the native camera's top-left range that locks the arena (Check_CameraInRange)
LOCK_TOP, LOCK_LEFT = (
    read_table('zones/carnival-night/assets/tables/events-end.json', 'LOCK_TOP', tuple, 2),
    read_table('zones/carnival-night/assets/tables/events-end.json', 'LOCK_LEFT', tuple, 2),
)
# the outro's bounds: loc_6E724's max x ($310 past the arena's left) & min y, and E's max y
OUTRO_RIGHT, OUTRO_TOP = ARENA_LEFT + 0x310, 0x200


# Player_LevelBound: x within left .. right, w/ the speeds cleared whichever way he moves (as hydrocity's arena)
def _box(left, right):
    return [
        when(V.player_x < left, [V.player_x.set(left), V.vx.set(0), V.ground_speed.set(0)]),
        when(V.player_x > right, [V.player_x.set(right), V.vx.set(0), V.ground_speed.set(0)]),
    ]


# sub_85D6A at the arena's camera: Boss_flag, cmd_FadeOut, a 2 s wait & Pal_CNZEndBoss into line 2; Check_CameraInRange
# keeps whether the camera sat below the arena's y & right of its left for loc_85CA4's locks
def _lock():
    in_range = all_(~(V.camera_native_y > cy(LOCK_TOP[0])), ~(V.camera_native_y < cy(LOCK_TOP[1])),
                    ~(V.camera_native_x < cx(LOCK_LEFT[0])), ~(V.camera_native_x > cx(LOCK_LEFT[1])))
    return when(END.eq(OPEN) & in_range, [
        END.set(LOCKED), V.cnz_end_t.set(2 * 60), V.cnz_end_music.set(0), V.cnz_end_ylock.set(0),
        V.cnz_end_xlock.set(0),
        V.cnz_end_below.set(add(0, V.camera_native_y < cy(ARENA_Y))),
        V.cnz_end_right.set(add(0, V.camera_native_x > cx(ARENA_LEFT))),
        broadcast('boss_music_fade'), V.obj_boss_started.set(1), V.cnz_line2.set(2), V.s3k_boss_camera_lock.set(1),
    ])


# loc_85CA4: mus_EndBoss after the wait ($2E past 0); y: a camera at or above the arena's ratchets the top bound down to it,
# one below waits until within $60; x: the left (or right) bound follows the camera into the arena's range; then the body
# starts (s3air: x is left-anchored, its right bound the wider of the arena's & the view's in left-edge terms)
def _arena(half):
    width = 2 * half
    lock_y = [V.s3k_cam_max_y.set(cy(ARENA_Y)), V.s3k_cam_min_y.set(cy(ARENA_Y)), V.cnz_end_ylock.set(1)]
    lock_x = [
        V.s3k_cam_min_x.set(ARENA_LEFT + half), V.s3k_cam_max_x.set(max(ARENA_RIGHT, ARENA_LEFT + width - 320) + half),
        when(V.s3k_cam_max_x > V.s3k_width_px - half, [V.s3k_cam_max_x.set(V.s3k_width_px - half)]),
        V.cnz_end_xlock.set(1), V.cnz_end_box_r.set(ARENA_RIGHT), V.cnz_end_box_target.set(ARENA_RIGHT),
    ]
    return when(END.eq(LOCKED), [
        when(~V.cnz_end_music, [V.cnz_end_t.change(-1), when(V.cnz_end_t < 0, [
            broadcast('boss_music_start'), V.cnz_end_music.set(1),
        ])]),
        when(~V.cnz_end_ylock, [when(V.cnz_end_below, [
            when(~(V.camera_native_y < cy(ARENA_Y + 0x60)), lock_y),
        ], else_=[when(~(V.camera_native_y > cy(ARENA_Y)), lock_y, else_=[V.s3k_cam_max_y.set(V.camera_native_y)])])]),
        when(~V.cnz_end_xlock, [when(V.cnz_end_right, [
            when(~(V.camera_native_x > cx(ARENA_RIGHT)), lock_x, else_=[V.s3k_cam_max_x.set(V.camera_native_x)]),
        ], else_=[when(~(V.camera_native_x < cx(ARENA_LEFT)), lock_x, else_=[V.s3k_cam_min_x.set(V.camera_native_x)])])]),
        when(V.cnz_end_music & V.cnz_end_ylock & V.cnz_end_xlock, [END.set(START)]),
    ])


# the outro's camera: loc_6E724 & loc_6E7B6 hold the left bound at the camera; Obj_DecLevStartYGradual takes the top
# bound to $200 ($4000 a tick faster each tick) & Camera_target_max_Y_pos $200 the bottom one (2 px a tick)
def _outro_camera(c):
    ratchet = (END.eq(CAPSULE_OUT) | END.eq(RESULTS)) | ((END > WALK) & (END < DONE))
    return [
        when(ratchet & (V.camera_native_x > V.s3k_cam_min_x), [V.s3k_cam_min_x.set(V.camera_native_x)]),
        when((END > RESULTS) & (V.s3k_cam_max_y < cy(OUTRO_TOP)), [
            V.cnz_end_ease.change(1), V.s3k_cam_max_y.change(floor(V.cnz_end_ease / 4)),
            when(V.s3k_cam_max_y > cy(OUTRO_TOP), [V.s3k_cam_max_y.set(cy(OUTRO_TOP))]),
        ]),
        when((END > CANNON) & (V.s3k_cam_min_y < cy(OUTRO_TOP)), [
            V.s3k_cam_min_y.change(2), when(V.s3k_cam_min_y > cy(OUTRO_TOP), [V.s3k_cam_min_y.set(cy(OUTRO_TOP))]),
        ]),
    ]


# the arena tick, after sonic moves: the lock, its bounds, sonic's box (the native bounds + $10 .. + $128, s3air's +$100
# on the right once launched) & the fade once sonic is wholly above the view (s3air: the rom's camera y + $20 fires
# w/ him inside a taller view), then StartNewLevel
def _arena_procedures(c):
    if not c['has'](2):
        return []
    half, height = c['view']['halfWidth'], c['view']['height']
    box = _box(V.s3k_cam_min_x - half + 0x10, V.cnz_end_box_r + 0x128 + 0x100 * (END.eq(LAUNCHED)))
    # Obj_IncLevEndXGradual on the native bound: $4000 a tick faster each tick, stopping at its target
    box_ease = when(V.cnz_end_box_r < V.cnz_end_box_target, [
        V.cnz_end_box_t.change(1), V.cnz_end_box_r.change(floor(V.cnz_end_box_t / 4)),
        when(~(V.cnz_end_box_r < V.cnz_end_box_target), [V.cnz_end_box_r.set(V.cnz_end_box_target), V.cnz_end_box_t.set(0)]),
    ])
    bounds = act_bounds(half)
    return [
        procedure('cnz_end_arena_tick', [
            # loc_85CA4 runs from the tick after the lock
            _arena(half), _lock(), *_outro_camera(c),
            box_ease, when(V.cnz_end_xlock & (END > OPEN) & (END < DONE), box),
            when(END.eq(LAUNCHED) & V.cnz_cannon_force.eq(0) & (V.player_y > V.camera_y + height / 2 + 0x20), [
                END.set(DONE), call('s3k_start_new_level'),
            ]),
        ]),
        # a respawn's bounds: the act's own, the camera recentred (kinds/end_boss.py cnz_end_respawn)
        procedure('cnz_end_release_bounds', [
            bounds['minX'], bounds['maxX'], bounds['minY'], bounds['maxY'], V.s3k_boss_camera_lock.set(0),
            V.s3k_inc_end_x.set(0), V.s3k_inc_end_x_ticks.set(0), call('camera_reset'),
        ]),
    ]


# loc_6E724 once the results end (_unkFAA8 clear): Restore_PlayerControl, Restore_LevelMusic, the top bound's ease to
# $200 & the right bound's to $4760 + $310; the walk right to the cannon follows (kinds/end_boss.py)
def _results_done(c, value):
    half = c['view']['halfWidth']
    outro = [
        V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), END.set(WALK), V.cnz_end_ease.set(0),
        broadcast('music_start'), *right_target(half, OUTRO_RIGHT), *edge_chunks(),
    ]
    return for_act(c['acts'], 2, outro, value) if c['has'](2) else value


# the part's game fields (game.py PARTS); kinds/end_boss.py declares the scalars both sides share
end_game = {
    'gameProcedures': _arena_procedures,
    # kinds/carriers.py cannon_ride reads the forced shot in either act, & cnz_end_reset runs w/ act 2's objects only
    'stageStart': lambda c: [V.cnz_cannon_force.set(0)] if c['has'](2) else [],
    'playTail': lambda c: for_act(c['acts'], 2, [call('cnz_end_arena_tick')]) if c['has'](2) else [],
    'resultsDone': _results_done,
}
