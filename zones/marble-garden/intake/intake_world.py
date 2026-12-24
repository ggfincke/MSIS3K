# zones/marble-garden/intake/intake_world.py
# marble garden's terrain & tile animation, background bands, act 2 event data passes over the shared sonic 3 intake library, loaded by intake.py
import json
import struct

import s3k_assets as lib

LEVEL = lib.read_original('zones/marble-garden/intake/intake_world.py', 'LEVEL', str)
DECODED = lib.PROJECT / 'reference/marble-garden/decoded'
QUAKE_CHUNKS = f'{LEVEL}/Misc/Act 2 Quake Chunks.bin'
FADE_PALETTE = f'{LEVEL}/Palettes/Fade to CNZ.bin'
# act 2's background placement, the collapse's cut, block & solids, and the rising floor's plane shift & left edge
BG_CAMERA_Y = lib.read_original('zones/marble-garden/intake/intake_world.py', 'BG_CAMERA_Y', str)
BG_LOW_X = lib.read_original('zones/marble-garden/intake/intake_world.py', 'BG_LOW_X', str)
COLLAPSE_CUT = lib.read_original('zones/marble-garden/intake/intake_world.py', 'COLLAPSE_CUT', tuple)
COLLAPSE_WIDTHS = lib.read_original('zones/marble-garden/intake/intake_world.py', 'COLLAPSE_WIDTHS', list)
COLLAPSE_BLOCK = lib.read_original('zones/marble-garden/intake/intake_world.py', 'COLLAPSE_BLOCK', dict)
COLLAPSE_SOLID = lib.read_original('zones/marble-garden/intake/intake_world.py', 'COLLAPSE_SOLID', dict)
COLLAPSE_NOTE = lib.read_original('zones/marble-garden/intake/intake_world.py', 'COLLAPSE_NOTE', str)
BG_FLOOR_SHIFT = lib.read_original('zones/marble-garden/intake/intake_world.py', 'BG_FLOOR_SHIFT', tuple)
BG_FLOOR_START = lib.read_original('zones/marble-garden/intake/intake_world.py', 'BG_FLOOR_START', int)
BG_FLOOR_DERIVATION = lib.read_original('zones/marble-garden/intake/intake_world.py', 'BG_FLOOR_DERIVATION', str)


def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_text())


def layout(act):
    return json.loads((DECODED / f'act{act}/layout.json').read_text())


# AniPLC_MGZ's two banks; AnimateTiles_DoAniPLC counts a frame's duration byte down past zero, so each frame shows for
# duration + 1 ticks
def aniplc(act):
    banks = []
    for bank in level(act)['animatedTiles']['declarations']:
        durations = [(bank['duration'] if bank['duration'] >= 0 else duration) + 1 for _, duration in bank['frameData']]
        banks.append({'source': bank['source'], 'vramTile': bank['vramTile'], 'tiles': bank['tiles'], 'offsets': [offset for offset, _ in bank['frameData']], 'durations': durations})
    return banks


# the tile-offset key for each frame of bank `index`, the other banks held at frame 0
def bank_keys(banks, index):
    return [tuple(offset if i == index else other['offsets'][0] for i, other in enumerate(banks)) for offset in banks[index]['offsets']]


# the act's chunks w/ each bank's tiles at the given offsets (a key, one offset per bank): the 8x8 tiles & the chunk passes
def render_key(data, banks, key):
    replacements = [(bank['source'], bank['vramTile'], [(offset * 32, (offset + bank['tiles']) * 32)]) for bank, offset in zip(banks, key)]
    tiles = lib.terrain_tiles(*data['art']['tiles']['sources'], replacements)
    return tiles, lib.render_chunks(tiles, data['art']['blocks']['sources'], data['art']['chunks']['sources'])


# the act's chunks rendered once per distinct AniPLC tile set (frame f of one bank w/ the others at frame 0), keyed by
# the banks' tile offsets; 'base' is every bank at frame 0, which the background & the event art read
def chunk_renders(act):
    data = level(act)
    banks = aniplc(act)
    base = tuple(bank['offsets'][0] for bank in banks)
    tiles, renders = {}, {}
    for key in sorted({base, *(key for index in range(len(banks)) for key in bank_keys(banks, index))}):
        tiles[key], renders[key] = render_key(data, banks, key)
    return {'banks': banks, 'baseKey': base, 'base': renders[base], 'tiles': tiles, 'renders': renders, 'blocks': data['art']['blocks']['sources'], 'chunks': data['art']['chunks']['sources'], 'level': data}


# each pass as 16 32 px cells (cell-NNNN in act 1, m2-cell-NNNN in act 2); an empty pass emits nothing. an animated cell
# runs on its AniPLC bank's own timeline (60 or 46 ticks), so none needs the 1,380-tick common period. bank i's frames
# are its distinct tile offsets
def prepare_terrain(act, pals, prepared):
    plane = layout(act)
    prefix = '' if act == 1 else 'm2-'
    banks, renders = prepared['banks'], prepared['renders']
    timelines = []
    for index, bank in enumerate(banks):
        offsets = list(dict.fromkeys(bank['offsets']))
        keys = [tuple(offset if i == index else other['offsets'][0] for i, other in enumerate(banks)) for offset in offsets]
        timelines.append({'keys': keys, 'order': [offsets.index(offset) for offset in bank['offsets']]})
    # the proof's oracle renders every bank at its own phase of the tick, each tile set once
    bank_ticks = [[offset for offset, duration in zip(bank['offsets'], bank['durations']) for _ in range(duration)] for bank in banks]
    combined = {}

    def oracle_render(t):
        key = tuple(ticks[t % len(ticks)] for ticks in bank_ticks)
        if key not in combined:
            combined[key] = renders[key] if key in renders else render_key(prepared['level'], banks, key)[1]
        return combined[key]

    animated = [[] for _ in banks]
    lib.cell_table(act, variants=['dry'])
    for chunk_id in sorted(set(n for row in plane['foreground']['rows'] for n in row)):
        for index, timeline in enumerate(timelines):
            if any(len({renders[key][chunk_id][p] for key in timeline['keys']}) > 1 for p in [0, 1]):
                animated[index].append(chunk_id)
        for priority, label in enumerate(['low', 'high']):
            pass_banks = [{'bank': str(index), 'frames': [renders[key][chunk_id][priority] for key in timeline['keys']], 'order': timeline['order'], 'durations': bank['durations']} for index, (bank, timeline) in enumerate(zip(banks, timelines))]
            lib.emit_cell_pass(prefix, prepared['base'][chunk_id][priority], pass_banks, [('dry', False, pals[0])], lambda t: oracle_render(t)[chunk_id][priority], chunk_id, label, act)
    # no background chunk uses either bank, so each plane is drawn once from the base render
    for chunks in renders.values():
        assert lib.background_pixels(chunks, plane['background']) == lib.background_pixels(prepared['base'], plane['background']), act
    (lib.CATALOG if act == 1 else lib.CATALOG['act2'])['animations']['terrain'] = {
        'source': 's3.asm:AniPLC_MGZ / AnimateTiles_DoAniPLC',
        'note': 'each chunk pass is 16 cells in cellTable; an animated cell names its bank and that bank\'s timeline (frames over durationsTicks, the bank\'s own periodTicks), tick 0 at phase 0 of the clock mod periodTicks',
        'haltedWhile': 'Boss_flag: AnimateTiles_MGZ returns without animating during the miniboss, the drilling Robotnik and the end boss',
        'palette': 'none: AnPal_None',
        'banks': [{'bank': str(index), 'kind': 'tiles', 'source': bank['source'], 'tileStart': bank['vramTile'], 'tileCount': bank['tiles'], 'tileOffsets': bank['offsets'], 'frames': timeline['order'], 'durationsTicks': bank['durations'], 'periodTicks': sum(bank['durations']), 'chunks': animated[index]} for index, (bank, timeline) in enumerate(zip(banks, timelines))],
    }
    prepare_background(act, pals, prepared['base'])
    if act == 2:
        prepare_quake(pals, prepared)
        prepare_collapse(pals, prepared['base'])
        prepare_bg_floor()


# band tops & heights from a deform array whose $7FFF entry is the rest of the plane
def band_rows(heights, plane_height):
    bands, top = [], 0
    for height in heights:
        height = plane_height - top if height == 0x7FFF else height
        bands.append((top, height))
        top += height
    assert top == plane_height
    return bands


# MGZ1_Deform: hill bands 5-13 at camera x * (k + 3)/64; cloud words j = 0-4 at (7 + 2j)/128 plus j + 1 times an
# accumulator growing $500 (16.16) a tick, words 3 & 4 then swapped; the constants are the in-loop $500 steps.
# background y is pinned at 0 (plus the screen shake)
def act1_bands():
    clouds = [(7 + 2 * j, j + 1, 0x500 * j * (j + 1) // 2) for j in range(5)]
    clouds[3], clouds[4] = clouds[4], clouds[3]
    bands = []
    for band, (top, height) in enumerate(band_rows(lib.asm_table('MGZ1_BGDeformArray'), 256)):
        numerator, denominator, multiplier, constant = (*clouds[band][:1], 128, *clouds[band][1:]) if band < 5 else (band + 3, 64, 0, 0)
        bands.append({'band': band, 'top': top, 'height': height, 'speedNumerator': numerator, 'speedDenominator': denominator, 'driftMultiplier': multiplier, 'driftPerTick': multiplier * 0x500 / 65536, 'driftConstant': constant / 65536, 'offset': 0})
    return bands


# MGZ2_BGDeform (normal mode): hill bands 15-22 at camera x * 1/16 .. 8/16; MGZ2_BGDeformIndex's cloud entry j lands
# on band index/2 at camera x * (2 + j)/128 plus j + 1 times an accumulator ($800 a tick until Events_bg+$0E stops
# it), then MGZ2_BGDeformOffset's px offset on bands 0-22; band 23 (MGZ2_BGDrawArray, below $200) is undeformed
def act2_bands():
    heights, index, offsets = lib.asm_table('MGZ2_BGDeformArray'), lib.asm_table('MGZ2_BGDeformIndex'), lib.asm_table('MGZ2_BGDeformOffset')
    assert len(index) == 15 and len(offsets) == 23 == len(heights) - 1
    speeds = {15 + k: (k + 1, 16, 0) for k in range(8)} | {offset // 2: (2 + j, 128, j + 1) for j, offset in enumerate(index)}
    assert sorted(speeds) == list(range(23))
    bands = []
    for band, (top, height) in enumerate(band_rows(heights, 896)):
        numerator, denominator, multiplier = speeds.get(band, (0, 1, 0))
        bands.append({'band': band, 'top': top, 'height': height, 'speedNumerator': numerator, 'speedDenominator': denominator, 'driftMultiplier': multiplier, 'driftPerTick': multiplier * 0x800 / 65536, 'driftConstant': 0, 'offset': offsets[band] if band < 23 else 0})
    assert bands[23]['top'] == 0x200
    return bands


# each plane's full image stays as a never-imported reference (runtimeImport false), then 512 px wide deformed sub-strips
# (<= 32 px, within a band; act 1 is 512 wide & MGZ2_BGDrawArray's top draws x 0-511); act 2's rows from $200 down cut
# into 512x32 tiles across its 3,072 px plane for mode 8, and its strips & static column 0 tile again per fade step
def prepare_background(act, pals, chunks):
    plane = layout(act)['background']
    prefix = '' if act == 1 else 'm2-'
    width, height, buf = lib.background_pixels(chunks, plane)
    lib.emit('background', prefix + 'background-dry', width, height, buf, pals[0], {'x': 0, 'y': 0}, wet=False, frame=0, strip=None, layer='full', runtimeImport=False, transparent=False, act=act)
    bands = act1_bands() if act == 1 else act2_bands()
    deformed = bands if act == 1 else bands[:23]
    strip = 0
    # act 2's fade pieces: each deformed strip, then each static row's column 0 tile (what modes other than 8 draw)
    fade_pieces = []
    for band in deformed:
        for y in range(band['top'], band['top'] + band['height'], 32):
            rows = min(32, band['top'] + band['height'] - y)
            pixels = b''.join(buf[(y + row) * width:(y + row) * width + 512] for row in range(rows))
            lib.emit('background', f'{prefix}bg-strip-{strip:02d}-dry', 512, rows, pixels, pals[0], {'x': 0, 'y': 0}, wet=False, frame=0, strip=strip, layer='deformed', band=band['band'], top=y, speedNumerator=band['speedNumerator'], speedDenominator=band['speedDenominator'], wrapWidth=512, transparent=False, act=act)
            fade_pieces.append((f'strip-{strip:02d}', y, rows, pixels))
            strip += 1
    record = {'planeWidth': width, 'planeHeight': height, 'wrapWidth': 512, 'deformedHeight': sum(band['height'] for band in deformed), 'strips': strip, 'bands': bands}
    if act == 1:
        lib.CATALOG['backgroundBands'] = {'source': 's3.asm:MGZ1_Deform / MGZ1_BGDeformArray', 'cameraYNumerator': 0, 'cameraYDenominator': 1, 'cameraY': 'pinned at 0 plus the screen shake offset; the 256 px plane covers the original 224-line screen, not our 360', 'driftAccumulatorPerTick': 0x500 / 65536, 'bandX': 'floor(camera x * speedNumerator / speedDenominator + driftMultiplier * accumulator + driftConstant) + offset; accumulator is the $500/tick sum before this tick\'s increment', **record}
        return
    tiles = []
    for top in range(0x200, height, 32):
        for left in range(0, width, 512):
            pixels = b''.join(buf[(top + row) * width + left:(top + row) * width + left + 512] for row in range(32))
            name = f'm2-bg-low-{(top - 0x200) // 32:02d}-{left // 512}-dry'
            lib.emit('background', name, 512, 32, pixels, pals[0], {'x': 0, 'y': 0}, wet=False, frame=0, strip=None, layer='static', top=top, left=left, transparent=False, act=2)
            tiles.append(name)
            if left == 0:
                fade_pieces.append((f'low-{(top - 0x200) // 32:02d}', top, 32, pixels))
    # Pal_MGZFadeCNZ (loc_4AE36): the act 2 clear copies entry k of Fade to CNZ.bin over palette line 4 at step k; each
    # fade piece is emitted once per entry w/ that line, so the background keeps its detail in the dusk colours
    fade = lib.source(FADE_PALETTE)
    steps = len(fade) // 32
    for step in range(steps):
        palette = pals[0][:48 * 3] + lib.genesis_rgb(fade[step * 32:(step + 1) * 32]) + pals[0][64 * 3:]
        for piece, (label, top, rows, pixels) in enumerate(fade_pieces):
            lib.emit('background', f'm2-bg-fade-{step:02d}-{label}', 512, rows, pixels, palette, {'x': 0, 'y': 0}, wet=False, frame=0, strip=None, layer='fade', fadeStep=step, piece=piece, top=top, transparent=False, act=2)
    lib.CATALOG['act2']['backgroundBands'] = {
        'source': 's3.asm:MGZ2_BGDeform / MGZ2_BGDeformArray / MGZ2_BGDeformIndex / MGZ2_BGDeformOffset / MGZ2_BGDrawArray', 'cameraYNumerator': 3, 'cameraYDenominator': 16,
        'cameraY': BG_CAMERA_Y,
        'driftAccumulatorPerTick': 0x800 / 65536, 'driftStop': 'Events_bg+$0E set freezes the accumulator (mode $C and after the rising floor)',
        'bandX': 'floor(camera x * speedNumerator / speedDenominator + driftMultiplier * accumulator) + offset for bands 0-22; accumulator includes this tick\'s increment; while Events_routine_fg is 8 (the end boss) the camera x source is Events_bg+$0C', **record,
        'static': {'top': 0x200, 'height': height - 0x200, 'tileWidth': 512, 'tileHeight': 32, 'columns': width // 512, 'rows': (height - 0x200) // 32, 'tiles': tiles, 'backgroundX': BG_LOW_X, 'note': 'band 23: MGZ2_BGDrawArray draws plane rows from $200 down at the background x without deformation; tile m2-bg-low-RR-C is plane rows $200 + 32R, columns 512C'},
        'fade': {'source': 's3.asm:loc_4AE36 / word_4AE7C; ' + FADE_PALETTE, 'steps': steps, 'pieces': len(fade_pieces), 'note': 'layer fade: m2-bg-fade-SS-strip-NN and m2-bg-fade-SS-low-RR are deformed strip NN and static row RR column 0 drawn w/ entry SS of the fade over palette line 4 (piece = strips, then static rows)'},
    }


# MGZ2_ChunkEvent: every 7 ticks MGZ2_ModifyChunk copies one 128-byte image of Act 2 Quake Chunks.bin over chunk 177
# & the next over 234 (MGZ2_ChunkReplaceArray offsets / $80), 23 steps, entry $5C restoring; images render as static
# cells at synthetic chunk ids after the act's own, so the draw side can redirect a chunk to them
def prepare_quake(pals, prepared):
    data = lib.source(QUAKE_CHUNKS)
    assert len(data) == 33 * 128
    count = len(prepared['base'])
    images = {key: lib.render_chunks(tiles, prepared['blocks'], [QUAKE_CHUNKS]) for key, tiles in prepared['tiles'].items()}
    assert all(rendered == images[prepared['baseKey']] for rendered in images.values()), 'a quake image reads AniPLC tiles'
    originals = b''.join(lib.decompress(relative) for relative in prepared['chunks'])
    replace = lib.asm_table('MGZ2_ChunkReplaceArray')
    assert all(offset % 0x80 == 0 for offset in replace)
    pairs = [[replace[i] // 0x80, replace[i + 1] // 0x80] for i in range(0, len(replace), 2)]
    steps, reset = pairs[:-1], pairs[-1]
    # * the reset entry draws as the original chunks, but its solidity bits differ from the loaded level's (blocks flagged
    # $F, top & side solid on both paths, where the level has $A or none), so a reload restores the level's own words
    assert len(steps) == 23 and [images[prepared['baseKey']][k] for k in reset] == [prepared['base'][c] for c in [177, 234]]
    solidity = [sum((a ^ b) >> 12 != 0 for a, b in zip(struct.unpack('>64H', data[k * 128:(k + 1) * 128]), struct.unpack('>64H', originals[c * 128:(c + 1) * 128]))) for k, c in zip(reset, [177, 234])]
    entries = []
    for k, image in enumerate(images[prepared['baseKey']]):
        for priority, pixels in enumerate(image):
            lib.emit_cell_pass('m2-', pixels, [], [('dry', False, pals[0])], lambda t: pixels, count + k, 'high' if priority else 'low', 2)
        entries.append({'image': k, 'chunkId': count + k, 'tiles': list(struct.unpack('>64H', data[k * 128:(k + 1) * 128]))})
    sites = lib.asm_table('MGZ2_ChunkEventArray')
    lib.CATALOG['act2']['quake'] = {
        'source': 's3.asm:MGZ2_ChunkEvent / MGZ2_ModifyChunk / MGZ2_ChunkReplaceArray / MGZ2_ChunkEventArray; ' + QUAKE_CHUNKS,
        'chunks': [177, 234], 'stepTicks': 7, 'syntheticChunkBase': count,
        'note': 'step k writes images[steps[k][0]].tiles over chunk 177 and images[steps[k][1]].tiles over chunk 234 (64 block words each, as hydro2_chunk_tiles holds them); image k draws as synthetic chunk id syntheticChunkBase + k, its cells in act2.cellTable under that id; the edits are global',
        'images': entries, 'steps': steps, 'reset': reset, 'resetSolidityDiffers': solidity,
        'resetNote': 'the reset images match chunks 177 & 234 block for block, but resetSolidityDiffers counts the words whose solidity nibble differs from the level\'s; a stage reload or respawn should restore the level\'s own words, the $5C reset entry these',
        'resetWhen': 'after site 1 completes, once the player x >= $2A00 (MGZ2_ChunkEventReset); the site check then re-arms',
        'sites': [{'site': n + 1, 'playerX': sites[n * 6:n * 6 + 2], 'playerY': sites[n * 6 + 2:n * 6 + 4], 'redrawOrigin': sites[n * 6 + 4:n * 6 + 6], 'requires': ['continuous screen shake', None, None][n], 'onComplete': ['stop the shake, min X = 0, then wait for the reset', 'max X = $6000', 'max X = $6000'][n]} for n in range(3)],
    }


# MGZ2_LevelCollapse clears a 3x3 block of chunks & scrolls ten screen columns down (MGZ2_FGVScrollArray);
# frame i is column i (high over low), 10 + i its high pass, and cells the cut's non-empty cells the play clears
# detail: zones/marble-garden/docs/NOTES.md#prepare_collapse
def prepare_collapse(pals, chunks):
    rows = layout(2)['foreground']['rows']
    left, top, width, height = COLLAPSE_CUT
    delays, widths = lib.asm_table('MGZ2_CollapseScrollDelay'), lib.asm_table('MGZ2_FGVScrollArray')
    assert widths == COLLAPSE_WIDTHS and len(delays) == 10
    assert left % 128 == 0 and width % 128 == 0 and top % 128 == 0 and height % 128 == 0
    edges = [left, *[sum(widths[:k + 1]) for k in range(9)], left + width]
    passes = [bytes(chunks[rows[y // 128][x // 128]][priority][(y % 128) * 128 + x % 128] for y in range(top, top + height) for x in range(left, left + width)) for priority in [0, 1]]
    merged = bytes(h or l for l, h in zip(*passes))
    cells = [[r, column] for r in range(top // 128, (top + height) // 128) for column in range(left // 128, (left + width) // 128) if rows[r][column]]
    columns = []
    for i in range(10):
        a, b = edges[i] - left, edges[i + 1] - left
        names = []
        for frame, pixels, layer in [(i, merged, 'merged'), (10 + i, passes[1], 'high')]:
            cut = b''.join(pixels[y * width + a:y * width + b] for y in range(height))
            names.append(lib.emit('objects', f'h2-collapse-column-{frame}', b - a, height, cut, pals[0], {'x': 0, 'y': 0}, kind='collapse-column', frame=frame, wet=False, layer=layer, column=i, act=2)['name'])
        columns.append({'column': i, 'left': edges[i], 'right': edges[i + 1], 'top': top, 'height': height, 'delay': delays[i], 'merged': names[0], 'high': names[1]})
    lib.CATALOG['act2']['collapse'] = {
        'source': 's3.asm:MGZ2SE_Collapse / MGZ2_LevelCollapse / Obj_MGZ2LevelCollapseSolid / MGZ2_CollapseScrollDelay / MGZ2_FGVScrollArray',
        'chunkColumn': COLLAPSE_BLOCK['chunkColumn'], 'columnsCleared': COLLAPSE_BLOCK['columnsCleared'], 'lowerRows': COLLAPSE_BLOCK['lowerRows'], 'upperRows': COLLAPSE_BLOCK['upperRows'], 'blockLeft': COLLAPSE_BLOCK['blockLeft'], 'blockRight': COLLAPSE_BLOCK['blockRight'],
        'cutLeft': left, 'cutRight': left + width, 'cells': cells,
        'scroll': {'delays': delays, 'accelerationPerTick': 0x500 / 65536, 'max': 0x2E0, 'counter': 'Events_bg+$06 counts ticks from the collapse start; column i gains the acceleration once the counter >= delays[i]; offset += velocity, clamped at max'},
        'columns': columns,
        'solids': [{'column': i, 'x': COLLAPSE_SOLID['x'] + 0x20 * i, 'baseY': base, 'part': part, 'd1': COLLAPSE_SOLID['d1'], 'd2': COLLAPSE_SOLID['d2'], 'd3': COLLAPSE_SOLID['d3'], 'halfWidth': COLLAPSE_SOLID['halfWidth']} for i in range(10) for base, part in COLLAPSE_SOLID['bases']],
        'note': COLLAPSE_NOTE,
    }


# Background_collision_flag makes act 2's bg plane solid during the rising floor (mode 8, moved by BG_FLOOR_SHIFT); one
# top-solid box per plateau over the event's x range: pixel column runs whose first solid height stays within an 8 px
# window (the floor steps 32 px between plateaus & bumps 5 px within one)
def prepare_bg_floor():
    plane = layout(2)['background']
    chunk_words = b''.join(lib.decompress(relative) for relative in level(2)['art']['chunks']['sources'])
    indices = struct.unpack('>1536H', lib.source(f'{LEVEL}/Collision/2.bin'))
    heights = [value - 256 if value > 127 else value for value in lib.source('Levels/Misc/Height Maps S3.bin')]
    shift_x, shift_y = BG_FLOOR_SHIFT
    first, last, bottom = BG_FLOOR_START - shift_x, plane['widthChunks'] * 128, plane['heightChunks'] * 128

    def surface(px):
        for py in range(0, bottom, 16):
            chunk_id = plane['rows'][py // 128][px // 128]
            word = struct.unpack_from('>H', chunk_words, chunk_id * 128 + ((py % 128) // 16 * 8 + (px % 128) // 16) * 2)[0]
            shape = indices[word & 0x3FF]
            height = heights[shape * 16 + (15 - px % 16 if word & 0x400 else px % 16)] if (word >> 12) & 1 and shape else 0
            if height:
                return py if word & 0x800 or height < 0 else py + 16 - height
        raise AssertionError(f'no background floor at plane x {px}')

    runs = []
    for px in range(first, last):
        top = surface(px)
        if runs and max(runs[-1][3], top) - min(runs[-1][2], top) < 8:
            runs[-1][1:] = [px + 1, min(runs[-1][2], top), max(runs[-1][3], top)]
        else:
            runs.append([px, px + 1, top, top])
    lib.CATALOG['act2']['bgFloor'] = {
        'source': 's3.asm:MGZ2_BGEventTrigger / MGZ2_BGDeform mode 8 / Obj_MGZ2BGMoveSonic; the act 2 background layout w/ Collision/2.bin path A and Height Maps S3.bin',
        'planeShift': {'x': shift_x, 'y': shift_y}, 'xRange': [first + shift_x, last + shift_x],
        'derivation': BG_FLOOR_DERIVATION,
        'worldY': 'a box\'s world top is top - mgz2_bg_offset (Events_bg+$02, 0 rising to $1D0); bottom is the plane bottom, so a box also stands for the 32 px step into the next plateau',
        'solidity': 'the plane\'s floor blocks are top and side solid (solidity 3)',
        'boxes': [{'left': a + shift_x, 'right': b + shift_x, 'top': low + shift_y, 'bottom': bottom + shift_y, 'dip': high - low, 'planeLeft': a, 'planeRight': b, 'planeTop': low} for a, b, low, high in runs],
    }
