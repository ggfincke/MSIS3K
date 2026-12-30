# zones/mushroom-hill/objects/vines.py
# move mushroom hill's vines, bars and pulley and carry each player through the grip

from engine.core.blocks import L, V, abs_, broadcast, call, clamp, floor, held, list_, procedure, repeat, scalar, when
from engine.objects.rows import all_, any_, get, put
from engine.objects.runtime import carried_by_tails, hold_pose
from engine.player import super_forms
from engine.player.characters import CHAR, P1, P2, characters_live
from engine.player.physics import carried_tick, clear_actions, reset_air_moves

TWIST = 'mhz-twisted-vine'
LIFT = 'mhz-pulley'
CHAIN = 'mhz-pulley-chain'
HANDLE = 'mhz-pulley-grip'
CURL = 'mhz-curled-vine'
CURL_LINK = 'mhz-curl-link'
STICKY = 'mhz-sticky-vine'
STICKY_LINK = 'mhz-sticky-link'
BAR = 'mhz-horizontal-bar'
POLE = 'mhz-vertical-bar'
SWING = 'mhz-swing-vine'
ARM = 'mhz-swing-arm'
GRIP = 'mhz-swing-grip'
KINDS = {0x03: TWIST, 0x06: LIFT, 0x09: CURL, 0x0A: STICKY, 0x0B: BAR, 0x0C: POLE, 0x10: SWING}
GRABS = (BAR, POLE, SWING, HANDLE, TWIST)
ACT_KINDS = {}
NOT_PORTED = {}
EFFECTS = {'sfx_grab': 'grab', 'sfx_pulley_move': 'pulley-move', 'sfx_ground_slide': 'ground-slide'}

ROW = V.mhz_vine_row
FACE = V.mhz_vine_facing
ANGLE = V.mhz_vine_phase
SPEED = V.mhz_vine_entry_speed
PULL = V.mhz_vine_pulling
JUMP_SLOT = V.mhz_vine_jump_slot
RIDER = ('row', 'facing', 'phase', 'entry_speed', 'pulling', 'steps', 'jump_slot')
LINK = V.mhz_vine_link
X = V.mhz_vine_x
Y = V.mhz_vine_y
TURN = V.mhz_vine_turn
DEPTH = V.mhz_vine_depth
LOAD = V.mhz_vine_load
CAP = V.mhz_vine_run_cap
ACCEL = V.mhz_vine_acceleration
BRAKE = V.mhz_vine_braking
DRAG = V.mhz_vine_drag


def _next_slot(rows):
    return 1 + sum(row['kind'] in GRABS for row in rows)


def _init(row, placement, act, *, rows, assets):
    kind = row['kind']
    if kind not in KINDS.values():
        return
    if placement['label'] != {
        TWIST: 'Obj_MHZTwistedVine', LIFT: 'Obj_MHZPulleyLift', CURL: 'Obj_MHZCurledVine',
        STICKY: 'Obj_MHZStickyVine', BAR: 'Obj_MHZSwingBarHorizontal', POLE: 'Obj_MHZSwingBarVertical',
        SWING: 'Obj_MHZSwingVine',
    }[kind]:
        raise ValueError(f"Unexpected Mushroom Hill vine placement {placement['label']}")
    row.update(flip_y=1, width={TWIST: 208, LIFT: 64, CURL: 56, STICKY: 128, BAR: 32, POLE: 4, SWING: 48}[kind])
    if kind in GRABS:
        row['range'] = _next_slot(rows)
    if kind == LIFT:
        row['state'] = placement['subtype']
    if kind == CURL:
        row['state'] = -12
    if kind == POLE:
        row['top'] = 33
    if kind == BAR and not any('vine_motion' in other for other in rows):
        # keep the decoded tables on one build-time row, outside the runtime object columns
        row['vine_motion'] = next(asset['vineMotion'] for asset in assets if asset['kind'] == BAR)


def _children(row, placement, act, *, rows):
    parent = len(rows)

    def add(kind, x=0, y=0, frame=0, flip=1):
        rows.append({**row, 'kind': kind, 'x': row['x'] + x, 'y': row['y'] - y, 'parent': parent,
                     'source': -1, 'subtype': 0, 'frame': frame, 'visible': 1, 'flip': flip, 'state': 0,
                     'range': _next_slot(rows) if kind == HANDLE else 0})

    if row['kind'] == LIFT:
        add(CHAIN, 0, 64)
        add(CHAIN, -16, 120, 2)
        add(CHAIN, 16, 120, 3)
        add(HANDLE, -50, -6)
        add(HANDLE, 50, -6, flip=-1)
    elif row['kind'] == SWING:
        add(ARM)
        add(GRIP, 0, 16)
    elif row['kind'] in (CURL, STICKY):
        for i in range(8):
            if row['kind'] == CURL:
                add(CURL_LINK, i * 16 - 56)
            else:
                add(STICKY_LINK)


def _declarations(c):
    motion = next(row.pop('vine_motion') for row in c['rows'] if 'vine_motion' in row)
    slots = _next_slot(c['rows']) - 1
    work = ('link', 'x', 'y', 'turn', 'depth', 'load', 'change', 'teeth', 'target')
    work += ('run_cap', 'acceleration', 'braking', 'drag')
    return [
        *(scalar('mhz_vine_' + name) for name in (*RIDER, *work)),
        *(list_('mhz_vine_' + name, values) for name, values in motion.items()),
        list_('mhz_vine_wait1', [0] * slots), list_('mhz_vine_wait2', [0] * slots),
    ]


def _sin(angle):
    return L.mhz_vine_sine[floor(angle) % 256 + 1]


def _cos(angle):
    return L.mhz_vine_sine[floor(angle) % 256 + 65]


def _riders(c, row, condition):
    active = ROW.eq(row) & ~P1.hurt_active & condition(P1)
    if characters_live(c['view']):
        active = active | all_(V.s3k_sidekick.eq(1), P2.mhz_vine_row.eq(row), ~P2.hurt_active, condition(P2))
    return active


# sub_3E9C6 indexes a segment by horizontal distance, even when its drawn end curls back
def _curl(c):
    bend = get('state')
    target = V.mhz_vine_target

    def weight(rec):
        slot = floor((rec.player_x - get('x') + 64) / 16) + 1
        return when(all_(rec.grounded, rec.obj_standing.eq(V.obj_i), slot > LOAD, slot < 9), [LOAD.set(slot)])

    return [
        LOAD.set(0), weight(P1),
        when(V.s3k_sidekick.eq(1), [weight(P2)]) if characters_live(c['view']) else [],
        target.set(L.mhz_vine_bend[LOAD + 1]), put('timer', L.mhz_vine_span[LOAD + 1]),
        put('state', bend + (bend < target) - (bend > target)),
        X.set(get('x') - 56), Y.set(get('y')), TURN.set(10), LINK.set(1),
        repeat(8, [
            put('x', X, V.obj_i + LINK), put('y', Y, V.obj_i + LINK),
            TURN.change(bend * (LINK + 1) / 2), X.change(floor(_cos(TURN) / 16)),
            Y.change(0 - floor(_sin(TURN) / 16)), LINK.change(1),
        ]),
    ]


def platform_top_contact(c, ordinary, land):
    row = V.obj_platform_row
    distance = floor(V.player_x) - get('x', row) + 64
    top = V.obj_platform_top
    curl = c['rowIs'](CURL, index=row)
    over_vine = ~(distance < 0) & (distance < get('timer', row))
    over_pole = ~(distance < 60) & (distance < 68)
    in_span = (curl & over_vine) | (~curl & over_pole)
    riding = all_(V.obj_standing.eq(row), V.s3k_step_was_grounded, ~(V.vy > 0))
    # read the original downward y word before converting back to height above the top
    feet = 0 - floor(0 - V.player_y) - V.collision_radius - top
    landing = all_(~(V.vy > 0), feet < 4, ~(feet < -12))
    # loc_1E45A accepts tails' carry ($03), which sets both control flags here
    unheld = ~V.obj_controlled & ~V.obj_boss_controlled
    if characters_live(c['view']):
        unheld = unheld | carried_by_tails()
        land = [land, when(carried_by_tails(), [V.obj_controlled.set(0)])]
    free = all_(V.s3k_dead.eq(0), unheld, V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0))
    # s3k_ground_contact already ran; only drop obj_standing so stepping onto terrain stays grounded
    release = [when(V.obj_standing.eq(row), [V.obj_standing.set(0)])]
    return when(c['rowIs'](CURL, POLE, index=row), [
        when(curl & over_vine, [top.set(get('y', row + floor(distance / 16) + 1) + 8)]),
        when(all_(in_span, get('active', row) > 0, free, riding | landing), [land], else_=release),
    ], else_=[ordinary])


def draw_pass(c):
    return 2 * c['rowIs'](POLE, index=V.obj_row)


# loc_3E37E counts distinct notches on a downstroke, then lifts the casing on the return
def _ratchet():
    change, teeth = V.mhz_vine_change, V.mhz_vine_teeth
    height = get('y') - get('origin_y')
    phase = (64 - DEPTH - get('y')) % 16
    return [
        DEPTH.set((get('state', V.obj_i + 4) + get('state', V.obj_i + 5)) / 2),
        change.set(DEPTH - get('timer')), put('timer', DEPTH),
        when(change < 0, [
            when(phase.eq(2) | (phase.eq(4) & change.eq(-4)), [put('y', get('y') + phase)]),
        ]),
        when(change > 0, [
            teeth.set(height + DEPTH - 64 - 2 * (phase.eq(14) & change.eq(4))),
            when(all_((teeth % 16).eq(0), ~teeth.eq(get('vx'))), [
                put('vx', teeth), when(get('state') > 0, [put('state', get('state') - 1)]),
            ]),
        ]),
        Y.set(get('y') - 64 + DEPTH), X.set(16 + L.mhz_vine_pawl[(0 - Y) % 16 + 1]),
        put('y', Y, V.obj_i + 1), put('frame', 1 - (DEPTH < 32), V.obj_i + 1),
        put('x', get('x') - X, V.obj_i + 2), put('x', get('x') + X, V.obj_i + 3),
        put('y', Y - 56, V.obj_i + 2), put('y', Y - 56, V.obj_i + 3),
    ]


def _handles():
    row = V.obj_i + LINK
    length = get('state', row)
    return [
        LINK.set(4), repeat(2, [
            put('y', get('y') + 6 - length, row), put('timer', length, row),
            put('frame', (length > 23) + (length > 39), row),
            when(length > 0, [put('state', length - 4, row)]),
            LINK.change(1),
        ]),
    ]


# loc_3E472 combines both current pads. use the saved length so two riders still pull just once
def _after_players(c):
    def pull(rec):
        row = rec.mhz_vine_row
        length = get('timer', row)
        advance = (get('state', get('parent', row)) > 0) & (length < 64)
        return when(rec.mhz_vine_pulling & (row > 0), [put('state', length + 4 * advance, row)])

    partner = []
    if characters_live(c['view']):
        partner = [when(V.s3k_sidekick.eq(1), [pull(P2)]), P2.mhz_vine_jump_slot.set(0)]
    return [partner, pull(P1), JUMP_SLOT.set(0)]


def _stretch():
    return [
        LINK.set(0), repeat(8, [
            put('x', get('x') + floor(X * LINK / 8), V.obj_i + 8 - LINK),
            put('y', get('y') - floor(Y * LINK / 8), V.obj_i + 8 - LINK), LINK.change(1),
        ]),
    ]


# sub_3EC66 uses the sum of both distances, then pulls twice as hard across as vertically
def _tension():
    table = L.mhz_vine_arctan
    return [
        X.set(floor(X)), Y.set(floor(Y)), LOAD.set(abs_(X) + abs_(Y)),
        when(LOAD > 0, [
            when(abs_(X) > abs_(Y), [TURN.set(table[floor(abs_(Y) * 256 / abs_(X)) + 1])],
                 else_=[TURN.set(64 - table[floor(abs_(X) * 256 / abs_(Y)) + 1])]),
            when(X < 0, [TURN.set(128 - TURN)]), when(Y < 0, [TURN.set(0 - TURN)]),
            X.set(_cos(TURN) * LOAD / 8192), Y.set(_sin(TURN) * LOAD / 16384),
            V.player_x.change(0 - X),
        ]),
        when(V.grounded, [
            when(~(abs_(V.ground_speed) < 2) & (abs_(V.ground_speed) - 0.0625 < abs_(floor(X * 256)) / 256),
                 [V.ground_speed.set(floor(V.ground_speed * 128) / 256)]),
        ], else_=[
            V.player_y.change(Y), when(~(V.vy > 0), [V.vx.set(floor(V.vx * 128) / 256)]),
        ]),
        V.s3k_push_side.set(0),
    ]


def _snap():
    return [
        put('state', 3), put('vx', V.player_x - get('x')), put('vy', get('y') - V.player_y),
        put('vx', -6, V.obj_i + 1), put('timer', 0),
    ]


def _sticky_contact(owner):
    near = all_(~(X < -12), X < 12, ~(Y < -24), Y < 24)
    stamped = get('contact_tick').eq(V.stage_ticks)
    available = get('state').eq(0) & ~stamped
    if owner == 2:
        available = available | (get('state').eq(1) & stamped)
    return [
        X.set(V.player_x - get('x')), Y.set(get('y') - V.player_y),
        when(get('state').eq(owner), [
            call('mhz_vine_stretch'), call('mhz_vine_tension'),
            when(V.spin_charge > 0, [put('timer', 16)], else_=[
                when(get('timer') > 0, [
                    put('timer', get('timer') - 1), when(get('timer').eq(0), _snap()),
                ]),
            ]),
        ], else_=[when(available & near, [put('state', owner), put('contact_tick', V.stage_ticks)])]),
    ]


def _recoil(c):
    speed = get('vx', V.obj_i + 1)
    gone = any_(V.s3k_dead, V.hurt_active, V.obj_boss_controlled, V.obj_controlled,
                V.s3k_ring_hold > 0, V.s3k_transition_lock > 0, V.s3k_player_hold > 0)
    detach = get('state').eq(1) & gone
    if characters_live(c['view']):
        away = ~V.s3k_sidekick.eq(1) | P2.hurt_active | P2.obj_controlled | (P2.s3k_player_hold > 0)
        detach = detach | (get('state').eq(2) & away)
    return [
        when(detach, [put('state', 3), put('timer', 0), put('vx', 0), put('vy', 0)]),
        when(get('state').eq(3), [
            X.set(get('vx')), Y.set(get('vy')), call('mhz_vine_stretch'),
            when(abs_(floor(X)) < 2, [X.set(X % 1)], else_=[X.change(2 - 4 * (X > 0))]),
            # loc_3EBEE tests the new horizontal word but the old vertical word
            when(floor(X).eq(0) & floor(Y).eq(0), [put('state', 0), put('contact_tick', V.stage_ticks)]),
            when(Y < 0, [
                Y.change(speed), put('vx', speed + 0.21875, V.obj_i + 1),
                when(~(Y < 0), [Y.set(Y % 1), put('vx', 0, V.obj_i + 1)]),
            ], else_=[when(~(Y < 1), [
                when(speed < 0, [
                    Y.change(speed), put('vx', speed + 0.21875, V.obj_i + 1),
                ], else_=[
                    Y.change(-2), when(Y < 0, [Y.set(Y % 1), put('vx', 0, V.obj_i + 1)]),
                ]),
            ])]),
            put('vx', X), put('vy', Y),
        ]),
    ]


def _signed(value):
    return (value + 32768) % 65536 - 32768


# loc_22748 loses a sixteenth of the speed at each centre crossing
def _settle_swing():
    angle, speed, force = get('vx'), get('vy'), get('timer')
    direction = get('state', V.obj_i + 1)
    return [
        put('vy', speed + floor(force / 256) * (1 - 2 * direction)),
        put('vx', _signed(angle + speed)),
        when((direction.eq(0) & ~(angle < 0)) | (direction.eq(1) & (angle < 0)), [
            put('vy', speed - floor(speed / 16)), put('state', 1 - direction, V.obj_i + 1),
            when(force.eq(0xC00), [put('state', 0)], else_=[put('timer', force - 64)]),
        ]),
    ]


def _swing(c):
    angle = get('vx')
    spinning = get('state').eq(1)
    fast = _riders(c, V.obj_i, lambda rec: ~(rec.mhz_vine_entry_speed < 4))
    occupied = _riders(c, V.obj_i, lambda rec: rec.mhz_vine_row > 0)
    arm, grip = V.obj_i + 1, V.obj_i + 2
    return [
        LOAD.set(occupied),
        when(spinning, [
            put('vx', _signed(angle - 2048 + 2 * abs_(floor(angle / 256)))),
            when((floor(angle / 2048) % 32).eq(8), [broadcast('sfx_ground_slide')]),
            when(~LOAD & (((floor(angle / 256) + 8) % 256) < 16), [
                put('state', 2), put('vx', 0), put('vy', -768), put('timer', 4096), put('state', 0, arm),
            ]),
        ], else_=[
            when(get('state').eq(2), [call('mhz_vine_settle')]),
            when(fast, [when(get('state').eq(0), [put('vx', 0)]), put('state', 1)]),
        ]),
        TURN.set(floor((floor(angle / 256) + 4) % 256 / 8)), put('frame', TURN, arm),
        X.set(get('x') + floor((8 - _sin(TURN * 8)) / 16)),
        Y.set(get('y') - floor((8 + _cos(TURN * 8)) / 16)),
        when(~get('x', grip).eq(X), [put('vx', (X - get('x', grip)) / 2, grip)]),
        when(~get('y', grip).eq(Y), [put('vy', (Y - get('y', grip)) / 2, grip)]),
        when(get('state').eq(0), [put('vx', 0, grip), put('vy', 0, grip)]),
        put('x', X, grip), put('y', Y, grip), put('visible', 1 - (LOAD & (get('state') > 0)), grip),
    ]


def _motion(c, kinds):
    slot = get('range')
    return [
        when(c['is'](*GRABS), [
            when(wait[slot] > 0, [wait.replace(slot, wait[slot] - 1)])
            for wait in (L.mhz_vine_wait1, L.mhz_vine_wait2)
        ]),
        c['onKind'](LIFT, [call('mhz_vine_ratchet'), call('mhz_vine_handles')]),
        c['onKind'](CURL, [call('mhz_vine_curl')]),
        c['onKind'](STICKY, [call('mhz_vine_recoil')]),
        c['onKind'](SWING, [call('mhz_vine_swing')]),
    ]


def _pin(row, drop):
    return [V.player_x.set(get('x', row)), V.player_y.set(get('y', row) - drop)]


def _pin_handle():
    # the pulley writes only the position words. the rider keeps both subpixels through release
    return [
        V.player_x.set(floor(get('x', ROW)) + V.player_x % 1),
        V.player_y.set(0 - floor(0 - get('y', ROW)) - 66 - (0 - V.player_y) % 1),
    ]


def _attach(c):
    return [
        *reset_air_moves(), call('s3k_char_clear') if characters_live(c['view']) else [],
        ROW.set(V.obj_i), FACE.set(V.facing), PULL.set(0), V.mhz_vine_steps.set(0),
        ANGLE.set(0), SPEED.set(0), V.obj_controlled.set(1), V.obj_standing.set(0),
        V.vx.set(0), V.vy.set(0), V.grounded.set(0), V.rolling.set(0), V.spin_charge.set(0),
        V.ground_speed.set(0), V.surface_angle.set(0), V.s3k_jumping.set(0), V.player_pose.set('fall'),
        V.edge_z.set(0), V.z_prev.set(held('jump')), broadcast('sfx_grab'),
    ]


def _twist_entry(c):
    direction = get('flip')
    upper = all_(~(Y < -48), Y < -16, V.vx * direction > 0)
    lower = all_(~(Y < 16), Y < 48, V.vx * direction < 0)
    entering = all_(V.grounded, X * V.vx < 0, ~(abs_(X) < 48), ~(abs_(X) > 64), upper | lower)
    return when(entering, [
        *reset_air_moves(), call('s3k_char_clear') if characters_live(c['view']) else [],
        ROW.set(V.obj_i), V.obj_controlled.set(1), V.obj_standing.set(0),
        FACE.set(1 - 2 * (V.vx < 0)), V.facing.set(FACE), SPEED.set(abs_(V.vx)),
        when(upper | (SPEED < 6), [V.move_lock.set(20)]), when(SPEED < 6, [SPEED.set(6)]),
        V.surface_angle.set(0), V.ground_speed.set(FACE * SPEED), V.vy.set(0),
        ANGLE.set(64 + X * direction), V.spin_charge.set(0), V.skid_active.set(0),
    ])


def _grab(c):
    grip = V.obj_i + 2
    bar = all_(~(X < -22), X < 22, Y > 20, ~(Y > 36))
    pole = all_(V.grounded, ~(Y < -32), Y < 32, any_(
        all_(~(V.vx < 4), ~(X < 16), X < 40),
        all_(~(V.vx > -4), ~(X < -40), X < -16),
    ))
    return [
        X.set(floor(V.player_x) - get('x')), Y.set(get('y') + floor(0 - V.player_y)),
        c['onKind'](TWIST, [_twist_entry(c)]),
        c['onKind'](HANDLE, [when(all_(~(X < -16), X < 16, ~(Y < 48), Y < 72, V.vy < 0), [
            call('mhz_vine_attach'), *_pin_handle(),
        ])]),
        c['onKind'](BAR, [when(bar, [
            LOAD.set(V.vy), call('mhz_vine_attach'), SPEED.set(LOAD), V.player_y.set(get('y') - 20),
            when(~(abs_(SPEED) < 4), [ANGLE.set(32 + (SPEED < 0)), V.mhz_vine_steps.set(8)]),
        ])]),
        c['onKind'](POLE, [when(pole, [
            LOAD.set(1 - 2 * (V.vx < 0)), call('mhz_vine_attach'),
            FACE.set(LOAD), V.facing.set(FACE), ANGLE.set(8), V.player_x.set(get('x') + FACE * 18),
            V.grounded.set(1),
        ])]),
        c['onKind'](SWING, [
            X.set(floor(V.player_x) - get('x', grip)), Y.set(get('y', grip) + floor(0 - V.player_y)),
            when(all_(~(X < -16), X < 16, ~(Y < 0), Y < 24 + 16 * ~(V.vx < 4)), [
                LOAD.set(V.vx), call('mhz_vine_attach'), SPEED.set(LOAD), *_pin(grip, 20),
            ]),
        ]),
    ]


def _contact(c, *, second=False):
    wait = L.mhz_vine_wait2 if second else L.mhz_vine_wait1
    free = all_(ROW.eq(0), ~V.obj_controlled, ~V.obj_boss_controlled, ~V.hurt_active, V.s3k_dead.eq(0),
                V.s3k_player_hold.eq(0),
                V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0))
    if second:
        free = free & V.s3k_sidekick.eq(1)
    return [
        when(c['is'](*GRABS), [when(free & wait[get('range')].eq(0), [
            call('mhz_vine_grab'),
            when(ROW > 0, [call('s3k_player_pose_update')]) if second else [],
        ])]),
        c['onKind'](STICKY, [when(free, _sticky_contact(2 if second else 1))]),
    ]


def _wait(c, slot, ticks):
    wait = L.mhz_vine_wait1.replace(slot, ticks)
    if characters_live(c['view']):
        wait = when(V.s3k_p2_pass, [L.mhz_vine_wait2.replace(slot, ticks)], else_=[wait])
    return wait


def _release(c, ticks):
    return [_wait(c, get('range', ROW), ticks), ROW.set(0), V.obj_controlled.set(0), PULL.set(0)]


def _jump(c, ticks):
    return [*_release(c, ticks), V.grounded.set(0), V.s3k_jumping.set(1), V.rolling.set(1),
            V.jump_cut_possible.set(1), V.player_pose.set('jump')]


def _steer():
    return [when(held('left'), [V.vx.set(-2)]), when(held('right'), [V.vx.set(2)])]


def _ride_handle(c):
    direction = any_(held('left'), held('right'), held('up'), held('down'))
    # sub_3E508 reads the last render's 24 px extents before testing jump
    x = floor(V.player_x) - floor(V.camera_x)
    y = floor(0 - V.player_y) - floor(0 - V.camera_y)
    width, height = c['view']['halfWidth'] + 24, c['view']['height'] / 2 + 24
    outside = any_(x < -width, ~(x < width), y < -height, ~(y < height))
    return [when(outside, [call('mhz_vine_interrupt')], else_=[
        when(V.edge_z, [
            when(~direction, [JUMP_SLOT.set(get('range', ROW))]),
            V.vx.set(0), *_steer(), V.vy.set(3.5), *_jump(c, 18 + 42 * direction),
        ], else_=[
            when(held('left'), [FACE.set(-1)]), when(held('right'), [FACE.set(1)]),
            V.facing.set(FACE), *_pin_handle(), PULL.set(held('down')),
            when(V.edge_down & (get('state', get('parent', ROW)) > 0), [broadcast('sfx_pulley_move')]),
        ]),
    ])]


def _ride_bar(c):
    center = get('x', ROW)
    steps = V.mhz_vine_steps
    return [
        when(held('left') & (floor(V.player_x) > center - 22), [V.player_x.change(-1), steps.change(1)]),
        when(held('right') & (floor(V.player_x) < center + 21), [V.player_x.change(1), steps.change(1)]),
        when(V.edge_z, [V.vy.set(5), *_jump(c, 31)], else_=[
            when(ANGLE.eq(40) | ANGLE.eq(5), [
                V.vy.set(SPEED), when(ANGLE.eq(40), [V.vy.change(0 - floor(0 - SPEED * 128) / 256)]),
                V.s3k_jumping.set(0), *_release(c, 9),
            ], else_=[
                when(~(abs_(SPEED) < 4), [ANGLE.set((ANGLE + 12) % 256)]),
                V.player_y.set(get('y', ROW) - L.mhz_vine_bar_y[floor(ANGLE / 16) + 1]),
            ]),
        ]),
    ]


def _ride_pole(c):
    return [
        when(V.edge_z, [V.vy.set(5), *_jump(c, 31)], else_=[
            V.grounded.set(1), when(ANGLE.eq(248), [
                V.player_x.set(get('x', ROW)), V.vx.set(16 * FACE), V.ground_speed.set(V.vx),
                V.move_lock.set(15), V.s3k_jumping.set(0), V.player_pose.set('run'), *_release(c, 9),
            ], else_=[
                ANGLE.change(8), V.player_x.set(get('x', ROW) + FACE * L.mhz_vine_bar_x[floor(ANGLE / 16) + 1]),
            ]),
        ]),
    ]


def _ride_swing(c):
    grip = ROW + 2
    return [
        ANGLE.set(floor(get('vx', ROW) / 256)), TURN.set(floor((ANGLE * FACE + 16) % 256 / 32) + 1),
        when(V.edge_z, [
            when(get('state', ROW).eq(1), [
                V.vx.set(_cos(ANGLE) * 12 / 256), V.vy.set(_sin(ANGLE) * -12 / 256),
            ], else_=[
                V.vx.set(get('vx', grip)), *_steer(), V.vy.set(get('vy', grip) + 3.5),
            ]),
            *_jump(c, 60),
        ], else_=[
            when(get('state', ROW).eq(0), _pin(grip, 20), else_=[
                V.player_x.set(get('x', grip) + FACE * L.mhz_vine_grip_x[TURN]),
                V.player_y.set(get('y', grip) - L.mhz_vine_grip_y[TURN]),
            ]),
        ]),
    ]


# monitor_give_speedshoes, the three transforms and revert overwrite the rider's dry movement parameters
def _twist_speeds():
    def running(cap, acceleration, braking):
        return [CAP.set(cap), ACCEL.set(acceleration / 256), BRAKE.set(braking / 256)]

    return [
        when(super_forms.shoes_active(), running(12, 24, 128), else_=[
            when(V.s3k_super_active, [
                when(V.s3k_char.eq(CHAR['sonic']), running(10, 48, 256), else_=running(8, 24, 192)),
            ], else_=running(6, 12, 128)),
        ]),
        when(V.s3k_super_active, [DRAG.set(12 / 256)], else_=[DRAG.set(ACCEL)]),
    ]


# sonic_move checks left before right. the vine drops the rider well before braking can reverse him
def _twist_motion():
    horizontal = held('left') | held('right')
    opposite = (held('left') & FACE.eq(1)) | (held('right') & FACE.eq(-1))

    def steer(key, direction):
        accelerate = when(SPEED < CAP, [SPEED.change(ACCEL), when(SPEED > CAP, [SPEED.set(CAP)])])
        return when(held(key), [when(FACE.eq(direction), [accelerate], else_=[SPEED.change(0 - BRAKE)])])

    return [
        when(V.rolling, [
            when(V.move_lock.eq(0) & opposite, [SPEED.change(-32 / 256)]),
            SPEED.change(DRAG / -2),
        ], else_=[
            when(V.move_lock.eq(0), [steer('left', -1), steer('right', 1)]),
            when(~horizontal, [SPEED.change(0 - DRAG)]),
        ]),
        V.grounded.set(1), V.ground_speed.set(FACE * SPEED), V.vx.set(V.ground_speed),
        when(V.rolling, clamp('vx', -16, 16), else_=[when(~horizontal & held('down'), [V.rolling.set(1)])]),
        V.player_x.change(V.vx), when(V.move_lock > 0, [V.move_lock.change(-1)]),
    ]


def _ride_twist(c):
    direction = get('flip', ROW)
    inverted = ANGLE > 64
    leave = [
        V.surface_angle.set(180 * inverted),
        when(inverted, [
            V.ground_speed.set(0 - V.ground_speed), V.vx.set(0 - V.vx), V.facing.set(0 - FACE),
        ]),
        *_release(c, 2),
    ]
    return [
        when(V.edge_z, [
            # rideobject_setride leaves x velocity intact even when the vine raises ground speed to 6
            X.set(V.vx), call('physics_jump'), V.vx.set(X), *_release(c, 2),
        ], else_=[
            *_twist_motion(), X.set(floor(V.player_x) - get('x', ROW)), ANGLE.set(64 + X * direction),
            when(SPEED < 5, _release(c, 2), else_=[when((X < -64) | ~(X < 64), leave, else_=[
                TURN.set(_cos(ANGLE + 128)),
                V.player_y.set(get('y', ROW) - floor(TURN / 16) - floor(V.collision_radius * TURN / 256)),
                V.player_pose.set('run'),
            ])]),
        ]),
    ]


def _poses(c):
    def riding(*kinds):
        return c['rowIs'](*kinds, index=ROW)

    length = get('timer', ROW)
    rotating = any_(riding(TWIST, POLE), riding(SWING) & (get('state', ROW) > 0),
                    riding(BAR) & ~(abs_(SPEED) < 4))
    # match the two pose timelines prepared by intake_vines; the other characters use their own grip timing
    step = floor(V.mhz_vine_steps / 8) % 2
    hang = [
        *hold_pose('hang', ROW, FACE, V.player_x, V.player_y + 21),
        LOAD.set(3 + step),
        when(riding(HANDLE), [LOAD.set(((length > 0) | PULL) + (length > 31))]),
        when(riding(SWING), [LOAD.set(L.mhz_vine_lean[floor((ANGLE * FACE + 8) % 256 / 16) + 1])]),
        LOAD.set(LOAD * 6),
    ]
    spin = [
        *hold_pose('twirl', ROW, FACE, V.player_x, V.player_y),
        when(riding(TWIST), [
            when(FACE.eq(get('flip', ROW)), [LOAD.set(7 + floor((143 - ANGLE) % 256 / 22))],
                 else_=[LOAD.set(floor((ANGLE + 11) % 256 / 22))]),
        ]),
        when(riding(POLE), [LOAD.set(14 + floor(ANGLE / 16))]),
        when(riding(BAR), [
            LOAD.set(30 + step * 16 + floor(ANGLE / 16)),
            when(ANGLE.eq(32) | ANGLE.eq(33), [LOAD.set(46)]),
        ]),
        when(riding(SWING), [LOAD.set(62 + floor((ANGLE * FACE + 16) % 256 / 32))]),
    ]
    frame = [V.obj_previous_pose.set(V.obj_player_pose), V.obj_previous_pose_object.set(ROW),
             V.obj_player_pose_ticks.set(LOAD - 1)]
    return [when((ROW > 0) & ~V.hurt_active, [
        when(rotating, spin, else_=hang),
        when(V.s3k_char.eq(CHAR['sonic']), frame) if characters_live(c['view']) else frame,
    ])]


def _reset(rec):
    return [*(rec['mhz_vine_' + name].set(0) for name in RIDER), rec.obj_controlled.set(0)]


def _drop_partner(c):
    if not characters_live(c['view']):
        return []
    return [when(P2.mhz_vine_row > 0, [
        *_reset(P2), P2.obj_player_pose.set(''), P2.obj_player_pose_object.set(0), P2.obj_player_pose_ticks.set(0),
    ])]


def _home(c):
    partner = []
    if characters_live(c['view']):
        partner = when(P2.mhz_vine_row.eq(V.obj_i), _drop_partner(c))
    return [
        when(c['rowIs'](*GRABS), [
            L.mhz_vine_wait1.replace(get('range'), 0), L.mhz_vine_wait2.replace(get('range'), 0),
            when(ROW.eq(V.obj_i), _reset(P1)), partner,
        ]),
        when(c['rowIs'](GRIP), [put('visible', 1)]),
        when(c['rowIs'](CURL), [put('timer', 64)]),
    ]


def _respawn(c):
    # a checkpoint reloads the complete mechanism, including its independently positioned children
    kinds = (*KINDS.values(), CURL_LINK, STICKY_LINK, HANDLE, CHAIN, ARM, GRIP)
    return [
        *_drop_partner(c), V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
            when(c['rowIs'](*kinds), [call('s3k_object_home')]), V.obj_i.change(1),
        ]),
    ]


def _interrupt(c):
    wait = 60 - 29 * c['rowIs'](BAR, POLE, index=ROW) - 58 * c['rowIs'](TWIST, index=ROW)
    return [when(JUMP_SLOT > 0, [_wait(c, JUMP_SLOT, 60), JUMP_SLOT.set(0)]),
            when(ROW > 0, _release(c, wait)), V.obj_player_pose.set(''), V.obj_player_pose_object.set(0),
            V.obj_player_pose_ticks.set(0)]


def _select(c):
    outside = any_(abs_(V.player_x - V.camera_x) > c['view']['halfWidth'] + 24,
                   abs_(V.player_y - V.camera_y) > c['view']['height'] / 2 + 32)
    interrupted = any_(V.hurt_active, V.obj_boss_controlled, V.s3k_ring_hold > 0, V.s3k_transition_lock > 0,
                       V.s3k_player_hold > 0,
                       ~get('active', ROW).eq(1), outside & ~c['rowIs'](HANDLE, index=ROW))
    return [
        V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel.set(0), V.obj_tunnel_fan.set(0),
        when((ROW > 0) & interrupted, [call('mhz_vine_interrupt')]), V.obj_controlled.set(ROW > 0),
        when(c['rowIs'](TWIST, index=ROW), [call('mhz_vine_speeds')]),
    ]


def _ride(c):
    # select once so a release cannot hand this movement tick to another ride
    rides = [(HANDLE, 'pump'), (BAR, 'bar'), (POLE, 'pole'), (SWING, 'orbit'), (TWIST, 'twist')]
    movement = [V.vx.set(0), V.vy.set(0)]
    for kind, name in reversed(rides):
        movement = [when(c['rowIs'](kind, index=ROW), [call('mhz_vine_' + name)], else_=movement)]
    return carried_tick([
        when(~c['rowIs'](TWIST, index=ROW), clear_actions()),
        when(ROW > 0, [V.facing.set(FACE)]), *movement, call('s3k_path_tick'),
    ], clear=False)


def physics_reset(acts):
    clear = [ROW.set(0), PULL.set(0)]
    interrupt = [when((ROW > 0) | (JUMP_SLOT > 0), [call('mhz_vine_interrupt')])]
    return {'releases': {'kill': interrupt, 'hurt': list(interrupt), 'launch': clear,
                         'spring': list(clear), 'reset': list(clear)}}


def machinery(c):
    reset = [*_reset(P1), V.obj_tunnel.set(0), V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0)]
    return {'declarations': [], 'procedures': [
        procedure('s3k_machinery_reset', reset), procedure('s3k_machinery_controlled', _select(c)),
        procedure('s3k_controlled_tick', _ride(c)),
    ]}


def sidekick_move(c, ordinary):
    return [
        when(ROW > 0, [
            call('s3k_machinery_controlled'), when(ROW.eq(0), [call('s3k_player_pose_update')]),
        ]),
        when(ROW > 0, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'), call('s3k_controlled_tick'),
            call('s3k_char_carried_pose'), call('s3k_player_pose_update'),
        ], else_=ordinary),
    ]


def _procedures(c):
    return [
        procedure('mhz_vine_grab', _grab(c), label='check vine and bar grips'),
        procedure('mhz_vine_attach', _attach(c), label='take the grip'),
        procedure('mhz_vine_interrupt', _interrupt(c), label='drop the grip'),
        procedure('mhz_vine_curl', _curl(c), label='bend the curled vine',
                  comment='The farther rider opens the vine. Each link bends a little more than the one before.'),
        procedure('mhz_vine_ratchet', _ratchet(), label='raise the pulley',
                  comment='The two handle depths average together. Each new notch spends one step of the lift.'),
        procedure('mhz_vine_handles', _handles(), label='move the pulley handles',
                  comment='Save each depth and let the handles rise. After both players move, either can pull '
                          'from the saved depth, even when they share a handle.'),
        procedure('mhz_vine_pump', _ride_handle(c), label='pump the handle',
                  comment='Keep the neutral jump slot through contacts. A hit on this tick takes priority '
                          'and extends the wait from 18 ticks to 60.'),
        procedure('mhz_vine_stretch', _stretch(), label='space the sticky links'),
        procedure('mhz_vine_tension', _tension(), label='pull toward the vine'),
        procedure('mhz_vine_recoil', _recoil(c), label='spring back after a spin dash',
                  comment='Finish on a tick that starts level with the anchor. The next tick opens the grip '
                          'to both players. Player 2 wins a tie only on that first grab.'),
        procedure('mhz_vine_swing', _swing(c), label='turn the swing vine'),
        procedure('mhz_vine_settle', _settle_swing(), label='slow the empty swing'),
        procedure('mhz_vine_orbit', _ride_swing(c), label='ride the swing vine',
                  comment='Enter moving right at 4 pixels per tick or faster to spin. Jump to launch along the tangent.'),
        procedure('mhz_vine_bar', _ride_bar(c), label='move along the horizontal bar'),
        procedure('mhz_vine_pole', _ride_pole(c), label='spin around the pole'),
        procedure('mhz_vine_speeds', _twist_speeds(), label='set twist running speeds',
                  comment='Read this rider before the shoe and ring timers count down. Shoes apply only until '
                          'transformation or reversion overwrites them. Super and Hyper keep ordinary drag '
                          'even with shoes. Rolling halves drag and always brakes by 1/8.'),
        procedure('mhz_vine_twist', _ride_twist(c), label='run along the twist',
                  comment='The twist turns the pose only. Jump straight up before steering or slowing. '
                          'Otherwise move and count down the lock even on the last step, then let go below 5.'),
    ]


# scroll around the pivot while the rider circles it, preserving the engine's camera limits
def _camera(c):
    swing = get('kind', ROW).eq(SWING) & get('state', ROW).eq(1)
    pivot = get('x', ROW)
    return [when(all_(ROW > 0, ~V.hurt_active, ~V.s3k_boss_camera_lock, swing | get('kind', ROW).eq(POLE)), [
        V.camera_x.set(pivot), clamp('camera_x', V.s3k_cam_from_x - 16, V.s3k_cam_from_x + 16),
        clamp('camera_x', V.s3k_cam_min_x, V.s3k_cam_max_x),
        V.camera_native_x.set(pivot), clamp('camera_native_x', V.s3k_cam_min_x, V.s3k_cam_max_x),
        when(swing, [
            V.camera_y.set(get('y', ROW) + c['view']['cameraGroundOffset']),
            clamp('camera_y', V.s3k_cam_from_y - 24, V.s3k_cam_from_y + 24),
            clamp('camera_y', V.s3k_cam_min_y, V.s3k_cam_max_y),
            V.camera_native_y.set(get('y', ROW) - 16), clamp('camera_native_y', V.s3k_cam_min_y, V.s3k_cam_max_y),
        ]),
    ])]


game = {'sidekickMove': sidekick_move, 'cameraLock': _camera, 'afterPlayers': _after_players}
family = {
    'kinds': KINDS, 'invisible': [TWIST, CURL, STICKY], 'platformKinds': [CURL, POLE],
    'initRow': _init, 'childRows': _children,
    'motionKinds': [*GRABS, LIFT, CURL, STICKY], 'machineryMotion': _motion,
    'machineryContact': _contact, 'machineryContactP2': lambda c: _contact(c, second=True),
    'poses': _poses, 'homeResets': _home, 'respawnTail': _respawn, 'resetTail': _drop_partner,
    'afterWindow': lambda c: [when(~V.s3k_sidekick.eq(1), _drop_partner(c))] if characters_live(c['view']) else [],
    'declarationsAfterSprings': _declarations, 'proceduresAfterEffects': _procedures,
}
