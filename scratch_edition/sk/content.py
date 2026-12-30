# scratch_edition/sk/content.py
# independent media manifest, extraction and scratch-sk dependency verification for scratch_edition/sk/media

import hashlib
import json
from pathlib import Path
import re
from typing import Any

from scratch_edition.sk import ASSET_LIMIT, ZONES, stored
from tools.assets import catalog

ROOT = Path(__file__).resolve().parents[2]
MEDIA_DIR = Path(__file__).resolve().parent / 'media'
BLOBS_DIR = MEDIA_DIR / 'blobs'
MANIFEST_PATH = MEDIA_DIR / 'manifest.json'
SHEET_PINS_PATH = MEDIA_DIR / 'sheet-pins.json'

_HEX = frozenset('0123456789abcdef')
_FORBIDDEN_ROOTS = frozenset({'dev-docs', 'cache', 'output', 'scratch_edition'})
_FORBIDDEN_ZONE_DIRS = frozenset({'builds', 'generated', 'evidence', 'tapes', 'intake'})
_ARCHIVE_SUFFIXES = ('.sb3', '.zip')
# * scratch-sk may only reference tracked media from BASE (shared, characters, audio) or the eight held zones
_ALLOWED_TRACKED_PREFIXES = (
    'assets/', 'web/art/', 'reference/sa3/', 'reference/s3k/', 'reference/player/',
    'reference/ending/', *(f'{folder}/{zone}/' for zone in ZONES for folder in ('reference', 'zones')),
)


def _is_hex(value: Any, length: int) -> bool:
    return isinstance(value, str) and len(value) == length and all(ch in _HEX for ch in value)


def _split_md5ext(md5ext: Any) -> tuple[str, str]:
    if not isinstance(md5ext, str) or '.' not in md5ext:
        raise ValueError('Invalid SK md5ext key')
    md5, ext = md5ext.rsplit('.', 1)
    if not _is_hex(md5, 32) or not re.fullmatch(r'[a-z0-9]+', ext) or f'.{ext}' in _ARCHIVE_SUFFIXES:
        raise ValueError(f'Invalid SK md5ext format: {md5ext!r}')
    return md5, ext


def _safe_sk_path(rel: Any, *, root: Path = ROOT, under: str | None = None, extracted: bool = False) -> Path:
    if not isinstance(rel, str) or not rel or rel.startswith('/') or '\\' in rel:
        raise ValueError(f'Invalid SK asset path: {rel!r}')
    parts = rel.split('/')
    if any(part in {'', '.', '..'} for part in parts):
        raise ValueError(f'Unsafe SK asset path segment: {rel!r}')
    if rel.lower().endswith(_ARCHIVE_SUFFIXES):
        raise ValueError(f'Archive read forbidden in SK media: {rel!r}')
    if extracted:
        if under is None or not rel.startswith(under):
            raise ValueError(f'Extracted SK blob escapes {under!r}: {rel!r}')
    else:
        if parts[0] in _FORBIDDEN_ROOTS:
            raise ValueError(f'Tracked SK asset may not read from {parts[0]}: {rel!r}')
        if not rel.startswith(_ALLOWED_TRACKED_PREFIXES):
            raise ValueError(f'Tracked SK asset is outside scratch-sk dependency scope: {rel!r}')
        if len(parts) >= 3 and parts[0] == 'zones' and parts[2] in _FORBIDDEN_ZONE_DIRS:
            raise ValueError(f'Forbidden zone output/intake path in SK media: {rel!r}')
    resolved = (root / rel).resolve()
    base = (root / under).resolve() if under is not None else root.resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(f'SK asset path escapes allowed root: {rel!r}')
    if not resolved.is_file():
        raise FileNotFoundError(f'Missing SK asset file: {rel}')
    return resolved


def _validate_bytes(expected_md5: str, entry: dict[str, Any], data: bytes, origin: str) -> bytes:
    if len(data) >= ASSET_LIMIT:
        raise ValueError(f'{origin}: size {len(data)} reaches or exceeds {ASSET_LIMIT}')
    if len(data) != entry['size']:
        raise ValueError(f'{origin}: size mismatch {len(data)} != {entry["size"]}')
    if hashlib.md5(data, usedforsecurity=False).hexdigest() != expected_md5:
        raise ValueError(f'{origin}: md5 mismatch')
    if hashlib.sha256(data).hexdigest() != entry['sha256']:
        raise ValueError(f'{origin}: sha256 mismatch')
    return data


def _sheet_pins(media_dir: Path = MEDIA_DIR) -> dict[str, str]:
    pins_path = media_dir / 'sheet-pins.json'
    doc = catalog.read(pins_path)
    if not isinstance(doc, dict) or not doc or any(not _is_hex(d, 64) for d in doc.values()):
        raise ValueError('Invalid SK sheet-pins.json')
    return doc


def _validate_entry(number: int, md5ext: str, entry: Any, *, root: Path, media_dir: Path) -> str:
    _, ext = _split_md5ext(md5ext)
    if not isinstance(entry, dict):
        raise ValueError(f'SK manifest entry {number} must be an object')
    source = entry.get('source')
    if source not in ('tracked', 'extracted', 'stored'):
        raise ValueError(f'Unknown SK source {source!r} at entry {number}')
    fields = ('source', 'sha256', 'size')
    catalog.fields(entry, fields if source == 'stored' else (*fields, 'path'))
    if not _is_hex(entry.get('sha256'), 64):
        raise ValueError(f'Invalid sha256 at SK manifest entry {number}')
    size = entry.get('size')
    if not isinstance(size, int) or isinstance(size, bool) or size < 0 or size >= ASSET_LIMIT:
        raise ValueError(f'Invalid size at SK manifest entry {number}: {size!r}')
    if source == 'tracked':
        _safe_sk_path(entry.get('path'), root=root)
    elif source == 'extracted':
        rel = str(entry.get('path', ''))
        blobs_rel = media_dir.resolve().relative_to(root.resolve()).as_posix() + '/blobs/'
        if not rel.startswith(blobs_rel) or not re.fullmatch(r'media-[0-9]{5}\.' + re.escape(ext), rel[len(blobs_rel):]):
            raise ValueError(f'SK extracted blob path mismatch at entry {number}: {rel!r}')
        _safe_sk_path(rel, root=root, under=blobs_rel, extracted=True)
    return source


def _validate_blob_inventory(entries: dict[str, dict[str, Any]], *, root: Path, media_dir: Path) -> None:
    expected = {entry['path'] for entry in entries.values() if entry['source'] == 'extracted'}
    blobs_dir = media_dir / 'blobs'
    if not expected and not blobs_dir.exists():
        return
    if not blobs_dir.is_dir():
        raise FileNotFoundError(f'Missing SK media blobs directory: {blobs_dir}')
    root_resolved = root.resolve()
    actual = {
        path.resolve().relative_to(root_resolved).as_posix()
        for path in blobs_dir.rglob('*')
        if path.is_file() and path.name != '.DS_Store'
    }
    if actual != expected:
        missing = sorted(expected - actual)[:5]
        extra = len(actual - expected)
        raise ValueError(f'SK blob inventory mismatch: missing={missing}, {extra} unexpected files')


def manifest(*, media_dir: Path = MEDIA_DIR, root: Path = ROOT) -> dict[str, Any]:
    """Load and strictly validate scratch_edition/sk/media/manifest.json."""
    doc = catalog.read(media_dir / 'manifest.json')
    catalog.fields(doc, ('schema', 'total', 'counts', 'entries'))
    if catalog.number(doc['schema']) != 1:
        raise ValueError('Unsupported SK media manifest schema')
    entries = doc.get('entries')
    if not isinstance(entries, dict) or catalog.number(doc['total']) != len(entries) or not entries:
        raise ValueError('SK manifest total does not match entries')
    counts = {'tracked': 0, 'extracted': 0, 'stored': 0}
    stored_keys, stored_shas, file_shas = set(), set(), set()
    for number, (md5ext, entry) in enumerate(entries.items(), 1):
        source = _validate_entry(number, md5ext, entry, root=root, media_dir=media_dir)
        counts[source] += 1
        if source == 'stored':
            stored_keys.add(md5ext)
            stored_shas.add(entry['sha256'])
        else:
            file_shas.add(entry['sha256'])
    catalog.fields(doc['counts'], counts)
    if any(catalog.number(doc['counts'][key]) != count for key, count in counts.items()):
        raise ValueError(f'SK manifest counts {doc.get("counts")} != actual {counts}')
    if stored_keys != set(_sheet_pins(media_dir)):
        raise ValueError('SK manifest stored keys differ from sheet-pins.json')
    if stored_shas & file_shas:
        raise ValueError('SK stored level-data PNGs must not be duplicated in tracked or extracted entries')
    _validate_blob_inventory(entries, root=root, media_dir=media_dir)
    return doc


def _resolve_stored(entries: dict[str, dict[str, Any]], *, sheets: tuple[stored.Sheet, ...],
                    media_dir: Path) -> dict[str, bytes]:
    pins = _sheet_pins(media_dir)
    verified: dict[str, bytes] = {}
    for (md5ext, data_sha256), sheet in zip(pins.items(), sheets, strict=True):
        if sheet.data_sha256 != data_sha256:
            raise ValueError(f'SK {sheet.name}: records changed, raw sha256 differs from sheet-pins.json')
        if sheet.md5ext != md5ext:
            raise ValueError(f'SK {sheet.name}: pinned records encode to another PNG: ' + stored.encoding_change(sheet))
        expected_md5, _ = _split_md5ext(md5ext)
        verified[md5ext] = _validate_bytes(expected_md5, entries[md5ext], sheet.png, sheet.name)
    return verified


def assets(*, media_dir: Path = MEDIA_DIR, records_dir: Path = stored.RECORDS_DIR, root: Path = ROOT) -> dict[str, bytes]:
    """Resolve and hash-verify every asset listed in scratch_edition/sk/media/manifest.json."""
    doc = manifest(media_dir=media_dir, root=root)
    entries = doc['entries']
    stored_bytes = _resolve_stored(entries, sheets=stored.sheets(records_dir), media_dir=media_dir)
    blobs_rel = media_dir.resolve().relative_to(root.resolve()).as_posix() + '/blobs/'

    resolved: dict[str, bytes] = {}
    for md5ext in sorted(entries):
        entry = entries[md5ext]
        source = entry['source']
        if source == 'stored':
            resolved[md5ext] = stored_bytes[md5ext]
            continue
        expected_md5, _ = _split_md5ext(md5ext)
        path = _safe_sk_path(entry['path'], root=root, under=blobs_rel if source == 'extracted' else None,
                             extracted=source == 'extracted')
        resolved[md5ext] = _validate_bytes(expected_md5, entry, path.read_bytes(), entry['path'])
    return resolved


def source_paths(*, media_dir: Path = MEDIA_DIR, root: Path = ROOT) -> list[str]:
    """Sorted repo-relative paths of all SK media inputs (manifest, pins, tracked refs & blobs)."""
    if not (media_dir / 'manifest.json').is_file():
        return []
    doc = manifest(media_dir=media_dir, root=root)
    root_resolved = root.resolve()
    paths = {
        (media_dir / 'manifest.json').resolve().relative_to(root_resolved).as_posix(),
        (media_dir / 'sheet-pins.json').resolve().relative_to(root_resolved).as_posix(),
    }
    for entry in doc['entries'].values():
        if entry['source'] in {'tracked', 'extracted'}:
            paths.add(entry['path'])
    return sorted(paths)


def runtime_paths(root: Path) -> set[str]:
    """Read only the selected campaign's validated media indexes, including local candidates."""
    folder = catalog.sk_candidate_root(root) or root
    names = set()
    groups = (*catalog.BASE, *(f'zones/{zone}' for zone in ZONES))
    for paths in catalog.read_indexes(folder, groups).values():
        for name in paths:
            _safe_sk_path(name, root=root)
            names.add(name)
    return names


def _overlap(first: Path, second: Path) -> bool:
    return first.is_relative_to(second) or second.is_relative_to(first)


def _index_allowed_tracked(root: Path, destinations: list[Path]) -> dict[tuple[int, str], str]:
    """Check all indexed paths before filtering or deduplicating tracked media."""
    folders = [Path(folder.relative_to(root).as_posix().casefold()) for folder in destinations]
    if len(folders) == 2 and _overlap(*folders):
        raise ValueError('SK records and media directories must be disjoint')
    indexed = {}
    for name in sorted(runtime_paths(root)):
        path = catalog.safe(root, name)
        if any(_overlap(Path(name.casefold()), folder) for folder in folders):
            raise ValueError(f'SK destination overlaps tracked input: {name}')
        if path.suffix not in {'.svg', '.png', '.wav', '.mp3'}:
            continue
        data = path.read_bytes()
        indexed.setdefault((len(data), hashlib.sha256(data).hexdigest()), name)
    return indexed


def _plan_media(asset_bytes, pins, tracked_index, blobs_dir, root):
    entries: dict[str, dict[str, Any]] = {}
    counts = {'tracked': 0, 'extracted': 0, 'stored': 0}
    blobs: dict[str, bytes] = {}
    stored_shas = {hashlib.sha256(asset_bytes[key]).hexdigest() for key in pins}

    for md5ext in sorted(asset_bytes):
        payload = asset_bytes[md5ext]
        expected_md5, ext = _split_md5ext(md5ext)
        if len(payload) >= ASSET_LIMIT:
            raise ValueError(f'SK asset {md5ext} is {len(payload)} bytes, reaching limit {ASSET_LIMIT}')
        if hashlib.md5(payload, usedforsecurity=False).hexdigest() != expected_md5:
            raise ValueError(f'SK asset {md5ext} bytes do not match md5')
        digest = hashlib.sha256(payload).hexdigest()

        if md5ext in pins:
            entries[md5ext] = {'source': 'stored', 'size': len(payload), 'sha256': digest}
            counts['stored'] += 1
            continue
        if digest in stored_shas:
            raise ValueError('SK stored level-data PNG duplicated in other media')

        tracked_path = tracked_index.get((len(payload), digest))
        if tracked_path is not None:
            entries[md5ext] = {'source': 'tracked', 'path': tracked_path, 'size': len(payload), 'sha256': digest}
            counts['tracked'] += 1
            continue

        if len(blobs) >= 99_999:
            raise ValueError('SK media exceeds five-digit blob numbering')
        path = blobs_dir / f'media-{len(blobs) + 1:05d}.{ext}'
        blobs['blobs/' + path.name] = payload
        entries[md5ext] = {'source': 'extracted', 'path': path.relative_to(root).as_posix(),
                           'size': len(payload), 'sha256': digest}
        counts['extracted'] += 1
    return {'schema': 1, 'total': len(entries), 'counts': counts, 'entries': entries}, blobs


def extract_media(
    asset_bytes: dict[str, bytes],
    sheets: tuple[stored.Sheet, ...],
    *,
    media_dir: Path = MEDIA_DIR,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Write scratch_edition/sk/media/{manifest.json,sheet-pins.json,blobs/} deterministically."""
    return extract_inventory(asset_bytes, sheets, media_dir=media_dir, root=root)


def extract_inventory(asset_bytes, sheets, *, media_dir: Path, root: Path,
                      records: tuple[Path, dict[str, bytes]] | None = None) -> dict[str, Any]:
    """Plan a complete extraction before installing any records, pins or blobs."""
    base = root.absolute()
    root = root.resolve()
    media_dir = catalog.safe(root, media_dir.absolute().relative_to(base).as_posix())
    inventory = {}
    if records is not None:
        records_dir, files = records
        records_dir = catalog.safe(root, records_dir.absolute().relative_to(base).as_posix())
        stored.validate_record_sheets(files, tuple(sheets))
        inventory[records_dir] = files
    tracked_index = _index_allowed_tracked(root, [media_dir, *inventory])
    pins = {sheet.md5ext: sheet.data_sha256 for sheet in sheets}
    if not pins or len(pins) != len(sheets):
        raise ValueError('Missing or duplicate SK sheet pins')
    for sheet in sheets:
        if (not sheet.md5ext.endswith('.png') or not _is_hex(sheet.data_sha256, 64)
                or asset_bytes.get(sheet.md5ext) != sheet.png):
            raise ValueError(f'Invalid SK sheet or missing asset: {sheet.name}')

    doc, outputs = _plan_media(asset_bytes, pins, tracked_index, media_dir / 'blobs', root)
    outputs['sheet-pins.json'] = (json.dumps(pins, indent=2) + '\n').encode()
    outputs['manifest.json'] = (json.dumps(doc, indent=2) + '\n').encode()
    inventory[media_dir] = outputs
    stored.install_inventory(inventory)
    return doc
