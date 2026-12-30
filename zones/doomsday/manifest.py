# zones/doomsday/manifest.py
# load the single chase map and its two archive profiles

from pathlib import Path

from engine.core.js_compat import js_loads

manifest = js_loads(Path(__file__).with_name('manifest.json').read_text(encoding='utf-8'))
