# zones/sandopolis/bosses/repair.py
# scatter the golem's background bands and catch both players on the returning armor

from engine.core.blocks import L, V, abs_, call, clamp, declare, floor, list_, procedure, repeat, when
from engine.core.tables import read_table
from engine.objects.rows import get, put
from engine.objects.runtime import carried_by_tails
from engine.player import assist, knuckles
from engine.player.characters import CHAR, source_radius
from engine.player.sidekick import passing
from zones.sandopolis.objects import machinery

PHASE, REPAIR, ELAPSED = V.obj_boss_phase, V.soz_exposed, V.soz_door
# only the act 1 guardian uses vertical speed
HIT_BAND = V.soz_boss_vy
SHIFT, JOLT = L.soz_armor_shift, V.soz_armor_jolt
CENTRES = read_table('zones/sandopolis/assets/tables/bosses-repair.json', 'STRIP_CENTRES', list, 8)
ROW, STRIP = V.obj_platform_row, V.obj_j


def declarations():
    return [list_('soz_armor_shift', [0] * 12), declare('soz_armor_jolt')]


def reset():
    return [JOLT.set(0), V.obj_ax.set(1), repeat(12, [SHIFT.replace(V.obj_ax, 0), V.obj_ax.change(1)])]


def _tucked():
    return (V.s3k_char.eq(CHAR['knuckles']) & (V.s3k_char_state > 0)
            & (V.s3k_char_state < 6) & ~V.s3k_char_state.eq(knuckles.FALL))


def _radius(c):
    radius = source_radius(c['chars'])
    return radius + (10 - radius) * _tucked() if c['chars'] else radius


def _airborne(c):
    # a terrain slide clears the glide sensor's air bit, but solids still see Status_InAir
    air = V.grounded.eq(0)
    if c['chars']:
        air = air | (V.s3k_char.eq(CHAR['knuckles']) & V.s3k_char_state.eq(knuckles.SLIDE))
    return air


def _stop_speed(c):
    # Knuckles_Move_Glide reads the same ground_vel word the solid just cleared
    stop = [V.ground_speed.set(0)]
    if c['chars']:
        stop.append(when(V.s3k_char.eq(CHAR['knuckles']) & V.s3k_char_state.eq(knuckles.GLIDE), [V.knux_speed.set(0)]))
    return stop


def _travel(band):
    # word_56ae2: the two delay bytes are 3d and 16 - 2d. the negative velocity survives the turn
    distance = abs_(band - HIT_BAND)
    steps = V.obj_ay
    # sum the 16.16 velocities before taking the signed high word of the negative scroll
    scroll = floor(steps * ((steps - 1) * (0x2800 / 0x20000) - 8))
    return [
        when(REPAIR > 83, [
            steps.set(ELAPSED - 11 - 3 * distance), *clamp('obj_ay', 0, 52),
        ], else_=[
            steps.set(52 + 84 - REPAIR - (16 - 2 * distance)), *clamp('obj_ay', 52, 104),
        ]),
        when(steps < 104, [SHIFT.replace(band + 1, _jolt(band) - scroll)], else_=[SHIFT.replace(band + 1, 0)]),
    ]


def _jolt(band):
    return ((8 - band) * JOLT + (JOLT > 0)) * (band < 9)


def _collapse(band):
    # loc_56904 moves the high word only. a defeat during scatter leaves the initial jolt in the other table
    offset = SHIFT[band + 1]
    limit = 256 + _jolt(band)
    return when(128 - V.soz_boss_wait > 5 * band, [
        when(offset + 5 < limit, [SHIFT.replace(band + 1, offset + 5)], else_=[SHIFT.replace(band + 1, limit)]),
    ])


def deformation():
    band = V.obj_ax
    return procedure('soz_deform_armor', [
        band.set(0),
        when(PHASE.eq(3), [repeat(12, [_collapse(band), band.change(1)])], else_=[
            JOLT.set((1 + (ELAPSED > 3)) * (REPAIR > 83)),
            repeat(9, [_travel(band), band.change(1)]),
        ]),
    ], label='move the armor bands',
        comment='Nine bands fly out over 52 steps. Each waits its turn before accelerating back. '
                'Only the last eight are solid on the return. Defeat slides twelve bands away instead.')


def children(child):
    # sub_56a12 allocates bottom first. subtype holds the local x from word_56af4
    # width 75 (d1=$4B) keeps standing_carry from dropping edge riders when a strip shifts left up to 8 px
    for part in reversed(range(8)):
        child('armor-strip', part, subtype=CENTRES[part] - 0x1240, width=75, top=8, visible=0)


def _returning():
    return (PHASE.eq(1) | PHASE.eq(2)) & (REPAIR > 0) & (REPAIR < 84)


def position(c):
    # loc_56a34 reads hscroll + 8, skipping the fixed header & first moving band. both camera terms cancel
    # hold last tick's x while is_platform stays armed so standing_carry keeps riders grounded until afterPlayers
    part = get('range')
    x = floor(V.soz_boss_x) + get('subtype') + SHIFT[part + 2]
    y = 48 - floor(0 - V.soz_boss_y) - 16 * part
    returning = _returning()
    hold = ~returning & get('is_platform').eq(1)
    return 0x7FFF + (x - 0x7FFF) * returning + (get('x') - 0x7FFF) * hold, y


def enable():
    # d4 already holds the new x at SolidObjectFull2, so MvSonicOnPtfm carries nobody sideways
    # snapshot returning into state before contacts can defeat the boss; defer x=0x7FFF & release to soz_strip_contacts
    return [
        V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y')), put('dx', 0), put('dy', 0),
        when(_returning(), [put('state', 1), put('is_platform', 1)], else_=[put('state', 0)]),
    ]


def platform_contact(c, ordinary, land):
    # preserve live strip footing across movement substeps; soz_strip_contacts runs SolidObjectFull2 after both players
    if not c['has'](2):
        return machinery.top_contact(c, ordinary, land)
    hold = when(get('is_platform', ROW).eq(1) & V.obj_standing.eq(ROW) & V.s3k_step_was_grounded, [
        when(V.s3k_ground_attached, [
            when(~V.surface_angle.eq(0) & V.s3k_push_side.eq(0), [
                V.player_x.set(V.s3k_ground_x), V.vx.set(V.ground_speed),
            ]),
            V.player_y.set(V.previous_y), V.surface_angle.set(0), V.vy.set(0),
        ]),
        V.grounded.set(1),
    ])
    return when(c['rowIs']('armor-strip', index=ROW), [hold], else_=[machinery.top_contact(c, ordinary, land)])


def _release_carry(c, cooldown=assist.COOLDOWN):
    if not c['chars']:
        return []
    return [when(~V.s3k_p2_pass & carried_by_tails(), [
        V.obj_boss_controlled.set(0), V.obj_controlled.set(0),
        V.s3k_assist.set(0), V.s3k_assist_trigger.set(0), V.s3k_assist_cooldown.set(cooldown),
        when(V.s3k_sidekick.eq(assist.CARRY), [V.s3k_sidekick.set(assist.CPU)]),
        when(V.obj_player_pose.eq('carried'), [V.obj_player_pose.set('')]),
        when(~V.grounded & ~V.rolling & ~V.hurt_active & V.s3k_dead.eq(0), [V.player_pose.set('fall')]),
    ])]


def _side(c, dx, overlap):
    # loc_1e042 pushes & sets Status_Push only while grounded; loc_56a34 applies (-$300, -$300) immediately per strip
    direction = 1 - 2 * (dx > 0)
    into = (~(dx > 0) & ~(V.vx < 0)) | ((dx > 0) & (V.vx < 0))
    return [
        V.player_x.change(0 - direction * overlap),
        when((overlap > 0) & into, _stop_speed(c)),
        when(_airborne(c), [V.s3k_push_side.set(0)], else_=[V.s3k_push_side.set(direction)]),
        V.vx.set(-3), V.vy.set(3),
        V.homing_active.set(0),
        *_release_carry(c),
    ]


def _underside(c, depth):
    # loc_1e0e0..loc_1e126: grounded vy==0 crushes at >=16 px overlap; airborne or rising grounded bumps & clears vy
    cause = when(~V.s3k_p2_pass, [V.s3k_death_cause.set('crush')]) if c['chars'] else V.s3k_death_cause.set('crush')
    air = _airborne(c)
    return when(~air & V.vy.eq(0), [
        V.obj_current_kind.set(get('kind', STRIP)), V.obj_current_kind_id.set(get('kind_id', STRIP)),
        call('physics_respawn'), cause,
        *_release_carry(c, 0),
    ], else_=[
        when(air | (V.vy > 0), [
            # Tails_Carry_Sonic compares velocity. a position correction alone keeps the carry
            when(~V.vy.eq(0), _release_carry(c)) if c['chars'] else [],
            V.player_y.change(depth), V.vy.set(0), when(air, _stop_speed(c)),
            V.homing_active.set(0),
        ]),
    ])


def _land(c):
    # RideObject_SetRide (ASM 42062-42080) calls Player_TouchFloor only out of the air
    # Knux_TouchFloor (ASM 32869-32914) clears move state & roll while keeping horizontal speed (no slide or crouch)
    was_air = V.obj_phase
    hurt_landing = [
        V.hurt_active.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0),
        V.jump_buffer.set(0), V.invulnerable_ticks.set(120),
    ]
    ground_pose = when(V.rolling | (V.spin_charge > 0), [V.player_pose.set('roll')], else_=[
        when(V.skid_active, [V.player_pose.set('skid')], else_=[
            when(abs_(V.ground_speed) > 0.4, [V.player_pose.set('run')], else_=[V.player_pose.set('idle')]),
        ]),
    ])
    knux_floor = [
        # Knux_TouchFloor restores the radius without moving the source center after a glide
        when(_tucked(), [V.player_y.change(10 - 19)]),
        V.s3k_chain.set(0), V.s3k_spring_down_pending.set(0),
        V.s3k_shield_used.set(0), V.s3k_shield_action.set(0),
        V.s3k_char_state.set(0), V.s3k_char_attack.set(0),
        V.knux_jump_armed.set(0), V.knux_delta.set(0), V.knux_land.set(0),
    ]
    touch_floor = (when(V.s3k_char.eq(CHAR['knuckles']), knux_floor, else_=[call('s3k_air_landing')])
                   if c['chars'] else call('s3k_air_landing'))
    return [
        was_air.set(0 + _airborne(c)),
        V.obj_standing.set(STRIP), V.surface_angle.set(0), V.ground_speed.set(V.vx), V.vy.set(0),
        V.grounded.set(1), V.air_action_used.set(0), V.air_boost_used.set(0), V.stomp_active.set(0),
        V.homing_active.set(0), V.jump_cut_possible.set(0),
        V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
        when(was_air.eq(1), [
            V.s3k_push_side.set(0), V.s3k_jumping.set(0), V.rolling.set(0),
            when(V.hurt_active, hurt_landing),
            touch_floor,
            *_release_carry(c),
            # physics already advanced the character animation on this tick
            when(V.grounded, [ground_pose], else_=[when(V.rolling, [V.player_pose.set('jump')])]),
        ]),
    ]


def _touch(c, dx, top_dy):
    # SolidObject_cont works from feet in source pixels. upper and lower halves use different radii
    overlap, depth = V.obj_solid_ox, V.obj_solid_oy
    radius, height = V.obj_ay, V.obj_solid_dy
    default = 19 - 4 * V.s3k_char.eq(CHAR['tails']) if c['chars'] else 19
    side = (abs_(depth) > 4) & ~(overlap > abs_(depth))
    shallow_pin = (depth < 0) & ~_airborne(c) & V.vy.eq(0) & (overlap < 16)
    return [
        overlap.set(75 - abs_(dx)),
        depth.set(floor(top_dy) + V.collision_radius + 4),
        radius.set(_radius(c)),
        height.set(16 + radius + default),
        when(~(overlap < 0) & ~(depth < 0) & (depth < height), [
            when(depth > 8 + radius, [depth.change(0 - height - 4)]),
            when(side | shallow_pin, _side(c, dx, overlap), else_=[
                when(depth < 0, [_underside(c, depth)], else_=[
                    when((depth < 16) & ~(dx < -64) & (dx < 64), [
                        V.player_y.change(depth - 3),
                        when(~(V.vy > 0), _land(c)),
                    ]),
                ]),
            ]),
        ]),
    ]


def _strip_player(c, first):
    # SolidObjectFull2_1P across all eight strips in source allocation order (7..0) for the live player
    dx = V.obj_ax
    top_dy = c['wdy'](get('y', STRIP) + 8 - V.player_y)
    alive = V.s3k_dead.eq(0) & (~V.s3k_p2_pass | passing()) if c['chars'] else V.s3k_dead.eq(0)
    unheld = (~V.obj_controlled | (~V.s3k_p2_pass & carried_by_tails())) if c['chars'] else ~V.obj_controlled
    eligible = alive & unheld
    ride = when(eligible & V.grounded.eq(1) & ~(dx < -75) & (dx < 75), [
        V.player_y.change(floor(top_dy) + V.collision_radius),
    ], else_=[V.obj_standing.set(0), when(eligible, [V.grounded.set(0)])])
    return procedure('soz_strip_player', [
        STRIP.set(first),
        repeat(8, [
            dx.set(floor(V.player_x) - get('x', STRIP)),
            when(V.obj_standing.eq(STRIP), [ride], else_=[when(eligible, _touch(c, dx, top_dy))]),
            STRIP.change(1),
        ]),
    ], label='check armor strips for live player',
        comment='Matches loc_56A34 and SolidObjectFull2_1P across strips 7..0 after player movement.')


def _strip_contacts(c, first):
    # run after both players & assist.after_pass; expire to $7FFF only after movement so riders keep live footing
    inactive = get('state', first).eq(0)
    armed = get('state', first).eq(1) | get('is_platform', first).eq(1)
    p2 = [when(passing(), [
        call('s3k_p2_enter'), call('soz_strip_player'), call('s3k_p2_leave'),
    ])] if c['chars'] else []
    body = when(armed, [
        when(inactive, [STRIP.set(first), repeat(8, [put('x', 0x7FFF, STRIP), STRIP.change(1)])]),
        call('soz_strip_player'),
        *p2,
        when(inactive, [STRIP.set(first), repeat(8, [put('is_platform', 0, STRIP), STRIP.change(1)])]),
    ])
    return procedure('soz_strip_contacts', [body], label='resolve armor strip contacts',
        comment='Runs loc_56A34 after both players and Tails carry finish, then disarms expired strips.')


def procedures(c):
    strips = [i for i, row in enumerate(c['rows'], 1) if row['kind'] == 'armor-strip']
    if not strips:
        return []
    if len(strips) != 8 or strips != list(range(strips[0], strips[0] + 8)):
        raise ValueError('armor-strip rows must be eight contiguous children in 7..0 order')
    first = strips[0]
    return [deformation(), _strip_player(c, first), _strip_contacts(c, first)]


def settle(c):
    # call from zones/sandopolis/game.py afterPlayers outside the s3k_dead guard and before soz_golem
    if not c['has'](2):
        return []
    active = V.s3k_act.eq(2) & V.soz_arena.eq(1) if c['both'] else V.soz_arena.eq(1)
    return [when(active, [call('soz_strip_contacts')])]
