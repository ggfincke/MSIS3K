# zones/sky-sanctuary/intake/intake_objects.py
# resolve the misc bank offsets, slotted boss patterns and cutscene actors

import re
from typing import NamedTuple

import s3k_assets as lib

LEVEL = 'Levels/SSZ'
SPRITES = 'General/Sprites'
MISC = f'{LEVEL}/Nemesis Art/Misc.nem'
MECHA = f'{SPRITES}/Mecha Sonic'
KNUCKLES = f'{SPRITES}/Knuckles'
ROBOTNIK = f'{SPRITES}/Robotnik'
MAPS = f'{LEVEL}/Misc Object Data/Map -'
TELEPORTER = f'{SPRITES}/Teleporter/Map - Teleporter.asm'
# art tile offsets and palette lines from the corresponding Obj_SSZ initializers
SCENERY = [
    ('float', 'Floating Platform', 0, 2, [1]),
    ('column', 'Floating Platform', 0x10, 3, range(2, 7)),
    ('bridge', 'Collapsing Bridge', 0x20, 2, [0, 1, 2, 3, 4, 5, 8, 13]),
    ('bar', 'Elevator Bar', 0x74, 2, [0, 1, 4]),
    ('carrier', 'Elevator Bar', 0x74, 3, [2, 3]),
    ('rotor', 'Rotating Platform', 0xAA, 2, range(3)),
    ('latch', 'Retracting Spring', 0xCE, 0, range(6)),
    ('cloud', 'Bouncy Cloud', 0x102, 3, range(8)),
]
ACTORS = [
    ('pad', 'Teleporter', 'Teleporter.kosm', 'Teleporter', [0, 10]),
    ('beam', 'Teleporter', 'Teleporter.kosm', 'Teleporter', [4, 5, 6]),
    ('button', 'Buttons', 'Gray Button.nem', 'Button', [0, 1]),
    ('robo', 'Egg Robo', 'Egg Robo Badnik.kosm', 'Egg Robo Badnik', range(8)),
    ('ship', 'Robotnik', 'Ship.nem', 'Robotnik Ship', [5, 6, 10]),
    ('claw', 'Robotnik', 'Robotnik Ship Crane.kosm', 'Robotnik Ship Crane', [0, 1, 2, 3]),
    ('emerald', 'SSZ Master Emerald', 'Master Emerald.kosm', 'Master Emerald', [0, 1, 2]),
    ('energy', 'Mecha Sonic', 'Mecha Sonic Extra Art.kosm', 'Mecha Sonic Extra', [8, 10, 17, 21]),
    ('head', 'Mecha Sonic', 'Mecha Sonic Head.kosm', 'Mecha Sonic Head', [0]),
]


def _sheet(kind, source, frames, pals, *, offset=0, line=0, cues=None):
    art, mapping = source
    pieces = lib.mapping_frames(mapping)[0]
    bank = lib.source(art) if cues else lib.decompress(art)[offset * 32:]
    loads = lib.dplc_frames(cues, object_format=True) if cues else None
    for index in frames:
        if not pieces[index]:
            continue
        data = lib.dplc_art(bank, loads[index], object_format=True) if cues else bank
        lib.emit_object(kind, index, data, pieces[index], pals, line, ('dry',), sourceArt=art,
                        sourceMapping=mapping, sourceFrame=index, artTileOffset=offset,
                        **({'sourceDplc': cues} if cues else {}))


def _bosses(pals):
    ramp = (f'{LEVEL}/KosinskiM Art/Spiral Ramp.kosm', f'{MAPS} Collapsing Bridge.asm')
    _sheet('ramp', ramp, [9, 10], pals, line=2)
    for kind, palette in [('mecha', 'Main'), ('charged', 'Super 1')]:
        colours = lib.genesis_rgb(lib.source(f'{MECHA}/Palettes/{palette}.bin'))
        bank = [pals[0][:48] + colours + pals[0][96:]]
        _sheet(kind, MECHA_BODY, range(22), bank, line=1, cues=MECHA_DPLC)
        if kind == 'mecha':
            ball = (f'{LEVEL}/KosinskiM Art/GHZ Ball and Chain.kosm', f'{MAPS} GHZ Misc.asm')
            _sheet('ball', ball, range(4), bank, line=1)
    colours = lib.genesis_rgb(lib.source(f'{LEVEL}/Palettes/MTZOrbs.bin'))
    orbs = (f'{LEVEL}/KosinskiM Art/MTZ Orbs.kosm', f'{MAPS} MTZ Orbs.asm')
    for kind, frames, line in [('orb', [0, 1, 2, 3, 4, 5, 6, 7, 14], 0), ('bolt', [12, 13], 1)]:
        _sheet(kind, orbs, frames, [pals[0][:48] + colours + pals[0][48 + len(colours):]], line=line)
    root = f'{SPRITES}/Knuckles/Cutscene'
    _sheet('guide', (f'{root}/SSZ Tired.unc', f'{root}/Map - SSZ Tired.asm'), range(7),
           lib.palettes(f'{LEVEL}/Palettes/1.bin'), cues=f'{root}/DPLC - SSZ Tired.asm')


def _player_pieces(text, label):
    # isolate the selected mapping as in prepare-endings.py, skipping unrelated super sonic fixup expressions
    body = re.split(r'(?m)^\w+:', text.split(label + ':', 1)[1], maxsplit=1)[0]
    stream, _ = lib.mapping_stream(body)
    count = int(stream[0][1].replace('$', '0x'), 0)
    values = [value for kind, value in stream if kind == 'b']
    if not count or len(values) != count * 6:
        raise ValueError(f'Unexpected player mapping {label}')
    return [values[i:i + 6] for i in range(0, len(values), 6)]


# the first frame each hero draws from the extra art bank
EXTRA_BANK = {'Sonic': 0xDA, 'Tails': 0xD1}


def _poses(hero, frames, prefix, palette=None, **metadata):
    root = f'{SPRITES}/{hero}'
    mapping = f'{root}/Map - {hero}.asm'
    cues = f'{root}/DPLC - {hero}.asm'
    palette = palette or (f'{root}/Palettes/Main.bin' if hero == 'Knuckles' else lib.SONIC_PALETTE)
    colours = lib.genesis_rgb(lib.source(palette)[:32])
    text = lib.source(mapping).decode()
    labels = re.findall(r'dc\.w\s+(\w+)-', text)
    loads = lib.dplc_frames(cues)
    for frame in frames:
        extra = ' Extra' if frame >= EXTRA_BANK.get(hero, len(labels)) else ''
        art = f'{root}/Art/{hero}{extra}.unc'
        data = lib.dplc_art(lib.source(art), loads[frame])
        width, height, pixels, pivot = lib.render_mapping(data, _player_pieces(text, labels[frame]))
        lib.emit('background', f'{prefix}-{frame}', width, height, pixels, colours, pivot,
                 sourceArt=art, sourceMapping=mapping, sourceDplc=cues, sourceFrame=frame, sourcePalette=palette,
                 **metadata)


def _riders(hero):
    # byte_468C4 selects $55..$5b, sub_453E6 holds $e5 or $e9. the ending already supplies two $58 stamps
    skipped = () if hero == 'Knuckles' else (0x58,)
    _poses(hero, [frame for frame in (*range(0x55, 0x5C), 0xE5, 0xE9) if frame not in skipped], f'ssz1-{hero.lower()}')


class Stamps(NamedTuple):
    # stamps are named <prefix>-<source frame>
    prefix: str
    art: str
    mapping: str
    frames: tuple | range
    # key of _palettes & the art tile's palette line
    palette: str
    line: int
    routine: str
    # tiles into the art where the routine's art tile points
    offset: int = 0
    # object dplc, & the one frame whose tiles stay loaded when the pieces don't load their own
    cues: str | None = None
    held: int | None = None


# source frames the object sheets above leave out, or draw from another bank or palette
SCENES = [
    Stamps('ssz1-guide', f'{KNUCKLES}/Cutscene/SSZ Tired.unc', f'{KNUCKLES}/Cutscene/Map - SSZ Tired.asm', range(7),
           'guide', 1, 'CutsceneKnux_SSZ / byte_66719 / byte_6672A', cues=f'{KNUCKLES}/Cutscene/DPLC - SSZ Tired.asm'),
    Stamps('ssz1-death-egg', f'{LEVEL}/KosinskiM Art/Death Egg Small.kosm', f'{MAPS} Death Egg Small.asm', range(4),
           'departure', 3, 'loc_659CC / loc_65B42'),
    Stamps('ssz1-death-egg', f'{LEVEL}/KosinskiM Art/Death Egg Small.kosm', f'{MAPS} Death Egg Small.asm', (4, 5),
           'sonic', 0, 'loc_65B70'),
    Stamps('ssz1-death-egg-cloud', f'{LEVEL}/Uncompressed Art/Death Egg Cloud.unc', f'{MAPS} Death Egg Cloud.asm',
           range(13), 'departure', 3, 'loc_65A8C', cues=f'{LEVEL}/Misc Object Data/DPLC - Death Egg Cloud.asm'),
    Stamps('ssz1-bridge', MISC, f'{MAPS} Collapsing Bridge.asm', (6, 7, 11, 12), 'sky', 2,
           'loc_58234 / loc_582AC', 0x20),
    Stamps('ssz1-spiral-edge', f'{LEVEL}/Tiles/Act 1 Primary.kosm', f'{MAPS} Spiral Ramp Pieces.asm', (1,),
           'sky', 0, 'loc_584A2'),
    Stamps('ssz1-pad', MISC, TELEPORTER, (0,), 'sky', 0, 'Obj_SSZHPZTeleporter', 0x88),
    Stamps('ssz1-beam', MISC, TELEPORTER, range(1, 10), 'sky', 3, 'Obj_TeleporterBeam / word_46734', 0x88),
    # piece 2 selects line 1, where Obj_SSZMTZBoss loads Pal_SSZMTZOrbs
    Stamps('ssz1-orb', f'{LEVEL}/KosinskiM Art/MTZ Orbs.kosm', f'{MAPS} MTZ Orbs.asm', (8,), 'orbs', 0,
           'Obj_SSZMTZBoss / Ani_SSZMTZOrbs script 2'),
    Stamps('ssz1-head-ghz', f'{MECHA}/Mecha Sonic Head.kosm', f'{MECHA}/Map - Mecha Sonic Head.asm', (0,),
           'mecha', 1, 'Obj_MechaSonicHead'),
    Stamps('ssz1-head-mtz', f'{MECHA}/Mecha Sonic Head.kosm', f'{MECHA}/Map - Mecha Sonic Head.asm', (0,),
           'orbs', 1, 'Obj_MechaSonicHead'),
    Stamps('ssz1-thrust', f'{MECHA}/Mecha Sonic Extra Art.kosm', f'{MECHA}/Map - Mecha Sonic Extra.asm', (1, 2, 3),
           'sonic', 0, 'loc_7C902 / byte_7D65F'),
    Stamps('ssz1-spark', f'{MECHA}/Mecha Sonic Extra Art.kosm', f'{MECHA}/Map - Mecha Sonic Extra.asm', range(4, 8),
           'mecha', 1, 'Obj_MechaSonic_Sparks'),
]
# energy-21, the burst, uses no colour that super mecha changes, so it isn't repeated
ARENA = [
    Stamps('ssz2-gleam', f'{MECHA}/Mecha Sonic Extra Art.kosm', f'{MECHA}/Map - Mecha Sonic Extra.asm', range(17, 21),
           'mecha', 1, 'loc_7C886 / byte_7D668'),
    Stamps('ssz2-energy', f'{MECHA}/Mecha Sonic Extra Art.kosm', f'{MECHA}/Map - Mecha Sonic Extra.asm',
           (*range(8, 17), *range(22, 26)), 'super', 1, 'byte_7D67B / 7D683 / 7D68C / 7D6A3 / 7D6B3'),
    Stamps('ssz2-mecha-piece', f'{MECHA}/Mecha Sonic.unc', f'{MECHA}/Map - Mecha Sonic Pieces.asm', range(16),
           'mecha', 1, 'loc_7CE90', cues=f'{MECHA}/DPLC - Mecha Sonic.asm', held=14),
    Stamps('ssz2-ship-piece', f'{ROBOTNIK}/Ship.nem', f'{ROBOTNIK}/Map - Robotnik Ship Pieces.asm', range(4),
           'knuckles', 0, 'loc_7CE6C'),
    # the flat arena floor keeps loc_6516E's drop under $60, so its last frame is 9
    Stamps('ssz2-cable', f'{ROBOTNIK}/Robotnik Ship Crane.kosm', f'{ROBOTNIK}/Map - Robotnik Ship Crane.asm',
           range(4, 10), 'knuckles', 0, 'loc_6515E'),
    Stamps('ssz2-pilot', f'{SPRITES}/Egg Robo/Egg Robo Head.kosm', f'{SPRITES}/Egg Robo/Map - Egg Robo Head.asm',
           (0, 1), 'knuckles', 0, 'Obj_RobotnikHead4 / AniRaw_EggRoboHead'),
    Stamps('ssz2-emerald', f'{SPRITES}/SSZ Master Emerald/Master Emerald.kosm',
           f'{SPRITES}/SSZ Master Emerald/Map - Master Emerald.asm', (0, 1), 'arena', 0, 'loc_7C818'),
]
MECHA_BODY = (f'{MECHA}/Mecha Sonic.unc', f'{MECHA}/Map - Mecha Sonic.asm')
MECHA_DPLC = f'{MECHA}/DPLC - Mecha Sonic.asm'
MECHA_EXTRA = (f'{MECHA}/Mecha Sonic Extra Art.kosm', f'{MECHA}/Map - Mecha Sonic Extra.asm')
# word_7D842 flashes frame 15 after defeat; word_7D9EA..7DC7E flash the recharge, launch, transform & depower poses
MECHA_FLASH_FRAMES = (1, 2, 8, 15, 16, 17, 19, 21)
# word_7DA60.headr2 cycles super 1..3 over Obj_SSZ2_Boss; frames 14, 15 & 21 never draw in super, and super 1 lives in charged-*
MECHA_SUPER_FRAMES = (*range(14), *range(16, 21))
ENERGY_SUPER_FRAMES = (*range(8, 17), *range(22, 26))
# reachable mecha flash & super palette variants not already in charged-* (super 1) or ssz2-energy-* (super 1)
ARENA_PALETTES = [
    Stamps('ssz2-charged-flash1', *MECHA_BODY, MECHA_FLASH_FRAMES, 'flash1', 1,
           'word_7D842 / 7D9EA / 7DA60 / 7DB66 / 7DC06 / 7DC7E', cues=MECHA_DPLC),
    Stamps('ssz2-charged-flash2', *MECHA_BODY, MECHA_FLASH_FRAMES, 'flash2', 1,
           'word_7D842 / 7D9EA / 7DA60 / 7DB66 / 7DC06 / 7DC7E', cues=MECHA_DPLC),
    Stamps('ssz2-charged-flash3', *MECHA_BODY, (17,), 'flash3', 1,
           'loc_7BE4E / loc_7BE9C / word_7DA60', cues=MECHA_DPLC),
    Stamps('ssz2-charged-super2', *MECHA_BODY, MECHA_SUPER_FRAMES, 'super2', 1,
           'loc_7BE4E / word_7DA60', cues=MECHA_DPLC),
    Stamps('ssz2-charged-super3', *MECHA_BODY, MECHA_SUPER_FRAMES, 'super3', 1,
           'loc_7BE4E / word_7DA60', cues=MECHA_DPLC),
    Stamps('ssz2-energy-super2', *MECHA_EXTRA, ENERGY_SUPER_FRAMES, 'super2', 1,
           'loc_7BE4E / word_7DA60 / byte_7D67B / 7D683 / 7D68C / 7D6A3 / 7D6B3'),
    Stamps('ssz2-energy-super3', *MECHA_EXTRA, ENERGY_SUPER_FRAMES, 'super3', 1,
           'loc_7BE4E / word_7DA60 / byte_7D67B / 7D683 / 7D68C / 7D6A3 / 7D6B3'),
    # shot 3 from loc_7C39E stays on screen as loc_7C3CA starts word_7DB66 (flash 2 ticks 97..102, flash 1 ticks 103..108)
    Stamps('ssz2-energy-flash1', *MECHA_EXTRA, (13, 22), 'flash1', 1,
           'loc_7C3CA / word_7DB66 / loc_7C77A / byte_7D6A3'),
    Stamps('ssz2-energy-flash2', *MECHA_EXTRA, (13, 22, 25), 'flash2', 1,
           'loc_7C3CA / word_7DB66 / loc_7C77A / byte_7D6A3'),
    # the third shot keeps moving after word_7DB66 restores the main palette
    Stamps('ssz2-energy-main', *MECHA_EXTRA, (12, 13, 22, 25), 'mecha', 1,
           'loc_7C3CA / word_7DB66 / loc_7C77A / byte_7D6A3'),
]


def _lay(palette, line, relative, *, sparse=False):
    # Pal_KnuxSSZEnd writes only its nonzero words, every other load replaces the line
    data = lib.source(relative)[:32]
    colours, start, base = lib.genesis_rgb(data), line * 48, bytearray(palette)
    for index in range(len(data) // 2):
        if not sparse or any(data[index * 2:index * 2 + 2]):
            base[start + index * 3:start + index * 3 + 3] = colours[index * 3:index * 3 + 3]
    return bytes(base)


def _palettes(sky):
    first, second = f'{LEVEL}/Palettes/1.bin', f'{LEVEL}/Palettes/2.bin'
    orbs, guide = f'{LEVEL}/Palettes/MTZOrbs.bin', f'{KNUCKLES}/Cutscene/Pal.bin'
    end, main = f'{KNUCKLES}/Palettes/SSZ End.bin', f'{KNUCKLES}/Palettes/Main.bin'
    arena = _lay(lib.palettes(second)[0], 0, main)
    body, charged = f'{MECHA}/Palettes/Main.bin', f'{MECHA}/Palettes/Super 1.bin'
    mecha_variants = {
        key: (path, _lay(sky, 1, path))
        for key, name in (('flash1', 'Flash 1'), ('flash2', 'Flash 2'), ('flash3', 'Flash 3'),
                          ('super2', 'Super 2'), ('super3', 'Super 3'))
        for path in (f'{MECHA}/Palettes/{name}.bin',)
    }
    return {
        'sky': (first, sky), 'sonic': (lib.SONIC_PALETTE, sky), 'guide': (guide, _lay(sky, 1, guide)),
        'departure': (end, _lay(sky, 3, end, sparse=True)), 'orbs': (orbs, _lay(sky, 1, orbs)),
        'mecha': (body, _lay(sky, 1, body)), 'super': (charged, _lay(sky, 1, charged)),
        'arena': (second, arena), 'knuckles': (main, arena), **mecha_variants,
    }


def _stamp(spec, palettes, act):
    pieces = lib.mapping_frames(spec.mapping)[0]
    bank = lib.source(spec.art) if spec.cues else lib.decompress(spec.art)[spec.offset * 32:]
    loads = lib.dplc_frames(spec.cues, object_format=True) if spec.cues else None
    source, colours = palettes[spec.palette]
    for frame in spec.frames:
        loaded = frame if spec.held is None else spec.held
        data = lib.dplc_art(bank, loads[loaded], object_format=True) if loads else bank
        width, height, pixels, pivot = lib.render_mapping(data, pieces[frame], spec.line)
        lib.emit('background', f'{spec.prefix}-{frame}', width, height, pixels, colours, pivot, act=act,
                 sourceArt=spec.art, sourceMapping=spec.mapping, sourceFrame=frame, sourcePalette=source,
                 artTileOffset=spec.offset, sourceRoutine=f'sonic3k.asm:{spec.routine}',
                 **({'sourceDplc': spec.cues, 'sourceDplcFrame': loaded} if loads else {}))


def _pulses(sky):
    # sub_45866 rewrites line 2's colours 12 & 13 while the pad runs. the ten steps climb, then retrace
    text = lib.source('sonic3k.asm').decode('latin1').split('\nword_4670C:', 1)[1].split('\nword_46734:', 1)[0]
    steps = [bytes.fromhex(''.join(f'{int(word, 16):04x}' for word in re.findall(r'\$(\w+)', row)))
             for row in text.splitlines() if 'dc.w' in row]
    pieces = lib.mapping_frames(TELEPORTER)[0][0]
    width, height, pixels, pivot = lib.render_mapping(lib.decompress(MISC)[0x88 * 32:], pieces)
    # the first step is the still pad's own pair
    for step in range(1, len(steps) // 2 + 1):
        colours = sky[:44 * 3] + lib.genesis_rgb(steps[step]) + sky[46 * 3:]
        lib.emit('background', f'ssz1-pad-0-pulse-{step}', width, height, pixels, colours, pivot, sourceArt=MISC,
                 sourceMapping=TELEPORTER, sourceFrame=0, artTileOffset=0x88, sourcePalette='sonic3k.asm:word_4670C',
                 sourceRoutine='sonic3k.asm:sub_45866')


def _debris(sky):
    # word_58894 points one 2x2 piece at these primary tiles. its other half is the same blocks mirrored
    art, mapping = f'{LEVEL}/Tiles/Act 1 Primary.kosm', f'{MAPS} Spiral Ramp Pieces.asm'
    bank, pieces = lib.decompress(art), lib.mapping_frames(mapping)[0][0]
    for tile in (*range(0, 0x50, 4), 0x54, 0x58, 0x5C, 0x68):
        width, height, pixels, pivot = lib.render_mapping(bank[tile * 32:], pieces, 2)
        lib.emit('background', f'ssz1-spiral-{tile}', width, height, pixels, sky, pivot, sourceArt=art,
                 sourceMapping=mapping, sourceFrame=0, artTileOffset=tile, sourcePalette=f'{LEVEL}/Palettes/1.bin',
                 sourceRoutine='sonic3k.asm:loc_584A2 / word_58894')


def _emerald_rotation(arena):
    # loc_7C856 rotates line 2's colours 14 & 15 through off_7DD5A when all seven super emeralds equal 3
    text = lib.source('sonic3k.asm').decode('latin1').split('\nword_7DD88:', 1)[1].split('\nword_7DDA4:', 1)[0]
    steps = [bytes.fromhex(''.join(f'{int(word, 16):04x}' for word in re.findall(r'\$(\w+)', row)))
             for row in text.splitlines() if 'dc.w' in row]
    art_path = f'{SPRITES}/SSZ Master Emerald/Master Emerald.kosm'
    mapping = f'{SPRITES}/SSZ Master Emerald/Map - Master Emerald.asm'
    art, pieces = lib.decompress(art_path), lib.mapping_frames(mapping)[0]
    for frame in (0, 1):
        width, height, pixels, pivot = lib.render_mapping(art, pieces[frame], 0)
        base = lib.rgba_bytes(pixels, arena)
        for step, pair in enumerate(steps):
            colours = arena[:46 * 3] + lib.genesis_rgb(pair) + arena[48 * 3:]
            # frame 1 only reads colour 15, so step 0 ($6A0) matches ssz2-emerald-1
            if lib.rgba_bytes(pixels, colours) == base:
                continue
            lib.emit('background', f'ssz2-emerald-{frame}-rot-{step}', width, height, pixels, colours, pivot, act=2,
                     sourceArt=art_path, sourceMapping=mapping, sourceFrame=frame,
                     sourcePalette='sonic3k.asm:off_7DD5A',
                     sourceRoutine='sonic3k.asm:loc_7C818 / loc_7C856 / Run_PalRotationScript2')


def overlays(palette):
    # append non-row stamps after the sky chunks so the object sheets, including the trailing birds, stay fixed
    mapping = f'{LEVEL}/Misc Object Data/Map - Roaming Clouds.asm'
    pieces = lib.mapping_frames(mapping)[0]
    art = lib.decompress(MISC)[0x3C * 32:]
    for frame in (1, 2):
        width, height, pixels, pivot = lib.render_mapping(art, pieces[frame], 3)
        lib.emit('background', f'ssz1-roaming-{frame}', width, height, pixels, palette, pivot,
                 sourceArt=MISC, sourceMapping=mapping, sourceFrame=frame, artTileOffset=0x3C,
                 sourcePalette=f'{LEVEL}/Palettes/1.bin')
    for hero in ('Sonic', 'Tails', 'Knuckles'):
        _riders(hero)


def scenes(sky):
    # append after overlays(), so every earlier row, chunk & stamp keeps its place
    palettes = _palettes(sky)
    # byte_587A8 turns the tower's rider through these twelve
    for hero in ('Sonic', 'Tails'):
        _poses(hero, range(0xEF, 0xFB), f'ssz1-{hero.lower()}', sourceRoutine='sonic3k.asm:loc_58170 / byte_587A8')
    # byte_667C1's roll, $56, byte_66824's run & the slot's opening $16
    _poses('Knuckles', (*range(0x96, 0x9B), 0x56, *range(1, 9), 0x16), 'ssz1-guide-knuckles',
           f'{KNUCKLES}/Cutscene/Pal.bin', sourceRoutine='sonic3k.asm:CutsceneKnux_SSZ')
    for spec in SCENES:
        _stamp(spec, palettes, 1)
    _pulses(sky)
    _debris(sky)
    for spec in ARENA:
        _stamp(spec, palettes, 2)
    # thrown by the crash, landing & held by the claw
    _poses('Knuckles', (0xC0, 0xCA, 0xCB), 'ssz2-knuckles', act=2, sourceRoutine='sonic3k.asm:loc_7CC3A / loc_7CDD2')
    for spec in ARENA_PALETTES:
        _stamp(spec, palettes, 2)
    _emerald_rotation(palettes['arena'][1])


def prepare(pals):
    specs = list(lib.COMMON_SPECS.values())
    root = f'{SPRITES}/Boss Explosion'
    specs.append(('boss-explosion', f'{root}/Boss Explosion.nem', f'{root}/Map - Boss Explosion.asm', 0, None))
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs(specs, pals, variants=('dry',))
    for kind, name, offset, line, frames in SCENERY:
        _sheet(kind, (MISC, f'{MAPS} {name}.asm'), frames, pals, offset=offset, line=line)
    for kind, folder, art, name, frames in ACTORS:
        root = f'{SPRITES}/{folder}'
        line = {'beam': 3, 'energy': 1}.get(kind, 0)
        _sheet(kind, (f'{root}/{art}', f'{root}/Map - {name}.asm'), frames, pals, line=line)
    _bosses(pals)
    pair = [('Rabbit', 'Map - Animals 5.asm'), ('Chicken', 'Map - Animals 1.asm')]
    lib.CATALOG['excludedMappingFrames'] = [lib.emit_animals(pair, pals, ('dry',), 'sonic3k.asm:PLC_Animals_SSZ')]
    overlays(pals[0])
    scenes(pals[0])
