# zones/icecap/world/opening_visuals.py
# stamp the loose board, rider and teleporter using the prepared opening frames

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, block, call, costume, costume_frame, floor, join, list_, receive, stamp, when
from engine.player.characters import CHAR, characters_live
from engine.presentation.stage import ART_SIZE, point_in_direction
from engine.world.terrain import active, sprite
from zones.icecap.events.intro import (
    BOARD_RIDE, BOARD_WAIT, BOARD_X, PORTAL_BEAM_TICKS, PORTAL_ENTRY, PORTAL_X, PORTAL_Y,
)

BOARD = 'icz-entry-board'
RIDER = 'icz-entry-rider'
BEAM = 'icz-entry-beam'
PORTAL = 'icz-entry-portal'
TARGET = 'IceCap Opening Props'
BOARD_FRAMES = [f'{BOARD}-{i}' for i in range(1, 9)]
RIDER_FRAMES = [f'{RIDER}-{i}' for i in range(1, 13)]
BEAM_FRAMES = [f'{BEAM}-{i}' for i in range(3, 10)]
OPENING_ROLES = {BOARD, PORTAL, *BOARD_FRAMES, *RIDER_FRAMES, *BEAM_FRAMES}
# byte_394F2 selects an animation by surface angle; zero uses the airborne animation
GROUND_FRAMES = read_table('zones/icecap/assets/tables/world-opening_visuals.json', 'GROUND_FRAMES', list, 16)


def _art(polish):
    return [entry for entry in polish.get('icecapIntro', []) if entry['name'] in OPENING_ROLES]


def _stamp(c, pose, x, y, angle=90):
    return [pose, c['place'](x - V.camera_x, y - V.camera_y), point_in_direction(angle), stamp()]


def _loose_board(c, roles):
    age, phase = V.icz_entry_age, V.icz_entry_phase
    spin = age * phase.eq(BOARD_WAIT) + V.icz_entry_board_frame * V.icz_entry_board_crash
    if set(BOARD_FRAMES) <= roles:
        idle = costume(BOARD_FRAMES[-1])
        tumble = costume_frame(BOARD_FRAMES, floor(spin / 2) % 8)
        angle = 90
    elif BOARD in roles:
        idle, tumble = costume(BOARD), costume(BOARD)
        angle = 90 + spin * 13
    else:
        return []
    y = V.icz_entry_board_y
    return [
        when(phase.eq(BOARD_WAIT), [
            when(V.icz_entry_board_launched, [_stamp(c, tumble, V.player_x, y, angle)],
                 else_=[_stamp(c, idle, BOARD_X, y)]),
        ]),
        when(V.icz_entry_board_crash, [
            _stamp(c, tumble, V.icz_entry_board_x, y, angle),
        ]),
    ]


def _rider_costume():
    native_angle = block('operator_round', {'NUM': V.surface_angle * (-256 / 360)})
    ground_frame = L.icz_rider_ground_frame[floor((native_angle + 5) % 256 / 16) + 1]
    airborne_frame = floor(V.icz_entry_age / 8) % 3 + 6
    return when(V.icz_entry_ramp > 0, costume_frame(RIDER_FRAMES, V.icz_entry_board_frame, lo=1), else_=[
        when(V.grounded & (ground_frame > 0), [costume(join(RIDER + '-', ground_frame))],
             else_=costume_frame(RIDER_FRAMES[5:8], airborne_frame, lo=6)),
    ])


def _rider(c, roles):
    riding = V.icz_entry_phase.eq(BOARD_RIDE)
    if set(RIDER_FRAMES) <= roles:
        return when(riding, _stamp(c, _rider_costume(), V.player_x, V.player_y))
    if BOARD in roles:
        return when(riding, _stamp(c, costume(BOARD), V.player_x, V.player_y - V.collision_radius,
                                   90 - V.surface_angle * V.grounded))
    return []


def _beam_stamp(c, pose, x):
    y = PORTAL_Y + 128
    return when(V.camera_y + 8 > y, _stamp(c, pose, x, V.camera_y + 8), else_=_stamp(c, pose, x, y))


def _beam_side(c, phase, side):
    spread = 6 + phase * (phase < 18) + 18 * ~(phase < 18)
    sides = read_table('zones/icecap/assets/tables/world-opening_visuals.json', 'BEAM_SIDES', tuple, 2)
    frame_low, frame_mid, frame_high, mid, high = sides[side > 0]
    pose = when(phase > high - 1, [costume(f'{BEAM}-{frame_high}')], else_=[
        when(phase > mid - 1, [costume(f'{BEAM}-{frame_mid}')], else_=[costume(f'{BEAM}-{frame_low}')]),
    ])
    x = PORTAL_X + side * spread
    return _beam_stamp(c, pose, x)


def _portal(c, roles):
    age = V.icz_entry_age
    phase = 24 - floor(age / 2)
    has_beam = set(BEAM_FRAMES) <= roles
    beam = when(V.icz_entry_phase.eq(PORTAL_ENTRY) & (age < PORTAL_BEAM_TICKS) & (age % 2).eq(1), [
        when(phase.eq(0), _beam_stamp(c, costume(f'{BEAM}-9'), PORTAL_X), else_=[
            _beam_side(c, phase, -1), _beam_side(c, phase, 1),
        ]),
    ]) if has_beam else []
    base = _stamp(c, costume(PORTAL), PORTAL_X, PORTAL_Y) if PORTAL in roles else []
    return when(V.icz_entry_portal_active, [base, beam])


def opening_targets(c):
    roles = {entry['name'] for entry in _art(c['polish'])}
    if not c['has'](1) or not roles:
        return []
    draws = [_loose_board(c, roles), _rider(c, roles), _portal(c, roles)]
    render = receive('icz_opening_props_render', 'zone_front_render', [when(active() & V.s3k_dead.eq(0), [
        for_act(c['acts'], 1, draws),
    ])])
    locals_ = [list_('icz_rider_ground_frame', GROUND_FRAMES)] if set(RIDER_FRAMES) <= roles else []
    return [sprite('icz_opening_props', TARGET, locals_, [render], [],
                   {'size': ART_SIZE, 'rotationStyle': 'all around'})]


def opening_media(c):
    entries = _art(c['polish'])
    if not c['has'](1) or not entries:
        return []
    return [{'targetName': TARGET, 'entries': entries, 'bitmapResolution': 2}]


def _script_blocks(presentation, target_id, script_id):
    target = next(target for target in presentation['targets'] if target['id'] == target_id)
    script = next(script for script in target['scripts'] if script['id'] == script_id)
    return script['file']['root']['body']['blocks']


def opening_player_stamps(presentation, polish, acts, view):
    if 1 not in acts:
        return
    if set(RIDER_FRAMES) <= {entry['name'] for entry in _art(polish)}:
        sonic = _script_blocks(presentation, 'sonic_render', 'sonic_render_tick')
        riding = V.s3k_act.eq(1) & V.icz_entry_phase.eq(BOARD_RIDE)
        sonic[:] = [when(~riding, sonic)]
    if characters_live(view):
        characters = _script_blocks(presentation, 'characters_render', 'characters_player')
        portal = active() & V.s3k_act.eq(1) & V.icz_entry_phase.eq(PORTAL_ENTRY) & V.s3k_char.eq(CHAR['knuckles'])
        characters[:] = [when(portal, [call('characters_draw_knuckles')], else_=characters)]
