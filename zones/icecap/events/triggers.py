# zones/icecap/events/triggers.py
# load the next map at the overlap while keeping the current act label through results

from engine.core.blocks import V, call, procedure, when
from engine.game import GameFragments

from zones.icecap.events.intro import stop_opening
from zones.icecap.manifest import manifest


def _handoff(c):
    shift = manifest['actShift']
    next_left = V.camera_native_x + shift['x'] - c['half']
    next_player_x = V.player_x + shift['x']
    next_player_y = V.player_y + shift.get('y', 0)
    inside = (next_left > -1) & (next_player_x > 16) & (next_player_y < 0)
    inside = inside & (next_player_y > -c['actData'][2]['height'])
    ready = V.s3k_act.eq(1) & V.s3k_act_shown.eq(1) & V.s3k_transition_state.eq(0)
    return [when(ready & inside & V.s3k_dead.eq(0) & ~V.obj_controlled, [call('s3k_act_swap')])]


def _after_swap(c):
    line = c['actData'][2]['water']
    return [*stop_opening(), V.s3k_water_y.set(line), call('s3k_water_tick'), V.pending_load.set(1)]


events_game: GameFragments = {
    'apparentAct': True,
    'checkpointAct': True,
    'actSwap': _after_swap,
    'gameProcedures': lambda c: [procedure('icz_map_handoff', _handoff(c),
              label='cross into the second map',
              comment='Load the second map before the miniboss. Shift both players and the camera together. The HUD keeps Act 1 until the sign and results finish.')] if c['both'] else [],
    'playTail': lambda c: [call('icz_map_handoff')] if c['both'] else [],
}
