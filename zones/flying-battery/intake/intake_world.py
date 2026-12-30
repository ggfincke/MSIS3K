# zones/flying-battery/intake/intake_world.py
# decode the airship tile banks into shared terrain cells and background chunk stamps

from functools import lru_cache
import json
import struct

import s3k_assets as lib

DECODED = lib.PROJECT / 'reference/flying-battery/decoded'


def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_bytes())


def layout(act):
    return json.loads((DECODED / f'act{act}/layout.json').read_bytes())


def _aniplc_banks(act):
    """Read AniPLC_FBZ's five timed tile banks. AnimateTiles_DoAniPLC holds each frame for duration + 1 ticks."""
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
        self.base_tiles = lib.tile_pixels(lib.decompress(art['tiles']['sources'][0]))
        self.blocks = lib.decompress(art['blocks']['sources'][0])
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
            lib.emit_cell_pass(f'fbz{act}-', base[index], banks, [('dry', False, palette)],
                               lambda tick, side=index: at(tick)[side], chunk, priority, act)


def _clouds(palette):
    mapping = 'Levels/FBZ/Misc Object Data/Map - Act 2 Preboss.asm'
    source = 'Levels/FBZ/KosinskiM Art/Cloud.kosm'
    tiles = lib.decompress(source)
    for frame, pieces in enumerate(lib.mapping_frames(mapping)[0][1:], 1):
        width, height, pixels, pivot = lib.render_mapping(tiles, pieces, 3)
        lib.emit('background', f'fbz2-cloud-{frame}', width, height, pixels, palette, pivot, act=2,
                 sourceArt=source, sourceMapping=mapping, sourceFrame=frame, wet=False)
    asm = lib.source('sonic3k.asm').decode()

    def words(label):
        lines = asm.split('\n' + label + ':')[1].strip().splitlines()[:10]
        return [[lib.asm_number(n.strip()) for n in line.split('dc.w')[1].split(',')] for line in lines]

    speeds = [n // 2 for (n,) in words('FBZ2_CloudDeformIndex')]
    positions = words('FBZCloud_PositionFrameData')
    lib.map_catalog(2)['clouds'] = [[*row, speeds.index(9 - i)] for i, row in enumerate(positions)]


def _background(act, art, rows, palette):
    # the last palette line changes when the camera passes an airlock
    for group, (left, right, label) in enumerate(((0, 4, 'Indoors'), (4, 8, 'Outdoors'), (8, 37, 'Outdoors'))):
        if left >= len(rows[0]):
            continue
        colours = lib.genesis_rgb(lib.source(f'Levels/FBZ/Palettes/FBZ BG {label}.bin'))
        bank = palette[:150] + colours + palette[174:]
        if group == 2:
            bank = bank[:147] + lib.genesis_rgb(bytes.fromhex('0eee')) + bank[150:]
            _clouds(bank)
        for chunk in sorted({n for row in rows for n in row[left:right]}):
            low, high = art.chunk_base(chunk)
            pixels = bytes(h or l for h, l in zip(high, low, strict=True))
            lib.emit('background', f'fbz{act}-bg-{group}-{chunk}', 128, 128, pixels, bank, {'x': 0, 'y': 0},
                     act=act, transparent=False, chunk=chunk, group=group, wet=False)


def shot_background(act, art, rows):
    def pixel(x, y, left, top):
        px = (x + left // 4) % 512
        py = (y + top * 31 // 64) % 1536
        offset = 0
        if act == 1:
            offset, py = 4, (y + 22) % 256
        low, high = art.chunk_base(rows[py // 128][offset + px // 128])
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


def prepare(_pals):
    for act in (1, 2):
        art = ChunkArt(act)
        palette = lib.palettes(level(act)['palette']['source'])[0]
        grids = layout(act)
        lib.cell_table(act, variants=['dry'])
        lib.map_catalog(act)['animations']['terrain'] = {'source': f'AniPLC_FBZ{act}', 'banks': art.banks}
        for chunk in sorted({n for row in grids['foreground']['rows'] for n in row}):
            art.emit(act, chunk, palette)
        rows = grids['background']['rows']
        _background(act, art, rows, palette)
        menu_shot(act, art, shot_background(act, art, rows), palette)
