# tools/assets/library.py
# restore reviewed game data from an offline archive store or an explicit rclone remote

import argparse
import contextlib
import errno
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import zlib

try:
    from compression import zstd as _zstd
    _ZSTD_ERRORS = (_zstd.ZstdError,)
except ImportError:
    _ZSTD_ERRORS = ()

if __package__:
    from . import catalog, evidence, extensions
else:
    import catalog
    import evidence
    import extensions

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / 'cache' / 'assets'
# set to 1, a build's check accepts inputs the owner changed since the pinned release: README.md#local-asset-edits
LOCAL_EDITS = 'MSIS3_LOCAL_EDITS'
EDITED = frozenset({'edited', 'removed'})


class UnavailableError(ValueError):
    """Raised when a requested release target is unavailable in a runtime-only descriptor."""


def _lstat_or_none(path):
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _safe_dir(path, message):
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


def _root_dir():
    root = _safe_dir(ROOT, 'Refusing a linked or invalid root directory')
    if not root.is_dir():
        raise ValueError('Root directory does not exist')
    return root


def _safe_target(base, name):
    rel = catalog.relative(name)
    parts = rel.split('/')
    current = base
    for index, part in enumerate(parts):
        current = current / part
        info = _lstat_or_none(current)
        if info is None:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f'Link in path: {name}')
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise ValueError('Existing file conflicts with directory: ' + name)
    try:
        return catalog.safe(base, rel)
    except RuntimeError as error:
        raise ValueError(f'Link in path: {name}') from error


def _open_regular_readonly(path):
    info = _lstat_or_none(path)
    if info is None:
        raise FileNotFoundError(path)
    if stat.S_ISLNK(info.st_mode):
        raise ValueError('Link in path: ' + str(path))
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Not a regular file: ' + str(path))
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError('Link in path: ' + str(path)) from error
        raise
    try:
        fd_info = os.fstat(fd)
        if not stat.S_ISREG(fd_info.st_mode):
            raise ValueError('Not a regular file: ' + str(path))
        stream = os.fdopen(fd, 'rb')
        fd = -1
        return stream, fd_info
    finally:
        if fd >= 0:
            os.close(fd)


def _sha_regular(path):
    stream, info = _open_regular_readonly(path)
    with stream:
        return info, hashlib.file_digest(stream, 'sha256').hexdigest()


def _copy_verified_regular(src, dst, max_size=None):
    stream, src_info = _open_regular_readonly(src)
    if max_size is not None and src_info.st_size != max_size:
        stream.close()
        raise ValueError('Unexpected file size: ' + str(src))
    hasher = hashlib.sha256()
    written = 0
    with stream, dst.open('xb') as output:
        while chunk := stream.read(65536):
            written += len(chunk)
            if max_size is not None and written > max_size:
                raise ValueError('Unexpected file size: ' + str(src))
            hasher.update(chunk)
            output.write(chunk)
    if max_size is not None and written != max_size:
        raise ValueError('Unexpected file size: ' + str(src))
    return written, hasher.hexdigest()


def _mkdir_safe(base, relative_name):
    current = base
    for part in relative_name.split('/')[:-1]:
        current = current / part
        info = _lstat_or_none(current)
        if info is None:
            try:
                current.mkdir()
            except FileExistsError:
                info = _lstat_or_none(current)
                if info is None or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                    raise ValueError('Existing path conflicts with directory: ' + relative_name) from None
        elif stat.S_ISLNK(info.st_mode):
            raise ValueError('Link in path: ' + relative_name)
        elif not stat.S_ISDIR(info.st_mode):
            raise ValueError('Existing file conflicts with directory: ' + relative_name)


def local_cache():
    cache = _safe_dir(CACHE, 'Refusing a linked cache directory')
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    return _safe_dir(cache, 'Refusing a linked cache directory')


def _verify_cached_entry(target, size, digest):
    info = _lstat_or_none(target)
    if info is None:
        return False
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ValueError('Corrupt cache entry, move aside before retry: ' + str(target))
    if size is not None and info.st_size != size:
        raise ValueError('Corrupt cache entry, move aside before retry: ' + str(target))
    try:
        fd_info, actual = _sha_regular(target)
    except (OSError, ValueError) as error:
        raise ValueError('Corrupt cache entry, move aside before retry: ' + str(target)) from error
    if (size is not None and fd_info.st_size != size) or actual != digest:
        raise ValueError('Corrupt cache entry, move aside before retry: ' + str(target))
    return True


def fetch(relative, digest, size, source, remote):
    cache = _safe_dir(CACHE, 'Refusing a linked cache directory')
    name = catalog.relative(digest + ('.json' if relative.endswith('.json') else '.tar.zst'))
    target = cache / name
    if _verify_cached_entry(target, size, digest):
        return target
    if not source and not remote:
        raise ValueError('Cache miss. Supply --from DIRECTORY or --remote NAME:PATH to restore.')
    cache = local_cache()
    _safe_target(cache, name)
    with tempfile.TemporaryDirectory(dir=cache, prefix='.fetch-') as work:
        pending = Path(work) / 'download'
        if source:
            source_root = Path(source).expanduser().resolve(strict=True)
            if not source_root.is_dir():
                raise ValueError('Missing or corrupt object: ' + relative)
            original = _safe_target(source_root, relative)
            try:
                written, actual = _copy_verified_regular(original, pending, size)
            except (FileNotFoundError, ValueError) as error:
                raise ValueError('Missing or corrupt object: ' + relative) from error
        else:
            if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*:[^:\r\n]*', remote):
                raise ValueError('Supply a locally configured rclone remote and assets folder')
            # rclone counts more than the file itself, so an exact limit stops good downloads. size & hash are checked below
            subprocess.run(['rclone', 'copyto', '--retries', '2', '--low-level-retries', '1',
                            '--max-transfer', str((size or 128 * 1024**2) + 1024**2) + 'B', '--',
                            remote.rstrip('/') + '/' + relative, str(pending)], check=True, timeout=600, stderr=subprocess.PIPE)
            fd_info, actual = _sha_regular(pending)
            written = fd_info.st_size
        if (size is not None and written != size) or actual != digest:
            raise ValueError('Corrupt object: ' + relative)
        try:
            os.link(pending, target)
        except FileExistsError:
            if not _verify_cached_entry(target, size, digest):
                raise ValueError('Corrupt cache entry, move aside before retry: ' + str(target)) from None
    return target


def manifest(lock, indexes, source=None, remote=None):
    if lock['manifest'] is None:
        raise ValueError('Source preview has no approved asset release')
    path = fetch('versions/' + lock['version'] + '/manifest.json', lock['manifest'], None, source, remote)
    return catalog.validate(catalog.read(path), lock, indexes)


def _extract_member(stream, item, stage, name, record):
    expected_size, expected_sha = record
    if (item.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or item.sparse is not None
            or item.linkname or item.mode & 0o7111 or item.size != expected_size):
        raise ValueError(f'Unexpected archive member: {name}')
    target = _safe_target(stage, name)
    _mkdir_safe(stage, name)
    data = stream.extractfile(item)
    if data is None:
        raise ValueError(f'Unexpected archive member: {name}')
    hasher = hashlib.sha256()
    written = 0
    with data, target.open('xb') as output:
        while chunk := data.read(65536):
            written += len(chunk)
            if written > expected_size:
                raise ValueError('Corrupt asset: ' + name)
            hasher.update(chunk)
            output.write(chunk)
    if written != expected_size or hasher.hexdigest() != expected_sha:
        raise ValueError('Corrupt asset: ' + name)
    if target.suffix:
        catalog.check_content(target)


def extract(archive, stage, records):
    info = _lstat_or_none(archive)
    if info is None or stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ValueError('Corrupt archive: ' + str(archive))
    seen = set()
    try:
        with tarfile.open(archive, 'r|zst', stream=True) as stream:
            for item in stream:
                name = item.name
                if name in seen or name not in records:
                    raise ValueError(f'Unexpected archive member: {name}')
                _extract_member(stream, item, stage, name, records[name])
                seen.add(name)
    except (EOFError, *_ZSTD_ERRORS) as error:
        raise ValueError('Corrupt archive: ' + str(archive)) from error
    if seen != records.keys():
        raise ValueError('Incomplete archive')


def _matches_verified(path, expected_size, expected_sha):
    info = _lstat_or_none(path)
    if info is None or stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return False
    if info.st_size != expected_size:
        return False
    try:
        fd_info, actual = _sha_regular(path)
    except (OSError, ValueError):
        return False
    return fd_info.st_size == expected_size and actual == expected_sha


def _check_parent_chain(root, name):
    current = root
    for part in name.split('/')[:-1]:
        current = current / part
        info = _lstat_or_none(current)
        if info is None:
            return
        if stat.S_ISLNK(info.st_mode):
            raise ValueError('Link in path: ' + name)
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError('Existing file conflicts with directory: ' + name)


def _require_statvfs(info, required_bytes, required_inodes, label):
    block = info.f_frsize or info.f_bsize or 4096
    if info.f_bavail * block < required_bytes:
        raise ValueError('Insufficient disk space to ' + label)
    if info.f_files > 0 and info.f_favail < required_inodes:
        raise ValueError('Insufficient free inodes to ' + label)


def _link_cross_fs(staged, target, name, expected_size, expected_sha):
    # stage in a private 0o700 temp dir inside target.parent (same filesystem) so os.link stays atomic
    parent_stat = os.statvfs(target.parent)
    unit = max(4096, parent_stat.f_frsize or parent_stat.f_bsize or 4096)
    _require_statvfs(parent_stat, ((expected_size + unit - 1) // unit + 2) * unit, 2, 'install ' + name)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.assets-tmp-') as work:
        local = Path(work) / 'file'
        written, actual = _copy_verified_regular(staged, local, expected_size)
        if written != expected_size or actual != expected_sha:
            raise ValueError('Corrupt staged asset: ' + name)
        os.link(local, target)


def _link_no_overwrite(staged, target, name, expected_size, expected_sha):
    try:
        os.link(staged, target)
        return
    except FileExistsError:
        if _matches_verified(target, expected_size, expected_sha):
            return
        raise ValueError('Existing file differs, left untouched: ' + name) from None
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
    try:
        _link_cross_fs(staged, target, name, expected_size, expected_sha)
    except FileExistsError:
        if _matches_verified(target, expected_size, expected_sha):
            return
        raise ValueError('Existing file differs, left untouched: ' + name) from None


def _released_before(path, name, previous):
    return name in previous and any(_matches_verified(path, *record) for record in previous[name][1])


def install(stage, records, previous=None, begin=None):
    root = _root_dir()
    pending, outdated, edited = [], [], []
    for name, (expected_size, expected_sha) in records.items():
        target = _safe_target(root, name)
        _check_parent_chain(root, name)
        info = _lstat_or_none(target)
        if info is None:
            pending.append((name, expected_size, expected_sha, target))
            continue
        if stat.S_ISLNK(info.st_mode):
            raise ValueError('Link in path: ' + name)
        if _matches_verified(target, expected_size, expected_sha):
            continue
        # an unedited file of another release holds nothing of the owner's, so an update may replace it
        (outdated if _released_before(target, name, previous or {}) else edited).append((name, target))
    if edited:
        names = ', '.join(name for name, _ in edited[:5]) + (', ...' if len(edited) > 5 else '')
        raise ValueError(f'Existing file differs, left untouched ({len(edited)}): {names}. Set your edits aside and restore '
                         'again. If you made none, run verify at the commit you restored last')
    if begin:
        begin([row[0] for row in (*pending, *outdated)])
    # links fail on conflicts instead of clobbering new files, and a stopped install is resumable
    for name, expected_size, expected_sha, target in pending:
        staged = _safe_target(stage, name)
        staged_info = _lstat_or_none(staged)
        if staged_info is None or stat.S_ISLNK(staged_info.st_mode) or not stat.S_ISREG(staged_info.st_mode):
            raise ValueError('Corrupt staged asset: ' + name)
        _mkdir_safe(root, name)
        _safe_target(root, name)
        _link_no_overwrite(staged, target, name, expected_size, expected_sha)
    for name, target in outdated:
        # hashing the rest took a while, so look again before letting go of this one
        if not _released_before(target, name, previous):
            raise ValueError('File changed during the restore, left untouched: ' + name)
        os.replace(_safe_target(stage, name), target)
    return len(outdated)


def retire(doc, keys, previous, begin):
    # files an earlier release had & this one dropped would still be found by a folder scan. edited ones stay
    current = {name for group in doc['entries'].values() for name in group}
    dropped = sorted(name for name in previous.keys() - current if previous[name][0] in keys)
    present = [name for name in dropped if _lstat_or_none(_safe_target(ROOT, name)) is not None]
    begin([name for name in present if _released_before(ROOT / name, name, previous)])
    kept = []
    for name in present:
        if _released_before(ROOT / name, name, previous):
            (ROOT / name).unlink()
        else:
            kept.append(name)
    return kept, [name for name in dropped if name not in kept], len(present) - len(kept)


def earlier_releases(pinned):
    # the group & records of each path that still belongs to another release here, see _claim. other bytes are an edit
    records = {}
    for receipt in sorted(CACHE.glob('*.installed.json')):
        digest = receipt.name.removesuffix('.installed.json')
        path = CACHE / (digest + '.json')
        if digest == pinned:
            continue
        if not path.is_file() or not _verify_cached_entry(path, None, digest):
            print("Can't tell what an earlier release installed, so its files stay in place. Missing or damaged:",
                  path.relative_to(ROOT), file=sys.stderr)
            continue
        owned = _read_receipt(CACHE, receipt.name) or {}
        for key, group in catalog.read(path)['entries'].items():
            for name in group.keys() & owned.keys():
                records.setdefault(catalog.relative(name), (key, []))[1].append(group[name])
    return records


def _count_missing_dirs(root, name, stage_dirs, missing_target_dirs):
    prefix = ''
    blocked = False
    for part in name.split('/')[:-1]:
        prefix = f'{prefix}/{part}' if prefix else part
        if prefix in stage_dirs:
            continue
        stage_dirs.add(prefix)
        if blocked:
            continue
        info = _lstat_or_none(root / prefix)
        if info is None:
            missing_target_dirs.add(prefix)
        elif stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            blocked = True


def _check_capacity(cache, root, doc, keys):
    cache_stat = os.statvfs(cache)
    root_stat = os.statvfs(root)
    cache_unit = max(4096, cache_stat.f_frsize or cache_stat.f_bsize or 4096)
    root_unit = max(4096, root_stat.f_frsize or root_stat.f_bsize or 4096)

    missing_bundles = {}
    for key in keys:
        bundle = doc['bundles'][key]
        digest = bundle['sha256']
        if _lstat_or_none(cache / (digest + '.tar.zst')) is None:
            missing_bundles[digest] = bundle['size']
    cache_bytes = sum(((size + cache_unit - 1) // cache_unit + 1) * cache_unit
                      for size in missing_bundles.values())
    cache_inodes = len(missing_bundles) + (2 if missing_bundles else 0)

    stage_dirs, missing_target_dirs = set(), set()
    stage_bytes, file_count = 0, 0
    for key in keys:
        for name, (size, _) in doc['entries'][key].items():
            file_count += 1
            stage_bytes += ((size + root_unit - 1) // root_unit + 1) * root_unit
            _count_missing_dirs(root, name, stage_dirs, missing_target_dirs)
    stage_bytes += (len(stage_dirs) + len(missing_target_dirs) + 1) * root_unit
    root_inodes = 1 + len(stage_dirs) + file_count + len(missing_target_dirs) + 2

    if os.stat(cache).st_dev == os.stat(root).st_dev:
        _require_statvfs(root_stat, cache_bytes + stage_bytes, cache_inodes + root_inodes, 'stage selected bundles')
        return
    if cache_bytes or cache_inodes:
        _require_statvfs(cache_stat, cache_bytes, cache_inodes, 'cache selected bundles')
    _require_statvfs(root_stat, stage_bytes, root_inodes, 'stage selected bundles')


def restore(doc, keys, source=None, remote=None, previous=None, begin=None):
    root = _root_dir()
    cache = local_cache()
    seen_paths = set()
    for key in keys:
        group = doc['entries'][key]
        for name in group:
            catalog.relative(name)
        if seen_paths & group.keys():
            raise ValueError('Conflicting paths between bundles')
        seen_paths.update(group)
    _check_capacity(cache, root, doc, keys)
    records = {}
    # stage on the target filesystem via a private 0o700 dir so hard-links stay same-fs
    with tempfile.TemporaryDirectory(dir=root, prefix='.assets-stage-') as work:
        stage = Path(work)
        for key in keys:
            group, bundle = doc['entries'][key], doc['bundles'][key]
            digest = bundle['sha256']
            path = fetch('blobs/' + digest + '.tar.zst', digest, bundle['size'], source, remote)
            extract(path, stage, group)
            records.update(group)
        if doc['format'] == 4:
            _preflight_evidence(doc, keys, assets=stage)
        return install(stage, records, previous, begin)


def fingerprint(path):
    info = os.lstat(path)
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def _dir_is_safe(root, parent, cache):
    if parent == root:
        return True
    cached = cache.get(parent)
    if cached is not None:
        return cached
    if not _dir_is_safe(root, parent.parent, cache):
        cache[parent] = False
        return False
    info = _lstat_or_none(parent)
    ok = info is None or (not stat.S_ISLNK(info.st_mode) and stat.S_ISDIR(info.st_mode))
    cache[parent] = ok
    return ok


def _inspect_entry(root, dir_cache, key, name, doc, previous):
    path = root / name
    if not _dir_is_safe(root, path.parent, dir_cache):
        return 'corrupt', None
    info = _lstat_or_none(path)
    if info is None:
        return 'missing', None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return 'corrupt', None
    if doc is None:
        return 'unverified', None
    size, digest = doc['entries'][key][name]
    stamp = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    if size != stamp[2]:
        return 'corrupt', None
    if previous and previous.get(name) == stamp:
        return None, stamp
    try:
        fd_info, actual = _sha_regular(path)
    except (OSError, ValueError):
        return 'corrupt', None
    if fd_info.st_size != size or actual != digest or fingerprint(path) != stamp:
        return 'corrupt', None
    return None, stamp


def inspect(indexes, doc, previous=None):
    issues, verified, dir_cache = {}, {}, {}
    for key, names in indexes.items():
        errors = {}
        for name in names:
            reason, stamp = _inspect_entry(ROOT, dir_cache, key, name, doc, previous)
            if reason is not None:
                errors[name] = reason
            elif stamp is not None:
                verified[name] = stamp
        issues[key] = errors
    return issues, verified


def _is_plain(path, dir_cache):
    return _dir_is_safe(ROOT, path.parent, dir_cache) and stat.S_ISREG(os.lstat(path).st_mode)


def _content_error(path):
    try:
        catalog.check_content(path)
    except (OSError, ValueError, EOFError, zlib.error) as error:
        return error
    return None


def accept_edits(issues, settled):
    """Relabel the owner's own changes, which a local build may use.

    Only a file that matched the pinned release here before can be an edit of it. A partial restore or another
    release's file still fails.
    """
    dir_cache = {}
    for errors in issues.values():
        for name, why in errors.items():
            path = ROOT / name
            if name not in settled:
                continue
            if why == 'missing':
                errors[name] = 'removed'
            elif why == 'corrupt' and _is_plain(path, dir_cache):
                if (error := _content_error(path)) is not None:
                    raise ValueError(f'Edited file is unusable: {name}: {error}') from error
                errors[name] = 'edited'


def _describe(name, why, settled, dir_cache):
    # the words people read, by the rules accept_edits uses. the json report & the exit code keep the plain states
    if why != 'corrupt':
        return why
    if not _is_plain(ROOT / name, dir_cache):
        return 'linked or not a file'
    if _content_error(ROOT / name) is not None:
        return 'corrupt'
    return 'edited' if name in settled else 'different'


def _blocked(issues):
    return any(why not in EDITED for errors in issues.values() for why in errors.values())


def _valid_stamp(value):
    return isinstance(value, list) and len(value) == 5 and all(type(item) is int for item in value)


def _read_receipt(cache, receipt_name):
    path = cache / catalog.relative(receipt_name)
    info = _lstat_or_none(path)
    if info is None:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ValueError('Corrupt cache entry, move aside before retry: ' + str(path))
    try:
        stream, _ = _open_regular_readonly(path)
        with stream:
            data = json.loads(stream.read().decode('utf-8'), object_pairs_hook=catalog.unique)
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return {key: value for key, value in data.items() if isinstance(key, str) and _valid_stamp(value)}


def _write_receipt(cache, receipt_name, verified):
    target = cache / catalog.relative(receipt_name)
    info = _lstat_or_none(target)
    if info is not None and (stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode)):
        raise ValueError('Corrupt cache entry, move aside before retry: ' + str(target))
    with tempfile.TemporaryDirectory(dir=cache, prefix='.receipt-') as work:
        pending = Path(work) / 'receipt'
        with pending.open('xb') as output:
            output.write(json.dumps(verified, separators=(',', ':')).encode('utf-8'))
        os.replace(pending, target)


def _claim(cache, receipt_name, names):
    # * a path belongs to the one release it matched last, so an older receipt can't vouch for it later
    for path in cache.glob('*.installed.json'):
        if path.name == receipt_name:
            continue
        prior = _read_receipt(cache, path.name) or {}
        kept = {name: stamp for name, stamp in prior.items() if name not in names}
        if not kept:
            path.unlink()
        elif len(kept) < len(prior):
            _write_receipt(cache, path.name, kept)


def _begin(cache, receipt_name, names):
    # * until its restore is through a path has an empty stamp here & stays in the receipt it came from. so neither
    # release takes what a stopped restore left for an edit
    if names:
        _write_receipt(cache, receipt_name, (_read_receipt(cache, receipt_name) or {}) | dict.fromkeys(names, [0] * 5))


def settled(cache, receipt_name):
    """Read the paths that matched this release here and belong to no other one."""
    receipt = {name: stamp for name, stamp in (_read_receipt(cache, receipt_name) or {}).items() if any(stamp)}
    for path in cache.glob('*.installed.json'):
        if path.name != receipt_name:
            other = _read_receipt(cache, path.name) or {}
            receipt = {name: stamp for name, stamp in receipt.items() if name not in other}
    return receipt


def check_extensions(root=None):
    state = extensions.inspect_target(ROOT if root is None else root)
    return list(state['missing']), dict(state['invalid'])


def _read_quarantined(root):
    path = _safe_target(root, 'tools/assets/quarantined.txt')
    stream, _ = _open_regular_readonly(path)
    with stream:
        return stream.read().decode('utf-8').splitlines()


def _quarantined_for(root, keys):
    prefixes = []
    if 'scratch-edition' in keys:
        prefixes.append('scratch_edition/records/commands/')
    if 'scratch-sk' in keys:
        prefixes.append('scratch_edition/sk/records/commands/')
    if not prefixes:
        return []
    return [path for path in _read_quarantined(root) if path.startswith(tuple(prefixes))]


def _load_descriptor(keys, zone, fmt=None):
    try:
        return catalog.descriptor(ROOT, keys)
    except ValueError as error:
        runtime = catalog.FORMAT_RUNTIME.get(fmt, getattr(catalog, 'RUNTIME', None))
        if not runtime or set(keys) <= set(runtime):
            raise
        try:
            lock, _ = catalog.descriptor(ROOT, runtime)
        except (OSError, ValueError):
            raise error from None
        lock_fmt = lock.get('format')
        groups = catalog.FORMATS.get(lock_fmt, ((), ()))[0]
        label = (zone or 'target').capitalize()
        if lock_fmt == 2 and lock.get('compact') == []:
            raise UnavailableError(
                f"{label} target (--zone {zone}) is unavailable in runtime-only release {lock['version']}"
            ) from error
        if groups and not set(keys) <= set(groups):
            raise UnavailableError(
                f"{label} target (--zone {zone}) is unavailable in format {lock_fmt} release {lock['version']}"
            ) from error
        raise


def _print_path_section(title, paths, verbose):
    if not paths:
        return
    print(title, len(paths))
    if verbose:
        print(*paths, sep='\n')


def _print_issue_summary(issues, verbose):
    for key, errors in issues.items():
        summary = ', '.join(f'{sum(x == why for x in errors.values())} {why}'
                            for why in sorted(set(errors.values())))
        print(key, summary or 'OK')
        if verbose:
            for name, why in errors.items():
                print(' ', why, name)


def _accepts_edits(args):
    # * a release or baseline asks for --full, which never accepts an edit
    return args.action == 'preflight' and not args.full and os.environ.get(LOCAL_EDITS) == '1'


def _print_unavailable(broken, everything):
    zones = [key.removeprefix('zones/') for key in broken if key.startswith('zones/')]
    if everything or set(broken) & set(catalog.BASE):
        print('Available: npm test. Playable builds unavailable.')
    elif zones:
        print('Unavailable: builds of', ', '.join(zones), 'and campaigns that include them.')
    else:
        for key in broken:
            if key == 'scratch-edition':
                what = 'the six-zone compact campaign'
            elif key == 'scratch-sk':
                what = 'the Sonic & Knuckles compact campaign'
            else:
                what = 'the preparation tools'
            print(f"Unavailable: {what}. Zone builds and the multi-zone campaign don't need {key}.")


def _print_next_steps(args, lock, shown, everything):
    states = {why for errors in shown.values() for why in errors.values()}
    broken = [key for key, errors in shown.items() if set(errors.values()) - EDITED]
    _print_unavailable(broken, everything)
    if 'edited' in states and not _accepts_edits(args):
        print('A release or baseline takes only pinned files, so set your edits aside.' if args.full else
              f'Builds refuse edited files unless {LOCAL_EDITS}=1 is set. A damaged file can count as edited, '
              'so check the names.')
    if 'different' in states and _accepts_edits(args):
        print(f"Files that never matched {lock['version']} here don't count as edits. Restore it first.")
    if broken and lock['manifest']:
        if states & {'edited', 'corrupt', 'linked or not a file'}:
            print("Move edited, corrupt or linked files aside first. A restore won't replace them.")
        if 'different' in states:
            print("A restore replaces a different file only if it's from an earlier release. Move any other aside first.")
        zone = ('compact' if 'scratch-edition' in broken
                else 'scratch-sk' if 'scratch-sk' in broken
                else args.zone)
        print('Restore from the private library: npm run assets:restore --' + (f' --zone {zone}' if zone else ''),
              '--from DIRECTORY')
    if not args.verbose:
        print('Exact paths: npm run assets:status --' + (f' --zone {args.zone}' if args.zone else ''), '--verbose')


def report(args, lock, issues, held, commands, dependencies, invalid_dependencies=None):
    invalid = invalid_dependencies or {}
    toolkit = Path(os.environ.get('SA3_TOOLKIT', Path.home() / 'Projects/Tools/agentic-scratch'))
    installed = (toolkit / 'scripts/tools/doctor.ts').is_file()
    if args.json:
        print(json.dumps(dict(
            version=lock['version'],
            toolkitPresent=installed,
            issues=issues,
            withheld=held,
            quarantined=commands,
            missingDependencies=dependencies,
            invalidDependencies=invalid,
        )))
        return
    print('MSIS3&K assets', lock['version'])
    print('Toolkit checkout', 'present' if installed else 'missing')
    _print_path_section('Withheld source modules:', held, args.verbose)
    _print_path_section('Quarantined compact program inputs', commands, args.verbose)
    _print_path_section('Missing third-party extension files', dependencies, args.verbose)
    if invalid:
        print('Invalid third-party extension files', len(invalid))
        if args.verbose:
            for name, why in invalid.items():
                print(' ', name + ':', why)
    owned, dir_cache = {}, {}
    if any('corrupt' in errors.values() for errors in issues.values()):
        # these are only words, so a broken receipt mustn't stop the report. restore still refuses it by name
        with contextlib.suppress(ValueError):
            owned = settled(CACHE, f"{lock['manifest']}.installed.json")
    shown = {key: {name: _describe(name, why, owned, dir_cache) for name, why in errors.items()}
             for key, errors in issues.items()}
    _print_issue_summary(shown, args.verbose)
    everything = bool(held or commands or dependencies or invalid)
    if everything or _blocked(issues):
        _print_next_steps(args, lock, shown, everything)
    elif any(issues.values()):
        print('Local edits accepted. Anything built from them is unreleased.')


def _persist_receipt(lock, keys, receipt_name, verified, gone=()):
    cache = local_cache()
    total_groups = len(lock.get('groups', getattr(catalog, 'GROUPS', ())))
    known = verified
    if len(keys) < total_groups:
        prior = _read_receipt(cache, receipt_name)
        if isinstance(prior, dict):
            known = prior | verified
    _write_receipt(cache, receipt_name, known)
    _claim(cache, receipt_name, verified.keys() | set(gone))


def _record_verified(lock, keys, receipt_name, verified):
    # a current read-only snapshot needs no write. worktree setup relies on a missing receipt being saved
    owned = settled(CACHE, receipt_name)
    if all(owned.get(name) == stamp for name, stamp in verified.items()):
        return
    _persist_receipt(lock, keys, receipt_name, verified)


def _candidate_inputs(zone, folder):
    # the release lock stays pinned, even when the local stage has a newer set of indexes
    base, _ = catalog.descriptor(ROOT, ())
    staged = folder == ROOT
    fmt = catalog.read(catalog.safe(folder, 'candidate.json'))['format']
    keys = catalog.selection(zone, fmt)
    meta, doc, indexes = catalog.validate_candidate(folder, base, staged_keys=keys if staged else None,
                                                     selected_keys=keys)
    if missing := set(keys) - indexes.keys():
        raise ValueError('Candidate lacks required groups: ' + ', '.join(sorted(missing)))
    if fmt == 4:
        if __package__:
            from . import stage
        else:
            import stage
        stage.check_selected_sources(ROOT, doc, keys, zone)
    return meta, {key: indexes[key] for key in keys}, doc


def _preflight_evidence(doc, keys, *, assets=None, development=False):
    entries = {key: doc['entries'][key] for key in keys}
    evidence.check(ROOT, entries, doc.get('sourceDigests'), assets=assets, development=development)


def _candidate_for(args):
    if args.action not in ('preflight', 'verify') or args.full:
        return None
    candidate = catalog.candidate_directory(ROOT)
    if candidate is None:
        return None
    if args.action == 'verify' and catalog.read(catalog.safe(candidate, 'candidate.json'))['format'] != 4:
        return None
    return candidate


def run(args):
    doc, previous, gone = None, None, ()
    candidate = _candidate_for(args)
    if candidate is not None:
        lock, indexes, doc = _candidate_inputs(args.zone, candidate)
        keys = tuple(indexes)
        held = catalog.withheld(ROOT, args.zone, fmt=lock['format'])
    else:
        fmt = catalog.lock_format(ROOT)
        keys = catalog.selection(args.zone, fmt) if fmt is not None else catalog.selection(args.zone)
        lock, indexes = _load_descriptor(keys, args.zone, fmt)
        held = catalog.withheld(ROOT, args.zone)
    commands = _quarantined_for(ROOT, keys)
    dependencies, invalid = check_extensions(ROOT) if args.action != 'restore' else ([], {})
    _safe_dir(CACHE, 'Linked asset cache')
    receipt_name = f"{lock['manifest']}.installed.json" if lock['manifest'] else None
    if args.action == 'restore':
        source = args.source or (None if args.remote else os.environ.get('MSIS3_ASSETS'))
        doc = manifest(lock, indexes, source, args.remote)
        earlier = earlier_releases(lock['manifest'])
        begin = functools.partial(_begin, local_cache(), receipt_name)
        replaced = restore(doc, keys, source, args.remote, earlier, begin)
        kept, gone, removed = retire(doc, keys, earlier, begin)
        for name in kept:
            print('Edited locally and gone from this release, left in place:', name, file=sys.stderr)
        if replaced or removed:
            print(f'Replaced {replaced} and removed {removed} files that still held another release', file=sys.stderr)
    elif candidate is None and lock['manifest'] and _lstat_or_none(CACHE / (lock['manifest'] + '.json')) is not None:
        doc = manifest(lock, indexes)
        if args.action == 'preflight' and not args.full and receipt_name:
            previous = _read_receipt(CACHE, receipt_name)
    issues, verified = inspect(indexes, doc, previous)
    if candidate is None and doc is not None and _accepts_edits(args):
        accept_edits(issues, settled(CACHE, receipt_name))
    ready = doc is not None and not _blocked(issues)
    if ready and lock['format'] == 4 and args.action in ('restore', 'verify', 'preflight'):
        development = candidate is not None and args.action == 'preflight' and args.zone != 'verification'
        _preflight_evidence(doc, keys, development=development)
    if ready and args.action == 'restore' and receipt_name:
        _persist_receipt(lock, keys, receipt_name, verified, gone)
    elif ready and args.action == 'verify' and candidate is None and receipt_name:
        _record_verified(lock, keys, receipt_name, verified)
    report(args, lock, issues, held, commands, dependencies, invalid)
    if args.action == 'status':
        return 0
    if not ready:
        return 2
    return 2 if (held or commands or dependencies or invalid) and args.action == 'preflight' else 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('status', 'verify', 'restore', 'preflight'))
    parser.add_argument('--zone')
    parser.add_argument('--full', action='store_true', help='ignore installation receipts during release preflight')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--from', dest='source')
    source.add_argument('--remote')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--verbose', action='store_true')
    args = parser.parse_args(argv)
    if args.full and args.action != 'preflight':
        parser.error('Only preflight accepts --full')
    if (args.source or args.remote) and args.action != 'restore':
        parser.error('Only restore accepts an input source')
    try:
        return run(args)
    except UnavailableError as error:
        message = str(error)
        if args.json:
            print(json.dumps({'error': message, 'status': 'unavailable'}))
        else:
            print('Asset target unavailable:', message, file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, KeyError, tarfile.TarError, subprocess.SubprocessError) as error:
        message = 'Remote transfer failed' if isinstance(error, subprocess.SubprocessError) else str(error)
        if args.json:
            print(json.dumps({'error': message, 'status': 'incompatible'}))
        else:
            print('Cannot use asset library:', message, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
