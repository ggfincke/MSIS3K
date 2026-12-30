# zones/lava-reef/intake/intake.py
# prepare both public maps and their shared act two arena with pinned media and a verification receipt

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
    lib.provenance('Lava Reef Zone Acts 1 and 2', [
        'Decode the three foreground maps into priority cells with animated tile banks and hot and cooled palettes.',
        'Decode rock placements and sprite attributes. Cycle line 3 color 11 on hot Act 1 rocks every eight ticks.',
        'Render native mappings from their resident art banks and dynamic pattern loads.',
        *audio.TRANSFORMATIONS,
    ], OWNERS)
    lib.validate_catalog(owners=OWNERS)


def refresh():
    lib.refresh_records({})
    for act in (1, 2):
        world.validate_rocks(act)
    finish()


def main():
    for act in (2, 3):
        lib.CATALOG[f'act{act}'] = {'terrain': [], 'objects': [], 'background': [], 'sounds': [],
                                   'animations': {}, 'objectRoles': {}}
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
