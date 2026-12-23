# zones/angel-island/world/world.py
# plan exact source terrain cells & deformed background pieces once per frame, stamping priority-owned pages in passes

from engine.core.tables import read_table
import math
import re

from engine.core.blocks import (V, add, append, call, change, clear, declare, floor, item, length, list_, procedure, receive,
                           repeat, set_, until, when)
from engine.core.fence import stamper
from engine.core.js_compat import js_mod, js_string, js_truthy
from engine.world.shake import shake_tables
from engine.world.terrain import sprite

MAX_LIST = 100000
# * the view mapping: the native 320x224 screen's centre is the view's centre (640x360's line 0 is native -68 & column
# 0 native -160); the bg's per-row rules (bands, deltas, flame columns) extend over the extra lines & columns
NATIVE = {'halfWidth': 160, 'halfHeight': 112}


# * every view height is even, so the halves are exact ints
def _half_height(view):
    return view['height'] // 2


def _native_origin(view):
    return {'left': view['halfWidth'] - NATIVE['halfWidth'], 'top': _half_height(view) - NATIVE['halfHeight']}


# the fire's 16 px columns sit on the native screen's (AIZTrans_WavyFlame scrolls native columns 0-19), so the view's
# first column starts where that grid crosses its left edge: x 0 on the 480 & 640 views, x -12 on the 840 one (its 260
# px margin is 16.25 columns); shift is the native left edge's distance from that first column, whole columns
def _fire_grid(view):
    x0 = -(-_native_origin(view)['left'] % 16)
    return {'x0': x0, 'shift': _native_origin(view)['left'] - x0, 'columns': math.ceil((view['width'] - x0) / 16)}


# a wrapping one-line piece repeats the 512 px plane to 1,152 px (intake_world.py piece_span), covering a 640 px view in
# one stamp; a wider view needs another 512 px on
COVER = 1152


def _stamps_for(group, view):
    if js_truthy(group['wrap']) and group['pieces'] == 1:
        return 1 + max(0, math.ceil((view['width'] - (COVER - 512)) / 512))
    return math.ceil(view['width'] / group['step']) + 1


# the list holding an act's foreground layout, which every state of an act w/o the tree reveal shares (data()'s first
# shard, named after the act's first state); act 2's water latch rewrites cells in it (game.py)
def foreground_layout(act):
    return 'aiz_world_s' + js_string(act) + '_1_foreground_layout_0'


# wide-view adaptation of AIZ2_DoShipLoop: S3K's 512 px plane keeps the columns it drew when the $200 loop moves the
# camera back, so once the band ends (loop at $46C0) its 320 px screen shows only the layout's $4600-$47FF, repeating.
# the window's first chunk column & its length in columns
SHIP_WINDOW = (0x4600 // 128, 4)


# the view reaches past both ends of that window while the scroll runs (its edges at the native left $44C0 to $46C0, w/
# the boost shake's 2 px), so game.py writes the window's columns into the shared foreground layout there: each view
# column outside it as (target, source) chunk columns
def ship_loop_columns(half):
    first, period = SHIP_WINDOW
    left, right = (0x44c0 + 0xa0 - half - 2) // 128, (0x46c0 + 0xa0 + half + 2) // 128
    return [(column, first + (column - first) % period)
            for column in [*range(left, first), *range(first + period, right + 1)]]


render_events = ['aiz_world_prepare', 'aiz_background_base_render', 'background_render', 'aiz_background_water_render',
                 'terrain_low_render', 'aiz_terrain_water_low_render', 'aiz_background_high_render',
                 'aiz_background_high_water_render', 'terrain_high_render', 'aiz_terrain_water_high_render']


# a cell table's named cells as (chunk, priority, variant, cell, name), chunk by chunk (in js key order), pass by pass &
# variant by variant
def _flatten(table):
    entries = []
    append_entry = entries.append
    for chunk, passes in sorted(table['chunks'].items(), key=lambda pair: int(pair[0])):
        number = int(chunk)
        for priority, variants in passes.items():
            for variant, cells in variants.items():
                for cell, name in enumerate(cells):
                    if name:
                        append_entry((number, priority, variant, cell, name))
    return entries


# a clock bank's value per tick of its period: its frame index, or a tile bank's unique offset index
def _clock_timeline(bank):
    timeline = []
    for index, ticks in enumerate(bank['durationsTicks']):
        value = index
        if bank.get('kind') == 'tiles':
            offset = bank['offsets'][index]
            value = bank['uniqueOffsets'].index(offset) if offset in bank['uniqueOffsets'] else -1
        timeline.extend([value] * ticks)
    return timeline


# a background table's group fields, in the catalog's order (intake_world.py finish_background)
GROUP_FIELDS = ['y0', 'y1', 'rate', 'drift', 'offset', 'step', 'pieces', 'wrap', 'slots', 'head', 'origin']
# the planner's table kinds: AIZ1_Deform, AIZ1_IntroDeform, AIZ2_Deform & AIZTrans_WavyFlame
KIND = {'normal1': 1, 'intro': 2, 'normal2': 3, 'fire': 4}
# wide-view adaptation (intake_world.py INTRO_JUNGLE): once the intro's halved x source reaches $610 (camera $C20),
# the intro bg's rows outside its layout rows draw its beach & ocean columns as the jungle's own repeat (column 19)
# detail: zones/angel-island/docs/NOTES.md#INTRO_JUNGLE
INTRO_JUNGLE = {'source': 0x610, 'rows': (0x380, 0x480), 'columns': 15, 'piece': 19}
# the act 2 fire's first row Draw_TileRow writes after WaitFire's re-base: bg y $1A0-$1AF rounds to $1A0, & the row $F0
# past its $10 lower rounded value
FIRE_FRONTIER = 0x280
# a plane's occupied runs, laid out as engine/world/terrain.py cell_runs lays a terrain pass's: per row, its first run's 1-based
# index into runs, then its maximal spans of occupied columns left to right, each from * RUN_SPAN + to (to exclusive),
# closed by a sentinel whose from & to pass any column; first & runs gather several planes in turn
RUN_SPAN = 1000
SHIP_BOB = read_table('zones/angel-island/assets/tables/world-world.json', 'SHIP_BOB', list, 16)
# the ship band (AIZ2SE_ShipDraw): HInt7 splits plane A at native line $40, above which it shows the layout
# from the ship camera (_unkEE98, _unkEE9C), so the normal plane draws from that view line down; the band draws its
# layout's rows from y $A00 (row 20's, the ship's) down, nothing above
BAND = {'line': 0x40, 'firstRow': 0xa00 // 32}


# a list's item as js reads it: None (undefined) past either end or at a fractional index
def _at(values, index):
    if isinstance(index, float):
        if not index.is_integer():
            return None
        index = int(index)
    if not isinstance(index, int) or index < 0 or index >= len(values):
        return None
    return values[index]


# occupied_row(r) gives row r's occupancy, one bool per column
def _cell_runs(occupied_row, rows, columns, first, runs):
    if columns >= RUN_SPAN - 1:
        raise ValueError('AIZ world plane has ' + js_string(columns) + ' columns, past what a run item holds')
    for r in range(rows):
        first.append(len(runs) + 1)
        occupied = occupied_row(r)
        c = 0
        while c < columns:
            if not occupied[c]:
                c += 1
                continue
            end = c + 1
            while end < columns and occupied[end]:
                end += 1
            runs.append(c * RUN_SPAN + end)
            c = end
        runs.append(RUN_SPAN * RUN_SPAN - 1)


# a component chain's nodes, last first so each links to the next: identical frame runs & nodes are shared
def _chain_builder(nodes, frames):
    frame_keys, node_keys = {}, {}

    def chain(groups):
        following = 0
        for group in reversed(list(groups)):
            key = tuple(group['frames'])
            start = frame_keys.get(key)
            if start is None:
                start = frame_keys[key] = len(frames) + 1
                frames.extend(key)
            signature = (following, start, group['tileClock'], group['paletteClock'], group['tileCount'], group['fill'])
            index = node_keys.get(signature)
            if index is None:
                index = node_keys[signature] = len(nodes)
                nodes.append(dict(zip(('next', 'start', 'tileClock', 'paletteClock', 'tileCount', 'fill'), signature)))
            following = index
        return following

    return chain


# a state's foreground rows: the act's layout, or its wide-view rows (intake_world.py foreground_grid, which numbers the
# continued chunks from 256 on) & the chunk count they need
def _foreground(spec, section):
    rows = spec.get('foregroundRows') or section['worldLayouts']['foreground']['rows']
    return rows, max(256, max(max(row) for row in rows) + 1)


# a state's cases: per cell slot, its kinds (dry, wet, submerged & the water patches p<offset>), each a dict of groups
def _state_cases(spec, tables, cells, chunk_base, chunk_count, alias_for):
    cases, slot_kinds = {}, {}
    for table in tables:
        fields = table['fields']
        if fields['artSet'] != spec['name']:
            continue
        entries = _flatten(table)
        layer = 'static' if fields['layer'] == 'base' else fields['layer']
        tile_match = re.search(r'tile-\d+', layer)
        tile_name = tile_match.group(0) if tile_match else None
        palette_name = '' if layer.startswith('water8:') else (layer.split(':')[1] if ':' in layer else '')
        tile = next((bank for bank in spec['tileBanks'] if bank['bank'] == tile_name), None)
        palette = next((bank for bank in spec['paletteBanks'] if bank['bank'] == palette_name), None)
        offsets = [None] if tile is None else tile['uniqueOffsets']
        palette_count = 1 if palette is None else len(palette['frames'])
        mode = 'patch' if 'waterOffset' in fields else 'submerged' if fields.get('paletteMode') == 'fully-submerged' else None
        source_patch = fields.get('sourcePatch')
        group_key = layer + '|' + ('' if source_patch is None else ','.join(js_string(n) for n in source_patch))
        # a table's frame slot is the same for every entry (its tile offset & palette frame); a bad tile offset throws at
        # the table's first placed entry, as the js reads it there
        if 'tileOffset' not in fields:
            t = 0
        else:
            t = offsets.index(fields['tileOffset']) if fields['tileOffset'] in offsets else -1
        p = fields.get('paletteFrame')
        frame_at = (0 if p is None else p) * len(offsets) + t
        table_kind = 'p' + js_string(fields['waterOffset']) if mode == 'patch' else mode

        tile_clock = int(tile['bank'][5:]) + 1 if tile is not None else 0
        palette_clock = spec['paletteBanks'].index(palette) + 1 if palette is not None else 0
        frame_count = len(offsets) * palette_count
        for chunk, priority, variant, cell, name in entries:
            slot = ((chunk_count if priority == 'high' else 0) + chunk - chunk_base) * 16 + cell
            if slot < 0 or slot >= cells:
                raise ValueError('World cell outside state ' + spec['name'])
            kind = variant if table_kind is None else table_kind
            groups = slot_kinds.get((slot, kind))
            if groups is None:
                groups = slot_kinds[slot, kind] = cases.setdefault(slot, {}).setdefault(kind, {})
            group = groups.get(group_key)
            if group is None:
                group = groups[group_key] = {'fill': 0, 'tileClock': tile_clock, 'paletteClock': palette_clock,
                                             'tileCount': len(offsets), 'frames': [0] * frame_count}
            if t < 0:
                raise ValueError('Unknown source tile frame ' + js_string(fields['tileOffset']))
            frames = group['frames']
            # a frame past the group's end grows it, as a js array assignment does, leaving holes it remembers (a js map
            # skips them)
            if frame_at >= len(frames):
                group.setdefault('holes', set()).update(range(len(frames), frame_at))
                frames.extend([None] * (frame_at + 1 - len(frames)))
            if 'holes' in group:
                group['holes'].discard(frame_at)
            frames[frame_at] = alias_for.get(name)
    return cases


# the world's pages & each record's physical (page, costume) slot, the record's pivot taken from its physical art
def _physical_pages(catalog, records):
    physical, pages = {}, []
    for index, page in enumerate(catalog['worldPages']):
        entries = []
        for art, name in enumerate(page['recordNames']):
            record = records.get(name)
            if record is None:
                raise ValueError('World page names missing record ' + name)
            physical[name] = {'page': index + 1, 'costume': art + 2}
            physical_art = record.get('physicalArt')
            pivot = physical_art.get('pivot') if physical_art else None
            entries.append({**record, 'pivot': record.get('pivot') if pivot is None else pivot})
        if len(entries) + 2 > 2048:
            raise ValueError('AIZ world page exceeds the existing costume limit')
        pages.append({**page, 'index': index + 1, 'entries': entries})
    return physical, pages


class _AliasTable:
    """The world's alias list, one entry per distinct (page, costume, x, y); index 0 stays empty."""

    def __init__(self, physical):
        self.physical, self.aliases, self.keys = physical, [None], {}

    def of(self, name, x, y):
        art = self.physical.get(name)
        if art is None:
            raise ValueError('World alias names missing physical art ' + name)
        key = (art['page'], art['costume'], x, y)
        if key not in self.keys:
            self.keys[key] = len(self.aliases)
            self.aliases.append({**art, 'x': x, 'y': y})
        return self.keys[key]


# an act's world states: its catalog states, plus act 1's tree reveal copies of the normal cave
def _state_specs(catalog, section, act):
    specs = [{**state, 'id': index + 1, 'treeEvent': 0} for index, state in enumerate(section['worldStates'])]
    if act == 1 and js_truthy(catalog.get('treeReveal')):
        parent = next(state for state in specs if state['name'] == 'normal-cave')
        for event in range(1, 58):
            specs.append({**parent, 'name': 'tree-reveal-' + str(event), 'id': len(specs) + 1, 'treeEvent': event})
    return specs


# a wet cell's groups reach its submerged heads: a group w/o a submerged twin is shared, else the twin's unset frames
# (holes excepted) take the wet group's
def _merge_submerged(wet, submerged):
    for key, group in wet.items():
        if key not in submerged:
            submerged[key] = group
        else:
            raw, holes = submerged[key], submerged[key].get('holes', ())
            raw['frames'] = [alias if js_truthy(alias) or index in holes else _at(group['frames'], index)
                             for index, alias in enumerate(raw['frames'])]


# a cell's dry, wet & fully submerged chain heads, chained in that order (merging wet into submerged groups first)
def _cell_heads(cell, chain):
    wet, submerged = cell.get('wet'), cell.get('submerged')
    if wet is not None and submerged is not None:
        _merge_submerged(wet, submerged)
    fully = submerged if submerged is not None else wet
    return (chain((cell.get('dry') or {}).values()), chain((wet or {}).values()), chain((fully or {}).values()))


# a state's chain tables: per filled slot its three heads & its water patches by cut, sharing one node & frame pool
def _state_chains(cases, cells, cut_count, cut_low):
    nodes, frames, patch_heads = [None], [], []
    heads, patch_offset = [0] * (cells * 3), [0] * cells
    patch_index = {'p' + js_string(n - cut_low): n for n in range(cut_count)}
    chain = _chain_builder(nodes, frames)
    # an empty cell's chains are all 0 & add nothing, so only the filled cells run, in slot order
    for slot in sorted(cases):
        cell = cases[slot]
        heads[slot * 3:slot * 3 + 3] = _cell_heads(cell, chain)
        # the water patches by cut, in cut order (a cut w/o a patch chains nothing)
        cuts = sorted((patch_index[kind], groups) for kind, groups in cell.items() if kind in patch_index)
        patch = [0] * cut_count if cuts else []
        for n, groups in cuts:
            patch[n] = chain(groups.values())
        if any(patch):
            patch_offset[slot] = len(patch_heads) + 1
            patch_heads.extend(patch)
    return heads, patch_offset, patch_heads, nodes, frames


# the background table each deformation mode draws (0 normal, 1 intro, 2 fire, 3 the fire's history, which both acts'
# fire-rise states share), else the state's first mode's
def _state_background_table(spec, background, act):
    if spec['treeEvent']:
        return [0, 0, 0, 0]
    own = [table for table in background['tables']
           if (table['act'] == act or table['modeIndex'] == 3) and table['state'] == spec['name']]
    background_table = []
    for mode in [0, 1, 2, 3]:
        found = next((table for table in own if table['modeIndex'] == mode), own[0] if own else None)
        background_table.append(0 if found is None else found['index'])
    return background_table


# the wide boss view exposes two columns past the waterfall. keep the collision layout & the other uses of 79/4
# intact. the top of the ground is transparent, then opaque from pixel 32 through the end of the 48 px overlap
def _extend_firefall(rows, cases, count):
    extended = [row.copy() for row in rows]
    for row in extended[:3]:
        row[151:153] = [137, 137]
    for column, extra in enumerate((244, 245), start=151):
        source = extended[3][column]
        if source != (79 if column == 151 else 4) or any(extra in row for row in rows):
            raise ValueError('Unexpected Angel Island waterfall layout')
        extended[3][column] = extra
        for plane in (0, count):
            for cell in range(16):
                slot = (plane + extra) * 16 + cell
                if slot in cases:
                    raise ValueError('Angel Island waterfall chunk already in use')
                ground = cases.get((plane + source) * 16 + cell, {})
                if plane and cell < 4:
                    fall = cases.get((plane + 137) * 16 + cell, {}).get('dry')
                    if fall:
                        ground = {**ground, 'dry': {**fall, **ground.get('dry', {})}}
                if ground:
                    cases[slot] = ground
    return extended


# one world state's tables: its cases chained into heads, nodes & frames, & the background table per mode
def _compile_state(spec, section, tables, act, background, alias_for):
    rows, chunk_count = _foreground(spec, section)
    chunk_base, chunk_count = (256, 8) if spec['treeEvent'] else (0, chunk_count)
    cells = chunk_count * 16 * 2
    cases = _state_cases(spec, tables, cells, chunk_base, chunk_count, alias_for)
    if act == 2:
        rows = _extend_firefall(rows, cases, chunk_count)
    cut_count = 31 + (16 if act == 1 else 19)
    heads, patch_offset, patch_heads, nodes, frames = _state_chains(cases, cells, cut_count, 15 if act == 1 else 18)
    return {**spec, 'act': act, 'chunkBase': chunk_base, 'chunkCount': chunk_count, 'heads': heads,
            'patchOffset': patch_offset, 'patchHeads': patch_heads, 'nodes': nodes, 'frames': frames,
            'band': 16 if act == 1 else 19, 'cutCount': cut_count,
            'layouts': {**section['worldLayouts'], 'foreground': {**section['worldLayouts']['foreground'], 'rows': rows}},
            'backgroundTable': _state_background_table(spec, background, act)}


# logical terrain records keep the shared catalog pivot; physical pages normalize it and the alias supplies the exact
# offset; a background alias is its piece's image centre from the piece's top-left
def compile_world(catalog, acts=None):
    acts = [1, 2] if acts is None else acts
    sections = [section for section in [catalog, catalog.get('act2')] if js_truthy(section)]
    records = {}
    for section in sections:
        for record in [*section['terrain'], *section['background']]:
            records[record['name']] = record
    physical, pages = _physical_pages(catalog, records)
    alias_table, alias_for = _AliasTable(physical), {}
    for record in records.values():
        physical_art = record.get('physicalArt')
        if physical_art:
            offset = physical_art['sourceLocalOffset']
            alias_for[record['name']] = alias_table.of(physical_art['name'], offset['x'], offset['y'])
    background = _compile_background(catalog, acts, alias_table.of)
    states = []
    for act in acts:
        section = catalog if act == 1 else catalog['act2']
        tables = [{**section['cellTable'], 'fields': {'artSet': 'normal', 'layer': 'static'}}, *section['cellSets']]
        for spec in _state_specs(catalog, section, act):
            states.append(_compile_state(spec, section, tables, act, background, alias_for))
    metadata = {
        'physicalCostumes': sum(len(page['entries']) for page in pages),
        'pages': len(pages),
        'aliases': len(alias_table.aliases) - 1,
        'components': sum(len(state['nodes']) - 1 for state in states) + len(background['nodes']) - 1,
        'frameSlots': sum(len(state['frames']) for state in states) + len(background['frames']),
        'backgroundTables': len(background['tables']),
        'backgroundGroups': len(background['groups']),
        'backgroundHeads': len(background['heads']),
    }
    return {'pages': pages, 'aliases': alias_table.aliases, 'states': states, 'acts': acts, 'background': background,
            'metadata': metadata}


# the fire's plane B history: from bg y $190 to WaitFire's re-base nothing redraws plane B (act 1's chunk 190
# flames), then Draw_TileRow writes act 2's rows from y $280 down; one fire table shows both w/o new art
# detail: zones/angel-island/docs/NOTES.md#_append_fire_history
def _append_fire_history(tables, groups, row_group):
    def fire(act):
        return next((table for table in tables if table['act'] == act and table['modeIndex'] == 2), None)

    def at(table, row):
        return groups[row_group[table['rowBase'] + row] - 1]

    if fire(1) is None or fire(2) is None:
        return
    a1, a2 = fire(1), fire(2)
    flames, band = at(a1, 0x180), at(a1, FIRE_FRONTIER)
    if (flames['y0'] != 0x180 or flames['y1'] != 0x200 or at(a1, 0x200) is flames or band['y0'] != FIRE_FRONTIER
            or band['y1'] != FIRE_FRONTIER + 128 or at(a2, FIRE_FRONTIER + 128)['y0'] != FIRE_FRONTIER + 128):
        raise ValueError('AIZ fire history needs 128 row fire groups')
    group_base, row_base = len(groups), len(row_group)
    for y0 in range(0, FIRE_FRONTIER, 128):
        groups.append({**flames, 'y0': y0, 'y1': y0 + 128})
    groups.append({**band})
    # each of act 2's groups below the band once, in first-row order (a js Set of the group objects)
    below = {}
    for n in range(a2['rows'] - FIRE_FRONTIER - 128):
        group = at(a2, FIRE_FRONTIER + 128 + n)
        below.setdefault(id(group), group)
    groups.extend({**group} for group in below.values())
    for index in range(group_base, len(groups)):
        row_group.extend([index + 1] * max(0, groups[index]['y1'] - groups[index]['y0']))
    tables.append({'act': 2, 'state': 'fire-rise', 'mode': 'fire-history', 'modeIndex': 3, 'kind': KIND['fire'],
                   'rows': a2['rows'], 'transitionRows': a2['transitionRows'], 'rowBase': row_base,
                   'index': len(tables) + 1})


# every act's background tables flattened into global lists: tables, their row -> group lookup, groups, chain heads,
# and the shared chain nodes & frames, w/ each act's chain aliases resolved to the global alias list
def _compile_background(catalog, acts, alias_of):
    nodes, frames, tables, groups, heads, row_group = [None], [], [], [], [], []
    chain = _chain_builder(nodes, frames)
    for act in acts:
        section = catalog if act == 1 else catalog['act2']
        aliases = [alias_of(name, x, y) for name, x, y in section.get('backgroundAliases') or []]
        chains = [0]
        for links in section.get('backgroundChains') or []:
            chains.append(chain([{'fill': fill, 'tileClock': tile_clock, 'paletteClock': palette_clock,
                                  'tileCount': tile_count, 'frames': [_at(aliases, n - 1) if n else 0 for n in named]}
                                 for fill, tile_clock, palette_clock, tile_count, named in links]))
        for table in section.get('backgroundTables') or []:
            group_base, head_base = len(groups), len(heads)
            heads.extend(_at(chains, id) for id in table['heads'])
            for index, (y0, y1, rate, drift, offset, step, pieces, wrap, slots, head, origin) in enumerate(table['groups']):
                if index and y0 != table['groups'][index - 1][1]:
                    raise ValueError('AIZ background groups must cover the rows in order ' + table['state'])
                if not js_truthy(wrap) and js_truthy(pieces) and js_truthy(js_mod(512, step)) and origin != -512:
                    raise ValueError('AIZ background pieces must wrap plane x below 0 ' + table['state'])
                if table['kind'] == KIND['intro'] and js_truthy(pieces) and (step != 128 or origin != 0 or pieces <= INTRO_JUNGLE['piece']):
                    raise ValueError('AIZ intro background pieces must be its layout columns ' + table['state'])
                groups.append({'y0': y0, 'y1': y1, 'rate': rate, 'drift': drift, 'offset': offset, 'step': step,
                               'pieces': pieces, 'wrap': wrap, 'slots': slots, 'head': head_base + head, 'origin': origin})
                row_group.extend([group_base + index + 1] * max(0, y1 - y0))
            if table['groups'][-1][1] != table['rows']:
                raise ValueError('AIZ background groups must cover the plane ' + table['state'])
            tables.append({'act': act, 'state': table['state'], 'mode': table['mode'], 'modeIndex': table['modeIndex'],
                           'kind': table['kind'], 'rows': table['rows'], 'transitionRows': table['transitionRows'],
                           'rowBase': len(row_group) - table['rows'], 'index': len(tables) + 1})
    _append_fire_history(tables, groups, row_group)
    deform = catalog['backgroundDeformation']
    flame = [n - 0x100 if n >= 0x80 else n for n in deform['tables']['AIZ_FlameVScroll']]
    return {'tables': tables, 'groups': groups, 'heads': heads, 'rowGroup': row_group, 'nodes': nodes, 'frames': frames,
            'haze': deform['deltas']['AIZ2_ALZ_BGDeformDelta'], 'wave': deform['deltas']['AIZ1_WaterBGDeformDelta'],
            'flame': flame}


# game.py WORLD_CONTROLS declares the world's inputs & its world sync writes them; the planner only
# reads them
def create_world(*, catalog, view, acts=None, blank=None):
    return _WorldBuilder(catalog, view, [1, 2] if acts is None else acts, blank).build()


class _WorldBuilder:
    """The planner sprite, its tables and the page sprites for one build, built in createWorld's order."""

    def __init__(self, catalog, view, acts, blank):
        self.view, self.acts, self.blank = view, acts, blank
        self.compiled = compile_world(catalog, acts)
        self.draw, self.planner, self.native = stamper(view), 'aiz_world_planner', _native_origin(view)
        self.half_height = _half_height(view)
        # the screen shake's tables (game.py runs engine/world/shake.py shake_tick in act 2) & AIZBattleShip_BobbingMotion
        # (s3.asm), the ship camera's y offsets (game.py)
        self.declarations = [*shake_tables(), list_('aiz_ship_bob', SHIP_BOB)] if 2 in acts else []
        # * data() is content addressed: an id whose values equal an earlier table's reads that table's shards, so
        # states sharing a table (act 1's fg layout, a clock two states run) declare it once; tables are read only
        self.shards, self.by_values = {}, {}

    def get(self, name):
        return V[self.planner + '_' + name]

    def put(self, name, value):
        return set_(self.planner + '_' + name, value)

    def change(self, name, by):
        return change(self.planner + '_' + name, by)

    @staticmethod
    def queue(page, kind):
        return 'aiz_world_q' + js_string(page) + ('_fill' if kind == 2 else '_wet' if kind else '_base')

    # background pages have no wet pass: each piece carries its row's water palette phase
    @staticmethod
    def kinds(page):
        slot = page['renderSlot']
        return [0, 2] if slot == 'background-low' else [0] if slot == 'background-high' else [0, 1]

    def data(self, id, values):
        key = tuple(values)
        if key in self.by_values:
            self.shards[id] = self.by_values[key]
            return
        chunks = []
        for start in range(0, len(values), MAX_LIST):
            name = id + '_' + str(len(chunks))
            chunks.append(name)
            self.declarations.append(list_(name, values[start:start + MAX_LIST]))
        if not chunks:
            chunks.append(id + '_0')
            self.declarations.append(list_(id + '_0', []))
        self.shards[id] = chunks
        self.by_values[key] = chunks

    # a sharded table's read branches on the index at each shard boundary it passes, so it costs one test per boundary;
    # every planner index is in range
    def read(self, id, index, destination):
        names = self.shards[id]

        def at(part):
            return self.put(destination, item(names[part], index - part * MAX_LIST if part else index))

        def from_part(part):
            if part == len(names) - 1:
                return at(part)
            return when(index > (part + 1) * MAX_LIST, [from_part(part + 1)], else_=[at(part)])

        return [from_part(0)]

    def dispatch(self, pages, kind):
        if len(pages) == 1:
            queue = self.queue(pages[0]['index'], kind)
            return [append(queue, self.get('costume')), append(queue, self.get('x')), append(queue, self.get('y'))]
        half = len(pages) // 2
        return when(~(self.get('page') > pages[half - 1]['index']), self.dispatch(pages[:half], kind),
                    else_=self.dispatch(pages[half:], kind))

    # * a node's frame is start + tile phase + palette phase * tile count: a chain table numbers its nodes' distinct
    # (tile clock, palette clock, tile count) combos & fill appends each combo's offset, so a node reads one offset
    def combos(self, nodes):
        keys = {}
        combo = [keys.setdefault((node['tileClock'], node['paletteClock'], node['tileCount']), len(keys) + 1)
                 for node in nodes[1:]]

        def fill(offsets):
            appends = []
            for tile_clock, palette_clock, tile_count in keys:
                tile = self.get('tile' + js_string(tile_clock - 1)) if tile_clock else 0
                offset = add(tile, self.get('palette' + js_string(palette_clock - 1)) * tile_count) if palette_clock else tile
                appends.append(append(offsets, offset))
            return [clear(offsets), appends]

        return {'combo': combo, 'fill': fill}

    # one chain's nodes from node: each frame alias its combo's offset picks, emitted when it has art (a background node
    # reads fill too); node tables past MAX_LIST (act 2's normal state) branch once per node on its shard
    def node_work(self, prefix, offsets, emitter, fill=False):
        fields = ['next', 'start', 'combo', *(['fill'] if fill else [])]
        parts = len(self.shards[prefix + '_next'])
        if any(len(self.shards[prefix + '_' + field]) != parts for field in fields):
            raise ValueError('AIZ chain fields of ' + prefix + ' must shard alike')

        def body(part):
            def at(field):
                node = self.get('node')
                return item(self.shards[prefix + '_' + field][part], node - part * MAX_LIST if part else node)

            return [
                self.put('frame', at('start') + item(offsets, at('combo'))),
                *self.read(prefix + '_frames', self.get('frame'), 'alias'),
                self.put('fill', at('fill')) if fill else [],
                when(self.get('alias') > 0, [call(emitter['id'])]),
                self.put('node', at('next')),
            ]

        def from_part(part):
            if part == parts - 1:
                return body(part)
            return [when(self.get('node') > (part + 1) * MAX_LIST, from_part(part + 1), else_=body(part))]

        return from_part(0)

    def build(self):
        compiled, view, get, put = self.compiled, self.view, self.get, self.put
        targets, media = [], []
        local = [
            'row', 'row_count', 'column', 'end', 'run', 'run_base', 'span', 'stop', 'row_chunk', 'row_slot', 'mixed',
            'chunk', 'slot', 'mode', 'cut', 'node', 'frame', 'alias', 'page', 'costume', 'x', 'y', 'left', 'top', 'water',
            'wet', 'fill', 'offset',
            'bg_table', 'bg_kind', 'bg_y', 'bg_top', 'bg_source', 'bg_water', 'bg_q', 'bg_row', 'bg_end', 'bg_g', 'bg_x',
            'bg_delta', 'bg_phase', 'bg_c', 'bg_k', 'bg_piece', 'bg_pieces', 'bg_wrap', 'bg_step', 'bg_slots',
            'bg_vx', 'bg_vy', 'bg_head', 'bg_head1', 'bg_j', 'bg_ty', 'bg_m', 'bg_clamp',
            *['tile' + str(i) for i in range(5)], *['palette' + str(i) for i in range(3)],
        ]
        for page in compiled['pages']:
            for kind in self.kinds(page):
                self.declarations.append(list_(self.queue(page['index'], kind), []))
        for field in ['page', 'costume', 'x', 'y']:
            self.data('aiz_world_alias_' + field, [alias[field] for alias in compiled['aliases'][1:]])
        terrain_pages = [page for page in compiled['pages'] if page['renderSlot'].startswith('foreground')]
        background_pages = [page for page in compiled['pages'] if not page['renderSlot'].startswith('foreground')]
        low_pages = [page for page in background_pages if page['renderSlot'] == 'background-low']
        half_width, half_height = view['halfWidth'], self.half_height
        emit = procedure('aiz_world_emit_alias', [
            *self.read('aiz_world_alias_page', get('alias'), 'page'),
            *self.read('aiz_world_alias_costume', get('alias'), 'costume'),
            *self.read('aiz_world_alias_x', get('alias'), 'offset'),
            put('x', get('column') * 32 + 16 - get('left') + (get('offset') - half_width)),
            *self.read('aiz_world_alias_y', get('alias'), 'offset'),
            put('y', half_height - (get('row') * 32 + 16) + get('top') - get('offset')),
            when(get('wet'), self.dispatch(terrain_pages, 1), else_=self.dispatch(terrain_pages, 0)),
        ])
        # a background alias lands at its piece's view top-left (bg_vx, bg_vy) plus its image centre
        background_emit = procedure('aiz_world_emit_background', [
            *self.read('aiz_world_alias_page', get('alias'), 'page'),
            *self.read('aiz_world_alias_costume', get('alias'), 'costume'),
            *self.read('aiz_world_alias_x', get('alias'), 'offset'),
            put('x', get('bg_vx') + (get('offset') - half_width)),
            *self.read('aiz_world_alias_y', get('alias'), 'offset'),
            put('y', half_height - get('bg_vy') - get('offset')),
            when(get('fill'), self.dispatch(low_pages, 2), else_=self.dispatch(background_pages, 0)),
        ])
        offsets_list, background_offsets = 'aiz_world_offsets', 'aiz_world_bg_offsets'
        self.declarations.extend([list_(offsets_list, []), list_(background_offsets, [])])
        procedures, state_calls = [emit, background_emit], []

        background_work, piece_work = self.background(background_emit, background_offsets)
        procedures.extend([piece_work, background_work])

        for state in compiled['states']:
            proc, selected = self.state_plan(state, emit, background_work, offsets_list)
            procedures.append(proc)
            state_calls.append(when(selected, [call(proc['id'])]))
        prepare = [[clear(self.queue(page['index'], kind)) for page in compiled['pages'] for kind in self.kinds(page)],
                   when(V.aiz_world_enabled, state_calls)]
        targets.append(sprite(self.planner, 'Angel Island World Planner',
                              [declare(self.planner + '_' + name) for name in local],
                              [receive(self.planner + '_prepare', 'aiz_world_prepare', prepare)]))
        targets[0]['procedures'].extend(procedures)
        for page in compiled['pages']:
            targets.append(self.page_sprite(page))
            # costume numbers count a blank first (physical art + 2), the blank the presentation hands in
            entries = [self.blank, *page['entries']] if js_truthy(self.blank) else page['entries']
            media.append({'targetName': page['name'], 'entries': entries, 'bitmapResolution': 2})
        names = [page['name'] for page in compiled['pages']]
        return {'declarations': self.declarations, 'targets': targets, 'media': media, 'procedures': [],
                'renderEvents': render_events, 'metadata': compiled['metadata'], 'compiled': compiled,
                'fencedTargets': names if view['fencing'] else [], 'compactTargets': names}

    # the background: global tables, groups, heads & chains (compile_background), the delta & flame tables
    def background(self, background_emit, background_offsets):
        bg, view, get, put, data, read = self.compiled['background'], self.view, self.get, self.put, self.data, self.read
        native, B = self.native, 'aiz_world_bg'
        # a group's chains are two blocks of pieces * slots heads, priority 0 at head & priority 1 at head1 (0 when all its
        # chains are empty, as in all but 40 groups); blocks are 1-based & identical blocks shared, so the heads fit one
        # shard
        heads, blocks = [], {}

        def head_block(chains):
            key = tuple(chains)
            if key not in blocks:
                blocks[key] = len(heads) + 1
                heads.extend(chains)
            return blocks[key]

        group_heads = []
        for group in bg['groups']:
            n = group['pieces'] * group['slots']
            low, high = bg['heads'][group['head']:group['head'] + n], bg['heads'][group['head'] + n:group['head'] + 2 * n]
            group_heads.append({'head': head_block(low) if n else 0, 'head1': head_block(high) if any(high) else 0})
        for field in ['kind', 'rows', 'rowBase', 'transitionRows']:
            data(B + '_table_' + field, [table[field] for table in bg['tables']])
        for field in GROUP_FIELDS:
            values = [group['head'] for group in group_heads] if field == 'head' else [group[field] for group in bg['groups']]
            data(B + '_group_' + field, values)
        data(B + '_group_head1', [group['head1'] for group in group_heads])
        data(B + '_group_stamps', [_stamps_for(group, view) for group in bg['groups']])
        data(B + '_row_group', bg['rowGroup'])
        data(B + '_heads', heads)
        background_combos = self.combos(bg['nodes'])
        for field in ['next', 'start', 'fill']:
            data(B + '_' + field, [node[field] for node in bg['nodes'][1:]])
        data(B + '_combo', background_combos['combo'])
        data(B + '_frames', bg['frames'])
        data(B + '_haze', bg['haze'])
        data(B + '_wave', bg['wave'])
        data(B + '_flame', bg['flame'])

        def group(field, destination):
            return read(B + '_group_' + field, get('bg_g'), destination)

        # a group's head bases at the row's water phase, read once before its pieces (bg_slots already read)
        group_chains = [
            *group('head', 'bg_head'), self.change('bg_head', get('bg_phase')),
            *group('head1', 'bg_head1'), when(get('bg_head1') > 0, [self.change('bg_head1', get('bg_phase'))]),
        ]

        def piece_chains(head):
            return [
                *read(B + '_heads', get(head) + get('bg_piece') * get('bg_slots'), 'node'),
                until(get('node').eq(0), self.node_work(B, background_offsets, background_emit, True)),
            ]

        # a piece's chains, priority 0 then priority 1 when the group has any: head base + piece * slots
        piece_work = procedure('aiz_world_bg_piece', [
            *piece_chains('bg_head'),
            when(get('bg_head1') > 0, piece_chains('bg_head1')),
        ])

        def table_bounds():
            return [
                *read(B + '_table_rows', get('bg_table'), 'offset'),
                when(get('bg_end') > get('offset'), [put('bg_end', get('offset'))]),
            ]

        # AIZTrans_WavyFlame: native column k shows bg y + AIZ_FlameVScroll[((frame >> 2) + 2(k + 1)) & 15] at x $1000 +
        # (counter & $60), the plane repeating the 512 px fire region every 512 px
        fire = _fire_grid(view)
        flame_index = (get('bg_q') + 2 * (get('bg_j') - fire['shift'] / 16 + 1)) % 16 + 1
        column_x = 16 * get('bg_j') + fire['x0'] if fire['x0'] else 16 * get('bg_j')
        fire_column = [
            put('bg_vx', column_x), *group('y0', 'bg_vy'), put('bg_vy', get('bg_vy') - get('bg_ty')),
            *group('pieces', 'bg_pieces'),
            when(get('bg_pieces') > 0, [*group('slots', 'bg_slots'), *group_chains, call(piece_work['id'])]),
            *group('y1', 'bg_row'), self.change('bg_g', 1),
        ]
        fire_work = [
            put('bg_m', floor(V.aiz_world_fire_x / 32) % 4 * 32), put('bg_j', 0), put('bg_phase', 0),
            repeat(fire['columns'], [
                *read(B + '_flame', flame_index, 'bg_ty'),
                put('bg_ty', get('bg_y') + (get('bg_ty') - native['top'])),
                put('bg_piece', (get('bg_m') - fire['shift'] + 16 * get('bg_j')) % 512 / 16),
                put('bg_row', get('bg_ty')), when(get('bg_row') < 0, [put('bg_row', 0)]),
                put('bg_end', get('bg_ty') + view['height']),
                put('offset', 0), *table_bounds(),
                *read(B + '_table_rowBase', get('bg_table'), 'offset'),
                when(get('bg_row') < get('bg_end'), [
                    *read(B + '_row_group', get('offset') + get('bg_row') + 1, 'bg_g'),
                    until(~(get('bg_row') < get('bg_end')), fire_column),
                ]),
                self.change('bg_j', 1),
            ]),
        ]
        # each visible group's x from its band (floor(source * rate + cloud * drift + offset), the intro's never past its
        # source), less the row's delta: AIZ1_WaterBGDeformDelta under water, AIZ2_ALZ_BGDeformDelta above it in act 2
        water_on = V.aiz_world_water_enabled.eq(1)
        row_delta = when(get('wet').eq(1), [*read(B + '_wave', (get('bg_q') + get('bg_vy')) % 64 + 1, 'bg_delta')], else_=[
            when(get('bg_kind').eq(KIND['normal2']), [*read(B + '_haze', (get('bg_q') + get('bg_vy')) % 32 + 1, 'bg_delta')]),
        ])
        row_phase = when(V.aiz_world_submerged.eq(1), [
            when(get('wet').eq(1), [*read(B + '_table_transitionRows', get('bg_table'), 'bg_phase'), self.change('bg_phase', 1)]),
        ], else_=[
            put('bg_phase', get('bg_vy') - get('bg_water') + 1), when(get('bg_phase') < 0, [put('bg_phase', 0)]),
            *read(B + '_table_transitionRows', get('bg_table'), 'offset'),
            when(get('bg_phase') > get('offset'), [put('bg_phase', get('offset'))]),
        ])
        # piece c of a group sits at plane x origin + c * step; a wrapping group repeats its pieces, a real-layout group
        # shows plane x below 0 as the first 512 px (x mod 512); the group's fields are read once, before its stamps
        stamp_piece = when(get('bg_wrap').eq(1), [put('bg_piece', get('bg_c') % get('bg_pieces')), call(piece_work['id'])], else_=[
            when(get('bg_clamp').eq(1) & (get('bg_c') < INTRO_JUNGLE['columns']), [
                put('bg_piece', INTRO_JUNGLE['piece']), call(piece_work['id']),
            ], else_=[when(get('bg_c') < 0, [
                when((512 % get('bg_step')).eq(0), [put('bg_piece', get('bg_c') % (512 / get('bg_step'))), call(piece_work['id'])]),
            ], else_=[when(get('bg_c') < get('bg_pieces'), [put('bg_piece', get('bg_c')), call(piece_work['id'])])])]),
        ])
        row_work = [
            *group('rate', 'bg_x'), *group('drift', 'offset'),
            put('bg_x', get('bg_source') * get('bg_x') + V.aiz_world_cloud * get('offset')),
            *group('offset', 'offset'), put('bg_x', floor(get('bg_x') + get('offset'))),
            when(get('bg_kind').eq(KIND['intro']) & (get('bg_x') > get('bg_source')), [put('bg_x', get('bg_source'))]),
            *group('y0', 'bg_vy'), put('wet', 0),
            put('bg_clamp', 0),
            when(get('bg_kind').eq(KIND['intro']) & ~(get('bg_source') < INTRO_JUNGLE['source'])
                 & ((get('bg_vy') < INTRO_JUNGLE['rows'][0]) | ~(get('bg_vy') < INTRO_JUNGLE['rows'][1])), [put('bg_clamp', 1)]),
            when(water_on & ~(get('bg_vy') < get('bg_water')), [put('wet', 1)]),
            put('bg_delta', 0),
            when(~get('bg_kind').eq(KIND['intro']), [row_delta]),
            put('bg_phase', 0), *group('slots', 'bg_slots'),
            when((get('bg_slots') > 1) & V.aiz_world_water_enabled.eq(1), [row_phase]),
            put('bg_vy', get('bg_vy') - get('bg_top')),
            put('bg_x', get('bg_x') - get('bg_delta') - native['left']), *group('origin', 'bg_vx'),
            put('bg_x', get('bg_x') - get('bg_vx')),
            *group('step', 'bg_step'), put('bg_c', floor(get('bg_x') / get('bg_step'))),
            put('bg_vx', get('bg_c') * get('bg_step') - get('bg_x')),
            *group('stamps', 'bg_k'), *group('wrap', 'bg_wrap'), *group_chains,
            until(get('bg_k').eq(0), [
                stamp_piece,
                self.change('bg_vx', get('bg_step')), self.change('bg_c', 1), self.change('bg_k', -1),
            ]),
        ]
        band_work = [
            put('bg_source', V.aiz_world_bg_source),
            when(get('bg_kind').eq(KIND['normal1']), [put('bg_source', get('bg_source') - 0x1300)]),
            when(get('bg_kind').eq(KIND['intro']), [put('bg_source', floor(get('bg_source') / 2))]),
            put('bg_row', get('bg_top')), when(get('bg_row') < 0, [put('bg_row', 0)]),
            put('bg_end', get('bg_top') + view['height']),
            *table_bounds(),
            when(get('bg_row') < get('bg_end'), [
                *read(B + '_table_rowBase', get('bg_table'), 'offset'),
                *read(B + '_row_group', get('offset') + get('bg_row') + 1, 'bg_g'),
                until(~(get('bg_row') < get('bg_end')), [
                    *group('pieces', 'bg_pieces'), when(get('bg_pieces') > 0, row_work),
                    *group('y1', 'bg_row'), self.change('bg_g', 1),
                ]),
            ]),
        ]
        background_work = procedure('aiz_world_bg_plan', [
            background_combos['fill'](background_offsets),
            *read(B + '_table_kind', get('bg_table'), 'bg_kind'),
            put('bg_top', 0 - V.camera_y - NATIVE['halfHeight']),
            when(get('bg_kind').eq(KIND['normal1']), [put('bg_y', floor(get('bg_top') / 2))]),
            when(get('bg_kind').eq(KIND['intro']), [put('bg_y', floor(get('bg_top')))]),
            when(get('bg_kind').eq(KIND['normal2']), [
                put('bg_y', floor((get('bg_top') - V.aiz_world_shake) / 2) + V.aiz_world_shake + V.aiz_world_bg_shift),
            ]),
            when(get('bg_kind').eq(KIND['fire']), [put('bg_y', floor(V.aiz_world_fire_y))]),
            put('bg_top', get('bg_y') - native['top']), put('bg_q', floor(V.aiz_world_frame / 4)),
            put('bg_water', get('bg_top') + floor(V.aiz_world_water + V.camera_y + (self.half_height + 0.5))),
            when(get('bg_kind').eq(KIND['fire']), fire_work, else_=band_work),
        ])
        return background_work, piece_work

    # a state's clock tables & the reads of their current phases, tile banks first
    def clock_work(self, state_id, state):
        clock_work = []
        for bank in state['tileBanks']:
            index = int(bank['bank'][5:])
            key = state_id + '_clock_tile' + str(index)
            self.data(key, _clock_timeline(bank))
            clock_work.extend(self.read(key, V['aiz_world_tile' + str(index) + '_ticks'] % bank['periodTicks'] + 1,
                                        'tile' + str(index)))
        for index, bank in enumerate(state['paletteBanks']):
            key = state_id + '_clock_palette' + str(index)
            self.data(key, _clock_timeline(bank))
            clock_work.extend(self.read(key, V.aiz_world_palette_ticks % bank['periodTicks'] + 1, 'palette' + str(index)))
        return clock_work

    # a state's tables, its plan procedure & the test that selects it
    def state_plan(self, state, emit, background_work, offsets_list):
        view, get, put, data, read = self.view, self.get, self.put, self.data, self.read
        id = 'aiz_world_s' + js_string(state['act']) + '_' + js_string(state['id'])
        state_combos = self.combos(state['nodes'])
        for field in ['heads', 'patchOffset', 'patchHeads', 'frames']:
            data(id + '_' + field, state[field])
        for field in ['next', 'start']:
            data(id + '_' + field, [node[field] for node in state['nodes'][1:]])
        data(id + '_combo', state_combos['combo'])
        clock_work = self.clock_work(id, state)
        grid, grid_id = state['layouts']['foreground'], id + '_foreground_layout'
        rows = grid['heightChunks'] * 4
        tree_event = state['treeEvent']
        if not tree_event:
            layout = [chunk for row in grid['rows'] for chunk in row]
            data(grid_id, layout)
            if state['act'] == 2 and (self.shards[grid_id][0] != foreground_layout(2) or len(layout) > MAX_LIST):
                raise ValueError('AIZ act 2 state ' + state['name'] + ' must read the shared foreground layout '
                                 + foreground_layout(2))
        # * the plane's occupied runs per priority (act 1's w/ the tree box cut for a running reveal): only cells whose
        # head or wet patch holds a chain, in order; run_row item (carved * 2 + priority) * rows + row + 1 starts a row
        carve, bandable = state['act'] == 1 and not tree_event, state['act'] == 2
        if bandable and rows <= BAND['firstRow']:
            raise ValueError('AIZ act 2 has no ship band rows')
        run_row, runs = [], []
        self.plane_runs(state, grid, rows, carve, run_row, runs,
                        ship_loop_columns(view['halfWidth']) if state['act'] == 2 and not tree_event else ())
        data(id + '_run_row', run_row)
        data(id + '_runs', runs)

        def run_from():
            return floor(get('span') / RUN_SPAN)

        next_run = [self.change('run', 1), *read(id + '_runs', get('run'), 'span')]
        band = state['band']

        # a row's own work, once it has a run in view: where its cells' chunks & slots start, its water mode (1 dry, 2
        # wet, 3 submerged heads) & whether the water line cuts it (mixed: its wet patches at cut + band - 1 also draw)
        def row_start(priority):
            if tree_event:
                slots = [put('row_slot', add(priority * state['chunkCount'] * 16,
                                             floor((get('row') - 20) / 4) * 32 + get('row') % 4 * 4))]
            else:
                slots = [
                    put('row_chunk', floor(get('row') / 4) * grid['widthChunks'] + 1),
                    put('row_slot', add((priority * state['chunkCount'] - state['chunkBase']) * 16, get('row') % 4 * 4)),
                ]
            return [
                slots,
                put('cut', get('water') - get('row') * 32), put('mode', 1),
                when(V.aiz_world_water_enabled & (get('cut') < 32), [
                    put('mode', 2), when(get('cut') > -band, [put('mode', 1)]), when(V.aiz_world_submerged, [put('mode', 3)]),
                ]),
                put('mixed', 0),
                when((V.aiz_world_water_enabled & ~V.aiz_world_submerged) & ((get('cut') < 32) & (get('cut') > -band)),
                     [put('mixed', 1)]),
                self.change('cut', band - 1),
            ]

        if tree_event:
            cell_slot = [put('slot', get('row_slot') + (floor((get('column') - 356) / 4) * 16 + get('column') % 4))]
        else:
            cell_slot = [
                *read(grid_id, get('row_chunk') + floor(get('column') / 4), 'chunk'),
                put('slot', get('row_slot') + (get('chunk') * 16 + get('column') % 4)),
            ]
        cell_work = [
            cell_slot,
            *read(id + '_heads', get('slot') * 3 + get('mode'), 'node'), put('wet', 0),
            until(get('node').eq(0), self.node_work(id, offsets_list, emit)),
            when(get('mixed').eq(1), [
                *read(id + '_patchOffset', get('slot') + 1, 'offset'), when(get('offset') > 0, [
                    *read(id + '_patchHeads', get('offset') + get('cut'), 'node'), put('wet', 1),
                    until(get('node').eq(0), self.node_work(id, offsets_list, emit)),
                ]),
            ]),
        ]
        # each view row the map holds, from its first run ending past the view's first column, each run's columns up to
        # the view's end; an act 2 plane under the ship band starts at the band's cut (the rows wholly below it), & the
        # band draws its rows from y $A00 from the ship camera
        view_rows, cut = math.ceil(view['height'] / 32) + 1, self.native['top'] + BAND['line']

        def plane_work(priority, band_plane=False):
            if band_plane:
                origin = [put('left', V.aiz_world_band_x - view['halfWidth']),
                          put('top', 0 - V.aiz_world_band_y - self.half_height)]
                rows_shown = [when(get('row') < BAND['firstRow'], [put('row', BAND['firstRow'])]),
                              put('row_count', rows - BAND['firstRow'])]
            else:
                origin = [put('left', V.camera_x - view['halfWidth']), put('top', 0 - V.camera_y - self.half_height)]
                rows_shown = when(V.aiz_world_band, [
                    put('row_count', add(view_rows, get('row'))), put('row', floor((get('top') + (cut + 31)) / 32)),
                    self.change('row_count', 0 - get('row')),
                ]) if bandable else []
            runs_in_view = [
                until(get('span') % RUN_SPAN > get('column'), next_run),
                when(run_from() < get('end'), [
                    row_start(priority),
                    until(~(run_from() < get('end')), [
                        when(run_from() > get('column'), [put('column', run_from())]),
                        put('stop', get('span') % RUN_SPAN), when(get('stop') > get('end'), [put('stop', get('end'))]),
                        repeat(get('stop') - get('column'), [cell_work, self.change('column', 1)]),
                        *next_run,
                    ]),
                ]),
            ]
            return [
                origin,
                put('water', V.aiz_world_water),
                put('run_base', priority * rows), when(V.aiz_world_tree_event > 0, [self.change('run_base', 2 * rows)]) if carve else [],
                put('row', floor(get('top') / 32)), put('row_count', view_rows),
                rows_shown,
                repeat(get('row_count'), [
                    when(~(get('row') < 0) & (get('row') < rows), [
                        put('column', floor(get('left') / 32)),
                        put('end', get('column') + (math.ceil(view['width'] / 32) + 1)),
                        *read(id + '_run_row', get('run_base') + get('row') + 1, 'run'), *read(id + '_runs', get('run'), 'span'),
                        *runs_in_view,
                    ]),
                    self.change('row', 1),
                ]),
            ]

        background_call = [] if tree_event else [
            put('bg_table', state['backgroundTable'][0]),
            *[when(V.aiz_world_bg_mode.eq(mode), [put('bg_table', state['backgroundTable'][mode])]) for mode in [1, 2, 3]],
            when(get('bg_table') > 0, [call(background_work['id'])]),
        ]

        def band_work(priority):
            return [when(V.aiz_world_band, plane_work(priority, True))] if bandable else []

        body = [*clock_work, state_combos['fill'](offsets_list), *background_call, *plane_work(0), *band_work(0),
                *plane_work(1), *band_work(1)]
        proc = procedure(id + '_plan', body)
        if tree_event:
            selected = V.s3k_act.eq(1) & V.aiz_world_tree_event.eq(tree_event)
        else:
            selected = V.s3k_act.eq(state['act']) & V.aiz_world_state.eq(state['id'])
        return proc, selected

    # the occupied runs of each plane (carved or not, then priority 0 & 1), as _cell_runs lays them
    @staticmethod
    def plane_runs(state, grid, rows, carve, run_row, runs, loop_columns=()):
        columns, tree_event = grid['widthChunks'] * 4, state['treeEvent']
        heads, patch_offset = state['heads'], state['patchOffset']
        chunk_base, chunk_count = state['chunkBase'], state['chunkCount']
        # a slot holds a chain when any of its three heads or its patch offset is set
        filled = [bool(heads[slot * 3] or heads[slot * 3 + 1] or heads[slot * 3 + 2] or patch_offset[slot] > 0)
                  for slot in range(len(patch_offset))]
        copied = dict(loop_columns)

        def check_chunks(chunks):
            for chunk in chunks:
                if chunk < chunk_base or chunk >= chunk_base + chunk_count:
                    raise ValueError('AIZ world chunk ' + js_string(chunk) + ' outside state ' + state['name'])

        # a row's occupancy: a tree state sees only the tree box (rows 20-35, columns 356-363), a carved plane all but it
        def occupied_rows(carved, priority):
            def occupied_row(r):
                tree_row, quarter = 20 <= r < 36, r % 4 * 4
                if tree_event:
                    row = [False] * columns
                    if tree_row:
                        for c in range(356, 364):
                            chunk = 256 + (r - 20) // 4 * 2 + (c - 356) // 4
                            row[c] = filled[(priority * chunk_count + chunk - chunk_base) * 16 + quarter + c % 4]
                    return row
                chunks = grid['rows'][r // 4]
                check_chunks(chunks[:grid['widthChunks']])
                base = priority * chunk_count - chunk_base
                # a column the ship loop may copy into (ship_loop_columns) also visits the cells its source fills
                return [False if carved and tree_row and 356 <= c < 364 else
                        filled[(base + chunks[c // 4]) * 16 + quarter + c % 4]
                        or (c // 4 in copied and filled[(base + chunks[copied[c // 4]]) * 16 + quarter + c % 4])
                        for c in range(columns)]

            return occupied_row

        for carved in ([False, True] if carve else [False]):
            for priority in [0, 1]:
                _cell_runs(occupied_rows(carved, priority), rows, columns, run_row, runs)

    def page_sprite(self, page):
        id = 'aiz_world_page' + js_string(page['index'])
        slot = page['renderSlot']
        base = ('background_render' if slot == 'background-low' else 'aiz_background_high_render'
                if slot == 'background-high' else 'terrain_low_render' if slot == 'foreground-low' else 'terrain_high_render')
        wet = 'aiz_terrain_water_low_render' if slot == 'foreground-low' else 'aiz_terrain_water_high_render'
        scripts = []
        for kind in self.kinds(page):
            queue = self.queue(page['index'], kind)
            message = 'aiz_background_base_render' if kind == 2 else wet if kind else base
            scripts.append(receive(id + ['_base', '_wet', '_fill'][kind], message, [
                set_(id + '_read', 1), until(V[id + '_read'] > length(queue), [
                    self.draw(item(queue, V[id + '_read'] + 1), item(queue, V[id + '_read'] + 2), item(queue, V[id + '_read'])),
                    change(id + '_read', 3),
                ]),
            ]))
        return sprite(id, page['name'], [declare(id + '_read')], scripts, [], {'size': 200})
