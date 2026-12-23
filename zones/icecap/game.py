# zones/icecap/game.py
# compose icecap's opening, map handoff, arena, results and act water rules

from engine.core.acts import for_act
from engine.core.blocks import L, V, when
from engine.game import create_game
from engine.session.game_parts import GameParts
from engine.world.water import water_load, water_state, water_tick
from zones.icecap.bosses.arenas import boss_game
from zones.icecap.events.end import end_game
from zones.icecap.events.triggers import events_game
from zones.icecap.events.intro import intro_game, opening_declarations, opening_procedures
from zones.icecap.objects.machinery import sidekick_move
from zones.icecap.manifest import manifest
from zones.icecap.world.scenery import ACT2_CAVE, ACT2_SEAM_PALETTE, CAVE_READY_TICK, cave_update

WATER = {int(act): rules for act, rules in manifest['water'].items()}
PARTS = GameParts([intro_game, events_game, boss_game, end_game], 'IceCap')
JOINED = ('cameraLock', 'capture', 'playTail', 'transitionSign',
          'transitionTail')


def _stage_state(c):
    return {ACT2_CAVE: 0, ACT2_SEAM_PALETTE: 0, CAVE_READY_TICK: 0, 'icz_column_shake': 0,
            'icz_splash_started': -36, 'icz_splash_x': 0,
            **{name: value for state in PARTS.each('stageState', c) if state for name, value in state.items()}}


def _view_shake(c):
    offset = L.icz_column_shake_offsets[V.icz_column_shake]
    return [
        *PARTS.each('viewShake', c),
        when(V.opt_shake & V.s3k_dead.eq(0) & (V.icz_column_shake > 0), [
            V.s3k_shake_y.change(0 - offset), V.camera_y.change(0 - offset),
        ]),
    ]


def _load_extra(c, act):
    water = water_load(c, WATER, act)
    if act not in WATER:
        water = [V.s3k_water_y.set(c['actData'][act]['water'])]
    return [*water, V.icz_splash_started.set(-36), *PARTS.each('loadExtra', c, act)]


ZONE = {
    **{field: PARTS.blocks(field) for field in JOINED},
    **PARTS.owned(('actClear', 'apparentAct', 'checkpointAct')),
    'playTail': lambda c: [*PARTS.each('playTail', c), for_act(c['acts'], 2, [
        when(V.water_splash_ticks.eq(12) & ~V.water_before.eq(V.in_water), [
            V.icz_splash_started.set(V.stage_ticks + 1), V.icz_splash_x.set(V.water_splash_x),
        ]),
    ])],
    'cameraReset': lambda c: [*PARTS.each('cameraReset', c), for_act(c['acts'], 2, cave_update(reset=True))],
    'actSwap': lambda c: [*PARTS.each('actSwap', c), *cave_update(from_act1=True)],
    'stageState': _stage_state,
    'blend': lambda c: {'scalars': ['icz_entry_board_x', 'icz_entry_board_y', 'icz_entry_snow_offset']
                        if c['has'](1) else []},
    'viewShake': _view_shake,
    'renderOrder': {'before': {'terrain_high_render': ['icz_railing_render']}},
    'cameraTick': lambda c: [*PARTS.each('cameraTick', c), for_act(c['acts'], 2, cave_update()),
                             when(V.icz_column_shake > 0, [V.icz_column_shake.change(-1)])],
    'stageStart': lambda c: [V.s3k_card_at.set(0), V.icz_column_shake.set(0), *PARTS.each('stageStart', c)],
    'loadExtra': _load_extra,
    'afterResultsStart': PARTS.flat_blocks('afterResultsStart'),
    'resultsDone': PARTS.folded('resultsDone'),
    'waterState': lambda c: water_state(c, WATER),
    'waterTick': lambda c: water_tick(c, WATER),
    'startNewLevel': True,
    'playerHold': True,
    'controlLock': True,
    'titleCard': True,
}


def create_icz_game(*, view, row_ranges, acts, rows_fill, received, rows=None, multi=None):  # noqa: PLR0913
    has_freezer = any(row['kind'] == 'freezer' for row in rows or [])

    def move_partner(c, movement):
        return sidekick_move(c, movement) if has_freezer else movement

    zone = {
        **ZONE, 'sidekickMove': move_partner,
        'gameProcedures': lambda c: [*opening_procedures(c, received), *PARTS.flat_blocks('gameProcedures')(c)],
    }
    game = create_game(zone=zone, manifest=manifest, view=view, row_ranges=row_ranges, acts=acts, rows_fill=rows_fill,
                       received=received, multi=multi)
    if 1 in acts:
        game['declarations'].extend(opening_declarations())
    return game
