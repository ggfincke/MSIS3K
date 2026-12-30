# zones/hidden-palace/intake/intake_objects.py
# extract mapped poses for the guardian, theft and transporters

import s3k_assets as lib

MODULE = 'zones/hidden-palace/intake/intake_objects.py'
COMMON = 'General/Sprites'
HPZ = 'Levels/HPZ'
KNUX = f'{COMMON}/Knuckles'
EMERALD = f'{HPZ}/Misc Object Data/Map - Emerald Misc Art.asm'
CRANE = f'{COMMON}/Robotnik/Map - Robotnik Ship Crane.asm'
PAD = f'{COMMON}/Teleporter/Map - Teleporter.asm'
SHEETS = {
    'teleporter': (f'{COMMON}/Teleporter/Teleporter.kosm', PAD, 0, [10]),
    'beam': (f'{COMMON}/Teleporter/Teleporter.kosm', PAD, 3, range(1, 10)),
    'master': (f'{HPZ}/Nemesis Art/Emerald Misc Art.nem', EMERALD, 3, [11]),
    'stone': (f'{HPZ}/Nemesis Art/Gray Emerald.nem', EMERALD, 0, [30]),
    'spark': (f'{HPZ}/Nemesis Art/Emerald Misc Art.nem', EMERALD, 0, range(18, 24)),
    'ship': (f'{COMMON}/Robotnik/Ship.nem', f'{COMMON}/Robotnik/Map - Robotnik Ship.asm', 0, [10, 0, 1, 6, 7]),
    'crane': (f'{COMMON}/Robotnik/Robotnik Ship Crane.kosm', CRANE, 0, range(12)),
    'shard': (f'{HPZ}/Nemesis Art/Emerald Misc Art.nem', EMERALD, 2, range(24, 29)),
    'zap': (f'{COMMON}/Robotnik/Robotnik Ship Crane.kosm', CRANE, 0, range(18, 22)),
    'stars': (f'{HPZ}/KosinskiM Art/Knuckles Dizzy Stars.kosm',
              f'{HPZ}/Misc Object Data/Map - Knuckles Dizzy Stars.asm', 1, range(1, 6)),
    'gate': (f'{HPZ}/Tiles/Primary.kosm', 'Levels/LRZ/Misc Object Data/Map - Act 3 Platform.asm', 2, [6, 7]),
}
# map the three dplc banks into one guardian row, leaving the original mapping numbers intact within each bank
POSES = [
    ('Knuckles', 'Art/Knuckles', 0, [*range(1, 9), *range(0x56, 0x5E), *range(0x86, 0x8C), 0x8D,
                                    *range(0x96, 0x9D), 0xC0, 0xCA, 0xCB, 0xCC, 0xD6, *range(0xD8, 0xDF)]),
    ('HPZ Grab', 'Cutscene/HPZ Emerald Grab', 256, range(19)),
    ('SSZ Tired', 'Cutscene/SSZ Tired', 288, range(7)),
]


def _guardian(pals):
    line = lib.genesis_rgb(lib.source(f'{KNUX}/Cutscene/Pal.bin'))
    line = line[:18] + lib.genesis_rgb(bytes.fromhex('0088')) + line[21:]
    colours = [pals[0][:48] + line + pals[0][96:]]
    for name, art, base, wanted in POSES:
        folder = f'{KNUX}/Cutscene' if base else KNUX
        source = f'{KNUX}/{art}.unc'
        mapping = f'{folder}/Map - {name}.asm'
        dplc = f'{folder}/DPLC - {name}.asm'
        patterns = lib.dplc_frames(dplc, object_format=bool(base))
        frames, _ = lib.mapping_frames(mapping)
        raw = lib.source(source)
        for frame in wanted:
            tiles = lib.dplc_art(raw, patterns[frame], object_format=bool(base))
            lib.emit_object('guardian', base + frame, tiles, frames[frame], colours, 1, ('dry',),
                            sourceArt=source, sourceMapping=mapping, sourceFrame=frame, sourceDplc=dplc)


def _dust(pals):
    # sub_66236 reads the player-format tile counts for the seven windup frames
    folder = f'{COMMON}/Dash Dust'
    source = f'{folder}/Dash Dust.unc'
    mapping = f'{folder}/Map - Dash Dust.asm'
    dplc = f'{folder}/DPLC - Dash Dust.asm'
    raw = lib.source(source)
    patterns = lib.dplc_frames(dplc)
    frames, _ = lib.mapping_frames(mapping)
    for frame in range(10, 17):
        tiles = lib.dplc_art(raw, patterns[frame])
        lib.emit_object('dust', frame, tiles, frames[frame], pals, 0, ('dry',),
                        sourceArt=source, sourceMapping=mapping, sourceFrame=frame, sourceDplc=dplc)


def _colours(kind, pals):
    # refresh the two shared colours written at loc_455CC and loc_90700 before drawing either actor
    if kind in ('teleporter', 'beam'):
        pairs = lib.read_original(MODULE, 'TELEPORTER_PALETTE_PAIRS', tuple)
    elif kind == 'master':
        pairs = lib.read_original(MODULE, 'MASTER_PALETTE_PAIRS', tuple)
    else:
        return [pals]
    return [[pals[0][:147] + lib.genesis_rgb(bytes.fromhex(pair)) + pals[0][153:]] for pair in pairs]


def prepare(pals):
    common = [*lib.COMMON_SPECS.values(), ('boss-explosion', f'{COMMON}/Boss Explosion/Boss Explosion.nem',
                                           f'{COMMON}/Boss Explosion/Map - Boss Explosion.asm', 0, None)]
    gaps = lib.render_object_specs(common, pals, variants=('dry',))
    if gaps:
        raise ValueError(f'Unresolved HPZ common art: {gaps}')
    lib.CATALOG['objectIntakeGaps'] = gaps
    for kind, (source, mapping, line, wanted) in SHEETS.items():
        frames, _ = lib.mapping_frames(mapping)
        art = lib.decompress(source)[32 if kind == 'gate' else 0:]
        for cycle, colours in enumerate(_colours(kind, pals)):
            for frame in wanted:
                lib.emit_object(kind, frame + cycle * 10, art, frames[frame], colours, line, ('dry',),
                                sourceArt=source, sourceMapping=mapping, sourceFrame=frame)
    _guardian(pals)
    _dust(pals)
