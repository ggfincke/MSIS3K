# zones/doomsday/shots.py
# launch staggered missiles, steer them back toward sonic and fire both robot spreads

from engine.core.animate import RANDOM_RESEED
from engine.core.blocks import (
    L, V, abs_, broadcast, call, clamp, declare, floor, list_, procedure, receive, repeat, until, when,
)
from engine.core.tables import read_table
from engine.objects.rows import get, put

POOLS = [('seeker', 3, 10), ('shell', 6, 36), ('barrage', 8, 37)]
GUNS = read_table('zones/doomsday/assets/tables/shots.json', 'GUNS', tuple, 3)
X, Y, SLOT = V.ddz_hull_x, V.ddz_hull_y, V.ddz_slot
# createchild6 copies the hull's whole pixels. native y runs down, so its floor is negated twice
WHOLE_X, WHOLE_Y = floor(X), 0 - floor(0 - Y)
AGE, TURN = V.ddz_age, V.ddz_turn
TIMER, ANGLE = get('timer'), get('state')
# the launch tick only sets up a seeker or an upper rocket. both flight loops run on that tick too, so placement is two counts on
SETUP_TICKS = 2
LAUNCH_TICKS = 44
# loc_81890 puts the launcher just after obj_declevstartxgradual. opening 256 px at a quarter pixel
# of acceleration frees slot 1 on its 47th tick, before the launcher runs but after the guns
OPEN_AGE = 144 + 46
OPEN_TICKS = 47
LOWER_LAUNCH_TICKS = 5
UPPER_LAUNCH_TICKS = 17
# the rescue clock starts here on the tick the robot loses its last hit
CLOSING = -1000
# a new salvo can need a spent missile's row while it still shows. no rocket flies until the ship is long gone, so
# the first three rocket rows show it instead. active 2 marks a spent shot, which only draws
SPENT_ROWS = 9

# dynamic_object_ram slots 11..90 during the ship fight: slot 1 is ahead of the launcher (slot 2),
# and 3..80 hold later shells, seekers, flames, smoke, explosion controllers and blasts in dynamic slot order
RACK_SLOTS = 80
GRADUAL, LAUNCHER, FLAME, SMOKE, CONTROL, BLAST, WAIT, GONE, WRECK, WRECK_BURST, WRECK_PUFF = range(-1, -12, -1)
RACK_LIVES = {
    GRADUAL: OPEN_TICKS, SMOKE: 21, CONTROL: 11, BLAST: 23, WAIT: 5, GONE: 1,
    WRECK: 290, WRECK_BURST: 25, WRECK_PUFF: 23,
}
RACK, NOW, WHO, FREE, LAST = L.ddz_rack, V.ddz_rack_now, V.ddz_rack_who, V.ddz_rack_free, V.ddz_rack_last
RACK_COLUMNS = ('x', 'y', 'vx', 'vy', 'age', 'link')


def explosion(event='sfx_explode'):
    # keep the last projectile pass after the death cue even if this sound already ran earlier in the frame
    return when(V.s3k_dead > 0, [broadcast(event + '_after_death')], else_=[broadcast(event)])


def _of(name, slot=NOW):
    return L['ddz_rack_' + name][slot]


def _set(name, value, slot=NOW):
    return L['ddz_rack_' + name].replace(slot, value)


def _become(who):
    return [RACK.replace(NOW, who), _set('age', 0)]


def _lowest():
    return FREE.set(RACK.index_of(0))


def _place(who, **values):
    return when(FREE > 0, [
        RACK.replace(FREE, who), [_set(name, value, FREE) for name, value in ({'age': 0} | values).items()],
        when(FREE > LAST, [LAST.set(FREE)]),
    ])


def _place_after(who, **values):
    return [call('ddz_rack_after'), _place(who, **values)]


def _drop_slot(row):
    return when(L.obj_slots.index_of(row) > 0, [L.obj_slots.remove(L.obj_slots.index_of(row))])


def _seeker_in_view():
    # render_sprites tests canonical 320x224 bounds +/-24 px for objdat_ddzmissile, not the widened port viewport
    return (in_span(floor(get('x')) - floor(V.ddz_left), -24, 368)
            & in_span(floor(0 - get('y')) - floor(V.ddz_top), -24, 272))


def seeker_high(timer):
    # loc_820f8 raises the missile and its flame on the last straight tick
    return ~(timer < LAUNCH_TICKS)


def draw_passes(c):
    row = V.obj_row
    is_row = c['rowIs']
    timer = get('timer', row)
    returning = is_row('seeker', index=row) & seeker_high(timer)
    # a spent missile keeps its last priority in state
    spent = get('active', row).eq(2)
    high = is_row('shell', index=row) | returning | (spent & get('state', row))
    # both spreads start behind the arm. upper rockets wait until timer 1 so only their propeller shows at 0
    barrage = is_row('barrage', index=row) & ~spent
    lower = get('frame', row).eq(37)
    upper_wait = barrage & ~lower & (timer < 1)
    # the wide camera sees layout rows before the native loader does. a negative timer still draws a struck missile
    waiting = is_row('missile', 'asteroid', index=row) & timer.eq(0)
    launching = barrage & ((lower & (timer < LOWER_LAUNCH_TICKS)) | (~lower & (timer < UPPER_LAUNCH_TICKS)))
    front = barrage & lower & ~(timer < LOWER_LAUNCH_TICKS)
    return {
        'condition': ~waiting & ~upper_wait & V.obj_draw_pass.eq(high + 2 * front - launching),
        'before': [
            receive('ddz_launch_draw', 'ddz_launch_render', [
                when(V.obj_boss_phase > 5, [V.obj_draw_pass.set(-1), call('s3k_objects_draw')]),
            ]),
        ],
        'after': [
            receive('ddz_shots_draw', 'ddz_shots_render', [
                when((V.obj_boss_phase > 1) & (V.obj_boss_phase < 4), [V.obj_draw_pass.set(1), call('s3k_objects_draw')]),
            ]),
            receive('ddz_barrage_draw', 'boss_bubble_front_render', [
                when(V.obj_boss_phase > 5, [V.obj_draw_pass.set(2), call('s3k_objects_draw')]),
            ]),
        ],
    }


def declarations(c):
    # word_824d4 has four spreads selected by the launch frame. byte_82d08 and word_82cb6 hold the horizontal
    # barrel offset and shell speed for eight directions from down through right. vertical is two entries on
    fan = read_table('zones/doomsday/assets/tables/shots.json', 'FAN', tuple, 16)
    barrel = read_table('zones/doomsday/assets/tables/shots.json', 'BARREL', list, 8)
    speeds = read_table('zones/doomsday/assets/tables/shots.json', 'SHELL_SPEED', tuple, 8)
    # loc_82abc doubles each 8.8 sine word into a seeker's speed
    sine = read_table('zones/doomsday/assets/tables/chase.json', 'SINE', list, 256)
    offsets = read_table('zones/doomsday/assets/tables/world.json', 'FLAME_OFFSETS', list, 8)
    return [
        list_('ddz_heading', [n / 128 for n in sine]),
        list_('ddz_fan', [n / 8 for n in fan]),
        list_('ddz_barrel', barrel.copy()),
        list_('ddz_shell_speed', [n / 256 for n in speeds]),
        list_('ddz_flame_dx', offsets.copy()),
        list_('ddz_rack', []), *(list_('ddz_rack_' + name, []) for name in RACK_COLUMNS),
        list_('ddz_rack_lives', [RACK_LIVES.get(0 - i, -9) for i in range(1, 0 - WRECK_PUFF + 1)]),
        declare('ddz_rack_now'), declare('ddz_rack_who'), declare('ddz_rack_free'), declare('ddz_rack_last'),
        declare('ddz_tube_x'), declare('ddz_tube_y'),
        declare('ddz_gun_dx'), declare('ddz_gun_dy'),
    ]


def reset():
    lists = [RACK, *(L['ddz_rack_' + name] for name in RACK_COLUMNS)]
    return [
        LAST.set(0), V.ddz_tube_x.set(0), V.ddz_tube_y.set(0),
        [entries.clear() for entries in lists], repeat(RACK_SLOTS, [entries.append(0) for entries in lists]),
    ]


def _arm(x, y, frame, delay=0):
    return [
        put('active', 1, SLOT), put('visible', 1, SLOT), put('x', x, SLOT), put('y', y, SLOT),
        put('frame', frame, SLOT), put('timer', delay, SLOT), put('state', 0, SLOT),
    ]


def _seekers(first):
    # loc_81fb0 allocates three missiles from the start of object ram; if slot 1 is free, the first missile
    # lands ahead of the launcher (slot 2) and waits until the next tick to run its setup turn
    return [
        SLOT.set(first),
        repeat(3, [
            _lowest(),
            when(FREE > 0, [
                _arm(WHOLE_X + 216, WHOLE_Y - 128, 10, -SETUP_TICKS - 16 * (SLOT - first)),
                put('visible', 0, SLOT), put('vx', 0, SLOT), _drop_slot(SLOT),
                _place(SLOT), V.ddz_salvo.change(1),
            ]),
            SLOT.change(1),
        ]),
        when(V.ddz_salvo.eq(3), [broadcast('sfx_tube_launcher')]),
    ]


def _barrel(i, name):
    # aim is in degrees and turns the other way from the source's direction number
    direction = 0 - V['ddz_aim_' + str(i)] / 45
    return L[name][direction % 8 + 1], 0 - L[name][(direction + 2) % 8 + 1]


def muzzle(i, x=WHOLE_X, y=WHOLE_Y):
    # sub_82cd6 leaves each gun 8 px along its barrel, or 8 px on both axes for a diagonal
    (dx, dy), (barrel_x, barrel_y) = GUNS[i], _barrel(i, 'ddz_barrel')
    return x + dx + barrel_x, y + dy + barrel_y


def _pick_shell(first, interpolated):
    # pick any inactive shell row first, then one already off the rack (spent or drifting in the wider view),
    # and only drop an active rack entry if all six rows are live at once so no row ever runs twice
    pick = V.ddz_turn
    return [
        SLOT.set(0), pick.set(first),
        repeat(6, [when(SLOT.eq(0) & get('active', pick).eq(0), [SLOT.set(pick)]), pick.change(1)]),
        when(SLOT.eq(0), [
            pick.set(first),
            repeat(6, [when(SLOT.eq(0) & RACK.index_of(pick).eq(0), [SLOT.set(pick)]), pick.change(1)]),
        ]),
        when(SLOT.eq(0), [
            SLOT.set(first),
            when(RACK.index_of(SLOT) > 0, [RACK.replace(RACK.index_of(SLOT), 0)]),
        ]),
        # a full pool can reclaim a row drawn on the last tick, even within the blend distance
        L.hfr_prev_tick.replace(SLOT, -1) if interpolated else [],
    ]


def _cannons(first):
    # loc_81856 spawns obj_declevstartxgradual and loc_81f94 at age 144 before the guns fire; loc_818b4
    # spawns the breakup controller ahead of the guns on the defeat tick. a shell leaves from the gun's
    # last position, reads its direction after the gun turns, and runs on the firing tick too
    fire, launch = [], []
    for i in range(len(GUNS)):
        ready = ((AGE - 144) % 97).eq(i * 16)
        vx, vy = _barrel(i, 'ddz_shell_speed')
        fire.append(when(ready, [call('ddz_pick_shell'), _arm(*muzzle(i), 36)]))
        launch.append(when(ready, [put('vx', vx, SLOT), put('vy', vy, SLOT)]))
    return [
        when(AGE.eq(144), [
            RACK.replace(1, GRADUAL), _set('age', 0, 1),
            RACK.replace(2, LAUNCHER), _set('age', 0, 2),
            LAST.set(2), V.ddz_tube_x.set(WHOLE_X + 216), V.ddz_tube_y.set(WHOLE_Y - 128),
        ]),
        when(V.obj_boss_hp.eq(0) & V.ddz_cool.eq(31), [_lowest(), _place(WRECK)]),
        when(AGE > 143, [
            SLOT.set(0), fire,
            when(SLOT > 0, [
                _lowest(),
                when(FREE > 0, [_place(SLOT)], else_=[put('active', 0, SLOT), put('visible', 0, SLOT)]),
            ]),
        ]),
        when((V.stage_ticks % 16).eq(0), aim()), when(AGE > 143, launch),
    ]


def _bearing(x, y):
    # sub_8622c turns whole pixel distances into a 256 step angle using a ratio of 32, not a true arctangent.
    # zero points down and 64 points right
    dx, dy = V.ddz_gun_dx, V.ddz_gun_dy
    return [
        dx.set(floor(V.player_x) - x), dy.set(floor(0 - V.player_y) + y), TURN.set(1 - 2 * (dx * dy < 0)),
        when(abs_(dx) > abs_(dy), [
            TURN.set(64 + 128 * (dx < 0) - TURN * floor(abs_(32 * dy / dx))),
        ], else_=[TURN.set(128 * (dy < 0) + TURN * floor(abs_(32 * dx / dy)))]),
    ]


def aim():
    # loc_81e82 only sets a gun up, so its first turn still aims from the hull. sub_82cd6 moves it out after that
    turns = []
    for i in range(len(GUNS)):
        x, y = muzzle(i, 0, 0)
        turns.append([
            *_bearing(WHOLE_X + x * (AGE > 1), WHOLE_Y + y * (AGE > 1)),
            V['ddz_aim_' + str(i)].set(-45 * (floor((TURN + 16) / 32) % 8)),
        ])
    return turns


def _barrage(first):
    n = (SLOT - first) % 4
    return [
        SLOT.set(first + 4 * (V.ddz_spread % 2)), V.ddz_spread.change(1),
        when(floor(0 - V.player_y) + WHOLE_Y > 104, [
            broadcast('sfx_boss_projectile'),
            repeat(4, [
                _arm(WHOLE_X + 82, WHOLE_Y - 90, 37), put('vx', 2, SLOT), put('vy', -2, SLOT),
                put('state', LOWER_LAUNCH_TICKS + n * 16, SLOT), call('ddz_reserve_rocket'), SLOT.change(1),
            ]),
        ], else_=[
            repeat(4, [
                _arm(X + 32, Y - 32, 49, -SETUP_TICKS - 16 * n), put('visible', 0, SLOT),
                put('vx', 4, SLOT), put('vy', L.ddz_fan[1 + floor(V.stage_ticks / 8) % 4 * 4 + n], SLOT),
                call('ddz_reserve_rocket'), SLOT.change(1),
            ]),
        ]),
    ]


def _admit_slot():
    return when(L.obj_slots.index_of(V.obj_i).eq(0), [L.obj_slots.append(V.obj_i)])


def _fly(first, count, step, shows):
    # the boss runs these after its own move, as the original's later slots do. objects_motion has already listed
    # this tick's rows by then, so add a row once on the tick it first shows
    admit = [when(rows.index_of(V.obj_i).eq(0), [rows.append(V.obj_i)]) for rows in (L.obj_slots, L.obj_nearby)]
    return [
        V.obj_i.set(first), repeat(count, [
            when(get('active').eq(1), [put('timer', TIMER + 1), step, when(shows, admit)]), V.obj_i.change(1),
        ]),
    ]


def _column(x=None):
    # load_sprites saw the view before this move. during a fall the step stays set while the view stops
    return floor((get('x') if x is None else x) / 128) - floor((V.camera_native_x - 160) / 128)


def _gone():
    # sprite_checkdelete drops a shot over four 128 px columns past last tick's view or one behind it, so it cannot
    # drift back in. one behind stays until it also leaves the wider display
    column = _column()
    return (column > 4) | ((column < -1) & (get('x') < V.ddz_left - 176))


def _off_rows():
    # sprite_checkdeletexy also measures the whole pixels down from the view. upper rockets skip this test
    return abs_(floor(0 - get('y')) - V.ddz_top - 128) > 256


def _retire():
    # loc_82b84 holds the missile under wait_draw for four ticks (freed on the fifth) and spawns a subtype-6
    # boss explosion controller after this slot whose three blasts draw and play sfx_explode
    body = V.obj_i + SPENT_ROWS
    return [
        put('x', get('x'), body), put('y', get('y'), body), put('frame', get('frame'), body),
        put('state', seeker_high(TIMER), body), put('timer', -4, body), put('visible', 1, body),
        put('active', 2, body), L.obj_slots.append(body),
        put('active', 0), _drop_slot(V.obj_i), V.ddz_salvo.change(-1),
        _become(WAIT), _set('vy', ANGLE),
        _place_after(CONTROL, x=floor(get('x')), y=0 - floor(0 - get('y'))),
    ]


def _home():
    # each missile veers its own way for 32 ticks, then turns two steps toward sonic on three ticks in four
    return [
        when(TIMER < 77, [
            TURN.set(4 - 2 * get('range') - 2 * get('range').eq(2)),
        ], else_=[
            when((V.stage_ticks % 4).eq(0), [TURN.set(0)], else_=[
                _bearing(floor(get('x')), 0 - floor(0 - get('y'))),
                TURN.set(4 * ((TURN - ANGLE) % 256 < 128) - 2),
            ]),
        ]),
        put('state', (ANGLE + TURN) % 256), put('frame', 8 + floor((ANGLE + 16) / 32) % 8),
        put('x', get('x') + L.ddz_heading[ANGLE + 1]),
        put('y', get('y') - L.ddz_heading[(ANGLE + 64) % 256 + 1]),
    ]


def _rack_seeker():
    # word_82bb4 measures from the cockpit child at (+192, -75), not from the hull.
    # sub_82b06 reads render_flags bit 7 from last tick's render_sprites, kept in vx after each drawn tick
    cockpit = (in_span(floor(get('x')) - WHOLE_X, 192, 56)
               & in_span(floor(0 - get('y')) + WHOLE_Y, 75 - 44, 24))
    axis = get('frame') % 4
    width = 28 + 8 * axis.eq(2) - 4 * axis.eq(0)
    height = 28 + 8 * axis.eq(0) - 4 * axis.eq(2)
    launcher_dead = ~RACK[2].eq(LAUNCHER)
    drop_unborn = [put('active', 0), _drop_slot(V.obj_i), V.ddz_salvo.change(-1), _become(GONE), _set('vy', ANGLE)]
    return [
        put('timer', TIMER + 1),
        when(TIMER < 1, [
            when(TIMER.eq(-1 - 16 * get('range')), [
                # obj_ddzmissile creates its flame child on its first turn, then loc_82014 checks the launcher
                _place_after(FLAME, x=0, y=0, vx=WHO, link=NOW),
            ], else_=[
                # loc_82060 tracks the launcher's last updated coordinates and arms rising at timer 0
                put('x', V.ddz_tube_x), put('y', V.ddz_tube_y), put('vx', 0),
                when(TIMER.eq(0), [put('state', 64), put('frame', 10)]),
            ]),
            when(launcher_dead, drop_unborn),
        ], else_=[
            when(TIMER < 13, [
                # loc_8209e rises straight and lets child_draw_sprite drop it if the launcher is gone
                put('x', get('x') + 2), put('y', V.ddz_tube_y),
                when(launcher_dead, drop_unborn, else_=[
                    put('visible', 1), when(TIMER.eq(1), [_admit_slot()]),
                    when(_seeker_in_view(), [put('vx', 1)], else_=[put('vx', 0)]),
                ]),
            ], else_=[
                put('visible', 1),
                when(TIMER < LAUNCH_TICKS + 1, [put('x', get('x') + 2)], else_=_home()),
                when(~V.ddz_fall, [
                    when(cockpit & V.ddz_cool.eq(0) & (V.obj_boss_hp > 0) & get('vx').eq(1), [
                        call('ddz_retire_missile'), V.obj_boss_hp.change(-1), V.ddz_cool.set(32),
                    ], else_=[
                        when(V.ddz_stun.eq(0) & in_range(width, height), [
                            call('ddz_retire_missile'), V.ddz_stun.set(89),
                        ], else_=[when(launcher_dead, [call('ddz_retire_missile')])]),
                    ]),
                ]),
                when(get('active').eq(1), [when(_seeker_in_view(), [put('vx', 1)], else_=[put('vx', 0)])]),
            ]),
        ]),
    ]


def _rack_shell():
    # loc_81f26 moves, runs sub_82be4 (breakup delete before sonic hit, both gated on super), then sprite_checkdeletexy
    column = _column()
    return [
        put('timer', TIMER + 1), *_move(), when(TIMER.eq(1), [_admit_slot()]),
        when(~V.ddz_fall, [
            when(V.obj_boss_phase.eq(3), [
                put('active', 2), _become(GONE),
            ], else_=[
                when(V.ddz_stun.eq(0) & in_range(16, 16), [
                    explosion(), put('active', 2), _become(GONE), V.ddz_stun.set(59),
                ]),
            ]),
        ]),
        when((column > 4) | _off_rows(), [
            put('active', 0), when(RACK[NOW].eq(WHO), _become(GONE)),
        ], else_=[
            when(column < -1, [
                when(RACK[NOW].eq(WHO), _become(GONE)),
                when(get('active').eq(1) & ~(get('x') < V.ddz_left - 176), [put('state', 1)], else_=[put('active', 0)]),
            ]),
        ]),
    ]


def _rack_smoke():
    # loc_8218e inherits the flame's pre-refresh position and moves opposite its parent missile's heading
    parent, row = _of('link'), _of('vx')
    ang = V.ddz_turn
    return [
        when(RACK[parent].eq(row), [ang.set(get('state', row))], else_=[ang.set(_of('vy', parent))]),
        _place_after(SMOKE, x=_of('x'), y=_of('y'),
                     vx=0 - L.ddz_heading[ang + 1] / 2, vy=L.ddz_heading[(ang + 64) % 256 + 1] / 2),
    ]


def _rack_blast():
    # sub_83e84 uses random_number's new low word for x and old high word for y, reseeding an empty seed first
    return [
        call('ddz_rack_after'),
        when(FREE > 0, [
            when((V.s3k_rng_seed % 65536).eq(0), [V.s3k_rng_seed.set(RANDOM_RESEED)]),
            TURN.set(floor(V.s3k_rng_seed / 65536)), call('s3k_random_number'),
            _place(BLAST, x=_of('x') + V.s3k_rng_word % 32 - 16, y=_of('y') - TURN % 32 + 16),
        ]),
    ]


def _flame_turn():
    # loc_82160 spawns smoke before refreshing position or noticing a retired parent. age 1 is the launch tick
    # when the parent's x_pos is still 0 in the original, so the flame keeps x = 0 until the next tick
    parent, row, age = _of('link'), _of('vx'), _of('age')
    direction = floor((get('state', row) + 16) / 32) % 8
    return [
        when((V.stage_ticks % 8).eq(0), [call('ddz_rack_smoke')]),
        when(RACK[parent].eq(row), [
            when((age > 1) & ((V.stage_ticks % 4) < 2), [
                _set('x', floor(get('x', row)) - L.ddz_flame_dx[direction + 1]),
                _set('y', 0 - floor(0 - get('y', row)) + L.ddz_flame_dx[(direction + 2) % 8 + 1]),
            ]),
        ], else_=_become(GONE)),
    ]


def _rack_piece():
    age = _of('age')
    col = _column(_of('x'))
    return [
        _set('age', age + 1),
        when(WHO.eq(LAUNCHER), [
            # loc_81f94 updates its position, relaunches on an empty rack ahead of it, then checks the boss
            V.ddz_tube_x.set(WHOLE_X + 216), V.ddz_tube_y.set(WHOLE_Y - 128),
            when(V.ddz_salvo.eq(0) & ~(floor(V.player_x) < X + 216), [call('ddz_launch_seekers')]),
            when(V.obj_boss_phase.eq(3), _become(GONE)),
        ]),
        when(WHO.eq(FLAME), _flame_turn()),
        when(WHO.eq(SMOKE), [
            when(_of('age') < 21, [
                _set('x', _of('x') + _of('vx')), _set('y', _of('y') + _of('vy')),
                # sprite_onscreen_test frees the slot immediately on the same tick
                when((col < -1) | (col > 4), [RACK.replace(NOW, 0)]),
            ]),
        ]),
        when(WHO.eq(CONTROL) & (_of('age') % 3).eq(1) & (_of('age') < 10), [call('ddz_rack_blast')]),
        when(WHO.eq(BLAST) & _of('age').eq(1), [explosion()]),
        # loc_82e9a requests the sound on its own turn, either side of the launcher
        when(WHO.eq(WRECK) & (age % 32).eq(1) & (age < 290), [
            explosion('sfx_boss_explosion'), _lowest(), _place(WRECK_BURST),
        ]),
        when(WHO.eq(WRECK_BURST) & (_of('age') < 25), [_lowest(), _place(WRECK_PUFF)]),
        when((RACK[NOW] < 0) & _of('age').eq(L.ddz_rack_lives[0 - RACK[NOW]]), [RACK.replace(NOW, 0)]),
    ]


def procedures(first, *, interpolated):
    return [
        procedure('ddz_launch_seekers', _seekers(first), label='launch three homing missiles',
                  comment='Allocate from the start of the ship rack. If slot 1 is free, the first missile lands '
                          'ahead of the launcher and runs its first turn on the next tick.'),
        procedure('ddz_pick_shell', _pick_shell(first + 3, interpolated), label='pick a free shell row',
                  comment='A reused row starts at the gun even if the last shot ended close enough to blend.'),
        procedure('ddz_cannons', _cannons(first + 3), label='aim and fire the deck guns',
                  comment='The guns track Sonic every 16 ticks, including while the ship flies in.'),
        procedure('ddz_launch_barrage', _barrage(first + 9), label='fire above or below the robot',
                  comment='Shots leave from a whole pixel. Lower shots pass in front on tick 5 and can hit Sonic '
                          'from tick 6, even during stun.'),
        procedure('ddz_retire_missile', _retire(), label='retire a homing missile',
                  comment='A flying missile stays drawn for four ticks under wait_draw and spawns a subtype-6 '
                          'explosion controller whose three blasts play sfx_explode.'),
        procedure('ddz_rack_after', [
            FREE.set(NOW + 1), until((FREE > RACK_SLOTS) | RACK[FREE].eq(0), [FREE.change(1)]),
            when(FREE > RACK_SLOTS, [FREE.set(0)]),
        ], label='find a ship slot after this one'),
        procedure('ddz_rack_seeker', _rack_seeker(), label='step a homing missile'),
        procedure('ddz_rack_shell', _rack_shell(), label='step a deck shell'),
        procedure('ddz_rack_smoke', _rack_smoke(), label='spawn missile exhaust smoke'),
        procedure('ddz_rack_blast', _rack_blast(), label='spawn a missile explosion burst'),
        procedure('ddz_rack_piece', _rack_piece(), label='step a non-row ship slot'),
        procedure('ddz_fly_missiles', [
            # shells first, then the missiles in the borrowed rocket rows. anything spent below waits for the next tick
            V.obj_i.set(first + 3), repeat(SPENT_ROWS, [
                when(get('active').eq(2), [
                    put('timer', TIMER + 1), when(TIMER > 0, [put('active', 0), _drop_slot(V.obj_i)]),
                ]),
                V.obj_i.change(1),
            ]),
            # shells past the native left edge keep drifting off the wider viewport without holding a rack slot
            V.obj_i.set(first + 3), repeat(6, [
                when(get('active').eq(1) & get('state').eq(1), [
                    put('timer', TIMER + 1), *_move(),
                    when((get('x') < V.ddz_left - 176) | _off_rows(), [put('active', 0)], else_=[
                        when(V.obj_boss_phase.eq(3) & ~V.ddz_fall, [put('active', 2)]),
                    ]),
                ]),
                V.obj_i.change(1),
            ]),
            NOW.set(1), until(NOW > LAST, [
                WHO.set(RACK[NOW]),
                when(WHO > 0, [
                    V.obj_i.set(WHO),
                    when(WHO < first + 3, [call('ddz_rack_seeker')], else_=[call('ddz_rack_shell')]),
                ], else_=[when(WHO < 0, [call('ddz_rack_piece')])]),
                NOW.change(1),
            ]),
            until((LAST < 1) | ~RACK[LAST].eq(0), [LAST.change(-1)]),
        ], label='move the missiles and shells',
                  comment='Walk ship weapon slots in dynamic object order: slot 1 ahead of the launcher, '
                          'slot 2 for the launcher, and later shells, seekers and children after it.'),
        procedure('ddz_fly_rockets', _fly(first + 9, 8, _spread(), get('visible').eq(1) & (TIMER < 2)),
                  label='move the rockets'),
    ]


def _move():
    return [put('x', get('x') + get('vx')), put('y', get('y') + get('vy'))]


def _spread():
    return [
        # loc_824f4 places an upper rocket on tick 0. its propeller shows at once, the rocket and flame on tick 1
        when(TIMER.eq(0), [
            put('x', WHOLE_X + 32), put('y', WHOLE_Y - 32), put('visible', 1), broadcast('sfx_tube_launcher'),
        ]),
        when(TIMER > 0, [
            when(ANGLE.eq(0), [
                put('frame', 49 + floor((TIMER + 1) / 2) % 2),
                when(TIMER > UPPER_LAUNCH_TICKS, [put('vx', get('vx') - 0.125), put('y', get('y') + get('vy'))]),
            ], else_=[when(TIMER > ANGLE, [
                put('vx', get('vx') - 0.25), when(get('vy') < 0, [put('vy', get('vy') + 0.125)]),
            ]), put('y', get('y') + get('vy'))]),
            put('x', get('x') + get('vx') + V.ddz_step),
            # sub_82c28 tests sonic before the beaten robot, so a waiting rocket still launches and has one tick to hit.
            # loc_82606 drops a lower one that is still behind the arm
            when(_gone() | (ANGLE > 0) & _off_rows() | V.obj_boss_phase.eq(7) & (
                (AGE > CLOSING) & (TIMER > 1) | (ANGLE > 0) & (TIMER < LOWER_LAUNCH_TICKS + 1)
            ), [put('active', 0)]),
        ]),
    ]


def in_span(distance, start, size):
    # check_inmyrange counts the first pixel of a span but not the one past its end. distance is a whole number
    return abs_(distance - (start + (size - 1) / 2)) < size / 2


def in_range(half_width, half_height, center=0.5):
    # position words drop their fraction before subtracting. deltas are row minus sonic with native y down,
    # so the half pixel counts the row's left and top edges and leaves out its right and bottom ones
    dx = floor(get('x')) - floor(V.player_x)
    dy = floor(0 - get('y')) - floor(0 - V.player_y)
    return (abs_(dx - 0.5) < half_width) & (abs_(dy - center) < half_height)


def contact(is_kind):
    # ship seekers and shells test sonic in dynamic slot order inside ddz_fly_missiles; only robot rockets stay here
    barrage = is_kind('barrage') & get('active').eq(1) & (~get('frame').eq(37) | (TIMER > LOWER_LAUNCH_TICKS))
    return [
        when(barrage & (TIMER > 0), [when(in_range(16, 16), [
            put('active', 0), V.ddz_stun.set(89), V.ddz_scroll.change(-3), clamp('ddz_scroll', 1, 8),
        ])]),
    ]
