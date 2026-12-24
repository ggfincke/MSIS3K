# zones/launch-base/events/tower_cutscene.py
# stage knuckles' bomb throw, the rising tower blasts and the barrier on the upper route

from engine.core.tables import read_frames, read_table
from engine.player import assist
from engine.core.animate import RANDOM_RESEED, animate_multi_delay, cx, cy
from engine.core.blocks import L, V, broadcast, call, declare, floor, list_, procedure, repeat, when
from engine.player.characters import P1, P2, characters_live
from engine.objects.cutscene_knuckles import CUTSCENE_KNUCKLES, MUSIC_FADE
from engine.objects.rows import abs_, all_, by_act, get, put
from engine.player.physics import carried_tick

ACTOR, TRIGGER, BOMB = 'lbz-tower-knuckles', 'lbz-tower-trigger', 'lbz-tower-bomb'
COLUMN, BURST, BARRIER = 'lbz-tower-blast-column', 'lbz-tower-burst', 'lbz-tower-barrier'
ACT_KINDS = {(1, 130): ACTOR}
NOT_PORTED = {}
EFFECTS = {'sfx_missile_throw': 'missile-throw', 'sfx_boss_explosion': 'explode'}
MUSIC_INTROS = {'knuckles': 'knuckles-intro'}
MUSIC_TRACKS = ('knuckles-intro', 'knuckles')

NEW, ARMED, WINDUP, THROW, PAUSE, LAUGH, SHAKE, RUN = range(8)
ANIMS = CUTSCENE_KNUCKLES['animations']
THROW_PAIRS = ANIMS['byte_666C3']['multiDelay']
THROW_ANIM = animate_multi_delay([n for pair in THROW_PAIRS for n in pair] + [0xF4], 0x16)
# Animate_Raw advances before reading, including the first frame after a script change
RUN_FRAMES = ANIMS['byte_6669F']['frames']
LAUGH_INTRO = ANIMS['byte_666B9']['frames'][1:]
LAUGH_LOOP = ANIMS['byte_666BF']['frames']
BURST_SCRIPT = (*read_frames('zones/launch-base/assets/tables/events-tower_cutscene.json', 'BURST_TIMINGS', 14), 0xF4)
BURST_ANIM = animate_multi_delay(BURST_SCRIPT, 0)
# Go_Delete_Sprite marks this callback update for deletion, then Obj_BossExplosionAnim still draws
BURST_FRAMES = [*BURST_ANIM['frames'][1:], BURST_ANIM['frames'][-1]]
COLUMN_X = read_table('zones/launch-base/assets/tables/events-tower_cutscene.json', 'COLUMN_X', tuple, 4)
SLOTS_PER_COLUMN = (len(BURST_FRAMES) + 2) // 3
CHILD_KINDS = (TRIGGER, BOMB, COLUMN, BURST, BARRIER)


def _init_row(row, placement, act, **_):
    if row['kind'] == ACTOR:
        if (act, placement['subtype']) != (1, 0x14):
            raise ValueError('unexpected Launch Base tower cutscene subtype')
        row.update(visible=0, width=0x1C, top=0x18, frame=0x16)


def _children(row, placement, act, *, rows, **_):
    if row['kind'] != ACTOR:
        return
    parent = len(rows)
    x, y = row['x'], row['y']

    def child(kind, x, y, *, subtype=0, width=0, top=0):
        rows.append({**row, 'kind': kind, 'x': x, 'y': y, 'origin_x': x, 'origin_y': y, 'parent': parent,
                     'active': 0, 'frame': 0, 'flip': 1, 'flip_y': 1, 'subtype': subtype,
                     'width': width, 'top': top})

    child(TRIGGER, x - 0x40, y)
    child(BOMB, x - 8, y + 0x10, width=8, top=8)
    for index, column_x in enumerate(COLUMN_X):
        child(COLUMN, column_x, -0x1A0, subtype=index)
    for index, column_x in enumerate(COLUMN_X):
        for _ in range(SLOTS_PER_COLUMN):
            child(BURST, column_x, -0x1A0, subtype=index, width=12, top=12)
    child(BARRIER, *read_table('zones/launch-base/assets/tables/events-tower_cutscene.json', 'BARRIER_AT', tuple, 2), width=0x40, top=0x100)


def _home(c):
    if not c['has'](1):
        return []
    return [when(c['rowIs'](ACTOR, *CHILD_KINDS), [
        put('visible', 0), put('range', 0),
        when(c['rowIs'](*CHILD_KINDS), [put('active', 0)]),
    ])]


def _clear_holds(chars):
    return [
        when(V.lbz_knux_p1_hold, [V.obj_boss_controlled.set(0), V.obj_controlled.set(0)]),
        when(V.lbz_knux_p2_hold, [P2.obj_controlled.set(0)]) if chars else [],
        V.lbz_knux_p1_hold.set(0), V.lbz_knux_p2_hold.set(0), V.lbz_cutscene_lock.set(0),
    ]


def _reset(c):
    return [*_clear_holds(characters_live(c['view'])), V.lbz_knux_palette.set(0),
            when(V.s3k_music_override.eq('knuckles') | ((V.lbz_knux_music_wait > 0) & V.s3k_music_override.eq('fade')),
                 [V.s3k_music_override.set('')]),
            V.lbz_knux_music_wait.set(0), V.lbz_knux_ease_x.set(0), V.lbz_knux_ease_y.set(0),
            V.lbz_knux_rendered.set(0)]


def _respawn(c):
    def reset_cast(row, index):
        if row['kind'] == ACTOR:
            count = 4 + len(COLUMN_X) * (1 + SLOTS_PER_COLUMN)
            return [V.obj_i.set(index), repeat(count, [call('s3k_object_home'), V.obj_i.change(1)])]
        return []

    return [*_reset(c), by_act(c['rows'], c['rowRanges'], reset_cast)]


def _coarse_x():
    return floor(get('x') / 128) - floor((V.camera_native_x - cx(0) - 128) / 128)


def _arm(chars):
    top = floor((0 - V.camera_native_y - 0x70) / 128) * 128
    y = floor(0 - get('y'))
    within_load = all_(~(_coarse_x() < 0), _coarse_x() < 6, ~(y < top - 128), ~(y > top + 512))
    skip = ~(floor(V.player_x) < get('x'))
    if chars:
        skip = skip | V.s3k_char.eq(2)
    return when(within_load, [when(skip, [put('active', 0)], else_=[
        put('visible', 1), put('state', ARMED), put('active', 1, V.obj_i + 1),
        V.s3k_cam_max_y.set(cy(0xA0)), V.lbz_knux_palette.set(1),
    ])])


def _at_trigger(rec):
    x, y = floor(rec.player_x) - get('x'), floor(0 - rec.player_y) + get('y')
    return all_(~(x < -0x40), x < 0x40, ~(y < -0x30), y < 0x30)


def _trigger_contact(p2, chars):
    # the live record is player two inside his contact pass
    hold = [V.lbz_knux_p2_hold.set(1), V.obj_controlled.set(1)] if p2 else [
        assist.drop() if chars else [], V.lbz_knux_p1_hold.set(1), V.obj_boss_controlled.set(1),
    ]
    return when(_at_trigger(P1), [
        V.lbz_cutscene_lock.set(1), [] if p2 else put('range', 1, get('parent')),
        when(V.s3k_dead.eq(0), [*hold, V.facing.set(1)]),
    ])


def _trigger(chars):
    # a dead player skips the ordinary contact pass, but still signals the trigger before its routine test
    p2 = when((V.s3k_sidekick > 0) & ~P2.s3k_dead.eq(0) & _at_trigger(P2), [
        V.lbz_cutscene_lock.set(1),
    ]) if chars else []
    return when(get('active', get('parent')).eq(1), [
        when(~P1.s3k_dead.eq(0) & _at_trigger(P1), [put('range', 1, get('parent')), V.lbz_cutscene_lock.set(1)]), p2,
    ], else_=[put('active', 0)])


def boss_player_tick(c):
    return [when(V.lbz_knux_p1_hold, carried_tick([V.facing.set(1)], clear=False))] if c['has'](1) else []


def sidekick_move(c, ordinary):
    if not c['has'](1):
        return ordinary
    return [when(V.lbz_knux_p2_hold, [V.obj_controlled.set(1), *carried_tick([V.facing.set(1)], clear=False),
                                      call('s3k_char_carried_pose')], else_=ordinary)]


def player_contacts(c, ordinary, *, sidekick=False):
    if not c['has'](1):
        return ordinary
    held = V.lbz_knux_p2_hold if sidekick else V.lbz_knux_p1_hold
    return [when(~held, ordinary)]


def front(row):
    return row['kind'] in (ACTOR, BOMB, BURST)


def _begin_throw():
    bomb = V.obj_i + 2
    return [put('state', PAUSE), put('timer', 16), broadcast('sfx_missile_throw'), put('active', 1, bomb),
            put('visible', 1, bomb), put('vx', -2, bomb), put('vy', 4, bomb)]


def _start_blasts():
    return [V.lbz_story_shake.set(1), *[put('active', 1, V.obj_i + 3 + i) for i in range(len(COLUMN_X))]]


def _wait_then(actions):
    return [put('timer', get('timer') - 1), when(get('timer').eq(0), actions)]


def _laugh():
    tick = get('range')
    return [put('frame', L.lbz_knux_laugh_frames[floor(tick / 8) % 2 + 1]),
            when(tick < 16, [put('frame', L.lbz_knux_laugh_intro[floor(tick / 8) + 1])]),
            put('range', tick + 1)]


def _native_view():
    dx = floor(get('x')) - floor(V.camera_native_x)
    dy = floor(0 - get('y')) - floor(0 - V.camera_native_y) - V.lbz_shake_offset
    return all_(~(dx < -188), dx < 188, ~(dy < -136), dy < 136)


def _leave(chars):
    return [*_clear_holds(chars), V.lbz_knux_palette.set(0), V.lbz_knux_ease_x.set(1),
            V.lbz_knux_ease_y.set(1), put('visible', 0), put('active', 0)]


def _actor(chars):
    phase, tick = V.lbz_knux_phase, get('timer')
    return [
        phase.set(get('state')),
        when(phase.eq(NEW), [_arm(chars)]),
        when(phase.eq(ARMED) & get('range').eq(1), [
            put('state', WINDUP), put('timer', 60), V.lbz_knux_music_wait.set(91), *MUSIC_FADE(),
        ]),
        when(phase.eq(WINDUP), _wait_then([put('state', THROW), put('timer', 0)])),
        when(phase.eq(THROW), [put('timer', tick + 1),
                              when(tick.eq(THROW_ANIM['end']), _begin_throw(), else_=[
                                  put('frame', L.lbz_knux_throw_frames[tick]),
                              ])]),
        when(phase.eq(PAUSE), _wait_then([put('state', LAUGH), put('timer', 128),
                                         put('range', 0), put('frame', 0x1C)])),
        when(phase.eq(LAUGH) | phase.eq(SHAKE), [*_laugh(), *_wait_then([
            when(phase.eq(LAUGH), [put('state', SHAKE), put('timer', 96), *_start_blasts()],
                 else_=[put('state', RUN), put('range', 0)]),
        ])]),
        when(phase.eq(RUN), [when(V.lbz_knux_rendered, [
            put('x', get('x') + 2), put('frame', L.lbz_knux_run_frames[(floor(get('range') / 5) + 1) % 8 + 1]),
            put('range', get('range') + 1),
        ], else_=_leave(chars))]),
        V.lbz_knux_rendered.set(_native_view()),
        when((get('state') > NEW) & get('active').eq(1) & ((_coarse_x() < 0) | (_coarse_x() > 5)), [
            put('x', get('home_x')), put('frame', 0x16),
            put('state', NEW), put('range', 0), put('visible', 0), put('active', 0, V.obj_i + 1),
        ]),
    ]


def _bomb():
    # the child's initialization falls through to MoveSprite_LightGravity on the same update
    y = floor(0 - get('y')) - floor(0 - V.camera_native_y) + 112
    return [when(get('state').eq(0), [put('state', 1), broadcast('sfx_missile_throw')]),
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - 0.125),
            when((_coarse_x() < 0) | (_coarse_x() > 5) | (y < -128) | (y > 384), [
                put('active', 0), put('visible', 0),
            ])]


def _make_burst():
    # Random_Number returns the new sum in d0.low and leaves the old seed's high word in d0.high
    slot, old_high = V.lbz_knux_burst_slot, V.lbz_knux_random_high
    return [
        slot.set(get('parent') + 7 + get('subtype') * SLOTS_PER_COLUMN + (31 - get('range')) % SLOTS_PER_COLUMN),
        old_high.set(floor(V.s3k_rng_seed / 65536)),
        when((V.s3k_rng_seed % 65536).eq(0), [old_high.set(RANDOM_RESEED >> 16)]),
        call('s3k_random_number'), put('x', get('x') + V.s3k_rng_word % 64 - 32, slot),
        put('y', get('y') + 32 - old_high % 64, slot), put('timer', 0, slot), put('active', 1, slot),
        put('visible', 1, slot), broadcast('sfx_boss_explosion'),
    ]


def _column():
    return when(get('state').eq(0), [put('state', 1), put('range', 32), put('timer', 1)], else_=[
        put('y', get('y') + 4), *_wait_then([
            put('range', get('range') - 1), when(get('range').eq(0), [put('active', 0)],
                                                else_=[put('timer', 3), call('lbz_knux_make_burst')]),
        ]),
    ])


def _burst():
    return [put('timer', get('timer') + 1), when(get('timer') > len(BURST_FRAMES), [
        put('active', 0), put('visible', 0),
    ], else_=[put('frame', L.lbz_knux_burst_frames[get('timer')])])]


def _ease_camera():
    right, bottom = V.s3k_cam_max_x, V.s3k_cam_min_y
    ticks = V.lbz_knux_ease_x
    # LevelSizeLoad moves the native bottom two pixels, or eight near its edge while P1 is airborne
    cam_y = floor(0 - V.camera_native_y)
    target_y = cy(0x148)
    return [
        when(ticks > 0, [right.change(floor(ticks / 4)), ticks.change(1),
                         when(~(right < cx(0x3B60)), [right.set(cx(0x3B60)), ticks.set(0)])]),
        when(V.lbz_knux_ease_y, [
            when(bottom < target_y, [
                when(cam_y > -target_y, [bottom.set(0 - floor((cam_y - 0x70) / 2) * 2 - 0x70)]),
                bottom.change(2),
            ], else_=[when(bottom > target_y, [
                when(~V.grounded & ~(cam_y + 8 < 0 - bottom), [bottom.change(-8)], else_=[bottom.change(-2)]),
            ])]),
            when(bottom.eq(target_y), [V.lbz_knux_ease_y.set(0)]),
        ]),
    ]


def _barrier_lifetime(c):
    row = next((i for i, row in enumerate(c['rows'], 1) if row['kind'] == BARRIER), None)
    if row is None:
        return []
    remove = [put('active', 0, row)]
    for rec in (P1, P2) if characters_live(c['view']) else (P1,):
        remove.append(when(rec.obj_standing.eq(row), [rec.obj_standing.set(0), rec.grounded.set(0)]))
    return [when(V.lbz_barrier_active, [
        when(~(floor(V.camera_native_x) < cx(0x3D80)), [V.lbz_barrier_active.set(0), *remove], else_=[
            put('active', 1, row),
            when(L.obj_nearby.index_of(row).eq(0), [L.obj_nearby.append(row)]),
        ]),
    ], else_=[when(get('active', row).eq(1), remove)])]


def _after_window(c):
    if not c['has'](1):
        return []
    trigger = next((i for i, row in enumerate(c['rows'], 1) if row['kind'] == TRIGGER), None)
    # the source checks both players even when the sidekick reaches the trigger outside player one's neighborhood
    admit_trigger = when(get('active', trigger).eq(1) & L.obj_nearby.index_of(trigger).eq(0), [
        L.obj_nearby.append(trigger),
    ]) if trigger is not None else []
    return [when(V.s3k_act.eq(1), [
        when(V.lbz_knux_music_wait > 0, [V.lbz_knux_music_wait.change(-1), when(V.lbz_knux_music_wait.eq(0), [
            V.s3k_music_override.set('knuckles'), broadcast('music_start'),
        ])]),
        call('lbz_knux_ease_camera'),
        admit_trigger, *_barrier_lifetime(c),
    ])]


def _barrier_side():
    penetration = V.lbz_barrier_side
    return [
        when(((penetration > 0) & ~(V.vx < 0)) | ((penetration < 0) & (V.vx < 0)), [
            V.vx.set(0), V.ground_speed.set(0),
        ]),
        V.player_x.change(0 - penetration),
        when(V.grounded, [when(floor(V.player_x) < get('x'), [V.s3k_push_side.set(1)],
                               else_=[V.s3k_push_side.set(-1)])]),
    ]


def _barrier_vertical():
    vertical, side = V.lbz_barrier_depth, V.lbz_barrier_side
    top_span = (floor(V.player_x) - get('x') + 0x40) % 65536 < 0x80
    land = [
        V.player_y.change(vertical - 3),
        when(~(V.vy > 0), [V.obj_standing.set(V.obj_i), V.surface_angle.set(0), V.grounded.set(1),
                            V.ground_speed.set(V.vx), V.vy.set(0), V.s3k_ground_attached.set(0),
                            V.air_action_used.set(0), V.air_boost_used.set(0), V.homing_active.set(0)]),
    ]
    underside = when(V.grounded & V.vy.eq(0), [
        when(abs_(side) < 16, _barrier_side(), else_=[call('physics_respawn')]),
    ], else_=[when(~V.grounded | (V.vy > 0), [
        V.player_y.change(vertical), V.vy.set(0), when(~V.grounded, [V.ground_speed.set(0)]),
    ])])
    return when(vertical < 0, [underside], else_=[when((vertical < 16) & top_span, land)])


def _barrier_contact(chars):
    # SolidObject_cont uses the rolling radius above the box and the standing radius below it
    side, depth = V.lbz_barrier_side, V.lbz_barrier_depth
    normal = 19 - 4 * V.s3k_char.eq(1) if chars else 19
    radius = normal + (14 - normal) * (V.rolling | (V.spin_charge > 0))
    dx = floor(V.player_x) - get('x')
    native_dy = floor(0 - V.player_y) + get('y')
    half = radius + 0x100
    riding = when(V.grounded & ((dx + 0x4B) % 65536 < 0x96), [
        V.player_y.change(floor(0 - V.player_y) + get('y') + half),
    ], else_=[V.obj_standing.set(0), V.grounded.set(0)])
    fresh = [
        side.set(dx + 0x4B), depth.set((native_dy + half + 4) % 4096),
        when(all_(~(side < 0), ~(side > 0x96), depth < half + 0x100 + normal), [
            when(side > 0x4B, [side.change(-0x96)]),
            when(depth > half, [depth.change(0 - half - 0x100 - normal - 4)]),
            when((abs_(side) > abs_(depth)) | ~(abs_(depth) > 4), [_barrier_vertical()], else_=_barrier_side()),
        ]),
    ]
    return [when(V.lbz_barrier_active & V.s3k_dead.eq(0), [
        when(V.obj_standing.eq(V.obj_i), [riding], else_=fresh),
    ])]


def _motion(c):
    if not c['has'](1):
        return []
    return [c['onKind'](kind, [call(proc)]) for kind, proc in (
        (ACTOR, 'lbz_knux_perform'), (TRIGGER, 'lbz_knux_check_players'), (BOMB, 'lbz_knux_move_bomb'),
        (COLUMN, 'lbz_knux_raise_blasts'), (BURST, 'lbz_knux_animate_burst'),
    )]


def _contact(c, p2=False):
    if not c['has'](1):
        return []
    held = V.lbz_knux_p2_hold if p2 else V.lbz_knux_p1_hold
    return [c['onKind'](TRIGGER, [_trigger_contact(p2, characters_live(c['view']))]),
            c['onKind'](BARRIER, [when(~held, [call('lbz_knux_block_passage')])])]


def _declarations(c):
    if not c['has'](1):
        return []
    labels = {
        'lbz_knux_phase': 'Knuckles scene step', 'lbz_cutscene_lock': 'tower scene control lock',
        'lbz_knux_p1_hold': 'hold player one at tower', 'lbz_knux_p2_hold': 'hold Tails at tower',
        'lbz_knux_palette': 'use tower Knuckles palette', 'lbz_knux_music_wait': 'Knuckles theme delay',
        'lbz_knux_ease_x': 'tower camera release ticks', 'lbz_knux_ease_y': 'adjust tower camera depth',
        'lbz_knux_random_high': 'blast vertical random word', 'lbz_knux_burst_slot': 'tower explosion row',
        'lbz_barrier_side': 'tower barrier side overlap', 'lbz_barrier_depth': 'tower barrier vertical overlap',
        'lbz_knux_rendered': 'Knuckles was on screen',
    }
    tables = (
        ('lbz_knux_throw_frames', 'bomb throw frames', THROW_ANIM['frames'][1:]),
        ('lbz_knux_laugh_intro', 'start laughing frames', LAUGH_INTRO),
        ('lbz_knux_laugh_frames', 'keep laughing frames', LAUGH_LOOP),
        ('lbz_knux_run_frames', 'Knuckles running frames', RUN_FRAMES),
        ('lbz_knux_burst_frames', 'tower explosion frames', BURST_FRAMES),
    )
    return [*[{**declare(key), 'name': label} for key, label in labels.items()],
            *[{**list_(key, frames), 'name': label} for key, label, frames in tables]]


def _procedures(c):
    if not c['has'](1):
        return []
    chars = characters_live(c['view'])
    return [
        procedure('lbz_knux_perform', _actor(chars), label='stage the tower ambush',
                  comment='Only player one starts the scene. Knuckles throws, laughs through the blasts and runs out of the native view.'),
        procedure('lbz_knux_check_players', [_trigger(chars)], label='check the tower trigger',
                  comment='This child stays where it spawned. Either player entering it faces right and waits for Knuckles to leave.'),
        procedure('lbz_knux_move_bomb', _bomb(), label='toss the tower bomb',
                  comment='Apply the current velocity before gravity. The explosion columns run on their own timer.'),
        procedure('lbz_knux_raise_blasts', [_column()], label='raise a column of explosions',
                  comment='Rise every tick. The first burst follows setup by one tick, then a new burst appears every third tick.'),
        procedure('lbz_knux_make_burst', _make_burst(), label='scatter a tower explosion',
                  comment='One random draw supplies both offsets. Each column reuses eight rows after their last frame.'),
        procedure('lbz_knux_animate_burst', _burst(), label='animate a tower explosion'),
        procedure('lbz_knux_ease_camera', _ease_camera(), label='release the tower camera',
                  comment='The right limit accelerates by a quarter pixel per tick. The lower limit follows the level resize routine.'),
        procedure('lbz_knux_block_passage', _barrier_contact(chars), label='block the collapsed passage',
                  comment='Both players use the full invisible solid. Resolve the shallower overlap, including its landing and crush faces.'),
    ]


family = {
    'kinds': {}, 'invisible': [TRIGGER, COLUMN, BARRIER], 'initRow': _init_row, 'childRows': _children,
    'homeResets': _home, 'resetTail': lambda c: _reset(c) if c['has'](1) else [],
    'respawnTail': lambda c: _respawn(c) if c['has'](1) else [],
    'rowEach': _motion, 'afterWindow': _after_window,
    'machineryContact': _contact, 'machineryContactP2': lambda c: _contact(c, p2=True),
    'declarationsAfterSprings': _declarations, 'proceduresAfterEffects': _procedures,
}
