# engine/game.py
# run a zone's acts: the modes & menus, camera, act clear & results, and the frame clock

from engine.core.tables import read_table
import math as pymath
import re
from collections.abc import Callable
from contextvars import ContextVar
from functools import reduce
from typing import NotRequired, TypedDict

from engine.core.campaign import HFR_OPTIONS, MULTI_MESSAGES, MULTI_SCALARS, ZONE_CARRIED, ZONE_STARTS
from engine.player import sidekick, super_forms
from engine.core.acts import act_names, act_shown, dispatch_act, for_act
from engine.core.maps import BY_ID, selectable_acts, zone_maps
from engine.world.air import AIR_FULL, create_air, wet_acts
from engine.core.animate import random_number
from engine.core.blocks import (DEFAULT_KEYS, L, V, add, and_, block, broadcast, call, erase, floor, forever, flag, go, held,
                           list_, named, or_, procedure, receive, repeat, stop, storage, when)
from engine.player.characters import MODE, P2, STORAGE_KEY, characters_live, game_part, stage_start
from engine.session.input import create_input
from engine.core.js_compat import js_string, js_truthy, keyed
from engine.presentation.menus import (KEY_ACTIONS, KEY_LAYOUTS, OPTION_ROWS, PAUSE_SLIDE_TICKS, VOLUME_DEFAULTS, VOLUME_STEPS,
                          option_live, title_rows_for)
from engine.player.physics import abs_, carried_tick, clamp, record_input
from engine.session.progress import CODE_LENGTH, create_progress, route_allowed
from engine.player.tails_carry import CARRYING

# the values the engine keeps in sonic's frame, per axis: his position & the last substep's, the camera, its followed y,
# the native camera & the homing target
FRAME_X = ['player_x', 'previous_x', 'camera_x', 'camera_native_x', 'target_x']
FRAME_Y = ['player_y', 'previous_y', 'camera_y', 's3k_camera_follow_y', 'camera_native_y', 'target_y']
# a characters build's frame also carries the sidekick's stored position (engine/player/characters.py P2), on for the length of
# create_game's build, whose fragments emit every shift_frame (the zones' act switches through engine/objects/end_sign.py)
SIDEKICK_FRAME_X = ['s3k_p2_player_x', 's3k_p2_previous_x']
SIDEKICK_FRAME_Y = ['s3k_p2_player_y', 's3k_p2_previous_y']
_SIDEKICK_FRAME = ContextVar('sidekick_frame', default=None)
# the sidekick's stored position the display-rate blend draws between ticks, behind its own s3k_sidekick test
SIDEKICK_BLEND = ['s3k_p2_player_x', 's3k_p2_player_y']


# the literal 0 (js dx === 0): a block or any other value is a move
def _is_zero(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool) and n == 0


# move sonic's frame by (dx, dy) in one tick, as a wrapping act's seam, an act switch (HCZ1BGE_DoTransition,
# MGZ1BGE_Transition), AIZ1BGE_Finish's fire & AIZ2_DoShipLoop move players & camera together; a literal 0 axis is
# left alone. object builders pass with_sidekick explicitly; objects & camera bounds are the caller's
def shift_frame(dx, dy, *, with_sidekick=None):
    with_sidekick = _SIDEKICK_FRAME.get() if with_sidekick is None else with_sidekick
    if with_sidekick is None:
        raise ValueError("shift_frame runs inside create_game's build, which knows whether the sidekick's frame moves")
    return _shift(dx, dy, with_sidekick)


# shift_frame's moves, w/ the sidekick's position or w/o it (a wrap carries each player across its seam on his own)
def _shift(dx, dy, with_sidekick):
    xs, ys = (FRAME_X + SIDEKICK_FRAME_X, FRAME_Y + SIDEKICK_FRAME_Y) if with_sidekick else (FRAME_X, FRAME_Y)
    return [
        [] if _is_zero(dx) else [V[id].change(dx) for id in xs],
        [] if _is_zero(dy) else [V[id].change(dy) for id in ys],
        sidekick.frame_shift(None if _is_zero(dx) else dx, None if _is_zero(dy) else dy) if with_sidekick else [],
    ]


# the live act's own camera bounds, edge by edge: its size less half the view; a set piece that took the camera sets
# them back before camera_reset
def act_bounds(half):
    return {
        'minX': V.s3k_cam_min_x.set(half),
        'maxX': V.s3k_cam_max_x.set(V.s3k_width_px - half),
        'minY': V.s3k_cam_min_y.set(180 - V.s3k_height_px),
        'maxY': V.s3k_cam_max_y.set(-180),
    }


# the native camera (camera_native_x & _y), Camera_X_pos & _Y_pos as a view centre w/o the drawn camera's lead, dead
# zone or look, which every source camera check reads. MoveCameraX keeps sonic in the screen's $90..$A0, MoveCameraY
# $60 over him on the ground & $40..$80 in the air. adaptation: w/o the $18 & 6 px caps or the spin dash's Pos_table lag
def native_follow(reverse=False):
    center = V.player_y - V.s3k_gravity * 0x10 if reverse else V.player_y - 0x10
    low = center - 0x20 if reverse else V.player_y - 0x30
    high = center + 0x20 if reverse else V.player_y + 0x10
    return [
        when(V.camera_native_x < V.player_x, [V.camera_native_x.set(V.player_x)]),
        when(V.camera_native_x > V.player_x + 0x10, [V.camera_native_x.set(V.player_x + 0x10)]),
        when(V.grounded, [V.camera_native_y.set(center)], else_=[
            when(V.camera_native_y < low, [V.camera_native_y.set(low)]),
            when(V.camera_native_y > high, [V.camera_native_y.set(high)]),
        ]),
    ]


def native_reset(reverse=False):
    offset = V.s3k_gravity * 0x10 if reverse else 0x10
    return [V.camera_native_x.set(V.player_x), V.camera_native_y.set(V.player_y - offset)]


# Player_LevelBound against the original 320 px screen inside this view: its left edge + $10 & + $128, from the camera
# bounds (the screen's centre sits on the view's); s3 tests the next x & zeroes the speed, so here the speed zeroes only
# when moving outward
def bound_left():
    return V.s3k_cam_min_x - 0x90


def bound_right():
    return V.s3k_cam_max_x + 0x88


def level_bound(left, right):
    return [
        when(V.player_x < left, [V.player_x.set(left), when(V.vx < 0, [V.vx.set(0), V.ground_speed.set(0)])]),
        when(V.player_x > right, [V.player_x.set(right), when(V.vx > 0, [V.vx.set(0), V.ground_speed.set(0)])]),
    ]


# controlLock's raw keys, the actions record_input (engine/player/physics.py) keeps for the next tick's press edges
LOCK_KEYS = ['jump', 'boost', 'down']
# titleCard's s3k_card_at w/o a card: so far before any stage tick that the card never draws
CARD_NONE = -1000000
# what the act swap (create_game's actSwap) keeps across act 2's load & objects_reset: the checkpoint, its clock,
# priority & post number (Last_star_post_hit), Extra_life_flags and sonic's priority
SWAP_KEPT = ['checkpoint_x', 'checkpoint_y', 's3k_checkpoint_timer', 'obj_checkpoint_priority', 'obj_checkpoint_number',
             's3k_life_flags', 's3k_player_priority']


# the messages a build's targets receive (engine/core/blocks.py receive hats), for create_game's received
# * a dict of ids in first-seen order, the js Set's stand-in (create_game only tests membership)
def received_messages(targets):
    hats = [script['file']['root'].get('hat') for target in targets for script in (target.get('scripts') or [])]
    return dict.fromkeys(hat['fields'][0]['value']['value']['id'] for hat in hats
                         if hat is not None and hat.get('opcode') == 'event_whenbroadcastreceived')


# one act's data: map size, camera clamp, start, water start & object row span, from the zone manifest
class ActData(TypedDict):
    widthChunks: int
    # px
    height: int
    # [x, y]
    start: list[int]
    # the start water line (FAR_BELOW for a dry act)
    water: int
    # the act's obj_* row span (engine/objects/runtime.py), absent for an act this build lacks
    rows: NotRequired[dict]


# the c every game descriptor fragment takes
class GameContext(TypedDict):
    view: dict
    acts: list[int]
    has: Callable[[int], bool]
    # whether the build holds multiple internal maps
    both: bool
    # the view's half width
    half: int
    # act number -> its data
    actData: dict[int, ActData]


# the multi-zone project's opt-in
class MultiZone(TypedDict):
    # this zone's place among the held zones, from 1
    index: int
    count: int
    # the held zones' manifest ids in project order
    zones: list[str]
    # the costume names the earlier zones' sprites hold (engine/presentation/stage.py reads it)
    held: NotRequired[list[str]]


# renderOrder's resume: the frame stops sending after after & a simulation receiver on on sends on to the next one's
class RenderResume(TypedDict):
    after: str
    on: str


class RenderOrder(TypedDict, total=False):
    # an engine render id outside the player group -> the zone's ids sent right before it
    before: dict[str, str | list[str]]
    # the same, sent right after it
    after: dict[str, str | list[str]]
    # one or a list in frame order
    resume: RenderResume | list[RenderResume]
    # an extra condition for drawing the player group over high terrain
    playerInFront: object
    # view -> body render ids and the conditions that move each one behind the ordinary objects
    rearPlayers: Callable[[dict], dict]
    # when the partner body uses its own high-terrain priority
    sidekickOwnPriority: object


# the camera bounds s3k_cam_ease_tick eases to (Change_Act2Sizes' LevelSizes entry); a key left out keeps the act's
class EaseTargets(TypedDict, total=False):
    maxX: object
    maxY: object
    minY: object


class Autoscroll(TypedDict, total=False):
    # px a tick
    speed: float
    # the loop's move back (Level_repeat_offset)
    period: float
    # the reporter of the camera left at which the frame loops
    loopAt: Callable[[], object]
    # [first, last] obj_* row runs the loop moves back too
    rows: list[list[int]]


# the zone's extra values for the display-rate blend (_interpolation)
class GameBlend(TypedDict, total=False):
    scalars: list[str]
    # obj_* rows the draw list never holds (a row the zone's own sprite draws), blended as the listed rows are
    rows: list[int]
    # list id -> the item numbers a renderer reads, each blended as a scalar is
    lists: dict[str, list[int]]
    derived: list
    rescroll: list
    # constrain a moving lock-on row against the blended camera before logging its restore point
    clampRow: list


class GameFragments(TypedDict, total=False):
    """A zone's game descriptor (GAME_FIELDS, js keys): fragments over create_game's defaults, then fifteen opt-ins.

    What each opt-in does: engine/NOTES.md#create_game.
    """

    cameraLock: Callable[[GameContext], list]
    cameraReset: Callable[[GameContext], list]
    cameraTick: Callable[[GameContext], list]
    viewShake: Callable[[GameContext], list]
    # the water's own initial values (engine/world/water.py water_state)
    waterState: Callable[[GameContext], dict]
    # the zone's own stage scalars w/ their initial values
    stageState: Callable[[GameContext], dict]
    # s3k_water_tick's body
    waterTick: Callable[[GameContext], list]
    capture: Callable[[GameContext], list]
    gameProcedures: Callable[[GameContext], list]
    # (c, act)
    loadExtra: Callable[[GameContext, int], list]
    # begin_stage's blocks after the act's load: every stage start in either act, never a same-act respawn
    stageStart: Callable[[GameContext], list]
    actClear: Callable[[GameContext], list]
    afterResultsStart: Callable[[GameContext], list]
    transitionSign: Callable[[GameContext], list]
    # (c, clear) -> the results' end
    resultsDone: Callable[[GameContext, list], list]
    transitionTail: Callable[[GameContext], list]
    # (c, hold) -> the locked player's tick
    transitionPlayer: Callable[[GameContext, list], list]
    bossPlayerTick: Callable[[GameContext], list]
    # controls movement while player two is inside a zone-owned carrier
    sidekickMove: Callable[[GameContext, list], list]
    afterPlayers: Callable[[GameContext], list]
    # wrap the ordinary contact call for the player whose record is live
    playerContacts: Callable[..., list]
    playTail: Callable[[GameContext], list]
    blend: Callable[[GameContext], GameBlend]
    apparentAct: bool
    checkpointAct: bool
    killFromBound: bool
    renderOrder: RenderOrder
    # the tail of s3k_act_swap
    actSwap: Callable[[GameContext], list]
    easeTargets: Callable[[GameContext], EaseTargets | None]
    playerHold: bool
    controlLock: bool
    levelStarted: bool
    titleCard: bool
    starPostHit: bool
    waterOff: bool
    autoscroll: Callable[[GameContext], Autoscroll]
    gradualBounds: bool
    startNewLevel: bool
    # run after the checkpoint fields are copied, before probes or actor spawns on a reload
    checkpointSave: Callable[[GameContext], list]
    checkpointLoad: Callable[[GameContext], list]
    # prepare the private arena after loadExtra, before physics_reset
    mapStart: Callable[[GameContext], list]
    # terminal paths enter ending mode. the last tick calls s3k_return_title
    endingStart: Callable[[GameContext], list]
    endingTick: Callable[[GameContext], list]


# every slot a game descriptor may set: the fragments create_game's defaults list, then its fifteen opt-ins; create_game
# throws on any other. gameProcedures is a push slot: the zone's own procedures, pushed after the options procedures
GAME_FIELDS = ('cameraLock', 'cameraReset', 'cameraTick', 'viewShake', 'waterState', 'stageState', 'waterTick', 'capture',
               'afterPlayers', 'gameProcedures', 'loadExtra', 'stageStart', 'actClear', 'afterResultsStart', 'transitionSign',
               'resultsDone', 'transitionTail', 'transitionPlayer', 'bossPlayerTick', 'sidekickMove', 'playerContacts', 'playTail', 'blend',
               'apparentAct', 'checkpointAct', 'killFromBound', 'renderOrder', 'actSwap', 'easeTargets', 'playerHold',
               'controlLock', 'levelStarted', 'titleCard', 'starPostHit', 'waterOff', 'autoscroll', 'gradualBounds',
               'startNewLevel', 'checkpointSave', 'checkpointLoad', 'mapStart', 'endingStart', 'endingTick')

# the render broadcasts in draw order; each stamping sprite has its own, so the pen stacks in the clock's order. the
# zone slots draw a zone's overlays (back after the background, mid after low terrain, front after the objects); w/
# received only the slots something receives are sent, w/o it every slot but these three
# * the player group & the high terrain swap places by the player's priority, so high terrain covers or underlies him
# ! the giant ring (ObjSlot_SSEntryRing, $280 low) draws before every object row; only $300 & $380 rows should sit
# under it, & none is near one
ENGINE_RENDERS = {
    'before': ['background_render', 'zone_back_render', 'water_surface_render', 'terrain_low_render', 'zone_mid_render',
               'wall_render', 'boss_bubble_rear_render', 'giant_ring_render', 'objects_render', 'zone_front_render',
               'knuckles_render'],
    'player': ['shield_rear_render', 'trail_render', 'sonic_render', 'boost_render', 'dust_render', 'shield_front_render',
               'particles_render', 'impact_render', 'sparks_render'],
    'high': ['terrain_high_render', 'monitor_icons_render'],
    # view_restore runs last: it takes the boost shake back off the drawn camera before anything reads it again
    'after': ['boss_bubble_front_render', 'water_render', 'homing_target_render', 'hud_render', 'hud_update',
              'overlay_render', 'overlay_front_render', 'code_render', 'audio_update', 'view_restore'],
}
ENGINE_RENDER_IDS = [id for ids in ENGINE_RENDERS.values() for id in ids]
# a characters build's player renders (engine/presentation/stage.py's characters sprite): the sidekick, first in the group,
# & a non-sonic player 1, after sonic_render
CHARACTER_RENDERS = ['sidekick_render', 'char_render']

# the least results total for ranks S, A & B, below which it is C; the results voice line picks by the same rank
RANK_FLOORS = [40000, 15000, 5000]
# Obj_LevelResultsWait: the results tick that starts the act-complete jingle & the thumbs-up
RESULTS_JINGLE = 71
# the clock's 9:59 & its last tick, 9:59:59f, where it stops and the time over falls
NINE_FIFTY_NINE = (9 * 60 + 59) * 60
TIME_OVER = NINE_FIFTY_NINE + 59
# a dry act's water line, far below the map, and the bound or wrap height that never comes
FAR_BELOW = -100000
NEVER = 1e9


def _broadcast_declaration(id):
    return {'id': id, 'kind': 'broadcast', 'name': id}


# js [a, b, c].reduce(or) & .reduce(and): a left fold
def _any(conditions):
    return reduce(or_, conditions)


def _all(conditions):
    return reduce(and_, conditions)


# js indexOf: -1 when absent
def _index_of(values, value):
    return values.index(value) if value in values else -1


def _positive(n):
    return isinstance(n, (int, float)) and n > 0


# js Number.isInteger
def _is_integer(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool) and float(n).is_integer()


# the game descriptor's renderOrder, including any object that draws its rider in front of high terrain
def _render_order(zone: GameFragments):
    order = zone.get('renderOrder')
    order = {} if order is None else order
    for field in order:
        if field not in ('before', 'after', 'resume', 'playerInFront', 'rearPlayers', 'sidekickOwnPriority'):
            raise ValueError('Unknown renderOrder field ' + field)
    before, after = order.get('before', {}), order.get('after', {})
    resume = order.get('resume', [])
    for id in [*before, *after]:
        if id in ENGINE_RENDERS['player'] or id not in ENGINE_RENDER_IDS:
            raise ValueError('renderOrder inserts around ' + id + ', which is not an engine render id outside the player '
                             'group')
    if js_truthy(after.get('view_restore')):
        raise ValueError('renderOrder inserts after view_restore, which ends the frame')
    # js Object.values(side).flat(): each value's ids, one level deep
    inserted = []
    for side in (before, after):
        for ids in side.values():
            inserted += ids if isinstance(ids, list) else [ids]
    for i, id in enumerate(inserted):
        if id in ENGINE_RENDER_IDS or inserted.index(id) != i:
            raise ValueError('renderOrder inserts ' + id + ' twice or as an engine render id')
    in_front = V.s3k_player_priority
    if order.get('playerInFront') is not None:
        in_front = in_front | order['playerInFront']
    return before, after, resume if isinstance(resume, list) else [resume], in_front


# the zone's fragments, w/ the defaults a zone w/o bosses, water events or an act switch gets, & fifteen opt-ins, each
# off unless the zone sets it (zones/hydrocity/game.py describes its own); any other field throws
# detail: engine/NOTES.md#create_game
def _zone_fragments(zone: GameFragments | None):
    zone = {} if zone is None else zone
    for field in zone:
        if field not in GAME_FIELDS:
            raise ValueError('Unknown game descriptor field ' + field)
    return {
        'cameraLock': lambda c: [], 'cameraReset': lambda c: [], 'cameraTick': lambda c: [],
        # the zone's own nudge of the drawn camera, after the boost's: it adds what it moves to s3k_shake_x & _y, and
        # view_restore puts back the camera the frame started drawing from
        'viewShake': lambda c: [],
        # s3k_water_tick's body: the default keeps the line the act loaded & shows it where it is; waterState gives the
        # initial values of the water's own state (engine/world/water.py water_state), none for the default
        'waterState': lambda c: {},
        'waterTick': lambda c: [V.s3k_water_shifted.set(0), V.s3k_water_visual_y.set(V.s3k_water_y)],
        # the zone's own stage scalars w/ their initial values, after the water's; a zone w/ intro twins (engine/world/terrain.py,
        # engine/objects/draw.py) declares s3k_intro_palette here & sets it in its fragments
        'stageState': lambda c: {},
        # a capture's tail, after the engine cancels sonic's air moves & target: the zone's input assist ends there
        'capture': lambda c: [],
        # the push slot: the zone's own procedures, after the options'
        'gameProcedures': lambda c: [], 'loadExtra': lambda c, act: [],
        # a stage start's own resets, whatever the act (what an act's load clears only for itself): nothing
        'stageStart': lambda c: [], 'mapStart': lambda c: [],
        'sidekickMove': lambda c, normal: normal,
        'playerContacts': lambda c, normal, *, sidekick=False: normal,
        # an act clear goes straight to the results, which end in the clear panel
        'actClear': lambda c: [call('s3k_results_start')], 'afterResultsStart': lambda c: [],
        'transitionSign': lambda c: [], 'resultsDone': lambda c, clear: clear, 'transitionTail': lambda c: [],
        # the locked player stands still
        'transitionPlayer': lambda c, hold: hold,
        'bossPlayerTick': lambda c: [], 'playTail': lambda c: [],
        # {scalars,rows,lists,derived,rescroll}: the zone's extra values for the display-rate blend (see _interpolation)
        'blend': lambda c: {},
        **zone,
    }


# per act: map size, camera clamp, start, water start and object row span; the geometry comes from the zone manifest
# a dry act (water null) keeps its line far below the map
# * keyed by act number (js keys them '1' & '2', which dump alike); an act this build lacks has no row span, so no rows
def _act_data(manifest, row_ranges):
    act_data = {}
    for act in sorted(int(act) for act in manifest['acts']):
        entry = keyed(manifest['acts'], act)
        rows_key = act_names(act)['key']
        water = entry.get('water')
        act_data[act] = {
            'widthChunks': entry['widthChunks'], 'height': entry['heightChunks'] * 128, 'start': entry['start'],
            'water': FAR_BELOW if water is None else water,
            **({'rows': row_ranges[rows_key]} if rows_key in row_ranges else {}),
        }
    return act_data


# camera_step is the three follows' scratch: each sets it before reading it
def _cap_step(cap):
    return clamp('camera_step', -cap, cap)


# the drawn camera's look-ahead in camera_tick's order: the x lead, the drawn offset's cap, the fall lead & the dead zone
def _camera_follows(view, reverse=False):
    ground_offset = view['cameraGroundOffset']
    if reverse:
        ground_offset = V.s3k_gravity * ground_offset
    lead_frames = V.hfr_lead_frames if view['interpolated'] else view['cameraLeadFrames']
    fall_frames = V.hfr_fall_frames if view['interpolated'] else 6
    lead_max, lead_step = view['cameraLeadMax'], view['cameraLeadStep']
    fall_max = view['cameraFallLeadMax']
    dead_half = view['cameraDeadZone'] / 2
    # the x lead eases a tenth of the way to vx * cameraLeadFrames, at most lead_step px a tick, & never against sonic's
    # motion, so w/ him stopped (or held by a giant ring) the lead holds & the camera stops instead of sliding back over
    # him; a lead a set wrote past lead_max comes back inside it
    lead_follow = [
        V.camera_lead_target.set(V.vx * lead_frames), clamp('camera_lead_target', -lead_max, lead_max),
        V.camera_step.set((V.camera_lead_target - V.camera_lead) * view['cameraLeadEase']), _cap_step(lead_step),
        when(V.vx > 0, [when(V.camera_step < 0 - V.vx, [V.camera_step.set(0 - V.vx)])]),
        when(V.vx < 0, [when(V.camera_step > 0 - V.vx, [V.camera_step.set(0 - V.vx)])]),
        when(abs_(V.vx) < 0.1, [V.camera_step.set(0)]),
        V.camera_lead.change(V.camera_step), clamp('camera_lead', -lead_max, lead_max),
    ]
    # the fall lead (vy * 6 under him while he falls, cameraFallLeadMax at most) moves lead_step px a tick toward its
    # target, so a homing dash, a spring or a release that changes vy at once eases the look down in (and a landing out);
    # sonic $A0 or more off the followed centre (a set teleport) takes both leads' y at once, as a fresh follow would
    teleported = ~(abs_(V.player_y + ground_offset - V.s3k_camera_follow_y) < 0xa0)
    falling = (V.vy * V.s3k_gravity < 0) if reverse else (V.vy < 0)
    fall_follow = [
        V.camera_step.set(0),
        when(~V.grounded & falling, [
            V.camera_step.set(V.vy * fall_frames), when(V.camera_step < -fall_max, [V.camera_step.set(-fall_max)]),
            when(V.camera_step > fall_max, [V.camera_step.set(fall_max)]) if reverse else [],
        ]),
        V.camera_step.change(0 - V.camera_fall_lead), when(~teleported, [_cap_step(lead_step)]),
        V.camera_fall_lead.change(V.camera_step),
    ]
    # the dead zone follows at MoveCameraY's caps: $18 airborne or at ground speed $800 on, 6 on slow ground, & $18 on
    # controlled carriers (marble garden's rail tops move 18 px a tick w/ ground speed 0, which previous_y can't
    # measure). the look pan adds its own 2 px; a teleport snaps
    fast_v = ~V.grounded | ~(abs_(V.ground_speed) < 8) | V.obj_controlled | V.obj_boss_controlled
    dead_follow = [
        V.camera_y_target.set(V.player_y + ground_offset + V.camera_fall_lead), V.camera_step.set(0),
        when(V.camera_y_target - V.s3k_camera_follow_y > dead_half,
             [V.camera_step.set(V.camera_y_target - dead_half - V.s3k_camera_follow_y)]),
        when(V.camera_y_target - V.s3k_camera_follow_y < -dead_half,
             [V.camera_step.set(V.camera_y_target + dead_half - V.s3k_camera_follow_y)]),
        when(~teleported, [when(fast_v, _cap_step(0x18), else_=_cap_step(6))]),
        V.s3k_camera_follow_y.change(V.camera_step),
    ]

    # the drawn camera's offset from sonic moves at most cameraShownStep a tick: the lead itself moves lead_step, so this
    # binds only where a bound or a zone's lock held the camera off sonic plus the lead, and the released view pans back
    # over several ticks instead of jumping; an offset change of $A0 or more (a set teleport) snaps
    # * camera_shown_lead is that offset as last drawn: frame shifts move sonic & the camera together & leave it alone
    shown_cap = [
        V.camera_step.set(V.camera_lead - V.camera_shown_lead),
        when(abs_(V.camera_step) < 0xa0, [_cap_step(view['cameraShownStep'])]),
        V.camera_x.set(V.player_x + V.camera_shown_lead + V.camera_step),
    ]
    return [lead_follow, shown_cap, fall_follow, dead_follow]


# whether s3k_options_raw (raw) holds a value stored option id can take
def _stored_option_valid(id, raw):
    if id == 'opt_keys':
        return _any(raw.eq(i + 1) for i in range(len(KEY_LAYOUTS)))
    if id == 'opt_music_last':
        return (raw > 0) & (L.music_volume_steps.index_of(raw) > 0)
    if id in VOLUME_STEPS:
        return L[id + '_steps'].index_of(raw) > 0
    return raw.eq(0) | raw.eq(1)


# s3 looks only from a settled stand; mania then waits a second and pans 2 px per tick out to 96 px
def _look(state):
    return [when(V.s3k_look_state.eq(state), [V.s3k_look_ticks.change(1)], else_=[V.s3k_look_ticks.set(0)]),
            V.s3k_look_state.set(state)]


def _look_settle():
    return [V.s3k_look_state.set(0), V.s3k_look_ticks.set(0)]


# the stash the act swap keeps a SWAP_KEPT value in across act 2's load
def _swap_stash(id):
    return 's3k_swap_' + re.sub(r'^(s3k|obj)_', '', id)


# each results bonus pays 100 a tick into the total & the score
def _pay(bonus):
    return when(V[bonus] > 0, [V[bonus].change(-100), V.s3k_results_total.change(100), V.score.change(100)])


# the rank (1 S to 4 C) grades the total on the floors Unleashed's rank voice line uses
def _results_rank():
    return [
        V.s3k_results_rank.set(len(RANK_FLOORS) + 1),
        *reversed([when(~(V.s3k_results_total < least), [V.s3k_results_rank.set(i + 1)])
                   for i, least in enumerate(RANK_FLOORS)]),
    ]


# the camera bounds s3k_cam_ease_tick eases to w/o the zone's easeTargets: the act's size
def _ease_defaults(half):
    return {
        'maxX': lambda: V.s3k_width_px - half,
        'maxY': lambda: -180,
        'minY': lambda: 180 - V.s3k_height_px,
    }


def _end_inc_y():
    return [V.s3k_cam_min_y.set(V.s3k_inc_end_y), V.s3k_inc_end_y.set(0), V.s3k_inc_end_y_ticks.set(0)]


# the zone's autoscroll, checked, as (speed, period, loopAt, row runs)
def _check_autoscroll(scroll: Autoscroll):
    for field in scroll:
        if field not in ('speed', 'period', 'loopAt', 'rows'):
            raise ValueError('Unknown autoscroll field ' + field)
    speed, period, loop_at = scroll.get('speed'), scroll.get('period'), scroll.get('loopAt')
    loop_rows = scroll.get('rows', [])
    if not _positive(speed) or not _positive(period) or not callable(loop_at):
        raise ValueError('autoscroll needs a positive speed & period and a loopAt reporter')
    for run in loop_rows:
        if (not isinstance(run, (list, tuple)) or len(run) != 2 or not _is_integer(run[0])
                or not _is_integer(run[1]) or run[0] < 1 or run[1] < run[0]):
            raise ValueError('autoscroll rows are [first, last] row runs')
    return speed, period, loop_at, loop_rows


# native screen edge $18 past the camera's left, $A0 - $18 behind its centre
def _screen_left():
    return V.camera_native_x - (0xa0 - 0x18)


# sub_50318: hold a player in the native screen's $18..$A0, setting ground speed to 4 ($400) on the left push
def _autoscroll_clamp(rec):
    return when(rec.player_x < _screen_left(), [rec.player_x.set(_screen_left()), rec.ground_speed.set(4)], else_=[
        when(~(rec.player_x < V.camera_native_x), [rec.player_x.set(V.camera_native_x)]),
    ])


# the volumes stop at each end, the key layout cycles & the rest toggle on either arrow; a dead row
# (no id) is a gap
def _option_change(id, row):
    if not id:
        return []
    if id in VOLUME_STEPS:
        levels = L[id + '_steps']
        can_step = ((V.options_step > 0) & (V[id] < 100)) | ((V.options_step < 0) & (V[id] > 0))
        step = [
            when(can_step, [V[id].set(levels[levels.index_of(V[id]) + V.options_step])]),
            when(V[id] > 0, [V.opt_music_last.set(V[id])]) if id == 'music_volume' else [],
        ]
    elif id == 'opt_keys':
        step = [
            V[id].change(V.options_step), when(V[id] < 1, [V[id].set(len(KEY_LAYOUTS))]),
            when(V[id] > len(KEY_LAYOUTS), [V[id].set(1)]), call('s3k_keys_apply'),
        ]
    else:
        step = [V[id].set(1 - V[id])]
    return when(V.options_row.eq(row), step)


# a confirm once the clear panel has held 90 ticks
def _clear_held():
    return V.confirm_edge & (V.clear_ticks > 90)


def _shake_tick():
    return floor(V.s3k_boost_fx_age) + 1


class _GameBuilder:
    """The state create_game's steps share while they emit the game's declarations, procedures & scripts.

    Each step appends in the archive's order, so build runs them in a fixed sequence and a later step reads what an
    earlier one set on the builder.
    """

    def __init__(self, z, manifest, view, acts, received, multi: MultiZone | None, standalone):
        self.z, self.manifest, self.view, self.acts = z, manifest, view, acts
        self.received, self.multi, self.standalone = received, multi, standalone
        self.half = view['halfWidth']
        self.both = len(acts) > 1
        self.zone_id = manifest['id']
        self.route = BY_ID[self.zone_id]
        self.maps = {entry['act']: entry for entry in zone_maps(self.zone_id) if entry['act'] in acts}
        self.public = [act for act in selectable_acts(self.zone_id) if act in acts]
        self.picker = multi is not None or len(self.public) > 1
        self.ddz = self.zone_id == 'doomsday'
        self.holds_ddz = self.ddz or (multi is not None and 'doomsday' in multi['zones'])
        self.variant = any(entry['shown'] != act for act, entry in self.maps.items())
        self.lock_on = super_forms.enabled(self.zone_id)
        self.reverse = super_forms.inverted_zone(self.zone_id)
        self.guard_maps = self.both and self.lock_on
        if self.zone_id == 'sky-sanctuary' and set(acts) != {1, 2}:
            raise ValueError('Sky Sanctuary needs both character maps')
        if self.zone_id in ('lava-reef', 'death-egg') and self.has(2) != self.has(3):
            raise ValueError(f'{self.zone_id} act 2 needs its private arena')
        if self.variant:
            z['apparentAct'] = True
        if self.variant or self.opted('checkpointSave') or self.opted('checkpointLoad'):
            z['checkpointAct'] = True
        # the options cursor's first row is the first live one
        self.live_rows = [i + 1 for i, id in enumerate(OPTION_ROWS) if option_live(id, view)]
        self.option_first = self.live_rows[0]
        # the keyboard & gamepad poll, and the menus' pad-aware keys
        self.input_ = create_input({**view, 'zoneId': self.zone_id}, super_forms=self.lock_on,
                                   control_lock=self.opted('controlLock'), player_hold=self.opted('playerHold'),
                                   level_started=self.opted('levelStarted'))
        self.tw = self.input_['padLive']
        # the &k scratch campaign also supports character selection, without stored preferences
        self.chars = characters_live(view)
        self.code_character = self.chars and not standalone and (self.lock_on or (
            multi is not None and any(super_forms.enabled(zone) for zone in multi['zones'])))

    def has(self, act):
        return act in self.acts

    # an opt-in is on when the zone sets it to anything js counts as true
    def opted(self, field):
        return js_truthy(self.z.get(field))

    def proc(self, id, body):
        self.procedures.append(procedure(id, body))

    # the steps in archive order: each appends its declarations & procedures, then the scripts close the stage
    def build(self, row_ranges, rows_fill):
        frame = _SIDEKICK_FRAME.set(self.chars)
        try:
            return self._build(row_ranges, rows_fill)
        finally:
            _SIDEKICK_FRAME.reset(frame)

    def _build(self, row_ranges, rows_fill):
        self._order_renders()
        self._load_acts(row_ranges)
        self._declare()
        self._camera()
        self._water_tick()
        self._options()
        self.procedures += self.z['gameProcedures'](self.c)
        # RNG_seed (s3k_rng_seed) & s3k_rng_word w/ s3k_random_number (engine/core/animate.py random_number), Random_Number
        # exactly, for every zone's freed animals; the seed goes back to 0 at every level load (begin_stage & the death
        # restart, as Level clears RNG_seed w/ Lag_frame_count's RAM) & runs on through the seamless act switch
        self.proc('s3k_random_number', random_number())
        self._look_tick()
        self._act_loads()
        self._stage()
        self._clears()
        self._transition()
        self._ease_tick()
        if self.opted('gradualBounds'):
            self._gradual_bounds()
        if self.opted('autoscroll'):
            self._autoscroll()
        self._clock_tick()
        frame = self._frame()
        if self.view['interpolated']:
            blend = {'scalars': [], 'rows': [], 'lists': {}, 'derived': [], 'rescroll': [],
                     'sidekick': SIDEKICK_BLEND if self.chars else [], **self.z['blend'](self.c)}
            blend['cameraRelative'] = any(span.get('cameraRelative') for span in row_ranges.values())
            _interpolation(self.view, blend, self.declarations, self.proc, lock_on=self.lock_on)
        scripts = self._scripts(frame, rows_fill)
        return {'declarations': self.declarations, 'procedures': self.procedures, 'scripts': scripts}

    # renderOrder's before & after send the zone's own ids right before & after an engine id outside the player group,
    # ahead of the sent filter; ids around terrain_high_render swap w/ the player group as one band, and view_restore
    # stays last
    def _order_renders(self):
        self.inserted_before, self.inserted_after, self.resumes, self.player_in_front = _render_order(self.z)
        order = self.z.get('renderOrder') or {}
        self.sidekick_own_priority = order.get('sidekickOwnPriority')
        rear = order.get('rearPlayers')
        self.rear_players = rear(self.view) if rear else {}
        self.render_before = [id for id in self._around(ENGINE_RENDERS['before']) if self._sent(id)]
        self.player_group = [id for id in self._player_renders() if self._sent(id)]
        self.terrain_high = [id for id in self._around(ENGINE_RENDERS['high']) if self._sent(id)]
        self.render_after = [id for id in self._around(ENGINE_RENDERS['after']) if self._sent(id)]
        self._check_resumes()

    # the player group's ids; a characters build draws the sidekick first & a non-sonic player 1 right after sonic's pass
    def _player_renders(self):
        ids = ENGINE_RENDERS['player']
        if not self.chars:
            return ids
        at = ids.index('sonic_render') + 1
        return [CHARACTER_RENDERS[0], *ids[:at], CHARACTER_RENDERS[1], *ids[at:]]

    def _sent(self, id):
        if self.received is not None:
            return id in self.received or id == 'view_restore'
        return not id.startswith('zone_')

    def _around(self, ids):
        return [inserted for id in ids
                for inserted in [*self.inserted_before.get(id, []), id, *self.inserted_after.get(id, [])]]

    # a frame's sends in order while the player has priority (1) or not (0): the high band before or after his group
    def _frame_order(self, priority):
        swapped = [*self.terrain_high, *self.player_group] if priority else [*self.player_group, *self.terrain_high]
        return [*self.render_before, *swapped, *self.render_after]

    # renderOrder's resume: the frame stops sending after each after id & a simulation receiver on its on message sends
    # on to the next one's
    # * as js reads them, an entry that is no object has no after or on, and a string's fields are its indices
    def _check_resumes(self):
        resumes = self.resumes
        entries = [r if isinstance(r, dict) else {} for r in resumes]
        for i, (r, entry) in enumerate(zip(resumes, entries)):
            for field in (r if isinstance(r, dict) else [str(k) for k in range(len(r))] if isinstance(r, str) else []):
                if field not in ('after', 'on'):
                    raise ValueError('Unknown renderOrder.resume field ' + field)
            resume_after = entry.get('after')
            if (resume_after not in self._frame_order(0) or resume_after in self.player_group
                    or resume_after == 'view_restore'):
                shown = js_string(resume_after) if 'after' in entry else 'undefined'
                raise ValueError('renderOrder resumes after ' + shown + ', which is not a sent render id outside the '
                                 'player group before view_restore')
            on = entry.get('on')
            if not isinstance(on, str) or not on or [other.get('on') for other in entries].index(on) != i:
                raise ValueError('renderOrder.resume needs a message of its own for each resume')
            if i and any(_index_of(self._frame_order(p), resume_after)
                         <= _index_of(self._frame_order(p), entries[i - 1].get('after')) for p in (0, 1)):
                raise ValueError('renderOrder resumes after ' + resume_after + ' out of frame order')

    # the acts' data from the manifest & the values derived from it, and the c every fragment takes
    def _load_acts(self, row_ranges):
        manifest, acts = self.manifest, self.acts
        # the last displayed act can span multiple internal maps
        self.last_act = max(entry['shown'] for entry in zone_maps(self.zone_id))
        act_data = self.act_data = _act_data(manifest, row_ranges)
        # a build holding an act w/ water runs sonic's air (engine/world/air.py)
        self.wet = any(act in wet_acts(manifest) for act in acts)
        self.air = create_air(self.view) if self.wet else {'declarations': [], 'procedures': []}
        # the initial values describe act 1 until s3k_load_act loads the live act
        self.act1 = act_data[1]
        self.act1_width = self.act1['widthChunks'] * 128
        self.first_rows = act_data[acts[0]]['rows']
        # sonic dies a chunk below the tallest act's floor
        self.kill_y = -(max(data['height'] for data in act_data.values()) + 128)
        # a vertically wrapping act (its manifest entry's wrap: true) carries sonic, his camera & target across its top
        # & bottom edge, and its tile, terrain & object reads take y modulo its height; s3k_wrap_px is the live act's
        # height, or 1e9 for an act that does not wrap, and exists only in a build holding a wrapping act
        self.wraps = any(js_truthy(keyed(manifest['acts'], act).get('wrap')) for act in acts)
        # when some act wraps or the heights differ, each act's load sets its own kill line: a chunk below its floor, or
        # never for a wrapping act; kill_y is a plain variable, so a zone may lift it (-1e9) for a set piece & the next
        # load restores it
        self.act_kill = self.wraps or len({data['height'] for data in act_data.values()}) > 1
        self.c = {'view': self.view, 'acts': acts, 'has': self.has, 'both': self.both, 'half': self.half,
                  'actData': act_data, 'wraps': self.wraps, 'playerHold': self.opted('playerHold'),
                  'sidekickMove': self.z['sidekickMove'], 'playerContacts': self.z['playerContacts']}

    # the stage scalars every build declares, at their initial values
    def _initial_values(self):
        z, c, acts, both, half, has = self.z, self.c, self.acts, self.both, self.half, self.has
        act1, act1_width, first_rows = self.act1, self.act1_width, self.first_rows
        return {
            'mode': 'title', 'mode_at_tick': 'title', 'mode_active': 0, 'stage_length': act1_width,
            'kill_y': self.kill_y, **({'s3k_wrap_px': NEVER} if self.wraps else {}),
            'checkpoint_x': act1['start'][0], 'checkpoint_y': act1['start'][1], 'camera_x': 640, 'camera_y': -180,
            'camera_lead': 0, 'camera_lead_target': 0, 'camera_fall_lead': 0, 'camera_step': 0, 'camera_y_target': 0,
            'camera_shown_lead': 0, 'camera_native_x': 640, 'camera_native_y': -180,
            's3k_cam_easing': 0, 's3k_cam_from_x': 0, 's3k_cam_from_y': 0,
            's3k_water_y': act1['water'], 's3k_water_visual_y': FAR_BELOW, 's3k_water_shifted': 0, 's3k_look_state': 0,
            's3k_look_ticks': 0, 's3k_look_offset': 0, 's3k_camera_follow_y': -180, 's3k_boss_camera_lock': 0,
            'pending_load': 0, 'stage_ticks': 0, 's3k_timer_ticks': 0, 'presentation_ticks': 0,
            **VOLUME_DEFAULTS, 'enter_prev': 0, 'menu_z_prev': 0, 'menu_space_prev': 0,
            'menu_q_prev': 0, 'menu_r_prev': 0, 'menu_m_prev': 0, 'menu_x_prev': 0,
            'confirm_edge': 0, 'clear_ticks': 0, 'water_before': 0, 'deaths_before': 0,
            's3k_act': acts[0], **({'s3k_act_request': 0} if self.picker or both else {}),
            **({'s3k_ddz_entry': 0} if self.ddz and self.multi is None else {}),
            **({'s3k_ddz_active': 0} if self.ddz else {}),
            **({'s3k_restoring_post': 0} if self.lock_on else {}),
            **({'s3k_map_pending': 0, 's3k_map_rings': 0, 's3k_map_life_flags': 0} if has(3) else {}),
            's3k_width_chunks': act1['widthChunks'],
            's3k_width_px': act1_width, 's3k_height_px': act1['height'],
            's3k_cam_min_x': half, 's3k_cam_max_x': act1_width - half, 's3k_cam_min_y': 180 - act1['height'],
            's3k_cam_max_y': -180, 'obj_row_start': first_rows['start'], 'obj_row_count': first_rows['count'],
            # the object window (engine/objects/runtime.py) starts empty at the first act's object & ring spans; objects_reset
            # reseeds it per act
            'obj_win_left': 0, 'obj_win_right': 0,
            'obj_win_obj_lo': first_rows['objects'][0], 'obj_win_obj_hi': first_rows['objects'][0] - 1,
            'obj_win_ring_lo': first_rows['rings'][0], 'obj_win_ring_hi': first_rows['rings'][0] - 1,
            'obj_win_roam_i': 0,
            **z['waterState'](c), **z['stageState'](c), 's3k_transition_state': 0,
            **({'s3k_act_clones': 1} if both or self.multi is not None else {}),
            **({'s3k_frame_map': acts[0]} if self.guard_maps and not self.view['interpolated']
               and self.view['ticksPerFrame'] > 1 else {}),
            # the act clear: state 1 sign, 2 results, 3 act switch & title card, 4 on the zone's own (hydrocity's sink);
            # lock 1 holds sonic standing, 2 is a carry: the zone's transitionPlayer moves him & the objects leave him
            'score': 0, **({'s3k_transition_sign_row': 0} if has(1) else {}),
            **({'s3k_transition_sign_x': 0, 's3k_transition_sign_y': 0} if both else {}),
            's3k_transition_ticks': 0, 's3k_transition_lock': 0, **({'s3k_transition_sign': 0} if has(1) else {}),
            's3k_cam_ease': 0,
            's3k_results_time': 0, 's3k_results_ring': 0, 's3k_results_total': 0, 's3k_results_wait': 0,
            's3k_results_rank': 0,
            # the menus' picked rows, the ticks since the pause opened, which slide its panel in, & the title's ticks,
            # which run sonic
            'title_row': 1, **({'act_row': 1} if self.picker else {}), 'pause_row': 1, 'menu_anim': 0, 'title_ticks': 0,
            # the options screen: its return mode, cursor row & left/right step, the draw-side toggles and the m key's
            # unmute volume
            'options_return': 'title', 'options_row': self.option_first, 'options_step': 0, 'opt_shake': 1,
            'opt_flash': 0, 'opt_timer': 1, 'opt_detail': 0, 'opt_voice': 1, 'opt_music_last': VOLUME_DEFAULTS['music_volume'],
            # GAMEPAD (turbowarp only) & the value s3k_options_load is checking
            **({'opt_pad': 1, 's3k_options_raw': ''} if self.tw else {}),
            'menu_o_prev': 0, 'menu_up_prev': 0, 'menu_down_prev': 0, 'menu_left_prev': 0, 'menu_right_prev': 0,
            # the ticks since the latest ground or air boost started (99 once long past), the boost seen last frame, the
            # shake drawn this frame & the camera it was drawn from
            's3k_boost_fx_age': 99, 's3k_boost_fx_was': 0, 's3k_shake_x': 0, 's3k_shake_y': 0, 's3k_view_x': 0,
            's3k_view_y': 0,
            # the key layout: opt_keys picks a row of s3k_key_layouts, and s3k_keys_apply copies it into the gameplay
            # keys
            'opt_keys': 1, **{'s3k_key_' + action: DEFAULT_KEYS[action] for action in KEY_ACTIONS},
            # Saved_timer: the clock a checkpoint saved; the GAME / TIME OVER panel (0 none, 1 game, 2 time) & its
            # ticks; Time_over_flag
            's3k_checkpoint_timer': 0, 's3k_over': 0, 's3k_over_ticks': 0, 's3k_time_over': 0,
            # the code sprite drew last frame, so it gets one more to hide
            's3k_code_drawn': 0,
        }

    # the opt-ins' own scalars: the hold, the lock w/ the raw jump, boost & down keys the poll saw under it (-1 when it
    # was open), the hud & clock flags, the card's first tick (CARD_NONE: none) & the star post hit
    def _opt_in_values(self):
        opted, acts, act1 = self.opted, self.acts, self.act1
        # the checkpoint's record (Saved_*): the checkpoint it was taken at, its act, shown act, bottom bound, water
        # level, clock, priority & post number
        saved = {
            's3k_saved_x': act1['start'][0], 's3k_saved_y': act1['start'][1], 's3k_saved_act': acts[0],
            **({'s3k_saved_shown': acts[0]} if opted('apparentAct') else {}),
            's3k_saved_cam_min_y': 180 - act1['height'], 's3k_saved_water': act1['water'], 's3k_saved_timer': 0,
            's3k_saved_priority': 0, 's3k_saved_number': 0,
            **({'s3k_saved_plane': 0, 's3k_saved_facing': 1} if self.lock_on else {}),
        }
        return {
            **({'s3k_act_shown': acts[0]} if opted('apparentAct') else {}), **(saved if opted('checkpointAct') else {}),
            's3k_rng_seed': 0, 's3k_rng_word': 0,
            **({'s3k_player_hold': 0} if opted('playerHold') else {}),
            **({'s3k_ctrl_locked': 0, **{'s3k_ctrl_' + action: -1 for action in LOCK_KEYS}}
               if opted('controlLock') else {}),
            **({'s3k_level_started': 1, 's3k_hud_timer': 1} if opted('levelStarted') else {}),
            **({'s3k_card_at': CARD_NONE} if opted('titleCard') else {}),
            **({'s3k_star_post_hit': 0} if opted('starPostHit') else {}),
            # waterOff's switch
            **({'s3k_water_off': 0} if opted('waterOff') else {}),
            # autoscroll's switch, this tick's loop (Level_repeat_offset), the loops' sum since the stage started
            # (camera_x + s3k_loop_total is the unwrapped camera) & the drawn camera's lead over the scrolled native
            # camera
            **({'s3k_autoscroll': 0, 's3k_repeat_offset': 0, 's3k_loop_total': 0, 's3k_scroll_lead': 0}
               if opted('autoscroll') else {}),
            # the gradual bounds' targets (0 none) & their objects' ticks
            **({'s3k_inc_end_x': 0, 's3k_inc_end_x_ticks': 0, 's3k_inc_end_y': 0, 's3k_inc_end_y_ticks': 0}
               if opted('gradualBounds') else {}),
        }

    # the scalars, lists & messages, then the input's & air's procedures, which open the procedure list
    def _declare(self):
        initial = self._initial_values()
        opt_ins = self._opt_in_values()
        live_rows = self.live_rows
        sends = [*self.render_before, *self.player_group, *self.terrain_high, *self.render_after]
        self.declarations = [
            *(named(id, value) for id, value in {**initial, **opt_ins}.items()),
            list_('water_left', [0]), list_('water_right', [self.act1_width]), list_('water_bottom', [-3200]),
            list_('water_surface', [self.act1['water']]),
            # TimeBonus (s3.asm) x10 points, indexed by elapsed seconds / 30 up to 7
            list_('s3k_results_time_bonus', [n * 10 for n in read_table('assets/tables/engine-game.json', 'time_bonus', list, 8)]),
            # the boost shake's drawn-camera offset for each of its 6 ticks
            list_('s3k_boost_shake_x', [-2, 2, -2, 1, -1, 1]), list_('s3k_boost_shake_y', [1, -1, 0, 1, 0, 0]),
            # six keys a layout, in KEY_ACTIONS order: ARROWS + Z/X, WASD + J/K, ARROWS + A/S (none of them a menu shortcut)
            list_('s3k_key_layouts', [key for layout in KEY_LAYOUTS for key in layout]),
            *(list_(name + '_steps', levels) for name, levels in VOLUME_STEPS.items()),
            # the options cursor's next & previous live row for each row, wrapping
            list_('s3k_options_down', [next((row for row in live_rows if row > i + 1), live_rows[0])
                                       for i in range(len(OPTION_ROWS))]),
            list_('s3k_options_up', [next((row for row in reversed(live_rows) if row < i + 1), live_rows[-1])
                                     for i in range(len(OPTION_ROWS))]),
            *self.input_['declarations'],
            *(_broadcast_declaration(id) for id in ['game_init', 'presentation_init', 'stage_load',
                                                   *(['stage_clones'] if self.both or self.multi is not None else []), 'music_start',
                                                   'audio_stop', *sends]),
        ]
        # the multi-zone project's zone choice & the project-wide messages a zone entry sends
        if self.multi is not None:
            self.declarations += [named(id, value) for id, value in MULTI_SCALARS.items()
                                  if id != 's3k_ddz_entry' or self.holds_ddz]
            self.declarations += [_broadcast_declaration(id) for id in [*MULTI_MESSAGES, *ZONE_STARTS]]
        self.declarations += self.air['declarations']
        self.procedures = [*self.input_['procedures'], *self.air['procedures']]
        # the characters' mode & the sidekick's shared state, its tick & spawn
        if self.chars:
            share = game_part(self.c)
            self.declarations += share['declarations']
            self.procedures += share['procedures']

    # the look offset on the followed camera, clamped, then the zone's fragment (its shake on the drawn camera, its
    # counters)
    def _camera_settle(self):
        look = V.s3k_look_offset * V.s3k_gravity if self.reverse else V.s3k_look_offset
        return [V.camera_y.set(V.s3k_camera_follow_y + look), call('camera_limits'),
                self.z['cameraTick'](self.c)]

    # the camera's clamp, reset & tick, alive & dead
    def _camera(self):
        z, c = self.z, self.c
        # the drawn & native cameras share bounds; while the follow runs (s3k_cam_easing) a bound past the drawn camera
        # draws it there 2 px a tick, as Do_ResizeEvents raises Camera_max_Y_pos, since the drawn camera leads the native
        # one & a bound at once would pop it. the native camera & kill_y take a bound at once; the zone's lock pins both
        rise_to, drop_to = V.s3k_cam_from_y + 2, V.s3k_cam_from_y - 2
        right_to, left_to = V.s3k_cam_from_x + 2, V.s3k_cam_from_x - 2
        self.proc('camera_limits', [
            when(V.camera_x < V.s3k_cam_min_x, [
                when(V.s3k_cam_easing & (right_to < V.s3k_cam_min_x),
                     [when(V.camera_x < right_to, [V.camera_x.set(right_to)])], else_=[V.camera_x.set(V.s3k_cam_min_x)]),
            ]),
            when(V.camera_x > V.s3k_cam_max_x, [
                when(V.s3k_cam_easing & (left_to > V.s3k_cam_max_x),
                     [when(V.camera_x > left_to, [V.camera_x.set(left_to)])], else_=[V.camera_x.set(V.s3k_cam_max_x)]),
            ]),
            when(V.camera_y > V.s3k_cam_max_y, [
                when(V.s3k_cam_easing & (drop_to > V.s3k_cam_max_y),
                     [when(V.camera_y > drop_to, [V.camera_y.set(drop_to)])], else_=[V.camera_y.set(V.s3k_cam_max_y)]),
            ]),
            when(V.camera_y < V.s3k_cam_min_y, [
                when(V.s3k_cam_easing & (rise_to < V.s3k_cam_min_y),
                     [when(V.camera_y < rise_to, [V.camera_y.set(rise_to)])], else_=[V.camera_y.set(V.s3k_cam_min_y)]),
            ]),
            when(V.camera_native_x < V.s3k_cam_min_x, [V.camera_native_x.set(V.s3k_cam_min_x)]),
            when(V.camera_native_x > V.s3k_cam_max_x, [V.camera_native_x.set(V.s3k_cam_max_x)]),
            when(V.camera_native_y > V.s3k_cam_max_y, [V.camera_native_y.set(V.s3k_cam_max_y)]),
            when(V.camera_native_y < V.s3k_cam_min_y, [V.camera_native_y.set(V.s3k_cam_min_y)]),
            z['cameraLock'](c),
            # the bottom bound s3k_cam_min_y is the camera centre at Camera_max_Y_pos (engine/core/animate.py cy, $70 under
            # the view top), so the line $E0 under that top sits $70 under the bound; a wrapping act's unbounded camera
            # never kills
            V.kill_y.set(V.s3k_cam_min_y - 0x70) if self.opted('killFromBound') else [],
        ])
        # start, restart & respawn re-centre the camera on sonic, bounds taken at once; the zone's fragment follows (an
        # opening palette re-derived from the new camera)
        offset = self.view['cameraGroundOffset']
        if self.reverse:
            offset = V.s3k_gravity * offset
        self.proc('camera_reset', [
            V.s3k_cam_easing.set(0), V.camera_lead.set(0), V.camera_fall_lead.set(0), V.camera_x.set(V.player_x),
            V.camera_y.set(V.player_y + offset), native_reset(self.reverse), call('camera_limits'),
            V.s3k_camera_follow_y.set(V.camera_y), V.s3k_look_state.set(0), V.s3k_look_ticks.set(0),
            V.s3k_look_offset.set(0),
            z['cameraReset'](c), V.camera_shown_lead.set(V.camera_x - V.player_x),
        ])
        # the drawn camera looks ahead (the lead, the fall lead, the dead zone & the look); the native one sits on sonic
        self.proc('camera_tick', [
            V.s3k_cam_easing.set(1), V.s3k_cam_from_x.set(V.camera_x), V.s3k_cam_from_y.set(V.camera_y),
            native_follow(self.reverse), *_camera_follows(self.view, self.reverse),
            V.camera_y.set(V.s3k_camera_follow_y), call('camera_limits'), V.s3k_camera_follow_y.set(V.camera_y),
            self._camera_settle(), V.s3k_cam_easing.set(0), V.camera_shown_lead.set(V.camera_x - V.player_x),
        ])
        # Scroll_lock while sonic is dead: the follow stops, but the zone's fragment still runs each tick (its shakes read
        # 0 then, as ShakeScreen_Setup writes 0 for routine 6 on, & its counters keep going), so the settle recomputes
        # the unshaken camera from the frozen follow first
        self.proc('camera_dead_tick', self._camera_settle())

    # waterOff: Water_flag clear skips Handle_Onscreen_Water_Height (the line stays where it stopped, s3k_water_y, which
    # a zone may still read, as AIZ2_ApplyDeform reads Water_level), Sonic_Water (the physics' surface goes far below
    # the map, so no entry, splash or water speeds) & the water palette (nothing drawn wet)
    def _water_tick(self):
        water_off_tick = [
            V.s3k_water_shifted.set(0), V.s3k_water_visual_y.set(FAR_BELOW), L.water_surface.replace(1, FAR_BELOW),
        ]
        if self.opted('waterOff'):
            self.proc('s3k_water_tick', [when(V.s3k_water_off, water_off_tick, else_=self.z['waterTick'](self.c))])
        else:
            self.proc('s3k_water_tick', self.z['waterTick'](self.c))

    # the key layout's apply & on turbowarp the stored options' load & save
    def _options(self):
        layout = [
            V['s3k_key_' + action].set(L.s3k_key_layouts[(V.opt_keys - 1) * len(KEY_ACTIONS) + (i + 1)])
            for i, action in enumerate(KEY_ACTIONS)
        ]
        self.proc('s3k_keys_apply', [*layout, self._reset_input()])
        # turbowarp keeps the options in local storage (namespace msis3, shared by every zone's project on one site), one
        # key per option named after its variable plus options_version; the s3k_key_ variables are rebuilt from opt_keys
        # * a stored value loads only when it is one the option can take, else the default stays; it loads as stored,
        # so a value keeps the type it was saved with
        if self.tw:
            stored = [*(OPTION_ROWS[row - 1] for row in self.live_rows), 'opt_music_last']
            raw = V.s3k_options_raw
            self.proc('s3k_options_load', [
                storage.namespace('msis3'),
                when(storage.get('options_version').eq(1),
                     [[V.s3k_options_raw.set(storage.get(id)),
                       # a muted effects channel also muted speech before voice had its own level
                       when(V.sfx_volume.eq(0) & raw.eq(''), [V.voice_volume.set(0)]) if id == 'voice_volume' else [],
                       when(_stored_option_valid(id, raw), [V[id].set(raw)])] for id in stored]),
            ])
            self.proc('s3k_options_save', [[storage.set(id, V[id]) for id in stored], storage.set('options_version', 1)])
        self.save = call('s3k_options_save') if self.tw else []
        if self.chars and self.tw:
            self._character_storage()

    # a characters build keeps the title's mode under its own key, saved on each change & loaded after the options when
    # it holds a mode, through its own s3k_character_raw so the options' scratch keeps its last value
    # * the flag's load runs after a tape's tick-1 preset, so only an empty store (observe's default) keeps the preset
    def _character_storage(self):
        raw = V.s3k_character_raw
        modes = [raw.eq(mode) for mode in MODE.values()]
        self.proc('s3k_character_load', [
            raw.set(storage.get(STORAGE_KEY)), when(_any(modes), [V.s3k_character.set(raw)]),
        ])
        self.proc('s3k_character_save', [storage.set(STORAGE_KEY, V.s3k_character)])

    def _look_tick(self):
        standing_still = _all([
            V.grounded, V.obj_player_pose.eq(''), abs_(V.ground_speed) < 0.1, V.input_axis.eq(0),
            abs_(V.surface_angle) < 45, ~V.rolling, V.spin_charge.eq(0), ~V.hurt_active, ~V.obj_controlled,
            ~V.s3k_boss_camera_lock,
        ])
        self.proc('s3k_look_tick', [
            when(standing_still, [
                when(held('down'), _look(2), else_=[when(held('up'), _look(1), else_=_look_settle())]),
            ], else_=_look_settle()),
            when((V.s3k_look_state > 0) & ~(V.s3k_look_ticks < 60), [
                when(V.s3k_look_state.eq(1), [
                    V.s3k_look_offset.change(2), when(V.s3k_look_offset > 96, [V.s3k_look_offset.set(96)]),
                ], else_=[
                    V.s3k_look_offset.change(-2), when(V.s3k_look_offset < -96, [V.s3k_look_offset.set(-96)]),
                ]),
            ], else_=[
                when(V.s3k_look_offset > 0, [
                    V.s3k_look_offset.change(-2), when(V.s3k_look_offset < 0, [V.s3k_look_offset.set(0)]),
                ], else_=[
                    when(V.s3k_look_offset < 0, [
                        V.s3k_look_offset.change(2), when(V.s3k_look_offset > 0, [V.s3k_look_offset.set(0)]),
                    ]),
                ]),
            ]),
            when(V.s3k_boss_camera_lock, [V.s3k_look_offset.set(0)]),
        ])

    # load the live act's size, camera clamp, start, water and object rows, then the zone's own
    def _act_load(self, act):
        data = self.act_data[act]
        width = data['widthChunks'] * 128
        height = data['height']
        x, y = data['start']
        wrap = js_truthy(keyed(self.manifest['acts'], act).get('wrap'))
        return [
            V.stage_length.set(width), V.s3k_width_chunks.set(data['widthChunks']), V.s3k_width_px.set(width),
            V.s3k_height_px.set(height),
            # a wrapping act's camera has no y bounds
            V.s3k_cam_min_x.set(self.half), V.s3k_cam_max_x.set(width - self.half),
            V.s3k_cam_min_y.set(-NEVER if wrap else 180 - height), V.s3k_cam_max_y.set(NEVER if wrap else -180),
            V.checkpoint_x.set(x), V.checkpoint_y.set(y), L.water_right.replace(1, width),
            L.water_surface.replace(1, data['water']),
            V.s3k_wrap_px.set(height if wrap else NEVER) if self.wraps else [],
            V.kill_y.set(-NEVER if wrap else -(height + 128)) if self.act_kill else [],
            V.s3k_act_shown.set(self.maps[act]['shown']) if self.variant else [],
            *self.z['loadExtra'](self.c, act),
            V.obj_row_start.set(data['rows']['start']), V.obj_row_count.set(data['rows']['count']),
        ]

    # the act load & a wrapping act's wrap
    def _act_loads(self):
        acts = self.acts
        # an act starts w/o the 100 & 200 ring lives taken & w/o a saved clock
        self.proc('s3k_load_act', [
            dispatch_act(acts, self._act_load),
            V.s3k_life_flags.set(0), V.s3k_checkpoint_timer.set(0),
        ])
        # a wrapping act moves sonic's y & everything the engine keeps in his frame by its height once he leaves the
        # map's top or bottom edge; the display-rate blend's 96 px snap draws that tick unblended
        if self.wraps:
            wrap_hfr = self.lock_on and self.view['interpolated']

            def wrap_shift(dy):
                prev = [V['hfr_prev_' + id].change(dy) for id in ('player_y', 'camera_y', 'target_y')] if wrap_hfr else []
                return [*_shift(0, dy, False), *prev]

            # the lock-on mask maps the exact bottom seam to the top for both players
            bottom = 0 - V.s3k_wrap_px
            below = ~(V.player_y > bottom) if self.lock_on else V.player_y < bottom
            body = [
                when(below, wrap_shift(V.s3k_wrap_px)),
                when(V.player_y > 0, wrap_shift(0 - V.s3k_wrap_px)),
            ]
            wrap_acts = [act for act in acts if js_truthy(keyed(self.manifest['acts'], act).get('wrap'))]

            def for_wrap(body):
                if len(wrap_acts) == len(acts):
                    return body
                return [when(_any(V.s3k_act.eq(act) for act in wrap_acts), body)]

            self.proc('s3k_wrap_tick', for_wrap(body))
            # a characters build's sidekick crosses the seam on his own, inside the swap (engine/player/sidekick.py)
            if self.chars:
                p2_ids = ['player_y', 'previous_y', *(['hfr_prev_s3k_p2_player_y'] if wrap_hfr else [])]
                self.proc('s3k_p2_wrap_tick', for_wrap([
                    when(below, [V[id].change(V.s3k_wrap_px) for id in p2_ids]),
                    when(V.player_y > 0, [V[id].change(0 - V.s3k_wrap_px) for id in p2_ids]),
                ]))

    def _reset_input(self):
        return call('s3k_input_reset') if self.lock_on else []

    def _clear_form(self):
        return super_forms.clear() if self.lock_on else []

    # the opt-ins' scalars as Level leaves them, ahead of the act's load & the resets, so the zone's loadExtra &
    # cameraReset may write them for the stage (a held, locked opening w/o the hud): no hold, the controls open, the
    # hud & clock on (Level sets Level_started_flag & Update_HUD_timer 1) & no card
    def _stage_resets(self):
        opted = self.opted
        # a poll that ran locked zeroed the held keys, so they are read again before physics_reset records them: a key
        # held through the lock into the stage is no press on its first tick (engine/NOTES.md#create_game)
        lock_open = [when(~V.s3k_ctrl_jump.eq(-1), [call('s3k_input_poll')]),
                     V.s3k_ctrl_locked.set(0)] if opted('controlLock') else []
        return [
            self._reset_input(),
            V.s3k_player_hold.set(0) if opted('playerHold') else [],
            [V.s3k_boost_fx_age.set(99), V.s3k_boost_fx_was.set(0),
             V.s3k_shake_x.set(0), V.s3k_shake_y.set(0)] if self.lock_on else [],
            lock_open,
            [V.s3k_level_started.set(1), V.s3k_hud_timer.set(1)] if opted('levelStarted') else [],
            V.s3k_card_at.set(CARD_NONE) if opted('titleCard') else [],
            # waterOff: the water on again w/ its surface where the line stopped (CheckLevelForWater; the act's load or
            # the checkpoint's record then moves it)
            when(V.s3k_water_off, [V.s3k_water_off.set(0), L.water_surface.replace(1, V.s3k_water_y)])
            if opted('waterOff') else [],
            # autoscroll: no scroll or loop (Special_events_routine 0)
            [V.s3k_autoscroll.set(0), V.s3k_repeat_offset.set(0), V.s3k_loop_total.set(0), V.s3k_scroll_lead.set(0)]
            if opted('autoscroll') else [],
            # the air full & no bubbles (Sonic_Init's air_left, Level's object ram)
            call('s3k_air_stage_reset') if self.wet else [],
            # gradualBounds: no gradual bound (the level's objects reload)
            [V[id].set(0) for id in ['s3k_inc_end_x', 's3k_inc_end_x_ticks', 's3k_inc_end_y', 's3k_inc_end_y_ticks']]
            if opted('gradualBounds') else [],
        ]

    # a stage's start & a death's restart, w/ the checkpoint's record & the act swap where the zone opts in
    def _stage(self):
        opted, has = self.opted, self.has
        stage_resets = self._stage_resets()
        # a restart keeps the current act & the lives; only the title picks the act, and a new game (progress.py) the
        # lives; in the multi-zone project only a zone entry's own stage shows the entered zone's title card
        # * a fresh load silences every sound on every sprite, as Level's new track (zPlayMusic_DoFade's zStopAllSound)
        # wipes the driver's sfx tracks; the music changes in play stop only the music sprite's own (engine/presentation/audio.py)
        begin = [
            V.s3k_zone_card.set(0) if self.multi is not None else [], block('sound_stopallsounds'), *stage_resets,
            # clear the previous flight or glide before a switch to sonic skips the character reset
            call('s3k_char_clear') if self.lock_on and self.chars else [],
            # the picked mode's character, sidekick & jump (engine/player/characters.py stage_start)
            stage_start() if self.chars else [],
            V.s3k_sidekick.set(0) if self.ddz and self.chars else [],
            V.s3k_map_pending.set(0) if has(3) else [],
            call('s3k_load_act'), self.z['stageStart'](self.c),
            V.s3k_act_shown.set(V.s3k_act) if opted('apparentAct') and not self.variant else [],
            V.stage_ticks.set(0), V.s3k_timer_ticks.set(0), V.presentation_ticks.set(0), V.deaths.set(0),
            V.s3k_respawns.set(0), V.s3k_rng_seed.set(0),
            V.s3k_over.set(0), V.s3k_over_ticks.set(0), V.s3k_time_over.set(0),
            V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0),
            V.s3k_transition_sign.set(0) if has(1) else [], V.s3k_cam_ease.set(0), V.s3k_music_override.set(''),
            V.s3k_checkpoint_plane.set(0), V.s3k_boss_camera_lock.set(0), V.camera_x.set(V.checkpoint_x),
            V.camera_native_x.set(V.checkpoint_x),
            call('s3k_water_tick'), V.s3k_water_shifted.set(0), call('physics_reset'), call('objects_reset'),
            call('s3k_checkpoint_save') if opted('checkpointAct') else [], self.sidekick_spawn(),
            V.mode.set('play'), V.pending_load.set(1),
        ]
        self._stage_entry(begin)
        if has(3):
            self._map_transfer()
        # the level restart after a death's hold (engine/player/physics.py s3k_dead_tick) or a TIME OVER's continue: back at the
        # checkpoint w/ its saved clock & no rings, the objects following s3k_respawns. Load_Starpost_Settings loads
        # Saved_timer at frame 59 & clock_tick counts once more this tick, so it is set a tick short (0 w/o a checkpoint)
        # * it drops an act clear under way (s3k_transition_clear), clears Time_over_flag, silences every sound &
        # restarts the act track (Restore_LevelMusic); the opt-ins' scalars go back as Level leaves them
        self.proc('s3k_dead_respawn', [
            block('sound_stopallsounds'), *stage_resets, call('s3k_transition_clear'), V.s3k_dead.set(0),
            V.s3k_time_over.set(0), V.s3k_life_flags.set(0), V.s3k_rng_seed.set(0),
            V.s3k_timer_ticks.set(floor(V.s3k_checkpoint_timer / 60) * 60 - 1),
            when(V.s3k_timer_ticks < 0, [V.s3k_timer_ticks.set(0)]),
            broadcast('music_start'),
            call('physics_reset'), V.invulnerable_ticks.set(60), V.s3k_respawns.change(1),
            call('s3k_object_respawn_sync'), self.sidekick_spawn(),
            V.hfr_fresh.set(V.hfr_tick + 1) if self.lock_on and self.view['interpolated'] else [],
        ])
        # a death restarts the level (loc_1257C sets Restart_level_flag & LevelLoop goes back through Level), which drops
        # an act clear under way, so the respawn (s3k_dead_respawn) comes back w/o the sign, results or switch armed
        # * under checkpointAct the restart also reloads the checkpoint's record before the respawn's clock, music &
        # reset read it
        self.proc('s3k_transition_clear', [
            V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), V.s3k_transition_sign.set(0) if has(1) else [],
            call('s3k_checkpoint_load') if opted('checkpointAct') else [],
        ])
        if opted('checkpointAct'):
            self._checkpoint()
        # * only a build holding both acts has the act swap, and it goes from act 1 to act 2
        if opted('actSwap') and self.both:
            self._act_swap()

    def _allowed(self, zone_id):
        return route_allowed(zone_id, V.s3k_character if self.chars else MODE['sonic'], V.s3k_emeralds)

    def _resolve_map(self):
        if self.zone_id == 'sky-sanctuary':
            return [V.s3k_act.set(1), when(V.s3k_character.eq(MODE['knuckles']), [V.s3k_act.set(2)]) if self.chars else []]
        if self.ddz:
            return [V.s3k_act.set(1)]
        if self.has(3):
            return [when(~_any(V.s3k_act.eq(act) for act in self.public), [V.s3k_act.set(self.public[0])])]
        return []

    # a fresh chase spends its entry once. a paid pause restart stays in the current chase
    def _stage_entry(self, begin):
        start = [*self._resolve_map(), *begin]
        if self.ddz:
            self.proc('s3k_chase_start', [when(V.s3k_ddz_active.eq(1) & self._allowed(self.zone_id), start)])
            self.proc('begin_stage', [
                when(V.s3k_ddz_entry.eq(1) & self._allowed(self.zone_id), [
                    V.s3k_ddz_active.set(1), V.s3k_ddz_entry.set(0), call('s3k_chase_start'),
                ], else_=[
                    V.s3k_ddz_active.set(0), V.s3k_ddz_entry.set(0), V.mode.set('title'), V.pending_load.set(0),
                ]),
            ])
        elif self.zone_id == 'death-egg':
            self.proc('begin_stage', [when(self._allowed(self.zone_id), start, else_=[V.mode.set('title')])])
        else:
            self.proc('begin_stage', start)

    # a private arena replaces its checkpoint but keeps this act's rings, awards, elapsed time and collected giant rings
    def _map_transfer(self):
        target = self.maps[2]['nextAct']
        modes = self.maps[target]['modes']
        allowed = _any(V.s3k_character.eq(mode) for mode in modes) if self.chars else V.mode.eq('play')
        self.can_transfer = V.s3k_act.eq(2) & allowed
        self.proc('s3k_next_map', [
            when(self.can_transfer & V.mode.eq('play') & V.s3k_dead.eq(0), [V.s3k_map_pending.set(target)]),
        ])
        self.proc('s3k_enter_map', [
            V.s3k_map_pending.set(0), V.s3k_map_rings.set(V.rings), V.s3k_map_life_flags.set(V.s3k_life_flags),
            *self._stage_resets(), V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0),
            V.s3k_transition_sign.set(0) if self.has(1) else [], V.s3k_transition_ticks.set(0),
            V.s3k_boss_camera_lock.set(0), V.s3k_cam_ease.set(0), V.s3k_music_override.set(''),
            V.obj_controlled.set(0), V.obj_boss_controlled.set(0), V.move_lock.set(0), V.s3k_ring_hold.set(0),
            V.s3k_checkpoint_plane.set(0), V.checkpoint_facing.set(1), V.s3k_collision_plane.set(0),
            V.obj_checkpoint_number.set(0), V.obj_checkpoint_priority.set(0),
            V.s3k_act.set(target), call('s3k_load_act'), self.z['mapStart'](self.c),
            V.camera_x.set(V.checkpoint_x), V.camera_native_x.set(V.checkpoint_x),
            call('s3k_water_tick'), call('physics_reset'), V.rings.set(V.s3k_map_rings),
            V.s3k_life_flags.set(V.s3k_map_life_flags), V.s3k_checkpoint_timer.set(V.s3k_timer_ticks),
            call('objects_reset'), call('s3k_checkpoint_save'), self.sidekick_spawn(), V.pending_load.set(1),
        ])

    # a characters build's sidekick (re)spawn at a stage start & a respawn (engine/player/sidekick.py spawn)
    def sidekick_spawn(self):
        return when(V.s3k_sidekick > 0, [call('s3k_sidekick_spawn')]) if self.chars else []

    # checkpointAct's save & load of the checkpoint's record
    def _checkpoint(self):
        opted = self.opted
        # Save_Level_Data, run on the tick the checkpoint moves (a star post, or an act load's start); a zone whose load
        # must keep an earlier act's checkpoint (AIZ1BGE_Finish) puts checkpoint_x & _y back after it
        self.proc('s3k_checkpoint_save', [
            V.s3k_saved_x.set(V.checkpoint_x), V.s3k_saved_y.set(V.checkpoint_y), V.s3k_saved_act.set(V.s3k_act),
            V.s3k_saved_shown.set(V.s3k_act_shown) if opted('apparentAct') else [],
            V.s3k_saved_cam_min_y.set(V.s3k_cam_min_y), V.s3k_saved_water.set(V.s3k_water_y),
            V.s3k_saved_timer.set(V.s3k_checkpoint_timer), V.s3k_saved_priority.set(V.obj_checkpoint_priority),
            V.s3k_saved_number.set(V.obj_checkpoint_number),
            [V.s3k_saved_plane.set(V.s3k_checkpoint_plane), V.s3k_saved_facing.set(V.checkpoint_facing)]
            if self.lock_on else [],
            self.z['checkpointSave'](self.c) if self.opted('checkpointSave') else [],
        ])
        # maps with their own saved environment must restore it before objects_reset probes or spawns anything
        restore_first = self.lock_on or opted('checkpointLoad')
        restore_post = [V.obj_checkpoint_priority.set(V.s3k_saved_priority), V.obj_checkpoint_number.set(V.s3k_saved_number)]
        self.proc('s3k_checkpoint_load', [
            when(~V.s3k_act.eq(V.s3k_saved_act), [
                V.s3k_act.set(V.s3k_saved_act), call('s3k_load_act'),
                [] if restore_first else call('objects_reset'),
                V.checkpoint_x.set(V.s3k_saved_x), V.checkpoint_y.set(V.s3k_saved_y),
                V.s3k_checkpoint_timer.set(V.s3k_saved_timer), restore_post, V.pending_load.set(1),
            ]) if self.both else [],
            V.s3k_act_shown.set(V.s3k_saved_shown) if opted('apparentAct') else [],
            V.s3k_cam_min_y.set(V.s3k_saved_cam_min_y), V.s3k_water_y.set(V.s3k_saved_water),
            L.water_surface.replace(1, V.s3k_saved_water),
            [V.s3k_checkpoint_plane.set(V.s3k_saved_plane), V.checkpoint_facing.set(V.s3k_saved_facing),
             V.s3k_collision_plane.set(V.s3k_saved_plane)] if self.lock_on else [],
            self.z['checkpointLoad'](self.c) if opted('checkpointLoad') else [],
            when(V.pending_load, [
                V.s3k_restoring_post.set(1) if self.lock_on else [],
                call('objects_reset'),
                V.s3k_restoring_post.set(0) if self.lock_on else [],
                restore_post,
            ]) if self.both and restore_first else [],
        ])

    # actSwap: AIZ1BGE_Finish loads act 2's map under the run & moves players & camera by the manifest's actShift;
    # act 2's rows load fresh while the run & music carry on, and the checkpoint & priorities the load clears come back
    # the same tick. detail: engine/NOTES.md#actSwap
    def _act_swap(self):
        shift = self.manifest.get('actShift')
        if not js_truthy(shift):
            raise ValueError('actSwap needs the manifest actShift')
        self.declarations += [named(_swap_stash(id)) for id in SWAP_KEPT]
        shift_y = shift.get('y')
        self.proc('s3k_act_swap', [
            [V[_swap_stash(id)].set(V[id]) for id in SWAP_KEPT],
            V.s3k_act.set(2), call('s3k_load_act'), shift_frame(shift['x'], 0 if shift_y is None else shift_y),
            call('objects_reset'),
            [V[id].set(V[_swap_stash(id)]) for id in SWAP_KEPT],
            self.z['actSwap'](self.c),
        ])

    # the issuer's successor can be anywhere in a held subset, or absent
    def _successor(self):
        successor, multi = self.route['successor'], self.multi
        self.enters_next = multi is not None and successor in multi['zones']
        self.enter_next = []
        if self.enters_next:
            position = multi['zones'].index(successor) + 1
            self.enter_next = [
                self._clear_form(),
                V.s3k_ddz_entry.set(1) if successor == 'doomsday' else [],
                V.s3k_zone_index.set(add(position, 0)), V.s3k_zone_act.set(add(1, 0)), V.s3k_zone_carry.set(1),
                broadcast('s3k_zone_enter'),
            ]
        if self.route['terminalModes']:
            self.proc('s3k_ending_start', [
                self._clear_form(), self._reset_input(),
                V.s3k_code.set(''), L.s3k_code_out.clear(), V.s3k_transition_lock.set(0), V.s3k_transition_state.set(0),
                V.s3k_ddz_active.set(0) if self.ddz else [], block('sound_stopallsounds'),
                V.mode.set('ending'), self.z['endingStart'](self.c) if self.opted('endingStart') else [
                    V.mode.set('clear'), V.clear_ticks.set(0), broadcast('audio_stop')],
            ])

    def _finish_zone(self, exit_blocks):
        successor = self.route['successor']
        if successor is None:
            return [call('s3k_ending_start')]
        if self.route['terminalModes']:
            exit_blocks = [when(self._allowed(successor), exit_blocks, else_=[call('s3k_ending_start')])]
        if self.has(3):
            # only the private arena can complete death egg. knuckles skips the lava reef arena
            if self.zone_id == 'death-egg':
                exit_blocks = [when(V.s3k_act.eq(3), exit_blocks)]
            exit_blocks = [when(self.can_transfer, [call('s3k_next_map')], else_=exit_blocks)]
        return exit_blocks

    # the zone's clear, the next held zone's entry, the act clear & the results' start
    def _clears(self):
        z, c = self.z, self.c
        self.shown_variable = act_shown(z.get('apparentAct'))
        self._successor()
        panel = [self._clear_form(), V.mode.set('clear'), V.clear_ticks.set(0), broadcast('audio_stop')]
        complete = self._finish_zone([*panel, [] if self.standalone else call('s3k_code_encode')])
        self.proc('stage_clear', [
            for_act(self.acts, self.last_act, complete, panel, self.shown_variable),
        ])
        if self.opted('startNewLevel'):
            advance = self._finish_zone(self.enter_next) if self.enters_next else [call('stage_clear')]
            if self.has(3):
                advance = [when(V.s3k_act > 1, advance)]
            self.proc('s3k_start_new_level', advance)
        self.proc('s3k_act_clear', [
            self._clear_form(),
            V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(0),
            z['actClear'](c),
        ])
        # Obj_LevelResultsInit: the time bonus is TimeBonus entry min(seconds / 30, 7), or a flat 100,000 once the clock
        # reads 9:59 (where it stops), and the ring bonus is 100 a ring
        self.proc('s3k_results_start', [
            self._clear_form(),
            V.s3k_transition_state.set(2), V.s3k_transition_ticks.set(0), V.s3k_results_wait.set(0),
            V.s3k_results_total.set(0), V.s3k_results_rank.set(0),
            V.s3k_results_time.set(L.s3k_results_time_bonus[floor(V.s3k_timer_ticks / 1800) + 1]),
            when(V.s3k_timer_ticks > 7 * 1800 - 1, [V.s3k_results_time.set(L.s3k_results_time_bonus[8])]),
            when(~(V.s3k_timer_ticks < NINE_FIFTY_NINE), [V.s3k_results_time.set(100000)]),
            V.s3k_results_ring.set(V.rings * 100),
        ])
        self.procedures += z['afterResultsStart'](c)

    # the act clear's tick (the sign, the results & the zone's own) & the locked player through it
    def _transition(self):
        z, c = self.z, self.c
        rank = _results_rank()
        # Process_Sprites only draws Obj_LevelResults under a dead player (routine 6 & up), so the results & their ticks
        # stand still through his fall & a GAME / TIME OVER: no tally or act switch behind the panel. a drowning one
        # (routine $C, s3k_dead -1) still runs them
        results, dead = V.s3k_transition_state.eq(2), V.s3k_dead > 0
        self.proc('s3k_transition_tick', [
            when(~(results & dead), [V.s3k_transition_ticks.change(1)]),
            z['transitionSign'](c),
            when(results & ~dead, [
                # Obj_EndSignResults & Set_PlayerEndingPose: the results start once sonic stands, w/ his speed cleared &
                # controls locked, breathing from the stand's first frame
                when(V.s3k_transition_lock.eq(0), [
                    V.s3k_transition_ticks.set(0), when(V.grounded, [
                        V.s3k_transition_lock.set(1), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
                        V.rolling.set(0), V.spin_charge.set(0), V.skid_active.set(0), V.player_pose.set('idle'),
                        V.s3k_idle_ticks.set(0),
                    ]),
                ], else_=[
                    # Obj_LevelResultsWait: act-complete 71 ticks in; after 6 s each bonus pays 100 a tick w/ sfx_Switch
                    # every 4th frame; "Reset air for Hydrocity": air_left 30 as the jingle starts, w/o
                    # Player_ResetAirTimer's music
                    when(V.s3k_transition_ticks.eq(RESULTS_JINGLE), [
                        V.s3k_music_once_name.set('act-complete'), broadcast('music_once'),
                        V.s3k_air_left.set(AIR_FULL) if self.wet else [],
                        V.s3k_sidekick_air_left.set(AIR_FULL) if self.wet and self.chars else [],
                    ]),
                    when(V.s3k_transition_ticks > 360, [
                        when((V.s3k_results_time > 0) | (V.s3k_results_ring > 0), [
                            _pay('s3k_results_time'), _pay('s3k_results_ring'),
                            when((V.s3k_transition_ticks % 4).eq(0), [broadcast('sfx_switch')]),
                        ], else_=[
                            # loc_2CF90 rings sfx_Register as the tally empties, then holds 90 ticks
                            V.s3k_results_wait.change(1),
                            when(V.s3k_results_wait.eq(1), [*rank, broadcast('sfx_register')]),
                            # the act clears here unless the zone moves on (hydrocity: act 1 switches to act 2)
                            when(V.s3k_results_wait > 90, [z['resultsDone'](c, [
                                V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), call('stage_clear'),
                            ])]),
                        ]),
                    ]),
                ]),
            ]),
            z['transitionTail'](c),
        ])
        # the locked player through the results & anything the zone's transition carries him through
        hold = [V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.player_pose.set('idle')]
        # he keeps his stand, so nothing is cleared
        self.proc('s3k_transition_player', carried_tick(z['transitionPlayer'](c, hold), clear=False))

    # Obj_IncLevEndXGradual, Obj_DecLevStartYGradual & Obj_IncLevEndYGradual: each bound moves by the whole part of a
    # speed that gains $4000 (right & top) or $8000 (bottom) a tick until it reaches its target, the act's size unless
    # easeTargets gives Change_Act2Sizes' own (a bound past its target snaps to it, as the objects' compares do)
    def _ease_tick(self):
        z = self.z
        targets = z['easeTargets'](self.c) if z.get('easeTargets') is not None else None
        targets = {} if targets is None else targets
        for field in targets:
            if field not in _ease_defaults(self.half):
                raise ValueError('Unknown easeTargets field ' + field)
        if not self.has(2):
            return

        def ease_to(field):
            target = targets.get(field)
            return _ease_defaults(self.half)[field]() if target is None else target

        self.proc('s3k_cam_ease_tick', [
            V.s3k_cam_max_x.change(floor(V.s3k_cam_ease / 4)),
            when(V.s3k_cam_max_x > ease_to('maxX'), [V.s3k_cam_max_x.set(ease_to('maxX'))]),
            V.s3k_cam_max_y.change(floor(V.s3k_cam_ease / 4)),
            when(V.s3k_cam_max_y > ease_to('maxY'), [V.s3k_cam_max_y.set(ease_to('maxY'))]),
            # never pull a deeper bottom bound (e.g. AIZ2 routine 6's -1696) back up toward ease_to('minY')
            when(V.s3k_cam_min_y > ease_to('minY'), [
                V.s3k_cam_min_y.change(0 - floor(V.s3k_cam_ease / 2)),
                when(V.s3k_cam_min_y < ease_to('minY'), [V.s3k_cam_min_y.set(ease_to('minY'))]),
            ]),
            V.s3k_cam_ease.change(1),
            when(V.s3k_cam_max_x.eq(ease_to('maxX')) & V.s3k_cam_max_y.eq(ease_to('maxY'))
                 & ~(V.s3k_cam_min_y > ease_to('minY')), [V.s3k_cam_ease.set(0)]),
        ])

    # gradualBounds: Obj_IncLevEndXGradual & Obj_IncLevEndYGradual: a target the zone writes in s3k_inc_end_x (a camera
    # centre) or s3k_inc_end_y (a bottom bound) draws that bound to it at an accelerating speed
    # detail: engine/NOTES.md#gradualBounds
    def _gradual_bounds(self):
        # * a target is a nonzero camera value (x > 0, y < 0), so 0 means none; a target rewritten while one runs keeps
        # its speed
        self.proc('s3k_inc_end_tick', [
            when(V.s3k_inc_end_x > 0, [
                V.s3k_inc_end_x_ticks.change(1), V.s3k_cam_max_x.change(floor(V.s3k_inc_end_x_ticks / 4)),
                when(~(V.s3k_cam_max_x < V.s3k_inc_end_x), [
                    V.s3k_cam_max_x.set(V.s3k_inc_end_x), V.s3k_inc_end_x.set(0), V.s3k_inc_end_x_ticks.set(0),
                ]),
            ]),
            when(V.s3k_inc_end_y < 0, [
                V.s3k_inc_end_y_ticks.change(1), V.s3k_cam_min_y.change(0 - floor(V.s3k_inc_end_y_ticks / 2)),
                when(V.s3k_cam_min_y < V.s3k_inc_end_y, _end_inc_y()),
            ]),
        ])
        # ! the source's ease adds w/o a bound & the object then pulls the overshoot back; here the ease stops on the target
        near_bound_in_air = ~(V.camera_native_y - 8 > V.s3k_cam_min_y) & ~V.grounded
        self.proc('s3k_inc_end_y_ease', [when(V.s3k_inc_end_y < 0, [
            when(near_bound_in_air, [V.s3k_cam_min_y.change(-8)], else_=[V.s3k_cam_min_y.change(-2)]),
            when(~(V.s3k_cam_min_y > V.s3k_inc_end_y), _end_inc_y()),
        ])])

    # autoscroll: AIZ2_DoShipLoop under Scroll_lock, run before objects & players while s3k_autoscroll is 1: the native
    # camera moves speed px & loops the frame & rows back by period at loopAt(), holding sonic & an active partner in
    # $18..$A0 (sub_50318) while leaving fly-in, scripted & parked sidekick states alone
    # detail: engine/NOTES.md#autoscroll
    def _autoscroll(self):
        view = self.view
        speed, period, loop_at, loop_rows = _check_autoscroll(self.z['autoscroll'](self.c))
        if loop_rows:
            self.declarations.append(named('s3k_loop_row'))
        # * the display-rate blend draws a loop unwrapped: the loop moves the recorded previous values by the same period
        shift_rows = [[
            V.s3k_loop_row.set(first), repeat(last - first + 1, [
                L.obj_x.replace(V.s3k_loop_row, L.obj_x[V.s3k_loop_row] - period),
                L.hfr_prev_x.replace(V.s3k_loop_row, L.hfr_prev_x[V.s3k_loop_row] - period) if view['interpolated'] else [],
                V.s3k_loop_row.change(1),
            ]),
        ] for first, last in loop_rows]
        ease, cap = view['cameraLeadEase'], speed - 1
        partner_clamp = when(sidekick.passing(), [_autoscroll_clamp(P2)]) if self.chars else []
        scroll_comment = (
            'Hold both players between 24 and 160 pixels from the left edge. Let Tails fly back in freely.'
            if self.chars else None
        )
        self.procedures.append(procedure('s3k_autoscroll_tick', [
            V.s3k_scroll_lead.set(V.camera_x - V.camera_native_x),
            when(V.s3k_scroll_lead * ease > cap, [V.s3k_scroll_lead.change(-cap)], else_=[
                when(V.s3k_scroll_lead * ease < -cap, [V.s3k_scroll_lead.change(cap)],
                     else_=[V.s3k_scroll_lead.set(V.s3k_scroll_lead * (1 - ease))]),
            ]),
            V.s3k_repeat_offset.set(0),
            when(~(V.camera_native_x - 0xa0 + speed < loop_at()), [
                V.s3k_repeat_offset.set(period), V.s3k_loop_total.change(period), shift_frame(-period, 0),
                [V['hfr_prev_' + id].change(-period)
                 for id in ['camera_x', 'player_x', 'target_x', *(SIDEKICK_FRAME_X[:1] if self.chars else [])]]
                if view['interpolated'] else [],
                shift_rows,
            ]),
            V.camera_native_x.change(speed), V.s3k_cam_min_x.set(V.camera_native_x),
            V.s3k_cam_max_x.set(V.camera_native_x),
            _autoscroll_clamp(V), partner_clamp,
            V.camera_x.set(V.camera_native_x + V.s3k_scroll_lead),
        ], comment=scroll_comment))
        # the bounds hold the native camera; the drawn one keeps its easing lead, and the lead the follow would ease from
        # is where sonic ended the tick
        self.proc('camera_scroll_tick', [
            call('camera_limits'), V.camera_x.set(V.camera_native_x + V.s3k_scroll_lead),
            V.camera_lead.set(V.camera_x - V.player_x), self.z['cameraTick'](self.c),
            V.camera_shown_lead.set(V.camera_x - V.player_x),
        ])

    # up & down move a menu's picked row, wrapping between first & count
    def _step_row(self, id, count, first=1):
        edge = self.edge
        return [
            when(edge('up arrow', 'menu_up_prev'), [V[id].change(-1), when(V[id] < first, [V[id].set(count)])]),
            when(edge('down arrow', 'menu_down_prev'), [V[id].change(1), when(V[id] > count, [V[id].set(first)])]),
        ]

    def _start_choice(self):
        if self.ddz:
            # after the chase, start a fresh campaign without ever treating the earned map as a title destination
            if self.multi:
                for index, zone in enumerate(self.multi['zones'], 1):
                    if selectable_acts(zone) and zone != 'death-egg':
                        return [
                            V.s3k_ddz_entry.set(0), V.s3k_ddz_active.set(0),
                            V.s3k_zone_index.set(add(index, 0)), V.s3k_zone_act.set(add(1, 0)),
                            V.s3k_zone_carry.set(0), broadcast('s3k_zone_enter'),
                        ]
            if 'code' in self.title_rows:
                return [V.mode.set('code_character')] if self.code_character else self.enter_code
            return []
        start = self.begin
        if self.both or self.picker:
            request = V.s3k_act_request
            start = [
                when(~_any(request.eq(act) for act in self.public), [request.set(add(self.public[0], 0))]),
                V.s3k_act.set(request), *self.begin,
            ]
        return [when(self._allowed(self.zone_id), start)] if self.zone_id == 'death-egg' else start

    def _initial_pick(self):
        if self.multi is None:
            return []
        first = next((index for index, zone in enumerate(self.multi['zones'], 1)
                      if selectable_acts(zone) and zone != 'death-egg'), 1)
        own = self.multi['index']
        if self.ddz:
            return V.s3k_zone_pick.set(first)
        if self.zone_id == 'death-egg':
            return when(self._allowed(self.zone_id), [V.s3k_zone_pick.set(own)], else_=[V.s3k_zone_pick.set(first)])
        return V.s3k_zone_pick.set(own)

    # up and down step held positions. a locked destination is skipped in the direction of travel
    def _zone_choices(self, local):
        zones = self.multi['zones']
        pick = V.s3k_zone_pick
        locked, singles = [], {}
        for position, zone in enumerate(zones, 1):
            choices = self.public if position == self.multi['index'] else selectable_acts(zone)
            if not choices:
                locked.append(pick.eq(position))
            elif zone == 'death-egg':
                locked.append(pick.eq(position) & ~self._allowed(zone))
            if len(choices) == 1:
                singles.setdefault(choices[0], []).append(pick.eq(position))
        moves = []
        for key, previous, direction in [('up arrow', 'menu_up_prev', -1), ('down arrow', 'menu_down_prev', 1)]:
            step = [pick.change(direction), when(pick < 1, [pick.set(len(zones))]), when(pick > len(zones), [pick.set(1)])]
            moves.append(when(self.edge(key, previous), [step, [when(_any(locked), step) for _ in locked]]))
        valid = (pick > 0) & (pick < len(zones) + 1) & pick.eq(floor(pick))
        if locked:
            valid = valid & ~_any(locked)
        remote = [V.s3k_zone_index.set(pick), V.s3k_zone_act.set(V.act_row), V.s3k_zone_carry.set(0),
                  broadcast('s3k_zone_enter')]
        return [
            *moves,
            [when(_any(matches), [V.act_row.set(act)]) for act, matches in singles.items()],
            when(V.confirm_edge & valid, [when(pick.eq(self.multi['index']), local, else_=remote)]),
        ]

    def _act_menu(self):
        if not self.picker:
            return []
        edge = self.edge
        local = [V.s3k_act_request.set(V.act_row), V.s3k_act.set(V.act_row), *self.begin]
        return when(V.mode_at_tick.eq('acts'), [
            when(edge('left arrow', 'menu_left_prev') | edge('right arrow', 'menu_right_prev'),
                 [V.act_row.set(3 - V.act_row)]),
            when(~V.act_row.eq(2), [V.act_row.set(1)]),
            self._zone_choices(local) if self.multi is not None else when(V.confirm_edge, local),
            when(edge('x', 'menu_x_prev') | edge('q', 'menu_q_prev'), [V.mode.set('title')]),
        ])

    # the run's progress (lives, score, emeralds, the panels & the code) & what the menus start or leave by
    def _progress(self):
        view, acts, manifest, both, multi = self.view, self.acts, self.manifest, self.both, self.multi
        self.title_rows = title_rows_for(self.picker, manifest['id'], self.standalone, multi, self.chars)
        # pause Q, act 2's zone-complete panel and GAME OVER leave for the title with the music stopped
        self.to_title = [
            self._clear_form(), self._reset_input(),
            [V.s3k_gravity.set(1), V.s3k_last_gravity.set(1)] if self.reverse else [],
            V.s3k_restoring_post.set(0) if self.lock_on else [],
            V.s3k_ddz_entry.set(0) if self.holds_ddz else [],
            V.s3k_map_pending.set(0) if self.has(3) else [],
            V.s3k_ddz_active.set(0) if self.ddz else [],
            V.mode.set('title'), V.title_row.set(1), V.s3k_act_request.set(0) if self.picker or both else [],
            V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), broadcast('audio_stop'),
        ]
        if self.route['terminalModes']:
            self.proc('s3k_return_title', self.to_title)
        # lives, score lives, emeralds, the game & time over panels and the code hand-off
        progress = self.progress = create_progress(
            view=view, acts=acts, manifest=manifest, both=both, to_title=self.to_title, input_=self.input_,
            multi=multi, standalone=self.standalone, checkpoint_act=self.z.get('checkpointAct', False),
            star_post_hit=self.z.get('starPostHit', False))
        self.declarations += progress['declarations']
        self.procedures += progress['procedures']
        # start takes the act a tape requested before the confirm, else act 1; act select requests its picked act
        self.begin = [*progress['fragments']['newGame'], call('begin_stage')]
        # under apparentAct a restart (the pause's RESTART, the clear panel's play again) replays the shown act, so one
        # in AIZ's apparent act 1 on act 2's map goes back to act 1 rather than to act 2's start past the fight
        self.shown_act = V.s3k_act.set(V.s3k_act_shown) if self.opted('apparentAct') and both else []
        self.enter_code = [V.mode.set('code'), V.s3k_code_slot.set(1), V.s3k_code_shake.set(0), V.s3k_code_hold.set(0)]
        code = self.enter_code
        if self.code_character:
            code = [V.mode.set('code_character')]
            # the web menu already selected a character before launching the native code picker
            if self.view['interpolated']:
                code = [when(V.hfr_web_menu, self.enter_code, else_=code)]
        self.title_actions = {
            'start': self._start_choice(),
            'code': code,
            'acts': [V.mode.set('acts'), V.act_row.set(1), self._initial_pick()],
            'options': [V.options_return.set('title'), V.mode.set('options')],
            'controls': [V.mode.set('controls')],
            # the CHARACTER row takes left & right (_character_row), not the confirm
            'character': [],
        }
        # Poll_Controller makes a press only of a button not held the frame before, and polls through Pause_Loop, so a
        # key held across the resume (jump, boost or down) reads as held, not pressed
        self.resume = [V.mode.set('play'), self._reset_input(), *record_input()]

    # a living sonic's own tick: a boss (or the tails assist) carries him, else a giant ring's hold, a carrier or the
    # transition holds him, else he moves
    def _player_ticks(self):
        # a characters build's tails or knuckles steps his animation after any tick that replaced physics_tick, whose
        # pose seam would have (engine/player/characters.py s3k_char_carried_pose)
        posed = when(~V.s3k_char.eq(0), [call('s3k_char_carried_pose')]) if self.chars else []
        controlled_tick = when(V.obj_controlled, [
            when(V.s3k_transition_lock > 0, [call('s3k_transition_player')], else_=[call('s3k_controlled_tick')]),
            posed,
        ], else_=[call('physics_tick')])
        self.boss_tick = [self.z['bossPlayerTick'](self.c), posed]
        # a characters build's tails assist carries sonic as a boss hold w/ its own tick (engine/player/assist.py hold_tick)
        if self.chars:
            self.boss_tick = when(V.s3k_assist.eq(CARRYING), [call('s3k_assist_hold')], else_=self.boss_tick)
        # playerHold's held sonic stands where the zone puts him, before any carrier; object_control $53 skips
        # Sonic_Modes & Animate_Sonic: his timers count & the water reads where the zone put him
        unheld_tick = controlled_tick
        if self.opted('playerHold'):
            unheld_tick = when(V.s3k_player_hold > 0, [call('s3k_player_hold_tick'), posed], else_=[controlled_tick])
            self.proc('s3k_player_hold_tick', carried_tick([V.vx.set(0), V.vy.set(0)]))
        self.player_tick = when(V.s3k_ring_hold > 0, [call('s3k_ring_hold_tick'), posed], else_=[unheld_tick])

    # a drowning sonic (s3k_dead -1, Sonic routine $C, engine/world/air.py) sinks in place of the living or dead tick; the
    # wrap still carries him
    def _or_sinking(self, tick):
        if not self.wet:
            return tick
        return when(V.s3k_dead < 0, [call('s3k_air_sink'), call('s3k_wrap_tick') if self.wraps else []], else_=[tick])

    # controlLock: Ctrl_1_locked leaves Ctrl_1_logical as it was (0 from the zone's lock), so the gameplay keys read as
    # released all tick, while Poll_Controller's press edges still come from the pad, so the raw keys the poll saw are
    # kept for the next tick's edges (the record); the menus read their own keys & stay live. (poll, record)
    def _control_lock(self):
        if not self.opted('controlLock'):
            return [], []
        lock_poll = when(V.s3k_ctrl_locked, [
            *(V['s3k_ctrl_' + action].set(held(action)) for action in LOCK_KEYS),
            *(V['s3k_held_' + action].set(0) for action in DEFAULT_KEYS),
        ], else_=[V['s3k_ctrl_' + action].set(-1) for action in LOCK_KEYS])
        lock_record = when(~V.s3k_ctrl_jump.eq(-1), [
            V.z_prev.set(V.s3k_ctrl_jump), V.x_prev.set(V.s3k_ctrl_boost), V.down_prev.set(V.s3k_ctrl_down),
        ])
        return lock_poll, lock_record

    # the tick's pause toggle, mute & the title, act select & controls menus
    def _menu_ticks(self):
        edge, title_rows = self.edge, self.title_rows
        return [
            # enter (or Start) pauses & resumes; a fresh pause picks resume and slides its panel in
            # * no pause while sonic is dead or a GAME / TIME OVER panel shows, so a restart can never undo a death
            when(edge('enter', 'enter_prev'), [
                when(V.mode.eq('play'), [
                    when(V.s3k_dead.eq(0) & V.s3k_over.eq(0), [V.mode.set('pause'), V.pause_row.set(1),
                                                               V.menu_anim.set(0), self._reset_input()]),
                ], else_=[when(V.mode.eq('pause'), self.resume)]),
            ]),
            # m mutes and unmutes to the last non-zero music volume
            when(edge('m', 'menu_m_prev'), [
                when(V.music_volume > 0, [V.opt_music_last.set(V.music_volume), V.music_volume.set(0)],
                     else_=[V.music_volume.set(V.opt_music_last)]),
                self.save,
            ]),
            # each menu acts on the row it drew last frame, then moves its cursor
            when(V.mode_at_tick.eq('title'), [
                V.title_ticks.change(1),
                when(V.confirm_edge, [when(V.title_row.eq(i + 1), self.title_actions[row])
                                      for i, row in enumerate(title_rows)]),
                self._character_row(),
                *self._step_row('title_row', len(title_rows)),
            ]),
            self._act_menu(),
            when(V.mode_at_tick.eq('code_character'), [
                self._step_character(),
                when(edge('x', 'menu_x_prev') | edge('q', 'menu_q_prev'), [V.mode.set('title')],
                     else_=[when(V.confirm_edge, self.enter_code)]),
            ]) if self.code_character else [],
            when(V.mode_at_tick.eq('controls') & (V.confirm_edge | edge('x', 'menu_x_prev') | edge('q', 'menu_q_prev')
                                                  | edge('enter', 'enter_prev')), [V.mode.set('title')]),
        ]

    # the CHARACTER row: left & right step the mode through MODE's order, wrapping, & save it
    def _character_row(self):
        if 'character' not in self.title_rows:
            return []
        return when(V.title_row.eq(self.title_rows.index('character') + 1), self._step_character())

    def _step_character(self):
        edge, last = self.edge, len(MODE) - 1
        step = edge('right arrow', 'menu_right_prev') - edge('left arrow', 'menu_left_prev')
        return [
            V.s3k_character.change(step),
            when(V.s3k_character < 0, [V.s3k_character.set(last)]), when(V.s3k_character > last, [V.s3k_character.set(0)]),
            when(~step.eq(0), [call('s3k_character_save')]) if self.tw else [],
        ]

    # the pause menu's tick: its slide, its rows & its old key shortcuts
    def _pause_menu(self):
        edge, save = self.edge, self.save
        restart = [self.shown_act, call('begin_stage')]
        if self.ddz:
            restart = [when(V.s3k_ddz_active.eq(1) & self._allowed(self.zone_id), [call('s3k_chase_start')],
                            else_=self.to_title)]
        return when(V.mode_at_tick.eq('pause'), [
            when(V.menu_anim < PAUSE_SLIDE_TICKS, [V.menu_anim.change(1)]),
            when(V.confirm_edge, [
                when(V.pause_row.eq(1), self.resume),
                when(V.pause_row.eq(3), [V.options_return.set('pause'), V.mode.set('options')]),
                when(V.pause_row.eq(4), self.to_title),
            ]),
            # RESTART (row 2, or the old r shortcut) costs a life; on the last one it is GAME OVER instead, w/ what a
            # kill clears dropped first (boost, shield, a giant ring's hold, held machinery)
            when((V.confirm_edge & V.pause_row.eq(2)) | edge('r', 'menu_r_prev'), [
                self._clear_form(), self._reset_input(),
                V.lives.change(-1),
                when(V.lives < 1, [
                    V.lives.set(0), V.mode.set('play'), call('s3k_kill_clear'), V.s3k_dead.set(2), V.s3k_over.set(1),
                    call('s3k_over_start'),
                ], else_=restart),
            ]),
            *self._step_row('pause_row', 4),
            # the old pause keys stay as shortcuts: q leaves for the title
            when(edge('q', 'menu_q_prev'), self.to_title),
            # f turns the high-refresh blend off for classic 60 fps motion, and back on
            when(edge('f', 'menu_f_prev'), [V.hfr_smooth.set(1 - V.hfr_smooth), save]) if self.view['interpolated'] else [],
        ])

    # o opens the options from a title or pause that is still standing this tick; enter, o, q or x goes back w/o
    # replaying the pause's slide
    def _options_menu(self):
        edge = self.edge
        option_rows = [id if option_live(id, self.view) else None for id in OPTION_ROWS]
        return [
            when(edge('o', 'menu_o_prev') & (V.mode.eq(V.mode_at_tick) & (V.mode.eq('title') | V.mode.eq('pause'))),
                 [V.options_return.set(V.mode), V.mode.set('options')]),
            when(V.mode_at_tick.eq('options'), [
                when(edge('enter', 'enter_prev') | edge('o', 'menu_o_prev') | edge('q', 'menu_q_prev')
                     | edge('x', 'menu_x_prev'), [V.mode.set(V.options_return), V.menu_anim.set(PAUSE_SLIDE_TICKS),
                                                  self.save]),
                # * the cursor moves between live rows only (option_live), through the build's next & previous row lists
                when(edge('up arrow', 'menu_up_prev'), [V.options_row.set(L.s3k_options_up[V.options_row])]),
                when(edge('down arrow', 'menu_down_prev'), [V.options_row.set(L.s3k_options_down[V.options_row])]),
                V.options_step.set(edge('right arrow', 'menu_right_prev') - edge('left arrow', 'menu_left_prev')),
                when(~V.options_step.eq(0), [_option_change(id, i + 1) for i, id in enumerate(option_rows)]),
            ]),
        ]

    # a living sonic's play tick, from the machinery's hold to the look: the capture, his own tick & the contacts
    def _living_tick(self, lock_record):
        opted, z, c = self.opted, self.z, self.c
        controlled = [V.obj_boss_controlled, V.s3k_transition_lock > 0, V.s3k_ring_hold > 0,
                      *([V.s3k_player_hold > 0] if opted('playerHold') else [])]
        # a carry lock (2) ignores objects so nothing can hurt sonic on the way, as does a held sonic
        contacts_open = ~V.s3k_transition_lock.eq(2)
        if opted('playerHold'):
            contacts_open = contacts_open & V.s3k_player_hold.eq(0)
        # under the act clear's lock the count runs only through the results' stand before the thumbs-up, so he never
        # reaches the wait pose there & breathes from the loop's start once the lock lets go
        results_stand = V.s3k_transition_state.eq(2) & (V.s3k_transition_ticks < RESULTS_JINGLE)
        idle = _all([
            V.grounded, V.obj_player_pose.eq(''), abs_(V.ground_speed) < 0.1, V.input_axis.eq(0), ~V.rolling,
            ~held('down'), ~held('up'), ~held('jump'), ~held('boost'),
            V.s3k_transition_lock.eq(0) | results_stand,
        ])
        # a respawn moves sonic across the surface without entering the water; an entry sounds only w/ its splash
        # (Sonic_InWater plays both or neither, engine/player/physics.py physics_update_water)
        splashed = (~V.water_before.eq(V.in_water) & V.deaths_before.eq(V.deaths)
                    & (~V.in_water | (V.water_splash_ticks > 0)))
        return [
            call('s3k_machinery_controlled'),
            when(_any(controlled), [V.obj_controlled.set(1), V.obj_tunnel.set(0)]),
            # any capture ends the air moves, the target & the zone's input assist (capture)
            when(V.obj_controlled, [call('s3k_cancel_air_moves'), V.target_valid.set(0), z['capture'](c)],
                 else_=[call('choose_target')]),
            V.water_before.set(V.in_water),
            # riders skip physics_tick. latch the hold now so release jumps use the last super ring before it drains
            when(V.obj_controlled, super_forms.begin_controlled()) if self.lock_on and not self.ddz else [],
            when(V.obj_boss_controlled, [self.boss_tick], else_=[self.player_tick]), lock_record,
            super_forms.finish_controlled() if self.lock_on and not self.ddz else [],
            call('s3k_wrap_tick') if self.wraps else [],
            when(splashed, [broadcast('sfx_splash')]),
            # a level shift would leave the splash at the old line, so only its sound plays
            when(V.s3k_water_shifted, [V.water_splash_ticks.set(0)]),
            z['playTail'](c),
            self._still_playing([
                when(contacts_open, z['playerContacts'](c, [call('object_contacts')])),
                when(idle, [V.s3k_idle_ticks.change(1)], else_=[V.s3k_idle_ticks.set(0)]),
                call('s3k_look_tick'),
            ]),
        ]

    # levelStarted: Update_HUD_timer counts only at 1, & a $80 written in a tick's objects settles to 1 at the next
    # tick's UpdateHUD (V-int runs before the tick's objects) w/o counting, so the clock counts again two ticks after
    # the write; Render_HUD then moves Level_started_flag's slide on by 8, its byte wrapping back to 1. (gate, tick)
    def _hud_clock(self):
        if not self.opted('levelStarted'):
            return [], []
        hud_timer = [V.s3k_hud_timer.eq(1)]
        hud_tick = [
            when(V.s3k_hud_timer > 127, [V.s3k_hud_timer.change(1), when(V.s3k_hud_timer > 129, [V.s3k_hud_timer.set(1)])]),
            when(V.s3k_level_started > 127, [
                V.s3k_level_started.change(8), when(V.s3k_level_started > 255, [V.s3k_level_started.change(-256)]),
            ]),
        ]
        return hud_timer, hud_tick

    # a handoff from a zone hook ends play before the next phase can run against the outgoing map
    def _still_playing(self, body):
        guards = [self._zone_live()] if self.multi is not None else []
        if self.has(3):
            guards.append(V.s3k_map_pending.eq(0))
        if self.route['terminalModes']:
            guards.append(V.mode.eq('play'))
        return when(_all(guards), body) if guards else body

    # the play mode's tick: sonic, alive, dead or sinking, then the act clear, the bounds, the clock & the camera
    def _play_tick(self, lock_record):
        opted, wet, wraps = self.opted, self.wet, self.wraps
        hud_timer, hud_tick = self._hud_clock()
        # autoscroll's tick runs first in a living sonic's play tick (SpecialEvents ahead of Process_Sprites), after the
        # water's; a tick w/o it has no loop
        scroll_tick = when(V.s3k_autoscroll & V.s3k_dead.eq(0), [call('s3k_autoscroll_tick')],
                           else_=[V.s3k_repeat_offset.set(0)]) if opted('autoscroll') else []
        camera_follow = when(V.s3k_autoscroll, [call('camera_scroll_tick')], else_=[call('camera_tick')]) \
            if opted('autoscroll') else call('camera_tick')
        # the clock counts, or reaches 9:59:59f, only w/ no boss defeat, results, panel or (levelStarted) a stopped timer
        clock_runs = _all([~V.obj_boss_defeated, ~V.s3k_transition_state.eq(2), V.s3k_timer_ticks < TIME_OVER,
                           V.s3k_over.eq(0), V.s3k_ring_hold.eq(0), *hud_timer])
        clock_ends = _all([~V.obj_boss_defeated, ~V.s3k_transition_state.eq(2), ~(V.s3k_timer_ticks < TIME_OVER),
                           V.s3k_time_over.eq(0), V.s3k_over.eq(0), *hud_timer])
        return when(V.mode_at_tick.eq('play') & V.mode.eq('play'), [
            # a dead sonic reads no input & falls on his own while the objects run (as s3's level does), the wrap
            # still carrying him & the camera across a seam; deaths_before is the tick-start count, so the motion
            # pass's death gates open on the first tick after a respawn
            call('s3k_water_tick'), scroll_tick,
            when(V.s3k_dead.eq(0), [call('physics_sample_input'), V.deaths_before.set(V.deaths)]),
            call('objects_motion'),
            self._still_playing([
                self._or_sinking(when(V.s3k_dead > 0, [call('s3k_dead_tick'), call('s3k_wrap_tick') if wraps else []],
                                      else_=self._living_tick(lock_record))),
            ]),
            self._still_playing([
                # a characters build's cpu sidekick runs after player 1 (engine/player/sidekick.py tick)
                when(V.s3k_sidekick > 0, [call('s3k_sidekick_tick')]) if self.chars else [],
                self.z['afterPlayers'](self.c) if self.opted('afterPlayers') else [],
                # the air's countdown runs after sonic, as Obj_AirCountdown's slot follows Player_1's, & its bubbles after it
                [call('s3k_air_tick'), call('s3k_air_bubbles')] if wet else [],
                when(V.s3k_transition_state > 0, [call('s3k_transition_tick')]),
            ]),
            self._still_playing([
                when(V.s3k_cam_ease > 0, [call('s3k_cam_ease_tick')]) if self.has(2) else [],
                call('s3k_inc_end_tick') if opted('gradualBounds') else [],
                call('s3k_progress_tick'),
                when(~V.checkpoint_x.eq(V.s3k_saved_x) | ~V.checkpoint_y.eq(V.s3k_saved_y), [call('s3k_checkpoint_save')])
                if opted('checkpointAct') else [],
                # stage_ticks drives every animation & contact stamp; the HUD clock stops at the boss defeat
                # (BossDefeated_StopTimer), once the results start (Obj_LevelResults clears Update_HUD_timer), at 9:59:59f,
                # under a GAME / TIME OVER panel & through a giant ring's hold, and counts through a death's fall
                V.stage_ticks.change(1),
                when(clock_runs, [V.s3k_timer_ticks.change(1)]),
                # the clock reaching 9:59:59f sets Time_over_flag once & kills a living sonic (UpdateHUD_TimeOver), whose
                # fall ends in TIME OVER or GAME OVER; it sits in the timer update (loc_DD56 skips it while Update_HUD_timer
                # is clear), so a stopped clock never kills, and a flag raised during the hold dies w/ the respawn
                when(clock_ends, [
                    V.s3k_time_over.set(1),
                    when(V.s3k_dead.eq(0), [call('physics_respawn'), V.s3k_death_cause.set('time')]),
                ]),
                hud_tick,
                # * Scroll_lock: the camera holds still while sonic is dead, but the zone's camera fragment still runs on
                # it; it follows a drowning sonic (sub_123C2 sets the lock only once he falls)
                V.presentation_ticks.change(1),
                when(~(V.s3k_dead > 0) if wet else V.s3k_dead.eq(0), [camera_follow], else_=[call('camera_dead_tick')]),
                call('s3k_inc_end_y_ease') if opted('gradualBounds') else [],
                self.progress['fragments']['overTick'],
            ]),
        ])

    # the clear screen holds 90 ticks so a jump held through the goal can't restart the act; act 2's confirm returns
    # to the title (in the multi-zone project it enters the next zone's act 1 w/ the run, HCZ's loc_6B8C8), act 1
    # alone plays again as a new game, & q leaves for the title (the shown act decides under apparentAct)
    def _clear_tick(self):
        edge, to_title = self.edge, self.to_title
        if self.enters_next:
            advance = self.enter_next
            if self.route['terminalModes']:
                allowed = self._allowed(self.route['successor'])
                if self.zone_id == 'death-egg':
                    allowed = allowed & V.s3k_act.eq(3)
                advance = [when(allowed, advance, else_=to_title)]
            last_clear = [when(_clear_held(), advance), when(edge('q', 'menu_q_prev'), to_title)]
        else:
            last_clear = [when(_clear_held() | edge('q', 'menu_q_prev'), to_title)]
        return when(V.mode_at_tick.eq('clear'), [
            V.clear_ticks.change(1),
            for_act(self.acts, self.last_act, last_clear, [
                when(_clear_held(), [self.shown_act, *self.begin]), when(edge('q', 'menu_q_prev'), to_title),
            ], self.shown_variable),
        ])

    # the clock's tick: the input poll, the menus by the mode the tick started in, play & the clear screen, then the
    # menu keys' records for the next tick's edges
    def _clock_tick(self):
        self.edge = self.input_['edge']
        self._progress()
        if self.multi is not None:
            self.proc('s3k_leave_zone', self._leave_zone())
        self._player_ticks()
        # z, space or the pad's A confirms; on turbowarp the title also takes Start
        confirm = self.edge('z', 'menu_z_prev') | self.edge('space', 'menu_space_prev')
        if self.tw:
            confirm = confirm | (V.mode.eq('title') & (V.s3k_pad_start & ~V.menu_start_prev))
        lock_poll, lock_record = self._control_lock()
        self.proc('clock_tick', [
            call('s3k_input_poll'), lock_poll,
            V.mode_at_tick.set(V.mode), V.confirm_edge.set(confirm),
            *self._menu_ticks(),
            self._pause_menu(),
            *self._options_menu(),
            self.progress['fragments']['codeMode'],
            self._play_tick(lock_record),
            self._clear_tick(),
            when(V.mode_at_tick.eq('ending'), self.z['endingTick'](self.c)) if self.opted('endingTick') else [],
            call('s3k_menu_keys_record'),
        ])

    # stage_clones once let the live act's world sprites create their clones; no world sprite clones itself now, but
    # an awaited broadcast w/ receivers costs a pass, which the tapes' timing records, so the act change still spends it
    # * a zone entry also awaits it after the first render, even in a single-map zone
    def _load_pass(self):
        return when(V.pending_load, [
            V.pending_load.set(0), broadcast('stage_load', True),
            when(~V.s3k_act_clones.eq(V.s3k_act), [broadcast('stage_clones', True), V.s3k_act_clones.set(V.s3k_act)])
            if self.both else [],
            broadcast('music_start'),
        ])

    # commit a requested arena at the tick boundary, once all outgoing object iterators have returned
    def _commit_map(self):
        if not self.has(3):
            return []
        # an object can kill the player after requesting a transfer in the same pass
        allowed = self.can_transfer & V.mode.eq('play') & V.s3k_dead.eq(0) & V.s3k_over.eq(0)
        return when(V.s3k_map_pending.eq(3), [
            when(allowed, [
                block('sound_stopallsounds'), broadcast('audio_stop', True),
                broadcast('s3k_zone_clear', True) if self.multi is not None else [],
                call('s3k_enter_map'),
                [broadcast('game_init', True), broadcast('presentation_init', True)] if self.multi is not None else [],
            ], else_=[V.s3k_map_pending.set(0)]),
        ])

    def _leave_zone(self):
        return [
            self._clear_form(), self._reset_input(),
            [V.s3k_gravity.set(1), V.s3k_last_gravity.set(1)] if self.reverse else [],
            V.s3k_restoring_post.set(0) if self.lock_on else [],
            V.s3k_map_pending.set(0) if self.has(3) else [],
            block('sound_stopallsounds'), V.pending_load.set(0),
            V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), V.s3k_boss_camera_lock.set(0),
            V.obj_controlled.set(0), V.obj_boss_controlled.set(0), V.move_lock.set(0), V.s3k_ring_hold.set(0),
            V.s3k_ctrl_locked.set(0) if self.opted('controlLock') else [],
            V.s3k_player_hold.set(0) if self.opted('playerHold') else [],
            V.s3k_ddz_active.set(0) if self.ddz else [],
        ]

    def _tick(self, slot):
        post = [self._commit_map(), self._load_pass()]
        tick = [call('clock_tick'), when(self._zone_live(), post, else_=[call('s3k_leave_zone')])
                if self.multi is not None else post]
        guards = [self._zone_live()] if self.multi is not None else []
        if slot and self.guard_maps:
            guards.append(V.s3k_frame_map.eq(V.s3k_act))
        return when(_all(guards), tick) if guards else tick

    # the boost effects age from the first frame a boost holds; the shake nudges only the drawn camera, after the ticks
    # & any blend, so objects' windows & the simulation never see it, and view_restore puts the saved camera back
    # once the frame is drawn
    # * a restore by subtraction is not exact: an offset that carries the camera across a power of two drops its low
    # bit, which the simulation would then read (and the display-rate restore would keep as a write)
    def _boost_view(self):
        boosting = V.boost_active.eq(1) | (V.air_boost_ticks > 0)
        frame_ticks = V.hfr_frame_ticks if self.view['interpolated'] else self.view['ticksPerFrame']
        return [
            V.s3k_view_x.set(V.camera_x), V.s3k_view_y.set(V.camera_y),
            when(V.mode.eq('play'), [
                when(boosting & ~V.s3k_boost_fx_was, [V.s3k_boost_fx_age.set(0)],
                     else_=[when(V.s3k_boost_fx_age < 99, [V.s3k_boost_fx_age.change(frame_ticks)])]),
                V.s3k_boost_fx_was.set(boosting),
            ]),
            V.s3k_shake_x.set(0), V.s3k_shake_y.set(0),
            when(V.mode.eq('play') & V.opt_shake & (V.s3k_boost_fx_age < 6), [
                V.s3k_shake_x.set(L.s3k_boost_shake_x[_shake_tick()]),
                V.s3k_shake_y.set(L.s3k_boost_shake_y[_shake_tick()]),
                V.camera_x.change(V.s3k_shake_x), V.camera_y.change(V.s3k_shake_y),
            ]),
            self.z['viewShake'](self.c),
        ]

    def _code_render(self, send):
        return [when(self.code_shown | V.s3k_code_drawn, [send('code_render')]), V.s3k_code_drawn.set(self.code_shown)]

    # a render id's send after the player group: the code sprite's guarded one, the zone pick after the front overlay
    def _after_send(self, id, send):
        if id == 'code_render':
            return self._code_render(send)
        if self.multi is not None and id == 'overlay_front_render':
            return [send(id), self.zone_select_render]
        return send(id)

    # a rider behind the hardware draws in the same body pass, queued before the ordinary objects instead
    def _rider_sender(self, send):
        def draw(id):
            if id == 'objects_render':
                early = [when(test, [send(body)]) for body, test in self.rear_players.items() if body in self.player_group]
                return [*early, send(id)]
            if id in self.rear_players:
                return when(~self.rear_players[id], [send(id)])
            return send(id)

        return draw

    def _draw_player_band(self, ids, lead_priority, send):
        draws = [send(id) for id in ids]
        partner = 'sidekick_render'
        if self.sidekick_own_priority is None or partner not in self.player_group or not self.terrain_high:
            return draws

        across = P2.s3k_player_priority.eq(1 - lead_priority) & self.sidekick_own_priority
        if partner in ids:
            slot = ids.index(partner)
            draws[slot] = when(~across, [draws[slot]])
        # a rider across the high band draws just outside its far edge, even when the frame resumes inside it
        edge = self.terrain_high[0] if lead_priority else self.terrain_high[-1]
        if edge in ids:
            slot = ids.index(edge) if lead_priority else ids.index(edge) + 1
            draws.insert(slot, when(across, [send(partner)]))
        return draws

    # the sends from just after render id start (the frame's start w/o one) through render id end (its end w/o one):
    # the run before the player group, the swap's part by his priority, then the run after it
    # * s3k_player_priority holds through a drawn frame (only ticks write it), so the parts of a swap a resume splits agree
    def _segment(self, start, end, send):
        if self.rear_players:
            send = self._rider_sender(send)
        head = len(self.render_before)
        tail = head + len(self.player_group) + len(self.terrain_high)

        def span(priority):
            order = self._frame_order(priority)
            return (_index_of(order, start) + 1 if start else 0, _index_of(order, end) + 1 if end else len(order))

        (a1, b1), (a0, b0) = span(1), span(0)

        def swap(priority, a, b):
            ids = self._frame_order(priority)[max(a, head):min(b, tail)]
            return self._draw_player_band(ids, priority, send)

        splits_swap = (a1 < tail and b1 > head) or (a0 < tail and b0 > head)
        return [
            *(send(id) for id in self.render_before[a0:min(b0, head)]),
            when(self.player_in_front, swap(1, a1, b1), else_=swap(0, a0, b0)) if splits_swap else [],
            *(self._after_send(id, send) for id in self.render_after[max(a0 - tail, 0):max(b0 - tail, 0)]),
        ]

    def _renders(self, send):
        return [self.mode_active, erase(), *self.boost_view, *self._segment(None, self.first_resume, send)]

    # in the multi-zone project a frame whose tick entered another zone draws black in place of this zone (whose
    # renderers would read the entry's reset), kept through the entry's load passes until the new stage's first
    # render, as Level's Pal_FadeToBlack & Clear_DisplayData leave the screen
    def _clock_renders(self, send):
        if self.multi is None:
            return self._renders(send)
        view = self.view
        return [when(V.s3k_zone_index.eq(self.multi['index']), self._renders(send), else_=[
            erase(), block('pen_penUp'), go(0, 0),
            block('pen_setPenSizeTo', {'SIZE': pymath.ceil(pymath.hypot(view['width'], view['height'])) + 8}),
            block('pen_setPenColorParamTo', {'COLOR_PARAM': 'brightness', 'VALUE': 0}),
            block('pen_setPenColorParamTo', {'COLOR_PARAM': 'transparency', 'VALUE': 0}),
            block('pen_penDown'), block('pen_penUp'),
        ])]

    # the audio watches compare against the frame before & the voice cooldown counts the frame's ticks, so a
    # display-rate frame that ran none skips them
    def _send(self, id):
        if self.view['interpolated'] and id == 'audio_update':
            return when(V.hfr_frame_ticks > 0, [broadcast(id)])
        return broadcast(id)

    # whether this zone still owns the multi-zone run
    def _zone_live(self):
        return V.s3k_zone_index.eq(self.multi['index'])

    # a display-rate tick: the blend's record, the tick & its load, counted in hfr_tick
    # * pending_load leaves hfr_fresh on this tick's count; in multi a handoff caps hfr_frame_ticks before hfr_tick
    # advances so neither later slots nor the stepper's mid-frame hook run past the transfer
    def _blended_tick(self, slot):
        post_tick = [
            self._commit_map(),
            when(V.pending_load, [
                V.hfr_fresh.set(V.hfr_tick + 1),
                when(~V.s3k_act_clones.eq(V.s3k_act), [V.hfr_frame_ticks.set(slot + 1)]) if self.guard_maps else [],
            ]),
            self._load_pass(),
        ]
        if self.multi is not None:
            post_tick = [when(self._zone_live(), post_tick, else_=[
                V.hfr_frame_ticks.set(slot + 1), call('s3k_leave_zone'),
            ])]
        return [call('hfr_record'), call('clock_tick'), *post_tick, V.hfr_tick.change(1)]

    # the forever loop's frame: its ticks & loads, then the render broadcasts in draw order
    def _frame(self):
        view = self.view
        # the render receivers draw the world in play, pause & clear; it is set right before their broadcasts, after
        # the frame's ticks, loads & any tape write, and nothing changes mode while they run, so it always matches
        # mode as they read it
        self.mode_active = when(V.mode.eq('play') | V.mode.eq('pause') | V.mode.eq('clear'), [V.mode_active.set(1)],
                                else_=[V.mode_active.set(0)])
        # each rendered frame erases the pen layer, then its receivers stamp the world in broadcast order
        # * an act load's awaited broadcasts end their passes before the frame's render, so through the act switch the
        # pen keeps act 1's last picture until act 2's first render erases it
        self.boost_view = self._boost_view()
        # the code sprite draws only on the code screen & the clear panel, plus the frame after either, which hides
        # its clones
        self.code_shown = V.mode.eq('code') | V.mode.eq('clear')
        # the multi-zone project's zone pick draws over the act select's front art while it shows, plus the frame
        # after, which hides it
        self.zone_select_render = [
            when(V.mode.eq('acts') | V.s3k_zone_shown, [broadcast('s3k_zone_select_render')]),
            V.s3k_zone_shown.set(V.mode.eq('acts')),
        ]
        # a resumed frame sends only up to its first resume; each later part waits for its zone message (see scripts)
        # * the clock sends w/o waiting, so a thread its objects receiver starts runs after every receiver already
        # queued; the resume puts the rest after that thread's own message instead
        self.first_resume = self.resumes[0].get('after') if self.resumes else None
        sample = call('s3k_input_sample') if self.lock_on else []
        # a 30 fps runtime advances two ticks per drawn frame; a load still lands before the tick after it
        # * the loop yields each pass, so a frame's ticks are unrolled rather than repeated
        if view['interpolated']:
            multi = self.multi is not None
            blend_live = V.hfr_smooth & (V.hfr_tick > V.hfr_fresh)
            if self.lock_on:
                blend_live = blend_live & V.mode.eq('play') & V.mode_at_tick.eq('play')
            if multi:
                blend_live = blend_live & self._zone_live()
            return [
                call('hfr_restore'), call('hfr_clock'), sample,
                [when((V.hfr_frame_ticks > k) & self._zone_live() if multi else V.hfr_frame_ticks > k,
                      self._blended_tick(k)) for k in range(view['maxFrameTicks'])],
                # w/ smooth motion off only ticking frames draw, unblended; loads (hfr_fresh), non-play/pause ticks
                # (lock_on) & multi-zone handoffs skip hfr_blend so stale records or hfr_swapped renderers never drift
                when(blend_live, [call('hfr_blend')]),
                when(V.hfr_smooth | (V.hfr_frame_ticks > 0), self._clock_renders(self._send)),
            ]
        return [
            sample,
            V.s3k_frame_map.set(V.s3k_act) if self.guard_maps and view['ticksPerFrame'] > 1 else [],
            [self._tick(k) for k in range(view['ticksPerFrame'])],
            # atomic receivers are queued in layer order without stretching one tick over several frames
            self._clock_renders(self._send),
        ]

    # the row lists are filled before anything reads them; a zone entry keeps the options (ZONE_CARRIED)
    def _init(self, rows_fill, entry=False):
        both, interpolated = self.both, self.view['interpolated']
        # a flag clicked during a run (mode is still the run's) is a return to the title, so it clears the act request as
        # the scripted ones do & START opens act 1; a fresh load's mode is title, so a tape's request before the confirm
        # stands
        flag_return = when(~V.mode.eq('title'), [V.s3k_act_request.set(0)]) if (both or self.picker) and not entry else []
        return [
            call(rows_fill), flag_return, self._clear_form(),
            [V.s3k_gravity.set(1), V.s3k_last_gravity.set(1)] if self.reverse else [],
            V.s3k_restoring_post.set(0) if self.lock_on else [],
            V.s3k_ddz_entry.set(0) if self.holds_ddz and (not entry or not self.ddz) else [],
            V.s3k_ddz_active.set(0) if self.ddz else [],
            V.s3k_zone_carry.set(0) if self.multi is not None and not entry else [],
            V.s3k_map_pending.set(0) if self.has(3) else [], V.pending_load.set(0),
            V.mode.set('title'), [] if entry else [V[name].set(level) for name, level in VOLUME_DEFAULTS.items()],
            V.s3k_act_clones.set(1) if both or self.multi is not None else [],
            V.options_row.set(self.option_first), V.title_row.set(1), V.act_row.set(1) if self.picker else [],
            V.pause_row.set(1),
            [] if entry else [
                V.opt_shake.set(1), V.opt_flash.set(0), V.opt_timer.set(1), V.opt_detail.set(0), V.opt_voice.set(1),
                V.opt_music_last.set(VOLUME_DEFAULTS['music_volume']), V.opt_keys.set(1),
            ],
            # smooth motion & the gamepad start on, then turbowarp's stored options replace the defaults
            [] if entry else [
                V.hfr_smooth.set(1) if interpolated else [],
                [V.opt_pad.set(1), call('s3k_options_load')] if self.tw else [],
                call('s3k_character_load') if self.chars and self.tw else [],
            ],
            call('s3k_keys_apply'),
            # the code picker starts each run w/ every slot on the first character
            [L.s3k_code_entry.replace(i + 1, 1) for i in range(CODE_LENGTH)],
            broadcast('game_init', True), broadcast('presentation_init', True),
            call('hfr_init') if interpolated else [],
        ]

    # a zone entry ends the running clock & starts the entered zone's from its full reset (s3k_zone_reset) w/ the run
    # it carries, as Level restarts after StartNewLevel (loc_63B4), else a new game
    # * s3k_zone_entry stays a bare check, so a zone change compiles only the entered zone's start (ZONE_STARTS)
    def _zone_entry(self, frame, rows_fill):
        entry = receive('s3k_zone_entry', 's3k_zone_enter', [
            when(self._zone_live(), [broadcast('s3k_zone_start')], else_=[stop('other scripts in sprite')]),
        ])
        return [entry, receive('s3k_zone_run', 's3k_zone_start', [
            block('sound_stopallsounds'), broadcast('s3k_zone_clear', True),
            call('s3k_zone_reset'), call('s3k_zone_refill'),
            V.s3k_zone_shown.set(0), V.s3k_zone_card.set(0),
            V.s3k_act_request.set(add(self.acts[0], 0)),
            when(_any(V.s3k_zone_act.eq(act) for act in self.public), [V.s3k_act_request.set(V.s3k_zone_act)])
            if self.public else [],
            V.s3k_act.set(V.s3k_act_request), self._resolve_map(), *self._init(rows_fill, True),
            # the reset cleared the held keys, so the entered stage records the keys held now: a jump held through the
            # entry stays held, as Poll_Controller reads it, not a fresh press on the first tick
            call('s3k_input_poll'), call('s3k_menu_keys_record'),
            # the entered stage loads, then draws a frame before its first tick, as a title confirm's does; the
            # awaited act load pass (stage_clones, whose one receiver hides this hidden sprite) ends that frame
            # * a zone w/ renderOrder.resume draws the rest of that frame from its resume receivers in the same
            # pass, so the frame is whole before the await lets this thread on to its first tick
            when(V.s3k_zone_carry, [V.s3k_zone_carry.set(0), call('begin_stage')], else_=self.begin),
            when(V.mode.eq('play'), [V.s3k_zone_card.set(1)]), self._load_pass(),
            [] if self.view['interpolated'] else [self._renders(broadcast), broadcast('stage_clones', True)],
            forever(frame),
        ])]

    # the clock's flag script & the receivers it waits on
    def _scripts(self, frame, rows_fill):
        multi = self.multi
        # in the multi-zone project only the live zone's clock starts at the flag (a later zone stores its own defaults
        # via s3k_zone_defaults & s3k_zone_refill) & a zone entry restarts it
        clock = [*self._init(rows_fill), forever(frame)]
        if multi is None:
            scripts = [flag('s3k_clock', clock)]
        else:
            later_zone = [call('s3k_zone_defaults'), call('s3k_zone_refill')] if multi['index'] > 1 else []
            scripts = [
                flag('s3k_clock', [when(self._zone_live(), [broadcast('s3k_clock_start')])]),
                receive('s3k_clock_run', 's3k_clock_start', [later_zone, *clock]),
                *self._zone_entry(frame, rows_fill),
            ]
        # the act change's awaited stage_clones keeps one receiver so it still spends its pass; hiding the hidden
        # simulation sprite is its no-op body
        if self.both or multi is not None:
            scripts.append(receive('s3k_act_load_pass', 'stage_clones', [block('looks_hide')]))
        scripts.append(receive('s3k_view_restore', 'view_restore', [
            V.camera_x.set(V.s3k_view_x), V.camera_y.set(V.s3k_view_y), V.s3k_shake_x.set(0), V.s3k_shake_y.set(0),
        ]))
        # renderOrder's resumes: each zone message sends the frame's next part w/ the profile's send (the audio guard
        # still reads this frame's hfr_frame_ticks); in the multi-zone project only while this zone is live, so a frame
        # that entered another zone leaves its tail undrawn instead of drawing this zone over the entry's reset
        resumes = self.resumes
        for i, r in enumerate(resumes):
            part = self._segment(r['after'], resumes[i + 1].get('after') if i + 1 < len(resumes) else None, self._send)
            body = [when(V.s3k_zone_index.eq(multi['index']), part)] if multi is not None else part
            scripts.append(receive('s3k_render_resume' + ('_' + str(i + 1) if i else ''), r['on'], body))
        return scripts


# row_ranges gives each act's obj_* row span (engine/objects/runtime.py), rows_fill the procedure filling the lists stored
# empty; received, multi (see MULTI_MESSAGES) & standalone (no ENTER CODE or next-zone code) are opt-in; the zones &
# tools call w/ these keywords, so the signature stays flat (noqa PLR0913)
# a campaign's picker stays available on single-stage maps. only the public acts appear there
def create_game(  # noqa: PLR0913
        *, zone: GameFragments | None = None, manifest, view, row_ranges, acts, rows_fill, received=None,
        multi: MultiZone | None = None, standalone=False):
    game = _GameBuilder(_zone_fragments(zone), manifest, view, acts, received, multi, standalone)
    return game.build(row_ranges, rows_fill)


# a tick that moves something farther than this is a teleport (respawn, act shift, a reused slot) and draws unblended;
# tools/replay/reach-check.mjs widens a tick's drawn span by the same rule
BLEND_SNAP = 96


# a zone blend's rows & (list id, item number) pairs, checked: a row the build lacks (0) or a repeat is the zone's slip
def _blend_extras(blend):
    rows = blend['rows']
    items = [(id, n) for id, numbers in blend['lists'].items() for n in numbers]
    for key, values in (('rows', rows), ('lists', [n for _, n in items])):
        if any(not (_is_integer(n) and n > 0) for n in values):
            raise ValueError("The game descriptor's blend." + key + ' numbers its entries from 1, not ' + str(values))
    if len(set(rows)) != len(rows) or len(set(items)) != len(items):
        raise ValueError("The game descriptor's blend names a row or a list item twice")
    return rows, items


# the display-rate clock body: advances by whole refreshes of a learned period & pays 1 ms timer rounding back slowly
def _hfr_clock(view, lock_on):
    timer = block('sensing_timer')
    most = view['maxFrameTicks']
    if lock_on:
        # only elapsed time & executed ticks change the balance. the learned period smooths the phase used to read it
        return [
            V.hfr_frame_ticks.set(0),
            V.hfr_pay.set(timer),
            # first frame only anchors the clock; equal or regressing readings keep hfr_last_time at its high-water mark
            when(V.hfr_frame.eq(0), [
                V.hfr_last_time.set(V.hfr_pay),
            ], else_=[
                V.hfr_raw.set((V.hfr_pay - V.hfr_last_time) * 1000),
                when(V.hfr_raw > 0, [
                    V.hfr_last_time.set(V.hfr_pay),
                    # a four-tick interval can read 67 ms. allow one timer unit before treating a gap as a stall
                    V.hfr_pay.set(V.hfr_raw * 0.06),
                    when(V.hfr_pay > most + 0.06, [V.hfr_pay.set(most)]),
                    when(V.hfr_raw > 100, [V.hfr_raw.set(100)]),
                    when(V.hfr_period.eq(0), [V.hfr_period.set(V.hfr_pay / 0.06)]),
                    V.hfr_steps.set(block('operator_round', {'NUM': V.hfr_raw / V.hfr_period})),
                    # within 1 ms above the learned period is timer quantization, not a missed refresh
                    when((V.hfr_steps > 1) & ~(V.hfr_raw - V.hfr_period > 1), [V.hfr_steps.set(1)]),
                    when(V.hfr_steps.eq(1) & (~(V.hfr_raw < V.hfr_period * 0.65) | ~(V.hfr_period - V.hfr_raw > 1)), [
                        V.hfr_period.change((V.hfr_raw - V.hfr_period) * 0.12), V.hfr_misses.set(0),
                    ], else_=[
                        V.hfr_misses.change(1),
                        when(V.hfr_misses > 3, [
                            V.hfr_period.set(V.hfr_pay / 0.06), V.hfr_steps.set(1), V.hfr_misses.set(0),
                        ]),
                    ]),
                    V.hfr_dt.set(V.hfr_steps * V.hfr_period * 0.06),
                    when(V.hfr_steps.eq(0), [V.hfr_dt.set(V.hfr_pay)]),
                    when(V.hfr_dt > most, [V.hfr_dt.set(most)]),
                    V.hfr_acc.change(V.hfr_pay),
                    V.hfr_drift.set((V.hfr_drift + V.hfr_dt - V.hfr_pay) * 0.8),
                    # smoothing can absorb 2 ms of early arrival or lag by 1 ms, less than the smaller tick tolerance
                    when(V.hfr_drift > 0.12, [V.hfr_drift.set(0.12)]),
                    when(V.hfr_drift < -0.06, [V.hfr_drift.set(-0.06)]),
                    V.hfr_frame_ticks.set(floor(V.hfr_acc + V.hfr_drift + V.hfr_bias)),
                    when(V.hfr_frame_ticks < 0, [V.hfr_frame_ticks.set(0)]),
                    when(V.hfr_frame_ticks > most, [
                        V.hfr_frame_ticks.set(most), V.hfr_drift.set(0),
                    ]),
                    V.hfr_acc.change(0 - V.hfr_frame_ticks),
                    # uncapped remainder < 1 - (0.14 - 0.06). reserve one more ms across the whole run at the cap
                    when(V.hfr_acc > 0.98, [V.hfr_acc.set(0.98)]),
                    # remember which side won a close call. intermediate refreshes leave the tick threshold alone
                    V.hfr_pay.set(V.hfr_acc + V.hfr_drift),
                    when(V.hfr_pay < -0.12, [V.hfr_bias.set(0.17)],
                         else_=[when(V.hfr_pay > 0.81, [V.hfr_bias.set(0.14)])]),
                ]),
            ]),
            V.hfr_frame.change(1),
            V.hfr_alpha.set(V.hfr_acc + V.hfr_drift), when(V.hfr_alpha < 0, [V.hfr_alpha.set(0)]),
        ]
    return [
        V.hfr_frame_ticks.set(0),
        V.hfr_raw.set((timer - V.hfr_last_time) * 1000), V.hfr_last_time.set(timer),
        # a second pass inside one step reads the same timer; the first frame only starts the clock
        when((V.hfr_raw > 0) & (V.hfr_frame > 0), [
            when(V.hfr_raw > 100, [V.hfr_raw.set(100)]),
            when(V.hfr_period.eq(0), [V.hfr_period.set(V.hfr_raw)]),
            V.hfr_steps.set(block('operator_round', {'NUM': V.hfr_raw / V.hfr_period})),
            # frames that took one refresh tune the period; a run of others means the display changed rate, so it reseeds
            when(V.hfr_steps.eq(1), [
                V.hfr_period.change((V.hfr_raw - V.hfr_period) * 0.05), V.hfr_misses.set(0),
            ], else_=[V.hfr_misses.change(1)]),
            when(V.hfr_misses > 30, [
                V.hfr_period.set(V.hfr_raw), V.hfr_steps.set(1), V.hfr_misses.set(0), V.hfr_drift.set(0),
            ]),
            V.hfr_dt.set(V.hfr_steps * V.hfr_period),
            # a frame under half the period rounds to no step: it advances by its own length, so a period learned from
            # a slow frame can't stall the clock through the misses before the reseed (engine/NOTES.md#hfr_clock)
            when(V.hfr_steps.eq(0), [V.hfr_dt.set(V.hfr_raw)]),
            V.hfr_drift.change(V.hfr_raw - V.hfr_dt), when(abs_(V.hfr_drift) > 50, [V.hfr_drift.set(0)]),
            V.hfr_pay.set(V.hfr_drift * 0.05), V.hfr_dt.change(V.hfr_pay), V.hfr_drift.change(0 - V.hfr_pay),
            V.hfr_acc.change(V.hfr_dt * 0.06),
            # a tick due within 5% of a frame runs now, so an even cadence can't flicker between 0 & 2 ticks
            V.hfr_frame_ticks.set(floor(V.hfr_acc + 0.05)),
            when(V.hfr_frame_ticks > most, [V.hfr_frame_ticks.set(most), V.hfr_acc.set(most)]),
            V.hfr_acc.change(0 - V.hfr_frame_ticks),
        ]),
        V.hfr_frame.change(1),
        V.hfr_alpha.set(V.hfr_acc), when(V.hfr_alpha < 0, [V.hfr_alpha.set(0)]),
    ]


# the high-refresh clock & blend: the project steps once per display refresh, runs the 60 hz ticks its own clock owes,
# then blends what the draw reads between the last two ticks and puts the simulation's values back before the next tick
# * the simulation never sees a blended value, so its ticks match the 60 fps build's
# blend adds the zone's own scalars, the values it derives from the camera & the blocks that recompute those
def _interpolation(view, blend, declarations, proc, *, lock_on=False):
    # the player, the camera & what the draw reads straight from them; anchors hold sonic to bars & hands
    scalars = ['camera_x', 'camera_y', 'player_x', 'player_y', 'obj_player_anchor_x', 'obj_player_anchor_y', 'target_x',
               'target_y', 's3k_water_visual_y', *blend['scalars']]
    # derived values follow the camera, so the blend recomputes them & the restore puts them back
    derived = blend['derived']
    snap = BLEND_SNAP
    row_lists = ['hfr_prev_x', 'hfr_prev_y', 'hfr_prev_tick', 'hfr_mark']
    swap_lists = ['hfr_swap_row', 'hfr_swap_x', 'hfr_swap_y', 'hfr_swap_bx', 'hfr_swap_by']
    clock_values = ['hfr_smooth', 'menu_f_prev', 'hfr_last_time', 'hfr_raw', 'hfr_period', 'hfr_steps', 'hfr_misses',
                    'hfr_dt', 'hfr_drift', 'hfr_pay', 'hfr_acc', 'hfr_alpha', 'hfr_frame_ticks', 'hfr_tick',
                    'hfr_fresh', 'hfr_frame', 'hfr_swapped', 'hfr_i', 'hfr_row', 'hfr_x', 'hfr_y']
    # a characters build's sidekick scalars (SIDEKICK_BLEND) blend only while s3k_sidekick > 0
    sidekick_scalars = blend['sidekick']
    # the zone's hidden rows blend w/ the listed rows' rules & its list items w/ the scalars', item k of hfr_item_*
    hidden_rows, items = _blend_extras(blend)
    item_lists = ['hfr_item_prev', 'hfr_item_cur', 'hfr_item_blend'] if items else []
    blended = [id for s in [*scalars, *sidekick_scalars] for id in ('hfr_prev_' + s, 'hfr_cur_' + s, 'hfr_blend_' + s)]

    # the sidekick's part of a pass over the scalars, behind its one test
    def with_sidekick(each):
        return [[each(s) for s in scalars],
                when(V.s3k_sidekick > 0, [each(s) for s in sidekick_scalars]) if sidekick_scalars else []]

    declarations += [named(id) for id in [*clock_values, *blended, *('hfr_cur_' + d for d in derived)]]
    if lock_on:
        declarations += [named('hfr_bias', 0.17), named('hfr_start_x'), named('hfr_start_y')]
    declarations += [named(id, value) for id, value in HFR_OPTIONS.items()]
    declarations += [list_(id, []) for id in [*row_lists, *swap_lists, *item_lists]]

    def lerp(start, end):
        return start + (end - start) * V.hfr_alpha

    row = V.hfr_row
    cam_rel = bool(blend.get('cameraRelative'))
    if cam_rel:
        declarations.extend([named('hfr_prev_motion_x'), named('hfr_prev_motion_y')])
        if lock_on:
            declarations.extend([named('hfr_motion_dx'), named('hfr_motion_dy')])
        else:
            declarations.extend([named('hfr_start_x'), named('hfr_start_y'),
                                 named('hfr_motion_dx'), named('hfr_motion_dy')])
    init_extra = [V.hfr_bias.set(0.17)] if lock_on else []
    if cam_rel:
        init_extra += [V.hfr_prev_motion_x.set(0), V.hfr_prev_motion_y.set(0)]
    # the per-row lists follow the object table, so they are sized at the flag rather than stored in the project
    proc('hfr_init', [
        [L[id].clear() for id in row_lists], [L[id].clear() for id in swap_lists],
        repeat(L.obj_x.length, [
            L.hfr_prev_x.append(0), L.hfr_prev_y.append(0), L.hfr_prev_tick.append(-1), L.hfr_mark.append(-1),
        ]),
        [[L[id].clear(), repeat(len(items), [L[id].append(0)])] for id in item_lists],
        [V[id].set(0) for id in ['hfr_swapped', 'hfr_frame', 'hfr_last_time', 'hfr_period', 'hfr_misses', 'hfr_acc',
                                 'hfr_drift', 'hfr_alpha', 'hfr_frame_ticks', 'hfr_tick', 'hfr_fresh']],
        init_extra,
    ])
    proc('hfr_clock', _hfr_clock(view, lock_on))
    record_camera = ([V.hfr_prev_motion_x.set(V.obj_motion_camera_x), V.hfr_prev_motion_y.set(V.obj_motion_camera_y)]
                     if cam_rel else [])
    record_row = when(row > 0, [
        L.hfr_prev_x.replace(row, L.obj_x[row]), L.hfr_prev_y.replace(row, L.obj_y[row]),
        L.hfr_prev_tick.replace(row, V.hfr_tick),
    ])
    # before each tick: the scalars & list items, the rows the last tick drew and the zone's hidden rows
    proc('hfr_record', [
        with_sidekick(lambda s: V['hfr_prev_' + s].set(V[s])), record_camera,
        [L.hfr_item_prev.replace(k, L[id][n]) for k, (id, n) in enumerate(items, 1)],
        V.hfr_i.set(1), repeat(L.obj_slots.length, [V.hfr_row.set(L.obj_slots[V.hfr_i]), record_row, V.hfr_i.change(1)]),
        [[V.hfr_row.set(n), record_row] for n in hidden_rows],
    ])

    # a scalar blends unless the tick moved it a snap or more; the blended value is logged so the restore can tell a
    # later write from it
    def blend_scalar(s):
        prev = V['hfr_prev_' + s]
        return [
            V['hfr_cur_' + s].set(V[s]),
            when(abs_(V[s] - prev) < snap, [V[s].set(lerp(prev, V[s]))]),
            V['hfr_blend_' + s].set(V[s]),
        ]

    # pair x/y coordinate scalars so a single-axis teleport snaps both axes together instead of sliding on the minor one
    def blend_pair(sx, sy):
        px, py = V['hfr_prev_' + sx], V['hfr_prev_' + sy]
        return [
            V['hfr_cur_' + sx].set(V[sx]), V['hfr_cur_' + sy].set(V[sy]),
            when((abs_(V[sx] - px) < snap) & (abs_(V[sy] - py) < snap), [
                V[sx].set(lerp(px, V[sx])), V[sy].set(lerp(py, V[sy])),
            ]),
            V['hfr_blend_' + sx].set(V[sx]), V['hfr_blend_' + sy].set(V[sy]),
        ]

    def blend_scalars():
        if not lock_on:
            return with_sidekick(blend_scalar)
        names = set(scalars)
        pairs = [(s, s[:-2] + '_y') for s in scalars if s.endswith('_x') and (s[:-2] + '_y') in names]
        paired = {s for pair in pairs for s in pair}
        main = [*(blend_pair(sx, sy) for sx, sy in pairs),
                *(blend_scalar(s) for s in scalars if s not in paired)]
        p2 = when(V.s3k_sidekick > 0, [blend_pair(*sidekick_scalars)]) if sidekick_scalars else []
        return [main, p2]

    # a list item blends as a scalar does, its tick value & blended value kept in item k of hfr_item_cur & _blend
    def blend_item(k, id, n):
        prev = L.hfr_item_prev[k]
        return [
            L.hfr_item_cur.replace(k, L[id][n]),
            when(abs_(L[id][n] - prev) < snap, [L[id].replace(n, lerp(prev, L[id][n]))]),
            L.hfr_item_blend.replace(k, L[id][n]),
        ]

    # a row blends only when it was recorded right before the latest tick; each swap is logged so the restore can undo it
    # * the frame's mark keeps a row to one blend, so a hidden row that is also listed isn't blended twice
    recorded_last_tick = (row > 0) & (L.hfr_prev_tick[row].eq(V.hfr_tick - 1) & ~L.hfr_mark[row].eq(V.hfr_frame))
    motion_delta = ([V.hfr_motion_dx.set(V.obj_motion_camera_x - V.hfr_prev_motion_x),
                     V.hfr_motion_dy.set(V.obj_motion_camera_y - V.hfr_prev_motion_y)] if cam_rel else [])
    if lock_on or cam_rel:
        # draw_position shifts anchored rows by the latest motion camera; express the previous position in that frame
        # once per row for both the snap test and the lerp, and skip stationary rows to spare hfr_restore
        adjust_anchored = when(L.obj_camera_relative[row].eq(1), [
            V.hfr_start_x.change(V.hfr_motion_dx), V.hfr_start_y.change(V.hfr_motion_dy),
        ]) if cam_rel else []
        moved_little = ((~V.hfr_x.eq(V.hfr_start_x) | ~V.hfr_y.eq(V.hfr_start_y))
                        & (abs_(V.hfr_x - V.hfr_start_x) < snap) & (abs_(V.hfr_y - V.hfr_start_y) < snap))
        blend_row = when(recorded_last_tick, [
            L.hfr_mark.replace(row, V.hfr_frame), V.hfr_x.set(L.obj_x[row]), V.hfr_y.set(L.obj_y[row]),
            V.hfr_start_x.set(L.hfr_prev_x[row]), V.hfr_start_y.set(L.hfr_prev_y[row]),
            adjust_anchored,
            when(moved_little, [
                L.hfr_swap_row.append(row), L.hfr_swap_x.append(V.hfr_x), L.hfr_swap_y.append(V.hfr_y),
                V.hfr_start_x.set(lerp(V.hfr_start_x, V.hfr_x)), V.hfr_start_y.set(lerp(V.hfr_start_y, V.hfr_y)),
                *blend.get('clampRow', []),
                L.obj_x.replace(row, V.hfr_start_x), L.obj_y.replace(row, V.hfr_start_y),
                L.hfr_swap_bx.append(V.hfr_start_x), L.hfr_swap_by.append(V.hfr_start_y),
            ]),
        ])
    else:
        moved_little = (abs_(V.hfr_x - L.hfr_prev_x[row]) < snap) & (abs_(V.hfr_y - L.hfr_prev_y[row]) < snap)
        blend_row = when(recorded_last_tick, [
            L.hfr_mark.replace(row, V.hfr_frame), V.hfr_x.set(L.obj_x[row]), V.hfr_y.set(L.obj_y[row]),
            when(moved_little, [
                L.hfr_swap_row.append(row), L.hfr_swap_x.append(V.hfr_x), L.hfr_swap_y.append(V.hfr_y),
                L.obj_x.replace(row, lerp(L.hfr_prev_x[row], V.hfr_x)),
                L.obj_y.replace(row, lerp(L.hfr_prev_y[row], V.hfr_y)),
                L.hfr_swap_bx.append(L.obj_x[row]), L.hfr_swap_by.append(L.obj_y[row]),
            ]),
        ])
    proc('hfr_blend', [
        V.hfr_swapped.set(1),
        blend_scalars(),
        [blend_item(k, id, n) for k, (id, n) in enumerate(items, 1)],
        [V['hfr_cur_' + d].set(V[d]) for d in derived], blend['rescroll'],
        [L[id].clear() for id in swap_lists], motion_delta,
        V.hfr_i.set(1), repeat(L.obj_slots.length, [V.hfr_row.set(L.obj_slots[V.hfr_i]), blend_row, V.hfr_i.change(1)]),
        [[V.hfr_row.set(n), blend_row] for n in hidden_rows],
    ])
    # a value something else rewrote since the blend keeps that write; rows undo newest first
    proc('hfr_restore', [when(V.hfr_swapped, [
        with_sidekick(lambda s: when(V[s].eq(V['hfr_blend_' + s]), [V[s].set(V['hfr_cur_' + s])])),
        [when(L[id][n].eq(L.hfr_item_blend[k]), [L[id].replace(n, L.hfr_item_cur[k])])
         for k, (id, n) in enumerate(items, 1)],
        [V[d].set(V['hfr_cur_' + d]) for d in derived],
        V.hfr_i.set(L.hfr_swap_row.length), repeat(L.hfr_swap_row.length, [
            V.hfr_row.set(L.hfr_swap_row[V.hfr_i]),
            when(L.obj_x[row].eq(L.hfr_swap_bx[V.hfr_i]), [L.obj_x.replace(row, L.hfr_swap_x[V.hfr_i])]),
            when(L.obj_y[row].eq(L.hfr_swap_by[V.hfr_i]), [L.obj_y.replace(row, L.hfr_swap_y[V.hfr_i])]),
            V.hfr_i.change(-1),
        ]),
        V.hfr_swapped.set(0),
    ])])
