# tools/assets/send.py
# send a packed asset release to the private assets folder, check it there and retire older files

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

if __package__:
    from . import catalog, library, release
else:
    import catalog
    import library
    import release

# the branch other checkouts restore from
MAIN = 'origin/main'
# names the one google robot account hosted CI restores with. its address stays out of the public source
READER = 'MSIS3_DRIVE_READER'
ROBOT = '.gserviceaccount.com'


def rclone(*args, absent=None):
    done = subprocess.run(['rclone', *args], capture_output=True, text=True)
    # 3 is a folder that isn't there, the normal answer before the first upload
    if done.returncode == 3 and absent is not None:
        return absent
    if done.returncode:
        raise ValueError(f'rclone {args[0]} failed: ' + done.stderr.strip()[-300:])
    return done.stdout


def folder(target):
    # the folder library.py restore takes, or an absolute local one
    if not re.fullmatch(r'/[^:\r\n]+|[a-zA-Z0-9_][a-zA-Z0-9_.-]*:[^:\r\n]*', target):
        raise ValueError('Supply a configured rclone remote and assets folder as NAME:PATH')
    return target.rstrip('/')


def robot(entry):
    expected, address = os.environ.get(READER, '').lower(), (entry.get('emailAddress') or '').lower()
    kind = entry.get('type'), entry.get('role')
    return kind == ('user', 'reader') and address.endswith(ROBOT) and address == expected


def listing(target):
    """Read name, size and SHA-256 of every file in the folder, refusing twins and files others can open."""
    text = rclone('lsjson', '-R', '--files-only', '--hash', '--hash-type', 'sha256', '--metadata',
                  '--drive-metadata-permissions', 'read', '--', target, absent='[]')
    found = {}
    for row in json.loads(text):
        name = row['Path']
        if name in found:
            raise ValueError('Two remote files share a name: ' + name)
        # Drive always answers with the owner's own entry. only a local folder has no list
        access = json.loads((row.get('Metadata') or {}).get('permissions', '[]'))
        if not access and not target.startswith('/'):
            raise ValueError('No access list for ' + name)
        others = [entry for entry in access if entry.get('role') != 'owner']
        if access and len(access) - len(others) != 1:
            raise ValueError('No single owner in the access list for ' + name)
        if len(others) > 1 or not all(robot(entry) for entry in others):
            raise ValueError(f'A remote file is shared with someone {READER} does not name: {name}')
        found[name] = [row['Size'], (row.get('Hashes') or {}).get('sha256')]
    return found


def blobs(doc):
    return {f"blobs/{meta['sha256']}.tar.zst": [meta['size'], meta['sha256']] for meta in doc['bundles'].values()}


def manifest_name(version):
    return f'versions/{version}/manifest.json'


def pins():
    """Read the manifest digest of every release this project ever pinned from the history of its lock."""
    found = {}
    for commit in release.git('log', '--format=%H', 'HEAD', '--', release.LOCK).split():
        lock = json.loads(release.git('show', f'{commit}:{release.LOCK}'))
        if lock['manifest']:
            found.setdefault(lock['version'], lock['manifest'])
    return found


def earlier(store, version, history):
    """List what older releases may have left in the folder, as far as manifests on this machine name it."""
    rows = {}
    # a version sent from a branch can be replaced before the merge. then only the store knows it
    packed = {path.parent.name: catalog.read(path)['manifest'] for path in store.glob(f'versions/v*/{release.LOCK}')}
    for name, digest in (packed | history).items():
        if int(name[1:]) >= int(version[1:]):
            continue
        rows[manifest_name(name)] = digest
        for path in (library.CACHE / (digest + '.json'), catalog.safe(store, manifest_name(name))):
            if path.is_file() and catalog.sha(path) == digest:
                rows |= {blob: row[1] for blob, row in blobs(catalog.read(path)).items()}
                break
    return rows


def compare(found, wanted, older):
    """Return the names still to send, the manifest last. Anything already there has to be a known file, unchanged."""
    for name, row in found.items():
        if name not in wanted and name not in older:
            hint = ' A stopped copy left it, so you can delete it' if name.endswith('.partial') else ''
            raise ValueError(f'Unexpected remote file: {name}. No manifest in the store or cache/assets names it.' + hint)
        same = row == wanted[name] if name in wanted else row[1] == older[name]
        if not same:
            raise ValueError('Remote file differs: ' + name)
    return sorted((name for name in wanted if name not in found), key=lambda name: (name.startswith('versions/'), name))


def require_local(store, names, wanted):
    for name in names:
        path = catalog.safe(store, name)
        if not path.is_file():
            raise ValueError(f'Neither the store nor the remote has {name}')
        if [path.stat().st_size, catalog.sha(path)] != wanted[name]:
            raise ValueError('Corrupt file in the store: ' + name)


def seal(**facts):
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode('utf-8')).hexdigest()


def approve(args, digest):
    if args.approve != digest:
        raise ValueError('The approved plan is not this one. Read the plan again')


def show(mark, name, row):
    print(f'{mark:<5} {row[0]:>13,} {row[1][:12]} {name}')


def send(args, target, store, wanted, older):
    todo = compare(listing(target), wanted, older)
    require_local(store, todo, wanted)
    # the whole release rather than what is left of it, so a stopped upload goes on under the same approval
    digest = seal(action='send', target=target, files=wanted)
    if args.action == 'plan':
        for name, row in wanted.items():
            show('send' if name in todo else 'there', name, row)
        print(f'{len(todo)} to send to {target}, {sum(wanted[name][0] for name in todo):,} bytes\nPLAN {digest}')
        return
    approve(args, digest)
    for name in todo:
        # a manifest without its bundles would look like a release
        if name.startswith('versions/') and compare(listing(target), wanted, older) != [name]:
            raise ValueError('Bundles are missing, so the manifest stays here')
        rclone('copyto', '--immutable', '--checksum', '--retries', '3', '--', str(store / name), f'{target}/{name}')
        if listing(target).get(name) != wanted[name]:
            raise ValueError('The uploaded file does not match: ' + name)
        print('sent', name, flush=True)
    verify(target, wanted, older)


def verify(target, wanted, older):
    found = listing(target)
    left = compare(found, wanted, older)
    if left:
        raise ValueError(f'The remote release is incomplete, {len(left)} files are missing: {left[0]}')
    private = '' if target.startswith('/') else f', each open to the owner & at most the reader {READER} names'
    print(f'VERIFIED {len(wanted)} files by size & SHA-256{private}')
    return found


def prune(args, target, wanted, older):
    """Move the files only older releases used to Drive's trash, once main pins the new one."""
    merged = json.loads(release.git('show', f'{MAIN}:{release.LOCK}'))
    if [merged['version'], merged['manifest']] != [args.version, wanted[manifest_name(args.version)][1]]:
        raise ValueError(f"{MAIN} pins {merged['version']}. Merge the pin of {args.version} and fetch it first. "
                         'Until then builds of main still need the older files')
    old = {name: row for name, row in sorted(verify(target, wanted, older).items()) if name not in wanted}
    if not old:
        print('Nothing to prune')
        return
    # this seals the exact files on the list, so a changed folder needs a new look
    digest = seal(action='prune', target=target, files=wanted, old=old)
    if args.approve is None:
        for name, row in old.items():
            show('old', name, row)
        where = 'delete, a local folder has no trash' if target.startswith('/') else "move to Drive's trash"
        print(f'{len(old)} to {where}, {sum(row[0] for row in old.values()):,} bytes\nPLAN {digest}')
        return
    approve(args, digest)
    for name in old:
        rclone('deletefile', '--drive-use-trash=true', '--', f'{target}/{name}')
        print('pruned', name, flush=True)
    if verify(target, wanted, older).keys() != wanted.keys():
        raise ValueError('The folder still holds other files')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Send a packed asset release to the folder library.py restores from.')
    parser.add_argument('action', choices=('plan', 'send', 'verify', 'prune'))
    parser.add_argument('target', metavar='REMOTE:FOLDER')
    parser.add_argument('--store', required=True, metavar='DIR', help='the store release.py packed into')
    parser.add_argument('--version', required=True, metavar='vN')
    parser.add_argument('--approve', metavar='PLAN', help='the digest plan or prune printed')
    args = parser.parse_args(argv)
    if args.approve and args.action not in ('send', 'prune'):
        parser.error('Only send and prune accept --approve')
    try:
        target, store = folder(args.target), release.store_path(args.store)
        _, lock, doc = release.opened(store, args.version)
        manifest = catalog.safe(store, manifest_name(args.version))
        wanted = blobs(doc) | {manifest_name(args.version): [manifest.stat().st_size, lock['manifest']]}
        history = pins()
        if history.get(args.version, lock['manifest']) != lock['manifest']:
            raise ValueError(f'The project pins another {args.version} than the one in this store')
        older = earlier(store, args.version, history)
        if args.action == 'verify':
            verify(target, wanted, older)
        elif args.action == 'prune':
            prune(args, target, wanted, older)
        else:
            send(args, target, store, wanted, older)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f'Cannot {args.action} the release:', error, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
