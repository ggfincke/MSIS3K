# zones/icecap/objects/ice_hazards.py
# falling ice, spike contact, snow piles and their particles

from engine.core.tables import read_table
from engine.player.assist import CARRY
from engine.core.blocks import V, broadcast, call, floor, procedure, scalar, until, when
from engine.player.characters import P2, characters_live
from engine.objects.rows import abs_, all_, damage, get, near, on_screen, put
from zones.icecap.objects.terrain import object_sensor

PARTICLE = 'ice-hazard-particle'
FLAKE_FIRST = 7
BLANK_SHARD = 9
DEBRIS_SLOTS = 48
SNOW_SLOTS = 60
GRAVITY = 0x38 / 256
KINDS = {181: 'stalactite', 183: 'ice-spikes', 184: 'harmful-ice', 185: 'snow-pile'}
SHARD_VELOCITIES = read_table('zones/icecap/assets/tables/objects-ice_hazards.json', 'SHARD_VELOCITIES', tuple, 12)
SNOW_VELOCITIES = read_table('zones/icecap/assets/tables/objects-ice_hazards.json', 'SNOW_VELOCITIES', tuple, 6)
PILE_OFFSETS = read_table('zones/icecap/assets/tables/objects-ice_hazards.json', 'PILE_OFFSETS', dict, 3)


def _init_row(row, placement, act, **_):
    kind, subtype = row['kind'], placement.get('subtype', 0)
    if kind == 'stalactite':
        row.update(width=16, top=32)
    elif kind == 'ice-spikes':
        row.update(width=12, top=8, frame=int(row['flip_y'] < 0))
    elif kind == 'harmful-ice':
        row.update(width=8 if subtype else 14, top=8 if subtype else 10, frame=int(bool(subtype)))
    elif kind == 'snow-pile':
        variant = subtype & 0x7F
        row.update(range=variant, visible=int(variant != 24), frame=min(2, variant // 8))


def _has_generators(c):
    return any(row['kind'] == 'snow-pile' and row.get('range') == 24 for row in c['rows'])


def pools(c):
    count = DEBRIS_SLOTS + (SNOW_SLOTS if c['has'](2) else 0)
    return [
        {'kind': PARTICLE, 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'flip_y': 1, 'source': -2}
        for _ in range(count)
    ]


def _alloc():
    slot = V.icz_ice_particle
    return procedure('icz_allocate_ice_particle', [
        until(~(slot < V.icz_ice_particle_end) | get('active', slot).eq(0), [slot.change(1)]),
    ])


def _pool_start(c):
    return next(i for i, row in enumerate(c['rows'], 1) if row['kind'] == PARTICLE)


def _spawn(frame, x, y, velocity, *, timer=0, shard_group=0):
    slot = V.icz_ice_particle
    vx, vy = velocity
    return [
        call('icz_allocate_ice_particle'),
        when(slot < V.icz_ice_particle_end, [
            put('active', 1, slot), put('visible', 1, slot), put('state', 0, slot),
            put('x', x, slot), put('y', y, slot), put('vx', vx, slot), put('vy', vy, slot),
            put('frame', frame, slot), put('timer', timer, slot), put('range', shard_group, slot), slot.change(1),
        ]),
    ]


def _begin_pool(c, *, snowfall=False):
    first = _pool_start(c)
    start = first + (DEBRIS_SLOTS if snowfall else 0)
    count = SNOW_SLOTS if snowfall else DEBRIS_SLOTS
    return [V.icz_ice_particle.set(start), V.icz_ice_particle_end.set(start + count)]


def _shards(c):
    return [
        *_begin_pool(c),
        *(_spawn(BLANK_SHARD, get('x'), get('y'), (vx, vy),
                 timer=0 - (V.stage_ticks + index) % 4, shard_group=1 + 3 * (index >= 6))
          for index, (vx, vy) in enumerate(SHARD_VELOCITIES)),
    ]


def _snow_burst(c, variant):
    facing = 2 * (V.facing > 0) - 1
    return [
        *_begin_pool(c),
        *(_spawn(0, get('x') + dx * facing, get('y') - dy, (vx * facing, vy), timer=index + 1)
          for index, ((dx, dy), (vx, vy)) in enumerate(zip(PILE_OFFSETS[variant], SNOW_VELOCITIES))),
    ]


def _particle_tick(c):
    shard = get('range') > 0
    flake = ~shard & (get('frame') > 0)
    onscreen = on_screen(c, 8, 8)
    phase = (0 - get('timer')) % 4
    return [
        put('timer', get('timer') - 1),
        when(get('timer') < 0, [
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            when(~flake, [put('vy', get('vy') - (0.125 + (GRAVITY - 0.125) * shard))]),
            when(shard, [
                put('frame', get('range') + phase - 1),
                when(phase.eq(0), [put('frame', BLANK_SHARD)]),
            ]),
        ]),
        when(onscreen, [
            put('visible', 1 * (~get('frame').eq(BLANK_SHARD)
                                & ~(flake & get('state').eq(1) & (V.stage_ticks % 2).eq(1)))),
            put('state', 1),
        ], else_=[
            put('visible', 0),
            when(~flake | get('state').eq(1) | (get('y') < V.camera_y - c['view']['height'] / 2 - 8),
                 [put('active', 0)]),
        ]),
    ]


def _wake(c, distance):
    close = abs_(V.obj_player_dx) < distance
    if characters_live(c['view']):
        partner = (V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)) & (abs_(P2.player_x - get('x')) < distance)
        close = close | partner
    return close & on_screen(c, 16, 32)


def _warning(c, distance, fall):
    state = get('state')
    return when(state.eq(0), [
        when(_wake(c, distance), [put('state', 1), put('timer', 16)]),
    ], else_=[when(state.eq(1), [
        put('x', get('x') + 2 - 4 * (V.stage_ticks % 2)),
        put('timer', get('timer') - 1),
        when(get('timer').eq(0), [put('state', 2)]),
    ], else_=[when(state.eq(2), fall)])])


def _fall():
    return [put('y', get('y') + get('vy')), put('vy', get('vy') - GRAVITY)]


def _stalactite(c):
    # ObjCheckCeilingDist tests the upper tip even as the object falls.
    impact = [
        V.s3k_sensor_x.set(get('x')), V.s3k_sensor_y.set(get('y') + 16),
        V.s3k_sensor_direction.set(2), V.s3k_sensor_mask.set(2),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
            put('state', 3), put('vy', 0), call('icz_shatter_hazard_ice'), broadcast('sfx_floor_thump'),
        ]),
    ]
    standing = [when(V.obj_standing.eq(V.obj_i), [V.obj_standing.set(0), V.grounded.set(0)])]
    if characters_live(c['view']):
        standing.append(when(P2.obj_standing.eq(V.obj_i), [P2.obj_standing.set(0), P2.grounded.set(0)]))
    return [
        _warning(c, 112, [*_fall(), *impact]),
        when(get('state').eq(2), standing),
        put('is_platform', 1 * ~get('state').eq(2)),
        put('is_solid', get('is_platform')),
    ]


def _loose_spike(c):
    return when(get('subtype') > 0, [
        put('is_platform', 0), put('is_solid', 0),
        _warning(c, 64, [*_fall(), when(~on_screen(c, 80, 70), [put('active', 0), put('visible', 0)])]),
    ])


def _motion(c, _):
    return [c['onKind']('stalactite', _stalactite(c)), c['onKind']('ice-spikes', _loose_spike(c))]


def _hurt_box(width, height):
    return near(width + 8, height + V.collision_radius)


def _fixed_tip():
    # loc_8B330 follows the tip at source y + 12, reversed by the placed y flip.
    tip_side = V.obj_player_dy * get('flip_y')
    return all_(abs_(V.obj_player_dx) < 12, tip_side > 8, abs_(tip_side - 12) < V.collision_radius + 4)


def _hazards(c):
    result = []
    if c['live']('stalactite'):
        result.append(c['is']('stalactite') & get('state').eq(2) & _hurt_box(12, 20))
    if c['live']('ice-spikes'):
        fixed = get('subtype').eq(0) & _fixed_tip()
        loose = (get('subtype') > 0) & _hurt_box(8, 10)
        result.append(c['is']('ice-spikes') & (fixed | loose))
    if c['live']('harmful-ice'):
        result.append(c['is']('harmful-ice') & get('subtype').eq(0) & near(20, 18))
    return result


def _shatter_contact(c):
    return c['onKind']('harmful-ice', [
        when((get('subtype') > 0) & _hurt_box(8, 8), [
            put('active', 0), put('visible', 0),
            call('icz_shatter_hazard_ice'), broadcast('sfx_ice_spikes'), damage(),
        ]),
    ])


def _remove_pile():
    return [put('active', 0), put('visible', 0)]


def _ordinary_pile():
    dx, dy = V.obj_player_dx, V.obj_player_dy
    fast = ~(abs_(V.vx) < 6)
    spindash = V.spin_charge > 0
    return when(all_(get('range').eq(0), ~(dx > 40), dx > -40, ~(dy > 24), dy > -8), [
        when(spindash | (V.grounded & fast), [
            call('icz_scatter_snow_pile'), *_remove_pile(),
        ], else_=[when(V.grounded, [V.ground_speed.set(floor(V.vx * 128) / 256)])]),
    ])


def _outlets(c):
    dx, dy = V.obj_player_dx, V.obj_player_dy
    exit_pile = get('subtype').eq(0x90)
    ready = V.s3k_act_shown.eq(2) & V.icz_outro_ready.eq(1)
    push = [
        V.vx.set(8), V.ground_speed.set(8),
        when(get('range').eq(8), [call('icz_scatter_snow_outlet')], else_=[call('icz_scatter_snow_exit')]),
    ]
    return when(all_(get('range') > 0, get('range') < 24, ~(dx > 8), dx > -8, ~(dy > 16), dy > -16), [
        when(~exit_pile | ready, [*push, *_remove_pile()]),
        when(exit_pile & ready, [V.icz_outro_ready.set(0), call('s3k_start_new_level')])
        if c['has'](2) else [],
    ])


def _contact(c, *, sidekick=False):
    return [
        _shatter_contact(c),
        c['onKind']('snow-pile', [_ordinary_pile(), _outlets(c) if not sidekick else []]),
    ]


def sidekick_contact(c):
    return _contact(c, sidekick=True)


def _snowfall(c):
    # a deterministic drift sequence keeps fixed-input replays reproducible.
    pattern = (V.stage_ticks * 149 + get('home_x')) % 512
    offset = pattern - (pattern > 319) * (pattern - 4 * (pattern % 64))
    x = floor(V.camera_x - 160) + offset
    frame = FLAKE_FIRST + ((floor(V.stage_ticks / 9) % 4).eq(1))
    wind = ((V.stage_ticks * 7 % 16) - 8) / 64
    return [
        when(get('state').eq(0) & on_screen(c, 4, 4), [put('state', 1)]),
        when(get('state').eq(1), [
            when(V.obj_boss_defeated, [put('state', 2)], else_=[
                put('timer', get('timer') - 1),
                when(get('timer') < 0, [
                    put('timer', 8),
                    when(~(x < 896), [
                        *_begin_pool(c, snowfall=True),
                        *_spawn(frame, x, V.camera_y + c['view']['height'] / 2 + 4, (wind, -1)),
                    ]),
                ]),
            ]),
        ]),
    ]


def _generators(c):
    steps = []
    for act, spans in c['spans'].items():
        first, last = spans['objects']
        for number in range(first, last + 1):
            row = c['rows'][number - 1]
            if row['kind'] == 'snow-pile' and row.get('range') == 24:
                steps.append(when(V.s3k_act.eq(act), [V.obj_i.set(number), call('icz_snowfall_tick')]))
    return steps


def _procedures(c):
    if not c['live'](PARTICLE):
        return []
    return [
        _alloc(), procedure('icz_shatter_hazard_ice', _shards(c)),
        procedure('icz_snowfall_tick', _snowfall(c)) if _has_generators(c) else [],
        *[procedure(f'icz_scatter_snow_{label}', _snow_burst(c, variant))
          for variant, label in [(0, 'pile'), (8, 'outlet'), (16, 'exit')] if c['live']('snow-pile')],
    ]


def _home_reset(c):
    blocks = []
    for kind in ('stalactite', 'ice-spikes', 'harmful-ice', 'snow-pile'):
        if not c['live'](kind):
            continue
        solid = 1 if kind == 'stalactite' else get('subtype').eq(0)
        blocks.append(when(c['rowIs'](kind), [
            put('visible', 1 if kind != 'snow-pile' else ~get('range').eq(24)),
            [put('is_platform', solid), put('is_solid', solid)] if kind in ('stalactite', 'ice-spikes') else [],
        ]))
    return blocks


family = {
    'kinds': KINDS,
    'solidKinds': ['stalactite', 'ice-spikes'],
    'motionKinds': ['stalactite', 'ice-spikes'],
    'initRow': _init_row,
    'homeResets': _home_reset,
    'rowEach': lambda c: c['onKind'](PARTICLE, _particle_tick(c)),
    'afterWindow': _generators,
    'retained': lambda row, _: row['kind'] == 'snow-pile' and row.get('range') == 24,
    'declarationsAfterSprings': lambda c: [
        scalar('icz_ice_particle'), scalar('icz_ice_particle_end'),
    ] if c['live'](PARTICLE) else [],
    'proceduresAfterContacts': _procedures,
    'machineryMotion': _motion,
    'machineryContact': _contact,
    'damageKinds': _hazards,
}
