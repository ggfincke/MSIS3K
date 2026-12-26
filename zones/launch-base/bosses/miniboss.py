# zones/launch-base/bosses/miniboss.py
# open the arena boxes, swing the twin hammers and drop the act sign

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import cx, cy, random_number
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, repeat, scalar, when
from engine.objects.end_sign import _sign_place, end_sign, hidden_monitors
from engine.game import act_bounds, bound_left, bound_right, level_bound
from engine.objects.rows import abs_, all_, damage, get, put, touch
from engine.player.physics import boss_hit
from zones.launch_base.world.sine import read_sine

UPPER, LOWER = 'lbz-boss-box', 'lbz-twin-box'
BODY, PIECE = 'lbz-miniboss', 'lbz-boss-box-piece'
SHIFT = (-0x3A00, 0)
ARENA, AGE, CORE, ROW = V.lbz_hammer_arena, V.lbz_hammer_age, V.lbz_hammer_core, V.lbz_hammer_part
INDEX, SIDE, WAS = V.lbz_hammer_index, V.lbz_hammer_side, V.lbz_hammer_step
DARK, SPEED = V.lbz_hammer_dark, V.lbz_hammer_spin_delay
LOWER_ROUTE = V.lbz_hammer_lower
SIGN_X, BROKEN, MUSIC = V.lbz_hammer_sign_x, V.lbz_hammer_broken, V.lbz_hammer_music
BX, BY = V.lbz_hammer_box_x, V.lbz_hammer_box_y
STORY, DROP, OPEN_FLOOR = V.lbz_hammer_carried, V.lbz_hammer_release, V.lbz_fg_signal
IDLE, SEALED, RELEASING, FIGHT, FLOOR_DELAY, FALL, CLEAR = range(7)
HATCH, PAUSE, SPIN_UP, CHASE, RECOIL, BURST, SPENT = range(1, 8)
COILED, WIND, FOLLOW, SWING, REST, DEBRIS, GONE = range(7)

# word_8D170 and byte_8D1D4, in CreateChild3_NormalRepeated order
BOX_WAITS = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'BOX_WAITS', tuple, 10)
BOX_FRAMES = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'BOX_FRAMES', tuple, 10)
BOX_FLAGS = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'BOX_FLAGS', tuple, 10)
BOX_X = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'BOX_X', tuple, 10)
BOX_Y = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'BOX_Y', tuple, 10)

# loc_727B0 and loc_72756 select by chain, direction and link index
HAMMER_FRAMES = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'HAMMER_FRAMES', tuple, 6)
ANGLES = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'ANGLES', tuple, 24)
WIND_WAITS = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'WIND_WAITS', tuple, 6)
SWING_WAITS = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'SWING_WAITS', tuple, 6)
BREAK_X = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'BREAK_X', tuple, 6)
BREAK_Y = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'BREAK_Y', tuple, 6)
FLOOR_X = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'FLOOR_X', tuple, 5)


def carried_box(x, y, release=False):
    """Publish Robotnik's carried box origin in engine coordinates before the arena tick."""
    return when(ARENA < RELEASING, [STORY.set(1), BX.set(x), BY.set(y), DROP.set(1) if release else []])


def _child_rows(row, placement, act, *, rows, **_):
    if row['kind'] not in (UPPER, LOWER):
        return
    controller = len(rows)
    offsets = (-32, 32) if row['kind'] == LOWER else (0,)
    for offset in offsets:
        base = {**row, 'active': 0, 'visible': 0, 'enemy': 0, 'flip': 1, 'flip_y': 1,
                'parent': controller, 'x': row['x'] + offset, 'origin_x': row['x'] + offset}
        for index, flags in enumerate(BOX_FLAGS):
            rows.append({**base, 'kind': PIECE, 'subtype': index, 'flip': -1 if flags & 1 else 1,
                         'frame': BOX_FRAMES[index] + 12 * bool(flags & 2)})
        core = len(rows) + 1
        for part, frame in enumerate((0, 3, *HAMMER_FRAMES, *HAMMER_FRAMES)):
            parent = controller if part == 0 else core if part in (1, 2, 8) else core + part - 1
            rows.append({**base, 'kind': BODY, 'subtype': part, 'parent': parent, 'frame': frame})
        slots = 48 if row['kind'] == LOWER and offset == 32 else 8
        for index in range(slots):
            rows.append({**base, 'kind': 'boss-explosion', 'parent': core, 'subtype': index})


def _init_row(row, placement, act, **_):
    if placement['id'] == 128 and act == 1:
        row.update(range=2, active=0, visible=0)
    if row['kind'] in (UPPER, LOWER):
        row.update(active=0, visible=0)


def _groups(c):
    return [(number, c['rows'][row['parent'] - 1]['kind']) for number, row in enumerate(c['rows'], 1)
            if row['kind'] == BODY and row['subtype'] == 0 and row['parent']]


def _table(name, index):
    return L['lbz_hammer_' + name][index + 1]


def _draw_order(c, route):
    # back to front in the hardware priority queues; at equal priority the first submitted sprite wins
    layers = []
    for core, kind in _groups(c):
        if kind != route:
            continue
        caps = range(core - 10, core)
        layers.extend((0x100, n) for n in caps)
        layers.extend((0x380, -n) for n in caps)
        layers.extend(((0x280, core), (0x200, core + 1)))
        priorities = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'CHAIN_PRIORITIES', tuple, 6)
        layers.extend((priority, core + 2 + i) for i, priority in enumerate(priorities * 2))
        slots = [n for n, row in enumerate(c['rows'], 1) if row['kind'] == 'boss-explosion' and row['parent'] == core]
        layers.extend((0, n) for n in slots)
    return [n for _, n in sorted(layers, key=lambda pair: (pair[0], abs(pair[1])), reverse=True)]


def _draw_parts(c):
    slot, entry = V.lbz_hammer_draw_slot, V.lbz_hammer_draw_entry
    tables = [L.lbz_hammer_draw_upper, L.lbz_hammer_draw_lower]
    def arrange(table):
        return [INDEX.set(1), repeat(table.length, [
            entry.set(table[INDEX]), ROW.set(abs_(entry)),
            when(_row('active').eq(1), [
                when(~_row('kind').eq(PIECE) | _row('state').eq(1 * (entry < 0)), [
                    slot.set(L.obj_slots.index_of(ROW)), when(slot > 0, [L.obj_slots.remove(slot)]),
                    when(all_(abs_(_row('x') - V.camera_x) < c['view']['halfWidth'] + 80,
                              abs_(_row('y') - V.camera_y) < c['view']['height'] / 2 + 70), [L.obj_slots.append(ROW)]),
                ]),
            ]), INDEX.change(1),
        ])]
    return procedure('lbz_layer_hammer_parts', [when(LOWER_ROUTE, arrange(tables[1]), else_=arrange(tables[0]))],
                     label='layer the hammer parts',
                     comment='The closed panels cover the hammer. Once open, the outer panels sit behind the chains.')


def _declarations(c):
    if not _groups(c):
        return []
    tables = dict(box_wait=BOX_WAITS, box_offset_x=BOX_X, box_offset_y=BOX_Y, angles=ANGLES, wind=WIND_WAITS,
                  swing=SWING_WAITS, break_x=BREAK_X, break_y=BREAK_Y)
    for route in (UPPER, LOWER):
        tables['draw_' + ('upper' if route == UPPER else 'lower')] = _draw_order(c, route)
    tables['sine'] = read_sine()
    locals_ = ('age', 'lower', 'core', 'part', 'index', 'side', 'step', 'dark', 'spin_delay', 'broken', 'music', 'phase_age',
               'angle', 'dx', 'dy', 'blast_row', 'blast_age', 'previous', 'open_age', 'floor_age', 'draw_slot',
               'draw_entry', 'center_x', 'center_y', 'saved_min_x', 'saved_max_x', 'saved_min_y', 'saved_max_y',
               'blast_x', 'blast_y')
    return [list_('lbz_hammer_' + name, list(values)) for name, values in tables.items()] + [
        scalar('lbz_hammer_' + name) for name in locals_]


def _row(field):
    return get(field, ROW)


def _part(field, value):
    return put(field, value, ROW)


def _body(field):
    return get(field, CORE)


def _set_body(field, value):
    return put(field, value, CORE)


def _visible(row, on):
    return [put('active', on, row), put('visible', on, row)]


def _reset(c):
    items = []
    for core, kind in _groups(c):
        row = c['rows'][core - 1]
        root = c['rows'][row['parent'] - 1]
        count = 72 if kind == LOWER and row['x'] > root['x'] else 32
        items += [ROW.set(core - 10), repeat(count, [*_visible(ROW, 0), _part('is_target', 0),
                                                  _part('state', 0), ROW.change(1)])]
    return procedure('lbz_reset_hammers', [
        ARENA.set(IDLE), LOWER_ROUTE.set(0), AGE.set(0), BROKEN.set(0), MUSIC.set(0), SPEED.set(15), DARK.set(0),
        STORY.set(0), DROP.set(0), SIGN_X.set(0), V.lbz_hammer_floor_age.set(-1), *items,
    ], label='reset the hammer arena')


def _box_parts():
    x, y = V.lbz_hammer_center_x, V.lbz_hammer_center_y
    elapsed = V.lbz_hammer_phase_age
    # byte_8D28A & byte_8D28F: the last tick before each frame, then the script's last
    turning, turned, gone = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'PANEL_STEPS', tuple, 3)
    # loc_8CE84 enters the delay on release; loc_8CE9A changes routine on underflow, animation starts next tick
    open_parts = [
        elapsed.set(V.lbz_hammer_open_age - _table('box_wait', INDEX) - 1),
        when(elapsed > 0, [
            when(INDEX < 6, [
                when(elapsed < 3, [_part('frame', _row('home_frame') + elapsed)], else_=_visible(ROW, 0)),
            ], else_=[
                when(all_(elapsed > 2, elapsed < turning + 1), [
                    _part('y', _row('y') + 0.25 - 0.5 * (INDEX % 2)),
                ]),
                when(elapsed > gone, [_part('state', 1)]),
                when(elapsed > turning, [
                    _part('frame', _row('home_frame') + 1 + (elapsed > turned)),
                ]),
            ]),
        ]),
    ]
    return procedure('lbz_open_box_parts', [
        ROW.set(CORE - 10), INDEX.set(0), repeat(10, [
            when(ARENA < FIGHT, [*_visible(ROW, 1), _part('frame', _row('home_frame')),
                                _part('x', x + _table('box_offset_x', INDEX)),
                                _part('y', y - _table('box_offset_y', INDEX))],
                 else_=open_parts),
            ROW.change(1), INDEX.change(1),
        ]),
    ], label='open the box panels')


def _start_body():
    return procedure('lbz_wake_hammer', [
        V.obj_boss_hp.change(6), V.obj_boss_started.set(1), _set_body('range', 6),
        _set_body('state', HATCH), _set_body('timer', 16), _set_body('dx', 0), _set_body('dy', 0), _set_body('vx', 0),
        _set_body('vy', 0), _set_body('frame', 0), _set_body('origin_x', V.lbz_hammer_center_x),
        _set_body('x', V.lbz_hammer_center_x), _set_body('y', V.lbz_hammer_center_y),
        ROW.set(CORE), repeat(14, [*_visible(ROW, 1), _part('frame', _row('home_frame')), ROW.change(1)]),
        ROW.set(CORE + 1), _part('x', _body('x')), _part('y', _body('y')), _part('state', -1),
        _part('timer', 0), _part('range', 0),
        SIDE.set(0), ROW.change(1), repeat(2, [INDEX.set(0), repeat(6, [
            _part('state', COILED), _part('timer', 256), _part('range', 4), _part('dy', 1 * INDEX.eq(5)),
            _part('dx', _table('angles', 12 * SIDE + INDEX)), call('lbz_place_hammer_link'),
            ROW.change(1), INDEX.change(1),
        ]), SIDE.change(1)]),
    ], label='wake a twin hammer')


def _advance_raw():
    # byte_72982 uses a writable speed byte shared between both lower-arena bodies
    return [_set_body('vy', _body('vy') - 1), when(_body('vy') < 0, [
        _set_body('vx', (_body('vx') + 1) % 4), _set_body('frame', (_body('vx') % 2) * (1 + _body('vx').eq(3))),
        _set_body('vy', SPEED),
    ])]


def _chase():
    dx, dy = V.lbz_hammer_dx, V.lbz_hammer_dy
    return [
        dx.set(floor(V.player_x) - floor(_body('x'))),
        when(V.s3k_char.eq(2), [dx.change(64 * (_body('origin_x') > SIGN_X) - 32)]),
        dy.set(0 - floor(0 - V.player_y) + 8 + 56 - _body('y')),
        _set_body('x', _body('x') + (dx > 4) - (dx < -4)), _set_body('y', _body('y') + (dy > 4) - (dy < -4)),
        _advance_raw(),
    ]


def _body_tick():
    return procedure('lbz_move_hammer_body', [
        WAS.set(_body('state')),
        when(all_(WAS > 0, WAS < CHASE), [_set_body('timer', _body('timer') - 1)]),
        when(WAS.eq(HATCH) & (_body('timer') < 0), [_set_body('state', PAUSE), _set_body('timer', 63)]),
        when(WAS.eq(PAUSE) & (_body('timer') < 0), [
            _set_body('state', SPIN_UP), SPEED.set(15), _set_body('timer', 16), _set_body('vy', 16),
        ]),
        when(WAS.eq(SPIN_UP), [_advance_raw(), when(_body('timer') < 0, [
            SPEED.change(-1), _set_body('timer', 16),
            when(~(SPEED > 2), [_set_body('state', CHASE), _set_body('is_target', 1)]),
        ])]),
        when(WAS.eq(CHASE), _chase()),
        when(WAS.eq(RECOIL), [
            _set_body('y', _body('y') + 2), DARK.set(1 - DARK), _set_body('dx', _body('dx') - 1),
            when(_body('dx').eq(0), [DARK.set(0), _set_body('state', CHASE), _set_body('is_target', 1)]),
        ]),
        when(WAS.eq(BURST), [
            _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [
                _set_body('state', SPENT), _visible(CORE, 0), BROKEN.change(1),
                when(~V.s3k_char.eq(2), [SIGN_X.set(_body('origin_x')), call('lbz_drop_arena_sign')]),
            ]),
        ]),
    ], label='move the hammer body',
       comment='The two lower bosses share an animation speed. Each keeps its own hit count and recoil timer.')


def _crown():
    # byte_72988 opens the crown, holds it through two jumps, then loops
    cursor, segment = _row('range'), _row('state')
    advance = [
        _part('range', cursor + 1),
        when((segment < 2) & cursor.eq(3), [_part('state', segment + 1), _part('range', 0)]),
        when(segment.eq(2), [_part('range', cursor % 4)]),
        _part('timer', 7 + 56 * segment.eq(1)),
        when(segment.eq(0), [_part('frame', 3 + cursor)], else_=[
            _part('frame', 5 - segment.eq(2) * (cursor % 2 + 2 * cursor.eq(2))),
        ]),
    ]
    animate = when(segment < 0, [_part('state', 0)], else_=[
        _part('timer', _row('timer') - 1), when(_row('timer') < 0, advance),
    ])
    return procedure('lbz_move_hammer_crown', [
        ROW.set(CORE + 1), _part('x', _body('x')), _part('y', _body('y')),
        when(_body('state').eq(SPENT), _visible(ROW, 0), else_=[when(_body('state') > PAUSE, [animate])]),
    ], label='turn the hammer crown')


def _place_link():
    angle = V.lbz_hammer_angle
    divisor = 32 - 16 * INDEX.eq(5)
    parent = _row('parent')
    return procedure('lbz_place_hammer_link', [
        angle.set(_row('dx') % 256), _part('x', get('x', parent) + _table('sine', angle) / divisor),
        _part('y', get('y', parent) - _table('sine', angle + 64) / divisor),
    ], label='place a link around its joint')


def _wind():
    return [_part('state', WIND), _part('timer', _table('wind', INDEX))]


def _link_motion():
    # loc_726B2 starts the next joint by setting bit 1 on the preceding row
    parent = _row('parent')
    return procedure('lbz_swing_hammer_link', [
        WAS.set(_row('state')),
        when(WAS.eq(FOLLOW), [_part('dx', get('dx', parent)), when(get('dy', parent).eq(0), [_part('state', SWING)])]),
        when(WAS.eq(SWING) | (WAS.eq(WIND) & _row('dy').eq(1)), [_part('dx', (_row('dx') + _row('range')) % 256)]),
        # loc_72688 places the link before its wait, loc_7270E places it after the reversal callback
        when(~WAS.eq(SWING), [call('lbz_place_hammer_link')]),
        when(~WAS.eq(FOLLOW) & (~WAS.eq(WIND) | _row('dy').eq(1)), [
            _part('timer', _row('timer') - 1), when(_row('timer') < 0, [
                when(WAS.eq(COILED) | WAS.eq(REST), _wind()),
                when(WAS.eq(WIND), [
                    _part('timer', _table('swing', INDEX)),
                    when(INDEX.eq(0), [_part('state', SWING)], else_=[
                        put('dy', 1, parent), _part('dx', get('dx', parent)), _part('state', FOLLOW),
                    ]),
                ]),
                when(WAS.eq(SWING), [
                    _part('dy', 0), _part('range', 0 - _row('range')), _wind(),
                    when(INDEX.eq(5), [_part('state', REST), _part('timer', 60), _part('dy', 1)]),
                    _part('dx', _table('angles', INDEX + 12 * SIDE + 6 * (_row('range') < 0))),
                ]),
            ]),
        ]),
        when(WAS.eq(SWING), [call('lbz_place_hammer_link')]),
    ], label='swing a hammer link')


def _arms():
    return procedure('lbz_move_hammer_arms', [
        ROW.set(CORE + 2), SIDE.set(0), repeat(2, [
            INDEX.set(0), repeat(6, [
                when(_row('state') < DEBRIS, [
                    call('lbz_swing_hammer_link'),
                    when((_body('range') < 1) | (SIDE.eq(1) & (_body('range') < 4)), [
                        _part('state', DEBRIS), _part('timer', 128),
                        _part('vx', _table('break_x', INDEX)), _part('vy', _table('break_y', INDEX)),
                    ]),
                ], else_=[when(_row('state').eq(DEBRIS), [
                    _part('x', _row('x') + _row('vx')), _part('y', _row('y') + _row('vy')),
                    _part('vy', _row('vy') - 56 / 256), _part('timer', _row('timer') - 1),
                    when(_row('timer') < 0, [_part('state', GONE), _visible(ROW, 0)]),
                ])]), ROW.change(1), INDEX.change(1),
            ]), SIDE.change(1),
        ]),
    ], label='move both hammer arms')


def _save_bounds():
    return [V['lbz_hammer_saved_' + edge].set(V['s3k_cam_' + edge]) for edge in ('min_x', 'max_x', 'min_y', 'max_y')]


def _restore_bounds():
    return [V['s3k_cam_' + edge].set(V['lbz_hammer_saved_' + edge]) for edge in ('min_x', 'max_x', 'min_y', 'max_y')]


def _music_wait():
    # Obj_Song_Fade_Transition plays upon decrementing the initial 90 through zero
    return [broadcast('boss_music_fade'), MUSIC.set(91)]


def _find_box(c):
    boxes = {row['kind']: row for row in c['rows'] if row['kind'] in (UPPER, LOWER)}
    upper, lower = boxes[UPPER], boxes[LOWER]
    left, top = floor((V.camera_native_x - 160) / 128) * 128, floor((0 - V.camera_native_y - 112) / 128) * 128
    in_window = all_(~(left - 128 > upper['x']), left + 640 > upper['x'],
                     ~(top - 128 > -upper['y']), ~(top + 512 < -upper['y']))
    # word_8CF70: the camera box that arms the lower fight & the bounds it then holds
    left_edge, right_edge, top_edge, bottom_edge = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'LOWER_BOX', tuple, 4)
    min_x, max_x, max_y, min_y = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'LOWER_ARENA', tuple, 4)
    lower_camera = all_(~(V.camera_native_x < cx(left_edge)), ~(V.camera_native_x > cx(right_edge)),
                        ~(V.camera_native_y > cy(top_edge)), ~(V.camera_native_y < cy(bottom_edge)))
    return procedure('lbz_find_hammer_box', [
        when(lower_camera, [
            _save_bounds(), LOWER_ROUTE.set(1), ARENA.set(SEALED), SIGN_X.set(lower['x']), BX.set(lower['x']), BY.set(lower['y']),
            V.s3k_cam_min_x.set(cx(min_x)), V.s3k_cam_max_x.set(cx(max_x)),
            V.s3k_cam_min_y.set(cy(min_y)), V.s3k_cam_max_y.set(cy(max_y)),
        ], else_=[when(~V.s3k_char.eq(2) & (STORY | in_window), [
            _save_bounds(), ARENA.set(SEALED),
            when(~STORY, [BX.set(upper['x']), BY.set(upper['y']), V.s3k_cam_min_x.set(cx(0x3C00)),
                          V.s3k_cam_max_x.set(cx(0x3EA0)), _music_wait()]),
        ])]),
    ], label='find the arena box',
       comment="For a carried box, the saved limits already frame the ship. Respawn keeps the act's normal limits instead.")


def _hide_upper(c):
    core = next(n for n, kind in _groups(c) if kind == UPPER)
    return procedure('lbz_hide_upper_box', [ROW.set(core - 10), repeat(10, [*_visible(ROW, 0), ROW.change(1)])],
                     label='unload the spare box')


def _release_box():
    coarse_back = floor((V.camera_native_x - cx(128)) / 128) * 128
    distance = floor(BX / 128) * 128 - coarse_back
    outside = (distance < 0) | (distance > 640)
    return procedure('lbz_release_hammer_box', [
        when(LOWER_ROUTE, [when(~(V.camera_native_y > cy(0x932)), [
            ARENA.set(RELEASING), AGE.set(0), _music_wait(),
        ])], else_=[
            when(~STORY & outside,
                 [ARENA.set(IDLE), call('lbz_hide_upper_box')]),
            when(ARENA.eq(SEALED) & ((STORY & DROP) | (~STORY & (abs_(floor(V.player_x) - BX) < 0x70))), [
                ARENA.set(RELEASING), AGE.set(0),
                when(~STORY, [V.s3k_cam_min_x.set(cx(0x3DA0))]),
            ]),
        ]),
    ], label='release the arena box')


def _blast_tick():
    # each CreateBossExp00 has thirty-one births three ticks apart; eight slots hold the overlapping animations
    first, elapsed, x, y = V.lbz_hammer_blast_row, V.lbz_hammer_blast_age, V.lbz_hammer_blast_x, V.lbz_hammer_blast_y
    slot = first + floor(elapsed / 3) % 8
    ages = read_table('zones/launch-base/assets/tables/bosses-miniboss.json', 'EXPLOSION_THRESHOLDS', tuple, 5)
    return procedure('lbz_arena_explosions', [
        ROW.set(first), repeat(8, [
            when(_row('active').eq(1), [
                _part('timer', _row('timer') - 1),
                when(_row('timer') < 1, _visible(ROW, 0), else_=[
                    _part('frame', 5 - (_row('timer') > ages[0]) - (_row('timer') > ages[1]) - (_row('timer') > ages[2])
                          - (_row('timer') > ages[3]) - (_row('timer') > ages[4])),
                ]),
            ]), ROW.change(1),
        ]),
        when((elapsed < 91) & (elapsed % 3).eq(0), [
            V.lbz_hammer_dy.set(floor(V.s3k_rng_seed / 65536) % 64 - 32),
            when((V.s3k_rng_seed % 65536).eq(0), [V.lbz_hammer_dy.set(0x2A6D % 64 - 32)]),
            random_number(), *_visible(slot, 1), put('timer', 22, slot), put('frame', 0, slot),
            put('x', x + V.s3k_rng_word % 64 - 32, slot), put('y', y - V.lbz_hammer_dy, slot),
            broadcast('sfx_boss_explosion'),
        ]),
    ], label='scatter the arena explosions')


def _blast(first, elapsed, x, y):
    return [V.lbz_hammer_blast_row.set(first), V.lbz_hammer_blast_age.set(elapsed),
            V.lbz_hammer_blast_x.set(x), V.lbz_hammer_blast_y.set(y), call('lbz_arena_explosions')]


def _palette(c):
    return procedure('lbz_flash_hammer_palette', [
        V.lbz_hammer_dx.set(9 * DARK * ~V.opt_flash),
        [when(LOWER_ROUTE if kind == LOWER else ~LOWER_ROUTE, [
            ROW.set(core), repeat(14, [
                _part('frame', _row('frame') % 9 + V.lbz_hammer_dx), ROW.change(1),
            ]),
        ]) for core, kind in _groups(c)],
    ], label='flash the arena palette')


def _group_tick(core, kind, offset):
    return when(LOWER_ROUTE if kind == LOWER else ~LOWER_ROUTE, [
        CORE.set(core), V.lbz_hammer_center_x.set(BX + offset), V.lbz_hammer_center_y.set(BY),
        when(ARENA < FIGHT, [call('lbz_open_box_parts')], else_=[
            when(V.lbz_hammer_open_age < 225, [call('lbz_open_box_parts')]),
            when(_body('state').eq(0), [call('lbz_wake_hammer')], else_=[
                call('lbz_move_hammer_body'), call('lbz_move_hammer_crown'), call('lbz_move_hammer_arms'),
            ]),
            when((_body('state') > RECOIL) & (_body('dy') < 114), [
                _blast(CORE + 14, _body('dy'), _body('x'), _body('y')), _set_body('dy', _body('dy') + 1),
            ]),
        ]),
    ])


def _lower_floor():
    return procedure('lbz_lower_arena_floor', [
        when(ARENA.eq(FIGHT), [
            V.obj_boss_defeated.set(1), ARENA.set(FLOOR_DELAY), AGE.set(0), MUSIC.set(-121),
            V.lbz_hammer_floor_age.set(0),
            broadcast('boss_music_fade'),
        ], else_=[
            AGE.change(1),
            when(V.s3k_cam_min_y > cy(0xA80), [
                V.s3k_cam_min_y.change(0 - floor(AGE / 2)),
                when(V.s3k_cam_min_y < cy(0xA80), [V.s3k_cam_min_y.set(cy(0xA80))]),
            ]),
            when(AGE.eq(32), [OPEN_FLOOR.set(0x55), ARENA.set(FALL)]),
            when(all_(ARENA.eq(FALL), AGE > 32, ~(V.camera_native_y > cy(0xA7C))), [
                call('lbz_drop_arena_sign'),
            ]),
        ]),
    ], label='drop the lower arena floor',
       comment='Both bosses must finish exploding before the five floor charges open the way down to the sign.')


def _arena_tick(c):
    groups = _groups(c)
    lower = [core for core, kind in groups if kind == LOWER]
    floor_age = V.lbz_hammer_floor_age
    return procedure('lbz_update_hammer_arena', [
        when(MUSIC > 0, [MUSIC.change(-1), when(MUSIC.eq(0), [broadcast('boss_music_start')])],
             else_=[when(MUSIC < 0, [MUSIC.change(1), when(MUSIC.eq(0), [broadcast('music_start')])])]),
        V.lbz_hammer_previous.set(ARENA),
        when(ARENA.eq(IDLE), [call('lbz_find_hammer_box')]),
        when(V.lbz_hammer_previous.eq(SEALED), [call('lbz_release_hammer_box')]),
        when(V.lbz_hammer_previous.eq(RELEASING), [
            AGE.change(1), when(AGE.eq(32 + 88 * LOWER_ROUTE), [
                ARENA.set(FIGHT), V.lbz_hammer_open_age.set(0), V.obj_boss_hp.set(0), broadcast('sfx_boss_activate'),
                when(~V.s3k_char.eq(2), [OPEN_FLOOR.set(0x55), when(STORY, _music_wait())]),
            ]),
        ]),
        when(ARENA > IDLE, [
            [_group_tick(core, kind, 0 if kind == UPPER else -32 if core == lower[0] else 32) for core, kind in groups],
            when(ARENA > RELEASING, [V.lbz_hammer_open_age.change(1), call('lbz_flash_hammer_palette')]),
        ]),
        when(all_(LOWER_ROUTE, BROKEN.eq(2), ARENA < CLEAR), [call('lbz_lower_arena_floor')]),
        when((floor_age > -1) & (floor_age < 114), [
            [_blast(lower[-1] + 22 + i * 8, floor_age, x, -0xA20) for i, x in enumerate(FLOOR_X)],
            floor_age.change(1),
        ]),
        when(ARENA > IDLE, [call('lbz_layer_hammer_parts')]),
    ], label='update the hammer arena')


def _contact(c):
    core = V.obj_i
    hit = boss_hit(hit=[
        when(V.hit_request.eq(core) | V.homing_active, [V.obj_homing_hits.change(1)]),
        put('range', get('range') - 1), V.obj_boss_hp.change(-1), put('is_target', 0),
    ], defeated=get('range').eq(0), defeat=[
        put('state', BURST), put('timer', 63), put('dy', 0), V.score.change(1000),
        when(~V.s3k_char.eq(2), [V.obj_boss_defeated.set(1)]),
    ])
    return c['onKind'](BODY, [
        when(get('subtype').eq(0), [when(all_(get('state').eq(CHASE), get('cooldown').eq(0), touch(16, 16)), [
            when(c['attacking'](), [hit, when(get('range') > 0, [
                put('state', RECOIL), put('dx', 31), put('cooldown', 32), DARK.set(1 - DARK),
            ]), call('lbz_flash_hammer_palette')], else_=damage()),
        ])], else_=[when(all_(get('subtype') > 1, get('state') < DEBRIS, touch(4, 4)), damage())]),
    ]) if _groups(c) else []


def _drop_sign():
    return procedure('lbz_drop_arena_sign', [
        ARENA.set(CLEAR), call('s3k_act_clear'),
    ], label='start the end sign')


def _procedures(c):
    if not _groups(c):
        return []
    return [_reset(c), _find_box(c), _hide_upper(c), _release_box(), _box_parts(), _start_body(), _body_tick(), _crown(),
            _place_link(), _link_motion(), _arms(), _blast_tick(), _palette(c), _arena_tick(c), _lower_floor(),
            _drop_sign(), _draw_parts(c)]


def _monitor_rows(c):
    return [n for n, row in enumerate(c['rows'], 1) if row['kind'] == 'monitor' and row.get('range') == 2]


_MONITORS = hidden_monitors(rows=_monitor_rows)


def _spin_sign(c):
    step = floor((get('subtype') + 1) / 2) % 12
    face = floor(step / 4)
    return [
        when((step % 4).eq(0), [put('frame', face + face.eq(2) + V.s3k_char.eq(2) * (face < 2))],
             else_=[put('frame', 3 + step % 4)]),
        _MONITORS['falling'](c),
    ]


_SIGN = end_sign(prefix='lbz_hammer', sign_x=lambda c: SIGN_X, apparent_act=True,
                 falling=_spin_sign, landed=_MONITORS['landed'])
_SIGN_OBJECTS = _SIGN['objects']
HANDOFF = V.lbz_hammer_handoff


def _tick(c):
    return for_act(c['acts'], 1, [when(V.mode.eq('play') & V.s3k_dead.eq(0), [call('lbz_update_hammer_arena')])]) if _groups(c) else []


def _restart(c):
    if not _groups(c):
        return []
    restart_lower = when(V.s3k_act.eq(2) & (HANDOFF > 0), [
        V.s3k_act_shown.set(2), list(act_bounds(c['view']['halfWidth']).values()),
    ]) if c['both'] else []
    return [restart_lower, when(V.s3k_act.eq(1) & (ARENA > IDLE), [
        when(~STORY, _restore_bounds()), V.obj_boss_hp.set(0), V.obj_boss_started.set(0), V.obj_boss_defeated.set(0),
    ]), call('lbz_reset_hammers'), _MONITORS['reset'](c)]


def _stage_state(c):
    names = ('lbz_hammer_arena', 'lbz_hammer_sign_x', 'lbz_hammer_carried', 'lbz_hammer_release',
             'lbz_hammer_box_x', 'lbz_hammer_box_y', 'lbz_hammer_handoff', 'lbz_fg_signal')
    return {name: 0 for name in names}


def _results_gate(c):
    # Obj_LevelResultsCreate raises Events_fg_5 after the actor has grounded and the results own the controls
    return all_(V.s3k_transition_state.eq(2), V.s3k_transition_lock.eq(1), V.s3k_dead.eq(0), HANDOFF.eq(1))


def _remember_sign(c):
    if not c['both']:
        return []
    return when(all_(V.s3k_act.eq(1), V.s3k_transition_state.eq(2), V.s3k_transition_lock.eq(1), HANDOFF.eq(0)), [
        V.s3k_transition_sign_x.set(get('x', V.s3k_transition_sign_row) + SHIFT[0]),
        V.s3k_transition_sign_y.set(get('y', V.s3k_transition_sign_row)), HANDOFF.set(1),
        _save_bounds(),
    ])


def _landed_sign(c):
    if not c['both']:
        return []
    slot = V.s3k_transition_sign_row
    # the scaffold has already shifted both players and loaded the act 2 row range
    return when(HANDOFF.eq(1), [
        *_restore_bounds(), V.s3k_cam_min_x.change(SHIFT[0]), V.s3k_cam_max_x.change(SHIFT[0]),
        *_sign_place(V.s3k_transition_sign_x, V.s3k_transition_sign_y, 3),
        when(slot > 0, [put('frame', V.s3k_char, slot), L.obj_slots.append(slot)]),
        when(V.obj_projectile_slot > 0, [L.obj_slots.append(V.obj_projectile_slot)]),
        V.s3k_transition_sign.set(3), HANDOFF.set(2),
    ])


def _results_done(c, clear):
    if not c['both']:
        return clear
    return when(HANDOFF.eq(2), [
        V.s3k_transition_state.set(3), V.s3k_transition_ticks.set(0), V.s3k_transition_lock.set(0),
        V.s3k_card_at.set(V.stage_ticks), V.s3k_act_shown.set(2), V.rings.set(0), V.s3k_timer_ticks.set(0),
        V.s3k_life_flags.set(0), V.obj_checkpoint_number.set(0), V.s3k_checkpoint_timer.set(0),
        V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), HANDOFF.set(3), broadcast('music_start'),
    ], else_=clear)


def _transition_tail(c):
    if not c['both']:
        return []
    return [_remember_sign(c), when(all_(HANDOFF.eq(3), V.s3k_transition_state.eq(3), V.s3k_transition_ticks > 120), [
        V.s3k_transition_state.set(0), V.s3k_transition_ticks.set(0), V.s3k_cam_ease.set(1), HANDOFF.set(0),
    ])]


def _play_tail(c):
    return for_act(c['acts'], 1, [when(ARENA > IDLE, level_bound(bound_left(), bound_right()))])


def _retained(row, rows):
    if row['kind'] == 'monitor':
        return row.get('range') == 2
    if row['kind'] == 'boss-explosion':
        return bool(row.get('parent')) and rows[row['parent'] - 1]['kind'] == BODY
    return row['kind'] in (UPPER, LOWER, PIECE, BODY)


NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {'sfx_boss_activate': 'boss-activate', 'sfx_signpost': 'signpost', 'sfx_ground_slide': 'ground-slide'}
SIGN_STATES = {10: 'signpost', 11: 'signpost-stub'}

family = {
    **_SIGN_OBJECTS,
    'kinds': {196: UPPER, 197: LOWER, 201: BODY}, 'retained': _retained, 'initRow': _init_row, 'childRows': _child_rows,
    'homeResets': lambda c: when(c['rowIs']('monitor') & get('range').eq(2), _visible(V.obj_i, 0)),
    'declarationsAfterSprings': _declarations, 'proceduresAfterContacts': _procedures, 'afterWindow': _tick,
    'enemyContact': _contact, 'resetTail': lambda c: [call('lbz_reset_hammers')] if _groups(c) else [],
    'respawnTail': lambda c: [_SIGN_OBJECTS['respawnTail'](c), _restart(c), HANDOFF.set(0)],
}

game = {
    'stageState': _stage_state, 'stageStart': lambda c: [HANDOFF.set(0)], 'playTail': _play_tail,
    'actClear': _SIGN['game']['actClear'], 'transitionSign': _SIGN['game']['transitionSign'],
    'resultsDone': _results_done, 'transitionTail': _transition_tail,
    'handoffGate': _results_gate, 'afterSwap': _landed_sign, 'apparentAct': True,
}
