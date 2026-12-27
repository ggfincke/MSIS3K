# zones/angel-island/game.py
# angel island's game descriptor: world controls & sync, water, act starts, resize events, fire & map swap, act 2's end

from engine.core.tables import read_table
from typing import TYPE_CHECKING, TypedDict

from engine.core.acts import act_names, for_act
from engine.core.animate import cx, cy
from engine.core.blocks import L, V, add, block, broadcast, call, floor, procedure, when
from engine.player.characters import CHAR, characters_live
from engine.objects.end_sign import SIGN_WAIT, act_relabel
from engine.game import bound_left, bound_right, create_game, level_bound, native_reset
from engine.objects.cutscene_knuckles import MUSIC_FADE
from engine.player.physics import knockback
from engine.world.shake import SHAKE_STATE, view_shake
from engine.world.water import water_load, water_state, water_tick
from zones.angel_island.bosses.fire_breath import BOSS_FLAG, ENCOUNTER_T0, FIGHT_SPAWN, FIRE_REQUEST
from zones.angel_island.events.act1_story import LOCK_X, TRIGGER_X
from zones.angel_island.manifest import manifest
from zones.angel_island.objects.machinery import sidekick_move
from zones.angel_island.objects.native_draw import (NATIVE_COMPLETE, NATIVE_FRONT_COMPLETE, NATIVE_FRONT_RENDER,
                                            NATIVE_HIGH_COMPLETE, NATIVE_HIGH_RENDER, NATIVE_LOW_FRONT_COMPLETE,
                                            NATIVE_LOW_FRONT_RENDER)
from zones.angel_island.objects.sign import SIGN
from zones.angel_island.world.world import SHIP_WINDOW, foreground_layout, render_events, ship_loop_columns

if TYPE_CHECKING:
    from engine.game import MultiZone

# the water table the game runs and tools/replay/reach-check.mjs reads through the entry: act 1's fixed line & act 2's resting
# line w/ DynamicWaterHeight_AIZ2's one-way latch & retreat (traversal_b's walls & buttons read s3k_water_latch)
WATER = manifest['water']
ACT1_WIDTH = manifest['acts']['1']['widthChunks'] * 128
# the row kinds the ship's loop moves back by $200 w/ sonic (AIZ2_DoShipLoop's Level_repeat_offset, which the spilled
# rings' loc_1A7B0 & loc_1A83C subtract), as index.py gives their runs to the engine's autoscroll
LOOP_KINDS = ['scattered-ring', 'aiz-piece', 'aiz-ship-propeller', 'aiz-ship-bomb']
# loc_69526 & loc_69588 under Ctrl_1_locked (physics_sample_input's zone fragment): Ctrl_1_logical holds right on the
# walk until sonic reaches $4AD8, then up
END_INPUT = [when(V.aiz_end.eq(1), [V.input_axis.set(1), V.facing.set(1)]),
             when(V.aiz_end.eq(2), [V.s3k_held_up.set(1), V.facing.set(1)])]

# the world renderer's controls (world.py reads them), w/ their initial values
WORLD_CONTROLS = {
    'aiz_world_enabled': 0, 'aiz_world_state': 1, 'aiz_world_water': 1284, 'aiz_world_water_enabled': 1,
    'aiz_world_submerged': 0, 'aiz_world_tick': 0, 'aiz_world_tree_event': 0, 'aiz_world_palette_ticks': 0,
    # the background's inputs (world.py create_world): deformation mode (0 normal, 1 intro, 2 fire, 3 fire history), x
    # source, cloud accumulator, frame counter, screen shake, Events_bg+$16 & the fire's bg y & flame counter
    'aiz_world_bg_mode': 0, 'aiz_world_bg_source': 0, 'aiz_world_cloud': 0, 'aiz_world_frame': 0, 'aiz_world_shake': 0,
    'aiz_world_bg_shift': 0, 'aiz_world_fire_y': 0, 'aiz_world_fire_x': 0,
    # the ship band (AIZ2SE_ShipDraw): whether it shows & the view-centre camera it draws plane A from
    'aiz_world_band': 0, 'aiz_world_band_x': 0, 'aiz_world_band_y': 0,
    **{'aiz_world_tile' + str(i) + '_ticks': 0 for i in range(5)},
}

# world.py's render events around the engine's: world prepare & bg base before the bg, then the bg & low terrain
# water, and the high bg & its water before the high terrain (swapping w/ the player group as one band)
# detail: zones/angel-island/docs/NOTES.md#RENDER_ORDER
if any(id not in render_events
       for id in ['aiz_world_prepare', 'background_render', 'terrain_low_render', 'terrain_high_render']):
    raise ValueError('Angel Island world render events changed')
RENDER_ORDER = {
    'before': {
        'background_render': ['aiz_world_prepare', 'aiz_background_base_render'],
        'terrain_high_render': [NATIVE_LOW_FRONT_RENDER, 'aiz_background_high_render', 'aiz_background_high_water_render'],
        'boss_bubble_front_render': [NATIVE_FRONT_RENDER],
    },
    'after': {
        'background_render': ['aiz_background_water_render'],
        'terrain_low_render': ['aiz_terrain_water_low_render'],
        'terrain_high_render': ['aiz_terrain_water_high_render', NATIVE_HIGH_RENDER],
    },
    'resume': [
        {'after': 'objects_render', 'on': NATIVE_COMPLETE},
        {'after': NATIVE_LOW_FRONT_RENDER, 'on': NATIVE_LOW_FRONT_COMPLETE},
        {'after': NATIVE_HIGH_RENDER, 'on': NATIVE_HIGH_COMPLETE},
        {'after': NATIVE_FRONT_RENDER, 'on': NATIVE_FRONT_COMPLETE},
    ],
}


# the drawn camera's native top (Camera_Y_pos_copy, which the drawing maps): $70 above its centre, y flipped; the
# source's checks on Camera_Y_pos read camera_native_y
def _native_top():
    return 0 - V.camera_y - 0x70


# the world's controls from the drawn camera (after the display-rate blend & boost shake): the water line &
# Water_full_screen_flag, the animation clocks & the bg's inputs (world.py derives each deformation's origin);
# aiz_world_state is the sim's, FIRE_SYNC & INTRO_SYNC write the fire's & opening's, act 2's end its shake & band
def _world_sync(c):
    tiles = ['aiz_world_tile' + str(i) + '_ticks' for i in range(5)]
    # the drawn view's top line (y down), 68 lines above the native screen's on the 360 line view
    view_top = 0 - V.camera_y - c['view']['height'] / 2
    return [
        V.aiz_world_enabled.set(V.mode_active),
        # the flags are numbers, as world.py compares them
        when(V.s3k_water_visual_y > -100000, [V.aiz_world_water_enabled.set(1)],
             else_=[V.aiz_world_water_enabled.set(0)]),
        V.aiz_world_water.set(block('operator_round', {'NUM': 0 - V.s3k_water_visual_y})),
        # Handle_Onscreen_Water_Height sets the flag once the water line is at or above the screen's top, here the
        # drawn view's: at the native top the line would still be in sight w/ its row & the sprites over it drawn wet
        when(V.aiz_world_water > view_top, [V.aiz_world_submerged.set(0)], else_=[V.aiz_world_submerged.set(1)]),
        V.aiz_world_palette_ticks.set(V.stage_ticks - V.aiz_pal_shift),
        # the tile clocks run aiz_tile_shift behind (a copy while it is 0 keeps stage_ticks' own value)
        *(V[id].set(V.stage_ticks) for id in tiles),
        when(V.aiz_tile_shift > 0, [V[id].change(0 - V.aiz_tile_shift) for id in tiles]),
        # the bands' x source is Camera_X_pos_copy until an event writes Events_fg_1 (Adjust_BGDuringLoop keeps it
        # unwrapped through the ship's loops); AIZ1_Deform's cloud accumulator gains $2000 (1/8 px) a frame, mod 512
        # px since only the rows repeating the 512 px plane read it
        V.aiz_world_bg_source.set(V.camera_x - 160 + V.s3k_loop_total), V.aiz_world_frame.set(V.stage_ticks),
        V.aiz_world_cloud.set(V.stage_ticks / 8 % 512),
        # AIZ2_Deform takes the shake (Screen_shake_offset, drawn only w/ the shake option) back out of the drawn camera
        # before halving & adds Events_bg+$16
        V.aiz_world_shake.set(V.s3k_shake_offset * V.opt_shake), V.aiz_world_bg_shift.set(V.aiz_bg_shift),
        # the band's plane A camera is the ship camera's (EE98's word & EE9C as the native screen's top-left; HInt7
        # leaves its lines unshaken), as the view's centre
        V.aiz_world_band.set(V.aiz_band), V.aiz_world_band_x.set(V.aiz_ship_draw_x + 160),
        V.aiz_world_band_y.set(-112 - V.aiz_ship_draw_y),
    ]


# AIZ1_Resize's ratcheted min x from routine 2 on ($1308, its camera centre $A0 to the right)
ACT1_MIN_X = cx(0x1308)
# loc_1C4D0's forced checkpoint: once taken (Last_star_post_hit, the engine's s3k_star_post_hit) a
# RESTART resumes there as s3k's level reload does, while a fresh start plays the opening; a tape's consume-once
# preset aiz_opening_skip counts as taken for its stage
FORCED_CHECKPOINT = read_table('zones/angel-island/assets/tables/game.json', 'FORCED_CHECKPOINT', dict, 2)
# s3k_sidekick's values this zone writes (engine/player/characters.py SIDEKICK_STATE): the cpu, the fly-in & parked
SIDEKICK = {'cpu': 1, 'fly_in': 2, 'parked': 5}
# loc_1C4C4's Tails_CPU_routine 2 at the hand-off (engine/player/sidekick_ai.py ROUTINE's respawn, the catch-up)
# ? loc_13A10's $A while parked is not written: a stage left mid-opening would carry it into the next stage's cpu
CATCH_UP = 2


# SpawnLevelMainSprites runs Obj_AIZPlaneIntro only below Player_mode 2, so tails & knuckles start at Sonic_Start_Locations'
# AIZ1 (the forced checkpoint's own place) w/o the opening: a characters build starts them as the preset does
# detail: zones/angel-island/docs/NOTES.md#character_modes
def _act_start(c, act):
    if act != 1:
        return []
    skip = V.aiz_opening_skip.eq(1)
    if characters_live(c['view']):
        skip = skip | ~V.s3k_char.eq(CHAR['sonic'])
    return [
        when(skip, [V.aiz_opening_skip.set(0), V.s3k_star_post_hit.set(1)]),
        when(V.s3k_star_post_hit, [V.checkpoint_x.set(FORCED_CHECKPOINT['x']),
                                   V.checkpoint_y.set(FORCED_CHECKPOINT['y'])]),
    ]


# a sum keeps the world state a number, as its initial value is
def _world_state(id):
    return V.aiz_world_state.set(add(id, 0))


# the native camera's left (Camera_X_pos), w/o the drawn camera's lead (engine/game.py native_follow)
def _native_left():
    return V.camera_native_x - 0xa0


def _camera_at(x):
    return ~(V.camera_native_x < cx(x))


# Camera_max_Y_pos & Camera_min_Y_pos as the view's bottom & top bounds (the native screen's centre is the view's); the
# top never rises past the map's, which the taller view would show above y 0
def _max_y(y):
    return V.s3k_cam_min_y.set(cy(y))


def _min_y(y):
    return V.s3k_cam_max_y.set(cy(y) if y else -180)


class FireState(TypedDict):
    # the controller's step: 0 none, 1 FireTransition's ease, 2 AIZ1_FireRise, 3 the art wait after bg y $190,
    # 4 AIZ2BGE_FireRedraw, 5 WaitFire before its re-base, 6 after it, 7 released
    aiz_fire: int
    # the bg y in 16.16 (Camera_Y_pos_BG_copy)
    aiz_fire_y: int
    # the rise speed (Events_bg+$02)
    aiz_fire_speed: int
    # the wavy flame counter (_unkEE8E)
    aiz_fire_ctr: int
    # the step's ticks
    aiz_fire_ticks: int
    # the encounter's music timer from the fire's start
    aiz_fire_music: int
    # the planner's bg mode (world.py compile_background): 0 normal, 2 act 1's flames' real rows, 3 the plane's history
    aiz_fire_mode: int


# the opening's interface w/ the story (Obj_AIZPlaneIntro, CutsceneKnux_AIZ1 & the emeralds)
class OpeningInterface(TypedDict):
    # 1 while the opening runs
    aiz_opening: int
    # its tick
    aiz_opening_t: int
    # sub_67A08's pushed x (the game's)
    aiz_sonic_x: int
    # the story sets it at loc_67712
    aiz_knockout: int
    # the story sets it at loc_61F22
    aiz_release: int


class OpeningState(TypedDict):
    # the tape preset that skips the opening, consumed by the next act 1 load
    aiz_opening_skip: int
    # Events_fg_1
    aiz_fg1: int
    # the plane's push speed ($40(a0))
    aiz_carry_speed: int
    # 1 while the intro art is live, 2 from camera $1400's art queue
    aiz_intro: int
    # the ticks since that queue
    aiz_intro_ticks: int
    # 1 while AIZ1BGE_Intro deforms the background
    aiz_intro_bg: int
    # the palette clock's lag behind stage_ticks (INTRO_PAL_SHIFT, NORMAL_PAL_SHIFT)
    aiz_pal_shift: int


# act 2's end interface w/ the objects: the game writes the ship's & the end's script, the objects the rest
class EndInterface(TypedDict):
    # the ship's flag
    aiz_ship: int
    # its tick, counted from the ship's start
    aiz_ship_t: int
    # its camera: _unkEE98 in px & _unkEE9C
    aiz_ship_x: int
    aiz_ship_y: int
    # the small boss's release
    aiz_ship_release: int
    # the end boss's lock & defeat
    aiz_boss_lock: int
    aiz_boss_defeat: int
    # _unkFAA8, which spawns the capsule
    aiz_boss_capsule: int
    # the results' end (resultsDone)
    aiz_results_done: int
    # knuckles' button (_unkFAA9)
    aiz_button: int
    # sonic's scripted end: 1 the walk, 2 stopped & looking up, 3 the button's release, 4 the fall's StartNewLevel
    aiz_end: int


class EndState(TypedDict):
    # Events_fg_5, the resize's bg event request
    aiz_bg_request: int
    # Events_fg_4, its screen event request
    aiz_ship_request: int
    # Events_routine_fg: 0 normal, 4 ship refresh, 8 ship draw, 12 end refresh, 16 end
    aiz_events_fg: int
    # its redraw's ticks
    aiz_events_ticks: int
    # Events_bg+$16
    aiz_bg_shift: int
    # _unkEEA2
    aiz_ship_origin: int
    # the band (Events_bg+$04) & its drawn ship camera
    aiz_band: int
    aiz_ship_draw_x: int
    aiz_ship_draw_y: int
    # Obj_6E6E's shake ticks
    aiz_shake_ticks: int
    # the end boss's ticks from its lock
    aiz_lock_t: int


# the fire & swap's scalars w/ their initial values
FIRE_STATE: FireState = {'aiz_fire': 0, 'aiz_fire_y': 0, 'aiz_fire_speed': 0, 'aiz_fire_ctr': 0, 'aiz_fire_ticks': 0,
                         'aiz_fire_music': 0, 'aiz_fire_mode': 0}
# Dynamic_resize_routine (act 1 from routine 2, the forced checkpoint's; act 2 Sonic's 0-6) & the ticks since act 1's
# flames art was queued
RESIZE_STATE = {'aiz_resize_routine': 2, 'aiz_resize_ticks': 0}
# the encounter's & fight's interface w/ boss.py, declared here & zeroed on a start or respawn (Level clears
# Boss_flag): the encounter sets the fire's request at loc_68646 (Events_fg_5) & records T0; AIZ2_SonicResize2 sets
# the fight's spawn at $F50; both bodies' inits set Boss_flag, which the swap & the fight's sign clear
INTERFACE = {FIRE_REQUEST: 0, FIGHT_SPAWN: 0, ENCOUNTER_T0: 0, BOSS_FLAG: 0}
# the ticks the tile animation has held (its clocks lag stage_ticks by it): AnimateTiles_AIZ1 & _AIZ2 return at once
# while Boss_flag is set, so each AniPLC script resumes where it stopped. LevelLoop runs them after Process_Sprites &
# ScreenEvents, so a tick counts by the flag after the objects & swap; a start or respawn zeroes it
TILE_STATE = {'aiz_tile_shift': 0}
# the opening's interface w/ the story, set on a start or respawn
OPENING_INTERFACE: OpeningInterface = {'aiz_opening': 0, 'aiz_opening_t': 0, 'aiz_sonic_x': 0, 'aiz_knockout': 0,
                                       'aiz_release': 0}
# the opening's own scalars
# detail: zones/angel-island/docs/NOTES.md#OPENING_STATE
OPENING_STATE: OpeningState = {'aiz_opening_skip': 0, 'aiz_fg1': 0, 'aiz_carry_speed': 0, 'aiz_intro': 0,
                               'aiz_intro_ticks': 0, 'aiz_intro_bg': 0, 'aiz_pal_shift': 0}
INTRO_PAL_SHIFT, NORMAL_PAL_SHIFT = 24, 2
# act 2's end interface w/ the objects, zeroed on a start or respawn so a death past post 697 replays the ship
A2E_INTERFACE: EndInterface = {'aiz_ship': 0, 'aiz_ship_t': 0, 'aiz_ship_x': 0, 'aiz_ship_y': 0, 'aiz_ship_release': 0,
                               'aiz_boss_lock': 0, 'aiz_boss_defeat': 0, 'aiz_boss_capsule': 0, 'aiz_results_done': 0,
                               'aiz_button': 0, 'aiz_end': 0}
# act 2's end, the game's own scalars
A2E_STATE: EndState = {'aiz_bg_request': 0, 'aiz_ship_request': 0, 'aiz_events_fg': 0, 'aiz_events_ticks': 0,
                       'aiz_bg_shift': 0, 'aiz_ship_origin': 0, 'aiz_band': 0, 'aiz_ship_draw_x': 0,
                       'aiz_ship_draw_y': 0, 'aiz_shake_ticks': 0, 'aiz_lock_t': 0}
# the loop threshold (Events_bg+$02, the engine's autoscroll loopAt): AIZ2BGE_Normal's $4440, then AIZ2SE_EndRefresh's
# $46C0
LOOP_AT = read_table('zones/angel-island/assets/tables/game.json', 'LOOP_AT', dict, 2)
# engine/world/shake.py's scalars, w/ Do_ShakeSound muted for good: AIZ2 never calls it
SHAKE_SCALARS = {id: 1 if id == 's3k_shake_mute' else 0 for id in SHAKE_STATE}


# ShakeScreen_Setup as engine/world/shake.py shake_tick runs it, w/o Do_ShakeSound's rumble (which would send a cue angel
# island has no sound for): a held continuous shake reads ScreenShakeArray2 at the stage clock & a timed one
# ScreenShakeArray at its count, which counts down; 0 once sonic is dying
def _shake_tick():
    timed = when(V.s3k_shake_timed > 0, [
        V.s3k_shake_timed.change(-1), V.s3k_shake_offset.set(L.s3k_shake_array[V.s3k_shake_timed + 1]),
    ], else_=[V.s3k_shake_offset.set(0)])
    return when(V.s3k_dead > 0, [V.s3k_shake_offset.set(0), V.s3k_shake_hold.set(0)], else_=[
        when(V.s3k_shake_hold > 0, [
            V.s3k_shake_offset.set(L.s3k_shake_array2[V.stage_ticks % 64 + 1]), V.s3k_shake_hold.set(0),
        ], else_=[timed]),
    ])


FIRE_Y, FIRE_TARGET, FIRE_KOS, FIRE_REDRAW = 0x20 * 65536, 0x68 * 65536, 76, 8
# the music's return, in ticks from the fire's start
FIRE_MUSIC = 289
# the camera's px a tick toward the map's edge after the swap: the flames cover the screen for 26 ticks after it & the
# view starts up to 256 px out
SWAP_EASE = 12


def _fire_step(n):
    return V.aiz_fire.set(add(n, 0))


def _fire_alive():
    return V.s3k_dead.eq(0)


def _fire_in(lo, hi):
    return ~(V.aiz_fire < lo) & ~(V.aiz_fire > hi)


def _fire_row():
    return floor(V.aiz_fire_y / 65536)


def _routine(n):
    return V.aiz_resize_routine.set(add(n, 0))


def _routine_is(n):
    return V.aiz_resize_routine.eq(n)


# AIZ1_Resize, after the camera's clamp as Do_ResizeEvents follows DeformBgLayer; each tick runs the routine
# Dynamic_resize_routine picks (loc_1C46E, loc_1C4D0, then word_1C60A's Resize_MaxYFromX & loc_1C5C6 / loc_1C602)
# detail: zones/angel-island/docs/NOTES.md#_resize1
def _max_y_from_x():
    # js reduceRight: each entry's test wraps the entries after it, the last falling back to $2E0
    rest = [_max_y(0x2e0)]
    for x, y in reversed(read_table('zones/angel-island/assets/tables/game.json', 'MAX_Y_FROM_X', list, 5)):
        rest = [when(~(_native_left() > x), [_max_y(y)], else_=rest)]
    return rest


# * one list both routines spread, as the js shares it
MAX_Y_FROM_X = _max_y_from_x()
FORCED_CHECKPOINT_TAKEN = [
    V.s3k_star_post_hit.set(1), V.checkpoint_x.set(FORCED_CHECKPOINT['x']), V.checkpoint_y.set(FORCED_CHECKPOINT['y']),
    V.s3k_checkpoint_timer.set(0),
]


def _resize1(live=False):
    # loc_1C4C4's Tails_CPU_routine 2: the opening's parked sidekick flies in once the camera reaches $1308
    handover = [when(V.s3k_sidekick.eq(SIDEKICK['parked']), [
        V.s3k_sidekick.set(SIDEKICK['fly_in']), V.s3k_cpu_routine.set(CATCH_UP),
    ])] if live else []
    routine8 = when(_routine_is(8), [
        V.s3k_cam_min_x.set(V.camera_native_x), V.aiz_resize_ticks.change(1),
        when(V.aiz_resize_ticks.eq(7) & V.aiz_world_state.eq(6), [_world_state(7)]),
    ])
    routine6 = when(_routine_is(6), [
        *MAX_Y_FROM_X, V.s3k_cam_min_x.set(V.camera_native_x),
        when(_camera_at(0x2e00), [_routine(8), V.aiz_resize_ticks.set(0)]),
    ], else_=[routine8])
    routine4 = when(_routine_is(4), [
        *MAX_Y_FROM_X, _min_y(0), when(V.aiz_intro.eq(0), [_world_state(1)]),
        when(_camera_at(0x2b00), [_world_state(5)]), when(_camera_at(0x2c00), [_min_y(0x2e0)]),
        when(_camera_at(0x2d80), [_world_state(6), V.s3k_cam_min_x.set(cx(0x2d80)), _routine(6)]),
    ], else_=[routine6])
    routine2 = when(_routine_is(2), [
        V.s3k_cam_min_x.set(ACT1_MIN_X), when(V.aiz_intro.eq(1), [_world_state(4)]),
        when(_camera_at(0x1400), [
            when(V.aiz_intro.eq(1), [V.aiz_intro.set(2), V.aiz_intro_ticks.set(0)]),
            when(V.s3k_star_post_hit.eq(0), FORCED_CHECKPOINT_TAKEN), _routine(4),
        ]),
    ], else_=[routine4])
    return [when(_routine_is(0), [
        when(_camera_at(0x1000), [
            _world_state(3), V.aiz_pal_shift.set(NORMAL_PAL_SHIFT), V.s3k_cam_min_x.set(V.camera_native_x),
            when(_camera_at(0x1308), [*handover, _routine(2)]),
        ]),
    ], else_=[routine2])]

# AIZ2_Resize for sonic: SonicResize1-3 (loc_1C660 into SonicResize1), then SonicResize4-7 from routine 8 (the
# bombership); act 2's art state outside the fire follows camera $1C0 & $3800 & the boss palettes
# detail: zones/angel-island/docs/NOTES.md#ACT2_STATE
ACT2_STATE = [
    _world_state(1), when(~_camera_at(0x1c0), [_world_state(3)]), when(_camera_at(0x3800), [_world_state(2)]),
    when(~(V.aiz_resize_routine < 10), [_world_state(5)]), when(V.aiz_ship_t > 0, [_world_state(6)]),
]


# the bombership art states' packed terrain starts this far left of AIZ2_SonicResize4's $3C00 (intake_world.py
# state_specs' bombership & battleship x ranges)
SHIP_ART = {'camera': 0x3c00, 'margin': 640}


# wide-view adaptation: routine 10 latches the bombership art for good (ACT2_STATE), whose terrain is only packed from
# SHIP_ART's edge, so its min x keeps the view's left edge on that edge; the source sets no left bound there
# detail: zones/angel-island/docs/NOTES.md#ACT2_STATE
def _resize_ship(half):
    ship_art = [V.s3k_cam_min_x.set(SHIP_ART['camera'] - SHIP_ART['margin'] + half), V.aiz_bg_request.set(1), _routine(10)]
    routine14 = when(_routine_is(14) & _camera_at(0x4160), [V.aiz_ship_request.set(1), _routine(16)])
    routine12 = when(_routine_is(12), [when(_camera_at(0x4000), [_max_y(0x15a), _routine(14)])], else_=[routine14])
    routine10 = when(_routine_is(10), [when(_camera_at(0x3f00), [_min_y(0x15a), _routine(12)])], else_=[routine12])
    return when(_routine_is(8), [when(_camera_at(SHIP_ART['camera']), ship_art)], else_=[routine10])


def _resize2(half):
    routine6 = when(_routine_is(6), [when(_camera_at(0x1500), [_max_y(0x630), _routine(8)])], else_=[_resize_ship(half)])
    routine4 = when(_routine_is(4), [
        _max_y(0x590), when(_camera_at(0xed0), [_max_y(0x2b8)]),
        when(_camera_at(0xf50), [V.s3k_cam_min_x.set(cx(0xf50)), V[FIGHT_SPAWN].set(1), _routine(6)]),
    ], else_=[routine6])
    return [
        when(_routine_is(0), [_routine(2)]),
        when(_routine_is(2), [
            when(_camera_at(0x2e0), [
                _max_y(0x590), _routine(4),
                when(V.s3k_act_shown.eq(2), [V.s3k_cam_min_x.set(cx(0xf50)), _routine(6)]),
            ]),
        ], else_=[routine4]),
        when(~_fire_in(1, 6), ACT2_STATE),
    ]

# the fire (AIZ1_AIZ2_Transition to AIZ2BGE_WaitFire; Lockon S3 AIZ1_FireRise & AIZTrans_WavyFlame) after the
# resize; the transition turns line 4 colours 1-6 to flames & sets bg y $20.0000
# detail: zones/angel-island/docs/NOTES.md#FIRE_START
FIRE_START = [
    V[FIRE_REQUEST].set(0), _fire_step(1), V.aiz_fire_y.set(FIRE_Y), V.aiz_fire_speed.set(0), V.aiz_fire_ctr.set(0),
    V.aiz_fire_ticks.set(0), V.aiz_fire_music.set(0), V.aiz_fire_mode.set(2), _world_state(8),
]


# AIZ1BGE_Finish's tail after the engine's act swap (s3k_act_swap): Dynamic_resize_routine 0, min x = max x $10,
# min y 0 & max y $260. the view's camera keeps where the shift put it, then eases to the map's edge (_fire_tick),
# as the source's $10 lock puts the 640 px view past it
def _act_swap(c=None):
    return [_routine(0), V.s3k_cam_min_x.set(V.camera_x), V.s3k_cam_max_x.set(V.camera_x), _max_y(0x260), _min_y(0)]


def _fire_tick(c):
    half = c['half']
    # FireTransition's ease: 1/32 of the gap to the target a tick until a step falls under $1400, when the rise takes
    # over
    ease = when(V.aiz_fire.eq(1) & _fire_alive(), [
        V.aiz_fire_ticks.set(floor((FIRE_TARGET - V.aiz_fire_y) / 32)), V.aiz_fire_y.change(V.aiz_fire_ticks),
        when(V.aiz_fire_ticks < 0x1400, [_fire_step(2)]),
    ])
    # AIZ1_FireRise: the speed gains $280 a tick to $A000 & bg y gains it x 16
    rise = when(~(V.aiz_fire < 2) & _fire_alive(), [
        V.aiz_fire_speed.change(0x280), when(V.aiz_fire_speed > 0xa000, [V.aiz_fire_speed.set(0xa000)]),
        V.aiz_fire_y.change(V.aiz_fire_speed * 16),
    ])
    # bg y $190: act 2's art queues & the plane stops redrawing, so its 256 px wrap shows the flames' history
    redraw = when(V.aiz_fire.eq(4), [
        V.aiz_fire_ticks.change(1), when(~(V.aiz_fire_ticks < FIRE_REDRAW), [_fire_step(5)]),
    ])
    art_wait = when(V.aiz_fire.eq(3), [
        V.aiz_fire_ticks.change(1),
        when(~(V.aiz_fire_ticks < FIRE_KOS), [
            call('s3k_act_swap'), V[BOSS_FLAG].set(0), _fire_step(4), V.aiz_fire_ticks.set(0), _world_state(4),
        ]),
    ], else_=[redraw])
    history = when(V.aiz_fire.eq(2), [
        when(~(_fire_row() < 0x190), [_fire_step(3), V.aiz_fire_ticks.set(0), V.aiz_fire_mode.set(3)]),
    ], else_=[art_wait])
    # WaitFire's re-base: the first bg y w/ (y & $7F) in [$20,$30) moves to $180 + (y & $7F), the same phase in the
    # plane, & Draw_TileRow writes act 2's x $200 rows from y $280 down; at $310 the fire lets go
    rebase = when(V.aiz_fire.eq(5), [
        V.aiz_fire_ticks.set(_fire_row() % 0x80),
        when(~(V.aiz_fire_ticks < 0x20) & (V.aiz_fire_ticks < 0x30), [
            V.aiz_fire_y.change((V.aiz_fire_ticks + 0x180 - _fire_row()) * 65536), _fire_step(6),
        ]),
    ])
    # the release: Camera_max_X_pos $6000, line 4 back to Pal_AIZFire's & AIZ2_Deform's background
    release = when(V.aiz_fire.eq(6) & ~(_fire_row() < 0x310), [
        _fire_step(7), V.s3k_cam_max_x.set(V.s3k_width_px - half), V.aiz_fire_mode.set(0), *ACT2_STATE,
    ])
    return [
        when(V.aiz_fire.eq(0) & (V[FIRE_REQUEST] > 0), for_act(c['acts'], 1, FIRE_START, [V[FIRE_REQUEST].set(0)])),
        when(_fire_in(1, 6), [
            ease, rise,
            when(_fire_alive(), [V.aiz_fire_ctr.change(6)]),
            # loc_686A2: the encounter's $120 wait from the fire's start ends in Restore_LevelMusic, the act 1 track
            # while the shown act is 1 (the swap unloads the encounter, so the zone keeps its timer)
            when(V.aiz_fire_music.eq(FIRE_MUSIC), [V.s3k_music_override.set(''), broadcast('music_start')]),
            V.aiz_fire_music.change(1),
            history, rebase, release,
        ]),
        # the swap's camera eases from the shifted view to the map's left edge (the source's $10 lock is for 320 px).
        # the drawn camera goes w/ the bound: camera_limits alone would chase it 2 px a tick, leaving the off-map
        # margin on screen ~1.4 s after the flames clear
        when(_fire_in(4, 7) & (V.s3k_cam_min_x < half), [
            V.s3k_cam_min_x.change(SWAP_EASE), when(V.s3k_cam_min_x > half, [V.s3k_cam_min_x.set(half)]),
            when(V.aiz_fire < 7, [V.s3k_cam_max_x.set(V.s3k_cam_min_x)]),
            when(V.camera_x < V.s3k_cam_min_x, [V.camera_x.set(V.s3k_cam_min_x)]),
        ]),
    ]


# the background's x $1000 & $200 plane & its history (world.py compile_background): the act 1 flames' rows until bg y
# $190, then the history table, read at its 128 px phase while every visible row is history (any 128 px period of the
# solid flame chunk), & at bg y itself once the re-base has put act 2's rows below $280
FIRE_SYNC = [
    V.aiz_world_bg_mode.set(V.aiz_fire_mode), V.aiz_world_fire_x.set(V.aiz_fire_ctr),
    V.aiz_world_fire_y.set(_fire_row()),
    when(V.aiz_fire_mode.eq(3) & (V.aiz_fire < 6), [V.aiz_world_fire_y.set(0x80 + _fire_row() % 0x80)]),
]
# AIZ1BGE_Intro's background (mode 1, AIZ1_IntroDeform) until the $1400 switch, its x source Events_fg_1 while that is
# negative, then the native camera left (Camera_X_pos_copy)
INTRO_SYNC = [when(V.aiz_intro_bg, [
    V.aiz_world_bg_mode.set(1), when(V.aiz_fg1 < 0, [V.aiz_world_bg_source.set(V.aiz_fg1)]),
])]

# the opening: the story's rows run Obj_AIZPlaneIntro,
# CutsceneKnux_AIZ1, the rock & emeralds; the game holds the hidden player & runs Obj_Song_Fade_Transition (sub_65DD6)
# & Obj_Song_Fade_ToLevelMusic (loc_61EEC) on aiz_opening_t: each a fade, then its track 91 / 121 ticks on
OPENING_MUSIC = read_table('zones/angel-island/assets/tables/game.json', 'OPENING_MUSIC', dict, 2)
OPENING_END = OPENING_MUSIC['level'][1]


def _opening_t():
    return V.aiz_opening_t


OPENING_TICK = when(_opening_t() > 0, [
    when(_opening_t().eq(OPENING_MUSIC['knuckles'][0]), MUSIC_FADE()),
    when(_opening_t().eq(OPENING_MUSIC['knuckles'][1]), [V.s3k_music_override.set('knuckles')]),
    when(_opening_t().eq(OPENING_MUSIC['level'][0]), MUSIC_FADE()),
    when(_opening_t().eq(OPENING_MUSIC['level'][1]), [V.s3k_music_override.set('')]),
    when(~(_opening_t() > OPENING_END), [V.aiz_opening_t.change(1)]),
])
# Obj_AIZPlaneIntro's loc_674AC: Events_fg_1 & the push speed, w/ the object's first run, in the level's init frame,
# already added; the real Player_1 waits hidden under object_control $53, held 8 px lower than the source's centre for
# the engine's shorter radius, so the knockback's arc lands where & when the source's does
OPENING_CARRY = read_table('zones/angel-island/assets/tables/game.json', 'OPENING_CARRY', dict, 4)
# the push speed's changes by tick: Swing_Setup1 at r4's end, loc_6764E at r10's end & loc_67692 at r12's end, each
# before that tick's push
CARRY_SPEEDS = read_table('zones/angel-island/assets/tables/game.json', 'CARRY_SPEEDS', list, 3)


# a fresh act 1 start (Last_star_post_hit 0): Obj_AIZPlaneIntro's init w/ the held player, no hud
# (Level_started_flag 0) & the intro art, palette & background, AIZ1_Resize from routine 0 & the level's own min x
def _opening_start(c):
    return [
        V.aiz_opening.set(1), V.aiz_opening_t.set(1), V.aiz_sonic_x.set(OPENING_CARRY['x']),
        V.aiz_fg1.set(OPENING_CARRY['fg1']), V.aiz_carry_speed.set(OPENING_CARRY['speed']),
        V.s3k_player_hold.set(1), V.s3k_level_started.set(0), V.player_x.set(OPENING_CARRY['x']),
        V.player_y.set(OPENING_CARRY['y']),
        V.aiz_intro.set(1), V.aiz_intro_bg.set(1), V.aiz_pal_shift.set(INTRO_PAL_SHIFT), V.s3k_cam_min_x.set(c['half']),
        _routine(0), _world_state(2),
    ]


# after the player's tick, as Obj_AIZPlaneIntro (slot 2) runs after Player_1 (slot 1): sub_67A08's push,
# loc_67712's knockout (aiz_knockout) & loc_61F22's release (aiz_release: the hud, timer & Obj_TitleCard)
# detail: zones/angel-island/docs/NOTES.md#OPENING_TAIL
RELEASE_CARD = 11
OPENING_TAIL = when(V.s3k_player_hold, [
    *(when(_opening_t().eq(tick), [V.aiz_carry_speed.set(speed)]) for tick, speed in CARRY_SPEEDS),
    when(V.aiz_fg1 < 0, [V.aiz_fg1.change(V.aiz_carry_speed)], else_=[V.aiz_sonic_x.change(V.aiz_carry_speed)]),
    V.player_x.set(V.aiz_sonic_x), V.player_y.set(OPENING_CARRY['y']),
    when(V.aiz_knockout, [*knockback(vx=-2, vy=4), V.s3k_ctrl_locked.set(1)]),
], else_=[
    when(V.aiz_opening & V.aiz_release, [
        V.aiz_opening.set(0), V.s3k_ctrl_locked.set(0), V.s3k_level_started.set(0x91), V.s3k_hud_timer.set(0x80),
        V.s3k_timer_ticks.set(0), V.s3k_card_at.set(V.stage_ticks + RELEASE_CARD),
    ]),
])
# Player_1's slot after loc_67712 (the knockout tick's routine 4 on the held player): he leaves the hold before his
# tick, so the hurt arc's first step & first drawn frame come a tick after the knockout, as the source's do
OPENING_CAPTURE = when((V.s3k_player_hold > 0) & V.hurt_active, [V.s3k_player_hold.set(0), V.obj_controlled.set(0)])
# loc_1C4D0's art at camera $1400 (Queue_Kos & Queue_Kos_Module) & Events_fg_5: AIZ1BGE_Intro switches to AIZ1_Deform
# once the Kos queue empties & the modules finish later, when the world draws the main art; between them the intro
# art shows on the main palette under the normal bg (intro-main-palette's a1-normal table)
INTRO_BG_SWITCH, INTRO_ART_DONE = 17, 38
# wide-view adaptation: the intro art matches the main art's jungle chunks only left of $1600 (map column 44), which
# S3K's 320 px screen never reaches before the art lands; the view's right edge (w/ the shake's 2 px) can near the
# $1400 queue, so the main art & its bg land on that tick
INTRO_ART_EDGE = 0x1600


def _intro_tick(c):
    return [
        when(V.aiz_intro.eq(2), [
            V.aiz_intro_ticks.change(1),
            when(V.aiz_intro_ticks.eq(INTRO_BG_SWITCH), [V.aiz_intro_bg.set(0)]),
            when(V.aiz_intro_ticks.eq(INTRO_ART_DONE), [V.aiz_intro.set(0), _world_state(1)]),
        ]),
        when((V.aiz_intro > 0) & ~(V.camera_x + (c['half'] + 2) < INTRO_ART_EDGE), [
            V.aiz_intro.set(0), V.aiz_intro_bg.set(0), _world_state(1),
        ]),
    ]

# the water latch's hook (engine/world/water.py on_latch; DynamicWaterHeight_AIZ2's loc_6E28): Screen_shake_flag -1 for
# Obj_6E6E's 180 ticks & the drained chunk column's rows to the empty chunk 0 in the collision & world layouts; the
# trigger walls delete themselves (traversal_b). each cell is its 1-based index & old chunk
LATCH_SHAKE = 180


def _latch_cells(layout):
    width = layout['widthChunks']
    return [{'index': row * width + 0x4e + 1, 'chunk': layout['layout'][row * width + 0x4e]} for row in read_table('zones/angel-island/assets/tables/game.json', 'LATCH_ROWS', list, 4)]


def _write_cells(cells, chunk):
    return [[L[act_names(2)['layout']].replace(cell['index'], chunk(cell)),
             L[foreground_layout(2)].replace(cell['index'], chunk(cell))] for cell in cells]


def _on_latch(cells):
    def on_latch(shake):
        return [when(shake, [V.aiz_shake_ticks.set(LATCH_SHAKE)]), _write_cells(cells, lambda cell: 0)]

    return on_latch


# AIZ2BGE_Normal on Events_fg_5: Events_bg+$16 is $A8, or -$198 w/ the camera at or past y $400 (the lower route), and
# the background's y adds it from now on (world.py normal2); the loop threshold is $4440
BG_EVENT = when(V.aiz_bg_request, [
    V.aiz_bg_request.set(0), V.aiz_bg_shift.set(0xa8),
    when(~(0 - V.camera_native_y - 0x70 < 0x400), [V.aiz_bg_shift.set(-0x198)]),
    V.aiz_loop_at.set(LOOP_AT['first']),
])
# ShakeScreen_Setup (AIZ2BGE_Normal & ShipMove, after the camera): Obj_6E6E holds the continuous shake each tick of its
# timer & a landed bomb's 16 tick shake counts down (the objects set s3k_shake_timed), w/o a sound
SHAKE = [when(V.aiz_shake_ticks > 0, [V.s3k_shake_hold.set(1), V.aiz_shake_ticks.change(-1)]), _shake_tick()]
# the ship camera (Obj_AIZBattleshipMain): _unkEE98 falls by a fixed step a tick, _unkEE9C bobs then rises
# off _unkEEA2, and once _unkEE98 is under its end the battleship turns into the small boss
# detail: zones/angel-island/docs/NOTES.md#SHIP
SHIP = read_table('zones/angel-island/assets/tables/game.json', 'SHIP', dict, 5)
SHIP_CONVERT = int((SHIP['start'] - SHIP['end']) // SHIP['step']) + 1
if SHIP_CONVERT != 1574:
    raise ValueError('Angel Island ship conversion tick moved')


def _ship_word():
    return floor(V.aiz_ship_x)


# a tick of the ship's camera after the screen events: the band draws this tick's, then the tick & the camera step to
# the next tick's, which its objects read (aiz_ship_t & _unkEE98/_unkEE9C); the tick counts on after
# the release
def _ship_step():
    rising = V.aiz_ship_y.set(V.aiz_ship_origin + floor((SHIP['bob'] - _ship_word()) * 1.1))
    bobbing = V.aiz_ship_y.set(V.aiz_ship_origin + L.aiz_ship_bob[floor(_ship_word() / 4) % 16 + 1])
    return when(V.aiz_ship | (V.aiz_ship_t > 0), [
        V.aiz_ship_draw_x.set(_ship_word()), V.aiz_ship_draw_y.set(V.aiz_ship_y), V.aiz_ship_t.change(1),
        when(~(V.aiz_ship_t > SHIP_CONVERT), [
            V.aiz_ship_x.set(SHIP['start'] - V.aiz_ship_t * SHIP['step']),
            when(V.aiz_ship_t < SHIP_CONVERT, [when(_ship_word() < SHIP['bob'], [rising], else_=[bobbing])]),
        ]),
    ])


SHIP_STEP = _ship_step()


# AIZ2_ScreenEvent's ship (Events_routine_fg): AIZ2SE_Normal on Events_fg_4,
# AIZ2SE_ShipRefresh's redraw, the ship's start, AIZ2SE_ShipDraw's band & AIZ2SE_EndRefresh
# detail: zones/angel-island/docs/NOTES.md#SHIP_EVENTS
def _events_fg(n):
    return V.aiz_events_fg.set(add(n, 0))


def _refreshed():
    return V.aiz_events_ticks.eq(2)


SHIP_START = [
    V.aiz_ship_origin.set(floor((_native_top() + SHIP['y']) / 16) * 16),
    V.aiz_ship.set(1), V.aiz_ship_t.set(0), V.aiz_ship_x.set(SHIP['start']), V.aiz_ship_y.set(V.aiz_ship_origin),
    V.aiz_band.set(1), V.s3k_water_off.set(1),
]
SHIP_EVENTS = [
    when(V.aiz_events_fg.eq(0) & V.aiz_ship_request, [
        V.aiz_ship_request.set(0), V.s3k_autoscroll.set(1), _events_fg(4), V.aiz_events_ticks.set(0),
    ]),
    when(V.aiz_events_fg.eq(4), [
        when(_refreshed(), [*SHIP_START, _events_fg(8)], else_=[V.aiz_events_ticks.change(1)]),
    ]),
    when(V.aiz_events_fg.eq(8) & V.aiz_ship_t.eq(SHIP_CONVERT), [_events_fg(12), V.aiz_events_ticks.set(0)]),
    when(V.aiz_events_fg.eq(12), [
        when(_refreshed(), [V.aiz_loop_at.set(LOOP_AT['end']), V.aiz_band.set(0), _events_fg(16),
                            call('aiz_ship_window_right')],
             else_=[V.aiz_events_ticks.change(1)]),
    ]),
    # a loop at $46C0 leaves the window's columns on the plane left of $4600 (_ship_window)
    when((V.s3k_repeat_offset > 0) & V.aiz_loop_at.eq(LOOP_AT['end']), [call('aiz_ship_window_left')]),
    SHIP_STEP,
]
# act 2's events after the resize, as AIZ2_ScreenEvent & AIZ2_BackgroundEvent follow Do_ResizeEvents
EVENTS_TICK = [BG_EVENT, SHIP_EVENTS, SHAKE]

# the end boss's lock (Obj_AIZEndBossWait, aiz_boss_lock), before the camera's tick: min x = max x, cmd_FadeOut &
# Boss_flag, then mus_EndBoss (Obj_AIZEndBossMusic; audio.py), then loc_69456 slides the arena to its last bounds;
# aiz_lock_t counts from it
LOCK = read_table('zones/angel-island/assets/tables/game.json', 'LOCK', dict, 5)
BOSS_LOCK = when(V.aiz_boss_lock, [
    when(V.aiz_lock_t.eq(0), [
        V.s3k_cam_min_x.set(cx(LOCK['x'])), V.s3k_cam_max_x.set(cx(LOCK['x'])), V.obj_boss_started.set(1),
        broadcast('boss_music_fade'), call('aiz_ship_layout_left'),
    ]),
    when(V.aiz_lock_t.eq(LOCK['music']), [broadcast('boss_music_start')]),
    when(~(V.aiz_lock_t < LOCK['slide']) & (V.aiz_lock_t < LOCK['slide'] + LOCK['slideTicks']), [
        when(~(V.s3k_cam_min_x > cx(LOCK['minX'] - 2)), [V.s3k_cam_min_x.change(2)]), V.s3k_cam_max_x.change(2),
    ]),
    V.aiz_lock_t.change(1),
])

# the follow from the small boss's release to the end boss's lock: with Scroll_lock clear MoveCameraX keeps sonic on
# the native screen's $A0, which no lead reaches, so
# the camera sits on him w/o the engine's lead until the lock pins it (min = max); a dying sonic's camera stays put
RELEASE_FOLLOW = when(V.aiz_ship_release & (~V.aiz_boss_lock & V.s3k_dead.eq(0)), [
    V.camera_lead.set(0), V.camera_x.set(V.player_x), call('camera_limits'),
])

# the end after the capsule's results (loc_694D4 to loc_695A8): the walk's max x,
# loc_69546's stop for knuckles, the button's max y & the y of loc_695A8's StartNewLevel
# detail: zones/angel-island/docs/NOTES.md#END
END = read_table('zones/angel-island/assets/tables/game.json', 'END', dict, 4)
RESULTS_END = [
    V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), V.aiz_results_done.set(1), V.aiz_end.set(1),
    V.s3k_ctrl_locked.set(1), V.s3k_inc_end_x.set(cx(END['maxX'])), V.s3k_music_override.set(''),
    broadcast('music_start'),
]
END_TAIL = [
    when(V.aiz_end.eq(1) & ~(V.player_x < END['stop']), [
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.aiz_end.set(2),
    ]),
    when(V.aiz_button & (V.aiz_end < 3), [V.aiz_end.set(3), V.s3k_ctrl_locked.set(0), V.s3k_inc_end_y.set(cy(END['maxY']))]),
    when(V.aiz_end.eq(3) & ~(V.player_y > -(END['fall'] + 8)), [V.aiz_end.set(4), call('s3k_start_new_level')]),
]


# act 1's Player_LevelBound: max x is the view's map edge until the encounter's lock (LevelSizes' AIZ1 $6000), and on a
# view wider than 688 px that edge + $88 holds sonic short of the encounter's trigger at $2FB0 (840 wide: x 12132), so
# there his right bound while max x is that edge is the one the lock then sets, cx($2F10) + $88
def _act1_bound(c):
    bound = level_bound(bound_left(), bound_right())
    if ACT1_WIDTH - c['half'] + 0x88 >= TRIGGER_X:
        return bound
    return [when(V.s3k_cam_max_x.eq(V.s3k_width_px - c['half']), level_bound(bound_left(), cx(LOCK_X) + 0x88), else_=bound)]


# Player_LevelBound (Camera_min_X + $10 to Camera_max_X + $128) in act 1 every tick but the plane's hold, off the
# bounds the resize writes, so the release's $1308 min x holds him; on the fire's locked act 2 screen (x $20 to $138
# while the view eases) & from act 2's $F50 min x on; then act 2's release, lock & end
# * act 2 before $F50 keeps the act's own bounds, the view's map edge (half), which would hold sonic half - $90 in from
# the left edge rather than $10, so it goes unbounded there
def _play_tail(c):
    act1 = [OPENING_TAIL, when(~V.s3k_player_hold, _act1_bound(c))]
    act2 = [
        when(_fire_in(4, 6), level_bound(0x20, 0x138)),
        when(~(V.aiz_resize_routine < 6) & ~_fire_in(4, 6), level_bound(bound_left(), bound_right())),
        # Obj_AIZ2BossSmall's release (aiz_ship_release at x $240): Scroll_lock & Special_events_routine clear &
        # Camera_max_X_pos $6000 before the camera's tick; the columns right of the ship window turn back to the
        # arena's (_ship_window), off screen since the 640 px view's right edge is ~20 px short of $4800
        when(V.aiz_ship & V.aiz_ship_release, [V.aiz_ship.set(0), V.s3k_autoscroll.set(0), V.s3k_cam_max_x.set(cx(0x6000)),
                                               call('aiz_ship_layout_right')]),
        BOSS_LOCK, END_TAIL,
    ]
    return for_act(c['acts'], 1, act1, act2)


# a start or respawn reloads the act (Get_LevelSizeStart), so the bounds, fire, interfaces, opening & resize start
# over from the re-centred, re-clamped camera; act 1 plays the opening from routine 0 until the forced checkpoint is
# taken, then starts from routine 2, and the respawn's music_start runs after this tick w/o a fade
OPENING_RESET = [*OPENING_INTERFACE, *(id for id in OPENING_STATE if id != 'aiz_opening_skip')]


# the sidekick's act 1 start or respawn (a characters build's): loc_13A10's sub_13ECA parks the opening's tails off
# the map w/ routine $A (the plane draws him), while Tails_CPU_star_post_flag's start past the forced checkpoint
# (loc_13AF4) runs the cpu at once, whatever he did before
def _opening_sidekick(c, value):
    return [when(V.s3k_sidekick > 0, [V.s3k_sidekick.set(value)])] if characters_live(c['view']) else []


def _camera_reset(c):
    half = c['half']
    zeroed = [id for table in (FIRE_STATE, INTERFACE, TILE_STATE, A2E_INTERFACE, A2E_STATE) for id in table]
    act1 = [
        V.s3k_cam_max_x.set(V.s3k_width_px - half),
        # a start past the forced checkpoint shows act 1's card, as Level's Obj_TitleCard does on every start but the
        # opening's
        when(V.s3k_star_post_hit.eq(0), [*_opening_start(c), *_opening_sidekick(c, SIDEKICK['parked'])], else_=[
            V.s3k_cam_min_x.set(ACT1_MIN_X), _routine(2), _world_state(1), V.s3k_card_at.set(V.stage_ticks),
            *_opening_sidekick(c, SIDEKICK['cpu']),
        ]),
        V.camera_x.set(V.player_x), native_reset(), call('camera_limits'),
    ]
    # the reload's top bound is LevelSizes' 0 again (AIZ2_SonicResize5's $15A is a later camera's), so the view
    # re-centres under it: the engine's own centring ran before this, still under the old bound
    act2 = [
        *_act2_sizes(c), _min_y(0), V.camera_x.set(V.player_x),
        V.camera_y.set(V.player_y + c['view']['cameraGroundOffset']), native_reset(), call('camera_limits'),
        V.s3k_camera_follow_y.set(V.camera_y), _routine(0), _world_state(1),
        # the reload's Water_speed is 1 again, whatever a retreat left (DynamicWaterHeight_AIZ2's 2)
        V.s3k_water_speed.set(1),
    ]
    return [
        *(V[id].set(0) for id in zeroed), V.aiz_loop_at.set(LOOP_AT['first']),
        *(V[id].set(0) for id in SHAKE_STATE if id != 's3k_shake_mute'), *(V[id].set(0) for id in OPENING_RESET),
        V.s3k_music_override.set(''), V.s3k_cam_ease.set(0), call('aiz_ship_layout_left'), call('aiz_ship_layout_right'),
        for_act(c['acts'], 1, act1, act2),
        call('aiz_resize'), call('aiz_resize'),
    ]


# LevelSizes' AIZ2 x bounds (0 & $4640; its max y $590 is the respawn's saved or the load's own)
def _act2_sizes(c):
    return [V.s3k_cam_min_x.set(c['half']), V.s3k_cam_max_x.set(cx(0x4640))]


# act 2's load copies its layout from the rom, so the column the water's latch cleared is whole again at every entry
# (the fire swap, a start, the other act's reload); a respawn keeps the latch & the cleared cells, an untouched layout
# its stored items
def _latch_restore(cells):
    if not cells:
        return []
    return [when(L[act_names(2)['layout']][cells[0]['index']].eq(0), _write_cells(cells, lambda cell: cell['chunk']))]


# LevelSizes' bottom bounds ($390 act 1, $590 act 2) & act 2's x bounds, w/ act 1's start past the forced checkpoint
def _load_extra(c, act, cells):
    return [*water_load(c, WATER, act), *_act_start(c, act), _max_y(0x390 if act == 1 else 0x590),
            *(_act2_sizes(c) + _latch_restore(cells) if act == 2 else [])]


def _stage_state(c=None):
    return {**WORLD_CONTROLS, **FIRE_STATE, **RESIZE_STATE, **INTERFACE, **TILE_STATE, **OPENING_INTERFACE,
            **OPENING_STATE, **A2E_INTERFACE, **A2E_STATE, 'aiz_loop_at': LOOP_AT['first'], **SHAKE_SCALARS}


# widescreen: the source's lock keeps its 320 px screen inside the 12416 px map, but past the hollow tree the bound is
# $4000 & the view is 640 px, so the camera stops where the view meets the map's end
def _camera_lock(c):
    half = c['half']
    return for_act(c['acts'], 1, [
        when(V.camera_x > V.s3k_width_px - half, [V.camera_x.set(V.s3k_width_px - half)]),
        when(V.camera_native_x > V.s3k_width_px - half, [V.camera_native_x.set(V.s3k_width_px - half)]),
    ])


# the opening's steps & the intro art's switch come first, as the objects' do before the camera in s3k, & act 2's
# release follow before the resize reads the camera; act 2's events after the resize
def _camera_tick(c):
    return [
        for_act(c['acts'], 1, [call('aiz_opening_tick')], [RELEASE_FOLLOW]), call('aiz_resize'), call('aiz_fire_tick'),
        for_act(c['acts'], 2, [call('aiz_events')]), when(V[BOSS_FLAG], [V.aiz_tile_shift.change(1)]),
    ]


# the ship loop's view columns (world.py ship_loop_columns) in act 2's world fg layout, on one side of the window:
# each takes its window column's chunk or its own back where they differ; collision keeps its own, as under S3K's
# plane. a side writes together, so its first cell tells whether the put-back has anything to undo
def _ship_window(c, layout, side, window):
    if layout is None:
        return []
    width, first, grid = layout['widthChunks'], SHIP_WINDOW[0], L[foreground_layout(2)]
    cells = []
    for target, source in ship_loop_columns(c['half']):
        if (target < first) != (side == 'left'):
            continue
        for row in range(len(layout['layout']) // width):
            own, repeat = layout['layout'][row * width + target], layout['layout'][row * width + source]
            if own != repeat:
                cells.append((row * width + target + 1, own, repeat))
    if window:
        return [grid.replace(index, repeat) for index, own, repeat in cells]
    return [when(~grid[cells[0][0]].eq(cells[0][1]), [grid.replace(index, own) for index, own, repeat in cells])]


# the ship window's writes (_ship_window): its left side from the first loop at $46C0 to the end boss's lock, by then
# past the view, its right side from the band's end to the small boss's release; a start or respawn puts both back
def _game_procedures(c, layout):
    return [
        procedure('aiz_world_sync', [*_world_sync(c), *FIRE_SYNC, *INTRO_SYNC]),
        procedure('aiz_opening_tick', [OPENING_TICK, _intro_tick(c)]),
        procedure('aiz_resize', [for_act(c['acts'], 1, _resize1(characters_live(c['view'])), _resize2(c['half']))]),
        procedure('aiz_fire_tick', _fire_tick(c)), procedure('aiz_events', EVENTS_TICK),
        *(procedure('aiz_ship_' + kind + '_' + side, _ship_window(c, layout, side, kind == 'window'))
          for kind in ['window', 'layout'] for side in ['left', 'right']),
    ]


# Obj_EndSignControlDoSign clears Boss_flag as it drops the sign
def _transition_sign(c):
    return [
        when(V.s3k_transition_state.eq(1) & V.s3k_transition_ticks.eq(SIGN_WAIT), [V[BOSS_FLAG].set(0)]),
        SIGN['game']['transitionSign'](c),
    ]


def _transition_tail(c=None):
    return when(V.s3k_transition_state.eq(3) & (V.s3k_transition_ticks > 120), [
        V.s3k_transition_state.set(0), V.s3k_transition_ticks.set(0), V.s3k_cam_ease.set(1),
    ])


# each field is called w/ engine/game.py's c = {view, acts, has, both, half, actData}; act 2's latch cells, the loop's
# row runs & its collision layout (the ship window's chunks) come from the compose (create_aiz_game)
def _zone_for(*, cells, loop_rows, layout):
    return {
        'renderOrder': RENDER_ORDER,
        'stageState': _stage_state,
        'waterState': lambda c: water_state(c, WATER),
        'waterTick': lambda c: water_tick(c, WATER, on_latch=_on_latch(cells)),
        'loadExtra': lambda c, act: _load_extra(c, act, cells),
        'cameraLock': _camera_lock,
        'cameraReset': _camera_reset,
        'cameraTick': _camera_tick,
        'sidekickMove': sidekick_move,
        'playTail': _play_tail,
        # a held player's capture (the engine sets obj_controlled for the hold before the player's tick)
        'capture': lambda c: for_act(c['acts'], 1, [OPENING_CAPTURE]),
        # the shake moves the drawn camera (AIZ2_ScreenEvent's Camera_Y_pos_copy) before the world reads it
        'viewShake': lambda c=None: [*view_shake(), call('aiz_world_sync')],
        'gameProcedures': lambda c: _game_procedures(c, layout),
        # the intro background's Events_fg_1 source & the ship band's camera blend w/ the camera at the display rate
        'blend': lambda c=None: {'scalars': ['aiz_fg1', 'aiz_ship_draw_x', 'aiz_ship_draw_y']},
        # the shown act (Apparent_act) stays 1 on act 2's map from the swap to the fight's results; a checkpoint keeps
        # its act, so a death before starpost 3 reloads green act 1; sonic dies $E0 under Camera_max_Y_pos
        'apparentAct': True, 'checkpointAct': True, 'killFromBound': True,
        # the opening's hidden player, Ctrl_1_locked, Level_started_flag & Update_HUD_timer, its ACT 1 card &
        # Last_star_post_hit
        'playerHold': True, 'controlLock': True, 'levelStarted': True, 'titleCard': True, 'starPostHit': True,
        'actSwap': _act_swap,
        # the fight's end sign (sign.py, one end_sign shared w/ boss.py): its act clear, sign drop & results end, which
        # on the shown act 1 ends in the relabel
        **SIGN['game'],
        'transitionSign': _transition_sign,
        # the capsule's results end in the walk to knuckles (the fall then clears the act)
        'resultsDone': lambda c, clear=None: SIGN['game']['resultsDone'](c, RESULTS_END),
        # the fight's results relabel act 2's map as act 2 (loc_2DD06), its in-level card runs 120 ticks &
        # Change_Act2Sizes then eases the bounds to LevelSizes' AIZ2 (max x $4640, max y $590; min x stays)
        'afterResultsStart': lambda c: [act_relabel(c, prefix='aiz', bottom=cy(0x590))] if c['both'] else [],
        'transitionTail': _transition_tail,
        'easeTargets': lambda c=None: {'maxX': cx(0x4640), 'minY': cy(0x590)},
        # act 2's end (engine/README.md's opt-ins): Water_flag cleared at the ship, AIZ2_DoShipLoop's 4 px a tick w/ its
        # $200 loop at Events_bg+$02 (the loop moves sonic & loopRows), and the gradual bounds & StartNewLevel after the
        # results
        'waterOff': True, 'gradualBounds': True, 'startNewLevel': True,
        'autoscroll': lambda c=None: {'speed': 4, 'period': 0x200, 'loopAt': lambda: V.aiz_loop_at, 'rows': loop_rows},
    }


# row_ranges: each act's obj_* row span (objects.py) & rows_fill fills the row lists; received: the messages other
# targets receive, so the clock sends only those; layout: act 2's collision ({layout, widthChunks}) & loop_rows the
# [first, last] runs of LOOP_KINDS; multi: the multi-zone opt-in, the fall entering the next held zone
# * mirrors engine/game.py create_game's flat keywords, which index.py's compose fills (noqa PLR0913)
def create_aiz_game(*, view, row_ranges, acts, rows_fill, loop_rows, received=None, layout=None,  # noqa: PLR0913
                    multi: MultiZone | None = None):
    cells = _latch_cells(layout) if 2 in acts else []
    zone = _zone_for(cells=cells, loop_rows=loop_rows, layout=layout if 2 in acts else None)
    return create_game(zone=zone, manifest=manifest, view=view, row_ranges=row_ranges, acts=acts, rows_fill=rows_fill,
                       received=received, multi=multi)
