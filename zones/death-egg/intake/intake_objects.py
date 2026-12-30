# zones/death-egg/intake/intake_objects.py
# load the death egg sprite banks and expand the light tunnel's straight and circular instructions

import re
import struct

import s3k_assets as lib

LEVEL = 'Levels/DEZ'
COMMON = 'General/Sprites'
MISC = f'{LEVEL}/Nemesis Art/Misc Art.nem'
FIRST = f'{LEVEL}/Nemesis Art/Miniboss.nem'
SECOND = f'{LEVEL}/Nemesis Art/Act 2 Extra Art.nem'
FINAL = f'{LEVEL}/Tiles/Final Boss Act.kosm'
# 8.8 pixels a tick through the light tunnels
TUNNEL_SPEED = 0xC00
FLIP_Y_LABEL = 'flip-y'
FLASH_LABEL = 'boss-flash'
FLASH_ROUTINE = 'sonic3k.asm:sub_7FB92 / sub_7FC0E / word_7FC1A / word_7FC26'
# kinds drawn y-flipped independently of x-flip, plus mine frames on the gravity-boss sheet
FLIP_Y_KINDS = frozenset({
    'spring', 'spikes', 'retractor', 'switch', 'stair', 'lightning', 'conveyor', 'bridge', 'tunnel',
    'spikebonker', 'chainspike', 'still-sprite', 'monitor', 'door',
})
FLIP_Y_FRAMES = {'gravity-boss': frozenset({17, 18})}
# lib.emit supplies these fields from each image and its encoded bytes
IMAGE_FIELDS = {'name', 'path', 'width', 'height', 'pivot', 'sha256', 'bytes', 'rgbaSha256', 'paletteVariants'}
SHEETS = {
    'tilt': ('Tilting Bridge', MISC, 0, 1),
    'carrier': ('Hang Carrier', MISC, 0x10, 1),
    'torpedo': ('Torpedo Launcher', MISC, 0x26, 0),
    'lightning': ('Lightning', MISC, 0x2C, 0),
    'tunnel': ('Tunnel Launcher', MISC, 0x38, 0),
    'halo': ('Transporter Rings', MISC, 0x38, 1),
    'bridge': ('Energy Bridge', MISC, 0xB2, 1),
    'curve': ('Energy Bridge Curved', MISC, 0xB2, 1),
    'conveyor': ('Conveyor Pad', MISC, 0xBB, 1),
    'stair': ('Tilting Bridge', MISC, 0x133, 1),
    'switch': ('Gravity Switch', MISC, 0x143, 1),
    'launcher': ('Levels/FBZ/Misc Object Data/Map - DEZ Player Launcher.asm', FIRST, 0, 1),
    'door': ('Levels/HCZ/Misc Object Data/Map - (&CNZ &DEZ) Door.asm', MISC, 0x1E, 1),
    'lift': ('Lift Pad', FIRST, 6, 1),
    'hover': ('Hover Machine', FIRST, 0x11, 1),
    'bumper': ('Bumper Wall', FIRST, 0x31, 1),
    'puzzle': ('Gravity Puzzle', FIRST, 0x31, 1),
    'retractor': ('Retracting Spring', SECOND, 0, 1),
    'floating': ('Floating Platform', SECOND, 8, 1),
    'red-eye': ('Miniboss', f'{LEVEL}/KosinskiM Art/Miniboss Misc Art.kosm', 0, 1),
    'gravity-boss': ('End Boss', f'{LEVEL}/KosinskiM Art/End Boss.kosm', 0, 1),
    'deck': ('Act 3 Blocks', FINAL, 1, 2),
    'finger': ('Final Boss Misc', f'{LEVEL}/KosinskiM Art/Final Boss Misc Art.kosm', 0, 1),
    'emerald': ('Final Boss Master Emerald', f'{LEVEL}/KosinskiM Art/Final Boss Master Emerald.kosm', 0, 2),
    'debris': ('Final Boss Debris', f'{LEVEL}/KosinskiM Art/Final Boss Debris.kosm', 0, 2),
    'ship': (f'{COMMON}/Robotnik/Map - Robotnik Ship.asm', f'{COMMON}/Robotnik/Ship.nem', 0, 0),
    'runner': (f'{COMMON}/Robotnik/Map - FBZ Robotnik Run.asm', f'{COMMON}/Robotnik/FBZ Robotnik Run.nem', 0, 0),
}


def _needs_flip_y(kind, frame):
    return kind in FLIP_Y_KINDS or frame in FLIP_Y_FRAMES.get(kind, ())


def _emit_object(kind, frame, art, pieces, pals, palette=0, **metadata):
    width, height, pixels, pivot = lib.render_mapping(art, pieces, palette)
    lib.emit_object_variants(f'{kind}-{frame}', width, height, pixels, pals, pivot, ('dry',), (),
                             kind, frame, **metadata)
    return lib.CATALOG['objects'][-1], pixels, pals[0]


def _emit_flip_y(record, pixels, palette):
    width, height, pivot = record['width'], record['height'], record['pivot']
    flipped = lib.flip(pixels, width, height, False, True)
    flipped_pivot = {'x': pivot['x'], 'y': height - pivot['y']}
    if flipped == pixels and flipped_pivot == pivot:
        return None
    twin = f"{record['name']}-{FLIP_Y_LABEL}"
    metadata = {key: value for key, value in record.items() if key not in IMAGE_FIELDS}
    record.setdefault('paletteVariants', {})[FLIP_Y_LABEL] = twin
    emitted = lib.emit('objects', twin, width, height, flipped, palette, flipped_pivot,
                       **{**metadata, 'paletteVariant': FLIP_Y_LABEL, 'flipY': True})
    return emitted, flipped, palette


def _dc_words(source, label):
    parts = source.split('\n' + label + ':', 1)
    if len(parts) != 2:
        raise ValueError(f'Missing {label} in sonic3k.asm')
    tokens = []
    for raw in parts[1].splitlines():
        line = raw.split(';', 1)[0].strip()
        if tokens and not line.startswith('dc.w'):
            break
        if line.startswith('dc.w'):
            tokens.extend(part.strip() for part in line[4:].split(',') if part.strip())
    if not tokens:
        raise ValueError(f'{label} has no dc.w entries')
    return tokens


def _gravity_flash_palette(base_palette):
    # sub_7FB92 / sub_7FC0E swap six line 1 colours on even cooldown ticks and restore Pal_DEZEndBoss on odd ticks
    source = lib.source('sonic3k.asm').decode()
    targets = _dc_words(source, 'word_7FC1A')
    words = [lib.asm_number(token) for token in _dc_words(source, 'word_7FC26')]
    prefix = 'Normal_palette_line_2+'
    if not all(token.startswith(prefix) for token in targets):
        raise ValueError(f'Unexpected gravity boss flash targets: {targets}')
    offsets = [lib.asm_number(token.removeprefix(prefix)) for token in targets]
    if any(offset < 0 or offset >= 32 or offset % 2 for offset in offsets):
        raise ValueError(f'Unexpected gravity boss flash offsets: {offsets}')
    indices = [offset // 2 for offset in offsets]
    if len(set(indices)) != len(indices) or len(words) != 2 * len(indices):
        raise ValueError(f'Unexpected gravity boss flash table shape: {len(indices)} targets, {len(words)} words')
    restore, lit = words[:len(indices)], words[len(indices):]
    boss_words = struct.unpack('>16H', lib.source(f'{LEVEL}/Palettes/End Boss.bin'))
    if any(boss_words[index] != word for index, word in zip(indices, restore, strict=True)):
        raise ValueError('word_7FC26 restore row does not match Levels/DEZ/Palettes/End Boss.bin')
    palette = bytearray(base_palette)
    for index, word in zip(indices, lit, strict=True):
        at = (16 + index) * 3
        palette[at:at + 3] = lib.genesis_rgb(struct.pack('>H', word))
    return bytes(palette)


def _emit_gravity_flash(entries):
    if not entries:
        return
    base_palette = entries[0][2]
    flash_palette = _gravity_flash_palette(base_palette)
    for record, pixels, palette in entries:
        if palette != base_palette:
            raise ValueError(f"{record['name']} does not share the gravity boss palette")
        if lib.sha(lib.rgba_bytes(pixels, flash_palette)) == record['rgbaSha256']:
            continue
        metadata = {key: value for key, value in record.items() if key not in IMAGE_FIELDS}
        lib.emit('objects', f"{record['name']}-flash", record['width'], record['height'], pixels,
                 flash_palette, dict(record['pivot']),
                 **{**metadata, 'paletteVariant': FLASH_LABEL, 'sourcePalette': f'{LEVEL}/Palettes/End Boss.bin',
                    'paletteRoutine': FLASH_ROUTINE})


def _queue_spec_flip_y(specs, pals, flipped):
    by_name = {record['name']: record for record in lib.CATALOG['objects']}
    for kind, art_source, mapping_source, palette, offset in specs:
        if kind not in FLIP_Y_KINDS:
            continue
        art = lib.decompress(art_source)[offset or 0:]
        if kind == 'monitor':
            art = art + bytes(25088 - len(art)) + lib.decompress('General/Sprites/HUD Icon/Sonic Life Icon.nem')
        frames, _ = lib.mapping_frames(mapping_source)
        for frame, pieces in enumerate(frames):
            record = by_name.get(f'{kind}-{frame}')
            if record is None:
                continue
            _, _, pixels, _ = lib.render_mapping(lib.common_frame_art(kind, frame, art), pieces, palette)
            flipped.append((record, pixels, pals[0]))


def _sheet_palettes(kind, pals):
    if kind in ('red-eye', 'gravity-boss'):
        name = 'Miniboss 1' if kind == 'red-eye' else 'End Boss'
        colours = lib.genesis_rgb(lib.source(f'{LEVEL}/Palettes/{name}.bin'))
        return [pals[0][:48] + colours + pals[0][48 + len(colours):]]
    if kind in ('deck', 'finger', 'emerald', 'debris'):
        return lib.palettes(f'{LEVEL}/Palettes/Boss.bin')
    return pals


def _sheet(kind, spec, pals, flipped, flashed):
    label, path, offset, line = spec
    mapping = label if label.endswith('.asm') else f'{LEVEL}/Misc Object Data/Map - {label}.asm'
    pals = _sheet_palettes(kind, pals)
    for i, pieces in enumerate(lib.mapping_frames(mapping)[0]):
        if not pieces or (kind == 'door' and i != 2):
            continue
        bank, base = (FINAL, 1) if kind == 'finger' and i == 30 else (path, offset)
        palette = 1 if kind == 'torpedo' and i == 9 else line
        art = lib.decompress(bank)[base * 32:]
        if kind == 'retractor':
            # the housing and spring head share a mapping across two resident pattern banks
            art = art.ljust((0x494 - 0x332) * 32, b'\0') + lib.decompress(lib.COMMON_SPECS['spring'][1])
        emitted = _emit_object(kind, i, art, pieces, pals, palette,
                               sourceArt=bank, artTileOffset=base, sourceMapping=mapping, sourceFrame=i)
        if kind == 'gravity-boss':
            flashed.append(emitted)
        if _needs_flip_y(kind, i):
            flipped.append(emitted)


def _place(position, pixel):
    # a word move to x_pos or y_pos replaces the pixel and keeps the fraction below it
    return pixel << 16 | position & 0xFFFF


def _waypoint(dx, dy):
    # DEZLightTunnel_SetupWaypoint gives the longer axis $C00 and fits the other to the same time, rounding toward zero
    horizontal = abs(dx) > abs(dy)
    long, short = (dx, dy) if horizontal else (dy, dx)
    duration = (abs(long) << 16) // TUNNEL_SPEED
    if duration > 0x7FFF:
        raise ValueError(f'DEZ tunnel waypoint {dx},{dy} overflows its travel time')
    fast = -TUNNEL_SPEED if long < 0 else TUNNEL_SPEED
    slow = (abs(short) << 16) // duration if short else 0
    slow = -slow if short < 0 else slow
    vx, vy = (fast, slow) if horizontal else (slow, fast)
    return vx, vy, duration >> 8


def _straight(points, x, y, left, top):
    # the last tick snaps to the waypoint in place of a move, so the fraction carries into the next instruction
    vx, vy, ticks = _waypoint(left - (x >> 16), top - (y >> 16))
    for _ in range(ticks - 1):
        x, y = x + (vx << 8), y + (vy << 8)
        points.append((x >> 16, y >> 16))
    points.append((left, top))
    return _place(x, left), _place(y, top), (vx / 256, -vy / 256)


def _curve(points, x, y, first, second, sines):
    mode, step = first >> 8 & 127, first & 255
    angle, end = second >> 8, second & 255
    if mode > 3:
        raise ValueError(f'DEZ tunnel curve has no mode {mode}')
    # GetSineCosine's 8.8 values shift right, so negative offsets round down
    shift = 2 if mode == 1 else 1
    quadrant = (angle + 32) & 192
    left = (x >> 16) - (sines[quadrant] >> shift)
    top = (y >> 16) - (sines[quadrant + 64] >> shift if mode < 2 else 0)
    # the origin is stored over both fractions at $12 and $16, and later straight moves add to it
    x, y = x & ~0xFFFF | left & 0xFFFF, y & ~0xFFFF | top & 0xFFFF
    for _ in range(256):
        x = _place(x, left + (sines[angle] >> shift))
        if mode < 2:
            y = _place(y, top + (sines[angle + 64] >> shift))
        else:
            y += (3 if mode == 2 else -3) << 16
        points.append((x >> 16, y >> 16))
        if angle == end:
            return x, y
        angle = (angle + step) % 256
    raise ValueError('DEZ tunnel arc misses its exit')


def _route(source, label, sines):
    data = source.split('\n' + label + ':')[1].splitlines()
    count = lib.asm_number(data[0].split('dc.w')[1].strip())
    instructions = data[1:count + 1]
    if count < 2 or len(instructions) != count or any(not row.lstrip().startswith('dc.w') for row in instructions):
        raise ValueError(f'{label} has an invalid or incomplete tunnel row count ({count})')
    rows = [[lib.asm_number(value.strip()) for value in row.split('dc.w')[1].split(',')]
            for row in instructions]
    points = [tuple(rows[0])]
    x, y = [value << 16 for value in rows[0]]
    exit_speed = None
    for first, second in rows[1:]:
        if first >= 0x8000:
            x, y = _curve(points, x, y, first, second, sines)
            exit_speed = None
        else:
            x, y, exit_speed = _straight(points, x, y, first, second)
    if exit_speed is None:
        raise ValueError(f'{label} has no final straight waypoint')
    return points, exit_speed


def paths():
    source = lib.source('sonic3k.asm').decode()
    table = source.split('\nDEZTunnelPaths:')[1].split('SSCompressedLayoutPtrs:')[0]
    labels = re.findall(r'dc\.l\s+(word_\w+)', table)
    # 256 sines and the 64 more that a cosine reads past them
    sines = struct.unpack('>320h', lib.source('Levels/Misc/sine.bin'))
    first, last, xs, ys, vx, vy = [], [], [], [], [], []
    if len(labels) != 8:
        raise ValueError('Expected eight light tunnel pointers')
    for label in labels:
        first.append(len(xs) + 1)
        points, (exit_x, exit_y) = _route(source, label, sines)
        vx.append(exit_x)
        vy.append(exit_y)
        for x, y in points:
            xs.append(x)
            ys.append(-y)
        last.append(len(xs))
    return {'first': first, 'last': last, 'x': xs, 'y': ys, 'exit_x': vx, 'exit_y': vy}


def _sign(pals):
    folder = f'{COMMON}/Signpost'
    data, mapping, loads = f'{folder}/End Signs.unc', f'{folder}/Map - End Signs.asm', f'{folder}/DPLC - End Signs.asm'
    art, (frames, _) = lib.source(data), lib.mapping_frames(mapping)
    patterns = lib.dplc_frames(loads, object_format=True)
    for i, pieces in enumerate(frames):
        if pieces:
            bank = lib.dplc_art(art, patterns[i], object_format=True)
            lib.emit_object('signpost', i, bank, pieces, pals, 0, ('dry',), sourceArt=data, sourceMapping=mapping,
                            sourceDplc=loads, sourceFrame=i)


def prepare(pals):
    lib.CATALOG['tunnelPaths'] = paths()
    specs = [lib.COMMON_SPECS[k] for k in ('ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes')]
    for name in ('Spikebonker', 'Chainspike'):
        specs.append((name.lower(), f'{COMMON}/{name}/{name}.kosm', f'{COMMON}/{name}/Map - {name}.asm', 1, None))
    specs += [
        ('signpost-stub', f'{COMMON}/Signpost/Stub.nem', f'{COMMON}/Signpost/Map - Signpost Stub.asm', 0, None),
        ('boss-explosion', f'{COMMON}/Boss Explosion/Boss Explosion.nem',
         f'{COMMON}/Boss Explosion/Map - Boss Explosion.asm', 0, None),
    ]
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs(specs, pals, variants=('dry',))
    flipped, flashed = [], []
    _queue_spec_flip_y(specs, pals, flipped)
    _sign(pals)
    for kind, spec in SHEETS.items():
        _sheet(kind, spec, pals, flipped, flashed)
    mapping = 'Levels/Misc/Map - Still Sprites.asm'
    frames = lib.mapping_frames(mapping)[0]
    for i in (48, 49, 50):
        offset = 0x38 if i == 50 else 0xB2
        flipped.append(_emit_object('still-sprite', i, lib.decompress(MISC)[offset * 32:], frames[i], pals, 1,
                                    sourceArt=MISC, sourceMapping=mapping, sourceFrame=i, artTileOffset=offset))
    pair = [('Squirrel', 'Map - Animals 2.asm'), ('Chicken', 'Map - Animals 1.asm')]
    lib.CATALOG['excludedMappingFrames'] = [lib.emit_animals(pair, pals, ('dry',), 'sonic3k.asm:PLC_Animals_DEZ')]
    for record, pixels, palette in flipped:
        twin = _emit_flip_y(record, pixels, palette)
        if twin is not None and record['kind'] == 'gravity-boss':
            flashed.append(twin)
    _emit_gravity_flash(flashed)
