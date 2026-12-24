# zones/angel-island/objects/badniks.py
# angel island's badniks family: bloominator, rhinobot, monkey dude & caterkiller jr. w/ their shots & children

from engine.core.tables import read_frames, read_table
from engine.objects.animals import ANIMAL_HIGH, ANIMAL_KIND, ANIMAL_PRIORITY, animal_state_kinds
from engine.core.animate import animate_multi_delay, animate_raw, signed_swing
from engine.core.blocks import V, add, broadcast, call, floor, list_, or_, scalar, when
from engine.core.js_compat import js_entries
from engine.objects.rows import abs_, all_, any_, damage, get, hit_request, item, on_screen, put, touch
from zones.angel_island.objects.common import SINE, defeat, floor_distance


# a literal a reset writes as a number, as zones/hydrocity/objects/registry.py's homeResets hook does
def _num(n):
    return add(0, n)


# * Random_Number is not engine/core/animate.py random_step (a 16-bit stand-in): the sway reads game.py's s3k_random_number
# (animate.py random_number), which advances RNG_seed as sonic3k.asm does & leaves its high word in s3k_rng_word
RANDOM_HOOK = {'procedure': 's3k_random_number', 'word': 's3k_rng_word'}
# the animals a defeat frees (engine/objects/animals.py): AIZ's byte_2C7BA pair, type 5 w/ PLC_Animals_AIZ's Blue Flicky at
# ArtTile_Animals1 & type 1 w/ its Chicken at ArtTile_Animals2
animals = [{'type': 5, 'art': 'animal-blue-flicky'}, {'type': 1, 'art': 'animal-chicken'}]


# floor_distance's -16..16 window covers FindFloor's reach for the callers' -1..$B accept window
def _floor_accepted():
    return all_(V.s3k_sensor_found, ~(V.s3k_sensor_distance < -1), V.s3k_sensor_distance < 12)


# Sprite_CheckDeleteTouchXY & Obj_FlickerMove keep a row while its coarse x sits within $280 of Camera_X_pos_coarse_back
# and its y within $80 above & $180 below the camera top; adaptation: the bounds hang off this view's edges, so the x
# span widens by the view's extra width and the y span keeps 128 px over the top & 160 px under the bottom
def _in_source_bounds(c):
    view, wdy = c['view'], c['wdy']

    def coarse(n):
        return floor(n / 128) * 128

    dx = coarse(get('x')) - coarse(V.camera_x - (view['halfWidth'] + 128))
    dy = wdy(get('y') - V.camera_y)
    half_height = view['height'] / 2
    return all_(~(dx < 0), ~(dx > 640 + 2 * view['halfWidth'] - 320), ~(dy > half_height + 128), ~(dy < -(half_height + 160)))


# byte_86E42 from routine 4's first tick: frame by tick (list item t is tick t) & the ticks that step to the firing
# frame; the tick of $F4 ends the volley
_BLOOM_SCRIPT = animate_multi_delay([*read_frames('zones/angel-island/assets/tables/objects-badniks.json', 'BLOOM_FRAMES', 18), 0xf4], 0)
_BLOOM_FIRES = [t for t, frame in enumerate(_BLOOM_SCRIPT['frames'])
                if frame == 3 and (t == 0 or _BLOOM_SCRIPT['frames'][t - 1] != 3)]
if _BLOOM_FIRES != [16, 46]:
    raise ValueError('Bloominator no longer fires on volley ticks 16 & 46')


# a child that runs on its spawn tick & still draws on its $F4 tick: dust tick k shows Animate_Raw call k+1's frame
# (byte_8713A skid, byte_8714A charge), a puff tick k frame k of byte_878A8 (its creation tick draws ObjDat frame 3)
def _dust_frames(script):
    raw = animate_raw(script, 4)
    frames, end = raw['frames'], raw['end']
    return [frames[min(k + 1, end - 1)] for k in range(end)]


_DUST_SKID = _dust_frames([*read_frames('zones/angel-island/assets/tables/objects-badniks.json', 'DUST_SKID_FRAMES', 14), 0xf4])
_DUST_CHARGE = _dust_frames([*read_frames('zones/angel-island/assets/tables/objects-badniks.json', 'DUST_CHARGE_FRAMES', 10), 0xf4])
_PUFF_SCRIPT = animate_multi_delay([*read_frames('zones/angel-island/assets/tables/objects-badniks.json', 'PUFF_FRAMES', 8), 0xf4], 3)['frames']
_PUFF_FRAMES = [*_PUFF_SCRIPT, _PUFF_SCRIPT[-1]]


# Swing_UpAndDown_Count's step for the caterkiller's s ({yv, cap, down}); True on the tick it reverses, which keeps the
# speed it had
def _caterkiller_swing(s):
    s['yv'], s['down'], turned = signed_swing(s['yv'], s['down'], s['cap'], 8)
    return turned


# the first 1009 ticks of the caterkiller's walk from its init tick (loc_87702): per tick its x walk, y-down offset, flip &
# whether MoveSprite2 ran
def _caterkiller_ticks():
    s = {'routine': 4, 'xv': -0x100, 'yv': 0x80, 'cap': 0x80, 'down': 0, 'count': 3}
    x = y = 0
    flip = 1
    ticks = [{'dx': 0, 'dy': 0, 'flip': 1, 'moved': 0}]
    for _ in range(1, 1009):
        moved = 1
        if s['routine'] == 4:
            if _caterkiller_swing(s):
                s['count'] -= 1
                if s['count'] < 0:
                    s.update(routine=6, cap=0x100, yv=0x100, down=0)
                    moved = 0
        elif s['routine'] == 6:
            if _caterkiller_swing(s):
                s['routine'], s['xv'] = 8, -s['xv']
                flip = -flip
        elif _caterkiller_swing(s):
            s.update(routine=4, count=3, cap=0x80, yv=0x80, down=0)
            moved = 0
        if moved:
            x += s['xv']
            y += s['yv']
        ticks.append({'dx': x / 256, 'dy': y / 256, 'flip': flip, 'moved': moved})
    return ticks


# the caterkiller's path: small bob (Swing_UpAndDown_Count +-$80 by 8), big dip (+-$100, negating x_vel & the flip) & big
# rise; a torso segment's loc_8783E counts its puff wait only on ticks MoveSprite2 ran
# * the path repeats every 504 ticks w/o drift, so one period indexed by ticks since a row's start replays it
def _caterkiller_path():
    ticks = _caterkiller_ticks()
    for t in range(505):
        for name in ['dx', 'dy', 'flip', 'moved']:
            if ticks[t][name] != ticks[t + 504][name]:
                raise ValueError('Caterkiller Jr. no longer repeats every 504 ticks')
    period = ticks[:504]
    return {'dx': [tick['dx'] for tick in period], 'dy': [tick['dy'] for tick in period],
            'flip': [tick['flip'] for tick in period], 'wait': [tick['moved'] for tick in period]}


_CAT_PATH = _caterkiller_path()


def _cat_tick(n):
    return n % 504 + 1


# SineTable (256 angles plus a quarter for the cosine) over 32: MoveSprite_CircularSimple's d2 5
_SINE = [n / 32 for n in SINE]

# the family's kinds: the four placed bodies, then the frozen children that follow their parent's row
_BODIES = ['bloominator', 'rhinobot', 'monkey-dude', 'caterkiller-jr']
_CHILDREN = ['rhinobot-dust', 'monkey-arm', 'caterkiller-segment', 'caterkiller-tail', 'caterkiller-puff']
# a caterkiller segment's start lag after the head (byte_877D2 + the init tick) by subtype/2
_SEGMENT_LAG = read_table('zones/angel-island/assets/tables/objects-badniks.json', '_SEGMENT_LAG', list, 6)


# a row's packed $38 bits: bit k of column name on row n (obj_i by default) & its setters
def _bit(name, k, n=None):
    return floor(get(name, n) / k) % 2


def _set_bit(name, k):
    return when(_bit(name, k).eq(0), [put(name, get(name) + k)])


def _clear_bit(name, k):
    return when(_bit(name, k).eq(1), [put(name, get(name) - k)])


# * one reporter object for the scratch temp, shared by every read as the js shares its one block
_TMP = V.aiz_badnik_t


def _ang(n):
    return n % 256


# the monkey dude's arm, by sonic3k.asm label: the body (parent) & parent3 (the previous link) are rows, so a link reads
# them by number. columns: range the angle $3C, vx the period $3A (the shoulder's sway sign $40), timer the countdown
# $3B (the shoulder's wait $2E), vy the $38 bits (1 coconut thrown, 2 bit 1, 4 bit 2), state the routine
def _monkey_arm(c):
    on_kind = c['onKind']
    body, p3 = get('parent'), V.obj_i - 1
    # sub_87638: Random_Number's high word gives the sway sign (bit 0) and the next wait (& $3C)
    randomize = [
        call(RANDOM_HOOK['procedure']), put('vx', 1 - 2 * (V[RANDOM_HOOK['word']] % 2)),
        put('timer', 4 * (floor(V[RANDOM_HOOK['word']] / 4) % 16)),
    ]

    # loc_87330: sway one step, turn back at the bounds ([$80,$DF] unflipped, [$20,$7F] flipped) & wait on $2E
    def sway(f):
        return [
            put('range', _ang(get('range') + get('vx'))),
            when(~(_ang(get('range') - (0x20 if f else 0x80)) < 0x60), [
                put('vx', 0 - get('vx')), put('range', _ang(get('range') + get('vx'))),
            ]),
            put('timer', get('timer') - 1), when(get('timer') < 0, randomize),
        ]

    # off_872E2, unflipped or flipped (f): raise, watch (sub_87524: sonic within $80 in x on the facing side, no y test),
    # wind-up, throw, follow-through, then sway for good
    def shoulder(f):
        def step(by, done, then):
            return [put('range', _ang(get('range') + by)), when(done(get('range')), then)]

        facing = (V.obj_player_dx < 0) if f else ~(V.obj_player_dx < 0)
        return [
            when(V.obj_phase.eq(0), [
                V.aiz_badnik_t.set(_ang(get('range') + (4 if f else -4))),
                when(~(_TMP < 0x80) if f else ~(_TMP > 0x80), [put('state', 2), *randomize], else_=[put('range', _TMP)]),
            ]),
            when(V.obj_phase.eq(2), [
                when((abs_(V.obj_player_dx) < 0x80) & facing, [put('state', 4), _set_bit('vy', 2)], else_=sway(f)),
            ]),
            when(V.obj_phase.eq(4), step(4 if f else -4, lambda a: ~(a < 0xc0) if f else ~(a > 0x40),
                                         [put('state', 6), _set_bit('vy', 4)])),
            when(V.obj_phase.eq(6), step(-8 if f else 8, lambda a: ~(a > 0x60) if f else ~(a < 0xa0),
                                         [put('state', 8), put('range', 0x60 if f else 0xa0), _clear_bit('vy', 2)])),
            when(V.obj_phase.eq(8), step(2 if f else -2, lambda a: ~(a < 0x80) if f else ~(a > 0x80),
                                         [put('state', 10), put('range', 0x80), *randomize])),
            when(V.obj_phase.eq(10), sway(f)),
        ]

    # sub_875B4: one coconut a life, once the shoulder has wound up (bit 2) & link 2's held angle is >= $7C (unflipped) or
    # < $84 (flipped); the throw spends itself even when no slot is free
    def throw_check(f):
        held = get('range', V.obj_i - 2)
        return when(all_(_bit('vy', 1).eq(0), _bit('vy', 4, V.obj_i - 4).eq(1), (held < 0x84) if f else ~(held < 0x7c)), [
            _set_bit('vy', 1), put('frame', 4), broadcast('sfx_missile_throw'), V.obj_effect_type.set(1),
            call('s3k_spawn_effect'),
        ])

    # loc_8741C & loc_8744C: on parent3's bit 1 halve the period (sub_8756A), on its clearing double it (sub_87592, which
    # only link 1 ever sees), then loc_8754C: every period ticks copy parent3's angle and hang 8 px from it
    link = [
        when(V.obj_phase.eq(0), [when(_bit('vy', 2, p3).eq(1), [
            put('state', 2), _set_bit('vy', 2), put('vx', floor(get('vx') / 2)), put('timer', 1),
        ])]),
        when(V.obj_phase.eq(2), [
            when(get('subtype').eq(8), [when(get('home_flip', body).eq(-1), [throw_check(True)], else_=[throw_check(False)])]),
            when(_bit('vy', 2, p3).eq(0), [put('state', 4), put('vx', get('vx') * 2 % 256), put('timer', 1)]),
        ]),
        put('timer', get('timer') - 1), when(get('timer').eq(0), [put('timer', get('vx')), put('range', get('range', p3))]),
        put('x', get('x', p3) + item('aiz_badnik_sine', get('range') + 1)),
        put('y', get('y', p3) - item('aiz_badnik_sine', get('range') + 65)),
    ]
    # loc_8724E: created on the body's init tick at its position, the shoulder $E to the facing side & 2 up
    created = [
        put('visible', 1), put('state', 0), put('range', 0), put('vy', 0), put('vx', get('subtype') * 2),
        put('timer', get('subtype') * 2), put('x', get('x', body)), put('y', get('y', body)),
        when(get('subtype').eq(0), [put('x', get('x', body) - 14 * get('home_flip', body)), put('y', get('y', body) + 2)]),
    ]
    running = [
        V.obj_phase.set(get('state')),
        # sub_87500: the shoulder rides 2 px over the body, 2 more while the body shows frame 1 or 2
        when(get('subtype').eq(0), [
            put('y', get('y', body) + 2 + 2 * ~get('frame', body).eq(0)),
            when(get('home_flip', body).eq(-1), shoulder(True), else_=shoulder(False)),
        ], else_=link),
    ]
    # * kind-gated: this runs in enemyMotion's non-enemy branch, where an ungated body test deletes every other row (a
    # ring's parent 0 is never active)
    return on_kind('monkey-arm', [
        when(~get('active', body).eq(1), [put('active', 0)], else_=[when(get('state', body) < 2, [put('visible', 0)], else_=[
            when(get('visible').eq(0), created, else_=running),
        ])]),
    ])


# touch sizes (Touch_Sizes $23, $B, $B, $17); every body starts hidden in Obj_WaitOffscreen
def _init_row(row, o=None, act=None, **_):
    box = read_table('zones/angel-island/assets/tables/objects-badniks.json', 'BADNIK_BOX', dict, 4).get(row['kind'])
    if box:
        row['width'], row['top'] = box
        row['visible'] = 0


# frozen: the children in the source's creation order, hidden & harmless until their parent inits
def _child_rows(row, o, act, *, rows, **_):
    parent = len(rows)

    def child(kind, extra):
        rows.append({**row, 'kind': kind, 'parent': parent, 'subtype': 0, 'frame': 0, 'enemy': 0, 'visible': 0, 'width': 8,
                     'top': 8, **extra})

    # loc_86EFC deletes the dust in AIZ2 (Current_zone_and_act 1), which the burnt act 1 map is too
    if row['kind'] == 'rhinobot' and act == 1:
        child('rhinobot-dust', {'frame': 4})
    # CreateChild4_LinkListRepeated: subtypes 0 shoulder, 2-6 links, 8 the hand holding the coconut; never mirrored
    if row['kind'] == 'monkey-dude':
        for s in range(0, 9, 2):
            child('monkey-arm', {'subtype': s, 'frame': 6 if s == 8 else 3, 'flip': 1})
    # CreateChild3_NormalRepeated: segments 0-4 torso, 6 the neck, 8 & $A the tail (monkey dude art); range keeps each
    # one's lag, then each torso segment's puff
    if row['kind'] == 'caterkiller-jr':
        for s in range(0, 11, 2):
            torso = s < 8
            child('caterkiller-segment' if torso else 'caterkiller-tail', {
                'subtype': s, 'frame': 1 if s < 6 else 2 if s == 6 else 3, 'range': _SEGMENT_LAG[s // 2],
                'width': 8 if torso else 4, 'top': 8 if torso else 4,
            })
        for s in range(0, 5, 2):
            child('caterkiller-puff', {'subtype': s, 'frame': 3})


def _declarations_after_springs(c):
    live = c['live']
    kinds = [kind for kind in [*_BODIES, *_CHILDREN] if live(kind)]
    if not kinds:
        return []
    return [
        scalar('aiz_badnik_t'), c['kindList']('aiz_badnik_kinds', kinds),
        *([list_('aiz_badnik_bloom', _BLOOM_SCRIPT['frames'][1:])] if live('bloominator') else []),
        *([list_('aiz_badnik_dust_1', _DUST_SKID), list_('aiz_badnik_dust_2', _DUST_CHARGE)] if live('rhinobot-dust') else []),
        *([*[list_('aiz_badnik_cat_' + name, items) for name, items in _CAT_PATH.items()], list_('aiz_badnik_puff', _PUFF_FRAMES)]
          if live('caterkiller-jr') else []),
        *([list_('aiz_badnik_sine', _SINE)] if live('monkey-arm') else []),
    ]


# a reload hides the row until it inits again; a child whose parent was destroyed stays gone
def _home_resets(c):
    if not any(c['live'](kind) for kind in [*_BODIES, *_CHILDREN]):
        return []
    return [when(c['inKinds']('aiz_badnik_kinds', get('kind_id')), [
        put('visible', _num(0)),
        when((get('parent') > 0) & ~get('active', get('parent')).eq(1), [put('active', _num(0))]),
    ])]


def _enemy_motion(c):
    on_kind, live = c['onKind'], c['live']

    def parent(name):
        return get(name, get('parent'))

    # states 0 & 1: Obj_WaitOffscreen until on screen, then its restore tick, then init runs the tick after
    def wait_then_init(init):
        return [
            V.obj_phase.set(get('state')),
            when(V.obj_phase.eq(0), [when(on_screen(c, 32, 32), [put('state', 1)])]),
            when(V.obj_phase.eq(1), [put('state', 2), put('visible', 1), *init]),
        ]

    # the rhinobot's dust row (act 1) follows it; type 1 skids, 2 charges
    def dust(type):
        if not live('rhinobot-dust'):
            return []
        return when(all_(c['rowIs']('rhinobot-dust', index=V.obj_i + 1), get('parent', V.obj_i + 1).eq(V.obj_i)), [
            put('state', type, V.obj_i + 1), put('timer', 0, V.obj_i + 1),
        ])

    # loc_86F74 & loc_86F58: stop, accelerate away from the old facing (bit 2 only; $40 keeps its sign, the ledge quirk),
    # turn & clear the dust (1) and next-step (4) bits
    ledge_turn = [put('vx', 0), put('range', 2 * get('flip').eq(1)), put('flip', 0 - get('flip'))]
    # sub_870CA: ObjCheckFloorDist2 4 px ahead & $10 down; -1..$B snaps y, anything else turns
    probe = floor_distance(get('x') - 4 * get('flip'), get('y') - 16)
    # loc_8701C: frame 0 accelerating forward above $80, 1 below it or skidding above $280, 2 once a skid slows, whose
    # first tick (bit 1 clear) plays sfx_Blast & spawns skid dust
    skid = [put('frame', 2), when(_bit('range', 1).eq(0), [_set_bit('range', 1), broadcast('sfx_blast'), dust(1)])]
    frames = when(get('flip').eq(-1), [
        when(_bit('range', 2).eq(1), [when(get('vx') > .5, [put('frame', 0)], else_=[put('frame', 1)])],
             else_=[when(get('vx') > 2.5, [put('frame', 1)], else_=skid)]),
    ], else_=[
        when(_bit('range', 2).eq(0), [when(~(get('vx') > -.5), [put('frame', 0)], else_=[put('frame', 1)])],
             else_=[when(~(get('vx') > -2.5), [put('frame', 1)], else_=skid)]),
    ])
    # sub_86FF8: at x_vel 0, or at the $3E cap (48 x $40) in the bit 2 direction, $34 runs: loc_86F40 turns the
    # acceleration (bit 2, $40 & $3E) & arms loc_86F58, which turns the body
    cap = get('vy') * 48
    step = when(any_(get('vx').eq(0), _bit('range', 2).eq(1) & ~(get('vx') < cap), _bit('range', 2).eq(0) & ~(get('vx') > cap)), [
        when(_bit('range', 4).eq(0), [
            put('range', get('range') + 4 + 2 * (1 - 2 * _bit('range', 2))), put('vy', 0 - get('vy')),
        ], else_=[
            put('flip', 0 - get('flip')), put('range', get('range') - 4 - _bit('range', 1)),
        ]),
    ])
    facing_player = (get('flip').eq(-1) & (V.obj_player_dx < 0)) | (get('flip').eq(1) & ~(V.obj_player_dx < 0))
    bodies = [
        # Obj_Bloominator: wait 32 on-screen ticks (later 121), run byte_86E42 firing at its frame 3 steps, repeat; the
        # wait counts only ticks it is on screen (render_flags bit 7, its $C by $18 box)
        on_kind('bloominator', [
            *wait_then_init([put('timer', 31), put('range', 0)]),
            when(V.obj_phase.eq(2), [when(on_screen(c, 12, 24), [
                put('timer', get('timer') - 1), when(get('timer') < 0, [put('state', 4), put('timer', 0)]),
            ])]),
            when(V.obj_phase.eq(4), [
                put('timer', get('timer') + 1),
                when(get('timer').eq(_BLOOM_SCRIPT['end']), [put('state', 2), put('timer', 120)], else_=[
                    put('frame', item('aiz_badnik_bloom', get('timer'))),
                    when(or_(*[get('timer').eq(t) for t in _BLOOM_FIRES]), [call('s3k_spawn_projectile')]),
                ]),
            ]),
        ]) if live('bloominator') else [],
        # Obj_Rhinobot: patrol (2) accelerating by $40 to the $3E cap, turning at each $34 step; sonic within $60 x & $20
        # y in front starts the 33-tick wind-up (4), then a 4 px/tick charge (6) that a ledge or wall ends. columns: vx
        # x_vel, vy $40, range the $38 bits (1 bit 1, 2 bit 2, 4 $34 is loc_86F58), flip the facing
        on_kind('rhinobot', [
            *wait_then_init([put('vx', 0), put('vy', -1 / 16 * get('flip')), put('range', 2 * get('flip').eq(-1)),
                             put('frame', 0)]),
            when(V.obj_phase.eq(2), [
                when(all_(~(abs_(V.obj_player_dx) > 0x60), ~(abs_(V.obj_player_dy) > 0x20), facing_player), [
                    # loc_86F92
                    put('state', 4), put('frame', 0), put('timer', 0x20), _set_bit('range', 1), broadcast('sfx_blast'), dust(2),
                ], else_=[
                    *probe,
                    when(_floor_accepted(), [
                        put('y', get('y') - V.s3k_sensor_distance), put('vx', get('vx') + get('vy')),
                        put('x', get('x') + get('vx')), step, frames,
                    ], else_=ledge_turn),
                ]),
            ]),
            # loc_86EEA & loc_86FCE
            when(V.obj_phase.eq(4), [
                put('timer', get('timer') - 1), when(get('timer') < 0, [put('state', 6), put('vx', -4 * get('flip'))]),
            ]),
            # loc_86EEE & loc_86FE8
            when(V.obj_phase.eq(6), [
                *probe,
                when(_floor_accepted(), [put('y', get('y') - V.s3k_sensor_distance), put('x', get('x') + get('vx'))],
                     else_=[put('state', 2), put('frame', 0), *ledge_turn]),
            ]),
        ]) if live('rhinobot') else [],
        # Obj_MonkeyDude: idle 60 ticks, then climb the trunk in 8 px steps on byte_876B8's frame
        # changes, one step down first, then three up & three down; range is $39, vx bit 2 (1 climbing up)
        on_kind('monkey-dude', [
            *wait_then_init([put('timer', 59), put('range', floor(get('subtype') / 8)), put('vx', 0), put('frame', 0)]),
            when(V.obj_phase.eq(2), [
                put('frame', 1 - floor((59 - get('timer')) / 8) % 2),
                put('timer', get('timer') - 1), when(get('timer') < 0, [put('state', 4), put('timer', 0)]),
            ]),
            when(V.obj_phase.eq(4), [
                put('timer', get('timer') + 1),
                when(((get('timer') - 1) % 8).eq(0), [
                    put('frame', 2 * (1 - floor((get('timer') - 1) / 8) % 2)),
                    # loc_87218 ends a phase
                    V.aiz_badnik_t.set(0),
                    when(get('vx').eq(0), [
                        when(get('frame').eq(0), [
                            put('y', get('y') - 8), put('range', get('range') - 1),
                            when(get('range').eq(1), [V.aiz_badnik_t.set(1)]),
                        ]),
                    ], else_=[
                        when(get('frame').eq(2), [
                            put('range', get('range') - 1),
                            when(get('range').eq(0), [V.aiz_badnik_t.set(1)], else_=[put('y', get('y') + 8)]),
                        ]),
                    ]),
                    when(_TMP.eq(1), [
                        put('state', 2), put('range', floor(get('subtype') / 4)), put('vx', 1 - get('vx')), put('timer', 59),
                        put('frame', 0),
                    ]),
                ]),
            ]),
        ]) if live('monkey-dude') else [],
        # Obj_CaterKillerJr: the head walks catPath from its init tick; timer counts its ticks
        on_kind('caterkiller-jr', [
            *wait_then_init([put('timer', 0)]),
            when(V.obj_phase.eq(2), [
                put('timer', get('timer') + 1),
                put('x', get('home_x') + item('aiz_badnik_cat_dx', _cat_tick(get('timer')))),
                put('y', get('home_y') - item('aiz_badnik_cat_dy', _cat_tick(get('timer')))),
                put('flip', get('home_flip') * item('aiz_badnik_cat_flip', _cat_tick(get('timer')))),
            ]),
        ]) if live('caterkiller-jr') else [],
    ]
    children = [
        # loc_86EFC: the dust follows its body $C (skid) or $10 (charge) behind the nose & 8 down, gone w/ the body
        on_kind('rhinobot-dust', [
            when(~parent('active').eq(1), [put('active', 0)], else_=[when(get('state') > 0, [
                when(~(get('timer') < len(_DUST_SKID) + (len(_DUST_CHARGE) - len(_DUST_SKID)) * get('state').eq(2)),
                     [put('state', 0), put('visible', 0)], else_=[
                    put('x', parent('x') + (12 + 4 * get('state').eq(2)) * parent('flip')), put('y', parent('y') - 8),
                    put('flip', parent('flip')),
                    when(get('state').eq(1), [put('frame', item('aiz_badnik_dust_1', get('timer') + 1))],
                         else_=[put('frame', item('aiz_badnik_dust_2', get('timer') + 1))]),
                    put('visible', 1), put('timer', get('timer') + 1),
                ]),
            ])]),
        ]) if live('rhinobot-dust') else [],
        _monkey_arm(c),
        _segment_motion(c, parent),
        # loc_8780A & loc_8782C: a puff rides its segment through byte_878A8, gone once the segment scatters
        on_kind('caterkiller-puff', [
            when(~parent('active').eq(1), [put('active', 0)], else_=[when(get('state').eq(1), [
                V.aiz_badnik_t.set(get('parent') + (1 + get('subtype') / 2)),
                when(~get('state', _TMP).eq(1) | ~(get('timer') < len(_PUFF_FRAMES)), [put('state', 0), put('visible', 0)], else_=[
                    put('x', get('x', _TMP)), put('y', get('y', _TMP)), put('flip', get('flip', _TMP)),
                    put('frame', item('aiz_badnik_puff', get('timer') + 1)), put('visible', 1), put('timer', get('timer') + 1),
                ]),
            ])]),
        ]) if live('caterkiller-puff') else [],
    ]
    return when(get('enemy').eq(1), bodies, else_=children)


# loc_8778C: a segment sits at the spawn point until its lag, then walks the head's path itself; when the head is gone
# (status bit 7) loc_849D8 launches it by Obj_VelocityIndex (subtype/2) under MoveSprite gravity, drawn on that tick &
# every other one after (Obj_FlickerMove) until it leaves the bounds. state 1 alive, 2 scattering
def _segment_motion(c, parent):
    live = c['live']
    if not (live('caterkiller-segment') or live('caterkiller-tail')):
        return []
    # loc_8783E & loc_87854: a torso segment counts $40 - (subtype + 2) x 4 from its start, then $1A, on the ticks
    # MoveSprite2 ran, and each expiry starts its puff
    puff_wait = when(get('subtype') < 6, [
        when(_TMP.eq(0), [put('timer', 0x40 - (get('subtype') + 2) * 4)], else_=[
            when(item('aiz_badnik_cat_wait', _cat_tick(_TMP)).eq(1), [
                put('timer', get('timer') - 1),
                when(get('timer') < 0, [
                    put('timer', 0x1a), put('state', 1, get('parent') + (7 + get('subtype') / 2)),
                    put('timer', 0, get('parent') + (7 + get('subtype') / 2)),
                ]),
            ]),
        ]),
    ]) if live('caterkiller-puff') else []
    scatter = [
        when(V.obj_phase.eq(0), [put('active', 0)]),
        when(V.obj_phase.eq(1), [
            V.aiz_badnik_t.set(get('subtype') / 2),
            put('state', 2), put('visible', 1),
            put('vx', (2 * (_TMP % 2) - 1) * (floor(_TMP / 2) + 1) * get('flip')), put('vy', 1 + (_TMP > 1)),
        ]),
        when(V.obj_phase.eq(2), [
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - 0x38 / 256),
            when(_in_source_bounds(c), [put('visible', 1 - get('visible'))], else_=[put('active', 0)]),
        ]),
    ]
    follow = [when(parent('state') < 2, [put('state', 0), put('visible', 0)], else_=[
        put('state', 1), put('visible', 1),
        V.aiz_badnik_t.set(parent('timer') - get('range')),
        when(_TMP < 0, [put('x', get('home_x')), put('y', get('home_y')), put('flip', get('home_flip'))], else_=[
            put('x', get('home_x') + item('aiz_badnik_cat_dx', _cat_tick(_TMP))),
            put('y', get('home_y') - item('aiz_badnik_cat_dy', _cat_tick(_TMP))),
            put('flip', get('home_flip') * item('aiz_badnik_cat_flip', _cat_tick(_TMP))),
            puff_wait,
        ]),
    ])]
    return when(c['is']('caterkiller-segment', 'caterkiller-tail'), [
        V.obj_phase.set(get('state')),
        when(~parent('active').eq(1), scatter, else_=follow),
    ])


# Touch_Enemy on an inited body: an attack destroys it, anything else hurts
def _enemy_contact(c):
    on_kind, live, attacking = c['onKind'], c['live'], c['attacking']
    return when(get('enemy').eq(1), [
        on_kind(kind, [
            when(~(get('state') < 2) & (touch(w, h) | hit_request()), [when(attacking(), defeat(), else_=damage())]),
        ]) if live(kind) else []
        for kind, w, h in read_table('zones/angel-island/assets/tables/objects-badniks.json', 'BODY_CONTACT_BOXES', list, 4)
    ])


# collision $97 & $98 (Touch_ChkHurt): a live segment hurts rolling or not; invincibility passes (physics_damage), a
# shield absorbs it (no shield_reaction bounce bit); a segment whose head died this tick is already harmless
def _damage_kinds(c):
    live, is_ = c['live'], c['is']
    return [all_(is_(kind), get('state').eq(1), get('active', get('parent')).eq(1), touch(w, h))
            for kind, w, h in read_table('zones/angel-island/assets/tables/objects-badniks.json', 'SEGMENT_DAMAGE_BOXES', list, 2) if live(kind)]


# ChildObjDat_86E2A: the spike ball at (0, -$10) at ($100, -$500), its x negated on each odd successful spawn ($39);
# ObjDat3_86E1E's 4 x 4 touch box sets the slot's width
def _spawn_projectile(c):
    if not c['live']('bloominator'):
        return []
    return c['onKind']('bloominator', [
        put('range', get('range') + 1),
        put('state', 0, V.obj_projectile_slot), put('x', get('x'), V.obj_projectile_slot),
        put('y', get('y') + 16, V.obj_projectile_slot),
        put('vx', 1 - 2 * (get('range') % 2), V.obj_projectile_slot), put('vy', 5, V.obj_projectile_slot),
        put('frame', 4, V.obj_projectile_slot), put('flip', 1, V.obj_projectile_slot), put('width', 12, V.obj_projectile_slot),
        put('cooldown', 0, V.obj_projectile_slot),
    ])


# ChildObjDat_8769C: the coconut at the hand at (-$200, -$400), x negated flipped; s3k_spawn_effect (no sfx_Projectile,
# since the throw plays sfx_MissileThrow) w/ the engine's 180-tick projectile life
def _spawn_effect_head(c):
    if not c['live']('monkey-arm'):
        return []
    return when(V.obj_effect_type.eq(1), [
        put('timer', 180, V.obj_projectile_slot), put('vx', -2 * get('home_flip', get('parent')), V.obj_projectile_slot),
        put('vy', 4, V.obj_projectile_slot), put('frame', 6, V.obj_projectile_slot), put('width', 12, V.obj_projectile_slot),
        put('cooldown', 0, V.obj_projectile_slot),
    ])


# MoveSprite ($38) on the spike ball & MoveSprite_LightGravity ($20) on the coconut, after the slot's move
def _projectile_head(c):
    live = c['live']
    return [
        when(get('state').eq(0), [put('vy', get('vy') - 0x38 / 256)]) if live('bloominator') else [],
        when(get('state').eq(1), [put('vy', get('vy') - 0x20 / 256)]) if live('monkey-arm') else [],
    ]


# Sprite_CheckDeleteTouchXY ends both shots
def _projectile_tail(c):
    if not (c['live']('bloominator') or c['live']('monkey-arm')):
        return []
    return when((get('state') < 2) & ~_in_source_bounds(c), [put('active', 0)])


# the badniks family: ids $8C-$8F, frozen
# rows ticking in source slot order, parent first, each body waiting off screen until Obj_WaitOffscreen's restore tick
# detail: zones/angel-island/docs/NOTES.md#badniks.family
family = {
    'kinds': {0x8c: 'bloominator', 0x8d: 'rhinobot', 0x8e: 'monkey-dude', 0x8f: 'caterkiller-jr'},
    'enemies': _BODIES,
    # the patrol's 144 px & the caterkiller's 187 px westward reach widen their window reach
    'travel': {'rhinobot': 144, 'caterkiller-jr': 187},
    'initRow': _init_row,
    'childRows': _child_rows,
    'declarationsAfterSprings': _declarations_after_springs,
    'homeResets': _home_resets,
    'enemyMotion': _enemy_motion,
    'enemyContact': _enemy_contact,
    'damageKinds': _damage_kinds,
    'spawnProjectile': _spawn_projectile,
    'spawnEffectHead': _spawn_effect_head,
    'projectileHead': _projectile_head,
    'projectileTail': _projectile_tail,
}

owns = [0x8c, 0x8d, 0x8e, 0x8f]
# the native draw policy: children draw their parent's library kind (the tail its own monkey dude art), and the
# projectile pool's states 0 & 1 the spike ball & the coconut
draw = {
    'drawAlias': {'monkey-arm': 'monkey-dude', 'caterkiller-segment': 'caterkiller-jr', 'caterkiller-puff': 'caterkiller-jr'},
    'stateKinds': {'projectile': {0: 'bloominator', 1: 'monkey-coconut'}, ANIMAL_KIND: animal_state_kinds(animals)},
    # each kind's priority(a0) word: ObjDat_Bloominator, ObjDat3_86E1E (spike ball),
    # ObjSlot_Rhinobot, ObjSlot_87110 (dust), ObjDat_MonkeyDude, word_87666 (arm pieces; sub_87518 copies the link
    # first), ObjDat3_87674 (coconut), ObjDat_CaterKillerJr, word_87892 (puffs), Obj_Animal & Obj_EnemyScore
    'priority': {
        **read_table('zones/angel-island/assets/tables/objects-badniks.json', 'DRAW_PRIORITY', dict, 11),
        **{ANIMAL_KIND + ':' + str(state): word for state, word in js_entries(ANIMAL_PRIORITY)},
    },
    # the score's make_art_tile(ArtTile_StarPost,0,1) sets the art priority bit; both animals' make_art_tile(...,0,0) do not
    'high': {ANIMAL_KIND + ':' + str(state): bit for state, bit in js_entries(ANIMAL_HIGH)},
}


# no badnik placement is an alternate-character row
def exclude(*_):
    return None


player_poses = {'names': []}
