# zones/launch-base/events/end.py
# run the two launch base endings through the shared results tally and level exit

from engine.core.tables import read_table
from engine.core.animate import RANDOM_RESEED, row, swing, swing_setup
from engine.core.blocks import L, V, broadcast, call, floor, procedure, repeat, when
from engine.player.characters import P2, characters_live
from engine.objects.rows import abs_, all_, get, put


(IDLE, SINK_WAIT, BEAM_RESULTS, CENTER_WAIT, CENTER_PLAYER, BLASTS, DEBRIS, EGG_WAIT, EGG_FALL, WATCH_EGG,
 CAPSULE_FLY, CAPSULE_OPEN, CAPSULE_RESULTS, WAIT_CAPSULE, KNUX_WALK, SHIP_DESCEND, SHIP_CROSS,
 SHIP_WAIT, SHIP_LEAVE, WAIT_IMPACT, RUN, GLIDE, DONE) = range(23)
PHASE, TIMER, WAS = V.lbz_final_end, V.lbz_final_wait, V.lbz_ending_step
PROPS, INDEX = V.lbz_ending_rows, V.lbz_ending_index
LEFT, TOP = V.camera_native_x - 160, 0 - V.camera_native_y - 112
SHIP, ROBO, CAPSULE, EGG = ('l2-egg-' + name for name in ('ship', 'egg-robo', 'capsule', 'falling-egg'))
BEAM = 'lbz-beam'
BUTTON, FAN, BLAST, RUBBLE, EGG_PIECE, ESCAPE_SHIP, HEAD, FLAME, BOMB, ANIMALS = 1, 2, 4, 6, 14, 21, 22, 23, 24, 25
DOOR = ANIMALS + 9
SMOKE, SPARK, GROUND_BLAST = DOOR + 5, DOOR + 13, DOOR + 14
P1_POSE, P2_POSE = GROUND_BLAST + 12, GROUND_BLAST + 13
GROUND_Y = read_table('zones/launch-base/assets/tables/events-end.json', 'GROUND_Y', tuple, 16)
PROP_KINDS = (CAPSULE,) * 4 + ('lbz-final-explosion',) * 2 + (EGG,) * 15 + (SHIP, ROBO, SHIP, BEAM) + (
    'animal-squirrel', 'animal-chicken') * 4 + ('animal-squirrel',) + (CAPSULE,) * 5 + (EGG,) * 9 + ('lbz-final-explosion',) * 12 + ('lbz-final-player',) * 2
EGG_LAYOUT = read_table('zones/launch-base/assets/tables/events-end.json', 'EGG_LAYOUT', tuple, 7)
END_STATE = dict.fromkeys(('lbz_final_end', 'lbz_final_wait', 'lbz_ending_step', 'lbz_ending_rows',
                           'lbz_ending_index', 'lbz_debris_count', 'lbz_capsule_departed', 'lbz_final_results_done',
                           'lbz_knux_arena_top', 'lbz_bomb_landed', 'lbz_egg_pose_ticks', 'lbz_glide_vy',
                           'lbz_ending_saved_plane', 'lbz_ending_sidekick', 'lbz_ground_blasts', 'lbz_beam_request'), 0)
EFFECTS = {}


def _slot(offset):
    return PROPS + offset


def _put(offset, field, value):
    return put(field, value, _slot(offset))


def _get(offset, field):
    return get(field, _slot(offset))


def _show(offset, x, y, frame=0):
    return [_put(offset, 'active', 1), _put(offset, 'visible', 1), _put(offset, 'x', x), _put(offset, 'y', y),
            _put(offset, 'frame', frame)]


def _hide(offset):
    return [_put(offset, 'active', 0), _put(offset, 'visible', 0)]


def _steer(axis):
    return [V.input_axis.set(axis), V.s3k_raw_input_axis.set(axis), V.s3k_held_right.set(V.input_axis > 0),
            V.s3k_held_left.set(V.input_axis < 0), when(~V.input_axis.eq(0), [V.facing.set(V.input_axis)])]


def _walk(target, tolerance, arrived):
    delta = target - V.player_x
    return when(V.grounded, [
        when(abs_(delta) < tolerance, [
            V.vx.set(0), V.ground_speed.set(0), *_steer(0), *arrived,
        ], else_=_steer(2 * (delta > 0) - 1)),
    ])


def _next(phase, wait=0):
    return [PHASE.set(phase), TIMER.set(wait)]


def start_final_results(capsule=False):
    return [PHASE.set(CAPSULE_RESULTS if capsule else BEAM_RESULTS), V.obj_boss_defeated.set(1), call('s3k_results_start')]


def finish_final_results(other_results):
    return when(PHASE.eq(BEAM_RESULTS) | PHASE.eq(CAPSULE_RESULTS), [
        V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), V.lbz_final_results_done.set(1),
        when(PHASE.eq(BEAM_RESULTS), [*_next(CENTER_WAIT, 31), broadcast('music_start')],
             else_=[PHASE.set(WAIT_CAPSULE)]),
    ], else_=other_results)


def _grounded():
    return all_(TIMER < 0, V.grounded, V.s3k_dead.eq(0), V.s3k_ring_hold.eq(0))


def _animate_blasts():
    timer = _get(INDEX, 'timer')
    return procedure('lbz_animate_ending_blasts', [
        INDEX.set(GROUND_BLAST), repeat(12, [
            when(_get(INDEX, 'active'), [
                _put(INDEX, 'frame', 5 - sum((timer > n for n in read_table('zones/launch-base/assets/tables/events-end.json', 'EXPLOSION_THRESHOLDS', tuple, 5)), 0)),
                _put(INDEX, 'timer', timer - 1), when(timer < 1, _hide(INDEX)),
            ]), INDEX.change(1),
        ]),
    ], label='animate the ending explosions')


def _blast_lines():
    emitter = BLAST + INDEX
    bit = GROUND_BLAST + (2 * floor((153 - TIMER) / 4) + INDEX) % 12
    return procedure('lbz_ending_blasts', [
        INDEX.set(0), repeat(2, [
            when(((153 - TIMER) % 4).eq(0), [
                when((V.s3k_rng_seed % 65536).eq(0), [V.s3k_rng_seed.set(RANDOM_RESEED)]),
                _put(bit, 'y', _get(emitter, 'y') + 16 - floor(V.s3k_rng_seed / 65536) % 32),
                call('s3k_random_number'),
                *_show(bit, _get(emitter, 'x') + V.s3k_rng_word % 32 - 16, _get(bit, 'y')), _put(bit, 'timer', 22),
            ]),
            when(TIMER > 87, [_put(emitter, 'x', _get(emitter, 'x') + 2 - 4 * INDEX)],
                 else_=[_put(emitter, 'y', _get(emitter, 'y') + 2)]), INDEX.change(1),
        ]),
        when(((153 - TIMER) % 4).eq(0), [broadcast('sfx_boss_explosion')]),
        when(TIMER.eq(0), [*_hide(BLAST), *_hide(BLAST + 1), V.lbz_debris_count.set(0), *_next(DEBRIS)]),
    ], label='run explosions along the platform')


def _drop_debris():
    count = V.lbz_debris_count
    bit = RUBBLE + (count % 8)
    return procedure('lbz_drop_egg_debris', [
        INDEX.set(RUBBLE), repeat(8, [
            when(_get(INDEX, 'active'), [
                _put(INDEX, 'y', _get(INDEX, 'y') + _get(INDEX, 'vy')), _put(INDEX, 'vy', _get(INDEX, 'vy') - 7 / 32),
                when(_get(INDEX, 'y') < 0 - TOP - 272, _hide(INDEX)),
            ]), INDEX.change(1),
        ]),
        when(WAS.eq(DEBRIS) & (TIMER < 0), [
            count.change(1), when(count.eq(8), [V.lbz_egg_detach.set(1)]),
            when(count < 24, [
                when((V.s3k_rng_seed % 65536).eq(0), [V.s3k_rng_seed.set(0x2A6D365B)]),
                _put(bit, 'x', LEFT + 32 + floor(V.s3k_rng_seed / 65536) % 256), call('s3k_random_number'),
                *_show(bit, _get(bit, 'x'), 32 - TOP, 7 + (V.s3k_rng_word % 8) % 5), _put(bit, 'vy', 0),
                TIMER.set(count + 4),
            ], else_=_next(EGG_WAIT, 383)),
        ]),
    ], label='drop fragments from the Death Egg',
       comment='The eighth fragment starts platform separation. The twenty-fourth count starts the long pause.')


def _egg_smoke():
    bit = SMOKE + floor(V.stage_ticks / 16) % 8
    age = 128 - _get(INDEX, 'timer')
    flip = floor(age / 4)
    # byte_73864: its first frame, then the ticks left as each later one starts
    spark, second, third = read_table('zones/launch-base/assets/tables/events-end.json', 'SPARK_STEPS', tuple, 3)
    return procedure('lbz_trail_falling_egg', [
        when((V.stage_ticks % 16).eq(0), [
            when((V.s3k_rng_seed % 65536).eq(0), [V.s3k_rng_seed.set(RANDOM_RESEED)]),
            _put(bit, 'y', _get(EGG_PIECE, 'y') + 16 - floor(V.s3k_rng_seed / 65536) % 32),
            call('s3k_random_number'),
            *_show(bit, _get(EGG_PIECE, 'x') + V.s3k_rng_word % 32 - 16, _get(bit, 'y'), 3),
            _put(bit, 'timer', 128), *_show(SPARK, _get(bit, 'x'), _get(bit, 'y'), 4), _put(SPARK, 'timer', 12),
        ]),
        INDEX.set(SMOKE), repeat(8, [
            when(_get(INDEX, 'active'), [
                _put(INDEX, 'y', _get(INDEX, 'y') + 0.25), _put(INDEX, 'flip', 1 - 2 * (flip % 2)),
                _put(INDEX, 'frame', 3 + 32 * (floor(flip / 2) % 2)),
                _put(INDEX, 'timer', _get(INDEX, 'timer') - 1), when(_get(INDEX, 'timer') < 1, _hide(INDEX)),
            ]), INDEX.change(1),
        ]),
        when(_get(SPARK, 'active'), [
            _put(SPARK, 'y', _get(SPARK, 'y') - 0.25), _put(SPARK, 'timer', _get(SPARK, 'timer') - 1),
            _put(SPARK, 'frame', spark + (_get(SPARK, 'timer') < second) + (_get(SPARK, 'timer') < third)),
            when(_get(SPARK, 'timer') < 1, _hide(SPARK)),
        ]),
    ], label='trail smoke behind the falling egg')


def _restore_partner(c):
    if not characters_live(c['view']):
        return []
    return [when(V.lbz_ending_sidekick, [
        when(V.s3k_character.eq(0), [V.s3k_sidekick.set(V.lbz_ending_sidekick)]), V.lbz_ending_sidekick.set(0),
    ])]


def _watch_poses(c):
    ticks = V.lbz_egg_pose_ticks
    frame = (ticks > 6) + (ticks > 12)
    tails = 3 * V.s3k_character.eq(2) if characters_live(c['view']) else 0
    poses = [*_show(P1_POSE, V.player_x, V.player_y + 8, tails + frame), _put(P1_POSE, 'flip', 1 - 2 * (ticks > 6))]
    if characters_live(c['view']):
        poses += [
            when(V.s3k_sidekick.eq(1) & P2.grounded & P2.s3k_dead.eq(0), [
                V.lbz_ending_sidekick.set(V.s3k_sidekick), V.s3k_sidekick.set(0),
            ]),
            when(V.lbz_ending_sidekick, [*_show(P2_POSE, P2.player_x, P2.player_y + 8, 3 + frame),
                                        _put(P2_POSE, 'flip', 1 - 2 * (ticks > 6))]),
        ]
    return poses


def _lower_ending(c):
    native_y = 0 - V.player_y - 8
    blast_at = read_table('zones/launch-base/assets/tables/events-end.json', 'BLAST_AT', tuple, 2)
    return procedure('lbz_watch_death_egg', [
        when(WAS.eq(SINK_WAIT) & _grounded(), start_final_results()),
        when(WAS.eq(CENTER_WAIT) & (TIMER < 0), [V.s3k_ctrl_locked.set(1), PHASE.set(CENTER_PLAYER)]),
        when(WAS.eq(CENTER_PLAYER), [_walk(LEFT + 160, 4, [
            V.facing.set(1), V.s3k_held_up.set(1), *_next(BLASTS, 154),
            *_show(BLAST, *blast_at), *_show(BLAST + 1, *blast_at),
            _put(BLAST, 'visible', 0), _put(BLAST + 1, 'visible', 0),
        ])]),
        when((WAS > CENTER_PLAYER) & (WAS < WATCH_EGG), [V.s3k_held_up.set(1)]),
        when(WAS.eq(BLASTS), [call('lbz_ending_blasts')]),
        when(WAS.eq(BLASTS) | WAS.eq(DEBRIS), [call('lbz_animate_ending_blasts')]),
        when(WAS.eq(DEBRIS) | WAS.eq(EGG_WAIT), [call('lbz_drop_egg_debris')]),
        when(WAS.eq(EGG_WAIT) & (TIMER < 0), [
            *_next(EGG_FALL), V.lbz_egg_pose_ticks.set(0), V.s3k_player_hold.set(1), *_watch_poses(c),
            [_show(EGG_PIECE + i, LEFT + 208 + x, 32 - TOP - y, frame + 32 * (i in (5, 6))) for i, (x, y, frame, _) in enumerate(EGG_LAYOUT)],
            [_put(EGG_PIECE + i, 'flip', -1) for i in (4, 6)],
            [_put(EGG_PIECE + i, 'flip_y', -1) for i in (5, 6)],
        ]),
        when(WAS.eq(EGG_FALL) | WAS.eq(WATCH_EGG), [
            call('lbz_trail_falling_egg'), V.lbz_egg_pose_ticks.change(1), *_watch_poses(c),
            when(all_(WAS.eq(EGG_FALL), V.lbz_egg_pose_ticks > 19, _get(EGG_PIECE, 'y') < 0 - TOP - 128), [
                V.lbz_egg_camera_rise.set(1), PHASE.set(WATCH_EGG),
            ]),
            [_put(EGG_PIECE + i, 'y', _get(EGG_PIECE + i, 'y') - speed / 256)
             for i, (_, _, _, speed) in enumerate(EGG_LAYOUT)],
        ]),
        when(WAS.eq(WATCH_EGG) & ~(native_y < TOP + 288), [call('lbz_leave_final_arena')]),
    ], label='watch the Death Egg fall')


def launch_capsule():
    capsule = row(_slot(0))
    return [*_next(CAPSULE_FLY), *_show(0, LEFT + 160, 64 - TOP, 32), _put(0, 'flip_y', -1),
            _put(0, 'vx', 1), _put(0, 'width', 32), _put(0, 'top', 24),
            _put(BUTTON, 'width', 16), _put(BUTTON, 'top', 5),
            [[_put(i, 'is_face', 1), _put(i, 'is_platform', 1)] for i in (0, BUTTON)], *swing_setup(capsule), V.obj_boss_started.set(0)]


def _open_capsule():
    pieces = read_table('zones/launch-base/assets/tables/events-end.json', 'CAPSULE_PIECES', tuple, 5)
    return procedure('lbz_open_flying_capsule', [*_next(CAPSULE_OPEN, 64), _put(0, 'frame', 33), broadcast('sfx_boss_explosion'),
            [_show(ANIMALS + i, _get(0, 'x') + x, _get(0, 'y') + 4, 2)
             for i, x in enumerate(read_table('zones/launch-base/assets/tables/events-end.json', 'CAPSULE_ANIMAL_X', tuple, 9))],
            [_put(ANIMALS + i, 'timer', i * 8) for i in range(9)],
            [_put(ANIMALS + i, 'range', _get(ANIMALS + i, 'x') - _get(0, 'x')) for i in range(9)],
            [_put(ANIMALS + i, 'vy', 0) for i in range(9)],
            [_put(ANIMALS + i, 'vx', 2 if x >= 0 else -2) for i, x in enumerate(read_table('zones/launch-base/assets/tables/events-end.json', 'CAPSULE_ANIMAL_X', tuple, 9))],
            [[_show(DOOR + i, _get(0, 'x') + x, _get(0, 'y') + 8, frame),
              _put(DOOR + i, 'vx', vx), _put(DOOR + i, 'vy', vy)] for i, (x, frame, vx, vy) in enumerate(pieces)]],
        label='open the flying capsule')


def capsule_contact(c):
    stamp = V.stage_ticks + V.s3k_contact_stamp if characters_live(c['view']) else V.stage_ticks
    underside = get('contact_face').eq(3) & get('contact_tick').eq(stamp)
    rising = ((V.vy > 0) | underside) & (V.rolling | V.s3k_jumping)
    if characters_live(c['view']):
        rising = ((V.vy > 0) | underside) & (V.rolling | V.s3k_jumping | V.s3k_char.eq(1) | V.s3k_p2_pass)
    return c['onKind'](CAPSULE, [when(all_(PHASE.eq(CAPSULE_FLY), V.obj_i.eq(_slot(BUTTON)), rising,
                                           abs_(V.obj_player_dx) < 26, abs_(V.obj_player_dy - 8) < 28),
                                       [call('lbz_open_flying_capsule')])])


def _floor_sensor(r, radius):
    return [V.lbz_ending_saved_plane.set(V.s3k_collision_plane), V.s3k_collision_plane.set(0),
            V.s3k_sensor_x.set(r.g('x')), V.s3k_sensor_y.set(r.g('y') - radius), V.s3k_sensor_min.set(-24),
            V.s3k_sensor_max.set(0), V.s3k_sensor_mask.set(1), V.s3k_sensor_direction.set(0), call('s3k_sensor'),
            V.s3k_collision_plane.set(V.lbz_ending_saved_plane)]


def _animals():
    r = row(_slot(INDEX))
    vx = r.g('vx') + (1 - 2 * (V.player_x < r.g('x'))) / 16
    target_y = V.player_y + 8 + 48 + 2 * (INDEX - ANIMALS)
    vy = r.g('vy') + (1 - 2 * (target_y < r.g('y'))) / 16
    return [INDEX.set(ANIMALS), repeat(9, [
        when(r.g('active'), [
            r.p('timer', r.g('timer') - 1), when(r.g('timer') < 0, [
                when(V.lbz_final_results_done, [r.p('x', r.g('x') - 2), r.p('flip', -1)], else_=[
                    when(~(abs_(vx) > 3), [r.p('vx', vx)]), when(~(abs_(vy) > 1), [r.p('vy', vy)]),
                    r.p('x', r.g('x') + r.g('vx')), r.p('y', r.g('y') + r.g('vy')),
                    r.p('flip', 1 - 2 * (r.g('vx') < 0)),
                ]),
                r.p('frame', 1 - floor(V.stage_ticks / 8) % 2),
                when(abs_(r.g('x') - V.camera_native_x) > 220, _hide(INDEX)),
            ], else_=[r.p('x', _get(0, 'x') + r.g('range')), r.p('y', _get(0, 'y') - 4)]),
        ]), INDEX.change(1),
    ]), INDEX.set(DOOR), repeat(5, [
        when(r.g('active'), [
            r.p('x', r.g('x') + r.g('vx')), r.p('y', r.g('y') + r.g('vy')), r.p('vy', r.g('vy') - 7 / 32),
            when(r.g('y') < 0 - TOP - 264, _hide(INDEX)),
        ]), INDEX.change(1),
    ])]


def _fly_capsule():
    r = row(_slot(0))
    turn = ((r.g('vx') > 0) & (r.g('x') > LEFT + 272)) | ((r.g('vx') < 0) & ~(r.g('x') > LEFT + 48))
    return procedure('lbz_fly_escape_capsule', [
        r.p('dx', r.g('x')), r.p('dy', r.g('y')),
        when(WAS.eq(CAPSULE_FLY), [
            when(turn, [r.p('vx', 0 - r.g('vx'))]), r.p('x', r.g('x') + r.g('vx')),
            r.p('y', r.g('y') + 0.25 - 0.5 * (r.g('y') > 0 - TOP - 64)),
        ], else_=[
            _animals(), when(~V.lbz_capsule_departed, [
                when(r.g('x') > LEFT - 96, [r.p('x', r.g('x') - 2)], else_=[
                    V.lbz_capsule_departed.set(1), [_hide(i) for i in range(4)],
                ]),
            ]),
        ]),
        when(~V.lbz_capsule_departed, [
            swing(r), r.p('y', r.g('y') + r.g('vy')),
            _show(BUTTON, r.g('x'), r.g('y') - 36 + 8 * ~WAS.eq(CAPSULE_FLY), 37), _put(BUTTON, 'flip_y', -1),
            [_show(FAN + i, r.g('x') + (2 * i - 1) * 20, r.g('y') + 36, 6 + V.stage_ticks % 4)
             for i in range(2)],
        ]),
        r.p('dx', r.g('x') - r.g('dx')), r.p('dy', r.g('y') - r.g('dy')),
        _put(BUTTON, 'dx', r.g('dx')), _put(BUTTON, 'dy', r.g('dy')),
        when(WAS.eq(CAPSULE_OPEN) & _grounded(), start_final_results(True)),
        when(all_(WAS.eq(WAIT_CAPSULE), V.lbz_final_results_done, V.lbz_capsule_departed), [
            V.s3k_ctrl_locked.set(1), PHASE.set(KNUX_WALK),
        ]),
    ], label='fly the capsule and release the animals')


def _falling_bomb():
    r = row(_slot(BOMB))
    return procedure('lbz_land_escape_bomb', [
        r.p('y', r.g('y') + r.g('vy')), r.p('vy', r.g('vy') - 7 / 32),
        when(r.g('vy') < 0, [
            *_floor_sensor(r, 16),
            when(V.s3k_sensor_found, [
                r.p('y', r.g('y') - V.s3k_sensor_distance),
                when(r.g('vy') > -1, [
                    V.lbz_bomb_landed.set(1), V.lbz_ground_blasts.set(127), *_hide(BOMB), broadcast('sfx_boss_explosion'),
                    V.s3k_cam_max_x.set(0x6000 + 160), V.s3k_cam_min_y.set(-0x1000 - 112),
                    V.s3k_cam_max_y.set(-112), V.s3k_boss_camera_lock.set(0),
                ], else_=[r.p('vy', 0 - r.g('vy') / 2)]),
            ]),
        ]),
    ], label='bounce the bomb on the arena floor')


def _ground_explosions():
    bursts = V.lbz_ground_blasts
    pos = floor((V.s3k_rng_word % 64) / 4)
    bit = GROUND_BLAST + bursts % 6
    return procedure('lbz_explode_launch_site', [
        when((bursts > 0) & (V.stage_ticks % 4).eq(0), [
            bursts.change(-1), call('s3k_random_number'),
            *_show(bit, 0x4310 + pos * 32, 0 - L.lbz_final_ground_y[pos + 1]),
            _put(bit, 'timer', 22), broadcast('sfx_boss_explosion'),
        ]),
    ], label='explode the ground along the escape route')


def _upper_ending():
    ship = row(_slot(ESCAPE_SHIP))
    return procedure('lbz_escape_with_knuckles', [
        _animals(), when(V.lbz_bomb_landed, [call('lbz_explode_launch_site'), call('lbz_animate_ending_blasts')]),
        when(WAS.eq(KNUX_WALK), [_walk(LEFT + 80, 8, [
            V.facing.set(-1), *_show(ESCAPE_SHIP, LEFT + 64, 64 - TOP, 5), PHASE.set(SHIP_DESCEND),
        ])]),
        when(WAS.eq(SHIP_DESCEND), [
            ship.p('y', ship.g('y') - 1), when(~(ship.g('y') > 0 - TOP - 64), [
                *swing_setup(ship), PHASE.set(SHIP_CROSS),
            ]),
        ]),
        when(WAS.eq(SHIP_CROSS) | WAS.eq(SHIP_LEAVE), [
            swing(ship), ship.p('y', ship.g('y') + ship.g('vy')),
            ship.p('x', ship.g('x') + 2 + 2 * WAS.eq(SHIP_LEAVE)),
            when(WAS.eq(SHIP_CROSS) & ~(ship.g('x') < LEFT + 160), [
                *_show(BOMB, ship.g('x'), ship.g('y') - 8, 22), _put(BOMB, 'vy', 0), *_next(SHIP_WAIT, 31),
            ]),
            when(WAS.eq(SHIP_LEAVE) & ~(ship.g('x') < LEFT + 448), [
                *_hide(ESCAPE_SHIP), *_hide(HEAD), *_hide(FLAME), PHASE.set(WAIT_IMPACT),
            ]),
        ]),
        when((WAS > KNUX_WALK) & (PHASE < WAIT_IMPACT), [
            V.s3k_held_up.set(1), V.facing.set(1 - 2 * (ship.g('x') < V.player_x)),
            *_show(HEAD, ship.g('x'), ship.g('y') + 28, floor(V.stage_ticks / 16) % 2),
            _put(HEAD, 'flip', -1), _put(ESCAPE_SHIP, 'flip', -1),
            when(WAS.eq(SHIP_CROSS) | WAS.eq(SHIP_LEAVE), _show(FLAME, ship.g('x') - 30, ship.g('y'), 6),
                 else_=_hide(FLAME)),
        ]),
        when(WAS.eq(SHIP_WAIT) & (TIMER < 0), [PHASE.set(SHIP_LEAVE)]),
        when(_get(BOMB, 'active'), [call('lbz_land_escape_bomb')]),
        when(WAS.eq(WAIT_IMPACT) & V.lbz_bomb_landed, [PHASE.set(RUN)]),
        when(WAS.eq(RUN), [
            *_steer(1), when(~(V.player_x < 0x4510), [
                *_next(GLIDE), V.s3k_player_hold.set(1), V.grounded.set(0), V.lbz_glide_vy.set(4),
                *_show(P1_POSE, V.player_x, V.player_y + 8, 11), _put(P1_POSE, 'flip', 1),
            ]),
        ]),
        when(WAS.eq(GLIDE), [
            V.player_x.change(2), V.player_y.change(V.lbz_glide_vy), V.lbz_glide_vy.change(-0.125),
            *_show(P1_POSE, V.player_x, V.player_y + 8, 11 + ((TIMER < -11) & (floor((0 - TIMER) / 11) % 2).eq(0))),
            when(~(0 - V.player_y - 8 < V.lbz_knux_arena_top + 512), [call('lbz_leave_final_arena')]),
        ]),
    ], label='escape the launch site',
       comment='The bomb releases the camera on its last bounce. The glide ends below the saved arena top.')


def _procedures(c):
    if not c['has'](2):
        return []
    return [_lower_ending(c), _animate_blasts(), _blast_lines(), _drop_debris(), _egg_smoke(), _ground_explosions(), _open_capsule(), _fly_capsule(), _upper_ending(), _falling_bomb(),
            procedure('lbz_tick_ending', [
                WAS.set(PHASE), TIMER.change(-1),
                when(WAS < CAPSULE_FLY, [call('lbz_watch_death_egg')], else_=[
                    when(WAS < KNUX_WALK, [call('lbz_fly_escape_capsule')], else_=[call('lbz_escape_with_knuckles')]),
                ]),
            ], label='advance the Launch Base ending'),
            procedure('lbz_leave_final_arena', [
                PHASE.set(DONE), *_hide(P1_POSE), *_hide(P2_POSE), *_restore_partner(c), V.s3k_player_hold.set(0), V.s3k_ctrl_locked.set(0),
                when(V.lbz_final_kill_off, [V.kill_y.set(V.lbz_final_prev_kill), V.lbz_final_kill_off.set(0)]),
                call('s3k_start_new_level'),
            ], label='leave for Mushroom Hill')]


def _partner(c, ordinary):
    if not c['has'](2):
        return ordinary
    # inside the engine's player swap these controls and movement fields belong to tails
    lower = (PHASE > IDLE) & (PHASE < CAPSULE_FLY)
    freeze = (PHASE > SINK_WAIT) & V.grounded
    return [when(lower, [
        [V['s3k_held_' + action].set(0) for action in ('left', 'right', 'jump', 'boost', 'up', 'down')],
        when(freeze, [V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.player_pose.set('idle'),
                      when(PHASE.eq(EGG_FALL) | PHASE.eq(WATCH_EGG), [
                          V.facing.set(1 - 2 * (V.lbz_egg_pose_ticks > 6)),
                      ])], else_=ordinary),
    ], else_=ordinary)]


game = {
    'stageState': lambda c: END_STATE if c['has'](2) else {},
    'gameProcedures': _procedures, 'sidekickMove': _partner,
    'viewShake': lambda c: [when((V.lbz_final_shake > 0) & V.opt_shake, [
        V.s3k_shake_y.change((2 * (V.lbz_final_shake % 2) - 1) * (1 + floor((V.lbz_final_shake - 1) / 4))),
        V.camera_y.change((2 * (V.lbz_final_shake % 2) - 1) * (1 + floor((V.lbz_final_shake - 1) / 4))),
    ])] if c['has'](2) else [],
    'resultsDone': lambda c, other: finish_final_results(other) if c['has'](2) else other,
}
