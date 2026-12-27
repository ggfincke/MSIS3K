# zones/marble-garden/bosses/miniboss.py
# the act 1 miniboss (Obj_MGZMiniboss): its module, object fragments & arena game fragments

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import cx, cy, random_step
from engine.core.blocks import V, add, broadcast, call, floor, list_, math, procedure, repeat, scalar, when
from engine.objects.end_sign import song_fade
from engine.objects.rows import abs_, all_, any_, damage, get, item, near, put
from engine.player.physics import boss_hit
from zones.marble_garden.bosses.drill import drill_ceiling, drill_frame, drill_touch, shake_step, spin
from zones.marble_garden.objects.platforms import PieceFlight, spawn_piece

# the miniboss's camera: Camera_max_X_pos $2E00 & Camera_target_max_Y_pos $E10 through the centre transform, and the
# activation box word_56388
ARENA_X = cx(0x2e00)
ARENA_Y = cy(0xe10)
_LEFT, _RIGHT, _TOP, _BOTTOM = read_table('zones/marble-garden/assets/tables/bosses-miniboss.json', 'ACTIVE_BOX', tuple, 4)
ACTIVE_X = [cx(_LEFT), cx(_RIGHT)]
ACTIVE_Y = [cy(_BOTTOM), cy(_TOP)]
# Sonic_LevelBound holds the player between Camera_min_X + $10 & Camera_max_X + $128, the original screen's edges
BOUND_LEFT = 0xa0 - 0x10
BOUND_RIGHT = 0x128 - 0xa0
# word_564C4: where the flipped boss drills back down, from the original screen's left edge
DIVE_X = read_table('zones/marble-garden/assets/tables/bosses-miniboss.json', 'DIVE_X', list, 8)

# Swing_UpAndDown on a row's vy (original y-down px) w/ its direction bit in range, then MoveSprite2; Swing_Setup1 is
# a 0.75 px maximum & 1/16 acceleration that starts moving down (engine/core/animate.py swing_setup & swing are the y-up pair)
SWING_MAX = .75
SWING_ACCEL = .0625


def swing_setup():
    return [put('vy', SWING_MAX), put('range', 0)]


def swing_tick():
    return [
        when(get('range').eq(0), [
            put('vy', get('vy') - SWING_ACCEL),
            when(~(get('vy') > -SWING_MAX), [put('range', 1), put('vy', get('vy') + SWING_ACCEL)]),
        ], else_=[
            put('vy', get('vy') + SWING_ACCEL),
            when(~(get('vy') < SWING_MAX), [put('range', 0), put('vy', get('vy') - SWING_ACCEL)]),
        ]),
        put('y', get('y') - get('vy')),
    ]


# loc_565EC's spire ($84, hurt (4, $10)): a live pool piece the boss marked state 1 hurts
# * a plain y difference: the arena sits 200 px or more above act 1's wrap seam
def _spire_touch(c):
    z = c['z']
    piece_touched = all_(
        get('active', V.obj_j).eq(1),
        abs_(get('x', V.obj_j) - V.player_x) < 4 + 8,
        abs_(get('y', V.obj_j) - V.player_y) < 16 + 11,
    )
    return [
        V.obj_j.set(z['firstPiece']), repeat(z['pieceCount'], [
            when(get('state', V.obj_j).eq(1), [when(piece_touched, [*damage(get('x', V.obj_j))])]),
            V.obj_j.change(1),
        ]),
    ]


def _init_row(row, o=None, act=None, **_):
    if row['kind'] == 'mgz-miniboss':
        row['width'] = 40
        row['top'] = 16


def _retained(row, rows=None):
    return row['kind'] == 'mgz-miniboss'


# the marble garden object descriptor's miniboss family: the retained row c['z']['minibossRow'] (id 159, act 1), moved
# once a tick in mgz_boss_motion & hit in mgz_boss_contacts; no enemy, its is_target column turns on while it's out &
# alive. drill hurt boxes are computed, not rows; its rocks & spires fly in the piece pool
boss = {
    'kinds': {159: 'mgz-miniboss'},
    'initRow': _init_row,
    'retained': _retained,
    'afterWindow': lambda c: for_act(c['acts'], 1, [call('mgz_boss_motion')]),
    'afterContactsP2': lambda c: for_act(c['acts'], 1, [call('mgz_boss_contacts')]),
    'afterContacts': lambda c: for_act(c['acts'], 1, [call('mgz_boss_contacts')]),
}

# the miniboss's states (its row's state): 0 waiting for the camera, then routines r2-r$12, the defeat & after it
S = {'wait': 0, 'lock': 1, 'spinUp': 2, 'rise': 3, 'shake': 4, 'hidden': 5, 'dive': 6, 'drill': 7, 'climb': 8, 'bob': 9,
     'unflip': 10, 'defeat': 20, 'done': 21}

# RawAni_5673C's frames as the miniboss-defeat group's pieces (dx, dy, frame, vx, vy, turned
# frame), Obj_VelocityIndex w/ MoveSprite's gravity; turned = a 180-degree turn's y flip: two frames mirror each
# other, one is symmetric & the drill has no mirror so it turns w/ its spiral mirrored as the body's drills do
DEFEAT_PIECES = read_table('zones/marble-garden/assets/tables/bosses-miniboss.json', 'DEFEAT_PIECES', list, 5)


# a routine table: the routine or state the tick began in (step, recorded first) picks the one case that runs, so
# what a case sets first runs next tick, as the source's index jump does (Obj_Wait's N then lasts N + 1 ticks)
# detail: zones/marble-garden/docs/NOTES.md#routine_table
def routine_table(step, now, cases):
    return [step.set(now), *(when(condition, blocks) for condition, blocks in cases)]


def _state(s):
    return put('state', s)


def _timer(t):
    return put('timer', t)


def _tick():
    return put('timer', get('timer') - 1)


def _done():
    return get('timer') < 1


# the objects descriptor's `boss` slot: the miniboss's state after the engine's obj_boss_* vocabulary
# (engine/objects/kinds.py BOSS_STATE), the reset every respawn & begin_stage calls, then the miniboss's motion &
# contacts; hp is the miniboss's hit points each objects_reset starts w/, which act 2 keeps until the end boss sets its own
def create_mgz_boss(c):
    acts, has, z, attacking = c['acts'], c['has'], c['z'], c['attacking']
    row, hp = z['minibossRow'], 6
    # the random seed, a rock's frame, hurt flag & x, the ceiling probe's scratch, the arena camera's bounds, the boss
    # music's countdown & the state the motion's tick began in
    declarations = [scalar(id) for id in [
        'mgz_boss_seed', 'mgz_piece_frame', 'mgz_piece_hurt', 'mgz_piece_x', 'mgz_saved_plane', 'mgz_ceiling',
        'mgz_boss_cam_left', 'mgz_boss_cam_floor', 'mgz_boss_cam_ceiling', 'mgz_boss_music', 'mgz_boss_step',
    ]]
    if has(1):
        declarations += [list_('mgz_drill_spin', spin['frames']), list_('mgz_dive_x', DIVE_X)]
    reset = [V.obj_boss_controlled.set(0), V.obj_boss_capture_cooldown.set(0), V.mgz_boss_seed.set(1)]
    # an act 2 build keeps the slots w/ one statement each
    if not row:
        return {'declarations': declarations, 'hp': hp, 'procedures': [
            procedure('s3k_boss_reset', reset),
            procedure('mgz_boss_motion', [V.mgz_boss_music.set(0)]),
            procedure('mgz_boss_contacts', [V.mgz_boss_music.set(0)]),
        ]}

    home = {'state': 0, 'timer': 0, 'cooldown': 0, 'frame': 0, 'vx': 0, 'vy': 0, 'range': 0, 'flip_y': 1, 'visible': 1,
            'active': 1, 'is_target': 0}
    # a death restarts the level (loc_1257C Restart_level_flag; Level clears Object_RAM & Boss_flag, loc_1B6CA clears
    # Object_respawn_table), so the miniboss reloads at home w/ full hp even after its defeat, waiting for
    # Check_CameraInRange as the camera comes back to sonic at the star post
    boss_reset = procedure('s3k_boss_reset', [
        *reset,
        for_act(acts, 1, [
            when(V.s3k_boss_camera_lock, [V.s3k_boss_camera_lock.set(0), call('camera_reset')]),
            V.obj_boss_defeated.set(0), V.obj_boss_started.set(0), V.obj_boss_hp.set(6), V.obj_boss_phase.set(0),
            V.mgz_boss_music.set(0),
            put('x', get('home_x', row), row), put('y', get('home_y', row), row),
            *(put(name, value, row) for name, value in home.items()),
        ]),
    ])

    # the state the tick began in, which picks the motion's routine
    def was(state):
        return V.mgz_boss_step.eq(state)

    # Check_CameraInRange: the camera inside the activation box while the miniboss waits
    in_range = all_(
        was(S['wait']), get('active').eq(1),
        ~(V.camera_native_x < ACTIVE_X[0]), ~(V.camera_native_x > ACTIVE_X[1]),
        ~(V.camera_native_y < ACTIVE_Y[0]), ~(V.camera_native_y > ACTIVE_Y[1]),
    )
    # a random place along the original screen's dive spots
    dive_x = V.camera_native_x - 0xa0 + item('mgz_dive_x', floor(V.mgz_boss_seed / 2) % 8 + 1)
    defeat_blast = [
        V.obj_effect_type.set(5), call('s3k_spawn_effect'),
        when(V.obj_projectile_slot > 0, [
            put('x', get('x') + 28 * math('sin', get('timer') * 47), V.obj_projectile_slot),
            put('y', get('y') + 20 * math('cos', get('timer') * 71), V.obj_projectile_slot),
        ]),
        broadcast('sfx_boss_explosion'),
    ]
    # loc_565B2's pieces leave the body upright even while it hangs drills down (flip_y -1), so they sit on the wrong
    # side; adaptation (as Sonic 3 A.I.R.'s MoveAndFlipWithParent fix): a turned body mirrors each piece's dy & draws it
    # turned (DEFEAT_PIECES); vx & vy stay the source's
    fy = get('flip_y')

    # upright at fy 1, turned at fy -1: their midpoint plus half their difference times fy
    def by_turn(upright, turned_value):
        if upright == turned_value:
            return upright
        middle, half = (upright + turned_value) // 2, (upright - turned_value) // 2
        return half * fy if middle == 0 else middle + half * fy

    defeat_pieces = [
        spawn_piece(c, frame=by_turn(frame, turned_frame), x=get('x') + dx, y=get('y') + by_turn(dy, -dy),
                    flight=PieceFlight(vx=vx, vy=vy, gravity=0x38 / 256, lifetime=120, flip_y=fy))
        for dx, dy, frame, vx, vy, turned_frame in DEFEAT_PIECES
    ]
    # Obj_MGZMiniboss as a routine table (a state set this tick runs next tick); each routine's Obj_Wait ($2E + 1
    # ticks) counts down in timer
    motion = procedure('mgz_boss_motion', [
        V.obj_i.set(row),
        # Obj_Song_Fade_Transition (sonic3k.asm's 90 frames; s3.asm's 2*60): the level music fades & mus_Miniboss starts
        # 91 ticks later; the miniboss took the first free slot when it loaded, so the fade object's first free slot
        # follows it, sets $2E on the miniboss's own frame and counts from the next, as Obj_Wait does
        when(V.mgz_boss_music > 0, [
            V.mgz_boss_music.change(-1), when(V.mgz_boss_music.eq(0), [broadcast('boss_music_start')]),
        ]),
        *routine_table(V.mgz_boss_step, get('state'), [
            # Check_CameraInRange, then loc_56390: hp 6, the arena camera, the bob, the music
            (in_range, [
                V.obj_boss_started.set(1), V.obj_boss_hp.set(6), V.s3k_boss_camera_lock.set(1),
                song_fade(lambda t: V.mgz_boss_music.set(t), 90),
                V.mgz_boss_cam_left.set(V.camera_native_x), V.mgz_boss_cam_floor.set(V.camera_native_y),
                when(V.mgz_boss_cam_floor > ARENA_Y, [V.mgz_boss_cam_floor.set(ARENA_Y)]),
                V.mgz_boss_cam_ceiling.set(1e9),
                _state(S['lock']), _timer(0), swing_setup(),
            ]),
            # loc_563F0 & loc_541A2: bob until the camera holds the arena
            (was(S['lock']), [
                swing_tick(),
                when(V.mgz_boss_cam_ceiling.eq(ARENA_Y) & ~(V.camera_native_x < ARENA_X), [
                    _state(S['spinUp']), _timer(0),
                ]),
            ]),
            # loc_562BE: the spin-up while bobbing
            (was(S['spinUp']), [
                swing_tick(), put('timer', get('timer') + 1), put('frame', item('mgz_drill_spin', get('timer') + 1)),
                when(~(get('timer') < spin['end']), [_state(S['rise'])]),
            ]),
            # loc_562E6: rise 1 px a tick w/ the fast drill until the ceiling
            (was(S['rise']), [
                drill_frame(), put('y', get('y') + 1), drill_ceiling(),
                when(V.mgz_ceiling, [_state(S['shake']), _timer(128)]),
            ]),
            # loc_5631A: drill into the ceiling for $7F + 1 ticks, shaking, w/ rocks & spires
            (was(S['shake']), [
                drill_frame(), shake_step(c, spires=True), _tick(),
                when(_done(), [_state(S['hidden']), _timer(64), put('visible', 0)]),
            ]),
            # loc_56466: 64 ticks out of sight, then loc_5646A: upside down at a random place, $40 higher up
            (was(S['hidden']), [_tick(), when(_done(), [
                random_step('mgz_boss_seed'), put('x', dive_x),
                put('y', get('y') + 0x40), put('flip_y', -1), put('visible', 1), _state(S['dive']), _timer(128),
            ])]),
            # loc_564D4: drill back down through the ceiling, shaking
            (was(S['dive']), [
                drill_frame(), shake_step(c, down=True, spires=True), _tick(),
                when(_done(), [_state(S['drill']), _timer(48)]),
            ]),
            # loc_56530: drop 4 px a tick for 48 ticks
            (was(S['drill']), [
                drill_frame(), put('y', get('y') - 4), _tick(), when(_done(), [_state(S['climb']), _timer(64)]),
            ]),
            # loc_56552: climb 1 px a tick for 64 ticks
            (was(S['climb']), [
                drill_frame(), put('y', get('y') + 1), _tick(),
                when(_done(), [_state(S['bob']), _timer(64), swing_setup()]),
            ]),
            # loc_56578 & loc_5658C: bob 64 ticks, turn the drills up, bob 32 more, then rise again
            (any_(was(S['bob']), was(S['unflip'])), [
                swing_tick(), drill_frame(), _tick(),
                when(_done(), [when(was(S['bob']), [put('flip_y', 1), _state(S['unflip']), _timer(32)],
                                    else_=[_state(S['rise'])])]),
            ]),
            # loc_56880: boss explosions every 3 ticks while the body waits 64, then loc_565B2: the body breaks into
            # ChildObjDat_56900's five pieces & Obj_EndSignControl takes over (s3k_act_clear)
            (was(S['defeat']), [
                _tick(),
                when((get('timer') % 3).eq(0), defeat_blast),
                when(_done(), [
                    *defeat_pieces,
                    V.obj_i.set(row), put('visible', 0), _state(S['done']), call('s3k_act_clear'),
                ]),
            ]),
        ]),
        # homing may target the body while it is out & alive
        V.obj_boss_phase.set(get('state', row)),
        put('is_target', add(0, all_(V.obj_boss_started, ~V.obj_boss_defeated, get('visible', row).eq(1))), row),
    ])

    # sub_5682E & the standard boss touch: an attacking touch takes 1 hp & opens a 32-tick cooldown (the flash); any
    # other body touch hurts; the drills hurt whenever they are out
    out = all_(V.obj_boss_started, ~V.obj_boss_defeated, get('visible', row).eq(1))
    struck = get('cooldown').eq(0) & (near(40 + 8, 16 + 11) | V.hit_request.eq(row))
    contacts = procedure('mgz_boss_contacts', [
        when(out, [
            V.obj_i.set(row), call('s3k_object_delta'),
            when(struck, [
                # loc_56880: shake off, the timer stops (obj_boss_defeated), +1000, the explosions
                when(attacking(), boss_hit(
                    hit=[V.obj_boss_hp.change(-1), put('cooldown', 32)],
                    defeat=[
                        V.obj_boss_defeated.set(1), V.score.change(1000), put('cooldown', 0), _state(S['defeat']),
                        _timer(64), V.target_valid.set(0),
                    ],
                ), else_=damage()),
            ], else_=[when(drill_touch(get('flip_y')), damage())]),
        ]),
        # the spires are pool pieces, so an empty pool (mgz_piece_live 0) skips the 32-row loop
        when(all_(V.obj_boss_started, V.mgz_piece_live > 0, V.deaths.eq(V.deaths_before)), _spire_touch(c)),
    ])
    return {'declarations': declarations, 'hp': hp, 'procedures': [boss_reset, motion, contacts]}


# loc_541A2: the camera never scrolls back left & stops at x $2E00; its bottom bound eases up to y $E10, then the top
# comes down to it, holding drawn & native camera at ($2E00, $E10). adaptation: the original snaps a camera above $E10
# down once the bottom bound arrives; this one eases 2 px a tick
def _camera_lock(c):
    def box(x, y):
        return [
            when(x < V.mgz_boss_cam_left, [x.set(V.mgz_boss_cam_left)]), when(x > ARENA_X, [x.set(ARENA_X)]),
            when(y < V.mgz_boss_cam_floor, [y.set(V.mgz_boss_cam_floor)]),
            when(y > V.mgz_boss_cam_ceiling, [y.set(V.mgz_boss_cam_ceiling)]),
        ]

    return for_act(c['acts'], 1, [when(V.s3k_boss_camera_lock, [
        *box(V.camera_x, V.camera_y), *box(V.camera_native_x, V.camera_native_y),
    ])])


def _game_procedures(c):
    if not c['has'](1):
        return []
    return [procedure('mgz_boss_arena_tick', [
        when(V.s3k_boss_camera_lock & V.deaths.eq(V.deaths_before), [
            # Camera_min_X follows the (native) camera; Camera_max_Y eases to the target, then Camera_min_Y does from the
            # drawn camera, which sits over the native one
            when(V.camera_native_x > V.mgz_boss_cam_left, [V.mgz_boss_cam_left.set(V.camera_native_x)]),
            when(V.mgz_boss_cam_floor < ARENA_Y, [
                V.mgz_boss_cam_floor.change(2),
                when(V.mgz_boss_cam_floor > ARENA_Y, [V.mgz_boss_cam_floor.set(ARENA_Y)]),
            ], else_=[
                when(V.mgz_boss_cam_ceiling > ARENA_Y, [
                    when(V.mgz_boss_cam_ceiling > V.camera_y, [V.mgz_boss_cam_ceiling.set(V.camera_y)]),
                    V.mgz_boss_cam_ceiling.change(-2),
                    when(V.mgz_boss_cam_ceiling < ARENA_Y, [V.mgz_boss_cam_ceiling.set(ARENA_Y)]),
                ]),
            ]),
            # Sonic_LevelBound against the original screen's edges
            when(V.player_x < V.mgz_boss_cam_left - BOUND_LEFT, [
                V.player_x.set(V.mgz_boss_cam_left - BOUND_LEFT),
                when(V.vx < 0, [V.vx.set(0), V.ground_speed.set(0)]),
            ]),
            when(V.player_x > ARENA_X + BOUND_RIGHT, [
                V.player_x.set(ARENA_X + BOUND_RIGHT), when(V.vx > 0, [V.vx.set(0), V.ground_speed.set(0)]),
            ]),
        ]),
    ])]


# the miniboss's game fragments (game.py merges them), act 1 only
boss_game = {
    'cameraLock': _camera_lock,
    'gameProcedures': _game_procedures,
    'playTail': lambda c: for_act(c['acts'], 1, [call('mgz_boss_arena_tick')]),
}
