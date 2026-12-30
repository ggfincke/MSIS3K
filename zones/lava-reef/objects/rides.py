# zones/lava-reef/objects/rides.py
# use each player's carrier record to follow the tunnels, corkscrew, curved wall and spinning cylinders

from engine.core.blocks import L, V, abs_, broadcast, call, floor, list_, named, procedure, when
from engine.core.tables import read_table
from engine.objects.rows import get, put
from engine.player.characters import characters_live
from engine.player.physics import carried_tick, clear_actions
from zones.lava_reef.objects import hazards, machinery as lrz_machinery

AT, STEP = V.obj_tunnel, V.obj_tunnel_fan
# riding is 1 on a cylinder and 2 until contacts end on the tick a jump leaves it
SINCE, RIDING = V.lrz_cylinder_since, V.lrz_cylinder_riding
CYLINDER, LAYER = V.lrz_cylinder_row, V.lrz_cylinder_layer
X, Y = V.player_x, V.player_y
SPEED = V.ground_speed
# sub_44338 keeps a record for each player at $30(a0) and $31(a0). the cylinder row holds when each wait began
# and its length, so it runs on while the player rides something else
WAITS = (('state', 'timer'), ('vx', 'vy'))


def tables(paths):
    return [list_('lrz_path_' + key, values) for key, values in paths.items()]


def _turbine_tables(c):
    if not c['live']('turbine'):
        return []
    # byte_44572 (32 vertical offsets) and byte_443B4 (16 jump launch angle bases)
    offsets = read_table('zones/lava-reef/assets/tables/objects-rides.json', 'TURBINE_Y', list, 32)
    launches = read_table('zones/lava-reef/assets/tables/objects-rides.json', 'TURBINE_LAUNCH', list, 16)
    return [list_('lrz_turbine_y', offsets), list_('lrz_turbine_launch', launches)]


def _enter(*, rolling=True, snap=False):
    blocks = [
        V.obj_phase.set(SPEED), *clear_actions(), SPEED.set(V.obj_phase),
        V.obj_controlled.set(1), V.s3k_ground_attached.set(0),
        V.s3k_jumping.set(0), V.s3k_push_side.set(0), V.surface_angle.set(0),
        V.rolling.set(1 if rolling else 0), V.vx.set(0), V.vy.set(0),
        V.obj_tunnel_vx.set(get('x')), V.obj_tunnel_vy.set(get('y')),
        RIDING.set(0), V.obj_tunnel_ticks.set(0), V.obj_tunnel_entries.change(1),
    ]
    if snap:
        blocks.extend([X.set(get('x')), Y.set(get('y'))])
    return blocks


def _waiting(chars):
    def wait(began, length):
        return (V.stage_ticks - get(began) < get(length)) & ~(get(began) < SINCE)

    first, second = (wait(*columns) for columns in WAITS)
    return (V.s3k_p2_pass.eq(0) & first) | (V.s3k_p2_pass.eq(1) & second) if chars else first


def _start_wait(ticks, chars):
    # loc_44434 still skips the player on the tick its count reaches zero
    first, second = ([put(began, V.stage_ticks, STEP), put(length, ticks + 1, STEP)] for began, length in WAITS)
    return when(V.s3k_p2_pass, second, else_=first) if chars else first


def _turbine_step():
    phase = V.obj_tunnel_ticks
    return [
        V.player_pose.set('run'), X.set(V.obj_tunnel_vx),
        Y.set(V.obj_tunnel_vy - L.lrz_turbine_y[floor(phase / 8) % 32 + 1]),
        V.s3k_player_priority.set(1 * (phase < 128)),
        phase.set((phase + 4) % 256),
    ]


def _cylinder_bands(row):
    # loc_44448 compares the two downward y words before advancing to the next drum
    dy = floor(0 - Y) - floor(0 - get('y', row))
    top_band = ~(dy < -80) & (dy < -56)
    mid_band = ~(dy < -16) & (dy < 8) & V.s3k_player_priority.eq(1)
    bot_band = ~(dy < 48) & (dy < 72)
    return top_band, mid_band, bot_band


def _grab_cylinder():
    # loc_4448E rejects a hurt player before loc_444B6 takes control and draws the first frame
    top_band, mid_band, bot_band = _cylinder_bands(CYLINDER)
    return [
        when(~V.hurt_active & V.s3k_dead.eq(0) & AT.eq(0) & V.obj_controlled.eq(0) & (top_band | mid_band | bot_band), [
            V.obj_i.set(CYLINDER), V.obj_ax.set(112 * top_band + 48 * mid_band + 240 * bot_band),
            *_enter(rolling=False), AT.set(-3), STEP.set(CYLINDER), RIDING.set(1), SPEED.set(0),
            V.obj_tunnel_ticks.set((V.obj_ax + (lrz_machinery.FRAME % 8 - 4) * 4) % 256),
            *_turbine_step(),
        ]),
    ]


def contact(c):
    on = c['onKind']
    dx, dy = V.obj_player_dx, V.obj_player_dy
    in_x = (dx > -16) & ~(dx > 16)
    forward = get('subtype') < 128
    open_ = AT.eq(0) & V.obj_controlled.eq(0) & ~V.hurt_active & V.s3k_dead.eq(0)
    ride_dir = (get('flip').eq(1) & ~(SPEED < 0)) | (get('flip').eq(-1) & (SPEED < 0))
    ready = ~_waiting(c['chars'])
    top, middle, bottom = _cylinder_bands(V.obj_i)
    return [
        on('tunnel', [when(open_ & in_x & ~(dy < -24) & (dy < 16), [
            *_enter(snap=True), STEP.set(2 * forward - 1), AT.set(get('range')), SPEED.set(8), broadcast('sfx_roll'),
        ])]),
        on('corkscrew', [when(open_ & in_x & ~(dy < -16) & ~(dy > 16) & V.grounded & ~(SPEED < 0), [
            *_enter(rolling=False), AT.set(-1), STEP.set(1), V.facing.set(1), when(SPEED < 6, [SPEED.set(6)]),
        ])]),
        on('ride', [when(open_ & in_x & ~(dy < -16) & (dy < 16) & V.grounded & ride_dir, [
            *_enter(rolling=False), AT.set(-2), STEP.set(get('flip')), V.facing.set(get('flip')),
            SPEED.set(abs_(SPEED)), when(SPEED < 4, [SPEED.set(4)]),
        ])]),
        on('turbine', [when(open_ & get('subtype').eq(0) & in_x & ready & CYLINDER.eq(0) & (top | middle | bottom), [
            CYLINDER.set(V.obj_i),
        ])] if c['live']('turbine') else []),
    ]


def _release(*, grounded=0, keep_priority=False):
    blocks = [
        AT.set(0), V.obj_controlled.set(0),
        V.grounded.set(grounded), V.surface_angle.set(0), V.s3k_ground_attached.set(0),
    ]
    if not keep_priority:
        blocks.append(V.s3k_player_priority.set(0))
    return blocks


def _tunnel():
    dest = AT + STEP
    remaining = V.obj_tunnel_ticks
    # loc_29768 moves once beyond the outlet, then Obj_AutoTunnelLastMove adds gravity on both final ticks
    move = [X.change(V.vx), Y.change(V.vy)]
    return [
        when(remaining > 0, [
            remaining.change(-1), V.vy.change(-56 / 256), *move,
            when(remaining.eq(0), _release(keep_priority=True)),
        ], else_=[
            V.vx.set(L.lrz_path_x[dest] - X), V.vy.set(L.lrz_path_y[dest] - Y),
            *move, AT.change(STEP),
            when(L.lrz_path_end[AT].eq(1), [
                # all five routes have horizontal outlets. the rounded path can end with a 17 or 18 px step
                V.facing.set(1 - 2 * (V.vx < 0)), V.vx.set(16 * V.facing), SPEED.set(V.vx),
                remaining.set(2), *move,
            ]),
        ]),
    ]


def _corkscrew():
    # loc_423D0 adds ground_vel and checks floor(phase) >= $700 before accelerating speed
    phase = V.obj_tunnel_ticks
    half_angle = floor(phase / 2)
    step = floor(phase / 4)
    offset = L.lrz_path_curve[step % 128 + 1 + 128 * ~(phase < 0x600)]
    return [
        phase.change(SPEED),
        when(~(phase < 0x700), [
            V.s3k_collision_plane.set(1), SPEED.set(0 - SPEED), V.vx.set(SPEED), V.vy.set(0),
            V.facing.set(-1), V.player_pose.set('run'), *_release(grounded=1),
        ], else_=[
            when(SPEED < 16, [SPEED.change(1 / 16)]),
            V.vx.set(V.obj_tunnel_vx + floor(72 * lrz_machinery.sine(half_angle) / 256) - X),
            V.vy.set(V.obj_tunnel_vy - floor(step / 128) * 128 - offset - Y),
            X.change(V.vx), Y.change(V.vy),
            V.s3k_player_priority.set(1 * ((half_angle + 64) % 256 < 128)),
        ]),
    ]


def _wall_ride():
    # loc_426F8 checks floor(phase) >= $100 before moving or accelerating; unflipped exits grounded
    phase = V.obj_tunnel_ticks
    angle = floor(phase / 2)
    drop = floor((256 - lrz_machinery.sine(angle + 64)) / 2)
    return [
        phase.change(SPEED / 2),
        when(~(phase < 0x100), [
            V.vx.set(0 - STEP * SPEED), SPEED.set(V.vx), V.vy.set(0), V.facing.set(0 - STEP),
            V.player_pose.set('run'), *_release(grounded=1 * STEP.eq(1), keep_priority=True),
        ], else_=[
            when(SPEED < 16, [SPEED.change(1 / 16)]),
            V.vx.set(V.obj_tunnel_vx + STEP * floor(160 * lrz_machinery.sine(angle) / 256) - X),
            V.vy.set(V.obj_tunnel_vy - floor(drop * (322 + 35 * STEP.eq(1)) / 256) - Y),
            X.change(V.vx), Y.change(V.vy),
        ]),
    ]


def _turbine(chars):
    # sub_44338 orbits the drum until jump launches at 12*sin(byte_443B4[phase>>4] | phase&15)
    phase = V.obj_tunnel_ticks
    return [
        LAYER.set(V.s3k_player_priority),
        when(V.edge_z, [
            V.obj_phase.set(L.lrz_turbine_launch[floor(phase / 16) + 1] + (phase % 16)),
            V.vy.set(12 * lrz_machinery.sine(V.obj_phase) / 256),
            when(V.vy > 0, [V.s3k_player_priority.set(1)]),
            V.rolling.set(0), V.s3k_jumping.set(0), V.spin_charge.set(0), V.air_action_used.set(0),
            V.player_pose.set('fall'),
            *_release(keep_priority=True), _start_wait(20, chars), RIDING.set(2),
        ], else_=_turbine_step()),
    ]


def _machinery_tick(c):
    curved = when(AT.eq(-1), _corkscrew(), else_=[
        when(AT.eq(-2), _wall_ride(), else_=_turbine(c['chars'])) if c['live']('turbine') else _wall_ride(),
    ])
    ride = when(AT > 0, _tunnel(), else_=[curved])
    return carried_tick([when(AT > -3, [V.player_pose.set('roll')]), ride], clear=False)


def machinery(c):
    drums = c['live']('turbine')
    reset = [
        AT.set(0), STEP.set(0), SINCE.set(V.stage_ticks), RIDING.set(0),
        LAYER.set(0) if drums else [],
        V.obj_controlled.set(0), V.obj_tunnel_previous.set(0),
        V.obj_tunnel_ticks.set(0), V.obj_tunnel_vx.set(0), V.obj_tunnel_vy.set(0),
    ]
    dropped = when(~AT.eq(0), [V.s3k_player_priority.set(0)])
    select = [
        when(V.hurt_active | (V.s3k_dead > 0), [
            # a hit from outside the contact pass reaches the cylinder here on its next tick
            when(RIDING.eq(1), [call('lrz_cylinder_hit')], else_=[dropped]) if drums else dropped,
            AT.set(0),
        ]),
        when(AT.eq(0), [STEP.set(0), RIDING.set(0)]),
        # Sonic_Control tests object_control & $A0 before Obj_AutoTunnelLastMove clears it
        V.obj_tunnel_previous.set(1 * (AT > 0)),
        V.obj_controlled.set(1 * ~AT.eq(0)),
    ]
    return {
        'declarations': [
            named('lrz_cylinder_since'), named('lrz_cylinder_riding'),
            *([named('lrz_cylinder_row'), named('lrz_cylinder_layer')] if drums else []),
            *_turbine_tables(c), *lrz_machinery.tables(c),
        ],
        'procedures': [
            procedure('s3k_machinery_reset', reset),
            procedure('s3k_machinery_controlled', select,
                      comment='Track whether this tick began in an automatic tunnel so release still skips '
                              'contacts, and let a hit take the player off a spinning cylinder.'),
            procedure('s3k_controlled_tick', _machinery_tick(c),
                      comment='Each player keeps an independent carrier cursor: positive indices step automatic '
                              'tunnels, -1 is the corkscrew, -2 the curved wall and -3 a spinning cylinder. '
                              'On a cylinder the direction field holds its row.'),
            *([procedure('lrz_cylinder_hit', [_start_wait(30, c['chars']), RIDING.set(0)],
                         label='knock the player off the cylinder',
                         comment='A hit keeps the layer from before this turn or jump and closes this cylinder '
                                 'to this player for 30 ticks.'),
               procedure('lrz_cylinder_grab', _grab_cylinder(), label='catch a cylinder rider',
                         comment='Wait for all contacts before taking a new rider. A hit blocks the grab without '
                                 'starting a wait.')] if drums else []),
            *([procedure('lrz_tunnel_gas', hazards.after_contacts(c), label='wear gas inside a tunnel',
                         comment='A tunnel rider touches nothing new, but gas already on them keeps draining '
                                 'rings.')] if c['live']('tunnel') else []),
        ],
    }


def sidekick(c, normal):
    # clear any stale carrier before the first pass after a fly-in or kill return
    was_passing = V.s3k_sidekick_was.eq(1) | V.s3k_sidekick_was.eq(4)
    return [
        when(~was_passing, [call('s3k_machinery_reset')]),
        call('s3k_machinery_controlled'),
        when(V.obj_controlled, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'), call('s3k_controlled_tick'),
            call('s3k_char_carried_pose'),
        ], else_=normal),
    ]


def contacts(c, normal, *, sidekick=False):
    partner = 's3k_p1_' if sidekick else 's3k_p2_'
    touches = [
        normal,
        lrz_machinery.release_partner(V[partner + 'obj_standing'], V[partner + 'grounded'])
        if characters_live(c['view']) else [],
    ]
    # only act 2 has tunnels and cylinders
    if not c['has'](2):
        return touches
    # only Obj_AutomaticTunnel sets object_control $81 to skip TouchResponse; curved and cylinder rides stay live
    return [when(V.obj_tunnel_previous.eq(0), [
        CYLINDER.set(0),
        *touches,
        # sub_44338 tests damage before jumping or turning. loc_4436E leaves art_tile alone
        when((RIDING > 0) & AT.eq(0), [
            when(V.hurt_active, [V.s3k_player_priority.set(LAYER), call('lrz_cylinder_hit')]),
            RIDING.set(0),
        ]),
        when(CYLINDER > 0, [call('lrz_cylinder_grab')]),
    ], else_=[call('lrz_tunnel_gas')])]
