# zones/lava-reef/intake/intake_world.py
# decode the cavern tile banks into shared terrain cells and background chunk stamps

from functools import lru_cache
import json
import re
import struct

import s3k_assets as lib

DECODED = lib.PROJECT / 'reference/lava-reef/decoded'
ROCK_COLOUR = 2 * 16 + 11
# word_78EAA overwrites Normal_palette_line_3+$02 (5 words = palette line 2 indices 1..5)
LAVA_COLOUR_START = 2 * 16 + 1
LAVA_COLOUR_COUNT = 5
COOL_VARIANTS = tuple(f'cool-{i}' for i in range(1, 10)) + ('cooled',)
# act 3's lava shades past the first, over the hot palette & over the one before the fire
LAVA_VARIANTS = {'lava': 'hot', 'cool-lava': 'cool'}


def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_bytes())


def layout(act):
    return json.loads((DECODED / f'act{act}/layout.json').read_bytes())


def _aniplc_banks(act):
    """AnimateTiles_DoAniPLC holds each frame for duration + 1 ticks."""
    banks = []
    for index, decl in enumerate(level(act)['animatedTiles']['declarations']):
        durations = [(decl['duration'] if decl['duration'] >= 0 else dur) + 1 for _, dur in decl['frameData']]
        banks.append({
            'bank': f'aniplc-{index}',
            'source': decl['source'],
            'vramTile': decl['vramTile'],
            'tiles': decl['tiles'],
            'offsets': [offset for offset, _ in decl['frameData']],
            'durations': durations,
            'period': sum(durations),
        })
    return banks


def _render_chunk(tiles, blocks, words):
    """Render one 128x128 chunk into [low, high] indexed priority passes matching tools/media/s3k_assets.py."""
    passes = [bytearray(16384), bytearray(16384)]
    for n, word in enumerate(words):
        block = struct.unpack('>4H', blocks[(word & 0x3FF) * 8:(word & 0x3FF) * 8 + 8])
        for k, tile_word in enumerate(block):
            tile = lib.flip(tiles[tile_word & 0x7FF], 8, 8, bool(tile_word & 0x800), bool(tile_word & 0x1000))
            tile = lib.flip(tile, 8, 8, bool(word & 0x400), bool(word & 0x800))
            line = (tile_word >> 13) & 3
            tile = bytes(p + line * 16 if p else 0 for p in tile)
            tx, ty = (k % 2) * 8, (k // 2) * 8
            if word & 0x400:
                tx = 8 - tx
            if word & 0x800:
                ty = 8 - ty
            x, y = (n % 8) * 16 + tx, (n // 8) * 16 + ty
            buf = passes[int(bool(tile_word & 0x8000))]
            for row in range(8):
                buf[(y + row) * 128 + x:(y + row) * 128 + x + 8] = tile[row * 8:row * 8 + 8]
    return [bytes(buf) for buf in passes]


class ChunkArt:
    def __init__(self, act):
        self.banks = _aniplc_banks(act)
        art = level(act)['art']
        self.tile_sources = art['tiles']['sources']
        self.patterns = b''.join(map(lib.decompress, self.tile_sources))
        self.base_tiles = lib.tile_pixels(self.patterns)
        self.blocks = b''.join(map(lib.decompress, art['blocks']['sources']))
        self.chunks = b''.join(map(lib.decompress, art['chunks']['sources']))
        self.sources = [lib.tile_pixels(lib.source(bank['source'])) for bank in self.banks]
        self.ticks = [[offset for offset, duration in zip(b['offsets'], b['durations'], strict=True)
                       for _ in range(duration)] for b in self.banks]

    def draw(self, chunk, offsets):
        tiles = list(self.base_tiles)
        for offset, bank, art in zip(offsets, self.banks, self.sources, strict=True):
            start, count = bank['vramTile'], bank['tiles']
            tiles[start:start + count] = art[offset:offset + count]
        return _render_chunk(tiles, self.blocks, struct.unpack_from('>64H', self.chunks, chunk * 128))

    @lru_cache(maxsize=256)
    def chunk_base(self, chunk):
        return self.draw(chunk, [ticks[0] for ticks in self.ticks])

    def emit(self, act, chunk, palette, label):
        base = self.chunk_base(chunk)
        words = struct.unpack_from('>64H', self.chunks, chunk * 128)
        ids = {tile & 2047 for word in words for tile in struct.unpack_from('>4H', self.blocks, (word & 1023) * 8)}
        live = [i for i, bank in enumerate(self.banks)
                if any(bank['vramTile'] <= tile < bank['vramTile'] + bank['tiles'] for tile in ids)]

        @lru_cache(maxsize=None)
        def render(offsets):
            return self.draw(chunk, offsets)

        def at(tick):
            return render(tuple(ticks[tick % len(ticks)] if i in live else ticks[0]
                                for i, ticks in enumerate(self.ticks)))

        for index, priority in enumerate(('low', 'high')):
            banks = []
            for i in live:
                bank = self.banks[i]
                order = list(dict.fromkeys(bank['offsets']))
                frames = [render(tuple(offset if j == i else ticks[0] for j, ticks in enumerate(self.ticks)))[index]
                          for offset in order]
                if any(frame != base[index] for frame in frames):
                    banks.append({'bank': bank['bank'], 'frames': frames, 'durations': bank['durations'],
                                  'order': [order.index(offset) for offset in bank['offsets']]})
            lib.emit_cell_pass(f'lrz{act}-', base[index], banks, [(label, False, palette)],
                               lambda tick, side=index: at(tick)[side], chunk, priority, act)


def rock_placements(act):
    # the asm prepends a zero row to each binary. the trailing sentinel holds only the frame and x words.
    source = f'Levels/LRZ/Misc/Act {act} Rock Placement.bin'
    data = lib.source(source)
    if data[-4:] != b'\xff' * 4:
        raise ValueError(f'{source} has no end marker')
    rows = [list(row) for row in struct.iter_unpack('>HHH', data[:-4])]
    if len(rows) != {1: 472, 2: 10}[act] or any(a[1] > b[1] for a, b in zip(rows, rows[1:])):
        raise ValueError(f'{source} has an unexpected placement count or order')
    return rows


def _rock_cycle():
    # loc_26C2 reloads 7 after underflow and wraps the byte offset at $22.
    source = lib.source('sonic3k.asm').decode()
    table = source.split('\nAnPal_PalLRZ1_3:', 1)[1].split('\nAnPal_PalLRZ2_3:', 1)[0]
    words = [int(word, 16) for word in re.findall(r'dc\.w\s+\$([0-9A-F]+)', table)]
    shades = list(dict.fromkeys(words))
    if len(words) != 17 or len(shades) != 3:
        raise ValueError('Unexpected Lava Reef rock palette cycle')
    return {'source': 'sonic3k.asm:AnPal_PalLRZ1_3', 'ticksPerStep': 8, 'shades': shades,
            'order': [shades.index(word) for word in words]}


def _rock_palettes(colours, cycle, pixels):
    for label, palette in colours.items():
        if label != 'hot' or ROCK_COLOUR not in pixels:
            yield label, palette, None
            continue
        start = ROCK_COLOUR * 3
        for shade, word in enumerate(cycle['shades']):
            rgb = lib.genesis_rgb(struct.pack('>H', word))
            yield label, palette[:start] + rgb + palette[start + 3:], shade


def _rock_images(act, art, colours, rows, cycle):
    # sub_1CB68 reads a single high-priority sprite per row, with absolute level tile indices.
    mapping = 'Levels/LRZ/Misc/Rock Sprite Attribute Data.bin'
    attributes = lib.source(mapping)
    for frame in sorted({row[0] for row in rows}):
        dy, size, word, dx = struct.unpack_from('>hHHh', attributes, frame * 8)
        if not word & 0x8000:
            raise ValueError(f'Unexpected low-priority rock frame {frame}')
        piece = struct.pack('>bBHh', dy, size, word, dx)
        width, height, pixels, pivot = lib.render_mapping(art.patterns, [piece])
        for label, palette, shade in _rock_palettes(colours, cycle, pixels):
            name = f'lrz{act}-rock-{label}-{frame}'
            metadata = dict(role='rock', frame=frame, hot=int(label == 'hot'), wet=False,
                            sourceMapping=mapping, sourceArt=art.tile_sources)
            if shade is not None:
                metadata['rockShade'] = shade
                if shade:
                    name += f'-glow-{shade}'
            yield (name, width, height, pixels, palette, pivot), metadata


def _rocks(act, art, colours):
    section = lib.map_catalog(act)
    rows = rock_placements(act)
    section['rockPlacements'] = rows
    cycle = _rock_cycle() if act == 1 else None
    if cycle:
        section['animations']['rocks'] = cycle
    for image, metadata in _rock_images(act, art, colours, rows, cycle):
        lib.emit('background', *image, act=act, **metadata)


def validate_rocks(act):
    section = lib.map_catalog(act)
    rows = rock_placements(act)
    cycle = _rock_cycle() if act == 1 else None
    stale = f'Lava Reef act {act} rocks changed. Run full intake before refreshing.'
    if section.get('rockPlacements') != rows or section['animations'].get('rocks') != cycle:
        raise ValueError(stale)
    records = [item for item in section['background'] if item.get('role') == 'rock']
    images = list(_rock_images(act, ChunkArt(act), palettes(act), rows, cycle))
    if len(records) != len(images):
        raise ValueError(stale)
    for record, (image, metadata) in zip(records, images, strict=True):
        name, width, height, pixels, palette, pivot = image
        expected = dict(name=name, width=width, height=height, pivot=pivot,
                        rgbaSha256=lib.sha(lib.rgba_bytes(pixels, palette)), **metadata)
        if ('rockShade' in record) != ('rockShade' in metadata) or any(
                record.get(key) != value for key, value in expected.items()):
            raise ValueError(stale)


def _cooling_script():
    # word_78EAA / Run_PalRotationScript steps Normal_palette_line_3+$02 (5 words) once across 68 ticks
    source = lib.source('sonic3k.asm').decode()
    body = source.split('\nword_78EAA:', 1)[1].split('\n\tpalscriptrun', 1)[0]
    header = re.search(r'palscripthdr\s+Normal_palette_line_3\+\$02,\s*5,\s*2-1', body)
    if not header:
        raise ValueError('Unexpected Lava Reef cooling script header')
    rows = []
    for match in re.finditer(r'palscriptdata\s+(\d+)\s*,\s*([^\n]+)', body):
        frames = int(match.group(1))
        words = tuple(int(word, 16) for word in re.findall(r'\$([0-9A-Fa-f]+)', match.group(2)))
        if frames <= 0 or frames % 4 or len(words) != LAVA_COLOUR_COUNT:
            raise ValueError('Unexpected Lava Reef cooling script entry')
        rows.append((frames, words))
    shades = list(dict.fromkeys(words for _, words in rows))
    order = [shades.index(words) for frames, words in rows for _ in range(frames // 4)]
    if len(rows) != 13 or len(shades) != 11 or len(order) != 17:
        raise ValueError('Unexpected Lava Reef cooling script shape')
    return {
        'source': 'sonic3k.asm:word_78EAA', 'ticksPerStep': 4,
        'shades': [list(words) for words in shades], 'order': order,
    }


def _lava_cycle(cooling):
    # AnPal_LRZ3 reloads $F after underflow, copies 4 words to Normal_palette_line_3+$02 and wraps the offset at $80
    source = lib.source('sonic3k.asm').decode()
    table = source.split('\nAnPal_PalLRZ12_1:', 1)[1].split('\nAnPal_PalLRZ12_2:', 1)[0]
    # the table mixes $ hex w/ a bare decimal
    words = [int(word.strip().replace('$', '0x'), 0) for line in re.findall(r'dc\.w([^;\n]+)', table)
             for word in line.split(',')]
    rows = [tuple(words[i:i + 4]) for i in range(0, len(words), 4)]
    shades = list(dict.fromkeys(rows))
    if len(words) != 64 or len(shades) != 13 or list(shades[0]) != cooling['shades'][0][:4]:
        raise ValueError('Unexpected Lava Reef act 3 lava palette cycle')
    return {'source': 'sonic3k.asm:AnPal_PalLRZ12_1', 'ticksPerStep': 16,
            'shades': [list(row) for row in shades], 'order': [shades.index(row) for row in rows]}


def _cooled_palette(base, words):
    start = LAVA_COLOUR_START * 3
    patch = lib.genesis_rgb(struct.pack(f'>{len(words)}H', *words))
    return base[:start] + patch + base[start + len(patch):]


def _chunk_pixels(art, chunk):
    low, high = art.chunk_base(chunk)
    return bytes(h or l for h, l in zip(high, low, strict=True))


def _uses_lava_colours(pixels):
    return any(LAVA_COLOUR_START <= pixel < LAVA_COLOUR_START + LAVA_COLOUR_COUNT for pixel in pixels)


def _background(act, art, rows, palette, hot, cooled=None):
    chunks = {n for row in rows for n in row[:16 if act == 1 else 4]}
    lava = set()
    if act == 1 and hot:
        lava = {rows[3][16], rows[4][16]}
    if act == 3:
        lava = {rows[2][6], rows[3][6]}
    for chunk in sorted(chunks | lava):
        pixels = _chunk_pixels(art, chunk)
        # act 3 chunks 32 & 15 only show after the chase; Boss Act.bin keeps hot lava, so cold uses word_78EAA's end
        pal = cooled if act == 3 and not hot and chunk in lava and cooled is not None else palette
        lib.emit('background', f'lrz{act}-bg-{hot}-{chunk}', 128, 128, pixels, pal, {'x': 0, 'y': 0},
                 act=act, transparent=chunk in lava, chunk=chunk, wet=False, hot=hot)


def _cooling_background(act, art, rows, hot_palette, cooling):
    # emit intermediate cooling frames (and act 3's final cooled cavern chunks) only where lava indices appear
    chunks = {n for row in rows[:4] for n in row[:16 if act == 1 else 4]}
    lava = {rows[2][6], rows[3][6]} if act == 3 else set()
    for chunk in sorted(chunks | lava):
        pixels = _chunk_pixels(art, chunk)
        if not _uses_lava_colours(pixels):
            continue
        last_step = len(cooling['shades']) - (1 if act == 3 and chunk in lava else 0)
        for step in range(1, last_step):
            pal = _cooled_palette(hot_palette, cooling['shades'][step])
            lib.emit('background', f'lrz{act}-bg-cool-{step}-{chunk}', 128, 128, pixels, pal, {'x': 0, 'y': 0},
                     act=act, transparent=chunk in lava, role='cool-chunk', chunk=chunk, coolStep=step, wet=False)


def _lava_columns(art, rows, palette, shade=0):
    # slice chunks 32 & 15 into minimal 16x256 columns so stock Scratch can slope the arena lava without clipping
    surface = _chunk_pixels(art, rows[2][6])
    depth = _chunk_pixels(art, rows[3][6])
    cols = [
        b''.join(surface[y * 128 + c * 16:y * 128 + (c + 1) * 16] for y in range(128))
        + b''.join(depth[y * 128 + c * 16:y * 128 + (c + 1) * 16] for y in range(128))
        for c in range(8)
    ]
    period = next(p for p in (1, 2, 4, 8) if all(cols[c] == cols[c % p] for c in range(8)))
    label, extra = (f'lava-{shade}-', {'lavaShade': shade}) if shade else ('', {})
    for column in range(period):
        lib.emit('background', f'lrz3-lava-col-{label}{column}', 16, 256, cols[column], palette, {'x': 0, 'y': 0},
                 act=3, transparent=True, role='lava-column', column=column, wet=False, hot=1, **extra)


def _cavern_lava_strip(art, rows):
    # row 2 chunks 38..41 hold all 352 animated cavern lava pixels (indices 33..36), identical across cool & hot
    chunks = [_chunk_pixels(art, chunk) for chunk in rows[2][:4]]
    full = bytearray(512 * 128)
    for col, pixels in enumerate(chunks):
        for y in range(128):
            row_start = y * 128
            dst = y * 512 + col * 128
            for x in range(128):
                pixel = pixels[row_start + x]
                if LAVA_COLOUR_START <= pixel < LAVA_COLOUR_START + 4:
                    full[dst + x] = pixel
    box = lib.crop_box(bytes(full), 512, 128)
    left, top, right, bottom = box
    return right - left, bottom - top, lib.crop(bytes(full), 512, box), {'left': left, 'top': top}


def _shaded_lava(act, art, rows, colours, cycle):
    # only the cells & strip images that hold lava colours get new art. every other cell keeps its name
    made = {}
    cavern_w, cavern_h, cavern_cut, cavern_crop = _cavern_lava_strip(art, rows)

    def shaded(name, pixels, still, palette):
        if name is None:
            return None
        box = lib.crop_bounds(lib.CELL_NAMES[name])
        cut = lib.crop(pixels, lib.CELL, box)
        key = (box, lib.rgba_bytes(cut, palette))
        if key[1] == lib.rgba_bytes(cut, still):
            return name
        if key not in made:
            # emit_cell shares a record by its indices alone, so drop the last palette's
            lib.CELL_RECORDS.pop((act, False, box, cut), None)
            made[key] = lib.emit_cell(f'lrz{act}-', pixels, box, False, palette, act)
        return made[key]

    chunks = lib.cell_table(act)['chunks']
    for shade, words in enumerate(cycle['shades'][1:], 1):
        for label, base in LAVA_VARIANTS.items():
            palette = _cooled_palette(colours[base], words)
            for chunk, passes in chunks.items():
                for pixels, priority in zip(art.chunk_base(int(chunk)), ('low', 'high'), strict=True):
                    if priority in passes:
                        cells = [lib.cell_of(pixels, i) for i in range(16)]
                        passes[priority][f'{label}-{shade}'] = [
                            shaded(name, cell, colours[base], palette)
                            for name, cell in zip(passes[priority][base], cells, strict=True)]
        hot = _cooled_palette(colours['hot'], words)
        for chunk in (rows[2][6], rows[3][6]):
            lib.emit('background', f'lrz{act}-bg-lava-{shade}-{chunk}', 128, 128, _chunk_pixels(art, chunk), hot,
                     {'x': 0, 'y': 0}, act=act, transparent=True, role='lava-chunk', chunk=chunk, lavaShade=shade,
                     wet=False)
        lib.emit('background', f'lrz{act}-cavern-lava-{shade}', cavern_w, cavern_h, cavern_cut, hot,
                 {'x': 0, 'y': 0}, act=act, transparent=True, role='cavern-lava', lavaShade=shade,
                 crop=cavern_crop, wet=False)
        _lava_columns(art, rows, hot, shade)


def _fire_cycle():
    source = lib.source('sonic3k.asm').decode()
    table = source.split('\nAnPal_PalLRZ3:', 1)[1].split('\nAnPal_PalHPZ:', 1)[0]
    words = [int(word, 16) for word in re.findall(r'\$([0-9A-F]+)', table)]
    rows = list(zip(words[::2], words[1::2], strict=True))
    shades = list(dict.fromkeys(rows))
    if len(rows) != 15 or len(shades) != 6:
        raise ValueError('Unexpected Lava Reef fire cycle')
    return {'source': 'sonic3k.asm:AnPal_PalLRZ3', 'ticksPerStep': 8,
            'shades': [list(row) for row in shades], 'order': [shades.index(row) for row in rows]}


def _flash_colours(colours, cycle):
    # sub_85EB4 saturates each channel separately. sub_85F2A subtracts only if above the target,
    # even if AnPal_LRZ3 has just written something darker. work in the original three-bit channels.
    hot = colours['hot']
    levels = [n * 255 // 7 for n in range(8)]

    def fade(base, steps, target=None):
        if target is None:
            return bytes(levels[min(7, levels.index(value) + steps)] for value in base)
        return bytes(levels[max(min(levels.index(value), levels.index(goal)), levels.index(value) - steps)]
                     for value, goal in zip(base, target, strict=True))

    white = fade(hot, 7)
    glow = [fade(colours['cool'], n) for n in range(1, 8)] + [fade(white, n, hot) for n in range(8)]
    # tint -4..-1 counts pulses since a fresh cycle write, 0..7 rises to white, 8..13 falls from it
    tints = []
    for shade in cycle['order']:
        base = _cooled_palette(hot, cycle['shades'][shade])
        tints.extend(fade(base, n, hot) for n in range(4, 0, -1))
        tints.extend(fade(base, n) for n in range(8))
        tints.extend(fade(white, n, hot) for n in range(1, 7))
    # only indices 33..36 matter on this patch
    tints = [hot[:99] + palette[99:111] + hot[111:] for palette in tints]
    unique = list(dict.fromkeys(tints))
    return glow, unique, [unique.index(palette) for palette in tints]


def _fire_patches(art, grids, sparks, glow, tints, order):
    # emit only cropped changes, shared across chunks w/ identical masks. the fire patch stays independent
    # of both the lava cycle and the cooling script. only the stationary opening needs the other two patches.
    rows = grids['foreground']['rows']
    before = {n for row in rows[7:11] for n in row[:5]}
    after = {rows[10][0], 0x15, 0x16}
    rises = set(order[i + n] for i in range(0, len(order), 18) for n in range(5, 12))
    falls = {order[i + n] for i in range(0, len(order), 18) for n in (*range(5), *range(11, 18))}
    records = {}

    def patch(role, pixels, palettes, indices):
        box = lib.crop_box(pixels, 128, 128)
        if not box:
            return
        left, top, right, bottom = box
        # the filled lava below the crust repeats every 64 x 32
        if role == 'tint' and chunk == rows[10][0]:
            right, bottom = 64, 32
        cut = lib.crop(pixels, 128, (left, top, right, bottom))
        for step in sorted(indices):
            palette = palettes[step]
            key = (priority, left, top, right, bottom, lib.rgba_bytes(cut, palette))
            if key not in records:
                records[key] = lib.emit('background', f'lrz3-{role}-{priority}-{chunk}-{step}',
                                        right - left, bottom - top, cut, palette, {'x': 64 - left, 'y': 64 - top},
                                        act=3, wet=False, role='fire-patch', priority=priority, patches=[])
            records[key]['patches'].append([role, chunk, step])

    for chunk in sorted(map(int, lib.cell_table(3)['chunks'])):
        for priority, pixels in enumerate(art.chunk_base(chunk)):
            patch('fire', bytes(p if p in (60, 61) else 0 for p in pixels), sparks, range(len(sparks)))
            if chunk not in before | after:
                continue
            lit = (set(range(7)) if chunk in before else set()) | (set(range(7, 14)) if chunk in after else set())
            shades = (rises if chunk in before else set()) | (falls if chunk in after else set())
            patch('glow', bytes(p if not 33 <= p <= 36 else 0 for p in pixels), glow, lit)
            patch('tint', bytes(p if 33 <= p <= 36 else 0 for p in pixels), tints, shades)


def _ignition(art, grids, colours, cycle):
    fire = _fire_cycle()
    glow, tints, fire['tints'] = _flash_colours(colours, cycle)
    lib.map_catalog(3)['animations']['fire'] = fire
    hot = colours['hot']
    sparks = [hot[:180] + lib.genesis_rgb(struct.pack('>2H', *pair)) + hot[186:] for pair in fire['shades']]
    _fire_patches(art, grids, sparks, glow, tints, fire['tints'])
    rows = grids['background']['rows']
    width, height, pixels, crop = _cavern_lava_strip(art, rows)
    for index, palette in enumerate(tints):
        lib.emit('background', f'lrz3-tint-{index}', width, height, pixels, palette, {'x': 0, 'y': 0},
                 role='cavern-tint', act=3, crop=crop, wet=False)
    # only the three visible bands at the stationary opening, independent of the lava overlay
    bands = []
    for row in range(3):
        chunks = [_chunk_pixels(art, n) for n in rows[row][:4]]
        bands.append(b''.join(chunk[y:y + 128] for y in range(0, 16384, 128) for chunk in chunks))
    for index, palette in enumerate(glow[:14], 1):
        for row, band in enumerate(bands):
            lib.emit('background', f'lrz3-glow-{index}-{row}', 512, 128, band, palette, {'x': 0, 'y': 0},
                     role='cavern-glow', act=3, glow=index, row=row, transparent=False, wet=False)


def shot_background(act, art, rows):
    def pixel(x, y, left, top):
        px = (x + left // 8) % (2048 if act == 1 else 512)
        py = (y + top * (4 if act == 1 else 3) // 32) % 512
        low, high = art.chunk_base(rows[py // 128][px // 128])
        index = py % 128 * 128 + px % 128
        return high[index] or low[index]

    return pixel


def menu_shot(act, art, background, palette):
    """Render a 640x360 still capture of the act start for the zone menu."""
    width, height = 640, 360
    plane = layout(act)['foreground']
    start = level(act)['start']
    left, top = start['x'] - width // 2, start['y'] - height // 2
    pixels = bytearray(width * height)
    for y in range(height):
        wy = top + y
        for x in range(width):
            wx = left + x
            colour = 0
            if 0 <= wy < len(plane['rows']) * 128 and 0 <= wx < plane['widthChunks'] * 128:
                low, high = art.chunk_base(plane['rows'][wy // 128][wx // 128])
                at = (wy % 128) * 128 + (wx % 128)
                colour = high[at] or low[at]
            pixels[y * width + x] = colour or background(x, y, left, top)
    path = lib.ZONE / f'assets/menu/act{act}.png'
    data = lib.png_bytes(width, height, bytes(pixels), palette, False)
    lib.write_atomic(path, data)
    lib.CATALOG.setdefault('menuShots', []).append({'path': lib.rel(path), 'sha256': lib.sha(data), 'act': act})


def palettes(act):
    normal = lib.palettes(level(act)['palette']['source'])[0]
    if act == 1:
        cold = lib.palettes('Levels/LRZ/Palettes/2.bin')[0][:96]
        cold += lib.genesis_rgb(lib.source('Levels/LRZ/Palettes/Miniboss 3.bin'))
        return {'cool': cold, 'hot': normal}
    if act == 3:
        return {'cool': normal, 'hot': lib.palettes('Levels/LRZ/Palettes/Boss Act Fire.bin')[0]}
    return {'cool': normal}


def _act1_cool_chunks(fg_rows):
    # act 1 phase 2 pins the camera at (0x2CA0, 0x780). cover up to 21:9 widescreen plus shake margin
    height, width = len(fg_rows), len(fg_rows[0])
    r0, r1 = max(0, (0x780 - 256) // 128), min(height - 1, (0x780 + 256) // 128)
    c0, c1 = max(0, (0x2CA0 - 448) // 128), min(width - 1, (0x2CA0 + 448) // 128)
    return {fg_rows[r][c] for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)}


def _emit_cooling_cells(act, art, chunks, cool_chunks, hot_palette, cooling):
    # deduplicate cells whose rendered rgba matches hot or an earlier cooling shade
    seen_keys = set()
    by_rgba = {}
    for (a, wet, box, cut), record in lib.CELL_RECORDS.items():
        if a == act:
            seen_keys.add((wet, box, cut))
            by_rgba[(wet, box, cut, lib.rgba_bytes(cut, hot_palette))] = record
    table_chunks = lib.cell_table(act)['chunks']
    for step, label in enumerate(COOL_VARIANTS, 1):
        pal = _cooled_palette(hot_palette, cooling['shades'][step])
        for key in [k for k in lib.CELL_RECORDS if k[0] == act]:
            del lib.CELL_RECORDS[key]
        for wet, box, cut in seen_keys:
            cached = by_rgba.get((wet, box, cut, lib.rgba_bytes(cut, pal)))
            if cached is not None:
                lib.CELL_RECORDS[(act, wet, box, cut)] = cached
        for chunk in sorted(cool_chunks):
            art.emit(act, chunk, pal, label)
        for (a, wet, box, cut), record in lib.CELL_RECORDS.items():
            if a == act:
                seen_keys.add((wet, box, cut))
                by_rgba[(wet, box, cut, lib.rgba_bytes(cut, pal))] = record
        for chunk in sorted(chunks - cool_chunks):
            for by_var in table_chunks.get(str(chunk), {}).values():
                if 'hot' in by_var:
                    by_var[label] = list(by_var['hot'])


def prepare(_pals):
    cooling = _cooling_script()
    lava = _lava_cycle(cooling)
    for act in (1, 2, 3):
        art = ChunkArt(act)
        colours = palettes(act)
        grids = layout(act)
        has_cooling = act in (1, 3)
        variants = [*colours, *COOL_VARIANTS] if has_cooling else list(colours)
        if act == 3:
            variants += [f'{label}-{shade}' for label in LAVA_VARIANTS for shade in range(1, len(lava['shades']))]
        lib.cell_table(act, variants=variants)
        lib.map_catalog(act)['animations']['terrain'] = {'source': f'AniPLC_LRZ{act}', 'banks': art.banks}
        if has_cooling:
            lib.map_catalog(act)['animations']['cooling'] = cooling
        if act == 3:
            lib.map_catalog(act)['animations']['lava'] = lava
        chunks = {n for row in grids['foreground']['rows'] for n in row}
        chunks.update({1: {0xF6, 0x9C, 0x44, 0, 0x4A, 0x3E, 0x4B}, 2: set(), 3: {0x15, 0x16, 0x17}}[act])
        rows = grids['background']['rows']
        cooled = _cooled_palette(colours['hot'], cooling['shades'][-1]) if has_cooling else None
        for label, palette in colours.items():
            # the shared cell cache keys on water and indices. hot and cold are both dry, with distinct rgb lines
            for key in [k for k in lib.CELL_RECORDS if k[0] == act]:
                del lib.CELL_RECORDS[key]
            for chunk in sorted(chunks):
                art.emit(act, chunk, palette, label)
            _background(act, art, rows, palette, int(label == 'hot'), cooled=cooled)
        if has_cooling:
            cool_chunks = _act1_cool_chunks(grids['foreground']['rows']) if act == 1 else chunks
            _emit_cooling_cells(act, art, chunks, cool_chunks, colours['hot'], cooling)
            _cooling_background(act, art, rows, colours['hot'], cooling)
        if act == 3:
            _lava_columns(art, rows, colours['hot'])
            _shaded_lava(act, art, rows, colours, lava)
            _ignition(art, grids, colours, lava)
        if act < 3:
            _rocks(act, art, colours)
            menu_shot(act, art, shot_background(act, art, rows), colours['hot' if act == 1 else 'cool'])
