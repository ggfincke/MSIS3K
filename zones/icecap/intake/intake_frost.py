# zones/icecap/intake/intake_frost.py
# prepare the growing frost cloud from the icecap boss's mapped emission frames

import s3k_assets as lib

ART = 'Levels/ICZ/Nemesis Art/End Boss.nem'
MAPPING = 'Levels/ICZ/Misc Object Data/Map - End Boss.asm'
PALETTE = 'Levels/ICZ/Palettes/End Boss.bin'
EMISSION_FRAMES = lib.read_original('zones/icecap/intake/intake_frost.py', 'EMISSION_FRAMES', tuple)


def prepare(palettes):
    art = lib.decompress(ART)
    frames, _ = lib.mapping_frames(MAPPING)
    dry = bytearray(palettes[0])
    dry[48:96] = lib.genesis_rgb(lib.source(PALETTE))
    for frame, source_frame in enumerate(EMISSION_FRAMES):
        lib.emit_object('frost-plume', frame, art, frames[source_frame], (bytes(dry), palettes[1]), 1,
                        sourceArt=ART, sourceMapping=MAPPING, sourceFrame=source_frame, sourcePalette=PALETTE)
