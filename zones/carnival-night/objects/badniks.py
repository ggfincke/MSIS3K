# zones/carnival-night/objects/badniks.py
# carnival night's badniks family: clamer w/ its spring & shot, sparkle w/ its lightning & sparks, batbot w/ its light

from engine.core.tables import read_frames, read_table
from engine.core.acts import for_act
from engine.core.animate import animate_faster, animate_raw
from engine.core.blocks import V, add, broadcast, call, floor, list_, procedure, scalar, when
from engine.objects.rows import abs_, all_, any_, damage, get, hit_request, item, on_screen, put, touch

# the animals a defeat frees (engine/objects/animals.py): CNZ's byte_2C7BA pair, type 0 w/ PLC_Animals_CNZ's Rabbit at
# ArtTile_Animals1 & type 5 w/ its Blue Flicky at ArtTile_Animals2; the rabbit runs (loc_2CA3C) & the flicky hops
# (loc_2CA7C)
animals = [{'type': 0, 'art': 'animal-rabbit'}, {'type': 5, 'art': 'animal-blue-flicky'}]

_BODIES = ['clamer', 'sparkle', 'batbot']
_CHILDREN = ['clamer-spring', 'sparkle-lightning', 'batbot-light', 'batbot-eye']
# the children draw their parent's art; the spring's frame $B is empty, so it never draws
DRAW_ALIAS = {'clamer-spring': 'clamer', 'sparkle-lightning': 'sparkle', 'batbot-light': 'batbot', 'batbot-eye': 'batbot'}
# the projectile slots' states: 0 the clamer's shot (reflected & hurting through the engine's state < 2 shot contact), 2
# the sparkle's sparks (hurting through damageKinds); 3-5 are the engine's
SHOT, SPARK = 0, 2
STATE_KINDS = {SHOT: 'clamer', SPARK: 'sparkle'}
# the sparkle's y-flipped body frames follow its own by this much (intake_badniks.py SPARKLE_FLIPPED)
SPARKLE_FLIPPED = 16
# * one reporter object for the scratch temp, shared by every read as the js shares its one block
_TMP = V.cnz_badnik_t


# Animate_RawNoSST & Animate_RawNoSSTMultiDelay from a fresh anim_frame & timer: the mapping frame after each call
# (call k at index k - 1) for calls calls, and the call whose $F4 runs the callback (None for none). $FC restarts at the
# script's own restart frame (AnimateRaw_Restart / loc_845F2)
def _raw(script, frame, calls):
    af, timer, frames = 0, 0, []
    for k in range(1, calls + 1):
        timer -= 1
        if timer < 0:
            af += 1
            d = script[1 + af]
            if d == 0xf4:
                return frames, k
            if d == 0xfc:
                frame, af = script[1], 0
            else:
                frame = d
            timer = script[0]
        frames.append(frame)
    return frames, None


def _multi(script, frame, calls):
    af, timer, frames = 0, 0, []
    for k in range(1, calls + 1):
        timer -= 1
        if timer < 0:
            af += 2
            d = script[af]
            if d == 0xf4:
                return frames, k
            if d == 0xfc:
                frame, timer, af = script[0], script[1], 0
            else:
                frame, timer = d, script[af + 1]
        frames.append(frame)
    return frames, None


# a looping script's first `period` calls, checked to repeat w/o drift
def _loop(frames, period):
    if any(frames[k] != frames[k % period] for k in range(len(frames))):
        raise ValueError('A badnik animation no longer repeats every ' + str(period) + ' calls')
    return frames[:period]


# byte_89170: the clamer's idle, from routine 2's first call
CLAMER_IDLE = _loop(_multi([*read_frames('zones/carnival-night/assets/tables/objects-badniks.json', 'CLAMER_IDLE_FRAMES', 8), 0xfc], 0, 1020)[0], 102)
# byte_89185: the shot's wind-up & recoil; the step to frame 8 (d2 set) creates the shot, and $F4 returns to routine 2
_SHOOT = _multi([*read_frames('zones/carnival-night/assets/tables/objects-badniks.json', 'CLAMER_SHOOT_FRAMES', 18), 0xf4], 0, 1000)
CLAMER_SHOOT, CLAMER_SHOOT_END = _SHOOT
CLAMER_FIRE = CLAMER_SHOOT.index(8) + 1
# byte_89179: the snap after its spring launches someone (Animate_RawNoSST, delay 0)
_SNAP = animate_raw([*read_frames('zones/carnival-night/assets/tables/objects-badniks.json', 'CLAMER_SNAP_FRAMES', 11), 0xf4], 0)
CLAMER_SNAP, CLAMER_SNAP_END = _SNAP['frames'][1:], _SNAP['end']
# byte_89362 through Animate_RawGetFaster: its frames speed up, then run its full-speed passes
_CHARGE = animate_faster([*read_frames('zones/carnival-night/assets/tables/objects-badniks.json', 'SPARKLE_CHARGE_FRAMES', 4), 0xfc], 0)
SPARKLE_CHARGE, SPARKLE_CHARGE_END = _CHARGE['frames'][1:_CHARGE['end']], _CHARGE['end']
# byte_89367: the lightning's frame from its creation (frame 2) on; 8 is the empty frame, & its $F4 call draws frame 2
# once more before Go_Delete_Sprite takes it
_LIGHTNING = animate_raw([*read_frames('zones/carnival-night/assets/tables/objects-badniks.json', 'LIGHTNING_FRAMES', 10), 0xf4], 2)
LIGHTNING = [*_LIGHTNING['frames'], 2]
LIGHTNING_END = _LIGHTNING['end']
# loc_892EE: a spark animates (byte_89372) & slows by $40 a tick on both axes while |x_vel| stays above $100, then
# keeps its speed (loc_89334) & its last frame; by age (0 its creation tick, still): frame & the speed it moves at
_SPARK_FRAMES = [6, *_raw([*read_frames('zones/carnival-night/assets/tables/objects-badniks.json', 'SPARK_FRAMES', 3), 0xfc], 6, 20)[0]]
SPARK_FRAME = _SPARK_FRAMES
SPARK_SPEED = [0, *((0x600 - 0x40 * min(age, 19)) / 256 for age in range(1, 21))]
# byte_8947A: the batbot's wings while it chases; byte_89480: its light's blink, from the swoop's next call
BATBOT_FLAP = _loop(_raw([*read_frames('zones/carnival-night/assets/tables/objects-badniks.json', 'BATBOT_FLAP_FRAMES', 5), 0xfc], 2, 1200)[0], 12)
BATBOT_LAMP = _loop(_multi([*read_frames('zones/carnival-night/assets/tables/objects-badniks.json', 'BATBOT_LAMP_FRAMES', 12), 0xfc], 4, 1120)[0], 56)
# ObjSlot_Clamer: two DPLC slots (Slotted_object_bits array 0), each held from SetUp_ObjAttributesSlotted until the clamer
# is deleted or destroyed
CLAMER_SLOTS = 2
if (CLAMER_SHOOT_END, CLAMER_FIRE, CLAMER_SNAP_END, SPARKLE_CHARGE_END, LIGHTNING_END) != (131, 55, 10, 131, 9):
    raise ValueError('A carnival night badnik script no longer runs its source length')


def _list(name):
    return 'cnz_badnik_' + name


# the kinds' blocks this build emits: a kind it has no row of gives [] (engine/objects/runtime.py on_kind)
def _present(entries):
    return [entry for entry in entries if not (isinstance(entry, list) and not entry)]


# Sprite_CheckDeleteTouch keeps a row while its coarse x is within $280 of Camera_X_pos_coarse_back (camera left - $80);
# Sprite_CheckDeleteTouchXY also keeps y within $80 above & $180 below the camera top. adaptation: the x span widens by
# this view's extra width, and y keeps 128 px over the top & 160 px under the bottom
def _in_source_x(c, n=None):
    view = c['view']

    def coarse(v):
        return floor(v / 128) * 128

    dx = coarse(get('x', n)) - coarse(V.camera_native_x - (view['halfWidth'] + 128))
    return ~(dx < 0) & ~(dx > 640 + 2 * view['halfWidth'] - 320)


def _in_source_xy(c):
    half_height = c['view']['height'] / 2
    dy = c['wdy'](get('y') - V.camera_native_y)
    return all_(_in_source_x(c), ~(dy > half_height + 128), ~(dy < -(half_height + 160)))


# the facing tests read Find_SonicTails on player 1's x_pos (sonic alone): d0 is 2 w/ him right of the object
def _sonic_x():
    return floor(V.player_x)


def _init_row(row, o=None, act=None, **_):
    # the touch boxes (Touch_Sizes $A, $B, $D); every body starts hidden in Obj_WaitOffscreen
    box = read_table('zones/carnival-night/assets/tables/objects-badniks.json', 'BADNIK_TOUCH_SIZES', dict, 3).get(row['kind'])
    if box:
        row['width'], row['top'] = box
        row['visible'] = 0


# frozen: each body's children in their creation order, hidden until their parent inits: the clamer's spring
# (ChildObjDat_89148), which copies its render_flags; the sparkle's lightning (ChildObjDat_89352); the batbot's
# light & eye (ChildObjDat_8946C). y is up here, so a source offset dy is -dy
def _child_rows(row, o, act, *, rows, **_):
    parent = len(rows)

    parts = read_table('zones/carnival-night/assets/tables/objects-badniks.json', 'BADNIK_CHILD_PARTS', dict, 4)

    # only the spring copies its parent's render_flags; the others draw unflipped
    def child(kind):
        dy, frame, width, top = parts[kind]
        flips = {} if kind == 'clamer-spring' else {'flip': 1, 'flip_y': 1}
        rows.append({**row, 'kind': kind, 'parent': parent, 'subtype': 0, 'y': row['y'] - dy, 'frame': frame, 'enemy': 0,
                     'visible': 0, 'width': width, 'top': top, **flips})

    if row['kind'] == 'clamer':
        child('clamer-spring')
    if row['kind'] == 'sparkle':
        child('sparkle-lightning')
    if row['kind'] == 'batbot':
        child('batbot-light')
        child('batbot-eye')


def _live_any(c):
    return any(c['live'](kind) for kind in [*_BODIES, *_CHILDREN])


def _declarations_after_springs(c):
    live = c['live']
    if not _live_any(c):
        return []
    lists = {
        'clamer': [('clamer_idle', CLAMER_IDLE), ('clamer_shoot', CLAMER_SHOOT), ('clamer_snap', CLAMER_SNAP)],
        'sparkle': [('sparkle_charge', SPARKLE_CHARGE), ('spark_frame', SPARK_FRAME), ('spark_speed', SPARK_SPEED)],
        'sparkle-lightning': [('lightning', LIGHTNING)],
        'batbot': [('batbot_flap', BATBOT_FLAP)],
        'batbot-light': [('batbot_lamp', BATBOT_LAMP)],
    }
    return [
        scalar('cnz_badnik_t'), scalar('cnz_badnik_on_screen'),
        c['kindList'](_list('kinds'), [kind for kind in [*_BODIES, *_CHILDREN] if live(kind)]),
        *([c['kindList'](_list('children'), [kind for kind in _CHILDREN if live(kind)])]
          if any(live(kind) for kind in _CHILDREN) else []),
        *(list_(_list(name), items) for kind, entries in lists.items() if live(kind) for name, items in entries),
    ]


# a reload hides the row until it inits again (the sparkle back on its placed side, the clamer's spring flag clear); a
# child whose parent was destroyed stays gone
def _home_resets(c):
    if not _live_any(c):
        return []
    return [when(c['inKinds'](_list('kinds'), get('kind_id')), [
        put('visible', add(0, 0)), put('range', add(0, 0)),
        when((get('parent') > 0) & ~get('active', get('parent')).eq(1), [put('active', add(0, 0))]),
    ])]


# SetUp_ObjAttributesSlotted's free slots for a clamer that inits: cnz_badnik_t counts the clamers holding one, those
# inited (routine 2 on), live & still inside the source's delete range
# ? ObjSlot_CutsceneKnux & ObjSlot_EndSigns take the same Slotted_object_bits array, which the act 2 cutscenes & the end
# signs must count here once they are ported
# * only the loaded act's clamers count: a row left inited when its act was left would hold a slot in the other act
def _procedures_after_effects(c):
    def holding(act):
        first, last = c['spans'][act]['objects']
        rows = [n for n in range(first, last + 1) if c['rows'][n - 1]['kind'] == 'clamer']
        return [when(all_(get('active', n).eq(1), ~(get('state', n) < 2), _in_source_x(c, n)), [_TMP.change(1)])
                for n in rows]

    by_act = {act: holding(act) for act in c['acts']}
    if not any(by_act.values()):
        return []
    return [procedure('cnz_clamer_slots', [_TMP.set(0), for_act(c['acts'], 1, by_act.get(1, []), by_act.get(2, []))])]


def _enemy_motion(c):
    on_kind, live = c['onKind'], c['live']

    def phase(n):
        return V.obj_phase.eq(n)

    # states 0 & 1: Obj_WaitOffscreen until on screen ($20 by $20), then its restore tick, then init runs the tick after;
    # an inited body the source's delete range drops goes back to waiting at home, as Load_Sprites reloads it
    def wait_then_init(init):
        return [
            V.obj_phase.set(get('state')),
            when(phase(0), [when(on_screen(c, 32, 32), [put('state', 1)])], else_=[when(~_in_source_x(c), [
                put('state', 0), put('visible', 0), put('x', get('home_x')), put('y', get('home_y')), put('vx', 0),
                put('vy', 0), put('timer', 0), put('range', 0), put('frame', get('home_frame')), V.obj_phase.set(-1),
            ])]),
            when(phase(1), init),
        ]

    # Obj_Clamer: init takes a DPLC slot or is destroyed for good (its respawn bit stays set); routine 2 snaps once its
    # spring has fired ($38 bit 0, range here), shoots when sonic is within $60 in front, else idles; range 4 snaps
    # w/ its collision off; 6 shoots (the shot on the step to frame 8, if on screen). timer counts the routine's calls
    in_front = (get('flip').eq(1) & ~(_sonic_x() > get('x'))) | (get('flip').eq(-1) & (_sonic_x() > get('x')))
    clamer = on_kind('clamer', [
        *wait_then_init([call('cnz_clamer_slots'), when(_TMP < CLAMER_SLOTS, [
            put('state', 2), put('visible', 1), put('frame', 0), put('timer', 0), put('range', 0),
            put('state', 3, V.obj_i + 1),
        ], else_=[put('active', 0)])]),
        when(phase(2), [when(get('range').eq(1), [put('state', 4), put('range', 0), put('timer', 0)], else_=[
            when((abs_(_sonic_x() - get('x')) < 0x60) & in_front, [put('state', 6), put('timer', 0)], else_=[
                put('timer', get('timer') + 1),
                put('frame', item(_list('clamer_idle'), (get('timer') - 1) % len(CLAMER_IDLE) + 1)),
            ]),
        ])]),
        when(phase(4), [
            put('timer', get('timer') + 1),
            when(get('timer').eq(CLAMER_SNAP_END), [put('state', 2), put('timer', 0)],
                 else_=[put('frame', item(_list('clamer_snap'), get('timer')))]),
        ]),
        when(phase(6), [
            put('timer', get('timer') + 1),
            when(get('timer').eq(CLAMER_SHOOT_END), [put('state', 2), put('timer', 0)], else_=[
                put('frame', item(_list('clamer_shoot'), get('timer'))),
                when(get('timer').eq(CLAMER_FIRE) & on_screen(c, 0x14, 0x10), [
                    V.obj_effect_type.set(SHOT), call('s3k_spawn_effect'),
                ]),
            ]),
        ]),
    ]) if live('clamer') else []

    # Obj_Sparkle: routine 2 watches for sonic within $80, 4 charges (Animate_RawGetFaster), loc_891F2 makes the
    # lightning & waits 4 (6), loc_89212 jumps $68 across its gap toggling render_flags bit 1 (range holds the toggles),
    # plays sfx_Lightning & throws two sparks if on screen, then waits $20 (8) before watching again
    flipped = get('flip_y') * (1 - 2 * get('range'))
    sparkle = on_kind('sparkle', [
        *wait_then_init([put('state', 2), put('visible', 1), put('frame', SPARKLE_FLIPPED * flipped.eq(-1))]),
        when(phase(2), [when(abs_(_sonic_x() - get('x')) < 0x80, [put('state', 4), put('timer', 0)])]),
        when(phase(4), [
            put('timer', get('timer') + 1),
            when(get('timer').eq(SPARKLE_CHARGE_END), [
                put('state', 6), put('timer', 4), put('frame', SPARKLE_FLIPPED * flipped.eq(-1)),
                put('state', 1, V.obj_i + 1), put('timer', -1, V.obj_i + 1), put('x', get('x'), V.obj_i + 1),
                put('y', get('y') + 0x34 * flipped, V.obj_i + 1),
            ], else_=[put('frame', item(_list('sparkle_charge'), get('timer')) + SPARKLE_FLIPPED * flipped.eq(-1))]),
        ]),
        when(phase(6), [put('timer', get('timer') - 1), when(get('timer') < 0, [
            V.cnz_badnik_on_screen.set(add(0, on_screen(c, 0xc, 0xc))),
            put('y', get('y') + 0x68 * flipped), put('range', 1 - get('range')),
            put('frame', SPARKLE_FLIPPED * flipped.eq(-1)), put('state', 8), put('timer', 0x20),
            broadcast('sfx_lightning'),
            when(V.cnz_badnik_on_screen.eq(1), [
                V.obj_effect_type.set(SPARK), _TMP.set(-1), call('s3k_spawn_effect'), _TMP.set(1), call('s3k_spawn_effect'),
            ]),
        ])]),
        when(phase(8), [put('timer', get('timer') - 1), when(get('timer') < 0, [put('state', 2)])]),
    ]) if live('sparkle') else []

    # Obj_Batbot: routine 2 hangs (frame 2) until sonic is within $40, then 4 swoops at loc_893B0's constant x_vel $200
    # & loc_893CC flaps & chases player 1 (Chase_Object, $200 max, 8 a tick; an axis steps only while within the max,
    # both stop once integer positions meet); y is up here, so a source y step is negated
    def chase(axis, mine, his, step):
        speed = get(axis) + step * (1 - 2 * (mine > his))
        return when(~mine.eq(his), [when(~(speed < -2) & ~(speed > 2), [put(axis, speed)])])

    mine_y, his_y = floor(0 - get('y')), floor(0 - V.player_y)
    batbot = on_kind('batbot', [
        *wait_then_init([put('state', 2), put('visible', 1), put('frame', 2),
                         put('state', 1, V.obj_i + 1), put('state', 1, V.obj_i + 2)]),
        when(phase(2), [when(abs_(_sonic_x() - floor(get('x'))) < 0x40, [put('state', 4), put('timer', 0), put('vx', 2)])]),
        when(phase(4), [
            put('timer', get('timer') + 1), put('frame', item(_list('batbot_flap'), (get('timer') - 1) % len(BATBOT_FLAP) + 1)),
            chase('vx', floor(get('x')), _sonic_x(), 8 / 256),
            chase('vy', mine_y, his_y, -8 / 256),
            when(floor(get('x')).eq(_sonic_x()) & mine_y.eq(his_y), [put('vx', 0), put('vy', 0)]),
            put('x', get('x') + get('vx')), put('y', get('y') + get('vy')),
        ]),
    ]) if live('batbot') else []

    def parent(name):
        return get(name, get('parent'))

    # every child goes w/ its parent (Child_Draw_Sprite & Child_DrawTouch_Sprite delete on its status bit 7) & waits,
    # hidden & as created, while the parent waits off screen
    def child(kind, body):
        waiting = [put('state', 0), put('visible', 0), put('timer', 0), put('range', 0), put('frame', get('home_frame'))]
        return on_kind(kind, [when(~parent('active').eq(1), [put('active', 0)], else_=[
            when(parent('state') < 2, waiting, else_=body) if body else when(parent('state') < 2, waiting),
        ])])

    # loc_89256: the lightning (state 1) stands where the sparkle made it, $34 toward the gap, through byte_89367 (frame 8
    # empty) & is gone the tick after its $F4 call
    lightning = child('sparkle-lightning', [when(get('state').eq(1), [
        put('timer', get('timer') + 1),
        when(get('timer') > LIGHTNING_END, [put('state', 0), put('visible', 0)], else_=[
            put('frame', item(_list('lightning'), get('timer') + 1)), put('visible', add(0, ~get('frame').eq(8))),
        ]),
    ])]) if live('sparkle-lightning') else []

    # loc_893E8 & loc_8942E: the light ($10 under) & eye (3 under) ride the batbot (Refresh_ChildPosition); routine 2
    # waits for its $38 bit 3 (the swoop) & steps the frame once, then the light blinks (byte_89480) & the eye holds
    def rider(kind, dy, blink):
        return child(kind, [
            put('x', parent('x')), put('y', parent('y') - dy), put('visible', 1),
            when(get('state').eq(1), [when(parent('state').eq(4), [
                put('state', 2), put('frame', get('frame') + 1), put('timer', 0),
            ])], else_=[when(get('state').eq(2), blink)] if blink else None),
        ]) if live(kind) else []

    light = rider('batbot-light', 0x10, [
        put('timer', get('timer') + 1),
        put('frame', item(_list('batbot_lamp'), (get('timer') - 1) % len(BATBOT_LAMP) + 1)),
    ])
    eye = rider('batbot-eye', 3, [])
    # the spring's routine runs in its contact (enemyContact below)
    spring = child('clamer-spring', None) if live('clamer-spring') else []
    bodies, children = _present([clamer, sparkle, batbot]), _present([spring, lightning, light, eye])
    if not bodies:
        return []
    child_motion = [when(c['inKinds'](_list('children')), children)] if children else []
    return when(get('enemy').eq(1), bodies, else_=child_motion)


def _enemy_contact(c):
    on_kind, live, attacking = c['onKind'], c['live'], c['attacking']

    def defeat():
        return [call('s3k_object_defeat')]

    # Touch_Enemy on an inited body (the clamer's snap clears its collision): an attack destroys it, anything else hurts
    def body(kind, test):
        touched = touch(*boxes[kind]) | hit_request()
        return on_kind(kind, [when(test & touched, [when(attacking(), defeat(), else_=damage())])])

    boxes = read_table('zones/carnival-night/assets/tables/objects-badniks.json', 'BADNIK_TOUCH_SIZES', dict, 3)
    bodies = _present([
        body('clamer', ~(get('state') < 2) & ~get('state').eq(4)) if live('clamer') else [],
        body('sparkle', ~(get('state') < 2)) if live('sparkle') else [],
        body('batbot', ~(get('state') < 2)) if live('batbot') else [],
    ])
    if not bodies:
        return []
    # the clamer's spring ($D7): TouchResponse counts a touch in range while it drew last tick (timer)
    # & the clamer's box isn't touched; loc_890AA fires sub_890D8 (state 1: +-$800 off the mouth, -$800, 6 px down, in
    # the air, sfx_Spring, clamer $38 bit 0), loc_890C8 skips a tick undrawn (2), 3 is the undrawn creation (loc_8908C)
    pid = get('parent')
    body_first = all_(~(get('state', pid) < 2), ~get('state', pid).eq(4), abs_(V.obj_player_dx) < boxes['clamer'][0] + 8,
                      abs_(V.obj_player_dy - 8) < boxes['clamer'][1] + 11)
    launch = [
        V.player_y.change(-6), V.launch_spring_horizontal.set(0), V.launch_preserve_vx.set(0),
        V.launch_vx.set(8 * get('flip') / V.environment_speed), V.launch_vy.set(8 / V.environment_speed),
        call('physics_spring_launch'), V.ground_speed.set(V.vx), V.facing.set(get('flip')), V.obj_standing.set(0),
        broadcast('sfx_spring'), put('range', 1, pid),
    ]
    spring = on_kind('clamer-spring', [when(get('active', pid).eq(1) & (get('state') > 0), [
        when(get('state').eq(3), [put('state', 1)], else_=[
            when(all_(get('timer').eq(1), touch(8, 8), ~body_first), [put('range', 1)]),
            when(get('state').eq(1), [
                put('timer', 1), when(get('range').eq(1), [put('range', 0), put('state', 2), *launch]),
            ], else_=[put('state', 1), put('timer', 0)]),
        ]),
    ])]) if live('clamer-spring') else []
    return when(get('enemy').eq(1), bodies, else_=_present([spring]))


# the lightning ($AB, 4 x $40) & the sparks ($98, 4 x 4) hurt while they exist, unless a lightning shield turns them
# (shield_reaction bit 5); invincibility passes (physics_damage)
def _damage_kinds(c):
    live, is_ = c['live'], c['is']
    unshielded = ~V.obj_shield.eq(6)
    return [
        *([all_(is_('sparkle-lightning'), get('state').eq(1), touch(4, 64), unshielded)] if live('sparkle-lightning') else []),
        *([all_(is_('projectile'), get('state').eq(SPARK), touch(4, 4), unshielded)] if live('sparkle') else []),
    ]


# a body that has not inited yet, & a snapping clamer (collision 0), is no homing target
def _target_exclusions(c):
    live, is_ = c['live'], c['is']
    bodies = [kind for kind in _BODIES if live(kind)]
    if not bodies:
        return []
    return [~(is_(*bodies) & (get('state') < 2)), *([~(is_('clamer') & get('state').eq(4))] if live('clamer') else [])]


# a slot that already ticked this frame (a row number below the spawner's) moves the next, so its first step is taken
# here, as the source's child moves on its creation tick (the clamer's shot) or after it (a spark)
def _spawn_effect_head(c):
    live = c['live']
    slot = V.obj_projectile_slot

    def at(name, value):
        return put(name, value, slot)

    # ChildObjDat_89150: the shot at (-$10, 2) at -$200 (both mirrored w/ the clamer), frame 9, unflipped, reflected by
    # an elemental shield (shield_reaction bit 3), kept until it leaves the source's bounds; its 4 x 4 touch box ($98)
    # sets the slot's width, and it moves on its creation tick (MoveSprite2 in loc_86D5E)
    shot = when(V.obj_effect_type.eq(SHOT), [
        at('timer', 32767), at('x', get('x') - 16 * get('flip')), at('y', get('y') - 2), at('vx', -2 * get('flip')),
        at('frame', 9), at('width', 12), at('cooldown', 0),
        when(slot < V.obj_i, [at('x', get('x', slot) + get('vx', slot))]),
    ]) if live('clamer') else []
    # ChildObjDat_8935A: two sparks at the sparkle (cnz_badnik_t -1 for subtype 0, 1 for 2), each $600 out toward its
    # side & away from the surface it now sits on; origin_x & _y keep those signs and range the creation tick, which the
    # slot's velocity & frame follow (projectileHead)
    spark = when(V.obj_effect_type.eq(SPARK), [
        at('timer', 32767), at('origin_x', _TMP), at('origin_y', get('flip_y') * (1 - 2 * get('range'))),
        at('range', V.stage_ticks), at('frame', SPARK_FRAME[0]),
        when(slot < V.obj_i, [at('vx', _TMP * SPARK_SPEED[1]), at('vy', get('origin_y', slot) * SPARK_SPEED[1])]),
    ]) if live('sparkle') else []
    return [shot, spark]


# a spark's frame & next step by its age (loc_892EE, then loc_89334's constant speed & frame), after the slot's move
def _projectile_head(c):
    if not c['live']('sparkle'):
        return []
    age = _TMP
    return when(get('state').eq(SPARK), [
        age.set(V.stage_ticks - get('range')), when(age > 20, [age.set(20)]),
        put('frame', item(_list('spark_frame'), age + 1)),
        when(age < 20, [age.set(age + 1)]),
        put('vx', get('origin_x') * item(_list('spark_speed'), age + 1)),
        put('vy', get('origin_y') * item(_list('spark_speed'), age + 1)),
    ])


# Sprite_CheckDeleteTouchXY ends the shot & the sparks
def _projectile_tail(c):
    if not (c['live']('clamer') or c['live']('sparkle')):
        return []
    return when((get('state').eq(SHOT) | get('state').eq(SPARK)) & ~_in_source_xy(c), [put('active', 0)])


# the carnival night object descriptor's badniks family: Clamer (163), Sparkle (164) & Batbot (165) from sonic3k.asm;
# bodies wait off screen (0), spend Obj_WaitOffscreen's restore tick (1) & init hidden on the next. frozen rows tick
# parent first (spring, lightning, light & eye); the clamer's shot hurts as projectile 0, the sparks (2) via damageKinds
family = {
    'kinds': {163: 'clamer', 164: 'sparkle', 165: 'batbot'},
    'enemies': _BODIES,
    'invisible': ['clamer-spring'],
    'initRow': _init_row,
    'childRows': _child_rows,
    'declarationsAfterSprings': _declarations_after_springs,
    'homeResets': _home_resets,
    'proceduresAfterEffects': _procedures_after_effects,
    'enemyMotion': _enemy_motion,
    'enemyContact': _enemy_contact,
    'damageKinds': _damage_kinds,
    'targetExclusions': _target_exclusions,
    'spawnEffectHead': _spawn_effect_head,
    'projectileHead': _projectile_head,
    'projectileTail': _projectile_tail,
}
