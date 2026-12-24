# zones/launch-base/intake/intake_final_boss.py
# decode the final bosses, their effects and the scripted player poses

import re
from struct import pack

import s3k_assets as lib


LEVEL = 'Levels/LBZ'
MAPS = f'{LEVEL}/Misc Object Data'
CAPSULE = 'General/Sprites/Egg Capsule'
FLASH = 64
Y_FLIP = 32
# each boss's (palette entry, colour) pairs while its hit flash shows, the beam rocket's first
FLASH_COLOURS = lib.read_original('zones/launch-base/intake/intake_final_boss.py', 'FLASH_COLOURS', tuple)
BEAM_LINE_ZERO = lib.read_original('zones/launch-base/intake/intake_final_boss.py', 'BEAM_LINE_ZERO', tuple)
BEAM_FLASH = lib.read_original('zones/launch-base/intake/intake_final_boss.py', 'BEAM_FLASH', tuple)
CAPSULE_FRAMES = lib.read_original('zones/launch-base/intake/intake_final_boss.py', 'CAPSULE_FRAMES', tuple)
PLAYER_POSES = lib.read_original('zones/launch-base/intake/intake_final_boss.py', 'PLAYER_POSES', tuple)
POLISH = {}
TRANSFORMATIONS = [
    'Beam Rocket and Big Arms use the lock-on final-boss mappings, object palette lines, and the '
    'dry boss flash colours. The inverted capsule and falling egg use vertically reflected frames and pivots.',
    'Held players use the mapped Sonic, Tails and Knuckles frames with their player pattern load cues. '
    'Ending explosions have an Act 2 sheet on the level and water palettes.',
]


def _emit(kind, frame, rendered, pals, source, *, reflected=False):
    w, h, pixels, pivot = rendered
    if reflected:
        pixels = lib.flip(pixels, w, h, False, True)
        pivot = {'x': pivot['x'], 'y': h - pivot['y']}
    lib.emit_object_variants(f'h2-{kind}-{frame}', w, h, pixels, pals, pivot, ('dry', 'wet'), (), kind, frame,
                             act=2, **source)


def _boss(kind, art_file, mapping, pals, number):
    art = lib.decompress(art_file)
    frames, _ = lib.mapping_frames(mapping)
    path = f'{LEVEL}/Palettes/Final Boss {number}.bin'
    dry = bytearray(pals[0])
    dry[48:96] = lib.genesis_rgb(lib.source(path))
    flash = bytearray(dry)
    colours = FLASH_COLOURS[0] if number == 1 else FLASH_COLOURS[1]
    for entry, colour in colours:
        start = 48 + entry * 3
        flash[start:start + 3] = lib.genesis_rgb(pack('>H', colour))
    for i, pieces in enumerate(frames):
        line_zero = (i in BEAM_LINE_ZERO or 23 <= i <= 33) if number == 1 else i == 12
        rendered = lib.render_mapping(art, pieces, 0 if line_zero else 1)
        meta = dict(sourceArt=art_file, sourceMapping=mapping, sourceFrame=i, sourcePalette=path)
        _emit(kind, i, rendered, (dry, pals[1]), meta)
        if (number == 1 and i in (*range(9), *BEAM_FLASH)) or (number == 2 and i < 12):
            _emit(kind, i + FLASH, rendered, (flash, pals[1]), meta)


def _reflections(pals):
    sheets = (
        ('l2-egg-capsule', f'{CAPSULE}/Egg Capsule.nem', f'{CAPSULE}/Map - Egg Capsule.asm', CAPSULE_FRAMES),
        ('l2-egg-falling-egg', f'{LEVEL}/KosinskiM Art/Act 2 Death Egg Small.kosm',
         f'{MAPS}/Map - Death Egg Small.asm', (2, 3)),
    )
    for kind, art_file, mapping, selected in sheets:
        art = lib.decompress(art_file)
        frames, _ = lib.mapping_frames(mapping)
        line = int(kind.endswith('falling-egg'))
        dry = bytearray(pals[0])
        if line:
            dry[48:96] = lib.genesis_rgb(lib.source(f'{LEVEL}/Palettes/Ending.bin'))
        for i in selected:
            rendered = lib.render_mapping(art, frames[i], line)
            meta = dict(sourceArt=art_file, sourceMapping=mapping, sourceFrame=i, flippedY=True)
            _emit(kind, Y_FLIP + i, rendered, (dry, pals[1]), meta, reflected=True)


def _explosions(pals):
    folder = 'General/Sprites/Boss Explosion'
    path, mapping = f'{folder}/Boss Explosion.nem', f'{folder}/Map - Boss Explosion.asm'
    art = lib.decompress(path)
    frames, _ = lib.mapping_frames(mapping)
    for i, pieces in enumerate(frames):
        meta = dict(sourceArt=path, sourceMapping=mapping, sourceFrame=i)
        _emit('lbz-final-explosion', i, lib.render_mapping(art, pieces, 0), pals, meta)


def _player_poses(pals):
    sheets = PLAYER_POSES
    slot = 0
    for name, selected in sheets:
        folder = f'General/Sprites/{name}'
        path = f'{folder}/Art/{name}.unc'
        mapping, dplc = f'{folder}/Map - {name}.asm', f'{folder}/DPLC - {name}.asm'
        art, loads = lib.source(path), lib.dplc_frames(dplc)
        text = lib.source(mapping).decode()
        refs = re.findall(r'dc\.w\s+(\w+)-\w+', text)
        dry = lib.genesis_rgb(lib.source(f'{folder}/Palettes/Main.bin')[:32]) + pals[0][48:] if name == 'Knuckles' else pals[0]
        for frame in selected:
            # read only the selected player mapping. other frames have assembler expressions and conditional fixes
            body = re.split(r'(?m)^\w+:', text.split('\n' + refs[frame] + ':', 1)[1], maxsplit=1)[0]
            stream, _ = lib.mapping_stream(body)
            pixels = [value for kind, value in stream if kind == 'b']
            if len(pixels) != 6 * int(stream[0][1].replace('$', '0x'), 0):
                raise ValueError(f'incomplete {name} player mapping {frame}')
            pieces = [pixels[i:i + 6] for i in range(0, len(pixels), 6)]
            rendered = lib.render_mapping(lib.dplc_art(art, loads[frame]), pieces, 0)
            meta = dict(sourceArt=path, sourceMapping=mapping, sourceDplc=dplc, sourceFrame=frame)
            _emit('lbz-final-player', slot, rendered, (dry, pals[1]), meta)
            slot += 1


def prepare(pals):
    act_pals = (lib.palettes(f'{LEVEL}/Palettes/2.bin')[0], pals[1])
    _boss('lbz-beam', f'{LEVEL}/Nemesis Art/Final Boss 1.nem', f'{MAPS}/Map - Final Boss 1.asm', act_pals, 1)
    _boss('lbz-big-arms', f'{LEVEL}/KosinskiM Art/Final Boss 2.kosm', f'{MAPS}/Map - Final Boss 2.asm', act_pals, 2)
    _reflections(act_pals)
    _explosions(act_pals)
    _player_poses(act_pals)
    for ident, name in (('5E', 'laser'), ('61', 'boss-hit-floor')):
        path = lib.SFX / f'S3K_{ident}.wav'
        lib.CATALOG['act2']['sounds'].append(lib.sound_record(name, path, path, {'soundTestId': ident}))
