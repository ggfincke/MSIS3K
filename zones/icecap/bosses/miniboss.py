# zones/icecap/bosses/miniboss.py
# run the act 1 miniboss & its persistent ice ball children

from engine.core.tables import read_table
from engine.core.animate import RANDOM_RESEED, flicker
from engine.core.blocks import V, broadcast, call, floor, item, list_, procedure, repeat, replace, scalar, when
from engine.objects.rows import abs_, all_, damage, get, put, touch
from engine.player.physics import boss_hit
from zones.icecap.bosses.encounter_visuals import move_fragment

MID_BOSS = 'icz-miniboss'
ICE = 'icz-miniboss-ice'
SHELL = 'icz-miniboss-shell'
ROW = V.icz_arena_row
PHASE, TICKS = V.icz_miniboss_phase, V.icz_miniboss_ticks
STEP, PASSES = V.icz_miniboss_step, V.icz_miniboss_passes
PATTERN, SPEED = V.icz_miniboss_pattern, V.icz_miniboss_speed
BALL, INDEX = V.icz_miniboss_ball, V.icz_miniboss_ice_index
ARENA_LEFT = 1776
TOP = V.icz_miniboss_top
TARGET_ANGLE, SYNCHRONIZING = V.icz_miniboss_alignment, V.icz_miniboss_synchronizing
ANGLE, TILT, DX, DY = V.icz_miniboss_angle, V.icz_miniboss_tilt, V.icz_miniboss_dx, V.icz_miniboss_dy
ANGLES, TILTS = 'icz_miniboss_ice_angles', 'icz_miniboss_ice_tilts'
REAR, TOUCHED = V.icz_miniboss_rear, V.icz_miniboss_touched

DESCEND, CRACK, CHARGE, GATHER, DIP, SWEEP, TURN, ALIGN, SCATTER, RECOVER, RISE, BREAKING, CLEARED = range(1, 14)
REST, LIFT, CONVERGE, ORBIT, SYNC, FAN, FLING, OVERHEAD, FALL = range(9)
ICE_COUNT = 8
SWEEP_PATTERN = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'SWEEP_PATTERN', tuple, 8)
SHELL_OFFSETS = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'SHELL_OFFSETS', tuple, 6)
SHELL_X = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'SHELL_X', tuple, 6)
SHELL_Y = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'SHELL_Y', tuple, 6)
SHELL_LIFE = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'SHELL_LIFE', tuple, 6)
# ChildObjDat_719B0 and the four Set_IndexedVelocity entries starting at byte 8
HULL_PIECES = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'HULL_PIECES', tuple, 4)
CHILD_SPEEDS = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'CHILD_SPEEDS', tuple, 8)

# the original quarter-circle lookup tops out at 48 px
ORBIT_LOOKUP = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'ORBIT_LOOKUP', tuple, 64)


SINE_QUARTER = read_table('zones/icecap/assets/tables/bosses-miniboss.json', 'SINE_QUARTER', tuple, 65)


def tail_rows(c):
    if not c['has'](2):
        return []
    return [
        {'kind': kind, 'subtype': index, 'source': -2, 'x': 0, 'y': 0, 'active': 0, 'visible': 1,
         'width': 12, 'top': 12, 'flip': 1, 'flip_y': 1}
        for kind, count in ((ICE, ICE_COUNT), (SHELL, len(SHELL_OFFSETS) + len(HULL_PIECES))) for index in range(count)
    ]


def declarations(c):
    if not c['live'](MID_BOSS):
        return []
    names = (
        'phase', 'ticks', 'step', 'passes', 'pattern', 'speed', 'ball', 'ice_index', 'top',
        'alignment', 'synchronizing', 'angle', 'tilt', 'dx', 'dy', 'rear', 'touched',
    )
    return [*(scalar('icz_miniboss_' + name) for name in names),
            list_('icz_miniboss_orbit', ORBIT_LOOKUP), list_('icz_miniboss_sweeps', SWEEP_PATTERN),
            list_('icz_miniboss_sine', SINE_QUARTER),
            list_(ANGLES, [0] * ICE_COUNT), list_(TILTS, [0] * ICE_COUNT)]


def _slots(c, kind):
    return [number for number, row in enumerate(c['rows'], 1) if row['kind'] == kind]


def _change(phase, ticks=0):
    return [PHASE.set(phase), TICKS.set(ticks)]


def _hide_children(c):
    return [put('active', 0, number) for kind in (ICE, SHELL) for number in _slots(c, kind)]


def reset(c):
    return [PHASE.set(0), *_hide_children(c)] if c['live'](MID_BOSS) else []


def _ice_lane(base_y):
    # random_number returns a new low word but keeps the old seed in d0's high word
    return [
        DY.set(floor(V.s3k_rng_seed / 65536)),
        when((V.s3k_rng_seed % 65536).eq(0), [DY.set(RANDOM_RESEED // 65536)]),
        call('s3k_random_number'),
        put('x', ARENA_LEFT - 32 + INDEX * 64 + V.s3k_rng_word % 8 - 3, BALL),
        put('y', base_y - DY % 8 + 3, BALL),
    ]


def _begin(c):
    first = _slots(c, ICE)[0]
    return procedure('icz_miniboss_begin', [
        V.obj_boss_hp.set(6), PATTERN.set(1), SPEED.set(2), SYNCHRONIZING.set(0),
        TOP.set(get('home_y', ROW) - 56),
        put('x', get('home_x', ROW), ROW), put('y', get('home_y', ROW), ROW),
        put('vx', 0, ROW), put('vy', -0.5, ROW), put('flip', 1, ROW), put('frame', 0, ROW),
        put('is_target', 1, ROW), *_change(DESCEND, 192),
        BALL.set(first), INDEX.set(0), repeat(ICE_COUNT, [
            put('parent', ROW, BALL), put('state', REST, BALL), put('frame', 6, BALL),
            *_ice_lane(TOP - 216),
            put('active', 1, BALL), BALL.change(1), INDEX.change(1),
        ]),
        [[put('parent', ROW, number), put('active', 1, number), put('visible', 1, number), put('frame', index, number),
          put('timer', 0, number),
          put('x', get('x', ROW) + SHELL_OFFSETS[index][0], number),
          put('y', get('y', ROW) + SHELL_OFFSETS[index][1], number)]
         for index, number in enumerate(_slots(c, SHELL)[:len(SHELL_OFFSETS)])],
    ], label='start the IceCap miniboss',
       comment='Both Act 1 routes use the same body and eight reusable ice slots. Their original placement picks the arena.')


def _start_sweep():
    return [
        SPEED.set(0 - SPEED), put('vx', SPEED, ROW), put('vy', -3, ROW),
        *_change(SWEEP, 96), broadcast('sfx_boss_rotate'),
    ]


def _body_motion(c):
    return procedure('icz_miniboss_move_body', [
        STEP.set(PHASE), TICKS.change(-1),
        when(STEP.eq(SWEEP) & (TICKS > 0), [put('vy', get('vy', ROW) + 1 / 16, ROW)]),
        when((STEP.eq(SWEEP) & (TICKS > 0)) | STEP.eq(DESCEND) | STEP.eq(DIP) | STEP.eq(RISE), [
            put('x', get('x', ROW) + get('vx', ROW), ROW),
            put('y', get('y', ROW) + get('vy', ROW), ROW),
        ]),
        when(STEP.eq(ALIGN) & ~SYNCHRONIZING, _change(SCATTER, 105)),
        when(TICKS.eq(0), [
            when(STEP.eq(DESCEND), _change(CRACK, 32)),
            when(STEP.eq(CRACK), _change(CHARGE, 64)),
            when(STEP.eq(CHARGE), [*_change(GATHER, 128), broadcast('sfx_tunnel_booster')]),
            when(STEP.eq(GATHER), [put('vy', -3, ROW), *_change(DIP, 8)]),
            when(STEP.eq(DIP), [
                PASSES.set(item('icz_miniboss_sweeps', PATTERN)),
                PATTERN.set(PATTERN % len(SWEEP_PATTERN) + 1), *_start_sweep(),
            ]),
            when(STEP.eq(SWEEP), _change(TURN, 64)),
            when(STEP.eq(TURN), [
                PASSES.change(-1),
                when(PASSES > 0, _start_sweep(), else_=[
                    TARGET_ANGLE.set(128 * (get('x', ROW) > ARENA_LEFT + 160)),
                    SYNCHRONIZING.set(1), *_change(ALIGN),
                ]),
            ]),
            when(STEP.eq(SCATTER), _change(RECOVER, 64)),
            when(STEP.eq(RECOVER), [put('vx', 0, ROW), put('vy', 1, ROW), *_change(RISE, 24)]),
            when(STEP.eq(RISE), _change(CRACK, 256)),
        ]),
        put('frame', flicker(c['view'], get('cooldown', ROW)) * ~V.opt_flash, ROW),
        put('is_target', get('cooldown', ROW).eq(0), ROW),
    ], label='move the IceCap miniboss',
       comment='A sweep has 95 steps at two pixels per tick. Upward acceleration bends each pass back toward its starting height.')


def _place_orbit():
    quarter = floor(ANGLE / 64)
    along = item('icz_miniboss_orbit', ANGLE % 64 + 1)
    across = item('icz_miniboss_orbit', 64 - ANGLE % 64)
    cosine = item('icz_miniboss_sine', abs_(64 - TILT % 128) + 1)
    edge = (TILT % 128 < 32) | (TILT % 128 > 95)
    return procedure('icz_miniboss_place_ice', [
        DX.set(along), DY.set(across),
        when((quarter % 2).eq(1), [DX.set(across), DY.set(along)]),
        when(quarter > 1, [DX.set(0 - DX)]),
        when((quarter % 3) > 0, [DY.set(0 - DY)]),
        REAR.set((quarter.eq(1) | quarter.eq(2)).eq(TILT < 128)),
        when(~TILT.eq(0), [
            DY.set((1 - 2 * (DY < 0)) * floor(abs_(DY) * cosine / 256)),
            when((TILT > 63) & (TILT < 192), [DY.set(0 - DY)]),
        ]),
        put('x', floor(get('x', ROW)) + DX, BALL),
        put('y', 0 - floor(0 - get('y', ROW)) - DY, BALL),
        put('frame', 6, BALL),
        when(~edge, [put('frame', 5 + 3 * REAR, BALL)]),
        put('range', REAR, BALL),
    ], label='place ice on its orbit',
       comment='Two quarter-circle lookups give the horizontal and vertical offsets. Tilt compresses the vertical offset and picks the draw layer.')


def _orbit(tilting=True):
    return [
        replace(ANGLES, INDEX + 1, (item(ANGLES, INDEX + 1) + 4) % 256), ANGLE.set(item(ANGLES, INDEX + 1)),
        replace(TILTS, INDEX + 1, (item(TILTS, INDEX + 1) + 1) % 256) if tilting else [],
        TILT.set(item(TILTS, INDEX + 1) if tilting else 0), call('icz_miniboss_place_ice'),
    ]


def _wait(state, ticks=0):
    return [put('state', state, BALL), put('timer', ticks, BALL)]


def _move_ice():
    timer = get('timer', BALL)
    return [put('x', get('x', BALL) + get('vx', BALL), BALL),
            put('y', get('y', BALL) + get('vy', BALL), BALL), put('timer', timer - 1, BALL)]


def _collect():
    timer = get('timer', BALL)
    return [
        when(STEP.eq(REST) & PHASE.eq(GATHER), _wait(LIFT, 64)),
        when(STEP.eq(LIFT), [
            put('x', get('x', BALL) + 1 - 2 * (V.stage_ticks % 2), BALL),
            put('y', get('y', BALL) + 0.25, BALL), put('timer', timer - 1, BALL),
            when(timer.eq(0), [
                ANGLE.set(INDEX * 32), TILT.set(0), DX.set(get('x', BALL)), DY.set(get('y', BALL)),
                put('vx', DX, BALL), put('vy', DY, BALL), call('icz_miniboss_place_ice'),
                DX.set(get('vx', BALL)), DY.set(get('vy', BALL)),
                put('vx', floor((get('x', BALL) - DX) * 8) / 256, BALL),
                put('vy', floor((get('y', BALL) - DY) * 8) / 256, BALL),
                put('x', DX, BALL), put('y', DY, BALL), replace(ANGLES, INDEX + 1, ANGLE),
                replace(TILTS, INDEX + 1, 0), put('range', 0, BALL), *_wait(CONVERGE, 32),
            ]),
        ]),
        when(STEP.eq(CONVERGE), [
            *_move_ice(), when(timer.eq(0), [
                *_wait(ORBIT), when(INDEX.eq(0), [broadcast('sfx_boss_rotate')]),
            ]),
        ]),
    ]


def _release_ice():
    return [
        put('vx', (INDEX - 3) * (1 - 2 * (TARGET_ANGLE > 0)), BALL), put('vy', 4, BALL),
        *_wait(FAN),
    ]


def _scatter():
    timer = get('timer', BALL)
    return [
        when(STEP.eq(FAN), [
            when(item(ANGLES, INDEX + 1).eq(96 - INDEX * 4 + TARGET_ANGLE), _wait(FLING, 64), else_=_orbit(False)),
        ]),
        when(STEP.eq(FLING), [
            *_move_ice(), when(timer.eq(0), [
                *_ice_lane(TOP + 64), *_wait(OVERHEAD, 128),
            ]),
        ]),
        when(STEP.eq(OVERHEAD), [
            put('timer', timer - 1, BALL), when(timer.eq(0), [
                *_wait(FALL, 70), put('vx', 0, BALL), put('vy', -4, BALL), broadcast('sfx_level_projectile'),
            ]),
        ]),
        when(STEP.eq(FALL), [*_move_ice(), when(timer.eq(0), _wait(REST))]),
    ]


def _ice_motion():
    return procedure('icz_miniboss_move_ice', [
        STEP.set(get('state', BALL)),
        *_collect(),
        when(STEP.eq(ORBIT), [
            when(PHASE.eq(ALIGN), _wait(SYNC), else_=_orbit()),
        ]),
        when(STEP.eq(SYNC), [
            when(SYNCHRONIZING, [
                when(item(TILTS, INDEX + 1).eq(TARGET_ANGLE), _orbit(False), else_=_orbit()),
                when(all_(INDEX.eq(0), item(TILTS, INDEX + 1).eq(TARGET_ANGLE), item(ANGLES, INDEX + 1).eq(TARGET_ANGLE)), [
                    SYNCHRONIZING.set(0),
                ]),
            ]),
            when(~SYNCHRONIZING, _release_ice()),
        ]),
        *_scatter(),
    ], label='move one miniboss ice ball',
       comment='The balls become harmful after converging. Each leaves the orbit at its own angle, waits above the arena, then falls.')


def _shell_motion(c):
    return procedure('icz_miniboss_move_shell', [
        [[when(PHASE.eq(CRACK) & (get('timer', slot) < SHELL_LIFE[index]), [
            put('timer', get('timer', slot) + 1, slot),
        ]),
          put('x', get('x', ROW) + x + SHELL_X[index] * get('timer', slot), slot),
          put('y', get('y', ROW) + y + SHELL_Y[index] * get('timer', slot), slot)]
         for index, (slot, (x, y)) in enumerate(zip(_slots(c, SHELL), SHELL_OFFSETS))],
    ], label='break the miniboss ice shell')


def _break_parts(c):
    shell = _slots(c, SHELL)
    attached = (shell[:len(SHELL_OFFSETS)], _slots(c, ICE))
    return [
        [[put('vx', vx, slot), put('vy', vy, slot), put('state', REST, slot)]
         for children in attached for slot, (vx, vy) in zip(children, CHILD_SPEEDS)],
        [[put('x', get('x', ROW) + x, slot), put('y', get('y', ROW) + y, slot),
          put('vx', vx, slot), put('vy', 2, slot), put('frame', len(SHELL_OFFSETS) + frame, slot),
          put('active', 1, slot), put('visible', 1, slot)]
         for frame, (slot, (x, y, vx)) in enumerate(zip(shell[len(SHELL_OFFSETS):], HULL_PIECES, strict=True))],
    ]


def _tick(c):
    first = _slots(c, ICE)[0]
    children = [*_slots(c, SHELL), *_slots(c, ICE)]
    return procedure('icz_miniboss_tick', [
        when(all_(PHASE > 0, PHASE < BREAKING, V.s3k_dead.eq(0)), [
            call('icz_miniboss_move_body'), call('icz_miniboss_move_shell'),
            BALL.set(first), INDEX.set(0), repeat(ICE_COUNT, [
                call('icz_miniboss_move_ice'), BALL.change(1), INDEX.change(1),
            ]),
        ]),
        when(PHASE.eq(CLEARED), [BALL.set(first), repeat(len(children), [move_fragment(c, BALL), BALL.change(1)])]),
        when(PHASE.eq(BREAKING), [
            TICKS.change(-1), when(TICKS.eq(0), [
                *_break_parts(c),
                put('active', 0, ROW), put('visible', 0, ROW), *_change(CLEARED), call('s3k_act_clear'),
            ]),
        ]),
    ], label='update the IceCap miniboss')


def _defeat():
    return [
        put('is_target', 0, ROW), V.obj_boss_defeated.set(1), V.score.change(1000),
        *_change(BREAKING, 36),
        V.obj_i.set(ROW), V.obj_effect_type.set(5), call('s3k_spawn_effect'), broadcast('sfx_boss_explosion'),
    ]


def _body_contact(c):
    hit = boss_hit(hit=[
        when(V.homing_active | V.hit_request.eq(ROW), [V.obj_homing_hits.change(1)]),
        V.obj_boss_hp.change(-1), put('cooldown', 32, ROW), put('is_target', 0, ROW),
    ], defeat=_defeat())
    return when(get('cooldown').eq(0) & touch(12, 18), [
        TOUCHED.set(1), when(c['attacking'](), hit, else_=damage()),
    ])


def _contact(c):
    first = _slots(c, ICE)[0]
    return procedure('icz_miniboss_contact', [
        when(all_(PHASE > 0, PHASE < BREAKING, V.s3k_dead.eq(0), V.s3k_ring_hold.eq(0)), [
            TOUCHED.set(0), V.obj_i.set(ROW), call('s3k_object_delta'), _body_contact(c),
            V.obj_i.set(first), repeat(ICE_COUNT, [
                when(~TOUCHED & (get('state') > CONVERGE), [
                    call('s3k_object_delta'), when(touch(16, 8), [TOUCHED.set(1), *damage()]),
                ]),
                V.obj_i.change(1),
            ]),
        ]),
    ], label='check miniboss and ice contact',
       comment='The body gets first contact while vulnerable. Otherwise the first harmful ice ball touched takes the contact.')


def procedures(c):
    if not c['live'](MID_BOSS):
        return []
    return [_begin(c), _place_orbit(), _body_motion(c), _ice_motion(), _shell_motion(c), _tick(c), _contact(c)]


def draw_pass(row):
    return get('kind', row).eq(ICE) & get('range', row).eq(1)


def sidekick_contact(c):
    if not c['live'](MID_BOSS):
        return []
    return [
        c['onKind'](MID_BOSS, [when((PHASE > 0) & (PHASE < BREAKING), _body_contact(c))]),
        c['onKind'](ICE, [when(all_(PHASE > 0, PHASE < BREAKING, get('state') > CONVERGE, touch(16, 8)), damage())]),
    ]
