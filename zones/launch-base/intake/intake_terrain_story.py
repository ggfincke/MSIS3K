# zones/launch-base/intake/intake_terrain_story.py
# partition the tower foreground at its native scroll boundaries and prepare knuckles' background

from math import lcm

import s3k_assets as lib

FIRST_SLICES = lib.read_original('zones/launch-base/intake/intake_terrain_story.py', 'FIRST_SLICES', tuple)
KNUCKLES_CHUNKS = lib.read_original('zones/launch-base/intake/intake_terrain_story.py', 'KNUCKLES_CHUNKS', tuple)
# (chunk column, left, width): the first slice is fixed scenery, the remaining ten are the 16px scroll columns
SLICES = (*FIRST_SLICES, *((0x77, x, 16) for x in range(0, 128, 16)))


def knuckles_rows(rows):
    changed = [row.copy() for row in rows]
    changed[0][2:5] = KNUCKLES_CHUNKS[0]
    changed[1][2:5] = KNUCKLES_CHUNKS[1]
    return changed


def _period(cell):
    if not isinstance(cell, dict):
        return 1
    if 'patches' in cell:
        return lcm(*(_period(patch) for patch in cell['patches']))
    return cell['animation']['periodTicks']


class TowerArt:
    """Cut the already proven cell timelines at the boundaries of LBZ1_FGVScrollArray."""

    def __init__(self, palette):
        self.palette = palette
        self.names = {}

    def strip(self, pixels, left, width):
        crop = b''.join(pixels[y * 128 + left:y * 128 + left + width] for y in range(128))
        if not any(crop):
            return None
        key = width, crop
        if key not in self.names:
            name = f'tower-strip-{len(self.names):03d}'
            lib.emit('background', name, width, 128, crop, self.palette, {'x': 0, 'y': 0},
                     layer='tower-column', wet=False)
            self.names[key] = name
        return self.names[key]

    def timeline(self, cells, left, width):
        slots = [lib.entry_slots(cell) for cell in cells]
        covered = [cell for i, cell in enumerate(cells) if left // 32 <= i % 4 <= (left + width - 1) // 32]
        frames, seen = [], {}
        for tick in range(lcm(*map(_period, covered))):
            names = tuple(lib.entry_name_at(cell, slot, tick) for cell, slot in zip(cells, slots, strict=True))
            if names not in seen:
                seen[names] = self.strip(lib.compose_pass(names), left, width)
            frames.append(seen[names])
        return frames[:1] if len(set(frames)) == 1 else frames


def prepare_columns(world, palette):
    layout = world.layout(1)['foreground']['rows']
    table = lib.CATALOG['cellTable']['chunks']
    if table.get('0') or table.get(0):
        raise ValueError('the tower replaces the ordinary terrain runs with empty chunk zero')
    art = TowerArt(palette)
    catalog = {}
    for priority in ('low', 'high'):
        lanes = []
        for column, left, width in SLICES:
            chunks = {row[column] for row in layout}
            # both active tower templates, including the three rows reused as rubble
            for row in layout[:12]:
                chunks.update((row[0x94 + column - 0x74], row[0x98 + column - 0x74]))
            lane = {}
            for chunk in sorted(chunks | {0}):
                passes = table.get(str(chunk), {})
                cells = passes.get(priority, {}).get('dry')
                if cells:
                    frames = art.timeline(cells, left, width)
                    if any(frames):
                        lane[str(chunk)] = frames
            lanes.append(lane)
        catalog[priority] = lanes
    lib.CATALOG['towerColumns'] = catalog
