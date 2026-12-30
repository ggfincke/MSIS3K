# zones/death-egg/intake/intake_world.py
# decode the death egg tile banks into shared terrain cells and background chunk stamps

from functools import lru_cache
import json
import re
import struct

import s3k_assets as lib

DECODED = lib.PROJECT / 'reference/death-egg/decoded'
LASER_ART = 'Levels/DEZ/Uncompressed Art/Final Boss Laser.unc'
LASER_TILE = 0x208
LASER_TILES = 4
LASER_CHUNKS = (3, 9, 27, 28)


def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_bytes())


def layout(act):
    return json.loads((DECODED / f'act{act}/layout.json').read_bytes())


def _cycle(source, label, width, steps):
    body = source.split('\n' + label + ':', 1)[1].split('\n\n', 1)[0]
    rows = []
    for line in re.findall(r'dc\.w[ \t]+([^;\n]+)', body):
        words = [int(word.strip().replace('$', '0x'), 0) for word in line.split(',')]
        rows.append(lib.genesis_rgb(struct.pack(f'>{width}H', *words)))
    if len(rows) != steps:
        raise ValueError(f'{label} expected {steps} steps')
    return rows


def _terrain_colours(act, palette, source):
    if act == 3:
        return palette, {'dry': [bytes(range(256))]}

    lights = _cycle(source, 'AnPal_PalDEZ12_1', 2, 12)
    panels = _cycle(source, 'AnPal_PalDEZ12_2', 5, 4)
    initial = 1 if act == 1 else 0
    if panels[3] != panels[1] or panels[initial] != palette[40 * 3:45 * 3]:
        raise ValueError('Unexpected Death Egg panel cycle or starting palette')
    # the first act starts at light step 10. the second loads two black lamps until the next write
    if act == 1:
        if lights[10] != palette[45 * 3:47 * 3]:
            raise ValueError('Unexpected Death Egg 1 lights')
    else:
        lights.append(palette[45 * 3:47 * 3])

    # emit_cell deduplicates by pixel index. share one palette across variants and reserve zero for transparency
    colours = [palette[i:i + 3] for i in range(0, len(palette), 3)]
    variants = {}
    for phase, panel in enumerate(panels[:3]):
        maps = []
        for light in lights:
            table = bytearray(range(256))
            for index, (colour,) in enumerate(struct.iter_unpack('3s', panel + light), 40):
                if colour not in colours[1:]:
                    colours.append(colour)
                table[index] = colours.index(colour, 1)
            maps.append(bytes(table))
        variants[f'p{phase}'] = maps
    return b''.join(colours), variants


def _laser_slices(source):
    """Read byte_81397's distinct sub_5A79E laser DMA frames from ArtUnc_DEZFBLaser."""
    body = source.split('\nbyte_81397:', 1)[1].split('\n\t\teven', 1)[0]
    values = [int(token.strip().replace('$', '0x'), 0)
              for line in re.findall(r'dc\.b[ \t]+([^;\n]+)', body)
              for token in line.split(',')]
    steps = []
    for index in range(0, len(values), 2):
        step = values[index]
        if step >= 0x80:
            break
        if step not in steps:
            steps.append(step)
    if not steps or steps[0] != 0:
        raise ValueError(f'Unexpected Death Egg 3 laser steps {steps}')
    raw = lib.source(LASER_ART)
    size = LASER_TILES * 32
    slices = []
    for step in steps:
        offset = (step + 2) << 2
        if offset < 0 or offset + size > len(raw):
            raise ValueError(f'Death Egg 3 laser step {step} falls outside {LASER_ART}')
        slices.append((step, lib.tile_pixels(raw[offset:offset + size])))
    if any(any(tile) for tile in slices[0][1]):
        raise ValueError('Expected DEZ3_ScreenInit laser load (d1=0) to clear tiles $208..$20B')
    return slices


def _aniplc_banks(act):
    """Read AniPLC_DEZ's eight timed tile banks. AnimateTiles_DoAniPLC holds each frame for duration + 1 ticks."""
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
    def __init__(self, act, laser_tiles=None):
        self.banks = _aniplc_banks(act)
        art = level(act)['art']
        self.base_tiles = lib.tile_pixels(b''.join(map(lib.decompress, art['tiles']['sources'])))
        if act == 3:
            # DEZ3_ScreenInit calls sub_5A79E with d1=0, overwriting $208..$20B placeholder digits
            initial = laser_tiles if laser_tiles is not None else lib.tile_pixels(
                lib.source(LASER_ART)[8:8 + LASER_TILES * 32],
            )
            self.base_tiles[LASER_TILE:LASER_TILE + LASER_TILES] = initial
        self.blocks = b''.join(map(lib.decompress, art['blocks']['sources']))
        self.chunks = lib.decompress(art['chunks']['sources'][0])
        self.sources = [lib.tile_pixels(lib.source(bank['source'])) for bank in self.banks]
        self.ticks = [[offset for offset, duration in zip(b['offsets'], b['durations'], strict=True)
                       for _ in range(duration)] for b in self.banks]

    def draw(self, chunk, offsets):
        tiles = list(self.base_tiles)
        for offset, bank, art in zip(offsets, self.banks, self.sources, strict=True):
            start, count = bank['vramTile'], bank['tiles']
            tiles[start:start + count] = art[offset:offset + count]
        return _render_chunk(tiles, self.blocks, struct.unpack_from('>64H', self.chunks, chunk * 128))

    def draw_laser(self, chunk, laser_tiles):
        tiles = list(self.base_tiles)
        tiles[LASER_TILE:LASER_TILE + LASER_TILES] = laser_tiles
        return _render_chunk(tiles, self.blocks, struct.unpack_from('>64H', self.chunks, chunk * 128))

    @lru_cache(maxsize=256)
    def chunk_base(self, chunk):
        return self.draw(chunk, [ticks[0] for ticks in self.ticks])

    def emit(self, act, chunk, palette, variants):
        base = self.chunk_base(chunk)
        words = struct.unpack_from('>64H', self.chunks, chunk * 128)
        ids = {tile & 2047 for word in words for tile in struct.unpack_from('>4H', self.blocks, (word & 1023) * 8)}
        live = [i for i, bank in enumerate(self.banks)
                if any(bank['vramTile'] <= tile < bank['vramTile'] + bank['tiles'] for tile in ids)]

        @lru_cache(maxsize=256)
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
            for label, maps in variants.items():
                _emit_variant((act, chunk, priority), (label, palette), base[index], banks, maps,
                              lambda tick, side=index: at(tick)[side])


def _emit_variant(where, variant, base, banks, maps, at):
    act, chunk, priority = where
    label, palette = variant
    # panels overlap moving tiles, so each shade needs its own tile frames. lamps occupy disjoint pixels
    frames = [base.translate(table) for table in maps]
    layers = [{**bank, 'frames': [image.translate(maps[0]) for image in bank['frames']]} for bank in banks]
    # slot 60 holds the act 2 load colour. the live lamp clock wraps before that slot
    durations = [5] * 12 + ([1] if act == 2 else [])
    if any(image != frames[0] for image in frames):
        layers.append({'bank': 'pal-12-1', 'frames': frames, 'durations': durations, 'order': list(range(len(frames)))})

    def oracle(tick):
        phase = tick % sum(durations) // 5 if act != 3 else 0
        return at(tick).translate(maps[phase])

    lib.emit_cell_pass(f'dez{act}-', frames[0], layers, [(label, False, palette)], oracle, chunk, priority, act)


def shot_background(act, art, rows):
    def pixel(x, y, left, top):
        px, py = (x - 160) % 384, (y - 68) % 256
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


def _emit_laser(art, chunk, base, palette, laser):
    if not laser or chunk not in LASER_CHUNKS:
        return
    # sub_5A79E DMAs ArtUnc_DEZFBLaser into $208..$20B while byte_81397 fires the beam
    for phase, (step, tiles) in enumerate(laser[1:], 1):
        low, high = art.draw_laser(chunk, tiles)
        beam = bytes(h or l for h, l in zip(high, low, strict=True))
        if beam != base:
            lib.emit('background', f'dez3-bg-{chunk}-p{phase}', 128, 128, beam, palette, {'x': 0, 'y': 0},
                     act=3, transparent=True, chunk=chunk, wet=False, phase=phase, laserStep=step,
                     sourceArt=LASER_ART)


def _background(act, art, grids, palette, source, laser=None):
    palettes = [palette]
    if act == 1:
        cycle = _cycle(source, 'AnPal_PalDEZ1', 4, 6)
        if cycle[4:] != cycle[2:0:-1] or cycle[0] != palette[60 * 3:]:
            raise ValueError('Unexpected Death Egg 1 backdrop cycle')
        palettes = [palette[:60 * 3] + colours for colours in cycle[:4]]
    rows = grids['background']['rows']
    chunks = {n for row in rows for n in row}
    if act == 3:
        # DEZ3 swaps the planes. the foreground holds the moving hull and head
        chunks.update(n for row in grids['foreground']['rows'] for n in row)
        chunks.update((3, 6, 9, 26))
    for chunk in sorted(chunks):
        low, high = art.chunk_base(chunk)
        pixels = bytes(h or l for h, l in zip(high, low, strict=True))
        if act == 3 and chunk in rows[1]:
            # the deck is made from individual falling blocks, so do not stamp a fixed copy underneath
            pixels = pixels[:96 * 128] + bytes(32 * 128)
        for phase, colours in enumerate(palettes):
            suffix = f'-p{phase}' if phase else ''
            lib.emit('background', f'dez{act}-bg-{chunk}{suffix}', 128, 128, pixels, colours, {'x': 0, 'y': 0},
                     act=act, transparent=act == 3, chunk=chunk, wet=False)
        _emit_laser(art, chunk, pixels, palette, laser)


def prepare(_pals):
    source = lib.source('sonic3k.asm').decode()
    for act in (1, 2, 3):
        laser = _laser_slices(source) if act == 3 else None
        art = ChunkArt(act, laser[0][1] if laser else None)
        palette = lib.palettes(level(act)['palette']['source'])[0]
        grids = layout(act)
        colours, variants = _terrain_colours(act, palette, source)
        lib.cell_table(act, variants=list(variants))
        lib.map_catalog(act)['animations']['terrain'] = {
            'source': f'AniPLC_DEZ; AnPal_DEZ{act}' if act < 3 else 'DEZ3_ScreenInit; sub_5A79E',
            'banks': art.banks,
        }
        chunks = {n for row in grids['foreground']['rows'] for n in row}
        chunks.update({1: [0xBD], 2: [0xD7, 0xDC, 0xBC], 3: []}[act])
        for chunk in sorted(chunks):
            art.emit(act, chunk, colours, variants)
        _background(act, art, grids, palette, source, laser)
        if act < 3:
            menu_shot(act, art, shot_background(act, art, grids['background']['rows']), palette)
