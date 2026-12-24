# zones/launch-base/intake/intake_hazards.py
# rip the flame nozzle, its jet and the two separately drawn gate laser pieces

import s3k_assets as lib

LEVEL = lib.read_original('zones/launch-base/intake/intake_hazards.py', 'LEVEL', str)
MISC = f'{LEVEL}/Nemesis Art/Misc Art.nem'
GATE_ART = f'{LEVEL}/Nemesis Art/Act 2 Misc Art.nem'
FLAME_MAP = f'{LEVEL}/Misc Object Data/Map - Flame Thrower.asm'
GATE_MAP = f'{LEVEL}/Misc Object Data/Map - Gate Laser.asm'
POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_hazards.py', 'TRANSFORMATIONS', list)


def _emit(kind, frame, image, pals, *, act, metadata):
    width, height, pixels, pivot = image
    prefix = 'h2-' if act == 2 else ''
    variants = ('dry', 'wet') if act == 2 else ('dry',)
    lib.emit_object_variants(f'{prefix}{kind}-{frame}', width, height, pixels, pals, pivot, variants, (),
                             kind, frame, act=act, paletteLine=2, **metadata)


def prepare(pals):
    act2 = lib.palettes(f'{LEVEL}/Palettes/2.bin', f'{LEVEL}/Palettes/Act 2 Water.bin')
    art = bytes(0x17 * 32) + lib.decompress(MISC)
    frames, _ = lib.mapping_frames(FLAME_MAP)
    for frame, pieces in enumerate(frames):
        kind = 'flame-thrower' if frame == 0 else 'flame-jet'
        image = lib.render_mapping(art, pieces, 2)
        meta = dict(sourceArt=MISC, sourceMapping=FLAME_MAP, sourceFrame=frame, artTileOffset=-0x17,
                    sourceRoutine='sonic3k.asm:Obj_LBZFlameThrower / Obj_AutoSpin460')
        for act, palettes in enumerate((pals, act2), 1):
            _emit(kind, frame, image, palettes, act=act, metadata=meta)

    art = lib.decompress(GATE_ART)
    frames, _ = lib.mapping_frames(GATE_MAP)
    for frame, kind in ((1, 'gate-laser-rear'), (2, 'gate-laser-front')):
        image = lib.render_mapping(art, frames[frame], 2)
        w, h, pixels, pivot = image
        meta = dict(sourceArt=GATE_ART, sourceMapping=GATE_MAP, sourceFrame=frame,
                    sourceRoutine='sonic3k.asm:sub_293D0 / loc_29416 / loc_2941C')
        _emit(kind, 0, image, act2, act=2, metadata=meta)
        mirrored = (w, h, lib.flip(pixels, w, h, False, True), {'x': pivot['x'], 'y': h - pivot['y']})
        _emit(kind, 1, mirrored, act2, act=2, metadata={**meta, 'verticalFlip': True})
    sound = lib.SFX / 'S3K_A8.wav'
    lib.CATALOG['act2']['sounds'].append(lib.sound_record('energy-zap', sound, sound, {'soundTestId': 'A8'}))
