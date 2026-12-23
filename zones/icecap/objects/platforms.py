# zones/icecap/objects/platforms.py
# moving rides, collapsing surfaces and pressure switches

from engine.core.blocks import V, call, floor, held, math, procedure, scalar, when
from engine.player.characters import P2, characters_live
from engine.objects.rows import abs_, all_, get, put
from zones.icecap.objects import ride_children as rides
from zones.icecap.objects import switch_machinery
from zones.icecap.objects.terrain import object_sensor

PLATFORMS = {
    'tension-bridge': (96, 8),
    'path-platform': (32, 20),
    'swinging-platform': (32, 8),
}
BRIDGE = 'tension-bridge'
PLANK = 'tension-bridge-plank'
PLANK_STEP = 16
PLANK_DROP = 3
DRAW_ALIAS = {PLANK: BRIDGE}
AIR_GRAVITY = 56 / 256
PATH_STAND, PATH_PUSH, PATH_FLOAT = 0, 2, 6
WAITING, STARTING, SLIDING, FALLING, PARKED, IMPACT = range(6)
FLOAT_SINKING, FLOAT_RISING = range(1, 3)
SWINGING, RELEASED, COASTING = range(1, 4)
SWING_ACCELERATION = 16
SWING_RELEASE_ANGLE = 0x4800
SWING_DRAW_LIMIT = 0x6E00


def _init_row(row, placement, act, **_):
    switch_machinery.init_row(row, placement, act)
    kind = row['kind']
    if kind not in PLATFORMS:
        return
    row['width'], row['top'] = PLATFORMS[kind]
    variant = placement.get('subtype', 0) & 15
    if kind == BRIDGE:
        count = max(4, min(12, variant))
        row.update(range=count, width=count * PLANK_STEP // 2, state=int(bool(placement.get('subtype', 0) & 128)))


def _bridge_rows(row, placement, act, *, rows, **_):
    switch_machinery.child_rows(row, placement, act, rows=rows)
    if row['kind'] != BRIDGE:
        rides.append_rows(row, rows)
        return
    parent, count = len(rows), row['range']
    for index in range(count):
        # sub_38756 starts the planks half the count to the left, so an even bridge leans 8 px left of its object
        x = row['x'] + PLANK_STEP * (index - count // 2)
        # sub_38D74 hangs a sloped bridge from its first plank, level with the object
        y = row['y'] - PLANK_DROP * index * row['state']
        rows.append({**row, 'kind': PLANK, 'parent': parent, 'source': -1, 'subtype': index,
                     'x': x, 'origin_x': x, 'y': y, 'origin_y': y, 'width': PLANK_STEP // 2, 'visible': 1})


def _bridge_plank(c):
    # planks share the load under the rider, with a shallower bend near the two anchors
    parent = get('parent')
    count = get('range')
    flex = 1 - abs_(get('subtype') - (count - 1) / 2) / (count / 2)
    load = V.icz_bridge_load
    sag = get('timer')

    def weight(player):
        standing = player.obj_standing
        distance = abs_(player.player_x - get('x'))
        on_bridge = all_(standing > parent, standing < parent + count + 1)
        if player is P2:
            on_bridge = V.s3k_sidekick.eq(1) & on_bridge
        # the nearest rider sets the bend without doubling the depth on a shared plank
        reach = 1 - distance / 56
        return when(on_bridge & (reach > load), [load.set(reach)])

    return [
        load.set(0), weight(V),
        weight(P2) if characters_live(c['view']) else [],
        load.set(load * 12 * flex),
        put('timer', sag + (load - sag) * 0.32),
        put('y', get('home_y') - sag),
    ]


def _bridge_step():
    row = V.obj_platform_row
    index, count = get('subtype', row), get('range', row)
    offset, rise = V.icz_plank_offset, V.icz_plank_rise
    land = call('s3k_platform_land')
    on_bridge = get('parent', V.obj_standing).eq(get('parent', row))
    return [
        offset.set(V.player_x - get('x', row)),
        rise.set(V.obj_platform_top + V.collision_radius - V.player_y),
        when(on_bridge, [
            when((abs_(offset) < PLANK_STEP / 2 + 1) & (abs_(rise) < 8), land),
        ], else_=[
            # loc_1E45A takes a plank from 12 px above the feet to 4 px below them
            when((rise > -5) & (rise < 13), [
                when((V.vx > 0) & (offset < 0), [when(index.eq(0), land)]),
                when((V.vx < 0) & (offset > 0), [when(index.eq(count - 1), land)]),
            ]),
        ]),
    ]


def _platform_head(c):
    row = V.obj_platform_row
    return [
        *switch_machinery.platform_contact_head(c), rides.step_onto_swing(c),
        when(all_(V.s3k_step_was_grounded, c['rowIs'](PLANK, index=row), get('active', row) > 0,
                  abs_(V.player_x - get('x', row)) < PLANK_STEP / 2 + V.collision_radius),
             [call('icz_step_onto_bridge')]) if c['live'](PLANK) else [],
    ]


def _standing(c, *, either=True):
    standing = V.obj_standing.eq(V.obj_i)
    if either and characters_live(c['view']):
        standing = standing | (V.s3k_sidekick.eq(1) & P2.obj_standing.eq(V.obj_i))
    return standing


def _weighted_float(c):
    return [
        when(get('state').eq(WAITING), [when(_standing(c), [put('state', FLOAT_SINKING)])], else_=[
            when(get('state').eq(FLOAT_SINKING), [
                when(_standing(c), [put('y', get('y') - 1)], else_=[put('state', FLOAT_RISING), put('vy', 0)]),
            ], else_=[
                put('vy', get('vy') + 32 / 256), put('y', get('y') + get('vy')),
                when(~(get('y') < get('home_y')), [put('y', get('home_y')), put('vy', 0), put('state', WAITING)]),
            ]),
        ]),
    ]


def _path_trigger(c):
    direction = held('right') - held('left')
    offset = get('x') - V.player_x
    pushing = all_(V.grounded, ~direction.eq(0), V.s3k_push_side.eq(direction),
                   abs_(offset - direction * (get('width') + V.collision_radius)) < 2,
                   abs_(V.player_y - get('y')) < get('top') + V.collision_radius)
    return [
        when(get('subtype').eq(PATH_STAND), [
            when(_standing(c, either=False), [put('state', STARTING), put('timer', 16)]),
        ], else_=[
            when(pushing, [
                put('timer', get('timer') + 1),
                when(get('timer').eq(16), [put('state', SLIDING), put('vx', direction / 2)]),
            ], else_=[put('timer', 0)]),
        ]),
    ]


def _deck_floor(radius, reach, *, path=False):
    # the original floor probe uses integer position words and the last empty pixel above the tile
    x, y = get('x'), get('y')
    if path:
        x, y = floor(x), math('ceiling', y) - 1
    return [
        V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y - radius),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
        V.s3k_sensor_min.set(-32 if path else -16), V.s3k_sensor_max.set(reach), object_sensor(),
    ]


def _deck_wall(radius, direction):
    # the rightward ray uses the last empty pixel to the left of the wall
    return [
        V.s3k_sensor_x.set(floor(get('x')) + direction * radius + (direction > 0)),
        V.s3k_sensor_y.set(math('ceiling', get('y'))),
        V.s3k_sensor_direction.set(2 - direction), V.s3k_sensor_mask.set(2),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
    ]


def _path_impact(c):
    spring = V.obj_i + len(rides.OFFSETS) + 1
    return [
        put('state', IMPACT), put('visible', 0), put('is_platform', 0), *rides.place_path_debris(),
        put('active', 1, spring), put('visible', 1, spring),
        when(_standing(c, either=False), [V.obj_standing.set(0), V.grounded.set(0)]),
        when(V.s3k_sidekick.eq(1) & P2.obj_standing.eq(V.obj_i), [
            P2.obj_standing.set(0), P2.grounded.set(0),
        ]) if characters_live(c['view']) else [],
    ]


def _path_slide(c):
    speed, slope = V.icz_path_speed, get('timer')
    direction = 1 - 2 * (get('vx') < 0)
    return [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        *_deck_floor(18, 8, path=True),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 8), [
            put('y', get('y') - V.s3k_sensor_distance),
            put('timer', floor((0 - V.s3k_sensor_angle) * 256 / 360 + 0.5)),
            speed.set(get('vx') + slope / 256),
            when(all_(abs_(slope) > 7, ~(abs_(speed) > 12)), [put('vx', speed)]),
            *_deck_wall(28, direction),
            when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
                when(get('subtype').eq(PATH_PUSH) & (direction > 0), _path_impact(c),
                     else_=[put('state', PARKED)]),
                put('vx', 0), put('vy', 0),
            ]),
        ], else_=[
            put('state', FALLING), speed.set(floor((slope % 256) / 16) % 4),
            put('vy', 0 - floor(abs_(get('vx')) * (128 * (speed % 2) + 256 * speed.eq(2))) / 256),
        ]),
    ]


def _path_fall():
    direction = 1 - 2 * (get('vx') < 0)
    return [
        when(~(get('vy') < -12 + AIR_GRAVITY), [put('vy', get('vy') - AIR_GRAVITY)]),
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        *_deck_floor(18, 0, path=True),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
            put('vx', get('vy') * (2 * (V.s3k_sensor_angle > 0) - 1)),
            put('state', SLIDING),
        ], else_=[when(~get('vx').eq(0), [
            *_deck_wall(32, direction),
            when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
                put('x', get('x') + direction * V.s3k_sensor_distance), put('vx', 0),
            ]),
        ])]),
    ]


def _move_path(c):
    state = get('state')
    return [
        when(state.eq(WAITING), _path_trigger(c), else_=[
            when(state.eq(STARTING), [
                put('x', get('home_x') + V.stage_ticks % 2),
                put('timer', get('timer') - 1),
                when(get('timer').eq(0), [put('x', get('home_x')), put('state', FALLING)]),
            ], else_=[
                when(state.eq(SLIDING), [call('icz_slide_the_deck')],
                     else_=[when(state.eq(FALLING), [call('icz_drop_the_deck')])]),
            ]),
        ]),
    ]


def _start_swing(c):
    deck = V.obj_i + 1

    def start(player, already_standing):
        speed = player.vx
        turn = V.icz_swing_speed
        return [
            turn.set(floor(abs_(speed) * 128)), when(already_standing, [turn.set(floor(turn / 2))]),
            when(turn > 1024, [turn.set(1024)]),
            put('vx', turn), put('timer', 0), put('state', SWINGING),
            player.vx.set(turn * get('flip') / 128), player.ground_speed.set(player.vx),
        ]

    def approaching(player):
        return player.obj_standing.eq(deck) & ~(player.vx * get('flip') < 2)

    # while idle the timer holds the previous tick's rider bits, until starting the arc clears it
    riders = V.obj_standing.eq(deck)
    previous = get('timer')
    if characters_live(c['view']):
        partner = V.s3k_sidekick.eq(1)
        riders = riders + 2 * (partner & P2.obj_standing.eq(deck))
        idle = when(partner & approaching(P2), start(P2, previous > 1), else_=[put('timer', riders)])
    else:
        idle = put('timer', riders * 1)
    return when(approaching(V), start(V, (previous % 2).eq(1)), else_=[idle])


def _swing_arc():
    angle = V.icz_swing_angle
    speed = get('vx')
    near_top = ~(get('timer') < SWING_RELEASE_ANGLE)
    release = all_(get('subtype') > 0, near_top, ~(speed < 512) | (speed < 0))
    return [
        put('vx', get('vx') - SWING_ACCELERATION), put('timer', get('timer') + get('vx')),
        when(get('timer') < 0, [
            put('state', WAITING), put('timer', 0), put('x', get('home_x')), put('y', get('home_y')),
        ], else_=[
            when(release, [
                put('state', RELEASED), put('vx', 4 * get('flip')), put('vy', 6),
            ], else_=[
                when(get('timer') < SWING_DRAW_LIMIT, [
                    angle.set(floor(get('timer') / 256) * (360 / 256)),
                    put('x', get('home_x') + rides.RADIUS * math('sin', angle) * get('flip')),
                    put('y', get('home_y') + rides.RADIUS * (1 - math('cos', angle))),
                ]),
            ]),
        ]),
    ]


def _released_swing():
    return [
        when(get('state').eq(RELEASED), [
            put('x', get('x') + get('vx')),
            put('y', get('y') + get('vy')), put('vy', get('vy') - AIR_GRAVITY),
            when(~(get('vy') > 0), [
                *_deck_floor(16, 0),
                when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
                    put('y', get('y') - V.s3k_sensor_distance),
                    when(~(get('vy') > -1), [put('vy', floor(get('vy') * -64) / 256)], else_=[
                        put('vy', 0), put('state', COASTING),
                    ]),
                ]),
            ]),
        ], else_=[when(abs_(get('vx')) > 0, [
            put('vx', get('vx') - get('flip') / 16), put('x', get('x') + get('vx')),
        ])]),
    ]


def _swing(c):
    state = get('state')
    return [
        when(state.eq(WAITING), [_start_swing(c)], else_=[
            when(state.eq(SWINGING), _swing_arc(), else_=[call('icz_coast_the_swing')]),
        ]),
    ]


def _procedures(c):
    return [
        procedure('icz_swing_the_platform', _swing(c), label='swing the ice deck',
                  comment='A rider moving into the swing starts the arc. The mirrored deck needs the opposite approach.')
        if c['live']('swinging-platform') else [],
        procedure('icz_coast_the_swing', _released_swing(), label='move the released ice deck',
                  comment='The release variant breaks away near the top of the arc, then bounces and slides.')
        if c['live']('swinging-platform') else [],
        procedure('icz_move_the_path', _move_path(c), label='start or move the path deck',
                  comment='The first Act 1 deck shakes under the lead rider. The second starts after a sustained push.')
        if c['live']('path-platform') else [],
        procedure('icz_slide_the_deck', _path_slide(c), label='follow the slope with the deck')
        if c['live']('path-platform') else [],
        procedure('icz_drop_the_deck', _path_fall(), label='drop the path deck onto the slope')
        if c['live']('path-platform') else [],
        procedure('icz_sink_the_float', _weighted_float(c), label='sink or raise the float',
                  comment='Either rider weighs down the deck. After dismount the upward speed builds until home.')
        if c['live']('path-platform') else [],
        *switch_machinery.procedures(c),
        procedure('icz_step_onto_bridge', _bridge_step(), label='step onto the ice bridge',
                  comment='Snow meets the end planks within 4 pixels. Step on from either bank, '
                          'then follow the smaller bends between nearby planks.')
        if c['live'](PLANK) else [],
        procedure('icz_bend_the_bridge', _bridge_plank(c),
              label='bend the ice bridge',
              comment='Each plank carries its own rider. Nearby planks bend with the load while the anchors support the ends.') if c['live'](PLANK) else [],
    ]


def _motion(c, _):
    on = c['onKind']
    return [
        on('path-platform', [when(get('subtype').eq(PATH_FLOAT), [call('icz_sink_the_float')],
                                  else_=[call('icz_move_the_path')])]),
        on(rides.BODY, [call('icz_swing_the_platform')]),
        on(rides.DECK, rides.swing_contact()),
        on(rides.TIP, rides.swing_contact(tip=True)),
        on(rides.CHAIN, rides.swing_chain(RELEASED)),
        on(rides.START_CHILD, rides.path_start_child()),
        on(rides.IMPACT, rides.path_impact(IMPACT)),
        *switch_machinery.motion(c),
        on(PLANK, [call('icz_bend_the_bridge')]),
    ]


def _home_resets(c):
    return [
        *switch_machinery.home_resets(c),
        when(c['rowIs'](rides.PATH), [put('is_platform', 1), put('visible', 1)]),
        when(c['rowIs'](rides.CHAIN, rides.START_CHILD), [put('visible', 1)]),
        when(c['rowIs'](rides.IMPACT), [put('visible', 0)]),
        when(c['rowIs']('spring') & c['rowIs'](rides.PATH, index=get('parent')), [
            put('active', 0), put('visible', 0),
        ]),
    ]


def _declarations(_):
    return [*switch_machinery.declarations(_), scalar('icz_swing_angle'), scalar('icz_swing_speed'),
            scalar('icz_path_speed'), scalar('icz_path_impact_row'), scalar('icz_bridge_load'),
            scalar('icz_plank_offset'), scalar('icz_plank_rise')]


family = {
    'kinds': {
        4: 'collapse-platform', 15: 'collapse-bridge', 51: 'button', 108: 'tension-bridge',
        175: 'crushing-column', 176: 'path-platform', 180: 'swinging-platform', 186: 'tension-platform',
    },
    'invisible': [BRIDGE],
    'motionKinds': [kind for kind in PLATFORMS if kind != BRIDGE]
    + [PLANK, rides.DECK, rides.TIP, rides.CHAIN, rides.START_CHILD, rides.IMPACT, *switch_machinery.MOTION_KINDS],
    'platformKinds': [*switch_machinery.COLLAPSING, 'tension-platform', PLANK],
    'solidKinds': ['crushing-column', 'button', rides.PATH, rides.DECK, rides.TIP],
    'travel': {rides.PATH: 1800, rides.BODY: 384, 'collapse-bridge': 1, 'collapse-platform': 1},
    'initRow': _init_row,
    'childRows': _bridge_rows,
    'declarationsAfterSprings': _declarations,
    'proceduresAfterContacts': _procedures,
    'machineryMotion': _motion,
    'homeResets': _home_resets,
    'retained': switch_machinery.retained,
    'platformContactHead': _platform_head,
    'resetTail': switch_machinery.reset_switches,
    'respawnTail': switch_machinery.reset_switches,
}
