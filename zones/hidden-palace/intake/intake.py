# zones/hidden-palace/intake/intake.py
# prepare the campaign map without importing the separate special stage room

import gzip
import json
from pathlib import Path

import s3k_assets as lib

HERE = Path(__file__).resolve().parent
OWNERS = [HERE / name for name in ('intake_world.py', 'intake_objects.py', 'intake_audio.py')]
world, objects, audio = map(lib.load_module, OWNERS)


def finish():
    lib.save_catalog()
    lib.provenance('Hidden Palace Zone', [
        'Compose both HPZ art banks, animated priority cells, two palettes and the mural background.',
        'Render the shared teleporter at $052E, duel, Master Emerald and crane mappings with their pattern loads.',
        *audio.TRANSFORMATIONS,
    ], OWNERS)
    lib.validate_catalog(owners=OWNERS)


def refresh():
    lib.refresh_records({})
    finish()


def main():
    lib.CATALOG['objectRoles'] = {}
    pals = lib.palettes('Levels/HPZ/Palettes/Main.bin')
    for group in (world, objects, audio):
        group.prepare(pals)
    polish = lib.ZONE / 'polish-assets.json'
    if not polish.exists():
        lib.write_atomic(polish, b'{}\n')
    lib.CATALOG['status'] = 'prepared'
    packed = lib.ZONE / 'media-catalog.json.gz'
    if not packed.exists():
        data = (json.dumps(lib.CATALOG, indent=2) + '\n').encode()
        lib.write_atomic(packed, gzip.compress(data, mtime=0))
    finish()
