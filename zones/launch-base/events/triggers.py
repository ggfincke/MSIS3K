# zones/launch-base/events/triggers.py
# swap launch base's foreground chunks and lower the ten columns of the collapsing tower

from engine.core.tables import read_table
from typing import NamedTuple

from engine.core.acts import for_act
from engine.core.animate import cx, cy
from engine.core.blocks import L, V, add, broadcast, call, declare, floor, list_, procedure, receive, repeat, when
from engine.player.characters import characters_live
from engine.core.fence import stamper
from engine.world.shake import SCREEN_SHAKE_ARRAY2
from engine.world.terrain import active, art_list, sprite


class LayoutMod(NamedTuple):
    # the player's inclusive entry rectangle in native pixels, left/right/top/bottom
    entry: tuple[int, int, int, int]
    # the inclusive x range that holds the active layout
    hold: tuple[int, int]
    # upper-left destination in foreground chunk columns and rows
    dest: tuple[int, int]
    # width and height in chunks
    size: tuple[int, int]
    # the alternate and ordinary template columns, then their shared top row
    templates: tuple[int, int, int]


# LBZ1_LayoutModRange, LBZ1_LayoutModExitRange, LBZ1_DoMod1..4 and LBZ1_LayoutExitMod1..4
MODS = tuple(LayoutMod(*spec) for spec in read_table('zones/launch-base/assets/tables/events-triggers.json', 'MODS', tuple, 4))
FG_WIDTH = 0xA0
# LBZ1_ModEndingLayout's copy as dest, source & size, then LBZ1_ScreenEvent's arena write & the cell knuckles' floor repeats
RUBBLE = read_table('zones/launch-base/assets/tables/events-triggers.json', 'RUBBLE', tuple, 3)
ARENA_WRITE = read_table('zones/launch-base/assets/tables/events-triggers.json', 'ARENA_WRITE', tuple, 3)
FLOOR_SOURCE = read_table('zones/launch-base/assets/tables/events-triggers.json', 'FLOOR_SOURCE', tuple, 2)
COLLAPSE_SPEEDS = read_table('zones/launch-base/assets/tables/events-triggers.json', 'COLLAPSE_SPEEDS', tuple, 8)


def _at(column, row):
    return 1 + row * FG_WIDTH + column


def _within(value, lo, hi):
    return ~(value < lo) & ~(value > hi)


def _copy_rectangle(dest, source, size):
    width, height = size
    src, dst = V.lbz_read_cell, V.lbz_write_cell
    return [
        dst.set(_at(*dest)), src.set(_at(*source)),
        repeat(height, [
            repeat(width, [L.act1_layout.replace(dst, L.act1_layout[src]), src.change(1), dst.change(1)]),
            src.change(FG_WIDTH - width), dst.change(FG_WIDTH - width),
        ]),
    ]


def _change_mod(index, mod, entering):
    on, off, row = mod.templates
    return [
        *_copy_rectangle(mod.dest, (on if entering else off, row), mod.size),
        V.lbz_layout_mod.set(4 * index if entering else 0),
        V.lbz_layout_changed.set(1), V.lbz_layout_epoch.change(1),
    ]


def check_layout():
    x, y = floor(V.player_x) % 65536, floor(0 - V.player_y) % 65536
    enter, leave = [], []
    for index, mod in enumerate(MODS, 1):
        left, right, top, bottom = mod.entry
        inside = _within(x, left, right) & _within(y, top, bottom)
        if index == 1:
            inside = inside & ((x < 0x1580) | (y < 0x400))
        if index == 3:
            inside = inside & V.lbz_building_gone.eq(0)
        enter.append(when(inside, _change_mod(index, mod, True)))
        leave.append(when(V.lbz_layout_mod.eq(4 * index) & ~_within(x, *mod.hold), _change_mod(index, mod, False)))
    return procedure('lbz_check_layout', [
        V.lbz_layout_changed.set(0),
        when(V.lbz_layout_mod.eq(0), enter, else_=leave),
    ], label='check the route layout',
       comment='Entering a passage changes its terrain and collision together. Only the wider horizontal boundary restores it.')


def ending_layout():
    dst = V.lbz_write_cell
    width, height = MODS[2].size
    return procedure('lbz_remove_building', [
        dst.set(_at(*MODS[2].dest)),
        repeat(height, [repeat(width, [L.act1_layout.replace(dst, add(0, 0)), dst.change(1)]),
                        dst.change(FG_WIDTH - width)]),
        *_copy_rectangle(*RUBBLE),
        V.lbz_building_gone.set(1), V.lbz_layout_epoch.change(1),
    ], label='remove the collapsed building',
       comment='The ordinary tower top becomes the rubble nine chunks below. Further entries into this passage leave it down.')


def open_arena(knuckles):
    source = L.act1_layout[_at(*FLOOR_SOURCE)]
    column, row, chunk = ARENA_WRITE
    return procedure('lbz_open_arena', [
        when(knuckles, [L.act1_layout.replace(_at(*cell), source) for cell in RESET_CELLS[2:]],
             else_=[L.act1_layout.replace(_at(column, row), add(0, chunk))]),
        V.lbz_fg_signal.set(0), V.lbz_layout_epoch.change(1),
    ], label='open the miniboss arena', comment='The boxes open a different part of the foreground on each route.')


def collapse_lists():
    return [list_('lbz_column_offsets', [0] * 10), list_('lbz_column_speeds', list(COLLAPSE_SPEEDS))]


def lower_columns():
    column, value = V.lbz_column, V.lbz_column_value
    time = V.lbz_collapse_updates
    offsets = L.lbz_column_offsets
    # loc_54040 adds two before reading a word. bit zero of the shifted timer is masked off.
    speed_item = (floor(time / 128) + column) % 8 + 1
    return procedure('lbz_lower_columns', [
        V.lbz_columns_down.set(0), column.set(1),
        repeat(10, [
            value.set(offsets[column] - L.lbz_column_speeds[speed_item] * 16 - time * 0x100),
            when(floor(value / 65536) < -0x2FF, [
                value.set(-0x300 * 65536 + value % 65536), V.lbz_columns_down.change(1),
            ]),
            offsets.replace(column, value), column.change(1),
        ]),
        time.change(1),
    ], label='lower the tower columns',
       comment='Each column has its own speed and shares the accelerating fall. Keep the fractional part when it reaches the bottom.')


def extra_chunks(layout):
    """Return the per-cell alternatives needed by ActCellHooks.drawnAt for the main foreground."""
    extra = {}
    for mod in MODS:
        dest_x, dest_y = mod.dest
        on, off, top = mod.templates
        for dy in range(mod.size[1]):
            for dx in range(mod.size[0]):
                cell = (dest_y + dy, dest_x + dx)
                extra[cell] = {layout[_at(col + dx, top + dy) - 1] for col in (on, off)}
    (left, _), (width, height) = MODS[2].dest, MODS[2].size
    (_, rubble_row), (template, _), _ = RUBBLE
    for row in range(height):
        for col in range(width):
            choices = extra[(row, left + col)]
            choices.add(0)
            if row >= rubble_row:
                choices.add(layout[_at(template + col, row - rubble_row) - 1])
    col, row, chunk = ARENA_WRITE
    extra[(row, col)].add(chunk)
    (shaft, above), (_, below), *floor_cells = RESET_CELLS
    extra[(above, shaft)] = {0xDB}
    extra[(below, shaft)] = {layout[_at(shaft, above) - 1]}
    for col, row in floor_cells:
        extra[(row, col)] = {layout[_at(*FLOOR_SOURCE) - 1]}
    return lambda row, column: sorted(extra.get((row, column), ()))


def reset_columns():
    column = V.lbz_column
    return [
        V.lbz_collapse_updates.set(0), V.lbz_columns_down.set(0), column.set(1),
        repeat(10, [L.lbz_column_offsets.replace(column, add(0, 0)), column.change(1)]),
    ]


# the ordinary templates restore every mutable cell except these five
RESET_CELLS = read_table('zones/launch-base/assets/tables/events-triggers.json', 'RESET_CELLS', tuple, 5)
EFFECTS = {'sfx_big_rumble': 'big-rumble', 'sfx_crash': 'crash'}


def rotate_chunk(words):
    """Rotate one freshly loaded $DB three block rows down, keeping each entire word."""
    if len(words) != 64:
        raise ValueError('tower chunk must have 64 block words')
    return words[-24:] + words[:-24]


def rotated_collision(data):
    tiles = data['tiles'].copy()
    first = 0xDB * 64
    tiles[first:first + 64] = rotate_chunk(tiles[first:first + 64])
    return {**data, 'tiles': tiles}


def _clear_story():
    return [V.lbz_level_frame.set(0), V.lbz_story_shake.set(0), V.lbz_shake_offset.set(0), V.lbz_draw_shake.set(0),
            V.lbz_barrier_active.set(0), V.lbz_layout_mod.set(0), V.lbz_building_gone.set(0),
            V.lbz_fg_signal.set(0), *reset_columns()]


def init_layout(c, knuckles):
    # physics_reset has placed the player at the checkpoint. seed the same native x as camera_reset before ground probes
    half = c['half']
    restore = [_copy_rectangle(mod.dest, (mod.templates[1], mod.templates[2]), mod.size) for mod in MODS]
    return procedure('lbz_reset_screen', [
        *restore, [L.act1_layout.replace(_at(*pos), L.lbz_original_cells[i]) for i, pos in enumerate(RESET_CELLS, 1)],
        *_clear_story(), V.s3k_cam_min_x.set(half), V.s3k_cam_max_x.set(V.s3k_width_px - half),
        V.s3k_cam_min_y.set(180 - V.s3k_height_px), V.s3k_cam_max_y.set(-180),
        V.camera_native_x.set(V.player_x),
        when(V.camera_native_x < V.s3k_cam_min_x, [V.camera_native_x.set(V.s3k_cam_min_x)]),
        when(V.camera_native_x > V.s3k_cam_max_x, [V.camera_native_x.set(V.s3k_cam_max_x)]),
        L.act1_layout.replace(_at(*RESET_CELLS[1]), L.act1_layout[_at(*RESET_CELLS[0])]),
        L.act1_layout.replace(_at(*RESET_CELLS[0]), add(0, 0xDB)), V.lbz_layout_epoch.change(1),
        when(knuckles, [call('lbz_remove_building')], else_=[
            when(~(floor(V.camera_native_x) < cx(0x3B60)), [V.lbz_barrier_active.set(1), call('lbz_remove_building')]),
        ]),
        call('lbz_check_layout'),
    ], label='restore the starting foreground',
       comment='Restore the original passages and arena before choosing the character and checkpoint layout.')


def screen_tick(knuckles):
    x, y = floor(V.player_x) % 65536, floor(0 - V.player_y) % 65536
    left, right, top, bottom = read_table('zones/launch-base/assets/tables/events-triggers.json', 'SHAFT_BOX', tuple, 4)
    fall = [
        when(V.lbz_fg_signal < 0, [V.lbz_fg_signal.set(1), V.lbz_barrier_active.set(1)]),
        call('lbz_lower_columns'),
        when(V.lbz_columns_down.eq(10), [
            V.lbz_story_shake.set(0), V.lbz_fg_signal.set(0), call('lbz_remove_building'),
            *reset_columns(), broadcast('sfx_crash'),
        ], else_=[when((V.lbz_level_frame % 16).eq(1), [broadcast('sfx_big_rumble')])]),
    ]
    return procedure('lbz_screen_tick', [
        V.lbz_level_frame.change(1), V.lbz_shake_offset.set(0),
        when(V.lbz_story_shake & V.s3k_dead.eq(0), [
            V.lbz_shake_offset.set(L.lbz_shake_steps[V.lbz_level_frame % 64 + 1]),
        ]),
        when(knuckles & _within(x, left, right) & _within(y, top, bottom), [
            when(y < 0x640, [V.s3k_cam_max_y.set(cy(0x40C))], else_=[V.s3k_cam_max_y.set(cy(0))]),
        ]),
        when(V.lbz_fg_signal.eq(0x55), [call('lbz_open_arena')], else_=[
            call('lbz_check_layout'),
            when(V.lbz_layout_changed.eq(0) & ~V.lbz_fg_signal.eq(0), fall),
        ]),
    ], label='update the tower and arena',
       comment='Opening the arena or changing a passage uses this screen update. Advance the fall on ordinary updates.')


def _procedures(c):
    if not c['has'](1):
        return []
    knuckles = V.s3k_char.eq(2) if characters_live(c['view']) else V.s3k_act.eq(0)
    return [init_layout(c, knuckles), screen_tick(knuckles), check_layout(), ending_layout(),
            open_arena(knuckles), lower_columns()]


def _view_shake(c):
    return for_act(c['acts'], 1, [
        V.lbz_draw_shake.set(0),
        when(V.opt_shake, [
            V.lbz_draw_shake.set(V.lbz_shake_offset), V.s3k_shake_y.change(0 - V.lbz_draw_shake),
            V.camera_y.change(0 - V.lbz_draw_shake),
        ]),
    ])


STATE = ('layout_mod', 'layout_changed', 'layout_epoch', 'read_cell', 'write_cell', 'building_gone',
         'column', 'column_value', 'collapse_updates', 'columns_down', 'barrier_active',
         'level_frame', 'story_shake', 'shake_offset', 'draw_shake')

game = {
    'stageState': lambda c: {'lbz_' + name: 0 for name in STATE} if c['has'](1) else {},
    'gameProcedures': _procedures,
    'cameraTick': lambda c: for_act(c['acts'], 1, [call('lbz_screen_tick')]),
    'viewShake': _view_shake,
    'afterSwap': lambda c: _clear_story() if c['both'] else [],
}


def physics_reset(acts):
    return {'releases': {'reset': [for_act(acts, 1, [call('lbz_reset_screen')])]}}


def drawn_at(act, layout):
    return extra_chunks(layout) if act == 1 else None


def terrain_hooks(layout):
    """Leave the two tower chunks to their cut strips, which use the same live layout and animation clock."""
    extra = drawn_at(1, layout)

    def ordinary(row, col):
        return 0 if col in (0x76, 0x77) else layout[row * FG_WIDTH + col]

    return {'chunkAt': ordinary, 'drawnAt': lambda r, c: [] if c in (0x76, 0x77) else extra(r, c),
            'key': [V.lbz_layout_epoch, V.lbz_knux_palette]}


def _strip_tables(lanes, art, twins, prefix):
    sequences = {(): (1, 1)}
    frames, starts, periods = [0, 0], [], []
    # absent chunks share the first, empty row in the eleven-lane lookup
    slots = [0] * 256
    chunks = sorted({int(chunk) for lane in lanes for chunk in lane})
    for group, chunk in enumerate([-1, *chunks]):
        if group:
            slots[chunk] = group * len(lanes)
        for lane in lanes:
            sequence = tuple((art['number'](n), art['number'](twins.get(n, n))) if n else (0, 0)
                             for n in lane.get(str(chunk), []))
            if sequence not in sequences:
                sequences[sequence] = (len(frames) + 1, len(sequence))
                frames.extend(number for pair in sequence for number in pair)
            first, period = sequences[sequence]
            starts.append(first)
            periods.append(period)
    return [list_(prefix + '_slots', slots), list_(prefix + '_first', starts),
            list_(prefix + '_period', periods), list_(prefix + '_frames', frames)]


def _draw_strips(c, prefix):
    view = c['view']
    draw = stamper(view)
    lane, x, column, offset, row, y, slot, frame = (V[prefix + '_' + n] for n in STRIP_LOCALS)
    slots, first, period, frames = (L[prefix + '_' + n] for n in ('slots', 'first', 'period', 'frames'))
    half_height = view['height'] / 2
    # one fixed 96px strip completes the first chunk; the ten 16px strips each read their own signed offset
    return [
        lane.set(1), x.set(0x3B00 - V.camera_x),
        repeat(11, [
            when((x < view['halfWidth']) & (x + 96 > -view['halfWidth']), [
                column.set(0x76), when(lane > 3, [column.set(0x77)]),
                offset.set(0), when(lane > 1, [offset.set(floor(L.lbz_column_offsets[lane - 1] / 65536))]),
                row.set(floor((0 - V.camera_y - half_height + offset) / 128)),
                y.set(row * -128 - V.camera_y + offset),
                repeat((view['height'] + 127) // 128 + 1, [
                    when(~(row < 0) & (row < 24), [
                        slot.set(slots[L.act1_layout[row * FG_WIDTH + column + 1] + 1] + lane),
                        frame.set(frames[first[slot] + 2 * (V.stage_ticks % period[slot]) + V.lbz_knux_palette]),
                        when(frame > 0, [draw(x, y, frame)]),
                    ]),
                    row.change(1), y.change(-128),
                ]),
            ]),
            when(lane.eq(1), [x.change(96)], else_=[x.change(16)]), lane.change(1),
        ]),
    ]


STRIP_LOCALS = ('lane', 'x', 'column', 'offset', 'row', 'y', 'slot', 'frame')


def tower_world(c, layout, parts):
    section = c['catalog']
    parts['declarations'] += [*collapse_lists(), list_('lbz_shake_steps', SCREEN_SHAKE_ARRAY2),
                              list_('lbz_original_cells', [layout[_at(*pos) - 1] for pos in RESET_CELLS])]
    if section['cellTable']['chunks'].get('0'):
        raise ValueError('ordinary terrain needs an empty chunk at the drawn tower columns')
    # the native negative rows alias the first two chunks of row 1 here, both blank on either path
    if any(layout[FG_WIDTH:FG_WIDTH + 2]):
        raise ValueError('unexpected nonempty wrapped tower row')
    for priority, lanes in section['towerColumns'].items():
        prefix = 'lbz_tower_' + priority
        name = 'Launch Base Tower ' + priority
        used = {n for lane in lanes for seq in lane.values() for n in seq if n}
        twins = section['towerStripTwins']
        used.update(twins[name] for name in used & twins.keys())
        art = art_list([r for r in section['background'] if r['name'] in used], c['blank'])
        decls = [declare(prefix + '_' + n) for n in STRIP_LOCALS]
        decls.extend(_strip_tables(lanes, art, twins, prefix))
        script = receive(prefix + '_render', 'terrain_' + priority + '_render', [
            when(active(), [for_act(c['acts'], 1, _draw_strips(c, prefix))]),
        ])
        parts['targets'].append(sprite(prefix, name, decls, [script], [], {'size': 200}))
        parts['media'].append({'targetName': name, 'entries': art['entries'], 'bitmapResolution': 2})
