# zones/sandopolis/intake/intake_world.py
# render the shared foreground and separate desert, pyramid, moving sand and boss backgrounds

import json
import re
import struct

import s3k_assets as lib

TRANSFORMATIONS = [
    'Foreground block IDs stay below the secondary art bank. Split each chunk at the priority bit before cropping cells.',
    'The pyramid and golem use the decoded custom banks. The transition bank becomes the normal second map palette.',
    'The golem uses End Boss 2 on palette line four, twelve 16-pixel bands below the transparent header, and twelve '
    'hit-flash variants matching loc_781E4 / CopyWordData_3.',
    'The background DMA cycles use the source tiles, with camera deformation approximated by chunk scrolling.',
]


def _check_grid(rows, chunk_count, label, *, min_rows=1, min_cols=1):
    if not isinstance(rows, list) or len(rows) < min_rows:
        raise ValueError(f'{label} layout has too few rows')
    if any(not isinstance(row, list) for row in rows):
        raise ValueError(f'{label} layout rows must be lists')
    width = len(rows[0])
    if width < min_cols or any(len(row) != width for row in rows):
        raise ValueError(f'{label} layout rows must be rectangular with at least {min_cols} columns')
    for row in rows:
        for chunk in row:
            if type(chunk) is not int or not 0 <= chunk < chunk_count:
                raise ValueError(f'{label} chunk {chunk!r} out of range 0..{chunk_count - 1}')


def chunk_pixels(words, blocks, tiles):
    if len(words) != 64:
        raise ValueError(f'chunk must contain 64 block words, got {len(words)}')
    if not blocks or len(blocks) % 8:
        raise ValueError('blocks buffer must be a non-empty multiple of 8 bytes')
    if not tiles or any(len(tile) != 64 for tile in tiles):
        raise ValueError('tiles must be a non-empty sequence of 64-pixel tiles')
    block_count, tile_count = len(blocks) // 8, len(tiles)
    passes = [bytearray(16384), bytearray(16384)]
    for index, block in enumerate(words):
        if type(block) is not int or not 0 <= block <= 0xFFFF:
            raise ValueError(f'chunk block word {block!r} out of range 0..65535')
        block_id = block & 1023
        if block_id >= block_count:
            raise ValueError(f'chunk block {block_id} out of range 0..{block_count - 1}')
        for part, tile in enumerate(struct.unpack_from('>4H', blocks, block_id * 8)):
            tile_id = tile & 2047
            if tile_id >= tile_count:
                raise ValueError(f'block tile {tile_id} out of range 0..{tile_count - 1}')
            x_flip, y_flip = bool(block & 1024), bool(block & 2048)
            pixels = lib.flip(tiles[tile_id], 8, 8, bool(tile & 2048) ^ x_flip, bool(tile & 4096) ^ y_flip)
            line = (tile >> 13 & 3) * 16
            pixels = bytes(value + line if value else 0 for value in pixels)
            x = index % 8 * 16 + ((part % 2) ^ x_flip) * 8
            y = index // 8 * 16 + ((part // 2) ^ y_flip) * 8
            target = passes[tile >> 15]
            for row in range(8):
                start = (y + row) * 128 + x
                target[start:start + 8] = pixels[row * 8:row * 8 + 8]
    return tuple(map(bytes, passes))


def bank(root, level, custom=False, phase=0):
    if type(phase) is not int or phase < 0:
        raise ValueError(f'invalid background phase {phase!r}')
    base = root / 'art/custom' if custom else root
    raw_tiles = (base / 'tiles/combined.bin').read_bytes()
    blocks = (base / 'blocks/combined.bin').read_bytes()
    if not raw_tiles or len(raw_tiles) % 32:
        raise ValueError('combined tiles must be a non-empty multiple of 32 bytes')
    if not blocks or len(blocks) % 8:
        raise ValueError('combined blocks must be a non-empty multiple of 8 bytes')
    tiles = lib.tile_pixels(raw_tiles)
    if not custom:
        for entry in level['animatedTiles']['background']:
            count, frames, dma = entry['tiles'], entry['frames'], entry['dmaWords']
            at = entry['vramTile']
            if count <= 0 or frames <= 0 or not dma or at < 0 or at + count > len(tiles):
                raise ValueError(f'invalid animated background entry for {entry.get("source")!r}')
            size = count * 32
            start = phase % frames * size
            split = dma[phase // frames % len(dma)][1] * 2
            source_bytes = lib.source(entry['source'])
            if start + size > len(source_bytes) or not 0 <= split < size:
                raise ValueError(f'animated background slice out of bounds for {entry["source"]}')
            frame = source_bytes[start:start + size]
            tiles[at:at + count] = lib.tile_pixels(frame[split:] + frame[:split])
    return blocks, tiles


def _chunks(rows):
    return sorted(set().union(*rows))


def foreground(act, grid, chunks, art, palette):
    _check_grid(grid, len(chunks), f'act {act} foreground')
    lib.cell_table(act, variants=['dry'])
    images = {}
    for chunk in _chunks(grid):
        if max(word & 1023 for word in chunks[chunk]) >= 468:
            raise ValueError('a foreground chunk now uses the replaceable background bank')
        images[chunk] = chunk_pixels(chunks[chunk], *art)
        for priority, pixels in zip(('low', 'high'), images[chunk], strict=True):
            lib.emit_cell_pass(f'soz{act}-', pixels, [], [('dry', False, palette)],
                               lambda tick, pixels=pixels: pixels, chunk, priority, act=act)
    return images


def _golem_flash_palette(palette, colours):
    # loc_781e4 -> sub_7825e calls CopyWordData_3 (FixBugs=0), flashing only the first three line-4 entries
    text = lib.source('sonic3k.asm').decode()
    if '\nsub_7825E:' not in text or '\nword_7826C:' not in text or '\nword_78276:' not in text:
        raise ValueError('Egg Golem flash palette tables missing from sonic3k.asm')
    routine = text.split('\nsub_7825E:', 1)[1].split('\nword_7826C:', 1)[0]
    if '\nFixBugs = 0\n' not in text or 'CopyWordData_3' not in routine.split('else', 1)[-1]:
        raise ValueError('unexpected Egg Golem CopyWordData routine in sonic3k.asm')
    addr_block = text.split('\nword_7826C:', 1)[1].split('\nword_78276:', 1)[0]
    offsets = [int(token, 16) for token in re.findall(r'Normal_palette_line_4\+\$([0-9A-Fa-f]+)', addr_block)]
    word_block = text.split('\nword_78276:', 1)[1].split('\nObjDat_SOZEndBoss:', 1)[0]
    words = [int(token.strip().replace('$', '0x'), 0)
             for line in word_block.splitlines() if 'dc.w' in line
             for token in line.split('dc.w', 1)[1].split(';', 1)[0].split(',') if token.strip()]
    if len(offsets) != 5 or len(words) != 10 or any(off % 2 or not 0 <= off < 32 for off in offsets):
        raise ValueError('unexpected Egg Golem flash palette table shape')
    normal_words, flash_words = words[:5], words[5:]
    for off, word in zip(offsets, normal_words, strict=True):
        if struct.unpack_from('>H', colours, off)[0] != word:
            raise ValueError(f'End Boss 2 palette offset +${off:02X} does not match word_78276')
    flashed = bytearray(palette)
    for off, word in zip(offsets[:3], flash_words[:3], strict=True):
        slot = 144 + (off // 2) * 3
        flashed[slot:slot + 3] = lib.genesis_rgb(struct.pack('>H', word))
    return bytes(flashed)


def _golem_bands(rows, chunks, art, palette):
    # loc_7767c replaces the last palette line for the custom background
    colours = lib.source('Levels/SOZ/Palettes/End Boss 2.bin')
    if len(colours) != 32:
        raise ValueError('expected one palette line for the Egg Golem')
    palette = palette[:144] + lib.genesis_rgb(colours)
    hit_palette = _golem_flash_palette(palette, colours)
    body = rows[8:10]
    if body != [[254], [255]] or any(any(row) for row in rows[:8] + rows[10:]):
        raise ValueError('unexpected Egg Golem background layout')
    images = {chunk: chunk_pixels(chunks[chunk], *art) for chunk in _chunks(body)}
    if any(any(images[chunk][0]) for chunk in _chunks(body)):
        raise ValueError('expected all Egg Golem pixels to have high priority')
    _, _, pixels = lib.background_pixels(images, {'widthChunks': 1, 'heightChunks': 2, 'rows': body})
    # soz2_bgdrawarray leaves everything above $440 fixed. the first chunk starts at $400
    if any(pixels[:64 * 128]):
        raise ValueError('expected a transparent Egg Golem header')
    bands = [(band, body[top // 128][0], pixels[top * 128:(top + 16) * 128])
             for band, top in enumerate(range(64, 256, 16), 1)]
    for band, chunk, strip in bands:
        lib.emit('background', f'soz2-boss-band-{band}', 128, 16, strip, palette, {'x': 0, 'y': 0},
                 act=2, layer='boss', chunk=chunk, phase=0, band=band)
    for band, chunk, strip in bands:
        lib.emit('background', f'soz2-boss-band-{band}-hit', 128, 16, strip, hit_palette, {'x': 0, 'y': 0},
                 act=2, layer='boss', chunk=chunk, phase=1, band=band,
                 paletteRoutine='sonic3k.asm:loc_781E4 / sub_7825E')


def _background(act, grid, chunks, root, level, palette):
    _check_grid(grid, len(chunks), f'act {act} background',
                min_rows=7 if act == 1 else 16, min_cols=15 if act == 1 else 37)
    layers = {'normal': [row[:4] for row in grid], 'boss': [row[11:15] if act == 1 else row[36:] for row in grid]}
    if act == 2:
        layers['sand'] = [row[8:36] for row in grid]
        # sub_5697E clears ten cells on each of the bottom two rows before sand collision starts
        for row in layers['sand'][14:16]:
            row[15:25] = [0] * 10
    else:
        if 0xFD >= len(chunks) or 0xF6 >= len(chunks):
            raise ValueError('act 1 pyramid door chunks out of range')
        layers['boss'][6][2] = 0xFD
        layers['open'] = [row.copy() for row in layers['boss']]
        layers['open'][6][2] = 0xF6
    lib.map_catalog(act)['backgroundLayers'] = layers
    still = {}
    for layer, rows in layers.items():
        if act == 2 and layer == 'boss':
            _golem_bands(rows, chunks, bank(root, level, custom=True), palette)
            continue
        custom = layer in ('boss', 'open')
        phases = (32 if act == 1 else 7) if layer == 'normal' else 1
        for phase in range(phases):
            art = bank(root, level, custom, phase)
            for chunk in _chunks(rows):
                if not chunk:
                    continue
                passes = chunk_pixels(chunks[chunk], *art)
                if layer == 'normal' and not phase:
                    still[chunk] = passes
                pixels = bytes(high or low for low, high in zip(*passes, strict=True))
                lib.emit('background', f'soz{act}-{layer}-{chunk}-{phase}', 128, 128, pixels, palette,
                         {'x': 0, 'y': 0}, act=act, chunk=chunk, layer=layer, phase=phase,
                         transparent=layer != 'normal')
    return still


def shot_background(act, width, height, plane):
    if (type(act) is not int or act not in (1, 2) or type(width) is not int or type(height) is not int
            or width != 512 or height <= 0 or (act == 1 and height < 512) or len(plane) != width * height):
        raise ValueError(f'invalid shot background inputs for act {act!r}')
    factor = 16 if act == 1 else 2

    def colour(x, y, left, top):
        column = ((left + 160) // factor + x) % 512
        row = ((top + 68) // factor + y) % (512 if act == 1 else height)
        return plane[row * width + column]

    return colour


def _preview(act, start, grid, foreground_art, sky, palette):
    width, height = 640, 360
    left, top = max(0, start['x'] - 320), start['y'] - 180
    if top < 0 or left + width > len(grid[0]) * 128 or top + height > len(grid) * 128:
        raise ValueError(f'act {act} preview window ({left}, {top}) falls outside foreground layout')
    pixels = bytearray()
    for y in range(height):
        row, dy = divmod(top + y, 128)
        for x in range(width):
            column, dx = divmod(left + x, 128)
            low, high = foreground_art[grid[row][column]]
            offset = dy * 128 + dx
            pixels.append(high[offset] or low[offset] or sky(x, y, left, top))
    path = lib.ZONE / f'assets/menu/act{act}.png'
    data = lib.png_bytes(width, height, bytes(pixels), palette, False)
    lib.write_atomic(path, data)
    lib.CATALOG.setdefault('menuShots', []).append({'path': lib.rel(path), 'sha256': lib.sha(data), 'act': act})


def prepare(_pals):
    for act in (1, 2):
        root = lib.PROJECT / f'reference/sandopolis/decoded/act{act}'
        level = json.loads((root / 'level.json').read_bytes())
        if level.get('commit') != lib.COMMIT or level.get('row') != 15 + act:
            raise ValueError('decode Sandopolis from the pinned lock-on source first')
        for section in level['art'].values():
            for source in section['sources']:
                lib.source(source)
        for spec in level['artSets'].values():
            for load in spec['loads']:
                lib.source(load['source'])
        layout = json.loads((root / 'layout.json').read_bytes())
        raw_chunks = (root / 'chunks/combined.bin').read_bytes()
        if not raw_chunks or len(raw_chunks) % 128:
            raise ValueError(f'act {act} combined chunks must be a non-empty multiple of 128 bytes')
        chunks = list(struct.iter_unpack('>64H', raw_chunks))
        palette = lib.palettes(level['palette']['source'])[0]
        if len(palette) < 192:
            raise ValueError(f'act {act} palette too short: {len(palette)} bytes')
        grid = layout['foreground']['rows']
        images = foreground(act, grid, chunks, bank(root, level), palette)
        rows = [row[:4] for row in layout['background']['rows']]
        if act == 1:
            rows = rows[:4]
        sky = _background(act, layout['background']['rows'], chunks, root, level, palette)
        plane = lib.background_pixels(sky, {'widthChunks': 4, 'heightChunks': len(rows), 'rows': rows})
        _preview(act, level['start'], grid, images, shot_background(act, *plane), palette)
