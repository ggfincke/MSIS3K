# tools/assets/test_library.py
# exercise private bundle validation and restore with synthetic archives

from argparse import Namespace
import contextlib
from dataclasses import replace
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.assets import catalog, extensions, library


def record(data):
    return [len(data), hashlib.sha256(data).hexdigest()]


def archive_bytes(members):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:zst') as archive:
        for name, data in members:
            item = tarfile.TarInfo(name)
            if data is None:
                item.type = tarfile.SYMTYPE
                item.linkname = '../outside'
                archive.addfile(item)
            else:
                item.size = len(data)
                archive.addfile(item, io.BytesIO(data))
    return buffer.getvalue()


class LibraryTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / 'checkout'
        self.source = base / 'mirror'
        self.root.mkdir()
        self.source.mkdir()
        self.enterContext(patch.multiple(library, ROOT=self.root, CACHE=self.root / 'cache'))
        self.doc = {'format': 3, 'version': 'v1', 'source': 'a' * 40, 'provenance': 'synthetic',
                    'entries': {}, 'bundles': {}}

    def bundle(self, key, files, members=None):
        data = archive_bytes(files.items() if members is None else members)
        size, digest = record(data)
        path = self.source / 'blobs' / (digest + '.tar.zst')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.doc['entries'][key] = {name: record(body) for name, body in files.items()}
        self.doc['bundles'][key] = dict(size=size, sha256=digest, files=len(files))
        return path

    def restore(self, zone=None):
        keys = catalog.selection(zone) if zone else list(self.doc['entries'])
        library.restore(self.doc, keys, self.source)

    def test_rejects_invalid_members_before_install(self):
        self.bundle('shared', {'first': b'ok'})
        valid = ('sound', b'abc')
        for reason, members in [
            ('symlink', [('sound', None)]),
            ('duplicate', [valid, valid]),
            ('missing', []),
            ('wrong digest', [('sound', b'xyz')]),
        ]:
            with self.subTest(reason=reason):
                self.bundle('audio', dict([valid]), members)
                with self.assertRaises(ValueError):
                    self.restore()
                self.assertFalse((self.root / 'first').exists())
                self.assertFalse((self.root / 'sound').is_symlink())
                self.assertFalse((self.root / 'sound').exists())

    def test_traversal_even_when_listed_in_lock(self):
        self.bundle('shared', {'../outside': b'no'})
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse((self.root / 'cache/outside').exists())
        self.assertFalse((self.root.parent / 'outside').exists())

    def test_destination_symlink_cannot_redirect_writes(self):
        (self.root / 'media').symlink_to(self.source, target_is_directory=True)
        self.bundle('audio', {'media/song': b'abc'})
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse((self.source / 'song').exists())

    def test_corrupt_archive(self):
        path = self.bundle('shared', {'first': b'ok'})
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, '[Cc]orrupt object'):
            self.restore()
        self.assertFalse((self.root / 'first').exists())

    def test_incompatible_version_with_matching_manifest_hash(self):
        self.doc['version'] = 'v2'
        with self.assertRaisesRegex(ValueError, 'Incompatible'):
            catalog.validate(self.doc, {'format': 3, 'version': 'v1'}, {})

    def test_conflict_preserves_local_file_and_prevents_partial_install(self):
        self.bundle('shared', {'first': b'ok', 'second': b'new'})
        local = self.root / 'second'
        local.write_bytes(b'old')
        with self.assertRaises(ValueError):
            self.restore()
        self.assertEqual(local.read_bytes(), b'old')
        self.assertFalse((self.root / 'first').exists())

    def test_single_zone_ignores_unavailable_zone_and_unrelated_media(self):
        keys = ['shared', 'characters', 'audio', 'zones/hydrocity']
        for key in keys:
            self.bundle(key, {key + '.bin': key.encode()})
        self.bundle('zones/icecap', {'zones/icecap.bin': b'b'}).unlink()
        extra = self.root / 'local.wav'
        extra.write_bytes(b'personal')
        self.restore('hydrocity')
        for key in keys:
            self.assertEqual((self.root / (key + '.bin')).read_bytes(), key.encode())
        self.assertEqual(extra.read_bytes(), b'personal')
        self.assertFalse((self.root / 'zones/icecap.bin').exists())
        self.assertEqual(library.inspect({k: self.doc["entries"][k] for k in keys}, self.doc)[0], {key: {} for key in keys})

    def test_no_executable_destinations_or_digest_paths(self):
        for name in ('assets/a.py', 'assets/a.js', 'assets/a.sb3', 'assets/.git/a.png', 'assets/AUX.json',
                     'assets/' + 'a' * 64 + '.png', 'assets/../file.json', 'zones/icecap/manifest.json'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                catalog.data_path('shared', name)

    def test_command_records_and_regeneration_data_need_exact_names(self):
        commands = 'scratch_edition/records/commands/'
        self.assertEqual(len(catalog.COMMANDS), 15)
        for name in ('act-hydrocity-1.txt', 'dictionary.txt', 'lookups.json', 'program.txt'):
            catalog.data_path('scratch-edition', commands + name)
        catalog.data_path('regeneration', 'reference/regeneration/zones/icecap/intake/intake.py.json')
        for key, name in [
            ('scratch-edition', commands + 'act-hydrocity-3.txt'),
            ('scratch-edition', commands + 'extra.json'),
            ('scratch-edition', 'scratch_edition/records/program.txt'),
            ('scratch-edition', 'scratch_edition/media/notes.txt'),
            ('shared', commands + 'program.txt'),
            ('regeneration', commands + 'program.txt'),
            ('regeneration', 'reference/regeneration/tools/media/sheet.png'),
            ('regeneration', 'reference/regeneration/skdisasm/level.json'),
            ('regeneration', 'reference/skdisasm/tools/media/level.py.json'),
            ('shared', 'reference/regeneration/tools/media/prepare.py.json'),
        ]:
            with self.subTest(key=key, name=name), self.assertRaises(ValueError):
                catalog.data_path(key, name)

    def test_cached_offline_recovery_and_invalidation(self):
        self.bundle('shared', {'assets/one.bin': b'abc'})
        self.restore()
        indexes = {'shared': ['assets/one.bin']}
        problems, receipt = library.inspect(indexes, self.doc)
        self.assertFalse(problems['shared'])
        path = self.root / 'assets/one.bin'
        path.unlink()
        library.restore(self.doc, ['shared'])
        self.assertEqual(path.read_bytes(), b'abc')
        path.write_bytes(b'def')
        self.assertEqual(library.inspect(indexes, self.doc, receipt)[0]['shared']['assets/one.bin'], 'corrupt')

    def test_selective_remote_fetch_and_manifest_pin(self):
        indexes = {}
        for key in catalog.GROUPS:
            name = ('assets/' + key if '/' not in key else key + '/fixture') + '.bin'
            self.bundle(key, {name: key.encode()})
            indexes[key] = [name]
        path = self.source / 'versions/v1/manifest.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(self.doc))
        lock = dict(format=3, version='v1', manifest=catalog.sha(path), groups=dict.fromkeys(indexes, 1))

        def remote(command, **kwargs):
            self.assertIn('--max-transfer', command)
            self.assertRegex(command[command.index('--max-transfer') + 1], r'^[0-9]+B$')
            self.assertNotIn('--max-size', command)
            relative = command[-2].removeprefix('mirror:assets/')
            Path(command[-1]).write_bytes((self.source / relative).read_bytes())

        keys = catalog.selection('hydrocity')
        with patch.object(library.subprocess, 'run', side_effect=remote) as fetch:
            doc = library.manifest(lock, indexes, remote='mirror:assets')
            library.restore(doc, keys, remote='mirror:assets')
            self.assertEqual(fetch.call_count, 5)
        self.assertFalse((self.root / 'zones/icecap').exists())
        self.assertEqual(library.manifest(lock, indexes), doc)
        with self.assertRaisesRegex(ValueError, 'Corrupt'):
            library.manifest(dict(lock, manifest='0' * 64), indexes, self.source)

    def test_release_preflight_rehashes_even_when_receipt_matches(self):
        name = 'assets/sample.bin'
        self.bundle('shared', {name: b'abc'})
        self.restore()
        # simulate a stale trusted stamp with matching length but incorrect content
        path = self.root / name
        path.write_bytes(b'xyz')
        pin = 'c' * 64
        cache = self.root / 'cache'
        (cache / (pin + '.json')).touch()
        (cache / (pin + '.installed.json')).write_text(json.dumps({name: library.fingerprint(path)}))
        for file in ('withheld', 'quarantined', 'dependencies'):
            target = self.root / 'tools/assets' / (file + '.txt')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
        args = Namespace(zone=None, action='preflight', full=False)
        descriptor = ({'manifest': pin}, {'shared': [name]})
        with patch.object(catalog, 'descriptor', return_value=descriptor), \
                patch.object(catalog, 'withheld', return_value=[], create=True), \
                patch.object(library, 'check_extensions', return_value=([], {})), \
                patch.object(library, 'manifest', return_value=self.doc), patch.object(library, 'report'):
            self.assertEqual(library.run(args), 0)
            args.full = True
            self.assertEqual(library.run(args), 2)

    def test_rejects_active_data(self):
        for raw in ('<script/>', '<use href="https://example.invalid/x"/>', '<path onload="x"/>'):
            with self.assertRaises(ValueError):
                catalog.check_svg(f'<svg xmlns="http://www.w3.org/2000/svg">{raw}</svg>'.encode())
        self.bundle('shared', {'assets/program.json': b'{"opcode": "move"}'})
        with self.assertRaises(ValueError):
            self.restore()
        self.assertFalse((self.root / 'assets/program.json').exists())
        record = self.root / 'program.txt'
        record.write_bytes(b'@12\n3 -4.5\n6 "left arrow"\n7 ""\n')
        catalog.check_content(record)
        for raw in (b'', b'#!/bin/sh\n', b'import os\n', b'3 -4.5\n\n', b'3 "a\x00"\n'):
            record.write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, 'command record'):
                catalog.check_content(record)

    def test_descriptor_rejects_private_fields_and_case_collisions(self):
        lock = dict(format=3, version='preview', manifest=None, groups=dict.fromkeys(catalog.GROUPS, 1),
                    compact=list(catalog.COMPACT))
        path = self.root / 'assets.lock.json'
        path.write_text(json.dumps(dict(lock, provenance='synthetic')))
        with self.assertRaisesRegex(ValueError, 'metadata fields'):
            catalog.descriptor(self.root)
        lock['groups']['shared'] = 2
        path.write_text(json.dumps(lock))
        index = self.root / catalog.index_path('shared')
        index.parent.mkdir(parents=True)
        index.write_text('assets/A.png\nassets/a.png\n')
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            catalog.descriptor(self.root, ['shared'])

    def _setup_synthetic_extensions(self, populate=True):
        gamepad = b'// License: MIT AND MPL-2.0\n// synthetic gamepad\n'
        storage = b'// License: MIT AND MPL-2.0\n// synthetic storage\n'
        upstream = b'// License: MIT\n' + extensions.CLIPPING_PATCH_OLD + b'// end\n'
        corrected = b'// License: MIT\n' + extensions.CLIPPING_PATCH_NEW + b'// end\n'
        payloads = {
            'gamepad.js': gamepad,
            'local-storage.js': storage,
            'clippingblending.js': corrected,
            'clippingblending.upstream.js': upstream,
        }
        pins = tuple(
            replace(pin, size=len(payloads[pin.filename]), sha256=extensions.sha256_bytes(payloads[pin.filename]))
            for pin in extensions.PINS
        )
        pin_by_name = {pin.filename: pin for pin in pins}
        runtime_pins = tuple(pin for pin in pins if pin.role == 'runtime')
        self.enterContext(patch.multiple(extensions, PINS=pins, PIN_BY_NAME=pin_by_name, RUNTIME_PINS=runtime_pins))

        dest = self.root / extensions.TARGET_REL
        if populate:
            dest.mkdir(parents=True, exist_ok=True)
            for name, body in payloads.items():
                (dest / name).write_bytes(body)
            (dest / 'clippingblending.patch').write_text(extensions.CLIPPING_PATCH_TEXT, encoding='utf-8')
            (dest / 'downloads.json').write_bytes(extensions.downloads_bytes())
            (dest / 'README.md').write_text(extensions.LICENSE_NOTES_TEXT, encoding='utf-8')

        mjs_entries = ',\n'.join(
            f"  {{id: '{pin.extension_id}', url: '{pin.url}', file: '{extensions.TARGET_REL}/{pin.filename}', "
            f"sha256: '{pin.sha256}', route: '{pin.route}'}}"
            for pin in runtime_pins
        )
        mjs = self.root / extensions.MJS_REL
        mjs.parent.mkdir(parents=True, exist_ok=True)
        mjs.write_text(f'export const EXTENSIONS = [\n{mjs_entries}\n]\n', encoding='utf-8')
        return dest, mjs, payloads

    def _setup_release(self, version=2):
        self.doc['format'] = version
        groups, compact = catalog.FORMATS[version]
        indexes = {}
        for key in groups:
            if key == 'audio':
                name, body = 'assets/audio.json', b'{"group":"audio"}'
            elif key == 'scratch-edition':
                name, body = 'scratch_edition/records/commands/program.txt', b'1 2\n'
            elif key == 'regeneration':
                name, body = 'reference/regeneration/tools/media/prepare.py.json', b'["dict",[]]'
            elif '/' in key:
                name, body = key + '/fixture.bin', key.encode()
            else:
                name, body = 'assets/' + key + '.bin', key.encode()
            self.bundle(key, {name: body})
            indexes[key] = [name]
            index = self.root / catalog.index_path(key)
            index.parent.mkdir(parents=True, exist_ok=True)
            index.write_text(name + '\n', encoding='utf-8')
        manifest_path = self.source / 'versions/v1/manifest.json'
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(self.doc), encoding='utf-8')
        pin = catalog.sha(manifest_path)
        lock = {
            'format': version,
            'version': 'v1',
            'manifest': pin,
            'groups': dict.fromkeys(groups, 1),
            'compact': list(compact),
        }
        (self.root / 'assets.lock.json').write_text(json.dumps(lock), encoding='utf-8')
        tools = self.root / 'tools/assets'
        tools.mkdir(parents=True, exist_ok=True)
        for name in ('withheld.txt', 'source-allowlist.txt', 'quarantined.txt'):
            (tools / name).write_text('', encoding='utf-8')
        return lock, indexes

    def _run_cli_json(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = library.main(argv)
        raw = buf.getvalue()
        return code, json.loads(raw), raw

    def _run_json(self, action, zone=None, full=False):
        buf = io.StringIO()
        args = Namespace(zone=zone, action=action, full=full, source=None, remote=None, json=True, verbose=False)
        with contextlib.redirect_stdout(buf):
            code = library.run(args)
        return code, json.loads(buf.getvalue())

    def test_cross_filesystem_staging_and_no_overwrite(self):
        external_cache = self.root.parent / 'external-cache'
        self.bundle('shared', {'assets/a.bin': b'aaa', 'assets/b.bin': b'bbb'})
        real_link = os.link
        install_sources = []

        def spy_link(src, dst):
            if Path(dst).is_relative_to(self.root):
                install_sources.append(Path(src))
            return real_link(src, dst)

        with patch.object(library, 'CACHE', external_cache), patch.object(os, 'link', side_effect=spy_link):
            self.restore()
        self.assertEqual(len(install_sources), 2)
        self.assertTrue(all(src.is_relative_to(self.root) for src in install_sources))
        self.assertEqual((self.root / 'assets/a.bin').read_bytes(), b'aaa')

        # simulate EXDEV from stage dir to target dir while keeping target.parent links same-fs
        self.bundle('audio', {'assets/c.bin': b'ccc'})

        def exdev_from_stage(src, dst):
            if any(part.startswith('.assets-stage-') for part in Path(src).parts):
                raise OSError(errno.EXDEV, 'Invalid cross-device link')
            return real_link(src, dst)

        with patch.object(os, 'link', side_effect=exdev_from_stage):
            library.restore(self.doc, ['audio'], self.source)
        self.assertEqual((self.root / 'assets/c.bin').read_bytes(), b'ccc')
        self.assertFalse(any(p.name.startswith('.assets-tmp-') for p in (self.root / 'assets').iterdir()))

        # concurrent conflict during EXDEV fallback must not overwrite existing file
        self.bundle('characters', {'assets/race.bin': b'new'})
        race_target = self.root / 'assets/race.bin'

        def exdev_then_race(src, dst):
            if any(part.startswith('.assets-stage-') for part in Path(src).parts):
                raise OSError(errno.EXDEV, 'Invalid cross-device link')
            if Path(dst) == race_target:
                race_target.write_bytes(b'local')
            return real_link(src, dst)

        with patch.object(os, 'link', side_effect=exdev_then_race), \
                self.assertRaisesRegex(ValueError, 'Existing file differs'):
            library.restore(self.doc, ['characters'], self.source)
        self.assertEqual(race_target.read_bytes(), b'local')

    def test_space_and_inode_checks(self):
        self.bundle('shared', {'assets/one.bin': b'hello'})

        def vfs(avail_blocks, files=1000, favail=500, frsize=4096):
            return SimpleNamespace(f_frsize=frsize, f_bsize=frsize, f_bavail=avail_blocks, f_files=files, f_favail=favail)

        with patch.object(os, 'statvfs', return_value=vfs(1)), \
                self.assertRaisesRegex(ValueError, 'Insufficient disk space'):
            self.restore()
        self.assertFalse((self.root / 'assets/one.bin').exists())

        with patch.object(os, 'statvfs', return_value=vfs(10**6, files=100, favail=1)), \
                self.assertRaisesRegex(ValueError, 'Insufficient free inodes'):
            self.restore()
        self.assertFalse((self.root / 'assets/one.bin').exists())

        # separate filesystem where cache lacks space for an uncached bundle
        external_cache = self.root.parent / 'cache-other-fs'
        real_stat = os.stat

        def split_dev(path, *args, **kwargs):
            res = real_stat(path, *args, **kwargs)
            if Path(path) == external_cache:
                return SimpleNamespace(
                    st_mode=res.st_mode, st_ino=res.st_ino, st_dev=res.st_dev + 1, st_nlink=res.st_nlink,
                    st_uid=res.st_uid, st_gid=res.st_gid, st_size=res.st_size,
                    st_atime_ns=res.st_atime_ns, st_mtime_ns=res.st_mtime_ns, st_ctime_ns=res.st_ctime_ns,
                )
            return res

        def split_vfs(path):
            return vfs(0) if Path(path) == external_cache else vfs(10**6)

        with patch.object(library, 'CACHE', external_cache), \
                patch.object(os, 'stat', side_effect=split_dev), \
                patch.object(os, 'statvfs', side_effect=split_vfs), \
                self.assertRaisesRegex(ValueError, 'Insufficient disk space'):
            self.restore()

        # filesystems with dynamic inodes (f_files=0, f_favail=0) must not false-fail
        with patch.object(os, 'statvfs', return_value=vfs(10**6, files=0, favail=0)):
            self.restore()
        self.assertEqual((self.root / 'assets/one.bin').read_bytes(), b'hello')

    def test_interrupted_retry_and_destination_links(self):
        self.bundle('shared', {'assets/a.bin': b'aaa', 'assets/b.bin': b'bbb'})
        real_link = os.link

        def interrupt_second(src, dst):
            if Path(dst) == self.root / 'assets/b.bin':
                raise InterruptedError()
            return real_link(src, dst)

        with patch.object(os, 'link', side_effect=interrupt_second), self.assertRaises(InterruptedError):
            self.restore()
        self.assertTrue((self.root / 'assets/a.bin').is_file())
        self.assertFalse((self.root / 'assets/b.bin').exists())
        self.assertFalse(any(p.name.startswith('.assets-stage-') for p in self.root.iterdir()))

        stamp_a = library.fingerprint(self.root / 'assets/a.bin')
        library.restore(self.doc, ['shared'])
        self.assertEqual(stamp_a, library.fingerprint(self.root / 'assets/a.bin'))
        self.assertEqual((self.root / 'assets/b.bin').read_bytes(), b'bbb')

        # dangling destination symlink and file-as-directory conflict refuse without partial writes
        dangling_target = self.root.parent / 'never-created'
        (self.root / 'assets/dangling.bin').symlink_to(dangling_target)
        self.bundle('audio', {'assets/fresh.bin': b'ok', 'assets/dangling.bin': b'no'})
        with self.assertRaises(ValueError):
            library.restore(self.doc, ['audio'], self.source)
        self.assertFalse((self.root / 'assets/fresh.bin').exists())
        self.assertFalse(dangling_target.exists())

        (self.root / 'blocker').write_bytes(b'file')
        self.bundle('characters', {'blocker/child.bin': b'no'})
        with self.assertRaises(ValueError):
            library.restore(self.doc, ['characters'], self.source)
        self.assertEqual((self.root / 'blocker').read_bytes(), b'file')

    def test_cache_and_receipt_corruption(self):
        self.bundle('shared', {'assets/a.bin': b'aaa', 'assets/b.bin': b'bbb'})
        self.restore()

        # corrupt cached bundle and symlinked cached bundle both fail loudly
        cached_blob = self.root / 'cache' / (self.doc['bundles']['shared']['sha256'] + '.tar.zst')
        raw_blob = cached_blob.read_bytes()
        cached_blob.write_bytes(raw_blob[:-1] + bytes([raw_blob[-1] ^ 1]))
        (self.root / 'assets/b.bin').unlink()
        with self.assertRaisesRegex(ValueError, 'Corrupt cache entry'):
            library.restore(self.doc, ['shared'])
        cached_blob.unlink()
        cached_blob.symlink_to(self.source / 'nonexistent')
        with self.assertRaisesRegex(ValueError, 'Corrupt cache entry'):
            library.restore(self.doc, ['shared'])

        # corrupt receipt JSON falls back to full rehash; symlinked receipt is rejected
        (self.root / 'assets/b.bin').write_bytes(b'bbb')
        pin = 'd' * 64
        cache = self.root / 'cache'
        (cache / (pin + '.json')).touch()
        receipt = cache / (pin + '.installed.json')
        receipt.write_text('{truncated', encoding='utf-8')
        descriptor = ({'manifest': pin, 'version': 'v1'}, {'shared': ['assets/a.bin', 'assets/b.bin']})
        with patch.object(catalog, 'selection', return_value=('shared',)), \
                patch.object(catalog, 'descriptor', return_value=descriptor), \
                patch.object(catalog, 'withheld', return_value=[], create=True), \
                patch.object(library, 'check_extensions', return_value=([], {})), \
                patch.object(library, 'manifest', return_value=self.doc):
            code, _ = self._run_json('preflight')
            self.assertEqual(code, 0)
            (self.root / 'assets/a.bin').write_bytes(b'zzz')
            code, _ = self._run_json('preflight')
            self.assertEqual(code, 2)
            receipt.unlink()
            receipt.symlink_to(self.root / 'assets/a.bin')
            with self.assertRaisesRegex(ValueError, 'Corrupt cache entry'):
                self._run_json('preflight')

    def test_extension_checks_and_asset_verify_independence(self):
        name = 'assets/ok.bin'
        self.bundle('shared', {name: b'ok'})
        self.restore()
        dest, mjs, payloads = self._setup_synthetic_extensions()
        pin = 'e' * 64
        (self.root / 'cache' / (pin + '.json')).touch()
        descriptor = ({'manifest': pin, 'version': 'v1', 'groups': {'shared': 1}}, {'shared': [name]})

        with patch.object(catalog, 'selection', return_value=('shared',)), \
                patch.object(catalog, 'descriptor', return_value=descriptor), \
                patch.object(catalog, 'withheld', return_value=[], create=True), \
                patch.object(library, 'manifest', return_value=self.doc):
            code, report = self._run_json('status')
            self.assertEqual(code, 0)
            self.assertEqual(report['missingDependencies'], [])
            self.assertEqual(report['invalidDependencies'], {})
            self.assertEqual(self._run_json('preflight')[0], 0)

            # missing MJS mirror fails preflight and surfaces in status
            mjs_text = mjs.read_text(encoding='utf-8')
            mjs.unlink()
            self.assertFalse(extensions.inspect_target(self.root)['ok'])
            code, report = self._run_json('status')
            self.assertEqual(code, 0)
            self.assertEqual(report['missingDependencies'], [extensions.MJS_REL])
            self.assertEqual(report['invalidDependencies'], {})
            self.assertEqual(self._run_json('preflight')[0], 2)

            # mismatched MJS mirror reports as invalid, not missing
            mjs.write_text(mjs_text.replace(extensions.PIN_BY_NAME['gamepad.js'].sha256, '0' * 64), encoding='utf-8')
            code, report = self._run_json('status')
            self.assertEqual(code, 0)
            self.assertEqual(report['missingDependencies'], [])
            self.assertIn(extensions.MJS_REL, report['invalidDependencies'])
            self.assertEqual(self._run_json('preflight')[0], 2)
            mjs.write_text(mjs_text, encoding='utf-8')

            # separate missing from byte, patch, metadata, and notice failures
            (dest / 'local-storage.js').unlink()
            (dest / 'gamepad.js').write_bytes(b'tampered')
            (dest / 'clippingblending.js').write_bytes(payloads['clippingblending.upstream.js'])
            (dest / 'clippingblending.patch').write_text('--- wrong\n', encoding='utf-8')
            (dest / 'downloads.json').write_text('{"page": "wrong", "files": []}\n', encoding='utf-8')
            (dest / 'README.md').write_text('# incomplete\n', encoding='utf-8')
            code, report = self._run_json('status')
            self.assertEqual(code, 0)
            self.assertEqual(report['missingDependencies'], ['reference/turbowarp-extensions/local-storage.js'])
            self.assertEqual(set(report['invalidDependencies']), {
                'reference/turbowarp-extensions/gamepad.js',
                'reference/turbowarp-extensions/clippingblending.js',
                'reference/turbowarp-extensions/clippingblending.patch',
                'reference/turbowarp-extensions/downloads.json',
                'reference/turbowarp-extensions/README.md',
            })
            self.assertEqual(self._run_json('preflight')[0], 2)

            # asset-only verify stays independent of broken/missing extensions and missing MJS mirror
            mjs.unlink()
            self.assertEqual(self._run_json('verify')[0], 0)
            (self.root / name).write_bytes(b'bad')
            self.assertEqual(self._run_json('verify')[0], 2)

    def test_runtime_withheld_and_format2_compact_unavailable(self):
        name = 'assets/ok.bin'
        self.bundle('shared', {name: b'ok'})
        self.restore()
        pin = 'f' * 64
        (self.root / 'cache' / (pin + '.json')).touch()
        runtime = catalog.RUNTIME
        format2_lock = {'format': 2, 'version': 'v1', 'manifest': pin, 'groups': {'shared': 1}, 'compact': []}

        def fake_descriptor(root, keys=runtime):
            if 'scratch-edition' in keys:
                raise ValueError('Compact is not included in runtime-only format 2')
            return format2_lock, {'shared': [name]}

        def fake_withheld(root, zone):
            self.assertEqual(root, self.root)
            return ['zones/icecap/game.py'] if zone == 'icecap' else []

        with patch.object(catalog, 'RUNTIME', runtime, create=True), \
                patch.object(catalog, 'descriptor', side_effect=fake_descriptor), \
                patch.object(catalog, 'withheld', side_effect=fake_withheld, create=True), \
                patch.object(library, 'check_extensions', return_value=([], {})), \
                patch.object(library, 'manifest', return_value=self.doc), \
                patch.object(library, 'restore') as restore_mock:
            # target-specific withheld passes for hydrocity and blocks icecap
            code, report = self._run_json('preflight', zone='hydrocity')
            self.assertEqual(code, 0)
            self.assertEqual(report['withheld'], [])
            code, report = self._run_json('preflight', zone='icecap')
            self.assertEqual(code, 2)
            self.assertEqual(report['withheld'], ['zones/icecap/game.py'])

            # explicit compact request on format 2 reports clear unavailable without implicit compact/restore
            for action in ('status', 'verify', 'preflight', 'restore'):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    exit_code = library.main([action, '--zone', 'compact', '--json'])
                self.assertEqual(exit_code, 2)
                payload = json.loads(buf.getvalue())
                self.assertEqual(payload['status'], 'unavailable')
                self.assertIn('Compact', payload['error'])
            restore_mock.assert_not_called()

    def test_format2_pinned_selective_restore_receipt_merge_and_offline_verify(self):
        lock, indexes = self._setup_release()
        clean_env = {k: v for k, v in os.environ.items() if k != 'MSIS3_ASSETS'}
        with patch.dict(os.environ, clean_env, clear=True):
            # real 9-group format 2 lock, indexes, and manifest validation w/o descriptor mocks
            loaded_lock, loaded_indexes = catalog.descriptor(self.root)
            self.assertEqual(loaded_lock, lock)
            self.assertEqual(loaded_indexes, indexes)
            self.assertEqual(len(loaded_indexes), 9)
            validated = library.manifest(loaded_lock, loaded_indexes, self.source)
            self.assertEqual(validated['format'], 2)

            # selective restores populate only requested groups and merge receipts
            code, report, _ = self._run_cli_json(['restore', '--zone', 'hydrocity', '--from', str(self.source), '--json'])
            self.assertEqual(code, 0)
            self.assertEqual(report['issues'], {key: {} for key in catalog.selection('hydrocity')})
            self.assertTrue((self.root / 'zones/hydrocity/fixture.bin').is_file())
            self.assertFalse((self.root / 'zones/icecap/fixture.bin').exists())
            receipt_path = self.root / 'cache' / (lock['manifest'] + '.installed.json')
            hydro_paths = {indexes[k][0] for k in catalog.selection('hydrocity')}
            self.assertEqual(set(json.loads(receipt_path.read_text(encoding='utf-8'))), hydro_paths)

            code, report, _ = self._run_cli_json(['restore', '--zone', 'icecap', '--from', str(self.source), '--json'])
            self.assertEqual(code, 0)
            self.assertEqual(report['issues'], {key: {} for key in catalog.selection('icecap')})
            self.assertTrue((self.root / 'zones/icecap/fixture.bin').is_file())
            self.assertFalse((self.root / 'zones/angel-island/fixture.bin').exists())
            self.assertEqual(
                set(json.loads(receipt_path.read_text(encoding='utf-8'))),
                hydro_paths | {'zones/icecap/fixture.bin'},
            )

            # full 9-group restore followed by offline full verify after removing source mirror
            code, report, _ = self._run_cli_json(['restore', '--from', str(self.source), '--json'])
            self.assertEqual(code, 0)
            self.assertEqual(report['issues'], {key: {} for key in catalog.RUNTIME})
            shutil.rmtree(self.source)

            code, report, _ = self._run_cli_json(['verify', '--json'])
            self.assertEqual(code, 0)
            self.assertEqual(report['issues'], {key: {} for key in catalog.RUNTIME})
            self.assertEqual(
                set(json.loads(receipt_path.read_text(encoding='utf-8'))),
                {names[0] for names in indexes.values()},
            )

            # offline full verify rehashes and detects same-length corruption despite receipt
            shared_path = self.root / 'assets/shared.bin'
            shared_path.write_bytes(b'SHARED')
            code, report, _ = self._run_cli_json(['verify', '--json'])
            self.assertEqual(code, 2)
            self.assertEqual(report['issues']['shared'], {'assets/shared.bin': 'corrupt'})
            shared_path.write_bytes(b'shared')

            # compact & regeneration stay denied across all actions against the real format 2 descriptor
            for zone in ('compact', 'regeneration'):
                for action in ('status', 'verify', 'preflight', 'restore'):
                    code, payload, _ = self._run_cli_json([action, '--zone', zone, '--json'])
                    self.assertEqual(code, 2)
                    self.assertEqual(payload['status'], 'unavailable')
                    self.assertIn(zone.capitalize(), payload['error'])
            self.assertFalse((self.root / 'scratch_edition').exists())
            self.assertFalse((self.root / 'reference').exists())

    def test_format3_restores_compact_and_regeneration_only_on_request(self):
        self._setup_release(3)
        program = self.root / 'scratch_edition/records/commands/program.txt'
        prepare = self.root / 'reference/regeneration/tools/media/prepare.py.json'
        clean_env = {k: v for k, v in os.environ.items() if k != 'MSIS3_ASSETS'}
        with patch.dict(os.environ, clean_env, clear=True):
            for zone, present in [('multi', (False, False)), ('compact', (True, False)), ('regeneration', (True, True))]:
                code, report, _ = self._run_cli_json(['restore', '--zone', zone, '--from', str(self.source), '--json'])
                self.assertEqual((code, report['quarantined']), (0, []))
                self.assertEqual(report['issues'], {key: {} for key in catalog.selection(zone)})
                self.assertEqual((program.is_file(), prepare.is_file()), present)
            with patch.object(library, 'check_extensions', return_value=([], {})):
                self.assertEqual(self._run_cli_json(['preflight', '--zone', 'compact', '--json'])[0], 0)
            program.write_bytes(b'1 3\n')
            self.assertEqual(self._run_cli_json(['verify', '--zone', 'compact', '--json'])[0], 2)

    def test_receipt_persistence_failure_emits_single_incompatible_json(self):
        lock, _ = self._setup_release()
        code, _, _ = self._run_cli_json(['restore', '--zone', 'hydrocity', '--from', str(self.source), '--json'])
        self.assertEqual(code, 0)

        # verify receipt write failure yields one JSON error document, never report + error
        with patch.object(os, 'replace', side_effect=OSError(errno.EIO, 'receipt write failed')):
            code, payload, raw = self._run_cli_json(['verify', '--zone', 'hydrocity', '--json'])
        self.assertEqual(code, 2)
        self.assertEqual(len(raw.splitlines()), 1)
        self.assertEqual(payload['status'], 'incompatible')
        self.assertIn('receipt write failed', payload['error'])

        # restore receipt merge failure on a symlinked receipt yields one incompatible JSON document
        receipt_path = self.root / 'cache' / (lock['manifest'] + '.installed.json')
        receipt_path.unlink()
        receipt_path.symlink_to(self.root / 'assets/shared.bin')
        code, payload, raw = self._run_cli_json(['restore', '--zone', 'icecap', '--from', str(self.source), '--json'])
        self.assertEqual(code, 2)
        self.assertEqual(len(raw.splitlines()), 1)
        self.assertEqual(payload['status'], 'incompatible')
        self.assertIn('Corrupt cache entry', payload['error'])

    def test_extension_malformed_url_and_install_conflict_retry(self):
        dest, _, payloads = self._setup_synthetic_extensions(populate=False)
        ext_source = self.source / 'extensions'
        ext_source.mkdir()
        for name, body in payloads.items():
            (ext_source / name).write_bytes(body)

        # URL source is rejected offline without fetching
        with self.assertRaisesRegex(ValueError, 'Offline only'):
            extensions.install_from_source('https://extensions.turbowarp.org/', root=self.root)

        # malformed non-string/unhashable URL in downloads.json reports an issue instead of TypeError
        bad_doc = extensions.downloads_doc()
        bad_doc['files'][0]['url'] = ['https://extensions.turbowarp.org/gamepad.js']
        bad_bytes = json.dumps(bad_doc).encode('utf-8')
        self.assertIn('downloads.json contains an invalid URL', extensions.validate_downloads_doc(bad_bytes))
        (ext_source / 'downloads.json').write_bytes(bad_bytes)
        with self.assertRaisesRegex(ValueError, 'invalid URL'):
            extensions.load_source(str(ext_source))
        (ext_source / 'downloads.json').unlink()

        dest.mkdir(parents=True, exist_ok=True)
        (dest / 'downloads.json').write_bytes(bad_bytes)
        state = extensions.inspect_target(self.root)
        self.assertFalse(state['ok'])
        self.assertIn('invalid URL', state['invalid'][f'{extensions.TARGET_REL}/downloads.json'])
        (dest / 'downloads.json').unlink()

        # pre-existing conflicting file blocks install without partial writes or overwrites
        (dest / 'gamepad.js').write_bytes(b'// local edit\n')
        with self.assertRaisesRegex(ValueError, 'Existing file differs'):
            extensions.install_from_source(str(ext_source), root=self.root)
        self.assertEqual((dest / 'gamepad.js').read_bytes(), b'// local edit\n')
        self.assertFalse((dest / 'local-storage.js').exists())
        self.assertFalse((dest / 'downloads.json').exists())
        self.assertFalse(any(p.name.startswith('.stage-') for p in dest.iterdir()))

        # removing conflict, interrupting mid-link, and retrying preserves linked files and completes
        (dest / 'gamepad.js').unlink()
        real_link = os.link

        def interrupt_second(src, dst):
            if Path(dst) == dest / 'local-storage.js':
                raise InterruptedError()
            return real_link(src, dst)

        with patch.object(os, 'link', side_effect=interrupt_second), self.assertRaises(InterruptedError):
            extensions.install_from_source(str(ext_source), root=self.root)
        self.assertEqual((dest / 'gamepad.js').read_bytes(), payloads['gamepad.js'])
        self.assertFalse((dest / 'local-storage.js').exists())
        self.assertFalse(any(p.name.startswith('.stage-') for p in dest.iterdir()))

        installed, unchanged = extensions.install_from_source(str(ext_source), root=self.root)
        self.assertEqual(unchanged, ['gamepad.js'])
        self.assertEqual(set(installed), set(extensions.ALL_FILES) - {'gamepad.js'})
        self.assertTrue(extensions.inspect_target(self.root)['ok'])
        self.assertFalse(any(p.name.startswith('.stage-') for p in dest.iterdir()))

        installed_again, unchanged_again = extensions.install_from_source(str(ext_source), root=self.root)
        self.assertEqual(installed_again, [])
        self.assertEqual(set(unchanged_again), set(extensions.ALL_FILES))
