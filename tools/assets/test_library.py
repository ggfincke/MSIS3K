# tools/assets/test_library.py
# exercise private bundle validation and restore with synthetic archives

import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from argparse import Namespace
from unittest.mock import patch

from tools.assets import catalog, library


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
        self.doc = {'format': 1, 'version': 'v1', 'source': 'a' * 40, 'provenance': 'synthetic',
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
            catalog.validate(self.doc, {'version': 'v1'}, {})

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
        lock = dict(version='v1', manifest=catalog.sha(path), groups=dict.fromkeys(indexes, 1))

        def remote(command, **kwargs):
            self.assertIn('--max-transfer', command)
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

    def test_descriptor_rejects_private_fields_and_case_collisions(self):
        lock = dict(format=1, version='preview', manifest=None, groups=dict.fromkeys(catalog.GROUPS, 1),
                    compact=list(catalog.GROUPS))
        path = self.root / 'assets.lock.json'
        path.write_text(json.dumps(dict(lock, provenance='synthetic')))
        with self.assertRaises(ValueError):
            catalog.descriptor(self.root)
        lock['groups']['shared'] = 2
        path.write_text(json.dumps(lock))
        index = self.root / catalog.index_path('shared')
        index.parent.mkdir(parents=True)
        index.write_text('assets/A.png\nassets/a.png\n')
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            catalog.descriptor(self.root, ['shared'])
