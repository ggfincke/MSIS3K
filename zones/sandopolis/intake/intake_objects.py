# zones/sandopolis/intake/intake_objects.py
# decode desert machinery, badniks and both boss assemblies

import re

import s3k_assets as lib

ZONE = 'Levels/SOZ'
COMMON = 'General/Sprites'
MISC = f'{ZONE}/Nemesis Art/Misc Art.nem'
EXTRA = f'{ZONE}/Nemesis Art/Act 2 Extra Art.nem'
LEVEL = f'{ZONE}/Tiles/Primary.kosm'
DRY = ('dry',)
TRANSFORMATIONS = [
    'SOZ object mappings use the art tile offsets from sonic3k.asm. Level art starts at tile 1. '
    'The eight animated children of the Guardian are composited with their parent using off_7716E.',
    'Entry rings, flashes, ghosts and signs are rendered after their object DPLC loads.',
]
SHEETS = {
    'bridge': ('Collapsing Bridge', LEVEL, 1, 2),
    'rock': ('Pushable Rock', MISC, 0x8C, 2),
    'vine': ('Spring Vine', MISC, 0, 2),
    'sand-block': ('Spawning Sand Blocks', f'{ZONE}/Nemesis Art/Tile.nem', 0, 2),
    'sand-wall': ('Rising Sand Wall', MISC, 0x69, 2),
    'light': ('Light Switch', EXTRA, 0, 0),
    'pillar': ('Floating Pillar', LEVEL, 1, 2),
    'swing': ('Swinging Platform', LEVEL, 1, 2),
    'sand-rock': ('Breakable Sand Rock', MISC, 0x10, 2),
    'switch': ('Push Switch', MISC, 0x8C, 2),
    'door': ('Door', MISC, 0x8C, 2),
    'cork': ('Sand Cork', EXTRA, 14, 2),
    'wire': ('Rapel Wire', MISC, 0x48, 2),
    'ledge': ('Solid Sprites', LEVEL, 1, 2),
    'pyramid-door': ('Act 1 End Door', LEVEL, 0x29, 2),
    'guardian-dust': ('Miniboss Landing Dust', f'{ZONE}/KosinskiM Art/Sand Particles.kosm', 0, 2),
    'egg-golem': ('End Boss', f'{ZONE}/KosinskiM Art/End Boss.kosm', 0, 1),
    'golem-body': ('End Boss Body', LEVEL, 1, 0),
}
# only the SOZ frames of the shared sheets
OTHER = [
    ('wall', MISC, 'Levels/CNZ/Misc Object Data/Map - (&SOZ) Breakable Wall.asm', 0xC3, 2, [0, 4]),
    ('still-sprite', LEVEL, 'Levels/Misc/Map - Still Sprites.asm', 1, 2, [46]),
    ('still-sprite', EXTRA, 'Levels/Misc/Map - Still Sprites.asm', 0, 0, [47]),
    ('stream', MISC, 'Levels/Misc/Map - Animated Still Sprites.asm', 0x46, 2, range(14, 30)),
    ('skorp', f'{COMMON}/Skorp/Skorp.kosm', f'{COMMON}/Skorp/Map - Skorp.asm', 0, 1, None),
    ('sandworm', f'{COMMON}/Sandworm/Sandworm.kosm', f'{COMMON}/Sandworm/Map - Sandworm.asm', 0, 1, None),
    ('rockn', f"{COMMON}/Rockn/Rock'n.kosm", f"{COMMON}/Rockn/Map - Rock'n.asm", 0, 1, None),
    ('capsule', f'{COMMON}/Egg Capsule/Egg Capsule.nem', f'{COMMON}/Egg Capsule/Map - Egg Capsule.asm', 0, 0,
     [0, 1, 5, 12]),
    ('signpost-stub', f'{COMMON}/Signpost/Stub.nem', f'{COMMON}/Signpost/Map - Signpost Stub.asm', 0, 0, [0]),
    ('boss-explosion', f'{COMMON}/Boss Explosion/Boss Explosion.nem',
     f'{COMMON}/Boss Explosion/Map - Boss Explosion.asm', 0, 0, None),
    ('ship', f'{COMMON}/Robotnik/Ship.nem', f'{COMMON}/Robotnik/Map - Robotnik Ship.asm', 0, 0, [10]),
]
DPLC = [
    ('giant-ring', 'SS Entry', 'Entry Ring', 'Special Stage Entry Ring', 1),
    ('giant-ring-flash', 'SS Entry', 'Entry Flash', 'Special Stage Entry Flash', 1),
    ('signpost', 'Signpost', 'End Signs', 'End Signs', 0),
    ('ghost', 'SOZ Ghosts', 'SOZ Ghosts', 'SOZ Ghosts', 1),
]


def _palette(pals, name):
    raw = lib.source(f'{ZONE}/Palettes/{name}.bin')
    if len(raw) != 32:
        raise ValueError(f'palette {name} must be 32 bytes, got {len(raw)}')
    line = lib.genesis_rgb(raw)
    return [pals[0][:48] + line + pals[0][96:]]


def sheets(pals):
    specs = [(kind, path, f'{ZONE}/Misc Object Data/Map - {name}.asm', offset, line, None)
             for kind, (name, path, offset, line) in SHEETS.items()]
    for kind, path, mapping, offset, line, used in [*specs, *OTHER]:
        art = lib.decompress(path)
        if kind in ('swing', 'pillar'):
            art = lib.vram_image([(0, art), (0x3C9, lib.decompress(MISC)),
                                  (0x494, lib.decompress(f'{COMMON}/Level Misc/SpikesSprings.nem'))])
        if offset < 0 or offset * 32 >= len(art):
            raise ValueError(f'{kind} art tile offset {offset} outside art ({len(art)} bytes)')
        art = art[offset * 32:]
        frames, _ = lib.mapping_frames(mapping)
        # frame zero is a hardware sprite mask. the visible door is frame one
        if kind == 'pyramid-door':
            used = [1]
        # the anchor subtracts 60 tiles from the wire's base, carrying into the flip and palette bits
        if kind == 'wire':
            if len(frames) <= 32 or not frames[32]:
                raise ValueError('wire mapping missing frame 32 anchor')
            anchor = [*frames[32][0][:2], 0, 0, *frames[32][0][4:]]
            lib.emit_object(kind, 32, lib.decompress(MISC)[12 * 32:], [anchor], pals, 2, DRY,
                            sourceArt=MISC, sourceMapping=mapping, artTileOffset=12)
            used = [*range(32), *range(33, 39)]
        colours = _palette(pals, 'End Boss 1') if kind == 'egg-golem' else pals
        selected = range(len(frames)) if used is None else used
        for frame in selected:
            if not 0 <= frame < len(frames):
                raise ValueError(f'{kind} frame {frame} out of range 0..{len(frames) - 1}')
            if frames[frame]:
                lib.emit_object(kind, frame, art, frames[frame], colours, line, DRY,
                                sourceArt=path, sourceMapping=mapping, artTileOffset=offset)


def dynamic(pals):
    for kind, folder, name, loads, line in DPLC:
        base = f'{COMMON}/{folder}'
        path, mapping, cues = f'{base}/{name}.unc', f'{base}/Map - {name}.asm', f'{base}/DPLC - {loads}.asm'
        art = lib.source(path)
        frames, _ = lib.mapping_frames(mapping)
        banks = lib.dplc_frames(cues, object_format=True)
        if len(banks) != len(frames):
            raise ValueError(f'{kind} DPLC frame count {len(banks)} != mapping count {len(frames)}')
        for frame, pieces in enumerate(frames):
            if pieces:
                tiles = lib.dplc_art(art, banks[frame], object_format=True)
                lib.emit_object(kind, frame, tiles, pieces, pals, line, DRY,
                                sourceArt=path, sourceMapping=mapping, sourceDplc=cues)


def _guardian_parts():
    text = lib.source('sonic3k.asm').decode()
    if 'off_7716E:' not in text or 'sub_772BE:' not in text:
        raise ValueError('Guardian part table anchors missing')
    table = text.split('off_7716E:', 1)[1].split('sub_772BE:', 1)[0]
    layers = []
    for label in re.findall(r'dc\.w\s+(byte_\w+)-off_7716E', table):
        if label + ':' not in table:
            raise ValueError(f'Guardian layer label {label} missing')
        rows = re.findall(r'dc\.b\s+([^\n;]+)', table.split(label + ':', 1)[1])[:10]
        parsed = [[int(n.strip().replace('$', '0x'), 0) for n in row.split(',')] for row in rows]
        if any(len(entry) != 4 or not -128 <= entry[0] <= 127 or not -128 <= entry[1] <= 127
               or entry[2] < 0 or entry[3] not in (0, 1) for entry in parsed):
            raise ValueError(f'Guardian part row malformed in {label}')
        layers.append(parsed)
    if len(layers) != 8 or any(len(layer) != 10 for layer in layers):
        raise ValueError('Guardian part table changed')
    return layers


def guardian(pals):
    path = f'{ZONE}/KosinskiM Art/Miniboss.kosm'
    mapping = f'{ZONE}/Misc Object Data/Map - Miniboss.asm'
    art = lib.decompress(path)
    frames, _ = lib.mapping_frames(mapping)
    if len(frames) <= 25:
        raise ValueError(f'Guardian mapping missing pose frames: {len(frames)}')
    layers = _guardian_parts()
    # loc_76CCE and loc_76DD6 keep the parent's eye independent of the children's pose
    # sub_770EA moves the parent ahead of its children left of $4200. the second 19 repeat the poses in that order
    for variant in range(38):
        sand, base = divmod(variant, 19)
        pose = base % 10
        parent = 25 if pose == 9 else base // 10
        pieces = []
        for layer in layers:
            dx, dy, frame, flip = layer[pose]
            if not 0 <= frame < len(frames):
                raise ValueError(f'Guardian part frame {frame} out of range 0..{len(frames) - 1}')
            for y, size, hi, lo, xhi, xlo in frames[frame]:
                x = xhi * 256 + xlo
                if flip:
                    x = -x - ((size >> 2) + 1) * 8
                    hi ^= 8
                x += dx
                pieces.append([(y + dy) % 256, size, hi, lo, (x >> 8) % 256, x % 256])
        # render_mapping paints back to front. the $280 children precede the $300 parent in the sprite table
        # over the sand they all share $80, where the parent queues first
        pieces = [*frames[parent], *pieces] if sand else [*pieces, *frames[parent]]
        lib.emit_object('guardian', variant, art, pieces, _palette(pals, 'Miniboss Main'), 1, DRY,
                        sourceArt=path, sourceMapping=mapping, sourceRoutine='sonic3k.asm:sub_7710C')


def prepare(pals):
    shared = ['ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes']
    gaps = lib.render_object_specs([lib.COMMON_SPECS[k] for k in shared], pals, variants=DRY)
    lib.CATALOG['objectIntakeGaps'] = gaps
    if gaps:
        raise ValueError(f'shared object intake gaps: {gaps}')
    sheets(pals)
    dynamic(pals)
    guardian(pals)
    excluded = lib.emit_animals([('Rabbit', 'Map - Animals 5.asm'), ('Chicken', 'Map - Animals 1.asm')],
                                pals, DRY, 'sonic3k.asm:PLC_Animals_SOZ / byte_2C7BA')
    lib.CATALOG['excludedMappingFrames'] = [excluded]
