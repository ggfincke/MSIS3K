# zones/marble-garden/game.py
# marble garden's game descriptor: the miniboss arena, the story's clear & act switch, the end boss & the world shake

from typing import TYPE_CHECKING

from engine.core.blocks import V, call, procedure
from engine.player.characters import characters_live
from engine.game import create_game
from engine.session.game_parts import GameParts, flat
from engine.world.shake import view_shake
from zones.marble_garden.bosses.miniboss import boss_game
from zones.marble_garden.bosses.end_boss import boss2_game
from zones.marble_garden.manifest import manifest
from zones.marble_garden.objects.machinery import sidekick_move
from zones.marble_garden.events.story import story_game
from zones.marble_garden.world.world import shake_tick

if TYPE_CHECKING:
    from engine.game import MultiZone

# * the game fragments merge in this order: the miniboss (act 1 arena), the story, the end boss (arena & tails'
# carry); a field takes every part's blocks in that order (engine/session/game_parts.py GameParts)
PARTS = GameParts([boss_game, story_game, boss2_game], 'Marble Garden')


# each field is called w/ engine/game.py's c = {view, acts, has, both, half, actData}
ZONE = {
    'sidekickMove': sidekick_move,
    'cameraLock': PARTS.blocks('cameraLock'), 'cameraReset': PARTS.blocks('cameraReset'),
    # ShakeScreen_Setup after the camera's clamp; MGZ1_ScreenEvent & MGZ2_ScreenEvent add its offset to the drawn camera
    # only (Camera_Y_pos_copy), unless the shake option is off, and view_restore takes it back off
    'cameraTick': lambda c: [*PARTS.each('cameraTick', c), call('mgz_shake_tick')],
    # engine/world/shake.py's view_shake takes no c
    'viewShake': lambda c: view_shake(),
    # the zone's game procedures in push order: mgz_boss_arena_tick, mgz_events_tick, mgz_boss2_arena_tick,
    # mgz_shake_tick; mgz_shake_tick is world.py's shake_tick: ShakeScreen_Setup & Do_ShakeSound on the drawn camera, &
    # the cloud drift
    'gameProcedures': lambda c: [*flat(PARTS.each('gameProcedures', c)), procedure('mgz_shake_tick', shake_tick(c))],
    'loadExtra': lambda c, act: PARTS.each('loadExtra', c, act), 'stageStart': PARTS.blocks('stageStart'),
    'actClear': story_game['actClear'], 'afterResultsStart': PARTS.flat_blocks('afterResultsStart'),
    'transitionSign': PARTS.blocks('transitionSign'),
    'resultsDone': story_game['resultsDone'], 'transitionTail': PARTS.blocks('transitionTail'),
    'bossPlayerTick': PARTS.blocks('bossPlayerTick'), 'playTail': PARTS.blocks('playTail'),
    # only the end boss blends a value of its own w/ the camera
    'blend': boss2_game['blend'],
}


# objects: objects.py's result, for its row ranges, row fill & act 2's mgz-tails row; acts: the held acts; received:
# the messages other targets receive, so the clock sends only those render slots; the zone's catalog & that row reach
# story.py's events & boss2.py's blend as c['catalog'] & c['tailsRow'] beside engine/game.py's c
def create_mgz_game(*, view, objects, acts, received, catalog, multi: MultiZone | None = None):
    own = {'catalog': catalog, 'tailsRow': objects['tailsRow']}
    zone = {**ZONE, **{field: lambda c, hook=ZONE[field]: hook({**c, **own}) for field in ('gameProcedures', 'blend')}}
    if characters_live(view) and 2 in acts:
        # tails and knuckles dangle in front of the slope while their hands hold the pulley ring
        zone['renderOrder'] = {'playerInFront': (V.s3k_char > 0) & V.obj_player_pose.eq('hang')}
    return create_game(zone=zone, manifest=manifest, view=view, row_ranges=objects['metadata']['rowRanges'], acts=acts,
                       rows_fill=objects['rowsFill'], received=received, multi=multi)
