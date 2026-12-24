# zones/launch-base/intake/intake_transport.py
# render the launcher frames and tunnel water from the original tile banks

from struct import iter_unpack

import s3k_assets as lib

LEVEL = lib.read_original('zones/launch-base/intake/intake_transport.py', 'LEVEL', str)
POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_transport.py', 'TRANSFORMATIONS', list)


def _arm_offsets():
    # sub_26338 accumulates five fixed-point radial steps. The fifth sprite is the tip.
    sine = [value for value, in iter_unpack('>h', lib.source('Levels/Misc/sine.bin'))]
    poses = {}
    for direction in ('right', 'left'):
        poses[direction] = []
        for angle in (*range(0x90, 0xD1, 0x10), *range(0xCC, 0x80, -4)):
            index = angle if direction == 'right' else (0x80 - angle) % 256
            poses[direction].append([
                [sine[(index + 64) % 256] * step // 16, 16 + sine[index] * step // 16]
                for step in range(1, 6)
            ])
    return poses


def _frames(kind, art_file, mapping_file, routine, act, palettes):
    art_path = f'{LEVEL}/Nemesis Art/{art_file}.nem'
    mapping_path = f'{LEVEL}/Misc Object Data/Map - {mapping_file}.asm'
    frames, _ = lib.mapping_frames(mapping_path)
    art = lib.decompress(art_path)
    prefix = '' if act == 1 else 'h2-'
    variants = ('dry',) if act == 1 else ('dry', 'wet')
    for frame, pieces in enumerate(frames):
        width, height, pixels, pivot = lib.render_mapping(art, pieces, 2)
        arm = {'armOffsetsNative': _arm_offsets()} if kind == 'player-launcher' and frame == 1 else {}
        lib.emit_object_variants(
            f'{prefix}{kind}-{frame}', width, height, pixels, palettes, pivot, variants, (), kind, frame,
            act=act, sourceArt=art_path, sourceMapping=mapping_path, sourceRoutine=f'sonic3k.asm:{routine}', **arm,
        )


def prepare(pals):
    wet = f'{LEVEL}/Palettes/Act 2 Water.bin'
    act2 = lib.palettes(f'{LEVEL}/Palettes/2.bin', wet)
    for act, palettes in ((1, pals), (2, act2)):
        _frames('player-launcher', 'Misc Art', 'Player Launcher', 'Obj_LBZPlayerLauncher', act, palettes)
    _frames('spin-launcher', 'Act 2 Misc Art', 'Spin Launcher', 'Obj_LBZSpinLauncher', 2, act2)
    _frames('tunnel-exhaust', 'Act 2 Misc Art', '(&LRZ) Tunnel Exhaust', 'Obj_TunnelExhaustControl', 2, act2)
    path = lib.SFX / 'S3K_81.wav'
    lib.CATALOG['sounds'].append(lib.sound_record('tube-launcher', path, path, {'soundTestId': '81'}))
