# zones/sky-sanctuary/intake/intake_world.py
# decode the ruins tile banks into shared terrain cells and background chunk stamps

from functools import lru_cache
import json
import struct

import s3k_assets as lib

DECODED = lib.PROJECT / 'reference/sky-sanctuary/decoded'


def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_bytes())


def layout(act):
    return json.loads((DECODED / f'act{act}/layout.json').read_bytes())


def _aniplc_banks(act):
    """Read AniPLC_SSZ timed tile banks. AnimateTiles_DoAniPLC holds each frame for duration + 1 ticks."""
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
    def __init__(self, act, custom=False):
        self.banks = _aniplc_banks(act)
        path = DECODED / f"act{act}"
        if custom:
            path = path / "art/custom"
        self.base_tiles = lib.tile_pixels((path / "tiles/combined.bin").read_bytes())
        self.blocks = (path / "blocks/combined.bin").read_bytes()
        self.chunks = (path / "chunks/combined.bin").read_bytes()
        self.custom = custom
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

    def emit(self, act, chunk, palette):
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
            target = 235 + chunk - 4 if self.custom else chunk
            lib.emit_cell_pass(f'ssz{act}-', base[index], banks, [('dry', False, palette)],
                               lambda tick, side=index: at(tick)[side], target, priority, act)


def shot_background(act, art, rows):
    def pixel(x, y, left, top):
        px = (x + left // 4) % (128 * len(rows[0]))
        py = (y + top // 2) % (128 * len(rows))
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


def island(art, rows, palette, source):
    # sub_58FBC scrolls this high plane b strip over low terrain. keep the opaque sky stamps intact
    for chunk in rows[2][1:3]:
        low, high = art.chunk_base(chunk)
        if any(low) or not any(high):
            raise ValueError('Unexpected SSZ2 island priority')
        lib.emit('background', f'ssz2-island-{chunk}', 128, 128, high, palette, {'x': 0, 'y': 0},
                 act=2, chunk=chunk, wet=False, priority='high', sourcePalette=source)


def prepare(_pals):
    for act in (1, 2):
        data = level(act)
        if (data['row'], data['objects']['count'], data['rings']['count']) != ((20, 213, 179), (21, 5, 0))[act - 1]:
            raise ValueError('Unexpected Sky Sanctuary source map')
        for group in data['art'].values():
            for path in group['sources']:
                lib.source(path)
        palette = lib.palettes(data['palette']['source'])[0]
        art, grids = ChunkArt(act), layout(act)
        lib.cell_table(act, variants=['dry'])
        if act == 1:
            lib.CATALOG['animations']['terrain'] = {'source': 'AniPLC_SSZ', 'banks': art.banks}
            for load in data['artSets']['custom']['loads']:
                lib.source(load['source'])
            tower = ChunkArt(1, custom=True)
            colours = lib.genesis_rgb(lib.source(data['artSets']['custom']['palette']['source']))
            for chunk in range(4, 10):
                tower.emit(1, chunk, palette[:48] + colours + palette[96:])
        for chunk in sorted({n for row in grids['foreground']['rows'] for n in row}):
            art.emit(act, chunk, palette)
        rows = grids['background']['rows']
        for chunk in sorted({n for row in rows for n in row}):
            low, high = art.chunk_base(chunk)
            pixels = bytes(h or l for h, l in zip(high, low, strict=True))
            lib.emit('background', f'ssz{act}-bg-{chunk}', 128, 128, pixels, palette, {'x': 0, 'y': 0},
                     act=act, transparent=False, chunk=chunk, wet=False)
        if act == 1:
            menu_shot(act, art, shot_background(act, art, rows), palette)
        else:
            island(art, rows, palette, data['palette']['source'])
            # loc_58AF6 replaces foreground rows 9 and 10 after the fight. append cells to keep arena names stable
            for chunk in range(0x17, 0x1A):
                art.emit(act, chunk, palette)
