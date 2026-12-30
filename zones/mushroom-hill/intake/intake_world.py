# zones/mushroom-hill/intake/intake_world.py
# prepare mushroom hill's terrain cells, animated parallax backgrounds, pollen/leaves art and act menu shots

import json
import struct

import s3k_assets as lib

MODULE = 'zones/mushroom-hill/intake/intake_world.py'
LEVEL = lib.read_original(MODULE, 'LEVEL', str)
MISC_ART = lib.read_original(MODULE, 'MISC_ART', str)
POLLEN_MAPPING = lib.read_original(MODULE, 'POLLEN_MAPPING', str)
BIG_LEAVES_MAPPING = lib.read_original(MODULE, 'BIG_LEAVES_MAPPING', str)
POLLEN_OFFSET = lib.read_original(MODULE, 'POLLEN_OFFSET', int)
LEAVES_OFFSET = lib.read_original(MODULE, 'LEAVES_OFFSET', int)
POLLEN_LINE = lib.read_original(MODULE, 'POLLEN_LINE', int)
BG_BANDS = lib.read_original(MODULE, 'BG_BANDS', list)
TRANSFORMATIONS = lib.read_original(MODULE, 'TRANSFORMATIONS', list)

DECODED = lib.PROJECT / 'reference/mushroom-hill/decoded'
STRIP_WIDTH = 512
# synthetic chunk ids for act 2's custom late-arena chunks ($45-$57) so normal and custom layouts coexist in one table
CUSTOM_CHUNK_BASE = 256
# act 2's three season variants in world.py's mhz_season order (0 green, 1 autumn, 2 gold)
ACT2_SEASONS = ('green', 'autumn', 'gold')


def level(act):
    return json.loads((DECODED / f'act{act}/level.json').read_text(encoding='utf-8'))


def layout(act, relative='layout.json'):
    return json.loads((DECODED / f'act{act}' / relative).read_text(encoding='utf-8'))


def _season_palettes():
    """Build the 64-entry RGB palettes for act 1 (green) and act 2's three seasons (green, autumn, gold)."""
    sonic = lib.source(lib.SONIC_PALETTE)[:32]
    pal1 = lib.source(level(1)['palette']['source'])
    pal2 = lib.source(level(2)['palette']['source'])
    extras = {entry['label']: entry['source'] for entry in level(2)['extraPalettes']}
    gold = lib.source(extras['Pal_MHZ2Gold'])
    if len(pal1) != 96 or len(pal2) != 96 or len(gold) != 64:
        raise ValueError('Unexpected Mushroom Hill palette byte size')
    return {
        'dry': lib.genesis_rgb(sonic + pal1),
        'green': lib.genesis_rgb(sonic + pal2[:32] + pal1[32:]),
        'autumn': lib.genesis_rgb(sonic + pal2),
        'gold': lib.genesis_rgb(sonic + pal2[:32] + gold),
    }


def _aniplc_banks(act):
    """Read AniPLC_MHZ's four timed tile banks; AnimateTiles_DoAniPLC holds each frame for duration + 1 ticks."""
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


def _bg_bank_tiles(spec, phase):
    """Assemble one camera phase of ArtUnc_AniMHZ__BG (32 phases) or BG2 (64 phases) per AnimateTiles_MHZ."""
    raw = lib.source(spec['source'])
    splits = spec['dmaWords']
    frame_bytes = spec['tiles'] * 32
    frame_base = (phase & 7) * frame_bytes
    split_index = (phase >> 3) % len(splits)
    first_words, second_words = splits[split_index]
    tile_step = frame_bytes // len(splits)
    start = frame_base + split_index * tile_step
    data = raw[start:start + first_words * 2] + raw[frame_base:frame_base + second_words * 2]
    if len(data) != frame_bytes:
        raise ValueError(f"Bad Mushroom Hill BG tile phase {phase} for {spec['art']}")
    return lib.tile_pixels(data)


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


class _ChunkArt:
    """One decoded tile/block/chunk set with AniPLC_MHZ banks and base BG tiles loaded at tick 0."""

    def __init__(self, act, *, custom=False):
        self.act = act
        self.data = level(act)
        self.banks = _aniplc_banks(act)
        self.bg_specs = self.data['animatedTiles']['background']
        decoded = DECODED / f'act{act}'
        if custom:
            art = self.data['artSets']['custom']['art']
            tile_bytes = (decoded / art['tiles']['file']).read_bytes()
            self.blocks = (decoded / art['blocks']['file']).read_bytes()
            self.chunks = (decoded / art['chunks']['file']).read_bytes()
        else:
            art = self.data['art']
            tile_bytes = b''.join(lib.decompress(src) for src in art['tiles']['sources'])
            self.blocks = b''.join(lib.decompress(src) for src in art['blocks']['sources'])
            self.chunks = b''.join(lib.decompress(src) for src in art['chunks']['sources'])
        # seed AniPLC frame 0 and BG1/BG2 phase 0 so frame 0 matches Genesis post-init VRAM
        self.base_tiles = list(lib.tile_pixels(tile_bytes))
        for spec in self.bg_specs:
            vram = spec['vramTile']
            self.base_tiles[vram:vram + spec['tiles']] = _bg_bank_tiles(spec, 0)
        self.bank_sources = [lib.tile_pixels(lib.source(bank['source'])) for bank in self.banks]
        for index, bank in enumerate(self.banks):
            off = bank['offsets'][0]
            vram, count = bank['vramTile'], bank['tiles']
            self.base_tiles[vram:vram + count] = self.bank_sources[index][off:off + count]
        self._tile_cache = {}
        self._chunk_cache = {}
        self._reads = {}
        self._bank_tiles = [range(b['vramTile'], b['vramTile'] + b['tiles']) for b in self.banks]
        # AniPLC_MHZ tile ranges must stay disjoint so multi-bank cells never overlap on the same pixel
        seen = set()
        for span in self._bank_tiles:
            if seen.intersection(span):
                raise ValueError('AniPLC_MHZ tile banks overlap in VRAM')
            seen.update(span)

    def words(self, chunk):
        return struct.unpack('>64H', self.chunks[chunk * 128:chunk * 128 + 128])

    def banks_read(self, chunk):
        if chunk not in self._reads:
            tids = {tw & 0x7FF for block in self.words(chunk)
                    for tw in struct.unpack('>4H', self.blocks[(block & 0x3FF) * 8:(block & 0x3FF) * 8 + 8])}
            self._reads[chunk] = [i for i, span in enumerate(self._bank_tiles) if any(t in span for t in tids)]
        return self._reads[chunk]

    def tiles_for(self, bank_index, offset):
        key = (bank_index, offset)
        if key not in self._tile_cache:
            tiles = list(self.base_tiles)
            bank = self.banks[bank_index]
            vram, count = bank['vramTile'], bank['tiles']
            tiles[vram:vram + count] = self.bank_sources[bank_index][offset:offset + count]
            self._tile_cache[key] = tiles
        return self._tile_cache[key]

    def chunk_base(self, chunk):
        key = (None, chunk)
        if key not in self._chunk_cache:
            self._chunk_cache[key] = _render_chunk(self.base_tiles, self.blocks, self.words(chunk))
        return self._chunk_cache[key]

    def chunk_bank(self, chunk, bank_index, offset):
        if offset == self.banks[bank_index]['offsets'][0]:
            return self.chunk_base(chunk)
        key = (bank_index, offset, chunk)
        if key not in self._chunk_cache:
            self._chunk_cache[key] = _render_chunk(self.tiles_for(bank_index, offset), self.blocks, self.words(chunk))
        return self._chunk_cache[key]

    def chunk_at_offsets(self, chunk, chosen):
        """Render a chunk with an arbitrary combination of per-bank offsets, used to verify multi-bank patches."""
        tiles = list(self.base_tiles)
        for index, offset in chosen.items():
            bank = self.banks[index]
            vram, count = bank['vramTile'], bank['tiles']
            tiles[vram:vram + count] = self.bank_sources[index][offset:offset + count]
        return _render_chunk(tiles, self.blocks, self.words(chunk))


class _CellEmitter:
    """Emit cropped 32x32 terrain cells deduplicated by visible colours across variants."""

    def __init__(self, act, prefix, palettes):
        self.act = act
        self.prefix = prefix
        self.palettes = palettes
        self.names = {}
        self.records = {}
        self.decoded = {}

    def costume(self, pixels, box, label):
        palette = self.palettes[label]
        cut = lib.crop(pixels, 32, box)
        colours = tuple(palette[3 * i:3 * i + 3] for i in sorted(set(cut)) if i)
        key = (cut, box, colours)
        if key not in self.names:
            left, top, right, bottom = box
            name = f'{self.prefix}cell-{len(self.names):04d}'
            rec = lib.emit('terrain', name, right - left, bottom - top, cut, palette,
                           {'x': 16 - left, 'y': 16 - top}, role='cell', wet=False, act=self.act,
                           crop={'left': left, 'top': top})
            self.names[key] = name
            self.records[name] = rec
            lib.PASS_STATS['cellRecords'] += 1
        return self.names[key]

    def cell_pixels(self, name):
        if name not in self.decoded:
            rec = self.records[name]
            left, top, width = rec['crop']['left'], rec['crop']['top'], rec['width']
            px = lib.indexed_pixels(rec)
            buf = bytearray(1024)
            for y in range(rec['height']):
                buf[(top + y) * 32 + left:(top + y) * 32 + left + width] = px[y * width:(y + 1) * width]
            self.decoded[name] = bytes(buf)
        return self.decoded[name]

    def _visible_rgb(self, pixels, palette):
        return bytes(palette[3 * v + ch] if v else 0 for v in pixels for ch in range(3))

    def emit_anim(self, frames, order, durations, bank_name, label):
        union = bytes(map(max, zip(*frames))) if len(frames) > 1 else frames[0]
        box = lib.crop_box(union, 32, 32)
        if box is None:
            return None
        distinct = [self.costume(frame, box, label) for frame in frames]
        ordered = [distinct[k] for k in order]
        if len(set(ordered)) == 1:
            return ordered[0]
        lib.PASS_STATS['animatedCells'] += 1
        return {
            'bank': bank_name,
            'animation': {'periodTicks': sum(durations), 'frames': ordered, 'durationsTicks': list(durations)},
        }

    def emit_cell(self, first, bank_frames, banks, label):
        palette = self.palettes[label]
        first_rgb = self._visible_rgb(first, palette)
        varying = [i for i, frames in enumerate(bank_frames)
                   if any(self._visible_rgb(f, palette) != first_rgb for f in frames)]
        if not varying:
            box = lib.crop_box(first, 32, 32)
            return None if box is None else self.costume(first, box, label)
        if len(varying) == 1:
            bi = varying[0]
            return self.emit_anim(bank_frames[bi], banks[bi]['order'], banks[bi]['durations'],
                                  banks[bi]['bank'], label)
        # disjoint tile ranges guarantee every bank changes a disjoint pixel mask inside the 32x32 cell
        masks = {bi: bytes(int(any(frame[p] != first[p] for frame in bank_frames[bi])) for p in range(1024))
                 for bi in varying}
        covered = bytearray(1024)
        for mask in masks.values():
            for p, m in enumerate(mask):
                if m and covered[p]:
                    raise ValueError('Overlapping AniPLC_MHZ bank masks inside a terrain cell')
                covered[p] |= m
        base_img = bytes(v if not m else 0 for v, m in zip(first, covered))
        base_box = lib.crop_box(base_img, 32, 32)
        base = None if base_box is None else self.costume(base_img, base_box, label)
        patches = []
        for bi in varying:
            mask = masks[bi]
            cut_frames = [bytes(v if m else 0 for v, m in zip(frame, mask)) for frame in bank_frames[bi]]
            patch = self.emit_anim(cut_frames, banks[bi]['order'], banks[bi]['durations'], banks[bi]['bank'], label)
            if patch is None or isinstance(patch, str):
                raise ValueError(f"Expected visible multi-frame patch for {banks[bi]['bank']} ({label})")
            patches.append(patch)
        if base is None and len(patches) == 1:
            return patches[0]
        lib.PASS_STATS['patchedCells'] += 1
        return {'base': base, 'patches': patches}


def _bank_timelines(art, chunk_id, priority):
    """Build per-bank distinct 128x128 passes and play order for only the banks this chunk reads."""
    used = art.banks_read(chunk_id)
    specs, passes = [], []
    for index in used:
        bank = art.banks[index]
        offsets = bank['offsets']
        distinct = list(dict.fromkeys(offsets))
        order = [distinct.index(off) for off in offsets]
        specs.append({'index': index, 'bank': bank['bank'], 'distinct': distinct, 'order': order,
                      'durations': bank['durations']})
        passes.append([art.chunk_bank(chunk_id, index, off)[priority] for off in distinct])
    return specs, passes


def _compose_entry(emitter, entry, bank_pos):
    if entry is None:
        return bytes(1024)
    if isinstance(entry, str):
        return emitter.cell_pixels(entry)
    if 'patches' in entry:
        buf = bytearray(emitter.cell_pixels(entry['base']) if entry['base'] else bytes(1024))
        for patch in entry['patches']:
            px = emitter.cell_pixels(patch['animation']['frames'][bank_pos[patch['bank']]])
            for i, v in enumerate(px):
                if v:
                    buf[i] = v
        return bytes(buf)
    return emitter.cell_pixels(entry['animation']['frames'][bank_pos[entry['bank']]])


def _verify_chunk_pass(emitter, art, source_chunk, priority, row, specs):
    """Prove the emitted 16 cells reconstruct the rendered chunk across every single-bank and multi-bank sample."""
    samples = [{}]
    for spec in specs:
        for order_pos, off in enumerate(spec['offsets_at_pos']):
            samples.append({spec['bank']: (spec['index'], order_pos, off)})
    if len(specs) > 1:
        # also prove simultaneous non-zero frames across all active banks of this chunk
        combo = {}
        for spec in specs:
            order_pos = min(1, len(spec['offsets_at_pos']) - 1)
            combo[spec['bank']] = (spec['index'], order_pos, spec['offsets_at_pos'][order_pos])
        samples.append(combo)
    for sample in samples:
        chosen = {spec['index']: spec['offsets_at_pos'][0] for spec in specs}
        bank_pos = {spec['bank']: 0 for spec in specs}
        for name, (bidx, pos, off) in sample.items():
            chosen[bidx] = off
            bank_pos[name] = pos
        expected = art.chunk_at_offsets(source_chunk, chosen)[priority]
        actual = bytearray(16384)
        for n, entry in enumerate(row):
            if entry is None:
                continue
            cell = _compose_entry(emitter, entry, bank_pos)
            cx, cy = (n % 4) * 32, (n // 4) * 32
            for dy in range(32):
                actual[(cy + dy) * 128 + cx:(cy + dy) * 128 + cx + 32] = cell[dy * 32:(dy + 1) * 32]
        if bytes(actual) != expected:
            raise AssertionError(f'Mushroom Hill cell proof failed: chunk {source_chunk} prio {priority}')


def _emit_chunk_set(emitter, table, art, chunk_pairs, variants):
    """Emit terrain cells for (table_chunk_id, source_chunk_id) pairs into table['chunks']."""
    for table_id, source_id in chunk_pairs:
        for priority, pass_label in enumerate(('low', 'high')):
            frame0 = art.chunk_base(source_id)[priority]
            specs, bank_passes = _bank_timelines(art, source_id, priority)
            for spec in specs:
                spec['offsets_at_pos'] = [spec['distinct'][k] for k in spec['order']]
            if not any(frame0) and not any(any(img) for imgs in bank_passes for img in imgs):
                continue
            cell_first = [lib.cell_of(frame0, n) for n in range(16)]
            cell_banks = [[[lib.cell_of(img, n) for img in imgs] for imgs in bank_passes] for n in range(16)]
            pass_rows = table['chunks'].setdefault(str(table_id), {}).setdefault(pass_label, {})
            lib.PASS_STATS['cellPasses'] += 1
            for label in variants:
                row = [emitter.emit_cell(cell_first[n], cell_banks[n], specs, label) for n in range(16)]
                if any(row):
                    pass_rows[label] = row
                    lib.PASS_STATS['cells'] += sum(cell is not None for cell in row)
                    if label == variants[0]:
                        _verify_chunk_pass(emitter, art, source_id, priority, row, specs)


def _custom_chunk_range():
    loads = level(2)['artSets']['custom']['loads']
    entry = next(item for item in loads if item['kind'] == 'chunks')
    return entry['offset'], entry['offset'] + entry['count']


def prepare_terrain(act, palettes):
    """Emit all foreground terrain cells for act 1 or act 2 (including act 2's custom late-arena chunks)."""
    plane = layout(act)['foreground']
    prefix = '' if act == 1 else 'm2-'
    variants = ['dry'] if act == 1 else list(ACT2_SEASONS)
    emitter = _CellEmitter(act, prefix, palettes)
    table = lib.cell_table(act, variants=variants)
    normal_art = _ChunkArt(act, custom=False)
    normal_chunks = {n for row in plane['rows'] for n in row}
    custom_pairs = []
    if act == 2:
        cus_lo, cus_hi = _custom_chunk_range()
        custom_fg = layout(2, 'art/custom/layout.json')['foreground']['rows']
        # include primary chunks only placed in MHZ_Custom_Layout (0x3c, 0x3d, 0x3e) in normal chunks
        normal_chunks |= {n for row in custom_fg for n in row if n < cus_lo}
        custom_used = sorted({n for row in custom_fg for n in row if cus_lo <= n < cus_hi})
        custom_pairs = [(CUSTOM_CHUNK_BASE + (n - cus_lo), n) for n in custom_used]
    _emit_chunk_set(emitter, table, normal_art, [(c, c) for c in sorted(normal_chunks)], variants)
    if custom_pairs:
        custom_art = _ChunkArt(2, custom=True)
        _emit_chunk_set(emitter, table, custom_art, custom_pairs, variants)
    section = lib.CATALOG if act == 1 else lib.CATALOG['act2']
    section['animations']['terrain'] = {
        'source': 'sonic3k.asm:AnimateTiles_MHZ / AniPLC_MHZ',
        'note': 'each chunk pass is 16 cells in cellTable; AniPLC_MHZ has four disjoint tile banks clocked by '
                'stage_ticks mod periodTicks; act 2 variants follow mhz_season (green, autumn, gold) and custom '
                'late-arena chunks ($45-$57) sit at synthetic ids 256-274',
        'banks': [{
            'bank': bank['bank'], 'source': bank['source'], 'tileStart': bank['vramTile'],
            'tileCount': bank['tiles'], 'tileOffsets': bank['offsets'],
            'durationsTicks': bank['durations'], 'periodTicks': bank['period'],
        } for bank in normal_art.banks],
        **({'customChunkBase': CUSTOM_CHUNK_BASE, 'customChunkRange': list(_custom_chunk_range())} if act == 2 else {}),
    }
    return normal_art


def _render_bg_plane(art, rows, p1, p2):
    """Render the 512x768 background plane with ArtUnc_AniMHZ__BG at phase p1 and BG2 at phase p2."""
    tiles = list(art.base_tiles)
    bg1_spec, bg2_spec = art.bg_specs
    tiles[bg1_spec['vramTile']:bg1_spec['vramTile'] + bg1_spec['tiles']] = _bg_bank_tiles(bg1_spec, p1)
    tiles[bg2_spec['vramTile']:bg2_spec['vramTile'] + bg2_spec['tiles']] = _bg_bank_tiles(bg2_spec, p2)
    ids = {n for row in rows for n in row}
    chunks = {n: _render_chunk(tiles, art.blocks, art.words(n)) for n in ids}
    width, height = len(rows[0]) * 128, len(rows) * 128
    buf = bytearray(width * height)
    for cy, row in enumerate(rows):
        for cx, cid in enumerate(row):
            low, high = chunks[cid]
            merged = bytes(h or lo for lo, h in zip(low, high, strict=True))
            for y in range(128):
                at = (cy * 128 + y) * width + cx * 128
                buf[at:at + 128] = merged[y * 128:y * 128 + 128]
    return width, height, bytes(buf)


def prepare_background(act, art, palettes):
    """Cut the 512x768 background plane into strips with camera-keyed BG1 (32 phases) and BG2 (64 phases)."""
    bg = layout(act)['background']
    rows = bg['rows']
    width, height, base_plane = _render_bg_plane(art, rows, 0, 0)
    if width != STRIP_WIDTH or height != 768:
        raise ValueError(f'Unexpected Mushroom Hill background dimensions {width}x{height}')
    bg1_planes = [base_plane if p == 0 else _render_bg_plane(art, rows, p, 0)[2] for p in range(32)]
    bg2_planes = [base_plane if p == 0 else _render_bg_plane(art, rows, 0, p)[2] for p in range(64)]
    variants = ['dry'] if act == 1 else list(ACT2_SEASONS)
    prefix = '' if act == 1 else 'm2-'
    emitted = {}

    def emit_strip(pixels, height_rows, label):
        palette = palettes[label]
        colours = tuple(palette[3 * i:3 * i + 3] for i in sorted(set(pixels)))
        key = (pixels, height_rows, colours)
        if key not in emitted:
            name = f'{prefix}bg-{len(emitted):03d}'
            lib.emit('background', name, STRIP_WIDTH, height_rows, pixels, palette, {'x': 0, 'y': 0},
                     act=act, wet=False, layer='strip', transparent=False)
            emitted[key] = name
        return emitted[key]

    pieces = []
    for top, band_height, kind in BG_BANDS:
        sources = {'static': [base_plane], 'bg1': bg1_planes, 'bg2': bg2_planes}[kind]
        slices = [plane[top * width:(top + band_height) * width] for plane in sources]
        art_map = {label: [emit_strip(px, band_height, label) for px in slices] for label in variants}
        pieces.append({'top': top, 'height': band_height, 'phaseKind': kind, 'art': art_map})
    section = lib.CATALOG if act == 1 else lib.CATALOG['act2']
    section['backgroundBands'] = {
        'source': 'sonic3k.asm:MHZ_Deform / sub_554B8 / AnimateTiles_MHZ / PlainDeformation',
        'planeWidth': width, 'planeHeight': height, 'stripWidth': STRIP_WIDTH,
        'variants': variants, 'pieces': pieces,
        'note': 'static pieces hold 1 costume per season, bg1 holds 32 phases for ArtUnc_AniMHZ__BG ($1B8), '
                'bg2 holds 64 phases for ArtUnc_AniMHZ__BG2 ($1D5)',
    }
    return width, height, base_plane


def prepare_pollen(act, palettes):
    """Emit pollen and falling autumn/gold leaves sprites from ArtNem_MHZMisc into the background section."""
    art = lib.decompress(MISC_ART)
    small_frames, _ = lib.mapping_frames(POLLEN_MAPPING)
    big_frames, _ = lib.mapping_frames(BIG_LEAVES_MAPPING)
    prefix = 'mhz' if act == 1 else 'm2'

    def emit_set(tag, mapping_path, frames, offset, palette_label):
        names = []
        for index, pieces in enumerate(frames):
            w, h, pixels, pivot = lib.render_mapping(art[offset * 32:], pieces, POLLEN_LINE)
            name = f'{prefix}-{tag}-{index}'
            lib.emit('background', name, w, h, pixels, palettes[palette_label], pivot,
                     act=act, wet=False, layer='pollen', sourceArt=MISC_ART, sourceMapping=mapping_path,
                     artTileOffset=offset, sourceFrame=index, sourceRoutine='sonic3k.asm:Obj_MHZ_Pollen')
            names.append(name)
        return names

    section = lib.CATALOG if act == 1 else lib.CATALOG['act2']
    if act == 1:
        section['pollenArt'] = {
            'pollen': emit_set('pollen', POLLEN_MAPPING, small_frames, POLLEN_OFFSET, 'dry'),
        }
    else:
        section['pollenArt'] = {
            'pollen': emit_set('pollen', POLLEN_MAPPING, small_frames, POLLEN_OFFSET, 'green'),
            'smallAutumn': emit_set('leaf-small-autumn', POLLEN_MAPPING, small_frames, LEAVES_OFFSET, 'autumn'),
            'smallGold': emit_set('leaf-small-gold', POLLEN_MAPPING, small_frames, LEAVES_OFFSET, 'gold'),
            'bigAutumn': emit_set('leaf-big-autumn', BIG_LEAVES_MAPPING, big_frames, LEAVES_OFFSET, 'autumn'),
            'bigGold': emit_set('leaf-big-gold', BIG_LEAVES_MAPPING, big_frames, LEAVES_OFFSET, 'gold'),
        }


def shot_background(act, width, height, plane):
    """Sample Mushroom Hill's background plane at a still camera top-left using MHZ_Deform."""
    del act

    def colour(x, y, left, top):
        bg_x = (left * 3) // 8
        bg_y = (top * 5) // 32 + 0x76
        by = min(max(bg_y + y, 0), height - 1)
        bx = (bg_x + x) % width
        return plane[by * width + bx]

    return colour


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


def prepare(pals):
    """Prepare both acts' terrain cells, parallax background strips, pollen art and menu shots."""
    del pals
    palettes = _season_palettes()
    for act in (1, 2):
        art = prepare_terrain(act, palettes)
        width, height, plane = prepare_background(act, art, palettes)
        prepare_pollen(act, palettes)
        # MHZ2_ScreenInit starts act 2 at (336, 1964) in green (Pal_MHZ1 lines 3-4)
        shot_pal = palettes['dry'] if act == 1 else palettes['green']
        menu_shot(act, art, shot_background(act, width, height, plane), shot_pal)
