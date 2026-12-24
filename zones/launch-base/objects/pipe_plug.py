# zones/launch-base/objects/pipe_plug.py
# resolve both riders' solid contacts and shatter each pipe plug once per life

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, repeat, scalar, when
from engine.player.characters import characters_live
from engine.objects.rows import abs_, all_, get, on_screen, put
from engine.world.water import water_target
from zones.launch_base.world import water
from zones.launch_base.objects import transport


def can_break(pushing, rolling_animation, saved_vx):
    """Check one player's post-solid push and pre-solid signed horizontal speed."""
    return pushing & rolling_animation & ~(abs_(saved_vx) < 4.5)


def open_water_pipe(super_form):
    """Apply loc_27508's $1F writes once the winning player's hit has been resolved."""
    return [V.lbz_pipe_open.set(1), water_target(0x660), when(super_form, [V.lbz_water_speed.set(2)])]


# frame 7's pieces 4..15 use these local positions and first spin frames
SHARD_X = read_table('zones/launch-base/assets/tables/objects-pipe_plug.json', 'SHARD_X', tuple, 6)
SHARD_Y = read_table('zones/launch-base/assets/tables/objects-pipe_plug.json', 'SHARD_Y', tuple, 16)
SHARD_FRAMES = read_table('zones/launch-base/assets/tables/objects-pipe_plug.json', 'SHARD_FRAMES', tuple, 6)

# word_276D8 and word_27718 in native signed 8.8 units, twelve shards then four corners
LEFTWARD_VX = read_table('zones/launch-base/assets/tables/objects-pipe_plug.json', 'LEFTWARD_VX', tuple, 16)
RIGHTWARD_VX = read_table('zones/launch-base/assets/tables/objects-pipe_plug.json', 'RIGHTWARD_VX', tuple, 16)
NATIVE_VY = read_table('zones/launch-base/assets/tables/objects-pipe_plug.json', 'NATIVE_VY', tuple, 16)


PLUG = 'pipe-plug'
SHARD = 'pipe-plug-shard'
CORNER = 'pipe-plug-corner'
NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {'sfx_collapse': 'collapse'}


def _init_row(row, _placement, _act, **_):
    if row['kind'] == PLUG:
        row.update(width=16, top=32, frame=7)


def _pieces(row, _placement, _act, *, rows):
    if row['kind'] != PLUG:
        return
    parent = next(i for i in range(len(rows), 0, -1) if rows[i - 1] is row)
    row['range'] = len(rows) + 1
    for i in range(16):
        rows.append({**row, 'kind': SHARD if i < 12 else CORNER, 'source': -1, 'parent': parent,
                     'range': i, 'active': 0, 'frame': SHARD_FRAMES[i % 6] if i < 12 else i - 12})


def _contacts(mask, bit):
    return (floor(mask / bit) % 2).eq(1)


def solid_side(c):
    """Remember the first grounded side hit of each rider before the engine stops them."""
    if not c['live'](PLUG):
        return []
    row = V.obj_platform_row

    def capture(bit, column):
        pushing = get('state', row)
        return when(~_contacts(pushing, bit), [
            when(pushing.eq(0), [L.lbz_plug_contacts.append(row)]),
            put(column, V.vx, row), put('timer', get('timer', row) + bit * V.rolling, row),
            put('state', pushing + bit, row),
        ])

    p1 = capture(1, 'vx')
    players = when(V.s3k_p2_pass, capture(2, 'vy'), else_=[p1]) if characters_live(c['view']) else p1
    return when(all_(c['rowIs'](PLUG, index=row), V.grounded, on_screen(c, 16, 32, row)), [players])


def _release(prefix, speed):
    return [V[prefix + 'vx'].set(speed), V[prefix + 'ground_speed'].set(speed)]


def _winner(prefix, speed):
    x = V[prefix + 'player_x']
    return [*_release(prefix, speed), x.change(4), V.lbz_shards_right.set(~(floor(x) > get('x'))),
            when(V.lbz_shards_right, [x.change(-8)]), call('lbz_shatter_plug')]


def _resolve(c):
    p1, p2 = get('vx'), get('vy')
    pushing, rolling = get('state'), get('timer')
    first = can_break(_contacts(pushing, 1), _contacts(rolling, 1), p1)
    win = _winner('', p1)
    clear = [when(_contacts(pushing, 1), [V.s3k_push_side.set(0)])]
    if characters_live(c['view']):
        clear += [when(_contacts(pushing, 2), [V.s3k_p2_s3k_push_side.set(0)])]
        win = [when(_contacts(rolling, 2), _release('s3k_p2_', p2)), *win]
        second = can_break(_contacts(pushing, 2), _contacts(rolling, 2), p2)
        decide = when(first, [clear, win], else_=[when(second, [clear, _winner('s3k_p2_', p2)])])
    else:
        decide = when(first, [clear, win])
    return procedure('lbz_resolve_plugs', [
        repeat(L.lbz_plug_contacts.length, [
            V.obj_i.set(L.lbz_plug_contacts[1]), when(get('active'), [decide]),
            put('state', 0), put('timer', 0), L.lbz_plug_contacts.remove(1),
        ]),
    ], label='resolve pipe plug hits', comment='Both riders finish their solid contact first. A rolling first player '
       'wins at 4.5 pixels per tick, then the second player gets the same check.')


def _move_piece(row):
    return [put('x', get('x', row) + get('vx', row), row), put('y', get('y', row) + get('vy', row), row),
            put('vy', get('vy', row) - 0x18 / 256, row)]


def _shatter(c):
    row, piece = V.lbz_shard_row, V.lbz_piece
    vx = L.lbz_shard_vx[piece + 16 * V.lbz_shards_right]
    direction = get('subtype')
    route = L.lbz_plug_routes[direction - 0x6B]
    return procedure('lbz_shatter_plug', [
        put('active', 0),
        when(direction.eq(0x1F), [
            *open_water_pipe(V.lbz_super_form), *transport.start_pipe_exhaust(V.obj_i),
        ], else_=[when((direction > 0x6B) & (direction < 0x70), transport.arm_pipe_tunnel(route))]),
        row.set(get('range')), piece.set(1), repeat(16, [
            put('active', 1, row), put('x', get('x') + L.lbz_shard_x[piece], row),
            put('y', get('y') + L.lbz_shard_y[piece], row), put('frame', get('home_frame', row), row),
            put('vx', vx, row), put('vy', L.lbz_shard_vy[piece], row), *_move_piece(row),
            put('state', on_screen(c, 16, 32 * piece.eq(13), row), row),
            L.obj_slots.append(row), row.change(1), piece.change(1),
        ]), broadcast('sfx_collapse'),
    ], label='shatter pipe plug')


def _motion(c):
    return when(c['rowIs'](SHARD, CORNER), [
        when(c['rowIs'](SHARD), [put('frame', (get('frame') + 1) % 6)]), *_move_piece(V.obj_i),
        when(get('state'), [put('state', on_screen(c, 16, 32 * get('range').eq(12)))],
             else_=[put('active', 0)]),
    ]) if c['live'](SHARD) else []


def _declarations(c):
    if not c['live'](PLUG):
        return []
    routes = {}
    for n, row in enumerate(c['rows'], 1):
        if row['kind'] == transport.TUNNEL and row['parent'] and c['rows'][row['parent'] - 1]['kind'] == PLUG:
            subtype = row['subtype']
            if subtype in routes:
                raise ValueError(f'Duplicate delayed tunnel for plug route {subtype:#x}')
            routes[subtype] = n
    return [list_('lbz_plug_routes', [routes[subtype] for subtype in transport.PIPE_ROUTES]),
            list_('lbz_plug_contacts', []), scalar('lbz_shards_right'), scalar('lbz_shard_row'), scalar('lbz_piece'),
            list_('lbz_shard_x', [*SHARD_X, *SHARD_X, 0, 0, 0, 0]), list_('lbz_shard_y', list(SHARD_Y)),
            list_('lbz_shard_vx', [n / 256 for n in LEFTWARD_VX + RIGHTWARD_VX]),
            list_('lbz_shard_vy', [-n / 256 for n in NATIVE_VY])]


def _respawn(c):
    if not c['live'](PLUG):
        return []
    rows = [i for i, r in enumerate(c['rows'], 1) if r['kind'] == PLUG]
    resets = []
    for row in rows:
        resets.extend([V.obj_i.set(row), call('s3k_object_home'), V.lbz_shard_row.set(get('range')),
                       repeat(16, [put('active', 0, V.lbz_shard_row), V.lbz_shard_row.change(1)])])
    return [for_act(c['acts'], 2, [
        L.lbz_plug_contacts.clear(), *water.restore_checkpoint(), *transport.family['resetTail'](c), *resets,
        *[put('timer', 0, L.lbz_plug_routes[i]) for i in range(1, 5)],
    ])]


family = {
    'kinds': {27: PLUG}, 'solidKinds': [PLUG], 'initRow': _init_row, 'childRows': _pieces,
    'retained': lambda row, _: row['kind'] == PLUG or (row['kind'] == transport.TUNNEL and row['parent'] > 0),
    'homeResets': lambda c: [when(c['rowIs'](SHARD, CORNER), [put('active', 0)])] if c['live'](PLUG) else [],
    'resetTail': lambda c: [L.lbz_plug_contacts.clear()] if c['live'](PLUG) else [],
    'respawnTail': _respawn, 'rowEach': _motion, 'declarationsAfterSprings': _declarations,
    'proceduresAfterContacts': lambda c: [_resolve(c), _shatter(c)] if c['live'](PLUG) else [],
}
