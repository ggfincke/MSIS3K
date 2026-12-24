# zones/launch-base/intake/intake_breakables.py
# render the intact launch base platforms and each native breakup mapping with its original pivot

import s3k_assets as lib

LEVEL = lib.read_original('zones/launch-base/intake/intake_breakables.py', 'LEVEL', str)
TILES = f'{LEVEL}/Tiles/Primary.kosm'
WALL_ART = f'{LEVEL}/Nemesis Art/Act 2 Misc Art.nem'
WATER = f'{LEVEL}/Palettes/Act 2 Water.bin'
POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_breakables.py', 'TRANSFORMATIONS', list)
# the two collapse forms share row kinds, so the ledge's intact and piece frames follow the bridge's
MAPPINGS = lib.read_original('zones/launch-base/intake/intake_breakables.py', 'MAPPINGS', tuple)


def prepare(pals):
    terrain = lib.decompress(TILES)[32:]
    wall_art = lib.decompress(WALL_ART)
    act2 = lib.palettes(f'{LEVEL}/Palettes/2.bin', WATER)
    for kind, name, routine, intact, groups in MAPPINGS:
        wall = kind == 'breakable-wall'
        mapping = f'{LEVEL}/Misc Object Data/Map - {name}.asm'
        frames, _ = lib.mapping_frames(mapping)
        records = [(kind, intact, 0, frames[0])]
        for source_frame, first, count in groups:
            if len(frames[source_frame]) != count:
                raise ValueError(f'{mapping} frame {source_frame} expects {count} pieces')
            records.extend((kind + '-piece', first + i, source_frame, [part])
                           for i, part in enumerate(frames[source_frame]))
        for art_kind, frame, source_frame, pieces in records:
            image = lib.render_mapping(wall_art if wall else terrain, pieces, 1 if wall else 2)
            for act in ((2,) if wall else (1, 2)):
                prefix = 'h2-' if act == 2 else ''
                lib.emit_object_variants(f'{prefix}{art_kind}-{frame}', *image[:3], pals if act == 1 else act2,
                                         image[3], ('dry',) if act == 1 else ('dry', 'wet'), (), art_kind, frame,
                                         act=act, sourceRoutine=f'sonic3k.asm:{routine}', sourceMapping=mapping,
                                         sourceFrame=source_frame, sourceArt=WALL_ART if wall else TILES,
                                         artTileOffset=0 if wall else 1)
