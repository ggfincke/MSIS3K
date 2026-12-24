# zones/launch-base/intake/intake_objects.py
# draw launch base's engine-generic objects: the common kinds, giant ring, still sprites and freed animals

import s3k_assets as lib

LEVEL = lib.read_original('zones/launch-base/intake/intake_objects.py', 'LEVEL', str)
COMMON = lib.read_original('zones/launch-base/intake/intake_objects.py', 'COMMON', str)
# ArtNem_LBZMisc at ArtTile_LBZMisc ($3C3, PLC_22_23 / PLC_24); four of Obj_StillSprite's word_2B31A rows read it at
# these tile offsets and palette lines, w/ the lock-on's Map_StillSprites
MISC_ART = f'{LEVEL}/Nemesis Art/Misc Art.nem'
STILL_MAPPING = lib.read_original('zones/launch-base/intake/intake_objects.py', 'STILL_MAPPING', str)
STILL_FRAMES = lib.read_original('zones/launch-base/intake/intake_objects.py', 'STILL_FRAMES', dict)
GIANT_RING = lib.read_original('zones/launch-base/intake/intake_objects.py', 'GIANT_RING', list)


def still_sprites(pals):
    art = lib.decompress(MISC_ART)
    frames, _ = lib.mapping_frames(STILL_MAPPING)
    for frame, (offset, line) in STILL_FRAMES.items():
        lib.emit_object('still-sprite', frame, art[offset * 32:], frames[frame], pals, line, sourceArt=MISC_ART,
                        sourceMapping=STILL_MAPPING, artTileOffset=offset,
                        sourceRoutine='sonic3k.asm:Obj_StillSprite / word_2B31A')


def giant_ring(pals):
    for kind, art_path, mapping_path, dplc_path in GIANT_RING:
        art_source, mapping_source, dplc_source = (f'{COMMON}/{path}' for path in (art_path, mapping_path, dplc_path))
        art, (frames, _) = lib.source(art_source), lib.mapping_frames(mapping_source)
        loads = lib.dplc_frames(dplc_source, object_format=True)
        for frame, pieces in enumerate(frames):
            if pieces:
                lib.emit_object(kind, frame, lib.dplc_art(art, loads[frame], object_format=True), pieces, pals, 1,
                                sourceArt=art_source, sourceMapping=mapping_source, sourceDplc=dplc_source)


def prepare(pals):
    kinds = ['ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes']
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs([lib.COMMON_SPECS[kind] for kind in kinds], pals)
    giant_ring(pals)
    still_sprites(pals)
    # PLC_Animals_LBZ: the squirrel at ArtTile_Animals1 and the chicken at ArtTile_Animals2, byte_2C7BA's types 5 and 1
    excluded = lib.emit_animals([('Squirrel', 'Map - Animals 1.asm'), ('Chicken', 'Map - Animals 1.asm')], pals,
                                ('dry', 'wet'), 'sonic3k.asm:PLC_Animals_LBZ / byte_2C7BA / Obj_Animal')
    lib.CATALOG.setdefault('excludedMappingFrames', []).append(excluded)
