# scratch_edition/content.py
# resolve & hash-verify all 4,880 scratch edition media files from tracked inputs, media blobs & stored sheets

import re
import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MEDIA_DIR = Path(__file__).resolve().parent / 'media'
BLOBS_DIR = MEDIA_DIR / 'blobs'
MANIFEST_PATH = MEDIA_DIR / 'manifest.json'

EXPECTED_ASSET_COUNT = 4880
# * level data 1 then 2: each pinned PNG w/ the sha256 of the record bytes it encodes, so a changed record and a
# compressor that packs the same bytes differently fail apart
def _sheet_pins():
    doc = json.loads((MEDIA_DIR / 'sheet-pins.json').read_text(encoding='utf-8'))
    if not isinstance(doc, dict) or len(doc) != 2 or any(not _is_hex(d, 64) for d in doc.values()):
        raise ValueError('Invalid sheet integrity pins')
    return doc

_HEX = frozenset('0123456789abcdef')
_FORBIDDEN_ROOTS = frozenset({'dev-docs', 'cache', 'output'})
_FORBIDDEN_ZONE_DIRS = frozenset({'builds', 'generated', 'evidence'})
_ARCHIVE_SUFFIXES = ('.sb3', '.zip')


def _is_hex(value: Any, length: int) -> bool:
    return isinstance(value, str) and len(value) == length and all(ch in _HEX for ch in value)


def _split_md5ext(md5ext: Any) -> tuple[str, str]:
    if not isinstance(md5ext, str) or '.' not in md5ext:
        raise ValueError('Invalid md5ext key')
    md5, ext = md5ext.rsplit('.', 1)
    if not _is_hex(md5, 32) or not ext or not ext.isalnum() or ext != ext.lower():
        raise ValueError('Invalid md5ext format')
    return md5, ext


# reject absolute paths, traversals, ignored trees & archives so build-time reads stay strictly tracked
def _safe_repo_path(rel: Any, *, under: str | None = None) -> Path:
    if not isinstance(rel, str) or not rel or rel.startswith('/') or '\\' in rel:
        raise ValueError(f'Invalid relative asset path: {rel!r}')
    parts = Path(rel).parts
    if any(part in {'', '.', '..'} for part in parts):
        raise ValueError(f'Unsafe asset path segment in {rel!r}')
    if parts[0] in _FORBIDDEN_ROOTS:
        raise ValueError(f'Ignored dependency path forbidden at build time: {rel!r}')
    if len(parts) >= 3 and parts[0] == 'zones' and parts[2] in _FORBIDDEN_ZONE_DIRS:
        raise ValueError(f'Build output path forbidden at build time: {rel!r}')
    if rel.lower().endswith(_ARCHIVE_SUFFIXES):
        raise ValueError(f'Archive read forbidden at build time: {rel!r}')
    if under is not None and not rel.startswith(under):
        raise ValueError(f'Extracted asset path must stay under {under!r}: {rel!r}')
    resolved = (ROOT / rel).resolve()
    base = (ROOT / under).resolve() if under is not None else ROOT.resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(f'Asset path escapes allowed root: {rel!r}')
    if not resolved.is_file():
        raise FileNotFoundError(f'Missing asset file: {rel}')
    return resolved


def _validate_bytes(expected_md5: str, entry: dict[str, Any], data: Any, origin: str) -> bytes:
    if not isinstance(data, bytes):
        raise ValueError(f'{origin}: expected bytes, got {type(data).__name__}')
    if len(data) != entry['size']:
        raise ValueError(f'{origin}: size mismatch {len(data)} != {entry["size"]}')
    if hashlib.md5(data).hexdigest() != expected_md5:
        raise ValueError(f'{origin}: md5 mismatch')
    if hashlib.sha256(data).hexdigest() != entry['sha256']:
        raise ValueError(f'{origin}: sha256 mismatch')
    return data


# name an entry by its position, since its key is the md5 of a private file
def _validate_entry(number: int, md5ext: str, entry: Any) -> str:
    _, ext = _split_md5ext(md5ext)
    if not isinstance(entry, dict):
        raise ValueError(f'Manifest entry {number} must be an object')
    source = entry.get('source')
    if source not in {'tracked', 'extracted', 'stored'}:
        raise ValueError(f'Unknown source {source!r} for manifest entry {number}')
    if not _is_hex(entry.get('sha256'), 64):
        raise ValueError(f'Invalid sha256 for manifest entry {number}')
    size = entry.get('size')
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise ValueError(f'Invalid size for manifest entry {number}: {size!r}')
    if source == 'tracked':
        _safe_repo_path(entry.get('path'))
    elif source == 'extracted':
        if not re.fullmatch(r'scratch_edition/media/blobs/media-[0-9]{5}\.' + re.escape(ext), str(entry.get('path', ''))):
            raise ValueError(f'Extracted path mismatch for manifest entry {number}')
        _safe_repo_path(entry['path'], under='scratch_edition/media/blobs/')
    return source


# verify on-disk extracted blobs match manifest 1:1 w/ no orphans or duplicated stored sheets
def _validate_blob_inventory(entries: dict[str, dict[str, Any]]) -> None:
    expected_blobs = {entry['path'] for entry in entries.values() if entry['source'] == 'extracted'}
    if not BLOBS_DIR.is_dir():
        raise FileNotFoundError('Missing media blobs directory: scratch_edition/media/blobs')
    root_resolved = ROOT.resolve()
    actual_blobs = {
        path.resolve().relative_to(root_resolved).as_posix()
        for path in BLOBS_DIR.rglob('*')
        if path.is_file() and path.name != '.DS_Store'
    }
    if actual_blobs != expected_blobs:
        missing = sorted(expected_blobs - actual_blobs)[:5]
        extra = len(actual_blobs - expected_blobs)
        raise ValueError(f'Media blob inventory mismatch: missing={missing}, {extra} unexpected files')


def _validate_manifest(doc: Any) -> dict[str, Any]:
    if not isinstance(doc, dict) or doc.get('schema') != 1:
        raise ValueError('Unsupported scratch_edition media manifest schema')
    entries = doc.get('entries')
    if not isinstance(entries, dict) or doc.get('total') != EXPECTED_ASSET_COUNT or len(entries) != EXPECTED_ASSET_COUNT:
        raise ValueError(f'Manifest must list exactly {EXPECTED_ASSET_COUNT} unique entries')
    counts = {'tracked': 0, 'extracted': 0, 'stored': 0}
    stored_keys = set()
    stored_shas = set()
    file_shas = set()
    for number, (md5ext, entry) in enumerate(entries.items(), 1):
        source = _validate_entry(number, md5ext, entry)
        counts[source] += 1
        if source == 'stored':
            stored_keys.add(md5ext)
            stored_shas.add(entry['sha256'])
        else:
            file_shas.add(entry['sha256'])
    if doc.get('counts') != counts:
        raise ValueError(f'Manifest counts {doc.get("counts")} != actual {counts}')
    if stored_keys != set(_sheet_pins()):
        raise ValueError('Manifest stored keys differ from sheet-pins.json')
    if stored_shas & file_shas:
        raise ValueError('Stored level data PNGs must not be duplicated in tracked or extracted entries')
    _validate_blob_inventory(entries)
    return doc


def manifest() -> dict[str, Any]:
    doc = json.loads(MANIFEST_PATH.read_text(encoding='utf-8'))
    return _validate_manifest(doc)


def source_paths() -> list[str]:
    doc = manifest()
    paths = {'scratch_edition/media/manifest.json', 'scratch_edition/media/sheet-pins.json'}
    paths.update(p.relative_to(ROOT).as_posix() for p in (MEDIA_DIR / 'actor-data').glob('*.json'))
    for entry in doc['entries'].values():
        if entry['source'] in {'tracked', 'extracted'}:
            paths.add(entry['path'])
    return sorted(paths)


# compare record bytes before PNG bytes, pairing pins by costume order since a new encoding changes the name
def _resolve_stored(stored_entries: dict[str, dict[str, Any]]) -> dict[str, bytes]:
    from .stored import encoding_change, sheets

    verified = {}
    for (md5ext, data_sha256), sheet in zip(_sheet_pins().items(), sheets(), strict=True):
        if sheet.data_sha256 != data_sha256:
            raise ValueError(f'{sheet.name}: records changed, their sha256 differs from the pin')
        if sheet.md5ext != md5ext:
            raise ValueError(f'{sheet.name}: pinned records encode to another PNG: ' + encoding_change(sheet))
        expected_md5, _ = _split_md5ext(md5ext)
        verified[md5ext] = _validate_bytes(expected_md5, stored_entries[md5ext], sheet.png, sheet.name)
    return verified


def assets() -> dict[str, bytes]:
    doc = manifest()
    entries = doc['entries']
    stored_entries = {md5ext: entry for md5ext, entry in entries.items() if entry['source'] == 'stored'}
    stored_bytes = _resolve_stored(stored_entries)

    resolved: dict[str, bytes] = {}
    for md5ext in sorted(entries):
        entry = entries[md5ext]
        source = entry['source']
        if source == 'stored':
            resolved[md5ext] = stored_bytes[md5ext]
            continue
        expected_md5, _ = _split_md5ext(md5ext)
        under = 'scratch_edition/media/blobs/' if source == 'extracted' else None
        path = _safe_repo_path(entry['path'], under=under)
        resolved[md5ext] = _validate_bytes(expected_md5, entry, path.read_bytes(), entry['path'])

    if len(resolved) != EXPECTED_ASSET_COUNT:
        raise ValueError(f'Resolved {len(resolved)} assets, expected {EXPECTED_ASSET_COUNT}')
    return resolved
