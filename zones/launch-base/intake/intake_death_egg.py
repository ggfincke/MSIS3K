# zones/launch-base/intake/intake_death_egg.py
# read the alternate terrain banks and mapped actor art from the lock-on source

import json
from pathlib import Path
from struct import iter_unpack, unpack_from
from types import SimpleNamespace

import s3k_assets as lib


LEVEL = lib.read_original('zones/launch-base/intake/intake_death_egg.py', 'LEVEL', str)
MAPS = f'{LEVEL}/Misc Object Data'
COMMON = lib.read_original('zones/launch-base/intake/intake_death_egg.py', 'COMMON', str)
DETACHED_ROWS = lib.read_original('zones/launch-base/intake/intake_death_egg.py', 'DETACHED_ROWS', tuple)
DETACHED_COLUMNS = lib.read_original('zones/launch-base/intake/intake_death_egg.py', 'DETACHED_COLUMNS', tuple)
EXTRA_CHUNKS = lib.read_original('zones/launch-base/intake/intake_death_egg.py', 'EXTRA_CHUNKS', tuple)

# loc_1CA52 replaces prefixes of existing ram and vram; the decoded bank retains the untouched suffixes
def terrain_banks(act2_dir: Path):
    entry = json.loads((act2_dir / 'level.json').read_text())['artSets']['death-egg']['art']
    return {kind: (act2_dir / item['file']).read_bytes() for kind, item in entry.items()}


def collision_words(banks):
    """Feed the same alternate chunk words into the physics probe and the two priority passes."""
    return [word for word, in iter_unpack('>H', banks['chunks'])]


def launch_background(rows):
    """loc_544C6 points the first two BG row pointers at rows two and three."""
    return [rows[2], rows[3], *rows[2:]]


def detach_foreground(rows):
    """Copy the live foreground, including edits made earlier in the act."""
    changed = rows.copy()
    for row in DETACHED_ROWS:
        changed[row] = list(rows[row])
        changed[row][DETACHED_COLUMNS[0]:DETACHED_COLUMNS[1]] = [0, 0, 0]
    return changed


# line selection is per ObjDat; authors request only the frames used by their actor and palette state
ACTOR_ART = {
    'beam': (f'{LEVEL}/Nemesis Art/Final Boss 1.nem', f'{MAPS}/Map - Final Boss 1.asm'),
    'big-arms': (f'{LEVEL}/KosinskiM Art/Final Boss 2.kosm', f'{MAPS}/Map - Final Boss 2.asm'),
    'falling-egg': (f'{LEVEL}/KosinskiM Art/Act 2 Death Egg Small.kosm', f'{MAPS}/Map - Death Egg Small.asm'),
    'ship': (f'{COMMON}/Robotnik/Ship.nem', f'{COMMON}/Robotnik/Map - Robotnik Ship.asm'),
    'egg-robo': (f'{COMMON}/Egg Robo/Egg Robo Head.kosm', f'{COMMON}/Egg Robo/Map - Egg Robo Head.asm'),
    'capsule': (f'{COMMON}/Egg Capsule/Egg Capsule.nem', f'{COMMON}/Egg Capsule/Map - Egg Capsule.asm'),
}


def render_parts(kind, frame_lines):
    """Yield the source frame, object palette line and mapped pixels with their authoring pivot."""
    source, mapping = ACTOR_ART[kind]
    art = lib.decompress(source)
    frames, _ = lib.mapping_frames(mapping)
    for frame, line in frame_lines:
        yield frame, line, lib.render_mapping(art, frames[frame], line)


def dry_boss_palette(base, palette_name):
    """PalLoad_Line1 replaces the 16 entries at CRAM $20 in the normal palette only."""
    replacement = lib.genesis_rgb(lib.source(f'{LEVEL}/Palettes/{palette_name}.bin'))
    if len(replacement) != 48:
        raise ValueError(f'expected a 16-color palette for {palette_name}')
    return base[:48] + bytes(replacement) + base[96:]


def water_scroll_tables():
    """Get the exact lookups for both the in-place remap and the predecrement wave reads."""
    water = lib.source(f'{LEVEL}/Misc/LBZ Waterline Scroll Data.bin')
    source = lib.source('sonic3k.asm').decode()
    preceding = _words_after_label(source, 'AIZ1_WaterBGDeformDelta')[-96:]
    wave = _words_after_label(source, 'LBZ_WaterWaveArray2')[:64]
    return water, tuple(preceding + wave)


def _words_after_label(source, label):
    words = []
    for line in source.split('\n' + label + ':\n', 1)[1].splitlines():
        directive, _, body = line.strip().partition(' ')
        if directive != 'dc.w':
            break
        words.extend(lib.asm_number(value) for value in body.split(';', 1)[0].split(','))
    return words


POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_death_egg.py', 'TRANSFORMATIONS', list)


def checked_banks(directory):
    """Check the decoded overlay, including the gap at the explosion slot, against the pinned source."""
    level = json.loads((directory / 'level.json').read_text())
    rebuilt = {k: bytearray(b''.join(lib.decompress(f) for f in level['art'][k]['sources']))
               for k in ('tiles', 'blocks', 'chunks')}
    for load in level['artSets']['death-egg']['loads']:
        data = lib.decompress(load['source'])
        start = load['offset'] * {'tiles': 32, 'blocks': 8, 'chunks': 128}[load['kind']]
        bank = rebuilt[load['kind']]
        if start > len(bank):
            bank.extend(bytes(start - len(bank)))
        bank[start:start + len(data)] = data
    decoded = terrain_banks(directory)
    if rebuilt != decoded:
        raise ValueError('Death Egg overlay differs from pinned transfers')
    return decoded


def _actor_records(pals):
    for kind in ('ship', 'egg-robo', 'capsule', 'falling-egg'):
        source, mapping = ACTOR_ART[kind]
        art = lib.decompress(source)
        frames, _ = lib.mapping_frames(mapping)
        for frame, pieces in enumerate(frames):
            line, dry = 0, pals[0]
            if kind == 'falling-egg':
                line = 1 if frame < 7 else 2
                if frame < 7:
                    dry = dry_boss_palette(dry, 'Ending')
            name = 'l2-egg-' + kind
            width, height, pixels, pivot = lib.render_mapping(art, pieces, line)
            lib.emit_object_variants(f'h2-{name}-{frame}', width, height, pixels, (dry, pals[1]), pivot,
                                     ('dry', 'wet'), (), name, frame, act=2,
                                     sourceFrame=frame, sourceArt=source, sourceMapping=mapping)


def _chunk_pixels(world, banks):
    tiles = lib.tile_pixels(banks['tiles'])
    words = collision_words(banks)
    return [world.render_chunk(tiles, banks['blocks'], words[i:i + 64]) for i in range(0, len(words), 64)]


class TerrainImages:
    """Share a chunk pass and its palette phases across the fixed and animated tile layers."""

    def __init__(self, world, pals):
        self.names = {}
        self.sequences = {}
        self.images = []
        ranks = lib.load_module(lib.ZONE / 'world/water_palette.py').RANK
        dry = [pals[0][:120] + phase + pals[0][129:] for phase in world.cycle_colours(2)]
        self.palettes = [b''.join((pals[1] if rank >= ranks[i] else palette)[i * 3:i * 3 + 3] for i in range(64))
                         for rank in range(22) for palette in dry]

    def sequence(self, pixels):
        if not any(pixels):
            return 0
        if pixels in self.sequences:
            return self.sequences[pixels]
        first = len(self.images) + 1
        self.sequences[pixels] = first
        box = lib.crop_box(pixels, 128, 128)
        cropped = lib.crop(pixels, 128, box)
        left, top, right, bottom = box
        pivot = {'x': -left, 'y': -top}
        used = sorted(set(cropped) - {0})
        for palette in self.palettes:
            signature = (pixels, b''.join(palette[i * 3:i * 3 + 3] for i in used))
            if signature not in self.names:
                name = f'l2-egg-cell-{len(self.names)}'
                lib.emit('background', name, right - left, bottom - top, cropped, palette, pivot,
                         act=2, layer='egg-cell')
                self.names[signature] = name
            self.images.append(self.names[signature])
        return first


def _foreground_tables(world, banks, pals):
    # the swap replaces VRAM before the three animation banks make any further writes
    frames, masks = [], []
    tiles = lib.tile_pixels(banks['tiles'])
    still = tiles.copy()
    for _, path, start, count, offsets, _ in world.banks(2):
        art = lib.tile_pixels(lib.source(path))
        animated = [tiles[start:start + count], *(art[i:i + count] for i in offsets)]
        bank = []
        for frame in animated:
            masked = [bytes(64)] * len(tiles)
            masked[start:start + count] = frame
            bank.append(masked)
        frames.append(bank)
        masks.append(set(range(start, start + count)))
        still[start:start + count] = [bytes(64)] * count
    return _foreground_layers(world, banks, pals, still, frames, masks)


def _foreground_layers(world, banks, pals, still, frames, masks):
    ids = sorted({0, *(n for row in world.layout(2)['foreground']['rows'] for n in row),
                  EXTRA_CHUNKS[0], EXTRA_CHUNKS[1], EXTRA_CHUNKS[2]})
    art = TerrainImages(world, pals)
    tables = {p: {'first': [0] * 256, 'motion': [0] * 256, 'frames': []} for p in ('low', 'high')}
    for n in ids:
        words = unpack_from('>64H', banks['chunks'], n * 128)
        used = {tile & 0x7FF for block in words
                for tile in unpack_from('>4H', banks['blocks'], (block & 0x3FF) * 8)}
        base = world.render_chunk(still, banks['blocks'], words)
        motion = []
        if any(used & mask for mask in masks):
            for bank, mask in zip(frames, masks, strict=True):
                motion.extend(world.render_chunk(tiles, banks['blocks'], words) if used & mask else (b'', b'')
                              for tiles in bank)
        for priority, table in enumerate(tables.values()):
            table['first'][n] = art.sequence(base[priority])
            if any(any(image[priority]) for image in motion):
                table['motion'][n] = len(table['frames']) + 1
                table['frames'].extend(art.sequence(image[priority]) for image in motion)
    # each pass keeps only the costumes it reaches, with local sequence indices
    for table in tables.values():
        starts = sorted(set(table['first'] + table['frames']) - {0})
        remap = {old: i * 66 + 1 for i, old in enumerate(starts)}
        for key in ('first', 'frames'):
            table[key] = [remap.get(n, 0) for n in table[key]]
        table['images'] = [image for start in starts for image in art.images[start - 1:start + 65]]
    return tables


class SkyRows:
    """Give each plane scanline and partial CRAM transfer an indexed costume."""

    def __init__(self, pals, ranks):
        self.rows, self.images, self.colours = {}, {}, []
        self.palette = pals[0] + pals[1]
        self.pages = []
        self.new_lines = []
        self.height = lib.load_module(lib.ZONE / 'world/water_palette.py').ATLAS_HEIGHT
        records = {e['name']: e for e in lib.CATALOG['act2']['background']}
        for name in lib.CATALOG['act2'].get('waterBackground', {}).get('pages', []):
            pixels = lib.indexed_pixels(records[name])
            for y in range(records[name]['height']):
                self.images[pixels[y * 512:y * 512 + 512]] = len(self.pages) * self.height + y
            self.pages.append(name)
        self.first_new = len(self.pages) * self.height
        self.maps = [bytes(i + 64 * (rank >= ranks[i]) for i in range(64)) + bytes(192) for rank in range(22)]

    def index(self, pixels):
        if pixels in self.rows:
            return self.rows[pixels]
        index = len(self.rows) + 1
        self.rows[pixels] = index
        for transform in self.maps:
            painted = pixels.translate(transform)
            if painted not in self.images:
                self.images[painted] = self.first_new + len(self.new_lines)
                self.new_lines.append(painted)
            self.colours.append(self.images[painted])
        return index

    def finish(self):
        for start in range(0, len(self.new_lines), self.height):
            page = self.new_lines[start:start + self.height]
            name = f'l2-egg-sky-{start // self.height}'
            lib.emit('background', name, 512, len(page), b''.join(page), self.palette, {'x': 0, 'y': 0},
                     act=2, layer='egg-band', transparent=False)
            self.pages.append(name)
        return {'colours': self.colours, 'pages': self.pages, 'pageHeight': self.height}


def _strip_rows(rows, layout, chunks):
    lines = []
    for row in layout:
        pieces = [bytes(hi or lo for lo, hi in zip(*chunks[n], strict=True)) for n in row]
        lines.extend(rows.index(b''.join(piece[y:y + 128] for piece in pieces)) for y in range(0, 16384, 128))
    return lines


def _sky_tables(world, banks, chunks, pals, ranks):
    water = lib.load_module(Path(__file__).with_name('intake_water.py'))
    background = lib.load_module(Path(__file__).with_name('intake_background.py'))
    layout = world.layout(2)['background']['rows']
    rows = SkyRows(pals, ranks)
    base = _strip_rows(rows, layout, chunks)
    renders = SimpleNamespace(blocks=banks['blocks'],
                              words=lambda n: unpack_from('>64H', banks['chunks'], n * 128))
    warped = water._water_tiles(renders, layout, rows.index)
    bricks = []
    for first, art in background.phase_tiles(2):
        tiles = lib.tile_pixels(banks['tiles'])
        tiles[first:first + 2] = lib.tile_pixels(art)
        lower = {n: world.render_chunk(tiles, renders.blocks, renders.words(n))
                 for row in layout[7:] for n in row}
        bricks.extend(_strip_rows(rows, layout[7:], lower))
    return {'base': base, 'bricks': bricks, 'warped': warped, **rows.finish()}


def prepare(pals):
    world = lib.load_module(Path(__file__).with_name('intake_world.py'))
    directory = world.DECODED / 'act2'
    banks = checked_banks(directory)
    act_pals = (lib.palettes(world.level_palette(2))[0], pals[1])
    chunks = _chunk_pixels(world, banks)
    ranks = lib.load_module(lib.ZONE / 'world/water_palette.py').RANK
    tables = _foreground_tables(world, banks, act_pals)
    sky = _sky_tables(world, banks, chunks, act_pals, ranks)
    loads = world.level(2)['artSets']['death-egg']['loads']
    count = next(load['count'] for load in loads if load['kind'] == 'chunks')
    alternate = collision_words(banks)[:count * 64]
    water, waves = water_scroll_tables()
    asm = lib.source('sonic3k.asm').decode()
    normal_waves = [*waves[:96], *_words_after_label(asm, 'LBZ_WaterWaveArray2'),
                    *_words_after_label(asm, 'LBZ_WaterWaveArray')[:64]]
    lib.CATALOG['act2']['deathEgg'] = {
        'passes': tables, 'sky': sky, 'collisionPrefix': alternate,
        'waterLookup': list(water), 'waveWindow': list(waves), 'normalWaveWindow': normal_waves,
    }
    _actor_records(act_pals)
    path = lib.SFX / 'S3K_CD.wav'
    lib.CATALOG['sounds'].append(lib.sound_record('death-egg-rise-loud', path, path, {'soundTestId': 'CD'}))
