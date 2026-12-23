# zones/angel-island/events/act2_ship.py
# angel island's bombership family: the propellers, bombs & their explosions, the small boss & the background trees

from engine.core.tables import read_table
import math
from typing import TypedDict

from engine.core.acts import for_act
from engine.core.blocks import V, append, broadcast, call, change, floor, item, list_, procedure, repeat, replace, scalar, set_, when
from engine.objects.rows import all_, get, near, put
from zones.angel_island.objects.common import PIECE_STATE, floor_distance, level_frame, rows_of, spawn_piece

# the ship camera's scalar names, stepped before each tick's objects
class ShipCamera(TypedDict):
    # 1 from the ship's first run to the small boss's release
    on: str
    # the ticks since the ship's start, which reads 0
    t: str
    # Obj_AIZBattleshipMain's _unkEE98, px w/ fraction
    x: str
    # its _unkEE9C
    y: str
    # the small boss writes it at x >= $240
    release: str


# * the game declares & resets these
SHIP: ShipCamera = {'on': 'aiz_ship', 't': 'aiz_ship_t', 'x': 'aiz_ship_x', 'y': 'aiz_ship_y',
                    'release': 'aiz_ship_release'}

# the row kinds, each drawing one Story page library kind (intake_objects.py story_objects)
KIND = {'propeller': 'aiz-ship-propeller', 'bomb': 'aiz-ship-bomb', 'boss': 'aiz-ship-boss', 'tree': 'aiz-ship-tree'}
LIBRARY = {KIND['propeller']: 'ship-propeller', KIND['bomb']: 'ship-bomb-explosion', KIND['boss']: 'ship-small-boss',
           KIND['tree']: 'ship-background-tree'}
# Obj_AIZ2MakeTree's AIZMakeTreeScript thresholds (S3 Screen Events.asm; the x words are overwritten by the tree's own)
TREE_DELAYS = read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'TREE_DELAYS', list, 17)
# AIZBattleship_BombScript (S3 Screen Events.asm): each bomb's ship x & the wait after it, the first after $1A4 + 1
BOMBS = read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'BOMBS', list, 21)
FIRST_BOMB = 0x1a4
# the bomb rows: at most three hang or fall at once (spawns 33 ticks apart, each down 63 or 64 ticks later)
BOMB_ROWS = 3
# Obj_BattleshipPropeller's two ship x words ($2E) & their ship y ($30)
PROPELLERS, PROPELLER_Y = read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'PROPELLERS', list, 2), 0xa71
# the tick the ship becomes Obj_AIZ2BossSmall (EE98's word under $3CDC) & spawns Obj_AIZ2MakeTree; the propellers see
# Events_routine_fg $C from the next
SMALL_BOSS_T = 1574
# Obj_AIZShipBomb: $30 from $A60 by 2 to $A80, 6 ticks' delay, then y_vel + $2000 a tick (16.16), y_radius $10
BOMB_Y0, BOMB_Y1, BOMB_DELAY, BOMB_GRAVITY, BOMB_RADIUS = 0xa60, 0xa80, 6, 0x2000 / 65536, 0x10
# AIZBombExplodeDat: each piece's (dx, dy, anim, delay) from the landed bomb (native y down)
EXPLODE = read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'EXPLODE', list, 8)
# Ani_AIZ2BombExplode under Animate_SpriteIrregularDelay: each (frame, delay) shows delay + 1 ticks, the first from the
# piece's first animated tick, and $FC deletes it undrawn; the frame by age (1-based) for anims 0 & 1
ANIMS = [[frame for frame, delay in pairs for _ in range(delay + 1)]
         for pairs in read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'ANIMS_PAIRS', list, 2)]
S_EXPLOSION = PIECE_STATE['ship-explosion']
# Touch_Sizes $B: the $8B explosion's box
EXPLOSION_BOX = read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'EXPLOSION_BOX', list, 2)
# Obj_AIZ2BossSmall in VDP coordinates: its x_vel (16.16) slows until it has turned back, then speeds up again; it
# moves once Camera_X_pos reaches its trigger and lets the screen go past the right edge
SMALL = read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'SMALL', dict, 6)
# Obj_AIZ2MakeTree waits for its Camera_X_pos; Obj_AIZ2BGTree keeps one VDP y, starts at the right edge & is deleted
# at the end camera
TREE = read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'TREE', dict, 5)
# adaptation (the trees on the centre transform w/ their spawns brought forward): the trees run from
# this tick on, each at the place its script spawn would give it, so the wider view's right edge (VDP x $260) sees each
# one come in rather than appear at the source's edge, and each leaves the view's left edge before it goes
TREE_FROM = 1560


# the family's own scalars & lists: their ids, reads & writes
def _s(name):
    return 'aiz_sh_' + name


def _v(name):
    return V[_s(name)]


def _set(name, value):
    return set_(_s(name), value)


SCALARS = ['last', 't', 'shake', 'delay', 'next', 'row', 'fg1', 'base', 'latched', 'spawned', 'boss_x', 'boss_vx',
           'boss_phase', 'boss_state']

# the native draw policy: the rows draw their Story page kinds; the explosions are aiz-piece states (Obj_AIZBombExplosion
# sets no priority word, so 0, & make_art_tile(ArtTile_AIZ2Bombership,0,0) is low); the rows carry their own words
POOL = 'aiz-piece:'
draw = {
    'drawAlias': LIBRARY,
    'stateKinds': {'aiz-piece': {S_EXPLOSION: 'ship-bomb-explosion'}},
    'priority': {
        POOL + str(PIECE_STATE[state]): word
        for state, word in read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'POOL_PRIORITY', dict, 1).items()
    },
    'high': {
        POOL + str(PIECE_STATE[state]): bit
        for state, bit in read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'POOL_HIGH', dict, 1).items()
    },
}
owns = []


def exclude(*_):
    return None


player_poses = {'names': []}


# act 2's tail rows (objects.py TAIL_LAYOUT), w/ their source priority words & art_tile bits: the propellers & bombs
# (Obj_BattleshipPropeller, Obj_AIZShipBomb), the small boss & the trees (Obj_AIZ2BGTree sets none), all low; the
# small boss & the trees are screen rows (render_flags bit 2 clear), in view coordinates
def _template(kind, priority, screen=False):
    return {'kind': kind, 'x': 0, 'y': 0, 'origin_x': 0, 'origin_y': 0, 'flip': 1, 'flip_y': 1, 'active': 0, 'visible': 0,
            'frame': 0, 'width': 0x20, 'top': 0x20, 'priority': priority, 'high': 0, 'source': -7,
            **({'screen': 1} if screen else {})}


SHIP_ROWS = [
    _template(KIND[name], priority, screen)
    for name, priority, screen in read_table('zones/angel-island/assets/tables/events-act2_ship.json', 'SHIP_ROWS', tuple, 4)
    for _ in range({'propeller': len(PROPELLERS), 'bomb': BOMB_ROWS, 'boss': 1, 'tree': len(TREE_DELAYS)}[name])
]


# the boss row joins the draw; a build w/o the row (never real: act 2's tail always holds it) appends js's undefined,
# a literal input w/o a value
def _append_slot(row):
    appended = append('obj_slots', row)
    if row is None:
        del appended['inputs'][0]['value']['value']
    return appended


def _declarations_after_springs(c):
    if not c['has'](2):
        return []
    return [
        *[scalar(_s(name)) for name in SCALARS],
        list_(_s('bomb_x'), [x for _, x in BOMBS]), list_(_s('bomb_wait'), [wait for wait, _ in BOMBS]),
        list_(_s('tree_delay'), TREE_DELAYS), list_(_s('tree_at'), [0 for _ in TREE_DELAYS]),
        list_(_s('anim0'), ANIMS[0]), list_(_s('anim1'), ANIMS[1]),
    ]


# a new run (objects_reset) or act 2's respawn (respawnTail: a death reloads the level, so the ship replays from its
# first tick) leaves every ship row gone & the scripts idle
def _reset(c):
    rows = [row for kind in KIND.values() for row in rows_of(c, kind)]
    return [_set('last', -1), _set('t', 0), _set('latched', 0), _set('spawned', 0), _set('boss_state', 0),
            *[[put('active', 0, row), put('visible', 0, row)] for row in rows]]


def _tick(c):
    view = c['view']
    sx = view['halfWidth'] * 2 / 320
    propellers, bombs, trees = rows_of(c, KIND['propeller']), rows_of(c, KIND['bomb']), rows_of(c, KIND['tree'])
    boss = (rows_of(c, KIND['boss']) or [None])[0]
    t, row = _v('t'), _v('row')
    # the native screen's left & top (Camera_X_pos_copy, Camera_Y_pos_copy) from the native camera's centre, y down
    left, top = V.camera_native_x - 0xa0, 0 - V.camera_native_y - 0x70

    # Translate_Camera2ObjPosition: a ship-space x or y word to the world's x & y-up
    def ship_x(x):
        return x - floor(V[SHIP['x']]) + left

    # the ship-space y (native, unshaken) & a row's drawn y-up: Translate_Camera2ObjPosition's shake terms keep the ship's
    # rows on the screen through a shake, so they take the offset the game's shake tick will draw this tick with
    # (ShakeScreen_Setup's next ScreenShakeArray entry), as the band they hang from never shakes
    def ship_native(y):
        return y - V[SHIP['y']] + top

    def shaken(native):
        return 0 - (native + _v('shake'))

    # a row first shown this tick joins the draw, as the source's draws in its spawn frame (the engine admitted the tail
    # rows before this pass)
    def show(r):
        return [put('visible', 1, r), append('obj_slots', r)]

    def shown(r):
        return [when(get('visible', r).eq(0), show(r))]

    def hide(r):
        return [put('active', 0, r), put('visible', 0, r)]

    # Obj_BattleshipPropeller: Ani_AIZShipPropeller from its first run while Events_routine_fg is short of $C
    propeller_tick = [when(~(t < 1) & ~(t > SMALL_BOSS_T), [
        put('active', 1, r), put('x', ship_x(PROPELLERS[k]), r), put('y', shaken(ship_native(PROPELLER_Y)), r),
        put('frame', floor((t - 1) / 3) % 4, r), shown(r),
    ], else_=[when(get('active', r) > 0, hide(r))]) for k, r in enumerate(propellers)]

    # Obj_AIZBattleshipMain's sound & script: sfx_LargeShip on every 16th level frame, & the bomb script's countdown,
    # whose borrow reads the next (wait, x) & allocates the bomb after the ship, so the bomb's first step runs this tick
    free = [_set('row', 0)]
    for r in reversed(bombs):
        free = [when(get('active', r).eq(0), [_set('row', r)], else_=free)]
    bomb_spawn = [
        change(_s('delay'), -1),
        when((_v('delay') < 0) & ~(_v('next') > len(BOMBS)), [
            _set('delay', item(_s('bomb_wait'), _v('next'))), *free,
            when(row > 0, [
                put('active', 1, row), put('visible', 0, row), put('state', 1, row), put('frame', 0, row),
                put('origin_x', item(_s('bomb_x'), _v('next')), row), put('origin_y', BOMB_Y0, row),
                put('timer', BOMB_DELAY, row), put('vy', 0, row),
            ]),
            change(_s('next'), 1),
        ]),
    ]
    ship_main = when(~(t < 1) & (t < SMALL_BOSS_T), [
        when(((level_frame() - 1) % 16).eq(0), [broadcast('sfx_large_ship')]),
        bomb_spawn,
    ])

    # Obj_AIZShipBomb: ReadyDrop ($30 + 2 to $A80, routine Delay from the next tick), Delay (6 ticks, then the drop &
    # sfx_MissileThrow) under Translate_Camera2ObjPosition; Drop moves its own y (range, native, 16.16) by y_vel & gains
    # $2000, w/ x from Translate_Camera2ObjX, draws, then ObjCheckFloorDist at y + $10: d1 <= -8 lands it
    def landed():
        return V.s3k_sensor_found & ~(V.s3k_sensor_distance - 1 > -8)

    def explosion(r, dx, dy, anim, delay):
        return [
            *spawn_piece(c, state=S_EXPLOSION, visible=0, x=get('x', r) + dx, y=get('y', r) - dy, lifetime=64),
            put('parent', anim, V.aiz_piece_slot), put('origin_x', delay, V.aiz_piece_slot), put('subtype', 0, V.aiz_piece_slot),
        ]

    def bomb_tick(r):
        dropping = [
            put('range', get('range', r) + get('vy', r), r), put('vy', get('vy', r) + BOMB_GRAVITY, r),
            put('x', ship_x(get('origin_x', r)), r), put('y', shaken(floor(get('range', r))), r), shown(r),
            *floor_distance(get('x', r), get('y', r) - BOMB_RADIUS),
            when(landed(), [
                V.s3k_shake_timed.set(0x10), broadcast('sfx_missile_explode'),
                *[explosion(r, *entry) for entry in EXPLODE],
                put('active', 0, r),
            ]),
        ]
        hanging = [
            when(get('state', r).eq(1), [
                put('origin_y', get('origin_y', r) + 2, r), when(~(get('origin_y', r) < BOMB_Y1), [put('state', 2, r)]),
            ], else_=[
                put('timer', get('timer', r) - 1, r), when(get('timer', r).eq(0), [put('state', 3, r), broadcast('sfx_missile_throw')]),
            ]),
            put('x', ship_x(get('origin_x', r)), r), put('range', ship_native(get('origin_y', r)), r),
            put('y', shaken(get('range', r)), r), shown(r),
        ]
        return when(get('active', r) > 0, [when(get('state', r).eq(3), dropping, else_=hanging)])

    # Obj_AIZBombExplosion: unseen while its $2E counts below 0 (delay + 1 ticks w/ its spawn tick), then the anim's
    # frames by age; the explosions spawned above this tick run this tick too, as the source's allocated after the bomb
    pool = rows_of(c, 'aiz-piece')

    def animate(anim):
        return [when(get('subtype') > len(ANIMS[anim]), [put('active', 0)],
                     else_=[put('frame', item(_s('anim' + str(anim)), get('subtype')))])]

    explosion_tick = [V.obj_i.set(pool[0]), repeat(len(pool), [
        when(all_(get('active').eq(1), get('state').eq(S_EXPLOSION)), [
            when(get('visible').eq(0), [put('origin_x', get('origin_x') - 1), when(get('origin_x') < 0, show(V.obj_i))]),
            when(get('visible').eq(1), [
                put('subtype', get('subtype') + 1),
                when(get('parent').eq(0), animate(0), else_=animate(1)),
            ]),
        ]),
        V.obj_i.change(1),
    ])] if pool else []

    # Obj_AIZ2BossSmall from the tick after the ship turns: it waits unseen for Camera_X_pos $4670, then each
    # tick lets the screen go at x >= $240 (aiz_ship_release) or moves (x_vel 16.16), draws & sounds sfx_RobotnikSiren on
    # every 16th level frame. its x scales to the view width while y keeps the unscaled native screen centre (matching
    # the background trees and ship band)
    small_boss = [
        when(_v('boss_state').eq(0) & t.eq(SMALL_BOSS_T + 1), [
            _set('boss_state', 1), _set('boss_x', SMALL['x']), _set('boss_vx', SMALL['vx']), _set('boss_phase', 0),
        ]),
        when(_v('boss_state').eq(1) & ~(left < SMALL['camera']), [_set('boss_state', 2)]),
        when(_v('boss_state').eq(2), [
            when(~(floor(_v('boss_x')) < SMALL['release']), [_set('boss_state', 3), set_(SHIP['release'], 1), *hide(boss)], else_=[
                change(_s('boss_x'), _v('boss_vx')),
                when(_v('boss_phase').eq(0), [
                    change(_s('boss_vx'), -SMALL['accel']), when(~(_v('boss_vx') > -1), [_set('boss_phase', 1)]),
                ], else_=[change(_s('boss_vx'), SMALL['accel'])]),
                put('active', 1, boss), put('x', floor((floor(_v('boss_x')) - (0x80 + 0xa0)) * sx), boss),
                put('y', -(SMALL['y'] - 0x80 - 0x70), boss),
                when(get('visible', boss).eq(0), [put('visible', 1, boss)]), _append_slot(boss),
                when(((level_frame() - 1) % 16).eq(0), [broadcast('sfx_robotnik_siren')]),
            ]),
        ]),
    ]

    # Obj_AIZ2MakeTree & Obj_AIZ2BGTree on the unwrapped camera (Events_fg_1): the maker latches its base at
    # Camera_X_pos $44D0 & spawns tree k, one a tick, once Events_fg_1 - base reaches its delay; VDP x is $1C0 -
    # (d - d >> 2), d its Events_fg_1 since spawn. before the latch & spawn both sit where the 4 px steps will land
    def tree_tick(k, r):
        spawn_x = _v('base') + 4 * math.ceil(TREE_DELAYS[k] / 4)
        return [
            when(_v('spawned') > k, [put('origin_x', item(_s('tree_at'), k + 1), r)], else_=[put('origin_x', spawn_x, r)]),
            put('origin_y', _v('fg1') - get('origin_x', r), r),
            put('x', (TREE['x'] - 0x80 - 0xa0) - (get('origin_y', r) - floor(get('origin_y', r) / 4)), r),
            put('y', -(TREE['y'] - 0x80 - 0x70), r),
            when(all_(get('x', r) + TREE['width'] > -view['halfWidth'], get('x', r) < view['halfWidth']), [
                put('active', 1, r), put('visible', 1, r), append('obj_slots', r),
            ], else_=[when(get('active', r) > 0, hide(r))]),
        ]

    trees_tick = [
        _set('fg1', left + V.s3k_loop_total),
        when(_v('latched').eq(0), [
            when(~(t < SMALL_BOSS_T) & ~(left < TREE['camera']), [_set('latched', 1), _set('base', _v('fg1'))], else_=[
                _set('base', _v('fg1') + 4 * floor((TREE['camera'] - left + 3) / 4)),
            ]),
        ]),
        when(_v('latched').eq(1) & (_v('spawned') < len(TREE_DELAYS)), [
            when(~(_v('fg1') - _v('base') < item(_s('tree_delay'), _v('spawned') + 1)), [
                change(_s('spawned'), 1), replace(_s('tree_at'), _v('spawned'), _v('fg1')),
            ]),
        ]),
        *[tree_tick(k, r) for k, r in enumerate(trees)],
    ]

    # the first tick seen starts Obj_AIZBattleship's script ($1A4 & the first entry; its first run is the next tick)
    first_tick = when(_v('last').eq(-1), [
        _set('next', 1), _set('boss_state', 0), _set('latched', 0), _set('spawned', 0),
        when(V[SHIP['t']] < 1, [_set('delay', FIRST_BOMB)], else_=[_set('delay', FIRST_BOMB + 1 - V[SHIP['t']])]),
    ])
    return [
        when(V[SHIP['on']].eq(0), [when(~_v('last').eq(-1), [_set('last', -1), *[hide(r) for r in [*propellers, *bombs, boss]]])], else_=[
            when(~V[SHIP['t']].eq(_v('last')), [
                first_tick,
                _set('last', V[SHIP['t']]), _set('t', V[SHIP['t']]),
                _set('shake', 0), when(V.opt_shake & (V.s3k_shake_timed > 0), [_set('shake', item('s3k_shake_array', V.s3k_shake_timed))]),
                ship_main, *propeller_tick, *[bomb_tick(r) for r in bombs],
            ]),
        ]),
        explosion_tick,
        when(V[SHIP['on']].eq(1), small_boss),
        # the trees run past the release, until the boss's lock
        when(~(t < TREE_FROM) & (left < TREE['gone']), trees_tick, else_=[when(_v('spawned') > 0, [hide(r) for r in trees])]),
    ]


# Obj_AIZBombExplosion's $8B while its frame is below anim + 4
def _damage_kinds(c):
    return [all_(c['is']('aiz-piece'), get('state').eq(S_EXPLOSION), get('visible').eq(1), get('frame') < get('parent') + 4,
                 near(EXPLOSION_BOX[0] + 8, EXPLOSION_BOX[1] + 11))]


# the bombership family (objects.py FAMILIES): Obj_AIZBattleship's children & successors on the ship's clock
# (aiz_ship_t), once a tick in afterWindow before pool motion
# detail: zones/angel-island/docs/NOTES.md#act2_ship.family
family = {
    'retained': lambda row, rows=None: row['kind'] in KIND.values(),
    'declarationsAfterSprings': _declarations_after_springs,
    'afterWindow': lambda c: for_act(c['acts'], 2, [call(_s('tick'))]) if c['has'](2) else [],
    'resetTail': lambda c: _reset(c) if c['has'](2) else [],
    'respawnTail': lambda c: for_act(c['acts'], 2, _reset(c)) if c['has'](2) else [],
    'damageKinds': _damage_kinds,
    'proceduresAfterContacts': lambda c: [procedure(_s('tick'), _tick(c))] if c['has'](2) else [],
}
