# zones/angel-island/objects/common.py
# the helpers every angel island family shares beside engine/objects/rows.py's: defeat calls, floor probes, row lookups & the piece pool

from engine.core.tables import read_table
import struct
from pathlib import Path

from engine.core.blocks import V, add, call, list_, repeat, scalar, sub, until, when
from engine.objects.rows import abs_, all_, get, put
from engine.objects.terrain import object_sensor
from zones.angel_island.manifest import manifest

ROOT = Path(__file__).resolve().parents[3]


# an enemy defeat w/ its explosion, score & chain (engine/objects/runtime.py s3k_object_defeat)
def defeat():
    return [call('s3k_object_defeat')]


# ObjCheckFloorDist(2) at (x, y): the engine's downward ray on the main path, whichever path sonic is on; found & distance
# come back in s3k_sensor_found & s3k_sensor_distance (positive down to the floor), within 16 px either way
def floor_distance(x, y):
    return [
        V.s3k_sensor_x.set(x), V.s3k_sensor_y.set(y), V.s3k_sensor_direction.set(0), V.s3k_sensor_mask.set(1),
        V.s3k_sensor_min.set(-16), V.s3k_sensor_max.set(16), object_sensor(),
    ]


# the 1-based row numbers of one kind, in row order
def rows_of(c, kind):
    return [i + 1 for i, row in enumerate(c['rows']) if row['kind'] == kind]


# Level_frame_counter as an object reads it: LevelLoop adds 1 before Process_Sprites, but game.py's play tick adds 1 to
# stage_ticks after objects_motion & object_contacts, so tick n's objects see n - 1 where the source's see n. the
# render-time clocks (game.py worldSync) read stage_ticks itself
def level_frame():
    return V.stage_ticks + 1


# SineTable (Levels/Misc/sine.bin): GetSineCosine's 256 sines plus the 64-entry cosine tail, 8.8 (+-256); read from act
# 1's decoded copy (tools/media/decode-level.py tables), which the build's input closure hashes, not the skdisasm checkout
SINE = list(struct.unpack('>320h', (ROOT / manifest['decoded'] / 'act1' / 'Levels' / 'Misc' / 'sine.bin').read_bytes()[:640]))
# the one SINE list the families read (sinB/cosB index it from 1); traversal b declares it in every build
SINE_LIST = 'aiz_sine'


def sine_declaration():
    return list_(SINE_LIST, SINE)


# the aiz-piece pool's states (objects.py POOL_LAYOUT) & the half box each leaves the screen by, by owner: traversal a
# & b, the fire breath (boss.py; its boxless pieces end in its own piece pass), then act2_ship.py & act2_boss.py
# detail: zones/angel-island/docs/NOTES.md#PIECE_STATE
PIECE_STATE = {
    'collapse-fragment': 0, 'cork-fragment': 1, 'rock-debris': 2, 'explosion': 3, 'cork-parent': 4,
    'boss-craft': 5, 'bomb-rise': 6, 'bomb-fall': 7, 'launch-flash': 8, 'bomb-explosion': 9, 'boss-flame': 10,
    'flame-explosion': 11, 'ground-flame': 12, 'boss-debris': 13,
    'ship-explosion': 14,
    'end-flame': 15, 'end-fireball': 16, 'end-trail': 17, 'end-splash': 18, 'end-splash-rise': 19, 'end-debris': 20,
    'end-arm': 21, 'end-arm-back': 22,
    # the fire's unseen transition floor (kinds/act1_story.py)
    'transition-floor': 23,
    # the act 2 ending's capsule pieces (kinds/act2_events.py)
    'capsule-piece': 30,
}
# word_69056's box (Obj_FlickerMove deletes the debris off screen); the craft fly in from off screen & go w/ the
# encounter (Child_Draw_Sprite2); the end boss's debris (word_69D12) & arms flicker off too, as
# do the capsule's pieces (ObjDat3_86B44)
PIECE_BOX = read_table('zones/angel-island/assets/tables/objects-common.json', 'PIECE_BOX', dict, 10)
# the scalars the pool shares: one cursor for every family, so two families never take the same slot, & the ticks a
# piece may still fly, which keeps an empty pool to one test
# a pool row's values before any piece takes it (objects.py pools)
PIECE_ROW = {'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'frame': 0, 'width': 8, 'top': 8}


def piece_declarations():
    return [scalar(id) for id in ['aiz_piece_slot', 'aiz_piece_next', 'aiz_piece_live']]


def piece_reset():
    return [V.aiz_piece_next.set(0), V.aiz_piece_live.set(0)]


# one piece from the aiz-piece pool (a ring: the oldest is reused, but for a live boss craft), in scratch coords w/
# px/tick speeds (vy up) & gravity off vy; it waits hold ticks (visible 0 keeps it unseen), step moves it once now
# (spawned after this tick's pool tick). lifetime None takes the default; the keyword signature stays for its callers
def spawn_piece(c, *, state, x, y, frame=0, vx=0, vy=0, gravity=0, hold=0, flip=1, visible=1, step=False, lifetime=None):  # noqa: PLR0913
    lifetime = 600 if lifetime is None else lifetime
    pool = rows_of(c, 'aiz-piece')
    if not pool:
        return []

    def at(name, value):
        return put(name, value, V.aiz_piece_slot)

    # the explicit forms, as either operand may be a literal
    placed = [at('x', add(x, vx)), at('y', add(y, vy)), at('vy', sub(vy, gravity))] if step else [at('x', x), at('y', y), at('vy', vy)]
    take = [V.aiz_piece_slot.set(pool[0] + V.aiz_piece_next), V.aiz_piece_next.set((V.aiz_piece_next + 1) % len(pool))]
    # loc_68E8C flies each of the encounter's six craft until its parent's delete, so the ring steps over a live one
    # (a build w/o act 1 has no craft)
    craft = all_(get('active', V.aiz_piece_slot).eq(1), get('state', V.aiz_piece_slot).eq(PIECE_STATE['boss-craft']))
    return [
        *take, until(~craft, take) if c['has'](1) else [],
        at('state', state), at('frame', frame), at('flip', flip), at('range', gravity), at('timer', hold),
        at('cooldown', 0), at('vx', vx), at('visible', visible),
        placed,
        at('active', 1), when(V.aiz_piece_live < lifetime, [V.aiz_piece_live.set(lifetime)]),
    ]


# the pool's one motion, after the families' state animations (afterWindow order): a held piece counts its hold down; a
# moving one runs MoveSprite (position by the old speed, then gravity) and is deleted once its box leaves the view
def piece_tick(c):
    pool = rows_of(c, 'aiz-piece')
    if not pool:
        return []
    view, wdy = c['view'], c['wdy']

    def off(w, h):
        return ~all_(
            abs_(get('x') - V.camera_x) < view['halfWidth'] + w,
            abs_(wdy(get('y') - V.camera_y)) < view['height'] / 2 + h,
        )

    moving = [
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - get('range')),
        *[when(all_(get('state').eq(state), off(w, h)), [put('active', 0)]) for state, (w, h) in PIECE_BOX.items()],
    ]
    return when(V.aiz_piece_live > 0, [
        V.aiz_piece_live.change(-1),
        V.obj_i.set(pool[0]), repeat(len(pool), [
            when(get('active').eq(1), [when(get('timer') > 0, [put('timer', get('timer') - 1)], else_=moving)]),
            V.obj_i.change(1),
        ]),
    ])
