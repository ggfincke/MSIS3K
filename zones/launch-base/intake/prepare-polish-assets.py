# zones/launch-base/intake/prepare-polish-assets.py
# refresh the rider costumes and their roles in an existing launch base polish catalog

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT.parents[1] / 'tools/media'))
import s3k_assets as lib


def main():
    lib.ZONE = ROOT
    riders = lib.load_module(HERE / 'intake_riders.py')
    path = ROOT / 'polish-assets.json'
    if not path.is_file():
        raise SystemExit(f'{lib.rel(path)} is missing; run tools/media/prepare-assets.py --zone launch-base first')
    existing = json.loads(path.read_bytes())
    riders.prepare(lib.palettes('Levels/LBZ/Palettes/1.bin', 'Levels/LBZ/Palettes/Act 2 Water.bin'))
    merged = riders.replace_riders(existing)
    lib.write_atomic(path, (json.dumps(merged, indent=2) + '\n').encode())


if __name__ == '__main__':
    main()
