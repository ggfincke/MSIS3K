# tools/assets/release.py
# compare the private inputs with the pinned asset release, pack the next release and pin it

import argparse
from collections import Counter
from dataclasses import dataclass
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile
import tempfile
import zlib

if __package__:
    from . import catalog, check_source, library
else:
    import catalog
    import check_source
    import library

ROOT = library.ROOT
FORMAT = 3
LOCK = 'assets.lock.json'
# a restore refuses to download a larger manifest
MAX_MANIFEST_BYTES = 128 * 1024**2
SHOWN = 20

DONOR_PIN = 'reference/sa3/donor-pin.json'
DONOR_MANIFEST = 'reference/sa3/prepared/manifest.json'
DONOR_FRAMES = 'reference/sa3/prepared/assets/'
HUD = 'assets/minimal-hud.json'
AUDIO_PINS = 'assets/flac-pins.json'
AUDIO_FORMS = ('as it is', 'mono, the left channel', 'mono, the channel mean')
COMPACT_MEDIA = 'scratch_edition/media/manifest.json'
COMPACT_BLOBS = 'scratch_edition/media/blobs/'


@dataclass(frozen=True)
class Draft:
    """What the next release would hold, beside the pinned one it follows."""
    # the pinned manifest
    previous: dict
    # [size, sha256] by path, for each group
    entries: dict
    # paths that are indexed, not on disk & not named by --remove
    missing: tuple
    # data files no index names, w/ the groups each could join
    found: dict
    # files beside released ones whose name or kind no release takes
    refused: tuple


def git(*args):
    return check_source.run_git(ROOT, '--no-optional-locks', *args).decode('utf-8', 'replace')


def store_path(name):
    store = Path(name).expanduser().resolve()
    if store.is_relative_to(ROOT) or ROOT.is_relative_to(store):
        raise ValueError('Keep the release store outside the checkout')
    return store


def pinned():
    lock, indexes = catalog.descriptor(ROOT)
    if lock['format'] != FORMAT or lock['manifest'] is None:
        raise ValueError(f'This checkout has to pin a format {FORMAT} release first')
    # * a file still at an earlier release would look like an edit & undo the pinned one
    receipt = library.settled(library.CACHE, lock['manifest'] + '.installed.json')
    behind = [name for names in indexes.values() for name in names if name not in receipt]
    if behind or not (library.CACHE / (lock['manifest'] + '.json')).is_file():
        raise ValueError(f"{len(behind)} files never matched {lock['version']} here. Restore --zone compact and "
                         f"--zone regeneration first, with your edits set aside: {behind[0] if behind else 'its manifest'}")
    return library.manifest(lock, indexes)


def following(version):
    if version == 'preview':
        raise ValueError('This checkout pins no release yet')
    return f'v{int(version[1:]) + 1}'


def allowed(name):
    groups = []
    for key in catalog.GROUPS:
        try:
            catalog.data_path(key, name)
        except ValueError:
            continue
        groups.append(key)
    return groups


def candidates(entries):
    """List the data files no index names, each with the groups it could join, and those no group takes."""
    known = {name for group in entries.values() for name in group}
    folders = {}
    for key, group in entries.items():
        for folder in {name.rpartition('/')[0] for name in group}:
            while folder:
                folders.setdefault(folder, set()).add(key)
                folder = folder.rpartition('/')[0]
    found, refused, used = {}, [], {name.rpartition('/')[0] for name in known}
    # git leaves out its own files here & never follows a link
    roots = sorted({name.split('/')[0] for name in known})
    for name in git('ls-files', '-z', '--others', '--', *roots).split('\0'):
        if not name or name in known:
            continue
        # a line break or invisible character would corrupt the path index
        plain = name.isprintable() and '/ ' not in name and not name.startswith(' ')
        groups = allowed(name) if plain and (ROOT / name).is_file() and not (ROOT / name).is_symlink() else []
        if not groups:
            # builds & evidence have folders of their own, so only a neighbor of released files is worth a word
            if name.rpartition('/')[0] in used:
                refused.append(name)
            continue
        # shared, characters & audio overlap, so the group that fills the nearest folder decides
        near = next((folders[str(up)] for up in PurePosixPath(name).parents if str(up) in folders), set())
        found[name] = [key for key in groups if key in near] or groups
    return found, tuple(refused)


def select(entries, found, add, remove):
    """Give every path of the next release its group. Only what the owner named joins or leaves."""
    groups = {name: key for key, group in entries.items() for name in group}
    for name in remove:
        if name not in groups:
            raise ValueError('Cannot remove a file that is in no index: ' + name)
        if os.path.lexists(ROOT / name):
            raise ValueError(f'Cannot remove {name} while it is on disk, or builds here would keep reading it')
        del groups[name]
    for item in add:
        key, _, name = item.rpartition(':')
        if name in groups:
            raise ValueError('Already in the release: ' + name)
        if name not in found or key and key not in allowed(name):
            raise ValueError(f'Cannot add {item}. It has to be a regular data file in a folder of its group, unknown to Git')
        choices = [key] if key else found[name]
        if len(choices) > 1:
            raise ValueError(f"{name} fits {', '.join(choices)}. Name one, as in --add {choices[0]}:{name}")
        groups[name] = choices[0]
    return groups


def record(name):
    try:
        info, digest = library._sha_regular(ROOT / name)
        if info.st_mode & 0o111:
            raise ValueError('Executable file')
        catalog.check_content(ROOT / name)
    except (OSError, ValueError, EOFError, zlib.error) as error:
        raise ValueError(f'Cannot release {name}: {error}') from error
    return [info.st_size, digest]


def incomplete(missing):
    names = ', '.join(missing[:3]) + (', ...' if len(missing) > 3 else '')
    return ValueError(f'{len(missing)} indexed files are missing. Restore them or name each with --remove: {names}')


def draft(add, remove, partial=False):
    previous = pinned()
    found, refused = candidates(previous['entries'])
    groups = select(previous['entries'], found, add, remove)
    for folder in sorted({name.rpartition('/')[0] for name in groups}):
        catalog.safe(ROOT, folder)
    missing = tuple(name for name in sorted(groups) if not os.path.lexists(ROOT / name))
    if missing and not partial:
        raise incomplete(missing)
    entries = {key: {} for key in catalog.GROUPS}
    # every file is read each time. a size & date can stay the same while the bytes change
    for name in sorted(groups.keys() - set(missing)):
        entries[groups[name]][name] = record(name)
    return Draft(previous, entries, missing, {name: keys for name, keys in found.items() if name not in groups}, refused)


def changes(work):
    result, missing = {}, set(work.missing)
    for key, old in work.previous['entries'].items():
        new, rows = work.entries[key], []
        for name in sorted(old.keys() | new.keys()):
            if name in missing:
                rows.append(('missing', name))
            elif old.get(name) != new.get(name):
                rows.append(('added' if name not in old else 'changed' if name in new else 'removed', name))
        if rows:
            result[key] = rows
    return result


def describe(changed, limit=None):
    lines = []
    for key, rows in changed.items():
        counts = Counter(word for word, _ in rows)
        lines.append(key + ': ' + ', '.join(f'{count} {word}' for word, count in sorted(counts.items())))
        lines += [f'  {word:<8} {name}' for word, name in rows[:limit]]
        if limit and len(rows) > limit:
            lines.append(f'  ... and {len(rows) - limit} more, plan --verbose lists them')
    return lines


def load(name, group):
    if name not in group:
        raise ValueError('Missing from the release: ' + name)
    return catalog.read(ROOT / name)


def check_donor(entries):
    # the pin names the prepared manifest, which names every frame. both name the same original
    shared = entries['shared']
    pin, prepared = load(DONOR_PIN, shared), load(DONOR_MANIFEST, shared)
    source, assets, frames = prepared['source'], prepared['assets'], set()
    if not pin['path'].strip() or [source['path'], source['sha256']] != [pin['path'], catalog.digest(pin['sha256'])]:
        raise ValueError('The prepared donor manifest names another original than its pin')
    if pin['prepared']['path'] != DONOR_MANIFEST or pin['prepared']['sha256'] != shared[DONOR_MANIFEST][1]:
        raise ValueError('The donor pin names another prepared manifest')
    if prepared['schemaVersion'] != 1 or not assets:
        raise ValueError('Unsupported or empty prepared donor manifest')
    for name, row in assets.items():
        if 'md5' in row and (not re.fullmatch('[a-f0-9]{32}', row['md5']) or name != row['md5'] + '.png'):
            raise ValueError('Invalid donor frame name: ' + name)
        if row['path'] in frames or shared.get(row['path']) != [row['byteLength'], row['sha256']]:
            raise ValueError('Missing, changed or repeated donor frame: ' + row['path'])
        frames.add(row['path'])
    if frames != {name for name in shared if name.startswith(DONOR_FRAMES)}:
        raise ValueError('The donor frames differ from their prepared manifest')


def check_audio(entries):
    doc = load(AUDIO_PINS, entries['audio'])
    catalog.fields(doc, ('encoder', 'flags', 'pins'))
    wavs = {row[1] for group in entries.values() for name, row in group.items() if name.endswith('.wav')}
    if type(doc['flags']) is not list or not all(text.strip() for text in [doc['encoder'], *doc['flags']]):
        raise ValueError('Invalid audio encoder or flags')
    if not doc['flags'] or not doc['pins'] or not wavs:
        raise ValueError('Empty audio flags, pins or inputs')
    for wav, row in doc['pins'].items():
        catalog.fields(row, ('flac', 'form', 'sound'))
        catalog.digest(wav)
        catalog.digest(row['flac'])
        if not row['sound'].strip() or row['form'] not in AUDIO_FORMS:
            raise ValueError(f"Invalid audio pin: {row['sound']!r}, {row['form']!r}")
        # the mono forms are mixed during a build, so no file here has their bytes
        if row['form'] == 'as it is' and wav not in wavs:
            raise ValueError('Missing or changed pinned audio input: ' + row['sound'])


def check_hud(entries):
    # regular play draws this art, so a path outside the shared bundle would only fail at build time
    doc = load(HUD, entries['shared'])
    if not doc:
        raise ValueError('Empty HUD catalog')
    for name, row in doc.items():
        catalog.fields(row, ('path', 'sha256'))
        if entries['shared'].get(row['path'], [None, None])[1] != catalog.digest(row['sha256']):
            raise ValueError('Missing or changed HUD image: ' + name)


def check_levels(entries):
    for key, group in entries.items():
        for name in group:
            if not key.startswith('zones/') or not name.endswith('/level.json'):
                continue
            inputs = load(name, group)['buildInputs']
            if type(inputs) is not list:
                raise ValueError('Invalid decoded level: ' + name)
            for item in inputs:
                if str(PurePosixPath(name).parent / catalog.relative(item)) not in group:
                    raise ValueError(f'Missing decoded level input: {item}, named by {name}')


def check_compact(entries):
    # its media manifest names every blob in its own group & the art it borrows from the runtime groups
    own = entries['scratch-edition']
    media = load(COMPACT_MEDIA, own)['entries'].values()
    blobs = {row['path']: [row['size'], row['sha256']] for row in media if row['source'] == 'extracted'}
    if blobs != {name: row for name, row in own.items() if name.startswith(COMPACT_BLOBS)}:
        raise ValueError('The compact media blobs differ from their manifest')
    runtime = {name for key in catalog.RUNTIME for name in entries[key]}
    lost = sorted({row['path'] for row in media if row['source'] == 'tracked'} - runtime)
    if lost:
        raise ValueError('The compact campaign needs a file no runtime group holds: ' + lost[0])


def check_regeneration(entries):
    # CI runs the same check once the new index is committed
    for name in entries['regeneration']:
        if not catalog.safe(ROOT, name.removeprefix('reference/regeneration/').removesuffix('.json')).is_file():
            raise ValueError('Regeneration file without a tool: ' + name)


def media_pins(value):
    # what collectMediaPins in tools/build/build-inputs.mjs takes for a frame or sound
    if isinstance(value, dict):
        if value.get('path') and value.get('sha256') and (value.get('pivot') or 'sampleCount' in value):
            yield value['path'], value['sha256']
            return
        value = value.values()
    elif not isinstance(value, list):
        return
    for item in value:
        yield from media_pins(item)


def check_catalogs(entries):
    # a build stops at a frame or sound that isn't the one its catalog names
    names = set(catalog.read(ROOT / 'engine/constants.json')['ENGINE_CATALOGS'])
    for zone in catalog.ZONES:
        listed = catalog.read(ROOT / f'zones/{zone}/manifest.json')['catalogs']
        names |= {os.path.normpath(f'zones/{zone}/{name}') for name in listed}
    runtime = {name: row for key in catalog.RUNTIME for name, row in entries[key].items()}
    for name in sorted(names):
        if name not in runtime:
            raise ValueError('Missing from the release: ' + name)
        payload = (ROOT / name).read_bytes()
        for path, digest in media_pins(json.loads(gzip.decompress(payload) if name.endswith('.gz') else payload)):
            if path not in runtime:
                raise ValueError(f'{name} names a file outside the release: {path}')
            if runtime[path][1] != digest:
                raise ValueError(f'{name} has another hash for {path}. Update its entry')


def check_references(entries):
    for check in (check_donor, check_audio, check_hud, check_levels, check_catalogs, check_compact, check_regeneration):
        try:
            check(entries)
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"Malformed record in {check.__name__.replace('_', ' ')}: {error!r}") from error


def stale_compact(entries):
    # the compact build checks the bytes of borrowed art, so an edit there needs a new line in its media manifest too
    current = {name: row for key in catalog.RUNTIME for name, row in entries[key].items()}
    media = load(COMPACT_MEDIA, entries['scratch-edition'])['entries'].values()
    return sorted({row['path'] for row in media if row['source'] == 'tracked'
                   and current[row['path']] != [row['size'], row['sha256']]})


def warn_stale(entries):
    stale = stale_compact(entries)
    if stale:
        names = ', '.join(stale[:3]) + (', ...' if len(stale) > 3 else '')
        print(f'Warning: the compact build refuses changed art until {COMPACT_MEDIA} has its new size & hash: {names}')


def check_provenance(text):
    if not text.strip():
        raise ValueError('Say in --provenance what changed and where it came from')
    check_source.check_text('provenance', text)
    if re.search(r'drive[.]google[.]com|/(?:home|Users)/', text, re.I):
        raise ValueError('provenance: rejected private link or path')


def clean_head():
    # the manifest names this commit, so the code these files were checked with has to be in it
    if check_source.resolve_repo(ROOT) != ROOT:
        raise ValueError('The project folder is not a Git checkout of its own')
    if git('status', '--porcelain', '--untracked-files=all'):
        raise ValueError('Commit your changes first, a release names the commit it was packed from')
    head = git('rev-parse', 'HEAD').strip()
    # refuses tracked links & private paths
    check_source.list_tree(ROOT, head)
    return head


def held(store, digest, size):
    """Tell whether the store has this bundle. One with other bytes is never used or replaced."""
    path = catalog.safe(store, f'blobs/{digest}.tar.zst')
    if not path.exists():
        return False
    if path.stat().st_size != size or catalog.sha(path) != digest:
        raise ValueError('Corrupt file in the store: ' + path.name)
    return True


def bundle(store, records):
    blobs = catalog.safe(store, 'blobs')
    blobs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=blobs, prefix='.pack-') as work:
        pending = Path(work) / 'bundle'
        with tarfile.open(pending, 'w|zst', format=tarfile.PAX_FORMAT) as output:
            for name in sorted(records):
                payload = (ROOT / name).read_bytes()
                if [len(payload), hashlib.sha256(payload).hexdigest()] != records[name]:
                    raise ValueError('Changed while packing: ' + name)
                # owner & date stay at tarfile's zero defaults, so the same files always give the same archive
                item = tarfile.TarInfo(name)
                item.size, item.mode = len(payload), 0o600
                output.addfile(item, io.BytesIO(payload))
        digest, size = catalog.sha(pending), pending.stat().st_size
        if not held(store, digest, size):
            os.link(pending, blobs / f'{digest}.tar.zst')
    return {'files': len(records), 'size': size, 'sha256': digest}


def bundles(store, work):
    result = {}
    for key, records in work.entries.items():
        if records == work.previous['entries'][key]:
            # packing it again could change its bytes w/ another zstd, so the pinned bundle stays the bundle
            meta = result[key] = work.previous['bundles'][key]
            kept = 'in the store' if held(store, meta['sha256'], meta['size']) else 'expected on the remote'
            print(f"{key}: unchanged, {kept}, blobs/{meta['sha256']}.tar.zst", flush=True)
        else:
            meta = result[key] = bundle(store, records)
            print(f"{key}: packed, {meta['size']:,} bytes, blobs/{meta['sha256']}.tar.zst", flush=True)
    return result


def write_version(folder, doc, changed):
    """Write a release's own files in the layout of a checkout, so the catalog can check them as one."""
    manifest = (json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
    if len(manifest) > MAX_MANIFEST_BYTES:
        raise ValueError('The manifest is too large to restore')
    lock = {'format': FORMAT, 'version': doc['version'], 'manifest': hashlib.sha256(manifest).hexdigest(),
            'groups': {key: len(doc['entries'][key]) for key in catalog.GROUPS}, 'compact': list(catalog.COMPACT)}
    (folder / 'tools/assets/paths').mkdir(parents=True)
    for key, group in doc['entries'].items():
        (folder / catalog.index_path(key)).write_bytes(('\n'.join(sorted(group)) + '\n').encode('utf-8'))
    (folder / LOCK).write_bytes((json.dumps(lock, indent=2) + '\n').encode('utf-8'))
    title = f"{doc['version']}, packed from commit {doc['source']}"
    (folder / 'changes.txt').write_bytes('\n'.join([title, doc['provenance'], '', *describe(changed), '']).encode('utf-8'))
    (folder / 'manifest.json').write_bytes(manifest)


def opened(store, version):
    """Read a packed release, checking it with what CI runs on a lock and its indexes."""
    if not re.fullmatch('v[1-9][0-9]*', version):
        raise ValueError('A release version looks like v3')
    folder = catalog.safe(store, 'versions/' + version)
    if not (folder / LOCK).is_file():
        raise ValueError(f'No packed {version} with its lock in this store')
    return folder, *checked(folder, version)


def checked(folder, version):
    lock, indexes = catalog.descriptor(folder)
    manifest = catalog.safe(folder, 'manifest.json')
    if lock['version'] != version or catalog.sha(manifest) != lock['manifest']:
        raise ValueError('The manifest is not the one its lock names')
    return lock, catalog.validate(catalog.read(manifest), lock, indexes)


def show_left_out(work, limit):
    joins = [f"{name} ({' or '.join(keys)})" for name, keys in work.found.items()]
    odd = [repr(name) for name in work.refused]
    for rows, title in ((joins, 'data files are left out. To add one, name it with --add:'),
                        (odd, 'files beside released ones have a name or kind no release takes:')):
        if rows:
            print(len(rows), title)
            print(*('  ' + row for row in rows[:limit]), sep='\n')
        if limit and len(rows) > limit:
            print(f'  ... and {len(rows) - limit} more, plan --verbose lists them')


def plan(args):
    work = draft(args.add, args.remove, partial=True)
    limit, changed, version = None if args.verbose else SHOWN, changes(work), work.previous['version']
    print(*(describe(changed, limit) or [f'Nothing changed since {version}']), sep='\n')
    show_left_out(work, limit)
    if work.missing:
        raise incomplete(work.missing)
    check_references(work.entries)
    warn_stale(work.entries)
    if changed:
        print('Every file passed its checks. The next release is', following(version))


def pack(args):
    check_provenance(args.provenance)
    store, version = store_path(args.store), following(catalog.read(ROOT / LOCK)['version'])
    if args.version != version:
        raise ValueError(f'This checkout can only be followed by {version}')
    head, final = clean_head(), catalog.safe(store, 'versions/' + version)
    if os.path.lexists(final):
        raise ValueError(f'{version} is already in this store. A packed release is never replaced')
    work = draft(args.add, args.remove)
    check_references(work.entries)
    changed = changes(work)
    if not changed:
        raise ValueError('Nothing changed since ' + work.previous['version'])
    doc = {'format': FORMAT, 'version': version, 'source': head, 'provenance': args.provenance,
           'entries': work.entries, 'bundles': bundles(store, work)}
    final.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=final.parent, prefix='.pack-') as pending:
        folder = Path(pending) / version
        write_version(folder, doc, changed)
        lock, _ = checked(folder, version)
        if clean_head() != head:
            raise ValueError('The checkout moved to another commit while packing')
        # the manifest shows up in one step, after every bundle it names
        os.rename(folder, final)
    print(*describe(changed, SHOWN), sep='\n')
    show_left_out(work, SHOWN)
    warn_stale(work.entries)
    print(f"Packed {version}, manifest {lock['manifest']}\nThe full change list is {final / 'changes.txt'}")


def pin(args):
    store = store_path(args.store)
    folder, lock, _ = opened(store, args.version)
    current = catalog.read(ROOT / LOCK)
    if lock != current and args.version != following(current['version']):
        raise ValueError(f"This {args.version} cannot follow the {current['version']} this checkout pins")
    # the lock goes last. until then a repeated run still sees the release before it
    names = [*map(catalog.index_path, catalog.GROUPS), LOCK]
    for name in git('diff', '--name-only', 'HEAD', '--', *names).splitlines():
        if not (ROOT / name).is_file() or (ROOT / name).read_bytes() != (folder / name).read_bytes():
            raise ValueError('Commit or undo your own change first: ' + name)
    # verify, builds & the next plan all look for the manifest in the cache
    library.fetch(f'versions/{args.version}/manifest.json', lock['manifest'], None, store, None)
    for name in names:
        catalog.safe(ROOT, name).write_bytes((folder / name).read_bytes())
    lock, indexes = catalog.descriptor(ROOT)
    # without a receipt the next update couldn't tell these files from edits
    issues, verified = library.inspect(indexes, library.manifest(lock, indexes))
    library._persist_receipt(lock, (), lock['manifest'] + '.installed.json', verified)
    changed = sorted(name for errors in issues.values() for name in errors)
    if changed:
        print(f'{len(changed)} files changed since {args.version} was packed: ' + ', '.join(changed[:3]))
    print(f'Pinned {args.version}. Commit {LOCK} and tools/assets/paths together')


def build_parser():
    parser = argparse.ArgumentParser(description='Turn edited private inputs into the next asset release.')
    actions = parser.add_subparsers(dest='action', required=True)
    named = argparse.ArgumentParser(add_help=False)
    named.add_argument('--add', nargs='+', action='extend', default=[], metavar='PATH',
                       help='new data files to include, as GROUP:PATH if more than one group fits')
    named.add_argument('--remove', nargs='+', action='extend', default=[], metavar='PATH',
                       help='indexed files that are gone from disk on purpose')
    stored = argparse.ArgumentParser(add_help=False)
    stored.add_argument('--store', required=True, metavar='DIR', help='folder outside the checkout for packed releases')
    stored.add_argument('--version', required=True, metavar='vN')
    planned = actions.add_parser('plan', parents=[named], help='list what changed since the pinned release')
    planned.add_argument('--verbose', action='store_true', help='print every path')
    packed = actions.add_parser('pack', parents=[named, stored], help='write the next release into a store')
    packed.add_argument('--provenance', required=True, metavar='TEXT', help='what changed and where it came from')
    actions.add_parser('pin', parents=[stored], help='copy a packed lock and its path indexes into the checkout')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    os.umask(0o077)
    try:
        {'plan': plan, 'pack': pack, 'pin': pin}[args.action](args)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f'Cannot {args.action} the release:', error, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
