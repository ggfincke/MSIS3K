# zones/launch-base/objects/transport.py
# move each rider through launchers and waypoint tunnels

from engine.core.tables import read_table
from engine.core.blocks import L, V, broadcast, call, declare, floor, list_, procedure, scalar, when
from engine.player.assist import CARRY
from engine.player.characters import P2, characters_live
from engine.objects.rows import abs_, all_, get, put
from engine.player.physics import carried_tick, reset_air_moves
from zones.launch_base.objects import transport_effects
from zones.launch_base.objects.transport_effects import attach_stamps as attach_stamps, start_pipe_exhaust


NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {'sfx_roll': 'roll', 'sfx_tube_launcher': 'tube-launcher'}
LAUNCHER = 'player-launcher'
SPINNER = 'spin-launcher'
TUNNEL = 'automatic-tunnel'
PIPE_ROUTES = read_table('zones/launch-base/assets/tables/objects-transport.json', 'PIPE_ROUTES', tuple, 4)
# byte_28FF4 samples the ramp every two horizontal pixels.
RAMP = read_table('zones/launch-base/assets/tables/objects-transport.json', 'RAMP', tuple, 44)
RIDER_STATE = ('lbz_tunnel_point', 'lbz_leg_ticks', 'lbz_exit_ticks')
SPIN_DEPTH = V.lbz_spin_depth_from_top
SPIN_BOTTOM = V.lbz_spin_depth_from_bottom
SPIN_PENETRATION = V.lbz_spin_vertical_penetration


def _init_row(row, placement, _act, **_):
    if row['kind'] == LAUNCHER:
        row.update(width=32, range=10 if placement['subtype'] & 2 else 16)
    elif row['kind'] == SPINNER:
        row.update(width=32, top=16)
    elif row['kind'] == TUNNEL:
        row.update(range=STARTS[placement['subtype']])


def _pipe_child(row, placement, act, *, rows):
    subtype = placement.get('subtype')
    if act == 2 and placement['id'] == 27 and subtype in PIPE_ROUTES:
        y = row['y'] - 2
        parent = next(index for index in range(len(rows), 0, -1) if rows[index - 1] is row)
        rows.append({**row, 'kind': TUNNEL, 'source': -1, 'parent': parent, 'active': 1,
                     'x': row['origin_x'], 'y': y, 'origin_y': y, 'state': 0, 'timer': 0,
                     'frame': 0, 'range': STARTS[subtype], 'visible': 0, 'width': 16, 'top': 8})


def arm_pipe_tunnel(tunnel_row):
    """Start a route-bearing plug's delayed tunnel and continuous inlet exhaust together."""
    # Obj_AutomaticTunnelDelayed decrements 7 on the allocation frame and enters when it goes negative.
    return [put('timer', V.stage_ticks + 7, tunnel_row), *start_pipe_exhaust(get('parent', tunnel_row))]


def _in_range(value, low, high):
    return ~(value < low) & (value < high)


def _launcher_contact(count, deadline):
    direction = get('flip')
    dx = floor(V.player_x) - get('x')
    dy = floor(0 - V.player_y) + get('y')
    in_box = all_(V.grounded, _in_range(dx, -16, 16), _in_range(dy, -16, 16))
    # loc_26306 clears the contact count at the fifth arm update, even if the player walked away.
    return when(in_box, [
        when(~(V.stage_ticks < get(deadline)), [
            call('lbz_start_launcher_arm'), put(count, 0), put(deadline, V.stage_ticks + 5),
        ]),
        put(count, get(count) + 1),
        when(get(count).eq(4), [
            when(V.vx * direction < 16, [
                V.vx.set(get('range') * direction), V.ground_speed.set(V.vx), V.facing.set(direction),
                V.move_lock.set(15), V.s3k_push_side.set(0),
            ]),
            broadcast('sfx_spring'),
        ], else_=[when(V.vx * direction < 0, [
            V.vx.set(floor(V.vx * 128) / 256), V.ground_speed.set(floor(V.ground_speed * 128) / 256),
        ])]),
    ])


def _ramp_height(row):
    offset = floor(V.player_x) - get('x', row) + 43
    # loc_1DEF4 mirrors the sample before shifting to its half-pixel index.
    index = offset + (85 - 2 * offset) * (get('flip', row) < 0)
    return L.lbz_spin_ramp[floor(index / 2) + 1]


def _ready_at(row, c):
    first = get('vx', row)
    if characters_live(c['view']):
        return first + (get('vy', row) - first) * V.s3k_p2_pass
    return first


def _platform_top(c):
    if not c['live'](SPINNER):
        return []
    row = V.obj_platform_row
    dx = floor(V.player_x) - get('x', row)
    ready = ~(V.stage_ticks < _ready_at(row, c))
    return when(c['rowIs'](SPINNER, index=row), [
        when(ready & _in_range(dx, -32, 32), [V.obj_platform_top.set(get('y', row) + _ramp_height(row))],
             else_=[V.obj_platform_top.set(V.player_y - 65536)]),
    ])


def _release_spin(c, deadline, underneath):
    # sub_28E76 fires from underneath; sub_28F40 drops a standing player from the facing half.
    release = [
        call('s3k_cancel_air_moves'),
        when(V.s3k_p2_pass, [call('s3k_char_clear')]) if characters_live(c['view']) else [],
        V.player_x.set(get('x') + 16 * get('flip') + V.player_x % 1),
        V.vx.set(0), V.grounded.set(0),
        V.obj_standing.set(0), V.s3k_jumping.set(0), V.jump_cut_possible.set(0),
        V.rolling.set(int(underneath)), V.vy.set(10 if underneath else 0),
        V.ground_speed.set(8 if underneath else 0), V.player_pose.set('jump' if underneath else 'fall'),
        put(deadline, V.stage_ticks + (17 if underneath else 33)),
    ]
    if underneath:
        release.append(V.player_y.set(get('y') - ((0 - V.player_y) % 1)))
    return release


def _spin_side(dx):
    return [
        when(V.vx * dx < 0, [V.vx.set(0), V.ground_speed.set(0)]),
        V.player_x.set(get('x') + 43 * (2 * (dx > 0) - 1) + V.player_x % 1),
        when(V.grounded, [V.s3k_push_side.set(1 - 2 * (dx > 0))]),
    ]


def _spin_contact(c, deadline):
    row = V.obj_i
    dx = floor(V.player_x) - get('x')
    facing_x = dx * get('flip')
    stand = V.grounded & V.obj_standing.eq(row)
    radius = V.collision_radius
    half = radius + 16
    underside = SPIN_DEPTH > half
    side = ~((43 - abs_(dx)) > SPIN_PENETRATION) & (SPIN_PENETRATION > 4)
    overlap = all_(_in_range(dx, -43, 44), _in_range(SPIN_DEPTH, 0, 2 * half))
    bottom = when(_in_range(facing_x, -24, 24), _release_spin(c, deadline, True), else_=[
        when(~V.grounded | (V.vy > 0), [V.player_y.change(0 - SPIN_BOTTOM), V.vy.set(0)]),
    ])
    # each rider measures its own overlap before any contact response moves it
    return when(all_(~V.obj_controlled, ~(V.stage_ticks < get(deadline))), [
        when(stand, [when(_in_range(facing_x, 0, 32), _release_spin(c, deadline, False))], else_=[
            SPIN_DEPTH.set(floor(0 - V.player_y) + get('y') + _ramp_height(row) + radius + 3),
            when(overlap, [
                SPIN_BOTTOM.set(2 * half + 4 - SPIN_DEPTH),
                SPIN_PENETRATION.set(SPIN_DEPTH + (SPIN_BOTTOM - SPIN_DEPTH) * underside),
                when(side, _spin_side(dx), else_=[when(underside, [bottom])]),
            ]),
        ]),
    ])


def _point(column):
    return L['lbz_waypoint_' + column][V.lbz_tunnel_point]


def _snap():
    # move.w replaces the pixel word and preserves the native positive-down subpixel.
    return [
        V.player_x.set(_point('x') + V.player_x % 1),
        V.player_y.set(_point('y') - ((0 - V.player_y) % 1)),
    ]


def _load_leg():
    return [V.vx.set(_point('vx')), V.vy.set(_point('vy')), V.lbz_leg_ticks.set(_point('ticks'))]


def _enter_tunnel(c):
    dx = floor(V.player_x) - get('x')
    dy = floor(0 - V.player_y) + get('y')
    open_pipe = get('parent').eq(0) | ((get('timer') > 0) & ~(V.stage_ticks < get('timer')))
    entry = all_(~V.obj_controlled, ~V.obj_boss_controlled, V.obj_tunnel.eq(0),
                 _in_range(dx, -16, 16), _in_range(dy, -24, 16), open_pipe)
    # tunnel_tick keeps clear=False for tunnel roll, so entry cancels & re-arms air moves here
    return when(entry, [
        *reset_air_moves(),
        when(V.s3k_p2_pass, [call('s3k_char_clear')]) if characters_live(c['view']) else [],
        V.obj_tunnel.set(V.obj_i), V.obj_controlled.set(1), V.lbz_tunnel_point.set(get('range')),
        V.lbz_exit_ticks.set(0), V.ground_speed.set(8), V.grounded.set(0), V.obj_standing.set(0),
        V.s3k_push_side.set(0), V.s3k_jumping.set(0), V.jump_cut_possible.set(0), V.player_pose.set('roll'),
        *_snap(), *_load_leg(), broadcast('sfx_roll'),
        when(V.s3k_act.eq(2) & (V.obj_shield.eq(5) | V.obj_shield.eq(6)), [
            V.obj_shield.set(0), V.s3k_shield_ticks.set(0), V.s3k_shield_action.set(0),
        ]),
    ])


def _contacts(c, *, partner=False):
    on = c['onKind']
    count, deadline = ('state', 'vy') if partner else ('timer', 'vx')
    return [
        on(LAUNCHER, [_launcher_contact(count, deadline)]),
        on(SPINNER, [_spin_contact(c, deadline)]),
        on(TUNNEL, [_enter_tunnel(c)]),
    ]


def _reset_partner(c):
    if not characters_live(c['view']):
        return []
    return [when((P2.obj_tunnel > 0) | (P2.lbz_tunnel_point > 0), [
        P2.obj_tunnel.set(0), P2.obj_tunnel_previous.set(0), P2.obj_controlled.set(0),
        *(P2[key].set(0) for key in RIDER_STATE),
    ])]


def _after_window(c):
    blocks = [call('lbz_step_transport_effects')]
    if characters_live(c['view']):
        # a sidekick kill or despawn leaves the swap without clearing his tunnel cursor
        blocks.append(when(~(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)), _reset_partner(c)))
    return blocks


def reset_rider():
    """Include in the zone's machinery reset so the player swap discovers the tunnel cursor."""
    return [V.obj_tunnel.set(0), *(V[key].set(0) for key in RIDER_STATE)]


def riding():
    return (V.lbz_tunnel_point > 0) & (V.obj_tunnel > 0)


def _advance(exit_effect):
    return [
        V.lbz_leg_ticks.change(-1),
        when(V.lbz_leg_ticks < 1, [
            V.lbz_tunnel_point.change(1), *_snap(),
            when(_point('ticks') < 0, [
                V.lbz_exit_ticks.set(2), broadcast('sfx_tube_launcher'),
                call('lbz_start_tunnel_outlet'), *exit_effect,
            ], else_=_load_leg()),
        ]),
        V.player_x.change(V.vx), V.player_y.change(V.vy),
    ]


def tunnel_tick(exit_effect=()):
    """Use as the full controlled tick while the rider has a waypoint."""
    # Obj_AutoTunnelLastMove adds gravity on both final moves including the release frame.
    last_move = [
        V.lbz_exit_ticks.change(-1), V.vy.change(-56 / 256),
        V.player_x.change(V.vx), V.player_y.change(V.vy),
        when(V.lbz_exit_ticks.eq(0), [*reset_rider(), V.obj_controlled.set(0)]),
    ]
    # physics_update_water caps wet downward speed even under object control. Keep the path vector across its bookkeeping.
    motion = [
        V.lbz_saved_vx.set(V.vx), V.lbz_saved_vy.set(V.vy), call('physics_update_water'),
        V.vx.set(V.lbz_saved_vx), V.vy.set(V.lbz_saved_vy), V.player_pose.set('roll'),
        when(V.lbz_exit_ticks > 0, last_move, else_=_advance(exit_effect)),
    ]
    return carried_tick(motion, clear=False, water=False)


def sidekick_move(_c, default):
    """Use inside the existing player-two swap, ahead of its ordinary movement."""
    return [when(riding(), [
        V.obj_controlled.set(1), call('physics_sample_input'), call('s3k_cancel_air_moves'),
        call('s3k_controlled_tick'), call('s3k_char_carried_pose'),
    ], else_=default)]


def _declarations(_):
    return [
        *(scalar(key) for key in (*RIDER_STATE, 'lbz_saved_vx', 'lbz_saved_vy')),
        *(declare(name) for name in ('lbz_spin_depth_from_top', 'lbz_spin_depth_from_bottom',
                                     'lbz_spin_vertical_penetration')),
        *(list_('lbz_waypoint_' + key, values) for key, values in COLUMNS.items()),
        list_('lbz_spin_ramp', RAMP),
        *transport_effects.declarations(),
    ]


def _effect_procedures(c):
    return [
        *transport_effects.procedures(c),
        procedure('lbz_start_tunnel_outlet', [transport_effects.start_outlet(_point('x'), _point('y'))],
                  label='open tunnel outlet', comment='Start at the last waypoint before the rider moves past it.'),
    ]


def machinery(_c):
    """Supply the objects descriptor's machinery slot when tunnels are the sole carrier."""
    return {'declarations': [], 'procedures': [
        procedure('s3k_machinery_reset', [
            *reset_rider(), V.obj_controlled.set(0), V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0),
        ]),
        procedure('s3k_machinery_controlled', [
            V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_controlled.set(riding()),
        ]),
        procedure('s3k_controlled_tick', [
            when(riding(), [call('lbz_ride_tunnel')], else_=carried_tick([V.vx.set(0), V.vy.set(0)])),
        ]),
        procedure('lbz_ride_tunnel', tunnel_tick(), label='ride the tunnel',
                  comment='Snap to each bend. At the outlet, carry the final speed through two ticks of gravity.'),
    ]}


# AutoTunnel_Data points route 2 to AutoTunnel_01_02; the four pipe plugs use routes 12 through 15.
POINTS = read_table('zones/launch-base/assets/tables/objects-transport.json', 'POINTS', dict, 16)


# AutoTunnel_CalcSpeed uses signed division toward zero, keeping the whole 8.8 quotient for the minor axis.
def _leg(start, destination):
    dx = destination[0] - start[0]
    dy = destination[1] - start[1]
    duration = max(abs(dx), abs(dy)) * 16
    vx = (1 if dx >= 0 else -1) * ((abs(dx) << 16) // duration)
    vy = (1 if dy >= 0 else -1) * ((abs(dy) << 16) // duration)
    return vx / 256, -vy / 256, duration >> 8


# each direction gets its own list run so scratch only advances the waypoint index
def _directed_paths():
    starts = {}
    columns = {key: [] for key in ('x', 'y', 'vx', 'vy', 'ticks')}
    for subtype in read_table('zones/launch-base/assets/tables/objects-transport.json', 'DIRECTED_SUBTYPES', tuple, 18):
        points = POINTS[subtype & 31]
        if subtype & 128:
            points = points[::-1]
        starts[subtype] = len(columns['x']) + 1
        for index, (x, y) in enumerate(points):
            leg = _leg((x, y), points[index + 1]) if index + 1 < len(points) else (0, 0, -1)
            for column, value in zip(columns.values(), (x, -y, *leg), strict=True):
                column.append(value)
    return starts, columns


STARTS, COLUMNS = _directed_paths()


family = {
    'kinds': {21: LAUNCHER, 30: SPINNER, 36: TUNNEL},
    'invisible': [TUNNEL], 'platformKinds': [SPINNER],
    'initRow': _init_row, 'childRows': _pipe_child, 'declarationsAfterSprings': _declarations,
    'machineryContact': _contacts, 'machineryContactP2': lambda c: _contacts(c, partner=True),
    'platformContactHead': _platform_top,
    'afterWindow': _after_window,
    'resetTail': lambda c: [*transport_effects.reset(c), *_reset_partner(c)],
    'respawnTail': _reset_partner,
    'proceduresAfterEffects': _effect_procedures,
}
