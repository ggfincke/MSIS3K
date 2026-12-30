# zones/mushroom-hill/bosses/miniboss.py
# run mushroom hill act 1's hey-ho miniboss, its tree, logs, jets, leaves, arena loop, end sign and act 2 handoff

from engine.core.acts import for_act
from engine.core.animate import RANDOM_RESEED, cx, cy, flicker, random_number
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, repeat, scalar, when
from engine.game import bound_left, bound_right, level_bound, shift_frame
from engine.objects.end_sign import end_sign, hidden_monitors
from engine.objects.rows import abs_, all_, damage, get, on_screen, put
from engine.objects.runtime import settle_on_floor, shift_birds
from engine.objects.terrain import FLOOR, object_tile_point
from engine.player.characters import characters_live, source_radius
from engine.player.physics import boss_hit
from zones.mushroom_hill.events import transition
from zones.mushroom_hill.world.world import act2_start_bounds

TREE = 'mhz-miniboss-tree'
BODY = 'mhz-miniboss'
JET = 'mhz-miniboss-jet'
HEAD = 'mhz-miniboss-head'
LOG = 'mhz-miniboss-log'
LEAF = 'mhz-miniboss-leaf'
EXPLOSION = 'boss-explosion'

# consecutive row offsets from Obj_MHZMinibossTree (id 145)
BODY_OFF = 1
JET0_OFF, JET1_OFF = 2, 3
HEAD_OFF, HEAD_JET_OFF = 4, 5
LOG_OFF, LOG_COUNT = 6, 5
LEAF_OFF, LEAF_COUNT = 11, 12
BLAST_OFF, BLAST_COUNT = 23, 8
CHILD_COUNT = 30

# MHZ1_ScreenEvent and loc_54CB0 camera coordinates
TRIGGER_PLAYER_X = 0x4100
ARENA_LOCK_X = 0x4298
ARENA_LOCK_Y = 0x710
ARENA_WRAP_X = 0x4400
ARENA_WRAP_PERIOD = 0x200
ARENA_EXPAND_X = 0x6000
BODY_FLASH_OFFSET, HEAD_FLASH_OFFSET = 22, 5

# arena phases (V.mhz_mb_arena)
ARENA_IDLE, ARENA_ACTIVE, ARENA_CLEAR = range(3)

# Obj_MHZMiniboss body states (MHZMiniboss_Index routines 2..$2E plus defeat)
(S_DESCEND, S_INTRO_BOB, S_FLY_START, S_FLY_ACROSS, S_BRAKE, S_WAIT_CAM, S_CHOP, S_CHOP_TURN,
 S_DROP_NEXT, S_DROP_FINAL, S_STUCK, S_TUMBLE_1, S_TUMBLE_2, S_BOOST_UP, S_ARC_FALL, S_RECOVER,
 S_KNUX_CHOP, S_HEADLESS_RECOIL, S_HEADLESS_RISE, S_HEADLESS_WAIT, S_KNUX_RISE, S_KNUX_PAUSE,
 S_KNUX_SWOOP, S_SWOOP_IN, S_DEFEAT, S_SPENT) = range(1, 27)

# detached head states (off_7584E routines 2..$A)
H_FALL, H_WAIT_LIFT, H_LIFT, H_HOVER, H_RETURN = range(1, 6)

# stage scalars shared between object scripts and Game camera/transition hooks
ARENA = V.mhz_mb_arena
TREE_ROW = V.mhz_mb_tree_row
SIGN_X = V.mhz_mb_sign_x
STUB_ROW = V.mhz_mb_stub_row
EXPAND = V.mhz_mb_expand
EXPAND_SPEED = V.mhz_mb_expand_speed
EXPAND_EXPECT = V.mhz_mb_expand_expect
REPEAT = V.mhz_mb_repeat

# object-local working scalars
ROW = V.mhz_mb_row
BODY_ROW = V.mhz_mb_body_row
STEP = V.mhz_mb_step
ANIM = V.mhz_mb_anim
LOGS = V.mhz_mb_logs
JETS_OFF = V.mhz_mb_jets_off
HEAD_BACK = V.mhz_mb_head_back
FLY5 = V.mhz_mb_fly5
SAVED_LOW_X = V.mhz_mb_saved_low_x
SAVED_Y = V.mhz_mb_saved_y
SWING_DIR = V.mhz_mb_swing_dir
SWING_COUNT = V.mhz_mb_swing_count
SWING_TURNED = V.mhz_mb_swing_turned
MUSIC = V.mhz_mb_music
BLAST_AGE = V.mhz_mb_blast_age
LEAF_CURSOR = V.mhz_mb_leaf_cursor
JET_IDX = V.mhz_mb_jet_idx
TMP_X = V.mhz_mb_tmp_x
TMP_Y = V.mhz_mb_tmp_y
TMP_D = V.mhz_mb_tmp_d
DRAW_SLOT = V.mhz_mb_draw_slot


def _tree_row(c):
    return next((n for n, row in enumerate(c['rows'], 1) if row['kind'] == TREE), 0)


def _init_row(row, placement, act, *, assets, **_):
    if placement['id'] == 128 and act == 1:
        row.update(range=2, active=0, visible=0)
    if row['kind'] != TREE:
        return
    if placement['label'] != 'Obj_MHZMinibossTree':
        raise ValueError(f"Unexpected Mushroom Hill miniboss tree label {placement['label']}")
    data = next(asset['minibossData'] for asset in assets if asset['kind'] == BODY and 'minibossData' in asset)
    row.update(frame=4, home_frame=4, active=1, visible=1, flip=1, flip_y=1, width=20, top=90, state=5,
               miniboss_data=data)


def _child_rows(row, placement, act, *, rows, **_):
    if row['kind'] != TREE:
        return
    tree = len(rows)
    base = {**row, 'active': 0, 'visible': 0, 'enemy': 0, 'flip': 1, 'flip_y': 1, 'parent': tree,
            'source': -1, 'state': 0, 'frame': 0, 'home_frame': 0, 'range': 0, 'subtype': 0}
    base.pop('miniboss_data', None)
    rows.append({**base, 'kind': BODY, 'width': 48, 'top': 40})
    for sub in (0, 2):
        rows.append({**base, 'kind': JET, 'subtype': sub, 'width': 12, 'top': 12})
    rows.append({**base, 'kind': HEAD, 'width': 8, 'top': 8})
    rows.append({**base, 'kind': JET, 'subtype': 4, 'width': 12, 'top': 12})
    for index in range(LOG_COUNT):
        rows.append({**base, 'kind': LOG, 'subtype': index, 'width': 20, 'top': 20})
    for index in range(LEAF_COUNT):
        rows.append({**base, 'kind': LEAF, 'subtype': index, 'width': 4, 'top': 4})
    for index in range(BLAST_COUNT):
        rows.append({**base, 'kind': EXPLOSION, 'subtype': index, 'width': 12, 'top': 12})


def _row(field):
    return get(field, ROW)


def _part(field, value):
    return put(field, value, ROW)


def _body(field):
    return get(field, BODY_ROW)


def _set_body(field, value):
    return put(field, value, BODY_ROW)


def _visible(row, on):
    return [put('active', on, row), put('visible', on, row)]


def _declarations(c):
    tree = _tree_row(c)
    if not tree:
        return []
    data = c['rows'][tree - 1].pop('miniboss_data')
    c['mhz_mb_meta'] = {
        'chopLen': len(data['chopFrames']),
        'chopTick': data['chopTick'],
        'stuckLen': len(data['stuckFrames']),
        'stuckShiftTick': data['stuckShiftTick'],
        'tumbleLen': len(data['tumbleFrames']),
        'recoilLen': len(data['recoilFrames']),
        'idleLen': len(data['idleFrames']),
        'headLen': len(data['headFrames']),
        'blastLen': len(data['blastFrames']),
    }
    lists = {
        'idle': data['idleFrames'],
        'chop': data['chopFrames'],
        'stuck': data['stuckFrames'],
        'stuck_sfx': data['stuckSfx'],
        'tumble': data['tumbleFrames'],
        'recoil': data['recoilFrames'],
        'head': data['headFrames'],
        'blast': data['blastFrames'],
        'jet0_dx': data['jet0Dx'],
        'jet0_dy': data['jet0Dy'],
        'jet1_dx': data['jet1Dx'],
        'jet1_dy': data['jet1Dy'],
        'jet_frame': data['jetFrame'],
        'jet_front': data['jetFront'],
        'log_dy': data['logDy'],
        'leaf_vx': data['leafVx'],
    }
    locals_ = ('row', 'body_row', 'step', 'anim', 'logs', 'jets_off', 'head_back', 'fly5', 'saved_low_x', 'saved_y',
               'swing_dir', 'swing_count', 'swing_turned', 'music', 'blast_age', 'leaf_cursor', 'jet_idx',
               'tmp_x', 'tmp_y', 'tmp_d', 'draw_slot')
    return [list_('mhz_mb_' + name, list(values)) for name, values in lists.items()] + [
        scalar('mhz_mb_' + name) for name in locals_]


def _reset_proc(tree):
    return procedure('mhz_reset_miniboss', [
        V.obj_boss_hp.set(0), ARENA.set(ARENA_IDLE), TREE_ROW.set(tree), BODY_ROW.set(tree + BODY_OFF),
        _set_body('contact_tick', -1),
        SIGN_X.set(0), STUB_ROW.set(0), EXPAND.set(0), EXPAND_SPEED.set(0), EXPAND_EXPECT.set(0), REPEAT.set(0),
        LOGS.set(5), ANIM.set(0), JETS_OFF.set(0), HEAD_BACK.set(0), FLY5.set(0),
        MUSIC.set(0), BLAST_AGE.set(-1), LEAF_CURSOR.set(0),
        put('x', get('home_x', tree), tree), put('y', get('home_y', tree), tree),
        put('state', 5, tree), put('frame', 4, tree), *_visible(tree, 1),
        ROW.set(tree + 1), repeat(CHILD_COUNT, [
            *_visible(ROW, 0), _part('state', 0), _part('timer', 0), _part('cooldown', 0),
            _part('is_target', 0), _part('frame', 0), _part('vx', 0), _part('vy', 0), ROW.change(1),
        ]),
    ], label='reset hey-ho arena')


def _swing_setup():
    return [_set_body('vy', -0.5), SWING_DIR.set(0)]


def _swing_proc():
    # Swing_UpAndDown with max $80 (0.5 px) and accel $10 (1/16 px/tick^2) in y-up coordinates
    return procedure('mhz_mb_swing', [
        SWING_TURNED.set(0),
        when(SWING_DIR.eq(0), [
            _set_body('vy', _body('vy') + 0.0625),
            when(~(_body('vy') < 0.5), [
                SWING_DIR.set(1), _set_body('vy', _body('vy') - 0.0625), SWING_TURNED.set(1),
            ]),
        ], else_=[
            _set_body('vy', _body('vy') - 0.0625),
            when(~(_body('vy') > -0.5), [
                SWING_DIR.set(0), _set_body('vy', _body('vy') + 0.0625), SWING_TURNED.set(1),
            ]),
        ]),
    ], label='bob hey-ho up and down')


def _wake_proc(tree):
    return procedure('mhz_wake_miniboss', [
        V.s3k_cam_max_y.set(cy(ARENA_LOCK_Y)), V.s3k_cam_min_y.set(cy(ARENA_LOCK_Y)),
        V.s3k_cam_min_x.set(V.camera_native_x), V.s3k_cam_max_x.set(cx(ARENA_LOCK_X)),
        # loc_75220 seeds the arena from the same running counter as the jets
        V.s3k_rng_seed.set(V.stage_ticks),
        ARENA.set(ARENA_ACTIVE), V.obj_boss_hp.set(6), V.obj_boss_started.set(1),
        BODY_ROW.set(tree + BODY_OFF), *_visible(BODY_ROW, 1),
        _set_body('x', floor(V.camera_native_x) + 0x70),
        _set_body('y', 0xE8 - floor(0 - V.camera_native_y)),
        _set_body('vx', 0), _set_body('vy', -1), _set_body('state', S_DESCEND),
        _set_body('timer', 0x97), _set_body('range', 6), _set_body('cooldown', 0),
        _set_body('frame', 0), _set_body('is_target', 1),
        LOGS.set(5), ANIM.set(0), JETS_OFF.set(0), HEAD_BACK.set(0), FLY5.set(0),
        BLAST_AGE.set(-1), LEAF_CURSOR.set(0),
        broadcast('boss_music_fade'), MUSIC.set(91),
    ], label='wake hey-ho miniboss',
       comment='Lock the vertical camera at $710, spawn Hey-Ho above the right edge, and fade into miniboss music.')


def _idle_anim(meta):
    return [ANIM.set(ANIM % meta['idleLen'] + 1), _set_body('frame', L.mhz_mb_idle[ANIM])]


# a word write to y_pos keeps the low word of the downward-positive coordinate
def _body_y_word(y):
    return _set_body('y', y - (0 - _body('y')) % 1)


def _start_fly_right():
    return [_set_body('state', S_FLY_START), _body_y_word(SAVED_Y),
            _set_body('vx', 4), _set_body('vy', 0), _set_body('timer', 0x1F)]


def _move_body():
    return [_set_body('x', _body('x') + _body('vx')), _set_body('y', _body('y') + _body('vy'))]


# render_sprites includes the left and top edges but excludes the right and bottom
def _native_visible(row, width, height):
    dx = floor(get('x', row)) - floor(V.camera_native_x)
    dy = floor(0 - get('y', row)) - floor(0 - V.camera_native_y)
    return all_(~(dx < -160 - width), dx < 160 + width, ~(dy < -112 - height), dy < 112 + height)


def _body_proc(c, tree):
    meta = c['mhz_mb_meta']
    interp = c['view']['interpolated']
    snap_body = [L.hfr_prev_tick.replace(tree + part, -1) for part in (BODY_OFF, JET0_OFF, JET1_OFF)] if interp else []
    is_knux = V.s3k_char.eq(2) if characters_live(c['view']) else (V.s3k_act < 0)
    # loc_75392 checks native render_flags bit 7 (320 px screen half-width 160 + width_pixels $48)
    on_native = _native_visible(BODY_ROW, 72, 64)
    move_grav = [_set_body('x', _body('x') + _body('vx')), _set_body('y', _body('y') + _body('vy')),
                 _set_body('vy', _body('vy') - 0x38 / 256)]
    return procedure('mhz_move_miniboss_body', [
        STEP.set(_body('state')),
        when((STEP < S_DEFEAT) & _body('cooldown').eq(0), [_set_body('is_target', 1)]),
        when(STEP.eq(S_DESCEND), [
            *_idle_anim(meta), *_move_body(), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [
                _set_body('state', S_INTRO_BOB), _set_body('vy', 0),
                SAVED_LOW_X.set(floor(_body('x')) % 256), SAVED_Y.set(_body('y')),
                SWING_COUNT.set(3), *_swing_setup(),
            ]),
        ]),
        when(STEP.eq(S_INTRO_BOB), [
            *_idle_anim(meta), call('mhz_mb_swing'),
            when(SWING_TURNED.eq(1), [SWING_COUNT.change(-1)]),
            when(SWING_TURNED.eq(1) & (SWING_COUNT < 0), _start_fly_right(),
                 else_=[_set_body('y', _body('y') + _body('vy'))]),
        ]),
        when(STEP.eq(S_FLY_START), [
            when(FLY5.eq(1), [_set_body('frame', 5)], else_=_idle_anim(meta)),
            *_move_body(), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [
                _set_body('state', S_FLY_ACROSS), _set_body('frame', 5), _set_body('timer', 0x4F),
                EXPAND.set(1), EXPAND_SPEED.set(0), EXPAND_EXPECT.set(V.s3k_cam_max_x),
            ]),
        ]),
        when(STEP.eq(S_FLY_ACROSS), [
            when(on_native, [
                *_move_body(), _set_body('timer', _body('timer') - 1),
                when(_body('timer') < 0, [
                    _set_body('state', S_BRAKE), _set_body('frame', 4), _set_body('x', _body('x') + 2),
                ]),
            ]),
        ]),
        when(STEP.eq(S_BRAKE), [
            _set_body('vx', _body('vx') - 0.125),
            when(_body('vx').eq(0), [
                _set_body('state', S_WAIT_CAM),
                _set_body('x', floor(_body('x') / 256) * 256 + SAVED_LOW_X), *_swing_setup(),
            ], else_=_move_body()),
        ]),
        when(STEP.eq(S_WAIT_CAM), [
            call('mhz_mb_swing'), *_move_body(),
            when((floor(_body('x')) + 160 - floor(V.camera_native_x)) % 65536 < 0x111, [
                _set_body('state', S_CHOP), ANIM.set(0),
            ]),
        ]),
        when(STEP.eq(S_CHOP), [
            call('mhz_mb_swing'), *_move_body(), ANIM.change(1),
            when(ANIM > meta['chopLen'], [_set_body('state', S_CHOP_TURN), ANIM.set(0)], else_=[
                _set_body('frame', L.mhz_mb_chop[ANIM]),
                when(ANIM.eq(meta['chopTick']), [LOGS.change(-1), broadcast('sfx_chop_tree')]),
            ]),
        ]),
        when(STEP.eq(S_CHOP_TURN), [
            call('mhz_mb_swing'),
            when(SWING_TURNED.eq(1), [
                _set_body('vy', -2),
                when(LOGS.eq(1), [_set_body('state', S_DROP_FINAL), _set_body('timer', 7)],
                     else_=[_set_body('state', S_DROP_NEXT), _set_body('timer', 0x0F)]),
            ], else_=[_set_body('y', _body('y') + _body('vy'))]),
        ]),
        when(STEP.eq(S_DROP_NEXT), [
            *_move_body(), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [_set_body('state', S_CHOP), ANIM.set(0), *_swing_setup()]),
        ]),
        when(STEP.eq(S_DROP_FINAL), [
            *_move_body(), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [
                ANIM.set(0),
                when(is_knux, [_set_body('state', S_KNUX_CHOP), *_swing_setup()],
                     else_=[_set_body('state', S_STUCK)]),
            ]),
        ]),
        when(STEP.eq(S_STUCK), [
            ANIM.change(1),
            when(ANIM > meta['stuckLen'], [
                _set_body('state', S_TUMBLE_1), JETS_OFF.set(1), ANIM.set(0),
                _set_body('vx', -4), _set_body('vy', 4), broadcast('sfx_chop_stuck'),
            ], else_=[
                _set_body('frame', L.mhz_mb_stuck[ANIM]),
                when(L.mhz_mb_stuck_sfx[ANIM].eq(1), [broadcast('sfx_chop_stuck')]),
                when(ANIM.eq(meta['stuckShiftTick']), [_set_body('x', _body('x') - 32), *snap_body]),
            ]),
        ]),
        when(STEP.eq(S_TUMBLE_1), [
            when(ANIM < meta['tumbleLen'], [ANIM.change(1), _set_body('frame', L.mhz_mb_tumble[ANIM])],
                 else_=[_set_body('frame', 6)]),
            *move_grav,
            when(_body('vy') < 0, [
                V.s3k_probe_x.set(_body('x')), V.s3k_probe_y.set(_body('y') - 24), object_tile_point(FLOOR),
                when(V.s3k_probe_solid, [_set_body('state', S_TUMBLE_2), _set_body('vx', -2), _set_body('vy', 3)]),
            ]),
        ]),
        when(STEP.eq(S_TUMBLE_2), [
            *move_grav,
            when(~(_body('vy') > -1), [
                _set_body('state', S_BOOST_UP), JETS_OFF.set(0),
                _set_body('vx', 1), _set_body('vy', 4), _set_body('timer', 0x10),
            ]),
        ]),
        when(STEP.eq(S_BOOST_UP), [
            *_move_body(), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [_set_body('state', S_ARC_FALL), JETS_OFF.set(1)]),
        ]),
        when(STEP.eq(S_ARC_FALL), [
            *move_grav,
            when(~(_body('vy') > 0) & ~(floor(0 - _body('y')) < 0 - SAVED_Y), [
                _set_body('state', S_RECOVER), _set_body('frame', 5), JETS_OFF.set(0),
                _set_body('y', SAVED_Y), _set_body('vy', 0), _set_body('vx', 4),
                _set_body('timer', 0x2A), ANIM.set(0), FLY5.set(1),
            ]),
        ]),
        when(STEP.eq(S_RECOVER), [
            *_move_body(), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, _start_fly_right()),
        ]),
        when(STEP.eq(S_KNUX_CHOP), [
            call('mhz_mb_swing'), *_move_body(), ANIM.change(1),
            _set_body('frame', L.mhz_mb_chop[ANIM]),
            when(ANIM.eq(meta['chopTick']), [
                _set_body('state', S_HEADLESS_RECOIL), _set_body('frame', 15), ANIM.set(0),
                LOGS.change(-1), call('mhz_spawn_miniboss_head'),
            ]),
        ]),
        when(STEP.eq(S_HEADLESS_RECOIL), [
            call('mhz_mb_swing'), *_move_body(), ANIM.change(1),
            when(ANIM > meta['recoilLen'], [
                _set_body('state', S_HEADLESS_RISE), _set_body('vy', 0.5), _set_body('timer', 0x3F), ANIM.set(0),
            ], else_=[_set_body('frame', L.mhz_mb_recoil[ANIM])]),
        ]),
        when(STEP.eq(S_HEADLESS_RISE), [
            *_move_body(), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [_set_body('state', S_HEADLESS_WAIT), *_swing_setup()]),
        ]),
        when(STEP.eq(S_HEADLESS_WAIT), [
            call('mhz_mb_swing'), *_move_body(),
            when(HEAD_BACK.eq(1), [
                _set_body('state', S_KNUX_RISE), _set_body('frame', 0), _set_body('vy', 2),
                ANIM.set(0), FLY5.set(0),
            ]),
        ]),
        when(STEP.eq(S_KNUX_RISE), [
            *_idle_anim(meta), *_move_body(),
            when(~(floor(0 - _body('y')) > floor(0 - V.camera_native_y) - 0x40), [
                _set_body('state', S_KNUX_PAUSE), _body_y_word(0x40 - floor(0 - V.camera_native_y)), _set_body('timer', 0x1F),
            ]),
        ]),
        when(STEP.eq(S_KNUX_PAUSE), [
            *_idle_anim(meta), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [
                _set_body('state', S_KNUX_SWOOP), _set_body('vx', -4), _set_body('vy', -7),
            ]),
        ]),
        when(STEP.eq(S_KNUX_SWOOP), [
            *_idle_anim(meta),
            when(~(_body('vy') + 0x48 / 256 > 7), [_set_body('vy', _body('vy') + 0x48 / 256)]),
            *_move_body(),
            when(~(floor(0 - _body('y')) > floor(0 - V.camera_native_y) - 0xF0), [
                _set_body('state', S_SWOOP_IN), _set_body('frame', 5),
                _set_body('x', floor(V.camera_native_x) - 0x70), _body_y_word(0xCC - floor(0 - V.camera_native_y)),
                *snap_body,
                _set_body('vx', 4), _set_body('vy', -4), _set_body('timer', 0x37),
                ANIM.set(0), FLY5.set(1), HEAD_BACK.set(0),
            ]),
        ]),
        when(STEP.eq(S_SWOOP_IN), [
            when(~(_body('vy') + 16 / 256 > 0), [_set_body('vy', _body('vy') + 16 / 256)]),
            *_move_body(), _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, _start_fly_right()),
        ]),
        when(STEP.eq(S_DEFEAT), [
            _set_body('timer', _body('timer') - 1),
            when(_body('timer') < 0, [
                _set_body('state', S_SPENT), *_visible(BODY_ROW, 0),
                ARENA.set(ARENA_CLEAR), call('s3k_act_clear'),
                # the game's transition pass still runs on this tick. Obj_EndSignControlWait starts next tick
                V.s3k_transition_ticks.set(-1),
            ]),
        ]),
    ], label='move hey-ho body',
       comment='Follows Obj_MHZMiniboss through intro hover, 512px chase, tree chops, stuck-axe or Knuckles headless branch, and defeat.')


def _spawn_leaf_proc(c, tree):
    # loc_759FC / sub_75C06: blow a leaf from the floor beneath an active body jet
    snap_leaf = [L.hfr_prev_tick.replace(ROW, -1)] if c['view']['interpolated'] else []
    return procedure('mhz_spawn_miniboss_leaf', [
        ROW.set(tree + LEAF_OFF + LEAF_CURSOR),
        LEAF_CURSOR.set((LEAF_CURSOR + 1) % LEAF_COUNT),
        TMP_D.set(floor((floor(0 - V.camera_native_y) + 0x70 - floor(0 - TMP_Y)) / 16) % 16),
        # random_number returns the old seed's high word above its new random word
        TMP_Y.set(floor(V.s3k_rng_seed / 65536) % 16),
        when((V.s3k_rng_seed % 65536).eq(0), [TMP_Y.set((RANDOM_RESEED >> 16) % 16)]),
        random_number(),
        TMP_X.set((L.mhz_mb_leaf_vx[TMP_D + 1] + V.s3k_rng_word % 512) / 256),
        _part('dx', -12 / 256),
        when((floor(V.s3k_rng_word / 2) % 2).eq(1), [TMP_X.set(0 - TMP_X), _part('dx', 12 / 256)]),
        _part('x', floor(get('x', JET_IDX))),
        _part('y', 0 - floor(0 - V.camera_native_y) - 0x3C),
        *snap_leaf,
        _part('vx', TMP_X), _part('vy', 0),
        _part('dy', (TMP_Y + 8) / 256),
        _part('state', 0), _part('frame', 0), *_visible(ROW, 1),
    ], label='kick up a forest leaf')


# the window ran before a newly lit jet became active. both players need it even on a dark display frame
def _light_jet(c, jet):
    return [
        put('active', 1, jet), put('visible', 1 - flicker(c['view'], V.stage_ticks), jet),
        when(L.obj_nearby.index_of(jet).eq(0), [L.obj_nearby.append(jet)]),
    ]


def _jets_proc(c, tree):
    # loc_757d6 checks the counter's low nibble for leaves independently of display rate
    leaf_tick = (V.stage_ticks % 16).eq(0)
    def one_jet(offset, dx_list, dy_list):
        jet = tree + offset
        base_frame = _body('frame') % 22 + 1
        return [
            put('x', floor(_body('x')) + dx_list[base_frame], jet),
            put('y', 0 - floor(0 - _body('y')) - dy_list[base_frame], jet),
            put('frame', L.mhz_mb_jet_frame[base_frame], jet),
            when((_body('state') < S_DEFEAT) & JETS_OFF.eq(0), [
                *_light_jet(c, jet),
                when(all_(leaf_tick, _native_visible(jet, 12, 12)), [
                    JET_IDX.set(jet), TMP_Y.set(get('y', jet)), call('mhz_spawn_miniboss_leaf'),
                ]),
            ], else_=_visible(jet, 0)),
        ]
    return procedure('mhz_update_miniboss_jets', [
        *one_jet(JET0_OFF, L.mhz_mb_jet0_dx, L.mhz_mb_jet0_dy),
        *one_jet(JET1_OFF, L.mhz_mb_jet1_dx, L.mhz_mb_jet1_dy),
    ], label='place hey-ho jet flames',
       comment='Jets burn on even game ticks and blow leaves every 16 ticks. Only the visible flicker follows the display rate.')


# loc_7588e and loc_75974 divide the magnitude first, then put the sign back on the 8.8 velocity
def _head_speed(distance, ticks):
    return floor(abs_(distance) * 256 / ticks) * (1 - 2 * (distance < 0)) / 256


def _head_procs(c, tree):
    head = tree + HEAD_OFF
    hjet = tree + HEAD_JET_OFF
    meta = c['mhz_mb_meta']
    spawn = procedure('mhz_spawn_miniboss_head', [
        ROW.set(head), *_visible(ROW, 1),
        _part('x', floor(_body('x'))), _part('y', 8 - floor(0 - _body('y'))),
        _part('vx', _head_speed(floor(V.player_x) - floor(_body('x')), 56)), _part('vy', 3),
        _part('state', H_FALL), _part('timer', 0), _part('range', 0), _part('dx', 0), _part('frame', 0),
        *_visible(hjet, 0),
    ], label='launch hey-ho detached head')

    tick = procedure('mhz_update_miniboss_head', [
        ROW.set(head),
        when(_row('active').eq(1), [
            when(_body('state') > S_SWOOP_IN, [*_visible(ROW, 0), *_visible(hjet, 0)], else_=[
                STEP.set(_row('state')),
                _part('dx', _row('dx') % meta['headLen'] + 1),
                _part('frame', L.mhz_mb_head[_row('dx')]),
                when(STEP.eq(H_FALL), [
                    _part('x', _row('x') + _row('vx')), _part('y', _row('y') + _row('vy')),
                    _part('vy', _row('vy') - 0x20 / 256),
                    when(~(_row('vy') > 0), [
                        V.s3k_probe_x.set(_row('x')), V.s3k_probe_y.set(_row('y') - 6), object_tile_point(FLOOR),
                        when(V.s3k_probe_solid, [
                            settle_on_floor(lambda: _row('y'), lambda y: _part('y', y), 6),
                            when(_row('range').eq(0), [
                                _part('range', 1), _part('vx', floor(_row('vx') * 128) / 256),
                                _part('vy', floor((0 - _row('vy')) * 128) / 256),
                            ], else_=[_part('state', H_WAIT_LIFT), _part('vx', 0), _part('vy', 0), _part('timer', 0x1F)]),
                        ]),
                    ]),
                ]),
                when(STEP.eq(H_WAIT_LIFT), [
                    _part('timer', _row('timer') - 1),
                    when(_row('timer') < 0, [
                        _part('state', H_LIFT), _part('vx', 0), _part('vy', 2), _part('timer', 0x1F),
                    ]),
                ]),
                when(STEP.eq(H_LIFT), [
                    _part('y', _row('y') + _row('vy')), _part('timer', _row('timer') - 1),
                    when(_row('timer') < 0, [_part('state', H_HOVER), _part('vy', 0), _part('timer', 0x1F)]),
                ]),
                when(STEP.eq(H_HOVER), [
                    _part('timer', _row('timer') - 1),
                    when(_row('timer') < 0, [
                        _part('state', H_RETURN), _part('vy', 3),
                        _part('vx', _head_speed(floor(_body('x')) - 6 - floor(_row('x')), 97)),
                    ]),
                ]),
                when(STEP.eq(H_RETURN), [
                    _part('vy', _row('vy') - 16 / 256),
                    _part('x', _row('x') + _row('vx')), _part('y', _row('y') + _row('vy')),
                    when(~(_row('vy') > 0) & ~(floor(0 - _row('y')) < floor(0 - _body('y')) - 8), [
                        HEAD_BACK.set(1), *_visible(ROW, 0), *_visible(hjet, 0),
                    ]),
                ]),
                # loc_759C0: head's own jet runs once H_LIFT starts until the head reattaches
                when(_row('active').eq(1) & (_row('state') > H_WAIT_LIFT), [
                    put('x', floor(_row('x')) + 1, hjet), put('y', 0 - floor(0 - _row('y')) - 19, hjet),
                    put('frame', 0, hjet), *_light_jet(c, hjet),
                ], else_=_visible(hjet, 0)),
            ]),
        ], else_=_visible(hjet, 0)),
    ], label='move hey-ho detached head')
    return [spawn, tick]


def _tree_and_logs_proc(c, tree):
    is_knux = V.s3k_char.eq(2) if characters_live(c['view']) else (V.s3k_act < 0)
    # Obj_MHZMinibossTree checks native render_flags bit 7 to regrow all 5 segments once offscreen
    tree_offscreen = ~_native_visible(tree, 20, 144)
    return procedure('mhz_update_miniboss_tree', [
        ROW.set(tree + LOG_OFF), repeat(LOG_COUNT, [
            when(_row('active').eq(1), [
                _part('timer', _row('timer') + 1), _part('frame', floor((_row('timer') + 1) / 2) % 8),
                when(_row('state').eq(1), [
                    _part('vy', _row('vy') - 0x20 / 256),
                    V.s3k_probe_x.set(_row('x')), V.s3k_probe_y.set(_row('y') - 24), object_tile_point(FLOOR),
                    when(V.s3k_probe_solid, [_part('vy', 0 - _row('vy'))]),
                ]),
                _part('x', _row('x') + _row('vx')), _part('y', _row('y') + _row('vy')),
                when(~on_screen(c, 64, 64, ROW), _visible(ROW, 0)),
            ]),
            ROW.change(1),
        ]),
        # loc_75ad4 only draws a new log, loc_75b34 takes over on its next tick
        when(all_(ARENA.eq(ARENA_ACTIVE), _body('state') < S_DEFEAT), [
            when(tree_offscreen, [LOGS.set(5)]),
            when(~get('state', tree).eq(LOGS), [
                put('state', LOGS, tree),
                when(LOGS > 0, [put('visible', 1, tree), put('frame', LOGS - 1, tree)],
                     else_=[put('visible', 0, tree)]),
                when(LOGS < 5, [
                    ROW.set(tree + LOG_OFF + LOGS), *_visible(ROW, 1),
                    _part('x', get('x', tree)), _part('y', get('y', tree) - L.mhz_mb_log_dy[LOGS + 1]),
                    _part('vy', 0), _part('timer', 0), _part('frame', 6),
                    random_number(),
                    when(all_(is_knux, (V.s3k_rng_word % 2).eq(1), LOGS > 0), [
                        _part('vx', -2), _part('state', 1),
                    ], else_=[_part('vx', -4), _part('state', 0)]),
                ]),
            ]),
        ]),
    ], label='update the arena tree and logs',
       comment='Regrows the 5-segment tree when it scrolls off the 320px view and tumbles each chopped log left.')


def _leaves_proc(c, tree):
    return procedure('mhz_update_miniboss_leaves', [
        ROW.set(tree + LEAF_OFF), repeat(LEAF_COUNT, [
            when(_row('active').eq(1), [
                when(_row('state').eq(0), [
                    TMP_X.set(_row('vx') + _row('dx')),
                    # loc_75a24 skips the velocity write for fast rightward leaves
                    when(TMP_X < 1, [
                        _part('vx', TMP_X),
                        when(TMP_X > -1, [_part('state', 1)]),
                    ]),
                ]),
                when(_row('state') < 2, [
                    when(_row('state').eq(0), [_part('vy', _row('vy') + _row('dy'))],
                         else_=[_part('vy', _row('vy') - 1 / 256)]),
                    when(~(_row('vy') > -0.5), [_part('state', 2)]),
                ]),
                _part('x', _row('x') + _row('vx')), _part('y', _row('y') + _row('vy')),
                when(~on_screen(c, 8, 8, ROW), _visible(ROW, 0)),
            ]),
            ROW.change(1),
        ]),
    ], label='drift the blown leaves')


def _blast_proc(c, tree):
    # CreateBossExp10: 31 explosions 3 ticks apart within +-32 px of the defeated boss
    blast_len = c['mhz_mb_meta']['blastLen']
    first = tree + BLAST_OFF
    slot = first + floor(BLAST_AGE / 3) % BLAST_COUNT
    snap_blast = [L.hfr_prev_tick.replace(slot, -1)] if c['view']['interpolated'] else []
    return procedure('mhz_miniboss_explosions', [
        ROW.set(first), repeat(BLAST_COUNT, [
            when(_row('active').eq(1), [
                _part('timer', _row('timer') + 1),
                when(_row('timer') > blast_len, _visible(ROW, 0),
                     else_=[_part('frame', L.mhz_mb_blast[_row('timer')])]),
            ]),
            ROW.change(1),
        ]),
        when((BLAST_AGE > -1) & (BLAST_AGE < 91) & (BLAST_AGE % 3).eq(0), [
            TMP_Y.set(floor(V.s3k_rng_seed / 65536) % 64 - 32),
            when((V.s3k_rng_seed % 65536).eq(0), [TMP_Y.set((RANDOM_RESEED >> 16) % 64 - 32)]),
            random_number(), *_visible(slot, 1), put('timer', 0, slot), put('frame', 0, slot),
            put('x', _body('x') + V.s3k_rng_word % 64 - 32, slot),
            put('y', _body('y') - TMP_Y, slot),
            *snap_blast,
            broadcast('sfx_boss_explosion'),
        ]),
        when(BLAST_AGE > -1, [
            BLAST_AGE.change(1),
            when(BLAST_AGE > 90 + blast_len, [BLAST_AGE.set(-1)]),
        ]),
    ], label='scatter hey-ho defeat explosions')


def _flash_proc(c, tree):
    # sub_75D80 / sub_75DF4: toggle 4 line-1 colours on even ticks of the 32-tick hit cooldown
    head = tree + HEAD_OFF
    dark = all_(_body('state') < S_DEFEAT, _body('cooldown') > 0,
                flicker(c['view'], _body('cooldown')).eq(0), ~V.opt_flash)
    return procedure('mhz_flash_miniboss_palette', [
        TMP_D.set(1 * dark),
        _set_body('frame', _body('frame') % BODY_FLASH_OFFSET + BODY_FLASH_OFFSET * TMP_D),
        when(get('active', head).eq(1), [
            put('frame', get('frame', head) % HEAD_FLASH_OFFSET + HEAD_FLASH_OFFSET * TMP_D, head),
        ]),
    ], label='flash hey-ho on hit')


def _layer_proc(c, tree):
    # order active miniboss parts back-to-front in obj_slots to match hardware sprite priorities
    half_w, half_h = c['view']['halfWidth'] + 80, c['view']['height'] / 2 + 120
    def place(row_expr):
        return [
            ROW.set(row_expr),
            # remove last tick's slot even when a live jet has just gone dark
            when(_row('active').eq(1), [
                DRAW_SLOT.set(L.obj_slots.index_of(ROW)),
                when(DRAW_SLOT > 0, [L.obj_slots.remove(DRAW_SLOT)]),
                when(all_(_row('visible').eq(1), abs_(_row('x') - V.camera_x) < half_w,
                          abs_(_row('y') - V.camera_y) < half_h),
                     [L.obj_slots.append(ROW)]),
            ]),
        ]
    def place_range(start, count):
        return [TMP_D.set(start), repeat(count, [*place(TMP_D), TMP_D.change(1)])]
    head = tree + HEAD_OFF
    jet_in_front = L.mhz_mb_jet_front[_body('frame') % BODY_FLASH_OFFSET + 1].eq(1)
    return procedure('mhz_layer_miniboss_parts', [
        *place(tree),
        *place_range(tree + LOG_OFF, LOG_COUNT),
        when(get('state', head) < H_RETURN, place(head)),
        when(~jet_in_front, [*place(tree + JET0_OFF), *place(tree + JET1_OFF)]),
        *place(tree + BODY_OFF),
        when(jet_in_front, [*place(tree + JET0_OFF), *place(tree + JET1_OFF)]),
        when(get('state', head).eq(H_RETURN), place(head)),
        *place(tree + HEAD_JET_OFF),
        *place_range(tree + LEAF_OFF, LEAF_COUNT),
        *place_range(tree + BLAST_OFF, BLAST_COUNT),
    ], label='layer hey-ho parts')


def _arena_proc(tree):
    trigger = all_(~(V.camera_native_y > cy(ARENA_LOCK_Y)), ~(V.camera_native_x < cx(ARENA_LOCK_X)))
    return procedure('mhz_update_miniboss', [
        when(MUSIC > 0, [MUSIC.change(-1), when(MUSIC.eq(0), [broadcast('boss_music_start')])]),
        # loc_75220 initializes and returns without stepping S_DESCEND on the wake tick
        when(ARENA.eq(ARENA_IDLE), [
            when(trigger, [call('mhz_wake_miniboss'), call('mhz_layer_miniboss_parts')]),
        ], else_=[
            # loc_759fc draws a new leaf at its spawn point until the next tick
            call('mhz_update_miniboss_leaves'),
            when(ARENA.eq(ARENA_ACTIVE), [
                call('mhz_move_miniboss_body'),
                call('mhz_update_miniboss_jets'),
                call('mhz_update_miniboss_head'),
                call('mhz_flash_miniboss_palette'),
            ]),
            call('mhz_update_miniboss_tree'),
            when(BLAST_AGE > -1, [call('mhz_miniboss_explosions')]),
            call('mhz_layer_miniboss_parts'),
        ]),
    ], label='update hey-ho arena')


def _strike(tree, *, bird=False):
    hit = [
        put('range', get('range') - 1), V.obj_boss_hp.change(-1), put('is_target', 0),
    ]
    defeated = get('range').eq(0)
    # both players read this tick's collision list. the next motion pass retires the jets and head
    defeat = [
        put('state', S_DEFEAT), put('timer', 0x3F), put('vx', 0), put('vy', 0),
        put('frame', get('frame') % BODY_FLASH_OFFSET),
        V.score.change(1000), V.obj_boss_defeated.set(1),
        SIGN_X.set(get('x')), BLAST_AGE.set(0),
    ]
    if bird:
        action = [*hit, when(defeated, defeat, else_=[broadcast('sfx_boss_hit')])]
    else:
        homing = V.hit_request.eq(tree + BODY_OFF) | V.homing_active
        hit.insert(0, when(homing, [V.obj_homing_hits.change(1)]))
        action = boss_hit(hit=hit, defeated=defeated, defeat=defeat)
    return [*action, when(get('range') > 0, [put('cooldown', 32), call('mhz_flash_miniboss_palette')])]


def bird_targets(c):
    tree = _tree_row(c)
    if not tree:
        return {}
    live = all_(V.obj_i.eq(tree + BODY_OFF), ARENA.eq(ARENA_ACTIVE), get('state') < S_DEFEAT,
                get('is_target').eq(1), get('range') > 0, V.obj_boss_hp > 0)
    return {BODY: {'vulnerable': live, 'hit': _strike(tree, bird=True)}}


# Touch_Width and Touch_Height include both edges and compare the two whole positions independently
def boss_touch(c, width, height):
    radius = source_radius(characters_live(c['view']))
    dx = floor(get('x')) - floor(V.player_x)
    dy = floor(0 - get('y')) - floor(0 - V.player_y) + radius - V.collision_radius
    return ~(abs_(dx) > width + 8) & ~(abs_(dy) > radius + height - 3)


def _contact(c):
    tree = _tree_row(c)
    if not tree:
        return []
    # touch_process returns after a boss hit. only that player's pass skips the remaining parts
    stamp = V.stage_ticks + V.s3k_contact_stamp
    struck = get('contact_tick', tree + BODY_OFF).eq(stamp)
    return [
        c['onKind'](BODY, [when(all_(get('state') < S_DEFEAT, get('cooldown').eq(0),
                                     boss_touch(c, 24, 24) | V.hit_request.eq(V.obj_i)), [
            when(c['attacking'](), [put('contact_tick', stamp), *_strike(tree)], else_=damage()),
        ])]),
        c['onKind'](JET, [when(all_((V.stage_ticks % 2).eq(0), ~struck, boss_touch(c, 12, 12)), [
            when(get('subtype').eq(4) | ~V.obj_shield.eq(5), damage()),
        ])]),
        c['onKind'](HEAD, [when(~struck & boss_touch(c, 8, 8), damage())]),
        c['onKind'](LOG, [when(~struck & boss_touch(c, 16, 16), damage())]),
    ]


def _procedures(c):
    tree = _tree_row(c)
    if not tree:
        return []
    return [
        _reset_proc(tree), _swing_proc(), _wake_proc(tree), _body_proc(c, tree),
        _spawn_leaf_proc(c, tree), _jets_proc(c, tree), *_head_procs(c, tree),
        _tree_and_logs_proc(c, tree), _leaves_proc(c, tree), _blast_proc(c, tree),
        _flash_proc(c, tree), _layer_proc(c, tree), _arena_proc(tree),
    ]


def _monitor_rows(c):
    return [n for n, row in enumerate(c['rows'], 1) if row['kind'] == 'monitor' and row.get('range') == 2]


_MONITORS = hidden_monitors(rows=_monitor_rows)


def _spin_sign(c):
    step = floor((get('subtype') + 1) / 2) % 12
    face = floor(step / 4)
    knux = V.s3k_char.eq(2) if characters_live(c['view']) else 0
    return [
        when((step % 4).eq(0), [put('frame', face + face.eq(2) + knux * (face < 2))],
             else_=[put('frame', 3 + step % 4)]),
        _MONITORS['falling'](c),
    ]


_SIGN = end_sign(prefix='mhz_mb', sign_x=lambda c: SIGN_X, apparent_act=True,
                 falling=_spin_sign, landed=_MONITORS['landed'])
_SIGN_OBJECTS = _SIGN['objects']


def _camera_proc(c):
    if not c['has'](1):
        return []
    chars = characters_live(c['view'])
    interp = c['view']['interpolated']
    hfr_scalars = ['camera_x', 'player_x', 'target_x', *(['s3k_p2_player_x'] if chars else [])]
    shift_active_children = when(TREE_ROW > 0, [
        V.mhz_mb_shift_row.set(TREE_ROW + 1),
        repeat(CHILD_COUNT, [
            when(L.obj_active[V.mhz_mb_shift_row].eq(1), [
                L.obj_x.replace(V.mhz_mb_shift_row, L.obj_x[V.mhz_mb_shift_row] - ARENA_WRAP_PERIOD),
                L.hfr_prev_x.replace(V.mhz_mb_shift_row, L.hfr_prev_x[V.mhz_mb_shift_row] - ARENA_WRAP_PERIOD)
                if interp else [],
            ]),
            V.mhz_mb_shift_row.change(1),
        ]),
    ])
    shift_sign = [
        when(V.s3k_transition_sign_row > 0, [
            when(L.obj_active[V.s3k_transition_sign_row].eq(1), [
                L.obj_x.replace(V.s3k_transition_sign_row, L.obj_x[V.s3k_transition_sign_row] - ARENA_WRAP_PERIOD),
                L.hfr_prev_x.replace(V.s3k_transition_sign_row,
                                     L.hfr_prev_x[V.s3k_transition_sign_row] - ARENA_WRAP_PERIOD) if interp else [],
            ]),
        ]),
        when(STUB_ROW > 0, [
            when(all_(L.obj_active[STUB_ROW].eq(1), L.obj_state[STUB_ROW].eq(11)), [
                L.obj_x.replace(STUB_ROW, L.obj_x[STUB_ROW] - ARENA_WRAP_PERIOD),
                L.hfr_prev_x.replace(STUB_ROW, L.hfr_prev_x[STUB_ROW] - ARENA_WRAP_PERIOD) if interp else [],
            ]),
        ]),
    ]
    return [procedure('mhz_arena_camera', [
        when(ARENA.eq(ARENA_IDLE), [
            when(~(V.player_x < TRIGGER_PLAYER_X), [
                V.s3k_cam_min_y.set(cy(ARENA_LOCK_Y)),
                when(V.s3k_cam_max_x > cx(ARENA_LOCK_X), [V.s3k_cam_max_x.set(cx(ARENA_LOCK_X))]),
            ], else_=[
                when(V.s3k_cam_min_y.eq(cy(ARENA_LOCK_Y)), [V.s3k_cam_min_y.set(cy(0xAA0))]),
            ]),
        ], else_=[
            REPEAT.set(0),
            # loc_75E1A: ease Camera_max_X_pos toward $6000 until another write (the 512px wrap) interrupts it
            when(EXPAND.eq(1), [
                when(~V.s3k_cam_max_x.eq(EXPAND_EXPECT), [EXPAND.set(0)], else_=[
                    EXPAND_SPEED.change(1),
                    V.s3k_cam_max_x.change(floor(EXPAND_SPEED / 4)),
                    when(~(V.s3k_cam_max_x < cx(ARENA_EXPAND_X)), [
                        V.s3k_cam_max_x.set(cx(ARENA_EXPAND_X)), EXPAND.set(0),
                    ], else_=[EXPAND_EXPECT.set(V.s3k_cam_max_x)]),
                ]),
            ]),
            # loc_54CB0: wrap players, birds, camera and active boss rows back 512px at $4400 and ratchet min_x forward
            when(~(V.camera_native_x < cx(ARENA_WRAP_X)), [
                REPEAT.set(ARENA_WRAP_PERIOD),
                shift_frame(-ARENA_WRAP_PERIOD, 0),
                shift_birds(-ARENA_WRAP_PERIOD, 0),
                [V['hfr_prev_' + name].change(-ARENA_WRAP_PERIOD) for name in hfr_scalars] if interp else [],
                V.s3k_cam_max_x.set(cx(ARENA_LOCK_X)),
                EXPAND.set(0),
                when(SIGN_X > 0, [SIGN_X.change(-ARENA_WRAP_PERIOD)]),
                shift_active_children,
                shift_sign,
            ]),
            V.s3k_cam_min_x.set(V.camera_native_x),
            when(V.camera_x > V.s3k_width_px - c['half'], [V.camera_x.set(V.s3k_width_px - c['half'])]),
        ]),
    ], label='run the miniboss arena camera',
       comment='Clamps the pre-arena ceiling at $4100, eases max X during the chase, wraps 512px at $4400, and ratchets min X forward.')]


def _camera_tick(c):
    return for_act(c['acts'], 1, [when(V.mode.eq('play') & V.s3k_dead.eq(0), [call('mhz_arena_camera')])])


def _play_tail(c):
    bound = for_act(c['acts'], 1, [when(ARENA > ARENA_IDLE, level_bound(bound_left(), bound_right()))])
    return [bound, *transition.handoff_play_tail(c)]


def _stage_state(c):
    return {
        'mhz_mb_arena': 0, 'mhz_mb_tree_row': 0, 'mhz_mb_sign_x': 0, 'mhz_mb_stub_row': 0,
        'mhz_mb_expand': 0, 'mhz_mb_expand_speed': 0, 'mhz_mb_expand_expect': 0,
        'mhz_mb_repeat': 0, 'mhz_mb_shift_row': 0,
        **transition.stage_state(c),
    }


def _stage_start(c):
    return [transition.HANDOFF.set(0), ARENA.set(ARENA_IDLE), STUB_ROW.set(0), EXPAND.set(0), REPEAT.set(0)]


def _tick(c):
    if not _tree_row(c):
        return []
    return for_act(c['acts'], 1, [when(V.mode.eq('play') & V.s3k_dead.eq(0), [call('mhz_update_miniboss')])])


def _restart(c):
    if not _tree_row(c):
        return []
    restart_act2 = when(V.s3k_act.eq(2), [
        V.s3k_cam_ease.set(0),
        when(transition.HANDOFF > 0, [
            V.s3k_act_shown.set(2), *act2_start_bounds(c['view']['halfWidth']),
        ]),
    ]) if c['both'] else []
    return [
        restart_act2,
        when(V.s3k_act.eq(1), [
            V.obj_boss_started.set(0), V.obj_boss_defeated.set(0),
            when(ARENA > ARENA_IDLE, [call('mhz_reset_miniboss'), call('camera_reset')],
                 else_=[call('mhz_reset_miniboss')]),
        ]),
        _MONITORS['reset'](c),
    ]


def _retained(row, rows):
    if row['kind'] == 'monitor':
        return row.get('range') == 2
    if row['kind'] == EXPLOSION:
        return bool(row.get('parent')) and rows[row['parent'] - 1]['kind'] == TREE
    return row['kind'] in (TREE, BODY, JET, HEAD, LOG, LEAF)


NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {
    'sfx_chop_tree': 'chop-tree',
    'sfx_chop_stuck': 'chop-stuck',
    'sfx_ground_slide': 'ground-slide',
    'sfx_signpost': 'signpost',
    'sfx_boss_hit': 'boss-hit',
    'sfx_boss_explosion': 'explode',
}

def _spawn_effect_tail(c):
    tail = _SIGN_OBJECTS['spawnEffectTail'](c)
    if not c['has'](1):
        return tail
    return [tail, when(V.obj_effect_type.eq(11), [STUB_ROW.set(V.obj_projectile_slot)])]


family = {
    **_SIGN_OBJECTS,
    'spawnEffectTail': _spawn_effect_tail,
    'kinds': {145: TREE, 146: BODY},
    'retained': _retained,
    'initRow': _init_row,
    'childRows': _child_rows,
    'homeResets': lambda c: when(c['rowIs']('monitor') & get('range').eq(2), _visible(V.obj_i, 0)),
    'declarationsAfterSprings': _declarations,
    'proceduresAfterContacts': _procedures,
    'afterWindow': _tick,
    'enemyContact': _contact,
    'resetTail': lambda c: [call('mhz_reset_miniboss')] if _tree_row(c) else [],
    'respawnTail': lambda c: [_SIGN_OBJECTS['respawnTail'](c), _restart(c), transition.HANDOFF.set(0)],
}

game = {
    'stageState': _stage_state,
    'stageStart': _stage_start,
    'cameraTick': _camera_tick,
    'playTail': _play_tail,
    'gameProcedures': lambda c: [*_camera_proc(c), *transition.handoff_procedures(c)],
    'actClear': _SIGN['game']['actClear'],
    'transitionSign': _SIGN['game']['transitionSign'],
    'resultsDone': transition.results_done,
    'transitionTail': transition.transition_tail,
    'actSwap': transition.act_swap,
    'apparentAct': True,
    'checkpointAct': True,
}
