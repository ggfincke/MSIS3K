# zones/lava-reef/objects/hazards.py
# move the spike chains and fire jets, and resolve fire, gas and badnik contacts for each player

from engine.core.animate import animate_multi_delay, arctan_declarations, arctan_procedure
from engine.core.blocks import L, V, abs_, broadcast, call, declare, floor, list_, procedure, repeat, stop, when
from engine.core.tables import read_table
from engine.objects.rows import any_, damage, get, hit_request, near, on_screen, put, touch
from engine.objects.runtime import define_block, free_slot_search, number_param, row_step
from engine.objects.terrain import FLOOR, SIDE, object_sensor, object_tile_point
from engine.player import sidekick
from engine.player.characters import CHAR, P1, P2, source_radius
from zones.lava_reef.objects.machinery import FLIP, FRAME, INDEX, STATE, SUB, TICK, TIMER, X, Y, sine

ENEMIES = ['fireworm', 'toxomister']
PARENT = get('parent')
FIRE = ~V.obj_shield.eq(5)
# this tick in this player's pass
STAMP = TICK + V.s3k_contact_stamp
# a shot's state picks its art and its touch. a bolt that bounced off a shield is harmless
SHOTS = {'fireball': 6, 'bolt': 7, 'flame': 8}
SPENT_BOLT = 9
# byte_4495E / byte_44964: rest, flash faster and faster, then fire
CANNON_CHARGE, CANNON_FLASH, CANNON_FIRE, CANNON_CYCLE = 129, 131, 271, 272


def _fragments():
    # ChildObjDat_8FBD6, with the vertical offsets and velocities converted to up-positive
    return read_table('zones/lava-reef/assets/tables/objects-hazards.json', 'FRAGMENTS', tuple, 4)


def _fuse():
    # byte_8FC30 keeps frame zero on the trigger tick before the accelerating flashes
    script = read_table('zones/lava-reef/assets/tables/objects-hazards.json', 'FUSE', list, 87)
    return animate_multi_delay(script, 0)['frames']


def __getattr__(name):
    # the registry reads FRAGMENTS while it lays out the child rows, so importing this module needs no private data
    if name == 'FRAGMENTS':
        return _fragments()
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def _has_reflectable(c):
    return any(c['live'](kind) for kind in ('bolt', 'fragment', 'shot'))


def tables(c):
    tables = [list_('lrz_fuse', _fuse())] if c['live']('iwamodoki') else []
    if _has_reflectable(c):
        tables.extend(arctan_declarations())
    tables.append(declare('lrz_deflected'))
    return tables


def _approaching(distance):
    # the source compares whole pixels, which matters for stalactites that wait for a 1 px gap
    return (abs_(X - floor(V.player_x)) < distance) | (
        sidekick.passing() & (abs_(X - floor(V.s3k_p2_player_x)) < distance))


def _feel(x, y, direction, mask, low, high):
    return [
        V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y), V.s3k_sensor_direction.set(direction),
        V.s3k_sensor_mask.set(mask), V.s3k_sensor_min.set(low), V.s3k_sensor_max.set(high), object_sensor(),
    ]


def _swing(link):
    # sub_43604 turns the chain a full circle in 128 ticks. every link reads the ball's clock
    angle = (get('timer', PARENT) if link else TIMER) * 2 * FLIP - 2 * FLIP
    length = INDEX if link else SUB + 1
    return [
        [] if link else put('timer', TIMER + 1),
        put('x', X + floor(length * sine(angle + 64) / 16)), put('y', Y - floor(length * sine(angle) / 16)),
    ]


def _orbit(vertical):
    phase = (SUB + FLIP * FRAME * 2) % 256
    across = sine(phase + 64)
    return [
        put('state', 1 * (phase > 127)),
        put('y', Y - floor(across * 5 / 32)) if vertical else put('x', X + floor(across / 8)),
    ]


def _ball_wall():
    return [
        *_feel(get('x') - 32, get('y'), 3, SIDE, -16, 0),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
            put('x', get('x') - V.s3k_sensor_distance), put('vx', 0),
        ]),
    ]


def _ball_roll():
    # loc_4389E: state 2 follows the floor and speeds up. state 3 falls until it lands
    thump = when((FRAME % 16).eq(0) & ~get('vx').eq(0), [broadcast('sfx_mecha_land')])
    return when(STATE.eq(2), [
        put('x', get('x') + get('vx')), *_ball_wall(), *_feel(get('x'), get('y') - 32, 0, FLOOR, -16, 14),
        when(V.s3k_sensor_found, [
            put('y', get('y') - V.s3k_sensor_distance), put('vy', 0), thump, put('vx', get('vx') - 4 / 256),
        ], else_=[put('state', 3)]),
    ], else_=[
        *_ball_wall(), *row_step(), put('vy', get('vy') - 0.21875),
        *_feel(get('x'), get('y') - 32, 0, FLOOR, -16, 0),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
            put('y', get('y') - V.s3k_sensor_distance), put('vy', 0), put('state', 2),
        ]),
    ])


def _ball(c):
    # loc_4397E rolls a ball back and forth on the floor. loc_437FE circles in depth until player 1 comes from the left
    rolls = SUB.eq(0)
    beside = ~(Y - V.player_y < -64) & (Y - V.player_y < 64) & (V.player_x < X)
    return [
        when(rolls | (STATE > 1), [put('frame', floor(TICK / 4) % 3)]),
        when(STATE < 2, [
            put('x', X + floor(sine(64 - TIMER * 2) / 4)),
            when(rolls, [
                *_feel(get('x'), get('y') - 32, 0, FLOOR, -16, 31),
                when(V.s3k_sensor_found, [put('y', get('y') - V.s3k_sensor_distance)]),
                when((FRAME % 16).eq(0) & on_screen(c, 32, 32), [broadcast('sfx_mecha_land')]),
            ], else_=[
                when(beside, [put('state', 1)]),
                when(STATE.eq(1) & ((0 - TIMER * 2) % 256).eq(SUB), [put('state', 2), put('vx', -4), put('vy', 0)]),
            ]),
            put('timer', TIMER + 1),
        ], else_=[_ball_roll()]),
    ]


def _fall():
    return [
        when(STATE.eq(1), [
            *_feel(X, get('y') - 12, 0, FLOOR, 0, 0 - get('vy')),
            when(V.s3k_sensor_found, [
                put('y', get('y') - V.s3k_sensor_distance), put('vy', 0), put('state', 2),
                put('is_platform', 1), broadcast('sfx_boss_projectile'),
            ], else_=[
                put('y', get('y') + get('vy')), put('vy', get('vy') - 0.21875),
            ]),
        ]),
        when(STATE.eq(0) & _approaching(SUB), [put('state', 1)]),
    ]


def _waterfall():
    # loc_436A8 pauses the six-tick emitter clock during the gap. existing drops keep falling
    enabled = ~(FRAME % 256 < SUB)
    elapsed = floor(FRAME / 256) * (256 - SUB) + FRAME % 256 - SUB
    return [
        when(enabled & (elapsed % 36).eq(INDEX * 6), [put('timer', 0), put('visible', 1)]).note(
            'Only count the open part of each 256-tick cycle. Release one drop every six open ticks. '
            'The last drops keep falling during the pause.', alias='lrz-fall-pause',
        ),
        when(get('visible'), [
            put('timer', TIMER + 1), put('y', Y - TIMER * 8),
            when(TIMER > 28 + 8 * FLIP.eq(-1), [put('visible', 0)]),
            when((INDEX % 2).eq(1) & (FRAME % 16).eq(0) & near(160, 128), [broadcast('sfx_lava_fall')]),
        ]),
    ]


def _rendered(c, width, height):
    # Render_Sprites includes the left and top edges but excludes the right and bottom
    dx = floor(get('x')) - floor(V.camera_x) + c['view']['halfWidth'] + width
    dy = floor(0 - get('y')) - floor(0 - V.camera_y) + c['view']['height'] / 2 + height
    return ~(dx < 0) & (dx < c['view']['width'] + width * 2) & ~(dy < 0) & (dy < c['view']['height'] + height * 2)


def _puff_frame(row):
    age = 25 - get('timer', row)
    return 2 * floor((age - 1) / 8) + 1 - floor((get('range', row) + age) % 6 / 3)


def _start_puff(slot):
    return [
        put('range', get('vy'), slot),
        when(slot < V.obj_i, [
            put('timer', 24, slot), put('x', get('x', slot) + get('vx', slot), slot),
            put('y', get('y', slot) + get('vy', slot), slot), put('frame', _puff_frame(slot), slot),
            when(L.obj_nearby.index_of(slot).eq(0), [L.obj_nearby.append(slot)]),
            when(L.obj_slots.index_of(slot).eq(0), [L.obj_slots.append(slot)]),
        ]).note('Act 2 already stepped the shared slots. Move a borrowed puff now and include it once in contacts '
                'and drawing, even when an older puff just expired here.', alias='lrz-puff-birth'),
    ]


def _extra_shots(c):
    # zone pool rows follow the scattered rings. the shared bank keeps four slots for explosions
    return [i for i, row in enumerate(c['rows'], 1) if i > c['firstScatteredRing'] and row['kind'] == 'projectile']


def _borrow(c):
    slot = V.obj_projectile_slot
    extra = _extra_shots(c)
    shared = free_slot_search(c['firstProjectile'], 12)
    if not extra:
        return shared
    if extra != list(range(extra[0], extra[0] + len(extra))):
        raise ValueError('Lava Reef projectile pool rows must be consecutive')
    return [*free_slot_search(extra[0], len(extra)), when(slot.eq(0), shared)]


def _shoot(c):
    # AllocateObjectAfterCurrent gives every shot its own slot, so a new shot never cuts off the last one
    slot = V.obj_projectile_slot
    names = [number_param(name, key=key) for name, key in zip(('kind', 'x', 'y', 'vx', 'vy'), 'abcde', strict=True)]
    kind, x, y, vx, vy = names
    return define_block('lrz_shoot', ['shoot', kind, 'from', x, y, 'at speed', vx, vy], lambda kind, x, y, vx, vy: [
        slot.set(V.obj_i + 1),
        when((get('active', slot) > 0) & ~(kind.eq(SHOTS['flame']) & get('timer', slot).eq(1)), _borrow(c)),
        when(slot > 0, [
            put('active', 1, slot), put('state', kind, slot), put('timer', 25, slot), put('frame', 0, slot),
            put('x', get('x') + x, slot), put('y', get('y') + y, slot), put('vx', vx, slot), put('vy', vy, slot),
            put('flip', FLIP, slot), put('flip_y', get('flip_y'), slot), put('cooldown', 0, slot),
            when(kind.eq(SHOTS['flame']), _start_puff(slot)) if c['live']('flame') else [],
        ]),
    ], comment='The next row holds the first shot. Reuse it when its puff expires this tick. Other shots borrow '
               'Lava Reef rows first, then up to twelve shared slots. Four stay reserved for effects.')


def _flights(c):
    # fireballs and bolts leave with the screen. a flame puff burns for 24 ticks
    kinds = {
        'fireball': [when(TIMER > 0, [
            put('timer', 1 + _rendered(c, 12, 8)), when((FRAME % 4).eq(0), [put('frame', 1 - get('frame'))]),
        ])],
        'bolt': [when(TIMER > 0, [put('timer', 1 + _rendered(c, 4, 4)), put('frame', 1)])],
        'flame': [put('frame', _puff_frame(V.obj_i))],
    }
    return {kind: blocks for kind, blocks in kinds.items() if c['live'](kind)}


def shot_art(has):
    # the effect slots draw by state
    art = {SHOTS['fireball']: 'fireball', SHOTS['bolt']: 'trigger', SPENT_BOLT: 'trigger'} if has(1) else {}
    return {**art, **({SHOTS['flame']: 'flame'} if has(2) else {})}


def _is_shot(kind):
    return STATE.eq(SHOTS[kind]) | STATE.eq(SPENT_BOLT) if kind == 'bolt' else STATE.eq(SHOTS[kind])


def borrowed_shots(c):
    return [when(_is_shot(kind), blocks) for kind, blocks in _flights(c).items()]


def _gun(c, period, fire, sound, height):
    return [
        when(TIMER > 0, [put('timer', TIMER - 1)], else_=[
            put('timer', period), when(STATE, [fire, when(V.obj_projectile_slot > 0, [broadcast(sound)])]),
        ]),
        put('state', 1 * _rendered(c, 16, height)).note(
            'The gun reloads even on its first tick. Only the previous render can enable a shot.',
            alias='lrz-gun-render-' + sound,
        ),
    ]


def _burner(c):
    # loc_43ddc starts one tick into the burn. only the restart plays the ignition sound
    shoot, sway = _shoot(c), V.obj_phase
    along, across = sine(sway + 64) / 64, sine(sway) / 64
    return [
        when(TIMER.eq(121 + (SUB % 128) * 4), [put('timer', -1), broadcast('sfx_flamethrower_loud')]),
        when(TIMER < 120, [
            when((FRAME % 16).eq(0) & (TIMER < 90), [broadcast('sfx_flamethrower_loud')]),
            when((FRAME % 4).eq(0), [
                sway.set(floor(sine(STATE * 8) / 16)), put('state', (STATE + 1) % 32),
                when(get('vx'), [when(SUB < 128, [
                    shoot.call(SHOTS['flame'], 16 * FLIP, 0, FLIP * along, 0 - across),
                ], else_=[shoot.call(SHOTS['flame'], 0, -16 * FLIP, across, 0 - FLIP * along)])]),
            ]),
            put('vy', (get('vy') + 1) % 6),
        ]),
        put('timer', TIMER + 1), put('vx', 1 * _rendered(c, 24, 16)).note(
            'The stationary nozzle saves its last render in X speed and its six-tick flicker in Y speed. '
            'Each puff inherits that flicker and advances it on its first move.', alias='lrz-burner-clock',
        ),
    ]


def _cannon(c):
    # each pair of flashes is two ticks shorter than the last, down to one tick each
    return [
        put('timer', (TIMER + 1) % CANNON_CYCLE),
        when(~(TIMER < CANNON_FLASH) & (TIMER < CANNON_FIRE), [
            when(get('vx').eq(0), [
                put('frame', 7 - get('frame')), put('vx', 14 - 2 * floor(get('vy') / 2)), put('vy', get('vy') + 1),
                when(get('vx') < 1, [put('vx', 1)]),
            ]),
            put('vx', get('vx') - 1),
        ], else_=[put('frame', 3), put('vx', 0), put('vy', 0)]),
        when(TIMER.eq(CANNON_CHARGE) & STATE, [broadcast('sfx_charging')]),
        when(TIMER.eq(CANNON_FIRE) & STATE, [broadcast('sfx_boss_hit')]),
        put('state', 1 * _rendered(c, 16, 16)),
    ]


def _cannon_ball():
    # loc_44916 throws the ball straight up at subtype / 16. it stays dangerous after it lands
    return [
        when(get('timer', PARENT).eq(CANNON_FIRE), [put('state', 1), put('vy', SUB / 16)]),
        when(STATE.eq(1), [
            when(TIMER.eq(0), [put('frame', (get('frame') + 1) % 3)]), put('timer', (TIMER + 1) % 3),
            put('y', get('y') + get('vy')), put('vy', get('vy') - 0.21875),
            when(~(get('y') > Y - 1), [
                put('y', Y - (0 - get('y')) % 1), put('state', 0), put('frame', 0),
            ]).note('Landing resets only the whole pixel and the picture. Keep the downward fraction and the '
                    'animation countdown for the next launch.', alias='lrz-cannon-landing'),
        ]),
    ]


def _jets(c):
    on = c['onKind']
    shoot = _shoot(c)
    return [
        on('burner', _burner(c)), on('waterfall', _waterfall()),
        on('launcher', _gun(c, SUB * 4, shoot.call(SHOTS['fireball'], 8 * FLIP, 0, 2 * FLIP, 0),
                            'sfx_level_projectile', 4)),
        on('trigger', _gun(c, floor(SUB / 16) * 4, shoot.call(SHOTS['bolt'], 0, 0, 2 * FLIP, -2),
                           'sfx_projectile', 16)),
        *[on(kind, [
            put('timer', TIMER - 1), *row_step(), *blocks, when(TIMER < 1, [put('active', 0)]),
        ]) for kind, blocks in _flights(c).items()],
        on('cannon', _cannon(c)), on('spike-shot', _cannon_ball()),
    ]


def _weave():
    # loc_8F862 / loc_8F89A: weave for 279 ticks, pause, then turn back 32 px higher or lower
    turning = [
        put('vx', get('vx') - STATE / 16), when(TIMER.eq(289), [put('flip', 0 - FLIP)]),
        when(get('vx') * STATE > -1, row_step(), else_=[put('vx', get('vx') + STATE / 16), put('timer', 0)]),
    ]
    return [
        when(TIMER < 1, [when(INDEX.eq(0), [put('x', get('x') + get('vx'))])], else_=[when(TIMER < 280, [
            put('x', get('x') + get('vx')),
            put('y', get('y') - (abs_((TIMER - 1) % 62 - 30.5) - 15.5) / 32),
            when(STATE.eq(0), [put('frame', 1 + (TIMER > 7) + (TIMER > 16))]),
        ], else_=[
            when(TIMER.eq(280), [
                put('state', 1 - 2 * (get('vx') < 0)), put('vy', 1 - 2 * (get('y') > Y + 24)),
            ], else_=turning),
            put('frame', 3 - ((TIMER > 0) & (TIMER < 297))),
        ])]),
        put('timer', TIMER + 1),
    ]


def _worm(c):
    # loc_8F77A rests until a player is within 128 px, then sends the head toward player 1
    side = 1 - 2 * (V.player_x > X)
    return [when(get('visible'), _weave(), else_=[
        # the cooldown keeps homing away from a worm that has not come out
        put('cooldown', 2),
        when(TIMER < 3, [
            when((TIMER > 0) | _rendered(c, 32, 32), [put('timer', TIMER + 1)]),
        ], else_=[when(_approaching(128), [
            put('visible', 1), put('cooldown', 0), put('timer', -3), put('y', Y + 8), put('frame', 0),
            put('flip', side), put('vx', 0 - side),
        ])]).note('First render the hidden worm, then wake it and set it up on separate ticks. '
                 'Only then can either player draw it out.', alias='lrz-worm-wake'),
    ])]


def _worm_flame():
    # loc_8f94e creates the flame after the body's wait. frame 7 has no tiles but keeps collision $98
    body = V.obj_i - 4
    return [
        when(get('visible', body) & (STATE | (get('timer', body) > 0)), [
            put('x', get('x', body)), put('y', get('y', body) + 14), put('flip', get('flip', body)),
            when(STATE.eq(0), [
                put('state', 1), put('visible', 1), put('frame', 3),
            ], else_=[
                put('timer', TIMER + 1),
                when(TIMER > 0, [
                    when(TIMER.eq(13), [
                        call('s3k_random_number'), put('timer', -1 - V.s3k_rng_word % 64),
                        put('frame', 7), put('visible', 0),
                    ], else_=[put('visible', 1), put('frame', 4 + (TIMER > 4) + (TIMER > 8))]).note(
                        'The animation advances before reading a frame, skipping the first repeated 4. '
                        'Frames 4, 5 and 6 last four ticks each.', alias='lrz-worm-flames',
                    ),
                ]),
            ]),
        ]),
    ]


def _segment():
    # loc_8f910 starts each body part 11 ticks after the one ahead
    return [
        when(~(get('active', PARENT) > 0), [put('visible', 0)], else_=[when(INDEX > 4, _worm_flame(), else_=[
            when(get('visible'), _weave(), else_=[
                when(get('visible', PARENT) & get('timer', PARENT).eq(1), [
                    put('visible', 1), put('x', get('x', PARENT)), put('y', get('y', PARENT)), put('frame', 1),
                    put('vx', get('vx', PARENT)), put('flip', get('flip', PARENT)), put('timer', -11 * INDEX),
                ]),
            ]),
        ])]),
    ]


def _iwamodoki(c):
    if not c['live']('iwamodoki'):
        return []
    launch = []
    for i, (_, _, vx, vy) in enumerate(_fragments(), 1):
        row = V.obj_i + i
        launch.extend([put('active', 1, row), put('vx', vx, row), put('vy', vy, row)])
    displace = [when(player.obj_standing.eq(V.obj_i), [
        player.obj_standing.set(0), player.grounded.set(0), player.s3k_ground_attached.set(0),
    ]) for player in (P1, P2)]
    return [
        when((TIMER > 0) | (on_screen(c, 12, 12) & _approaching(64)), [
            when(TIMER.eq(len(_fuse())), [
                put('active', 0), *displace, V.obj_effect_type.set(4), call('s3k_spawn_effect'), *launch,
                broadcast('sfx_blast'),
            ], else_=[
                put('timer', TIMER + 1), put('frame', L.lrz_fuse[TIMER]),
                when(V.opt_flash & get('frame').eq(4), [put('frame', 3)]),
            ]),
        ]),
    ]


def fragments(c):
    # keep moving after the parent retires and outside the player's contact window
    return [c['onKind']('fragment', [
        # loc_8fb90 selects the first picture by subtype, before byte_8fc87 / byte_8fc8b take over
        when(TIMER.eq(0), [put('frame', 6 + floor(INDEX / 2))], else_=[
            *row_step(), put('vy', get('vy') - 0.21875), put('frame', get('home_frame') + 2 * (TIMER % 2)),
        ]).note('The fragment can hit on its first tick. Its first move, gravity and animation wait until the next tick.',
                alias='lrz-fragment-birth'),
        put('timer', TIMER + 1),
        when((abs_(get('x') - V.camera_x) > c['view']['halfWidth'] + 64)
             | (abs_(get('y') - V.camera_y) > c['view']['height'] / 2 + 64), [put('active', 0)]),
    ])]


def _source_delta(c):
    radius = source_radius(c['chars'])
    x = floor(V.player_x) - floor(get('x'))
    y = floor(V.collision_radius - radius - V.player_y) - floor(0 - get('y'))
    return x, y, radius


def body_touch(c, width, height, actions, *, enabled=None, request=False):
    # touch_width and touch_height include both edges. touch_process stops even if the response does nothing.
    x, y, radius = _source_delta(c)
    overlap = ~(abs_(x) > width + 8) & ~(abs_(y) > radius - 3 + height)
    first = V.lrz_deflected.eq(0) & overlap
    if request:
        first = first | hit_request()
    if enabled is not None:
        first = enabled & first
    return [when(first, [V.lrz_deflected.set(1), *actions])]


def _reflectable(c):
    # each shot a shield turns away: the kinds that hold it, its live state & its harmless one
    shots = [(('bolt', 'projectile'), SHOTS['bolt'], SPENT_BOLT)] if c['live']('bolt') else []
    if c['live']('fragment'):
        shots.append((('fragment',), 0, 1))
    if c['live']('shot'):
        shots.append((('shot',), 1, 2))
    return shots


def _deflect_block(c):
    x, y, _ = _source_delta(c)
    spent = number_param('spent', key='a')
    return define_block('lrz_deflect', ['deflect shot to state', spent], lambda spent: [
        V.s3k_arctan_x.set(x), V.s3k_arctan_y.set(y), call('s3k_arctan'),
        put('vx', sine(V.s3k_arctan + 64) / -32), put('vy', sine(V.s3k_arctan) / 32), put('state', spent),
    ], comment='Bounce the current shot away from the player along GetArcTan at 8 pixels per tick and mark it spent.')


def _shield_pass(c):
    # ShieldTouchResponse turns away the first shot in reach before Touch_Process tests any body
    x, y, _ = _source_delta(c)
    reach = ~(abs_(x) > 28) & ~(abs_(y) > 28)
    reflectable = _reflectable(c)
    deflect = _deflect_block(c)
    all_kinds = tuple(kind for kinds, _, _ in reflectable for kind in kinds)
    match = (
        [when(STATE.eq(reflectable[0][1]), [deflect.call(reflectable[0][2]), stop('this script')])]
        if len(reflectable) == 1 else
        [when(c['rowIs'](*kinds) & STATE.eq(live), [deflect.call(spent), stop('this script')])
         for kinds, live, spent in reflectable]
    )
    return [
        V.lrz_deflected.set(0),
        when((V.obj_shield > 0) & V.s3k_dead.eq(0) & V.s3k_ring_hold.eq(0), [
            V.obj_n.set(1), repeat(L.obj_nearby.length, [
                V.obj_i.set(L.obj_nearby[V.obj_n]),
                when(c['rowIs'](*all_kinds), [
                    when((get('active') > 0) & reach, match),
                ]),
                V.obj_n.change(1),
            ]),
        ]),
    ]


def hurt_touch(c, width, height, enabled=None, *, fire=False):
    hit = [when(FIRE, damage())] if fire else damage()
    return body_touch(c, width, height, hit, enabled=enabled)


def deflected_hit(c, live, spent):
    # after the shield pass, Touch_ChkHurt can still bounce the first shot to reach the body
    # double_jump_flag is the flap counter for tails, but the move state for knuckles
    coasting = V.s3k_char.eq(CHAR['tails']) & V.tails_flap.eq(1)
    airborne = V.s3k_char_state.eq(1) & (coasting | V.s3k_char.eq(CHAR['knuckles']))
    no_power = V.obj_invincibility_ticks.eq(0) & V.s3k_super_active.eq(0)
    deflect = _deflect_block(c)
    return body_touch(c, 4, 4, [
        when((V.obj_shield > 0) | (no_power & airborne), [deflect.call(spent)], else_=damage()),
    ], enabled=STATE.eq(live))


def _gas():
    # one visible puff represents the cloud. its emitter waits for the worn cloud to disperse
    return [
        when(STATE > 0, [
            when(get('active', STATE).eq(0) | ~get('parent', STATE).eq(V.obj_i), [
                put('state', 0), put('timer', 0), put('cooldown', 32),
            ]),
        ]),
        put('visible', 1 * (~(STATE > 0) & get('cooldown').eq(0) & get('active', PARENT))),
        when(get('visible'), [
            when(STATE.eq(0) & TIMER.eq(0), [
                put('x', X - 12 * get('flip', PARENT)), put('y', Y - 8 * get('flip_y')),
            ]),
            put('frame', 2 + floor(TICK / 8) % 6), put('timer', TIMER + 1),
            when(STATE.eq(0) & (TIMER > 112), [
                put('y', get('y') - 0.25), V.s3k_probe_x.set(get('x')), V.s3k_probe_y.set(get('y') - 24),
                object_tile_point(FLOOR), when(V.s3k_probe_solid, [put('state', -1), put('timer', 0)]),
            ]),
            when((STATE.eq(-1) & TIMER.eq(128)) | (get('y') < 0 - V.s3k_height_px), [
                put('state', 0), put('timer', 0), put('cooldown', 32), put('visible', 0),
            ]),
        ]),
    ]


def _gas_slot(c):
    return c['firstScatteredRing'] + 32 + int(c['has'](1))


def _attach(c):
    slot = _gas_slot(c) + V.s3k_p2_pass
    exposed = ~V.rolling & V.spin_charge.eq(0) & ~V.obj_shield.eq(7) & ~V.hurt_active
    return body_touch(c, 4, 4, [
        when(exposed & get('active', slot).eq(0), [
            put('visible', 0), put('state', slot), put('parent', V.obj_i, slot),
            put('active', 1, slot), put('timer', -1, slot), put('state', V.input_axis, slot), put('range', 0, slot),
            put('x', V.player_x, slot), put('y', V.player_y, slot),
        ]),
    ], enabled=get('visible'))


def _wear():
    # Check_LRControllerShake counts six changes of direction in a 61-tick window
    escape = (INDEX > 5) | (V.spin_charge > 0) | V.obj_shield.eq(7) | V.s3k_dead
    return [
        put('timer', TIMER + 1), put('x', V.player_x), put('y', V.player_y),
        put('frame', 2 + floor(TIMER / 8) % 6),
        when((TIMER % 61).eq(1), [put('range', 0)]),
        when(~V.input_axis.eq(0) & ~V.input_axis.eq(STATE), [
            put('state', V.input_axis), put('range', INDEX + 1),
        ]),
        when(escape, [put('active', 0)], else_=[
            when(TIMER > 0, [
                V.vx.set(V.vx * 7 / 8),
                when(V.grounded, [V.ground_speed.set(V.ground_speed * 7 / 8)], else_=[V.vy.set(V.vy * 7 / 8)]),
                when((TIMER % 60).eq(0), [
                    when(V.rings > 0, [V.rings.change(-1), broadcast('sfx_ring')], else_=[
                        put('active', 0), call('s3k_object_delta'), call('physics_respawn'),
                    ]),
                ]),
            ]),
        ]),
    ]


def procedures(c):
    shoot = [_shoot(c)] if any(c['live'](kind) for kind in SHOTS) else []
    if _has_reflectable(c):
        shoot.extend([arctan_procedure(), _deflect_block(c), procedure(
            'lrz_shield_pass', _shield_pass(c), label='turn away a shot with the shield',
            comment='Run this before a player touches anything. A shield turns away the first bolt, rock fragment '
                    'or boss shot in reach, even when a fireball hits the player on the same tick. It also clears '
                    'the body-touch latch so only the first overlapping body resolves.',
        )])
    if not c['live']('gas'):
        return shoot
    return [*shoot, procedure('lrz_wear_gas', _wear(), label='shake off the gas',
                              comment='Each player has a cloud slot. Shake left and right or charge a spin dash to '
                                      'escape. The shared ring count drains once per second for each trapped player.')]


def before_contacts(c):
    # clearing the body hit here covers a player whose last pass ended in a kill
    return [call('lrz_shield_pass')] if c['has'](1) or c['has'](2) else [V.lrz_deflected.set(0)]


def after_contacts(c):
    if not c['live']('gas'):
        return []
    slot = _gas_slot(c) + V.s3k_p2_pass
    return [when(get('active', slot), [V.obj_i.set(slot), call('lrz_wear_gas')])]


def release_missing(c):
    if not c['live']('gas'):
        return []
    return [when(~sidekick.passing(), [put('active', 0, _gas_slot(c) + 1)])]


def reset(c):
    # a respawn also clears the shots still in the borrowed effect slots
    gas = [put('active', 0, _gas_slot(c) + i) for i in range(2)] if c['live']('gas') else []
    row = V.obj_j
    extra = _extra_shots(c)
    clear = [row.set(extra[0]), repeat(len(extra), [put('active', 0, row), row.change(1)])] if extra else []
    return [*gas, *clear, row.set(c['firstProjectile']), repeat(16, [
        when((get('state', row) > 5) & (get('state', row) < 10), [put('active', 0, row)]), row.change(1),
    ])]


def contact_head(c):
    # loc_1FF48 saves the player's speed because the solid pass clears it before it reports a hit from below
    if not c['live']('rock'):
        return []
    row = V.obj_platform_row
    return [when(c['rowIs']('rock', index=row) & (get('subtype', row) % 16).eq(8), [put('vy', V.vy, row)])]


def bottom_contact(c):
    row = V.obj_platform_row
    spikes = [kind for kind in ('chain', 'press') if c['live'](kind)]
    blocks = []
    if spikes:
        # damage spills rings, which must wait for this player's contact pass
        blocks.append(when(c['rowIs'](*spikes, index=row), [put('contact_tick', STAMP, row)]))
    if c['live']('rock'):
        blocks.append(when(c['rowIs']('rock', index=row) & (get('subtype', row) % 16).eq(8), [
            # the effect spawner reads obj_i, while the solid sweep walks obj_platform_row
            V.vy.set(get('vy', row)), put('active', 0, row), V.obj_phase.set(V.obj_i), V.obj_i.set(row),
            V.obj_effect_type.set(4), call('s3k_spawn_effect'), V.obj_i.set(V.obj_phase), broadcast('sfx_collapse'),
        ]))
    return blocks


def motion(c):
    on = c['onKind']
    return [
        on('magma', [
            put('is_platform', V.lrz_basin),
            when(V.lrz_basin, [put('y', V.lrz_lava - 128)]),
        ]),
        *[on(kind, _swing(False)) for kind in ('pendulum', 'cold-pendulum')],
        *[on(kind, _swing(True)) for kind in ('pendulum-link', 'cold-pendulum-link')],
        on('orbit-x', _orbit(False)), on('orbit-y', _orbit(True)), on('ball', _ball(c)),
        on('stalactite', _fall()), *_jets(c), on('fireworm', _worm(c)), on('segment', _segment()),
        on('iwamodoki', _iwamodoki(c)),
        on('toxomister', [
            put('frame', 1), when((TICK % 8).eq(0), [put('flip', 1 - 2 * (V.player_x > X))]),
        ]),
        on('gas', _gas()),
    ]


def enemies(c):
    def fight(kind):
        radius = 4 if kind == 'toxomister' else 12
        return c['onKind'](kind, body_touch(c, radius, radius, [
            when(c['attacking'](), [call('s3k_object_defeat')], else_=damage()),
        ], enabled=get('visible'), request=True))

    return [fight(kind) for kind in ENEMIES]


def _shot_hits(c):
    hits = {
        'fireball': hurt_touch(c, 8, 4, STATE.eq(SHOTS['fireball']), fire=True),
        'bolt': deflected_hit(c, SHOTS['bolt'], SPENT_BOLT),
        'flame': hurt_touch(c, 4, 4, STATE.eq(SHOTS['flame']), fire=True),
    }
    hits = {kind: blocks for kind, blocks in hits.items() if c['live'](kind)}
    return [*[c['onKind'](kind, blocks) for kind, blocks in hits.items()],
            c['onKind']('projectile', [blocks for kind in hits for blocks in hits[kind]])]


def contact(c):
    on = c['onKind']
    front = STATE.eq(1)
    segment = ((INDEX < 5) & get('visible') | (INDEX > 4) & STATE) & (get('active', PARENT) > 0)
    burning = (V.lrz_hot | V.s3k_act.eq(2)) & ~V.lrz_opened
    standing = V.obj_standing.eq(V.obj_i) & V.grounded
    # the act 2 floor can stand two pixels above the invisible lava box
    feet = 0 - V.obj_player_dy - V.collision_radius
    surface = V.grounded & (abs_(V.obj_player_dx) < get('width') + 8) & (abs_(feet - get('top')) < 3)
    return [
        on('lava', [when(burning & FIRE & (standing | surface | touch(get('width'), get('top'))), damage())]),
        on('magma', [when(V.lrz_basin & burning & FIRE & standing, damage())]),
        # loc_5a0ac / loc_5a0de keep carrying both riders after the capsule opens
        on('current', [when(get('is_platform') & standing, [
            when(burning & V.s3k_transition_state.eq(0) & (FIRE | V.s3k_p2_pass), damage()),
            V.player_x.change(V.lrz_current * 3 / 256),
        ])]),
        on('waterfall', hurt_touch(c, 32, 8, get('visible'), fire=True)),
        on('gas', _attach(c)), on('fragment', deflected_hit(c, 0, 1)), *_shot_hits(c),
        on('stalactite', hurt_touch(c, 12, 20, STATE < 2)),
        # loc_4A76C / loc_43214 hurt from below
        *[on(kind, [when(get('contact_tick').eq(STAMP), damage())]) for kind in ('chain', 'press')],
        # a circling ball only hurts on the near half of its turn
        on('ball', hurt_touch(c, 24, 24, any_(SUB.eq(0), STATE > 1, (2 - TIMER * 2) % 256 > 127))),
        # objdat_lrzrockcrusher uses $10. loc_903cc changes $8b to $12 for the upper four drills.
        on('crusher', hurt_touch(c, 40, 16, STATE)),
        on('drill', hurt_touch(c, 8, 8 + 8 * (INDEX > 3), get('visible'))),
        *[on(kind, hurt_touch(c, 12, 12, front)) for kind in ('orbit-x', 'orbit-y')],
        # the parts go with the head on the hit that destroys it. only the flame above one respects a fire shield
        on('segment', body_touch(c, 4, 4, [
            when((INDEX < 5) | FIRE, damage()).note(
                'A blank flame still burns. Only its picture disappears during the random wait.', alias='lrz-blank-flame',
            ),
        ], enabled=segment)),
        on('spike-shot', hurt_touch(c, 12, 12)),
        *[on(kind, hurt_touch(c, 12, 12)) for kind in ('pendulum', 'cold-pendulum')],
    ]
