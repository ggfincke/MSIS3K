# zones/mushroom-hill/events/story.py
# run mushroom hill's lock-on opening for all four modes, both knuckles switch scenes and checkpoints 1 and 7

from engine.core.acts import for_act
from engine.core.animate import cx, cy
from engine.core.blocks import L, V, add, broadcast, call, clamp, cos, declare, floor, list_, procedure, repeat, sin, when
from engine.core.tables import read_table
from engine.game import bound_left, bound_right, level_bound
from engine.objects.cutscene_knuckles import CUTSCENE_KNUCKLES, MUSIC_FADE
from engine.objects.rows import abs_, all_, any_, get, put
from engine.objects.runtime import hold_pose, settle_on_floor
from engine.objects.terrain import FLOOR, object_tile_point
from engine.player import assist
from engine.player.characters import CHAR, MODE, P1, P2, characters_live, source_radius
from engine.player.physics import carried_tick, clear_actions
from engine.player.sidekick_ai import ROUTINE
from engine.player.tails import ANIM as TAILS_ANIM
from engine.player.tails_carry import grab_box, hang, jump_off, probe_at

# object kinds owned by this module
SK_INTRO = 'mhz-sk-intro'
A1_CTRL = 'mhz-a1-cutscene'
BUTTON = 'mhz-cutscene-button'
DOOR = 'mhz-knux-door'
KNUX_A1 = 'mhz-knux-a1'
KNUX_PEER = 'mhz-knux-peer'
KNUX_A2 = 'mhz-knux-a2'
SWITCH_A2 = 'mhz-knux-switch'
LEAF = 'mhz-knux-leaves'
INTRO_TAILS = 'mhz-intro-tails'

STORY_KINDS = (SK_INTRO, A1_CTRL, BUTTON, DOOR, KNUX_A1, KNUX_PEER, KNUX_A2, SWITCH_A2, LEAF, INTRO_TAILS)
ACT_KINDS = {(1, 130): SK_INTRO, (2, 130): KNUX_A2}
NOT_PORTED = {}
EFFECTS = {'sfx_leaf_blower': 'leaf-blower', 'sfx_mhz_flying': 'mhz-flying', 'sfx_mhz_tails_jump': 'mhz-tails-jump'}
ACT_EFFECTS = {1: ['sfx_mhz_flying', 'sfx_mhz_tails_jump'], 2: ['sfx_leaf_blower']}
MUSIC_INTROS = {'knuckles': 'knuckles-intro'}
MUSIC_TRACKS = ('knuckles-intro', 'knuckles')
PHYSICS_SHARED = ['mhz_a1_crouch', 'mhz_intro_age', 'mhz_tails_alone_glide', 'mhz_opening_arm']

# opening & checkpoint coordinates (Levels/MHZ/Start Location, loc_62D70, loc_633D6)
START_X, START_Y = 0xD8, -0x500
KNUX_START_X, KNUX_START_Y = 0x80, -0x680
OPENING_MIN_X = cx(0xC0)
CP1_X, CP1_Y = 0x190, -0x56C
CP7_X, CP7_Y = 0x52A, -0x5AC

# Tails_CPU_Control opening physics (loc_13FC2, loc_13FFA, loc_1408A, loc_1425C)
FLIGHT_TIMER, FLY_IN_VX = 240, 1
GLIDE_FALL, AIR_ACCEL, GRAVITY = 8 / 256, 0x18 / 256, 0x38 / 256
LIGHT_GRAVITY = 0x20 / 256

# Act 1 switch cutscene constants (Obj_MHZ1CutsceneKnuckles, Obj_MHZ1CutsceneButton, CutsceneKnux_MHZ1)
A1_TRIGGER_X, A1_P2_STOP_X = 0x389, 0x371
A1_CAM_TARGET_Y = cy(0x5B0)
A1_BTN_X, A1_BTN_Y = 0x3FA, -0x67C
A1_DOOR_X, A1_DOOR_OPEN_Y, A1_DOOR_CLOSED_Y = 0x390, -0x620, -0x660
A1_KNUX_X, A1_KNUX_Y = 0x2B0, -0x66C
A1_PEER_X, A1_PEER_Y = 0x374, -0x66C
A1_JUMP_X = A1_BTN_X - 0x28

# Act 1 button & actor states
BTN_INIT, BTN_WAIT_CAM, BTN_WATCH, BTN_PRESSED, BTN_ACTIVE, BTN_WAIT_END, BTN_HELD = range(7)
K1_IDLE, K1_WAIT, K1_WALK_IN, K1_WAIT_PEER, K1_WALK_BTN, K1_JUMP1, K1_JUMP2, K1_EXIT = range(8)

# Act 2 switch cutscene constants (CutsceneKnux_MHZ2, word_630D0, loc_6338E)
A2_TOP, A2_BOTTOM, A2_LEFT, A2_RIGHT, A2_LOCK = read_table(
    'zones/mushroom-hill/assets/tables/events-story.json', 'switchArena', tuple, 5)
A2_ARM_X0, A2_ARM_X1 = cx(A2_LEFT), cx(A2_RIGHT)
A2_ARM_Y_TOP, A2_ARM_Y_BOT = cy(A2_TOP), cy(A2_BOTTOM)
A2_LOCK_X = cx(A2_LOCK)
A2_LAUNCH_VY = 0x1000 / 256
# keep the slow first leaves alive when the blower reaches one spawn per tick
LEAF_SLOTS = 48
K2_IDLE, K2_RATCHET, K2_WAIT_LAND, K2_PRESS, K2_LAUNCH, K2_DONE = range(6)

# music fade delays (Obj_Song_Fade_Transition & Obj_Song_Fade_ToLevelMusic)
MUSIC_FADE_IN, MUSIC_FADE_OUT = 91, 121
RUN_FRAMES = CUTSCENE_KNUCKLES['animations']['byte_6669F']['frames']

STAGE_STATE = {
    'mhz_music_wait': 0, 'mhz_music_next': '',
    'mhz_intro_mode': 0, 'mhz_intro_state': 0, 'mhz_intro_carry': 0, 'mhz_intro_age': 0,
    'mhz_intro_angle': 0, 'mhz_intro_speed': 0, 'mhz_floor_angle': 0,
    'mhz_jump_x': 0, 'mhz_jump_y': 0, 'mhz_jump_vx': 0,
    'mhz_intro_floor': 0, 'mhz_intro_cooldown': 0, 'mhz_intro_release': 0,
    'mhz_intro_flap': 0, 'mhz_intro_grounded': 0, 'mhz_intro_hop_start': 0,
    'mhz_intro_idle': 0, 'mhz_intro_anim_frame': 0, 'mhz_intro_anim_timer': 0,
    'mhz_intro_x': 0, 'mhz_intro_y': 0, 'mhz_intro_vx': 0, 'mhz_intro_vy': 0,
    'mhz_opening_arm': 0, 'mhz_tails_alone_glide': 0, 'mhz_tails_alone_fall': 0,
    'mhz_a1_phase': 0, 'mhz_a1_timer': 0, 'mhz_a1_crouch': 0, 'mhz_a1_p2_held': 0,
    'mhz_a1_cam_lock': 0, 'mhz_a1_cam_x': 0, 'mhz_a1_cam_y': 0,
    'mhz_a1_door_flag': 0, 'mhz_a1_door_signal': 0, 'mhz_a1_door_busy': 0,
    'mhz_a2_knux_seen': 0, 'mhz_a2_p2_seen': 0, 'mhz_a2_cam_lock': 0, 'mhz_a2_lock_x': 0,
    'mhz_a2_p1_hold': 0, 'mhz_a2_p1_vy': 0, 'mhz_a2_p2_hold': 0, 'mhz_a2_rise': 0,
    'mhz_a2_leaf_timer': 0, 'mhz_a2_leaf_interval': 16, 'mhz_a2_wind_speed': 1,
    'mhz_a2_prev_step': 0, 'mhz_a2_leaf_slot': 0,
}


def pool_rows(c):
    if c['has'](1) and not characters_live(c['view']):
        return [{'kind': INTRO_TAILS, 'x': START_X, 'y': START_Y, 'origin_x': START_X, 'origin_y': START_Y,
                 'active': 0, 'visible': 0, 'frame': 0, 'flip': 1, 'flip_y': 1, 'width': 16, 'top': 16, 'source': -2}]
    return []


def draw_pass(c):
    row = V.obj_row
    peer_front = c['rowIs'](KNUX_PEER, index=row) & get('state', row).eq(2)
    knux_switch = c['rowIs'](SWITCH_A2, index=row) & get('frame', row).eq(2)
    return 2 * (c['rowIs'](LEAF, index=row) | peer_front | knux_switch)


def _find_row(c, kind):
    return next((n for n, row in enumerate(c['rows'], 1) if row['kind'] == kind), None)


def _init_row(row, placement, act, *, rows, assets):
    kind = row['kind']
    if kind == SK_INTRO:
        if (act, placement['label'], placement['subtype']) != (1, 'Obj_CutsceneKnuckles', 0x30):
            raise ValueError(f"Unexpected Act 1 CutsceneKnuckles placement: {placement}")
        # combined lock-on (SK_alone_flag == 0) deletes CutsceneKnux_SKIntro immediately
        row.update(active=0, visible=0, width=0x1C, top=0x18)
    elif kind == A1_CTRL:
        if (act, placement['label']) != (1, 'Obj_MHZ1CutsceneKnuckles'):
            raise ValueError(f"Unexpected MHZ1CutsceneKnuckles placement: {placement}")
        row.update(active=1, visible=0, width=0x10, top=0x10)
    elif kind == BUTTON:
        if (act, placement['label']) != (1, 'Obj_MHZ1CutsceneButton'):
            raise ValueError(f"Unexpected MHZ1CutsceneButton placement: {placement}")
        row.update(active=1, visible=1, width=16, top=4, frame=0, flip=1, flip_y=1)
        if not any('story_data' in other for other in rows):
            row['story_data'] = next(asset['storyData'] for asset in assets if 'storyData' in asset)
    elif kind == KNUX_A2:
        if (act, placement['label'], placement['subtype']) != (2, 'Obj_CutsceneKnuckles', 0x20):
            raise ValueError(f"Unexpected Act 2 CutsceneKnuckles placement: {placement}")
        row.update(active=1, visible=0, width=0x1C, top=0x18, frame=3, flip=1, flip_y=1)
        if not any('story_data' in other for other in rows):
            row['story_data'] = next(asset['storyData'] for asset in assets if 'storyData' in asset)


def _children(row, placement, act, *, rows):
    parent = len(rows)

    def add_child(kind, x, y, *, width, top, **fields):
        rows.append({**row, 'kind': kind, 'x': x, 'y': y, 'origin_x': x, 'origin_y': y, 'parent': parent,
                     'source': -1, 'subtype': 0, 'active': 0, 'visible': 0, 'frame': 0,
                     'flip': 1, 'flip_y': 1, 'width': width, 'top': top, 'state': 0, 'timer': 0, 'range': 0, **fields})

    if row['kind'] == BUTTON:
        add_child(DOOR, A1_DOOR_X, A1_DOOR_OPEN_Y, width=16, top=32, active=1, visible=1, frame=0)
        add_child(KNUX_A1, A1_KNUX_X, A1_KNUX_Y, width=0x1C, top=0x18, active=0, visible=0, frame=0x16)
        add_child(KNUX_PEER, A1_PEER_X, A1_PEER_Y, width=0x10, top=0x10, active=0, visible=0, frame=4)
    elif row['kind'] == KNUX_A2:
        add_child(SWITCH_A2, row['x'] - 8, row['y'], width=0x10, top=0x10, active=0, visible=0, frame=0)
        for _ in range(LEAF_SLOTS):
            add_child(LEAF, row['x'], row['y'], width=4, top=4, active=0, visible=0, frame=0)


# ---- shared music & state reset helpers ----

def _start_music(wait, track):
    return [*MUSIC_FADE(), V.mhz_music_wait.set(wait), V.mhz_music_next.set(track)]


def _clear_music():
    active_override = V.s3k_music_override.eq('knuckles') | (
        (V.mhz_music_wait > 0) & V.s3k_music_override.eq('fade'))
    return [when(active_override, [V.s3k_music_override.set('')]), V.mhz_music_wait.set(0), V.mhz_music_next.set('')]


def _music_tick():
    return when(V.mhz_music_wait > 0, [
        V.mhz_music_wait.change(-1),
        when(V.mhz_music_wait.eq(0), [V.s3k_music_override.set(V.mhz_music_next)]),
    ])


def _clear_story_scalars(c):
    chars = characters_live(c['view'])
    clear_holds = [
        when(V.mhz_intro_carry.eq(1) | (V.mhz_a2_p1_hold > 0), [V.obj_boss_controlled.set(0), V.obj_controlled.set(0)]),
        when(V.mhz_a2_p1_hold.eq(2), [V.s3k_player_priority.set(0)]),
        when(V.mhz_a1_crouch.eq(1) | (V.mhz_a1_phase > 2) | (V.mhz_a2_p1_hold > 0), [V.s3k_ctrl_locked.set(0)]),
    ]
    if chars:
        clear_holds.extend([
            when(V.mhz_a2_p2_hold.eq(2), [P2.s3k_player_priority.set(0)]),
            when(V.s3k_character.eq(MODE['sonic_tails']), [V.s3k_sidekick.set(1)], else_=[V.s3k_sidekick.set(0)]),
        ])
    resets = [V[name].set(value) for name, value in STAGE_STATE.items() if name not in ('mhz_music_wait', 'mhz_music_next')]
    return [*clear_holds, *_clear_music(), *resets]


def _save_checkpoint(number, x, y):
    return [when(V.obj_checkpoint_number < number, [
        V.obj_checkpoint_number.set(number), V.checkpoint_x.set(x), V.checkpoint_y.set(y),
        V.s3k_checkpoint_timer.set(V.s3k_timer_ticks), V.s3k_checkpoint_plane.set(0),
        V.obj_checkpoint_priority.set(0),
    ])]


def _admit_row(view, row_expr):
    near = all_(abs_(get('x', row_expr) - V.camera_x) < view['halfWidth'] + 64,
                abs_(get('y', row_expr) - V.camera_y) < view['height'] / 2 + 64)
    return when(all_(get('active', row_expr).eq(1), get('visible', row_expr).eq(1), near,
                     L.obj_slots.index_of(row_expr).eq(0)), [L.obj_slots.append(row_expr)])


# ---- lock-on opening (all 4 modes, fresh & password launches) ----

def _prepare_opening_reset(c):
    if not c['has'](1):
        return []
    fresh = V.s3k_act.eq(1) & V.obj_checkpoint_number.eq(0)
    if not characters_live(c['view']):
        return [when(fresh, [V.mhz_opening_arm.set(1)])]
    needs_tails = V.s3k_character.eq(MODE['sonic_tails']) | V.s3k_character.eq(MODE['sonic'])
    return [when(fresh, [
        V.mhz_opening_arm.set(1),
        when(needs_tails, [V.s3k_sidekick.set(3), V.s3k_cpu_routine.set(ROUTINE['init'])]),
    ])]


def _arm_opening(c):
    if not c['has'](1):
        return []
    chars = characters_live(c['view'])
    interp = c['view']['interpolated']
    fresh = V.s3k_act.eq(1) & V.obj_checkpoint_number.eq(0)
    # loc_13a10 places tails on the first tick. sonic still moves before the grab on the next one
    wait_for_grab = [
        V.mhz_intro_state.set(1), V.mhz_intro_carry.set(1), V.obj_boss_controlled.set(1),
        V.mhz_intro_x.set(START_X), V.mhz_intro_y.set(START_Y),
        V.mhz_intro_vx.set(FLY_IN_VX), V.mhz_intro_vy.set(0),
        *clear_actions(), V.vx.set(0), V.vy.set(0), V.facing.set(1),
        V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
        *([V.hfr_prev_player_x.set(V.player_x), V.hfr_prev_player_y.set(V.player_y)] if interp else []),
    ]
    if not chars:
        return [V.mhz_opening_arm.set(0), when(fresh, [V.mhz_intro_mode.set(3), *wait_for_grab])]
    p2_carry = [
        V.s3k_sidekick.set(3), V.s3k_cpu_routine.set(ROUTINE['init']),
        P2.s3k_char.set(CHAR['tails']), P2.s3k_char_state.set(1), P2.s3k_char_timer.set(FLIGHT_TIMER),
        P2.tails_flap.set(1),
        P2.player_x.set(START_X), P2.player_y.set(START_Y),
        P2.previous_x.set(START_X), P2.previous_y.set(START_Y),
        *([V.hfr_prev_s3k_p2_player_x.set(START_X), V.hfr_prev_s3k_p2_player_y.set(START_Y)] if interp else []),
    ]
    return [V.mhz_opening_arm.set(0), when(fresh, [
        # Knuckles drops into his lower route (loc_693E)
        when(V.s3k_character.eq(MODE['knuckles']), [
            V.grounded.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
            V.player_pose.set('fall'),
        ]),
        # Tails alone flies in with right pulses until landing (loc_68FC -> loc_1425C)
        when(V.s3k_character.eq(MODE['tails']), [
            V.mhz_tails_alone_glide.set(1), V.s3k_char_state.set(1), V.s3k_char_timer.set(FLIGHT_TIMER),
            V.tails_flap.set(1),
            V.grounded.set(0), V.vx.set(FLY_IN_VX), V.vy.set(0), V.ground_speed.set(0), V.facing.set(1),
        ]),
        # Sonic & Tails (mode 0) and Sonic alone w/ temporary Tails (mode 1) share Tails' carry flight (loc_13A8E)
        when(V.s3k_character.eq(MODE['sonic_tails']), [V.mhz_intro_mode.set(1), *wait_for_grab, *p2_carry]),
        when(V.s3k_character.eq(MODE['sonic']), [V.mhz_intro_mode.set(2), *wait_for_grab, *p2_carry]),
    ])]


def _opening_camera_reset(c):
    if not c['has'](1):
        return []
    min_x = max(c['half'], OPENING_MIN_X)
    fresh = V.s3k_act.eq(1) & V.obj_checkpoint_number.eq(0) & ~V.s3k_char.eq(CHAR['knuckles'])
    return [when(fresh, [
        V.s3k_cam_min_x.set(min_x),
        when(V.camera_x < min_x, [V.camera_x.set(min_x)]),
        when(V.camera_native_x < min_x, [V.camera_native_x.set(min_x)]),
    ])]


def _intro_bits(mask):
    return (V.mhz_intro_age + 1) % (mask + 1)


def _p2_anim(name, step=None):
    same = P2.tails_anim.eq(TAILS_ANIM[name])
    advance = [P2.tails_anim_ticks.change(1), *(step or [])]
    return when(same, advance, else_=[
        P2.tails_anim.set(TAILS_ANIM[name]), P2.tails_anim_ticks.set(0), P2.tails_anim_phase.set(0),
    ])


# animate_tails (loc_158fa): display current frame, then count down timer & advance on underflow
def _p2_walk():
    speed = abs_(V.mhz_intro_speed)
    return [
        when(P2.tails_anim.eq(TAILS_ANIM['walk']), [P2.tails_anim_ticks.change(1)], else_=[
            P2.tails_anim.set(TAILS_ANIM['walk']), P2.tails_anim_ticks.set(0),
            V.mhz_intro_anim_frame.set(0), V.mhz_intro_anim_timer.set(0),
        ]),
        P2.tails_anim_phase.set(V.mhz_intro_anim_frame),
        V.mhz_intro_anim_timer.change(-1),
        when(V.mhz_intro_anim_timer < 0, [
            V.mhz_intro_anim_timer.set(0),
            when(speed < 8, [V.mhz_intro_anim_timer.set(floor(8 - speed))]),
            V.mhz_intro_anim_frame.change(1),
        ]),
    ]


def _intro_sync_p2():
    # loc_14016 sets anim 0 while resetting a landed partner to uncurled free fall
    uncurled_air = (V.mhz_intro_state.eq(5) & P2.s3k_char_state.eq(0)) | (
        V.mhz_intro_state.eq(4) & V.mhz_intro_hop_start.eq(0))
    return [
        P2.previous_x.set(P2.player_x), P2.previous_y.set(P2.player_y),
        P2.player_x.set(V.mhz_intro_x), P2.player_y.set(V.mhz_intro_y),
        P2.vx.set(V.mhz_intro_vx), P2.vy.set(V.mhz_intro_vy),
        P2.facing.set(1), P2.grounded.set(V.mhz_intro_grounded), P2.ground_speed.set(V.mhz_intro_speed),
        P2.surface_angle.set(V.mhz_intro_angle * V.mhz_intro_grounded),
        when(V.mhz_intro_grounded, [
            P2.s3k_char_state.set(0),
            when(V.mhz_intro_idle.eq(1), [_p2_anim('idle')], else_=[_p2_walk()]),
        ], else_=[when(uncurled_air, [
            P2.s3k_char_state.set(0), _p2_walk(),
        ], else_=[when(V.mhz_intro_state.eq(4), [
            P2.s3k_char_state.set(0), _p2_anim('roll', [P2.tails_anim_phase.change(0.35)]),
        ], else_=[
            P2.s3k_char_state.set(1), _p2_anim('fly'),
        ])])]),
    ]


# sonic_checkfloor measures to the last empty pixel. take the left foot on ties
def _opening_feet(x, y, radius, side, reach=-1, *, angle_var=None):
    save = [when(V.s3k_sensor_found, [angle_var.set(V.s3k_sensor_angle)])] if angle_var is not None else []
    return [
        V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(reach),
        V.s3k_sensor_y.set(0 - floor(0 - y) - radius - 1),
        V.s3k_sensor_x.set(floor(x) + side), call('s3k_sensor'),
        V.mhz_intro_floor.set(V.s3k_sensor_distance), *save,
        V.s3k_sensor_x.set(floor(x) - side), call('s3k_sensor'),
        when(~(V.s3k_sensor_distance > V.mhz_intro_floor), [
            V.mhz_intro_floor.set(V.s3k_sensor_distance), *save,
        ]),
    ]


def _intro_floor_probe():
    rolled = add(0, V.mhz_intro_hop_start > 0)
    return [
        *_opening_feet(V.mhz_intro_x, V.mhz_intro_y, 15 - rolled, 9 - 2 * rolled, angle_var=V.mhz_intro_angle),
        when((V.mhz_intro_floor < 0) & ~(V.mhz_intro_vy > 0), [
            V.mhz_intro_y.change(0 - V.mhz_intro_floor + rolled), V.mhz_intro_vy.set(0),
            V.mhz_intro_grounded.set(1), V.mhz_intro_hop_start.set(0), V.mhz_intro_idle.set(0),
            V.mhz_intro_speed.set(V.mhz_intro_vx),
        ]),
    ]


def _intro_slope():
    angle = 0 - V.mhz_intro_angle
    vertical = floor(abs_(sin(angle)) * 256) * (1 - 2 * (angle < 0))
    return vertical, floor(cos(angle) * 256)


# tails_stand_path on the opening slope (state 2 pulses right every 32 frames; state 4 coasts to rest)
def _intro_run(*, pulse_right=True):
    speed = V.mhz_intro_speed
    vertical, horizontal = _intro_slope()
    # loc_14a16 checks ground_vel == 0 for idle before loc_14b30 applies friction
    coast = [
        V.mhz_intro_idle.set(add(0, speed.eq(0))),
        when(speed > 0, [
            speed.change(0 - AIR_ACCEL / 2), when(speed < 0, [speed.set(0)]),
        ], else_=[when(speed < 0, [
            speed.change(AIR_ACCEL / 2), when(speed > 0, [speed.set(0)]),
        ])]),
    ]
    accel = [
        when(_intro_bits(31).eq(0), [
            V.mhz_intro_idle.set(0),
            when(speed < 0, [
                speed.change(0.5), when(~(speed < 0), [speed.set(0.5)]),
            ], else_=[
                speed.change(AIR_ACCEL / 2), when(speed > 6, [speed.set(6)]),
            ]),
        ], else_=coast),
    ] if pulse_right else coast
    return [
        when(~speed.eq(0), [speed.change(floor(vertical / 8) / 256)]),
        *accel,
        V.mhz_intro_vx.set(floor(speed * horizontal) / 256),
        V.mhz_intro_vy.set(0 - floor(speed * vertical) / 256),
        V.mhz_intro_x.change(V.mhz_intro_vx), V.mhz_intro_y.change(V.mhz_intro_vy),
        *_opening_feet(V.mhz_intro_x, V.mhz_intro_y, 15, 9, 14, angle_var=V.mhz_intro_angle),
        when(V.mhz_intro_floor < 15, [V.mhz_intro_y.change(0 - V.mhz_intro_floor)]),
    ]


# tails_jump adds $680 along angle - $40 & curls y_radius $f -> $e
def _intro_jump(jump_sfx):
    vertical, horizontal = _intro_slope()
    return [
        V.mhz_intro_vx.change(floor(6.5 * vertical) / 256),
        V.mhz_intro_vy.change(0 - floor(-6.5 * horizontal) / 256),
        V.mhz_intro_y.change(-1),
        V.mhz_intro_grounded.set(0), V.mhz_intro_hop_start.set(1), V.mhz_intro_idle.set(0),
        broadcast(jump_sfx),
    ]


def _intro_air_drag():
    return when((V.mhz_intro_vy > 0) & ~(V.mhz_intro_vy > 4), [
        V.mhz_intro_vx.change(0 - floor(V.mhz_intro_vx * 256 / 32) / 256),
    ])


# sub_1459e & loc_14474 copy the position words, leaving both of sonic's fractions alone
def _hang_whole():
    x = floor(V.mhz_intro_x) + V.player_x % 1
    y = 0 - floor(0 - V.mhz_intro_y) - (0 - V.player_y) % 1
    return hang(x, y, V.mhz_intro_vx, V.mhz_intro_vy, 1)


def _grab_sonic():
    return [
        V.obj_boss_controlled.set(1), V.obj_controlled.set(1), V.mhz_intro_carry.set(1),
        V.ground_speed.set(0), V.grounded.set(0),
        V.surface_angle.set(0), V.spin_charge.set(0), V.jump_buffer.set(0), *_hang_whole(),
    ]


def _opening_floor(chars):
    return [
        *_opening_feet(V.player_x, V.player_y, source_radius(chars), 9 - 2 * V.rolling, angle_var=V.mhz_floor_angle),
        when(V.mhz_intro_floor < 0, [
            V.player_y.change(0 - V.mhz_intro_floor + 5 * V.rolling),
            V.surface_angle.set(V.mhz_floor_angle),
            V.grounded.set(1), V.vy.set(0), V.ground_speed.set(V.vx),
            V.rolling.set(0), V.s3k_jumping.set(0), V.player_pose.set('idle'),
            call('s3k_air_landing'),
            # animate_tails loads the next walk delay at landing speed, before the short fall resets it
            *([when(V.s3k_char.eq(CHAR['tails']) & ~V.tails_anim.eq(TAILS_ANIM['walk']), [
                V.tails_anim.set(TAILS_ANIM['walk']), V.tails_anim_ticks.set(0), V.tails_anim_phase.set(0),
                V.mhz_intro_anim_timer.set(floor(8 - abs_(V.ground_speed)) + 2),
            ])] if chars else []),
        ]),
    ]


def _carry_sonic(chars):
    # loc_14534 counts carry calls, including the second call on the jump tick in duo
    cooldown = V.mhz_intro_cooldown
    box = grab_box(floor(V.player_x), 0 - floor(0 - V.player_y),
                   floor(V.mhz_intro_x), 0 - floor(0 - V.mhz_intro_y))
    regrab = [
        when(cooldown > 0, [cooldown.change(-1)]),
        # once loc_14016 hands back to the cpu there's no opening left to service a new hold
        when(all_(V.mhz_intro_state.eq(2), cooldown.eq(0), *box, ~V.obj_controlled, ~V.obj_boss_controlled, ~V.hurt_active,
                  V.spin_charge.eq(0), V.s3k_dead.eq(0)), [
            *_grab_sonic(), *([broadcast('sfx_char_grab')] if chars else []),
        ]),
    ]
    # loc_14410 reads the held directions independently. right wins a tie, up & down also extend the delay
    jump = [
        V.facing.set(1), when(V.s3k_held_right, [V.input_axis.set(1)]),
        *jump_off(), V.s3k_jumping.set(1), V.mhz_intro_release.set(1),
        V.obj_controlled.set(0), V.mhz_intro_carry.set(0), cooldown.set(0x12),
        when(any_(V.s3k_held_left, V.s3k_held_right, V.s3k_held_up, V.s3k_held_down), [cooldown.set(0x3C)]),
    ]
    release = [V.obj_boss_controlled.set(0), V.mhz_intro_carry.set(0), cooldown.set(0x3C)]
    return [when(V.mhz_intro_carry.eq(1), [
        when(~V.obj_boss_controlled | V.hurt_active, release, else_=[
            when(V.grounded, [
                # loc_1445a lets go on the call after contact, before reading the jump press
                V.mhz_intro_release.set(2), V.obj_controlled.set(0), V.vy.set(1), *release,
            ], else_=[when(V.edge_z, jump, else_=[*_hang_whole(), call('mhz_opening_floor')])]),
        ]),
    ], else_=regrab)]


# before tails grabs him, sonic takes one ground step over empty space & one air step (sonic_mdnormal, sonic_mdair)
def _before_grab(view):
    return [
        when(V.mhz_intro_age.eq(0), [
            when(V.edge_z, [V.rolling.set(1), V.vy.set(6.5), V.player_y.change(-5)], else_=[
                V.vx.set(V.input_axis * (AIR_ACCEL / 2)),
                when(V.s3k_held_left & V.s3k_held_right, [V.vx.set(0.5)]),
                V.player_x.change(V.vx),
            ]),
        ], else_=[
            V.vx.change(V.input_axis * AIR_ACCEL),
            when(V.rolling & ~V.s3k_held_jump, [V.vy.set(4), V.vx.change(0 - floor(V.vx * 8) / 256)]),
            V.player_x.change(V.vx), V.player_y.change(V.vy),
            V.mhz_intro_state.set(2), *_grab_sonic(),
            *([V.hfr_prev_player_x.set(V.player_x), V.hfr_prev_player_y.set(V.player_y)] if view['interpolated'] else []),
        ]),
    ]


# an opening jump still on its plain arc, before any port air move (dash, homing, boost, stomp) takes over
def _plain_opening_jump():
    return all_(~V.mhz_intro_carry, V.s3k_jumping, ~V.hurt_active, ~V.air_action_used, ~V.air_boost_used,
                V.air_dash_ticks.eq(0), V.dash_recovery_ticks.eq(0), V.air_boost_ticks.eq(0),
                ~V.homing_active, ~V.stomp_active)


def _steer_jump():
    # sonic_chgjumpdir steers before apex drag. consume the axis so regular steering doesn't run twice
    return when(all_(V.mhz_intro_state.eq(2), _plain_opening_jump(),
                     ~V.edge_z, ~V.edge_down, ~V.s3k_held_boost), [
        V.vx.change(V.input_axis * AIR_ACCEL), clamp('vx', -6, 6), V.input_axis.set(0),
        # keep the end of the full step before the port's shorter substeps can snap to the slope
        when(~(V.vy > 0), [
            V.mhz_jump_x.set(V.player_x + V.vx), V.mhz_jump_y.set(V.player_y + V.vy - GRAVITY),
            V.mhz_jump_vx.set(V.vx),
        ]),
    ])


def _finish_jump():
    # sonic_jumppeakdecelerate subtracts the shifted velocity word. keep the fraction the port's drag took off
    remainder = (0 - V.vx * 256) % 1 / 256
    return [
        when(all_(_plain_opening_jump(), ~V.air_action_taken, V.vy > 0, ~(V.vy > 3.5)), [
            V.player_x.change(remainder), V.vx.change(remainder),
        ]),
        when(V.mhz_jump_y < 0, [
            when(V.grounded & V.obj_standing.eq(0), [
                # the shared landing already ran. match the rolled feet and uncurl without firing it twice
                *_opening_feet(V.mhz_jump_x, V.mhz_jump_y, 14, 7, angle_var=V.mhz_floor_angle),
                when(V.mhz_intro_floor < 0, [
                    V.player_x.set(V.mhz_jump_x), V.player_y.set(V.mhz_jump_y - V.mhz_intro_floor + 5),
                    V.surface_angle.set(V.mhz_floor_angle),
                    V.ground_speed.set(V.mhz_jump_vx), V.vx.set(V.mhz_jump_vx), V.vy.set(0),
                    V.mhz_intro_release.set(2),
                ]),
            ], else_=[when(~V.grounded & V.s3k_jumping, [
                call('mhz_opening_floor'), when(V.grounded, [V.mhz_intro_release.set(2)]),
            ])]),
            V.mhz_jump_y.set(0),
        ]),
    ]


def _intro_tick_body(c):
    chars = characters_live(c['view'])
    view = c['view']
    fly_sfx = 'sfx_char_fly' if chars else 'sfx_mhz_flying'
    jump_sfx = 'sfx_char_jump' if chars else 'sfx_mhz_tails_jump'
    # loc_140ac checks the previous render before moving
    outside = ~_native_visible(V.mhz_intro_x, V.mhz_intro_y, 24)

    finish_temp = [
        V.mhz_intro_mode.set(0), V.mhz_intro_state.set(0),
        *([V.s3k_sidekick.set(0)] if chars else []),
    ]
    # loc_14016 checks sonic first. keep tails parked through his own slot so the cpu cannot move him twice
    on_sonic_landed = [
        V.mhz_intro_vx.set(0), V.mhz_intro_vy.set(0), V.mhz_intro_speed.set(0), V.mhz_intro_idle.set(0),
        when(V.mhz_intro_mode.eq(1), [V.mhz_intro_state.set(5)], else_=[
            when(V.mhz_intro_grounded.eq(1), [V.mhz_intro_state.set(4)], else_=[V.mhz_intro_state.set(3)]),
        ]),
    ]
    fly_cadence = ((V.mhz_intro_age + 9) % 16).eq(0)
    glide_step = [
        when(V.mhz_intro_grounded, [
            when(V.grounded, [
                # loc_14016 resets a landed partner to free fall, keeping loc_13ffa's 32-frame right pulse
                V.mhz_intro_grounded.set(0),
                when(_intro_bits(31).eq(0), [V.mhz_intro_vx.change(AIR_ACCEL)]),
                V.mhz_intro_x.change(V.mhz_intro_vx), V.mhz_intro_vy.set(0 - GRAVITY),
                *_intro_floor_probe(),
            ], else_=_intro_run()),
        ], else_=[
            # tails_flyingswimming runs tails_set_flying_animation before motion & collision
            when(~outside & fly_cadence, [broadcast(fly_sfx)]),
            V.mhz_intro_vy.change(0 - GLIDE_FALL),
            when(_intro_bits(31).eq(0), [V.mhz_intro_vx.change(AIR_ACCEL)]),
            V.mhz_intro_x.change(V.mhz_intro_vx), V.mhz_intro_y.change(V.mhz_intro_vy),
            *_intro_floor_probe(),
            *([when(_intro_bits(1).eq(1) & (P2.s3k_char_timer > 0), [P2.s3k_char_timer.change(-1)])] if chars else []),
            # tails_flyingswimming checks the carry again only on a flight step in duo
            when(V.mhz_intro_mode.eq(1), [call('mhz_carry_sonic')]),
        ]),
    ]
    # state 3: loc_1408A temporary Tails flies off right/up on 16-frame jump+right pulses
    depart_fly = [
        when(fly_cadence, [broadcast(fly_sfx)]),
        when(_intro_bits(15).eq(0) & (V.mhz_intro_vx < 6), [
            V.mhz_intro_vx.change(AIR_ACCEL), when(V.mhz_intro_vx > 6, [V.mhz_intro_vx.set(6)]),
        ]),
        when(V.mhz_intro_flap > 0, [
            when(V.mhz_intro_vy > 1, [V.mhz_intro_flap.set(0)], else_=[
                V.mhz_intro_vy.change(0.125), V.mhz_intro_flap.change(1),
                when(V.mhz_intro_flap > 30, [V.mhz_intro_flap.set(0)]),
            ]),
        ], else_=[
            when(_intro_bits(15).eq(0) & ~(V.mhz_intro_vy > 1), [V.mhz_intro_flap.set(1)]),
            V.mhz_intro_vy.change(0 - GLIDE_FALL),
        ]),
        _intro_air_drag(),
        V.mhz_intro_x.change(V.mhz_intro_vx), V.mhz_intro_y.change(V.mhz_intro_vy),
        *_intro_floor_probe(),
        when(V.mhz_intro_grounded, [V.mhz_intro_state.set(4), V.mhz_intro_flap.set(0)]),
    ]
    # state 4: grounded temporary Tails coasts along the slope & hops on 16-frame jump+right pulses
    depart_hop = [
        when(V.mhz_intro_grounded.eq(1), [
            when(_intro_bits(15).eq(0), _intro_jump(jump_sfx), else_=_intro_run(pulse_right=False)),
        ], else_=[
            when(V.mhz_intro_hop_start.eq(1), [
                V.mhz_intro_hop_start.set(2), when(V.mhz_intro_vy > 4, [V.mhz_intro_vy.set(4)]),
            ]),
            when(_intro_bits(15).eq(0) & (V.mhz_intro_vx < 6), [
                V.mhz_intro_vx.change(AIR_ACCEL), when(V.mhz_intro_vx > 6, [V.mhz_intro_vx.set(6)]),
            ]),
            _intro_air_drag(),
            V.mhz_intro_x.change(V.mhz_intro_vx), V.mhz_intro_y.change(V.mhz_intro_vy),
            V.mhz_intro_vy.change(0 - GRAVITY), *_intro_floor_probe(),
        ]),
    ]
    carry = when(V.mhz_intro_mode > 0, [
        when(V.mhz_intro_state.eq(1), _before_grab(view)),
        when(V.mhz_intro_state.eq(2), [
            *_finish_jump(), when(V.grounded, on_sonic_landed),
            call('mhz_carry_sonic'), *glide_step,
        ], else_=[when(V.mhz_intro_state > 2, [
            when(outside, finish_temp, else_=[when(V.mhz_intro_state.eq(3), depart_fly, else_=depart_hop)]),
        ])]),
        *([when(V.mhz_intro_mode > 0, _intro_sync_p2())] if chars else []),
        V.mhz_intro_age.change(1),
    ])
    # solo uses the parked partner's timer until the second stride or an animation change
    timer = V.mhz_intro_anim_timer
    landing = [when(V.s3k_char.eq(CHAR['tails']) & (timer > 0), [
        when(V.tails_anim.eq(TAILS_ANIM['walk']), [
            timer.change(-1), V.tails_anim_phase.set(1 + timer.eq(0)),
        ], else_=[timer.set(0)]),
    ])] if chars else []
    return [*landing, when(V.mhz_tails_alone_glide | V.mhz_tails_alone_fall, [
        when(~V.grounded, [
            call('mhz_opening_floor'),
            when(V.mhz_tails_alone_fall & V.grounded, [V.player_y.change(V.collision_radius - 16)]),
        ]),
        when(V.grounded, [V.mhz_tails_alone_fall.set(0)]),
    ]), carry]


# ---- Act 1 switch scene (Obj_MHZ1CutsceneKnuckles, Button, Door, CutsceneKnux_MHZ1, Peering) ----

# render_sprites includes the left and top edges. tails & the switch actor both have height_pixels $18
def _native_visible(x, y, width):
    dx = floor(x) - floor(V.camera_native_x)
    dy = floor(0 - y) - floor(0 - V.camera_native_y)
    return all_(~(dx < -160 - width), dx < 160 + width, ~(dy < -112 - 24), dy < 112 + 24)


def _tails_visible():
    return _native_visible(P2.player_x, P2.player_y, 24)


# Stop_Object on the partner. the held fall adds gravity before it moves, so a stop in the air carries a tick of it
def _stop_partner():
    return [P2.vx.set(0), P2.ground_speed.set(0), P2.vy.set((1 - P2.grounded) * GRAVITY)]


# his own air tick while the scene holds him. the settle stops a pixel over the floor, so he drops back to rest on it
def _held_fall():
    return [
        P2.vy.change(0 - GRAVITY), P2.player_y.change(P2.vy),
        *probe_at(P2.player_x, P2.player_y - 11),
        when(V.s3k_probe_solid & ~(P2.vy > 0), [
            settle_on_floor(lambda: P2.player_y, lambda y: P2.player_y.set(y), 11),
            P2.player_y.change(-1), P2.grounded.set(1), P2.vy.set(0),
        ]),
    ]


def _a1_p2_step(c):
    if not characters_live(c['view']):
        return []
    is_st = V.s3k_character.eq(MODE['sonic_tails'])
    # loc_62dc4 writes x on the helper itself. stop_object only zeros the rider's velocities
    pre_hold = when(all_(V.mhz_a1_phase.eq(2), is_st, V.s3k_sidekick.eq(1), ~(P2.player_x < A1_P2_STOP_X)), [
        V.s3k_sidekick.set(3), V.mhz_a1_p2_held.set(1), *_stop_partner(),
        P2.rolling.set(0), P2.spin_charge.set(0), P2.facing.set(1),
    ])
    pre_release = when(all_(V.mhz_a1_phase.eq(2), V.mhz_a1_p2_held.eq(1), ~_tails_visible()), [
        V.mhz_a1_p2_held.set(0), V.s3k_sidekick.set(1),
    ])
    # loc_62ddc stops him every tick from phase 4, so he hangs in the air there. short of the stop line he still falls
    at_line = (V.mhz_a1_phase > 2) & ~(P2.player_x < A1_P2_STOP_X)
    held_drop = when(all_(V.mhz_a1_phase > 1, V.mhz_a1_p2_held.eq(1)), [
        when(at_line, _stop_partner()),
        P2.previous_x.set(P2.player_x), P2.previous_y.set(P2.player_y),
        when(P2.grounded.eq(0), _held_fall()),
        # its crouch only shows in the air. on the ground his own tick writes the idle pose back before he animates
        when(at_line & P2.grounded.eq(0), [P2.tails_anim.set(TAILS_ANIM['duck'])],
             else_=[P2.tails_anim.set(TAILS_ANIM['idle'])]),
        P2.tails_anim_ticks.change(1),
    ])
    return [pre_hold, pre_release, held_drop]


# the poll has already run. keep the physical pad for the engine's lock_record, then substitute the scripted pad
def _script_input():
    return [
        V.s3k_ctrl_jump.set(V.s3k_held_jump), V.s3k_ctrl_boost.set(V.s3k_held_boost), V.s3k_ctrl_down.set(V.s3k_held_down),
        V.input_axis.set(0), V.s3k_raw_input_axis.set(0), V.edge_z.set(0), V.edge_x.set(0), V.edge_down.set(0),
        V.s3k_held_left.set(0), V.s3k_held_right.set(0), V.s3k_held_up.set(0), V.s3k_held_down.set(0),
        V.s3k_held_jump.set(0), V.s3k_held_boost.set(0),
    ]


def _a1_ctrl_body(c, ctrl_row):
    chars = characters_live(c['view'])
    skip = V.s3k_char.eq(CHAR['knuckles']) | (V.obj_checkpoint_number > 0)
    trigger = ~(V.player_x < A1_TRIGGER_X)
    # preserve despawned/fly-in P2 (s3k_sidekick == 2) off screen instead of teleporting him to $371
    hold_p2 = [when(V.s3k_character.eq(MODE['sonic_tails']), [
        when(V.s3k_sidekick.eq(1), [
            V.s3k_sidekick.set(3), V.mhz_a1_p2_held.set(1), *_stop_partner(),
            P2.rolling.set(0), P2.spin_charge.set(0), P2.facing.set(1),
        ], else_=[when(V.s3k_sidekick.eq(2), [
            V.s3k_sidekick.set(3), V.mhz_a1_p2_held.set(2),
        ])]),
    ])] if chars else []
    return [
        when(get('active', ctrl_row).eq(1), [
            when(skip, [put('active', 0, ctrl_row)], else_=[
                when(V.mhz_a1_phase.eq(0), [V.mhz_a1_phase.set(2)]),
                # loc_62CF8 returns via sub_65DD6 on phase 2 -> 4; phases 4 -> 6 -> 8 fall through
                when(V.mhz_a1_phase.eq(2), [
                    when(trigger, [
                        V.player_x.set(A1_TRIGGER_X + V.player_x % 1), V.facing.set(1), V.s3k_ctrl_locked.set(1),
                        *([V.hfr_prev_player_x.set(V.player_x)] if c['view']['interpolated'] else []),
                        *_script_input(),
                        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0),
                        V.spin_charge.set(0), V.boost_active.set(0), call('s3k_cancel_air_moves'),
                        *([assist.drop()] if chars else []),
                        *hold_p2, *_start_music(MUSIC_FADE_IN, 'knuckles'), V.mhz_a1_phase.set(4),
                    ]),
                ], else_=[
                    when(V.mhz_a1_phase.eq(4) & V.grounded.eq(1), [
                        V.mhz_a1_phase.set(6), V.mhz_a1_timer.set(0x20),
                    ]),
                    when(V.mhz_a1_phase.eq(6), [
                        V.mhz_a1_timer.change(-1),
                        when(V.mhz_a1_timer < 0, [
                            V.mhz_a1_phase.set(8), V.mhz_a1_crouch.set(1), V.mhz_a1_cam_lock.set(1),
                            V.mhz_a1_cam_x.set(floor(V.camera_native_x)),
                            V.mhz_a1_cam_y.set(0 - floor(0 - V.camera_native_y)),
                        ]),
                    ]),
                    when(V.mhz_a1_phase.eq(8), [
                        V.mhz_a1_cam_y.change(-2),
                        when(~(V.mhz_a1_cam_y > A1_CAM_TARGET_Y), [
                            V.mhz_a1_cam_y.set(A1_CAM_TARGET_Y), V.mhz_a1_phase.set(10),
                        ]),
                    ]),
                    when(V.mhz_a1_phase.eq(12), [
                        V.mhz_a1_phase.set(0), V.mhz_a1_crouch.set(0), V.mhz_a1_cam_lock.set(0),
                        V.s3k_ctrl_locked.set(0), *_save_checkpoint(1, CP1_X, CP1_Y),
                        put('active', 0, ctrl_row),
                    ]),
                ]),
                *_a1_p2_step(c),
            ]),
        ]),
    ]


def _a1_button_and_door(c, btn_row):
    chars = characters_live(c['view'])
    door_row, knux_row = btn_row + 1, btn_row + 2
    skip = V.s3k_char.eq(CHAR['knuckles']) | (V.obj_checkpoint_number > 0)
    stood = V.obj_standing.eq(btn_row)
    if chars:
        stood = stood | (V.s3k_sidekick.eq(1) & P2.obj_standing.eq(btn_row))
    # Check_InMyRange with word_65C48 ([-$18, $18) around button)
    knux_hits = all_(
        get('active', knux_row).eq(1),
        ~(get('x', knux_row) < A1_BTN_X - 0x18), get('x', knux_row) < A1_BTN_X + 0x18,
        ~(get('y', knux_row) > A1_BTN_Y + 0x18), get('y', knux_row) > A1_BTN_Y - 0x18,
    )
    spawn_knux = [
        put('x', A1_KNUX_X, knux_row), put('y', A1_KNUX_Y, knux_row),
        put('vx', 0, knux_row), put('vy', 0, knux_row), put('flip', 1, knux_row),
        put('frame', 0x16, knux_row), put('state', K1_WAIT, knux_row),
        # _a1_knux_and_peer decrements on this tick; 120 matches loc_62B68 returning with 119
        put('timer', 120, knux_row), put('range', 0, knux_row),
        put('active', 1, knux_row), put('visible', 1, knux_row),
        put('state', BTN_WATCH, btn_row),
    ]
    btn_state = get('state', btn_row)
    # reverse state order keeps each transition to one routine per tick like the 68k main loop
    button_step = [
        when(btn_state.eq(BTN_HELD) & ~stood, [put('state', BTN_ACTIVE, btn_row), put('frame', 0, btn_row)]),
        when(btn_state.eq(BTN_ACTIVE) & stood, [
            put('state', BTN_HELD, btn_row), put('frame', 1, btn_row), broadcast('sfx_switch'),
            when(V.mhz_a1_door_busy.eq(0), [
                V.mhz_a1_door_flag.set(1 - V.mhz_a1_door_flag), V.mhz_a1_door_signal.set(1), broadcast('sfx_switch'),
            ]),
        ]),
        when(btn_state.eq(BTN_WAIT_END), [
            put('timer', get('timer', btn_row) - 1, btn_row),
            when(get('timer', btn_row) < 0, [V.mhz_a1_phase.set(12), put('state', BTN_ACTIVE, btn_row)]),
        ]),
        when(btn_state.eq(BTN_PRESSED), [
            put('timer', get('timer', btn_row) - 1, btn_row),
            when(get('timer', btn_row) < 0, [
                put('frame', 0, btn_row), put('timer', 0x5F, btn_row), put('state', BTN_WAIT_END, btn_row),
            ]),
        ]),
        when(btn_state.eq(BTN_WATCH) & knux_hits, [
            put('frame', 1, btn_row), put('timer', 1, btn_row), put('state', BTN_PRESSED, btn_row),
            V.mhz_a1_door_flag.set(1), V.mhz_a1_door_signal.set(1), broadcast('sfx_switch'),
        ]),
        when(btn_state.eq(BTN_WAIT_CAM) & ~(V.mhz_a1_phase < 10), spawn_knux),
        when(btn_state.eq(BTN_INIT), [
            when(skip, [put('state', BTN_ACTIVE, btn_row)], else_=[put('state', BTN_WAIT_CAM, btn_row)]),
        ]),
    ]
    # loc_6300C / Find_OtherObject: integer dx in [0, $40) and |dy| < $60 re-open the closed door
    auto_open = all_(
        V.mhz_a1_door_flag.eq(1), ~(floor(V.player_x) > A1_DOOR_X),
        (A1_DOOR_X - floor(V.player_x)) < 0x40,
        abs_(floor(0 - V.player_y) - (0 - get('y', door_row))) < 0x60,
    )
    # loc_63078 falls straight into loc_630A6, moving 64 px over 64 ticks with no overshoot
    door_step = [
        when(get('state', door_row).eq(0), [
            put('dy', 0, door_row),
            when(V.mhz_a1_door_signal.eq(0) & auto_open, [V.mhz_a1_door_flag.set(0), V.mhz_a1_door_signal.set(1)]),
            when(V.mhz_a1_door_signal.eq(1), [
                V.mhz_a1_door_signal.set(0), V.mhz_a1_door_busy.set(1),
                put('state', 1, door_row), put('timer', 0x3F, door_row),
                put('vy', 1 - 2 * V.mhz_a1_door_flag, door_row),
            ]),
        ]),
        when(get('state', door_row).eq(1), [
            put('dy', get('vy', door_row), door_row),
            put('y', get('y', door_row) + get('vy', door_row), door_row),
            put('timer', get('timer', door_row) - 1, door_row),
            when(get('timer', door_row) < 0, [
                put('state', 0, door_row), put('vy', 0, door_row), put('dy', 0, door_row),
                put('y', A1_DOOR_OPEN_Y - 0x40 * V.mhz_a1_door_flag, door_row),
                V.mhz_a1_door_busy.set(0),
            ]),
        ]),
    ]
    return [*button_step, *door_step]


def _a1_knux_and_peer(c, knux_row):
    peer_row = knux_row + 1
    kstate, pstate = get('state', knux_row), get('state', peer_row)
    run_frame = L.mhz_knux_run_frames[(floor(get('range', knux_row) / 5) + 1) % 8 + 1]
    # Set_Raw_Animation leaves the timer at 0, so the first step already shows the second frame, as in the run
    jump_frame = L.mhz_knux_jump_frames[(floor(get('range', knux_row) / 2) + 1) % 8 + 1]
    run_step = [
        put('x', get('x', knux_row) + 2, knux_row),
        put('frame', run_frame, knux_row), put('range', get('range', knux_row) + 1, knux_row),
    ]
    spawn_peer = [
        put('state', K1_WAIT_PEER, knux_row), put('visible', 0, knux_row),
        put('x', A1_PEER_X, peer_row), put('y', A1_PEER_Y, peer_row),
        put('frame', 4, peer_row), put('state', 1, peer_row), put('timer', 7, peer_row),
        put('active', 1, peer_row), put('visible', 1, peer_row),
    ]
    # loc_62C42: MoveSprite with $38 gravity and two floor bounces onto the button
    jump_radius = 0x17 - 4 * kstate.eq(K1_JUMP2)

    def feel_below(drop):
        return [V.s3k_probe_x.set(get('x', knux_row)), V.s3k_probe_y.set(get('y', knux_row) - jump_radius - drop),
                object_tile_point(FLOOR)]

    jump_step = [
        put('frame', jump_frame, knux_row), put('range', get('range', knux_row) + 1, knux_row),
        put('x', get('x', knux_row) + get('vx', knux_row), knux_row),
        put('y', get('y', knux_row) + get('vy', knux_row), knux_row),
        put('vy', get('vy', knux_row) - GRAVITY, knux_row),
        when(~(get('vy', knux_row) > 0), [
            # ObjHitFloor_DoRoutine lands at a distance of 0, the pixel under his feet, & moves him by whole pixels
            *feel_below(1), when(V.s3k_probe_solid, [
                repeat(16, [*feel_below(0), when(V.s3k_probe_solid, [put('y', get('y', knux_row) + 1, knux_row)])]),
                when(kstate.eq(K1_JUMP1), [
                    put('state', K1_JUMP2, knux_row), put('vy', 3, knux_row),
                ], else_=[
                    put('state', K1_EXIT, knux_row), put('vx', 2, knux_row),
                    put('vy', 0, knux_row), put('range', 0, knux_row),
                ]),
            ]),
        ]),
    ]
    off_right = get('x', knux_row) > V.camera_x + c['view']['halfWidth'] + 0x1C
    knux_step = when(get('active', knux_row).eq(1), [
        when(kstate.eq(K1_EXIT), [
            when(off_right, [
                put('active', 0, knux_row), put('visible', 0, knux_row), put('state', K1_IDLE, knux_row),
                *_start_music(MUSIC_FADE_OUT, ''),
            ], else_=run_step),
        ]),
        when(kstate.eq(K1_WALK_BTN), [
            *run_step,
            when(~(get('x', knux_row) < A1_JUMP_X), [
                put('x', A1_JUMP_X, knux_row), put('vx', 1, knux_row), put('vy', 4, knux_row),
                put('range', 0, knux_row), put('state', K1_JUMP1, knux_row),
            ]),
        ]),
        # loc_62C14 falls through into loc_62C42, so the takeoff tick already moves
        when(kstate.eq(K1_JUMP1) | kstate.eq(K1_JUMP2), jump_step),
        when(kstate.eq(K1_WALK_IN), [
            when(get('x', knux_row) < 0x360, run_step, else_=spawn_peer),
        ]),
        when(kstate.eq(K1_WAIT), [
            put('timer', get('timer', knux_row) - 1, knux_row),
            when(get('timer', knux_row) < 0, [put('state', K1_WALK_IN, knux_row), put('range', 0, knux_row)]),
        ]),
    ])
    peer_step = when(get('active', peer_row).eq(1), [
        when(pstate.eq(3), [
            put('x', get('x', peer_row) - 4, peer_row),
            put('timer', get('timer', peer_row) - 1, peer_row),
            when(get('timer', peer_row) < 0, [
                put('active', 0, peer_row), put('visible', 0, peer_row), put('state', 0, peer_row),
                put('visible', 1, knux_row), put('state', K1_WALK_BTN, knux_row),
            ]),
        ]),
        when(pstate.eq(2), [
            put('timer', get('timer', peer_row) + 1, peer_row),
            when(get('timer', peer_row) > L.mhz_knux_peer_frames.length, [
                put('state', 3, peer_row), put('timer', 0x0F, peer_row), put('frame', 4, peer_row),
            ], else_=[put('frame', L.mhz_knux_peer_frames[get('timer', peer_row)], peer_row)]),
        ]),
        when(pstate.eq(1), [
            put('x', get('x', peer_row) + 2, peer_row),
            put('timer', get('timer', peer_row) - 1, peer_row),
            when(get('timer', peer_row) < 0, [put('state', 2, peer_row), put('timer', 0, peer_row)]),
        ]),
    ])
    return [knux_step, peer_step, _admit_row(c['view'], knux_row), _admit_row(c['view'], peer_row)]


# ---- Act 2 switch scene (CutsceneKnux_MHZ2, Switch, Leaves, Updraft Launch) ----

def _spawn_leaf(first_leaf, wind):
    slot = V.mhz_a2_leaf_slot
    row = first_leaf + slot
    # loc_63324: random x across native 320 px view (masked to $1FF, folded if >= $140), rising at 2 * wind_speed
    return [
        V.mhz_a2_leaf_timer.change(-1),
        when(V.mhz_a2_leaf_timer < 0, [
            V.mhz_a2_leaf_timer.set(V.mhz_a2_leaf_interval),
            call('s3k_random_number'),
            V.mhz_story_tmp.set(V.s3k_rng_word % 512),
            when(~(V.mhz_story_tmp < 320), [V.mhz_story_tmp.set((V.mhz_story_tmp % 64) * 4)]),
            put('x', floor(V.camera_native_x) - 160 + V.mhz_story_tmp, row),
            put('y', 0 - floor(0 - V.camera_native_y) - 120, row),
            put('vy', wind * 2, row),
            put('active', 1, row), put('visible', 1, row),
            slot.set((slot + 1) % LEAF_SLOTS),
        ]),
    ]


def _step_leaves(c, first_leaf):
    top_edge = 120 - floor(0 - V.camera_native_y)
    idx = V.mhz_story_leaf_i
    return [
        idx.set(first_leaf),
        repeat(LEAF_SLOTS, [
            when(get('active', idx).eq(1), [
                put('y', get('y', idx) + get('vy', idx), idx),
                when(~(get('y', idx) < top_edge), [put('active', 0, idx), put('visible', 0, idx)], else_=[
                    when(L.obj_slots.index_of(idx).eq(0), [L.obj_slots.append(idx)]),
                ]),
            ]),
            idx.change(1),
        ]),
    ]


def _a2_cutscene_body(c, knux_row):
    chars = characters_live(c['view'])
    view = c['view']
    sw_row, first_leaf = knux_row + 1, knux_row + 2
    state = get('state', knux_row)
    in_range = all_(
        ~(floor(V.camera_native_x) < A2_ARM_X0), ~(floor(V.camera_native_x) > A2_ARM_X1),
        ~(floor(0 - V.camera_native_y) < 0 - A2_ARM_Y_TOP), ~(floor(0 - V.camera_native_y) > 0 - A2_ARM_Y_BOT),
    )
    # loc_6311A: playable Knuckles sees only the static palette-line-0 switch (frame 2)
    knux_route = [
        put('active', 0, knux_row), put('visible', 0, knux_row), put('state', K2_DONE, knux_row),
        put('active', 1, sw_row), put('visible', 1, sw_row), put('frame', 2, sw_row),
    ]
    arm = [
        put('visible', 1, knux_row), put('frame', 3, knux_row), put('state', K2_RATCHET, knux_row),
        put('active', 1, sw_row), put('visible', 1, sw_row), put('frame', 0, sw_row),
        V.mhz_a2_cam_lock.set(1), V.mhz_a2_lock_x.set(V.s3k_cam_min_x),
        *_start_music(MUSIC_FADE_IN, 'knuckles'),
    ]
    p2_on_screen = V.mhz_a2_p2_hold.eq(1) & V.mhz_a2_p2_seen if chars else V.s3k_act.eq(0)
    p2_ready = ~p2_on_screen | P2.grounded.eq(1) if chars else V.s3k_act.eq(2)
    begin_press = [
        put('state', K2_PRESS, knux_row), put('timer', 0, knux_row),
        V.mhz_a2_leaf_timer.set(0), V.mhz_a2_leaf_interval.set(16),
        V.mhz_a2_wind_speed.set(1), V.mhz_a2_prev_step.set(0),
        V.obj_boss_controlled.set(1), V.mhz_a2_p1_hold.set(1),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0), V.spin_charge.set(0),
        V.player_pose.set('idle'),
        *([when(V.mhz_a2_p2_hold.eq(1), [
            P2.vx.set(0), P2.vy.set(0), P2.ground_speed.set(0), P2.rolling.set(0), P2.spin_charge.set(0),
            P2.tails_anim.set(TAILS_ANIM['idle']),
        ])] if chars else []),
    ]
    # loc_6339c leaves both status bytes alone. boss control already selects fast vertical scrolling
    begin_launch = [
        put('state', K2_LAUNCH, knux_row),
        V.mhz_a2_p1_hold.set(2), V.mhz_a2_p1_vy.set(0),
        V.s3k_player_priority.set(1), V.player_pose.set('fall'),
        *([when(p2_on_screen, [
            V.s3k_sidekick.set(3), V.mhz_a2_p2_hold.set(2),
            P2.s3k_player_priority.set(1), P2.tails_anim.set(TAILS_ANIM['roll']),
        ])] if chars else []),
    ]
    press_tick = get('timer', knux_row)
    cur_frame = L.mhz_knux_press_frames[press_tick]
    cur_step = L.mhz_knux_press_steps[press_tick]
    # a leaf reads the wind after this tick's press has raised it (loc_63324 runs once loc_63220 is done)
    next_frame = L.mhz_knux_press_frames[press_tick + 1]
    presses = next_frame.eq(2) & ~L.mhz_knux_press_steps[press_tick + 1].eq(V.mhz_a2_prev_step)
    press_body = [
        # loc_63220 checks the previous animation step before advancing to the next frame
        when(~(V.mhz_a2_prev_step < 8), [
            when((press_tick % 16).eq(0), [broadcast('sfx_leaf_blower')]),
            *_spawn_leaf(first_leaf, V.mhz_a2_wind_speed + presses),
        ]),
        put('timer', press_tick + 1, knux_row),
        when(press_tick > L.mhz_knux_press_frames.length, begin_launch, else_=[
            put('frame', cur_frame, knux_row),
            put('frame', add(0, cur_frame.eq(2)), sw_row),
            when(~cur_step.eq(V.mhz_a2_prev_step), [
                V.mhz_a2_prev_step.set(cur_step),
                when(cur_frame.eq(2), [
                    V.mhz_a2_wind_speed.change(1), V.mhz_a2_leaf_interval.change(-4),
                    broadcast('sfx_switch'),
                ]),
                when(cur_step.eq(12), [
                    V.player_pose.set('hurt'),
                    *([when(V.mhz_a2_p2_hold.eq(1), [P2.tails_anim.set(TAILS_ANIM['hurt'])])] if chars else []),
                ]),
            ]),
            when(~(cur_step < 12), [
                V.player_pose.set('hurt'),
                *([when(V.mhz_a2_p2_hold.eq(1), [P2.tails_anim.set(TAILS_ANIM['hurt'])])] if chars else []),
            ]),
        ]),
    ]
    knux_step = when(get('active', knux_row).eq(1), [
        when(V.s3k_char.eq(CHAR['knuckles']), knux_route, else_=[
            when(~(V.obj_checkpoint_number < 7) & state.eq(K2_IDLE), [
                put('active', 0, knux_row), put('visible', 0, knux_row), put('state', K2_DONE, knux_row),
            ], else_=[
                when(state.eq(K2_PRESS), press_body),
                # loc_63280 falls through into loc_632AE, so the last press tick blows a second leaf
                when(state.eq(K2_LAUNCH), [
                    when(~V.mhz_a2_knux_seen, [
                        put('active', 0, knux_row), put('visible', 0, knux_row), put('state', K2_DONE, knux_row),
                        put('active', 0, sw_row), put('visible', 0, sw_row),
                        *_start_music(MUSIC_FADE_OUT, ''),
                    ], else_=_spawn_leaf(first_leaf, V.mhz_a2_wind_speed)),
                ]),
                when(state.eq(K2_WAIT_LAND), [
                    *([when(V.mhz_a2_p2_hold.eq(1) & P2.grounded.eq(0), [
                        P2.previous_x.set(P2.player_x), P2.previous_y.set(P2.player_y), *_held_fall(),
                    ])] if chars else []),
                    put('timer', get('timer', knux_row) - 1, knux_row),
                    when((get('timer', knux_row) < 0) | (V.grounded.eq(1) & p2_ready), begin_press),
                ]),
                when(state.eq(K2_RATCHET), [
                    when(~(floor(V.camera_native_x) < A2_LOCK_X), [
                        V.mhz_a2_lock_x.set(A2_LOCK_X), put('state', K2_WAIT_LAND, knux_row),
                        put('timer', 59, knux_row), V.s3k_ctrl_locked.set(1),
                        *_script_input(),
                        V.boost_active.set(0), call('s3k_cancel_air_moves'),
                        *([assist.drop(), when(V.s3k_character.eq(MODE['sonic_tails']), [
                            when(V.s3k_sidekick.eq(1), [
                                V.s3k_sidekick.set(3), V.mhz_a2_p2_hold.set(1),
                                P2.vx.set(0), P2.ground_speed.set(0), P2.rolling.set(0), P2.spin_charge.set(0),
                            ], else_=[when(V.s3k_sidekick.eq(2), [
                                V.s3k_sidekick.set(3), V.mhz_a2_p2_hold.set(3),
                            ])]),
                        ])] if chars else []),
                    ], else_=[
                        when(floor(V.camera_native_x) > V.mhz_a2_lock_x, [
                            V.mhz_a2_lock_x.set(floor(V.camera_native_x)),
                        ]),
                    ]),
                ]),
                when(state.eq(K2_IDLE) & in_range, arm),
            ]),
        ]),
    ])
    return [knux_step, *_step_leaves(c, first_leaf), _admit_row(view, knux_row), _admit_row(view, sw_row)]


def _after_players(c):
    if not characters_live(c['view']):
        return _a2_updraft_tail(c)
    # a parked partner has no pass to record the idle pad
    idle_pad = [when(V.s3k_sidekick.eq(3) & any_(
        V.mhz_intro_mode > 0, V.mhz_a1_p2_held > 0, V.mhz_a2_p2_hold > 0,
    ), [P2.z_prev.set(0), P2.x_prev.set(0), P2.down_prev.set(0)])]
    if not c['has'](1):
        return [*idle_pad, *_a2_updraft_tail(c)]
    # loc_62d70 runs after both players. resume the cpu on the following tick
    release_p2 = [
        when(V.mhz_a1_p2_held.eq(1), [
            V.mhz_a1_p2_held.set(0), P2.tails_anim.set(TAILS_ANIM['idle']), P2.tails_anim_ticks.set(0),
            V.s3k_sidekick.set(1), V.s3k_cpu_routine.set(ROUTINE['follow']),
        ], else_=[when(V.mhz_a1_p2_held.eq(2), [
            V.mhz_a1_p2_held.set(0), V.s3k_sidekick.set(2), V.s3k_cpu_routine.set(ROUTINE['respawn']),
        ])]),
    ]
    return [*idle_pad, for_act(c['acts'], 1, [
        when(V.mhz_intro_state.eq(5), [
            when(V.mhz_intro_carry, [V.obj_boss_controlled.set(0), V.obj_controlled.set(0), V.mhz_intro_carry.set(0)]),
            V.mhz_intro_mode.set(0), V.mhz_intro_state.set(0),
            V.s3k_sidekick.set(1), V.s3k_cpu_routine.set(ROUTINE['follow']), V.s3k_cpu_flight_timer.set(0),
            # keep the displayed frame until the cpu's first zero-speed step advances the pending frame
            when(P2.tails_anim.eq(TAILS_ANIM['walk']) & (V.mhz_intro_anim_frame > P2.tails_anim_phase), [
                P2.tails_anim_phase.set(V.mhz_intro_anim_frame - 1 / 9),
            ]),
            P2.s3k_collision_plane.set(V.s3k_collision_plane),
            P2.s3k_player_priority.set(V.s3k_player_priority),
        ]),
        when(V.mhz_a1_phase.eq(0) & (V.mhz_a1_p2_held > 0), release_p2),
    ]), *_a2_updraft_tail(c)]


def _a2_updraft_tail(c):
    if not c['has'](2):
        return []
    chars = characters_live(c['view'])
    release_p2 = [when(V.mhz_a2_p2_hold.eq(3), [
        V.mhz_a2_p2_hold.set(0),
        when(V.s3k_character.eq(MODE['sonic_tails']), [
            V.s3k_sidekick.set(2), V.s3k_cpu_routine.set(ROUTINE['respawn']),
        ]),
    ], else_=[when(V.mhz_a2_p2_hold > 0, [
        when(V.mhz_a2_p2_hold.eq(2), [
            P2.s3k_player_priority.set(0), P2.ground_speed.set(0x10 / 256),
        ]),
        V.mhz_a2_p2_hold.set(0),
        P2.tails_anim.set(TAILS_ANIM['idle']),
        when(V.s3k_character.eq(MODE['sonic_tails']), [
            V.s3k_sidekick.set(1), V.s3k_cpu_routine.set(ROUTINE['follow']),
        ]),
    ])])] if chars else []
    # loc_6338e initializes both launchers. loc_633d6 copies only the whole position on subsequent ticks
    rise, speed = V.mhz_a2_rise, V.mhz_a2_p1_vy
    step = floor(rise) - floor(rise - speed)
    partner = [when(V.mhz_a2_p2_hold.eq(2), [
        P2.previous_x.set(P2.player_x), P2.previous_y.set(P2.player_y),
        P2.player_y.change(step), P2.tails_anim_phase.change(0.35),
    ])] if chars else []
    launch = when(V.mhz_a2_p1_hold.eq(2), [
        when(speed.eq(0), [rise.set(0), speed.set(A2_LAUNCH_VY)], else_=[
            when((V.stage_ticks % 16).eq(0), [broadcast('sfx_leaf_blower')]),
            V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
            V.player_y.change(step), *partner,
            rise.change(0 - speed), speed.change(0 - LIGHT_GRAVITY),
            when(~(speed > 0), [
                V.mhz_a2_p1_hold.set(0), V.obj_boss_controlled.set(0), V.obj_controlled.set(0),
                V.s3k_ctrl_locked.set(0), V.s3k_player_priority.set(0),
                V.ground_speed.set(0x10 / 256), V.player_pose.set('fall'),
                V.mhz_a2_cam_lock.set(0), *release_p2, *_save_checkpoint(7, CP7_X, CP7_Y),
            ]),
        ]),
    ])
    return [for_act(c['acts'], 2, [when(V.s3k_dead.eq(0), [launch])])]


# ---- object family hooks ----

def _declarations(c):
    story_data = next((row.pop('story_data') for row in c['rows'] if 'story_data' in row), None)
    if story_data is None:
        raise ValueError('Mushroom Hill story rows require storyData from intake_story.py')
    decls = [declare('mhz_story_tmp'), declare('mhz_story_leaf_i')]
    if c['has'](1):
        decls += [
            list_('mhz_knux_run_frames', RUN_FRAMES),
            list_('mhz_knux_jump_frames', story_data['jumpFrames']),
            list_('mhz_knux_peer_frames', story_data['peer']['frames']),
        ]
    if c['has'](2):
        decls += [
            list_('mhz_knux_press_frames', story_data['press']['frames']),
            list_('mhz_knux_press_steps', story_data['press']['steps']),
        ]
    return decls


def _procedures(c):
    procs = []
    if c['has'](1):
        ctrl_row = _find_row(c, A1_CTRL)
        btn_row = _find_row(c, BUTTON)
        knux_row = _find_row(c, KNUX_A1)
        tails_row = _find_row(c, INTRO_TAILS)
        body1 = []
        if ctrl_row is not None:
            body1.extend(_a1_ctrl_body(c, ctrl_row))
        if btn_row is not None:
            body1.extend(_a1_button_and_door(c, btn_row))
        if knux_row is not None:
            body1.extend(_a1_knux_and_peer(c, knux_row))
        if tails_row is not None:
            # stock-Scratch temporary Tails row follows mhz_intro_x/y and animates fly/idle/ball
            body1.extend([
                when(V.mhz_intro_mode.eq(3), [
                    put('active', 1, tails_row), put('visible', 1, tails_row),
                    put('x', V.mhz_intro_x, tails_row), put('y', V.mhz_intro_y, tails_row),
                    when(V.mhz_intro_grounded.eq(1), [put('frame', 2, tails_row)], else_=[
                        when(V.mhz_intro_state.eq(4), [
                            put('frame', 3 + floor(V.mhz_intro_age / 2) % 3, tails_row),
                        ], else_=[put('frame', floor(V.mhz_intro_age / 2) % 2, tails_row)]),
                    ]),
                    _admit_row(c['view'], tails_row),
                ], else_=[put('active', 0, tails_row), put('visible', 0, tails_row)]),
            ])
        procs.append(procedure('mhz_story_act1_tick', body1, label='run Mushroom Hill act 1 story',
                               comment='Trigger Knuckles peering and pressing the switch door, then save checkpoint 1.'))
    if c['has'](2):
        knux2_row = _find_row(c, KNUX_A2)
        if knux2_row is not None:
            seen = _native_visible(get('x', knux2_row), get('y', knux2_row), 0x1C)
            flags = [V.mhz_a2_knux_seen.set(seen)]
            if characters_live(c['view']):
                flags.append(V.mhz_a2_p2_seen.set(_tails_visible()))
            procs.append(procedure('mhz_switch_visibility', flags, label='check who is on screen',
                                   comment='Remember the native 320 by 224 view after the camera moves. '
                                           'The next tick uses it to launch Tails and stop the leaves.'))
            procs.append(procedure('mhz_story_act2_tick', _a2_cutscene_body(c, knux2_row),
                                   label='run Mushroom Hill act 2 story',
                                   comment='Keep the riders grounded during the lift so the fast camera follows '
                                           'without an air gap. Stop the leaves once Knuckles scrolls off screen.'))
    return procs


def _after_window(c):
    act1 = [when(V.mode.eq('play') & V.s3k_dead.eq(0), [call('mhz_story_act1_tick')])] if c['has'](1) else []
    act2 = [when(V.mode.eq('play') & V.s3k_dead.eq(0), [call('mhz_story_act2_tick')])] if c['has'](2) else []
    return [for_act(c['acts'], 1, act1, act2)]


def _reset_rows(c):
    resets = []
    if c['has'](1):
        for kind in (SK_INTRO, A1_CTRL, BUTTON, DOOR, KNUX_A1, KNUX_PEER, INTRO_TAILS):
            row = _find_row(c, kind)
            if row is not None:
                resets.extend([V.obj_i.set(row), call('s3k_object_home')])
        # after checkpoint 1 or as Knuckles, keep door open and button ready for player standing
        btn_row = _find_row(c, BUTTON)
        if btn_row is not None:
            resets.append(when(V.s3k_char.eq(CHAR['knuckles']) | (V.obj_checkpoint_number > 0), [
                put('state', BTN_ACTIVE, btn_row),
            ]))
    if c['has'](2):
        knux2_row = _find_row(c, KNUX_A2)
        if knux2_row is not None:
            resets.extend([
                V.obj_i.set(knux2_row), repeat(2 + LEAF_SLOTS, [call('s3k_object_home'), V.obj_i.change(1)]),
            ])
    return resets


def _home(c):
    return [
        when(c['rowIs'](SK_INTRO, KNUX_A1, KNUX_PEER, SWITCH_A2, LEAF, INTRO_TAILS), [
            put('active', 0), put('visible', 0), put('state', 0), put('timer', 0),
        ]),
        when(c['rowIs'](A1_CTRL), [put('active', 1), put('visible', 0), put('state', 0)]),
        when(c['rowIs'](BUTTON), [put('active', 1), put('visible', 1), put('state', BTN_INIT), put('frame', 0)]),
        when(c['rowIs'](DOOR), [put('active', 1), put('visible', 1), put('state', 0), put('vy', 0), put('dy', 0)]),
        when(c['rowIs'](KNUX_A2), [put('active', 1), put('visible', 0), put('state', K2_IDLE), put('frame', 3)]),
    ]


def _poses(c):
    if not (c['has'](1) and characters_live(c['view'])):
        return []
    return [for_act(c['acts'], 1, [
        when(V.mhz_intro_carry.eq(1) & V.mhz_intro_state.eq(2) & V.obj_boss_controlled,
             hold_pose('carried', 0, V.facing, V.player_x, V.player_y)),
    ])]


family = {
    'kinds': {168: A1_CTRL, 169: BUTTON},
    'invisible': [SK_INTRO, A1_CTRL],
    'solidKinds': [BUTTON, DOOR],
    'initRow': _init_row,
    'childRows': _children,
    'retained': lambda row, rows=None: row['kind'] in STORY_KINDS,
    'homeResets': _home,
    'resetTail': _reset_rows,
    'respawnTail': _reset_rows,
    'afterWindow': _after_window,
    'poses': _poses,
    'declarationsAfterSprings': _declarations,
    'proceduresAfterEffects': _procedures,
}


# ---- game & physics hooks ----

def _game_procedures(c):
    reset_body = [*_clear_story_scalars(c), *_prepare_opening_reset(c)]
    tail_body = [
        _music_tick(),
        for_act(c['acts'], 1, _intro_tick_body(c)) if c['has'](1) else [],
    ]
    procs = [
        procedure('mhz_story_physics_reset', reset_body, label='reset Mushroom Hill story and opening',
                  comment='Clear mid-scene locks on stage start or respawn, then schedule the lock-on opening at checkpoint 0.'),
        procedure('mhz_story_play_tail', tail_body, label='step Mushroom Hill opening and music',
                  comment='After a jump, Tails can land and run down the slope while Sonic is still in the air. '
                          'Only Sonic landing returns Tails to the CPU. Flight sound checks run before floor contact, '
                          'and grounded temporary Tails coasts and jumps off the slope angle.'),
    ]
    if c['has'](1):
        procs.append(procedure('mhz_opening_floor', _opening_floor(characters_live(c['view'])),
                               label='land on the opening slope',
                               comment='Check both feet at the original height, capturing the slope angle without '
                                       'disturbing Tails. Land on the last empty pixel, keeping the vertical fraction '
                                       'until regular movement resumes, and switch solo Tails to walking on contact.'))
        procs.append(procedure('mhz_carry_sonic', _carry_sonic(characters_live(c['view'])), label='carry or catch Sonic',
                               comment='Check his feet before Tails moves and again after moving in duo. '
                                       'A jump starts a delay counted in carry checks. On landing, release on the next check.'))
        procs.append(procedure('mhz_story_arm_opening', _arm_opening(c), label='arm Mushroom Hill lock-on opening',
                               comment='Set airborne Knuckles drop, Tails glide-in or Tails carry flight on the first tick.'))
    return procs


def _camera_lock(c):
    locks = []
    if c['has'](1):
        locks.append(for_act(c['acts'], 1, [
            when(V.s3k_dead.eq(0) & (V.player_y > -0x580), level_bound(0xD0, bound_right())),
            when(V.mhz_a1_cam_lock.eq(1), [
                V.camera_x.set(V.mhz_a1_cam_x), V.camera_native_x.set(V.mhz_a1_cam_x),
                V.camera_y.set(V.mhz_a1_cam_y), V.camera_native_y.set(V.mhz_a1_cam_y),
                V.s3k_camera_follow_y.set(V.mhz_a1_cam_y), V.s3k_look_offset.set(0),
            ]),
        ]))
    if c['has'](2):
        locks.append(for_act(c['acts'], 2, [
            when(V.mhz_a2_cam_lock.eq(1), [
                when(V.s3k_cam_min_x < V.mhz_a2_lock_x, [V.s3k_cam_min_x.set(V.mhz_a2_lock_x)]),
                when(V.s3k_dead.eq(0), level_bound(bound_left(), bound_right())),
                when(V.camera_x < V.s3k_cam_min_x, [V.camera_x.set(V.s3k_cam_min_x)]),
                when(V.camera_native_x < V.s3k_cam_min_x, [V.camera_native_x.set(V.s3k_cam_min_x)]),
            ]),
        ]))
    return locks


def _camera_tick(c):
    if not c['has'](2):
        return []
    return [for_act(c['acts'], 2, [
        when(V.mhz_a2_cam_lock, [call('mhz_switch_visibility')]),
        when(V.mhz_a2_cam_lock.eq(1) & (V.s3k_cam_min_x < V.mhz_a2_lock_x), [
            V.s3k_cam_min_x.set(V.mhz_a2_lock_x),
        ]),
    ])]


def _boss_player_tick(c):
    holds = []
    if c['has'](1):
        holds.append(when(V.mhz_intro_carry.eq(1), carried_tick([], clear=False)))
    if c['has'](2):
        holds.append(when(V.mhz_a2_p1_hold > 0, carried_tick([], clear=False)))
    return holds


game = {
    'stageState': lambda c: dict(STAGE_STATE),
    'stageStart': lambda c: _clear_story_scalars(c),
    'cameraReset': _opening_camera_reset,
    'cameraLock': _camera_lock,
    'cameraTick': _camera_tick,
    'bossPlayerTick': _boss_player_tick,
    'afterPlayers': _after_players,
    'playTail': lambda c: [call('mhz_story_play_tail')],
    'gameProcedures': _game_procedures,
}


def physics_reset(acts):
    sample = []
    if 1 in acts:
        pulse = add(0, _intro_bits(31).eq(0))
        sample = [for_act(acts, 1, [when(V.s3k_p2_pass.eq(0), [
            when(V.mhz_opening_arm.eq(1), [call('mhz_story_arm_opening')]),
            # the first free step either moves before gravity or switches from sonic's source centre to the port's feet
            when(V.mhz_intro_release > 0, [
                when(V.mhz_intro_release.eq(1), [V.vy.change(GRAVITY)], else_=[V.player_y.change(V.collision_radius - 20)]),
                V.mhz_intro_release.set(0),
            ]),
            _steer_jump(),
            when(V.mhz_a1_crouch.eq(1), [V.s3k_held_down.set(1), V.input_axis.set(0)]),
            # a press during the short fall after loc_142a2 can't start or buffer a ground jump
            when(V.mhz_tails_alone_fall, [
                V.edge_z.set(0), V.vx.change(V.input_axis * AIR_ACCEL), V.input_axis.set(0),
            ]),
            # loc_14286 writes the pulse even on loc_142a2's handback tick
            when(V.mhz_tails_alone_glide.eq(1), [
                *_script_input(), V.facing.set(1), V.s3k_held_right.set(pulse),
                when(V.grounded, [
                    # move first at zero speed, then fall until the feet touch again
                    V.mhz_tails_alone_glide.set(0), V.mhz_tails_alone_fall.set(1),
                    V.grounded.set(0), V.vx.set(pulse * AIR_ACCEL),
                    V.vy.set(GRAVITY), V.ground_speed.set(0), V.move_lock.set(0),
                    V.rolling.set(0), V.s3k_char_state.set(0), V.tails_flap.set(0),
                ], else_=[
                    # take the pulse here so the shared air steering doesn't round $18/256 to 0.09
                    when(V.s3k_held_right, [V.vx.change(AIR_ACCEL)]), V.mhz_intro_age.change(1),
                ]),
            ]),
        ])])]
    return {
        **({'sampleInput': sample} if sample else {}),
        'releases': {'reset': [call('mhz_story_physics_reset')]},
    }
