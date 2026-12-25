# zones/angel-island/intake/intake_world.py
# decode angel island's indexed world states, independent animation layers, exact water boundary cells & deformed background pieces
import collections
import functools
import json
import math
from pathlib import Path
import re
import struct
import sys
from typing import NamedTuple, TypedDict

# the fixtures' recipe runs this file directly (see its end); the media pass loads it w/ tools already on the path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools/media'))
import s3k_assets as lib  # noqa: E402

WATER = lib.load_module(Path(__file__).with_name('intake_water.py'))
DECODED = lib.PROJECT / 'reference/angel-island/decoded'
SCREEN_SOURCE = lib.read_original('zones/angel-island/intake/intake_world.py', 'SCREEN_SOURCE', str)
CELL = 32
PAGE_ART = 2046
WATER_PATCH = 8
# act 2's one patched foreground chunk & where it comes from, then the background rows whose first four chunks repeat
# another row's, as (source row, target row)
PATCH_ROW, PATCH_COLUMN, PATCH_SOURCE_ROW, PATCH_SOURCE_COLUMN = lib.read_original('zones/angel-island/intake/intake_world.py', 'FOREGROUND_PATCH', tuple)
BACKGROUND_ROW_COPIES = lib.read_original('zones/angel-island/intake/intake_world.py', 'BACKGROUND_ROW_COPIES', list)


@functools.lru_cache
def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_text())


@functools.lru_cache
def layout(act):
    grid = json.loads((DECODED / f'act{act}/layout.json').read_text())
    if act == 2:
        foreground, background = grid['foreground']['rows'], grid['background']['rows']
        foreground[PATCH_ROW][PATCH_COLUMN] = foreground[PATCH_SOURCE_ROW][PATCH_SOURCE_COLUMN]
        for source_row, target_row in BACKGROUND_ROW_COPIES:
            background[target_row][:4] = background[source_row][:4]
    return grid


@functools.lru_cache
def source_table(label, path='sonic3k.asm'):
    text = lib.source(path).decode('latin-1')
    body = text.split('\n' + label + ':', 1)[1]
    values = []
    for raw in body.splitlines():
        line = raw.split(';', 1)[0].strip()
        if values and (not line or ':' in line or not line.startswith(('dc.w', 'dc.b'))):
            break
        match = re.match(r'dc\.[wb]\s+(.*)', line)
        if match:
            values.extend(lib.asm_number(token.strip()) for token in match[1].split(','))
    assert values, (path, label)
    return tuple(values)


def palette_words(palette, indices, words):
    result = bytearray(palette)
    assert len(indices) == len(words)
    for index, word in zip(indices, words):
        result[index * 3:(index + 1) * 3] = lib.genesis_rgb(struct.pack('>H', word))
    return bytes(result)


def palette_bank(name, label, indices, count, ticks):
    words = source_table(label)
    assert len(words) >= len(indices) * count
    return {'bank': name, 'kind': 'palette', 'source': 'sonic3k.asm:' + label,
            'indices': list(indices), 'frames': [list(words[n * len(indices):(n + 1) * len(indices)]) for n in range(count)],
            'durationsTicks': [ticks] * count, 'periodTicks': ticks * count}


EMBER_INDICES = lib.read_original('zones/angel-island/intake/intake_world.py', 'EMBER_INDICES', list)


# anipal's counters are independent; only words their loop bounds reach become frames, except the intro's flame banks
# adaptation: loc_221E wraps Palette_cycle_counter0 at $50 & Palette_cycle_counters+$02 at $3C, hiding 6 of the 16
# entries AnPal_PalAIZ1_3 & _4 hold; both walk all 16 here (Sonic 3 A.I.R.'s fix), one every 10 ticks as the source
def palette_banks(act, mode):
    if act == 1:
        if mode == 'intro':
            return [palette_bank('flame-light', 'AnPal_PalAIZ1_3', range(50, 54), 16, 10),
                    palette_bank('flame-edge', 'AnPal_PalAIZ1_4', range(61, 64), 16, 10)]
        return [palette_bank('waterfall', 'AnPal_PalAIZ1_1', range(43, 47), 4, 8),
                palette_bank('leaves', 'AnPal_PalAIZ1_2', range(60, 63), 8, 8)]
    early = mode == 'first-tree'
    ship = mode == 'bombership'
    middle = palette_bank('ember', 'AnPal_PalAIZ2_3' if ship else 'AnPal_PalAIZ2_2', EMBER_INDICES, 8, 6)
    if early:
        middle['indices'].append(46)
        middle['frames'] = [frame + [frame[-1]] for frame in middle['frames']]
    return [palette_bank('firefall', 'AnPal_PalAIZ2_1', range(60, 64), 4, 6), middle,
            palette_bank('glow', 'AnPal_PalAIZ2_5' if ship else 'AnPal_PalAIZ2_4', [49], 26, 2)]


def tile_banks(act, enabled=True, first_tree=False):
    banks = []
    if not enabled:
        return banks
    for index, bank in enumerate(level(act)['animatedTiles']['declarations']):
        if first_tree and index:
            continue
        durations = [(bank['duration'] if bank['duration'] >= 0 else ticks) + 1 for _, ticks in bank['frameData']]
        offsets = [offset for offset, _ in bank['frameData']]
        banks.append({'bank': f'tile-{index}', 'kind': 'tiles', 'source': bank['source'], 'tileStart': bank['vramTile'],
                      'tileCount': bank['tiles'], 'offsets': offsets, 'durationsTicks': durations,
                      'periodTicks': sum(durations), 'uniqueOffsets': list(dict.fromkeys(offsets))})
    return banks


# phase zero is the first anipal update after cleared counters, as on a direct act start
def palette_at(act, tick, dry_base, mode='normal'):
    assert isinstance(tick, int) and tick >= 0
    palette = palette_words(dry_base, [46], [0xA0E]) if act == 2 and mode != 'first-tree' else dry_base
    for bank in palette_banks(act, mode):
        phase_tick = tick % bank['periodTicks']
        frame = 0
        while phase_tick >= bank['durationsTicks'][frame]:
            phase_tick -= bank['durationsTicks'][frame]
            frame += 1
        palette = palette_words(palette, bank['indices'], bank['frames'][frame])
    return palette


# the camera x range of each art state w/ both ends fixed, its 640 px view reach included; the others end at the map's
# width. then the palette words both acts' rising fire loads
STATE_X = lib.read_original('zones/angel-island/intake/intake_world.py', 'STATE_X', dict)
FIRE_RISE_WORDS = lib.read_original('zones/angel-island/intake/intake_world.py', 'FIRE_RISE_WORDS', list)


def state_specs(act):
    data = level(act)
    normal = lib.palettes(data['palette']['source'], data['water']['palette']['source'])
    width = layout(act)['foreground']['widthChunks'] * 128
    if act == 1:
        intro = lib.palettes(data['artSets']['intro']['palette']['source'], data['water']['palette']['source'])
        # wideForeground names the wide view's foreground rule left of the main jungle (foreground_grid)
        return [
            {'name': 'normal', 'palette': normal[0], 'wet': normal[1], 'art': '', 'mode': 'normal', 'x': STATE_X[1]['normal'], 'animated': True,
             'wideForeground': 'jungle'},
            {'name': 'intro', 'palette': intro[0], 'wet': intro[1], 'art': 'intro', 'mode': 'intro', 'x': STATE_X[1]['intro'], 'animated': False,
             'wideForeground': 'strip'},
            {'name': 'intro-after-1000', 'palette': intro[0], 'wet': intro[1], 'art': 'intro', 'mode': 'normal', 'x': STATE_X[1]['intro-after-1000'], 'animated': False,
             'wideForeground': 'strip'},
            {'name': 'intro-main-palette', 'palette': normal[0], 'wet': normal[1], 'art': 'intro', 'mode': 'normal', 'x': STATE_X[1]['intro-main-palette'], 'animated': False,
             'wideForeground': 'jungle'},
            {'name': 'normal-cave', 'palette': palette_words(normal[0], [47], [4]), 'wet': normal[1], 'art': '', 'mode': 'normal', 'x': STATE_X[1]['normal-cave'], 'animated': True},
            {'name': 'normal-pre-flames', 'palette': palette_words(normal[0], [47], [0xC02]), 'wet': normal[1], 'art': '', 'mode': 'normal', 'x': STATE_X[1]['normal-pre-flames'], 'animated': True},
            {'name': 'flames', 'palette': palette_words(normal[0], [47], [0xC02]), 'wet': normal[1], 'art': 'flames', 'mode': 'normal', 'x': [0x2E00 - 640, width], 'animated': True},
            {'name': 'fire-rise', 'palette': palette_words(palette_words(normal[0], [47], [0xC02]), range(49, 55), FIRE_RISE_WORDS), 'wet': normal[1], 'art': 'flames', 'mode': 'normal', 'x': [0x2E00 - 640, width], 'animated': True},
        ]
    ship = lib.palettes(data['artSets']['bombership']['palette']['source'], data['water']['palette']['source'])
    normal_palette = palette_words(normal[0], [46], [0xA0E])
    battleship = bytearray(ship[0])
    battleship[16 * 3:32 * 3] = lib.genesis_rgb(lib.source('Levels/AIZ/Palettes/Battleship.bin'))
    return [
        {'name': 'normal', 'palette': normal_palette, 'wet': normal[1], 'art': '', 'mode': 'normal', 'x': STATE_X[2]['normal'], 'animated': True},
        {'name': 'pre-ship-palette', 'palette': normal_palette, 'wet': normal[1], 'art': '', 'mode': 'bombership', 'x': STATE_X[2]['pre-ship-palette'], 'animated': True},
        {'name': 'first-tree', 'palette': normal[0], 'wet': normal[1], 'art': 'first-tree', 'mode': 'first-tree', 'x': STATE_X[2]['first-tree'], 'animated': True},
        {'name': 'fire-rise', 'palette': palette_words(normal[0], range(49, 55), FIRE_RISE_WORDS), 'wet': normal[1], 'art': 'first-tree', 'mode': 'first-tree', 'x': STATE_X[2]['fire-rise'], 'animated': True},
        {'name': 'bombership', 'palette': ship[0], 'wet': ship[1], 'art': 'bombership', 'mode': 'bombership', 'x': [0x3C00 - 640, width], 'animated': True},
        {'name': 'battleship', 'palette': bytes(battleship), 'wet': ship[1], 'art': 'bombership', 'mode': 'bombership', 'x': [0x3C00 - 640, width], 'animated': True},
    ]


# level.json lists the kinds each art set replaces; the rest, & first-tree, take the act's normal art
def decoded_art(act, state, kind):
    replaced = level(act)['artSets'].get(state['art'], {}).get('art', {})
    own = f'art/{state["art"]}/' if kind in replaced else ''
    return (DECODED / f'act{act}/{own}{kind}/combined.bin').read_bytes()


# only first-tree bypasses the ordinary aniplc banks, with the source's exact $230-word dma
def state_art(act, state):
    art = bytearray(decoded_art(act, state, 'tiles'))
    banks = tile_banks(act, state['animated'], state['art'] == 'first-tree')
    if state['art'] == 'first-tree':
        source = 'Levels/AIZ/Animated Tiles/Act2 First Tree.unc'
        label_body = lib.source('Lockon S3/LockOn Data.asm').decode('latin-1').split('ArtUnc_AniAIZ2_FirstTree:', 1)[1]
        source = re.search(r'binclude\s+"([^"]+)"', label_body)[1]
        payload = lib.source(source)
        assert len(payload) >= 0x230 * 2
        art[0xCA * 32:0xCA * 32 + 0x230 * 2] = payload[:0x230 * 2]
    for bank in banks:
        payload = lib.source(bank['source'])
        offset, start, count = bank['offsets'][0] * 32, bank['tileStart'] * 32, bank['tileCount'] * 32
        art[start:start + count] = payload[offset:offset + count]
    blocks, chunks = decoded_art(act, state, 'blocks'), decoded_art(act, state, 'chunks')
    return bytes(art), blocks, chunks, banks


# wide-view adaptation: one act 1 block carries vdp high priority in these slope chunks left of the fire-breath lock,
# drawing 4 diagonal jungle blocks in front of the act 1 fire curtain in wide views; demote it into low there
ACT1_DEMOTED_BLOCK = lib.read_original('zones/angel-island/intake/intake_world.py', 'ACT1_DEMOTED_BLOCK', int)
ACT1_DEMOTED_CHUNKS = frozenset(lib.read_original('zones/angel-island/intake/intake_world.py', 'ACT1_DEMOTED_CHUNKS', set))


@functools.lru_cache(maxsize=64)
def render_chunks(art, blocks, chunks, act=None):
    tiles = lib.tile_pixels(art)
    tiles += [bytes(64)] * (2048 - len(tiles))
    block_words = list(struct.unpack(f'>{len(blocks) // 2}H', blocks))
    block_words += [0] * (1024 * 4 - len(block_words))
    block_images = [[], []]
    for priority in [0, 1]:
        for block in range(1024):
            image = bytearray(256)
            for n, word in enumerate(block_words[block * 4:block * 4 + 4]):
                if bool(word & 0x8000) != bool(priority):
                    continue
                pixels = lib.flip(tiles[word & 2047], 8, 8, bool(word & 0x800), bool(word & 0x1000))
                pixels = bytes(value + ((word >> 13) & 3) * 16 if value else 0 for value in pixels)
                x, y = n % 2 * 8, n // 2 * 8
                for dy in range(8):
                    image[(y + dy) * 16 + x:(y + dy) * 16 + x + 8] = pixels[dy * 8:(dy + 1) * 8]
            block_images[priority].append(bytes(image))
    demoted = ACT1_DEMOTED_CHUNKS if act == 1 else frozenset()
    demoted_block = (
        bytes(hi or lo for lo, hi in zip(block_images[0][ACT1_DEMOTED_BLOCK], block_images[1][ACT1_DEMOTED_BLOCK]))
        if demoted else b''
    )
    result = []
    for chunk_id, offset in enumerate(range(0, len(chunks), 128)):
        words = struct.unpack('>64H', chunks[offset:offset + 128])
        passes = []
        for priority in [0, 1]:
            image = bytearray(16384)
            for n, word in enumerate(words):
                block_id = word & 1023
                if chunk_id in demoted and block_id == ACT1_DEMOTED_BLOCK:
                    if priority:
                        continue
                    source = demoted_block
                else:
                    source = block_images[priority][block_id]
                pixels = lib.flip(source, 16, 16, bool(word & 0x400), bool(word & 0x800))
                x, y = n % 8 * 16, n // 8 * 16
                for dy in range(16):
                    image[(y + dy) * 128 + x:(y + dy) * 128 + x + 16] = pixels[dy * 16:(dy + 1) * 16]
            passes.append(bytes(image))
        result.append(passes)
    return result


def prepared_state(act, state):
    art, blocks, chunks, banks = state_art(act, state)
    continued = state_grid(act, state, 'foreground')[1]
    base, variations = continued_chunks(render_chunks(art, blocks, chunks, act), continued), {}
    for bank in banks:
        images = {}
        payload = lib.source(bank['source'])
        for offset in bank['uniqueOffsets']:
            changed = bytearray(art)
            start, count = bank['tileStart'] * 32, bank['tileCount'] * 32
            changed[start:start + count] = payload[offset * 32:offset * 32 + count]
            images[offset] = base if offset == bank['offsets'][0] else continued_chunks(render_chunks(bytes(changed), blocks, chunks, act), continued)
        variations[bank['bank']] = images
    return {'base': base, 'variations': variations, 'banks': banks, 'paletteBanks': palette_banks(act, state['mode'])}


# a patch may omit a colour only when its base and every source palette frame equal the fixed water colour
def water_noop_indices(state, banks):
    equal = []
    for index in range(64):
        colours = {state['palette'][index * 3:index * 3 + 3]}
        for bank in banks:
            if index in bank['indices']:
                slot = bank['indices'].index(index)
                colours.update(lib.genesis_rgb(struct.pack('>H', frame[slot])) for frame in bank['frames'])
        if colours == {state['wet'][index * 3:index * 3 + 3]}:
            equal.append(index)
    return equal


class CellWriter:
    """Deduplicate world images while preserving each act's shared catalog contract."""

    def __init__(self, write_media=True):
        self.write_media = write_media
        self.images = {}
        self.page_images = set()
        self.physical = {}
        self.counts = collections.Counter()
        self.physical_counts = collections.Counter()
        self.pages = collections.defaultdict(list)
        self.max_mixed_draw = {}

    def emit(self, section, act, pixels, rgba, wet, **metadata):
        box = lib.crop_box(pixels, CELL, CELL)
        if not box:
            return None
        left, top, right, bottom = box
        cropped = b''.join(rgba[(y * CELL + left) * 4:(y * CELL + right) * 4] for y in range(top, bottom))
        pivot = {'x': 16 - left, 'y': 16 - top}
        slot = metadata.get('renderSlot', section)
        key = (slot, section, act, wet, box, cropped)
        if key not in self.images:
            name = f'a{act}-{section}-cell-{self.counts[section, act]:05d}'
            self.counts[section, act] += 1
            fields = {'role': 'cell', 'crop': {'left': left, 'top': top}, 'wet': wet, **metadata}
            if self.write_media:
                record = WATER.emit_rgba(section, name, right - left, bottom - top, cropped, pivot, act=act, **fields)
            else:
                record = {'name': name, 'width': right - left, 'height': bottom - top,
                          'pivot': pivot, 'rgbaSha256': lib.sha(cropped), **fields}
            self.images[key] = name
            # the catalog keeps its cell-centred logical pivot; page routing stamps shared art at this exact offset
            image_key = (slot, right - left, bottom - top, cropped)
            normalized = {'x': (right - left) / 2, 'y': (bottom - top) / 2}
            source_offset = {'x': (left + right) / 2 - 16, 'y': (top + bottom) / 2 - 16}
            if image_key not in self.page_images:
                self.page_images.add(image_key)
                physical = {**record, 'pivot': normalized, 'subsystem': section, 'act': act}
                self.physical[image_key] = physical
                self.pages[slot, 0].append(physical)
                self.physical_counts[section, act] += 1
            physical = self.physical[image_key]
            record['physicalArt'] = {'name': physical['name'], 'pivot': normalized, 'sourceLocalOffset': source_offset}
        return self.images[key]

    # a background piece is one physical image per render slot, size & exact rgba; tables address it through an alias
    # (name plus the image centre's offset from the piece's top-left), so pieces of one image share a record
    def emit_piece(self, act, slot, width, height, pixels, palette, opaque):
        box = (0, 0, width, height) if opaque else lib.crop_box(pixels, width, height)
        if not box:
            return None
        left, top, right, bottom = box
        rgba = WATER.rgba_row(lib.crop(pixels, width, box), palette, transparent=not opaque)
        key = (slot, right - left, bottom - top, rgba)
        if key not in self.physical:
            name = f'a{act}-background-piece-{self.counts["background", act]:05d}'
            self.counts['background', act] += 1
            pivot = {'x': (right - left) / 2, 'y': (bottom - top) / 2}
            fields = {'role': 'piece', 'renderSlot': slot, 'subsystem': 'background', 'act': act}
            if self.write_media:
                record = WATER.emit_rgba('background', name, right - left, bottom - top, rgba, pivot, **fields)
                record['act'] = act
            else:
                record = {'name': name, 'width': right - left, 'height': bottom - top, 'pivot': pivot,
                          'rgbaSha256': lib.sha(rgba), **fields}
            self.physical[key] = record
            self.pages[slot, 0].append(record)
            self.physical_counts['background', act] += 1
        return self.physical[key]['name'], (left + right) / 2, (top + bottom) / 2


def new_table(fields=None):
    return {'fields': fields or {}, 'cellSize': CELL, 'cellsPerChunk': 16,
            'cellOrder': 'row-major from the chunk top-left: cell = cy * 4 + cx', 'variants': ['dry', 'wet'], 'chunks': {}}


def put_cell(table, chunk, priority, variant, n, name):
    if name:
        table['chunks'].setdefault(str(chunk), {}).setdefault(priority, {}).setdefault(variant, [None] * 16)[n] = name


# wide-view adaptation: the 320 px screen never shows act 1's fg left of the main jungle ($1300) or the opening's beach
# strip (rows 7 & 8) past its lines, so the wide margins continue the map's own art (jungle period, strip edge lines)
# detail: zones/angel-island/docs/NOTES.md#JUNGLE_COLUMN
JUNGLE_COLUMN, JUNGLE_PERIOD = 0x1300 // 128, 4
STRIP_ROWS, STRIP_CONTINUE = (7, 8), 16


# a state's foreground rows & its continued chunks (id -> (source chunk, first line))
@functools.lru_cache
def foreground_grid(act, rule):
    rows = [list(row) for row in layout(act)['foreground']['rows']]
    continued = {}
    if rule == 'jungle':
        for row in rows:
            row[:JUNGLE_COLUMN] = [row[JUNGLE_COLUMN + (column - JUNGLE_COLUMN) % JUNGLE_PERIOD] for column in range(JUNGLE_COLUMN)]
    elif rule == 'strip':
        ids = {}
        top, bottom = STRIP_ROWS
        for column in range(JUNGLE_COLUMN):
            for edge, first, span in [(top, 0, range(top)), (bottom, 128 - STRIP_CONTINUE, range(bottom + 1, len(rows)))]:
                chunk = rows[edge][column]
                if not chunk:
                    continue
                assert all(not rows[row][column] for row in span), (column, edge)
                key = (chunk, first)
                if key not in ids:
                    ids[key] = 256 + len(ids)
                    continued[ids[key]] = key
                for row in span:
                    rows[row][column] = ids[key]
    return rows, continued


def state_grid(act, state, plane):
    if plane != 'foreground' or 'wideForeground' not in state:
        return layout(act)[plane]['rows'], {}
    return foreground_grid(act, state['wideForeground'])


# chunk images w/ a state's continued chunks appended: line y of one shows its source's line first + y % 16, in the
# 8 px tile columns whose 16 source lines are all opaque; a column w/ any transparent pixel (beach openings, frond
# edges) stays empty, so plane B's sky & sand show there rather than ladders of repeated fronds
def continued_chunks(chunks, continued):
    if not continued:
        return chunks
    result = list(chunks)
    for chunk_id, (source, first) in sorted(continued.items()):
        assert chunk_id == len(result)
        low, high = chunks[source]
        band = range(first, first + STRIP_CONTINUE)
        keep = [all(low[line * 128 + x] or high[line * 128 + x] for line in band for x in range(column & ~7, (column & ~7) + 8))
                for column in range(128)]
        result.append([b''.join(bytes(image[(first + y % STRIP_CONTINUE) * 128 + x] if keep[x] else 0 for x in range(128))
                                for y in range(128)) for image in (low, high)])
    return result


def plane_chunks(act, state, plane):
    if 'chunks' in state:
        return set(state['chunks'])
    rows = state_grid(act, state, plane)[0]
    left, right = state['x']
    return {chunk for row in rows for column, chunk in enumerate(row) if column * 128 < right and (column + 1) * 128 > max(0, left)}


# each source-colour component has at most one tile bank and one palette bank, avoiding unrelated clock products
def components(prepared, chunk, priority, n):
    cached = prepared.setdefault('_components', {})
    key = (chunk, priority, n)
    if key in cached:
        return cached[key]
    base = lib.cell_of(prepared['base'][chunk][priority], n)
    masks, frames = {}, {}
    for bank in prepared['banks']:
        images = [lib.cell_of(prepared['variations'][bank['bank']][offset][chunk][priority], n) for offset in bank['uniqueOffsets']]
        mask = bytes(int(any(image[i] != base[i] for image in images)) for i in range(1024))
        if any(mask):
            masks[bank['bank']], frames[bank['bank']] = mask, list(zip(bank['uniqueOffsets'], images))
    assert all(sum(mask[i] for mask in masks.values()) <= 1 for i in range(1024)), (chunk, priority, n, 'tile bank pixel overlap')
    static = bytes(0 if any(mask[i] for mask in masks.values()) else value for i, value in enumerate(base))
    layers = [('static', [(None, static)])]
    layers += [(bank, [(offset, bytes(value if masks[bank][i] else 0 for i, value in enumerate(image))) for offset, image in images]) for bank, images in frames.items()]
    palette_owner = {}
    for bank in prepared['paletteBanks']:
        for index in bank['indices']:
            assert index not in palette_owner, (index, 'two palette banks write one colour')
            palette_owner[index] = bank['bank']
    result = []
    for tile_bank, images in layers:
        owners = {palette_owner.get(value, '') for _, image in images for value in set(image) if value}
        for owner in sorted(owners):
            split = [(offset, bytes(value if value and palette_owner.get(value, '') == owner else 0 for value in image)) for offset, image in images]
            if any(any(image) for _, image in split):
                result.append((tile_bank, owner, split))
    # every source image is exactly reconstructed from disjoint component pixels
    for tile_bank, images in layers:
        relevant = [split for bank, _, split in result if bank == tile_bank]
        for index, (_, image) in enumerate(images):
            assert bytes(sum(parts[index][1][i] for parts in relevant) for i in range(1024)) == image
    cached[key] = (base, result, len(masks))
    return cached[key]


# the native camera x range each wet art state shows, & the camera's clamps as (left, right, top, bottom), per act
WATER_RANGES = lib.read_original('zones/angel-island/intake/intake_world.py', 'WATER_RANGES', dict)
WATER_BOUNDS = lib.read_original('zones/angel-island/intake/intake_world.py', 'WATER_BOUNDS', dict)


def water_camera_segments(act, state, water):
    if act == 1:
        ranges = WATER_RANGES[1]
        bounds = WATER_BOUNDS[1]
    else:
        if state['name'] in ['first-tree', 'fire-rise', 'battleship']:
            return []
        ranges = WATER_RANGES[2]
        bounds = WATER_BOUNDS[2]
    first, last = ranges[state['name']]
    result = []
    for left, right, top, bottom in bounds:
        left, right = max(first - 96, left - 96), min(last + 96, right + 96)
        if act == 2:
            if water == 0x528:
                right = min(right, 0x2850 + 96)
            else:
                left = max(left, 0xF50 - 96)
                if water == 0x618:
                    left = max(left, 0x2440 - 96)
        # the expanded view keeps the native centre, extending 68 px upward and downward
        low_y = max(top, water - 292)
        high_y = min(bottom, water + 68 + len(WATER.transition_offsets(act)) - 1)
        if left <= right and low_y <= high_y:
            result.append((left, right, low_y, high_y))
    return result


def boundary_offsets(act, state, mode='all', plane='foreground'):
    rows = state_grid(act, state, plane)[0]
    heights = [0x504] if act == 1 else ([0x528, 0x618] if mode == 'endpoints' else range(0x528, 0x619))
    result = collections.defaultdict(set)
    band = len(WATER.transition_offsets(act))
    for water in heights:
        segments = water_camera_segments(act, state, water)
        for row in range(water // CELL, (water + band - 1) // CELL + 1):
            for column, chunk in enumerate(rows[row // 4]):
                for x in range(4):
                    cell_left = column * 128 + x * CELL
                    # native camera x is the original left edge; the 640 px view extends 160 px to its left
                    if any(left <= cell_left + CELL + 160 + 96 and right >= cell_left - 480 - 96
                           for left, right, _, _ in segments):
                        result[chunk, row % 4 * 4 + x].add(water - row * CELL)
    return result


def source_tile(cell, x, y):
    return b''.join(cell[row * CELL + x:row * CELL + x + 8] for row in range(y, y + 8))


# a vram tile belongs to one aniplc bank, so its fixed-water patch can merge all dry palette components
def wet_tile_frames(prepared, chunk, priority, cell):
    base = lib.cell_of(prepared['base'][chunk][priority], cell)
    result = []
    for y in range(0, CELL, 8):
        for x in range(0, CELL, 8):
            original = source_tile(base, x, y)
            changing = []
            for bank, images in prepared['variations'].items():
                frames = [(offset, source_tile(lib.cell_of(chunks[chunk][priority], cell), x, y)) for offset, chunks in images.items()]
                if any(pixels != original for _, pixels in frames):
                    changing.append((bank, frames))
            assert len(changing) <= 1, (chunk, priority, cell, x, y, 'two tile banks own one source8 tile')
            bank, frames = changing[0] if changing else ('static', [(None, original)])
            result.append((x, y, bank, frames))
    return result


class _PlaneCell(NamedTuple):
    chunk: int
    priority: int
    # 'low' or 'high', the priority's name in the tables
    label: str
    # the cell's index in its chunk
    n: int


# an 8 px water mask pasted into a blank 32 px cell patch at (patch_x, patch_y)
def paste_water_patch(mask, patch_x, patch_y):
    patch = bytearray(1024)
    for row in range(8):
        start = (row + patch_y) * CELL + patch_x
        patch[start:start + 8] = mask[row * 8:(row + 1) * 8]
    return bytes(patch)


class _PlaneEmitter:
    """Emits one art state's plane cells into deduplicated cell tables, counting component checks & multi-bank cells."""

    SECTION = 'terrain'

    def __init__(self, writer, act, state, prepared, plane, boundary):
        self.writer, self.act, self.state, self.prepared = writer, act, state, prepared
        self.plane, self.boundary = plane, boundary
        self.tables, self.patch_cells, self.checks = {}, [], 0
        self.base_table = self.table({'artSet': state['name'], 'layer': 'base'})
        noop_indices = water_noop_indices(state, prepared['paletteBanks'])
        self.mask_indices = bytes(0 if index in noop_indices else index for index in range(256))

    def table(self, fields):
        key = json.dumps(fields, sort_keys=True)
        if key not in self.tables:
            self.tables[key] = new_table(fields)
        return self.tables[key]

    def emit_chunks(self, chunks):
        for chunk in sorted(chunks):
            for priority, label in enumerate(['low', 'high']):
                for n in range(16):
                    self.emit_cell(_PlaneCell(chunk, priority, label, n))

    def emit_cell(self, cell):
        base, layers, tile_count = components(self.prepared, cell.chunk, cell.priority, cell.n)
        layers = list(layers)
        if not any(base) and not layers:
            return
        if tile_count > 1:
            self.patch_cells.append({'chunk': cell.chunk, 'priority': cell.label, 'cell': cell.n, 'tileBanks': tile_count})
        for tile_bank, palette_bank, frames in layers:
            self.emit_layer(cell, tile_bank, palette_bank, frames)
        self.emit_boundary(cell, layers)

    # one tile bank's component at each tile offset & palette frame, dry and wet
    def emit_layer(self, cell, tile_bank, palette_bank, frames):
        state, act = self.state, self.act
        bank = next((bank for bank in self.prepared['paletteBanks'] if bank['bank'] == palette_bank), None)
        palette_frames = bank['frames'] if bank else [None]
        for offset, pixels in frames:
            for phase, words in enumerate(palette_frames):
                dry = palette_words(state['palette'], bank['indices'], words) if bank else state['palette']
                wet = WATER.transition_palettes(act, dry, state['wet'])[-1]
                fields = {'artSet': state['name'], 'layer': tile_bank + (':' + palette_bank if palette_bank else '')}
                if offset is not None:
                    fields['tileOffset'] = offset
                if bank:
                    fields['paletteFrame'] = phase
                target = self.base_table if tile_bank == 'static' and not bank else self.table(fields)
                self.emit_variants(cell, target, fields, pixels, dry, wet)
                self.checks += 1

    # the dry & wet images of one component; a wet palette that differs from the fixed one also gets a fully-submerged set
    def emit_variants(self, cell, target, fields, pixels, dry, wet):
        state = self.state
        dry_only = state.get('dryOnly')
        variants = [('dry', False, dry)] if dry_only else [('dry', False, dry), ('wet', True, wet)]
        for variant, wet_flag, palette in variants:
            name = self.emit_image(cell, pixels, palette, wet_flag)
            put_cell(target, cell.chunk, cell.label, variant, cell.n, name)
        if not dry_only and wet != state['wet']:
            submerged = self.table({**fields, 'paletteMode': 'fully-submerged'})
            name = self.emit_image(cell, pixels, state['wet'], True)
            put_cell(submerged, cell.chunk, cell.label, 'wet', cell.n, name)

    def emit_image(self, cell, pixels, palette, wet_flag, boundary=False):
        metadata = {'sourceArtSet': self.state['name']}
        if boundary:
            metadata['boundary'] = True
        metadata['renderSlot'] = self.plane + '-' + cell.label
        return self.writer.emit(self.SECTION, self.act, pixels, WATER.rgba_row(pixels, palette), wet_flag, **metadata)

    # the water-boundary patches at each source water height this cell can straddle, & the heaviest mixed draw they make
    def emit_boundary(self, cell, layers):
        cuts = self.boundary.get((cell.chunk, cell.n), [])
        tile_frames = wet_tile_frames(self.prepared, cell.chunk, cell.priority, cell.n) if cuts else []
        for local_y in sorted(cuts):
            patches = 0
            for tile_frame in tile_frames:
                patches += self.emit_water_patches(cell, local_y, tile_frame)
            stamps = len(layers) + patches
            if stamps > self.writer.max_mixed_draw.get('stamps', 0):
                self.writer.max_mixed_draw = {'stamps': stamps, 'dryBaseComponents': len(layers), 'waterPatches': patches,
                                              'act': self.act, 'state': self.state['name'], 'plane': self.plane, 'chunk': cell.chunk,
                                              'priority': cell.label, 'cell': cell.n, 'waterOffset': local_y,
                                              'reach': 'independent source bank envelope for one mixed cell; not a measured frame cost'}

    # one 8 px source tile's wet overlay at a water height, per tile offset; true when any frame has a visible patch
    def emit_water_patches(self, cell, local_y, tile_frame):
        patch_x, patch_y, bank, frames = tile_frame
        present = False
        for offset, tile in frames:
            mask = WATER.wet_overlay_mask(tile, 8, 8, self.act, local_y - patch_y).translate(self.mask_indices)
            if not any(mask):
                continue
            present = True
            patch = paste_water_patch(mask, patch_x, patch_y)
            name = self.emit_image(cell, patch, self.state['wet'], False, boundary=True)
            fields = {'artSet': self.state['name'], 'layer': 'water8:' + bank, 'waterOffset': local_y,
                      'sourcePatch': [patch_x, patch_y, 8, 8],
                      'composition': 'mixed32 branch owns dry base plus source8 wet patches; ordinary branch skipped'}
            if offset is not None:
                fields['tileOffset'] = offset
            put_cell(self.table(fields), cell.chunk, cell.label, 'dry', cell.n, name)
        return present

    # tables with cells, the normal state's base table moved into the group's cellTable
    def finish(self, group):
        kept = [entry for entry in self.tables.values() if entry['chunks']]
        for entry in kept:
            # a transition set contains only its mixed dry-labelled records; its palette is already baked per scanline
            if 'waterOffset' in entry['fields']:
                entry['variants'] = ['dry']
        if self.state['name'] == 'normal':
            group['cellTable'] = {key: value for key, value in self.base_table.items() if key != 'fields'}
            kept = [entry for entry in kept if entry is not self.base_table]
        group.setdefault('cellSets', []).extend(kept)
        return kept


def prepare_plane(writer, act, state, prepared, plane, include_boundary=True, boundary_mode='all'):
    group = lib.CATALOG if act == 1 else lib.CATALOG['act2']
    boundary = boundary_offsets(act, state, boundary_mode, plane) if include_boundary else {}
    emitter = _PlaneEmitter(writer, act, state, prepared, plane, boundary)
    emitter.emit_chunks(plane_chunks(act, state, plane))
    kept = emitter.finish(group)
    return {'state': state['name'], 'plane': plane, 'tables': len(kept), 'componentChecks': emitter.checks,
            'multiTileBankCells': emitter.patch_cells,
            'boundaryReach': 'source art-state camera clamps, 96 px horizontal transition reach and all integer source water heights; conservative superset'}


# background deformation pieces: one-line rows where the haze, ripple or water palette give a row its own x or colours,
# 128 px band pieces elsewhere and 16 px fire columns; the view's 68 extra lines above & below follow the source's
# per-row rules
VIEW_ABOVE = 68
SHAKE_REACH = 8
# the deformation modes each art state can show & the planner's mode index (0 normal, 1 intro, 2 fire) for each
STATE_MODES = lib.read_original('zones/angel-island/intake/intake_world.py', 'STATE_MODES', dict)
MODE_INDEX = lib.read_original('zones/angel-island/intake/intake_world.py', 'MODE_INDEX', dict)
# the planner's per-table formula: 1 AIZ1_Deform, 2 AIZ1_IntroDeform, 3 AIZ2_Deform, 4 AIZTrans_WavyFlame
MODE_KIND = lib.read_original('zones/angel-island/intake/intake_world.py', 'MODE_KIND', dict)
# AIZ1_FireRise's rows are drawn at x $1000 in act 1 & $200 in act 2 (Draw_TileRow), 512 px wide
FIRE_COLUMNS = {1: range(32, 36), 2: range(4, 8)}


# ApplyDeformation's band walk as (top, entry, one line) per band: a $8000 band gives each line its own entry, $7FFF
# is the last band
def band_segments(label):
    segments, top, entry = [], 0, 0
    for value in source_table(label, SCREEN_SOURCE):
        if value == 0x7FFF:
            segments.append((top, entry, False))
            return segments
        height = value & 0x7FFF
        if value & 0x8000:
            segments.extend((top + n, entry + n, True) for n in range(height))
            entry += height
        else:
            segments.append((top, entry, False))
            entry += 1
        top += height
    raise AssertionError(label)


# AIZ2_BGDeformMake's rate group for each AIZ2_BGDeformArray entry
@functools.lru_cache
def a2_groups():
    make, groups, index, group = source_table('AIZ2_BGDeformMake', SCREEN_SOURCE), {}, 0, 0
    while make[index] < 0x80:
        for offset in make[index + 1:index + 2 + make[index]]:
            groups[offset // 2] = group
        index += 2 + make[index]
        group += 1
    return groups


# AIZ1_Deform's rate for each table word past the runs band_rate has a formula for
A1_BAND_RATES = lib.read_original('zones/angel-island/intake/intake_world.py', 'A1_BAND_RATES', dict)


# a band entry's x as floor(source * rate + cloud * drift + offset) (AIZ1_Deform in camera x - $1300 & the cloud
# accumulator, AIZ1_IntroDeform in its halved x source, AIZ2_Deform in Events_fg_1); these closed forms were
# checked against a model of the 68k routines
def band_rate(mode, entry):
    if mode == 'a1-normal':
        word = 4 + entry
        if word <= 9:
            return (1 + 2 * (9 - word)) / 64, 10 - word, 0
        if word <= 23:
            return (8 + word - 10) / 256 if word > 10 else 1 / 32, 0, 0
        return A1_BAND_RATES[word], 0, 0
    if mode == 'a1-intro':
        rate = (32 + entry) / 32 if entry else 1
        return rate, 0, 0x580 * (1 - rate)
    return 1 / 2 + 3 * a2_groups()[entry] / 64, 0, 0


# the bg y shifts the bombership's events set, no shift first
SHIP_SHIFTS = lib.read_original('zones/angel-island/intake/intake_world.py', 'SHIP_SHIFTS', list)


# the bg rows under the water line for every reachable camera & integer water height, with the shake & ship shift reach
def water_lines(act, state):
    lines = set()
    for water in [0x504] if act == 1 else range(0x528, 0x619):
        shifts = SHIP_SHIFTS if act == 2 and state['name'] == 'bombership' else [0]
        for _, _, low_y, high_y in water_camera_segments(act, state, water):
            for shift in shifts:
                lines.update(range(water - (high_y + 1) // 2 + shift - SHAKE_REACH, water - (low_y + 1) // 2 + shift + SHAKE_REACH + 1))
    return lines


# rows a view entirely under water can show (act 2 only; act 1's lowest camera keeps the view top above 1284)
def submerged_rows(act, state):
    if act == 1 or not water_lines(act, state):
        return set()
    rows = set()
    for water in range(0x528, 0x619):
        for camera_y in range(water + VIEW_ABOVE + 1, 0x631):
            top = camera_y // 2 - VIEW_ABOVE
            rows.update(range(top - SHAKE_REACH, top + 360 + SHAKE_REACH))
    return rows


# a row's water palette phases: 0 dry, k after k source transition writes (count = final) and count + 1 fully submerged
def row_phase_function(act, state):
    count, lines, submerged = len(WATER.transition_offsets(act)), water_lines(act, state), submerged_rows(act, state)
    low, high = (min(lines), max(lines)) if lines else (None, None)

    def phases(row):
        if low is None or row < low:
            result = {0}
        elif row >= high + count:
            result = {count}
        else:
            result = {max(0, min(count, row - line + 1)) for line in lines}
        return result | ({count + 1} if row in submerged else set())
    return phases, (min(lines) if lines else None)


class BackgroundPlanes:
    """Assemble one art state's indexed background rows from the per-cell source components."""

    def __init__(self, act, state, prepared):
        self.act, self.state, self.prepared = act, state, prepared
        self.grid = layout(act)['background']
        self.chunks = {}
        self.palettes = {'': [state['palette']]}
        for bank in prepared['paletteBanks']:
            self.palettes[bank['bank']] = [palette_words(state['palette'], bank['indices'], words) for words in bank['frames']]

    # per chunk & priority: (tile bank, palette bank) -> tile offset -> 128x128 indices; low priority keeps an opaque base
    def chunk_layers(self, chunk, priority):
        key = (chunk, priority)
        if key not in self.chunks:
            layers = {}
            for n in range(16):
                for tile_bank, owner, frames in components(self.prepared, chunk, priority, n)[1]:
                    entry = layers.setdefault((tile_bank, owner), {})
                    for offset, pixels in frames:
                        image = entry.setdefault(offset, bytearray(16384))
                        for row in range(CELL):
                            start = (n // 4 * CELL + row) * 128 + n % 4 * CELL
                            image[start:start + CELL] = pixels[row * CELL:(row + 1) * CELL]
            if priority == 0:
                layers.setdefault(('static', ''), {None: bytearray(16384)})
            self.chunks[key] = {layer: {offset: bytes(image) for offset, image in frames.items()} for layer, frames in layers.items()}
        return self.chunks[key]

    # one 128-row layout row across chunk columns: layer -> offset -> width * 128 indices
    def strip(self, layout_row, columns, priority):
        width, rows = len(columns) * 128, self.grid['rows']
        per_chunk = [self.chunk_layers(rows[layout_row][column] if layout_row < len(rows) else 0, priority) for column in columns]
        result = {}
        for layer in sorted({layer for layers in per_chunk for layer in layers}):
            frames = {}
            for offset in sorted({offset for layers in per_chunk for offset in layers.get(layer, {})}, key=lambda value: -1 if value is None else value):
                image = bytearray(width * 128)
                for index, layers in enumerate(per_chunk):
                    source = layers.get(layer, {}).get(offset)
                    if source is not None:
                        for y in range(128):
                            image[y * width + index * 128:y * width + index * 128 + 128] = source[y * 128:(y + 1) * 128]
                frames[offset] = bytes(image)
            result[layer] = frames
        return width, result


# wide-view adaptation: AIZ1_IntroDeform draws plane B at the camera's y, so the view's extra 68 lines reach past the
# intro bg's two layout rows; the intro mode repeats its own edge bands there (the top row's first lines above, the
# bottom row's last below), so no art is invented & the native screen's lines are unchanged
INTRO_CAMERA_Y = lib.read_original('zones/angel-island/intake/intake_world.py', 'INTRO_CAMERA_Y', int)
INTRO_ROWS = (INTRO_CAMERA_Y // 128, (INTRO_CAMERA_Y + 223) // 128)
INTRO_CONTINUE = lib.read_original('zones/angel-island/intake/intake_world.py', 'INTRO_CONTINUE', int)


# a plane y in the intro mode -> the plane y it draws: the intro rows' own lines, continued past them
def intro_continued_y(y):
    top, bottom = INTRO_ROWS[0] * 128, (INTRO_ROWS[1] + 1) * 128
    if y < top:
        return top + (y - top) % INTRO_CONTINUE
    return bottom - INTRO_CONTINUE + (y - bottom) % INTRO_CONTINUE if y >= bottom else y


class IntroContinuedPlanes(BackgroundPlanes):
    """The intro mode's planes: rows outside the intro background's layout rows repeat its edge lines."""

    def strip(self, layout_row, columns, priority):
        if INTRO_ROWS[0] <= layout_row <= INTRO_ROWS[1]:
            return super().strip(layout_row, columns, priority)
        source_row = INTRO_ROWS[0] if layout_row < INTRO_ROWS[0] else INTRO_ROWS[1]
        width, layers = super().strip(source_row, columns, priority)
        lines = [intro_continued_y(layout_row * 128 + y) - source_row * 128 for y in range(128)]
        return width, {layer: {offset: b''.join(frame[line * width:(line + 1) * width] for line in lines) for offset, frame in frames.items()}
                       for layer, frames in layers.items()}


# the intro background's palette state: intro-main-palette loads Pal_AIZ over the
# intro art, which turns the intro background's lines 2-4 to noise; S3K never shows plane B there (the capture's ambush
# is plane A only), so the wide view's plane B draws as intro-after-1000 last shows it
INTRO_BACKGROUND_AS = lib.read_original('zones/angel-island/intake/intake_world.py', 'INTRO_BACKGROUND_AS', dict)
class IntroJungle(TypedDict):
    # the intro's halved x source from which the repeat applies
    source: int
    # [top, bottom) px: the intro bg's two layout rows, which keep their own art
    rows: tuple[int, int]
    # the beach & ocean 128 px layout columns redrawn, from 0
    columns: int
    # the jungle's layout column they draw
    column: int


# wide-view adaptation (world.py INTRO_JUNGLE draws it): from this halved x source on, rows outside the intro bg's
# layout rows draw its beach & ocean columns as its jungle's repeat, so the canopy's gaps above & below the jungle show
# trunks, not the beach's sky & sand
INTRO_JUNGLE: IntroJungle = lib.read_original('zones/angel-island/intake/intake_world.py', 'INTRO_JUNGLE', dict)


# the rows, columns & cut rules of one deformation mode in one art state
def background_mode(act, state, mode, phase_of, low_water):
    rows_total = len(layout(act)['background']['rows']) * 128
    width_total = layout(act)['background']['widthChunks']
    if mode == 'a1-normal':
        # Camera_Y_pos_copy / 2 over camera y 0..$4C0; AIZ1_BGDrawArray draws rows above $220 once at x 0 (the 512 px
        # plane repeats) and tracks the real layout below
        bottom = 0x4C0 // 2 + 224 + VIEW_ABOVE + SHAKE_REACH + 1
        per_line = {top for top, _, line in band_segments('AIZ1_DeformArray') if line} | set(range(low_water or rows_total, rows_total))
        return {'domains': [((0, 0x220), range(4), True), ((0x220, bottom), range(width_total), False)],
                'segments': band_segments('AIZ1_DeformArray'), 'perLine': per_line, 'water': True}
    if mode == 'a1-intro':
        # camera y itself over 0..$390, the intro draw array tracking the real layout x
        return {'domains': [((0, 0x390 + 224 + VIEW_ABOVE + SHAKE_REACH + 1), range(width_total), False)],
                'segments': band_segments('AIZ1_IntroDeformArray'), 'perLine': set(), 'water': False}
    if mode == 'a2-normal':
        # the haze & ripple give every row its own x; AIZ2's plane is drawn once at x 0 and repeats every 512 px
        return {'domains': [((0, rows_total), range(4), True)], 'segments': band_segments('AIZ2_BGDeformArray'),
                'perLine': set(range(rows_total)), 'water': True}
    # AIZTrans_WavyFlame: flat x, 16 px column v-scroll over the fire rows Draw_TileRow writes
    return {'domains': [((0, 768 if act == 1 else rows_total), FIRE_COLUMNS[act], True)], 'segments': [(0, 0, False)],
            'perLine': set(), 'water': False, 'fire': True}


# the row groups of one 128-row layout block: (y0, y1, entry, phases, kind) with kind line, band or fire
def block_groups(spec, y_base, low, high, phase_of):
    entry_at = lambda y: next(entry for top, entry, _ in reversed(spec['segments']) if top <= y)
    if spec.get('fire'):
        yield y_base + low, y_base + high, 0, [0], 'fire'
        return
    pending = []
    for y in range(y_base + low, y_base + high):
        phases = phase_of(y) if spec['water'] else {0}
        pending.append((y, 'line' if y in spec['perLine'] or phases != {0} else 'band', sorted(phases), entry_at(y)))
    index = 0
    while index < len(pending):
        y, kind, phases, entry = pending[index]
        end = index + 1
        if kind == 'band':
            while end < len(pending) and pending[end][1:] == (kind, phases, entry):
                end += 1
        yield y, pending[end - 1][0] + 1, entry, phases, kind
        index = end


# one piece's indexed pixels per layer & tile offset, a tiled piece repeating its plane x0..x1 period to tile px
def piece_layers(layers, strip_width, y0, y1, x0, x1, tile):
    width, result = x1 - x0, {}
    for layer, frames in sorted(layers.items()):
        result[layer] = {}
        for offset, frame in frames.items():
            rows = [frame[y * strip_width + x0:y * strip_width + x1] for y in range(y0, y1)]
            result[layer][offset] = b''.join((row * (tile // width + 1))[:tile] if tile else row for row in rows)
    return result


# a piece's plane span & tiling: (x0, x1, tile) with the piece at plane x origin + piece * step
# * act 1's tracked rows show plane x below 0 as the vram's first 512 px (x mod 512); their one-line pieces start at
# -512 so piece 0 is that period twice and every view row still meets 2 pieces
def piece_span(kind, wrap, width, step, piece):
    if kind == 'line' and wrap:
        return 0, 512, 1152
    if kind == 'line':
        return (0, 512, 1024) if not piece else (piece * step - 512, min(width, piece * step + 512), 0)
    return piece * step, min(width, (piece + 1) * step), 0


class _BackgroundBlock(NamedTuple):
    # whether the domain's rows repeat the 512 px plane
    wrap: bool
    # the strip's width in px
    width: int
    # the layout row's top y
    y_base: int
    # the strip's layers at low & high priority
    strips_low: dict
    strips_high: dict


class _BackgroundGroup(NamedTuple):
    # the row span [y0, y1) in the layout row's plane
    y0: int
    y1: int
    # the delta-table entry of the span's first row
    entry: int
    # the water phases the span's rows reach
    phases: list
    # line, band or fire
    kind: str


# a group's piece step & plane origin, & how many pieces cover its strip
def group_geometry(kind, wrap, width):
    # a one-line row of the 512 px plane covers the view in one 1,152 px stamp; act 1's tracked rows use
    # 1,024 px pieces, bands 128 px pieces and the fire 16 px columns
    step = 16 if kind == 'fire' else 512 if kind == 'line' and wrap else 1024 if kind == 'line' else 128
    origin = -512 if kind == 'line' and not wrap else 0
    pieces = 1 if kind == 'line' and wrap else -(-(width - origin) // step)
    return step, origin, pieces


# rows no group reaches draw nothing, so the groups cover the layout's rows in order
def fill_group_gaps(groups, head_count, rows_total):
    covered, filled = 0, []
    for group in sorted(groups):
        if group[0] > covered:
            filled.append([covered, group[0], 0, 0, 0, 128, 0, 0, 1, head_count, 0])
        filled.append(group)
        covered = group[1]
    if covered < rows_total:
        filled.append([covered, rows_total, 0, 0, 0, 128, 0, 0, 1, head_count, 0])
    return filled


class _ModeTable:
    """The planes, groups & heads one deformation mode accumulates before it becomes a background table."""

    def __init__(self, mode, spec, planes):
        self.mode, self.spec, self.planes = mode, spec, planes
        self.groups, self.heads = [], []


class _BackgroundEmitter:
    """Emits one art state's background pieces into the store's alias, chain & table lists."""

    def __init__(self, writer, act, state, prepared, store):
        self.writer, self.act, self.state, self.prepared, self.store = writer, act, state, prepared, store
        self.planes = BackgroundPlanes(act, state, prepared)
        self.phase_of, self.low_water = row_phase_function(act, state)
        self.count = len(WATER.transition_offsets(act))
        self.banks = {bank['bank']: bank for bank in prepared['banks']}
        self.palette_clock = {bank['bank']: index + 1 for index, bank in enumerate(prepared['paletteBanks'])}

    def run(self):
        for mode in STATE_MODES[self.act][self.state['name']]:
            self.emit_mode(mode)

    def emit_mode(self, mode):
        spec = background_mode(self.act, self.state, mode, self.phase_of, self.low_water)
        rows_total = len(layout(self.act)['background']['rows']) * 128
        table = _ModeTable(mode, spec, self.mode_planes(mode))
        for domain in spec['domains']:
            self.emit_domain(table, domain)
        filled = fill_group_gaps(table.groups, len(table.heads), rows_total)
        self.store['tables'].append({'state': self.state['name'], 'mode': mode, 'modeIndex': MODE_INDEX[mode], 'kind': MODE_KIND[mode],
                                     'rows': rows_total, 'transitionRows': self.count, 'groups': filled, 'heads': table.heads})

    def mode_planes(self, mode):
        if mode != 'a1-intro':
            return self.planes
        # the shared palette banks keep the components' clocks; only the dry colours come from the named state
        palette_state = next(spec for spec in state_specs(self.act) if spec['name'] == INTRO_BACKGROUND_AS.get(self.state['name'], self.state['name']))
        assert palette_banks(self.act, palette_state['mode']) == self.prepared['paletteBanks'], self.state['name']
        return IntroContinuedPlanes(self.act, palette_state, self.prepared)

    # a domain's layout rows, each cut into the groups block_groups yields
    def emit_domain(self, table, domain):
        (row_low, row_high), columns, wrap = domain
        for layout_row in range(row_low // 128, (row_high + 127) // 128):
            y_base = layout_row * 128
            low, high = max(row_low, y_base) - y_base, min(row_high, y_base + 128) - y_base
            width, strips_low = table.planes.strip(layout_row, list(columns), 0)
            strips_high = table.planes.strip(layout_row, list(columns), 1)[1]
            block = _BackgroundBlock(wrap, width, y_base, strips_low, strips_high)
            for group in block_groups(table.spec, y_base, low, high, self.phase_of):
                self.emit_group(table, block, _BackgroundGroup(*group))

    # one group's pieces at both priorities & every phase slot, then its row of the table's group list
    def emit_group(self, table, block, group):
        step, origin, pieces = group_geometry(group.kind, block.wrap, block.width)
        slots = len(group.phases) if len(group.phases) == 1 else self.count + 2
        base = len(table.heads)
        for priority, strips in [(0, block.strips_low), (1, block.strips_high)]:
            for piece in range(pieces):
                x0, x1, tile = piece_span(group.kind, block.wrap, block.width, step, piece)
                layers = piece_layers(strips, block.width, group.y0 - block.y_base, group.y1 - block.y_base, x0, x1, tile)
                made = {phase: self.chain(layers, tile or x1 - x0, group.y1 - group.y0, priority, phase, table.planes) for phase in group.phases}
                table.heads.extend(self.piece_heads(made, group.phases, slots))
        rate, drift, offset = band_rate(table.mode, group.entry) if group.kind != 'fire' else (0, 0, 0)
        table.groups.append([group.y0, group.y1, rate, drift, offset, step, pieces, int(block.wrap), slots, base, origin])

    # a piece's heads over the phase slots; an unreachable phase falls back to the nearest reachable one (fully
    # submerged to final)
    def piece_heads(self, made, phases, slots):
        if slots == 1:
            return [made[phases[0]]]
        heads = []
        for phase in range(self.count + 2):
            target = self.count if phase == self.count + 1 and phase not in made else phase
            heads.append(made.get(target) or made[min(made, key=lambda p: (abs(p - target), p))])
        return heads

    # one piece's component chain at one priority & phase: [fill, tile clock, palette clock, tile count, aliases]
    def chain(self, layers, width, height, priority, phase, planes):
        links = []
        wet = planes.state['wet']
        alias_ids = self.store['aliases']
        for (tile_bank, owner), frames in layers.items():
            opaque = priority == 0 and tile_bank == 'static' and not owner
            offsets = self.banks[tile_bank]['uniqueOffsets'] if tile_bank != 'static' else [None]
            aliases = []
            for dry in planes.palettes[owner]:
                transition = WATER.transition_palettes(self.act, dry, wet)
                palette = wet if phase == self.count + 1 else transition[phase]
                for offset in offsets:
                    pixels = frames.get(offset)
                    made = pixels and self.writer.emit_piece(self.act, 'background-' + ['low', 'high'][priority], width, height, pixels, palette, opaque)
                    aliases.append(alias_ids.setdefault(made, len(alias_ids) + 1) if made else 0)
            if any(aliases):
                links.append([int(opaque), int(tile_bank[5:]) + 1 if tile_bank != 'static' else 0, self.palette_clock.get(owner, 0), len(offsets), aliases])
        if not links:
            return 0
        return self.store['chains'].setdefault(json.dumps(links), len(self.store['chains']) + 1)


def prepare_background(writer, act, state, prepared, store):
    """Emit one art state's background pieces for each deformation mode it can show; store gathers the tables."""
    _BackgroundEmitter(writer, act, state, prepared, store).run()


def background_store():
    return {'aliases': {}, 'chains': {}, 'tables': []}


# the act's background tables, the chains they name & each chain alias as [physical name, centre x, centre y]
def finish_background(group, store):
    group['backgroundTables'] = store['tables']
    group['backgroundChains'] = [json.loads(key) for key in store['chains']]
    group['backgroundAliases'] = [list(entry) for entry in store['aliases']]
    group['backgroundContract'] = ('groups are [y0, y1, rate, drift, offset, step, pieces, wrap, phase slots, head '
                                   'base, origin]; piece c sits at plane x origin + c * step (a wrapping group repeats its '
                                   'pieces every 512 px, a real-layout group shows plane x below 0 as x mod 512); head = base '
                                   '+ (priority * pieces + piece) * slots + phase; chains are [fill, tile clock, palette '
                                   'clock, tile count, aliases by palette frame then tile offset]')


# the event from which each 128 px chunk row of the tree is final, as (event, chunk row), & the tree's top-left in act 1
TREE_REVEAL_ROWS = lib.read_original('zones/angel-island/intake/intake_world.py', 'TREE_REVEAL_ROWS', list)
TREE_REVEAL_AT = lib.read_original('zones/angel-island/intake/intake_world.py', 'TREE_REVEAL_AT', tuple)


# the source reveals pairs of 8 px tile rows before replacing each final 128 px layout row
def tree_reveal_masks():
    rows = source_table('AIZ_TreeRevealArray', SCREEN_SOURCE)
    assert len(rows) == 7 * 16 and set(rows) == {0, 1}
    mask = bytearray(256 * 512)
    for event in range(1, 58):
        for threshold, chunk_row in TREE_REVEAL_ROWS:
            if event >= threshold:
                start = chunk_row * 128 * 256
                mask[start:start + 128 * 256] = bytes([1]) * (128 * 256)
        if event < 0x39:
            step = (event - 1) // 2
            first_y = 0x470 - step * 16 - 0x280
            first_mask_row = int(event % 2 == 0)
            for row in range(min(step, 2) + 1):
                for half in range(2):
                    y = first_y + row * 16 + half * 8
                    pattern = rows[(first_mask_row + row * 2 + half) * 16:(first_mask_row + row * 2 + half + 1) * 16]
                    for column, reveal in enumerate(pattern):
                        if reveal:
                            for dy in range(8):
                                start = (y + dy) * 256 + column * 16
                                mask[start:start + 16] = bytes([1]) * 16
        yield event, bytes(mask)


def tree_reveal_chunks(chunks, mask):
    grid = layout(1)['foreground']['rows']
    result = list(chunks)
    for row in range(4):
        for column in range(2):
            old, new = chunks[grid[row + TREE_REVEAL_AT[1] // 128][column + TREE_REVEAL_AT[0] // 128]], chunks[grid[row][column]]
            region = b''.join(mask[(row * 128 + dy) * 256 + column * 128:(row * 128 + dy) * 256 + column * 128 + 128] for dy in range(128))
            result.append([bytes(source if choose else destination for destination, source, choose in zip(old[p], new[p], region)) for p in [0, 1]])
    return result


def prepare_tree_reveal(writer):
    state = next(state for state in state_specs(1) if state['name'] == 'normal-cave')
    prepared = prepared_state(1, state)
    audits = []
    for event, mask in tree_reveal_masks():
        changed = {**prepared, '_components': {}, 'base': tree_reveal_chunks(prepared['base'], mask),
                   'variations': {bank: {offset: tree_reveal_chunks(chunks, mask) for offset, chunks in images.items()} for bank, images in prepared['variations'].items()}}
        spec = {**state, 'name': f'tree-reveal-{event}', 'dryOnly': True, 'chunks': range(256, 264)}
        audits.append(prepare_plane(writer, 1, spec, changed, 'foreground', include_boundary=False))
    return {'source': 'sonic3k.asm:AIZ1_ScreenEvent / AIZ1SE_ChangeChunk1..4; Lockon S3/Screen Events.asm:AIZ_TreeReveal',
            'events': 57, 'chunks': [{'id': 256 + row * 2 + column, 'worldX': TREE_REVEAL_AT[0] + column * 128, 'worldY': TREE_REVEAL_AT[1] + row * 128} for row in range(4) for column in range(2)],
            'checks': sum(audit['componentChecks'] for audit in audits),
            'reach': 'all source event masks and independent tile/palette phases; dry only because the entire destination lies above1284'}


def page_audit(writer):
    targets = []
    for (section, act), records in sorted(writer.pages.items()):
        for page, start in enumerate(range(0, len(records), PAGE_ART)):
            entries = records[start:start + PAGE_ART]
            targets.append({'name': f'Angel Island {section} page {page + 1}', 'subsystem': 'world', 'renderSlot': section,
                            'costumes': len(entries), 'reservedCostumes': 2,
                            'textureBytes': sum(record['width'] * record['height'] * 4 for record in entries),
                            'recordNames': [record['name'] for record in entries]})
    return targets


# a non-writing, repeatable preflight separates ordinary native art from the deliberately broad boundary envelope
def measure_world(boundary_mode='all', all_states=True):
    original = lib.CATALOG
    lib.CATALOG = {'terrain': [], 'background': [], 'objects': [], 'sounds': [], 'animations': {},
                   'act2': {'terrain': [], 'background': [], 'objects': [], 'sounds': [], 'animations': {}}}
    writer, audits = CellWriter(write_media=False), []
    try:
        for act in [1, 2]:
            store = background_store()
            for state in state_specs(act) if all_states else state_specs(act)[:1]:
                prepared = prepared_state(act, state)
                before = {section: writer.counts[section, act] for section in ['terrain', 'background']}
                before_art = {section: writer.physical_counts[section, act] for section in ['terrain', 'background']}
                prepare_plane(writer, act, state, prepared, 'foreground', include_boundary=False)
                prepare_background(writer, act, state, prepared, store)
                ordinary = {section: writer.counts[section, act] - before[section] for section in ['terrain', 'background']}
                ordinary_art = {section: writer.physical_counts[section, act] - before_art[section] for section in ['terrain', 'background']}
                ordinary_total = writer.counts['terrain', act]
                audit = prepare_plane(writer, act, state, prepared, 'foreground', boundary_mode=boundary_mode)
                audits.append({'act': act, 'state': state['name'], 'ordinaryRecordsAdded': ordinary,
                               'ordinaryPhysicalCostumesAdded': ordinary_art,
                               'ordinaryPlusBoundaryTerrainRecords': writer.counts['terrain', act],
                               'additionalBoundaryRecords': writer.counts['terrain', act] - ordinary_total,
                               'multiTileBankCells': audit['multiTileBankCells']})
        tree_reveal = prepare_tree_reveal(writer) if all_states else None
        targets = page_audit(writer)
        return {'complete': all_states and boundary_mode == 'all', 'representationClosed': all_states and boundary_mode == 'all',
                'requiredBudgetFailure': False, 'mode': 'no-write conservative preflight', 'boundaryMode': boundary_mode,
                'allStates': all_states, 'targets': targets, 'treeReveal': tree_reveal,
                'states': audits, 'records': sum(writer.counts.values()),
                'uniqueArtCostumes': sum(target['costumes'] for target in targets),
                'textureBytes': sum(target['textureBytes'] for target in targets),
                'maxMixedCellDraw': writer.max_mixed_draw,
                'sourceChecks': {'indexedComponentReconstruction': True, 'paletteTransitions': True,
                                 'allArtSetsPrepared': all_states, 'movingBoundaryCounted': boundary_mode == 'all',
                                 'backgroundDeformationPieces': True, 'wetOverlayBaseComposition': True,
                                 'sourceLocalOffsetAliases': True, 'dynamicLayoutAndTreeRevealClosed': all_states,
                                 'source8TileBankOwnership': True},
                'mixedCellContract': 'each mixed32 branch owns dry-base components plus at most16 merged source8 wet patches and skips the ordinary branch completely',
                'pageContract': 'background, low foreground and high foreground own separate pages; acts share art only within that exact slot; every image owns one fixed page and normalized pivot, with sourceLocalOffset per logical alias; inactive act/art/water cases return before drawing',
                'reach': 'source camera envelopes and independent bank phases are conservative supersets; moving water requires camera at/after the post-boss F50 minimum, drained water at/after2440, initial water at/before2850; background pieces carry each reachable per-row water phase with the 8 px shake reach'}
    finally:
        lib.CATALOG = original


def prepare_world():
    writer, states = CellWriter(), []
    for act in [1, 2]:
        group = lib.CATALOG if act == 1 else lib.CATALOG['act2']
        group['worldStates'] = []
        group['worldLayouts'] = layout(act)
        store = background_store()
        for state in state_specs(act):
            prepared = prepared_state(act, state)
            metadata = {key: value for key, value in state.items() if key not in ['palette', 'wet']}
            # world.py draws a state's own foreground rows (foreground_grid) in place of the act's layout
            if 'wideForeground' in state:
                metadata['foregroundRows'] = state_grid(act, state, 'foreground')[0]
            metadata['tileBanks'] = prepared['banks']
            metadata['paletteBanks'] = prepared['paletteBanks']
            metadata['paletteSha256'] = lib.sha(state['palette'])
            metadata['waterPaletteSha256'] = lib.sha(state['wet'])
            metadata['waterMaskUnchangedIndices'] = water_noop_indices(state, prepared['paletteBanks'])
            group['worldStates'].append(metadata)
            states.append(prepare_plane(writer, act, state, prepared, 'foreground'))
            prepare_background(writer, act, state, prepared, store)
        finish_background(group, store)
        group['animations']['terrain'] = {'source': f'sonic3k.asm:AnimateTiles_AIZ{act} / AniPLC_AIZ{act} / AnPal_AIZ{act}',
                                          'layers': 'cellTable is the static base; cellSets/backgroundCellSets add disjoint source components selected by artSet, tileOffset and paletteFrame',
                                          'clocks': 'tile and palette banks retain independent source durations; no Cartesian common clock is substituted',
                                          'sourceRenderChecks': 'each source-indexed cell reconstructs exactly from disjoint static/tile/palette components'}
    tables = {label: list(source_table(label, SCREEN_SOURCE)) for label in ['AIZ1_IntroDrawArray', 'AIZ1_IntroDeformArray', 'AIZ1_BGDrawArray', 'AIZ1_DeformArray', 'AIZ_FlameVScroll', 'AIZ2_BGDeformArray', 'AIZ2_BGDeformMake']}
    lib.CATALOG['backgroundDeformation'] = {'source': SCREEN_SOURCE, 'tables': tables,
                                          'deltas': {label: list(source_table(label)[:period]) for label, period in [('AIZ2_ALZ_BGDeformDelta', 32), ('AIZ1_WaterBGDeformDelta', 64)]},
                                          'cameraY': 'AIZ1 intro: camera y; normal AIZ1: camera y / 2; AIZ2: (camera y - shake) / 2 + shake + Events_bg+$16; fire: its event camera',
                                          'rendering': 'pieces per art state and deformation mode (backgroundTables); the planner draws each visible row at its band x less the per-line delta'}
    lib.CATALOG['waterTransition'] = WATER.source_contract()
    lib.CATALOG['treeReveal'] = prepare_tree_reveal(writer)
    targets = page_audit(writer)
    lib.CATALOG['worldPages'] = targets
    lib.CATALOG['worldPageContract'] = 'each physical image belongs to one priority-owned page; aliases retain their cell-centred catalog pivot and add sourceLocalOffset when routing to the normalized physical pivot'
    return {'complete': True, 'targets': targets, 'states': states,
            'sourceChecks': {'indexedComponentReconstruction': True, 'paletteTransitions': True, 'allArtSetsPrepared': True,
                             'backgroundDeformationPieces': True, 'wetOverlayBaseComposition': True,
                             'sourceLocalOffsetAliases': True, 'dynamicLayoutAndTreeRevealClosed': True},
            'records': sum(writer.counts.values()), 'textureBytes': sum(target['textureBytes'] for target in targets),
            'mixedCellContract': 'each mixed32 branch owns its dry-base components plus at most16 merged source8 wet patches and skips the ordinary branch completely',
            'boundaryReach': 'conservative exact superset of source camera/art state envelopes, integer water heights and all independent source phases'}


# source fixtures sample the original indexed planes through a word-for-word model of the source scroll routines
# (AIZ1_Deform, AIZ1_IntroDeform, AIZ2_Deform, ApplyDeformation and the delta pointers), independent of the intake's
# band cuts, converted images, aliases, pages & queues; the view's extra lines & columns extend the routines' tables
NATIVE_LEFT = 160


def s16(value):
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


def s32(value):
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value & 0x80000000 else value


# the table entry each of lines rows reads from bg y, walking the band array as ApplyDeformation does
def deform_entries(label, bg_y, lines):
    array, entries, entry, y = source_table(label, SCREEN_SOURCE), [], 0, 0
    bands = []
    for value in array:
        if value == 0x7FFF:
            bands.append((y, 1 << 30, False, entry))
            break
        height, per_line = value & 0x7FFF, bool(value & 0x8000)
        bands.append((y, height, per_line, entry))
        y += height
        entry += height if per_line else 1
    for row in range(bg_y, bg_y + lines):
        top, height, per_line, first = next(band for band in reversed(bands) if row >= band[0])
        entries.append(first + (row - top if per_line else 0))
    return entries


# a word operand as 16.16, so a fractional (display-rate) camera continues the routine's own arithmetic
def fixed(value):
    return s32(round(value * 0x10000))


# the byte offsets from HScroll_table+$30 that each of AIZ1_Deform's three far steps writes
AIZ1_WORD_GROUPS = lib.read_original('zones/angel-island/intake/intake_world.py', 'AIZ1_WORD_GROUPS', list)


# HScroll_table words AIZ1_Deform writes for a camera x & the cloud accumulator long
def aiz1_words(camera_x, accumulator):
    table = [0] * 64
    d0 = fixed(camera_x - 0x1300) >> 5
    d2, d1 = d0, d0 * 2
    d0 = s32(d1 * 8 - d1)
    table[0x18] = s16(d0 >> 16)
    for offsets in AIZ1_WORD_GROUPS:
        d0 = s32(d0 + d1)
        for offset in offsets:
            table[(0x30 + offset) // 2] = s16(d0 >> 16)
    table[0x0A] = s16(d2 >> 16)
    d0 = d2 >> 1
    for k in range(6):
        d0 = s32(d0 + accumulator)
        table[0x0A - 1 - k] = s16(d0 >> 16)
        d0 = s32(d0 + d2)
    d0, step = d2, d2 >> 3
    for j in range(13):
        d0 = s32(d0 + step)
        table[0x0B + j] = s16(d0 >> 16)
    return table


# HScroll_table+$28 words AIZ1_IntroDeform writes for its x source
def intro_words(source_x):
    d0 = math.floor(source_x / 2)
    if d0 >= 0x580:
        return [d0] * 37
    words = [d0]
    d0 = s32(s16(d0 - 0x580) << 16)
    d1 = d0 >> 5
    for _ in range(36):
        d0 = s32(d0 + d1)
        words.append(s16((d0 >> 16) + 0x580))
    return words


# HScroll_table+$1C0 words AIZ2_Deform writes for Events_fg_1
def aiz2_words(event_x):
    make, words, index = source_table('AIZ2_BGDeformMake', SCREEN_SOURCE), {}, 0
    d0 = fixed(event_x) >> 1
    d1 = (d0 >> 5) * 3
    while make[index] < 0x80:
        for offset in make[index + 1:index + 2 + make[index]]:
            words[offset // 2] = s16(d0 >> 16)
        index += 2 + make[index]
        d0 = s32(d0 + d1)
    return [words[n] for n in range(len(words))]


# a fixture view's background: per view line its plane row and x at view column 0, the delta-table entry and the
# water line, from the source routine of the case's mode; fire gives per 16 px column its row offset instead
def source_scroll(case, width, height):
    act, mode = case['act'], case['mode']
    camera_x, camera_y = case['camera']
    native_y = math.floor(camera_y)
    frame, water = case.get('frame', 0), case['water']
    shake, shift = case.get('shake', 0), case.get('shift', 0)
    # the first native water line, rounding a fractional camera to its nearest line
    water_line = math.floor(water - camera_y + 0.5)
    lines = range(-VIEW_ABOVE, height - VIEW_ABOVE)
    if mode == 'fire':
        bg_y, x = math.floor(case['fireY']), 0x1000 + (case['fireCounter'] & 0x60)
        flame = [value - 0x100 if value >= 0x80 else value for value in source_table('AIZ_FlameVScroll', SCREEN_SOURCE)]
        d2, columns = frame >> 2, {}
        # every native column the view touches, the part columns at an 840 view's edges included
        for k in range(-NATIVE_LEFT // 16, -((NATIVE_LEFT - width) // 16)):
            columns[k] = bg_y + flame[(d2 + 2 * (k + 1)) & 15]
        return {'fire': True, 'x': x, 'columns': columns, 'waterLine': water_line}
    if mode == 'intro':
        bg_y = native_y
        words, label = intro_words(case.get('source', camera_x)), 'AIZ1_IntroDeformArray'
        word = lambda entry: words[entry]
    elif act == 1:
        bg_y = native_y >> 1
        table, label = aiz1_words(camera_x, case.get('accumulator', 0)), 'AIZ1_DeformArray'
        word = lambda entry: table[4 + entry]
    else:
        bg_y = ((native_y - shake) >> 1) + shake + shift
        words, label = aiz2_words(case.get('source', camera_x)), 'AIZ2_BGDeformArray'
        word = lambda entry: words[entry]
    haze = source_table('AIZ2_ALZ_BGDeformDelta')
    wave = source_table('AIZ1_WaterBGDeformDelta')
    top = bg_y - VIEW_ABOVE
    entries = deform_entries(label, max(0, top), height + min(0, top))
    rows = {}
    for n in lines:
        row = bg_y + n
        if row < 0:
            continue
        x = word(entries[row - max(0, top)])
        delta = 0
        below = case.get('waterEnabled', True) and n >= water_line
        if mode != 'intro' and below:
            # ApplyFGandBGDeformation from the water line: d2 = (frame asr 1) + 2 * (bg row at the water line), & $7E
            start = (((frame >> 1) + 2 * (bg_y + water_line if water_line > 0 else bg_y)) & 0x7E) // 2
            delta = wave[(start + n - (water_line if water_line > 0 else 0)) % 64]
        elif mode != 'intro' and act == 2:
            start = (((frame >> 1) + 2 * bg_y) & 0x3E) // 2
            delta = haze[(start + n) % 32]
        rows[n] = (row, x - delta)
    return {'fire': False, 'rows': rows, 'waterLine': water_line}


# a palette or tile bank's frame at a tick (4 ticks in, as the fixtures' captures start), by its duration table
def bank_frame(bank, ticks):
    tick, frame = (ticks + 4) % bank['periodTicks'], 0
    while tick >= bank['durationsTicks'][frame]:
        tick -= bank['durationsTicks'][frame]
        frame += 1
    return frame


# the state's art with each tile bank at the frame its tick counter shows
def animated_art(art, banks, tile_ticks):
    art = bytearray(art)
    for bank in banks:
        offset = bank['offsets'][bank_frame(bank, tile_ticks[int(bank['bank'][5:])])]
        start, count = bank['tileStart'] * 32, bank['tileCount'] * 32
        art[start:start + count] = lib.source(bank['source'])[offset * 32:offset * 32 + count]
    return art


class _ParallaxView:
    """One fixture's frame: the case's foreground & background planes drawn through the water palettes."""

    WIDTH, HEIGHT = 640, 360

    def __init__(self, case):
        self.case, self.act = case, case['act']
        act = self.act
        self.state = next(state for state in state_specs(act) if state['name'] == case['state'])
        art, blocks, chunks, banks = state_art(act, self.state)
        art = animated_art(art, banks, case.get('tileTicks', [0] * 5))
        self.grid_rows, continued = state_grid(act, self.state, 'foreground')
        self.rendered = continued_chunks(render_chunks(bytes(art), blocks, chunks, act), continued)
        self.palettes = self.cycled(self.state)
        # the intro mode's plane B continues its edge lines (intro_continued_y) on its palette state (INTRO_BACKGROUND_AS)
        self.intro_mode = case['mode'] == 'intro'
        self.intro_jungle = self.intro_mode and math.floor(case.get('source', case['camera'][0]) / 2) >= INTRO_JUNGLE['source']
        self.bg_palettes = self.palettes
        if self.intro_mode and self.state['name'] in INTRO_BACKGROUND_AS:
            self.bg_palettes = self.cycled(next(spec for spec in state_specs(act) if spec['name'] == INTRO_BACKGROUND_AS[self.state['name']]))
        self.grid = layout(act)
        self.scroll = source_scroll(case, self.WIDTH, self.HEIGHT)
        self.camera_x, self.camera_y = case['camera']
        self.water, self.enabled = case['water'], case.get('waterEnabled', True)
        # Water_full_screen_flag: the water line at or above the native screen's top
        self.submerged = self.enabled and self.water - self.camera_y <= 0

    # a state's water transition palettes with each palette bank at the case's tick
    def cycled(self, spec):
        dry = spec['palette']
        for bank in palette_banks(self.act, spec['mode']):
            dry = palette_words(dry, bank['indices'], bank['frames'][bank_frame(bank, self.case.get('paletteTick', 0))])
        return WATER.transition_palettes(self.act, dry, spec['wet'])

    # the foreground's rows are the state's (foreground_grid), its continued chunks appended to the rendered ones
    def plane_pixel(self, plane, x, y, priority):
        rows, columns = self.grid_rows if plane == 'foreground' else self.grid[plane]['rows'], self.grid[plane]['widthChunks']
        if not 0 <= x < columns * 128 or not 0 <= y < len(rows) * 128:
            return None
        return self.rendered[rows[y // 128][x // 128]][priority][y % 128 * 128 + x % 128]

    # a foreground line's palette: the wet one under a full-screen water line, else its transition row
    def foreground_palette(self, fg_y):
        if self.submerged:
            return self.state['wet'] if fg_y >= self.water else self.palettes[0]
        return self.palettes[max(0, min(len(self.palettes) - 1, fg_y - self.water + 1))] if self.enabled else self.palettes[0]

    # a background line's palette, by the water line the source routine reports
    def background_palette(self, line):
        bg_palettes = self.bg_palettes
        if self.submerged:
            return self.state['wet'] if line - VIEW_ABOVE >= self.scroll['waterLine'] else bg_palettes[0]
        if self.enabled:
            return bg_palettes[max(0, min(len(bg_palettes) - 1, line - VIEW_ABOVE - self.scroll['waterLine'] + 1))]
        return bg_palettes[0]

    # the background's plane pixel at a view pixel: AIZ1's rows above $220 & AIZ2's plane repeat 512 px from x 0, the
    # fire repeats its 512 px region from its draw x, and the rest is the real layout
    def background(self, view_x, view_y, priority):
        scroll, act = self.scroll, self.act
        if scroll['fire']:
            column = (view_x - NATIVE_LEFT) // 16
            plane_x = scroll['x'] + view_x - NATIVE_LEFT
            return self.plane_pixel('background', (0x1000 if act == 1 else 0x200) + plane_x % 512, scroll['columns'][column] + view_y - VIEW_ABOVE, priority)
        entry = scroll['rows'].get(view_y - VIEW_ABOVE)
        if entry is None:
            return None
        row, x = entry
        plane_x = x + view_x - NATIVE_LEFT
        # the vram holds the first 512 px where a tracked row shows plane x below 0
        repeat = act == 2 or (self.case['mode'] != 'intro' and row < 0x220) or plane_x < 0
        if self.intro_jungle and not INTRO_JUNGLE['rows'][0] <= row < INTRO_JUNGLE['rows'][1] and plane_x < INTRO_JUNGLE['columns'] * 128:
            plane_x, repeat = INTRO_JUNGLE['column'] * 128 + plane_x % 128, False
        return self.plane_pixel('background', plane_x % 512 if repeat else plane_x, intro_continued_y(row) if self.intro_mode else row, priority)

    # the palette index & palette of the topmost plane pixel at a view column & line
    def composite(self, column, line, fg_x, fg_y, fg_palette, bg_palette):
        index, palette = self.background(column, line, 0), bg_palette
        for plane, priority in [('foreground', 0), ('background', 1), ('foreground', 1)]:
            value = self.plane_pixel('foreground', fg_x, fg_y, priority) if plane == 'foreground' else self.background(column, line, priority)
            if value:
                index, palette = value, fg_palette if plane == 'foreground' else bg_palette
        return index, palette

    def render(self, scale):
        pixel_width, pixel_height = round(self.WIDTH * scale), round(self.HEIGHT * scale)
        output = bytearray(pixel_width * pixel_height * 4)
        for screen_y in range(pixel_height):
            view = (screen_y + 0.5) / scale
            line = math.floor(view)
            fg_y = math.floor(view + self.camera_y - VIEW_ABOVE)
            fg_palette = self.foreground_palette(fg_y)
            bg_palette = self.background_palette(line)
            for screen_x in range(pixel_width):
                view_x = (screen_x + 0.5) / scale
                fg_x = math.floor(view_x + self.camera_x - NATIVE_LEFT)
                index, palette = self.composite(math.floor(view_x), line, fg_x, fg_y, fg_palette, bg_palette)
                at = (screen_y * pixel_width + screen_x) * 4
                output[at:at + 4] = b'\x00\x00\x00\xff' if index is None else palette[index * 3:index * 3 + 3] + b'\xff'
        return pixel_width, pixel_height, bytes(output)


def parallax_fixture(case, scale):
    return _ParallaxView(case).render(scale)


# the fixture's runtime controls: the drawn camera (native left + 160, y-up centre $70 below the native top) and the
# world controls game.py _world_sync & the source events would write
def fixture_controls(case):
    act, (camera_x, camera_y) = case['act'], case['camera']
    tiles = case.get('tileTicks', [0] * 5)
    return {'mode_active': 1, 'opt_detail': 0, 's3k_act': act, 'aiz_world_enabled': 1,
            'aiz_world_state': next(n for n, spec in enumerate(state_specs(act), 1) if spec['name'] == case['state']),
            'aiz_world_water': case['water'], 'aiz_world_water_enabled': int(case.get('waterEnabled', True)),
            'aiz_world_submerged': int(case.get('waterEnabled', True) and case['water'] - camera_y <= 0),
            'aiz_world_tree_event': 0, 'aiz_world_palette_ticks': case.get('paletteTick', 0),
            'aiz_world_bg_mode': {'normal': 0, 'intro': 1, 'fire': 2}[case['mode']],
            'aiz_world_bg_source': case.get('source', camera_x), 'aiz_world_cloud': case.get('accumulator', 0) / 65536,
            'aiz_world_frame': case.get('frame', 0), 'aiz_world_shake': case.get('shake', 0), 'aiz_world_bg_shift': case.get('shift', 0),
            'aiz_world_fire_y': case.get('fireY', 0), 'aiz_world_fire_x': case.get('fireCounter', 0),
            'camera_x': camera_x + NATIVE_LEFT, 'camera_y': -camera_y - 112,
            **{f'aiz_world_tile{n}_ticks': tick for n, tick in enumerate(tiles)}}


# camera is the native (Camera_X_pos_copy, Camera_Y_pos_copy); the first ten keep the earlier foreground viewports
FIXTURE_CASES = lib.read_original('zones/angel-island/intake/intake_world.py', 'FIXTURE_CASES', list)


# the source renders the fixtures name, in the zone's ignored generated folder & recorded repo-relative, so the recipe
# writes the same json on any host
def prepare_world_fixtures(only=None):
    destination = lib.ZONE / 'generated/world-fixtures'
    destination.mkdir(parents=True, exist_ok=True)
    grid = layout(2)['foreground']['rows']
    previous = json.loads((lib.ZONE / 'world-fixtures.json').read_text()) if only else {'fixtures': []}
    fixtures = {fixture['id']: fixture for fixture in previous['fixtures']}
    for case in FIXTURE_CASES:
        case = dict(case)
        if 'chunk' in case:
            row, column = next((row, column) for row, values in enumerate(grid) for column, value in enumerate(values) if value == case['chunk'])
            case['camera'] = [max(0, column * 128 - 256) + NATIVE_LEFT, max(0, row * 128 - 128) + VIEW_ABOVE]
        if only and case['id'] not in only:
            continue
        expected, digests = {}, {}
        for scale in [1, 1.25]:
            width, height, rgba = parallax_fixture(case, scale)
            path = destination / f'{case["id"]}-{scale}.png'
            payload = WATER.rgba_png_bytes(width, height, rgba)
            lib.write_atomic(path, payload)
            expected[str(scale)], digests[str(scale)] = lib.rel(path), lib.sha(payload)
        fixtures[case['id']] = {'id': case['id'], 'set': fixture_controls(case), 'ticks': 4, 'sampleTick': 4,
                                'expectedPng': expected, 'expectedSha256': digests, 'cost': case.get('cost', False), 'source': case}
        print(case['id'], flush=True)
    report = {'schemaVersion': 2, 'fixtures': [fixtures[case['id']] for case in FIXTURE_CASES if case['id'] in fixtures],
              'sourceInputs': [lib.rel(Path(__file__)), lib.rel(Path(__file__).with_name('intake_water.py')), lib.rel(lib.ZONE / 'world-fixtures.json')],
              'oracle': 'direct source indexed planes, animated VRAM updates & progressive palette writes, with each view line scrolled by a word-for-word model of AIZ1_Deform, AIZ1_IntroDeform, AIZ2_Deform, ApplyDeformation, the delta pointers and AIZTrans_WavyFlame; independent of the intake band cuts, PNG intake, physical pages, aliases and runtime queues',
              'counterPolicy': 'each source palette/tile counter advances once per 60 Hz prototype tick; expected sample uses initial+4; frame, cloud and fire controls are held',
              'scope': 'game-state background origins per deformation mode; the view extends each routine to 68 extra lines and 160 extra columns per side; the fire draws the real layout of its 512 px region (no VRAM history); a fractional camera rounds the background water line to the nearest view line; tree VRAM clipping is not claimed'}
    lib.write_atomic(lib.ZONE / 'world-fixtures.json', (json.dumps(report, indent=2) + '\n').encode())
    return report


# the world fixtures' recipe, apart from the media pass: uv run zones/angel-island/intake/intake_world.py [FIXTURE_ID ...]
# rewrites world-fixtures.json & its source renders (all of them, or only the named ids)
if __name__ == '__main__':
    lib.ZONE = Path(__file__).resolve().parents[1]
    prepare_world_fixtures(set(sys.argv[1:]) or None)
