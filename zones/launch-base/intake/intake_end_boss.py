# zones/launch-base/intake/intake_end_boss.py
# render the launch base cannon, eggmobile and knuckles story from their act two mappings

import re

import s3k_assets as lib


LEVEL = 'Levels/LBZ'
ROBOTNIK = 'General/Sprites/Robotnik'
KNUX = 'General/Sprites/Knuckles/Cutscene'
EXPLOSION = 'General/Sprites/Boss Explosion'
BOSS_ART = f'{LEVEL}/KosinskiM Art/End Boss.kosm'
BOSS_MAP = f'{LEVEL}/Misc Object Data/Map - End Boss.asm'
BOSS_PAL = f'{LEVEL}/Palettes/End Boss.bin'
KNUX_ART = f'{KNUX}/Cutscene Main.unc'
KNUX_MAP = f'{KNUX}/Map - Cutscene Knuckles.asm'
KNUX_DPLC = f'{KNUX}/DPLC - Cutscene Knuckles.asm'
KNUX_PAL = f'{KNUX}/Pal.bin'
KNUX_FRAMES = lib.read_original('zones/launch-base/intake/intake_end_boss.py', 'KNUX_FRAMES', tuple)
CANNON_FRAMES = lib.read_original('zones/launch-base/intake/intake_end_boss.py', 'CANNON_FRAMES', tuple)
SMOKE_FRAMES = lib.read_original('zones/launch-base/intake/intake_end_boss.py', 'SMOKE_FRAMES', tuple)
FLASH_FRAMES = lib.read_original('zones/launch-base/intake/intake_end_boss.py', 'FLASH_FRAMES', tuple)
PILOT_FRAMES = lib.read_original('zones/launch-base/intake/intake_end_boss.py', 'PILOT_FRAMES', tuple)
POLISH = {}

TRANSFORMATIONS = [
    'The Launch Base cannon, pilot, eggmobile and exhaust use their original mapping origins. '
    'The intact handrail uses palette line 2. Its broken pieces use line 1. '
    'Pal_LBZEndBoss replaces dry line 1 and its hit flash changes colour 11 to $EEE.',
    'The Knuckles punch, laugh, balance and fall poses load tiles through the cutscene object DPLC. '
    'Each pivot stays at the object centre. The four falling pillar sections use frame 0 of Map_LBZKnuxPillar.',
]


def _line_one(dry, path):
    return dry[:48] + lib.genesis_rgb(lib.source(path)) + dry[96:]


def _cannon(pals):
    art = lib.decompress(BOSS_ART)
    frames, _ = lib.mapping_frames(BOSS_MAP)
    assert not frames[0xC], 'the tall barrier has collision and an empty drawing'
    dry = _line_one(pals[0], BOSS_PAL)
    entry = (16 + 11) * 3
    assert dry[entry:entry + 3] == lib.genesis_rgb(bytes.fromhex('0222'))
    flash = dry[:entry] + lib.genesis_rgb(bytes.fromhex('0eee')) + dry[entry + 3:]
    origin = dict(sourceArt=BOSS_ART, sourceMapping=BOSS_MAP, sourcePalette=BOSS_PAL)
    groups = (
        ('lbz-cannon', CANNON_FRAMES, 1, 'Obj_LBZEndBoss'),
        ('lbz-cannon-smoke', SMOKE_FRAMES, 0, 'loc_73BA0'),
        ('lbz-cannon-link', (14,), 2, 'loc_73CD8'),
        ('lbz-cannon-loose-link', (14,), 1, 'loc_740AA'),
    )
    for kind, visible, line, routine in groups:
        for frame in visible:
            _emit(kind, frame, art, frames[frame], (dry, pals[1]), line, act=2, sourceRoutine=routine,
                  sourceFrame=frame, **origin)
            if kind == 'lbz-cannon' and frame in (10, 11):
                w, h, pixels, pivot = lib.render_mapping(art, frames[frame], line)
                lib.emit_object_variants(f'h2-{kind}-{frame + 32}', w, h, lib.flip(pixels, w, h, False, True),
                                         (dry, pals[1]), dict(x=pivot['x'], y=h - pivot['y']), ('dry', 'wet'),
                                         (), kind, frame + 32, act=2, sourceFrame=frame, flipY=True, **origin)
            if kind == 'lbz-cannon' and frame in FLASH_FRAMES:
                _emit(kind, frame + 16, art, frames[frame], (flash, pals[1]), line, act=2,
                      sourceRoutine=routine, sourceFrame=frame, **origin)


def _knuckles(pals):
    dry = _line_one(pals[0], KNUX_PAL)
    art = lib.source(KNUX_ART)
    frames, _ = lib.mapping_frames(KNUX_MAP)
    loads = lib.dplc_frames(KNUX_DPLC, object_format=True)
    for frame in KNUX_FRAMES:
        tiles = lib.dplc_art(art, loads[frame], object_format=True)
        _emit('lbz-ship-knuckles', frame, tiles, frames[frame], (dry, pals[1]), 1,
                        act=2, sourceFrame=frame, sourceRoutine='CutsceneKnux_LBZ2', sourceArt=KNUX_ART,
                        sourceMapping=KNUX_MAP, sourceDplc=KNUX_DPLC, sourcePalette=KNUX_PAL)


def prepare(pals):
    # the shared hook supplies act one's dry palette and act two's water palette
    dry = lib.genesis_rgb(lib.source(lib.SONIC_PALETTE)[:32] + lib.source(f'{LEVEL}/Palettes/2.bin'))
    act_pals = (dry, pals[1])
    _cannon(act_pals)
    _knuckles(act_pals)
    sheets = (
        ('lbz-cannon-pilot', f'{ROBOTNIK}/FBZ Robotnik Run.nem', f'{ROBOTNIK}/Map - FBZ Robotnik Run.asm',
         PILOT_FRAMES, 0, 'loc_73D8E / loc_73DC8'),
        ('lbz-cannon-explosion', f'{EXPLOSION}/Boss Explosion.nem', f'{EXPLOSION}/Map - Boss Explosion.asm',
         range(6), 0, 'CreateBossExp04 / Obj_BossExplosion1'),
        ('lbz-story-pillar-piece', f'{LEVEL}/Tiles/Act 2 Death Egg 2.kosm',
         f'{LEVEL}/Misc Object Data/Map - Knuckles Pillar.asm', (0,), 2, 'loc_629CE / ObjDat3_6641A'),
    )
    for kind, art_path, map_path, visible, line, routine in sheets:
        art = lib.decompress(art_path)
        frames, _ = lib.mapping_frames(map_path)
        for frame in visible:
            _emit(kind, frame, art, frames[frame], act_pals, line, act=2, sourceFrame=frame,
                            sourceArt=art_path, sourceMapping=map_path, sourceRoutine=routine)
    _passengers(act_pals)
    for ident, name in lib.read_original('zones/launch-base/intake/intake_end_boss.py', 'SOUNDS', tuple):
        if any(sound['name'] == name for sound in lib.CATALOG['sounds']):
            continue
        path = lib.SFX / f'S3K_{ident}.wav'
        lib.CATALOG['act2']['sounds'].append(lib.sound_record(name, path, path, {'soundTestId': ident}))


def _emit(kind, frame, art, pieces, pals, line, **source):
    w, h, pixels, pivot = lib.render_mapping(art, pieces, line)
    lib.emit_object_variants(f'h2-{kind}-{frame}', w, h, pixels, pals, pivot, ('dry', 'wet'), (), kind, frame, **source)


def _passengers(pals):
    # decode just the seated frame; super sonic's later mappings contain assembly expressions
    for variant, (actor, frame) in enumerate((('Sonic', 0xBA), ('Tails', 0xAD))):
        base = f'General/Sprites/{actor}'
        art, mapping, plc = (f'{base}/{path}' for path in
                             (f'Art/{actor}.unc', f'Map - {actor}.asm', f'DPLC - {actor}.asm'))
        text = lib.source(mapping).decode()
        refs = re.findall(r'dc\.w\s+(\w+)-Map_' + actor + '_', text)
        label = refs[frame]
        body = re.search(r'(?ms)^' + label + r':(.*?)(?=^\w+:|\Z)', text)[1]
        stream, _ = lib.mapping_stream(body)
        count = int(stream[0][1].replace('$', '0x'), 0)
        data = [value for kind, value in stream[1:] if kind == 'b']
        if not count or len(data) != count * 6:
            raise ValueError(f'incomplete {actor} passenger frame {frame}')
        pieces = [data[i:i + 6] for i in range(0, len(data), 6)]
        tiles = lib.dplc_art(lib.source(art), lib.dplc_frames(plc)[frame])
        _emit('lbz-ship-passenger', variant, tiles, pieces, pals, 0, act=2, sourceFrame=frame, sourceArt=art,
              sourceMapping=mapping, sourceDplc=plc, sourceRoutine='RawAni_8D55C')
