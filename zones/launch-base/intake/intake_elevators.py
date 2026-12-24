# zones/launch-base/intake/intake_elevators.py
# render the cup, pole and tube parts from their original nemesis art and mappings

import s3k_assets as lib

LEVEL = 'Levels/LBZ'
CUP = 'Cup Elevator'
TUBE = 'Tube Elevator'
POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_elevators.py', 'TRANSFORMATIONS', list)
CUP_PARTS = lib.read_original('zones/launch-base/intake/intake_elevators.py', 'CUP_PARTS', dict)


def prepare(pals):
    groups = [
        (CUP, 'Misc Art', 0x4A, 2, CUP_PARTS),
        (TUBE, 'Tube Transport', 0, 1, {'tube-elevator': range(6), 'tube-interior': [6]}),
    ]
    for label, art_name, offset, line, parts in groups:
        source = f'{LEVEL}/Nemesis Art/{art_name}.nem'
        mapping = f'{LEVEL}/Misc Object Data/Map - {label}.asm'
        art = lib.decompress(source)[32 * offset:]
        frames, _ = lib.mapping_frames(mapping)
        for kind, indices in parts.items():
            for frame, index in enumerate(indices):
                lib.emit_object(kind, frame, art, frames[index], pals, line,
                                variants=('dry', 'wet') if label == CUP else ('dry',),
                                sourceArt=source, artTileOffset=offset, sourceMapping=mapping, sourceFrame=index)

    rip = lib.SFX / 'S3K_72.wav'
    if not any(sound['name'] == 'hoverpad' for sound in lib.CATALOG['sounds']):
        lib.CATALOG['sounds'].append(lib.sound_record('hoverpad', rip, rip, {'soundTestId': '72'}))
