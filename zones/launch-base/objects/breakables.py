# zones/launch-base/objects/breakables.py
# load collapsing bridges and breakable solids, release their riders and scatter their mapping pieces

from engine.core.tables import read_table
from engine.player import knuckles as knux
from engine.player.assist import CARRY, CPU
from engine.core.blocks import L, V, add, broadcast, call, floor, list_, procedure, repeat, when
from engine.player.characters import CHAR, P2, characters_live
from engine.objects.kinds import zone_kinds
from engine.objects.rows import all_, get, on_screen, put
from zones.launch_base.objects import platforms

BRIDGE, CORK, WALL = 'collapse-bridge', 'cork-floor', 'breakable-wall'
KINDS = {15: BRIDGE, 42: CORK, 13: WALL}
PIECES = tuple(kind + '-piece' for kind in KINDS.values())
NOT_PORTED = {}
ACT_KINDS = {}
WAIT_LOAD, WAIT_EXIT = -1, -2
READY, ARMED, SPLIT = 0, 1, 2

# LBZBridgeCollapse_TimerArray, its alternate mapping order, then LBZLedgeCollapse_TimerArray
WAITS = read_table('zones/launch-base/assets/tables/objects-breakables.json', 'WAITS', tuple, 46)
# word_2199A is used with knuckles to the right; word_219BA mirrors each pair when he is to the left
WALL_RIGHT = read_table('zones/launch-base/assets/tables/objects-breakables.json', 'WALL_RIGHT', tuple, 8)
WALL_LEFT = tuple((-WALL_RIGHT[i ^ 1][0], WALL_RIGHT[i ^ 1][1]) for i in range(8))
# LBZ and CNZ both point to word_2A8E0; the row engine counts positive y up
CORK_VELOCITIES = tuple((x / 256, -y / 256) for x, y in zone_kinds[CORK]['pieces']['cnz'])


def init_row(row, placement, act, **_):
    kind = row['kind']
    if kind == BRIDGE:
        ledge = bool(placement['subtype'] & 0x40)
        row.update(width=32 if ledge else 64, top=16, frame=int(ledge), range=14 if ledge else 16)
    elif kind == WALL:
        zone_kinds[WALL]['init'](row, placement, {'width': lambda frame: 16, 'top': 32})
        row['range'] = 8
    elif kind == CORK:
        zone_kinds[CORK]['init'](row, placement, {'width': 32, 'top': 32})
        row['range'] = 16


def child_rows(row, placement, act, *, rows, **_):
    if row['kind'] not in KINDS.values():
        return
    parent = len(rows)
    for index in range(row['range']):
        rows.append({**row, 'kind': row['kind'] + '-piece', 'parent': parent, 'source': -1, 'active': 0,
                     'frame': index, 'subtype': index, 'top': 48 if row['kind'] == BRIDGE and row['frame'] else row['top']})


def declarations(c):
    velocities = (*CORK_VELOCITIES, *WALL_RIGHT, *WALL_LEFT)
    return [list_('lbz_fragment_wait', list(WAITS)), list_('lbz_fragment_vx', [x for x, _ in velocities]),
            list_('lbz_fragment_vy', [y for _, y in velocities])]


def home(c):
    return [when(c['rowIs'](*KINDS.values()), [
        put('state', WAIT_LOAD), put('is_platform', 0), put('visible', 0),
    ]), when(c['rowIs'](*PIECES), [put('active', 0)])]


def respawn(c):
    return [V.obj_i.set(V.obj_row_start), repeat(V.obj_row_count, [
        when(c['rowIs'](*KINDS.values(), *PIECES), [call('s3k_object_home')]), V.obj_i.change(1),
    ])]


def _stream(c):
    left = V.camera_native_x - 160
    x_band = floor(left / 128) * 128
    y_band = floor((0 - V.camera_native_y - 112) / 128) * 128
    x, y = get('home_x'), 0 - get('home_y')
    admitted = all_(~(x < x_band - 128), x < x_band + 640, ~(y < y_band - 128), ~(y > y_band + 512))
    return when(get('state') < 0, [
        when(get('state').eq(WAIT_EXIT), [when(~admitted, [put('state', WAIT_LOAD)])], else_=[
            when(admitted, [put('state', READY), put('is_platform', 1), put('visible', 1)]),
        ]),
    ], else_=[when(platforms.deck_out_of_range(x, left, 0), [
        *platforms.release_riders(c, V.obj_i), call('s3k_object_home'),
    ])])


def _riders(c):
    first = V.obj_standing.eq(V.obj_i)
    left = first & (V.player_x < get('x'))
    if not characters_live(c['view']):
        return first, left
    second = (V.s3k_sidekick.eq(CPU) | V.s3k_sidekick.eq(CARRY)) & P2.obj_standing.eq(V.obj_i)
    return first | second, left | (~first & second & (P2.player_x < get('x')))


def _split(c):
    _, left = _riders(c)
    index, slot = V.obj_ax, V.obj_i + V.obj_ax
    frame = get('vx') + index - 1
    return [
        put('state', SPLIT), put('visible', 0), put('timer', 0),
        put('vx', 32 * get('frame') + 16 * ((get('subtype') > 127) & left)),
        index.set(1), repeat(get('range'), [
            put('x', get('x'), slot), put('y', get('y'), slot), put('vy', 0, slot),
            put('frame', frame, slot), put('timer', L.lbz_fragment_wait[frame + 1] + index.eq(1), slot),
            put('active', 1, slot), index.change(1),
        ]), broadcast('sfx_collapse'),
    ]


def _bridge(c):
    riding, _ = _riders(c)
    return when(get('state').eq(READY), [
        when(riding, [put('timer', (get('subtype') % 64) * 4 + 8), put('state', ARMED)]),
    ], else_=[when(get('state').eq(ARMED), [
        when(get('timer') > 0, [put('timer', get('timer') - 1)], else_=[call('lbz_split_bridge')]),
    ], else_=[when(get('state').eq(SPLIT), [
        put('timer', get('timer') + 1),
        when(get('timer').eq(32), [
            *platforms.release_riders(c, V.obj_i), put('is_platform', 0), put('state', WAIT_EXIT),
        ]),
    ])])])


def _release():
    return [V.obj_standing.set(0), V.grounded.set(0)]


def platform_top_contact(c, ordinary, land):
    row = V.obj_platform_row
    delta = V.player_x - get('x', row)
    width = get('width', row)
    inside = ~(delta < 0 - width) & (delta < width)
    rider = V.obj_standing.eq(row) & V.s3k_step_was_grounded
    eligible = all_(get('is_platform', row).eq(1), V.s3k_dead.eq(0), platforms.free_to_land(c), inside)
    # the release routine reads the normal table even when the wide bridge chose the alternate fracture order
    column = V.obj_ax
    reversed_x = (get('home_flip', row) < 0) | get('vx', row).eq(16)
    release_tick = L.lbz_fragment_wait[32 * get('frame', row) + floor(column / 16) + 1]
    support = when(get('state', row).eq(SPLIT), [
        column.set(width + delta), when(reversed_x, [column.set(2 * width - column)]),
        when(rider & (get('timer', row) < release_tick), [land],
             else_=[when(V.obj_standing.eq(row), _release())]),
    ], else_=[when(rider, [land], else_=[when(platforms.deck_landing(V, row), [land, V.player_y.change(1)])])])
    return when(c['rowIs'](BRIDGE, index=row), [
        when(eligible, [support], else_=[when(V.obj_standing.eq(row), _release())]),
    ], else_=[platforms.platform_top_contact(c, ordinary, land)])


def _shatter(c, kind):
    row, index = V.obj_platform_row, V.obj_ax
    slot = row + index
    wall = kind == WALL
    offset = 16 + 8 * (V.player_x < get('x', row)) if wall else 0
    gravity = (0x70 if wall else 0x18) / 256
    vx, vy = L.lbz_fragment_vx[V.obj_ay + index], L.lbz_fragment_vy[V.obj_ay + index]
    return [
        put('active', 0, row), when(V.obj_standing.eq(row), _release()),
        V.obj_ay.set(offset), index.set(1), repeat(8 if wall else 16, [
            put('active', 1, slot), put('x', get('x', row) + vx, slot), put('y', get('y', row) + vy, slot),
            put('vx', vx, slot), put('vy', vy - gravity, slot),
            put('contact_face', add(0, _native_visible(slot)), slot),
            when(on_screen(c, 80, 70, slot), [L.obj_slots.append(slot)]), index.change(1),
        ]), broadcast('sfx_collapse'),
    ]


def _contact_head(c):
    # the full-solid solver can clear the live player's speed before reporting the underside
    row = V.obj_platform_row
    return [when(c['rowIs'](CORK, index=row), [put('vy', V.vy, row)]),
            when(all_(c['rowIs'](CORK, WALL, index=row), V.obj_standing.eq(row), get('active', row).eq(0)), _release())]


def cork_contact(c):
    row = V.obj_platform_row
    return when(c['rowIs'](CORK, index=row), [
        V.vy.set(get('vy', row)), call('lbz_shatter_cork'),
    ])


def bottom_contact(c):
    return [platforms.crusher_bottom_contact(c), cork_contact(c)]


def side_contact(c):
    if not characters_live(c['view']) or not c['live'](WALL):
        return []
    row = V.obj_platform_row
    right = V.player_x > get('x', row)
    # the source resolves the side first and leaves knuckles four more pixels away with his saved speed
    offset = get('width', row) + V.collision_radius + 4
    return when(all_(c['rowIs'](WALL, index=row), V.s3k_char.eq(CHAR['knuckles']),
                     V.s3k_p2_pass.eq(0) | V.grounded), [
        V.player_x.set(get('x', row) - offset + 2 * offset * right), V.ground_speed.set(V.vx),
        V.s3k_push_side.set(0), knux.wall_break(), call('lbz_shatter_wall'),
    ])


def _release_missing(player, c):
    row = player.obj_standing
    return when(all_(row > 0, c['rowIs'](CORK, WALL, index=row), get('active', row).eq(0)), [
        player.obj_standing.set(0), player.grounded.set(0),
    ])


def _native_visible(row):
    # the vdp tests integer positions, with the left and upper edges inclusive
    x = floor(get('x', row)) - floor(V.camera_native_x)
    down = floor(0 - get('y', row)) - floor(0 - V.camera_native_y)
    width, height = get('width', row) + 160, get('top', row) + 112
    return all_(~(x < 0 - width), x < width, ~(down < 0 - height), down < height)


def _piece(c):
    bridge = c['is'](BRIDGE + '-piece')
    gravity = V.obj_ay
    flight = [
        gravity.set(0x18 / 256), when(bridge, [gravity.set(0x38 / 256)]),
        when(c['is'](WALL + '-piece'), [gravity.set(0x70 / 256)]),
        put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - gravity),
    ]
    return [when(get('timer') > 0, [put('timer', get('timer') - 1)], else_=[
        when(get('contact_face'), flight, else_=[put('active', 0)]),
    ]), put('contact_face', add(0, _native_visible(V.obj_i)))]


def _procedures(c):
    return [
        procedure('lbz_load_breakable', [_stream(c)], label='load or retire a breakable',
                  comment='A collapsed bridge can return when its layout position enters the load area again.'),
        procedure('lbz_crumble_bridge', [_bridge(c)], label='count down a collapsing platform',
                  comment='Either rider starts the timer. It keeps counting if both players jump away.'),
        procedure('lbz_split_bridge', _split(c), label='split the platform into pieces',
                  comment='A wide bridge breaks towards its rider. Its first piece keeps the riders until their column falls.'),
        procedure('lbz_fly_fragment', [_piece(c)], label='wait or move a broken piece'),
        procedure('lbz_shatter_cork', _shatter(c, CORK), label='break the floor from below'),
        *([procedure('lbz_shatter_wall', _shatter(c, WALL), label='break through the wall')]
          if c['live'](WALL) and characters_live(c['view']) else []),
    ]


def _row_each(c):
    return [when(c['is'](*KINDS.values()), [
        call('lbz_load_breakable'), when(c['is'](BRIDGE), [call('lbz_crumble_bridge')]),
    ]), when(c['is'](*PIECES), [call('lbz_fly_fragment')])]


family = {
    'kinds': KINDS, 'platformKinds': [BRIDGE], 'solidKinds': [CORK, WALL],
    'initRow': init_row, 'childRows': child_rows, 'homeResets': home, 'respawnHead': respawn,
    'rowEach': _row_each, 'declarationsAfterSprings': declarations, 'proceduresAfterContacts': _procedures,
    'platformContactHead': _contact_head,
    'afterWindow': lambda c: [_release_missing(V, c), _release_missing(P2, c) if characters_live(c['view']) else []],
}
