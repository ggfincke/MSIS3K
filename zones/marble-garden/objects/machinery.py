# zones/marble-garden/objects/machinery.py
# carry sonic on the pulley handle, the spinning top & the twisting loop: marble garden's machinery module

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, broadcast, call, floor, held, list_, math, procedure, repeat, scalar, when
from engine.player.characters import characters_live
from engine.objects.rows import abs_, all_, get, item, put
from engine.player.physics import carried_tick
from zones.marble_garden.objects.gates import break_floor, break_wall


def _sin(degrees):
    return math('sin', degrees)


def _cos(degrees):
    return math('cos', degrees)


# +1 for a positive n, else -1
def _sign(n):
    return 2 * (n > 0) - 1


# the carrier scalars: the row carrying sonic (0 none), and status_tertiary's side (bit 6) & ceiling (bit 5) hits while
# riding a top; a pulley's regrab cooldown is its own row's cooldown, which the row tick counts down
CARRIER_SCALARS = ['mgz_pulley', 'mgz_top', 'mgz_twist', 'mgz_top_side', 'mgz_top_ceiling']
# the rider's own ground speed on a top (sub_34A96 drives it) & his x sub-pixel (the whole pixels his step crosses are
# the lean), the ticks left of his skid (anim $D), the way he faces (only the top's routine turns him), and scratch
# (the top's floor sensor pair keeps its first sensor in mgz_top_floor_*)
PRIVATE_SCALARS = ['mgz_top_lean', 'mgz_top_sub', 'mgz_top_skid', 'mgz_top_face', 'mgz_carry_row', 'mgz_carry_y',
                   'mgz_carry_a', 'mgz_top_floor_f', 'mgz_top_floor_d', 'mgz_top_floor_a']
# cpu tails's own twisting-loop ride state so p1 & p2 can ride the same twisting-loop row simultaneously
P2_TWIST_SCALARS = ['mgz_p2_twist_offset', 'mgz_p2_twist_phase', 'mgz_p2_twist_speed', 'mgz_p2_twist_jump']
# the per-top state by top slot (a top row's range): ground velocity, angle, launched ($34), rail ($35), rail phase &
# travel, spin counter ($24)
TOP_LISTS = ['mgz_top_gvel', 'mgz_top_angle', 'mgz_top_launched', 'mgz_top_rail', 'mgz_top_rail_phase', 'mgz_top_rail_t',
             'mgz_top_spin']


# a slot's list item & its replacement (the slot is obj_j in mgz_top_tick & the carrier tick)
def _top_item(name, slot=None):
    return L['mgz_top_' + name][V.obj_j if slot is None else slot]


def top_put(name, value, slot=None):
    return L['mgz_top_' + name].replace(V.obj_j if slot is None else slot, value)


# word_34D16 (act 1) & word_34D88 (act 2): [x, y, flags, x2, y2, dist, x3, y3] in original coordinates; the flags'
# high byte picks the trigger direction ($7F) & the exit reversal (bit 7), the low byte the spiral's direction ($7F)
# & mirror (bit 7)
RAILS = read_table('zones/marble-garden/assets/tables/objects-machinery.json', 'RAILS', dict, 2)
# the top's angle clamp, $1E, in the engine's degrees
TOP_ANGLE_MAX = 0x1e * 360 / 256
# sub_34A96's accel $C to $600 & reversal $80, which Sonic_Move shares
ACCEL, TOP_SPEED, DECEL = 0x0c / 256, 6, 0.5


# HurtCharacter's status_tertiary test: a hit on a top rider only knocks him back (no ring spill or zero-ring death); he
# also keeps his shield on purpose (Sonic 3 A.I.R. does the same), unlike loc_102A8, which clears the shield before it
# tests status_tertiary; index.py passes it to create_player_physics as hurtGuard, and select then drops the top
def rider_hurt_guard():
    return V.mgz_top > 0


# every release frees sonic's z: the press that let go is not read again as a jump
def _free_z():
    return [V.edge_z.set(0), V.z_prev.set(held('jump'))]


# the top's terrain (sub_347FC, sub_34354, sub_34406) is one s3k_sensor ray per probe from the top's centre raised
# by `lift`; mask 1 reads floors, mask 2 walls & ceilings
def _sense(x, y, direction, mask, low, high):
    return [V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y), V.s3k_sensor_direction.set(direction), V.s3k_sensor_mask.set(mask),
            V.s3k_sensor_min.set(low), V.s3k_sensor_max.set(high), call('s3k_sensor')]


def _found(within):
    return V.s3k_sensor_found & (V.s3k_sensor_distance < within)


def _airborne():
    return [put('timer', 1), top_put('launched', 0)]


# a wall within x_radius $18 of the centre, on the way the top moves (obj_ax), stops it where it touches
def _wall_probe(x, lift, on_hit):
    return [
        V.obj_ax.set(_sign(get('vx'))),
        when(V.obj_ax > 0, _sense(x, get('y') + lift, 1, 2, -16, 24), else_=_sense(x, get('y') + lift, 3, 2, -16, 24)),
        when(_found(24), on_hit),
    ]


# the floor's angle, clamped to +-$1E
def _floor_angle():
    return [
        V.obj_ay.set(V.s3k_sensor_angle), when(V.obj_ay > TOP_ANGLE_MAX, [V.obj_ay.set(TOP_ANGLE_MAX)]),
        when(V.obj_ay < -TOP_ANGLE_MAX, [V.obj_ay.set(-TOP_ANGLE_MAX)]), top_put('angle', V.obj_ay),
    ]


# the ridden rail's field f (0-7) & its flag bytes
def _rail(f):
    return L.mgz_rails[(_top_item('rail') - 1) * 8 + (f + 1)]


def _high():
    return floor(_rail(2) / 256)


def _low():
    return _rail(2) % 256


def _low_direction():
    return _low() % 128 > 0


# loc_34C98: a straight run to (x, y) (original coordinates) at |ground_vel| (8 when still) along the longer axis;
# rail_t holds the whole ticks it lasts & vx, vy the step
def _straight_to(x, y):
    return [
        V.obj_ax.set(x - get('x')), V.obj_ay.set(y + get('y')),
        V.mgz_carry_row.set(abs_(_top_item('gvel'))), when(V.mgz_carry_row.eq(0), [V.mgz_carry_row.set(8)]),
        V.mgz_carry_a.set(abs_(V.obj_ax)), when(abs_(V.obj_ay) > V.mgz_carry_a, [V.mgz_carry_a.set(abs_(V.obj_ay))]),
        when(V.mgz_carry_a > 0, [
            put('vx', V.obj_ax * V.mgz_carry_row / V.mgz_carry_a), put('vy', V.obj_ay * (0 - V.mgz_carry_row) / V.mgz_carry_a),
            top_put('rail_t', floor(V.mgz_carry_a / V.mgz_carry_row)),
        ], else_=[put('vx', 0), put('vy', 0), top_put('rail_t', 0)]),
    ]


# the objects descriptor's `machinery` slot: carrier scalars & per-top lists after engine/objects/kinds.py CARRIER_STATE,
# and the carrier trio plus mgz_top_tick, in that push order; c is engine/objects/runtime.py's context w/ the zone's catalog
# detail: zones/marble-garden/docs/NOTES.md#create_mgz_machinery
def create_mgz_machinery(c):
    acts, view, wdy, act1_count, top_rows = c['acts'], c['view'], c['wdy'], c['act1Count'], c['z']['topRows']
    chars = characters_live(view)

    # each act's top slots, which mgz_top_tick walks by row number
    def slots_of(act):
        return [i + 1 for i, row in enumerate(top_rows) if (row <= act1_count if act == 1 else row > act1_count)]

    rail_acts = [act for act in acts if slots_of(act)]
    # rail k of an act is entry rail_base + k of mgz_rails
    rail_base = {act: i * 7 for i, act in enumerate(rail_acts)}
    declarations = [
        *(scalar(id) for id in CARRIER_SCALARS), *(scalar(id) for id in PRIVATE_SCALARS),
        *(scalar(id) for id in P2_TWIST_SCALARS if chars),
        *(list_(id, [0] * len(top_rows)) for id in TOP_LISTS),
        list_('mgz_top_row', top_rows), list_('mgz_rails', [n for act in rail_acts for rail in RAILS[act] for n in rail]),
    ]
    # * scalars only: a giant ring's award frees its rider through this reset only while it writes no row & calls
    # nothing (engine/objects/runtime.py _ring_release); a loop rider leaves at low priority (a kill sets the death's own after)
    reset = [
        V.obj_controlled.set(0), V.obj_tunnel.set(0), V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0),
        when(V.mgz_twist > 0, [V.s3k_player_priority.set(0)]),
        *(V[id].set(0) for id in CARRIER_SCALARS), V.mgz_top_lean.set(0), V.mgz_top_sub.set(0), V.mgz_top_skid.set(0),
        V.mgz_top_face.set(1),
    ]
    # sub_3472C, HurtCharacter & the pulley's loc_33EE2: a hit drops every carrier, a pulley rider w/ its 60-tick regrab
    # cooldown, a loop rider back at low priority; the top falls away in mgz_top_tick once mgz_top lets go of it
    # (rider_hurt_guard already kept a top rider's rings & shield in physics_damage)
    pulley_wait = when(V.s3k_p2_pass, [put('vy', V.stage_ticks + 60, V.mgz_pulley - 8)],
                       else_=[put('cooldown', 60, V.mgz_pulley - 8)]) if chars else put('cooldown', 60, V.mgz_pulley - 8)
    select = [
        V.mgz_top_side.set(0), V.mgz_top_ceiling.set(0),
        when(V.hurt_active, [
            when(V.mgz_pulley > 0, [pulley_wait]),
            when(V.mgz_twist > 0, [V.s3k_player_priority.set(0)]),
            V.mgz_pulley.set(0), V.mgz_top.set(0), V.mgz_twist.set(0),
        ]),
        V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel.set(0), V.obj_tunnel_fan.set(0),
        V.obj_controlled.set((V.mgz_pulley > 0) | (V.mgz_top > 0) | (V.mgz_twist > 0)),
    ]

    # a row's y plus an offset, in sonic's frame
    def pin_y(row_y, offset):
        return V.player_y + wdy(row_y + offset - V.player_y)

    tick = carried_tick([
        when(V.mgz_pulley > 0, _pulley(pin_y, chars=chars)),
        when(V.mgz_top > 0, _top_ride(c, pin_y, wdy)),
        when(V.mgz_twist > 0, _twist(pin_y, chars=chars)),
    ])
    top_step = _top_step(acts, view, wdy, rail_base, rail_acts)

    def walk(slots):
        return [V.obj_j.set(slots[0]), repeat(len(slots), [top_step, V.obj_j.change(1)])] if slots else []

    # * a build w/o tops keeps a statement so the shell compiles; both acts' walks share one top step, as the js does
    top_tick = [for_act(acts, 1, walk(slots_of(1)), walk(slots_of(2)))] if top_rows else [V.obj_j.set(0)]
    return {'declarations': declarations, 'procedures': [
        procedure('s3k_machinery_reset', reset), procedure('s3k_machinery_controlled', select),
        procedure('s3k_controlled_tick', tick), procedure('mgz_top_tick', top_tick),
    ]}


# loc_33EF0 pins the hanger to the handle at (x - $26 - ext/2, y + $2E + ext), mirrored for a flipped pulley (timer
# holds ext); sub_33E82 lets go on a fresh a/b/c at -4 (+4 flipped) across & 6 up, curled
def _pulley(pin_y, *, chars=False):
    def handle(name):
        return get(name, V.mgz_carry_row)

    wait = when(V.s3k_p2_pass, [put('vy', V.stage_ticks + 60, V.mgz_carry_row)],
                else_=[put('cooldown', 60, V.mgz_carry_row)]) if chars else put('cooldown', 60, V.mgz_carry_row)
    return [
        V.mgz_carry_row.set(V.mgz_pulley - 8),
        when(V.edge_z, [
            V.vx.set(-4 * handle('flip')), V.ground_speed.set(V.vx), V.vy.set(6), V.mgz_pulley.set(0),
            wait,
            V.rolling.set(1), V.player_pose.set('jump'), V.s3k_jumping.set(0), *_free_z(),
        ], else_=[
            V.player_x.set(handle('x') - handle('flip') * (38 + handle('timer') / 2)),
            V.player_y.set(pin_y(handle('y'), -46 - handle('timer'))),
            V.vx.set(0), V.vy.set(0), V.facing.set(handle('flip')),
        ]),
    ]


# the ridden top: obj_i its row (get reads it), obj_j its slot
def _top_ride(c, pin_y, wdy):
    # loc_34554: a fresh a/b/c jumps off at 6.5 up, curled, & the top is dropped (state 6 falls away in mgz_top_tick)
    top_jump = [
        V.vy.set(6.5), V.rolling.set(1), V.s3k_jumping.set(1), V.jump_cut_possible.set(1), V.player_pose.set('jump'),
        V.mgz_top.set(0), V.mgz_top_lean.set(0), V.mgz_top_skid.set(0), put('state', 6), *_free_z(), broadcast('sfx_jump'),
    ]
    # sub_34A96 on the rider: accel $C toward 6, a reversal of $80 (skidding at 4 or more: anim $D facing his motion,
    # SonAni_Skid's 4 frames of 4 ticks), friction $C w/o input
    lean_input = [
        when(V.input_axis.eq(0), [
            when(abs_(V.mgz_top_lean) > ACCEL, [V.mgz_top_lean.change(-ACCEL * _sign(V.mgz_top_lean))], else_=[
                V.mgz_top_lean.set(0),
            ]),
        ], else_=[
            when(V.mgz_top_lean * V.input_axis < 0, [
                V.mgz_top_lean.change(DECEL * V.input_axis),
                when(V.mgz_top_lean * V.input_axis > 0, [V.mgz_top_lean.set(DECEL * V.input_axis)], else_=[
                    when(~(abs_(V.mgz_top_lean) < 4), [
                        broadcast('sfx_brake'), V.mgz_top_skid.set(17), V.skid_facing.set(_sign(V.mgz_top_lean)),
                    ]),
                ]),
            ], else_=[
                when(abs_(V.mgz_top_lean) < TOP_SPEED, [
                    V.mgz_top_lean.change(ACCEL * V.input_axis),
                    when(abs_(V.mgz_top_lean) > TOP_SPEED, [V.mgz_top_lean.set(TOP_SPEED * V.input_axis)]),
                ]),
            ]),
        ]),
    ]
    # sub_35504 & MoveSprite2 step the rider by his ground speed and sub_35202's pin copies only the x word, so his
    # sub-pixel carries: the step's whole pixels (mgz_carry_a) are loc_350C8's d, most ticks 0 under 1 px a tick
    rider_step = [
        V.mgz_top_sub.change(V.mgz_top_lean), V.mgz_carry_a.set(floor(V.mgz_top_sub)),
        V.mgz_top_sub.change(0 - V.mgz_carry_a),
    ]
    step = V.mgz_carry_a
    # loc_350C8 on: the rider's step ahead (d) pushes the top d/64 a tick toward 2 px & spins it by d, and while the top
    # moves that way lifts it 8/256 a tick plus its speed/16 below 1 px up; w/ d 0 it bleeds 1/256 of speed & stops a rise
    # * y is up here, so the original's lift is a gain; a step of a pixel or more sets the top airborne
    lean = [
        when(step < 0, [
            when(get('vx') > -2, [put('vx', get('vx') + step / 64)]),
            top_put('spin', _top_item('spin') + step),
            when(get('vx') < 0, [
                put('vy', get('vy') + 1 / 32), when(get('vy') < 1, [put('vy', get('vy') - get('vx') / 16)]),
            ]), put('timer', 1),
        ], else_=[
            when(step > 0, [
                when(get('vx') < 2, [put('vx', get('vx') + step / 64)]),
                top_put('spin', _top_item('spin') + step),
                when(~(get('vx') < 0), [
                    put('vy', get('vy') + 1 / 32), when(get('vy') < 1, [put('vy', get('vy') + get('vx') / 16)]),
                ]), put('timer', 1),
            ], else_=[
                when(get('vx') < 0, [put('vx', get('vx') + 1 / 256), top_put('spin', _top_item('spin') + 1)], else_=[
                    when(get('vx') > 0, [put('vx', get('vx') - 1 / 256), top_put('spin', _top_item('spin') - 1)], else_=[
                        top_put('spin', _top_item('spin') + 1),
                    ]),
                ]),
                when(get('vy') > 0, [put('vy', 0)]),
            ]),
        ]),
    ]
    # sub_34794: the rider stands on the top at its speed
    return [
        V.obj_i.set(V.mgz_top), V.obj_j.set(get('range')),
        when(V.edge_z, top_jump, else_=[
            *lean_input, *rider_step,
            when(_top_item('launched').eq(0), lean),
            V.mgz_carry_row.set(V.player_x), V.mgz_carry_y.set(V.player_y),
            V.player_x.set(get('x')), V.player_y.set(pin_y(get('y'), 12 + V.collision_radius)),
            *_rider_solids(c, wdy), *_rider_faces(),
            V.vx.set(get('vx')), V.vy.set(get('vy')),
            *_rider_look(),
        ]),
    ]


# SolidObject on the rider: a solid row the rider & top column (top's bottom to his head) crosses side-on pushes them
# back & stops the top (status_tertiary bit 6, mgz_top_side); an underside his rising head crosses stops the climb (bit 5)
# detail: zones/marble-garden/docs/NOTES.md#_rider_solids
# * a frame 2 breakable wall (range 2, loc_2172E) breaks on that side contact this tick: bit 6 clears so the top never
# stops & re-pins him, he keeps x_vel & sits 8 px left of its face (sub_217EE); pieces spawn stepped (loc_21692)
# * a $2x top-rider floor (frame 6, loc_209D0) breaks once SolidObjectTop lands the rider on it, dropping him d0 + 3 px
# for the tick; the pieces spawn stepped (loc_20A56 on the break frame)
def _rider_solids(c, wdy):
    def solid(name):
        return get(name, V.obj_platform_row)

    def solid_y():
        return V.player_y + wdy(solid('y') - V.player_y)

    reach = solid('top') + V.collision_radius
    in_band = (V.obj_ay < reach) & (V.obj_ay > -24 - (solid('top') + V.collision_radius))
    under = all_(abs_(V.player_x - solid('x')) < solid('width') + V.collision_radius, V.player_y > V.obj_ay,
                 ~(V.mgz_carry_y > V.obj_ay))
    wall_break = [
        when(all_(V.mgz_top_side.eq(V.obj_platform_row), solid('range').eq(2),
                  c['rowIs']('breakable-wall', index=V.obj_platform_row)), [
            V.mgz_top_side.set(0), *break_wall(c, V.obj_platform_row, stepped=True),
            when(~(solid('x') < V.player_x), [V.player_x.change(-8)]),
        ]),
    ] if c['live']('breakable-wall') else []
    floor_dx = V.player_x - solid('x')
    floor_land = [
        when(all_(c['rowIs']('bridge', index=V.obj_platform_row), solid('frame').eq(6), solid('state').eq(0),
                  solid('active') > 0, ~(V.vy > 0), ~(floor_dx < 0 - solid('width')), floor_dx < solid('width')), [
            V.obj_ay.set(wdy(get('y') - solid('y')) - 32),
            when(~(V.obj_ay > 0) & ~(V.obj_ay < -16), [
                V.player_y.change(0 - (V.obj_ay + 3)), *break_floor(c, V.obj_platform_row, stepped=True),
            ]),
        ]),
    ] if c['live']('bridge') else []
    return [
        V.obj_platform_i.set(1), repeat(L.obj_platforms.length, [
            V.obj_platform_row.set(item('obj_platforms', V.obj_platform_i)),
            when(all_(~V.obj_platform_row.eq(V.mgz_top), solid('is_solid').eq(1), solid('active') > 0), [
                V.obj_ay.set(solid_y() - V.player_y),
                when(in_band, [
                    V.obj_ax.set(solid('x') - (solid('width') + V.collision_radius)),
                    when(~(V.mgz_carry_row > V.obj_ax) & (V.player_x > V.obj_ax), [
                        V.player_x.set(V.obj_ax), V.mgz_top_side.set(V.obj_platform_row),
                    ]),
                    V.obj_ax.set(solid('x') + (solid('width') + V.collision_radius)),
                    when(~(V.mgz_carry_row < V.obj_ax) & (V.player_x < V.obj_ax), [
                        V.player_x.set(V.obj_ax), V.mgz_top_side.set(V.obj_platform_row),
                    ]),
                    *wall_break,
                ]),
                V.obj_ay.set(solid_y() - solid('top') - V.collision_radius),
                when(under, [V.player_y.set(V.obj_ay), put('y', V.player_y - 12 - V.collision_radius), V.mgz_top_ceiling.set(1)]),
            ]), *floor_land, V.obj_platform_i.change(1),
        ]),
        when(V.mgz_top_side > 0, [put('x', V.player_x), put('vx', 0), top_put('gvel', 0)]),
        when(V.mgz_top_ceiling, [put('vy', 0)]),
    ]


# the rider's box reaches down over the top (y_radius + $18), so spikes & hurt blocks meet the rider & top column:
# their faces sweep that column's step & object_contacts hurts as usual; springs keep their launch for a free sonic
def _rider_faces():
    face = all_(get('active', V.obj_face_row) > 0, get('is_face', V.obj_face_row).eq(1),
                ~get('kind', V.obj_face_row).eq('spring'))
    return [
        V.previous_x.set(V.mgz_carry_row), V.previous_y.set(V.mgz_carry_y - 12), V.player_y.change(-12),
        V.collision_radius.change(12),
        V.obj_face_n.set(1), repeat(L.obj_nearby.length, [
            V.obj_face_row.set(item('obj_nearby', V.obj_face_n)),
            when(face, [call('s3k_directional_face')]), V.obj_face_n.change(1),
        ]),
        V.collision_radius.change(-12), V.player_y.change(12), V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
    ]


# sub_3555C & sub_355E4: a press sets the rider's anim 0 (walk/jog/run by ground_vel, the lean) & faces him its way
# unless reversing (the skid's anim $D); w/o left/right he faces the top's way (loc_345BA). the press's own turn
# (physics_sample_input) is undone first, and he counts as grounded while the top is, so the camera follows as a runner's
# * nothing else changes his anim on the top, so he walks even still: the walk's frame lasts ($800 - speed) >> 8 + 1
# frames, 9 at ground_vel 0, which the run pose's rate (speed / 10 a tick) gives at 1.125
def _rider_look():
    return [
        V.facing.set(V.mgz_top_face),
        when(V.input_axis.eq(0), [when(~get('vx').eq(0), [V.facing.set(_sign(get('vx')))])], else_=[
            when(~(V.mgz_top_lean * V.input_axis < 0), [V.facing.set(V.input_axis), V.mgz_top_skid.set(0)]),
        ]),
        when(V.mgz_top_skid.eq(17), [V.facing.set(V.skid_facing)]), V.mgz_top_face.set(V.facing),
        when(V.mgz_top_skid > 0, [V.mgz_top_skid.change(-1)]),
        V.ground_speed.set(V.mgz_top_lean), when(abs_(V.ground_speed) < 1.125, [V.ground_speed.set(1.125 * V.facing)]),
        V.surface_angle.set(0), V.grounded.set(get('timer').eq(0)),
        when(V.mgz_top_skid > 0, [V.skid_active.set(1), V.skid_ticks.set(16 - V.mgz_top_skid), V.player_pose.set('skid')],
             else_=[V.player_pose.set('run')]),
    ]


# loc_32FD6: the loop's helix around its pillar. obj_i is the loop row: p1 keeps offset/phase/speed/jump on the row
# (timer/state/vy/vx), p2 uses P2_TWIST_SCALARS so both players can twist around the same pillar simultaneously
def _twist_body(pin_y, *, p2=False):
    offset_r = (lambda: V.mgz_p2_twist_offset) if p2 else (lambda: get('timer'))
    phase_r = (lambda: V.mgz_p2_twist_phase) if p2 else (lambda: get('state'))
    speed_r = (lambda: V.mgz_p2_twist_speed) if p2 else (lambda: get('vy'))
    jump_r = (lambda: V.mgz_p2_twist_jump) if p2 else (lambda: get('vx'))
    set_offset = (lambda v: V.mgz_p2_twist_offset.set(v)) if p2 else (lambda v: put('timer', v))
    set_speed = (lambda v: V.mgz_p2_twist_speed.set(v)) if p2 else (lambda v: put('vy', v))
    set_jump = (lambda v: V.mgz_p2_twist_jump.set(v)) if p2 else (lambda v: put('vx', v))

    def twist_angle():
        return (floor(offset_r() * 0x155 / 256) + phase_r()) % 256 * (360 / 256)

    # Sonic_SlopeResist adds $20 a tick down the wall; Sonic_Move adds $C toward 6 when held the way he runs, takes
    # $80 against it & $C w/o input; the loop holds the speed in 4..12
    run_speed = [
        V.obj_ax.set(1 - 2 * (phase_r() > 0)), V.obj_ay.set(speed_r() + 0x20 / 256),
        when(V.input_axis.eq(0), [V.obj_ay.change(-ACCEL)], else_=[
            when(V.input_axis.eq(V.obj_ax), [when(V.obj_ay < TOP_SPEED, [V.obj_ay.change(ACCEL)])], else_=[
                V.obj_ay.change(-DECEL),
            ]),
        ]),
        when(V.obj_ay < 4, [V.obj_ay.set(4)]), when(V.obj_ay > 12, [V.obj_ay.set(12)]), set_speed(V.obj_ay),
    ]
    # the loop's foot: sonic runs on down the pillar's wall at the carried speed (the other wall for a flipped loop)
    foot = [
        V.mgz_twist.set(0), V.s3k_player_priority.set(0), V.grounded.set(1), V.player_pose.set('run'),
        V.obj_ax.set(~(_cos(twist_angle()) < 0)), when(get('flip').eq(-1), [V.obj_ax.set(~V.obj_ax)]),
        when(V.obj_ax, [V.surface_angle.set(-90), V.ground_speed.set(speed_r())], else_=[
            V.surface_angle.set(90), V.ground_speed.set(-1 * speed_r()),
        ]),
    ]
    return [
        V.obj_i.set(V.mgz_twist),
        when(jump_r() > 0, [
            # loc_32F18: 8 ticks of the object moving sonic w/ $38 gravity, then control returns
            V.player_x.change(V.vx), V.player_y.change(V.vy), V.vy.change(-0.21875), set_jump(jump_r() - 1),
            V.player_pose.set('fall'),
            when(jump_r().eq(0), [V.mgz_twist.set(0)]),
        ], else_=[
            when(V.edge_z, [
                # a fresh a/b/c jumps off sideways at 8 away from the pillar & 2 up
                set_jump(8), V.vx.set(8), when(V.player_x < get('x'), [V.vx.set(-8)]), V.vy.set(2),
                V.facing.set(_sign(V.vx)), V.s3k_player_priority.set(0), V.player_pose.set('fall'), *_free_z(),
            ], else_=[
                *run_speed,
                # the offset grows 0.75 of the speed & theta turns once per 192 px of it; sonic draws in front of the pillar
                # for theta < $80
                set_offset(offset_r() + 0.75 * speed_r()),
                V.player_x.set(get('x') + _cos(twist_angle()) * (32 + V.collision_radius)),
                V.player_y.set(pin_y(get('y'), 0 - offset_r())),
                V.s3k_player_priority.set(0), when(twist_angle() < 180, [V.s3k_player_priority.set(1)]),
                V.vx.set(0), V.vy.set(-1 * speed_r()),
                when(~(offset_r() < get('top')), foot),
            ]),
        ]),
    ]


def _twist(pin_y, *, chars=False):
    if not chars:
        return _twist_body(pin_y, p2=False)
    return [when(V.s3k_p2_pass, _twist_body(pin_y, p2=True), else_=_twist_body(pin_y, p2=False))]


# sidekick movement inside the player-2 swap: validate & tick a held pulley or twisting loop instead of dropping it
def sidekick_move(_c, ordinary):
    held_carrier = (V.mgz_pulley > 0) | (V.mgz_twist > 0)
    posed = held_carrier | V.obj_player_pose.eq('hang') | V.obj_player_pose.eq('twirl')
    return [
        when(held_carrier, [call('s3k_machinery_controlled')]),
        when(held_carrier, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'),
            call('s3k_controlled_tick'), call('s3k_char_carried_pose'),
        ], else_=ordinary),
        when(posed, [call('s3k_player_pose_update')]),
    ]


# one top by its slot (obj_j) & row (obj_i); it writes its own dx & dy for the standing carry that follows
def _top_step(acts, view, wdy, rail_base, rail_acts):
    # loc_34228: gravity 8/256 toward 2 px down, the move, the terrain w/ the top raised $13 (radius $1F down to its
    # bottom); a landing at |x_vel| of $40 or more launches it at 8 (12 from 1 px on) until a wall
    landing = [
        put('y', get('y') - V.s3k_sensor_distance), *_floor_angle(), put('timer', 0), put('vy', 0), top_put('gvel', get('vx')),
        when(~(abs_(get('vx')) < 0x40 / 256), [
            V.obj_ax.set(12), when(abs_(get('vx')) < 1, [V.obj_ax.set(8)]), put('vx', V.obj_ax * _sign(get('vx'))),
            top_put('gvel', get('vx')), top_put('launched', 1),
        ]),
    ]
    air_physics = [
        when(get('vy') > -2, [put('vy', get('vy') - 1 / 32)]),
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        when(~get('vx').eq(0), _wall_probe(get('x'), 19, [
            put('x', get('x') + V.obj_ax * (V.s3k_sensor_distance - 24)), put('vx', 0),
        ])),
        when(get('vy') > 0, [
            *_sense(get('x'), get('y') + 19, 2, 2, -16, 31),
            when(_found(31), [put('y', get('y') + (V.s3k_sensor_distance - 31)), put('vy', 0)]),
        ]),
        when(~(get('vy') > 0), [
            *_sense(get('x'), get('y') - 12, 0, 1, -8 - abs_(get('vy')), 0),
            when(V.s3k_sensor_found, landing),
        ]),
    ]
    # sub_34DFA: phases 1 & 3 run straight; phase 2 spirals x = x2 + 88 sin(2t) (mirrored for the low byte's bit 7) while
    # y = y2' + t carries t across the rail's distance by 2 a tick (3 at 12 px); the end reverses ground_vel for the
    # high byte's bit 7
    # * the js builds the spiral's end once & both of its exits share it
    spiral_end = [top_put('rail_phase', 3), *_straight_to(_rail(6), _rail(7))]
    rail_physics = [
        when(~_top_item('rail_phase').eq(2), [
            top_put('rail_t', _top_item('rail_t') - 1),
            when(~(_top_item('rail_t') < 0), [put('x', get('x') + get('vx')), put('y', get('y') + get('vy'))], else_=[
                when(_top_item('rail_phase').eq(3), [
                    when(~(_high() < 128), [top_put('gvel', -1 * _top_item('gvel'))]), top_put('rail_phase', 0),
                    top_put('rail', 0),
                ], else_=[top_put('rail_phase', 2), top_put('rail_t', 0), when(_low_direction(), [top_put('rail_t', _rail(5))])]),
            ]),
        ]),
        when(_top_item('rail_phase').eq(2), [
            V.obj_ax.set(2 * _top_item('rail_t')), when(~(_low() < 128), [V.obj_ax.set(-1 * V.obj_ax)]),
            put('x', _rail(3) + 88 * _sin(V.obj_ax * (360 / 256))),
            put('y', 0 - (_rail(4) - _low_direction() * _rail(5) + _top_item('rail_t'))),
            V.obj_ay.set(2), when(abs_(_top_item('gvel')).eq(12), [V.obj_ay.set(3)]),
            when(_low_direction(), [
                top_put('rail_t', _top_item('rail_t') - V.obj_ay), when(~(_top_item('rail_t') > 0), spiral_end),
            ], else_=[
                top_put('rail_t', _top_item('rail_t') + V.obj_ay), when(~(_top_item('rail_t') < _rail(5)), spiral_end),
            ]),
        ]),
        top_put('spin', _top_item('spin') + 4),
    ]

    # sub_34BF8: a launched top within 16 px of a rail's start, running its way, takes the first such rail of its act and
    # runs straight to (x2, y2); the y difference folds across act 1's seam
    def rail_trigger(act):
        if act not in rail_acts:
            return []

        def check(k, x, y, flags):
            running_its_way = ~(_top_item('gvel') > 0) if flags >> 8 & 0x7f else ~(_top_item('gvel') < 0)
            near_start = all_(V.mgz_carry_a.eq(0), ~(x - get('x') < -16), x - get('x') < 16, ~(wdy(y + get('y')) < -16),
                              wdy(y + get('y')) < 16, running_its_way)
            return when(near_start, [V.mgz_carry_a.set(rail_base[act] + k + 1)])

        return [
            V.mgz_carry_a.set(0), *(check(k, x, y, flags) for k, (x, y, flags, *_) in enumerate(RAILS.get(act, []))),
            when(V.mgz_carry_a > 0, [
                top_put('rail', V.mgz_carry_a), top_put('rail_phase', 1), *_straight_to(_rail(3), _rail(4)),
            ]),
        ]

    # sub_34E6E's Sonic_CheckFloor: a floor sensor either side of the centre ($A out, $C down) & the nearer floor of the
    # two, w/ its angle, so a fast top follows a curve from the side it meets first
    floor_pair = [
        *_sense(get('x') - 10, get('y') - 12, 0, 1, -20, 14),
        V.mgz_top_floor_f.set(V.s3k_sensor_found), V.mgz_top_floor_d.set(V.s3k_sensor_distance),
        V.mgz_top_floor_a.set(V.s3k_sensor_angle),
        *_sense(get('x') + 10, get('y') - 12, 0, 1, -20, 14),
        when(V.mgz_top_floor_f & (~V.s3k_sensor_found | (V.mgz_top_floor_d < V.s3k_sensor_distance)), [
            V.s3k_sensor_found.set(1), V.s3k_sensor_distance.set(V.mgz_top_floor_d), V.s3k_sensor_angle.set(V.mgz_top_floor_a),
        ]),
    ]
    # loc_342B6: ground_vel along the clamped angle, the wall ahead (raised $C), the move, the floor follow (up to $E px
    # up, down by |x_vel| + 4 up to $E, else airborne), the spin, and the rails while launched
    # * a still top (ground_vel 0) only spins: its probes would find the floor it rests on, and skipping them keeps the
    # idle tops of an act cheap
    floor_follow = when(V.s3k_sensor_distance < 0, [
        when(~(V.s3k_sensor_distance < -14), [put('y', get('y') - V.s3k_sensor_distance)]),
    ], else_=[
        V.obj_ax.set(abs_(floor(get('vx'))) + 4), when(V.obj_ax > 14, [V.obj_ax.set(14)]),
        when(V.s3k_sensor_distance > V.obj_ax, _airborne(), else_=[put('y', get('y') - V.s3k_sensor_distance)]),
    ])
    ground_physics = [when(_top_item('gvel').eq(0), [
        put('vx', 0), put('vy', 0), top_put('spin', _top_item('spin') + 4), top_put('launched', 0),
    ], else_=[
        put('vx', _top_item('gvel') * _cos(_top_item('angle'))), put('vy', _top_item('gvel') * _sin(_top_item('angle'))),
        _wall_probe(get('x') + get('vx'), 12, [
            put('vx', get('vx') + V.obj_ax * (V.s3k_sensor_distance - 24)), put('vy', 0), top_put('gvel', 0),
        ]),
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        *floor_pair,
        when(V.s3k_sensor_found, [*_floor_angle(), floor_follow], else_=_airborne()),
        top_put('spin', _top_item('spin') + 4),
        when(_top_item('gvel').eq(0), [top_put('launched', 0)]),
        when(_top_item('launched').eq(1) & get('timer').eq(0), [for_act(acts, 1, rail_trigger(1), rail_trigger(2))]),
    ])]

    # Obj_MGZTopLauncher (the parent of a top it spawned): it holds its top spinning on it; once the top is ridden it sinks
    # 1 px a tick for 16 ticks, carrying the top for 11, frees it launched at 12 px its flip's way on count 4 & leaves on 0
    # (a dropped top is let be)
    def base(name):
        return get(name, V.mgz_carry_row)

    launcher = [
        V.mgz_carry_row.set(get('parent')),
        when(base('active') > 0, [
            when(base('state').eq(0), [
                when(get('subtype').eq(1) & (get('state') < 6), [
                    put('x', base('x')), put('y', base('y')), top_put('spin', _top_item('spin') + 4),
                    when(get('state').eq(4), [put('state', 1, V.mgz_carry_row), put('timer', 16, V.mgz_carry_row)]),
                ]),
            ], else_=[
                put('y', base('y') - 1, V.mgz_carry_row), put('timer', base('timer') - 1, V.mgz_carry_row),
                when(get('state') < 6, [
                    when(base('timer').eq(4), [
                        put('vx', 12 * base('flip')), top_put('gvel', get('vx')), top_put('launched', 1), top_put('angle', 0),
                        put('timer', 0), put('subtype', 0),
                    ], else_=[when(base('timer') > 4, [
                        put('x', base('x')), put('y', base('y')), top_put('spin', _top_item('spin') + 4),
                    ])]),
                ]),
                when(base('timer').eq(0), [put('active', 0, V.mgz_carry_row)]),
            ]),
        ]),
    ]
    # loc_3432A: a dropped top falls w/ MoveSprite's $38 & spins until it leaves the view
    falling = [
        put('vy', get('vy') - 0.21875), put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        top_put('spin', _top_item('spin') + 4),
        when((abs_(get('x') - V.camera_x) > view['halfWidth'] + 24) | (abs_(wdy(get('y') - V.camera_y)) > 192), [
            put('active', 0),
        ]),
    ]
    # a still top (grounded, ground_vel 0, off any rail) that nobody rides & no counting launcher moves: its step would
    # only zero its speed & deltas and spin it, so it skips the rest (the idle tops of an act stay cheap)
    counting_launcher = all_(get('parent') > 0, get('active', get('parent')) > 0, get('state', get('parent')) > 0)
    idle = all_(get('state') < 4, get('timer').eq(0), _top_item('gvel').eq(0), _top_item('rail_phase').eq(0),
                ~counting_launcher)
    spin_frame = [top_put('spin', _top_item('spin') + 4), put('frame', floor(_top_item('spin') / 8) % 2)]
    moving = [
        V.obj_new_x.set(get('x')), V.obj_new_y.set(get('y')),
        # a ridden top whose rider let go (a jump, a hit, a respawn, the mud) falls away
        when(get('state').eq(4) & ~V.mgz_top.eq(V.obj_i), [put('state', 6)]),
        when(get('parent') > 0, launcher),
        when(get('state').eq(6), falling, else_=[when(get('subtype').eq(0), [
            when(get('timer').eq(1), air_physics, else_=[
                when(_top_item('rail_phase') > 0, rail_physics, else_=ground_physics),
            ]),
        ])]),
        put('frame', floor(_top_item('spin') / 8) % 2), put('dx', get('x') - V.obj_new_x), put('dy', get('y') - V.obj_new_y),
    ]
    return [
        V.obj_i.set(item('mgz_top_row', V.obj_j)),
        when(get('active') > 0, [when(idle, [put('vx', 0), put('vy', 0), put('dx', 0), put('dy', 0), *spin_frame],
                                      else_=moving)]),
    ]
