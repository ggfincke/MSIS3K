# zones/mushroom-hill/objects/mushrooms.py
# mushroom caps, breakable walls, ramps, sloped platforms, parachutes, catapults and updrafts

from engine.core.blocks import L, V, add, broadcast, call, clamp, floor, held, list_, procedure, repeat, scalar, when
from engine.objects.kinds import oscillator
from engine.objects.rows import abs_, all_, any_, get, near, on_screen, put
from engine.objects.runtime import carried_by_tails, define_block, hold_pose, number_param
from engine.objects.terrain import SIDE, object_tile_point
from engine.player import knuckles as knux
from engine.player.assist import CARRY, CPU
from engine.player.characters import CHAR, P2, characters_live
from engine.player.physics import carried_tick, reset_air_moves

CAP = 'mhz-mushroom-cap'
WALL = 'mhz-breakable-wall'
WALL_PIECE = 'mhz-breakable-wall-piece'
RAMP = 'mhz-twisted-ramp'
PLATFORM = 'mhz-mushroom-platform'
PARACHUTE = 'mhz-mushroom-parachute'
CATAPULT = 'mhz-mushroom-catapult'
CATAPULT_WEIGHT = 'mhz-mushroom-catapult-weight'
UPDRAFT = 'mhz-updraft'

KINDS = {
    0x0D: WALL,
    0x0E: RAMP,
    0x11: PLATFORM,
    0x12: PARACHUTE,
    0x13: CATAPULT,
    0x14: UPDRAFT,
    0x23: CAP,
}
ACT_KINDS = {}
NOT_PORTED = {}
EFFECTS = {
    'sfx_collapse': 'collapse',
    'sfx_grab': 'grab',
    'sfx_mushroom_bounce': 'mushroom-bounce',
    'sfx_flipper': 'flipper',
    'sfx_wind_quiet': 'wind-quiet',
}
# shared scratch written outside physics_tick; per-player scalars swap via kill_clear
PHYSICS_SHARED = ['mhz_mush_tmp', 'mhz_mush_slot', 'mhz_mush_lift']
game = {}

HELD_ROW = V.mhz_chute_row
CURLED = V.mhz_chute_curled
CHUTE_RX = V.mhz_chute_rx
CHUTE_RY = V.mhz_chute_ry
ROLL_JUMP = V.mhz_jump_from_roll
TMP = V.mhz_mush_tmp
SLOT = V.mhz_mush_slot
LIFT = V.mhz_mush_lift
# Oscillating_table+$16 is Osc_Data2 entry 5 (speed 8, limit 8)
UPDRAFT_OSC = oscillator(8, 8)
_LABELS = {
    WALL: 'Obj_BreakableWall',
    RAMP: 'Obj_TwistedRamp',
    PLATFORM: 'Obj_MHZMushroomPlatform',
    PARACHUTE: 'Obj_MHZMushroomParachute',
    CATAPULT: 'Obj_MHZMushroomCatapult',
    UPDRAFT: 'Obj_Updraft',
    CAP: 'Obj_MHZMushroomCap',
}


def pool_rows(c):
    return []


def _chute_clear_state(*, jumped=False):
    # keep status_rolljump through a jump off the chute. only that release suppresses the port's air steering
    roll = 2 * (ROLL_JUMP > 0) if jumped else 0
    return [CURLED.set(0), CHUTE_RX.set(0), CHUTE_RY.set(0), ROLL_JUMP.set(roll)]


def physics_reset(acts):
    chute_drop = [HELD_ROW.set(0), *_chute_clear_state()]
    clear = [*chute_drop, V.mhz_ramp_tumble.set(0), V.mhz_updraft_ticks.set(0)]
    # arm the 60-tick regrab wait on the interrupt tick without touching hurt or launch velocity/pose
    interrupt = [when(HELD_ROW > 0, [call('mhz_chute_interrupt')]), *_chute_clear_state()]
    jump_over = any_(V.grounded, ~V.s3k_jumping, ~V.rolling, V.air_dash_ticks > 0, V.homing_active)
    return {'beforeJump': [ROLL_JUMP.set(V.rolling)],
            'sampleInput': [when(ROLL_JUMP.eq(2) & HELD_ROW.eq(0), [
                when(jump_over, [ROLL_JUMP.set(0)], else_=[
                    V.input_axis.set(0), V.facing.set(V.obj_player_pose_facing),
                ]),
            ])],
            'afterMotion': [when(HELD_ROW.eq(0) & jump_over, [ROLL_JUMP.set(0)])],
            'releases': {'kill': clear, 'reset': list(clear), 'launch': list(interrupt),
                         'spring': list(interrupt),
                         'hurt': [*interrupt, V.mhz_ramp_tumble.set(0), V.mhz_updraft_ticks.set(0)]}}


def riding():
    return HELD_ROW > 0


def front_layer(c):
    # priority $80 caps (subtype bit 7 clear), broken wall pieces and grabbed parachutes draw on the front object pass
    row = V.obj_row
    front_cap = c['rowIs'](CAP, index=row) & (get('subtype', row) < 128)
    front_wall = c['rowIs'](WALL_PIECE, index=row)
    front_chute = c['rowIs'](PARACHUTE, index=row) & ((get('state', row) > 0) | (get('contact_face', row) > 0))
    return 2 * (front_cap | front_wall | front_chute)


def _next_chute(rows):
    return 1 + sum(row['kind'] == PARACHUTE for row in rows)


def _init(row, placement, act, *, rows, assets, **_):
    kind = row['kind']
    if kind not in _LABELS:
        return
    if placement['label'] != _LABELS[kind]:
        raise ValueError(f"Unexpected Mushroom Hill mushroom placement {placement['label']}")
    if not any('mushroom_motion' in other for other in rows):
        row['mushroom_motion'] = next(asset['mushroomMotion'] for asset in assets if 'mushroomMotion' in asset)
    subtype = placement['subtype']
    if kind == CAP:
        light = subtype & 1
        # SolidObjectTop half-width is $18; light caps offset $14 bytes (10 pairs) into the 44-tick sway
        row.update(width=24, top=18, frame=4 * light, range=10 * light, flip=1, flip_y=1)
    elif kind == WALL:
        row.update(width=16, top=32, frame=0, range=8, flip=1, flip_y=1)
    elif kind == RAMP:
        row.update(width=16, top=20, flip_y=1)
    elif kind == PLATFORM:
        row.update(width=32, top=20, frame=0, flip_y=1)
    elif kind == PARACHUTE:
        row.update(width=32, top=24, frame=0, range=_next_chute(rows), flip=1, flip_y=1)
    elif kind == CATAPULT:
        row.update(width=32, top=12, frame=0, flip=1, flip_y=1)
    elif kind == UPDRAFT:
        height = (subtype & 0x7F) * 8
        row.update(width=64, top=height, range=height, flip=1, flip_y=1)


def _children(row, placement, act, *, rows, **_):
    parent = len(rows)
    kind = row['kind']
    if kind == WALL:
        for index in range(8):
            rows.append({
                **row, 'kind': WALL_PIECE, 'parent': parent, 'source': -1, 'active': 0,
                'visible': 1, 'frame': index, 'subtype': index, 'width': 8, 'top': 8, 'flip': 1, 'flip_y': 1,
            })
    elif kind == CATAPULT:
        dx = -64 if placement['subtype'] else 64
        twin_x, twin_y = row['x'] + dx, row['y'] + 24
        rows.append({
            **row, 'kind': CATAPULT, 'parent': parent, 'source': -1, 'subtype': 0, 'frame': 0,
            'x': twin_x, 'y': twin_y, 'origin_x': twin_x, 'origin_y': twin_y,
            'width': 32, 'top': 12, 'active': 1, 'visible': 1, 'flip': 1, 'flip_y': 1,
        })
        weight_y = row['y'] + 20
        rows.append({
            **row, 'kind': CATAPULT_WEIGHT, 'parent': parent, 'source': -1, 'subtype': 0, 'frame': 0,
            'x': row['x'], 'y': weight_y, 'origin_x': row['x'], 'origin_y': weight_y,
            'width': 16, 'top': 8, 'active': 1, 'visible': 1, 'flip': 1, 'flip_y': 1,
        })


def _retained(row, rows):
    # broken knuckles walls stay broken until stage reset or checkpoint respawn (loc_216AA)
    return row['kind'] == WALL


def _declarations(c):
    motion = next(row.pop('mushroom_motion') for row in c['rows'] if 'mushroom_motion' in row)
    chutes = [row for row in c['rows'] if row['kind'] == PARACHUTE]
    return [
        *(scalar(name) for name in (
            'mhz_chute_row', 'mhz_chute_curled', 'mhz_chute_rx', 'mhz_chute_ry', 'mhz_jump_from_roll',
            'mhz_ramp_tumble', 'mhz_updraft_ticks', *PHYSICS_SHARED,
        )),
        *(list_('mhz_mush_' + name, values) for name, values in motion.items()),
        list_('mhz_mush_updraft_osc', list(UPDRAFT_OSC)),
        list_('mhz_chute_angle', [128 if row.get('subtype') else 0 for row in chutes]),
        list_('mhz_chute_prior_vx', [0] * len(chutes)),
        list_('mhz_chute_prior_vy', [0] * len(chutes)),
        list_('mhz_chute_wait1', [0] * len(chutes)),
        list_('mhz_chute_wait2', [0] * len(chutes)),
    ]


def _partner_active():
    return V.s3k_sidekick.eq(CPU) | V.s3k_sidekick.eq(CARRY)


def _stood_on(c, row=None):
    target = V.obj_i if row is None else row
    standing = V.obj_standing.eq(target)
    if characters_live(c['view']):
        standing = standing | (_partner_active() & P2.obj_standing.eq(target))
    return standing


def _release_player(player, row):
    return when(player.obj_standing.eq(row), [player.obj_standing.set(0), player.grounded.set(0)])


def _release_riders(c, row):
    blocks = [_release_player(V, row)]
    if characters_live(c['view']):
        blocks.append(_release_player(P2, row))
    return blocks


def _free_to_land(c):
    free = ~V.obj_controlled
    return free | carried_by_tails() if characters_live(c['view']) else free


def _above_span(row):
    delta = V.player_x - get('x', row)
    width = get('width', row)
    return ~(delta < 0 - width) & (delta < width)


def _deck_landing(row):
    # SolidObjectTop / SolidObjCheckSloped2 (loc_1E45A) in y-up coordinates
    foot = V.player_y - V.collision_radius
    surface = V.obj_platform_top
    return all_(~(V.vy > 0), ~(foot > surface + 4), ~(foot < surface - 12))


def _native_visible(row):
    x = floor(get('x', row)) - floor(V.camera_native_x)
    down = floor(0 - get('y', row)) - floor(0 - V.camera_native_y)
    width, height = get('width', row) + 160, get('top', row) + 112
    return all_(~(x < 0 - width), x < width, ~(down < 0 - height), down < height)


# ---- Obj_MHZMushroomCap (0x23) ----

def _cap_motion():
    base = 4 * (get('subtype') % 2)
    anim_frame = TMP
    # V.mhz_cap_clock is the 44-tick world clock (AnimateTiles_MHZ / Anim_Counters+$F)
    step = (V.mhz_cap_clock + get('range')) % 44 + 1
    animate = when(get('state').eq(1), [
        when(get('timer') < 23, [
            anim_frame.set(L.mhz_mush_cap_anim[get('timer') + 1]),
            put('frame', base + anim_frame),
            put('top', 18 - 10 * anim_frame.eq(1)),
            put('timer', get('timer') + 1),
        ], else_=[
            put('state', 0), put('timer', 0), put('frame', base), put('top', 18),
        ]),
    ], else_=[put('frame', base), put('top', 18)])
    return [
        animate,
        put('x', get('home_x') + L.mhz_mush_cap_dx[step]),
        put('y', get('home_y') - L.mhz_mush_cap_dy[step]),
    ]


def _bounce_launch():
    # MHZMushroomCap & MHZMushroomCatapult both set unrolled spring-jump anim $10 and play sfx_MushroomBounce;
    # add one tick of gravity to vy (leaving launch_vy nominal) since physics_air_input applies gravity before moving
    return [
        V.launch_preserve_vx.set(1), call('physics_launch'),
        V.vy.change(56 / 256),
        V.rolling.set(0), V.player_pose.set('fall'), V.obj_standing.set(0),
        broadcast('sfx_mushroom_bounce'),
    ]


def _cap_contact(speed_column):
    stored = get(speed_column)
    bounce = [
        V.launch_vy.set(6.5),
        when(~(stored < 6.375), [V.launch_vy.set(7.5)]),
        when(~(stored < 7.375), [V.launch_vy.set(8.5)]),
        call('mhz_mush_bounce'),
    ]
    return when(V.obj_standing.eq(V.obj_i), [
        when(get('state').eq(0), [put('state', 1), put('timer', 0)]),
        when((get('frame') % 4).eq(3), bounce),
    ], else_=[put(speed_column, 0 - V.vy)])


# ---- Obj_BreakableWall (0x0D) ----

def _shatter_wall(c):
    row, index = V.obj_platform_row, V.obj_ax
    slot = row + index
    vx = L.mhz_mush_wall_vx[V.obj_ay + index]
    vy = L.mhz_mush_wall_vy[V.obj_ay + index]
    gravity = 0x70 / 256
    return [
        put('active', 0, row), _release_player(V, row),
        V.obj_ay.set(8 * ~(V.player_x > get('x', row))), index.set(1), repeat(8, [
            put('active', 1, slot), put('x', get('x', row) + vx, slot), put('y', get('y', row) + vy, slot),
            put('vx', vx, slot), put('vy', vy - gravity, slot),
            put('contact_face', add(0, _native_visible(slot)), slot),
            when(on_screen(c, 80, 70, slot), [L.obj_slots.append(slot)]), index.change(1),
        ]), broadcast('sfx_collapse'),
    ]


def _wall_piece():
    gravity = 0x70 / 256
    return [
        when(get('contact_face'), [
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            put('vy', get('vy') - gravity),
        ], else_=[put('active', 0)]),
        put('contact_face', add(0, _native_visible(V.obj_i))),
    ]


def side_contact(c):
    if not characters_live(c['view']) or not c['live'](WALL):
        return []
    row = V.obj_platform_row
    right = V.player_x > get('x', row)
    offset = get('width', row) + V.collision_radius + 4
    return when(all_(
        c['rowIs'](WALL, index=row), V.s3k_char.eq(CHAR['knuckles']),
        V.s3k_p2_pass.eq(0) | V.grounded,
    ), [
        V.player_x.set(get('x', row) - offset + 2 * offset * right),
        V.ground_speed.set(V.vx), V.s3k_push_side.set(0),
        knux.wall_break(), call('mhz_mush_shatter_wall'),
    ])


# ---- Obj_TwistedRamp (0x0E) ----

def _ramp_contact(*, sidekick=False):
    alive = ~V.hurt_active if sidekick else (V.s3k_dead.eq(0) & ~V.hurt_active)
    dx = floor(V.player_x) - floor(get('x'))
    dy = floor(0 - V.player_y) - floor(0 - get('y'))
    ready = all_(
        V.grounded, V.obj_controlled.eq(0), ~V.obj_boss_controlled, alive,
        V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0), V.s3k_player_hold.eq(0),
        ~(dx < -16), dx < 16, ~(dy < -20), ~(dy > 32),
        ~(V.vx * get('flip') < 4),
    )
    return when(ready, [
        V.vx.change(4 * get('flip')), V.launch_preserve_vx.set(1), V.launch_vy.set(7),
        call('physics_launch'), V.vy.set(7), V.rolling.set(0), V.player_pose.set('fall'),
        V.obj_standing.set(0), V.mhz_ramp_tumble.set(1),
    ])


# ---- Obj_MHZMushroomPlatform (0x11) ----

def _floor_release(player):
    probe = [call('s3k_tile_point')]
    if player is P2:
        probe = [
            TMP.set(V.s3k_collision_plane), V.s3k_collision_plane.set(P2.s3k_collision_plane),
            call('s3k_tile_point'), V.s3k_collision_plane.set(TMP),
        ]
    return when(player.obj_standing.eq(V.obj_i), [
        V.s3k_probe_x.set(player.player_x),
        V.s3k_probe_y.set(player.player_y - player.collision_radius),
        *probe,
        when(V.s3k_probe_solid & (V.s3k_probe_solidity % 2).eq(1), [
            player.obj_standing.set(0), player.grounded.set(0),
        ]),
    ])


def _platform_motion(c):
    # animate_sprite keeps frame 2 on the $fd tick (vx 9), then shows frame 1 for eight ticks (8..1)
    fall = when(get('timer') > 0, [put('timer', get('timer') - 1)], else_=[
        put('y', get('y') + get('vy')), put('vy', get('vy') - 0x28 / 256),
        _floor_release(V), _floor_release(P2) if characters_live(c['view']) else [],
        # keep active 1 so window unload calls s3k_object_home (Sprite_OnScreen_Test clears respawn bit)
        when(~on_screen(c, 32, 32), [
            *_release_riders(c, V.obj_i), put('state', 2), put('visible', 0),
        ]),
    ])
    return [
        when(get('state').eq(1), [fall]),
        when(get('state') < 2, [
            when(get('vx') > 0, [put('vx', get('vx') - 1)]),
            put('frame', 0),
            when(get('vx') > 0, [put('frame', 1)]),
            when(get('vx') > 8, [put('frame', 2)]),
        ]),
    ]


# ---- Obj_MHZMushroomParachute (0x12) ----

def _chute_riders(c, row=None):
    target = V.obj_i if row is None else row
    held_by = HELD_ROW.eq(target) & ~V.hurt_active
    if characters_live(c['view']):
        held_by = held_by | (V.s3k_sidekick.eq(CPU) & P2.mhz_chute_row.eq(target) & ~P2.hurt_active)
    return held_by


def _chute_wall_read(x, y, side):
    return [
        V.s3k_probe_x.set(x), V.s3k_probe_y.set(y), object_tile_point(SIDE),
        SLOT.set(0),
        when((V.s3k_probe_solidity > 1) & ((V.s3k_tile_word % 1024) > 0), [
            SLOT.set(side * V.s3k_probe_rotated),
        ]),
    ]


_CHUTE_WALL_PROBE = define_block(
    'mhz_mush_chute_wall_probe',
    ['probe parachute wall at', number_param('x'), number_param('y'), 'side', number_param('side')],
    lambda x, y, side: [
        LIFT.set(x % 16),
        when(side < 0, [LIFT.set(15 - LIFT)]),
        *_chute_wall_read(x, y, side),
        when(SLOT.eq(16) | ((SLOT < 0) & (LIFT + SLOT < 0)), [
            *_chute_wall_read(x - 16 * side, y, side),
            when(SLOT > 0, [
                SLOT.set(-1 - LIFT - SLOT),
            ], else_=[
                when((SLOT < 0) & (LIFT + SLOT < 0), [SLOT.set(-17 - LIFT)], else_=[SLOT.set(-1 - LIFT)]),
            ]),
            when(SLOT < TMP, [TMP.set(SLOT)]),
        ], else_=[
            when(SLOT > 0, [
                SLOT.set(15 - LIFT - SLOT),
                when(SLOT < TMP, [TMP.set(SLOT)]),
            ]),
        ]),
    ],
    comment='FindWall (sub_F4DC/sub_F584) negative overlap on the primary path. Steps one tile back on full or back-facing solids.',
)


def _chute_probe_wall(side):
    # sub_3F7AE / sub_FD32 / sub_FA1A: probe +-32, +-24 corners; keep the deeper negative push
    x = floor(get('x')) + 32 * side
    y_down = floor(0 - get('y'))
    return [
        TMP.set(0),
        _CHUTE_WALL_PROBE.call(x, 24 - y_down, side),
        _CHUTE_WALL_PROBE.call(x, -24 - y_down, side),
        when(TMP < 0, [put('x', get('x') + side * TMP)]),
    ]


def _chute_sway():
    # sub_3F7E2: P1 steers angle toward $80 (left) or 0 (right) by 2/tick; vx = 2*cos(angle), vy settles to -0.5
    slot = SLOT
    angle = TMP
    step_on = [when(~(angle % 128).eq(0), [angle.set((angle + 2) % 256)])]
    steer = when(HELD_ROW.eq(V.obj_i) & ~V.hurt_active & get('state').eq(1), [
        when(held('left') & ~angle.eq(128), [
            when(angle > 127, [angle.set((256 - angle) % 256)]),
            angle.set((angle + 2) % 256),
        ], else_=[
            when(held('right') & ~angle.eq(0), [
                when(angle < 128, [angle.set((256 - angle) % 256)]),
                angle.set((angle + 2) % 256),
            ], else_=step_on),
        ]),
    ], else_=step_on)
    return [
        slot.set(get('range')), angle.set(L.mhz_chute_angle[slot]),
        steer,
        L.mhz_chute_angle.replace(slot, angle),
        put('vx', L.mhz_mush_sine[(angle + 64) % 256 + 1] * 2 / 256),
        when(~(get('vy') > -0.5), [put('vy', get('vy') + 0.125)], else_=[put('vy', get('vy') - 0.125)]),
    ]


def _drop_partner(c):
    if not characters_live(c['view']):
        return []
    return [when(P2.mhz_chute_row > 0, [
        P2.mhz_chute_row.set(0), P2.mhz_chute_curled.set(0), P2.mhz_chute_rx.set(0), P2.mhz_chute_ry.set(0),
        P2.mhz_jump_from_roll.set(0), P2.obj_controlled.set(0), P2.obj_player_pose.set(''),
        P2.obj_player_pose_object.set(0), P2.obj_player_pose_ticks.set(0),
    ])]


def _chute_rider_vy(row=None):
    # loc_3F500 sets -3 only after sub_3F5AA (P2 then P1); hide -3 from riders until the first sway
    vy = get('vy') if row is None else get('vy', row)
    return vy * ~vy.eq(-3)


def _chute_standing_radius(chars):
    return 19 - 4 * V.s3k_char.eq(CHAR['tails']) if chars else 19


def _chute_motion(c):
    slot = SLOT
    # keep active 1 at home_x so window unload (or roam exit) calls s3k_object_home like Sprite_OnScreen_Test
    retire = [
        when(HELD_ROW.eq(V.obj_i), [
            when(~V.hurt_active, [V.rolling.set(0)]),
            HELD_ROW.set(0), *_chute_clear_state(), V.obj_controlled.set(0),
        ]),
        when(P2.mhz_chute_row.eq(V.obj_i), [
            when(~P2.hurt_active, [P2.rolling.set(0)]),
            *_drop_partner(c),
        ]) if characters_live(c['view']) else [],
        put('x', get('home_x')), put('state', 3), put('visible', 0),
    ]
    return [
        slot.set(get('range')),
        when(L.mhz_chute_wait1[slot] > 0, [L.mhz_chute_wait1.replace(slot, L.mhz_chute_wait1[slot] - 1)]),
        when(L.mhz_chute_wait2[slot] > 0, [L.mhz_chute_wait2.replace(slot, L.mhz_chute_wait2[slot] - 1)]),
        when(get('state').eq(1) & ~_chute_riders(c), [put('state', 2)]),
        when(get('state').eq(1) | get('state').eq(2), [
            L.mhz_chute_prior_vx.replace(slot, get('vx')),
            L.mhz_chute_prior_vy.replace(slot, _chute_rider_vy()),
            *_chute_sway(),
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            when(get('state').eq(1), [*_chute_probe_wall(-1), *_chute_probe_wall(1)]),
            when(~on_screen(c, 32, 32), retire),
        ]),
    ]


def _chute_facing(angle):
    # loc_3F6A6: face left while (angle + $40) is negative as a signed byte ($40..$BF)
    return [V.facing.set(1), when((angle + 64) % 256 > 127, [V.facing.set(-1)])]


def _chute_pin_y(row):
    # both riders pin before the updraft in sub_3f5aa. undo the first rider's lift for the second pass
    return get('y', row) - get('timer', row) * get('contact_tick', row).eq(V.stage_ticks)


def _chute_pin(row):
    # move.w copies just the position words. native y runs down, so the player's fraction lies below that word
    return [
        V.player_x.change(floor(get('x', row)) - floor(V.player_x)),
        V.player_y.change(floor(0 - V.player_y) - floor(0 - _chute_pin_y(row)) - 37),
    ]


def _chute_grab(c, *, second=False):
    wait = L.mhz_chute_wait2 if second else L.mhz_chute_wait1
    slot = get('range')
    chars = characters_live(c['view'])
    standing = _chute_standing_radius(chars)
    dx = floor(V.player_x) - floor(get('x'))
    dy = floor(0 - V.player_y) - floor(0 - _chute_pin_y(V.obj_i))
    free = all_(
        HELD_ROW.eq(0), ~V.obj_controlled, ~V.obj_boss_controlled, ~V.hurt_active,
        V.s3k_dead.eq(0), V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0), V.s3k_player_hold.eq(0),
        get('state') < 2, wait[slot].eq(0), V.vy < 0,
        ~(dx < -16), dx < 16, ~(dy < 37), dy < 61,
    )
    if second:
        free = free & V.s3k_sidekick.eq(CPU)
    start_drop = [] if second else [when(get('state').eq(0), [put('state', 1), put('vy', -3)])]
    # loc_3F500 / loc_3F6FE: keep incoming roll status & dimensions separately; clear rolling/attack while hanging
    capture = [
        CURLED.set(add(0, V.rolling)),
        # Sonic_Jump restores standing dimensions first. an existing roll keeps them even though the player spins
        when(V.rolling & ~ROLL_JUMP, [CHUTE_RX.set(7), CHUTE_RY.set(14)], else_=[CHUTE_RX.set(9), CHUTE_RY.set(standing)]),
        *([when(V.s3k_char.eq(CHAR['knuckles']) & V.s3k_char_state.eq(knux.GLIDE), [
            CHUTE_RX.set(10), CHUTE_RY.set(10),
        ])] if chars else []),
    ]
    return when(free, [
        *capture,
        *reset_air_moves(), call('s3k_char_clear') if chars else [],
        HELD_ROW.set(V.obj_i), V.obj_controlled.set(1), V.obj_standing.set(0),
        V.grounded.set(0), V.rolling.set(0), V.spin_charge.set(0), V.ground_speed.set(0),
        V.surface_angle.set(0), V.s3k_jumping.set(0), V.skid_active.set(0), V.coyote_ticks.set(0),
        V.s3k_water_running.set(0), V.player_pose.set('fall'),
        *_chute_pin(V.obj_i),
        V.vx.set(get('vx')), V.vy.set(_chute_rider_vy()),
        put('contact_face', 1),
        *_chute_facing(L.mhz_chute_angle[slot]),
        *start_drop,
        V.edge_z.set(0), V.z_prev.set(held('jump')),
        broadcast('sfx_grab'),
        *([call('s3k_player_pose_update')] if second else []),
    ])


def _chute_wait(c, ticks):
    slot = get('range', HELD_ROW)
    write = L.mhz_chute_wait1.replace(slot, ticks)
    if characters_live(c['view']):
        return when(V.s3k_p2_pass, [L.mhz_chute_wait2.replace(slot, ticks)], else_=[write])
    return write


def _chute_detach(c, ticks):
    # loc_3F666: clear hold & arm regrab wait without clobbering hurt knockback, pose or scripted holds
    return [_chute_wait(c, ticks), *_chute_clear_state(), V.obj_controlled.set(0), HELD_ROW.set(0)]


def _chute_interrupt(c):
    return [when(HELD_ROW > 0, [
        *_chute_detach(c, 60),
        V.obj_player_pose.set(''), V.obj_player_pose_object.set(0), V.obj_player_pose_ticks.set(0),
    ])]


def _chute_release(c, *, jumped=False):
    direction = any_(held('left'), held('right'), held('up'), held('down'))
    standing = _chute_standing_radius(characters_live(c['view']))
    if jumped:
        # sub_3F5C2 (83990-84011): neutral/up/down keeps prior rider vx; only left/right overwrite to +-2
        launch = [
            when(held('left'), [V.vx.set(-2)]), when(held('right'), [V.vx.set(2)]),
            V.vy.set(3.5), V.grounded.set(0), V.s3k_jumping.set(1), V.rolling.set(1),
            V.jump_cut_possible.set(1), V.player_pose.set('jump'),
        ]
        wait = 18 + 42 * direction
    else:
        # loc_3F660 keeps the non-attacking grab animation when the chute drops the rider in midair
        launch = [
            V.vy.set(1),
            when(V.grounded, [
                V.rolling.set(0),
                V.player_y.change(V.collision_radius - standing),
                when(abs_(V.ground_speed) > 0.4, [V.player_pose.set('run')], else_=[V.player_pose.set('idle')]),
            ], else_=[
                V.rolling.set(0), V.player_pose.set('fall'),
            ]),
        ]
        wait = 60
    return [_chute_wait(c, wait), *launch, *_chute_clear_state(jumped=jumped), V.obj_controlled.set(0), HELD_ROW.set(0)]


def reset_rider():
    return [
        when(HELD_ROW > 0, [HELD_ROW.set(0), V.obj_controlled.set(0)]),
        *_chute_clear_state(), V.mhz_ramp_tumble.set(0), V.mhz_updraft_ticks.set(0),
    ]


def select_rider(c):
    outside = any_(
        abs_(V.player_x - V.camera_x) > c['view']['halfWidth'] + 24,
        abs_(V.player_y - V.camera_y) > c['view']['height'] / 2 + 32,
    )
    interrupted = any_(
        V.hurt_active, V.obj_boss_controlled, V.s3k_ring_hold > 0,
        V.s3k_transition_lock > 0, V.s3k_player_hold > 0,
    )
    gone = any_(~get('active', HELD_ROW).eq(1), ~(get('state', HELD_ROW) < 3), outside)
    return [when(HELD_ROW > 0, [
        when(interrupted, [call('mhz_chute_interrupt')], else_=[
            when(gone, _chute_release(c, jumped=False), else_=[V.obj_controlled.set(1)]),
        ]),
    ], else_=[when((ROLL_JUMP > 0) & (V.obj_controlled | interrupted), [ROLL_JUMP.set(0)])])]


def _rider_wall_read(x, y, side):
    return [
        V.s3k_probe_x.set(x), V.s3k_probe_y.set(y), call('s3k_tile_point'),
        V.s3k_sensor_candidate.set(0),
        when((V.s3k_probe_solidity > 1) & ((V.s3k_tile_word % 1024) > 0), [
            V.s3k_sensor_candidate.set(side * V.s3k_probe_rotated),
        ]),
    ]


def _rider_vert_read(x, y_down, side):
    mask_ok = ((side > 0) & (V.s3k_probe_solidity % 2).eq(1)) | ((side < 0) & (V.s3k_probe_solidity > 1))
    return [
        V.s3k_probe_x.set(x), V.s3k_probe_y.set(0 - y_down), call('s3k_tile_point'),
        V.s3k_sensor_candidate.set(0),
        when(all_(mask_ok, (V.s3k_tile_word % 1024) > 0, V.s3k_tile_shape > 0), [
            V.s3k_sensor_candidate.set(side * V.s3k_probe_height),
            V.s3k_sensor_angle.set(V.s3k_probe_angle),
            when(V.s3k_probe_flat, [V.s3k_sensor_angle.set(0)]),
        ]),
    ]


def _rider_two_step(local_expr, side, first_read, back_read):
    local = V.s3k_sensor_boundary
    prof = V.s3k_sensor_candidate
    dist = V.s3k_sensor_distance
    return [
        dist.set(999),
        local.set(local_expr),
        when(side < 0, [local.set(15 - local)]),
        *first_read,
        when(prof.eq(16) | ((prof < 0) & (local + prof < 0)), [
            *back_read,
            when(prof > 0, [
                dist.set(-1 - local - prof),
            ], else_=[
                when((prof < 0) & (local + prof < 0), [dist.set(-17 - local)], else_=[dist.set(-1 - local)]),
            ]),
        ], else_=[
            when(prof > 0, [dist.set(15 - local - prof)]),
        ]),
    ]


_CHUTE_RIDER_WALL = define_block(
    'mhz_mush_chute_rider_wall',
    ['probe rider wall at', number_param('x'), number_param('y'), 'side', number_param('side')],
    lambda x, y, side: _rider_two_step(
        x % 16, side, _rider_wall_read(x, y, side), _rider_wall_read(x - 16 * side, y, side),
    ),
    comment='FindWall (sub_F4DC/sub_F584) negative overlap on the rider path. Leaves non-negative misses at 999.',
)

_CHUTE_RIDER_VERT = define_block(
    'mhz_mush_chute_rider_vert',
    ['probe rider floor or ceiling at', number_param('x'), number_param('y'), 'side', number_param('side')],
    lambda x, y, side: [
        V.s3k_sensor_angle.set(0),
        *_rider_two_step(y % 16, side, _rider_vert_read(x, y, side), _rider_vert_read(x, y - 16 * side, side)),
    ],
    comment='FindFloor (sub_F264/sub_F30C) negative overlap and angle on the rider path. Side 1 checks floor, -1 ceiling.',
)


def _chute_wall(side, *, set_ground=False):
    # CheckLeftWallDist / CheckRightWallDist (20541 / 20224): +-10 px probe at rider centre on rider's path
    hit = [
        V.player_x.change(side * V.s3k_sensor_distance),
        V.vx.set(0),
        *([V.ground_speed.set(0 - V.vy)] if set_ground else []),
    ]
    return [
        _CHUTE_RIDER_WALL.call(floor(V.player_x) + 10 * side, 0 - floor(0 - V.player_y), side),
        when(V.s3k_sensor_distance < 0, hit),
    ]


def _chute_ceiling():
    # Sonic_CheckCeiling (20278): probes both head corners with lrb_solid_bit (side -1) into TMP
    y_down = floor(0 - V.player_y) - CHUTE_RY
    return [
        _CHUTE_RIDER_VERT.call(floor(V.player_x) + CHUTE_RX, y_down, -1),
        TMP.set(V.s3k_sensor_distance),
        _CHUTE_RIDER_VERT.call(floor(V.player_x) - CHUTE_RX, y_down, -1),
        when(V.s3k_sensor_distance < TMP, [TMP.set(V.s3k_sensor_distance)]),
    ]


def _chute_floor(chars, *, clip=False):
    # Sonic_CheckFloor (19875) + Player_TouchFloor (24365): sample both feet using preserved radii
    standing = _chute_standing_radius(chars)
    y_down = floor(0 - V.player_y) + CHUTE_RY
    touch_floor = [
        when(CURLED > 0, [V.player_y.change(standing - CHUTE_RY), CURLED.set(0)]),
        CHUTE_RX.set(9), CHUTE_RY.set(standing), ROLL_JUMP.set(0),
        V.rolling.set(0), V.grounded.set(1), V.s3k_push_side.set(0), V.s3k_jumping.set(0), V.s3k_chain.set(0),
    ]
    if clip:
        # loc_11F56..loc_11FC2 (24108-24158): downward quadrant ignores floor when both feet exceed -(floor(-vy)+8)
        threshold = 0 - (floor(0 - V.vy) + 8)
        steep = (V.surface_angle > 45) | ~(V.surface_angle > -45)
        medium = (V.surface_angle > 22.5) | ~(V.surface_angle > -22.5)
        slope_speed = [
            V.ground_speed.set(0 - V.vy),
            when(V.surface_angle > 0, [V.ground_speed.set(V.vy)]),
        ]
        land = when(~(TMP < threshold) | ~(SLOT < threshold), [
            V.player_y.change(0 - TMP), V.surface_angle.set(LIFT),
            when(steep, [
                V.vx.set(0), *touch_floor, *slope_speed,
            ], else_=[
                when(medium, [
                    V.vy.set(0 - floor((0 - V.vy) * 128) / 256), *touch_floor, *slope_speed,
                ], else_=[
                    V.vy.set(0), V.ground_speed.set(V.vx), *touch_floor,
                ]),
            ]),
        ])
    else:
        land = [
            V.player_y.change(0 - TMP), V.surface_angle.set(LIFT),
            V.vy.set(0), V.ground_speed.set(V.vx), *touch_floor,
        ]
    return [
        _CHUTE_RIDER_VERT.call(floor(V.player_x) + CHUTE_RX, y_down, 1),
        TMP.set(V.s3k_sensor_distance), SLOT.set(V.s3k_sensor_distance), LIFT.set(V.s3k_sensor_angle),
        _CHUTE_RIDER_VERT.call(floor(V.player_x) - CHUTE_RX, y_down, 1),
        when(~(V.s3k_sensor_distance > TMP), [
            TMP.set(V.s3k_sensor_distance), LIFT.set(V.s3k_sensor_angle),
        ], else_=[SLOT.set(V.s3k_sensor_distance)]),
        when(TMP < 0, land),
    ]


def _chute_collide(c):
    # SonicKnux_DoLevelCollision (24075-24360) for downward/idle parachute riders (vy <= 0)
    chars = characters_live(c['view'])
    diag = 250 / 256
    moving_left = (V.vx < 0) & ~(V.vx > V.vy * diag)
    moving_right = (V.vx > 0) & ((0 - V.vy) < V.vx * diag)
    sideways = [
        when(SLOT < 0, _chute_wall(-1, set_ground=True), else_=_chute_wall(1, set_ground=True)),
        *_chute_ceiling(),
        when(TMP < 0, [
            when((SLOT < 0) & ~(TMP > -20), _chute_wall(1), else_=[V.player_y.change(TMP)]),
        ], else_=_chute_floor(chars, clip=False)),
    ]
    downward = [*_chute_wall(-1), *_chute_wall(1), *_chute_floor(chars, clip=True)]
    return [
        SLOT.set(add(0, moving_right) - add(0, moving_left)),
        when(SLOT.eq(0), downward, else_=sideways),
    ]


def _ride_parachute(c):
    slot = get('range', HELD_ROW)
    angle = L.mhz_chute_angle[slot]
    # sub_3F5C2 compares with the last pin before accepting jump, even though objects_motion already moved
    changed = ~V.vx.eq(L.mhz_chute_prior_vx[slot]) | ~V.vy.eq(L.mhz_chute_prior_vy[slot])
    pin = [
        *_chute_pin(HELD_ROW),
        V.vx.set(get('vx', HELD_ROW)), V.vy.set(_chute_rider_vy(HELD_ROW)),
        *_chute_facing(angle),
        call('mhz_mush_chute_collide'),
    ]
    # neither release turns the rider away from the last hanging pose
    return when(changed, [V.facing.set(V.obj_player_pose_facing), *_chute_release(c)], else_=[
        when(V.edge_z, [V.facing.set(V.obj_player_pose_facing), *_chute_release(c, jumped=True)], else_=pin),
    ])


def controlled_tick(c):
    # clear=False keeps floor-landing grounded/ground_speed intact until next tick's forced release
    return carried_tick([when(HELD_ROW > 0, [call('mhz_mush_ride_chute')]), call('s3k_path_tick')], clear=False)


def sidekick_move(c, ordinary):
    return [
        when(HELD_ROW > 0, [
            call('s3k_machinery_controlled'), when(HELD_ROW.eq(0), [call('s3k_player_pose_update')]),
        ]),
        when(HELD_ROW > 0, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'), call('s3k_controlled_tick'),
            call('s3k_char_carried_pose'), call('s3k_player_pose_update'),
        ], else_=ordinary),
    ]


# ---- Obj_MHZMushroomCatapult (0x13) ----

def _catapult_motion(c):
    # timer = $34 lift (0..24), vx = $36 target (0 or 24), state = 1 ($32 down) / 2 ($33 up), vy = $3A weight impact
    twin = V.obj_i + 1
    target = TMP
    on_parent = _stood_on(c, V.obj_i)
    on_twin = _stood_on(c, twin)
    trigger_idle = when(get('state').eq(0), [
        when(on_parent, [
            target.set(0),
            when(get('timer') > 0, [put('state', 1), put('vx', 0)]),
        ]),
        when(get('state').eq(0) & on_twin, [
            target.set(24),
            when(get('timer') < 24, [put('state', 2), put('vx', 24)]),
        ]),
    ])
    launch_twin = when(get('state').eq(1), [
        put('state', 0),
        when(on_twin, [
            put('contact_face', 13, twin),
            when(~(get('vy') < 9), [put('contact_face', 14.5, twin)]),
            put('contact_tick', V.stage_ticks, twin),
        ], else_=[put('vy', 0)]),
    ])
    launch_parent = when(get('state').eq(2), [
        put('state', 0),
        when(on_parent, [put('contact_face', 13), put('contact_tick', V.stage_ticks)]),
    ])
    return [
        target.set(get('vx')),
        trigger_idle,
        when(target.eq(0), [
            when(get('timer') > 0, [put('timer', get('timer') - 8)], else_=[launch_twin]),
        ], else_=[
            when(get('timer') < 24, [put('timer', get('timer') + 8)], else_=[launch_parent]),
        ]),
        put('y', get('origin_y') + get('timer')),
    ]


def _weight_motion():
    parent = SLOT
    surface = TMP
    return [
        parent.set(get('parent')),
        surface.set(get('origin_y', parent) + get('timer', parent) + 20),
        when(get('state').eq(0), [
            put('y', surface),
            when(get('timer', parent).eq(24), [
                put('state', 1), broadcast('sfx_flipper'), put('vx', 24, parent),
                put('vy', 8), when(get('vy', parent) > 0, [put('vy', 10)]),
            ]),
        ], else_=[
            put('y', get('y') + get('vy')), put('vy', get('vy') - 0x38 / 256),
            when(~(get('y') > surface), [
                put('y', surface), put('state', 0),
                put('vx', 0, parent), put('state', 1, parent),
                put('vy', 0 - get('vy'), parent), put('vy', 0),
            ]),
        ]),
    ]


def _catapult_contact():
    return when(all_(
        V.obj_standing.eq(V.obj_i), get('contact_tick').eq(V.stage_ticks), get('contact_face') > 0,
    ), [V.launch_vy.set(get('contact_face')), call('mhz_mush_bounce')])


# ---- Obj_Updraft (0x14) ----

def _updraft_lift(height_expr, on_inside):
    # sub_3FBC4 / loc_3FC8A: osc($16) + integer dy + height in [0, height + 16), folded past height, then asr #6
    osc = L.mhz_mush_updraft_osc[V.stage_ticks % len(UPDRAFT_OSC) + 1]
    dy = floor(0 - V.player_y) - floor(0 - get('y'))
    return [
        TMP.set(osc + dy + height_expr),
        when(~(TMP < 0) & (TMP < height_expr + 16), [
            when(~(TMP < height_expr), [TMP.set(height_expr + 2 * (height_expr - 1 - TMP))]),
            LIFT.set(0 - floor((0 - TMP) / 64)),
            *on_inside,
        ]),
    ]


def _updraft_contact(c, *, sidekick=False):
    alive = ~V.hurt_active if sidekick else (V.s3k_dead.eq(0) & ~V.hurt_active)
    dx = floor(V.player_x) - floor(get('x'))
    in_x = all_(alive, ~(dx < -64), dx < 64)
    # vy = +56/256 offsets physics_air_input's pre-move gravity so the next move uses 0 (matching MoveSprite)
    free_lift = _updraft_lift(64, [
        V.player_y.change(LIFT), V.vy.set(56 / 256), V.grounded.set(0), V.rolling.set(0), ROLL_JUMP.set(0),
        V.s3k_jumping.set(0), V.obj_standing.set(0), V.air_action_used.set(0), V.air_boost_used.set(0),
        call('s3k_char_clear') if characters_live(c['view']) else [],
        V.player_pose.set('fall'), V.mhz_updraft_ticks.set(2),
        when((V.stage_ticks % 16).eq(0), [broadcast('sfx_wind_quiet')]),
    ])
    chute_live = all_(
        HELD_ROW > 0,
        get('state', HELD_ROW).eq(1) | get('state', HELD_ROW).eq(2),
    )
    chute_lift = when(chute_live, _updraft_lift(get('range'), [
        V.player_y.change(LIFT),
        # p2 already placed the grip before contacts. p1 places it after the lift
        *([V.obj_player_anchor_y.change(LIFT)] if sidekick else []),
        # lift the parachute once per tick even when both riders hang on it (loc_3FCAE d2 guard)
        when(~get('contact_tick', HELD_ROW).eq(V.stage_ticks), [
            put('y', get('y', HELD_ROW) + LIFT, HELD_ROW),
            put('timer', LIFT, HELD_ROW),
            put('contact_tick', V.stage_ticks, HELD_ROW),
        ]),
    ]))
    unheld = all_(V.obj_controlled.eq(0), ~V.obj_boss_controlled,
                  V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0), V.s3k_player_hold.eq(0))
    return when(in_x, [when(unheld, free_lift, else_=[chute_lift])])


# ---- Platform top & slope hooks ----

def _slope_top(slope_list, row):
    # SolidObjectTopSloped2: sample height map every 2 px across [-32, +32), mirrored when X-flipped
    k = V.obj_ax
    return [
        k.set(floor(V.player_x - get('x', row) + 32)),
        when(get('flip', row).eq(-1), [k.set(63 - k)]),
        k.set(floor(k / 2)), clamp('obj_ax', 0, 31),
        V.obj_platform_top.set(V.obj_platform_top - get('top', row) + L[slope_list][k + 1]),
    ]


def _platform_contact_head(c):
    row = V.obj_platform_row
    cap_capture = when(c['rowIs'](CAP, index=row) & ~V.obj_standing.eq(row), [
        when(V.s3k_p2_pass, [put('vy', 0 - V.vy, row)], else_=[put('vx', 0 - V.vy, row)])
        if characters_live(c['view']) else put('vx', 0 - V.vy, row),
    ]) if c['live'](CAP) else []
    plat_slope = when(c['rowIs'](PLATFORM, index=row), _slope_top('mhz_mush_platform_slope', row)) if c['live'](PLATFORM) else []
    cat_slope = when(c['rowIs'](CATAPULT, index=row), _slope_top('mhz_mush_catapult_slope', row)) if c['live'](CATAPULT) else []
    wall_release = when(all_(
        c['rowIs'](WALL, index=row), V.obj_standing.eq(row), get('active', row).eq(0),
    ), [V.obj_standing.set(0)]) if c['live'](WALL) else []
    return [cap_capture, plat_slope, cat_slope, wall_release]


def platform_top_contact(c, ordinary, land):
    # exact SolidObjectTop / SolidObjectTopSloped2 width and rider persistence for caps, platforms and catapults
    row = V.obj_platform_row
    owned = [kind for kind in (CAP, PLATFORM, CATAPULT) if c['live'](kind)]
    if not owned:
        return ordinary
    rider = V.obj_standing.eq(row) & V.s3k_step_was_grounded
    eligible = all_(
        get('active', row) > 0, get('visible', row).eq(1), get('is_platform', row).eq(1), V.s3k_dead.eq(0),
        _free_to_land(c), _above_span(row), rider | _deck_landing(row),
    )
    # loc_3F3CC (83847-62): squash and arm subtype 1 timer 16 immediately after SolidObjectTopSloped2
    arm_platform = when(c['rowIs'](PLATFORM, index=row), [
        # standing overrides the switch back to anim 0, keeping the four-tick timer running
        when(get('vx', row) < 9, [put('vx', 13 - get('vx', row).eq(8), row), put('frame', 2, row)]),
        when((get('subtype', row) > 0) & get('state', row).eq(0), [put('state', 1, row), put('timer', 16, row)]),
    ]) if c['live'](PLATFORM) else []
    # s3k_ground_contact already ran; only drop obj_standing so stepping onto terrain stays grounded
    return when(c['rowIs'](*owned, index=row), [
        when(eligible, [land, arm_platform], else_=[when(V.obj_standing.eq(row), [V.obj_standing.set(0)])]),
    ], else_=[ordinary])


# ---- Lifecycle, contacts, poses and procedures ----

def _motion(c, kinds):
    return [
        c['onKind'](CAP, [call('mhz_mush_cap_step')]),
        c['onKind'](PLATFORM, [call('mhz_mush_platform_step')]),
        c['onKind'](PARACHUTE, [call('mhz_mush_chute_step')]),
        c['onKind'](CATAPULT, [
            when(get('parent').eq(0), [call('mhz_mush_catapult_step')],
                 else_=[put('y', get('origin_y') - get('timer', get('parent')))]),
        ]),
        c['onKind'](CATAPULT_WEIGHT, [call('mhz_mush_weight_step')]),
    ]


def _row_each(c):
    return [
        c['onKind'](WALL_PIECE, [call('mhz_mush_wall_piece')]),
        # tall act 2 updraft shafts reach up to 704 px above their placement, past near()'s 560 px vertical cap
        c['onKind'](UPDRAFT, [
            when(~near(800, 560) & (abs_(V.obj_player_dx) < 800), [L.obj_nearby.append(V.obj_i)]),
        ]),
    ]


def _contact(c):
    return [
        c['onKind'](CAP, [_cap_contact('vx')]),
        c['onKind'](RAMP, [_ramp_contact(sidekick=False)]),
        c['onKind'](PARACHUTE, [_chute_grab(c, second=False)]),
        c['onKind'](CATAPULT, [_catapult_contact()]),
        c['onKind'](UPDRAFT, [_updraft_contact(c, sidekick=False)]),
    ]


def _contact_p2(c):
    return [
        c['onKind'](CAP, [_cap_contact('vy')]),
        c['onKind'](RAMP, [_ramp_contact(sidekick=True)]),
        c['onKind'](PARACHUTE, [_chute_grab(c, second=True)]),
        c['onKind'](CATAPULT, [_catapult_contact()]),
        c['onKind'](UPDRAFT, [_updraft_contact(c, sidekick=True)]),
    ]


def _after_contacts(c):
    return [
        when(V.mhz_ramp_tumble > 0, [
            when(V.grounded, [V.mhz_ramp_tumble.set(0)], else_=[
                V.mhz_ramp_tumble.change(4),
                when(V.mhz_ramp_tumble > 255, [V.mhz_ramp_tumble.set(0)]),
            ]),
        ]) if c['live'](RAMP) else [],
        when(V.mhz_updraft_ticks > 0, [
            when(V.grounded, [V.mhz_updraft_ticks.set(0)], else_=[V.mhz_updraft_ticks.change(-1)]),
        ]) if c['live'](UPDRAFT) else [],
    ]


def _after_window(c):
    def drop_broken_wall(player):
        row = player.obj_standing
        return when(all_(row > 0, c['rowIs'](WALL, index=row), get('active', row).eq(0)), [
            player.obj_standing.set(0), player.grounded.set(0),
        ])

    partner_drop = []
    if characters_live(c['view']):
        partner_drop = [
            drop_broken_wall(P2) if c['live'](WALL) else [],
            when(~V.s3k_sidekick.eq(CPU), _drop_partner(c)) if c['live'](PARACHUTE) else [],
        ]
    return [drop_broken_wall(V) if c['live'](WALL) else [], *partner_drop]


def _poses(c):
    sonic_only = [V.s3k_char.eq(CHAR['sonic'])] if characters_live(c['view']) else []
    chute_pose = []
    if c['live'](PARACHUTE):
        angle = L.mhz_chute_angle[get('range', HELD_ROW)]
        cell = L.mhz_mush_chute_cells[floor(angle / 16) + 1]
        chute_pose = [when((HELD_ROW > 0) & ~V.hurt_active, [
            *hold_pose('hang', HELD_ROW, V.facing, V.player_x, V.player_y + 21),
            V.obj_previous_pose.set('hang'), V.obj_previous_pose_object.set(HELD_ROW),
            V.obj_player_pose_ticks.set(cell * 6),
        ])]
    updraft_pose = [when(all_(
        V.mhz_updraft_ticks > 0, ~V.grounded, V.obj_controlled.eq(0), ~V.hurt_active,
    ), hold_pose('fan', 0, V.facing, V.player_x, V.player_y))] if c['live'](UPDRAFT) else []
    ramp_pose = []
    if c['live'](RAMP):
        ramp_cell = floor((V.mhz_ramp_tumble + 0x0B) / 0x16)
        ramp_pose = [when(all_(
            V.mhz_ramp_tumble > 0, V.player_pose.eq('fall'), V.obj_controlled.eq(0),
            V.air_boost_ticks.eq(0), V.air_dash_ticks.eq(0), *sonic_only,
        ), [
            *hold_pose('mhzRampTumble', 0, V.facing, V.player_x, V.player_y),
            V.obj_previous_pose.set('mhzRampTumble'), V.obj_previous_pose_object.set(0),
            V.obj_player_pose_ticks.set((ramp_cell - (ramp_cell > 11)) * 6 - 1),
        ])]
    return [*chute_pose, *updraft_pose, *ramp_pose]


def _home(c):
    chute_reset = []
    if c['live'](PARACHUTE):
        slot = get('range')
        chute_reset = [when(c['rowIs'](PARACHUTE), [
            put('visible', 1),
            L.mhz_chute_angle.replace(slot, 128 * (get('subtype') > 0)),
            L.mhz_chute_prior_vx.replace(slot, 0), L.mhz_chute_prior_vy.replace(slot, 0),
            L.mhz_chute_wait1.replace(slot, 0), L.mhz_chute_wait2.replace(slot, 0),
            when(HELD_ROW.eq(V.obj_i), [HELD_ROW.set(0), *_chute_clear_state(), V.obj_controlled.set(0)]),
            when(P2.mhz_chute_row.eq(V.obj_i), _drop_partner(c)) if characters_live(c['view']) else [],
        ])]
    return [
        when(c['rowIs'](CAP), [put('top', 18), put('visible', 1)]),
        when(c['rowIs'](WALL), [put('visible', 1)]),
        when(c['rowIs'](WALL_PIECE), [put('active', 0)]),
        when(c['rowIs'](PLATFORM), [*_release_riders(c, V.obj_i), put('top', 20), put('visible', 1)]),
        *chute_reset,
        when(c['rowIs'](CATAPULT), [put('top', 12), put('visible', 1)]),
        when(c['rowIs'](CATAPULT_WEIGHT), [put('visible', 1)]),
    ]


def _reset_tail(c):
    if not characters_live(c['view']):
        return []
    return [
        *_drop_partner(c), P2.mhz_jump_from_roll.set(0), P2.mhz_ramp_tumble.set(0), P2.mhz_updraft_ticks.set(0),
    ]


def _respawn(c):
    all_kinds = (*KINDS.values(), WALL_PIECE, CATAPULT_WEIGHT)
    return [
        *_reset_tail(c), V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
            when(c['rowIs'](*all_kinds), [call('s3k_object_home')]), V.obj_i.change(1),
        ]),
    ]


def _procedures(c):
    procs = [
        procedure('mhz_mush_bounce', _bounce_launch(), label='launch off a mushroom',
                  comment='Preserves horizontal speed, unrolls into the spring jump pose, and plays the mushroom bounce.'),
        procedure('mhz_chute_interrupt', _chute_interrupt(c), label='drop the parachute hold',
                  comment='Arms the 60-tick regrab wait and drops parachute control without changing hurt or launch motion.'),
    ]
    if c['live'](CAP):
        procs.append(procedure('mhz_mush_cap_step', _cap_motion(), label='sway and animate mushroom cap',
                               comment='Follows the 44-tick world sway clock and drops the top surface by 10 px while squashed.'))
    if c['live'](WALL):
        procs.append(procedure('mhz_mush_wall_piece', _wall_piece(), label='move broken wall piece'))
        if characters_live(c['view']):
            procs.append(procedure('mhz_mush_shatter_wall', _shatter_wall(c), label='break through Knuckles wall'))
    if c['live'](PLATFORM):
        procs.append(procedure('mhz_mush_platform_step', _platform_motion(c), label='animate or drop mushroom platform',
                               comment='The squash holds through the animation switch. Falling platforms wait 16 ticks.'))
    if c['live'](PARACHUTE):
        procs.append(_CHUTE_WALL_PROBE)
        procs.append(_CHUTE_RIDER_WALL)
        procs.append(_CHUTE_RIDER_VERT)
        procs.append(procedure('mhz_mush_chute_step', _chute_motion(c), label='sway and lower mushroom parachute',
                               comment='Save both speeds before swaying. Both riders grab at rest before the first drop.'))
        procs.append(procedure('mhz_mush_chute_collide', _chute_collide(c), label='check parachute rider terrain',
                               comment='Run rider wall, ceiling and floor sensors in the travel quadrant using the incoming radii.'))
        procs.append(procedure('mhz_mush_ride_chute', [_ride_parachute(c)], label='ride the mushroom parachute',
                               comment='Check speed before jump. Wall or floor contact changes rider speed and forces release next tick while keeping floor grounding or airborne roll.'))
    if c['live'](CATAPULT):
        procs.append(procedure('mhz_mush_catapult_step', _catapult_motion(c), label='seesaw mushroom catapult',
                               comment='Steps 8 px per tick between pads and launches riders when the far pad bottoms out.'))
    if c['live'](CATAPULT_WEIGHT):
        procs.append(procedure('mhz_mush_weight_step', _weight_motion(), label='bounce catapult weight'))
    return procs


family = {
    'kinds': KINDS,
    'invisible': [RAMP, UPDRAFT],
    'solidKinds': [WALL],
    'platformKinds': [CAP, PLATFORM, CATAPULT],
    'motionKinds': [CAP, PLATFORM, PARACHUTE, CATAPULT, CATAPULT_WEIGHT],
    'travel': {CAP: 4, PARACHUTE: 256, CATAPULT: 96, UPDRAFT: 64},
    'initRow': _init,
    'childRows': _children,
    'retained': _retained,
    'homeResets': _home,
    'resetTail': _reset_tail,
    'respawnHead': _respawn,
    'rowEach': _row_each,
    'machineryMotion': _motion,
    'afterWindow': _after_window,
    'platformContactHead': _platform_contact_head,
    'machineryContact': _contact,
    'machineryContactP2': _contact_p2,
    'afterContacts': _after_contacts,
    'afterContactsP2': _after_contacts,
    'poses': _poses,
    'declarationsAfterSprings': _declarations,
    'proceduresAfterContacts': _procedures,
}
