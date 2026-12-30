# zones/sandopolis/objects/threats.py
# patrol the dunes, release the capsule occupants and chase the player when the pyramid goes dark

from engine.core.acts import for_act
from engine.core.animate import flicker
from engine.core.blocks import V, abs_, broadcast, call, cos, floor, repeat, sin, when
from engine.core.tables import read_table
from engine.objects.rows import damage, get, hit_request, near, on_screen, put
from engine.objects.terrain import object_sensor
from engine.player import knuckles
from engine.player.characters import CHAR, source_radius
from zones.sandopolis.objects.machinery import release_riders

X, Y = get('home_x'), get('home_y')
PARENT, PART, FACE = get('parent'), get('range'), get('flip')
AGE, TIME = V.stage_ticks, get('timer')
DARK, FREE = V.soz_darkness, V.soz_released

_ENEMY_BOXES = read_table('zones/sandopolis/assets/tables/threats-enemies.json', 'ENEMY_BOXES', list, 2)
_HAZARD_BOXES = read_table('zones/sandopolis/assets/tables/threats-enemies.json', 'HAZARD_BOXES', dict, 4)


def _p1_alive():
    return (V.s3k_p2_pass & V.s3k_p1_s3k_dead.eq(0)) | (~V.s3k_p2_pass & V.s3k_dead.eq(0))


def _floor_probe(radius, dx=0):
    return [
        V.s3k_sensor_x.set(get('x') + dx), V.s3k_sensor_y.set(get('y') - radius),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
        V.s3k_sensor_min.set(-8), V.s3k_sensor_max.set(12), object_sensor(),
    ]


def _floor_ok():
    # ObjHitFloor2_DoRoutine accepts distances in [-1, 11]
    return V.s3k_sensor_found & ~(V.s3k_sensor_distance < -1) & (V.s3k_sensor_distance < 12)


def _player_radius(c):
    radius = source_radius(c['chars'])
    if not c['chars']:
        return radius
    # Knux_Test_For_Glide (32602) sets y_radius $A through slide, climb & ledge until fall or landing
    compact = V.s3k_char.eq(CHAR['knuckles']) & (
        V.s3k_char_state.eq(knuckles.GLIDE)
        | ((V.s3k_char_state > knuckles.FALL) & (V.s3k_char_state < 6))
    )
    return radius + (10 - radius) * compact


def _player_down(c):
    # the source radius is a whole pixel offset from the feet, even when gliding
    return floor(V.collision_radius - V.player_y) - _player_radius(c)


def _out_of_range(x):
    # Sprite_CheckDeleteTouch (179098): unsigned 128 px chunks past Camera_X_pos_coarse_back > $280
    return ((floor(x / 128) - floor((floor(V.camera_native_x) - 288) / 128)) % 512) > 5


def _coarse_y(c):
    # keep the signed camera word until MoveCameraY wraps at -$100. Load_Sprites compares before masking the strip
    top = floor(0 - V.camera_native_y) - 112
    coarse = floor(top / 128) * 128
    return [
        V.obj_ax.set(coarse),
        for_act(c['acts'], 2, [when((top < -255) | (top > 2047), [V.obj_ax.set(V.obj_ax % 2048)])], []),
    ]


def _enemy_reset(c):
    # return an active enemy to its home anchor; -3 holds it gone until X exits or a vertical strip reloads it
    return [
        put('x', X), put('y', Y), put('flip', get('home_flip')),
        put('frame', get('home_frame')), put('timer', 0), put('vx', 0), put('vy', 0),
        put('contact_face', 0), put('contact_tick', -1), put('visible', 0),
        when(_out_of_range(X), [put('state', 0)], else_=[
            put('state', -3), _coarse_y(c), put('vy', V.obj_ax),
        ]),
    ]


def _check_suppressed(c):
    # Load_Sprites (37714..37802): clear -3 on X exit or when home_y enters the new coarse Y strip [d3, d3+$80]
    cur, prev, strip = V.obj_ax, get('vy'), V.obj_ay
    down_wrap = ((cur > prev) & ~(prev.eq(0) & ~cur.eq(128))) | ((cur < prev) & cur.eq(0) & ~prev.eq(128))
    wrap_step = [when(down_wrap, [strip.set((cur + 384) % 2048)], else_=[strip.set((cur - 128) % 2048)])]
    flat_step = [when(cur > prev, [strip.set(cur + 384)], else_=[strip.set(cur - 128)])]
    home_y = floor(0 - Y) % 4096
    in_strip = ~(strip < 0) & ~(home_y < strip) & ~(home_y > strip + 128)
    return [
        when(_out_of_range(X), [put('state', 0), put('vy', 0)], else_=[
            _coarse_y(c), strip.set(-1),
            when(~cur.eq(prev), [for_act(c['acts'], 2, wrap_step, flat_step)]),
            when(in_strip, [put('state', 0), put('vy', 0)], else_=[put('vy', cur)]),
        ]),
    ]


def _wait_offscreen(c, setup, running):
    # Obj_WaitOffscreen (180357) loads into loc_85AD2, waits for a drawn frame on screen, then restores & runs setup
    dx = floor(get('x')) - floor(V.camera_native_x)
    dy = c['wdy'](floor(0 - get('y')) - floor(0 - V.camera_native_y))
    seen = ~(dx < -192) & (dx < 192) & ~(dy < -144) & (dy < 144)
    return [when(get('state') > 0, [
        *running,
        when(_out_of_range(get('x')), _enemy_reset(c)),
    ], else_=[
        put('visible', 0),
        when(~get('state').eq(-3), [
            when(get('state').eq(0), [when(~_out_of_range(get('x')), [put('state', -1)])], else_=[
                when(get('state').eq(-1), [
                    when(_out_of_range(get('x')), [put('state', 0)], else_=[when(seen, [put('state', -2)])]),
                ], else_=[
                    put('state', 1), *setup,
                    when(_out_of_range(get('x')), _enemy_reset(c)),
                ]),
            ]),
        ]),
    ])]


def _skorp(c):
    # Obj_Skorp: patrol w/ ObjHitFloor2_DoRoutine probe ahead, then sample P1 & wait for tail
    distance = (floor(get('x')) - floor(V.player_x)) * FACE
    below = c['wdy'](_player_down(c) - floor(0 - get('y')))
    aim = ~(distance < 32) & (distance < 128) & (abs_(below) < 40)
    turn = [put('flip', 0 - FACE), put('timer', get('subtype') * 2)]
    patrol = [
        put('contact_tick', get('contact_tick') + 1),
        put('frame', abs_(floor((get('contact_tick') - 1) / 10) % 4 - 1)),
        put('x', get('x') - FACE * 0.5),
        # ObjHitFloor2_DoRoutine (178072..083) probes x + x_vel after MoveSprite2
        *_floor_probe(11, 0 - FACE * 0.5),
        when(_floor_ok(), [
            put('y', get('y') - V.s3k_sensor_distance),
            put('timer', TIME - 1),
            when(TIME < 1, turn),
        ], else_=turn),
    ]
    setup = [put('timer', get('subtype')), put('contact_tick', 0), put('contact_face', 0), put('visible', 1)]
    return _wait_offscreen(c, setup, [
        when(get('state').eq(1), [
            when(aim, [
                put('state', 2), put('contact_face', 0),
                put('origin_x', floor(V.player_x)), put('origin_y', 0 - _player_down(c)),
            ], else_=patrol),
        ], else_=[
            when(get('state').eq(3), [put('state', 1), put('contact_face', 0)]),
        ]),
    ])


def _tail_circular(prev):
    # MoveSprite_CircularSimpleCheckFlip w/ d2 = 5 -> radius 8 px from previous chain link
    deg = get('origin_x') * 1.40625
    return [
        put('x', get('x', prev) + get('flip', prev) * 8 * sin(deg)),
        put('y', get('y', prev) - 8 * cos(deg)),
    ]


def _tail_launch(c, k):
    # sub_8E9A4: scale displacement to sampled P1 by ($3333 * k) / 65536 (1 for tip), then / 16 px/tick
    scale = 13107 * k / 65536
    return [
        V.obj_ax.set(get('origin_x', PARENT) - floor(get('x'))),
        V.obj_ay.set(c['wdy'](get('origin_y', PARENT) + floor(0 - get('y')))),
        when(PART < 6, [
            put('vx', floor(abs_(V.obj_ax) * scale) / 16 * (1 - 2 * (V.obj_ax < 0))),
            put('vy', floor(abs_(V.obj_ay) * scale) / 16 * (1 - 2 * (V.obj_ay < 0))),
        ], else_=[
            put('vx', V.obj_ax / 16), put('vy', V.obj_ay / 16),
        ]),
        put('origin_x', 128), put('timer', 16), put('state', 5),
    ]


def _tail_coil(prev, coil_angle, done_state):
    # loc_8E828: step angle down by 8 to byte_8E862; tip sets parent sync bit
    return [
        V.obj_ax.set(get('origin_x') - 8),
        when(~(V.obj_ax > coil_angle), [
            V.obj_ax.set(coil_angle), put('state', done_state),
            when(PART.eq(6), [put('contact_face', 1, PARENT)]),
        ]),
        put('origin_x', V.obj_ax), *_tail_circular(prev),
    ]


def _tail_attack(c, prev, k, rest_angle, coil_angle):
    st = get('state')
    # loc_8E828..loc_8E966: coil -> whip -> 16t extend -> 16t hold -> 16t retract -> coil -> uncoil
    uncoil = [
        V.obj_ax.set(get('origin_x') + 8),
        when(~(V.obj_ax < rest_angle), [
            V.obj_ax.set(rest_angle), put('state', 11),
            when(PART.eq(6), [put('contact_face', 2, PARENT)]),
        ]),
        put('origin_x', V.obj_ax), *_tail_circular(prev),
    ]
    finish = when(get('contact_face', PARENT).eq(2), [
        put('state', 1), put('timer', 0), put('contact_face', 0), put('state', 3, PARENT),
    ])
    whip = [
        V.obj_ax.set(get('origin_x') + 16),
        when(~(V.obj_ax < 128), _tail_launch(c, k), else_=[put('origin_x', V.obj_ax)]),
        *_tail_circular(prev),
    ]
    extend = [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        put('timer', TIME - 1), when(TIME < 1, [put('state', 6), put('timer', 16)]),
    ]
    hold = [
        put('timer', TIME - 1),
        when(TIME < 1, [put('vx', 0 - get('vx')), put('vy', 0 - get('vy')), put('state', 7), put('timer', 16)]),
    ]
    retract = [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        put('timer', TIME - 1), when(TIME < 1, [put('state', 8), put('contact_face', 0, PARENT)]),
    ]
    # group the phases so a state change can't advance twice and the generated script stays shallow
    windup = when(st.eq(2), _tail_coil(prev, coil_angle, 3), else_=[
        when(st.eq(3), [when(get('contact_face', PARENT).eq(1), [put('state', 4)])], else_=whip),
    ])
    strike = when(st.eq(5), extend, else_=[when(st.eq(6), hold, else_=retract)])
    recover = when(st.eq(8), _tail_coil(prev, coil_angle, 9), else_=[
        when(st.eq(9), [when(get('contact_face', PARENT).eq(1), [put('state', 10)])], else_=[
            when(st.eq(10), uncoil, else_=[finish]),
        ]),
    ])
    return when(st < 5, [windup], else_=[when(st < 8, [strike], else_=[recover])])


def _tail(c):
    # CreateChild4_LinkListRepeated places links 1..6 contiguously after parent, so obj_i - 1 is parent3
    prev = V.obj_i - 1
    k = PART - 1
    rest_angle = 128 + 16 * k - 8 * (k - 3) * (k > 3)
    coil_angle = 120 - 16 * k + 16 * (k > 4)
    sway = [
        put('timer', TIME - 1),
        when(TIME < 0, [put('timer', 16), put('contact_face', 1 - get('contact_face'))]),
        when((TIME % 2).eq(0), [put('origin_x', (get('origin_x') + 2 * get('contact_face') - 1) % 256)]),
        *_tail_circular(prev),
    ]
    chain = [
        # resync if parent reloaded across the camera window edge without this child
        when(get('state', PARENT).eq(0) | ((get('state') > 1) & (get('state', PARENT) < 2)), [put('state', 0)]),
        when(get('state').eq(0), [
            # loc_8E78C falls straight through into loc_8E7D4 -> sub_8EA1C, advancing tip 192 -> 193 immediately
            put('origin_x', rest_angle), put('timer', 0), put('contact_face', 0),
            put('flip', get('flip', PARENT)), put('state', 1), *sway,
        ], else_=[
            when(get('state').eq(1), [
                put('flip', get('flip', PARENT)),
                when(get('state', PARENT).eq(2), [put('state', 2), put('contact_face', 0, PARENT)], else_=sway),
            ], else_=[_tail_attack(c, prev, k, rest_angle, coil_angle)]),
        ]),
    ]
    awake = get('active', PARENT).eq(1) & (get('state', PARENT) > 0)
    return [
        put('visible', 0 + awake),
        when(awake, [
            when(PART.eq(1), [
                # loc_8E7F8: base link stays anchored (+8*flip, +16+body_frame) behind skorp
                put('flip', get('flip', PARENT)),
                put('x', get('x', PARENT) + 8 * get('flip', PARENT)),
                put('y', get('y', PARENT) + 16 + get('frame', PARENT)),
            ], else_=chain),
        ], else_=[put('state', 0), put('timer', 0), put('contact_face', 0), put('x', X), put('y', Y)]),
    ]


def _worm_arc():
    # loc_8EAD2 launches from a 96 px offset. loc_8EB2E lands after 65 moves & waits there for 64 ticks
    phase = TIME % 257
    flight = phase - 128
    origin = X - 226 * get('home_flip') * (TIME > 256)
    return [
        when(TIME < 0, [
            put('flip', get('home_flip')), put('visible', 0), put('x', X), put('y', Y),
        ], else_=[
            put('flip', get('home_flip') * (1 - 2 * (TIME > 256))),
            put('visible', 0 + ((flight > -1) & (flight < 65))),
            when(get('visible').eq(1), [
                put('x', origin - FACE * (96 + 2 * flight)), put('y', Y + flight * (65 - flight) / 16),
            ], else_=[
                put('x', origin - FACE * 226 * (phase > 192)), put('y', Y),
            ]),
        ]),
    ]


def _start_ripple(row, head, age):
    # loc_8EBE2 runs the first wait on creation. subtype zero still waits until the next tick to move
    part = get('range', row)
    return [
        put('state', 1, row), put('timer', age - part * 8 - part.eq(0), row),
        put('x', get('x', head) - get('flip', head) * part * 8, row), put('flip', 1, row),
        put('visible', 0, row),
    ]


def _worm_head(c):
    phase = TIME % 257
    # loc_8EA88 creates five segments & loc_8EAAA creates eight ripples before Sprite_CheckDeleteTouch can reset
    child = V.obj_ax
    # fixed child slots normally finish the prior effect and rejoin. if setup deletes the head immediately,
    # give the new group priority now since no parent will remain to supply its phase
    replace_group = _out_of_range(get('x'))
    segments = [
        child.set(V.obj_i + 1), repeat(5, [
            when(get('state', child).eq(0) | replace_group, [
                put('state', 1, child), put('timer', -1 - get('range', child), child),
            ]),
            child.change(1),
        ]),
    ]
    ripples = [
        child.set(V.obj_i + 6), repeat(8, [
            when(get('state', child).eq(0) | get('timer', child).eq(48) | replace_group,
                 _start_ripple(child, V.obj_i, 0)),
            child.change(1),
        ]),
    ]
    # CreateChild1_Normal emits centre, left, right before the head checks deletion. pinned rows store left first
    splash = [when(on_screen(c, 32, 32), [broadcast('sfx_sand_splash')])]
    for offset in range(14, 17):
        row = V.obj_i + offset
        splash.extend([put('state', 1, row), put('x', get('x') + 4 * get('range', row), row)])
    head = [
        put('timer', (TIME + 1) % 514),
        # byte_8ED8C (9, 0, 2, $FC) steps Animate_Raw only during loc_8EB2E (65 ticks per arc)
        when((phase > 128) & (phase < 194), [put('contact_tick', (get('contact_tick') + 1) % 20)]),
        put('frame', 2 * ((get('contact_tick') > 0) & (get('contact_tick') < 11))),
        *_worm_arc(),
        when(phase.eq(0), ripples),
        when(phase.eq(128) | phase.eq(193), splash),
    ]
    return _wait_offscreen(c, [put('timer', 0), put('contact_tick', 0), *segments, *ripples], head)


def _end_worm_effect():
    return [
        put('visible', 0), put('state', 0), put('timer', 0), put('vx', 0), put('vy', 0),
        put('x', X), put('y', Y), put('flip', get('home_flip')), put('frame', get('home_frame')),
    ]


def _segment_flicker(view):
    # Obj_FlickerMove checks the unwrapped camera top after MoveSprite, then toggles drawing
    down = floor(0 - get('y')) - floor(0 - V.camera_native_y) + 112
    return [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - 56 / 256),
        when(_out_of_range(get('x')) | (((down + 128) % 65536) > 512), _end_worm_effect(), else_=[
            put('timer', TIME + 1), put('visible', 0 + (V.opt_flash | flicker(view, TIME).eq(0))),
        ]),
    ]


def _worm_segment(view):
    # loc_8EBAC delays the five arcs by 6..30 ticks. after a fast return let loose pieces finish first
    index = PART / 6 - 1
    speed = 1 + floor(index / 2)
    return [
        when(get('state').eq(2), _segment_flicker(view)),
        when(get('state').eq(1) | (get('state').eq(0) & _awake()), [
            when(get('state').eq(0), [
                put('state', 1), put('timer', get('timer', PARENT) - PART),
            ], else_=[put('timer', TIME + 1), when(TIME.eq(514), [put('timer', 0)])]),
            *_worm_arc(),
            # Child_DrawTouch_Sprite_FlickerMove draws once without collision before the first move
            when(~_awake(), [
                put('state', 2), put('timer', 0), put('visible', 1),
                put('vx', FACE * speed * (2 * (index % 2) - 1)), put('vy', 1 + (PART > 12)),
            ]),
        ]),
    ]


def _worm_ripple():
    phase = get('timer', PARENT) % 257
    delay = PART * 8 + PART.eq(0)
    return [
        # one row per offset. finish an old ripple before joining the remaining frames of a rapid return
        when(TIME.eq(48), [
            *_end_worm_effect(),
            when(_awake() & (phase < delay + 48), _start_ripple(V.obj_i, PARENT, phase)),
        ]),
        when(get('state').eq(1), [
            put('timer', TIME + 1),
            when(TIME > 0, [
                put('visible', 1), put('frame', 3 + (floor((TIME + 1) / 2) % 2) * ~V.opt_flash),
                put('y', Y + 8 + TIME / 2 - 0.75 * (TIME - 16) * (TIME > 16)),
            ]),
        ]),
    ]


def _worm_spray():
    # loc_8EC92 staggers the jets by subtype * 2. eight rises, 24 shakes, then Animate_RawMultiDelay
    return [
        when(get('state').eq(1), [
            put('state', 2), put('timer', -1 - 4 * abs_(PART) - 4 * (PART > 0)),
            put('visible', 1), put('flip', 1), put('y', Y - 4), put('frame', 5),
        ]),
        when(get('state').eq(2), [
            put('timer', TIME + 1),
            when((TIME > 0) & (TIME < 33), [
                put('frame', 5 + (floor((TIME + 1) / 2) % 2) * ~V.opt_flash),
                when(TIME < 9, [put('y', Y - 4 + 4 * TIME)], else_=[
                    put('y', Y + 28 - 8 * (TIME % 2)),
                ]),
            ]),
            when(TIME > 32, [put('frame', 7 + (TIME > 36))]),
            when(TIME > 43, _end_worm_effect()),
        ]),
    ]


def _worm(c):
    # rowEach runs once on both sides of the near boundary, even when head & children straddle it
    on = c['onKind']
    return [
        on('sandworm', _worm_head(c)),
        on('segment', _worm_segment(c['view'])), on('ripple', _worm_ripple()), on('spray', _worm_spray()),
    ]


def _awake():
    return get('active', PARENT).eq(1) & (get('state', PARENT) > 0)


def hide_shell():
    # loc_8EF6E: displace riders & delete shell; retire row only when parent rockn was defeated
    return [
        put('x', X), put('y', Y), put('flip', get('home_flip')), put('dx', 0), put('dy', 0),
        put('visible', 0), put('is_platform', 0), release_riders(V.obj_i),
        when(get('active', PARENT).eq(0), [put('active', 0)]),
    ]


def _eyes_hide():
    return [
        put('x', X), put('y', Y), put('visible', 0),
        when(get('active', PARENT).eq(0), [put('active', 0)]),
    ]


def retire_rockn_children():
    # loc_8EF6E & loc_8F036 run after Obj_Rockn on the defeat frame, displacing riders before P2 moves
    shell, eyes = V.obj_i + 1, V.obj_i + 2
    return [
        put('x', get('home_x', shell), shell), put('y', get('home_y', shell), shell),
        put('flip', get('home_flip', shell), shell), put('dx', 0, shell), put('dy', 0, shell),
        put('visible', 0, shell), put('is_platform', 0, shell), put('active', 0, shell),
        release_riders(shell),
        put('x', get('home_x', eyes), eyes), put('y', get('home_y', eyes), eyes),
        put('visible', 0, eyes), put('active', 0, eyes),
    ]


def _rockn(c):
    on = c['onKind']
    bounded = get('subtype') > 0
    left = (X - 16 * floor(get('subtype') / 16)) * bounded
    right = (X + 16 * (get('subtype') % 16)) * bounded + 0x7FFF * ~bounded
    awake = _awake()
    parent_time = get('timer', PARENT)
    shell_y = (get('y', PARENT) + 8 + 2 * (parent_time - 8) * (parent_time > 8)
               - (parent_time.eq(16) & (get('frame', PARENT) > 0)))
    wake = (~(abs_(floor(V.player_x) - floor(get('x'))) > 40)
            & ~(abs_(c['wdy'](_player_down(c) - floor(0 - get('y') - 8))) > 64))
    chasing = (~(floor(V.player_x) < left) & (floor(V.player_x) < right)
               & (abs_(c['wdy'](_player_down(c) - floor(0 - get('y')))) < 16))
    body = [
        when((wake | (TIME > 0)) & (TIME < 16), [put('timer', TIME + 1)]),
        put('visible', 0 + TIME.eq(16)),
        when(TIME.eq(16), [
            put('frame', (floor(AGE / 9) % 2) * (1 + (floor(AGE / 9) % 4).eq(3))),
            V.obj_ax.set(0),
            when(chasing, [V.obj_ax.set(1), put('flip', 2 * (floor(V.player_x) < floor(get('x'))) - 1)]),
            # ObjHitFloor2_DoRoutine probes x + x_vel before moving, so chasing stops on the ledge
            *_floor_probe(7, 0 - FACE / 2),
            when(_floor_ok(), [
                put('y', get('y') - V.s3k_sensor_distance),
                when(get('x') < left, [put('flip', -1)]),
                when(~(get('x') < right), [put('flip', 1)]),
                put('x', get('x') - FACE / 2),
            ], else_=[
                # loc_8EF36 stops at a ledge while chasing; loc_8EF1C flips when patrolling
                when(V.obj_ax.eq(0), [put('flip', 0 - FACE), put('x', get('x') - FACE / 2)]),
            ]),
        ]),
    ]
    return [
        on('rockn', _wait_offscreen(c, [put('timer', 0)], body)),
        on('shell', [
            when(awake, [
                put('x', get('x', PARENT)), put('y', shell_y), put('flip', get('flip', PARENT)),
                put('visible', 1), put('is_platform', 1),
            ], else_=hide_shell()),
        ]),
        on('eyes', [
            when(awake & (parent_time > 0), [
                put('x', get('x', PARENT)), put('y', shell_y), put('flip', get('flip', PARENT)),
                put('frame', 4 - (parent_time > 6)), put('visible', 1),
            ], else_=_eyes_hide()),
        ]),
    ]


def _capsule(c):
    on = c['onKind']
    return [
        # the open capsule and pressed switch still support both players on a return visit
        on('capsule', [put('frame', FREE), put('is_solid', 1), put('is_platform', 1)]),
        on('button', [put('visible', 1), put('is_platform', 1), put('is_solid', 1), put('frame', 5 + 7 * FREE)]),
    ]


def _burst():
    # SOZ_capsule_Hyudoro (195955): speed +/-2, 2.5, 3 px/tick & upward accel $20, $18, $10 (/256) until camera delete
    rank = abs_(PART)
    # the inner pair flies out, the other four cross the capsule
    sign = (1 - 2 * (PART < 0)) * (1 - 2 * (rank > 1))
    return [
        when(~FREE, [put('state', 0), put('timer', 0), put('visible', 0), put('x', X), put('y', Y)], else_=[
            when(V.soz_burst.eq(2) & get('state').eq(0), [put('state', 1), put('timer', 0)]),
            when(get('state').eq(1), [
                put('frame', (((AGE % 13) > 3) + ((AGE % 13) > 7)) * ~V.opt_flash),
                put('flip', 0 - sign),
                put('x', X + sign * (1.5 + 0.5 * rank) * TIME),
                put('y', Y + 4 + (5 - rank) / 64 * TIME * (TIME + 1)),
                when(_out_of_range(get('x')), [
                    put('state', 2), put('visible', 0), put('x', X), put('y', Y),
                ], else_=[put('visible', 1), put('timer', TIME + 1)]),
            ], else_=[put('visible', 0), put('x', X), put('y', Y)]),
        ]),
    ]


def _ghost_bob():
    # Swing_UpAndDown: contact_face holds active darkness tier, contact_tick is +1/-1 accel dir; obj_ax = turned
    tier = get('contact_face')
    cap = 0.25 * (1 + (tier > 2) + (tier > 4))
    accel = (1 / 64) * (1 + (tier > 2) + 2 * (tier > 4))
    return [
        V.obj_ax.set(0),
        when(get('contact_tick').eq(1), [
            when(get('vy') + accel < cap, [put('vy', get('vy') + accel)],
                 else_=[put('contact_tick', -1), V.obj_ax.set(1)]),
        ], else_=[
            when(get('vy') - accel > 0 - cap, [put('vy', get('vy') - accel)],
                 else_=[put('contact_tick', 1), V.obj_ax.set(1)]),
        ]),
    ]


def _ghost_puka():
    # set_puka_init: scale vx & vertical bob cap to current darkness while keeping velocity signs
    return [
        V.obj_ay.set(1 + 0.5 * ((DARK > 2) + (DARK > 4))),
        put('vx', V.obj_ay * (1 - 2 * (get('vx') < 0))),
        V.obj_ay.set(0.25 * (1 + (DARK > 2) + (DARK > 4))),
        when(get('vy') > 0, [put('vy', V.obj_ay), put('contact_tick', -1)],
             else_=[put('vy', 0 - V.obj_ay), put('contact_tick', 1)]),
    ]


def _ghost_spawn():
    # Hyudoro_init + set_Hyudoro_body_init + Hyudoro_wait0: screen-space spawn at native y + 80
    return [
        V.soz_ghost_ticks.set(0), call('s3k_random_number'), V.obj_ax.set(V.s3k_rng_word % 256 - 127),
        put('origin_x', V.obj_ax), put('origin_y', 80),
        V.obj_ay.set(1 + 0.5 * ((DARK > 2) + (DARK > 4))),
        when(V.obj_ax < 0, [put('flip', 1), put('vx', 0 - V.obj_ay)],
             else_=[put('flip', -1), put('vx', V.obj_ay)]),
        put('vy', 0 - 0.25 * (1 + (DARK > 2) + (DARK > 4))), put('contact_tick', 1),
        put('contact_face', DARK), put('width', floor(DARK / 2)),
        put('top', 18 + 5 * (DARK > 1)), put('timer', 0),
        put('x', V.camera_native_x + get('origin_x')), put('y', V.camera_native_y + get('origin_y')),
        put('frame', 17 * ~V.opt_flash + 5 * floor(DARK / 2) * V.opt_flash),
        put('visible', 1), put('state', 1 + 2 * DARK.eq(5)),
        broadcast('sfx_ghost_appear'),
    ]


def _ghost_frame():
    # Hyudoro_apar_pg00..02 (top > 0), Hyudoro_chg_pg00..01 (top < 0), Hyudoro_pg00..02, Hyudoro_away_pg00 (state 6)
    base = 5 * get('width')
    cycle = ((AGE % 13) > 3) + ((AGE % 13) > 7)
    appear = 13 + (get('top') > 5) + (get('top') > 10) + (get('top') > 15) + (get('top') > 19)
    appear_small = 14 + (get('top') > 5) + (get('top') > 10) + (get('top') > 14)
    away = 13 + (TIME < 19) + (TIME < 14) + (TIME < 9) + (TIME < 5)
    return when(get('state').eq(6), [
        put('frame', away * ~V.opt_flash + 15 * V.opt_flash),
    ], else_=[
        when(get('top') > 0, [
            put('frame', (appear_small + (appear - appear_small) * (get('width') > 0)) * ~V.opt_flash
                + base * V.opt_flash),
            put('top', get('top') - 1),
        ], else_=[
            when(get('top') < 0, [
                put('frame', (base - 2 + ~(get('top') < -8)) * ~V.opt_flash + base * V.opt_flash),
                put('top', get('top') + 1),
            ], else_=[
                put('frame', base + cycle * ~V.opt_flash),
            ]),
        ]),
    ])


def _dissolve():
    # Set_Raw_Animation leaves this frame intact. the next call skips the duplicate leading pair
    return [put('state', 6), put('timer', 24), broadcast('sfx_bouncy')]


def _ghost_step(c):
    st = get('state')
    sync = [put('x', V.camera_native_x + get('origin_x')), put('y', V.camera_native_y + get('origin_y'))]
    limit = [
        when((get('vx') > 0) & (get('origin_x') > 128), [put('flip', 0 - FACE), put('vx', 0 - get('vx'))]),
        when((get('vx') < 0) & (get('origin_x') < -128), [put('flip', 0 - FACE), put('vx', 0 - get('vx'))]),
    ]
    move_screen = [put('origin_x', get('origin_x') + get('vx')), put('origin_y', get('origin_y') + get('vy'))]
    move0 = [
        *_ghost_bob(), *move_screen, *limit, *sync,
        when(~get('contact_face').eq(DARK), [put('state', 2)]),
    ]
    chg_turn = [
        put('contact_face', DARK), put('width', floor(DARK / 2)),
        when(DARK.eq(5), [*_ghost_puka(), put('state', 3)], else_=[
            when(DARK.eq(3), [*_ghost_puka(), put('state', 1)], else_=[
                when(DARK.eq(2) | DARK.eq(4), [put('top', -24)]),
                put('state', 1),
            ]),
        ]),
    ]
    chg0 = [*_ghost_bob(), when(V.obj_ax.eq(0), [*move_screen, *limit], else_=chg_turn), *sync]
    at_edge = ((get('vx') > 0) & (get('origin_x') > 128)) | ((get('vx') < 0) & (get('origin_x') < -128))
    # Hyudoro_atak0: fly to screen edge ($A0/$1A0), flip inward & start 60-tick wait w/o damage
    atak0 = [
        *_ghost_bob(), *move_screen, *sync,
        when(at_edge, [put('state', 4), put('flip', 0 - FACE), put('vx', 0 - get('vx')), put('timer', 60)]),
    ]
    # Hyudoro_atak1: wait 60 ticks at screen edge before converting to world coords & enabling $D7 damage
    atak1 = [*sync, put('timer', TIME - 1), when(TIME < 1, [put('state', 5), put('vy', -1)])]
    # Hyudoro_atak2: fixed velocity (+/-2, -1) in world space until offscreen (.fout0)
    atak2 = [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        when(~on_screen(c, 16, 20), [put('state', 0), put('visible', 0), put('cooldown', 0)]),
    ]
    # after 5 + 5 + 5 + 4 + 4 ticks, $F4 frees the slot but Hyudoro_body_fout0 still draws the last frame
    fout = [
        when(~get('vy').eq(-1), sync),
        put('timer', TIME - 1),
        when(TIME < 1, [put('state', 0)]),
    ]
    return when(st.eq(1), move0, else_=[
        when(st.eq(2), chg0, else_=[
            when(st.eq(3), atak0, else_=[
                when(st.eq(4), atak1, else_=[
                    when(st.eq(5), atak2, else_=fout),
                ]),
            ]),
        ]),
    ])


def _ghost_controller(c):
    # Hyudoro_ctr runs before the bodies. count occupied slots once, including attacks fading in the dark
    count = sum(get('state', i) > 0 for i, row in enumerate(c['rows'], 1) if row['kind'] == 'ghost')
    delay = V.soz_ghost_delay
    return when(PART.eq(0), [
        V.soz_ghost_ticks.set(0), V.soz_ghost_touch.set(0), V.soz_ghost_partner.set(0),
        when(FREE & ~V.soz_arena & (DARK > 0), [
            V.obj_ax.set(count), V.obj_ay.set(1 + (DARK > 1) + (DARK > 3)),
            # the wait pauses in the light or at capacity. only the first vacant slot spends the grant
            when(V.obj_ax < V.obj_ay, [
                when(delay > 0, [delay.change(-1)], else_=[
                    V.soz_ghost_ticks.set(1), when(V.obj_ax + 1 < V.obj_ay, [delay.set(63)]),
                ]),
            ]),
        ]),
    ])


def _ghost(c):
    return [
        _ghost_controller(c),
        when(get('state').eq(0), [
            put('visible', 0), when(V.soz_ghost_ticks, _ghost_spawn()),
        ], else_=[
            when(~FREE, [put('state', 0), put('visible', 0), put('cooldown', 0)], else_=[
                _ghost_step(c),
                when(get('state') > 0, [_ghost_frame()]),
                when((DARK.eq(0) | V.soz_arena) & (get('state') > 0) & (get('state') < 6), _dissolve()),
            ]),
        ]),
    ]


def _away_delete(c):
    # Sprite_CheckDeleteTouch, vertical strip reloads & enemy child cleanup still run outside near(800, 560)
    on = c['onKind']
    parents = tuple(k for k in ('skorp', 'sandworm', 'rockn') if c['live'](k))
    away_parents = tuple(k for k in parents if k != 'sandworm')
    children = tuple(k for k in ('tail', 'shell', 'eyes') if c['live'](k))
    blocks = []
    if parents:
        # sandworm runs its own wait & delete checks in _worm even outside near
        blocks.append(when(c['is'](*parents), [
            when(get('state').eq(-3), _check_suppressed(c), else_=[
                when(~near(800, 560) & c['is'](*away_parents) & ~get('state').eq(0) & _out_of_range(get('x')),
                     _enemy_reset(c)),
            ] if away_parents else None),
        ]))
    if children:
        blocks.append(when(c['is'](*children) & ~near(800, 560) & ~_awake(), [
            on('tail', [put('visible', 0), put('state', 0), put('timer', 0), put('contact_face', 0),
                        put('x', X), put('y', Y)]),
            on('shell', hide_shell()),
            on('eyes', _eyes_hide()),
        ]))
    return blocks


def position(c):
    return [
        c['onKind']('ghost', _ghost(c)),
        c['onKind']('burst', _burst()),
        *_away_delete(c), *_worm(c),
    ]


def motion(c):
    on = c['onKind']
    return [
        on('skorp', _skorp(c)), on('tail', _tail(c)),
        *_rockn(c), *_capsule(c),
    ]


def _touch(c, width, height):
    # Touch_Width and Touch_Height include both edges. the decoded boxes already include an 8 by 11 player
    dx = floor(V.player_x) - floor(get('x'))
    dy = c['wdy'](_player_down(c) - floor(0 - get('y')))
    return ~(abs_(dx) > width) & ~(abs_(dy) > height + _player_radius(c) - 14)


def _source_attack(c, yes, no=None):
    # Check_TailsAttack (179941) & Touch_Enemy (20935) measure GetArcTan from shifted source centers, w/ (0,0) -> $40
    if not c['chars']:
        return [when(c['attacking'](), yes, else_=no)]
    attack = c['attacking']() | (V.s3k_char_attack.eq(2) & V.obj_player_dx.eq(0) & V.obj_player_dy.eq(0))
    restore = [V.obj_player_dx.set(V.obj_ax), V.obj_player_dy.set(V.obj_ay)]
    return [
        V.obj_ax.set(V.obj_player_dx), V.obj_ay.set(V.obj_player_dy),
        V.obj_player_dx.set(floor(get('x')) - floor(V.player_x)),
        V.obj_player_dy.set(c['wdy'](_player_down(c) - floor(0 - get('y')))),
        when(attack, [*restore, *yes], else_=[*restore, *(no or [])] if no else restore),
    ]


def _ghost_contact(c):
    # Touch_Special returns on the first hit per player. save the lead's attack as a negative row
    lead, partner = V.soz_ghost_touch, V.soz_ghost_partner
    return when(V.s3k_p2_pass, [
        when(partner.eq(0), [
            partner.set(V.obj_i), *_source_attack(c, _dissolve(), damage()),
        ]),
    ], else_=[
        when(lead.eq(0), _source_attack(c, [lead.set(0 - V.obj_i)], [lead.set(V.obj_i)])),
    ])


def settle_ghost_contact():
    # Check_PlayerCollision selects player two for both 2 and 3. a different row still owes player one a hit
    lead = V.soz_ghost_touch
    return when(~lead.eq(0), [
        when(~abs_(lead).eq(V.soz_ghost_partner), [
            V.obj_i.set(abs_(lead)),
            when(get('state').eq(5), [when(lead < 0, _dissolve(), else_=damage())]),
        ]),
        lead.set(0),
    ])


def contact(c):
    on = c['onKind']
    ghost_w, ghost_h = _HAZARD_BOXES['ghost']
    tail_w, tail_h = _HAZARD_BOXES['tail']
    seg_w, seg_h = _HAZARD_BOXES['segment']
    return [
        on('button', [when(~FREE & V.obj_checkpoint_number.eq(0) & _p1_alive() & V.obj_standing.eq(V.obj_i), [
            # soz_pyramid arms this press to 2 so the six burst children launch at their starting offsets next tick
            FREE.set(1), V.soz_burst.set(1), V.soz_ghost_ticks.set(0),
            call('soz_capsule_checkpoint'), broadcast('sfx_switch'),
        ])]),
        # Hyudoro_atak1 sets $D7 only after the 60-tick edge wait
        on('ghost', [when(get('visible').eq(1) & get('state').eq(5) & (DARK > 0) & FREE & ~V.soz_arena
                          & _touch(c, ghost_w, ghost_h), [_ghost_contact(c)])]),
        on('tail', [when(PART.eq(6) & get('visible').eq(1) & get('active', PARENT).eq(1) & _touch(c, tail_w, tail_h),
                         damage())]),
        # loc_8EAD2 gives sandworm segments $8B (hurt even while attacking)
        on('segment', [when(get('state').eq(1) & get('visible').eq(1) & _awake() & _touch(c, seg_w, seg_h),
                            damage())]),
    ]


def enemies(c):
    rockn_w, rockn_h = _HAZARD_BOXES['rockn']
    dx = floor(V.player_x) - floor(get('x'))
    dy = c['wdy'](_player_down(c) - floor(0 - get('y')))
    inside = ~(dx < -rockn_w) & (dx < rockn_w) & ~(dy < -rockn_h) & (dy < rockn_h)
    return [
        *[c['onKind'](kind, [when(get('visible').eq(1) & (_touch(c, width, height) | hit_request()),
                                  _source_attack(c, [call('s3k_object_defeat')], damage()))])
          for kind, width, height in _ENEMY_BOXES],
        # Obj_Rockn sets $D9 (harmless in Touch_Special); sub_8EEF4 defeats on grounded attack inside word_8EF14
        c['onKind']('rockn', [when(get('visible').eq(1) & V.grounded.eq(1) & inside, _source_attack(c, [
            call('s3k_object_defeat'), *retire_rockn_children(),
        ]))]),
    ]
