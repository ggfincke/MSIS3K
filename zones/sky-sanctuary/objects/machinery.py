# zones/sky-sanctuary/objects/machinery.py
# move the sky platforms, carry riders and release the paired egg robos

from engine.core.acts import for_act
from engine.core.blocks import L, V, abs_, broadcast, call, cos, floor, held, list_, procedure, repeat, sin, when
from engine.core.tables import read_table
from engine.objects.kinds import replace_collision
from engine.objects.rows import all_, damage, get, hit_request, near, on_screen, put, touch
from engine.objects.runtime import carried_by_tails, over_top
from engine.player.characters import CHAR, P2, source_radius
from engine.player.physics import carried_tick
from engine.player.tails import ANIM
from engine.world.shake import SCREEN_SHAKE_ARRAY2
from zones.sky_sanctuary.bosses.encounters import MECHA

X, Y, SUB = get('home_x'), get('home_y'), get('subtype')
PARENT, PART, AGE = get('parent'), get('range'), get('timer')
TICK = V.stage_ticks
STANDING = V.obj_standing.eq(V.obj_i)
PRIMARY = V.s3k_p2_pass.eq(0)
ARENA_PAD = (0x1A40, -0x670)
# a cloud sinks for 7 ticks, throws its riders, then wobbles from the 9th tick on
CLOUD_TICKS, CLOUD_LAUNCH = 48, 41
# Obj_TeleporterBeam widens for 154 ticks; the rider curls at 64 & lifts from 60 down to 1
BEAM_TICKS, BEAM_ROLL = 154, 64
# the beam's centre sits $88 above its pad. Obj_57C1E's own arrival beam starts from $1000 on both maps
BEAM_RISE, ARRIVAL_BEAM = 136, 136 - 0x1000
# the flat height of byte_585B8, which every island top starts from
ISLAND_TOP = 33
# the retracting spring's half width & height, plus the engine player's radius
LATCH_REACH, LATCH_DEPTH = 35, 27


def _launch(speed, vx=None):
    return [
        V.launch_preserve_vx.set(int(vx is None)), V.launch_vx.set(0 if vx is None else vx),
        V.launch_vy.set(speed), V.obj_standing.set(0), V.obj_tunnel.set(0), V.obj_controlled.set(0),
        call('physics_launch'),
    ]


def _jump_off(vx=0, vy=6.5):
    # these rides set the source's jumping flag, so letting go of jump early still cuts the rise
    return [_launch(vy, vx), V.s3k_jumping.set(1), V.jump_cut_possible.set(1), broadcast('sfx_sk_jump')]


def _lift(c):
    # the source measures from the player's centre, which sits this far above the engine's
    return source_radius(c['chars']) - V.collision_radius


def _arc(clock, half, scale):
    # Gradual_SwingOffset & Swing_UpAndDown trace a parabola each way. positive is down
    beat = clock % half
    return beat * (half - beat) / scale * (1 - 2 * (floor(clock / half) % 2))


def _slope_pixel(offset, flip):
    return offset * flip - (flip < 0)


def slope(c):
    row = V.obj_platform_row
    offset = floor(V.player_x) - get('x', row)
    pixel = _slope_pixel(offset, get('flip', row))
    # byte_466E8 holds pixel pairs from the left edge, so the raised middle reaches one pixel further right
    reach = abs_(offset) - (offset > 0)
    return [
        # byte_46658 climbs one pixel per four. a mirrored lookup starts at the last pixel
        when(c['rowIs']('slope', index=row), [V.obj_platform_top.change(floor(pixel / 4))]),
        when(c['rowIs']('pad', index=row) & (reach < 12), [
            V.obj_platform_top.change(8), when(reach > 5, [V.obj_platform_top.change(4 - 2 * floor(reach / 2))]),
        ]),
        when(c['rowIs']('latch', index=row), [
            V.obj_platform_top.change(L.ssz_latch_heights[floor((pixel + LATCH_REACH) / 2) + 1] - 17),
        ]),
    ]


def _island_slope(row, pixel):
    # every height stream runs on into byte_58658. the row's range counts the flat pairs ahead of it
    pair = floor((pixel + get('width', row) + 8) / 2) - get('range', row) + 1
    return [when(pair > 0, [V.obj_platform_top.change(L.ssz_island_heights[pair] - ISLAND_TOP)])]


def top_contact(c, ordinary, _land):
    if not c['live']('island'):
        return ordinary
    return when(c['rowIs']('island', index=V.obj_platform_row), [call('ssz_island_contact')], else_=[ordinary])


def _island_contact(c):
    row, top = V.obj_platform_row, V.obj_platform_top
    x = get('x', row)
    pixel = _slope_pixel(floor(V.player_x) - x, get('flip', row))
    standing = V.obj_standing.eq(row)
    feet = V.player_y - V.collision_radius
    free = ~V.obj_controlled & ~V.obj_boss_controlled
    if c['chars']:
        free = free | carried_by_tails()
    # loc_1E45A reads the downward y word, so a fraction below the last accepted pixel still lands
    arrival = all_(~standing, ~(feet > top + 3), feet > top - 13)
    riding = standing & V.s3k_step_was_grounded
    higher_floor = V.grounded & (feet > top)
    release = [when(standing, [V.obj_standing.set(0)])]
    # SolidObjectTopSloped2_1P drops just this rider. earlier floors and adjacent rows keep their own contact
    return procedure('ssz_island_contact', [
        when(all_(over_top(x, get('width', row) + 8), get('active', row) > 0, V.s3k_dead.eq(0), free, ~(V.vy > 0)), [
            _island_slope(row, pixel),
            when(~higher_floor & (riding | arrival), [call('s3k_platform_land')], else_=release),
        ], else_=release),
    ], label='check the floating island',
        comment='Keep riders on the slope until they jump or leave its edge. New arrivals can land from three '
                'pixels above through twelve below, unless a higher floor already supports them.')


def _near_player(c, px, py):
    return all_(
        abs_(px - get('x')) < get('width') + 80,
        abs_(c['wdy'](py - get('y'))) < 256,
    )


# loc_1EC6C & Obj_MonitorMain stop both players & unload by x alone, so player 1's height never matters
def partner_solids(c):
    if not (c['chars'] and c['live']('island')):
        return []
    return [when(c['is']('invisible-block', 'monitor'), [call('ssz_partner_solid')])]


def _partner_solid(c):
    # the row pass itself lists solids within 800 by 560 pixels of player 1, so this adds only the ones it skips
    return procedure('ssz_partner_solid', [
        when(all_(V.s3k_sidekick > 0, ~near(800, 560), _near_player(c, P2.player_x, P2.player_y)), [
            L.obj_platforms.append(V.obj_i),
        ]),
    ], label='keep solids beside player 2',
        comment='Blocks and monitors stop both players until the camera window leaves them behind. List one near '
                'player 2 in its usual place even when player 1 is too far away to list it.')


def after_window(c):
    if not c['live']('island'):
        return []
    return for_act(c['acts'], 1, [call('ssz_islands_motion')])


def _islands_motion(c):
    # SSZ1_BackgroundInit allocates loc_57B8E before placement rows and ticks all ten every frame for both players
    want = V.obj_standing.eq(V.obj_i) | _near_player(c, V.player_x, V.player_y)
    if c['chars']:
        want = want | P2.obj_standing.eq(V.obj_i) | ((V.s3k_sidekick > 0) & _near_player(c, P2.player_x, P2.player_y))
    return procedure('ssz_islands_motion', [
        # loc_57B76 draws after the clock counts, so the islands sit one tick ahead of stage_ticks
        V.obj_ay.set(floor(_arc(TICK + 1, 257, 512))),
        V.obj_ax.set(V.obj_ay - floor(_arc(TICK, 257, 512))),
        V.obj_j.set(1), repeat(L.ssz_island_rows.length, [
            V.obj_i.set(L.ssz_island_rows[V.obj_j]),
            when(get('active') > 0, [
                put('y', Y + V.obj_ay), put('dy', V.obj_ax),
                when(want, [L.obj_platforms.insert(1, V.obj_i)]),
            ]),
            V.obj_j.change(1),
        ]),
    ], label='move the floating islands',
        comment='Move all ten cloud islands every tick and list nearby or ridden ones ahead of placement solids '
                'so both players keep live slope contact and later solid blocks still resolve overlaps.')


def _column(c):
    # loc_44B30 breaks up one tick after the landing & stays solid until the last chip's delay ends
    return [
        when(AGE > 0, [put('timer', AGE + 1), when(AGE.eq(2), [broadcast('sfx_collapse')])]),
        put('y', Y - floor(_arc(TICK + X, 161, 1024))),
        put('visible', 1 - (AGE > 0)), replace_collision(c, AGE < 52, 19, 33, solid=False),
        when(AGE > 160, [put('active', 0)]),
    ]


def _drop_plank(c):
    direction = get('state')
    width = get('width')
    riders = [(V.obj_standing, V.player_x)]
    if c['chars']:
        riders.append((V.s3k_p2_obj_standing, V.s3k_p2_player_x))
    return procedure('ssz_drop_plank', [
        when(width > 0, [
            put('width', width - 8), put('x', get('x') + 8 * direction),
            when(c['is']('slope'), [put('y', get('y') + 2 * direction * get('flip'))]),
            V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y')),
        ], else_=[put('is_platform', 0)]),
        [when(standing.eq(V.obj_i), [
            when(~get('is_platform') | ~over_top(get('x'), width + 8, x), [standing.set(0)]),
        ]) for standing, x in riders],
    ], label='drop the next plank',
        comment='Every six ticks the deck loses 16 pixels from the side the first rider touched. '
                'Move the centre by eight without carrying either rider along with it.')


def _bridge():
    return [when(AGE > 0, [
        put('visible', 0),
        when((AGE % 6).eq(0) & get('is_platform'), [call('ssz_drop_plank')]),
        put('timer', AGE + 1), when(AGE > 160, [put('active', 0)]),
    ])]


def _plank():
    time = get('timer', PARENT)
    return [when(time > 0, [
        # loc_45052 spends the first delay tick on creation, when the deck timer is already one
        when(get('state', PARENT) > 0, [put('timer', time - 6 * PART)], else_=[
            put('timer', time - 6 * (get('range', PARENT) + 1 - PART)),
        ]),
        when(AGE < 52, [
            put('visible', 1), when(AGE > 0, [put('y', Y - floor(AGE * (AGE - 1) * 7 / 64))]),
        ], else_=[put('visible', 0), put('active', 0)]),
    ])]


def _chip():
    time = get('timer', PARENT)
    fall = time - 1 - PART
    return [
        put('visible', (get('active', PARENT).eq(1) & (time > 1) & (fall < 52)) * 1),
        # a waiting chip rides the column. a falling one drops by whole pixels of its $38 gravity
        when(get('visible'), [when(fall > 0, [
            put('vy', get('vy') + 7 / 32), put('y', get('y') - floor(get('vy'))),
        ], else_=[put('vy', 0), put('y', get('y', PARENT) + Y - get('home_y', PARENT))])]),
    ]


def _stair(c, above):
    # loc_58260 & loc_582D8 compare Player_1's source centre against each piece's height
    return [
        put('visible', V.ssz_tower),
        when(V.ssz_tower & ((V.player_y + _lift(c) > Y + above) | (AGE > 0)), [
            put('timer', AGE + 1), put('y', Y - AGE * (AGE - 1) * 7 / 64),
            when(AGE > 52, [put('active', 0), put('visible', 0)]),
        ]),
    ]


def _swing():
    angle = get('timer', PARENT)
    return [
        put('visible', 1), put('x', X + 16 * PART * sin(angle)), put('y', Y - 16 * PART * cos(angle)),
    ]


def _oscillate(speed, acceleration):
    # Gradual_SwingOffset integrates 16.16 velocity, reversing through the centre of the arc
    velocity, offset = get('vy'), get('vx')
    return [
        put('vx', offset + velocity),
        when(get('state').eq(0), [
            when(offset > 0, [put('vy', velocity - acceleration)], else_=[
                put('vx', 0), put('vy', -speed), put('state', 1),
            ]),
        ], else_=[
            when(offset < 0, [put('vy', velocity + acceleration)], else_=[
                put('vx', 0), put('vy', speed), put('state', 0),
            ]),
        ]),
    ]


def _float(c):
    standing = STANDING | V.s3k_p2_obj_standing.eq(V.obj_i) if c['chars'] else STANDING
    return [
        when(standing, [when(AGE < 4, [put('timer', AGE + 1)])], else_=[when(AGE > 0, [put('timer', AGE - 1)])]),
        put('y', Y - AGE),
    ]


def _cloud():
    return [
        put('frame', 3 + floor(TICK / 12) % 5), put('y', Y - floor(_arc(TICK + X, 113, 1024))),
        when(get('cooldown') > 0, [
            put('y', get('y') - L.ssz_cloud_offsets[CLOUD_TICKS - get('cooldown')]),
            when(get('cooldown') > CLOUD_LAUNCH, [put('frame', 0)]),
        ]),
    ]


def _puff():
    # word_466C8 launches two pairs at different heights. sub_45364 takes a quarter off their speed each tick
    age = CLOUD_LAUNCH - get('cooldown', PARENT)
    outer = PART > 1
    direction = 2 * (PART % 2) - 1
    speed, base = get('vx'), get('vy')
    start = 12 + 4 * outer
    aside = direction * (get('state', PARENT) - X)
    return [
        # loc_452DA drops a puff that would start beyond the cloud's edge
        put('visible', ((age > -1) & (age < 18) & ~(aside + start > 24) & ~V.opt_detail) * 1),
        when(age.eq(0), [put('vx', 1), put('vy', get('y', PARENT) + 16 - 4 * outer)]),
        when(get('visible'), [
            put('vx', speed * 0.75), put('frame', 1 + (age > 11)),
            put('x', get('state', PARENT) + direction * (start + (11 + 9 * outer) * (1 - speed))),
            put('y', base + (16 - 8 * outer) * (1 - speed)),
        ]),
    ]


def arena_pad():
    return X.eq(ARENA_PAD[0]) & Y.eq(ARENA_PAD[1]) & SUB.eq(0)


def entry_pad():
    return X.eq(0x100) | X.eq(0xA0)


def beam(*, respawn=False):
    entering = entry_pad() & V.ssz_pad.eq(0) & ((V.ssz_intro > 0) | (V.ssz_float > 15))
    boarded = V.ssz_pad.eq(PARENT) & (V.ssz_charge < BEAM_TICKS - 16) & (
        (V.ssz_charge > 0) | (V.ssz_travel > 0) | (V.ssz_float > 15)
    )
    # objects_reset draws once before the first climb. a death restart already runs inside a play tick
    climbing = V.ssz_intro > 1
    if not respawn:
        climbing = climbing & get('state').eq(1)
    step = 8 * climbing + 16 * (V.ssz_charge.eq(0) & (V.ssz_travel > 1))
    middle = V.camera_y + 8 + step
    return [
        put('frame', 4 + floor(TICK / 3) % 3), put('y', Y + BEAM_RISE),
        # loc_459D6 raises the beam to $68 under the camera's top once its own base falls below that
        when(entering | boarded, [
            when(V.ssz_pad.eq(0), [put('y', ARRIVAL_BEAM)]), when(get('y') < middle, [put('y', middle)]),
        ]),
        put('state', (entering | boarded) * 1), put('visible', (get('state').eq(1) & ~V.opt_flash) * 1),
    ]


def _pad(c):
    locked = (SUB.eq(0xAA) & ~V.ssz_ghz) | (SUB.eq(0xF6) & ~V.ssz_mtz)
    normal = [
        when(locked, [put('state', 32)], else_=[
            when((get('state') > 0) & (TICK % 4).eq(0), [put('state', get('state') - 1)]),
        ]),
        put('y', Y - get('state')), put('visible', get('state').eq(0) * 1),
        replace_collision(c, get('state').eq(0), 27, 9, solid=False),
    ]
    if not c['has'](1):
        return normal
    # loc_45A72 only draws this pad. mecha's first crossing starts its destruction
    return [when(arena_pad(), [
        put('is_platform', 0),
        when(AGE > 0, [
            put('timer', AGE - 1), when(AGE.eq(0), [put('visible', 0), put('active', 0)]),
        ], else_=[when(V.ssz_phase.eq(MECHA) & ~(V.ssz_enemy_x > X), [
            put('timer', 32), V.obj_effect_type.set(5), call('s3k_spawn_effect'), broadcast('sfx_explode'),
        ])]),
    ], else_=normal)]


def _latch_senses(c):
    # loc_46452 only looks $60 pixels out on the launch side, from $50 above to $10 below
    def inside(x, y, free):
        ahead, over = (get('x') - x) * get('flip'), y - get('y')
        return all_(free, ahead > -1, ahead < 97, over > -17, over < 81)

    primary = inside(V.player_x, V.player_y + _lift(c), ~V.obj_controlled)
    if not c['chars']:
        return primary
    lift = 15 - P2.rolling - P2.collision_radius
    return primary | inside(P2.player_x, P2.player_y + lift, ~P2.obj_controlled)


def _latch(c):
    # each rider's own clock counts the squash, the throw & the eight ticks the spring stays out
    clocks = [get('state'), get('vx')]
    return [
        when(clocks[0] > 0, [put('state', clocks[0] - 1)]), when(clocks[1] > 0, [put('vx', clocks[1] - 1)]),
        when((TICK % 2).eq(1), [when(_latch_senses(c), [
            when(AGE.eq(0), [broadcast('sfx_spring_latch')]), when(AGE < 3, [put('timer', AGE + 1)]),
        ], else_=[when(AGE > 0, [put('timer', AGE - 1)]), put('state', 0), put('vx', 0)])]),
        put('frame', AGE),
        [when(clock > 0, [put('frame', 3 + 2 * ((clock > 1) & (clock < 10)))]) for clock in clocks],
        put('visible', (AGE > 0) * 1), replace_collision(c, AGE > 1, LATCH_REACH - 11, LATCH_DEPTH - 11),
    ]


def _flyby(c):
    # loc_91526 dips, then climbs ever faster & marks its sentry once it leaves the screen
    seen = on_screen(c, 32, 32)
    return [
        when(seen, [put('state', 1)]),
        when(get('state'), [
            put('timer', AGE + 1), put('x', X + AGE * get('flip') / 2),
            put('y', Y - AGE * 1.5 + AGE * (AGE + 1) * (AGE + 2) / 1536),
            when((AGE > 27) & ~seen, [
                when((floor(V.ssz_robos / PART) % 2).eq(0), [V.ssz_robos.change(PART)]), put('active', 0),
            ]),
        ]),
    ]


def _robo_shot():
    slot = V.obj_projectile_slot
    return [
        call('s3k_spawn_projectile'), when(slot > 0, [
            put('state', 1, slot), put('frame', 7, slot), put('x', get('x') - 17 * get('flip'), slot),
            put('y', get('y') + 8, slot), put('vx', -8 * get('flip'), slot), put('vy', 0, slot),
            broadcast('sfx_laser'),
        ]),
    ]


def _sentry(c):
    # loc_9159A bobs until the player's centre is level with it. loc_91712 then holds it still for a 32-tick shot
    released = (floor(V.ssz_robos / PART) % 2).eq(1)
    hatches = SUB.eq(4)
    flight = 56 * hatches
    level = abs_(V.obj_player_dy - _lift(c)) < 9
    climb, dip = AGE * (AGE + 1) / 32, AGE - 32
    return [
        # loc_915F6 stays hidden for five 16-tick beats on screen, then loc_9164E & loc_9167E fly it out
        when(hatches & (get('state') < 5), [
            put('visible', 0), when((TICK % 16).eq(0) & on_screen(c, 4, 4), [put('state', get('state') + 1)]),
        ], else_=[put('visible', (released | hatches) * 1)]),
        when(get('visible'), [
            put('frame', 1 + 2 * (TICK % 2)),
            when(get('vx') > 0, [put('vx', get('vx') - 1), when(get('vx').eq(66), _robo_shot())], else_=[
                put('timer', AGE + 1),
                when(AGE > flight, [
                    put('flip', 1 - 2 * (V.obj_player_dx < 0)),
                    put('y', Y + 43.5 * hatches - _arc(AGE - flight, 63, 64)),
                    when(level & on_screen(c, 20, 24), [put('vx', 97)]),
                ], else_=[when(AGE < 33, [
                    put('x', X - 3 * AGE * get('flip')), put('y', Y + climb),
                ], else_=[put('y', Y + 33 + 2 * dip - dip * (dip + 1) / 16)])]),
            ]),
        ]),
    ]


def _jet():
    rise = get('dy', PARENT)
    return [_attachment(12, -28), put('frame', 4 + (rise > -0.125) + (rise > 0))]


def _attachment(dx, dy):
    return [
        put('visible', get('active', PARENT) * get('visible', PARENT)), put('flip', get('flip', PARENT)),
        put('x', get('x', PARENT) - dx * get('flip')), put('y', get('y', PARENT) + dy),
    ]


def motion(c):
    on = c['onKind']
    guide_left = V.ssz_intro + V.ssz_float + 65 * (V.ssz_intro > 0)
    return [
        on('column', _column(c)), on('chip', _chip()),
        when(c['is']('bridge', 'slope'), _bridge()) if c['has'](1) else [], on('plank', _plank()),
        on('ramp', _stair(c, 36)), on('stair', _stair(c, 44)),
        on('drawbridge', [put('visible', 1), put('x', X + 192 - 2 * V.ssz_bridge)]),
        on('button', [put('frame', (V.ssz_bridge > 0) * 1)]),
        on('guide', [put('visible', (~V.opt_detail & (V.ssz_bridge < 96)) * 1),
                     put('x', X - guide_left * 4), put('y', Y + 24 + 64 * abs_(sin(guide_left * 2))),
                     put('frame', floor(TICK / 10) % 7)]),
        on('float', _float(c)),
        on('cloud', _cloud()), on('puff', _puff()),
        on('bar', [_oscillate(0x18000, 0x480), put('y', Y - floor(get('vx') / 65536)),
                   when(AGE > 0, [put('timer', AGE - 1)])]),
        on('pivot', [when(SUB > 127, [put('timer', 90 - TICK * get('flip') * 360 / 256)], else_=[
            # the source turns clockwise from $41, so a positive offset hangs to the left
            _oscillate(0x20000, 0x821), put('timer', (1 + floor(get('vx') / 65536)) * -360 / 256),
        ])]),
        on('link', _swing()), on('carrier', [_swing(), put('is_solid', 1)]),
        on('rotor', [put('frame', floor(TICK / 8) % 3)]),
        on('latch', _latch(c)), on('pad', _pad(c)),
        on('beam', beam()),
        on('robo', [when((SUB % 16).eq(0), _flyby(c), else_=_sentry(c))]),
        on('gun', _attachment(28, 4)), on('jet', _jet()),
    ]


def enemy(c):
    return [c['onKind']('robo', [when(get('visible') & ((SUB % 16) > 0) & (touch(16, 20) | hit_request()), [
        when(c['attacking'](), [call('s3k_object_defeat')], else_=damage()),
    ])])]


def _board(c):
    middle = floor(V.player_x)

    def pose(name):
        # his own pose step ran before the contacts did
        return [V.player_pose.set(name), V.tails_anim.set(ANIM[name]) if c['chars'] else []]

    return [
        when(PRIMARY & STANDING & ~V.obj_controlled & ~V.obj_boss_controlled & ~V.hurt_active
             & over_top(get('x'), 12) & (PART > 0) & V.ssz_pad.eq(0), [
            V.ssz_pad.set(V.obj_i), V.ssz_travel.set(PART), V.ssz_charge.set(BEAM_TICKS),
            V.obj_boss_controlled.set(1), V.s3k_ctrl_locked.set(1),
            V.obj_standing.set(0), V.rolling.set(0), V.spin_charge.set(0),
            V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), broadcast('sfx_charging'),
        ]),
        # loc_456F4 stands him still, curls at 64, then lifts & centers him from 60 down to 1
        when(PRIMARY & V.obj_boss_controlled & V.ssz_pad.eq(V.obj_i) & (V.ssz_charge > 0), [
            when(V.ssz_charge > BEAM_ROLL, [V.grounded.set(1), pose('idle')], else_=[
                V.grounded.set(0), V.rolling.set(1), pose('roll'),
                when((V.ssz_charge < 61) & (V.ssz_charge % 4).eq(3), [
                    V.player_x.change((middle < get('x')) - (middle > get('x'))),
                    V.previous_x.set(V.player_x),
                ]),
            ]),
        ]),
    ]


def _ride(condition, steps):
    return [when(condition & ~V.obj_controlled & ~V.hurt_active, [
        V.obj_tunnel.set(V.obj_i), V.obj_controlled.set(1), V.obj_tunnel_entries.change(1),
        V.obj_standing.set(0), V.grounded.set(0), V.obj_tunnel_fan.set(0),
        V.obj_tunnel_vx.set(V.vx), V.obj_tunnel_vy.set(abs_(V.obj_player_dx)),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), steps,
    ])]


def _by_rider(c, build):
    # two riders share the row, so each keeps his own column
    first, second = build(0), build(1)
    return [when(PRIMARY, first, else_=second)] if c['chars'] else first


def _lock_bar(c, ticks, row=None):
    return _by_rider(c, lambda rider: [put(('cooldown', 'timer')[rider], ticks, row)])


def _grab(c):
    # sub_453E6 reaches 24 pixels below the bar, & a rider knocked off it waits 60 ticks
    drop = V.obj_player_dy - _lift(c)
    return [
        when(V.hurt_active & V.obj_tunnel_previous.eq(V.obj_i), [V.obj_tunnel_previous.set(0), _lock_bar(c, 60)]),
        _by_rider(c, lambda rider: _ride(
            all_(abs_(V.obj_player_dx) < 40, ~(drop < 0), drop < 24, get(('cooldown', 'timer')[rider]).eq(0)),
            [V.obj_tunnel_previous.set(V.obj_i), broadcast('sfx_grab')],
        )),
    ]


def _throw(c):
    # sub_46536 answers a touch on the launch side, squashes in 8 pixels & throws on the next tick
    side = V.obj_player_dx * get('flip')
    touching = all_(get('is_solid').eq(1), side > LATCH_REACH - 0.01, side < LATCH_REACH + 0.01,
                    abs_(V.obj_player_dy) < LATCH_DEPTH, ~V.obj_controlled)

    def rider(which):
        column = ('state', 'vx')[which]
        return [when(get(column).eq(10), [
            V.ground_speed.set(-12 * get('flip')), V.vx.set(V.ground_speed), V.facing.set(-1 * get('flip')),
            broadcast('sfx_spring'),
        ]), when(get(column).eq(0) & touching, [
            put(column, 11), put('frame', 4), V.player_x.change(8 * get('flip')),
        ])]

    return _by_rider(c, rider)


def _bump():
    # sub_46324 hurts anyone the carrier's solid stops at its sides or underside
    across, above = abs_(V.obj_player_dx), V.obj_player_dy
    return when(all_(~V.obj_controlled, ~V.hurt_active, ~STANDING, across < 35.01, abs_(above) < 19.01,
                     (across > 34.99) | (above > 18.99)), damage())


def contact(c):
    on = c['onKind']
    crumble = [when(STANDING & (SUB < 128) & AGE.eq(0), [
        put('state', 1 - 2 * (floor(V.player_x) > get('x'))), put('timer', 1),
    ])]
    # Oscillating_table+$16 swings 0 to 16 & back in about 90 ticks
    wind = V.obj_player_dy - _lift(c) + 8 + floor(8 * sin(TICK * 4))
    return [
        on('column', crumble), on('bridge', crumble), on('slope', crumble),
        on('cloud', _ride(STANDING, [
            # a second rider joins the count already running, so both leave together
            when(get('cooldown') < CLOUD_LAUNCH + 1, [put('cooldown', CLOUD_TICKS)]),
            put('state', V.player_x), V.obj_tunnel_fan.set(get('cooldown') - CLOUD_LAUNCH),
        ])),
        on('rotor', _ride(STANDING, [])),
        on('rotor-foot', _ride(STANDING, [V.obj_tunnel_fan.set(180 * (V.obj_player_dx > 0))])),
        on('carrier', [_bump(), _ride(STANDING, [broadcast('s3k_watch_roll'), call('ssz_ride_carrier')])]),
        on('latch', _throw(c)),
        on('updraft', [when((abs_(V.obj_player_dx) < 64) & (wind > -65) & (wind < 16)
                             & ~V.obj_controlled & ~V.hurt_active, [
            V.grounded.set(0), V.vy.set(0), V.player_y.change(1), V.s3k_jumping.set(0),
            when((TICK % 16).eq(0), [broadcast('sfx_wind_quiet')]),
        ])]),
        on('bar', _grab(c)), on('pad', _board(c)),
    ]


def _carrier_position(c):
    row = V.obj_tunnel
    distance = V.s3k_sensor_distance
    return procedure('ssz_ride_carrier', [
        # the ball's centre rides 12 pixels above the carrier's, & the engine's player sits 3 below a ball's centre
        V.player_x.set(get('x', row)), V.player_y.change(c['wdy'](get('y', row) - V.player_y) + 9),
        V.rolling.set(1), V.player_pose.set('roll'),
        when(get('subtype', row) > 127, [
            V.facing.set(get('flip', row)),
            V.s3k_sensor_x.set(V.player_x), V.s3k_sensor_y.set(V.player_y - V.collision_radius),
            V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
            V.s3k_sensor_min.set(-32), V.s3k_sensor_max.set(0), call('s3k_sensor'),
            when(V.s3k_sensor_found & (distance < 0), [
                V.player_y.change(0 - distance),
                when(~(distance > -16), [
                    V.obj_tunnel.set(0), V.obj_controlled.set(0), V.obj_standing.set(0),
                    V.grounded.set(1), V.surface_angle.set(0),
                    V.vx.set(8 * V.facing), V.ground_speed.set(V.vx), broadcast('sfx_dash'),
                ]),
            ]),
        ]),
        when(V.obj_controlled & V.edge_z, _jump_off()),
    ], label='ride the swinging carrier',
        comment='Only a full rotation checks the floor, and 16 pixels of penetration rolls the rider off. '
                'Floor ejection takes priority over jumping, even on boarding.')


def _spin(c, x):
    # sub_45E6E & loc_45F74 look for a jump before they turn the rider
    row, angle, radius = V.obj_tunnel, V.obj_tunnel_fan, V.obj_tunnel_vy
    middle = floor(V.player_x)
    return [when(V.edge_z, [
        _jump_off(), V.player_y.change(5 - 4 * V.s3k_char.eq(CHAR['tails'])),
    ], else_=[
        angle.change(720 / 256), V.facing.set(1 - 2 * (sin(angle) > 0)),
        when(c['rowIs']('rotor-foot', index=row), [
            when(radius < 20, [radius.change(1)]), V.player_x.set(x + radius * cos(angle)),
        ], else_=[V.player_x.change((middle < x) - (middle > x))]),
    ])]


def _ride_tick(c):
    row = V.obj_tunnel
    x = get('x', row)
    y = V.player_y + c['wdy'](get('y', row) - V.player_y)
    drop = held('down') & V.input_axis.eq(0)
    grip = 20 - 3 * V.s3k_char.eq(CHAR['tails'])
    swing = floor(get('vy', row) / 256) / 256
    return [
        V.obj_tunnel_ticks.change(1), V.vx.set(0), V.vy.set(0),
        when(c['rowIs']('bar', index=row), [
            # the ball a jump makes is shorter, so place him by the radius he leaves with
            V.rolling.set(V.edge_z), V.player_y.set(y - grip - _lift(c)),
            when(V.edge_z, [
                _lock_bar(c, 30, row), V.obj_tunnel_previous.set(0),
                _jump_off(V.input_axis * 2, 4 * ~drop - swing),
            ]),
        ]),
        when(c['rowIs']('cloud', index=row), [
            V.player_y.set(y + get('top', row) + V.collision_radius), V.obj_tunnel_fan.change(-1),
            # loc_451DC throws him without a roll or the jumping flag
            when(V.obj_tunnel_fan < 1, [
                _launch(7, V.obj_tunnel_vx), V.rolling.set(0), V.player_pose.set('fall'), broadcast('sfx_bouncy'),
            ]),
        ]),
        when(c['rowIs']('carrier', index=row), [call('ssz_ride_carrier')]) if c['live']('carrier') else [],
        when(c['rowIs']('rotor', 'rotor-foot', index=row), [
            V.player_y.set(y + get('top', row) + V.collision_radius), _spin(c, x),
        ]),
    ]


def _lists(c):
    result = [list_('ssz_shake', SCREEN_SHAKE_ARRAY2)]
    if not c['has'](1):
        return result
    # the wobble counts its table down after one level tick
    sink = read_table('zones/sky-sanctuary/assets/tables/objects-machinery.json', 'CLOUD_SINK', tuple, 7)
    wobble = read_table('zones/sky-sanctuary/assets/tables/objects-machinery.json', 'CLOUD_WOBBLE', tuple, 40)
    heights = read_table('zones/sky-sanctuary/assets/tables/objects-machinery.json', 'LATCH_HEIGHTS', tuple, 36)
    islands = read_table('zones/sky-sanctuary/assets/tables/objects-islands.json', 'ISLAND_HEIGHTS', tuple, 256)
    spiral_x = read_table('zones/sky-sanctuary/assets/tables/events-spiral.json', 'SPIRAL_X', tuple, 112)
    spiral_y = read_table('zones/sky-sanctuary/assets/tables/events-spiral.json', 'SPIRAL_Y', tuple, 112)
    island_rows = [i for i, row in enumerate(c['rows'], 1) if row['kind'] == 'island']
    result.extend([
        list_('ssz_cloud_offsets', [*sink, 0, *wobble[38::-1]]),
        list_('ssz_latch_heights', list(heights)),
        list_('ssz_island_heights', list(islands)),
        *([list_('ssz_island_rows', list(reversed(island_rows)))] if island_rows else []),
        list_('ssz_spiral_x', list(spiral_x)),
        list_('ssz_spiral_y', list(spiral_y)),
    ])
    return result


def carrier(c):
    row = V.obj_tunnel
    return {'declarations': _lists(c), 'procedures': [
        procedure('s3k_machinery_reset', [row.set(0), V.obj_controlled.set(0), V.obj_tunnel_fan.set(0),
                                          V.obj_tunnel_previous.set(0)]),
        procedure('s3k_machinery_controlled', [
            when((row > 0) & (~get('active', row).eq(1) | V.hurt_active | (V.s3k_dead > 0)), [row.set(0)]),
            V.obj_controlled.set((row > 0) * 1),
        ]),
        *([_drop_plank(c), _carrier_position(c)] if c['has'](1) else []),
        *([_islands_motion(c), _island_contact(c)] if c['live']('island') else []),
        *([_partner_solid(c)] if c['chars'] and c['live']('island') else []),
        procedure('s3k_controlled_tick', carried_tick(_ride_tick(c)), label='ride the sky platforms',
                  comment='Jump off a rotating platform, carrier or elevator bar. A cloud rebounds after seven ticks.'),
    ]}
