# zones/multi/index.py
# the multi-zone project's entry for engine/compose.py: its manifest, whose zones the build composes into one project

from pathlib import Path

from engine.core.js_compat import js_loads

manifest = js_loads((Path(__file__).parent / 'manifest.json').read_text(encoding='utf-8'))
