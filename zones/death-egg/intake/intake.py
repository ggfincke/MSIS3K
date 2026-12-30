# zones/death-egg/intake/intake.py
# assemble the two selectable maps, private arena, endings and supplied recordings

import gzip
from pathlib import Path

import s3k_assets as lib

HERE = Path(__file__).resolve().parent
OWNERS = [HERE / 'intake_world.py', HERE / 'intake_objects.py',
          lib.PROJECT / 'tools/media/prepare-endings.py', HERE / 'intake_audio.py']
world, objects, endings, audio = map(lib.load_module, OWNERS)
shot_background = world.shot_background
TRANSFORMATIONS = [
    'Combine DEZ primary and secondary banks, animate the two priority passes and extract the movable boss plane.',
    'Render lock-on mappings with their pattern offsets, boss palettes and sign loads. Decode DEZTunnelPaths.',
    *endings.TRANSFORMATIONS, *audio.TRANSFORMATIONS,
]


def finish():
    lib.save_catalog()
    lib.provenance('Death Egg Zone and final arena', TRANSFORMATIONS, OWNERS)
    lib.validate_catalog(owners=OWNERS)


def refresh():
    lib.refresh_records({})
    finish()


def main():
    for act in (2, 3):
        lib.CATALOG[f'act{act}'] = {'terrain': [], 'objects': [], 'background': [], 'sounds': [],
                                    'animations': {}, 'objectRoles': {}}
    lib.CATALOG['objectRoles'] = {}
    pals = lib.palettes(world.level(1)['palette']['source'])
    world.prepare(pals)
    objects.prepare(pals)
    endings.prepare_endings(lib)
    audio.prepare(pals)
    lib.write_atomic(lib.ZONE / 'polish-assets.json', b'{}\n')
    lib.CATALOG['status'] = 'prepared; gameplay acceptance tracked separately'
    packed = lib.ZONE / 'media-catalog.json.gz'
    if not packed.exists():
        lib.write_atomic(packed, gzip.compress(b'{}', mtime=0))
    finish()
