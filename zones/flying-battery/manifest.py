# zones/flying-battery/manifest.py
# read flying battery's act dimensions, starts and archive profiles

from pathlib import Path

from engine.core.js_compat import js_loads

manifest = js_loads(Path(__file__).with_name('manifest.json').read_text(encoding='utf-8'))
