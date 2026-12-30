# zones/flying-battery/intake/intake_objects.py
# combine lock-on sprite mappings with their resident tile banks and dynamic pattern loads

import re

import s3k_assets as lib

LEVEL = 'Levels/FBZ'
COMMON = 'General/Sprites'
MISC = f'{LEVEL}/Nemesis Art/Misc Art 1.nem'
SECOND = f'{LEVEL}/Nemesis Art/Misc Art 2.nem'
OUTSIDE = f'{LEVEL}/Nemesis Art/Outdoors.nem'
PRIMARY = f'{LEVEL}/Tiles/Primary.kosm'
# make_art_tile in each object selects the first tile and palette line
SHEETS = {
    'chain': ('Chain Link', MISC, 0, 2),
    'floating': ('Floating Platform', MISC, 10, 1),
    'launcher': ('DEZ Player Launcher', MISC, 0x3C, 1),
    'disappearing': ('Disappearing Platform', MISC, 0x41, 1),
    'screw-door': ('Screw Door', MISC, 0x59, 1),
    'mine': ('Mine', MISC, 0x91, 0),
    'blocks': ('Platform Blocks', MISC, 0x94, 2),
    'flame': ('Flamethrower', MISC, 0xA4, 0),
    'cork': ('Cork Floor', MISC, 0xC1, 1),
    'magnet': ('Magnetic Spike Ball', MISC, 0xCA, 1),
    'magnetic-platform': ('Magnetic Platform', MISC, 0xCA, 1),
    'snake': ('Snake Platform', MISC, 0xF2, 1),
    'pipe': ('Bent Pipe', MISC, 0xF2, 1),
    'rotor': ('Rotating Platform', MISC, 0xF2, 1),
    'propeller': ('Propeller', OUTSIDE, 0, 1),
    'piston': ('Piston', OUTSIDE, 54, 1),
    'missile': ('Missile Launcher', OUTSIDE, 70, 1),
    'bridge': ('Collapsing Bridge', PRIMARY, 1, 2),
    'prison': ('Egg Capsule', PRIMARY, 0, 0),
    'elevator': ('Elevator', SECOND, 0, 2),
    'trap': ('Trap Spring', SECOND, 0x3D, 0),
    'pendulum': ('Magnetic Pendulum', SECOND, 0x51, 1),
    'crane': ('Spider Crane', SECOND, 0x67, 1),
    'gapsule': ('Miniboss', f'{LEVEL}/KosinskiM Art/Miniboss.kosm', 0, 1),
    'laser': ('Act 2 Subboss', f'{LEVEL}/Nemesis Art/Act 2 Subboss.nem', 0, 1),
    'pillar': ('Act 2 Preboss', f'{LEVEL}/KosinskiM Art/Before Boss Pillar.kosm', 0, 2),
    'swing': ('End Boss', f'{LEVEL}/Nemesis Art/End Boss.nem', 0, 1),
    'burner': ('End Boss Flame', f'{LEVEL}/Nemesis Art/End Boss Flame.nem', 0, 0),
    'exit-door': ('Exit Door', f'{LEVEL}/KosinskiM Art/Exit Door.kosm', 0, 2),
    'exit-hall': ('Exit Hall', f'{LEVEL}/KosinskiM Art/Exit Hall.kosm', 0, 2),
}
BOSS_PALS = {'gapsule': 'Miniboss', 'laser': '2 Subboss', 'swing': 'End Boss', 'burner': 'End Boss'}


def _sheet(kind, spec, pals):
    label, path, offset, line = spec
    mapping = f'{LEVEL}/Misc Object Data/Map - {label}.asm'
    frames, _ = lib.mapping_frames(mapping)
    if kind in BOSS_PALS:
        suffix = BOSS_PALS[kind]
        path_pal = f'{LEVEL}/Palettes/FBZ{"" if suffix.startswith("2") else " "}{suffix}.bin'
        rgb = lib.genesis_rgb(lib.source(path_pal))
        pals = [pals[0][:48] + rgb + pals[0][48 + len(rgb):]]
    art = lib.decompress(path)[offset * 32:]
    if kind == 'prison':
        art += bytes(27552 - len(art)) + lib.decompress(f'{LEVEL}/Nemesis Art/Egg Capsule.nem')
    for i, pieces in enumerate(frames):
        if not pieces or (kind == 'pillar' and i > 0):
            continue
        if kind == 'exit-hall' and i == 0:
            path = SHEETS['exit-door'][1]
            bank = lib.decompress(path)
        else:
            path = spec[1]
            bank = art
        if kind == 'missile' and i == 6:
            line = 2
        if kind == 'rotor' and i == 1:
            bank = lib.decompress(MISC)[0xCA * 32:]
        if kind == 'magnet' and i == 5:
            bank = lib.decompress(MISC)[0xC9 * 32:]
        lib.emit_object(kind, i, bank, pieces, pals, line, ('dry',), sourceArt=path, sourceMapping=mapping,
                        sourceFrame=i, artTileOffset=offset)


def _dynamic(kind, folder, name, dplc, line, pals):
    path = f'{COMMON}/{folder}'
    data, mappings, loads = f'{path}/{name}.unc', f'{path}/Map - {name}.asm', f'{path}/DPLC - {dplc}.asm'
    art, (frames, _) = lib.source(data), lib.mapping_frames(mappings)
    patterns = lib.dplc_frames(loads, object_format=True)
    for i, pieces in enumerate(frames):
        if pieces:
            bank = lib.dplc_art(art, patterns[i], object_format=True)
            lib.emit_object(kind, i, bank, pieces, pals, line, ('dry',), sourceArt=data, sourceMapping=mappings,
                            sourceDplc=loads, sourceFrame=i)


def _scenery(pals):
    path = 'Levels/Misc/Map - Still Sprites.asm'
    frames, _ = lib.mapping_frames(path)
    for i in (40, 41, 42, 44):
        art, offset, palette = (SECOND, 0x67, 1) if i == 44 else (MISC, 0, 2)
        lib.emit_object('still-sprite', i, lib.decompress(art)[offset * 32:], frames[i], pals, palette,
                        ('dry',), sourceArt=art, sourceMapping=path, sourceFrame=i)


def paths():
    source = lib.source('sonic3k.asm').decode()
    labels = re.findall(r'dc\.l\s+(word_\w+)', source.split('\nFBZSnakePlatform_Data:')[1].split('SpriteTerminat7')[0])
    first, xs, ys = [], [], []
    for label in labels:
        block = source.split('\n' + label + ':')[1].split('\n\n')[0]
        words = []
        for line in block.strip().splitlines():
            if 'dc.w' not in line:
                break
            words.append(lib.asm_number(line.split('dc.w')[1].strip()))
        first.append(len(xs) + 1)
        if words[-2] != 0xFFFF:
            raise ValueError(f'Unterminated snake path {label}')
        xs.extend([*words[2:-2:2], -1])
        ys.extend([*(-value for value in words[3:-2:2]), words[-1]])
    if len(first) != 8:
        raise ValueError('Expected eight FBZ snake platform routes')
    return {'first': first, 'x': xs, 'y': ys}


def prepare(pals):
    lib.CATALOG['snakePaths'] = paths()
    common = [lib.COMMON_SPECS[k] for k in ('ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes')]
    other = [
        ('button', f'{LEVEL}/KosinskiM Art/Button.kosm', f'{COMMON}/Buttons/Map - Button.asm', 0, None),
        ('blaster', f'{COMMON}/Blaster/Blaster.kosm', f'{COMMON}/Blaster/Map - Blaster.asm', 1, None),
        ('squeek', f'{COMMON}/Technosqueek/Technosqueek.kosm',
         f'{COMMON}/Technosqueek/Map - Technosqueek.asm', 1, None),
        ('signpost-stub', f'{COMMON}/Signpost/Stub.nem', f'{COMMON}/Signpost/Map - Signpost Stub.asm', 0, None),
        ('boss-explosion', f'{COMMON}/Boss Explosion/Boss Explosion.nem',
         f'{COMMON}/Boss Explosion/Map - Boss Explosion.asm', 0, None),
    ]
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs([*common, *other], pals, variants=('dry',))
    _scenery(pals)
    _dynamic('giant-ring', 'SS Entry', 'Entry Ring', 'Special Stage Entry Ring', 1, pals)
    _dynamic('giant-ring-flash', 'SS Entry', 'Entry Flash', 'Special Stage Entry Flash', 1, pals)
    _dynamic('signpost', 'Signpost', 'End Signs', 'End Signs', 0, pals)
    for kind, spec in SHEETS.items():
        _sheet(kind, spec, pals)
    pair = [('Squirrel', 'Map - Animals 2.asm'), ('Blue Flicky', 'Map - Animals 1.asm')]
    lib.CATALOG['excludedMappingFrames'] = [lib.emit_animals(pair, pals, ('dry',), 'sonic3k.asm:PLC_Animals_FBZ')]
