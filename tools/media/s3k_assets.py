# tools/media/s3k_assets.py
# generic sonic 3 media intake: original-format decoders, mapping & chunk renderers, catalog emit, provenance & validation
from pathlib import Path, PurePosixPath
from typing import NotRequired, TypedDict
import array
import collections
import fcntl
import functools
import gzip
import hashlib
import importlib.util
import io
import json
import math
import operator
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import wave
import zlib

from skdisasm_source import COMMIT, matches_blob, nemesis, revision

PROJECT = Path(__file__).resolve().parents[2]


def load_module(path):
    spec = importlib.util.spec_from_file_location(Path(path).stem.replace('-', '_'), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


read_original = load_module(PROJECT / 'engine/core/tables.py').read_original
# the game-wide originals: the disassembly & the shared rips every zone reads in place
REF = PROJECT / 'reference/s3k'
SOURCE_PATH = REF / 'skdisasm'
SOURCE = SOURCE_PATH
SFX = REF / 'sonic3-sfx/Sonic 3K'
MUSIC = REF / 'music'
VGM = REF / 'sonic3-vgm'
# the game's music rendered from the lock-on rom: one lossless flac per catalog track & music-rom.json, its provenance
MUSIC_ROM = REF / 'music-rom'
# the player-wide references: the sonic unleashed sound rips & the advance & rush sprite sheets
PLAYER_REF = PROJECT / 'reference/player'
SONIC_PALETTE = read_original('tools/media/s3k_assets.py', 'SONIC_PALETTE', str)
SFX_ARCHIVE_SHA256 = read_original('tools/media/s3k_assets.py', 'SFX_ARCHIVE_SHA256', str)
WITHOUT_CURATION = '--without-curation'
# the zone being prepared (zones/<id>), set by tools/media/prepare-assets.py before it loads the zone's intake
ZONE = None
# the chunk-pass helper's counts, which the zone intakes print
PASS_STATS = collections.Counter()
CATALOG = {'schemaVersion': 1, 'status': 'preparing', 'terrain': [], 'background': [], 'objects': [], 'sounds': [], 'animations': {}}
SOURCES = {}


CODEC = load_module(Path(__file__).resolve().parent / 's3k_codec.py')


def sha(data):
    return hashlib.sha256(data).hexdigest()


# catalogs record repo-relative posix paths, so any checkout or worktree resolves them against its own root
def rel(path):
    return Path(path).relative_to(PROJECT).as_posix()


def source(relative):
    path = SOURCE / relative
    data = path.read_bytes()
    if not matches_blob(SOURCE, COMMIT, relative, data):
        raise ValueError(f'{relative}: native bytes differ from {COMMIT}')
    SOURCES[relative] = {'path': rel(SOURCE_PATH / relative), 'sha256': sha(data), 'bytes': len(data), 'url': f'https://github.com/sonicretro/skdisasm/blob/{COMMIT}/' + relative.replace(' ', '%20')}
    return data


def png_bytes(width, height, pixels, palette, transparent=True):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    raw = b''.join(b'\0' + pixels[y * width:(y + 1) * width] for y in range(height))
    result = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>2I5B', width, height, 8, 3, 0, 0, 0)) + chunk(b'PLTE', palette)
    if transparent:
        result += chunk(b'tRNS', bytes([0] + [255] * (len(palette) // 3 - 1)))
    return result + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b'')


# unchanged media keeps its file, and changed media lands by rename, so a concurrent build never reads a partial file
def write_atomic(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_bytes() == payload:
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temporary = Path(folder) / path.name
        temporary.write_bytes(payload)
        os.replace(temporary, path)


def update_character_section(path, key, section):
    # the directory inode stays stable when a writer replaces the catalog
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        catalog = json.loads(path.read_bytes())
        if key == 'tails' and list(catalog[key]['animations']) != list(section['animations']):
            raise ValueError('the tails pose keys changed')
        catalog[key] = section
        write_atomic(path, (json.dumps(catalog, indent=2) + '\n').encode())
    finally:
        os.close(directory)


# the decoded rgba of indexed pixels, 4 bytes a pixel: index 0 is (0, 0, 0, 0) when transparent, else every index is its
# palette colour at alpha 255 (indices past the palette decode as black)
def rgba_bytes(pixels, palette, transparent=True):
    colours = palette.ljust(768, b'\0')[:768]
    tables = [bytes(colours[i * 3 + channel] for i in range(256)) for channel in range(3)] + [bytes([255] * 256)]
    if transparent:
        tables = [b'\0' + table[1:] for table in tables]
    result = bytearray(len(pixels) * 4)
    for channel, table in enumerate(tables):
        result[channel::4] = pixels.translate(table)
    return bytes(result)


# the non-transparent bounding box (left, top, right, bottom) of indexed pixels, or None when every pixel is index 0
def crop_box(pixels, width, height):
    rows = [y for y in range(height) if any(pixels[y * width:(y + 1) * width])]
    if not rows:
        return None
    top, bottom = rows[0], rows[-1] + 1
    left, right = width, 0
    for y in range(top, bottom):
        row = pixels[y * width:(y + 1) * width]
        left = min(left, len(row) - len(row.lstrip(b'\0')))
        right = max(right, len(row.rstrip(b'\0')))
    return left, top, right, bottom


def crop(pixels, width, box):
    left, top, right, bottom = box
    return b''.join(pixels[y * width + left:y * width + right] for y in range(top, bottom))


def map_catalog(act):
    return CATALOG if act == 1 else CATALOG[f'act{act}']


def map_catalogs():
    # each manifest act is an internal map, including the private boss arenas
    manifest = json.loads((ZONE / 'manifest.json').read_bytes())
    acts = sorted(map(int, manifest['acts']))
    sections = {name for name in CATALOG if re.fullmatch(r'act[0-9]+', name)}
    if sections != {f'act{act}' for act in acts if act != 1}:
        raise ValueError(f'{ZONE.name}: catalog map sections do not match manifest')
    return [map_catalog(act) for act in acts]


# map 1 lives at the catalog root
def emit(section, name, width, height, pixels, palette, pivot, **metadata):
    transparent = metadata.pop('transparent', True)
    payload = png_bytes(width, height, pixels, palette, transparent)
    catalog = map_catalog(metadata.pop('act', 1))
    path = ZONE / 'assets' / section / (name + '.png')
    write_atomic(path, payload)
    placed = {'crop': metadata.pop('crop')} if 'crop' in metadata else {}
    item = {'name': name, 'path': rel(path), 'width': width, 'height': height, 'pivot': pivot, **placed, 'sha256': sha(payload), 'bytes': len(payload), 'rgbaSha256': sha(rgba_bytes(pixels, palette, transparent)), **metadata}
    catalog[section].append(item)
    return item


CHUNK_PIXELS = 16384


# a cropped terrain record's box in its cell
def crop_bounds(record):
    return record['crop']['left'], record['crop']['top'], record['crop']['left'] + record['width'], record['crop']['top'] + record['height']


# a cropped record's top-left inside its 32x32 cell
class CellCrop(TypedDict):
    left: int
    top: int


class CellPivot(TypedDict):
    x: int
    y: int


class CellRecord(TypedDict):
    """A terrain record of role 'cell': one image per distinct (act, wet, crop, pixels).

    Named <act prefix>cell-NNNN in first-use order.
    """

    name: str
    path: str
    width: int
    height: int
    # (16 - left, 16 - top), so a stamp at the cell's centre draws it where the whole cell would sit
    pivot: CellPivot
    sha256: str
    bytes: int
    rgbaSha256: str
    crop: CellCrop
    role: str
    wet: bool
    # palette label -> its twin's name, e.g. {intro: name} on a dry cell holding hcz1's intro colours
    paletteVariants: NotRequired[dict[str, str]]
    # a twin's palette label
    paletteVariant: NotRequired[str]


# one bank's own timeline: every frame on one box, tick 0 at phase 0 of clock mod periodTicks
class CellAnimation(TypedDict):
    periodTicks: int
    # cell record names in play order
    frames: list[str]
    durationsTicks: list[int]


# a cell one bank animates, or one patch of a patched cell
class AnimatedHead(TypedDict):
    # the zone bank's name, or 'a+b' for the joint patch of banks whose changed pixels overlap
    bank: str
    animation: CellAnimation


# a cell two or more banks animate
class PatchedCell(TypedDict):
    # the frame 0 image w/ every pixel a bank changes cut out, None when nothing is left
    base: str | None
    # one per bank (or joint group) on the box of the pixels it changes, in bank order
    patches: list[AnimatedHead]


# one of a cellTable row's 16 entries; None is an empty cell
type CellTableEntry = str | AnimatedHead | PatchedCell | None


# a zone bank's frames of one chunk pass (emit_cell_pass), or one patch of a patched cell (patched_cell)
class CellBank(TypedDict):
    bank: str
    # a bank's 128x128 passes, a patch's 32x32 cell images
    frames: list[bytes]
    # frame indices in play order
    order: list[int]
    # ticks per order entry
    durations: list[int]
    # a patch's (left, top, right, bottom) box of the pixels it changes
    box: NotRequired[tuple[int, int, int, int]]


# the terrain at 32 px cells, the catalog contract the cell tiler reads: cell records, each act's cellTable (chunk id ->
# priority -> variant -> 16 entries), patched cells & cellSets: tools/NOTES.md#CELL
# * every resting water line is a multiple of 32, so a cell is wet or dry whole and no mixed art exists
CELL = 32
CELL_RECORDS: dict[tuple, CellRecord] = {}
CELL_NAMES: dict[str, CellRecord] = {}
CELL_COUNTS = collections.Counter()
CELL_IMAGES = {}


# the 32x32 cell n (cy = n // 4, cx = n % 4) of a 128x128 pass
def cell_of(pixels, n):
    x, y = n % 4 * CELL, n // 4 * CELL
    return b''.join(pixels[(y + row) * 128 + x:(y + row) * 128 + x + CELL] for row in range(CELL))


# the act's cell table, or its table for the extra fields, made on first use
def cell_table(act, extra=None, **metadata):
    group = map_catalog(act)
    layout = {'cellSize': CELL, 'cellsPerChunk': 16, 'cellOrder': 'row-major from the chunk top-left: cell = cy * 4 + cx', 'chunks': {}}
    if extra:
        sets = group.setdefault('cellSets', [])
        table = next((t for t in sets if t['fields'] == extra), None)
        if table is None:
            table = dict(fields=dict(extra), **layout)
            sets.append(table)
    else:
        table = group.setdefault('cellTable', layout)
    table.update(metadata)
    return table


# one record per distinct cell image of an act, keyed by palette (wet), box & pixels; returns its name
def emit_cell(prefix, pixels, box, wet, palette, act):
    cut = crop(pixels, CELL, box)
    key = (act, wet, box, cut)
    if key not in CELL_RECORDS:
        left, top, right, bottom = box
        name = f'{prefix}cell-{CELL_COUNTS[act]:04d}'
        CELL_COUNTS[act] += 1
        record = emit('terrain', name, right - left, bottom - top, cut, palette, {'x': CELL // 2 - left, 'y': CELL // 2 - top}, crop={'left': left, 'top': top}, role='cell', wet=wet, act=act)
        CELL_RECORDS[key] = CELL_NAMES[name] = record
        PASS_STATS['cellRecords'] += 1
    return CELL_RECORDS[key]['name']


# a written cell record's pixels back in place on an empty 32x32 cell, read from its png once
def cell_image(record: CellRecord):
    if record['name'] not in CELL_IMAGES:
        left, top, width = record['crop']['left'], record['crop']['top'], record['width']
        pixels, buf = indexed_pixels(record), bytearray(CELL * CELL)
        for y in range(record['height']):
            buf[(top + y) * CELL + left:(top + y) * CELL + left + width] = pixels[y * width:(y + 1) * width]
        CELL_IMAGES[record['name']] = bytes(buf)
    return CELL_IMAGES[record['name']]


# a chunk pass's 16 cells for emit_cell_pass: None for an empty cell, a dict for a patched one, else
# (varying bank index or None, the frames, the box of their union)
def pass_cells(frame0, banks: list[CellBank], ticks, oracle):
    cells = []
    for n in range(16):
        first = cell_of(frame0, n)
        images = [[cell_of(frame, n) for frame in bank['frames']] for bank in banks]
        varying = [index for index, frames in enumerate(images) if any(image != first for image in frames)]
        if len(varying) > 1:
            cells.append(patched_cell(n, first, banks, images, varying, ticks, oracle))
            continue
        frames = images[varying[0]] if varying else [first]
        box = crop_box(functools.reduce(operator.or_, [int.from_bytes(image, 'big') for image in frames]).to_bytes(CELL * CELL, 'big'), CELL, CELL)
        cells.append(box and (varying[0] if varying else None, frames, box))
    return cells


# a cell of pass_cells as its cell table entry in one variant (wet, palette), emitting the records it names
def cell_entry(prefix, cell, banks: list[CellBank], wet, palette, act):
    if cell is None:
        return None
    if isinstance(cell, dict):
        base = cell['base'] and emit_cell(prefix, cell['base'][0], cell['base'][1], wet, palette, act)
        patches = [{'bank': patch['bank'], 'animation': {'periodTicks': sum(patch['durations']), 'frames': [emit_cell(prefix, patch['frames'][k], patch['box'], wet, palette, act) for k in patch['order']], 'durationsTicks': patch['durations']}} for patch in cell['patches']]
        PASS_STATS['patchedCells'] += 1
        return {'base': base, 'patches': patches}
    index, frames, box = cell
    names = [emit_cell(prefix, image, box, wet, palette, act) for image in frames]
    if index is None:
        return names[0]
    bank = banks[index]
    PASS_STATS['animatedCells'] += 1
    return {'bank': bank['bank'], 'animation': {'periodTicks': sum(bank['durations']), 'frames': [names[k] for k in bank['order']], 'durationsTicks': bank['durations']}}


# each entry's slot per tick, read from the table as the tiler will read it
def entry_slots(cell: CellTableEntry):
    if cell is None or isinstance(cell, str):
        return None
    if 'patches' in cell:
        return [entry_slots(patch) for patch in cell['patches']]
    return [k for k, duration in enumerate(cell['animation']['durationsTicks']) for _ in range(duration)]


# an entry's costume at tick t given its entry_slots: a name, or (base, *patch names) for a patched cell
def entry_name_at(cell: CellTableEntry, slot, t):
    if cell is None or isinstance(cell, str):
        return cell
    if 'patches' in cell:
        return (cell['base'], *(entry_name_at(patch, at, t) for patch, at in zip(cell['patches'], slot)))
    return cell['animation']['frames'][slot[t % len(slot)]]


# the 128x128 pass w/ each of the 16 cells (a name, a patched cell's base & patches stamped in order, or None) at its offset
def compose_pass(names):
    buf = bytearray(CHUNK_PIXELS)
    for n, name in enumerate(names):
        if name is None:
            continue
        x, y = n % 4 * CELL, n // 4 * CELL
        if isinstance(name, tuple):
            image = bytearray(CELL * CELL)
            for part in name:
                if part is not None:
                    for i, value in enumerate(cell_image(CELL_NAMES[part])):
                        if value:
                            image[i] = value
        else:
            image = cell_image(CELL_NAMES[name])
        for dy in range(CELL):
            buf[(y + dy) * 128 + x:(y + dy) * 128 + x + CELL] = image[dy * CELL:(dy + 1) * CELL]
    return bytes(buf)


# * the proof: at every tick of the common period the 16 cells (each its file's image at that tick, a patched
#   cell's base & patches stamped in order) placed at their offsets are the rendered pass
def prove_row(row, span, oracle, where):
    slots = [entry_slots(cell) for cell in row]
    composed, started = {}, time.perf_counter()
    for t in range(span):
        names = tuple(entry_name_at(cell, slot, t) for cell, slot in zip(row, slots))
        if names not in composed:
            composed[names] = compose_pass(names)
        assert composed[names] == oracle(t), (*where, t)
    PASS_STATS['cellProofTicks'] += span
    PASS_STATS['cellProofSeconds'] += time.perf_counter() - started


# a chunk pass as its 16 cells in each variant: frame0 the dry pass w/ every bank at frame 0, variants (label, wet,
# palette), oracle(t) the rendered dry pass at tick t; the act's cellTable gains the pass's rows, an empty pass emits
# nothing. the zone intakes call it w/ these params, so the signature stays flat (noqa PLR0913)
def emit_cell_pass(prefix, frame0, banks: list[CellBank], variants, oracle, chunk_id, priority, act=1, extra=None):  # noqa: PLR0913
    ticks = [[frame for frame, duration in zip(bank['order'], bank['durations']) for _ in range(duration)] for bank in banks]
    span = math.lcm(*map(len, ticks))
    cells = pass_cells(frame0, banks, ticks, oracle)
    if not any(cells):
        assert all(oracle(t) == bytes(CHUNK_PIXELS) for t in range(span)), (prefix, chunk_id, priority)
        return
    rows = cell_table(act, extra)['chunks'].setdefault(str(chunk_id), {}).setdefault(priority, {})
    PASS_STATS['cellPasses'] += 1
    for label, wet, palette in variants:
        row: list[CellTableEntry] = [cell_entry(prefix, cell, banks, wet, palette, act) for cell in cells]
        rows[label] = row
        PASS_STATS['cells'] += sum(cell is not None for cell in row)
        prove_row(row, span, oracle, (prefix, chunk_id, priority, label))


# a cell several banks animate (emit_cell_pass) as {base, patches}: base (image, box) or None; overlapping banks join
# one patch of the oracle's cell cut to their pixels over their joint period (deduped, run-length timed), a lone bank
# keeps its own. ticks are the banks' per-tick frame indices
def patched_cell(n, first, banks: list[CellBank], images, varying, ticks, oracle):
    masks = {index: bytes(int(any(frame[i] != first[i] for frame in images[index])) for i in range(CELL * CELL)) for index in varying}
    # union the banks whose masks overlap, keeping bank order
    joined = []
    for index in varying:
        hits = [group for group in joined if any(a and b for a, b in zip(masks[index], group['mask']))]
        group = {'banks': [index], 'mask': masks[index]}
        for hit in hits:
            joined.remove(hit)
            group = {'banks': sorted(hit['banks'] + group['banks']), 'mask': bytes(a | b for a, b in zip(hit['mask'], group['mask']))}
        joined.append(group)
    joined.sort(key=lambda group: group['banks'][0])

    def cut(image, mask, keep):
        return bytes(value if bool(m) == keep else 0 for value, m in zip(image, mask))

    every = bytes(int(any(group['mask'][i] for group in joined)) for i in range(CELL * CELL))
    base = cut(first, every, False)
    base_box = crop_box(base, CELL, CELL)
    patches: list[CellBank] = []
    for group in joined:
        if len(group['banks']) == 1:
            index = group['banks'][0]
            frames = [cut(image, group['mask'], True) for image in images[index]]
            order, durations = banks[index]['order'], banks[index]['durations']
        else:
            period = math.lcm(*(len(ticks[index]) for index in group['banks']))
            by_tick = [cut(cell_of(oracle(t), n), group['mask'], True) for t in range(period)]
            frames, order, durations = [], [], []
            for image in by_tick:
                if image not in frames:
                    frames.append(image)
                if order and frames[order[-1]] == image:
                    durations[-1] += 1
                else:
                    order.append(frames.index(image))
                    durations.append(1)
        box = crop_box(functools.reduce(operator.or_, [int.from_bytes(image, 'big') for image in frames]).to_bytes(CELL * CELL, 'big'), CELL, CELL)
        if box is None:
            continue
        patches.append({'bank': '+'.join(str(banks[index]['bank']) for index in group['banks']), 'frames': frames, 'order': order, 'durations': durations, 'box': box})
    return {'base': base_box and (base, base_box), 'patches': patches}


def flip(buf, width, height, x, y):
    if not x and not y:
        return buf
    return bytes(buf[(height - 1 - dy if y else dy) * width + (width - 1 - dx if x else dx)] for dy in range(height) for dx in range(width))


# line 0 is sonic's; the zone palette fills lines 1-3, and its underwater palette, when it has one, is the second entry
def palettes(normal, water=None):
    result = [genesis_rgb(source(SONIC_PALETTE)[:32] + source(normal))]
    if water:
        result.append(genesis_rgb(source(water)))
    return result


def genesis_rgb(value):
    rgb = bytearray()
    for word in struct.unpack(f'>{len(value) // 2}H', value):
        rgb.extend([((word >> 1) & 7) * 255 // 7, ((word >> 5) & 7) * 255 // 7, ((word >> 9) & 7) * 255 // 7])
    return bytes(rgb)


def decompress(relative):
    data = source(relative)
    if relative.endswith('.kosm'):
        return CODEC.moduled(data)
    if relative.endswith('.kos') or relative == 'Levels/SOZ/Chunks/Primary.bin':
        return CODEC.kosinski(data)[0]
    if relative.endswith('.nem'):
        return nemesis(data)
    return data


# a mapping file's labels as one stream: each label's position, then every dc.w token as text and every dc.b value
def mapping_stream(text):
    stream, positions = [], {}
    for line in text.splitlines():
        line = line.split(';', 1)[0]
        match = re.match(r'([A-Za-z_][\w]*):(.*)$', line)
        if match:
            positions[match[1]] = len(stream)
            line = match[2]
        for directive in ['dc.w', 'dc.b']:
            if directive in line:
                tokens = [token.strip() for token in line.split(directive, 1)[1].split(',') if token.strip()]
                stream.extend(('w', token) for token in tokens) if directive == 'dc.w' else stream.extend(('b', int(token.replace('$', '0x'), 0) & 255) for token in tokens)
    return stream, positions


# a frame label's piece count word, then count 6-byte pieces read forward across any interior label (AIZ's disappearing
# floor map labels a frame's last two pieces); table names one offset table of the file, which can hold several
# (Map_AIZDisappearingFloor_ & Map_AIZDisappearingFloor2_), else every table's frames in file order
def mapping_frames(relative, table=None):
    text = source(relative).decode()
    if table is None:
        refs = re.findall(r'dc\.w\s+([A-Za-z_][\w]*)-[A-Za-z_][\w]*', text)
    else:
        stream, positions = mapping_stream(text)
        refs = []
        for kind, token in stream[positions[table]:]:
            offset = re.fullmatch(r'([A-Za-z_][\w]*)-[A-Za-z_][\w]*', token) if kind == 'w' else None
            if not offset:
                break
            refs.append(offset[1])
    for name in set(refs):
        if not re.search(r'(?m)^' + re.escape(name) + ':', text):
            for candidate in (SOURCE / relative).parent.glob('Map - *.asm'):
                candidate_text = candidate.read_text()
                if re.search(r'(?m)^' + re.escape(name) + ':', candidate_text):
                    text += '\n' + source(candidate.relative_to(SOURCE).as_posix()).decode()
                    break
    stream, positions = mapping_stream(text)
    labels = {}
    for name, at in positions.items():
        if at >= len(stream) or stream[at][0] != 'w' or not re.fullmatch(r'\$[\da-fA-F]+|\d+', stream[at][1]):
            continue
        count = int(stream[at][1].replace('$', '0x'), 0)
        values = []
        for kind, value in stream[at + 1:]:
            if kind == 'w' or len(values) == count * 6:
                break
            values.append(value)
        assert len(values) == count * 6, (relative, name, count, len(values))
        labels[name] = [values[n * 6:n * 6 + 6] for n in range(count)]
    return [labels[name] for name in refs], labels


def render_mapping(art, pieces, start_palette=0):
    tiles = tile_pixels(art)
    bounds = []
    for dy, size, hi, lo, xhi, xlo in pieces:
        x = (xhi << 8 | xlo)
        x = x - 65536 if x >= 32768 else x
        y = dy - 256 if dy >= 128 else dy
        bounds.append((x, y, ((size >> 2) & 3) * 8 + 8, (size & 3) * 8 + 8, hi << 8 | lo))
    if not bounds:
        return 1, 1, bytes([0]), {'x': 0, 'y': 0}
    left = min(b[0] for b in bounds)
    top = min(b[1] for b in bounds)
    width = max(b[0] + b[2] for b in bounds) - left
    height = max(b[1] + b[3] for b in bounds) - top
    output = bytearray(width * height)
    for x, y, w, h, word in reversed(bounds):
        pixels = bytearray(w * h)
        for tx in range(w // 8):
            for ty in range(h // 8):
                index = (word & 0x7FF) + tx * (h // 8) + ty
                if index >= len(tiles):
                    raise ValueError(f'mapping tile {index} outside art {len(tiles)}')
                tile = tiles[index]
                palette = (((word >> 13) & 3) + start_palette) & 3
                for yy in range(8):
                    for xx in range(8):
                        color = tile[yy * 8 + xx]
                        if color:
                            pixels[(ty * 8 + yy) * w + tx * 8 + xx] = color + palette * 16
        pixels = flip(pixels, w, h, bool(word & 0x800), bool(word & 0x1000))
        for yy in range(h):
            for xx in range(w):
                color = pixels[yy * w + xx]
                if color:
                    output[(y - top + yy) * width + x - left + xx] = color
    return width, height, bytes(output), {'x': -left, 'y': -top}


# player dplcs store the entry count; object dplcs (Perform_DPLC) store count - 1
def dplc_frames(relative, object_format=False):
    text = source(relative).decode()
    refs = re.findall(r'dc\.w\s+([A-Za-z_]\w*)-[A-Za-z_]\w*', text)
    matches = list(re.finditer(r'(?m)^([A-Za-z_]\w*):', text))
    labels = {}
    for index, match in enumerate(matches):
        body = text[match.end():matches[index + 1].start() if index + 1 < len(matches) else len(text)]
        values = []
        for line in body.splitlines():
            if 'dc.w' not in line:
                continue
            for token in line.split('dc.w', 1)[1].split(';', 1)[0].split(','):
                token = token.strip()
                if re.fullmatch(r'\$[\da-fA-F]+|\d+', token):
                    values.append(int(token.replace('$', '0x'), 0))
        if values:
            count = values[0] + object_format
            assert len(values) > count, (relative, match[1], count, len(values) - 1)
            labels[match[1]] = values[1:1 + count]
    return [labels[name] for name in refs]


def dplc_art(art, entries, object_format=False):
    result = bytearray()
    for entry in entries:
        start, count = (entry & 0xfff) * 32, ((entry >> 12) + 1) * 32
        # Perform_DPLC packs the tile offset above a four-bit tile count
        if object_format:
            start, count = (entry >> 4) * 32, ((entry & 15) + 1) * 32
        payload = art[start:start + count]
        assert len(payload) == count, (start, count, len(art))
        result.extend(payload)
    return bytes(result)


def tile_pixels(data):
    return [bytes(p for value in data[i:i + 32] for p in [value >> 4, value & 15]) for i in range(0, len(data), 32)]


# an AniPLC bank's frame as a terrain_tiles replacement: tile_count tiles of frame `frame` written at tile_index
def animated(relative, tile_index, tile_count, frame):
    return relative, tile_index, [(frame * tile_count * 32, (frame + 1) * tile_count * 32)]


# the zone's primary and secondary 8x8 art w/ each replacement (relative, tile index, [(start, end) byte ranges]) laid over it
def terrain_art(primary, secondary, replacements=None):
    # single-bank maps have just one source before the replacements list
    if replacements is None:
        replacements, secondary = secondary, None
    data = bytearray(decompress(primary))
    if secondary and secondary != primary:
        data.extend(decompress(secondary))
    for relative, index, parts in replacements:
        b = source(relative)
        payload = b''.join(b[start:end] for start, end in parts)
        data[index * 32:index * 32 + len(payload)] = payload
    return bytes(data)


def terrain_tiles(primary, secondary, replacements=None):
    return tile_pixels(terrain_art(primary, secondary, replacements))


# a vram image from (tile index, art bytes) loads in ascending tile order, zero-filled between them; a load may not
# overlap the one before it
def vram_image(loads):
    data = bytearray()
    for index, art in loads:
        assert len(data) <= index * 32, (index, len(data) // 32)
        data.extend(bytes(index * 32 - len(data)) + art)
    return bytes(data)


# a packed 4bpp bitmap (two pixels a byte, rows left to right, as the art scaler reads it) as palette indices on line
def bitmap_pixels(data, line=0):
    return bytes(p + line * 16 if p else 0 for value in data for p in [value >> 4, value & 15])


# 16x16 blocks, then 128x128 chunks as [low, high] priority passes; blocks & chunks list their source files in load order
def render_chunks(tiles, blocks, chunks):
    blocks = b''.join(decompress(relative) for relative in blocks)
    chunks = b''.join(decompress(relative) for relative in chunks)
    block_pixels = [[], []]
    for index in range(len(blocks) // 8):
        words = struct.unpack('>4H', blocks[index * 8:index * 8 + 8])
        for priority in [0, 1]:
            buf = bytearray(256)
            for n, word in enumerate(words):
                if int(bool(word & 0x8000)) != priority:
                    continue
                tile = flip(tiles[word & 0x7FF], 8, 8, bool(word & 0x800), bool(word & 0x1000))
                tile = bytes(p + ((word >> 13) & 3) * 16 if p else 0 for p in tile)
                dx, dy = (n % 2) * 8, (n // 2) * 8
                for y in range(8):
                    buf[(dy + y) * 16 + dx:(dy + y) * 16 + dx + 8] = tile[y * 8:y * 8 + 8]
            block_pixels[priority].append(bytes(buf))
    rendered = []
    for index in range(len(chunks) // 128):
        words = struct.unpack('>64H', chunks[index * 128:index * 128 + 128])
        passes = []
        for priority in [0, 1]:
            buf = bytearray(16384)
            for n, word in enumerate(words):
                block = flip(block_pixels[priority][word & 0x3FF], 16, 16, bool(word & 0x400), bool(word & 0x800))
                dx, dy = (n % 8) * 16, (n // 8) * 16
                for y in range(16):
                    buf[(dy + y) * 128 + dx:(dy + y) * 128 + dx + 16] = block[y * 16:y * 16 + 16]
            passes.append(bytes(buf))
        rendered.append(passes)
    return rendered


# a decoded layout plane drawn whole, the high pass over the low
def background_pixels(chunks, layout):
    width, height = layout['widthChunks'] * 128, layout['heightChunks'] * 128
    buf = bytearray(width * height)
    for cy, row in enumerate(layout['rows']):
        for cx, chunk_id in enumerate(row):
            low, high = chunks[chunk_id]
            data = bytes(h or l for l, h in zip(low, high))
            for y in range(128):
                pos = (cy * 128 + y) * width + cx * 128
                buf[pos:pos + 128] = data[y * 128:y * 128 + 128]
    return width, height, bytes(buf)


# an object frame's records: variants labels its water states, 'dry' on pals[0] & 'wet' on pals[1]; each palette set
# (label, wet, palette) twins that state's record as <name>-<label>, linked as paletteVariants[label] where the set
# changes a colour the frame shows. the zone intakes call it w/ these params, so the signature stays flat (noqa PLR0913)
def emit_object_variants(name, width, height, pixels, pals, pivot, variants, sets, kind, frame, **metadata):  # noqa: PLR0913
    base = {}
    for label in variants:
        wet = {'dry': False, 'wet': True}[label]
        base[wet] = emit('objects', name + ('-wet' if wet else ''), width, height, pixels, pals[int(wet)], pivot, kind=kind, frame=frame, wet=wet, **metadata)
    for label, wet, palette in sets:
        if sha(rgba_bytes(pixels, palette)) != base[wet]['rgbaSha256']:
            twin = emit('objects', base[wet]['name'] + '-' + label, width, height, pixels, palette, pivot, kind=kind, frame=frame, wet=wet, **metadata, paletteVariant=label)
            base[wet].setdefault('paletteVariants', {})[label] = twin['name']


# one mapping frame in each palette variant & set
# the zone intakes call it w/ these params, so the signature stays flat (noqa PLR0913)
def emit_object(kind, frame, art, pieces, pals, palette=0, variants=('dry', 'wet'), sets=(), **metadata):  # noqa: PLR0913
    width, height, pixels, pivot = render_mapping(art, pieces, palette)
    emit_object_variants(f'{kind}-{frame}', width, height, pixels, pals, pivot, variants, sets, kind, frame, **metadata)


# * an art byte offset of None reads the art from byte 0 and records no artByteOffset, as hydrocity's extra-object pass always has
COMMON_SPECS = read_original('tools/media/s3k_assets.py', 'COMMON_SPECS', dict)


# the animal a defeated badnik frees & its score (Obj_Animal & Obj_EnemyScore), palette line 0: each (animal, mapping) of
# PLC_Animals' pair (ArtTile_Animals1 & 2, Map_Animals by byte_2C7BA, word_2C7EA) in all three frames, then the score at
# ArtTile_StarPost in the frames objoff_3E / 2 can pick; returns the frames it leaves out (excludedMappingFrames)
ENEMY_SCORE_FRAMES = read_original('tools/media/s3k_assets.py', 'ENEMY_SCORE_FRAMES', list)
ENEMY_SCORE_REASON = read_original('tools/media/s3k_assets.py', 'ENEMY_SCORE_REASON', str)


def emit_animals(pair, pals, variants, routine):
    for animal, mapping in pair:
        art_source, mapping_source = f'General/Sprites/Animals/{animal}.nem', f'General/Sprites/Animals/{mapping}'
        art, (frames, _) = decompress(art_source), mapping_frames(mapping_source)
        for frame, pieces in enumerate(frames):
            emit_object('animal-' + animal.lower().replace(' ', '-'), frame, art, pieces, pals, 0, variants, sourceArt=art_source, sourceMapping=mapping_source, sourceRoutine=routine)
    art_source, mapping_source = 'General/Sprites/Enemy Misc/EnemyPtsStarpost.nem', 'General/Sprites/Enemy Misc/Map - Enemy Points.asm'
    art, (frames, _) = decompress(art_source), mapping_frames(mapping_source)
    for frame in ENEMY_SCORE_FRAMES:
        emit_object('enemy-score', frame, art, frames[frame], pals, 0, variants, sourceArt=art_source, sourceMapping=mapping_source, sourceRoutine='sonic3k.asm:Obj_EnemyScore / loc_2C924 (frame objoff_3E / 2)')
    return {'kind': 'enemy-score', 'frames': [frame for frame in range(len(frames)) if frame not in ENEMY_SCORE_FRAMES], 'reason': ENEMY_SCORE_REASON}


# the sideways spring's poses in each run of 11, which read their own bank
SIDE_SPRING_FRAMES = read_original('tools/media/s3k_assets.py', 'SIDE_SPRING_FRAMES', list)


# the art each common kind's frame reads: springs load their pose banks at offsets, w/ the diagonal spring in its own file;
# the upright spikes sit eight tiles into the shared art
def common_frame_art(kind, frame, art):
    if kind == 'spring':
        base = frame % 11
        if base in SIDE_SPRING_FRAMES:
            return art[1024:]
        if base >= 7:
            return decompress('General/Sprites/Level Misc/Diagonal Spring.nem')
        return art[512:]
    if kind == 'spikes':
        return art[256:] if frame < 4 else art
    return art


# specs are (kind, art source, mapping source, palette line, art byte offset); frame_art(kind, frame, art) picks a frame's art.
# variants & sets are emit_object's. returns the frames whose mapping reads past the art, which the zone filters or rejects
def render_object_specs(specs, pals, frame_art=common_frame_art, variants=('dry', 'wet'), sets=()):
    failures = []
    for kind, art_source, mapping_source, palette, offset in specs:
        art = decompress(art_source)[offset or 0:]
        frames, _ = mapping_frames(mapping_source)
        # the monitor icons index past the monitor art into the life icon, loaded at tile $310
        if kind == 'monitor':
            assert len(art) <= 25088, len(art)
            art = art + bytes(25088 - len(art)) + decompress('General/Sprites/HUD Icon/Sonic Life Icon.nem')
        recorded = {} if offset is None else {'artByteOffset': offset}
        for frame, pieces in enumerate(frames):
            try:
                width, height, pixels, pivot = render_mapping(frame_art(kind, frame, art), pieces, palette)
            except ValueError as error:
                failures.append({'kind': kind, 'frame': frame, 'reason': str(error)})
                continue
            emit_object_variants(f'{kind}-{frame}', width, height, pixels, pals, pivot, variants, sets, kind, frame, sourceArt=art_source, sourceMapping=mapping_source, **recorded)
    return failures


# rotate the palette indices first..first + count - 1 by phase
def palette_cycle(pixels, phase, first, count):
    table = bytes(first + (value - first + phase) % count if first <= value < first + count else value for value in range(256))
    return pixels.translate(table)


def indexed_pixels(item):
    data = (PROJECT / item['path']).read_bytes()
    offset, packed = 8, bytearray()
    while offset < len(data):
        count = int.from_bytes(data[offset:offset + 4], 'big')
        if data[offset + 4:offset + 8] == b'IDAT':
            packed.extend(data[offset + 8:offset + 8 + count])
        offset += count + 12
    raw = zlib.decompress(packed)
    stride = item['width'] + 1
    assert all(raw[y * stride] == 0 for y in range(item['height']))
    return b''.join(raw[y * stride + 1:(y + 1) * stride] for y in range(item['height']))


# decode through a temporary file so an unchanged wav is never rewritten; bitexact drops the muxer's encoder tag
# (LIST/INFO ISFT "Lavf..."), so the bytes follow the pcm & source tags, not ffmpeg's version. an mp3's pcm (mp3_pcm) is
# remuxed w/ the mp3's tags, so its wav holds the same chunks a one-step decode writes
def ffmpeg_wav(original, out, trim):
    temporary = out.with_name(out.name + '.tmp.wav')
    tail = ['-ar', '44100', '-ac', '2', '-c:a', 'pcm_s16le', '-fflags', '+bitexact', '-flags:a', '+bitexact', str(temporary)]
    if original.suffix == '.mp3':
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', '44100', '-ac', '2', '-i', 'pipe:0', '-i', str(original), '-map', '0:a', '-map_metadata', '1', *tail], input=mp3_pcm(original, trim), check=True)
    else:
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(original), '-af', trim, *tail], check=True)
    write_atomic(out, temporary.read_bytes())
    temporary.unlink()


# * an mp3's trimmed stereo s16 samples, the same bytes on any host: ffmpeg's fixed-point `mp3` decoder w/ -cpuflags 0
#   synthesises in integer c, unlike mp3float; why & the mono fix: tools/NOTES.md#mp3_pcm
def mp3_pcm(original, trim):
    decoded = subprocess.run(['ffmpeg', '-v', 'error', '-cpuflags', '0', '-c:a', 'mp3', '-i', str(original), '-af', trim, '-ar', '44100', '-ac', '2', '-f', 's16le', '-c:a', 'pcm_s16le', 'pipe:1'], check=True, capture_output=True).stdout
    samples = array.array('h', decoded)
    if sys.byteorder == 'big':
        samples.byteswap()
    left = samples[0::2]
    if all(-1 <= a - b <= 1 for a, b in zip(left, samples[1::2])):
        samples[1::2] = left
    if sys.byteorder == 'big':
        samples.byteswap()
    return samples.tobytes()


# music-rom.json, the rom music's provenance: the rom, core & options, and each piece's render span & pcm hash
@functools.cache
def rom_music(directory=None):
    return json.loads(((directory or MUSIC_ROM) / 'music-rom.json').read_text())


def rom_music_song(doc, name, ident, kind):
    """Resolve one lock-on recording by both its catalog name and sound test id."""
    if doc['rom']['skdisasmCommit'] != COMMIT:
        raise ValueError('Music catalog references a different skdisasm revision')
    songs = [song for song in doc['songs'] if song['name'].lower() == name
             or song['songId'].lower().removeprefix('$') == ident]
    if (len(songs) != 1 or songs[0]['name'] != name or songs[0]['kind'] != kind
            or songs[0]['songId'].lower() != '$' + ident):
        raise ValueError(f'Missing or unmatched {kind} recording for {name} in music-rom.json')
    return songs[0]


def rom_music_piece(name, directory=None):
    doc = rom_music() if directory is None or directory == MUSIC_ROM else rom_music(directory)
    pieces = [piece for piece in doc['pieces'] if piece['name'] == name]
    if name in ('knuckles', 'knuckles-intro'):
        song = rom_music_song(doc, 'knuckles', '1f', 'loop')
        part = 'intro' if name.endswith('-intro') else 'loop'
        if (len(pieces) != 1 or pieces[0]['songId'] != song['songId'] or pieces[0]['part'] != part
                or pieces[0]['label'] != song['label'] or song['label'] != 'mus_Knuckles'):
            raise ValueError(f'Conflicting story recording for {name}')
    assert len(pieces) == 1, name
    return pieces[0]


# * a piece's stereo s16 samples, verified against the pcm hash its render recorded: flac decodes bit-exactly anywhere
def rom_music_pcm(piece):
    flac = MUSIC_ROM / piece['path']
    assert sha(flac.read_bytes()) == piece['flacSha256'], piece['name']
    pcm = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(flac), '-f', 's16le', '-c:a', 'pcm_s16le', 'pipe:1'], check=True, capture_output=True).stdout
    assert sha(pcm) == piece['pcmSha256'] and len(pcm) == piece['sampleCount'] * 4, piece['name']
    return pcm


def wav_pcm(path):
    with wave.open(str(path), 'rb') as audio:
        return audio.readframes(audio.getnframes())


def write_music_wav(out, pcm):
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(44100)
        audio.writeframes(pcm)
    write_atomic(out, buffer.getvalue())


# a rom music piece as the zone's or engine's wav (a plain riff: fmt & data only) and its sound record. the piece is
# already cut: an intro or a once track plays through; a loop piece is one whole driver pass from its own loop start
def rom_music_record(name, out):
    piece = rom_music_piece(name)
    write_music_wav(out, rom_music_pcm(piece))
    looping = piece['part'] == 'loop'
    span = f"render samples {piece['renderStartSample']}..{piece['renderEndSample']}"
    metadata = {'loop': looping, 'loopStartSample': 0 if looping else None, 'loopEndSample': piece['sampleCount'] if looping else None, 'songId': piece['songId'], 'songLabel': piece['label'], 'part': piece['part'], 'renderStartSample': piece['renderStartSample'], 'renderEndSample': piece['renderEndSample'], 'sourceProvenance': rel(MUSIC_ROM / 'music-rom.json'), 'transformation': f"FLAC decode of the lossless lock-on ROM render (Genesis Plus GX, Nuked YM2612, no filter); {piece['part']} {span}; stereo 44100 Hz"}
    return sound_record(name, out, MUSIC_ROM / piece['path'], metadata)


# * cut points hold for one decode only, so another mp3 or a decoder that gives other samples stops here
@functools.cache
def recording_pcm(original, digest, pcm_digest):
    if sha(original.read_bytes()) != digest:
        raise ValueError(f'{rel(original)} is not the recording its cut points were measured on')
    pcm = mp3_pcm(original, 'anull')
    if sha(pcm) != pcm_digest:
        raise ValueError(f'{rel(original)} decodes to other samples here, so its cut points do not hold')
    return pcm


class RecordingCut(TypedDict):
    """One piece of an mp3 recording, in stereo sample frames of its whole decode."""

    title: str
    sha256: str
    pcmSha256: str
    songId: str
    songLabel: str
    # intro (plays once) or loop (repeats whole)
    part: str
    start: int
    end: int


# music cut from an existing mp3 recording rather than the rom render. recordingPcmSha256 marks such a record, so its
# provenance names the mp3 & refresh_records cuts it again
def recorded_music_record(name, out, original, cut: RecordingCut):
    start, end, looping = cut['start'], cut['end'], cut['part'] == 'loop'
    pcm = recording_pcm(original, cut['sha256'], cut['pcmSha256'])
    if not 0 <= start < end <= len(pcm) // 4:
        raise ValueError(f'{name} is cut outside {rel(original)}')
    write_music_wav(out, pcm[start * 4:end * 4])
    return sound_record(name, out, original, {
        'loop': looping, 'loopStartSample': 0 if looping else None, 'loopEndSample': end - start if looping else None,
        'songId': cut['songId'], 'songLabel': cut['songLabel'], 'part': cut['part'], 'recordingTitle': cut['title'],
        'recordingStartSample': start, 'recordingEndSample': end, 'recordingPcmSha256': cut['pcmSha256'],
        'transformation': f"MP3 recording decoded to stereo 44100 Hz; {cut['part']} samples {start}..{end}; level unchanged",
    })


def check_recorded_music(record):
    pcm = recording_pcm(PROJECT / record['sourcePath'], record['sourceSha256'], record['recordingPcmSha256'])
    start, end = record['recordingStartSample'], record['recordingEndSample']
    assert wav_pcm(PROJECT / record['path']) == pcm[start * 4:end * 4], record['name']
    assert record['loopEndSample'] == (record['sampleCount'] if record['part'] == 'loop' else None), record['name']


# the mp3 recordings behind these sound records, or nothing for a zone whose music is all rom renders
def recording_provenance(sounds):
    recordings = {}
    for sound in (sound for sound in sounds if 'recordingPcmSha256' in sound):
        entry = recordings.setdefault(sound['sourcePath'], {
            'path': sound['sourcePath'], 'title': sound['recordingTitle'], 'sha256': sound['sourceSha256'],
            'bytes': (PROJECT / sound['sourcePath']).stat().st_size, 'decodedPcmSha256': sound['recordingPcmSha256'],
            'origin': "MP3 from the project owner's music library; not a ROM render", 'pieces': []})
        entry['pieces'].append({'name': sound['name'], 'startSample': sound['recordingStartSample'],
                                'endSample': sound['recordingEndSample']})
    return {'musicRecordings': list(recordings.values())} if recordings else {}


# the rom music's provenance summary a catalog or PROVENANCE.json records
def rom_music_provenance():
    doc = rom_music()
    return {'path': rel(MUSIC_ROM / 'music-rom.json'), 'sha256': sha((MUSIC_ROM / 'music-rom.json').read_bytes()), 'game': doc['game'], 'rom': doc['rom'], 'core': doc['core'], 'harness': doc['harness']}


def sound_record(name, path, original, metadata):
    with wave.open(str(path), 'rb') as audio:
        rate, count, channels = audio.getframerate(), audio.getnframes(), audio.getnchannels()
    data = path.read_bytes()
    return {'name': name, 'path': rel(path), 'sha256': sha(data), 'bytes': len(data), 'sampleRate': rate, 'sampleCount': count, 'channels': channels, 'durationSeconds': count / rate, 'sourcePath': rel(original), 'sourceSha256': sha(original.read_bytes()), **metadata}


# a vgm header's total samples (0x18) and loop samples (0x20); the loop starts at total - loop
def vgm_loop(header):
    return struct.unpack_from('<I', header, 0x18)[0], struct.unpack_from('<I', header, 0x20)[0]


# a number or a difference of numbers; a leading - negates the first term
def asm_number(token):
    token = token.strip()
    sign = -1 if token.startswith('-') else 1
    first, *rest = token.lstrip('-').split('-')
    return sign * int(first.replace('$', '0x'), 0) - sum(int(part.replace('$', '0x'), 0) for part in rest)


# the dc.w / dc.b values listed under an s3.asm label
def asm_table(label):
    values = []
    for line in source('s3.asm').decode().split('\n' + label + ':', 1)[1].splitlines():
        if 'dc.' not in line:
            if values:
                return values
            continue
        values.extend(asm_number(token) for token in line.split('dc.', 1)[1][2:].split(';', 1)[0].split(','))
    return values


def output_count(catalog):
    return sum(len(catalog[k]) for k in ['terrain', 'background', 'objects', 'sounds'])


# path & hash of each extra owner file of the zone's intake
def owner_records(owners):
    return [{'path': rel(path), 'sha256': sha(Path(path).read_bytes())} for path in owners]


# the tools the media bytes depend on: ffmpeg's decode for the wavs, the interpreter & its zlib for the png streams
def tool_versions():
    ffmpeg = subprocess.run(['ffmpeg', '-version'], check=True, capture_output=True, text=True).stdout.split('\n')[0]
    return {'ffmpeg': ffmpeg, 'python': sys.version, 'zlib': zlib.ZLIB_RUNTIME_VERSION}


# the pinned release's hash of each private file, or nothing in a checkout that never restored one
def pinned_hashes():
    digest = json.loads((PROJECT / 'assets.lock.json').read_bytes())['manifest']
    path = PROJECT / f'cache/assets/{digest}.json'
    if not digest or not path.is_file():
        return {}
    payload = path.read_bytes()
    if sha(payload) != digest:
        raise ValueError(f'{rel(path)} is damaged; move it aside and restore again')
    return {name: record[1] for group in json.loads(payload)['entries'].values() for name, record in group.items()}


# check the sonic 3 effects behind these sound records against the pinned release, then name the original archive or,
# without it, the extracted files
def sfx_provenance(sounds):
    rips = sorted({PROJECT / sound['sourcePath'] for sound in sounds if (PROJECT / sound['sourcePath']).is_relative_to(SFX)})
    if not rips:
        raise ValueError('no Sonic 3 effect among the sounds to record')
    pinned, extracted = pinned_hashes(), []
    for path in rips:
        payload = path.read_bytes()
        if pinned.get(rel(path), sha(payload)) != sha(payload):
            raise ValueError(f'{rel(path)} differs from the pinned release. Set your own edit aside before preparing media')
        extracted.append({'path': rel(path), 'sha256': sha(payload), 'bytes': len(payload)})
    archive = REF / 'sonic3-sfx-mr-lange-396157.zip'
    credits = REF / 'sonic3-sfx/Sonic Sounds Complete Readme.txt'
    record = {'page': 'https://sounds.spriters-resource.com/sega_genesis/sonicth3/asset/396157/page-1/', 'ripper': 'Mr Lange', 'originalArchive': rel(archive)}
    if archive.is_file():
        return record | {'sha256': sha(archive.read_bytes()), 'embeddedCredits': rel(credits)}
    # the original container's recorded digest is historical; only the extracted inputs below are reverified
    return record | {'embeddedCredits': rel(credits), 'embeddedCreditsSha256': sha(credits.read_bytes()), 'archiveAvailable': False, 'expectedArchiveSha256': SFX_ARCHIVE_SHA256, 'archiveVerification': 'unavailable; historical archive digest not reverified', 'extractedSources': extracted, 'extractedSourcesVerified': all(entry['path'] in pinned for entry in extracted)}


# whether a private sprite curation file still holds the bytes a tool's crop boxes came from. None, unchecked, takes the
# flag: the curation sits beside the main checkout, & other machines lack it
def curation_matches(path, digest):
    if path.is_file():
        return sha(path.read_bytes()) == digest
    if WITHOUT_CURATION not in sys.argv:
        raise SystemExit(f"{path} is missing, so the crop boxes can't be checked. Pass {WITHOUT_CURATION} to go on anyway")
    print('Curation not checked:', path)
    return None


# the zone's media catalog file: media-catalog.json, or media-catalog.json.gz once the zone keeps it gzipped (angel
# island's json passed github's 100 MB file limit); a gzipped catalog holds the same indented json
def catalog_file():
    packed = ZONE / 'media-catalog.json.gz'
    return packed if packed.is_file() else ZONE / 'media-catalog.json'


def read_catalog():
    path = catalog_file()
    payload = path.read_bytes()
    return json.loads(gzip.decompress(payload) if path.suffix == '.gz' else payload)


# PROVENANCE.json beside the catalog: the zone names its stage & transformations; the zone's intake owns the catalog,
# & owners lists the further files its passes live in (recorded only when given, so a one-file intake's record holds)
def provenance(stage, transformations, owners=()):
    owner, catalog = ZONE / 'intake/intake.py', catalog_file()
    maps = map_catalogs()
    if any(record.get('kind') == 'super-tails-bird' for record in CATALOG['objects']):
        transformations = [*transformations, 'Super Tails birds use the first two mapped flight frames and '
                           'SonicAndTails palette line 0. Death Egg also stores their vertical reflections.']
    sounds = [sound for group in maps for sound in group['sounds']]
    counts = {f'act{act}OutputCount': output_count(group) for act, group in enumerate(maps[1:], 2)}
    doc = {'schemaVersion': 1, 'game': 'Sonic the Hedgehog 3 (Sega Genesis, 1994)', 'stage': stage, 'repository': 'https://github.com/sonicretro/skdisasm', 'commit': COMMIT, 'copyright': 'Original game artwork and audio: SEGA / Sonic Team / Sega Technical Institute.', 'disassemblyAttribution': 'Sonic Retro skdisasm contributors; source repository README retained.', 'transformations': transformations, 'sources': list(SOURCES.values()), 'audio': {'sfx': sfx_provenance(sounds), 'music': json.loads((REF / 'music-downloads.json').read_text()), 'musicRom': rom_music_provenance(), **recording_provenance(sounds), 'note': 'VGM GD3 per-track composer fields are preserved as source metadata and are not asserted as verified authorship.'}, 'catalog': {'path': rel(catalog), 'sha256': sha(catalog.read_bytes())}, 'sourceOwner': {'path': rel(owner), 'sha256': sha(owner.read_bytes())}, **({'sourceOwnerModules': owner_records(owners)} if owners else {}), 'outputCount': output_count(CATALOG), **counts, 'toolVersions': tool_versions()}
    (ZONE / 'PROVENANCE.json').write_text(json.dumps(doc, indent=2) + '\n')


def _check_refresh_audio():
    zones = json.loads((PROJECT / 'engine/maps.json').read_bytes())['zones']
    if any(zone['id'] == ZONE.name and zone['issuer'] >= 6 for zone in zones):
        audio = load_module(PROJECT / 'tools/media/prepare-engine-assets.py')
        audio.check_sk_refresh(map_catalogs())


# refresh metadata through its owner without regenerating preserved terrain pixels; a rom music track must hold its
# music-rom.json piece & a recorded one its mp3's cut; vgms maps a looped mp3 track's name to its VGM file under
# sonic3-vgm/, whose one-loop sample count the track must hold
def refresh_records(vgms):
    global CATALOG
    CATALOG = read_catalog()
    _check_refresh_audio()
    prior = json.loads((ZONE / 'PROVENANCE.json').read_text())
    if prior['commit'] != COMMIT:
        raise ValueError(f'cannot refresh native sources recorded at {prior["commit"]}')
    for record in prior['sources']:
        relative = PurePosixPath(record['path']).relative_to(rel(SOURCE_PATH)).as_posix()
        source(relative)
        if record['sha256'] != SOURCES[relative]['sha256']:
            raise ValueError(f'{relative}: native bytes differ from the prior receipt')
        SOURCES[relative] = {**record, **SOURCES[relative]}
    maps = map_catalogs()
    for record in [record for group in maps for section in ['terrain', 'background', 'objects'] for record in group[section]]:
        payload = (PROJECT / record['path']).read_bytes()
        assert sha(payload) == record['sha256'] and len(payload) == record['bytes'], record['name']
        # a composed record (angel island's) lists several source files in one field
        for field in ['sourceArt', 'sourceMapping', 'sourcePalette', 'sourceDplc']:
            value = record.get(field)
            for relative in [value] if isinstance(value, str) else value or []:
                if (SOURCE / relative).is_file():
                    source(relative)
    for record in (record for group in maps for record in group['sounds']):
        payload, original = (PROJECT / record['path']).read_bytes(), (PROJECT / record['sourcePath']).read_bytes()
        assert sha(payload) == record['sha256'] and len(payload) == record['bytes'], record['name']
        assert sha(original) == record['sourceSha256'], record['name']
        with wave.open(str(PROJECT / record['path']), 'rb') as audio:
            assert (audio.getframerate(), audio.getnframes(), audio.getnchannels()) == (record['sampleRate'], record['sampleCount'], record['channels']), record['name']
        source_file = PROJECT / record['sourcePath']
        if source_file.parent in (MUSIC_ROM, REF / 'music-rom'):
            # * a rom music track holds its piece's samples exactly; a loop piece's loop is the whole file
            piece = rom_music_piece(record['name'], source_file.parent)
            assert source_file.name == piece['path'] and record['sourceSha256'] == piece['flacSha256'], record['name']
            assert record['sourceProvenance'] == rel(source_file.parent / 'music-rom.json'), record['name']
            assert record['sampleCount'] == piece['sampleCount'] and sha(wav_pcm(PROJECT / record['path'])) == piece['pcmSha256'], record['name']
            assert record['loopEndSample'] == (record['sampleCount'] if piece['part'] == 'loop' else None), record['name']
        elif 'recordingPcmSha256' in record:
            check_recorded_music(record)
        elif record['name'] in vgms:
            vgm = VGM / vgms[record['name']]
            header = vgm.read_bytes()
            total, loop = vgm_loop(header)
            assert total == loop == record['sampleCount'] == record['loopEndSample'], record['name']
            record.update(sourceVgmPath=rel(vgm), sourceVgmSha256=sha(header))
        elif 'sourceVgmPath' in record:
            assert sha((PROJECT / record['sourceVgmPath']).read_bytes()) == record['sourceVgmSha256'], record['name']
            assert record['sampleCount'] == record['sourceEndSample'] - record['sourceStartSample'], record['name']
        else:
            assert payload == original, record['name']


def _prepare_birds():
    zones = json.loads((PROJECT / 'engine/maps.json').read_bytes())['zones']
    zone = next((item for item in zones if item['id'] == ZONE.name), None)
    if not zone or zone['issuer'] < 6 or not any(2 in row['modes'] for row in zone['maps']):
        return
    art_path = 'General/Sprites/Tails/Art/Super Tails birds.kosm'
    mapping = 'General/Sprites/Tails/Map - Super Tails birds.asm'
    art = decompress(art_path)
    palette = genesis_rgb(source(SONIC_PALETTE)[:32])
    frames, _ = mapping_frames(mapping)
    objects = CATALOG['objects']
    objects[:] = [record for record in objects if record.get('kind') != 'super-tails-bird']
    for frame in range(4 if ZONE.name == 'death-egg' else 2):
        width, height, pixels, pivot = render_mapping(art, frames[frame % 2])
        if frame >= 2:
            pixels = flip(pixels, width, height, False, True)
            pivot = {**pivot, 'y': height - pivot['y']}
        emit('objects', f'super-tails-bird-{frame}', width, height, pixels, palette, pivot,
             kind='super-tails-bird', frame=frame, wet=False, sourceArt=art_path,
             sourceMapping=mapping, sourcePalette=SONIC_PALETTE, sourceFrame=frame % 2)


# a gzipped catalog is rewritten only when its json changes (mtime 0 keeps the bytes reproducible), so another zlib's
# output never churns an unchanged catalog
def save_catalog():
    _prepare_birds()
    path, payload = catalog_file(), (json.dumps(CATALOG, indent=2) + '\n').encode()
    if path.suffix != '.gz':
        write_atomic(path, payload)
    elif not path.is_file() or gzip.decompress(path.read_bytes()) != payload:
        write_atomic(path, gzip.compress(payload, compresslevel=9, mtime=0))


# the terrain contract in both acts: cell records in their 32 px cell pivoted at its centre, intro twins on their cell's
# box, every cellTable entry naming cells of its variant's water state (animated: one box, positive timeline summing to
# its period), every cell reached; & no unnamed file under a section the intake writes (a stale file fails)
def validate_terrain():
    paths = {shot['path'] for shot in CATALOG.get('menuShots', [])}
    for group in map_catalogs():
        paths.update(record['path'] for section in ['terrain', 'background', 'objects', 'sounds'] for record in group[section])
        records = {record['name']: record for record in group['terrain']}
        reached = collections.Counter()
        for record in group['terrain']:
            name, (left, top, right, bottom) = record['name'], crop_bounds(record)
            assert record['role'] == 'cell' and 'rgbaSha256' in record and record['wet'] in [False, True], name
            assert record['pivot'] == {'x': CELL // 2 - left, 'y': CELL // 2 - top} and 0 <= left < right <= CELL and 0 <= top < bottom <= CELL, name
            for variant in record.get('paletteVariants', {}).values():
                assert records[variant]['paletteVariant'] and all(records[variant][field] == record[field] for field in ['role', 'wet', 'crop', 'pivot', 'width', 'height']), (name, variant)
                reached[variant] += 1
        tables = [group['cellTable'], *group.get('cellSets', [])]
        for table, (chunk_id, passes) in ((table, item) for table in tables for item in table['chunks'].items()):
            assert passes and set(passes) <= {'low', 'high'}, chunk_id
            for priority, rows in passes.items():
                assert rows and set(rows) <= set(table['variants']), (chunk_id, priority)
                for label, row in rows.items():
                    assert len(row) == table['cellsPerChunk'] and any(row), (chunk_id, priority, label)
                    # a patched cell's base & patches are each checked as a cell entry of their own
                    parts = [part for entry in row for part in ([entry] if not isinstance(entry, dict) or 'patches' not in entry else [entry['base'], *entry['patches']])]
                    for entry in parts:
                        if entry is None:
                            continue
                        frames = [entry] if isinstance(entry, str) else entry['animation']['frames']
                        if not isinstance(entry, str):
                            animation = entry['animation']
                            assert entry['bank'] and len(set(frames)) > 1 and len(frames) == len(animation['durationsTicks']) and all(tick > 0 for tick in animation['durationsTicks']) and sum(animation['durationsTicks']) == animation['periodTicks'], (chunk_id, priority, label, entry)
                        for frame in frames:
                            cell = records[frame]
                            assert not cell.get('paletteVariant') and cell['wet'] == (label == 'wet'), (chunk_id, priority, label, frame)
                            assert all(cell[field] == records[frames[0]][field] for field in ['crop', 'width', 'height']), (chunk_id, priority, label, frame)
                            reached[frame] += 1
        assert all(reached[name] for name in records), 'a cell record is reached from no cellTable entry'
    sections = ['terrain', 'background', 'objects', 'sounds'] + (['menu'] if 'menuShots' in CATALOG else [])
    stale = sorted(rel(path) for section in sections for path in (ZONE / 'assets' / section).rglob('*') if path.is_file() and rel(path) not in paths)
    assert not stale, f'{len(stale)} unreferenced media files, e.g. {stale[:3]}'


# keep the intake receipt tied to current files, without claiming playable acceptance; audit adds the zone's fidelity
# notes & owners the intake's further files, as provenance takes them
def validate_catalog(audit=None, owners=()):
    path = ZONE / 'media-validation.json'
    maps = map_catalogs()
    images = [record for group in maps for section in ('terrain', 'background', 'objects') for record in group[section]]
    sounds = [record for group in maps for record in group['sounds']]
    records = images + sounds
    names = {record['name'] for record in records}
    assert len(names) == len(records)
    for record in images:
        payload = (PROJECT / record['path']).read_bytes()
        assert payload[:8] == b'\x89PNG\r\n\x1a\n'
        assert struct.unpack('>II', payload[16:24]) == (record['width'], record['height']), record['name']
    for record in records:
        payload = (PROJECT / record['path']).read_bytes()
        assert sha(payload) == record['sha256'] and len(payload) == record['bytes'], record['name']
    for shot in CATALOG.get('menuShots', []):
        assert sha((PROJECT / shot['path']).read_bytes()) == shot['sha256'], shot['path']
    for record in sounds:
        with wave.open(str(PROJECT / record['path']), 'rb') as audio:
            assert (audio.getframerate(), audio.getnframes(), audio.getnchannels()) == (record['sampleRate'], record['sampleCount'], record['channels']), record['name']
    groups = [animation for group in maps for animation in group['animations'].get('objects', {}).values()]
    groups.extend(record['animation'] for record in images if 'animation' in record)
    for group in groups:
        for field in ['frames', 'baseFrames', 'handFrames', 'projectileFrames']:
            assert all(name in names for name in group.get(field, [])), group
        for field in ['bodyFrame', 'engineFrame', 'returnFrame']:
            assert field not in group or group[field] in names, group
        for frames in group.get('additionalFrames', {}).values():
            assert all(name in names for name in frames), group
        if 'durationsTicks' in group:
            assert len(group['frames']) == len(group['durationsTicks']) and all(tick > 0 for tick in group['durationsTicks']), group
        if 'periodTicks' in group:
            assert sum(group['durationsTicks']) == group['periodTicks'], group
    assert not any(group.get('objectIntakeGaps') for group in maps)
    validate_terrain()
    counts = {f'act{act}Counts': {section: len(group[section]) for section in ('terrain', 'background', 'objects', 'sounds')}
              for act, group in enumerate(maps[1:], 2)}
    receipt = dict(status='pass', assetCount=len(records), counts={section: len(CATALOG[section]) for section in ['terrain', 'background', 'objects', 'sounds']}, **counts, bytes=sum(record['bytes'] for record in records), decodedImageBytes=sum(record['width'] * record['height'] * 4 for record in images), requiredMappingGaps=CATALOG.get('objectIntakeGaps', []), hashesAndDimensionsVerified=True, animationReferencesAndTimingVerified=True, terrainContractVerified=True, catalogSha256=sha(catalog_file().read_bytes()))
    if audit:
        receipt['fidelityAudit'] = audit
    # no timestamp: an unchanged intake rerun leaves the committed receipt byte-identical, and git dates each change
    receipt['metadataRefresh'] = {'workflow': 'tools/media/prepare-assets.py --zone ' + ZONE.name + ': intake passes -> save_catalog -> provenance -> validate_catalog', 'catalogSha256': receipt['catalogSha256'], 'behaviorSourceSha256': CATALOG['animations'].get('behaviorSource', {}).get('sha256'), 'sourceOwnerSha256': sha((ZONE / 'intake/intake.py').read_bytes()), **({'sourceOwnerModules': owner_records(owners)} if owners else {}), 'nativeSourceCount': len(SOURCES), 'nativeSourceHashesVerified': all(sha((SOURCE / name).read_bytes()) == record['sha256'] for name, record in SOURCES.items()), 'mediaFilesRechecked': len(records), 'note': 'Current asset headers, file hashes, animation references and positive timing tables verified. Source/adaptation descriptions refreshed; this receipt does not establish native gameplay or cycle-exact behavior.'}
    path.write_text(json.dumps(receipt, indent=2) + '\n')
