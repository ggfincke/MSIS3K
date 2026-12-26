# zones/carnival-night/objects/barriers.py
# the barriers family: breakable walls & cork floors, and the pools their pieces fly from

from engine.core.tables import read_table
from engine.core.blocks import L, V, add, broadcast, floor, list_, repeat, scalar, when
from engine.player.characters import P2, characters_live
from engine.objects.kinds import zone_kinds
from engine.objects.rows import abs_, all_, get, put

# word_21A7A (sonic right of the wall) & word_21A9A (left): the wall's 8 pieces (frame 1), (x_vel, y_vel) in 8.8,
# source y down
WALL_RIGHT = read_table('zones/carnival-night/assets/tables/objects-barriers.json', 'WALL_RIGHT', list, 8)
WALL_LEFT = read_table('zones/carnival-night/assets/tables/objects-barriers.json', 'WALL_LEFT', list, 8)
# word_2A8E0: the cork floor's 16 pieces (engine/objects/kinds.py CORK_PIECES)
CORK = zone_kinds['cork-floor']['pieces']['cnz']
# the piece pools: each piece row draws its kind's piece costume by frame (intake_carriers.py), a ring of rows; the
# cork floor's light pool flies an overlay w/ each of its 12 pieces that show a cycling colour, 2 floors' worth as its
# piece pool holds
POOLS = [('breakable-wall-piece', 16), ('cork-floor-piece', 32), ('cork-floor-piece-light', 24)]
CORK_LIGHT = 'cork-floor-piece-light'
# loc_21692's $70 & loc_2A5F8's $18 a tick of gravity after the move
GRAVITY = {'breakable-wall-piece': 0x70 / 256, 'cork-floor-piece': 0x18 / 256, CORK_LIGHT: 0x18 / 256}
SCALARS = ['cnz_piece_k', 'cnz_wall_next', 'cnz_cork_next', 'cnz_cork_w', 'cnz_cork_light_next']
# the light banks' runs: palB 30 phases a tick, palC 16 every 3 ticks (intake_carriers.py LIGHT_BANKS)
LIGHT_BANK = {'b': 1, 'c': 2}


def pools(c=None):
    return [{'kind': kind, 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'frame': 0, 'width': 8, 'top': 8}
            for kind, count in POOLS for _ in range(count)]


def _rows_of(c, kind):
    return [i + 1 for i, row in enumerate(c['rows']) if row['kind'] == kind]


def _init_row(row, o, act=None, **_):
    kind = row['kind']
    # the cnz branch: Map_CNZSOZBreakableWall's frame subtype & $F, $10 by $20; range 1 breaks (frame 0), 0 never (frame
    # 2, loc_21818: knuckles only)
    if kind == 'breakable-wall':
        zone_kinds['breakable-wall']['init'](row, o, {'width': lambda frame: 0x10, 'top': 0x20})
        row['range'] = 1 if row['frame'] == 0 else 0
    # the cnz branch: Map_CNZCorkFloor at ArtTile_CNZPlatform, $20 by $20
    if kind == 'cork-floor':
        zone_kinds['cork-floor']['init'](row, o, {'width': 0x20, 'top': 0x20})


# frozen: the cork floor's light rows (its palB & palC colours, intake_carriers.py), drawn over it while it stands
def _child_rows(row, o, act, *, rows, **_):
    if row['kind'] == 'cork-floor':
        parent = len(rows)
        for k, suffix in enumerate(['b', 'c']):
            rows.append({**row, 'kind': 'cork-floor-light-' + suffix, 'parent': parent, 'subtype': k, 'frame': 0,
                         'width': 8, 'top': 8})


# the cork pieces' overlays from the catalog (intake_carriers.py): by piece, its first overlay frame (-1 none) & its bank
# (1 palB, 2 palC, 0 none)
def _cork_lights(c):
    listed = c['catalog']['objectRoles']['lights']['pieces'].get('cork-floor-piece', [])
    assert 2 * len(listed) == dict(POOLS)[CORK_LIGHT], 'the cork light pool holds 2 floors of lit pieces'
    first, bank = [-1] * len(CORK), [0] * len(CORK)
    for piece, suffix, frame in listed:
        first[piece], bank[piece] = frame, LIGHT_BANK[suffix]
    return first, bank


def _declarations_after_springs(c):
    live = c['live']
    return [
        *(scalar(id) for id in SCALARS),
        *([list_('cnz_wall_vx', [vx / 256 for vx, _ in WALL_RIGHT + WALL_LEFT]),
           list_('cnz_wall_vy', [-vy / 256 for _, vy in WALL_RIGHT + WALL_LEFT])] if live('breakable-wall') else []),
        *([list_('cnz_cork_vx', [vx / 256 for vx, _ in CORK]), list_('cnz_cork_vy', [-vy / 256 for _, vy in CORK]),
           list_('cnz_cork_light_first', _cork_lights(c)[0]), list_('cnz_cork_light_bank', _cork_lights(c)[1])]
          if live('cork-floor') else []),
    ]


def _reset_tail(c=None):
    return [V.cnz_wall_next.set(0), V.cnz_cork_next.set(0), V.cnz_cork_light_next.set(0)]


# a light overlay's frame: its first frame (state) plus its bank's (range) phase on the stage clock, as the floor's
# light rows (the render sees stage_ticks + 1)
def _light_frame(slot=None):
    palb = get('range', slot).eq(1)
    return (get('state', slot) + add(0, palb) * ((V.stage_ticks + 1) % 30)
            + add(0, ~palb) * (floor((V.stage_ticks + 1) / 3) % 16))


# one piece from kind's pool at (x, y), moved once on its spawn tick (BreakObjectToPieces' pieces run their MoveSprite2
# in the frame they are made, after the pool's tick here); the pool is a ring, so a burst past it reuses the oldest.
# origin is the piece's (x, y) & velocity its (vx, vy)
def _spawn(c, kind, cursor, frame, origin, velocity):
    x, y = origin
    vx, vy = velocity
    pool = _rows_of(c, kind)
    if not pool:
        return []
    slot = pool[0] + V[cursor]

    def at(name, value):
        return put(name, value, slot)

    return [
        at('x', x + vx), at('y', y + vy), at('vx', vx), at('vy', vy - GRAVITY[kind]), at('frame', frame), at('active', 1),
        V[cursor].set((V[cursor] + 1) % len(pool)),
    ]


# sub_2165A's break: the frame advances to its 8 pieces, which fly by the side sonic hit from (BreakObjectToPieces,
# sfx_Collapse); the wall itself is piece 0 & is gone for good (Delete_Current_Sprite keeps its respawn bit)
def _break_wall(c, row):
    side = 8 * add(0, ~(get('x', row) < V.player_x))
    return [
        V.cnz_piece_k.set(1),
        repeat(8, [
            *_spawn(c, 'breakable-wall-piece', 'cnz_wall_next', V.cnz_piece_k - 1, (get('x', row), get('y', row)),
                    (L.cnz_wall_vx[V.cnz_piece_k + side], L.cnz_wall_vy[V.cnz_piece_k + side])),
            V.cnz_piece_k.change(1),
        ]),
        put('active', 0, row), when(V.obj_standing.eq(row), [V.obj_standing.set(0)]), broadcast('sfx_collapse'),
    ]


# BreakObjectToPieces for the cork floor (zone_kinds['cork-floor']['contact']'s break_): its 16 pieces at once, the
# floor itself piece 0, gone for good; a piece showing a cycling colour flies w/ its overlay, which moves as it does
def _break_cork(c, row, *, sidekick=False):
    k = V.cnz_piece_k
    light = _rows_of(c, CORK_LIGHT)[0] + V.cnz_cork_light_next
    partner = (V.s3k_p1_obj_standing if sidekick else P2.obj_standing) if characters_live(c['view']) else None
    return [
        k.set(1),
        repeat(16, [
            *_spawn(c, 'cork-floor-piece', 'cnz_cork_next', k - 1, (get('x', row), get('y', row)),
                    (L.cnz_cork_vx[k], L.cnz_cork_vy[k])),
            when(L.cnz_cork_light_bank[k] > 0, [
                put('state', L.cnz_cork_light_first[k], light), put('range', L.cnz_cork_light_bank[k], light),
                *_spawn(c, CORK_LIGHT, 'cnz_cork_light_next', _light_frame(light),
                        (get('x', row), get('y', row)), (L.cnz_cork_vx[k], L.cnz_cork_vy[k])),
            ]),
            k.change(1),
        ]),
        put('active', 0, row), when(V.obj_standing.eq(row), [V.obj_standing.set(0)]),
        when(partner.eq(row), [partner.set(0)]) if partner is not None else [],
        broadcast('sfx_collapse'),
    ]


# the light rows take the stage clock's palB & palC phases (the render sees stage_ticks + 1, as the terrain's patches
# do) & show while their floor stands; the cork floor's pre-solid snapshot (engine). the flying pieces' overlays take
# theirs in afterWindow
def _machinery_motion(c, kinds=None):
    on_kind, live = c['onKind'], c['live']
    if not live('cork-floor'):
        return []
    chars = characters_live(c['view'])
    standing = put('visible', add(0, get('active', get('parent')) > 0))
    return [
        zone_kinds['cork-floor']['snapshot'](c),
        on_kind('cork-floor', [when(get('subtype') > 0, [put('contact_face', add(0, P2.rolling))])]) if chars else [],
        on_kind('cork-floor-light-b', [put('frame', (V.stage_ticks + 1) % 30), standing]),
        on_kind('cork-floor-light-c', [put('frame', floor((V.stage_ticks + 1) / 3) % 16), standing]),
    ]


# the wall breaks on a side contact before the solid push, so the breaker keeps his speed (the engine's breakable policy,
# engine/objects/kinds.py _breakable_wall_breaker: boost, homing, a stomp, the fire dash, or a grounded or fire-shielded
# roll at $480); the cork floor's hit from below (engine) records its bottom contact
def _platform_contact_head(c):
    live = c['live']
    row = V.obj_platform_row

    def at(name):
        return get(name, row)

    wall_hit = all_(at('active') > 0, at('range').eq(1),
                    abs_(V.player_x - at('x')) < at('width') + V.collision_radius + 1,
                    abs_(V.player_y - (V.obj_platform_top - at('top'))) < at('top') + V.collision_radius,
                    zone_kinds['breakable-wall']['breaker']())
    return [
        when(c['rowIs']('breakable-wall', index=row), [when(wall_hit, _break_wall(c, row))]) if live('breakable-wall') else [],
        zone_kinds['cork-floor']['bottomHit'](c, row, V.cnz_cork_w) if live('cork-floor') else [],
    ]


def _machinery_contact(c):
    return [zone_kinds['cork-floor']['contact'](c, lambda row: _break_cork(c, row))] if c['live']('cork-floor') else []


def _machinery_contact_p2(c):
    if not c['live']('cork-floor'):
        return []
    return [c['onKind']('cork-floor', [
        when(get('subtype') > 0, [when(all_(V.obj_standing.eq(V.obj_i), get('contact_face').eq(1)), [
            V.vy.set(3), V.rolling.set(1), V.player_pose.set('jump'), V.grounded.set(0), V.obj_standing.set(0),
            *_break_cork(c, V.obj_i, sidekick=True),
        ])], else_=[when(get('state').eq(1), [
            V.vy.set(get('vy')), when(V.obj_standing.eq(V.obj_i), [V.grounded.set(0), V.obj_standing.set(0)]),
            *_break_cork(c, V.obj_i, sidekick=True),
        ])]),
    ])]


# the pools' one motion: MoveSprite2 (the position by the old speed, then gravity) until the piece's box leaves the view
def _after_window(c):
    view, wdy = c['view'], c['wdy']
    out = []
    if characters_live(view):
        row = P2.obj_standing
        out.append(when(all_(
            row > 0, c['rowIs']('breakable-wall', 'cork-floor', index=row), get('active', row).eq(0),
        ), [P2.obj_standing.set(0), P2.grounded.set(0)]))
    for kind, _ in POOLS:
        pool = _rows_of(c, kind)
        if not pool:
            continue
        gone = ~all_(abs_(get('x') - V.camera_x) < view['halfWidth'] + 24, abs_(wdy(get('y') - V.camera_y)) < view['height'] / 2 + 24)
        out += [V.obj_i.set(pool[0]), repeat(len(pool), [
            when(get('active').eq(1), [
                put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - GRAVITY[kind]),
                *([put('frame', _light_frame())] if kind == CORK_LIGHT else []),
                when(gone, [put('active', 0)]),
            ]),
            V.obj_i.change(1),
        ])]
    return out


# the barriers family of the carnival night object descriptor (objects.py joins families per field & takes its pools).
# rows are frozen, a cork floor followed by its two light rows. breakable wall range: 1 breakable, 0 never (frame 2);
# cork floor vx & vy: its pre-solid roll & chain snapshot (engine/objects/kinds.py cork-floor)
barriers = {
    'kinds': {13: 'breakable-wall', 42: 'cork-floor'},
    'solidKinds': ['breakable-wall', 'cork-floor'],
    'motionKinds': ['cork-floor', 'cork-floor-light-b', 'cork-floor-light-c'],
    'initRow': _init_row,
    'childRows': _child_rows,
    'declarationsAfterSprings': _declarations_after_springs,
    'resetTail': _reset_tail,
    'machineryMotion': _machinery_motion,
    'platformContactHead': _platform_contact_head,
    'machineryContact': _machinery_contact,
    'machineryContactP2': _machinery_contact_p2,
    'afterWindow': _after_window,
}
