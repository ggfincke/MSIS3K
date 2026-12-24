# zones/launch-base/events/act1_story.py
# robotnik's approach w/ the miniboss box, its camera gates and the tower collapse trigger

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.animate import cx, cy
from engine.core.blocks import L, V, call, floor, procedure, scalar, when
from engine.player.characters import characters_live
from engine.objects.rows import abs_, all_, damage, get, put, touch
from engine.player.physics import boss_rebound
from zones.launch_base.bosses.miniboss import carried_box


def can_arm_ship():
    x, y = V.camera_native_x, V.camera_native_y
    left, right, top, bottom = read_table('zones/launch-base/assets/tables/events-act1_story.json', 'SHIP_BOX', tuple, 4)
    return all_(~V.s3k_char.eq(2), ~(floor(x) < cx(left)), ~(floor(x) > cx(right)),
                ~(floor(0 - y) < -cy(top)), ~(floor(0 - y) > -cy(bottom)))


def ship_starts_rising(ship_x, ship_y):
    px, py = floor(V.player_x), floor(0 - V.player_y)
    sx, sy = floor(ship_x), floor(0 - ship_y)
    return ~(py > sy) | all_(abs_(px - sx) < 0x70, abs_(py - sy) < 0x60, V.grounded)


def can_collapse():
    return all_(~(floor(V.camera_native_x) < cx(0x3B40)), ~(floor(0 - V.player_y) < 0x1C0), V.grounded)


SHIP = 'lbz1-robotnik'
WAIT, HOVER, RISE, TOWER, COLLAPSE, ARENA, LIFT, DEPART, FLY, GONE = range(10)
PHASE = V.lbz_ship_previous


def _init_row(row, placement, act, **_):
    if row['kind'] == SHIP:
        row.update(active=0, visible=0, frame=10)


def _children(row, placement, act, *, rows, **_):
    if row['kind'] == SHIP:
        parent = len(rows)
        for part, frame in ((1, 0), (2, 6)):
            rows.append({**row, 'parent': parent, 'source': -1, 'subtype': part, 'frame': frame})


def _ship_row(c):
    return next((n for n, row in enumerate(c['rows'], 1) if row['kind'] == SHIP and not row['subtype']), None)


def _bob():
    speed, direction = get('vy'), get('range')
    return [put('vy', speed + direction / 16),
            when(~(speed < 0.75) | ~(speed > -0.75), [put('range', 0 - direction),
                                                       put('vy', speed + get('range') / 16)]),
            put('y', get('y') + speed)]


def _approach(c):
    close = abs_(floor(V.player_x) - floor(get('x'))) < 0x60
    if characters_live(c['view']):
        close = close | ((V.s3k_sidekick > 0) & (abs_(floor(V.s3k_p2_player_x) - floor(get('x'))) < 0x60))
    return [when(V.camera_native_x < cx(0x3E50), [V.s3k_cam_min_x.set(floor(V.camera_native_x))]),
            when(close, [put('state', LIFT), put('vy', 4)], else_=_bob())]


def _carry(c):
    x, y, state = get('x'), get('y'), get('state')
    native_y = floor(0 - y)
    # MoveSprite2 keeps the fractional word even when the script replaces the integer height
    snap_y = 0 - (0 - y - native_y)
    tower_x, tower_y = read_table('zones/launch-base/assets/tables/events-act1_story.json', 'TOWER_AT', tuple, 2)
    activate = [put('active', 1), put('visible', 1), put('state', HOVER),
                put('vy', -0.75), put('range', 1), V.s3k_cam_min_x.set(cx(0x3820)),
                V.s3k_cam_max_x.set(cx(0x3AE8))]
    return [
        when(PHASE.eq(WAIT) & can_arm_ship(), activate),
        when(PHASE.eq(HOVER), [when(ship_starts_rising(x, y), [put('state', RISE), put('vy', 4)], else_=_bob())]),
        when(PHASE.eq(RISE), [when(native_y < 0x300, [
            put('state', TOWER), put('flip', -1), put('x', tower_x), put('y', snap_y - tower_y),
            put('vy', -0.75), put('range', 1),
        ], else_=[put('y', y + 4)])]),
        when(PHASE.eq(TOWER) & can_collapse(), [V.lbz_fg_signal.set(-256), put('state', COLLAPSE)]),
        when(PHASE.eq(COLLAPSE) & V.lbz_fg_signal.eq(0), [put('state', ARENA), put('vx', 0)]),
        when(PHASE.eq(ARENA), _approach(c)),
        when(PHASE.eq(LIFT), [when(native_y > 0x12C, [put('y', y + 4)], else_=[
            put('y', snap_y - 0x12C), put('state', DEPART), put('vy', -2),
            carried_box(floor(x), -0x160, release=True),
        ])]),
        when((state > WAIT) & (state < DEPART), [carried_box(floor(x), 0 - floor(0 - y) - 0x34)]),
    ]


def _departure():
    y = get('y')
    return [
        when((PHASE > COLLAPSE) & ~(get('vx') < 0), [
            put('vx', get('vx') + 0.25), V.s3k_cam_max_x.change(floor(get('vx'))),
            when(~(V.s3k_cam_max_x < cx(0x3EA0)), [V.s3k_cam_max_x.set(cx(0x3EA0)), put('vx', -1)]),
        ]),
        when(PHASE.eq(DEPART) | PHASE.eq(FLY), [
            put('x', get('x') + 2), put('y', y + get('vy')),
            when(PHASE.eq(DEPART) & ~(floor(0 - y) < 0x1B8), [put('state', FLY), put('vy', 0)]),
            when(PHASE.eq(FLY) & (floor(get('x') / 128) - floor((V.camera_native_x - cx(128)) / 128) > 5),
                 [put('state', GONE), put('active', 0), put('visible', 0)]),
        ]),
    ]


def _parts(c, row):
    x, y, state = floor(get('x', row)), 0 - floor(0 - get('y', row)), get('state', row)
    shown = (state > WAIT) & (state < GONE)
    face = floor(get('timer', row) / 6) % 2
    flame = shown & ~(state < DEPART)
    def refresh_slot(part):
        slot = L.obj_slots.index_of(part)
        return [when(slot > 0, [L.obj_slots.remove(slot)]),
                when(all_(get('visible', part).eq(1), abs_(get('x', part) - V.camera_x) < c['view']['halfWidth'] + 80,
                          abs_(get('y', part) - V.camera_y) < c['view']['height'] / 2 + 70), [L.obj_slots.append(part)])]
    return [
        put('x', x, row + 1), put('y', y + 28, row + 1), put('flip', get('flip', row), row + 1),
        put('frame', face, row + 1), when(get('cooldown', row) > 0, [put('frame', 2, row + 1)]),
        put('timer', (get('timer', row) + 1) % 12, row),
        put('visible', shown, row + 1), put('active', shown, row + 1),
        put('x', x - 30, row + 2), put('y', y, row + 2), put('flip', -1, row + 2),
        put('active', flame, row + 2), put('visible', flame & (V.stage_ticks % 2).eq(0), row + 2),
        *refresh_slot(row + 2), *refresh_slot(row), *refresh_slot(row + 1),
    ]


def _ship_tick(c):
    row = _ship_row(c)
    if row is None:
        return []
    return [procedure('lbz_fly_box', [
        V.obj_i.set(row), PHASE.set(get('state')), *_carry(c), *_departure(),
        when((get('state') > WAIT) & (PHASE < GONE), _parts(c, row)),
    ], label='deliver the miniboss box')]


def _ship_contact(c):
    return c['onKind'](SHIP, [when(all_(get('subtype').eq(0), get('cooldown').eq(0), touch(24, 24)), [
        when(c['attacking'](), [*boss_rebound(), put('cooldown', 32)], else_=damage()),
    ])])


def _reset_ship(c):
    row = _ship_row(c)
    if row is None:
        return []
    return [[V.obj_i.set(n), call('s3k_object_home')] for n in range(row, row + 3)]


NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {}
family = {
    'kinds': {195: SHIP}, 'initRow': _init_row, 'childRows': _children,
    'declarationsAfterSprings': lambda c: [scalar('lbz_ship_previous')] if _ship_row(c) else [],
    'proceduresAfterContacts': _ship_tick, 'enemyContact': _ship_contact,
    'afterWindow': lambda c: for_act(c['acts'], 1, [
        when(V.mode.eq('play') & V.s3k_dead.eq(0), [call('lbz_fly_box')]),
    ]) if _ship_row(c) else [],
    'retained': lambda row, rows: row['kind'] == SHIP, 'respawnTail': _reset_ship,
    'homeResets': lambda c: when(c['rowIs'](SHIP), [put('active', 0), put('visible', 0)]) if _ship_row(c) else [],
}
