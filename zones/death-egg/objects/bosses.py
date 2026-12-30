# zones/death-egg/objects/bosses.py
# resolve red eye and the generated final boss parts in the live object pass

from engine.core.animate import flicker
from engine.core.blocks import L, V, abs_, broadcast, call, cos, floor, repeat, sin, when
from engine.objects.animals import ANIMAL_ROWS
from engine.objects.kinds import replace_collision
from engine.objects.rows import all_, damage, get, hit_request, put, touch
from engine.player.physics import boss_rebound

PHASE, TIME, HP = V.dez_phase, V.dez_time, V.obj_boss_hp
X, Y = V.dez_boss_x, V.dez_boss_y
N, STATE, AGE = get('range'), get('state'), get('timer')
VISIBLE = get('visible').eq(1)
READY = V.dez_hurt.eq(0) & (HP > 0)
WEAK = ('red-eye', 'finger', 'cover', 'core', 'ship')
COVER = V.dez_cover_ticks
# loc_8060C falls into loc_80634, so the opening hit is tick one of the 16 that slide the hatch from $28 to $68
OPEN = 16
# byte_8135A charges for 50 ticks before loc_80810 holds for 121. byte_81397 shows the beam for 19, then a blank
BLAST = OPEN + 50 + 121
BLAST_END = BLAST + 19
# loc_80894 waits 96 ticks. loc_8068A falls into loc_806A6, so the first closing tick already moves the hatch
CLOSE = BLAST_END + 1 + 96
SHUT = CLOSE + 15
EXPOSED = (COVER > OPEN - 1) & (COVER < CLOSE)
# players touch the list the last frame left, so the core outlasts EXPOSED by a tick. sub_8125C mutes a hit there
LATE = COVER.eq(CLOSE + 1)
CORE_OUT = (COVER > OPEN - 1) & (COVER < CLOSE + 2)
FALLING = PHASE.eq(4) & V.dez_ship.eq(0)
# loc_80A98 keeps each flame for 25 ticks and the fastest stream spawns every two ticks
FLAMES = 13
# the emerald's row is noted each tick, and the first two laser rows follow the flames behind it.
# the first is the charge halo and carries the beam's hurt box. the second is the sliding hatch
EMERALD = V.dez_emerald_row
HALO, HATCH = EMERALD + FLAMES + 1, EMERALD + FLAMES + 2
ALIASES = {
    'orb': 'red-eye', 'beam': 'red-eye', 'arm': 'finger', 'core': 'finger',
    'fire': 'finger', 'laser': 'finger', 'cover': 'finger',
    'rotor': 'red-eye', 'blade': 'red-eye',
}


def pools(c):
    if not c['has'](3):
        return []
    rows = []

    def add(kind, n, frame=0, width=16, top=16, *, flip=1):
        rows.append({'kind': kind, 'range': n, 'frame': frame, 'width': width, 'top': top,
                     'source': -8, 'x': 0, 'y': -240, 'visible': 0, 'active': 0, 'flip': flip, 'flip_y': 1})

    for i in range(32):
        add('deck', i, i % 4)
    for side in (-1, 1):
        add('arm', side, 5)
        for i in range(1, 4):
            # loc_80D18 sets collision_flags $1a -> Touch_Sizes (12, 12)
            add('finger', side * i, 0, 12, 12)
    add('cover', 0, 30, 24, 12)
    add('core', 0, 24, 32, 32)
    add('emerald', 0)
    for i in range(FLAMES):
        add('fire', i, 6, 8, 8)
    # loc_8060C mirrors the hatch. rows past it stay hidden and keep the pinned row numbers
    for i in range(6):
        add('laser', i, 30 if i else 26, 32, 32, flip=-1 if i else 1)
    # loc_80DE0 and loc_80184 set render_flags bit 0 so runner and ship face right; $0f -> (24, 24)
    add('runner', 0, flip=-1)
    add('ship', 0, 5, 24, 24, flip=-1)
    for i in range(5):
        add('debris', i, i % 3)
    return rows


def reset(c):
    if not c['has'](3):
        return []
    return [when(V.s3k_act.eq(3), [
        V.obj_i.set(c['firstProjectile']), repeat(c['firstScatteredRing'] - c['firstProjectile'], [
            call('s3k_object_home'), V.obj_i.change(1),
        ]),
        V.obj_i.set(c['firstScatteredRing'] + 32), repeat(len(pools(c)), [
            call('s3k_object_home'), put('active', 1), put('visible', 0), V.obj_i.change(1),
        ]),
        repeat(ANIMAL_ROWS, [call('s3k_object_home'), V.obj_i.change(1)]),
    ])]


def _arm_x():
    return X + N * 128 + AGE


def _hand_x():
    return get('x', V.obj_i - abs_(N)) + (abs_(N) - 2) * 32


def _deck(c):
    # a rolling 1024px strip replaces the repeated plane. each released slab falls under $1a/256 gravity
    left = floor((V.camera_x - 512) / 32)
    column = left + (N - left) % 32
    x = column * 32 + 16
    # restore a recycled slab before the proximity check, even when its previous copy fell out of range
    return x, -240 - ((V.dez_edge > 0) & (x < V.dez_edge)) * AGE * (AGE + 1) * 13 / 256


def _arm_y():
    return -88 - 110 * abs_(sin((TIME + 64 * (N < 0)) * 180 / 128))


def _rotor(c):
    angle = TIME * 360 / 192 + N * 180
    radius = 64 + V.dez_rotor_spread
    return X + radius * cos(angle), Y - 12 + radius * sin(angle)


def _blade(c):
    # ChildObjDat_7EFBC places the blade child 4px below the rotor center so frames 11..16 sit flush on top
    rx, ry = _rotor(c)
    return rx, ry - 4


def _fire_stream():
    delay, wait = V.dez_fire_delay, V.dez_fire_wait
    dx, dy, step = V.dez_fire_x, V.dez_fire_y, V.dez_fire_step
    slot, emit = V.dez_fire_slot, V.dez_fire_emit
    return [
        emit.set(0),
        when(wait > 0, [
            wait.change(-1),
            when(wait.eq(0), [
                when(step < 0, [
                    dx.change(8), step.set(-3 - step), dy.set(-207 - 8 * step.eq(-1)), wait.set(3),
                ], else_=[
                    when(floor(0 - Y - dy) < 199, [
                        # loc_809A6 indexes by the new byte counter in d0, not the doubled old counter in d1
                        step.set((step + 1) % 3), dx.change(8 - 12 * step.eq(2)),
                        dy.change(4 * step.eq(1) - 4 * step.eq(2) - 8 * step.eq(0)), wait.set(2),
                    ], else_=[step.set(-2), dy.set(-207), wait.set(3)]),
                ]),
                when(dx < 768, [slot.set((slot + 1) % FLAMES), emit.set(1)], else_=[wait.set(0)]),
            ]),
        ]),
        # opening the hatch stops new launches. an existing stream continues along the deck
        when(COVER.eq(0), [
            when(delay.eq(0), [
                broadcast('sfx_blast'), delay.set(320), wait.set(1), dx.set(176), dy.set(24), step.set(0),
            ], else_=[delay.change(-1)]),
        ]),
    ]


def _flame():
    # airborne flames follow both axes of the hull. grounded flames follow only its x position.
    dx, dy = get('vx'), get('vy')
    falling, flipped = STATE.eq(0), STATE.eq(2)
    return [
        when(PHASE.eq(3) & (HP > 0), [
            when(V.dez_fire_emit & N.eq(V.dez_fire_slot), [
                put('timer', 1), put('vx', V.dez_fire_x), put('vy', V.dez_fire_y),
                put('state', (0 - V.dez_fire_step) * (V.dez_fire_step < 0)),
                put('flip', 1 - 2 * flipped), put('frame', 12 - 6 * falling),
            ], else_=[when(AGE > 0, [
                put('timer', (AGE + 1) % 26),
                when(AGE.eq(2) | AGE.eq(4) | AGE.eq(9) | AGE.eq(14) | AGE.eq(20), [
                    put('frame', get('frame') + 1 + (flipped & AGE.eq(20))),
                    when(AGE < 5, [
                        put('vx', dx + 4 * ~falling), put('vy', dy + 4 - 8 * falling),
                    ]),
                    when(AGE.eq(14) & falling, [put('vy', dy - 4)]),
                    when(AGE.eq(20) & ~falling, [put('vx', dx + 4 * flipped), put('vy', dy - 4 + 8 * flipped)]),
                ]),
            ])]),
            put('visible', (AGE > 0) * 1),
            when(VISIBLE, [put('x', X + dx), put('y', Y * falling + dy)]),
        ], else_=[put('timer', 0), put('visible', 0)]),
    ]


def _debris(c):
    age = (TIME + N * 21) % 104
    return V.camera_x - 240 + (N * 137 + floor(TIME / 104) * 41) % 480, 48 - age * (1 + N % 4)


POSITIONS = {
    'red-eye': lambda c: (X, Y),
    'orb': lambda c: (X + 88 * cos(TIME * 2 + 45 * N), Y + 60 * sin(TIME * 2 + 45 * N)),
    'beam': lambda c: (X, Y - 30), 'rotor': _rotor, 'blade': _blade,
    'arm': lambda c: (_arm_x(), _arm_y() + 48),
    'deck': _deck, 'finger': lambda c: (_hand_x(), _arm_y()),
    'cover': lambda c: (X + 160, Y + 52), 'core': lambda c: (X + 108, Y - 8),
    'emerald': lambda c: (X + 88 * (PHASE.eq(3) | FALLING), Y - 8 - 51 * (PHASE.eq(4) & (V.dez_ship > 0))),
    'laser': lambda c: (X + 88 + 36 * (N > 0), Y - 4), 'fire': lambda c: (X + 176, Y + 24), 'debris': _debris,
    'runner': lambda c: (112 + 6 * TIME, -192), 'ship': lambda c: (X, Y),
}


def _strike(quiet=None, *, fatal_react=False):
    react = [V.dez_hurt.set(32), broadcast('sfx_boss_hit')]
    defeat = [V.obj_effect_type.set(5), call('s3k_spawn_effect'), broadcast('sfx_explode')]
    if fatal_react:
        return [HP.change(-1), *react, when(HP.eq(0), defeat)]
    # sub_80E2C, sub_8119A and sub_8125C jump straight to defeat at zero hp. a surviving late core hit
    # still clears collision_flags immediately (Touch_Enemy), so block another attacker on the same tick
    surviving = react if quiet is None else [when(~quiet, react, else_=[put('cooldown', 1)])]
    return [HP.change(-1), when(HP.eq(0), defeat, else_=surviving)]


def _beam():
    # loc_7E98C lowers the spark on even frames. Obj_Wait holds for 64, then seven frames extend the beam.
    even = (V.stage_ticks % 2).eq(0)
    return [
        put('visible', 0),
        when(PHASE.eq(3) & (HP > 0) & (TIME < V.dez_eye_until), [
            put('visible', 1),
            when(AGE < 70, [
                put('frame', 6), put('visible', 1 * (V.opt_flash | even)),
                when(AGE < 6, [
                    put('y', Y - 30 - AGE), when(even, [put('timer', AGE + 1)]),
                ], else_=[
                    put('timer', AGE + 1), put('y', Y - 36),
                    when(AGE.eq(70), [put('frame', 27)]),
                ]),
            ], else_=[
                when(AGE < 78, [put('timer', AGE + 1)]),
                when(AGE < 78, [
                    put('frame', 27 + AGE - 70), put('y', Y - 32 - (AGE - 70) * 8),
                ], else_=[
                    put('y', Y - 88),
                    when((V.stage_ticks % 32).eq(0), [broadcast('sfx_boss_panic')]),
                ]),
            ]),
        ], else_=[put('timer', 0)]),
    ]


def _arm():
    # loc_80B22..loc_80C0C track player 1 with the first surviving finger and retire once all three break
    f1, f2, f3 = get('state', V.obj_i + 1), get('state', V.obj_i + 2), get('state', V.obj_i + 3)
    dead = f1.eq(3) + f2.eq(3) + f3.eq(3)
    alive = dead < 3
    dx, step = V.obj_ax, V.obj_ay
    return [
        when(PHASE.eq(1) & (HP > 0) & alive & (get('y') > -132), [
            when(f2.eq(3), [dx.set(32 - 64 * (f1 < 3))], else_=[dx.set(0)]),
            dx.set(V.player_x - (get('x') + dx)),
            step.set(2 + 2 * dead),
            when((abs_(dx) > 4) & (abs_(dx) < 128), [
                when((dx > 0) & (AGE < 64), [put('timer', AGE + step)]),
                when((dx < 0) & (AGE > -64), [put('timer', AGE - step)]),
            ]),
            put('x', _arm_x()),
        ]),
        put('visible', (PHASE.eq(1) & (HP > 0) & alive) * 1),
    ]


def _cover():
    # the cover runs before the core in the pool, once for both players and the flock
    return [
        when(PHASE.eq(3) & (HP > 0), _fire_stream()),
        when(PHASE.eq(3) & (HP > 0) & (COVER > 0), [
            COVER.change(1),
            when(COVER.eq(OPEN), [broadcast('sfx_charging')]),
            when(COVER.eq(BLAST), [broadcast('sfx_blast')]),
            # loc_805F0 relists the hatch two ticks after it shuts, so a touch lands on the third
            when(COVER.eq(SHUT), [put('cooldown', 3)]),
        ]),
        put('visible', (PHASE.eq(3) & (HP > 0) & (COVER.eq(0) | COVER.eq(SHUT))) * 1),
    ]


def _charge(c):
    # byte_8135A lights the chamber for single ticks, and the gap between them shrinks after every second one.
    # loc_80810 then lights it on odd frames for 80 ticks and leaves the last 40 dark
    wait, pulses = AGE, get('vx')
    return when(all_(PHASE.eq(3), HP > 0, COVER > OPEN - 1, COVER < BLAST - 40), [
        when(COVER.eq(OPEN), [put('timer', 1), put('vx', 0)]),
        put('timer', wait - 1),
        put('visible', ((COVER > OPEN + 50) & flicker(c['view'], V.stage_ticks).eq(1)) * 1),
        when((COVER < OPEN + 50) & wait.eq(0), [
            put('visible', 1), put('timer', 7 - floor(pulses / 2)), put('vx', pulses + 1),
        ]),
        when(V.opt_flash, [put('visible', 1)]),
    ], else_=[put('visible', 0)])


def _hatch():
    return [
        put('visible', all_(PHASE.eq(3), HP > 0, COVER > 0, (COVER < OPEN + 1) | (COVER > CLOSE - 1)) * 1),
        # loc_806A6 runs after the core and the emerald, so both still draw on the tick it shuts
        when(COVER.eq(SHUT), [COVER.set(0), V.dez_fire_delay.set(0)]),
    ]


def hang_parts():
    # sub_81024 reads the hull again in every later slot. the core's slot comes first, so only the core trails it
    travel = V.obj_ay
    return [
        put('x', X + 88, EMERALD), put('y', Y - 8, EMERALD), put('x', X + 88, HALO), put('y', Y - 4, HALO),
        # the hatch moves four pixels a tick between $28 and $68 below the hull
        travel.set(COVER), when(COVER > OPEN, [travel.set(SHUT - COVER)]),
        put('x', X + 124, HATCH), put('y', Y - 40 - 4 * travel, HATCH),
        # the opening hit lands after this tick's draw list is made
        when(COVER.eq(1) & L.obj_slots.index_of(HATCH).eq(0), [put('visible', 1, HATCH), L.obj_slots.append(HATCH)]),
        # the last hit deletes the hatch and the charge before they draw again
        when(HP.eq(0), [put('active', 0, HALO), put('active', 0, HATCH)]),
    ]


def show(c):
    return when(V.s3k_act.eq(3) & (PHASE.eq(3) | FALLING), [call('dez_hang_parts')]) if c['has'](3) else []


def _floor(c):
    fallen = (V.dez_edge > 0) & (get('x') < V.dez_edge)
    return [
        when(fallen, [put('timer', AGE + 1)], else_=[put('timer', 0)]),
        # the 8px contact margin makes adjacent slabs meet exactly until they fall apart
        put('visible', (AGE < 64) * 1), replace_collision(c, AGE < 48, 8, 16, solid=False),
    ]


def motion(c):
    on = c['onKind']
    gun = PHASE.eq(3)
    alive = HP > 0
    shown = (gun | FALLING) & (COVER > 0)
    escaping = PHASE.eq(4) & (V.dez_ship > 0) & alive
    return [
        on('red-eye', [put('visible', ((PHASE.eq(1) | PHASE.eq(3)) & alive) * 1), put('frame', 0)]),
        on('orb', [
            put('visible', (PHASE.eq(1) & (N < HP)) * 1), put('frame', 21 + floor(TIME / 6) % 3),
        ]),
        on('beam', _beam()),
        on('rotor', [
            put('visible', (gun & alive) * 1), replace_collision(c, gun & alive, 27, 21, solid=False),
        ]),
        on('blade', [put('visible', (gun & alive) * 1), put('frame', 11 + floor(TIME / 2) % 6)]),
        on('deck', _floor(c)),
        on('arm', _arm()),
        on('finger', [
            put('visible', (PHASE.eq(1) & alive & (STATE < 3)) * 1),
            # byte_8133E runs 0 raised -> 4 slammed. sub_8117A adds $13 (19) on even hit-flash ticks
            put('frame', floor((-88 - get('y')) / 23) +
                19 * all_(~V.opt_flash, get('cooldown') > 0, (get('cooldown') % 2).eq(0))),
        ]),
        on('cover', _cover()),
        on('core', [
            # loc_80522/loc_80562 draw the core throughout the slide, and loc_80584 keeps it on the sinking hull.
            # loc_80536 lists the core the frame after OPEN, so a touch lands two ticks after OPEN
            put('visible', shown * 1),
            when(shown & ~(gun & alive & CORE_OUT), [put('cooldown', 1)]),
            when(gun & alive & COVER.eq(OPEN), [put('cooldown', 2)]),
        ]),
        on('emerald', [
            # loc_80730 draws the emerald whenever _unkFAA9 is non-zero, including while the hull sinks
            EMERALD.set(V.obj_i), put('visible', (shown | escaping) * 1),
            put('frame', (gun | FALLING) * 1),
        ]),
        on('fire', _flame()),
        on('laser', [when(N.eq(0), [_charge(c)]), when(N.eq(1), _hatch())]),
        on('runner', [
            put('visible', (PHASE.eq(0) & (TIME < 144)) * 1),
            put('frame', 2 - abs_(floor(TIME / 3) % 4 - 2)),
        ]),
        on('ship', [put('visible', escaping * 1)]),
        on('debris', [put('visible', (escaping & (V.dez_ship > 2) & ~V.opt_detail) * 1)]),
    ]


def _vulnerable(kind):
    if kind == 'finger':
        # sub_810FA only accepts hits while the slammed finger shows frame 4 (y <= -180)
        return all_(VISIBLE, ~(get('y') > -180), STATE < 3, HP > 0, get('cooldown').eq(0))
    if kind == 'cover':
        return all_(VISIBLE, PHASE.eq(3), COVER.eq(0), HP > 0, get('cooldown').eq(0))
    if kind == 'core':
        return all_(VISIBLE, PHASE.eq(3), CORE_OUT, READY, get('cooldown').eq(0))
    return VISIBLE & READY


def _hit(kind):
    if kind == 'red-eye':
        # loc_7EE94 resets the palette script on each hit but only creates the beam once
        return [
            *_strike(fatal_react=True),
            when(PHASE.eq(3) & (HP > 0), [
                when(V.dez_eye_until.eq(0), [V.dez_rotor_ticks.set(1)]),
                V.dez_eye_until.set(TIME + 1 + 10 * 4 * 8),
            ]),
        ]
    if kind == 'cover':
        return [COVER.set(1), put('visible', 0)]
    if kind == 'finger':
        return [
            put('state', STATE + 1), put('cooldown', 32), HP.change(-1), broadcast('sfx_boss_hit'),
            when(STATE.eq(3), [
                put('visible', 0), V.obj_effect_type.set(5), call('s3k_spawn_effect'), broadcast('sfx_explode'),
            ]),
        ]
    return _strike(LATE if kind == 'core' else None)


def bird_targets(c):
    return {kind: {'vulnerable': _vulnerable(kind), 'hit': _hit(kind)} for kind in WEAK}


def contact(c):
    on = c['onKind']
    parts = []
    for kind in WEAK:
        attack = [*_hit(kind), *boss_rebound(sound=False, last=HP.eq(0))]
        if kind == 'core':
            # loc_811C8 sends the attacking rider ahead of the crumbling deck
            attack.append(when((HP > 0) & ~LATE, [V.ground_speed.set(6), V.vx.set(6), V.vy.set(3)]))
        if kind == 'ship':
            # loc_80E68 clears horizontal rebound so hitting the fleeing ship keeps the player off the collapsing deck
            attack.append(when(HP > 0, [V.vx.set(0), V.ground_speed.set(0)]))
        parts.append(on(kind, [when(_vulnerable(kind) & (touch(get('width'), get('top')) | hit_request()), [
            when(c['attacking']() | (V.spin_charge > 0), attack, else_=damage()),
        ])]))
    parts.append(on('blade', [when(VISIBLE & (HP > 0) & touch(4, 8), damage())]))
    parts.append(on('fire', [when(VISIBLE & (HP > 0) & ~V.obj_shield.eq(5) & touch(get('width'), get('top')),
                                  damage())]))
    # byte_81397 holds its first frames 1 + 2 + 3 ticks before $1e. sub_80FA6 checks one rectangle at that crest.
    # the laser still runs on the core's last hit, so the beam hurts then too. world.py draws it
    # loc_8083C moves the emitter 52 pixels past the halo before HurtCharacter_Directly uses its x
    emitter_x = floor(X) + 140
    laser_x = floor(V.player_x) - emitter_x
    laser_y = floor(0 - V.player_y) - floor(0 - Y) - 8
    parts.append(on('laser', [when(all_(
        PHASE.eq(3), N.eq(0), COVER > BLAST + 5, COVER < BLAST + 10,
        ~(laser_x < 0), laser_x < 288, ~(laser_y < -32), laser_y < 32,
    ), damage(emitter_x))]))
    parts.append(on('orb', [when(VISIBLE & (HP > 0) & touch(16, 16), damage())]))
    # sub_7EB4C skips riders. Check_PlayerInRange compares the player's centre against a half-open rectangle.
    dx = floor(V.player_x) - floor(get('x'))
    dy = floor(0 - V.player_y) - floor(0 - get('y'))
    parts.append(on('beam', [when(all_(
        VISIBLE, HP > 0, AGE.eq(78), V.obj_standing.eq(0), ~(dx < -24), dx < 24, ~(dy < -72), dy < 72,
    ), damage())]))
    return parts
