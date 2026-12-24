# zones/launch-base/intake/intake_tower_palette.py
# apply the tower's native palette write to the foreground and sprite patterns sharing line one

import s3k_assets as lib

LABEL = 'tower'
PALETTE = 'General/Sprites/Knuckles/Cutscene/Pal.bin'
LINE_ONE = slice(16 * 3, 32 * 3)
# lib.emit supplies these fields from each image and its encoded bytes
IMAGE_FIELDS = {'name', 'path', 'width', 'height', 'pivot', 'sha256', 'bytes', 'rgbaSha256', 'paletteVariants'}


def _image_palette(record):
    # lib.png_bytes writes an indexed IHDR then PLTE; retain each image's other lines, including animation colours
    with (lib.PROJECT / record['path']).open('rb') as png:
        png.seek(33)
        length = int.from_bytes(png.read(4), 'big')
        if png.read(4) != b'PLTE' or length < LINE_ONE.stop:
            raise ValueError(f"Expected a native indexed palette for {record['name']}")
        return bytearray(png.read(length))


def _twins(section, line):
    twins = {}
    for record in list(lib.CATALOG[section]):
        if record.get('wet') or (section == 'background' and record.get('layer') != 'tower-column'):
            continue
        pixels = lib.indexed_pixels(record)
        if set(pixels).isdisjoint(range(16, 32)):
            continue
        palette = _image_palette(record)
        palette[LINE_ONE] = line
        if lib.sha(lib.rgba_bytes(pixels, palette)) == record['rgbaSha256']:
            continue
        name = record['name']
        twin = name + '-' + LABEL
        metadata = {key: value for key, value in record.items() if key not in IMAGE_FIELDS}
        if section == 'objects':
            record.setdefault('paletteVariants', {})[LABEL] = twin
            metadata['paletteVariant'] = LABEL
        lib.emit(section, twin, record['width'], record['height'], pixels, palette, record['pivot'], **metadata)
        twins[name] = twin
    return twins


def _cell(entry, twins):
    if entry is None or isinstance(entry, str):
        return twins.get(entry, entry)
    if 'patches' in entry:
        return {**entry, 'base': _cell(entry['base'], twins),
                'patches': [_cell(patch, twins) for patch in entry['patches']]}
    animation = entry['animation']
    frames = [twins.get(name, name) for name in animation['frames']]
    return {**entry, 'animation': {**animation, 'frames': frames}}


def prepare():
    """Apply PalLoad_Line1 after every Act 1 object and terrain owner has emitted its indexed art."""
    line = lib.genesis_rgb(lib.source(PALETTE))
    if len(line) != 48:
        raise ValueError('Expected 16 colours in the cutscene Knuckles palette')
    twins = _twins('terrain', line)
    table = lib.CATALOG['cellTable']
    table['variants'].append(LABEL)
    for chunk in table['chunks'].values():
        for rows in chunk.values():
            rows[LABEL] = [_cell(entry, twins) for entry in rows['dry']]
    lib.CATALOG['towerStripTwins'] = _twins('background', line)
    _twins('objects', line)
