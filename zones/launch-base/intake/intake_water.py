# zones/launch-base/intake/intake_water.py
# read launch base's plug mappings and reconstruct the normal waterline tile writes

from itertools import groupby

import s3k_assets as lib

POLISH = {}

PLUG_ART = 'Levels/LBZ/Nemesis Art/Act 2 Misc Art.nem'
PLUG_MAP = 'Levels/LBZ/Misc Object Data/Map - PipePlug.asm'
TILES = 'Levels/LBZ/Animated Tiles'
SCROLL = 'Levels/LBZ/Misc/LBZ Waterline Scroll Data.bin'
PLUG_FRAMES = lib.read_original('zones/launch-base/intake/intake_water.py', 'PLUG_FRAMES', tuple)
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_water.py', 'TRANSFORMATIONS', list)


def prepare(pals):
    """Emit the intact plug, six spinning shard frames and four mapped corner pieces."""
    # the mapping counts from four tiles before ArtTile_LBZ2Misc
    art = bytes(4 * 32) + lib.decompress(PLUG_ART)
    frames, _ = lib.mapping_frames(PLUG_MAP)
    palettes = (lib.palettes('Levels/LBZ/Palettes/2.bin')[0], pals[1])

    def emit(kind, frame, pieces, **source):
        width, height, pixels, pivot = lib.render_mapping(art, pieces, 2)
        lib.emit_object_variants(f'h2-{kind}-{frame}', width, height, pixels, palettes, pivot,
                                 ('dry', 'wet'), (), kind, frame, act=2, sourceArt=PLUG_ART,
                                 sourceMapping=PLUG_MAP, **source)

    for frame in PLUG_FRAMES:
        emit('pipe-plug' if frame == 7 else 'pipe-plug-shard', frame, frames[frame], sourceFrame=frame)
    for index, piece in enumerate(frames[7][:4]):
        emit('pipe-plug-corner', index, [piece], sourceFrame=7, sourcePiece=index)
    prepare_foreground(pals)


def water_banks():
    return {name: lib.source(f'{TILES}/Act2 {name}.unc')
            for name in ('Water Below', 'Water Above', 'Lower BG', 'Upper BG')}


def initial_waterline_writes(offset, previous, scroll_data, banks):
    """Return ordered DMA writes and both cache words after Animate_Init or the act seam."""
    if not offset:
        return [(0x2D3, banks['Upper BG']), (0x2C3, banks['Lower BG'])], previous, 1
    if offset < 0:
        writes = [(0x2D3, banks['Upper BG']), (0x2C3, banks['Water Below'])]
    else:
        writes = [(0x2C3, banks['Lower BG'])]
    reloads, side = waterline_writes(offset, previous, 1, scroll_data, banks)
    return writes + reloads, offset, side


def waterline_writes(offset, previous, side, scroll_data, banks):
    """Return (tile, bytes) DMA writes and the side flag after sub_27F66."""
    if offset == previous or abs(offset) > 64:
        return [], side
    if not offset:
        return [(0x2D3, banks['Upper BG']), (0x2C3, banks['Lower BG'])], 1

    below = offset < 0
    # selectors $80..$BF address the adjacent unwarped bank in LockOn Data.asm
    bank = banks['Water Below'] + banks['Lower BG'] if below else banks['Water Above'] + banks['Upper BG']
    row = (64 - abs(offset)) * 64
    selectors = scroll_data[row:row + 64]
    tiles = b''.join(bank[base + 4 * i:base + 4 * i + 4] for base in (0, 256) for i in selectors)
    writes = [(0x2C3 if below else 0x2D3, tiles)]
    if below and side != 0:
        writes.append((0x2D3, banks['Upper BG']))
        side = 0
    if not below and side >= 0:
        writes.append((0x2C3, banks['Lower BG']))
        side = -1
    return writes, side


def _plane_tile(renders, layout, x, y):
    chunk = layout[y // 128][x // 128]
    block = renders.words(chunk)[(y % 128 // 16) * 8 + x % 128 // 16]
    bx, by = bool(block & 0x400), bool(block & 0x800)
    index = ((y % 16 // 8) ^ by) * 2 + ((x % 16 // 8) ^ bx)
    start = (block & 1023) * 8 + index * 2
    tile = int.from_bytes(renders.blocks[start:start + 2], 'big')
    return tile & 2047, (tile >> 13 & 3) * 16, bx ^ bool(tile & 0x800), by ^ bool(tile & 0x1000)


def _water_tiles(renders, layout, row_id):
    banks, scroll = water_banks(), lib.source(SCROLL)
    tiles = [[_plane_tile(renders, layout, x, y) for x in range(0, 512, 8)] for y in range(752, 880, 8)]
    rows = []
    for offset in range(-64, 65):
        writes, _, _ = initial_waterline_writes(offset, 999, scroll, banks)
        live = {start + i: tile for start, data in writes for i, tile in enumerate(lib.tile_pixels(data))}
        for line in tiles:
            image = [bytes(value + pal if value else 0 for value in lib.flip(live[tile], 8, 8, fx, fy))
                     for tile, pal, fx, fy in line]
            rows.extend(row_id(b''.join(tile[y:y + 8] for tile in image)) for y in range(0, 64, 8))
    return rows


def prepare_background(renders, layout, images, pals):
    """Resolve every source scanline once, including both sides of the changing tile bank."""
    colours_source = lib.load_module(lib.ZONE / 'world/water_palette.py')
    rank = colours_source.RANK
    tables = [bytes(i + 64 * (rank[i] <= stage) for i in range(64)) + bytes(192) for stage in range(22)]
    palette = pals[0] + pals[1]
    source_rows, colours, pixels = {}, [], {}

    def row_id(row):
        if row not in source_rows:
            source_rows[row] = len(source_rows) + 1
            for table in tables:
                coloured = row.translate(table)
                if coloured not in pixels:
                    pixels[coloured] = len(pixels) + 1
                colours.append(pixels[coloured])
        return source_rows[row]

    if len(images) != 16 or any(len(image) != 512 * 1536 for image in images):
        raise ValueError('LBZ2 background plane or phase count changed')
    normal = [row_id(image[n:n + 512]) for image in images for n in range(0, len(image), 512)]
    water = _water_tiles(renders, layout, row_id)
    lines = list(pixels)
    pages = []
    for start in range(0, len(lines), colours_source.ATLAS_HEIGHT):
        page = lines[start:start + colours_source.ATLAS_HEIGHT]
        name = f'l2-water-lines-{len(pages)}'
        lib.emit('background', name, 512, len(page), b''.join(page), palette, {'x': 0, 'y': 0},
                 act=2, layer='water-lines', transparent=False)
        pages.append(name)
    lib.CATALOG['act2']['waterBackground'] = {
        'plane': normal, 'banks': water, 'colours': colours, 'pages': pages, 'scroll': list(lib.source(SCROLL)),
    }


def prepare_foreground(pals):
    """Index dry cells by their wet pixel runs for the partial-palette rows at a moving surface."""
    rows, cells, runs, styles = {}, {}, [], {}
    starts = [1]
    for record in list(lib.CATALOG['act2']['terrain']):
        if record.get('wet') or record.get('role') != 'cell':
            continue
        image = lib.cell_image(record)
        # a dry-surface cell already holds wet entries below the line, so it is not a dry cell to index
        if any(64 <= n < 128 for n in image):
            continue
        mapped = bytes(40 + (n - 128) % 3 if n >= 128 else n for n in image)
        cell_rows = []
        for y in range(0, 1024, 32):
            row = mapped[y:y + 32]
            if row not in rows:
                rows[row] = len(rows) + 1
                x = 0
                for colour, group in groupby(row):
                    width = sum(1 for _ in group)
                    if colour:
                        style = (colour, width)
                        if style not in styles:
                            styles[style] = len(styles) + 1
                            lib.emit('background', f'l2-water-run-{colour}-{width}', width, 1, bytes([colour]) * width,
                                     pals[1], {'x': 0, 'y': 0}, act=2, layer='water-run', wet=True)
                        runs.append((styles[style] - 1) * 32 + x)
                    x += width
                starts.append(len(runs) + 1)
            cell_rows.append(rows[row])
        cells[record['name']] = cell_rows
    lib.CATALOG['act2']['waterForeground'] = {
        'cells': cells, 'starts': starts, 'runs': runs, 'styles': list(styles),
    }
