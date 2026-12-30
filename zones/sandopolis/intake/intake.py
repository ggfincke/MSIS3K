# zones/sandopolis/intake/intake.py
# prepare both maps in one private catalog and validate the images, sound recordings and preview hashes

import gzip
import json
from pathlib import Path

import s3k_assets as lib

HERE = Path(__file__).resolve().parent
OWNERS = [HERE / f'intake_{name}.py' for name in ('world', 'objects', 'audio')]
world, objects, audio = map(lib.load_module, OWNERS)
shot_background = world.shot_background
TRANSFORMATIONS = [*world.TRANSFORMATIONS, *objects.TRANSFORMATIONS, *audio.TRANSFORMATIONS]


def finish():
    lib.save_catalog()
    lib.provenance('Sandopolis Zone Acts 1 and 2', TRANSFORMATIONS, OWNERS)
    lib.validate_catalog(owners=OWNERS)


def refresh():
    lib.refresh_records({})
    finish()


def main():
    lib.CATALOG['act2'] = {'terrain': [], 'objects': [], 'background': [], 'sounds': [], 'animations': {}}
    lib.CATALOG['menuShots'] = []
    pals = lib.palettes('Levels/SOZ/Palettes/1.bin')
    for group in (world, objects, audio):
        group.prepare(pals)
    shots = lib.CATALOG.get('menuShots', [])
    if [shot.get('act') for shot in shots] != [1, 2] or any(not shot.get('sha256') for shot in shots):
        raise ValueError('both Sandopolis previews are required')
    lib.CATALOG['status'] = 'prepared; gameplay acceptance tracked separately'
    polish = lib.ZONE / 'polish-assets.json'
    if not polish.exists():
        lib.write_atomic(polish, b'{}\n')
    packed = lib.ZONE / 'media-catalog.json.gz'
    if not packed.exists():
        payload = (json.dumps(lib.CATALOG, indent=2) + '\n').encode()
        lib.write_atomic(packed, gzip.compress(payload, compresslevel=9, mtime=0))
    finish()
