# zones/mushroom-hill/intake/prepare-polish-assets.py
# rebuild the zone's player poses from the intakes that prepare them, leaving the media catalog alone

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT.parents[1] / 'tools/media'))
import s3k_assets as lib


def main():
    lib.ZONE = ROOT
    if not (ROOT / 'polish-assets.json').is_file():
        raise SystemExit(f"{lib.rel(ROOT / 'polish-assets.json')} is missing; "
                         'run tools/media/prepare-assets.py --zone mushroom-hill first')
    intake = lib.load_module(HERE / 'intake.py')
    # the parts write into this run's own catalog, which is never saved
    lib.CATALOG['act2'], lib.CATALOG['objectRoles'] = intake.empty_act2(), {}
    pals = lib.palettes(intake.LEVEL_PALETTE)
    parts = [part for part in [intake.world, *intake.units] if hasattr(part, 'POLISH')]
    for part in parts:
        part.prepare(pals)
    intake.write_polish()
    print(json.dumps({'parts': [part.__name__ for part in parts]}))


if __name__ == '__main__':
    main()
