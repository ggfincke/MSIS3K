# zones/launch-base/intake/intake_riders.py
# prepare the lift turns, rolling drum banks and overhead grips for launch base's riders

import json
import re

import s3k_assets as lib

PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_riders.py', 'TRANSFORMATIONS', list)
TWIST = lib.read_original('zones/launch-base/intake/intake_riders.py', 'TWIST', tuple)
FLIP = lib.read_original('zones/launch-base/intake/intake_riders.py', 'FLIP', tuple)
SCALE = 1.0625
OWNER = 'launch-base-riders'
SHEET_HASH = lib.read_original('zones/launch-base/intake/intake_riders.py', 'SHEET_HASH', str)
RECORDS = ('sonic', 'sounds', 'riderCostumes')
ROLES = ('animations', 'riderAnimations')


def merge_polish(parts):
    """Combine per-unit records and named animations in intake order, rejecting ambiguous ownership."""
    merged = {}
    seen = {}
    for part in parts:
        for section, value in part.items():
            if section in RECORDS:
                records = merged.setdefault(section, [])
                names = seen.setdefault(section, set())
                for record in value:
                    if record['name'] in names:
                        raise ValueError(f'duplicate {section} record {record["name"]}')
                    names.add(record['name'])
                    records.append(record)
            elif section in ROLES:
                roles = merged.setdefault(section, {})
                if overlap := roles.keys() & value.keys():
                    raise ValueError(f'duplicate {section} roles {sorted(overlap)}')
                roles.update(value)
            elif section in merged:
                raise ValueError(f'duplicate Launch Base polish section {section}')
            else:
                merged[section] = value
    return merged


def _animation(actor, role, *, ticks=1, mirrored=True):
    animation = {'right': [], 'ticksPerFrame': ticks, 'owner': OWNER}
    if mirrored:
        animation['left'] = []
    section = 'animations' if actor == 'sonic' else 'riderAnimations'
    key = role if actor == 'sonic' else f'{actor}_{role}'
    POLISH[section][key] = animation
    return animation


def _emit(actor, name, image, pivot, metadata):
    section = 'sonic' if actor == 'sonic' else 'riderCostumes'
    return PLAYER.emit(POLISH, lib.ZONE / 'assets/polish', section, name, *image,
                       pivot, owner=OWNER, **metadata)


def _maps(path, actor, frames):
    # later super sonic frames contain assembly expressions; decode only the referenced piece tables
    source = lib.source(path).decode()
    refs = re.findall(r'dc\.w\s+(\w+)-Map_' + actor + '_', source)
    parts = re.split(r'(?m)^(\w+):', source)
    labels = dict(zip(parts[1::2], parts[2::2], strict=True))
    result = {}
    for frame in frames:
        entries, _ = lib.mapping_stream(labels[refs[frame]])
        count = int(entries[0][1].replace('$', '0x'), 0)
        values = [value for kind, value in entries[1:] if kind == 'b']
        if not count or len(values) != count * 6:
            raise ValueError(f'incomplete rider mapping in {path} at frame {frame}')
        result[frame] = [values[n:n + 6] for n in range(0, len(values), 6)]
    return result


def _palettes(actor, pals):
    if actor != 'knuckles':
        return pals
    # loadwaterpalette patches colors 2 through 4 of line zero from the zone's six-byte entry
    dry = lib.genesis_rgb(lib.source('General/Sprites/Knuckles/Palettes/Main.bin'))
    patch = lib.source('Levels/Misc/Palettes/Water Knuckles Patch.bin')[36:42]
    return [dry + pals[0][48:], pals[1][:6] + lib.genesis_rgb(patch) + pals[1][15:]]


def _native(actor, pals):
    title = actor.title()
    base = f'General/Sprites/{title}'
    art_path, mapping, plc = (f'{base}/{name}' for name in
                              (f'Art/{title}.unc', f'Map - {title}.asm', f'DPLC - {title}.asm'))
    art, cues = lib.source(art_path), lib.dplc_frames(plc)
    maps = _maps(mapping, title, set(TWIST) | set(range(0x31, 0x49)))
    frames = {frame: lib.render_mapping(lib.dplc_art(art, cues[frame]), pieces) for frame, pieces in maps.items()}
    palettes = _palettes(actor, pals)
    radius = 15 if actor == 'tails' else 19

    def costume(role, cell, frame, flip_x, flip_y):
        w, h, pixels, point = frames[frame]
        pixels = lib.flip(pixels, w, h, flip_x, flip_y)
        pivot = {'x': w - point['x'] if flip_x else point['x'],
                 'y': (h - point['y'] if flip_y else point['y']) + radius / SCALE}
        name = f'lbz-{actor}-{role}-{cell}'
        meta = dict(kind=role, sourceFrame=frame, sourceArt=art_path, sourceMapping=mapping, sourceDplc=plc,
                    flipX=bool(flip_x), flipY=bool(flip_y))
        for wet, palette in enumerate(palettes):
            _emit(actor, ('lbz-wet-' if wet else '') + name, (w, h, lib.rgba_bytes(pixels, palette)), pivot, meta)
        return name

    turn = _animation(actor, 'liftTurn', mirrored=False)
    for cell, (frame, flip_x) in enumerate(zip(TWIST, FLIP, strict=True)):
        turn['right'].append(costume('liftTurn', cell, frame, flip_x, False))
    drum = _animation(actor, 'twirl')
    for frame in range(0x31, 0x49):
        for side in ('right', 'left'):
            name = costume('twirl', f'{frame}-{side}', frame, side == 'left', frame < 0x3D)
            drum[side].append(name)


def _sonic_turn():
    path = lib.PLAYER_REF / 'polish/column-twirl-v16.png'
    source_hash = lib.sha(path.read_bytes())
    frames = list(PLAYER.column_twirl_frames(PLAYER.read_png(path)))
    turn = _animation('sonic', 'liftTurn', mirrored=False)
    # map one complete turn onto the lift's twelve angle slots
    for cell in range(len(TWIST)):
        index, w, h, pixels, crop, pivot = frames[(cell * len(frames) + len(TWIST) // 2) // len(TWIST)]
        name = _emit('sonic', f'lbz-sonic-liftTurn-{cell}', (w, h, pixels), pivot,
                     dict(kind='liftTurn', frame=index, sourcePath=lib.rel(path), sourceSha256=source_hash, sourceCrop=crop))
        turn['right'].append(name)


def _sonic_drum():
    path = lib.PROJECT / 'assets/player/pose-sheets/sonic-ramp.png'
    source = PLAYER.read_png(path)
    source_hash = lib.sha(path.read_bytes())
    cell_width = source[0] // 12
    drum = _animation('sonic', 'twirl')
    for frame in range(0x31, 0x49):
        index = (frame - 0x31) % 12
        start = index * cell_width
        w, h, pixels, crop = PLAYER.crop(source, (start, 0, start + cell_width, source[1]))
        # the ramp sheet rotates about (32, 32); the drum draws from the standing foot anchor
        px, py = start + 32 - crop[0], 32 - crop[1]
        inverted = frame < 0x3D
        if inverted:
            stride = w * 4
            pixels = b''.join(pixels[y * stride:(y + 1) * stride] for y in reversed(range(h)))
            py = h - py
        for side in ('right', 'left'):
            left = side == 'left'
            image = (w, h, PLAYER.mirrored(w, h, pixels) if left else pixels)
            pivot = {'x': w - px if left else px, 'y': py + 19 / SCALE}
            name = _emit('sonic', f'lbz-sonic-twirl-{frame}-{side}', image, pivot,
                         dict(kind='twirl', frame=index, sourcePath=lib.rel(path), sourceSha256=source_hash,
                              sourceCrop=crop, flipX=left, flipY=inverted))
            drum[side].append(name)


def _sonic_hang():
    sheet = lib.PLAYER_REF / 'polish/advance3.png'
    if lib.sha(sheet.read_bytes()) != SHEET_HASH:
        raise ValueError(f'unexpected Sonic grapple sheet {sheet}')
    source = PLAYER.read_png(sheet)
    clip, rectangles, _, _ = PLAYER.CARRIED
    hang = _animation('sonic', 'hang', ticks=6)
    for cell, (x, y, w, h) in enumerate(rectangles):
        w, h, pixels, crop = PLAYER.crop(source, (x, y, x + w, y + h))
        hand = PLAYER.hand_anchor(w, h, pixels)
        for side in ('left', 'right'):
            flip = side == 'right'
            pivot = {'x': w - hand['x'] if flip else hand['x'], 'y': hand['y'] + 31}
            image = (w, h, PLAYER.mirrored(w, h, pixels) if flip else pixels)
            name = _emit('sonic', f'lbz-sonic-hang-{cell}-{side}', image, pivot,
                         dict(kind='hang', sourcePath=lib.rel(sheet), sourceSha256=SHEET_HASH, sourceCrop=crop,
                              sourceHandAnchor=hand, curationFrameId=f'{clip}-f{cell + 1:02d}'))
            hang[side].append(name)


def _wet_grip(pixels, palettes):
    # transfer the nearest native palette color's dry-to-wet delta to each advance sprite color
    dry, wet = [[tuple(p[i:i + 3]) for i in range(0, 48, 3)] for p in palettes]
    data = bytearray(pixels)
    replacements = {}
    for at in range(0, len(data), 4):
        if data[at + 3]:
            rgb = tuple(data[at:at + 3])
            if rgb not in replacements:
                n = min(range(16), key=lambda i: sum((a - b) ** 2 for a, b in zip(rgb, dry[i], strict=True)))
                replacements[rgb] = bytes(max(0, min(255, c + w - d)) for c, w, d in zip(rgb, wet[n], dry[n], strict=True))
            data[at:at + 3] = replacements[rgb]
    return data


def _character_hang(actor, catalog, pals):
    group = catalog[actor]
    shared = group['animations'][actor + '_hang']
    records = {r['name']: r for r in group['costumes']}
    hang = _animation(actor, 'hang', ticks=shared['ticksPerFrame'])
    palettes = _palettes(actor, pals)
    for side in ('left', 'right'):
        hang[side].extend(shared[side])
        for name in dict.fromkeys(shared[side]):
            record = records[name]
            path = lib.PROJECT / record['path']
            if lib.sha(path.read_bytes()) != record['sha256']:
                raise ValueError(f'grapple grip differs from character catalog: {path}')
            w, h, pixels = PLAYER.read_png(path)
            _emit(actor, 'lbz-wet-' + name, (w, h, _wet_grip(pixels, palettes)), record['pivot'],
                  dict(kind='hang', sourcePath=record['path'], sourceSha256=record['sha256']))


def prepare(pals):
    POLISH.clear()
    POLISH.update(sonic=[], riderCostumes=[], animations={}, riderAnimations={})
    catalog = json.loads((lib.PROJECT / 'assets/characters-catalog.json').read_bytes())
    _sonic_hang()
    _sonic_turn()
    _sonic_drum()
    for actor in ('tails', 'knuckles'):
        _native(actor, pals)
        _character_hang(actor, catalog, pals)


def replace_riders(polish):
    """Regenerate only this intake's contributions when run without the zone terrain intake."""
    keep = dict(polish)
    for section in ('sonic', 'riderCostumes'):
        keep[section] = [entry for entry in keep.get(section, []) if entry.get('owner') != OWNER]
    for section in ROLES:
        keep[section] = {role: anim for role, anim in keep.get(section, {}).items() if anim.get('owner') != OWNER}
    return merge_polish([keep, POLISH])
