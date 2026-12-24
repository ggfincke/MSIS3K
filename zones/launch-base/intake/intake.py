# zones/launch-base/intake/intake.py
# prepare launch base's terrain, background, generic objects and act music, then each object group's own art

import gzip
import json
from pathlib import Path

import s3k_assets as lib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# the shared passes, then one intake per object group (each exposes prepare(pals) and TRANSFORMATIONS)
SCAFFOLD = ['intake_world.py', 'intake_background.py', 'intake_objects.py', 'intake_terrain_story.py',
            'intake_tower_palette.py']
UNITS = ['intake_launch.py', 'intake_badniks.py', 'intake_platforms.py', 'intake_elevators.py', 'intake_transport.py',
         'intake_breakables.py', 'intake_grapples.py', 'intake_hazards.py', 'intake_act1_story.py', 'intake_miniboss.py', 'intake_water.py',
         'intake_end_boss.py', 'intake_death_egg.py', 'intake_final_boss.py', 'intake_tower_cutscene.py']
OWNERS = [HERE / name for name in [*SCAFFOLD, 'intake_riders.py', *UNITS]]
world, background, objects, terrain_story, tower_palette, riders, *units = map(lib.load_module, OWNERS)
units.append(riders)
lib.MUSIC_ROM = lib.PROJECT / 'reference/launch-base/music-rom'
# sound test id -> the port's own name for it
SFX = lib.read_original('zones/launch-base/intake/intake.py', 'SFX', dict)
# each act's song plays its intro once (the driver starts at the song head), then loops its pass
MUSIC = {1: ['launch-base-act1-intro', 'launch-base-act1'], 2: ['launch-base-act2-intro', 'launch-base-act2']}
TRANSFORMATIONS = [
    'Kosinski, moduled Kosinski, and Nemesis decoded from original binary game assets with project-local dependency-free Python.',
    '8x8 4bpp tiles assembled into original 16x16 blocks and 128x128 chunks; flips, palette lines and priority preserved. '
    'Each chunk pass is cut into 32x32 cells; the moving belts at $160 (16 frames every 4 ticks), AniPLC_LBZ1 at $365 '
    '(act 1), AniPLC_LBZSpec / AniPLC_LBZ2 at $170 and $175, and AnPal_LBZ\'s 3-phase cycle of entries 40-42 are each '
    'a bank; a cell several banks change is a base plus patches, proven against the whole render for every tick of the '
    'banks\' common period.',
    'The base background bands also supply the menu captures. Their source tiles are cut into 512 px '
    'strips per band; the camera-keyed background tiles (act 1 $350-$364, act 2 $2E3-$2E4) give a strip one image per '
    'phase where they show.',
    'Act 1 tower strips preserve both foreground priorities on the ten 16 px scroll columns. '
    'Knuckles uses the six background chunk substitutions from LBZ1_BackgroundInit.',
    'The tower palette replaces line 1 of dry foreground cells, tower strips and object art at its original indices.',
    'Generic objects render on Pal_LBZ1 dry and Pal_LBZ_Water wet; the still sprites read ArtNem_LBZMisc at '
    'ArtTile_LBZMisc; the giant ring through its DPLCs; PLC_Animals_LBZ\'s squirrel and chicken.',
    'Music: the lock-on ROM render (reference/launch-base/music-rom), mus_LBZ1 and mus_LBZ2 each as a 481-tick intro '
    'and a 2784-tick loop pass cut at the driver\'s loop points.',
]


def prepare_audio():
    for ident, name in SFX.items():
        path = lib.SFX / f'S3K_{ident}.wav'
        lib.CATALOG['sounds'].append(lib.sound_record(name, path, path, {'soundTestId': ident}))
    for act, names in MUSIC.items():
        group = lib.CATALOG if act == 1 else lib.CATALOG['act2']
        for name in names:
            group['sounds'].append(lib.rom_music_record(name, ROOT / 'assets/sounds' / f'{name}.wav'))


# the menu shot's background: each band's x and the plane's y at the start camera, as the act's deform reads them
def shot_background(act, width, height, plane):
    bands = (lib.CATALOG if act == 1 else lib.CATALOG['act2'])['backgroundBands']['bands']
    plane_width, plane_height = width, height

    def colour(x, y, left, top):
        bg_top = top // 16 if act == 1 else (27 * (top - 0x5F0)) // 64 + 0x2C0
        by = min(max(bg_top + y, 0), plane_height - 1)
        band = next(band for band in bands if band['top'] <= by < band['top'] + band['height'])
        bx = (left * band['speedNumerator'] // band['speedDenominator'] + band['offset'] + x) % plane_width
        return plane[by * plane_width + bx]

    return colour


# named poses and their costume records can come from several units in the same intake
def write_polish():
    polish = riders.merge_polish(getattr(unit, 'POLISH', {}) for unit in units)
    lib.write_atomic(ROOT / 'polish-assets.json', (json.dumps(polish, indent=2) + '\n').encode())


def finish():
    owners = [*OWNERS, ROOT / 'world/water_palette.py']
    lib.save_catalog()
    lib.provenance('Launch Base Zone Acts 1 and 2',
                   [*TRANSFORMATIONS, *(text for unit in units for text in unit.TRANSFORMATIONS)], owners)
    lib.validate_catalog(owners=owners)


def refresh():
    lib.refresh_records({})
    finish()


def main():
    lib.CATALOG['act2'] = {'terrain': [], 'objects': [], 'background': [], 'sounds': [], 'animations': {},
                           'objectRoles': {}}
    # line 0 is sonic's, lines 1-3 act 1's level palette, and the water palette the wet twin of every object
    pals = lib.palettes(world.level_palette(1), world.WATER_PALETTE)
    for act in (1, 2):
        act_pals = lib.palettes(world.level_palette(act), world.WATER_PALETTE)
        renders = world.prepare_terrain(act, act_pals)
        width, height, plane = background.prepare(act, renders, act_pals)
        if act == 1:
            terrain_story.prepare_columns(world, world.dry_palette(act, act_pals))
        world.menu_shot(act, renders, shot_background(act, width, height, plane), act_pals[0])
    objects.prepare(pals)
    for unit in units:
        unit.prepare(pals)
    tower_palette.prepare()
    prepare_audio()
    write_polish()
    lib.CATALOG['objectRoles'] = {}
    lib.CATALOG['status'] = 'prepared; gameplay acceptance tracked separately'
    # the shared writer chooses its codec from the existing catalogue suffix
    if not (ROOT / 'media-catalog.json.gz').exists():
        lib.write_atomic(ROOT / 'media-catalog.json.gz', gzip.compress(b'{}', mtime=0))
    finish()
    print(json.dumps(dict(lib.PASS_STATS)))
