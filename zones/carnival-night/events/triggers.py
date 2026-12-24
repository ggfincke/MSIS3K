# zones/carnival-night/events/triggers.py
# act 1's background machine, scroll controller, arena holes, copy & end sign, then the act 1 -> act 2 switch

from engine.core.acts import for_act
from engine.core.animate import cx, cy
from engine.core.blocks import L, V, broadcast, call, floor, list_, procedure, repeat, when
from engine.player.characters import characters_live
from engine.objects.end_sign import act_switch, end_sign, hidden_monitors
from engine.game import act_bounds, bound_left, bound_right, level_bound, shift_frame
from engine.objects.rows import get, put
from engine.presentation.audio import ENGINE_EFFECTS
from zones.carnival_night.world.audio import ZONE_EFFECTS
from zones.carnival_night.manifest import manifest
from zones.carnival_night.events.story import screen_top

WIDTH = manifest['acts']['1']['widthChunks']
# CNZ1BGE_DoTransition subtracts ($3000, -$200) from everything in world coordinates (manifest.json actShift, y up)
SHIFT_X, SHIFT_Y = manifest['actShift']['x'], manifest['actShift']['y']
# CNZ1BGE_Normal's switch (native camera x $3000) & CNZ1_BossLevelScroll's plane origin: bg = camera - ($2F80, $100)
SWITCH_X, PLANE_X, PLANE_Y = 0x3000, 0x2F80, 0x100
# the top bound the switch sets & CNZ1_ScrollToYStart ratchets to ($380 in FGRefresh2); BossStart -> Boss at bg y $1E0
ARENA_TOP, REFRESH_TOP, BOSS_BG_Y = 0x1C0, 0x380, 0x1E0
# Events_routine_bg: Normal, BossStart, Boss, AfterBoss, FGRefresh, FGRefresh2, DoTransition
NORMAL, BOSS_START, BOSS, AFTER, REFRESH, REFRESH2, TRANSITION = 0, 4, 8, 0xC, 0x10, 0x14, 0x18
# Obj_CNZMinibossScrollControl's routines as cnz_scroll: waiting for the miniboss, Main, Wait, Slow, Wait2, Wait3, gone
WAITING, MAIN, WAIT, SLOW, WAIT2, WAIT3, GONE = range(7)
# its 16.16 speeds in px a tick: Main gains $200 to $40000, Slow loses $400 down to $10000
RAMP, TOP_SPEED, BRAKE, SLOW_SPEED = 0x200 / 0x10000, 4, 0x400 / 0x10000, 1
# Wait3 rises to offset $1C0, which loc_51DAE's copy then adds to the players & camera
RISE_END = 0x1C0
# Wait2's Camera_target_max_Y_pos, the clamp while the rise runs (a flaw fix) & loc_51E42's sign x
BOTTOM_TARGET, CLAMP_X, SIGN_X = 0x1000, 0x3375, 0x32C0
# CNZ1BGE_FGRefresh & FGRefresh2 each take 15 ticks after the tick that starts them
REFRESH_TICKS = 15
# Obj_CNZMinibossEndGo's Restore_LevelMusic, 120 ticks after the act clear (not the engine's sign control's
# MUSIC_BACK, 121)
MUSIC_RETURN = 120
# Obj_EndSignControlDoStart: the in-level card holds 120 ticks before Change_Act2Sizes
CARD_TICKS = 120
# the fg cells the events write: the door (row 4 col $63 <- row 5's), the wall (col $67 rows 0-6 <- 0) & the floor
# chunks from FLOOR_COLUMN in FLOOR_ROW, whose lines CNZ1_ScreenEvent counts; the bg door (col 4 rows 1-2 <- row 0's)
DOOR, WALL_COLUMN, WALL_ROWS, FLOOR_ROW, FLOOR_COLUMN = (4, 0x63), 0x67, 7, 6, 0x64
BG_DOOR_COLUMN, BG_DOOR_ROWS = 4, (1, 2)
# the bg-floor row: a child of the hidden monitor at x $32E0, a box half FLOOR_HALF px tall under the plateau's top
FLOOR_ANCHOR, FLOOR_HALF = 0x32E0, 16
# the scalars every reset zeroes (the handshake flags too, so a stale one never skips a step)
RESET_SCALARS = [
    'cnz_bg', 'cnz_bg_offset', 'cnz_bg_speed', 'cnz_bg_acc', 'cnz_bg_y', 'cnz_bg_timer', 'cnz_bg_signal', 'cnz_scroll',
    'cnz_scroll_start', 'cnz_boss_defeated', 'cnz_arena_palette', 'cnz_arena_lower', 'cnz_bg_collision',
    'cnz_bottom_ease', 'cnz_hole_x', 'cnz_hole_y', 'cnz_card',
]


# act 1's layout item for a chunk row & column (engine/player/tiles.py: row-major, 1-based)
def _at(row, column):
    return row * WIDTH + column + 1


# Camera_Y_pos, the native camera's top
def _camera_top():
    return 0 - V.camera_native_y - 0x70


# ---- the objects side: the bg-floor row, the end sign & the procedures that write the act's lists ----

# the arena's three hidden monitors (Obj_HiddenMonitor in act 1's span), which the landed sign checks
def _monitor_rows(c):
    if not c['has'](1):
        return []
    first, last = c['spans'][1]['objects']
    rows = c['rows']
    return [n for n in range(first, last + 1) if rows[n - 1]['kind'] == 'monitor' and rows[n - 1].get('range') == 1]


MONITORS = hidden_monitors(rows=_monitor_rows)
# loc_51E42's Obj_EndSign at $32C0; the clear (actClear) & its stub follow engine/objects/end_sign.py
SIGN = end_sign(prefix='cnz', sign_x=lambda c: SIGN_X, shift=[SHIFT_X, SHIFT_Y], falling=MONITORS['falling'],
                landed=MONITORS['landed'])


def _floor_row(c):
    return next((i + 1 for i, row in enumerate(c['rows']) if row['kind'] == 'bg-floor'), 0)


# Background_collision_flag's stand-in (marble garden's bg-floor rows): one solid box under the arena
# plane's floor plateau, pushed after the hidden monitor at x $32E0; it starts & reloads off
def _child_rows(row, o, act, *, rows, **_):
    if act == 1 and o['id'] == 128 and o['x'] == FLOOR_ANCHOR:
        rows.append({**row, 'kind': 'bg-floor', 'parent': 0, 'subtype': 0, 'x': SIGN_X, 'origin_x': SIGN_X,
                     'active': 0, 'visible': 0, 'width': 0xC0, 'top': FLOOR_HALF, 'range': 0, 'enemy': 0, 'frame': 0,
                     'flip': 1, 'flip_y': 1})


# the copy (loc_51DAE), the cells the events write & their level values, and the floor chunks' words for the reset
def _declarations(c):
    if not c['has'](1):
        return []
    catalog, decoded = c['catalog'], c['decoded']['act1']['collision']
    layout, tiles = decoded['layout'], decoded['tiles']
    twins = catalog['cellTable']['arenaTwins']
    floor_chunks = twins['chunks']
    (box,) = catalog['arenaFloor']['boxes']
    # the hole & the reset index the floor chunks from the first & each chunk's two twins (arena_rows)
    if floor_chunks != list(range(floor_chunks[0], floor_chunks[0] + 3)) or len(twins['first']) != 2:
        raise ValueError('Carnival Night arena floor must be three consecutive chunks w/ two twin sets')
    rows = [i for i, row in enumerate(c['rows']) if row['kind'] == 'bg-floor']
    if len(rows) != 1 or (box['left'], box['right']) != (SIGN_X - 0xC0, SIGN_X + 0xC0):
        raise ValueError('Carnival Night act 1 needs one bg-floor row under the arena floor box')
    if floor_chunks != [layout[_at(FLOOR_ROW, FLOOR_COLUMN + j) - 1] for j in range(3)]:
        raise ValueError('Carnival Night arena floor chunks are not the layout\'s')
    cells = catalog['arenaCopy']['cells']
    if any(layout[_at(cell['fgRow'], cell['fgColumn']) - 1] != cell['before'] for cell in cells):
        raise ValueError('Carnival Night arena copy cells do not hold the layout\'s chunks')
    written = _written(cells)
    first = floor_chunks[0] * 64
    # ? audio.py maps no sfx_GroundSlide (the hidden monitors' inert cue) yet, so it stays a silent message till then
    silent = [] if 'sfx_ground_slide' in {**ENGINE_EFFECTS, **ZONE_EFFECTS} else [
        {'id': 'sfx_ground_slide', 'kind': 'broadcast', 'name': 'sfx_ground_slide'}]
    return [
        *silent,
        list_('cnz_ev_copy_at', [_at(cell['fgRow'], cell['fgColumn']) for cell in cells]),
        list_('cnz_ev_copy_chunk', [cell['chunk'] for cell in cells]),
        list_('cnz_ev_layout_at', written), list_('cnz_ev_layout_was', [layout[n - 1] for n in written]),
        list_('cnz_ev_tiles', tiles[first:first + 64 * len(floor_chunks)]),
    ]


# every act 1 layout item the events write (door, wall & copy), which the reset puts back
def _written(cells):
    return sorted({_at(*DOOR), *(_at(r, WALL_COLUMN) for r in range(WALL_ROWS)),
                   *(_at(cell['fgRow'], cell['fgColumn']) for cell in cells)})


# CNZ1_ScreenEvent's hole: the 32 px cell under (cnz_hole_x, _y) loses its 2x2 blocks in the chunk's words & its
# art in each floor row & twin (cnz_arena_cells, zones/carnival-night/docs/NOTES.md#arena_rows); then cnz_arena_lower is
# $20 for each fully empty floor line from $300 down. detail: zones/carnival-night/docs/NOTES.md#cnz_arena_hole
def _hole(c):
    hx, hy, chunk, at = V.cnz_hole_x, V.cnz_hole_y, V.cnz_ev_chunk, V.cnz_ev_floor
    cell_x, cell_y = floor(hx / 32) % 4, floor(hy / 32) % 4
    first = c['catalog']['cellTable']['arenaTwins']['chunks'][0]
    blank = L.cnz_arena_blank[1]
    return procedure('cnz_arena_hole', [when((hx > 0) | (hy > 0), [
        chunk.set(L.act1_layout[floor(hy / 128) * WIDTH + floor(hx / 128) + 1]), at.set(chunk - first),
        when(~(at < 0) & (at < 3), [
            V.cnz_ev_word.set(chunk * 64 + cell_y * 16 + cell_x * 2 + 1),
            *(L.act1_chunk_tiles.replace(V.cnz_ev_word + d, 0) for d in (0, 1, 8, 9)),
            V.cnz_ev_cell.set(cell_y * 4 + cell_x),
            *(L.cnz_terrain_low_cell.replace(L.cnz_arena_cells[at + 1 + 3 * k] + V.cnz_ev_cell, blank)
              for k in range(3)),
            V.cnz_arena_art.change(1), V.cnz_arena_dirty.set(1),
        ]),
        hx.set(0), hy.set(0),
        _lines(),
    ])])


# loc_51C38: from line $300 down, a line whose top block row is empty in all three floor chunks lowers the boss $20
def _lines():
    line, go, hit, word = V.cnz_ev_line, V.cnz_ev_go, V.cnz_ev_hit, V.cnz_ev_word

    def chunk_line(j):
        return [word.set(L.act1_layout[_at(FLOOR_ROW, FLOOR_COLUMN + j)] * 64 + line * 16 + 1),
                repeat(8, [when(~L.act1_chunk_tiles[word].eq(0), [hit.set(1)]), word.change(1)])]

    return [V.cnz_arena_lower.set(0), line.set(0), go.set(1), repeat(4, [when(go.eq(1), [
        hit.set(0), *(chunk_line(j) for j in range(3)),
        when(hit.eq(0), [V.cnz_arena_lower.change(0x20), line.change(1)], else_=[go.set(0)]),
    ])])]


# Obj_CNZMinibossScrollInit (FG row 4 col $63 <- row 5's, BG col 4 rows 1-2 <- row 0's), Wait2's wall (FG col $67
# rows 0-6 <- 0) & loc_51DAE's copy (the catalog's arenaCopy cells, BG -> FG, then y += $1C0 native)
def _layout_writes(c):
    j, plane = V.cnz_ev_j, c['catalog']['arenaPlane']['widthChunks']
    copies = len(c['catalog']['arenaCopy']['cells'])
    written = [V.cnz_layout_epoch.change(1), V.cnz_arena_dirty.set(1)]
    return [
        procedure('cnz_scroll_init', [
            L.act1_layout.replace(_at(*DOOR), L.act1_layout[_at(DOOR[0] + 1, DOOR[1])]),
            *(L.cnz_arena_bg.replace(r * plane + BG_DOOR_COLUMN + 1, L.cnz_arena_bg[BG_DOOR_COLUMN + 1])
              for r in BG_DOOR_ROWS),
            *written,
        ]),
        procedure('cnz_wall_clear', [
            *(L.act1_layout.replace(_at(r, WALL_COLUMN), 0) for r in range(WALL_ROWS)), *written,
        ]),
        procedure('cnz_arena_copy', [
            j.set(1), repeat(copies, [L.act1_layout.replace(L.cnz_ev_copy_at[j], L.cnz_ev_copy_chunk[j]), j.change(1)]),
            *written, V.cnz_bg_collision.set(0), V.cnz_bg_acc.set(0), V.cnz_bg_offset.set(0),
            shift_frame(0, -RISE_END, with_sidekick=characters_live(c['view'])),
        ]),
    ]


# the box's top tracks the plateau: fg y = plane top + $100 - cnz_bg_offset; its dy is this tick's rise, which the
# standing carry (engine/objects/runtime.py objects_motion) moves sonic by; off w/ Background_collision_flag
def _floor_tick(c):
    row, y = _floor_row(c), V.cnz_ev_y
    (box,) = c['catalog']['arenaFloor']['boxes']
    return procedure('cnz_bg_floor_tick', [when(V.cnz_bg_collision.eq(1), [
        y.set(V.cnz_bg_offset - (box['planeTop'] + PLANE_Y + FLOOR_HALF)),
        when(get('active', row).eq(1), [put('dy', y - get('y', row), row)],
             else_=[put('dy', 0, row), put('active', 1, row)]),
        put('y', y, row),
    ], else_=[when(get('active', row).eq(1), [put('active', 0, row), put('dy', 0, row)])])])


# the level restart (begin_stage, a respawn, the act switch's objects_reset) reloads act 1's layout, chunks & art and
# zeroes every event; bounds the events moved go back to the act's w/ the camera
def _reset(c):
    j, plane = V.cnz_ev_j, c['catalog']['arenaPlane']
    bg_was = [plane['layout'][r * plane['widthChunks'] + BG_DOOR_COLUMN] for r in BG_DOOR_ROWS]
    floor_chunks = c['catalog']['cellTable']['arenaTwins']['chunks']
    first, words, cells = floor_chunks[0] * 64, 64 * len(floor_chunks), 16 * 3 * len(floor_chunks)
    restore = [
        j.set(1), repeat(len(_written(c['catalog']['arenaCopy']['cells'])), [
            L.act1_layout.replace(L.cnz_ev_layout_at[j], L.cnz_ev_layout_was[j]), j.change(1),
        ]),
        *(L.cnz_arena_bg.replace(r * plane['widthChunks'] + BG_DOOR_COLUMN + 1, was)
          for r, was in zip(BG_DOOR_ROWS, bg_was)),
        j.set(1), repeat(words, [L.act1_chunk_tiles.replace(first + j, L.cnz_ev_tiles[j]), j.change(1)]),
        j.set(0), repeat(cells, [
            L.cnz_terrain_low_cell.replace(L.cnz_arena_cells[floor(j / 16) + 1] + j % 16, L.cnz_arena_saved[j + 1]),
            j.change(1),
        ]),
        V.cnz_layout_epoch.change(1), V.cnz_arena_art.change(1), V.cnz_arena_dirty.set(0),
    ]
    row = _floor_row(c)
    return procedure('cnz_events_reset', [
        when(V.cnz_arena_dirty.eq(1), restore),
        *(V[name].set(0) for name in RESET_SCALARS),
        put('active', 0, row), put('dy', 0, row),
        for_act(c['acts'], 1, [when(V.cnz_bounds_moved.eq(1), [
            *act_bounds(c['view']['halfWidth']).values(), call('camera_reset'),
        ])]),
        V.cnz_bounds_moved.set(0),
    ])


def _procedures(c):
    if not c['has'](1):
        return []
    return [_hole(c), *_layout_writes(c), _floor_tick(c), _reset(c)]


# loc_1B6CA's restart clears Object_RAM & Object_respawn_table: the sign & its stub go (the sign's own respawn tail) &
# act 1's hidden monitors wait again
def _respawn_tail(c):
    if not c['has'](1):
        return []
    return [call('cnz_events_reset'), SIGN['objects']['respawnTail'](c),
            for_act(c['acts'], 1, MONITORS['reset'](c))]


# ? the catalog holds no signpost art yet (Map_EndSigns); until
# it does the sign & its stub run unseen, every other effect drawn as before
def _spawn_effect_tail(c):
    if not c['has'](1):
        return []
    # the engine's sign tail takes every state past 9; act 2's bubbles (kinds/act2_story.py, 15-17) stay out of it
    signed = (V.obj_effect_type > 9) & (V.obj_effect_type < 12)
    tail = when(signed, [SIGN['objects']['spawnEffectTail'](c)])
    if any(o.get('kind') == 'signpost' for o in c['catalog']['objects']):
        return tail
    slot = V.obj_projectile_slot
    return [tail, when(signed, [put('visible', 0, slot)], else_=[put('visible', 1, slot)])]


# the events' object family (objects.py FAMILIES): the bg-floor row, the end sign w/ the hidden monitors, and the
# procedures that write act 1's layout, chunk & cell lists
events = {
    'solidKinds': ['bg-floor'], 'invisible': ['bg-floor'],
    'childRows': _child_rows,
    'retained': lambda row, rows=None: row['kind'] == 'bg-floor',
    'declarationsAfterSprings': _declarations,
    # the box moves before the standing carry reads its dy
    'afterWindow': lambda c: for_act(c['acts'], 1, [call('cnz_bg_floor_tick')]) if c['has'](1) else [],
    'resetTail': lambda c: [call('cnz_events_reset')] if c['has'](1) else [],
    'respawnTail': _respawn_tail,
    'spawnEffectTail': _spawn_effect_tail,
    'projectileTail': lambda c: SIGN['objects']['projectileTail'](c),
    'proceduresAfterEffects': lambda c: SIGN['objects']['proceduresAfterEffects'](c),
    'proceduresAfterContacts': _procedures,
}


# ---- the game side: the per-tick machine, the clear, the sign's results & the act switch ----

# CNZ1_ScrollToYStart(d0): the top bound ratchets down to min(Camera_Y_pos, d0), never back up
def _scroll_to_y_start(d0):
    top = 0 - V.s3k_cam_max_y - 0x70
    return [
        when(_camera_top() < d0, [V.cnz_ev_d1.set(_camera_top())], else_=[V.cnz_ev_d1.set(d0)]),
        when(V.cnz_ev_d1 > top, [V.s3k_cam_max_y.set(0 - V.cnz_ev_d1 - 0x70), V.cnz_bounds_moved.set(1)]),
    ]


def _advance():
    return [V.cnz_bg_acc.change(V.cnz_bg_speed), V.cnz_bg_offset.set(floor(V.cnz_bg_acc))]


# Obj_CNZMinibossScrollControl: each routine that moves on falls into the next in the same tick, as the source's do;
# the offset is Events_bg+$08's whole part (cnz_bg_acc holds its 16.16 value in px)
def _scroll_control():
    scroll, aligned = V.cnz_scroll, (V.cnz_bg_offset % 256) < 4
    wait2_done = [
        # the offset keeps its low byte (move.w d0) & its fraction; bottom bound to $1000, BG collision, routine $C
        V.cnz_bg_acc.change(V.cnz_bg_offset % 256 - V.cnz_bg_offset), V.cnz_bg_offset.set(floor(V.cnz_bg_acc)),
        V.cnz_bottom_ease.set(1), V.cnz_bg_collision.set(1), V.cnz_bg.change(4), call('cnz_wall_clear'),
        scroll.set(WAIT3),
    ]
    return [
        when(scroll.eq(WAITING) & (V.cnz_scroll_start > 1), [
            V.cnz_scroll_start.set(0), call('cnz_scroll_init'), scroll.set(MAIN),
        ]),
        # routine Main: the miniboss's defeat (Events_fg_5) moves on, else the speed ramps to 4 px a tick
        when(scroll.eq(MAIN), [when(V.cnz_boss_defeated > 1, [V.cnz_boss_defeated.set(0), scroll.set(WAIT)], else_=[
            when(V.cnz_bg_speed < TOP_SPEED, [V.cnz_bg_speed.change(RAMP)]), *_advance(),
        ])]),
        when(scroll.eq(WAIT), [when(aligned, [scroll.set(SLOW)], else_=_advance())]),
        when(scroll.eq(SLOW), [when(V.cnz_bg_speed > SLOW_SPEED, [V.cnz_bg_speed.change(0 - BRAKE), *_advance()],
                                    else_=[scroll.set(WAIT2)])]),
        when(scroll.eq(WAIT2), [when(aligned, wait2_done, else_=_advance())]),
        # Wait3: 1 px a tick to $1C0, then the flag CNZ1BGE_AfterBoss waits for
        when(scroll.eq(WAIT3), [when(~(V.cnz_bg_offset < RISE_END), [V.cnz_bg_signal.set(1), scroll.set(GONE)],
                                     else_=_advance())]),
        # the controller's slot runs before the miniboss's, so a flag boss.py raises (1) is read next tick (2)
        when(V.cnz_scroll_start.eq(1), [V.cnz_scroll_start.set(2)]),
        when(V.cnz_boss_defeated.eq(1), [V.cnz_boss_defeated.set(2)]),
    ]


# CNZ1_BackgroundEvent, one routine a tick w/ the source's fall-throughs ($C -> $10 -> $14 -> $18) inline; bg y is
# Camera_Y_pos_BG_copy, which only BossStart reads, before CNZ1_BossLevelScroll2 rewrites it
def _bg_machine(c):
    switch = max(SWITCH_X, PLANE_X + c['half'] - 0xA0)
    bg, timer = V.cnz_bg, V.cnz_bg_timer
    track = V.cnz_bg_y.set(_camera_top() - PLANE_Y + V.cnz_bg_offset)
    sign = [*_scroll_to_y_start(REFRESH_TOP), timer.change(1),
            when(timer.eq(REFRESH_TICKS + 1), [call('cnz_signpost_spawn'), bg.set(TRANSITION)])]
    copy = [*_scroll_to_y_start(ARENA_TOP), timer.change(1),
            when(timer.eq(REFRESH_TICKS + 1), [call('cnz_arena_copy'), bg.set(REFRESH2), timer.set(0), *sign])]
    cases = [
        # routine Normal: at the switch, Pal_CNZMiniboss & the top bound $1C0; the min x holds there so a wide view never
        # shows left of $2F80 (S3AIR's pin, no snap)
        (NORMAL, [when(~(V.camera_native_x < cx(switch)), [
            V.cnz_arena_palette.set(1), V.s3k_cam_max_y.set(cy(ARENA_TOP)), V.s3k_cam_min_x.set(cx(switch)),
            V.cnz_bounds_moved.set(1), bg.set(BOSS_START), track,
        ])]),
        (BOSS_START, [*_scroll_to_y_start(ARENA_TOP), when(~(V.cnz_bg_y < BOSS_BG_Y), [bg.set(BOSS)]), track]),
        (BOSS, _scroll_to_y_start(ARENA_TOP)),
        # AfterBoss: Wait3's flag starts FGRefresh in the same tick
        (AFTER, [*_scroll_to_y_start(ARENA_TOP), when(V.cnz_bg_signal > 0, [
            V.cnz_bg_signal.set(0), bg.set(REFRESH), timer.set(0), *copy,
        ])]),
        (REFRESH, copy),
        (REFRESH2, sign),
    ]
    chain = []
    for routine, body in reversed(cases):
        chain = [when(bg.eq(routine), body, else_=chain)]
    return chain


# a flaw fix: from the rise to the copy the wall col $67 held is gone, so sonic stops at x $3375;
# Do_ResizeEvents draws the bottom bound to Wait2's $1000 2 px a tick, 8 while sonic is in the air near it
def _rise_limits():
    bottom = 0 - V.s3k_cam_min_y - 0x70
    return [
        when((V.cnz_bg.eq(AFTER) | V.cnz_bg.eq(REFRESH)) & (V.player_x > CLAMP_X), [
            V.player_x.set(CLAMP_X), when(V.vx > 0, [V.vx.set(0), V.ground_speed.set(0)]),
        ]),
        when(V.cnz_bottom_ease.eq(1), [
            when(~(_camera_top() + 8 < bottom) & ~V.grounded, [V.s3k_cam_min_y.change(-8)],
                 else_=[V.s3k_cam_min_y.change(-2)]),
            V.cnz_bounds_moved.set(1),
            when(~(bottom < BOTTOM_TARGET), [V.s3k_cam_min_y.set(cy(BOTTOM_TARGET)), V.cnz_bottom_ease.set(0)]),
        ]),
    ]


# act 1's events after the player moves: CNZ1_ScreenEvent's hole (cnz_hole_x/_y, written by boss.py), the scroll
# controller (an object after the miniboss in the source), the background machine, then the rise's limits
def _events(c):
    return [call('cnz_arena_hole'), *_scroll_control(), *_bg_machine(c), *_rise_limits()]


# the part's own scalars: the offset's 16.16 value, bg y, the refresh count, Wait3's flag, the bottom bound's ease,
# whether the events moved a bound, whether a list differs from the level's, the card's drawn hold & the switch's
# saved bounds, then the procedures' scratch
def _stage_state(c):
    if not c['has'](1):
        return {}
    names = ['cnz_bg_acc', 'cnz_bg_y', 'cnz_bg_timer', 'cnz_bg_signal', 'cnz_bottom_ease', 'cnz_bounds_moved',
             'cnz_arena_dirty', 'cnz_card', 'cnz_saved_min_x', 'cnz_saved_max_x', 'cnz_saved_top', 'cnz_saved_bottom',
             'cnz_ev_d1', 'cnz_ev_chunk', 'cnz_ev_floor', 'cnz_ev_word', 'cnz_ev_cell', 'cnz_ev_j', 'cnz_ev_line',
             'cnz_ev_go', 'cnz_ev_hit', 'cnz_ev_y']
    return {name: 0 for name in names}


# loc_51E42's sign & Obj_CNZMinibossEndGo's music: the level music returns at MUSIC_RETURN & the sign's face starts the
# results; the sign itself drops from the background machine (cnz_signpost_spawn)
def _transition_sign(c):
    if not c['has'](1):
        return []
    return when(V.s3k_transition_state.eq(1), [
        when(V.s3k_transition_ticks.eq(MUSIC_RETURN), [broadcast('music_start')]),
        when(V.s3k_transition_sign.eq(3), [call('s3k_results_start')]),
    ])


# act 1's results switch to act 2 w/ the arena's bounds saved first (the load resets them)
def _results_done(c, clear):
    if not c['both']:
        return clear
    return when(V.s3k_act.eq(1), [
        V.cnz_saved_min_x.set(V.s3k_cam_min_x), V.cnz_saved_max_x.set(V.s3k_cam_max_x),
        V.cnz_saved_top.set(V.s3k_cam_max_y), V.cnz_saved_bottom.set(V.s3k_cam_min_y), call('cnz_act_switch'),
    ], else_=clear)


# CNZ1BGE_DoTransition: act 2 loads under the arena & the world moves by (-$3000, +$200 native); the bounds move
# w/ it (min/max x, top & the eased bottom). adaptation (marble garden & hydrocity's): the swap
# waits for the results; objects_reset (cnz_act_switch_objects) clears the events, the lock goes here
# * the checkpoint's record is saved here w/ act 2's own bottom (engine/objects/end_sign.py act_relabel's way): the clock's
# save this tick would keep the arena's, which a death before a star post would then restore
def _after_results_start(c):
    if not c['both']:
        return []
    return [act_switch(
        prefix='cnz', shift=[SHIFT_X, SHIFT_Y], free=True,
        keep=[V.s3k_boss_camera_lock.set(0)],
        then=[V.s3k_cam_min_x.set(V.cnz_saved_min_x + SHIFT_X), V.s3k_cam_max_x.set(V.cnz_saved_max_x + SHIFT_X),
              V.s3k_cam_max_y.set(V.cnz_saved_top + SHIFT_Y), V.s3k_cam_min_y.set(V.cnz_saved_bottom + SHIFT_Y),
              call('s3k_checkpoint_save'), V.s3k_saved_cam_min_y.set(180 - V.s3k_height_px),
              V.cnz_card.set(1)],
    )]


# Obj_EndSignControlDoStart: under act 2's card sonic stays in the shifted screen's bounds (Sonic_LevelBound);
# after 120 ticks Change_Act2Sizes eases the bounds out (easeTargets)
def _transition_tail(c):
    if not c['both']:
        return []
    return for_act(c['acts'], 2, [when(V.s3k_transition_state.eq(3), [
        *level_bound(bound_left(), bound_right()),
        when(V.s3k_transition_ticks > CARD_TICKS, [
            V.s3k_transition_state.set(0), V.s3k_transition_ticks.set(0), V.s3k_cam_ease.set(1), V.cnz_card.set(0),
        ]),
    ])])


# the drawn view holds the arena centre ($32C0, $2C0 after the shift) under the card; the native camera keeps
# the source's box
def _camera_lock(c):
    if not c['both']:
        return []
    return for_act(c['acts'], 2, [when(V.cnz_card.eq(1), [V.camera_x.set(SIGN_X + SHIFT_X)])])


# the part's game fields (game.py PARTS); boss.py's side of the handshake: zones/carnival-night/docs/NOTES.md#events_game
events_game = {
    'stageState': _stage_state,
    'gameProcedures': lambda c: [procedure('cnz_events_tick', _events(c))] if c['has'](1) else [],
    'playTail': lambda c: for_act(c['acts'], 1, [call('cnz_events_tick')]) if c['has'](1) else [],
    'cameraLock': _camera_lock,
    # the miniboss's clear fades the music & waits for the sign; act 2's clear goes straight to the results
    'actClear': SIGN['game']['actClear'],
    'transitionSign': _transition_sign,
    'resultsDone': _results_done,
    'afterResultsStart': _after_results_start,
    'transitionTail': _transition_tail,
    # Change_Act2Sizes' top ($580, LevelSizes CNZ2's ystart) is CNZ2_ScreenEvent's left of $940; the rest are the act's
    'easeTargets': lambda c: {'maxY': screen_top()},
}
