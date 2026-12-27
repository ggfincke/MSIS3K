# zones/launch-base/objects/hazards.py
# fire the launch base traps and carry either player around its rolling drums

from engine.core.tables import read_table
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, replace, when
from engine.player.assist import CARRY
from engine.player.characters import P2, characters_live, source_radius
from engine.objects.rows import abs_, all_, any_, get, put
from engine.objects.runtime import hold_pose
from zones.launch_base.world.sine import read_sine

NOZZLE = 'flame-thrower'
JET = 'flame-jet'
GATE = 'gate-laser'
REAR = 'gate-laser-rear'
FRONT = 'gate-laser-front'
DRUM = 'rolling-drum'
FLAME_FRAMES = read_table('zones/launch-base/assets/tables/objects-hazards.json', 'FLAME_FRAMES', tuple, 10)
FLAME_LIFETIME = 4 * len(FLAME_FRAMES)
NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {'sfx_energy_zap': 'energy-zap'}


def _init_row(row, placement, act, **_):
    if row['kind'] == NOZZLE:
        row.update(width=16, top=16)
    elif row['kind'] == DRUM:
        row.update(width=row['subtype'], top=0)
    elif row['kind'] == GATE:
        subtype = row['subtype']
        travel_ticks = 2 * (subtype & 15)
        period = ((subtype >> 4) + 1) * 8 + 1
        pairs = max(1, (travel_ticks + period - 1) // period)
        # the invisible emitter has no solid top; keep its immutable pair count here across window reloads
        row.update(width=28, top=pairs, range=period)


def _child_rows(row, placement, act, *, rows, **_):
    if row['kind'] not in (NOZZLE, GATE):
        return
    parent = len(rows)
    child = {**row, 'parent': parent, 'visible': 0, 'source': -1}
    if row['kind'] == NOZZLE:
        x = row['x'] + 64 * row['flip']
        rows.append({**child, 'kind': JET, 'x': x, 'origin_x': x, 'width': 40, 'top': 4, 'frame': 1})
    elif row['kind'] == GATE:
        travel = 2 * (row['subtype'] & 15)
        for _slot in range(row['top']):
            for kind in (REAR, FRONT):
                rows.append({**child, 'kind': kind, 'range': travel, 'width': 28, 'top': 4})


def _emitter(fire):
    # Load_Sprites and Sprite_OnScreen_Test admit a fresh placement by y and retain it by coarse x.
    column = floor(get('x') / 128) - floor((V.camera_native_x - 160) / 128)
    relative_y = 0 - get('y') - floor((0 - V.camera_native_y - 112) / 128) * 128
    loaded = get('state').eq(1) | all_(~(relative_y < -128), ~(relative_y > 512))
    return when(all_(~(column < -1), column < 5, loaded), [put('state', 1), *fire],
                else_=[put('state', 0), put('timer', 0), put('vy', 0)])


def _fire_jet():
    child = V.obj_i + 1
    on_screen = all_(abs_(get('x') - V.camera_native_x) < 176, abs_(get('y') - V.camera_native_y) < 128)
    return _emitter([when(((V.stage_ticks + 1 + get('subtype')) % 128).eq(0), [
        put('timer', FLAME_LIFETIME, child), when(on_screen, [broadcast('sfx_fire_attack')]),
    ])])


def _animate_jet():
    remaining = get('timer')
    return [
        put('visible', 1 * (remaining > 0)),
        when(remaining > 0, [
            put('frame', L.lbz_flame_frames[floor((FLAME_LIFETIME - remaining) / 4) + 1]),
            put('timer', remaining - 1),
        ]),
    ]


def _fire_laser():
    # loc_29386 allocates two pieces each time the signed countdown underflows, including the first tick.
    rear = V.obj_i + 1 + 2 * get('vy')
    launch = []
    for slot in (rear, rear + 1):
        launch.extend([put('y', get('y'), slot), put('timer', get('range', slot), slot),
                       put('frame', 1 * get('flip_y').eq(-1), slot)])
    return _emitter([when(get('timer').eq(0), [
        *launch, broadcast('sfx_energy_zap'), put('vy', (get('vy') + 1) % get('top')),
        put('timer', get('range') - 1),
    ], else_=[put('timer', get('timer') - 1)])])


def _drop_laser():
    return [
        put('visible', 1 * (get('timer') > 0)),
        when(get('timer') > 0, [
            when(((V.stage_ticks + 1) % 2).eq(0), [put('frame', 1 - get('frame'))]),
            put('y', get('y') - 4), put('timer', get('timer') - 1),
        ]),
    ]


def _rows(c):
    actions = [(NOZZLE, 'fire_flame'), (JET, 'animate_flame'), (GATE, 'fire_gate'), (REAR, 'drop_laser'),
               (FRONT, 'drop_laser')]
    return [c['onKind'](kind, [call('lbz_' + action)]) for kind, action in actions]


def _radius(c):
    return source_radius(characters_live(c['view']))


def _source_dy(c):
    # source y grows down; for the same feet its centre is one source radius above the engine's feet.
    return floor(V.obj_player_dy - (_radius(c) - V.collision_radius))


def _hurt(c):
    dx = floor(V.player_x) - get('x')
    dy = _source_dy(c)
    vertical = ~(abs_(dy) > _radius(c) - 3 + 4)
    alive = get('visible').eq(1)
    return [all_(c['is'](JET), alive, ~V.obj_shield.eq(5), ~(abs_(dx) > 48), vertical),
            all_(c['is'](FRONT), alive, ~(abs_(dx) > 12), vertical)]


def _player(c):
    return V.s3k_p2_pass + 1 if characters_live(c['view']) else 1


def _bind_drum(c, player, dy):
    inside_height = all_(~(dy < -83), dy < 83)
    approaching = any_((dy < 0) & ~(V.vy > 0), ~(dy < 0) & ~(V.vy < -56 / 256))
    dx = floor(V.player_x) - get('x')
    inside_width = all_(~(dx < 0 - get('width')), dx < get('width'))
    return when(all_(inside_width, inside_height, approaching, ~V.obj_controlled, ~V.obj_boss_controlled,
                     V.s3k_dead.eq(0)), [
        when(dy < -75, [replace('lbz_drum_angle', player, 129)]),
        when(~(dy < 75), [replace('lbz_drum_angle', player, 1)]),
        replace('lbz_drum_cell', player, 143 // 22), replace('lbz_drum_rider', player, V.obj_i),
        V.obj_standing.set(V.obj_i),
        V.surface_angle.set(0), V.vy.set(0), V.ground_speed.set(V.vx),
        when(~V.grounded, [V.rolling.set(0), call('s3k_air_landing')]), V.grounded.set(1),
        when(V.ground_speed.eq(0), [V.ground_speed.set(1 / 256)]),
    ])


def _ride_drum(c, player, dy):
    # sub_2C3E8 uses the signed high word of the radius times cosine and advances two byte angles per tick.
    angle = L.lbz_drum_angle[player]
    radius = _radius(c)
    offset = floor(L.lbz_drum_cosine[angle + 1] * (64 + radius) / 256)
    dx = floor(V.player_x) - get('x')
    within = all_(~(dx < 0 - get('width')), dx < get('width'))
    riding = V.obj_standing.eq(V.obj_i) & V.grounded
    return when(riding & within, [
        V.player_y.set(get('y') - offset - (radius - V.collision_radius)),
        V.s3k_player_priority.set(1 * ~(angle < 128)),
        # Anim_Tumble and loc_12872 use separate twelve-frame banks for moving and stationary riders.
        when(V.ground_speed.eq(0), [
            replace('lbz_drum_cell', player, 12 + floor(((angle + 128 - 8) % 256) / 22)),
        ], else_=[replace('lbz_drum_cell', player, floor(((143 - angle - 128) % 256) / 22))]),
        replace('lbz_drum_angle', player, (angle + 2) % 256),
        when(V.ground_speed.eq(0), [V.ground_speed.set(1 / 256)]),
    ], else_=[
        when(~V.grounded & ~(dy < 0), [V.vy.set(-4)]),
        when(V.obj_standing.eq(V.obj_i), [V.obj_standing.set(0), V.grounded.set(0)]),
        replace('lbz_drum_rider', player, 0),
    ])


def _drum_contact(c):
    player = _player(c)
    dy = _source_dy(c)
    return when(L.lbz_drum_rider[player].eq(V.obj_i), [_ride_drum(c, player, dy)],
                else_=[_bind_drum(c, player, dy)])


def _support(c):
    row = V.obj_platform_row
    # the drum's collision is its cylindrical ride. Suppress the ordinary flat top for unmounted players.
    return when(c['rowIs'](DRUM, index=row), [
        V.obj_platform_top.set(-100000),
        when(all_(V.obj_standing.eq(row), V.s3k_step_was_grounded, L.lbz_drum_rider[_player(c)].eq(row)), [
            V.grounded.set(1), V.vy.set(0), V.player_y.set(V.previous_y),
        ]),
    ])


def _contact(c):
    return c['onKind'](DRUM, [call('lbz_ride_drum')])


def _partner_contact(c):
    # the sidekick has no trailing pose pass; update his swapped pose while his drum row is current
    return c['onKind'](DRUM, [
        call('lbz_ride_drum'),
        when(L.lbz_drum_rider[2].eq(V.obj_i) & V.obj_standing.eq(V.obj_i), [
            *hold_pose('twirl', V.obj_i, V.facing, V.player_x, V.player_y),
            V.obj_player_pose_ticks.set(L.lbz_drum_cell[2]),
        ], else_=[when(V.obj_player_pose.eq('twirl') & V.obj_player_pose_object.eq(V.obj_i), [
            V.obj_player_pose.set(''), V.obj_player_pose_object.set(0),
        ])]),
    ])


def _pose(c):
    row = L.lbz_drum_rider[1]
    return when(all_(row > 0, V.obj_standing.eq(row)), [
        *hold_pose('twirl', row, V.facing, V.player_x, V.player_y),
        V.obj_previous_pose.set('twirl'), V.obj_previous_pose_object.set(row),
        V.obj_player_pose_ticks.set(L.lbz_drum_cell[1] - 1),
    ])


def _reset(c):
    return [replace(name, slot, 0) for name in ('lbz_drum_angle', 'lbz_drum_cell', 'lbz_drum_rider') for slot in (1, 2)]


def _partner_left(c):
    if not characters_live(c['view']) or not c['live'](DRUM):
        return []
    row = L.lbz_drum_rider[2]
    return [when(~(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)) & (row > 0), [
        when(P2.obj_standing.eq(row), [P2.obj_standing.set(0), P2.grounded.set(0)]),
        when(P2.obj_player_pose.eq('twirl') & P2.obj_player_pose_object.eq(row), [
            P2.obj_player_pose.set(''), P2.obj_player_pose_object.set(0),
        ]),
        replace('lbz_drum_rider', 2, 0),
    ])]


def _home(c):
    return when(c['rowIs'](JET, REAR, FRONT), [put('visible', 0)])


def _declarations(c):
    cosine = read_sine(start=64, count=256)
    return [list_('lbz_flame_frames', list(FLAME_FRAMES)), list_('lbz_drum_cosine', list(cosine)),
            list_('lbz_drum_angle', [0, 0]), list_('lbz_drum_cell', [0, 0]), list_('lbz_drum_rider', [0, 0])]


def _procedures(c):
    actions = [
        (NOZZLE, 'fire_flame', [_fire_jet()], 'fire the flame thrower', 'The placement offsets a shared 128-tick clock.'),
        (JET, 'animate_flame', _animate_jet(), 'animate the flame', 'All ten poses use the same contact box.'),
        (GATE, 'fire_gate', [_fire_laser()], 'fire the gate laser', 'Both halves start at the same origin.'),
        (FRONT, 'drop_laser', _drop_laser(), 'lower the laser', 'Each half flips vertically on even level ticks.'),
        (DRUM, 'ride_drum', [_drum_contact(c)], 'ride the rolling drum', 'Each rider keeps an angle between drums.'),
    ]
    return [procedure('lbz_' + name, body, label=label, comment=comment)
            for kind, name, body, label, comment in actions if c['live'](kind)]


family = {
    'kinds': {22: NOZZLE, 33: GATE, 49: DRUM}, 'invisible': [GATE, DRUM],
    'solidKinds': [NOZZLE], 'platformKinds': [DRUM], 'travel': {NOZZLE: 112},
    'initRow': _init_row, 'childRows': _child_rows, 'rowEach': _rows, 'damageKinds': _hurt,
    'platformContactHead': _support, 'machineryContact': _contact, 'machineryContactP2': _partner_contact,
    'resetTail': _reset, 'respawnTail': _reset, 'afterWindow': _partner_left, 'homeResets': _home, 'poses': _pose,
    'declarationsAfterSprings': _declarations, 'proceduresAfterContacts': _procedures,
}
