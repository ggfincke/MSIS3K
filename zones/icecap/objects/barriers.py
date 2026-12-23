# zones/icecap/objects/barriers.py
# ice barriers, sloped floors and rolling triggers

from engine.core.tables import read_table
from engine.player import knuckles as knux
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, repeat, scalar, when
from engine.player.characters import CHAR, characters_live
from engine.objects.rows import abs_, all_, any_, get, put
from engine.objects.runtime import effect_slot_start, free_slot_search
from engine.world.shake import SCREEN_SHAKE_ARRAY
from zones.icecap.objects import freezer
from zones.icecap.objects.platforms import SLIDING

BARRIERS = {'ice-wall': (32, 64), 'segment-column': (32, 16), 'cork-floor': (19, 36)}
CORK_HEIGHTS = read_table('zones/icecap/assets/tables/objects-barriers.json', 'CORK_HEIGHTS', tuple, 28)
CUBE_OFFSETS = read_table('zones/icecap/assets/tables/objects-barriers.json', 'CUBE_OFFSETS', tuple, 12)
CUBE_SPEEDS = read_table('zones/icecap/assets/tables/objects-barriers.json', 'CUBE_SPEEDS', tuple, 12)
WALL_OFFSETS = read_table('zones/icecap/assets/tables/objects-barriers.json', 'WALL_OFFSETS', tuple, 9)
CORK_FRAGMENT, CUBE_FRAGMENT, WALL_FRAGMENT, COLUMN_FRAGMENT = 15, 16, 17, 18
DEBRIS_SLOTS = 64
DEBRIS_ART = {CORK_FRAGMENT: 'cork-fragment', CUBE_FRAGMENT: 'ice-cube-fragment',
              WALL_FRAGMENT: 'ice-wall-fragment', COLUMN_FRAGMENT: freezer.SHARD}
CONTACT_STATE = ('icz_landing_roll', 'icz_debris_index', 'icz_debris_saved_row')
FORCED_ROLL = 'icz_forced_roll'


def _init_row(row, placement, act, *, rows, **_):
    kind = row['kind']
    subtype = placement.get('subtype', 0)
    if kind in BARRIERS:
        row['width'], row['top'] = BARRIERS[kind]
    if kind == 'cork-floor':
        row['frame'] = subtype & 15
        if subtype and rows and rows[-1]['kind'] == kind and rows[-1]['x'] == row['x']:
            row['parent'] = len(rows)
    if kind == 'ice-block':
        row.update(width=19, top=16)
    if kind == 'ice-cube':
        row.update(width=24, top=16)
    if kind == 'segment-column':
        row.update(frame=10, subtype=0)
    if kind == 'auto-spin':
        row.update(range=32, state=int(bool(subtype & 4)), timer=-1, vx=-1)


def _column_rows(row, placement, act, *, rows, **_):
    if row['kind'] != 'segment-column':
        return
    bottom = len(rows)
    count = 4 if placement.get('subtype') else 3
    for index in range(1, count):
        height = row['y'] + 32 * index
        rows.append({**row, 'parent': bottom, 'source': -1, 'subtype': 2 * index,
                     'frame': 3 if index == 3 else 10, 'y': height, 'origin_y': height})


def _detach(c, row):
    partners = []
    if characters_live(c['view']):
        for passing, partner in [(1, 's3k_p1_'), (0, 's3k_p2_')]:
            standing = V[partner + 'obj_standing']
            partners.append(when(V.s3k_p2_pass.eq(passing) & standing.eq(row), [
                standing.set(0), V[partner + 'grounded'].set(0),
            ]))
    return [when(V.obj_standing.eq(row), [V.obj_standing.set(0), V.grounded.set(0)]), *partners]


def _hide(row):
    return [put('active', 0, row), put('visible', 0, row)]


def platform_side(c):
    row = V.obj_platform_row
    result = []
    if c['live']('ice-wall') and characters_live(c['view']):
        result.append(when(c['rowIs']('ice-wall', index=row) & V.s3k_char.eq(CHAR['knuckles']), [
            *_break_wall(c, row), knux.wall_break(),
        ]))
    if c['live']('segment-column'):
        bottom = get('parent', row).eq(0) | get('active', row - 1).eq(0)
        fast_roll = all_(V.grounded, V.rolling, ~(abs_(V.vx) < 6))
        smash = any_(fast_roll, V.boost_active, V.air_boost_ticks > 0)
        result.append(when(all_(c['rowIs']('segment-column', index=row), bottom, get('state', row).eq(0),
                                get('frame', row).eq(10), smash), [
            V.ground_speed.set(V.vx), *_scatter(COLUMN_FRAGMENT, 1, 12, row),
            put('vx', get('vx', row) + 1, row), *_hide(row), *_detach(c, row), broadcast('sfx_collapse'),
        ]))
    return result


def _deck_wall_impact(c):
    if not (c['live']('ice-wall') and c['live']('path-platform')):
        return []
    deck, wall = V.icz_impact_deck, V.icz_impact_wall
    dx = get('x', deck) - get('x', wall)
    dy = c['wdy'](get('y', deck) - get('y', wall))
    moving = (get('active', deck) > 0) & ~(get('state', deck) < SLIDING)
    return [
        V.icz_impact_index.set(1),
        repeat(L.icz_path_decks.length, [
            deck.set(L.icz_path_decks[V.icz_impact_index]),
            when(moving, [
                V.icz_impact_wall_index.set(1),
                repeat(L.icz_ice_walls.length, [
                    wall.set(L.icz_ice_walls[V.icz_impact_wall_index]),
                    when(all_(get('active', wall) > 0, ~(dx < -48), dx < 48, dy > -64, ~(dy > 64)), [
                        *_break_wall(c, wall),
                    ]),
                    V.icz_impact_wall_index.change(1),
                ]),
            ]),
            V.icz_impact_index.change(1),
        ]),
    ]


def _column_settle():
    # each survivor waits on its predecessor's collapse before starting its own drop
    predecessor = V.obj_i - 1
    return when(get('parent') > 0, [
        when(get('state').eq(2), [
            put('y', get('y') - 4), put('timer', get('timer') - 1),
            when(get('timer').eq(0), [
                put('state', 0), V.icz_column_shake.set(16), broadcast('sfx_mecha_land'),
            ]),
        ], else_=[
            when(get('state').eq(1), [
                put('timer', get('timer') - 1),
                when(get('timer').eq(0), [put('state', 2), put('timer', 8)]),
            ], else_=[
                when(get('vx', predecessor) > get('vx'), [
                    put('vx', get('vx') + 1), put('state', 1),
                    put('timer', 16 + 4 * (get('subtype') - 2 * (get('vx') - 1))),
                ]),
            ]),
        ]),
    ])


def _cork_top():
    row = V.obj_platform_row
    offset = (V.player_x - get('x', row)) * get('flip', row)
    index = floor((27 + offset - (get('flip', row) < 0)) / 2) + 1
    return L.icz_cork_heights[index]


def _platform_head(c):
    if not c['live']('cork-floor'):
        return []
    row = V.obj_platform_row
    return when(all_(c['rowIs']('cork-floor', index=row), get('active', row) > 0,
                     abs_(V.player_x - get('x', row)) < 27), [
        V.obj_platform_top.change(_cork_top() - 36),
        when(all_(V.obj_standing.eq(row), V.s3k_step_was_grounded, ~(V.vy > 0)),
             [call('s3k_platform_land')]),
    ])


def _declarations(c):
    result = [scalar(name) for name in CONTACT_STATE] if _has_debris(c) else []
    if c['live']('cork-floor'):
        result.append(list_('icz_cork_heights', CORK_HEIGHTS))
    if c['live']('ice-cube'):
        for name, values in zip(('offset_x', 'offset_y'), zip(*CUBE_OFFSETS, strict=True), strict=True):
            result.append(list_('icz_cube_' + name, values))
    if c['live']('ice-cube') or c['live']('ice-wall'):
        for name, values in zip(('speed_x', 'speed_y'), zip(*CUBE_SPEEDS, strict=True), strict=True):
            result.append(list_('icz_cube_' + name, values))
    if c['live']('ice-wall'):
        for name, values in zip(('offset_x', 'offset_y'), zip(*WALL_OFFSETS, strict=True), strict=True):
            result.append(list_('icz_wall_' + name, values))
    if c['live']('segment-column'):
        result.append(list_('icz_column_shake_offsets', SCREEN_SHAKE_ARRAY[:16]))
    if c['live']('ice-wall') and c['live']('path-platform'):
        result.extend(scalar('icz_impact_' + id_) for id_ in ('deck', 'wall', 'index', 'wall_index'))
        result.append(list_('icz_path_decks', [i for i, row in enumerate(c['rows'], 1)
                                                if row['kind'] == 'path-platform' and row['subtype'] in (0, 2)]))
        result.append(list_('icz_ice_walls', [i for i, row in enumerate(c['rows'], 1) if row['kind'] == 'ice-wall']))
    return result


def _procedures(c):
    return [
        procedure('icz_shatter_the_cube', _shatter_cube(c), label='shatter the ice cube') if c['live']('ice-cube') else [],
        procedure('icz_crumble_cork', _crumble_cork(c)) if c['live']('cork-floor') else [],
        procedure('icz_spawn_traversal_debris', _spawn_debris(c)) if _has_debris(c) else [],
    ]


def platform_landing(c, land):
    cubes, cork = c['live']('ice-cube'), c['live']('cork-floor')
    if not (cubes or cork):
        return land
    row = V.obj_platform_row
    rolling = V.icz_landing_roll
    return [
        rolling.set(V.rolling), *land,
        when(rolling & c['rowIs']('ice-cube', index=row), [call('icz_shatter_the_cube')]) if cubes else [],
        when(c['rowIs']('cork-floor', index=row), [
            when(rolling & V.s3k_collision_plane.eq(1), [call('icz_crumble_cork')], else_=[
                V.s3k_collision_plane.set(0),
            ]),
        ]) if cork else [],
    ]


def _scatter(effect, start, count, row=V.obj_platform_row):
    index = V.icz_debris_index
    return [
        V.icz_debris_saved_row.set(V.obj_i), V.obj_i.set(row),
        index.set(start), V.obj_effect_type.set(effect),
        repeat(count, [call('icz_spawn_traversal_debris'), index.change(1)]),
        V.obj_i.set(V.icz_debris_saved_row),
    ]


def _has_debris(c):
    return any(c['live'](kind) for kind in ('ice-cube', 'cork-floor', 'ice-wall', 'segment-column'))


def debris_rows(c):
    return [{'kind': 'projectile', 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'source': -2}
            for _ in range(DEBRIS_SLOTS)]


def _spawn_debris(c):
    first = c['firstScatteredRing'] + 32
    return [
        *free_slot_search(first, DEBRIS_SLOTS),
        when(V.obj_projectile_slot > 0, [*effect_slot_start(), put('visible', 1, V.obj_projectile_slot), _debris_velocity(c)]),
    ]


def _debris_velocity(c):
    index, slot = V.icz_debris_index, V.obj_projectile_slot
    return [
        when(V.obj_effect_type.eq(COLUMN_FRAGMENT), [
            put('x', get('x') + ((index - 1) % 4) * 8 - 12, slot),
            put('y', get('y') + 8 - floor((index - 1) / 4) * 8, slot),
            put('vx', L.icz_shard_vx[index], slot), put('vy', L.icz_shard_vy[index], slot),
            call('s3k_random_number'), put('range', V.s3k_rng_word % 4, slot),
            put('subtype', index - 1, slot), put('frame', 0, slot), put('timer', 40, slot),
        ]) if c['live']('segment-column') else [],
        when(V.obj_effect_type.eq(WALL_FRAGMENT), [
            put('x', get('x') + L.icz_wall_offset_x[index], slot),
            put('y', get('y') + L.icz_wall_offset_y[index], slot),
            put('vx', L.icz_cube_speed_x[index], slot), put('vy', L.icz_cube_speed_y[index], slot),
            put('frame', 0, slot), put('timer', 96, slot),
        ]) if c['live']('ice-wall') else [],
        when(V.obj_effect_type.eq(CUBE_FRAGMENT), [
            put('x', get('x') + L.icz_cube_offset_x[index], slot),
            put('y', get('y') + L.icz_cube_offset_y[index], slot),
            put('vx', L.icz_cube_speed_x[index] * get('flip'), slot),
            put('vy', L.icz_cube_speed_y[index], slot), put('frame', (index - 1) % 4, slot),
            put('timer', 40, slot),
        ]) if c['live']('ice-cube') else [],
        when(V.obj_effect_type.eq(CORK_FRAGMENT), [
            put('x', get('x') - 8 + 16 * ((index - 1) % 2), slot),
            put('y', get('y') + 36 + 4 * get('subtype') - 16 * floor((index - 1) / 2), slot),
            put('vx', (1 - 2 * (index % 2)) * (1.25 - floor((index - 1) / 2) / 8), slot),
            put('vy', 10 - floor((index - 1) / 2) + 0.5 * (index > 10) + 0.5 * (index > 12), slot), put('frame', index - 1, slot),
            put('timer', 60, slot),
        ]) if c['live']('cork-floor') else [],
    ]


def _debris_motion(c):
    if not _has_debris(c):
        return []
    age = 40 - get('timer') + get('range')
    return [
        when(get('state').eq(COLUMN_FRAGMENT), [
            put('vy', get('vy') - freezer.GRAVITY),
            put('visible', (age % 2).eq(1)), put('frame', freezer.shard_frame(get('subtype'), age)),
        ]) if c['live']('segment-column') else [],
        when(get('state').eq(CORK_FRAGMENT), [put('vy', get('vy') - 24 / 256)]),
        when(get('state').eq(WALL_FRAGMENT), [
            put('vy', get('vy') - 56 / 256), put('frame', floor((96 - get('timer')) / 3) % 4),
        ]),
        when(get('state').eq(CUBE_FRAGMENT), [
            put('vy', get('vy') - 56 / 256), put('frame', (get('frame') + 1) % 4),
        ]),
    ]


def _break_wall(c, row):
    return [*_scatter(WALL_FRAGMENT, 1, 9, row), *_hide(row), *_detach(c, row), broadcast('sfx_collapse')]


def _crumble_cork(c):
    row = V.obj_platform_row
    return [
        *_scatter(CORK_FRAGMENT, get('subtype', row) + 1, 14 - get('subtype', row)),
        *_hide(row), *_detach(c, row), V.rolling.set(1), broadcast('sfx_collapse'),
    ]


def _shatter_cube(c):
    row = V.obj_platform_row
    return [
        # rideobject_setride runs player_touchfloor before the rolling bounce
        when(~V.s3k_step_was_grounded, [V.s3k_jumping.set(0), call('s3k_air_landing')]),
        *_scatter(CUBE_FRAGMENT, 1, 12), *_hide(row), *_detach(c, row),
        V.rolling.set(1), V.vy.set(3), broadcast('sfx_boss_hit'),
    ]


def _snow_broken(c):
    return all_(
        V.s3k_act.eq(1), V.icz_entry_break_ice,
        abs_(get('home_x') - V.icz_entry_snow_x) < 64,
        abs_(c['wdy'](get('home_y') - V.icz_entry_snow_y)) < 128,
    )


def _open_cave(c):
    return when(_snow_broken(c), [
        put('active', 0), put('visible', 0),
        when(V.obj_standing.eq(V.obj_i), [V.obj_standing.set(0), V.grounded.set(0)]),
        broadcast('sfx_collapse'),
    ])


def _motion(c, _):
    return [
        c['onKind']('segment-column', [_open_cave(c) if c['has'](1) else [], _column_settle()]),
        c['onKind']('cork-floor', [
            put('is_platform', 1 * (get('parent').eq(0) | get('active', get('parent')).eq(0))),
        ]),
    ]


def _spin_crossing(c, *, sidekick=False):
    latch = 'vx' if sidekick else 'timer'
    vertical = get('state').eq(1)
    delta_x, delta_y = V.player_x - get('x'), c['wdy'](V.player_y - get('y'))
    past = (vertical & ~(delta_y > 0)) | (~vertical & ~(delta_x < 0))
    before = (vertical & (delta_y < 0)) | (~vertical & (delta_x > 0))
    in_span = (vertical & (abs_(delta_x) < get('range'))) | (~vertical & (abs_(delta_y) < get('range')))
    forward = (past & get('flip').eq(1)) | (~past & get('flip').eq(-1))
    return c['onKind']('auto-spin', [
        when(get(latch) < 0, [put(latch, 1 * before)], else_=[
            when(~get(latch).eq(1 * past), [
                put(latch, 1 * past),
                when(in_span, [
                    when(forward, [
                        V[FORCED_ROLL].set(1),
                        when(vertical, [
                            V.grounded.set(1), V.surface_angle.set(-90), V.obj_standing.set(0),
                            V.ground_speed.set(0 - V.vy), V.vx.set(0),
                        ], else_=[V.ground_speed.set(5.5 * get('flip'))]),
                        when(~V.rolling, [
                            V.rolling.set(1), V.player_pose.set('roll'),
                            broadcast('s3k_watch_roll') if sidekick else when(~V.grounded, [broadcast('s3k_watch_roll')]),
                        ]),
                    ], else_=[V[FORCED_ROLL].set(0)]),
                ]),
            ]),
        ]),
    ])


def sidekick_contact(c):
    return [_spin_crossing(c, sidekick=True)]


def _home_reset(c):
    open_cave = when(c['rowIs']('segment-column') & _snow_broken(c), [put('active', 0), put('visible', 0)])
    return [
        when(c['rowIs'](*BARRIERS, 'ice-cube'), [
            put('visible', 1), open_cave if c['has'](1) else [],
        ]),
        when(c['rowIs']('auto-spin'), [put('timer', -1), put('vx', -1)]),
    ]


family = {
    'kinds': {
        38: 'auto-spin', 42: 'cork-floor', 177: 'ice-wall', 179: 'segment-column',
        182: 'ice-cube', 187: 'ice-block',
    },
    'invisible': ['auto-spin'],
    'solidKinds': [*BARRIERS, 'ice-cube'],
    'platformKinds': ['ice-block'],
    'motionKinds': ['segment-column', 'cork-floor'],
    'declarationsAfterSprings': _declarations,
    'childRows': _column_rows,
    'initRow': _init_row,
    'homeResets': _home_reset,
    'retained': lambda row, rows: row['kind'] in BARRIERS,
    'proceduresAfterContacts': _procedures,
    'machineryMotion': _motion,
    'platformContactHead': _platform_head,
    'afterWindow': _deck_wall_impact,
    'projectileTail': _debris_motion,
    'machineryContact': _spin_crossing,
}
