# zones/launch-base/objects/badniks.py
# sound the alarms, steer the slotted flybots and move orbinaut's orbiting spikes

from engine.core.tables import read_table
from engine.player import assist
from engine.core.blocks import L, V, broadcast, call, declare, floor, list_, procedure, repeat, when
from engine.player.characters import characters_live
from engine.objects.rows import abs_, all_, damage, get, hit_request, put, touch
from zones.launch_base.world.sine import read_sine

ALARM = 'lbz-alarm'
PLACEMENT = 'flybot-perch'
FLYBOT = 'flybot767'
FLYBOT_SLOTS = 3
CHASE, WIND_UP, DIVE, CLIMB, RECOVER = range(1, 6)
NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {'sfx_alarm': 'lbz-alarm-sound'}


def pool_rows(_c):
    # ObjSlot_Flybot767 reserves three dynamic art slots shared by all flies in the act
    return [{'kind': FLYBOT, 'active': 0, 'visible': 1, 'enemy': 1, 'width': 12, 'top': 12,
             'x': 0, 'y': 0, 'source': -2} for _ in range(FLYBOT_SLOTS)]


def _source_player_y():
    # the engine's standing player centre is eight pixels below the native centre at the same feet
    return V.player_y + 8


def _native_view(x, y):
    # Obj_WaitOffscreen uses a 32 px margin around the original 320 by 224 camera
    dx = floor(x) - floor(V.camera_native_x)
    dy = floor(0 - y) - floor(0 - V.camera_native_y)
    return all_(~(dx < -192), dx < 192, ~(dy < -144), dy < 144)


def _outside_load_range(x):
    back = floor((V.camera_native_x - 160 - 128) / 128)
    distance = floor(x / 128) - back
    return (distance < 0) | (distance > 5)


def _declare(c):
    sine = read_sine(exact=True)
    return [*(declare(name) for name in ('lbz_alarm_lights', 'lbz_alarm_clock', 'lbz_wait_index', 'lbz_flybot_slot',
                                         'lbz_spawn_x', 'lbz_spawn_y', 'lbz_flybot_origin', 'lbz_flybot_phase')),
            list_('lbz_wait_x', []), list_('lbz_wait_y', []),
            list_('lbz_orb_offset', [v / 16 for v in sine[:256:8]])]


def _reset(_c):
    return [V.lbz_alarm_lights.set(0), V.lbz_alarm_clock.set(-1), L.lbz_wait_x.clear(), L.lbz_wait_y.clear()]


def _respawn(c):
    resets = _reset(c)
    for n, row in enumerate(c['rows'], 1):
        if row['kind'] == ALARM:
            resets.extend([put('timer', 0, n), put('state', 0, n)])
        if row['kind'] == FLYBOT:
            origin = get('range', n)
            resets.append(when(get('active', n).eq(1), [
                when(origin > 0, [put('state', 0, origin)]), put('active', 0, n),
            ]))
        if row['kind'] == PLACEMENT:
            resets.append(when(get('state', n).eq(2), [put('state', 0, n)]))
    return resets


def _queue_alarm_flybot():
    side = 1 - 2 * (floor(get('subtype') / 2) % 2)
    return [L.lbz_wait_x.append(floor(V.player_x) + 192 * side),
            L.lbz_wait_y.append(0 - floor(0 - _source_player_y()) + 96)]


def _alarm_step():
    timer = get('timer')
    delayed = (get('subtype') % 2).eq(1)
    return when(timer > 0, [
        put('timer', timer - 1),
        when(timer.eq(0), [V.lbz_alarm_lights.set(0)], else_=[
            when(delayed & timer.eq(0x41), _queue_alarm_flybot()),
            when((timer % 32).eq(0), [broadcast('sfx_alarm')]),
        ]),
    ], else_=[when(get('state').eq(1), [
        put('state', 0), put('timer', 0x81), V.lbz_alarm_lights.set(1),
        when(~delayed, _queue_alarm_flybot()),
    ])])


def _admit(c):
    slot = V.lbz_flybot_slot
    rows = [n for n, row in enumerate(c['rows'], 1) if row['kind'] == FLYBOT]
    if len(rows) != FLYBOT_SLOTS:
        raise ValueError('Launch Base needs three Flybot pool rows from pool_rows')
    # the first free art slot wins; a full bank discards this admission without evicting a flyer
    return [
        slot.set(0),
        *[when(slot.eq(0) & get('active', n).eq(0), [slot.set(n)]) for n in rows],
        when(slot > 0, [
            put('x', V.lbz_spawn_x, slot), put('y', V.lbz_spawn_y, slot), put('range', V.lbz_flybot_origin, slot),
            *[put(field, 0, slot) for field in ('vx', 'vy', 'frame', 'timer', 'cooldown', 'subtype', 'dx', 'dy')],
            put('flip', 1, slot), put('state', CHASE, slot), put('active', 1, slot),
        ]),
    ]


def _waiting_flies(c):
    if not c['has'](1):
        return []
    index = V.lbz_wait_index
    x, y = L.lbz_wait_x[index], L.lbz_wait_y[index]
    remove = [L.lbz_wait_x.remove(index), L.lbz_wait_y.remove(index)]
    return when(V.s3k_act.eq(1) & (L.lbz_wait_x.length > 0), [
        index.set(1), repeat(L.lbz_wait_x.length, [
            when(_native_view(x, y), [
                V.lbz_spawn_x.set(x), V.lbz_spawn_y.set(y), V.lbz_flybot_origin.set(0), call('lbz_admit_flybot'),
                *remove,
            ], else_=[when(_outside_load_range(x), remove, else_=[index.change(1)])]),
        ]),
    ])


def _placement_step():
    return [when(get('state').eq(2) & _outside_load_range(get('x')), [put('state', 0)]),
            when(get('state').eq(0) & _native_view(get('x'), get('y')), [
        put('state', 1), V.lbz_spawn_x.set(get('x')), V.lbz_spawn_y.set(get('y')),
        V.lbz_flybot_origin.set(V.obj_i), call('lbz_admit_flybot'),
    ])]


def _remove_flybot():
    # Sprite_CheckDeleteTouchSlotted clears a placed fly's respawn bit only on a range exit
    origin = get('range')
    return [when(origin > 0, [put('state', 2, origin),
                               when(_outside_load_range(get('x', origin)), [put('state', 0, origin)])]),
            put('active', 0)]


def _move():
    return [put('x', get('x') + get('vx')), put('y', get('y') + get('vy'))]


def _seek():
    # Chase_ObjectXOnly and Chase_ObjectYOnly add 1/16 px per tick while the result fits their limit
    right = ~(floor(V.player_x) < floor(get('x')))
    down = ~(floor(0 - _source_player_y()) - 64 < floor(0 - get('y')))
    vx = get('vx') + (2 * right - 1) / 16
    vy = get('vy') + (1 - 2 * down) / 16
    return [when(~(abs_(vx) > 2), [put('vx', vx)]), when(~(abs_(vy) > 1), [put('vy', vy)]), *_move()]


def _flight_frame():
    # Animate_Raw advances before reading. The first flight tick shows frame one
    return [put('frame', (1 + floor(get('subtype') / 5)) % 10),
            put('subtype', (get('subtype') + 1) % 50),
            put('flip', 2 * (get('vx') < 0) - 1)]


def _chase():
    dx = abs_(floor(get('x')) - floor(V.player_x))
    below = floor(0 - _source_player_y()) > floor(0 - get('y'))
    return [*_seek(), when((dx < 96) & below, [
        put('state', WIND_UP), put('vy', 0), put('origin_y', 0 - floor(0 - get('y'))), put('timer', 0),
    ], else_=_flight_frame())]


def _wind_up():
    timer = get('timer')
    right = floor(V.player_x) > floor(get('x'))
    return [*_move(), when(timer < 18, [
        put('frame', 10 + floor(timer / 3)), put('timer', timer + 1),
    ], else_=[
        put('state', DIVE), put('flip', 1 - 2 * right), put('vx', 4 * right - 2), put('vy', -2), put('timer', 0),
    ])]


def _past_target(c):
    target_y = V.player_y
    if characters_live(c['view']):
        # Find_SonicTails selects by integer horizontal distance and gives player one the tie
        x = floor(get('x'))
        partner = V.s3k_sidekick.eq(assist.CPU) | V.s3k_sidekick.eq(assist.CARRY)
        partner_nearer = abs_(floor(V.s3k_p2_player_x) - x) < abs_(floor(V.player_x) - x)
        target_y = V.player_y + (V.s3k_p2_player_y - V.player_y) * (partner & partner_nearer)
    return ~(floor(0 - target_y - 8) > floor(0 - get('y')))


def _dive(c):
    timer = get('timer')
    # byte_8CB3F: its first frame, then the last tick before each later one
    dive, second, third, fourth = read_table('zones/launch-base/assets/tables/objects-badniks.json', 'DIVE_STEPS', tuple, 4)
    return [*_move(), put('timer', timer + 1), when((timer > 32) & _past_target(c), [
        put('state', CLIMB), put('vy', 2), put('timer', 0),
    ], else_=[put('frame', dive + (timer > second) + (timer > third) + (timer > fourth))])]


def _climb():
    return [*_move(), when(floor(0 - get('y')) < 0 - get('origin_y'), [
        put('state', RECOVER), put('vx', 0), put('vy', 0), put('timer', 32), put('subtype', 0),
    ], else_=[put('frame', 10 + 10 * (get('timer') > 3)), put('timer', get('timer') + 1)])]


def _recover():
    return [*_seek(), *_flight_frame(), put('timer', get('timer') - 1),
            when(get('timer').eq(0), [put('state', CHASE)])]


def _fly(c):
    phase = V.lbz_flybot_phase
    return [phase.set(get('state')), when(phase.eq(CHASE), _chase()), when(phase.eq(WIND_UP), _wind_up()),
            when(phase.eq(DIVE), _dive(c)), when(phase.eq(CLIMB), _climb()), when(phase.eq(RECOVER), _recover()),
            when(_outside_load_range(get('x')), _remove_flybot())]


def _init_row(row, placement, act, **_):
    if row['kind'] == 'orbinaut':
        row.update(width=8, top=8, visible=0)


def _children(row, placement, act, *, rows, **_):
    if row['kind'] != 'orbinaut':
        return
    parent = len(rows)
    for quarter in range(4):
        rows.append({**row, 'parent': parent, 'subtype': quarter, 'frame': 1, 'enemy': 0, 'flip': 1})


def _orb_motion():
    moving = V.grounded & (~V.vx.eq(0) | ~V.vy.eq(0))
    right = floor(V.player_x) > floor(get('x'))
    parent = get('parent')
    phase = get('timer', parent) + 8 * get('subtype')
    return when(parent.eq(0), [
        when(get('state').eq(0), [when(_native_view(get('x'), get('y')), [
            put('state', 1), put('visible', 1), put('is_target', 1),
        ])], else_=[
            put('flip', 1 - 2 * right),
            when(moving, [put('x', get('x') - get('flip') / 2),
                          put('timer', (get('timer') + get('flip')) % 32)]),
        ]),
    ], else_=[when(get('active', parent).eq(1), [
        put('visible', get('visible', parent)),
        put('x', get('x', parent) + L.lbz_orb_offset[phase % 32 + 1]),
        put('y', get('y', parent) - L.lbz_orb_offset[(phase + 8) % 32 + 1]),
    ], else_=[put('active', 0), put('visible', 0)])])


def _orb_contact(c):
    parent = get('parent')
    return when(get('visible').eq(1), [when(parent.eq(0), [
        when(touch(8, 8) | hit_request(), [when(c['attacking'](), [call('s3k_object_defeat')], else_=damage())]),
    ], else_=[when(get('active', parent).eq(1) & touch(8, 8), damage())])])


def _row_each(c):
    return [c['onKind']('orbinaut', [call('lbz_move_orbinaut')]), c['onKind'](PLACEMENT, _placement_step()),
            c['onKind'](FLYBOT, [call('lbz_fly')])]


def _after_window(c):
    # an armed alarm keeps counting after the camera passes it (loc_294D6 bypasses the range check)
    alarms = [when((get('timer', n) > 0) | get('state', n).eq(1),
                   [V.obj_i.set(n), call('lbz_check_alarm')])
              for n, row in enumerate(c['rows'], 1) if row['kind'] == ALARM]
    # the four light frames last three ticks each. when idle, the first frame holds its remaining duration
    clock = V.lbz_alarm_clock
    lights = when(V.lbz_alarm_lights.eq(1), [clock.set((clock + 1) % 12)],
                  else_=[when((clock < 0) | (clock > 2), [clock.set(0)])])
    return [when(V.s3k_act.eq(1), [*alarms, lights]), _waiting_flies(c)]


def _procedures(c):
    return [
        procedure('lbz_move_orbinaut', [_orb_motion()], label='turn orbiting spikes',
                  comment='The body and its four spikes move only while the lead player moves on the ground.'),
        procedure('lbz_check_alarm', [_alarm_step()], label='check alarm',
                  comment='A delayed alarm waits 64 ticks. Both alarm types sample the lead player when the fly appears.'),
        procedure('lbz_admit_flybot', _admit(c), label='release flybot',
                  comment='Three flies can hold graphics slots. Offscreen alarm spawns wait to enter the screen first.'),
        procedure('lbz_fly', _fly(c), label='fly and dive'),
    ]


def _contact(c):
    return [c['onKind']('orbinaut', [_orb_contact(c)]),
            c['onKind'](ALARM, [when(get('timer').eq(0) & touch(8, 8), [put('state', 1)])]),
            c['onKind'](FLYBOT, [when(get('active').eq(1) & (touch(12, 12) | hit_request()), [
                when(c['attacking'](), [call('s3k_object_defeat')], else_=damage()),
            ])])]


# the placement remembers a living or defeated fly after its original position leaves the loader window
family = {
    'kinds': {34: ALARM, 192: 'orbinaut', 194: PLACEMENT}, 'invisible': [ALARM, PLACEMENT],
    'enemies': [FLYBOT, 'orbinaut'], 'initRow': _init_row, 'childRows': _children,
    'retained': lambda row, rows: row['kind'] in (PLACEMENT, ALARM),
    'homeResets': lambda c: [when(c['rowIs']('orbinaut'), [put('visible', 0), put('is_target', 0)])],
    'declarationsAfterSprings': _declare, 'resetTail': _reset, 'respawnTail': _respawn, 'rowEach': _row_each,
    'proceduresAfterEffects': _procedures, 'afterWindow': _after_window, 'enemyContact': _contact,
}
