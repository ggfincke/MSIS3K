# engine/objects/kinds.py
# the object kinds every zone shares, the carrier & boss vocabulary, and the fallback carrier & boss

from engine.core.tables import read_table
from collections.abc import Callable
from typing import TypedDict

from engine.core.blocks import L, V, add, broadcast, call, div, floor, math, procedure, when
from engine.objects.rows import abs_, all_, any_, get, near, put
from engine.player.physics import carried_tick


def _plus(base, *terms):
    out = base
    for term in terms:
        if not (isinstance(term, (int, float)) and not isinstance(term, bool) and term == 0):
            out = out + term
    return out


# descriptor positions return world coordinates. use the same right/up displacements as the tile probes
def layer_position(c, dx=0, dy=0):
    layer = c['tileLayer']
    return _plus(get('home_x'), layer.get('offsetX', 0), dx), _plus(get('home_y'), layer.get('offsetY', 0), dy)


# set cameraRelative on the row to keep it loaded and draw from the same camera sample
def camera_position(dx, dy):
    return V.camera_x + dx, V.camera_y + dy


# the camera advances after contacts. shift only the picture, including any attached effects
def draw_position(c, row, x, y):
    if not c.get('cameraRelative'):
        return x, y
    anchored = get('camera_relative', row)
    return (x + anchored * (V.camera_x - V.obj_motion_camera_x),
            y + anchored * (V.camera_y - V.obj_motion_camera_y))


# update the box before the runtime admits platforms. a retracted solid can still draw and run its motion
def replace_collision(c, enabled, width, top, *, solid=True):
    standing = [V.obj_standing]
    if c['chars']:
        standing.append(V.s3k_p2_obj_standing)
    literal = isinstance(enabled, (int, float)) and not isinstance(enabled, bool)
    platform = int(enabled) if literal else add(0, enabled)
    solid_val = (platform if literal else get('is_platform')) if solid else 0
    drop = [when(row.eq(V.obj_i), [row.set(0)]) for row in standing]
    if literal and platform == 1:
        release = []
    elif literal and platform == 0:
        release = drop
    else:
        release = when(any_(*(row.eq(V.obj_i) for row in standing)), [when(~get('is_platform').eq(1), drop)])
    return [
        put('is_platform', platform), put('is_solid', solid_val),
        put('width', width), put('top', top),
        release,
    ]


# a one-based chunk cell in the live map, shared by foreground drawing and collision
def replace_chunk(act, cell, chunk):
    return when(V.s3k_act.eq(act), [L[f'act{act}_layout'].replace(cell, chunk)])


# a damageKinds test, using the player's wrap-aware delta and the row's current hit box
def dynamic_hazard(c, kind, armed, *, dx=0, dy=0):
    return all_(c['is'](kind), armed, get('active') > 0, get('cooldown').eq(0),
                abs_(_plus(V.obj_player_dx, dx)) < get('width') + 8,
                abs_(c['wdy'](_plus(V.obj_player_dy, dy))) < get('top') + V.collision_radius)


# an invisible block's or hurt block's subtype packs its half width in the high nybble & its height in eighths in the
# low one
def _box(row, o, act=None):
    # (subtype & $F0) + 16 is a multiple of 16, so the halving is exact
    row['width'] = ((o['subtype'] & 0xf0) + 16) // 2
    row['top'] = ((o['subtype'] & 15) + 1) * 8


# render_flags bit 7 as Render_Sprites sets it, in the build's view: the row's width & top are the spikes'
# width_pixels & height_pixels (byte_23F74), around the camera centre
def _spikes_shown(c):
    view, wdy = c['view'], c['wdy']
    return all_(
        abs_(get('x') - V.camera_x) < view['halfWidth'] + get('width'),
        abs_(wdy(get('y') - V.camera_y)) < view['height'] / 2 + get('top'),
    )


# sub_242F6 for Obj_Spikes subtype 1 (loc_242CE): vx the $34 offset (0..32 px, 8 a tick), vy the $36 way back, timer
# the $38 hold (60 ticks at each end); y is home y less the offset, a 129-tick cycle, sfx_SpikeMove on screen as a hold
# ends. subtype 2 (loc_242E2) puts the offset on x (rightward), emitted only in a build that places one (_sideways)
def _spike_step(c):
    place = put('y', get('home_y') - get('vx'))
    if _sideways(c):
        place = when((get('subtype') % 16).eq(2), [put('x', get('home_x') + get('vx'))], else_=[place])
    return [
        when(get('timer') > 0, [
            put('timer', get('timer') - 1),
            when(all_(get('timer').eq(0), _spikes_shown(c)), [broadcast('sfx_spike_move')]),
        ], else_=[
            when(get('vy') > 0, [
                put('vx', get('vx') - 8), when(get('vx') < 0, [put('vx', 0), put('vy', 0), put('timer', 60)]),
            ], else_=[
                put('vx', get('vx') + 8), when(~(get('vx') < 32), [put('vx', 32), put('vy', 1), put('timer', 60)]),
            ]),
        ]),
        place,
    ]


# the source's x range test (Sprite_OnScreen_Test2, Delete_Sprite_If_Not_In_Range), widened by the view's extra width
# so no visible row leaves it; a caller may keep the offset in a scalar to test it once
# detail: engine/NOTES.md#source_range_offset
def source_range_offset(view, x):
    # div() keeps a literal x a block, as the js writes it
    def coarse(n):
        return floor(div(n, 128)) * 128

    return coarse(x) - coarse(V.camera_x - (view['halfWidth'] + 128))


def in_source_range(view, offset):
    return all_(~(offset < 0), ~(offset > 0x280 + view['width'] - 320))


# a build w/ a sideways spike row (subtype low nybble 2, carnival night's)
def _sideways(c):
    return any(row['kind'] == 'spikes' and row.get('subtype', 0) & 15 == 2 for row in c['rows'])


def _moving_spikes(c):
    if _sideways(c):
        return (get('subtype') % 16).eq(1) | (get('subtype') % 16).eq(2)
    return (get('subtype') % 16).eq(1)


# Sprite_OnScreen_Test2's x test on the home x
def _in_spike_range(c):
    view = c['view']
    return in_source_range(view, source_range_offset(view, get('home_x')))


# the engine's object kinds by row kind: init(row, o, act) sets a new row's state before the zone's initRow; motion(c)
# is the per-tick fragment the runtime splices (ring, spikes) or machineryMotion places (checkpoint, spring); away(c) the
# spikes' fragment for window rows the machinery motion misses. every init takes all of (row, o, act), read or not

# lightning attracts nearby rings with s3's $30 acceleration and fourfold reversal braking (AttractedRing_Move); a
# pulled ring moves once more on the tick the shield goes, then drops as a bouncing ring (loc_1A88C)
def _ring_motion(c):
    return c['onKind']('ring', [
        when(V.obj_shield.eq(6) & near(64, 64), [put('state', 1)]),
        when(get('state').eq(1), [
            V.obj_ax.set(0.1875 * (1 - 2 * (V.obj_player_dx > 0))),
            V.obj_ay.set(0.1875 * (1 - 2 * (V.obj_player_dy > 0))),
            when(get('vx') * V.obj_ax < 0, [V.obj_ax.set(V.obj_ax * 4)]),
            when(get('vy') * V.obj_ay < 0, [V.obj_ay.set(V.obj_ay * 4)]),
            put('vx', get('vx') + V.obj_ax), put('vy', get('vy') + V.obj_ay),
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
            when(~V.obj_shield.eq(6), [call('s3k_attracted_ring_drop')]),
        ]),
        # * a ring w/o lightning rests; these writes also keep its state & speeds the literal 0s the traces have always
        #   held
        when(~V.obj_shield.eq(6), [put('state', 0), put('vx', 0), put('vy', 0)]),
    ])


# monitor subtypes select rewards; native icon mappings start one frame after static
def _monitor_init(row, o, act=None):
    row['frame'] = o['subtype'] + 1 if o['subtype'] else 0
    row['width'] = 14
    row['top'] = 16


# the spring's frame base by state (state 5 and up has none)
_SPRING_FRAMES = read_table('assets/tables/engine-objects-kinds.json', '_SPRING_FRAMES', tuple, 5)


def _spring_init(row, o, act=None):
    subtype = o['subtype']
    row['state'] = (subtype >> 4) & 7
    state = row['state']
    row['range'] = 10 if subtype & 2 else 13 if state == 2 else 16
    row['width'] = 8 if state == 1 else 16
    row['top'] = 14 if state == 1 else 16 if state > 2 else 8
    row['frame'] = (_SPRING_FRAMES[state] if state < len(_SPRING_FRAMES) else 0) + (11 if subtype & 2 else 0)


# the cooldown ticks at which Ani_Spring's launch changes frame
_SPRING_LAUNCH_TICKS = read_table('assets/tables/engine-objects-kinds.json', '_SPRING_LAUNCH_TICKS', tuple, 3)


def _spring_motion(c):
    first, high, low = _SPRING_LAUNCH_TICKS
    return c['onKind']('spring', [
        V.obj_phase.set(0), when(get('cooldown').eq(first), [V.obj_phase.set(1)]),
        when((get('cooldown') < high) & (get('cooldown') > low), [V.obj_phase.set(2)]),
        put('frame', V.obj_phase), when(get('state').eq(1), [put('frame', 3 + V.obj_phase)]),
        when(get('state') > 2, [put('frame', 7 + V.obj_phase)]),
        when((floor(get('subtype') / 2) % 2).eq(1), [put('frame', get('frame') + 11)]),
    ])


# Obj_Spikes: subtype bits 4-6 the frame & box (byte_23F74), low nybble sub_242B6's move (1 up & down, carnival night's
# 2 sideways); motion(c) runs in the machinery motion beside sonic so the solid moves w/ its step, away(c) on other
# window rows, parking at home w/ fresh state out of the source x range (the source deletes & reloads from the layout)
_SPIKE_WIDTHS = read_table('assets/tables/engine-objects-kinds.json', '_SPIKE_WIDTHS', tuple, 8)
_SPIKE_TOPS = read_table('assets/tables/engine-objects-kinds.json', '_SPIKE_TOPS', tuple, 8)


def _spikes_init(row, o, act=None):
    subtype = o['subtype']
    if (subtype & 15) > 2:
        raise ValueError('Spikes subtype $' + format(subtype, 'x') + ' takes an unported move (loc_24356 pushed)')
    row['frame'] = (subtype >> 4) & 7
    row['width'] = _SPIKE_WIDTHS[row['frame']]
    row['top'] = _SPIKE_TOPS[row['frame']]


def _spikes_motion(c):
    return c['onKind']('spikes', [when(_moving_spikes(c), [when(_in_spike_range(c), _spike_step(c))])])


def _spikes_away(c):
    home = [put('x', get('home_x'))] if _sideways(c) else []
    return c['onKind']('spikes', [when(_moving_spikes(c), [
        when(_in_spike_range(c), [when(~near(800, 560), _spike_step(c))],
             else_=[put('vx', 0), put('vy', 0), put('timer', 0), put('y', get('home_y')), *home]),
    ])])


def _checkpoint_init(row, o=None, act=None):
    row['frame'] = 0


# sub_2D028: the touch (object_contacts) sets anim 1, frame 1 w/o the head, & keeps its tick in timer while the ball
# (starpost_ball) orbits $20 frames; the ball's end (loc_2D10A) shows frame 0 once & sets anim 2, which blinks for
# good (Ani_Starpost)
# * an untouched post numbered at or under Last_star_post_hit (obj_checkpoint_number) goes straight to anim 2
def _checkpoint_motion(c):
    passed = get('active').eq(1) & ~(V.obj_checkpoint_number < get('subtype'))
    return c['onKind']('checkpoint', [
        when(passed, [put('active', 2), put('timer', V.stage_ticks - 33)]),
        when(get('active').eq(2), [
            when(V.stage_ticks - get('timer') < 32, [put('frame', 1)], else_=[
                when(V.stage_ticks - get('timer') < 33, [put('frame', 0)], else_=[
                    put('frame', 4 * (floor((V.stage_ticks - get('timer') - 33) / 4) % 2)),
                ]),
            ]),
        ]),
    ])


_PATH_RANGES = read_table('assets/tables/engine-objects-kinds.json', '_PATH_RANGES', tuple, 4)


def _path_init(row, o, act=None):
    row['range'] = _PATH_RANGES[o['subtype'] & 3]
    row['state'] = 1 if o['subtype'] & 4 else 0


# Obj_StillSprite: the subtype is the mapping frame
def _still_sprite_init(row, o, act=None):
    row['frame'] = o['subtype']


# an engine object kind's hooks, each optional
class ObjectKind(TypedDict, total=False):
    # (row, o, act): sets a placed row's columns from its placement o
    init: Callable[..., None]
    # (c) -> the kind's motion blocks
    motion: Callable[[dict], list]
    # (c) -> the blocks every window row runs (a moving spike's away fragment)
    away: Callable[[dict], list]


engine_kinds: dict[str, ObjectKind] = {
    'ring': {'motion': _ring_motion},
    'monitor': {'init': _monitor_init},
    'spring': {'init': _spring_init, 'motion': _spring_motion},
    'spikes': {'init': _spikes_init, 'motion': _spikes_motion, 'away': _spikes_away},
    'invisible-block': {'init': _box},
    'hurt-h': {'init': _box},
    'hurt-v': {'init': _box},
    'checkpoint': {'init': _checkpoint_init, 'motion': _checkpoint_motion},
    'path': {'init': _path_init},
    'still-sprite': {'init': _still_sprite_init},
}


# sub_2D028's ball ($200, frame 2) around row's touched post, drawn after it each pass (after stage_ticks steps, so the
# touch tick draws k 0). loc_2D12E puts frame k at byte angle -$10k - $40 on a 12 px circle (GetSineCosine) around
# (x, y - $14); scratch's floored cos & sin give SineTable's 16 points exactly. shown is a test, x & y reporters
def starpost_ball(row):
    k = V.stage_ticks - 1 - get('timer', row)
    angle = -90 - 22.5 * k
    return {
        'shown': get('active', row).eq(2) & (k < 32),
        'x': get('x', row) + floor(12 * math('cos', angle)),
        'y': get('y', row) + 20 - floor(12 * math('sin', angle)),
    }


# OscillateNumDo for one Oscillating_table entry from OscillateNumInit ($0080, speed 0, rising): the high byte over one
# period. LevelLoop runs it after Process_Sprites, so frame n's objects read item stage_ticks mod period + 1. The speed
# & limit are the entry's Osc_Data2 pair
def oscillator(speed, limit):
    value, velocity, falling = 0x80, 0, False
    start = (value, velocity, falling)
    high_bytes = []
    while True:
        high_bytes.append(value >> 8)
        velocity = (velocity + (-speed if falling else speed)) & 0xffff
        value = (value + velocity) & 0xffff
        if falling == (limit > (value >> 8)):
            falling = not falling
        if (value, velocity, falling) == start:
            return high_bytes


# a byte angle (256 a turn) in the degrees scratch's trig takes
def _degrees(n):
    return n * (360 / 256)


# the s3 objects each zone places w/ its own mappings, so each row takes the zone's box. a zone's initRow calls
# init(row, o, box) & its machinery motion places motion(c, ...) among its own kinds; the zone keeps the kind id &
# anything its art set changes (a breakable wall's pieces, how it breaks)

# Obj_FloatingPlatform: 64 px wide (byte_254FA row 0), the movement index subtype & $F; box['top'] is SolidObjectTop's
# d3 for the zone's mapping
def _platform_init(row, o, box):
    row['width'] = 32
    row['top'] = box['top']
    row['state'] = o['subtype'] & 15


# Platform_Stationary dips 4 px w/ sine easing as $3A rises 4 a tick to $40 while stood on; other indexes offset 0..max
# by O($0A) (64) or O($1E) (128), max - O x-flipped; osc(n) reads Oscillating_table offset n on the stage clock, & rising
# is the zone's index 7 (Platform_Rising) motion, emitted only for a zone that places one
def _platform_motion(c, osc, rising=None):
    rising = [] if rising is None else rising
    oscillating = [
        V.obj_ay.set(64), V.obj_ax.set(osc(0x0a)),
        when(any_(get('state').eq(2), get('state').eq(4)), [V.obj_ay.set(128), V.obj_ax.set(osc(0x1e))]),
        when(get('flip').eq(-1), [V.obj_ax.set(V.obj_ay - V.obj_ax)]),
        # 1 & 2 move right of the placement, 3 & 4 rise above it
        when(get('state') < 3, [put('x', get('origin_x') + V.obj_ax)], else_=[put('y', get('origin_y') + V.obj_ax)]),
    ]
    stood_on = when(V.obj_standing.eq(V.obj_i), [when(get('timer') < 64, [put('timer', get('timer') + 4)])],
                    else_=[when(get('timer') > 0, [put('timer', get('timer') - 4)])])
    return c['onKind']('platform', [
        when(get('state').eq(0), [
            stood_on,
            put('y', get('origin_y') - floor(4 * math('sin', _degrees(get('timer'))))),
        ], else_=[when(get('state').eq(7), rising, else_=oscillating)] if rising else oscillating),
    ])


# Obj_BreakableWall: mapping frame subtype & $F; box['width'](frame) & box['top'] are the zone's frame's half box
def _breakable_wall_init(row, o, box):
    row['frame'] = o['subtype'] & 15
    row['width'] = box['width'](row['frame'])
    row['top'] = box['top']


# modern sonic breaks an ordinary wall with boost, homing, a stomp, the fire dash, or a roll of at least 4.5 px/tick
# that is grounded (s3's push) or fire-shielded, as Obj_BreakableWall's $480 check; sonic keeps his speed through it.
# roll False leaves out the roll, for a wall whose source test is not the rolling push (marble garden's top-rider wall)
def _breakable_wall_breaker(roll=True):
    modern = [V.boost_active, V.air_boost_ticks > 0, V.homing_active, V.stomp_active, V.s3k_shield_action.eq(5)]
    if not roll:
        return any_(*modern)
    hard_roll = all_(V.rolling, ~(abs_(V.vx) < 4.5), V.grounded | V.obj_shield.eq(5))
    return any_(*modern, hard_roll)


# Obj_HCZSpinningColumn sub_319AE (sonic3k.asm sub_32784) & Obj_CNZCylinder sub_324C0, one routine: the rider sits
# offset px from the carrier's centre x along the cos of his byte angle, stepping 2 a tick, speeds & action cleared; y is
# the zone's rider y (None: the solid top) & step the zone's angle write, after the placement as the source's addq.b #2
def _twist_carry(*, x, angle, offset, step, y=None):
    return [
        V.player_x.set(x + math('cos', angle * (360 / 256)) * offset),
        *([V.player_y.set(y)] if y is not None else []), step,
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0), V.obj_standing.set(0),
        V.homing_active.set(0), V.stomp_active.set(0), V.boost_active.set(0), V.air_boost_ticks.set(0),
        V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0), V.spin_charge.set(0),
    ]


# PlayerTwistFrames & PlayerTwistFlip: the rider's mapping frame & x flip by (angle + $B) / $16, which loc_3260A draws
# (hcz draws its own twirl pose instead, polish-assets.json animations.column)
PLAYER_TWIST_FRAMES = read_table('assets/tables/engine-objects-kinds.json', 'PLAYER_TWIST_FRAMES', list, 12)
PLAYER_TWIST_FLIP = read_table('assets/tables/engine-objects-kinds.json', 'PLAYER_TWIST_FLIP', list, 12)


# the PlayerTwistFrames index (0-11) for a byte angle reporter, as loc_32610's addi.b #$B & divu #$16
def twist_index(angle):
    return floor(((angle + 0x0b) % 256) / 0x16)


# the fan lift of Obj_HCZFan sub_2F15C (asr #6) & Obj_CNZHoverFan sub_31E96 (asr #4): inside window, height (how far
# into the airflow) >> shift becomes an upward speed clamped to low..high, airborne & unrolled, w/ before & after around
# it; both sources then tumble the player (flip_angle 1, flips_remaining $7F, flip_speed 8), the zones' fan pose
def _fan_lift(*, window, height, shift, low, high, before=(), after=()):
    return when(window, [
        *before,
        V.obj_ay.set(height / (1 << shift)), when(V.obj_ay < low, [V.obj_ay.set(low)]),
        when(V.obj_ay > high, [V.obj_ay.set(high)]),
        V.vy.set(V.obj_ay), V.grounded.set(0), V.rolling.set(0), V.spin_charge.set(0), V.air_boost_used.set(0),
        *after,
    ])


# a fan row belongs to row's family when it sits at row's height within 48 px of it; row 0 is no family
def _same_fan_family(row):
    return (row > 0) & (get('origin_y').eq(get('origin_y', row)) & ~(abs_(get('origin_x') - get('origin_x', row)) > 48))


# two fan families whose airflows overlap pass sonic back & forth each tick, so the last family is remembered too and
# only a third one re-arms air actions; family & previous name the zone's two fan-family scalars
def _fan_handoff(*, family, previous):
    current, last = V[family], V[previous]
    return [when(~current.eq(V.obj_i), [
        when(~_same_fan_family(current), [
            when(~_same_fan_family(last), [V.air_action_used.set(0)]),
            last.set(current),
        ]),
        current.set(V.obj_i),
    ])]


# Obj_Door: subtype & $7F the mapping frame & byte_30E18's box (hcz, cnz, dez); a subtype w/ bit 7 is loc_30FD2's
# horizontal door (byte_30FCE), which the zone files as kind
# 'door-horizontal'
_DOOR_BOXES = read_table('assets/tables/engine-objects-kinds.json', '_DOOR_BOXES', list, 3)


def _door_init(row, o, box=None):
    frame = o['subtype'] & 127
    row['frame'] = frame
    row['width'], row['top'] = (0x20, 8) if o['subtype'] & 128 else _DOOR_BOXES[frame]


# loc_30E8C: a vertical door rises 8 px/tick to 64 while sonic is within 32 px of its rest y & in [x-512, x) (flipped
# [x, x+512)), widening 24 px while open, w/ the latch fully open & shut. loc_31034: a horizontal door slides alike (left
# x-flipped) for sonic within 32 px of rest x & in [y-256, y) of source y (y-flipped [y, y+256)), w/o a latch
def _door_motion(c):
    sonic_near = all_(~(V.player_x < V.obj_ax), V.player_x < V.obj_ay, abs_(V.player_y - get('origin_y')) < 32)
    vertical = c['onKind']('door', [
        when(get('flip').eq(1), [V.obj_ax.set(get('origin_x') - 512), V.obj_ay.set(get('origin_x') + 24 * get('state'))],
             else_=[V.obj_ax.set(get('origin_x') - 24 * get('state')), V.obj_ay.set(get('origin_x') + 512)]),
        put('state', add(0, sonic_near)),
        when(get('state'), [when(get('timer') < 64, [
            put('timer', get('timer') + 8), when(get('timer').eq(64), [broadcast('sfx_fan_latch')]),
        ])], else_=[
            when(get('timer') > 0, [
                put('timer', get('timer') - 8), when(get('timer').eq(0), [broadcast('sfx_fan_latch')]),
            ]),
        ]),
        put('y', get('origin_y') + get('timer')),
    ])
    if not c['live']('door-horizontal'):
        return vertical
    # the port's y is up, so source y's [lo, hi) is (-hi, -lo]: obj_ax & obj_ay bound sonic's y from above & below
    across = all_(~(V.player_y > V.obj_ax), V.player_y > V.obj_ay, abs_(V.player_x - get('origin_x')) < 32)
    horizontal = c['onKind']('door-horizontal', [
        when(get('flip_y').eq(1), [V.obj_ax.set(get('origin_y') + 256), V.obj_ay.set(get('origin_y') - 24 * get('state'))],
             else_=[V.obj_ax.set(get('origin_y') + 24 * get('state')), V.obj_ay.set(get('origin_y') - 256)]),
        put('state', add(0, across)),
        when(get('state'), [when(get('timer') < 64, [put('timer', get('timer') + 8)])],
             else_=[when(get('timer') > 0, [put('timer', get('timer') - 8)])]),
        put('x', get('origin_x') + get('timer') * get('flip')),
    ])
    return [vertical, horizontal]


# Obj_CorkFloor: each zone's piece table ($3C), (x_vel, y_vel) in 8.8 w/ source y down, one per piece of the
# broken mapping frame: angel island's word_2A8B0 (12), carnival night's word_2A8E0 (16)
CORK_PIECES = read_table('assets/tables/engine-objects-kinds.json', 'CORK_PIECES', dict, 2)


# SolidObjectFull's half width (width_pixels, d1 = it + $B) & height (height_pixels): box {width, top} is the zone's
# (angel island $10 by $28, act 2 $2C; carnival night $20 by $20)
def _cork_init(row, o, box):
    row.update(width=box['width'], top=box['top'])


# loc_2A502 / loc_2A618 snapshot before the solid call: the roll (anim 2) & Chain_bonus_counter for the top break
# (vx & vy), and a fresh bottom-hit flag (state) for the bottom break
def _cork_snapshot(c):
    return c['onKind']('cork-floor', [
        when(get('subtype') > 0, [put('vx', add(0, V.rolling)), put('vy', V.s3k_chain)], else_=[put('state', 0)]),
    ])


# loc_2A618's bottom contact, which the zone's platform contact head runs for the platform row: the solid's ceiling
# crossing that follows it, recorded w/ the y speed it zeroes (state 1 & vy); w is a scalar the zone lends
def _cork_bottom_hit(c, row, w):
    def at(name):
        return get(name, row)

    return when(all_(c['rowIs']('cork-floor', index=row), at('subtype').eq(0), at('state').eq(0), at('active') > 0,
                     abs_(V.player_x - at('x')) < at('width') + V.collision_radius), [
        w.set(V.obj_platform_top - 2 * at('top') - V.collision_radius),
        when(all_(~(V.previous_y > w), V.player_y > w), [put('state', 1, row), put('vy', V.vy, row)]),
    ])


# subtype != 0 breaks under a stander who was in the ball before the contact (sub_2A58E), bouncing him 3 up curled &
# restoring the chain the landing ended (loc_2A5D8); subtype 0 breaks on a hit from below, his rise kept (loc_2A650).
# break_ is the zone's BreakObjectToPieces for the row (its pieces from CORK_PIECES & the parent's departure)
def _cork_contact(c, break_):
    return c['onKind']('cork-floor', [
        when(get('subtype') > 0, [when(all_(V.obj_standing.eq(V.obj_i), get('vx').eq(1)), [
            V.vy.set(3), V.rolling.set(1), V.player_pose.set('jump'), V.grounded.set(0), V.obj_standing.set(0),
            V.s3k_chain.set(get('vy')), *break_(V.obj_i),
        ])], else_=[when(get('state').eq(1), [
            V.vy.set(get('vy')), when(V.obj_standing.eq(V.obj_i), [V.grounded.set(0), V.obj_standing.set(0)]),
            *break_(V.obj_i),
        ])]),
    ])


# Obj_CNZGiantWheel sub_328E8 (invisible, $32 = $60): a grounded player in its 192 px square gets the zone's flag
# (engine/player/collision.py stickToConvex) & ground speed held to 4..15 px a tick (-15..-4 x-flipped) to run the circle;
# airborne inside clears the row's latch (state, the per-player byte) but not the flag; leaving w/ the latch clears both
def _giant_wheel_contact(c, flag):
    inside = all_(~(V.player_x < get('x') - 0x60), V.player_x < get('x') + 0x60,
                  V.player_y > get('y') - 0x60, ~(V.player_y > get('y') + 0x60))
    clamp = when(get('flip').eq(-1), [
        when(V.ground_speed > -4, [V.ground_speed.set(-4)], else_=[when(V.ground_speed < -15, [V.ground_speed.set(-15)])]),
    ], else_=[
        when(V.ground_speed < 4, [V.ground_speed.set(4)], else_=[when(V.ground_speed > 15, [V.ground_speed.set(15)])]),
    ])
    return c['onKind']('giant-wheel', [
        when(inside, [
            when(V.grounded, [
                when(get('state').eq(0), [put('state', 1), V.s3k_push_side.set(0), V[flag].set(1)]),
                clamp,
            ], else_=[put('state', 0)]),
        ], else_=[when(get('state').eq(1), [V[flag].set(0), put('state', 0)])]),
    ])


zone_kinds = {
    'platform': {'init': _platform_init, 'motion': _platform_motion},
    'breakable-wall': {'init': _breakable_wall_init, 'breaker': _breakable_wall_breaker},
    'twist-carry': {'carry': _twist_carry},
    'fan': {'lift': _fan_lift, 'handoff': _fan_handoff},
    'door': {'init': _door_init, 'motion': _door_motion},
    'cork-floor': {'init': _cork_init, 'snapshot': _cork_snapshot, 'bottomHit': _cork_bottom_hit,
                   'contact': _cork_contact, 'pieces': CORK_PIECES},
    'giant-wheel': {'contact': _giant_wheel_contact},
}

# the obj_controlled & obj_tunnel scalars the physics & pose read, in declaration order; the engine declares them
# (engine/objects/runtime.py, right before the carrier's own declarations)
CARRIER_STATE = ['obj_controlled', 'obj_tunnel', 'obj_tunnel_previous', 'obj_tunnel_fan', 'obj_tunnel_vx',
                 'obj_tunnel_vy', 'obj_tunnel_entries', 'obj_tunnel_ticks']
# the obj_boss_* scalars objects_reset, the physics, game & audio read, in declaration order; the engine declares them
# (engine/objects/runtime.py, right before the boss's own declarations)
BOSS_STATE = ['obj_boss_hp', 'obj_boss_phase', 'obj_boss_started', 'obj_boss_defeated', 'obj_boss_controlled',
              'obj_boss_capture_cooldown']


# the carrier of a zone w/o carriers: nothing takes control, and a carried sonic (a lock or a boss's) holds still
# c is the objects context a zone's machinery takes; the default reads none of it
def default_carrier(c=None):
    reset = [V.obj_controlled.set(0), V.obj_tunnel.set(0), V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0)]
    select = [V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel.set(0), V.obj_tunnel_fan.set(0),
              V.obj_controlled.set(0)]
    tick = carried_tick([V.vx.set(0), V.vy.set(0)])
    return {'declarations': [], 'procedures': [
        procedure('s3k_machinery_reset', reset), procedure('s3k_machinery_controlled', select),
        procedure('s3k_controlled_tick', tick),
    ]}


# the boss of a zone w/o a boss: a reset that frees sonic
# c is the objects context a zone's boss takes; the default reads none of it
def default_boss_state(c=None):
    return {'declarations': [], 'procedures': [
        procedure('s3k_boss_reset', [V.obj_boss_controlled.set(0), V.obj_boss_capture_cooldown.set(0)]),
    ]}
