# zones/launch-base/game.py
# compose launch base's game from the scaffold's act handoff and each wave unit's story, boss and water parts

from engine.core.blocks import V, call, procedure
from engine.player.characters import CHAR, characters_live
from engine.game import create_game
from engine.session.game_parts import GameParts, flat
from engine.world.water import water_load, water_state, water_tick
from zones.launch_base.world import act2_layout, death_egg, water
from zones.launch_base.objects import carriers
from zones.launch_base.events import end, triggers as events
from zones.launch_base.bosses import end_boss, miniboss
from zones.launch_base.events import launch_intro
from zones.launch_base.events import tower_cutscene
from zones.launch_base.manifest import manifest
from zones.launch_base.world.rider_layers import player_order
from zones.launch_base.world.rider_render import sidekick_on_drum
from zones.launch_base.events.transition import transition_part
from zones.launch_base.world.world import background_tick

WATER = {int(act): rules for act, rules in manifest['water'].items()}
# * the unit parts merge in story order: act 1's events, the miniboss, act 2's water, the end boss, the death egg, the
# exit; the scaffold's handoff goes first and reads the others' handoffGate & afterSwap
UNIT_PARTS = [events.game, {'bossPlayerTick': tower_cutscene.boss_player_tick}, miniboss.game, act2_layout.game, water.game,
              end_boss.game, death_egg.game, end.game]
PARTS = GameParts([transition_part(UNIT_PARTS), *UNIT_PARTS], 'Launch Base')
JOINED = ('cameraLock', 'cameraReset', 'capture', 'playTail', 'transitionSign', 'transitionTail', 'viewShake',
          'bossPlayerTick')
OWNED = ('actClear', 'actSwap', 'transitionPlayer', 'sidekickMove', 'blend', 'easeTargets', 'renderOrder',
         'autoscroll', 'apparentAct')


def _stage_state(c):
    state = {name: value for part in PARTS.each('stageState', c) if part for name, value in part.items()}
    if not characters_live(c['view']):
        # the single-character build reads the same route and sign selector as the other profiles
        state['s3k_char'] = CHAR['sonic']
    return state


def _load_extra(c, act):
    line = water_load(c, WATER, act) if act in WATER else [V.s3k_water_y.set(c['actData'][act]['water'])]
    drift = [V.lbz2_bg_drift.set(0)] if act == 2 else []
    return [*line, *drift, *PARTS.each('loadExtra', c, act)]


def _camera_tick(c):
    return [*PARTS.each('cameraTick', c), *water.scenery_tick(c), call('lbz_background_tick')]


OWNED_PARTS = PARTS.owned(OWNED)
ZONE = {
    **{field: PARTS.blocks(field) for field in JOINED},
    **OWNED_PARTS,
    'renderOrder': {**(OWNED_PARTS.get('renderOrder') or {}), 'rearPlayers': player_order,
                    'sidekickOwnPriority': sidekick_on_drum()},
    'cameraTick': _camera_tick, 'afterPlayers': lambda c: [*launch_intro.tick(c), *water.after_players(c)],
    'playerContacts': tower_cutscene.player_contacts,
    'stageState': _stage_state,
    'stageStart': lambda c: [V.s3k_card_at.set(0), *PARTS.each('stageStart', c)],
    'loadExtra': _load_extra,
    'gameProcedures': lambda c: [*flat(PARTS.each('gameProcedures', c)),
                                 procedure('lbz_background_tick', background_tick(c), label='drift the clouds')],
    'afterResultsStart': PARTS.flat_blocks('afterResultsStart'),
    'resultsDone': PARTS.folded('resultsDone'),
    # the water unit's own tick & state replace the engine's static line at $65E once it sets them
    'waterState': water.game.get('waterState') or (lambda c: water_state(c, WATER)),
    'waterTick': water.game.get('waterTick') or (lambda c: water_tick(c, WATER)),
    'startNewLevel': True,
    'playerHold': True,
    'controlLock': True,
    'titleCard': True,
}


def _sidekick_move(c, ordinary):
    movement = carriers.sidekick_move(c, ordinary)
    story = ZONE.get('sidekickMove')
    return tower_cutscene.sidekick_move(c, story(c, movement) if story else movement)


def create_lbz_game(*, view, row_ranges, acts, rows_fill, received, multi=None):  # noqa: PLR0913
    zone = {**ZONE, 'sidekickMove': _sidekick_move}
    return create_game(zone=zone, manifest=manifest, view=view, row_ranges=row_ranges, acts=acts, rows_fill=rows_fill,
                       received=received, multi=multi)
