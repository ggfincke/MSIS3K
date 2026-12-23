# engine/constants.py
# write engine/constants.json, the engine data node's build & harness tools read through tools/core/engine.mjs

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# run as a script, python puts engine/ first on the path; the twins import as engine.<module> from the repo root
if __name__ == '__main__':
    sys.path[0] = str(ROOT)

from engine.core.acts import act_names
from engine.core.animate import ENGINE_TABLES
from engine.player.collision import TILE_COLLISION
from engine.compose import DONOR_PIN, ENGINE_CATALOGS
from engine.core.fence import fence_costume
from engine.game import BLEND_SNAP
from engine.core.js_compat import js_dumps
from engine.presentation.menus import KEY_LAYOUTS, key_names
from engine.presentation.stage import BLANK_COSTUME, HELD_COSTUME_TARGETS, NUMERIC_COSTUME_TARGETS, PRESERVED_TARGETS
from engine.session.progress import ZONE_ORDER
from engine.core.view import PROFILES, SETTINGS_MARKER, VIEW

# usage: `uv run --locked --project "${SA3_TOOLKIT:-$HOME/Projects/Tools/agentic-scratch}" python engine/constants.py`
# rewrites engine/constants.json; --check exits 1 when the committed file differs (tools/build/build.mjs runs --check first)
OUT = ROOT / 'engine' / 'constants.json'


# each value under the name tools/core/engine.mjs reads; VIEW is its PROFILES key (tools/core/engine.mjs derives VIEW &
# PROJECT_SETTINGS from it) and fenceCostume carries its svg as text (tools/core/engine.mjs rebuilds the bytes)
def constants():
    return {
        'PROFILES': PROFILES,
        'VIEW': next(key for key, profile in PROFILES.items() if profile is VIEW),
        'SETTINGS_MARKER': SETTINGS_MARKER,
        'PRESERVED_TARGETS': PRESERVED_TARGETS,
        'BLANK_COSTUME': BLANK_COSTUME,
        'HELD_COSTUME_TARGETS': HELD_COSTUME_TARGETS,
        'NUMERIC_COSTUME_TARGETS': NUMERIC_COSTUME_TARGETS,
        'fenceCostume': {'record': fence_costume['record'], 'svg': fence_costume['bytes'].decode()},
        'KEY_LAYOUTS': KEY_LAYOUTS,
        # each layout's names & each act's, as python derives them, so no tool keeps a copy of the rule
        'KEY_NAMES': [key_names(layout) for layout in KEY_LAYOUTS],
        'ACT_NAMES': {act: act_names(act) for act in (1, 2)},
        'ZONE_ORDER': ZONE_ORDER,
        'BLEND_SNAP': BLEND_SNAP,
        'TILE_COLLISION': TILE_COLLISION,
        'DONOR_PIN': DONOR_PIN,
        'ENGINE_CATALOGS': ENGINE_CATALOGS,
        'ENGINE_TABLES': ENGINE_TABLES,
    }


# one constant per line in the js dump's text, so a change diffs as the lines it touches
def constants_text():
    lines = [js_dumps(name) + ':' + js_dumps(value) for name, value in constants().items()]
    return '{\n' + ',\n'.join(lines) + '\n}\n'


def main():
    parser = argparse.ArgumentParser(description='write engine/constants.json from the engine twins')
    parser.add_argument('--check', action='store_true', help='exit 1 when engine/constants.json is stale')
    args = parser.parse_args()
    text = constants_text().encode()
    if not args.check:
        OUT.write_bytes(text)
        return
    if not OUT.exists() or OUT.read_bytes() != text:
        sys.exit('engine/constants.json is stale: run '
                 'uv run --locked --project "${SA3_TOOLKIT:-$HOME/Projects/Tools/agentic-scratch}" '
                 'python engine/constants.py and commit it')


if __name__ == '__main__':
    main()
