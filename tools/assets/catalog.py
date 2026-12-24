# tools/assets/catalog.py
# validate public path indexes and the corresponding private inventory before any file access

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import unicodedata

ZONES = ('angel-island', 'carnival-night', 'hydrocity', 'icecap', 'launch-base', 'marble-garden')
BASE = ('shared', 'characters', 'audio')
RUNTIME = (*BASE, *('zones/' + zone for zone in ZONES))
COMPACT = (*RUNTIME, 'scratch-edition')
GROUPS = (*COMPACT, 'regeneration')
# format 2 is the runtime-only release v1, format 3 adds the compact & regeneration bundles
FORMATS = {2: (RUNTIME, ()), 3: (GROUPS, COMPACT)}
# * the only compiled program records a bundle may hold, each by its exact name
COMMANDS = frozenset('scratch_edition/records/commands/' + name for name in (
    *(f'act-{zone}-{act}.txt' for zone in ZONES for act in (1, 2)), 'dictionary.txt', 'lookups.json', 'program.txt'))
COMMAND_LINE = re.compile(rb'@[0-9]+|[0-9]+ (?:-?[0-9]+(?:\.[0-9]+)?|"[ ./0-9A-Za-z_-]{0,64}")')
# one file per preparation tool, named after it, so no original game file fits
REGENERATION = re.compile(
    r'reference/regeneration/(?:tools/media|zones/(?:' + '|'.join(ZONES) + r')/intake)/[a-z0-9_-]+\.(?:py|mjs)\.json')
DATA = {'.png', '.wav', '.mp3', '.flac', '.json', '.bin', '.ttf', '.svg'}
RESERVED = re.compile(r'^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', re.I)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def digest(value):
    if not isinstance(value, str) or not re.fullmatch('[a-f0-9]{64}', value):
        raise ValueError('Invalid SHA-256 digest')
    return value


def number(value):
    if type(value) is not int or not 0 <= value <= 2 ** 40:
        raise ValueError('Invalid size or count')
    return value


def fields(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError('Unexpected metadata fields')


def unique(pairs):
    data = dict(pairs)
    if len(pairs) != len(data):
        raise ValueError('Repeated metadata key')
    return data


def read(path):
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)


def relative(name):
    if not isinstance(name, str) or not name or re.search(r'[\x00-\x1f\x7f<>:"|?*\\]', name):
        raise ValueError('Invalid relative name')
    parts = name.split('/')
    if any(not p or p.startswith('.') or p.endswith(('.', ' ')) or RESERVED.match(p) for p in parts):
        raise ValueError(f'Unsafe path: {name!r}')
    if unicodedata.normalize('NFC', name) != name:
        raise ValueError('Noncanonical path')
    return name


def safe(root, name):
    target = root / relative(name)
    if target.resolve() != target:
        raise ValueError(f'Link in path: {name}')
    return target


def data_path(key, name):
    relative(name)
    if key == 'scratch-edition' and name in COMMANDS:
        return
    suffix = PurePosixPath(name).suffix
    if suffix not in DATA and not name.endswith('/media-catalog.json.gz'):
        raise ValueError(f'Unexpected input type: {name}')
    if re.search(r'[0-9a-fA-F]{32}', name):
        raise ValueError('Use a logical media name')
    if key.startswith('zones/'):
        zone = key.split('/')[1]
        valid = (name.startswith(key + '/') and not re.search(
            r'/(?:tapes|builds|generated|evidence)/|/manifest\.json$', name)
            or name.startswith(f'reference/{zone}/decoded/') and suffix in {'.bin', '.json'}
            or name.startswith(f'reference/{zone}/music-rom/') and suffix == '.flac')
    elif key == 'audio':
        valid = (name.startswith(('assets/', 'reference/s3k/music-rom/', 'reference/s3k/sonic3-sfx/',
                                  'reference/player/sonic-unleashed-')) and suffix in {'.wav', '.flac', '.json'})
    elif key == 'scratch-edition':
        valid = name.startswith(('scratch_edition/media/', 'scratch_edition/records/'))
        if '/commands/' in name:
            valid = False
    elif key == 'regeneration':
        valid = REGENERATION.fullmatch(name)
    else:
        valid = name.startswith(('assets/', 'web/art/', 'reference/sa3/', 'reference/s3k/tables/'))
    if not valid:
        raise ValueError(f'Unexpected input destination: {name}')


def index_path(key):
    if key not in GROUPS:
        raise ValueError('Invalid bundle key')
    return 'tools/assets/paths/' + key.replace('/', '-') + '.txt'


def selection(zone):
    if zone in (None, 'multi'):
        return RUNTIME
    if zone == 'compact':
        return COMPACT
    if zone == 'regeneration':
        return ('regeneration',)
    requested = zone.split(',')
    if not set(requested) <= {*ZONES, 'multi'} or len(set(requested)) != len(requested):
        raise ValueError('Unknown or repeated zone')
    if 'multi' in requested:
        return RUNTIME
    return (*BASE, *('zones/' + name for name in ZONES if name in requested))


def withheld(root, zone):
    # compact sources & preparation tools cannot satisfy a runtime import
    paths = safe(root, 'tools/assets/withheld.txt').read_text().splitlines()
    prefixes = ['engine/', *(key + '/' for key in selection(zone) if key.startswith('zones/'))]
    campaign = zone in (None, 'compact') or 'multi' in zone.split(',')
    if campaign:
        prefixes.append('zones/multi/')
    if zone == 'compact':
        prefixes.append('scratch_edition/')

    def required(path):
        if zone == 'regeneration':
            return path == 'engine/core/tables.py' or path.endswith(('.py', '.mjs')) and (
                path.startswith('tools/media/') or '/intake/' in path)
        if path == 'tools/build/multi_zone.py':
            return campaign
        return path.startswith(tuple(prefixes)) and '/intake/' not in path and path.endswith('.py')

    blocked = {path for path in paths if required(path)}
    index = safe(root, 'tools/assets/source-allowlist.txt')
    for path in index.read_text().splitlines():
        if required(path) and not safe(root, path).is_file():
            blocked.add(path)
    return sorted(blocked)


def descriptor(root, keys=None):
    lock = read(safe(root, 'assets.lock.json'))
    fields(lock, ('format', 'version', 'manifest', 'groups', 'compact'))
    groups, compact = FORMATS.get(number(lock['format']), (None, ()))
    if groups is None or lock['compact'] != list(compact):
        raise ValueError('Incompatible asset format or compact dependencies')
    if keys is None:
        keys = groups
    if not set(keys) <= set(groups):
        raise ValueError('Compact and regeneration data are unavailable in this runtime release')
    if lock['version'] == 'preview':
        if lock['manifest'] is not None:
            raise ValueError('Preview cannot pin a production library')
    else:
        if not re.fullmatch('v[1-9][0-9]*', lock['version']):
            raise ValueError('Invalid version')
        digest(lock['manifest'])
    fields(lock['groups'], groups)
    for count in lock['groups'].values():
        if not number(count):
            raise ValueError('Empty or invalid group')
    indexes = read_indexes(root, keys)
    for key, names in indexes.items():
        if len(names) != lock['groups'][key]:
            raise ValueError('Invalid index: ' + key)
    return lock, indexes


def read_indexes(root, keys):
    seen, indexes = set(), {}
    for key in keys:
        names = safe(root, index_path(key)).read_text(encoding='utf-8').splitlines()
        if not names or names != sorted(names):
            raise ValueError('Invalid index: ' + key)
        for name in names:
            data_path(key, name)
            folded = name.casefold()
            if folded in seen:
                raise ValueError('Conflicting asset paths')
            seen.add(folded)
        indexes[key] = names
    for path in seen:
        while '/' in path:
            path = path.rpartition('/')[0]
            if path in seen:
                raise ValueError('File conflicts with directory')
    return indexes


def validate(doc, lock, indexes):
    fields(doc, ('format', 'version', 'source', 'provenance', 'entries', 'bundles'))
    groups, _ = FORMATS.get(number(doc['format']), (None, ()))
    if (groups is None or doc['format'] != lock.get('format')
            or doc['version'] != lock['version'] or doc['version'] == 'preview'):
        raise ValueError('Incompatible release')
    if not re.fullmatch('[a-f0-9]{40}', doc['source']) or not isinstance(doc['provenance'], str) or not doc['provenance']:
        raise ValueError('Missing release provenance')
    fields(doc['entries'], groups)
    fields(doc['bundles'], groups)
    for key in groups:
        meta, rows = doc['bundles'][key], doc['entries'][key]
        fields(meta, ('size', 'sha256', 'files'))
        digest(meta['sha256'])
        if not number(meta['size']) or number(meta['files']) != lock['groups'][key]:
            raise ValueError('Incompatible bundle: ' + key)
        if key not in indexes:
            continue
        fields(rows, indexes[key])
        for record in rows.values():
            if not isinstance(record, list) or len(record) != 2:
                raise ValueError('Invalid asset record')
            number(record[0])
            digest(record[1])
    return doc


def check_svg(data):
    import xml.etree.ElementTree as xml
    text = data.decode('utf-8')
    if '<!' in text or '<?' in text:
        raise ValueError('SVG declarations disabled')
    try:
        root = xml.fromstring(text)
    except xml.ParseError as error:
        raise ValueError('Malformed SVG') from error
    ns = '{http://www.w3.org/2000/svg}'
    elements = {'svg', 'defs', 'linearGradient', 'use', 'path', 'stop', 'g', 'rect'}
    attributes = {'href', 'y2', 'd', 'stop-color', 'fill', 'y', 'stroke-width', 'offset', 'id',
                  'transform', 'aria-label', 'stroke-linejoin', 'x', 'stroke', 'viewBox', 'x2',
                  'role', 'fill-rule', 'width', 'height', 'opacity'}
    if root.tag != ns + 'svg':
        raise ValueError('Unexpected SVG root')
    for node in root.iter():
        if node.tag not in {ns + name for name in elements} or node.attrib.keys() - attributes:
            raise ValueError('Unsupported SVG content')
        for key, value in node.attrib.items():
            if key == 'href' and not re.fullmatch('#[a-zA-Z0-9_-]+', value):
                raise ValueError('External SVG reference')
            if key in {'fill', 'stroke', 'stop-color'} and not re.fullmatch(
                    r'(?:#[a-fA-F0-9]{3,8}|white|black|none|url\(#[a-zA-Z0-9_-]+\))', value):
                raise ValueError('Unreviewed SVG paint')


def check_content(path):
    # these checks supplement the exact inventory and private provenance review
    suffix = path.suffix
    with path.open('rb') as stream:
        header = stream.read(16)
    if suffix == '.svg':
        check_svg(path.read_bytes())
    elif suffix in {'.json', '.gz'}:
        import gzip
        with (gzip.open if suffix == '.gz' else open)(path, 'rb') as stream:
            data = stream.read(224 * 1024**2 + 1)
        if len(data) > 224 * 1024**2:
            raise ValueError('Catalog exceeds decoded size limit')
        def passive(pairs):
            doc = unique(pairs)
            if doc.keys() & {'opcode', 'opcodes', 'commands', 'program', 'executable', 'sourceCode'}:
                raise ValueError('Program material is quarantined')
            if 'scripts' in doc and type(doc['scripts']) is not int:
                raise ValueError('Script collection is quarantined')
            return doc
        json.loads(data.decode('utf-8'), object_pairs_hook=passive)
    elif suffix == '.png':
        with path.open('rb') as stream:
            stream.seek(-12, 2)
            end = stream.read()
        if not header.startswith(b'\x89PNG\r\n\x1a\n') or end != b'\x00\x00\x00\x00IEND\xaeB\x60\x82':
            raise ValueError('Unexpected PNG framing')
    elif suffix == '.ttf':
        import struct
        raw = path.read_bytes()
        if not header.startswith(b'\0\1\0\0') or len(raw) < 12:
            raise ValueError('Unsupported font')
        count = int.from_bytes(header[4:6], 'big')
        tags = {b'OS/2', b'cmap', b'glyf', b'head', b'hhea', b'hmtx', b'loca', b'maxp', b'name', b'post'}
        if count != len(tags) or len(raw) < 12 + 16 * count:
            raise ValueError('Unapproved font layout')
        for index in range(count):
            tag, _, start, length = struct.unpack_from('>4sIII', raw, 12 + index * 16)
            if tag not in tags or start + length > len(raw):
                raise ValueError('Unsupported font table')
            tags.remove(tag)
            if tag == b'maxp' and (length < 32 or raw[start + 26:start + 28] != b'\0\0'):
                raise ValueError('Font instruction data is outside this release')
    elif suffix == '.txt':
        if not all(map(COMMAND_LINE.fullmatch, path.read_bytes().removesuffix(b'\n').split(b'\n'))):
            raise ValueError('Unexpected command record')
    elif suffix == '.bin':
        if header.startswith((b'#!', b'\x7fELF', b'PK\x03\x04', b'\x00asm')):
            raise ValueError('Invalid binary table')
    else:
        magic = {'.wav': (b'RIFF',), '.mp3': (b'ID3', b'\xff\xfb'), '.flac': (b'fLaC',)}
        if not header.startswith(magic.get(suffix, ())) or suffix == '.wav' and header[8:12] != b'WAVE':
            raise ValueError('Unrecognized data format')


if __name__ == '__main__':
    root = Path.cwd()
    descriptor(root)
    # a runtime-only lock leaves two indexes out, so read all of them
    for name in read_indexes(root, GROUPS)['regeneration']:
        if not safe(root, name.removeprefix('reference/regeneration/').removesuffix('.json')).is_file():
            raise ValueError('Regeneration file without a tool: ' + name)
    for file, prefixes, suffixes in [
            ('withheld', ('engine/', 'tools/', 'scratch_edition/', 'zones/'), ('.py', '.ts', '.mjs')),
            ('quarantined', ('scratch_edition/records/commands/',), ('.txt', '.json')),
            ('dependencies', ('reference/turbowarp-extensions/',), ('.js', '.md', '.patch', '.json'))]:
        paths = safe(root, 'tools/assets/' + file + '.txt').read_text().splitlines()
        if paths != sorted(set(paths)) or any(
                not relative(p).startswith(prefixes) or not p.endswith(suffixes)
                or re.search('[0-9a-fA-F]{32}', p) for p in paths):
            raise ValueError('Invalid additional dependency list: ' + file)
    print('Validated release descriptor and all path indexes')
