# zones/flying-battery/objects/emitters.py
# run missile volleys, compress the launch pads and move their individual flames

from engine.core.blocks import L, V, abs_, broadcast, call, cos, floor, repeat, when
from engine.core.tables import read_table
from engine.objects.kinds import replace_collision
from engine.objects.rows import all_, any_, damage, get, on_screen, put, touch
from engine.objects.terrain import FLOOR, object_sensor
from engine.player.sidekick import passing
from zones.flying_battery.objects.machinery import FORCED_ROLL, HOME_X, HOME_Y, STANDING, SUB, rider_span

PARENT = get('parent')
AGE = get('timer')
SLOT = get('range')
CLOCK = V.fbz_clock
# a launcher never moves, so its vy column tracks its lifecycle: 0 unloaded, 1 loaded unseen, 2 seen
SEEN = get('vy')


def missile_drift():
    return read_table('zones/flying-battery/assets/tables/objects-emitters.json', 'DRIFT', list, 8)


def _launcher_on_screen(c):
    # Render_Sprites (loc_1AD54): left & top take the 16 px box edge pixel, right & bottom exclude it;
    # LevelSetup sets Screen_Y_wrap_value = $FFF, and the viewport extents adapt to the active view profile
    view = c['view']
    half_w, half_h = view['halfWidth'], view['height'] // 2
    dx = floor(get('x')) - floor(V.camera_x)
    y_off = (floor(0 - get('y')) - floor(0 - V.camera_y) + half_h + 16) % 4096
    return all_(~(dx < -(half_w + 16)), dx < half_w + 16, y_off < view['height'] + 32)


def _in_x_range(view):
    # Sprite_OnScreen_Test (loc_1B590): keep 128 px left & 192 px right coarse margins around the active view;
    # at width 320 this equals (x & $FF80) - ((cam_left - $80) & $FF80) <= $280 w/o 640-wide chunk rounding loss
    half_w = view['halfWidth']
    return all_(
        ~(V.obj_ax < floor((V.camera_x - (half_w + 128)) / 128)),
        ~(V.obj_ax > floor((V.camera_x + half_w + 192) / 128)),
    )


def _in_y_range(view):
    # Load_Sprites (loc_1B84A & loc_1BA92): dormant placement loads only inside [d3, d4] around camera y;
    # at height 224 this equals max(0, (cam_top & $FF80) - $80) <= (y & $FFF) <= (cam_top & $FF80) + $200
    half_h = view['height'] // 2
    return all_(
        ~(V.obj_ay < floor((0 - V.camera_y - (half_h + 128)) / 128) * 128),
        ~(V.obj_ay > floor((0 - V.camera_y + (half_h + 288)) / 128) * 128),
    )


def _volley(c):
    # all ten launchers use three shots, seventeen ticks apart. keep the lid open eight more ticks
    ready = ((CLOCK + floor(SUB / 16) % 8 * 16) % 256).eq(0)
    view = c['view']
    in_x = _in_x_range(view)
    step = [
        # a fifth hit breaks the barrier one tick later (loc_3C636 ran before loc_3C6CC in slot order)
        when(get('state').eq(-2), [put('state', 0)]),
        when(get('state').eq(-1), [put('state', -2)]),
        # loc_3C526 waits for the first sight of it. after that loc_3C534 reads the clock alone, on screen or off
        when(SEEN.eq(1) & _launcher_on_screen(c), [put('vy', 2)]),
        when(AGE.eq(0) & ready & SEEN.eq(2), [put('frame', 1)]),
        when(get('frame'), [
            put('timer', AGE + 1),
            when(AGE > 42, [put('timer', 0), put('frame', 0)]),
        ]),
        # Sprite_OnScreen_Test runs after the launcher step (loc_3C60C). deleting an intact launcher zeroes $40(a0)
        # before loc_3C636 runs on the same tick, so its barrier breaks now while any shot fired this tick still spawns
        when(~in_x, [
            put('vy', 0), put('frame', 0),
            when(get('state') > 0, [put('state', -2)]),
        ]),
    ]
    reload = [
        put('vy', 1), put('vx', 0), put('timer', 0), put('frame', 0),
        put('state', 5 * (SUB > 127)),
    ]
    clear = [put('timer', 0), put('frame', 0), put('vx', 0), put('state', 0)]
    return [
        V.obj_ax.set(floor(get('x') / 128)),
        when(SEEN > 0, step, else_=[
            when(in_x, [
                V.obj_ay.set(floor(0 - get('y')) % 4096),
                when(_in_y_range(view), reload, else_=clear),
            ], else_=clear),
        ]),
    ]


def _explode():
    return [V.obj_effect_type.set(4), call('s3k_spawn_effect')]


def _impact():
    hits = get('state', PARENT)
    floor_check = [
        V.s3k_sensor_x.set(get('x')), V.s3k_sensor_y.set(0 - floor(0 - get('y')) - 12),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(FLOOR),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(0), object_sensor(),
        when(V.s3k_sensor_found, [put('y', get('y') - V.s3k_sensor_distance + 1), put('timer', 1)]),
        when(get('y') < HOME_Y - 256, [put('visible', 0), put('state', 0)]),
    ]
    return [
        when(get('state') > 0, [
            when(get('y') < HOME_Y + 68, [
                put('y', HOME_Y + 68), put('timer', 1),
                when(hits.eq(1), [put('state', -1, PARENT)], else_=[put('state', hits - 1, PARENT)]),
            ]),
        ], else_=floor_check),
    ]


def _rocket():
    # word_3C612 changes horizontal drift only near the apex. sound & cursor advance only on free slot (loc_3C552)
    cursor = get('vx', PARENT)
    speed = get('vy')
    return [
        when(get('timer', PARENT).eq(1 + SLOT * 17) & get('visible').eq(0), [
            put('x', HOME_X), put('y', HOME_Y - 2), put('vy', 6), put('vx', L.fbz_missile_drift[cursor + 1]),
            put('vx', (cursor + 1) % 8, PARENT), put('frame', 2), put('visible', 1),
            put('timer', 0), put('state', (get('state', PARENT) > 0) * 1),
            broadcast('sfx_level_projectile'),
        ]),
        when(get('visible'), [
            # loc_3C768 turns into Obj_Explosion one tick after impact, four pixels lower
            when(AGE.eq(1), [
                put('y', get('y') - 4), put('visible', 0), put('timer', 0), put('state', 0),
                *_explode(), broadcast('sfx_explode'),
            ], else_=[
                # decouple airborne rockets once their launcher unloads or loses its barrier (loc_3C716)
                when(~(get('state', PARENT) > 0), [put('state', 0)]),
                put('y', get('y') + speed),
                when(speed > 0, [
                    put('vy', speed - 24 / 256), when(~(speed > 0), [put('frame', 3)]),
                ], else_=[put('vy', speed - 16 / 256), *_impact()]),
                when(abs_(speed) < 464 / 256, [put('x', get('x') + get('vx'))]),
            ]),
        ]),
    ]


def _barrier(c):
    slot = V.obj_projectile_slot
    debris = []
    for dx, dy in ((-24, -2), (-8, 4), (8, -4), (24, 2)):
        debris += [*_explode(), when(slot > 0, [put('x', HOME_X + dx, slot), put('y', HOME_Y + dy, slot)])]
    return [
        when(get('state', PARENT).eq(-2) & get('visible'), [
            put('visible', 0), *replace_collision(c, 0, 32, 8),
            *debris, broadcast('sfx_tube_launcher'),
        ]),
        when(get('vy', PARENT).eq(0) & get('visible'), [
            put('visible', 0), *replace_collision(c, 0, 32, 8),
        ]),
        when((get('state', PARENT) > 0) & ~get('visible'), [
            put('visible', 1), *replace_collision(c, 1, 32, 8),
        ]),
    ]


def _pad(c):
    # both riders share the same compression. wrap past 60 so a held tick cannot stick the pad
    occupied = STANDING
    if c['chars']:
        occupied = occupied | (passing() & V.s3k_p2_obj_standing.eq(V.obj_i))
    return [
        when(SUB < 128, [
            when(occupied, [
                put('frame', 2), put('state', 0),
                when(AGE > 59, [put('timer', 1)], else_=[put('timer', AGE + 1)]),
            ], else_=[put('frame', 1), put('timer', 0)]),
        ]),
        when(~get('frame').eq(2) & (CLOCK % 4).eq(0) & on_screen(c, 16, 16), [
            when((CLOCK % 16).eq(0), [broadcast('sfx_flamethrower_loud')]),
            when(SUB.eq(64), [put('state', (get('state') + 2) % 256)],
                 else_=[put('state', (get('state') - 4) % 128)]),
        ]),
    ]


def _nozzle():
    offset = floor(8 * cos(get('state', PARENT) * 360 / 256))
    return [when(~SLOT.eq(0), [
        when(SUB.eq(64), [put('x', HOME_X + 8 * get('flip')), put('frame', 16 * (get('flip') < 0))], else_=[
            put('x', HOME_X + SLOT * offset), put('frame', 16 * (SLOT * offset < 0)),
        ]),
    ])]


def _jet(c):
    # four slots per nozzle cover the sixteen live ticks. jets already emitted survive compression
    direction = 1 - 2 * (SLOT < 0)
    wave = cos(get('state', PARENT) * 360 / 256)
    emit = (CLOCK % 16).eq((abs_(SLOT) - 1) * 4) & ~get('frame', PARENT).eq(2)
    return [
        when(emit & on_screen(c, 16, 16, PARENT), [
            put('timer', 16), put('visible', 1), put('state', floor(CLOCK / 3) % 4),
            when(SUB.eq(64), [
                put('x', HOME_X + 16 * get('flip')), put('vx', (2.5 + 1.5 * wave) * get('flip')),
            ], else_=[put('x', HOME_X + floor(16 * direction * wave)), put('vx', 4 * direction * wave)]),
        ]),
        when(AGE > 0, [
            put('x', get('x') + get('vx')), put('timer', AGE - 1),
            put('frame', 4 + 4 * (AGE > 5) + 4 * (AGE > 11) + (get('state') - AGE) % 4),
        ], else_=[put('visible', 0)]),
    ]


def missiles(c):
    on = c['onKind']
    return [on('missile', _volley(c)), on('rocket', _rocket()), on('missile-barrier', _barrier(c))]


def missiles_away(c):
    # afterWindow hook for retained missile families: finish unloads & advance airborne rockets past 3,000 px cuts
    span = c['spans'].get(1)
    if not span:
        return []
    first, last = span['objects']
    rows = c['rows']
    out_of_win = ((V.obj_i < V.obj_win_obj_lo) | (V.obj_i > V.obj_win_obj_hi)) & get('win_roaming').eq(0)
    steps = []
    for row in range(first, last + 1):
        if rows[row - 1]['kind'] != 'missile':
            continue
        count = 1
        while row + count <= last and rows[row + count - 1].get('parent') == row:
            count += 1
        rockets = [r for r in range(row + 1, row + count) if rows[r - 1]['kind'] == 'rocket']
        family_out = (row < V.obj_win_obj_lo) | (row + count - 1 > V.obj_win_obj_hi)
        busy = any_(
            get('vy', row) > 0, ~get('state', row).eq(0),
            *(get('visible', r) > 0 for r in rockets),
        )
        steps.append(when(all_(family_out, get('active', row) > 0, busy), [
            V.obj_i.set(row),
            repeat(count, [when(out_of_win, [call('s3k_object_row')]), V.obj_i.change(1)]),
        ]))
    return [when(V.s3k_act.eq(1), steps)] if steps else []


def flames(c):
    on = c['onKind']
    return [on('flame', _pad(c)), on('nozzle', _nozzle()), on('jet', _jet(c))]


def motion(c):
    return [*missiles(c), *flames(c)]


def _pad_contact():
    # standing_carry ran before movement. drop this rider's stale row before checking the shared timer
    feet = V.player_y - V.collision_radius
    supported = V.grounded & rider_span(V.obj_i) & feet.eq(get('y') + get('top'))
    launch = [
        V.obj_standing.set(0), V.launch_vy.set(16 - 6 * (floor(SUB / 2) % 2)),
        V.launch_vx.set(V.vx), V.launch_preserve_vx.set(1),
        # sub_3CBCE ends an auto-spin's forced roll w/ the launch
        call('physics_launch'), V[FORCED_ROLL].set(0), broadcast('sfx_spring'),
    ]
    return [when(STANDING, [
        when(supported, [when(AGE.eq(60), launch)], else_=[V.obj_standing.set(0)]),
    ])]


def contact(c):
    on = c['onKind']
    return [
        on('rocket', [when(get('visible') & get('frame').eq(3) & touch(4, 8), damage())]),
        on('jet', [when(get('visible') & ~V.obj_shield.eq(5) & touch(4, 4), damage())]),
        on('flame', _pad_contact()),
    ]
