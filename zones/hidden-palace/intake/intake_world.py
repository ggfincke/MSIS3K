# zones/hidden-palace/intake/intake_world.py
# expand the four tile clocks over their joint period and preserve both hpz palette states

import json
import math

import s3k_assets as lib

MODULE = 'zones/hidden-palace/intake/intake_world.py'
DECODED = lib.PROJECT / 'reference/hidden-palace/decoded/act1'


def _tiles(level):
    banks = level['animatedTiles']['declarations']
    schedules = [[index for index, hold in bank['frameData'] for _ in range(hold + 1)] for bank in banks]
    span = math.lcm(*map(len, schedules))
    art = level['art']
    frames, order, durations = {}, [], []
    for tick in range(span):
        offsets = tuple(schedule[tick % len(schedule)] for schedule in schedules)
        if offsets not in frames:
            loads = [(bank['source'], bank['vramTile'], [(start * 32, (start + bank['tiles']) * 32)])
                     for bank, start in zip(banks, offsets, strict=True)]
            tiles = lib.terrain_tiles(*art['tiles']['sources'], loads)
            frames[offsets] = lib.render_chunks(tiles, art['blocks']['sources'], art['chunks']['sources'])
        index = list(frames).index(offsets)
        if order and order[-1] == index:
            durations[-1] += 1
        else:
            order.append(index)
            durations.append(1)
    lib.CATALOG['animations']['terrain'] = {'source': 'AniPLC_HPZ', 'banks': banks, 'periodTicks': span}
    return list(frames.values()), order, durations


def _cells(grids, timeline, palettes):
    chunks = {chunk for row in grids['foreground']['rows'] for chunk in row} | {0x61}
    frames, order, durations = timeline
    lib.cell_table(1, variants=list(palettes))
    ticks = [i for i, duration in zip(order, durations, strict=True) for _ in range(duration)]
    for label, colours in palettes.items():
        # emit_cell keys indexed pixels by wet/dry. hpz changes the dry palette itself at camera x $460
        lib.CELL_RECORDS.clear()
        for chunk in sorted(chunks):
            for index, priority in enumerate(('low', 'high')):
                passes = [frame[chunk][index] for frame in frames]
                banks = []
                if len(set(passes)) > 1:
                    banks.append({'bank': 'hpz', 'order': order, 'durations': durations, 'frames': passes})
                lib.emit_cell_pass('hpz-', passes[0], banks, [(label, False, colours)],
                                   lambda tick, images=passes: images[ticks[tick]], chunk, priority)


def _flatten(passes):
    return bytes(h or l for l, h in zip(*passes, strict=True))


def _backdrop(grid, frame, palettes):
    # HPZ_BGDeformArray changes horizontal speed eight times inside the fourth row
    cuts = lib.read_original(MODULE, 'BG_CUTS', tuple)
    bands = []
    emitted = set()
    for index, (top, bottom) in enumerate(zip(cuts, cuts[1:])):
        speed = min(12, max(3, index))
        row = top // 128
        bands.append({'top': top, 'height': bottom - top, 'speed': speed})
        chunks = set(grid[row]) | ({0x8E, 0x8F} if row == 1 else set())
        for chunk in sorted(chunks):
            strip = f'{chunk}-{top % 128}-{bottom - top}'
            if strip in emitted:
                continue
            emitted.add(strip)
            start = top % 128 * 128
            pixels = _flatten(frame[chunk])[start:start + 128 * (bottom - top)]
            for label, colours in palettes.items():
                lib.emit('background', f'hpz-{label}-{strip}', 128, bottom - top, pixels, colours,
                         {'x': 0, 'y': 0}, transparent=False, chunk=chunk, wet=False)
    lib.CATALOG['hpzBands'] = bands


def _preview(grids, frame, palette):
    width, height = 640, 360
    rows = grids['foreground']['rows']
    bg = grids['background']['rows']
    chunks = [_flatten(passes) for passes in frame]
    pixels = bytearray(width * height)
    # frame the mural and the approach to the duel
    for y in range(height):
        wy, by = 0x380 + y, 0xA8 + y
        for x in range(width):
            wx, bx = 0x1040 + x, x + 0x72
            front = chunks[rows[wy // 128][wx // 128]][wy % 128 * 128 + wx % 128]
            pixels[y * width + x] = front or chunks[bg[by // 128][bx // 128]][by % 128 * 128 + bx % 128]
    path = lib.ZONE / 'assets/menu/act1.png'
    data = lib.png_bytes(width, height, bytes(pixels), palette, False)
    lib.write_atomic(path, data)
    lib.CATALOG['menuShots'] = [{'path': lib.rel(path), 'sha256': lib.sha(data), 'act': 1}]


def prepare(pals):
    level = json.loads((DECODED / 'level.json').read_bytes())
    grids = json.loads((DECODED / 'layout.json').read_bytes())
    if level['row'] != 45 or level['enemyArt']['loads'][0]['vramTile'] != 0x52E:
        raise ValueError('Expected HPZ campaign map and shared teleporter load')
    palettes = {'dry': pals[0], 'intro': lib.palettes(level['palette']['source'])[0]}
    timeline = _tiles(level)
    _cells(grids, timeline, palettes)
    _backdrop(grids['background']['rows'], timeline[0][0], palettes)
    _preview(grids, timeline[0][0], pals[0])
