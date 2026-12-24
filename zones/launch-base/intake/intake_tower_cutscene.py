# zones/launch-base/intake/intake_tower_cutscene.py
# decode the tower actor, bomb, explosion and original cutscene audio

import s3k_assets as lib

CUTSCENE = 'General/Sprites/Knuckles/Cutscene'
ACTOR = 'lbz-tower-knuckles'
BOMB = 'lbz-tower-bomb'
BURST = 'lbz-tower-burst'
KNUX_PALETTE = f'{CUTSCENE}/Pal.bin'
KNUX_ART = f'{CUTSCENE}/Cutscene Main.unc'
KNUX_MAP = f'{CUTSCENE}/Map - Cutscene Knuckles.asm'
KNUX_DPLC = f'{CUTSCENE}/DPLC - Cutscene Knuckles.asm'
LEVEL_PALETTE = 'Levels/LBZ/Palettes/1.bin'
ACTOR_FRAMES = (*range(0x0A, 0x12), *range(0x16, 0x20))
POLISH = {}
TRANSFORMATIONS = [
    'Launch Base tower Knuckles draws each throw, laugh and run frame through its object DPLC. '
    'The object renderer uses the mapping origin and the placement facing. His bomb uses the same '
    'cutscene palette line. The four explosion columns use the six original boss explosion frames on line 0.',
    'The cutscene uses sound test $51 and the shared $B4 explosion rip. Its theme uses the original '
    'Knuckles intro and loop from the shared lock-on ROM music catalog.',
]


def _actor(pals):
    frames, _ = lib.mapping_frames(KNUX_MAP)
    loads = lib.dplc_frames(KNUX_DPLC, object_format=True)
    art = lib.source(KNUX_ART)
    for frame in ACTOR_FRAMES:
        tiles = lib.dplc_art(art, loads[frame], object_format=True)
        lib.emit_object(ACTOR, frame, tiles, frames[frame], pals, 1, variants=('dry',),
                        sourceArt=KNUX_ART, sourceMapping=KNUX_MAP, sourceDplc=KNUX_DPLC, sourcePalette=KNUX_PALETTE,
                        sourceFrame=frame, sourceRoutine='CutsceneKnux_LBZ1 / Perform_DPLC / ObjSlot_CutsceneKnux')


def _effects(pals, character_pals):
    specs = [
        (BOMB, CUTSCENE, 'Knuckles Bomb', character_pals, 1, KNUX_PALETTE, 'loc_6282A / ObjDat3_6640E'),
        (BURST, 'General/Sprites/Boss Explosion', 'Boss Explosion', pals, 0, lib.SONIC_PALETTE, 'Obj_BossExplosion1'),
    ]
    for kind, folder, name, colours, line, palette, routine in specs:
        art_path = f'{folder}/{name}.nem'
        map_path = f'{folder}/Map - {name}.asm'
        art = lib.decompress(art_path)
        frames, _ = lib.mapping_frames(map_path)
        for frame, pieces in enumerate(frames):
            lib.emit_object(kind, frame, art, pieces, colours, line, variants=('dry',), sourceArt=art_path,
                            sourceMapping=map_path, sourcePalette=palette, sourceFrame=frame, sourceRoutine=routine)


def _audio():
    rip = lib.SFX / 'S3K_51.wav'
    lib.CATALOG['sounds'].append(lib.sound_record('missile-throw', rip, rip,
                                                  {'soundTestId': '51', 'sourceSymbol': 'sfx_MissileThrow'}))
    # the zone points the cached reader at LBZ's own two act tracks, so restore that catalog after the shared theme
    zone_catalog = lib.MUSIC_ROM
    try:
        lib.MUSIC_ROM = lib.REF / 'music-rom'
        lib.rom_music.cache_clear()
        for name in ('knuckles-intro', 'knuckles'):
            out = lib.ZONE / 'assets/sounds' / f'{name}.wav'
            lib.CATALOG['sounds'].append(lib.rom_music_record(name, out))
    finally:
        lib.MUSIC_ROM = zone_catalog
        lib.rom_music.cache_clear()


def prepare(pals):
    colours = bytearray(pals[0])
    colours[48:96] = lib.genesis_rgb(lib.source(KNUX_PALETTE))
    character_pals = (bytes(colours), pals[1])
    _actor(character_pals)
    _effects(pals, character_pals)
    _audio()
