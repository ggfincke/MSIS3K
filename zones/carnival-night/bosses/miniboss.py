# zones/carnival-night/bosses/miniboss.py
# act 1's miniboss (Obj_CNZMiniboss, its top, coil & sparks): its object family & its arena game part

from engine.core.tables import read_frames, read_table
from engine.core.acts import for_act
from engine.core.animate import animate_faster, animate_multi_delay, cx, cy, flicker
from engine.core.blocks import L, V, add, broadcast, call, floor, list_, procedure, when
from engine.objects.end_sign import song_fade
from engine.game import bound_left, bound_right, level_bound
from engine.core.js_compat import js_truthy
from engine.objects.rows import abs_, all_, any_, damage, get, put
from engine.objects.terrain import FLOOR, SIDE, object_tile_point
from engine.player.physics import boss_rebound
from zones.carnival_night.objects.common import source_y

# every placed id has its kind now (objects.py merges this into NOT_PORTED)
NOT_PORTED = {}

BODY, TOP, LIGHT = 'cnz-miniboss', 'cnz-miniboss-top', 'cnz-miniboss-light'
# the top draws the body's art (objects.py drawAlias); the sparks, bounce effect & debris are body-kind rows
DRAW_ALIAS = {TOP: BODY}
# Obj_CNZMiniboss's lock: Camera_X_pos at its left sets the min/max x, top & bottom
LOCK_X, LOCK_RIGHT, LOCK_TOP, LOCK_BOTTOM = read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'LOCK_BOX', tuple, 4)
# the drawn view eases 2 px a tick to the arena's centre ($32C0) & holds it; the native camera keeps the box
ARENA_CENTRE = 0x32C0
# Obj_Wait's 2*60 before Obj_CNZMinibossGo (mus_Miniboss, the scroll controller, the fight)
FADE_TICKS = 2 * 60
# the modes: Obj_CNZMiniboss's wait, Obj_Wait, Obj_CNZMinibossStart, Wait_FadeToLevelMusic, Obj_Wait, then idle
WAIT, LOCKED, FIGHT, DEFEATED, ENDED, DONE = range(6)
# CNZMiniboss_Index's routines (cnz_boss_routine holds the source byte)
INIT, LOWER, SWING, PATROL, OPENING, OPEN, CLOSING, DROP = range(0, 16, 2)
# Obj_CNZMinibossInit: $45 = 4 hits; y_vel $80 for $11F + 1 ticks, then Swing_UpAndDown $90 + 1, then the patrol at
# x_vel $100 for $9F + 1 & reversing every $13F + 1
HITS, DESCENT_VY, DESCENT_WAIT, SWING_WAIT = 4, 0x80 / 256, 0x11F, 0x90
PATROL_VX, PATROL_FIRST, PATROL_WAIT = 0x100 / 256, 0x9F, 0x13F
# SetUp_CNZMinibossSwing: Swing_UpAndDown's maximum $60 & acceleration 8 (8.8)
SWING_MAX, SWING_ACCEL = 0x60 / 256, 8 / 256
# CNZMiniboss_CheckPlayerHit's $3A: the body & coil take no touch for $10 ticks after one (+1: the port's contacts
# follow its motion in the tick, the source's touch list the next frame's player)
GUARD = 0x10 + 1
# CNZMiniboss_MoveDown's $43: 1 px a tick for $1F + 1 ticks
DROP_WAIT = 0x1F
# CNZMiniboss_CheckTopHit's $20 flash & BossDefeated's $3F wait, then Wait_FadeToLevelMusic's (2*60)-1
FLASH, DEFEAT_WAIT, END_WAIT = 0x20, 0x3F, 2 * 60 - 1
# Obj_CNZMinibossTop: x/y_vel $200 from the launch, (0, $2C) under the body until then
TOP_SPEED, TOP_DY = 0x200 / 256, 0x2C
# the top's bounds: the arena's box, x_radius $10 & y_radius 8 (the wall & floor probes)
ARENA_LEFT, ARENA_RIGHT, ARENA_CEILING, ARENA_FLOOR, ARENA_LINE = \
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'TOP_ARENA', tuple, 5)
TOP_X_RADIUS, TOP_Y_RADIUS = 0x10, 8
# CNZMiniboss_BaseRange, CoilRange & CoilOpenRange: (x, width, y, height) from the body
BASE_RANGE, COIL_RANGE, COIL_OPEN_RANGE = (
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'BASE_RANGE', tuple, 4),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'COIL_RANGE', tuple, 4),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'COIL_OPEN_RANGE', tuple, 4),
)
# Touch_Sizes for the body ($C), closed coil ($1A), open coil ($29), top ($2A) & sparks ($12) as half (w, h); the coil
# sits at (0, $1C) from the body
BODY_BOX, COIL_BOX, COIL_OPEN_BOX, TOP_BOX, SPARK_BOX, COIL_DY = (
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'BODY_BOX', tuple, 2),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'COIL_BOX', tuple, 2),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'COIL_OPEN_BOX', tuple, 2),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'TOP_BOX', tuple, 2),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'SPARK_BOX', tuple, 2),
    0x1C,
)
# SolidObjectFull's ($13, $C): width $13 - sonic's $B
TOP_SOLID = (0x13 - 0xB, 0xC)
# Child1_CNZCoilOpenSparks & Child1_CNZMinibossTimedSparks offsets; the right timed spark waits 2 ticks, both live $7F + 1
OPEN_SPARKS, TIMED_SPARKS, TIMED_WAIT, TIMED_LIFE = (
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'OPEN_SPARKS', list, 3),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'TIMED_SPARKS', list, 2),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'TIMED_WAIT', list, 2),
    0x7F,
)
# Obj_CNZMinibossBounceEffect's x by the side it shows on, 4 px over the top
BOUNCE_X = read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'BOUNCE_X', tuple, 2)
# Obj_VelocityIndex's first nine (x_vel, y_vel) pairs, which Set_IndexedVelocity gives the debris by subtype / 2;
# Obj_FlickerMove's MoveSprite gravity $38
DEBRIS_VELOCITY = read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'DEBRIS_VELOCITY', list, 9)
GRAVITY = 0x38 / 256
# CreateBossExp06 (a hole & the top's end) & CreateBossExp00 (the defeat): explosions & their offset range
HOLE_BLAST, DEFEAT_BLAST = (
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'HOLE_BLAST', tuple, 2),
    read_table('zones/carnival-night/assets/tables/bosses-miniboss.json', 'DEFEAT_BLAST', tuple, 2),
)
BLASTS = ['cnz_blast_hole', 'cnz_blast_top', 'cnz_blast_body']
# the palette scripts' colour $A as the light overlay's state: the last of the catalog's three light states is the base
LIGHT_OFF = 2


# pair flat [colour state, frames, ...] passive operands read via read_frames
def _pal_entries(flat):
    return [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]


# PalSPtr_CNZMinibossNormal, Sparks & Open as palscripthdr blocks: passive repeat counts & (colour state, frames)
# operands load via read_frames; block transitions, 'run' (Palette_rotation_custom) & 'rept' stay in Python
NORMAL, SPARKS = 0, 4
_PAL_REPEATS = read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_REPEAT_COUNTS', 8)
SCRIPTS = [
    (_PAL_REPEATS[0], _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_NORMAL_0', 6)), 1),
    (_PAL_REPEATS[1], _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_NORMAL_1', 6)), 2),
    (_PAL_REPEATS[2], _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_NORMAL_2', 6)), 3),
    (_PAL_REPEATS[3], _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_NORMAL_3', 6)), 'run'),
    (_PAL_REPEATS[4], _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_SPARKS_0', 6)), 5),
    (_PAL_REPEATS[5], _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_SPARKS_1', 6)), 6),
    (_PAL_REPEATS[6], _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_SPARKS_2', 6)), 7),
    (_PAL_REPEATS[7], _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_SPARKS_3', 2)), 2),
    (0, _pal_entries(read_frames('zones/carnival-night/assets/tables/bosses-miniboss.json', 'PAL_OPEN_0', 18)), 'rept'),
]
OPEN_SCRIPT = 8


def run_palette_script(first, ticks):
    """Run_PalRotationScript from a fresh Palette_rotation_data entry on block `first`, one call a tick.

    Returns each tick's colour state & whether Palette_rotation_custom (CNZMiniboss_MakeTimedSparks) ran; the custom
    routine swaps in PalSPtr_CNZMinibossSparks & copies no colour that tick.
    """
    block, data, delay, count, colour = first, 0, 0, 0, LIGHT_OFF
    states, custom = [], []
    for _ in range(ticks):
        ran = False
        delay -= 1
        if delay < 0:
            limit, entries, end = SCRIPTS[block]
            if data == len(entries):
                count += 1
                data = 0
                if limit and limit <= count and end == 'run':
                    block, delay, count, ran = SPARKS, 0, 0, True
                elif limit and limit <= count:
                    assert end != 'rept', 'palscriptrept never leaves a block w/ a count'
                    block, count = end, 0
            if not ran:
                colour, frames = SCRIPTS[block][1][data]
                delay, data = frames - 1, data + 1
        states.append(colour)
        custom.append(int(ran))
    return states, custom


# the normal script from Obj_CNZMinibossCloseGo's tick: a lead-in, then the sparks' period, which loops
def _normal_sequence():
    states, custom = run_palette_script(NORMAL, 2000)
    first = custom.index(1)
    period = custom.index(1, first + 1) - first
    assert states[first:first + period] == states[first + period:first + 2 * period]
    return states[:first + period], custom[:first + period], first


# Animate_RawMultiDelay over a looping ($FC) script from a fresh object: one period of frames, from its first tick
def multi_cycle(script):
    assert script[-1] == 0xFC and script[1] == 0, script
    frames, at = [], 0
    while True:
        at += 2
        if script[at] == 0xFC:
            return [*frames, script[0]]
        frames += [script[at]] * (script[at + 1] + 1)


# reject embedded control bytes (>= 128) in passive catalog animation operand lists
def _passive_frames(values):
    if not isinstance(values, list) or not values or any(type(value) is not int or not 0 <= value < 128 for value in values):
        raise ValueError('Unexpected miniboss animation operand in media catalog')
    return values


def _sequences(catalog):
    art = catalog['boss']['miniboss']
    normal, sparks_at, loop = _normal_sequence()
    open_states, _ = run_palette_script(OPEN_SCRIPT, 19)
    spin = animate_faster([*_passive_frames(art['top']['spinUp']), 0xFC], art['top']['waiting'])
    opening = animate_multi_delay([*_passive_frames(art['body']['opening']), 0xF4], art['body']['closed'])
    closing = animate_multi_delay([*_passive_frames(art['body']['closing']), 0xF4], art['body']['open'])
    bounce = animate_multi_delay([*_passive_frames(art['bounce']['animation']), 0xF4], art['bounce']['frames'][0])
    return {
        'lists': {
            'cnz_boss_pal_normal': normal, 'cnz_boss_pal_sparks': sparks_at, 'cnz_boss_pal_open': open_states,
            'cnz_boss_spin': spin['frames'][1:], 'cnz_boss_opening': opening['frames'][1:],
            'cnz_boss_closing': closing['frames'][1:], 'cnz_boss_bounce': bounce['frames'][1:],
            **{f'cnz_boss_spark{k}': multi_cycle([*_passive_frames(script), 0xFC]) for k, script in enumerate(art['sparks']['open'])},
            **{f'cnz_boss_timed{k}': multi_cycle([*_passive_frames(script), 0xFC]) for k, script in enumerate(art['sparks']['timed'])},
        },
        'loop': loop, 'spin': spin['end'], 'opening': opening['end'], 'closing': closing['end'],
        'bounce': bounce['end'], 'hidden': art['sparks']['hidden'], 'debris': art['debris'],
        'states': len(art['light']['states']),
    }


# ---- the rows: the body (id 166) & its children in creation order ----

def _init_row(row, o=None, act=None, **_):
    if row['kind'] == BODY:
        row['visible'] = 0


# the light overlay (the body's colour $A), the top, the coil's three open sparks, the two timed sparks, the bounce effect
# & the nine debris, each hidden until the body makes it; y is up here
def _child_rows(row, o, act, *, rows, **_):
    if row['kind'] != BODY or row.get('parent'):
        return
    parent = len(rows)

    def child(kind, frame=0, width=8, top=8):
        rows.append({**row, 'kind': kind, 'parent': parent, 'subtype': 0, 'frame': frame, 'enemy': 0, 'visible': 0,
                     'width': width, 'top': top, 'flip': 1, 'flip_y': 1})

    child(LIGHT)
    child(TOP, 7, *TOP_SOLID)
    for _ in [*OPEN_SPARKS, *TIMED_SPARKS, 'bounce', *DEBRIS_VELOCITY]:
        child(BODY)


class _Rows:
    """The miniboss's row numbers: the body, then its children in _child_rows' order."""

    def __init__(self, c):
        rows = c['rows']
        self.body = next((i + 1 for i, row in enumerate(rows) if row['kind'] == BODY and not row.get('parent')), 0)
        b = self.body
        self.light, self.top = b + 1, b + 2
        self.sparks = [b + 3 + k for k in range(len(OPEN_SPARKS))]
        self.timed = [self.sparks[-1] + 1 + k for k in range(len(TIMED_SPARKS))]
        self.bounce = self.timed[-1] + 1
        self.debris = [self.bounce + 1 + k for k in range(len(DEBRIS_VELOCITY))]
        self.children = [self.light, self.top, *self.sparks, *self.timed, self.bounce, *self.debris]
        if b and (rows[self.top - 1]['kind'] != TOP or rows[self.debris[-1] - 1].get('parent') != b):
            raise ValueError('Carnival Night miniboss rows are not in _child_rows order')


def _retained(row, rows=None):
    return row['kind'] in (BODY, TOP, LIGHT)


# ---- the object side: the body, the top, the coil's sparks & the effects, once a tick ----

def _routine(r):
    return V.cnz_boss_routine.eq(r)


# Swing_UpAndDown on cnz_boss_vy (y down) w/ cnz_boss_swing as $38 bit 0: a turn holds the speed one tick
def _swing():
    vy = V.cnz_boss_vy
    return when(V.cnz_boss_swing.eq(0), [
        vy.change(0 - SWING_ACCEL),
        when(~(vy > 0 - SWING_MAX), [V.cnz_boss_swing.set(1), vy.change(SWING_ACCEL)]),
    ], else_=[
        vy.change(SWING_ACCEL),
        when(~(vy < SWING_MAX), [V.cnz_boss_swing.set(0), vy.change(0 - SWING_ACCEL)]),
    ])


# MoveSprite2 & Obj_Wait: the body moves by its speeds, then its timer runs out into `expired`
def _move_wait(expired):
    return [
        V.cnz_boss_x.change(V.cnz_boss_vx), V.cnz_boss_y.change(V.cnz_boss_vy),
        V.cnz_boss_wait.change(-1), when(V.cnz_boss_wait < 0, expired),
    ]


# Obj_CNZMinibossCloseGo: patrol, the coil may open, the normal palette script from its start
def _close_go():
    return [V.cnz_boss_routine.set(PATROL), V.cnz_boss_shut.set(0), V.cnz_boss_pal.set(1), V.cnz_boss_pal_t.set(0)]


class _Miniboss:
    """The procedures of one build's miniboss: its rows, the catalog's sequences & the zone's context."""

    def __init__(self, c, rows, seq):
        self.c, self.rows, self.seq = c, rows, seq

    def declarations(self):
        return [list_(name, items) for name, items in self.seq['lists'].items()]

    # Obj_CNZMiniboss's lock (camera x >= $31E0): bounds, the fade, Boss_flag, mus_Miniboss 121 ticks on
    def lock(self):
        return when(~(V.camera_native_x < cx(LOCK_X)), [
            V.cnz_boss.set(LOCKED), V.obj_boss_started.set(1), V.s3k_boss_camera_lock.set(1),
            V.s3k_cam_min_x.set(cx(LOCK_X)), V.s3k_cam_max_x.set(cx(LOCK_RIGHT)), V.s3k_cam_max_y.set(cy(LOCK_TOP)),
            V.s3k_cam_min_y.set(cy(LOCK_BOTTOM)), V.cnz_bounds_moved.set(1), V.cnz_boss_cam.set(V.camera_x),
            song_fade(lambda t: V.cnz_boss_music.set(t), FADE_TICKS),
        ])

    # Obj_Wait, then Obj_CNZMinibossGo: mus_Miniboss, Obj_CNZMinibossScrollControl & the body's init next tick
    def locked(self):
        return [V.cnz_boss_music.change(-1), when(V.cnz_boss_music.eq(0), [
            broadcast('boss_music_start'), V.cnz_scroll_start.set(1), V.cnz_boss.set(FIGHT),
            V.cnz_boss_routine.set(INIT),
        ])]

    # Obj_CNZMinibossInit: at home w/ 4 hits, the coil closed & shut ($38 bit 3), descending; the top & coil spawn
    def init(self):
        rows = self.rows
        return [
            V.obj_boss_hp.set(HITS), V.cnz_boss_shut.set(1), V.cnz_boss_vx.set(0), V.cnz_boss_vy.set(DESCENT_VY),
            V.cnz_boss_wait.set(DESCENT_WAIT), V.cnz_boss_routine.set(LOWER), V.cnz_boss_frame.set(0),
            V.cnz_boss_x.set(get('home_x', rows.body)), V.cnz_boss_y.set(0 - get('home_y', rows.body)),
            V.cnz_top.set(1), V.cnz_top_x.set(V.cnz_boss_x), V.cnz_top_y.set(V.cnz_boss_y + TOP_DY),
            V.cnz_boss_light.set(LIGHT_OFF),
        ]

    # Obj_CNZMinibossGo2 (the top's signal, $38 bit 1, & the swing), Go3 (the patrol) & ChangeDir
    def moves(self):
        go2 = [
            V.cnz_boss_routine.set(SWING), V.cnz_boss_signal.set(1), V.cnz_boss_wait.set(SWING_WAIT),
            V.cnz_boss_vy.set(SWING_MAX), V.cnz_boss_swing.set(0),
        ]
        go3 = [V.cnz_boss_vx.set(PATROL_VX), V.cnz_boss_wait.set(PATROL_FIRST), *_close_go()]
        turn = [V.cnz_boss_vx.set(0 - V.cnz_boss_vx), V.cnz_boss_wait.set(PATROL_WAIT)]
        return [
            (LOWER, _move_wait(go2)), (SWING, [_swing(), *_move_wait(go3)]), (PATROL, [_swing(), *_move_wait(turn)]),
        ]

    # Obj_CNZMinibossOpening, WaitHit, Closing & Lower2 (CNZMiniboss_MoveDown's 32 px)
    def coil(self):
        seq = self.seq
        open_go = [
            V.cnz_boss_routine.set(OPEN), V.cnz_boss_open.set(1),
            *(put('state', 1, n) for n in self.rows.sparks), *(put('timer', 0, n) for n in self.rows.sparks),
        ]
        # Animate_RawMultiDelay: a frame a step until the step that runs the callback (the frame stays)
        def animate(name, end, then):
            return [V.cnz_boss_anim.change(1), when(V.cnz_boss_anim.eq(end), then,
                                                    else_=[V.cnz_boss_frame.set(L[name][V.cnz_boss_anim])])]

        return [
            (OPENING, animate('cnz_boss_opening', seq['opening'], open_go)),
            (OPEN, [when(V.cnz_boss_stun.eq(1), [
                V.cnz_boss_routine.set(CLOSING), V.cnz_boss_open.set(0), V.cnz_boss_anim.set(0),
            ])]),
            (CLOSING, animate('cnz_boss_closing', seq['closing'], _close_go())),
            (DROP, [
                V.cnz_boss_y.change(1), V.cnz_boss_drop.change(-1),
                when(V.cnz_boss_drop < 0, [V.cnz_boss_routine.set(V.cnz_boss_saved)]),
            ]),
        ]

    # CNZMiniboss_MoveDown & Run_PalRotationScript: a new cnz_arena_lower drops the body $20; the light's colour, and
    # the normal script's custom routine spawns the timed sparks
    def lower_and_light(self):
        rows, seq = self.rows, self.seq
        timed = [cmd for k, n in enumerate(rows.timed)
                 for cmd in (put('state', 1, n), put('range', TIMED_WAIT[k], n), put('timer', 0, n))]
        return [
            when(~V.cnz_arena_lower.eq(V.cnz_boss_seen), [
                V.cnz_boss_seen.set(V.cnz_arena_lower), V.cnz_boss_saved.set(V.cnz_boss_routine),
                V.cnz_boss_routine.set(DROP), V.cnz_boss_drop.set(DROP_WAIT),
            ]),
            when(V.cnz_boss_pal.eq(1), [
                V.cnz_boss_pal_t.change(1), V.cnz_boss_light.set(L.cnz_boss_pal_normal[V.cnz_boss_pal_t]),
                when(L.cnz_boss_pal_sparks[V.cnz_boss_pal_t].eq(1), timed),
                when(V.cnz_boss_pal_t.eq(len(seq['lists']['cnz_boss_pal_normal'])), [V.cnz_boss_pal_t.set(seq['loop'])]),
            ]),
            when(V.cnz_boss_pal.eq(2), [
                V.cnz_boss_pal_t.change(1), V.cnz_boss_light.set(L.cnz_boss_pal_open[V.cnz_boss_pal_t]),
                when(V.cnz_boss_pal_t.eq(len(seq['lists']['cnz_boss_pal_open'])), [V.cnz_boss_pal_t.set(0)]),
            ]),
        ]

    # CNZMiniboss_CheckTopHit: the top's strike ($44) takes a hit & flashes 32 ticks (the draw's cooldown is $20 before
    # its count, even = the greys), the fourth is the defeat; CNZMiniboss_CheckPlayerHit's guard runs down meanwhile
    def top_hit(self):
        flash = V.cnz_boss_flash
        defeat = [
            V.cnz_boss.set(DEFEATED), V.obj_boss_defeated.set(1), V.cnz_boss_defeated.set(1),
            V.cnz_boss_light.set(LIGHT_OFF), V.cnz_boss_pal.set(0), V.cnz_boss_wait.set(DEFEAT_WAIT),
            V.score.change(1000), V.target_valid.set(0), *self.blast_start('cnz_blast_body', DEFEAT_BLAST),
        ]
        return [
            when(V.cnz_boss_guard > 0, [V.cnz_boss_guard.change(-1)]),
            V.cnz_boss_cooldown.set(0),
            when(V.cnz_boss_struck.eq(1), [
                when(flash.eq(0), [V.obj_boss_hp.change(-1), when(V.obj_boss_hp.eq(0), defeat, else_=[
                    V.cnz_boss_stun.set(1), flash.set(FLASH), broadcast('sfx_boss_hit'),
                ])]),
                when(V.cnz_boss.eq(FIGHT), [
                    V.cnz_boss_cooldown.set(flash), flash.change(-1),
                    when(flash.eq(0), [V.cnz_boss_stun.set(0), V.cnz_boss_struck.set(0)]),
                ]),
            ]),
        ]

    # Wait_FadeToLevelMusic to Obj_CNZMinibossEnd (the act clear, the debris), Obj_Wait to Obj_CNZMinibossEndGo
    # (Boss_flag clear), when events.py restarts the level music (zones/carnival-night/docs/NOTES.md#events_game)
    def end(self):
        return when(V.cnz_boss.eq(DEFEATED), [V.cnz_boss_wait.change(-1), when(V.cnz_boss_wait < 0, [
            V.cnz_boss.set(ENDED), V.cnz_boss_wait.set(END_WAIT), *self.debris_pieces(), call('s3k_act_clear'),
        ])], else_=[when(V.cnz_boss.eq(ENDED), [V.cnz_boss_wait.change(-1), when(V.cnz_boss_wait < 0, [
            V.cnz_boss.set(DONE), V.s3k_boss_camera_lock.set(0),
        ])])])

    # Obj_CNZMinibossStart's routine: one a tick, so a routine another sets starts on the next
    def routine(self):
        chain = []
        for routine, blocks in reversed([(INIT, self.init()), *self.moves(), *self.coil()]):
            chain = [when(_routine(routine), blocks, else_=chain)]
        return chain

    # the body's mode, one a tick (its code pointer): the wait, the lock's Obj_Wait, Obj_CNZMinibossStart (the routine,
    # MoveDown, the palette script, then the strike) & the defeat's waits
    def body(self):
        fight = [*self.routine(), *self.lower_and_light(), *self.top_hit()]
        return [when(V.cnz_boss.eq(WAIT), [self.lock()], else_=[when(V.cnz_boss.eq(LOCKED), self.locked(), else_=[
            when(V.cnz_boss.eq(FIGHT), fight, else_=[self.end()]),
        ])])]

    # ---- the top ----

    # CNZMinibossTop_CheckHitBase at (tx, y): the base's box, then the coil's (open or closed); a hit on the open coil
    # sets the body's $44
    def hit_base(self, tx, y):
        bx, by = floor(V.cnz_boss_x), floor(V.cnz_boss_y)

        def inside(box):
            x0, width, y0, height = box
            return all_(~(tx < bx + x0), tx < bx + x0 + width, ~(y < by + y0), y < by + y0 + height)

        coil = when(V.cnz_boss_open.eq(1), [when(inside(COIL_OPEN_RANGE), [V.cnz_top_hit.set(1)])],
                    else_=[when(inside(COIL_RANGE), [V.cnz_top_hit.set(1)])])
        return [
            V.cnz_top_hit.set(0), when(inside(BASE_RANGE), [V.cnz_top_hit.set(1)], else_=[coil]),
            when(V.cnz_top_hit.eq(1) & V.cnz_boss_open.eq(1), [V.cnz_boss_struck.set(1)]),
        ]

    # a point in solid terrain on the main path (ObjCheck*Dist's d1 < 0 for whole blocks): FLOOR for the top solidity,
    # SIDE for what walls & ceilings read
    def solid_at(self, x, y, solidity):
        return [
            V.s3k_probe_x.set(x), V.s3k_probe_y.set(0 - y), object_tile_point(solidity),
            V.cnz_top_hit.set(add(0, V.s3k_probe_solid)),
        ]

    # CNZMiniboss_BlockExplosion's cell & CNZ1_ScreenEvent's hole (events.py polls cnz_hole_x/_y after the player); a
    # floor or ceiling hole also needs y >= $300
    def hole(self, x, y, floor_line=True):
        inside = [x > ARENA_LEFT, x < ARENA_RIGHT, *([~(y < ARENA_LINE)] if floor_line else [])]
        return [when(all_(*inside), [
            V.cnz_hole_x.set(x), V.cnz_hole_y.set(y),
            *self.blast_start('cnz_blast_hole', HOLE_BLAST, floor(x / 32) * 32 + 16, floor(y / 32) * 32 + 16),
        ])]

    # loc_6DD4C: a wall from the side: Obj_CNZMinibossBounceEffect at the arena's edge on that side (4 px over the top),
    # the turn, and a hole in the cell at its leading edge (cnz_top_px, x +- $10) inside the arena
    def side_hit(self):
        bounce = self.rows.bounce
        return [
            put('state', 1, bounce), put('y', 0 - floor(V.cnz_top_y) + 4, bounce),
            when(~(V.cnz_top_vx < 0), [put('x', BOUNCE_X[1], bounce), put('flip', -1, bounce)],
                 else_=[put('x', BOUNCE_X[0], bounce), put('flip', 1, bounce)]),
            V.cnz_top_vx.set(0 - V.cnz_top_vx),
            *self.hole(V.cnz_top_px, floor(V.cnz_top_y), floor_line=False),
        ]

    # loc_6DD94: a floor or ceiling block: the turn & a hole at the probed point (y +- 8)
    def floor_hit(self):
        return [
            V.cnz_top_py.set(floor(V.cnz_top_y) - TOP_Y_RADIUS),
            when(~(V.cnz_top_vy < 0), [V.cnz_top_py.change(2 * TOP_Y_RADIUS)]),
            V.cnz_top_vy.set(0 - V.cnz_top_vy),
            *self.hole(floor(V.cnz_top_x), V.cnz_top_py),
        ]

    # CNZMinibossTop_CheckPlayerBounce (sub_6E1A8): sonic rolling upward w/ the top's centre + $C within $10 of his
    # turns it to his direction; hit 1 when it was moving down (it bounces up)
    def player_bounce(self):
        tx, ty, sy = floor(V.cnz_top_x), floor(V.cnz_top_y) + 0xC, source_y()
        near_sonic = all_(V.vy > 0, V.rolling.eq(1), V.s3k_dead.eq(0), ~(tx < V.player_x - 0x10),
                          tx < V.player_x + 0x10, ~(ty < sy - 0x10), ty < sy + 0x10)
        return [V.cnz_top_hit.set(0), when(near_sonic, [
            when(~add(0, V.vx < 0).eq(add(0, V.cnz_top_vx < 0)), [V.cnz_top_vx.set(0 - V.cnz_top_vx)]),
            when(~(V.cnz_top_vy < 0), [V.cnz_top_hit.set(1)]),
        ])]

    # the vertical checks: the floor (y + 8, top solidity) or ceiling (y - 8, side solidity) block, the native screen's
    # edge ($E0 under Camera_Y_pos, or Camera_Y_pos), the arena's floor / ceiling, the base
    def vertical(self, x, y):
        hit, top = V.cnz_top_hit, 0 - V.camera_native_y - 0x70
        turn = [V.cnz_top_vy.set(0 - V.cnz_top_vy)]

        def check(point, solidity, edge):
            return [*self.solid_at(x, point, solidity), when(hit.eq(1), self.floor_hit(), else_=[
                when(edge, turn, else_=[*self.hit_base(x, point), when(hit.eq(1), turn)]),
            ])]

        lower, upper = y + TOP_Y_RADIUS, y - TOP_Y_RADIUS
        down = check(lower, FLOOR, any_(~(lower < top + 0xE0), lower > ARENA_FLOOR))
        up = check(upper, SIDE, any_(~(upper > top), ~(upper > ARENA_CEILING)))
        return [*self.player_bounce(), when(hit.eq(1), turn, else_=[when(V.cnz_top_vy < 0, up, else_=down)])]

    # Obj_CNZMinibossTopMain's checks after MoveSprite2: by its x direction the wall (side solidity), the arena's edge
    # or the base at its leading edge (x +- $10) turn it; only w/o any of those, sonic's bounce & the vertical checks
    def bounds(self):
        x, y, hit, lead = floor(V.cnz_top_x), floor(V.cnz_top_y), V.cnz_top_hit, V.cnz_top_px
        turn = [V.cnz_top_vx.set(0 - V.cnz_top_vx)]
        edge = any_(all_(~(V.cnz_top_vx < 0), ~(lead < ARENA_RIGHT)), all_(V.cnz_top_vx < 0, lead < ARENA_LEFT))
        return [
            lead.set(x + TOP_X_RADIUS), when(V.cnz_top_vx < 0, [lead.set(x - TOP_X_RADIUS)]),
            *self.solid_at(lead, y, SIDE),
            when(hit.eq(1), self.side_hit(), else_=[when(edge, turn, else_=[
                *self.hit_base(lead, y), when(hit.eq(1), turn, else_=self.vertical(x, y)),
            ])]),
        ]

    # Obj_CNZMinibossTop: under the body till the signal, Animate_RawGetFaster's spin-up, then the launch & the bounces
    # (SolidObjectFull from then); the body's defeat blows it up (loc_6DDD2) & drops sonic off it
    def top(self):
        row = self.rows.top
        under = [V.cnz_top_x.set(floor(V.cnz_boss_x)), V.cnz_top_y.set(floor(V.cnz_boss_y) + TOP_DY)]
        launch = [V.cnz_top.set(3), V.cnz_top_vx.set(TOP_SPEED), V.cnz_top_vy.set(TOP_SPEED), put('is_solid', 1, row)]
        gone = [
            V.cnz_top.set(0), put('is_solid', 0, row),
            when(V.obj_standing.eq(row), [V.obj_standing.set(0), V.grounded.set(0)]),
            *self.blast_start('cnz_blast_top', HOLE_BLAST, floor(V.cnz_top_x), floor(V.cnz_top_y)),
        ]
        main = [
            V.cnz_top_x.change(V.cnz_top_vx), V.cnz_top_y.change(V.cnz_top_vy),
            put('dx', V.cnz_top_vx, row), put('dy', 0 - V.cnz_top_vy, row),
            V.cnz_top_t.change(1), put('frame', 7 + V.cnz_top_t % 3, row),
            *self.bounds(),
        ]
        spin = [
            *under, V.cnz_top_t.change(1), put('frame', L.cnz_boss_spin[V.cnz_top_t], row),
            when(V.cnz_top_t.eq(self.seq['spin']), launch),
        ]
        # one routine a tick: the signal & the launch take effect on the next
        return [
            put('dx', 0, row), put('dy', 0, row),
            when(V.cnz_top.eq(1), [when(V.cnz_boss_signal.eq(1), [V.cnz_top.set(2), V.cnz_top_t.set(0)], else_=under)],
                 else_=[when(V.cnz_top.eq(2), spin, else_=[
                     when(V.cnz_top.eq(3), [when(V.cnz_boss.eq(FIGHT), main, else_=gone)]),
                 ])]),
        ]

    # ---- the children: the coil's sparks, the timed sparks, the bounce effect & the debris ----

    # Obj_CNZMinibossSparks: made at the open (state 1, its init, placed on the body), then on the coil while it stays
    # open & the body lives, each on its own AniRaw_CNZMinibossSparks loop (frame $11 shows nothing yet still hurts)
    def open_sparks(self):
        blocks = []
        for k, n in enumerate(self.rows.sparks):
            name = f'cnz_boss_spark{k}'
            init = [put('state', 2, n), *self.place(n, OPEN_SPARKS[k])]
            blocks.append(when(get('state', n).eq(1), init, else_=[when(get('state', n).eq(2), [
                when(V.cnz_boss_open.eq(1) & V.cnz_boss.eq(FIGHT), self.on_body(n, OPEN_SPARKS[k], name),
                     else_=[put('state', 0, n), put('visible', 0, n)]),
            ])]))
        return blocks

    # a spark refreshed onto the body at its offset & stepped through its loop; frame $11 hides the row but keeps its
    # last shown frame, since the draw admits a row by the visible flag its window pass read (the tick before)
    def on_body(self, n, offset, name):
        period, shown = len(self.seq['lists'][name]), ~L[name][get('timer', n)].eq(self.seq['hidden'])
        return [
            *self.place(n, offset), put('timer', get('timer', n) % period + 1, n), put('visible', add(0, shown), n),
            when(shown, [put('frame', L[name][get('timer', n)], n)]),
        ]

    # a child at its offset from the body (Refresh_ChildPosition)
    def place(self, n, offset):
        return [put('x', floor(V.cnz_boss_x) + offset[0], n), put('y', 0 - floor(V.cnz_boss_y) - offset[1], n)]

    # Obj_CNZMinibossTimedSparks: made by the normal palette script (state 1), Obj_Wait 0 or 2 (state 2), then $7F + 1
    # ticks on the body (state 3, touching once its first tick has placed it: state 4)
    def timed_sparks(self):
        blocks = []
        for k, n in enumerate(self.rows.timed):
            life, gone = get('range', n), [put('state', 0, n), put('visible', 0, n)]
            on = [
                put('state', 4, n), *self.on_body(n, TIMED_SPARKS[k], f'cnz_boss_timed{k}'),
                put('range', life - 1, n), when(life < 0, gone),
            ]
            waits = [put('range', life - 1, n), when(life < 0, [put('state', 3, n), put('range', TIMED_LIFE, n)])]
            blocks.append(when(get('state', n).eq(1), [put('state', 2, n)], else_=[
                when(get('state', n).eq(2), waits, else_=[when(get('state', n) > 2, [
                    when(V.cnz_boss.eq(FIGHT), on, else_=gone),
                ])]),
            ]))
        return blocks

    # Obj_CNZMinibossBounceEffect (AniRaw_CNZMBossBoundEffect: frames from its first tick after the init)
    def bounce(self):
        n, seq = self.rows.bounce, self.seq
        return when(get('state', n).eq(1), [put('state', 2, n), put('timer', 0, n)], else_=[
            when(get('state', n).eq(2), [
                put('timer', get('timer', n) + 1, n),
                when(get('timer', n).eq(seq['bounce']), [put('state', 0, n), put('visible', 0, n)],
                     else_=[put('frame', L.cnz_boss_bounce[get('timer', n)], n), put('visible', 1, n)]),
            ]),
        ])

    # Obj_CNZMinibossDebris (Obj_FlickerMove: MoveSprite w/ gravity $38, gone off Camera_X_pos_coarse_back's $280 or
    # the native screen's y - $80 .. + $180, drawn every other tick from its second)
    def debris(self):
        cam_x, cam_top = V.camera_native_x - 0xA0, 0 - V.camera_native_y - 0x70
        blocks = []
        for n in self.rows.debris:
            column = floor(get('x', n) / 128) * 128 - floor((cam_x - 0x80) / 128) * 128
            line = 0 - get('y', n) - cam_top + 0x80
            off = any_(column < 0, column > 0x280, line < 0, line > 0x200)
            blocks.append(when(get('state', n).eq(1), [put('state', 2, n), put('timer', 0, n)], else_=[
                when(get('state', n).eq(2), [
                    put('x', get('x', n) + get('vx', n), n), put('y', get('y', n) + get('vy', n), n),
                    put('vy', get('vy', n) - GRAVITY, n),
                    when(off, [put('state', 0, n), put('visible', 0, n)], else_=[
                        put('visible', get('timer', n), n), put('timer', 1 - get('timer', n), n),
                    ]),
                ]),
            ]))
        return blocks

    # Obj_CNZMinibossEnd's nine debris (Child6_CNZMinibossMakeDebris: byte_6E022's offsets, Obj_VelocityIndex's speeds)
    def debris_pieces(self):
        debris, pieces = self.seq['debris'], []
        for k, n in enumerate(self.rows.debris):
            dx, dy = debris['offsets'][2 * k], debris['offsets'][2 * k + 1]
            vx, vy = DEBRIS_VELOCITY[k]
            pieces += [
                put('state', 1, n), put('visible', 0, n), put('frame', debris['byPiece'][k], n),
                put('x', floor(V.cnz_boss_x) + dx, n), put('y', 0 - floor(V.cnz_boss_y) - dy, n),
                put('vx', vx / 256, n), put('vy', 0 - vy / 256, n),
            ]
        return pieces

    # ---- the explosions: Obj_CreateBossExplosion's controllers (CreateBossExp06 & 00, Obj_BossExpControl1) ----

    # a controller's count & range at (x, y) (the body's place by default); it ticks this tick, as the child does
    def blast_start(self, name, blast, x=None, y=None):
        count, spread = blast
        return [
            V[name + '_n'].set(count), V[name + '_t'].set(0), V[name + '_r'].set(spread),
            V[name + '_x'].set(floor(V.cnz_boss_x) if x is None else x),
            V[name + '_y'].set(floor(V.cnz_boss_y) if y is None else y),
        ]

    # Obj_BossExpControl1: every 3 ticks a count down & a boss explosion (effect state 5, sfx_Explode) at a
    # Random_Number offset within the range: the new low word's bits across, the old high word's down
    def blast_tick(self, name):
        n, t, r, high, slot = V[name + '_n'], V[name + '_t'], V[name + '_r'], V.cnz_boss_k, V.obj_projectile_slot
        return when(n > 0, [t.change(-1), when(t < 0, [n.change(-1), when(n > 0, [
            t.set(2), high.set(floor(V.s3k_rng_seed / 65536)),
            when((V.s3k_rng_seed % 65536).eq(0), [high.set(RESEED_HIGH)]),
            call('s3k_random_number'),
            V.obj_i.set(self.rows.body), V.obj_effect_type.set(5), call('s3k_spawn_effect'),
            when(slot > 0, [
                put('x', V[name + '_x'] + V.s3k_rng_word % (2 * r) - r, slot),
                put('y', 0 - (V[name + '_y'] + high % (2 * r) - r), slot),
            ]),
            broadcast('sfx_boss_explosion'),
        ])])])

    # ---- the draw & the contacts ----

    # the rows from the scalars: the body (its flash as the draw's cooldown), its light (frame body * 3 + state, hidden
    # at the base colour), the top; homing targets the body only while a touch would open it; the floor's flash
    def draw(self):
        rows = self.rows
        shown = V.cnz_boss.eq(FIGHT) | V.cnz_boss.eq(DEFEATED)
        bx, by, flash = floor(V.cnz_boss_x), 0 - floor(V.cnz_boss_y), V.cnz_boss_cooldown
        target = all_(V.cnz_boss.eq(FIGHT), V.cnz_boss_shut.eq(0), V.cnz_boss_guard.eq(0))
        return [
            put('visible', add(0, shown), rows.body), put('x', bx, rows.body), put('y', by, rows.body),
            put('frame', V.cnz_boss_frame, rows.body), put('cooldown', flash, rows.body),
            put('is_target', add(0, target), rows.body),
            put('visible', add(0, shown & ~V.cnz_boss_light.eq(LIGHT_OFF)), rows.light), put('x', bx, rows.light),
            put('y', by, rows.light), put('frame', V.cnz_boss_frame * self.seq['states'] + V.cnz_boss_light, rows.light),
            put('visible', add(0, V.cnz_top > 0), rows.top), put('x', floor(V.cnz_top_x), rows.top),
            put('y', 0 - floor(V.cnz_top_y), rows.top),
            V.cnz_arena_flash.set(add(0, all_(flash > 0, flicker(self.c['view'], flash).eq(0), ~V.opt_flash))),
        ]

    def motion(self):
        return procedure('cnz_boss_motion', [
            *self.body(), *self.top(), *self.open_sparks(), *self.timed_sparks(), self.bounce(), *self.debris(),
            *(self.blast_tick(name) for name in BLASTS), *self.draw(),
        ])

    # Touch_Enemy's boss branch on the body or the closed coil (CNZMiniboss_CheckPlayerHit): an attacking touch bounces
    # sonic & opens the coil while $38 bit 3 is clear, any other hurts; then the open coil, the top & the sparks (not
    # through a lightning shield) hurt. Touch_Process stops at the first touched object (cnz_boss_k)
    def contacts(self):
        rows, dx, dy, touched = self.rows, V.obj_player_dx, V.obj_player_dy, V.cnz_boss_k

        # obj_player_dy is the row's y less sonic's (y up), so a box `below` px under the row is dy - below
        def box(size, below=0):
            return all_(abs_(dx) < size[0] + 8, abs_(dy - below) < size[1] + 11)

        def hurts(n, size, live):
            return when(live & touched.eq(0), [
                V.obj_i.set(n), call('s3k_object_delta'), when(box(size), [touched.set(1), *damage()]),
            ])

        struck = any_(box(BODY_BOX), all_(V.cnz_boss_open.eq(0), box(COIL_BOX, COIL_DY)), V.hit_request.eq(rows.body))
        opens = [
            V.cnz_boss_routine.set(OPENING), V.cnz_boss_anim.set(0), V.cnz_boss_shut.set(1), V.cnz_boss_pal.set(2),
            V.cnz_boss_pal_t.set(0),
        ]
        unshielded = ~V.obj_shield.eq(6)
        return procedure('cnz_boss_contacts', [when(V.cnz_boss.eq(FIGHT) & V.deaths.eq(V.deaths_before), [
            touched.set(0), V.obj_i.set(rows.body), call('s3k_object_delta'),
            when(V.cnz_boss_guard.eq(0) & struck, [touched.set(1), when(self.c['attacking'](), [
                *boss_rebound(sound=False), V.cnz_boss_guard.set(GUARD), when(V.cnz_boss_shut.eq(0), opens),
            ], else_=damage())]),
            when(touched.eq(0) & V.cnz_boss_open.eq(1) & box(COIL_OPEN_BOX, COIL_DY), [touched.set(1), *damage()]),
            hurts(rows.top, TOP_BOX, V.cnz_top > 0),
            *(hurts(n, SPARK_BOX, get('state', n).eq(2) & unshielded) for n in rows.sparks),
            *(hurts(n, SPARK_BOX, get('state', n).eq(4) & unshielded) for n in rows.timed),
        ])])

    # a death restarts the level (loc_1257C) & begin_stage reloads the objects: the body waits at home again w/ every
    # child gone & Boss_flag clear (events.py's reset puts the bounds back); act 2's boss owns obj_boss_* there
    def reset(self):
        rows = self.rows
        hidden = [cmd for n in [rows.body, *rows.children] for cmd in (put('visible', 0, n), put('state', 0, n))]
        return procedure('cnz_boss_reset', [
            when(V.cnz_boss > 0, [V.s3k_boss_camera_lock.set(0)]),
            *(V[name].set(0) for name in SCALARS), V.cnz_arena_flash.set(0),
            for_act(self.c['acts'], 1, [V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), V.obj_boss_hp.set(0)]),
            *hidden, put('cooldown', 0, rows.body), put('is_target', 0, rows.body), put('frame', 0, rows.body),
            put('is_solid', 0, rows.top), when(V.obj_standing.eq(rows.top), [V.obj_standing.set(0)]),
        ])


# Random_Number's reseed ($2A6D365B): its high word, which a reseeding call leaves in d0's high word
RESEED_HIGH = 0x2A6D
# the miniboss's own scalars (the part's stageState): the body's mode & routine, place, speeds & timers, the coil's
# flags ($38 bits 1, 3 & 6, status bit 6, $44), the flash & its draw value, the lowering, the anim step & frame, the
# guard, the music's count, the drawn camera's hold, the palette script & light, the top & the explosions
SCALARS = [
    'cnz_boss', 'cnz_boss_routine', 'cnz_boss_x', 'cnz_boss_y', 'cnz_boss_vx', 'cnz_boss_vy', 'cnz_boss_wait',
    'cnz_boss_swing', 'cnz_boss_signal', 'cnz_boss_shut', 'cnz_boss_open', 'cnz_boss_stun', 'cnz_boss_struck',
    'cnz_boss_flash', 'cnz_boss_cooldown', 'cnz_boss_seen', 'cnz_boss_saved', 'cnz_boss_drop', 'cnz_boss_anim',
    'cnz_boss_frame', 'cnz_boss_guard', 'cnz_boss_music', 'cnz_boss_cam', 'cnz_boss_pal', 'cnz_boss_pal_t',
    'cnz_boss_light', 'cnz_boss_k', 'cnz_top', 'cnz_top_x', 'cnz_top_y', 'cnz_top_vx', 'cnz_top_vy', 'cnz_top_t',
    'cnz_top_hit', 'cnz_top_px', 'cnz_top_py',
    *(name + part for name in BLASTS for part in ('_n', '_t', '_r', '_x', '_y')),
]


# the build's rows & catalog sequences, worked out once per row list (each family hook gets a fresh c, which the
# procedures read as they are built)
_BUILT = {}


def _of(c):
    rows = c['rows']
    if id(rows) not in _BUILT or _BUILT[id(rows)][0] is not rows:
        found = _Rows(c) if c['has'](1) else None
        _BUILT[id(rows)] = (rows, found if found and found.body else None, None)
    _, found, seq = _BUILT[id(rows)]
    if found and seq is None:
        seq = _sequences(c['catalog'])
        _BUILT[id(rows)] = (rows, found, seq)
    return _Miniboss(c, found, seq) if found else None


def _declarations(c):
    boss = _of(c)
    return boss.declarations() if boss else []


def _procedures(c):
    boss = _of(c)
    return [boss.motion(), boss.contacts(), boss.reset()] if boss else []


def _in_act1(name):
    def fragment(c):
        return for_act(c['acts'], 1, [call(name)]) if _of(c) else []

    return fragment


def _reset_tail(c):
    return [call('cnz_boss_reset')] if _of(c) else []


# the objects descriptor's miniboss family (objects.py FAMILIES): the body (id 166) & its children, moved once a tick
# in cnz_boss_motion (after the window, before the standing carry reads the top's dx & dy) & touched in
# cnz_boss_contacts; the top is a solid kind, switched on at its launch
miniboss = {
    'kinds': {166: BODY},
    'solidKinds': [TOP],
    'initRow': _init_row,
    'childRows': _child_rows,
    'retained': _retained,
    'declarationsAfterSprings': _declarations,
    'proceduresAfterContacts': _procedures,
    'afterWindow': _in_act1('cnz_boss_motion'),
    'afterContactsP2': _in_act1('cnz_boss_contacts'),
    'afterContacts': _in_act1('cnz_boss_contacts'),
    'resetTail': _reset_tail,
    'respawnTail': _reset_tail,
}


# the draw's boss flash (objects.py draw): the body & top swap to their -flash twins on the flash's even ticks
def flash_name(name, *, kind, flash, flash_of, **_):
    if kind == BODY and js_truthy(flash.get(BODY)):
        found = flash_of.get(name)
        return name if found is None else found
    return name


def flash_rows(c):
    body = _Rows(c).body if c['has'](1) else 0
    return {BODY: body} if body else {}


# ---- the game side: the arena's drawn camera & Sonic_LevelBound ----

def _stage_state(c):
    return {name: 0 for name in SCALARS} if c['has'](1) else {}


# from the lock (cnz_boss_cam, the drawn x the lock found, 0 before it) the drawn view eases 2 px a tick to x $32C0
# & holds it till a restart or the act switch; the native camera keeps the source's box
def _camera_lock(c):
    if not c['has'](1):
        return []
    return for_act(c['acts'], 1, [when(V.cnz_boss_cam > 0, [V.camera_x.set(V.cnz_boss_cam)])])


# the hold's ease & Sonic_LevelBound against the locked bounds (Camera_min_X_pos + $10, Camera_max_X_pos + $128)
def _play_tail(c):
    if not c['has'](1):
        return []
    hold = V.cnz_boss_cam
    return for_act(c['acts'], 1, [when(V.cnz_boss_cam > 0, [
        when(hold < ARENA_CENTRE - 2, [hold.change(2)], else_=[
            when(hold > ARENA_CENTRE + 2, [hold.change(-2)], else_=[hold.set(ARENA_CENTRE)]),
        ]),
        *level_bound(bound_left(), bound_right()),
    ])])


# the part's game fields (game.py PARTS); its handshake w/ events.py: zones/carnival-night/docs/NOTES.md#events_game
boss_game = {
    'stageState': _stage_state,
    'cameraLock': _camera_lock,
    'playTail': _play_tail,
}
