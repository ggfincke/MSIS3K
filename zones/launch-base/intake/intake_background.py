# zones/launch-base/intake/intake_background.py
# cut launch base's background planes into band strips, each camera-keyed tile phase an image of its own

from pathlib import Path

import s3k_assets as lib

world = lib.load_module(Path(__file__).with_name('intake_world.py'))
story = lib.load_module(Path(__file__).with_name('intake_terrain_story.py'))
STRIP_WIDTH, STRIP_ROWS = 512, 32
# AnimateTiles_LBZ1 (loc_2716E): phase (Events_bg+$10 - Camera_X_pos_BG_copy) & $1F rotates the 20 tiles of
# ArtUnc_AniLBZ1_1 at $350 by word_2721A's split and puts tile (phase & 7) of ArtUnc_AniLBZ1_2 at $364
ACT1_SPLITS = lib.read_original('zones/launch-base/intake/intake_background.py', 'ACT1_SPLITS', list)
# AnimateTiles_LBZ2 (loc_27264): phase (Events_bg+$12 - Camera_X_pos_BG_copy) & $F picks 2 tiles of ArtUnc_AniLBZ2_2
ACT2_TILE, ACT2_PHASES = 0x2E3, 16
# scroll speeds as (numerator, denominator, offset or drift), then band 15's (lines, numerator, denominator) pieces
ACT1_SPEEDS = lib.read_original('zones/launch-base/intake/intake_background.py', 'ACT1_SPEEDS', list)
ACT2_SPEEDS = lib.read_original('zones/launch-base/intake/intake_background.py', 'ACT2_SPEEDS', dict)
WATERLINE_PIECES = lib.read_original('zones/launch-base/intake/intake_background.py', 'WATERLINE_PIECES', list)


def _act1_phase(phase):
    strip = lib.source(f'{world.TILES}/Act1 1.unc')
    first, second = ACT1_SPLITS[phase >> 3]
    start = (phase & 7) * 640
    data = strip[start + (phase >> 3) * 160:start + (phase >> 3) * 160 + first * 2] + strip[start:start + second * 2]
    data += lib.source(f'{world.TILES}/Act1 2.unc')[(phase & 7) * 32:(phase & 7) * 32 + 32]
    assert len(data) == 21 * 32, phase
    return 0x350, data


def _act2_phase(phase):
    return ACT2_TILE, lib.source(f'{world.TILES}/Act2 2.unc')[phase * 64:phase * 64 + 64]


def phase_tiles(act):
    return [_act1_phase(phase) for phase in range(32)] if act == 1 else [_act2_phase(p) for p in range(ACT2_PHASES)]


# LBZ1_Deform: bg y (camera y - shake) / 16 + shake; each band of LBZ1_BGDeformArray at its own fraction of camera x
# plus an offset, the integer part of the 16.16 sum
def act1_bands():
    speeds = ACT1_SPEEDS
    return [{'top': top, 'height': height, 'speedNumerator': n, 'speedDenominator': d, 'drift': 0, 'offset': offset}
            for (top, height), (n, d, offset) in zip(_rows(lib.asm_table('LBZ1_BGDeformArray'), 384), speeds,
                                                    strict=True)]


# LBZ2_Deform w/ the camera at the water line's equilibrium (Events_bg+$10 0): LBZ2_CloudDeformArray's 13 cloud bands at
# (k + 1) * (camera x / 64 + the $E00-a-tick accumulator), the 224-line band as its equilibrium pieces,
# and the rest at their own fractions of camera x (band 16 is Events_bg+$12, band 17 Camera_X_pos_BG_copy)
def act2_bands():
    heights = lib.asm_table('LBZ2_BGDeformArray')
    clouds = [offset // 2 for offset in lib.asm_table('LBZ2_CloudDeformArray')]
    rows = _rows([height & 0x7FFF if height != 0x7FFF else 0x7FFF for height in heights], 1536)
    speeds = {band: (k + 1, 64, k + 1) for k, band in enumerate(clouds)}
    speeds |= ACT2_SPEEDS
    bands = []
    for band, (top, height) in enumerate(rows):
        if band != 15:
            n, d, drift = speeds[band]
            bands.append({'top': top, 'height': height, 'speedNumerator': n, 'speedDenominator': d, 'drift': drift,
                          'offset': 0})
            continue
        # the 224 lines top down: two pieces, then the underwater groups, each a sixteenth of camera x faster than the
        # one above it (loc_546FA & loc_54726 step them bottom up)
        for lines, n, d in WATERLINE_PIECES:
            bands.append({'top': top, 'height': lines, 'speedNumerator': n, 'speedDenominator': d, 'drift': 0,
                          'offset': 0, 'waterline': True})
            top += lines
    return bands


def _rows(heights, plane_height):
    rows, top = [], 0
    for height in heights:
        height = plane_height - top if height == 0x7FFF else height
        rows.append((top, height))
        top += height
    assert top == plane_height
    return rows


# the background plane drawn whole for each tile phase (index 0 the base art): low pass, then the high pass over it
def plane_phases(act, renders, *, knuckles=False):
    plane = world.layout(act)['background']
    rows = story.knuckles_rows(plane['rows']) if knuckles else plane['rows']
    ids = sorted({n for row in rows for n in row})
    width, height = plane['widthChunks'] * 128, plane['heightChunks'] * 128
    images = []
    for first, data in phase_tiles(act):
        tiles = list(renders.tiles(renders.base_key))
        for k, tile in enumerate(lib.tile_pixels(data)):
            tiles[first + k] = tile
        chunks = {n: world.render_chunk(tiles, renders.blocks, renders.words(n)) for n in ids}
        buf = bytearray(width * height)
        for cy, row in enumerate(rows):
            for cx, n in enumerate(row):
                low, high = chunks[n]
                merged = bytes(h or lo for lo, h in zip(low, high, strict=True))
                for y in range(128):
                    at = (cy * 128 + y) * width + cx * 128
                    buf[at:at + 128] = merged[y * 128:y * 128 + 128]
        images.append(bytes(buf))
    return width, height, images


class Strips:
    """Emit each band's 512 px strips per column, w/ an image per phase only where the camera-keyed tiles show."""

    def __init__(self, act, width, images, variants):
        self.act, self.width, self.images, self.variants = act, width, images, variants
        self.names = {}

    def name(self, pixels, label, palette, rows):
        key = (pixels, label)
        if key not in self.names:
            prefix = '' if self.act == 1 else 'l2-'
            name = f'{prefix}bg-{len(self.names):03d}' + ('-wet' if label == 'wet' else '')
            lib.emit('background', name, STRIP_WIDTH, rows, pixels, palette, {'x': 0, 'y': 0}, act=self.act,
                     wet=label == 'wet', layer='strip', transparent=False)
            self.names[key] = name
        return self.names[key]

    def piece(self, top, rows):
        columns = self.width // STRIP_WIDTH
        cut = [[b''.join(image[(top + y) * self.width + c * STRIP_WIDTH:(top + y) * self.width + (c + 1) * STRIP_WIDTH]
                         for y in range(rows)) for c in range(columns)] for image in self.images]
        phased = any(cut[p] != cut[0] for p in range(len(cut)))
        frames = cut if phased else cut[:1]
        return phased, {label: [[self.name(pixels, label, palette, rows) for pixels in frame] for frame in frames]
                        for label, palette in self.variants}


def prepare(act, renders, pals):
    width, height, images = plane_phases(act, renders)
    if act == 2:
        water = lib.load_module(Path(__file__).with_name('intake_water.py'))
        water.prepare_background(renders, world.layout(2)['background']['rows'], images, pals)
    bands = act1_bands() if act == 1 else act2_bands()
    variants = [('dry', pals[0])] + ([('wet', pals[1])] if act == 2 else [])
    # the background reads palette line 3 only, which AnPal_LBZ never writes
    assert not any(world.CYCLE_FIRST <= v < world.CYCLE_FIRST + world.CYCLE_COUNT for v in set(images[0])), act
    strips = Strips(act, width, images, variants)
    alternate = None
    if act == 1:
        _, _, other = plane_phases(act, renders, knuckles=True)
        alternate = Strips(act, width, other, [('dry', pals[0])])
        alternate.names = strips.names
    pieces = []
    for band_index, band in enumerate(bands):
        for top in range(band['top'], band['top'] + band['height'], STRIP_ROWS):
            rows = min(STRIP_ROWS, band['top'] + band['height'] - top)
            phased, art = strips.piece(top, rows)
            if alternate is not None:
                other_phased, other_art = alternate.piece(top, rows)
                art['knuckles'] = other_art['dry']
                if phased or other_phased:
                    for label, frames in art.items():
                        if len(frames) == 1:
                            art[label] = frames * len(images)
                    phased = True
            pieces.append({'band': band_index, 'top': top, 'height': rows, 'phased': phased, 'art': art})
    section = lib.CATALOG if act == 1 else lib.CATALOG['act2']
    section['backgroundBands'] = {
        'source': 's3.asm:' + ('LBZ1_Deform / LBZ1_BGDeformArray / AnimateTiles_LBZ1' if act == 1 else
                               'LBZ2_Deform / LBZ2_BGDeformArray / LBZ2_CloudDeformArray / AnimateTiles_LBZ2'),
        'planeWidth': width, 'planeHeight': height, 'stripWidth': STRIP_WIDTH, 'columns': width // STRIP_WIDTH,
        'phases': len(images), 'bands': bands, 'pieces': pieces,
        'note': 'a piece is one strip row of a band; art[label][phase][column] names its images, a phase list of one '
                'when the camera-keyed tiles never show in it',
    }
    return width, height, images[0]
