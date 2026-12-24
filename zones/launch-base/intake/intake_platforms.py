# zones/launch-base/intake/intake_platforms.py
# render deck, switch, bridge and pillar mappings from the act's original tile banks

from typing import NamedTuple

import s3k_assets as lib

POLISH = {}
LEVEL = lib.read_original('zones/launch-base/intake/intake_platforms.py', 'LEVEL', str)
MISC = lib.read_original('zones/launch-base/intake/intake_platforms.py', 'MISC', str)
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_platforms.py', 'TRANSFORMATIONS', list)


class Mapping(NamedTuple):
    kind: str
    source_label: str
    mapping: str
    art: str
    first_tile: int
    act1_frames: tuple[int, ...]
    act2_frames: tuple[int, ...]


MAPPINGS = (
    Mapping('moving-platform', 'Obj_LBZMovingPlatform', 'Moving Platform', MISC, 0, (0, 1), (0,)),
    Mapping('exploding-trigger', 'Obj_LBZExplodingTrigger', 'Exploding Trigger', MISC, 0x70, (0,), (0,)),
    Mapping('trigger-bridge-leaf', 'Obj_LBZTriggerBridge', 'Trigger Bridge', MISC, 0, tuple(range(24)), tuple(range(24))),
    Mapping('smashing-pillar', 'Obj_MGZLBZSmashingPillar', 'Smashing Spikes', 'Nemesis Art/Tube Transport.nem', 0, (0,), ()),
    Mapping('knux-pillar', 'Obj_LBZKnuxPillar', 'Knuckles Pillar', 'Tiles/Act 2 Death Egg 2.kosm', 0, (), (1,)),
)


def prepare(pals):
    sound = lib.SFX / 'S3K_96.wav'
    lib.CATALOG['sounds'].append(lib.sound_record('mecha-land', sound, sound, {'soundTestId': '96'}))
    act2_pals = lib.palettes(f'{LEVEL}/Palettes/2.bin', f'{LEVEL}/Palettes/Act 2 Water.bin')
    for spec in MAPPINGS:
        mapping = f'{LEVEL}/Misc Object Data/Map - {spec.mapping}.asm'
        art_path = f'{LEVEL}/{spec.art}'
        frames, _ = lib.mapping_frames(mapping)
        art = lib.decompress(art_path)[32 * spec.first_tile:]
        for act, selected in ((1, spec.act1_frames), (2, spec.act2_frames)):
            for frame in selected:
                width, height, pixels, pivot = lib.render_mapping(art, frames[frame], 2)
                name = ('' if act == 1 else 'h2-') + f'{spec.kind}-{frame}'
                lib.emit_object_variants(name, width, height, pixels, pals if act == 1 else act2_pals,
                                         pivot, ('dry',) if act == 1 else ('dry', 'wet'), (),
                                         spec.kind, frame, act=act, sourceArt=art_path, sourceMapping=mapping,
                                         artTileOffset=spec.first_tile, sourceRoutine=f'sonic3k.asm:{spec.source_label}')
