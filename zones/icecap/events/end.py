# zones/icecap/events/end.py
# drop the act sign, run the capsule clear and release the player for the zone exit

from engine.core.tables import read_table
from engine.core.animate import RANDOM_RESEED, flicker
from engine.core.blocks import V, broadcast, call, floor, procedure, repeat, when
from engine.player.characters import characters_live
from engine.objects.end_sign import act_relabel, end_sign, hidden_monitors
from engine.objects.rows import abs_, all_, get, put
from zones.icecap.events.intro import act2_checkpoint
from zones.icecap.objects.terrain import object_sensor

CAPSULE = 'icz-capsule'
CAPSULE_X, CAPSULE_Y = read_table('zones/icecap/assets/tables/events-end.json', 'CAPSULE_AT', tuple, 2)
CAPSULE_RIGHT = CAPSULE_X + 64
CLOSED, OPENING, RELEASED, RESULTS = range(4)
BUTTON, DEBRIS = 'icz-capsule-button', 'icz-capsule-debris'
SPECIES = ('animal-penguin', 'animal-seal')
ANIMAL_X = read_table('zones/icecap/assets/tables/events-end.json', 'ANIMAL_X', tuple, 9)
ANIMAL_SPEED = read_table('zones/icecap/assets/tables/events-end.json', 'ANIMAL_SPEED', tuple, 4)
# child positions from ChildObjDat_86B7A and velocities from Obj_VelocityIndex, y up
PIECES = read_table('zones/icecap/assets/tables/events-end.json', 'PIECES', tuple, 5)
RESCUE_TICKS = 0x40
ACT_CARD_TICKS = 120


def is_hidden_monitor(row):
    return row['kind'] == 'monitor' and row['range'] == 1


def _monitor_rows(c):
    if not (c['has'](1) and c['has'](2)):
        return []
    # the act 1 sign lands on act 2 terrain, on either route's arena floor
    first, last = c['spans'][2]['objects']
    return [number for number in range(first, last + 1) if is_hidden_monitor(c['rows'][number - 1])]


_MONITORS = hidden_monitors(rows=_monitor_rows, window_gate=False)
_SIGN = end_sign(prefix='icz', sign_x=lambda c: V.icz_arena_safe_x, apparent_act=True,
                 falling=_MONITORS['falling'], landed=_MONITORS['landed'])


def capsule_row(body, parent):
    return {**body, 'kind': CAPSULE, 'parent': parent, 'x': CAPSULE_X, 'y': CAPSULE_Y,
            'active': 0, 'visible': 0, 'enemy': 0, 'subtype': 0, 'width': 22, 'top': 14,
            'frame': 0, 'range': CLOSED, 'timer': 0, 'flip': 1, 'flip_y': 1}


def capsule_tail_rows(c):
    parent = next((n for n, r in enumerate(c['rows'], 1) if r['kind'] == CAPSULE), None)
    if parent is None:
        return []
    base = {'parent': parent, 'x': CAPSULE_X, 'y': CAPSULE_Y, 'active': 0, 'visible': 0, 'source': -12}
    return [
        {**base, 'kind': BUTTON, 'y': CAPSULE_Y + 36, 'width': 16, 'top': 4},
        *[{**base, 'kind': DEBRIS, 'x': CAPSULE_X + dx, 'y': CAPSULE_Y + 8, 'frame': k}
          for k, (dx, _, _) in enumerate(PIECES)],
        *[{**base, 'kind': SPECIES[k % 2], 'x': CAPSULE_X + dx, 'y': CAPSULE_Y + 4,
           'width': 8, 'top': 8, 'frame': 2, 'subtype': k} for k, dx in enumerate(ANIMAL_X)],
    ]


def capsule_animal_pass(row):
    # waiting animals draw behind the open shell; their first hop moves them to the front
    kind = get('kind', row)
    return (kind.eq(SPECIES[0]) | kind.eq(SPECIES[1])) * (1 + (get('timer', row) < 0))


def open_capsule(row):
    return when(row > 0, [
        put('x', CAPSULE_X, row), put('y', CAPSULE_Y, row), put('frame', 0, row),
        put('dx', 0, row), put('dy', 0, row), put('is_solid', 1, row),
        put('width', 32, row), put('top', 24, row), put('range', CLOSED, row), put('timer', 0, row),
        put('active', 1, row), put('visible', 1, row), call('icz_raise_capsule_button'),
        V.s3k_cam_max_x.set(CAPSULE_RIGHT - 0x88),
    ])


def capsule_contact(row):
    return when(row > 0, [call('icz_capsule_tick')])


def _burst():
    row, slot = V.icz_capsule_row, V.obj_projectile_slot
    return [
        V.obj_i.set(row), V.obj_effect_type.set(4), call('s3k_spawn_effect'),
        when(slot > 0, [
            V.obj_ay.set(floor(V.s3k_rng_seed / 65536)),
            when((V.s3k_rng_seed % 65536).eq(0), [V.obj_ay.set(RANDOM_RESEED // 65536)]),
            call('s3k_random_number'),
            put('x', get('x', row) + V.s3k_rng_word % 64 - 32, slot),
            put('y', get('y', row) - V.obj_ay % 64 + 32, slot), broadcast('sfx_hit'),
        ]),
    ]


def _free_animals(pieces, animals):
    thrown = [(n, vx, vy) for n, (_, vx, vy) in zip(pieces, PIECES, strict=True)]
    freed = [(n, 2 if dx >= 0 else -2, ANIMAL_SPEED[k % 4])
             for k, (n, dx) in enumerate(zip(animals, ANIMAL_X, strict=True))]
    return [
        [[put('active', 1, n), put('visible', 1, n), put('x', get('home_x', n), n), put('y', get('home_y', n), n),
          put('frame', get('home_frame', n), n), put('vx', vx, n), put('vy', vy, n)]
         for n, vx, vy in [*thrown, *freed]],
        [[put('timer', k * 8, n), put('range', vy, n), put('flip', 1 if vx > 0 else -1, n)]
         for k, (n, vx, vy) in enumerate(freed)],
    ]


def _fly(gravity):
    return [put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - gravity)]


def _animal_step(c):
    x, y = get('x'), get('y')
    target = V.obj_ax
    closer = abs_(V.s3k_p2_player_x - x) < abs_(target - x)
    partner = when(V.s3k_sidekick.eq(1) & closer, [target.set(V.s3k_p2_player_x)]) if characters_live(c['view']) else []
    return [
        *_fly(0x20 / 256), put('frame', 1 - floor(V.stage_ticks / 8) % 2),
        when(get('vy') < 0, [
            V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y - 8),
            V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
            V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
            when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
                put('y', y - V.s3k_sensor_distance), put('vy', get('range')), target.set(V.player_x), partner,
                put('flip', 2 * (x < target) - 1), put('vx', 2 * get('flip')),
            ]),
        ]),
    ]


def _move_children(c, pieces, animals):
    hidden = (get('y') < V.camera_y - c['view']['height'] / 2 - 32) | (
        abs_(get('x') - V.camera_x) > c['view']['halfWidth'] + 32)
    drop = when(hidden, [put('active', 0), put('visible', 0)])
    return [
        V.obj_i.set(pieces[0]), repeat(len(pieces), [
            when(get('active').eq(1), [*_fly(0x38 / 256), put('visible', flicker(c['view'], V.stage_ticks)), drop]),
            V.obj_i.change(1),
        ]),
        V.obj_i.set(animals[0]), repeat(len(animals), [
            when(get('active').eq(1), [
                when(get('timer') < 0, [_animal_step(c), drop], else_=[put('timer', get('timer') - 1)]),
            ]), V.obj_i.change(1),
        ]),
    ]


def _capsule_procedures(c):
    rows = list(enumerate(c['rows'], 1))
    buttons = [n for n, r in rows if r['kind'] == BUTTON]
    if not buttons:
        return [procedure(name, []) for name in ('icz_capsule_tick', 'icz_raise_capsule_button', 'icz_hide_capsule_children')]
    button, = buttons
    pieces = [n for n, r in rows if r['kind'] == DEBRIS]
    animals = [n for n, r in rows if r['kind'] in SPECIES]
    row = V.icz_capsule_row
    phase, timer = get('range', row), get('timer', row)
    rider = all_(V.s3k_dead.eq(0), V.grounded, V.obj_standing.eq(button))
    if characters_live(c['view']):
        rider = rider | all_(V.s3k_sidekick.eq(1), V.s3k_p2_s3k_dead.eq(0),
                             V.s3k_p2_grounded, V.s3k_p2_obj_standing.eq(button))
    return [
        procedure('icz_raise_capsule_button', [put('active', 1, button)]),
        procedure('icz_hide_capsule_children', [
            [put('active', 0, n), put('visible', 0, n)] for n in [button, *pieces, *animals]
        ]),
        procedure('icz_capsule_tick', [
            when(phase.eq(RELEASED) | phase.eq(RESULTS), [
                _move_children(c, pieces, animals),
                when(phase.eq(RELEASED), [
                    put('timer', timer + 1, row),
                    when((timer < 19) & (timer % 3).eq(0), _burst()),
                    when(all_(timer > RESCUE_TICKS, V.grounded, V.s3k_dead.eq(0)), [
                        put('range', RESULTS, row), call('s3k_act_clear'),
                    ]),
                ]),
            ]),
            when(phase.eq(OPENING), [
                put('range', RELEASED, row), put('frame', 1, row), _free_animals(pieces, animals), _burst(),
            ]),
            when(all_(phase.eq(CLOSED), get('active', row).eq(1), rider), [put('range', OPENING, row)]),
        ]),
    ]


def _reset_rescue(c):
    return [call('icz_hide_capsule_children'),
            *[put('range', CLOSED, n) for n, r in enumerate(c['rows'], 1) if r['kind'] == CAPSULE]]


def _results_done(c, clear):
    outro = when(V.obj_boss_defeated & (V.icz_arena_row > 0), [
        call('icz_hide_capsule_children'), call('icz_release_arena'), V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0),
        V.icz_outro_ready.set(1), broadcast('music_start'),
    ], else_=clear)
    return [
        # relabel saves the checkpoint's bounds, so the arena releases first
        when(V.s3k_act_shown.eq(1), [call('icz_release_arena')]),
        _SIGN['game']['resultsDone'](c, outro),
    ]


def _finish_card(c):
    return when(V.s3k_transition_state.eq(3) & (V.s3k_transition_ticks > ACT_CARD_TICKS), [
        V.s3k_transition_state.set(0), V.s3k_transition_ticks.set(0),
    ]) if c['both'] else []


def _relabel(c):
    if not c['both']:
        return []
    # the sign uses the same restart location as a direct entry on each character's route
    after = [*act2_checkpoint(c), V.s3k_saved_x.set(V.checkpoint_x), V.s3k_saved_y.set(V.checkpoint_y),
             V.s3k_card_at.set(V.stage_ticks)]
    return [act_relabel(c, prefix='icz', then=after)]


def _respawn(c):
    return [_SIGN['objects']['respawnTail'](c), *_MONITORS['reset'](c), *_reset_rescue(c)]


end_objects = {
    **_SIGN['objects'], 'respawnTail': _respawn,
    'invisible': [BUTTON], 'solidKinds': [BUTTON], 'resetTail': _reset_rescue,
    'proceduresAfterContacts': _capsule_procedures,
}
end_game = {
    **_SIGN['game'],
    'stageState': lambda c: {'icz_outro_ready': 0},
    'stageStart': lambda c: [V.icz_outro_ready.set(0)],
    'afterResultsStart': _relabel,
    'resultsDone': _results_done,
    'transitionTail': _finish_card,
}
