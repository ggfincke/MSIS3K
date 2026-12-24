# zones/icecap/objects/switch_machinery.py
# run icecap's floor switches, collapsing surfaces, crushers and tension lifts

from engine.core.tables import read_table
from engine.core.blocks import L, V, broadcast, call, floor, list_, math, procedure, replace, scalar, when
from engine.player.characters import CHAR, P2, characters_live
from engine.objects.rows import abs_, all_, get, on_screen, put
from engine.objects.runtime import over_top, reaches_top
from zones.icecap.objects.terrain import object_sensor

SWITCHES = 'icz_pressure_switches'
BUTTON = 'button'
LEDGE = 'collapse-platform'
BRIDGE = 'collapse-bridge'
COLUMN = 'crushing-column'
EXTENSION = 'crushing-column-extension'
LIFT = 'tension-platform'
SUPPORT = 'tension-platform-support'
LEDGE_FRAGMENT = 'collapse-platform-fragment'
BRIDGE_FRAGMENT = 'collapse-bridge-fragment'
COLLAPSING = (LEDGE, BRIDGE)
FRAGMENTS = (LEDGE_FRAGMENT, BRIDGE_FRAGMENT)
BOXES = {BUTTON: (19, 5), LEDGE: (40, 48), BRIDGE: (72, 16), COLUMN: (35, 112), LIFT: (27, 11)}
MOTION_KINDS = [*BOXES, *FRAGMENTS]
COLUMN_WAIT, COLUMN_TRAVEL, COLUMN_IMPACT, COLUMN_RETURN, COLUMN_RELEASE = range(5)
ARMED, CRUMBLING = 1, 2
FRAGMENT_GRAVITY = 56 / 256
LIFT_ACCELERATION = 0.5
LIFT_COMPRESSION = 5
LIFT_LAUNCH = 15
# the lower cave lift has the higher deck to reach; the loop entrance's clears the bridge while steering under the spikes
LIFT_LAUNCH_BY_POSITION = dict(zip(
    read_table('zones/icecap/assets/tables/objects-switch_machinery.json', 'TUNED_LIFTS', tuple, 2), (17, 14), strict=True))

# source byte_20CD4 and byte_20E19 / byte_20E45, indexed in mapping piece order
LEDGE_DELAYS = read_table('zones/icecap/assets/tables/objects-switch_machinery.json', 'LEDGE_DELAYS', tuple, 32)
BRIDGE_DELAYS = read_table('zones/icecap/assets/tables/objects-switch_machinery.json', 'BRIDGE_DELAYS', tuple, 44)
REVERSED_DELAYS = read_table('zones/icecap/assets/tables/objects-switch_machinery.json', 'REVERSED_DELAYS', tuple, 44)


def _riding(player):
    return player.obj_standing.eq(V.obj_i) & player.grounded


def _riders(c):
    second = (V.s3k_sidekick.eq(1) & _riding(P2)) if characters_live(c['view']) else None
    return _riding(V), second


def _occupied(c):
    first, second = _riders(c)
    return first if second is None else first | second


def init_row(row, placement, act, **_):
    kind = row['kind']
    if kind not in BOXES:
        return
    row['width'], row['top'] = BOXES[kind]
    subtype = placement['subtype']
    if kind == BUTTON:
        row.update(range=subtype % 16, y=row['y'] - 4, origin_y=row['y'] - 4)
    elif kind == COLUMN:
        row.update(frame=int(subtype < 3))
    elif kind == LIFT:
        row['range'] = LIFT_LAUNCH_BY_POSITION.get((placement['x'], placement['y']), LIFT_LAUNCH)
    elif kind == BRIDGE:
        row['range'] = 8 + 16 * (subtype & 15) if subtype < 128 else 8
    else:
        row['range'] = 7


def child_rows(row, placement, act, *, rows, **_):
    parent = len(rows)
    children = []
    kind = row['kind']
    if kind == COLUMN and placement['subtype'] < 3:
        children.append((EXTENSION, 0, -176, 0, 0, 0, row['flip']))
    elif kind == LIFT:
        supports = read_table('zones/icecap/assets/tables/objects-switch_machinery.json', 'SUPPORT_X', tuple, 3)
        for side in (-1, 1):
            children.extend((SUPPORT, side * offset, 0, segment, 0, 0, -side)
                            for segment, offset in enumerate(supports))
    elif kind == LEDGE:
        children.extend((LEDGE_FRAGMENT, 0, 0, frame, delay, delay, row['flip'])
                        for frame, delay in enumerate(LEDGE_DELAYS))
    elif kind == BRIDGE:
        children.extend((BRIDGE_FRAGMENT, 0, 0, frame, delay, REVERSED_DELAYS[frame], row['flip'])
                        for frame, delay in enumerate(BRIDGE_DELAYS))
    for child, offset_x, offset_y, index, delay, reverse_delay, flip in children:
        x, y = row['x'] + offset_x, row['y'] + offset_y
        rows.append({**row, 'kind': child, 'parent': parent, 'source': -1, 'subtype': index,
                     'x': x, 'origin_x': x, 'y': y, 'origin_y': y, 'width': 0, 'top': 0,
                     'range': delay, 'state': reverse_delay, 'frame': index if child in FRAGMENTS else 0, 'flip': flip,
                     'visible': int(child not in FRAGMENTS)})


def _button(c):
    slot, frame = get('range'), get('frame')
    return when(on_screen(c, 16, 8), [
        when(_occupied(c), [
            when(L[SWITCHES][slot].eq(0), [broadcast('sfx_switch')]),
            replace(SWITCHES, slot, 1), put('frame', 1),
        ], else_=[
            # a second switch can share this slot in a distant part of act 2
            when(frame.eq(1), [replace(SWITCHES, slot, 0)]), put('frame', 0),
        ]),
    ], else_=[when(frame.eq(1), [replace(SWITCHES, slot, 0), put('frame', 0)])])


def _crusher_player_side():
    return (V.player_x - get('x')) * get('flip')


def _start_column(c):
    subtype, timer = get('subtype'), get('timer')
    start = put('state', COLUMN_TRAVEL)
    side = _crusher_player_side()
    return [
        when(subtype.eq(1), [when(_occupied(c), [start])]),
        when(subtype.eq(3), [when(side > 39, [start])]),
        when(subtype.eq(2) | subtype.eq(4), [
            put('timer', timer + 1),
            when(timer > 31 + 64 * get('vx'), [start]),
        ]),
    ]


def _column_travel():
    subtype, speed = get('subtype'), get('vy')
    upward = subtype < 3
    direction = V.icz_column_direction
    return [
        direction.set(1 - 2 * upward),
        when(~upward, [put('vy', -8)], else_=[
            when(abs_(speed) < 4 - 0.125 * upward, [put('vy', speed - direction / 8)]),
        ]),
        put('y', get('y') + speed),
        V.s3k_sensor_x.set(get('x')), V.s3k_sensor_y.set(get('y') - 112 * direction),
        V.s3k_sensor_direction.set(2 * upward), V.s3k_sensor_mask.set(1 + upward),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
            put('y', get('y') - direction * V.s3k_sensor_distance),
            put('state', COLUMN_IMPACT), put('timer', 0), broadcast('sfx_mecha_land'),
        ]),
    ]


def _return_column():
    direction = 1 - 2 * (get('subtype') < 3)
    return [
        put('y', get('y') + direction),
        when((get('y') - get('home_y')) * direction > -1, [
            put('y', get('home_y')), put('state', COLUMN_WAIT), put('timer', 0), put('vx', 1),
        ]),
    ]


def _column(c):
    state, subtype, timer = get('state'), get('subtype'), get('timer')
    gate = [when(~V.s3k_char.eq(CHAR['knuckles']), [put('active', 0)])] if characters_live(c['view']) else [
        put('active', 0),
    ]
    return [when(subtype.eq(5), gate, else_=[
        when(state.eq(COLUMN_WAIT), _start_column(c), else_=[
            when(state.eq(COLUMN_TRAVEL), [call('icz_travel_column')], else_=[
                when(state.eq(COLUMN_IMPACT), [
                    put('timer', timer + 1),
                    when(timer > 31, [put('state', COLUMN_RETURN + subtype.eq(3))]),
                ], else_=[
                    when(state.eq(COLUMN_RELEASE), [
                        when(~(_crusher_player_side() > 0), [put('state', COLUMN_RETURN)]),
                    ], else_=_return_column()),
                ]),
            ]),
        ]),
        when(subtype < 3, [put('y', get('y') - 176, V.obj_i + 1)]),
    ])]


def _start_crumble(c, kind):
    actions = [put('timer', 0), put('state', CRUMBLING), put('visible', 0), broadcast('sfx_collapse')]
    if kind == BRIDGE:
        first, second = _riders(c)
        reverse = first & (V.player_x < get('x'))
        if second is not None:
            reverse = reverse | (~first & second & (P2.player_x < get('x')))
        actions.append(put('vx', 1 * reverse))
    return actions


def _bridge_floor_lost(row, x):
    reverse = get('vx', row)
    column = floor((80 + (x - get('x', row)) * get('flip', row) * (1 - 2 * reverse)) / 16)
    delay = 40 - 4 * column
    reverse_delay = 40 - 4 * (10 - column) * (column > 0)
    return get('timer', row) > delay + reverse * (reverse_delay - delay) - 1


def _release_platform(c, kind):
    age = get('timer')
    finished = age > (39 if kind == BRIDGE else 47)
    actions = [when(finished, [put('is_platform', 0)])]

    def release(player, standing):
        lost = _bridge_floor_lost(V.obj_i, player.player_x) if kind == BRIDGE else finished
        return when(standing & lost, [player.obj_standing.set(0), player.grounded.set(0)])

    first, second = _riders(c)
    actions.append(release(V, first))
    if second is not None:
        actions.append(release(P2, second))
    return actions


def _collapse(c, kind):
    state, timer, subtype = get('state'), get('timer'), get('subtype')
    triggered = _occupied(c)
    if kind == BRIDGE:
        triggered = ((subtype < 128) & triggered) | (~(subtype < 128) & (L[SWITCHES][subtype % 16] > 0))
    return [
        when(state.eq(CRUMBLING), [put('timer', timer + 1), *_release_platform(c, kind)], else_=[
            when(state.eq(ARMED), [
                when(timer.eq(0), _start_crumble(c, kind), else_=[put('timer', timer - 1)]),
            ], else_=[when(triggered, [put('state', ARMED), put('timer', get('range'))])]),
        ]),
    ]


def _fragment_motion():
    parent = get('parent')
    age = get('timer', parent)
    reversed_bridge = get('kind').eq(BRIDGE_FRAGMENT) & get('vx', parent).eq(1)
    delay = V.icz_fragment_delay
    return when(get('state', parent).eq(CRUMBLING), [
        delay.set(get('range')),
        when(reversed_bridge, [
            delay.set(get('state')), put('frame', get('subtype') + 44), put('flip', 0 - get('home_flip')),
        ]),
        when(age < delay + 65, [
            put('visible', 1),
            when(~(age < delay), [
                put('y', get('y') + get('vy')), put('vy', get('vy') - FRAGMENT_GRAVITY),
            ]),
        ], else_=[put('visible', 0)]),
    ])


def _lift_supports():
    home_y, y = get('home_y'), get('y')
    half_y = home_y - floor((home_y - y) / 2)
    return [
        put('y', segment_y, V.obj_i + offset)
        for offset, segment_y in ((2, half_y), (3, floor(y)), (5, half_y), (6, floor(y)))
    ]


def _lift_launch(c):
    speed = V.icz_lift_speed
    first, second = _riders(c)
    launch = [
        V.obj_standing.set(0), V.grounded.set(0), V.s3k_ground_attached.set(0),
        V.vy.set(speed / V.environment_speed),
        when(V.vy < get('range'), [V.vy.set(get('range'))]),
        V.s3k_jumping.set(0), V.jump_cut_possible.set(0), V.player_pose.set('spring'),
    ]
    return [
        when(first, launch),
        when(second, [call('s3k_p2_enter'), *launch, call('s3k_p2_leave')]) if second is not None else [],
        put('timer', 0),
    ]


def _lift_oscillate(c):
    distance, acceleration, speed = V.icz_lift_distance, V.icz_lift_acceleration, V.icz_lift_speed
    above = distance > 0
    return [
        distance.set(math('ceiling', get('y')) - get('home_y') + 8 * (get('timer') % 2 + floor(get('timer') / 2))),
        acceleration.set(LIFT_ACCELERATION * (1 - 2 * above)),
        speed.set(get('vy')),
        when(~above.eq(get('vx')), [
            speed.change(2 * acceleration),
            when(~(speed < 4), _lift_launch(c)),
            when((abs_(speed) < 0.50390625) & (abs_(distance) < 2), [put('state', 0)]),
        ]),
        put('vx', 1 * above),
        speed.change(acceleration),
        when(speed > 9, [speed.set(9)]), when(speed < -9, [speed.set(-9)]), put('vy', speed),
        put('y', get('y') + get('vy')),
        when(~(abs_(distance) < 80), [put('vy', 1)]),
    ]


def _lift_rider_change(player, standing, bit, incoming):
    old = (floor(get('timer') / bit) % 2).eq(1)
    speed = V.icz_lift_speed
    return when(~old.eq(standing), [
        when(~standing & (player.vy > 0), [
            speed.set(0 - player.vy * V.environment_speed),
            player.vy.change(get('vy') / V.environment_speed),
        ], else_=[speed.set(incoming)]),
        speed.change(get('vy')),
        put('vy', speed + floor((0 - speed) * 64) / 256),
        # a light landing still needs enough compression to trigger the rebound
        when(standing & (get('vy') > -LIFT_COMPRESSION), [put('vy', -LIFT_COMPRESSION)]),
        put('state', 1), put('vx', 0),
    ])


def _lift(c):
    first, second = _riders(c)
    return [
        when(get('state').eq(1), [call('icz_oscillate_lift')]),
        _lift_rider_change(V, first, 1, get('contact_face')),
        _lift_rider_change(P2, second, 2, get('contact_tick')) if second is not None else [],
        put('timer', 1 * first + (2 * second if second is not None else 0)),
        put('contact_face', 0), put('contact_tick', 0), *_lift_supports(),
    ]


def _ledge_top(row):
    offset = (V.player_x - get('x', row)) * get('flip', row) + 48
    # byte_20EDE samples every two pixels, tapering more steeply at the edge
    sample = floor(offset / 2)
    return when((sample > -1) & (sample < 48), [
        V.obj_platform_top.change(0 - floor(sample / 12) - (sample > 44) * (sample - 44)),
    ])


def platform_contact_head(c):
    row, top = V.obj_platform_row, V.obj_platform_top
    approaching = all_(
        ~V.obj_standing.eq(row), over_top(get('x', row), get('width', row) + 8),
        ~(V.vy > get('dy', row)) | ~(V.vy > 0),
        reaches_top(row, top, characters_live(c['view'])), V.player_y - V.collision_radius < top + 3,
    )
    incoming = V.vy * V.environment_speed
    record = put('contact_face', incoming, row)
    if characters_live(c['view']):
        record = when(V.s3k_p2_pass.eq(1), [put('contact_tick', incoming, row)], else_=[record])
    return [
        when(c['rowIs'](LEDGE, index=row), _ledge_top(row)),
        when(c['rowIs'](BRIDGE, index=row) & get('state', row).eq(CRUMBLING)
             & _bridge_floor_lost(row, V.player_x), [top.set(-100000)]),
        when(c['rowIs'](LIFT, index=row) & approaching, [record]) if c['live'](LIFT) else [],
    ]


def procedures(c):
    blocks = [
        (COLUMN, 'icz_move_the_ice_column', _column(c), 'move the ice column'),
        (COLUMN, 'icz_travel_column', _column_travel(), 'move the column to a terrain stop'),
        (LIFT, 'icz_move_the_lift', _lift(c), 'update the tension lift'),
        (LIFT, 'icz_oscillate_lift', _lift_oscillate(c), 'rebound across the lift balance point'),
        (LEDGE, 'icz_crumble_ledge', _collapse(c, LEDGE), 'crumble the ice ledge under a rider'),
        (BRIDGE, 'icz_crumble_bridge', _collapse(c, BRIDGE), 'crumble the bridge after its switch'),
    ]
    return [procedure(id, body, label=label) for kind, id, body, label in blocks if c['live'](kind)] + [
        procedure('icz_fall_ice_fragment', [_fragment_motion()], label='drop the next ice fragment')
        if any(c['live'](kind) for kind in FRAGMENTS) else [],
    ]


def motion(c):
    on = c['onKind']
    return [
        on(BUTTON, [_button(c)]), on(LEDGE, [call('icz_crumble_ledge')]), on(BRIDGE, [call('icz_crumble_bridge')]),
        on(COLUMN, [call('icz_move_the_ice_column')]),
        on(LIFT, [call('icz_move_the_lift')]),
        *(on(kind, [call('icz_fall_ice_fragment')]) for kind in FRAGMENTS),
    ]


def retained(row, _rows):
    # a switched bridge clears its original respawn pointer as soon as it arms
    return row['kind'] in (BRIDGE, BRIDGE_FRAGMENT)


def home_resets(c):
    return [
        when(c['rowIs'](*COLLAPSING), [put('visible', 1), put('is_platform', 1)]),
        when(c['rowIs'](*FRAGMENTS), [put('visible', 0)]),
        when(c['rowIs'](LIFT), [put('contact_tick', 0)]),
    ]


def reset_switches(_):
    return [replace(SWITCHES, slot, 0) for slot in range(1, 5)]


def declarations(_):
    return [list_(SWITCHES, [0] * 4), scalar('icz_column_direction'), scalar('icz_lift_distance'),
            scalar('icz_lift_acceleration'), scalar('icz_lift_speed'), scalar('icz_fragment_delay')]
