# zones/flying-battery/objects/cages.py
# carry each player through wire cages, chains, spinning poles, cranes and magnetic pendulums

from engine.core.blocks import L, V, abs_, broadcast, call, cos, floor, held, list_, named, procedure, sin, when
from engine.core.tables import read_table
from engine.objects.rows import all_, any_, get, near, put
from engine.player.characters import source_radius
from engine.player.physics import carried_tick
from engine.player.super_forms import shoes_active
from engine.player.tails_carry import CARRYING

ROW, SPEED = V.fbz_cage_row, V.fbz_cage_speed
PHASE, SIDE, COOL = V.fbz_cage_phase, V.fbz_cage_side, V.fbz_cage_cool
# the grip let go of this tick. rows before it had their turn, so they catch from the next tick
FROM = V.fbz_cage_from
# the way he faces on a chain or floor cage. shared input turns him w/ every arrow, the ride only on its own rules
FACE = V.fbz_cage_face
# the ticks a floor cage stays shut after he passes its top, & a hurt rider's drop inside a wall (1 on foot, 2 falling)
WAIT, FALL = V.fbz_cage_wait, V.fbz_cage_fall
RIDER = ('fbz_cage_row', 'fbz_cage_speed', 'fbz_cage_phase', 'fbz_cage_side', 'fbz_cage_cool', 'fbz_cage_from',
         'fbz_cage_face', 'fbz_cage_wait', 'fbz_cage_fall')
X, Y, SUB = (get(field, ROW) for field in ('x', 'y', 'subtype'))


def _enter(speed, phase, side, row=V.obj_i):
    return [
        ROW.set(row), SPEED.set(speed), PHASE.set(phase), SIDE.set(side),
        V.obj_controlled.set(1), V.obj_boss_controlled.set(0), V.obj_standing.set(0), V.grounded.set(0),
    ]


def _leave(c, cool=12):
    # use a ride-local cooldown instead of move_lock, which never ticks down in mid-air
    return [
        # loc_3C096: every way off a pole also ends an auto-spin tunnel's forced roll. no chain or cage does
        when(c['rowIs']('pole', index=ROW), [V.s3k_player_priority.set(0), V.fbz_forced_roll.set(0)]),
        V.obj_controlled.set(0), V.spin_charge.set(0), ROW.set(0), COOL.set(cool),
    ]


def _let_go(c, ticks):
    # each chain & pole times out each player alone. its free vx & vy hold the tick it opens to player 1 & 2
    # * s3k_object_home zeroes both, as a reload clears the object's bytes at $32 & $33
    opens = V.stage_ticks + ticks
    return [when(V.s3k_p2_pass, [put('vy', opens, ROW)], else_=[put('vx', opens, ROW)]), FROM.set(ROW), *_leave(c, 0)]


def _open():
    opens = get('vx') * ~V.s3k_p2_pass + get('vy') * V.s3k_p2_pass
    return ~(V.stage_ticks < opens) & ~(V.obj_i < FROM)


def _rise(c):
    # how far the source centre sits above the engine's, whose one radius keeps the same feet
    return source_radius(c['chars']) - V.collision_radius


# a ride's move.w places whole pixels & leaves his fraction alone. the source counts y down, so that one hangs below
def _set_x(x):
    return V.player_x.set(x + V.player_x % 1)


def _set_y(y):
    return V.player_y.set(y - (0 - V.player_y) % 1)


def _end_hurt():
    # sub_12318: a cage stands a hurt rider up, so his next tick ends the knockback w/ every speed cleared
    return [
        V.hurt_active.set(0), V.s3k_hurt_ticks.set(0), V.invulnerable_ticks.set(120),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.fbz_forced_roll.set(0),
    ]


def contact(c):
    # only open ends take a rider. paired spiral exits share x and differ in y by 256 per turn
    on = c['onKind']
    dx, dy = V.obj_player_dx, V.obj_player_dy
    sub, flip = get('subtype'), get('flip')
    unheld = ~V.obj_controlled & ~V.obj_boss_controlled
    # tails' carry holds sonic w/ object_control 3. chains & wall cages refuse only its sign bit & floor cages nothing
    taken = unheld | (V.s3k_assist.eq(CARRYING) & V.obj_boss_controlled) if c['chars'] else unheld
    loose = all_(ROW.eq(0), unheld, ~V.hurt_active, V.s3k_ring_hold.eq(0))
    free = loose & COOL.eq(0)
    p1_free = free & V.s3k_p2_pass.eq(0) if c['chars'] else free
    transfer = all_(free, V.grounded, near(193, 16), abs_(dx) > 175, dx * V.vx > 0,
                    ~(abs_(V.ground_speed) < 4), sub.eq(0) | (flip * V.vx > 0))
    return [
        on('crane', _grab(c, free)),
        on('pendulum-ball', _catch(p1_free)),
        # routine 4 is under the 6 both cages stop at, so they catch a hurt rider too. the cage he just jumped from had
        # its turn, so it tests him after his next move
        on('cage', [when(ROW.eq(0) & V.s3k_ring_hold.eq(0) & ~V.obj_i.eq(FROM), [
            when(sub < 128, _floor_grab(c, taken), else_=_wall_grab(c, taken)),
        ])]),
        on('cage-ride', [when(transfer, _enter(abs_(V.ground_speed), 192 - abs_(dx), 1 - 2 * (dx < 0)))]),
        on('chain', _chain_grab(c, all_(ROW.eq(0), taken, ~V.hurt_active, V.s3k_ring_hold.eq(0)) & _open())),
        on('pole', _pole_grab(c, loose & _open())),
    ]


def _floor_grab(c, taken):
    # sub_39F7E: 80 to 57px over the axis shuts the cage for 40 ticks, which run down only within its length
    dx, dy, span = V.obj_player_dx, V.obj_player_dy, get('subtype') * 8
    over, feet = dy - _rise(c) + 80, dy + V.collision_radius
    catch = [
        # a cage before the one he just ran out of had its turn while he was still on his feet, so he stays curled
        when(~V.grounded & ~(V.obj_i < FROM), [V.rolling.set(0)]),
        *_enter(0, 0, 0), V.grounded.set(1), V.surface_angle.set(0), V.s3k_jumping.set(0), V.jump_cut_possible.set(0),
        V.skid_active.set(0), V.skid_ticks.set(0), V.vy.set(0), V.ground_speed.set(V.vx), FACE.set(V.facing),
        when(V.ground_speed.eq(0), [V.ground_speed.set(1 / 256)]),
        _set_y(get('y') - 59 + V.collision_radius),
    ]
    return [when((dx > 0 - span) & ~(dx > span), [
        when(~(over < 0) & (over < 24), [WAIT.set(40)]),
        when(WAIT > 0, [WAIT.change(-1)], else_=[when(all_(taken, ~(feet < 57), feet < 73), catch)]),
    ])]


def _wall_grab(c, taken):
    # sub_3A0D6 takes a rider 96 to 127px off the axis, whose centre is from the top edge to just over the bottom one
    dx, dy = V.obj_player_dx, V.obj_player_dy
    beside = ((dx > 96) & ~(dx > 128)) | ((dx > -128) & ~(dx > -96))
    below, span = dy - _rise(c), (get('subtype') % 128) * 8
    inside = ~(below < 0 - span) & (below < span)
    nudge = 4 * ((abs_(V.vy) < 1) & ~V.hurt_active) * (1 - 2 * (dy < 0))
    return [when(all_(taken, beside, inside), [
        # sub_33C34 -> Player_TouchFloor stands an airborne rider up & clears jumping; loc_3A16C clears wait before loc_3A18E
        when(~V.grounded, [V.vx.set(0), V.rolling.set(0), V.s3k_jumping.set(0), V.jump_cut_possible.set(0)]),
        V.facing.set(1), WAIT.set(0), V.obj_boss_controlled.set(0),
        when(inside, [
            # SIDE is how far his stance moves him right of the turn: 19 less his y_radius, on either side of the cage
            *_enter(V.vy + nudge, 128 * (dx > 0), 19 - source_radius(c['chars'])), FALL.set(0),
            # loc_3A18E runs on the same call, so he is on the turn before his next tick
            _set_x(get('x') + 104 - 208 * (dx > 0) + SIDE),
            # curl for the ride around the same centre
            V.player_y.change(source_radius(c['chars']) - 14), V.rolling.set(1), V.player_pose.set('roll'),
        ]),
    ])]


def _grab(c, free):
    dx, dy = V.obj_player_dx, V.obj_player_dy
    # FindFloor leaves a flat-floor foot 1px above the tile boundary; match the source centre including tails' shorter stance
    on_floor = all_(V.grounded, V.obj_standing.eq(0), V.surface_angle.eq(0),
                    V.s3k_ground_y.eq(V.player_y - V.collision_radius))
    dy = dy - source_radius(c['chars']) + V.collision_radius - on_floor
    aligned = (dx > -16) & ~(dx > 16)
    wake = aligned & V.s3k_p2_pass.eq(0) if c['chars'] else aligned
    # loc_3D0F6 checks only P1's x (so hurt or carried P1 still wakes it); loc_3D11E checks grounding & y later
    return [when(wake, [
        when(get('state').eq(0), [put('state', 1)], else_=[
            when(free & get('state').eq(1) & V.grounded & ~(dy < 5) & (dy < 25), [
                put('state', 2), *_enter(0, 0, 0), V.vx.set(0), V.vy.set(0), V.spin_charge.set(0),
                # he stands up around the same centre, since only his radius is written
                V.player_y.change(source_radius(c['chars'])), V.rolling.set(0),
                V.player_y.change(0 - source_radius(c['chars'])), V.facing.set(1), V.fbz_forced_roll.set(0),
            ]),
        ]),
    ])]


def _crane():
    phase, drop, speed = get('state'), get('timer'), get('vx')
    return [
        when(phase.eq(1) & (drop < 64), [put('timer', drop + 1)]),
        # loc_3D1B2 spends a tick closing on him before the lift
        when(phase.eq(2), [put('state', 3), put('frame', 9)], else_=[when(phase.eq(3), [
            when(drop > 0, [put('timer', drop - 1)]),
            when(drop.eq(0), [put('state', 4)]),
        ], else_=[
            when(phase.eq(4), [
                put('vx', speed + 1 / 16),
                when(~(get('x') - get('home_x') < get('subtype') * 4), [put('state', 5)]),
            ], else_=[when(phase.eq(5), [
                put('vx', speed - 1 / 16),
                when(speed.eq(0), [put('state', 6), put('frame', 10)]),
            ])]),
        ])]),
        put('x', get('x') + speed), put('y', get('home_y') - drop),
    ]


def _catch(free):
    parent = get('parent')
    dx, dy = V.obj_player_dx, V.obj_player_dy
    vertical = get('subtype').eq(128)
    reverse = get('state', parent).eq(get('subtype') / 2)
    # a grounded rider's centre is closer to the track than the source sprite's by its radius difference
    distance = 15 + V.collision_radius
    normal = dx * ~vertical - dy * vertical
    along = dy * ~vertical + dx * vertical
    offset = normal * (1 - 2 * reverse) + reverse - distance
    speed = V.vx * vertical + V.vy * ~vertical
    approach = (vertical & ~(V.vx < 0)) | (~vertical & (V.vy > 0))
    return [when(all_(free, get('vy', parent).eq(0), approach, ~(along < -16), ~(along > 8),
                      ~(offset < 0), ~(offset > 4)), [
        put('vx', floor(speed * 81) * (1 - 2 * reverse), parent), put('vy', 1, parent),
        *_enter(0, V.rolling, 0, parent),
    ])]


def _chain_grab(c, free):
    # vertical handles catch 144 to 167px below their origin (loc_3A9B4), horizontal bars 0 to 23 (loc_3AC94)
    sub, links = get('subtype'), get('subtype') % 64
    dx, below = V.obj_player_dx, V.obj_player_dy - _rise(c)
    handle = all_(sub < 128, dx > -16, ~(dx > 16), ~(below < 144), below < 168)
    # loc_3ACEA hangs the rider from the middle of a 32px link. the link at an open end never catches
    link = floor((links * 16 - dx) / 32)
    shut_link = (links - 1) * (get('flip') > 0)
    bars = all_(sub > 127, ~(link < 0), link < links, ~(below < 0), below < 24, ~((sub > 191) & link.eq(shut_link)))
    hold = [*_enter(0, 0, 0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0), FACE.set(V.facing),
            broadcast('sfx_grab')]
    return [when(free, [
        when(handle, [*hold, put('timer', 1), _set_x(get('x')), _set_y(get('y') - 156 - _rise(c))]),
        when(bars, [*hold, _set_x(get('x') + (link * 2 - links + 1) * 16), _set_y(get('y') - 18 - _rise(c))]),
    ])]


def _pole_grab(c, free):
    # loc_3C0DC: the pole rises sub * 8 above its anchor & the spin opens at -$20, right of the pole & behind it
    dx, below, span = V.obj_player_dx, V.obj_player_dy - _rise(c), get('subtype') * 8
    in_pole = all_(dx > -12, ~(dx > 12), below < 17, ~(below < 17 - span))
    top = get('y') - _rise(c)
    return [when(free & in_pole, [
        *_enter(0, 224, 0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0),
        V.facing.set(1), V.s3k_player_priority.set(0), _set_x(get('x') + L.fbz_pole_offset[15]),
        when(V.player_y < top, [_set_y(top)]),
    ])]


def _pendulum():
    # state holds a signed angle in turns of 256. vx is its 8.8 step, vy marks a swing in progress
    angle, step = get('state'), get('vx')
    high = get('subtype') / 2
    return [when(get('vy'), [
        put('state', angle + step / 256),
        put('vx', step + 6 - 12 * (angle < -64)),
        when(((step < 0) & ~(angle > high - 128)) | (~(step < 0) & ~(angle < high)), [
            put('state', high - 128 * (step < 0)), put('vy', 0), broadcast('sfx_clank'),
        ]),
    ])]


def motion(c):
    on = c['onKind']
    parent = get('parent')
    angle = floor(get('state', parent)) * 360 / 256
    radius = get('range')
    radial = [put('x', get('home_x') + floor(radius * cos(angle))),
              put('y', get('home_y') - floor(radius * sin(angle)))]
    follow = [put('x', get('x', parent)), put('y', get('y', parent))]
    return [
        on('crane', _crane()),
        on('cable', [*follow, put('visible', 1 * (get('timer', parent) > 0)),
                     put('frame', floor((get('timer', parent) + 7) / 8))]),
        on('claw', [*follow, put('visible', 1 * get('frame', parent).eq(9))]),
        on('pendulum', _pendulum()), on('pendulum-link', radial), on('pendulum-ball', radial),
    ]


def _lift(c):
    # loc_3D220 hangs his source centre 16px under the crane. clearing his status turned him right
    return [
        V.player_pose.set('idle'), V.facing.set(1), _set_x(floor(X)), _set_y(Y - 16 - _rise(c)),
        V.vx.set(0), V.vy.set(0), V.surface_angle.set(0),
        when(get('state', ROW).eq(6) | (get('state', ROW) < 2), _leave(c)),
    ]


def _swing(c):
    angle = floor(get('state', ROW)) * 360 / 256
    radius = 129 + V.collision_radius
    vertical = SUB.eq(128)
    return [
        V.rolling.set(PHASE), when(PHASE, [V.player_pose.set('roll')]),
        V.player_x.set(X + floor(radius * cos(angle))), V.player_y.set(Y - floor(radius * sin(angle))),
        V.surface_angle.set(0 - angle - 90),
        when(get('vy', ROW).eq(0), [
            SPEED.set(abs_(get('vx', ROW)) / 81), when(SPEED < 1, [SPEED.set(1)]),
            V.vx.set(0 - SPEED * vertical), V.vy.set(0 - SPEED * ~vertical),
            V.ground_speed.set(SPEED * (1 - 2 * (get('state', ROW) < 0))),
            V.player_x.change(V.vx), V.player_y.change(V.vy), V.grounded.set(1), *_leave(c),
        ], else_=[when(V.edge_z, [
            V.vx.set(7 * cos(angle)), V.vy.set(-7 * sin(angle)), V.rolling.set(1),
            V.player_pose.set('jump'), V.s3k_jumping.set(1), V.surface_angle.set(0), V.fbz_forced_roll.set(0),
            *_leave(c), broadcast('sfx_jump'),
        ])]),
    ]


def _swing_bar(c):
    # sub_3AA7E crosses a link in four pulls, eight ticks apart. PHASE counts the pulls left & SPEED the ticks between
    # * state & timer are free on a bar. they keep the hand each player leads with, which a new grab does not reset
    reach, at = (SUB % 64) * 16 - 16, floor(V.player_x) - X
    lead = get('state', ROW) * ~V.s3k_p2_pass + get('timer', ROW) * V.s3k_p2_pass
    # loc_3AB44 reads left, then right. both held at the right end pull him left while he still faces right
    start = [
        when(held('left'), [V.facing.set(-1), when(at > 0 - reach, [SIDE.set(-1), PHASE.set(4)])]),
        when(held('right'), [V.facing.set(1), when(at < reach, [SIDE.set(1), PHASE.set(4)])]),
    ]
    pull = [SPEED.set(7), PHASE.change(-1), V.player_x.change(SIDE * L.fbz_chain_swing[PHASE + lead + 1])]
    at_open_end = (SUB > 191) & at.eq(reach * get('flip', ROW))
    crossed = [
        SPEED.set(0), V.obj_ax.set(at_open_end),
        when(V.s3k_p2_pass, [put('timer', 4 - lead, ROW)], else_=[put('state', 4 - lead, ROW)]),
        start, when(PHASE > 0, pull),
        # sub_3AC48 drops the rider for a second, but holding back still takes the first pull & cuts the wait to a tick
        when(V.obj_ax, _let_go(c, 60 - 59 * (PHASE > 0))),
    ]
    return [
        _set_y(Y - 18 - _rise(c)),
        when(PHASE.eq(0), start),
        when(PHASE > 0, [SPEED.change(-1), when(SPEED < 0, [
            *pull, when(PHASE.eq(1), [broadcast('sfx_grab')]), when(PHASE.eq(0), crossed),
        ])]),
    ]


def _chain_ride(c):
    # sub_3A8B8 & sub_3AA7E jump at (+-2, 3.5) from the held centre, right over left. any arrow triples the wait
    aimed = any_(held('left'), held('right'), held('up'), held('down'))
    jump = [
        V.vx.set(2 * (held('right') - (held('left') & ~held('right')))), V.vy.set(3.5),
        V.player_y.change(source_radius(c['chars']) - 14), V.rolling.set(1),
        # neither jump branch plays a sound
        V.player_pose.set('jump'), V.s3k_jumping.set(1), *_let_go(c, 18 + 42 * aimed),
    ]
    # a chain drops a rider whose render_flags bit 7 is clear, before it reads his pad. Render_Sprites compares whole
    # position words (x right, y down) against +-($18) past the adapted view, leaving out the right & bottom edges
    wide, tall = c['view']['halfWidth'] + 24, c['view']['height'] / 2 + 24
    across = floor(V.player_x) - floor(V.camera_x)
    down = floor(0 - V.player_y - _rise(c)) - floor(0 - V.camera_y)
    unseen = (across < -wide) | ~(across < wide) | (down < -tall) | ~(down < tall)
    vertical = [
        put('timer', 1, ROW), _set_x(X), _set_y(Y - 156 - _rise(c)),
        when(held('left'), [V.facing.set(-1)]), when(held('right'), [V.facing.set(1)]),
    ]
    return [
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0), V.player_pose.set('idle'),
        V.facing.set(FACE),
        when(unseen, _let_go(c, 60), else_=[
            when(V.edge_z, jump, else_=[when(SUB < 128, vertical, else_=_swing_bar(c)), FACE.set(V.facing)]),
        ]),
    ]


def _pole(c):
    # sub_3BFA0: climb +-1 px/tick, step around the pole by byte_3C058, jump off at (+-16, +1)
    launch_dir = 1 - 2 * held('left')
    height = V.player_y + _rise(c)
    jump = [
        V.vx.set(16 * launch_dir), V.vy.set(1),
        V.player_y.change(source_radius(c['chars']) - 14), V.rolling.set(1),
        # loc_3C0D0 returns on the tick its count runs out, so the pole opens one tick after 30
        V.player_pose.set('jump'), V.s3k_jumping.set(1), *_let_go(c, 31),
    ]
    spin = [
        PHASE.set((PHASE + 8) % 256),
        V.s3k_player_priority.set((PHASE < 128) * 1),
        _set_x(X + L.fbz_pole_offset[floor(PHASE / 16) + 1]),
        V.vx.set(0), V.vy.set(0), V.player_pose.set('idle'),
    ]
    return [
        # the grab turned him right & nothing on the pole turns him back, a jump to the left included
        V.facing.set(1),
        when(held('up') & ~(height > Y + SUB * 8 - 1), [V.player_y.change(1)]),
        when(held('down') & (height > Y), [V.player_y.change(-1)]),
        when(V.edge_z, jump, else_=spin),
    ]


def _floor_stand(c, shoes):
    # Sonic_Move / Tails_InputAcceleration_Path / Knux_InputAcceleration_Path on a flat dry floor cage
    super_on = V.s3k_super_active & ~shoes
    super_sonic = super_on & V.s3k_char.eq(0) if c['chars'] else super_on
    max_speed, accel = V.obj_ax, V.obj_ay
    decel = (128 + 64 * super_on + 64 * super_sonic) / 256
    # loc_112FC / loc_14B26 / loc_1732E keep $C friction for every super form
    friction = (12 + 12 * (shoes & ~V.s3k_super_active)) / 256
    go_left = when(V.ground_speed > 0, [
        V.ground_speed.change(0 - decel),
        when(V.ground_speed < 0, [V.ground_speed.set(-0.5)]),
    ], else_=[
        V.facing.set(-1),
        when(V.ground_speed > 0 - max_speed, [
            V.ground_speed.change(0 - accel),
            when(V.ground_speed < 0 - max_speed, [V.ground_speed.set(0 - max_speed)]),
        ]),
    ])
    go_right = when(V.ground_speed < 0, [
        V.ground_speed.change(decel),
        when(~(V.ground_speed < 0), [V.ground_speed.set(0.5)]),
    ], else_=[
        V.facing.set(1),
        when(V.ground_speed < max_speed, [
            V.ground_speed.change(accel),
            when(V.ground_speed > max_speed, [V.ground_speed.set(max_speed)]),
        ]),
    ])
    coast = when(V.ground_speed > 0, [
        V.ground_speed.change(0 - friction),
        when(V.ground_speed < 0, [V.ground_speed.set(0)]),
    ], else_=[when(V.ground_speed < 0, [
        V.ground_speed.change(friction),
        when(~(V.ground_speed < 0), [V.ground_speed.set(0)]),
    ])])
    return [
        max_speed.set(6 + 6 * shoes + 2 * super_on + 2 * super_sonic),
        accel.set((12 + 12 * shoes + 12 * super_on + 24 * super_sonic) / 256),
        when(V.move_lock.eq(0), [when(held('left'), [go_left]), when(held('right'), [go_right])]),
        when(~held('left') & ~held('right'), [coast]),
        V.vx.set(V.ground_speed), V.vy.set(0),
        # SonicKnux_Roll / Tails_Roll curls on down alone at $100+ after x_vel is written
        when(~held('left') & ~held('right') & held('down') & ~(abs_(V.ground_speed) < 1), [
            V.rolling.set(1), broadcast('sfx_roll'),
        ]),
    ]


def _floor_roll(shoes):
    # Sonic_RollSpeed / Tails_RollSpeed / Knux_RollSpeed on a flat dry floor cage
    friction = (6 + 6 * (shoes & ~V.s3k_super_active)) / 256
    brake_left = when(V.ground_speed > 0, [
        V.ground_speed.change(-0.125),
        when(V.ground_speed < 0, [V.ground_speed.set(-0.5)]),
    ], else_=[V.facing.set(-1)])
    brake_right = when(V.ground_speed < 0, [
        V.ground_speed.change(0.125),
        when(~(V.ground_speed < 0), [V.ground_speed.set(0.5)]),
    ], else_=[V.facing.set(1)])
    slow = when(V.ground_speed > 0, [
        V.ground_speed.change(0 - friction),
        when(V.ground_speed < 0, [V.ground_speed.set(0)]),
    ], else_=[when(V.ground_speed < 0, [
        V.ground_speed.change(friction),
        when(~(V.ground_speed < 0), [V.ground_speed.set(0)]),
    ])])
    return [
        when(~(V.fbz_forced_roll > 127), [
            when(V.move_lock.eq(0), [when(held('left'), [brake_left]), when(held('right'), [brake_right])]),
            slow,
            when(abs_(V.ground_speed) < 0.5, [
                when(V.fbz_forced_roll.eq(0), [V.rolling.set(0)], else_=[V.ground_speed.set(4 * V.facing)]),
            ]),
        ]),
        V.vx.set(V.ground_speed),
        when(V.vx > 16, [V.vx.set(16)]),
        when(V.vx < -16, [V.vx.set(-16)]),
        V.vy.set(0),
    ]


def _floor_dash(c):
    # SonicKnux_Spindash / Tails_Spindash skip both jump & movement. the cage's spare speed holds the 8.8
    # counter from zero on entry, since the port keeps no previous dash counter between rides
    bonus = 3 - V.s3k_char.eq(1) if c['chars'] else 3
    launch = 8 + bonus * V.s3k_super_active + floor(SPEED / 256) / 2
    return when(held('down'), [
        SPEED.change(0 - floor(SPEED / 32)),
        when(V.edge_z, [
            broadcast('s3k_watch_spindash'), SPEED.change(512), when(SPEED > 2048, [SPEED.set(2048)]),
        ]),
        # loc_11D2E starts the rev on a fresh press. the base launch speed alone isn't a charge
        when(SPEED > 0, [V.spin_charge.set(launch)]),
    ], else_=[
        V.fbz_forced_roll.set(0), V.ground_speed.set(V.facing * launch), V.rolling.set(1), broadcast('sfx_dash'),
    ])


def _floor_ride(c, shoes):
    # sub_39F7E leaves him an ordinary runner. it owns only his height, 40px around the axis every 64 ticks
    span = SUB * 8
    super_sonic = V.s3k_super_active & V.s3k_char.eq(0) if c['chars'] else V.s3k_super_active
    lift = 3.25 + 0.75 * super_sonic - 0.25 * V.s3k_char.eq(2) if c['chars'] else 3.25 + 0.75 * super_sonic
    sound = when(V.s3k_p2_pass.eq(0), [broadcast('sfx_jump')], else_=[broadcast('sfx_char_jump')]) \
        if c['chars'] else broadcast('sfx_jump')
    # spin_dash_flag blocks jump in both stances. only a standing rider charges or releases
    can_jump = V.edge_z & ~V.hurt_active & V.fbz_forced_roll.eq(0)
    jump = [
        # loc_3A054: only the bottom quarter keeps half jump lift. otherwise he drops straight out
        V.vy.set(lift * (((PHASE + 32) % 256) < 64)), V.grounded.set(0),
        V.rolling.set(1), V.player_pose.set('jump'), V.s3k_jumping.set(1), V.coyote_ticks.set(0), sound,
        FROM.set(ROW), *_leave(c, 0),
    ]
    clear_ground = [
        V.grounded.set(1), V.air_action_used.set(0), V.air_boost_used.set(0), V.stomp_active.set(0),
        V.homing_active.set(0), V.skid_active.set(0), V.skid_ticks.set(0), V.spin_charge.set(0),
        V.boost_active.set(0), V.jump_buffer.set(0), V.coyote_ticks.set(0),
    ]
    run = [
        when(V.hurt_active, [V.player_x.change(V.vx), *_end_hurt()], else_=[
            *clear_ground,
            when(~V.rolling & ~V.fbz_forced_roll.eq(0), [_floor_dash(c)], else_=[
                when(V.rolling, _floor_roll(shoes), else_=_floor_stand(c, shoes)),
                V.player_x.change(V.vx),
                when(V.move_lock > 0, [V.move_lock.change(-1)]),
            ]),
        ]),
        FACE.set(V.facing), V.player_pose.set('roll'),
        when((V.player_x < X - span) | ~(V.player_x < X + span), [
            V.grounded.set(0), V.coyote_ticks.set(0), FROM.set(ROW), *_leave(c, 0),
        ], else_=[
            _set_y(Y - floor(40 * cos(PHASE * 360 / 256)) + V.collision_radius - 19), PHASE.set((PHASE + 4) % 256),
            when(V.ground_speed.eq(0), [V.ground_speed.set(1 / 256)]),
        ]),
    ]
    return [when(~V.hurt_active, [V.facing.set(FACE)]), when(can_jump, jump, else_=run)]


def _wall_ride(c):
    # 104px around the axis every 64 ticks. GetSineCosine's whole 256ths round toward zero & the product rounds down
    span = SUB % 128 * 8
    turn = floor(256 * cos(PHASE * 360 / 256) + 0.999 * (abs_(PHASE - 128) < 64))
    # loc_3A18E tests the source centre before it moves the rider across, & sets no wait
    below = Y - V.player_y - _rise(c)
    return [
        V.rolling.set(1), V.player_pose.set('roll'),
        # a hurt rider starts again from a stop: one tick of slope pull on foot, then he falls while the cage turns him
        when(FALL.eq(1), [SPEED.set(-20 / 256)]),
        V.player_y.change(SPEED),
        when(FALL > 0, [SPEED.change((FALL > 1) * (-56 / 256)), FALL.set(2)]),
        when(V.hurt_active, [*_end_hurt(), SPEED.set(0), FALL.set(1)]),
        V.vx.set(0), V.vy.set(SPEED),
        when((below < 0 - span) | ~(below < span), [
            # he leaves in the stance he was caught in, around the same centre
            V.player_y.change(SIDE - 5), V.rolling.set(SIDE.eq(5) * 1), *_leave(c, 0),
        ], else_=[PHASE.set((PHASE + 4) % 256), _set_x(X + floor(turn * 104 / 256) + SIDE)]),
    ]


def _spiral(c):
    # two 512-unit turns per 256px storey between straight entry and exit runs (loc_3A426 foot offset)
    length = SUB * 1024
    distance = PHASE - 192
    base_y = Y + V.collision_radius - 19
    abort = [V.vx.set(V.vx / 2), V.vy.set(4), V.rolling.set(0), V.player_pose.set('fall'), *_leave(c, 20)]
    step = [
        PHASE.change(SPEED), V.vx.set(SPEED * SIDE), V.vy.set(0),
        when(distance < 0, [V.player_x.set(X + SIDE * distance), V.player_y.set(base_y)], else_=[
            when(distance < length, [
                V.player_x.set(X + 104 * SIDE * sin(distance * 360 / 512)),
                V.player_y.set(base_y - SIDE * distance / 4),
            ], else_=[
                V.player_x.set(X + SIDE * (distance - length)), V.player_y.set(base_y - SIDE * SUB * 256),
                when(distance - length > 191, [
                    *_leave(c), V.ground_speed.set(V.vx), V.grounded.set(1), V.rolling.set(0),
                ]),
            ]),
        ]),
    ]
    return [V.rolling.set(1), V.player_pose.set('roll'), when(V.edge_z, abort, else_=step)]


def carrier(c):
    # player-local reset so the engine swaps every rider field and safely detaches on giant ring entry
    reset = [*(V[key].set(0) for key in RIDER), V.obj_controlled.set(0), V.obj_tunnel.set(0),
             V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0)]
    on = {kind: c['rowIs'](kind, index=ROW) for kind in ('cage', 'cage-ride', 'chain', 'crane', 'pendulum', 'pole')}
    # a hit clears obj_controlled, so a hurt rider still held is one a cage has just caught
    interrupted = any_(~V.obj_controlled, V.hurt_active & ~on['cage'], V.obj_boss_controlled, V.s3k_ring_hold > 0,
                       V.s3k_transition_lock > 0, ~get('active', ROW).eq(1))
    wire = when(on['cage-ride'], _spiral(c), else_=_wall_ride(c))
    bar_or_wire = when(on['pole'], _pole(c), else_=[when(on['chain'], _chain_ride(c), else_=wire)])
    held_ride = carried_tick([
        when(on['crane'], _lift(c), else_=[when(on['pendulum'], _swing(c), else_=bar_or_wire)]),
        call('s3k_path_tick'),
    ])
    # Sonic_Display expires shoes after movement. sample before carried_tick counts down the rider's timers
    shoes = V.obj_phase
    ride = when(on['cage'] & (SUB < 128), [
        shoes.set(shoes_active()), *carried_tick([*_floor_ride(c, shoes), call('s3k_path_tick')], clear=False),
    ], else_=held_ride)
    declarations = [
        *(named(key) for key in RIDER),
        list_('fbz_chain_swing', read_table('zones/flying-battery/assets/tables/objects-cages.json', 'SWING', list, 8)),
        list_('fbz_pole_offset', read_table('zones/flying-battery/assets/tables/objects-cages.json', 'POLE', list, 16)),
    ]
    # a hit came after the last tick's ride, but the source lets go on the hit's own frame, so its wait began a tick ago
    drop = when(on['chain'] | on['pole'], _let_go(c, 60 - 29 * on['pole'] - V.hurt_active), else_=_leave(c, 0))
    return {'declarations': declarations, 'procedures': [
        procedure('s3k_machinery_reset', reset),
        procedure('s3k_machinery_controlled', [
            when(COOL > 0, [COOL.change(-1)]), FROM.set(0),
            when((ROW > 0) & interrupted, [drop]),
            V.obj_controlled.set(ROW > 0),
        ]),
        procedure('s3k_controlled_tick', ride, label='carry the rider',
                  comment='Jump off a magnet, chain or pole along its release arc. On a floor cage, check shoes '
                          'before their last tick expires. A forced roll blocks jumping. If standing, hold Down '
                          'to charge or release it to dash. The rider moves on the next tick.'),
    ]}


def sidekick_move(c, normal):
    # clear any stale ride before running carrier motion when tails arrives from fly-in catch-up
    returning = ~(V.s3k_sidekick_was.eq(1) | V.s3k_sidekick_was.eq(4))
    return [
        when(returning & (ROW > 0), [call('s3k_machinery_reset'), V.s3k_player_priority.set(0)]),
        call('s3k_machinery_controlled'),
        when(ROW > 0, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'), call('s3k_controlled_tick'),
            call('s3k_char_carried_pose'),
        ], else_=normal),
    ]
