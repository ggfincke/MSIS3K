# zones/mushroom-hill/intake/intake_end_boss.py
# decode the weather machine, chase, rescue capsule and departing airship

import re
import struct

import s3k_assets as lib

MODULE = 'zones/mushroom-hill/intake/intake_end_boss.py'
LEVEL = lib.read_original(MODULE, 'LEVEL', str)
COMMON = lib.read_original(MODULE, 'COMMON', str)
SFX = lib.read_original(MODULE, 'SFX', dict)
TRANSFORMATIONS = lib.read_original(MODULE, 'TRANSFORMATIONS', list)
MAPS = f'{LEVEL}/Misc Object Data'
ART = f'{LEVEL}/KosinskiM Art'


def _numbers(text, label, size, count):
    section = text.split('\n' + label + ':', 1)[1]
    values = []
    for line in section.splitlines():
        if re.match(r'^\w+:', line):
            break
        match = re.match(rf'\s*dc\.{size}\s+([^;]+)', line)
        if match:
            values.extend(lib.asm_number(token) for token in match[1].split(','))
        if len(values) >= count:
            return values[:count]
    raise ValueError(f'{label} has fewer than {count} {size} operands')


def _cycle(text, label, length):
    script = _numbers(text, label, 'b', length + 1)
    if script.pop() != 0xFC:
        raise ValueError(f'{label} no longer loops')
    # Animate_RawMultiDelay advances before reading the first new pair
    steps = script[2:] + script[:2]
    return [frame for frame, delay in zip(steps[::2], steps[1::2], strict=True) for _ in range(delay + 1)]


def _motion(text):
    speeds = _numbers(text, 'Obj_VelocityIndex', 'w', 16)
    orders = _numbers(text, 'word_558E8', 'w', 16)
    spikes = _numbers(text, 'word_558C2', 'w', 19)
    pieces = _numbers(text, 'ChildObjDat_86B7A', 'b', 10)
    animals = _numbers(text, 'ChildObjDat_86B9A', 'b', 18)
    beam = _numbers(text, 'word_7672E', 'w', 8)
    return {
        'arena': _numbers(text, 'word_769F4', 'w', 8),
        'spikeCycle': list(struct.pack('>16H', *orders)),
        'spikeY': [-y for y in spikes],
        'spark': _cycle(text, 'byte_769B6', 10),
        'light': _cycle(text, 'byte_769C1', 12),
        'beamX': beam[::2], 'beamY': [-y for y in beam[1::2]],
        'pieceFrames': _numbers(text, 'byte_86A74', 'b', 5),
        'pieceX': pieces[::2], 'animalX': animals[::2],
        'animalSpeed': [-y / 256 for y in _numbers(text, 'word_86B0E', 'w', 4)],
        'vx': [x / 256 for x in speeds[::2]], 'vy': [-y / 256 for y in speeds[1::2]],
    }


def _palette(pals, name):
    dry = bytearray(pals[0])
    dry[48:96] = lib.genesis_rgb(lib.source(f'{LEVEL}/Palettes/{name}.bin'))
    return bytes(dry)


def _flash(dry, text):
    section = text.split('\nword_76878:', 1)[1].split('\nword_76882:', 1)[0]
    offsets = re.findall(r'Normal_palette_line_2\+\$([\dA-F]+)', section)
    colours = _numbers(text, 'word_76882', 'w', 10)
    flash = bytearray(dry)
    for offset, colour in zip(offsets, colours[5:], strict=True):
        start = 48 + int(offset, 16) // 2 * 3
        flash[start:start + 3] = lib.genesis_rgb(struct.pack('>H', colour))
    return bytes(flash)


def _emit(kind, frame, image, dry, *, common=False, **source):
    w, h, pixels, pivot = image
    name = ('' if common else 'h2-') + f'{kind}-{frame}'
    lib.emit_object_variants(name, w, h, pixels, [dry], pivot, ('dry',), (), kind, frame,
                             act=1 if common else 2, **source)


def _machine(pals, text):
    art_path, mapping = f'{ART}/End Boss.kosm', f'{MAPS}/Map - End Boss.asm'
    art, (frames, _) = lib.decompress(art_path), lib.mapping_frames(mapping)
    dry = _palette(pals, 'End Boss')
    flash = _flash(dry, text)
    for frame, pieces in enumerate(frames):
        if not pieces:
            continue
        image = lib.render_mapping(art, pieces, int(frame != 17))
        info = dict(sourceArt=art_path, sourceMapping=mapping, sourceFrame=frame, sourceRoutine='Obj_MHZEndBoss',
                    sourcePalette=f'{LEVEL}/Palettes/End Boss.bin')
        _emit('mhz-weather', frame, image, dry, **info)
        if frame <= 3:
            _emit('mhz-weather', frame + 24, image, flash, **info)


def _misc(pals, text, ship):
    mapping = f'{MAPS}/Map - End Boss Misc.asm'
    frames, _ = lib.mapping_frames(mapping)
    groups = (
        ('mhz-pillar', 'End Boss Pillar', range(2), 3, pals[0], 'loc_556F8'),
        ('mhz-spike-ball', 'End Boss Spikes', range(2, 5), 1, _palette(pals, 'End Boss'), 'loc_5577C'),
        ('mhz-propeller', 'Ship Propeller', range(5, 8), 1, ship, 'loc_55814'),
    )
    for kind, sheet, indices, line, dry, routine in groups:
        art_path = f'{ART}/{sheet}.kosm'
        art = lib.decompress(art_path)
        # the seasonal pillar lives with the common art, which initRow receives in every profile
        for frame in indices:
            shared = kind == 'mhz-pillar'
            extra = {'mhzEndMotion': _motion(text)} if shared and frame == 1 else {}
            _emit(kind, frame, lib.render_mapping(art, frames[frame], line), dry, common=shared,
                  sourceArt=art_path, sourceMapping=mapping, sourceRoutine=routine, sourceFrame=frame, **extra)


def _airship(dry):
    layout_path = f'{LEVEL}/Layout/3.bin'
    layout = lib.source(layout_path)
    start = struct.unpack_from('>H', layout, 12)[0] - 0x8000
    # the hull spans $3f00..$477f of the upper plane, with eight repeated engine bays and the nose
    hull = layout[start + 126:start + 143]
    if len(hull) != 17 or hull[:-1] != hull[:2] * 8:
        raise ValueError('Unexpected departure ship layout')

    def banks(folder, suffix):
        return [f'{LEVEL}/{folder}/{name}.{suffix}' for name in ('Primary', 'Custom')]

    tiles = banks('Tiles', 'kosm')
    chunks = lib.render_chunks(lib.tile_pixels(b''.join(map(lib.decompress, tiles))),
                               banks('Blocks', 'kos'), banks('Chunks', 'kos'))
    for frame, chunk in enumerate([*hull[:2], hull[-1]]):
        low, high = chunks[chunk]
        pixels = bytes(h or l for l, h in zip(low, high, strict=True))
        _emit('mhz-airship', frame, (128, 128, pixels, {'x': 64, 'y': 64}), dry,
              sourceArt=tiles[1], sourceLayout=layout_path, sourceChunk=chunk,
              sourcePalette=f'{LEVEL}/Palettes/Act 2 Ship.bin', sourceRoutine='sub_54F8C')


def prepare(pals):
    text = lib.source('sonic3k.asm').decode()
    ship = _palette(pals, 'Act 2 Ship')
    _machine(pals, text)
    _misc(pals, text, ship)
    _airship(ship)
    sheets = (
        ('mhz-eggmobile', 'Robotnik/Ship.nem', 'Robotnik/Map - Robotnik Ship.asm', (0, 1, 2, 3, 6, 10), 'Obj_MHZEndBoss'),
        ('mhz-robo-head', 'Egg Robo/Egg Robo Head.kosm', 'Egg Robo/Map - Egg Robo Head.asm', range(4), 'sub_67B14'),
        ('mhz-capsule', 'Egg Capsule/Egg Capsule.nem', 'Egg Capsule/Map - Egg Capsule.asm',
         (0, 1, 2, 3, 4, 5, 10, 11, 12), 'Obj_EggCapsule'),
    )
    for kind, sheet, mapping, indices, routine in sheets:
        art_path, map_path = f'{COMMON}/{sheet}', f'{COMMON}/{mapping}'
        art, (frames, _) = lib.decompress(art_path), lib.mapping_frames(map_path)
        for frame in indices:
            _emit(kind, frame, lib.render_mapping(art, frames[frame]), pals[0],
                  sourceArt=art_path, sourceMapping=map_path, sourceFrame=frame, sourceRoutine=routine)
    for ident, name in SFX.items():
        path = lib.SFX / f'S3K_{ident}.wav'
        lib.CATALOG['act2']['sounds'].append(lib.sound_record(name, path, path, {'soundTestId': ident}))
