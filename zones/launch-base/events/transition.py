# zones/launch-base/events/transition.py
# launch the players out of act 1's ground, start each character where the act places them and hand act 1's map to act 2's

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import V, call, procedure, when
from engine.player.characters import MODE, characters_live
from engine.game import GameFragments
from zones.launch_base.events import launch_intro
from zones.launch_base.manifest import manifest

# Levels/LBZ/Start Location/Knuckles/2.bin; knuckles' act 1 start is sonic's, and tails starts where sonic does
KNUCKLES_ACT2 = read_table('zones/launch-base/assets/tables/events-transition.json', 'KNUCKLES_ACT2', tuple, 2)
# builds without the miniboss handoff use the arena box position as their crossing point
PAST_ARENA_X = 0x3EC0


def act2_start(c):
    """Put Knuckles on his own act 2 start; the other modes keep the act's start."""
    if not characters_live(c['view']):
        return []
    x, y = KNUCKLES_ACT2
    return [when(V.s3k_character.eq(MODE['knuckles']), [V.checkpoint_x.set(x), V.checkpoint_y.set(-y)])]


def _ready(c):
    shift = manifest['actShift']
    next_left = V.camera_native_x + shift['x'] - c['half']
    inside = (next_left > -1) & (V.player_x > PAST_ARENA_X) & (V.player_y < 0)
    return V.s3k_act.eq(1) & V.s3k_transition_state.eq(0) & inside & V.s3k_dead.eq(0) & ~V.obj_controlled


def _handoff(c, gate):
    return [when(_ready(c) if gate is None else gate(c) & V.s3k_act.eq(1), [call('s3k_act_swap')])]


# a death after the swap restarts on act 2's own start, as a fresh act 2 does, and the act's art loads at once
def _after_swap(c):
    x, y = manifest['acts']['2']['start']
    return [V.checkpoint_x.set(x), V.checkpoint_y.set(y), *act2_start(c), call('s3k_water_tick'), V.pending_load.set(1)]


def transition_part(parts) -> GameFragments:
    """The scaffold's game part: knuckles' act 2 start, then act 1 -> 2 (the swap's tail runs each part's afterSwap)."""
    gate = next((part['handoffGate'] for part in parts if 'handoffGate' in part), None)
    return {
        'stageStart': lambda c: [V.obj_checkpoint_number.set(0), for_act(c['acts'], 2, act2_start(c))],
        'stageState': lambda c: launch_intro.STATE if c['has'](1) else {},
        'cameraReset': launch_intro.start,
        'actSwap': lambda c: [*_after_swap(c), *(part['afterSwap'](c) for part in parts if 'afterSwap' in part)],
        'gameProcedures': lambda c: [*launch_intro.procedures(c), *([procedure(
            'lbz_map_handoff', _handoff(c, gate), label='cross into act 2',
            comment=('Once the Act 1 results lock the player and capture the sign, load Act 2 under both players. '
                     'Move them and the camera 14848 pixels left while the Act 1 tally stays visible.'
                     if gate is not None else 'After the player passes the arena, shift both players and the camera '
                     '14848 pixels left into Act 2.'))] if c['both'] else [])],
        'playTail': lambda c: [call('lbz_map_handoff')] if c['both'] else [],
    }
