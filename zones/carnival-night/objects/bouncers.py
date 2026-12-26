# zones/carnival-night/objects/bouncers.py
# the bouncers family: bumpers, triangle bumpers, balloons, hover fans, vacuum tubes, rising platforms, trap doors & bulbs

from engine.core.animate import arctan_declarations, arctan_procedure
from engine.core.tables import read_table
from engine.core.blocks import L, V, add, broadcast, call, floor, held, item, list_, math, repeat, scalar, when
from engine.player.characters import CHAR, characters_live
from engine.objects.kinds import oscillator, zone_kinds
from engine.objects.rows import abs_, all_, any_, get, put, touch
from engine.objects.runtime import hold_pose, over_top, settle_on_floor
from engine.objects.terrain import FLOOR, object_tile_point
from zones.carnival_night.objects.common import cos_b, sin_b

# Oscillating_table entries 3 ($0E: speed 2, limit $30) & 5 ($16: speed 8, limit 8), both from Osc_Data's rising $0080
OSCILLATORS = {'cnz_osc_0e': oscillator(2, 0x30), 'cnz_osc_16': oscillator(8, 8)}
# the kinds machineryMotion moves or animates
MOTION_KINDS = ['bumper', 'balloon', 'hover-fan', 'rising-platform', 'trap-door', 'light-bulb', 'vacuum-tube']
# the overlay rows a visible hover fan & a light bulb draw over their frame (intake_bouncers.py): AniPLC_CNZ's
# ArtUnc_AniCNZ__4 top tiles (6 frames), then AnPal_CNZ's palB (30 phases) & palC (16 phases)
FAN_OVERLAYS = ['hover-fan-ani', 'hover-fan-light-b', 'hover-fan-light-c']
BULB_OVERLAYS = ['light-bulb-light-b', 'light-bulb-light-c']
# the bumper score's effect state (Obj_EnemyScore, mapping frame 4), drawn by objects.py's state kinds
BUMPER_SCORE = 9
# * adaptation: a bumper is no homing target for this many ticks after it throws sonic, so a homing press right after
# the throw cannot pick it again & ping-pong him on it
BUMPER_TARGET_COOLDOWN = 16
# the family's scalars: the row whose fan pose sonic holds (hover fan tumble or tube, AniSonic0F, until he lands), the
# vertical vacuum tube holding him w/ its ticks left, and the last two hover fan families he rode (hydrocity's policy)
SCALARS = ['cnz_fan', 'cnz_vacuum', 'cnz_vacuum_timer', 'cnz_fan_family', 'cnz_fan_family_previous']


# Level_frame_counter at object time: LevelLoop counts it before Process_Sprites, so stage tick n's objects read n + 1
def _frame_counter():
    return V.stage_ticks + 1


# GetSineCosine's sine & cosine of a byte angle reporter (0-255), from the one cnz_sine list kinds/common.py declares
def _sin(angle):
    return sin_b(angle)


def _cos(angle):
    return cos_b(angle)


# the source's integer positions: sonic's x_pos & y_pos (y down) & the row's offsets, from the engine's obj_player_dx /
# obj_player_dy (row - sonic, y up). S3K's centre sits y_radius above his feet (19 standing, 14 balled) vs the engine's
# 11, so his source y is 8 px (3 in the ball) above the engine's
def _sonic_dx():
    return floor(0 - V.obj_player_dx)


def _sonic_dy():
    return floor(V.obj_player_dy) - _centre_lift()


def _centre_lift():
    return 8 - 5 * V.rolling


# Obj_CNZBalloon's anim (subtype * 2) & $E: its colour's five frames start at 5 * (subtype & 7); the idle loop
# bobs through the first three & the pop shows the last two, then $FB moves it off screen
def _balloon_first(subtype):
    return (subtype & 7) * 5


def _init_row(row, o, act=None, **_):
    kind, subtype = row['kind'], o['subtype']
    if kind == 'bumper':
        row.update(width=16, top=16)
    if kind == 'balloon':
        row.update(width=16, top=32, frame=_balloon_first(subtype))
    # Obj_CNZHoverFan: bit 7 draws w/ (subtype & $70) >> 4 as its frame & (subtype & $70) + $10 as width_pixels
    if kind == 'hover-fan':
        row['contactHeight'] = ((subtype & 15) + 4) * 16 + 0x30
        if subtype & 0x80:
            row.update(frame=(subtype & 0x70) >> 4, width=(subtype & 0x70) + 0x10)
        else:
            row['visible'] = 0
    # sub_329B8's box: subtype px either side of x
    if kind == 'triangle-bumper':
        row['width'] = max(subtype, 1)
    # SolidObjectTop's d1 & d3: the rising platform $30 & $11, the trap door $20 & 9
    if kind == 'rising-platform':
        row.update(width=0x30, top=0x11)
    if kind == 'trap-door':
        row.update(width=0x20, top=9)
    if kind == 'light-bulb':
        row.update(width=16, top=16)


# frozen: a visible hover fan's three overlay rows & a light bulb's two follow their row, at its place
def _child_rows(row, o, act, *, rows, **_):
    parent = len(rows)
    overlays = FAN_OVERLAYS if row['kind'] == 'hover-fan' and row['visible'] else \
        BULB_OVERLAYS if row['kind'] == 'light-bulb' else []
    for kind in overlays:
        rows.append({**row, 'kind': kind, 'parent': parent, 'frame': 0})


def _declarations_after_springs(c):
    bumpers = [i + 1 for i, row in enumerate(c['rows']) if row['kind'] == 'bumper']
    return [
        c['kindList']('cnz_bouncer_kinds', MOTION_KINDS),
        *(scalar(id) for id in SCALARS),
        *(list_(id, items) for id, items in OSCILLATORS.items()),
        list_('cnz_bumper_rows', bumpers),
        *arctan_declarations(),
    ]


# Oscillating_table byte id on the stage clock (engine/objects/kinds.py oscillator: objects in frame n read n updates)
def _osc(id):
    return L[id][V.stage_ticks % len(OSCILLATORS[id]) + 1]


# Ani_Bumper anim 1 blinks the lit frame twice, held one more tick by its $FD, then anim 0's frame 0;
# timer counts the anim's ticks from 1 (0 idle)
def _bumper_frame():
    k = get('timer')
    dim, lit, _ = read_table('zones/carnival-night/assets/tables/objects-bouncers.json', 'BUMPER_BLINK', tuple, 3)
    return any_(all_(k > 0, k < dim), k > lit)


# Ani_CNZRisingPlatform: anim 1 squashes the platform & holds it, anim 2 lets it back & anim 0 rests. timer holds
# anim * 1000 + the ticks since it started (held at 999)
def _platform_frame():
    anim, k = floor(get('timer') / 1000), get('timer') % 1000
    return when(anim.eq(1), [put('frame', 1 + ~(k < 8))], else_=[
        when(anim.eq(2), [put('frame', 2 - floor(k / 4)), when(k > 7, [put('frame', 0)])], else_=[put('frame', 0)]),
    ])


def _start_anim(anim):
    return put('timer', anim * 1000)


def _machinery_motion(c, kinds=None):
    on_kind = c['onKind']
    lfc = _frame_counter()
    # the terrain's stage tick at this tick's draw (engine/world/terrain.py's banks read stage_ticks after the tick's step)
    t = V.stage_ticks + 1

    def child(k):
        return V.obj_i + k

    # Obj_Bumper loc_32E7E: a nonzero subtype circles its placement at 64 px, its angle the subtype plus
    # Level_frame_counter's low byte (negated when X-flipped); the hit anim counts on
    blink_end = read_table('zones/carnival-night/assets/tables/objects-bouncers.json', 'BUMPER_BLINK', tuple, 3)[2]
    bumper = on_kind('bumper', [
        when(~get('subtype').eq(0), [
            V.obj_phase.set((get('subtype') + (lfc % 256) * get('flip') + 256) % 256),
            put('x', get('origin_x') + floor(_cos(V.obj_phase) / 4)),
            put('y', get('origin_y') - floor(_sin(V.obj_phase) / 4)),
        ]),
        when(get('timer') > 0, [put('timer', get('timer') + 1), when(get('timer') > blink_end, [put('timer', 0)])]),
        put('frame', add(0, _bumper_frame())),
    ])

    # Obj_CNZBalloon loc_31754: the bob, y = home + sine(angle) asr 5 w/ the angle (range, Random_Number's low byte at
    # load) stepping 1 a tick; the idle loop on its own clock from the load (timer), the pop (state 1) for 6 ticks,
    # then off screen (state 2) until the window reloads it
    balloon = on_kind('balloon', [
        put('y', get('origin_y') - floor(_sin(get('range')) / 32)), put('range', (get('range') + 1) % 256),
        put('timer', get('timer') + 1),
        V.obj_ax.set(get('subtype') % 8 * 5),
        when(get('state').eq(0), [
            V.obj_ay.set(floor(get('timer') / 8) % 4), put('frame', V.obj_ax + V.obj_ay - 2 * (V.obj_ay > 2)),
        ], else_=[when(get('state').eq(1), [
            put('frame', V.obj_ax + 3 + ~(get('timer') < 3)),
            when(get('timer') > 5, [put('state', 2), put('visible', 0)]),
        ])]),
    ])

    # Obj_CNZHoverFan loc_31E24: a visible X-flipped fan swings at Oscillating_table+$0E - $30 about its placement;
    # the overlays follow it on the terrain's clocks (AniPLC_CNZ's 4-tick frames, palB's tick & palC's 3 ticks)
    hover_fan = on_kind('hover-fan', [
        when(get('visible').eq(1), [
            when(get('flip').eq(-1), [put('x', get('origin_x') + _osc('cnz_osc_0e') - 0x30)]),
            [put('x', get('x'), child(k)) for k in (1, 2, 3)],
            put('frame', get('frame') * 6 + floor(t % 24 / 4), child(1)),
            put('frame', get('frame') * 30 + t % 30, child(2)),
            put('frame', get('frame') * 16 + floor(t % 48 / 3), child(3)),
        ]),
    ])

    # Obj_CNZLightBulb: frame 1 once Water_level is above it (loc_31D74, act 2's water only), which shows no palC
    # colour; palB & palC overlays as the fan's
    light_bulb = on_kind('light-bulb', [
        when(get('frame').eq(0) & (V.s3k_water_visual_y > get('y')), [put('frame', 1), put('visible', 0, child(2))]),
        put('frame', get('frame') * 30 + t % 30, child(1)),
        put('frame', floor(t % 48 / 3), child(2)),
    ])

    # Obj_CNZRisingPlatform sub_31C0A, w/ y_vel in vy (source 8.8 units, y down) & state its $30: a stander sinks it $18 a
    # tick to $200 until ObjCheckFloorDist finds the floor (frozen via range 1, loc_31BD2); stepping off throws it up at
    # -(y_vel) - $80, slowing 8 a tick. a stander is within width + 8 (NOTES.md rising_platform)
    standing = V.obj_standing.eq(V.obj_i) & over_top(get('x'), get('width') + 8)

    def move():
        return put('y', get('y') - get('vy') / 256)

    rising_platform = on_kind('rising-platform', [
        when(get('range').eq(0), [
            when(get('state').eq(0), [
                when(standing, [put('state', 1), _start_anim(1)]),
                when(~get('vy').eq(0), [
                    move(), put('vy', get('vy') + 8),
                    when(~(get('vy') < 0), [put('vy', 0), _start_anim(2)]),
                ]),
            ], else_=[when(standing, [
                move(), when(get('vy') < 0x200, [put('vy', get('vy') + 0x18)]),
                V.s3k_probe_x.set(get('x')), V.s3k_probe_y.set(get('y') - 6), object_tile_point(FLOOR),
                when(V.s3k_probe_solid, [
                    settle_on_floor(lambda: get('y'), lambda y: put('y', y), 6), put('range', 1), _start_anim(2),
                ]),
            ], else_=[
                put('vy', 0 - get('vy') - 0x80), put('state', 0), broadcast('sfx_balloon_platform'),
            ])]),
        ]),
        _platform_frame(), when(get('timer') % 1000 < 999, [put('timer', get('timer') + 1)]),
    ])

    # Ani_CNZTrapDoor anim 1 opens the door over two frames (the $FD tick too), then anim 0's frame 0;
    # timer counts the anim's ticks from 1 (0 idle), which the contact starts
    trap_door = on_kind('trap-door', [
        when(get('timer') > 0, [put('timer', get('timer') + 1), when(get('timer') > 13, [put('timer', 0)])]),
        put('frame', (get('timer') > 0) + (get('timer') > 6)),
    ])

    # a vertical tube that sucked sonic last tick (state, its tick) takes this tick's Down
    # press, so the engine's stomp cannot fire in the shaft (the source has none)
    vacuum_tube = on_kind('vacuum-tube', [when(get('state').eq(V.stage_ticks - 1) & ~get('subtype').eq(0), [
        V.edge_down.set(0),
    ])])

    return when(c['inKinds']('cnz_bouncer_kinds'), [bumper, balloon, hover_fan, light_bulb, rising_platform, trap_door,
                                                    vacuum_tube])


# a bouncer's throw (sub_32F56, sub_317AE, sub_329B8): airborne, push & roll-jump off, jumping cleared; like the engine's
# springs it ends air moves, boost & stand & restores homing, but keeps his ball or stand & pose. vx None
# keeps his x speed; keep_drop keeps a drop dash's charge as an enemy rebound does, else a spring-like cancel
def _throw(vx, vy, keep_drop=False):
    cancel = [
        V.s3k_spring_down_pending.set(0), V.s3k_shield_action.set(0), V.s3k_shield_ticks.set(0), V.homing_active.set(0),
        V.stomp_active.set(0), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.air_boost_ticks.set(0),
        V.boost_active.set(0), V.s3k_boost_direction.set(0), V.jump_buffer.set(0), V.jump_cut_possible.set(0),
    ] if keep_drop else [call('s3k_cancel_air_moves')]
    return [
        *cancel, V.s3k_jumping.set(0), V.s3k_shield_used.set(0), V.s3k_water_running.set(0),
        V.vx.set(vx) if vx is not None else [], V.vy.set(vy),
        V.grounded.set(0), V.obj_standing.set(0), V.air_action_used.set(0), V.air_boost_used.set(0),
        V.spin_charge.set(0), V.skid_active.set(0), V.skid_ticks.set(0), V.coyote_ticks.set(0), V.jump_buffer.set(0),
        V.target_valid.set(0),
    ]


def _machinery_contact(c):
    on_kind = c['onKind']
    lfc = _frame_counter()
    dx, dy = _sonic_dx(), _sonic_dy()
    # TouchResponse runs in sonic's normal routine only (not hurt) and the objects' own tests skip routine 4 & up
    able = ~V.hurt_active
    touched = all_(able, any_(touch(8, 8), V.hit_request.eq(V.obj_i)))
    # a homing arrival, or the touch of the target an attack still homes on (the touch box reaches past the arrival's
    # 14 px), takes the homing throw
    homed = V.hit_request.eq(V.obj_i) | (V.homing_active & V.target_index.eq(V.obj_i))

    # sub_32F56: collision $D7 (Touch_Special, size $17: 8 by 8) throws sonic at $700 away along GetArcTan(bumper -
    # sonic) plus Level_frame_counter's high byte & 3 (s3air jitter), sfx_Bumper, & pays 10 (Obj_EnemyScore frame 4)
    # while the respawn byte is under $8A, ten a bumper (range); a homing arrival throws him up at $700
    angle = (V.s3k_arctan + floor(lfc / 256) % 4) % 256
    bumper = on_kind('bumper', [when(touched, [
        when(homed, _throw(0, 7, keep_drop=True), else_=[
            V.s3k_arctan_x.set(0 - dx), V.s3k_arctan_y.set(0 - dy), call('s3k_arctan'), V.obj_phase.set(angle),
            *_throw(floor(_cos(V.obj_phase) * -0x700 / 256) / 256, 0 - floor(_sin(V.obj_phase) * -0x700 / 256) / 256,
                    keep_drop=True),
        ]),
        put('cooldown', BUMPER_TARGET_COOLDOWN), broadcast('sfx_bumper'),
        when(get('timer').eq(0), [put('timer', 1), put('frame', 1)]),
        when(get('range') < 10, [
            put('range', get('range') + 1), V.score.change(10), V.obj_effect_type.set(BUMPER_SCORE),
            call('s3k_spawn_effect'),
        ]),
    ])])

    # sub_317AE: y_vel -$700 (-$380 for subtype bit 7), x_vel kept (0 after homing); the first touch pops it
    # (anim bit 0, sfx_Balloon; a bit 7 balloon's Obj_Bubbler bubbles aren't drawn & its x/y_pos writes hit a1, not
    # sonic); it throws on every touch until $FB takes it off screen
    balloon = on_kind('balloon', [when(touched & (get('state') < 2), [
        when(homed, [V.vx.set(0)]), *_throw(None, 7, keep_drop=True), when(get('subtype') > 127, [V.vy.set(3.5)]),
        when(get('state').eq(0), [
            put('state', 1), put('timer', 0), put('frame', get('subtype') % 8 * 5 + 3), broadcast('sfx_balloon'),
        ]),
    ])])

    # sub_329B8: within subtype px either side & 20 px up or down, sonic flies off at $800 across (left if X-flipped)
    # & up (down if Y-flipped), facing his way, w/ a 15-tick move_lock & ground_vel = x_vel; Status_Roll is kept, so a
    # ball stays curled & an upright sonic's 3-flip tumble draws as `fall`. diagonal spring cleanup
    triangle = on_kind('triangle-bumper', [when(all_(able, ~(dx < 0 - get('subtype')), dx < get('subtype'),
                                                     ~(dy < -20), dy < 20), [
        *_throw(8 * get('flip'), 8 * get('flip_y')), V.s3k_spring_boost_block.set(held('boost')),
        V.facing.set(get('flip')), V.move_lock.set(15),
        V.ground_speed.set(V.vx), broadcast('sfx_small_bumpers'),
    ])])

    # sub_31E96 via the engine fan hoist (shift 4): inside (subtype & $70) + $18 px either side & a d1 band of H + $30
    # (H = ((subtype & $F) + 4) * 16), y_pos rises by d1 asr 4 (a hover point in the bottom band), y_vel 0, airborne
    # detail: zones/carnival-night/docs/NOTES.md#_machinery_contact
    half = get('subtype') % 128 - get('subtype') % 16 + 0x18
    height = (get('subtype') % 16 + 4) * 16
    up = V.obj_phase
    hover_fan = on_kind('hover-fan', [
        V.obj_ax.set(_osc('cnz_osc_16') + height + dy),
        up.set(V.obj_ax), when(~(V.obj_ax < height), [up.set(height - 2 * (V.obj_ax - height) - 2)]),
        zone_kinds['fan']['lift'](
            window=all_(able, ~V.obj_controlled, ~(dx < 0 - half), dx < half, ~(V.obj_ax < 0), V.obj_ax < height + 0x30),
            height=16 * math('ceiling', up / 16), shift=4, low=-64, high=64,
            before=zone_kinds['fan']['handoff'](family='cnz_fan_family', previous='cnz_fan_family_previous'),
            after=[
                V.player_y.change(V.obj_ay), V.vy.set(0 - V.s3k_air_gravity), V.obj_standing.set(0),
                V.s3k_jumping.set(0), V.jump_cut_possible.set(0), V.ground_speed.set(1 / 256),
                V.cnz_fan.set(V.obj_i), when((lfc % 32).eq(0), [broadcast('sfx_hoverpad')]),
            ],
        ),
    ])

    # Obj_CNZVacuumTube subtype 0 (sub_31F62): 80 px either side & 32 up or down; upstream of x (e < 0) it sets
    # ground_vel & x_vel to $1000 its way (left, right if X-flipped), downstream pushes x_pos by (256 - (2e + $60)) asr 4
    # after the byte negation (10 px at x, less on), w/ sfx_TunnelBooster every 32 pushed ticks ($36, timer)
    way = 0 - get('flip')
    e = way * dx
    horizontal = when(all_(~(e < -0x50), e < 0x50, ~(dy < -0x20), dy < 0x20), [
        # a running ground boost takes the booster's way, as a sideways spring flips it (s3k_spring_keeps_boost)
        when(e < 0, [V.ground_speed.set(16 * way), V.vx.set(16 * way),
                     when(V.boost_active, [V.s3k_boost_direction.set(way), V.facing.set(way)])], else_=[
            V.player_x.change(floor(way * (0x100 - (2 * e + 0x60)) / 16)),
            when(get('timer').eq(0), [broadcast('sfx_tunnel_booster')]), put('timer', (get('timer') + 1) % 32),
        ]),
    ])
    # a nonzero subtype (sub_32010) sucks sonic up from 24 px either side & 48 above to 32 below: y_pos up by ($50 - d)
    # asr 3 (d = sonic y - tube y + $30) & x 1 toward the tube, airborne, jumping cleared, anim $F; at d <= $10 it holds
    # him (machinery.py's carrier, tube_carrier) for subtype * 2 ticks w/ sfx_Transporter
    sucked = V.obj_ax
    # loc_3206A: asr 2 for tails (character_id 1), one more shift for sonic & knuckles; each player's pass reads his own
    rate = 8 - 4 * V.s3k_char.eq(CHAR['tails']) if characters_live(c['view']) else 8
    # * adaptation: sonic standing on a horizontal door, the cap between two stacked tubes, is
    # left alone, where the source sucks him off it as off a mouth's floor
    capped = [~(V.grounded & c['rowIs']('door-horizontal', index=V.obj_standing))] if c['live']('door-horizontal') else []
    vertical = when(all_(~(dx < -0x18), dx < 0x18, ~(dy < -0x30), dy < 0x20, *capped), [
        sucked.set(0x20 - dy),
        when(~(sucked < 0x40), [
            V.cnz_vacuum.set(V.obj_i), V.cnz_vacuum_timer.set(get('subtype') * 2 % 256), broadcast('sfx_transporter'),
        ]),
        V.player_y.change(floor(sucked / rate)),
        # * MoveSprite moves by the old y_vel then adds gravity, where the engine adds it first: a falling sonic gives
        # back this tick's gravity step, so his rise against the suck matches the source's
        when(~V.grounded, [V.player_y.change(0 - V.s3k_air_gravity)]),
        when(dx < 0, [V.player_x.change(1)], else_=[when(dx > 0, [V.player_x.change(-1)])]),
        call('s3k_cancel_air_moves'), V.grounded.set(0), V.obj_standing.set(0), V.s3k_jumping.set(0),
        V.air_action_used.set(1), V.air_boost_used.set(1), V.s3k_shield_used.set(1), V.cnz_fan.set(V.obj_i),
        put('state', V.stage_ticks),
    ])
    vacuum_tube = on_kind('vacuum-tube', [when(able & ~V.obj_controlled, [
        when(get('subtype').eq(0), [horizontal], else_=[vertical]),
    ])])

    # sub_31CFA: sonic 1 to 32 px under the door & within 32 px of it across starts anim 1 & plays sfx_TrapDoor every
    # tick he is there (the door stays SolidObjectTop)
    trap_door = on_kind('trap-door', [when(all_(dx > -0x20, ~(dx > 0x20), dy > 0, ~(dy > 0x20)), [
        when(get('timer').eq(0), [put('timer', 1), put('frame', 1)]), broadcast('sfx_trap_door'),
    ])])

    return [bumper, balloon, triangle, hover_fan, vacuum_tube, trap_door]


# cpu tails contact for carnival night's bumpers, balloons, triangle bumpers, hover fans, vacuum tubes & trap doors
def _machinery_contact_p2(c):
    on_kind = c['onKind']
    lfc = _frame_counter()
    dx, dy = _sonic_dx(), _sonic_dy()
    able = ~V.hurt_active
    touched = all_(able, touch(8, 8))
    pose_sync = call('s3k_player_pose_update')
    angle = (V.s3k_arctan + floor(lfc / 256) % 4) % 256
    bumper = on_kind('bumper', [when(touched, [
        V.s3k_arctan_x.set(0 - dx), V.s3k_arctan_y.set(0 - dy), call('s3k_arctan'), V.obj_phase.set(angle),
        *_throw(floor(_cos(V.obj_phase) * -0x700 / 256) / 256, 0 - floor(_sin(V.obj_phase) * -0x700 / 256) / 256,
                keep_drop=True),
        call('s3k_char_clear'), broadcast('sfx_bumper'),
        when(get('timer').eq(0), [put('timer', 1), put('frame', 1)]),
    ])])
    balloon = on_kind('balloon', [when(touched & (get('state') < 2), [
        *_throw(None, 7, keep_drop=True), when(get('subtype') > 127, [V.vy.set(3.5)]), call('s3k_char_clear'),
        when(get('state').eq(0), [
            put('state', 1), put('timer', 0), put('frame', get('subtype') % 8 * 5 + 3), broadcast('sfx_balloon'),
        ]),
    ])])
    triangle = on_kind('triangle-bumper', [when(all_(
        able, ~(dx < 0 - get('subtype')), dx < get('subtype'), ~(dy < -20), dy < 20,
    ), [
        *_throw(8 * get('flip'), 8 * get('flip_y')), call('s3k_char_clear'), V.facing.set(get('flip')),
        V.move_lock.set(15), V.ground_speed.set(V.vx), broadcast('sfx_small_bumpers'),
    ])])
    half = get('subtype') % 128 - get('subtype') % 16 + 0x18
    height = (get('subtype') % 16 + 4) * 16
    up = V.obj_phase
    hover_fan = on_kind('hover-fan', [
        V.obj_ax.set(_osc('cnz_osc_16') + height + dy),
        up.set(V.obj_ax), when(~(V.obj_ax < height), [up.set(height - 2 * (V.obj_ax - height) - 2)]),
        zone_kinds['fan']['lift'](
            window=all_(able, ~V.obj_controlled, ~(dx < 0 - half), dx < half, ~(V.obj_ax < 0), V.obj_ax < height + 0x30),
            height=16 * math('ceiling', up / 16), shift=4, low=-64, high=64,
            before=[call('s3k_char_clear'),
                    *zone_kinds['fan']['handoff'](family='cnz_fan_family', previous='cnz_fan_family_previous')],
            after=[
                V.player_y.change(V.obj_ay), V.vy.set(0 - V.s3k_air_gravity), V.obj_standing.set(0),
                V.s3k_jumping.set(0), V.jump_cut_possible.set(0), V.ground_speed.set(1 / 256),
                V.cnz_fan.set(V.obj_i), pose_sync,
            ],
        ),
    ])
    way = 0 - get('flip')
    e = way * dx
    horizontal = when(all_(~(e < -0x50), e < 0x50, ~(dy < -0x20), dy < 0x20), [
        when(e < 0, [V.ground_speed.set(16 * way), V.vx.set(16 * way)], else_=[
            V.player_x.change(floor(way * (0x100 - (2 * e + 0x60)) / 16)),
        ]),
    ])
    sucked = V.obj_ax
    rate = 8 - 4 * V.s3k_char.eq(CHAR['tails'])
    capped = [~(V.grounded & c['rowIs']('door-horizontal', index=V.obj_standing))] if c['live']('door-horizontal') else []
    vertical = when(all_(~(dx < -0x18), dx < 0x18, ~(dy < -0x30), dy < 0x20, *capped), [
        sucked.set(0x20 - dy),
        when(~(sucked < 0x40), [
            V.cnz_vacuum.set(V.obj_i), V.cnz_vacuum_timer.set(get('subtype') * 2 % 256), broadcast('sfx_transporter'),
        ]),
        V.player_y.change(floor(sucked / rate)),
        when(~V.grounded, [V.player_y.change(0 - V.s3k_air_gravity)]),
        when(dx < 0, [V.player_x.change(1)], else_=[when(dx > 0, [V.player_x.change(-1)])]),
        call('s3k_cancel_air_moves'), call('s3k_char_clear'), V.grounded.set(0), V.obj_standing.set(0),
        V.s3k_jumping.set(0), V.air_action_used.set(1), V.air_boost_used.set(1), V.s3k_shield_used.set(1),
        V.cnz_fan.set(V.obj_i), pose_sync,
    ])
    vacuum_tube = on_kind('vacuum-tube', [when(able & ~V.obj_controlled, [
        when(get('subtype').eq(0), [horizontal], else_=[vertical]),
    ])])
    trap_door = on_kind('trap-door', [when(all_(dx > -0x20, ~(dx > 0x20), dy > 0, ~(dy > 0x20)), [
        when(get('timer').eq(0), [put('timer', 1), put('frame', 1)]), broadcast('sfx_trap_door'),
    ])])
    return [bumper, balloon, triangle, hover_fan, vacuum_tube, trap_door]


# the fan pose (hover fan tumble, tube anim $F) holds until sonic lands, is hit or starts an air move
def _poses(c=None):
    ended = any_(V.grounded, V.hurt_active, V.homing_active, V.stomp_active, V.air_boost_ticks > 0, V.air_dash_ticks > 0)
    return [when(V.cnz_fan > 0, [when(ended, [V.cnz_fan.set(0)], else_=[
        hold_pose('fan', V.cnz_fan, V.facing, V.player_x, V.player_y),
    ])])]


# a popped balloon is no homing target
def _target_exclusions(c):
    return [~(c['is']('balloon') & (get('state') > 0))] if c['live']('balloon') else []


# the bumper's score: Obj_EnemyScore frame 4 rising from y_vel -$300, slowing $18 a tick, gone once it stops (32 ticks)
def _spawn_effect_tail(c=None):
    slot = V.obj_projectile_slot
    return [when(V.obj_effect_type.eq(BUMPER_SCORE), [
        put('timer', 32, slot), put('frame', 0, slot), put('vy', 3, slot),
    ])]


def _projectile_tail(c=None):
    return [when(get('state').eq(BUMPER_SCORE), [put('vy', get('vy') - 0x18 / 256)])]


# a load draws the balloon's bob angle (Random_Number's low byte) & shows it again; a bulb's palC overlay shows again;
# a platform comes back unfrozen (Sprite_OnScreen_Test deletes the resting one & the layout reloads it fresh)
# * add() keeps range a number, so a reset of an untouched row leaves the list's fingerprint as it was
def _home_resets(c):
    live, kind_is = c['live'], c['rowIs']
    return [
        when(kind_is('rising-platform'), [put('range', add(0, 0))]) if live('rising-platform') else [],
        when(kind_is('balloon'), [call('s3k_random_number'), put('range', V.s3k_rng_word % 256),
                                  put('visible', add(0, 1))]) if live('balloon') else [],
        when(kind_is('light-bulb-light-c'), [put('visible', add(0, 1))]) if live('light-bulb-light-c') else [],
    ]


# a new run clears the bumpers' score counts (the respawn bytes)
def _reset_tail(c):
    count = len([row for row in c['rows'] if row['kind'] == 'bumper'])
    if not count:
        return []
    return [V.obj_j.set(1), repeat(count, [put('range', 0, item('cnz_bumper_rows', V.obj_j)), V.obj_j.change(1)])]


# the vertical tube's hold for machinery.py's carrier: loc_3209C counts subtype * 2 ticks down & lets go at 0 w/ y_vel
# -$800 (homing back, as after a spring); until then sonic moves once by his entry speed (the source's move the tick
# after the latch), then y_pos 8 up & x_pos 1 toward the tube's x, speeds 0. a hit drops him
def tube_carrier(c=None):
    tube_x = get('x', V.cnz_vacuum)
    return {
        'scalars': [],
        'reset': [V.cnz_vacuum.set(0), V.cnz_vacuum_timer.set(0), V.cnz_fan.set(0), V.cnz_fan_family.set(0),
                  V.cnz_fan_family_previous.set(0)],
        'drop': [V.cnz_vacuum.set(0)],
        'held': V.cnz_vacuum > 0,
        'tick': when(V.cnz_vacuum > 0, [
            V.player_x.change(V.vx), V.player_y.change(V.vy), V.cnz_vacuum_timer.change(-1),
            when(V.cnz_vacuum_timer.eq(0), [
                V.vx.set(0), V.vy.set(8), V.cnz_vacuum.set(0),
            ], else_=[
                V.player_y.change(8),
                when(floor(V.player_x) < tube_x, [V.player_x.change(1)], else_=[
                    when(floor(V.player_x) > tube_x, [V.player_x.change(-1)]),
                ]),
                V.vx.set(0), V.vy.set(0),
            ]),
            V.ground_speed.set(0),
        ]),
    }


# the carnival night object descriptor's bouncers family (objects.py joins families per field). a fan's & bulb's overlay
# rows follow their row (childRows); bumpers & balloons are homing targets; touches run in machinery contact
# after this tick's physics, as source objects run after the player. hook shapes: engine/objects/runtime.py
bouncers = {
    'kinds': {65: 'balloon', 67: 'rising-platform', 68: 'trap-door', 69: 'light-bulb', 70: 'hover-fan',
              72: 'vacuum-tube', 74: 'bumper', 75: 'triangle-bumper'},
    'invisible': ['vacuum-tube', 'triangle-bumper'],
    'platformKinds': ['rising-platform', 'trap-door'],
    'targetKinds': ['balloon', 'bumper'],
    'motionKinds': MOTION_KINDS,
    # the bumper circles its placement at 64 px & a visible X-flipped hover fan swings $30 either side
    'travel': {'bumper': 64, 'hover-fan': 0x30},
    'initRow': _init_row,
    'childRows': _child_rows,
    'declarationsAfterSprings': _declarations_after_springs,
    'homeResets': _home_resets,
    'resetTail': _reset_tail,
    'machineryMotion': _machinery_motion,
    'machineryContact': _machinery_contact,
    'machineryContactP2': _machinery_contact_p2,
    'poses': _poses,
    'targetExclusions': _target_exclusions,
    'spawnEffectTail': _spawn_effect_tail,
    'projectileTail': _projectile_tail,
    'proceduresAfterEffects': lambda c: [arctan_procedure()],
}
