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
            elif key == 'audio':
                name = 'assets/music.flac'
            elif key == 'characters':
                name = 'assets/sprites.png'
            (self.root / catalog.index_path(key)).write_text(name + '\n')

    def test_runtime_and_compact_are_distinct_scopes(self):
        lock = self.root / 'assets.lock.json'
        preview = dict(format=1, version='preview', manifest=None,
                       groups=dict.fromkeys(catalog.GROUPS, 1), compact=list(catalog.GROUPS))
        lock.write_text(json.dumps(preview))
        self.assertEqual(len(catalog.descriptor(self.root)[1]), 10)
        runtime = dict(preview, format=2, groups=dict.fromkeys(catalog.RUNTIME, 1), compact=[])
        lock.write_text(json.dumps(runtime))
        self.assertEqual(catalog.selection(None), catalog.selection('multi'))
        self.assertEqual(len(catalog.descriptor(self.root, catalog.selection('multi'))[1]), 9)
        self.assertEqual(len(catalog.descriptor(self.root, catalog.selection('icecap'))[1]), 4)
        self.assertEqual(len(catalog.selection('icecap,hydrocity')), 5)
        self.assertEqual(catalog.selection('icecap,multi'), catalog.RUNTIME)
        with self.assertRaisesRegex(ValueError, 'quarantined'):
            catalog.descriptor(self.root, catalog.selection('compact'))
        lock.write_text(json.dumps(dict(runtime, groups=preview['groups'])))
        with self.assertRaises(ValueError):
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
        tool = 'tools/build/multi_zone.py'
        (self.tools / 'source-allowlist.txt').write_text(tool + '\n')
        self.assertIn(tool, catalog.withheld(self.root, 'icecap,multi'))
        self.assertNotIn(tool, catalog.withheld(self.root, 'icecap,hydrocity'))
