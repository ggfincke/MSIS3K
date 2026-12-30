# tools/assets/test_runtime.py
# protect runtime dependency selection across preview and pinned releases

import json
from pathlib import Path
import tempfile
import unittest

from tools.assets import catalog


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.tools = self.root / 'tools/assets'
        (self.tools / 'paths').mkdir(parents=True)
        for key in catalog.GROUPS:
            name = 'assets/shared.bin'
            if key.startswith('zones/'):
                name = key + '/assets/zone.json'
            elif key == 'scratch-edition':
                name = 'scratch_edition/media/frame.png'
            elif key == 'scratch-sk':
                name = 'scratch_edition/sk/media/frame.png'
            elif key == 'regeneration':
                name = 'reference/regeneration/tools/media/prepare.py.json'
            elif key == 'audio':
                name = 'assets/music.flac'
            elif key == 'characters':
                name = 'assets/sprites.png'
            (self.root / catalog.index_path(key)).write_text(name + '\n')

    def test_runtime_compact_and_regeneration_are_distinct_scopes(self):
        lock = self.root / 'assets.lock.json'
        nine = ('shared', 'characters', 'audio', 'zones/angel-island', 'zones/carnival-night', 'zones/hydrocity',
                'zones/icecap', 'zones/launch-base', 'zones/marble-garden')
        ten = (*nine, 'zones/mushroom-hill')
        sk = ('shared', 'characters', 'audio', 'zones/mushroom-hill', 'scratch-sk')
        self.assertEqual(catalog.selection('multi'), ten)
        self.assertEqual(catalog.selection('multi', 2), nine)
        self.assertEqual(catalog.selection('multi', 3), nine)
        self.assertEqual(catalog.selection('multi', 4), ten)
        self.assertEqual(catalog.selection('compact'), (*nine, 'scratch-edition'))
        self.assertEqual(catalog.selection('scratch-sk'), sk)
        self.assertEqual(catalog.selection('mushroom-hill'), ('shared', 'characters', 'audio', 'zones/mushroom-hill'))
        self.assertEqual(catalog.selection('mushroom-hill,multi', 3), ten)
        self.assertEqual(catalog.selection('regeneration'), ('regeneration',))
        for bad_zone in ('hydrocity,regeneration', 'hydrocity,scratch-sk', 'compact,scratch-sk'):
            with self.subTest(bad_zone=bad_zone), self.assertRaisesRegex(ValueError, 'Unknown'):
                catalog.selection(bad_zone)

        # format 3 six-zone full release stays usable and refuses mushroom-hill & scratch-sk
        full3 = dict(format=3, version='preview', manifest=None,
                     groups=dict.fromkeys(catalog.GROUPS_S3, 1), compact=list(catalog.COMPACT))
        lock.write_text(json.dumps(full3))
        self.assertEqual(set(catalog.descriptor(self.root)[1]), {*nine, 'scratch-edition', 'regeneration'})
        for zone in ('multi', 'compact', 'regeneration'):
            keys = catalog.selection(zone, 3)
            self.assertEqual(tuple(catalog.descriptor(self.root, keys)[1]), keys)
        for zone in ('mushroom-hill', 'scratch-sk'):
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                catalog.descriptor(self.root, catalog.selection(zone, 3))

        # format 2 six-zone runtime-only release stays usable
        runtime2 = dict(full3, format=2, groups=dict.fromkeys(catalog.RUNTIME_S3, 1), compact=[])
        lock.write_text(json.dumps(runtime2))
        self.assertEqual(catalog.selection(None, 2), catalog.selection('multi', 2))
        self.assertEqual(len(catalog.descriptor(self.root, catalog.selection('multi', 2))[1]), 9)
        self.assertEqual(len(catalog.descriptor(self.root, catalog.selection('icecap', 2))[1]), 4)
        self.assertEqual(len(catalog.selection('icecap,hydrocity')), 5)
        self.assertEqual(catalog.selection('icecap,multi', 2), catalog.RUNTIME_S3)
        for zone in ('compact', 'regeneration', 'mushroom-hill', 'scratch-sk'):
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                catalog.descriptor(self.root, catalog.selection(zone, 2))

        # format 4 expanded release adds zones/mushroom-hill and separate scratch-sk
        full4 = dict(format=4, version='preview', manifest=None,
                     groups=dict.fromkeys(catalog.GROUPS, 1), compact=list(catalog.COMPACT),
                     compactSk=list(catalog.COMPACT_SK))
        lock.write_text(json.dumps(full4))
        self.assertEqual(set(catalog.descriptor(self.root)[1]), {*ten, 'scratch-edition', 'scratch-sk', 'regeneration'})
        for zone in ('multi', 'mushroom-hill', 'compact', 'scratch-sk', 'regeneration'):
            keys = catalog.selection(zone, 4)
            self.assertEqual(tuple(catalog.descriptor(self.root, keys)[1]), keys)

        for bad in (
            dict(runtime2, groups=full3['groups']),
            dict(full3, groups=runtime2['groups']),
            dict(full3, compact=[]),
            dict(full3, compact=list(catalog.GROUPS_S3)),
            dict(full3, compactSk=list(catalog.COMPACT_SK)),
            dict(full3, format=1),
            dict(full3, format=4),
            dict(full4, format=5),
            dict(full4, compactSk=[]),
            dict(full4, compact=[*ten, 'scratch-edition']),
            dict(full4, groups=full4['groups'] | {'extra': 1}),
            dict(full4, groups=full4['groups'] | {'scratch-sk': 0}),
        ):
            lock.write_text(json.dumps(bad))
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                catalog.descriptor(self.root)

    def test_selected_source_cannot_be_replaced_by_unreviewed_local_files(self):
        source = self.root / 'engine/compose.py'
        source.parent.mkdir()
        source.touch()
        (self.tools / 'source-allowlist.txt').write_text('engine/compose.py\n')
        (self.tools / 'withheld.txt').write_text(
            'scratch_edition/program.py\nscratch_edition/sk/program.py\n'
            'zones/icecap/index.py\nzones/mushroom-hill/index.py\nzones/hydrocity/intake/input.py\n')
        self.assertEqual(catalog.withheld(self.root, 'hydrocity'), [])
        self.assertEqual(catalog.withheld(self.root, 'multi', fmt=3), ['zones/icecap/index.py'])
        self.assertEqual(catalog.withheld(self.root, 'multi', fmt=4),
                         ['zones/icecap/index.py', 'zones/mushroom-hill/index.py'])
        self.assertEqual(catalog.withheld(self.root, 'mushroom-hill'), ['zones/mushroom-hill/index.py'])
        source.unlink()
        self.assertEqual(catalog.withheld(self.root, 'hydrocity'), ['engine/compose.py'])
        compact_held = catalog.withheld(self.root, 'compact')
        self.assertIn('scratch_edition/program.py', compact_held)
        self.assertNotIn('scratch_edition/sk/program.py', compact_held)
        self.assertNotIn('zones/mushroom-hill/index.py', compact_held)
        sk_held = catalog.withheld(self.root, 'scratch-sk')
        self.assertIn('scratch_edition/sk/program.py', sk_held)
        self.assertIn('zones/mushroom-hill/index.py', sk_held)
        self.assertNotIn('scratch_edition/program.py', sk_held)
        self.assertNotIn('zones/icecap/index.py', sk_held)
        self.assertEqual(catalog.withheld(self.root, 'regeneration'), ['zones/hydrocity/intake/input.py'])
        tool = 'tools/build/multi_zone.py'
        (self.tools / 'source-allowlist.txt').write_text(tool + '\n')
        self.assertIn(tool, catalog.withheld(self.root, 'icecap,multi'))
        self.assertNotIn(tool, catalog.withheld(self.root, 'icecap,hydrocity'))
        self.assertNotIn(tool, catalog.withheld(self.root, 'scratch-sk'))
