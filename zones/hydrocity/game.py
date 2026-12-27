# zones/hydrocity/game.py
# hydrocity's water levels, act 1 arena, act switch & act 2 sink as fragments of engine/game.py

from functools import reduce

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import cy
from engine.core.blocks import L, V, add, and_, call, floor, math, procedure, when
from engine.player.characters import CHAR, characters_live
from engine.objects.end_sign import SIGN_WAIT, act_switch, end_sign
from engine.game import create_game
from engine.core.js_compat import js_entries
from engine.objects.cutscene_knuckles import CUTSCENE_KNUCKLES, MUSIC_FADE
from engine.objects.rows import all_, get, put
from engine.world.shake import view_shake
from engine.world.water import water_load, water_state, water_tick
from zones.hydrocity.manifest import manifest
from zones.hydrocity.objects.machinery import sidekick_move

# the water rules' block hooks by the name manifest.json's water gives them: act 1's boss lock holds its last level, and
# act 2's target freezes while the act switch's lock holds
WATER_HOOKS = {
    'bossCameraLock': lambda: V.s3k_boss_camera_lock,
    'transitionLock': lambda: (V.s3k_transition_state > 2) & V.s3k_transition_lock.eq(1),
}


def _water_hook(name):
    if name not in WATER_HOOKS:
        raise ValueError('Hydrocity has no water hook ' + name)
    return WATER_HOOKS[name]


# the water lines' levels as engine/world/water.py rules (manifest.json water w/ its hook names swapped for the hooks), in
# native y-down depths: act 1's word_6E8C snaps & boss lock, act 2's top..bottom ease (word_6EBA, loc_6A22A, loc_6A7C4)
# detail: zones/hydrocity/docs/NOTES.md#WATER
# * zones/hydrocity/world/world.py prunes the wet art no camera can show from the manifest's water (engine/world/water.py
# water_reach), so it is the one source; the acts key by int (engine/world/water.py reads int or '1' alike)
WATER = {
    int(act): {key: _water_hook(value) if key in ('hold', 'freeze') else value for key, value in js_entries(rules)}
    for act, rules in js_entries(manifest['water'])
}


# loc_62194's spot: the cutscene waits for sonic standing at native x $3990 or right of it
AWAIT_X = 0x3990


# CutsceneKnux_HCZ2's script table (engine/objects/cutscene_knuckles.py), for the view's half width, the actor's obj_* row & the
# Obj_CutsceneButton row it lands on ({row, x, y}, from objects.py; the draw needs neither the button nor the half
# width): s3's 320x224 camera maps onto this view by its centre (left + $A0, top + $70, y flipped)
# * s3k spawns the button as knuckles' child (ChildObjDat_665A2) & moves him $9E right of it to $3AE4, 4 px right of
# s3's placed $3AE0; the placement stays s3's
def knuckles_hcz2(*, half=None, row=None, button=None):
    def centre_x(n):
        return n + 0xa0

    def centre_y(n):
        return -(n + 0x70)

    # loc_6215E's $3940 cap keeps knuckles ($3AE0, half width $1C) past a 320 px view's right edge until he walks
    # adaptation: a wider view would show him for the whole wait, so its cap stops the view's right edge at his left
    # edge (Sonic 3 A.I.R.'s fn06215e idea), and his walk brings him in from the edge as on the source's screen
    arm_cap = min(centre_x(0x3940), 0x3ae0 - CUTSCENE_KNUCKLES['slot']['width'] - half)

    return {
        'act': 2, 'row': row, 'centreX': centre_x, 'centreY': centre_y,
        # loc_45550: the press sets Level_trigger_array+8, the $88 bridge's trigger; a script w/o a button leaves the
        # key out, as js's undefined drops from the dump
        **({'button': {**button, 'press': [V.obj_trigger_bridge.set(1)]}} if button is not None else {}),
        # before the button it starts over; after it the bridge stays down (rows persist across a respawn), so knuckles
        # is done
        'restart': lambda: get('frame', button['row']).eq(0),
        # adaptation: the source draws him from the arm on (routines 2 & 4, loc_62194 & loc_62014, standing at $3AE0),
        # off its 320 px screen; a wider view's drawn camera eases onto arm_cap 2 px a tick and would show him
        # meanwhile, so he is drawn from loc_62200's walk on, and the wide view matches the source's screen
        'drawnFrom': 'walk',
        'steps': [
            # word_62150 arms it; loc_6215E caps Camera_max_X_pos at $3940 (arm_cap on a wider view), which the drawn
            # camera eases onto 2 px a tick (engine/game.py camera_limits)
            {'move': 'arm',
             'x': read_table('zones/hydrocity/assets/tables/game.json', 'KNUCKLES_ARM_X', list, 2),
             'y': read_table('zones/hydrocity/assets/tables/game.json', 'KNUCKLES_ARM_Y', list, 2),
             'then': [V.s3k_cam_max_x.set(arm_cap)]},
            # loc_62194: until sonic stands at $3990 the camera can't scroll back left or up: min x from the native
            # camera, the top bound from the drawn one, which sits over the native camera (a top bound at the native
            # camera would pull the view down)
            {'move': 'await', 'x': AWAIT_X, 'then': MUSIC_FADE(),
             'otherwise': [V.s3k_cam_min_x.set(V.camera_native_x), V.s3k_cam_max_y.set(V.camera_y)]},
            # loc_621BC & loc_621D6: the knuckles theme follows the fade; after 3 s he turns left & Camera_min_Y_pos is
            # $5C0
            {'move': 'wait', 'ticks': 180, 'at': {121: [V.s3k_music_override.set('knuckles')]},
             'then': [put('flip', -1, row), V.s3k_cam_max_y.set(centre_y(0x5c0))]},
            # loc_62200 walks 4 px a tick for $1F + 1 ticks; loc_62216 holds frame $20 for $3F + 1, then loc_62232 hops
            {'move': 'walk', 'dx': -4, 'ticks': 32},
            {'move': 'hold', 'ticks': 64, 'vx': -1, 'vy': 4},
            {'move': 'jump'},
            # loc_62242 (Obj_DecLevStartYGradual & Obj_IncLevEndXGradual) eases the bounds back
            # adaptation: with no Player_LevelBound here, the min x the cutscene froze is released too
            {'move': 'leave', 'then': [V.s3k_cam_min_x.set(half), V.s3k_cam_ease.set(1), *MUSIC_FADE()]},
            {'move': 'restore', 'ticks': 121, 'then': [V.s3k_music_override.set('')]},
        ],
    }


# CutsceneKnux_HCZ2 deletes itself while Player_1 is knuckles (character_id 2), so his loc_6215E camera cap & button
# child never exist; adaptation: a knuckles run plays sonic's route, so the $88 bridge (bridge_row) still drops once he
# stands on it at the await's spot (the button, hidden at the reset, still records the press)
def knuckles_bridge(*, bridge_row, button_row):
    ready = all_(V.obj_standing.eq(bridge_row), ~(V.player_x < AWAIT_X), ~V.obj_controlled)
    return procedure('hcz_knux_bridge_tick', [
        when(get('frame', button_row).eq(0) & ready, [put('frame', 1, button_row), V.obj_trigger_bridge.set(1)]),
    ])


# a turbowarp build's act 2 reset hides the button a knuckles run never spawns
def knuckles_button_reset(view, button_row):
    if not characters_live(view):
        return []
    return when(V.s3k_char.eq(CHAR['knuckles']), [put('visible', 0, button_row)])


# act 2's cutscene tick: a turbowarp build runs the knuckles bridge in its place for a knuckles player 1
def _cutscene_tick(c):
    if not characters_live(c['view']):
        return call('s3k_cutscene_tick')
    return when(V.s3k_char.eq(CHAR['knuckles']), [call('hcz_knux_bridge_tick')], else_=[call('s3k_cutscene_tick')])


# the act 2 results' end (s3.asm loc_48F68 once _unkFAA8 clears): Ctrl_1_locked w/ sonic let go standing
# (Restore_PlayerControl), Camera_min_Y_pos 0 & the geyser exit (boss2.py _exit_motion) from the next tick; no music
# after Act Complete, and the clock stays stopped while obj_boss_defeated holds
EXIT_START = [
    V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), V.s3k_ctrl_locked.set(1), V.s3k_cam_max_y.set(cy(0)),
    V.hcz_boss2_end.set(1), V.hcz_boss2_end_ticks.set(0),
]


# HCZ1BGE_DoTransition moves everything $3600 left (manifest.json actShift); the act 1 arena lock (camera centre 14112,
# -1704) lands at native x $80+$A0
SHIFT_X = manifest['actShift']['x']
# big shaker's end sign, which objects.py places among its effect states
SIGN = end_sign(prefix='hcz', sign_x=lambda c: get('x', c['z']['bossRow']), shift=[SHIFT_X])
ARENA_CENTRE = WATER[1]['holdCentre']
ARENA_X = ARENA_CENTRE + SHIFT_X
ARENA_Y = -1704
# loc_48608 sways sonic about native x $80+$A0 and lets go at native y $828
SINK_X = 0x80 + 0xa0
SINK_END_Y = -0x828


# adaptation: a view wider than the arena's left edge would show past act 2's x 0, so the act 2 lock stops at the map edge
def _arena_lock(half):
    return max(ARENA_X, half)


# add(0, test) turns a comparison into the number 0 or 1, as the js stores it
def _number(test):
    return add(0, test)


# sonic left of the sink centre, as a fresh block per use
def _left_of_sink():
    return V.player_x < SINK_X


# each hook below is called w/ engine/game.py's c = {view, acts, has, both, half, actData}

# preserve the original arena center in any viewport width
def _camera_lock(c):
    acts, both, half = c['acts'], c['both'], c['half']
    # a view that act 2 has to lock right of the arena centre pans there over the sign's wait, so the act switch lands
    # on the same picture; act 1 fills past its map edge w/ arena wall
    pan = _arena_lock(half) - ARENA_X
    arena_pan = [
        when(V.s3k_transition_state.eq(1), [V.camera_x.change(floor(V.s3k_transition_ticks / (SIGN_WAIT / pan)))]),
        when(V.s3k_transition_state > 1, [V.camera_x.change(pan)]),
        when(V.camera_x > ARENA_CENTRE + pan, [V.camera_x.set(ARENA_CENTRE + pan)]),
    ] if both and pan > 0 else []
    return for_act(acts, 1, [when(V.s3k_boss_camera_lock, [
        V.camera_x.set(ARENA_CENTRE), V.camera_y.set(ARENA_Y), V.camera_lead.set(0), *arena_pan,
        V.camera_native_x.set(ARENA_CENTRE), V.camera_native_y.set(ARENA_Y),
    ])])


# start, restart & respawn re-derive the opening palette from the new camera, as s3 restarts HCZ1_Resize at routine 0
def _camera_reset(c):
    return [V.s3k_intro_palette.set(0), V.s3k_intro_done.set(0),
            [call('hcz_wall_reset'), call('hcz_bg2_scroll')] if c['has'](2) else []]


# ShakeScreen_Setup writes offset 0 while sonic dies (the wall's tick, & its timed countdown, wait in playTail)
def _camera_tick(c):
    if not c['has'](2):
        return []
    return [when(V.s3k_dead > 0, [V.s3k_shake_offset.set(0)]), call('hcz_bg2_scroll')]


# HCZ2_ScreenEvent adds the wall chase's native y-down shake to Camera_Y_pos_copy, the drawn camera, & HCZ2_WallMove's
# background y follows that copy, so the background re-scrolls from the camera the wall alone shakes (the boost's shake
# moves the drawn camera only); the screen shake option drops the whole application
def _view_shake(c):
    if not c['has'](2):
        return []
    return [
        when(V.opt_shake & ~V.s3k_shake_offset.eq(0), [
            V.camera_y.change(0 - (V.s3k_shake_y + V.s3k_shake_offset)), call('hcz_bg2_scroll'),
            V.camera_y.change(V.s3k_shake_y + V.s3k_shake_offset),
        ]),
        *view_shake(),
    ]


# act 2's wall chase (its mode, offset & shake), the act switch's sink side & act 1's opening palette (s3k_intro_palette
# draws the terrain's & objects' intro twins; s3k_intro_done latches it off)
def _stage_state(c):
    return {
        **({'s3k_wall_mode': 0, 's3k_wall_offset': 0, 's3k_wall_shake_flag': 0} if c['has'](2) else {}),
        **({'s3k_transition_side': 0} if c['both'] else {}),
        's3k_intro_palette': 0, 's3k_intro_done': 0,
    }


def _water_tick(c):
    # the native camera's left & top (Camera_X_pos & Camera_Y_pos), w/o the drawn camera's lead or look
    def camera_left():
        return V.camera_native_x - 0xa0

    def camera_top():
        return 0 - V.camera_native_y - 0x70

    intro_palette = when(~V.s3k_intro_done, [
        when(camera_left() < 864, [V.s3k_intro_palette.set(~(camera_top() < 992))]),
        when(~(camera_left() < 2304) & ~(camera_top() < 1280), [V.s3k_intro_palette.set(0), V.s3k_intro_done.set(1)]),
    ])
    return water_tick(c, WATER, before={1: [intro_palette]})


# act 1's arena clamp: the curved tile seats sonic just beyond the clamp before it turns vertical; keep its supported
# uphill tangent so a spin dash can finish climbing the bank
def _arena_tick(both):
    def climbing(direction, steep, upright):
        return reduce(and_, [V.grounded, V.s3k_ground_attached, V.s3k_surface_direction.eq(direction), steep, upright,
                             V.vy > 0])

    left_edge, right_edge = 13984 + V.collision_radius, 14240 - V.collision_radius
    left_climb = climbing(3, V.surface_angle < -45, ~(V.surface_angle < -90))
    right_climb = climbing(1, V.surface_angle > 45, ~(V.surface_angle > 90))
    locked = reduce(and_, [*([V.s3k_act.eq(1)] if both else []), V.s3k_boss_camera_lock, V.deaths.eq(V.deaths_before)])
    return procedure('hcz_boss_arena_tick', [when(locked, [
        when(V.player_x < 13984 + V.collision_radius, [
            V.player_x.set(left_edge), when(V.vx < 0, [V.vx.set(0), when(~left_climb, [V.ground_speed.set(0)])]),
        ]),
        when(V.player_x > 14240 - V.collision_radius, [
            V.player_x.set(right_edge), when(V.vx > 0, [V.vx.set(0), when(~right_climb, [V.ground_speed.set(0)])]),
        ]),
    ])])


def _game_procedures(c):
    return [_arena_tick(c['both'])] if c['has'](1) else []


# HCZ1BGE_DoTransition: the camera keeps the arena & the water sits at $6A0
def _after_results_start(c):
    if not c['both']:
        return []
    lock = _arena_lock(c['half'])
    # * js negation: a top of 0 would be -0, which the exact dump keeps
    act2_top = -WATER[2]['top'] if WATER[2]['top'] else -0.0
    return [act_switch(
        prefix='hcz', shift=[SHIFT_X],
        # the arena bounds stay & the lock goes, so the switch's s3k_boss_reset leaves the camera alone
        keep=[
            V.s3k_boss_camera_lock.set(0), V.s3k_cam_min_x.set(lock), V.s3k_cam_max_x.set(lock),
            V.s3k_cam_min_y.set(ARENA_Y), V.s3k_cam_max_y.set(ARENA_Y),
            V.s3k_water_y.set(act2_top), V.s3k_water_target.set(act2_top), L.water_surface.replace(1, act2_top),
            V.s3k_water_visual_y.set(act2_top),
        ],
        then=[call('hcz_wall_reset')],
    )]


# the in-level title card holds 120 ticks before loc_480C0 releases the current
def _transition_tail(c):
    if not c['both']:
        return []
    # loc_48608: once sonic is under water the current takes him (object_control 1, anim $F) w/ sub_48784's opening sway
    # speed; the arena's camera bounds hold until loc_486DA (sonic3k.asm loc_6A896) lets go (_transition_player), so
    # sonic sinks off screen before Make_LevelSizeObj lets the camera follow
    sink_start = when(V.s3k_transition_lock.eq(1) & V.in_water, [
        V.s3k_transition_lock.set(2), V.s3k_transition_ticks.set(1), V.s3k_transition_side.set(_number(_left_of_sink())),
        V.vx.set(16 - math('abs', V.player_x - SINK_X) / 8), when(V.vx < 0, [V.vx.set(0)]),
        when(_left_of_sink(), [V.vx.set(0 - V.vx)]),
    ])
    # loc_480F0 adds a loc_48554 bubble each tick for 48 ticks; the shared 16-slot pool takes one every 4th
    bubbling = V.s3k_transition_lock.eq(2) & (V.s3k_transition_ticks < 48) & (V.s3k_transition_ticks % 4).eq(1)
    return [
        when(V.s3k_transition_state.eq(3) & (V.s3k_transition_ticks > 120), [
            V.s3k_transition_state.set(4), V.s3k_transition_ticks.set(0),
        ]),
        when(V.s3k_transition_state.eq(4), [sink_start, when(bubbling, [call('hcz_sink_bubble')])]),
    ]


# the locked player: standing still, or carried by the current (sub_4875A sway about SINK_X, $200 down) until native y
# $828, where Restore_PlayerControl lets go and Make_LevelSizeObj eases the arena's bounds out to the act's
# * a single-act build only holds sonic still for its results
def _transition_player(c, hold):
    if not c['both']:
        return hold

    # the sway's pull: +1 left of the sink centre, -1 right of it
    def pull():
        return 2 * _left_of_sink() - 1

    return when(V.s3k_transition_lock.eq(1), hold, else_=[
        V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
        V.vx.change(pull()),
        when(~V.s3k_transition_side.eq(_number(_left_of_sink())), [
            V.s3k_transition_side.set(_number(_left_of_sink())), V.vx.change(pull()),
        ]),
        V.player_x.change(V.vx), V.player_y.change(-2), V.vy.set(-2), V.grounded.set(0), V.ground_speed.set(0),
        V.player_pose.set('fall'),
        when(~(V.player_y > SINK_END_Y), [
            V.s3k_transition_lock.set(0), V.s3k_transition_state.set(0), V.s3k_cam_ease.set(1), V.vx.set(0),
            V.vy.set(0),
        ]),
    ])


ZONE = {
    'sidekickMove': sidekick_move,
    'cameraLock': _camera_lock,
    'cameraReset': _camera_reset,
    'cameraTick': _camera_tick,
    'viewShake': _view_shake,
    # the original act changes its water height at camera thresholds (WATER); act 2's eased line keeps a target
    'waterState': lambda c: water_state(c, WATER),
    'stageState': _stage_state,
    # a capture ends the hand launcher's throw assist (objects.py HYDRO_PLAYER)
    'capture': lambda c: [V.s3k_hand_assist_ticks.set(0)],
    'waterTick': _water_tick,
    'gameProcedures': _game_procedures,
    # act 2's water starts settled at its target
    'loadExtra': lambda c, act: water_load(c, WATER, act),
    # the end sign: big shaker's defeat fades the music, the sign drops & the results wait for its face; act 1's results
    # switch to act 2 in a build holding both, and act 2's start the geyser exit (EXIT_START)
    **SIGN['game'],
    'resultsDone': lambda c, clear: SIGN['game']['resultsDone'](c, EXIT_START if c['has'](2) else clear),
    'afterResultsStart': _after_results_start,
    'transitionTail': _transition_tail,
    'transitionPlayer': _transition_player,
    # big shaker (act 1) & the end boss (act 2) carry sonic while they hold him
    'bossPlayerTick': lambda c: for_act(c['acts'], 1, [call('hcz_boss_player_tick')], [call('hcz_boss2_player_tick')]),
    # after the player moves: act 1's arena clamp, then act 2's wall chase, knuckles cutscene & end boss arena
    'playTail': lambda c: [
        call('hcz_boss_arena_tick') if c['has'](1) else [],
        for_act(c['acts'], 2, [call('hcz_wall_chase_tick'), _cutscene_tick(c), call('hcz_boss2_arena_tick')]),
    ],
    # the exit's lock & its StartNewLevel into marble garden (EXIT_START)
    'controlLock': True, 'startNewLevel': True,
}


# act 2's wall offset blends w/ the camera, its background strip offsets are recomputed from the blended camera, and the
# cutscene knuckles' hidden row (knux_row), which his own sprite draws, moves w/ them
def _blend(c, knux_row):
    if not c['has'](2):
        return {}
    return {'scalars': ['s3k_wall_offset'], 'rows': [knux_row], 'derived': ['hcz_bg2_y', 'hcz_bg2_first_strip'],
            'rescroll': [call('hcz_bg2_scroll')]}


# row_ranges gives each act's obj_* row span from objects.py and rows_fill its procedure that fills the row lists stored
# empty; acts lists the acts this build holds; multi & standalone pass through to engine/game.py create_game
# knux_row is the act 2 cutscene knuckles' obj_* row (0 w/o act 2), for the display-rate blend
def create_hydro_game(*, view, row_ranges, acts, rows_fill, knux_row, multi=None, standalone=False):
    zone = {**ZONE, 'blend': lambda c: _blend(c, knux_row)}
    return create_game(zone=zone, manifest=manifest, view=view, row_ranges=row_ranges, acts=acts, rows_fill=rows_fill,
                       multi=multi, standalone=standalone)
