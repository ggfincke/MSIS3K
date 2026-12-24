# zones/launch-base/intake/intake_world.py
# launch base's terrain cells w/ their tile banks & palette cycle, act 2's static water line & the menu shots

import json
import struct

import s3k_assets as lib

LEVEL = lib.read_original('zones/launch-base/intake/intake_world.py', 'LEVEL', str)
DECODED = lib.PROJECT / 'reference/launch-base/decoded'
TILES = f'{LEVEL}/Animated Tiles'
WATER_PALETTE = f'{LEVEL}/Palettes/Act 2 Water.bin'
# AnPal_LBZ1 / AnPal_LBZ2 (loc_2516): every 4 ticks the next of 3 colour triples goes to Normal_palette_line_3+$10,
# palette entries 40-42, from its first call at tick 0
CYCLE_FIRST, CYCLE_COUNT, CYCLE_TICKS = 40, 3, 4
# LBZ1_RotateChunks: each fresh load (both acts) turns chunk $DB's 64 block words right by 24, three block rows down;
# $DB has no solidity in either act, so only the art moves
ROTATED_CHUNK, ROTATE_WORDS = 0xDB, 24
# chunks act 1's raw foreground never places that play writes, for LBZ1_ScreenInit and the arena signal
# (events/triggers.py drawn_at names where)
EXTRA_CHUNKS = lib.read_original('zones/launch-base/intake/intake_world.py', 'EXTRA_CHUNKS', dict)
# the cycled entries take index 128 + 3 * phase + k in a cell's own pixels, so each phase is an image of its own
CYCLE_BASE = lib.read_original('zones/launch-base/intake/intake_world.py', 'CYCLE_BASE', int)
# where act 2's water rests (Water_level_table, CheckLevelForWater); the engine's water y is negative
WATER_Y = lib.read_original('zones/launch-base/intake/intake_world.py', 'WATER_Y', int)


def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_text())


def layout(act):
    return json.loads((DECODED / f'act{act}/layout.json').read_text())


def level_palette(act):
    return f'{LEVEL}/Palettes/{act}.bin'


# the tile banks each act's AnimateTiles routine writes, as (label, source, first tile, tile count, frame offsets in
# tiles, ticks per frame); AnimateTiles_DoAniPLC shows a frame for its duration + 1 ticks, and the moving belts' 16 frames
# at $160 change every 4 ticks (Anim_Counters reset to 3). act 1 runs AniPLC_LBZ1 and AniPLC_LBZSpec, whose two banks are
# act 2's AniPLC_LBZ2 at the same tiles
def banks(act):
    belts = ('belts', f'{TILES}/0.unc', 0x160, 16, [16 * k for k in range(16)], [4] * 16)
    own = []
    for index, bank in enumerate(level(act)['animatedTiles']['declarations']):
        durations = [(bank['duration'] if bank['duration'] >= 0 else duration) + 1 for _, duration in bank['frameData']]
        own.append((f'aniplc-{index}', bank['source'], bank['vramTile'], bank['tiles'],
                    [offset for offset, _ in bank['frameData']], durations))
    if act == 2:
        return [belts, *own]
    special = level(2)['animatedTiles']['declarations']
    shared = [(f'aniplc-special-{index}', bank['source'], bank['vramTile'], bank['tiles'],
               [offset for offset, _ in bank['frameData']], [bank['duration'] + 1] * bank['frames'])
              for index, bank in enumerate(special)]
    return [belts, *own, *shared]


def cycle_colours(act):
    words = lib.asm_table(f'AnPal_PalLBZ{act}')
    assert len(words) == CYCLE_COUNT * 3, act
    return [lib.genesis_rgb(b''.join(word.to_bytes(2, 'big') for word in words[3 * k:3 * k + 3])) for k in range(3)]


# a pass w/ the cycled entries at their phase's slots, the rest as rendered
def cycled(pixels, phase):
    first = CYCLE_BASE + CYCLE_COUNT * phase - CYCLE_FIRST
    table = bytes(v + first if CYCLE_FIRST <= v < CYCLE_FIRST + CYCLE_COUNT else v for v in range(256))
    return pixels.translate(table)


# the dry variant's palette: the level's 64 entries, act 2's water entries at 64, then each cycle phase's triple
def dry_palette(act, pals):
    water = pals[1] if act == 2 else bytes(64 * 3)
    return pals[0] + water + b''.join(cycle_colours(act))


class ChunkRenders:
    """An act's chunk passes under each mix of tile bank frames, each chunk rendered only for the banks it reads."""

    def __init__(self, act):
        self.data = level(act)
        self.banks = banks(act)
        art = self.data['art']
        self.blocks = b''.join(lib.decompress(relative) for relative in art['blocks']['sources'])
        self.chunks = b''.join(lib.decompress(relative) for relative in art['chunks']['sources'])
        self.base_key = tuple(offsets[0] for *_, offsets, _ in self.banks)
        self.ticks = [[offset for offset, duration in zip(offsets, durations, strict=True) for _ in range(duration)]
                      for *_, offsets, durations in self.banks]
        self.tile_sets, self.passes, self.reads = {}, {}, {}
        self.whole = lib.render_chunks(self.tiles(self.base_key), art['blocks']['sources'], art['chunks']['sources'])
        # * the one-chunk renderer must draw every unrotated chunk as render_chunks does; then $DB takes its rotation
        tiles = self.tiles(self.base_key)
        assert all(render_chunk(tiles, self.blocks, self.words(n)) == self.whole[n]
                   for n in range(len(self.whole)) if n != ROTATED_CHUNK), act
        self.whole[ROTATED_CHUNK] = render_chunk(tiles, self.blocks, self.words(ROTATED_CHUNK))

    def tiles(self, key):
        if key not in self.tile_sets:
            replacements = [(source, first, [(offset * 32, (offset + count) * 32)])
                            for (_, source, first, count, _, _), offset in zip(self.banks, key, strict=True)]
            self.tile_sets[key] = lib.terrain_tiles(*self.data['art']['tiles']['sources'], replacements)
        return self.tile_sets[key]

    def words(self, chunk):
        words = struct.unpack('>64H', self.chunks[chunk * 128:chunk * 128 + 128])
        return words[-ROTATE_WORDS:] + words[:-ROTATE_WORDS] if chunk == ROTATED_CHUNK else words

    # the banks whose tiles a chunk's blocks name
    def banks_read(self, chunk):
        if chunk not in self.reads:
            tiles = {word & 0x7FF for block in self.words(chunk)
                     for word in struct.unpack('>4H', self.blocks[(block & 0x3FF) * 8:(block & 0x3FF) * 8 + 8])}
            self.reads[chunk] = {index for index, (_, _, first, count, _, _) in enumerate(self.banks)
                                 if any(first <= tile < first + count for tile in tiles)}
        return self.reads[chunk]

    # render_chunks' passes for one chunk, w/ the frames of only the banks it reads
    def chunk(self, key, chunk):
        used = self.banks_read(chunk)
        key = tuple(offset if index in used else self.base_key[index] for index, offset in enumerate(key))
        if key == self.base_key:
            return self.whole[chunk]
        if (key, chunk) not in self.passes:
            self.passes[key, chunk] = render_chunk(self.tiles(key), self.blocks, self.words(chunk))
        return self.passes[key, chunk]

    def base(self):
        return self.whole

    # bank i's distinct frames w/ the others at frame 0, and their play order
    def timeline(self, index):
        offsets = self.banks[index][4]
        distinct = list(dict.fromkeys(offsets))
        keys = [tuple(offset if i == index else key for i, key in enumerate(self.base_key)) for offset in distinct]
        return keys, [distinct.index(offset) for offset in offsets]

    def key_at(self, t):
        return tuple(ticks[t % len(ticks)] for ticks in self.ticks)


# one chunk's [low, high] passes as tools/media/s3k_assets.py render_chunks draws them
def render_chunk(tiles, blocks, words):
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


# every bank of one chunk pass as emit_cell_pass takes them: the tile banks, then the palette cycle as a bank of its own
def pass_banks(renders, chunk, priority, cycle):
    result = []
    for index, (label, *_, durations) in enumerate(renders.banks):
        keys, order = renders.timeline(index)
        frames = [cycle(renders.chunk(key, chunk)[priority], 0) for key in keys]
        result.append({'bank': label, 'frames': frames, 'order': order, 'durations': durations})
    base = renders.base()[chunk][priority]
    result.append({'bank': 'palette', 'frames': [cycle(base, phase) for phase in range(3)], 'order': [0, 1, 2],
                   'durations': [CYCLE_TICKS] * 3})
    return result


def oracle(renders, chunk, priority, cycle):
    return lambda t: cycle(renders.chunk(renders.key_at(t), chunk)[priority], t // CYCLE_TICKS % 3)


# act 2's surface cells: only the cell row the water line crosses, wet below the line in the water palette's entries
def surface(pixels, _phase=None):
    cut = WATER_Y % 128
    row = cut // 32 * 32
    buf = bytearray(len(pixels))
    for y in range(row, row + 32):
        line = pixels[y * 128:(y + 1) * 128]
        if y >= cut:
            line = bytes(_wet_index(v) for v in line)
        buf[y * 128:(y + 1) * 128] = line
    return bytes(buf)


def _wet_index(value):
    if not value:
        return 0
    if value >= CYCLE_BASE:
        value = CYCLE_FIRST + (value - CYCLE_BASE) % CYCLE_COUNT
    return value + 64


def _surface_cycle(pixels, phase):
    return surface(cycled(pixels, phase))


def _plain(pixels, _phase):
    return pixels


def prepare_terrain(act, pals):
    plane = layout(act)['foreground']
    prefix = '' if act == 1 else 'l2-'
    renders = ChunkRenders(act)
    dry =[('dry', False, dry_palette(act, pals))]
    variants = ['dry']
    wet_rows, water_chunks = set(), set()
    if act == 2:
        variants += ['wet', 'dry-surface']
        water_row = WATER_Y // 128
        wet_rows = {chunk for row in plane['rows'] for chunk in row}
        water_chunks = set(plane['rows'][water_row])
    lib.cell_table(act, variants=variants)
    for chunk in sorted({n for row in plane['rows'] for n in row} | EXTRA_CHUNKS[act]):
        for priority, label in enumerate(['low', 'high']):
            frame0 = cycled(renders.base()[chunk][priority], 0)
            lib.emit_cell_pass(prefix, frame0, pass_banks(renders, chunk, priority, cycled), dry,
                               oracle(renders, chunk, priority, cycled), chunk, label, act)
            if chunk in wet_rows:
                # the water palette has no cycle, so a wet cell keeps only the tile banks
                wet = [('wet', True, pals[1])]
                tile_banks = pass_banks(renders, chunk, priority, _plain)[:-1]
                lib.emit_cell_pass(prefix, renders.base()[chunk][priority], tile_banks, wet,
                                   oracle(renders, chunk, priority, _plain), chunk, label, act)
            if chunk in water_chunks:
                lib.emit_cell_pass(prefix, surface(frame0), pass_banks(renders, chunk, priority, _surface_cycle),
                                   [('dry-surface', False, dry_palette(act, pals))],
                                   oracle(renders, chunk, priority, _surface_cycle), chunk, label, act)
    section = lib.CATALOG if act == 1 else lib.CATALOG['act2']
    section['animations']['terrain'] = {
        'source': 's3.asm:AnimateTiles_LBZ1 / AnimateTiles_LBZ2 / AniPLC_LBZ1 / AniPLC_LBZSpec / AniPLC_LBZ2; '
                  f'AnPal_LBZ{act}',
        'note': 'each chunk pass is 16 cells in cellTable; an animated cell names its bank and timeline, tick 0 at '
                'phase 0 of the stage clock mod periodTicks; bank palette is AnPal_LBZ cycling entries 40-42',
        'banks': [{'bank': label, 'source': source, 'tileStart': first, 'tileCount': count, 'tileOffsets': offsets,
                   'durationsTicks': durations, 'periodTicks': sum(durations)}
                  for label, source, first, count, offsets, durations in renders.banks],
        'palette': {'entries': [CYCLE_FIRST, CYCLE_FIRST + CYCLE_COUNT - 1], 'phases': 3, 'ticks': CYCLE_TICKS},
        **({'water': {'y': WATER_Y, 'variants': variants}} if act == 2 else {}),
    }
    return renders


# a still camera view of the act's start for the zone menu: the background's base frame behind both terrain passes
def menu_shot(act, renders, background, palette):
    width, height = 640, 360
    plane = layout(act)['foreground']
    start = level(act)['start']
    left, top = start['x'] - width // 2, start['y'] - height // 2
    chunks = renders.base()
    pixels = bytearray(width * height)
    for y in range(height):
        wy = top + y
        for x in range(width):
            wx = left + x
            colour = 0
            if 0 <= wy < len(plane['rows']) * 128 and 0 <= wx < plane['widthChunks'] * 128:
                low, high = chunks[plane['rows'][wy // 128][wx // 128]]
                at = wy % 128 * 128 + wx % 128
                colour = high[at] or low[at]
            pixels[y * width + x] = colour or background(x, y, left, top)
    path = lib.ZONE / f'assets/menu/act{act}.png'
    data = lib.png_bytes(width, height, bytes(pixels), palette, False)
    lib.write_atomic(path, data)
    lib.CATALOG.setdefault('menuShots', []).append({'path': lib.rel(path), 'sha256': lib.sha(data), 'act': act})
