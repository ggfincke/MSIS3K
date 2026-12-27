# zones/angel-island/bosses/act2_boss.py
# angel island's end boss family: Obj_AIZEndBoss w/ its arms, nozzles, flames, fireballs, splashes, ship & defeat

from engine.core.tables import read_table
from dataclasses import dataclass
from typing import Any

from engine.core.acts import for_act
from engine.core.animate import flicker
from engine.core.blocks import (V, add, append, broadcast, call, change, eq, floor, list_, procedure, repeat, replace, scalar,
                           set_, sub, when)
from engine.core.blocks import item as list_item
from engine.objects.cutscene_knuckles import MUSIC_FADE
from engine.objects.rows import all_, any_, damage, get, near, put
from engine.player.physics import boss_hit
from zones.angel_island.bosses.fire_breath import BOSS_FLAG, start_blasts, swing_setup, swing_step
from zones.angel_island.objects.common import PIECE_STATE, floor_distance, level_frame, rows_of, spawn_piece
from zones.angel_island.objects.native_draw import NATIVE_HIGH, NATIVE_PALETTE

# Obj_AIZEndBoss
owns = [0x92]
BODY = 'aiz-end-boss'
# the knuckles route's own placement of the boss, which never loads for sonic
KNUCKLES_BOSS = 736
# AIZBossSonicDat: _unkFA82 (the lock's camera) & _unkFA84 / _unkFA86 (the arena's origin)
ARENA = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'ARENA', dict, 3)
# the interface the game declares & resets: the lock (the game's bounds, music & slide), the defeat & the capsule's
# flag; traversal_b's bridges read the burn & the lowering
FLAG = {'lock': 'aiz_boss_lock', 'defeat': 'aiz_boss_defeat', 'capsule': 'aiz_boss_capsule', 'burn': 'aiz_fire_bridge_burn',
        'lower': 'aiz_drawbridge_lower'}

# the tail rows (objects.py TAIL_LAYOUT): Child1_MakeRoboShip (subtype 8) & its Obj_RobotnikHead2, the two arms
# (ChildObjDat_69D18, word_69CE0) & nozzles (ChildObjDat_69D26, word_69CE6); their art bit
# follows the body's via Child_SyncDraw & NATIVE_HIGH, & this family admits the unseen rows (visible 0) to the draw
KIND = {'ship': 'aiz-end-boss-ship', 'head': 'aiz-end-boss-head', 'arm': 'aiz-end-boss-arm', 'nozzle': 'aiz-end-boss-nozzle'}


def _template(kind, priority):
    return {'kind': kind, 'x': 0, 'y': 0, 'origin_x': 0, 'origin_y': 0, 'flip': 1, 'flip_y': 1, 'active': 0, 'visible': 0,
            'frame': 0, 'width': 0x20, 'top': 0x20, 'priority': priority, 'high': 1, 'source': -8}


BOSS_ROWS = [_template(KIND[name], priority)
             for name, priority in read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'BOSS_ROWS', tuple, 6)]

# the pool's states (kinds/common.py PIECE_STATE), each drawing the end boss's sheet (line 2, w/ the flash) at its
# source word, all on high art (make_art_tile(ArtTile_AIZEndBoss,x,1) or the attacking body's bit their parents copied)
P = PIECE_STATE
POOL_STATES = {
    P[name]: word
    for name, word in read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'POOL_STATES', dict, 8).items()
}

# byte_69D98: the emerge & dive flicker from its second pair, one tick each ($2B is the blank frame), then $F4
FLICKER = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'FLICKER', list, 12)
# byte_69DB3: the rise by tick, then $F4 (loc_6933A) on the 20th
RISE = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'RISE', list, 19)
# byte_69DBE: arm 0's reach from its second pair, its $F4 on the 20th
REACH = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'REACH', list, 19)
# the body's routines: the wait, the lock's Obj_Wait, then the cycle (loc_692A0's emerge, loc_69302's rise, loc_6933A's
# swing & attack, loc_693C0's routine 8, loc_693FA's dive, loc_6942A's move) & the defeat
R = {'wait': 0, 'lock': 1, 'emerge': 2, 'rise': 4, 'swing': 6, 'still': 8, 'dive': 10, 'move': 12, 'dead': 20, 'gone': 21}
# the cycle's waits (Obj_Wait n fires n + 1 ticks on): Obj_AIZEndBossMusic & the init after the lock, the swing's attack
# (loc_6937E) & the first cycle's burn (loc_693DC), routine 8, the dive & the move
T = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'T', dict, 6)
# loc_69A66's word_69AC8 targets from (_unkFA84, _unkFA86), by angle / 4
SPOTS = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'SPOTS', list, 4)
# byte_69B0E: a nozzle's aim (child dx, dy & frame) by step: angles 0 & $C, then 4 & 8
AIM = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'AIM', list, 2)
# off_69B72's flame offsets from the nozzle (ChildObjDat_69D3E/46/4E) by angle / 4, & loc_69B7A's fireball offsets
# (word_69BC2), speeds (word_69BD2, 8.8) & scripts (byte_69E1D / byte_69E23) by angle / 4
FLAME_AT = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'FLAME_AT', list, 4)
FIREBALL_AT, FIREBALL_V = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'FIREBALL_AT', list, 4), read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'FIREBALL_V', list, 4)


# byte_69DC9 / byte_69DF3 from its second byte: a flame's frame each tick (40 ticks, the last its $F4)
FLAME_FRAMES = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'FLAME_FRAMES', list, 2)
# the fireball's loop (Animate_Raw delay 1 from the script's second frame) & the roll's (byte_69E29)
FIREBALL_FRAMES, ROLL_FRAMES = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'FIREBALL_FRAMES', list, 2), read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'ROLL_FRAMES', list, 4)
# byte_69E38 (the trail's own x_vel is 0, so loc_6995A never takes byte_69E2F), &
# Go_Delete_Sprite still draws its last frame once more
TRAIL = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'TRAIL', list, 17)
# byte_69E4A & byte_69E65 from their second pairs, one tick each (bit 6 the x flip, $2B blank): the splash, & the dive's
# falling one after its $F4 (loc_69A04: y_vel $800)
SPLASH = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'SPLASH', list, 12)
SPLASH_FALL = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'SPLASH_FALL', list, 12)
# byte_69E41: the rise splash (loc_69996, $30 above the body), its last frame once more as it goes
RISE_SPLASH = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'RISE_SPLASH', list, 19)
# ChildObjDat_69D66's six debris & the arms' flight (both on Obj_VelocityIndex)
DEBRIS = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'DEBRIS', list, 6)
ARM_FLY = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'ARM_FLY', list, 2)
# the arms' offsets, a nozzle's rest offset & frame, & how far the ship & its head sit above
ARM_AT, NOZZLE_REST, SHIP_DY, HEAD_DY = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'ARM_AT', list, 2), read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'NOZZLE_REST', list, 3), -0x14, -0x1c
# Touch_Sizes: the body's $16, a flame's $17 & a fireball's $1A
BODY_BOX, FLAME_BOX, FIREBALL_BOX = read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'BODY_BOX', list, 2), read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'FLAME_BOX', list, 2), read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'FIREBALL_BOX', list, 2)
# sub_69BE2: a hit's $20 ticks of word_69C78's flash on even counts; the defeat's waits (Wait_FadeToLevelMusic,
# Obj_Wait after loc_69482, Obj_Song_Fade_ToLevelMusic)
FLASH, HITS, DEFEAT = 0x20, 8, read_table('zones/angel-island/assets/tables/bosses-act2_boss.json', 'DEFEAT', dict, 5)
GRAVITY = 0x38 / 256


# the family's own scalars & lists: their ids, reads & writes
def _s(name):
    return 'aiz_eb_' + name


def _v(name):
    return V[_s(name)]


def _set(name, value):
    return set_(_s(name), value)


SCALARS = ['r', 'p', 'c', 'first', 'angle', 'flash', 'hurt', 'cf', 'shown', 'high', 'lk', 'arm_r', 'arm_c', 'arm_bit', 'n',
           'k', 'row', 'ship_y', 'ship_vy', 'ship_r', 'ship_c', 'd']
# per nozzle (1 & 2): routine, wait, step index & aim
NOZZLE = ['r', 'c', 'aim', 'step', 'dx', 'dy', 'frame', 'angle']

# the native draw policy: the rows & pool states draw the end boss's sheet, the ship & head robotnik's
POOL = 'aiz-piece:'
draw = {
    'drawAlias': {KIND['ship']: 'robotnik-ship', KIND['head']: 'robotnik-ship', KIND['arm']: BODY, KIND['nozzle']: BODY},
    'stateKinds': {'aiz-piece': {state: BODY for state in POOL_STATES}},
    'priority': {POOL + str(state): word for state, word in POOL_STATES.items()},
    'high': {POOL + str(state): 1 for state in POOL_STATES},
}


def exclude(o, act):
    if act == 2 and o.get('index') == KNUCKLES_BOSS:
        return 'knuckles route end boss: AIZBossKnuxDat only; never loads for sonic'
    return None


player_poses = {'names': []}


# a reporter choosing between two values on a condition (true 1, false 0), as scratch has no conditional reporter
# (the explicit sub, as both values may be literals)
def _pick(condition, yes=1, no=0):
    return condition * sub(yes, no) + no


# ObjDat_AIZEndBoss's $280 & its init's high bit; the window never admits it (this family draws it)
def _init_row(row, o, act=None, **_):
    if o['id'] == 0x92:
        row.update(priority=0x280, visible=0, width=0x28, top=0x20)


def _declarations_after_springs(c):
    if not c['has'](2):
        return []
    aims = [aim for angle in AIM for aim in angle]
    return [
        *[scalar(_s(name)) for name in SCALARS],
        *[list_(_s('nz_' + name), [0, 0]) for name in NOZZLE],
        list_(_s('flicker'), FLICKER), list_(_s('rise'), RISE), list_(_s('reach'), REACH),
        list_(_s('aim_dx'), [dx for dx, _, _ in aims]), list_(_s('aim_dy'), [dy for _, dy, _ in aims]),
        list_(_s('aim_frame'), [frame for _, _, frame in aims]),
        list_(_s('flame_frames'), [frame for script in FLAME_FRAMES for frame in script]),
        list_(_s('fireball_frames'), [frame for script in FIREBALL_FRAMES for frame in script]),
        list_(_s('roll_frames'), ROLL_FRAMES), list_(_s('trail'), TRAIL),
        list_(_s('splash'), SPLASH), list_(_s('splash_fall'), SPLASH_FALL), list_(_s('rise_splash'), RISE_SPLASH),
    ]


# a flame ($97) & a fireball ($9A) hurt unless a fire shield turns them (shield_reaction bit 4)
def _damage_kinds(c):
    flame = all_(get('state').eq(P['end-flame']), near(FLAME_BOX[0] + 8, FLAME_BOX[1] + 11))
    fireball = all_(get('state').eq(P['end-fireball']), near(FIREBALL_BOX[0] + 8, FIREBALL_BOX[1] + 11))
    return [all_(c['is']('aiz-piece'), ~V.obj_shield.eq(5), any_(flame, fireball))]


# a new run (objects_reset) puts the boss back to its wait w/ its rows gone; s3k_boss_reset ends the pool's boss
# pieces & line 2's flash
def _reset(c):
    rows = [row for kind in KIND.values() for row in rows_of(c, kind)]
    return [_set('r', R['wait']), _set('c', 0), _set('cf', 0), _set('flash', 0), _set('hurt', 0), _set('shown', 0),
            _set('ship_r', 0), _set('ship_c', 0), *[put('active', 0, row) for row in rows]]


# a death restarts the level, so Obj_AIZEndBoss loads again at Obj_AIZEndBossWait: act 2's respawn runs the reset &
# sends the body home w/ no hits to count (objects_reset homes it for a new run; the next lock's init sets the 8)
def _respawn(c):
    boss = _first(rows_of(c, BODY))
    return [*_reset(c), V.obj_i.set(boss), call('s3k_object_home'), put('is_target', 0, boss), V.obj_boss_hp.set(0)]


def _first(rows):
    return (rows or [None])[0]


# a row's draw this tick: its place (native; the body keeps its own 16.16 place), frame, facing & bit, admitted to the
# draw
def _place(row, x, y, frame, flip, high):
    moved = [] if x is None else [put('x', x, row), put('y', 0 - y, row)]
    return [put('active', 1, row), moved, put('frame', frame, row), put('flip', flip, row),
            replace(NATIVE_HIGH, row, high), append('obj_slots', row)]


def _go(routine):
    return [_set('r', routine), _set('c', 0)]


# each routine's step runs on the routine the tick began in, so a step that changes it waits for the next tick
def _was(routine):
    return _v('p').eq(routine)


def _random_angle():
    return _set('angle', 4 * (floor(V.s3k_rng_word / 4) % 4))


def _nz(name, n):
    return list_item(_s('nz_' + name), n)


def _nz_set(name, n, value):
    return replace(_s('nz_' + name), n, value)


def _aim_step(n):
    side = _pick(_nz('angle', n).eq(0) | _nz('angle', n).eq(0xc), 0, 1)
    return [
        _set('k', 4 * side + _nz('step', n) + 1),
        _nz_set('dx', n, list_item(_s('aim_dx'), _v('k'))), _nz_set('dy', n, list_item(_s('aim_dy'), _v('k'))),
        _nz_set('frame', n, list_item(_s('aim_frame'), _v('k'))),
        _nz_set('step', n, _nz('step', n) + 1),
    ]


# the ship's rise ends this many ticks after the lowering
SHIP_GONE = DEFEAT['shipGone'] - DEFEAT['lower']


@dataclass(frozen=True)
class _Piece:
    """One end boss piece for the aiz-piece pool: its state, native place & the columns it starts with."""

    state: int
    # native place (y down)
    x: Any
    y: Any
    frame: Any = 0
    flip: Any = 1
    # native px a tick (vy up) & gravity off vy
    vx: Any = 0
    vy: Any = 0
    gravity: Any = 0
    lifetime: int = 300
    # the nozzle or angle it follows
    parent: Any = 0
    # its offset, or its state
    origin: tuple = (0, 0)
    # top: an angle / 4
    angle: Any = 0
    # 1 keeps the pool's motion off its spawn tick
    hold: int = 0


# the body's procedures: its tick (body, ship, arms, nozzles & pool pieces) & its touch. each method builds one routine
# or draw as the js's closure did; the blocks they share (emerge, hit_step, move_body) are built once in __init__
class _EndBossProcedures:
    def __init__(self, c):
        boss = _first(rows_of(c, BODY))
        if not boss:
            raise ValueError('Angel Island act 2 needs its end boss placement 746')
        self.c = c
        self.boss = boss
        self.ship, self.head = _first(rows_of(c, KIND['ship'])), _first(rows_of(c, KIND['head']))
        self.arms, self.nozzles = rows_of(c, KIND['arm']), rows_of(c, KIND['nozzle'])
        self.pool = rows_of(c, 'aiz-piece')
        # * the routine & its count are one reporter each, shared by every test (as the js shares them)
        self.routine, self.count = _v('r'), _v('c')
        # the pool piece the last spawn took
        self.slot = V.aiz_piece_slot
        self.emerge = self._emerge()
        self.hit_step = self._hit_step()
        # the native MoveSprite2 on the body (vx & vy native px a tick, y down)
        self.move_body = [put('x', get('x', boss) + get('vx', boss), boss), put('y', get('y', boss) - get('vy', boss), boss)]
        self.init_tick = self.is_routine(R['emerge']) & (self.count.eq(0) & _v('n').eq(1))

    def is_routine(self, routine):
        return self.routine.eq(routine)

    # the body's native place (its words) & facing (-1 x-flipped, render_flags bit 0)
    def bx(self):
        return floor(get('x', self.boss))

    def by(self):
        return floor(0 - get('y', self.boss))

    def bflip(self):
        return get('flip', self.boss)

    # the pool piece a spawn took, w/ the columns beside spawn_piece's: width its spawn's level frame (its age is the
    # frames since), top an angle / 4, parent its nozzle or angle, origin its offset or state
    def piece(self, spec):
        slot = self.slot
        return [
            *spawn_piece(self.c, state=spec.state, frame=spec.frame, x=spec.x, y=sub(0, spec.y), vx=spec.vx,
                         vy=sub(0, spec.vy), gravity=spec.gravity, flip=spec.flip, visible=0, lifetime=spec.lifetime,
                         hold=spec.hold),
            put('width', level_frame(), slot), put('top', spec.angle, slot), put('parent', spec.parent, slot),
            put('origin_x', spec.origin[0], slot), put('origin_y', spec.origin[1], slot),
        ]

    # loc_692A0: the emerge: sfx_WaterfallSplash, $38 bits 6 & 3 (hidden, arms out), no touch, the normal palette, the
    # facing from the angle (render bit 0 below 8) & the splash under it (ChildObjDat_69D2E, subtype 0)
    def _emerge(self):
        return [
            *_go(R['emerge']), broadcast('sfx_waterfall_splash'), _set('shown', 0), _set('arm_bit', 1), _set('cf', 0),
            _set('flash', 0), _set('hurt', 0), set_(NATIVE_PALETTE, 0),
            put('flip', _pick(_v('angle') < 8, -1, 1), self.boss),
            *self.piece(_Piece(P['end-splash'], x=self.bx(), y=self.by(), lifetime=64)),
        ]

    # sub_69BE2 in routines 4, 6 & 8: w/ no touch (a hit took it) & hits left, a flash of $20 ticks: line 2 alternates
    # word_69C78's normal & grey words (flash on even counts), status bit 6 (the head's hurt face) & the touch returns once
    # it ends on mapping frame 0
    def _hit_step(self):
        return when(_v('cf').eq(0) & (_v('flash') > -1), [
            when(_v('flash').eq(0), [_set('flash', FLASH), broadcast('sfx_boss_hit')]),
            _set('hurt', 1),
            when(flicker(self.c['view'], _v('flash')).eq(0) & ~V.opt_flash, [set_(NATIVE_PALETTE, 2)],
                 else_=[set_(NATIVE_PALETTE, 0)]),
            change(_s('flash'), -1),
            when(_v('flash').eq(0), [
                set_(NATIVE_PALETTE, 0), _set('hurt', 0), when(get('frame', self.boss).eq(0), [_set('cf', 1)]),
            ]),
        ])

    # loc_69A66: a Random_Number angle (& $C) other than the last, its word_69AC8 spot reached in exactly 128 ticks
    # (speeds 2 * the gap / 256, floored as the long's high word) & the facing by the x speed's sign
    def _pick_spot(self):
        boss = self.boss
        return [
            _set('k', _v('angle')),
            call('s3k_random_number'), _random_angle(),
            repeat(8, [when(_v('angle').eq(_v('k')), [call('s3k_random_number'), _random_angle()])]),
            *[when(_v('angle').eq(4 * k), [
                put('vx', floor(2 * ((ARENA['x'] + dx) - get('x', boss))) / 256, boss),
                put('vy', floor(2 * ((ARENA['y'] + dy) - (0 - get('y', boss)))) / 256, boss),
            ]) for k, (dx, dy) in enumerate(SPOTS)],
            when(~get('vx', boss).eq(0), [when(get('vx', boss) > 0, [put('flip', -1, boss)], else_=[put('flip', 1, boss)])]),
        ]

    # Obj_AIZEndBossInit (122 ticks on): 8 hits, render bit 0, the children & the emerge
    def _init(self):
        boss = self.boss
        return [
            V.obj_boss_hp.set(HITS), _set('angle', 0), _set('first', 1), _set('high', 1), put('frame', 0, boss),
            put('vx', 0, boss), put('vy', 0, boss),
            _set('arm_r', 2), _set('arm_c', 0),
            # a nozzle a death caught mid-aim starts at rest again
            *[[replace(_s('nz_r'), n, 2), replace(_s('nz_aim'), n, 0), replace(_s('nz_step'), n, 0)] for n in [1, 2]],
            *self.emerge, _set('n', 1),
        ]

    # loc_692E2 (routines 2 & $A): byte_69D98, hidden on its blank frames; its $F4 is loc_69302 (the rise: shown, high,
    # touch $16 & the rise splash $30 above) or loc_6942A (the move: low, frame 0, the first move's routine $C)
    def _flicker(self):
        return [
            _set('k', list_item(_s('flicker'), self.count)), _set('shown', add(0, _v('k').eq(0))),
            put('frame', _pick(_v('k').eq(0), 0, 0x2b), self.boss),
        ]

    def _rise(self):
        return [
            *_go(R['rise']), _set('shown', 1), _set('high', 1), _set('cf', 1), put('frame', 0, self.boss),
            *self.piece(_Piece(P['end-splash-rise'], x=self.bx(), y=self.by() - 0x30, lifetime=64)),
        ]

    def _move(self):
        return [*_go(R['move']), _set('high', 0), _set('first', 0), put('frame', 0, self.boss), *self._pick_spot()]

    # loc_69368: Swing_UpAndDown, MoveSprite2 & Obj_Wait: loc_6937E's attack bit (the first cycle's angle 4),
    # loc_693DC's burn (first cycle) & loc_693C0's routine 8 (bits 1 & 3 clear)
    def _swing(self):
        count = self.count
        return [
            swing_step(self.boss), *self.move_body,
            when(count.eq(T['attack']), [_set('arm_bit', 3), when(_v('first').eq(1), [_set('angle', 4)])]),
            when(count.eq(T['burn']) & _v('first').eq(1), [set_(FLAG['burn'], 1)]),
            when(count.eq(T['still']), [*_go(R['still']), _set('arm_bit', 0)]),
            self.hit_step,
        ]

    # loc_693F0: sub_69BE2 & 64 ticks, then loc_693FA's dive: sfx_WaterfallSplash, no touch, the normal palette & the
    # falling splash (subtype 2)
    def _dive(self):
        return [
            *_go(R['dive']), broadcast('sfx_waterfall_splash'), _set('cf', 0), _set('flash', 0), _set('hurt', 0),
            set_(NATIVE_PALETTE, 0),
            *self.piece(_Piece(P['end-splash'], x=self.bx(), y=self.by(), lifetime=64, parent=1)),
        ]

    # the defeat: Wait_FadeToLevelMusic (drawn, high), then loc_69482 (the drawbridge, the ship's rise & the debris; the
    # body draws no more) & later loc_694AA's capsule flag & Boss_flag; Obj_Song_Fade_ToLevelMusic's fade starts w/
    # loc_69482 & ends in Restore_LevelMusic
    def _dead(self):
        count = self.count
        return [
            when(count.eq(DEFEAT['lower']), [
                set_(FLAG['lower'], 1), _set('shown', 0), *MUSIC_FADE(),
                *[self.piece(_Piece(P['end-debris'], x=self.bx() + dx, y=self.by() + dy, frame=0x32 + k, vx=vx, vy=vy,
                                    gravity=GRAVITY, lifetime=400, hold=1)) for k, (dx, dy, vx, vy) in enumerate(DEBRIS)],
            ]),
            when(count.eq(DEFEAT['capsule']), [set_(FLAG['capsule'], 1), set_(BOSS_FLAG, 0), V.obj_boss_started.set(0)]),
            when(count.eq(DEFEAT['music']), [V.s3k_music_override.set(''), _set('r', R['gone'])]),
        ]

    # Obj_AIZEndBossWait: the camera's native left at $4880 locks (the game's bounds & music)
    def _lock(self):
        return [*_go(R['lock']), set_(FLAG['lock'], 1), set_(BOSS_FLAG, 1), _set('lk', level_frame()),
                V.aiz_boss_row.set(self.boss)]

    def _body(self):
        count, boss = self.count, self.boss
        return [
            _set('p', self.routine),
            when(self.is_routine(R['wait']), [when(~(V.camera_native_x - 0xa0 < ARENA['lock']), self._lock())], else_=[
                change(_s('c'), 1),
                when(_was(R['lock']), [when(count.eq(T['init']), self._init())]),
                when(_was(R['emerge']) | _was(R['dive']), [
                    when(count < len(FLICKER) + 1, self._flicker(),
                         else_=[when(_was(R['emerge']), self._rise(), else_=self._move())]),
                ]),
                # loc_6932C: byte_69DB3, then loc_6933A's swing (Swing_Setup1)
                when(_was(R['rise']), [
                    when(count < len(RISE) + 1, [put('frame', list_item(_s('rise'), count), boss), self.hit_step],
                         else_=[*_go(R['swing']), swing_setup(boss), self.hit_step]),
                ]),
                when(_was(R['swing']), self._swing()),
                when(_was(R['still']), [self.hit_step, when(count.eq(T['dive']), self._dive())]),
                # loc_69456 / loc_6946A: MoveSprite2 & Obj_Wait, then loc_69476 stops it & emerges again
                when(_was(R['move']), [*self.move_body,
                                       when(count.eq(T['move']), [put('vx', 0, boss), put('vy', 0, boss), *self.emerge])]),
                when(_was(R['dead']), self._dead()),
            ]),
        ]

    # the body's draw & its touch flag for homing
    def _body_draw(self):
        return when((self.routine > R['lock']) & _v('shown').eq(1),
                    [_place(self.boss, None, None, get('frame', self.boss), self.bflip(), _v('high'))])

    # Child1_MakeRoboShip & Obj_RobotnikHead2: Child_SyncDraw (drawn before the first sync on init), frame 8 & the
    # head's AniRaw_RobotnikHead, hurt face 2 while the body flashes & defeated face 3; after the lowering the ship
    # (frame 5) rises under MoveSprite w/ its head, then both go (Boss_flag clears)
    def _ship_tick(self):
        return when((self.routine > R['lock']) & _v('ship_r').eq(0), [_set('ship_y', self.by() + SHIP_DY)], else_=[
            when(_v('ship_r').eq(1), [
                change(_s('ship_y'), _v('ship_vy')), change(_s('ship_vy'), GRAVITY), change(_s('ship_c'), 1),
                # its last tick still draws the ship, whose head Child_Draw_Sprite2 already deletes
                when(_v('ship_c') > SHIP_GONE, [_set('ship_r', 2), V.aiz_blast_count.set(0)]),
            ]),
        ])

    def _head_frame(self):
        blink = (floor((level_frame() - (_v('lk') + (T['init'] + 1))) / 6) % 2).eq(0)
        return _pick(self.routine.eq(R['dead']), 3, _pick(_v('hurt').eq(1), 2, _pick(blink, 1, 0)))

    def _ship_draw(self):
        ship_shown = self.init_tick | (_v('shown').eq(1) | (_v('ship_r') > 0))
        return when((self.routine > R['lock']) & ((_v('ship_r') < 2) & ship_shown), [
            _place(self.ship, self.bx(), floor(_v('ship_y')), _pick(_v('ship_r').eq(1), 5, 8), self.bflip(), _v('high')),
            when(_v('ship_c') < SHIP_GONE, [
                _place(self.head, self.bx(), floor(_v('ship_y')) + HEAD_DY, _pick(self.init_tick, 0, self._head_frame()),
                       self.bflip(), _v('high')),
            ]),
        ])

    # loc_69622's arms: arm 0 (front, frame 1) waits for bit 3, then 5 ticks & byte_69DBE (shown through it); arm 1
    # (back, frame $2A) never reaches. on defeat sub_69CA4 holds both at frame 1 for 32 ticks, then Obj_FlickerMove
    # sends them off. their Child_SyncDraw runs before init, so the emerge hides them & their nozzles on their init tick
    def arm_x(self, k):
        return self.bx() + ARM_AT[k][0] * self.bflip()

    def arm_y(self, k):
        return self.by() + ARM_AT[k][1]

    def alive_cycle(self):
        return (self.routine > R['lock']) & ~self.is_routine(R['dead'])

    def _arm_tick(self):
        return [
            when(self.alive_cycle(), [
                change(_s('arm_c'), 1),
                when(_v('arm_r').eq(2) & (_v('arm_bit') > 0), [_set('arm_r', 4), _set('arm_c', 0)]),
                when(_v('arm_r').eq(4) & _v('arm_c').eq(5), [_set('arm_r', 6), _set('arm_c', 0)]),
                when(_v('arm_r').eq(6) & _v('arm_c').eq(len(REACH) + 2), [_set('arm_r', 8)]),
                when(_v('arm_r').eq(8) & _v('arm_bit').eq(0), [_set('arm_r', 2)]),
            ]),
        ]

    # arm 0 also shows through its reach; arm 1 only w/ the body (a constant false test)
    def arm_shown(self, k):
        reaching = _v('arm_r').eq(6) & (_v('arm_c') > 0) if k == 0 else eq(1, 0)
        return _v('shown').eq(1) | reaching

    def _arm_frame(self, k):
        if k != 0:
            return 0x2a
        reaching = _v('arm_r').eq(6) & ((_v('arm_c') > 0) & (_v('arm_c') < len(REACH) + 1))
        return _pick(reaching, list_item(_s('reach'), _v('arm_c')), 1)

    def _arm_draw(self, k):
        arm, count = self.arms[k], self.count
        arm_x_now, arm_y_now = floor(get('x', arm)), floor(0 - get('y', arm))
        fly = self.piece(_Piece(P['end-arm-back'] if k else P['end-arm'], x=floor(get('x', arm)), y=floor(0 - get('y', arm)),
                                frame=1, flip=get('flip', arm), vx=ARM_FLY[k][0] * get('flip', arm), vy=ARM_FLY[k][1],
                                gravity=GRAVITY, lifetime=400, hold=1))
        follow = _place(arm, self.arm_x(k), self.arm_y(k), self._arm_frame(k), self.bflip(), _v('high'))
        return when(self.alive_cycle(), [when(self.arm_shown(k), [follow])], else_=[
            when(self.is_routine(R['dead']) & (count < DEFEAT['arms'] + 1), [_place(arm, arm_x_now, arm_y_now, 1, get('flip', arm), 1)]),
            when(self.is_routine(R['dead']) & count.eq(DEFEAT['arms']), [put('active', 0, arm), *fly]),
        ])

    # loc_69738's nozzles on their arms: on the arm's attack bit (the body's, copied), nozzle
    # 1 after 80 ticks, two aims 4 ticks apart (byte_69B0E by angle), the flame (loc_69B5E) & 96 ticks, then two more aims
    # back to rest; Child_Draw_Sprite deletes them at the defeat
    def nozzle_x(self, k, n):
        return self.arm_x(k) + _nz('dx', n) * self.bflip()

    def nozzle_y(self, k, n):
        return self.arm_y(k) + _nz('dy', n)

    def _flame_spawn(self, k, n):
        return [when(_nz('angle', n).eq(4 * a), [
            *self.piece(_Piece(P['end-flame'], x=self.nozzle_x(k, n) + dx, y=self.nozzle_y(k, n) + dy, frame=0x2b,
                               flip=-1 if a < 2 else 1, lifetime=300, parent=n, origin=[dx, dy], angle=a)),
        ]) for a, (dx, dy) in enumerate(FLAME_AT)]

    def _nozzle_tick(self, k):
        n = k + 1
        aiming = [
            _nz_set('c', n, _nz('c', n) - 1),
            when(_nz('c', n) < 0, [
                _nz_set('c', n, 3), *_aim_step(n),
                when((_nz('step', n) % 2).eq(0), [
                    when(_nz('step', n).eq(2), [_nz_set('r', n, 6), _nz_set('c', n, 0x5f), *self._flame_spawn(k, n)],
                         else_=[_nz_set('r', n, 2), _nz_set('step', n, 0)]),
                ]),
            ]),
        ]
        burning = [when(_nz('r', n).eq(6), [
            _nz_set('c', n, _nz('c', n) - 1), when(_nz('c', n) < 0, [_nz_set('r', n, 4), _nz_set('c', n, -1)]),
        ])]
        start = [_nz_set('r', n, 4), _nz_set('aim', n, 1), _nz_set('step', n, 0), _nz_set('angle', n, _v('angle')),
                 _nz_set('c', n, 0x4f if k else 0)]
        return when(self.alive_cycle(), [
            when(_v('arm_bit').eq(0), [_nz_set('aim', n, 0)]),
            when(_nz('r', n).eq(2), [when(_v('arm_bit').eq(3) & _nz('aim', n).eq(0), start)], else_=[
                when(_nz('r', n).eq(4), aiming, else_=burning),
            ]),
        ])

    # a nozzle at rest or aimed; its first aim takes the step's offset only from the step's tick
    def _nozzle_draw(self, k):
        n = k + 1
        return when(self.alive_cycle(), [
            when(_nz('step', n).eq(0), [_nz_set('dx', n, NOZZLE_REST[0]), _nz_set('dy', n, NOZZLE_REST[1]),
                                        _nz_set('frame', n, NOZZLE_REST[2])]),
            when(self.arm_shown(k), [_place(self.nozzles[k], self.nozzle_x(k, n), self.nozzle_y(k, n), _nz('frame', n),
                                            self.bflip(), _v('high'))]),
        ])

    # the last hit's defeat: the clock stops, the ship's rise & the blasts start, & the body is shown high w/ no touch
    def _defeat(self):
        boss = self.boss
        return [
            *_go(R['dead']), set_(FLAG['defeat'], 1), _set('cf', 0), _set('shown', 1), _set('high', 1), _set('hurt', 0),
            _set('flash', -1), put('frame', 0, boss), set_(NATIVE_PALETTE, 0),
            V.obj_boss_defeated.set(1), V.score.change(1000), V.target_valid.set(0), put('is_target', 0, boss),
            _set('ship_r', 0), _set('ship_c', 0),
            *start_blasts(count=127, wait=0, x=self.bx(), y=0 - _v('ship_y'), range_=0x20), call('aiz_boss_blasts'),
        ]

    # the touch (after the player's): the shown body w/ its touch takes a hit from an attack (boss_hit, its last the
    # defeat) & hurts otherwise; homing reaches it while it can be hit
    def _contacts(self, defeat):
        boss = self.boss
        return [
            when(all_(_v('cf').eq(1), _v('shown').eq(1), V.deaths.eq(V.deaths_before)), [
                V.obj_i.set(boss), call('s3k_object_delta'),
                when(near(BODY_BOX[0] + 8, BODY_BOX[1] + 11) | V.hit_request.eq(boss), [
                    when(self.c['attacking'](), boss_hit(hit=[V.obj_boss_hp.change(-1), _set('cf', 0)], defeat=defeat),
                         else_=damage(get('x', boss))),
                    # a surviving hit's flash starts this tick, as sub_69BE2 follows Touch_Enemy in the source's frame
                    when(~self.is_routine(R['dead']), [_set('flash', FLASH), self.hit_step]),
                ]),
            ]),
            put('is_target', add(0, _v('cf').eq(1) & _v('shown').eq(1)), boss),
        ]

    def _tick(self):
        count = self.count
        body, ship_tick = self._body(), self._ship_tick()
        return procedure(_s('tick'), [
            body, ship_tick,
            # the ship's rise once lowered (loc_67DF0: frame 5, y_vel -$200 under MoveSprite's gravity from the next tick)
            when(self.is_routine(R['dead']) & count.eq(DEFEAT['lower']), [_set('ship_r', 1), _set('ship_c', 0), _set('ship_vy', -2)]),
            # the defeat's explosions follow the ship until it goes; the shared blast scalars are the fire breath
            # fight's & the capsule's at other times, so nothing else moves them
            when(all_(self.is_routine(R['dead']), _v('ship_r') < 2, V.aiz_blast_count > 0),
                 [V.aiz_blast_x.set(self.bx()), V.aiz_blast_y.set(0 - floor(_v('ship_y')))]),
            self._body_draw(), self._ship_draw(), *self._arm_tick(), *[self._nozzle_tick(k) for k in [0, 1]],
            *[self._arm_draw(k) for k in [0, 1]], *[self._nozzle_draw(k) for k in [0, 1]],
            _pieces(self.c, self.pool, self.routine, self.piece, self.nozzle_x, self.nozzle_y),
            _set('n', 0),
        ])

    def procedures(self):
        return [self._tick(), procedure(_s('contacts'), [when(self.routine > R['lock'], self._contacts(self._defeat()))])]


def _procedures(c):
    return _EndBossProcedures(c).procedures()


# the pool's end boss pieces by state (afterWindow, before pool motion): a flame follows its nozzle 40 frames & drops a
# fireball that rolls on byte_69E29 (ObjHitFloor_DoRoutine), lasts 160 ticks & trails every 4th frame; trails & splashes
# play in place (the dive's fall 8 px a tick), debris & flying arms flicker (Obj_FlickerMove, every other tick)
def _pieces(c, pool, r, piece, nozzle_x, nozzle_y):
    if not pool:
        return []

    def is_state(name):
        return get('state').eq(P[name])

    def age():
        return _v('d')

    piece_draw = [append('obj_slots', V.obj_i)]
    # the fireball a flame drops (loc_698D2) at its place + word_69BC2, w/ sfx_Projectile; obj_i comes back to the flame
    fireball = [
        _set('row', V.obj_i),
        *[when(get('top', _v('row')).eq(a), [
            *piece(_Piece(P['end-fireball'], x=floor(get('x', _v('row'))) + dx, y=floor(0 - get('y', _v('row'))) + dy,
                          frame=0xf, flip=-1 if a < 2 else 1, vx=FIREBALL_V[a][0], vy=FIREBALL_V[a][1], lifetime=400,
                          parent=a, hold=1)),
        ]) for a, (dx, dy) in enumerate(FIREBALL_AT)],
        broadcast('sfx_projectile'), V.obj_i.set(_v('row')),
    ]
    # a flame: Refresh_ChildPosition on its nozzle & byte_69DC9 / byte_69DF3 (blank on odd ages); the defeat deletes it
    flame_script = _pick(get('top').eq(0) | get('top').eq(3), 0, 1)
    flame_shown = [
        *[when(get('parent').eq(k + 1), [
            put('x', nozzle_x(k, k + 1) + get('origin_x')), put('y', 0 - (nozzle_y(k, k + 1) + get('origin_y'))),
        ]) for k in [0, 1]],
        put('frame', list_item(_s('flame_frames'), len(FLAME_FRAMES[0]) * flame_script + age())),
        when(~get('frame').eq(0x2b), piece_draw),
    ]
    flame = [
        when(r.eq(R['dead']), [put('active', 0)], else_=[
            when(age() > len(FLAME_FRAMES[0]), [put('active', 0), *fireball], else_=[when(age() > 0, flame_shown)]),
        ]),
    ]
    # a fireball: the floor while it has an x speed & hasn't rolled (origin_y), its loop (the roll's once rolled) from the
    # script's second frame, a trail every 4th frame at its moved place, & 160 ticks
    roll_onto_floor = [
        *floor_distance(floor(get('x')), floor(get('y')) - 0xc),
        when(V.s3k_sensor_found & ~(V.s3k_sensor_distance - 1 > 0),
             [put('y', get('y') - (V.s3k_sensor_distance - 1)), put('vy', 0), put('origin_y', 1)]),
    ]
    fireball_script = _pick(get('parent').eq(0) | get('parent').eq(3), 0, 1)
    trail = [
        _set('row', V.obj_i),
        *piece(_Piece(P['end-trail'], x=floor(get('x') + get('vx')), y=floor(0 - (get('y') + get('vy'))), frame=0x18,
                      lifetime=64)),
        V.obj_i.set(_v('row')),
    ]
    fireball_shown = [
        when(get('origin_y').eq(0) & ~get('vx').eq(0), roll_onto_floor),
        _set('k', floor((age() - 1) / 2) % 4 + 1),
        when(get('origin_y').eq(1), [put('frame', list_item(_s('roll_frames'), _v('k')))],
             else_=[put('frame', list_item(_s('fireball_frames'), 4 * fireball_script + _v('k')))]),
        when((level_frame() % 4).eq(0), trail),
        *piece_draw,
    ]
    rolling = [when(age() > 160, [put('active', 0)], else_=[when(age() > 0, fireball_shown)])]
    trail_tick = [when(age() > len(TRAIL), [put('active', 0)],
                       else_=[when(age() > 0, [put('frame', list_item(_s('trail'), age())), *piece_draw])])]
    # a splash (parent 1: the dive's, whose $F4 drops it at 8 px a tick from the next tick on byte_69E65)
    splash_end = _pick(get('parent').eq(0), len(SPLASH), len(SPLASH) * 2 + 1)
    falling = _pick(age() > len(SPLASH) + 1, list_item(_s('splash_fall'), age() - (len(SPLASH) + 1)), 0x6b)
    splash_frame = _pick(~(age() > len(SPLASH)), list_item(_s('splash'), age()), falling)
    splash = [
        when(age() > splash_end, [put('active', 0)], else_=[when(age() > 0, [
            when(age().eq(len(SPLASH) + 2), [put('vy', -8)]),
            _set('k', splash_frame),
            put('frame', _v('k') % 0x40), put('flip', _pick(_v('k') > 0x3f, -1, 1)),
            when(~get('frame').eq(0x2b), piece_draw),
        ])]),
    ]
    rise_splash = [when(age() > len(RISE_SPLASH), [put('active', 0)],
                        else_=[when(age() > 0, [put('frame', list_item(_s('rise_splash'), age())), *piece_draw])])]
    end_piece = [
        _set('d', level_frame() - get('width')),
        when(is_state('end-flame'), flame),
        when(is_state('end-fireball'), rolling),
        when(is_state('end-trail'), trail_tick),
        when(is_state('end-splash'), splash),
        when(is_state('end-splash-rise'), rise_splash),
        # Obj_FlickerMove: the debris draw on their spawn tick & then every other one; the arms from their second
        when(is_state('end-debris'), [when(flicker(c['view'], age()).eq(0), piece_draw)]),
        when(any_(is_state('end-arm'), is_state('end-arm-back')),
             [when((age() > 0) & flicker(c['view'], age()).eq(0), piece_draw)]),
    ]
    return when(V.aiz_piece_live > 0, [V.obj_i.set(pool[0]), repeat(len(pool), [
        when(get('active').eq(1) & ~(get('state') < P['end-flame']), end_piece), V.obj_i.change(1),
    ])])


# the end boss family (objects.py FAMILIES): placement 746's body (aiz-end-boss) & its tail rows, run once a tick in
# objects_motion's afterWindow (body, then children in source slot order) & its touch in afterContacts
# detail: zones/angel-island/docs/NOTES.md#act2_boss.family
family = {
    'kinds': {0x92: BODY},
    'retained': lambda row, rows=None: row['kind'] == BODY or row['kind'] in KIND.values(),
    'initRow': _init_row,
    'declarationsAfterSprings': _declarations_after_springs,
    'afterWindow': lambda c: for_act(c['acts'], 2, [call(_s('tick'))]) if c['has'](2) else [],
    'resetTail': lambda c: _reset(c) if c['has'](2) else [],
    'respawnTail': lambda c: for_act(c['acts'], 2, _respawn(c)) if c['has'](2) else [],
    'afterContactsP2': lambda c: for_act(c['acts'], 2, [call(_s('contacts'))]) if c['has'](2) else [],
    'afterContacts': lambda c: for_act(c['acts'], 2, [call(_s('contacts'))]) if c['has'](2) else [],
    'damageKinds': _damage_kinds,
    'proceduresAfterContacts': lambda c: _procedures(c) if c['has'](2) else [],
}
