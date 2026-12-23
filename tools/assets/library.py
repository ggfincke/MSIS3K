# tools/assets/library.py
# restore reviewed game data from an offline archive store or an explicit rclone remote

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

if __package__:
    from . import catalog
else:
    import catalog

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / 'cache' / 'assets'


def local_cache():
    if CACHE.resolve() != CACHE:
        raise ValueError('Refusing a linked cache directory')
    CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    return CACHE


def fetch(relative, digest, size, source, remote):
    cache = local_cache()
    target = catalog.safe(cache, digest + ('.json' if relative.endswith('.json') else '.tar.zst'))
    if target.exists():
        if (size is None or target.stat().st_size == size) and catalog.sha(target) == digest:
            return target
        raise ValueError('Corrupt cache entry, move aside before retry: ' + str(target))
    with tempfile.TemporaryDirectory(dir=cache) as work:
        pending = Path(work) / 'download'
        if source:
            original = catalog.safe(Path(source).expanduser().resolve(strict=True), relative)
            if not original.is_file() or (size is not None and original.stat().st_size != size):
                raise ValueError('Missing or corrupt object: ' + relative)
            shutil.copyfile(original, pending)
        elif remote:
            if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*:[^:\r\n]*', remote):
                raise ValueError('Supply a locally configured rclone remote and assets folder')
            subprocess.run(['rclone', 'copyto', '--retries', '2', '--low-level-retries', '1',
                            '--max-transfer', str((size or 128 * 1024**2) + 1), '--',
                            remote.rstrip('/') + '/' + relative, str(pending)], check=True, timeout=600, stderr=subprocess.PIPE)
        else:
            raise ValueError('Cache miss. Supply --from DIRECTORY or --remote NAME:PATH to restore.')
        if (size is not None and pending.stat().st_size != size) or catalog.sha(pending) != digest:
            raise ValueError('Corrupt object: ' + relative)
        os.link(pending, target)
    return target


def manifest(lock, indexes, source=None, remote=None):
    if lock['manifest'] is None:
        raise ValueError('Source preview has no approved asset release')
    path = fetch('versions/' + lock['version'] + '/manifest.json', lock['manifest'], None, source, remote)
    return catalog.validate(catalog.read(path), lock, indexes)


def extract(archive, stage, records):
    seen = set()
    with tarfile.open(archive, 'r|zst', stream=True) as stream:
        for item in stream:
            name = item.name
            if (item.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or item.sparse is not None
                    or item.mode & 0o7111 or name in seen or name not in records or item.size != records[name][0]):
                raise ValueError(f'Unexpected archive member: {name}')
            target = catalog.safe(stage, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with stream.extractfile(item) as data, target.open('xb') as output:
                shutil.copyfileobj(data, output)
            if catalog.sha(target) != records[name][1]:
                raise ValueError('Corrupt asset: ' + name)
            if target.suffix:
                catalog.check_content(target)
            seen.add(name)
    if seen != records.keys():
        raise ValueError('Incomplete archive')


def install(stage, records):
    pending = []
    for name, (_, expected) in records.items():
        target = catalog.safe(ROOT, name)
        if target.exists():
            if not target.is_file() or catalog.sha(target) != expected:
                raise ValueError('Existing file differs, left untouched: ' + name)
        else:
            pending.append(name)
    # links fail on conflicts instead of clobbering new files, and a stopped install is resumable
    for name in pending:
        target = catalog.safe(ROOT, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(stage / name, catalog.safe(ROOT, name))


def restore(doc, keys, source=None, remote=None):
    cache = local_cache()
    unit = max(4096, os.statvfs(cache).f_frsize)
    required = sum(((size + unit - 1) // unit + 1) * unit
                   for key in keys for size, _ in doc['entries'][key].values())
    required += sum(doc['bundles'][key]['size'] for key in keys
                    if not (cache / (doc['bundles'][key]['sha256'] + '.tar.zst')).exists())
    if shutil.disk_usage(cache).free < required:
        raise ValueError('Insufficient disk space to stage selected bundles')
    records = {}
    with tempfile.TemporaryDirectory(dir=cache) as work:
        for key in keys:
            group, bundle = doc['entries'][key], doc['bundles'][key]
            if records.keys() & group.keys():
                raise ValueError('Conflicting paths between bundles')
            digest = bundle['sha256']
            path = fetch('blobs/' + digest + '.tar.zst', digest, bundle['size'], source, remote)
            extract(path, Path(work), group)
            records.update(group)
        install(Path(work), records)


def fingerprint(path):
    info = path.stat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def inspect(indexes, doc, previous=None):
    issues, verified = {}, {}
    for key, names in indexes.items():
        errors = {}
        for name in names:
            path = ROOT / name
            if not path.exists() and not path.is_symlink():
                errors[name] = 'missing'
            elif path.is_symlink() or not path.is_file() or path.resolve() != path:
                errors[name] = 'corrupt'
            elif doc is None:
                errors[name] = 'unverified'
            else:
                size, digest = doc['entries'][key][name]
                stamp = fingerprint(path)
                if size != stamp[2] or (not previous or previous.get(name) != stamp) and (
                        catalog.sha(path) != digest or fingerprint(path) != stamp):
                    errors[name] = 'corrupt'
                else:
                    verified[name] = stamp
        issues[key] = errors
    return issues, verified


def report(args, lock, issues, held, commands, dependencies):
    toolkit = Path(os.environ.get('SA3_TOOLKIT', Path.home() / 'Projects/Tools/agentic-scratch'))
    installed = (toolkit / 'scripts/tools/doctor.ts').is_file()
    if args.json:
        print(json.dumps(dict(version=lock['version'], toolkitPresent=installed, issues=issues, withheld=held,
                              quarantined=commands, missingDependencies=dependencies)))
        return
    print('MSIS3&K assets', lock['version'])
    print('Toolkit checkout', 'present' if installed else 'missing')
    if held:
        print('Withheld source modules:', len(held))
        if args.verbose:
            print(*held, sep='\n')
    for title, paths in [('Quarantined compact program inputs', commands),
                         ('Missing third-party extension files', dependencies)]:
        if paths:
            print(title, len(paths))
            if args.verbose:
                print(*paths, sep='\n')
    for key, errors in issues.items():
        print(key, ', '.join(f'{sum(x == why for x in errors.values())} {why}'
                             for why in sorted(set(errors.values()))) or 'OK')
        if args.verbose:
            for name, why in errors.items():
                print(' ', why, name)
    if held or commands or dependencies or any(issues.values()):
        print('Available: npm test. Playable builds unavailable. Add --verbose or --json for exact paths.')


def run(args):
    keys = catalog.selection(args.zone)
    lock, indexes = catalog.descriptor(ROOT, keys)
    held = (ROOT / 'tools/assets/withheld.txt').read_text().splitlines()
    commands = (ROOT / 'tools/assets/quarantined.txt').read_text().splitlines() if 'scratch-edition' in keys else []
    required = (ROOT / 'tools/assets/dependencies.txt').read_text().splitlines()
    dependencies = [p for p in required if not catalog.safe(ROOT, p).is_file()]
    doc, previous = None, None
    receipt = CACHE / (str(lock['manifest']) + '.installed.json')
    if CACHE.resolve() != CACHE:
        raise ValueError("Linked asset cache")
    if args.action == 'restore':
        source = args.source or (None if args.remote else os.environ.get('MSIS3_ASSETS'))
        doc = manifest(lock, indexes, source, args.remote)
        restore(doc, keys, source, args.remote)
    elif lock['manifest'] and (CACHE / (lock['manifest'] + '.json')).exists():
        doc = manifest(lock, indexes)
        if args.action == 'preflight' and not args.full and receipt.is_file():
            previous = catalog.read(catalog.safe(CACHE, receipt.name))
    issues, verified = inspect(indexes, doc, previous)
    report(args, lock, issues, held, commands, dependencies)
    if args.action == 'status':
        return 0
    if any(issues.values()) or doc is None:
        return 2
    if args.action != 'preflight':
        if receipt.is_file() and len(keys) < len(catalog.GROUPS):
            prior = catalog.read(catalog.safe(CACHE, receipt.name))
            if isinstance(prior, dict):
                verified = prior | verified
        with tempfile.TemporaryDirectory(dir=local_cache()) as work:
            pending = Path(work) / 'receipt'
            pending.write_text(json.dumps(verified, separators=(',', ':')))
            pending.replace(receipt)
    return 2 if (held or commands or dependencies) and args.action == 'preflight' else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('status', 'verify', 'restore', 'preflight'))
    parser.add_argument('--zone')
    parser.add_argument('--full', action='store_true', help='ignore installation receipts during release preflight')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--from', dest='source')
    source.add_argument('--remote')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--verbose', action='store_true')
    args = parser.parse_args()
    if args.full and args.action != 'preflight':
        parser.error('Only preflight accepts --full')
    if (args.source or args.remote) and args.action != 'restore':
        parser.error('Only restore accepts an input source')
    try:
        return run(args)
    except (OSError, ValueError, TypeError, KeyError, tarfile.TarError, subprocess.SubprocessError) as error:
        message = 'Remote transfer failed' if isinstance(error, subprocess.SubprocessError) else str(error)
        if args.json:
            print(json.dumps({'error': message, 'status': 'incompatible'}))
        else:
            print('Cannot use asset library:', message, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
