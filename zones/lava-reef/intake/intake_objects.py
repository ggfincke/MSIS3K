# zones/lava-reef/intake/intake_objects.py
# resolve each mapping to the pattern bank and palette loaded by its object routine

import s3k_assets as lib

LEVEL = 'Levels/LRZ'
COMMON = 'General/Sprites'
MISC = f'{LEVEL}/Nemesis Art/Misc Art.nem'
SECOND = f'{LEVEL}/Nemesis Art/Act 2 Misc Art.nem'
KOS = f'{LEVEL}/KosinskiM Art'
DRY = ('dry',)
# level tile offsets are absolute in the combined bank, sprite offsets are relative to the plc
SHEETS = [
    ('rock', 'Breakable Rock', 1, 0xD3, 2, [8, 9, 10]),
    ('crystal', 'Breakable Rock 2', SECOND, 0, 3, [11]),
    ('wall', 'Breakable Wall', SECOND, 0, 3, [0]),
    ('bridge', 'Collapsing Platform', 2, 0x90, 2, [0]),
    ('crust', 'Collapsing Bridge', 1, 0xD3, 2, [8]),
    ('sink', 'Sinking Rock', 1, 0xD3, 2, [0]),
    ('stalactite', 'Falling Spike', MISC, 0, 2, [0]),
    ('door', 'Door', MISC, 0, 2, [0]),
    ('cold-door', 'Door', 2, 0x90, 2, [1]),
    ('gate', 'Big Door', MISC, 0, 2, [0]),
    ('fireball', 'Fireball Launcher', MISC, 0, 0, [0, 1]),
    ('launcher', 'Fireball Launcher', MISC, 0, 3, [2]),
    ('switch', 'Button Horizontal', MISC, 0, 3, [0, 1]),
    ('cold-switch', 'Button Horizontal', SECOND, 0, 1, [2, 4]),
    ('trigger', 'Shooting Trigger', MISC, 0, 3, [0, 1]),
    ('elevator', 'Dash Elevator', MISC, 0, 0, range(3)),
    ('waterfall', 'Lava Fall', 1, 0xD3, 2, [0]),
    ('pendulum', 'Swinging Spike Ball', MISC, 0, 1, [0, 1]),
    ('cold-pendulum', 'Swinging Spike Ball', SECOND, 0, 1, [2, 3]),
    ('press', 'Smashing Spike Platform', MISC, 0, 2, range(9)),
    ('ball', 'Spike Ball', f'{LEVEL}/Nemesis Art/Big Spike Ball.nem', 0, 1, range(3)),
    ('chain', 'Chained Platforms', SECOND, 0, 1, [0]),
    ('burner', 'Flamethrower', 2, 0x90, 1, [6, 7]),
    ('flame', 'Flamethrower', SECOND, 0, 1, range(6)),
    ('orbit', 'Orbiting Spike Ball', SECOND, 0, 1, [0]),
    ('block', 'Solid Moving Platforms', 2, 0x90, 2, [0, 1]),
    ('turbine', 'Turbine', f'{LEVEL}/Nemesis Art/Act 2 Spinning Drum.nem', 0, 1, range(9)),
    ('button', 'Button', MISC, 0, 3, [0, 1]),
    ('cold-button', 'Button', SECOND, 0x1C, 1, [0, 1]),
    ('cannon', 'Spike Ball Launcher', SECOND, 0, 1, range(5)),
    ('crusher', 'Rock Crusher', f'{KOS}/Rock Crusher.kosm', 0, 1, range(3)),
    ('hand', 'Miniboss', f'{KOS}/Miniboss.kosm', 0, 1, range(1, 20)),
    ('boulder', 'Knuckles Boulder', f'{KOS}/Knuckles Boulder.kosm', 0, 1, [0]),
    ('missile', 'Act 3 Autoscroll', f'{KOS}/Autoscroll.kosm', 0, 1, range(18)),
    ('raft', 'Act 3 Platform', 3, 1, 3, range(6)),
    ('submarine', 'End Boss', f'{KOS}/End Boss.kosm', 0, 1, range(18)),
]
OTHER = [
    ('escape-bridge', 'Levels/HPZ/Misc Object Data/Map - Collapsing Bridge.asm', 3, 1, 2, [0]),
    ('plank', 'Levels/Misc/Map - Tension Bridge.asm', 1, 0x113, 3, [0, 1]),
    ('still-sprite', 'Levels/Misc/Map - Still Sprites.asm', 1, 0xD3, 2, [34]),
    ('still-sprite', 'Levels/Misc/Map - Still Sprites.asm', MISC, 0, 1, range(35, 39)),
    ('scenery', 'Levels/Misc/Map - Animated Still Sprites.asm', 1, 0xD3, 2, [9, 10]),
    ('scenery', 'Levels/Misc/Map - Animated Still Sprites.asm', SECOND, 0, 1, [11, 12, 13]),
    ('segment', f'{COMMON}/Fireworm/Map - Fireworm Segments.asm',
     f'{COMMON}/Fireworm/Fireworm Segments.kosm', 0, 1, range(1, 7)),
    ('capsule', f'{COMMON}/Egg Capsule/Map - Egg Capsule.asm', f'{COMMON}/Egg Capsule/Egg Capsule.nem',
     0, 0, [0, 1, 5, 12]),
]


def _colours(pals, name):
    line = lib.genesis_rgb(lib.source(f'{LEVEL}/Palettes/{name}.bin'))
    return [pals[0][:48] + line + pals[0][48 + len(line):]]


def _sheets(pals):
    banks = {}
    sources = {}
    for act, source in enumerate(('Act 1', 'Act 2', 'Boss'), 1):
        zone = 'LRZ' if act < 3 else 'HPZ'
        sources[act] = [f'Levels/{zone}/Tiles/Primary.kosm', f'{LEVEL}/Tiles/{source} Secondary.kosm']
        banks[act] = lib.terrain_art(*sources[act], [])
    specs = [(kind, f'{LEVEL}/Misc Object Data/Map - {name}.asm', *params) for kind, name, *params in SHEETS]
    cold = lib.palettes('Levels/LRZ/Palettes/2.bin')
    arena = lib.palettes('Levels/LRZ/Palettes/Boss Act Fire.bin')
    special = {'crusher': _colours(pals, 'Rock Crusher'), 'hand': _colours(pals, 'Miniboss 1'),
               'submarine': _colours(arena, 'End Boss'), 'missile': arena, 'boulder': cold}
    for kind, mapping, bank, offset, line, used in [*specs, *OTHER]:
        tiles = banks[bank] if isinstance(bank, int) else lib.decompress(bank)
        art = [bank] if isinstance(bank, str) else sources[bank]
        if kind == 'press':
            art.append(f'{LEVEL}/Nemesis Art/Spike Crush.nem')
            tiles += lib.decompress(art[-1])
        frames, _ = lib.mapping_frames(mapping)
        colours = special.get(kind, arena if bank == 3 else cold if bank in (2, SECOND) else pals)
        for i in used:
            lib.emit_object(kind, i, tiles[offset * 32:], frames[i], colours, line, DRY, sourceMapping=mapping,
                            sourceArt=art[0] if len(art) == 1 else art, artTileOffset=offset)


def _rival(pals):
    # CutsceneKnux_LRZ2 uses the player mappings and pattern loads with the cutscene palette
    root = f'{COMMON}/Knuckles'
    data, mapping, loads = f'{root}/Art/Knuckles.unc', f'{root}/Map - Knuckles.asm', f'{root}/DPLC - Knuckles.asm'
    palette = lib.genesis_rgb(lib.source(f'{root}/Cutscene/Pal.bin'))
    art, (frames, _) = lib.source(data), lib.mapping_frames(mapping)
    patterns = lib.dplc_frames(loads)
    for i in (0x56, *range(0xD8, 0xDF)):
        tiles = lib.dplc_art(art, patterns[i])
        lib.emit_object('rival', i, tiles, frames[i], [palette + pals[0][48:]], 0, DRY, sourceArt=data,
                        sourceMapping=mapping, sourceDplc=loads, sourceFrame=i)


def _life_icons(pals):
    icons = lib.load_module(lib.PROJECT / 'tools/media/prepare-oneup-assets.py')
    mapping = lib.COMMON_SPECS['monitor'][2]
    pieces = lib.mapping_frames(mapping)[0][icons.ONEUP_FRAME]
    for character in icons.CHARACTERS:
        palette = icons.character_palette(pals[0], character, icons.knuckles_dry_rgb())
        tiles = lib.common_frame_art('monitor', icons.ONEUP_FRAME, icons.monitor_art(character))
        width, height, pixels, pivot = lib.render_mapping(tiles, pieces, 0)
        lib.emit('objects', f'lrz-oneup-{character}', width, height, pixels, palette, pivot, kind='life-icon',
                 character=character, wet=False, frame=icons.ONEUP_FRAME, sourceMapping=mapping,
                 sourceArt=[icons.MONITOR_ART, icons.ICONS[character]])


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


def prepare(pals):
    lib.CATALOG['tunnels'] = tunnels()
    common = [lib.COMMON_SPECS[k] for k in ('ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes')]
    extra = [
        ('signpost-stub', f'{COMMON}/Signpost/Stub.nem', f'{COMMON}/Signpost/Map - Signpost Stub.asm', 0, None),
        ('iwamodoki', f'{COMMON}/Iwamodoki/Iwamodoki.kosm', f'{COMMON}/Iwamodoki/Map - Iwamodoki.asm', 0, None),
        ('toxomister', f'{COMMON}/Toxomister/Toxomister.kosm', f'{COMMON}/Toxomister/Map - Toxomister.asm', 1, None),
        ('boss-explosion', f'{COMMON}/Boss Explosion/Boss Explosion.nem',
         f'{COMMON}/Boss Explosion/Map - Boss Explosion.asm', 0, None),
    ]
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs([*common, *extra], pals, variants=DRY)
    _sheets(pals)
    _rival(pals)
    _life_icons(pals)
    _dynamic('giant-ring', 'SS Entry', 'Entry Ring', 'Special Stage Entry Ring', 1, pals)
    _dynamic('giant-ring-flash', 'SS Entry', 'Entry Flash', 'Special Stage Entry Flash', 1, pals)
    _dynamic('signpost', 'Signpost', 'End Signs', 'End Signs', 0, pals)
    _dynamic('fireworm', 'Fireworm', 'Fireworm', 'Fireworm', 1, pals)
    pair = [('Blue Flicky', 'Map - Animals 1.asm'), ('Chicken', 'Map - Animals 1.asm')]
    lib.CATALOG['excludedMappingFrames'] = [lib.emit_animals(pair, pals, DRY, 'sonic3k.asm:PLC_Animals_LRZ')]


def tunnels():
    import re

    source = lib.source('sonic3k.asm').decode()
    routes = {'x': [], 'y': [], 'end': [], 'starts': [], 'ends': []}
    heights = []
    for label, size in [('byte_4248A', 128), ('byte_4250A', 64)]:
        body = source.split(f'\n{label}:', 1)[1].split('\n\t\teven', 1)[0].split('\nbyte_', 1)[0]
        table = [int(token.strip().replace('$', '0x'), 0) for line in body.splitlines()
                 if 'dc.b' in line for token in line.split('dc.b')[1].split(',')]
        if len(table) != size:
            raise ValueError(f'Unexpected LRZ corkscrew table {label}')
        heights += table
    routes['curve'] = heights
    for code in range(0x15, 0x1A):
        body = source.split(f'\nAutoTunnel_{code:X}:', 1)[1]
        body = body.split('AutoTunnel_', 1)[0].split('SpriteTerminatB:', 1)[0]
        words = [int(token, 16) for token in re.findall(r'\$([\dA-F]+)', body)]
        if words[0] != (len(words) - 1) * 2:
            raise ValueError(f'Unexpected LRZ tunnel path {code}')
        points = list(zip(words[1::2], words[2::2], strict=True))
        routes['starts'].append(len(routes['x']) + 1)
        for (x, y), (tx, ty) in zip(points, points[1:]):
            ticks = max(1, max(abs(tx - x), abs(ty - y)) // 16)
            for tick in range(ticks):
                routes['x'].append(round(x + (tx - x) * tick / ticks))
                routes['y'].append(-round(y + (ty - y) * tick / ticks))
                routes['end'].append(0)
        routes['x'].append(points[-1][0])
        routes['y'].append(-points[-1][1])
        routes['ends'].append(len(routes['x']))
        routes['end'][routes['starts'][-1] - 1] = 1
        routes['end'].append(1)
    return routes
