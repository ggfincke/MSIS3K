# scratch_edition/stored.py
# rebuild the Scratch Edition level data sheets from the readable sources in scratch_edition/records

from collections import defaultdict
from dataclasses import dataclass
from functools import cache
import hashlib
import json
from pathlib import Path
import struct
import zlib

# source formats & layout rules: scratch_edition/records/README.md
RECORDS_DIR = Path(__file__).resolve().parent / 'records'

# * sheet geometry shared with Level data sheets and Level byte probe: 5x3 tiles of 408x340 4-bit texels
SHEET_WIDTH, SHEET_HEIGHT = 2048, 1024
TILE_COLUMNS, TILE_ROWS = 5, 3
TILE_WIDTH, TILE_HEIGHT = 408, 340
TILE_ROW_BYTES = TILE_WIDTH // 2
TILE_BYTES = TILE_ROW_BYTES * TILE_HEIGHT
SHEET_BYTES = TILE_COLUMNS * TILE_ROWS * TILE_BYTES
SHEET_COUNT = 2
SHEET_NAMES = ('level data 1', 'level data 2')
BLUE_LEVELS = (0, 88, 168, 255)
PALETTE = tuple((255 * (n >> 3 & 1), 255 * (n >> 2 & 1), BLUE_LEVELS[n & 3]) for n in range(16))
# one record must fit one Scratch list (200,000 items)
MAX_RECORD_BYTES = 199_999
# scratch-vm ignores appends at 200,000 items, so a decoder filling a list past it truncates or never finishes
LIST_LIMIT = 200_000

# named hooks: record ids the Campaign Simulation loader asks for.
# open shared game archive loads 51 (decode shared numeric tables), 52 (install stored
# table archive) & 53 (install stored command archive)
SHARED_TABLES_RECORD = 51
TABLE_ARCHIVE_RECORD = 52
COMMAND_ARCHIVE_RECORD = 53
# install active terrain loads record act + 26 (hydrocity rows) & act + 38 (command overrides)
HYDROCITY_TERRAIN_BASE = 26
ACT_COMMANDS_BASE = 38
# load Angel Island art reads these records' windows through literal cursors
ART_RECORDS = {1: 13, 2: 14}

# alphabets the Scratch decoders look up with item # of (case-insensitive, so no capitals)
PACK_ALPHABET = " !#$%&'()*+,-./0123456789:;<=>?@[]^_`abcdefghijklmnopqrstuvwxyz{|}~"
LEVEL_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz!#$%&'()*+,-./:;<=>?@[]^_`{|~"
PACK_BASE = len(PACK_ALPHABET)
# command index tiers: 34 one-symbol indices, 28 two-symbol prefixes, then 2 three-symbol prefixes; the next
# prefix symbol is the back-reference marker, so literals stop at INDEX_LIMIT
INDEX_SINGLE = 34
INDEX_PAIRS = 28
INDEX_TRIPLES = 2
INDEX_LIMIT = INDEX_SINGLE + INDEX_PAIRS * PACK_BASE + INDEX_TRIPLES * PACK_BASE ** 2
# unpack stored value table reads one length symbol before a text literal
TEXT_LIMIT = PACK_BASE - 1
# placeholders keep record 52's first six rows aligned with record 53's command tables
TABLE_ARCHIVE_PLACEHOLDERS = 6
# install stored table archive copies exactly this many pack strings & pack field names
PACK_STRING_COUNT, PACK_FIELD_COUNT = 503, 186
PACK_TABLES = ('pack field streams', 'pack field offsets', 'pack lows', 'pack widths', 'pack scales',
               'pack text flags', 'pack counts')
HYDROCITY_WIDTHS = {'cells': 2, 'slots': 2, 'run rows': 2, 'runs': 3}


@dataclass(frozen=True)
class StoredRecord:
    """One checked byte record at a fixed offset in the concatenated sheets."""

    id: int
    kind: str
    start: int
    payload: bytes

    @property
    def size(self) -> int:
        return len(self.payload)

    @property
    def adler(self) -> int:
        return zlib.adler32(self.payload)


@dataclass(frozen=True)
class GeometryPack:
    """Per-act level field records plus the shared directory the loader unpacks them with."""

    acts: tuple[str, ...]
    records: tuple[bytes, ...]
    tables: dict[str, list[int]]
    strings: list[str]
    field_names: list[str]


@dataclass(frozen=True)
class Sheet:
    """One level data costume: the digest of its record bytes before encoding, and the PNG encoded from them."""

    name: str
    data_sha256: str
    md5ext: str
    png: bytes


# --- sources ---


def _read_json(relative: str):
    return json.loads((RECORDS_DIR / relative).read_text())


@cache
def _directory_source() -> dict:
    return _read_json('directory.json')


def _act_slug(act: str) -> str:
    return act.replace('/', '-')


def _dictionary_entry(line: str) -> tuple[int, object]:
    op, operand = line.split(' ', 1)
    return int(op), json.loads(operand)


def _entry_key(op: int, operand: object) -> tuple:
    # int 1 and float 1.0 are distinct dictionary entries in Scratch
    return op, type(operand).__name__, operand


def _command_lines(relative: str) -> list[str]:
    return (RECORDS_DIR / relative).read_text().splitlines()


# --- shared codecs ---


def _digits(value: int, radix: int, width: int) -> list[int]:
    result = [0] * width
    for i in reversed(range(width)):
        value, result[i] = divmod(value, radix)
    if value:
        raise ValueError(f'value overflows {width} base-{radix} digits')
    return result


def _encode_level_stream(values: tuple, radix: int) -> tuple[int, int, bytes, dict[int, int]]:
    """Encode digits and repeated runs the way the level loaders read them.

    Returns the low value, digit width, symbols and the symbol offset of every literal by value index.
    """
    low = min(values, default=0)
    span, width = max(values, default=0) - low, 0
    while span:
        width += 1
        span //= radix
    if not width:
        return low, 0, b'', {}
    saved, out, literals, i = {}, bytearray(), {}, 0
    minimum = max(3, 6 // width + 1)
    while i < len(values):
        key = values[i:i + minimum]
        previous, length = saved.get(key), 0
        if previous is not None and len(key) == minimum and i - previous < radix ** 3:
            length = minimum
            cap = min(len(values) - i, radix ** 2 - 1)
            while length < cap and values[i + length] == values[previous + length]:
                length += 1
        if length:
            out.extend((radix, *_digits(length, radix, 2), *_digits(i - previous, radix, 3)))
        else:
            length = 1
            literals[i] = len(out)
            out.extend(_digits(values[i] - low, radix, width))
        for j in range(i, i + length):
            saved[values[j:j + minimum]] = j
        i += length
    return low, width, bytes(out), literals


def _encode_patched_stream(values: tuple, radix: int, runs: list[list[int]]) -> tuple[int, int, bytes]:
    """Reproduce a stream whose runs were encoded as fresh literals, then rewritten in place."""
    low, width, _, _ = _encode_level_stream(values, radix)
    used = set(values)
    sentinel = next(v for v in range(low, low + radix ** width) if v not in used)
    marked = list(values)
    for index, length in runs:
        if len(set(values[index:index + length])) != 1:
            raise ValueError(f'patched run at {index} must hold one repeated value')
        marked[index:index + length] = [sentinel] * length
    marked_low, marked_width, data, literals = _encode_level_stream(tuple(marked), radix)
    if (marked_low, marked_width) != (low, width):
        raise ValueError('patched run changes the stream range')
    data = bytearray(data)
    for index, _ in runs:
        offset = literals[index]
        data[offset:offset + width] = _digits(values[index] - low, radix, width)
    return low, width, bytes(data)


def _printable_rows(rows: list[str]) -> bytes:
    for row in rows:
        if not all(32 <= ord(ch) < 127 for ch in row):
            raise ValueError('archive rows must be printable ASCII')
    return b''.join(row.encode('ascii') + b'\0' for row in rows)


def _encode_int_value(out: list[str], values: list, i: int, prev: int) -> tuple[int, int]:
    # repeat and ramp runs, then 1-3 symbol deltas; returns (values consumed, new prev) or (0, prev)
    v = values[i]
    for symbol, step in ((63, 0), (64, 1)):
        if i > 0 and v == prev + step:
            run = 1
            while (i + run < len(values) and type(values[i + run]) is int
                   and values[i + run] == prev + step * (run + 1) and run < PACK_BASE):
                run += 1
            if run >= 2:
                out.append(PACK_ALPHABET[symbol] + PACK_ALPHABET[run - 1])
                return run, prev + step * run
    d = v - prev
    if -22 <= d <= 22:
        out.append(PACK_ALPHABET[d + 22])
    elif -535 <= d <= 536:
        u = d + 535
        out.append(PACK_ALPHABET[45 + u // PACK_BASE] + PACK_ALPHABET[u % PACK_BASE])
    elif -4488 <= d <= 4489:
        u = d + 4488
        out.append(PACK_ALPHABET[61 + u // PACK_BASE ** 2] + PACK_ALPHABET[u // PACK_BASE % PACK_BASE]
                   + PACK_ALPHABET[u % PACK_BASE])
    else:
        return 0, prev
    return 1, v


def _encode_values(values: list) -> str:
    """Encode a typed Scratch list for unpack stored value table (delta, runs, literal text)."""
    if len(values) > LIST_LIMIT:
        raise ValueError(f'value table has {len(values)} items, over {LIST_LIMIT}')
    out, prev, i = [], 0, 0
    while i < len(values):
        v = values[i]
        if type(v) is int and type(prev) is int:
            used, prev = _encode_int_value(out, values, i, prev)
            if used:
                i += used
                continue
        if type(v) in (int, float):
            text = str(v) if type(v) is int else repr(v)
            if not 1 <= len(text) <= PACK_BASE:
                raise ValueError(f'number literal too long: {text}')
            out.append(PACK_ALPHABET[65] + PACK_ALPHABET[len(text) - 1] + text)
            prev = v
        else:
            text = str(v)
            if len(text) > TEXT_LIMIT:
                raise ValueError(f'text literal {text[:24]!r} has {len(text)} characters, over {TEXT_LIMIT}')
            out.append(PACK_ALPHABET[66] + PACK_ALPHABET[len(text)])
            out.append(text)
        i += 1
    return ''.join(out)


# --- command archive ---


def _index_match_tiers(seq: list[int], i: int, candidates: list[int]) -> list[tuple[int, int] | None]:
    # longest earlier match per distance tier (<= 67, <= 67^2, farther)
    best: list[tuple[int, int] | None] = [None, None, None]
    for p in reversed(candidates[-64:]):
        dist = i - p
        if dist > PACK_BASE ** 3:
            break
        tier = 0 if dist <= PACK_BASE else (1 if dist <= PACK_BASE ** 2 else 2)
        current = best[tier][0] if best[tier] else 2
        limit = min(70 if tier == 2 else 69, len(seq) - i)
        if limit <= current or seq[p + current] != seq[i + current]:
            continue
        length = 3
        while length < limit and seq[p + length] == seq[i + length]:
            length += 1
        if length > current:
            best[tier] = (length, dist)
    return best


def _parse_indices(seq: list[int]) -> list[tuple]:
    """Find the cheapest literal and back-reference split of the command index list."""
    pair_limit = INDEX_SINGLE + INDEX_PAIRS * PACK_BASE
    literal_cost = [1 if x <= INDEX_SINGLE else (2 if x <= pair_limit else 3) for x in seq]
    positions: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    cost = [10 ** 12] * (len(seq) + 1)
    choice: list[tuple[int, int] | None] = [None] * (len(seq) + 1)
    cost[0] = 0
    for i in range(len(seq)):
        if cost[i] + literal_cost[i] < cost[i + 1]:
            cost[i + 1], choice[i + 1] = cost[i] + literal_cost[i], (i, 0)
        if i + 3 > len(seq):
            continue
        key = (seq[i], seq[i + 1], seq[i + 2])
        if key in positions:
            for tier, match in enumerate(_index_match_tiers(seq, i, positions[key])):
                if match is None:
                    continue
                for length in range(4 if tier == 2 else 3, match[0] + 1):
                    if cost[i] + 3 + tier < cost[i + length]:
                        cost[i + length], choice[i + length] = cost[i] + 3 + tier, (i, match[1])
        positions[key].append(i)
    tokens, end = [], len(seq)
    while end > 0:
        start, dist = choice[end]
        tokens.append(('L', seq[start]) if dist == 0 else ('M', dist, end - start))
        end = start
    return tokens[::-1]


def _encode_indices(seq: list[int]) -> str:
    if len(seq) > LIST_LIMIT:
        raise ValueError(f'command program has {len(seq)} entries, over {LIST_LIMIT}')
    if seq and not 1 <= min(seq) <= max(seq) <= INDEX_LIMIT:
        raise ValueError(f'command indices must stay within 1..{INDEX_LIMIT}, got {min(seq)}..{max(seq)}')
    a, base = PACK_ALPHABET, PACK_BASE
    pair_limit = INDEX_SINGLE + INDEX_PAIRS * base
    out = []
    for token in _parse_indices(seq):
        if token[0] == 'L':
            x = token[1]
            if x <= INDEX_SINGLE:
                out.append(a[x - 1])
            elif x <= pair_limit:
                v = x - INDEX_SINGLE - 1
                out.append(a[INDEX_SINGLE + v // base] + a[v % base])
            else:
                v = x - pair_limit - 1
                out.append(a[INDEX_SINGLE + INDEX_PAIRS + v // base ** 2] + a[v // base % base] + a[v % base])
            continue
        d, length = token[1] - 1, token[2]
        if token[1] <= base:
            out.append(a[64] + a[d] + a[length - 3])
        elif token[1] <= base ** 2:
            out.append(a[65] + a[d // base] + a[d % base] + a[length - 3])
        else:
            out.append(a[66] + a[d // base ** 2] + a[d // base % base] + a[d % base] + a[length - 4])
    return ''.join(out)


@cache
def _dictionary() -> tuple[list[tuple[int, object]], dict[tuple, int]]:
    entries = [_dictionary_entry(line) for line in _command_lines('commands/dictionary.txt')]
    index = {}
    for number, entry in enumerate(entries, 1):
        if index.setdefault(_entry_key(*entry), number) != number:
            raise ValueError(f'dictionary entry {number} repeats an earlier entry')
    return entries, index


def _command_index(line: str) -> int:
    _, index = _dictionary()
    key = _entry_key(*_dictionary_entry(line))
    if key not in index:
        raise ValueError(f'command {line!r} is missing from commands/dictionary.txt')
    return index[key]


def _command_archive() -> bytes:
    entries, _ = _dictionary()
    program = [_command_index(line) for line in _command_lines('commands/program.txt')]
    lookups = _read_json('commands/lookups.json')['lookups']
    tables = [[op for op, _ in entries], [operand for _, operand in entries], lookups['data'],
              [offset for offset, _ in lookups['tables']], [length for _, length in lookups['tables']]]
    return _printable_rows([_encode_indices(program), *map(_encode_values, tables)])


def _act_commands(relative: str) -> bytes:
    out, count_at = bytearray(), None
    for line in _command_lines(relative):
        if line.startswith('@'):
            # address u24 then entry count u16, little-endian, filled in as entries follow
            out.extend(int(line[1:]).to_bytes(3, 'little') + b'\0\0')
            count_at = len(out) - 2
            continue
        if count_at is None:
            raise ValueError(f'{relative}: command before the first @address')
        out.extend(_command_index(line).to_bytes(2, 'little'))
        count = int.from_bytes(out[count_at:count_at + 2], 'little') + 1
        out[count_at:count_at + 2] = count.to_bytes(2, 'little')
    return bytes(out)


# --- geometry ---


def _field_stream(values: list) -> tuple[int, bool, tuple[int, ...]]:
    text = bool(values) and isinstance(values[0], str)
    if text:
        return 1, True, tuple(values)
    scale = max((v.as_integer_ratio()[1] for v in values if type(v) is float), default=1)
    ints = tuple(int(v * scale) for v in values)
    if any(i / scale != v for i, v in zip(ints, values, strict=True)):
        raise ValueError('geometry values must be exact binary fractions')
    return scale, False, ints


class _GeometryPacker:
    """Number distinct streams across acts and place each act's streams in its own record."""

    def __init__(self, field_names: list[str]):
        self.field_names = field_names
        self.strings: dict[str, int] = {}
        self.known: dict[tuple, int] = {}
        self.streams: list[tuple[int, int, int, int, int]] = []
        self.data: list[bytes] = []
        self.tables = {name: [] for name in PACK_TABLES}

    def store(self, values: list, runs: list[list[int]] | None) -> int:
        scale, text, ints = _field_stream(values)
        if text:
            ints = tuple(self.strings.setdefault(v, len(self.strings) + 1) for v in ints)
        key = (scale, text, ints)
        if key not in self.known:
            if runs:
                low, width, data = _encode_patched_stream(ints, 255, runs)
            else:
                low, width, data, _ = _encode_level_stream(ints, 255)
            self.streams.append((low, width, scale, int(text), len(ints)))
            self.data.append(data)
            self.known[key] = len(self.streams)
        return self.known[key]

    def add_act(self, source: dict) -> bytes:
        fields, patched = source['fields'], source.get('patched literal runs', {})
        # unpack active fields decodes every field into one list, so a stream two fields share counts twice
        decoded = sum(len(fields[name]) for name in self.field_names if name in fields)
        if decoded > LIST_LIMIT:
            raise ValueError(f'{source["act"]} decodes {decoded} level values, over {LIST_LIMIT}')
        record, placed = bytearray(), {}
        for name in self.field_names:
            if name not in fields:
                self.tables['pack field streams'].append(0)
                self.tables['pack field offsets'].append(0)
                continue
            number = self.store(fields[name], patched.get(name))
            if number not in placed:
                placed[number] = len(record) + 1
                record.extend(self.data[number - 1])
            self.tables['pack field streams'].append(number)
            self.tables['pack field offsets'].append(placed[number])
        return bytes(record)


@cache
def geometry() -> GeometryPack:
    """Pack every act's level fields in pack act order."""
    acts = tuple(_directory_source()['acts'])
    sources = [_read_json(f'geometry/{_act_slug(act)}.json') for act in acts]
    for act, source in zip(acts, sources, strict=True):
        if source['act'] != act:
            raise ValueError(f'geometry source for {act} names {source["act"]}')
    names = sorted({name for source in sources for name in source['fields']})
    packer = _GeometryPacker(names)
    records = tuple(packer.add_act(source) for source in sources)
    for column, name in enumerate(PACK_TABLES[2:]):
        packer.tables[name] = [stream[column] for stream in packer.streams]
    return GeometryPack(acts, records, packer.tables, list(packer.strings), names)


def _table_archive() -> bytes:
    pack = geometry()
    if (len(pack.strings), len(pack.field_names)) != (PACK_STRING_COUNT, PACK_FIELD_COUNT):
        raise ValueError(f'install stored table archive copies {PACK_STRING_COUNT} strings & {PACK_FIELD_COUNT} '
                         f'field names, not {len(pack.strings)} & {len(pack.field_names)}')
    traversal = _read_json('tables/traversal.json')['lists']
    tables = [traversal[name] for name in ('row ids', 'row families', 'expected kinds')]
    tables += [pack.tables[name] for name in PACK_TABLES]
    rows = ['0'] * TABLE_ARCHIVE_PLACEHOLDERS + [_encode_values(t) for t in tables]
    return _printable_rows(rows + pack.strings + pack.field_names)


# --- angel island art ---


def _art_ints(values: list) -> tuple[int, list[int]]:
    half = any(type(v) is float for v in values)
    scale = 2 if half else 1
    ints = [int(round(v * scale)) for v in values]
    if any(i != v * scale for i, v in zip(ints, values, strict=True)):
        raise ValueError('art values must be whole or half numbers')
    if ints and not (-32768 <= min(ints) <= 32767 and max(ints) - min(ints) <= 65535):
        raise ValueError('art values exceed the 16-bit range')
    return int(half), ints


def _art_run(ints: list[int], i: int, prev: int, step: int) -> int:
    run = 0
    if i > 0:
        while i + run < len(ints) and ints[i + run] == prev + step * (run + 1) and run < 65535:
            run += 1
    return run


def _art_match(ints: list[int], i: int, positions: dict) -> tuple[int, int]:
    best_len = best_dist = 0
    if i + 4 > len(ints):
        return 0, 0
    for p in reversed(positions.get(tuple(ints[i:i + 4]), [])[-128:]):
        dist = i - p
        if dist > 65535:
            break
        length, limit = 4, min(len(ints) - i, 258)
        while length < limit and ints[p + length] == ints[i + length]:
            length += 1
        if length > best_len:
            best_len, best_dist = length, dist
    return best_len, best_dist


def _art_remember(ints: list[int], positions: dict, start: int, stop: int) -> None:
    for k in range(start, min(stop, len(ints) - 3)):
        positions.setdefault(tuple(ints[k:k + 4]), []).append(k)


def _art_literal(out: bytearray, v: int, prev: int, lo: int, first: bool) -> None:
    d = v - prev
    if not first and -64 <= d <= 63:
        out.append(d + 64)
    elif v - lo < 256:
        out.extend((242, v - lo))
    else:
        out.append(243)
        out.extend((v - lo).to_bytes(2, 'big'))


def _art_list(ints: list[int]) -> bytes:
    """Choose repeat, ramp, back-reference or literal ops by symbols saved per byte."""
    out, positions, prev, i = bytearray(), {}, 0, 0
    lo = min(ints, default=0)
    while i < len(ints):
        rep, ramp = _art_run(ints, i, prev, 0), _art_run(ints, i, prev, 1)
        best_len, best_dist = _art_match(ints, i, positions)
        lz_cost = 3 if best_len >= 4 and best_dist <= 255 else (4 if best_len >= 5 else 999)
        lz_ratio = best_len / lz_cost if best_len >= 4 else 0.0
        rep_ratio = rep / (1 if rep <= 65 else 3) if rep >= 2 else 0.0
        ramp_ratio = ramp / (1 if ramp <= 49 else 3) if ramp >= 2 else 0.0
        if rep >= 2 and rep_ratio >= ramp_ratio and rep_ratio >= lz_ratio:
            out.extend((126 + rep,) if rep <= 65 else (240, *rep.to_bytes(2, 'big')))
            used = rep
        elif ramp >= 2 and ramp_ratio >= lz_ratio:
            out.extend((190 + ramp,) if ramp <= 49 else (241, *ramp.to_bytes(2, 'big')))
            used = ramp
        elif best_len >= 4 and lz_cost < 999:
            if best_dist <= 255:
                out.extend((245, best_dist, best_len - 3))
            else:
                out.extend((244, best_len - 3, *best_dist.to_bytes(2, 'big')))
            used = best_len
        else:
            _art_remember(ints, positions, i, i + 1)
            _art_literal(out, ints[i], prev, lo, i == 0)
            prev, i = ints[i], i + 1
            continue
        _art_remember(ints, positions, i, i + used)
        prev, i = ints[i + used - 1], i + used
    return bytes(out)


def _art_record(relative: str) -> bytes:
    source = _read_json(relative)
    payload = bytearray()
    for slot, values in enumerate(source['lists'].values(), 1):
        tag, ints = _art_ints(values)
        payload.extend((slot, tag, *len(values).to_bytes(2, 'big'), *(min(ints, default=0) + 32768).to_bytes(2, 'big')))
        payload.extend(_art_list(ints))
    lists = len(source['lists'])
    prefix = b'FL' + bytes((1, source['act'])) + lists.to_bytes(2, 'big') + len(payload).to_bytes(2, 'big')
    return prefix + zlib.adler32(bytes(payload), zlib.adler32(prefix)).to_bytes(4, 'big') + bytes(payload)


# --- terrain rows ---


def _foreground_rows(relative: str) -> bytes:
    """Retired Development terrain streams: no 5J.1 loader reads them, but the sheets keep them."""
    rows = []
    for field in _read_json(relative)['fields'].values():
        values = field['values']
        seq = [b - a for a, b in zip([0, *values[:-1]], values, strict=True)] if field['differential'] else values
        _, width, data, _ = _encode_level_stream(tuple(seq), 64)
        text = ''.join(LEVEL_ALPHABET[s] for s in data)
        if width and text not in rows:
            rows.append(text)
    return _printable_rows(rows)


def _hydrocity_stream(values: list[int], width: int) -> str:
    out, i = [], 0
    while i < len(values):
        if not 0 <= values[i] < 64 ** width:
            raise ValueError(f'Hydrocity value {values[i]} exceeds width {width}')
        if values[i] == 0:
            run = 1
            while i + run < len(values) and values[i + run] == 0 and run < 63:
                run += 1
            if run >= (1 if width >= 3 else 2):
                out.append(LEVEL_ALPHABET[64] + LEVEL_ALPHABET[run])
                i += run
                continue
        out.append(''.join(LEVEL_ALPHABET[d] for d in _digits(values[i], 64, width)))
        i += 1
    return ''.join(out)


def _hydrocity_rows(relative: str) -> bytes:
    streams = _read_json(relative)['streams']
    if list(streams) != list(HYDROCITY_WIDTHS):
        raise ValueError(f'{relative}: expected streams {list(HYDROCITY_WIDTHS)}')
    # the terrain reader appends all four streams to the same scratch list
    if sum(len(values) for values in streams.values()) > LIST_LIMIT:
        raise ValueError(f'{relative}: combined Hydrocity table exceeds {LIST_LIMIT} items')
    return _printable_rows([_hydrocity_stream(streams[k], w) for k, w in HYDROCITY_WIDTHS.items()])


# --- shared numeric tables ---


def _shared_table(values: list) -> bytes:
    scale = next((s for s in (1, 2, 4, 8, 16, 32, 64, 128) if all(v * s == int(v * s) for v in values)), None)
    if scale is None or len(values) > 65535:
        raise ValueError('shared tables need power-of-two scales up to 128 and at most 65,535 items')
    scaled = [int(v * scale) for v in values]
    out, prev, i = bytearray((*len(scaled).to_bytes(2, 'big'), scale)), 0, 0
    while i < len(scaled):
        rep = 0
        while i + rep < len(scaled) and scaled[i + rep] == prev and rep < 65:
            rep += 1
        if rep >= 2:
            out.append(128 + rep - 2)
            i += rep
            continue
        d = scaled[i] - prev
        if -64 <= d <= 63:
            out.append(d + 64)
        elif -8064 <= d < 63 * 256 - 8064:
            out.extend((192 + ((d + 8064) >> 8), (d + 8064) & 0xFF))
        else:
            out.append(255)
            out.extend((scaled[i] + 8_388_608).to_bytes(3, 'big'))
        prev, i = scaled[i], i + 1
    return bytes(out)


def _shared_tables(relative: str) -> bytes:
    return b''.join(_shared_table(values) for values in _read_json(relative)['lists'].values())


# --- layout & sheets ---


def _payload(entry: dict) -> bytes:
    kind, source = entry['kind'], entry.get('source')
    if kind == 'geometry':
        return geometry().records[entry['id'] - 1]
    if kind == 'table archive':
        return _table_archive()
    if kind == 'command archive':
        return _command_archive()
    if source is None:
        return b''
    encoders = {'art': _art_record, 'retired foreground': _foreground_rows, 'hydrocity terrain': _hydrocity_rows,
                'act commands': _act_commands, 'shared tables': _shared_tables}
    return encoders[kind](source)


@cache
def records() -> tuple[StoredRecord, ...]:
    """Lay every record after the previous one unless its source pins a start; empty records sit at -id."""
    out, cursor = [], 0
    for number, entry in enumerate(_directory_source()['records'], 1):
        if entry['id'] != number:
            raise ValueError(f'directory record {entry["id"]} out of order')
        payload = _payload(entry)
        if len(payload) > MAX_RECORD_BYTES:
            raise ValueError(f'record {number} has {len(payload)} bytes, over {MAX_RECORD_BYTES}')
        start = entry.get('start', cursor)
        if start < cursor:
            raise ValueError(f'record {number} pinned at {start} overlaps the previous record')
        if not payload:
            out.append(StoredRecord(number, entry['kind'], -number, b''))
            continue
        out.append(StoredRecord(number, entry['kind'], start, payload))
        cursor = start + len(payload)
    if cursor > SHEET_COUNT * SHEET_BYTES:
        raise ValueError(f'records need {cursor} bytes; the sheets hold {SHEET_COUNT * SHEET_BYTES}')
    return tuple(out)


def stored_bytes() -> bytes:
    data = bytearray(SHEET_COUNT * SHEET_BYTES)
    for record in records():
        if record.payload:
            data[record.start:record.start + record.size] = record.payload
    return bytes(data)


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))


def encode_sheet(data: bytes) -> bytes:
    """Lay sheet bytes tile by tile (two texels per byte) into an opaque 16-colour PNG."""
    if len(data) > SHEET_BYTES:
        raise ValueError('sheet data exceeds one sheet')
    data = data.ljust(SHEET_BYTES, b'\0')
    grid = [bytearray(SHEET_WIDTH // 2) for _ in range(SHEET_HEIGHT)]
    pos = 0
    for tile_row in range(TILE_ROWS):
        for tile_column in range(TILE_COLUMNS):
            left = tile_column * TILE_ROW_BYTES
            for dy in range(TILE_HEIGHT):
                grid[tile_row * TILE_HEIGHT + dy][left:left + TILE_ROW_BYTES] = data[pos:pos + TILE_ROW_BYTES]
                pos += TILE_ROW_BYTES
    # filter 0 scanlines at zlib level 9 reproduce the shipped sheets byte for byte
    scanlines = b''.join(b'\0' + bytes(row) for row in grid)
    header = struct.pack('>IIBBBBB', SHEET_WIDTH, SHEET_HEIGHT, 4, 3, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + _png_chunk(b'IHDR', header)
            + _png_chunk(b'PLTE', b''.join(bytes(rgb) for rgb in PALETTE))
            + _png_chunk(b'IDAT', zlib.compress(scanlines, 9)) + _png_chunk(b'IEND', b''))


def decode_sheet(png: bytes) -> bytes:
    """Read sheet bytes back out of a level data PNG."""
    pos, idat = 8, bytearray()
    while pos < len(png):
        (length,), tag = struct.unpack('>I', png[pos:pos + 4]), png[pos + 4:pos + 8]
        if tag == b'IDAT':
            idat.extend(png[pos + 8:pos + 8 + length])
        pos += 12 + length
    raw, stride = zlib.decompress(bytes(idat)), SHEET_WIDTH // 2 + 1
    if len(raw) != stride * SHEET_HEIGHT or any(raw[y * stride] for y in range(SHEET_HEIGHT)):
        raise ValueError('not an unfiltered 2048x1024 4-bit sheet')
    out = bytearray()
    for tile_row in range(TILE_ROWS):
        for tile_column in range(TILE_COLUMNS):
            left = 1 + tile_column * TILE_ROW_BYTES
            for dy in range(TILE_HEIGHT):
                row = (tile_row * TILE_HEIGHT + dy) * stride
                out.extend(raw[row + left:row + left + TILE_ROW_BYTES])
    return bytes(out)


@cache
def sheets() -> tuple[Sheet, ...]:
    """Regenerate both level data sheets in costume order."""
    data = stored_bytes()
    out = []
    for index, name in enumerate(SHEET_NAMES):
        sheet = data[index * SHEET_BYTES:(index + 1) * SHEET_BYTES]
        png = encode_sheet(sheet)
        out.append(Sheet(name, hashlib.sha256(sheet).hexdigest(), hashlib.md5(png).hexdigest() + '.png', png))
    return tuple(out)


def encoding_change(sheet: Sheet) -> str:
    """Explain a sheet whose record bytes match their pin but whose PNG does not."""
    try:
        lossless = hashlib.sha256(decode_sheet(sheet.png)).hexdigest() == sheet.data_sha256
    except (ValueError, zlib.error, struct.error) as error:
        return f'the new PNG is unreadable ({error})'
    if not lossless:
        return 'the new PNG decodes to other bytes'
    return (f'PNG encoding differs for the same data (zlib {zlib.ZLIB_RUNTIME_VERSION}). '
            'build with a zlib that reproduces the pinned stream (stock zlib 1.3.2 does)')


# --- public api ---


def costumes() -> list[dict]:
    """Costume entries for the Level data sheets sprite, in costume order."""
    return [{'name': sheet.name, 'dataFormat': 'png', 'assetId': sheet.md5ext.removesuffix('.png'),
             'md5ext': sheet.md5ext, 'rotationCenterX': 1, 'rotationCenterY': 1, 'bitmapResolution': 2}
            for sheet in sheets()]


def directory() -> dict[str, list[int]]:
    """Initial values of the Campaign Simulation record directory lists."""
    stored = records()
    return {'record start directory': [r.start for r in stored],
            'record size directory': [r.size for r in stored],
            'record adler directory': [r.adler for r in stored]}


def pack_acts() -> dict[str, list]:
    """Initial values of the Stage lists that locate each act's geometry record."""
    stored = records()[:len(geometry().acts)]
    return {'pack acts': list(geometry().acts), 'pack act starts': [r.start for r in stored],
            'pack act sizes': [r.size for r in stored]}


def art_window(act: int) -> tuple[int, int]:
    """Byte cursor and count load Angel Island art uses for an Angel Island act."""
    record = records()[ART_RECORDS[act] - 1]
    return record.start, record.size
