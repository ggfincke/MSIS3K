# zones/hidden-palace/events/teleporter.py
# charge the entrance lift and stage the separate two-player departure from the gallery

from functools import reduce

from engine.core.animate import cx, flicker
from engine.core.blocks import L, V, abs_, broadcast, call, floor, procedure, sin, when
from engine.core.tables import read_table
from engine.game import TIME_OVER
from engine.objects.rows import get, on_screen, put
from engine.player import assist
from engine.player.characters import P1, P2
from engine.player.sidekick_ai import ROUTINE
from zones.hidden_palace.events.route import (
    DUO, ENTRANCE, EXIT, HALL, KNUCKLES, KX, KY, LIFT, PHASE, POSE, TIME, capture, enter, hold_partner,
    lock_controls, release, rest, transfer,
)

PAD_X, PAD_Y = V.hpz_pad_x, V.hpz_pad_y
BEAM = V.hpz_beam
# Obj_TeleporterBeamSpawn waits 16 ticks, steps 6 strips over 12 odd frames, then Obj_TeleporterBeamWait
# waits 16 ticks before Obj_TeleporterBeamExpand advances $46 on level frames congruent to 3 mod 4
EXPAND = 56
ROLL = EXPAND + 8 * 4
RISE = EXPAND + 24 * 4
SCRIPTED = 0xA
MARKED, LANDED, COUNTING = 1, 2, 3


def contact(c):
    # loc_45596 turns the destination pad into the exit pad on the upper route
    right_pad = (KNUCKLES & get('subtype').eq(0)) | (~KNUCKLES & get('subtype').eq(0x4A))
    offset = floor(V.player_x) - get('x')
    return c['onKind']('teleporter', [
        when(PHASE.eq(ENTRANCE) & right_pad & V.s3k_dead.eq(0) & ~V.hurt_active & V.grounded & ~V.obj_controlled
             & V.obj_standing.eq(V.obj_i) & (offset > -13) & (offset < 12), [
                 *enter(LIFT), *capture(), PAD_X.set(get('x')), PAD_Y.set(get('y')),
                 BEAM.set(0), broadcast('sfx_charging'),
             ]),
    ])


def _step_beam():
    # wait 16 ticks (0..16), step 12 odd frames (16..38 -> 41), then wait 15 ticks (41..56) so tick 16 falls into expand
    frame = V.stage_ticks + 1
    return when(BEAM < 16, [BEAM.change(1)], else_=[
        when(BEAM < 40, [
            when((frame % 2).eq(1), [
                BEAM.change(2),
                when(BEAM.eq(40), [BEAM.set(41)]),
            ]),
        ], else_=[
            when(BEAM < EXPAND, [BEAM.change(1)], else_=[
                when((BEAM < RISE) & (frame % 4).eq(3), [BEAM.change(4)]),
            ]),
        ]),
    ])


def _center(x, y):
    # loc_456f4 & loc_45b1c read the level frame before stage_ticks advances
    frame = V.stage_ticks + 1
    return when((BEAM > ROLL) & (BEAM < RISE) & (frame % 2).eq(1), [
        y.change(1),
        when((frame % 4).eq(3), [x.change((floor(x) < PAD_X) - (floor(x) > PAD_X))]),
    ])


def _lift():
    return [
        when(V.s3k_player_hold.eq(0), [
            when((BEAM > ROLL - 1) & (BEAM < RISE), [V.player_pose.set('roll'), V.rolling.set(1)]),
            _center(V.player_x, V.player_y),
            when(BEAM.eq(RISE), [
                V.player_pose.set('idle'), V.s3k_player_hold.set(1), TIME.set(0), broadcast('sfx_transporter'),
                V.s3k_cam_min_x.set(cx(0xAA0)), V.s3k_boss_camera_lock.set(1),
            ]),
            _step_beam(),
        ], else_=[
            when(TIME < 75, [
                V.player_y.change(16),
                when(KNUCKLES & (V.player_x > 0xAFF) & (V.player_y + 16 > -0x2B0), transfer()),
            ]),
            when(TIME.eq(75) & ~KNUCKLES, [
                *enter(HALL), V.s3k_player_hold.set(0),
                V.previous_y.set(V.player_y), V.player_pose.set('roll'), V.rolling.set(1),
                V.s3k_boss_camera_lock.set(0), V.s3k_cam_max_x.set(cx(0x10E0)),
            ]),
        ]),
    ]


def _float():
    # loc_457be saves the actual landing height. the first swing call sets speed without moving
    step = TIME - 1
    return [
        V.player_pose.set('roll'), V.player_y.set(V.previous_y - floor(0 - step * (129 - step) / 64)),
        when(TIME.eq(65), release()),
    ]


def _departure():
    return [
        *enter(EXIT), *capture(), V.facing.set(-1),
        when(KX.eq(0x161C), [call('hpz_rest')], else_=[KX.set(0x161C), KY.set(-0x62C), *rest()]),
        PAD_X.set(0x15C0), PAD_Y.set(-0x620), BEAM.set(0), V.s3k_boss_camera_lock.set(1),
    ]


def _stop_at_mark(player, x):
    return [
        player.player_x.set(x), player.vx.set(0), player.ground_speed.set(0), player.facing.set(-1),
        player.spin_charge.set(0), player.jump_buffer.set(0),
    ]


def _board_partner():
    # loc_13830 skips cpu steering but keeps physics. leave a respawning partner alone until he returns
    return when(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(assist.CARRY), [
        when(V.s3k_cpu_routine.eq(SCRIPTED), [
            when(P2.grounded, [call('hpz_hold_partner'), V.s3k_cpu_routine.set(ROUTINE['follow'])]),
        ], else_=[
            when(floor(P2.player_x) < 0x1639, [
                assist.drop(), V.s3k_cpu_routine.set(SCRIPTED), V.s3k_cpu_auto_jump.set(0),
                P2.s3k_char_state.set(0), P2.tails_flap.set(0), *_stop_at_mark(P2, 0x1638),
            ]),
        ]),
    ])


def _board():
    # sub_45c8e visits player one first. crossing, landing and starting the timer are separate calls
    lineup = V.hpz_lineup
    partner_ready = DUO & V.s3k_sidekick.eq(3)
    return [
        when(lineup.eq(LANDED), [
            when(~DUO | partner_ready, [lineup.set(COUNTING)]),
        ], else_=[
            when(lineup.eq(MARKED), [when(V.grounded, [lineup.set(LANDED)])], else_=[
                when(floor(V.player_x) < 0x1629, [
                    *lock_controls(keep_jump=True), *_stop_at_mark(P1, 0x1628), lineup.set(MARKED),
                ]),
            ]),
        ]),
        when(lineup.eq(COUNTING) | (lineup.eq(LANDED) & partner_ready), _departure(), else_=[
            when(DUO, [_board_partner()]),
        ]),
    ]


def _cycle(pairs, base):
    # both raw animators advance before reading, then loop through the first frame on $fc
    tick, steps = 0, []
    for frame, delay in pairs[1:] + pairs[:1]:
        steps.append(when(V.hpz_age.eq(tick), [POSE.set(base + frame)]))
        tick += delay + 1
    return [*steps, V.hpz_age.set((V.hpz_age + 1) % tick)]


def _exit():
    frame = V.stage_ticks + 1
    return [
        # loc_45cf6 reloads the shared timer next tick if tails started it on player one's landing
        when(V.hpz_lineup.eq(LANDED), [V.hpz_lineup.set(COUNTING), TIME.set(0)]),
        when(TIME < 60, [call('hpz_rest')]),
        when(TIME.eq(60), [
            POSE.set(0x9A), V.hpz_age.set(0), V.hpz_dy.set(6), broadcast('sfx_sk_jump'),
        ]),
        when((TIME > 60) & (BEAM < ROLL), [
            when(KX > PAD_X, [
                call('hpz_roll'), KX.change(-0x1E0 / 256), KY.change(V.hpz_dy), V.hpz_dy.change(-0x38 / 256),
                when(~(floor(KX) > PAD_X), [KX.set(PAD_X), KY.set(-0x600), *rest()]),
            ], else_=[call('hpz_rest')]),
        ]),
        when(TIME.eq(120), [broadcast('sfx_charging')]),
        when(BEAM.eq(ROLL), [
            when((frame % 4).eq(0), [POSE.set(0x9A), V.hpz_age.set(0)], else_=[call('hpz_roll')]),
        ]),
        when((BEAM > ROLL) & (BEAM < RISE), [call('hpz_roll')]),
        _center(KX, KY),
        when(BEAM.eq(RISE), [broadcast('sfx_transporter'), BEAM.set(RISE + 1)]),
        when(~(TIME < 120), [_step_beam()]),
        when((TIME > 279) & (TIME < 332), [
            V.player_pose.set('jump'), V.player_x.change(-2),
            V.player_y.set(-0x635 + 62 * sin((TIME - 280) * 180 / 52) + (TIME - 280)),
        ]),
        when(TIME.eq(332), [
            V.player_x.set(PAD_X), V.s3k_player_hold.set(1), V.player_y.change(128), broadcast('sfx_transporter'),
        ]),
        when(DUO & (TIME > 339) & (TIME < 400), [
            V.s3k_p2_player_pose.set('jump'), V.s3k_p2_player_x.change(-2),
            V.s3k_p2_player_y.set(-0x635 + 62 * sin((TIME - 340) * 3) + TIME - 340),
        ]),
        when(DUO & TIME.eq(400), [
            V.s3k_p2_player_x.set(PAD_X), V.s3k_p2_s3k_player_hold.set(1),
            V.s3k_p2_player_y.change(128), broadcast('sfx_transporter'),
        ]),
        when(TIME.eq(392 + 60 * DUO), transfer()),
    ]


def procedures():
    # byte_6671f pairs each frame with a delay. byte_667c1 shares a single delay
    tired = read_table('zones/hidden-palace/assets/tables/transport.json', 'TIRED', list, 11)
    jump = read_table('zones/hidden-palace/assets/tables/transport.json', 'JUMP', list, 11)
    return [
        procedure('hpz_hold_partner', hold_partner(), label='hold Tails in place',
                  comment='Stop the hurt blink too. The partner skips his normal timers until control returns.'),
        procedure('hpz_lift', _lift(), label='ride the palace lift',
                  comment='Advance strips on odd frames and expand on frames congruent to 3 mod 4. Curl at step 8, '
                          'lift 30 pixels across steps 9 to 23, then ascend 74 steps of 16.'),
        procedure('hpz_arrival', [
            when(TIME < 48, [BEAM.set(RISE - 4 * floor((TIME + 1) / 2))], else_=[BEAM.set(0)]),
        ], label='close the beam at the upper pad',
            comment='Step down every second tick over 48 ticks. Step zero draws centered frame 9 once before clearing.'),
        procedure('hpz_float', _float(), label='float out of the lift',
                  comment='Start at the last lift position. Rise at 2 pixels per tick, losing 1/32 each tick until stopped.'),
        procedure('hpz_rest', _cycle(list(zip(tired[:-1:2], tired[1::2], strict=True)), 288), label='catch a breath'),
        procedure('hpz_roll', _cycle([(frame, jump[0]) for frame in jump[1:-2]], 0), label='spin into the beam'),
        procedure('hpz_board', [when(TIME > 144, _board())], label='line up at the exit',
                  comment='Lock input at each mark while keeping a valid jump cuttable on the next airborne step. '
                          'Cancel flight and dashes so gravity finishes the landing. If Tails starts the timer first, '
                          'player one resets it a tick later.'),
        procedure('hpz_depart', _exit(), label='follow Knuckles into the beam',
                  comment='Wait an extra second for the partner before starting Sky Sanctuary.'),
    ]


def _expand_lift(expand, step):
    # word_46734 gives matching y-down offsets for both halves. negate into y-up and sum its step drops
    lifts = [-left_y for left_y, _, right_y, _ in expand if left_y == right_y]
    if len(lifts) != len(expand) or lifts[-1] != 0:
        raise ValueError('Unexpected word_46734 y offsets')
    drops = [(i + 1, lifts[i] - lifts[i + 1]) for i in range(len(lifts) - 1) if lifts[i] != lifts[i + 1]]
    for idx, value in enumerate(lifts):
        if sum(delta * (idx < cut) for cut, delta in drops) != value:
            raise ValueError('Unexpected word_46734 y step')
    limit, base = drops[-1]
    terms = [(step < cut) if delta == 1 else delta * (step < cut) for cut, delta in drops[:-1]]
    return limit, reduce(lambda a, b: a + b, [base, *terms])


def _expand_frame(expand, side, step):
    # word_46734 steps each half up by two across two thresholds, four steps earlier on the right
    left_base, right_base = expand[0][1], expand[0][3]
    left_cuts = [i - 1 for i in range(1, len(expand)) if expand[i][1] != expand[i - 1][1]]
    right_cuts = [i - 1 for i in range(1, len(expand)) if expand[i][3] != expand[i - 1][3]]
    if right_base - left_base != 1 or len(left_cuts) != len(right_cuts):
        raise ValueError('Unexpected word_46734 frame steps')
    for idx, (_, left_f, _, right_f) in enumerate(expand):
        if left_base + sum(2 * (idx > cut) for cut in left_cuts) != left_f:
            raise ValueError('Unexpected word_46734 left frame')
        if right_base + sum(2 * (idx > cut) for cut in right_cuts) != right_f:
            raise ValueError('Unexpected word_46734 right frame')
    terms = [
        2 * (step > left_cut - side * (left_cut - right_cut))
        for left_cut, right_cut in zip(left_cuts, right_cuts, strict=True)
    ]
    return reduce(lambda a, b: a + b, [left_base + side, *terms])


def _palette_offset(timer):
    # sub_45866 holds each of word_4670c's ten steps for four ticks, mirroring the five ascending pairs
    return (5 - abs_(floor(timer / 4) - 5)) * 10 * (1 - V.opt_flash)


def _entrance_pads(c):
    pads = {
        row['subtype']: i for i, row in enumerate(c['rows'], 1) if row['kind'] == 'teleporter' and row['x'] == 0xB40
    }
    return pads[0], pads[0x4A]


def _living():
    # Process_Sprites skips level object logic under routine 6+; UpdateHUD_TimeOver kills before it on the last tick
    return V.s3k_dead.eq(0) & V.s3k_over.eq(0) & (V.obj_boss_defeated | (V.s3k_timer_ticks < TIME_OVER - 1))


def _pad_cycle(c, active_pad):
    # sub_45866 keeps $38/$39/$3a on each pad row (state = $38, timer = 4 * step + 3 - $39)
    upper, lower = _entrance_pads(c)
    arriving = V.obj_i.eq(upper) & ~active_pad & ~on_screen(c, 24, 16)
    return [when(_living(), [
        when(active_pad, [
            when(get('state').eq(0), [
                # loc_45660 & loc_45ad6 zero $39 on activation, so the next tick steps $3a immediately
                put('state', 1), put('timer', ((floor(get('timer') / 4) + 1) % 10) * 4),
            ], else_=[put('timer', (get('timer') + 1) % 40)]),
        ], else_=[
            put('state', 0),
            when(get('timer') > 3, [put('timer', (get('timer') + 1) % 40)], else_=[put('timer', 0)]),
        ]),
        # the upper pad first draws w/ the lower pad's colours, a row it reaches before that timer advances
        when(arriving, [put('frame', 10 + _palette_offset((get('timer', lower) + 1) % 40))],
             else_=[put('frame', 10 + _palette_offset(get('timer')))]),
    ])]


def _base_y(c, extra=()):
    def place(y):
        return [put('y', y), when(PAD_Y + 136 > get('y'), [put('y', PAD_Y + 136)]), *extra]

    # camera_tick runs after this pass, so predict the camera y for lift steps, the lift -> hall release and hall float
    follow = c['view']['cameraGroundOffset'] - c['view']['cameraDeadZone'] / 2
    next_cam = V.obj_ay
    clamp_cam = [
        when(next_cam < V.camera_y, [next_cam.set(V.camera_y)]),
        when(next_cam > V.s3k_cam_max_y, [next_cam.set(V.s3k_cam_max_y)]),
        when(next_cam < V.s3k_cam_min_y, [next_cam.set(V.s3k_cam_min_y)]),
    ]
    lifting = PHASE.eq(LIFT) & V.s3k_player_hold.eq(1) & (TIME < 74)
    releasing = PHASE.eq(LIFT) & V.s3k_player_hold.eq(1) & TIME.eq(74) & ~KNUCKLES
    floating = PHASE.eq(HALL) & V.s3k_transition_lock.eq(2) & (TIME < 48)
    # a flickering row is never recorded two ticks running, so name where this one was for the display blend
    previous = [
        L.hfr_prev_x.replace(V.obj_i, get('x')), L.hfr_prev_y.replace(V.obj_i, get('y')),
        L.hfr_prev_tick.replace(V.obj_i, V.hfr_tick),
    ] if c['view']['interpolated'] else []
    return [
        *place(V.camera_y + 8),
        when(lifting | releasing | floating, [
            *previous,
            when(lifting, [next_cam.set(V.camera_y + 16)], else_=[
                when(releasing, [next_cam.set(V.player_y + follow)], else_=[
                    next_cam.set(V.previous_y - floor(0 - TIME * (129 - TIME) / 64) + follow),
                ]),
                *clamp_cam,
            ]),
            *place(next_cam + 8),
        ]),
    ]


def blend(c):
    # the fully expanded beam leaves the pad partway through a camera step. clamp after interpolation
    floor_y = PAD_Y + 136
    return {'clampRow': [when(PHASE.eq(LIFT) & V.s3k_player_hold & get('kind', V.hfr_row).eq('beam'), [
        V.hfr_start_y.set(V.camera_y + 8),
        when(V.hfr_start_y < floor_y, [V.hfr_start_y.set(floor_y)]),
    ])]}


def beam(c):
    expand = read_table('zones/hidden-palace/assets/tables/beam-draw.json', 'EXPAND', tuple, 25)
    side = get('range')
    frame = V.stage_ticks + 1
    step = V.obj_ax
    width = 6 + step - (step - 18) * (step > 18)
    lift_limit, lift = _expand_lift(expand, step)
    upper, lower = _entrance_pads(c)
    matched_pad = PAD_X.eq(get('home_x')) & PAD_Y.eq(get('home_y'))
    active_pad = (BEAM > 0) & matched_pad
    lit = (BEAM > 15) & matched_pad
    # alternate draws at the profile's frame rate. the strip expansion still steps on odd level ticks
    drawn = lit & (V.opt_flash | flicker(c['view'], frame).eq(1))
    # odd frames step BEAM ahead after draw, so even frames under reduced flashing hold the last odd strip state
    shown = BEAM - 2 * ((frame % 2).eq(0) & (BEAM < 40))
    strips = [
        put('x', PAD_X), put('y', PAD_Y + 32 * side), put('frame', 2),
        put('visible', 1 * (side * 4 < shown - 15)),
        when((shown - 16 - side * 4) < 2, [put('frame', 1)]),
    ]
    # both pads & the beam share two colours. the upper pad loads into a later slot than the lower one, so once drawn
    # its loc_455CC reset wins every tick
    restored = get('parent').eq(lower) & on_screen(c, 24, 16, upper)
    closing = [
        put('visible', 1 * side.eq(0)),
        when(side.eq(0), [put('x', PAD_X), *_base_y(c), put('frame', 9)]),
    ]
    expanded = [
        put('visible', 1 * (side < 2)),
        when(side < 2, [
            step.set(floor((BEAM - EXPAND) / 4)),
            put('x', PAD_X + width * (2 * side - 1)),
            *_base_y(c, [when(step < lift_limit, [put('y', get('y') + lift)])]),
            put('frame', _expand_frame(expand, side, step)),
        ]),
    ]
    draw = [
        put('visible', 0),
        when(drawn, [
            when(BEAM < EXPAND, strips, else_=[
                when(PHASE.eq(HALL) & BEAM.eq(EXPAND), closing, else_=expanded),
            ]),
            # each pad sets its palette before its beam rows run
            when(get('visible').eq(1), [
                when(restored, [put('frame', get('frame') + get('frame', upper) - 10)],
                     else_=[put('frame', get('frame') + get('frame', get('parent')) - 10)]),
            ]),
        ]),
    ]
    return [
        c['onKind']('teleporter', _pad_cycle(c, active_pad)),
        # sub_1ab1a redraws the last frame during death without advancing the beam or its flicker
        c['onKind']('beam', [when(_living(), draw)]),
    ]
