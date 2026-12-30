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
    from . import catalog, check_source, evidence, library, stage
else:
    import catalog
    import check_source
    import evidence
    import library
    import stage

ROOT = library.ROOT
FORMAT = 4
PREDECESSOR_FORMATS = (3, 4)
EXPANDED_GROUPS = catalog.COMPACT_SK[len(catalog.BASE):]
CANDIDATE_PROTECTED = ('zones', 'assets', 'reference', 'engine', 'tools', 'scratch_edition', '.git')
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
COMPACT_SK_MEDIA = 'scratch_edition/sk/media/manifest.json'
COMPACT_SK_BLOBS = 'scratch_edition/sk/media/blobs/'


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


def pinned_with_receipt():
    lock, indexes = catalog.descriptor(ROOT)
    if lock['format'] not in PREDECESSOR_FORMATS or lock['manifest'] is None:
        raise ValueError(f'This checkout has to pin a format 3 or {FORMAT} release first')
    # * a file still at an earlier release would look like an edit & undo the pinned one
    receipt = library.settled(library.CACHE, lock['manifest'] + '.installed.json')
    behind = [name for names in indexes.values() for name in names if name not in receipt]
    if behind or not (library.CACHE / (lock['manifest'] + '.json')).is_file():
        raise ValueError(f"{len(behind)} files never matched {lock['version']} here. Restore --zone compact and "
                         f"--zone regeneration first, with your edits set aside: {behind[0] if behind else 'its manifest'}")
    return lock, library.manifest(lock, indexes), receipt


def pinned():
    return pinned_with_receipt()[1]


def target_format(previous, entries):
    if previous['format'] == FORMAT or any(entries.get(key) for key in EXPANDED_GROUPS):
        return FORMAT
    return previous['format']


def read_path_list(items, files):
    result = list(items)
    for path_arg in files:
        raw = Path(path_arg).read_text(encoding='utf-8')
        for line in raw.splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            result.append(line)
    if len(result) != len(set(result)):
        seen = set()
        for item in result:
            if item in seen:
                raise ValueError('Repeated path argument: ' + item)
            seen.add(item)
    return result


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
    all_roots = {name.split('/')[0] for name in known} | {'assets', 'reference', 'scratch_edition', 'web', 'zones'}
    roots = sorted(name for name in all_roots if (ROOT / name).is_dir())
    if not roots:
        return found, ()
    # a public source is one before its first commit too. as an asset it would be staged twice
    public = check_source.parse_allowlist((ROOT / check_source.ALLOWLIST_PATH).read_text(encoding='utf-8'))
    for name in git('ls-files', '-z', '--others', '--', *roots).split('\0'):
        if not name or name in known or name in public:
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
    for key, new in work.entries.items():
        old, rows = work.previous['entries'].get(key, {}), []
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


class _CandidateReader:
    """Read candidate file bytes from disk when matching, else from the verified cached base bundle."""

    def __init__(self, previous):
        self.previous = previous
        self._bundle_members = {}

    def _from_bundle(self, key, name, expected):
        bundle_meta = self.previous['bundles'].get(key)
        if not bundle_meta:
            raise ValueError(f'Pinned bytes for {name} are unavailable (no base bundle for {key})')
        digest, size = bundle_meta['sha256'], bundle_meta['size']
        if key not in self._bundle_members:
            archive = library.CACHE / (digest + '.tar.zst')
            if not library._verify_cached_entry(archive, size, digest):
                raise ValueError(f'Pinned bytes for {name} are unavailable: cached bundle {digest}.tar.zst is missing')
            members = {}
            with tarfile.open(archive, 'r|zst', stream=True) as stream:
                for item in stream:
                    if item.name in self.previous['entries'][key]:
                        extracted = stream.extractfile(item)
                        if extracted is None:
                            raise ValueError(f'Unexpected archive member: {item.name}')
                        members[item.name] = extracted.read()
            self._bundle_members[key] = members
        payload = self._bundle_members[key].get(name)
        if payload is None or [len(payload), hashlib.sha256(payload).hexdigest()] != expected:
            raise ValueError(f'Pinned bytes for {name} differ from cached base bundle')
        return payload

    def read_bytes(self, key, name, expected):
        path = catalog.safe(ROOT, name)
        if library._matches_verified(path, *expected):
            return path.read_bytes()
        return self._from_bundle(key, name, expected)


def read_entry_bytes(name, group, key=None, reader=None):
    if name not in group:
        raise ValueError('Missing from the release: ' + name)
    if reader is None:
        return catalog.safe(ROOT, name).read_bytes()
    return reader.read_bytes(key, name, group[name])


def load(name, group, key=None, reader=None):
    if name not in group:
        raise ValueError('Missing from the release: ' + name)
    if reader is None:
        return catalog.read(ROOT / name)
    raw = reader.read_bytes(key, name, group[name])
    return json.loads(raw.decode('utf-8'), object_pairs_hook=catalog.unique)


def check_donor(entries, reader=None):
    # the pin names the prepared manifest, which names every frame. both name the same original
    shared = entries['shared']
    pin = load(DONOR_PIN, shared, 'shared', reader)
    prepared = load(DONOR_MANIFEST, shared, 'shared', reader)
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


def check_audio(entries, reader=None):
    doc = load(AUDIO_PINS, entries['audio'], 'audio', reader)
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


def check_hud(entries, reader=None):
    # regular play draws this art, so a path outside the shared bundle would only fail at build time
    doc = load(HUD, entries['shared'], 'shared', reader)
    if not doc:
        raise ValueError('Empty HUD catalog')
    for name, row in doc.items():
        catalog.fields(row, ('path', 'sha256'))
        if entries['shared'].get(row['path'], [None, None])[1] != catalog.digest(row['sha256']):
            raise ValueError('Missing or changed HUD image: ' + name)


def check_levels(entries, reader=None):
    for key, group in entries.items():
        for name in group:
            if not key.startswith('zones/') or not name.endswith('/level.json'):
                continue
            inputs = load(name, group, key, reader)['buildInputs']
            if type(inputs) is not list:
                raise ValueError('Invalid decoded level: ' + name)
            for item in inputs:
                if str(PurePosixPath(name).parent / catalog.relative(item)) not in group:
                    raise ValueError(f'Missing decoded level input: {item}, named by {name}')


def _check_compact_group(entries, key, media_path, blobs_prefix, dep_groups, label, reader=None):
    own = entries[key]
    media = load(media_path, own, key, reader)['entries'].values()
    blobs = {row['path']: [row['size'], row['sha256']] for row in media if row['source'] == 'extracted'}
    if blobs != {name: row for name, row in own.items() if name.startswith(blobs_prefix)}:
        raise ValueError(f'The {label} media blobs differ from their manifest')
    allowed_tracked = {name for dep in dep_groups for name in entries.get(dep, ())}
    lost = sorted({row['path'] for row in media if row['source'] == 'tracked'} - allowed_tracked)
    if lost:
        raise ValueError(f'The {label} campaign needs a file outside its dependency groups: ' + lost[0])


def check_compact(entries, reader=None):
    # each compact campaign's media manifest names every own blob & must close its tracked refs inside its own deps
    if entries.get('scratch-edition'):
        _check_compact_group(entries, 'scratch-edition', COMPACT_MEDIA, COMPACT_BLOBS,
                             catalog.RUNTIME_S3, 'compact', reader)
    if entries.get('scratch-sk'):
        sk_deps = tuple(dep for dep in catalog.COMPACT_SK if dep != 'scratch-sk')
        _check_compact_group(entries, 'scratch-sk', COMPACT_SK_MEDIA, COMPACT_SK_BLOBS,
                             sk_deps, 'scratch-sk', reader)


def check_regeneration(entries, reader=None):
    # CI runs the same check once the new index is committed
    for name in entries.get('regeneration', ()):
        if not catalog.safe(ROOT, name.removeprefix('reference/regeneration/').removesuffix('.json')).is_file():
            raise ValueError('Regeneration file without a tool: ' + name)


def media_pins(value, *, previews=True):
    # what collectMediaPins in tools/build/build-inputs.mjs takes for a frame or sound
    if isinstance(value, dict):
        if value.get('path') and value.get('sha256') and (
                value.get('pivot') or 'sampleCount' in value or previews and set(value) == {'path', 'sha256', 'act'}):
            yield value['path'], value['sha256']
            return
        value = value.values()
    elif not isinstance(value, list):
        return
    for item in value:
        yield from media_pins(item, previews=previews)


def _check_catalog_group(names, allowed, owners, reader=None, *, previews=False):
    for name in sorted(names):
        if name not in allowed:
            raise ValueError('Missing from its required release group: ' + name)
        key = owners[name]
        payload = read_entry_bytes(name, {name: allowed[name]}, key, reader)
        document = json.loads(gzip.decompress(payload) if name.endswith('.gz') else payload)
        for path, digest in media_pins(document, previews=previews):
            if path not in allowed:
                raise ValueError(f'{name} names a file outside its required release groups: {path}')
            if allowed[path][1] != digest:
                raise ValueError(f'{name} has another hash for {path}. Update its entry')


def check_catalogs(entries, fmt=FORMAT, reader=None):
    # a build stops at a frame or sound that isn't the one its catalog names; each zone closes inside BASE + itself
    base = {name: row for key in catalog.BASE for name, row in entries[key].items()}
    base_owners = {name: key for key in catalog.BASE for name in entries[key]}
    engine_names = set(catalog.read(ROOT / 'engine/constants.json')['ENGINE_CATALOGS'])
    _check_catalog_group(engine_names, base, base_owners, reader)
    for zone in catalog.FORMAT_ZONES[fmt]:
        zkey = f'zones/{zone}'
        if not entries.get(zkey):
            continue
        listed = catalog.read(ROOT / f'zones/{zone}/manifest.json')['catalogs']
        zone_names = {os.path.normpath(f'zones/{zone}/{name}') for name in listed}
        allowed = base | entries[zkey]
        owners = base_owners | dict.fromkeys(entries[zkey], zkey)
        _check_catalog_group(zone_names, allowed, owners, reader, previews=fmt == 4 and zone in catalog.SK_MAPS)


def check_references(entries, fmt=FORMAT, reader=None, sources=None):
    def check_maps():
        if fmt == 4:
            if 'regeneration' not in entries:
                raise ValueError('Missing regeneration inputs')
            evidence.check(ROOT, entries, sources, reader=reader, development=isinstance(reader, _CandidateReader))

    checks = (
        ('check donor', lambda: check_donor(entries, reader)),
        ('check audio', lambda: check_audio(entries, reader)),
        ('check hud', lambda: check_hud(entries, reader)),
        ('check levels', lambda: check_levels(entries, reader)),
        ('check catalogs', lambda: check_catalogs(entries, fmt, reader)),
        ('check compact', lambda: check_compact(entries, reader)),
        ('check regeneration', lambda: check_regeneration(entries, reader)),
        ('check map evidence', check_maps),
    )
    for label, check in checks:
        try:
            check()
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError(f'Malformed record in {label}: {error!r}') from error


def _stale_for(entries, key, media_path, dep_groups, reader=None):
    if not entries.get(key):
        return []
    current = {name: row for dep in dep_groups for name, row in entries.get(dep, {}).items()}
    media = load(media_path, entries[key], key, reader)['entries'].values()
    return sorted({row['path'] for row in media if row['source'] == 'tracked'
                   and current.get(row['path']) != [row['size'], row['sha256']]})


def stale_compact(entries, reader=None):
    return _stale_for(entries, 'scratch-edition', COMPACT_MEDIA, catalog.RUNTIME_S3, reader)


def stale_compact_sk(entries, reader=None):
    sk_deps = tuple(dep for dep in catalog.COMPACT_SK if dep != 'scratch-sk')
    return _stale_for(entries, 'scratch-sk', COMPACT_SK_MEDIA, sk_deps, reader)


def warn_stale(entries, reader=None):
    for label, media_path, stale in (
            ('compact', COMPACT_MEDIA, stale_compact(entries, reader)),
            ('scratch-sk', COMPACT_SK_MEDIA, stale_compact_sk(entries, reader))):
        if stale:
            names = ', '.join(stale[:3]) + (', ...' if len(stale) > 3 else '')
            print(f'Warning: the {label} build refuses changed art until {media_path} has its new size & hash: {names}')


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


def bundles(store, work, groups):
    result = {}
    for key in groups:
        records = work.entries[key]
        if key in work.previous['entries'] and records == work.previous['entries'][key]:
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
    fmt = doc['format']
    groups, compact = catalog.FORMATS[fmt]
    lock = {'format': fmt, 'version': doc['version'], 'manifest': hashlib.sha256(manifest).hexdigest(),
            'groups': {key: len(doc['entries'][key]) for key in groups}, 'compact': list(compact)}
    if fmt == 4:
        lock['compactSk'] = list(catalog.COMPACT_SK)
    (folder / 'tools/assets/paths').mkdir(parents=True)
    for key in groups:
        group = doc['entries'][key]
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
    add = read_path_list(args.add, args.add_from)
    remove = read_path_list(args.remove, args.remove_from)
    work = draft(add, remove, partial=True)
    limit, changed, version = None if args.verbose else SHOWN, changes(work), work.previous['version']
    print(*(describe(changed, limit) or [f'Nothing changed since {version}']), sep='\n')
    show_left_out(work, limit)
    if work.missing:
        raise incomplete(work.missing)
    fmt = target_format(work.previous, work.entries)
    groups = catalog.FORMATS[fmt][0]
    empty = [key for key in groups if not work.entries.get(key)]
    if empty:
        raise ValueError('Format ' + str(fmt) + ' release requires non-empty groups: ' + ', '.join(empty))
    entries = {key: work.entries[key] for key in groups}
    check_references(entries, fmt=fmt)
    warn_stale(entries)
    if changed:
        print(f'Every file passed its checks. The next release is {following(version)} (format {fmt})')


def pack(args):
    check_provenance(args.provenance)
    store, version = store_path(args.store), following(catalog.read(ROOT / LOCK)['version'])
    if args.version != version:
        raise ValueError(f'This checkout can only be followed by {version}')
    head, final = clean_head(), catalog.safe(store, 'versions/' + version)
    if os.path.lexists(final):
        raise ValueError(f'{version} is already in this store. A packed release is never replaced')
    add = read_path_list(args.add, args.add_from)
    remove = read_path_list(args.remove, args.remove_from)
    work = draft(add, remove)
    fmt = target_format(work.previous, work.entries)
    groups = catalog.FORMATS[fmt][0]
    empty = [key for key in groups if not work.entries.get(key)]
    if empty:
        raise ValueError('Format ' + str(fmt) + ' release requires non-empty groups: ' + ', '.join(empty))
    entries = {key: work.entries[key] for key in groups}
    check_references(entries, fmt=fmt)
    changed = changes(work)
    if not changed:
        raise ValueError('Nothing changed since ' + work.previous['version'])
    doc = {'format': fmt, 'version': version, 'source': head, 'provenance': args.provenance,
           'entries': entries, 'bundles': bundles(store, work, groups)}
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
    warn_stale(entries)
    print(f"Packed {version} (format {fmt}), manifest {lock['manifest']}\nThe full change list is {final / 'changes.txt'}")


def _candidate_out_dir(name):
    raw = Path(os.path.abspath(Path(name).expanduser()))
    if os.path.lexists(raw):
        if raw.is_symlink() or not raw.is_dir():
            raise ValueError(f'Candidate output exists and is not a real directory: {raw}')
        resolved = raw.resolve()
        if resolved != raw:
            raise ValueError(f'Refusing a linked candidate output directory: {raw}')
        with os.scandir(resolved) as entries:
            if next(entries, None) is not None:
                raise ValueError(f'Candidate output directory must be empty: {resolved}')
        existed = True
    else:
        missing = []
        current = raw
        while not os.path.lexists(current):
            if current.parent == current:
                raise ValueError(f'Invalid candidate output path: {raw}')
            missing.append(current.name)
            current = current.parent
        if current.is_symlink() or not current.is_dir():
            raise ValueError(f'Candidate ancestor is not a real directory: {current}')
        resolved = current.resolve()
        for part in reversed(missing):
            resolved = resolved / part
        existed = False
    if resolved == ROOT or ROOT.is_relative_to(resolved):
        raise ValueError(f'Candidate output conflicts with checkout root: {resolved}')
    for sub in CANDIDATE_PROTECTED:
        if resolved.is_relative_to(ROOT / sub):
            raise ValueError(f'Candidate output must stay outside {sub}/: {resolved}')
    if resolved.is_relative_to(library.CACHE):
        raise ValueError(f'Candidate output must stay outside asset cache: {resolved}')
    return resolved, existed


def _select_candidate(previous_entries, found, add, update, remove):
    groups = {name: key for key, group in previous_entries.items() for name in group}
    update_set, remove_set = set(update), set(remove)
    if update_set & remove_set:
        raise ValueError('Cannot both --update and --remove: ' + sorted(update_set & remove_set)[0])
    for name in remove:
        if name not in groups:
            raise ValueError('Cannot remove a file that is in no index: ' + name)
        del groups[name]
    for name in update:
        if name not in groups:
            raise ValueError('Cannot update a file that is in no index (use --add for new files): ' + name)
    added = []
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
        added.append(name)
    return groups, sorted(added)


def _disk_matches_pinned(name, expected, receipt):
    path = ROOT / name
    info = library._lstat_or_none(path)
    if info is None or info.st_size != expected[0]:
        return False
    stamp = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    if receipt.get(name) == stamp:
        return True
    return library._matches_verified(path, *expected)


def prepare_candidate(out_dir, add=(), update=(), remove=()):
    """Build a validated, non-publishable local candidate overlay on top of the pinned release."""
    out, existed = _candidate_out_dir(out_dir)
    lock, previous, receipt = pinned_with_receipt()
    found, _ = candidates(previous['entries'])
    groups, added = _select_candidate(previous['entries'], found, add, update, remove)
    update_set = set(update)
    added_set = set(added)
    entries = {key: {} for key in catalog.GROUPS}
    updated, excluded = [], []
    for name in sorted(groups):
        key = groups[name]
        if name in added_set or name in update_set:
            if '/' in name:
                catalog.safe(ROOT, name.rpartition('/')[0])
            catalog.safe(ROOT, name)
            rec = record(name)
            entries[key][name] = rec
            if name in update_set and previous['entries'][key][name] != rec:
                updated.append(name)
        else:
            pinned_rec = previous['entries'][key][name]
            entries[key][name] = pinned_rec
            if not _disk_matches_pinned(name, pinned_rec, receipt):
                excluded.append(name)
    active = {key: rows for key, rows in entries.items() if rows}
    if 'scratch-sk' in active and not set(catalog.COMPACT_SK) <= set(active):
        raise ValueError('Candidate scratch-sk group requires all eight lock-on zones and shared inputs')
    fmt = target_format(previous, active)
    reader = _CandidateReader(previous)
    sources = stage.candidate_sources(ROOT) if fmt == 4 else None
    check_references(active, fmt=fmt, reader=reader, sources=sources)
    doc = {
        'candidate': True,
        'trial': True,
        'format': fmt,
        'baseFormat': lock['format'],
        'baseVersion': lock['version'],
        'baseManifest': lock['manifest'],
        'version': f"{lock['version']}+candidate",
        'entries': active,
    }
    if fmt == 4:
        doc['sourceDigests'] = sources
    manifest_bytes = (json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
    if len(manifest_bytes) > MAX_MANIFEST_BYTES:
        raise ValueError('The candidate manifest is too large')
    meta = {
        'candidate': True,
        'trial': True,
        'format': fmt,
        'baseFormat': lock['format'],
        'baseVersion': lock['version'],
        'baseManifest': lock['manifest'],
        'version': doc['version'],
        'manifest': hashlib.sha256(manifest_bytes).hexdigest(),
        'groups': {key: len(active[key]) for key in active},
        'compact': list(catalog.COMPACT) if 'scratch-edition' in active else [],
        'compactSk': list(catalog.COMPACT_SK) if 'scratch-sk' in active else [],
        'added': added,
        'updated': sorted(updated),
        'removed': sorted(remove),
        'excludedLocalEdits': sorted(excluded),
    }
    work = Draft(previous, active, (), {}, ())
    changed = changes(work)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='.candidate-') as pending:
        folder = Path(pending) / 'candidate'
        (folder / 'tools/assets/paths').mkdir(parents=True)
        for key, group in active.items():
            (folder / catalog.index_path(key)).write_bytes(('\n'.join(sorted(group)) + '\n').encode('utf-8'))
        (folder / 'manifest.json').write_bytes(manifest_bytes)
        (folder / 'candidate.json').write_bytes((json.dumps(meta, indent=2) + '\n').encode('utf-8'))
        lines = [
            f"{meta['version']} (local non-publishable candidate on {lock['version']} {lock['manifest']})",
            '',
            *(describe(changed) or ['No asset changes']),
            '',
            f"Excluded unrelated local edits kept at {lock['version']} pinned bytes: {len(excluded)}",
            *('  ' + name for name in sorted(excluded)),
            '',
        ]
        (folder / 'changes.txt').write_bytes('\n'.join(lines).encode('utf-8'))
        catalog.validate_candidate(folder, lock)
        if existed:
            os.rmdir(out)
        os.rename(folder, out)
    return meta, changed, active, reader


def candidate(args):
    add = read_path_list(args.add, args.add_from)
    update = read_path_list(args.update, args.update_from)
    remove = read_path_list(args.remove, args.remove_from)
    meta, changed, active, reader = prepare_candidate(args.out, add=add, update=update, remove=remove)
    if args.json:
        print(json.dumps(meta))
        return
    limit = None if args.verbose else SHOWN
    print(f"Prepared local candidate {meta['version']} (format {meta['format']}, non-publishable) at {Path(args.out).resolve()}")
    print(*(describe(changed, limit) or ['No asset changes from ' + meta['baseVersion']]), sep='\n')
    excluded = meta['excludedLocalEdits']
    if excluded:
        print(f"Excluded {len(excluded)} unrelated local edits (kept at {meta['baseVersion']} pinned bytes):")
        print(*('  ' + name for name in excluded[:limit]), sep='\n')
        if limit and len(excluded) > limit:
            print(f'  ... and {len(excluded) - limit} more, --verbose lists them')
    warn_stale(active, reader)


def pin(args):
    store = store_path(args.store)
    folder, lock, _ = opened(store, args.version)
    current = catalog.read(ROOT / LOCK)
    if lock['format'] < current['format']:
        raise ValueError(f"Cannot downgrade from format {current['format']} to format {lock['format']}")
    if lock != current and args.version != following(current['version']):
        raise ValueError(f"This {args.version} cannot follow the {current['version']} this checkout pins")
    # the lock goes last. until then a repeated run still sees the release before it
    groups = catalog.FORMATS[lock['format']][0]
    names = [*map(catalog.index_path, groups), LOCK]
    tracked = set(git('ls-files', '--', *names).splitlines())
    dirty = set(git('diff', '--name-only', 'HEAD', '--', *names).splitlines())
    for name in names:
        if name in dirty or (name not in tracked and os.path.lexists(ROOT / name)):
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
    named.add_argument('--add-from', action='append', default=[], metavar='FILE',
                       help='newline-separated file of new data paths to include')
    named.add_argument('--remove', nargs='+', action='extend', default=[], metavar='PATH',
                       help='indexed files that are gone from disk on purpose')
    named.add_argument('--remove-from', action='append', default=[], metavar='FILE',
                       help='newline-separated file of indexed paths to remove')
    stored = argparse.ArgumentParser(add_help=False)
    stored.add_argument('--store', required=True, metavar='DIR', help='folder outside the checkout for packed releases')
    stored.add_argument('--version', required=True, metavar='vN')
    planned = actions.add_parser('plan', parents=[named], help='list what changed since the pinned release')
    planned.add_argument('--verbose', action='store_true', help='print every path')
    packed = actions.add_parser('pack', parents=[named, stored], help='write the next release into a store')
    packed.add_argument('--provenance', required=True, metavar='TEXT', help='what changed and where it came from')
    cand = actions.add_parser('candidate', parents=[named],
                              help='prepare a validated non-publishable local candidate on top of the pinned release')
    cand.add_argument('--out', required=True, metavar='DIR', help='empty or absent output directory for candidate metadata')
    cand.add_argument('--update', nargs='+', action='extend', default=[], metavar='PATH',
                      help='indexed files whose local edits should be included in the candidate')
    cand.add_argument('--update-from', action='append', default=[], metavar='FILE',
                      help='newline-separated file of indexed paths to update in the candidate')
    cand.add_argument('--verbose', action='store_true', help='print every changed and excluded path')
    cand.add_argument('--json', action='store_true', help='emit candidate descriptor JSON on stdout')
    actions.add_parser('pin', parents=[stored], help='copy a packed lock and its path indexes into the checkout')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    os.umask(0o077)
    try:
        {'plan': plan, 'pack': pack, 'candidate': candidate, 'pin': pin}[args.action](args)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f'Cannot {args.action} the release:', error, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
