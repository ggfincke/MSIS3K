# zones/launch-base/bosses/end_boss.py
# move the occupied eggmobile and expose the cannon and ship encounter gates

from engine.core.tables import read_frames, read_table
from dataclasses import dataclass

from engine.core.acts import for_act
from engine.core.animate import animate_multi_delay, cx, cy, row, swing, swing_setup
from engine.core.blocks import L, V, add, broadcast, call, floor, list_, procedure, repeat, scalar, when
from engine.player.characters import MODE, P1, P2, characters_live
from engine.game import bound_left, bound_right, level_bound
from engine.objects.cutscene_knuckles import MUSIC_FADE
from engine.objects.rows import abs_, all_, damage, get, put, touch
from engine.objects.terrain import object_sensor
from engine.player.physics import boss_hit
from zones.launch_base.world.sine import read_sine


# byte_73F3A selects a row of word_73F64 on each shot, starting at index zero.
# entries are native (dx, dy, signed 8.8 vx, signed 8.8 vy).
SHOT_ORDER = read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'SHOT_ORDER', tuple, 8)
SHOT_LAUNCH = read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'SHOT_LAUNCH', tuple, 3)

# byte_666D2 advances past its initial pair on the first animation update
PUNCH_SCRIPT = (*read_frames('zones/launch-base/assets/tables/bosses-end_boss.json', 'PUNCH_FRAMES', 14), 0xF4)
PUNCH_ANIMATION = animate_multi_delay(PUNCH_SCRIPT, 0x20)

# word_629FA and word_62A9E in subtype order 0, 2, 4, 6
PILLAR_SWINGS = read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'PILLAR_SWINGS', tuple, 4)

# relative to the previous phase, each Obj_Wait callback runs on the decrement from zero to -1
IDLE, LIFT, CRUISE, PAUSE, APPROACH, PUNCH, RECOIL, RECOVER, SHAKE, CROSS, DEPART = range(11)
SHIP_ENTRY = V.lbz_ship_entry
HOVER_Y = V.lbz_ship_hover_y


@dataclass(frozen=True)
class ShipCues:
    """Object, sound and screen-event actions supplied by the adopting family."""

    signal_knuckles: list
    play_thump: list
    start_rise: list
    eject_player: list
    set_pose: list


def ship_declarations():
    return [scalar('lbz_ship_entry'), scalar('lbz_ship_hover_y')]


def cannon_in_range():
    """Read the native camera centre against word_738C6's inclusive left/top rectangle."""
    left, right, top, bottom = read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'CANNON_BOX', tuple, 4)
    return all_(~(V.camera_native_x < cx(left)), ~(V.camera_native_x > cx(right)),
                ~(V.camera_native_y > cy(top)), ~(V.camera_native_y < cy(bottom)))


def cannon_shot_order():
    return list_('lbz_cannon_shot_order', list(SHOT_ORDER))


def fire_cannon(body, ball, shot_index):
    """Initialize a reserved ball row at its source muzzle and advance the cannon's shot index."""
    cannon, shot = row(body), row(ball)
    launch = [shot.p('subtype', L.lbz_cannon_shot_order[shot_index % 8 + 1])]
    for subtype, (dx, dy, vx, vy) in enumerate(SHOT_LAUNCH):
        launch.append(when(shot.g('subtype').eq(subtype), [
            shot.p('x', floor(cannon.g('x')) + dx), shot.p('y', 0 - floor(0 - cannon.g('y')) - dy),
            shot.p('vx', vx / 256), shot.p('vy', -vy / 256),
        ]))
    return [*launch, shot.p('parent', body), shot.p('timer', 0xF), shot.p('frame', 5),
            shot.p('active', 1), shot.p('visible', 1), shot_index.set((shot_index + 1) % 8)]


def story_allowed():
    """Translate character_id 2 in CutsceneKnux_LBZ2 to the engine's player-mode enum."""
    return ~V.s3k_character.eq(MODE['knuckles'])


def story_pillar_rows(actor, actor_row):
    """Reserve the four ChildObjDat_66592 children behind the story actor."""
    pieces = []
    for index, (speed, acceleration) in enumerate(PILLAR_SWINGS):
        x, y = actor['x'] + 2, actor['y'] - 0x24 - index * 0x20
        pieces.append({**actor, 'kind': 'lbz-story-pillar-piece', 'parent': actor_row, 'subtype': index * 2,
                       'x': x, 'y': y, 'origin_x': x, 'origin_y': y, 'frame': 0, 'flip': 1,
                       'vx': speed / 256, 'vy': 0, 'range': acceleration / 256,
                       'timer': -1, 'state': 0, 'active': 0, 'visible': 0, 'enemy': 0})
    return pieces


def story_pillar_tick(piece, story, subtype, shaking, native_bg_delta, release_actor):
    """Wake on screen shake, swing through six crossings, then fall with the scenery."""
    r = row(piece)
    speed, acceleration = PILLAR_SWINGS[subtype // 2]
    left = floor(r.g('x')) < r.g('origin_x')
    oscillate = [
        r.p('y', r.g('y') - native_bg_delta),
        when(left, [r.p('vx', r.g('vx') + r.g('range'))],
             else_=[r.p('vx', r.g('vx') - r.g('range'))]),
        when(~r.g('state').eq(add(0, left)), [
            r.p('state', add(0, left)),
            when(r.g('timer').eq(3), [r.p('vx', 2 * speed / 256), r.p('range', 2 * acceleration / 256)]),
            r.p('timer', r.g('timer') - 1), when(r.g('timer').eq(0), release_actor),
        ]),
        *_move(r),
        row(story).p('x', floor(r.g('x'))) if subtype == 0 else [],
    ]
    fall = [r.p('y', r.g('y') - native_bg_delta), *_move(r), r.p('vy', r.g('vy') - 0x20 / 256)]
    return when(r.g('timer') < 0, [when(shaking, [r.p('timer', 6)])],
                else_=[when(r.g('timer') > 0, oscillate, else_=fall)])


def can_board(contact, object_control):
    """Consume the Touch_Special byte outside this condition, including rejected contacts."""
    return all_(~contact.eq(0), ~contact.eq(2), object_control.eq(0))


def board_ship(ship):
    """Start lift on an accepted contact. The caller locks the player and sets the first pose."""
    r = row(ship)
    return [r.p('vy', 1), r.p('vx', 0), r.p('timer', 0x3F), r.p('state', LIFT)]


def _move(r):
    return [r.p('x', r.g('x') + r.g('vx')), r.p('y', r.g('y') + r.g('vy'))]


def _seat_player(r):
    # sub_8D506 replaces only the passenger's integer position words
    return [V.player_x.set(floor(r.g('x')) - 4 + V.player_x % 1),
            V.player_y.set(0x12 - floor(0 - r.g('y')) - (0 - V.player_y) % 1)]


def _after_wait(r, then):
    return [r.p('timer', r.g('timer') - 1), when(r.g('timer') < 0, then)]


def _sail(r):
    return [swing(r), *_move(r), *_seat_player(r)]


def _fly_to_knuckles(r, story_x, cues):
    # loc_8D3AC compares the unsigned word difference after moving the ship
    gap = (floor(story_x) - floor(r.g('x'))) % 65536
    return [
        when(SHIP_ENTRY.eq(LIFT), [*_move(r), *_seat_player(r), *_after_wait(r, [
            HOVER_Y.set(floor(0 - r.g('y'))), r.p('vx', 1), *swing_setup(r),
            r.p('timer', 0x1DF), r.p('state', CRUISE),
        ])]),
        when(SHIP_ENTRY.eq(CRUISE), [*_sail(r), *_after_wait(r, [
            r.p('vx', 0), r.p('timer', 0x3F), r.p('state', PAUSE),
        ])]),
        when(SHIP_ENTRY.eq(PAUSE), [*_sail(r), *_after_wait(r, [r.p('vx', 1), r.p('state', APPROACH)])]),
        when(SHIP_ENTRY.eq(APPROACH), [*_sail(r), when(gap < 0x50, [
            *cues.signal_knuckles, r.p('timer', 0x1F), r.p('state', PUNCH),
        ])]),
    ]


def _ride_past_knuckles(r, cues):
    # MoveSprite_LightGravity integrates the old speed first and tests the updated speed on return
    landed = ~(r.g('vy') > 0) & ~(floor(0 - r.g('y')) < HOVER_Y)
    return [
        when(SHIP_ENTRY.eq(PUNCH), [*_sail(r), *_after_wait(r, [
            r.p('vx', -2), r.p('vy', 2), r.p('state', RECOIL), *cues.play_thump,
        ])]),
        when(SHIP_ENTRY.eq(RECOIL), [*_move(r), r.p('vy', r.g('vy') - 0x20 / 256), *_seat_player(r),
            when(landed, [r.p('vx', 0), *swing_setup(r), r.p('timer', 0x5F), r.p('state', RECOVER)])]),
        when(SHIP_ENTRY.eq(RECOVER), [*_sail(r), *_after_wait(r, [
            *cues.start_rise, r.p('timer', 0xFF), r.p('state', SHAKE),
        ])]),
        when(SHIP_ENTRY.eq(SHAKE), [*_sail(r), *_after_wait(r, [r.p('vx', 1), r.p('state', CROSS)])]),
        when(SHIP_ENTRY.eq(CROSS), [*_sail(r), when(~(r.g('x') < 0x4440), [
            r.p('state', DEPART), *cues.eject_player,
        ])]),
    ]


def ship_flight(ship, story_x, cues):
    """Call once per occupied tick with the ship row and the story actor's live act-local x."""
    r = row(ship)
    return procedure('lbz_fly_ship', [
        SHIP_ENTRY.set(r.g('state')), *_fly_to_knuckles(r, story_x, cues), *_ride_past_knuckles(r, cues),
        when((SHIP_ENTRY > IDLE) & (SHIP_ENTRY < DEPART), cues.set_pose),
    ], label='fly the eggmobile',
        comment='The passenger follows the hull. Knuckles punches only when the ship approaches him from the left '
                'or aligns with him. The rising platform moves the hull separately.')


def ship_departure(ship, was_drawn):
    """Leave a single pending allocation request on the first offscreen departure update."""
    r = row(ship)
    return when(was_drawn, [swing(r), *_move(r)], else_=[
        r.p('state', REQUESTED), r.p('visible', 0), V.lbz_beam_request.set(1),
    ])


CANNON = 'lbz-cannon'
SHIP = 'l2-egg-ship'
ACTOR = 'lbz-ship-knuckles'
BARRIER = 'lbz-cannon-barrier'
LINK = 'lbz-cannon-link'
LOOSE = 'lbz-cannon-loose-link'
SMOKE = 'lbz-cannon-smoke'
PILOT = 'lbz-cannon-pilot'
PASSENGER = 'lbz-ship-passenger'
PILLAR = 'lbz-story-pillar-piece'
EXPLOSION = 'lbz-cannon-explosion'

# offsets from the cannon placement, in allocation order
HEAD, WALL, RUNNER, RAIL, SUPPORT, BROKEN_RAIL, SPLINTER, BALL, SHARD, PUFF, BLAST, END = (
    1, 2, 3, 4, 8, 11, 15, 24, 27, 51, 63, 71)
WAIT_CAMERA, LOCK, RUN, JUMP, PAN, RISE, ARM, AIM, RELOAD, COLLAPSE, FINISHED = range(11)
DORMANT, WATCH, STRIKE, LAUGH, BALANCE, FALL, SPLASHED, GONE = range(8)
REQUESTED, RETIRED = DEPART + 1, DEPART + 2
PHASE, ENTRY, AGE = V.lbz_cannon_phase, V.lbz_encounter_entry, V.lbz_cannon_age
PART, EFFECT = V.lbz_cannon_part, V.lbz_cannon_effect
ANGLE, LINK_AGE = V.lbz_rail_angle, V.lbz_rail_age
FLASH, SHOT = V.lbz_cannon_flash, V.lbz_shot_index
SHAKING, RELEASE = V.lbz_ship_shaking, V.lbz_ship_release
MUSIC, CONTACT = V.lbz_ship_music_wait, V.lbz_ship_contact
PUNCHED, SLIPPED = V.lbz_ship_punch, V.lbz_pillar_release
TARGET, EASE = V.lbz_ship_bound_target, V.lbz_ship_bound_speed
SHOWN, STORY_DY = V.lbz_ship_was_drawn, V.lbz_story_scroll
BOUNDS = ('min_x', 'max_x', 'min_y', 'max_y')


@dataclass(frozen=True)
class Encounter:
    cannon: int
    ship: int
    actor: int


def _encounter(c):
    if 2 not in c['acts']:
        return None
    roots = {r['kind']: n for n, r in enumerate(c['rows'], 1)
             if r['kind'] in (CANNON, SHIP, ACTOR) and not r.get('parent')
             and (r['kind'] != SHIP or r.get('subtype') == 198)}
    return Encounter(roots[CANNON], roots[SHIP], roots[ACTOR])


def _init_row(r, placement, act, **_):
    if act == 2 and placement['id'] in (198, 203, 130) and r['kind'] in (CANNON, SHIP, ACTOR):
        r.update(active=int(r['kind'] == SHIP), visible=int(r['kind'] == SHIP))
        if r['kind'] == SHIP:
            r.update(frame=10, flip=-1, subtype=198)
        elif r['kind'] == ACTOR:
            r.update(frame=0x20, flip=-1)


def _children(r, placement, act, *, rows):
    if act != 2 or placement['id'] not in (203, 198, 130) or r['kind'] not in (CANNON, SHIP, ACTOR):
        return
    root = len(rows)
    base = {**r, 'parent': root, 'active': 0, 'visible': 0, 'enemy': 0, 'flip': 1, 'subtype': 0}
    if r['kind'] == ACTOR:
        rows.extend(story_pillar_rows(r, root))
    elif r['kind'] == SHIP:
        rows.extend(({**base, 'kind': SHIP, 'frame': 6, 'flip': -1}, {**base, 'kind': PASSENGER, 'frame': 0}))
    elif r['kind'] == CANNON:
        rows.extend(({**base, 'kind': SHIP, 'frame': 4}, {**base, 'kind': BARRIER, 'width': 11, 'top': 128},
                     {**base, 'kind': PILOT, 'frame': 0}))
        for kind, count, frame in ((LINK, 4, 14), (CANNON, 3, 2), (LOOSE, 4, 14), (CANNON, 9, 13),
                                   (CANNON, 3, 5), (CANNON, 24, 10), (SMOKE, 12, 7), (EXPLOSION, 8, 0)):
            for index in range(count):
                rows.append({**base, 'kind': kind, 'subtype': index, 'frame': frame,
                             'width': 10 if kind == LINK else 16, 'top': 7 if kind == LINK else 8})


def _show(n, enabled=1):
    return [put('active', enabled, n), put('visible', enabled, n)]


def _position(n, x, y):
    return [put('x', x, n), put('y', y, n)]


def _place(n, x, y):
    return [*_position(n, x, y), *_show(n)]


def _shift(n, dx, dy):
    return _position(n, get('x', n) + dx, get('y', n) + dy)


def _relative(n, parent, x, y):
    return _position(n, get('x', parent) + x, get('y', parent) + y)


def _bounds(save):
    def copy(edge):
        live, stored = V['s3k_cam_' + edge], V['lbz_cannon_saved_' + edge]
        return stored.set(live) if save else live.set(stored)
    return [copy(edge) for edge in BOUNDS]


def _ease_to(native_left):
    return [TARGET.set(cx(native_left)), EASE.set(0)]


def _reset(e):
    def reset_rows(first, count):
        return [PART.set(first), repeat(count, [
            *_show(PART, 0), *_position(PART, get('home_x', PART), get('home_y', PART)),
            put('frame', get('home_frame', PART), PART), put('flip', get('home_flip', PART), PART),
            put('state', 0, PART), put('timer', 0, PART), put('vx', 0, PART), put('vy', 0, PART),
            put('dx', 0, PART), put('dy', 0, PART), PART.change(1),
        ])]
    return procedure('lbz_reset_cannon', [
        reset_rows(e.cannon, END), reset_rows(e.actor, 5), reset_rows(e.ship, 3), *_show(e.ship),
        put('top', 128, e.cannon + WALL), put('is_target', 0, e.cannon),
        [v.set(0) for v in (PHASE, AGE, ANGLE, LINK_AGE, FLASH, SHOT, CONTACT, SHAKING, RELEASE,
                            PUNCHED, SLIPPED, MUSIC, TARGET, EASE, SHOWN, V.lbz_ship_riding, V.lbz_ship_handed_off)],
    ], label='reset the cannon and eggmobile')


def _lock_arena(e):
    b, pilot = e.cannon, e.cannon + RUNNER
    x, y = V.camera_native_x, V.camera_native_y
    lock_x, lock_y = read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'CANNON_LOCK', tuple, 2)
    tx, ty = cx(lock_x), cy(lock_y)
    horizontal, vertical = V.lbz_cannon_x_lock, V.lbz_cannon_y_lock
    return procedure('lbz_lock_cannon_arena', [
        when(ENTRY.eq(WAIT_CAMERA), [when(cannon_in_range(), [
            *_bounds(True), *_show(b), *_show(b + HEAD), *_relative(b + HEAD, b, 0, 8),
            *_relative(b + WALL, b, -24, 112), put('active', 1, b + WALL),
            PHASE.set(LOCK), AGE.set(120), horizontal.set(1 - 2 * (x > tx)), vertical.set(1 - 2 * (y < ty)),
            V.obj_boss_started.set(1), V.obj_boss_hp.set(8), V.obj_boss_defeated.set(0),
            put('is_target', 1, b), broadcast('boss_music_fade'),
        ])], else_=[
            when(horizontal.eq(1), [when(x < tx, [V.s3k_cam_min_x.set(x)], else_=[horizontal.set(0)])]),
            when(horizontal.eq(-1), [when(x > tx, [V.s3k_cam_max_x.set(x)], else_=[horizontal.set(0)])]),
            when(horizontal.eq(0), [V.s3k_cam_min_x.set(tx), V.s3k_cam_max_x.set(tx)]),
            when(vertical.eq(1), [when(y > ty, [V.s3k_cam_max_y.set(y)], else_=[vertical.set(0)])]),
            when(vertical.eq(-1) & ~(y < cy(0x600)), [vertical.set(0)]),
            when(vertical.eq(0), [V.s3k_cam_max_y.set(ty), V.s3k_cam_min_y.set(ty)]),
            when(~(AGE < 0), [AGE.change(-1), when(AGE < 0, [broadcast('boss_music_start')])]),
            when(all_(horizontal.eq(0), vertical.eq(0), AGE < 0), [
                PHASE.set(RUN), AGE.set(32), *_show(pilot), *_relative(pilot, b, 112, 24),
                put('vx', -1.5, pilot),
            ]),
        ]),
    ], label='lock the cannon arena', comment='The camera closes from the side the player entered. Both axes and the music delay must finish before Robotnik runs.')


def _enter_cannon(e):
    b, pilot = e.cannon, e.cannon + RUNNER
    p = row(pilot)
    return procedure('lbz_enter_cannon', [
        when(ENTRY.eq(RUN), [*_move(p), p.p('frame', L.lbz_pilot_cycle[floor((32 - AGE) / 8) + 1]),
            AGE.change(-1), when(AGE.eq(0), [PHASE.set(JUMP), AGE.set(42), p.p('vy', 2), p.p('frame', 3)])]),
        when(ENTRY.eq(JUMP), [*_move(p), p.p('vy', p.g('vy') - 0.125), AGE.change(-1), when(AGE.eq(0), [
            *_show(pilot, 0), PHASE.set(PAN), V.lbz_cannon_pan.set(V.camera_native_x),
            V.s3k_cam_min_x.set(cx(0x39F0)), V.s3k_cam_max_x.set(cx(0x39F0)),
        ])]),
        when(ENTRY.eq(PAN), [
            V.lbz_cannon_pan.change(-2), when(~(V.lbz_cannon_pan > cx(0x39F0)), [
                V.lbz_cannon_pan.set(cx(0x39F0)), PHASE.set(RISE), AGE.set(224), broadcast('sfx_lbz_rising'),
            ]),
        ]),
        when(ENTRY.eq(RISE), [
            put('y', get('y', b) + 0.25, b), AGE.change(-1), when(AGE.eq(0), [
                PHASE.set(ARM), AGE.set(8), put('top', 20, b + WALL),
                put('y', get('y', b + WALL) - 96, b + WALL),
            ]),
        ]),
    ], label='bring the cannon into position')


def _fire(e):
    b = e.cannon
    return procedure('lbz_arm_cannon', [
        when(ENTRY.eq(ARM), [AGE.change(-1), when(AGE.eq(0), [PHASE.set(AIM), AGE.set(64), LINK_AGE.set(1)])]),
        when(ENTRY.eq(AIM), [AGE.change(-1), when(AGE.eq(0), [
            PHASE.set(RELOAD), broadcast('sfx_tube_launcher'), PART.set(b + BALL),
            repeat(2, [when(get('active', PART), [PART.change(1)])]), when(get('active', PART).eq(0), [
                *fire_cannon(b, PART, SHOT), put('state', -1, PART),
            ]),
        ])]),
        when(ENTRY.eq(RELOAD) & LINK_AGE.eq(0), [PHASE.set(ARM), AGE.set(8)]),
    ], label='aim and fire the cannon')


def _rails(e):
    # the first link stays rooted at the setup point, independent of the rising barrel
    b = e.cannon
    prior_x, prior_y = V.lbz_link_last_x, V.lbz_link_last_y
    return procedure('lbz_move_cannon_rail', [
        when(LINK_AGE > 0, [
            when(LINK_AGE < 65, [ANGLE.change(-1)]),
            when(LINK_AGE > 193, [ANGLE.change(1)]),
            LINK_AGE.change(1), when(LINK_AGE > 257, [LINK_AGE.set(0)]),
        ]),
        PART.set(b + RAIL), repeat(4, [
            prior_x.set(get('x', PART)), prior_y.set(get('y', PART)),
            when(PART.eq(b + RAIL), _position(PART, get('home_x', b) - 20, get('home_y', b) - 64),
                 else_=_relative(PART, PART - 1, L.lbz_cannon_sine[ANGLE % 256 + 1] / 16,
                                 0 - L.lbz_cannon_sine[(ANGLE + 64) % 256 + 1] / 16)),
            put('dx', (get('x', PART) - prior_x) * get('active', PART), PART),
            put('dy', (get('y', PART) - prior_y) * get('active', PART), PART), *_show(PART), PART.change(1),
        ]),
    ], label='lower and raise the handrail')


def _supports(e):
    b = e.cannon
    supports = []
    for i, x in enumerate(read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'CANNON_SUPPORT_X', tuple, 3)):
        n = b + SUPPORT + i
        supports.extend([*_show(n), *_relative(n, b, x, -56 + PHASE.eq(RISE) * ((224 - AGE) % 4)),
                         put('frame', 2 + i + get('frame', b), n)])
    return procedure('lbz_draw_cannon_parts', [
        *_relative(b + HEAD, b, 0, 8), when(PHASE > JUMP, [
            put('frame', floor(V.stage_ticks / 8) % 2, b + HEAD),
            when(FLASH > 0, [put('frame', 2, b + HEAD)]), when(PHASE.eq(COLLAPSE), [put('frame', 3, b + HEAD)]),
        ]),
        put('frame', 16 * ((FLASH > 0) & (FLASH % 2).eq(0) & ~V.opt_flash), b),
        when(all_(PHASE > PAN, PHASE < COLLAPSE), supports),
        PART.set(L.obj_slots.index_of(b + HEAD)), EFFECT.set(L.obj_slots.index_of(b)),
        when((PART > 0) & (EFFECT > 0) & (PART > EFFECT), [
            L.obj_slots.remove(PART), L.obj_slots.insert(EFFECT, b + HEAD),
        ]),
    ], label='place the pilot and cannon supports')


def _sensor(x, y, direction, low, high):
    return [V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y), V.s3k_sensor_direction.set(direction),
            V.s3k_sensor_mask.set(2 if direction else 1), V.s3k_sensor_min.set(low),
            V.s3k_sensor_max.set(high), object_sensor()]


def _throw_piece(n, x, y, vx, vy, frame):
    return [*_place(n, x, y), put('vx', vx, n), put('vy', vy, n), put('frame', frame, n), put('timer', 0, n)]


def _burst_ball(e):
    b = e.cannon
    x, y = get('x', PART), get('y', PART)
    # each ball owns its eight fragments and four smoke rows
    pieces = []
    for i, (vx, vy) in enumerate(read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'BALL_SHARD_VELOCITIES', tuple, 8)):
        step = 8 if i < 4 else 16
        pieces += _throw_piece(EFFECT + i, x + (-step if i % 2 == 0 else step),
                               y + (step if i % 4 < 2 else -step), vx, vy, 10 + (i >= 4) + 32 * (i % 4 >= 2))
        pieces += [put('flip', -1 if i % 2 else 1, EFFECT + i)]
    puffs = []
    for i, (dx, dy) in enumerate(read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'BALL_PUFF_OFFSETS', tuple, 4)):
        puffs += [*_throw_piece(EFFECT + i, x + dx, y + dy, 0, 0, 7), put('timer', -2 * i, EFFECT + i)]
    return procedure('lbz_break_cannonball', [
        *_show(PART, 0), broadcast('sfx_boss_hit'), EFFECT.set(b + SHARD + (PART - b - BALL) * 8), *pieces,
        EFFECT.set(b + PUFF + (PART - b - BALL) * 4), *puffs,
    ], label='break the cannonball')


def _ball_motion(e):
    b = e.cannon
    r = row(PART)
    x, y, vx = r.g('x'), r.g('y'), r.g('vx')
    floor_y = y - 16
    distance = V.s3k_sensor_distance
    straight = [*_move(r), *_after_wait(r, [r.p('state', 1)])]
    falling = [r.p('vy', r.g('vy') - 0.125), *_move(r), when(~(r.g('vy') > 0), [
        *_sensor(x, floor_y, 0, -32, 0), when(V.s3k_sensor_found, [
            r.p('y', y - distance), r.p('vy', 0), r.p('state', 2),
        ]),
    ])]
    rolling = [
        *_sensor(x + 16, y, 1, -16, 0),
        when(V.s3k_sensor_found & (distance < 0), [r.p('x', x + distance), call('lbz_break_cannonball')], else_=[
            *_sensor(floor(x + vx), floor_y, 0, -1, 11),
            when(V.s3k_sensor_found, [
                r.p('y', y - distance), when(~V.s3k_sensor_angle.eq(0), [r.p('vx', vx + 1 / 16)]), *_move(r),
                when((~((vx + 2) % 256 < 4)) & (V.stage_ticks % 4).eq(0), [
                    EFFECT.set(b + PUFF + (PART - b - BALL) * 4 + floor(V.stage_ticks / 4) % 4),
                    *_throw_piece(EFFECT, x, y - 16, 0, 2, 7),
                ]),
            ], else_=[call('lbz_break_cannonball')]),
        ]),
    ]
    return procedure('lbz_move_cannonballs', [
        PART.set(b + BALL), repeat(3, [
            when(r.g('active'), [
                r.p('frame', 5 + (6 - r.g('frame'))), when(PHASE.eq(COLLAPSE), [call('lbz_break_cannonball')],
                    else_=[when(r.g('state') < 0, [r.p('state', 0)], else_=[
                        when(r.g('state').eq(0), straight, else_=[when(r.g('state').eq(1), falling, else_=rolling)]),
                    ])]),
                when(abs_(x - get('home_x', b)) > 1024, _show(PART, 0)),
            ]), PART.change(1),
        ]),
    ], label='move the cannonballs',
       comment='Shots travel at muzzle speed for sixteen updates. Afterwards gravity, the floor ahead and the right wall determine when a ball rolls or breaks.')


def _break_cannon(e, chars):
    b = e.cannon
    burst = []
    for i, vx in enumerate(read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'BROKEN_RAIL_VX', tuple, 4)):
        link = b + RAIL + i
        burst.append(when(get('active', link), [
            *_throw_piece(b + BROKEN_RAIL + i, get('x', link), get('y', link), vx, 2, 14), *_show(link, 0),
        ]))
    for i in range(3):
        support = b + SUPPORT + i
        pieces = []
        for j, (dy, vx) in enumerate(read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'SUPPORT_SPLINTERS', tuple, 3)):
            pieces += _throw_piece(b + SPLINTER + 3 * i + j, get('x', support), get('y', support) + dy, vx, 2, 13)
        burst.append(when(get('active', support), [*pieces, *_show(support, 0)]))

    def release(standing, grounded):
        return when(standing.eq(b + WALL) | ((standing > b + RAIL - 1) & (standing < b + SUPPORT)), [
            standing.set(0), grounded.set(0),
        ])

    displace = [release(V.obj_standing, V.grounded)]
    if chars:
        displace.append(when(V.s3k_p2_pass, [release(V.s3k_p1_obj_standing, V.s3k_p1_grounded)],
                             else_=[release(P2.obj_standing, P2.grounded)]))
    return procedure('lbz_break_cannon', [
        PHASE.set(COLLAPSE), AGE.set(128), V.obj_boss_defeated.set(1), V.score.change(1000), FLASH.set(0),
        displace, put('vy', 2, b), *_ease_to(0x3AB8), *_show(b + WALL, 0), *_show(b + RUNNER, 0), *burst,
    ], label='break the cannon and handrail')


def _falling_piece():
    return [*_move(row(PART)), put('vy', get('vy', PART) - 0x38 / 256, PART),
            put('visible', V.stage_ticks % 2, PART), when(
                abs_(get('y', PART) - V.camera_native_y) > 384, _show(PART, 0))]


def _fx_tick(e):
    b = e.cannon
    age = get('timer', PART)
    # the last tick before each later frame of AniRaw_BossExplosion, then byte_741F8's first frame & each frame's last tick
    blast = read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'BLAST_AGES', tuple, 5)
    puff, second, third, last = read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'PUFF_STEPS', tuple, 4)
    return procedure('lbz_move_cannon_debris', [
        PART.set(b + BROKEN_RAIL), repeat(BALL - BROKEN_RAIL, [
            when(get('active', PART), _falling_piece()), PART.change(1),
        ]),
        PART.set(b + SHARD), repeat(PUFF - SHARD, [
            when(get('active', PART), _falling_piece()), PART.change(1),
        ]),
        repeat(BLAST - PUFF, [
            when(get('active', PART), [
                put('timer', age + 1, PART), put('visible', add(0, ~(age < 0)), PART),
                when(~(age < 0), [*_move(row(PART)), put('frame', puff + (age > second) + (age > third), PART),
                                   when(age > last, _show(PART, 0))]),
            ]), PART.change(1),
        ]),
        repeat(END - BLAST, [
            when(get('active', PART), [
                put('frame', (age > blast[0]) + (age > blast[1]) + (age > blast[2])
                    + (age > blast[3]) + (age > blast[4]), PART),
                put('timer', age + 1, PART), when(age > 21, _show(PART, 0)),
            ]), PART.change(1),
        ]),
    ], label='move the fragments, smoke and explosions')


def _collapse(e):
    b = e.cannon
    return procedure('lbz_drop_cannon', [
        put('vy', get('vy', b) - 0.125, b), *_move(row(b)),
        when(((128 - AGE) % 3).eq(0), [
            EFFECT.set(b + BLAST + floor((128 - AGE) / 3) % 8),
            V.lbz_blast_offset.set(floor(V.s3k_rng_seed / 65536) % 64 - 32),
            when((V.s3k_rng_seed % 65536).eq(0), [V.lbz_blast_offset.set(0x2A6D % 64 - 32)]),
            call('s3k_random_number'),
            *_throw_piece(EFFECT, get('x', b) + V.s3k_rng_word % 64 - 32,
                          get('y', b) - V.lbz_blast_offset, 0, 0, 0),
            broadcast('sfx_boss_explosion'),
        ]),
        AGE.change(-1), when(AGE.eq(0), [
            PHASE.set(FINISHED), AGE.set(128), *_show(b, 0), *_show(b + HEAD, 0), V.obj_boss_started.set(0),
            V.s3k_music_override.set(''), broadcast('music_start'),
        ]),
    ], label='drop the defeated cannon')


def _carry_barrier(e, chars):
    wall = e.cannon + WALL
    riders = [P1, P2] if chars else [P1]
    return procedure('lbz_carry_cannon_barrier', [
        when(all_(rec.obj_standing.eq(wall), rec.grounded, abs_(rec.player_x - get('x', wall)) < 19), [
            rec.player_y.set(get('y', wall) + 288 * (PHASE < ARM) + rec.collision_radius),
        ]) for rec in riders
    ], label='carry riders on the cannon barrier',
       comment='The tall barrier carries a rider above its contact box. After the cannon rises the carry point drops to the middle of the shorter barrier.')


def _cannon_tick():
    return procedure('lbz_update_cannon', [
        ENTRY.set(PHASE),
        when(ENTRY < RUN, [call('lbz_lock_cannon_arena')]),
        when((ENTRY > LOCK) & (ENTRY < ARM), [call('lbz_enter_cannon')]),
        when((ENTRY > RISE) & (ENTRY < COLLAPSE), [call('lbz_arm_cannon')]),
        when((PHASE > LOCK) & (PHASE < COLLAPSE), [call('lbz_move_cannon_rail')]),
        when(ENTRY.eq(COLLAPSE), [call('lbz_drop_cannon')]),
        when((PHASE > WAIT_CAMERA) & (PHASE < FINISHED), [
            call('lbz_draw_cannon_parts'), when(PHASE < COLLAPSE, [call('lbz_carry_cannon_barrier')]),
            when(FLASH > 0, [FLASH.change(-1)]),
            call('lbz_move_cannon_debris'), call('lbz_move_cannonballs'),
        ]),
    ], label='update the cannon encounter')


def _encounter_contact(c):
    e = _encounter(c)
    if e is None:
        return []
    chars = characters_live(c['view'])
    b, s = e.cannon, e.ship
    hit = boss_hit(hit=[when(V.homing_active | V.hit_request.eq(b), [V.obj_homing_hits.change(1)]),
                        V.obj_boss_hp.change(-1), put('is_target', 0)],
                   defeat=[call('lbz_break_cannon')])
    body_contact = when(all_(V.obj_i.eq(b), PHASE > WAIT_CAMERA, PHASE < COLLAPSE, FLASH.eq(0),
                             touch(4, 4) | V.hit_request.eq(b)), [
        when(c['attacking'](), [hit, when(V.obj_boss_hp > 0, [FLASH.set(32), put('frame', 16 * ~V.opt_flash)])], else_=damage()),
    ])
    contact_bit = 1 + V.s3k_p2_pass if chars else 1
    return [c['onKind'](CANNON, [body_contact, when(all_(V.obj_i > b + BALL - 1, V.obj_i < b + SHARD, touch(12, 12)),
                                                     damage())]),
            c['onKind'](SHIP, [when(all_(V.obj_i.eq(s), get('state').eq(IDLE), touch(16, 8)), [
                when((floor(CONTACT / contact_bit) % 2).eq(0), [CONTACT.change(contact_bit)]),
            ])])]


def _within_load(x, y):
    # load_sprites streams 128-pixel columns and admits ordinary placements in a vertical band
    left = floor((V.camera_native_x - 160) / 128) * 128
    top = floor((0 - V.camera_native_y - 112) / 128) * 128
    return all_(~(x < left - 128), x < left + 0x280, ~(y < top - 128), ~(y > top + 0x200))


def _story(e, chars):
    a = e.actor
    r = row(a)
    state, age = r.g('state'), r.g('timer')
    # byte_666B9's first frame, that frame's last tick, byte_666BF's first tick & its first frame
    laugh, held, looped, loop = read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'LAUGH_STEPS', tuple, 4)
    admit = _within_load(get('home_x', a), 0 - get('home_y', a))
    if chars:
        admit = admit & story_allowed()
    wake = []
    for i, (speed, acceleration) in enumerate(PILLAR_SWINGS, 1):
        wake += [*_show(a + i), put('vx', speed / 256, a + i), put('range', acceleration / 256, a + i),
                 put('timer', -1, a + i)]
    return procedure('lbz_update_ship_knuckles', [
        ENTRY.set(state),
        when(ENTRY.eq(DORMANT) & admit, [
            *_show(a), r.p('state', WATCH), *wake, *MUSIC_FADE(), MUSIC.set(91),
        ]),
        when(ENTRY.eq(WATCH) & PUNCHED, [r.p('state', STRIKE), r.p('timer', 0)]),
        when(ENTRY.eq(STRIKE), [r.p('timer', age + 1), when(age < PUNCH_ANIMATION['end'], [
            r.p('frame', L.lbz_knuckles_punch[age + 1]),
        ], else_=[r.p('flip', 1), r.p('state', LAUGH), r.p('frame', laugh), r.p('timer', 0)])]),
        when(ENTRY.eq(LAUGH), [
            when(age < looped, [r.p('frame', laugh + (age > held))],
                 else_=[r.p('frame', loop + floor((age - looped) / 8) % 2)]),
            r.p('timer', age + 1), when(SHAKING, [r.p('state', BALANCE), r.p('frame', 2), r.p('timer', 1)]),
        ]),
        when(ENTRY.eq(BALANCE), [when(SLIPPED, [
            r.p('state', FALL), r.p('flip', -1), r.p('frame', 9), r.p('vx', 2), r.p('vy', 1),
            *MUSIC_FADE(), MUSIC.set(-121),
        ], else_=[r.p('y', r.g('y') - STORY_DY), r.p('frame', 1 + (1 + floor(age / 8)) % 3), r.p('timer', age + 1)])]),
        when(ENTRY.eq(FALL) | ENTRY.eq(SPLASHED), [
            when(ENTRY.eq(FALL) & ~(r.g('y') > V.s3k_water_y), [broadcast('sfx_splash'), r.p('state', SPLASHED)]),
            r.p('y', r.g('y') - STORY_DY), *_move(r), r.p('vy', r.g('vy') - 0.125),
            when(~_within_load(r.g('x'), 0 - r.g('y')), [*_show(a, 0), r.p('state', GONE)]),
        ]),
    ], label='play the Knuckles ambush')


def _pillars(e):
    a = e.actor
    ticks = []
    for i in range(4):
        n = a + 1 + i
        ticks.append(when(get('active', n), [
            story_pillar_tick(n, a, 2 * i, SHAKING, STORY_DY, [SLIPPED.set(1)]),
            when(get('timer', n).eq(0) & ~_within_load(get('x', n), 0 - get('y', n)), _show(n, 0)),
        ]))
    return procedure('lbz_sway_story_pillars', ticks, label='sway and drop the four pillars')


def accept_beam_request(room_available, activate):
    """Consume the lower entrance request only after the final owner can activate its row.

    activate(x, y) emits initialization blocks for the owner's reserved row in engine coordinates.
    Call once per object tick. A full pool leaves the request pending for the next update.
    """
    return when(V.lbz_beam_request.eq(1) & room_available, [
        activate(*read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'BEAM_AT', tuple, 2)),
        V.lbz_beam_request.set(0),
    ])


def _pose(e, chars):
    s = e.ship
    return [*_place(s + 2, floor(get('x', s)) - 4, 18 - floor(0 - get('y', s))),
            put('frame', add(0, V.s3k_character.eq(MODE['tails'])) if chars else 0, s + 2)]


def _ship(e, chars):
    s = e.ship
    r = row(s)
    state = r.g('state')
    locked = V.s3k_player_hold | V.obj_controlled | V.obj_boss_controlled | (V.s3k_transition_lock > 0)
    seat = _pose(e, chars)
    board = [*board_ship(s), V.lbz_ship_riding.set(1), V.s3k_player_hold.set(1), V.s3k_player_priority.set(1),
             V.facing.set(1), V.obj_standing.set(0), V.grounded.set(0), *_ease_to(0x6000),
             broadcast('sfx_lbz_rising'), *_seat_player(r), *seat]
    visible = all_(abs_(floor(r.g('x')) - V.camera_native_x) < 160 + 32,
                   abs_(floor(0 - r.g('y')) + V.camera_native_y) < 112 + 32)
    cues = ShipCues([PUNCHED.set(1)], [broadcast('sfx_lbz_thump')], [SHAKING.set(1), V.lbz_ship_rise.set(1)],
                   [RELEASE.set(1), SHAKING.set(0), V.lbz_egg_rumble.set(0)], seat)
    return [ship_flight(s, get('x', e.actor), cues), procedure('lbz_update_eggmobile', [
        ENTRY.set(state),
        when(ENTRY.eq(IDLE), [when(can_board(CONTACT, locked), board), CONTACT.set(0)]),
        when((ENTRY > IDLE) & (ENTRY < REQUESTED), [
            r.p('y', r.g('y') + V.lbz_ship_dy),
            when(ENTRY.eq(DEPART), [*_show(s + 2, 0), ship_departure(s, SHOWN)], else_=[call('lbz_fly_ship')]),
        ]),
        when(ENTRY.eq(REQUESTED) & V.lbz_beam_request.eq(0), [*_show(s, 0), r.p('state', RETIRED), V.lbz_ship_handed_off.set(1)]),
        when((state > IDLE) & (state < REQUESTED), [
            *_relative(s + 1, s, -30, 0), *_show(s + 1, add(0, ~r.g('vx').eq(0) & (V.stage_ticks % 2).eq(0))),
            SHOWN.set(add(0, visible)),
        ], else_=_show(s + 1, 0)),
    ], label='board and steer the eggmobile', comment='The lead player must touch the hull. Once the empty ship has flown offscreen, its request waits until the next boss has room.')]


def _stage_ship_slots(e, c):
    # the eggmobile travels well past the placement window; queue its layers at their live positions
    shown = all_(abs_(get('x', PART) - V.camera_x) < c['view']['halfWidth'] + 64,
                 abs_(get('y', PART) - V.camera_y) < c['view']['height'] / 2 + 64)
    def queue(n):
        return [PART.set(n), EFFECT.set(L.obj_slots.index_of(PART)),
                when(EFFECT > 0, [L.obj_slots.remove(EFFECT)]),
                when(all_(get('active', PART), get('visible', PART), shown), [L.obj_slots.append(PART)])]
    return procedure('lbz_layer_eggmobile', [queue(n) for n in (e.ship + 1, e.ship + 2, e.ship)],
                     label='draw the exhaust, passenger and hull')


def _object_tick(e):
    return procedure('lbz_update_lower_encounter', [
        when(PHASE < FINISHED, [call('lbz_update_cannon')], else_=[when(AGE > 0, [
            AGE.change(-1), call('lbz_move_cannon_debris'),
        ])]),
        when(all_(PHASE > WAIT_CAMERA, PHASE < COLLAPSE, FLASH.eq(0)), [put('is_target', 1, e.cannon)]),
        when(TARGET > 0, [
            EASE.change(0.25), V.s3k_cam_max_x.change(floor(EASE)), when(~(V.s3k_cam_max_x < TARGET), [
                V.s3k_cam_max_x.set(TARGET), TARGET.set(0),
            ]),
        ]),
        when(MUSIC > 0, [MUSIC.change(-1), when(MUSIC.eq(0), [
            V.s3k_music_override.set('knuckles'), broadcast('music_start'),
        ])], else_=[when(MUSIC < 0, [MUSIC.change(1), when(MUSIC.eq(0), [
            V.s3k_music_override.set(''), broadcast('music_start'),
        ])])]),
        when(get('state', e.ship) < RETIRED, [call('lbz_update_eggmobile')]),
        when(get('state', e.ship) > IDLE, [call('lbz_layer_eggmobile')]),
        STORY_DY.set(V.lbz_water_dy), call('lbz_update_ship_knuckles'),
        when(get('state', e.actor) > DORMANT, [call('lbz_sway_story_pillars')]),
    ], label='update the cannon, ship and ambush')


def _procedures(c):
    e = _encounter(c)
    if e is None:
        return []
    chars = characters_live(c['view'])
    return [_reset(e), _lock_arena(e), _enter_cannon(e), _fire(e), _rails(e), _supports(e), _break_cannon(e, chars),
            _collapse(e), _burst_ball(e), _ball_motion(e), _fx_tick(e), _carry_barrier(e, chars), _cannon_tick(), *_ship(e, chars),
            _stage_ship_slots(e, c), _story(e, chars), _pillars(e), _object_tick(e)]


def _declarations(c):
    if 2 not in c['acts']:
        return []
    sine = read_sine(256)
    return [*ship_declarations(), cannon_shot_order(), list_('lbz_cannon_sine', list(sine)),
            list_('lbz_pilot_cycle', read_table('zones/launch-base/assets/tables/bosses-end_boss.json', 'PILOT_CYCLE', list, 4)), list_('lbz_knuckles_punch', PUNCH_ANIMATION['frames']),
            *[scalar(name) for name in (
                'lbz_encounter_entry', 'lbz_cannon_age', 'lbz_cannon_part', 'lbz_cannon_effect', 'lbz_rail_angle',
                'lbz_rail_age', 'lbz_blast_offset', 'lbz_cannon_flash', 'lbz_shot_index', 'lbz_ship_contact', 'lbz_pillar_release',
                'lbz_ship_music_wait', 'lbz_ship_punch', 'lbz_ship_bound_target', 'lbz_ship_bound_speed',
                'lbz_ship_was_drawn', 'lbz_story_scroll', 'lbz_link_last_x', 'lbz_link_last_y', 'lbz_cannon_x_lock',
                'lbz_cannon_y_lock', *('lbz_cannon_saved_' + edge for edge in BOUNDS),
            )]]


def _respawn(c):
    if 2 not in c['acts']:
        return []
    return for_act(c['acts'], 2, [
        when(PHASE > WAIT_CAMERA, [*_bounds(False), V.obj_boss_started.set(0), V.obj_boss_defeated.set(0),
                                   V.obj_boss_hp.set(0)]),
        when(V.lbz_ship_riding, [V.s3k_player_hold.set(0), V.obj_controlled.set(0)]),
        when(V.s3k_music_override.eq('knuckles') | ~MUSIC.eq(0), [
            V.s3k_music_override.set(''), broadcast('music_start'),
        ]), call('lbz_reset_cannon'),
    ])


def _play_tail(c):
    if 2 not in c['acts']:
        return []
    return for_act(c['acts'], 2, [
        when(all_(PHASE > WAIT_CAMERA, ~V.lbz_ship_riding, ~V.lbz_ship_handed_off), level_bound(bound_left(), bound_right())),
        when(RELEASE, [
            RELEASE.set(0), V.lbz_ship_riding.set(0), V.s3k_player_hold.set(0), V.obj_controlled.set(0),
            V.obj_standing.set(0), V.grounded.set(0), V.jump_cut_possible.set(0), V.jump_buffer.set(0),
            V.vx.set(-1), V.vy.set(6), V.s3k_jumping.set(0), V.player_pose.set('jump'),
        ]),
    ])


NOT_PORTED = {}
ACT_KINDS = {(2, 130): ACTOR}
EFFECTS = {'sfx_lbz_rising': 'lbz-rising', 'sfx_tube_launcher': 'tube-launcher', 'sfx_lbz_thump': 'lbz-thump'}
KINDS = {CANNON, SHIP, ACTOR, BARRIER, LINK, LOOSE, SMOKE, PILOT, PASSENGER, PILLAR, EXPLOSION}

family = {
    'kinds': {198: SHIP, 203: CANNON}, 'invisible': [BARRIER], 'solidKinds': [BARRIER], 'platformKinds': [LINK],
    'initRow': _init_row, 'childRows': _children, 'retained': lambda r, rows: r['kind'] in KINDS,
    'declarationsAfterSprings': _declarations, 'proceduresAfterContacts': _procedures, 'enemyContact': _encounter_contact,
    'resetTail': lambda c: for_act(c['acts'], 2, [call('lbz_reset_cannon')]),
    'respawnTail': _respawn,
    'afterWindow': lambda c: for_act(c['acts'], 2, [when(V.mode.eq('play') & V.s3k_dead.eq(0), [
        call('lbz_update_lower_encounter'),
    ])]),
}

game = {
    'stageState': lambda c: {name: 0 for name in ('lbz_ship_riding', 'lbz_ship_shaking', 'lbz_ship_release',
                                                   'lbz_cannon_phase', 'lbz_cannon_pan', 'lbz_ship_handed_off')} if 2 in c['acts'] else {},
    'playTail': _play_tail,
    'cameraLock': lambda c: for_act(c['acts'], 2, [when(PHASE.eq(PAN), [
        V.camera_native_x.set(V.lbz_cannon_pan), V.camera_x.set(V.lbz_cannon_pan),
    ])]),
}
