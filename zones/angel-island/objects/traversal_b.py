# zones/angel-island/objects/traversal_b.py
# angel island's traversal family b: rocks, trigger walls, bridges, logs, buttons, still & front sprites, hidden monitors

from engine.core.tables import read_table
from engine.player import assist
from engine.core.acts import for_act
from engine.core.blocks import V, broadcast, call, change, floor, list_, procedure, repeat, scalar, set_, when
from engine.player.characters import P2, characters_live
from engine.core.js_compat import js_string
from engine.objects.kinds import in_source_range, source_range_offset, zone_kinds
from engine.objects.rows import abs_, all_, any_, get, item, near, on_screen, put
from engine.objects.runtime import carried_by_tails, over_top
from zones.angel_island.objects.common import (PIECE_STATE, SINE, SINE_LIST, floor_distance, level_frame, rows_of,
                                             sine_declaration, spawn_piece)

# * shared flags by source name: walls, buttons & act 2's drain read
# Level_trigger_array byte 0 as engine/world/water.py's latch; the act 2 events family writes the boss & cutscene FLAGS
LEVEL_TRIGGER_0 = 's3k_water_latch'
FLAGS = {'burnBridge': 'aiz_fire_bridge_burn', 'lowerDrawbridge': 'aiz_drawbridge_lower', 'dropDrawbridge': 'aiz_drawbridge_drop'}
# Water_entered_counter: + 1 each tick sonic's in_water flips (afterContacts); the spiked logs compare their own copy
WATER_ENTERED = 'aiz_water_entered'


# 8.8 fixed point to px/tick; scratch y points up, so a native y speed or gravity changes sign at its use
def _s88(n):
    return n / 256


# MoveSprite's $38 gravity in px/tick^2
GRAVITY = _s88(0x38)
OFF = -100000


# a row that goes inactive drops its stander, since the standing carry would keep applying its last dx & dy
def _leave(row, *, partner=None):
    blocks = [put('active', 0, row), when(V.obj_standing.eq(row), [V.obj_standing.set(0)])]
    if partner is not None:
        blocks.append(when(partner.eq(row), [partner.set(0), P2.grounded.set(0)]))
    return blocks


# byte_1F9D0: each rock frame's half width & height (SolidObjectFull d1 = width + $B, d2 = height)
ROCK_BOX = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'ROCK_BOX', list, 3)
# the rock routines by subtype: 0 plain, 1 top-break, 2 pushable, 3 side-break; the knuckles-only side break (bit 7) &
# knuckles-stand ($F) rocks are plain solids for sonic
ROCK = {'plain': 0, 'top': 1, 'push': 2, 'side': 3}


def _rock_mode(subtype):
    if subtype & 15 == 15:
        return ROCK['plain']
    if subtype & 4:
        return ROCK['plain'] if subtype & 0x80 else ROCK['side']
    if subtype & 8:
        raise ValueError(f'Angel Island rock subtype ${subtype:x} takes the unported bottom-break routine')
    if subtype & 3 == 3:
        raise ValueError(f'Angel Island rock subtype ${subtype:x} is both top-break & pushable')
    return ROCK['top'] if subtype & 1 else ROCK['push'] if subtype & 2 else ROCK['plain']


# off_2026E: each frame's piece offsets (native x, y); off_202E4's top-break speeds by frame, & the side break's
# word_202F4 (rock left of sonic, pieces fly left) or word_20314 (flying right), first n entries
ROCK_OFFSETS = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'ROCK_OFFSETS', list, 3)
FLY_LEFT = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'FLY_LEFT', list, 8)
FLY_RIGHT = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'FLY_RIGHT', list, 8)
TOP_SPEEDS = [FLY_LEFT, read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'TOP_SPEEDS_1', list, 5),
              read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'TOP_SPEEDS_2', list, 4)]


# * the burst table: variant 3 * way + frame (way 0 top-break, 1 flying left, 2 flying right) starts at its start entry
# & runs the frame's piece count; offsets & speeds in scratch's y-up frame, piece k drawing frame 3 + (k mod 4)
def _rock_bursts():
    entries, starts = [], []
    for speeds in [TOP_SPEEDS, [FLY_LEFT, FLY_LEFT, FLY_LEFT], [FLY_RIGHT, FLY_RIGHT, FLY_RIGHT]]:
        for f in range(3):
            starts.append(len(entries) + 1)
            for k, (dx, dy) in enumerate(ROCK_OFFSETS[f]):
                vx, vy = speeds[f][k]
                entries.append({'dx': dx, 'dy': -dy, 'vx': _s88(vx), 'vy': -_s88(vy), 'frame': 3 + k % 4})
    return {'entries': entries, 'starts': starts, 'counts': [len(offsets) for offsets in ROCK_OFFSETS]}


_ROCK_BURSTS = _rock_bursts()


# sub_2013A: the rock's pieces leave its position w/ sfx_Collapse; way is a scratch value (0, 1 or 2)
def _rock_break(c, row, way):
    return [
        V.aiz_tb_k.set(item('aiz_tb_rock_start', 3 * way + get('frame', row) + 1)),
        repeat(item('aiz_tb_rock_count', get('frame', row) + 1), [
            *spawn_piece(c, state=PIECE_STATE['rock-debris'], frame=item('aiz_tb_rock_frame', V.aiz_tb_k),
                         x=get('x', row) + item('aiz_tb_rock_dx', V.aiz_tb_k), y=get('y', row) + item('aiz_tb_rock_dy', V.aiz_tb_k),
                         vx=item('aiz_tb_rock_vx', V.aiz_tb_k), vy=item('aiz_tb_rock_vy', V.aiz_tb_k), gravity=_s88(0x18)),
            V.aiz_tb_k.change(1),
        ]),
        *_leave(row), broadcast('sfx_collapse'),
    ]


# the rock break procedure (proceduresAfterContacts) for platform row `row` & burst way `way`
def _break_rock(row, way):
    return [V.aiz_tb_row.set(row), V.aiz_tb_way.set(way), call('aiz_tb_rock_break')]


# ObjCheckFloorDist: the rock's bottom snaps onto the floor within 16 px either way
_SNAP_ROCK = [
    *floor_distance(get('x'), get('y') - get('top')),
    when(V.s3k_sensor_found, [put('y', get('y') - V.s3k_sensor_distance)]),
]

# the collapsing log bridges: SolidObjectTop d1 & the six logs' spacing (Obj_AIZCollapsingLogBridge, loc_2ADA8)
LOG_BRIDGE = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'LOG_BRIDGE', dict, 2)
LOG_FRAMES = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'LOG_FRAMES', list, 6)
# byte_2B548: each drawbridge segment's wait before it falls (the 8-segment child, then the 4-segment one)
DRAWBRIDGE_WAITS = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'DRAWBRIDGE_WAITS', list, 12)
# byte_2B88E: the spiked log's idle rock, a step every 24 ticks
SPIKED_IDLE = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'SPIKED_IDLE', list, 6)
# Obj_AnimatedStillSprite: Ani_AnimatedStillSprites' frames by subtype, 4 ticks each
ANIMATED_STILL = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'ANIMATED_STILL', list, 2)


# word_2B566: the falling log spawner's period (mask + 1) by low nybble
def _log_period(n):
    return 2 ** (n + 1)


# off_2C24E: the foreground plant's parallax divisor 2^s by mode (mode 0 stays put)
PLANT_DIVISOR = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'PLANT_DIVISOR', dict, 6)
# the knuckles route's end-boss arena: act 2 index -> id
KNUCKLES_ROUTE = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'KNUCKLES_ROUTE', dict, 5)

# * port adaptation (presentation.py menuExtras draws it): the rock cue teaches each act's first side-break (1) &
# top-break (2) main-route rock while it stands & sonic is in its CUE_REACH / BELOW / ABOVE box; 0 shows nothing
ROCK_CUE = 'aiz_rock_cue'
CUE_REACH, CUE_BELOW, CUE_ABOVE = 256, 80, 240
# each act's cued rocks by placement index & routine: the first the tours' route has to break by spin dash & by jump;
# rocks earlier by x sit off that route
CUE_ROCKS = {
    act: [[cue, index, ROCK[mode]] for cue, index, mode in entries]
    for act, entries in read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'CUE_ROCKS', dict, 2).items()
}


# an act's object & ring spans (c['spans'] is keyed by act; a json case's keys are strings)
def _span(c, act):
    spans = c['spans']
    return spans[act] if act in spans else spans[str(act)]


def _rock_cue(c):
    cues = []
    for act in c['acts']:
        first, last = _span(c, act)['objects']
        rows = c['rows']
        tests = []
        for cue, index, mode in CUE_ROCKS[act]:
            found = next((i for i, row in enumerate(rows[first - 1:last]) if row.get('source') == index), -1)
            n = first + found
            rock = rows[n - 1] if 0 <= n - 1 < len(rows) else None
            if rock is None or rock.get('kind') != 'rock' or rock.get('state') != mode:
                raise ValueError('Angel Island act ' + js_string(act) + ' placement ' + js_string(index) + ' is not the cued rock')
            tests.append(when(all_(get('active', n) > 0, abs_(V.player_x - rock['x']) < CUE_REACH,
                                   V.player_y > rock['y'] - CUE_BELOW, V.player_y < rock['y'] + CUE_ABOVE),
                              [set_(ROCK_CUE, cue)]))
        cues.append(when(V.s3k_act.eq(act), tests) if c['both'] else tests)
    return cues


# SolidObjectTop's landing as engine/objects/runtime.py's s3k_platform_contact tests it, for the platform row in hand
def _landing(row):
    return all_(
        get('active', row) > 0, over_top(get('x', row), get('width', row) + 8),
        ~(V.vy > get('dy', row)) | ~(V.vy > 0),
        V.previous_y - V.collision_radius > V.obj_platform_top - 4, V.player_y - V.collision_radius < V.obj_platform_top + 3,
    )


# a log or drawbridge piece waits drawn in place, then falls w/ MoveSprite until off screen; a fire log shows frame 3 as
# its wait ends & burns through frames 3-7 every 4 ticks while it falls (loc_2AEBA, loc_2AF22, loc_2B42A)
def _fragment_fall(c, *, mx, my, burn=False):
    return when(get('state').eq(1), [
        when(get('timer') > 0, [put('timer', get('timer') - 1), when(get('timer').eq(0), [put('frame', 3)]) if burn else []], else_=[
            when(get('cooldown').eq(0), [
                put('cooldown', 4), put('frame', get('frame') + 1), when(get('frame') > 7, [put('frame', 3)]),
            ]) if burn else [],
            put('y', get('y') + get('vy')), put('vy', get('vy') - GRAVITY),
            when(~on_screen(c, mx, my), [put('active', 0)]),
        ]),
    ])


# loc_2B6A0: a log falls 1 px a tick from its spawn tick (timer) until Water_level, holds there 60 ticks (vx the tick it
# landed) blinking every 4 (hidden on odd counts, still solid), then leaves w/ its splash; its y comes from the clock, so
# it runs the same near sonic (machineryMotion) or away from him (rowEach)
def _log_motion(chars=False):
    partner = P2.obj_standing if chars else None
    return [
        when(get('state').eq(0), [
            V.obj_ay.set(get('origin_y') - (V.stage_ticks - get('timer') + 1)),
            when(~(V.obj_ay > V.s3k_water_y), [
                put('state', 1), put('vx', V.stage_ticks - (V.s3k_water_y - V.obj_ay)), put('y', V.s3k_water_y),
            ], else_=[put('y', V.obj_ay)]),
        ]),
        when(get('state').eq(1), [
            V.obj_ax.set(V.stage_ticks - get('vx')),
            when(V.obj_ax > 59, _leave(V.obj_i, partner=partner),
                 else_=[put('visible', 1 - floor((V.obj_ax + 1) / 4) % 2)]),
        ]),
    ]


# loc_2B72C: the splash follows its log, frames 1, 2, 3, 0 every 4 ticks from the spawn
def _splash_motion(log_rows, splash_rows):
    return [
        V.obj_ax.set(V.obj_i - splash_rows[0] + log_rows[0]),
        when(get('active', V.obj_ax).eq(0), [put('active', 0)], else_=[
            put('x', get('x', V.obj_ax)), put('y', get('y', V.obj_ax)),
            put('frame', (floor((V.stage_ticks - get('timer')) / 4) + 1) % 4),
        ]),
    ]


# a bridge stops taking landers: its top drops out of reach (home restores it) & standers are let go
def _shut(chars=False):
    blocks = [put('top', OFF), when(V.obj_standing.eq(V.obj_i), [V.obj_standing.set(0)])]
    if chars:
        blocks.append(when(P2.obj_standing.eq(V.obj_i), [P2.obj_standing.set(0)]))
    return blocks


# Delete_Sprite_If_Not_In_Range's x test on x, sized to the view (engine/objects/kinds.py source_range_offset);
# aiz_tb_range keeps the offset so the test is one compare
def _range_of(view, x):
    return [V.aiz_tb_range.set(source_range_offset(view, x))]


def _range_holds(view):
    return in_source_range(view, V.aiz_tb_range)


def _init_row(row, o, act=None, **_):
    kind = row['kind']
    # mapping frame subtype bits 4-6 & its box; state holds the routine
    if kind == 'rock':
        f = (o['subtype'] >> 4) & 7
        row.update(frame=f, width=ROCK_BOX[f][0], top=ROCK_BOX[f][1], state=_rock_mode(o['subtype']))
    # Map_AIZBreakableWall frame subtype & $F, SolidObjectFull $10 + $B by $28; every AIZ wall has bit 7 (trigger wall)
    if kind == 'breakable-wall':
        if not o['subtype'] & 0x80:
            raise ValueError(f'Angel Island breakable wall subtype ${o["subtype"]:x} would break; only trigger walls are ported')
        zone_kinds['breakable-wall']['init'](row, o, {'width': lambda _frame: 16, 'top': 40})
    # width $80; range is the frame count ((subtype & $F) + $10); the slope is the top (platformContactHead), so the
    # engine's flat landing never takes it
    if kind == 'flipping-bridge':
        row.update(width=0x80, top=OFF, range=(o['subtype'] & 15) + 16)
    # subtype bit 7 is the fire bridge (Map_AIZDrawBridgeFire), its own kind for the draw; d3 8
    if kind == 'collapsing-log-bridge':
        if o['subtype'] & 0x80:
            row['kind'] = 'fire-log-bridge'
        row.update(width=LOG_BRIDGE[row['kind']]['width'], top=8)
    # the spawner's period & its phase (high nybble << max(n - 3, 0)) on the level clock
    if kind == 'falling-log-spawner':
        n = o['subtype'] & 15
        row.update(range=_log_period(n), state=(o['subtype'] >> 4) << max(n - 3, 0))
    # SolidObjectFull $18 + $B by 8
    if kind == 'spiked-log':
        row.update(width=0x18, top=8)
    if kind == 'animated-still-sprite':
        row['frame'] = ANIMATED_STILL[o['subtype']][0]
    # raised: SolidObjectFull2 $13 by $60 at y - $68 (y + $68 y-flipped); range holds the starting angle ($C0, $40)
    if kind == 'drawbridge':
        row.update(width=8, top=0x60, y=row['y'] + (-0x68 if o.get('flipY') else 0x68), range=0x40 if o.get('flipY') else 0xc0)
    # SolidObjectFull $1B by 4 (the box sonic's radius widens), 4 px lower than placed
    if kind == 'button':
        row.update(width=16, top=4, y=row['y'] - 4)
    # frame subtype & $F; range the parallax divisor
    if kind == 'foreground-plant':
        mode = o['subtype'] >> 4
        if mode not in PLANT_DIVISOR:
            raise ValueError('Angel Island foreground plant mode ' + str(mode) + ' is not ported')
        row.update(frame=o['subtype'] & 15, width=16, range=PLANT_DIVISOR[mode])
    # Obj_HiddenMonitor: a monitor row w/ range 1 waits inactive & unseen for the landed end sign (engine/objects/end_sign.py's
    # hiddenMonitors hooks); ObjDat_HiddenMonitor's $280 stays once it pops, as loc_83760 enters
    # Obj_Monitor past the init that sets $180
    if o['id'] == 0x80:
        row.update(range=1, active=0, visible=0, priority=0x280)


# the bridges' children, placed as the source's child sprites; parent is the parent's row number
def _child_rows(row, o, act, *, rows, **_):
    parent = len(rows)

    def push(kind, k, fields):
        rows.append({**row, 'kind': kind, 'parent': parent, 'subtype': k, 'visible': 1, 'active': 1, 'state': 0, 'width': 8,
                     'top': 8, 'range': 0, **fields})

    # segment k at x - $70 + $20k, y + $20 - 8k (shallow: y + $10 - 4k), frame 2k & $F
    if row['kind'] == 'flipping-bridge':
        for k in range(8):
            base, step = (0x10, 4) if o['subtype'] & 0x80 else (0x20, 8)
            x, y = row['x'] - 0x70 + 0x20 * k, row['y'] - base + step * k
            push('flipping-bridge-segment', k, {'x': x, 'origin_x': x, 'y': y, 'origin_y': y, 'frame': (2 * k) & 15})
    if row['kind'] in LOG_BRIDGE:
        bridge = LOG_BRIDGE[row['kind']]
        for k, frame in enumerate(LOG_FRAMES):
            x = row['x'] + bridge['first'] + bridge['step'] * k
            push(bridge['log'], k, {'x': x, 'origin_x': x, 'frame': frame})
    # segment i stacked 16 (i + 1) px up from the base (down y-flipped), frame 1
    if row['kind'] == 'drawbridge':
        for i in range(12):
            y = row['origin_y'] + (-16 if o.get('flipY') else 16) * (i + 1)
            push('drawbridge-segment', i, {'x': row['origin_x'], 'y': y, 'origin_y': y, 'frame': 1})


def _declarations_after_springs(c=None):
    names = ['aiz_tb_slot', 'aiz_tb_log_next', 'aiz_tb_k', 'aiz_tb_range', 'aiz_tb_row', 'aiz_tb_way', 'aiz_water_was_in',
             WATER_ENTERED, *FLAGS.values(), ROCK_CUE]
    entries = _ROCK_BURSTS['entries']
    return [
        *[scalar(name) for name in names],
        sine_declaration(),
        # sine >> 5 at the spiked log's bob angles 0, 4, .. $40
        list_('aiz_tb_bob', [SINE[4 * k] >> 5 for k in range(17)]),
        list_('aiz_tb_spiked_idle', SPIKED_IDLE), list_('aiz_tb_drawbridge_wait', DRAWBRIDGE_WAITS),
        *[list_('aiz_tb_rock_' + name, [entry[name] for entry in entries]) for name in ['dx', 'dy', 'vx', 'vy', 'frame']],
        list_('aiz_tb_rock_start', _ROCK_BURSTS['starts']), list_('aiz_tb_rock_count', _ROCK_BURSTS['counts']),
    ]


# a new run clears the level's flags & pushes (S3K's level init); a pushed rock goes home
def _reset_tail(c):
    pushed = [n for n in rows_of(c, 'rock') if c['rows'][n - 1].get('state') == ROCK['push']]
    return [
        *[set_(flag, 0) for flag in FLAGS.values()], set_(WATER_ENTERED, 0), V.aiz_water_was_in.set(0),
        V.aiz_tb_log_next.set(0), set_(ROCK_CUE, 0),
        *[[put('range', 0, n), put('x', get('home_x', n), n), put('y', get('home_y', n), n)] for n in pushed],
    ]


# a death restarts the level, which reloads the end boss (kinds/act2_boss.py) w/ its flags clear: act 2's respawn
# zeroes FLAGS & reloads the rows they drive, the arena's fire bridge & drawbridge, each parent then its children
def _arena_reload(c):
    runs = [(n, 1 + len(LOG_FRAMES)) for n in rows_of(c, 'fire-log-bridge')]
    runs += [(n, 1 + len(DRAWBRIDGE_WAITS)) for n in rows_of(c, 'drawbridge')]
    reload = [[V.obj_i.set(first), repeat(count, [call('s3k_object_home'), V.obj_i.change(1)])] for first, count in runs]
    return for_act(c['acts'], 2, [*[set_(flag, 0) for flag in FLAGS.values()], *reload])


# the respawn's sonic is dry again (physics_reset), so the entry latch follows him: a death under water would
# otherwise count an entry on his first tick & dip every spiked log in reach
def _respawn_tail(c):
    return [V.aiz_water_was_in.set(V.in_water), _arena_reload(c) if c['has'](2) else []]


# a reload restores the boxes a collapse or the drawbridge changed, keeps a pushed rock's offset (the respawn byte) &
# leaves the pieces of a bridge that is gone
def _home_resets(c):
    live, kind_is = c['live'], c['rowIs']
    return [
        when(kind_is('collapsing-log-bridge'), [put('top', 8)]) if live('collapsing-log-bridge') else [],
        when(kind_is('fire-log-bridge'), [put('top', 8), put('width', LOG_BRIDGE['fire-log-bridge']['width'])])
        if live('fire-log-bridge') else [],
        when(kind_is('drawbridge'), [put('width', 8), put('top', 0x60)]) if live('drawbridge') else [],
        when(kind_is('spiked-log'), [put('range', 0)]) if live('spiked-log') else [],
        when(all_(kind_is('rock'), get('range') > 0), [put('x', get('home_x') - get('range')), _SNAP_ROCK])
        if live('rock') else [],
        *[when(kind_is(kind), [when(get('active', get('parent')).eq(0), [put('active', 0)])])
          for kind in ['log-bridge-log', 'fire-bridge-log', 'drawbridge-segment'] if live(kind)],
        when(kind_is('monitor') & get('range').eq(1), [put('active', 0), put('visible', 0)]) if live('monitor') else [],
    ]


def _machinery_motion(c, K=None):
    on_kind = c['onKind']
    chars = characters_live(c['view'])
    partner = P2.obj_standing if chars else None
    shut = _shut(chars)
    log_rows, splash_rows = rows_of(c, 'aiz-log'), rows_of(c, 'aiz-log-splash')
    if len(log_rows) != len(splash_rows):
        raise ValueError('Angel Island log & splash pools differ in size')
    # sub_200CC: a grounded sonic right of a pushable rock, pushing left against it, moves it & himself 1 px left on the
    # first tick & every 17th after, until 64 px; range keeps the push across reloads (the respawn byte)
    pushing = all_(
        V.grounded, V.input_axis < 0, V.player_x > get('x'),
        abs_(V.player_x - (get('x') + (get('width') + V.collision_radius))) < 1,
        abs_(V.player_y - get('y')) < get('top') + V.collision_radius,
    )
    rock = on_kind('rock', [when(get('state').eq(ROCK['push']), [
        when(pushing, [
            put('timer', get('timer') - 1),
            when(get('timer') < 0, [put('timer', 16), when(get('range') < 64, [
                put('range', get('range') + 1), put('x', get('x') - 1), V.player_x.change(-1), *_SNAP_ROCK,
            ])]),
        ]),
    ])])
    # sub_2AA7E: every (subtype bits 4-6) + 1 ticks each segment steps a frame (back when x-flipped), sfx_GlideLand on a
    # step while on screen & (Level_frame_counter + 3) & 7 is 0; a segment below frame 5 drops its stander (sub_2AC08)
    flipping_bridge = on_kind('flipping-bridge', [
        put('timer', get('timer') - 1),
        when(get('timer') < 0, [
            put('timer', floor(get('subtype') / 16) % 8), put('state', (get('state') + get('flip')) % get('range')),
            V.aiz_tb_k.set(0), repeat(8, [
                put('frame', (2 * V.aiz_tb_k + get('state')) % get('range'), V.obj_i + 1 + V.aiz_tb_k), V.aiz_tb_k.change(1),
            ]),
            when(all_(on_screen(c, 0x80, 0x40), ((level_frame() + 3) % 8).eq(0)), [broadcast('sfx_glide_land')]),
        ]),
        when(V.obj_standing.eq(V.obj_i), [
            V.obj_ax.set(V.player_x - (get('x') - 0x80)),
            when(any_(V.obj_ax < 0, ~(V.obj_ax < 0x100), get('frame', V.obj_i + 1 + floor(V.obj_ax / 32)) < 5),
                 [V.obj_standing.set(0)]),
        ]),
        when(P2.obj_standing.eq(V.obj_i), [
            V.obj_ax.set(P2.player_x - (get('x') - 0x80)),
            when(any_(V.obj_ax < 0, ~(V.obj_ax < 0x100), get('frame', V.obj_i + 1 + floor(V.obj_ax / 32)) < 5),
                 [P2.obj_standing.set(0)]),
        ]) if chars else [],
    ])

    # Obj_AIZCollapsingLogBridge: standing (a fire bridge: the burn flag) starts the collapse: log k falls after delay +
    # 8k ticks, & delay + $30 ticks later the bridge is gone for good; a fire bridge shrinks its solid span per fallen
    # log pair so the remaining intact logs stay landable until they burn
    def log_bridge(kind):
        riders = [(V.obj_standing, V.grounded, V.player_x)]
        starts = V.obj_standing.eq(V.obj_i)
        ordinary = kind == 'collapsing-log-bridge'
        if ordinary and characters_live(c['view']):
            riders.append((V.s3k_p2_obj_standing, V.s3k_p2_grounded, V.s3k_p2_player_x))
            cpu = V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(assist.CARRY)
            starts = starts | (cpu & V.s3k_p2_obj_standing.eq(V.obj_i))
        if not ordinary:
            starts = V[FLAGS['burnBridge']] > 0
            full = LOG_BRIDGE['fire-log-bridge']['width']
            fallen = V.obj_ax
            collapse = [
                put('timer', get('timer') - 1),
                fallen.set(floor((56 - get('timer')) / 8)),
                when(fallen < 0, [fallen.set(0)]),
                when(fallen < len(LOG_FRAMES), [
                    put('x', get('home_x') + 16 * fallen * get('flip')),
                    put('width', full - 16 * fallen),
                    put('top', 8),
                    when(V.obj_standing.eq(V.obj_i) & ~over_top(get('x'), get('width') + 8),
                         [V.obj_standing.set(0)]),
                    when(P2.obj_standing.eq(V.obj_i) & ~over_top(get('x'), get('width') + 8, P2.player_x),
                         [P2.obj_standing.set(0)]) if chars else [],
                ], else_=shut),
                when(get('timer') < 1, [*shut, *_leave(V.obj_i, partner=partner), put('x', get('home_x')), put('width', full)]),
            ]
        else:
            support = []
            for standing, grounded, x in riders:
                support.append(when(standing.eq(V.obj_i), [
                    V.obj_ax.set(x - (get('x') - get('width'))),
                    when(get('flip').eq(-1), [V.obj_ax.set(2 * get('width') - V.obj_ax)]),
                    when(all_(grounded, ~(V.obj_ax < 0), V.obj_ax < 2 * get('width'),
                              get('timer') > 48 - 8 * floor(V.obj_ax / 32)),
                         [V.obj_phase.set(0)], else_=[standing.set(0)]),
                ]))
            collapse = [
                put('timer', get('timer') - 1),
                V.obj_phase.set(1),
                *support,
                when(V.obj_phase, shut, else_=[put('top', 8)]),
                when(get('timer') < 1, [*shut, *_leave(V.obj_i, partner=partner)]),
            ]
        return on_kind(kind, [when(get('state').eq(0), [
            when(starts, [
                put('state', 1), put('timer', get('subtype') % 128 + 0x30),
                V.aiz_tb_k.set(0), repeat(len(LOG_FRAMES), [
                    put('state', 1, V.obj_i + 1 + V.aiz_tb_k),
                    put('timer', get('subtype') % 128 + 8 * V.aiz_tb_k, V.obj_i + 1 + V.aiz_tb_k),
                    V.aiz_tb_k.change(1),
                ]),
                broadcast('sfx_collapse'),
            ]),
        ], else_=collapse)])

    # Obj_AIZSpikedLog: vx the bob angle ($32), state $34 (1 a stand spin, 129 a water dip & spin), timer the
    # anim_frame_timer, vy anim_frame, range $35 & contact_tick its Water_entered_counter copy ($36, -1 until set)
    spiked_log = on_kind('spiked-log', [
        when(get('contact_tick').eq(-1), [put('contact_tick', V[WATER_ENTERED])]),
        when((get('state') < 128) & ~get('contact_tick').eq(V[WATER_ENTERED]),
             [put('contact_tick', V[WATER_ENTERED]), put('state', 129)]),
        # loc_2B7E8: a stander or a dip lowers the log 4 a tick to $40 (a stander's first tick saves the idle step & spins)
        when(~(get('state') < 128) | V.obj_standing.eq(V.obj_i), [
            when(get('state').eq(0), [put('range', get('vy')), put('vy', 0), put('timer', 0), put('state', 1)]),
            when(get('vx').eq(0x40), [put('state', get('state') % 128)], else_=[put('vx', get('vx') + 4)]),
        ], else_=[when(get('vx') > 0, [put('vx', get('vx') - 4)])]),
        put('y', get('origin_y') - item('aiz_tb_bob', get('vx') / 4 + 1)),
        put('timer', get('timer') - 1),
        when(get('timer') < 0, [
            # a spin turns a frame back every 4 ticks for 16 steps & restores the saved idle step; the idle rock steps
            # byte_2B88E every 24
            when(get('state') > 0, [
                put('timer', 3), put('frame', (get('frame') - 1) % 16), put('vy', get('vy') + 1),
                when(~(get('vy') < 16), [put('vy', get('range')), put('state', 0)]),
            ], else_=[
                put('timer', 0x17), put('frame', item('aiz_tb_spiked_idle', get('vy') + 1)), put('vy', get('vy') + 1),
                when(~(get('vy') < len(SPIKED_IDLE)), [put('vy', 0)]),
            ]),
        ]),
    ])
    # Obj_AIZDrawBridge: state 0 raised, 1 turning, 2 lowered, 3 collapsing; vx the angle turned from range
    drawbridge = on_kind('drawbridge', [
        # loc_2B452: a collapsing bridge holds its stander 14 ticks w/o a solid, then lets go & is gone for good
        when(get('state').eq(3), [
            put('timer', get('timer') - 1),
            when((V.obj_standing.eq(V.obj_i) & V.grounded)
                 | (P2.obj_standing.eq(V.obj_i) & P2.grounded) if chars else (V.obj_standing.eq(V.obj_i) & V.grounded),
                 [put('top', 8)], else_=shut),
            when(get('timer') < 1, [*shut, *_leave(V.obj_i, partner=partner)]),
        ]),
        # loc_2B2E8: the cutscene button's flag drops every segment after byte_2B548's wait w/ an explosion each
        when(get('state').eq(2), [when(V[FLAGS['dropDrawbridge']] > 0, [
            put('state', 3), put('timer', 0xe),
            V.aiz_tb_k.set(1), repeat(len(DRAWBRIDGE_WAITS), [
                V.aiz_tb_row.set(V.obj_i + V.aiz_tb_k), put('state', 1, V.aiz_tb_row),
                put('timer', item('aiz_tb_drawbridge_wait', V.aiz_tb_k), V.aiz_tb_row),
                *spawn_piece(c, state=PIECE_STATE['explosion'], visible=0, x=get('x', V.aiz_tb_row), y=get('y', V.aiz_tb_row),
                             hold=item('aiz_tb_drawbridge_wait', V.aiz_tb_k)),
                V.aiz_tb_k.change(1),
            ]),
            broadcast('sfx_bridge_collapse'),
        ])]),
        # loc_2B26C: the end boss's flag lowers it: the deck moves $68 px out & flat, the angle steps 2 a tick (-2
        # flipped) to 0 or $80 w/ segment i (i + 1) 16 px along it & sfx_FlipBridge at both ends. adaptation: the deck
        # sits 8 px lower, as the engine stands sonic 8 px lower than the source (level w/ the ground at $4A80)
        when(get('state').eq(0), [when(V[FLAGS['lowerDrawbridge']] > 0, [
            put('state', 1), put('x', get('origin_x') + 0x68 * get('flip')), put('y', get('origin_y') - 8), put('width', 0x60),
            put('top', 8), broadcast('sfx_flip_bridge'),
        ])]),
        when(get('state').eq(1), [
            V.obj_phase.set((get('range') + get('vx')) % 256),
            when(any_(V.obj_phase.eq(0), V.obj_phase.eq(0x80)), [put('state', 2), broadcast('sfx_flip_bridge')], else_=[
                put('vx', get('vx') + 2 * get('flip')), V.obj_phase.set((get('range') + get('vx')) % 256),
                V.obj_ax.set(item(SINE_LIST, V.obj_phase + 65)), V.obj_ay.set(item(SINE_LIST, V.obj_phase + 1)),
                V.aiz_tb_k.set(1), repeat(len(DRAWBRIDGE_WAITS), [
                    put('x', get('origin_x') + floor(V.aiz_tb_k * V.obj_ax / 16), V.obj_i + V.aiz_tb_k),
                    put('y', get('origin_y') - floor(V.aiz_tb_k * V.obj_ay / 16), V.obj_i + V.aiz_tb_k),
                    V.aiz_tb_k.change(1),
                ]),
            ]),
        ]),
    ])
    return [
        rock,
        # Obj_BreakableWall bit 7: solid until Level_trigger_array byte 0 is set, then gone for good (no break, no pieces)
        on_kind('breakable-wall', [when(V[LEVEL_TRIGGER_0] > 0, _leave(V.obj_i, partner=partner))]),
        flipping_bridge,
        *[log_bridge(kind) for kind in ['collapsing-log-bridge', 'fire-log-bridge']],
        on_kind('log-bridge-log', [_fragment_fall(c, mx=0x5a, my=8)]),
        on_kind('fire-bridge-log', [_fragment_fall(c, mx=0x60, my=8, burn=True)]),
        # the falling logs & their splashes beside sonic move here, so the standing carry sees the log's step; rowEach
        # runs them out of near()'s reach & the spawner everywhere in its x range
        on_kind('aiz-log', [when(get('active') > 0, _log_motion(chars))]),
        on_kind('aiz-log-splash', [_splash_motion(log_rows, splash_rows)]) if splash_rows else [],
        spiked_log,
        # Animate_Sprite from the row's first tick in reach
        on_kind('animated-still-sprite', [
            when(get('subtype').eq(0), [put('frame', floor(get('timer') / 4) % 5)],
                 else_=[put('frame', 5 + floor(get('timer') / 4) % 4)]),
            put('timer', get('timer') + 1),
        ]),
        drawbridge,
        on_kind('drawbridge-segment', [_fragment_fall(c, mx=0x40, my=0x40)]),
        # loc_2C26A..loc_2C348: drawn at home + (home - view centre) >> s on each axis (y in scratch's frame)
        on_kind('foreground-plant', [when(get('range') > 0, [
            put('x', get('home_x') + floor((get('home_x') - V.camera_x) / get('range'))),
            put('y', get('home_y') - floor((V.camera_y - get('home_y')) / get('range'))),
        ])]),
    ]


# every ticked window row: the falling log spawner on Delete_Sprite_If_Not_In_Range's x test alone (loc_2B5D4 runs at
# any height), the logs' own x test (loc_2B6D8 -> loc_2B70C deletes a log & its splash), and the logs & splashes out of
# near()'s reach, where machineryMotion does not run
def _row_each(c):
    on_kind, live, view = c['onKind'], c['live'], c['view']
    chars = characters_live(view)
    partner = P2.obj_standing if chars else None
    log_rows, splash_rows, far = rows_of(c, 'aiz-log'), rows_of(c, 'aiz-log-splash'), ~near(800, 560)

    def spawned(slot, offset):
        def at(name, value):
            return put(name, value, V[slot] + offset)

        return [at('active', 1), at('visible', 1), at('x', get('x')), at('origin_y', get('y')), at('y', get('y') - 1),
                at('timer', V.stage_ticks), at('state', 0), at('frame', 1 if offset else 0), at('width', 0x18), at('top', 8)]

    spawner = on_kind('falling-log-spawner', [*_range_of(view, get('x')), when(_range_holds(view), [
        when(((level_frame() + get('state')) % get('range')).eq(0), [
            V.aiz_tb_slot.set(log_rows[0] + V.aiz_tb_log_next),
            V.aiz_tb_log_next.set((V.aiz_tb_log_next + 1) % len(log_rows)),
            *[spawned(slot, offset) for slot, offset in [['aiz_tb_slot', 0], ['aiz_tb_slot', splash_rows[0] - log_rows[0]]]],
        ]),
    ])]) if live('falling-log-spawner') and log_rows else []
    return [
        spawner,
        on_kind('aiz-log', [*_range_of(view, get('x')), when(_range_holds(view), [when(far, _log_motion(chars))], else_=[
            *_leave(V.obj_i, partner=partner), put('active', 0, V.obj_i - log_rows[0] + splash_rows[0]),
        ])]) if log_rows else [],
        on_kind('aiz-log-splash', [when(far, _splash_motion(log_rows, splash_rows))]) if splash_rows else [],
    ]


# per substep, before the engine's landing & side push for the platform row in hand
def _platform_contact_head(c):
    live = c['live']
    row = V.obj_platform_row

    def at(name):
        return get(name, row)

    # the rocks take the engine's breakable policy (object_kinds.py _breakable_wall_breaker) or the source's roll. a
    # side-break rock (loc_1FD08) crossed by a breaker, a grounded roll >= 4.5 px/tick or fire shield keeps sonic's
    # speed 4 px back from the face & throws the pieces away from him (sub_1FE34)
    breaker = zone_kinds['breakable-wall']['breaker']()
    side_roll = all_(
        at('state').eq(ROCK['side']), at('active') > 0, breaker,
        abs_(V.player_y - (V.obj_platform_top - at('top'))) < at('top') + V.collision_radius,
    )
    rock = when(c['rowIs']('rock', index=row), [
        # a top-break rock (loc_1FB62) landed on or stood on by a rolling sonic (anim 2 before the solid), at any
        # speed, or by a breaker breaks w/ off_202E4's pieces & bounces him up at 3 px/tick still rolling, so the
        # landing never resets the chain
        when(all_(at('state').eq(ROCK['top']), V.rolling | breaker, _landing(row)), [
            *_break_rock(row, 0),
            V.launch_preserve_vx.set(1), V.launch_vy.set(3 / V.environment_speed), call('physics_launch'),
        ]),
        when(side_roll, [
            V.obj_ax.set(at('x') - (at('width') + V.collision_radius)),
            when(~(V.previous_x > V.obj_ax) & (V.player_x > V.obj_ax), [V.player_x.set(V.obj_ax - 4), *_break_rock(row, 2)]),
            V.obj_ax.set(at('x') + (at('width') + V.collision_radius)),
            when((at('active') > 0) & (~(V.previous_x < V.obj_ax) & (V.player_x < V.obj_ax)),
                 [V.player_x.set(V.obj_ax + 4), *_break_rock(row, 1)]),
        ]),
    ]) if live('rock') else []
    # sub_2AC08: the flipping bridge's top is word_2AAF2's step under sonic ($1C - 8 per 32 px segment above y; the
    # shallow table $C - 4), on the span & over a segment showing frame 5 or more, else out of reach. a player tails
    # carries never lands on it: its own test turns away any object_control, not only a negative one
    reachable = all_(~(V.obj_ax < 0), V.obj_ax < 0x100, ~(get('frame', row + 1 + floor(V.obj_ax / 32)) < 5))
    if characters_live(c['view']):
        reachable = reachable & ~carried_by_tails()
    flipping_bridge = when(c['rowIs']('flipping-bridge', index=row), [
        V.obj_ax.set(V.player_x - (at('x') - 0x80)),
        V.obj_platform_top.set(OFF),
        when(reachable, [
            V.obj_ay.set(~(at('subtype') < 128)),
            V.obj_platform_top.set(at('y') - (0x1c - 16 * V.obj_ay) + (8 - 4 * V.obj_ay) * floor(V.obj_ax / 32)),
        ]),
    ]) if live('flipping-bridge') else []
    # after collapse starts, only an existing rider on an intact column can keep its surface
    collapsing_bridge = when(all_(c['rowIs']('collapsing-log-bridge', index=row), at('state').eq(1),
                                  ~V.obj_standing.eq(row)), [V.obj_platform_top.set(OFF)]) if live('collapsing-log-bridge') else []
    return [rock, flipping_bridge, collapsing_bridge]


# Water_entered_counter (Sonic_InWater, Sonic_OutWater) after this tick's physics; Obj_Button: standing sets
# Level_trigger_array byte 0 for good (sfx_Switch the first time) & shows frame 1 while stood on; the rock cue after this
# tick's breaks (platformContactHead)
def _after_contacts(c):
    return [
        when(~V.in_water.eq(V.aiz_water_was_in), [change(WATER_ENTERED, 1), V.aiz_water_was_in.set(V.in_water)]),
        *[when(V.obj_standing.eq(n) & (get('active', n) > 0), [
            when(V[LEVEL_TRIGGER_0].eq(0), [broadcast('sfx_switch')]), set_(LEVEL_TRIGGER_0, 1), put('frame', 1, n),
        ], else_=[put('frame', 0, n)]) for n in rows_of(c, 'button')],
        set_(ROCK_CUE, 0), *_rock_cue(c),
    ]


# the rock debris (loc_1FC24: frame + 1 every 3 ticks wrapping 7 -> 3) & the drawbridge explosions (loc_1E6EC: unseen
# through the hold, then frame 0 for 3 ticks & 1-4 for 8 each); kinds/common.py piece_tick moves them after this
# (MoveSprite2 w/ the $18 gravity) and deletes them off screen, so a piece revealed this tick also moves this tick
# * the engine's row tick (engine/objects/runtime.py s3k_object_row) counts every row's cooldown down before this runs, so a
# cooldown of n holds the frame n ticks
def _after_window(c):
    pool = rows_of(c, 'aiz-piece')
    chars = characters_live(c['view'])
    drop_broken_rock = when(all_(
        P2.obj_standing > 0, c['rowIs']('rock', index=P2.obj_standing), get('active', P2.obj_standing).eq(0),
    ), [P2.obj_standing.set(0), P2.grounded.set(0)]) if chars and c['live']('rock') else []
    if not pool:
        return [drop_broken_rock] if drop_broken_rock else []
    debris, explosion = PIECE_STATE['rock-debris'], PIECE_STATE['explosion']
    step = when(get('state').eq(explosion), [
        put('frame', get('frame') + 1), put('cooldown', 8), when(get('frame') > 4, [put('active', 0)]),
    ], else_=[put('frame', get('frame') + 1), put('cooldown', 3), when(get('frame') > 6, [put('frame', 3)])])
    return [drop_broken_rock, when(V.aiz_piece_live > 0, [
        V.obj_i.set(pool[0]), repeat(len(pool), [
            when(all_(get('active').eq(1), get('timer').eq(0), any_(get('state').eq(debris), get('state').eq(explosion))), [
                when(get('visible').eq(0), [put('visible', 1), put('frame', 0), put('cooldown', 3)], else_=[
                    when(get('cooldown').eq(0), [step]),
                ]),
            ]),
            V.obj_i.change(1),
        ]),
    ])]


def _procedures_after_contacts(c):
    return [procedure('aiz_tb_rock_break', _rock_break(c, V.aiz_tb_row, V.aiz_tb_way))] if c['live']('rock') else []


# byte_2B918 by frame: above until the first & on the second, below from the first to the last, & how far
SPIKE_SIDE = read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'SPIKE_SIDE', dict, 3)


# byte_2B918: the spiked log's hurt box ($18 by 4, collision $9C) sits above it on some frames & below on others
# (scratch y up); the rest hurt nothing
def _damage_kinds(c):
    if not c['live']('spiked-log'):
        return []
    (until, wrapped), (first, last), offset = SPIKE_SIDE['above'], SPIKE_SIDE['below'], SPIKE_SIDE['offset']
    above = all_(any_(get('frame') < until, get('frame').eq(wrapped)), abs_(V.obj_player_dy + offset) < 15)
    below = all_(~(get('frame') < first), ~(get('frame') > last), abs_(V.obj_player_dy - offset) < 15)
    return [all_(c['is']('spiked-log'), abs_(V.obj_player_dx) < 32, any_(above, below))]


# the traversal b family (objects.py joins the families per field): ids 05, 0D, 2B-30, 32, 33, 35 & 80 (28 stays the
# engine's invisible block). multi-sprite objects are a parent row & native-pose child rows; walls & buttons share
# LEVEL_TRIGGER_0 w/ the drain, the fire bridges & drawbridge wait on FLAGS; rows frozen by rows.pin.json
family = {
    'kinds': {
        0x05: 'rock', 0x0d: 'breakable-wall', 0x2b: 'flipping-bridge', 0x2c: 'collapsing-log-bridge',
        0x2d: 'falling-log-spawner', 0x2e: 'spiked-log', 0x2f: 'still-sprite', 0x30: 'animated-still-sprite',
        0x32: 'drawbridge', 0x33: 'button', 0x35: 'foreground-plant', 0x80: 'monitor',
    },
    # the parents draw through their child rows; the spawner draws nothing
    'invisible': ['flipping-bridge', 'collapsing-log-bridge', 'fire-log-bridge', 'drawbridge', 'falling-log-spawner'],
    # SolidObjectFull boxes (the drawbridge's turns from a wall to a deck)
    'solidKinds': ['rock', 'breakable-wall', 'spiked-log', 'drawbridge', 'button'],
    # SolidObjectTop surfaces; the flipping bridge's top is its slope (platformContactHead)
    'platformKinds': ['flipping-bridge', 'collapsing-log-bridge', 'fire-log-bridge', 'aiz-log'],
    # the kinds machineryMotion moves (the zone gates its machinery motion on them, as marble garden's objects.py does)
    'motionKinds': ['rock', 'breakable-wall', 'flipping-bridge', 'collapsing-log-bridge', 'fire-log-bridge', 'log-bridge-log',
                    'fire-bridge-log', 'aiz-log', 'aiz-log-splash', 'spiked-log', 'animated-still-sprite', 'drawbridge',
                    'drawbridge-segment', 'foreground-plant'],
    # the lowered drawbridge's deck & segments reach $68 + $60 px & 12 segments of 16 px past its base
    'travel': {'drawbridge': 208},
    'initRow': _init_row,
    'childRows': _child_rows,
    'declarationsAfterSprings': _declarations_after_springs,
    'resetTail': _reset_tail,
    'respawnTail': _respawn_tail,
    'homeResets': _home_resets,
    'machineryMotion': _machinery_motion,
    'rowEach': _row_each,
    'platformContactHead': _platform_contact_head,
    'afterContacts': _after_contacts,
    'afterWindow': _after_window,
    'proceduresAfterContacts': _procedures_after_contacts,
    'damageKinds': _damage_kinds,
}

# the native draw policy: each child or pool kind draws its parent's library kind; the delayed explosion is an aiz-piece
# state
draw = {
    'drawAlias': {
        'flipping-bridge-segment': 'flipping-bridge', 'log-bridge-log': 'collapsing-log-bridge',
        'fire-bridge-log': 'drawbridge-fire', 'drawbridge-segment': 'drawbridge', 'aiz-log': 'falling-log',
        'aiz-log-splash': 'falling-log-splash',
    },
    'stateKinds': {'aiz-piece': {PIECE_STATE['explosion']: 'explosion'}},
    # each kind's priority(a0) word, none changing at runtime: bridge children copy
    # their parent's (sub_2AFFE, loc_2B4AE); from word_2B968, word_2BF6C, word_2C242, loc_2B5D4, sub_2013A & loc_1E6EC
    # (make_art_tile(ArtTile_Explosion,0,1)); native_draw.py holds the library kinds' priority bits
    'priority': {
        **read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'DRAW_PRIORITY', dict, 17),
        **{'aiz-piece:' + str(PIECE_STATE[state]): word
           for state, word in read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'POOL_PRIORITY', dict, 2).items()},
    },
    'high': {
        'aiz-piece:' + str(PIECE_STATE[state]): bit
        for state, bit in read_table('zones/angel-island/assets/tables/objects-traversal_b.json', 'POOL_HIGH', dict, 1).items()
    },
}

owns = [0x05, 0x0d, 0x2b, 0x2c, 0x2d, 0x2e, 0x2f, 0x30, 0x32, 0x33, 0x35, 0x80]


# the knuckles route's fire bridge, drawbridge & hidden monitors at the end-boss arena below sonic's
def exclude(o, act):
    if act == 2 and KNUCKLES_ROUTE.get(o['index']) == o['id']:
        return 'knuckles route end-boss arena: AIZBossKnuxDat & AIZ2_KnuxResize only'
    return None


player_poses = {'names': []}
