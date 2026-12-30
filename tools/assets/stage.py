# tools/assets/stage.py
# materialize an isolated runtime build stage without symlinks, hardlinks or unreviewed files

import argparse
from dataclasses import dataclass
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile

if __package__:
    from . import catalog, check_source, evidence, extensions, library
else:
    import catalog
    import check_source
    import evidence
    import extensions
    import library

ROOT = Path(__file__).resolve().parents[2]
REQUIRED_ROOT_FILES = frozenset({'assets.lock.json', '.nvmrc', 'package.json'})
OPTIONAL_ROOT_FILES = frozenset({'.python-version', 'CREDITS.md'})
ALLOWED_ROOT_DOTFILES = frozenset({'.nvmrc', '.python-version'})
PROTECTED_SUBDIRS = ('zones', 'assets', 'reference', 'engine', 'tools', 'scratch_edition', 'cache', '.git')
SCOPES = ('runtime', 'zone', 'compact', 'scratch-sk', 'verification')
COPY_CHUNK_BYTES = 256 * 1024
FRAME_BUCKET_RE = re.compile(r'^[0-9a-f]{2}$')
FRAME_ENTRY_RE = re.compile(r'^[0-9a-f]{64}$')
HEX32_RE = re.compile(r'[0-9a-fA-F]{32}')
DEPENDENCY_SUFFIXES = ('.js', '.md', '.patch', '.json')
CFR_FALLBACK_ERRNOS = frozenset({
    errno.EXDEV,
    errno.ENOSYS,
    errno.EINVAL,
    errno.EOPNOTSUPP,
    errno.EPERM,
    errno.EACCES,
})


@dataclass(frozen=True)
class AssetItem:
    # one asset entry to materialize into the stage, with optional hash verification & base-bundle fallback
    path: str
    size: int
    sha256: str | None = None
    group: str | None = None
    must_match_disk: bool = False


@dataclass(frozen=True)
class StagePlan:
    # validated file lists and pinned or candidate metadata ready to materialize into an empty stage
    source_files: tuple[str, ...]
    dependency_files: tuple[str, ...]
    asset_records: tuple[tuple[str, int], ...]
    manifest_rel: str
    manifest_bytes: bytes
    mode: str = 'pinned'
    scope: str = 'runtime'
    groups: tuple[str, ...] = ()
    asset_items: tuple[AssetItem, ...] = ()
    candidate_source_files: tuple[str, ...] = ()
    written_files: tuple[tuple[str, bytes, int], ...] = ()
    base_bundles: dict[str, dict] | None = None
    base_version: str | None = None
    base_manifest: str | None = None
    candidate_version: str | None = None
    candidate_manifest_rel: str | None = None
    excluded_local_edits: tuple[str, ...] = ()
    source_hashes: dict[str, str] | None = None
    evidence_entries: dict | None = None


def _lstat_or_none(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _safe_dir(path: Path, message: str) -> Path:
    try:
        resolved = path.resolve()
    except RuntimeError as error:
        raise ValueError(message) from error
    if path.is_symlink() or resolved != path:
        raise ValueError(message)
    info = _lstat_or_none(path)
    if info is not None and not stat.S_ISDIR(info.st_mode):
        raise ValueError(message)
    return path


def _validate_source_root(source_root: Path) -> Path:
    root = _safe_dir(source_root, 'Refusing a linked or invalid source root')
    if not root.is_dir():
        raise ValueError('Source root directory does not exist')
    return root


def _check_stage_not_protected(stage_dir: Path, source_root: Path) -> None:
    if stage_dir == source_root or source_root.is_relative_to(stage_dir):
        raise ValueError(f'Stage directory conflicts with source root: {stage_dir}')
    for name in PROTECTED_SUBDIRS:
        if stage_dir.is_relative_to(source_root / name):
            raise ValueError(f'Stage directory must stay outside {name}/: {stage_dir}')


def _resolve_absent_stage(stage_dir: Path) -> Path:
    missing: list[str] = []
    current = stage_dir
    while _lstat_or_none(current) is None:
        if current.parent == current:
            raise ValueError(f'Invalid stage path: {stage_dir}')
        missing.append(current.name)
        current = current.parent
    info = _lstat_or_none(current)
    if info is None or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f'Stage ancestor is not a real directory: {current}')
    resolved = current.resolve()
    for part in reversed(missing):
        if part in ('', '.', '..'):
            raise ValueError(f'Unsafe stage path component: {part!r}')
        resolved = resolved / part
    return resolved


def _validate_stage_dir(stage_dir: Path, source_root: Path) -> tuple[Path, bool]:
    stage_path = Path(os.path.abspath(stage_dir))
    info = _lstat_or_none(stage_path)
    if info is None:
        resolved = _resolve_absent_stage(stage_path)
        _check_stage_not_protected(resolved, source_root)
        return resolved, False
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f'Stage path exists and is not a real directory: {stage_path}')
    resolved = _safe_dir(stage_path, f'Refusing a linked stage directory: {stage_path}')
    _check_stage_not_protected(resolved, source_root)
    with os.scandir(resolved) as entries:
        if next(entries, None) is not None:
            raise ValueError(f'Stage directory must be empty: {resolved}')
    return resolved, True


def _validate_stage_rel(rel: str, allow_root_dotfile: bool = False) -> str:
    if allow_root_dotfile and rel in ALLOWED_ROOT_DOTFILES:
        return rel
    return catalog.relative(rel)


def _verify_parent_chain(root: Path, rel: str, cache: set[str]) -> None:
    parent = rel.rpartition('/')[0]
    if not parent or parent in cache:
        return
    prefix = ''
    for part in parent.split('/'):
        prefix = f'{prefix}/{part}' if prefix else part
        if prefix in cache:
            continue
        info = _lstat_or_none(root / prefix)
        if info is None:
            raise ValueError(f'Missing source directory: {prefix}')
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f'Link in path: {rel}')
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f'Non-directory in path: {rel}')
        cache.add(prefix)


def _open_regular_readonly(path: Path, rel: str) -> tuple[int, os.stat_result]:
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError(f'Link in path: {rel}') from error
        if error.errno == errno.ENOENT:
            raise ValueError(f'Missing source file: {rel}') from error
        raise
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f'Not a regular file: {rel}')
        return fd, info
    except Exception:
        os.close(fd)
        raise


def _read_regular_bytes(root: Path, rel: str, allow_root_dotfile: bool = False) -> bytes:
    _validate_stage_rel(rel, allow_root_dotfile=allow_root_dotfile)
    _verify_parent_chain(root, rel, set())
    fd, _ = _open_regular_readonly(root / rel, rel)
    with os.fdopen(fd, 'rb') as stream:
        return stream.read()


def _campaign_manifest(source_root: Path, runtime_zones: tuple[str, ...]) -> tuple[dict, bytes]:
    data = _read_regular_bytes(source_root, 'zones/multi/manifest.json')
    manifest = json.loads(data.decode('utf-8'))
    zones = manifest.get('zones') if isinstance(manifest, dict) else None
    if not isinstance(zones, list) or not zones:
        raise ValueError('zones/multi/manifest.json must contain a non-empty zones array')
    seen = set()
    for entry in zones:
        zone = entry.get('id') if isinstance(entry, dict) else None
        if zone not in catalog.ZONES:
            raise ValueError(f'Unapproved runtime zone id: {zone!r}')
        if zone in seen:
            raise ValueError(f'Duplicate runtime zone id: {zone}')
        seen.add(zone)
    # a six-zone release or compact stage must not ask the loader for a seventh zone
    if not seen.issubset(runtime_zones):
        manifest['zones'] = [entry for entry in zones if entry['id'] in runtime_zones]
        if not manifest['zones']:
            raise ValueError('No campaign zones available for this stage')
        data = (json.dumps(manifest, indent=2) + '\n').encode('utf-8')
    return manifest, data


def _resolve_zone_ids(source_root: Path, zone_ids: list[str] | None, runtime_zones: tuple[str, ...]) -> tuple[str, ...]:
    if not zone_ids:
        manifest, _ = _campaign_manifest(source_root, runtime_zones)
        return tuple(entry['id'] for entry in manifest['zones'])
    seen: set[str] = set()
    allowed = set(runtime_zones)
    resolved: list[str] = []
    for zone_id in zone_ids:
        if not isinstance(zone_id, str) or zone_id not in allowed:
            raise ValueError(f'Unapproved runtime zone id: {zone_id!r}')
        if zone_id in seen:
            raise ValueError(f'Duplicate runtime zone id: {zone_id}')
        seen.add(zone_id)
        resolved.append(zone_id)
    return tuple(resolved)


def _require_campaign(root, zones):
    manifest, _ = _campaign_manifest(root, zones)
    maps = catalog.read(catalog.safe(root, 'engine/maps.json'))['zones']
    if [entry['id'] for entry in manifest['zones']] != [zone['id'] for zone in maps] or {
            zone['id'] for zone in maps} != set(zones):
        raise ValueError('Incomplete or out-of-order combined campaign')


def _load_pinned_manifest(source_root: Path, lock: dict, indexes: dict) -> tuple[str, bytes, dict]:
    manifest_sha = lock.get('manifest')
    if manifest_sha is None:
        raise ValueError('Source preview has no approved asset release; cannot materialize pinned manifest')
    catalog.digest(manifest_sha)
    cache_dir = _safe_dir(source_root / 'cache', 'Refusing a linked cache directory')
    _safe_dir(cache_dir / 'assets', 'Refusing a linked asset cache directory')
    manifest_rel = f'cache/assets/{manifest_sha}.json'
    raw = _read_regular_bytes(source_root, manifest_rel)
    if hashlib.sha256(raw).hexdigest() != manifest_sha:
        raise ValueError('Pinned cached manifest digest mismatch: ' + manifest_rel)
    parsed = json.loads(raw.decode('utf-8'), object_pairs_hook=catalog.unique)
    doc = catalog.validate(parsed, lock, indexes)
    return manifest_rel, raw, doc


def _load_dependencies(source_root: Path) -> tuple[str, ...]:
    raw = _read_regular_bytes(source_root, 'tools/assets/dependencies.txt').decode('utf-8')
    paths = raw.splitlines()
    if not paths or paths != sorted(set(paths)):
        raise ValueError('Invalid tools/assets/dependencies.txt')
    for path in paths:
        if (not catalog.relative(path).startswith('reference/turbowarp-extensions/')
                or not path.endswith(DEPENDENCY_SUFFIXES)
                or HEX32_RE.search(path)):
            raise ValueError('Invalid dependency path: ' + path)
    expected = {f'{extensions.TARGET_REL}/{name}' for name in extensions.ALL_FILES}
    if set(paths) != expected:
        raise ValueError('tools/assets/dependencies.txt differs from pinned extension inventory')
    missing, invalid = library.check_extensions(source_root)
    if missing or invalid:
        raise ValueError('Pinned third-party extension check failed before staging')
    return tuple(paths)


def _allowlisted_stage_path(
    path: str,
    index_paths: frozenset[str],
    zone_prefixes: tuple[str, ...],
    scope: str = 'runtime',
    include_index_files: bool = True,
) -> bool:
    if path in REQUIRED_ROOT_FILES or path in OPTIONAL_ROOT_FILES:
        return True
    if path.startswith('engine/'):
        return True
    if scope == 'verification' and path.startswith(('web/', 'zones/multi/', *zone_prefixes)):
        return True
    if path.startswith('tools/'):
        if path.startswith('tools/assets/paths/'):
            return include_index_files and path in index_paths
        if scope in ('compact', 'scratch-sk', 'verification'):
            return True
        return not path.startswith('tools/compact/')
    if scope == 'compact' and path.startswith('scratch_edition/'):
        return not path.startswith(('scratch_edition/sk/', 'scratch_edition/media/', 'scratch_edition/records/'))
    if scope in ('scratch-sk', 'verification') and path.startswith('scratch_edition/'):
        if path.startswith('scratch_edition/sk/'):
            return not path.startswith(('scratch_edition/sk/media/', 'scratch_edition/sk/records/'))
        return path in catalog.SK_HELPERS
    if scope in ('runtime', 'compact') and path.startswith('zones/multi/'):
        return not path.startswith('zones/multi/tapes/') and '/intake/' not in path
    for prefix in zone_prefixes:
        if path.startswith(prefix):
            return not path.startswith(prefix + 'tapes/') and '/intake/' not in path
    return False


def _select_allowlist_sources(
    source_root: Path,
    zone_ids: tuple[str, ...],
    selected_keys: tuple[str, ...],
    staged_zones: tuple[str, ...],
    scope: str = 'runtime',
    include_index_files: bool = True,
    extra_sources: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    raw = _read_regular_bytes(source_root, check_source.ALLOWLIST_PATH).decode('utf-8')
    allowlist = check_source.parse_allowlist(raw)
    index_paths = frozenset(catalog.index_path(key) for key in selected_keys)
    required = set(REQUIRED_ROOT_FILES) | {
        check_source.ALLOWLIST_PATH,
        'tools/assets/withheld.txt',
        'tools/assets/dependencies.txt',
        'tools/core/turbowarp-extensions.mjs',
        *(f'zones/{zone_id}/manifest.json' for zone_id in zone_ids),
    }
    if scope in ('runtime', 'compact', 'verification'):
        required.add('zones/multi/manifest.json')
    if scope == 'verification':
        required.update(('web/index.html', 'engine/maps.json', 'tools/assets/quarantined.txt'))
    if scope in ('scratch-sk', 'verification'):
        required.update(catalog.SK_HELPERS)
    if include_index_files:
        required |= index_paths
    available = allowlist | extra_sources
    missing = sorted(required - available)
    if missing:
        raise ValueError(f'Required stage inputs missing from source-allowlist.txt: {missing[0]}')
    zone_prefixes = tuple(f'zones/{zone_id}/' for zone_id in staged_zones)
    selected = [
        _validate_stage_rel(path, allow_root_dotfile=True)
        for path in sorted(allowlist)
        if _allowlisted_stage_path(path, index_paths, zone_prefixes, scope=scope,
                                   include_index_files=include_index_files)
    ]
    return tuple(selected)


def source_digests(root, paths):
    result = {}
    for path in paths:
        data = _read_regular_bytes(root, path, allow_root_dotfile=True)
        if not path.startswith('reference/'):
            check_source.check_path(path)
            check_source.check_text(path, check_source.decode_text(path, data))
        result[path] = hashlib.sha256(data).hexdigest()
    return result


def candidate_sources(root):
    # one private manifest binds the public build and verification inputs plus the pinned extensions
    paths = check_source.parse_allowlist(_read_regular_bytes(root, check_source.ALLOWLIST_PATH).decode())
    public = [path for path in sorted(paths) if not path.startswith('tools/assets/paths/')
              and (path in REQUIRED_ROOT_FILES | OPTIONAL_ROOT_FILES
                   or path.startswith(('engine/', 'tools/', 'zones/', 'web/', 'scratch_edition/')))]
    return source_digests(root, [*public, *_load_dependencies(root)])


def check_sources(root, doc, paths, zones=(), *, staged=False):
    records = doc['sourceDigests']
    if type(records) is not dict:
        raise ValueError('Invalid candidate source inventory')
    # check the same owners as the media receipts without adding intake code to the copy list
    selected = dict.fromkeys(paths)
    for zone in zones:
        if zone not in catalog.ZONES_SK:
            continue
        intake = f'zones/{zone}/intake'
        omitted = staged and _lstat_or_none(catalog.safe(root, intake)) is None
        for name in (f'{intake}/intake.py', *evidence.owner_modules(zone)):
            if omitted and name.startswith(intake + '/'):
                catalog.digest(records.get(name))
            else:
                selected[name] = None
    for path, digest in source_digests(root, selected).items():
        if records.get(path) != digest:
            raise ValueError('Stale or missing candidate source digest: ' + path)


def check_selected_sources(root, doc, keys, target):
    zones = tuple(key.split('/')[1] for key in keys if key.startswith('zones/'))
    if target == 'regeneration':
        paths = check_source.parse_allowlist(_read_regular_bytes(root, check_source.ALLOWLIST_PATH).decode())
        selected = [name for name in paths if '/intake/' in name or name.startswith('tools/media/')]
        check_sources(root, doc, [*selected, 'engine/core/tables.py', check_source.ALLOWLIST_PATH])
        return
    if target in ('scratch-sk', 'compact', 'verification'):
        scope = target
    elif target is None or 'multi' in target.split(','):
        scope = 'runtime'
    else:
        scope = 'zone'
    if scope in ('runtime', 'verification'):
        _require_campaign(root, zones)
    selected = _select_allowlist_sources(root, zones, keys, zones, scope, include_index_files=False)
    if scope == 'compact':
        # staging projects the combined manifest down to the original six zones
        selected = tuple(path for path in selected if path != 'zones/multi/manifest.json')
    # only a materialized candidate can intentionally omit a whole intake directory
    staged = scope != 'verification' and catalog.safe(root, 'candidate.json').is_file()
    check_sources(root, doc, (*selected, *_load_dependencies(root)), zones, staged=staged)


def _walk_candidate_source_root(source_root: Path, rel_dir: str, skip_dirs: frozenset[str]) -> list[str]:
    base = source_root / rel_dir
    info = _lstat_or_none(base)
    if info is None:
        return []
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f'Unsafe candidate source directory: {rel_dir}')
    found: list[str] = []
    stack = [rel_dir]
    while stack:
        current_rel = stack.pop()
        with os.scandir(source_root / current_rel) as entries:
            for entry in sorted(entries, key=lambda item: item.name):
                child_rel = f'{current_rel}/{entry.name}'
                if entry.is_symlink():
                    raise ValueError(f'Link in candidate source path: {child_rel}')
                if entry.is_dir(follow_symlinks=False):
                    if entry.name in skip_dirs or entry.name in check_source.DENIED_SEGMENTS:
                        continue
                    stack.append(child_rel)
                elif entry.is_file(follow_symlinks=False):
                    try:
                        check_source.check_path(child_rel)
                    except ValueError:
                        continue
                    found.append(child_rel)
    return found


def _collect_candidate_sources(
    source_root: Path,
    allowlist: frozenset[str],
    staged_keys: tuple[str, ...],
    base_groups: frozenset[str],
    staged_zones: tuple[str, ...],
    scope: str,
    explicit_sources: tuple[str, ...] = (),
) -> tuple[str, ...]:
    index_paths = frozenset(catalog.index_path(key) for key in staged_keys)
    zone_prefixes = tuple(f'zones/{zone_id}/' for zone_id in staged_zones)
    candidates: set[str] = set()
    # auto-discover public sources only under newly introduced candidate groups (not yet in base lock)
    for key in staged_keys:
        if key in base_groups:
            continue
        if key.startswith('zones/'):
            skip = frozenset(check_source.DENIED_ZONE_DIRS) | {'tapes', 'intake'}
            candidates.update(_walk_candidate_source_root(source_root, key, skip))
        elif key == 'scratch-sk':
            candidates.update(_walk_candidate_source_root(source_root, 'scratch_edition/sk', frozenset({'media', 'records'})))
    for rel in explicit_sources:
        _validate_stage_rel(rel)
        check_source.check_path(rel)
        if not _allowlisted_stage_path(rel, index_paths, zone_prefixes, scope=scope, include_index_files=False):
            raise ValueError(f'Extra candidate source is outside scope {scope}: {rel}')
        candidates.add(rel)
    verified: list[str] = []
    for rel in sorted(candidates - allowlist):
        if not _allowlisted_stage_path(rel, index_paths, zone_prefixes, scope=scope, include_index_files=False):
            continue
        check_source.check_path(rel)
        raw = _read_regular_bytes(source_root, rel)
        text = check_source.decode_text(rel, raw)
        check_source.check_text(rel, text)
        verified.append(rel)
    return tuple(verified)


def _check_stage_collisions(
    source_files: tuple[str, ...],
    dependency_files: tuple[str, ...],
    asset_records: tuple[tuple[str, int], ...],
    extra_written: tuple[str, ...],
) -> None:
    asset_folded = {name.casefold() for name, _ in asset_records}
    extra_paths = (*source_files, *dependency_files, *extra_written)
    seen = set(asset_folded)
    for path in extra_paths:
        folded = path.casefold()
        if folded in seen:
            raise ValueError('Conflicting stage paths: ' + path)
        seen.add(folded)
    all_dirs: set[str] = set()
    for path in (*extra_paths, *(name for name, _ in asset_records)):
        parent = path.casefold().rpartition('/')[0]
        while parent and parent not in all_dirs:
            all_dirs.add(parent)
            parent = parent.rpartition('/')[0]
    for path in extra_paths:
        folded = path.casefold()
        if folded in all_dirs:
            raise ValueError('Stage file conflicts with directory: ' + path)
        while '/' in folded:
            folded = folded.rpartition('/')[0]
            if folded in seen:
                raise ValueError('Stage directory conflicts with file: ' + path)


def _scope_keys(scope: str, available_groups: tuple[str, ...], zone_ids: list[str] | None, fmt: int) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if scope not in SCOPES:
        raise ValueError(f'Unknown stage scope: {scope!r}')
    if scope == 'runtime':
        keys = catalog.FORMAT_RUNTIME[fmt]
    elif scope == 'verification':
        keys = catalog.selection(scope, fmt)
    elif scope == 'zone':
        if not zone_ids:
            raise ValueError('--scope zone requires at least one --zone')
        if len(zone_ids) != len(set(zone_ids)) or not set(zone_ids) <= set(catalog.FORMAT_ZONES[fmt]):
            raise ValueError('Unknown or repeated stage zone')
        keys = (*catalog.BASE, *tuple(f'zones/{z}' for z in zone_ids))
    elif scope == 'compact':
        keys = catalog.COMPACT
    else:
        keys = catalog.COMPACT_SK
    missing = [key for key in keys if key not in available_groups]
    if missing:
        raise ValueError(f"Scope '{scope}' requires unavailable groups: {', '.join(missing)}")
    staged_zones = tuple(key.split('/', 1)[1] for key in keys if key.startswith('zones/'))
    return keys, staged_zones


def _withheld_target(scope: str, staged_zones: tuple[str, ...]) -> str:
    if scope == 'runtime':
        return 'multi'
    if scope == 'compact':
        return 'compact'
    if scope in ('scratch-sk', 'verification'):
        return scope
    return ','.join(staged_zones)


def build_stage_plan(
    source_root: Path,
    zone_ids: list[str] | None = None,
    scope: str = 'runtime',
) -> StagePlan:
    fmt = catalog.lock_format(source_root)
    if fmt is None:
        # trigger standard descriptor error for missing or invalid assets.lock.json
        catalog.descriptor(source_root)
    available = catalog.FORMATS[fmt][0]
    selected_keys, staged_zones = _scope_keys(scope, available, zone_ids, fmt)
    lock, indexes = catalog.descriptor(source_root, selected_keys)
    held = catalog.withheld(source_root, _withheld_target(scope, staged_zones), fmt=lock['format'])
    if held:
        raise ValueError(f'Withheld source modules prevent staging ({len(held)}): {held[0]}')
    resolved_zones = (_resolve_zone_ids(source_root, zone_ids, staged_zones)
                      if scope == 'runtime' else staged_zones)
    manifest_rel, manifest_bytes, doc = _load_pinned_manifest(source_root, lock, indexes)
    dependency_files = _load_dependencies(source_root)
    source_files = _select_allowlist_sources(source_root, resolved_zones, selected_keys, staged_zones, scope=scope)
    records = sorted(
        (name, size)
        for key in selected_keys
        for name, (size, _) in doc['entries'][key].items()
    )
    items = tuple(
        AssetItem(path=name, size=size, sha256=(sha if fmt == 4 or scope != 'runtime' else None), group=key, must_match_disk=True)
        for key in selected_keys
        for name, (size, sha) in sorted(doc['entries'][key].items())
    )
    asset_records = tuple(records)
    _check_stage_collisions(source_files, dependency_files, asset_records, (manifest_rel,))
    return StagePlan(
        source_files=source_files,
        dependency_files=dependency_files,
        asset_records=asset_records,
        manifest_rel=manifest_rel,
        manifest_bytes=manifest_bytes,
        mode='pinned',
        scope=scope,
        groups=selected_keys,
        asset_items=items,
        written_files=((manifest_rel, manifest_bytes, 0o700),),
        base_version=lock['version'],
        base_manifest=lock['manifest'],
        evidence_entries={key: doc['entries'][key] for key in selected_keys} if fmt == 4 else None,
    )


def build_candidate_stage_plan(
    source_root: Path,
    candidate_dir: Path,
    zone_ids: list[str] | None = None,
    scope: str = 'runtime',
    extra_sources: tuple[str, ...] = (),
) -> StagePlan:
    cand_root = _safe_dir(Path(os.path.abspath(candidate_dir)), f'Refusing a linked or invalid candidate directory: {candidate_dir}')
    if not cand_root.is_dir():
        raise ValueError(f'Candidate directory does not exist: {candidate_dir}')
    base_lock, base_indexes = catalog.descriptor(source_root)
    base_manifest_rel, base_manifest_bytes, base_doc = _load_pinned_manifest(source_root, base_lock, base_indexes)
    cand_meta, cand_doc, cand_indexes = catalog.validate_candidate(cand_root, base_lock)
    cand_groups = tuple(cand_meta['groups'])
    selected_keys, staged_zones = _scope_keys(scope, cand_groups, zone_ids, cand_meta['format'])
    held = catalog.withheld(source_root, _withheld_target(scope, staged_zones), fmt=cand_meta['format'])
    if held:
        raise ValueError(f'Withheld source modules prevent staging ({len(held)}): {held[0]}')
    resolved_zones = (_resolve_zone_ids(source_root, zone_ids, staged_zones)
                      if scope == 'runtime' else staged_zones)
    dependency_files = _load_dependencies(source_root)
    raw_allowlist = _read_regular_bytes(source_root, check_source.ALLOWLIST_PATH).decode('utf-8')
    allowlist = check_source.parse_allowlist(raw_allowlist)
    cand_sources = _collect_candidate_sources(
        source_root, allowlist, selected_keys, frozenset(base_lock['groups']),
        staged_zones, scope, explicit_sources=extra_sources,
    )
    source_files = _select_allowlist_sources(
        source_root, resolved_zones, selected_keys, staged_zones,
        scope=scope, include_index_files=False, extra_sources=frozenset(cand_sources),
    )
    if cand_meta['format'] == 4:
        if cand_sources:
            raise ValueError('Source absent from the exact candidate allowlist: ' + cand_sources[0])
        check_sources(source_root, cand_doc, (*source_files, *dependency_files), staged_zones)
        if scope in ('runtime', 'verification'):
            _require_campaign(source_root, staged_zones)
    cand_manifest_bytes = _read_regular_bytes(cand_root, 'manifest.json')
    cand_meta_bytes = _read_regular_bytes(cand_root, 'candidate.json')
    cand_manifest_rel = f"cache/assets/{cand_meta['manifest']}.json"
    written: list[tuple[str, bytes, int]] = [
        (base_manifest_rel, base_manifest_bytes, 0o700),
        (cand_manifest_rel, cand_manifest_bytes, 0o700),
        ('candidate.json', cand_meta_bytes, 0o755),
    ]
    for key in selected_keys:
        rel_idx = catalog.index_path(key)
        written.append((rel_idx, ('\n'.join(cand_indexes[key]) + '\n').encode('utf-8'), 0o755))
    changed_on_disk = set(cand_meta['added']) | set(cand_meta['updated'])
    items = tuple(
        AssetItem(
            path=name,
            size=size,
            sha256=sha,
            group=key,
            must_match_disk=(name in changed_on_disk),
        )
        for key in selected_keys
        for name, (size, sha) in sorted(cand_doc['entries'][key].items())
    )
    asset_records = tuple((item.path, item.size) for item in items)
    _check_stage_collisions(
        (*source_files, *cand_sources),
        dependency_files,
        asset_records,
        tuple(rel for rel, _, _ in written),
    )
    return StagePlan(
        source_files=source_files,
        dependency_files=dependency_files,
        asset_records=asset_records,
        manifest_rel=base_manifest_rel,
        manifest_bytes=base_manifest_bytes,
        mode='candidate',
        scope=scope,
        groups=selected_keys,
        asset_items=items,
        candidate_source_files=cand_sources,
        written_files=tuple(written),
        base_bundles=base_doc['bundles'],
        base_version=base_lock['version'],
        base_manifest=base_lock['manifest'],
        candidate_version=cand_meta['version'],
        candidate_manifest_rel=cand_manifest_rel,
        excluded_local_edits=tuple(cand_meta['excludedLocalEdits']),
        source_hashes=cand_doc.get('sourceDigests'),
        evidence_entries={key: cand_doc['entries'][key] for key in selected_keys} if cand_meta['format'] == 4 else None,
    )


def _check_frame_cache_root(source_root: Path) -> Path | None:
    cache_dir = source_root / 'cache'
    if _lstat_or_none(cache_dir) is None:
        return None
    _safe_dir(cache_dir, 'Refusing a linked cache directory')
    frames_dir = cache_dir / 'frames'
    if _lstat_or_none(frames_dir) is None:
        return None
    return _safe_dir(frames_dir, 'Refusing a linked or non-directory frame cache')


def _check_stage_capacity(stage_root: Path, plan: StagePlan) -> None:
    info = os.statvfs(stage_root)
    unit = max(4096, info.f_frsize or info.f_bsize or 4096)
    file_count = len(plan.source_files) + len(plan.dependency_files) + len(plan.asset_records) + 1
    required_bytes = len(plan.manifest_bytes) + (len(plan.source_files) + len(plan.dependency_files) + 256) * unit
    for _, size in plan.asset_records:
        required_bytes += ((size + unit - 1) // unit + 1) * unit if size else 0
    required_inodes = file_count + 512
    block = info.f_frsize or info.f_bsize or 4096
    if info.f_bavail * block < required_bytes:
        raise ValueError('Insufficient disk space to materialize isolated stage')
    if info.f_files > 0 and info.f_favail < required_inodes:
        raise ValueError('Insufficient free inodes to materialize isolated stage')


class _Materializer:
    # single-threaded file materializer using O_NOFOLLOW + O_EXCL + copy_file_range with buffered fallback
    def __init__(self, source_root: Path, stage_root: Path):
        self.source_root = source_root
        self.stage_root = stage_root
        self.src_dirs: set[str] = set()
        self.dst_dirs: set[str] = set()
        self.use_cfr = hasattr(os, 'copy_file_range')

    def ensure_dst_dir(self, rel_dir: str, mode: int = 0o755) -> None:
        if not rel_dir or rel_dir in self.dst_dirs:
            return
        prefix = ''
        parts = rel_dir.split('/')
        for index, part in enumerate(parts):
            prefix = f'{prefix}/{part}' if prefix else part
            if prefix in self.dst_dirs:
                continue
            target = self.stage_root / prefix
            info = _lstat_or_none(target)
            if info is None:
                os.mkdir(target, mode if index == len(parts) - 1 else 0o755)
            elif stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise ValueError(f'Unsafe stage directory: {prefix}')
            self.dst_dirs.add(prefix)

    def _copy_buffered(self, src_fd: int, dst_fd: int, size: int, rel: str, hasher=None) -> None:
        written = 0
        while written < size:
            chunk = os.read(src_fd, min(COPY_CHUNK_BYTES, size - written))
            if not chunk:
                raise ValueError(f'Source file truncated while copying: {rel}')
            if hasher is not None:
                hasher.update(chunk)
            view = memoryview(chunk)
            while view:
                sent = os.write(dst_fd, view)
                if sent <= 0:
                    raise OSError(errno.EIO, 'Short write while materializing stage file', rel)
                view = view[sent:]
                written += sent

    def _copy_fd_data(self, src_fd: int, dst_fd: int, size: int, rel: str, expected_sha: str | None = None) -> None:
        if expected_sha is not None:
            hasher = hashlib.sha256()
            self._copy_buffered(src_fd, dst_fd, size, rel, hasher=hasher)
            if hasher.hexdigest() != expected_sha:
                raise ValueError(f'Digest mismatch while staging: {rel}')
            return
        if size == 0:
            return
        remaining = size
        while remaining > 0 and self.use_cfr:
            try:
                copied = os.copy_file_range(src_fd, dst_fd, remaining)
            except OSError as error:
                if error.errno in CFR_FALLBACK_ERRNOS:
                    self.use_cfr = False
                    break
                raise
            if copied == 0:
                raise ValueError(f'Source file truncated while copying: {rel}')
            remaining -= copied
        if remaining > 0:
            self._copy_buffered(src_fd, dst_fd, remaining, rel)

    def copy_file(
        self,
        rel: str,
        expected_size: int | None = None,
        preserve_exec: bool = False,
        expected_sha: str | None = None,
    ) -> None:
        _verify_parent_chain(self.source_root, rel, self.src_dirs)
        parent = rel.rpartition('/')[0]
        if parent:
            self.ensure_dst_dir(parent)
        src_fd, src_info = _open_regular_readonly(self.source_root / rel, rel)
        dst_path = self.stage_root / rel
        dst_fd = -1
        created = False
        try:
            if expected_size is not None and src_info.st_size != expected_size:
                raise ValueError(f'Unexpected file size: {rel}')
            mode = 0o755 if (preserve_exec and (src_info.st_mode & 0o111)) else 0o644
            dst_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
            dst_fd = os.open(dst_path, dst_flags, mode)
            created = True
            self._copy_fd_data(src_fd, dst_fd, src_info.st_size, rel, expected_sha=expected_sha)
            end_src = os.fstat(src_fd)
            end_dst = os.fstat(dst_fd)
            if (end_src.st_size != src_info.st_size
                    or end_src.st_mtime_ns != src_info.st_mtime_ns
                    or end_src.st_ctime_ns != src_info.st_ctime_ns
                    or end_dst.st_size != src_info.st_size):
                raise ValueError(f'Source file changed while copying: {rel}')
        except Exception:
            if dst_fd >= 0:
                os.close(dst_fd)
                dst_fd = -1
            if created:
                dst_path.unlink(missing_ok=True)
            raise
        finally:
            if dst_fd >= 0:
                os.close(dst_fd)
            os.close(src_fd)

    def write_bytes(self, rel: str, data: bytes, dir_mode: int = 0o755) -> None:
        parent = rel.rpartition('/')[0]
        if parent:
            self.ensure_dst_dir(parent, mode=dir_mode)
        dst_path = self.stage_root / rel
        dst_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
        dst_fd = os.open(dst_path, dst_flags, 0o644)
        try:
            view = memoryview(data)
            while view:
                sent = os.write(dst_fd, view)
                if sent <= 0:
                    raise OSError(errno.EIO, 'Short write while writing stage file', rel)
                view = view[sent:]
        except Exception:
            os.close(dst_fd)
            dst_path.unlink(missing_ok=True)
            raise
        os.close(dst_fd)

    def copy_frame_cache(self, src_frames: Path) -> int:
        copied = 0
        with os.scandir(src_frames) as buckets:
            for bucket in buckets:
                if bucket.is_symlink():
                    raise ValueError('Refusing symlink in frame cache: ' + bucket.name)
                if not bucket.is_dir(follow_symlinks=False) or not FRAME_BUCKET_RE.fullmatch(bucket.name):
                    continue
                copied += self._copy_frame_bucket(bucket.name, Path(bucket.path))
        return copied

    def _copy_frame_bucket(self, bucket_name: str, bucket_path: Path) -> int:
        copied = 0
        with os.scandir(bucket_path) as entries:
            for entry in entries:
                if entry.is_symlink():
                    raise ValueError(f'Refusing symlink in frame cache: {bucket_name}/{entry.name}')
                if not entry.is_file(follow_symlinks=False):
                    continue
                if not FRAME_ENTRY_RE.fullmatch(entry.name) or not entry.name.startswith(bucket_name):
                    continue
                self.copy_file(f'cache/frames/{bucket_name}/{entry.name}')
                copied += 1
        return copied


def _stage_from_pinned_bundles(
    writer: _Materializer,
    source_root: Path,
    base_bundles: dict[str, dict],
    fallback_by_group: dict[str, dict[str, AssetItem]],
) -> int:
    # stream each needed cached base bundle once to materialize exact pinned bytes without promoting local edits
    staged = 0
    cache_assets = _safe_dir(source_root / 'cache' / 'assets', 'Refusing a linked asset cache directory')
    for group, wanted in fallback_by_group.items():
        meta = base_bundles.get(group)
        if not meta:
            first = next(iter(wanted))
            raise ValueError(f'Unrelated local edit on {first} and no base bundle is available for {group}')
        archive = cache_assets / (meta['sha256'] + '.tar.zst')
        if not library._verify_cached_entry(archive, meta['size'], meta['sha256']):
            first = next(iter(wanted))
            raise ValueError(f'Unrelated local edit on {first} and pinned bundle {archive.name} is not cached')
        found: set[str] = set()
        with tarfile.open(archive, 'r|zst', stream=True) as stream:
            for item in stream:
                spec = wanted.get(item.name)
                if spec is None:
                    continue
                if (item.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or item.sparse is not None
                        or item.linkname or item.mode & 0o7111 or item.size != spec.size):
                    raise ValueError(f'Unexpected archive member in cached bundle: {item.name}')
                extracted = stream.extractfile(item)
                if extracted is None:
                    raise ValueError(f'Unexpected archive member in cached bundle: {item.name}')
                payload = extracted.read()
                if len(payload) != spec.size or hashlib.sha256(payload).hexdigest() != spec.sha256:
                    raise ValueError(f'Corrupt pinned asset in cached bundle: {item.name}')
                writer.write_bytes(spec.path, payload)
                if (writer.stage_root / spec.path).suffix:
                    catalog.check_content(writer.stage_root / spec.path)
                found.add(item.name)
                staged += 1
        missing = sorted(set(wanted) - found)
        if missing:
            raise ValueError(f'Pinned asset missing from cached bundle {archive.name}: {missing[0]}')
    return staged


def _read_source_list(items: list[str] | None, files: list[str] | None) -> tuple[str, ...]:
    result = list(items or ())
    for path_arg in files or ():
        for line in Path(path_arg).read_text(encoding='utf-8').splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            result.append(line)
    return tuple(dict.fromkeys(result))


def stage_isolated(
    stage_dir: Path,
    zone_ids: list[str] | None = None,
    copy_frame_cache: bool = False,
    source_root: Path | None = None,
    *,
    scope: str = 'runtime',
    candidate_dir: Path | None = None,
    extra_sources: tuple[str, ...] = (),
) -> dict[str, object]:
    src = _validate_source_root(ROOT if source_root is None else source_root)
    dst, existed = _validate_stage_dir(stage_dir, src)
    if candidate_dir is not None:
        plan = build_candidate_stage_plan(src, candidate_dir, zone_ids, scope=scope, extra_sources=extra_sources)
    else:
        if extra_sources:
            raise ValueError('--source / --source-from requires --candidate')
        plan = build_stage_plan(src, zone_ids, scope=scope)
    src_frames = _check_frame_cache_root(src) if copy_frame_cache else None
    if not existed:
        dst.mkdir(parents=True, exist_ok=False)
        dst = _safe_dir(dst, f'Refusing a linked stage directory: {dst}')
    _check_stage_capacity(dst, plan)

    writer = _Materializer(src, dst)
    hashes = plan.source_hashes or {}
    for rel in plan.source_files:
        if rel == 'zones/multi/manifest.json':
            staged_zones = tuple(key.split('/', 1)[1] for key in plan.groups if key.startswith('zones/'))
            _, data = _campaign_manifest(src, staged_zones)
            writer.write_bytes(rel, data, dir_mode=0o755)
        else:
            writer.copy_file(rel, preserve_exec=True, expected_sha=hashes.get(rel))
    for rel in plan.candidate_source_files:
        writer.copy_file(rel, preserve_exec=True)
    for rel in plan.dependency_files:
        writer.copy_file(rel, expected_sha=hashes.get(rel))

    fallback_by_group: dict[str, dict[str, AssetItem]] = {}
    items = plan.asset_items or tuple(AssetItem(path=rel, size=size) for rel, size in plan.asset_records)
    for item in items:
        if plan.mode == 'candidate' and not item.must_match_disk:
            # avoid promoting unrelated local edits; copy from disk only when bytes match the pinned record
            if library._matches_verified(src / item.path, item.size, item.sha256):
                writer.copy_file(item.path, expected_size=item.size, expected_sha=item.sha256)
            else:
                assert item.group is not None
                fallback_by_group.setdefault(item.group, {})[item.path] = item
        else:
            writer.copy_file(item.path, expected_size=item.size, expected_sha=item.sha256)

    staged_from_bundle = 0
    if fallback_by_group:
        staged_from_bundle = _stage_from_pinned_bundles(writer, src, plan.base_bundles or {}, fallback_by_group)

    written = plan.written_files or ((plan.manifest_rel, plan.manifest_bytes, 0o700),)
    for rel, data, dir_mode in written:
        writer.write_bytes(rel, data, dir_mode=dir_mode)
    if plan.evidence_entries is not None:
        evidence.check(dst, plan.evidence_entries, plan.source_hashes,
                       development=plan.mode == 'candidate' and scope != 'verification')
    writer.ensure_dst_dir('cache/compiled')
    writer.ensure_dst_dir('cache/frames')
    frame_files = writer.copy_frame_cache(src_frames) if src_frames is not None else 0
    summary: dict[str, object] = {
        'mode': plan.mode,
        'scope': plan.scope,
        'groups': list(plan.groups),
        'stageDir': str(dst),
        'sourceFiles': len(plan.source_files),
        'dependencyFiles': len(plan.dependency_files),
        'runtimeAssets': len(plan.asset_records),
        'manifest': plan.manifest_rel,
        'frameCacheFiles': frame_files,
    }
    if plan.mode == 'candidate':
        summary.update({
            'baseVersion': plan.base_version,
            'baseManifest': plan.base_manifest,
            'candidateVersion': plan.candidate_version,
            'candidateManifest': plan.candidate_manifest_rel,
            'candidateDescriptor': 'candidate.json',
            'candidateSourceFiles': len(plan.candidate_source_files),
            'stagedFromPinnedBundle': staged_from_bundle,
            'excludedLocalEdits': list(plan.excluded_local_edits),
        })
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Materialize an isolated MSIS3 build stage without symlinks or hardlinks.'
    )
    parser.add_argument('--stage', required=True, help='Empty or absent isolated stage directory')
    parser.add_argument('--scope', choices=SCOPES, default='runtime',
                        help='Build scope or verification (full runtime, scratch-sk, regeneration, web and tapes)')
    parser.add_argument('--zone', action='append', dest='zones', help='Zone id from manifest or for --scope zone')
    parser.add_argument('--candidate', type=Path, help='Validated local candidate directory from release.py candidate')
    parser.add_argument('--source', action='append', default=[],
                        help='Additional local public source path (not yet allowlisted) for --candidate staging')
    parser.add_argument('--source-from', action='append', default=[],
                        help='Newline-separated file of additional local public source paths for --candidate staging')
    parser.add_argument('--copy-frame-cache', action='store_true', help='Copy valid cached PNG frames safely')
    parser.add_argument('--json', action='store_true', help='Emit JSON staging summary on stdout')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        extra_sources = _read_source_list(args.source, args.source_from)
        summary = stage_isolated(
            Path(args.stage),
            zone_ids=args.zones,
            copy_frame_cache=args.copy_frame_cache,
            scope=args.scope,
            candidate_dir=args.candidate,
            extra_sources=extra_sources,
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f'Cannot materialize isolated stage: {error}', file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary))
    return 0


if __name__ == '__main__':
    sys.exit(main())
