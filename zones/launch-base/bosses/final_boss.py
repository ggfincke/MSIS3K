# zones/launch-base/bosses/final_boss.py
# run beam rocket and big arms, their children, contacts and ending handoffs

from engine.core.tables import read_table
from engine.core.animate import RANDOM_RESEED, cx, cy, flicker, row
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, repeat, scalar, when
from engine.player.characters import characters_live
from engine.objects.rows import abs_, all_, damage, get, put
from engine.player.physics import boss_hit
from zones.launch_base.events import end
from zones.launch_base.bosses import end_boss
from zones.launch_base.world.sine import read_sine


# sub_733FC uses one column per gun pose; the trailing offset aliases the first two bytes of sub_734E4
GUN_FRAMES = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'GUN_FRAMES', tuple, 12)
GUN_DELAYS = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'GUN_DELAYS', tuple, 12)
# pose 11 reads past byte_734CE into the jsr (Random_Number).l that follows it
GUN_OFFSETS = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'GUN_OFFSETS', tuple, 12)
# beam rocket takes nine hits. the drop timer starts at $7F on the ship & 0 in the upper arena
BEAM_HP, BEAM_SHIP_DELAY = 9, 0x7F
# loc_74F24 selects a pass with (random & 6) >> 1. shift word_74F72's pixel offsets below the camera
# top into the same 8.8 units as word_74F7A's y velocities
ARMS_PASS_Y = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'ARMS_PASS_Y', tuple, 4)
ARMS_PASS_VY = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'ARMS_PASS_VY', tuple, 4)


# the bodies use native y-down until their positions are written into the engine's y-up rows
BEAM, ARMS, SHIP, ROBO = end.BEAM, 'lbz-big-arms', end.SHIP, end.ROBO
LEFT, TOP = end.LEFT, end.TOP
P, WAS, T, HURT = V.lbz_final_phase, V.lbz_final_step, V.lbz_boss_wait, V.lbz_boss_flash
X, Y, VX, VY = V.lbz_boss_x, V.lbz_boss_y, V.lbz_boss_vx, V.lbz_boss_vy
BASE, ROOT, PART, I = V.lbz_final_base, V.lbz_final_root, V.lbz_final_part, V.lbz_final_index
FACE, LOST, PATH = V.lbz_boss_facing, V.lbz_sections_lost, V.lbz_arms_path
COUNT, HELD, ANGLE = V.lbz_arms_passes, V.lbz_grabbed, V.lbz_arm_angle
HP = V.obj_boss_hp
(IDLE, LOCK, ARRIVE, TRAVEL, STUN, BREAK, DROP, SINK, LEAVE, INTRO, DESCEND, WAIT, PASS, PATROL,
 PAUSE, DIVE, BRAKE, REBOUND, LOW_WAIT, LOW, LIFT_WAIT, LIFT, GRAB_WAIT, CARRY, AIM, SLAM, IMPACT,
 RELEASE, RECOVER, FADE, DEPART, ENDING) = range(32)
# each group starts at its one-based row offset from the placed controller
LOWER, BIG, HEAD, ROBO_HEAD, PLATE, SECTION, GUN, LASER, BOOSTER, ORBIT, SHARD = 1, 2, 3, 4, 5, 6, 9, 13, 17, 19, 21
ARM, ARM_SHARD, TRAIL, SHIELDS, EXPLOSION, PROPS = 27, 36, 41, 57, 59, 60
PARTS = ((SHIP,) * 3 + (ROBO,) + (BEAM,) * (ARM - PLATE) + (ARMS,) * (TRAIL - ARM)
         + (BEAM,) * (EXPLOSION - TRAIL) + ('lbz-final-explosion',) + end.PROP_KINDS)
OFF, PILOT, HAZARD, GRAB = range(4)
NOT_PORTED, ACT_KINDS = {}, {}
EFFECTS = {'sfx_lbz_laser': 'laser', 'sfx_lbz_slam': 'boss-hit-floor'}
SAVED = ('min_x', 'max_x', 'min_y', 'max_y')
FLASH_OFFSET = 64
# lock-on data's LBZFinalBoss2_CircleLookup and LBZ2FinalBoss2_CircleLookup2
ARM_ARC = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'ARM_ARC', tuple, 64)
JOINT_ARC = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'JOINT_ARC', tuple, 64)


def _upper(row_data):
    return row_data['kind'] == SHIP and row_data.get('subtype') == 205 and not row_data.get('parent')


def _init(r, o, act, **_):
    if act == 2 and o['id'] == 205:
        r.update(subtype=205, active=0, visible=0, width=16, top=16)


def _children(r, _placement, act, *, rows, **_):
    if act != 2 or not _upper(r):
        return
    anchor = len(rows)
    for offset, kind in enumerate(PARTS, 1):
        rows.append({**r, 'kind': kind, 'subtype': offset, 'parent': anchor, 'source': -1})


def _base(c):
    return next((n for n, r in enumerate(c['rows'], 1) if _upper(r)), None)


def _arc(table):
    x, y = [], []
    for angle in range(256):
        quadrant, i = divmod(angle, 64)
        a, b = table[i], table[63 - i]
        dx, dy = ((a, b), (b, -a), (-a, -b), (-b, a))[quadrant]
        x.append(dx)
        y.append(dy)
    return x, y


def _layers(encounter):
    if encounter == 'beam':
        groups = ((0x280, (0, LOWER, HEAD, ROBO_HEAD, *range(BOOSTER, ORBIT), SHIELDS, SHIELDS + 1)),
                  (0x200, (*range(PLATE, GUN), *range(SHARD, ARM))), (0x180, range(GUN, LASER)),
                  (0x100, (*range(LASER, BOOSTER), *range(TRAIL, SHIELDS))), (0x300, (ORBIT,)),
                  (0x80, (EXPLOSION,)))
    elif encounter == 'arms':
        groups = ((0x300, (ARM + 1, ARM + 6)), (0x280, (BIG, ROBO_HEAD)), (0x200, (ARM, ORBIT + 1)),
                  (0x180, (ARM + 2, ARM + 3, ARM + 5, PROPS + end.P1_POSE)), (0x80, (ARM + 4, EXPLOSION)),
                  (0x100, range(ARM_SHARD, TRAIL)))
    else:
        groups = ((0x380, range(PROPS + end.EGG_PIECE, PROPS + end.ESCAPE_SHIP)),
                  (0x300, (*range(PROPS + end.RUBBLE, PROPS + end.EGG_PIECE), PROPS + end.BOMB,
                           *range(PROPS + end.SMOKE, PROPS + end.GROUND_BLAST))),
                  (0x280, (PROPS + end.ESCAPE_SHIP, PROPS + end.HEAD, PROPS + end.FLAME)),
                  (0x200, range(PROPS, PROPS + end.BLAST)),
                  (0x80, (*range(PROPS + end.BLAST, PROPS + end.RUBBLE),
                          *range(PROPS + end.ANIMALS, PROPS + end.SMOKE),
                          *range(PROPS + end.GROUND_BLAST, len(PARTS) + 1))))
    return [n for _, n in sorted(((p, n) for p, slots in groups for n in slots), reverse=True)]


def _layer_parts(c):
    cursor = V.lbz_draw_position
    def append_visible(name):
        layers = L['lbz_final_draw_' + name]
        return [I.set(1), repeat(layers.length, [
            PART.set(BASE + layers[I]),
            when(all_(get('active', PART), get('visible', PART),
                      abs_(get('x', PART) - V.camera_x) < c['view']['halfWidth'] + 80,
                      abs_(get('y', PART) - V.camera_y) < c['view']['height'] / 2 + 70), [L.obj_slots.append(PART)]),
            I.change(1),
        ])]
    return procedure('lbz_layer_final_parts', [
        cursor.set(L.obj_slots.length), repeat(cursor, [
            PART.set(L.obj_slots[cursor]), when(~(PART < BASE) & ~(PART > BASE + len(PARTS)), [L.obj_slots.remove(cursor)]),
            cursor.change(-1),
        ]),
        when(P < INTRO, append_visible('beam'), else_=[
            when(P < ENDING, append_visible('arms'), else_=append_visible('ending')),
        ]),
    ], label='layer the final actors',
       comment='Refresh the visible rows after their motion. Rear pieces draw first and the nearer pieces cover them.')


def _declarations(c):
    if not _base(c):
        return []
    arm_x, arm_y = _arc(ARM_ARC)
    joint_x, joint_y = _arc(JOINT_ARC)
    tables = {'draw_beam': _layers('beam'), 'draw_arms': _layers('arms'), 'draw_ending': _layers('ending'),
              'ground_y': end.GROUND_Y, 'sine': read_sine(), 'gun_frame': [f & 127 for f in GUN_FRAMES], 'gun_delay': GUN_DELAYS,
              'gun_x': [x for x, _ in GUN_OFFSETS], 'gun_y': [y for _, y in GUN_OFFSETS],
              'arm_x': arm_x, 'arm_y': arm_y, 'joint_x': joint_x, 'joint_y': joint_y,
              'pass_y': [y / 256 for y in ARMS_PASS_Y], 'pass_vy': [vy / 256 for vy in ARMS_PASS_VY]}
    names = ('final_phase', 'final_step', 'boss_wait', 'boss_flash', 'boss_x', 'boss_y', 'boss_vx', 'boss_vy',
             'final_base', 'final_root', 'final_part', 'final_index', 'boss_facing', 'sections_lost', 'arms_path',
             'arms_passes', 'grabbed', 'arm_angle', 'gun_ready', 'boss_resume', 'arms_accel', 'arm_x', 'arm_y',
             'gun_pose', 'final_music', 'boss_tint', 'final_shake', 'final_arena_locked', 'grab_grace',
             'final_prev_kill', 'final_kill_off', 'upper_lock_x', 'upper_lock_y', 'upper_from_right', 'upper_from_below', 'rocket_age', 'trail_row', 'return_music', 'draw_position')
    return [*(scalar('lbz_' + name) for name in names), *(scalar('lbz_final_saved_' + edge) for edge in SAVED),
            *(list_('lbz_final_' + key, list(values)) for key, values in tables.items())]


def _table(name, index):
    return L['lbz_final_' + name][index + 1]


def _phase(state, wait=0):
    return [P.set(state), T.set(wait)]


def _at(n):
    return BASE + n


def _shown(r, on):
    return [put('active', on, r), put('visible', on, r)]


def _place(r, x, y, frame, facing=1):
    return [*_shown(r, 1), put('x', x, r), put('y', 0 - y, r), put('frame', frame, r), put('flip', facing, r)]


def _part(n, x, y, frame, face=1):
    return _place(_at(n), x, y, frame, face)


def _hitbox(r, role, width, height):
    return [put('state', role, r), put('width', width, r), put('top', height, r), put('is_target', int(role == PILOT), r)]


def _clear_range(start, count):
    return [PART.set(_at(start)), repeat(count, [*_shown(PART, 0), put('state', OFF, PART),
                                                put('is_target', 0, PART), PART.change(1)])]


def _save_bounds():
    return [V['lbz_final_saved_' + e].set(V['s3k_cam_' + e]) for e in SAVED]


def _reset(c):
    return procedure('lbz_reset_final_boss', [
        when(V.lbz_final_kill_off & V.kill_y.eq(-1000000), [V.kill_y.set(V.lbz_final_prev_kill)]),
        when(P > IDLE, [V.s3k_boss_camera_lock.set(0), V.s3k_player_hold.set(0), V.s3k_ctrl_locked.set(0),
                        V.obj_boss_defeated.set(0), V.obj_boss_started.set(0), HP.set(0)]),
        *end._restore_partner(c), [V[name].set(0) for name in end.END_STATE], BASE.set(_base(c)), end.PROPS.set(_at(PROPS)),
        _clear_range(0, len(PARTS) + 1), _phase(IDLE), HURT.set(0), HELD.set(0), ROOT.set(0),
        V.lbz_final_music.set(0), V.lbz_return_music.set(0), V.lbz_final_shake.set(0), V.lbz_final_arena_locked.set(0),
        V.lbz_final_kill_off.set(0), V.lbz_grab_grace.set(0),
    ], label='reset the final arena')


def _start_beam(upper, x=None, engine_y=None):
    return [ROOT.set(BASE if upper else _at(LOWER)), X.set(get('origin_x', BASE) if upper else x),
            Y.set(0 - get('origin_y', BASE) if upper else 0 - engine_y), VX.set(0), VY.set(0), FACE.set(1),
            _phase(ARRIVE, 0 if upper else BEAM_SHIP_DELAY), HP.set(BEAM_HP), V.obj_boss_started.set(1),
            V.obj_boss_defeated.set(0), LOST.set(0), HURT.set(0), V.lbz_gun_ready.set(0), V.lbz_rocket_age.set(0),
            _place(ROOT, X, Y, 12), _hitbox(ROOT, PILOT, 24, 24),
            [put('timer', 0, _at(GUN + i)) for i in range(4)],
            [put('range', 8 * (i % 2), _at(GUN + i)) for i in range(4)],
            [] if upper else [broadcast('boss_music_fade'), V.lbz_final_music.set(91)]]


def _entrances():
    # Check_CameraInRange: inclusive word bounds on both axes
    left, right, top, bottom = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'UPPER_BOX', tuple, 4)
    lock_x, lock_top, lock_bottom = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'UPPER_LOCK', tuple, 3)
    upper = all_(~(LEFT < left), ~(LEFT > right), ~(TOP < top), ~(TOP > bottom))
    lock = [
        when(~V.lbz_upper_lock_x, [
            when((~V.lbz_upper_from_right & (LEFT < lock_x)) | (V.lbz_upper_from_right & (LEFT > lock_x)), [
                when(V.lbz_upper_from_right, [V.s3k_cam_max_x.set(V.camera_native_x)],
                     else_=[V.s3k_cam_min_x.set(V.camera_native_x)]),
            ], else_=[
                V.lbz_upper_lock_x.set(1), V.s3k_cam_min_x.set(cx(lock_x)), V.s3k_cam_max_x.set(cx(lock_x)),
            ]),
        ]),
        when(~V.lbz_upper_lock_y, [
            when((~V.lbz_upper_from_below & (TOP < lock_top)) | (V.lbz_upper_from_below & (TOP > lock_bottom)), [
                when(~V.lbz_upper_from_below, [V.s3k_cam_max_y.set(V.camera_native_y)]),
            ], else_=[
                V.lbz_upper_lock_y.set(1), V.s3k_cam_min_y.set(cy(lock_top)), V.s3k_cam_max_y.set(cy(lock_top)),
            ]),
        ]),
        when(all_(V.lbz_upper_lock_x, V.lbz_upper_lock_y, T < 0), _start_beam(True)),
    ]
    return procedure('lbz_enter_final_arena', [
        when(WAS.eq(IDLE), [
            when(V.lbz_beam_request, [end_boss.accept_beam_request(
                get('active', _at(LOWER)).eq(0), lambda x, y: _start_beam(False, x, y),
            )], else_=[
                when(upper, [*_save_bounds(), V.lbz_final_arena_locked.set(1), V.s3k_boss_camera_lock.set(1),
                             V.lbz_upper_lock_x.set(0), V.lbz_upper_lock_y.set(0), V.lbz_knux_arena_top.set(lock_top),
                             V.lbz_upper_from_right.set(LEFT > lock_x), V.lbz_upper_from_below.set(TOP > lock_top),
                             V.obj_boss_started.set(1), broadcast('boss_music_fade'), V.lbz_final_music.set(121),
                             *_phase(LOCK, 120)]),
            ]),
        ], else_=lock),
    ], label='enter the final arena',
       comment='The departing ship asks once for a new rocket. The upper camera gate changes its own row into one.')


def _beam_motion():
    edge = ((VY < 0) & ~(floor(Y) > TOP - 176)) | ((VY > 0) & ~(floor(Y) < TOP + 280))
    return procedure('lbz_move_beam_rocket', [
        when(WAS.eq(ARRIVE) & (T < 0), [P.set(TRAVEL), VY.set(-1)]),
        when(WAS.eq(TRAVEL), [
            when(edge, [when((HP < 3) | V.lbz_gun_ready, [
                when((V.s3k_rng_seed % 65536).eq(0), [V.s3k_rng_seed.set(RANDOM_RESEED)]),
                FACE.set(1 - 2 * (floor(V.s3k_rng_seed / 65536) % 2)), call('s3k_random_number'),
                X.set(LEFT + 160 + 112 * FACE), VY.set(2 * (VY < 0) - 1),
            ])], else_=[Y.change(VY)]),
        ]),
        when(WAS.eq(BREAK) & (T < 0), _phase(DROP, 4)),
        when(WAS.eq(DROP), [Y.change(8), when(T < 0, [P.set(STUN)])]),
        when((WAS > TRAVEL) & (WAS < SINK) & HURT.eq(0), [
            P.set(V.lbz_boss_resume), T.set(get('timer', ROOT)),
        ]),
        when(WAS.eq(LEAVE), [
            Y.change(-1), when(Y < TOP - 80, [*_shown(ROOT, 0), call('lbz_begin_big_arms')]),
        ]),
        when(WAS.eq(SINK), [
            Y.change(1), when(~(Y < TOP + 320), [
                *_shown(ROOT, 0), *_clear_range(HEAD, ARM - HEAD), P.set(ENDING), *end._next(end.SINK_WAIT, 63),
            ]),
        ]),
    ], label='move Beam Rocket between passes')


def _guns():
    gun, shot = row(_at(GUN + I)), row(_at(LASER + I))
    pose = V.lbz_gun_pose
    tier_y = Y + 8 + 40 * floor(I / 2) - 40 * (LOST - (P.eq(BREAK) | P.eq(DROP)))
    flip = 1 - 2 * (pose < 6)
    return procedure('lbz_rotate_rocket_guns', [
        I.set(0), repeat(4, [
            when(floor(I / 2) < LOST, _shown(_at(GUN + I), 0), else_=[
                gun.p('timer', gun.g('timer') - 1), pose.set(gun.g('range')),
                when(gun.g('timer') < 0, [
                    pose.set((pose + FACE) % 12), gun.p('range', pose), gun.p('timer', _table('gun_delay', pose)),
                    V.lbz_gun_ready.set(_table('gun_frame', pose).eq(4)),
                    when(V.lbz_gun_ready & flip.eq(FACE), [
                        shot.p('timer', 76), shot.p('vx', 0 - flip * 8), shot.p('state', OFF),
                        *_shown(_at(LASER + I), 1),
                    ]),
                ]),
                _part(GUN + I, X + _table('gun_x', pose), tier_y + _table('gun_y', pose),
                      _table('gun_frame', pose) + V.lbz_boss_tint, flip),
            ]),
            when(shot.g('active'), [
                shot.p('timer', shot.g('timer') - 1),
                when(shot.g('timer') > 0, [
                    when(floor(I / 2) < LOST, _shown(_at(LASER + I), 0), else_=[
                        shot.p('x', gun.g('x') - 8 * gun.g('flip')), shot.p('y', gun.g('y')),
                        shot.p('flip', gun.g('flip')), shot.p('frame', 15),
                        shot.p('visible', (shot.g('timer') % 2).eq(0)),
                        when(shot.g('timer') < 7, [shot.p('frame', 28 - shot.g('timer') + shot.g('timer').eq(6)), shot.p('visible', 1)]),
                    ]),
                ], else_=[
                    when(shot.g('timer').eq(0), [
                        shot.p('x', shot.g('x') + shot.g('vx') * 5.5), shot.p('frame', 17), shot.p('visible', 1),
                        *_hitbox(_at(LASER + I), HAZARD, 24, 4), broadcast('sfx_lbz_laser'),
                    ]),
                    shot.p('x', shot.g('x') + shot.g('vx')),
                    call('lbz_trail_laser'),
                    when(abs_(shot.g('x') - V.camera_native_x) > 380, _shown(_at(LASER + I), 0)),
                ]),
            ]), I.change(1),
        ]),
    ], label='turn the guns and fire charged beams')


def _trail_laser():
    shot = row(_at(LASER + I))
    tail = V.lbz_trail_row
    return procedure('lbz_trail_laser', [
        tail.set(_at(TRAIL) + 4 * I + V.stage_ticks % 4),
        when((V.s3k_rng_seed % 65536).eq(0), [V.s3k_rng_seed.set(RANDOM_RESEED)]),
        _place(tail, shot.g('x') + (24 + floor(V.s3k_rng_seed / 65536) % 8) * shot.g('flip'),
               0 - shot.g('y'), 28 + 3 * (V.stage_ticks % 2), shot.g('flip')),
        call('s3k_random_number'), put('timer', 3, tail),
    ], label='leave a short laser trail')


def _effects_tick():
    part = row(PART)
    return procedure('lbz_tick_final_effects', [
        PART.set(_at(TRAIL)), repeat(16, [
            when(part.g('active'), [
                part.p('timer', part.g('timer') - 1),
                when(part.g('timer') < 0, _shown(PART, 0),
                     else_=[when(part.g('timer') < 2, [part.p('frame', part.g('frame') + 1)])]),
            ]), PART.change(1),
        ]),
        PART.set(_at(EXPLOSION)), when(part.g('active'), [
            part.p('timer', part.g('timer') - 1),
            part.p('frame', 5 - sum((part.g('timer') > n for n in read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'EXPLOSION_THRESHOLDS', tuple, 5)), 0)),
            when(part.g('timer') < 1, _shown(PART, 0)),
        ]),
    ], label='animate the laser trails and explosions')


def _explode_at(x, y):
    return [_part(EXPLOSION, x, y, 0), put('timer', 22, _at(EXPLOSION)), broadcast('sfx_boss_explosion')]


def _beam_parts():
    return procedure('lbz_place_rocket_parts', [
        _place(ROOT, X, Y, 12, FACE),
        _part(PLATE, X, Y - 20, 2 + V.lbz_boss_tint, FACE),
        I.set(0), repeat(3, [
            when(I < LOST, _shown(_at(SECTION + I), 0), else_=[
                _part(SECTION + I, X, Y + 8 + 40 * I + 4 * I.eq(2) - 40 * LOST,
                      I.eq(2) + V.lbz_boss_tint, FACE), _hitbox(_at(SECTION + I), HAZARD, 32, 16),
            ]), I.change(1),
        ]),
        I.set(0), repeat(2, [
            _part(BOOSTER + I, X + 20 - 40 * I, Y + 140 - 40 * LOST, 9 + floor(V.stage_ticks / 3) % 3),
            _hitbox(_at(BOOSTER + I), HAZARD, 12, 16),
            I.change(1),
        ]),
        V.lbz_rocket_age.change(1),
        _part(ORBIT, X + _table('sine', V.lbz_rocket_age % 256) / 8,
              Y - 20 + _table('sine', V.lbz_rocket_age % 256 + 64) / 8,
              12 + abs_(2 - floor(V.lbz_rocket_age / 2) % 4) + V.lbz_boss_tint),
        _hitbox(_at(ORBIT), HAZARD, 8, 8),
        I.set(0), repeat(2, [
            when((HURT > 0) & (LOST > 0), [
                _part(SHIELDS + I, X - 16 * FACE + 32 * I * FACE, Y, 16 + 18 * I, FACE),
            ], else_=_shown(_at(SHIELDS + I), 0)), I.change(1),
        ]), call('lbz_rotate_rocket_guns'),
    ], label='assemble the rocket sections')


def _explode_section():
    drops = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'SECTION_DROPS', tuple, 6)
    pieces = []
    for i, (dx, dy, end_y, vx, vy, frame, end_frame) in enumerate(drops):
        n = _at(SHARD + i)
        blocks = [_place(n, X + dx, Y + 8 + dy + (4 + end_y - dy) * LOST.eq(2),
                         frame + (end_frame - frame) * LOST.eq(2)),
                  put('vx', vx, n), put('vy', vy, n), put('timer', 96, n)]
        pieces.append(blocks if i < 4 else when(LOST.eq(2), blocks))
    return procedure('lbz_break_rocket_section', [
        *pieces, *_explode_at(X, Y + 8), LOST.change(1),
    ], label='break off a rocket section')


def _fragments(kind, count):
    r = row(_at(kind + I))
    return [I.set(0), repeat(count, [
        when(r.g('active'), [
            r.p('x', r.g('x') + r.g('vx')), r.p('y', r.g('y') + r.g('vy')), r.p('vy', r.g('vy') - 7 / 32),
            r.p('timer', r.g('timer') - 1), when(r.g('timer') < 0, _shown(_at(kind + I), 0)),
        ]), I.change(1),
    ])]


def _begin_arms():
    return procedure('lbz_begin_big_arms', [
        *_clear_range(0, ARM), ROOT.set(_at(BIG)), X.set(LEFT + 160), Y.set(TOP - 80), VX.set(0), VY.set(0),
        FACE.set(1), COUNT.set(0), HELD.set(0), ANGLE.set(0), HURT.set(0), HP.set(8), _phase(INTRO, 89),
        V.lbz_final_prev_kill.set(V.kill_y), V.lbz_final_kill_off.set(1), V.kill_y.set(-1000000),
        V.obj_boss_defeated.set(0), _place(ROOT, X, Y, 5),
    ], label='bring in Big Arms')


def _patrol_start():
    return [VX.set(0 - 3 * FACE), call('s3k_random_number'), T.set(192 + V.s3k_rng_word % 128)]


def _choose_attack():
    return procedure('lbz_choose_arms_attack', [
        FACE.set(0 - FACE),
        when((floor(COUNT / 4) % 2).eq(1), [
            COUNT.set(0), P.set(PATROL), VY.set(0), Y.set(TOP + Y % 1), *_patrol_start(),
        ], else_=[
            COUNT.change(1), call('s3k_random_number'), PATH.set(floor((V.s3k_rng_word % 8) / 2)),
            X.set(LEFT + 160 + 264 * FACE), Y.set(TOP + _table('pass_y', PATH)), VX.set(0 - 3 * FACE),
            VY.set(_table('pass_vy', PATH)), V.lbz_arms_accel.set(8 / 256), *_phase(PASS, 175),
        ]),
    ], label='choose the next Big Arms attack',
       comment='Four ordinary passes lead to an overhead attack. A successful grab toggles bit 1 of that count.')


def _patrol(near, far):
    turn = ((VX < 0) & ~(floor(X) > LEFT + near)) | ((VX > 0) & ~(floor(X) < LEFT + far))
    return [when(turn, [FACE.set(0 - FACE), VX.set(0 - VX)]), X.change(VX), Y.change(VY)]


def _overhead():
    return procedure('lbz_arms_overhead', [
        when(WAS.eq(PATROL), [*_patrol(80, 240), when(T < 0, [*_phase(PAUSE, 31), VX.set(0)])]),
        when(WAS.eq(PAUSE) & (T < 0), [P.set(DIVE)]),
        when(WAS.eq(DIVE), [Y.change(VY), VY.change(0.125), when(floor(Y) > TOP + 192, [P.set(BRAKE)])]),
        when(WAS.eq(BRAKE), [VY.change(-0.5), Y.change(VY),
                              when((VY < 0) & ~(floor(Y) > TOP + 224), [P.set(REBOUND)])]),
        when(WAS.eq(REBOUND), [
            VY.change(0.25), Y.change(VY), when(~(VY < 0) & ~(floor(Y) < TOP + 208), [
                Y.set(TOP + 208 + Y % 1), VY.set(0), *_phase(LOW_WAIT, 31),
            ]),
        ]),
        when(WAS.eq(LOW_WAIT) & (T < 0), [P.set(LOW), *_patrol_start()]),
        when(WAS.eq(LOW), [*_patrol(48, 272), when(T < 0, _phase(LIFT_WAIT, 31))]),
        when(WAS.eq(LIFT_WAIT) & (T < 0), [P.set(LIFT), VY.set(-4)]),
        when(WAS.eq(LIFT), [X.change(VX), Y.change(VY), when(~(floor(Y) > TOP - 96), _phase(WAIT, 127))]),
    ], label='patrol, dive and lift away')


def _grab_attack():
    return procedure('lbz_slam_captured_player', [
        when(WAS.eq(GRAB_WAIT) & (T < 0), [
            P.set(CARRY), VY.set(-4), COUNT.change(2 - 4 * (floor(COUNT / 2) % 2)),
        ]),
        when(WAS.eq(CARRY), [X.change(VX), Y.change(VY), when(~(floor(Y) > TOP - 96), _phase(AIM, 63))]),
        when(WAS.eq(AIM) & (T < 0), [
            FACE.set(1 - 2 * ~(X > LEFT + 160)), X.set(LEFT + 160 + FACE * 64), ANGLE.set(0), P.set(SLAM),
        ]),
        when(WAS.eq(SLAM), [when(floor(Y) < TOP + 136, [Y.change(8)], else_=[
            *_phase(IMPACT, 3), V.lbz_final_shake.set(20), broadcast('sfx_lbz_slam'),
        ])]),
        when(WAS.eq(IMPACT), [Y.change(4), when(T < 0, _phase(RELEASE, 7))]),
        when(WAS.eq(RELEASE) & (T < 0), [
            HELD.set(0), V.s3k_player_hold.set(0), V.lbz_grab_grace.set(65),
            Y.change(-16), VX.set(4 * FACE), VY.set(-6), *_phase(RECOVER, 63),
            when(V.obj_invincibility_ticks > 0, [
                V.vx.set(0 - VX), V.vy.set(4), V.grounded.set(0), V.rolling.set(1), V.player_pose.set('jump'),
                broadcast('sfx_spring'),
            ], else_=damage(X)),
        ]),
        when(WAS.eq(RECOVER), [
            X.change(VX), Y.change(VY), VY.change(7 / 32), when(T < 0, _phase(WAIT, 127)),
        ]),
    ], label='carry and slam the captured player')


def _arms_motion():
    return procedure('lbz_move_big_arms', [
        when(WAS.eq(INTRO) & (T < 0), [P.set(DESCEND)]),
        when(WAS.eq(DESCEND), [Y.change(VY), VY.change(0.125), when(floor(Y) > TOP + 288, [
            VY.set(0), FACE.set(-1), *_phase(WAIT, 127), *_hitbox(ROOT, PILOT, 24, 24),
        ])]),
        when(WAS.eq(WAIT) & (T < 0), [call('lbz_choose_arms_attack')]),
        when(WAS.eq(PASS), [
            when(PATH.eq(1), [VY.change(-4 / 256)]),
            when(PATH.eq(2), [VY.change(V.lbz_arms_accel), when(VY.eq(0), [V.lbz_arms_accel.set(2 / 256)])]),
            when(PATH.eq(4), [Y.change(-4)]), X.change(VX), Y.change(VY), when(T < 0, _phase(WAIT, 127)),
        ]),
        when((WAS > PASS) & (WAS < GRAB_WAIT), [call('lbz_arms_overhead')]),
        when((WAS > LIFT) & (WAS < FADE), [call('lbz_slam_captured_player')]),
        when(WAS.eq(FADE) & (T < 0), [P.set(DEPART), broadcast('boss_music_fade'), V.lbz_return_music.set(121)]),
        when(WAS.eq(DEPART), [
            Y.change(-1), when(Y < TOP - 64, [*_shown(ROOT, 0), *_shown(_at(ROBO_HEAD), 0),
                                               *_shown(_at(ORBIT + 1), 0), P.set(ENDING), *end.launch_capsule()]),
        ]),
    ], label='move Big Arms through the arena')


def _arm_parts():
    ax, ay = V.lbz_arm_x, V.lbz_arm_y
    claw_open = floor(V.stage_ticks / 10) % 6
    # byte_75194: its lowest frame, the two steps one frame up, the step two up & the step three up
    shut, near, far, half, wide = read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'CLAW', tuple, 5)
    fingers = shut + (claw_open.eq(near) | claw_open.eq(far)) + 2 * claw_open.eq(half) + 3 * claw_open.eq(wide)
    permit = ((P > WAIT) & (P < DIVE)) | P.eq(LIFT) | P.eq(RECOVER) | (P.eq(WAIT) & (COUNT > 0))
    curl = floor(V.stage_ticks / 5) % 8
    pilot_frame = 5 + 3 * ((P > INTRO) & (P < FADE))
    return procedure('lbz_place_arms', [
        _place(ROOT, X, Y, pilot_frame, FACE),
        when(P.eq(FADE) | P.eq(DEPART), [_part(ORBIT + 1, X, Y + 16, 21, FACE)]),
        when((P > INTRO) & (P < FADE), [
            when((P < BRAKE) & ~HELD, [
                when((ay - (0 - V.player_y - 8) < -2) & (ANGLE < 0), [ANGLE.change(1)]),
                when((ay - (0 - V.player_y - 8) > 2) & (ANGLE > -48), [ANGLE.change(-1)]),
            ]),
            when(~(P.eq(IMPACT) | P.eq(RELEASE)), [
                ax.set(X + FACE * (20 + _table('arm_x', ANGLE % 256))),
                ay.set(Y - 6 + _table('arm_y', ANGLE % 256)),
            ]),
            _part(ARM, X + 12 * FACE, Y - 20, V.lbz_boss_tint, FACE),
            _part(ARM + 1, X, Y - 24, 1 + V.lbz_boss_tint, FACE),
            _part(ARM + 2, ax, ay, 2 + V.lbz_boss_tint, FACE),
            _part(ARM + 3, X + FACE * (24 + _table('joint_x', (ANGLE + 20) % 256)),
                  Y - 6 + _table('joint_y', (ANGLE + 20) % 256), 3 + V.lbz_boss_tint, FACE),
            [_part(ARM + 4 + i, ax - FACE * (42 + 32 * i - 8 * i * HELD), ay - 2,
                   fingers + 4 * i + V.lbz_boss_tint, FACE) for i in range(2)],
            when(HELD, [put('frame', 7 + V.lbz_boss_tint, _at(ARM + 4)),
                        put('frame', 11 + V.lbz_boss_tint, _at(ARM + 5))]),
            _part(ARM + 6, X + 56 * FACE, Y - 20, 12, FACE),
            _part(ARM + 7, X + 4 * FACE, Y - 52, 0), put('visible', 0, _at(ARM + 7)),
            _part(ARM + 8, ax - 64 * FACE, ay - 2, 0), put('visible', 0, _at(ARM + 8)),
            when(P > DESCEND, [
                _hitbox(_at(ARM + 2), HAZARD, 32, 16), _hitbox(_at(ARM + 6), HAZARD, 12, 12),
                _hitbox(_at(ARM + 7), HAZARD, 24, 4),
                put('state', GRAB * permit, _at(ARM + 8)),
            ]),
            when(HELD, [V.player_x.set(ax - 64 * FACE), V.player_y.set(0 - ay - 6),
                        *end._show(end.P1_POSE, V.player_x, V.player_y + 8, 10 - (4 - floor(curl / 2)) * (curl % 2)),
                        end._put(end.P1_POSE, 'flip', V.facing)],
                 else_=end._hide(end.P1_POSE)),
        ]),
    ], label='aim the arm and follow its hand',
       comment='The arm and elbow use separate quarter-circle tables. The invisible grab box follows the hand.')


def _beam_hit():
    return [
        when(~(abs_(VY * 2) > 8), [VY.set(VY * 2)]), V.lbz_boss_resume.set(P), put('timer', T, ROOT), HURT.set(32),
        when(HP.eq(5) | HP.eq(1), [call('lbz_break_rocket_section'), *_phase(BREAK, 15)], else_=[P.set(STUN)]),
    ]


def _defeat(c):
    upper = V.s3k_character.eq(3) if characters_live(c['view']) else HP < 0
    return [V.score.change(1000), _hitbox(ROOT, OFF, 0, 0), HURT.set(0),
            when(P < INTRO, [
                call('lbz_break_rocket_section'), *_clear_range(PLATE, SHARD - PLATE), *_clear_range(SHIELDS, 2),
                when(upper, [P.set(LEAVE)], else_=[P.set(SINK)]),
            ], else_=[
                *_phase(FADE, 63), V.obj_boss_defeated.set(1), HELD.set(0), V.s3k_player_hold.set(0), *end._hide(end.P1_POSE),
                *_clear_range(ARM, ARM_SHARD - ARM), *_explode_at(X, Y),
                [_part(ARM_SHARD + i, X + dx * FACE, Y + dy, 13 + i, FACE)
                 for i, (dx, dy) in enumerate(read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'ARMS_SHARD_OFFSETS', tuple, 5))],
                [put('vx', vx * FACE, _at(ARM_SHARD + i)) for i, vx in enumerate(read_table('zones/launch-base/assets/tables/bosses-final_boss.json', 'ARMS_SHARD_VX', tuple, 5))],
                [put('vy', 1 + (i >= 2), _at(ARM_SHARD + i)) for i in range(5)],
                [put('timer', 96, _at(ARM_SHARD + i)) for i in range(5)],
            ])]


def _boss_damage(c):
    hit = boss_hit(hit=[when(V.homing_active | V.hit_request.eq(ROOT), [V.obj_homing_hits.change(1)]),
                        put('is_target', 0, ROOT), HP.change(-1)], defeat=_defeat(c))
    return procedure('lbz_damage_final_boss', [
        hit, when(HP > 0, [
            when(P < INTRO, _beam_hit(), else_=[HURT.set(60), when(P.eq(PASS), [PATH.set(4)])]),
        ]),
    ], label='hit the final boss pilot')


def _contact(c):
    if not _base(c):
        return []
    vulnerable = (P > LOCK) & (P < SINK) | (P > DESCEND) & (P < FADE)
    pilot = c['onKind'](SHIP, [when(all_(V.obj_i.eq(ROOT), vulnerable, HURT.eq(0),
                                         abs_(V.obj_player_dx) < 32, abs_(V.obj_player_dy - 8) < 24 + V.collision_radius), [
        when(c['attacking'](), [call('lbz_damage_final_boss')], else_=damage()),
    ])])
    hit_body = all_(get('state').eq(HAZARD), abs_(V.obj_player_dx) < get('width') + 8,
                    abs_(V.obj_player_dy - 8) < get('top') + V.collision_radius)
    grab = all_(get('state').eq(GRAB), ~HELD, HURT.eq(0), V.s3k_dead.eq(0), V.s3k_ring_hold.eq(0), V.lbz_grab_grace.eq(0), V.invulnerable_ticks.eq(0),
                abs_(V.obj_player_dx) < 16, abs_(V.obj_player_dy - 8) < 16)
    if characters_live(c['view']):
        grab = grab & ~V.s3k_p2_pass
    return [pilot, c['onKind'](BEAM, [when((P < SINK) & hit_body, damage())]),
            c['onKind'](ARMS, [when((P > DESCEND) & (P < FADE), [
                when(hit_body & ~HELD & (HURT.eq(0) | ~V.obj_i.eq(_at(ARM + 2))), damage()),
                when(grab, [HELD.set(1), V.s3k_player_hold.set(1), V.vx.set(0), V.vy.set(0),
                            V.ground_speed.set(0), V.grounded.set(0), *end._show(end.P1_POSE, V.player_x, V.player_y + 8, 10),
                            *_phase(GRAB_WAIT, 64)]),
            ])]), end.capsule_contact(c)]


def _tick(c):
    pilot = _at(HEAD)
    # the profile with character selection chooses the egg robo only on knuckles' route
    if characters_live(c['view']):
        pilot = _at(HEAD) + V.s3k_character.eq(3)
    return procedure('lbz_final_boss_tick', [
        WAS.set(P), T.change(-1),
        when(V.lbz_final_music > 0, [V.lbz_final_music.change(-1), when(V.lbz_final_music.eq(0), [broadcast('boss_music_start')])]),
        when(HURT > 0, [HURT.change(-1), when(HURT.eq(0), [put('is_target', 1, ROOT)])]), when(V.lbz_final_shake > 0, [V.lbz_final_shake.change(-1)]),
        when(V.lbz_grab_grace > 0, [V.lbz_grab_grace.change(-1)]),
        when(V.lbz_return_music > 0, [V.lbz_return_music.change(-1), when(V.lbz_return_music.eq(0), [broadcast('music_start')])]),
        V.lbz_boss_tint.set(FLASH_OFFSET * ((HURT > 0) & flicker(c['view'], HURT).eq(0) & ~V.opt_flash)),
        when(WAS < ARRIVE, [call('lbz_enter_final_arena')]),
        when((WAS > LOCK) & (WAS < INTRO), [call('lbz_move_beam_rocket')]),
        when((WAS > LEAVE) & (WAS < ENDING), [call('lbz_move_big_arms')]),
        when((P > LOCK) & (P < SINK), [call('lbz_place_rocket_parts')]),
        when(P.eq(SINK) | P.eq(LEAVE), [_place(ROOT, X, Y, 5, FACE)]),
        when((P > LEAVE) & (P < ENDING), [call('lbz_place_arms')]),
        when((P > LOCK) & (P < ENDING), [
            _place(pilot, X, Y - 28, floor(V.stage_ticks / (6 + 10 * pilot.eq(_at(ROBO_HEAD)))) % 2, FACE),
            when(HURT > 0, [put('frame', 2, pilot)]),
            when(P.eq(SINK) | P.eq(LEAVE) | (P > RECOVER), [put('frame', 3, pilot)]),
            *_fragments(SHARD, 6), *_fragments(ARM_SHARD, 5), call('lbz_tick_final_effects'),
        ]),
        when(WAS.eq(ENDING) & (end.PHASE < end.DONE), [call('lbz_tick_ending')]),
        when(P > LOCK, [call('lbz_layer_final_parts')]),
    ], label='update the final encounter')


def _procedures(c):
    if not _base(c):
        return []
    return [
        _reset(c), _entrances(), _tick(c), _layer_parts(c), _beam_motion(), _beam_parts(), _guns(),
        _trail_laser(), _effects_tick(), _explode_section(), _begin_arms(), _arms_motion(), _choose_attack(),
        _overhead(), _grab_attack(), _arm_parts(), _boss_damage(c),
    ]


family = {
    'kinds': {202: SHIP, 204: SHIP, 205: SHIP}, 'initRow': _init, 'childRows': _children,
    'retained': lambda r, rows: _upper(r) or bool(r.get('parent') and _upper(rows[r['parent'] - 1])),
    'declarationsAfterSprings': _declarations, 'proceduresAfterContacts': _procedures, 'enemyContact': _contact,
    'afterWindow': lambda c: [when(V.s3k_act.eq(2) & V.s3k_dead.eq(0), [call('lbz_final_boss_tick')])] if _base(c) else [],
    'resetTail': lambda c: [call('lbz_reset_final_boss')] if _base(c) else [],
    'respawnTail': lambda c: [
        when(V.lbz_final_arena_locked, [V['s3k_cam_' + e].set(V['lbz_final_saved_' + e]) for e in SAVED]),
        call('lbz_reset_final_boss'),
    ] if _base(c) else [],
}
