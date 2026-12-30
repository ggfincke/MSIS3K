# zones/doomsday/intake/intake.py
# decode the two moving hulls, scrolling sky and missile mappings from the lock-on checkout

import gzip
import json
from pathlib import Path

import s3k_assets as lib

MODULE = 'zones/doomsday/intake/intake.py'
HERE = Path(__file__).resolve().parent
OWNERS = [lib.PROJECT / 'tools/media/prepare-endings.py', HERE / 'intake_audio.py']
endings, audio = map(lib.load_module, OWNERS)
ROOT = lib.PROJECT / 'reference/doomsday/decoded/act1'
TRANSFORMATIONS = [
    'DDZ_ScreenEvent uses the foreground chunks as two moving boss hulls. Preserve their two tile priorities.',
    'Split the background at DDZ_BGDeformArray boundaries for independent horizontal scrolling.',
    'Use Map_DDZMissileAsteroid with the DDZ misc bank and the separate boss Master Emerald mapping.',
    *endings.TRANSFORMATIONS, *audio.TRANSFORMATIONS,
]


def _sky(chunks, grid, palette):
    width, height, pixels = lib.background_pixels(chunks, grid)
    edges = (*lib.read_original(MODULE, 'SKY_EDGES', tuple), height)
    for i, (start, end) in enumerate(zip(edges[:-1], edges[1:], strict=True)):
        lib.emit('background', f'ddz-sky-{i}', width, end - start, pixels[start * width:end * width],
                 palette, {'x': 0, 'y': 0}, transparent=False, wet=False, top=start)


def _world(art, palette):
    grid = json.loads((ROOT / 'layout.json').read_bytes())
    tiles = lib.tile_pixels(lib.decompress(art['tiles']['sources'][0]))
    chunks = lib.render_chunks(tiles, art['blocks']['sources'], art['chunks']['sources'])
    lib.cell_table(1, variants=['dry'])
    for chunk in sorted({n for row in grid['foreground']['rows'] for n in row}):
        for side, priority in enumerate(('low', 'high')):
            pixels = chunks[chunk][side]
            lib.emit_cell_pass('ddz-', pixels, [], [('dry', False, palette)],
                               lambda tick, data=pixels: data, chunk, priority)
    _sky(chunks, grid['background'], palette)


def _objects(pals):
    common = [lib.COMMON_SPECS[k] for k in ('ring', 'explosion')]
    common.extend([
        ('boss-explosion', 'General/Sprites/Boss Explosion/Boss Explosion.nem',
         'General/Sprites/Boss Explosion/Map - Boss Explosion.asm', 0, None),
        ('master-emerald', 'Levels/DEZ/KosinskiM Art/Final Boss Master Emerald.kosm',
         'Levels/DEZ/Misc Object Data/Map - Final Boss Master Emerald.asm', 3, None),
    ])
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs(common, pals, variants=('dry',))
    path = 'Levels/DDZ/KosinskiM Art/Misc Art.kosm'
    mapping = 'Levels/DDZ/Misc Object Data/Map - Missile Asteroid.asm'
    art = lib.decompress(path)
    for frame, pieces in enumerate(lib.mapping_frames(mapping)[0]):
        if not pieces or frame < 5:
            continue
        line = 1 if 38 <= frame <= 48 else 2
        kind = 'hull' if frame < 8 or 16 <= frame < 36 or frame >= 51 else 'ddz'
        lib.emit_object(kind, frame, art, pieces, pals, line, ('dry',),
                        sourceArt=path, sourceMapping=mapping, sourceFrame=frame)


def finish():
    lib.save_catalog()
    lib.provenance('The Doomsday Zone', TRANSFORMATIONS, OWNERS)
    lib.validate_catalog(owners=OWNERS)


def refresh():
    lib.refresh_records({})
    finish()


def main():
    level = json.loads((ROOT / 'level.json').read_bytes())
    if level['row'] != 24 or level['commit'] != lib.COMMIT:
        raise ValueError('Doomsday requires the pinned lock-on row 24')
    pals = lib.palettes(level['palette']['source'])
    lib.CATALOG['objectRoles'] = {}
    _world(level['art'], pals[0])
    _objects(pals)
    endings.prepare_endings(lib)
    audio.prepare(pals)
    lib.write_atomic(lib.ZONE / 'polish-assets.json', b'{}\n')
    lib.CATALOG['status'] = 'prepared; gameplay acceptance tracked separately'
    packed = lib.ZONE / 'media-catalog.json.gz'
    if not packed.exists():
        lib.write_atomic(packed, gzip.compress(b'{}', mtime=0))
    finish()
