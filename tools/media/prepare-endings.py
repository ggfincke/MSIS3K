# tools/media/prepare-endings.py
# decode the shared &k ending art and staff cards into the terminal zone's pinned media catalog

import re
import struct

END = 'General/Ending/'
SSZ = 'Levels/SSZ/'
FONT = END + 'Nemesis Art/Large Text.nem'
PLANE_PALETTE = 'General/Sprites/Sonic/Palettes/SonicAndTails.bin'
TRANSFORMATIONS = [
    'Obj_Ending, Obj_5EA52 and the Knuckles rescue use the mapped ending art and standing player DPLCs. '
    'The two SSZ layout planes supply the island and seascape. CreditsText_Part1_SK and Part2_SK are grouped '
    'by their row gaps and set with CreditsText_PlaneMap. The adaptation adds a fan project credit.',
]


def _palette(name):
    return END + 'Palettes/' + name + '.bin'


def _mapped(lib, name, art, mapping, frame, palette):
    pieces = lib.mapping_frames(mapping)[0][frame]
    image = lib.render_mapping(lib.decompress(art), pieces)
    return name, image, lib.genesis_rgb(lib.source(palette)[:32]), {
        'sourceArt': art, 'sourceMapping': mapping, 'sourceFrame': frame, 'sourcePalette': palette,
    }


def _rider(lib, hero):
    # loc_5E288 loads frame $58. isolate that mapping before parsing to skip unrelated conditional fixups
    root = 'General/Sprites/' + hero + '/'
    mapping, cues, art = root + f'Map - {hero}.asm', root + f'DPLC - {hero}.asm', root + f'Art/{hero}.unc'
    text = lib.source(mapping).decode()
    label = re.findall(r'dc\.w\s+(\w+)-', text)[0x58]
    body = re.split(r'(?m)^\w+:', text.split(label + ':', 1)[1], maxsplit=1)[0]
    stream, _ = lib.mapping_stream(body)
    count = int(stream[0][1].replace('$', '0x'), 0)
    values = [value for kind, value in stream if kind == 'b']
    if len(values) != count * 6:
        raise ValueError(f'Unexpected {hero} ending frame')
    pieces = [values[i:i + 6] for i in range(0, len(values), 6)]
    loaded = lib.dplc_art(lib.source(art), lib.dplc_frames(cues)[0x58])
    return hero.lower(), lib.render_mapping(loaded, pieces), lib.genesis_rgb(lib.source(PLANE_PALETTE)[:32]), {
        'sourceArt': art, 'sourceMapping': mapping, 'sourceDplc': cues, 'sourceFrame': 0x58,
        'sourcePalette': PLANE_PALETTE,
    }


def _knuckles(lib, name, frame):
    root = 'General/Sprites/Knuckles/'
    return _mapped(lib, name, root + 'Cutscene/Knuckles Ending Cutscene.kosm',
                   root + 'Cutscene/Map - Ending Cutscene.asm', frame, root + 'Palettes/Main.bin')


def _actors(lib):
    def mapped(name, art, table, frame, palette=PLANE_PALETTE):
        path = END + ('Nemesis Art/' + art + '.nem' if art == 'Knuckles Ending Pose' else 'KosinskiM Art/' + art + '.kosm')
        return _mapped(lib, name, path, END + 'Map - ' + table + '.asm', frame, palette)

    for hero in ('Sonic', 'Tails'):
        yield _rider(lib, hero)
    yield _knuckles(lib, 'knuckles', 5)
    emerald = 'General/Sprites/SSZ Master Emerald/'
    yield _mapped(lib, 'emerald', emerald + 'Master Emerald.kosm', emerald + 'Map - Master Emerald.asm',
                  2, _palette('Master Emerald'))
    yield mapped('plane', 'Sonic Plane', 'Sonic Plane', 1)
    for frame in range(2, 6):
        yield mapped(f'prop-{frame}', 'Sonic Plane', 'Sonic Plane', frame)
    yield mapped('pilot-tails', 'Sonic Plane', 'Sonic Plane', 12)
    yield mapped('pilot-sonic', 'Sonic Plane Ending', 'Sonic Plane Ending', 11)
    for frame in (2, 3):
        yield mapped(f'pelican-{frame}', 'Pelican and Dolphin', 'Ending Pelican and Dolphin', frame)
    for hero, frame in [('Sonic', 1), ('Super Sonic', 2), ('Tails', 4), ('Knuckles', 2)]:
        mapping = 'Knuckles End Pose' if hero == 'Knuckles' else 'Sonic Tails Ending Poses'
        yield mapped('pose-' + hero.lower().replace(' ', '-'), hero + ' Ending Pose', mapping,
                     frame, _palette(hero + ' End Pose'))
    for villain, art in [('Eggman', 'Robotnik Standing Smug'), ('Egg Robo', 'Egg Robo')]:
        for frame in (0, 1):
            yield mapped(villain.lower().replace(' ', '-') + f'-{frame}', art,
                         'Ending ' + villain + ' Eyecatch', frame, _palette(villain + ' Eyecatch'))


def _landscape(lib):
    tiles, blocks, chunks = [SSZ + path for path in ('Tiles/Act 2.kosm', 'Blocks/Act 2.kos', 'Chunks/Act 2.kos')]
    bank = lib.render_chunks(lib.tile_pixels(lib.decompress(tiles)), [blocks], [chunks])
    layout = lib.source(SSZ + 'Layout/2.bin')
    origin = {'sourceArt': [tiles, blocks, chunks], 'sourceLayout': SSZ + 'Layout/2.bin'}

    def strip(plane, row, column, width):
        pointer = struct.unpack_from('>H', layout, 8 + row * 4 + plane * 2)[0] - 0x8000 + column
        return list(layout[pointer:pointer + width])

    def scene(name, rows, top, height, palette):
        width, _, data = lib.background_pixels(bank, dict(widthChunks=len(rows[0]), heightChunks=len(rows), rows=rows))
        pixels = data[width * top:width * (top + height)]
        image = width, height, pixels, {'x': width // 2, 'y': height // 2}
        colours = lib.genesis_rgb(lib.source(PLANE_PALETTE)[:32] + lib.source(palette))
        return name, image, colours, {**origin, 'sourceChunks': rows, 'sourceTop': top,
                                      'sourcePalette': [PLANE_PALETTE, palette]}

    # ending foreground at $800 and the lift island on the background plane. separate the water to mask the coast
    coast = [strip(0, row, 0, 4) for row in (14, 16, 17, 18)]
    yield scene('coast', coast, 0, 360, _palette('Ending 1'))
    yield scene('sea', coast, 256, 104, _palette('Ending 1'))
    yield scene('island', [strip(1, 2, 1, 2)], 0, 128, _palette('Ending 2'))
    yield scene('stars', [strip(0, 0, 0, 4)] * 3, 0, 360, _palette('Ending 2'))


# parse row & null-terminated text bytes from one credit record, including leading byte escapes like dc.b $53
def _credit_line(record):
    tokens = []
    for line in record.splitlines():
        body = line.split(';', 1)[0].strip()
        if not body.startswith('dc.b'):
            continue
        for match in re.finditer(r'"([^"]*)"|([^,\s]+)', body[4:]):
            tokens.append(('s', match[1]) if match[1] is not None else ('n', int(match[2].replace('$', '0x'), 0)))
    if len(tokens) < 3 or tokens[0][0] != 'n' or tokens[1][0] != 'n':
        return None
    chars = []
    for kind, value in tokens[2:]:
        if kind == 's':
            chars.append(value)
        elif value == 0:
            break
        else:
            chars.append(chr(value))
    text = ''.join(chars).strip()
    return (tokens[0][1], text) if text else None


def _staff_pages(asm):
    for number in (1, 2):
        section = asm.split(f'CreditsText_Part{number}_SK:', 1)[1].split('\nCreditsText_Part', 1)[0]
        page, previous = [], 0
        for record in re.split(r'(?m)^byte_\w+:', section)[1:]:
            parsed = _credit_line(record)
            if not parsed:
                continue
            row, text = parsed
            if page and row - previous > 2:
                yield page
                page = []
            page.append(text)
            previous = row
        if page:
            yield page
    yield ['FAN PROJECT', 'GARRETT FINCKE', 'SCRATCH & TURBOWARP']


def _cards(lib):
    asm = lib.source('sonic3k.asm').decode('latin1')
    table = asm.split('CreditsText_PlaneMap:', 1)[1].split('CreditsText_ScrollDelay:', 1)[0]
    glyphs = {}
    for values, letter in re.findall(r'dc\.w\s+([^;]+);\s*(\S)', table):
        words = [int(token.strip().replace('$', '0x'), 0) for token in values.split(',')]
        glyphs[letter] = words[:2] if letter == 'I' else words
    art = lib.decompress(FONT)
    colours = lib.genesis_rgb(lib.source(PLANE_PALETTE)[:32] + lib.source(_palette('Ending 2')))
    pages = list(_staff_pages(asm))
    if len(pages) != 23:
        raise ValueError('Unexpected &K staff roll length')
    cards = [(f'credit-{index}', lines) for index, lines in enumerate(pages)]
    for name, lines in [*cards, ('end', ['THE END']), ('retry', ['TRY AGAIN'])]:
        yield name, _lettering(lib, glyphs, art, lines), colours, {
            'sourceArt': FONT, 'sourceMapping': 'sonic3k.asm', 'sourceRoutine': 'CreditsText_PlaneMap', 'lines': lines,
            'sourcePalette': [PLANE_PALETTE, _palette('Ending 2')],
        }


def _lettering(lib, glyphs, art, lines):
    # the original 16 px letters use two columns except I and punctuation. set the heading in palette line 1
    pieces = []
    for row, line in enumerate(lines):
        letters = [glyphs[ch] if ch != ' ' else [] for ch in line]
        x = -sum(len(words) * 2 if words else 4 for words in letters)
        y = (row - len(lines) // 2) * 24
        for words in letters:
            columns = len(words) // 2
            for i, word in enumerate(words):
                left = x + i % columns * 8
                high = (word >> 8) | (0x20 if row == 0 else 0)
                pieces.append([(y + i // columns * 8) & 255, 0, high, word & 255, left >> 8 & 255, left & 255])
            x += max(1, columns) * 8
    width, height, data, _ = lib.render_mapping(art, pieces)
    return width, height, data, {'x': width // 2, 'y': height // 2}


def prepare_endings(lib):
    """Run once per terminal zone before save_catalog, with its active s3k_assets module."""
    if lib.ZONE.name not in ('sky-sanctuary', 'death-egg', 'doomsday'):
        raise ValueError(f'{lib.ZONE.name} has no ending')
    # loc_5E70E switches to frame 4 with the emerald. append it to keep the existing staff card indices
    records = [*_actors(lib), *_landscape(lib), *_cards(lib), _knuckles(lib, 'knuckles-complete', 4)]
    for frame, (name, image, palette, metadata) in enumerate(records):
        width, height, data, pivot = image
        lib.emit('objects', 'ending-' + name, width, height, data, palette, pivot,
                 kind='ending', frame=frame, **metadata)


def prepare(pals):
    import s3k_assets as lib

    prepare_endings(lib)
