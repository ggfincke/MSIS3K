# zones/launch-base/intake/intake_grapples.py
# draw the trolley, links, grip and telescoping chain from the launch base plcs

import s3k_assets as lib

LEVEL = lib.read_original('zones/launch-base/intake/intake_grapples.py', 'LEVEL', str)
COMMON = f'{LEVEL}/Nemesis Art/Misc Art.nem'
ACT_TWO = f'{LEVEL}/Nemesis Art/Act 2 Misc Art.nem'
RIDE_MAP = f'{LEVEL}/Misc Object Data/Map - Ride Grapple.asm'
LOWER_MAP = f'{LEVEL}/Misc Object Data/Map - Lowering Grapple.asm'
POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_grapples.py', 'TRANSFORMATIONS', list)


def prepare(pals):
    common = lib.decompress(COMMON)
    ride, _ = lib.mapping_frames(RIDE_MAP)
    for frame, kind in enumerate(('ride-grapple', 'grapple-link', 'grapple-handle')):
        lib.emit_object(kind, 0, common[0x70 * 32:], ride[frame], pals, 1, sourceArt=COMMON,
                        sourceMapping=RIDE_MAP, artTileOffset=0x70, sourceFrame=frame,
                        sourceRoutine='sonic3k.asm:Obj_LBZRideGrapple')

    # plc_24 loads the two banks at $2ea and $3c3; the mapping crosses the gap between them
    lower, _ = lib.mapping_frames(LOWER_MAP)
    bank = lib.decompress(ACT_TWO)
    art = bank.ljust((0x3C3 - 0x2EA) * 32, b'\0') + common
    act_pals = lib.palettes(f'{LEVEL}/Palettes/2.bin', f'{LEVEL}/Palettes/Act 2 Water.bin')
    # only the two bar pieces carry the foreground bit; their geometry is shared by every extension
    grips = [[piece for piece in frame if piece[2] & 0x80] for frame in lower]
    if not grips[0] or any(grip != grips[0] for grip in grips):
        raise ValueError('lowering grapple grip changed across source frames')
    width, height, pixels, pivot = lib.render_mapping(art, grips[0], 2)
    # center this row on the physical bar so screen culling and the water palette follow the grip
    pivot = {**pivot, 'y': pivot['y'] + 112}
    lib.emit_object_variants('h2-lowering-grip-0', width, height, pixels, act_pals, pivot,
                             ('dry', 'wet'), (), 'lowering-grip', 0, act=2, sourceArt=ACT_TWO, sharedArt=COMMON,
                             sharedArtTileOffset=0xD9, sourceMapping=LOWER_MAP, sourceFrame=0, priorityPieces=True)
    for frame, pieces in enumerate(lower):
        chain = [piece for piece in pieces if not piece[2] & 0x80]
        width, height, pixels, pivot = lib.render_mapping(art, chain, 2)
        lib.emit_object_variants(f'h2-lowering-grapple-{frame}', width, height, pixels, act_pals, pivot,
                                 ('dry', 'wet'), (), 'lowering-grapple', frame, act=2, sourceArt=ACT_TWO,
                                 sharedArt=COMMON, sharedArtTileOffset=0xD9, sourceMapping=LOWER_MAP,
                                 sourceFrame=frame, sourceRoutine='sonic3k.asm:Obj_LBZLoweringGrapple')
