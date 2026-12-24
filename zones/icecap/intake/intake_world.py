# zones/icecap/intake/intake_world.py
# reconstruct icecap's scrolling tile banks and palette writes from the lock-on level events

import re
import struct
from functools import cache

import s3k_assets as lib

LEVEL = lib.read_original('zones/icecap/intake/intake_world.py', 'LEVEL', str)
EVENTS = lib.read_original('zones/icecap/intake/intake_world.py', 'EVENTS', str)
SCENES = lib.read_original('zones/icecap/intake/intake_world.py', 'SCENES', dict)
# first palette entry, ticks per frame, and indoor-only write for AnPal_ICZ
CYCLES = lib.read_original('zones/icecap/intake/intake_world.py', 'CYCLES', list)
# first tile & dma bytes of act 1's vertically scrolling banks
SCROLL_TILES = lib.read_original('zones/icecap/intake/intake_world.py', 'SCROLL_TILES', tuple)
SCROLL_SIZES = lib.read_original('zones/icecap/intake/intake_world.py', 'SCROLL_SIZES', tuple)


@cache
def _scene_words(scene):
    label, _ = SCENES[scene]
    text = lib.source(EVENTS).decode('latin-1').split(label + ':', 1)[1].split('rts', 1)[0]
    words = []
    for size, literal in re.findall(r'move\.([lw])\s+#\$([\dA-F]+),\(a1\)', text, re.I):
        value = int(literal, 16)
        if size == 'l':
            words.append(value >> 16)
        words.append(value & 0xffff)
    if len(words) not in (10, 11, 15):
        raise ValueError(f'incomplete IceCap palette load at {label}')
    return tuple(words)


@cache
def _cycle(index):
    label = f'AnPal_PalICZ_{index + 1}'
    text = lib.source('sonic3k.asm').decode('latin-1').split(label + ':', 1)[1]
    pairs = []
    for line in text.strip().splitlines():
        match = re.fullmatch(r'\s*dc\.w\s+\$([\dA-F]+),\s*\$([\dA-F]+)\s*', line, re.I)
        if not match:
            break
        pairs.append(tuple(int(word, 16) for word in match.groups()))
    if len(pairs) != (16, 18, 6, 16)[index]:
        raise ValueError(f'incomplete IceCap colour cycle at {label}')
    return tuple(pairs)


def scene_palette(scene, phases):
    """Apply the actual palette writes, with the counters in their displayed frame order."""
    _, act = SCENES[scene]
    raw = lib.source(lib.SONIC_PALETTE)[:32] + lib.source(f'{LEVEL}/Palettes/{act}.bin')
    words = list(struct.unpack('>64H', raw))
    writes = _scene_words(scene)
    words[49:49 + len(writes)] = writes
    indoor = scene in ('cavern', 'underground')
    for index, ((start, _, inside_only), phase) in enumerate(zip(CYCLES, phases, strict=True)):
        if phase is not None and (indoor or not inside_only):
            cycle = _cycle(index)
            words[start:start + 2] = cycle[phase % len(cycle)]
    return lib.genesis_rgb(struct.pack('>64H', *words))


def scrolling_tiles(act, horizontal_offset, background_y, scroll_y):
    """Read the exact contiguous DMA pieces for the camera-dependent background tiles."""
    phase = horizontal_offset & 31
    bank = f'{LEVEL}/Animated Tiles'
    page = (phase & 7) * 512
    cut = (phase >> 3) * 128
    parts = [(page + cut, page + 512)]
    if cut:
        parts.append((page, page + cut))
    loads = [(f'{bank}/1.unc', 0x10e, parts)]
    if act == 1:
        # AnimateTiles_ICZ shifts twice between the second vertical phase's subtractions
        phases = [scroll_y - background_y, (scroll_y >> 1) + (scroll_y >> 2) - background_y,
                  (scroll_y >> 1) - background_y, (scroll_y >> 2) - background_y]
        for index, (value, address, size) in enumerate(zip(phases, SCROLL_TILES, SCROLL_SIZES, strict=True), 2):
            start = 4 * (value & (size // 4 - 1))
            loads.append((f'{bank}/{index}.unc', address, [(start, start + size)]))
    return loads


def _act_data(act, name):
    import json

    path = lib.PROJECT / 'reference/icecap/decoded' / f'act{act}' / name
    return json.loads(path.read_bytes())


def _chunk_frames(act):
    art = _act_data(act, 'level.json')['art']
    frames = []
    for frame in range(8):
        replacements = [lib.animated(f'{LEVEL}/Animated Tiles/0.unc', 0x11e, 4, frame)]
        tiles = lib.terrain_tiles(*art['tiles']['sources'], replacements)
        frames.append(lib.render_chunks(tiles, art['blocks']['sources'], art['chunks']['sources']))
    return frames


def _mask(accept):
    return bytes(value if accept(value) else 0 for value in range(256))


class TerrainCells:
    """Keep distinct cropped cells by their visible colours, sharing art across scene palettes."""

    def __init__(self, act):
        self.act = act
        self.names = {}
        self.palettes = {scene: scene_palette(scene, [None] * 4)
                         for scene in SCENES if SCENES[scene][1] == act}
        if act == 2:
            self.palettes['wet'] = lib.genesis_rgb(lib.source(f'{LEVEL}/Palettes/Act 2 Water.bin'))

    def costume(self, pixels, box, palette, wet):
        cut = lib.crop(pixels, 32, box)
        key = (cut, box, wet, tuple(palette[3 * i:3 * i + 3] for i in sorted(set(cut)) if i))
        if key not in self.names:
            left, top, right, bottom = box
            name = f'icz{self.act}-cell-{len(self.names)}'
            lib.emit('terrain', name, right-left, bottom-top, cut, palette,
                     {'x': 16-left, 'y': 16-top}, role='cell', wet=wet, act=self.act,
                     crop={'left': left, 'top': top})
            self.names[key] = name
        return self.names[key]

    def part(self, frames, palettes, duration, name, wet):
        union = bytes(map(max, zip(*frames))) if len(frames) > 1 else frames[0]
        box = lib.crop_box(union, 32, 32)
        if box is None:
            return None
        names = [self.costume(frame, box, palette, wet) for frame, palette in zip(frames, palettes, strict=True)]
        if len(set(names)) == 1:
            return names[0]
        return {'bank': name, 'animation': {'frames': names, 'durationsTicks': [duration] * len(names),
                                             'periodTicks': duration * len(names)}}

    def entry(self, frames, scene, water_cut=None):
        palette = self.palettes[scene]
        wet = scene == 'wet'
        if water_cut is not None:
            dry_pixels = water_cut * 32
            remap = bytes(v + 64 if 0 < v < 64 else v for v in range(256))
            frames = [frame[:dry_pixels] + frame[dry_pixels:].translate(remap) for frame in frames]
            palette += self.palettes['wet']
        # animated level tiles never use the cycling colour pairs, so their masks are disjoint
        changing = bytes(255 if len(set(p)) > 1 else 0 for p in zip(*frames))
        fixed = bytes(b if not mask else 0 for b, mask in zip(frames[0], changing))
        banks = [] if wet else [(i, start, duration) for i, (start, duration, indoor) in enumerate(CYCLES)
                                if (not indoor or scene in ('underground', 'cavern'))
                                and (start in fixed or start + 1 in fixed)]
        cycling = {c for _, start, _ in banks for c in (start, start + 1)}
        base = self.part([fixed.translate(_mask(lambda v: v not in cycling))], [palette], 1, 'base', wet)
        patches = []
        if any(changing):
            moving = [bytes(b if mask else 0 for b, mask in zip(frame, changing)) for frame in frames]
            patches.append(self.part(moving, [palette] * 8, 4, 'ice shimmer', wet))
        for index, start, duration in banks:
            pixels = fixed.translate(_mask(lambda v: v in (start, start + 1)))
            palettes = [cycle_palette(scene, index, i) for i in range(len(_cycle(index)))]
            if water_cut is not None:
                palettes = [pal + self.palettes['wet'] for pal in palettes]
            part = self.part([pixels] * len(palettes), palettes, duration, f'ice colours {index + 1}', wet)
            if isinstance(part, str):
                raise ValueError('expected a visible palette cycle')
            patches.append(part)
        if not patches:
            return base
        if base is None and len(patches) == 1:
            return patches[0]
        return {'base': base, 'patches': patches}


@cache
def cycle_palette(scene, index, frame):
    phases = [None] * 4
    phases[index] = frame
    return scene_palette(scene, phases)


def prepare_foreground(act):
    layout = _act_data(act, 'layout.json')['foreground']
    renders = _chunk_frames(act)
    cells = TerrainCells(act)
    variants = list(cells.palettes)
    if act == 2:
        water_y = _act_data(act, 'level.json')['water']['startHeight']
        water_chunks = set(layout['rows'][water_y // 128])
        variants += [scene + '-surface' for scene in cells.palettes if scene != 'wet']
    table = lib.cell_table(act, variants=variants)
    for chunk in sorted({c for row in layout['rows'] for c in row}):
        for priority, label in enumerate(('low', 'high')):
            images = [frame[chunk][priority] for frame in renders]
            if not any(images[0]) and not any(any(image) for image in images[1:]):
                continue
            rows = table['chunks'].setdefault(str(chunk), {}).setdefault(label, {})
            cell_frames = [[lib.cell_of(image, n) for image in images] for n in range(16)]
            for scene in cells.palettes:
                base_row = [cells.entry(frames, scene) for frames in cell_frames]
                if any(base_row):
                    rows[scene] = base_row
                if act == 2 and chunk in water_chunks and scene != 'wet':
                    cut_row = [
                        cells.entry(frames, scene, water_cut=water_y % 32)
                        if n // 4 == water_y % 128 // 32 else None
                        for n, frames in enumerate(cell_frames)
                    ]
                    if any(cut_row):
                        rows[scene + '-surface'] = cut_row
    return renders[0]
