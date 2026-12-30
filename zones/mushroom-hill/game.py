# zones/mushroom-hill/game.py
# compose mushroom hill's game from the start positions and each unit's world, story and boss parts

from engine.core.acts import for_act
from engine.core.blocks import V, when
from engine.core.js_compat import keyed
from engine.game import GAME_FIELDS, GameFragments, create_game
from engine.player.characters import CHAR, MODE, characters_live
from engine.session.game_parts import GameParts, flat
from zones.mushroom_hill.bosses import end_boss, miniboss
from zones.mushroom_hill.events import story
from zones.mushroom_hill.manifest import manifest
from zones.mushroom_hill.objects import badniks, mushrooms, vines
from zones.mushroom_hill.world import pollen, world


# Levels/MHZ/Start Location/Knuckles: his act 1 start is his own, and act 2's is sonic's
def _knuckles_start(c):
    if not characters_live(c['view']):
        return []
    x, y = keyed(manifest['acts'], 1)['knucklesStart']
    start = when(V.s3k_character.eq(MODE['knuckles']), [V.checkpoint_x.set(x), V.checkpoint_y.set(y)])
    return for_act(c['acts'], 1, [start])


def _scaffold_state(c):
    # the single-character build reads the same route and sign selector as the other profiles
    return {} if characters_live(c['view']) else {'s3k_char': CHAR['sonic']}


# the title card shows from a stage's first tick & the starts come before the units' own, so the story may move them
SCAFFOLD: GameFragments = {
    'stageState': _scaffold_state,
    'stageStart': lambda c: [V.obj_checkpoint_number.set(0), V.s3k_card_at.set(0), _knuckles_start(c)],
}
# * the parts merge in story order: the world, the objects, the opening & switches, the miniboss, the end boss
# the parachute's half of the cpu's ride comes from its own module function, as its rider hooks do in objects/carriers.py
UNIT_PARTS = [world.game, {**mushrooms.game, 'sidekickMove': mushrooms.sidekick_move}, vines.game, badniks.game, story.game,
              miniboss.game, end_boss.game]
PARTS = GameParts([SCAFFOLD, *UNIT_PARTS], 'Mushroom Hill')

# each part's blocks in order, w/ whatever arguments the hook takes
JOINED = ('cameraLock', 'cameraReset', 'viewShake', 'capture', 'loadExtra', 'stageStart', 'mapStart',
          'checkpointSave', 'checkpointLoad', 'transitionSign', 'transitionTail', 'afterPlayers', 'bossPlayerTick',
          'playTail', 'actSwap', 'endingStart', 'endingTick')
# the same, one entry a block, for the fields the engine reads entry by entry
FLAT = ('gameProcedures', 'afterResultsStart')
# (c, value, ...) -> value, each part wrapping the one before's
FOLDED = ('resultsDone', 'transitionPlayer', 'sidekickMove', 'playerContacts')
# switches any part may turn on
FLAGS = ('checkpointAct', 'levelStarted', 'starPostHit', 'gradualBounds')
OWNED = ('actClear', 'easeTargets', 'autoscroll', 'apparentAct')
MERGED = ('stageState', 'blend', 'renderOrder', 'cameraTick')
ALWAYS = ('titleCard', 'playerHold', 'controlLock', 'startNewLevel', 'killFromBound')
JOINS = (*JOINED, *FLAT, *FOLDED, *FLAGS, *OWNED, *MERGED, *ALWAYS)


def _check_parts():
    for part in PARTS.parts:
        for field in part:
            if field not in GAME_FIELDS:
                raise ValueError(f'A Mushroom Hill game part sets {field}, which is no game field')
            if field not in JOINS:
                raise ValueError(f'Mushroom Hill does not join the game field {field}')


def _used(field):
    return any(field in part for part in PARTS.parts)


def _joined(field):
    return lambda *args: PARTS.each(field, *args)


def _camera_tick(c):
    # act 2 samples the view after the crash shake. the arena can also move the lower bound
    return [
        *PARTS.each('cameraTick', c),
        for_act(c['acts'], 2, pollen.visibility_blocks()),
        V.kill_y.set(V.s3k_cam_min_y - 0x70),
    ]


# the contacts also say which player's record is live
def _folded(field):
    def hook(c, value, **player):
        for part in PARTS.parts:
            if field in part:
                value = part[field](c, value, **player)
        return value

    return hook


def _stage_state(c):
    state = {}
    for values in PARTS.each('stageState', c):
        if clash := state.keys() & dict(values).keys():
            raise ValueError(f'Mushroom Hill game parts both declare {sorted(clash)}')
        state.update(values)
    return state


def _merge(field, values):
    """Join dicts of lists and dicts key by key; a plain value may have only one owner."""
    merged = {}
    for value in values:
        for key, entry in dict(value).items():
            if key not in merged:
                merged[key] = entry
            elif isinstance(entry, dict):
                merged[key] = _merge(f'{field}.{key}', [merged[key], entry])
            elif isinstance(entry, (list, tuple)):
                merged[key] = [*merged[key], *entry]
            else:
                raise ValueError(f'Mushroom Hill game parts both set {field}.{key}')
    return merged


# a part may name a single render id or resume where the join needs a list
def _render_order():
    def listed(order):
        spread = {side: {id: [sent] if isinstance(sent, str) else sent for id, sent in order[side].items()}
                  for side in ('before', 'after') if side in order}
        resume = order.get('resume')
        return {**order, **spread, **({'resume': [resume]} if isinstance(resume, dict) else {})}

    return _merge('renderOrder', [listed(part['renderOrder']) for part in PARTS.parts if 'renderOrder' in part])


def _zone():
    _check_parts()
    return {
        **{field: _joined(field) for field in JOINED if _used(field)},
        **{field: (lambda c, field=field: flat(PARTS.each(field, c))) for field in FLAT if _used(field)},
        **{field: _folded(field) for field in FOLDED if _used(field)},
        **{field: True for field in FLAGS if any(part.get(field) for part in PARTS.parts)},
        **PARTS.owned(OWNED),
        'stageState': _stage_state,
        'cameraTick': _camera_tick,
        **({'blend': lambda c: _merge('blend', PARTS.each('blend', c))} if _used('blend') else {}),
        **({'renderOrder': _render_order()} if _used('renderOrder') else {}),
        **dict.fromkeys(ALWAYS, True),
    }


def create_mhz_game(*, view, row_ranges, acts, rows_fill, received, multi=None):  # noqa: PLR0913
    return create_game(zone=_zone(), manifest=manifest, view=view, row_ranges=row_ranges, acts=acts, rows_fill=rows_fill,
                       received=received, multi=multi)
