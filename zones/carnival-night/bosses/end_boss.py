# zones/carnival-night/bosses/end_boss.py
# act 2's end boss (Obj_CNZEndBoss), its egg capsule & the outro cannon as an object family over its placement's rows

from engine.core.tables import read_frames, read_table
from engine.core.acts import for_act
from engine.core.animate import flicker, jitter, row, swing, swing_setup
from engine.core.blocks import L, V, add, broadcast, call, floor, list_, procedure, repeat, replace, scalar, when
from engine.objects.rows import abs_, all_, any_, damage, get, near, put
from engine.objects.terrain import FLOOR, object_tile_point
from engine.player.physics import boss_hit
from zones.carnival_night.objects.common import level_frame

# Obj_CNZEndBoss's id is ported here, so nothing is left unported (objects.py merges this into NOT_PORTED)
NOT_PORTED = {}
KIND = 'cnz-end-boss'
SHIP, CAPSULE = 'robotnik-ship', 'egg-capsule'
# the act's end, shared w/ end.py's game part (NOTES.md#cnz_end): 0 open, 1 the arena's lock & wait, 2 the body's start,
# 3 the fight, 4 beaten, 5 the capsule's out ($190 more room), 6 its results, 7 the walk right, 8 the cannon's out,
# 9 sonic in it (the lock & $BF wait), 10 the forced shot's wait, 11 launched (the fade), 12 the next zone
END = V.cnz_end
OPEN, LOCKED, START, FIGHT, BEATEN, CAPSULE_OUT, RESULTS, WALK, CANNON, CAUGHT, AIMING, LAUNCHED, DONE = range(13)
# word_6E476's arena x range & y (both bounds), & the outro's spots: the capsule, the cannon & its trigger x
ARENA_LEFT, ARENA_RIGHT, ARENA_Y = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ARENA', tuple, 3)
CAPSULE_AT, CANNON_AT, CANNON_TRIGGER = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'OUTRO_AT', tuple, 3)
# the flash twins' frame offset & the magnets' y-flipped frames' (intake_boss.py prepare_end_boss)
FLASH, FLIP_Y = 16, 32
# a flung part's state (Obj_FlickerMove), past every routine an orbiter takes
FLUNG = 99

# CNZEndBossMagnet_AngleX: an orbiter's x offset from the body over a quarter turn (MoveSprite_AngleXLookupOffset)
ANGLE_X = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ANGLE_X', list, 64)
# byte_6EC14: an orbiter's frame below each angle bound ($FF keeps the frame it has, the 1 below it)
ANGLE_FRAMES = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ANGLE_FRAMES', list, 5)
# dword_6EC7E: the gravity machine's pull a tick (px) by sonic's distance from the body in $40 px steps, capped at $1C0
PULL = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'PULL', list, 8)
# Obj_VelocityIndex entries 0-5 (native px a tick, y down): the flung parts' & the capsule pieces' speeds
VELOCITY = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'VELOCITY', list, 6)
# byte_86A74 & ChildObjDat_86B7A: the capsule's five pieces' frames & x offsets ($8 up), at Obj_VelocityIndex 1-5
PIECE_FRAMES, PIECE_DX = (
    read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'PIECE_FRAMES', list, 5),
    read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'PIECE_DX', list, 5),
)
# ChildObjDat_86B9A's first nine animals ($4 up): x offsets; word_86B0E their y speed by (subtype & 6), their delay
# subtype * 4 & the pair's first (rabbit) or second (flicky) by subtype & 2
ANIMAL_DX = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ANIMAL_DX', list, 9)
ANIMAL_VY = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ANIMAL_VY', list, 4)
ANIMALS = ['animal-rabbit', 'animal-blue-flicky']
# s3air: EDGE_COLUMN's two half-built chunks by the cannon swapped for the plain ones beside
# them once the results end, as a view wider than the rom's reaches them: (row, original, swapped)
EDGE_CHUNKS = read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'EDGE_CHUNKS', list, 2)
EDGE_COLUMN, ACT2_WIDTH = 151, 152


# the act 2 layout list's item for a chunk cell (engine/player/tiles.py: row * width + column, 1-based)
def edge_cell(r):
    return r * ACT2_WIDTH + EDGE_COLUMN + 1


# the swap (or w/ undo the original chunks back); the items stay numbers like the list's own, & world.py's band key
# takes cnz_layout_epoch
def edge_chunks(undo=False):
    return [
        *(replace('act2_layout', edge_cell(r), add(0, before if undo else after)) for r, before, after in EDGE_CHUNKS),
        V.cnz_end_edge.set(0 if undo else 1), V.cnz_layout_epoch.change(1),
    ]


# Animate_RawMultiDelay over a $FC-looping (frame, delay) script from a fresh anim (anim_frame 0, timer 0): the frame
# each call leaves, calls 1 up to the $FC call; the first pair is read only as the initial frame, the $FC call keeps
# its frame & resets anim_frame w/ the timer left at -1, so the calls after it repeat this list
def _multi_delay_loop(script):
    frames, af, timer, frame = [], 0, 0, script[0]
    while True:
        timer -= 1
        if timer < 0:
            af += 2
            if script[af] == 0xFC:
                frames.append(frame)
                return frames
            frame, timer = script[af], script[af + 1]
        frames.append(frame)


# the orbiters' byte_6EE0E & the ball's byte_6EE1D, each frame w/ its delay
ORBIT_SCRIPT = [*read_frames('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ORBIT_FRAMES', 14), 0xFC]
BALL_SCRIPT = [*read_frames('zones/carnival-night/assets/tables/bosses-end_boss.json', 'BALL_FRAMES', 14), 0xFC]
ORBIT_ANIM, BALL_ANIM = _multi_delay_loop(ORBIT_SCRIPT), _multi_delay_loop(BALL_SCRIPT)


def _angle_x(angle):
    quarter = angle >> 6
    if quarter == 0:
        return ANGLE_X[angle]
    if quarter == 1:
        return ANGLE_X[0x7F - angle]
    if quarter == 2:
        return -ANGLE_X[angle & 0x3F]
    return -ANGLE_X[0xFF - angle]


def _angle_frame(angle):
    return next(frame for bound, frame in ANGLE_FRAMES if angle < bound)


# ---- rows ----

# the rows the placement adds: rows draw in order, so the parts behind the body ($280 after it in slot order: the
# head, ship & flame, the orbiters at $280, the ball) precede it and the rest ($200 orbiters, $80 magnets, the debris,
# capsule, animals & cannon) follow; each is (role, kind, frame, width, top)
BEFORE = [
    ('head', SHIP, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'HEAD_PART', tuple, 3)),
    ('ship', SHIP, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'SHIP_PART', tuple, 3)),
    ('flame', SHIP, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'FLAME_PART', tuple, 3)),
    *[('orbiter-back', KIND, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ORBITER_PART', tuple, 3))] * 4,
    ('ball', KIND, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'BALL_PART', tuple, 3)),
]
AFTER = [
    *[('orbiter', KIND, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ORBITER_PART', tuple, 3))] * 4,
    *[('magnet', KIND, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'MAGNET_PART', tuple, 3))] * 6,
    *[('half', KIND, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'HALF_PART', tuple, 3))] * 2,
    *[('debris', KIND, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'DEBRIS_PART', tuple, 3))] * 2,
    # the animals wait at $280 behind the capsule ($200); its pieces fly at $180 in front
    *[('animal', None, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ANIMAL_PART', tuple, 3))] * 9,
    ('capsule', CAPSULE, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'CAPSULE_PART', tuple, 3)),
    ('button', CAPSULE, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'BUTTON_PART', tuple, 3)),
    *[('piece', CAPSULE, *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'PIECE_PART', tuple, 3))] * 5,
    ('cannon', 'cannon', *read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'CANNON_PART', tuple, 3)),
    ('cannon-light-b', 'cannon-light-b', 0, 8, 8),
    ('cannon-light-c', 'cannon-light-c', 0, 8, 8),
]


# a frozen part row: hidden & inactive until the body's motion places it; parent ties its window reach to the body's
def _part(body, spec, parent):
    role, kind, frame, width, top, k = spec
    x, y = body['x'], body['y']
    if role in ('capsule', 'button', 'piece'):
        # ChildObjDat_86B5C: the button sits $24 above the capsule's centre
        x, y = CAPSULE_AT[0], -CAPSULE_AT[1] + (0x24 if role == 'button' else 0)
    if role.startswith('cannon'):
        x, y = CANNON_AT[0], -CANNON_AT[1]
    return {
        **body, 'kind': kind or ANIMALS[k % 2], 'x': x, 'y': y, 'origin_x': x, 'origin_y': y, 'subtype': k, 'flip': 1,
        'flip_y': 1, 'enemy': 0, 'active': 0, 'visible': 0, 'frame': frame, 'width': width, 'top': top,
        'parent': parent, 'cnz_end': role,
    }


def _subtypes(spec):
    seen = {}
    for role, *rest in spec:
        k = seen.get(role, 0)
        seen[role] = k + 1
        yield (role, *rest, k)


# Obj_CNZEndBoss at its placement: the body (Touch_Sizes 6 & collision_property 8), hidden until the
# arena's wait runs out; the parts behind it go in first
def _init_row(row, o, act=None, *, rows=None, **_):
    if row['kind'] != KIND:
        return
    # * a parent must precede its child (the window's reach reads it), so these take their own reach at the body's x
    for spec in _subtypes(BEFORE):
        rows.append(_part(row, spec, 0))
    row.update({'enemy': 1, 'active': 0, 'visible': 0, 'width': 0x20, 'top': 0x14, 'cnz_end': 'body'})


def _child_rows(row, o, act, *, rows, **_):
    if row.get('cnz_end') != 'body':
        return
    body = len(rows)
    for spec in _subtypes(AFTER):
        # the cannon's lights ride the cannon (objects.py draws them w/ it in front of sonic)
        cannon = next((i + 1 for i in range(len(rows) - 1, -1, -1) if rows[i].get('cnz_end') == 'cannon'), body)
        rows.append(_part(row, spec, cannon if spec[0].startswith('cannon-light') else body))


# every row of the group stays put when the window leaves it: the motion moves them by number, and the outro cannon
# must outlive any window
def _retained(row, rows):
    return 'cnz_end' in row


# ---- the runtime ----

SCALARS = [
    # the act's end (END above), its timer, the arena's music & bound locks (loc_85CA4's $27 bits), whether the camera
    # started below & right of the arena's corner (Check_CameraInRange's bits 7 & 6), and the outro's bound ease
    'cnz_end', 'cnz_end_t', 'cnz_end_music', 'cnz_end_ylock', 'cnz_end_xlock', 'cnz_end_below', 'cnz_end_right',
    'cnz_end_ease',
    # the body: its routine & Obj_Wait, routine $A's step, its home y ($3A) & its $38 bits: 1 the ball drop, 2 the
    # gravity machine, 3 the dock, 4 broken up & 7 the magnets' release
    'cnz_end_rt', 'cnz_end_wait', 'cnz_end_step', 'cnz_end_home',
    'cnz_end_drop', 'cnz_end_gravity', 'cnz_end_dock', 'cnz_end_broken', 'cnz_end_release',
    # the defeat's explosion count, the capsule (0 none, 1 shut, 2 open, 3 the results), its wait & its own explosion
    # count (Obj_NormalExpControl's, apart from the ship's), the flash this tick, and the outro's $BF wait
    'cnz_end_boom', 'cnz_end_cap', 'cnz_end_cap_t', 'cnz_end_cap_boom', 'cnz_end_flash', 'cnz_end_aim',
    # the reset's row loop, and sonic's box: the native Camera_max_X_pos, its eased target & the ease's ticks
    'cnz_end_i', 'cnz_end_box_r', 'cnz_end_box_target', 'cnz_end_box_t',
    # column 151's chunks swapped (EDGE_CHUNKS) & the body's routine as its tick began
    'cnz_end_edge', 'cnz_end_now',
]
# the scalars the family's reset zeroes (cnz_end & the rest, beside the game part's)
RESET = [name for name in SCALARS if name not in ('cnz_end_home',)]


def _declarations():
    return [
        *map(scalar, SCALARS),
        list_('cnz_end_orbit_x', [_angle_x(a) for a in range(256)]),
        list_('cnz_end_orbit_frame', [_angle_frame(a) if a < 0xFF else 1 for a in range(256)]),
        list_('cnz_end_orbit_anim', ORBIT_ANIM), list_('cnz_end_ball_anim', BALL_ANIM),
        list_('cnz_end_pull', PULL),
    ]


# a right bound as this view's centre: left-anchored (the view's left edge on the native one), never shrinking & never
# past the act's right edge, eased there by engine/game.py's gradualBounds (Obj_IncLevEndXGradual); sonic's box eases
# to the native bound (end.py), which a wide view's act edge cannot cap
def right_target(half, native):
    return [
        V.cnz_end_box_target.set(native),
        V.obj_ax.set(native + half), when(V.obj_ax < V.s3k_cam_max_x, [V.obj_ax.set(V.s3k_cam_max_x)]),
        when(V.obj_ax > V.s3k_width_px - half, [V.obj_ax.set(V.s3k_width_px - half)]),
        V.s3k_inc_end_x.set(V.obj_ax),
    ]


def _show(rows, on=1):
    return [[put('active', on, n), put('visible', on, n)] for n in rows]


# the pool's boss explosion (effect state 5) at row n w/ a pseudo-random offset within +-32
def _explode(n, seed, effect=5, sound='sfx_boss_explosion'):
    return [
        V.obj_i.set(n), V.obj_effect_type.set(effect), call('s3k_spawn_effect'),
        when(V.obj_projectile_slot > 0, jitter(row(n), seed)), broadcast(sound),
    ]


# a row's y as the source's y_pos word (native, y down)
def _word(y):
    return floor(0 - y)


# MoveSprite2 / MoveSprite (gravity in 1/256 px) on row accessor r, y up
def _move(r, gravity=0):
    return [r.p('x', r.g('x') + r.g('vx')), r.p('y', r.g('y') + r.g('vy')),
            *([r.p('vy', r.g('vy') - gravity / 256)] if gravity else [])]


# ObjHitFloor / ObjCheckFloorDist at y radius r: obj_ay 1 once the pixel under row n's bottom (centre + r) is in the
# floor, and the row moved up by whole pixels until its bottom is free (its subpixel kept, as y_pos += d1); the capture's
# ball lands again the tick it is back at the height it bounced from, so the rest height counts as a landing
def _floor_snap(n, radius):
    def probe(below):
        return [V.s3k_probe_x.set(get('x', n)), V.s3k_probe_y.set(get('y', n) - radius - below),
                object_tile_point(FLOOR)]

    return [
        V.obj_ay.set(0), *probe(1),
        when(V.s3k_probe_solid, [
            V.obj_ay.set(1),
            repeat(24, [*probe(0), when(V.s3k_probe_solid, [put('y', get('y', n) + 1, n)])]),
        ]),
    ]


# the end boss family's blocks over its frozen rows; the capitals are row accessors (B the body, S the ship, H the
# head, F the flame, BALL, CAP the capsule, BTN its button, CN the cannon)
class _EndBoss:
    def __init__(self, c):
        rows = c['rows']
        self.c, self.half = c, c['view']['halfWidth']
        roles = {}
        for i, r in enumerate(rows):
            if 'cnz_end' in r:
                roles.setdefault(r['cnz_end'], []).append(i + 1)
        counts = {'body': 1, **{role: sum(1 for x in (*BEFORE, *AFTER) if x[0] == role) for role, *_ in (*BEFORE, *AFTER)}}
        if any(len(roles.get(role, [])) != n for role, n in counts.items()):
            raise ValueError('Carnival Night end boss rows are out of their frozen layout')
        one = {role: found[0] for role, found in roles.items()}
        self.roles, self.one = roles, one
        self.body = one['body']
        self.B, self.S, self.H, self.F = row(one['body']), row(one['ship']), row(one['head']), row(one['flame'])
        self.BALL, self.CAP, self.BTN, self.CN = row(one['ball']), row(one['capsule']), row(one['button']), row(one['cannon'])
        self.orbiters, self.backs, self.magnets = roles['orbiter'], roles['orbiter-back'], roles['magnet']
        self.cannon = [one['cannon'], one['cannon-light-b'], one['cannon-light-c']]
        # the rows Map_CNZEndBoss draws, which the palette flash recolours together
        self.boss_art = [one['body'], one['ball'], *self.orbiters, *self.backs, *self.magnets, *roles['half'],
                         *roles['debris']]
        self.flung = [*roles['half'], *roles['debris'], *self.orbiters, *roles['piece']]

    def build(self):
        return {'declarations': _declarations(), 'procedures': [
            self._reset_procedure(), self._respawn_procedure(), self._motion_procedure(), self._touch_procedure(),
            self._contacts_procedure(),
        ]}

    # ---- reset & respawn

    # every part hidden & still, the body back home & the flags clear; the capsule's pieces never stand
    def _reset_procedure(self):
        B, roles = self.B, self.roles
        every = sorted(n for found in roles.values() for n in found)
        if every != list(range(every[0], every[-1] + 1)):
            raise ValueError('Carnival Night end boss rows are not contiguous')
        n = V.cnz_end_i
        return procedure('cnz_end_reset', [
            when(V.cnz_end_edge, edge_chunks(undo=True)),
            [V[name].set(0) for name in RESET], V.cnz_cannon_force.set(0),
            n.set(every[0]), repeat(len(every), [
                *(put(name, 0, n) for name in ('active', 'visible', 'vx', 'vy', 'state', 'timer', 'cooldown', 'range',
                                               'origin_x')),
                put('x', get('home_x', n), n), put('y', get('home_y', n), n), put('frame', get('home_frame', n), n),
                put('flip', 1, n), n.change(1),
            ]),
            [put('is_solid', 0, k) for k in roles['piece']],
            put('is_target', 0, self.body), V.cnz_end_home.set(B.g('y')),
        ])

    # the source restarts the level on a death: a respawn after the lock gives the act's bounds back (end.py's
    # cnz_end_release_bounds), the level music back if the boss took it, line 2 back to Pal_CNZ, & the fight over
    def _respawn_procedure(self):
        return procedure('cnz_end_respawn', [
            when(END > OPEN, [
                call('cnz_end_release_bounds'), V.cnz_line2.set(0), when(END > CANNON, [V.s3k_ctrl_locked.set(0)]),
                when(V.obj_boss_started, [V.obj_boss_started.set(0), broadcast('music_start')]),
            ]),
            V.obj_boss_defeated.set(0), call('cnz_end_reset'),
        ])

    # ---- the body (loc_6E4C6's routines)

    # * a routine entered this tick starts next tick (the source's callbacks only set it): the tests read the routine
    # the tick began w/
    def _routine(self, n):
        return V.cnz_end_now.eq(n)

    def _go(self, n, wait=None):
        return [V.cnz_end_rt.set(n), *([] if wait is None else [V.cnz_end_wait.set(wait)])]

    def _waited(self):
        return [V.cnz_end_wait.change(-1)], V.cnz_end_wait < 0

    # loc_6E4F2 at the arena's call: collision_property 8, home y, x_vel -$100, the swing & the children; adaptation: the
    # body starts at its placement or just right of a wider view, whichever is further (MGZ's off-screen rule)
    def _start(self):
        B, half = self.B, self.half
        orbiters = [[put('range', k * 0x40, n), put('state', 2, n), put('frame', 1, n), put('origin_x', 0, n),
                     put('vx', 0, n), put('timer', 0, n)] for k, n in enumerate(self.orbiters)]
        start_x = floor(V.camera_x + half + 0x20)
        return [
            END.set(FIGHT), *self._go(2, 0x7F), V.obj_boss_hp.set(8), V.obj_boss_defeated.set(0),
            B.p('x', get('home_x', self.body)), when(B.g('x') < start_x, [B.p('x', start_x)]),
            B.p('y', get('home_y', self.body)), V.cnz_end_home.set(B.g('y')), B.p('vx', -1), *swing_setup(B),
            B.p('frame', 0), B.p('flip', 1), B.p('cooldown', 0), put('is_target', 1, self.body),
            _show([self.body, self.one['ship'], self.one['head'], self.one['ball']]),
            self.S.p('frame', 9), self.BALL.p('state', 2), self.BALL.p('frame', 4), self.BALL.p('origin_x', 0),
            orbiters,
        ]

    # routine 4: Find_SonicTails; at $10 px or more off he chases at $100 (flipped toward a sonic on the right)
    def _chase(self):
        B = self.B
        dx = B.g('x') - V.player_x
        return when(~(abs_(dx) + 0x10 < 0x20), [
            when(dx < 0, [B.p('vx', 1), B.p('flip', -1)], else_=[B.p('vx', -1), B.p('flip', 1)]),
        ])

    # routines 2-8: the first swing left, the chase, the drop (until the ball lands) & the move over the ball
    def _swinging(self):
        B, BALL = self.B, self.BALL
        tick, expired = self._waited()
        bob = [swing(B), *_move(B)]
        return [
            when(self._routine(2), [*bob, *tick, when(expired, [*self._go(4, 3 * 60)])]),
            when(self._routine(4), [self._chase(), *bob, *tick, when(expired, [
                *self._go(6), V.cnz_end_drop.set(1), B.p('vx', 0),
            ])]),
            when(self._routine(6), [*bob, when(~V.cnz_end_drop, [*self._go(8), B.p('vx', 0)])]),
            when(self._routine(8), [*bob, when(B.g('x').eq(BALL.g('x')), [
                *self._go(10, 0xBF), V.cnz_end_dock.set(1), V.cnz_end_step.set(0),
            ], else_=[when(B.g('x') < BALL.g('x'), [B.p('x', B.g('x') + 1), B.p('flip', -1)],
                           else_=[B.p('x', B.g('x') - 1), B.p('flip', 1)])])]),
        ]

    # routines $A-$E: docked, the gravity machine ($FF), the magnets' release ($FF), then down onto the ball & back up
    def _docked(self):
        B, BALL = self.B, self.BALL
        tick, expired = self._waited()
        body_magnets = self._magnets_out(
            self.magnets[4:], self.body,
            read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'BODY_MAGNET_OFFSETS', list, 2),
            [0, 1],
        )
        return [
            when(self._routine(10), [*tick, when(expired, [
                when(V.cnz_end_step.eq(0), [V.cnz_end_gravity.set(1), V.cnz_end_wait.set(0xFF), body_magnets]),
                when(V.cnz_end_step.eq(1), [V.cnz_end_gravity.set(0), V.cnz_end_release.set(1),
                                            V.cnz_end_wait.set(0xFF)]),
                when(V.cnz_end_step.eq(2), [*self._go(12), V.cnz_end_dock.set(0), V.cnz_end_release.set(0)]),
                V.cnz_end_step.change(1),
            ])]),
            # one continuous cue serves all six magnets while the docked body pulls
            when(V.cnz_end_gravity & (level_frame() % 16).eq(0), [broadcast('sfx_gravity_machine')]),
            # loc_6E680: 1 px a tick down until it would reach the ball's y - $14; loc_6E6AA: up to its home (the
            # source compares the y words, so the subpixels stay out of the tests)
            when(self._routine(12), [when(_word(B.g('y')) + 1 < _word(BALL.g('y')) - 0x14, [B.p('y', B.g('y') - 1)],
                                          else_=[*self._go(14), V.cnz_end_dock.set(1)])]),
            when(self._routine(14), [when(_word(B.g('y')) - 1 > _word(V.cnz_end_home), [B.p('y', B.g('y') + 1)], else_=[
                B.p('y', V.cnz_end_home), *swing_setup(B), *self._go(4, 3 * 60),
            ])]),
        ]

    # the beaten body: Wait_FadeToLevelMusic's $3F (no pull or flash, drawn), then loc_6E6C6 breaks it up (bit 4) &
    # Obj_Song_Fade_ToLevelMusic fades the music; $77 later loc_6E6E4 brings the music, the capsule & $190 more room
    def _defeated(self):
        tick, expired = self._waited()
        debris = self.roles['debris']
        broken = [
            V.cnz_end_broken.set(1), broadcast('boss_music_fade'), *self._go(18, 0x77), _show([self.body], 0),
            # ChildObjDat_6EE00: two halves at -+$14 (loc_6EBAC: frames $B, $C; Obj_VelocityIndex 0 & 1)
            [[*_show([n]), put('x', self.B.g('x') + (0x14 if k else -0x14), n), put('y', self.B.g('y'), n),
              put('vx', VELOCITY[k][0], n), put('vy', -VELOCITY[k][1], n), put('frame', 0xB + k, n), put('state', FLUNG, n)]
             for k, n in enumerate(debris)],
        ]
        return [
            when(self._routine(16), [*tick, when(expired, broken)]),
            when(self._routine(18), [*tick, when(expired, [
                *self._go(20), END.set(CAPSULE_OUT), V.obj_boss_started.set(0), broadcast('music_start'),
                *right_target(self.half, ARENA_LEFT + 0x190),
                V.cnz_end_cap.set(1), _show([self.one['capsule'], self.one['button']]),
                self.BTN.p('frame', 5), self.CAP.p('frame', 0),
            ])]),
        ]

    # ---- the ball (loc_6E82C): it hangs $14 under the body, drops on bit 1 & bounces to rest (handing itself back),
    # flashes while docked, and rides again once the body's descent docks it

    def _ball(self):
        B, BALL = self.B, self.BALL
        state, n = BALL.g('state'), self.one['ball']
        anim = [BALL.p('origin_x', BALL.g('origin_x') + 1),
                BALL.p('frame', L.cnz_end_ball_anim[(BALL.g('origin_x') - 1) % len(BALL_ANIM) + 1])]
        thump = [
            broadcast('sfx_floor_thump'),
            when(~(0 - BALL.g('vy') * 256 < 0x80), [BALL.p('vy', floor(0 - BALL.g('vy') * 128) / 256)], else_=[
                BALL.p('state', 6), BALL.p('vx', 0), BALL.p('vy', 0), V.cnz_end_drop.set(0),
            ]),
        ]
        return when(BALL.g('active') > 0, [
            when(state.eq(2), [
                BALL.p('x', B.g('x')), BALL.p('y', B.g('y') - 0x14),
                when(V.cnz_end_drop, [BALL.p('state', 4), BALL.p('vy', 0),
                                      when(BALL.g('x') < V.player_x, [BALL.p('vx', 1)], else_=[BALL.p('vx', -1)])]),
            ]),
            # MoveSprite, then ObjHitFloor while falling: each landing thumps, & bounces at -(y_vel asr 1) from $80 up
            when(state.eq(4), [*_move(BALL, 0x38), when(~(BALL.g('vy') > 0), [
                *_floor_snap(n, 0x10), when(V.obj_ay, thump),
            ])]),
            when(state.eq(6) & V.cnz_end_dock, [BALL.p('state', 8)]),
            when(state.eq(8), [when(V.cnz_end_dock, anim, else_=[
                BALL.p('state', 10), BALL.p('frame', 4), BALL.p('origin_x', 0),
            ])]),
            # loc_6E920 takes the body's bit 3 (the descent's dock) for itself & rides again
            when(state.eq(10) & V.cnz_end_dock, [V.cnz_end_dock.set(0), BALL.p('state', 2)]),
        ])

    # ---- the orbiters (loc_6E95A): four arms 64 angle steps apart, spun up on the dock, a magnet each on bit 2, slowed
    # after it & turned back to their start angle

    def _orbiter(self, k, n, back):
        O, B = row(n), self.B
        state, angle, speed = O.g('state'), O.g('range'), O.g('vx')
        spin = [O.p('range', (angle + speed) % 256)]
        anim = [O.p('origin_x', O.g('origin_x') + 1),
                O.p('frame', L.cnz_end_orbit_anim[(O.g('origin_x') - 1) % len(ORBIT_ANIM) + 1])]
        waited = [O.p('timer', O.g('timer') - 1), O.g('timer') < 0]
        magnet = self._magnets_out(
            [self.magnets[k]], n,
            read_table('zones/carnival-night/assets/tables/bosses-end_boss.json', 'ORBITER_MAGNET_OFFSETS', list, 1),
            [k],
        )
        routines = [
            when(state.eq(2) & V.cnz_end_dock, [O.p('state', 4), O.p('vx', 1), O.p('timer', 0x40)]),
            when(state.eq(4), [when(V.cnz_end_gravity, [O.p('state', 6), magnet], else_=[
                *spin, *anim, waited[0], when(waited[1], [O.p('vx', speed + 1), O.p('timer', 0x40)]),
            ])]),
            when(state.eq(6), [when(V.cnz_end_gravity, [*spin, *anim], else_=[O.p('state', 8), O.p('timer', 0x40)])]),
            when(state.eq(8), [*spin, *anim, waited[0], when(waited[1], [when(speed.eq(1), [O.p('state', 10)], else_=[
                O.p('vx', speed - 1), O.p('timer', 0x40),
            ])])]),
            when(state.eq(10), [*anim, O.p('range', (angle + 1) % 256), when(O.g('range').eq(k * 0x40), [O.p('state', 12)])]),
            when(state.eq(12), [when(~V.cnz_end_dock, [O.p('state', 2), O.p('frame', 1), O.p('origin_x', 0)], else_=anim)]),
        ]
        # MoveSprite_AngleXLookupOffset at (0, +8), mirrored w/ the body; $200 in front for angle + $40 under $80, else
        # $280 behind the body (the back row draws then); the angle's frame unless the anim shows frame 3
        dx = L.cnz_end_orbit_x[O.g('range') + 1]
        front = ((O.g('range') + 0x40) % 256) < 0x80
        place = [
            O.p('x', B.g('x') + dx * B.g('flip')), O.p('y', B.g('y') - 8),
            when(~O.g('frame').eq(3), [O.p('frame', L.cnz_end_orbit_frame[O.g('range') + 1])]),
            put('x', O.g('x'), back), put('y', O.g('y'), back), put('frame', O.g('frame'), back),
            put('active', 1, back), put('visible', add(0, ~front), back), O.p('active', 1), O.p('visible', add(0, front)),
        ]
        return when((state > 0) & (state < FLUNG), [*routines, *place])

    # magnets out at their parents (orbiter or body) + offsets: subtype bit 1's start a tick later (loc_6EB0C)
    def _magnets_out(self, rows, parent, offsets, subtypes):
        return [[
            put('active', 1, n), put('visible', 0, n), put('parent', parent, n), put('origin_x', dx, n),
            put('origin_y', dy, n), put('state', 1 + (s % 2), n), put('timer', 0, n), put('frame', 6, n),
            put('flip', 1, n), put('range', 0, n),
        ] for n, (dx, dy), s in zip(rows, offsets, subtypes)]

    # loc_6EB16: sfx_GravityMachine every 16th frame (Play_SFX_Continuous), at the parent + offset (Refresh_ChildPosition,
    # unmirrored), Animate_Raw byte_6EE2C (blank every other frame, w/ loc_6EB34's flip step); gone on the parent's
    # release bit (the body's 7, an orbiter's slowing) or once it is flung (status bit 7)
    def _magnet(self, n):
        M = row(n)
        parent, state = M.g('parent'), M.g('state')
        gone = any_(parent.eq(self.body) & (V.cnz_end_release | (END > FIGHT)),
                    ~parent.eq(self.body) & ((get('state', parent) > 6) | V.cnz_end_broken))
        step = M.g('timer') % 4
        return when(state > 0, [
            when(gone, [M.p('state', 0), M.p('active', 0), M.p('visible', 0)], else_=[
                when(state.eq(2), [M.p('state', 1)], else_=[
                    M.p('x', get('x', parent) + M.g('origin_x')), M.p('y', get('y', parent) - M.g('origin_y')),
                    M.p('timer', M.g('timer') + 1),
                    # every other call is blank; the flips (bits 0 & 1 of loc_6EB34's count) step on each 4th
                    M.p('range', floor((M.g('timer')) / 4) % 4),
                    M.p('frame', 6 + (step.eq(3) * 1) + FLIP_Y * (floor(M.g('range') / 2) % 2)),
                    M.p('flip', 1 - 2 * (M.g('range') % 2)), M.p('visible', add(0, (step % 2).eq(1))),
                ]),
            ]),
        ])

    # Obj_FlickerMove: MoveSprite ($38), drawn every other frame, gone once off the view
    def _flicker(self, n):
        R = row(n)
        off = any_(R.g('y') < V.camera_y - 250, abs_(R.g('x') - V.camera_x) > self.half + 0x80)
        return when(R.g('state').eq(FLUNG) & (R.g('active') > 0), [
            *_move(R, 0x38), R.p('visible', flicker(self.c['view'], level_frame())),
            when(off, [R.p('active', 0), R.p('visible', 0)]),
        ])

    # loc_6E6C6's bit 4: the ball breaks in two (loc_6E936: frame $A, both at Obj_VelocityIndex 8's entries 2 & 3, the
    # second x-flipped & so negated: both fly left, a quirk kept) & the orbiters fly off (sub_6ED4C: frame 1, entries 0-3)
    def _break_up(self):
        BALL, halves = self.BALL, self.roles['half']
        return [
            BALL.p('state', 0), *_show([self.one['ball']], 0),
            [[*_show([n]), put('x', BALL.g('x') + (8 if k else -8), n), put('y', BALL.g('y'), n),
              put('vx', -2, n), put('vy', 2, n), put('flip', -1 if k else 1, n), put('frame', 0xA, n), put('state', FLUNG, n)]
             for k, n in enumerate(halves)],
            [[put('state', FLUNG, n), put('frame', 1, n), put('vx', VELOCITY[k][0], n), put('vy', -VELOCITY[k][1], n),
              *_show([back], 0)] for k, (n, back) in enumerate(zip(self.orbiters, self.backs))],
        ]

    # ---- robotnik (Obj_RobotnikShip4 at (0,-8), its head at (0,-$1C)): frame 9; beaten, he waits for bit 4, takes
    # frame $A, rises 1 a tick to the camera's top + $40, then flies right at $300 for $100+1 ticks w/ the flame behind;
    # Obj_CreateBossExplosion (subtype 4) follows him w/ an explosion every 3 ticks until he is gone
    def _robotnik(self):
        B, S, H, F = self.B, self.S, self.H, self.F
        ship, head, flame = self.one['ship'], self.one['head'], self.one['flame']
        state = S.g('state')
        head_frame = [H.p('frame', floor(level_frame() / 6) % 2), when(B.g('cooldown') > 0, [H.p('frame', 2)]),
                      when(V.obj_boss_defeated, [H.p('frame', 3)])]
        return when(S.g('active') > 0, [
            when(state.eq(0), [S.p('x', B.g('x')), S.p('y', B.g('y') + 8), S.p('flip', B.g('flip'))]),
            when(state.eq(1) & V.cnz_end_broken, [S.p('state', 2), S.p('frame', 0xA)]),
            when(state.eq(2), [when(S.g('y') < V.camera_native_y + 0x30, [S.p('y', S.g('y') + 1)], else_=[
                S.p('state', 3), S.p('flip', -1), S.p('timer', 0x100), *_show([flame]),
            ])]),
            when(state.eq(3), [S.p('x', S.g('x') + 3), S.p('timer', S.g('timer') - 1), when(S.g('timer') < 0, [
                S.p('state', 4), *_show([ship, head, flame], 0),
            ])]),
            H.p('x', S.g('x')), H.p('y', S.g('y') + 0x1C), H.p('flip', S.g('flip')), *head_frame,
            F.p('x', S.g('x') - 0x1E), F.p('y', S.g('y')), F.p('flip', -1), F.p('frame', 6),
            when(state.eq(3), [F.p('visible', add(0, flicker(self.c['view'], level_frame()).eq(0)))]),
            when(V.obj_boss_defeated & (state < 4), [
                V.cnz_end_boom.change(1), when((V.cnz_end_boom % 3).eq(0), _explode(ship, V.cnz_end_boom)),
            ]),
        ])

    # ---- the capsule (Obj_EggCapsule on the ground, loc_8657A on): solid w/ its solid button on top;
    # opened, it shows frame 1, flings its five pieces & nine animals, sets off seven explosions (sfx_Break) every 3
    # ticks and $40+1 ticks on starts the results once sonic stands
    def _capsule_open(self):
        CAP, pieces, animals = self.CAP, self.roles['piece'], self.roles['animal']
        fling = [[
            *_show([n]), put('x', CAP.g('x') + PIECE_DX[k], n), put('y', CAP.g('y') + 8, n),
            put('vx', VELOCITY[k + 1][0], n), put('vy', -VELOCITY[k + 1][1], n), put('frame', PIECE_FRAMES[k], n), put('state', FLUNG, n),
        ] for k, n in enumerate(pieces)]
        # sub_86A7A: frame 2 at +4 up, $200 away from the capsule's x, word_86B0E's y speed, a delay of subtype * 4
        free = [[
            *_show([n]), put('x', CAP.g('x') + dx, n), put('y', CAP.g('y') + 4, n), put('frame', 2, n),
            put('vx', 2 if dx >= 0 else -2, n), put('vy', -ANIMAL_VY[k % 4] / 256, n), put('origin_y', -ANIMAL_VY[k % 4] / 256, n),
            put('state', 1, n), put('timer', 2 * k * 4, n), put('flip', 1 if dx >= 0 else -1, n),
        ] for k, (n, dx) in enumerate(zip(animals, ANIMAL_DX))]
        return [
            V.cnz_end_cap.set(2), V.cnz_end_cap_t.set(0x40), CAP.p('frame', 1), fling, free,
            # Obj_NormalExpControl's first explosion comes w/ the opening, the other six every 3 ticks
            *_explode(self.one['capsule'], 7, effect=4, sound='sfx_break'), V.cnz_end_cap_boom.set(1),
        ]

    # loc_86854: MoveSprite_LightGravity ($20), a landing (y radius 8) bounces at its first speed toward sonic (the
    # results flag is up, so Find_SonicTails turns it), the frame 0/1 by bit 3 of the frame count; gone off the view
    def _animal(self, n):
        R = row(n)
        off = any_(R.g('y') < V.camera_y - 250, abs_(R.g('x') - V.camera_x) > self.half + 0x80)
        return [
            when(R.g('state').eq(1), [R.p('timer', R.g('timer') - 1), when(R.g('timer') < 0, [R.p('state', 2)])]),
            when(R.g('state').eq(2), [
                *_move(R, 0x20),
                when(~(R.g('vy') > 0), [*_floor_snap(n, 8), when(V.obj_ay, [
                    R.p('vy', R.g('origin_y')),
                    when(R.g('x') < V.player_x, [R.p('vx', 2), R.p('flip', 1)], else_=[R.p('vx', -2), R.p('flip', -1)]),
                ])]),
                R.p('frame', 1 - floor(level_frame() / 8) % 2),
                when(off, [R.p('state', 0), R.p('active', 0), R.p('visible', 0)]),
            ]),
        ]

    def _capsule(self):
        CAP = self.CAP
        results = all_(V.s3k_dead.eq(0), V.grounded)
        return [
            when(V.cnz_end_cap.eq(2), [
                when((V.cnz_end_cap_boom < 19) & (V.cnz_end_cap_boom % 3).eq(0),
                     _explode(self.one['capsule'], V.cnz_end_cap_boom + 7, effect=4, sound='sfx_break')),
                V.cnz_end_cap_boom.change(1), V.cnz_end_cap_t.change(-1),
                when((V.cnz_end_cap_t < 0) & results, [V.cnz_end_cap.set(3), END.set(RESULTS), call('s3k_act_clear')]),
            ]),
            CAP.p('dx', 0), CAP.p('dy', 0),
            [self._animal(n) for n in self.roles['animal']],
        ]

    # ---- the outro (loc_6E778 on): sonic at x $4A30 brings the cannon (a retained row); once he is in it
    # (end.py's contacts see its state 1) the $BF wait runs, then the shot is forced at the barrel's next angle $12
    def _outro(self):
        CN = self.CN
        cannon = [*_show(self.cannon), CN.p('state', 0), CN.p('range', 0), CN.p('frame', 4)]
        return [
            # the forced press reaches the cannon a tick after it is made (kinds/carriers.py cannon_ride)
            when(V.cnz_cannon_force.eq(1), [V.cnz_cannon_force.set(2)]),
            when(END.eq(WALK) & ~(V.player_x < CANNON_TRIGGER), [END.set(CANNON), *cannon]),
            when(END.eq(CAUGHT), [V.cnz_end_aim.change(-1), when(V.cnz_end_aim < 0, [END.set(AIMING)])]),
            when(END.eq(AIMING) & CN.g('range').eq(0x12), [
                V.cnz_cannon_force.set(1), V.s3k_ctrl_locked.set(1), END.set(LAUNCHED),
            ]),
        ]

    def _motion_procedure(self):
        flung = [self._flicker(n) for n in self.flung]
        return procedure('cnz_end_motion', [
            # the body's routines run from the tick after its start (loc_6E4F2 only sets them up)
            V.cnz_end_now.set(V.cnz_end_rt),
            when(END.eq(FIGHT), [*self._swinging(), *self._docked()]),
            when(END.eq(START), self._start()),
            *self._defeated(),
            when(V.cnz_end_broken & (self.BALL.g('active') > 0), self._break_up()),
            self._ball(),
            [self._orbiter(k, n, back) for k, (n, back) in enumerate(zip(self.orbiters, self.backs))],
            [self._magnet(n) for n in self.magnets],
            self._robotnik(), flung,
            when(V.cnz_end_cap > 1, self._capsule()),
            # the button's press (cnz_end_cap -1) opens the capsule on the tick after it, as loc_865D0 sees bit 1, and
            # its routine 4 counts from the tick after that
            when(V.cnz_end_cap.eq(-1), self._capsule_open()),
            self._outro(),
        ])

    # ---- contacts: the body's hits (Touch_Enemy's boss branch, $20 ticks of invulnerability & flash), the parts'
    # hurt boxes (the ball $8B, the orbiters $9E & the magnets $AB, which a lightning shield passes), the button, the
    # cannon's catch, the pull & the flash

    def _hits(self):
        B, BALL, body = self.B, self.BALL, self.body
        defeat = [
            V.obj_boss_defeated.set(1), V.score.change(1000), V.target_valid.set(0), put('is_target', 0, body),
            END.set(BEATEN), *self._go(16, 0x3F), self.S.p('state', 1), V.cnz_end_boom.set(0),
            *_explode(self.one['ship'], 0),
        ]
        struck = all_(B.g('cooldown').eq(0), near(0x10 + 8, 0x10 + 16) | V.hit_request.eq(body))
        # Touch_Process takes one touch a frame, in slot order: the first part sonic overlaps is the frame's touch,
        # & a magnet a lightning shield passes still takes it (Touch_ChkHurt's shield_reaction test)
        touches = [
            (self.one['ball'], (BALL.g('active') > 0) & near(8 + 8, 8 + 16), damage(BALL.g('x'))),
            *[(n, (get('state', n) > 0) & near(4 + 8, 8 + 16), damage(get('x', n))) for n in self.orbiters],
            *[(n, get('state', n).eq(1) & near(4 + 8, 0x40 + 16), [when(~V.obj_shield.eq(6), damage(get('x', n)))])
              for n in self.magnets],
        ]
        parts = []
        for n, touched, hurt in reversed(touches):
            parts = [V.obj_i.set(n), call('s3k_object_delta'), when(touched, hurt, else_=parts or None)]
        return when(END.eq(FIGHT), [
            V.obj_i.set(body), call('s3k_object_delta'),
            when(struck, [
                when(self.c['attacking'](), boss_hit(
                    hit=[B.p('cooldown', 32), V.obj_boss_hp.change(-1)], defeat=defeat,
                ), else_=damage(B.g('x'))),
            ], else_=parts),
        ])

    # sub_6EC50 while bit 2: sonic's x moves toward the body's by dword_6EC7E[min(|dx| & $FFC0, $1C0) >> 6]
    def _pull(self):
        dx = self.B.g('x') - V.player_x
        step = L.cnz_end_pull[floor(abs_(dx) / 64) + 1]
        return when((END.eq(FIGHT) & V.cnz_end_gravity) & V.s3k_dead.eq(0), [
            when(abs_(dx) > 0x1C0 - 1, [V.obj_ax.set(0.5)], else_=[V.obj_ax.set(step)]),
            when(dx < 0, [V.player_x.change(0 - V.obj_ax)], else_=[V.player_x.change(V.obj_ax)]),
        ])

    # sub_6EC9E: the even ticks of the $20 count show word_6ED12's greys on line 2 (the -flash frames here & cnz_line2 3
    # for the terrain), unless the reduce-flashing option is on
    def _flash(self):
        flashing = all_(END.eq(FIGHT), self.B.g('cooldown') > 0, flicker(self.c['view'], self.B.g('cooldown')).eq(0),
                        ~V.opt_flash)
        return [
            V.cnz_end_flash.set(add(0, flashing)),
            when(END.eq(FIGHT) | END.eq(BEATEN), [
                [put('frame', get('frame', n) - FLASH * (floor(get('frame', n) / FLASH) % 2) + FLASH * V.cnz_end_flash, n)
                 for n in self.boss_art],
                V.cnz_line2.set(2 + V.cnz_end_flash),
            ]),
        ]

    # the body & parts' touch alone: tails' pass runs it too, w/o the button, cannon & pull that are sonic's
    def _touch_procedure(self):
        return procedure('cnz_end_touch_body', [self._hits(), *self._flash()], label='touch the end boss',
                         comment='Sonic runs this after his other contacts. A computer-controlled Tails runs it in his own pass.')

    def _contacts_procedure(self):
        BTN, CN = self.BTN, self.CN
        caught = all_(END.eq(CANNON), V.cnz_cannon.eq(self.one['cannon']), V.cnz_cannon_phase.eq(1))
        return procedure('cnz_end_contacts', [
            call('cnz_end_touch_body'),
            # loc_8672A: a standing sonic presses the button (frame $C); the capsule opens on the next tick
            when(V.cnz_end_cap.eq(1) & V.obj_standing.eq(self.one['button']), [
                BTN.p('frame', 0xC), V.cnz_end_cap.set(-1),
            ]),
            # loc_6E7B6: sonic in the cannon (its state 1): Ctrl_1_locked, Camera_target_max_Y_pos $200 (end.py), $BF
            when(caught, [END.set(CAUGHT), V.cnz_end_aim.set(0xBF), V.s3k_ctrl_locked.set(1)]),
            self._pull(),
            CN.p('dx', 0),
        ])


# the family's built blocks, once per compose: both hooks read the build over the same row list
def _built(c):
    cached = _CACHE.get('built')
    if cached is None or cached[0] is not c['rows']:
        _CACHE['built'] = (c['rows'], _EndBoss(c).build() if c['has'](2) else None)
    return _CACHE['built'][1]


_CACHE = {}


def _act2(c, blocks):
    return for_act(c['acts'], 2, blocks) if c['has'](2) else []


# the object family (engine/objects/runtime.py join_families); objects.py FAMILIES joins it last
end_boss = {
    'kinds': {167: KIND},
    'solidKinds': [CAPSULE],
    'initRow': _init_row,
    'childRows': _child_rows,
    'retained': _retained,
    'declarationsAfterSprings': lambda c: (_built(c) or {}).get('declarations', []),
    'proceduresAfterContacts': lambda c: (_built(c) or {}).get('procedures', []),
    'resetTail': lambda c: _act2(c, [call('cnz_end_reset')]),
    'respawnTail': lambda c: _act2(c, [call('cnz_end_respawn')]),
    # the parts move once a tick by row number, before the standing carry reads the capsule's (zero) deltas
    'afterWindow': lambda c: _act2(c, [call('cnz_end_motion')]),
    'afterContactsP2': lambda c: _act2(c, [call('cnz_end_touch_body')]),
    'afterContacts': lambda c: _act2(c, [call('cnz_end_contacts')]),
}
