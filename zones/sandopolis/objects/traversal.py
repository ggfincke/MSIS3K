# zones/sandopolis/objects/traversal.py
# run sand currents, the loop drop, spring vines, hanging pulls and rappelling inside each player's record

from engine.core.animate import arctan_declarations, arctan_procedure
from engine.core.blocks import L, V, abs_, broadcast, call, floor, held, list_, named, procedure, repeat, when
from engine.core.tables import read_table
from engine.objects.rows import get, put
from engine.objects.runtime import define_block, hold_pose, number_param
from engine.player.characters import CHAR, source_radius
from engine.player.physics import carried_tick, clear_actions
from engine.player.sidekick import passing
from engine.player.tails import ANIM as TAILS_ANIM
from engine.player.tiles import deep_band

# WAIT is unused by switches, wires & quicksand (each keeps its own per-row waits)
ROW, WAIT = V.obj_tunnel, V.obj_tunnel_fan
GRIP_OFFSET = V.obj_tunnel_vy
CURRENT = V.obj_tunnel_previous
CURRENT_LIFT = 3.1875
GRAVITY = 56 / 256

SCALARS = read_table('zones/sandopolis/assets/tables/traversal-angles.json', 'SCALARS', list, 256)
SINE = read_table('zones/sandopolis/assets/tables/traversal-angles.json', 'SINE', list, 256)
WIRE_HANDLE = read_table('zones/sandopolis/assets/tables/traversal-wires.json', 'HANDLE_FRAMES', list, 16)
WIRE_POSE1 = read_table('zones/sandopolis/assets/tables/traversal-wires.json', 'POSE_MODE1', list, 16)
WIRE_POSE2 = read_table('zones/sandopolis/assets/tables/traversal-wires.json', 'POSE_MODE2', list, 16)
WIRE_POSE3 = read_table('zones/sandopolis/assets/tables/traversal-wires.json', 'POSE_MODE3', list, 16)
WIRE_FLIP3 = read_table('zones/sandopolis/assets/tables/traversal-wires.json', 'POSE_MODE3_FLIP', list, 16)
VINE_RECOIL = read_table('zones/sandopolis/assets/tables/traversal-vines.json', 'RECOIL', list, 53)
VINE_BEND = read_table('zones/sandopolis/assets/tables/traversal-vines.json', 'BEND', list, 98)


# state & timer hold the tick a switch or handle opens again for player 1 & 2. both are free on those rows
# & s3k_object_home zeroes them, so no wait outlives a reset, a respawn or the row's unload
_SHUT = define_block(
    'soz_shut_grip', ['keep the held row shut for', number_param('ticks')],
    lambda ticks: when(V.s3k_p2_pass, [put('timer', V.stage_ticks + ticks, ROW)],
                       else_=[put('state', V.stage_ticks + ticks, ROW)]),
    comment='Call this before the grip clears. Each switch and wire handle waits on its own for each player.',
)


def launch(vx, vy, *, detach=False):
    return [
        V.obj_standing.set(0), V.launch_preserve_vx.set(0), V.launch_vx.set(vx), V.launch_vy.set(vy),
        release() if detach else [],
        call('physics_launch'),
    ]


def _arm_jump(c):
    # sub_40f52, sub_4af80 & loc_4020a set jumping(a1) = 1 so air moves & jump cuts arm on release
    knux = [when(V.s3k_char.eq(CHAR['knuckles']), [V.knux_jump_armed.set(1)])] if c['chars'] else []
    return [V.s3k_jumping.set(1), V.jump_cut_possible.set(1), *knux]


def release(prefix=''):
    return [
        *[V[prefix + name].set(0) for name in ('obj_tunnel', 'obj_controlled', 'obj_tunnel_previous', 'obj_tunnel_vy',
                                               'obj_player_pose_object', 'obj_player_pose_ticks')],
        V[prefix + 'obj_player_pose'].set(''),
    ]


def hurt():
    # loc_40fd8 & loc_4b03c shake off a struck rider for a second. physics clears the row right after this
    return [when(ROW > 0, [_SHUT.call(60)]), release()]


def _drop_grip():
    # a floor or visibility release leaves the grabbed radius intact. undo clear_actions' roll reset
    # only on exit so hanging never counts as an attack
    return [V.rolling.set(0 + (GRIP_OFFSET + V.collision_radius).eq(14)), _SHUT.call(60), release()]


def _ready():
    # loc_4100e & loc_4b130 test the byte kept on this object for this player
    return (V.s3k_p2_pass & ~(V.stage_ticks < get('timer'))) | (~V.s3k_p2_pass & ~(V.stage_ticks < get('state')))


def _steer(vx):
    # right wins if both directions are down
    return [V.vx.set(vx), when(held('left'), [V.vx.set(-2)]), when(held('right'), [V.vx.set(2)])]


def _jump_from_grip(c, vy):
    # both jumps set y_radius to 14 without moving the source centre
    return [
        V.player_y.change(GRIP_OFFSET + V.collision_radius - 14),
        launch(V.vx, vy, detach=True), *_arm_jump(c),
    ]


def _let_go(c):
    # sub_4af80 takes the handle's last whole-pixel delta on each axis & plays sfx_Jump
    return [
        _steer(get('vx', ROW)), _SHUT.call(60),
        _jump_from_grip(c, get('vy', ROW) + 3.5), broadcast('sfx_jump'),
    ]


def _hang(c, below):
    # rows run on past the map's edge. ride the copy nearest this player so a seam moves them & the camera once
    return [
        V.player_x.change(get('x', ROW) - floor(V.player_x)),
        V.player_y.change(c['wdy'](get('y', ROW) - below - GRIP_OFFSET + floor(0 - V.player_y))),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
    ]


def _light_ride(c):
    # sub_40f52 waits longer if any arrow is down, steers left/right, sets jumping & plays no sound
    aimed = held('left') | held('right') | held('up') | held('down')
    return when(V.edge_z, [
        _steer(0), _SHUT.call(18 + 42 * aimed), _jump_from_grip(c, 3.5),
    ], else_=_hang(c, 48))


def _rope(c):
    # sub_4af80 lets either rider jump off while $2e == 2; the anchor runs legs from P1 alone
    anchor = get('parent', ROW)
    mode = get('width', anchor)
    spin = floor(((get('range', anchor) + 4) % 256) / 16) + 1
    return when(mode.eq(2) & V.edge_z, _let_go(c), else_=[
        _hang(c, 20),
        when(mode.eq(3), [
            V.facing.set(1 - 2 * L.soz_wire_flip3[spin]),
            V.player_pose.set('roll'),
        ]),
    ])


def _cable_frame(dx, dy_down):
    return [
        V.s3k_arctan_x.set(dx), V.s3k_arctan_y.set(dy_down), call('s3k_arctan'),
        put('frame', floor((V.s3k_arctan - 64 + 4) % 256 / 8)),
    ]


def _wire_anchor():
    # wire anchor columns: state=routine 0..9, vy=$32 length, vx=x_vel, timer=$30, top=$36 legs left,
    # width=$2e pose mode, contact_face=angle, contact_tick=$27 whip, range=$37 spin, cooldown=$3c extra
    st = V.soz_wire_state
    length = get('vy')
    lateral = get('subtype') > 15
    p1_held = V.obj_tunnel.eq(V.obj_i + 17)
    return [
        st.set(get('state')),
        # loc_4ab9e enters the last drop leg by raising $2e to 2 and falling straight into loc_4abaa
        when(st.eq(4), [put('width', 2), put('state', 5), st.set(5)]),
        when(st.eq(0), [when(p1_held, [put('state', 1)])]),
        when(st.eq(1), [
            when(~p1_held, [put('state', 9)]),
            put('vy', length + 2),
            when(get('vy').eq(192), [broadcast('sfx_glide_land'), put('state', 2), put('width', 1)]),
        ]),
        when(st.eq(2), [
            when(~p1_held, [put('state', 9)]),
            when(p1_held & V.edge_z & V.s3k_dead.eq(0), [
                broadcast('sfx_jump'), put('top', get('top') - 1),
                when(lateral, [
                    put('timer', floor(get('subtype') / 16) * 32 - 7),
                    put('contact_face', 128),
                    when(get('flip').eq(-1), [put('vx', 4), put('range', 128)],
                         else_=[put('vx', -4), put('range', 0)]),
                    put('flip', 0 - get('flip')),
                    put('width', 3), put('cooldown', 7),
                    put('state', 6 + get('top').eq(0)),
                ], else_=[
                    put('timer', 63), put('contact_face', 0),
                    put('state', 3 + get('top').eq(0)),
                ]),
            ]),
        ]),
        when(st.eq(3), [
            when(~p1_held, [put('state', 9)]),
            put('contact_face', (get('contact_face') + 2) % 256),
            put('vy', length + 2), put('timer', get('timer') - 1),
            when(get('timer') < 0, [broadcast('sfx_glide_land'), put('state', 2)]),
        ]),
        when(st.eq(5), [
            when(~p1_held, [put('state', 9)]),
            put('contact_face', (get('contact_face') + 2) % 256),
            put('vy', length + 2), put('timer', get('timer') - 1),
            when(get('timer') < 0, [put('contact_tick', get('contact_face')), put('state', 8)]),
        ]),
        when(st.eq(6), [
            put('x', get('x') + get('vx')),
            when(~p1_held, [put('state', 9)]),
            when(~(get('timer') < 26), [
                when(get('timer').eq(26), [put('width', 1)]),
                put('range', (get('range') + 4) % 256),
            ]),
            put('contact_face', (get('contact_face') + 2) % 256),
            put('vy', length + 1), put('timer', get('timer') - 1),
            when(get('timer') < 0, [put('vx', 0), broadcast('sfx_glide_land'), put('state', 2)]),
            when(get('cooldown') > 0, [
                put('vy', get('vy') + 1), put('contact_face', (get('contact_face') + 2) % 256),
            ]),
        ]),
        when(st.eq(7), [
            put('x', get('x') + get('vx')),
            when(~p1_held, [put('state', 9)]),
            when(~(get('timer') < 26), [put('range', (get('range') + 4) % 256)]),
            put('contact_face', (get('contact_face') + 2) % 256),
            put('vy', length + 1), put('timer', get('timer') - 1),
            when(get('timer') < 0, [
                put('vx', 0), put('width', 2), put('contact_tick', get('contact_face')), put('state', 8),
            ]),
            when(get('cooldown') > 0, [
                put('vy', get('vy') + 1), put('contact_face', (get('contact_face') + 2) % 256),
            ]),
        ]),
        when(st.eq(8), [
            when(~p1_held, [put('state', 9)]),
            put('contact_tick', (get('contact_tick') + 2) % 256),
            when((get('contact_tick') < 134) | ~(get('contact_tick') < 252), [
                put('contact_face', get('contact_tick')),
            ]),
        ]),
        when(st.eq(9), [
            put('vx', 0), put('cooldown', 0), V.soz_wire_shorten.set(1),
            when(~get('contact_face').eq(0), [
                when(~(get('contact_tick') < 134), [
                    put('contact_face', 252),
                    put('contact_tick', (get('contact_tick') + 2) % 256),
                    when(~(get('contact_tick') < 128), [V.soz_wire_shorten.set(0)]),
                ], else_=[
                    put('contact_face', (get('contact_face') + 2) % 256),
                    when(~(get('contact_face') < 128) & (get('contact_face') < 252), [put('contact_face', 0)]),
                    put('contact_tick', 0),
                ]),
            ]),
            when(V.soz_wire_shorten.eq(1), [
                put('vy', length - 4),
                when(~(get('vy') > 48), [
                    put('vy', 48), put('width', 0), put('top', get('subtype') % 16), put('state', 0),
                ]),
            ]),
        ]),
    ]


def wire(c):
    # the top of a long wire can leave the collision neighborhood before its handle does
    anchor = get('parent')
    prev = V.obj_i - 1
    length = get('vy', anchor)
    ang = (get('contact_face', anchor) + 128 * get('flip', anchor).eq(1)) % 256
    whip_ang = (get('contact_tick', anchor) + 128 * get('flip', anchor).eq(-1)) % 256
    dx, dy_down = V.soz_wire_dx, V.soz_wire_dy
    old_x, old_y = V.soz_wire_dx, V.soz_wire_dy
    scale = (length - 256) / 16
    tilt = V.s3k_arctan
    curl = V.soz_wire_state
    return [
        c['onKind']('wire', _wire_anchor()),
        c['onKind']('cable', [
            when(get('range').eq(1), [
                # loc_4ad7a: rigid 16-px segment steps from anchor angle and length
                # divs truncates toward zero, then asr rounds the signed tilt input down
                dx.set(L.soz_scalars[ang + 1] * 32 / length),
                dx.set(floor(abs_(dx)) * (1 - 2 * (dx < 0))),
                V.s3k_arctan_x.set(floor(dx / 16)), V.s3k_arctan_y.set(length), call('s3k_arctan'),
                dx.set(dx / 256), dy_down.set(floor(L.soz_scalars[tilt + 1] / 4) / 256),
                put('vx', dx), put('vy', dy_down),
                put('x', get('x', anchor) + scale * dx),
                put('y', get('home_y', anchor) - scale * dy_down),
                *_cable_frame(dx, dy_down),
            ], else_=[
                # loc_4ae50: chain from the predecessor cable; segment 13 curls during the last-leg whip
                put('vx', get('vx', prev)), put('vy', get('vy', prev)),
                put('frame', get('frame', prev)),
                put('x', get('x', prev) + get('vx', prev)),
                put('y', get('y', prev) - get('vy', prev)),
                when(get('range').eq(13) & get('width', anchor).eq(2) & ~(get('contact_tick', anchor) < 134), [
                    curl.set(floor(L.soz_sine[whip_ang + 1] * 60 / 256) + 64),
                    dx.set(floor(L.soz_scalars[curl + 65] / 4) / 256),
                    dy_down.set(floor(L.soz_scalars[curl + 1] / 4) / 256),
                    put('vx', dx), put('vy', dy_down),
                    *_cable_frame(dx, dy_down),
                ]),
            ]),
            put('visible', 0 + (floor(0 - get('y')) + 16 > 0 - get('home_y', anchor))),
        ]),
        c['onKind']('handle', [
            # the handle ends the chain. only its high words reach riders, with y rounded before inversion
            old_x.set(get('x')), old_y.set(get('y')),
            put('x', floor(get('x', prev) + get('vx', prev))),
            put('y', 0 - floor(get('vy', prev) - get('y', prev))),
            # loc_4af0a keeps the last nonzero whole-pixel step on each axis for sub_4af80's release velocity
            when(get('state', anchor).eq(0), [put('vx', 0), put('vy', 0)], else_=[
                when(~get('x').eq(old_x), [put('vx', get('x') - old_x)]),
                when(~get('y').eq(old_y), [put('vy', get('y') - old_y)]),
            ]),
            put('frame', 33),
            when(get('width', anchor).eq(3), [
                put('frame', L.soz_wire_handle[floor(((get('range', anchor) + 4) % 256) / 16) + 1]),
            ]),
            _drop_partner(),
        ]),
    ]


def _on_screen(c):
    # Render_Sprites reads whole-pixel x & y words separately from the source centre (GRIP_OFFSET above ours):
    # left and top edges hold, right and bottom release
    view = c['view']
    half_x, half_y = view['halfWidth'] + 24, view['height'] // 2 + 24
    dx = floor(V.player_x) - floor(V.camera_x)
    dy = c['wdy'](floor(0 - V.camera_y) - floor(0 - V.player_y) + GRIP_OFFSET)
    return ~(dx < -half_x) & (dx < half_x) & (dy > -half_y) & ~(dy > half_y)


def _carry(c):
    loop = c['rowIs']('drop', index=ROW)
    light = c['rowIs']('light', index=ROW)
    drop_dy = floor(c['wdy'](get('y', ROW) - V.player_y)) - (source_radius(c['chars']) - V.collision_radius)
    return when(loop, [
        # loc_40508 moves by old y_vel then adds $38 gravity, releasing once y_pos(a1) - y_pos(a0) >= range
        V.rolling.set(1), V.player_pose.set('jump'), V.vx.set(0),
        V.player_y.change(V.vy), V.vy.change(0 - GRAVITY),
        when(~(drop_dy < get('range', ROW)), release()),
    ], else_=[when(light, [_light_ride(c)], else_=_rope(c))])


def _pose_blocks(c, *, p2=False):
    # loc_4b04a chooses the rider's hang lean or sideways spin frame from the anchor's mode & angle
    anchor = get('parent', ROW)
    mode = get('width', anchor)
    per = 6 - V.s3k_char.eq(CHAR['tails']) if c['chars'] else 6
    cell = V.obj_ax
    grip_y = V.camera_y + c['wdy'](GRIP_OFFSET + 20 - floor(0 - V.player_y) - V.camera_y)
    idx1 = floor(((get('contact_face', anchor) * 2 + 8) % 256) / 16) + 1
    idx2 = floor(((get('contact_face', anchor) + 8) % 256) / 16) + 1
    idx3 = floor(((get('range', anchor) + 4) % 256) / 16) + 1
    set_ticks = (V.obj_player_pose_ticks.set(cell * per + 1) if p2 else
                 [V.obj_previous_pose.set(V.obj_player_pose), V.obj_previous_pose_object.set(ROW),
                  V.obj_player_pose_ticks.set(cell * per)])
    return [
        when((ROW > 0) & ~V.hurt_active, [
            when(c['rowIs']('light', index=ROW), [
                *hold_pose('hang', ROW, V.facing, get('x', ROW), grip_y),
            ]),
            when(c['rowIs']('handle', index=ROW), [
                when(mode.eq(3), [
                    *hold_pose('twirl', ROW, 1 - 2 * L.soz_wire_flip3[idx3], V.player_x, V.player_y),
                    cell.set(L.soz_wire_pose3[idx3] - 228), set_ticks,
                ], else_=[
                    *hold_pose('hang', ROW, V.facing, get('x', ROW), grip_y),
                    cell.set(2),
                    when(mode.eq(1), [cell.set(L.soz_wire_pose1[idx1] - 144)]),
                    when(mode.eq(2), [cell.set(L.soz_wire_pose2[idx2] - 144)]),
                    set_ticks,
                ]),
            ]),
        ]),
    ]


def poses(c):
    return _pose_blocks(c, p2=False)


def poses_p2(c):
    return [when(ROW.eq(0) | V.hurt_active, [
        V.obj_player_pose.set(''), V.obj_player_pose_object.set(0), V.obj_player_pose_ticks.set(0),
    ], else_=_pose_blocks(c, p2=True))]


def machinery(c):
    light = c['rowIs']('light', index=ROW)
    grip = c['rowIs']('light', 'handle', index=ROW)
    # the partner's jump edge is sampled after object motion. check both riders before clear_actions drops grounded
    ride = [
        # loc_40fd8 & loc_4b03c shake off an unseen rider for a second. he already spent this tick under object
        # control, so he starts to fall on the next one
        when(grip & ~_on_screen(c), _drop_grip()),
        when(light & (get('subtype', ROW) > 127) & ~V.edge_z, [call('soz_switch_floor')]) if c['has'](2) else [],
        when(ROW > 0, [clear_actions(), _carry(c)]),
    ]
    return {
        'declarations': [
            *arctan_declarations(), list_('soz_scalars', SCALARS), list_('soz_sine', SINE),
            list_('soz_wire_handle', WIRE_HANDLE),
            list_('soz_wire_pose1', WIRE_POSE1),
            list_('soz_wire_pose2', WIRE_POSE2),
            list_('soz_wire_pose3', WIRE_POSE3),
            list_('soz_wire_flip3', WIRE_FLIP3),
            list_('soz_vine_recoil', VINE_RECOIL),
            list_('soz_vine_bend', VINE_BEND),
            *(named('soz_wire_' + name, 0) for name in ('state', 'shorten', 'dx', 'dy')),
            named('soz_vine_tick', -1),
            *(named('soz_vine_' + name, 0) for name in ('row', 'd4', 'd5', 'i')),
        ],
        'procedures': [
            arctan_procedure(), *([_switch_floor()] if c['has'](2) else []),
            *([_RAMP_LAUNCH] if c['has'](1) else []), _SHUT,
            _vine_rider_proc(c), _vine_clearance_proc(), _vine_solid_proc(c), _vine_settle_proc(c),
            procedure('s3k_machinery_reset', [release(), WAIT.set(0)], label='release the pulley or loop'),
            procedure('s3k_machinery_controlled', [
                when(WAIT > 0, [WAIT.change(-1)]),
                when((ROW > 0) & (~get('active', ROW).eq(1) | V.hurt_active), release()),
                V.obj_controlled.set(0 + (ROW > 0)),
            ], label='check the current grip',
                comment='Let go even if the switch or wire has left the area where nearby objects move.'),
            procedure('s3k_controlled_tick', carried_tick(ride, clear=False), label='ride the pulley or loop',
                      comment='Jump to start each wire leg, then jump again to let go. Steering replaces only the '
                              'horizontal speed. On switches a jump takes priority over touching the floor. '
                              'A rider who leaves the view drops off before any of that and falls from the next tick.'),
        ],
    }


def sidekick(c, normal):
    return [when(V.s3k_p1_s3k_player_hold.eq(0) & ~V.s3k_transition_lock.eq(2), [
        call('s3k_machinery_controlled'),
        when(V.obj_controlled, [call('physics_sample_input'), call('s3k_controlled_tick')], else_=normal),
    ])]


def _grip(c):
    # keep the grabbed character's radius for SonicOnObjHitFloor even after clear_actions cancels rolling
    return [
        GRIP_OFFSET.set(source_radius(c['chars']) - V.collision_radius),
        ROW.set(V.obj_i), V.obj_controlled.set(1), CURRENT.set(0), V.obj_standing.set(0),
    ]


def _clear_char(c):
    return [when(~V.s3k_char.eq(0), [call('s3k_char_clear')])] if c['chars'] else []


def half_speed(speed):
    # asr on a signed 8.8 velocity
    return floor(speed * 128) / 256


def _vertical_flow(rising, lift):
    # -0.4375 + physics_air_input's -0.21875 = exact -$A8 (-0.65625) sinking speed
    return when(V.vy > 0, [V.vy.change(-0.40625)], else_=[
        V.vy.set(-0.65625 + GRAVITY), when(rising, [V.vy.set(lift + GRAVITY)]),
    ])


def _src_box(c, half_x, half_y):
    dx = floor(V.player_x) - get('x')
    dy = floor(V.obj_player_dy) - (source_radius(c['chars']) - V.collision_radius)
    return ~(dx < 0 - half_x) & (dx < half_x) & ~(dy < 0 - half_y) & (dy < half_y)


def _sand_roll(c, rolling):
    # sand never moves y_pos when changing roll. even loc_3fff2, which only clears the flag,
    # changes our inferred radius. keep the source centre fixed through the change
    radius = source_radius(c['chars'])
    if rolling:
        return [V.player_y.change(radius - 14), V.rolling.set(1)]
    return [when(V.rolling, [V.rolling.set(0), V.player_y.change(14 - radius)])]


def _current(c, rising):
    # loc_3ff9e allows a lift from the floor only for inverted currents. loc_40084 damps x every eighth tick
    inside = _src_box(c, 32, get('top'))
    free = ROW.eq(0) & ~V.hurt_active & ~V.obj_controlled & V.s3k_dead.eq(0) & V.obj_standing.eq(0)
    return [when(CURRENT.eq(V.obj_i), [
        when(inside & free & ~V.grounded, [
            when((V.stage_ticks % 8).eq(0), [V.vx.set(half_speed(V.vx))]),
            _vertical_flow(rising, CURRENT_LIFT),
        ], else_=[CURRENT.set(0)]),
    ], else_=[
        when(CURRENT.eq(0) & inside & free & (~V.grounded | rising), [
            # gravity runs before displacement here. start the lift now so the first step clears the floor
            when(V.grounded, [V.vy.set(CURRENT_LIFT + GRAVITY)]),
            CURRENT.set(V.obj_i), V.grounded.set(0), V.ground_speed.set(1 / 256), *_sand_roll(c, False),
            V.spin_charge.set(0), V.homing_active.set(0), V.stomp_active.set(0), V.s3k_jumping.set(0),
            V.jump_cut_possible.set(0), V.coyote_ticks.set(0), *_clear_char(c),
        ]),
    ])]


def _sand_fall(c, rising):
    # sub_3fd4e: entry halves vx/vy; staying allows repeated jumps with sand drag on the same tick
    inside = _src_box(c, 16, get('top'))
    free = ROW.eq(0) & ~V.hurt_active & ~V.obj_controlled & V.s3k_dead.eq(0) & V.obj_standing.eq(0)
    return [when(CURRENT.eq(V.obj_i), [
        when(inside & free & ~V.grounded, [
            when(V.edge_z, [V.vy.set(8), broadcast('sfx_jump')]),
            V.vx.set(half_speed(V.vx)), _vertical_flow(rising, 1.59375),
        ], else_=[CURRENT.set(0)]),
    ], else_=[
        when(CURRENT.eq(0) & inside & free & ~V.grounded, [
            CURRENT.set(V.obj_i), *_sand_roll(c, True), V.player_pose.set('jump'),
            V.homing_active.set(0), V.stomp_active.set(0), V.s3k_jumping.set(0),
            V.jump_cut_possible.set(0), *_clear_char(c),
            V.vx.set(half_speed(V.vx)), V.vy.set(0 - half_speed(0 - V.vy)),
        ]),
    ])]


def _sand_stream(c):
    # sub_3fe70: horizontal sand conveyor; vx/vy hold per-player first tick after 30 skipped ticks on this row
    inside = _src_box(c, get('width'), 16)
    free = ROW.eq(0) & ~V.hurt_active & ~V.obj_controlled & V.s3k_dead.eq(0) & V.obj_standing.eq(0)
    ready = (V.s3k_p2_pass & ~(V.stage_ticks < get('vy'))) | (~V.s3k_p2_pass & ~(V.stage_ticks < get('vx')))
    shut = when(V.s3k_p2_pass, [put('vy', V.stage_ticks + 31)], else_=[put('vx', V.stage_ticks + 31)])
    return [when(CURRENT.eq(V.obj_i), [
        when(inside & free & ~V.grounded, [
            when(V.edge_z, [
                V.vy.set(-4), shut, CURRENT.set(0), broadcast('sfx_jump'),
            ], else_=[
                # +GRAVITY cancels physics_air_input's pre-step gravity so y stays flat as in S3K
                V.vy.set(GRAVITY), V.vx.set(half_speed(V.vx)), V.player_x.change(0.6875 * get('flip')),
            ]),
        ], else_=[when(~V.hurt_active & V.s3k_dead.eq(0), [V.vy.set(0)]), CURRENT.set(0)]),
    ], else_=[
        when(CURRENT.eq(0) & ready & inside & free & ~V.grounded & ~(V.vy > 0), [
            CURRENT.set(V.obj_i), *_sand_roll(c, True), V.player_pose.set('jump'),
            V.homing_active.set(0), V.stomp_active.set(0), V.s3k_jumping.set(0),
            V.jump_cut_possible.set(0), *_clear_char(c),
            V.vx.set(half_speed(V.vx)), V.vy.set(0 - half_speed(0 - V.vy)),
        ]),
    ])]


def _sand_surface(c, rising):
    # sub_400f0: never kills (pits use hurt-v or killFromBound); recovers hurt_active & drags rising exits
    inside = _src_box(c, get('width'), 32)
    free = ROW.eq(0) & ~V.obj_controlled & V.obj_standing.eq(0) & V.s3k_dead.eq(0)
    jump_vy = 6.5 - 0.5 * V.s3k_char.eq(CHAR['knuckles'])
    return [when(CURRENT.eq(V.obj_i), [
        when(inside & free & ~V.grounded, [
            when(V.edge_z, [
                CURRENT.set(0), V.player_y.change(source_radius(c['chars']) - 14),
                launch(V.vx, jump_vy), *_arm_jump(c), broadcast('sfx_jump'),
            ], else_=[
                V.vx.set(half_speed(V.vx)), V.ground_speed.set(V.vx), _vertical_flow(rising, 1.59375),
            ]),
        ], else_=[CURRENT.set(0)]),
    ], else_=[
        when(CURRENT.eq(0) & inside & free & ~V.grounded, [
            when(V.vy > 0, [V.vy.change(-0.40625)], else_=[
                CURRENT.set(V.obj_i), *_sand_roll(c, False), V.spin_charge.set(0),
                V.homing_active.set(0), V.stomp_active.set(0), V.s3k_jumping.set(0),
                V.jump_cut_possible.set(0), *_clear_char(c),
                V.vx.set(half_speed(V.vx)), V.ground_speed.set(V.vx), V.vy.set(0 - half_speed(0 - V.vy)),
                when(V.hurt_active, [V.hurt_active.set(0), V.invulnerable_ticks.set(120), V.player_pose.set('fall')]),
            ]),
        ]),
    ])]


def _sand(c):
    mode = get('state')
    rising = get('flip_y').eq(-1)
    return [
        when(mode.eq(0), _sand_fall(c, rising)),
        when(mode.eq(1), _sand_stream(c)),
        when(mode.eq(2), _current(c, rising)),
        when(mode.eq(3), _sand_surface(c, rising)),
    ]


def _vine_stood(row):
    # sub_4093e & SolidObjectTopSloped_1P test the standing bit this player ended the last tick with
    return (floor(get('frame', row) / (1 + V.s3k_p2_pass)) % 2).eq(1)


def _vine_height(row, u, out, d5):
    # sub_40a08: piecewise-linear V through (0, 0) -> (d5, d5 + dip) -> (96, 96); d5 == 0 keeps the last built curve
    peak = V.obj_phase
    point = V.obj_solid_ox
    amp = V.obj_solid_dy
    # both slopes are signed 8.8 quotients. the second starts with the first segment's accumulated fraction
    return [
        *([point.set(d5)] if d5 is not point else []),
        amp.set(get('vy', row)),
        when(point.eq(0), [point.set(get('origin_x', row)), amp.set(get('origin_y', row))]),
        peak.set(point * 256 + L.soz_vine_bend[point + 1] * amp),
        out.set(0),
        when(point > 0, [out.set(floor(peak / point))]),
        when(u < point, [out.set(floor(u * out / 256))], else_=[
            peak.set((96 * 256 - peak) / (96 - point)),
            peak.set(floor(abs_(peak)) * (1 - 2 * (peak < 0))),
            out.set(floor((point * out + (u - point) * peak) / 256)),
        ]),
    ]


def vine_top(c, row, land):
    # hold a standing vine rider at current y through movement substeps, undoing any floor snap under a bent vine;
    # soz_vine_settle runs sub_40878, sub_40a08 & SolidObjectTopSloped once both players finish
    u = V.obj_ax
    over = ~(u < 0) & (u < 96)
    riding = V.obj_standing.eq(row) & V.s3k_step_was_grounded
    floor_hit = riding & (V.grounded | ~V.surface_angle.eq(0))
    return [
        when(floor_hit, [
            when(V.s3k_push_side.eq(0), [
                when(~V.surface_angle.eq(0), [V.player_x.set(V.s3k_ground_x)]),
                V.vx.set(V.ground_speed),
            ]),
            V.player_y.set(V.previous_y), V.vy.set(0), V.surface_angle.set(0), V.grounded.set(0),
        ]),
        u.set(floor(V.player_x) - get('x', row) + 48),
        when(get('flip', row).eq(-1), [u.set(95 - u)]),
        when(riding & over, [
            V.obj_platform_top.set(V.player_y - V.collision_radius), land,
        ], else_=[when(V.obj_standing.eq(row), [V.obj_standing.set(0)])]),
    ]


def _vine_motion():
    # snapshot last tick's standing bits (1 for P1, 2 for P2) & seed the curve after each home reset;
    # soz_vine_settle resolves bend, recoil, links and both players' slope contacts after both passes
    p1 = V.obj_standing.eq(V.obj_i) & V.grounded
    p2 = passing() & V.s3k_p2_obj_standing.eq(V.obj_i) & V.s3k_p2_grounded
    return [
        when(get('contact_tick').eq(-1), [
            put('origin_x', 96), put('origin_y', 0), put('contact_tick', -2),
        ]),
        put('frame', 0 + p1 + 2 * p2),
        V.soz_vine_tick.set(V.stage_ticks),
    ]


def _vine_rider_proc(c):
    # sub_4093e: track each rider's entry side (vx for P1, contact_face for P2) & launch across u = $3c (60)
    row = V.soz_vine_row
    u, side = V.obj_ax, V.obj_ay
    fling = [
        when(V.s3k_p2_pass, [put('contact_face', 0, row)], else_=[put('vx', 0, row)]),
        put('state', 1, row),
        launch(-14.9375 * get('flip', row), 14.9375),
        V.facing.set(0 - get('flip', row)), V.rolling.set(0), V.player_pose.set('fall'),
        when(~V.s3k_char.eq(0), [call('s3k_char_pose')]) if c['chars'] else [],
        broadcast('sfx_spring'),
    ]
    return procedure('soz_vine_rider', [
        when(_vine_stood(row), [
            u.set(floor(V.player_x) - get('x', row) + 48),
            when(get('flip', row).eq(-1), [u.set(95 - u)]),
            when(~(u < 0) & (u < 96), [
                V.soz_vine_d5.set(u), V.soz_vine_d4.set(-256),
                when(V.s3k_p2_pass, [side.set(get('contact_face', row))], else_=[side.set(get('vx', row))]),
                when(side.eq(0), [
                    when(V.s3k_p2_pass, [put('contact_face', 1 - 2 * (u < 60), row)],
                         else_=[put('vx', 1 - 2 * (u < 60), row)]),
                ], else_=[
                    when(side < 0, [
                        when(~(u < 60), fling),
                    ], else_=[
                        when(get('flip', row).eq(1), [V.ground_speed.change(-24 / 256)],
                             else_=[V.ground_speed.change(25 / 256)]),
                        when(u < 60, fling),
                    ]),
                ]),
            ]),
        ], else_=[
            when(V.s3k_p2_pass, [put('contact_face', 0, row)], else_=[put('vx', 0, row)]),
        ]),
    ], label='update spring vine rider',
        comment='Matches sub_4093E: record entry side, nudge downhill past 60, and fling across 60.')


def _vine_clearance_proc():
    # the port checks the head before the vine moves. sweep that same probe through the proposed lift
    top = V.obj_platform_top
    rise = top + V.collision_radius - V.player_y
    return procedure('soz_vine_clearance', [
        V.s3k_sensor_x.set(V.player_x), V.s3k_sensor_y.set(top + 2 * V.collision_radius),
        V.s3k_sensor_direction.set(2), V.s3k_sensor_mask.set(2),
        V.s3k_sensor_min.set(0), V.s3k_sensor_max.set(0),
        when(rise > 0, [V.s3k_sensor_min.set(0 - rise)]),
        call('s3k_sensor'),
        # a falling player's head can already overlap the lip before the vine catches them
        when(~V.s3k_sensor_found & V.s3k_sensor_origin_inside, [
            V.s3k_sensor_min.change(deep_band()), call('s3k_sensor'),
        ]),
        when(V.s3k_sensor_found, [top.change(V.s3k_sensor_distance)]),
    ], label='check headroom on the vine',
        comment='The vine lifts after body collision. Stop this rider at the first ceiling on their path '
                'without shortening the recoil for the links or the other rider.')


def _vine_landing_pose(c):
    if not c['chars']:
        return []
    # physics_tick already counted this frame. Animate_Tails shares a phase across walking and running
    anim = V.tails_anim
    stride = anim.eq(TAILS_ANIM['walk']) | anim.eq(TAILS_ANIM['run'])
    moving = ~V.rolling & V.spin_charge.eq(0) & ~V.skid_active & ~V.ground_speed.eq(0)
    tails = [
        when(moving & stride, [
            when(abs_(V.ground_speed) * V.s3k_speed_mul < 6, [anim.set(TAILS_ANIM['walk'])],
                 else_=[anim.set(TAILS_ANIM['run'])]),
        ], else_=[
            when(~(V.rolling & anim.eq(TAILS_ANIM['roll'])), [call('s3k_char_pose')]),
        ]),
    ]
    # knuckles counts fall and run as one stride too
    knuckles = when(V.player_pose.eq('run') & V.knux_anim_pose.eq('fall'), [
        V.knux_anim_pose.set('run'),
    ], else_=[call('s3k_char_pose')])
    return when(~V.s3k_step_was_grounded, [
        when(V.s3k_char.eq(CHAR['tails']), tails),
        when(V.s3k_char.eq(CHAR['knuckles']), [knuckles]),
    ])


def _vine_solid_proc(c):
    # SolidObjectTopSloped_1P against the vine curve built after both players moved
    row = V.soz_vine_row
    u, h = V.obj_ax, V.obj_ay
    over = ~(u < 0) & (u < 96)
    # exact integer delta so depth never suffers float roundoff & player_y keeps its fraction
    row_dy = floor(c['wdy'](get('y', row) - V.player_y)) - 40
    depth = h + V.collision_radius
    can_land = ~V.obj_controlled & ~V.obj_boss_controlled & V.s3k_dead.eq(0) & ~(V.vy > 0)
    hurt_landing = [
        V.hurt_active.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0),
        V.jump_buffer.set(0), V.invulnerable_ticks.set(120),
    ]
    ground_pose = when(V.rolling | (V.spin_charge > 0), [V.player_pose.set('roll')], else_=[
        when(V.skid_active, [V.player_pose.set('skid')], else_=[
            when(abs_(V.ground_speed) > 0.4, [V.player_pose.set('run')], else_=[V.player_pose.set('idle')]),
        ]),
    ])
    return procedure('soz_vine_solid', [
        u.set(floor(V.player_x) - get('x', row) + 48),
        when(get('flip', row).eq(-1), [u.set(95 - u)]),
        when(_vine_stood(row), [
            when(V.obj_standing.eq(row) & V.grounded & over, [
                *_vine_height(row, u, h, get('range', row)),
                V.obj_platform_top.set(V.player_y + row_dy + h), call('soz_vine_clearance'),
                V.player_y.set(V.obj_platform_top + V.collision_radius),
            ], else_=[
                when(V.obj_standing.eq(row), [V.obj_standing.set(0), V.grounded.set(0)]),
            ]),
        ], else_=[
            when(can_land & over, [
                *_vine_height(row, u, h, get('range', row)),
                h.change(row_dy),
                # loc_1e45a accepts -16..-1 after the four-pixel probe & lands one pixel above the slope
                when((depth > -4) & ~(depth > 12), [
                    V.s3k_step_was_grounded.set(V.grounded),
                    V.obj_platform_row.set(row), V.obj_platform_top.set(V.player_y + h + 1),
                    call('soz_vine_clearance'), call('s3k_platform_land'), V.s3k_jumping.set(0),
                    when(V.hurt_active, hurt_landing),
                    when(~V.s3k_step_was_grounded, [call('s3k_air_landing')]),
                    when(V.grounded, [
                        ground_pose, _vine_landing_pose(c),
                    ], else_=[when(V.rolling, [V.player_pose.set('jump')])]),
                ]),
            ]),
        ]),
    ], label='resolve spring vine slope',
        comment='Check the slope after both players move. Physics already advanced their animations, '
                'so keep the current frame when landing continues a stride or roll.')


def _vine_settle_proc(c):
    # Obj_SOZSpringVine (loc_40852): sub_40878 for P2 then P1, sub_40a08 for links, then SolidObjectTopSloped
    row, i = V.soz_vine_row, V.soz_vine_i
    d4, d5 = V.soz_vine_d4, V.soz_vine_d5
    p2_stood = floor(get('frame', row) / 2).eq(1)
    p2_u = floor(V.s3k_p2_player_x) - get('x', row) + 48
    p2_near = p2_stood | V.s3k_p2_obj_standing.eq(row) | (~(p2_u < 0) & (p2_u < 96))
    k, u = V.obj_j, V.obj_ax
    update_links = [
        put('origin_x', get('range', row), row), put('origin_y', get('vy', row), row),
        k.set(0), repeat(8, [
            when(get('flip', row).eq(-1), [u.set(90 - k * 12)], else_=[u.set(6 + k * 12)]),
            *_vine_height(row, u, V.obj_ay, get('range', row)),
            put('y', get('home_y', row) - 46 + V.obj_ay, row + 1 + k),
            k.change(1),
        ]),
    ]
    p2_rider = (when(passing() & p2_stood, [
        call('s3k_p2_enter'), call('soz_vine_rider'), call('s3k_p2_leave'),
    ], else_=[put('contact_face', 0, row)]) if c['chars'] else [])
    p2_solid = (when(passing() & p2_near, [
        call('s3k_p2_enter'), call('soz_vine_solid'), call('s3k_p2_leave'),
    ]) if c['chars'] else [])
    settle_one = [
        d4.set(0), d5.set(get('range', row)),
        p2_rider, call('soz_vine_rider'), put('range', d5, row),
        when(get('state', row).eq(1), [
            put('vy', L.soz_vine_recoil[get('timer', row) + 1], row),
            when(get('vy', row).eq(0), [
                put('state', 0, row), put('timer', 0, row),
            ], else_=[put('timer', get('timer', row) + 1, row)]),
        ], else_=[
            when(get('vy', row) < d4, [put('vy', get('vy', row) + 64, row)], else_=[
                when(get('vy', row) > d4, [put('vy', get('vy', row) - 64, row)]),
            ]),
        ]),
        when(get('range', row) > 0, update_links),
        call('soz_vine_solid'), p2_solid,
    ]
    return procedure('soz_vine_settle', [
        V.soz_vine_tick.set(-1),
        when(V.s3k_dead.eq(0), [
            i.set(1), repeat(L.obj_platforms.length, [
                row.set(L.obj_platforms[i]),
                when(c['rowIs']('vine', index=row) & get('active', row).eq(1), settle_one),
                i.change(1),
            ]),
        ]),
    ], label='settle spring vines',
        comment='Runs Obj_SOZSpringVine after both players move: sub_40878 for P2 then P1, sub_40a08 for the '
                'curve and eight links, then SolidObjectTopSloped for P1 then P2.')


def settle_vines():
    # run from afterPlayers once both players have moved and resolved contacts
    return when(V.soz_vine_tick.eq(V.stage_ticks), [call('soz_vine_settle')])


def _switch_floor():
    # SonicOnObjHitFloor probes the rider's path. the moving background uses the same depth band as soz_surface
    index, height = V.soz_sand_index, V.soz_sand_y
    return procedure('soz_switch_floor', [
        V.s3k_sensor_x.set(floor(V.player_x)), V.s3k_sensor_y.set(0 - floor(0 - V.player_y) - V.collision_radius),
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
        # findfloor reports zero one pixel above the first filled row
        V.s3k_sensor_min.set(-14), V.s3k_sensor_max.set(1), call('s3k_sensor'),
        when(V.soz_flood > 0, [
            index.set(floor((V.s3k_sensor_x - 0x1D30) / 4) + 1),
            when((index > 0) & ~(index > L.soz_sand_profile.length), [
                height.set(L.soz_sand_profile[index]),
                when(~(height < 0), [
                    height.set(0x2E0 + floor(V.soz_rise) - height),
                    height.set((height - V.s3k_sensor_y + 1024) % 2048 - 1024),
                    when(~(height < -1) & (height < 80), [V.s3k_sensor_found.set(1)]),
                ]),
            ]),
        ]),
        when(V.s3k_sensor_found | V.s3k_sensor_origin_inside, _drop_grip()),
    ], label='check the switch rider’s feet',
        comment='The switch already moved. Check this rider’s old position on their own path and the nearest '
                'copy of the rising sand before moving them with it.')


def _drop_partner():
    # the swap skips a returning partner, so also drop the grip when the cpu leaves play
    return when(V.s3k_p2_obj_tunnel.eq(V.obj_i), [when((V.s3k_p2_s3k_dead > 0) | ~passing(), [
        put('timer', V.stage_ticks + 60), release('s3k_p2_'),
    ])])


def _light(c):
    # loc_40ec4 reads both grips before either player moves. loc_40ed8 plays no sound at full extension
    pulled = ROW.eq(V.obj_i)
    partner = passing() & V.s3k_p2_obj_tunnel.eq(V.obj_i)
    length = get('vy')
    limit = (get('subtype') % 128) * 8
    return [
        when(pulled | partner, [
            when(length < limit, [
                put('vy', length + 2),
                when(length.eq(limit), [
                    # anpal_soz2 runs before sprites. soz_pyramid still has this tick to count
                    V.soz_darkness.set(0), V.soz_light_ticks.set(901), V.soz_ghost_ticks.set(0),
                ]),
            ]),
        ], else_=[when(length > 0, [put('vy', length - 2)])]),
        put('y', get('home_y') - length), put('frame', floor(length / 8) + (length > 0)),
        _drop_partner(),
    ]


def motion(c):
    on = c['onKind']
    return [
        on('light', _light(c)),
        on('light-base', [put('frame', 6)]),
        # sub_1e8c6 needs both sides before cpu steering can nudge the second player across the line
        on('auto-spin', [
            put('state', 0 + (V.player_x < get('x'))), put('timer', 0 + (V.s3k_p2_player_x < get('x'))),
        ]),
        on('vine', _vine_motion()),
    ]


_RAMP_LAUNCH = define_block(
    'soz_ramp_launch', ['launch from ramp and keep roll', number_param('rolling')],
    lambda rolling: [
        launch(V.vx + 4 * get('flip'), 7), V.ground_speed.set(1 / 256), V.rolling.set(rolling),
        when(~V.rolling, [V.player_pose.set('fall')]),
    ], comment='Keep the incoming roll after the launch so running up a ramp gives no extra attack.')


def _ramp(c):
    # sub_24d9a reads x_vel, not the speed along the slope, and plays no roll sound
    dx = floor(V.player_x) - get('x')
    dy = floor(V.obj_player_dy) - (source_radius(c['chars']) - V.collision_radius)
    inside = ~(dx < -16) & (dx < 16) & ~(dy < -20) & ~(dy > 32)
    forward = V.vx * get('flip')
    return [when(inside & V.grounded & ~V.obj_controlled & ~(forward < 4), [
        _RAMP_LAUNCH.call(V.rolling),
    ])]


def _auto_spin(c):
    # all sandopolis triggers are subtype $30: cross the line on foot, keeping the incoming speed
    began_left = (V.s3k_p2_pass & get('timer').eq(1)) | (~V.s3k_p2_pass & get('state').eq(1))
    ended_left = V.player_x < get('x')
    crossing = (began_left & ~ended_left & get('flip').eq(1)) | (~began_left & ended_left & get('flip').eq(-1))
    dy = floor(V.obj_player_dy) - (source_radius(c['chars']) - V.collision_radius)
    within = ~(dy < -32) & (dy < 32)
    return [when(crossing & within & V.grounded & ~V.rolling, [
        V.rolling.set(1), broadcast('sfx_roll'),
    ])]


def contact(c):
    on = c['onKind']
    free = ROW.eq(0) & ~V.hurt_active & ~V.obj_controlled & V.s3k_dead.eq(0)
    dx = floor(V.player_x) - get('x')
    dy_src = floor(V.obj_player_dy) - (source_radius(c['chars']) - V.collision_radius)
    return [
        on('quicksand', _sand(c)),
        on('drop', [when(free & CURRENT.eq(0) & V.obj_standing.eq(0) & _src_box(c, 16, 16) & ~(V.vy > -8), [
            _grip(c), V.player_y.change(GRIP_OFFSET + V.collision_radius - 14),
            V.vx.set(0), V.grounded.set(0), V.rolling.set(1), V.player_pose.set('jump'),
            V.s3k_jumping.set(0), V.jump_cut_possible.set(0), *_clear_char(c),
        ])]),
        # loc_4101c & loc_4b13e check visibility only on the next controlled tick
        on('light', [when(free & _ready() & ~(dx < -16) & (dx < 16)
                          & ~(dy_src < 48) & (dy_src < 72), [
            _grip(c), _hang(c, 48), broadcast('sfx_switch'),
        ])]),
        on('handle', [when(free & _ready() & ~(dx < -16) & (dx < 16)
                           & ~(dy_src < 0) & (dy_src < 24), [
            _grip(c), V.spin_charge.set(0), _hang(c, 20), V.facing.set(get('flip', get('parent'))), broadcast('sfx_grab'),
        ])]),
        on('ramp', _ramp(c)),
        on('auto-spin', _auto_spin(c)),
    ]
