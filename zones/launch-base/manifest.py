# zones/launch-base/manifest.py
# read launch base's act dimensions, water and archive profiles

from pathlib import Path

from engine.core.js_compat import js_loads

manifest = js_loads(Path(__file__).with_name('manifest.json').read_text(encoding='utf-8'))
