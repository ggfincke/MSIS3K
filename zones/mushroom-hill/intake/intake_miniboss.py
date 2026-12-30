# zones/mushroom-hill/intake/intake_miniboss.py
# decode hey-ho, its tree, logs, jets, leaves, boss explosions, end sign and tables

import re
import struct

import s3k_assets as lib

MODULE = 'zones/mushroom-hill/intake/intake_miniboss.py'
LEVEL = lib.read_original(MODULE, 'LEVEL', str)
COMMON = lib.read_original(MODULE, 'COMMON', str)
SFX = lib.read_original(MODULE, 'SFX', list)
TRANSFORMATIONS = lib.read_original(MODULE, 'TRANSFORMATIONS', list)

BOSS_PALETTE = f'{LEVEL}/Palettes/Miniboss.bin'
LEVEL_PALETTE = f'{LEVEL}/Palettes/1.bin'
BODY, JET, HEAD = 'mhz-miniboss', 'mhz-miniboss-jet', 'mhz-miniboss-head'
TREE, LOG, LEAF = 'mhz-miniboss-tree', 'mhz-miniboss-log', 'mhz-miniboss-leaf'
BODY_FLASH_OFFSET, HEAD_FLASH_OFFSET = 22, 5
POLISH = {}


def _signed_byte(value):
    return value - 256 if value >= 128 else value


def _asm_bytes(source, label, count=None):
    data = []
    for line in source.split('\n' + label + ':', 1)[1].splitlines()[1:]:
        match = re.match(r'\s*dc\.b\s+([^;]+)', line)
        if not match:
            stripped = line.strip()
            if not stripped or stripped.startswith(';'):
                continue
            break
        for token in match[1].split(','):
            text = token.strip()
            if '-' in text and not text.startswith('-'):
                # $F8 relative jump operand resolved directly by caller when needed
                data.append(0)
            else:
                data.append(lib.asm_number(text) & 0xFF)
    if count is not None and len(data) != count:
        raise ValueError(f'{label} has {len(data)} bytes, expected {count}')
    return data


def _asm_words(source, label, count):
    data = []
    for line in source.split('\n' + label + ':', 1)[1].splitlines()[1:]:
        match = re.match(r'\s*dc\.w\s+([^;]+)', line)
        if not match:
            stripped = line.strip()
            if not stripped or stripped.startswith(';'):
                continue
            break
        data.extend(lib.asm_number(token) & 0xFFFF for token in match[1].split(','))
    if len(data) != count:
        raise ValueError(f'{label} has {len(data)} words, expected {count}')
    return data


def _expand_loop(raw, *, base=0):
    """Expand a $FC-looping Animate_RawMultiDelay script starting from the first advance at offset 2."""
    frames = []
    af, timer = 0, 0
    for _ in range(512):
        timer -= 1
        if timer < 0:
            af += 2
            nxt = raw[af]
            if nxt == 0xFC:
                af = 0
                nxt = raw[0]
            frame, timer = nxt - base, raw[af + 1]
        frames.append(frame)
        if af == 0 and timer == 0:
            return frames
    raise ValueError('Looping multi-delay script did not close')


def _expand_callback(raw):
    """Expand a $F4-terminated Animate_RawMultiDelay script with per-tick frames and advance events."""
    frames, advance_af, advance_frame = [], [], []
    af, timer, frame = 0, 0, raw[0]
    for _ in range(1024):
        timer -= 1
        if timer < 0:
            af += 2
            nxt = raw[af]
            if nxt == 0xF4:
                return frames, advance_af, advance_frame
            frame, timer = nxt, raw[af + 1]
            advance_af.append(af)
            advance_frame.append(frame)
        else:
            advance_af.append(-1)
            advance_frame.append(-1)
        frames.append(frame)
    raise ValueError('Callback multi-delay script never terminated')


def _expand_jump_hold(raw):
    """Expand byte_75EF3 up to its $F8 jump into the held final frame."""
    frames = []
    af, timer, frame = 0, 0, raw[0]
    for _ in range(256):
        timer -= 1
        if timer < 0:
            af += 2
            nxt = raw[af]
            if nxt == 0xF8:
                return frames
            frame, timer = nxt, raw[af + 1]
        frames.append(frame)
    raise ValueError('Jump-hold multi-delay script never jumped')


def _miniboss_data(source):
    """Decode Obj_MHZMiniboss animation, jet, log, leaf and explosion tables from sonic3k.asm."""
    idle_frames = _expand_loop(_asm_bytes(source, 'byte_75EAE'))
    chop_frames, chop_af, _ = _expand_callback(_asm_bytes(source, 'byte_75EBB'))
    chop_tick = chop_af.index(0x0A) + 1
    stuck_frames, stuck_af, stuck_adv = _expand_callback(_asm_bytes(source, 'byte_75ED0'))
    stuck_shift_tick = stuck_af.index(0x0C) + 1
    stuck_sfx = [1 if frame == 0x12 else 0 for frame in stuck_adv]
    tumble_frames = _expand_jump_hold(_asm_bytes(source, 'byte_75EF3'))
    recoil_frames, _, _ = _expand_callback(_asm_bytes(source, 'byte_75F02'))
    head_frames = _expand_loop(_asm_bytes(source, 'byte_75F1C'), base=0x18)
    blast_frames, _, _ = _expand_callback(_asm_bytes(source, 'AniRaw_BossExplosion'))

    jet_raw = [_signed_byte(b) for b in _asm_bytes(source, 'byte_75CF8', 88)]
    jet_frame = [b - 0x16 for b in _asm_bytes(source, 'RawAni_75CB6', 22)]
    jet_front = [1 if word == 0x180 else 0 for word in _asm_words(source, 'word_75CCC', 22)]
    log_dy = [_signed_byte(b) for b in _asm_bytes(source, 'byte_75B2E', 6)]
    leaf_vx = _asm_words(source, 'word_75C4A', 32)[:16]

    return {
        'idleFrames': idle_frames,
        'chopFrames': chop_frames,
        'chopTick': chop_tick,
        'stuckFrames': stuck_frames,
        'stuckShiftTick': stuck_shift_tick,
        'stuckSfx': stuck_sfx,
        'tumbleFrames': tumble_frames,
        'recoilFrames': recoil_frames,
        'headFrames': head_frames,
        'blastFrames': blast_frames,
        'jet0Dx': [jet_raw[i * 4] for i in range(22)],
        'jet0Dy': [jet_raw[i * 4 + 1] for i in range(22)],
        'jet1Dx': [jet_raw[i * 4 + 2] for i in range(22)],
        'jet1Dy': [jet_raw[i * 4 + 3] for i in range(22)],
        'jetFrame': jet_frame,
        'jetFront': jet_front,
        'logDy': log_dy,
        'leafVx': leaf_vx,
    }


def _flash_palette(source, arena):
    """Apply word_75E02 / word_75E0A flash colours onto palette line 1."""
    words = _asm_words(source, 'word_75E0A', 8)
    normal_words, flash_words = words[:4], words[4:]
    # word_75E02 targets Normal_palette_line_2+$0E, +$16, +$1A, +$1C -> line 1 indices 7, 11, 13, 14
    offsets_text = source.split('\nword_75E02:', 1)[1].splitlines()[1]
    indices = [lib.asm_number(part.split('+', 1)[1]) // 2 for part in offsets_text.split('dc.w', 1)[1].split(',')]
    flash = bytearray(arena)
    for index, normal_word, flash_word in zip(indices, normal_words, flash_words, strict=True):
        expected = lib.genesis_rgb(struct.pack('>H', normal_word))
        slot = 48 + index * 3
        if bytes(arena[slot:slot + 3]) != expected:
            raise ValueError(f'Pal_MHZMiniboss index {index} does not match word_75E0A normal colour')
        flash[slot:slot + 3] = lib.genesis_rgb(struct.pack('>H', flash_word))
    return bytes(flash)


def _emit(rendered, palette, meta):
    width, height, pixels, pivot = rendered
    assert any(pixels), (meta['kind'], meta['frame'])
    name = f"{meta['kind']}-{meta['frame']}"
    lib.emit('objects', name, width, height, pixels, palette, pivot, **meta)


def _boss_and_parts(source, palette, data):
    arena = bytearray(palette)
    arena[48:96] = lib.genesis_rgb(lib.source(BOSS_PALETTE))
    arena_bytes = bytes(arena)
    flash_bytes = _flash_palette(source, arena_bytes)

    art_path = f'{LEVEL}/KosinskiM Art/Miniboss.kosm'
    map_path = f'{LEVEL}/Misc Object Data/Map - Miniboss.asm'
    art = lib.decompress(art_path)
    frames, _ = lib.mapping_frames(map_path)

    for frame in range(22):
        rendered = lib.render_mapping(art, frames[frame], 1)
        extra = {'minibossData': data} if frame == 0 else {}
        meta = dict(kind=BODY, frame=frame, wet=False, sourceArt=art_path, sourceMapping=map_path,
                    sourceFrame=frame, sourcePalette=BOSS_PALETTE,
                    sourceRoutine='sonic3k.asm:ObjDat_MHZMiniboss', **extra)
        _emit(rendered, arena_bytes, meta)
        flash_meta = {k: v for k, v in meta.items() if k != 'minibossData'}
        _emit(rendered, flash_bytes, {**flash_meta, 'frame': frame + BODY_FLASH_OFFSET,
                                      'paletteRoutine': 'sub_75D80 / sub_75DF4'})

    for out_frame, src_frame in enumerate((0x16, 0x17)):
        rendered = lib.render_mapping(art, frames[src_frame], 0)
        meta = dict(kind=JET, frame=out_frame, wet=False, sourceArt=art_path, sourceMapping=map_path,
                    sourceFrame=src_frame, sourcePalette=LEVEL_PALETTE,
                    sourceRoutine='sonic3k.asm:word_75E5E')
        _emit(rendered, palette, meta)

    for out_frame, src_frame in enumerate(range(0x18, 0x1D)):
        rendered = lib.render_mapping(art, frames[src_frame], 1)
        meta = dict(kind=HEAD, frame=out_frame, wet=False, sourceArt=art_path, sourceMapping=map_path,
                    sourceFrame=src_frame, sourcePalette=BOSS_PALETTE,
                    sourceRoutine='sonic3k.asm:loc_7585A / word_75E7E')
        _emit(rendered, arena_bytes, meta)
        _emit(rendered, flash_bytes, {**meta, 'frame': out_frame + HEAD_FLASH_OFFSET,
                                      'paletteRoutine': 'sub_75D80 / sub_75DF4'})


def _tree_logs_leaves(palette):
    # ObjDat_MHZMinibossTree reads level primary tiles from tile $001 on palette line 3 (frames 1..5 non-empty)
    prim_path = f'{LEVEL}/Tiles/Primary.kosm'
    tree_map = f'{LEVEL}/Misc Object Data/Map - Miniboss Tree.asm'
    prim_art = lib.decompress(prim_path)
    tree_frames, _ = lib.mapping_frames(tree_map)
    for out_frame, src_frame in enumerate(range(1, 6)):
        rendered = lib.render_mapping(prim_art[32:], tree_frames[src_frame], 3)
        meta = dict(kind=TREE, frame=out_frame, wet=False, sourceArt=prim_path, sourceMapping=tree_map,
                    artTileOffset=1, sourceFrame=src_frame, sourcePalette=LEVEL_PALETTE,
                    sourceRoutine='sonic3k.asm:ObjDat_MHZMinibossTree')
        _emit(rendered, palette, meta)

    log_art_path = f'{LEVEL}/KosinskiM Art/Miniboss Log.kosm'
    log_map = f'{LEVEL}/Misc Object Data/Map - Miniboss Log.asm'
    log_art = lib.decompress(log_art_path)
    log_frames, _ = lib.mapping_frames(log_map)
    for frame, pieces in enumerate(log_frames):
        rendered = lib.render_mapping(log_art, pieces, 3)
        meta = dict(kind=LOG, frame=frame, wet=False, sourceArt=log_art_path, sourceMapping=log_map,
                    sourceFrame=frame, sourcePalette=LEVEL_PALETTE,
                    sourceRoutine='sonic3k.asm:ObjDat3_75E72')
        _emit(rendered, palette, meta)

    misc_path = f'{LEVEL}/Nemesis Art/Misc Art.nem'
    leaf_map = f'{LEVEL}/Misc Object Data/Map - Act 2 Knuckles Leaves.asm'
    misc_art = lib.decompress(misc_path)
    leaf_frames, _ = lib.mapping_frames(leaf_map)
    rendered = lib.render_mapping(misc_art[0x21 * 32:], leaf_frames[0], 3)
    meta = dict(kind=LEAF, frame=0, wet=False, sourceArt=misc_path, sourceMapping=leaf_map,
                artTileOffset=0x21, sourceFrame=0, sourcePalette=LEVEL_PALETTE,
                sourceRoutine='sonic3k.asm:loc_759FC / ObjDat3_6646E')
    _emit(rendered, palette, meta)


def _sign_and_explosions(palette):
    existing = {record['name'] for record in lib.CATALOG['objects']}
    folder = f'{COMMON}/Signpost'
    art_path = f'{folder}/End Signs.unc'
    map_path = f'{folder}/Map - End Signs.asm'
    dplc_path = f'{folder}/DPLC - End Signs.asm'
    art = lib.source(art_path)
    mappings, _ = lib.mapping_frames(map_path)
    loads = lib.dplc_frames(dplc_path, object_format=True)
    for index, (pieces, load) in enumerate(zip(mappings, loads, strict=True)):
        if f'signpost-{index}' in existing:
            continue
        loaded = lib.dplc_art(art, load, object_format=True)
        meta = dict(kind='signpost', frame=index, wet=False, sourceFrame=index, sourceArt=art_path,
                    sourceMapping=map_path, sourceDplc=dplc_path, sourceRoutine='sonic3k.asm:ObjSlot_EndSigns')
        _emit(lib.render_mapping(loaded, pieces, 0), palette, meta)

    for kind, sub, art_name, map_name, routine in (
        ('signpost-stub', 'Signpost', 'Stub', 'Signpost Stub', 'ObjDat_SignpostStub'),
        ('boss-explosion', 'Boss Explosion', 'Boss Explosion', 'Boss Explosion', 'ObjDat_BossExplosion2'),
    ):
        a_path = f'{COMMON}/{sub}/{art_name}.nem'
        m_path = f'{COMMON}/{sub}/Map - {map_name}.asm'
        a_bytes = lib.decompress(a_path)
        m_frames, _ = lib.mapping_frames(m_path)
        for index, pieces in enumerate(m_frames):
            if f'{kind}-{index}' in existing:
                continue
            meta = dict(kind=kind, frame=index, wet=False, sourceFrame=index, sourceArt=a_path,
                        sourceMapping=m_path, sourceRoutine='sonic3k.asm:' + routine)
            _emit(lib.render_mapping(a_bytes, pieces, 0), palette, meta)


def _emit_sounds():
    existing = {record['name'] for record in lib.CATALOG['sounds']}
    for ident, name, symbol in SFX:
        if name in existing:
            continue
        path = lib.SFX / f'S3K_{ident}.wav'
        lib.CATALOG['sounds'].append(lib.sound_record(name, path, path, {'soundTestId': ident, 'sourceSymbol': symbol}))
        existing.add(name)


def prepare(pals):
    """Emit Hey-Ho, its arena tree, logs, jets, leaves, end sign, boss explosions and SFX."""
    source = lib.source('sonic3k.asm').decode()
    data = _miniboss_data(source)
    palette = pals[0]
    _emit_sounds()
    _boss_and_parts(source, palette, data)
    _tree_logs_leaves(palette)
    _sign_and_explosions(palette)
