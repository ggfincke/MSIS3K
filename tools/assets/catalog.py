# tools/assets/catalog.py
# validate public path indexes and the corresponding private inventory before any file access

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import unicodedata

ZONES_S3 = ('angel-island', 'carnival-night', 'hydrocity', 'icecap', 'launch-base', 'marble-garden')
# source rows and decoded placement counts are independent of issuer order and displayed acts
SK_MAPS = {
    'mushroom-hill': ((14, 589, 360), (15, 554, 338)),
    'flying-battery': ((8, 420, 299), (9, 440, 259)),
    'sandopolis': ((16, 599, 383), (17, 490, 284)),
    'lava-reef': ((18, 609, 331), (19, 455, 281), (44, 35, 52)),
    'hidden-palace': ((45, 43, 33),),
    'sky-sanctuary': ((20, 213, 179), (21, 5, 0)),
    'death-egg': ((22, 365, 278), (23, 494, 198), (46, 0, 0)),
    'doomsday': ((24, 477, 194),),
}
ZONES_SK = tuple(SK_MAPS)
SK_ACTS = tuple((zone, act) for zone, maps in SK_MAPS.items() for act in range(1, len(maps) + 1))
SK_HELPERS = frozenset((
    'scratch_edition/actor.py', 'scratch_edition/blocks.py', 'scratch_edition/stored.py',
    'scratch_edition/sk/__init__.py', 'scratch_edition/sk/content.py', 'scratch_edition/sk/stored.py',
))
ZONES = (*ZONES_S3, *ZONES_SK)
BASE = ('shared', 'characters', 'audio')
RUNTIME_S3 = (*BASE, *('zones/' + zone for zone in ZONES_S3))
RUNTIME = (*BASE, *('zones/' + zone for zone in ZONES))
# original six-zone compact campaign stays independent of &K additions
COMPACT = (*RUNTIME_S3, 'scratch-edition')
COMPACT_SK = (*BASE, *('zones/' + zone for zone in ZONES_SK), 'scratch-sk')
GROUPS_S3 = (*COMPACT, 'regeneration')
GROUPS = (*RUNTIME, 'scratch-edition', 'scratch-sk', 'regeneration')
# format 2 is runtime-only v1, format 3 is 6-zone full (v2..v3), format 4 adds the lock-on maps & scratch-sk
FORMATS = {2: (RUNTIME_S3, ()), 3: (GROUPS_S3, COMPACT), 4: (GROUPS, COMPACT)}
FORMAT_SK = {2: (), 3: (), 4: COMPACT_SK}
FORMAT_ZONES = {2: ZONES_S3, 3: ZONES_S3, 4: ZONES}
FORMAT_RUNTIME = {2: RUNTIME_S3, 3: RUNTIME_S3, 4: RUNTIME}
# * the only compiled program records a bundle may hold, each by its exact name
COMMANDS = frozenset('scratch_edition/records/commands/' + name for name in (
    *(f'act-{zone}-{act}.txt' for zone in ZONES_S3 for act in (1, 2)), 'dictionary.txt', 'lookups.json', 'program.txt'))
COMMANDS_SK = frozenset('scratch_edition/sk/records/commands/' + name for name in (
    *(f'act-{zone}-{act}.txt' for zone, act in SK_ACTS), 'dictionary.txt', 'lookups.json', 'program.txt'))
COMMAND_LINE = re.compile(rb'@[0-9]+|[0-9]+ (?:-?[0-9]+(?:\.[0-9]+)?|"[ ./0-9A-Za-z_-]{0,64}")')
# one file per preparation tool, named after it, so no original game file fits
REGENERATION = re.compile(
    r'reference/regeneration/(?:tools/media|zones/(?:' + '|'.join(ZONES) + r')/intake)/[a-z0-9_-]+\.(?:py|mjs)\.json')
SPINDASH = 'tools/media/prepare-advance-spindash.mjs'
DATA = {'.png', '.wav', '.mp3', '.flac', '.json', '.bin', '.unc', '.ttf', '.svg'}
RESERVED = re.compile(r'^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', re.I)
CANDIDATE_LOCK_FIELDS = (
    'candidate', 'trial', 'format', 'baseFormat', 'baseVersion', 'baseManifest',
    'version', 'manifest', 'groups', 'compact', 'compactSk',
    'added', 'updated', 'removed', 'excludedLocalEdits',
)
CANDIDATE_MANIFEST_FIELDS = (
    'candidate', 'trial', 'format', 'baseFormat', 'baseVersion', 'baseManifest', 'version', 'entries',
)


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


def candidate_directory(root):
    # a staged descriptor always wins, including when it is broken and must fail inspection
    try:
        (root / 'candidate.json').lstat()
    except FileNotFoundError:
        directory = os.environ.get('MSIS3_ASSET_CANDIDATE')
        return Path(os.path.abspath(root / directory)) if directory else None
    return root


def sk_candidate_root(root):
    root = candidate_directory(root)
    if root is None:
        return None
    if not safe(root, 'candidate.json').is_file():
        raise ValueError('Expected a regular campaign candidate descriptor')
    return root


def data_path(key, name):
    relative(name)
    if key not in GROUPS:
        raise ValueError('Invalid bundle key')
    if key == 'scratch-edition' and name in COMMANDS:
        return
    if key == 'scratch-sk' and name in COMMANDS_SK:
        return
    suffix = PurePosixPath(name).suffix
    if suffix not in DATA and not name.endswith('/media-catalog.json.gz'):
        raise ValueError(f'Unexpected input type: {name}')
    if re.search(r'[0-9a-fA-F]{32}', name):
        raise ValueError('Use a logical media name')
    if key.startswith('zones/'):
        zone = key.split('/')[1]
        valid = (name.startswith(key + '/') and not re.search(
            r'/(?:tapes|builds|generated|evidence|intake)/|/manifest\.json$', name)
            or name.startswith(f'reference/{zone}/decoded/') and suffix in {'.bin', '.json', '.unc'}
            or zone in SK_MAPS and name in {f'reference/{zone}/source-inventory-act{i}.json'
                                             for i in range(1, len(SK_MAPS[zone]) + 1)}
            or name.startswith(f'reference/{zone}/music-rom/') and suffix in {'.flac', '.wav'})
    elif key == 'audio':
        valid = (name.startswith(('assets/', 'reference/s3k/music-rom/', 'reference/s3k/sonic3-sfx/',
                                  'reference/player/sonic-unleashed-')) and suffix in {'.wav', '.flac', '.json'})
    elif key == 'scratch-edition':
        valid = name.startswith(('scratch_edition/media/', 'scratch_edition/records/'))
        if '/commands/' in name:
            valid = False
    elif key == 'scratch-sk':
        valid = name.startswith(('scratch_edition/sk/media/', 'scratch_edition/sk/records/'))
        if '/commands/' in name:
            valid = False
    elif key == 'regeneration':
        valid = REGENERATION.fullmatch(name)
    elif key == 'shared' and name.startswith('reference/ending/'):
        valid = (name == 'reference/ending/source-inventory-act1.json'
                 or name.startswith('reference/ending/decoded/act1/') and suffix in {'.bin', '.json', '.unc'})
    else:
        valid = name.startswith(('assets/', 'web/art/', 'reference/sa3/', 'reference/s3k/tables/'))
    if not valid:
        raise ValueError(f'Unexpected input destination: {name}')


def index_path(key):
    if key not in GROUPS:
        raise ValueError('Invalid bundle key')
    return 'tools/assets/paths/' + key.replace('/', '-') + '.txt'


def require_sk_inputs(groups):
    # partial zone selections can omit the shared scene
    if not groups or not all(groups.values()):
        raise ValueError('Missing or empty asset group')
    if set(RUNTIME) <= groups.keys():
        if 'reference/ending/source-inventory-act1.json' not in groups['shared']:
            raise ValueError('Missing decoded ending inventory for row 27')
    if 'scratch-sk' in groups:
        if not set(COMPACT_SK) <= groups.keys():
            raise ValueError('Missing scratch-sk dependency groups')
        required = COMMANDS_SK | {'scratch_edition/sk/records/directory.json',
                                  'scratch_edition/sk/media/manifest.json', 'scratch_edition/sk/media/sheet-pins.json'}
        if missing := required.difference(groups['scratch-sk']):
            raise ValueError('Missing scratch-sk input: ' + min(missing))
    if 'regeneration' in groups and f'reference/regeneration/{SPINDASH}.json' not in groups['regeneration']:
        raise ValueError('Missing advance spin-dash regeneration input')


def lock_format(root):
    # read the checkout lock's format when present and valid, without hiding corruption elsewhere
    path = root / 'assets.lock.json'
    if not path.is_file() or path.is_symlink():
        return None
    try:
        doc = read(safe(root, 'assets.lock.json'))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    fmt = doc.get('format')
    return fmt if type(fmt) is int and fmt in FORMATS else None


def selection(zone, fmt=None):
    runtime = FORMAT_RUNTIME[fmt] if fmt in FORMAT_RUNTIME else RUNTIME
    if zone in (None, 'multi'):
        return runtime
    if zone == 'compact':
        return COMPACT
    if zone == 'scratch-sk':
        return COMPACT_SK
    if zone == 'verification':
        return (*RUNTIME, 'scratch-sk', 'regeneration')
    if zone == 'regeneration':
        return ('regeneration',)
    requested = zone.split(',')
    if not set(requested) <= {*ZONES, 'multi'} or len(set(requested)) != len(requested):
        raise ValueError('Unknown or repeated zone')
    if 'multi' in requested:
        extra = tuple('zones/' + name for name in ZONES if name in requested and 'zones/' + name not in runtime)
        return (*runtime, *extra)
    return (*BASE, *('zones/' + name for name in ZONES if name in requested))


def withheld(root, zone, fmt=None):
    # compact sources & preparation tools cannot satisfy a runtime import
    if fmt is None:
        fmt = lock_format(root)
    paths = safe(root, 'tools/assets/withheld.txt').read_text().splitlines()
    prefixes = ['engine/', *(key + '/' for key in selection(zone, fmt) if key.startswith('zones/'))]
    campaign = zone in (None, 'compact', 'verification') or (zone is not None and 'multi' in zone.split(','))
    if campaign:
        prefixes.append('zones/multi/')
    if zone in ('scratch-sk', 'verification'):
        prefixes.append('scratch_edition/sk/')

    def required(path):
        if zone in ('scratch-sk', 'verification') and path in SK_HELPERS:
            return True
        if zone == 'regeneration' or zone == 'verification' and ('/intake/' in path or path.startswith('tools/media/')):
            return path == 'engine/core/tables.py' or path.endswith(('.py', '.mjs')) and (
                path.startswith('tools/media/') or '/intake/' in path)
        if path == 'tools/build/multi_zone.py':
            return campaign
        if zone == 'compact' and path.startswith('scratch_edition/') and not path.startswith('scratch_edition/sk/'):
            return '/intake/' not in path and path.endswith('.py')
        return path.startswith(tuple(prefixes)) and '/intake/' not in path and path.endswith('.py')

    blocked = {path for path in paths if required(path)}
    index = safe(root, 'tools/assets/source-allowlist.txt')
    for path in index.read_text().splitlines():
        if required(path) and not safe(root, path).is_file():
            blocked.add(path)
    return sorted(blocked)


def descriptor(root, keys=None):
    lock = read(safe(root, 'assets.lock.json'))
    fmt = lock.get('format') if type(lock) is dict else None
    expected_fields = ('format', 'version', 'manifest', 'groups', 'compact', 'compactSk') if fmt == 4 else (
        'format', 'version', 'manifest', 'groups', 'compact')
    fields(lock, expected_fields)
    groups, compact = FORMATS.get(number(lock['format']), (None, ()))
    compact_sk = FORMAT_SK.get(lock['format'], ())
    if groups is None or lock['compact'] != list(compact):
        raise ValueError('Incompatible asset format or compact dependencies')
    if lock['format'] == 4 and lock['compactSk'] != list(compact_sk):
        raise ValueError('Incompatible asset format or scratch-sk dependencies')
    if keys is None:
        keys = groups
    if not set(keys) <= set(groups):
        missing = sorted(set(keys) - set(groups))
        raise ValueError(f"Requested groups are unavailable in format {lock['format']} release: {', '.join(missing)}")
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
    if fmt == 4 and indexes:
        require_sk_inputs(indexes)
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


def validate_candidate(folder, base_lock, *, staged_keys=None, selected_keys=None):
    # verify a local non-publishable candidate directory against the checkout's real pinned release
    meta = read(safe(folder, 'candidate.json'))
    fields(meta, CANDIDATE_LOCK_FIELDS)
    if meta['candidate'] is not True or meta['trial'] is not True:
        raise ValueError('Candidate descriptor must be marked non-publishable (candidate and trial)')
    fmt = number(meta['format'])
    groups_for_fmt, compact = FORMATS.get(fmt, (None, ()))
    if groups_for_fmt is None or fmt < number(base_lock['format']):
        raise ValueError('Incompatible candidate asset format')
    if base_lock['manifest'] is None:
        raise ValueError('Candidate requires a pinned base release')
    if (meta['baseFormat'] != base_lock['format'] or meta['baseVersion'] != base_lock['version']
            or meta['baseManifest'] != base_lock['manifest']
            or meta['version'] != f"{base_lock['version']}+candidate"):
        raise ValueError('Candidate does not match this checkout\'s pinned release')
    digest(meta['manifest'])
    cand_groups = meta['groups']
    if type(cand_groups) is not dict or not cand_groups:
        raise ValueError('Invalid candidate groups')
    base_groups = set(base_lock['groups'])
    if not base_groups <= set(cand_groups) or not set(cand_groups) <= set(groups_for_fmt):
        raise ValueError('Candidate groups are incompatible with base release or format')
    if 'scratch-sk' in cand_groups and not set(COMPACT_SK) <= set(cand_groups):
        raise ValueError('Candidate scratch-sk group requires all eight lock-on zones and shared inputs')
    for key, count in cand_groups.items():
        if not number(count):
            raise ValueError('Empty or invalid candidate group: ' + key)
    expected_compact = list(compact) if 'scratch-edition' in cand_groups else []
    expected_sk = list(COMPACT_SK) if 'scratch-sk' in cand_groups else []
    if meta['compact'] != expected_compact or meta['compactSk'] != expected_sk:
        raise ValueError('Incompatible candidate compact dependencies')
    for list_field in ('added', 'updated', 'removed', 'excludedLocalEdits'):
        items = meta[list_field]
        if type(items) is not list or items != sorted(set(items)) or any(not isinstance(p, str) for p in items):
            raise ValueError('Invalid candidate list field: ' + list_field)
        for item in items:
            relative(item)
    keys = tuple(key for key in groups_for_fmt if key in cand_groups)
    requested = staged_keys if staged_keys is not None else selected_keys
    if requested is not None:
        if missing := set(requested) - set(keys):
            raise ValueError('Candidate lacks required groups: ' + ', '.join(sorted(missing)))
        keys = requested
    indexes = read_indexes(folder, keys)
    if fmt == 4 and indexes:
        require_sk_inputs(indexes)
    for key, names in indexes.items():
        if len(names) != cand_groups[key]:
            raise ValueError('Invalid candidate index: ' + key)
    # isolated stages only carry the selected indexes and store both manifests by digest
    manifest_path = safe(folder, 'manifest.json' if staged_keys is None else f"cache/assets/{meta['manifest']}.json")
    if sha(manifest_path) != meta['manifest']:
        raise ValueError('Candidate manifest digest mismatch')
    doc = read(manifest_path)
    fields(doc, (*CANDIDATE_MANIFEST_FIELDS, 'sourceDigests') if fmt == 4 else CANDIDATE_MANIFEST_FIELDS)
    if fmt == 4:
        if not isinstance(doc['sourceDigests'], dict) or not doc['sourceDigests']:
            raise ValueError('Missing candidate source digests')
        for name, checksum in doc['sourceDigests'].items():
            if name not in ('.nvmrc', '.python-version'):
                relative(name)
            digest(checksum)
    for field in ('candidate', 'trial', 'format', 'baseFormat', 'baseVersion', 'baseManifest', 'version'):
        if doc[field] != meta[field]:
            raise ValueError('Candidate manifest metadata mismatch: ' + field)
    fields(doc['entries'], cand_groups)
    for key, names in indexes.items():
        rows = doc['entries'][key]
        fields(rows, names)
        for record in rows.values():
            if not isinstance(record, list) or len(record) != 2:
                raise ValueError('Invalid candidate asset record')
            number(record[0])
            digest(record[1])
    return meta, doc, indexes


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
    elif suffix in {'.bin', '.unc'}:
        if header.startswith((b'#!', b'\x7fELF', b'PK\x03\x04', b'\x00asm')):
            raise ValueError('Invalid binary table')
    else:
        magic = {'.wav': (b'RIFF',), '.mp3': (b'ID3', b'\xff\xfb'), '.flac': (b'fLaC',)}
        if not header.startswith(magic.get(suffix, ())) or suffix == '.wav' and header[8:12] != b'WAVE':
            raise ValueError('Unrecognized data format')


if __name__ == '__main__':
    root = Path.cwd()
    lock, _ = descriptor(root)
    # a runtime-only lock leaves compact & regeneration indexes out, so check its generation's full group set
    full_groups = GROUPS_S3 if lock['format'] in (2, 3) else GROUPS
    for name in read_indexes(root, full_groups)['regeneration']:
        if not safe(root, name.removeprefix('reference/regeneration/').removesuffix('.json')).is_file():
            raise ValueError('Regeneration file without a tool: ' + name)
    for file, prefixes, suffixes in [
            ('withheld', ('engine/', 'tools/', 'scratch_edition/', 'zones/'), ('.py', '.ts', '.mjs')),
            ('quarantined', ('scratch_edition/records/commands/', 'scratch_edition/sk/records/commands/'), ('.txt', '.json')),
            ('dependencies', ('reference/turbowarp-extensions/',), ('.js', '.md', '.patch', '.json'))]:
        paths = safe(root, 'tools/assets/' + file + '.txt').read_text().splitlines()
        if paths != sorted(set(paths)) or any(
                not relative(p).startswith(prefixes) or not p.endswith(suffixes)
                or re.search('[0-9a-fA-F]{32}', p) for p in paths):
            raise ValueError('Invalid additional dependency list: ' + file)
    print('Validated release descriptor and all path indexes')
