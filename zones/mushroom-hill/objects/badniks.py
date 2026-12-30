# zones/mushroom-hill/objects/badniks.py
# wake, move and defeat mushroom hill's five badniks, with their thrown mushrooms and blown leaves

from engine.core.animate import animate_multi_delay
from engine.core.blocks import (
    L, V, abs_, add, broadcast, call, floor, held, list_, procedure, repeat, scalar, sin, until, when,
)
from engine.objects.rows import all_, any_, damage, get, hit_request, on_screen, put, touch
from engine.objects.runtime import bird_defeat
from engine.objects.terrain import FLOOR, SIDE, object_tile_point
from engine.player import assist
from engine.player.characters import CHAR, P1, P2, characters_live, source_radius
from engine.player.physics import boss_rebound, carried_tick, reset_air_moves
from engine.player.tails import ANIM

BURROW, MOLE, MOUND, SHOT = 'madmole-burrow', 'madmole', 'madmole-mound', 'madmole-shot'
MUSHMEANIE, CAP = 'mushmeanie', 'mushmeanie-cap'
DRAGONFLY, TAIL, WINGS, HEAD = 'dragonfly', 'dragonfly-tail', 'dragonfly-wings', 'dragonfly-head'
BUTTERDROID = 'butterdroid'
CLUCKOID, ARROW, LEAF = 'cluckoid', 'cluckoid-arrow', 'cluckoid-leaf'
KINDS = {0x8C: BURROW, 0x8D: MUSHMEANIE, 0x8E: DRAGONFLY, 0x8F: BUTTERDROID, 0x90: CLUCKOID}
LABELS = {BURROW: 'Obj_Madmole', MUSHMEANIE: 'Obj_Mushmeanie', DRAGONFLY: 'Obj_Dragonfly',
          BUTTERDROID: 'Obj_Butterdroid', CLUCKOID: 'Obj_Cluckoid'}
ENEMIES = [MOLE, MUSHMEANIE, DRAGONFLY, BUTTERDROID, CLUCKOID]
# each placement's rows, itself first, which go home together
GROUPS = {BURROW: 3, MUSHMEANIE: 2, DRAGONFLY: 10, BUTTERDROID: 1, CLUCKOID: 2}
# make_art_tile's high priority kinds, which draw in front of the high terrain
FRONT = [TAIL, WINGS, HEAD, BUTTERDROID, CLUCKOID, ARROW, LEAF]
ACT_KINDS = {}
NOT_PORTED = {}
# mushrooms.py names the shot's sfx_flipper cue, and the engine sfx_spike_move
EFFECTS = {'sfx_enemy_breath': 'enemy-breath'}

# every badnik sleeps until the original screen shows it; AWAY waits unseen for its home to leave the screen
AWAY, SLEEP, SEEN, SETUP = -1, 0, 1, 2
READY, BUSY, PAUSE = 3, 4, 5
RISE, HOLD, AIM, THROW, SINK = 3, 4, 5, 6, 7
REST, WINDUP, HOP = 3, 4, 5
FLY, TURN = 3, 4
CHASE = 3
BREATH, RECOVER = 4, 5
# a tail link: held back, following, climbing past its lead, waiting for the lead to catch up
DELAY, FOLLOW, CLIMB, WAIT = 0, 1, 2, 3
# knocked and caught mark fresh hits until the shot moves after both players
KNOCKED, BORN, STRAIGHT, ARC, LOOSE, CAUGHT, CARRY = 0, 1, 2, 3, 4, 5, 6
# a leaf after BORN
BLOW, DRIFT = 2, 3
SHOT_ROWS, LEAF_ROWS = 8, 24
BUTTERDROID_SLOTS, CLUCKOID_SLOTS = 4, 2
LIGHT_GRAVITY = 1 / 8
WALL_HIT, HARD_LANDING = 1, 2

PHASE = V.mhz_badnik_phase
GROUP = V.mhz_badnik_group
MEMBER = V.mhz_badnik_member
NEAR_X, NEAR_Y = V.mhz_badnik_near_dx, V.mhz_badnik_near_dy
SLOT = V.mhz_badnik_slot
REACH, DISTANCE = V.mhz_badnik_reach, V.mhz_badnik_distance
SOLID, DEPTH, STEP = V.mhz_badnik_solid, V.mhz_badnik_depth, V.mhz_badnik_step
LINK, LEAD, LEAD_TURNING = V.mhz_badnik_link, V.mhz_badnik_lead, V.mhz_badnik_lead_turning
WORK = ('phase', 'group', 'member', 'near_dx', 'near_dy', 'slot', 'reach', 'distance', 'solid', 'depth', 'step',
        'link', 'lead', 'lead_turning', 'butterdroids', 'cluckoids')
# each player's own hold: the shot that carries them, the tumble it leaves and the rise that would end it
HELD_ROW = V.mhz_badnik_shot_row
TUMBLE = V.mhz_badnik_shot_pose
TUMBLE_VY = V.mhz_badnik_shot_vy
RIDER = ('mhz_badnik_shot_row', 'mhz_badnik_shot_pose', 'mhz_badnik_shot_vy')


def pool_rows(c):
    shot = {'kind': SHOT, 'active': 0, 'visible': 1, 'frame': 5, 'width': 8, 'top': 8, 'x': 0, 'y': 0, 'source': -2}
    leaves = LEAF_ROWS if c['has'](2) else 0
    return [dict(shot) for _ in range(SHOT_ROWS)] + [{**shot, 'kind': LEAF, 'frame': 0} for _ in range(leaves)]


def physics_reset(_acts):
    clear = [V[name].set(0) for name in RIDER]
    return {'releases': {'kill': clear, 'reset': list(clear), 'hurt': list(clear),
                         'launch': list(clear), 'spring': list(clear)}}


def front_layer(c):
    row = V.obj_row
    carried = c['rowIs'](SHOT, index=row) & ((get('state', row) > LOOSE) | (get('subtype', row) > 0))
    return 2 * (c['inKinds']('mhz_badnik_front', index=get('kind_id', row)) | carried)


# ---- rows ----

def _init(row, placement, _act, *, rows, assets, **_):
    kind = row['kind']
    if kind not in LABELS:
        return
    if placement['label'] != LABELS[kind]:
        raise ValueError(f"Unexpected Mushroom Hill badnik placement {placement['label']}")
    if kind == BURROW:
        # SolidObjectFull's $1F less the player's $B
        row.update(width=20, top=4)
    elif kind == MUSHMEANIE:
        row.update(width=8, top=8, frame=1)
    elif kind in (DRAGONFLY, BUTTERDROID):
        row.update(width=8, top=8)
    elif kind == CLUCKOID:
        row.update(width=12, top=12)
        if not any('cluckoid_tables' in other for other in rows):
            # one build-time row holds the decoded tables until the declarations take them
            tables = next((asset['cluckoidTables'] for asset in assets if 'cluckoidTables' in asset), None)
            if tables is None:
                raise ValueError('intake_badniks.py left cluckoidTables off the cluckoid-leaf art')
            row['cluckoid_tables'] = tables


def _children(row, _placement, _act, *, rows, **_):
    parent = len(rows)
    base = {key: value for key, value in row.items() if key != 'cluckoid_tables'}

    def add(kind, down=0, **fields):
        y = row['y'] - down
        rows.append({**base, 'kind': kind, 'parent': parent, 'source': -1, 'y': y, 'origin_y': y, 'frame': 0,
                     'subtype': 0, 'enemy': 0, 'visible': 1, 'width': 8, 'top': 8, **fields})

    if row['kind'] == BURROW:
        add(MOLE, 16, enemy=1, visible=0)
        add(MOUND, frame=13)
    elif row['kind'] == MUSHMEANIE:
        add(CAP)
    elif row['kind'] == DRAGONFLY:
        # the last link comes first, so each one draws behind its lead; subtype is the distance between them
        for link in range(7, 0, -1):
            add(TAIL, -12 - 5 * (link - 1), subtype=12 if link == 1 else 5, frame=22 if link == 7 else 21,
                width=4, top=4)
        add(WINGS, frame=7)
        add(HEAD, frame=4)
    elif row['kind'] == CLUCKOID:
        add(ARROW, 28)


def _declarations(c):
    declared = [*(scalar('mhz_badnik_' + name) for name in WORK), *(scalar(name) for name in RIDER),
                c['kindList']('mhz_badnik_front', FRONT)]
    tables = next((row.pop('cluckoid_tables') for row in c['rows'] if 'cluckoid_tables' in row), None)
    if tables:
        declared.extend([
            list_('mhz_badnik_breath', animate_multi_delay(tables['breath'], 0)['frames']),
            list_('mhz_badnik_leaf_x', tables['leaf_x']), list_('mhz_badnik_leaf_y', tables['leaf_y']),
        ])
    return declared


def _first_row(c, kind):
    return next(n for n, row in enumerate(c['rows'], 1) if row['kind'] == kind)


# ---- waking, range and the nearer player ----

# Obj_WaitOffscreen's 32 px margin around the original 320 by 224 screen
def _native_view():
    dx = floor(get('x')) - floor(V.camera_native_x)
    dy = floor(0 - get('y')) - floor(0 - V.camera_native_y)
    return all_(~(dx < -192), dx < 192, ~(dy < -144), dy < 144)


# Sprite_CheckDelete's 128 px columns, widened where the view shows more than the original's margin
def _outside(c):
    reach = max(160, c['view']['halfWidth'] - 128)
    column = floor(get('x') / 128) * 128 - floor((V.camera_native_x - reach) / 128) * 128 + 128
    return (column < 0) | (column > 320 + 2 * reach)


def _outside_xy(c):
    drop = floor(0 - get('y')) - floor(0 - V.camera_native_y) + 240
    return any_(_outside(c), drop < 0, drop > 512)


def _send_home():
    return [MEMBER.set(V.obj_i), repeat(GROUP, [call('s3k_object_home'), V.obj_i.change(1)]), V.obj_i.set(MEMBER)]


def _wake(c):
    leave = [
        call('mhz_badnik_send_home'), PHASE.set(AWAY),
        when(~_outside(c), [
            put('state', AWAY), repeat(GROUP, [put('visible', 0), V.obj_i.change(1)]), V.obj_i.set(MEMBER),
        ]),
    ]
    return [PHASE.set(get('state')), when(PHASE.eq(SLEEP), [
        when(_native_view(), [put('state', SEEN)]),
    ], else_=[when(PHASE.eq(AWAY), [
        when(_outside(c), [call('mhz_badnik_send_home')]),
    ], else_=[when(_outside(c), leave, else_=[when(PHASE.eq(SEEN), [put('state', SETUP)])])])])]


def _woken(kind):
    return [GROUP.set(GROUPS[kind]), call('mhz_badnik_wake')]


def _partner():
    return V.s3k_sidekick.eq(assist.CPU) | V.s3k_sidekick.eq(assist.CARRY)


# a player's original integer centre, measured down from the row's
def _below(rec, chars):
    standing = 19 - 4 * rec.s3k_char.eq(CHAR['tails']) if chars else 19
    radius = standing + (14 - standing) * rec.rolling
    return floor(rec.collision_radius - rec.player_y - radius) - floor(0 - get('y'))


def _nearest(c):
    chars, x = characters_live(c['view']), floor(get('x'))
    partner = floor(P2.player_x) - x if chars else None
    return [
        NEAR_X.set(floor(V.player_x) - x), NEAR_Y.set(_below(P1, chars)),
        when(_partner(), [when(abs_(partner) < abs_(NEAR_X), [NEAR_X.set(partner), NEAR_Y.set(_below(P2, chars))])])
        if chars else [],
    ]


def _face_nearest():
    return [call('mhz_badnik_nearest'), put('flip', 1 - 2 * (NEAR_X > 0))]


def _move():
    return [put('x', get('x') + get('vx')), put('y', get('y') + get('vy'))]


# ---- terrain, as ObjCheckFloorDist and FindWall measure it ----

def _read_width(x):
    side = (floor(V.s3k_probe_solidity / SIDE) % 2) * ~(V.s3k_tile_word % 1024).eq(0)
    return [
        V.s3k_probe_x.set(x), V.s3k_probe_y.set(get('y')), object_tile_point(SIDE),
        SOLID.set(V.s3k_probe_rotated * side), when(REACH < 0, [SOLID.set(0 - SOLID)]),
    ]


def _measure_wall():
    ahead = floor(get('x')) + REACH
    covered = SOLID.eq(16) | (SOLID + DEPTH < 0)
    return [
        DEPTH.set(ahead % 16), when(REACH < 0, [DEPTH.set(15 - DEPTH)]), DISTANCE.set(0),
        *_read_width(ahead), when(covered, [
            *_read_width(ahead - 16 + 32 * (REACH < 0)),
            when(covered, [SOLID.set(16)]), when(SOLID < 0, [SOLID.set(0)]),
            DISTANCE.set(-1 - DEPTH - SOLID),
        ], else_=[when(SOLID > 0, [DISTANCE.set(15 - DEPTH - SOLID)])]),
    ]


def _read_height():
    top = (floor(V.s3k_probe_solidity / FLOOR) % 2) * ~(V.s3k_tile_word % 1024).eq(0)
    return [object_tile_point(FLOOR), SOLID.set(V.s3k_probe_height * top)]


def _measure_floor():
    hanging = (SOLID < 0) & (SOLID + DEPTH < 0)
    return [
        V.s3k_probe_x.set(floor(get('x'))), V.s3k_probe_y.set(0 - floor(0 - get('y')) - REACH),
        DEPTH.set((0 - V.s3k_probe_y) % 16), STEP.set(0), *_read_height(),
        when(SOLID.eq(16) | hanging, [STEP.set(-16)], else_=[when(~(SOLID > 0), [STEP.set(16)])]),
        when(~STEP.eq(0), [V.s3k_probe_y.change(0 - STEP), *_read_height()]),
        DISTANCE.set(15 - DEPTH + STEP),
        when(SOLID > 0, [DISTANCE.change(0 - SOLID)], else_=[when(hanging, [DISTANCE.change(-16)])]),
    ]


# ObjHitFloor_DoRoutine: rest radius px above the floor and run landed once the feet reach it
def _land(radius, landed):
    return when(~(get('vy') > 0), [
        REACH.set(radius), call('mhz_badnik_measure_floor'),
        when(~(DISTANCE > 0), [put('y', get('y') - DISTANCE), *landed]),
    ])


# ---- madmole ----

def _burrow():
    mole = V.obj_i + 1
    return [
        *_woken(BURROW),
        when(PHASE.eq(SETUP), [put('state', READY)]),
        when(PHASE.eq(READY), [call('mhz_badnik_nearest'), when(abs_(NEAR_X) < 160, [
            put('state', BUSY), put('x', get('x'), mole), put('y', get('y') - 16, mole), put('frame', 0, mole),
            put('visible', 1, mole), put('is_target', 1, mole), put('timer', 32, mole), put('state', RISE, mole),
        ])]),
        when(PHASE.eq(PAUSE), [put('timer', get('timer') - 1), when(get('timer').eq(0), [put('state', READY)])]),
    ]


def _count_down(after, *blocks):
    return [put('timer', get('timer') - 1), when(get('timer').eq(0), [put('state', after), *blocks])]


def _mole():
    k, burrow = get('timer'), V.obj_i - 1
    return [
        PHASE.set(get('state')),
        when(PHASE.eq(RISE), [*_face_nearest(), put('y', get('y') + 1), *_count_down(HOLD, put('timer', 32))]),
        when(PHASE.eq(HOLD), [*_face_nearest(), *_count_down(AIM)]),
        when(PHASE.eq(AIM), [put('timer', k + 1), put('frame', 1 + (k > 3)), when(k.eq(7), [
            put('state', THROW), put('timer', 0), broadcast('sfx_spike_move'), call('mhz_badnik_throw'),
        ])]),
        when(PHASE.eq(THROW), [put('timer', k + 1), put('frame', 3 + (k > 3)), when(k.eq(22), [
            put('state', SINK), put('timer', 32),
        ])]),
        # the burrow spends one tick finding the mole gone, then 61 waiting
        when(PHASE.eq(SINK), [put('y', get('y') - 1), *_count_down(
            SLEEP, put('visible', 0), put('is_target', 0), put('state', PAUSE, burrow), put('timer', 62, burrow))]),
    ]


# take the first free pool row and place it on this one
def _spawn(c, kind, count, state, fields):
    first = _first_row(c, kind)
    start = {'x': get('x'), 'y': get('y'), 'flip': get('flip'), 'vx': 0, 'vy': 0, 'timer': 0, 'subtype': 0, 'range': 0,
             'visible': 1, 'state': state, 'active': 1, **fields}
    return [
        SLOT.set(first), until((SLOT > first + count - 1) | get('active', SLOT).eq(0), [SLOT.change(1)]),
        when(SLOT < first + count, [put(name, value, SLOT) for name, value in start.items()]),
    ]


def _spin():
    return [put('timer', (get('timer') + 1) % 24), put('frame', 5 + floor((get('timer') + 2) / 3) % 8)]


def _release_shot():
    arc = floor(V.s3k_rng_word / 128) % 2
    return [
        call('s3k_random_number'),
        when(arc.eq(1), [put('state', ARC), put('vx', -3.5 * get('flip')), put('vy', -2)],
             else_=[put('state', STRAIGHT), put('vx', -6 * get('flip'))]),
    ]


# Obj_MHZ_Pollen_Spawner runs ahead of Obj_Madmole in Process_Sprites, so loc_8D89E rolls after pollen in slot order
def _release_shots(c):
    # loc_8D768 and loc_8D778 take the collision at the last drawn position, then move once
    phase = get('state')
    return [V.obj_i.set(_first_row(c, SHOT)), repeat(SHOT_ROWS, [
        when(get('active').eq(1), [
            when(phase.eq(BORN), [*_release_shot(), when(_outside_xy(c), [put('active', 0)])],
                 else_=[when((phase < LOOSE) | phase.eq(CAUGHT), [call('mhz_badnik_shot')])]),
        ]),
        V.obj_i.change(1),
    ])]


def _shot_landed():
    carried = PHASE > LOOSE
    return [when(carried & ~(get('vy') > -10), [
        put('range', HARD_LANDING), put('vy', 2), put('state', LOOSE),
    ], else_=[put('vy', 5), when(carried, [broadcast('sfx_flipper')])])]


def _shot_carrying(c):
    carrying = HELD_ROW.eq(V.obj_i) & ~V.hurt_active
    if characters_live(c['view']):
        carrying = carrying | (P2.mhz_badnik_shot_row.eq(V.obj_i) & ~P2.hurt_active)
    return carrying


def _carry_shot(c):
    return when(_shot_carrying(c), [
        # the player hangs from where the shot was, so keep that before it moves
        put('origin_x', get('x')), put('origin_y', get('y')), put('subtype', 1), call('mhz_badnik_fall'),
        REACH.set(48 * ~(get('vx') < 0) - 24), call('mhz_badnik_measure_wall'),
        when(DISTANCE < 0, [
            put('range', WALL_HIT), put('vx', get('vx') / -2), put('state', LOOSE),
        ], else_=[call('mhz_badnik_shot_floor'), *_spin()]),
    ], else_=[put('state', LOOSE)])


def _shot(c):
    return [
        when(get('state').eq(KNOCKED), [put('state', LOOSE)]),
        PHASE.set(get('state')),
        when(PHASE.eq(STRAIGHT) | PHASE.eq(LOOSE), [*_move(), *_spin()]),
        when(PHASE.eq(ARC) | PHASE.eq(CAUGHT), [
            call('mhz_badnik_fall'), call('mhz_badnik_shot_floor'), *_spin(),
            when(get('state').eq(CAUGHT), [
                when(_shot_carrying(c), [put('state', CARRY)], else_=[put('state', LOOSE)]),
            ]),
        ]),
        when(PHASE.eq(CARRY), [_carry_shot(c)]),
        when(_outside_xy(c), [put('active', 0)]),
    ]


# ---- the player a shot throws or carries ----

def riding():
    return HELD_ROW > 0


def reset_rider():
    return [V[name].set(0) for name in RIDER]


def _tumble(c):
    show = [V.player_pose.set('hurt')]
    if characters_live(c['view']):
        show.append(when(V.s3k_char.eq(CHAR['tails']), [V.tails_anim.set(ANIM['hurt'])]))
    return show


def _touch_shot(c):
    chars = characters_live(c['view'])
    free = [
        get('state').eq(STRAIGHT) | get('state').eq(ARC), touch(4, 4), V.obj_invincibility_ticks.eq(0),
        V.s3k_super_active.eq(0), ~V.obj_controlled, ~V.obj_boss_controlled, ~V.hurt_active, V.s3k_dead.eq(0),
        V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0), V.s3k_player_hold.eq(0),
    ]
    if chars:
        free.append(V.s3k_p2_pass.eq(0) | V.s3k_sidekick.eq(assist.CPU))
    return when(all_(*free), [
        *reset_air_moves(), call('s3k_char_clear') if chars else [],
        V.rolling.set(0), V.spin_charge.set(0), V.s3k_jumping.set(0), V.obj_standing.set(0), V.grounded.set(0),
        broadcast('sfx_flipper'),
        when(get('state').eq(ARC), [
            put('state', CAUGHT), HELD_ROW.set(V.obj_i), V.obj_controlled.set(1),
        ], else_=[
            put('state', KNOCKED), V.vx.set(2 * get('vx')), V.ground_speed.set(V.vx), V.vy.set(2),
        ]),
        TUMBLE.set(1), TUMBLE_VY.set(V.vy), *_tumble(c),
    ])


# the shot moved first this tick, so its last tick still places the player before letting go
def _check_hold(c):
    row, side = HELD_ROW, get('flip', HELD_ROW)
    interrupted = any_(V.hurt_active, V.s3k_dead > 0, V.obj_boss_controlled, V.s3k_ring_hold > 0,
                       V.s3k_transition_lock > 0, V.s3k_player_hold > 0)
    lift = source_radius(characters_live(c['view'])) - V.collision_radius
    place = [
        V.player_x.set(floor(get('origin_x', row)) - 8 * side), V.facing.set(side),
        V.player_y.set(0 - floor(0 - get('origin_y', row)) - 8 - lift),
    ]
    release = [
        when(get('range', row).eq(WALL_HIT), [V.vx.set(2 * get('vx', row))]),
        when(get('range', row).eq(HARD_LANDING), [V.vx.set(get('vx', row)), V.vy.set(3)]),
        V.grounded.set(0), V.obj_controlled.set(0), TUMBLE_VY.set(V.vy), row.set(0),
    ]
    return [when(interrupted, [row.set(0), TUMBLE.set(0), V.obj_controlled.set(0)], else_=[
        when(get('subtype', row).eq(1), place),
        when(get('active', row).eq(1) & (get('state', row) > LOOSE), [V.obj_controlled.set(1)], else_=release),
    ])]


def select_rider(_c):
    return [when(riding(), [call('mhz_badnik_shot_hold')])]


def controlled_tick(_c):
    return [call('mhz_badnik_shot_ride')]


def join_machinery(c, held_by_others):
    """Add the shot's hold to the zone's three carrier procedures, given another unit's machinery module.

    The shot gives way to nobody while it holds a player, since every other grip refuses a controlled one.
    """
    joined = {
        's3k_machinery_reset': lambda blocks: [*blocks, *reset_rider()],
        's3k_machinery_controlled': lambda blocks: [*blocks, *select_rider(c)],
        's3k_controlled_tick': lambda blocks: [when(riding(), controlled_tick(c), else_=blocks)],
    }
    entries = held_by_others['procedures']
    if missing := joined.keys() - {entry['id'] for entry in entries}:
        raise ValueError(f'The carriers leave out the procedures {sorted(missing)}')
    return {**held_by_others, 'procedures': [
        procedure(entry['id'], joined[entry['id']](entry['file']['body']['blocks'])) if entry['id'] in joined else entry
        for entry in entries
    ]}


def sidekick_move(c, ordinary):
    return [*select_rider(c), when(riding(), [
        call('physics_sample_input'), call('s3k_cancel_air_moves'), *controlled_tick(c), call('s3k_char_carried_pose'),
    ], else_=ordinary)]


# anim $1A lasts until the player lands, is hurt, moves on their own or is thrown upward again
def _keep_tumbling(c):
    pose = V.player_pose
    falling = [
        ~V.grounded, V.s3k_dead.eq(0), ~V.hurt_active, ~V.obj_controlled, ~V.obj_boss_controlled,
        pose.eq('fall') | pose.eq('hurt'), ~(V.vy > TUMBLE_VY),
    ]
    if characters_live(c['view']):
        falling.append(V.s3k_char_state.eq(0))
    return [when(TUMBLE > 0, [
        when(riding() | all_(*falling), [*_tumble(c), TUMBLE_VY.set(V.vy)], else_=[TUMBLE.set(0)]),
    ])]


def _drop_partner(c):
    if not characters_live(c['view']):
        return []
    return [when(P2.mhz_badnik_shot_row > 0, [P2.obj_controlled.set(0)]), *(P2[name].set(0) for name in RIDER)]


# ---- mushmeanie ----

def _hop():
    ahead = floor(V.player_x) - floor(get('x'))
    return [
        # Animate_RawMultiDelay loc_84600 returns d2 = -1 after jsr (a1), so the final +3 px stretch always runs
        put('y', get('y') + 3), put('state', HOP), put('vy', 3),
        put('vx', 2 * (ahead > 0) - 1), put('flip', 0 - get('vx')),
    ]


def _mushmeanie():
    k = get('timer')

    # a landing starts six ticks early, squashing before the same windup
    def pose(tick, frame, up):
        return when(k.eq(tick), [put('frame', frame), put('y', get('y') + up)])

    return [
        *_woken(MUSHMEANIE),
        when(PHASE.eq(SETUP), [put('state', REST), put('is_target', 1)]),
        when(PHASE.eq(REST), [call('mhz_badnik_nearest'), when(abs_(NEAR_X) < 128, [put('state', WINDUP)])]),
        when(PHASE.eq(WINDUP), [
            put('timer', k + 1), pose(-5, 2, -3), pose(-2, 1, -3), pose(1, 2, 3), pose(4, 3, 3), when(k.eq(5), _hop()),
        ]),
        when(PHASE.eq(HOP), [
            call('mhz_badnik_fall'), REACH.set(16 * (get('vx') > 0) - 8), call('mhz_badnik_measure_wall'),
            when(DISTANCE < 0, [
                put('x', get('x') + DISTANCE), put('vx', 0 - get('vx')), put('flip', 0 - get('flip')),
            ]),
            _land(18, [put('state', WINDUP), put('timer', -6)]),
        ]),
    ]


def _cap(c):
    body = get('parent')
    return [when(get('state').eq(0), [put('x', get('x', body)), put('y', get('y', body))], else_=[
        call('mhz_badnik_fall'), when(_outside_xy(c), [put('active', 0)]),
    ])]


def _hit_mushmeanie(*, bird=False):
    cap = V.obj_i + 1
    vx = L.bird_vx[V.bird_slot] if bird else V.vx
    defeat = bird_defeat() if bird else [call('s3k_object_defeat')]
    return [when(get('range').eq(1), defeat, else_=[
        [] if bird else boss_rebound(sound=False), put('range', 1), put('cooldown', 32),
        put('state', 1, cap), put('vy', 2, cap), put('vx', 4 * (vx < 0) - 2, cap),
    ])]


# ---- dragonfly ----

# Swing_UpAndDown: hold the speed for one tick at each end and turn back
def _swing(speed, turned, change, row=None):
    faster = get(speed, row) + change
    return when(abs_(faster) < 2, [put(speed, faster, row)], else_=[put(turned, 1 - get(turned, row), row)])


def _sway(row=None):
    return [_swing('vx', 'range', (2 * get('range', row) - 1) / 8, row), put('x', get('x', row) + get('vx', row), row)]


def _setup_dragonfly():
    head = V.obj_i + 9
    return [
        put('state', FLY), put('is_target', 1), put('vx', 2), put('vy', -2), put('range', 0), put('subtype', 0),
        put('timer', 0, head), put('range', 0, head), put('subtype', 0, head),
        LINK.set(1), repeat(7, [
            put('timer', 2 * (LINK - 1), V.obj_i + 8 - LINK), put('vy', 1, V.obj_i + 8 - LINK),
            put('range', 0, V.obj_i + 8 - LINK), LINK.change(1),
        ]),
    ]


def _dragonfly(c):
    wings, head = V.obj_i + 8, V.obj_i + 9
    k = get('timer', head)
    step = floor((k + 3) / 4)
    beat = floor(V.stage_ticks / c['view']['ticksPerFrame']) % 4
    # range holds which way the face turns next, one turn behind subtype's
    face = [
        when(k < 13, [put('timer', k + 1, head)]),
        put('frame', 4 - step + get('subtype', head) * (2 * step - 4), head),
    ]
    resume = [
        put('state', FLY), put('timer', 0, head), put('subtype', get('range', head), head),
        put('range', 1 - get('range', head), head),
    ]
    return [
        *_woken(DRAGONFLY),
        when(PHASE.eq(SETUP), _setup_dragonfly()),
        when(PHASE > SETUP, [
            when(PHASE.eq(FLY), face), *_sway(),
            when(PHASE.eq(FLY), [
                _swing('vy', 'subtype', (1 - 2 * get('subtype')) / 32), put('y', get('y') + get('vy')),
                when(get('vy').eq(0), [put('state', TURN), put('timer', 16)]),
            ], else_=[put('timer', get('timer') - 1), when(get('timer').eq(0), resume)]),
            *(put(axis, get(axis), row) for row in (head, wings) for axis in ('x', 'y')),
            put('visible', (beat + 1) % 2, wings), put('frame', 7 + floor(beat / 2), wings),
            LINK.set(V.obj_i + 7), LEAD.set(V.obj_i), LEAD_TURNING.set(get('state').eq(TURN)),
            repeat(7, [call('mhz_badnik_tail_link'), LEAD.set(LINK), LINK.change(-1)]),
        ]),
    ]


# a link climbs past its turning lead a pixel a tick, then hangs from the lead's other side
def _tail_link():
    y, side = get('y', LINK), get('vy', LINK)
    lead_y = 0 - floor(0 - get('y', LEAD))
    hung = lead_y + side * get('subtype', LINK)
    return [
        PHASE.set(get('state', LINK)),
        when(PHASE < CLIMB, [put('y', hung, LINK)]),
        when(PHASE.eq(DELAY), [
            put('timer', get('timer', LINK) - 1, LINK),
            when(get('timer', LINK) < 0, [put('state', FOLLOW, LINK), put('vx', 2, LINK)]),
        ], else_=_sway(LINK)),
        when(PHASE.eq(FOLLOW) & LEAD_TURNING, [put('state', CLIMB, LINK)]),
        when(PHASE.eq(CLIMB), [put('y', y - side, LINK), when(y.eq(lead_y), [
            put('state', WAIT, LINK), put('vy', 0 - side, LINK),
        ])]),
        when(PHASE.eq(WAIT) & ~((hung - y) * side > 0), [
            put('state', FOLLOW, LINK), put('y', hung, LINK),
            put('frame', get('frame', LINK) + 16 - 32 * (get('frame', LINK) > 16), LINK),
        ]),
        LEAD_TURNING.set(get('state', LINK) > FOLLOW),
    ]


def _break_dragonfly(*, bird=False):
    return [LINK.set(1), repeat(9, [put('active', 0, V.obj_i + LINK), LINK.change(1)]),
            bird_defeat() if bird else call('s3k_object_defeat')]


# ---- the slotted badniks ----

# SetUp_ObjAttributesSlotted drops a badnik for good when every art slot is taken
def _take_slot(kind, count, slots, state):
    # the arrow already has a row even when the cluckoid can't get a slot
    discard = [put('active', 0, V.obj_i + i) for i in range(GROUPS[kind])]
    return [when(count < slots, [
        count.change(1), put('range', 1), put('is_target', 1), put('state', state),
    ], else_=discard)]


def _free_slot(count):
    return [when(get('range').eq(1), [put('range', 0), count.change(-1)])]


# Chase_Object stops only when both distances are zero
def _chase(speed, distance, toward):
    faster = get(speed) + toward * (2 * (distance > 0) - 1) / 64
    return when(~distance.eq(0) & ~(abs_(faster) > 1), [put(speed, faster)])


def _butterdroid():
    k = get('timer')
    return [
        *_woken(BUTTERDROID),
        when(PHASE.eq(SETUP), _take_slot(BUTTERDROID, V.mhz_badnik_butterdroids, BUTTERDROID_SLOTS, CHASE)),
        when(PHASE.eq(CHASE), [
            *_face_nearest(),
            when(NEAR_X.eq(0) & NEAR_Y.eq(0), [put('vx', 0), put('vy', 0)],
                 else_=[_chase('vx', NEAR_X, 1), _chase('vy', NEAR_Y, -1)]),
            *_move(), put('timer', (k + 1) % 64), put('frame', 4 - abs_(floor((k + 7) / 8) % 8 - 4)),
        ]),
    ]


def _blow_back(rec, down, chars, present=None):
    away = 2 * (NEAR_X > 0) - 1
    ducking = all_(rec.grounded, rec.ground_speed.eq(0), ~rec.rolling, down)
    faced = ((get('flip') > 0) & ~(NEAR_X > 0)) | ((get('flip') < 0) & (NEAR_X > 0))
    pushed = all_(~ducking, rec.spin_charge.eq(0), ~rec.obj_controlled, ~rec.obj_boss_controlled, rec.s3k_dead.eq(0),
                  V.s3k_ring_hold.eq(0), V.s3k_transition_lock.eq(0), rec.s3k_player_hold.eq(0),
                  abs_(NEAR_X) < 256, abs_(NEAR_Y) < 64, faced)
    blow = [
        NEAR_X.set(floor(rec.player_x) - floor(get('x'))), NEAR_Y.set(_below(rec, chars)),
        when(pushed, [rec.player_x.change(away * (16 - floor(abs_(NEAR_X) / 16)))]),
    ]
    return blow if present is None else [when(present, blow)]


def _breathe(c):
    chars, frames, k = characters_live(c['view']), L.mhz_badnik_breath, get('timer')
    partner = _blow_back(P2, V.s3k_cpu_held_down, chars, _partner()) if chars else []
    return [
        when(~(frames[k + 1] < 7), [
            when(frames[k + 1].eq(7) & ~frames[k].eq(7), [broadcast('sfx_enemy_breath')]),
            *_blow_back(P1, held('down'), chars), *partner,
            when((V.stage_ticks % 8).eq(0), [call('mhz_badnik_blow_leaf')]),
        ]),
        put('timer', k + 1),
        when(k < frames.length, [put('frame', frames[k + 1])], else_=[put('state', RECOVER), put('timer', 97)]),
    ]


def _cluckoid():
    return [
        *_woken(CLUCKOID),
        when(PHASE.eq(SETUP), _take_slot(CLUCKOID, V.mhz_badnik_cluckoids, CLUCKOID_SLOTS, READY)),
        when(PHASE.eq(READY), [call('mhz_badnik_nearest'), when((abs_(NEAR_X) < 128) & (abs_(NEAR_Y) < 64), [
            put('state', BREATH), put('timer', 0),
        ])]),
        when(PHASE.eq(BREATH), [call('mhz_badnik_breathe')]),
        when(PHASE.eq(RECOVER), _count_down(READY, put('frame', 0))),
    ]


# sub_8E2EA takes its random high word from the seed before Random_Number steps it
def _blow_leaf(c):
    high, pair = V.mhz_badnik_step, V.mhz_badnik_depth
    word, side = V.s3k_rng_word, 0 - get('flip')
    return [
        high.set(floor(V.s3k_rng_seed / 65536)), when((V.s3k_rng_seed % 65536).eq(0), [high.set(0x2A6D)]),
        call('s3k_random_number'), pair.set(get('subtype') * 8 + floor(word / 4) % 8 + 1),
        when(L.mhz_badnik_leaf_y[pair] > 0, _spawn(c, LEAF, LEAF_ROWS, BORN, {
            'x': get('x') + side * L.mhz_badnik_leaf_x[pair], 'y': get('y') - L.mhz_badnik_leaf_y[pair],
            'flip': side, 'vx': side * (6 + floor(word / 2) % 4), 'vy': 1.5 + floor(high / 2) % 4 / 2,
            'range': side / -8, 'subtype': 4 * (high > 32767), 'frame': 4 * (high > 32767), 'origin_x': 0,
            'visible': add(0, ~V.opt_detail),
        })),
    ]


def _flutter():
    k = get('timer')
    return [
        when((k % 8).eq(0), [put('frame', get('subtype') + (floor(k / 8) + 1) % 2 + 2 * (get('vx') < 0))]),
        put('timer', (k + 1) % 16),
    ]


def _leaf(c):
    slower, sinking = get('vx') + get('range'), get('vy') - 1 / 32
    blowing, rising = abs_(slower) > 0.5, sinking > -0.5
    # the sine table drops its fraction toward zero
    angle = get('origin_x')
    wave = floor(abs_(sin(angle * 360 / 256)) * 256) * (1 - 2 * (angle > 127)) / 256
    return [when(~on_screen(c, 8, 8), [put('active', 0)], else_=[
        put('visible', add(0, ~V.opt_detail)),
        PHASE.set(get('state')),
        when(PHASE.eq(BORN), [put('state', BLOW)]),
        when(PHASE.eq(BLOW), [
            when(~blowing & ~rising, [put('state', DRIFT)]),
            when(blowing, [put('vx', slower)]), when(rising, [put('vy', sinking)]), *_flutter(), *_move(),
        ]),
        when(PHASE.eq(DRIFT), [
            put('vx', wave), put('origin_x', (angle + 4) % 256), *_move(), put('vy', get('vy') - 2 / 256), *_flutter(),
        ]),
    ])]


# ---- hooks ----

STEPS = {BURROW: 'burrow', MOLE: 'mole', MUSHMEANIE: 'mushmeanie', CAP: 'cap', DRAGONFLY: 'dragonfly',
         BUTTERDROID: 'butterdroid', CLUCKOID: 'cluckoid'}


def _row_each(c):
    return [c['onKind'](kind, [call('mhz_badnik_' + name)]) for kind, name in STEPS.items()]


# carriers move before their riders. free shots wait for both players' contact passes
def _after_window(c):
    def tick(kind, count, step):
        ready = get('active').eq(1)
        if kind == SHOT:
            ready = ready & (get('state').eq(CARRY) | get('state').eq(LOOSE))
        return [V.obj_i.set(_first_row(c, kind)), repeat(count, [
            when(ready, [call(step)]), V.obj_i.change(1),
        ])]

    leaves = [when(V.s3k_act.eq(2), tick(LEAF, LEAF_ROWS, 'mhz_badnik_leaf'))] if c['live'](CLUCKOID) else []
    partner = [when(~_partner(), _drop_partner(c))] if characters_live(c['view']) else []
    return [*tick(SHOT, SHOT_ROWS, 'mhz_badnik_shot'), *leaves, *partner]


def _slotted_defeat(kind, *, bird=False):
    count = V.mhz_badnik_butterdroids if kind == BUTTERDROID else V.mhz_badnik_cluckoids
    return [*_free_slot(count), put('active', 0, V.obj_i + 1) if kind == CLUCKOID else [],
            bird_defeat() if bird else call('s3k_object_defeat')]


def bird_targets(_c):
    live = all_(get('state') > SETUP, get('visible').eq(1), get('is_target').eq(1), get('enemy').eq(1))
    return {
        MUSHMEANIE: {'vulnerable': live, 'hit': _hit_mushmeanie(bird=True)},
        DRAGONFLY: {'vulnerable': live, 'hit': _break_dragonfly(bird=True)},
        **{kind: {'vulnerable': live, 'hit': _slotted_defeat(kind, bird=True)} for kind in (BUTTERDROID, CLUCKOID)},
    }


def _contact(c):
    def badnik(kind, size, defeat):
        return c['onKind'](kind, [when((get('state') > SETUP) & (touch(size, size) | hit_request()), [
            when(c['attacking'](), defeat, else_=damage()),
        ])])

    link_live = get('active', get('parent')).eq(1) & (get('state', get('parent')) > SETUP)
    return [
        badnik(MOLE, 8, [call('s3k_object_defeat')]),
        c['onKind'](MUSHMEANIE, [when(all_(get('state') > SETUP, get('cooldown').eq(0), touch(8, 8) | hit_request()), [
            when(c['attacking'](), _hit_mushmeanie(), else_=damage()),
        ])]),
        badnik(DRAGONFLY, 8, _break_dragonfly()),
        c['onKind'](TAIL, [when(link_live & touch(4, 4), damage())]),
        badnik(BUTTERDROID, 8, _slotted_defeat(BUTTERDROID)),
        badnik(CLUCKOID, 12, _slotted_defeat(CLUCKOID)),
        c['onKind'](SHOT, [_touch_shot(c)]),
    ]


def _home(c):
    def on(kinds, blocks):
        kinds = [kind for kind in kinds if c['live'](kind)]
        return when(c['rowIs'](*kinds), blocks) if kinds else []

    return [
        on(ENEMIES, [put('is_target', 0)]), on([MOLE], [put('visible', 0)]),
        on([MOUND, MUSHMEANIE, CAP, *FRONT], [put('visible', 1)]), on([MUSHMEANIE], [put('range', 0)]),
        on([BUTTERDROID], _free_slot(V.mhz_badnik_butterdroids)), on([CLUCKOID], _free_slot(V.mhz_badnik_cluckoids)),
    ]


def _reset(c):
    return [V.mhz_badnik_butterdroids.set(0), V.mhz_badnik_cluckoids.set(0), *_drop_partner(c)]


# a checkpoint brings back every group that still has its first row, a burrow's lost mole included
def _respawn(c):
    pools = [kind for kind in (SHOT, LEAF) if c['live'](kind)]
    return [
        *_drop_partner(c), V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
            *(when(get('active').eq(1) & c['rowIs'](kind), [GROUP.set(count), call('mhz_badnik_send_home')])
              for kind, count in GROUPS.items() if c['live'](kind)),
            when(c['rowIs'](*pools), [call('s3k_object_home')]) if pools else [], V.obj_i.change(1),
        ]),
    ]


def _shared_procedures(c):
    return [
        procedure('mhz_badnik_send_home', _send_home(), label='send badnik group home'),
        procedure('mhz_badnik_wake', _wake(c), label='wake or put away badnik',
                  comment='A badnik wakes when the original 320 by 224 screen would show it. One that wanders too far '
                          'goes home, and stays hidden while its home is still on screen.'),
        procedure('mhz_badnik_nearest', _nearest(c), label='find nearest player',
                  comment='Distances run right and down from the badnik. Tails counts only when strictly closer.'),
        procedure('mhz_badnik_fall', [*_move(), put('vy', get('vy') - LIGHT_GRAVITY)], label='move, then fall faster'),
        procedure('mhz_badnik_measure_wall', _measure_wall(), label='measure wall ahead',
                  comment='Reach is how far ahead to feel, below 0 for left. A distance below 0 is inside the wall.'),
        procedure('mhz_badnik_measure_floor', _measure_floor(), label='measure floor below',
                  comment='Reach is how far down the feet are. A distance of 0 or less is on or inside the floor.'),
    ]


def _shot_procedures(c):
    return [
        procedure('mhz_badnik_throw', _spawn(c, SHOT, SHOT_ROWS, BORN, {
            'x': get('x') - 14 * get('flip'), 'y': get('y') + 12, 'frame': 5,
        }), label='throw a mushroom'),
        procedure('mhz_badnik_release_shots', _release_shots(c), label='advance thrown mushrooms',
                  comment='After both players check for hits, move flying mushrooms once. '
                          'New throws pick a path after pollen and stay at the launch point for this tick.'),
        procedure('mhz_badnik_shot_floor', [_land(8, _shot_landed())], label='bounce mushroom on floor'),
        procedure('mhz_badnik_shot', _shot(c), label='move thrown mushroom',
                  comment='Half fly straight and knock a player away. The rest arc and carry off a player.'),
        procedure('mhz_badnik_shot_hold', _check_hold(c), label='check the mushroom hold'),
        procedure('mhz_badnik_shot_ride', carried_tick([*_tumble(c), call('s3k_path_tick')]),
                  label='ride the thrown mushroom'),
    ]


def _procedures(c):
    steps = {
        BURROW: ('watch burrow', _burrow), MOLE: ('rise, throw and sink', _mole),
        MUSHMEANIE: ('hop toward player', _mushmeanie), CAP: ('move mushroom cap', lambda: _cap(c)),
        DRAGONFLY: ('fly up and down', lambda: _dragonfly(c)), BUTTERDROID: ('chase nearest player', _butterdroid),
        CLUCKOID: ('watch and breathe', _cluckoid),
    }
    procedures = _shared_procedures(c)
    if c['live'](DRAGONFLY):
        procedures.append(procedure('mhz_badnik_tail_link', _tail_link(), label='swing tail link',
                                    comment='Links start two ticks apart. When the one ahead turns, each climbs '
                                            'past it and hangs from its other side.'))
    if c['live'](CLUCKOID):
        procedures.extend([
            procedure('mhz_badnik_blow_leaf', _blow_leaf(c), label='blow a leaf'),
            procedure('mhz_badnik_breathe', _breathe(c), label='blow players away',
                      comment='Closer players move farther. Ducking or charging a spin dash holds them still.'),
            procedure('mhz_badnik_leaf', _leaf(c), label='move blown leaf'),
        ])
    return [*procedures, *_shot_procedures(c), *(
        procedure('mhz_badnik_' + STEPS[kind], body(), label=label)
        for kind, (label, body) in steps.items() if c['live'](kind)
    )]


game = {'sidekickMove': sidekick_move, 'afterPlayers': lambda _c: [call('mhz_badnik_release_shots')]}
family = {
    'kinds': KINDS, 'enemies': ENEMIES, 'invisible': [BURROW, DRAGONFLY], 'solidKinds': [BURROW],
    'initRow': _init, 'childRows': _children, 'rowEach': _row_each, 'afterWindow': _after_window,
    'enemyContact': _contact, 'afterContacts': _keep_tumbling, 'afterContactsP2': _keep_tumbling,
    'homeResets': _home, 'resetTail': _reset, 'respawnTail': _respawn,
    'declarationsAfterSprings': _declarations, 'proceduresAfterEffects': _procedures,
}
