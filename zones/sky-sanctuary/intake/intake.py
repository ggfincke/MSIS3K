# zones/sky-sanctuary/intake/intake.py
# build the ruins, knuckles arena and shared ending from the lock-on source

import gzip
from pathlib import Path

import s3k_assets as lib

HERE = Path(__file__).resolve().parent
OWNERS = [HERE / 'intake_world.py', HERE / 'intake_objects.py',
          lib.PROJECT / 'tools/media/prepare-endings.py', HERE / 'intake_audio.py']
world, objects, endings, audio = map(lib.load_module, OWNERS)
shot_background = world.shot_background


def finish():
    lib.save_catalog()
    lib.provenance('Sky Sanctuary Zone', [
        'Decode both tile planes, six timed tile banks and the replacement tower in separate priority passes.',
        'Load moving scenery from SSZ Misc and resolve player, boss and cutscene mappings and pattern cues.',
        *endings.TRANSFORMATIONS, *audio.TRANSFORMATIONS,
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
    world.prepare(pals)
    objects.prepare(pals)
    endings.prepare_endings(lib)
    audio.prepare(pals)
    polish = lib.ZONE / 'polish-assets.json'
    if not polish.exists():
        lib.write_atomic(polish, b'{}\n')
    lib.CATALOG['status'] = 'prepared; gameplay acceptance tracked separately'
    packed = lib.ZONE / 'media-catalog.json.gz'
    if not packed.exists():
        lib.write_atomic(packed, gzip.compress(b'{}', mtime=0))
    finish()
