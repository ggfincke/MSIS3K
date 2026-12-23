# zones/angel-island/manifest.py
# angel island's geometry, water schedule & archive profiles

from pathlib import Path

from engine.core.js_compat import js_loads

manifest = js_loads((Path(__file__).parent / 'manifest.json').read_text(encoding='utf-8'))
