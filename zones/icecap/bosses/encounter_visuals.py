# zones/icecap/bosses/encounter_visuals.py
# draw the end boss's pilot, telescoping arm, rider deck and breaking hull

from engine.core.tables import read_table
from engine.core.animate import flicker
from engine.core.blocks import V, floor, when
from engine.player.characters import CHAR, characters_live
from engine.objects.rows import all_, get, put

BODY, ARM, DEBRIS, ESCAPE = 'icz-end-boss', 'icz-end-boss-arm', 'icz-end-boss-debris', 'icz-escape-ship'
ROW, DECK = V.icz_arena_row, V.icz_capsule_row
# ChildObjDat_7236C offsets and Set_IndexedVelocity entries at $34, in world coordinates
HULL_FRAGMENTS = read_table('zones/icecap/assets/tables/bosses-encounter_visuals.json', 'HULL_FRAGMENTS', list, 3)


def tail_rows(c):
    for index, row in enumerate(c['rows'], 1):
        if row['kind'] == BODY:
            child = {**row, 'parent': index, 'source': -1, 'active': 0, 'visible': 0, 'enemy': 0, 'frame': 0}
            return [{**child, 'kind': ARM}, {**child, 'kind': ESCAPE}, *[
                {**child, 'kind': DEBRIS, 'subtype': frame, 'frame': frame}
                for frame in range(len(HULL_FRAGMENTS))
            ]]
    return []


def _rows(c, kind):
    return [index for index, row in enumerate(c['rows'], 1) if row['kind'] == kind]


def reset(c):
    return [[put('active', 0, slot), put('visible', 0, slot), put('state', 0, slot)]
            for kind in (ARM, DEBRIS, ESCAPE) for slot in _rows(c, kind)]


def rear_pass(c, row):
    if not c['live'](BODY):
        return 0
    return get('kind', row).eq(ARM) | (row.eq(DECK) & (get('frame', row) > 1))


def _flash(c):
    return all_(~V.opt_flash, get('cooldown', ROW) > 0, flicker(c['view'], get('cooldown', ROW)).eq(0))


def _pilot(c):
    return V.s3k_char.eq(CHAR['knuckles']) if characters_live(c['view']) else 0


def sync_body(c):
    arms = _rows(c, ARM)
    if not arms:
        return []
    arm = arms[0]
    pilot = _pilot(c)
    base = 10 * pilot + 5 * (V.obj_boss_hp < 3)
    idle = floor(V.icz_boss_clock / (6 + 10 * pilot)) % 2
    return [when(all_(ROW > 0, V.icz_arena_final, get('active', ROW).eq(1)), [
        put('flip', 0 - V.icz_arena_direction, ROW),
        when(V.obj_boss_defeated, [put('frame', base + 4, ROW)], else_=[
            when(get('cooldown', ROW) > 0, [put('frame', base + 2 + _flash(c), ROW)],
                 else_=[put('frame', base + idle, ROW)]),
        ]),
        when(all_(V.obj_boss_hp > 2, DECK > 0, get('is_solid', DECK).eq(1)), [
            put('frame', 2 + _flash(c), DECK), put('frame', 1 * _flash(c), arm),
        ], else_=[when(get('active', arm), [put('active', 0, arm), put('visible', 0, arm)])]),
    ])]


def _deck_and_arm(arm):
    travel = get('range', arm)
    offset, previous = V.icz_deck_offset, get('timer', arm)
    # loc_71F10 moves the inner arm for 37 ticks of the deck's 67-tick stroke
    return when(all_(DECK > 0, get('is_solid', DECK).eq(1), V.obj_boss_hp > 2, ~V.obj_boss_defeated), [
        when(get('active', arm).eq(0), [put('active', 1, arm), put('range', 0, arm), put('timer', 45, arm)]),
        put('range', travel + ((offset > previous) & (travel < 37)) - ((offset < previous) & (travel > 0)), arm),
        put('timer', offset, arm), put('flip', get('flip', ROW), arm),
        put('x', get('x', ROW), arm), put('y', get('y', ROW) - 11 - travel, arm),
        put('visible', 1, arm), put('flip', get('flip', ROW), DECK), put('visible', 1, DECK),
    ])


def move_fragment(c, slot):
    # Obj_FlickerMove uses the previous vertical velocity, then adds $38 of gravity
    return when(get('active', slot), [
        put('x', get('x', slot) + get('vx', slot), slot), put('y', get('y', slot) + get('vy', slot), slot),
        put('vy', get('vy', slot) - 56 / 256, slot),
        put('visible', 1 * (V.opt_flash | flicker(c['view'], V.stage_ticks).eq(0)), slot),
        when(get('y', slot) < V.camera_y - c['view']['height'] / 2 - 128, [put('active', 0, slot)]),
    ])


def _fragment(c, slot, offset, velocity):
    x, y = offset
    vx, vy = velocity
    facing = get('flip', ROW)
    # loc_71D80 breaks the hull when the defeated body yields to the rescue capsule
    spawn = all_(V.obj_boss_defeated, get('active', ROW).eq(0), get('state', slot).eq(0))
    return [
        when(spawn, [
            put('state', 1, slot), put('active', 1, slot), put('visible', 1, slot),
            put('x', get('x', ROW) + facing * x, slot), put('y', get('y', ROW) + y, slot),
            put('vx', vx * facing, slot), put('vy', vy, slot), put('flip', facing, slot),
        ], else_=[move_fragment(c, slot)]),
    ]


def _escape(c, slot):
    spawn = all_(V.obj_boss_defeated, get('active', ROW).eq(0), get('state', slot).eq(0))
    return when(spawn, [
        put('state', 1, slot), put('active', 1, slot), put('visible', 1, slot),
        put('x', get('x', ROW), slot), put('y', get('y', ROW), slot),
        put('frame', 2 * _pilot(c), slot), put('flip', get('flip', ROW), slot),
    ], else_=[when(get('active', slot), [
        when(get('state', slot).eq(1), [
            when(get('y', slot) < V.camera_y + c['view']['height'] / 2 - 64, [put('y', get('y', slot) + 1, slot)],
                 else_=[put('state', 2, slot), put('flip', -1, slot), put('timer', 257, slot)]),
        ], else_=[
            put('x', get('x', slot) + 3, slot), put('timer', get('timer', slot) - 1, slot),
            put('frame', 2 * _pilot(c) + (~V.opt_flash & flicker(c['view'], V.stage_ticks).eq(0)), slot),
            when(get('timer', slot).eq(0), [put('active', 0, slot)]),
        ]),
    ])])


def sync_body_and_deck(c):
    arms = _rows(c, ARM)
    if not arms:
        return []
    debris = [_fragment(c, slot, (x, y), (vx, vy))
              for slot, (x, y, vx, vy) in zip(_rows(c, DEBRIS), HULL_FRAGMENTS, strict=True)]
    return [*sync_body(c), when(all_(V.icz_arena_final, ROW > 0), [
        _deck_and_arm(arms[0]), _escape(c, _rows(c, ESCAPE)[0]), *debris,
    ])]
