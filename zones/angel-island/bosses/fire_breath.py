# zones/angel-island/bosses/fire_breath.py
# the fire breath's shared boss pieces (line 2, hits, parts, explosions, pool pieces) & the six-hit fight (Obj_AIZMiniboss)

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import RANDOM_RESEED, cx, flicker
from engine.core.blocks import V, add, and_, broadcast, call, eq, floor, list_, procedure, repeat, replace, scalar, set_, when
from engine.core.blocks import item as list_item
from engine.objects.end_sign import CLEAR_WAIT
from engine.game import bound_left, bound_right, level_bound
from engine.objects.rows import abs_, all_, any_, damage, get, near, put
from engine.player.physics import boss_hit
from zones.angel_island.objects.common import PIECE_STATE, floor_distance, level_frame, rows_of, spawn_piece
from zones.angel_island.objects.native_draw import NATIVE_PALETTE, NATIVE_PART, NATIVE_PART_ROW
from zones.angel_island.objects.sign import SIGN, sign_respawn

# * the names game.py declares (stageState) & zeroes on a start or respawn, the encounter & fight's handshake w/ it
# detail: zones/angel-island/docs/NOTES.md#FIRE_REQUEST
FIRE_REQUEST, ENCOUNTER_T0 = 'aiz_fire_request', 'aiz_encounter_t0'
FIGHT_SPAWN, BOSS_FLAG = 'aiz_fight_spawn', 'aiz_boss_flag'
# the two body rows: the placed encounter ($90, kinds/act1_story.py) & the fight, act 2's tail row (objects.py)
ENCOUNTER_KIND, FIGHT_KIND = 'aiz-encounter', 'aiz-fire-breath'
# the body's parts as part stamps of its row (native_draw.py NATIVE_PART, 1-based): ChildObjDat_6905C's jet
# (word_6900A) & nozzle (word_69012), then the three arms (word_6901A) at
# ChildObjDat_69072's & ChildObjDat_69086's offsets; every part is high (make_art_tile(ArtTile_AIZMiniboss,x,1))
PARTS = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'PARTS', list, 5)
JET, FIRST_ARM = 1, 3
# the line 2 states native_draw.py draws the palette kinds in (NATIVE_PALETTE 1 & 2): loc_68F62's odd ticks & the
# colour 7 the first hit leaves ($644), and its even flash ticks
PALETTE_STATES, POST_HIT, FLASH = ['boss-post-hit', 'boss-flash'], 1, 2
# loc_68F62: a hit's $20 ticks of flash, during which the body neither takes hits nor touches
FLASH_TICKS = 0x20
# Touch_Sizes: the body's $F, the jet's $1C & a flame's $B
BODY_BOX, JET_BOX, FLAME_BOX = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'BODY_BOX', list, 2), read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'JET_BOX', list, 2), read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'FLAME_BOX', list, 2)
S = PIECE_STATE

# the frame each animated piece shows by its age (ticks since it first drew): byte_6913F's launch flash from frame 7,
# AniRaw_BossExplosion's landed-bomb blasts, a fight flame's byte_6915F then byte_69164 (from age 2, loc_68962) &
# loc_68994's byte_6916F ground flame; each list ends at its $F4 delete, which Go_Delete_Sprite still draws
FLASH_FRAMES = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'FLASH_FRAMES', list, 18)
BLAST_FRAMES = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'BLAST_FRAMES', list, 22)
FLAME_FRAMES, FLAME_TURNS = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'FLAME_FRAMES', list, 16), 2
GROUND_FRAMES = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'GROUND_FRAMES', list, 20)
# word_68A18: the ground flame's outward step as each frame starts
GROUND_STEPS = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'GROUND_STEPS', dict, 3)
# Child1_AIZ_MinibossFlames: the four flames' offsets (native, mirrored w/ the body) & loc_68928's 2 * (6 - subtype)
# waits; the last (subtype 6) spawns the ground flame $60 ahead of the body as it turns
FLAMES = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'FLAMES', list, 4)
# ChildObjDat_6910C & loc_68E98: the debris' offsets (native, mirrored w/ the craft's facing) & their
# Obj_VelocityIndex speeds
DEBRIS = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'DEBRIS', list, 4)
# ChildObjDat_690D8: a landed bomb's 7 explosions (native offsets from the bomb)
BOMB_BURST = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'BOMB_BURST', list, 7)
# the fight: Obj_AIZMiniboss's spawn, loc_68A6E's camera for sonic, its hits & routine steps
FIGHT = read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'FIGHT', dict, 4)
F = {'wait': 0, 'armed': 1, 'lock': 2, 'descend': 3, 'hover': 4, 'flames': 5, 'riseFall': 6, 'pause': 7, 'pass': 8,
     'defeat': 20, 'done': 21}
# the fight's $34 continuations the pause & the rise/descent pick from
NEXT = {'hover': 0, 'flames': 1, 'pass': 2, 'riseFall': 3, 'flip': 4, 'pauseRiseFall': 5, 'pausePass': 6}
# the fire breath family's scalars (aiz_boss_* & aiz_blast_* are shared w/ the encounter, the end boss & the capsule)
SCALARS = ['aiz_boss_row', 'aiz_boss_hit', 'aiz_boss_shown', 'aiz_boss_touch', 'aiz_boss_jet', 'aiz_boss_turned',
           'aiz_boss_pieces', 'aiz_boss_t', 'aiz_boss_k', 'aiz_blast_count', 'aiz_blast_wait', 'aiz_blast_x', 'aiz_blast_y',
           'aiz_blast_range', 'aiz_blast_high', 'aiz_fight_count', 'aiz_fight_next', 'aiz_fight_rise', 'aiz_fight_right']


# a native y-down speed or offset (a build-time number) in scratch's y-up frame
def _up(n):
    if isinstance(n, bool) or not isinstance(n, (int, float)):
        raise ValueError('up() takes a number')
    # js's -0 for a zero
    return -n if n else -0.0


# an if / else-if chain over [condition, blocks] pairs, so a step that changes the state waits for the next tick
def _chain(pairs):
    rest = None
    for condition, body in reversed(pairs):
        rest = when(condition, body, else_=rest)
    return rest


# byte_6914C: the bombs' loop
# adaptation: on the level clock, not each bomb's own animation phase
def _bomb_frame():
    return 0xc + floor(level_frame() / 2) % 2


# the boss row's parts follow it (Refresh_ChildPositionAdjusted: the x offset mirrors w/ the body's facing). each is
# kept as its offset from the row, which the draw adds to the row's drawn place, so a display-rate frame blends a part
# w/ its body
def place_parts(row):
    return [[
        replace(NATIVE_PART['x'], i + 1, part['dx'] * get('flip', row)),
        replace(NATIVE_PART['y'], i + 1, _up(part['dy'])),
    ] for i, part in enumerate(PARTS)]


# a part's place this tick, for the simulation's own reads (the jet's touch, an arm's launch)
def part_x(row, part):
    return get('x', row) + list_item(NATIVE_PART['x'], part)


def part_y(row, part):
    return get('y', row) + list_item(NATIVE_PART['y'], part)


def parts_on(on):
    return [[replace(NATIVE_PART['on'], i + 1, on), replace(NATIVE_PART['frame'], i + 1, part['frame'])]
            for i, part in enumerate(PARTS)]


# byte_69126's jet loop from its first Animate_Raw
def jet_frame():
    return replace(NATIVE_PART['frame'], JET, add(1, (level_frame() - V.aiz_boss_shown) % 4 < 2))


# the body shows w/ its parts (its first draw is a tick after its children's in the source; both start here), touching
def show_body(row):
    return [put('visible', 1, row), V.aiz_boss_shown.set(level_frame()), V.aiz_boss_touch.set(1), V.aiz_boss_jet.set(1),
            parts_on(1), place_parts(row)]


# the body & its parts go (Go_Delete_Sprite_2's $38 bit 4 deletes the children through Child_Draw_Sprite2)
def hide_body(row):
    return [put('visible', 0, row), put('is_target', 0, row), V.aiz_boss_touch.set(0), V.aiz_boss_jet.set(0), parts_on(0)]


# Swing_Setup1 on the row: $C0 down, accelerating up first
def swing_setup(row):
    return [put('vy', 0.75, row), put('range', 0, row)]


# Swing_UpAndDown on the row's vy (native px a tick, down positive) w/ range as $38 bit 0: $10 a tick toward the far
# maximum, holding the speed on the tick it turns (aiz_boss_turned 1)
def swing_step(row):
    return [
        V.aiz_boss_turned.set(0),
        when(get('range', row).eq(0), [
            when(get('vy', row) - 1 / 16 > -0.75, [put('vy', get('vy', row) - 1 / 16, row)],
                 else_=[put('range', 1, row), V.aiz_boss_turned.set(1)]),
        ], else_=[
            when(get('vy', row) + 1 / 16 < 0.75, [put('vy', get('vy', row) + 1 / 16, row)],
                 else_=[put('range', 0, row), V.aiz_boss_turned.set(1)]),
        ]),
    ]


# MoveSprite2 on the row's native speeds
def move_row(row):
    return [put('x', get('x', row) + get('vx', row), row), put('y', get('y', row) - get('vy', row), row)]


# Obj_CreateBossExplosion's explosion control (Obj_BossExpControl2): count explosions every 3 ticks after a first
# wait, each Random_Number's offset within +-range of (x, y), w/ sfx_Explode
def start_blasts(*, count, wait, x, y, range_):
    return [V.aiz_blast_count.set(count), V.aiz_blast_wait.set(wait), V.aiz_blast_x.set(x), V.aiz_blast_y.set(y),
            V.aiz_blast_range.set(range_)]


# the boss pieces' pass loops the pool only while one may be alive
def _pieces_alive(ticks):
    test, keep = V.aiz_boss_pieces < ticks, V.aiz_boss_pieces.set(ticks)
    # every caller passes a lifetime; w/o one the js tests & sets its undefined, a literal w/o a value
    if ticks is None:
        del test['inputs'][1]['value']['value']
        del keep['inputs'][0]['value']['value']
    return when(test, [keep])


# a boss piece from the aiz-piece pool w/ its own columns after spawn_piece's: subtype counts its age or phase, parent
# names the part or flame it follows, origin_x & origin_y hold its offset or drop; cooldown counts down by itself
# the kwargs mirror the js's piece options & act1_story.py calls it, so the signature stays
def boss_piece(c, *, state, x, y, frame=0, vx=0, vy=0, gravity=0, hold=0, visible=1, cooldown=0, age=0, parent=0,  # noqa: PLR0913
               origin=None, flip=1, lifetime=None):
    origin = [0, 0] if origin is None else origin
    columns = [['cooldown', cooldown], ['subtype', age], ['parent', parent], ['origin_x', origin[0]],
               ['origin_y', origin[1]]]
    return [
        *spawn_piece(c, state=state, frame=frame, x=x, y=y, vx=vx, vy=vy, gravity=gravity, hold=hold, visible=visible,
                     flip=flip, lifetime=lifetime),
        *[put(name, value, V.aiz_piece_slot) for name, value in columns],
        _pieces_alive(lifetime),
    ]


def _declarations_after_springs(c):
    return [
        *[scalar(id) for id in SCALARS],
        list_('aiz_boss_flash_frames', FLASH_FRAMES), list_('aiz_boss_blast_frames', BLAST_FRAMES),
        list_('aiz_boss_flame_frames', FLAME_FRAMES), list_('aiz_boss_ground_frames', GROUND_FRAMES),
    ]


# a flame (either phase) & the ground flame hurt while drawn, unless a fire shield turns them (shield_reaction bit 4)
def _damage_kinds(c):
    burning = any_(get('state').eq(S['boss-flame']), get('state').eq(S['flame-explosion']),
                   get('state').eq(S['ground-flame']))
    return [all_(c['is']('aiz-piece'), get('visible').eq(1), burning, ~V.obj_shield.eq(5),
                 near(FLAME_BOX[0] + 8, FLAME_BOX[1] + 11))]


# the fire breath family (objects.py joins it last): the fight's tail row & the pieces both bodies share. the body
# row (aiz_boss_row; the encounter's in kinds/act1_story.py) draws its parts as NATIVE_PART stamps, takes hits in
# aiz_boss_contacts & sets NATIVE_PALETTE; its pool pieces (PIECE_STATE 5-13) move in aiz_boss_pieces
family = {
    'retained': lambda row, rows=None: row['kind'] == FIGHT_KIND,
    # the tail row reloads waiting, inactive & unseen
    'homeResets': lambda *_: when(get('kind').eq(FIGHT_KIND), [put('active', 0), put('visible', 0), put('is_target', 0)]),
    'declarationsAfterSprings': _declarations_after_springs,
    # * a returned list keeps the act 1 build's empty entry, as the js's does
    'afterWindow': lambda c: [for_act(c['acts'], 2, [call('aiz_fight_motion')]) if c['has'](2) else [],
                              call('aiz_boss_blasts'), call('aiz_boss_pieces')],
    'damageKinds': _damage_kinds,
    'afterContactsP2': lambda *_: call('aiz_boss_touch_body'),
    'afterContacts': lambda *_: call('aiz_boss_contacts'),
    # the fight's end sign (engine/objects/end_sign.py) & the hidden monitors' reset w/ the level restart
    'spawnEffectTail': lambda c: SIGN['objects']['spawnEffectTail'](c) if c['has'](2) else [],
    'projectileTail': lambda c: SIGN['objects']['projectileTail'](c) if c['has'](2) else [],
    'proceduresAfterEffects': lambda c: SIGN['objects']['proceduresAfterEffects'](c) if c['has'](2) else [],
    'respawnTail': sign_respawn,
}


# the dropped bomb draws v-flipped; native_draw.py native_stamp calls each flipped rule w/ c, get & draws
# (the explicit forms, so a case's stand-in get can return a plain value)
def _flipped(*, c=None, get, draws=None):
    return and_(eq(get('kind'), 'aiz-piece'), eq(get('state'), S['bomb-fall']))


# the native draw policy: the fight row draws the miniboss; the pool pieces' library kinds, priority words & bits (the
# bombs, flashes & a landed bomb's explosions sit on line 0 low, make_art_tile(...,0,0); the flames, their explosions
# & the debris are high), the dropped bomb's v-flip, the line 2 palette kinds & the parts
POOL = 'aiz-piece:'


def _pool(state):
    return POOL + str(S[state])


draw = {
    'drawAlias': {FIGHT_KIND: 'aiz-miniboss'},
    'stateKinds': {
        'aiz-piece': {S['boss-craft']: 'aiz-miniboss-small', S['bomb-rise']: 'aiz-miniboss', S['bomb-fall']: 'aiz-miniboss',
                      S['launch-flash']: 'aiz-miniboss', S['bomb-explosion']: 'boss-explosion',
                      S['boss-flame']: 'aiz-miniboss-flame', S['flame-explosion']: 'boss-explosion',
                      S['ground-flame']: 'aiz-miniboss-flame', S['boss-debris']: 'aiz-miniboss'},
        # engine/objects/end_sign.py's sign (effect state 10) & its stub (11), act 2 art
        'projectile': {10: 'signpost', 11: 'signpost-stub'},
    },
    # the priority words' sources: ObjDat3_6904A, word_6902A then loc_688B0, byte_69022, ObjDat3_69032, the flames,
    # word_69056 & ObjSlot_EndSigns
    'priority': {
        **read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'DRAW_PRIORITY', dict, 2),
        **{_pool(state): word
           for state, word in read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'POOL_PRIORITY', dict, 9).items()},
    },
    'high': {
        _pool(state): bit
        for state, bit in read_table('zones/angel-island/assets/tables/bosses-fire_breath.json', 'POOL_HIGH', dict, 9).items()
    },
    'flipped': _flipped,
    # the end boss (kinds/act2_boss.py) flashes on boss-flash too; it has no post-hit words, so it draws its normal art there
    'palette': {'kinds': ['aiz-miniboss', 'aiz-miniboss-small', 'aiz-end-boss'], 'states': PALETTE_STATES},
    'parts': [{'priority': part['priority'], 'high': part['high']} for part in PARTS],
}
owns = []


def exclude(*_):
    return None


player_poses = {'names': []}


# sonic hasn't died this tick (a death this tick skips the touches)
def _still_alive():
    return V.deaths.eq(V.deaths_before)


# the body's touch: an attack takes a hit (boss_hit: 32 ticks of flash & sfx_BossHit, the last its defeat), any other
# touch hurts; the jet ($9C) hurts whenever it is out, unless a fire shield turns it (loc_686BE's shield_reaction bit 4)
def _contact(c, row, defeat):
    took_hit = [V.obj_boss_hp.change(-1), put('cooldown', FLASH_TICKS, row), V.aiz_boss_hit.set(1)]
    jet_touched = all_(
        V.aiz_boss_jet > 0, ~V.obj_shield.eq(5), _still_alive(),
        abs_(V.player_x - part_x(row, JET)) < JET_BOX[0] + 8, abs_(V.player_y - part_y(row, JET)) < JET_BOX[1] + 11,
    )

    # Touch_Process takes one touch a frame & the body sits ahead of its jet, so a body touch while it can be touched
    # is the frame's touch and the jet waits for the next
    def jet():
        return [when(jet_touched, damage(part_x(row, JET)))]

    return [
        when(all_(V.aiz_boss_touch > 0, get('cooldown', row).eq(0), _still_alive()), [
            V.obj_i.set(row), call('s3k_object_delta'),
            when(near(BODY_BOX[0] + 8, BODY_BOX[1] + 11) | V.hit_request.eq(row), [
                when(c['attacking'](), boss_hit(hit=took_hit, defeat=defeat), else_=damage(get('x', row))),
            ], else_=jet()),
        ], else_=jet()),
        # homing reaches the body while it takes hits
        put('is_target', add(0, (V.aiz_boss_touch > 0) & get('visible', row).eq(1)), row),
        # loc_68F62's line 2 words: the flash on even counts (unless the flashing option is off), then the $644 the first
        # hit leaves
        set_(NATIVE_PALETTE, 0), when(V.aiz_boss_hit, [set_(NATIVE_PALETTE, POST_HIT)]),
        when(all_(get('cooldown', row) > 0, flicker(c['view'], get('cooldown', row)).eq(0), ~V.opt_flash),
             [set_(NATIVE_PALETTE, FLASH)]),
    ]


# the explosion control: Random_Number's new high word is the x offset & the old seed's high word (d0's upper half,
# which the swap reads) the y, each masked to 2 * range - 1
def _blast_tick():
    def offset(word):
        return word % (2 * V.aiz_blast_range) - V.aiz_blast_range

    return [
        when(V.aiz_blast_count > 0, [
            V.aiz_blast_wait.change(-1),
            when(V.aiz_blast_wait < 0, [
                V.aiz_blast_wait.set(2), V.aiz_blast_count.change(-1),
                V.aiz_blast_high.set(floor(V.s3k_rng_seed / 65536)),
                when((V.s3k_rng_seed % 65536).eq(0), [V.aiz_blast_high.set(RANDOM_RESEED // 65536)]),
                call('s3k_random_number'),
                V.obj_i.set(V.aiz_boss_row), V.obj_effect_type.set(5), call('s3k_spawn_effect'),
                when(V.obj_projectile_slot > 0, [
                    put('x', V.aiz_blast_x + offset(V.s3k_rng_word), V.obj_projectile_slot),
                    put('y', V.aiz_blast_y - offset(V.aiz_blast_high), V.obj_projectile_slot),
                ]),
                broadcast('sfx_boss_explosion'),
            ]),
        ]),
    ]


# one pool piece's tick by its state (the first state that matches); kinds/common.py piece_tick moves the craft &
# debris afterwards, & every other boss piece moves here
def _piece_tick(c, fight):
    view = c['view']
    # the view's scale from the source's 320 x 224 screen, for the encounter's screen-placed drops
    sy = view['height'] / 224

    def piece(name):
        return get('state').eq(S[name])

    # the craft (loc_68E7E): unseen through the wait, then flying
    craft = [when(all_(get('timer').eq(0), get('visible').eq(0)), [put('visible', 1)])]
    # a bomb on the way up (subtype 1, 4 px a tick w/ byte_6914C's loop), its 9-tick wait at the top (subtype 2: an A
    # bomb unseen in loc_6888E's routine 4, a B bomb drawn as loc_68C96 draws in every routine), then the drop: x on
    # its column, y $20 above the screen, v-flipped (bomb-fall), an A bomb w/ sfx_MissileThrow
    drop = [
        put('state', S['bomb-fall']), put('x', get('origin_x')), put('y', V.camera_y + 0x90 * sy),
        when(get('origin_y').eq(0), [put('subtype', 3), put('cooldown', 0x61), broadcast('sfx_missile_throw')],
             else_=[put('subtype', 4), put('cooldown', get('origin_y'))]),
    ]
    bomb_rise = [
        put('frame', _bomb_frame()),
        when(get('subtype').eq(0), [put('subtype', 1)], else_=[
            when(get('subtype').eq(1), [
                put('y', get('y') + 4), when(get('cooldown').eq(0), [put('subtype', 2), put('cooldown', 9)]),
            ], else_=[put('visible', add(0, get('origin_y') > 0)), when(get('cooldown').eq(0), drop)]),
        ]),
    ]
    # the drop: an A bomb falls 97 ticks & goes (3); a B bomb hangs word_68F28 + 1 ticks (4), then falls to the floor
    # (5: ObjHitFloor_DoRoutine, or past the view's bottom) & bursts (loc_68D70) into ChildObjDat_690D8's 7 explosions
    # after loc_68D88's waits. adaptation: it falls at the view's scale, as the encounter's screen is the wider view
    landed = any_(V.s3k_sensor_found & (V.s3k_sensor_distance < 0), get('y') < V.camera_y - (view['height'] / 2 + 64))
    burst = [
        V.aiz_boss_k.set(V.obj_i), put('active', 0), broadcast('sfx_missile_explode'),
        *[boss_piece(c, state=S['bomb-explosion'], x=get('x', V.aiz_boss_k) + dx, y=get('y', V.aiz_boss_k) + _up(dy),
                     visible=0, cooldown=2 * (12 - 2 * k) + 2, lifetime=64) for k, (dx, dy) in enumerate(BOMB_BURST)],
        V.obj_i.set(V.aiz_boss_k),
    ]
    bomb_fall = [
        put('frame', _bomb_frame()), put('visible', 1),
        when(get('subtype').eq(4), [when(get('cooldown').eq(0), [put('subtype', 5)])], else_=[
            put('y', get('y') - 4 * sy),
            when(get('subtype').eq(3), [when(get('cooldown').eq(0), [put('active', 0)])], else_=[
                *floor_distance(get('x'), get('y') - 8),
                when(landed, burst),
            ]),
        ]),
    ]
    # the launch flash follows its arm (parent, a part) for its 18 ticks
    launch_flash = [
        put('x', part_x(V.aiz_boss_row, get('parent'))), put('y', part_y(V.aiz_boss_row, get('parent')) - 4),
        when(get('cooldown').eq(0), [put('active', 0)],
             else_=[put('frame', list_item('aiz_boss_flash_frames', len(FLASH_FRAMES) + 1 - get('cooldown')))]),
    ]
    # a landed bomb's explosion: unseen through its wait, then AniRaw_BossExplosion
    bomb_explosion = [
        when(get('cooldown').eq(0), [
            put('visible', 1), put('subtype', get('subtype') + 1),
            when(get('subtype') > len(BLAST_FRAMES), [put('active', 0)],
                 else_=[put('frame', list_item('aiz_boss_blast_frames', get('subtype')))]),
        ]),
    ]
    # the ground flame stays where it started, stepping outward as its frames change (word_68A18)
    ground_flame = [
        when(get('subtype') > len(GROUND_FRAMES), [put('active', 0)], else_=[
            put('frame', list_item('aiz_boss_ground_frames', get('subtype'))),
            *[when(get('subtype').eq(age + 1), [put('x', get('x') - step * get('flip'))])
              for age, step in GROUND_STEPS.items()],
            put('subtype', get('subtype') + 1),
        ]),
    ]
    # the debris (Obj_FlickerMove): drawn every other tick from the second after it spawns
    debris = [put('subtype', get('subtype') + 1),
              put('visible', add(0, (get('subtype') > 0) & flicker(view, get('subtype')).eq(0)))]
    return _chain([
        [piece('boss-craft'), craft],
        [piece('bomb-rise'), bomb_rise],
        [piece('bomb-fall'), bomb_fall],
        [piece('launch-flash'), launch_flash],
        [piece('bomb-explosion'), bomb_explosion],
        *([[any_(piece('boss-flame'), piece('flame-explosion')), _fight_flame(c, fight)]] if fight else []),
        [piece('ground-flame'), ground_flame],
        [piece('boss-debris'), debris],
    ])


# a fight flame follows the body (parent 1-4, its place in Child1_AIZ_MinibossFlames) unseen through its wait, then
# shows byte_6915F & turns into its explosion; the nearest flame's turn spawns the ground flame
def _fight_flame(c, fight):
    ground_flame = [
        V.aiz_boss_k.set(V.obj_i),
        *boss_piece(c, state=S['ground-flame'], x=get('x', fight) - 0x60 * get('flip', fight), y=get('y', fight),
                    flip=get('flip', fight), age=1, lifetime=64),
        V.obj_i.set(V.aiz_boss_k),
    ]
    return [
        put('x', get('x', fight) + get('origin_x') * get('flip', fight)), put('y', get('y', fight) - get('origin_y')),
        put('flip', get('flip', fight)),
        when(get('cooldown').eq(0), [
            put('visible', 1), put('subtype', get('subtype') + 1),
            when(get('subtype') > len(FLAME_FRAMES), [put('active', 0)], else_=[
                put('frame', list_item('aiz_boss_flame_frames', get('subtype'))),
                when(get('subtype').eq(FLAME_TURNS + 1), [
                    put('state', S['flame-explosion']),
                    when(get('parent').eq(len(FLAMES)), ground_flame),
                ]),
            ]),
        ]),
    ]


# the fight's routine on its tail row: the spawn, the camera lock, the descent, then the hover, flames, rise or fall,
# pause & pass cycle until its six hits, & the defeat
def _fight_motion(c, fight):
    def step_is(name):
        return get('state', fight).eq(F[name])

    def to_step(name):
        return put('state', F[name], fight)

    def timer(t):
        return put('timer', t, fight)

    def tick():
        return put('timer', get('timer', fight) - 1, fight)

    def done():
        return get('timer', fight) < 0

    # the fight's camera lock: Camera_min_X = Camera_max_X = $10E0, which Player_LevelBound holds sonic to
    lock_camera = [V.s3k_cam_min_x.set(cx(FIGHT['camera'])), V.s3k_cam_max_x.set(cx(FIGHT['camera'])),
                   V.s3k_boss_camera_lock.set(1)]
    # loc_68B34: rise or descend 96 px, alternating on $38 bit 2; a rise leads to the horizontal pass, a descent back
    # to the hover
    rise_fall = [
        to_step('riseFall'), timer(0x5f), put('vx', 0, fight),
        when(V.aiz_fight_rise.eq(0),
             [V.aiz_fight_rise.set(1), put('vy', -1, fight), V.aiz_fight_next.set(NEXT['pausePass'])],
             else_=[V.aiz_fight_rise.set(0), put('vy', 1, fight), V.aiz_fight_next.set(NEXT['hover'])]),
    ]

    # loc_68B7C: stop & wait $10 + 1 ticks
    def pause(next_):
        return [to_step('pause'), put('vx', 0, fight), put('vy', 0, fight), timer(0x10), V.aiz_fight_next.set(next_)]

    # loc_68ACC: hover 20 + 1 ticks, then loc_68ADE's 30 + 1 before the flames
    hover = [to_step('hover'), timer(20), V.aiz_fight_next.set(NEXT['hover']), put('vx', 0, fight), swing_setup(fight)]
    # loc_68AFE: sfx_FlamethrowerQuiet & the four flames; the swing counts 8 reversals more
    flame_burst = [
        to_step('flames'), V.aiz_fight_count.set(8), broadcast('sfx_flamethrower'),
        *[boss_piece(c, state=S['boss-flame'], x=get('x', fight), y=get('y', fight), visible=0, cooldown=wait + 2,
                     parent=k + 1, origin=[dx, dy], lifetime=64) for k, (dx, dy, wait) in enumerate(FLAMES)],
    ]

    # Swing_UpAndDown_Count: a reversal counts aiz_fight_count down & ends the step past 0
    def count_turn():
        return when(V.aiz_boss_turned, [V.aiz_fight_count.change(-1)])

    def counted():
        return V.aiz_boss_turned & (V.aiz_fight_count < 0)

    # the spawn: init w/ Boss_flag & Pal_AIZMiniboss (loc_68A46), unseen until its descent
    spawn = [
        set_(FIGHT_SPAWN, 0), set_(BOSS_FLAG, 1), put('active', 1, fight), put('visible', 0, fight),
        put('x', FIGHT['x'], fight), put('y', _up(FIGHT['y']), fight), put('flip', 1, fight),
        put('vx', 0, fight), put('vy', 0, fight), put('cooldown', 0, fight), to_step('armed'),
        V.obj_boss_hp.set(FIGHT['hp']), V.aiz_boss_hit.set(0), V.aiz_boss_row.set(fight), set_(NATIVE_PART_ROW, fight),
        parts_on(0), V.aiz_fight_rise.set(0), V.aiz_fight_right.set(0),
    ]
    # loc_68B92: the pass, 1 px a tick w/ the swing, its way flipping on $38 bit 3 (the first goes left)
    start_pass = [
        to_step('pass'), V.aiz_fight_count.set(4), V.aiz_fight_next.set(NEXT['flip']),
        when(V.aiz_fight_right.eq(0), [V.aiz_fight_right.set(1), put('vx', -1, fight)],
             else_=[V.aiz_fight_right.set(0), put('vx', 1, fight)]),
        swing_setup(fight),
    ]
    # loc_68BBC: 4 + 1 reversals, then loc_68BDC turns the sprite (& moves) for 5 more, then loc_68BF6's pause before
    # the descent
    turn = [V.aiz_fight_count.set(4), V.aiz_fight_next.set(NEXT['pauseRiseFall']),
            put('flip', -1 * get('flip', fight), fight), move_row(fight)]
    # Wait_FadeToLevelMusic, then loc_68C02: Obj_EndSignControl (the body & its parts go) & the four debris pieces.
    # adaptation, on purpose: CreateChild1_Normal copies no render flags, so the rom's debris always faces left; here
    # it follows the craft's facing (offsets & x speeds mirrored, art flipped), as Sonic 3 A.I.R.'s fix does
    facing = get('flip', fight)
    debris = [boss_piece(c, state=S['boss-debris'], frame=0xe + k, x=get('x', fight) + facing * dx,
                         y=get('y', fight) + _up(dy), vx=facing * vx, vy=_up(vy), gravity=0x38 / 256, hold=1, visible=0,
                         age=-1, flip=facing, lifetime=300)
              for k, (dx, dy, vx, vy) in enumerate(DEBRIS)]
    routine = _chain([
        [step_is('wait'), [when(all_(V[FIGHT_SPAWN].eq(1), get('active', fight).eq(0)), spawn)]],
        # loc_68A6E: the camera reaches $10E0: the lock, cmd_FadeOut & the 3 * 60 wait
        [step_is('armed'), [when(~(V.camera_native_x < cx(FIGHT['camera'])), [
            *lock_camera, V.obj_boss_started.set(1), broadcast('boss_music_fade'), to_step('lock'), timer(3 * 60),
        ])]],
        # loc_68A94: mus_Miniboss & the descent from the next tick, 1 px a tick for $AF + 1 ticks w/ the jet, nozzle &
        # idle arms (loc_68C12 waits for $38 bit 1, which loc_68ADE sets only for knuckles)
        [step_is('lock'), [tick(), when(done(), [
            to_step('descend'), timer(0xaf), put('vy', 1, fight), broadcast('boss_music_start'),
        ])]],
        [step_is('descend'), [
            when(get('visible', fight).eq(0), show_body(fight)), move_row(fight), tick(), when(done(), hover),
        ]],
        [step_is('hover'), [swing_step(fight), move_row(fight), tick(), when(done(), [
            when(V.aiz_fight_next.eq(NEXT['hover']), [V.aiz_fight_next.set(NEXT['flames']), timer(30)], else_=flame_burst),
        ])]],
        # loc_68B1C: the swing until the first upward reversal after 9
        [step_is('flames'), [
            swing_step(fight), count_turn(), when(counted() & (get('vy', fight) < 0), rise_fall, else_=move_row(fight)),
        ]],
        [step_is('riseFall'), [move_row(fight), tick(), when(done(), [
            when(V.aiz_fight_next.eq(NEXT['hover']), hover, else_=pause(NEXT['pass'])),
        ])]],
        [step_is('pause'), [tick(), when(done(), [when(V.aiz_fight_next.eq(NEXT['pass']), start_pass, else_=rise_fall)])]],
        [step_is('pass'), [swing_step(fight), count_turn(), when(counted(), [
            when(V.aiz_fight_next.eq(NEXT['flip']), turn, else_=pause(NEXT['riseFall'])),
        ], else_=move_row(fight))]],
        [step_is('defeat'), [tick(), when(get('timer', fight) < 1, [
            *debris, hide_body(fight), V.s3k_boss_camera_lock.set(0), to_step('done'), call('s3k_act_clear'),
        ])]],
    ])
    return [
        routine,
        when(all_(get('visible', fight) > 0, ~step_is('done')), [place_parts(fight), jet_frame()]),
    ]


# loc_68FB6: the fight's last hit stops it, starts 31 explosions within +-$20 of it (CreateBossExp10, the first at
# once) & BossDefeated_StopTimer (the clock stops, +1,000); the body waits 64 ticks still drawn, untouchable, its
# jet harmless (status bit 7)
def _fight_defeat(fight):
    return [
        put('state', F['defeat'], fight), put('timer', CLEAR_WAIT, fight), put('vx', 0, fight), put('vy', 0, fight),
        put('cooldown', 0, fight),
        V.obj_boss_defeated.set(1), V.score.change(1000), V.target_valid.set(0), V.aiz_boss_touch.set(0),
        V.aiz_boss_jet.set(0),
        *start_blasts(count=31, wait=0, x=get('x', fight), y=get('y', fight), range_=0x20), call('aiz_boss_blasts'),
    ]


# the encounter's & fight's shared procedures: s3k_boss_reset, the explosions, the pieces, the contacts & the fight.
# encounter(c) is kinds/act1_story.py's, returning its body row, reset blocks & procedures
def create_aiz_boss(c, *, encounter):
    acts, has = c['acts'], c['has']
    pool = rows_of(c, 'aiz-piece')
    fight = (rows_of(c, FIGHT_KIND) or [None])[0] if has(2) else 0
    if has(2) and not fight:
        raise ValueError('Angel Island act 2 needs its fire breath tail row')
    own = encounter(c)
    # a death restarts the level (Level clears Object_RAM & Boss_flag): both bodies reload waiting, line 2 & the parts
    # go back, the boss pieces & explosions end, and the fight's lock lets the camera go: the bounds are the reload's
    # (game.py cameraReset, the checkpoint's act), which ran before this on a respawn, so none come back from the lock
    end_pieces = [V.obj_i.set(pool[0]), repeat(len(pool), [
        when(~(get('state') < S['boss-craft']), [put('active', 0)]), V.obj_i.change(1),
    ])] if pool else []
    boss_reset = procedure('s3k_boss_reset', [
        V.obj_boss_controlled.set(0), V.obj_boss_capture_cooldown.set(0), V.obj_boss_started.set(0),
        V.obj_boss_defeated.set(0),
        V.s3k_boss_camera_lock.set(0),
        V.aiz_boss_row.set(0), set_(NATIVE_PART_ROW, 0), parts_on(0), set_(NATIVE_PALETTE, 0), V.aiz_boss_hit.set(0),
        V.aiz_boss_touch.set(0), V.aiz_boss_jet.set(0),
        V.aiz_blast_count.set(0), V.aiz_boss_pieces.set(0),
        end_pieces,
        *own['reset'],
        [put(name, 0, fight) for name in ['state', 'active', 'visible', 'cooldown', 'is_target']] if fight else [],
    ])
    pieces = [when(V.aiz_boss_pieces > 0, [
        V.aiz_boss_pieces.change(-1),
        V.obj_i.set(pool[0]), repeat(len(pool), [
            when(all_(get('active').eq(1), ~(get('state') < S['boss-craft'])), _piece_tick(c, fight)), V.obj_i.change(1),
        ]),
    ])] if pool else []
    encounter_touch = _contact(c, own['row'], []) if has(1) and own['row'] else []
    fight_touch = when(V.aiz_boss_row.eq(fight), _contact(c, fight, _fight_defeat(fight))) if fight else []
    # Player_LevelBound against the locked screen's edges
    fight_bounds = when(V.s3k_boss_camera_lock, level_bound(bound_left(), bound_right())) if fight else []
    return {
        'declarations': [],
        'procedures': [
            boss_reset,
            *own['procedures'],
            *([procedure('aiz_fight_motion', _fight_motion(c, fight))] if fight else []),
            procedure('aiz_boss_blasts', _blast_tick()),
            procedure('aiz_boss_pieces', pieces),
            procedure('aiz_boss_touch_body', [for_act(acts, 1, encounter_touch, fight_touch)],
                      label='touch the fire breath boss',
                      comment='Sonic runs this after his other contacts. A computer-controlled Tails runs it in his own pass.'),
            procedure('aiz_boss_contacts', [call('aiz_boss_touch_body'), for_act(acts, 2, fight_bounds)]),
        ],
    }
