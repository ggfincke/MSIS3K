# zones/carnival-night/intake/intake_world.py
# carnival night's terrain cells w/ their palette & tile animation patches & the banded background, loaded by intake.py
import functools
import json
import math
import re
import struct
import time
from dataclasses import dataclass
from typing import TypedDict

import s3k_assets as lib

LEVEL = lib.read_original('zones/carnival-night/intake/intake_world.py', 'LEVEL', str)
DECODED = lib.PROJECT / 'reference/carnival-night/decoded'
CAMERA_ART = f'{LEVEL}/Animated Tiles/6.unc'
# AnimateTiles_CNZ's camera tiles: 32 tiles at vram $308, from ArtUnc_AniCNZ__6
CAMERA_TILE, CAMERA_TILES = 0x308, 32
CELL = 32
STATS = {}


def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_text())


def layout(act):
    return json.loads((DECODED / f'act{act}/layout.json').read_text())


# the dc.w values of the block under a sonic3k.asm label, to its blank line; 'label+$n' reads the unlabelled block that
# starts n bytes past the label (the blocks after it run to the next label)
@functools.cache
def asm_words(label):
    name, _, offset = label.partition('+')
    blocks, values = [], []
    for raw in lib.source('sonic3k.asm').decode('latin-1').split('\n' + name + ':', 1)[1].splitlines():
        line = raw.split(';', 1)[0].strip()
        match = re.match(r'dc\.w\s+(.*)', line)
        if match:
            values.extend(lib.asm_number(token) for token in match[1].split(','))
        elif values and (not line or not line.startswith('dc.')):
            blocks.append(values)
            values = []
            if line or not offset:
                break
    skip = lib.asm_number(offset) // 2 if offset else 0
    for block in blocks:
        if skip == 0:
            return block
        skip -= len(block)
    raise AssertionError(label)


class PaletteBank(TypedDict):
    # the bank's name
    bank: str
    # the AnPal table the dry & the wet palette cycle through
    dry: str
    wet: str
    # the palette entries it writes, 16 per line
    indices: list[int]
    phases: int
    # ticks per phase
    ticks: int


# AnPal_CNZ's three banks, each w/ its water twin, phase 0 from tick 0 (a bank updates on its first call); palC's water
# twin is the unlabelled table after AnPal_PalCNZ_4, where the rom loads AnPal_PalCNZ_5 for both (README Adaptations)
PALETTE_BANKS: list[PaletteBank] = lib.read_original('zones/carnival-night/intake/intake_world.py', 'PALETTE_BANKS', list)


# AniPLC_CNZ's seven declarations as tile banks: AnimateTiles_DoAniPLC counts a frame's duration byte past zero, so each
# frame shows for duration + 1 ticks
def tile_banks(act):
    banks = []
    for index, decl in enumerate(level(act)['animatedTiles']['declarations']):
        durations = [(decl['duration'] if decl['duration'] >= 0 else duration) + 1 for _, duration in decl['frameData']]
        banks.append({'bank': f'ani{index}', 'source': decl['source'], 'vramTile': decl['vramTile'], 'tiles': decl['tiles'],
                      'offsets': [offset for offset, _ in decl['frameData']], 'durations': durations,
                      'period': sum(durations)})
    return banks


def bank_period(bank):
    return bank['period'] if 'period' in bank else bank['phases'] * bank['ticks']


# a time bank's state at tick t: a tile bank's frame offset, a palette bank's phase
def bank_state(bank, t):
    if 'phases' in bank:
        return t % bank_period(bank) // bank['ticks']
    t %= bank['period']
    for offset, duration in zip(bank['offsets'], bank['durations']):
        if t < duration:
            return offset
        t -= duration
    raise AssertionError(bank)


# the palette states play loads into Normal_palette alone, so wet art never changes: the
# lights (loc_62480, Pal_CNZFlash+0 bright or +$40 dark over lines 3-4) & a line 2 (PalLoad_Line1 of Pal_CutsceneKnux,
# Pal_CNZEndBoss & its sub_6EC9E flash, act 1's Pal_CNZMiniboss & its CNZMiniboss_BossFlash); a state is (lights, line2)
LIGHTS = lib.read_original('zones/carnival-night/intake/intake_world.py', 'LIGHTS', list)
LINE2 = lib.read_original('zones/carnival-night/intake/intake_world.py', 'LINE2', list)
LINE2_SOURCES = {1: 'General/Sprites/Knuckles/Cutscene/Pal.bin', 2: f'{LEVEL}/Palettes/End Boss.bin',
                 3: f'{LEVEL}/Palettes/End Boss.bin', 4: f'{LEVEL}/Palettes/Miniboss.bin', 5: f'{LEVEL}/Palettes/Miniboss.bin'}
# the flashes' line 2 entries (word_6ED0A's & word_6E146's addresses) & their tables' second rows, the flash words
FLASHES = lib.read_original('zones/carnival-night/intake/intake_world.py', 'FLASHES', dict)
LIT = lib.read_original('zones/carnival-night/intake/intake_world.py', 'LIT', tuple)


def state_label(state):
    parts = [part for part in (LIGHTS[state[0]], LINE2[state[1]]) if part]
    return 'dry~' + '+'.join(parts) if parts else 'dry'


def file_words(relative):
    data = lib.source(relative)
    return list(struct.unpack(f'>{len(data) // 2}H', data))


# Pal_CNZ's lines 2-4 (48 words) in a palette state
@functools.cache
def state_words(state):
    lights, line2 = state
    words = file_words(f'{LEVEL}/Palettes/Main.bin')
    if line2:
        words[:16] = file_words(LINE2_SOURCES[line2])
    if line2 in FLASHES:
        entries, table, start = FLASHES[line2]
        for entry, word in zip(entries, asm_words(table)[start:]):
            words[entry] = word
    if lights:
        words[16:] = file_words(f'{LEVEL}/Palettes/Flash.bin')[(lights - 1) * 32:lights * 32]
    return tuple(words)


# the 64-entry palette (sonic's line 1, then Pal_CNZ in a state, or Pal_CNZ_Water's four lines) w/ each palette bank at
# its phase; AnPal_CNZ keeps writing its cycle colours over a state's
@functools.cache
def palette_at(wet, phases, state=LIT):
    assert not (wet and state != LIT), state
    base = bytearray(lib.palettes(f'{LEVEL}/Palettes/Main.bin', f'{LEVEL}/Palettes/Water.bin')[1 if wet else 0])
    if state != LIT:
        base[48:] = lib.genesis_rgb(struct.pack('>48H', *state_words(state)))
    for bank, phase in zip(PALETTE_BANKS, phases):
        words = asm_words(bank['wet' if wet else 'dry'])
        count = len(bank['indices'])
        assert len(words) == bank['phases'] * count, bank
        for index, word in zip(bank['indices'], words[phase * count:(phase + 1) * count]):
            base[index * 3:index * 3 + 3] = lib.genesis_rgb(struct.pack('>H', word))
    return bytes(base)


# the objects' dry palette (sonic's line & Pal_CNZ, lib.palettes) in a state: its words on every entry but the cycling
# ones, which AnPal_CNZ keeps writing & the objects' light overlays draw
@functools.cache
def object_palette(state):
    base = bytearray(lib.palettes(f'{LEVEL}/Palettes/Main.bin', f'{LEVEL}/Palettes/Water.bin')[0])
    cycling = {index for bank in PALETTE_BANKS for index in bank['indices']}
    rgb = lib.genesis_rgb(struct.pack('>48H', *state_words(state)))
    for index in set(range(16, 64)) - cycling:
        base[index * 3:index * 3 + 3] = rgb[(index - 16) * 3:(index - 15) * 3]
    return bytes(base)


# the objects' palette sets (engine/objects/draw.py paletteSets, selected by obj_palette_set = cnz_lights): a dry frame
# the flash's bright or dark lines 3-4 recolour gets a twin, a wet frame never does
def object_sets():
    return [(label, False, object_palette(state)) for label, state in (('bright', (1, 0)), ('dark', (2, 0)))]


def palette_tick(wet, t, state=LIT):
    return palette_at(wet, tuple(bank_state(bank, t) for bank in PALETTE_BANKS), state)


# AnimateTiles_CNZ: phase p = (Events_bg+$10 - Camera_X_pos_BG_copy) & $3F picks strip p & 7 of ArtUnc_AniCNZ__6 & starts
# its 32 tiles (p >> 3) * 4 tiles in (two DMAs, word_27C9C), so vram tile $308 + j holds strip tile (j + 4 (p >> 3)) mod 32
def camera_source_tile(p, j):
    return (p & 7) * CAMERA_TILES + (j + 4 * ((p >> 3) & 7)) % CAMERA_TILES


# the act's art: 8x8 tiles at load (each AniPLC bank's frame 0 & the camera tiles at phase 0 in vram), the tile banks'
# frames by (bank, offset), the camera strip tiles, and every chunk cell's pixel sources
class Art:
    def __init__(self, act):
        data = level(act)
        self.act, self.banks = act, tile_banks(act)
        art = bytearray(lib.decompress(data['art']['tiles']['sources'][0]))
        art.extend(bytes(max(0, 0x400 * 32 - len(art))))
        self.tiles = lib.tile_pixels(bytes(art))
        self.owner = {}
        for bank in self.banks:
            for t in range(bank['vramTile'], bank['vramTile'] + bank['tiles']):
                self.owner[t] = bank['bank']
        for t in range(CAMERA_TILE, CAMERA_TILE + CAMERA_TILES):
            self.owner[t] = 'cam'
        self.by_name = {bank['bank']: bank for bank in self.banks}
        self.sources = {bank['bank']: lib.tile_pixels(lib.source(bank['source'])) for bank in self.banks}
        self.camera = lib.tile_pixels(lib.source(CAMERA_ART))
        blocks = b''.join(lib.decompress(r) for r in data['art']['blocks']['sources'])
        chunks = b''.join(lib.decompress(r) for r in data['art']['chunks']['sources'])
        self.blocks = struct.unpack(f'>{len(blocks) // 2}H', blocks)
        self.chunks = struct.unpack(f'>{len(chunks) // 2}H', chunks)
        self.count = len(chunks) // 128

    # the 64 pixels of vram tile t w/ its bank at state (a tile bank's offset or the camera phase)
    def tile(self, t, state=None):
        owner = self.owner.get(t)
        if owner is None:
            return self.tiles[t]
        if owner == 'cam':
            return self.camera[camera_source_tile(state or 0, t - CAMERA_TILE)]
        bank = self.by_name[owner]
        return self.sources[owner][(bank['offsets'][0] if state is None else state) + t - bank['vramTile']]

    # a chunk pass's 1,024-pixel cell n as (vram tile, pixel offset in the tile after its flips, line) or None per pixel,
    # as render_chunks lays blocks & tiles
    @functools.cache
    def cell(self, chunk_id, priority, n):
        out = [None] * (CELL * CELL)
        cx, cy = n % 4 * CELL, n // 4 * CELL
        for by in range(2):
            for bx in range(2):
                word = self.chunks[chunk_id * 64 + (cy // 16 + by) * 8 + cx // 16 + bx]
                bflip_x, bflip_y = bool(word & 0x400), bool(word & 0x800)
                for q in range(4):
                    tile = self.blocks[(word & 0x3FF) * 4 + q]
                    if int(bool(tile & 0x8000)) != priority:
                        continue
                    tflip_x, tflip_y = bool(tile & 0x800), bool(tile & 0x1000)
                    for y in range(8):
                        for x in range(8):
                            # the tile's pixel (x, y) in block space, then the block's flip in the cell
                            px, py = (q % 2) * 8 + x, (q // 2) * 8 + y
                            if bflip_x:
                                px = 15 - px
                            if bflip_y:
                                py = 15 - py
                            sx, sy = (7 - x if tflip_x else x), (7 - y if tflip_y else y)
                            out[(by * 16 + py) * CELL + bx * 16 + px] = (tile & 0x7FF, sy * 8 + sx, (tile >> 13) & 3)
        return tuple(out)


# a cell's pixels as palette indices w/ each tile bank at the state states gives it (missing: frame 0)
def cell_indices(art, sources, states):
    buf = bytearray(CELL * CELL)
    for i, src in enumerate(sources):
        if src is None:
            continue
        t, off, line = src
        value = art.tile(t, states.get(art.owner.get(t)))[off]
        if value:
            buf[i] = value + line * 16
    return bytes(buf)


@functools.lru_cache(maxsize=1 << 16)
def cell_indices_cached(art, sources, states):
    return cell_indices(art, sources, dict(states))


# each pixel's banks: its tile's bank (a tile bank or the camera) & every palette bank whose colours it takes in any
# state of that bank; pixels w/o banks are the cell's static base
def pixel_banks(art, sources):
    result = []
    for src in sources:
        if src is None:
            result.append(None)
            continue
        t, off, line = src
        owner = art.owner.get(t)
        if owner is None:
            values = {art.tiles[t][off]}
        elif owner == 'cam':
            values = {art.tile(t, p)[off] for p in range(64)}
        else:
            values = {art.tile(t, offset)[off] for offset in set(art.by_name[owner]['offsets'])}
        banks = set() if owner is None else {owner}
        for bank in PALETTE_BANKS:
            if any(value and value + line * 16 in bank['indices'] for value in values):
                banks.add(bank['bank'])
        result.append(frozenset(banks))
    return result


BANK_ORDER = lib.read_original('zones/carnival-night/intake/intake_world.py', 'BANK_ORDER', list)


def group_name(group):
    return '+'.join(sorted(group, key=BANK_ORDER.index))


# rgba b over a: b's opaque pixels replace a's
def over(a, b):
    out = bytearray(a)
    for i in range(0, len(b), 4):
        if b[i + 3]:
            out[i:i + 4] = b[i:i + 4]
    return bytes(out)


def time_banks(art):
    return {**art.by_name, **{bank['bank']: bank for bank in PALETTE_BANKS}}


# * a bank's phases are index slots past the 64 colours (palA 64-111, palB 112-201, palC 202-233), so each phase is its
# own image in index space for s3k_assets emit_cell & its proof key; the extended palette holds every phase's colours
SLOTS = {}
_next = 64
for _bank in PALETTE_BANKS:
    SLOTS[_bank['bank']] = _next
    _next += _bank['phases'] * len(_bank['indices'])
assert _next <= 256


# the 256-entry palette: the 64 colours (dry in a state, or water), then each palette bank's phases in its slots
@functools.cache
def extended_palette(wet, state=LIT):
    base = bytearray(palette_at(wet, (0, 0, 0), state).ljust(256 * 3, b'\0'))
    for bank in PALETTE_BANKS:
        words, count = asm_words(bank['wet' if wet else 'dry']), len(bank['indices'])
        for k, word in enumerate(words):
            slot = SLOTS[bank['bank']] + k
            base[slot * 3:slot * 3 + 3] = lib.genesis_rgb(struct.pack('>H', word))
        assert len(words) == bank['phases'] * count
    return bytes(base)


# the phase whose slot a colour takes: the first phase that gives that colour the same dry & water words, so a phase
# repeating an earlier one's colour reads the earlier slot & its cell images merge (palC's 16 phases hold 9 colours)
@functools.cache
def canonical_phase(name, i, phase):
    bank = next(b for b in PALETTE_BANKS if b['bank'] == name)
    count = len(bank['indices'])
    words = [asm_words(bank['dry']), asm_words(bank['wet'])]
    return next(k for k in range(phase + 1) if all(w[k * count + i] == w[phase * count + i] for w in words))


# the translate table that puts each cycling colour in its bank's slot for the phases given (palA, palB, palC)
@functools.cache
def phase_table(phases):
    table = bytearray(range(256))
    for bank, phase in zip(PALETTE_BANKS, phases):
        for i, index in enumerate(bank['indices']):
            table[index] = SLOTS[bank['bank']] + canonical_phase(bank['bank'], i, phase) * len(bank['indices']) + i
    return bytes(table)


# a chunk pass as 128x128 indices w/ its tile banks at their states (missing: frame 0) & the palette banks at phases
def pass_pixels(art, chunk_id, priority, states, phases):
    cells = [cell_indices_cached(art, art.cell(chunk_id, priority, n), tuple(sorted(states.items()))) for n in range(16)]
    rows = [b''.join(cells[cy * 4 + cx][y * CELL:(y + 1) * CELL] for cx in range(4)) for cy in range(4) for y in range(CELL)]
    return b''.join(rows).translate(phase_table(phases))


# every bank that changes a pixel of the pass, in BANK_ORDER
@functools.cache
def pass_banks(art, chunk_id, priority):
    found = set()
    for n in range(16):
        for group in pixel_banks(art, art.cell(chunk_id, priority, n)):
            if group:
                found |= group
    assert 'cam' not in found, (chunk_id, priority, 'camera tiles in the foreground')
    return [b for b in BANK_ORDER if b in found]


# one chunk pass through s3k_assets emit_cell_pass: each bank that changes the pass, at its distinct frames / phases
# (the rest at frame 0 / phase 0); a cell one bank changes is an animated head, one two or more change is a static
# base under one patch per bank (engine/world/terrain.py's patched cells); twins adds act 2's state & cut rows after
def emit_pass(art, act, chunk_id, priority, variants, prefix, twins=None):  # noqa: PLR0913
    banks, held = time_banks(art), pass_banks(art, chunk_id, priority)
    zero = (0, 0, 0)
    frame0 = pass_pixels(art, chunk_id, priority, {}, zero)
    specs = []
    for name in held:
        bank = banks[name]
        if 'phases' in bank:
            index = [b['bank'] for b in PALETTE_BANKS].index(name)
            frames = [pass_pixels(art, chunk_id, priority, {}, tuple(k if i == index else 0 for i in range(3))) for k in range(bank['phases'])]
            specs.append({'bank': name, 'frames': frames, 'order': list(range(bank['phases'])), 'durations': [bank['ticks']] * bank['phases']})
        else:
            offsets = list(dict.fromkeys(bank['offsets']))
            frames = [pass_pixels(art, chunk_id, priority, {name: offset}, zero) for offset in offsets]
            specs.append({'bank': name, 'frames': frames, 'order': [offsets.index(o) for o in bank['offsets']], 'durations': bank['durations']})
    oracles = {}

    def oracle(t):
        key = tuple(bank_state(banks[name], t) for name in held)
        if key not in oracles:
            states = {name: state for name, state in zip(held, key) if not name.startswith('pal')}
            phases = tuple(bank_state(b, t) if b['bank'] in held else 0 for b in PALETTE_BANKS)
            oracles[key] = pass_pixels(art, chunk_id, priority, states, phases)
        return oracles[key]

    lib.emit_cell_pass(prefix, frame0, specs, [(label, wet, extended_palette(wet)) for label, wet in variants], oracle, chunk_id, ['low', 'high'][priority], act)
    if twins is not None:
        twins.pass_rows(chunk_id, priority, oracle, math.lcm(*(sum(spec['durations']) for spec in specs)))


# a cell entry w/ each record name renamed (a static name, an animated head's frames, a patched cell's base & patches);
# rename takes the name & the matching name of each other entry, which shares the entry's shape
def map_entry(rename, entry, *others):
    if entry is None:
        return None
    if isinstance(entry, str):
        return rename(entry, *others)
    if 'patches' in entry:
        base = entry['base'] and rename(entry['base'], *(other['base'] for other in others))
        return {'base': base, 'patches': [map_entry(rename, patch, *(other['patches'][i] for other in others)) for i, patch in enumerate(entry['patches'])]}
    frames = [rename(name, *(other['animation']['frames'][i] for other in others)) for i, name in enumerate(entry['animation']['frames'])]
    assert len(set(frames)) > 1, entry
    return {'bank': entry['bank'], 'animation': {**entry['animation'], 'frames': frames}}


# the widest view (840 x 360) around a native camera range (its left & top edges, the 320 x 224 screen): the drawn
# camera leads up to cameraLeadMax (112) across & cameraFallLeadMax (64) down past it, plus a 16 px margin
def view_rect(left0, left1, top0, top1):
    across, down = 420 - 160 + 112 + 16, 180 - 112 + 64 + 16
    return (left0 - across, left1 + 320 + across, top0 - down, top1 + 224 + down)


# where act 2's palette states can show, as native world rects (x0, x1, y0, y1; y down) around the camera ranges the
# source sets them in; a state's reach is its lights' rects met w/ its line 2's (none listed: anywhere)
# detail: zones/carnival-night/docs/NOTES.md#STATE_REACH
EVERYWHERE = (0, 1 << 20, 0, 1 << 20)
# the source's camera ranges by event, native (x0, x1, y0, y1), & sonic's spot on the drain button
CAMERA_RANGES = lib.read_original('zones/carnival-night/intake/intake_world.py', 'CAMERA_RANGES', dict)
DRAIN_BUTTON = lib.read_original('zones/carnival-night/intake/intake_world.py', 'DRAIN_BUTTON', tuple)
LIGHTS_REACH = {
    1: [view_rect(*CAMERA_RANGES['knuckles-a']),
        view_rect(DRAIN_BUTTON[0] - 0xA0 - 0x1B0, DRAIN_BUTTON[0] - 0xA0 + 0x1B0, DRAIN_BUTTON[1] - 0x70 - 0x1B0, DRAIN_BUTTON[1] - 0x70 + 0x1B0)],
    2: [EVERYWHERE],
}
LINE2_REACH = {
    1: [view_rect(*CAMERA_RANGES['knuckles-a']), view_rect(*CAMERA_RANGES['knuckles-b'])],
    2: [view_rect(*CAMERA_RANGES['boss-lock'])],
    3: [view_rect(*CAMERA_RANGES['boss-fight'])],
}
# * while the lights flash or are out the line sits at or above $380 (the flood's jump), so only cell rows 0-27 are dry
LIGHTS_BOTTOM = lib.read_original('zones/carnival-night/intake/intake_world.py', 'LIGHTS_BOTTOM', int)
ACT2_STATES = [(lights, line2) for lights in range(3) for line2 in range(4)]
# act 2's resting water lines: its start, the cork floor's, the flood's & the drain's
WATER_LINES = lib.read_original('zones/carnival-night/intake/intake_world.py', 'WATER_LINES', dict)
# each line rests inside a cell row, at the cut's offset: its state above & wet below. the lights are always out while the
# flood's line rests
CUTS = [
    {'variant': 'cut16', 'offset': 16, 'state': LIT, 'lines': [WATER_LINES['rest']]},
    {'variant': 'cut24', 'offset': 24, 'state': LIT, 'lines': [WATER_LINES['cork'], WATER_LINES['drain']]},
    {'variant': 'cut16~dark', 'offset': 16, 'state': (2, 0), 'lines': [WATER_LINES['flood']]},
]


def state_rects(state):
    lights, line2 = state
    rects = [(max(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), min(a[3], b[3]))
             for a in LIGHTS_REACH.get(lights, [EVERYWHERE]) for b in LINE2_REACH.get(line2, [EVERYWHERE])]
    bottom = LIGHTS_BOTTOM if lights else 1 << 20
    return [(x0, x1, y0, min(y1, bottom)) for x0, x1, y0, y1 in rects if x0 < x1 and y0 < min(y1, bottom)]


# each placed (chunk, cell) whose 32 px cell meets a rect
def cells_in(act, rects):
    found = set()
    for r, row in enumerate(layout(act)['foreground']['rows']):
        for c, chunk in enumerate(row):
            for n in range(16):
                x, y = c * 128 + n % 4 * CELL, r * 128 + n // 4 * CELL
                if any(x < x1 and x + CELL > x0 and y < y1 and y + CELL > y0 for x0, x1, y0, y1 in rects):
                    found.add((chunk, n))
    return found


# cell records re-coloured in rgba beside the dry ones (a palette state's twins, a water cut's halves): each its own
# record w/ its own palette, deduped by box & rgba, and rows of them proven against the pass rendered whole
class _CellTwins:
    def __init__(self, act, prefix):
        self.act, self.prefix, self.rgba = act, prefix, {}

    # a cell record's 32x32 rgba as it draws: a dry or wet record in its extended palette, an own record as emitted
    def cell_rgba(self, name):
        if name not in self.rgba:
            record = lib.CELL_NAMES[name]
            self.rgba[name] = lib.rgba_bytes(lib.cell_image(record), extended_palette(record['wet']))
        return self.rgba[name]

    # one record per distinct (box, rgba): its own palette of the colours it shows, dry by role (the cellTable contract)
    def emit(self, rgba, box, label):
        left, top, right, bottom = box
        cut = b''.join(rgba[(y * CELL + left) * 4:(y * CELL + right) * 4] for y in range(top, bottom))
        key = (self.act, 'rgba', box, cut)
        if key not in lib.CELL_RECORDS:
            colours, index, pixels = [b'\0\0\0'], {}, bytearray()
            for i in range(0, len(cut), 4):
                if not cut[i + 3]:
                    pixels.append(0)
                    continue
                colour = cut[i:i + 3]
                if colour not in index:
                    index[colour] = len(colours)
                    colours.append(colour)
                pixels.append(index[colour])
            name = f'{self.prefix}cell-{lib.CELL_COUNTS[self.act]:04d}'
            lib.CELL_COUNTS[self.act] += 1
            record = lib.emit('terrain', name, right - left, bottom - top, bytes(pixels), b''.join(colours), {'x': CELL // 2 - left, 'y': CELL // 2 - top}, crop={'left': left, 'top': top}, role='cell', wet=False, act=self.act, paletteState=label)
            lib.CELL_RECORDS[key] = lib.CELL_NAMES[name] = record
            lib.PASS_STATS['stateRecords'] += 1
            self.rgba[name] = rgba
        return lib.CELL_RECORDS[key]['name']

    # a dry record in a state: itself where the state changes none of its colours
    def twin(self, name, state):
        record = lib.CELL_NAMES[name]
        rgba = lib.rgba_bytes(lib.cell_image(record), extended_palette(False, state))
        return name if rgba == self.cell_rgba(name) else self.emit(rgba, lib.crop_bounds(record), state_label(state))

    # * the proof: at every tick of the pass's common period each listed cell's parts, stamped in order in their own
    # colours, are the pass rendered whole in the row's palette(s)
    def prove(self, row, span, oracle, expected):
        slots = [lib.entry_slots(entry) for entry in row]
        composed, wanted = {}, {}
        for t in range(span):
            frame = oracle(t)
            for n, entry in enumerate(row):
                if entry is None:
                    continue
                names = lib.entry_name_at(entry, slots[n], t)
                if names not in composed:
                    image = bytes(CELL * CELL * 4)
                    for part in names if isinstance(names, tuple) else (names,):
                        if part is not None:
                            image = over(image, self.cell_rgba(part))
                    composed[names] = image
                if (frame, n) not in wanted:
                    wanted[frame, n] = expected(lib.cell_of(frame, n))
                assert composed[names] == wanted[frame, n], (self.act, n, t)
        lib.PASS_STATS['stateProofTicks'] += span


# act 2's palette-state & water-cut rows beside each pass's dry & wet rows: a state row twins each
# dry record its state recolours, a cut row is a cell row w/ its state above the line's offset & wet below; a row lists
# only the cells its state's reach or cut's rows hold (the rest prune to dry) & is proven in rgba per tick
class _StateRows(_CellTwins):
    def __init__(self, act, prefix):
        super().__init__(act, prefix)
        self.states = [(state, cells_in(act, state_rects(state))) for state in ACT2_STATES[1:]]
        self.cuts = []
        for cut in CUTS:
            assert all(line % CELL == cut['offset'] for line in cut['lines']), cut
            rows = {line // CELL for line in cut['lines']}
            self.cuts.append({**cut, 'cells': cells_in(act, [(0, 1 << 20, row * CELL, row * CELL + CELL) for row in rows])})

    # the variants & their catalog description (engine-free: zones/carnival-night/world/world.py reads them)
    def describe(self):
        return {'states': [{'variant': state_label(state), 'lights': state[0], 'line2': state[1], 'reach': state_rects(state)} for state in ACT2_STATES],
                'cuts': [{'variant': cut['variant'], 'offset': cut['offset'], 'lights': cut['state'][0], 'line2': cut['state'][1], 'lines': cut['lines']} for cut in CUTS]}

    def variants(self):
        return ['dry', 'wet', *(cut['variant'] for cut in CUTS), *(state_label(state) for state in ACT2_STATES[1:])]

    # a dry & wet record pair cut at the offset: the state's colours above, the water's below
    def cut_name(self, dry, wet, cut):
        record = lib.CELL_NAMES[dry]
        box = lib.crop_bounds(record)
        if box[3] <= cut['offset']:
            return self.twin(dry, cut['state'])
        image = lib.cell_image(record)
        assert image == lib.cell_image(lib.CELL_NAMES[wet]), (dry, wet)
        split = cut['offset'] * CELL * 4
        rgba = lib.rgba_bytes(image, extended_palette(False, cut['state']))[:split] + self.cell_rgba(wet)[split:]
        return self.emit(rgba, box, cut['variant'])

    def pass_rows(self, chunk_id, priority, oracle, span):
        rows = lib.cell_table(self.act)['chunks'].get(str(chunk_id), {}).get(['low', 'high'][priority])
        if not rows:
            return
        dry = rows['dry']
        for state, cells in self.states:
            row = [map_entry(lambda name, state=state: self.twin(name, state), dry[n]) if (chunk_id, n) in cells else None for n in range(16)]
            row = [entry if entry != dry[n] else None for n, entry in enumerate(row)]
            if any(row):
                rows[state_label(state)] = row
                self.prove(row, span, oracle, lambda cell, state=state: lib.rgba_bytes(cell, extended_palette(False, state)))
        for cut in self.cuts:
            row = [map_entry(lambda d, w, cut=cut: self.cut_name(d, w, cut), dry[n], rows['wet'][n]) if (chunk_id, n) in cut['cells'] else None for n in range(16)]
            if any(row):
                rows[cut['variant']] = row
                split = cut['offset'] * CELL * 4
                self.prove(row, span, oracle, lambda cell, cut=cut, split=split: lib.rgba_bytes(cell, extended_palette(False, cut['state']))[:split] + lib.rgba_bytes(cell, extended_palette(True))[split:])
            lib.PASS_STATS['cutRows'] += bool(any(row))


# act 1's miniboss arena: the floor's chunks (low pass, 48 static cells) are the only terrain Pal_CNZMiniboss & its hit
# flash recolour in the arena's reach, so each state is a synthetic chunk past the decoded table: ARENA_FLOOR[i] at
# ARENA_TWINS[k] + i in ARENA_STATES[k]
ARENA_FLOOR = lib.read_original('zones/carnival-night/intake/intake_world.py', 'ARENA_FLOOR', list)
ARENA_STATES = lib.read_original('zones/carnival-night/intake/intake_world.py', 'ARENA_STATES', list)
ARENA_TWINS = lib.read_original('zones/carnival-night/intake/intake_world.py', 'ARENA_TWINS', list)
# the native rect the arena palette can show: from the left pin (the view never shows left of it)
# past the arena, down to the shifted rise
ARENA_REACH = (CAMERA_RANGES['arena'][0], *view_rect(*CAMERA_RANGES['arena'])[1:])
# the background plane's camera (CNZ1_BossLevelScroll): plane x = camera x - origin x, plane y = camera y + origin y + the
# scroll offset
ARENA_ORIGIN = lib.read_original('zones/carnival-night/intake/intake_world.py', 'ARENA_ORIGIN', tuple)
# the bg cells Obj_CNZMinibossScrollInit writes, (row, column, chunk); its fg write is collision only
ARENA_REWRITE = lib.read_original('zones/carnival-night/intake/intake_world.py', 'ARENA_REWRITE', list)
# CNZ1BGE_FGRefresh's loc_51DAE copies a bg block over the fg: each side's first (row, column), then its (rows, columns)
COPY_FG, COPY_BG, COPY_SIZE = lib.read_original('zones/carnival-night/intake/intake_world.py', 'COPY', tuple)
# the catalog's rules that spell out the water lines, the plane's origin & floor, the copied cells & when each write lands
RULES = lib.read_original('zones/carnival-night/intake/intake_world.py', 'RULES', dict)


# act 1's art w/ the $308 camera tiles frozen at phase 0, for the background-only chunks the arena plane draws from
# the foreground's cell art (README Adaptations: the arena plane's skyline tiles do not scroll their animation)
def frozen_camera_art(act):
    art = Art(act)
    art.tiles = list(art.tiles)
    for t in range(CAMERA_TILE, CAMERA_TILE + CAMERA_TILES):
        art.tiles[t] = art.camera[camera_source_tile(0, t - CAMERA_TILE)]
        art.owner.pop(t)
    return art


# * no chunk the arena can show but the floor takes a colour the boss palettes change, in any frame of its banks
def check_arena_palettes(art):
    changed = {i for i in range(16) if any(state_words(state)[i] != state_words(LIT)[i] for state in ARENA_STATES)}
    fg = layout(1)['foreground']['rows']
    x0, x1, y0, y1 = ARENA_REACH
    shown = {fg[r][c] for r in range(len(fg)) for c in range(len(fg[0])) if c * 128 < x1 and c * 128 + 128 > x0 and r * 128 < y1 and r * 128 + 128 > y0}
    shown |= {c for row in layout(1)['background']['rows'] for c in row}
    for chunk in shown - set(ARENA_FLOOR):
        for priority in [0, 1]:
            for n in range(16):
                for src in art.cell(chunk, priority, n):
                    if src is None or src[2] != 1:
                        continue
                    owner = art.owner.get(src[0])
                    states = [None] if owner is None else range(64) if owner == 'cam' else set(art.by_name[owner]['offsets'])
                    assert not {art.tile(src[0], state)[src[1]] for state in states} & changed, (chunk, priority, n)


# the floor's synthetic chunks: each dry record twinned in the state, proven against the pass rendered in its palette
def emit_arena_twins(art):
    table, twins = lib.cell_table(1), _CellTwins(1, '')
    for k, state in enumerate(ARENA_STATES):
        palette = extended_palette(False, state)
        for i, chunk in enumerate(ARENA_FLOOR):
            passes = table['chunks'][str(chunk)]
            assert set(passes) == {'low'} and not pass_banks(art, chunk, 0), chunk
            row = [map_entry(lambda name, state=state: twins.twin(name, state), entry) for entry in passes['low']['dry']]
            table['chunks'][str(ARENA_TWINS[k] + i)] = {'low': {'dry': row}}
            frame = pass_pixels(art, chunk, 0, {}, (0, 0, 0))
            twins.prove(row, 1, lambda _t, frame=frame: frame, lambda cell, palette=palette: lib.rgba_bytes(cell, palette))
    table['arenaTwins'] = {'chunks': ARENA_FLOOR, 'first': ARENA_TWINS, 'states': [state_label(state) for state in ARENA_STATES],
                           'source': 'sonic3k.asm:Pal_CNZMiniboss (PalLoad_Line1 at CNZ1BGE_Normal\'s switch & Obj_CNZMiniboss) / CNZMiniboss_BossFlash (word_6E146, word_6E150)'}


# * the plane's cells at tick 0, low & high, equal the chunk table rendered by its priority bits (s3k_assets
# render_chunks), so the passes split as the vdp's priority splits them
def arena_plane(art):
    bg = layout(1)['background']
    rows = [list(row) for row in bg['rows']]
    rendered = lib.render_chunks(art.tiles, level(1)['art']['blocks']['sources'], level(1)['art']['chunks']['sources'])
    table, zero, passes = lib.cell_table(1), phase_table((0, 0, 0)), {}
    for chunk in sorted({c for row in rows for c in row} | {chunk for _, _, chunk in ARENA_REWRITE}):
        for p, pass_ in enumerate(['low', 'high']):
            entries = table['chunks'].get(str(chunk), {}).get(pass_, {}).get('dry')
            composed = lib.compose_pass([lib.entry_name_at(e, lib.entry_slots(e), 0) for e in entries]) if entries else bytes(lib.CHUNK_PIXELS)
            assert composed == rendered[chunk][p].translate(zero), (chunk, pass_)
            passes.setdefault(str(chunk), []).append(bool(entries))
    return {'source': 'sonic3k.asm:CNZ1_BackgroundEvent (CNZ1BGE_BossStart, _Boss, _AfterBoss) / CNZ1_BossLevelScroll / Obj_CNZMinibossScrollInit; vdp plane B shows the background layout from the foreground\'s chunk art',
            'widthChunks': bg['widthChunks'], 'heightChunks': bg['heightChunks'], 'layout': [c for row in rows for c in row],
            'rewrite': [{'row': r, 'column': c, 'chunk': chunk} for r, c, chunk in ARENA_REWRITE],
            'origin': {'x': ARENA_ORIGIN[0], 'y': ARENA_ORIGIN[1], 'rule': RULES['arenaOrigin']},
            'loop': {'firstRow': 16, 'rows': 8, 'rule': 'routine 8 (CNZ1BGE_Boss) stops row drawing, so the 256 px vdp plane wraps: cell row r shows 16 + (r - 16) mod 8 (bg y $200-$2FF); routines 4 & $C show the layout'},
            'passes': passes,
            'frozenCamera': [int(c) for c in passes if any(src and CAMERA_TILE <= src[0] < CAMERA_TILE + CAMERA_TILES for p in [0, 1] for n in range(16) for src in art.cell(int(c), p, n))],
            'frozenNote': 'these chunks\' $308 camera tiles draw at phase 0 in the plane'}


# Background_collision_flag (FindFloor through Find_Tile_BG) makes the plane's floor solid from Wait2 to the copy; one
# top-solid box per plateau over bg columns 5-7, read through Collision/1.bin path A & Height Maps S3.bin, merged while
# the top stays within 8 px, as marble garden's prepare_bg_floor
def arena_floor(art):
    rows = layout(1)['background']['rows']
    # sonic 3's format (engine/player/tiles.py FORMATS): two 768-word planes, path A first, against the s3 height maps
    data, heights = lib.source(f'{LEVEL}/Collision/1.bin'), [v - 256 if v > 127 else v for v in lib.source('Levels/Misc/Height Maps S3.bin')]
    assert len(data) == 3072 and len(heights) == 8192
    indices = struct.unpack('>768H', data[:1536])

    def surface(px):
        for py in range(0, len(rows) * 128, 16):
            word = art.chunks[rows[py // 128][px // 128] * 64 + (py % 128) // 16 * 8 + (px % 128) // 16]
            shape = indices[word & 0x3FF]
            height = heights[shape * 16 + (15 - px % 16 if word & 0x400 else px % 16)] if (word >> 12) & 1 and shape else 0
            if height:
                return py if word & 0x800 or height < 0 else py + 16 - height
        raise AssertionError(f'no arena floor at plane x {px}')

    runs = []
    for px in range(5 * 128, 8 * 128):
        top = surface(px)
        # * nothing solid in bg rows 3-6 of those columns: the floor arrives from below, flush with fg $300 at $1C0
        assert top >= 7 * 128, (px, top)
        if runs and max(runs[-1][3], top) - min(runs[-1][2], top) < 8:
            runs[-1][1:] = [px + 1, min(runs[-1][2], top), max(runs[-1][3], top)]
        else:
            runs.append([px, px + 1, top, top])
    return {'source': 'sonic3k.asm:Obj_CNZMinibossScrollControl (Wait2 sets Background_collision_flag) / FindFloor / Find_Tile_BG; the act 1 background layout w/ Collision/1.bin path A & Height Maps S3.bin',
            'origin': {'x': ARENA_ORIGIN[0], 'y': ARENA_ORIGIN[1]}, 'planeColumns': [5, 8],
            'worldY': RULES['arenaFloor'],
            'boxes': [{'left': a + ARENA_ORIGIN[0], 'right': b + ARENA_ORIGIN[0], 'planeLeft': a, 'planeRight': b, 'planeTop': low, 'dip': high - low} for a, b, low, high in runs]}


# the copy's 30 cells, the scroll init's & Wait2's other layout writes & the floor chunks' words the holes clear (a
# reset puts them back)
def arena_copy(art):
    lay = layout(1)
    fg, bg = lay['foreground']['rows'], lay['background']['rows']
    (fr, fc), (br, bc), (height, width) = COPY_FG, COPY_BG, COPY_SIZE
    cells = [{'fgRow': fr + i, 'fgColumn': fc + j, 'bgRow': br + i, 'bgColumn': bc + j, 'chunk': bg[br + i][bc + j], 'before': fg[fr + i][fc + j]} for i in range(height) for j in range(width)]
    return {'source': RULES['arenaCopy'],
            'cells': cells,
            'writes': [{'when': RULES['doorWrite'], 'foreground': [[4, 0x63, fg[5][0x63]]], 'background': [[r, c, chunk] for r, c, chunk in ARENA_REWRITE]},
                       {'when': RULES['wallWrite'], 'foreground': [[r, 0x67, 0] for r in range(7)]}],
            'floorWords': {str(chunk): list(art.chunks[chunk * 64:(chunk + 1) * 64]) for chunk in ARENA_FLOOR}}


# the arena's art & tables in act 1's catalog: the background-only chunks join the cell table, the floor's palette twins
# & the plane, floor & copy records the events read (catalog keys arenaPlane, arenaFloor, arenaCopy)
def prepare_arena(art):
    lay = layout(1)
    frozen = frozen_camera_art(1)
    placed = {c for row in lay['foreground']['rows'] for c in row}
    for chunk in sorted({c for row in lay['background']['rows'] for c in row} - placed):
        for priority in [0, 1]:
            emit_pass(frozen, 1, chunk, priority, [('dry', False)], '')
    check_arena_palettes(art)
    emit_arena_twins(art)
    lib.CATALOG['arenaPlane'] = arena_plane(frozen)
    lib.CATALOG['arenaFloor'] = arena_floor(art)
    lib.CATALOG['arenaCopy'] = arena_copy(art)


# a patch's per-tick names as a cellTable animation: frames in tick order w/ their run lengths, tick 0 first
def timeline(bank, names):
    frames, durations = [], []
    for name in names:
        if frames and frames[-1] == name:
            durations[-1] += 1
        else:
            frames.append(name)
            durations.append(1)
    return {'bank': bank, 'animation': {'periodTicks': len(names), 'frames': frames, 'durationsTicks': durations}}


# the highest line act 2's zone-driven water ever shows ($350, manifest.json water top), or None for a dry act
def water_top(act):
    rules = json.loads((lib.ZONE / 'manifest.json').read_text())['water'].get(str(act))
    return rules and rules['top']


# the chunk ids act 2's camera can show wet: those placed in a layout row the highest line reaches or passes (the
# flood's $350 reaches every row from 6 on), as engine/world/water.py water_reach finds them for a zone-driven act
def wet_chunks(act):
    top = water_top(act)
    if top is None:
        return set()
    rows = layout(act)['foreground']['rows']
    return {chunk for r, row in enumerate(rows) if (r + 1) * 128 > top for chunk in row}


# every placed foreground chunk's passes as cells, dry, & wet where the water can reach (act 2), then the background
def prepare_terrain(act):
    started = time.perf_counter()
    art = Art(act)
    prefix = '' if act == 1 else 'c2-'
    wet = wet_chunks(act)
    lines = [level(act)['water']['startHeight'], WATER_LINES['cork'], WATER_LINES['flood'], WATER_LINES['drain']] if wet else []
    twins = _StateRows(act, prefix) if wet else None
    lib.cell_table(act, variants=twins.variants() if wet else ['dry'], waterLines=lines, waterTop=water_top(act), wetRule=RULES['wet'] if wet else 'dry act', **(twins.describe() if wet else {}))
    for chunk_id in sorted({c for row in layout(act)['foreground']['rows'] for c in row}):
        variants = [('dry', False), ('wet', True)] if chunk_id in wet else [('dry', False)]
        for priority in [0, 1]:
            emit_pass(art, act, chunk_id, priority, variants, prefix, twins)
    if act == 1:
        prepare_arena(art)
    group = lib.CATALOG if act == 1 else lib.CATALOG['act2']
    group['animations']['terrain'] = {
        'source': 'sonic3k.asm:AnPal_CNZ / AniPLC_CNZ / AnimateTiles_DoAniPLC',
        'note': 'each chunk pass is 16 cells in cellTable: a static cell, an animated head (one bank) or {base, patches} (a static base under one patch per bank, banks whose pixels overlap joined), each on the stage clock mod its periodTicks; a palette phase is an index slot of the extended 256-colour palette (palA 64-111, palB 112-201, palC 202-233)',
        'banks': [{'bank': b['bank'], 'kind': 'tiles', 'source': b['source'], 'tileStart': b['vramTile'], 'tileCount': b['tiles'], 'tileOffsets': b['offsets'], 'durationsTicks': b['durations'], 'periodTicks': b['period']} for b in art.banks]
                 + [{'bank': b['bank'], 'kind': 'palette', 'source': f"sonic3k.asm:{b['dry']} / {b['wet']}", 'indices': b['indices'], 'phases': b['phases'], 'ticksPerPhase': b['ticks'], 'periodTicks': bank_period(b)} for b in PALETTE_BANKS],
    }
    STATS[f'act{act}TerrainSeconds'] = round(time.perf_counter() - started, 1)
    prepare_background(act, art)


# CNZ1_Deform (both acts): background y = (camera y - shake) * 13/128 + shake; CNZ1_BGDeformArray's bands scroll at
# these x fractions, floored from 16.16; the plane wraps every 512 px (Draw_TileRow w/ d1 = 0 & $20 columns)
# detail: zones/carnival-night/docs/NOTES.md#BAND_SPEEDS
BAND_SPEEDS = lib.read_original('zones/carnival-night/intake/intake_world.py', 'BAND_SPEEDS', list)


def band_rows(plane_height):
    heights, top, bands = asm_words('CNZ1_BGDeformArray'), 0, []
    for band, height in enumerate(heights):
        height = plane_height - top if height == 0x7FFF else height
        bands.append({'band': band, 'top': top, 'height': height, 'speedNumerator': BAND_SPEEDS[band][0], 'speedDenominator': BAND_SPEEDS[band][1]})
        top += height
    return bands


# the background plane's edge in px: 4x4 chunks of 128, each 4x4 cells
PLANE_SIZE = lib.read_original('zones/carnival-night/intake/intake_world.py', 'PLANE_SIZE', int)


# one strip of the plane: the rows it covers, each pixel's banks and the palette-bank groups its patches animate
@dataclass
class _StripRows:
    # the strip's number in the plane, in emit order
    index: int
    # its band_rows record (only band, top & height are read here)
    band: dict
    # the plane row it starts at
    top: int
    # the plane rows it covers
    rows: list
    # per covered pixel, its frozenset of banks or None
    owners: list
    # the distinct non-camera bank groups its patches animate
    groups: list


# the plane's per-pixel (tile, offset, line) or None, the high pass over the low as the plane draws them
def _plane_sources(act, art):
    plane = layout(act)['background']
    assert all(c == 0 for row in plane['rows'][4:] for c in row[:4]), 'background rows past 512 hold art'
    sources = [None] * (PLANE_SIZE * PLANE_SIZE)
    for cy in range(4):
        for cx in range(4):
            chunk_id = plane['rows'][cy][cx]
            for priority in [0, 1]:
                for n in range(16):
                    cell = art.cell(chunk_id, priority, n)
                    for i, src in enumerate(cell):
                        if src is None:
                            continue
                        t, off, line = src
                        if not art.tile(t, 0)[off] and art.owner.get(t) != 'cam':
                            continue
                        x, y = cx * 128 + n % 4 * CELL + i % CELL, cy * 128 + n // 4 * CELL + i // CELL
                        sources[y * PLANE_SIZE + x] = src
    return sources


# the background plane's 512 px cut into strips of <= 32 rows that never cross a band, each a static base plus a patch
# per palette bank (palA, palB) over its period; the camera tiles at $308 draw as their own 8x8 stamps per palA phase.
# the proof composes each strip back for palA's 64 ticks against the plane rendered whole
class _BackgroundIntake:
    def __init__(self, act, art):
        self.act, self.art = act, art
        self.prefix = '' if act == 1 else 'c2-'
        self.variants = [('dry', False)] + ([('wet', True)] if act == 2 else [])
        # act 2's palette states twin a strip's base & the camera sheet where they recolour it
        self.states = ACT2_STATES[1:] if act == 2 else []
        # (state, sheet variant) per state whose camera sheet differs from dry's; a strip twin's name per (strip, rgba)
        self.sheet_states, self.state_bases = [], {}
        self.sources = _plane_sources(act, art)
        self.banks = time_banks(art)
        self.owners = pixel_banks(art, self.sources)
        camera = [i for i, g in enumerate(self.owners) if g and 'cam' in g]
        assert all(self.owners[i] <= {'cam', 'palA'} for i in camera)
        self.strips, self.places, self.kinds, self.sheet = [], [], [], []

    # emit the strips & camera sheet, prove both against the whole plane, then record the act's catalog entry
    def run(self):
        self.emit_strips()
        self.find_camera_places()
        self.assign_camera_kinds()
        self.emit_camera_sheet()
        self.prove_strips()
        self.prove_places()
        STATS[f'act{self.act}CameraKinds'] = len(self.kinds)
        self.record_catalog()
        STATS[f'act{self.act}CameraPlaces'] = len(self.places)

    # the palette indices of the given plane rows with each animated tile bank in its given state
    def indices(self, rows, states):
        out = bytearray(len(rows) * PLANE_SIZE)
        for j, y in enumerate(rows):
            for x in range(PLANE_SIZE):
                src = self.sources[y * PLANE_SIZE + x]
                if src:
                    t, off, line = src
                    value = self.art.tile(t, states.get(self.art.owner.get(t)))[off]
                    if value:
                        out[j * PLANE_SIZE + x] = value + line * 16
        return bytes(out)

    # one strip per 32 rows of each band, emitted once per variant w/ its animated groups
    def emit_strips(self):
        index = 0
        for band in band_rows(PLANE_SIZE):
            for y in range(band['top'], band['top'] + band['height'], 32):
                rows = list(range(y, min(y + 32, band['top'] + band['height'])))
                owners = [self.owners[r * PLANE_SIZE + x] for r in rows for x in range(PLANE_SIZE)]
                groups = sorted({g for g in owners if g and 'cam' not in g}, key=group_name)
                strip = _StripRows(index, band, y, rows, owners, groups)
                for label, wet in self.variants:
                    self.strips.append(self.emit_strip_variant(strip, label, wet))
                dry = self.strips[-len(self.variants)]
                self.strips += [entry for entry in (self.emit_strip_state(strip, state, dry) for state in self.states) if entry]
                index += 1

    # a strip's static base image & its animated patches in one variant (dry, or wet in act 2)
    def emit_strip_variant(self, strip, label, wet):
        static = self.indices(strip.rows, {})
        base = bytes(v if strip.owners[i] == frozenset() else 0 for i, v in enumerate(static))
        name = f'{self.prefix}bg-{strip.index:02d}-{label}'
        lib.emit('background', name, PLANE_SIZE, len(strip.rows), base, palette_tick(wet, 0), {'x': 0, 'y': 0}, strip=strip.index, layer='base', band=strip.band['band'], top=strip.top, wet=wet, act=self.act, transparent=True)
        patches = self.emit_strip_patches(strip, static, label, wet)
        return {'strip': strip.index, 'variant': label, 'top': strip.top, 'height': len(strip.rows), 'band': strip.band['band'], 'base': name, 'patches': patches}

    # a strip's base in a palette state, or None where the state recolours none of it; its patches show only cycling
    # colours, which AnPal_CNZ keeps writing over a state, so they stay the dry strip's (prove_strips checks)
    def emit_strip_state(self, strip, state, dry):
        static = self.indices(strip.rows, {})
        base = bytes(v if strip.owners[i] == frozenset() else 0 for i, v in enumerate(static))
        pal = palette_tick(False, 0, state)
        for g in strip.groups:
            mask = bytes(v if strip.owners[i] == g else 0 for i, v in enumerate(static))
            period = math.lcm(*(bank_period(self.banks[b]) for b in g))
            assert all(lib.rgba_bytes(mask, palette_tick(False, t, state)) == lib.rgba_bytes(mask, palette_tick(False, t)) for t in range(period)), (strip.index, state)
        rgba, label = lib.rgba_bytes(base, pal), state_label(state)
        if rgba == lib.rgba_bytes(base, palette_tick(False, 0)):
            return None
        if (strip.index, rgba) not in self.state_bases:
            name = f'{self.prefix}bg-{strip.index:02d}-' + label.replace('~', '-').replace('+', '-')
            lib.emit('background', name, PLANE_SIZE, len(strip.rows), base, pal, {'x': 0, 'y': 0}, strip=strip.index, layer='base', band=strip.band['band'], top=strip.top, wet=False, paletteState=label, act=self.act, transparent=True)
            self.state_bases[strip.index, rgba] = name
        return {**dry, 'variant': label, 'lights': state[0], 'line2': state[1], 'base': self.state_bases[strip.index, rgba]}

    # a strip's animated patches: one image per distinct look across each group's period
    def emit_strip_patches(self, strip, static, label, wet):
        patches = []
        for g in strip.groups:
            period = math.lcm(*(bank_period(self.banks[b]) for b in g))
            names, seen = [], {}
            # a patch keeps only its pixels' box, stamped at its offset in the strip
            mask = bytes(v if strip.owners[i] == g else 0 for i, v in enumerate(static))
            box = lib.crop_box(mask, PLANE_SIZE, len(strip.rows))
            cut = lib.crop(mask, PLANE_SIZE, box)
            for t in range(period):
                pal = palette_tick(wet, t)
                key = lib.rgba_bytes(cut, pal)
                if key not in seen:
                    seen[key] = f'{self.prefix}bg-{strip.index:02d}-{group_name(g)}-{len(seen)}-{label}'
                    lib.emit('background', seen[key], box[2] - box[0], box[3] - box[1], cut, pal, {'x': 0, 'y': 0}, strip=strip.index, layer='patch', group=group_name(g), band=strip.band['band'], top=strip.top + box[1], left=box[0], wet=wet, act=self.act, transparent=True)
                names.append(seen[key])
            patches.append({'group': group_name(g), 'left': box[0], 'top': box[1], **timeline(group_name(g), names)['animation']})
        return patches

    # the camera tiles: one place per plane tile that shows a camera tile, w/ its vram tile, offsets (flips) & line
    def find_camera_places(self):
        for y8 in range(PLANE_SIZE // 8):
            for x8 in range(PLANE_SIZE // 8):
                pixel_tiles = {self.sources[(y8 * 8 + dy) * PLANE_SIZE + x8 * 8 + dx][0] for dy in range(8) for dx in range(8) if self.sources[(y8 * 8 + dy) * PLANE_SIZE + x8 * 8 + dx]}
                cams = {t for t in pixel_tiles if self.art.owner.get(t) == 'cam'}
                if not cams:
                    continue
                assert len(pixel_tiles) == 1, (x8, y8)
                t = cams.pop()
                # the tile's flips & line, from where its pixel 0 & 63 land
                block = [self.sources[(y8 * 8 + dy) * PLANE_SIZE + x8 * 8 + dx] for dy in range(8) for dx in range(8)]
                self.places.append({'x': x8 * 8, 'y': y8 * 8, 'vramTile': t, 'offsets': [b[1] for b in block], 'line': block[0][2]})

    # a camera place's kind is its flips & line; places sharing both share one run of the sheet
    def assign_camera_kinds(self):
        for place in self.places:
            kind = (tuple(place['offsets']), place['line'])
            if kind not in self.kinds:
                self.kinds.append(kind)
            place['kind'] = self.kinds.index(kind)

    # a place's image is its source tile (camera_source_tile of the phase & its vram tile) in its flips & line, so the
    # sheet is per kind (flips & line): 256 source tiles x 16 palA phases, each the record of its rgba
    def emit_camera_sheet(self):
        art, tile_records = self.art, {}
        for label, wet in self.variants:
            for offsets, line in self.kinds:
                for s_tile in range(len(art.camera)):
                    tile = art.camera[s_tile]
                    pixels = bytes(tile[off] + line * 16 if tile[off] else 0 for off in offsets)
                    for phase in range(16):
                        pal = palette_at(wet, (phase, 0, 0))
                        key = (wet, lib.rgba_bytes(pixels, pal))
                        if key not in tile_records:
                            tile_records[key] = f'{self.prefix}bg-cam-{len(tile_records):04d}-{label}'
                            lib.emit('background', tile_records[key], 8, 8, pixels, pal, {'x': 0, 'y': 0}, layer='camera', wet=wet, act=self.act, transparent=True)
                        self.sheet.append(tile_records[key])
        for state in self.states:
            self.emit_state_sheet(state, tile_records)

    # the camera sheet in a palette state, appended after the dry & wet sheets where the state recolours a tile and no
    # earlier state's sheet is the same
    def emit_state_sheet(self, state, tile_records):
        art, sheet, label = self.art, [], state_label(state)
        for offsets, line in self.kinds:
            for s_tile in range(len(art.camera)):
                tile = art.camera[s_tile]
                pixels = bytes(tile[off] + line * 16 if tile[off] else 0 for off in offsets)
                for phase in range(16):
                    pal = palette_at(False, (phase, 0, 0), state)
                    key = (False, lib.rgba_bytes(pixels, pal))
                    if key not in tile_records:
                        tile_records[key] = f'{self.prefix}bg-cam-{len(tile_records):04d}-' + label.replace('~', '-').replace('+', '-')
                        lib.emit('background', tile_records[key], 8, 8, pixels, pal, {'x': 0, 'y': 0}, layer='camera', wet=False, paletteState=label, act=self.act, transparent=True)
                    sheet.append(tile_records[key])
        per = len(sheet)
        same = [v for v in range(len(self.sheet) // per) if self.sheet[v * per:(v + 1) * per] == sheet]
        if same and same[0] == 0:
            return
        if not same:
            same, self.sheet = [len(self.sheet) // per], self.sheet + sheet
        self.sheet_states.append((state, same[0]))

    # * the proof: each strip's base & patches at the first 64 ticks (palA's period) equal the plane rendered whole
    # minus camera tiles
    def prove_strips(self):
        owners = self.owners
        for entry in self.strips:
            rows = list(range(entry['top'], entry['top'] + entry['height']))
            full = self.indices(rows, {})
            masked = bytes(0 if owners[r * PLANE_SIZE + x] and 'cam' in owners[r * PLANE_SIZE + x] else full[j * PLANE_SIZE + x] for j, r in enumerate(rows) for x in range(PLANE_SIZE))
            wet, state = entry['variant'] == 'wet', (entry.get('lights', 0), entry.get('line2', 0))
            if state != LIT:
                static = bytes(v if owners[r * PLANE_SIZE + x] == frozenset() else 0 for v, (r, x) in zip(full, ((r, x) for r in rows for x in range(PLANE_SIZE))))
                record = next(record for record in (lib.CATALOG if self.act == 1 else lib.CATALOG['act2'])['background'] if record['name'] == entry['base'])
                assert record['rgbaSha256'] == lib.sha(lib.rgba_bytes(static, palette_tick(False, 0, state))), (self.act, entry['strip'], entry['variant'])
            for t in range(64):
                pal = palette_tick(wet, t, state)
                composed = lib.rgba_bytes(bytes(v if owners[r * PLANE_SIZE + x] == frozenset() else 0 for v, (r, x) in zip(full, ((r, x) for r in rows for x in range(PLANE_SIZE)))), pal)
                for patch in entry['patches']:
                    g = frozenset(patch['group'].split('+'))
                    composed = over(composed, lib.rgba_bytes(bytes(v if owners[r * PLANE_SIZE + x] == g else 0 for v, (r, x) in zip(full, ((r, x) for r in rows for x in range(PLANE_SIZE)))), pal))
                assert composed == lib.rgba_bytes(masked, pal), (self.act, entry['strip'], t)

    # * each camera place's sheet record equals the plane's pixels w/ the camera tiles at phase p
    def prove_places(self):
        art, act = self.art, self.act
        by_name = {record['name']: record for record in (lib.CATALOG if act == 1 else lib.CATALOG['act2'])['background']}
        for place in self.places:
            for p in range(64):
                rows = self.indices(range(place['y'], place['y'] + 8), {'cam': p})
                pixels = bytes(rows[dy * PLANE_SIZE + place['x'] + dx] for dy in range(8) for dx in range(8))
                for phase in [0, 5]:
                    for state, variant in [(LIT, 0), *self.sheet_states]:
                        name = self.sheet[((variant * len(self.kinds) + place['kind']) * len(art.camera) + camera_source_tile(p, place['vramTile'] - CAMERA_TILE)) * 16 + phase]
                        assert by_name[name]['rgbaSha256'] == lib.sha(lib.rgba_bytes(pixels, palette_at(False, (phase, 0, 0), state))), (act, place, p, state)

    # the act's backgroundBands record: deform rules, bands, strips & the camera sheet layout
    def record_catalog(self):
        bands = band_rows(PLANE_SIZE)
        record = {'source': 'sonic3k.asm:CNZ1_Deform / CNZ1_BGDeformArray / CNZ1BGE_Normal (Draw_TileRow, d1 = 0) / AnimateTiles_CNZ', 'planeWidth': PLANE_SIZE, 'planeHeight': PLANE_SIZE, 'wrapWidth': 512,
                  'cameraY': 'floor((camera y - shake) * 13 / 128) + shake (Camera_Y_pos_BG_copy)', 'bandX': 'floor(camera x * speedNumerator / speedDenominator), floored from 16.16; the plane wraps every 512 px', 'cameraPhase': '(floor(camera x * 5/16) - floor(camera x * 7/16)) & $3F (Events_bg+$10 - Camera_X_pos_BG_copy)',
                  'bands': bands, 'strips': self.strips, 'camera': {'places': [{k: v for k, v in place.items() if k != 'offsets'} for place in self.places], 'kinds': len(self.kinds), 'sheet': self.sheet, 'sheetOrder': 'variant (dry, wet, then each palette state in states), kind, source tile (256: camera_source_tile), palA phase (16)', 'states': [{'variant': state_label(state), 'lights': state[0], 'line2': state[1], 'sheet': variant} for state, variant in self.sheet_states]}}
        (lib.CATALOG if self.act == 1 else lib.CATALOG['act2'])['backgroundBands'] = record


def prepare_background(act, art):
    _BackgroundIntake(act, art).run()
