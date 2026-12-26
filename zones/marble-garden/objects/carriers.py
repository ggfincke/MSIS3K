# zones/marble-garden/objects/carriers.py
# the carriers family: pulleys, spinning tops & their launchers, twisting loops; machinery.py holds their ride

from engine.core.blocks import V, broadcast, call, floor, held, lt, mul, repeat, when
from engine.player.assist import CARRY
from engine.player.characters import P2, characters_live
from engine.objects.rows import abs_, all_, get, item, put
from engine.objects.runtime import hold_pose
from engine.player.physics import reset_air_moves
from zones.marble_garden.objects.machinery import P2_TWIST_SCALARS, top_put


# a top's slot (1-based over both acts, in row order) indexes the per-top lists machinery.py declares; range holds it
def _next_top_slot(rows):
    return sum(1 for row in rows if row['kind'] == 'top') + 1


# a pulley's rest extension, subtype * 8
def _rest_of(subtype):
    return mul(subtype, 8)


# the twirl cells per turn (the polish catalog's ten-frame column twirl) & the pose's ticks per cell
TWIRL_CELLS = 10
TWIRL_TICKS = 6
# the top's per-slot state a reload clears
TOP_STATE = ['gvel', 'angle', 'launched', 'rail', 'rail_phase', 'rail_t', 'spin']


def _init_row(row, o, act=None, *, rows, **_):
    kind = row['kind']
    # width $18, height $C; a placed top is subtype 0
    if kind == 'top':
        row['width'], row['top'], row['range'] = 24, 12, _next_top_slot(rows)
    if kind == 'top-launcher':
        row['width'], row['top'], row['frame'] = 12, 8, 2
    # the extension starts at rest
    if kind == 'pulley':
        row['width'], row['top'], row['timer'] = 32, 32, o['subtype'] * 8
    # the loop's height is subtype * 16
    if kind == 'twisting-loop':
        row['top'] = o['subtype'] * 16


# frozen: the pulley's rope segments (subtype 0-6) & handle, and the launcher's held top (subtype 1)
def _child_rows(row, o, act, *, rows, **_):
    parent = len(rows)
    if row['kind'] == 'pulley':
        for k in range(7):
            rows.append({**row, 'kind': 'pulley-rope', 'parent': parent, 'subtype': k, 'frame': 5, 'width': 8, 'top': 8})
        rows.append({**row, 'kind': 'pulley-handle', 'parent': parent, 'subtype': 7, 'frame': 6, 'width': 8, 'top': 8})
    if row['kind'] == 'top-launcher':
        rows.append({**row, 'kind': 'top', 'parent': parent, 'subtype': 1, 'frame': 0, 'width': 24, 'top': 12,
                     'range': _next_top_slot(rows)})


def _retained(row, rows=None):
    return row['kind'] in ('top', 'top-launcher', 'pulley', 'pulley-rope', 'pulley-handle')


# a reloaded pulley rests at its rest extension; a reloaded top sits on its launcher again (or stands free), solid,
# w/ its slot's state cleared
def _home_resets(c):
    kind_is = c['rowIs']
    return [
        when(kind_is('pulley'), [put('timer', _rest_of(get('subtype')))]),
        when(kind_is('top'), [
            put('subtype', 0), when(get('parent') > 0, [put('subtype', 1)]), put('is_solid', 1), put('is_platform', 1),
            *(top_put(name, 0, get('range')) for name in TOP_STATE),
        ]),
    ]


# clear cpu tails's pulley & twisting-loop state outside the player-2 swap
def _reset_partner(c):
    if not characters_live(c['view']):
        return []
    return [
        when((P2.mgz_pulley > 0) | (P2.mgz_twist > 0), [
            when(P2.mgz_twist > 0, [P2.s3k_player_priority.set(0)]),
            P2.mgz_pulley.set(0), P2.mgz_twist.set(0), P2.obj_controlled.set(0),
            P2.obj_player_pose.set(''), P2.obj_player_pose_object.set(0), P2.obj_player_pose_ticks.set(0),
        ]),
        *(V[id].set(0) for id in P2_TWIST_SCALARS),
    ]


# s3 reloads every object on a death: each top (& the launcher holding one) goes home, so a lost top is back
def _respawn_tail(c):
    top_rows = c['z']['topRows']
    tops = [
        V.mgz_carry_a.set(1), repeat(len(top_rows), [
            V.obj_i.set(item('mgz_top_row', V.mgz_carry_a)), V.mgz_carry_row.set(get('parent')), call('s3k_object_home'),
            when(V.mgz_carry_row > 0, [V.obj_i.set(V.mgz_carry_row), call('s3k_object_home')]), V.mgz_carry_a.change(1),
        ]),
    ] if top_rows else []
    return [*tops, *_reset_partner(c)]


# one rope segment (or, for k 7, the handle) of the pulley at obj_i
def _rope_segment(k):
    # the handle (row 8) is the last segment; a rope segment past the count hides
    n = V.obj_i + (k + 1)
    segment = k if k < 7 else V.obj_ay
    return [
        put('x', get('x') - get('flip') * (12 + V.obj_ax / 2 + mul(24, segment)), n),
        put('y', get('y') + 8 - (V.obj_ax + mul(48, segment)), n),
        # * lt stays explicit: a literal k on the left must not reflect
        when(lt(k, V.obj_ay), [put('visible', 1, n)], else_=[put('visible', 0, n)]) if k < 7 else [],
    ]


# loc_33DC8: a ridden pulley dips 2 a tick to rest + 8 for 4 ticks, holds 12 & winds in 4 a tick to 0; a free one eases
# 2 a tick back to rest; frame 4 alternates w/ 0 while it moves. sub_33FEA hangs (ext + $18) / $30 rope segments
# from (x - $C, y - 8) toward the handle in (-$18, +$30) steps (mirrored when flipped), the last being the handle
def _machinery_motion(c, kinds=None):
    ridden = [
        when(get('state').eq(0), [when(get('timer') > 0, [
            put('timer', get('timer') - 4), when(get('timer') < 0, [put('timer', 0)]),
        ])], else_=[
            put('state', get('state') - 1),
            when(~(get('state') < 12), [when(get('timer') < _rest_of(get('subtype')) + 8, [
                put('timer', get('timer') + 2),
            ])]),
        ]),
    ]
    free = [
        when(get('timer') < _rest_of(get('subtype')), [put('timer', get('timer') + 2)]),
        when(get('timer') > _rest_of(get('subtype')), [put('timer', get('timer') - 2)]),
    ]
    ridden_by = V.mgz_pulley.eq(V.obj_i + 8)
    if characters_live(c['view']):
        ridden_by = ridden_by | (V.s3k_sidekick.eq(1) & P2.mgz_pulley.eq(V.obj_i + 8))
    return [c['onKind']('pulley', [
        V.obj_ax.set(get('timer')),
        when(ridden_by, ridden, else_=free),
        when(~get('timer').eq(V.obj_ax), [put('frame', 4 * get('frame').eq(0))], else_=[put('frame', 0)]),
        # obj_ay is the whole segment count, obj_ax the remainder that shifts them all
        V.obj_ay.set(floor((get('timer') + 24) / 48)), V.obj_ax.set((get('timer') + 24) % 48),
        *(_rope_segment(k) for k in range(8)),
    ])]


# sub_33E82: a handle within 12 px on both axes takes a sonic moving toward the pulley's side (x_vel < 0, > 0 flipped)
# after the regrab cooldown; he faces & hangs from it. adaptation: the window is s3's for y_radius $13 (centre 19 px
# up), so it tests his centre raised by the difference from collision_radius (the hang still pins the centre)
# * adaptation: an airborne sonic grabs from either direction, since the port's jump & boost make a jump from the
# platform under act 2's first handle the obvious approach; on the ground s3's direction rule stands
# * no grab under a giant ring's hold: its award frees the rider mid contact pass, w/ this handle's window still on him
def _pulley_grab(c):
    can_grab = all_(
        V.mgz_pulley.eq(0), V.obj_controlled.eq(0), get('cooldown').eq(0), ~V.hurt_active, V.deaths.eq(V.deaths_before),
        V.s3k_ring_hold.eq(0), ~V.grounded | (V.vx * get('flip') < 0),
    )

    # the handle's y offset w/ sonic's centre raised to s3's
    def raised():
        return V.obj_ay - (19 - V.collision_radius)

    in_window = all_(~(V.obj_ax < -12), V.obj_ax < 12, ~(raised() < -12), raised() < 12)
    return c['onKind']('pulley', [
        when(can_grab, [
            V.obj_ax.set(V.player_x - (get('x') - get('flip') * (38 + get('timer') / 2))),
            V.obj_ay.set(c['wdy'](get('y') - 46 - get('timer') - V.player_y)),
            when(in_window, [
                *reset_air_moves(),
                V.mgz_pulley.set(V.obj_i + 8), put('state', 16), V.obj_controlled.set(1),
                V.player_x.set(V.player_x - V.obj_ax), V.player_y.set(V.player_y + V.obj_ay),
                V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0),
                V.obj_standing.set(0), V.facing.set(get('flip')), V.player_pose.set('fall'),
                V.edge_z.set(0), V.z_prev.set(held('jump')), broadcast('sfx_pulley_grab'),
            ]),
        ]),
    ])


# sub_34484: standing on a top records the side sonic came from (state 2 left, 3 right); crossing its centre
# within 16 px mounts him on it (state 4), his ground speed & x sub-pixel carrying into the lean (the pin moves his
# x word only)
def _top_mount(c):
    free = all_(V.mgz_top.eq(0), get('state') < 4, V.obj_controlled.eq(0), ~V.hurt_active, V.deaths.eq(V.deaths_before))
    return c['onKind']('top', [
        when(free, [
            when(all_(V.obj_standing.eq(V.obj_i), V.grounded), [
                when(get('state').eq(0), [put('state', 2), when(V.player_x > get('x'), [put('state', 3)])]),
                V.obj_ax.set(V.player_x - get('x')), when(get('state').eq(3), [V.obj_ax.set(V.obj_ax + 15)]),
                when(all_(~(V.obj_ax < 0), V.obj_ax < 16), [
                    put('state', 4), put('is_solid', 0), put('is_platform', 0), V.mgz_top.set(V.obj_i),
                    V.mgz_top_lean.set(V.ground_speed), V.mgz_top_skid.set(0), V.mgz_top_face.set(V.facing),
                    V.obj_controlled.set(1), V.mgz_top_sub.set(V.player_x % 1), V.player_x.set(get('x')),
                    V.obj_standing.set(0), V.grounded.set(0), V.edge_z.set(0), V.z_prev.set(held('jump')),
                    when(P2.obj_standing.eq(V.obj_i), [P2.obj_standing.set(0), P2.grounded.set(0)])
                    if characters_live(c['view']) else [],
                ]),
            ], else_=[put('state', 0)]),
        ]),
    ])


# sub_33CAC: sonic grounded on a vertical wall ((angle & $7F) = $40), within y_radius + $24 across & 0..31 px under
# the loop's top, running down it, is taken at the phase of his side (left $80, right 0) w/ anim 0 (the run pose)
def _loop_take(c):
    on_wall = all_(
        V.mgz_twist.eq(0), V.obj_controlled.eq(0), V.grounded, abs_(V.surface_angle).eq(90), V.vy < 0, ~V.hurt_active,
        V.deaths.eq(V.deaths_before),
        abs_(V.obj_player_dx) < V.collision_radius + 36, ~(V.obj_player_dy < 0), V.obj_player_dy < 32,
    )
    return c['onKind']('twisting-loop', [
        when(on_wall, [
            V.mgz_twist.set(V.obj_i), put('timer', V.obj_player_dy), put('state', 0),
            when(V.player_x < get('x'), [put('state', 128)]),
            put('vy', abs_(V.ground_speed)), put('vx', 0), V.obj_controlled.set(1), V.obj_standing.set(0),
            V.edge_z.set(0), V.z_prev.set(held('jump')), V.player_pose.set('run'),
        ]),
    ])


def _machinery_contact(c):
    return [_pulley_grab(c), _top_mount(c), _loop_take(c)]


# cpu tails contact for marble garden's pulleys & twisting loops (spinning tops stay p1-only, matching s3k)
def _machinery_contact_p2(c):
    can_pulley = all_(
        V.s3k_sidekick.eq(1), V.mgz_pulley.eq(0), V.obj_controlled.eq(0), ~(V.stage_ticks < get('vy')),
        ~V.hurt_active, V.s3k_ring_hold.eq(0), ~V.grounded | (V.vx * get('flip') < 0),
    )

    def raised():
        return V.obj_ay - (19 - V.collision_radius)

    in_window = all_(~(V.obj_ax < -12), V.obj_ax < 12, ~(raised() < -12), raised() < 12)
    pulley = c['onKind']('pulley', [when(can_pulley, [
        V.obj_ax.set(V.player_x - (get('x') - get('flip') * (38 + get('timer') / 2))),
        V.obj_ay.set(c['wdy'](get('y') - 46 - get('timer') - V.player_y)),
        when(in_window, [
            *reset_air_moves(), call('s3k_char_clear'),
            V.mgz_pulley.set(V.obj_i + 8),
            when(~V.s3k_p1_mgz_pulley.eq(V.obj_i + 8), [put('state', 16)]),
            V.obj_controlled.set(1), V.player_x.set(V.player_x - V.obj_ax), V.player_y.set(V.player_y + V.obj_ay),
            V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0),
            V.obj_standing.set(0), V.facing.set(get('flip')), V.player_pose.set('fall'),
            V.edge_z.set(0), V.z_prev.set(held('jump')), broadcast('sfx_pulley_grab'),
            call('s3k_player_pose_update'),
        ]),
    ])])
    on_wall = all_(
        V.s3k_sidekick.eq(1), V.mgz_twist.eq(0), V.obj_controlled.eq(0), V.grounded, abs_(V.surface_angle).eq(90),
        V.vy < 0, ~V.hurt_active, abs_(V.obj_player_dx) < V.collision_radius + 36, ~(V.obj_player_dy < 0),
        V.obj_player_dy < 32,
    )
    loop = c['onKind']('twisting-loop', [when(on_wall, [
        call('s3k_char_clear'), V.mgz_twist.set(V.obj_i), V.mgz_p2_twist_offset.set(V.obj_player_dy),
        V.mgz_p2_twist_phase.set(128 * (V.player_x < get('x'))), V.mgz_p2_twist_speed.set(abs_(V.ground_speed)),
        V.mgz_p2_twist_jump.set(0), V.obj_controlled.set(1), V.obj_standing.set(0),
        V.edge_z.set(0), V.z_prev.set(held('jump')), V.player_pose.set('run'), call('s3k_player_pose_update'),
    ])])
    return [pulley, loop]


def _after_window(c):
    top_tick = call('mgz_top_tick')
    if not characters_live(c['view']):
        return top_tick
    return [top_tick, when(~(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)), _reset_partner(c))]


# the pulley & loop hold sonic in their own poses (a top rider runs in his own, machinery.py rider_look);
# presentation.py draws each role the zone polish catalog holds. the twirl's cell follows theta as byte_331B8 does
# ((-(theta - $40)) & $FF over the turn), set through its pose clock
def _poses(c):
    chars = characters_live(c['view'])

    def twirl_pose(offset, phase, jump):
        theta = floor(offset * 0x155 / 256) + phase
        turn = (64 - theta % 256) % 256
        cell = floor(turn * TWIRL_CELLS / 256)
        return when(jump.eq(0), [
            *hold_pose('twirl', V.mgz_twist, V.facing, V.player_x, V.player_y),
            V.obj_previous_pose.set('twirl'), V.obj_previous_pose_object.set(V.mgz_twist),
            V.obj_player_pose_ticks.set(cell * TWIRL_TICKS - 1),
        ])

    # pulley frame 6 places the ring centre at (12, 40) in the image, relative to its (18, 24) pivot
    handle = V.mgz_pulley
    face = get('flip', handle)
    grip_x = get('x', handle) - 6 * face
    grip_y = V.player_y + c['wdy'](get('y', handle) - 16 - V.player_y)
    p1_twirl = twirl_pose(get('timer', V.mgz_twist), get('state', V.mgz_twist), get('vx', V.mgz_twist))
    twirl = when(V.s3k_p2_pass, [twirl_pose(V.mgz_p2_twist_offset, V.mgz_p2_twist_phase, V.mgz_p2_twist_jump)],
                 else_=[p1_twirl]) if chars else p1_twirl
    return [
        when(handle > 0, hold_pose('hang', handle, face, grip_x, grip_y)),
        when(V.mgz_twist > 0, [twirl]),
    ]


# the marble garden object descriptor's carriers family: frozen rows, a pulley followed by its 7 rope rows & handle, a
# top launcher by its top (subtype 1); tops, launchers & pulleys are retained since their state integrates over time
# detail: zones/marble-garden/docs/NOTES.md#carriers
carriers = {
    'kinds': {80: 'twisting-loop', 90: 'pulley', 91: 'top', 92: 'top-launcher'},
    # Obj_MGZTwistingLoop is an invisible trigger
    'invisible': ['twisting-loop'],
    # a top is SolidObjectFull until ridden (the mount clears its class columns, which stay clear while it is ridden or
    # falls, and a reload restores them); the launcher is only its top's seat
    'solidKinds': ['top'],
    # the kind machineryMotion moves (objects.py gates the zone's machinery motion on it); the tops move in mgz_top_tick
    'motionKinds': ['pulley'],
    'initRow': _init_row,
    'childRows': _child_rows,
    'retained': _retained,
    'homeResets': _home_resets,
    'resetTail': _reset_partner,
    'respawnTail': _respawn_tail,
    'machineryMotion': _machinery_motion,
    # the tops move once a tick by row number, before the standing carry reads their deltas
    'afterWindow': _after_window,
    'machineryContact': _machinery_contact,
    'machineryContactP2': _machinery_contact_p2,
    'poses': _poses,
}
