# zones/flying-battery/objects/threats.py
# track local hazards, prison payloads and attacks against the live player

from engine.core.animate import flicker
from engine.core.blocks import L, V, abs_, broadcast, call, floor, repeat, sin, when
from engine.objects.kinds import in_source_range, source_range_offset
from engine.objects.rows import all_, damage, get, hit_request, near, put, touch
from engine.objects.terrain import FLOOR, SIDE, object_sensor
from engine.player import knuckles
from engine.player.characters import CHAR, P1, P2, source_radius
from engine.player.sidekick import passing
from engine.player.sidekick_ai import ROUTINE
from zones.flying_battery.objects.machinery import HOME_X, HOME_Y, POWER, STANDING, SUB, TICK

# the object's whole pixel row, counted down as the source's y_pos word is
ROW = floor(0 - get('y'))


def _on_screen(c, mx, my, x=None, y=None):
    # Render_Sprites (loc_1AD54) keeps the left & top margins and drops the right & bottom ones on whole pixels
    # it ran after the last tick on this camera, so a row that has moved since passes the point it was drawn at
    view = c['view']
    dx = floor(get('x') if x is None else x) - floor(V.camera_x)
    dy = (ROW if y is None else floor(0 - y)) - floor(0 - V.camera_y)
    half_w, half_h = view['halfWidth'], view['height'] // 2
    return all_(~(dx < -(half_w + mx)), dx < half_w + mx, ~(dy < -(half_h + my)), dy < half_h + my)


def _in_shell_bounds(c, row=None):
    # Sprite_CheckDeleteTouchXY (179118): source x range & y within [cam_top - 128, cam_bottom + 160] on whole pixels
    view = c['view']
    half_h = view['height'] // 2
    y_row = ROW if row is None else floor(0 - get('y', row))
    return [
        V.obj_ax.set(source_range_offset(view, get('x', row))),
        V.obj_ay.set(y_row - floor(0 - V.camera_y)),
    ], all_(in_source_range(view, V.obj_ax), ~(V.obj_ay < -(half_h + 128)), ~(V.obj_ay > half_h + 160))


def _fresh_slot(c, slot):
    # a pooled row can still carry the previous occupant's position from hfr_record
    return [L.hfr_prev_tick.replace(slot, -1)] if c['view']['interpolated'] else []


def _unlist(slot, rows):
    index = rows.index_of(slot)
    return when(index > 0, [rows.remove(index)])


def _first_tick_enlist(c, slot):
    view = c['view']
    near_slot = all_(abs_(get('x', slot) - V.player_x) < 800, abs_(get('y', slot) - V.player_y) < 560)
    shown_slot = all_(abs_(get('x', slot) - V.camera_x) < view['halfWidth'] + 80,
                      abs_(get('y', slot) - V.camera_y) < view['height'] / 2 + 70)
    return [
        when(near_slot & L.obj_nearby.index_of(slot).eq(0), [L.obj_nearby.append(slot)]),
        when(shown_slot, [L.obj_slots.append(slot)]),
    ]


def _shoot(c, offset, velocity, width, spec, *, sfx=None):
    slot = V.obj_projectile_slot
    state, frame, life = spec
    extra = [put('timer', life, slot)] if life is not None else []
    sound = [broadcast(sfx)] if sfx is not None else []
    first_tick = []
    if state == 0:
        extra.append(put('range', 0, slot))
        measure, in_bounds = _in_shell_bounds(c, slot)
        # act 2 and roaming rows run after the projectile pool; step & enlist a borrowed shell now (loc_86D4A)
        first_tick = [when((slot < V.obj_i) | get('win_roaming').eq(1), [
            put('timer', get('timer', slot) - 1, slot),
            put('x', get('x', slot) + get('vx', slot), slot),
            put('y', get('y', slot) + get('vy', slot), slot),
            put('vy', get('vy', slot) - 0x38 / 256, slot),
            put('frame', 6, slot), put('range', 1, slot),
            *measure,
            when(in_bounds, _first_tick_enlist(c, slot), else_=[
                put('timer', 0, slot), put('active', 0, slot),
            ]),
        ])]
    elif state == 1:
        # act 2 and roaming launchers run after the pool; mirror AllocateObjectAfterCurrent's same-tick step
        first_tick = [when((slot < V.obj_i) | get('win_roaming').eq(1), [
            put('timer', get('timer', slot) - 1, slot),
            put('x', get('x', slot) + get('vx', slot), slot),
            put('y', get('y', slot) + get('vy', slot), slot),
            when((V.fbz_missile_tick % 4).eq(0), [put('frame', 9 - get('frame', slot), slot)]),
            *_first_tick_enlist(c, slot),
        ])]
    return [
        call('s3k_spawn_projectile'),
        when(slot > 0, [
            # a shot takes the launcher's place in contact & draw order, even if its old occupant just expired
            _unlist(slot, L.obj_nearby), _unlist(slot, L.obj_slots),
            *_fresh_slot(c, slot),
            put('x', floor(get('x')) + offset[0], slot), put('y', offset[1] - ROW, slot),
            put('vx', velocity[0], slot), put('vy', velocity[1], slot), put('flip', get('flip'), slot),
            put('width', width, slot), put('cooldown', 0, slot), put('visible', 1, slot),
            put('state', state, slot), put('frame', frame, slot), *extra, *sound, *first_tick,
        ]),
    ]


def _sensor(direction, mask, radius, span, ahead=0):
    # ObjCheckFloorDist & ObjCheckCeilingDist read whole pixels & answer 0 on the last open row
    # a floor ray starts one row down to match, since the shared sensor answers 0 on the surface itself
    edge = radius if direction else 0 - radius - 1
    return [
        V.s3k_sensor_x.set(floor(get('x') + ahead)), V.s3k_sensor_y.set(edge - ROW),
        V.s3k_sensor_direction.set(direction), V.s3k_sensor_mask.set(mask),
        V.s3k_sensor_min.set(span[0]), V.s3k_sensor_max.set(span[1]), object_sensor(),
    ]


def _wait_offscreen(c, setup):
    # Obj_WaitOffscreen (180357): stay hidden and untouchable until the setup tick
    # timer 0 loads w/o a drawn frame to test yet, 1 waits for one on screen & 2 is the restored object's first run
    timer = get('timer')
    return when(timer > 1, [put('visible', 1), *setup], else_=[
        put('visible', 0),
        when(timer.eq(0) | _on_screen(c, 32, 32), [put('timer', timer + 1)]),
    ])


def _leave_range(c):
    # Sprite_CheckDeleteTouch (179098): placed enemies reset to home & load again; prisoners vanish for good
    # loc_89C34 creates & checks prisoners as the prison opens, so a cut before their first tick here counts too
    view = c['view']
    return [
        V.obj_ax.set(source_range_offset(view, get('x'))),
        when(~in_source_range(view, V.obj_ax), [
            when(get('parent') > 0, [
                when(get('state', get('parent')).eq(1), [put('active', 0), put('visible', 0)]),
            ], else_=[
                when(get('state') > 0, [call('s3k_object_home')]), put('timer', 0), put('visible', 0),
            ]),
        ]),
    ]


def away(c):
    # Sprite_CheckDeleteTouch (179098) & Obj_WaitOffscreen (180357) for window rows outside near(800, 560)
    check = when(~near(800, 560), [
        *_leave_range(c),
        when(get('parent').eq(0) & get('state').eq(0) & get('visible').eq(1), [put('visible', 0)]),
    ])
    return [c['onKind'](kind, [check]) for kind in ('blaster', 'squeek', 'mouse')]


def launcher_away(c):
    # a wall launcher only counts down on screen, but it recovers & unloads wherever the player is
    recover = _launcher_loaded(c, [when(get('state').eq(2), _launcher_recovery())])
    return [c['onKind']('wall-missile', [when(~near(800, 560), recover)])]


def home_resets(c):
    # waiting placements stay hidden until Obj_WaitOffscreen finishes; freed prisoners stay gone on unload
    enemies = tuple(kind for kind in ('blaster', 'squeek', 'mouse') if c['live'](kind))
    if not enemies:
        return []
    return [
        when(c['rowIs'](*enemies), [
            put('visible', 0),
            when(get('parent') > 0, [when(get('state', get('parent')).eq(1), [put('active', 0)])]),
        ]),
    ]


def _player_radius(c):
    radius = source_radius(c['chars'])
    if not c['chars']:
        return radius
    # Knux_Test_For_Glide (32602) sets y_radius $A through slide, climb & ledge until fall or landing
    compact = V.s3k_char.eq(CHAR['knuckles']) & (
        V.s3k_char_state.eq(knuckles.GLIDE)
        | ((V.s3k_char_state > knuckles.FALL) & ~(V.s3k_char_state > knuckles.LEDGE))
    )
    return radius + (10 - radius) * compact


def _blaster_target(c):
    # Find_SonicTails (178334): horizontally nearer live player (tie -> P1), level or above, < 128 px, aligned
    # it compares centres at the real radius. feet rest one row lower here than the source's
    def above(player, radius):
        return ROW + 1 - floor(player.collision_radius - player.player_y - radius)

    pick = [V.obj_ax.set(floor(get('x')) - floor(P1.player_x)), V.obj_ay.set(above(P1, _player_radius(c)))]
    if c['chars']:
        # include fly-in (mode 2 routine 4) & scripted (mode 3); exclude solo (0), parked (5) & off-map respawn wait
        partner = passing() | V.s3k_sidekick.eq(3) | (V.s3k_sidekick.eq(2) & V.s3k_cpu_routine.eq(ROUTINE['fly_in']))
        p2_dx = floor(get('x')) - floor(P2.player_x)
        pick.append(when(partner & (abs_(p2_dx) < abs_(V.obj_ax)), [
            V.obj_ax.set(p2_dx), V.obj_ay.set(above(P2, 15 - P2.rolling)),
        ]))
    aligned = ~(V.obj_ay < 0) & (abs_(V.obj_ax) < 128) & get('flip').eq(1 - 2 * (V.obj_ax < 0))
    return pick, aligned


def _blaster_magnetic():
    # states 11..14 rise, 21..24 hold ceiling, 31..34 fall; low digit keeps interrupted routine ($3D)
    rising = [
        put('vy', get('vy') + 0x20 / 256), put('y', get('y') + get('vy')),
        *_sensor(2, SIDE, 14, (-16, 0)),
        # loc_895C6 adds the signed overlap, which pulls it further into the ceiling instead of out
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
            put('y', get('y') - V.s3k_sensor_distance), put('vy', 0), put('state', get('state') + 10),
        ]),
    ]
    falling = [
        put('vy', get('vy') - 0x20 / 256), put('y', get('y') + get('vy')),
        *_sensor(0, FLOOR, 14, (-16, 0)),
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), [
            put('y', get('y') - V.s3k_sensor_distance), put('vy', 0),
            put('vx', -0.5 * get('flip')), put('state', get('state') - 30),
        ]),
    ]
    return [
        when(get('state') < 20, rising, else_=[
            when(get('state') < 30, [when(~POWER, [put('state', get('state') + 10)])], else_=falling),
        ]),
    ]


def _blaster_ground(c):
    # timer is the patrol clock ($2E), contact_tick the place in the 27-tick walk, contact_face the aim & recoil count
    # each stops where it is while another routine runs
    walk, count = get('contact_tick'), get('contact_face')
    turn_soon = [put('state', 2), put('timer', 32)]
    pick, in_front = _blaster_target(c)
    patrol = [
        *pick,
        when(in_front, [put('state', 3), put('frame', 0), put('contact_face', 16)], else_=[
            put('contact_tick', (walk + 1) % 27), put('frame', (walk < 3) * 1),
            put('x', get('x') + get('vx')),
            # ObjHitFloor2_DoRoutine (178072) looks one more step ahead & follows floors from 1 px up to 11 down
            *_sensor(0, FLOOR, 14, (-16, 11), ahead=get('vx')),
            when(V.s3k_sensor_found & ~(V.s3k_sensor_distance < -1), [put('y', get('y') - V.s3k_sensor_distance)],
                 else_=turn_soon),
            # Obj_Wait fires below zero, & still runs on the tick an edge starts the turn
            put('timer', get('timer') - 1), when(get('timer') < 0, turn_soon),
        ]),
    ]
    turn = [put('timer', get('timer') - 1), when(get('timer') < 0, [
        put('flip', 0 - get('flip')), put('vx', -0.5 * get('flip')), put('state', 1),
        when(get('parent') > 0, [put('timer', 127)], else_=[put('timer', SUB * 4)]),
    ])]
    # byte_89768 takes over the walk's unspent delay: its rest, 2 more ticks from frame 0, then 39
    aim = [put('contact_face', count - 1), when(count < 0, [
        *_shoot(c, (-32 * get('flip'), 32), (-2 * get('flip'), 4), 12, (0, 5, None)),
        put('state', 4), put('contact_face', 41 - walk + 26 * (walk > 2)),
    ])]
    recoil = [put('contact_face', count - 1), put('frame', 2 * ((count > 32) & (count < 39))),
              when(count.eq(0), [put('state', 1), put('contact_tick', 26)])]
    return [
        when(get('parent').eq(0) & get('range').eq(1) & POWER, [
            put('state', get('state') + 10), put('vx', 0), put('vy', 0),
        ], else_=[
            when(get('state').eq(1), patrol, else_=[
                when(get('state').eq(2), turn, else_=[
                    when(get('state').eq(3), aim, else_=recoil),
                ]),
            ]),
        ]),
    ]


def _blaster(c):
    # Obj_Blaster (186500): ground patrol, Find_SonicTails aim, magnetic lift (sub_896D6) & prison hop (loc_89650)
    hop = [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        put('vy', get('vy') - 0x20 / 256),
        when(~(get('vy') > 0), [
            *_sensor(0, FLOOR, 14, (-16, 0)),
            when(V.s3k_sensor_found, [
                put('y', get('y') - V.s3k_sensor_distance), put('vy', 0),
                put('vx', -0.5 * get('flip')), put('timer', 63), put('contact_tick', 26), put('state', 1),
            ]),
        ]),
    ]
    released = when(get('state', get('parent')).eq(1), [
        put('visible', 1), put('x', HOME_X), put('y', HOME_Y),
        put('vx', -2 + 4 * get('range')), put('vy', 2),
        put('flip', 1 - 2 * get('range')), put('frame', 0), put('state', 8),
    ])
    placed = _wait_offscreen(c, [
        put('flip', 1 - 2 * (floor(get('x')) - floor(V.player_x) < 0)),
        put('vx', -0.5 * get('flip')), put('timer', SUB * 2), put('contact_tick', 26), put('state', 1),
    ])
    return [
        when(get('state').eq(0), [when(get('parent') > 0, [released], else_=[placed])], else_=[
            when(get('state') < 5, _blaster_ground(c), else_=[
                when(get('state').eq(8), hop, else_=_blaster_magnetic()),
            ]),
        ]),
        _leave_range(c),
    ]


def _launcher_loaded(c, body):
    # Sprite_OnScreen_Test (37302) ends both routines, so out of range the launcher reloads w/ a fresh countdown
    view = c['view']
    return [
        V.obj_ax.set(source_range_offset(view, HOME_X)),
        when(in_source_range(view, V.obj_ax), body, else_=[when(get('state') > 0, [call('s3k_object_home')])]),
    ]


def _launcher_recovery():
    # map frames 7..2 are frame 0 sunk 6..1 px into the wall. 7 holds 31 ticks & the rest 8 each
    step = V.obj_ax
    return [
        put('timer', get('timer') - 1), step.set(floor((get('timer') + 7) / 8)), when(step > 7, [step.set(7)]),
        put('frame', 4 + step.eq(1)), put('x', HOME_X + get('flip') * (step - 1) * (step > 1)),
        when(~(get('timer') > 0), [put('state', 1), put('timer', SUB * 4)]),
    ]


def _wall_missile(c):
    # Obj_FBZWallMissile (loc_3C828 / loc_3C8B6): fire on tick sub*4+1 (65/129), 79-tick recovery even on fail
    fire = [
        *_shoot(c, (0, 0), (-4 * get('flip'), 0), 16, (1, 4, 256), sfx='sfx_level_projectile'),
        put('state', 2), put('timer', 79), put('x', HOME_X + 6 * get('flip')),
    ]
    # a retry skips the priming pass. count its first visible tick immediately
    prime = [put('timer', SUB * 4), put('frame', 4), put('state', 1)]
    return _launcher_loaded(c, [
        when(get('state').eq(0) & (V.s3k_respawns > 0) & V.fbz_missile_tick.eq(1), prime),
        when(get('state').eq(0), prime, else_=[
            when(get('state').eq(1), [
                put('frame', 4),
                when(_on_screen(c, 16, 4), [put('timer', get('timer') - 1), when(get('timer') < 0, fire)]),
            ], else_=_launcher_recovery()),
        ]),
    ])


def projectile_motion(c):
    # state 0: blaster lobbed shell (gravity -$38/256, byte_89771 frames 6/6/5/5, Sprite_CheckDeleteTouchXY)
    # state 1: wall-missile (loc_3C8E8). the 16x4 flag is from the last frame drawn, so it flies one tick past the edge
    measure, in_bounds = _in_shell_bounds(c)
    return [
        when(get('state').eq(0), [
            put('vy', get('vy') - 0x38 / 256),
            put('frame', 6 - (get('range') > 1)),
            put('range', (get('range') + 1) % 4),
            *measure,
            when(in_bounds, [when(get('timer') < 2, [put('timer', 2)])], else_=[put('timer', 0)]),
        ]),
        when(get('state').eq(1), [
            when((V.fbz_missile_tick % 4).eq(0), [put('frame', 9 - get('frame'))]),
            when(_on_screen(c, 16, 4, get('x') - get('vx'), get('y') - get('vy')),
                 [when(get('timer') < 2, [put('timer', 2)])], else_=[put('timer', 0)]),
        ]),
    ]


def _squeek_swing(axis, vel, flip_col, base_frame):
    # Swing_LeftAndRight / Swing_UpAndDown (177941..178011): 0.125 step, +-4 rebound, 0 -> 33-tick pause
    turn_at = 57 - 32 * get('contact_tick')
    step = floor((get('timer') - 1) / 4) % 4
    # byte_89B52's last entry is frame 0, so the first vertical turn ends on the sideways body
    settle = [when(get('contact_tick').eq(1) & (get('timer') > 28), [put('frame', 0)])] if base_frame else []
    move = [
        put('timer', get('timer') + 1),
        when(get('timer').eq(turn_at + 2), [put(flip_col, 0 - get(flip_col))]),
        put('frame', base_frame + ((~(get('timer') < turn_at)) & (get('timer') < turn_at + 4))), *settle,
        V.obj_ax.set(get(vel) + get('contact_face') * 0.125),
        when((get('contact_face') < 0) & ~(V.obj_ax > -4), [
            put('contact_face', 1), V.obj_ax.set(V.obj_ax + 0.125),
        ], else_=[
            when((get('contact_face') > 0) & ~(V.obj_ax < 4), [
                put('contact_face', -1), V.obj_ax.set(V.obj_ax - 0.125),
            ]),
        ]),
        put(vel, V.obj_ax),
        when(V.obj_ax.eq(0), [
            put('state', 2), put('timer', 0), put('contact_tick', 0),
        ], else_=[put(axis, get(axis) + V.obj_ax)]),
    ]
    pause = [
        put('timer', get('timer') + 1),
        when(get('timer').eq(33), [put('state', 1), put('timer', 0)], else_=[
            when(get('timer').eq(9) | get('timer').eq(25), [put(flip_col, 0 - get(flip_col))]),
            put('frame', base_frame + ((step > 0) & (step < 3))),
        ]),
    ]
    return when(get('state').eq(1), move, else_=pause)


def _squeek(c, legacy=False):
    # Obj_TechnoSqueek (186816): local +-4 swing w/ 0.125 accel & 33-tick pause, plus prison hop (loc_89A5A)
    side = get('range') % 2
    spawn_x = HOME_X + (-8 + 16 * side) if legacy else HOME_X
    spawn_y = HOME_Y + 4 if legacy else HOME_Y
    init_prison = [when(get('state', get('parent')).eq(1), [
        put('visible', 1), put('x', spawn_x), put('y', spawn_y),
        put('vx', -2 + 4 * side), put('vy', 3),
        put('flip', 1 - 2 * side), put('flip_y', 1), put('frame', 0), put('state', 3),
    ])]
    init_placed = [
        when(SUB.eq(4), [
            put('flip', get('home_flip')), put('flip_y', -1),
            put('vx', 0), put('vy', -4), put('frame', 5),
            put('contact_face', 1), put('timer', 0), put('contact_tick', 1), put('state', 1),
        ], else_=[
            put('flip', -1),
            when(SUB.eq(2), [put('flip_y', -1)], else_=[put('flip_y', 1)]),
            put('vx', 4), put('vy', 0), put('frame', 0),
            put('contact_face', -1), put('timer', 0), put('contact_tick', 1), put('state', 1),
        ]),
    ]
    hop = [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        put('vy', get('vy') - 0x20 / 256),
        when(~(get('vy') > 0), [
            # ObjHitFloor_DoRoutine (178050) lands on 0, the row above the floor, not only below it
            *_sensor(0, FLOOR, 7, (-16, 0)),
            when(V.s3k_sensor_found, [
                put('y', get('y') - V.s3k_sensor_distance), put('vy', 0),
                put('vx', -4 * get('flip')), put('contact_face', get('flip')),
                put('timer', 0), put('contact_tick', 1), put('state', 1),
            ]),
        ]),
    ]
    horiz = _squeek_swing('x', 'vx', 'flip', 0)
    if legacy:
        return [
            when(get('state').eq(0), init_prison, else_=[
                when(get('state').eq(3), hop, else_=horiz),
            ]),
            _leave_range(c),
        ]
    vert = _squeek_swing('y', 'vy', 'flip_y', 5)
    return [
        when(get('state').eq(0), [
            when(get('parent') > 0, init_prison, else_=[_wait_offscreen(c, init_placed)]),
        ], else_=[
            when(get('state').eq(3), hop, else_=[
                when(get('parent').eq(0) & SUB.eq(4), vert, else_=horiz),
            ]),
        ]),
        _leave_range(c),
    ]


def _cargo():
    parent, i, age = get('parent'), get('range'), get('timer')
    return [when(get('state', parent).eq(1), [
        put('visible', 1), put('timer', age + 1),
        put('x', HOME_X + (2 * i - 5) * 12 * sin(age * 1.5)),
        put('y', HOME_Y + 58 * abs_(sin(age * 3))),
        put('frame', floor(TICK / 6) % 4),
        when(age > 240, [put('active', 0)]),
    ])]


def motion(c):
    on = c['onKind']
    parent = get('parent')
    cork_snap = [put('state', V.rolling * 1), *([put('timer', V.s3k_p2_rolling * 1)] if c['chars'] else [])]
    return [
        on('blaster', _blaster(c)),
        on('squeek', _squeek(c)),
        on('wall-missile', _wall_missile(c)),
        on('propeller', [put('frame', TICK % 4)]),
        on('mine', _fuse(c)),
        on('cork', cork_snap),
        on('hatch', [
            put('visible', 1),
            when(get('state', parent).eq(1), [put('frame', 12), put('y', HOME_Y - 4)],
                 else_=[put('frame', 5), put('y', HOME_Y)]),
        ]),
        on('cargo', _cargo()), on('mouse', _squeek(c, legacy=True)),
    ]


def enemies(c):
    def attack(kind):
        return c['onKind'](kind, [when(get('visible').eq(1) & (get('state') > 0) & (touch(12, 12) | hit_request()), [
            when(c['attacking'](), [call('s3k_object_defeat')], else_=damage()),
        ])])

    return [attack('blaster'), attack('squeek'), attack('mouse')]


def _open(parent):
    return [
        put('state', 1, parent), put('frame', 1, parent),
        when(get('subtype', parent).eq(1), [broadcast('sfx_ring_loss')], else_=[broadcast('sfx_switch')]),
        when(get('subtype', parent).eq(0), [repeat(5, [call('s3k_animal_spawn')])]),
    ]


def _burst(c, mask, sound='sfx_hit'):
    slot = V.obj_projectile_slot
    return [
        when((floor(mask / get('range')) % 2).eq(0), [mask.change(get('range'))]),
        put('active', 0), V.obj_effect_type.set(4), call('s3k_spawn_effect'), broadcast(sound),
        when(slot > 0, [*_fresh_slot(c, slot), _unlist(slot, L.obj_slots)]),
    ]


def _fuse(c):
    # act 2 has already stepped the pool. show the first explosion frame on the sound tick
    slot = V.obj_projectile_slot
    burst = [
        *_burst(c, V.fbz_mines, 'sfx_explode'),
        when((slot > 0) & (slot < V.obj_i), [
            put('timer', get('timer', slot) - 1, slot), *_first_tick_enlist(c, slot),
        ]),
    ]
    # loc_3C9BC enables the hurt box on underflow for one contact pass, then always explodes
    timer = get('timer')
    return [when(get('state'), [
        when(timer < 0, burst, else_=[
            put('timer', timer - 1), put('frame', flicker(c['view'], timer) * ~V.opt_flash),
        ]),
    ])]


def _mine():
    dx, dy = V.obj_player_dx, V.obj_player_dy
    return [
        when(get('state').eq(0) & (dx > -16) & ~(dx > 16) & ~(dy < -24) & (dy < 8),
             [put('state', 1), put('timer', 30)]),
        when((get('timer') < 0) & touch(8, 8), damage()),
    ]


def _cork(c):
    # sub_2A58E: landing curled breaks cork and bounces vy = 3 while keeping roll state
    rolled = [when(V.s3k_p2_pass, [V.obj_ax.set(get('timer'))], else_=[V.obj_ax.set(get('state'))])] if c['chars'] else [
        V.obj_ax.set(get('state')),
    ]
    bounce = [
        V.vy.set(3), V.rolling.set(1), V.grounded.set(0), V.obj_standing.set(0),
        V.player_pose.set('jump'), V.s3k_jumping.set(0), *_burst(c, V.fbz_cork),
    ]
    return [
        *rolled,
        when(STANDING & V.obj_ax.eq(1), bounce, else_=[
            when((touch(18, 20) | hit_request()) & c['attacking'](), _burst(c, V.fbz_cork)),
        ]),
    ]


def contact(c):
    on = c['onKind']
    parent = get('parent')
    # CollisionSizes_FBZPropeller: [$B6 (64,2), 0, $B6 (64,2), $B7 (96,2)]
    blade_hit = ((get('frame').eq(0) | get('frame').eq(2)) & touch(64, 2)) | (get('frame').eq(3) & touch(96, 2))
    return [
        on('magnet', [when((SUB < 128) & touch(12, 12), damage())]),
        on('propeller', [when(blade_hit, damage())]),
        on('mine', _mine()),
        on('cork', _cork(c)),
        on('hatch', [when(STANDING & get('state', parent).eq(0), _open(parent))]),
        on('cargo', [when(get('visible').eq(1) & touch(8, 8), [
            V.rings.change(1), put('active', 0), broadcast('sfx_ring'),
        ])]),
    ]
