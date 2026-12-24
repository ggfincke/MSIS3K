# zones/icecap/bosses/arenas.py
# run the two icecap arena encounters and their object contact windows

from engine.core.tables import read_table
from engine.core.blocks import L, V, broadcast, call, list_, procedure, repeat, scalar, when
from engine.player.characters import CHAR, characters_live
from engine.game import level_bound
from engine.objects.rows import abs_, all_, damage, get, put, touch
from engine.player.physics import boss_hit
from zones.icecap.bosses import encounter_visuals, miniboss
from zones.icecap.events.end import CAPSULE, CAPSULE_RIGHT, capsule_contact, capsule_row, open_capsule
from zones.icecap.objects.freezer import freeze_contact

MID_BOSS, END_BOSS = 'icz-miniboss', 'icz-end-boss'
# keep the release and capsule phases shared with the arena and rescue replays
DORMANT, DESCEND, FLY, LOWER, BREAKING, CLEARED = 0, 1, 2, 3, 5, 6
HALF_ARENA = 146
SHIP_TRAVEL = 192
FLOOR_BELOW_MARKER = 256
TIMER, PHASE, ROW = V.icz_arena_ticks, V.obj_boss_phase, V.icz_arena_row
CENTER, FLOOR, SAFE_X = V.icz_arena_center, V.icz_arena_floor, V.icz_arena_safe_x
DIRECTION, FINAL = V.icz_arena_direction, V.icz_arena_final
FROST = 7
DECK_DROP_HP = 2
DECK_RETRACTED, DECK_EXTENDED = 45, 112
DECK_HALF_WIDTH, DECK_HALF_HEIGHT = 24, 4
DECK = V.icz_capsule_row
OFFSET, FLIGHT, CLOCK = V.icz_deck_offset, V.icz_flight_ticks, V.icz_boss_clock
LEFT, DOWN, RIGHT, NOZZLE = 0, 2, 4, 6
FROST_MODE, CHILD = V.icz_frost_lane, V.icz_frost_child
# byte_723D0 advances once per main burst
BURSTS = read_table('zones/icecap/assets/tables/bosses-arenas.json', 'BURSTS', list, 16)
# child offsets, render_flags and Obj_Wait counts from loc_72168, in CreateChild6_Simple order
EMITTERS = {
    LEFT: read_table('zones/icecap/assets/tables/bosses-arenas.json', 'EMITTER_LEFT', list, 7),
    DOWN: read_table('zones/icecap/assets/tables/bosses-arenas.json', 'EMITTER_DOWN', list, 6),
    RIGHT: read_table('zones/icecap/assets/tables/bosses-arenas.json', 'EMITTER_RIGHT', list, 7),
    NOZZLE: read_table('zones/icecap/assets/tables/bosses-arenas.json', 'EMITTER_NOZZLE', list, 4),
}
# Animate_RawMultiDelay advances by two before reading; the source duplicates each initial frame
FROST_ANIMATIONS = read_table('zones/icecap/assets/tables/bosses-arenas.json', 'FROST_ANIMATIONS', dict, 3)


def _frost_tables():
    frames = []
    starts = {}
    for first, durations in FROST_ANIMATIONS.items():
        starts[first] = len(frames) + 1
        for index, ticks in enumerate(durations):
            frames.extend([first + index - 5] * ticks)
    children = [(x, y, flags, wait, 16 if mode == NOZZLE else 11 if index < 4 else 5)
                for mode, emission in EMITTERS.items() for index, (x, y, flags, wait) in enumerate(emission)]
    return [
        list_('icz_frost_sequence', BURSTS), list_('icz_frost_frames', frames),
        list_('icz_frost_x', [x for x, *_ in children]), list_('icz_frost_y', [y for _, y, *_ in children]),
        list_('icz_frost_flags', [flags for _, _, flags, _, _ in children]),
        list_('icz_frost_wait', [wait for _, _, _, wait, _ in children]),
        list_('icz_frost_script', [starts[first] for *_, first in children]),
        list_('icz_frost_length', [sum(FROST_ANIMATIONS[first]) for *_, first in children]),
    ]


def _init_row(row, _source, act=None, **_):
    if row['kind'] in (MID_BOSS, END_BOSS):
        row.update(active=0, visible=0, width=24, top=16)


def _child_rows(row, _source, act=None, *, rows, **_):
    if row['kind'] == END_BOSS:
        rows.append(capsule_row(row, len(rows)))


def _retained(row, _rows):
    return row['kind'] in (MID_BOSS, END_BOSS, CAPSULE)


def _actor_rows(c):
    return [(index, row) for index, row in enumerate(c['rows'], 1) if _retained(row, c['rows'])]


def _declarations(c):
    declarations = [scalar(name) for name in (
        'icz_arena_ticks', 'icz_arena_row', 'icz_arena_center', 'icz_arena_floor', 'icz_arena_safe_x',
        'icz_arena_direction', 'icz_arena_final', 'icz_arena_step', 'icz_arena_previous_left',
        'icz_arena_previous_right', 'icz_arena_camera_x', 'icz_capsule_row', 'icz_frost_lane',
        'icz_frost_child', 'icz_frost_index', 'icz_frost_clock', 'icz_nozzle_clock',
        'icz_deck_offset', 'icz_flight_ticks', 'icz_boss_clock',
    )]
    return [*declarations, *(_frost_tables() if c['live'](END_BOSS) else []), *miniboss.declarations(c)]


def _hide(row):
    return [put('active', 0, row), put('visible', 0, row), put('is_target', 0, row)]


def _restore_bounds():
    return [V.s3k_cam_min_x.set(V.icz_arena_previous_left), V.s3k_cam_max_x.set(V.icz_arena_previous_right),
            V.s3k_boss_camera_lock.set(0)]


def _restore_capsule():
    return [put('is_solid', 0, DECK), put('width', 22, DECK), put('top', 14, DECK)]


def _drop_deck(c):
    releases = [when(V.obj_standing.eq(DECK), [V.obj_standing.set(0), V.grounded.set(0)])]
    if characters_live(c['view']):
        for passing, partner in [(1, 's3k_p1_'), (0, 's3k_p2_')]:
            standing = V[partner + 'obj_standing']
            releases.append(when(V.s3k_p2_pass.eq(passing) & standing.eq(DECK), [
                standing.set(0), V[partner + 'grounded'].set(0),
            ]))
    return procedure('icz_drop_boss_deck', [
        when(all_(DECK > 0, get('is_solid', DECK).eq(1)), [
            *releases, _hide(DECK), *_restore_capsule(),
        ]),
    ])


def _move_deck(c):
    next_x = get('x', ROW)
    extend = FLIGHT > 64
    if characters_live(c['view']):
        extend = extend & (~V.s3k_char.eq(CHAR['knuckles']) | (FLIGHT < 193) | (((FLIGHT - 193) % 256) > 127))
    next_y = get('y', ROW) - OFFSET
    return procedure('icz_move_boss_deck', [
        when(extend, [when(OFFSET < DECK_EXTENDED, [OFFSET.change(1)])],
             else_=[when(OFFSET > DECK_RETRACTED, [OFFSET.change(-1)])]),
        put('dx', next_x - get('x', DECK), DECK), put('x', next_x, DECK),
        put('dy', next_y - get('y', DECK), DECK), put('y', next_y, DECK),
    ])


def _reset(c):
    # a same-act respawn keeps horizontal camera bounds, a fresh act load replaces them
    rescue = FINAL & PHASE.eq(CLEARED) & V.s3k_cam_max_x.eq(CAPSULE_RIGHT - 0x88)
    pinned = all_(ROW > 0, V.s3k_cam_min_x.eq(V.icz_arena_camera_x), V.s3k_cam_max_x.eq(V.icz_arena_camera_x) | rescue)
    return procedure('icz_reset_arena', [
        when(pinned, [*_restore_bounds(), call('camera_reset')]),
        when(DECK > 0, _restore_capsule()),
        _retire_frost(c) if c['live'](END_BOSS) else [],
        PHASE.set(DORMANT), ROW.set(0), V.icz_capsule_row.set(0), TIMER.set(0), V.obj_boss_hp.set(0),
        V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), V.s3k_boss_camera_lock.set(0),
        [_hide(number) for number, _ in _actor_rows(c)], *encounter_visuals.reset(c), *miniboss.reset(c),
    ])


def _release(c):
    return procedure('icz_release_arena', [
        when(ROW > 0, [
            *_restore_bounds(), V.obj_boss_started.set(0), *encounter_visuals.reset(c), *miniboss.reset(c),
            when(V.icz_capsule_row > 0, _hide(V.icz_capsule_row)),
            PHASE.set(DORMANT), ROW.set(0), V.icz_capsule_row.set(0),
        ]),
    ])


def _begin(half):
    return procedure('icz_begin_arena', [
        FLOOR.set(V.player_y - V.collision_radius), SAFE_X.set(V.player_x), DIRECTION.set(-1),
        V.obj_boss_started.set(1), V.obj_boss_defeated.set(0),
        put('active', 1, ROW), put('visible', 1, ROW), put('cooldown', 0, ROW),
        CLOCK.set(0), FLIGHT.set(0), OFFSET.set(DECK_RETRACTED),
        V.icz_frost_clock.set(192), V.icz_frost_index.set(0), V.icz_nozzle_clock.set(0),
        put('x', get('home_x', ROW), ROW), put('y', get('home_y', ROW), ROW), put('flip', 1, ROW),
        put('vx', 0, ROW), put('vy', -0.5, ROW), put('state', 1, ROW), put('is_target', 1, ROW),
        # the deck and the capsule share their child slot since the capsule appears after the fight
        when(FINAL & (DECK > 0), [
            put('active', 1, DECK), put('is_solid', 1, DECK), put('visible', 0, DECK),
            put('width', DECK_HALF_WIDTH, DECK), put('top', DECK_HALF_HEIGHT, DECK),
            put('x', get('x', ROW), DECK), put('y', get('y', ROW) - OFFSET, DECK),
            put('dx', 0, DECK), put('dy', 0, DECK),
            L.obj_platforms.append(DECK),
        ]),
        PHASE.set(DESCEND), TIMER.set(208), put('frame', 0, ROW),
        V.icz_arena_previous_left.set(V.s3k_cam_min_x), V.icz_arena_previous_right.set(V.s3k_cam_max_x),
        V.icz_arena_camera_x.set(CENTER),
        when(V.icz_arena_camera_x < half, [V.icz_arena_camera_x.set(half)]),
        when(V.icz_arena_camera_x > V.s3k_width_px - half, [V.icz_arena_camera_x.set(V.s3k_width_px - half)]),
        V.s3k_cam_min_x.set(V.icz_arena_camera_x), V.s3k_cam_max_x.set(V.icz_arena_camera_x),
        V.s3k_boss_camera_lock.set(1), broadcast('boss_music_start'),
    ], label='start the IceCap arena')


def _choose_arena(c):
    rows = _actor_rows(c)
    capsules = {row['parent']: number for number, row in rows if row['kind'] == CAPSULE}
    choices = []
    for number, row in rows:
        if row['kind'] == CAPSULE:
            continue
        final = row['kind'] == END_BOSS
        floor_near_marker = row['y'] - FLOOR_BELOW_MARKER
        nearby = all_(PHASE.eq(DORMANT), V.s3k_act_shown.eq(2 if final else 1),
                      abs_(V.player_x - row['x']) < HALF_ARENA, abs_(V.player_y - floor_near_marker) < 120)
        choices.append(when(nearby, [
            ROW.set(number), V.icz_capsule_row.set(capsules.get(number, 0)), FINAL.set(int(final)),
            CENTER.set(row['x'] - (SHIP_TRAVEL // 2 if final else 0)), V.obj_boss_hp.set(8 if final else 6), call('icz_begin_arena'),
            [] if final else call('icz_miniboss_begin'),
        ]))
    return when(all_(V.s3k_act.eq(2), V.grounded, V.s3k_transition_state.eq(0), ~V.icz_outro_ready), choices)


def _fly():
    vx, vy, accel = get('vx', ROW), get('vy', ROW), get('state', ROW)
    return procedure('icz_fly_boss', [
        FLIGHT.change(1),
        # Swing_UpAndDown cancels the step at either limit, then accelerates back toward the other
        put('vy', vy + accel / 16, ROW),
        when(vy * accel > 11 / 16, [put('vy', vy - accel / 16, ROW), put('state', 0 - accel, ROW)]),
        when(all_(FLIGHT > 128, ((FLIGHT - 128) % 384).eq(0)), [
            DIRECTION.set(0 - DIRECTION), put('vx', 0 - vx, ROW),
        ]),
        put('x', get('x', ROW) + vx, ROW), put('y', get('y', ROW) + vy, ROW),
        when(FLIGHT.eq(128), [put('vx', -0.5, ROW)]),
    ], label='fly the IceCap boss',
       comment='After arriving, the ship bobs vertically. It starts its horizontal pass at 128 ticks and reverses every 384 ticks.')


def _defeat():
    return procedure('icz_finish_the_encounter', [
        put('is_target', 0, ROW), V.obj_boss_defeated.set(1), V.score.change(1000),
        PHASE.set(BREAKING), TIMER.set(36), V.obj_i.set(ROW),
        V.obj_effect_type.set(5), call('s3k_spawn_effect'), broadcast('sfx_boss_explosion'),
    ])


def _launch_frost():
    bursts = []
    start = 1
    for mode, emission in EMITTERS.items():
        bursts.append(when(FROST_MODE.eq(mode), [
            CHILD.set(start), repeat(len(emission), [call('s3k_spawn_effect'), CHILD.change(1)]),
        ]))
        start += len(emission)
    return procedure('icz_breathe_frost', [
        V.obj_i.set(ROW), V.obj_effect_type.set(FROST), *bursts,
    ], label='emit frost from the ship')


def _tick_emitters():
    clock, index, nozzle = V.icz_frost_clock, V.icz_frost_index, V.icz_nozzle_clock
    return procedure('icz_tick_frost_emitters', [
        clock.change(-1), when(clock < 1, [
            clock.set(65),
            when(V.obj_boss_hp > DECK_DROP_HP, [
                FROST_MODE.set(L.icz_frost_sequence[index + 1]), index.set((index + 1) % len(BURSTS)),
            ], else_=[FROST_MODE.set(DOWN)]),
            broadcast('sfx_frost_puff'), call('icz_breathe_frost'),
        ]),
        when(V.obj_boss_hp < DECK_DROP_HP + 1, [
            nozzle.change(-1), when(nozzle < 1, [nozzle.set(24), FROST_MODE.set(NOZZLE), call('icz_breathe_frost')]),
        ]),
    ], label='time the ship and nozzle frost')


def _spawn_frost(c):
    if not c['live'](END_BOSS):
        return []
    slot = V.obj_projectile_slot
    flags = L.icz_frost_flags[CHILD]
    wait = L.icz_frost_wait[CHILD]
    return when(V.obj_effect_type.eq(FROST), [
        put('parent', ROW, slot), put('subtype', FROST_MODE, slot), put('range', CHILD, slot),
        put('timer', L.icz_frost_length[CHILD] + wait + 2 + (wait < 0), slot),
        put('flip', 1 - 2 * (flags % 2), slot), put('flip_y', 1 - 2 * (flags > 1), slot),
        put('width', 0, slot), put('frame', 0, slot), put('visible', 0, slot),
    ])


def _frost_attached():
    body_cloud = get('subtype').eq(DOWN) | get('subtype').eq(NOZZLE)
    return all_(get('parent').eq(ROW), FINAL, PHASE > DORMANT, PHASE < BREAKING,
                body_cloud | (V.obj_boss_hp > DECK_DROP_HP))


def _retire_frost(c):
    slot = V.obj_j
    return [slot.set(c['firstProjectile']), repeat(16, [
        when(get('state', slot).eq(FROST), [
            put('active', 0, slot), put('visible', 1, slot), put('width', 0, slot),
        ]),
        slot.change(1),
    ])]


def _frost_motion(c):
    if not c['live'](END_BOSS):
        return []
    child = get('range')
    age = L.icz_frost_length[child] - get('timer')
    script = L.icz_frost_script[child]
    frame = get('frame')
    # offsets 4, 6 and 8 in each animation are the live rectangle
    first_frame = L.icz_frost_frames[script]
    return when(get('state').eq(FROST), [
        when(~_frost_attached() | ~V.mode.eq('play') | (get('timer') < 1), [
            put('active', 0), put('visible', 1), put('width', 0),
        ], else_=[when(~(age < 0), [
            put('visible', 1), put('frame', L.icz_frost_frames[script + age]),
            put('width', (24 - 8 * get('subtype').eq(NOZZLE)) * (frame > first_frame) * (frame < first_frame + 4)),
            when(get('flip_y') < 0, [put('frame', frame + 17)]),
        ])]),
    ])


def _position_frost(c):
    slot = V.obj_j
    child = get('range', slot)
    mode = get('subtype', slot)
    x, y = L.icz_frost_x[child], L.icz_frost_y[child]
    return procedure('icz_position_frost', [
        slot.set(c['firstProjectile']), repeat(16, [
            when(all_(get('active', slot).eq(1), get('state', slot).eq(FROST), get('parent', slot).eq(ROW)), [
                when(mode.eq(NOZZLE), [
                    put('flip', 0 - DIRECTION, slot),
                    put('x', get('x', ROW) - (24 + x) * DIRECTION, slot),
                    put('y', get('y', ROW) - 7 - y, slot),
                ], else_=[
                    put('x', get('x', ROW) + x, slot),
                    when(mode.eq(DOWN), [put('y', get('y', ROW) - y, slot)],
                         else_=[put('y', get('y', DECK) - y, slot)]),
                ]),
            ]),
            slot.change(1),
        ]),
    ])


def _frost_contact(c):
    if not c['live'](END_BOSS):
        return []
    radius = get('width')
    dx, dy = V.obj_player_dx, V.obj_player_dy
    inside = all_(dx > 0 - radius, ~(dx > radius), ~(dy < 0 - radius), dy < radius)
    return c['onKind']('projectile', [
        when(all_(get('state').eq(FROST), radius > 0, _frost_attached(), inside),
             [freeze_contact(c, get('parent'), emitter_x=get('x'))]),
    ])


def _move(c):
    was = V.icz_arena_step
    return procedure('icz_tick_arena', [
        when(all_(V.mode.eq('play'), V.s3k_act.eq(2), V.s3k_dead.eq(0), ROW.eq(0) | FINAL), [
            was.set(PHASE),
            when(was.eq(DORMANT), [_choose_arena(c)]),
            when(all_(FINAL, was > DORMANT, was < BREAKING), [
                CLOCK.change(1), put('is_target', 1 * get('cooldown', ROW).eq(0), ROW),
            ]),
            when(was.eq(DESCEND), [
                put('y', get('y', ROW) - 0.5, ROW), TIMER.change(-1),
                when(TIMER.eq(0), [PHASE.set(FLY), put('vy', -0.75, ROW)]),
            ]),
            when(was.eq(FLY), [call('icz_fly_boss')]),
            when(was.eq(LOWER), [
                when(TIMER > 0, [TIMER.change(-1), put('y', get('y', ROW) - 0.5, ROW)],
                     else_=[PHASE.set(FLY)]),
            ]),
            when(all_(FINAL, PHASE > DORMANT, PHASE < BREAKING, DECK > 0, get('is_solid', DECK).eq(1)), [call('icz_move_boss_deck')]),
            when(FINAL & (was.eq(FLY) | (was.eq(LOWER) & PHASE.eq(LOWER))), [
                call('icz_tick_frost_emitters'), call('icz_position_frost'),
            ])
            if c['live'](END_BOSS) else [],
            when(was.eq(BREAKING), [TIMER.change(-1)]),
            when(was.eq(BREAKING) & (TIMER < 1), [
                _hide(ROW), PHASE.set(CLEARED),
                open_capsule(V.icz_capsule_row),
            ]),
            when(FINAL & (ROW > 0), encounter_visuals.sync_body_and_deck(c)) if c['live'](END_BOSS) else [],
        ]),
    ])


def _fight_contact(c):
    hit = boss_hit(hit=[
        when(V.homing_active | V.hit_request.eq(ROW), [V.obj_homing_hits.change(1)]),
        V.obj_boss_hp.change(-1), put('cooldown', 32, ROW), put('is_target', 0, ROW),
        when(V.obj_boss_hp.eq(DECK_DROP_HP), [
            PHASE.set(LOWER), TIMER.set(128), V.icz_nozzle_clock.set(15), call('icz_drop_boss_deck'),
        ]),
    ], defeat=[call('icz_finish_the_encounter')])
    return when(all_(FINAL, PHASE > DORMANT, PHASE < BREAKING), [
        when(get('cooldown').eq(0) & touch(24, 24), [
            when(c['attacking'](), [*hit, *encounter_visuals.sync_body(c)], else_=damage()),
        ]),
        # loc_720C6 hangs a harmful 8 by 4 half-size box eight pixels below the solid deck
        when(all_(DECK > 0, get('is_solid', DECK).eq(1), abs_(V.obj_player_dx) < 16,
                  abs_(V.player_y - (get('y', DECK) - 8)) < 15), damage()),
    ])


def _sidekick_contact(c):
    if not characters_live(c['view']):
        return []
    return [c['onKind'](END_BOSS, [when(V.s3k_p2_pass & V.obj_i.eq(ROW), [call('icz_fight_contact')])])]


def _contacts():
    return procedure('icz_contact_arena', [
        when(all_(FINAL, PHASE > DORMANT, PHASE < BREAKING), [
            V.obj_i.set(ROW), call('s3k_object_delta'), call('icz_fight_contact'),
        ]),
        when(all_(PHASE.eq(CLEARED), FINAL, V.icz_capsule_row > 0), capsule_contact(V.icz_capsule_row)),
    ],
              label='check the boss contact',
              comment='The two miniboss rows belong to different approaches on the second map. The end boss is armed after the displayed act changes.')


def _procedures(c):
    return [
        _reset(c), _release(c), _begin(c['view']['halfWidth']), _fly(), _defeat(), _move(c), _contacts(),
        _drop_deck(c), _move_deck(c), procedure('icz_fight_contact', [_fight_contact(c)]),
        *([_launch_frost(), _tick_emitters(), _position_frost(c)] if c['live'](END_BOSS) else []),
        *miniboss.procedures(c),
    ]


def _hold_player(_c):
    return when(PHASE > DORMANT, [
        when(FINAL & PHASE.eq(CLEARED), level_bound(CENTER - HALF_ARENA, CAPSULE_RIGHT),
             else_=level_bound(CENTER - HALF_ARENA, CENTER + HALF_ARENA)),
    ])


boss = {
    # the button accepts a landing even when the capsule appears around a player at the arena edge
    'kinds': {0xBC: MID_BOSS, 0xBD: END_BOSS}, 'platformKinds': [CAPSULE],
    'initRow': _init_row, 'childRows': _child_rows, 'retained': _retained,
    'declarationsAfterSprings': _declarations, 'proceduresAfterContacts': _procedures,
    'resetTail': lambda c: [call('icz_reset_arena')], 'respawnTail': lambda c: [call('icz_reset_arena')],
    'afterWindow': lambda c: [
        when(all_(V.mode.eq('play'), V.s3k_act.eq(2), ~FINAL), [call('icz_miniboss_tick')])
        if c['live'](MID_BOSS) else [], call('icz_tick_arena'),
    ],
    'afterContacts': lambda c: [
        when(~FINAL, [call('icz_miniboss_contact')]) if c['live'](MID_BOSS) else [], call('icz_contact_arena'),
    ],
    'spawnEffectTail': _spawn_frost, 'projectileHead': _frost_motion,
    'enemyContact': lambda c: [_frost_contact(c), *_sidekick_contact(c)],
}

boss_game = {'playTail': _hold_player}
