# zones/launch-base/intake/intake_badniks.py
# draw the launch base badniks and their children from the lock-on mappings

import s3k_assets as lib

STATIC_ART = lib.read_original('zones/launch-base/intake/intake_badniks.py', 'STATIC_ART', tuple)
FLYBOT = lib.read_original('zones/launch-base/intake/intake_badniks.py', 'FLYBOT', str)
POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_badniks.py', 'TRANSFORMATIONS', list)


def prepare(pals):
    for kind, name, attributes in STATIC_ART:
        folder = f'General/Sprites/{name}'
        source = f'{folder}/{name}.kosm'
        mapping = f'{folder}/Map - {name}.asm'
        art = lib.decompress(source)
        frames, _ = lib.mapping_frames(mapping)
        for frame, pieces in enumerate(frames):
            routine = attributes
            palette = 1
            if kind == 'snale-blaster' and frame == 9:
                palette, routine = 0, 'ObjDat3_8C27E'
            if kind == 'corkey' and frame >= 4:
                palette, routine = 0, 'word_8C906'
            lib.emit_object(kind, frame, art, pieces, pals, palette, sourceArt=source, sourceMapping=mapping,
                            sourceFrame=frame, sourceRoutine=f'sonic3k.asm:PLCKosM_LBZ / {routine}')

    source = f'{FLYBOT}/Flybot767.unc'
    mapping = f'{FLYBOT}/Map - Flybot767.asm'
    dplc = f'{FLYBOT}/DPLC - Flybot767.asm'
    art = lib.source(source)
    frames, _ = lib.mapping_frames(mapping)
    loads = lib.dplc_frames(dplc, object_format=True)
    for frame, (pieces, load) in enumerate(zip(frames, loads, strict=True)):
        tiles = lib.dplc_art(art, load, object_format=True)
        lib.emit_object('flybot767', frame, tiles, pieces, pals, 1, sourceArt=source, sourceMapping=mapping,
                        sourceDplc=dplc, sourceFrame=frame, sourceRoutine='sonic3k.asm:ObjSlot_Flybot767 / Perform_DPLC')
    for code, name in (('86', 'lbz-alarm-sound'), ('5E', 'lbz-corkey-laser')):
        sound = lib.SFX / f'S3K_{code}.wav'
        lib.CATALOG['sounds'].append(lib.sound_record(name, sound, sound, {'soundTestId': code}))
