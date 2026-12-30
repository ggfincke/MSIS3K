# zones/mushroom-hill/intake/intake.py
# prepare mushroom hill's world and generic objects, then each object group's own art and the audio

import gzip
import json
from pathlib import Path

import s3k_assets as lib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# one intake per part, each exposing prepare(pals) and TRANSFORMATIONS; the catalog keeps this order
SCAFFOLD = ['intake_world.py', 'intake_objects.py']
UNITS = ['intake_mushrooms.py', 'intake_vines.py', 'intake_badniks.py', 'intake_story.py', 'intake_miniboss.py',
         'intake_end_boss.py', 'intake_audio.py']
OWNERS = [HERE / name for name in [*SCAFFOLD, *UNITS]]
world, objects, *units = map(lib.load_module, OWNERS)
shot_background = world.shot_background
LEVEL_PALETTE = lib.read_original('zones/mushroom-hill/intake/intake.py', 'LEVEL_PALETTE', str)
TRANSFORMATIONS = [
    'Kosinski, moduled Kosinski, and Nemesis decoded from original binary game assets with project-local dependency-free '
    'Python.',
    'Generic objects render on Pal_MHZ1; the still sprites read ArtNem_MHZMisc at ArtTile_MHZMisc; the giant ring '
    'through its DPLCs; PLC_Animals_MHZ\'s squirrel on Map_Animals2 and chicken on Map_Animals1.',
    'Every object image showing a colour of palette lines 3 or 4 has a twin per season that changes it: Pal_MHZ1, '
    'Pal_MHZ2 and Pal_MHZ2Gold, as MHZ2_ScreenInit and loc_550C4 load them.',
]


def _merge_section(section, merged, value):
    """Add one part's records or named entries to a polish section, refusing a name two parts own."""
    if isinstance(value, dict):
        held = merged.setdefault(section, {})
        clash = held.keys() & value.keys()
        held.update(value)
    else:
        held = merged.setdefault(section, [])
        named = {record['name'] for record in held if isinstance(record, dict) and 'name' in record}
        clash = named & {record['name'] for record in value if isinstance(record, dict) and 'name' in record}
        held.extend(value)
    if clash:
        raise ValueError(f'two Mushroom Hill intakes own the {section} entries {sorted(clash)}')


# the player poses a unit prepares sit in its optional POLISH, sections as engine/zone_entry.py reads them
def write_polish():
    polish = {}
    for part in [world, objects, *units]:
        for section, value in getattr(part, 'POLISH', {}).items():
            _merge_section(section, polish, value)
    lib.write_atomic(ROOT / 'polish-assets.json', (json.dumps(polish, indent=2) + '\n').encode())


def finish():
    lib.save_catalog()
    texts = [text for part in [world, *units] for text in part.TRANSFORMATIONS]
    lib.provenance('Mushroom Hill Zone Acts 1 and 2', [*TRANSFORMATIONS, *texts], OWNERS)
    lib.validate_catalog(owners=OWNERS)


def refresh():
    lib.refresh_records({})
    audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
    audio.add_effects({'9F': 'super-transform'})
    finish()


def empty_act2():
    return {'terrain': [], 'objects': [], 'background': [], 'sounds': [], 'animations': {}, 'objectRoles': {}}


def main():
    lib.CATALOG['act2'], lib.CATALOG['objectRoles'] = empty_act2(), {}
    # line 0 is sonic's, lines 1-3 act 1's level palette; both acts are dry
    pals = lib.palettes(LEVEL_PALETTE)
    for part in [world, objects, *units]:
        part.prepare(pals)
    # * last of the art, so it reaches every unit's objects
    objects.seasons()
    if {shot['act'] for shot in lib.CATALOG.get('menuShots', [])} != {1, 2}:
        raise ValueError('intake_world.py prepares a menu shot for each act')
    write_polish()
    lib.CATALOG['status'] = 'prepared; gameplay acceptance tracked separately'
    # the shared writer chooses its codec from the existing catalogue suffix
    if not (ROOT / 'media-catalog.json.gz').exists():
        lib.write_atomic(ROOT / 'media-catalog.json.gz', gzip.compress(b'{}', mtime=0))
    finish()
    print(json.dumps({**lib.PASS_STATS, 'seasonKinds': lib.CATALOG['seasonKinds'], 'seasonGaps': lib.CATALOG['seasonGaps']}))
