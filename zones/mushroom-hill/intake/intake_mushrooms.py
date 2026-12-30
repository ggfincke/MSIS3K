# zones/mushroom-hill/intake/intake_mushrooms.py
# render mushroom caps, breakable walls, sloped platforms, parachutes and catapults from MHZ misc art

import re
import struct

import s3k_assets as lib

MODULE = 'zones/mushroom-hill/intake/intake_mushrooms.py'
LEVEL = lib.read_original(MODULE, 'LEVEL', str)
MISC = lib.read_original(MODULE, 'MISC', str)
SINE = lib.read_original(MODULE, 'SINE', str)
SFX = lib.read_original(MODULE, 'SFX', dict)
TRANSFORMATIONS = lib.read_original(MODULE, 'TRANSFORMATIONS', list)
ART = f'{LEVEL}/{MISC}'
POLISH = {}


def _signed_byte(value):
    return value - 256 if value >= 128 else value


def _signed_word(value):
    return value - 65536 if value >= 32768 else value


def _asm_values(text, label, size, count):
    data = []
    pattern = re.compile(rf'\s*dc\.{size}\s+([^;]+)')
    for line in text.split('\n' + label + ':', 1)[1].splitlines():
        match = pattern.match(line)
        if not match:
            stripped = line.strip()
            if not stripped or stripped.startswith(';'):
                continue
            break
        data.extend(lib.asm_number(token) for token in match[1].split(','))
    if len(data) != count:
        raise ValueError(f'{label} has {len(data)} values, expected {count}')
    return data


def _motion():
    source = lib.source('sonic3k.asm').decode()
    cap_anim_src = lib.source(f'{LEVEL}/Misc Object Data/Anim - Mushroom Cap.asm').decode()

    # MHZMushroomCap_Positions holds 54 signed (dx, dy) pairs: 44-tick period plus 10-pair light-cap wrap
    cap_raw = [_signed_byte(value) for value in _asm_values(source, 'MHZMushroomCap_Positions', 'b', 108)]
    pairs = [(cap_raw[i], cap_raw[i + 1]) for i in range(0, len(cap_raw), 2)]
    if pairs[:10] != pairs[44:54]:
        raise ValueError('MHZMushroomCap_Positions wraparound does not match its 44-tick period')

    # byte_3E1E1: delay byte (0), 23 frame bytes, then $FC/$FD terminators
    anim_raw = _asm_values(cap_anim_src, 'byte_3E1E1', 'b', 29)
    cap_anim = anim_raw[1:24]

    # word_21A7A (rightward) followed by word_21A9A (leftward), converted to y-up px/tick
    wall_raw = [
        *(_signed_word(value) for value in _asm_values(source, 'word_21A7A', 'w', 16)),
        *(_signed_word(value) for value in _asm_values(source, 'word_21A9A', 'w', 16)),
    ]
    wall_vx = [wall_raw[i] / 256 for i in range(0, len(wall_raw), 2)]
    wall_vy = [-wall_raw[i + 1] / 256 for i in range(0, len(wall_raw), 2)]

    return {
        'cap_dx': [dx for dx, _ in pairs[:44]],
        'cap_dy': [dy for _, dy in pairs[:44]],
        'cap_anim': cap_anim,
        'wall_vx': wall_vx,
        'wall_vy': wall_vy,
        'platform_slope': _asm_values(source, 'byte_3F42A', 'b', 32),
        'catapult_slope': _asm_values(source, 'byte_3FB50', 'b', 32),
        'chute_cells': [frame - 0xE4 for frame in _asm_values(source, 'RawAni_3F6EE', 'b', 16)],
        'sine': list(struct.unpack('>320h', lib.source(SINE))),
    }


def _emit_sounds():
    existing = {record['name'] for record in lib.CATALOG['sounds']}
    for ident, name in SFX.items():
        if name in existing:
            continue
        path = lib.SFX / f'S3K_{ident}.wav'
        lib.CATALOG['sounds'].append(lib.sound_record(name, path, path, {'soundTestId': ident}))
        existing.add(name)


def prepare(pals):
    art = lib.decompress(ART)
    act2 = lib.palettes(f'{LEVEL}/Palettes/2.bin')
    motion = _motion()

    def emit(kind, frame, mapping, pieces, offset, line, routine, *, source_frame, recolor=True, **metadata):
        image = lib.render_mapping(art[offset * 32:], pieces, line)
        info = dict(
            sourceArt=ART, sourceMapping=mapping, artTileOffset=offset,
            sourceFrame=source_frame, sourceRoutine='sonic3k.asm:' + routine, **metadata,
        )
        name = f'{kind}-{frame}'
        lib.emit_object_variants(name, *image[:3], pals, image[3], ('dry',), (), kind, frame, **info)
        if recolor:
            lib.emit_object_variants('h2-' + name, *image[:3], act2, image[3], ('dry',), (),
                                     kind, frame, act=2, **info)

    # mushroom caps: frames 0-3 dark-spotted ($22), frames 4-7 light-spotted ($52)
    cap_map = f'{LEVEL}/Misc Object Data/Map - Mushroom Cap.asm'
    cap_frames, _ = lib.mapping_frames(cap_map)
    for variant, offset in ((0, 0x22), (4, 0x52)):
        for index, pieces in enumerate(cap_frames):
            extra = {'mushroomMotion': motion} if variant == 0 and index == 0 else {}
            emit('mhz-mushroom-cap', variant + index, cap_map, pieces, offset, 2,
                 'Obj_MHZMushroomCap', source_frame=index, **extra)

    # knuckles-only breakable wall: intact frame 0 and 8 individual breakup pieces from frame 1
    wall_map = f'{LEVEL}/Misc Object Data/Map - Breakable Wall.asm'
    wall_frames, _ = lib.mapping_frames(wall_map)
    if len(wall_frames[1]) != 8:
        raise ValueError(f'{wall_map} frame 1 expects 8 pieces')
    emit('mhz-breakable-wall', 0, wall_map, wall_frames[0], 0x04, 2, 'Obj_BreakableWall', source_frame=0)
    for index, piece in enumerate(wall_frames[1]):
        emit('mhz-breakable-wall-piece', index, wall_map, [piece], 0x04, 2, 'Obj_BreakableWall', source_frame=1)

    # sloped mushroom platform (3 compression frames)
    plat_map = f'{LEVEL}/Misc Object Data/Map - Mushroom Platform.asm'
    plat_frames, _ = lib.mapping_frames(plat_map)
    for index, pieces in enumerate(plat_frames):
        emit('mhz-mushroom-platform', index, plat_map, pieces, 0x86, 2, 'Obj_MHZMushroomPlatform', source_frame=index)

    # mushroom parachute (1 frame)
    chute_map = f'{LEVEL}/Misc Object Data/Map - Mushroom Parachute.asm'
    chute_frames, _ = lib.mapping_frames(chute_map)
    emit('mhz-mushroom-parachute', 0, chute_map, chute_frames[0], 0x86, 2,
         'Obj_MHZMushroomParachute', source_frame=0)

    # mushroom catapult pad (frame 0 on line 2 at $86) and bouncing weight (frame 1 on line 1 at $D9)
    cat_map = f'{LEVEL}/Misc Object Data/Map - Mushroom Catapult.asm'
    cat_frames, _ = lib.mapping_frames(cat_map)
    emit('mhz-mushroom-catapult', 0, cat_map, cat_frames[0], 0x86, 2, 'Obj_MHZMushroomCatapult', source_frame=0)
    emit('mhz-mushroom-catapult-weight', 0, cat_map, cat_frames[1], 0xD9, 1,
         'Obj_MHZMushroomCatapult', source_frame=1, recolor=False)

    _emit_sounds()
