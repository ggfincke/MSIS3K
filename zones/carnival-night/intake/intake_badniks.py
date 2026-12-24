# zones/carnival-night/intake/intake_badniks.py
# carnival night's badnik art: clamer & its shot, sparkle w/ its y-flipped body, batbot & its light, dry and wet

import s3k_assets as lib

COMMON = lib.read_original('zones/carnival-night/intake/intake_badniks.py', 'COMMON', str)
CLAMER_ART, CLAMER_MAP, CLAMER_DPLC = f'{COMMON}/Clamer/Clamer.unc', f'{COMMON}/Clamer/Map - Clamer.asm', f'{COMMON}/Clamer/DPLC - Clamer.asm'
# PLCKosM_CNZ loads the shot at ArtTile_Clamer+$70, the art_tile ObjDat3_8913C gives frame 9
CLAMER_SHOT = f'{COMMON}/Clamer/Clamer Shot.kosm'
# (kind, art, mapping, frames) of the two moduled-kosinski badniks (PLCKosM_CNZ)
SPECS = [
    ('sparkle', f'{COMMON}/Sparkle/Sparkle.kosm', f'{COMMON}/Sparkle/Map - Sparkle.asm', range(8), 'Obj_Sparkle / ObjDat_Sparkle / word_89346 / word_8934C'),
    ('batbot', f'{COMMON}/Batbot/Batbot.kosm', f'{COMMON}/Batbot/Map - Batbot.asm', range(7), 'Obj_Batbot / ObjDat_Batbot / word_89460 / word_89466'),
]
# loc_89212 toggles the sparkle's render_flags bit 1 on each jump across its gap, so its body frames 0 & 1 also draw
# y-flipped; the flipped twin of frame f is frame f + SPARKLE_FLIPPED
SPARKLE_FLIPPED = lib.read_original('zones/carnival-night/intake/intake_badniks.py', 'SPARKLE_FLIPPED', int)
EXCLUDED_FRAMES = lib.read_original('zones/carnival-night/intake/intake_badniks.py', 'EXCLUDED_FRAMES', list)


# every frame on palette line 1 (make_art_tile(ArtTile_*,1,1); the children & the shot keep their parent's line)
def prepare(pals):
    art, (mappings, _), loads = lib.source(CLAMER_ART), lib.mapping_frames(CLAMER_MAP), lib.dplc_frames(CLAMER_DPLC, object_format=True)
    shot = lib.decompress(CLAMER_SHOT)
    for frame in [*range(9), 10]:
        lib.emit_object('clamer', frame, lib.dplc_art(art, loads[frame], object_format=True), mappings[frame], pals, 1, sourceArt=CLAMER_ART, sourceMapping=CLAMER_MAP, sourceDplc=CLAMER_DPLC, sourceRoutine='sonic3k.asm:Obj_Clamer / ObjSlot_Clamer / PLCPtr_Clamer')
    lib.emit_object('clamer', 9, shot, mappings[9], pals, 1, sourceArt=CLAMER_SHOT, sourceMapping=CLAMER_MAP, sourceRoutine='sonic3k.asm:loc_89064 / ChildObjDat_89150 / ObjDat3_8913C')
    for kind, art_source, mapping_source, frames, routine in SPECS:
        art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
        for frame in frames:
            lib.emit_object(kind, frame, art, mappings[frame], pals, 1, sourceArt=art_source, sourceMapping=mapping_source, sourceRoutine='sonic3k.asm:' + routine)
        if kind == 'sparkle':
            for frame in [0, 1]:
                width, height, pixels, pivot = lib.render_mapping(art, mappings[frame], 1)
                # Render_Sprites mirrors each piece about y 0 (y -> -y - height), so the whole frame flips about its pivot
                flipped = b''.join(pixels[(height - 1 - y) * width:(height - y) * width] for y in range(height))
                lib.emit_object_variants(f'sparkle-{frame + SPARKLE_FLIPPED}', width, height, flipped, pals, {'x': pivot['x'], 'y': height - pivot['y']}, ('dry', 'wet'), (), 'sparkle', frame + SPARKLE_FLIPPED, sourceArt=art_source, sourceMapping=mapping_source, sourceFrame=frame, flipY=True, sourceRoutine='sonic3k.asm:loc_89212 (render_flags bit 1)')
    lib.CATALOG.setdefault('excludedMappingFrames', []).extend(EXCLUDED_FRAMES)
