# zones/hydrocity/manifest.py
# parse the zone manifest once for the build entry & the game factory

from pathlib import Path

from engine.core.js_compat import js_loads

manifest = js_loads((Path(__file__).parent / 'manifest.json').read_text(encoding='utf-8'))
