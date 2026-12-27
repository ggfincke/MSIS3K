# zones/carnival-night/game.py
# carnival night's game descriptor: act 2's water & the parts merge of act 1's end, act 2's story & act 2's end

from typing import TYPE_CHECKING

from engine.core.acts import for_act
from engine.core.blocks import V
from engine.game import create_game
from engine.session.game_parts import GameParts
from engine.core.js_compat import js_entries
from engine.player.characters import characters_live
from engine.world.water import water_load, water_state, water_tick
from zones.carnival_night.bosses.miniboss import boss_game
from zones.carnival_night.events.end import end_game
from zones.carnival_night.events.triggers import events_game
from zones.carnival_night.events.intro import intro_game
from zones.carnival_night.manifest import manifest
from zones.carnival_night.objects.machinery import sidekick_move
from zones.carnival_night.events.story import story_game, story_rows

if TYPE_CHECKING:
    from engine.game import MultiZone

# act 2's water as engine/world/water.py rules (manifest.json water), native y-down: CheckLevelForWater starts sonic at
# StartingWaterHeights' $A90 (no Water_flag for knuckles); the Target_water_level writers come w/ act 2's story
# * zones/carnival-night/world/world.py prunes the wet art no camera can show from these rules (engine/world/water.py water_reach)
WATER = {int(act): dict(rules) for act, rules in js_entries(manifest['water'])}
water = WATER

# * the game parts merge in this order: act 1's tails intro, miniboss & events, then act 2's story & end; a joined
# field takes every part's blocks in that order (detail: zones/carnival-night/docs/NOTES.md#PARTS)
PARTS = [intro_game, boss_game, events_game, story_game, end_game]
JOIN = GameParts(PARTS, 'Carnival Night')
# the fields whose parts' blocks join in PARTS order (each c -> blocks, the engine's default [] where none answers)
JOINED = ('cameraLock', 'cameraReset', 'cameraTick', 'viewShake', 'capture', 'transitionSign', 'transitionTail',
          'bossPlayerTick', 'playTail')
# the fields at most one part sets, passed on as that part's own; left out where none does, since the engine reads
# some by their presence (renderOrder, actSwap, easeTargets, autoscroll)
OWNED = ('actClear', 'renderOrder', 'actSwap', 'easeTargets', 'autoscroll')


# the scalars the phases' jobs share, each w/ its writer -> readers; a part declares its own
# through its stageState, merged after these
def _interface_state(c):
    act1 = {
        # events.py: CNZ1_BackgroundEvent's routine (0 normal, 4 boss start, 8 boss, $C after, $10 & $14 refresh, $18)
        'cnz_bg': 0,
        # events.py -> world.py: the arena plane's y offset under the scroll controller (Events_bg+$08)
        'cnz_bg_offset': 0,
        # events.py: the scroll controller's 16.16 speed
        'cnz_bg_speed': 0,
        # events.py: Obj_CNZMinibossScrollControl's routine (init, main, wait, slow, wait2, wait3, done)
        'cnz_scroll': 0,
        # boss.py -> events.py: the miniboss has started the scroll controller
        'cnz_scroll_start': 0,
        # events.py -> world.py: Pal_CNZMiniboss on the arena floor cells (1 on), $020 once defeated
        'cnz_arena_palette': 0,
        # boss.py -> world.py: the miniboss hit flash on the arena floor cells (1 on its flash ticks)
        'cnz_arena_flash': 0,
        # events.py -> boss.py: Events_bg+$04, $20 more for each arena floor line the top has emptied
        'cnz_arena_lower': 0,
        # events.py -> world.py: +1 on every arena cell write, so cached bands redraw
        'cnz_arena_art': 0,
        # boss.py -> events.py: the native position of the arena cell the top just broke (cnz_arena_hole)
        'cnz_hole_x': 0, 'cnz_hole_y': 0,
        # boss.py -> events.py: the miniboss is defeated (the Events_fg_5 handshake)
        'cnz_boss_defeated': 0,
        # events.py -> world.py & the floor rows: Background_collision_flag, sonic stands on the arena plane's floor
        'cnz_bg_collision': 0,
    } if c['has'](1) else {}
    act2 = {
        # story.py -> world.py & the draw: 0 lit, 1 bright (Pal_CNZFlash+0), 2 dark (Pal_CNZFlash+$40)
        'cnz_lights': 0,
        # story.py & end.py -> world.py & the draw: line 2 as 0 Pal_CNZ, 1 knuckles, 2 end boss, 3 end boss flash
        'cnz_line2': 0,
        # kinds/act2_story.py: _unkFAA2, a flagged cork floor has raised the water once
        'cnz_water_cork': 0,
        # kinds/act2_story.py: _unkFAA3, knuckles' first button armed the drain button
        'cnz_drain_armed': 0,
        # end.py -> kinds/carriers.py cannon_ride: the outro cannon fires at its angle $12 w/o a press
        'cnz_cannon_force': 0,
    } if c['has'](2) else {}
    # every job that writes a layout list at run time (events.py, kinds/act2_story.py, end.py) -> world.py's band key
    return {**act1, **act2, 'cnz_layout_epoch': 0}


def _stage_state(c):
    state = _interface_state(c)
    for part in PARTS:
        if 'stageState' in part:
            state.update(part['stageState'](c))
    return state


# a dry act's start puts the line back at its own (the act data's far line, as the boot's): its water tick only
# copies s3k_water_y to the drawn line, so act 2's level would else pick act 1's wet costumes & reach the checkpoint's
# saved level (NOTES.md#stage-start)
def _dry_start(c):
    wet = [act for act in c['acts'] if act in WATER]
    if not wet:
        return []
    return [for_act(c['acts'], act, [V.s3k_water_y.set(c['actData'][act]['water'])])
            for act in c['acts'] if act not in wet]


# the display-rate blend's own values (engine/game.py _interpolation), each drawn beside a blended sonic or camera:
# the sonic-alone tails actor, the arena plane's rise & the cutscene knuckles' rows, which the draw list never holds
def _blend(c, knuckles):
    return {
        'scalars': ['cnz_tails_x', 'cnz_tails_y', 'cnz_bg_offset'] if c['has'](1) else [],
        'rows': knuckles if c['has'](2) else [],
    }


# each field is called w/ engine/game.py's c = {view, acts, has, both, half, actData}
ZONE = {
    'sidekickMove': sidekick_move,
    **{field: JOIN.blocks(field) for field in JOINED},
    # the dry act's line, then the parts' own stage starts
    'stageStart': lambda c: [_dry_start(c), *JOIN.each('stageStart', c)],
    # the zone's game procedures in PARTS order
    'gameProcedures': JOIN.flat_blocks('gameProcedures'),
    # act 2's water starts at its rest, then the parts' loads
    'loadExtra': lambda c, act: [
        water_load(c, WATER, act), *JOIN.each('loadExtra', c, act),
    ],
    'afterResultsStart': JOIN.flat_blocks('afterResultsStart'),
    'resultsDone': JOIN.folded('resultsDone'), 'transitionPlayer': JOIN.folded('transitionPlayer'),
    **JOIN.owned(OWNED),
    'stageState': _stage_state,
    # the cannon's blank anim $1C hides sonic (kinds/carriers.py cannon_ride)
    'playerHold': True,
    # the phases' engine features (engine/NOTES.md#create_game): the cutscenes' & outro's lock, the outro's
    # StartNewLevel & gradual bounds, and a star post's saved water level (Saved_mean_water_level)
    'controlLock': True, 'startNewLevel': True, 'gradualBounds': True, 'checkpointAct': True, 'starPostHit': True,
    'waterState': lambda c: water_state(c, WATER),
    'waterTick': lambda c: water_tick(c, WATER),
}


# row_ranges gives each act's obj_* row span from objects.py and rows_fill its procedure that fills the row lists stored
# empty; acts lists the acts this build holds; received is the messages the build's other targets receive, so the clock
# sends only the render slots something receives; rows is the objects' row receipt, for the knuckles rows' blend
def create_cnz_game(*, view, row_ranges, acts, rows_fill, received, rows, multi: MultiZone | None = None):
    found = story_rows(rows)
    knuckles = [found[key] for key in ('knux2a', 'knux2b') if key in found]
    zone = {**ZONE, 'blend': lambda c: _blend(c, knuckles)}
    return create_game(zone=zone, manifest=manifest, view=view, row_ranges=row_ranges, acts=acts, rows_fill=rows_fill,
                       received=received, multi=multi)
