# zones/icecap/intake/intake_background.py
# prepare parallax scenery from the level's background plane and scrolling crystal tiles

import json
import struct
from pathlib import Path

import s3k_assets as lib

world = lib.load_module(Path(__file__).with_name('intake_world.py'))
AVALANCHE_COLUMNS = range(53, 56)
# first tile, tile count & phase count of each scrolling bank
BANKS = lib.read_original('zones/icecap/intake/intake_background.py', 'BANKS', list)


def tile_placements(chunk, blocks, *, high_only=False):
    for block_at, block in enumerate(chunk):
        for tile_at, tile in enumerate(blocks[block & 0x3ff]):
            if high_only and not tile & 0x8000:
                continue
            x = block_at % 8 * 16 + ((tile_at % 2) ^ bool(block & 0x400)) * 8
            y = block_at // 8 * 16 + ((tile_at // 2) ^ bool(block & 0x800)) * 8
            yield (x, y, tile & 2047, (tile >> 13) & 3, bool(tile & 0x800) ^ bool(block & 0x400),
                   bool(tile & 0x1000) ^ bool(block & 0x800))


def paint(placements, tiles):
    pixels = bytearray(128 * 128)
    for x, y, index, line, fx, fy in placements:
        tile = lib.flip(tiles[index], 8, 8, fx, fy).translate(bytes([0] + [v + line * 16 for v in range(1, 16)] + [0]*240))
        for row in range(8):
            start = (y + row) * 128 + x
            pixels[start:start + 8] = tile[row * 8:row * 8 + 8]
    return bytes(pixels)


def phase_tiles(bank):
    start, count, period = BANKS[bank]
    raw = lib.source(f'{world.LEVEL}/Animated Tiles/{bank + 1}.unc')
    frames = []
    for phase in range(period):
        if bank == 0:
            _, _, ranges = world.scrolling_tiles(2, phase, 0, 0)[0]
            data = b''.join(raw[a:b] for a, b in ranges)
        else:
            data = raw[4 * phase:4 * phase + count * 32]
        frames.append(dict(enumerate(lib.tile_pixels(data), start)))
    return frames


class CrystalColours:
    """Draw the two indoor colour cycles over both fixed and camera-dependent scenery."""

    def __init__(self, act):
        self.act = act
        self.scene = 'cavern' if act == 1 else 'underground'
        self.images = {}

    def sequence(self, pixels, index):
        start, _, _ = world.CYCLES[index]
        if start not in pixels and start + 1 not in pixels:
            return []
        mask = pixels.translate(bytes(v if v in (start, start + 1) else 0 for v in range(256)))
        left, top, right, bottom = box = lib.crop_box(mask, 128, 128)
        cropped = lib.crop(mask, 128, box)
        result = []
        for frame in range(len(world._cycle(index))):
            palette = world.cycle_palette(self.scene, index, frame)
            key = (box, cropped, palette[3 * start:3 * (start + 2)])
            if key not in self.images:
                name = f'icz{self.act}-crystal-{len(self.images)}'
                lib.emit('background', name, right - left, bottom - top, cropped, palette,
                         {'x': -left, 'y': -top}, act=self.act, layer='crystal-colours')
                self.images[key] = name
            result.append(self.images[key])
        return result

    def cycles(self, base, groups):
        rows = {}
        for source, frames in {'fixed': [base], **groups}.items():
            for index in (1, 2):
                phases = [self.sequence(frame, index) for frame in frames]
                if any(phases):
                    rows[f'{source}-{index}'] = phases
        return rows


def avalanche_overlays(layout, chunks, blocks, tiles, palette):  # noqa: PLR0913
    """Keep the snow slope's high-priority pixels above low-priority cave terrain."""
    results = {}
    for chunk in sorted({row[col] for row in layout for col in AVALANCHE_COLUMNS} - {0}):
        pixels = paint(tile_placements(chunks[chunk], blocks, high_only=True), tiles)
        name = f'icz1-avalanche-{chunk}'
        lib.emit('background', name, 128, 128, pixels, palette, {'x': 0, 'y': 0}, layer='avalanche')
        results[str(chunk)] = name
    return results


def prepare(act):
    folder = lib.PROJECT / 'reference/icecap/decoded' / f'act{act}'
    layout = json.loads((folder / 'layout.json').read_bytes())['background']['rows']
    chunks = list(struct.iter_unpack('>64H', (folder / 'chunks/combined.bin').read_bytes()))
    blocks = list(struct.iter_unpack('>4H', (folder / 'blocks/combined.bin').read_bytes()))
    tiles = lib.tile_pixels((folder / 'tiles/combined.bin').read_bytes())
    crystals = CrystalColours(act)
    colours = {}
    banks = [phase_tiles(i) for i in range(5 if act == 1 else 1)]
    bank_ids = {tile: i for i, frames in enumerate(banks) for tile in frames[0]}
    table = {}
    images = {}

    def costume(pixels, palette, opaque):
        if not opaque and not any(pixels):
            return None
        key = (pixels, opaque, tuple(palette[3*i:3*i+3] for i in sorted(set(pixels))))
        if key not in images:
            name = f'icz{act}-scenery-{len(images)}'
            lib.emit('background', name, 128, 128, pixels, palette, {'x': 0, 'y': 0},
                     act=act, transparent=not opaque, layer='scenery')
            images[key] = name
        return images[key]

    palettes = {s: world.scene_palette(s, [0]*4) for s, (_, a) in world.SCENES.items() if a == act}
    if act == 2:
        palettes['wet'] = lib.genesis_rgb(lib.source(f'{world.LEVEL}/Palettes/Act 2 Water.bin'))
    for chunk in sorted({n for row in layout for n in row}):
        placements = list(tile_placements(chunks[chunk], blocks))
        base = paint([p for p in placements if p[2] not in bank_ids], tiles)
        groups = {}
        for i, frames in enumerate(banks):
            draws = [p for p in placements if bank_ids.get(p[2]) == i]
            if draws:
                groups[i] = [paint(draws, frame) for frame in frames]
        colours[str(chunk)] = crystals.cycles(base, groups)
        table[str(chunk)] = {scene: {'base': costume(base, pal, True),
                                     'banks': {i: [costume(px, pal, False) for px in frames]
                                               for i, frames in groups.items()}}
                             for scene, pal in palettes.items()}
    section = lib.CATALOG if act == 1 else lib.CATALOG['act2']
    # the wider view can reach above the native sky; extend its first scanline into this margin
    column = 49 if act == 1 else 0
    sky_chunk = chunks[layout[0][column]]
    sky = paint(list(tile_placements(sky_chunk, blocks)), tiles)[0]
    dry = 'snowfield' if act == 1 else 'open-air'
    sky_image = costume(bytes([sky]) * 16384, palettes[dry], True)
    section['scenery'] = {'layout': layout, 'chunks': table, 'sky': sky_image, 'colours': colours,
                          'cycles': {str(i): {'ticks': world.CYCLES[i][1], 'count': len(world._cycle(i))}
                                     for i in (1, 2)}}
    if act == 1:
        section['scenery']['avalanche'] = avalanche_overlays(layout, chunks, blocks, tiles, palettes[dry])
    else:
        section['scenery']['seamSky'] = costume(bytes([sky]) * 16384, palettes['act-seam'], True)
