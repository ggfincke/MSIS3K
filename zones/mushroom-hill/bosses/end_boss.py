# zones/mushroom-hill/bosses/end_boss.py
# run the weather machine, repeating chase, ground capsule and flying battery pickup

from engine.core.acts import for_act
from engine.core.animate import cx, cy, flicker, row, swing, swing_setup
from engine.core.blocks import L, V, abs_, add, broadcast, call, declare, floor, list_, procedure, repeat, when
from engine.core.tables import read_table
from engine.game import bound_left, bound_right, level_bound, shift_frame
from engine.objects.kinds import in_source_range, source_range_offset
from engine.objects.rows import all_, damage, get, on_screen, put
from engine.objects.runtime import hold_pose, shift_birds
from engine.player import assist, sidekick
from engine.player.characters import CHAR, P2, characters_live, source_radius
from engine.player.physics import boss_rebound
from engine.world.shake import SCREEN_SHAKE_ARRAY
from zones.mushroom_hill.bosses.miniboss import boss_touch

BODY, ROBO, HULL = 'mhz-eggmobile', 'mhz-robo-head', 'mhz-weather'
PILLAR, SPIKE, CAP = 'mhz-pillar', 'mhz-spike-ball', 'mhz-capsule'
SHIP, PROP, HITBOX = 'mhz-airship', 'mhz-propeller', 'mhz-weather-hitbox'
ANIMALS = ('animal-squirrel', 'animal-chicken')
ACT_KINDS = {(2, 147): BODY}
NOT_PORTED = {}
EFFECTS = {
    'sfx_mhz_weather': 'weather-machine', 'sfx_mhz_rising': 'mhz-rising', 'sfx_mhz_dash': 'mhz-dash',
    'sfx_mhz_siren': 'robotnik-siren', 'sfx_mhz_airship': 'large-ship',
}
ACT_EFFECTS = {2: list(EFFECTS)}

# ChildObjDat_76982 in y-up coordinates, ObjDat3_76940 and sub_7673E
JET_X, JET_Y, TAIL_X, TAIL_Y, MACHINE_X, MACHINE_Y, NOSE_X, NOSE_Y = read_table(
    'zones/mushroom-hill/assets/tables/bosses-end-boss.json', 'childOffsets', tuple, 8)
MACHINE_FRAMES = read_table('zones/mushroom-hill/assets/tables/bosses-end-boss.json', 'machineFrames', tuple, 3)
ARMOUR_FRAMES = read_table('zones/mushroom-hill/assets/tables/bosses-end-boss.json', 'armourFrames', tuple, 3)

# offsets from the placement, in draw order
BACK, PILOT, ROBOT, COVER, FRONT, NOSE, JET, MACHINE, SPARK, LIGHT, BEAM = 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12
POST, TRUNK, BALL, SCRAP, ANIMAL, CAPSULE, BUTTON, PIECE, FLAME, BAY, ROTOR, END = (
    16, 17, 18, 24, 30, 39, 40, 41, 46, 47, 64, 66)
OFF, WEATHER, BROKEN, RISE, HOVER, DASH, WAIT, CHASE, ESCAPE, CRASH, DROP = range(11)
PAN, RESCUE, OPEN, RESULTS, WATCH, FLY, RUN, LOOK, JUMP, GRAB, DONE = range(11, 22)
PHASE, ENTRY, TIME, FLASH = V.mhz_end_phase, V.mhz_end_entry, V.mhz_end_wait, V.mhz_end_flash
SPEED, LEFT, LOOPS = V.mhz_end_speed, V.mhz_end_left, V.mhz_end_loops
AUTO, CLEAR, FIRE = V.mhz_end_scroll, V.mhz_end_clear, V.mhz_end_fire
PART, AGE, SHIFT = V.mhz_end_part, V.mhz_end_age, V.mhz_end_shift
HULL_HIT, NOSE_HIT = V.mhz_end_hull_hit, V.mhz_end_nose_hit
MUSIC, EASE = V.mhz_end_music, V.mhz_end_ease
SHIP_X, SHIP_Y, SHIP_V = V.mhz_end_ship_x, V.mhz_end_ship_y, V.mhz_end_ship_speed
BOB, VERTICAL, DIR = V.mhz_end_bob, V.mhz_end_vertical, V.mhz_end_direction
CHUNK = V.mhz_end_chunk
STATE = ('phase', 'entry', 'wait', 'flash', 'hull_hit', 'nose_hit', 'speed', 'left', 'loops', 'scroll', 'clear',
         'fire', 'part', 'age', 'shift', 'music', 'ease', 'ship_x', 'ship_y', 'ship_speed', 'bob', 'vertical',
         'direction', 'chunk', 'sound', 'pattern', 'slope', 'offset', 'took_off', 'running', 'target', 'boss_x')


def _init(r, placement, act, *, assets, **_):
    if r['kind'] != BODY:
        return
    if act != 2 or placement['label'] != 'Obj_MHZEndBoss':
        raise ValueError('Unexpected Mushroom Hill end boss placement')
    data = next(asset['mhzEndMotion'] for asset in assets if 'mhzEndMotion' in asset)
    r.update(active=0, visible=0, frame=10, mhz_end=data, x=r['x'] + 0xC0)


def _children(root, placement, act, *, rows):
    if root['kind'] != BODY:
        return
    base, motion = len(rows), root['mhz_end']

    def child(kind, frame, dx=0, dy=0, *, width=16, top=8):
        x, y = root['x'] + dx, root['y'] + dy
        rows.append({'kind': kind, 'parent': base, 'frame': frame, 'source': placement['index'],
                     'x': x, 'y': y, 'origin_x': x, 'origin_y': y, 'active': 0, 'visible': 0,
                     'width': width, 'top': top, 'flip': 1, 'flip_y': 1})

    child(HULL, 2)
    child(BODY, 0)
    child(ROBO, 0)
    child(HULL, 1)
    child(HULL, 3)
    child(HITBOX, 0)
    child(HULL, 17)
    child(HULL, 17)
    for frame in MACHINE_FRAMES:
        child(HULL, frame, MACHINE_X, MACHINE_Y)
    for dx, dy in zip(motion['beamX'], motion['beamY'], strict=True):
        child(HULL, 14, MACHINE_X + dx, MACHINE_Y + dy)
    child(PILLAR, 0)
    child(PILLAR, 1)
    for frame in range(2, 5):
        child(SPIKE, frame)
        child(SPIKE, frame)
    for frame in range(18, 24):
        child(HULL, frame)
    dx, dy = 0x4640 - root['x'], -0x320 - root['y']
    for i, offset in enumerate(motion['animalX']):
        child(ANIMALS[i % 2], 2, dx + offset, dy + 4)
    child(CAP, 0, dx, dy, width=32, top=24)
    child(CAP, 5, dx, dy + 36, width=16, top=4)
    for offset, frame in zip(motion['pieceX'], motion['pieceFrames'], strict=True):
        child(CAP, frame, dx + offset, dy + 8)
    child(BODY, 6)
    for i in range(17):
        child(SHIP, i % 2 if i < 16 else 2)
    child(PROP, 5)
    child(PROP, 5)
    if len(rows) != base + END - 1:
        raise ValueError('Mushroom Hill end boss child rows shifted')


def _root(c):
    return next(i for i, r in enumerate(c['rows'], 1) if 'mhz_end' in r)


def _declarations(c):
    if not c['has'](2):
        return []
    motion = c['rows'][_root(c) - 1]['mhz_end']
    return [*[declare('mhz_end_' + key) for key in STATE],
            list_('s3k_shake_array', SCREEN_SHAKE_ARRAY),
            list_('mhz_end_spikes', motion['spikeCycle']), list_('mhz_end_heights', motion['spikeY']),
            list_('mhz_end_sparks', motion['spark']), list_('mhz_end_lights', motion['light'])]


def _show(n, on=1):
    return [put('active', on, n), put('visible', on, n)]


def _at(n, x, y):
    return [put('x', x, n), put('y', y, n)]


def _group(first, count, on):
    return [PART.set(first), repeat(count, [*_show(PART, on), PART.change(1)])]


def _phase(phase, delay=0):
    return [PHASE.set(phase), TIME.set(delay)]


def _move(n, gravity=0):
    return [*_at(n, get('x', n) + get('vx', n), get('y', n) + get('vy', n)),
            put('vy', get('vy', n) - gravity, n) if gravity else []]


def _reset(b):
    return procedure('mhz_reset_weather', [
        V.obj_boss_hp.set(0), V.s3k_shake_timed.set(0), V.s3k_shake_offset.set(0),
        [V['mhz_end_' + name].set(0) for name in STATE],
        V.obj_i.set(b), repeat(END, [
            call('s3k_object_home'), *_show(V.obj_i, 0), put('is_target', 0), V.obj_i.change(1),
        ]),
        [[put('is_platform', 1, n), put('is_solid', 1, n)] for n in (b + CAPSULE, b + BUTTON)],
    ], label='reset the weather machine and chase')


def _respawn(c):
    clear_p2_prio = [P2.s3k_player_priority.set(0)] if characters_live(c['view']) else []
    return for_act(c['acts'], 2, [when(PHASE > OFF, [
        call('mhz_reset_weather'), V.obj_boss_started.set(0), V.obj_boss_defeated.set(0),
        V.s3k_ctrl_locked.set(0), V.s3k_boss_camera_lock.set(0), V.s3k_transition_lock.set(0),
        V.s3k_player_priority.set(0), *clear_p2_prio,
        V.s3k_music_override.set(''), call('camera_reset'),
    ])])


def _weather(b, motion):
    top, bottom, left, right, lock_y, _, lock_x, _ = motion['arena']
    x, y = V.camera_native_x, V.camera_native_y
    within = all_(
        ~(floor(x) < cx(left)), ~(floor(x) > cx(right)),
        ~(floor(0 - y) < top + 0x70), ~(floor(0 - y) > bottom + 0x70),
    )
    spark = L.mhz_end_sparks[AGE % len(motion['spark']) + 1]
    return procedure('mhz_start_weather', [
        when(ENTRY.eq(OFF) & within, [
            *_phase(WEATHER), AGE.set(0), V.obj_boss_started.set(1), V.obj_boss_defeated.set(0),
            V.obj_boss_hp.set(9), SPEED.set(4 + V.s3k_char.eq(CHAR['knuckles'])),
            V.s3k_cam_min_x.set(floor(x)), V.s3k_cam_max_x.set(cx(lock_x)), V.s3k_cam_min_y.set(cy(lock_y)),
            *_show(b), *_group(b + MACHINE, POST - MACHINE, 1), put('is_target', 1, b + MACHINE),
        ]),
        when(PHASE.eq(WEATHER), [
            # only a live tick reaches motion. defer the sound and rng until both riders have touched the switch
            V.mhz_end_sound.change(-1),
            put('frame', spark, b + SPARK), put('visible', add(0, spark > 0), b + SPARK),
            put('frame', L.mhz_end_lights[AGE % len(motion['light']) + 1], b + LIGHT),
            PART.set(b + BEAM), repeat(4, [put('frame', 13 + floor((AGE + 2) / 2) % 4, PART), PART.change(1)]),
        ]),
        when(ENTRY.eq(BROKEN) & TIME.eq(0), [
            *_show(b + MACHINE, 0), *_phase(RISE, 36), put('vy', 2, b), broadcast('sfx_mhz_rising'),
        ]),
        when(ENTRY.eq(RISE), [*_move(b), when(TIME.eq(0), [*_phase(HOVER, 64), *swing_setup(row(b))])]),
        when(ENTRY.eq(HOVER) & TIME.eq(0), [
            *_phase(DASH, 64), FIRE.set(1), put('vx', 4, b), broadcast('sfx_mhz_dash'),
        ]),
        when(ENTRY.eq(DASH) & TIME.eq(0), [
            *_phase(WAIT), *_at(b, 0x4180, -0x2E0), put('vx', 0, b),
            V.mhz_end_target.set(cx(0x45A0)), EASE.set(1),
        ]),
    ], label='break the weather machine and take off',
       comment='Strike the small machine above the pilot to start the fight. The child signals the parent at tick end, '
               'so the rise starts 65 ticks after the hit, rises for 36 and hovers for 64 before the dash.')


def _draw_boss(b, view):
    x, y = get('x', b), get('y', b)
    face = V.mhz_end_offset
    flash = 24 * all_(FLASH > 1, flicker(view, FLASH).eq(0), ~V.opt_flash)
    jets = ((JET_X, JET_Y), (TAIL_X, TAIL_Y))
    return procedure('mhz_link_weather_parts', [
        face.set(floor(AGE / (6 + 10 * (SPEED.eq(5)))) % 2),
        when(FLASH > 1, [face.set(2)]), when(PHASE.eq(CRASH) | PHASE.eq(DROP), [face.set(3)]),
        [[*_at(b + i, x, y + 28), put('frame', face, b + i), put('flip', get('flip', b), b + i),
          *_show(b + i, add(0, enabled))] for i, enabled in ((PILOT, SPEED.eq(4)), (ROBOT, SPEED.eq(5)))],
        when(PHASE < CRASH, [
            [[*_at(b + i, x, y), *_show(b + i), put('frame', frame + flash, b + i)]
             for i, frame in zip((BACK, COVER, FRONT), ARMOUR_FRAMES, strict=True)],
            *_at(b + NOSE, x + NOSE_X, y + NOSE_Y), put('active', 1, b + NOSE),
            # nearby and draw lists already read the rows, so keep both jets live and queue the next visible one
            [[*_at(b + JET + i, x + dx, y + dy), put('active', FIRE, b + JET + i),
              put('visible', add(0, FIRE & flicker(view, V.stage_ticks + 1).eq(i)), b + JET + i)]
             for i, (dx, dy) in enumerate(jets)],
        ]),
    ], label='attach the pilot, armour and exhaust',
       comment='The two jets alternate draw visibility for the profile rate while gameplay damage uses counter bit 0.')


# sub_76782 runs after TouchResponse: hull takes precedence over nose for $1C(a0), only one hit point is lost per
# flash window, flash decrements immediately so final hit enters escape at tick 31 and moves on tick 32
def _hit_tick(b, view):
    face = V.mhz_end_offset
    flash = 24 * all_(FLASH > 1, flicker(view, FLASH).eq(0), ~V.opt_flash)
    zero_vx = [when(SHIFT.eq(1), [V.vx.set(0)])]
    if characters_live(view):
        zero_vx.append(when(SHIFT.eq(2), [P2.vx.set(0)]))
    return procedure('mhz_boss_hit_tick', [
        when((HULL_HIT > 0) | (NOSE_HIT > 0) | (FLASH > 0), [
            when(FLASH.eq(0), [
                when((V.obj_boss_hp > 2) | ~(PHASE < WAIT), [V.obj_boss_hp.change(-1)]),
                FLASH.set(32), broadcast('sfx_boss_hit'),
                put('is_target', 0, b), put('is_target', 0, b + NOSE),
                SHIFT.set(HULL_HIT), when(SHIFT.eq(0), [SHIFT.set(NOSE_HIT)]),
                *zero_vx,
            ]),
            HULL_HIT.set(0), NOSE_HIT.set(0),
            face.set(floor(AGE / (6 + 10 * (SPEED.eq(5)))) % 2),
            when(FLASH > 1, [face.set(2)]),
            [put('frame', face, b + i) for i in (PILOT, ROBOT)],
            [put('frame', frame + flash, b + i)
             for i, frame in zip((BACK, COVER, FRONT), ARMOUR_FRAMES, strict=True)],
            FLASH.change(-1),
            when(FLASH.eq(0), [
                when(V.obj_boss_hp.eq(1), [
                    *_phase(ESCAPE), FIRE.set(0), put('vx', SPEED, b), AGE.set(0),
                    *_show(b + JET, 0), *_show(b + JET + 1, 0),
                ], else_=[put('is_target', 1, b), put('is_target', 1, b + NOSE)]),
            ]),
        ]),
    ], label='resolve hits and step the boss flash',
       comment='The hull and nose share one hit point and a 32-tick flash. Count the hit tick so escape starts '
               'moving on tick 32.')


def _break_switch(b):
    # child runs after parent (CreateChild1_Normal), so parent loads $3F on hit + 1 and rises on hit + 65
    return [*_phase(BROKEN, 65), put('is_target', 0), *_group(b + SPARK, POST - SPARK, 0),
            V.mhz_end_sound.set(0), V.mhz_season.set(0), MUSIC.set(91), broadcast('boss_music_fade')]


def bird_targets(c):
    if not c['has'](2):
        return {}
    b = _root(c)
    armed = all_(PHASE > WEATHER, PHASE < ESCAPE, FLASH.eq(0), get('is_target').eq(1), V.obj_boss_hp > 1)
    targets = {
        kind: {'vulnerable': armed & flag.eq(0) & V.obj_i.eq(b + offset), 'owner': b,
               'hit': [flag.set(3), put('is_target', 0, b + offset)]}
        for kind, offset, flag in ((BODY, 0, HULL_HIT), (HITBOX, NOSE, NOSE_HIT))
    }
    switch = all_(PHASE.eq(WEATHER), V.obj_i.eq(b + MACHINE), get('is_target').eq(1))
    targets[HULL] = {'vulnerable': switch, 'owner': b, 'hit': _break_switch(b)}
    return targets


# childobjdat_76982 puts the machine before the nose. check its box from either row since draw order is reversed
def _switch_touch(c, machine):
    radius = source_radius(characters_live(c['view']))
    dx = floor(get('x', machine)) - floor(V.player_x)
    dy = floor(0 - get('y', machine)) - floor(0 - V.player_y) + radius - V.collision_radius
    return (~(abs_(dx) > 16 + 8) & ~(abs_(dy) > radius + 24 - 3)) | V.hit_request.eq(machine)


def _contact(c):
    if not c['has'](2):
        return []
    b = _root(c)
    homing = V.homing_active | V.hit_request.eq(V.obj_i)
    last = V.obj_boss_hp.eq(2) & ~(PHASE < WAIT)
    rider = 1 + V.s3k_p2_pass if characters_live(c['view']) else 1
    armed = all_(PHASE > OFF, PHASE < ESCAPE, FLASH.eq(0))
    no_boss_hit = ~HULL_HIT.eq(rider) & ~NOSE_HIT.eq(rider)
    switch_first = all_(PHASE.eq(WEATHER), get('active', b + MACHINE), _switch_touch(c, b + MACHINE))
    switch = [when(homing, [V.obj_homing_hits.change(1)]), *boss_rebound(sound=False), *_break_switch(b)]

    def hit_part(offset, flag):
        return [when(homing, [V.obj_homing_hits.change(1)]), *boss_rebound(sound=False, last=last),
                flag.set(rider), put('is_target', 0, b + offset)]

    def strike(index, width, height, action):
        return when(all_(V.obj_i.eq(b + index), boss_touch(c, width, height) | V.hit_request.eq(V.obj_i)), [
            when(c['attacking'](), action, else_=damage()),
        ])

    return [
        c['onKind'](BODY, [when(armed & HULL_HIT.eq(0) & ~NOSE_HIT.eq(rider), [
            strike(0, 24, 24, hit_part(0, HULL_HIT)),
        ])]),
        c['onKind'](HITBOX, [when(all_(armed, NOSE_HIT.eq(0), ~HULL_HIT.eq(rider), ~switch_first), [
            strike(NOSE, 24, 40, hit_part(NOSE, NOSE_HIT)),
        ])]),
        c['onKind'](HULL, [
            when(all_(V.obj_i.eq(b + MACHINE), no_boss_hit, switch_first), [
                when(c['attacking'](), switch, else_=damage()),
            ]),
            # loc_76698 checks V_int_run_count bit 0 directly for jet hurt, separate from profile draw flicker
            when(all_(V.obj_i.eq(b + JET + (V.stage_ticks % 2)), armed, FIRE, no_boss_hit,
                      ~V.obj_shield.eq(5), boss_touch(c, 8, 8)),
                 damage()),
        ]),
        c['onKind'](SPIKE, [when(no_boss_hit & get('frame').eq(3) & boss_touch(c, 8, 8), damage())]),
    ]


def _repeat_track(c, b):
    chars = characters_live(c['view'])
    previous, effect = [], []
    if c['view']['interpolated']:
        ids = ['camera_x', 'player_x', 'target_x'] + (['s3k_p2_player_x'] if chars else [])
        effect = L.hfr_prev_x.replace(PART, L.hfr_prev_x[PART] - 512)
        previous = [*[V['hfr_prev_' + key].change(-512) for key in ids],
                    PART.set(b), repeat(MACHINE, [effect, PART.change(1)]),
                    PART.set(b + TRUNK), repeat(SCRAP - TRUNK, [effect, PART.change(1)])]
    return [
        LEFT.change(-512), LOOPS.change(1), shift_frame(-512, 0, with_sidekick=chars), shift_birds(-512, 0), previous,
        put('x', get('x', b) - 512, b),
        PART.set(c['firstProjectile']), repeat(16, [
            when(get('state', PART).eq(5), [put('x', get('x', PART) - 512, PART), effect]), PART.change(1),
        ]),
        when(PHASE.eq(ESCAPE), [CLEAR.set(1)]),
    ]


def _push(rec):
    return when(floor(rec.player_x) < LEFT + 24, [
        rec.player_x.set(LEFT + 24 + rec.player_x % 1), rec.ground_speed.set(SPEED),
    ], else_=[
        when(~(floor(rec.player_x) < LEFT + 192), [rec.player_x.set(LEFT + 192 + rec.player_x % 1)]),
    ])


def _scroll(c, b):
    x = V.camera_native_x
    partner = when(sidekick.passing(), [_push(P2)]) if characters_live(c['view']) else []
    return procedure('mhz_scroll_chase', [
        when(EASE > 0, [
            V.s3k_cam_max_x.change(floor(EASE / 4)), EASE.change(1),
            when(~(V.s3k_cam_max_x < V.mhz_end_target), [V.s3k_cam_max_x.set(V.mhz_end_target), EASE.set(0)]),
        ]),
        when(all_(PHASE > DASH, PHASE < CRASH, AUTO.eq(0), ~(x < cx(0x3F00))), [
            AUTO.set(1), EASE.set(0), LEFT.set(floor(x) - 160), V.s3k_boss_camera_lock.set(1),
            V.s3k_cam_min_y.set(cy(0x280)), V.s3k_cam_max_y.set(cy(0x280)),
        ]),
        when(AUTO.eq(1), [
            LEFT.change(SPEED),
            when(~(LEFT < 0x4280), [
                when(V.mhz_end_running, [
                    AUTO.set(2), *_group(b + POST, SCRAP - POST, 0),
                ], else_=_repeat_track(c, b)),
            ]),
        ], else_=[when(AUTO.eq(2), [LEFT.change(SPEED)])]),
        when((AUTO > 0) & (AUTO < 3), [
            when(~(LEFT < 0x4420), [LEFT.set(0x4420), AUTO.set(3)]),
            V.s3k_cam_min_x.set(LEFT + 160), V.s3k_cam_max_x.set(LEFT + 160),
            # loc_5569e pushes both players on the final clamped step too
            when(AUTO.eq(3), [V.s3k_cam_max_x.set(cx(0x45A0))]),
            _push(V), partner,
        ]),
    ], label='scroll the repeating track',
       comment='Keep both runners 24 to 192 pixels from the left. Each lap moves the track, players and boss '
               'back 512 pixels. The first wrap after the last hit removes the spikes. The next exit runs straight on.')


def _spikes(b):
    # sub_5550C samples the 48-line perspective ramp at 47, 40, 30 and 17 lines
    slope, pattern = V.mhz_end_slope, V.mhz_end_pattern
    delta = LEFT - 0x4180

    def column(line):
        return LEFT + (56 - LEFT + floor(slope * line / 65536)) % 512

    layers = []
    for depth, line in enumerate((40, 30, 17)):
        n = b + BALL + depth * 2
        layers += [
            *_at(n, column(line), L.mhz_end_heights[pattern * 4 + 3 - depth]), *_show(n),
            *_at(n + 1, column(line), L.mhz_end_heights[3 - depth]), *_show(n + 1, add(0, pattern.eq(4))),
        ]
    return procedure('mhz_spin_spikes', [
        when(~(LEFT < 0x4040), [
            SHIFT.set(delta - floor(delta * 0xAC00 / 65536) - 24),
            slope.set(floor(abs_(SHIFT) * 65536 / 48) * (1 - 2 * (SHIFT < 0))),
            *_at(b + POST, 0x4238, -0x2F0), *_show(b + POST),
            *_at(b + TRUNK, column(47), -0x300), *_show(b + TRUNK),
            when(CLEAR, _group(b + BALL, 6, 0), else_=[
                pattern.set(L.mhz_end_spikes[1 + LOOPS % 16 + 16 * SPEED.eq(5)]), *layers,
            ]),
        ]),
    ], label='spin the spike balls around the pillar',
       comment='Each depth follows a different scroll line. Only the middle ball hurts. Knuckles can get two '
               'rows of balls on the same lap.')


def _chase(b):
    return procedure('mhz_fly_weather', [
        when((ENTRY > RISE) & (ENTRY < CRASH), [swing(row(b)), *_move(b)]),
        when(ENTRY.eq(WAIT) & ~(floor(V.camera_native_x) + 64 < floor(get('x', b))), [PHASE.set(CHASE), TIME.set(0)]),
        when(PHASE.eq(CHASE) & ~(TIME > 0), [
            FIRE.set(1 - FIRE), put('vx', SPEED - 1 + 2 * FIRE, b), TIME.set(96),
        ]),
        when((PHASE < ESCAPE) & FLASH.eq(0), [put('is_target', 1, b), put('is_target', 1, b + NOSE)]),
        when(ENTRY.eq(ESCAPE), [
            when(CLEAR & ~V.mhz_end_running, [
                V.rolling.set(0), V.facing.set(1),
                # the pad was sampled before the escape locked it. only the scripted run should reach ground input
                when(V.grounded, [
                    V.mhz_end_running.set(1), V.s3k_ctrl_locked.set(1),
                    [V['s3k_held_' + action].set(0) for action in ('up', 'down', 'jump', 'boost')],
                    V.s3k_boost_direction.set(0), V.jump_buffer.set(0),
                    V.edge_z.set(0), V.edge_x.set(0), V.edge_down.set(0),
                ]),
            ]),
            when(~(floor(get('x', b)) < 0x44D0), [
                *_phase(CRASH, 64), V.obj_boss_defeated.set(1), V.score.change(1000), V.s3k_shake_timed.set(20),
                AGE.set(0), *_group(b + BACK, MACHINE - BACK, 0),
            ]),
        ]),
    ], label='pace the chase and check for a crash',
       comment='The boss starts with nine health and alternates chase speeds every 96 ticks. Reaching $44D0 crashes '
               'the craft and starts the 20-tick horizontal screen shake.')


def _explode(n, *, capsule=False):
    slot = V.obj_projectile_slot
    return [
        V.obj_i.set(n), V.obj_effect_type.set(4 if capsule else 5), call('s3k_spawn_effect'),
        when(slot > 0, [
            SHIFT.set(floor(V.s3k_rng_seed / 65536)), when((V.s3k_rng_seed % 65536).eq(0), [SHIFT.set(0x2A6D)]),
            call('s3k_random_number'),
            *_at(slot, get('x', n) + V.s3k_rng_word % 64 - 32, get('y', n) - SHIFT % 64 + 32),
            broadcast('sfx_hit' if capsule else 'sfx_boss_explosion'),
        ]),
    ]


def _throw(first, count, start, motion):
    return [[*_show(first + i), put('vx', motion['vx'][start + i], first + i),
             put('vy', motion['vy'][start + i], first + i)] for i in range(count)]


def _fragments(first, count, view):
    return [PART.set(first), repeat(count, [
        when(get('active', PART), [
            *_move(PART, 56 / 256), put('visible', flicker(view, AGE), PART),
            when(get('y', PART) < V.camera_y - 272, _show(PART, 0)),
        ]), PART.change(1),
    ])]


def _crash(b, motion, view):
    return procedure('mhz_crash_weather', [
        when(ENTRY.eq(BROKEN) & (TIME % 3).eq(0), _explode(b + MACHINE)),
        when((ENTRY.eq(ESCAPE) | ENTRY.eq(CRASH)) & (AGE % 3).eq(0), _explode(b)),
        when(ENTRY.eq(CRASH) & TIME.eq(0), [
            *_phase(DROP), put('vx', 0, b), put('vy', 2, b),
            # the boss flag clears during the fall, before the level music can resume
            V.s3k_music_override.set('fade'), broadcast('boss_music_fade'), MUSIC.set(-121),
            PART.set(b + SCRAP), repeat(6, [*_at(PART, get('x', b), get('y', b)), PART.change(1)]),
            *_throw(b + SCRAP, 6, 2, motion),
        ]),
        when(ENTRY.eq(DROP), [
            *_move(b, 56 / 256), when(floor(0 - get('y', b)) > floor(0 - V.camera_native_y) + 176, [
                *_phase(PAN), AUTO.set(0), V.obj_boss_started.set(0), *_group(b, MACHINE, 0),
                *_show(b + CAPSULE), *_show(b + BUTTON),
            ]),
        ]),
        when((ENTRY > CRASH) & (ENTRY < RESCUE), _fragments(b + SCRAP, 6, view)),
        when(ENTRY.eq(PAN), [
            LEFT.change(4), when(~(LEFT < 0x45A0), [
                LEFT.set(0x45A0), *_phase(RESCUE), V.s3k_ctrl_locked.set(0), V.mhz_end_running.set(0),
            ]),
            V.s3k_cam_min_x.set(LEFT + 160), V.s3k_cam_max_x.set(LEFT + 160),
        ]),
    ], label='scatter the wreckage and reveal the capsule')


# loc_8683E & loc_86854 -> loc_86888: ObjCheckFloorDist at y_radius 8 every moving tick, then coarse x delete
def _animals(c, b):
    x, y, target = get('x', PART), get('y', PART), SHIFT
    partner = []
    if characters_live(c['view']):
        closer = abs_(floor(P2.player_x) - floor(x)) < abs_(target - floor(x))
        # find_sonictails compares horizontal distances even while tails flies back in. ties stay with player one
        partner = when((V.s3k_sidekick > 0) & closer, [target.set(floor(P2.player_x))])
    return procedure('mhz_free_animals', [
        PART.set(b + ANIMAL), repeat(9, [
            when(get('active', PART), [
                when(get('timer', PART) > 0, [put('timer', get('timer', PART) - 1, PART)], else_=[
                    *_move(PART, 32 / 256),
                    V.obj_i.set(PART), put('y', y + 4, PART), call('s3k_animal_floor'), put('y', y - 4, PART),
                    when(V.s3k_animal_d1 < 0, [
                        put('y', y - V.s3k_animal_d1, PART), put('vy', get('range', PART), PART),
                        target.set(floor(V.player_x)), partner,
                        put('flip', 2 * ((floor(x) < target) & (PHASE < WATCH)) - 1, PART),
                        put('vx', 2 * get('flip', PART), PART),
                    ]),
                    put('frame', 1 - floor(V.stage_ticks / 8) % 2, PART),
                ]),
                SHIFT.set(source_range_offset(c['view'], x)),
                when(~in_source_range(c['view'], SHIFT), _show(PART, 0)),
            ]), PART.change(1),
        ]),
    ], label='let the animals jump free',
       comment='Shift y by 4 so s3k_animal_floor checks at the 8 px capsule radius. Waiting and moving animals '
               'delete only by coarse x range, with no vertical cutoff.')


def _capsule(c, b, motion):
    rider = V.grounded & V.obj_standing.eq(b + BUTTON)
    if characters_live(c['view']):
        rider = rider | all_(sidekick.passing(), P2.grounded, P2.obj_standing.eq(b + BUTTON))
    release = []
    for i, dx in enumerate(motion['animalX']):
        n = b + ANIMAL + i
        speed = motion['animalSpeed'][i % 4]
        release += [*_show(n), put('timer', 8 * i + 1, n), put('range', speed, n),
                    put('vx', -2 if dx < 0 else 2, n), put('vy', speed, n), put('flip', -1 if dx < 0 else 1, n)]
    # loc_86820 draws on the open tick without Sprite_CheckDelete; insert ahead of the capsule in row order
    admit = [
        SHIFT.set(L.obj_slots.index_of(b + CAPSULE)), PART.set(b + ANIMAL), repeat(9, [
            when(on_screen(c, 80, 70, PART), [
                when(SHIFT > 0, [L.obj_slots.insert(SHIFT, PART), SHIFT.change(1)],
                     else_=[L.obj_slots.append(PART)]),
            ]), PART.change(1),
        ]),
    ]
    return procedure('mhz_open_capsule', [
        when(ENTRY.eq(RESCUE) & rider, [
            *_phase(OPEN, 65), put('frame', 12, b + BUTTON), put('frame', 1, b + CAPSULE),
            *_throw(b + PIECE, 5, 1, motion), *release, *admit, *_explode(b + CAPSULE, capsule=True),
        ]),
        when(ENTRY.eq(OPEN), [
            *_fragments(b + PIECE, 5, c['view']),
            when((TIME > 46) & ((65 - TIME) % 3).eq(0), _explode(b + CAPSULE, capsule=True)),
            when(~(TIME > 0) & V.grounded, [
                *_phase(RESULTS), V.s3k_transition_lock.set(0), call('s3k_results_start'),
            ]),
        ]),
        when((ENTRY > RESCUE) & (ENTRY < GRAB), [call('mhz_free_animals')]),
    ], label='open the capsule and start results',
       comment='Either player can press the button. Admit on-screen animals ahead of the capsule so the open '
               'tick draws them at home, then wait 65 ticks and for the lead player to land before tallying.')


def _results_done(c, other):
    if not c['has'](2):
        return other
    return when(PHASE.eq(RESULTS), [
        assist.drop() if characters_live(c['view']) else [],
        call('s3k_machinery_reset'), call('s3k_cancel_air_moves'),
        V.s3k_transition_state.set(0), V.s3k_transition_lock.set(0), V.s3k_ctrl_locked.set(1),
        V.s3k_player_priority.set(1),
        *([P2.s3k_player_priority.set(1)] if characters_live(c['view']) else []),
        V.s3k_music_override.set(''), broadcast('music_start'),
        *_phase(WATCH, 448), AGE.set(0), EASE.set(1), V.mhz_end_target.set(cx(0x5000)),
        SHIP_X.set(64), SHIP_V.set(0.25), SHIP_Y.set(128),
        BOB.set(0), VERTICAL.set(0x4C0 / 65536), DIR.set(1), V.mhz_end_took_off.set(0),
    ], else_=other)


def _propeller(slot, x):
    # sub_54fec wraps the hardware sprite coordinate before removing its 128 px origin
    left = floor(V.camera_native_x) - 160
    distance = x - left - 0x1E0 - floor(SHIP_X)
    return when(~(distance < 0), [
        *_at(slot, left + (distance + 0x5C) % 512 - 128, SHIP_Y - 0x280 - 216),
        put('frame', 5 + floor(AGE / 3) % 3, slot), *_show(slot),
    ])


def _airship(b):
    lifted = V.mhz_end_took_off
    return procedure('mhz_move_airship', [
        SHIFT.set(floor(SHIP_X)), V.mhz_end_offset.set(SHIP_Y),
        SHIP_V.change(0xC0 / 65536), SHIP_X.change(0 - SHIP_V),
        when(lifted & VERTICAL.eq(0x2800 / 65536), [
            # the ship starts ten ticks after results and draws the old height on each climb step
            SHIP_Y.set(133 + floor(BOB)),
            when(((AGE - 10) % 4).eq(0), [BOB.change(1)]),
        ], else_=[
            BOB.change(VERTICAL), when(~(BOB * DIR > 0), [
                DIR.set(0 - DIR), VERTICAL.set(DIR * (0x2800 / 65536)), BOB.set(0),
            ], else_=[VERTICAL.change(DIR * (-0xC0 / 65536))]),
            SHIP_Y.set(133 + floor(BOB)),
        ]),
        when(floor(SHIP_X) < -0x3E5, [lifted.set(1)]),
        when((V.stage_ticks % 16).eq(1), [broadcast('sfx_mhz_airship')]),
        when(ENTRY.eq(GRAB), [
            V.player_x.change(SHIFT - floor(SHIP_X)), V.player_y.change(SHIP_Y - V.mhz_end_offset),
        ]),
        CHUNK.set(0x3F00 + 64 - 0x1E0 - floor(SHIP_X)), PART.set(b + BAY), repeat(17, [
            *_at(PART, CHUNK, SHIP_Y - 0x280 - 192), *_show(PART), CHUNK.change(128), PART.change(1),
        ]),
        _propeller(b + ROTOR, 0x46B8), _propeller(b + ROTOR + 1, 0x45B8),
    ], label='bring in Flying Battery',
       comment='The upper plane is drawn as moving hull sections. Once the player grabs the ship, apply the same '
               'whole-pixel changes in both axes to the rider.')


def _steer(axis):
    return [V.input_axis.set(axis), V.s3k_raw_input_axis.set(axis), V.s3k_held_right.set(axis),
            V.s3k_held_left.set(0), V.facing.set(1)]


def _stop():
    return [*_steer(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.rolling.set(0)]


def _departure(b, view):
    x, y = get('x', b), get('y', b)
    return procedure('mhz_watch_pilot', [
        when(ENTRY.eq(WATCH), [
            when(TIME.eq(0), [
                *_phase(FLY), *_show(b), *_at(b, 0x45A0 - 64, -0x280 - 64), put('flip', -1, b),
                put('vx', 4, b), put('vy', 0, b), put('flip', -1, b + FLAME), broadcast('sfx_mhz_siren'),
            ]),
        ]),
        when(ENTRY.eq(FLY), [
            V.mhz_end_boss_x.set(floor(x)),
            SHIFT.set(add(0, floor(x) > floor(V.camera_native_x) - 32)), *_move(b),
            put('vy', get('vy', b) + SHIFT / 16, b),
            *_at(b + FLAME, x - 30, y), put('active', 1, b + FLAME), put('visible', flicker(view, AGE), b + FLAME),
            when(~(floor(0 - y) > floor(0 - V.camera_native_y) - 176), [
                *_group(b, 4, 0), *_show(b + FLAME, 0), *_phase(RUN),
            ]),
        ]),
        when(ENTRY.eq(WATCH) | ENTRY.eq(FLY), [
            V.s3k_held_up.set(1),
            V.facing.set(1 - 2 * (ENTRY.eq(WATCH) | (V.mhz_end_boss_x < floor(V.player_x)))),
        ]),
        when(ENTRY.eq(RUN), [
            # loc_763c4 stops at the reached position, including any overshoot
            when(V.player_x < 0x4778, [
                *_steer(1), when(V.grounded & V.s3k_push_side.eq(1), [TIME.set(31), V.jump_buffer.set(6)]),
                when(TIME > 0, [V.s3k_held_jump.set(1)]),
            ], else_=[*_stop(), *_phase(LOOK)]),
        ]),
    ], label='watch the pilot then run under the ship')


def _board(b):
    return procedure('mhz_board_airship', [
        when(ENTRY.eq(LOOK), [
            V.s3k_held_up.set(1),
            when(V.mhz_end_took_off & V.grounded, [
                LEFT.set(floor(V.camera_native_x) - 160), *_phase(JUMP), V.s3k_held_up.set(0),
                V.s3k_held_jump.set(1), V.ground_speed.set(2), call('physics_jump'),
            ]),
        ]),
        when(ENTRY.eq(JUMP), [
            V.s3k_held_jump.set(1), when(~(V.vy > 0), [
                # loc_76404 falls through to loc_76456, counting the grab as the first tick
                *_phase(GRAB, 0x5F), V.s3k_transition_lock.set(2), *_stop(),
                V.facing.set(-1), V.obj_standing.set(0), broadcast('sfx_grab'),
            ]),
        ]),
        when(PHASE.eq(GRAB), [
            *hold_pose('hang', b + BAY, -1, V.player_x, V.player_y + 21), V.obj_player_pose_ticks.change(1),
        ]),
    ], label='grab the airship',
       comment='Jump at the ship signal. At the apex grab the hull and ride for 96 ticks including the grab.')


def _partner(c, ordinary):
    if not c['has'](2):
        return ordinary
    return [when(PHASE.eq(GRAB), [
        V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
        when(ENTRY.eq(GRAB), [V.player_x.change(1), V.player_y.change(1)]),
        V.facing.set(1), V.grounded.set(0), V.vy.set(1),
        V.s3k_char_state.set(1), V.s3k_char_timer.set(1), V.rolling.set(0), call('s3k_char_pose'),
    ], else_=[
        when(V.mhz_end_running | ((PHASE > RESCUE) & (PHASE < GRAB)), [
            [V['s3k_held_' + action].set(0) for action in ('left', 'right', 'jump', 'boost', 'up', 'down')],
        ]),
        when(PHASE.eq(WATCH) | PHASE.eq(FLY) | PHASE.eq(LOOK), [V.s3k_held_up.set(1)]),
        ordinary,
        when(PHASE.eq(WATCH) | PHASE.eq(FLY), [
            V.facing.set(1 - 2 * (PHASE.eq(WATCH) | (V.mhz_end_boss_x < floor(V.player_x)))),
        ]),
    ])]


def _tick():
    return procedure('mhz_run_weather', [
        ENTRY.set(PHASE), AGE.change(1), when(TIME > 0, [TIME.change(-1)]),
        when(MUSIC > 0, [MUSIC.change(-1), when(MUSIC.eq(0), [broadcast('boss_music_start')])], else_=[
            when(MUSIC < 0, [MUSIC.change(1), when(MUSIC.eq(0), [
                V.s3k_music_override.set(''), broadcast('music_start'),
            ])]),
        ]),
        when((ENTRY > DASH) | (EASE > 0), [call('mhz_scroll_chase')]),
        when((ENTRY > OFF) & (ENTRY < CRASH), [call('mhz_fly_weather')]),
        when(ENTRY < WAIT, [call('mhz_start_weather')]),
        when(AUTO.eq(1), [call('mhz_spin_spikes')]),
        when(ENTRY.eq(BROKEN) | ((ENTRY > CHASE) & (ENTRY < RESCUE)), [call('mhz_crash_weather')]),
        when(V.mhz_end_running, [
            when(V.player_x < 0x4600, _steer(1), else_=[V.player_x.set(0x4600 + V.player_x % 1), *_stop()]),
        ]),
        when((ENTRY > PAN) & (ENTRY < GRAB), [call('mhz_open_capsule')]),
        when((ENTRY > RESULTS) & (ENTRY < DONE), [
            when(AGE > 10, [call('mhz_move_airship')]),
            when(ENTRY < LOOK, [call('mhz_watch_pilot')]), when(ENTRY > RUN, [call('mhz_board_airship')]),
        ]),
        when(((PHASE > OFF) & (PHASE < PAN)) | PHASE.eq(FLY), [call('mhz_link_weather_parts')]),
    ], label='run the weather machine encounter')


def _procedures(c):
    if not c['has'](2):
        return []
    b, view = _root(c), c['view']
    motion = c['rows'][b - 1]['mhz_end']
    return [_reset(b), _tick(), _weather(b, motion), _draw_boss(b, view), _hit_tick(b, view), _chase(b), _scroll(c, b),
            _spikes(b), _crash(b, motion, view), _capsule(c, b, motion), _animals(c, b), _airship(b),
            _departure(b, view), _board(b)]


# ShakeScreen_Setup's timed branch (engine/world/shake.py w/o sfx_rumble_2) for MHZ2_ScreenEvent's horizontal shake
def _game_procedures(c):
    if not c['has'](2):
        return []
    ticks = V.s3k_shake_timed
    offset = L.s3k_shake_array[ticks + 1]
    if c['view']['ticksPerFrame'] > 1:
        offset = abs_(offset) * (1 - 2 * flicker(c['view'], ticks))
    return [procedure('mhz_shake_crash', [
        when(all_(V.s3k_dead.eq(0), ticks > 0, ~ENTRY.eq(ESCAPE)), [
            ticks.change(-1), V.s3k_shake_offset.set(offset),
        ], else_=[V.s3k_shake_offset.set(0)]),
    ], label='step the crash screen shake',
       comment='The foreground reads the offset before the background updates it. Start one tick after impact '
               'and taper from 5 to 1 px over 20 ticks. At 30 fps alternate direction each drawn frame.')]


def _camera(c):
    return for_act(c['acts'], 2, [
        when((AUTO > 0) | PHASE.eq(PAN) | ((PHASE > LOOK) & (PHASE < DONE)), [
            V.camera_native_x.set(LEFT + 160), V.camera_x.set(LEFT + 160),
        ]),
        when((PHASE > DASH) & (PHASE < DONE), [
            V.camera_native_y.set(cy(0x280)), V.camera_y.set(cy(0x280)),
        ]),
    ])


def _play_tail(c):
    return for_act(c['acts'], 2, [
        when((PHASE > OFF) & (PHASE < WATCH), level_bound(bound_left(), bound_right())),
    ])


def _after_players(c):
    sound = V.mhz_end_sound
    return for_act(c['acts'], 2, [
        # loc_7654a still runs on a fatal contact if the switch survived
        when(PHASE.eq(WEATHER) & (sound < 0), [
            call('s3k_random_number'), sound.set(8 + V.s3k_rng_word % 16), broadcast('sfx_mhz_weather'),
        ]),
        when(V.s3k_dead.eq(0) & (PHASE > OFF) & (PHASE < ESCAPE), [call('mhz_boss_hit_tick')],
             else_=[HULL_HIT.set(0), NOSE_HIT.set(0)]),
        when(PHASE.eq(WATCH) | PHASE.eq(FLY) | PHASE.eq(LOOK), [
            V.s3k_look_state.set(1), V.s3k_look_ticks.set(AGE),
        ]),
        # loc_7645e calls startnewlevel once. finish both riders before releasing the controls and changing zones
        when(PHASE.eq(GRAB) & TIME.eq(0), [
            PHASE.set(DONE), EASE.set(0), V.s3k_shake_timed.set(0), V.s3k_shake_offset.set(0),
            call('mhz_pollen_reset'),
            V.s3k_transition_lock.set(0), V.s3k_ctrl_locked.set(0), V.s3k_boss_camera_lock.set(0),
            V.s3k_player_hold.set(0), V.s3k_player_priority.set(0),
            *([P2.s3k_player_priority.set(0)] if characters_live(c['view']) else []),
            V.obj_controlled.set(0),
            V.obj_player_pose.set(''), V.obj_player_pose_object.set(0), V.obj_player_pose_ticks.set(0),
            call('s3k_start_new_level'),
        ]),
    ])


def draw_pass(c):
    if not c['has'](2):
        return 0
    b, n = _root(c), V.obj_row
    # loc_8683e moves each animal in front of the capsule one tick before it starts moving
    freed = (n > b + ANIMAL - 1) & (n < b + CAPSULE) & get('timer', n).eq(0)
    wreckage = (n > b + SCRAP - 1) & (n < b + ANIMAL)
    ship = (n > b + FLAME) & (n < b + END)
    return 2 * (n.eq(b + POST) | wreckage | freed | ship)


family = {
    'invisible': [HITBOX], 'travel': {BODY: 0xC00}, 'initRow': _init, 'childRows': _children,
    'retained': lambda r, rows: 'mhz_end' in r or (bool(r.get('parent')) and 'mhz_end' in rows[r['parent'] - 1]),
    'declarationsAfterSprings': _declarations, 'proceduresAfterContacts': _procedures, 'enemyContact': _contact,
    'resetTail': lambda c: for_act(c['acts'], 2, [call('mhz_reset_weather')]),
    'respawnTail': _respawn,
    'afterWindow': lambda c: for_act(c['acts'], 2, [
        when(V.mode.eq('play') & V.s3k_dead.eq(0), [call('mhz_run_weather')]),
    ]),
}

game = {
    'stageState': lambda c: {'s3k_shake_timed': 0, 's3k_shake_offset': 0} if c['has'](2) else {},
    'gameProcedures': _game_procedures,
    'stageStart': lambda c: [PHASE.set(OFF), AUTO.set(0), V.s3k_shake_timed.set(0), V.s3k_shake_offset.set(0)]
                  if c['has'](2) else [],
    'cameraTick': lambda c: for_act(c['acts'], 2, [call('mhz_shake_crash')]) if c['has'](2) else [],
    'cameraLock': _camera, 'playTail': _play_tail, 'resultsDone': _results_done,
    'sidekickMove': _partner, 'afterPlayers': _after_players,
    'viewShake': lambda c: for_act(c['acts'], 2, [when(V.opt_shake, [
        V.s3k_shake_x.change(V.s3k_shake_offset), V.camera_x.change(V.s3k_shake_offset),
    ])]),
}
