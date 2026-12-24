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
        self.assertEqual(catalog.selection('multi'), nine)
        self.assertEqual(catalog.selection('compact'), (*nine, 'scratch-edition'))
        self.assertEqual(catalog.selection('regeneration'), ('regeneration',))
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            catalog.selection('hydrocity,regeneration')

        full = dict(format=3, version='preview', manifest=None,
                    groups=dict.fromkeys(catalog.GROUPS, 1), compact=list(catalog.COMPACT))
        lock.write_text(json.dumps(full))
        self.assertEqual(set(catalog.descriptor(self.root)[1]), {*nine, 'scratch-edition', 'regeneration'})
        for zone in ('multi', 'compact', 'regeneration'):
            self.assertEqual(tuple(catalog.descriptor(self.root, catalog.selection(zone))[1]), catalog.selection(zone))
        runtime = dict(full, format=2, groups=dict.fromkeys(catalog.RUNTIME, 1), compact=[])
        lock.write_text(json.dumps(runtime))
        self.assertEqual(catalog.selection(None), catalog.selection('multi'))
        self.assertEqual(len(catalog.descriptor(self.root, catalog.selection('multi'))[1]), 9)
        self.assertEqual(len(catalog.descriptor(self.root, catalog.selection('icecap'))[1]), 4)
        self.assertEqual(len(catalog.selection('icecap,hydrocity')), 5)
        self.assertEqual(catalog.selection('icecap,multi'), catalog.RUNTIME)
        for zone in ('compact', 'regeneration'):
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                catalog.descriptor(self.root, catalog.selection(zone))
        for bad in (dict(runtime, groups=full['groups']), dict(full, groups=runtime['groups']), dict(full, compact=[]),
                    dict(full, compact=list(catalog.GROUPS)), dict(full, format=1), dict(full, format=4),
                    dict(full, groups=full['groups'] | {'extra': 1})):
            lock.write_text(json.dumps(bad))
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                catalog.descriptor(self.root)

    def test_selected_source_cannot_be_replaced_by_unreviewed_local_files(self):
        source = self.root / 'engine/compose.py'
        source.parent.mkdir()
        source.touch()
        (self.tools / 'source-allowlist.txt').write_text('engine/compose.py\n')
        (self.tools / 'withheld.txt').write_text(
            'scratch_edition/program.py\nzones/icecap/index.py\nzones/hydrocity/intake/input.py\n')
        self.assertEqual(catalog.withheld(self.root, 'hydrocity'), [])
        self.assertEqual(catalog.withheld(self.root, 'multi'), ['zones/icecap/index.py'])
        source.unlink()
        self.assertEqual(catalog.withheld(self.root, 'hydrocity'), ['engine/compose.py'])
        self.assertIn('scratch_edition/program.py', catalog.withheld(self.root, 'compact'))
        self.assertEqual(catalog.withheld(self.root, 'regeneration'), ['zones/hydrocity/intake/input.py'])
        tool = 'tools/build/multi_zone.py'
        (self.tools / 'source-allowlist.txt').write_text(tool + '\n')
        self.assertIn(tool, catalog.withheld(self.root, 'icecap,multi'))
        self.assertNotIn(tool, catalog.withheld(self.root, 'icecap,hydrocity'))
