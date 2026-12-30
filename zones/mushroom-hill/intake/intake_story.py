# zones/mushroom-hill/intake/intake_story.py
# decode mushroom hill's opening temporary tails, both switch scenes, leaves and cutscene audio

import re

import s3k_assets as lib

MODULE = 'zones/mushroom-hill/intake/intake_story.py'
LEVEL = lib.read_original(MODULE, 'LEVEL', str)
CUTSCENE = lib.read_original(MODULE, 'CUTSCENE', str)
BUTTON = lib.read_original(MODULE, 'BUTTON', str)
TAILS = lib.read_original(MODULE, 'TAILS', str)
KNUX_MAIN_PAL = lib.read_original(MODULE, 'KNUX_MAIN_PAL', str)
A1_KNUX_FRAMES = lib.read_original(MODULE, 'A1_KNUX_FRAMES', tuple)
TAILS_FRAMES = lib.read_original(MODULE, 'TAILS_FRAMES', tuple)
STORY_SFX = lib.read_original(MODULE, 'STORY_SFX', tuple)
TRANSFORMATIONS = lib.read_original(MODULE, 'TRANSFORMATIONS', list)
POLISH = {}

KNUX_PAL = f'{CUTSCENE}/Pal.bin'
MISC_ART = f'{LEVEL}/Nemesis Art/Misc Art.nem'


def _read_asm_bytes(source, label):
    """Read consecutive dc.b operand bytes starting at label until the next label or directive."""
    section = source.split('\n' + label + ':', 1)[1]
    data = []
    for line in section.splitlines()[1:]:
        match = re.match(r'\s*dc\.b\s+([^;]+)', line)
        if not match:
            break
        data.extend(lib.asm_number(token) & 0xFF for token in match[1].split(','))
    return data


def _expand_multi_delay(script, initial):
    """Expand Animate_RawNoSSTMultiDelay into 1-based tick frames and pre-advance anim_frame offsets."""
    frames, steps = [], []
    af, timer, frame = 0, 0, initial
    for _ in range(1024):
        timer -= 1
        if timer < 0:
            af += 2
            nxt = script[af]
            if nxt == 0xF4:
                return {'frames': frames, 'steps': steps, 'end': len(frames)}
            frame, timer = nxt, script[af + 1]
        frames.append(frame)
        steps.append(af)
    raise ValueError('Multi-delay story animation never terminated')


def _story_data():
    """Extract the cutscene raw animation scripts from sonic3k.asm for runtime playback."""
    source = lib.source('sonic3k.asm').decode()
    jump_raw = _read_asm_bytes(source, 'byte_666AF')
    peer_raw = _read_asm_bytes(source, 'byte_666E1')
    press_raw = _read_asm_bytes(source, 'byte_666F6')
    # byte_666AF: delay 1, 8 frames, $FC loop
    jump_frames = jump_raw[1:jump_raw.index(0xFC)]
    return {
        'jumpFrames': jump_frames,
        'peer': _expand_multi_delay(peer_raw, 4),
        'press': _expand_multi_delay(press_raw, 3),
    }


def _palette_with_line(base_palette, line_index, rgb_bytes):
    colours = bytearray(base_palette)
    start = line_index * 48
    colours[start:start + 48] = rgb_bytes
    return (bytes(colours),)


def _emit_act1(pals, knux_pals, misc_art, story_data):
    # Act 1 CutsceneKnux_MHZ1 (Map - Cutscene Knuckles.asm + object DPLC)
    knux_art_path = f'{CUTSCENE}/Cutscene Main.unc'
    knux_map_path = f'{CUTSCENE}/Map - Cutscene Knuckles.asm'
    knux_dplc_path = f'{CUTSCENE}/DPLC - Cutscene Knuckles.asm'
    knux_art = lib.source(knux_art_path)
    knux_frames, _ = lib.mapping_frames(knux_map_path)
    knux_loads = lib.dplc_frames(knux_dplc_path, object_format=True)
    for frame in A1_KNUX_FRAMES:
        tiles = lib.dplc_art(knux_art, knux_loads[frame], object_format=True)
        lib.emit_object('mhz-knux-a1', frame, tiles, knux_frames[frame], knux_pals, 1, variants=('dry',),
                        sourceArt=knux_art_path, sourceMapping=knux_map_path, sourceDplc=knux_dplc_path,
                        sourcePalette=KNUX_PAL, sourceFrame=frame,
                        sourceRoutine='sonic3k.asm:CutsceneKnux_MHZ1 / ObjSlot_CutsceneKnux')

    # Act 1 Knuckles peering (ArtKosM_MHZKnuxPeer + Map_MHZKnuxPeer)
    peer_art_path = f'{CUTSCENE}/Knuckles Peering.kosm'
    peer_map_path = f'{LEVEL}/Misc Object Data/Map - Knuckles Peering.asm'
    peer_art = lib.decompress(peer_art_path)
    peer_frames, _ = lib.mapping_frames(peer_map_path)
    for frame, pieces in enumerate(peer_frames):
        lib.emit_object('mhz-knux-peer', frame, peer_art, pieces, knux_pals, 1, variants=('dry',),
                        sourceArt=peer_art_path, sourceMapping=peer_map_path, sourcePalette=KNUX_PAL,
                        sourceFrame=frame, sourceRoutine='sonic3k.asm:loc_62F72 / ObjDat3_6643E')

    # Act 1 cutscene button (ArtNem_GrayButton + Map_Button); frame 0 also carries storyData for both acts
    btn_art_path = f'{BUTTON}/Gray Button.nem'
    btn_map_path = f'{BUTTON}/Map - Button.asm'
    btn_art = lib.decompress(btn_art_path)
    btn_frames, _ = lib.mapping_frames(btn_map_path)
    for frame in (0, 1):
        extra = {'storyData': story_data} if frame == 0 else {}
        lib.emit_object('mhz-cutscene-button', frame, btn_art, btn_frames[frame], pals, 0, variants=('dry',),
                        sourceArt=btn_art_path, sourceMapping=btn_map_path, sourceFrame=frame,
                        sourceRoutine='sonic3k.asm:Obj_MHZ1CutsceneButton / ObjDat_MHZ1CutsceneButton', **extra)

    # Act 1 switch door (ArtNem_MHZMisc+$82 + Map_MHZKnuxDoor on palette line 3)
    door_map_path = f'{LEVEL}/Misc Object Data/Map - Knuckles Switch Door.asm'
    door_frames, _ = lib.mapping_frames(door_map_path)
    lib.emit_object('mhz-knux-door', 0, misc_art[0x82 * 32:], door_frames[0], pals, 3, variants=('dry',),
                    sourceArt=MISC_ART, sourceMapping=door_map_path, artTileOffset=0x82, sourceFrame=0,
                    sourceRoutine='sonic3k.asm:loc_6300C / ObjDat3_66462')


def _emit_act2(act2_pals, knux_pals, knux_main_pals, misc_art):
    # Act 2 CutsceneKnux_MHZ2 switch presser (ArtUnc_MHZKnuxPress + Map_MHZKnuxPullSwitch + DPLC)
    press_art_path = f'{CUTSCENE}/MHZ2 Press.unc'
    press_map_path = f'{CUTSCENE}/Map - MHZ2 Press.asm'
    press_dplc_path = f'{CUTSCENE}/DPLC - MHZ Press.asm'
    press_art = lib.source(press_art_path)
    press_frames, _ = lib.mapping_frames(press_map_path)
    press_loads = lib.dplc_frames(press_dplc_path, object_format=True)
    for frame, pieces in enumerate(press_frames):
        tiles = lib.dplc_art(press_art, press_loads[frame], object_format=True)
        w, h, pixels, pivot = lib.render_mapping(tiles, pieces, 1)
        lib.emit_object_variants(f'h2-mhz-knux-a2-{frame}', w, h, pixels, knux_pals, pivot, ('dry',), (),
                                 'mhz-knux-a2', frame, act=2, sourceArt=press_art_path,
                                 sourceMapping=press_map_path, sourceDplc=press_dplc_path, sourcePalette=KNUX_PAL,
                                 sourceFrame=frame,
                                 sourceRoutine='sonic3k.asm:CutsceneKnux_MHZ2 / ObjSlot_CutsceneKnux_MHZ2')

    # Act 2 switch (ArtKosM_MHZKnuxSwitch): frames 0..1 on Pal_CutsceneKnux line 1, frame 2 on Pal_Knuckles line 0
    sw_art_path = f'{CUTSCENE}/Knuckles MHZ Switch.kosm'
    sw_map_path = f'{CUTSCENE}/Map - Act 2 Knuckles Switch.asm'
    sw_art = lib.decompress(sw_art_path)
    sw_frames, _ = lib.mapping_frames(sw_map_path)
    for frame, pieces in enumerate(sw_frames):
        w, h, pixels, pivot = lib.render_mapping(sw_art, pieces, 1)
        lib.emit_object_variants(f'h2-mhz-knux-switch-{frame}', w, h, pixels, knux_pals, pivot, ('dry',), (),
                                 'mhz-knux-switch', frame, act=2, sourceArt=sw_art_path, sourceMapping=sw_map_path,
                                 sourcePalette=KNUX_PAL, sourceFrame=frame,
                                 sourceRoutine='sonic3k.asm:loc_632CA / ObjDat3_66456')
    w, h, pixels, pivot = lib.render_mapping(sw_art, sw_frames[0], 0)
    lib.emit_object_variants('h2-mhz-knux-switch-2', w, h, pixels, knux_main_pals, pivot, ('dry',), (),
                             'mhz-knux-switch', 2, act=2, sourceArt=sw_art_path, sourceMapping=sw_map_path,
                             sourcePalette=KNUX_MAIN_PAL, sourceFrame=0,
                             sourceRoutine='sonic3k.asm:loc_632CA (Knuckles line 0)')

    # Act 2 blowing leaves (ArtNem_MHZMisc+$21 + Map_MHZKnuxLeaves on palette line 3)
    leaf_map_path = f'{LEVEL}/Misc Object Data/Map - Act 2 Knuckles Leaves.asm'
    leaf_frames, _ = lib.mapping_frames(leaf_map_path)
    w, h, pixels, pivot = lib.render_mapping(misc_art[0x21 * 32:], leaf_frames[0], 3)
    lib.emit_object_variants('h2-mhz-knux-leaves-0', w, h, pixels, act2_pals, pivot, ('dry',), (),
                             'mhz-knux-leaves', 0, act=2, sourceArt=MISC_ART, sourceMapping=leaf_map_path,
                             artTileOffset=0x21, sourceFrame=0, sourceRoutine='sonic3k.asm:loc_63324 / ObjDat3_6646E')


def _composite_layers(layers):
    """Composite indexed (width, height, pixels, pivot) layers in back-to-front order about their shared pivot."""
    left = min(-layer[3]['x'] for layer in layers)
    top = min(-layer[3]['y'] for layer in layers)
    right = max(layer[0] - layer[3]['x'] for layer in layers)
    bottom = max(layer[1] - layer[3]['y'] for layer in layers)
    width, height = right - left, bottom - top
    buf = bytearray(width * height)
    for lw, lh, pixels, pivot in layers:
        ox, oy = -pivot['x'] - left, -pivot['y'] - top
        for y in range(lh):
            row_dst = (oy + y) * width + ox
            row_src = y * lw
            for x in range(lw):
                colour = pixels[row_src + x]
                if colour:
                    buf[row_dst + x] = colour
    return width, height, bytes(buf), {'x': -left, 'y': -top}


def _emit_intro_tails(pals):
    # stock-Scratch temporary Tails (mode 1 lock-on opening) from original Tails + Tails tail mappings on line 0
    body_art_path = f'{TAILS}/Art/Tails.unc'
    body_map_path = f'{TAILS}/Map - Tails.asm'
    body_dplc_path = f'{TAILS}/DPLC - Tails.asm'
    tail_art_path = f'{TAILS}/Art/Tails tails.unc'
    tail_map_path = f'{TAILS}/Map - Tails tails.asm'
    tail_dplc_path = f'{TAILS}/DPLC - Tails tails.asm'
    body_art = lib.source(body_art_path)
    body_frames, _ = lib.mapping_frames(body_map_path)
    body_loads = lib.dplc_frames(body_dplc_path)
    tail_art = lib.source(tail_art_path)
    tail_frames, _ = lib.mapping_frames(tail_map_path)
    tail_loads = lib.dplc_frames(tail_dplc_path)
    for out_frame, (body_idx, tail_idx) in enumerate(TAILS_FRAMES):
        layers = []
        if tail_idx is not None:
            tail_tiles = lib.dplc_art(tail_art, tail_loads[tail_idx])
            layers.append(lib.render_mapping(tail_tiles, tail_frames[tail_idx], 0))
        body_tiles = lib.dplc_art(body_art, body_loads[body_idx])
        layers.append(lib.render_mapping(body_tiles, body_frames[body_idx], 0))
        w, h, pixels, pivot = _composite_layers(layers)
        lib.emit_object_variants(f'mhz-intro-tails-{out_frame}', w, h, pixels, pals, pivot, ('dry',), (),
                                 'mhz-intro-tails', out_frame, sourceArt=body_art_path, sourceMapping=body_map_path,
                                 sourceDplc=body_dplc_path, sourceFrame=body_idx,
                                 sourceRoutine='sonic3k.asm:Obj_Tails / SpawnLevelMainSprites (MHZ1 lock-on opening)')


def _emit_audio():
    audio = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
    _, parts = audio._song_parts('knuckles')
    existing = {entry['name'] for entry in lib.CATALOG['sounds']}
    for ident, name, symbol in STORY_SFX:
        if name in existing:
            continue
        rip = lib.SFX / f'S3K_{ident}.wav'
        lib.CATALOG['sounds'].append(lib.sound_record(name, rip, rip, {'soundTestId': ident, 'sourceSymbol': symbol}))
        existing.add(name)
    for name, _ in parts:
        record = audio._verified_record(name, lib.ZONE / 'assets/sounds')
        if name not in existing:
            lib.CATALOG['sounds'].append(record)
        elif any(entry != record for entry in lib.CATALOG['sounds'] if entry['name'] == name):
            raise ValueError(f'Conflicting story recording for {name}')


def prepare(pals):
    act2_pals = lib.palettes(f'{LEVEL}/Palettes/2.bin')
    knux_pals = _palette_with_line(pals[0], 1, lib.genesis_rgb(lib.source(KNUX_PAL)))
    knux_main_pals = _palette_with_line(act2_pals[0], 0, lib.genesis_rgb(lib.source(KNUX_MAIN_PAL)))
    misc_art = lib.decompress(MISC_ART)
    story_data = _story_data()
    _emit_act1(pals, knux_pals, misc_art, story_data)
    _emit_act2(act2_pals, knux_pals, knux_main_pals, misc_art)
    _emit_intro_tails(pals)
    _emit_audio()
