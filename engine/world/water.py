# engine/world/water.py
# a zone's water as data: the line each act's level schedule moves, the wet cells a camera can show & the surface & splash sprites

import math
from collections.abc import Callable
from typing import TYPE_CHECKING, TypedDict

from engine.core.acts import for_act
from engine.core.blocks import L, V, block, costume, declare, floor, join, not_, receive, repeat, stamp, when
from engine.core.fence import stamper
from engine.core.js_compat import js_truthy
from engine.world.terrain import active, detailed, sprite

if TYPE_CHECKING:
    from engine.core.blocks import Block
    from engine.presentation.stage import PresentationContext


# loc_6F2C's table entry: the level once the camera's left edge passes fromLeft (the first level's is 0)
class WaterLevel(TypedDict):
    fromLeft: int
    y: int


# DynamicWaterHeight_AIZ2's one-way trigger (Level_trigger_array), set once the camera's left edge reaches fromLeft
class WaterLatch(TypedDict):
    fromLeft: int
    # at or past it the target is y; below it a target at y retreats
    keepFrom: int
    y: int
    # on_latch gets whether the edge is below it
    shakeBelow: int


# where & how fast a latched target below keepFrom returns
class WaterRetreat(TypedDict):
    y: int
    speed: float


class WaterRules(TypedDict, total=False):
    """One wet act's water rules, in native y-down depths against the native camera's left edge.

    How the levels, hold, latch & a zone-driven act behave: engine/NOTES.md#water_rules.
    """

    levels: list[WaterLevel]
    # the line jumps to its level (the table's $8000 bit); w/o it the line eases toward it by Water_speed a tick
    snap: bool
    # a reporter that forces the last level
    hold: Callable[[], Block]
    # the drawn camera centre x the hold holds
    holdCentre: int
    # the camera left x up to which the line is physics-only (Handle_Onscreen_Water_Height's HCZ1 $900)
    drawFrom: int
    # a reporter under which an eased target holds (HCZ2's _unkFAA2)
    freeze: Callable[[], object]
    # the highest line an eased act ever shows (default its highest listed level)
    top: int
    # chunk ids drawn past the map's right edge, which the reach counts as columns of every row
    fill: list[int]
    latch: WaterLatch
    retreat: WaterRetreat


# a zone's water: each wet act's rules, keyed by int (python) or string (json-shaped)
# * a zone keeps its water in one table, so the tick here & water_reach read the same levels
type WaterTable = dict[int | str, WaterRules]


# an act's chunk layout (engine/player/tiles.py read_collision_data's data fits)
class ActMap(TypedDict):
    layout: list[int]
    widthChunks: int


# an act's entry in a number-keyed table (water, actData, before): python tables key it by int, json-shaped ones by
# string, & js reads both as one key
def _for(table, act):
    return table[act] if act in table else table.get(str(act))


# a native depth as the line's y-up value; js negation turns a depth of 0 into -0, which the exact dump keeps
def _up(depth):
    return -depth if depth else -0.0


# the stage state the eased & latched acts a build holds need, spliced into engine/game.py's initial values
# (its waterState fragment); actData is engine/game.py's per-act data
def water_state(c, water: WaterTable):
    eased = [act for act in c['acts'] if _for(water, act) is not None and not js_truthy(_for(water, act).get('snap'))]
    if not eased:
        return {}
    latched = any(js_truthy(_for(water, act).get('latch')) for act in eased)
    return {'s3k_water_target': _for(c['actData'], 1)['water'],
            **({'s3k_water_speed': 1, 's3k_water_latch': 0} if latched else {})}


# Target_water_level = depth from zone code, for a zone-driven act: depth a native y-down literal or a reporter of one
def water_target(depth):
    return V.s3k_water_target.set(_up(depth) if isinstance(depth, (int, float)) else 0 - depth)


# Mean_water_level = Camera_Y_pos + offset from zone code (CNZ's loc_65C78, offset $100): the line jumps there & eases on
# toward its target; the native camera's top edge is camera_native_y's centre less $70 (engine/game.py native_follow),
# so the y-up line is camera_native_y + $70 - offset
def mean_water_jump(offset=0x100):
    return V.s3k_water_y.set(V.camera_native_y + (0x70 - offset))


# an eased act starts settled at its loaded line (CheckLevelForWater), at Water_speed 1 & w/ the latch clear
def water_load(c, water: WaterTable, act):
    rules = _for(water, act)
    if rules is None or js_truthy(rules.get('snap')):
        return []
    line = _for(c['actData'], act)['water']
    return [V.s3k_water_y.set(line), V.s3k_water_target.set(line),
            *([V.s3k_water_speed.set(1), V.s3k_water_latch.set(0)] if js_truthy(rules.get('latch')) else [])]


# s3k_water_tick's body (engine/game.py's waterTick fragment) for a build's acts; before[act] runs right after the
# tick records its shift state, and on_latch(shake) is the zone's latch hook
# * before keeps the js's string act keys, as a zone's json-shaped table does
def water_tick(c, water: WaterTable, *, before=None, on_latch=None):
    before = {} if before is None else before
    on_latch = (lambda *_: []) if on_latch is None else on_latch

    # the native camera's left edge (Camera_X_pos), which the source's tables test
    def left():
        return V.camera_native_x - 0xa0

    def act_tick(act):
        rules = _for(water, act)
        if rules is None:
            return [V.s3k_water_shifted.set(0), V.s3k_water_visual_y.set(V.s3k_water_y)]
        levels = rules.get('levels') or []
        hold, freeze, latch, retreat = rules.get('hold'), rules.get('freeze'), rules.get('latch'), rules.get('retreat')
        own_before = _for(before, act)
        own_before = [] if own_before is None else own_before

        # each later level whose threshold the edge passed replaces the one before; the last also holds under hold
        def passed(level, i):
            if i == len(levels) - 1 and hold:
                return hold() | (left() > level['fromLeft'])
            return left() > level['fromLeft']

        def schedule(put):
            return [when(passed(level, i), [put(_up(level['y']))]) if i else put(_up(level['y']))
                    for i, level in enumerate(levels)]

        if js_truthy(rules.get('snap')):
            shifts = schedule(lambda level: V.s3k_water_y.set(level))
            # a line up to drawFrom stays physics-only, unless the hold shows it
            if 'drawFrom' not in rules:
                visual = V.s3k_water_visual_y.set(V.s3k_water_y)
            else:
                draw_from = rules['drawFrom']
                shown = hold() | (left() > draw_from) if hold else left() > draw_from
                visual = [V.s3k_water_visual_y.set(-100000), when(shown, [V.s3k_water_visual_y.set(V.s3k_water_y)])]
            return [
                # hold the old level so a shift can retire the splash drawn at it
                V.s3k_water_shifted.set(V.s3k_water_y), own_before,
                shifts, L.water_surface.replace(1, V.s3k_water_y),
                V.s3k_water_shifted.set(1 - V.s3k_water_shifted.eq(V.s3k_water_y)),
                visual,
            ]
        to_target = schedule(lambda level: V.s3k_water_target.set(level))
        # loc_6DF6 & loc_6E14: below keepFrom a latched target retreats; at or past it the latch, once set, moves the target
        latched = when(left() < latch['keepFrom'], [
            when(V.s3k_water_target.eq(_up(latch['y'])), [
                V.s3k_water_target.set(_up(retreat['y'])), V.s3k_water_speed.set(retreat['speed']),
            ]),
        ], else_=[
            when(~V.s3k_water_latch, [when(~(left() < latch['fromLeft']), [V.s3k_water_latch.set(1)])]),
            when(V.s3k_water_latch & ~V.s3k_water_target.eq(_up(latch['y'])), [
                on_latch(left() < latch['shakeBelow']), V.s3k_water_target.set(_up(latch['y'])),
            ]),
        ]) if js_truthy(latch) else []
        # DynamicWaterHeight moves the mean toward the target by Water_speed a tick, one step a tick, so a gap under the
        # speed steps past the target & back the next tick
        speed = V.s3k_water_speed if js_truthy(latch) else 1
        fall = 0 - V.s3k_water_speed if js_truthy(latch) else -1
        return [
            V.s3k_water_shifted.set(0), own_before,
            # a hook's reporter needn't be a block, so the explicit not_
            when(not_(freeze()), to_target) if freeze else to_target, latched,
            when(V.s3k_water_y < V.s3k_water_target, [V.s3k_water_y.change(speed)], else_=[
                when(V.s3k_water_y > V.s3k_water_target, [V.s3k_water_y.change(fall)]),
            ]),
            L.water_surface.replace(1, V.s3k_water_y), V.s3k_water_visual_y.set(V.s3k_water_y),
        ]

    return [for_act(c['acts'], 1, act_tick(1), act_tick(2))]


# whether a chunk id's cell row cy can ever show wet art, as (chunk_id, cy) -> bool, from the map's layout & one act's
# water rules at cell_size px cells; reach & camera bounds: engine/NOTES.md#water_reach
# * the water tick reads the previous tick's camera (s3k_water_tick runs before camera_tick), so a camera that
#   crossed a threshold this tick still draws over the level the old camera set
def water_reach(rules: WaterRules, map: ActMap, view, cell_size):
    reach, k = water_reach_cells(rules, map, view, cell_size)
    return lambda id, cy: id * k + cy in reach


# water_reach's cells as the set of chunk_id * k + cy & k, the cell rows a chunk holds; engine/compose.py --water
# prints the set for tools/replay/reach-check.mjs, so the gate checks traces against the rule the build pruned by
def water_reach_cells(rules: WaterRules, map: ActMap, view, cell_size):
    half_width = view['halfWidth']
    behind = half_width - 0xa0 + view['cameraLeadMax'] + 0x10
    layout, width_chunks = map['layout'], map['widthChunks']
    # a partial last row still counts, as the js loops while row < layout length / width; k stays the js's quotient,
    # so a cell size that doesn't divide 128 still visits its last partial cell row
    rows, k, reach = math.ceil(len(layout) / width_chunks), 128 / cell_size, set()
    levels, draw_from, fill = rules.get('levels') or [], rules.get('drawFrom', 0), rules.get('fill') or []

    def ids_from(row, column):
        return [*layout[row * width_chunks + max(0, column):(row + 1) * width_chunks], *fill]

    def wet_from(row, column, line):
        for cy in range(math.ceil(k)):
            if row * 128 + cy * cell_size >= line:
                reach.update(id * k + cy for id in ids_from(row, column))

    if js_truthy(rules.get('snap')):
        for n, level in enumerate(levels):
            last = n == len(levels) - 1
            if not last and levels[n + 1]['fromLeft'] <= draw_from:
                continue
            start = max(level['fromLeft'], draw_from) - behind
            left = min(start, rules['holdCentre'] - half_width) if last and 'holdCentre' in rules else start
            for row in range(rows):
                wet_from(row, math.floor((left - 96) / 128), level['y'])
    else:
        top = rules.get('top')
        if top is None and not levels:
            raise ValueError('A zone-driven water act needs its top, the highest line its code sets')
        if top is None:
            lines = [level['y'] for level in levels]
            if js_truthy(rules.get('latch')):
                lines += [rules['latch']['y'], rules['retreat']['y']]
            top = min(lines, default=math.inf)
        for row in range(rows):
            wet_from(row, 0, top)
    return reach, k


# an unreachable wet cell draws its dry cell's entry (a pruning bug shows dry art, never a broken costume); a reachable
# one w/o art over a drawn dry cell throws; entries are engine/world/terrain.py cell_slots' passes over dry & wet
def prune_water(entries, k, reachable, act):
    n = k * k
    for pass_, slots in zip(('low', 'high'), entries):
        for at in range(0, len(slots), 2 * n):
            chunk = at // (2 * n)
            for c in range(n):
                if not reachable(chunk, c // k):
                    slots[at + n + c] = slots[at + c]
                elif slots[at + c] is not None and slots[at + n + c] is None:
                    raise ValueError(f'Act {act} chunk {chunk} {pass_} cell {c} can show wet art but has none')


# the water's sprites: the surface (opt-out: AIZ draws none, as Obj_HCZWaveSplash spawns only in hydrocity) stamps its
# polish waterSurface tiles along the drawn line, and the effects sprite the entry splash & the run spray
def water_sprites(c: PresentationContext, *, surface=True):
    view, place = c['view'], c['place']
    sprites = []
    if surface:
        # the surface stamps its tiles left to right across the view at the water line
        surface_animation = c['polish']['animations']['waterSurface']
        surface_width = surface_animation['width']
        surface_tiles = math.ceil(view['width'] / surface_width) + 1
        if js_truthy(surface_animation.get('left')):
            raise ValueError('The water surface animation must not mirror')
        surface_stamp = stamper(view)

        # the drawn line's y in the view
        def line():
            return V.s3k_water_visual_y - V.camera_y

        sprites.append(sprite('s3k_water_surface', 'Hydrocity Water Surface', [
            *[declare(id) for id in ('s3k_surface_column', 's3k_surface_frame')],
            *c['animationLists']('s3k_surface', surface_animation),
        ], [
            # like s3, the first area's physics-only water draws no surface or tint
            receive('s3k_surface_render', 'water_surface_render', [
                when((active() & detailed()) & ((line() > -196) & (line() < 196)), [
                    V.s3k_surface_frame.set(L.s3k_surface_right[c['animationIndex'](surface_animation, V.stage_ticks)]),
                    V.s3k_surface_column.set(floor((V.camera_x - view['halfWidth']) / surface_width)),
                    repeat(surface_tiles, [
                        surface_stamp((V.s3k_surface_column + 0.5) * surface_width - V.camera_x,
                                      line(), V.s3k_surface_frame),
                        V.s3k_surface_column.change(1),
                    ]),
                ]),
            ]),
        ], [], {'size': 200}))
    splash = when(active() & (V.water_splash_ticks > 0), [
        costume(join('water-splash-', floor((12 - V.water_splash_ticks) / 3) % 4)),
        block('motion_pointindirection', {'DIRECTION': 90}),
        place(V.water_splash_x - V.camera_x, V.water_splash_y - V.camera_y), stamp(),
    ], else_=[when(active() & V.s3k_water_running, [
        # the run spray trails behind sonic, so it mirrors w/ his facing
        costume(join('water-splash-2-', floor(V.stage_ticks / 2) % 5)),
        block('motion_setrotationstyle', {}, {'STYLE': 'left-right'}),
        block('motion_pointindirection', {'DIRECTION': 90 * V.facing}),
        place(V.player_x - V.camera_x, V.s3k_water_visual_y - V.camera_y), stamp(),
    ])])
    sprites.append(sprite('s3k_water_effects', 'Hydrocity Water Effects', [],
                          [receive('s3k_water_effects_render', 'water_render', [splash])], [], {'size': 200}))
    return sprites


# the surface & splash art for water_sprites' sprites, at bitmap resolution 2 for their doubled size
def water_media(c: PresentationContext, *, surface=True):
    splashes = [a for a in c['catalog']['objects']
                if a.get('kind') in ('water-splash', 'water-splash-2') and not js_truthy(a.get('wet'))]
    return {
        'surface': [{'targetName': 'Hydrocity Water Surface', 'entries': c['polish']['water'], 'bitmapResolution': 2}]
        if surface else [],
        'effects': [{'targetName': 'Hydrocity Water Effects', 'entries': splashes, 'bitmapResolution': 2}],
    }
