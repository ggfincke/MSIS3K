# zones/carnival-night/objects/carriers.py
# the carriers family: cylinders (the barrel of doom), the cannon, spiral tubes, wire cages, barber poles & giant wheels

from engine.core.tables import read_table
from engine.core.blocks import L, V, add, broadcast, call, floor, list_, when
from engine.player.assist import CARRY
from engine.player.characters import MODE, P2, characters_live
from engine.objects.kinds import in_source_range, source_range_offset, twist_index, zone_kinds
from engine.objects.rows import abs_, all_, any_, get, put
from engine.objects.runtime import hold_pose
from zones.carnival_night.objects.common import cos_b, level_frame, port_y, sin_b, sine_declaration, source_y

# ---- source tables (sonic3k.asm at the skdisasm pin) ----

# word_320E2: the barrel's y_vel cap by subtype bits 4-6 (($3E) = word_320E2[(subtype >> 3) & $E])
CYLINDER_CAPS = read_table('zones/carnival-night/assets/tables/objects-carriers.json', 'CYLINDER_CAPS', list, 8)
# off_33320: the spiral tube's exit paths, each three waypoints (source x, y); sub_33272 snaps to the first & runs to
# the others at $C00
TUBE_PATHS = read_table('zones/carnival-night/assets/tables/objects-carriers.json', 'TUBE_PATHS', list, 4)
assert all(a[0] == b[0] or a[1] == b[1] for path in TUBE_PATHS for a, b in zip(path, path[1:]))
# RawAni_33AC6: the wire cage rider's mapping frame by (-(angle + $40) & $FF) / $B (the polish wireCage cells)
CAGE_FRAMES = read_table('zones/carnival-night/assets/tables/objects-carriers.json', 'CAGE_FRAMES', list, 24)
# the barrel cue's ticks left (a carrier scalar, shown by presentation.py menuExtras) & its once-a-session seen flag
# * the flag is declared apart (machinery.py), so a reset never clears it; CYLINDER_CUE_TICKS is how long the cue shows
CYLINDER_CUE = 'cnz_cyl_cue'
CYLINDER_CUE_SEEN = 'cnz_cyl_cue_seen'
CYLINDER_CUE_TICKS = 240
# the carrier scalars (0 none, else the carrier's row) & their state, in declaration order (machinery.py declares them)
CARRIER_SCALARS = [
    'cnz_cylinder', 'cnz_cyl_angle', 'cnz_cyl_offset', 'cnz_cyl_fresh', CYLINDER_CUE,
    'cnz_cannon', 'cnz_cannon_phase', 'cnz_cannon_wait',
    'cnz_tube', 'cnz_tube_phase', 'cnz_tube_angle', 'cnz_tube_count', 'cnz_tube_at', 'cnz_tube_left',
    'cnz_cage', 'cnz_cage_angle', 'cnz_cage_slow',
    'cnz_pole', 'cnz_pole_pos', 'cnz_pole_mid', 'cnz_pole_turn',
    'cnz_carry_w',
]
# the giant wheel's stick_to_convex scalar (index.py's physics descriptor, engine/player/collision.py stickToConvex)
STICK_FLAG = 'cnz_stick_to_convex'
# the cannon's launch puff's effect state (Obj_FireShield_Dissipate, Map_Explosion), drawn by objects.py's state kinds
CANNON_PUFF = 6
# Obj_CNZCylinder's cmpi.w #$17E0,x_pos(a0): the act 2 barrel a playable knuckles never meets
KNUCKLES_GONE_X = 0x17E0


# an integer's arithmetic shift right (asr), as floor division
def _asr(n, bits):
    return floor(n / (1 << bits))


def _alive():
    return all_(~V.hurt_active, V.deaths.eq(V.deaths_before))


def _free_z():
    return [V.edge_z.set(0), V.z_prev.set(V.s3k_held_jump)]


def _carried():
    return any_(V.cnz_cylinder > 0, (V.cnz_cannon > 0) & (V.cnz_cannon_phase < 3), V.cnz_tube > 0, V.cnz_cage > 0,
                V.cnz_pole > 0)


def _free():
    return all_(V.obj_controlled.eq(0), ~_carried(), _alive())


# ---- rows ----

def _init_row(row, o, act=None, **_):
    kind = row['kind']
    # SolidObjectFull d1 $2B (half width $20), d2 $20; the square orbits' side ($44) starts at ((subtype & $F) - $A) & 3
    if kind == 'cylinder':
        row.update(width=0x20, top=0x20)
        if 9 <= (o['subtype'] & 15) <= 12:
            row['state'] = ((o['subtype'] & 15) - 0xA) & 3
    # SolidObjectTop d1 $10, d3 $29; the barrel starts up (sub2_mapframe 4)
    if kind == 'cannon':
        row.update(width=0x10, top=0x29, frame=4)
    # Obj_Door: byte_30E18's cnz box for subtype 1, byte_30FCE's for the horizontal ($80) door
    if kind in ('door', 'door-horizontal'):
        zone_kinds['door']['init'](row, o)
    if kind in ('spiral-tube', 'giant-wheel', 'barber-pole', 'wire-cage'):
        row.update(width=0x60, top=0x60)
    if kind == 'wire-cage':
        row['contactHeight'] = o['subtype'] * 8


# frozen: the cannon's two light rows (its base's palB & palC colours, intake_carriers.py), drawn over it
def _child_rows(row, o, act, *, rows, **_):
    if row['kind'] == 'cannon':
        parent = len(rows)
        for k, suffix in enumerate(['b', 'c']):
            rows.append({**row, 'kind': 'cannon-light-' + suffix, 'parent': parent, 'subtype': k, 'frame': 0, 'width': 8,
                         'top': 8})


def _declarations_after_springs(c):
    live = c['live']
    return [
        sine_declaration(),
        *([list_('cnz_cylinder_cap', [cap / 256 for cap in CYLINDER_CAPS])] if live('cylinder') else []),
        *([list_('cnz_tube_x', [x for path in TUBE_PATHS for x, _ in path]),
           list_('cnz_tube_y', [port_y(y) for path in TUBE_PATHS for _, y in path])] if live('spiral-tube') else []),
        *([list_('cnz_cage_frames', [frame - 0x6C for frame in CAGE_FRAMES])] if live('wire-cage') else []),
    ]


# a reloaded cylinder's or cannon's angle restarts at 0, as its object's does (Obj_CNZCannon's init: upright, and
# it sweeps right first); Obj_CNZCylinder's init deletes the one at x $17E0 in the knuckles mode (Player_mode 3)
# detail: NOTES.md#carriers
def _home_resets(c):
    live = c['live']
    gone = [n for n, row in enumerate(c['rows'], 1) if row['kind'] == 'cylinder' and row['x'] == KNUCKLES_GONE_X]
    knuckles = V.s3k_character.eq(MODE['knuckles']) if characters_live(c['view']) else None
    deleted = [when(V.obj_i.eq(n) & knuckles, [put('active', 0)]) for n in gone] if knuckles is not None else []
    return [
        when(c['rowIs']('cylinder'), [put('range', 0), *deleted]) if live('cylinder') else [],
        # only a cannon that has swept is written, so one never used keeps its row as loaded
        when(c['rowIs']('cannon') & ~get('range').eq(0), [put('range', 0)]) if live('cannon') else [],
    ]


def _free_p2():
    return all_(V.obj_controlled.eq(0), ~_carried(), ~V.hurt_active)


# clear cpu tails's carrier state outside the player-2 swap on reset, respawn or exit from mode 1
def _reset_partner(c):
    if not characters_live(c['view']):
        return []
    return [
        when(all_(P2.cnz_cannon > 0, ~V.cnz_cannon.eq(P2.cnz_cannon), get('state', P2.cnz_cannon).eq(1)), [
            put('state', 3, P2.cnz_cannon),
        ]) if c['live']('cannon') else [],
        when((P2.cnz_cage > 0) | (P2.cnz_pole > 0), [P2.s3k_player_priority.set(0)]),
        P2.s3k_player_hold.set(0), P2.obj_controlled.set(0),
        *(P2[id].set(0) for id in CARRIER_SCALARS),
        P2.cnz_vacuum.set(0), P2.cnz_vacuum_timer.set(0),
        P2.cnz_fan.set(0), P2.cnz_fan_family.set(0), P2.cnz_fan_family_previous.set(0),
        P2.obj_player_pose.set(''), P2.obj_player_pose_object.set(0), P2.obj_player_pose_ticks.set(0),
    ]


def _partner_left(c):
    if not characters_live(c['view']):
        return []
    return [when(~(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)), _reset_partner(c))]


# a death reloads the level, so a cannon that is not at rest w/ its angle 0 comes back so: a respawn while one held
# sonic (state 1, written each held tick) would else leave it sweeping, not solid & never entered again
# detail: NOTES.md#carriers
def _respawn_tail(c):
    cannons = [n for n, row in enumerate(c['rows'], 1) if row['kind'] == 'cannon']
    return [
        *[when((get('state', n) > 0) | ~get('range', n).eq(0), [
            put('state', 0, n), put('frame', 4, n), put('timer', 0, n), put('range', 0, n),
        ]) for n in cannons],
        *_reset_partner(c),
    ]


# ---- motion ----

# sub_321E2's barrel (subtype nibble 0, loc_32208): a growing standing mask while slow (|y_vel| < $200) & within $40 of
# home pushes it $400 down (capped at word_320E2's); it springs home $20 a tick (+$10 rising, +$20 w/ down held falling,
# mirrored below home w/ up), stopping at home under $80. timer = offset below home, vy = y_vel (source px, y down)
# * adaptation (s3air): at home a rider's held down (or up) nudges it $20 a tick in place of the slow stop, so a held
# pump starts a barrel at rest, where the rom does nothing until it moves
def _barrel(chars):
    riding = V.cnz_cylinder.eq(V.obj_i) | V.obj_standing.eq(V.obj_i)
    cap = L.cnz_cylinder_cap[floor(get('subtype') / 16) % 8 + 1]
    off = floor(get('timer'))
    down, up = V.cnz_cylinder.eq(V.obj_i) & V.s3k_held_down, V.cnz_cylinder.eq(V.obj_i) & V.s3k_held_up
    weight = add(0, riding)
    if chars:
        seated = V.s3k_sidekick.eq(1) & P2.cnz_cylinder.eq(V.obj_i)
        standing = V.s3k_sidekick.eq(1) & P2.obj_standing.eq(V.obj_i)
        weight = weight + 2 * (seated | standing)
        down = down | (seated & V.s3k_cpu_held_down)
        up = up | (seated & V.s3k_cpu_held_up)
    return [
        V.cnz_carry_w.set(weight),
        when(~V.cnz_carry_w.eq(get('state')), [
            when(V.cnz_carry_w > get('state'), [
                when(all_(abs_(get('vy')) < 2, ~(off < -0x40), off < 0x40), [
                    put('vy', get('vy') + 4), when(~(cap > get('vy')), [put('vy', cap)]),
                ]),
            ]),
            put('state', V.cnz_carry_w),
        ]),
        put('timer', get('timer') + get('vy')),
        when(off.eq(0), [
            when(down, [put('vy', get('vy') + 0.125)], else_=[when(up, [put('vy', get('vy') - 0.125)], else_=[
                when(abs_(get('vy')) < 0.5, [put('vy', 0)]),
            ])]),
        ], else_=[when(off < 0, [
            when(cap > get('vy'), [
                put('vy', get('vy') + 0.125),
                when(get('vy') < 0, [put('vy', get('vy') + 0.0625)], else_=[when(down, [put('vy', get('vy') + 0.125)])]),
            ]),
        ], else_=[
            when(0 - cap < get('vy'), [
                put('vy', get('vy') - 0.125),
                when(~(get('vy') < 0), [put('vy', get('vy') - 0.0625)], else_=[when(up, [put('vy', get('vy') - 0.125)])]),
            ]),
        ])]),
        put('y', get('origin_y') - floor(get('timer'))),
    ]


# loc_322F0..loc_323CE: x (1-4) or y (5-8) = home + sin(angle) >> 3, >> 2, (>> 2) * 3/2 or >> 1; loc_323EC (9-C): the
# angle sweeps $80-$FF along one side of a 64 px square, each wrap turning to the next side ($44, the row's state, up
# for $46 >= 0, down below); range holds the angle word, which $46 = (subtype & $F0) << 2 (negated x-flipped) steps
def _sweeps():
    mode = get('subtype') % 16
    step = floor(get('subtype') / 16) * 64 * get('flip')
    angle = floor(get('range') / 256)
    s = sin_b(angle)

    def offset(k):
        if k == 3:
            return _asr(s, 2) + _asr(_asr(s, 2), 1)
        return _asr(s, {1: 3, 2: 2, 4: 1}[k])

    sweeps = [
        when(mode.eq(k), [put('x', get('origin_x') + offset(k))]) for k in (1, 2, 3, 4)
    ] + [
        when(mode.eq(k + 4), [put('y', get('origin_y') - offset(k))]) for k in (1, 2, 3, 4)
    ]
    c8 = _asr(cos_b(angle), 3)
    side = get('state')
    square = when(mode > 8, [
        put('range', (get('range') + step) % 65536),
        when(floor(get('range') / 256) < 0x80, [
            put('range', get('range') + 0x8000),
            when(step < 0, [put('state', (get('state') + 3) % 4)], else_=[put('state', (get('state') + 1) % 4)]),
        ]),
        when(side.eq(0), [put('x', get('origin_x') + c8), put('y', get('origin_y') + 0x20)]),
        when(side.eq(1), [put('y', get('origin_y') - c8), put('x', get('origin_x') + 0x20)]),
        when(side.eq(2), [put('x', get('origin_x') - c8), put('y', get('origin_y') - 0x20)]),
        when(side.eq(3), [put('y', get('origin_y') + c8), put('x', get('origin_x') - 0x20)]),
    ])
    return [
        when((mode > 0) & (mode < 9), [*sweeps, put('range', (get('range') + step) % 65536)]),
        square,
    ]


# sub_321E2, then a stander's capture (sub_324C0's first branch: object_control 3, every speed cleared, his side &
# distance kept); the spin runs in rowEach
def _cylinder_motion(c):
    capture = all_(V.obj_standing.eq(V.obj_i), V.grounded, V.cnz_cylinder.eq(0), _free())
    return c['onKind']('cylinder', [
        when((get('subtype') % 16).eq(0), _barrel(characters_live(c['view'])), else_=_sweeps()),
        when(capture, [
            V.cnz_cylinder.set(V.obj_i), V.cnz_cyl_fresh.set(1),
            V.cnz_cyl_angle.set(128 * (V.player_x < get('x'))), V.cnz_cyl_offset.set(floor(abs_(V.player_x - get('x'))) % 256),
            V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0), *_free_z(),
            # the first catch of a barrel shows the pump cue (port adaptation, presentation.py menuExtras)
            when((get('subtype') % 16).eq(0) & V[CYLINDER_CUE_SEEN].eq(0), [
                V[CYLINDER_CUE].set(CYLINDER_CUE_TICKS), V[CYLINDER_CUE_SEEN].set(1),
            ]),
        ]),
    ])


# sub_3192C: state 1 sweeps the barrel (sub2_mapframe = (sin(angle) + $120) >> 6, angle 2 a tick, sfx_CannonTurn on frame
# counter & $1F 0); 2 counts $36 down to 3, puffing the trail (loc_31984) when frame counter & 3 is 0; 3 sweeps until
# the barrel stands (frame 4). light rows take the stage clock's palB & palC phases (render sees stage_ticks + 1)
def _cannon_motion(c):
    sweep = [
        put('frame', floor((sin_b(get('range')) + 0x120) / 64)), put('range', (get('range') + 2) % 256),
    ]
    puff = when((level_frame() % 4).eq(0), [V.obj_effect_type.set(CANNON_PUFF), call('s3k_spawn_effect')])
    return [
        c['onKind']('cannon', [
            # only a still cannon is solid (sub_3192C's SolidObjectTop runs at $34 0)
            put('is_platform', add(0, get('state').eq(0))),
            when(get('state').eq(1), [*sweep, when((level_frame() % 32).eq(0), [broadcast('sfx_cannon_turn')])]),
            when(get('state').eq(2), [put('timer', get('timer') - 1), when(get('timer') < 0, [put('state', 3)]), puff]),
            when(get('state').eq(3), [*sweep, when(get('frame').eq(4), [put('state', 0)])]),
        ]),
        c['onKind']('cannon-light-b', [put('frame', (V.stage_ticks + 1) % 30)]),
        c['onKind']('cannon-light-c', [put('frame', floor((V.stage_ticks + 1) / 3) % 16)]),
    ]


# loc_3385E's hum: every 64th frame a cage within the screen's $1C0 px band (from $40 left of the native camera's left
# edge) plays sfx_WaveHover for sonic within $40 of its span
# * adaptation (s3air): the rom tests Player_2's y there (lost for sonic alone); this tests sonic's. the cage's regrab
# wait (timer, 1(a2)) counts down here
def _cage_motion(c):
    span = get('subtype') * 8
    return c['onKind']('wire-cage', [
        when(get('timer') > 0, [when(~V.cnz_cage.eq(V.obj_i), [put('timer', get('timer') - 1)])]),
        when(all_((level_frame() % 64).eq(0), ~(get('x') - (V.camera_native_x - 0xA0) + 0x40 < 0),
                  get('x') - (V.camera_native_x - 0xA0) + 0x40 < 0x1C0,
                  ~(source_y() + get('y') + span + 0x40 < 0), source_y() + get('y') + span + 0x40 < 2 * span + 0x80), [
            broadcast('sfx_wave_hover'),
        ]),
    ])


# loc_32188's spin: each cylinder's anim_frame_timer steps its frame on its load tick & every 2nd after, while
# Sprite_OnScreen_Test2 keeps its home x ($2E) in the source range (in_source_range); outside it rests at frame 0 w/ a
# fresh timer, as the source deletes & reloads it. cooldown (counted down first) holds timer + 1: 0 steps & sets 2
def _cylinder_spin(c):
    view = c['view']
    return c['onKind']('cylinder', [
        when(in_source_range(view, source_range_offset(view, get('home_x'))), [
            when(get('cooldown').eq(0), [put('frame', (get('frame') + 1) % 4), put('cooldown', 2)]),
        ], else_=[put('frame', 0), put('cooldown', 0)]),
    ])


def _row_each(c):
    return _cylinder_spin(c) if c['live']('cylinder') else []


def _machinery_motion(c, kinds=None):
    live = c['live']
    return [
        _cylinder_motion(c) if live('cylinder') else [],
        _cannon_motion(c) if live('cannon') else [],
        _cage_motion(c) if live('wire-cage') else [],
        zone_kinds['door']['motion'](c) if live('door') or live('door-horizontal') else [],
    ]


# loc_31984's puff: Obj_FireShield_Dissipate 24 px above the cannon's centre, moving out along the barrel at (cos, sin)
# << 3 of (sub2_mapframe << 4) + $80 (MoveSprite2, no gravity) from its creation tick; its Map_Explosion frames are
# counted in timer as the explosions' are
def _spawn_effect_tail(c):
    if not c['live']('cannon'):
        return []
    slot = V.obj_projectile_slot
    angle = (get('frame') * 16 + 0x80) % 256

    def at(name, value):
        return put(name, value, slot)

    return [when(V.obj_effect_type.eq(CANNON_PUFF), [
        at('y', get('y') + 0x18), at('vx', cos_b(angle) / 32), at('vy', 0 - sin_b(angle) / 32), at('timer', 16),
        at('frame', 1),
        # a slot that already ticked this frame takes its creation tick's move here
        when(slot < V.obj_i, [
            at('x', get('x', slot) + get('vx', slot)), at('y', get('y', slot) + get('vy', slot)), at('timer', 15),
        ]),
    ])]


def _projectile_tail(c):
    if not c['live']('cannon'):
        return []
    return [when(get('state').eq(CANNON_PUFF), [put('frame', 1 + floor((16 - get('timer')) / 4))])]


# ---- contacts (the captures that take sonic off physics; s3k_controlled_tick runs the rides, machinery.py) ----

# sub_319F4 state 0: standing on the cannon's top (SolidObjectTop) takes sonic at its x, curled & airborne, under
# object_control $81 behind it (priority $380); its state 1 sinks him into the barrel
def _cannon_capture(c):
    return c['onKind']('cannon', [when(all_(V.obj_standing.eq(V.obj_i), V.cnz_cannon.eq(0), _free()), [
        V.cnz_cannon.set(V.obj_i), V.cnz_cannon_phase.set(1), V.player_x.set(get('x')), V.vx.set(0), V.vy.set(0),
        V.ground_speed.set(0), V.grounded.set(0), V.obj_standing.set(0), V.rolling.set(1), V.player_pose.set('jump'),
        *_free_z(),
    ])])


# loc_33102: sonic in the tube's mouth (x - tx + $40 in 0..$7F, y - ty + $10 in 0..$1F, source y down) & free: object
# control $81, curled at ground_vel $800, at the mouth's side $30 px out (angle $80 left of centre, 0 right) on its y,
# w/ sfx_Roll
def _tube_capture(c):
    dx = V.player_x - get('x') + 0x40
    dy = source_y() + get('y') + 0x10
    return c['onKind']('spiral-tube', [when(all_(V.cnz_tube.eq(0), _free(), ~(dx < 0), dx < 0x80, ~(dy < 0), dy < 0x20), [
        V.cnz_tube.set(V.obj_i), V.cnz_tube_phase.set(1), V.cnz_tube_angle.set(128 * (dx < 0x40)),
        V.player_x.set(get('x') + 0x30 - 0x60 * (dx < 0x40)), V.player_y.set(port_y(0 - get('y'))),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(8), V.grounded.set(0), V.obj_standing.set(0), V.rolling.set(1),
        V.player_pose.set('jump'), *_free_z(), broadcast('sfx_roll'),
    ])])


# loc_338D8: sonic within y_radius + $44 of the cage's x & in its span (y - cy + $38 in 0..$39, $38 = subtype * 8),
# wait out & free: pushed to $10 into the span, he rides it (sub_33C34, landing if airborne) at angle $80 left of centre
# or 0 right, facing right; airborne he hangs (1(a2) = 1, object_control bit 0), grounded he runs it
# * adaptation: the source's airborne capture w/ a sloped angle(a1) (never airborne in the port) runs it at $400 or more
def _cage_capture(c):
    reach = 19 + 0x44
    dx = V.player_x - get('x') + reach
    rel = source_y() + get('y') + get('subtype') * 8
    return c['onKind']('wire-cage', [when(all_(V.cnz_cage.eq(0), get('timer').eq(0), _free(), ~(dx < 0), dx < 2 * reach,
                                               ~(rel < 0), rel < get('subtype') * 16), [
        when(rel < 0x10, [V.player_y.change(rel - 0x10)]),
        V.cnz_cage.set(V.obj_i), V.cnz_cage_slow.set(add(0, ~V.grounded)), V.cnz_cage_angle.set(128 * (V.player_x < get('x'))),
        when(~V.grounded, [V.ground_speed.set(0)]),
        V.vx.set(0), V.vy.set(0), V.grounded.set(1), V.rolling.set(0), V.obj_standing.set(0), V.facing.set(1), *_free_z(),
    ])])


# sub_33392 (subtype 0, the pole runs down-right) & sub_335C4 (subtype 1, down-left): sonic's feet within $10 under its
# line, free or on a pole of its subtype (the chain's handoff) & not rising -> he stands on it (sub_337D8), w/ _pos & _mid
# detail: zones/carnival-night/docs/NOTES.md#_pole_capture
def _pole_capture(c):
    xr = 9 - 2 * V.rolling
    yr = 19 - 5 * V.rolling
    # the source's word positions (a handoff's feet sit exactly on the next pole's line)
    feet = floor(source_y()) + yr + get('y')
    right_d = floor(V.player_x) - xr - get('x') + 0x40
    left_d = floor(V.player_x) + xr - get('x') + 0x60
    right_on = all_(~(right_d < 0), right_d < 0xA0, ~(feet - (right_d - 0x61) < 0), feet - (right_d - 0x61) < 0x10)
    left_on = all_(~(left_d < 0), left_d < 0xA0, ~(feet + (left_d - 0x3E) < 0), feet + (left_d - 0x3E) < 0x10)
    # loc_3342A / loc_3365A: riding a pole of this subtype, this one takes him over its middle $80 (d - $10 in 0..$7F)
    chained = all_(V.cnz_pole > 0, ~V.cnz_pole.eq(V.obj_i), get('subtype', V.cnz_pole).eq(get('subtype')), _alive())
    inner = any_(V.cnz_pole.eq(0), all_(~(right_d - 0x10 < 0), right_d - 0x10 < 0x80))
    inner_left = any_(V.cnz_pole.eq(0), all_(~(left_d - 0x10 < 0), left_d - 0x10 < 0x80))
    # the middle starts $18 in & spans $70, or $20 & $60 for a handoff
    mid = any_(all_(V.cnz_pole.eq(0), ~(V.cnz_pole_pos - 0x18 < 0), V.cnz_pole_pos - 0x18 < 0x70),
               all_(V.cnz_pole > 0, ~(V.cnz_pole_pos - 0x20 < 0), V.cnz_pole_pos - 0x20 < 0x60))
    board = [
        V.cnz_pole_mid.set(add(0, mid)), V.cnz_pole.set(V.obj_i), V.cnz_pole_turn.set(0),
        when(~V.grounded, [V.ground_speed.set(V.vx), V.vy.set(0)]),
        V.grounded.set(1), V.obj_standing.set(0), V.rolling.set(0),
    ]
    can = all_(any_(all_(V.cnz_pole.eq(0), _free()), chained), V.grounded | ~(V.vy > 0))
    return c['onKind']('barber-pole', [when(can, [
        when(get('subtype').eq(0), [when(all_(right_on, inner), [
            V.cnz_pole_pos.set(V.player_x - get('x') + 0x40), *board,
        ])], else_=[when(all_(left_on, inner_left), [
            V.cnz_pole_pos.set(V.player_x - get('x') + 0x60), *board,
        ])]),
    ])])


# sub_328E8 through the engine's giant wheel (engine/objects/kinds.py zone_kinds['giant-wheel'])
# * adaptation (s3air): airborne inside the square clears stick_to_convex too (the rom clears only its latch, so a
# fall off the wheel leaks the flag across the act until a jump)
def _wheel_contact(c):
    inside = all_(~(V.player_x < get('x') - 0x60), V.player_x < get('x') + 0x60,
                  V.player_y > get('y') - 0x60, ~(V.player_y > get('y') + 0x60))
    return [
        zone_kinds['giant-wheel']['contact'](c, STICK_FLAG),
        c['onKind']('giant-wheel', [when(inside & ~V.grounded, [V[STICK_FLAG].set(0)])]),
    ]


def _machinery_contact(c):
    live = c['live']
    return [
        _cannon_capture(c) if live('cannon') else [],
        _tube_capture(c) if live('spiral-tube') else [],
        _cage_capture(c) if live('wire-cage') else [],
        _pole_capture(c) if live('barber-pole') else [],
        _wheel_contact(c) if live('giant-wheel') else [],
    ]


# cpu tails contact for carnival night's cylinders, cannons, spiral tubes, wire cages, barber poles & giant wheels
def _machinery_contact_p2(c):
    live = c['live']
    pose_sync = call('s3k_player_pose_update')
    cylinder = c['onKind']('cylinder', [when(all_(
        V.s3k_sidekick.eq(1), V.obj_standing.eq(V.obj_i), V.grounded, V.cnz_cylinder.eq(0), _free_p2(),
    ), [
        call('s3k_char_clear'), V.cnz_cylinder.set(V.obj_i), V.cnz_cyl_fresh.set(1),
        V.cnz_cyl_angle.set(128 * (V.player_x < get('x'))),
        V.cnz_cyl_offset.set(floor(abs_(V.player_x - get('x'))) % 256),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0), *_free_z(), pose_sync,
    ])]) if live('cylinder') else []
    cannon = c['onKind']('cannon', [when(all_(
        V.s3k_sidekick.eq(1), V.obj_standing.eq(V.obj_i), V.cnz_cannon.eq(0), _free_p2(),
    ), [
        call('s3k_char_clear'), V.cnz_cannon.set(V.obj_i), V.cnz_cannon_phase.set(1), V.player_x.set(get('x')),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.obj_standing.set(0), V.rolling.set(1),
        V.player_pose.set('jump'), *_free_z(),
    ])]) if live('cannon') else []
    tdx = V.player_x - get('x') + 0x40
    tdy = source_y() + get('y') + 0x10
    tube = c['onKind']('spiral-tube', [when(all_(
        V.cnz_tube.eq(0), _free_p2(), ~(tdx < 0), tdx < 0x80, ~(tdy < 0), tdy < 0x20,
    ), [
        call('s3k_char_clear'), V.cnz_tube.set(V.obj_i), V.cnz_tube_phase.set(1),
        V.cnz_tube_angle.set(128 * (tdx < 0x40)),
        V.player_x.set(get('x') + 0x30 - 0x60 * (tdx < 0x40)), V.player_y.set(port_y(0 - get('y'))),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(8), V.grounded.set(0), V.obj_standing.set(0), V.rolling.set(1),
        V.player_pose.set('jump'), *_free_z(), broadcast('sfx_roll'),
    ])]) if live('spiral-tube') else []
    reach = 19 + 0x44
    cdx = V.player_x - get('x') + reach
    rel = source_y() + get('y') + get('subtype') * 8
    cage = c['onKind']('wire-cage', [when(all_(
        V.s3k_sidekick.eq(1), V.cnz_cage.eq(0), ~(V.stage_ticks < get('vy')), _free_p2(),
        ~(cdx < 0), cdx < 2 * reach, ~(rel < 0), rel < get('subtype') * 16,
    ), [
        call('s3k_char_clear'), when(rel < 0x10, [V.player_y.change(rel - 0x10)]),
        V.cnz_cage.set(V.obj_i), V.cnz_cage_slow.set(add(0, ~V.grounded)),
        V.cnz_cage_angle.set(128 * (V.player_x < get('x'))),
        when(~V.grounded, [V.ground_speed.set(0)]),
        V.vx.set(0), V.vy.set(0), V.grounded.set(1), V.rolling.set(0), V.obj_standing.set(0), V.facing.set(1),
        *_free_z(), pose_sync,
    ])]) if live('wire-cage') else []
    xr = 9 - 2 * V.rolling
    yr = 19 - 5 * V.rolling
    feet = floor(source_y()) + yr + get('y')
    right_d = floor(V.player_x) - xr - get('x') + 0x40
    left_d = floor(V.player_x) + xr - get('x') + 0x60
    right_on = all_(~(right_d < 0), right_d < 0xA0, ~(feet - (right_d - 0x61) < 0), feet - (right_d - 0x61) < 0x10)
    left_on = all_(~(left_d < 0), left_d < 0xA0, ~(feet + (left_d - 0x3E) < 0), feet + (left_d - 0x3E) < 0x10)
    chained = all_(V.cnz_pole > 0, ~V.cnz_pole.eq(V.obj_i), get('subtype', V.cnz_pole).eq(get('subtype')), ~V.hurt_active)
    inner = any_(V.cnz_pole.eq(0), all_(~(right_d - 0x10 < 0), right_d - 0x10 < 0x80))
    inner_left = any_(V.cnz_pole.eq(0), all_(~(left_d - 0x10 < 0), left_d - 0x10 < 0x80))
    mid = any_(all_(V.cnz_pole.eq(0), ~(V.cnz_pole_pos - 0x18 < 0), V.cnz_pole_pos - 0x18 < 0x70),
               all_(V.cnz_pole > 0, ~(V.cnz_pole_pos - 0x20 < 0), V.cnz_pole_pos - 0x20 < 0x60))
    board = [
        call('s3k_char_clear'), V.cnz_pole_mid.set(add(0, mid)), V.cnz_pole.set(V.obj_i), V.cnz_pole_turn.set(0),
        when(~V.grounded, [V.ground_speed.set(V.vx), V.vy.set(0)]),
        V.grounded.set(1), V.obj_standing.set(0), V.rolling.set(0), pose_sync,
    ]
    can_pole = all_(any_(all_(V.cnz_pole.eq(0), _free_p2()), chained), V.grounded | ~(V.vy > 0))
    pole = c['onKind']('barber-pole', [when(can_pole, [
        when(get('subtype').eq(0), [when(all_(right_on, inner), [
            V.cnz_pole_pos.set(V.player_x - get('x') + 0x40), *board,
        ])], else_=[when(all_(left_on, inner_left), [
            V.cnz_pole_pos.set(V.player_x - get('x') + 0x60), *board,
        ])]),
    ])]) if live('barber-pole') else []
    inside = all_(~(V.player_x < get('x') - 0x60), V.player_x < get('x') + 0x60,
                  V.player_y > get('y') - 0x60, ~(V.player_y > get('y') + 0x60))
    clamp_wheel = when(get('flip').eq(-1), [
        when(V.ground_speed > -4, [V.ground_speed.set(-4)], else_=[when(V.ground_speed < -15, [V.ground_speed.set(-15)])]),
    ], else_=[
        when(V.ground_speed < 4, [V.ground_speed.set(4)], else_=[when(V.ground_speed > 15, [V.ground_speed.set(15)])]),
    ])
    # p2 keeps his own giant-wheel latch in vy so p1's state column never collides
    wheel = c['onKind']('giant-wheel', [
        when(inside, [
            when(V.grounded, [
                when(get('vy').eq(0), [put('vy', 1), V.s3k_push_side.set(0), V[STICK_FLAG].set(1)]),
                clamp_wheel,
            ], else_=[put('vy', 0), V[STICK_FLAG].set(0)]),
        ], else_=[when(get('vy').eq(1), [V[STICK_FLAG].set(0), put('vy', 0)])]),
    ]) if live('giant-wheel') else []
    return [cylinder, cannon, tube, cage, pole, wheel]


# ---- the rides (machinery.py's s3k_controlled_tick runs one; each starts w/ obj_i on its row) ----

def _land_free():
    return [V.obj_standing.set(0), *_free_z()]


# loc_32538: a rider is placed around the cylinder by his angle (2 a tick) & distance (zone_kinds['twist-carry']), on
# its top; a fresh a/b/c leaves curled at the cylinder's y_vel - $680 (so a barrel's own speed adds to the jump) w/ x &
# ground speed 0, playing sfx_jump (s3air, as hcz's column does). the capture tick only takes him (loc_324E2)
# * ground_vel $800 while the cylinder moves at $480 or more has no effect on a rider whose frames the twist owns, & a
# jump clears it, so it is left out
def cylinder_ride(*, chars=False):
    jump_sfx = when(V.s3k_p2_pass, [broadcast('sfx_char_jump')], else_=[broadcast('sfx_jump')]) \
        if chars else broadcast('sfx_jump')
    leave = [
        V.cnz_cylinder.set(0), V.vx.set(0), V.ground_speed.set(0), V.vy.set(6.5 - get('vy')), V.grounded.set(0),
        V.rolling.set(1), V.s3k_jumping.set(1), V.jump_cut_possible.set(1), V.air_action_used.set(0),
        V.air_boost_used.set(0), V.player_pose.set('jump'), *_free_z(), jump_sfx,
    ]
    carry = zone_kinds['twist-carry']['carry'](x=get('x'), angle=V.cnz_cyl_angle, offset=V.cnz_cyl_offset,
                                               y=get('y') + get('top') + V.collision_radius,
                                               step=V.cnz_cyl_angle.set((V.cnz_cyl_angle + 2) % 256))
    return [
        V.obj_i.set(V.cnz_cylinder),
        when(V.cnz_cyl_fresh, [V.cnz_cyl_fresh.set(0), V.player_y.set(get('y') + get('top') + V.collision_radius)],
             else_=[when(V.edge_z, leave, else_=carry)]),
    ]


# sub_319F4 states 1 & 2: he sinks $38 a tick to the cannon's y (anim $1C), then waits while the barrel sweeps (state 1,
# $30 = $200 restarting it); a fresh a/b/c fires him 16 px a tick along (sub2_mapframe << 4) + $80 from 24 px above the
# centre, curled & airborne, the barrel to state 2 w/ $36 $F & his state 3 for 8 ticks behind it
# * the fire press is spent (s3air), so it never also starts a homing attack
def cannon_ride(*, chars=False):
    angle = (get('frame') * 16 + 0x80) % 256
    launch_barrel = when(~get('state').eq(2), [put('state', 2), put('timer', 0xF)]) if chars else [
        put('state', 2), put('timer', 0xF),
    ]
    fire = [
        V.vx.set(cos_b(angle) / 16), V.vy.set(0 - sin_b(angle) / 16), V.ground_speed.set(V.vx),
        V.player_x.set(get('x')), V.player_y.set(port_y(0 - get('y') - 0x18)), V.grounded.set(0), V.rolling.set(1),
        V.s3k_jumping.set(0), V.player_pose.set('jump'),
        *(launch_barrel if isinstance(launch_barrel, list) else [launch_barrel]),
        V.cnz_cannon_phase.set(3), V.cnz_cannon_wait.set(8), *_free_z(),
    ]
    # only a centered leader starts the sweep. a waiting partner leaves the platform solid until then
    sweep = [
        put('state', 1), when(V.edge_z | V.cnz_cannon_force.eq(2), [V.cnz_cannon_force.set(0), *fire]),
    ]
    return [
        V.obj_i.set(V.cnz_cannon), V.rolling.set(1), V.player_pose.set('jump'), V.vx.set(0),
        when(V.cnz_cannon_phase.eq(1), [
            V.player_y.change(0 - V.vy), V.vy.change(0.21875),
            when(source_y() > 0 - get('y'), [V.player_y.set(port_y(0 - get('y'))), V.vy.set(0), V.cnz_cannon_phase.set(2)]),
        ], else_=[
            V.vy.set(0),
            # anim $1C is a blank frame: the hold hides him & his effects until s3k_machinery_controlled clears it
            V.s3k_player_hold.set(1),
            # the act 2 outro's forced a/b/c (loc_6E7E4, end_boss.py) fires as a press does, a tick after it is made
            when(get('state').eq(2), fire, else_=[when(~V.s3k_p2_pass, sweep)] if chars else sweep),
        ]),
    ]


# loc_3318E: corkscrew in (angle 8 a tick, x = tx + cos * 3/16) to angle 0 for even ring counts, $80 odd (quirk kept);
# loc_331CA: $C a tick for $C0 ticks, 2 px down each, exit path by side of centre (subtype + 1 or sub_33272); loc_3320E:
# straight runs at $C00 on the longer axis snapping to waypoints, leaving at the last run's speed, airborne & free
def tube_ride():
    def spiral(step):
        c8 = _asr(cos_b(V.cnz_tube_angle), 3)
        return [V.player_x.set(get('x') + c8 + _asr(c8, 1)), V.cnz_tube_angle.set((V.cnz_tube_angle + step) % 256)]

    # sub_33272's loc_332A2 toward waypoint cnz_tube_at (1-based), from his position: the longer axis runs at $C00 for
    # (distance << 16) / $C00 >> 8 ticks (the count's high byte, which subq.b steps); every run of off_33320 is level or
    # upright, so the other axis's distance / ticks is 0
    def run_to():
        tx, ty = L.cnz_tube_x[V.cnz_tube_at], L.cnz_tube_y[V.cnz_tube_at]
        dx, dy = tx - V.player_x, ty - V.player_y
        return [
            when(dx.eq(0), [
                V.cnz_carry_w.set(floor(abs_(dy) * 65536 / 0xC00)), V.vx.set(0),
                V.vy.set(12 * (2 * add(0, dy > 0) - 1)),
            ], else_=[
                V.cnz_carry_w.set(floor(abs_(dx) * 65536 / 0xC00)), V.vy.set(0),
                V.vx.set(12 * (2 * add(0, dx > 0) - 1)),
            ]),
            V.cnz_tube_count.set(floor(V.cnz_carry_w / 256)),
        ]

    snap = [V.player_x.set(L.cnz_tube_x[V.cnz_tube_at]), V.player_y.set(L.cnz_tube_y[V.cnz_tube_at])]
    leave = [V.cnz_tube.set(0), V.player_x.change(V.vx), V.player_y.change(V.vy), V.grounded.set(0), V.rolling.set(1),
             V.s3k_jumping.set(0), *_free_z()]
    return [
        V.obj_i.set(V.cnz_tube), V.rolling.set(1), V.player_pose.set('jump'),
        when(V.cnz_tube_phase.eq(1), [
            *spiral(8),
            when(V.cnz_tube_angle.eq(128 * (V.rings % 2)), [V.cnz_tube_phase.set(2), V.cnz_tube_count.set(0xC0)]),
        ]),
        when(V.cnz_tube_phase.eq(2), [
            *spiral(0xC), V.player_y.change(-2), V.cnz_tube_count.change(-1),
            when(V.cnz_tube_count.eq(0), [
                V.cnz_tube_at.set((get('subtype') + add(0, V.player_x > get('x'))) % 16 * 3 + 1), *snap,
                V.cnz_tube_left.set(2), V.cnz_tube_at.change(1), *run_to(), V.cnz_tube_phase.set(3),
            ]),
        ], else_=[when(V.cnz_tube_phase.eq(3), [
            V.cnz_tube_count.change(-1),
            when(~(V.cnz_tube_count < 0), [V.player_x.change(V.vx), V.player_y.change(V.vy)], else_=[
                *snap, V.cnz_tube_left.change(-1),
                when(V.cnz_tube_left.eq(0), leave, else_=[V.cnz_tube_at.change(1), *run_to()]),
            ]),
        ])]),
    ]


# sub_338C4: the cage turns its rider 4 angle units a tick (x = cx + cos >> 2 + y_radius * cos >> 8) & carries him 1 px
# a tick up its span (down x-flipped); running (loc_339A0) he keeps ground moves, hanging (loc_33ADE) a/b/c flies him off
# detail: zones/carnival-night/docs/NOTES.md#cage_ride
# * adaptation: the running rider's ground moves use a level surface; the source's wall angle (+-$40) & its terrain
# sensors are left out, the cage owning his place
def cage_ride(*, chars=False):
    span = get('subtype') * 8
    rel = source_y() + get('y') + span
    climb = 1 - 2 * get('flip').eq(-1)
    side = 2 * add(0, ~(V.player_x < get('x'))) - 1
    wait = when(V.s3k_p2_pass, [put('vy', V.stage_ticks + 0x10)], else_=[put('timer', 0x10)]) \
        if chars else put('timer', 0x10)
    release = [V.cnz_cage.set(0), V.cnz_cage_slow.set(0), V.rolling.set(0), wait, V.s3k_player_priority.set(0),
               *_land_free()]
    fly = [V.vx.set(8 * side), V.vy.set(2), V.grounded.set(0), V.s3k_jumping.set(0), V.facing.set(side), *release]
    turn = [
        V.cnz_carry_w.set(cos_b(V.cnz_cage_angle)),
        V.player_x.set(get('x') + _asr(V.cnz_carry_w, 2) + floor(19 * V.cnz_carry_w / 256)),
        V.cnz_cage_angle.set((V.cnz_cage_angle + 4) % 256),
        V.s3k_player_priority.set(add(0, ~(V.cnz_cage_angle < 128))),
        V.vx.set(0), V.vy.set(0),
    ]
    move = [
        when((climb < 0) | (rel > 0x10), [V.player_y.change(climb)]),
        when(rel < 0x10, [V.player_y.change(rel - 0x10)]),
    ]
    running = [
        V.boost_active.set(0), when(V.jump_buffer > 0, [V.jump_buffer.change(-1)]), when(V.edge_z, [V.jump_buffer.set(6)]),
        V.surface_angle.set(0), call('physics_ground_input'),
        when(~V.grounded, fly, else_=[when(~(rel < span * 2), [V.vx.set(0), V.vy.set(0), V.grounded.set(0), *release],
                                           else_=[*move, *turn])]),
    ]
    hanging = [
        V.ground_speed.set(0),
        when(V.edge_z, fly, else_=[when(rel < span * 2, [*move, *turn], else_=[
            when(rel > span * 2, [V.vx.set(0), V.vy.set(0), V.grounded.set(0), *release], else_=[
                when(~(V.cnz_cage_angle % 128).eq(0), turn, else_=[
                    V.vx.set(0 - (2 * add(0, ~(V.cnz_cage_angle < 128)) - 1)), V.ground_speed.set(V.vx), V.vy.set(0),
                    V.grounded.set(0), *release,
                ]),
            ]),
        ])]),
    ]
    return [
        V.obj_i.set(V.cnz_cage),
        when(V.cnz_cage_slow.eq(0) & (abs_(V.ground_speed) < 3), [V.cnz_cage_slow.set(1)]),
        when(V.cnz_cage_slow.eq(0), running, else_=hanging),
    ]


# loc_334B6 / loc_336E4 for a rider (ground moves first, sonic_mdnormal at $20 / $E0): his place moves 3/4 of x_vel & the
# clamped d0 turns him around the pole (flip_angle 2 * d0) & sets his height by the turn's cosine (loc_33518, loc_33744)
# detail: zones/carnival-night/docs/NOTES.md#pole_ride
def pole_ride():
    mirrored = get('subtype') > 0
    xr = 9
    release = [V.cnz_pole.set(0), V.s3k_player_priority.set(0), V.vx.set(V.ground_speed * 0.70703125),
               V.vy.set(0 - V.ground_speed * 0.70703125), when(mirrored, [V.vy.set(V.ground_speed * 0.70703125)]),
               V.grounded.set(0), *_land_free()]
    # d0 & d2 come from his place's word, so he stands on whole pixels & a handoff's feet meet the next line exactly
    place = [
        V.cnz_carry_w.set(floor(V.cnz_pole_pos) - xr), when(mirrored, [V.cnz_carry_w.set(floor(V.cnz_pole_pos) + xr)]),
        when(~(V.cnz_carry_w < 0xA0) | (V.cnz_carry_w < 0), release, else_=[
            V.cnz_pole_turn.set(V.cnz_carry_w - 0x10),
            when(V.cnz_pole_turn < 0, [V.cnz_pole_mid.set(0), V.cnz_pole_turn.set(0)]),
            when(~(V.cnz_pole_turn < 0x80), [V.cnz_pole_mid.set(0), V.cnz_pole_turn.set(0x80)]),
            when(mirrored, [V.s3k_player_priority.set(add(0, ~(V.cnz_pole_turn < 0x4C)))],
                 else_=[V.s3k_player_priority.set(add(0, V.cnz_pole_turn < 0x34))]),
            when(V.cnz_pole_mid, [V.cnz_pole_turn.set(0)]),
            when(mirrored, [V.cnz_pole_turn.set((256 - V.cnz_pole_turn) % 256)]),
            pole_place(),
        ]),
    ]
    return [
        V.obj_i.set(V.cnz_pole),
        V.boost_active.set(0), when(V.jump_buffer > 0, [V.jump_buffer.change(-1)]), when(V.edge_z, [V.jump_buffer.set(6)]),
        V.surface_angle.set(-45), when(mirrored, [V.surface_angle.set(45)]), call('physics_ground_input'),
        when(V.cnz_pole_mid.eq(0) & (abs_(V.ground_speed) < 0x118 / 256), [V.grounded.set(0)]),
        when(~V.grounded, [V.cnz_pole.set(0), V.s3k_player_priority.set(0), *_land_free()], else_=[
            V.cnz_pole_pos.change(V.ground_speed * 0.70703125 * 0.75), *place,
        ]),
    ]


# the turn's cosine (GetSineCosine of 2 * d0, negated mirrored) puts him d2 along the pole, 1/16 cos off its line &
# his radii's cos along his tilt: x = px - $50 + d2 +- cos >> 4 +- x_radius * cos >> 8, feet line y = py - cos >> 4 +-
# (d2 - $51 / $4E) - y_radius * cos >> 8, source y down
def pole_place():
    mirrored = get('subtype') > 0
    k = cos_b(2 * V.cnz_pole_turn)
    d3 = _asr(k, 4)
    x_right = get('x') - 0x50 + V.cnz_carry_w + d3 + floor(9 * k / 256)
    x_left = get('x') - 0x50 + V.cnz_carry_w - d3 - floor(9 * k / 256)
    y_right = 0 - get('y') - d3 + (V.cnz_carry_w - 0x51) - floor(19 * k / 256)
    y_left = 0 - get('y') - d3 - (V.cnz_carry_w - 0x4E) - floor(19 * k / 256)
    return [
        when(mirrored, [V.player_x.set(x_left), V.player_y.set(port_y(y_left))],
             else_=[V.player_x.set(x_right), V.player_y.set(port_y(y_right))]),
        V.vx.set(0), V.vy.set(0),
    ]


# twirl cells: the pole's from its turn (flip_angle 2 * d0 over 256, the polish twirl's ten; at 0 his own poses, tilted),
# the cylinder's from its angle (PlayerTwistFrames' twelve steps over the ten cells), the cage's RawAni_33AC6's frame by
# its angle; each held through the pose clock as angel island's carried poses are
def _poses(c):
    live = c['live']
    twirl_ticks = c['catalog']['polish']['animations']['twirl']['ticksPerFrame']
    cage_ticks = c['catalog']['polish']['animations']['wireCage']['ticksPerFrame']

    def cell_pose(name, row, cell, ticks, face=1):
        return [
            *hold_pose(name, row, face, V.player_x, V.player_y), V.obj_previous_pose.set(name),
            V.obj_previous_pose_object.set(row), V.obj_player_pose_ticks.set(cell * ticks - 1),
        ]

    cage_cell = L.cnz_cage_frames[floor((256 - (V.cnz_cage_angle + 0x40) % 256) % 256 / 0xB) + 1]
    return [
        when(V.cnz_cylinder > 0, cell_pose('twirl', V.cnz_cylinder, floor(twist_index(V.cnz_cyl_angle) * 10 / 12),
                                           twirl_ticks)) if live('cylinder') else [],
        when((V.cnz_pole > 0) & ~(2 * V.cnz_pole_turn % 256).eq(0),
             cell_pose('twirl', V.cnz_pole, floor(2 * V.cnz_pole_turn % 256 * 10 / 256), twirl_ticks, V.facing))
        if live('barber-pole') else [],
        when(V.cnz_cage > 0, cell_pose('wireCage', V.cnz_cage, cage_cell, cage_ticks)) if live('wire-cage') else [],
    ]


# the carnival night object descriptor's carriers family (objects.py joins families per field); frozen rows, a cannon
# followed by its two light rows; the rides' state lives in machinery.py's CARRIER_SCALARS
# detail: zones/carnival-night/docs/NOTES.md#carriers
carriers = {
    'kinds': {66: 'cannon', 71: 'cylinder', 73: 'giant-wheel', 76: 'spiral-tube', 77: 'barber-pole', 78: 'wire-cage',
              60: 'door'},
    'solidKinds': ['cylinder', 'door', 'door-horizontal'], 'platformKinds': ['cannon'],
    'invisible': ['giant-wheel', 'spiral-tube', 'barber-pole', 'wire-cage'],
    'motionKinds': ['cylinder', 'cannon', 'cannon-light-b', 'cannon-light-c', 'wire-cage', 'door', 'door-horizontal'],
    # a sweeping cylinder moves up to 128 px (sin >> 1), an orbit 32
    'travel': {'cylinder': 128},
    'initRow': _init_row,
    'childRows': _child_rows,
    'declarationsAfterSprings': _declarations_after_springs,
    'homeResets': _home_resets,
    'resetTail': _reset_partner,
    'respawnTail': _respawn_tail,
    'afterWindow': _partner_left,
    'machineryMotion': _machinery_motion,
    'rowEach': _row_each,
    'machineryContact': _machinery_contact,
    'machineryContactP2': _machinery_contact_p2,
    'spawnEffectTail': _spawn_effect_tail,
    'projectileTail': _projectile_tail,
    'poses': _poses,
}
