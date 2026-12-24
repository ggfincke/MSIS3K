# zones/carnival-night/intake/intake_boss.py
# carnival night's boss art: the act 1 miniboss (Map_CNZMiniboss in Pal_CNZMiniboss), the boss explosion & the act 2 end boss w/ ship & capsule

import re
import struct

import s3k_assets as lib

LEVEL = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'LEVEL', str)
MINIBOSS_ART, MINIBOSS_MAP = f'{LEVEL}/Nemesis Art/Miniboss.nem', f'{LEVEL}/Misc Object Data/Map - Miniboss.asm'
MINIBOSS_PALETTE = f'{LEVEL}/Palettes/Miniboss.bin'
EXPLOSION_ART, EXPLOSION_MAP = 'General/Sprites/Boss Explosion/Boss Explosion.nem', 'General/Sprites/Boss Explosion/Map - Boss Explosion.asm'
# make_art_tile(ArtTile_CNZMiniboss,1,1): every frame on line 1, which PalLoad_Line1 fills from Pal_CNZMiniboss
LINE = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'LINE', int)
# Map_CNZMiniboss frames by the object that shows them (ObjDat_CNZMiniboss, ObjDat3_*, the AniRaw_CNZMiniboss* tables)
MINIBOSS_FRAMES = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'MINIBOSS_FRAMES', list)
BODY, TOP, SPARKS, BOUNCE, DEBRIS = range(7), *MINIBOSS_FRAMES
# frame $11, the sparks' off step, maps no piece
HIDDEN = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'HIDDEN', int)
# the frames a hit flash can reach: Obj_CNZMinibossEnd spawns the debris after the last flash ends
FLASHED = [*BODY, *TOP]


# the dc.b / dc.w values (or with symbols=True the raw tokens) under a sonic3k.asm label, up to its first other line
def _asm_values(label, symbols=False):
    values = []
    for raw in lib.source('sonic3k.asm').decode('latin-1').split('\n' + label + ':', 1)[1].splitlines():
        line = raw.split(';', 1)[0].strip()
        if values and not line.startswith('dc.'):
            break
        match = re.match(r'dc\.[bw]\s+(.*)', line)
        if match:
            tokens = [token.strip() for token in match[1].split(',')]
            values.extend(tokens if symbols else [lib.asm_number(token) for token in tokens])
    assert values, label
    return values


# the colours the miniboss's palette scripts write to line 1 colour $A, in their palscriptdata order
def _script_colours():
    text = lib.source('sonic3k.asm').decode('latin-1').split('\nPalSPtr_CNZMinibossNormal:', 1)[1].split('\n; ----', 1)[0]
    colours = [lib.asm_number(token) for token in re.findall(r'palscriptdata\s+\d+,\s*(\$[\dA-Fa-f]+)', text)]
    targets = set(re.findall(r'palscripthdr\s+([^,]+),', text))
    assert targets == {'Normal_palette_line_2+$14'}, targets
    return list(dict.fromkeys(colours))


# pals[0] w/ line `line` colours replaced, a colour index -> genesis word
def _recoloured(palette, colours, line=LINE):
    result = bytearray(palette)
    for index, word in colours.items():
        result[(line * 16 + index) * 3:(line * 16 + index + 1) * 3] = lib.genesis_rgb(struct.pack('>H', word))
    return bytes(result)


# the hit flash: CNZMiniboss_BossFlash writes word_6E150's second set (even ticks) to the line 1 colours word_6E146
# lists (Normal_palette_line_2) & its first set (odd ticks) back; returns {index: grey}, the first set held to
# Pal_CNZMiniboss's own
def _flash(boss_words):
    targets = [int(token.split('+', 1)[1].replace('$', '0x'), 0) // 2 for token in _asm_values('word_6E146', symbols=True)]
    words = _asm_values('word_6E150')
    restore, grey = words[:len(targets)], words[len(targets):]
    assert all(boss_words[index] == word for index, word in zip(targets, restore)), 'the flash restores Pal_CNZMiniboss'
    return dict(zip(targets, grey))


# * the arena leaves the ring's colours alone: rings render on line 1 too, so a twin sheet is needed only where
# Pal_CNZMiniboss, the flash or the scripts change a colour the ring art shows; returns the line 1 colours rings show
def _ring_colours(zone_words, boss_words, changed):
    kind, art_source, mapping_source, line, _ = lib.COMMON_SPECS['ring']
    art, (frames, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
    shown = sorted({pixel - line * 16 for pieces in frames if pieces for pixel in lib.render_mapping(art, pieces, line)[2] if pixel})
    assert line == LINE and all(zone_words[index] == boss_words[index] and index not in changed for index in shown), (kind, shown)
    return shown


# a frame on line 1 in one palette; suffix & metadata name a variant
def _emit(kind, frame, pixels_of, palette, suffix='', **metadata):
    width, height, pixels, pivot = pixels_of
    lib.emit('objects', f'{kind}-{frame}{suffix}', width, height, pixels, palette, pivot, kind=kind, frame=frame,
             wet=False, **metadata)


# the colour $A pixels of a frame alone, cropped, w/ its pivot moved to match; the light overlay a child row draws
# over the body so its coil takes the script's colour while the body keeps its own (and its flash)
def _light_cut(rendered):
    width, height, pixels, pivot = rendered
    kept = bytes(pixel if pixel == LINE * 16 + 10 else 0 for pixel in pixels)
    box = lib.crop_box(kept, width, height)
    return box[2] - box[0], box[3] - box[1], lib.crop(kept, width, box), {'x': pivot['x'] - box[0], 'y': pivot['y'] - box[1]}


# the animation tables that name the frames, each checked against the frame groups above: (frame, delay) pairs for
# Animate_RawMultiDelay, (start delay, laps at delay 0, frames) for Animate_RawGetFaster, (delay, frames) for Animate_Raw
def _tables():
    tables = {name: _asm_values(label) for name, label in [
        ('opening', 'AniRaw_CNZMinibossOpening'), ('closing', 'AniRaw_CNZMinibossClosing'), ('spinUp', 'AniRaw_CNZMinibossTop'),
        ('spinning', 'AniRaw_CNZMinibossTop2'), ('bounce', 'AniRaw_CNZMBossBoundEffect'), ('byPiece', 'CNZMinibossDebris_Frames'),
        ('offsets', 'byte_6E022')]}
    tables['open'] = [_asm_values(f'AniRaw_CNZMinibossSparks{n}') for n in [1, 2, 3]]
    tables['timed'] = [_asm_values(f'AniRaw_CNZMinibossTimedSpark{side}') for side in ['Left', 'Right']]
    assert tables['opening'][:-1:2] == list(BODY) and tables['closing'][:-1:2] == list(BODY)[::-1]
    assert tables['spinUp'][2:-1] == TOP and tables['spinning'][1:-1] == TOP and tables['bounce'][:-1:2] == BOUNCE
    assert {frame for table in tables['open'] + tables['timed'] for frame in table[:-1:2]} == {*SPARKS, HIDDEN}
    assert sorted(set(tables['byPiece'])) == DEBRIS
    return tables


# Map_CNZMiniboss in Pal_CNZMiniboss, the flash twins & the colour $A overlays; returns the catalog's boss section
def prepare_miniboss(pals):
    zone_words, boss_words = (struct.unpack('>16H', lib.source(path)[:32]) for path in [f'{LEVEL}/Palettes/Main.bin', MINIBOSS_PALETTE])
    arena = _recoloured(pals[0], dict(enumerate(boss_words)))
    flash, colours = _flash(boss_words), _script_colours()
    art, (mappings, _) = lib.decompress(MINIBOSS_ART), lib.mapping_frames(MINIBOSS_MAP)
    assert not mappings[HIDDEN] and len(mappings) == DEBRIS[-1] + 1
    tables = _tables()
    metadata = {'sourceArt': MINIBOSS_ART, 'sourceMapping': MINIBOSS_MAP, 'sourcePalette': MINIBOSS_PALETTE}
    flashed, lights = [], []
    for frame, pieces in enumerate(mappings):
        if frame == HIDDEN:
            continue
        rendered = lib.render_mapping(art, pieces, LINE)
        _emit('cnz-miniboss', frame, rendered, arena, **metadata, sourceRoutine='sonic3k.asm:Obj_CNZMiniboss / ObjDat_CNZMiniboss')
        shown = {pixel - LINE * 16 for pixel in rendered[2] if pixel}
        if frame in FLASHED and shown & set(flash):
            _emit('cnz-miniboss', frame, rendered, _recoloured(arena, flash), '-flash', **metadata, paletteVariant='boss-flash', paletteRoutine='sonic3k.asm:CNZMiniboss_BossFlash / word_6E146 / word_6E150')
            flashed.append(frame)
        # * colour $A shows only on the body & its debris, and the debris flies after CNZMiniboss_BossDefeated pins it
        assert (10 in shown) == (frame in BODY or frame in DEBRIS[:3]), frame
        if frame in BODY:
            for state, word in enumerate(colours):
                _emit('cnz-miniboss-light', frame * len(colours) + state, _light_cut(rendered), _recoloured(arena, {10: word}), **metadata, sourceFrame=frame, sourceRoutine='sonic3k.asm:PalSPtr_CNZMinibossNormal / PalSPtr_CNZMinibossSparks / PalSPtr_CNZMinibossOpen')
            lights.append(frame)
    lib.CATALOG.setdefault('excludedMappingFrames', []).append({'kind': 'cnz-miniboss', 'frames': [HIDDEN], 'reason': 'empty mapping frame: the sparks\' off step ($11 in AniRaw_CNZMinibossSparks1-3 and the timed sparks), drawn hidden'})
    return {
        'kind': 'cnz-miniboss', 'frame': 'the Map_CNZMiniboss mapping frame', 'palette': 'Pal_CNZMiniboss on line 1 (PalLoad_Line1)',
        'body': {'frames': list(BODY), 'closed': BODY[0], 'open': BODY[-1], 'opening': tables['opening'], 'closing': tables['closing'], 'source': 'ObjDat_CNZMiniboss / Animate_RawMultiDelay (frame, delay) pairs, $F4 ends'},
        'top': {'frames': TOP, 'waiting': TOP[0], 'spinUp': tables['spinUp'], 'spinning': tables['spinning'], 'source': 'ObjDat3_CNZMinibossTop / Animate_RawGetFaster (start delay, laps at delay 0, frames, $FC) then Animate_Raw (delay, frames, $FC loops)'},
        'sparks': {'frames': SPARKS, 'hidden': HIDDEN, 'open': tables['open'], 'timed': tables['timed'], 'source': 'ObjDat3_CNZMinibossSpark / Animate_RawMultiDelay (frame, delay) pairs, $FC loops'},
        'bounce': {'frames': BOUNCE, 'animation': tables['bounce'], 'source': 'ObjDat3_CNZMbossBounceEffect / AnimateRaw_DrawTouch (frame, delay) pairs, $F4 ends'},
        'debris': {'frames': DEBRIS, 'byPiece': tables['byPiece'], 'offsets': tables['offsets'], 'source': 'Child6_CNZMinibossMakeDebris / Obj_CNZMinibossDebris (subtype / 2 picks the frame and the (dx, dy) pair)'},
        'flash': {'frames': flashed, 'colours': {str(index): word for index, word in flash.items()}, 'note': '-flash twins (paletteVariant boss-flash) show the even ticks of the 32-tick flash; the odd ticks restore Pal_CNZMiniboss, so no post-hit pose', 'source': 'CNZMiniboss_BossFlash / word_6E146 / word_6E150'},
        'light': {'kind': 'cnz-miniboss-light', 'frames': lights, 'states': colours, 'note': 'a child row over the body: frame = body frame * len(states) + state, state = the colour $A word the running palette script holds, in this order ($020, the base, is Pal_CNZMiniboss\'s own and the colour after the defeat)', 'source': 'PalSPtr_CNZMinibossNormal / PalSPtr_CNZMinibossSparks / PalSPtr_CNZMinibossOpen'},
        'ringColours': {'shown': _ring_colours(zone_words, boss_words, {*flash, 10}), 'note': 'the ring art\'s line 1 colours are the same in Pal_CNZ and Pal_CNZMiniboss, and the flash & scripts touch none of them: rings keep their sheet in the arena'},
    }


# the boss explosion (ArtNem_BossExplosion, PLC_5C_5D's second request) on line 0 in both water states, as the common kinds
def prepare_explosion(pals):
    art, (mappings, _) = lib.decompress(EXPLOSION_ART), lib.mapping_frames(EXPLOSION_MAP)
    for frame, pieces in enumerate(mappings):
        lib.emit_object('boss-explosion', frame, art, pieces, pals, sourceArt=EXPLOSION_ART, sourceMapping=EXPLOSION_MAP, sourceRoutine='sonic3k.asm:Obj_BossExplosion1 / ObjDat_BossExplosion1 / AniRaw_BossExplosion')


# the catalog's boss section, one key a boss
def prepare(pals):
    prepare_explosion(pals)
    lib.CATALOG['boss'] = {'miniboss': prepare_miniboss(pals), 'endBoss': prepare_end_boss(pals)}


# the act 2 end boss: Map_CNZEndBoss in Pal_CNZEndBoss w/ plain flash twins, Map_RobotnikShip and the S&K
# Map_EggCapsule, all act 2 (h2- names under catalog act2) and dry, since the arena is never underwater
END_BOSS_ART, END_BOSS_MAP = f'{LEVEL}/Nemesis Art/End Boss.nem', f'{LEVEL}/Misc Object Data/Map - End Boss.asm'
END_BOSS_PALETTE = f'{LEVEL}/Palettes/End Boss.bin'
SHIP_ART, SHIP_MAP = 'General/Sprites/Robotnik/Ship.nem', 'General/Sprites/Robotnik/Map - Robotnik Ship.asm'
CAPSULE_ART, CAPSULE_MAP = 'General/Sprites/Egg Capsule/Egg Capsule.nem', 'General/Sprites/Egg Capsule/Map - Egg Capsule.asm'
# Map_CNZEndBoss frames by object: the body, the orbiters (by angle, then the flash-in), the ball & its halves, the
# magnets and the body debris (ObjDat_CNZEndBoss, ObjDat3_6ED9C-ObjDat3_6EDC0, word_6EDA8, loc_6EBAC); all on line 1
END_BODY, ORBITERS, ORBITER_FLASH, BALL, BALL_HALF, MAGNETS, END_DEBRIS = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'END_FRAMES', tuple)
# frame 9, the magnets' blank step, maps no piece
END_HIDDEN = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'END_HIDDEN', int)
# the flash twin of cnz-end-boss frame f is plain frame f + FLASH_OFFSET, past the 13 mapping frames
FLASH_OFFSET = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'FLASH_OFFSET', int)
# loc_6EB34 steps the magnets' x & y flips; the y-flipped render of magnet frame f is frame f + Y_FLIP_OFFSET (its flash
# twin + FLASH_OFFSET on top), since the draw honours only the x flip
Y_FLIP_OFFSET = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'Y_FLIP_OFFSET', int)
# Map_RobotnikShip frames CNZ shows: the head (AniRaw_RobotnikHead, hurt, defeated), the ship (Child1_MakeRoboShip4's
# subtype), its escape pose and the flame; ObjDat_RobotnikShip's own frame 8 is overwritten by the subtype
HEAD, HURT, DEFEATED, SHIP, SHIP_DEFAULT, ESCAPE, FLAME = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'SHIP_FRAMES', tuple)
# Map_EggCapsule frames: closed, opened, the button & pressed, the lid debris (byte_86A74), the propellers (byte_86BF6)
CAPSULE_BODY, CAPSULE_OPEN, BUTTON, PRESSED, CAPSULE_DEBRIS, PROPELLERS = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'CAPSULE_FRAMES', tuple)
# the end boss's catalog notes that spell out its objects' offsets, the magnets' script & the capsule's spot
NOTES = lib.read_original('zones/carnival-night/intake/intake_boss.py', 'NOTES', dict)


# a sonic3k.asm label's code, up to the next separator line
def _body(label):
    return lib.source('sonic3k.asm').decode('latin-1').split('\n' + label + ':', 1)[1].split('\n; ---', 1)[0]


# the mapping frames a routine sets w/ move.b #n,mapping_frame(a0)
def _frame_writes(label):
    return [lib.asm_number(token) for token in re.findall(r'move\.b\s+#(\$?[\dA-Fa-f]+),mapping_frame\(a0\)', _body(label))]


# an ObjDat record's (palette line, mapping frame): SetUp_ObjAttributes' form (art tile, priority, width, height, frame,
# collision) or SetUp_ObjAttributes3's, which keeps the parent's art tile (line None)
def _objdat(label):
    tokens = _asm_values(label, symbols=True)
    if tokens[0].startswith('make_art_tile('):
        return int(tokens[1]), lib.asm_number(tokens[6])
    return None, lib.asm_number(tokens[3])


# every frame the end boss, ship, head & capsule records & routines set, held to the frame groups above
def _end_checks():
    objdats = {'ObjDat_CNZEndBoss': (LINE, END_BODY), 'ObjDat3_6ED9C': (LINE, BALL[0]), 'word_6EDA8': (None, BALL_HALF), 'ObjDat3_6EDB4': (LINE, ORBITERS[0]),
               'ObjDat3_6EDC0': (LINE, MAGNETS[0]), 'ObjDat_RobotnikHead': (0, HEAD[0]), 'ObjDat_RobotnikShip': (0, SHIP_DEFAULT), 'ObjDat3_RoboShipFlame': (None, FLAME),
               'ObjDat_EggCapsule': (0, CAPSULE_BODY), 'word_86B3E': (None, BUTTON), 'ObjDat3_86B44': (0, CAPSULE_BODY), 'word_86B56': (None, PROPELLERS[0])}
    assert all(_objdat(label) == want for label, want in objdats.items()), {label: _objdat(label) for label in objdats}
    writes = {'loc_6ED66': [ORBITERS[0]], 'loc_6E910': [BALL[0]], 'loc_6EB34': [END_HIDDEN], 'Obj_RobotnikHeadMain': [HURT], 'loc_67B56': [DEFEATED],
              'loc_67EF6': [ESCAPE], 'loc_865EA': [CAPSULE_OPEN], 'loc_8672A': [PRESSED]}
    assert all(_frame_writes(label) == want for label, want in writes.items()), {label: _frame_writes(label) for label in writes}
    # the ship's frame is the subtype loc_6E4F2 gives Child1_MakeRoboShip4's child; the body debris is subtype / 2 + $B
    assert re.search(rf'move\.b\s+#{SHIP},subtype\(a1\)', _body('loc_6E4F2')) and re.search(r'lsr\.b\s+#1,d0\s+addi\.b\s+#\$B,d0', _body('loc_6EBAC'))


# the tables that name end boss, head & capsule frames, each checked against the groups above: (angle limit, frame)
# pairs for sub_6EBF0, (frame, delay) pairs for Animate_RawMultiDelay, (delay, frames) for Animate_Raw, plain lists
def _end_tables():
    tables = {name: _asm_values(label) for name, label in [('byAngle', 'byte_6EC14'), ('orbiter', 'byte_6EE0E'), ('ball', 'byte_6EE1D'), ('magnet', 'byte_6EE2C'),
                                                          ('head', 'AniRaw_RobotnikHead'), ('capsuleDebris', 'byte_86A74'), ('propellers', 'byte_86BF6')]}
    assert sorted(set(tables['byAngle'][1::2])) == sorted(ORBITERS) and set(tables['orbiter'][:-1:2]) == {ORBITERS[0], ORBITER_FLASH}
    assert set(tables['ball'][:-1:2]) == set(BALL) and tables['magnet'][1:-1] == [END_HIDDEN, MAGNETS[0], END_HIDDEN, MAGNETS[1]]
    assert tables['head'][1:-1] == HEAD and tables['capsuleDebris'] == CAPSULE_DEBRIS and tables['propellers'][1:-1] == PROPELLERS
    return tables


# the hit flash: sub_6EC9E copies word_6ED12's second row (even ticks) into the line 1 colours word_6ED0A lists and its
# first row (odd ticks) back; returns {index: grey}, the first row held to Pal_CNZEndBoss's own
def _end_flash(boss_words):
    tokens = _asm_values('word_6ED0A', symbols=True)
    assert all(token.startswith('Normal_palette_line_2+') for token in tokens), tokens
    targets = [int(token.split('+', 1)[1].replace('$', '0x'), 0) // 2 for token in tokens]
    words = _asm_values('word_6ED12')
    restore, grey = words[:len(targets)], words[len(targets):]
    assert len(grey) == len(targets) and all(boss_words[index] == word for index, word in zip(targets, restore)), 'the flash restores Pal_CNZEndBoss'
    return dict(zip(targets, grey))


# an act 2 dry costume h2-<kind>-<frame> from a rendered frame
def _emit_act2(kind, frame, rendered, palette, **metadata):
    width, height, pixels, pivot = rendered
    assert any(pixels), (kind, frame)
    lib.emit('objects', f'h2-{kind}-{frame}', width, height, pixels, palette, pivot, kind=kind, frame=frame, wet=False, act=2, **metadata)


# a rendered frame y-flipped: Render_Sprites mirrors each piece about y 0 (y -> -y - height), so the frame flips about its pivot
def _flip_y(rendered):
    width, height, pixels, pivot = rendered
    return width, height, b''.join(pixels[(height - 1 - y) * width:(height - y) * width] for y in range(height)), {'x': pivot['x'], 'y': height - pivot['y']}


# every frame of a line 0 mapping in the arena palette (line 0 is Sonic's, unchanged); none is empty
def _emit_line0(kind, art_source, mapping_source, arena, routine):
    art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
    for frame, pieces in enumerate(mappings):
        _emit_act2(kind, frame, lib.render_mapping(art, pieces, 0), arena, sourceArt=art_source, sourceMapping=mapping_source, sourcePalette=END_BOSS_PALETTE, sourceRoutine='sonic3k.asm:' + routine)
    return len(mappings)


# Map_CNZEndBoss in Pal_CNZEndBoss, its flash twins, then the ship & head and the capsule; returns boss.endBoss
def prepare_end_boss(pals):
    zone_words, boss_words = (struct.unpack('>16H', lib.source(path)[:32]) for path in [f'{LEVEL}/Palettes/Main.bin', END_BOSS_PALETTE])
    arena = _recoloured(pals[0], dict(enumerate(boss_words)))
    flash, tables = _end_flash(boss_words), _end_tables()
    _end_checks()
    art, (mappings, _) = lib.decompress(END_BOSS_ART), lib.mapping_frames(END_BOSS_MAP)
    frames = [frame for frame in range(len(mappings)) if frame != END_HIDDEN]
    assert not mappings[END_HIDDEN] and len(mappings) == END_DEBRIS[-1] + 1 < FLASH_OFFSET
    rendered = {frame: lib.render_mapping(art, mappings[frame], LINE) for frame in frames}
    metadata = {'sourceArt': END_BOSS_ART, 'sourceMapping': END_BOSS_MAP, 'sourcePalette': END_BOSS_PALETTE, 'sourceRoutine': 'sonic3k.asm:Obj_CNZEndBoss / ObjDat_CNZEndBoss / ObjDat3_6ED9C-ObjDat3_6EDC0'}
    for frame in frames:
        _emit_act2('cnz-end-boss', frame, rendered[frame], arena, **metadata)
    # * plain frames, no paletteVariant: the runtime draws frame + FLASH_OFFSET on the flash's even ticks
    for frame in frames:
        _emit_act2('cnz-end-boss', frame + FLASH_OFFSET, rendered[frame], _recoloured(arena, flash), **metadata, sourceFrame=frame, paletteRoutine='sonic3k.asm:sub_6EC9E / word_6ED0A / word_6ED12')
    # the magnets y-flipped, then their flash twins
    for offset, palette, extra in [(0, arena, {}), (FLASH_OFFSET, _recoloured(arena, flash), {'paletteRoutine': 'sonic3k.asm:sub_6EC9E / word_6ED0A / word_6ED12'})]:
        for frame in MAGNETS:
            _emit_act2('cnz-end-boss', frame + Y_FLIP_OFFSET + offset, _flip_y(rendered[frame]), palette, **metadata, sourceFrame=frame, flipY=True, flipRoutine='sonic3k.asm:loc_6EB34 (render_flags bit 1)', **extra)
    shown = [frame for frame in frames if {pixel - LINE * 16 for pixel in rendered[frame][2] if pixel} & set(flash)]
    ship_frames = _emit_line0('robotnik-ship', SHIP_ART, SHIP_MAP, arena, 'Obj_RobotnikShip4 / ObjDat_RobotnikShip / Obj_RobotnikHead / ObjDat_RobotnikHead / Obj_RobotnikShipFlame')
    assert ship_frames > ESCAPE
    capsule_frames = _emit_line0('egg-capsule', CAPSULE_ART, CAPSULE_MAP, arena, 'Obj_EggCapsule / ObjDat_EggCapsule / word_86B3E / ObjDat3_86B44 / word_86B56')
    assert capsule_frames == PRESSED + 1
    lib.CATALOG.setdefault('excludedMappingFrames', []).append({'kind': 'cnz-end-boss', 'frames': [END_HIDDEN], 'reason': 'empty mapping frame: the magnets\' blank step (9 in byte_6EE2C, and loc_6EB34 sets it each lap), drawn hidden; so its flash twin 25 is absent too'})
    return _end_roles(tables, flash, boss_words, frames, shown, _ring_colours(zone_words, boss_words, set(flash)))


# the catalog's boss.endBoss section: the frame groups by object w/ their source tables copied from the asm
def _end_roles(tables, flash, boss_words, frames, shown, rings):
    return {
        'kind': 'cnz-end-boss', 'act': 2, 'frame': 'the Map_CNZEndBoss mapping frame; frame + flashOffset is its flash twin', 'flashOffset': FLASH_OFFSET, 'yFlipOffset': Y_FLIP_OFFSET,
        'yFlip': {'frames': [frame + Y_FLIP_OFFSET for frame in MAGNETS], 'flash': [frame + Y_FLIP_OFFSET + FLASH_OFFSET for frame in MAGNETS], 'note': 'the magnets y-flipped (render_flags bit 1, which loc_6EB34 steps), pivot mirrored; x flips stay the draw\'s flip column', 'source': 'loc_6EB34'},
        'palette': 'Pal_CNZEndBoss on line 1 (PalLoad_Line1 in Obj_CNZEndBoss) over Pal_CNZ; robotnik-ship and egg-capsule on line 0 (Sonic\'s), unchanged',
        'flash': {'frames': [frame + FLASH_OFFSET for frame in frames], 'colours': {str(index): word for index, word in flash.items()}, 'restore': {str(index): boss_words[index] for index in flash},
                  'shown': shown, 'unchanged': [frame for frame in frames if frame not in shown], 'note': 'plain frames, no paletteVariant: sub_6EC9E counts $20 ticks from a hit, writing the grey row on even ticks and the restore row on odd ones, so the runtime draws frame + flashOffset on even ticks; unchanged frames have twins equal to themselves', 'source': 'sub_6EC9E / word_6ED0A / word_6ED12'},
        'body': {'frame': END_BODY, 'source': NOTES['body']},
        'orbiters': {'frames': ORBITERS, 'flashIn': ORBITER_FLASH, 'loose': ORBITERS[0], 'byAngle': tables['byAngle'], 'animation': tables['orbiter'],
                     'note': NOTES['orbiters'], 'source': 'loc_6E95A / ObjDat3_6EDB4 / sub_6EBF0 / byte_6EC14 / byte_6EE0E (Animate_RawMultiDelay) / sub_6EBD8 / sub_6ED4C'},
        'ball': {'frames': BALL, 'rest': BALL[0], 'animation': tables['ball'], 'halves': BALL_HALF,
                 'note': NOTES['ball'], 'source': 'loc_6E82C / ObjDat3_6ED9C / byte_6EE1D (Animate_RawMultiDelay); halves loc_6E936 / word_6EDA8'},
        'magnets': {'frames': MAGNETS, 'hidden': END_HIDDEN, 'animation': tables['magnet'],
                    'note': NOTES['magnets'], 'source': 'loc_6EADA / ObjDat3_6EDC0 / byte_6EE2C / loc_6EB34'},
        'debris': {'frames': END_DEBRIS, 'note': NOTES['debris'], 'source': 'ChildObjDat_6EE00 / loc_6EBAC'},
        'robotnikShip': {'kind': 'robotnik-ship', 'head': HEAD, 'headAnimation': tables['head'], 'hurt': HURT, 'defeated': DEFEATED, 'ship': SHIP, 'escape': ESCAPE, 'flame': FLAME,
                         'note': NOTES['ship'], 'source': 'Obj_RobotnikShip4 / ObjDat_RobotnikShip / Obj_RobotnikHead / AniRaw_RobotnikHead / Obj_RobotnikShipFlame / ObjDat3_RoboShipFlame'},
        'eggCapsule': {'kind': 'egg-capsule', 'body': CAPSULE_BODY, 'open': CAPSULE_OPEN, 'button': BUTTON, 'pressed': PRESSED, 'debris': CAPSULE_DEBRIS, 'propellers': PROPELLERS, 'propellerAnimation': tables['propellers'],
                       'note': NOTES['capsule'], 'source': 'Obj_EggCapsule / ObjDat_EggCapsule / word_86B3E / loc_8672A / sub_86A64 / byte_86A74 / word_86B56 / byte_86BF6'},
        'ringColours': {'shown': rings, 'note': 'the ring art\'s line 1 colours are the same in Pal_CNZ and Pal_CNZEndBoss and the flash touches none of them: rings keep their sheet in the arena'},
    }
