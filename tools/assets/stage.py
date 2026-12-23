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

if __package__:
    from . import catalog, check_source, extensions, library
else:
    import catalog
    import check_source
    import extensions
    import library

ROOT = Path(__file__).resolve().parents[2]
REQUIRED_ROOT_FILES = frozenset({'assets.lock.json', '.nvmrc', 'package.json'})
OPTIONAL_ROOT_FILES = frozenset({'.python-version', 'CREDITS.md'})
ALLOWED_ROOT_DOTFILES = frozenset({'.nvmrc', '.python-version'})
PROTECTED_SUBDIRS = ('zones', 'assets', 'reference', 'engine', 'tools', 'cache', '.git')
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
class StagePlan:
    # validated file lists and pinned manifest payload ready to materialize into an empty stage
    source_files: tuple[str, ...]
    dependency_files: tuple[str, ...]
    asset_records: tuple[tuple[str, int], ...]
    manifest_rel: str
    manifest_bytes: bytes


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


def _resolve_zone_ids(source_root: Path, zone_ids: list[str] | None, runtime_zones: tuple[str, ...]) -> tuple[str, ...]:
    if not zone_ids:
        raw = json.loads(_read_regular_bytes(source_root, 'zones/multi/manifest.json').decode('utf-8'))
        zones = raw.get('zones') if isinstance(raw, dict) else None
        if not isinstance(zones, list) or not zones:
            raise ValueError('zones/multi/manifest.json must contain a non-empty zones array')
        zone_ids = [entry.get('id') for entry in zones if isinstance(entry, dict)]
        if len(zone_ids) != len(zones):
            raise ValueError('Invalid zone entry in zones/multi/manifest.json')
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
    runtime_index_paths: frozenset[str],
    zone_prefixes: tuple[str, ...],
) -> bool:
    if path in REQUIRED_ROOT_FILES or path in OPTIONAL_ROOT_FILES:
        return True
    if path.startswith('engine/'):
        return True
    if path.startswith('tools/'):
        if path.startswith('tools/assets/paths/'):
            return path in runtime_index_paths
        return not path.startswith('tools/compact/')
    if path.startswith('zones/multi/'):
        return not path.startswith('zones/multi/tapes/') and '/intake/' not in path
    for prefix in zone_prefixes:
        if path.startswith(prefix):
            return not path.startswith(prefix + 'tapes/') and '/intake/' not in path
    return False


def _select_allowlist_sources(
    source_root: Path,
    zone_ids: tuple[str, ...],
    runtime_keys: tuple[str, ...],
    runtime_zones: tuple[str, ...],
) -> tuple[str, ...]:
    raw = _read_regular_bytes(source_root, check_source.ALLOWLIST_PATH).decode('utf-8')
    allowlist = check_source.parse_allowlist(raw)
    runtime_index_paths = frozenset(catalog.index_path(key) for key in runtime_keys)
    required = set(REQUIRED_ROOT_FILES) | runtime_index_paths | {
        check_source.ALLOWLIST_PATH,
        'tools/assets/withheld.txt',
        'tools/assets/dependencies.txt',
        'tools/core/turbowarp-extensions.mjs',
        'zones/multi/manifest.json',
        *(f'zones/{zone_id}/manifest.json' for zone_id in zone_ids),
    }
    missing = sorted(required - allowlist)
    if missing:
        raise ValueError(f'Required stage inputs missing from source-allowlist.txt: {missing[0]}')
    zone_prefixes = tuple(f'zones/{zone_id}/' for zone_id in runtime_zones)
    selected = [
        _validate_stage_rel(path, allow_root_dotfile=True)
        for path in sorted(allowlist)
        if _allowlisted_stage_path(path, runtime_index_paths, zone_prefixes)
    ]
    return tuple(selected)


def _check_stage_collisions(
    source_files: tuple[str, ...],
    dependency_files: tuple[str, ...],
    asset_records: tuple[tuple[str, int], ...],
    manifest_rel: str,
) -> None:
    asset_folded = {name.casefold() for name, _ in asset_records}
    extra_paths = (*source_files, *dependency_files, manifest_rel)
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


def build_stage_plan(source_root: Path, zone_ids: list[str] | None = None) -> StagePlan:
    runtime_keys = catalog.selection('multi')
    runtime_zones = tuple(key.split('/', 1)[1] for key in runtime_keys if key.startswith('zones/'))
    lock, indexes = catalog.descriptor(source_root, runtime_keys)
    held = catalog.withheld(source_root, 'multi')
    if held:
        raise ValueError(f'Withheld runtime source modules prevent staging ({len(held)}): {held[0]}')
    resolved_zones = _resolve_zone_ids(source_root, zone_ids, runtime_zones)
    manifest_rel, manifest_bytes, doc = _load_pinned_manifest(source_root, lock, indexes)
    dependency_files = _load_dependencies(source_root)
    source_files = _select_allowlist_sources(source_root, resolved_zones, runtime_keys, runtime_zones)
    records = sorted(
        (name, size)
        for key in runtime_keys
        for name, (size, _) in doc['entries'][key].items()
    )
    asset_records = tuple(records)
    _check_stage_collisions(source_files, dependency_files, asset_records, manifest_rel)
    return StagePlan(
        source_files=source_files,
        dependency_files=dependency_files,
        asset_records=asset_records,
        manifest_rel=manifest_rel,
        manifest_bytes=manifest_bytes,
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

    def _copy_buffered(self, src_fd: int, dst_fd: int, size: int, rel: str) -> None:
        written = 0
        while written < size:
            chunk = os.read(src_fd, min(COPY_CHUNK_BYTES, size - written))
            if not chunk:
                raise ValueError(f'Source file truncated while copying: {rel}')
            view = memoryview(chunk)
            while view:
                sent = os.write(dst_fd, view)
                if sent <= 0:
                    raise OSError(errno.EIO, 'Short write while materializing stage file', rel)
                view = view[sent:]
                written += sent

    def _copy_fd_data(self, src_fd: int, dst_fd: int, size: int, rel: str) -> None:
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

    def copy_file(self, rel: str, expected_size: int | None = None, preserve_exec: bool = False) -> None:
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
            self._copy_fd_data(src_fd, dst_fd, src_info.st_size, rel)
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


def stage_isolated(
    stage_dir: Path,
    zone_ids: list[str] | None = None,
    copy_frame_cache: bool = False,
    source_root: Path | None = None,
) -> dict[str, object]:
    src = _validate_source_root(ROOT if source_root is None else source_root)
    dst, existed = _validate_stage_dir(stage_dir, src)
    plan = build_stage_plan(src, zone_ids)
    src_frames = _check_frame_cache_root(src) if copy_frame_cache else None
    if not existed:
        dst.mkdir(parents=True, exist_ok=False)
        dst = _safe_dir(dst, f'Refusing a linked stage directory: {dst}')
    _check_stage_capacity(dst, plan)

    writer = _Materializer(src, dst)
    for rel in plan.source_files:
        writer.copy_file(rel, preserve_exec=True)
    for rel in plan.dependency_files:
        writer.copy_file(rel)
    for rel, expected_size in plan.asset_records:
        writer.copy_file(rel, expected_size=expected_size)
    writer.write_bytes(plan.manifest_rel, plan.manifest_bytes, dir_mode=0o700)
    writer.ensure_dst_dir('cache/compiled')
    writer.ensure_dst_dir('cache/frames')
    frame_files = writer.copy_frame_cache(src_frames) if src_frames is not None else 0
    return {
        'stageDir': str(dst),
        'sourceFiles': len(plan.source_files),
        'dependencyFiles': len(plan.dependency_files),
        'runtimeAssets': len(plan.asset_records),
        'manifest': plan.manifest_rel,
        'frameCacheFiles': frame_files,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Materialize an isolated MSIS3 runtime build stage without symlinks or hardlinks.'
    )
    parser.add_argument('--stage', required=True, help='Empty or absent isolated stage directory')
    parser.add_argument('--zone', action='append', dest='zones', help='Zone id from zones/multi/manifest.json')
    parser.add_argument('--copy-frame-cache', action='store_true', help='Copy valid cached PNG frames safely')
    parser.add_argument('--json', action='store_true', help='Emit JSON staging summary on stdout')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = stage_isolated(
            Path(args.stage),
            zone_ids=args.zones,
            copy_frame_cache=args.copy_frame_cache,
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f'Cannot materialize isolated stage: {error}', file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary))
    return 0


if __name__ == '__main__':
    sys.exit(main())
