# scratch_edition/sk/stored.py
# independent optical level-data sheets and checked record storage for scratch_edition/sk/records

from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import struct
from tempfile import TemporaryDirectory
import zlib

from scratch_edition import stored as base_stored
from scratch_edition.sk import ACTS, COMPILER_LIST_LIMIT, LIST_LIMIT, MAX_RECORD_BYTES, PROTOTYPE_ACTS

RECORDS_DIR = Path(__file__).resolve().parent / 'records'
_RECORD_FOLDERS = frozenset({'geometry', 'tables', 'commands'})

# * reuse the proven 2048x1024 4-bit optical sheet layout & codecs from scratch_edition/stored.py
SHEET_WIDTH = base_stored.SHEET_WIDTH
SHEET_HEIGHT = base_stored.SHEET_HEIGHT
TILE_COLUMNS = base_stored.TILE_COLUMNS
TILE_ROWS = base_stored.TILE_ROWS
TILE_WIDTH = base_stored.TILE_WIDTH
TILE_HEIGHT = base_stored.TILE_HEIGHT
TILE_ROW_BYTES = base_stored.TILE_ROW_BYTES
TILE_BYTES = base_stored.TILE_BYTES
SHEET_BYTES = base_stored.SHEET_BYTES
PALETTE = base_stored.PALETTE
PACK_ALPHABET = base_stored.PACK_ALPHABET
PACK_BASE = base_stored.PACK_BASE
TEXT_LIMIT = base_stored.TEXT_LIMIT
PACK_TABLES = base_stored.PACK_TABLES
Sheet = base_stored.Sheet
StoredRecord = base_stored.StoredRecord
encode_sheet = base_stored.encode_sheet
decode_sheet = base_stored.decode_sheet
encoding_change = base_stored.encoding_change

# exact line grammar enforced by tools/assets/catalog.py on quarantined command text files
COMMAND_LINE = re.compile(r'@[0-9]+|[0-9]+ (?:-?[0-9]+(?:\.[0-9]+)?|"[ ./0-9A-Za-z_-]{0,64}")')
# passive JSON keys forbidden by tools/assets/catalog.py inside private records
QUARANTINED_KEYS = frozenset({'opcode', 'opcodes', 'commands', 'program', 'executable', 'sourceCode'})
# text flags stored in pack_text_flags: 0=scaled int/binfrac, 1=string table, 2=numeric string via table+0
FLAG_NUMBER = 0
FLAG_TEXT = 1
FLAG_FLOAT_TEXT = 2
# byte-probe mask geometry: 4x2 RGBA bitmap at resolution 2 (left 2x2 red #ff0000, right 2x2 green #00ff00)
PROBE_NAME = 'level probe'


@dataclass(frozen=True)
class SkGeometryPack:
    """Packed geometry & shared field records plus their shared stream directory."""

    acts: tuple[str, ...]
    records: tuple[bytes, ...]
    record_keys: tuple[str, ...]
    tables: dict[str, list[int]]
    strings: list[str]
    field_names: list[str]


def make_probe_png() -> bytes:
    """Build the self-contained 4x2 RGBA optical byte-probe mask PNG (left red, right green)."""
    row = bytes((255, 0, 0, 255) * 2 + (0, 255, 0, 255) * 2)
    scanlines = b'\0' + row + b'\0' + row
    header = struct.pack('>IIBBBBB', 4, 2, 8, 6, 0, 0, 0)
    chunk = base_stored._png_chunk
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(scanlines, 9)) + chunk(b'IEND', b''))


def probe_costume() -> tuple[dict, bytes]:
    """Return the Level byte probe costume record and its PNG bytes."""
    png = make_probe_png()
    md5 = hashlib.md5(png, usedforsecurity=False).hexdigest()
    record = {
        'name': PROBE_NAME, 'dataFormat': 'png', 'assetId': md5, 'md5ext': f'{md5}.png',
        'rotationCenterX': 1, 'rotationCenterY': 1, 'bitmapResolution': 2,
    }
    return record, png


def _read_json(records_dir: Path, relative: str):
    return json.loads((records_dir / relative).read_text(encoding='utf-8'))


def _directory_source(records_dir: Path) -> dict:
    return _read_json(records_dir, 'directory.json')


def _command_lines(records_dir: Path, relative: str) -> list[str]:
    text = (records_dir / relative).read_text(encoding='utf-8')
    return text.splitlines() if text else []


def _format_command_line(op: int, operand: object) -> str:
    if isinstance(operand, bool):
        operand = int(operand)
    if isinstance(operand, str):
        line = f'{op} {json.dumps(operand, ensure_ascii=True)}'
    elif isinstance(operand, int):
        line = f'{op} {operand}'
    elif isinstance(operand, float):
        text = repr(operand)
        if 'e' in text or 'E' in text:
            raise ValueError(f'Exponent operand outside the catalog grammar: {operand}')
        line = f'{op} {text}'
    else:
        raise ValueError(f'Unsupported command operand type: {type(operand).__name__}')
    if not COMMAND_LINE.fullmatch(line):
        raise ValueError(f'Command line violates catalog grammar: {line!r}')
    return line


def _dictionary(records_dir: Path) -> tuple[list[tuple[int, object]], dict[tuple, int]]:
    entries = [base_stored._dictionary_entry(line) for line in _command_lines(records_dir, 'commands/dictionary.txt')]
    index: dict[tuple, int] = {}
    for number, entry in enumerate(entries, 1):
        key = base_stored._entry_key(*entry)
        if index.setdefault(key, number) != number:
            raise ValueError(f'SK command dictionary entry {number} repeats an earlier entry')
    return entries, index


def _command_index(records_dir: Path, line: str, index: dict[tuple, int]) -> int:
    key = base_stored._entry_key(*base_stored._dictionary_entry(line))
    if key not in index:
        raise ValueError(f'SK command {line!r} is missing from commands/dictionary.txt')
    return index[key]


def _table_pages(columns):
    """Encode independently decodable slices with fixed column positions on every page."""
    rows = [''] * len(columns)
    for index, values in enumerate(columns):
        if len(values) > LIST_LIMIT:
            raise ValueError('Optical table exceeds Scratch list capacity')
        start = 0
        while start < len(values):
            count = min(16_384, len(values) - start)
            row = base_stored._encode_values(values[start:start + count])
            while len(row) + len(rows) > MAX_RECORD_BYTES:
                count //= 2
                row = base_stored._encode_values(values[start:start + count])
            if rows[index] or sum(map(len, rows)) + len(rows) + len(row) > MAX_RECORD_BYTES:
                yield base_stored._printable_rows(rows)
                rows = [''] * len(columns)
            rows[index] = row
            start += count
    yield base_stored._printable_rows(rows)


@lru_cache(maxsize=64)
def _index_page(indices):
    return base_stored._printable_rows([base_stored._encode_indices(list(indices))])


def _command_pages(records_dir, acts):
    entries, index = _dictionary(records_dir)
    if len(entries) > base_stored.INDEX_LIMIT:
        raise ValueError('Dictionary exceeds optical index capacity')
    lookups = _read_json(records_dir, 'commands/lookups.json')['lookups']
    if lookups != {'data': [], 'tables': []}:
        raise ValueError('SK bytecode has no lookup opcode')
    columns = [[op for op, _ in entries], [operand for _, operand in entries]]
    for data in _table_pages(columns):
        yield 'command archive', None, 0, 0, data

    address = 1
    for key in (None, *acts):
        stem = 'program' if key is None else 'act-' + key.replace('/', '-')
        lines = _command_lines(records_dir, f'commands/{stem}.txt')
        if key is not None:
            if len(lines) < 2 or lines.pop(0) != f'@{address}':
                raise ValueError(f'Non-contiguous command page for {key}')
        indices = [_command_index(records_dir, line, index) for line in lines]
        for offset in range(0, len(indices), 8192):
            page = indices[offset:offset + 8192]
            data = _index_page(tuple(page))
            yield 'act commands' if key else 'shared commands', key, address, len(page), data
            address += len(page)
    if address - 1 > COMPILER_LIST_LIMIT:
        raise ValueError('Program exceeds compiler list capacity')


def _field_stream(values: list) -> tuple[int, int, tuple]:
    """Classify a field list into (scale, text_flag, encoded_values) for base-255 LZ packing."""
    if not values:
        return 1, FLAG_NUMBER, ()
    if all(isinstance(v, str) for v in values):
        return 1, FLAG_TEXT, tuple(values)
    if all(type(v) in (int, float) for v in values):
        ratios = [v.as_integer_ratio()[1] for v in values if type(v) is float]
        scale = max(ratios, default=1)
        if scale <= 1024 and (scale & (scale - 1)) == 0:
            ints = tuple(int(round(v * scale)) for v in values)
            if all(i / scale == v for i, v in zip(ints, values, strict=True)):
                return scale, FLAG_NUMBER, ints
        # non-binary float (e.g. 0.1): store exact decimal text and cast back via + 0 on decode
        return 1, FLAG_FLOAT_TEXT, tuple(str(v) if type(v) is int else repr(v) for v in values)
    raise ValueError('Mixed-type lists must stay inline rather than entering geometry records')


class _SkGeometryPacker:
    """Pack named field records into base-255 LZ streams with a shared string & field directory."""

    def __init__(self, field_names: list[str]):
        self.field_names = field_names
        self.strings: dict[str, int] = {}
        self.known: dict[tuple, int] = {}
        self.streams: list[tuple[int, int, int, int, int]] = []
        self.data: list[bytes] = []
        self.tables: dict[str, list[int]] = {name: [] for name in PACK_TABLES}

    def store(self, values: list) -> int:
        scale, text_flag, raw = _field_stream(values)
        if text_flag in (FLAG_TEXT, FLAG_FLOAT_TEXT):
            for text in raw:
                if len(text) > TEXT_LIMIT or not all(32 <= ord(ch) < 127 for ch in text):
                    raise ValueError(f'Pack string cannot be encoded in printable archive: {text[:24]!r}')
            ints = tuple(self.strings.setdefault(v, len(self.strings) + 1) for v in raw)
        else:
            ints = raw
        key = (scale, text_flag, ints)
        if key not in self.known:
            low, width, data, _ = base_stored._encode_level_stream(ints, 255)
            self.streams.append((low, width, scale, text_flag, len(ints)))
            self.data.append(data)
            self.known[key] = len(self.streams)
        return self.known[key]

    def add_group(self, label: str, fields: dict[str, list]) -> bytes:
        decoded = sum(len(fields[name]) for name in self.field_names if name in fields)
        if decoded > LIST_LIMIT:
            raise ValueError(f'{label} decodes {decoded} values, over Scratch list limit {LIST_LIMIT}')
        record, placed = bytearray(), {}
        for name in self.field_names:
            if name not in fields:
                self.tables['pack field streams'].append(0)
                self.tables['pack field offsets'].append(0)
                continue
            number = self.store(fields[name])
            if number not in placed:
                placed[number] = len(record) + 1
                record.extend(self.data[number - 1])
            self.tables['pack field streams'].append(number)
            self.tables['pack field offsets'].append(placed[number])
        return bytes(record)


def geometry(records_dir: Path = RECORDS_DIR) -> SkGeometryPack:
    """Pack every geometry & shared-geometry record listed in directory.json."""
    directory_doc = _directory_source(records_dir)
    acts = tuple(directory_doc['acts'])
    geo_entries = [e for e in directory_doc['records'] if e['kind'] in ('geometry', 'shared geometry')]
    sources = [_read_json(records_dir, entry['source']) for entry in geo_entries]
    names = sorted({name for source in sources for name in source['fields']})
    packer = _SkGeometryPacker(names)
    packed_records = []
    record_keys = []
    for entry, source in zip(geo_entries, sources, strict=True):
        label = source.get('act') or source.get('group') or entry['source']
        packed_records.append(packer.add_group(label, source['fields']))
        record_keys.append(label)
    for column, name in enumerate(PACK_TABLES[2:]):
        packer.tables[name] = [stream[column] for stream in packer.streams]
    return SkGeometryPack(acts, tuple(packed_records), tuple(record_keys), packer.tables, list(packer.strings), names)


def _record_payloads(records_dir, pack):
    if pack.acts not in (ACTS, PROTOTYPE_ACTS):
        raise ValueError('Unexpected campaign map directory')
    order = tuple(dict.fromkeys(pack.record_keys))
    if order != (*pack.acts, 'tables/shared'):
        raise ValueError('Missing or reordered geometry groups')
    last = 0
    for key, data in zip(pack.record_keys, pack.records, strict=True):
        if order.index(key) < last:
            raise ValueError('Non-contiguous geometry group')
        last = order.index(key)
        shared = key == 'tables/shared'
        yield 'shared geometry' if shared else 'geometry', None if shared else key, 0, 0, data
    for data in _table_pages([*pack.tables.values(), pack.strings, pack.field_names]):
        yield 'table archive', None, 0, 0, data
    yield from _command_pages(records_dir, pack.acts)


def records(records_dir: Path = RECORDS_DIR) -> tuple[StoredRecord, ...]:
    """Resolve pages in directory order and validate each saved extent."""
    entries = _directory_source(records_dir)['records']
    payloads = _record_payloads(records_dir, geometry(records_dir))
    out, cursor = [], 0
    for number, (entry, page) in enumerate(zip(entries, payloads, strict=True), 1):
        kind, act, address, count, payload = page
        expected = (entry['kind'], entry.get('act'), entry.get('address', 0), entry.get('count', 0))
        if expected != (kind, act, address, count) or entry['id'] != number or len(payload) > MAX_RECORD_BYTES:
            raise ValueError(f'Invalid optical page {number}')
        out.append(StoredRecord(number, entry['kind'], cursor if payload else -number, payload))
        cursor += len(payload)
    return tuple(out)


def sheet_count(records_dir: Path = RECORDS_DIR) -> int:
    """Minimum number of 2048x1024 4-bit optical sheets required to hold all SK records."""
    end = max((r.start + r.size for r in records(records_dir) if r.payload), default=0)
    return max(1, (end + SHEET_BYTES - 1) // SHEET_BYTES)


def stored_bytes(records_dir: Path = RECORDS_DIR) -> bytes:
    """Concatenated raw sheet bank bytes across all SK optical sheets."""
    pages = records(records_dir)
    end = sum(page.size for page in pages)
    count = max(1, (end + SHEET_BYTES - 1) // SHEET_BYTES)
    data = bytearray(count * SHEET_BYTES)
    for record in pages:
        if record.payload:
            data[record.start:record.start + record.size] = record.payload
    return bytes(data)


def sheets(records_dir: Path = RECORDS_DIR) -> tuple[Sheet, ...]:
    """Encode every SK level-data sheet as a deterministic unfiltered 4-bit PNG."""
    data = stored_bytes(records_dir)
    count = len(data) // SHEET_BYTES
    out = []
    for index in range(count):
        name = f'level data {index + 1}'
        chunk = data[index * SHEET_BYTES:(index + 1) * SHEET_BYTES]
        png = encode_sheet(chunk)
        out.append(Sheet(name, hashlib.sha256(chunk).hexdigest(), hashlib.md5(png, usedforsecurity=False).hexdigest() + '.png', png))
    return tuple(out)


def costumes(records_dir: Path = RECORDS_DIR) -> list[dict]:
    """Costume entries for the SK Level data sheets sprite, in costume order."""
    return [
        {'name': sheet.name, 'dataFormat': 'png', 'assetId': sheet.md5ext.removesuffix('.png'),
         'md5ext': sheet.md5ext, 'rotationCenterX': 1, 'rotationCenterY': 1, 'bitmapResolution': 2}
        for sheet in sheets(records_dir)
    ]


def directory(records_dir: Path = RECORDS_DIR) -> dict[str, list]:
    """Initial values of the SK Simulation record directory lists."""
    pages = records(records_dir)
    entries = _directory_source(records_dir)['records']
    return {
        'record start directory': [r.start for r in pages],
        'record size directory': [r.size for r in pages],
        'record adler directory': [r.adler for r in pages],
        'record code starts': [entry.get('address', 0) for entry in entries],
        'record code counts': [entry.get('count', 0) for entry in entries],
        'record kinds': [entry['kind'] for entry in entries],
    }


def pack_acts(records_dir: Path = RECORDS_DIR) -> dict[str, list]:
    """Locate each internal map independently, including the second Sanctuary route."""
    doc = _directory_source(records_dir)
    acts = doc['acts']
    pages = records(records_dir)
    groups = [[pages[e['id'] - 1] for e in doc['records'] if e.get('act') == key and e['kind'] == 'geometry']
              for key in acts]
    commands = [[entry['id'] for entry in doc['records'] if entry.get('act') == key and entry['kind'] == 'act commands']
                for key in acts]
    zones = list(dict.fromkeys(key.split('/')[0] for key in acts))
    return {
        'pack acts': acts,
        'pack act starts': [group[0].start for group in groups],
        'pack act sizes': [sum(r.size for r in group) for group in groups],
        'pack first records': [group[0].id for group in groups],
        'pack record counts': [len(group) for group in groups],
        'pack command records': [ids[0] for ids in commands],
        'pack command counts': [len(ids) for ids in commands],
        'pack zones': zones,
    }


def _pieces(name, values):
    if len(values) > LIST_LIMIT:
        raise ValueError(f'{name} exceeds the Scratch list limit')
    # bound even an incompressible stream, including a field larger than one page
    for start in range(0, max(1, len(values)), 100_000):
        piece = values[start:start + 100_000]
        _, flag, raw = _field_stream(piece)
        if flag == FLAG_NUMBER:
            span = max(raw, default=0) - min(raw, default=0)
        else:
            span = LIST_LIMIT
        width = 0
        while span:
            span //= 255
            width += 1
        step = MAX_RECORD_BYTES // max(1, width)
        for i in range(0, max(1, len(piece)), step):
            yield piece[i:i + step], width


def _group_pages(fields):
    current, items, size = {}, 0, 0
    for name, values in sorted(fields.items()):
        for piece, width in _pieces(name, values):
            cost = len(piece) * width
            if name in current or items + len(piece) > LIST_LIMIT or size + cost > MAX_RECORD_BYTES:
                yield current
                current, items, size = {}, 0, 0
            current[name] = piece
            items += len(piece)
            size += cost
    yield current


def _check_passive_json(value) -> None:
    if isinstance(value, dict):
        if value.keys() & QUARANTINED_KEYS:
            raise ValueError(f'Record JSON contains quarantined keys: {sorted(value.keys() & QUARANTINED_KEYS)}')
        for item in value.values():
            _check_passive_json(item)
    elif isinstance(value, list):
        for item in value:
            _check_passive_json(item)


def _write_json(path: Path, payload: dict) -> None:
    _check_passive_json(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=True, separators=(',', ':')) + '\n', encoding='utf-8')


def _write_text(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(('\n'.join(lines) + '\n') if lines else '', encoding='utf-8')


def _write_commands(records_dir, acts, dictionary, program, lookups):
    folder = records_dir / 'commands'
    lines = [_format_command_line(*entry) for entry in dictionary]
    if not lines or not program or not 1 <= min(program) <= max(program) <= len(lines):
        raise ValueError('Missing or invalid SK command stream')
    pages = getattr(program, 'pages', {})
    if tuple(pages) != tuple(acts):
        raise ValueError('Each selected map needs its own compiled loader in campaign order')
    code = [lines[index - 1] for index in program]
    shared_end = min((pc - 1 for pc, _ in pages.values()), default=len(code))
    _write_text(folder / 'dictionary.txt', lines)
    _write_text(folder / 'program.txt', code[:shared_end])
    for key in acts:
        pc, size = pages[key]
        if pc != shared_end + 1 or size < 1 or pc + size - 1 > len(code):
            raise ValueError(f'Invalid loader address for {key}')
        section = code[pc - 1:pc - 1 + size]
        shared_end += size
        _write_text(folder / ('act-' + key.replace('/', '-') + '.txt'), [f'@{pc}', *section])
    if shared_end != len(code):
        raise ValueError('Unassigned instructions after last map loader')
    _write_json(folder / 'lookups.json', {'lookups': lookups or {'data': [], 'tables': []}})


def _record_names(doc):
    acts = tuple(doc['acts'])
    if acts not in (ACTS, PROTOTYPE_ACTS):
        raise ValueError('Unexpected SK record scope')
    names = {'directory.json', 'commands/dictionary.txt', 'commands/program.txt', 'commands/lookups.json',
             *(f"commands/act-{key.replace('/', '-')}.txt" for key in acts)}
    for entry in doc['records']:
        if entry['kind'] in ('geometry', 'shared geometry'):
            names.add(entry['source'])
    return names


def _inventory_names(folder: Path, subdirs: frozenset[str]) -> set[str]:
    if folder.is_symlink():
        raise ValueError(f'Linked SK directory: {folder}')
    try:
        pending = list(folder.iterdir())
    except FileNotFoundError:
        return set()
    actual = set()
    while pending:
        path = pending.pop()
        name = path.relative_to(folder).as_posix()
        if path.is_symlink():
            raise ValueError(f'Linked SK output: {path}')
        if name in subdirs and path.is_dir():
            pending.extend(path.iterdir())
            continue
        if not path.is_file():
            raise ValueError(f'Unexpected SK path: {path}')
        actual.add(name)
    return actual


def _record_inventory(records_dir: Path) -> set[str]:
    """Reject unowned files before staging pages or including them in a source digest."""
    actual = _inventory_names(records_dir, _RECORD_FOLDERS)
    if not actual:
        return set()
    if 'directory.json' not in actual:
        raise ValueError('Cannot identify SK records without directory.json')
    doc = _directory_source(records_dir)
    expected = _record_names(doc)
    if actual != expected:
        raise ValueError(f'Missing or unexpected SK record: {min(actual ^ expected)}')
    return actual


def _generate_records(records_dir, map_fields, shared_fields, dictionary, program, lookups):
    acts = tuple(key for key in ACTS if key in map_fields)
    if acts not in (ACTS, PROTOTYPE_ACTS) or set(map_fields) != set(acts):
        raise ValueError('Expected the full SK campaign or the explicit prototype')
    entries = []
    doc = {'acts': acts, 'records': entries}

    def add(kind, **metadata):
        entries.append({'id': len(entries) + 1, 'kind': kind, **metadata})

    pages = {}
    for key in (*acts, None):
        fields = map_fields[key] if key else shared_fields
        stem = 'geometry/' + key.replace('/', '-') if key else 'tables/shared'
        for page, chunk in enumerate(_group_pages(fields), 1):
            source = f'{stem}-{page}.json'
            pages[source] = {'act': key, 'group': stem, 'fields': chunk}
            add('geometry' if key else 'shared geometry', source=source, act=key)
    for source, payload in pages.items():
        _write_json(records_dir / source, payload)
    _write_commands(records_dir, acts, dictionary, program, lookups)
    _write_json(records_dir / 'directory.json', doc)
    pack = geometry(records_dir)
    for _ in _table_pages([*pack.tables.values(), pack.strings, pack.field_names]):
        add('table archive')
    for kind, key, address, count, _ in _command_pages(records_dir, acts):
        add(kind, act=key, address=address, count=count)
    _write_json(records_dir / 'directory.json', doc)
    encoded = records(records_dir)
    for sheet in sheets(records_dir):
        if hashlib.sha256(decode_sheet(sheet.png)).hexdigest() != sheet.data_sha256:
            raise ValueError(f'SK sheet {sheet.name} failed lossless PNG round-trip')
    return encoded


@contextmanager
def staged_records(*, map_fields, shared_fields, dictionary, program, lookups=None):
    """Keep intermediate directory and command writes local until the whole build passes."""
    with TemporaryDirectory(prefix='msis3-sk-rec-') as tmp:
        folder = Path(tmp)
        yield folder, _generate_records(folder, map_fields, shared_fields, dictionary, program, lookups)


def record_files(folder: Path) -> dict[str, bytes]:
    return {name: (folder / name).read_bytes() for name in sorted(_record_inventory(folder))}


def validate_record_sheets(files: dict[str, bytes], expected: tuple[Sheet, ...]) -> None:
    """Verify the exact proposed file set before installing either output tree."""
    with TemporaryDirectory(prefix='msis3-sk-check-') as tmp:
        folder = Path(tmp)
        install_inventory({folder: files})
        if not _record_inventory(folder) or sheets(folder) != expected:
            raise ValueError('SK records do not produce the proposed level-data sheets')


def _check_destination(folder: Path, files: dict[str, bytes], subdirs: frozenset[str]) -> bool:
    """Accept only empty directories or byte-identical outputs from the verified plan."""
    for name in files:
        parent, _, leaf = name.rpartition('/')
        if (parent and parent not in subdirs) or name.startswith('/') or leaf in {'', '.', '..'}:
            raise ValueError(f'Invalid SK output name: {name}')
    actual = _inventory_names(folder, subdirs)
    if not actual:
        return False
    if actual != files.keys():
        raise ValueError(f'Missing or unexpected SK output: {folder / min(actual ^ files.keys())}')
    for name, data in files.items():
        path = folder / name
        info = path.stat()
        if info.st_nlink != 1 or info.st_size != len(data) or path.read_bytes() != data:
            raise ValueError(f'Changed SK output: {path}, extract into empty directories')
    return True


def install_inventory(inventory: dict[Path, dict[str, bytes]]) -> None:
    """Preflight all trees together and never replace an existing file."""
    occupied = []
    directories = set()
    for folder, files in inventory.items():
        subdirs = frozenset({'blobs'}) if 'manifest.json' in files else _RECORD_FOLDERS
        occupied.append(_check_destination(folder, files, subdirs))
        directories.update(folder / name for name in subdirs)
    if all(occupied):
        return
    if any(occupied):
        raise ValueError('Incomplete SK extraction, records and media must both be present or both empty')

    created = {}
    try:
        for directory in sorted(directories):
            directory.mkdir(parents=True, exist_ok=True)
        for folder, files in inventory.items():
            for name, data in files.items():
                path = folder / name
                with path.open('xb') as stream:
                    created[path] = os.fstat(stream.fileno())
                    stream.write(data)
    except BaseException:
        for path, identity in created.items():
            if path.exists() and os.path.samestat(path.lstat(), identity):
                path.unlink()
        raise


def write_records(
    records_dir: Path,
    *,
    map_fields: dict[str, dict[str, list]],
    shared_fields: dict[str, list],
    dictionary: list[tuple[int, object]],
    program: list[int],
    lookups: dict | None = None,
) -> tuple[StoredRecord, ...]:
    """Write checked, independently addressable geometry, directory and code pages."""
    if set(map_fields) != set(ACTS) and Path(records_dir).resolve() == RECORDS_DIR.resolve():
        raise ValueError('Prototype records cannot replace full campaign inputs')
    with staged_records(map_fields=map_fields, shared_fields=shared_fields, dictionary=dictionary,
                        program=program, lookups=lookups) as (folder, encoded):
        install_inventory({records_dir: record_files(folder)})
        return encoded


def source_paths(records_dir: Path = RECORDS_DIR, root: Path | None = None) -> list[str]:
    """Sorted repo-relative paths of all SK record files under records_dir."""
    base = (root or Path(__file__).resolve().parents[2]).resolve()
    return sorted((records_dir / name).resolve().relative_to(base).as_posix() for name in _record_inventory(records_dir))
