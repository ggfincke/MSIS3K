# zones/flying-battery/intake/intake.py
# prepare the two lock-on maps, shared sprite sheets and recorded sound catalog

import gzip
import json
from pathlib import Path

import s3k_assets as lib

HERE = Path(__file__).resolve().parent
OWNERS = [HERE / name for name in ('intake_world.py', 'intake_objects.py', 'intake_audio.py')]
world, objects, audio = map(lib.load_module, OWNERS)
shot_background = world.shot_background


def finish():
    lib.save_catalog()
    lib.provenance('Flying Battery Zone Acts 1 and 2', [
        'Decode FBZ level art, priority passes and animated tile banks into 32-pixel cells.',
        'Draw the lock-on object mappings, end signs and entry rings with their dynamic pattern loads.',
        *audio.TRANSFORMATIONS,
    ], OWNERS)
    lib.validate_catalog(owners=OWNERS)


def refresh():
    lib.refresh_records({})
    finish()


def main():
    lib.CATALOG['act2'] = {'terrain': [], 'objects': [], 'background': [], 'sounds': [], 'animations': {},
                           'objectRoles': {}}
    lib.CATALOG['objectRoles'] = {}
    pals = lib.palettes(world.level(1)['palette']['source'])
    for group in (world, objects, audio):
        group.prepare(pals)
    polish = lib.ZONE / 'polish-assets.json'
    if not polish.exists():
        lib.write_atomic(polish, b'{}\n')
    lib.CATALOG['status'] = 'prepared; gameplay acceptance tracked separately'
    packed = lib.ZONE / 'media-catalog.json.gz'
    if not packed.exists():
        payload = (json.dumps(lib.CATALOG, indent=2) + '\n').encode()
        lib.write_atomic(packed, gzip.compress(payload, mtime=0))
    finish()
