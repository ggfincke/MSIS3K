# zones/hydrocity/objects/machinery.py
# carry sonic through the original acts' gated water tunnels & twisting loops, the opening's wind flow and the belt hold

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, call, floor, held, list_, math, or_, procedure, repeat, scalar, when
from engine.objects.rows import any_, by_act, get, put
from engine.objects.runtime import define_block, number_param
from engine.player.physics import carried_tick

# source: reference/s3k/skdisasm/s3.asm, HCZ1_WaterTunLocs
# each tunnel: [left, top, right, bottom, x velocity, y velocity, axis, fan gate]
TUNNELS = read_table('zones/hydrocity/assets/tables/objects-machinery.json', 'TUNNELS', list, 15)
# source: HCZ2_WaterTunLocs; both currents run only while act 2's single large fan is deployed
ACT2_TUNNELS = read_table('zones/hydrocity/assets/tables/objects-machinery.json', 'ACT2_TUNNELS', list, 2)
# source: word_3863A (centre x, top y, track profile) & the four act 2 loop profiles (byte_38604..byte_38626);
# each profile holds passive 96 px ($60) section slice counts, expanded here into stage indices (0 exits)
TWIST_LOOPS = read_table('zones/hydrocity/assets/tables/objects-machinery.json', 'TWIST_LOOPS', list, 8)
TWIST_SLICE = 0x60
_TWIST_PROFILE_KEYS = {'upper_helix', 'upper_slope', 'lower_helix', 'exit_slope'}


# each segment sets x = centre + base + offset(p - p0) and y = top + p: a helix swings -40*sin of a 256-unit angle
# (p-p0)*rate/256, a slope runs (p-p0)*$AA/256 px across; the helix entry segment clamps p-p0 at 0
# stages 2 to $E are loc_3885A, loc_388B4, loc_388EC, loc_3891C, loc_3895C, loc_3898C & loc_389BC
def _helix_segment(p0, *, base=0, rate=0xaa):
    return {'p0': p0, 'base': base, 'helix': 1, 'rate': rate}


def _slope_segment(p0):
    return {'p0': p0, 'base': 0, 'helix': 0, 'rate': 0xaa}


TWIST_ROUTINES = {
    2: _helix_segment(0x16, rate=0xdd),
    4: _helix_segment(0),
    6: _slope_segment(0xc0),
    8: _helix_segment(0x180, base=0x100),
    0xa: _slope_segment(0x240),
    0xc: _slope_segment(0x240),
    0xe: _slope_segment(0x540),
}


# assemble one twisting-loop stage list from validated passive 96 px section counts, keeping stage & exit markers here
def _twist_track(profile):
    if type(profile) is not dict or set(profile) != _TWIST_PROFILE_KEYS:
        raise ValueError('Unexpected twisting-loop profile fields')
    upper_helix = profile['upper_helix']
    upper_slope = profile['upper_slope']
    lower_helix = profile['lower_helix']
    exit_slope = profile['exit_slope']
    counts = (upper_helix, upper_slope, lower_helix, exit_slope)
    if not all(type(n) is int and 0 <= n <= 32 for n in counts) or upper_helix < 1 or exit_slope < 1:
        raise ValueError('Unexpected twisting-loop section lengths')
    if upper_slope == 0 and lower_helix == 0:
        if (1 + upper_helix) * TWIST_SLICE != TWIST_ROUTINES[0xc]['p0']:
            raise ValueError('Unexpected single-helix twisting-loop layout')
        return [2, *[4] * upper_helix, *[0xc] * exit_slope, 0]
    if (upper_slope < 1 or lower_helix < 1
            or (1 + upper_helix) * TWIST_SLICE != TWIST_ROUTINES[6]['p0']
            or upper_slope * TWIST_SLICE != TWIST_ROUTINES[8]['p0']):
        raise ValueError('Unexpected double-helix twisting-loop layout')
    exit_p0 = (1 + upper_helix + upper_slope + lower_helix) * TWIST_SLICE - TWIST_ROUTINES[8]['p0']
    exit_stage = next((stage for stage in (0xa, 0xe) if TWIST_ROUTINES[stage]['p0'] == exit_p0), None)
    if exit_stage is None:
        raise ValueError('Unexpected double-helix twisting-loop exit')
    return [2, *[4] * upper_helix, *[6] * upper_slope, *[8] * lower_helix, *[exit_stage] * exit_slope, 0]


TWIST_SCRIPTS = [
    _twist_track(profile)
    for profile in read_table('zones/hydrocity/assets/tables/objects-machinery.json', 'TWIST_PROFILES', list, 4)
]
# each script's first item in the flattened scripts
TWIST_SCRIPT_START = [sum(len(script) for script in TWIST_SCRIPTS[:i]) for i in range(len(TWIST_SCRIPTS))]
# SineTable at angle $28 (the ride) & $70 (the top exit), in 256ths
TWIST_SIN, TWIST_COS, TOP_EXIT_SIN, TOP_EXIT_COS = read_table('zones/hydrocity/assets/tables/objects-machinery.json', 'TWIST_SINE_COSINE', tuple, 4)
# levels integrate the stored velocity in MoveSprite, then HCZ_WaterTunnels adds it again
FLOW_SCALE = 2 / 256
# sub_38806's acceleration toward the loop's top speed: (sin * $50) >> 8 a tick
TWIST_ACCEL = (TWIST_SIN * 0x50) >> 8


# the js's own all: a left fold of its terms w/ and (engine/objects/rows.py all_ folds a balanced tree instead)
def _all(*terms):
    folded = terms[0]
    for term in terms[1:]:
        folded = folded & term
    return folded


def _squared(n):
    return n * n


def _twist_item(name, index):
    return L['hcz2_twist_' + name][index]


def _twist_list(name, items):
    return list_('hcz2_twist_' + name, items)


# one row's number in an act's row range, the first row the test admits (0 when none does)
def _find(rows, act_range, test):
    start = act_range['start']
    for offset, row in enumerate(rows[start - 1:start - 1 + act_range['count']]):
        if test(row):
            return start + offset
    return 0


def _kind_at(kind, x):
    return lambda row: row['kind'] == kind and row['origin_x'] == x


# sub_38806: x/y speed from the carried ground speed at angle $28, which gains (sin*$50)>>8 a tick toward $1800 (24)
# or a quarter of it against a climb; the next stage is the script byte for each $60 px of progress
def _twist_step():
    stage = _twist_item('stages', _twist_item('start', V.hcz_twist_entry) + V.hcz_twist_stage + 1)
    return [
        V.vx.set(V.hcz_twist_speed * (TWIST_COS / 256)), V.vy.set(V.hcz_twist_speed * (-TWIST_SIN / 256)),
        when(V.hcz_twist_speed < 0, [V.hcz_twist_speed.change((TWIST_ACCEL >> 2) / 256)], else_=[
            when(V.hcz_twist_speed < 0x1800 / 256, [V.hcz_twist_speed.change(TWIST_ACCEL / 256)]),
        ]),
        V.hcz_twist_stage.set(floor(V.hcz_twist_progress / 0x60)), when(V.hcz_twist_stage < 0, [V.hcz_twist_stage.set(0)]),
        V.hcz_twist_stage.set(stage),
    ]


# loc_38700: a top mouth (subtype bit 7 clear) takes a centre within 8 px & 0..47 px below, moving its way (X-flipped:
# moving left, speed turned to the descent); loc_38796: a bottom mouth takes one within 16 px & up to 16 px above,
# moving left. both test ground_vel, kept in the air by s3, so a sonic let go at the top isn't taken back down
def _twist_capture(chars=False):
    same_life = (V.s3k_p2_pass | V.deaths.eq(V.deaths_before)) if chars else V.deaths.eq(V.deaths_before)
    free = _all(V.hcz_twist.eq(0), V.obj_controlled.eq(0), ~V.hurt_active, same_life)
    at_top_mouth = _all(~(V.obj_ax < -8), V.obj_ax < 8, ~(V.obj_ay < 0), V.obj_ay < 0x30)
    at_bottom_mouth = _all(~(V.obj_ax < -16), V.obj_ax < 16, ~(V.obj_ay < -16), V.obj_ay < 0, V.hcz_twist_speed < 0)
    top_mouth = when(get('flip', V.obj_i).eq(1), [V.obj_phase.set(~(V.hcz_twist_speed < 0))], else_=[
        when((V.hcz_twist_speed < 0) & (V.vx < 0), [V.obj_phase.set(1), V.hcz_twist_speed.set(0 - V.hcz_twist_speed)]),
    ])
    return procedure('hcz_twist_capture', [
        V.obj_phase.set(0), when(free, [
            V.hcz_twist_speed.set(V.ground_speed),
            V.obj_ax.set(V.player_x - get('x', V.obj_i)), V.obj_ay.set(get('y', V.obj_i) - V.player_y),
            when(get('subtype', V.obj_i) < 128, [when(at_top_mouth, [top_mouth])], else_=[V.obj_phase.set(at_bottom_mouth)]),
        ]),
        # progress is sonic's depth below the loop's top y; the capture tick already runs sub_38806 & the stage lookup
        when(V.obj_phase, [
            when(V.s3k_p2_pass, [call('s3k_char_clear')]) if chars else [],
            V.hcz_twist.set(V.obj_i), V.hcz_twist_entry.set(get('subtype', V.obj_i) % 128 + 1),
            V.hcz_twist_progress.set(0 - V.player_y - _twist_item('top', V.hcz_twist_entry)),
            V.obj_controlled.set(1), V.rolling.set(1), V.player_pose.set('roll'), *_twist_step(),
        ]),
    ])


def _routine(name):
    return _twist_item(name, V.hcz_twist_stage / 2)


def _facing_vx():
    return V.facing.set(1 - 2 * (V.vx < 0))


# the twisting-loop ride: climbing back out of the top mouth lets go, else the stage's routine places sonic
def _twist_ride():
    leave_top = _all(V.hcz_twist_stage.eq(2), floor(V.hcz_twist_progress) < 0x16, V.hcz_twist_speed < 0)
    # the routine's offset across: a helix swing or a slope run
    helix_angle = floor(V.obj_ax * _routine('rate') / 256) * (360 / 256)
    offset = when(_routine('helix'), [
        when(V.obj_ax < 0, [V.obj_ax.set(0)]), V.obj_ax.set(floor(-40 * math('sin', helix_angle))),
    ], else_=[V.obj_ax.set(floor(V.obj_ax * _routine('rate') / 256))])
    return [
        when(leave_top, [
            # loc_3885A: climbing back out of the top mouth lets go at angle $70
            V.hcz_twist.set(0), V.ground_speed.set(V.hcz_twist_speed),
            V.vx.set(V.hcz_twist_speed * (TOP_EXIT_COS / 256)), V.vy.set(V.hcz_twist_speed * (-TOP_EXIT_SIN / 256)),
            V.rolling.set(1), V.player_pose.set('jump'), _facing_vx(),
        ], else_=[
            V.obj_ax.set(floor(V.hcz_twist_progress) - _routine('p0')),
            offset,
            V.player_x.set(_twist_item('centre', V.hcz_twist_entry) + _routine('base') + V.obj_ax),
            V.player_y.set(0 - (_twist_item('top', V.hcz_twist_entry) + floor(V.hcz_twist_progress))),
            # last tick's y speed carries the progress; vy is y-up
            V.hcz_twist_progress.change(0 - V.vy), *_twist_step(), V.rolling.set(1), V.player_pose.set('roll'),
            # script byte 0 is the bottom of the $28 slope: object_control clears and sonic rolls on w/ the carried speed
            when(V.hcz_twist_stage.eq(0), [
                V.hcz_twist.set(0), V.grounded.set(1), V.surface_angle.set(-0x28 * 360 / 256),
                V.ground_speed.set(V.hcz_twist_speed), _facing_vx(),
            ]),
        ]),
        call('s3k_path_tick'),
    ]


# a water tunnel's carried tick: the table velocity, the axis input, then substeps of at most 4 px
def _tunnel_ride():
    return when(V.obj_tunnel > 0, [
        V.vx.set(V.obj_tunnel_vx), V.vy.set(V.obj_tunnel_vy),
        when(V.hcz_tunnel_axis, [V.vx.change(V.input_axis)], else_=[
            when(held('up'), [V.vy.change(1)]), when(held('down'), [V.vy.change(-1)]),
        ]),
        when(~V.vx.eq(0), [_facing_vx()]),
        V.hcz_tunnel_steps.set(math('ceiling', math('sqrt', _squared(V.vx) + _squared(V.vy)) / 4)),
        when(V.hcz_tunnel_steps < 1, [V.hcz_tunnel_steps.set(1)]),
        repeat(V.hcz_tunnel_steps, [
            V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
            V.player_x.change(V.vx / V.hcz_tunnel_steps), V.player_y.change(V.vy / V.hcz_tunnel_steps),
            call('s3k_path_tick'), call('s3k_body_contacts'), call('s3k_directional_sweep'), call('physics_update_water'),
            V.grounded.set(0),
        ]), V.obj_tunnel_ticks.change(1),
    ], else_=[V.vx.set(0), V.vy.set(0)])


# one water tunnel's capture: each tunnel number is unique across acts (first numbers an act's first one); a gated tunnel
# flows while its fan (fans by gate) is deployed, the opening's while its wind flows; the first act 2 tunnel is the fan
# entry, like act 1's tunnels 3 & 11 (entries)
def _tunnel_entry(left, top, right, bottom, tunnel, fan, vx, vy, axis, snap):
    flowing = (fan.eq(0) & V.hcz_intro_flow) | ((fan > 0) & get('state', fan).eq(2))
    free = _all(V.obj_controlled.eq(0), V.obj_tunnel.eq(0), ~V.hurt_active, V.obj_bar.eq(0), V.obj_grab.eq(0), flowing)
    inside = _all(free, ~(V.player_x < left), V.player_x < right, ~(V.player_y > top), V.player_y > bottom)
    return [when(inside, [
        V.obj_tunnel.set(tunnel), V.obj_tunnel_fan.set(fan), V.obj_tunnel_vx.set(vx),
        V.obj_tunnel_vy.set(vy), V.hcz_tunnel_axis.set(axis),
        when(V.obj_tunnel_previous.eq(0) & snap.eq(1), [V.player_y.set((top + bottom) / 2)]),
    ])]


def _tunnel(bounds, i, *, fans, entries, first, shared=None):
    left, top, right, bottom, x_velocity, y_velocity, axis, gate = bounds
    fan = fans[gate - 1] if gate else 0
    if shared:
        return shared.call(left, -top, right, -bottom, first + i, fan, x_velocity * FLOW_SCALE,
                           -float(y_velocity) * FLOW_SCALE, axis, int(i in entries))
    flowing = get('state', fan).eq(2) if gate else V.hcz_intro_flow
    free = _all(V.obj_controlled.eq(0), V.obj_tunnel.eq(0), ~V.hurt_active, V.obj_bar.eq(0), V.obj_grab.eq(0), flowing)
    inside = _all(free, ~(V.player_x < left), V.player_x < right, ~(V.player_y > -top), V.player_y > -bottom)
    return when(inside, [
        V.obj_tunnel.set(first + i), V.obj_tunnel_fan.set(fan), V.obj_tunnel_vx.set(x_velocity * FLOW_SCALE),
        # * -float keeps js's -0 for a still y velocity
        V.obj_tunnel_vy.set(-float(y_velocity) * FLOW_SCALE), V.hcz_tunnel_axis.set(axis),
        # the smaller adapted body enters at rotor height instead of skimming the floor
        [when(V.obj_tunnel_previous.eq(0), [V.player_y.set(-(top + bottom) / 2)])] if i in entries else [],
    ])


# fan, button & bar lookups search only their own act's row range; ranges holds only the acts this build holds
def create_hydro_ducts(rows, ranges, acts, *, site=False, chars=False):
    def has(act):
        return act in acts

    duct_x = read_table('zones/hydrocity/assets/tables/objects-machinery.json', 'DUCT_X', dict, 4)
    fan_rows = [_find(rows, ranges['act1'], _kind_at('large-fan', x)) for x in duct_x['fans1']] if has(1) else []
    act2_fan_rows = [_find(rows, ranges['act2'], _kind_at('large-fan', x)) for x in duct_x['fans2']] if has(2) else []
    if 0 in [*fan_rows, *act2_fan_rows]:
        raise ValueError('Original Hydrocity fan gates are missing')
    intro_button = _find(rows, ranges['act1'], _kind_at('button', duct_x['button'])) if has(1) else 0
    intro_bars = [_find(rows, ranges['act1'], _kind_at('bar', x)) for x in duct_x['bars']] if has(1) else []
    if has(1) and (not intro_button or 0 in intro_bars):
        raise ValueError('Original Hydrocity opening wind controls are missing')

    # the engine declares the carrier vocabulary (engine/objects/kinds.py CARRIER_STATE) right before these
    twist_state = ['hcz_twist_entry', 'hcz_twist_stage', 'hcz_twist_progress', 'hcz_twist_speed'] if has(2) else []
    declarations = [scalar(id) for id in ['hcz_twist', *twist_state, 'hcz_intro_flow', 'hcz_tunnel_axis',
                                          'hcz_tunnel_steps']]
    # routine k reads entry k/2 of the routine lists
    if has(2):
        routine_ids = sorted(TWIST_ROUTINES)
        declarations += [
            _twist_list('centre', [x for x, _, _ in TWIST_LOOPS]), _twist_list('top', [y for _, y, _ in TWIST_LOOPS]),
            _twist_list('start', [TWIST_SCRIPT_START[script] for _, _, script in TWIST_LOOPS]),
            _twist_list('stages', [stage for script in TWIST_SCRIPTS for stage in script]),
            *(_twist_list(key, [TWIST_ROUTINES[k][key] for k in routine_ids]) for key in ['p0', 'base', 'helix', 'rate']),
        ]

    def reset_row(row, n):
        fan = [put('state', 0, n), put('timer', 0, n), put('y', row['origin_y'], n), put('visible', 0, n),
               put('frame', 0, n)] if row['kind'] == 'large-fan' else []
        wall = [put('state', 0, n), put('active', 1, n), put('x', row['home_x'], n), put('y', row['home_y'], n)] \
            if row['kind'] == 'water-wall' and row.get('subtype') == 1 else []
        return [*fan, *wall]

    # * in characters builds, zeroing the per-player hold & fan scalars here places them in the swapped record
    p2_record_resets = [
        *(V[id].set(0) for id in twist_state),
        V.obj_conveyor.set(0), V.obj_column.set(0), V.obj_bar_facing.set(1), V.obj_bar_y.set(0),
        V.obj_fan.set(0), V.obj_fan_previous.set(0), V.obj_fan_family.set(0), V.obj_fan_family_previous.set(0),
    ] if chars else []
    reset = [
        V.hcz_twist.set(0), V.obj_controlled.set(0), V.hcz_intro_flow.set(0), V.obj_tunnel.set(0),
        V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0), V.obj_geyser.set(0),
        *p2_record_resets,
        by_act(rows, ranges, reset_row),
    ]

    # trigger zero: the rush button or either broken opening bar clears the source wind gate, block and rush
    def intro_open():
        return get('frame', intro_button).eq(1) | or_(*(get('active', row).eq(0) for row in intro_bars))

    # geysers, bars, hand holds, an unhurt spinning-column twist, a twisting-loop ride and the act 2 exit's geyser carry
    # (zones/hydrocity/bosses/screw_mobile.py _exit_motion step 3) own movement, so physics_tick cannot run under them
    # a hit drops the loop ride so the hurt arc owns sonic
    held_by_object = ((V.obj_geyser > 0) | (V.obj_bar > 0)) | ((V.obj_grab > 0) | (V.hcz_twist > 0))
    if has(2):
        boss_exit = V.hcz_boss2_end.eq(3) & ~V.s3k_p2_pass if chars else V.hcz_boss2_end.eq(3)
        held_by_object = held_by_object | boss_exit
    column_twist = (V.obj_column > 0) & ~V.hurt_active
    p2_drops = [when(V.s3k_p2_pass, [
        when(V.hurt_active, [V.obj_column.set(0), V.obj_geyser.set(0)]),
        when((V.obj_bar > 0) & (~get('active', V.obj_bar).eq(1) | (get('state', V.obj_bar) > 0)), [V.obj_bar.set(0)]),
        when((V.obj_geyser > 0) & (~get('active', V.obj_geyser).eq(1) | get('state', V.obj_geyser).eq(2)), [
            V.obj_geyser.set(0), V.obj_tunnel.set(0), V.obj_controlled.set(0),
            V.launch_preserve_vx.set(0), V.launch_vx.set(0), V.launch_vy.set(12), call('physics_launch'), V.vy.set(12),
        ]),
    ])] if chars else []
    select = [
        when(V.hurt_active, [V.hcz_twist.set(0)]),
        *p2_drops,
        V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel.set(0), V.obj_tunnel_fan.set(0),
        V.obj_controlled.set(held_by_object | column_twist),
        V.hcz_intro_flow.set(intro_open()) if has(1) else [],
    ]
    # a belt caught in the last contact pass keeps control before air input, so one z press only releases the grip
    # s3 catches sonic only after he moves; a hit outside the contact pass still lets go
    # only act 1 has belts
    if has(1):
        select.append(when(V.obj_conveyor > 0, [
            when(V.hurt_active, [call('hcz_conveyor_release')], else_=[V.obj_controlled.set(1)]),
        ]))

    shared = None
    if site:
        fields = ['left', 'top', 'right', 'bottom', 'tunnel', 'fan', 'vx', 'vy', 'axis', 'snap']
        shared = define_block('hcz_enter_tunnel',
                              ['enter current', *(number_param(name, key=key) for name, key in zip(fields, 'abcdefghij'))],
                              _tunnel_entry)
    act1_tunnels = [_tunnel(bounds, i, fans=fan_rows, entries=[2, 10], first=1, shared=shared)
                    for i, bounds in enumerate(TUNNELS)] if has(1) else []
    act2_tunnels = [_tunnel(bounds, i, fans=act2_fan_rows, entries=[0], first=len(TUNNELS) + 1, shared=shared)
                    for i, bounds in enumerate(ACT2_TUNNELS)] if has(2) else []
    select.append(for_act(acts, 1, act1_tunnels, act2_tunnels))
    # a current that lets go of sonic in open air throws him clear curled; a bar grab is not an exit
    # HCZ_WaterTunnels writes the table velocity to x_vel & y_vel, so the speed he leaves with is the table's, half the ride's
    select += [
        when(V.obj_tunnel > 0, [
            V.obj_controlled.set(1), when(V.obj_tunnel_previous.eq(0), [V.obj_tunnel_entries.change(1)]),
        ]),
        when(V.obj_tunnel.eq(0) & (V.obj_tunnel_previous > 0), [when(V.obj_bar.eq(0), [
            V.rolling.set(1), V.player_pose.set('jump'),
            when(~V.hurt_active, [V.vx.set(V.obj_tunnel_vx / 2), V.vy.set(V.obj_tunnel_vy / 2)]),
        ], else_=[V.player_pose.set('fall')])]),
    ]

    # only act 2 has twisting loops
    # * the tunnel's substeps each test the water as they sweep, so the carried tick's water test after them finds sonic
    # where the last substep left him & changes nothing
    tunnel_ride = _tunnel_ride()
    # the exit's carry keeps anim $1A (the hurt pose) through the clear's fall pose
    exit_pose = V.hcz_boss2_end.eq(3) & ~V.s3k_p2_pass if chars else V.hcz_boss2_end.eq(3)
    tick = carried_tick([
        when(exit_pose, [V.player_pose.set('hurt')]),
        when(V.hcz_twist > 0, _twist_ride(), else_=[tunnel_ride]),
    ] if has(2) else tunnel_ride)
    return {
        'declarations': declarations,
        'procedures': [
            *([shared] if shared else []),
            procedure('s3k_machinery_reset', reset), procedure('s3k_machinery_controlled', select),
            procedure('s3k_controlled_tick', tick), *([_twist_capture(chars=chars)] if has(2) else []),
        ],
        'introOpen': intro_open, 'introBars': intro_bars,
    }


# sidekick movement inside the player-2 swap: select ducts/holds every tick so water tunnels can capture tails too
def sidekick_move(_c, ordinary):
    posed = any_(
        V.s3k_slide_active, V.obj_tunnel > 0, V.obj_geyser > 0, V.obj_column > 0,
        V.obj_conveyor > 0, V.obj_grab > 0, V.obj_bar > 0, ~V.obj_player_pose.eq(''),
    )
    return [
        V.obj_fan_previous.set(V.obj_fan), V.obj_fan.set(0),
        V.obj_fan_family_previous.set(V.obj_fan_family), V.obj_fan_family.set(0),
        call('s3k_machinery_controlled'),
        when(V.obj_controlled, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'), call('s3k_char_clear'),
            call('s3k_controlled_tick'), call('s3k_char_carried_pose'),
        ], else_=ordinary),
        when(posed, [call('s3k_player_pose_update')]),
    ]
