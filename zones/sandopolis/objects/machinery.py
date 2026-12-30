# zones/sandopolis/objects/machinery.py
# move the shared switch channels, tracked rocks, suspended platforms and crumbling masonry

from engine.core.blocks import L, V, abs_, block, broadcast, call, floor, held, list_, when
from engine.core.tables import read_table
from engine.objects.kinds import oscillator
from engine.objects.rows import damage, get, hit_request, near, put
from engine.objects.runtime import over_top
from engine.objects.terrain import object_sensor
from engine.player import knuckles
from engine.player.characters import source_radius
from engine.player.sidekick import passing
from engine.player.tails import ANIM as TAILS_ANIM
from zones.sandopolis.objects import traversal

X, Y = get('home_x'), get('home_y')
SUB, PART, FACE = get('subtype'), get('range'), get('flip')
STATE, TIME = get('state'), get('timer')
CHANNEL = SUB % 16 + 1
GATE = L.soz_gate[CHANNEL]
TICK = V.stage_ticks
ROW = V.obj_platform_row
STAMP = TICK + V.s3k_contact_stamp
GRAVITY = 56 / 256

OSC_0A = oscillator(2, 0x20)
OSC_16 = oscillator(8, 8)
OSC_1A = oscillator(8, 0x40)
OSC_1E = oscillator(4, 0x40)
OSC_3A = oscillator(2, 0x40)


def declarations(c):
    # SOZRockRideInfo alternates downward and horizontal stops. minus one ends the ride
    paths = read_table('zones/sandopolis/assets/tables/objects-machinery.json', 'TRACKS', list, 11)
    tracks = [value for path in paths for value in path + [-1] * (6 - len(path))]
    return [
        list_('soz_tracks', tracks),
        list_('soz_osc_0a', OSC_0A),
        list_('soz_osc_16', OSC_16),
        list_('soz_osc_1a', OSC_1A),
        list_('soz_osc_1e', OSC_1E),
        list_('soz_osc_3a', OSC_3A),
        *[list_('soz_' + field, [0] * 16) for field in ('gate', 'fast', 'saved_gate', 'saved_fast')],
    ]


def path_sides(c):
    # all placed Obj_SOZPathSwap triggers span y. seed each side on load and keep it current outside contact range
    def seed(field, x):
        return when(get(field).eq(0) | ~(abs_(x - X) < 64), [put(field, 1 + (floor(x) > X))])

    return c['onKind']('sand-path', [
        seed('state', V.player_x),
        when(passing(), [seed('timer', V.s3k_p2_player_x)], else_=[put('timer', 0), put('vy', 0)]),
    ])


def _cross_path(side, count):
    # sub_1D1E2 counts crossings on plane B independently. every second one changes priority only
    right = ~(V.player_x < X)
    across = floor(V.obj_player_dy) - (source_radius(True) - V.collision_radius)
    inside = ~(across < 0 - PART) & (across < PART) & (abs_(floor(V.player_x) - X) < 64)
    return [
        when(get(side).eq(0), [put(side, 1 + right)]),
        when(~get(side).eq(1 + right), [
            put(side, 1 + right),
            when(inside & ((SUB < 128) | V.grounded), _choose_plane(count, right)),
        ]),
    ]


def _choose_plane(count, right):
    return [
        when(right, [
            V.obj_path_plane.set(floor(SUB / 8) % 2), V.s3k_player_priority.set(floor(SUB / 32) % 2),
        ], else_=[
            V.obj_path_plane.set(floor(SUB / 16) % 2), V.s3k_player_priority.set(floor(SUB / 64) % 2),
        ]),
        when(FACE.eq(1), [
            when(V.s3k_collision_plane.eq(0), [put(count, 0)], else_=[
                put(count, 1 - get(count)),
                when(get(count).eq(1) & V.obj_path_plane.eq(0), [
                    # s3k_path_tick consumes this deferred change on the next movement step
                    V.s3k_collision_plane.set(0), V.s3k_path_changed.set(2), V.s3k_path_changes.change(1),
                ]),
            ]),
        ]),
    ]


def _rock():
    # loc_405d8 falls with $38 gravity to y_down > stop; loc_40654 slides +/-1 with sfx_BlockConveyor every 32 ticks
    stop = L.soz_tracks[SUB % 32 * 6 + STATE]
    # movesprite keeps the previous horizontal leg's velocity on the next fall
    direction = get('vx')
    return [
        when((STATE > 0) & (stop > 0), [
            when((STATE % 2).eq(1), [
                put('x', get('x') + direction),
                put('y', get('y') + get('vy')), put('vy', get('vy') - GRAVITY),
                when(floor(0 - get('y')) > stop, [
                    put('y', get('y') + floor(0 - get('y')) - stop), put('vy', 0), put('state', STATE + 1),
                    when(stop > 0, [put('vx', 1 - 2 * (get('x') > stop))]),
                ]),
            ], else_=[
                put('x', get('x') + direction),
                when((TICK % 32).eq(0), [broadcast('sfx_block_conveyor')]),
                when(~((stop - get('x')) * direction > 0), [put('state', STATE + 1)]),
            ]),
        ]),
    ]


def _beside(prefix=''):
    # SolidObject_cont counts a player touching the edge pixel as a side hit. the shared box needs an overlap
    return abs_(floor(V[prefix + 'player_x']) - get('x')).eq(get('width') + V.collision_radius)


def _save_rock_side():
    # loc_1E042 moves whole pixels & only stops a player past the edge pixel. count the steps the box cuts short
    away = V.vx * (V.player_x - get('x', ROW)) > 0
    keep = _edge_pixel() | _edge_pixel(1) | away
    # Sonic_NotRight retains Status_Push while coasting. save that bit above the fractional position before the stop
    coast = V.input_axis.eq(0) & (V.ground_speed * V.facing > 0)
    return when(get('state', ROW).eq(0), [
        put('range', 1 + coast + (V.player_x + V.vx * (1 - V.step_index / V.step_count)) % 1, ROW),
        put('vx', V.vx * keep, ROW), put('vy', V.ground_speed * keep, ROW),
    ])


def _right_rock_edge(c):
    # the box starts past the right edge pixel, where loc_1E042 still sets the push. _push_rock gives the speeds back
    level = abs_(c['wdy'](get('y', ROW) - V.player_y)) < 23
    fresh = V.grounded & V.step_index.eq(V.step_count) & V.s3k_push_side.eq(0)
    return when(_edge_pixel(1) & get('state', ROW).eq(0) & level & fresh, [
        _save_rock_side(), V.player_x.set(floor(V.player_x)),
        when(V.input_axis.eq(-1), [V.vx.set(0), V.ground_speed.set(0)]),
        V.s3k_push_side.set(-1),
    ])


def _push_rock():
    # sub_406e4: only while STATE == 0 (loc_406ae locks finished rocks), 1 px every 5 ticks, floor probe at y_radius $b
    # slopes can hold a player on the edge pixel w/o an overlap
    touching = _beside() & near(30, 23)
    walking = ~V.rolling & V.spin_charge.eq(0) & ((V.input_axis * V.obj_player_dx > 0) | ~(PART < 2))
    prior = V.obj_ax

    # loc_405AA saves each player's own Status_Push before both solids resolve & sub_406B4 moves the rock
    # store TICK + 2 so a fresh row's initial contact_tick (-1) or contact_face (0) never equals TICK + 1
    def touch(field, queue):
        return [
            prior.set(0 + get(field).eq(TICK + 1)), put(field, TICK + 2),
            when(prior.eq(1) & walking, [queue.set(V.facing * V.obj_i)]),
        ]

    return [
        # a waiting rock's range & speeds only hold what _save_rock_side left for this player
        when(PART > 0, [
            when(V.grounded & _beside(), [
                V.player_x.change(PART % 1), V.vx.set(get('vx')), V.ground_speed.set(get('vy')),
            ]),
            put('vx', 0), put('vy', 0),
        ]),
        when(STATE.eq(0) & touching & V.grounded & (V.facing * V.obj_player_dx > 0), [
            when(V.s3k_p2_pass, touch('contact_face', V.soz_rock_p2), else_=touch('contact_tick', V.soz_rock_p1)),
        ]),
        when(PART > 0, [put('range', 0)]),
    ]


def _find_floor(x, y, low, high):
    # FindFloor returns zero one pixel above the floor. the shared ray returns zero on its first solid pixel
    return [
        V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y - 1),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
        V.s3k_sensor_min.set(low), V.s3k_sensor_max.set(high), object_sensor(),
    ]


def _step_rock(direction, player_x):
    return [
        put('x', get('x') + direction), player_x.change(direction),
        put('timer', 4), broadcast('sfx_push_block'),
        *_find_floor(get('x') - 16 * direction, get('y') - 11, -32, 14),
        when(V.s3k_sensor_found, [put('y', get('y') - V.s3k_sensor_distance)], else_=[
            # FindFloor looks one block up. a wall taller than that lifts the rock to the block's top
            when(V.s3k_sensor_origin_inside, [put('y', get('y') + 17 + (11 - get('y')) % 16)], else_=[
                # a player killed on the rock this tick never collects the saved speeds
                put('state', 1), put('timer', 0), put('vx', 0), put('vy', 0),
            ]),
        ]),
    ]


def _wrap_dy(c, d):
    if not c['has'](2):
        return d
    return d - V.s3k_wrap_px * block('operator_round', {'NUM': d / V.s3k_wrap_px})


def _settle_rocks():
    # sub_406B4 advances at most one pusher per rock after both solids have resolved against its original x
    direction, done = V.obj_ax, V.obj_ay

    def settle(queue, player_x, alive, *, check_done=False):
        allowed = alive & STATE.eq(0)
        if check_done:
            allowed = allowed & ~V.obj_i.eq(done)
        return when(~queue.eq(0), [
            V.obj_i.set(abs_(queue)), direction.set(1 - 2 * (queue < 0)), queue.set(0),
            when(allowed, [
                *([done.set(V.obj_i)] if not check_done else []),
                when(TIME > 0, [put('timer', TIME - 1)], else_=_step_rock(direction, player_x)),
            ]),
        ])

    return [
        done.set(0),
        settle(V.soz_rock_p1, V.player_x, V.s3k_dead.eq(0)),
        settle(V.soz_rock_p2, V.s3k_p2_player_x, passing(), check_done=True),
    ]


def _settle_wall(c):
    # loc_40C80 clears the solid and both players' standing/push flags on the break tick, even if P2 skipped contacts
    def pushes(prefix=''):
        dy = _wrap_dy(c, get('y') - V[prefix + 'player_y'])
        return _beside(prefix) & (abs_(dy) < get('top') + V.collision_radius)

    # physics picked the push before the wall broke. both renderers & the cpu read the pose, not the flag
    def stop_push(prefix=''):
        pose, speed = V[prefix + 'player_pose'], V[prefix + 'ground_speed']
        anim = V[prefix + 'tails_anim']
        return when(pushes(prefix), [
            V[prefix + 's3k_push_side'].set(0),
            when(pose.eq('push'), [
                pose.set('idle'), when(abs_(speed) > 0.4, [pose.set('run')]), V[prefix + 's3k_push_ticks'].set(0),
                *([anim.set(TAILS_ANIM['idle']), when(~speed.eq(0), [
                       when(abs_(speed) * V.s3k_p2_s3k_speed_mul < 6, [anim.set(TAILS_ANIM['walk'])],
                            else_=[anim.set(TAILS_ANIM['run'])]),
                   ]),
                   V[prefix + 'tails_anim_ticks'].set(0), V[prefix + 'tails_anim_phase'].set(0)] if prefix else []),
            ]),
        ])

    return when(V.soz_wall_broken > 0, [
        V.obj_i.set(V.soz_wall_broken), V.soz_wall_broken.set(0),
        when(STATE.eq(2) & get('is_platform').eq(1), [
            stop_push(),
            when(V.s3k_sidekick > 0, [
                stop_push('s3k_p2_'),
                when(V.s3k_p2_obj_standing.eq(V.obj_i), [V.s3k_p2_obj_standing.set(0), V.s3k_p2_grounded.set(0)]),
            ]),
            when(V.obj_standing.eq(V.obj_i), [V.obj_standing.set(0), V.grounded.set(0)]),
            put('is_platform', 0), put('is_solid', 0),
        ]),
    ])


def settle_shared_solids(c):
    return [*_settle_rocks(), _settle_wall(c)]


def door_offset():
    return when(SUB < 16, [put('y', Y + FACE * STATE)], else_=[put('x', X - FACE * STATE)])


def switch_offset():
    return put('x', X + FACE * floor(GATE / 4))


def _weighted_switch(c):
    # sub_41aa8 measures the special rock against the switch itself while the rock is still in loc_405d6 (state 0)
    rock_x = get('x', PART)
    dx = floor(rock_x) - get('x')
    dy = c['wdy'](get('y') + floor(0 - get('y', PART)))
    moved = ~rock_x.eq(get('vx'))
    return [
        when((SUB > 127) & get('state', PART).eq(0), [
            when((abs_(dx) < 28) & ~(dy < -12) & (dy < 12), [
                # loc_41af4 treats a tie as a rock on the left. the fast channel still decays after contacts
                V.obj_ax.set(1 - 2 * (dx > 0)),
                when(FACE.eq(V.obj_ax), [
                    # a new push adds four, a stationary rock replaces the return step
                    L.soz_gate.replace(CHANNEL, GATE + 1 + 3 * moved + (moved | GATE.eq(0))),
                    when(GATE > 129, [L.soz_gate.replace(CHANNEL, 129)]),
                    L.soz_fast.replace(CHANNEL, 1),
                    put('x', X + FACE * floor((GATE - 1) / 4)),
                ]),
                put('x', get('x') - 28 * V.obj_ax, PART),
            ]),
            put('vx', rock_x),
        ]),
    ]


def _switch_motion(c):
    # sub_41a6c sounds sfx_DoorMove every 4 return steps and sfx_DoorClose when the channel reaches 0
    return [
        switch_offset(), _weighted_switch(c),
        when(GATE < STATE, [
            when(GATE.eq(0), [broadcast('sfx_door_close'), put('timer', 0)], else_=[
                put('timer', TIME - 1),
                when(get('timer') < 1, [put('timer', 4), broadcast('sfx_door_move')]),
            ]),
        ]),
        put('state', GATE),
    ]


def _door():
    # Obj_SOZDoor tracks Level_trigger_array by 1 px/tick without freezing the channel or playing sound
    return [
        when(~STATE.eq(GATE), [put('state', STATE + 1 - 2 * (STATE > GATE))]),
        door_offset(),
    ]


def _switch():
    # sub_419fa pushes up to $80, nudging player & playing sfx_PushBlock every 4 units, without sfx_DoorOpen
    pushing = (V.input_axis * FACE > 0) & (V.obj_player_dx * FACE > 0) & V.grounded & (V.s3k_push_ticks > 1)
    elapsed = (TICK % 10).eq(0) | L.soz_fast[CHANNEL].eq(1)
    return [when(pushing & near(28, 26) & get('cooldown').eq(0), [
        put('cooldown', 1), L.soz_fast.replace(CHANNEL, 0 + ((SUB % 128) > 15)),
        when(GATE < 128, [
            when(((GATE + 1) % 4).eq(0), [V.player_x.change(FACE), broadcast('sfx_push_block')]),
            L.soz_gate.replace(CHANNEL, GATE + 1 + elapsed),
        ], else_=[
            # offset pyramid.py's post-player decrement so a held switch stays pinned at 128 cleanly
            when(elapsed, [L.soz_gate.replace(CHANNEL, 129)]),
        ]),
    ])]


def _cork():
    # loc_563d8 picks the first sand height from player one even when the partner breaks the cork
    lower = floor(V.collision_radius - source_radius(True) - V.player_y) % 2048 > 0x3FF
    # the cpu pass stores sonic in the first record
    radius = 19 - 5 * V.s3k_p1_rolling
    partner = floor(V.s3k_p1_collision_radius - radius - V.s3k_p1_player_y) % 2048 > 0x3FF
    deep = (~V.s3k_p2_pass & lower) | (V.s3k_p2_pass & partner)
    return [
        V.soz_corks.change(PART), put('visible', 0), put('timer', (SUB % 128) * 16),
        V.vx.set(0 - V.vx), V.vy.set(0 - V.vy),
        V.hit_request.set(0), broadcast('sfx_collapse'),
        when(SUB > 127, [V.soz_open.set(1), call('soz_route')], else_=[
            when(V.soz_flood.eq(0), [
                V.soz_flood.set(1 + deep), V.soz_rise.set(0x80 + 0x360 * deep),
            ], else_=[when(V.soz_flood.eq(1), [V.soz_flood.set(2)])]),
        ]),
    ]


def _pillar():
    # loc_41270..loc_412d6 read Oscillating_table+$0a, +$1e, +$3a; vertical modes subtract in y-up space
    mode = SUB % 16
    offset = V.obj_ax
    osc_a = L.soz_osc_0a[TICK % len(OSC_0A) + 1] - 32
    osc_e = L.soz_osc_1e[TICK % len(OSC_1E) + 1] - 64
    osc_3 = L.soz_osc_3a[TICK % len(OSC_3A) + 1] * 2 - 128
    return [when(mode > 0, [
        when((mode % 3).eq(1), [offset.set(osc_a)], else_=[
            when((mode % 3).eq(2), [offset.set(osc_e)], else_=[offset.set(osc_3)]),
        ]),
        offset.set(offset * FACE),
        when(mode < 4, [put('x', X + offset)], else_=[put('y', Y - offset)]),
    ])]


def _swing():
    # sub_4154c: subtype < 16 swings overhead on Oscillating_table+$1a; subtype >= 16 runs sub_41636's
    # P1-triggered 180-degree elevator with -24*FACE offset. contact_tick caches the final byte angle for links
    theta = V.obj_ax
    r = PART + 16
    triggered = SUB > 15
    return [
        when(triggered, [
            when(TIME > 0, [
                when(~V.obj_standing.eq(V.obj_i), [put('timer', TIME - 1)]),
            ], else_=[
                when(STATE.eq(0) & V.obj_standing.eq(V.obj_i), [put('state', 1)]),
                when(STATE.eq(1), [
                    when(get('contact_face').eq(0), [
                        put('vy', get('vy') + 8), put('vx', (get('vx') + get('vy')) % 65536),
                        when(get('vy').eq(0), [put('state', 0)]),
                        when(~(floor(get('vx') / 256) < 128), [put('contact_face', 1)]),
                    ], else_=[
                        put('vy', get('vy') - 8), put('vx', (get('vx') + get('vy')) % 65536),
                        when(get('vy').eq(0), [put('timer', 30)]),
                        when(floor(get('vx') / 256) < 128, [put('contact_face', 0)]),
                    ]),
                ]),
            ]),
            theta.set(floor(get('vx') / 256) % 256),
        ], else_=[
            theta.set((L.soz_osc_1a[TICK % len(OSC_1A) + 1] + 128) % 256),
        ]),
        when(FACE.eq(-1), [theta.set((128 - theta) % 256)]),
        when(get('flip_y').eq(-1), [theta.set((0 - theta) % 256)]),
        put('contact_tick', theta),
        *_swing_position(theta, r, 24 * FACE * triggered),
    ]


def _swing_link():
    return _swing_position(get('contact_tick', get('parent')), PART + 8, 0)


def _swing_position(theta, radius, offset):
    # sub_4154c reads each high word only after accumulating the links' fractional steps
    return [
        put('x', X + floor(radius * L.soz_sine[(theta + 64) % 256 + 1] / 256) - offset),
        put('y', Y - floor(radius * L.soz_sine[theta + 1] / 256)),
    ]


def _sand_block():
    # Obj_SOZSpawningSandBlocks: parent (parent == 0) bobs on +$16 & spawns a child every 128 ticks;
    # children fall (state 1), follow the sand slope left 1 px/tick (state 2), then sink 18 px (state 3)
    slots = floor((PART * 2 + 63) / 64) - 1
    slot = V.obj_i + STATE + 1
    return [when(get('parent').eq(0), [
        # loc_402cc hides the source until the bob reaches zero after each spawn
        put('x', X + PART), put('is_platform', 0),
        when(L.soz_osc_16[TICK % len(OSC_16) + 1].eq(0), [put('visible', 1)]),
        when(get('visible'), [put('y', Y - L.soz_osc_16[TICK % len(OSC_16) + 1])]),
        when((TIME > 0) | ~get('visible'), [put('timer', TIME - 1)], else_=[
            put('timer', 127), put('visible', 0),
            put('state', (STATE + 1) % slots),
            put('state', 1, slot), put('x', X + PART, slot), put('y', get('y'), slot),
            put('vy', 0, slot), put('timer', SUB * 16, slot),
            put('visible', 1, slot), put('is_platform', 1, slot),
        ]),
    ], else_=[
        when(STATE.eq(1), [
            put('y', get('y') + get('vy')), put('vy', get('vy') - GRAVITY),
            when(~(get('vy') > -2), [
                *_find_floor(get('x'), 0 - floor(0 - get('y')), -16, 0),
                when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
                    put('y', get('y') - V.s3k_sensor_distance), put('vy', 0), put('state', 2),
                ]),
            ]),
        ], else_=[when(STATE.eq(2), [
            put('timer', TIME - 1),
            when(get('timer') < 1, [
                put('vx', get('y')), put('vy', 0), put('state', 3),
            ], else_=[
                put('x', get('x') - 1),
                *_find_floor(get('x'), 0 - floor(0 - get('y')), -16, 16),
                when(V.s3k_sensor_found, [put('y', get('y') - V.s3k_sensor_distance)]),
            ]),
        ], else_=[when(STATE.eq(3), [
            put('y', get('y') + get('vy')), put('vy', get('vy') - 8 / 256),
            when(floor(0 - get('y')) > 18 + floor(0 - get('vx')), [
                put('state', 0), put('visible', 0), put('is_platform', 0),
            ]),
        ])])]),
    ])]


def _bridge_threshold(row):
    # Check_CollapsePlayerRelease: 4 columns across the 64-px width, byte_20e71 release thresholds 0, 8, 16, 24
    col = V.obj_ax
    return [
        col.set(floor(V.player_x) - get('x', row) + 32),
        # the source rejects the right edge before mirroring
        when(col > 63, [col.set(-1)]),
        when(get('flip', row).eq(-1), [col.set(64 - col)]),
        # the mirrored left edge indexes byte_20e71 + 4 ($1e), so its release difference is 2
        when(col.eq(64) & get('flip', row).eq(-1), [col.set(2)], else_=[col.set(floor(col / 16) * 8)]),
    ]


def _bridge():
    # loc_2095e counts down $38 before smashing with sfx_Collapse, then releases columns over 32 ticks
    return [
        when(STATE.eq(1), [
            put('timer', TIME - 1),
            when(get('timer') < 1, [
                put('state', 2), put('timer', 32), put('frame', 1), broadcast('sfx_collapse'),
            ]),
        ], else_=[when(STATE.eq(2), [
            put('timer', TIME - 1),
            put('frame', 1 + (get('timer') < 16)),
            when(get('timer') < 1, [
                put('is_platform', 0), put('active', 0), put('visible', 0), release_riders(V.obj_i),
            ]),
        ])]),
    ]


def _wall(c):
    def triggers(dx, dy, radius):
        dx, dy = floor(dx), floor(dy) - (radius - V.collision_radius)
        return (~(dx < 0 - SUB) & (dx < SUB)) & (~(dy < -164) & (dy < 28))

    partner = triggers(V.s3k_p2_player_x - X, c['wdy'](Y - V.s3k_p2_player_y), 15 - V.s3k_p2_rolling)
    either = triggers(V.player_x - X, V.obj_player_dy, source_radius(c['chars'])) | (passing() & partner)
    return [
        when(STATE.eq(1) & (TIME < 108), [
            # loc_40BEC stays an ordinary solid on its last rise at 104. a ball can break it from the next tick
            put('timer', TIME + 4), when(TIME < 108, [put('y', Y + TIME)]),
        ]),
        when(STATE.eq(0) & either, [put('state', 1), broadcast('sfx_sandwall_rise')]),
        when(STATE.eq(2), [
            # a skipped sidekick pass must not put the broken wall back in the next platform list
            when(get('is_platform').eq(1), _remove_solid()),
            put('timer', TIME - 1), put('frame', 1 + floor((48 - TIME) / 6)),
            when(TIME < 1, [put('active', 0), put('visible', 0)]),
        ]),
    ]


def motion(c):
    on = c['onKind']
    return [
        on('stream', [put('frame', 14 + (SUB - 4) * 4 + floor(TICK / 8) % 4)]),
        on('rock', _rock()), on('door', _door()),
        on('switch', _switch_motion(c)),
        on('cork', [
            put('visible', 1 - floor(V.soz_corks / PART) % 2),
            when(TIME > 0, [
                put('timer', TIME - 4),
                when((TICK % 16).eq(0), [broadcast('sfx_slide_skid_quiet')]),
            ]),
        ]),
        on('sand-pour', [
            put('visible', 1 - get('visible', get('parent'))),
            put('y', Y + get('timer', get('parent'))),
            put('flip', 1 - 2 * (TICK % 2)),
        ]),
        on('pillar', _pillar()),
        on('swing', _swing()),
        on('swing-link', _swing_link()),
        on('sand-block', _sand_block()),
        on('bridge', _bridge()), on('sand-wall', _wall(c)),
        # knuckles meets a breakable wall in contact, once the tick's terrain steps are done
        on('wall', [put('is_solid', 1 - _breaks_wall())]),
        on('sand-rock', [when(TIME > 0, [
            # a skipped sidekick pass must not put the broken rock back in the next platform list
            when(get('is_platform').eq(1), _remove_solid()),
            put('timer', TIME - 1), put('frame', 1 + floor((24 - TIME) / 6)),
            when(TIME.eq(0), [put('active', 0), put('visible', 0)]),
        ])]),
    ]


def _breaks_wall():
    return V.s3k_char.eq(2) & (SUB < 128)


def _break_wall():
    # sub_218CE leaves knuckles 4 px outside the solid's edge with his speed and his fraction of a pixel
    side = 2 * (floor(V.player_x) > get('x')) - 1
    return [
        V.player_x.set(get('x') + side * (get('width') + V.collision_radius + 4) + V.player_x % 1),
        V.ground_speed.set(V.vx), V.s3k_push_side.set(0),
        # sub_218CE switches to anim $21 on contact, after s3k_char_pose already counted the glide pose
        when(V.s3k_char_state.eq(knuckles.GLIDE), [
            V.player_pose.set('glide_fall'), V.knux_anim.set(0), V.knux_anim_pose.set('glide_fall'),
        ]),
        knuckles.wall_break(),
        put('active', 0), put('visible', 0), broadcast('sfx_collapse'),
    ]


def _meet_wall():
    # SolidObject_cont in whole pixels: how far knuckles is past the wall's side, top and bottom
    # he stays 10 px tall each way from the glide to the ledge
    low = (V.s3k_char_state > 0) & ~V.s3k_char_state.eq(knuckles.FALL)
    radius = source_radius(False) - (source_radius(False) - 10) * low
    below = floor(V.obj_player_dy)
    gap = get('width') + V.collision_radius - abs_(floor(V.player_x) - get('x'))
    over, under = below + 15 + get('top'), get('top') + 8 + radius - below
    return [when(~(gap < 0) & (over > 4) & (under > 4), [
        when(~(gap > over) & ~(gap > under), _break_wall(), else_=[
            # loc_1E0F6 stops a jump up through the floor under the wall. the ground above every wall is closed
            when((gap > under) & ~V.grounded, [V.player_y.change(0 - under), V.vy.set(0), V.ground_speed.set(0)]),
        ]),
    ])]


def _edge_pixel(side=-1):
    # loc_1E042 only stops a player past the edge pixel
    return floor(V.player_x).eq(get('x', ROW) + side * (get('width', ROW) + V.collision_radius))


def side_contact(c):
    row = c['rowIs']
    return [
        # keep the place and speed of a walker who ends the tick on the edge pixel. the box still gives him the push pose
        when(row('sand-wall', index=ROW) & _edge_pixel(), [
            put('contact_tick', STAMP, ROW), put('contact_face', V.player_x, ROW),
            put('vx', V.vx, ROW), put('vy', V.ground_speed, ROW),
        ]),
        when(row('rock', index=ROW), [_save_rock_side()]),
        when(row('golem-armor', 'golem-base', 'golem-rear', 'limb', index=ROW), [
            # the wall response can end the glide before sub_780BE checks the attack
            when(row('golem-armor', index=ROW), [
                when(~get('contact_tick', ROW).eq(STAMP), [put('contact_face', 0, ROW)]),
                # Knuckles_Glide drops a released glide to the fall before the armor's turn
                when(V.rolling | (V.s3k_char.eq(2) & V.s3k_char_state.eq(knuckles.GLIDE) & held('jump')), [
                    put('contact_face', 1, ROW),
                ]),
            ]),
            put('contact_tick', STAMP, ROW),
        ]),
    ]


def bottom_contact(c):
    return [when(c['rowIs']('pillar', index=ROW) & get('frame', ROW).eq(2), [put('contact_tick', STAMP, ROW)])]


def _hand(c):
    return c['rowIs']('limb', index=ROW) & get('range', ROW).eq(2)


def _hand_top(c, ordinary, land):
    # loc_77c32 uses a 20 px box for the first landing and a 12 px surface for subsequent rides
    x = get('x', ROW)
    riding = V.s3k_step_was_grounded & ~(V.vy > 0) & over_top(x, 43)
    fresh = get('contact_face', ROW).eq(STAMP + 1)
    height = floor(c['wdy'](get('y', ROW) - V.player_y))
    # loc_1e042 counts the flush front pixel even without overlap in the shared box
    edge = floor(V.player_x).eq(x - 43) & (abs_(height + 2) < V.collision_radius + 18)
    return when(V.obj_standing.eq(ROW), [
        when(riding, [
            V.obj_platform_top.change(12 + 9 * fresh - get('top', ROW)), land,
        ], else_=[V.obj_standing.set(0), V.grounded.set(0)]),
    ], else_=[
        when(edge, [put('contact_tick', STAMP, ROW)]), ordinary,
    ])


def top_contact(c, ordinary, land):
    # the platform list predates both sweeps. skip barriers opened during the first pass & collapsed bridge columns
    row = c['rowIs']
    intact = [
        # SolidObjectTop_1P only takes a player over the bridge's own 64 px, w/o the right edge
        when(over_top(get('x', ROW), get('width', ROW)), [ordinary], else_=[
            when(V.obj_standing.eq(ROW), [V.obj_standing.set(0)]),
        ]),
    ]
    return when(get('is_platform', ROW).eq(1), [
        # the edge pixel stops nobody in the air or partway through a tick
        when(row('sand-wall', 'rock', index=ROW), [
            put('is_solid', 1 - (_edge_pixel() & (~V.grounded | (V.step_index < V.step_count))), ROW),
        ]),
        when(row('rock', index=ROW), [_right_rock_edge(c)]),
        when(row('vine', index=ROW), traversal.vine_top(c, ROW, land), else_=[
            when(row('bridge', index=ROW), [
                # Check_CollapsePlayerRelease only keeps riders. nobody can land once the bridge breaks
                when(get('state', ROW).eq(2), [when(V.obj_standing.eq(ROW), [
                    *_bridge_threshold(ROW),
                    when(~(V.obj_ax < 0) & (V.obj_ax < 32) & (get('timer', ROW) > V.obj_ax), [ordinary]),
                ])], else_=intact),
            ], else_=[when(_hand(c), _hand_top(c, ordinary, land), else_=[ordinary])]),
        ]),
    ])


def landing(c, land):
    row = c['rowIs']
    touched = (row('pillar', index=ROW) & get('frame', ROW).eq(1)) | row('golem-base', index=ROW)
    # loc_4172E saves the first roll state. holding down can start a roll on landing, and a bubble can clear the rider
    bubble = ~V.s3k_step_was_grounded & V.s3k_shield_action.eq(7) & V.obj_shield.eq(7)
    fresh = ~get('contact_tick', ROW).eq(STAMP) & ~get('state', ROW).eq(STAMP + 1)
    return [
        when(row('sand-rock', index=ROW), [
            when(fresh, [
                when(V.rolling, [
                    put('contact_tick', STAMP, ROW), put('contact_face', 0 + bubble, ROW),
                ], else_=[put('state', STAMP + 1, ROW)]),
            ]),
        ]),
        # keep the extra landing pixel through all remaining substeps of this player's pass
        when(_hand(c) & ~V.obj_standing.eq(ROW), [
            put('contact_face', STAMP + 1, ROW), V.obj_platform_top.change(1),
        ]),
        when(touched, [put('contact_tick', STAMP, ROW)]), land,
    ]


def _release_other_rider(row):
    def release(prefix):
        standing = V[prefix + 'obj_standing']
        return [when(standing.eq(row), [standing.set(0), V[prefix + 'grounded'].set(0)])]

    return when(passing(), [when(V.s3k_p2_pass, release('s3k_p1_'), else_=release('s3k_p2_'))])


def release_riders(row):
    return [
        when(V.obj_standing.eq(row), [V.obj_standing.set(0), V.grounded.set(0)]),
        _release_other_rider(row),
    ]


def _remove_solid():
    return [put('is_platform', 0), put('is_solid', 0), release_riders(V.obj_i)]


def _rock_contact(touched):
    riding = V.obj_standing.eq(V.obj_i) & V.grounded
    bounced = get('contact_face').eq(1) & V.obj_standing.eq(0)
    # state holds the nonrolling landing stamp plus one so tick zero differs from an empty row
    first_rider = V.s3k_p1_obj_standing.eq(V.obj_i) & V.s3k_p1_grounded & V.s3k_p1_rolling & ~STATE.eq(TICK + 1)
    # loc_41776 resolves both landings before removing support. keep the solid for the second sweep only
    second = V.s3k_p2_pass & TIME.eq(24) & get('is_platform').eq(1)
    return [
        when((TIME.eq(0) | second) & touched & (riding | bounced), [
            when(TIME.eq(0), [put('timer', 24), put('frame', 1), broadcast('sfx_boss_hit')]),
            V.obj_standing.set(0), V.grounded.set(0), V.rolling.set(1), V.vy.set(3),
            V.player_pose.set('jump'), V.hit_request.set(0),
        ]),
        when(TIME.eq(24) & (V.s3k_p2_pass | ~passing()), [
            when(V.s3k_p2_pass & first_rider, [V.s3k_p1_vy.set(3), V.s3k_p1_player_pose.set('jump')]),
            _remove_solid(),
        ]),
    ]


def _bridge_contact():
    return [
        when(V.obj_standing.eq(V.obj_i) & STATE.eq(0), [
            # loc_2095e sees the new standing bit next tick, then tests zero before subtracting
            put('state', 1), put('timer', (SUB % 16) * 16 + 10),
        ]),
        when(V.obj_standing.eq(V.obj_i) & STATE.eq(2), [
            *_bridge_threshold(V.obj_i),
            when((V.obj_ax < 0) | ~(V.obj_ax < 32) | ~(TIME > V.obj_ax), [
                V.obj_standing.set(0), V.grounded.set(0),
            ]),
        ]),
    ]


def _wall_contact(c, edge):
    # SolidObject_cont adds the standing radius to the ball's own, so it reaches lower than the shared box
    below = floor(V.obj_player_dy)
    ball = V.rolling & _beside() & (below + 11 + get('top') > 0) & (below < get('top') + 18 - 4 * V.s3k_char.eq(1))

    # loc_40C2A resolves the solid first, so a ball that ran into the wall has no speed left to halve
    # afterPlayers settles loc_40C80's solid/rider/pusher cleanup unconditionally after both passes
    return [
        when(edge, [V.player_x.set(get('contact_face')), V.vx.set(get('vx')), V.ground_speed.set(get('vy'))]),
        when(STATE.eq(1) & TIME.eq(108) & ball, [
            V.vx.set(traversal.half_speed(V.vx)), V.ground_speed.set(traversal.half_speed(V.ground_speed)),
            V.s3k_push_side.set(0), put('state', 2), put('timer', 48), put('frame', 1),
            V.soz_wall_broken.set(V.obj_i), broadcast('sfx_sand_splash'),
        ]),
    ]


def contact(c):
    on = c['onKind']
    # sub_41d5c accepts a ball. keep the port's homing arrival, and include touching edges as Touch_Width does
    ball = V.rolling | V.homing_active | hit_request()
    dx = floor(V.player_x) - get('x')
    dy = floor(V.obj_player_dy) - (source_radius(c['chars']) - V.collision_radius)
    touched = get('contact_tick').eq(STAMP)
    return [
        on('sand-path', [when(V.s3k_p2_pass, _cross_path('timer', 'vy'), else_=_cross_path('state', 'vx'))]),
        on('switch', _switch()),
        on('rock', _push_rock()),
        on('bridge', _bridge_contact()),
        on('wall', [when(_breaks_wall(), _meet_wall())]),
        on('sand-wall', _wall_contact(c, touched)),
        on('sand-rock', _rock_contact(touched)),
        on('pillar', [when(touched, damage())]),
        on('cork', [when(get('visible').eq(1) & ball & ~(abs_(dx) > 24) & ~(abs_(dy) > 27), _cork())]),
    ]
