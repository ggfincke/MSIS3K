# zones/doomsday/field.py
# give every rock, missile and loose piece its original slot, turn order and lifetime

from engine.core.animate import RANDOM_RESEED
from engine.core.blocks import L, V, broadcast, call, clamp, declare, floor, list_, procedure, repeat, until, when
from engine.core.tables import read_table
from engine.objects.rows import get, put
from zones.doomsday import shots
from zones.doomsday.encounter import SINKING

FRAGMENTS = 12
# allocateobject fills slots 1 to 90. flight and the ring warning keep the first two, so entry 1 here is slot 3
SLOTS = 88
# an entry is 0 while free, a row number, or one of these for anything without a row.
# world.py can draw the first three once their age passes 0, and a struck rocket while its link holds a frame
DEBRIS, SMOKE, BLAST, FLAME, PROPELLER, CONTROL, STRUCK, GONE = range(-1, -9, -1)
HELD, PART, EXHAUST, LOW_LIMIT, HIGH_LIMIT, MAKER, BURST, COVERED, LOOSE, TRAIL, BASE, FADE = range(-9, -21, -1)
# the turn that empties each slot. -9 never comes up, so those leave for their own reasons
LIVES = {SMOKE: 21, BLAST: 23, CONTROL: 11, STRUCK: 5, GONE: 1, MAKER: 65, BURST: 25, COVERED: 23, FADE: 58}
ROBOT = [HELD, PART, LOW_LIMIT, PART, PART, EXHAUST, EXHAUST, HELD, HIGH_LIMIT]
# a layout row is 0 until it loads, live at 1, 2 once a missile has whistled, and below 0 as a struck body.
# 3 has lost its slot but still shows in the wider view
WAITING, LIVE, HEARD, BEHIND = range(4)
STRUCK_TICKS = 5
FADE_AGE = 40

FIELD, NOW, WHO, FREE, LAST = L.ddz_field, V.ddz_field_now, V.ddz_field_who, V.ddz_field_free, V.ddz_field_last
BACK, WRAP, REWIND = V.ddz_field_back, V.ddz_field_wrap, V.ddz_field_rewind
LOW_VIEW = V.ddz_field_low_view
# the first layout row load_sprites has yet to pass. a full field holds it back until the next 128 px
FRONT = V.ddz_field_front
PHASE, ITEM = V.obj_boss_phase, V.ddz_field_item
TIMER = get('timer')
COLUMNS = ('x', 'y', 'vx', 'vy', 'age', 'link')
# load_sprites steps by 128 px and still holds last tick's view. it also skips the top 128 px while the view is
# at the bottom, so anything up there only wakes once the view rises
COLUMN = floor(V.ddz_left / 128) * 128
SKIPPED = (V.ddz_top > 255) & (get('y') > -128)


def declarations():
    names = ('now', 'who', 'free', 'last', 'front', 'back', 'wrap', 'rewind', 'low_view', 'item')
    small, medium = (read_table('zones/doomsday/assets/tables/debris.json', 'SMALL', tuple, 5),
                     read_table('zones/doomsday/assets/tables/debris.json', 'MEDIUM', tuple, 7))
    return [
        *(declare('ddz_field_' + name) for name in names), declare('ddz_rock_x'), declare('ddz_rock_y'),
        list_('ddz_field', []), *(list_('ddz_field_' + name, []) for name in COLUMNS),
        list_('ddz_field_lives', [LIVES.get(0 - i, -9) for i in range(1, 0 - FADE + 1)]),
        list_('ddz_field_robot', ROBOT.copy()),
        # x, y, first frame, vx and vy for each piece, with y up
        list_('ddz_field_pieces', [
            n for dx, dy, chunk, vx, vy in (*small, *medium) for n in (dx, 0 - dy, chunk // 64, vx / 256, 0 - vy / 256)
        ]),
    ]


def reset():
    lists = [FIELD, *(L['ddz_field_' + name] for name in COLUMNS)]
    return [
        LAST.set(0), FRONT.set(1), BACK.set(-768), WRAP.set(0), REWIND.set(0), LOW_VIEW.set(0),
        [entries.clear() for entries in lists], repeat(SLOTS, [entries.append(0) for entries in lists]),
    ]


def _of(name, slot=NOW):
    return L['ddz_field_' + name][slot]


def _set(name, value, slot=NOW):
    return L['ddz_field_' + name].replace(slot, value)


def _kept(x):
    # sprite_onscreen_test and sprite_checkdelete drop whole 128 px columns and never look at y
    return ~(x < BACK) & (x < BACK + 768)


def _become(who):
    return [FIELD.replace(NOW, who), _set('age', 0)]


def _lowest():
    return FREE.set(FIELD.index_of(0))


def _place(who, **values):
    # a full pool leaves the object out, as a failed allocateobject does
    return when(FREE > 0, [
        FIELD.replace(FREE, who), [_set(name, value, FREE) for name, value in ({'age': 0} | values).items()],
        when(FREE > LAST, [LAST.set(FREE)]),
    ])


def _place_after(who, **values):
    return [call('ddz_slot_after'), _place(who, **values)]


# ---- layout rows ----

def motion(c):
    is_row = c['rowIs']
    # render_sprites tested the native 320x224 view last tick, whatever width this build shows
    seen = (shots.in_span(floor(get('x')) - floor(V.ddz_left), -24, 368)
            & shots.in_span(floor(0 - get('y')) - floor(V.ddz_top), -24, 272))
    return when(is_row('asteroid', 'missile', 'fragment', 'missile-ship'), [
        when((BACK < COLUMN - 128) & ~is_row('fragment') & ~(V.obj_i < FRONT) & (get('home_x') < COLUMN + 640), [
            _lowest(), when(FREE > 0, [
                FRONT.set(V.obj_i + 1),
                when(TIMER.eq(WAITING) & ~SKIPPED & ~is_row('missile-ship'), [call('ddz_load')]),
            ]),
        ]),
        when(TIMER.eq(LIVE) & is_row('missile') & seen, [broadcast('sfx_dash'), put('timer', HEARD)]),
        when(TIMER.eq(BEHIND), [
            put('x', get('x') + get('vx')),
            when(is_row('fragment') & (get('x') < V.camera_x - c['view']['halfWidth'] - 32), [put('active', 0)]),
        ]),
        when(TIMER < 0, [put('timer', TIMER + 1), when(TIMER.eq(0), [put('active', 0)])]),
    ])


def after_window(c):
    first, last = _rewound(c['rows'])
    spent = get('active').eq(0) | TIMER.eq(WAITING) | TIMER.eq(BEHIND)
    strip = ~(get('home_x') < BACK) & (V.obj_i < FRONT) & ~(get('home_y') < -128)
    return when(V.ddz_flight & V.s3k_dead.eq(0), [
        # the tick after a wrap walks the layout backwards from the old spot, past the edge it will use next
        when(REWIND.eq(1), [
            REWIND.set(0), V.obj_i.set(last),
            repeat(last - first + 1, [when(TIMER.eq(WAITING) & ~SKIPPED, [call('ddz_load')]), V.obj_i.change(-1)]),
        ]),
        BACK.set(COLUMN - 128),
        # a rising view loads its new top strip in one pass, even rocks that already broke or drifted out
        when(LOW_VIEW > V.ddz_top / 256, [
            V.obj_i.set(V.obj_win_obj_lo), repeat(V.obj_win_obj_hi - V.obj_win_obj_lo + 1, [
                when(strip & spent & ~get('kind').eq('missile-ship'), [call('s3k_object_home'), call('ddz_load')]),
                V.obj_i.change(1),
            ]),
        ]),
        LOW_VIEW.set(floor(V.ddz_top / 256)),
    ])


def _rewound(rows):
    # seek_object_manager rewinds to 0x5780 and the next load stops at 0x5380. the ship never loads twice
    found = [i for i, row in enumerate(rows, 1) if row['kind'] in ('asteroid', 'missile') and 0x5380 < row['x'] < 0x5780]
    return found[0], found[-1]


def _load():
    return [_lowest(), when(FREE > 0, [
        FIELD.replace(FREE, V.obj_i), when(FREE > LAST, [LAST.set(FREE)]), put('timer', LIVE),
        when(get('kind').eq('asteroid'), [put('vx', get('range'))]),
    ])]


def _leave():
    # clearing the respawn bit lets the layout load this row again if its edge has yet to pass
    return when(get('x') < BACK, [put('timer', BEHIND)], else_=[_retire()])


def _retire():
    slots = L.obj_slots
    return when((V.obj_i < FRONT) | get('kind').eq('fragment'), [put('active', 0)], else_=[
        call('s3k_object_home'), when(slots.index_of(V.obj_i) > 0, [slots.remove(slots.index_of(V.obj_i))]),
    ])


def wrap(c, first):
    objects, rings = (c['spans'][1][name] for name in ('objects', 'rings'))
    behind = when(get('active').eq(1) & TIMER.eq(BEHIND), [put('x', get('x') - 8192)])
    # the walk back leaves the front at the first row past 0x5680
    front = next(i for i in range(objects[0], objects[1] + 1) if c['rows'][i - 1]['x'] >= 0x5680)

    def each(span, body):
        lo = next(i for i in range(span[0], span[1] + 1) if c['rows'][i - 1]['x'] >= 0x5400)
        return [V.obj_i.set(lo), repeat(span[1] - lo + 1, [body, V.obj_i.change(1)])]

    return [
        V.ddz_left.change(-8192), V.player_x.change(-8192), V.ddz_hull_x.change(-8192), V.ddz_wreck_x.change(-8192),
        V.camera_x.change(-8192), V.camera_native_x.change(-8192),
        BACK.change(-8192), FRONT.set(front), WRAP.set(8192), REWIND.set(1),
        V.obj_i.set(first), repeat(FRAGMENTS, [behind, V.obj_i.change(1)]),
        repeat(len(c['rows']) - first - FRAGMENTS + 1, [
            when(get('active').eq(1), [put('x', get('x') - 8192)]), V.obj_i.change(1),
        ]),
        # live rocks keep their slots and step back on their own turns. only spent ones start over
        each(objects, when(get('active').eq(0), [call('s3k_object_home')], else_=[behind])),
        each(rings, call('s3k_object_home')),
    ]


# ---- turns, in slot order ----

def _turns():
    return [
        when(PHASE > 5, [call('ddz_robot_slots')]),
        NOW.set(1), until(NOW > LAST, [
            WHO.set(FIELD[NOW]),
            when(WHO > 0, [V.obj_i.set(WHO), call('ddz_row_turn')], else_=[when(WHO < 0, [call('ddz_piece_turn')])]),
            NOW.change(1),
        ]),
        until((LAST < 1) | ~FIELD[LAST].eq(0), [LAST.change(-1)]), WRAP.set(0),
    ]


def _row_turn():
    return when(get('kind').eq('missile'), [call('ddz_missile_turn')], else_=[
        when(get('kind').eq('barrage'), [call('ddz_rocket_turn')], else_=_rock_turn()),
    ])


def _rock_turn():
    # word_831b2 reaches 56 px above a large rock and 48 px below it
    hit = shots.in_range(get('width'), get('top'), 0.5 + 4 * get('frame').eq(40))
    return [
        put('x', get('x') + get('vx') - WRAP),
        when(get('visible').eq(0), [
            put('visible', 1), when(L.obj_slots.index_of(V.obj_i).eq(0), [L.obj_slots.append(V.obj_i)]),
        ]),
        when(V.ddz_fall.eq(0) & hit, [call('ddz_break')], else_=[
            when(~_kept(get('x')), [FIELD.replace(NOW, 0), call('ddz_leave')]),
        ]),
    ]


def _missile_turn():
    x, y = get('x'), get('y')
    # obj_ddzmissile spends its first turn on setup and a flame that starts at its own x
    return when(get('vx').eq(0), [
        put('vx', get('range')), _place_after(FLAME, x=x, y=y, vx=32, link=NOW),
    ], else_=[
        put('x', x + get('vx') - WRAP),
        when(V.ddz_fall.eq(0) & V.ddz_stun.eq(0) & shots.in_range(36, 24), [
            V.ddz_stun.set(89), put('timer', 0 - STRUCK_TICKS), _become(STRUCK), _set('link', 0), _place_after(CONTROL, x=x, y=y),
        ], else_=[when(~_kept(x), [_become(GONE), call('ddz_leave')])]),
    ])


def _break(first):
    # off_82346 picks a three-rock fan from the side of the impact. every new object copies whole pixels
    x, y, side, turn = V.ddz_rock_x, V.ddz_rock_y, V.ddz_side, V.ddz_turn
    row, medium = V.ddz_slot, get('frame').eq(39)
    rise = floor(0 - V.player_y) + y
    fan = {
        'active': 1, 'visible': 0, 'timer': LIVE, 'vx': get('vx'),
        'x': x + 24 * side.eq(0) * turn.eq(0) + 24 * ~side.eq(0) * turn,
        'y': y + 24 * side * turn.eq(0) - 24 * side.eq(0) * turn,
    }
    piece = L.ddz_field_pieces
    return [
        x.set(floor(get('x'))), y.set(0 - floor(0 - get('y'))),
        when(get('frame').eq(40), [
            side.set((rise > 15) - (rise < -15)), turn.set(-1),
            repeat(3, [
                _lowest(), when(FREE > 0, [
                    row.set(first + V.ddz_fragment), V.ddz_fragment.set((V.ddz_fragment + 1) % FRAGMENTS),
                    [put(name, value, row) for name, value in fan.items()],
                    FIELD.replace(FREE, row), when(FREE > LAST, [LAST.set(FREE)]),
                ]),
                turn.change(1),
            ]),
            x.change(-16 * side.eq(0)), y.change(-24 * side),
        ]),
        ITEM.set(25 * medium), repeat(5 + 2 * medium, [
            _lowest(), _place(DEBRIS, x=x + piece[ITEM + 1], y=y + piece[ITEM + 2], link=piece[ITEM + 3],
                              vx=piece[ITEM + 4], vy=piece[ITEM + 5]),
            ITEM.change(5),
        ]),
        FIELD.replace(NOW, 0), _retire(),
        V.ddz_scroll.change(-1), clamp('ddz_scroll', 1, 8), V.ddz_dash_x.set(-4), broadcast('sfx_collapse'),
    ]


def _piece_turn():
    age = _of('age')
    return [
        _set('age', age + 1),
        when(WHO > BLAST, [
            _set('x', _of('x') - WRAP),
            when(age > 0, [
                _set('x', _of('x') + _of('vx')), _set('y', _of('y') + _of('vy')),
                when(~_kept(_of('x')), [FIELD.replace(NOW, 0)]),
            ]),
        ], else_=[
            when(WHO.eq(BLAST) & age.eq(1), [shots.explosion()]),
            when(WHO.eq(FLAME) & (age > 0), _flame_turn()),
            when(WHO.eq(PROPELLER) & ~(FIELD[_of('link')] > 0), _become(GONE)),
            when(WHO.eq(CONTROL) & (age % 3).eq(1) & (age < 10), _blast()),
            when(WHO < HELD, [call('ddz_robot_turn')]),
        ]),
        when(_of('age').eq(L.ddz_field_lives[0 - FIELD[NOW]]), [FIELD.replace(NOW, 0)]),
    ]


def _flame_turn():
    # smoke leaves from the last place the flame showed, before it catches up with its parent. a missile's drifts
    # right behind it and an upper rocket's rises
    parent, offset = FIELD[_of('link')], _of('vx')
    return [
        when((V.stage_ticks % 8).eq(0), [
            _place_after(SMOKE, x=_of('x'), y=_of('y'), vx=offset > 0, vy=offset < 0),
        ]),
        when(parent > 0, [when((V.stage_ticks % 4) < 2, [
            _set('x', floor(get('x', parent)) + offset), _set('y', 0 - floor(0 - get('y', parent))),
        ])], else_=_become(GONE)),
    ]


def _blast():
    # random_number leaves the seed's old high word in the upper half, which sub_83e84 swaps down for y.
    # it restarts an empty seed first, so do that before reading it
    return [
        call('ddz_slot_after'),
        when(FREE > 0, [
            when((V.s3k_rng_seed % 65536).eq(0), [V.s3k_rng_seed.set(RANDOM_RESEED)]),
            ITEM.set(floor(V.s3k_rng_seed / 65536)), call('s3k_random_number'),
            _place(BLAST, x=_of('x') + V.s3k_rng_word % 32 - 16, y=_of('y') - ITEM % 32 + 16),
        ]),
    ]


# ---- the robot's own slots ----

def _robot_slots():
    # it starts in an empty field. both view limits share its first tick and free their slots once fully open
    age = V.ddz_age
    return [
        when(FIELD[1].eq(0), [LAST.set(0), repeat(len(ROBOT), [
            LAST.change(1), FIELD.replace(LAST, L.ddz_field_robot[LAST]), _set('age', 0, LAST),
        ])]),
        when(PHASE.eq(7), [
            when(age.eq(shots.CLOSING), [_lowest(), _place(MAKER)]), when(age.eq(SINKING), [_lowest(), _place(BASE)]),
            when(age.eq(FADE_AGE), [_lowest(), _place(FADE)]),
        ]),
    ]


def _reserve_rocket():
    # the robot owns the first slot. a rocket without a later slot must never reach flight or contacts
    row = shots.SLOT
    return [
        _lowest(), _place(row),
        when(FREE.eq(0), [put('active', 0, row), put('visible', 0, row)]),
    ]


def _rocket_turn():
    x, y, vx, vy = (get(name) for name in ('x', 'y', 'vx', 'vy'))
    upper, state, beaten = get('state').eq(0), get('state'), PHASE.eq(7) & (TIMER > 0)
    loaded = shots.LOWER_LAUNCH_TICKS + 1
    out = ~_kept(x) | ~upper & ~shots.in_span(floor(0 - y) - V.ddz_top, -128, 513)
    return [
        when(upper & TIMER.eq(0), [
            _place_after(PROPELLER, link=NOW), _place_after(FLAME, x=x - 24, y=y, vx=-24, link=NOW, age=-1),
        ]),
        when(~upper & ~(TIMER < loaded) & ~(TIMER > state) & (V.stage_ticks % 8).eq(0), [
            _place_after(SMOKE, x=floor(x - vx - V.ddz_step), y=y - vy, vx=-2, vy=2, age=-1),
        ]),
        when(get('active').eq(0) | beaten | (TIMER > 0) & out, [
            when(beaten & ~upper & (TIMER < loaded), [FIELD.replace(NOW, 0)], else_=[
                # a hit clears visible, and the beaten robot takes its rockets along the same way
                when(get('visible').eq(0) | beaten, [_place_after(CONTROL, x=floor(x), y=0 - floor(0 - y))]),
                # its row is already free, so world.py draws the body from here
                _become(STRUCK), _set('x', x), _set('y', y), _set('link', get('frame')), when(out, _become(GONE)),
            ]),
        ]),
    ]


def _robot_turn():
    # loc_82f1c leaves three clusters of 24 blasts, and each part and the hull trail more once the robot sinks
    age, anchor = _of('age'), V.ddz_anchor
    quarter, half = floor(age / 4), floor(age / 2)
    return [
        when(WHO.eq(LOW_LIMIT) & ~(anchor > quarter * (age - 1 - 2 * quarter)), [FIELD.replace(NOW, 0)]),
        when(WHO.eq(HIGH_LIMIT) & (anchor + half * (age - half) + 2 * (age - 1) > 288), [FIELD.replace(NOW, 0)]),
        when(WHO.eq(EXHAUST) & PHASE.eq(7), _become(GONE)),
        when(WHO.eq(MAKER) & (age % 32).eq(1), [_lowest(), _place(BURST)]),
        when(WHO.eq(BURST) & (age < 25), [_lowest(), _place(COVERED)]),
        when(WHO.eq(BASE) & age.eq(1), [_place_after(TRAIL, link=NOW), _place_after(TRAIL, link=NOW)]),
        when(WHO.eq(TRAIL), [when(FIELD[_of('link')].eq(0), _become(GONE), else_=[
            when((age % 3).eq(1), _place_after(COVERED)),
        ])]),
        when(WHO.eq(PART) & PHASE.eq(7) & V.ddz_age.eq(SINKING), _break_part()),
        when(WHO.eq(LOOSE), [
            _set('x', _of('x') + _of('vx') + V.ddz_step - WRAP), _set('y', _of('y') + _of('vy')),
            _set('vy', _of('vy') - 0x38 / 256),
            when(~_kept(_of('x')) | ~shots.in_span(floor(0 - _of('y')) - V.ddz_top, -128, 513), _become(GONE)),
        ]),
    ]


def _break_part():
    places = read_table('zones/doomsday/assets/tables/chase.json', 'ROBOT_PARTS', tuple, 3)
    speeds = read_table('zones/doomsday/assets/tables/chase.json', 'PART_BREAKS', tuple, 3)
    slots = [i for i, who in enumerate(ROBOT, 1) if who == PART]
    return [
        [when(NOW.eq(slot), [
            _set('x', shots.WHOLE_X + x), _set('y', shots.WHOLE_Y - y), _set('vx', vx / 256), _set('vy', 0 - vy / 256),
        ]) for slot, (x, y), (vx, vy) in zip(slots, places, speeds, strict=True)],
        _become(LOOSE), _place_after(TRAIL, link=NOW),
    ]


def procedures(first):
    return [
        procedure('ddz_field', _turns(), label='run the field in slot order',
                  comment='Each rock, missile and loose piece takes its turn by slot, after Sonic has moved. '
                          'Anything born in a later slot still moves and hits on this tick.'),
        procedure('ddz_load', _load(), label='load from the layout'),
        procedure('ddz_leave', _leave(), label='drop out of the field',
                  comment='A row past the original edge has no slot and cannot hit, but it can still show in the '
                          'wider view.'),
        procedure('ddz_slot_after', [
            FREE.set(NOW + 1), until((FREE > SLOTS) | FIELD[FREE].eq(0), [FREE.change(1)]),
            when(FREE > SLOTS, [FREE.set(0)]),
        ], label='find a slot after this one'),
        procedure('ddz_row_turn', _row_turn(), label='move a rock, missile or rocket'),
        procedure('ddz_missile_turn', _missile_turn(), label='move a field missile',
                  comment='A struck missile keeps its slot and body for four more ticks under the explosion.'),
        procedure('ddz_rocket_turn', _rocket_turn(), label='track a rocket slot'),
        procedure('ddz_break', _break(first), label='break a rock and slow down',
                  comment='Allocate new rocks and debris before the broken rock frees its slot.'),
        procedure('ddz_piece_turn', _piece_turn(), label='move a loose piece'),
        procedure('ddz_robot_slots', _robot_slots(), label='reserve the robot slots'),
        procedure('ddz_reserve_rocket', _reserve_rocket(), label='reserve a rocket slot'),
        procedure('ddz_robot_turn', _robot_turn(), label='track the robot slots'),
    ]
