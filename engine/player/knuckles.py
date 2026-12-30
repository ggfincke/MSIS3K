# engine/player/knuckles.py
# knuckles' glide, glide fall, slide, wall climb & ledge climb behind the character seams (engine/player/characters.py)

from engine.core.blocks import V, abs_, add, broadcast, call, cos, floor, held, math, sin, when
from engine.player import super_forms

# the move states (s3k_char_state, double_jump_flag)
GLIDE, FALL, SLIDE, CLIMB, LEDGE = 1, 2, 3, 4, 5
# Knuckles_ClimbLedge_Frames: each frame's anim_frame_timer of 6 holds it 6 ticks, & the last one's offsets end it
LEDGE_TICKS = 6
LEDGE_FRAMES = 3
# the ledge's end at the climb's place, in px (y up): where Knuckles_ClimbLedge_Frames' offsets add up to, one more along
# for the port's 11 px radius against x_radius 10 & 8 less up, since the standing y_radius 19 holds 8 over the port's 11,
# so the feet land where the source's do
LEDGE_END = (12, 22)

# the cues knuckles sends (sfx_Grab, sfx_GlideLand, sfx_GroundSlide); engine/player/characters.py finish declares any the
# audio doesn't
CUES = ('sfx_char_grab', 'sfx_char_glide_land', 'sfx_char_slide')

# knuckles' own record scalars (the swap keeps them per player):
# detail: engine/NOTES.md#knux
STATE = {
    # the glide's speed (ground_vel) & turn (double_jump_property, a byte angle: 0 right, $80 left)
    'knux_speed': 0, 'knux_turn': 0,
    # the last tick's vertical speed & enemy chain, for a glide's bounce (Touch_EnemyNormal, Touch_Monitor)
    'knux_vy': 0, 'knux_chain': 0,
    # the climb: the latched x (x_pos+2), the wall's side (1 right, -1 left), the probed wall distance, the climb's
    # step (1 up, -1 down, 0 still) & its frame (mapping_frame as 0..5)
    'knux_wall_x': 0, 'knux_side': 1, 'knux_dist': 0, 'knux_delta': 0, 'knux_frame': 0,
    # a jump's glide right (Knux_JumpHeight's jumping test): set by a jump, kept through an enemy bounce, dropped by
    # a landing, a launch, a hit or a kill
    'knux_jump_armed': 0,
    # the landing pose's ticks & kind (1 the slide's getup, anim $22; 2 the glide fall's crouch, anim $23)
    'knux_land': 0, 'knux_land_kind': 0,
    # the animation's count (ticks, or frames for the speed-timed walk, run & roll) & the pose it counts for
    'knux_anim': 0, 'knux_anim_pose': '',
}


def _sk(c):
    return super_forms.enabled(c['view'].get('zoneId'))


def _inverted(c):
    return super_forms.inverted_zone(c['view'].get('zoneId'))


def _state(n):
    return V.s3k_char_state.eq(n)


# Camera_min_Y_pos + $10, the line the climb & &k glide bound stop at: $10 under the view's top at the camera's top
# bound (engine/player/tails.py _fly_swim); death egg stores native $70 centres (zones/death-egg/game.py), so its top
# & inverted bottom bounds sit $60 from s3k_cam_max_y & s3k_cam_min_y ($70 - $10, Camera_max_Y_pos + $D0)
def _top_bound(c):
    inset = 0x60 if _inverted(c) else c['view']['height'] / 2 - 0x10
    return V.s3k_cam_max_y + inset


def _bottom_bound(c):
    return V.s3k_cam_min_y - 0x60


# a ray from (x, y) in direction (0 down, 1 right, 2 up, 3 left) under mask (1 floors, 2 walls) over lo..hi px
def _probe(x, y, direction, mask, lo, hi, sensor='s3k_sensor'):
    return [
        V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y), V.s3k_sensor_direction.set(direction),
        V.s3k_sensor_mask.set(mask), V.s3k_sensor_min.set(lo), V.s3k_sensor_max.set(hi), call(sensor),
    ]


# wall gap at dy px over the centre into knux_dist (99 w/o a wall): climb=True adds GetDistanceFromWall's -1 left
# offset (loc_16F62), whereas glide wall grabs (CheckLeftCeilingDist / CheckRightCeilingDist) probe symmetric +/- 10
def _wall_distance(dy, c=None, *, climb=False):
    side = V.knux_side
    offset = dy * V.s3k_gravity if c is not None and _inverted(c) else dy
    if c is not None and _sk(c):
        return _whole_wall_distance(offset, climb=climb)
    return [
        *_probe(V.player_x + side * V.collision_radius, V.player_y + offset, 2 - side, 2, -8, 16),
        V.knux_dist.set(99), when(V.s3k_sensor_found, [V.knux_dist.set(V.s3k_sensor_distance)]),
    ]


# whole-px wall probe: mid-pixel at +/- 10 on grab, or +10 right / -11 left while climbing (loc_16F62's subq #1)
# * a sensor buried past the ray's 8 px is still a negative distance, not a gap
def _whole_wall_distance(offset, *, climb=False):
    side = V.knux_side
    x = V.player_x + side * V.collision_radius - 0.5 if climb else V.player_x + side * (V.collision_radius - 0.5)
    return [
        *_probe(x, V.player_y + offset, 2 - side, 2, -8, 16),
        V.knux_dist.set(99), when(V.s3k_sensor_origin_inside, [V.knux_dist.set(-9)]),
        when(V.s3k_sensor_found, [V.knux_dist.set(V.s3k_sensor_distance - 0.5)]),
    ]


# a flush wall: the source's distance 0, w/ a pixel of slack for the port's sub-pixel positions
# * s&k zones take 0 alone: a push leaves him flush on a whole px, so the half here only absorbs float error
def _touching(c=None):
    if c is not None and _sk(c):
        return abs_(V.knux_dist) < 0.5
    return ~(V.knux_dist > 1)


def _facing_by_vx():
    return [V.facing.set(1), when(V.vx < 0, [V.facing.set(-1)])]


def _stop():
    return [V.ground_speed.set(0), V.vx.set(0), V.vy.set(0)]


# into a move state (its pose's change restarts the animation, _anim_count)
def _enter(state, attack=0):
    return [V.s3k_char_state.set(state), V.s3k_char_attack.set(attack)]


# the glide fall (state 2): Knuckles_Fall_From_Glide's air steering & gravity are the port's own air input, so no
# coyote jump may fire from it
def _to_fall():
    return [*_enter(FALL), V.coyote_ticks.set(0), V.jump_buffer.set(0), V.jump_cut_possible.set(0)]


# a breakable wall releases the glide facing its travel, with its incoming speed intact
def wall_break():
    return when(_state(GLIDE), [*_to_fall(), *_facing_by_vx()])


# Knuckles_LetGoOfWall: the fall, its animation already on its second frame (anim $21's $CB), so its pose is named
# here & the pose seam's change test keeps the count
def _let_go():
    return [*_to_fall(), V.knux_anim.set(8), V.knux_anim_pose.set('glide_fall')]


# Knux_TouchFloor's end of the move state
def _touch_floor():
    return [*_enter(0), V.rolling.set(0), V.knux_jump_armed.set(0), V.knux_delta.set(0)]


# sub_23190 clears double_jump_flag but keeps the jump armed for a fresh glide
def horizontal_spring():
    return [*_enter(0), V.s3k_char_timer.set(0), V.knux_delta.set(0)]


def _sprung():
    return [
        *_enter(0), V.rolling.set(0), V.knux_delta.set(0), when(~V.vx.eq(0), _facing_by_vx()), call('physics_air_input'),
    ]


# the landing poses' hold: Knuckles_Sliding's getup ($22) & the glide fall's crouch ($23) hold a frame for $F+1 ticks
# under move_lock $F
def _land_pose(kind):
    return [V.move_lock.set(15), V.knux_land.set(16), V.knux_land_kind.set(kind)]


# Knux_Test_For_Glide: a second press in a jump that no longer rises faster than Knux_JumpHeight's cut ($400, $200
# wet) glides the way he faces at $400 (4.0), falling at most as fast as y_vel + $200 allows
def air_start(c):
    rising = (V.vy > 4) | (V.in_water & (V.vy > 2))
    may_glide = V.edge_z & V.knux_jump_armed.eq(1) & _state(0) & (V.air_action_taken.eq(0) & ~rising)
    return [when(may_glide, [
        *_enter(GLIDE, 1), V.air_action_taken.set(1), V.rolling.set(0), V.s3k_jumping.set(0),
        V.jump_cut_possible.set(0), V.jump_buffer.set(0), V.move_lock.set(0),
        V.vy.change(-2), when(V.vy > 0, [V.vy.set(0)]),
        V.knux_speed.set(4), V.knux_turn.set(0), when(V.facing < 0, [V.knux_turn.set(128)]),
        V.vx.set(V.facing * 4), V.knux_vy.set(V.vy),
    ])]


# Knuckles_Move_Glide's turn: left turns the byte angle toward $80 & right toward 0, each through the half it starts in,
# and a released turn runs on to whichever end it was heading for, 2 a tick
def _glide_turn():
    turn = V.knux_turn
    onward = [turn.change(2), when(turn > 255, [turn.change(-256)])]
    return when(held('left') & ~turn.eq(128), [when(turn > 127, [turn.set(256 - turn)]), turn.change(2)], else_=[
        when(held('right') & ~turn.eq(0), [when(turn < 128, [turn.set(256 - turn)]), *onward], else_=[
            when(~(turn % 128).eq(0), onward),
        ]),
    ])


# the bounce the port's physics_enemy_hit gives (a sonic rebound, rolling) becomes the source's & the glide goes on:
# an enemy (its defeat counts on the chain) is Touch_EnemyNormal's $100 off the last tick's rise, or $100 up from a
# fall; a monitor is Touch_Monitor's negated y_vel
def _enemy_bounce():
    return when(V.rolling, [
        V.rolling.set(0), V.s3k_jumping.set(0),
        when(V.s3k_chain > V.knux_chain, [
            when(V.knux_vy > 0, [V.vy.set(V.knux_vy - 1)], else_=[V.vy.set(V.knux_vy + 1)]),
        ], else_=[V.vy.set(0 - V.knux_vy)]),
    ])


# a boss's rebound in the glide (Touch_Enemy's .bossnotdefeated): engine/player/physics.py boss_rebound balled him up & turned
# x_vel against the glide's heading (a boss_hit also spends the air action); the fall (double_jump_flag 2, anim $21)
# keeps those speeds, unrolled & facing the way he glided
def _boss_bounce():
    against = V.vx * cos(V.knux_turn * (360 / 256)) < 0
    return V.rolling & (against | V.air_action_used.eq(1)), [
        V.rolling.set(0), V.s3k_jumping.set(0), *_to_fall(), V.facing.set(-1), when(V.vx < 0, [V.facing.set(1)]),
    ]


# the glide (state 1, Knuckles_Move_Glide): $8 a tick up to $400, then $4 to $1800 while it doesn't turn; x_vel is the
# turn's cosine of it & y_vel eases toward $80 down by $20 a tick. in &k, horizontal springs clear state on contact
# (sub_23190, collision.py); a remaining move_lock (air gulp, or s3 horizontal spring) exits the glide here
def _glide_tick(c):
    speed = V.knux_speed
    step = 4 / 256
    if _sk(c):
        step = step + V.s3k_super_active * (8 / 256)
    # Knuckles_Move_Glide (loc_17094): past Camera_min_Y_pos + $10, halve x_vel & ground_vel
    # * unlike the climb's bound, this one has no reverse gravity twin
    top_kill = [when(V.player_y > _top_bound(c), [V.vx.set(V.vx / 2), speed.set(speed / 2)])] if _sk(c) else []
    locked = _sprung() if _sk(c) else [*_to_fall(), *_facing_by_vx()]
    bossed, boss_fall = _boss_bounce()
    return [when(bossed, boss_fall, else_=[
        _enemy_bounce(),
        when(V.move_lock > 0, locked, else_=[
            when(speed < 4, [speed.change(8 / 256)], else_=[
                when((speed < 24) & (V.knux_turn % 128).eq(0), [speed.change(step)]),
            ]),
            _glide_turn(),
            V.vx.set(cos(V.knux_turn * (360 / 256)) * speed),
            when(~(V.vy > -0.5), [V.vy.change(0.125)], else_=[V.vy.change(-0.125)]),
            *top_kill,
        ]),
    ])]


# Knuckles_Sliding (state 3): held jump slides on, losing $20 a tick, & a stop or a release gets him up (move_lock $F,
# anim $22); sfx_GroundSlide every 8 ticks. the slide holds move_lock so no skid or turn starts under it; an enemy it
# breaks leaves him on the floor, as any grounded defeat does (engine/player/physics.py physics_enemy_hit)
def _slide_tick(c=None):
    gs = V.ground_speed
    getup = [*_stop(), *_touch_floor(), *_land_pose(1)]
    body = [
        when(held('jump'), [
            when(gs < 0, [gs.change(0.125)], else_=[gs.change(-0.125)]),
        ]),
        when(~held('jump') | ((V.vx < 0) & ~(gs < 0)) | (~(V.vx < 0) & (gs < 0)), getup, else_=[
            V.move_lock.set(1), V.vx.set(cos(V.surface_angle) * gs), V.vy.set(sin(V.surface_angle) * gs),
            when((V.stage_ticks % 8).eq(0), [broadcast('sfx_char_slide')]),
        ]),
    ]
    # normal sliding holds move_lock 1; a larger lock still in slide came from a sand slide exit or air gulp
    if c is not None and _sk(c):
        return [when(V.move_lock > 1, [*_touch_floor(), call('physics_ground_input')], else_=body)]
    return body


# Knuckles_ClimbUp: the ledge (state 5) from its first frame
def _climb_up():
    return [*_enter(LEDGE), V.s3k_char_timer.set(0)]


# Knuckles_Wall_Climb's up & down: up climbs 1 px a tick while the wall reaches the upper point (11 over the centre),
# a gap of 4 or more there is the top (the ledge) & a smaller dip holds him; down climbs 1 px while the wall reaches
# the lower point & lets go past its bottom. the body probes push him off a ceiling & land him on a floor
def _climb_step(c):
    top = _top_bound(c)
    inv = _inverted(c)
    # the super form doubles wall travel but keeps the animation delta at one
    step = 1 + V.s3k_super_active if _sk(c) else 1
    rise = step * V.s3k_gravity if inv else step
    # Knuckles_Wall_Climb changes the integer word only, keeping the subpixel part on either boundary
    y_word = 0 - floor(0 - V.player_y)
    cap = V.player_y.change(top - y_word) if _sk(c) else V.player_y.set(top)
    clamp_top = when(V.player_y > top, [cap])
    if inv:
        bottom = _bottom_bound(c)
        clamp_top = when(V.s3k_gravity > 0, [clamp_top], else_=[
            when(y_word < bottom, [V.player_y.change(bottom - y_word)]),
        ])
    up = [
        *_wall_distance(11, c, climb=True),
        when(~(V.knux_dist < 4), _climb_up(), else_=[
            when(_touching(c), [
                V.player_y.change(rise), V.knux_delta.set(1), clamp_top,
            ]),
        ]),
    ]
    down = [
        *_wall_distance(-11, c, climb=True),
        when(_touching(c), [V.player_y.change(0 - rise), V.knux_delta.set(-1)], else_=_let_go()),
    ]
    return when(held('up'), up, else_=[when(held('down'), down)])


# the climb's frames step every 4th moving tick (double_jump_property's 3 countdown), looping
def _climb_frames():
    frame = V.knux_frame
    return when(~V.knux_delta.eq(0), [
        V.s3k_char_timer.change(-1),
        when(V.s3k_char_timer < 0, [
            V.s3k_char_timer.set(3), frame.change(V.knux_delta),
            when(frame < 0, [frame.set(5)]), when(frame > 5, [frame.set(0)]),
        ]),
    ])


# the jump off the wall: x_vel $400 away, y_vel -$380 (3.5 up), rolling & jumping (Knuckles_Wall_Climb .notMoving)
def _wall_jump():
    return [
        *_enter(0), V.facing.set(0 - V.knux_side), V.vx.set(V.facing * 4), V.vy.set(3.5), V.ground_speed.set(0),
        V.rolling.set(1), V.s3k_jumping.set(1), V.knux_jump_armed.set(1), V.player_pose.set('jump'),
        V.air_action_used.set(0), V.jump_buffer.set(0), V.coyote_ticks.set(0), V.jump_cut_possible.set(0),
        broadcast('sfx_jump'),
    ]


# the climb (state 4, Knuckles_Wall_Climb): still against the wall it faces; moved off its latched x or onto an
# object it lets go, else it steps & animates, then a jump press leaps off
def _climb_tick(c):
    body = [
        V.facing.set(V.knux_side), *_stop(), V.knux_delta.set(0),
        when((abs_(V.player_x - V.knux_wall_x) > 0.5) | (V.obj_standing > 0), _let_go(), else_=[
            _climb_step(c),
            when(_state(CLIMB), [_climb_frames(), when(V.edge_z, _wall_jump())]),
        ]),
    ]
    # horizontal springs clear climb on contact; a remaining nonzero lock here came from an air gulp
    if _sk(c):
        return [when(V.move_lock > 0, _sprung(), else_=body)]
    return body


# Knuckles_Climb_Ledge (state 5): three frames of 6 ticks at the climb's place (engine/presentation/knuckles_render.py
# draws their offsets), then LEDGE_END along & up (plus loc_16F96's -1 left nudge in &k) w/ normal floor landing
def _ledge_tick(c):
    dx, dy = LEDGE_END
    lift = dy * V.s3k_gravity if _inverted(c) else dy
    left_nudge = [when(V.knux_side < 0, [V.player_x.change(-1)])] if _sk(c) else []
    # the last move is a teleport under the display-rate blend's snap, so the blend's record takes his new place & that
    # tick's frames draw him standing there, not on a line from the climb's place (engine/game.py _interpolation)
    stood = [V.hfr_prev_player_x.set(V.player_x), V.hfr_prev_player_y.set(V.player_y)] if c['view']['interpolated'] else []
    body = [
        V.facing.set(V.knux_side), *_stop(), V.s3k_char_timer.change(1),
        when(~(V.s3k_char_timer < LEDGE_TICKS * LEDGE_FRAMES), [
            V.player_x.change(V.knux_side * dx), *left_nudge, V.player_y.change(lift), *_touch_floor(),
            V.surface_angle.set(0), V.grounded.set(1), call('s3k_ground_contact'),
            when(V.grounded, [call('s3k_air_landing')]), *stood,
        ]),
    ]
    if _sk(c):
        return [when(V.move_lock > 0, _sprung(), else_=body)]
    return body


# s3k_char_tick's knuckles branch, in place of the ground & air input while s3k_char_state > 0: a move that finds him
# grounded (an object's top, a carrier) ends & the ground input runs; the glide fall is the port's air input, & a
# move that ends runs no other move's tick until the next
def tick(c):
    if _sk(c):
        # a sand slide exit can lock movement during a fall. a spring already cleared the fall on contact
        moves = [(GLIDE, _glide_tick(c)), (CLIMB, _climb_tick(c)), (FALL, [V.coyote_ticks.set(0), call('physics_air_input')]),
                 (SLIDE, _slide_tick(c)), (LEDGE, _ledge_tick(c))]
    else:
        moves = [(GLIDE, _glide_tick(c)), (FALL, [V.coyote_ticks.set(0), call('physics_air_input')]),
                 (SLIDE, _slide_tick()), (CLIMB, _climb_tick(c)), (LEDGE, _ledge_tick(c))]
    chain = []
    for state, body in reversed(moves):
        chain = [when(_state(state), body, else_=chain)]
    return [when(V.grounded & ~_state(SLIDE), [*_touch_floor(), call('physics_ground_input')], else_=chain)]


# loc_16A14's ledge catch in whole px: 0 to 11 px of drop from an open upper point moves y_pos by just that
# * the ray counts from inside the upper point's pixel, so a downward one reads up to a px long & an upward one a part over
def _whole_ledge(inv):
    drop = V.knux_dist
    down = math('ceiling', V.s3k_sensor_distance) - 1
    whole = [drop.set(floor(V.s3k_sensor_distance)), when(V.s3k_gravity > 0, [drop.set(down)])] if inv else [drop.set(down)]
    return [
        *whole,
        when(((drop > -1) & (drop < 12)) & ~V.s3k_sensor_origin_inside, [
            V.player_y.change(0 - drop * V.s3k_gravity if inv else 0 - drop), drop.set(0),
        ], else_=[drop.set(99)]),
    ]


# Knuckles_Gliding_HitWall: both upper & lower points must touch (direct grab, nudging +1 on left per ASM addq #1),
# else a floor edge within 12 px drops him onto it w/o the nudge; then grab (state 4, sfx_Grab), else fall (.fail)
def _hit_wall(c):
    side = V.knux_side
    inv = c is not None and _inverted(c)
    sk = c is not None and _sk(c)
    # snap both axes on grab so hfr does not draw climb pose sliding sideways or down onto the wall
    snap = ([V.hfr_prev_player_x.set(V.player_x), V.hfr_prev_player_y.set(V.player_y)]
            if sk and c['view']['interpolated'] else [])
    ledge_y = V.player_y + 11 * V.s3k_gravity if inv else V.player_y + 11
    # x_pos +/- 11 is half a px past his edge on either side
    past = 0.5 if sk else 1
    probe = _probe(V.player_x + side * (V.collision_radius + past), ledge_y, 0, 1, 0, 12,
                   's3k_player_sensor' if inv else 's3k_sensor')
    ledge = [*probe, *_whole_ledge(inv)] if sk else [
        *probe,
        when(V.s3k_sensor_found & (V.s3k_sensor_distance < 12), [
            V.player_y.change(0 - V.s3k_sensor_distance), V.knux_dist.set(0),
        ], else_=[V.knux_dist.set(99)]),
    ]
    direct = [V.knux_dist.set(0), when(side < 0, [V.player_x.change(1)])] if sk else [V.knux_dist.set(0)]
    grab = [
        *_stop(), *_enter(CLIMB), V.knux_wall_x.set(V.player_x), V.s3k_char_timer.set(3), V.knux_frame.set(0),
        V.knux_delta.set(0), *snap, broadcast('sfx_char_grab'),
    ]
    return [
        V.knux_side.set(V.s3k_push_side), V.facing.set(side),
        *_wall_distance(10, c), V.knux_delta.set(add(0, _touching(c))), *_wall_distance(-10, c),
        when(_touching(c) & V.knux_delta.eq(1), direct, else_=ledge),
        when(V.knux_dist.eq(0), grab, else_=_to_fall()),
    ]


# Knuckles_Glide's release: the fall (state 2, anim $21) facing his travel w/ x_vel quartered
def _release():
    return [*_to_fall(), *_facing_by_vx(), V.vx.set(V.vx / 4)]


# s3k_char_after_steps' knuckles branch: the glide's wall stop (collision's side cancel, s3k_push_side) or released
# jump, a slide that lost the floor falls (Knuckles_Sliding's .fail), & the bounce's record of the tick
def after_steps(c):
    vy = V.vy * V.s3k_gravity if _inverted(c) else V.vy
    return [
        when(_state(GLIDE), [when(~V.s3k_push_side.eq(0), _hit_wall(c=c), else_=[when(~held('jump'), _release())])]),
        when(_state(SLIDE) & ~V.grounded, [*_to_fall(), *([V.move_lock.set(0)] if _sk(c) else [])]),
        V.knux_vy.set(vy), V.knux_chain.set(V.s3k_chain),
    ]


# the animation's count: a pose change restarts it, the walk & run step a frame per max(0, 8 - |inertia|) + 1 ticks &
# the roll per max(0, 4 - |inertia|) + 1 (Animate_Knuckles' $FF & $FE scripts), the rest a tick at a time. an unrolled
# fall draws the walk, so it counts as the run does & neither restarts the other
def _anim_count():
    pose, gs = V.player_pose, abs_(V.ground_speed)
    walk = 1 / (floor(8 - gs) + 1)
    roll = 1 / (floor(4 - gs) + 1)
    walking = pose.eq('run') | pose.eq('fall')
    walked = V.knux_anim_pose.eq('run') | V.knux_anim_pose.eq('fall')
    same = pose.eq(V.knux_anim_pose) | (walking & walked)
    return when(~same, [V.knux_anim.set(0), V.knux_anim_pose.set(pose)], else_=[
        V.knux_anim_pose.set(pose),
        when(walking, [when(gs < 8, [V.knux_anim.change(walk)], else_=[V.knux_anim.change(1)])], else_=[
            when(pose.eq('roll') | pose.eq('jump'), [
                when(gs < 4, [V.knux_anim.change(roll)], else_=[V.knux_anim.change(1)]),
            ], else_=[V.knux_anim.change(1)]),
        ]),
    ])


# s3k_char_pose's knuckles branch: a jump arms the glide; each move state names its pose, the getup & crouch hold
# theirs on the ground, then the animation counts
def pose(c):
    names = {GLIDE: 'glide', FALL: 'glide_fall', SLIDE: 'slide', CLIMB: 'climb', LEDGE: 'ledge'}
    landed = V.grounded & ~V.rolling & V.spin_charge.eq(0) & (V.knux_land > 0)
    return [
        when(V.s3k_jumping, [V.knux_jump_armed.set(1)]),
        *(when(_state(state), [V.player_pose.set(name)]) for state, name in names.items()),
        # a touchdown in a horizontal spring's reach launches at once, w/ sub_23190's anim 0 over the pose
        # * a slope adds under 2 px in its 15 ticks, so only a spring (10 or 16) is this fast
        *([when((V.knux_land > 0) & (abs_(V.ground_speed) > 4), [V.knux_land.set(0)])]
          if _sk(c) else []),
        when(_state(0) & landed, [
            when(V.knux_land_kind.eq(1), [V.player_pose.set('getup')], else_=[V.player_pose.set('glide_land')]),
        ]),
        when(V.knux_land > 0, [V.knux_land.change(-1)]),
        _anim_count(),
    ]


# s3k_char_carried_pose's knuckles branch, after a tick that ran no physics (a carrier, a hold, the results' lock)
# * Knuckles_Control (loc_165AE) clears double_jump_flag under object_control; a jump-off release arms glide at once
def carried_pose(c):
    if not _sk(c):
        return [_anim_count()]
    held_by_obj = (V.obj_controlled | V.obj_boss_controlled | (V.s3k_ring_hold > 0)
                   | (V.s3k_transition_lock > 0) | (V.s3k_player_hold > 0))
    return [
        when(V.s3k_char_state > 0, [call('s3k_char_clear')]),
        when(held_by_obj, [V.s3k_jumping.set(0), V.knux_jump_armed.set(0), V.knux_land.set(0)], else_=[
            when(V.s3k_jumping, [V.knux_jump_armed.set(1)]),
        ]),
        _anim_count(),
    ]


# the touchdowns' (angle + $20) & $C0 test
# * raw $E0 (45 here) is flat & raw $20 (-45) is steep. angel island through launch base leave both steep
def _flat_floor(c):
    if _sk(c):
        return (V.surface_angle > -45) & ~(V.surface_angle > 45)
    return abs_(V.surface_angle) < 45


# Knux_Gliding_HitFloor: a floor within 45 degrees of flat ($20 either way) starts the slide (state 3) on the speed the
# landing kept, a steeper one lands him as any landing does
def _glide_floor(c):
    return [
        *_facing_by_vx(), V.rolling.set(0),
        when(_flat_floor(c), [*_enter(SLIDE, 1), V.move_lock.set(1)], else_=_touch_floor()),
    ]


# the glide fall's touchdown: stopped on any floor as the source zeroes all three speeds, sfx_GlideLand, and on a flat
# floor the crouch under move_lock $F
def _fall_floor(c):
    return [
        *_stop(), *_touch_floor(), broadcast('sfx_char_glide_land'),
        when(_flat_floor(c), _land_pose(2)),
    ]


# s3k_char_landing's knuckles branch, at the end of s3k_air_landing: a landing drops the jump's glide, & each move
# state lands its own way (a climb or ledge meets the floor stopped, Knuckles_Wall_Climb's .reachedFloor)
def landing(c):
    return [
        V.knux_jump_armed.set(0),
        *([V.knux_land.set(0)] if _sk(c) else []),
        when(_state(GLIDE), _glide_floor(c), else_=[
            when(_state(FALL), _fall_floor(c), else_=[
                when(_state(CLIMB) | _state(LEDGE), [*_stop(), *_touch_floor()]),
            ]),
        ]),
    ]


# s3k_char_clear's knuckles branch: a hit, launch, kill, reset or character switch drops every knuckles state scalar
def clear(c):
    if _sk(c):
        return [V[name].set(value) for name, value in STATE.items()]
    return [V.knux_jump_armed.set(0), V.knux_land.set(0), V.knux_speed.set(0), V.knux_delta.set(0)]
