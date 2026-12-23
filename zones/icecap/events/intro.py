# zones/icecap/events/intro.py
# run the scripted mountain starts and the avalanche's temporary solid surface

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, sin, when
from engine.player.characters import MODE, characters_live
from engine.game import GameFragments
from engine.player.physics import abs_
from engine.player.sidekick_ai import ROUTINE
from zones.icecap.world.opening_ramps import ramp_declarations, ramp_lengths, ramp_tick, start_ramp

BOARD_WAIT, BOARD_RIDE, SNOW_BANK, TAILS_ENTRY, PORTAL_ENTRY, CRASH = range(1, 7)
(BOARD_X, BOARD_Y), (TAILS_X, TAILS_Y), (PORTAL_X, PORTAL_Y), (SNOW_X, SNOW_Y) = \
    read_table('zones/icecap/assets/tables/events-intro.json', 'ENTRY_POINTS', tuple, 4)
(TAILS_ACT2_X, TAILS_ACT2_Y), (KNUCKLES_ACT2_X, KNUCKLES_ACT2_Y) = \
    read_table('zones/icecap/assets/tables/events-intro.json', 'ACT2_STARTS', tuple, 2)
ENTRY_HOLD = 29
PORTAL_REVEAL_TICKS = 64
PORTAL_BEAM_TICKS = 50
PORTAL_EXIT_LEFT = 0x3780
SNOW_TRAVEL = 0x12E
SNOW_HALF_WIDTH = 148
NATIVE_HALF_WIDTH = 160
NATIVE_HALF_HEIGHT = 112
SNOW_START_LEFT = 0x3700
SNOW_START_TOP = 0x68C
SNOW_EXIT_LEFT = 0x3940
IMPACT_TICKS = 20
# the ride's slope pull & friction in 256ths of a pixel, & the running values physics_ground_input uses instead
BOARD_SLOPE, BOARD_FRICTION = 0x20, 0xC
ENGINE_SLOPE, ENGINE_FRICTION = 0.32, 0.16

# the height above the pile origin at every two pixels across its top
SNOW_SLOPE = read_table('zones/icecap/assets/tables/events-intro.json', 'SNOW_SLOPE', tuple, 148)

ENTRY_STATE = {
    f'icz_entry_{name}': 0
    for name in (
        'phase', 'age', 'impact', 'board_crash', 'break_ice', 'respawns', 'locked',
        'jump_was_held', 'snow_x', 'snow_y', 'snow_active', 'snow_offset', 'snow_speed', 'snow_top', 'snow_standing',
        'portal_active', 'portal_standing', 'board_launched', 'board_x', 'board_y', 'board_vy', 'board_frame',
        'ramp', 'ramps_done', 'ramp_step', 'ramp_ground_speed', 'ramp_vx', 'ramp_vy',
    )
}


def _phase(mode):
    return [V.icz_entry_phase.set(mode), V.icz_entry_age.set(0)]


def _lock_controls():
    return [V.icz_entry_locked.set(1), V.s3k_ctrl_locked.set(1)]


def _unlock_controls():
    return when(V.icz_entry_locked, [V.icz_entry_locked.set(0), V.s3k_ctrl_locked.set(0)])


def _park_partner():
    return when(V.s3k_character.eq(MODE['sonic_tails']) & (V.s3k_sidekick > 0), [
        V.s3k_sidekick.set(3), V.s3k_cpu_routine.set(10),
        V.s3k_p2_player_x.set(0x7F00), V.s3k_p2_player_y.set(0),
    ])


def _release_partner(c):
    if not characters_live(c['view']):
        return []
    return when(V.s3k_sidekick.eq(3) & V.s3k_cpu_routine.eq(10), [
        V.s3k_sidekick.set(2), V.s3k_cpu_routine.set(ROUTINE['respawn']),
    ])


def stop_opening():
    return [
        when(V.icz_entry_phase.eq(PORTAL_ENTRY) | V.icz_entry_phase.eq(TAILS_ENTRY)
             | V.icz_entry_phase.eq(BOARD_WAIT) | (V.icz_entry_ramp > 0), [V.s3k_player_hold.set(0)]),
        V.icz_entry_ramp.set(0), V.icz_entry_board_crash.set(0),
        _unlock_controls(), *_phase(0), V.icz_entry_impact.set(0),
        V.icz_entry_snow_active.set(0), V.icz_entry_snow_standing.set(0),
        V.icz_entry_portal_active.set(0), V.icz_entry_portal_standing.set(0),
    ]


def act2_checkpoint(c):
    if not characters_live(c['view']):
        return []
    mode = V.s3k_character
    return [
        when(mode.eq(MODE['tails']), [V.checkpoint_x.set(TAILS_ACT2_X), V.checkpoint_y.set(TAILS_ACT2_Y)]),
        when(mode.eq(MODE['knuckles']), [V.checkpoint_x.set(KNUCKLES_ACT2_X), V.checkpoint_y.set(KNUCKLES_ACT2_Y)]),
    ]


def _held_start(phase):
    return [V.s3k_player_hold.set(1), *_lock_controls(), *_phase(phase)]


def _start(c):
    if not c['has'](1):
        return act2_checkpoint(c)
    reset = [V[name].set(value) for name, value in ENTRY_STATE.items()]
    opening = _held_start(BOARD_WAIT)
    if characters_live(c['view']):
        mode = V.s3k_character
        opening = [when(mode.eq(MODE['knuckles']), [
            V.checkpoint_x.set(PORTAL_X), V.checkpoint_y.set(PORTAL_Y + 18),
            V.icz_entry_portal_active.set(1), *_held_start(PORTAL_ENTRY),
        ], else_=[when(mode.eq(MODE['tails']), [
            V.checkpoint_x.set(TAILS_X), V.checkpoint_y.set(TAILS_Y), *_held_start(TAILS_ENTRY),
        ], else_=opening)])]
    return [*reset, for_act(c['acts'], 1, opening, act2_checkpoint(c))]


def _launch(vx, vy):
    return [
        V.vx.set(vx), V.vy.set(vy), V.ground_speed.set(vx),
        V.grounded.set(0), V.rolling.set(1), V.facing.set(1), V.s3k_jumping.set(0),
    ]


def _initial_launch(vy):
    return when(V.icz_entry_age.eq(ENTRY_HOLD), [
        V.s3k_player_hold.set(0), *_launch(8, vy),
    ])


def _board_pickup(c):
    board_y, board_vy = V.icz_entry_board_y, V.icz_entry_board_vy
    return [
        when(V.icz_entry_age.eq(1), [board_y.set(BOARD_Y), _park_partner() if characters_live(c['view']) else []]),
        _initial_launch(-2.5),
        when(V.icz_entry_board_launched, [
            board_y.change(board_vy), board_vy.change(-0.15625),
            when(V.player_x > 387, [*_phase(BOARD_RIDE), V.rolling.set(0)]),
        ], else_=[when(V.player_x > BOARD_X - 1, [
            V.icz_entry_board_launched.set(1), board_vy.set(6), *_launch(4, 8),
        ])]),
    ]


def _crash(c, board, sounds):
    return [
        V.icz_entry_board_crash.set(board), V.icz_entry_board_frame.set(0), V.icz_entry_impact.set(IMPACT_TICKS),
        V.icz_entry_board_x.set(V.player_x),
        V.icz_entry_board_y.set(V.player_y - 20), V.icz_entry_board_vy.set(4),
        *_launch(-2, 4), V.rolling.set(0), *_phase(CRASH),
        sounds['crash'], _release_partner(c),
    ]


# loc_39578's floor on the ground speed. loc_39554's extra drag needs board frame 8, which no slope before the crash
# shows on the ground (byte_394F2), so it is left out
def _board_minimum_speed():
    return when(V.ground_speed < 16, [V.ground_speed.set(16)])


# Player_SlopeResist & loc_11306 in the original's whole 256ths. physics_ground_input takes its own friction & slope
# before it moves him next tick, so this returns those with the board's pull in their place
def _board_pull():
    uphill = sin(V.surface_angle)
    board = (floor(uphill * -BOARD_SLOPE) - BOARD_FRICTION) / 256
    return V.ground_speed.change(ENGINE_FRICTION + uphill * ENGINE_SLOPE + board)


def _board_ride(c, sounds):
    lengths = ramp_lengths()
    jump = V.s3k_ctrl_jump.eq(1) & ~V.icz_entry_jump_was_held
    return [when(V.icz_entry_ramp > 0, ramp_tick(lengths), else_=[
        when((V.player_x > 0x3880 - 1) & (abs_(V.vx) < 0.1), _crash(c, 1, sounds), else_=[
            when(V.grounded, [
                _board_minimum_speed(),
                when(jump, [call('physics_jump')]),
                start_ramp(lengths[0]),
                when((V.stage_ticks % 16).eq(0), [broadcast('sfx_ground_slide')]),
            ], else_=[
                when(V.vx > 16, [V.vx.set(16)]),
                when(V.vy > 2, [V.vy.set(2)]),
            ]),
        ]),
    ]), when(V.grounded & V.icz_entry_ramp.eq(0), [_board_pull()])]


def _tails_entry(c, sounds):
    return [
        _initial_launch(-4.5),
        when(~V.s3k_player_hold & (V.player_x > 0x38F0 - 1), _crash(c, 0, sounds)),
    ]


def _loose_board_motion(c):
    x, y = V.icz_entry_board_x, V.icz_entry_board_y
    offscreen = (abs_(x - V.camera_x) > c['view']['halfWidth'] + 32) | (
        abs_(y - V.camera_y) > c['view']['height'] / 2 + 32)
    return when(V.icz_entry_board_crash, [
        when(offscreen, [V.icz_entry_board_crash.set(0)], else_=[
            x.change(-2), y.change(V.icz_entry_board_vy), V.icz_entry_board_vy.change(-0.15625),
            V.icz_entry_board_frame.change(1),
        ]),
    ])


def _crash_tick():
    return [
        when((V.camera_native_x - NATIVE_HALF_WIDTH > SNOW_START_LEFT - 1)
             & (0 - V.camera_native_y - NATIVE_HALF_HEIGHT > SNOW_START_TOP - 1), [
            V.icz_entry_snow_offset.set(0), V.icz_entry_snow_speed.set(0),
            V.icz_entry_snow_active.set(1), *_phase(SNOW_BANK),
            V.icz_entry_snow_x.set(V.player_x + 22), V.icz_entry_snow_y.set(V.player_y - 7),
        ]),
    ]


def _stand_on(top):
    return [
        V.player_y.set(top), V.grounded.set(1), V.vy.set(0), V.surface_angle.set(0),
    ]


def _top_contact(top, standing):
    return (standing & V.grounded) | ((V.vy < 0.01) & (V.player_y < top + 0.01) & (V.previous_y > top - 16))


def _snow_solid():
    top, standing = V.icz_entry_snow_top, V.icz_entry_snow_standing
    sample = floor((V.player_x - SNOW_X + SNOW_HALF_WIDTH) / 2) + 1
    return when(abs_(V.player_x - SNOW_X) < SNOW_HALF_WIDTH, [
        top.set(SNOW_Y + floor(V.icz_entry_snow_offset) + L.icz_snow_slope[sample] + V.collision_radius),
        when(_top_contact(top, standing), [*_stand_on(top), standing.set(1)], else_=[standing.set(0)]),
    ], else_=[standing.set(0)])


def _snow_release():
    jump = V.s3k_ctrl_jump.eq(1) & ~V.icz_entry_jump_was_held
    return when(V.icz_entry_snow_offset.eq(-SNOW_TRAVEL) & V.grounded & jump, [
        V.icz_entry_break_ice.set(1), V.icz_entry_snow_standing.set(0),
        V.grounded.set(0), V.rolling.set(1), V.vy.set(6), V.s3k_jumping.set(1),
        V.jump_buffer.set(0), V.player_pose.set('jump'),
        _unlock_controls(), *_phase(0), broadcast('sfx_jump'),
    ])


def _snow_bank(sounds):
    offset, speed = V.icz_entry_snow_offset, V.icz_entry_snow_speed
    return [
        when(offset > -SNOW_TRAVEL, [
            speed.change(0x2400 / 65536), offset.change(0 - speed),
            when(floor(offset) < 1 - SNOW_TRAVEL, [offset.set(-SNOW_TRAVEL), V.icz_entry_impact.set(4)]),
            when((V.stage_ticks % 16).eq(0), [sounds['rumble']]),
        ]),
    ]


def _portal_entry():
    age = V.icz_entry_age
    swing_ticks = age - 1
    lift = swing_ticks * (2 - age / 64)
    return [
        V.player_y.set(PORTAL_Y + 18 - floor(0 - lift)),
        V.previous_y.set(V.player_y), V.facing.set(1), V.rolling.set(1), V.grounded.set(0),
        when(age.eq(PORTAL_REVEAL_TICKS), [
            V.s3k_player_hold.set(0), V.rolling.set(0), _unlock_controls(), *_phase(0),
        ]),
    ]


def _portal_solid():
    standing = V.icz_entry_portal_standing
    top = PORTAL_Y + 1 + V.collision_radius
    return when(V.icz_entry_portal_active, [
        when(V.camera_native_x - NATIVE_HALF_WIDTH > PORTAL_EXIT_LEFT - 1, [
            V.icz_entry_portal_active.set(0), standing.set(0),
        ], else_=[when(V.icz_entry_phase.eq(0) & (abs_(V.player_x - PORTAL_X) < 35), [
            when(_top_contact(top, standing), [*_stand_on(top), standing.set(1)], else_=[standing.set(0)]),
        ], else_=[standing.set(0)])]),
    ])


def _entry_tick(c, sounds):
    phase = V.icz_entry_phase
    phases = [
        (SNOW_BANK, _snow_bank(sounds)), (CRASH, _crash_tick()), (PORTAL_ENTRY, _portal_entry()),
        (BOARD_RIDE, _board_ride(c, sounds)), (TAILS_ENTRY, _tails_entry(c, sounds)), (BOARD_WAIT, _board_pickup(c)),
    ]
    return [
        when(~V.icz_entry_respawns.eq(V.s3k_respawns), [
            V.icz_entry_respawns.set(V.s3k_respawns), *stop_opening(), _release_partner(c),
        ]),
        when(V.icz_entry_impact > 0, [V.icz_entry_impact.change(-1)]),
        when(V.s3k_dead | V.hurt_active | V.in_water | (V.player_x > 0x3A00), [
            *stop_opening(), _release_partner(c),
        ], else_=[
            _loose_board_motion(c),
            when(phase > 0, [
                V.icz_entry_age.change(1), [when(phase.eq(value), body) for value, body in phases],
            ]),
            _portal_solid(),
            when(V.icz_entry_snow_active, [
                when(V.camera_native_x - NATIVE_HALF_WIDTH > SNOW_EXIT_LEFT - 1,
                     [V.icz_entry_snow_active.set(0), V.icz_entry_snow_standing.set(0)],
                     else_=[_snow_solid(), when(phase.eq(SNOW_BANK), [_snow_release()])]),
            ]),
            V.icz_entry_jump_was_held.set(V.s3k_ctrl_jump.eq(1)),
        ]),
    ]


def _view_shake(c):
    if not c['has'](1):
        return []
    phase, impact, offset = V.icz_entry_phase, V.icz_entry_impact, V.icz_entry_snow_offset
    shake = (4 - (V.stage_ticks % 2) * 8) * (impact > 0)
    vertical = (4 - (V.stage_ticks % 2) * 8) * (offset > -SNOW_TRAVEL)
    return [when(V.opt_shake & V.s3k_dead.eq(0), [
        when(phase.eq(CRASH), [V.camera_x.change(shake)]),
        when(phase.eq(SNOW_BANK), [
            V.s3k_shake_y.change(vertical + shake), V.camera_y.change(vertical + shake),
        ]),
    ])]


intro_game: GameFragments = {
    'stageState': lambda c: ENTRY_STATE if c['has'](1) else {},
    'stageStart': _start,
    'capture': lambda c: [when(~V.s3k_player_hold & V.icz_entry_locked, [
        *stop_opening(), _release_partner(c),
    ])] if c['has'](1) else [],
    'playTail': lambda c: [for_act(c['acts'], 1, [call('icz_entry_tick')])] if c['has'](1) else [],
    'viewShake': _view_shake,
}


def opening_procedures(c, received):
    if not c['has'](1):
        return []
    sounds = {
        'crash': broadcast('sfx_crash' if 'sfx_crash' in received else 'sfx_ground_slide'),
        'rumble': broadcast('sfx_rumble_2' if 'sfx_rumble_2' in received else 'sfx_collapse'),
    }
    return [procedure('icz_entry_tick', _entry_tick(c, sounds), label='update the mountain opening',
                      comment='The board follows terrain between the two prepared ramp paths. While it is on the '
                              'ground, it swaps the friction and slope pull of the next running step for its own. '
                              'The avalanche stays solid until the camera clears the outdoor section.')]


def opening_declarations():
    return [list_('icz_snow_slope', list(SNOW_SLOPE)), *ramp_declarations()]
