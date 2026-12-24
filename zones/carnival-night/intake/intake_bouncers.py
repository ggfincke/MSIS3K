# zones/carnival-night/intake/intake_bouncers.py
# carnival night's bouncer & lift object art: bumpers, balloons, hover fans, the small platforms, light bulbs & sounds

import functools
from pathlib import Path

import s3k_assets as lib

LEVEL = lib.read_original('zones/carnival-night/intake/intake_bouncers.py', 'LEVEL', str)
NEM, KOSM, MOD = f'{LEVEL}/Nemesis Art', f'{LEVEL}/KosinskiM Art', f'{LEVEL}/Misc Object Data'
MISC, BALLOON = f'{NEM}/Misc Art.nem', f'{KOSM}/Balloon.kosm'
FAN_ANI = f'{LEVEL}/Animated Tiles/4.unc'
# the vram the objects draw from: the level tiles from $000 (CNZ_8x8_KosM, 849 tiles, AniPLC_CNZ at frame 0),
# PLC_16_17_18_19's ArtNem_CNZMisc at ArtTile_CNZMisc ($351) & PLCKosM_CNZ's ArtKosM_CNZBalloon at ArtTile_CNZBalloon
# ($574), which balloon subtype 4's frames ($14-$18) read
MISC_TILE, BALLOON_TILE = 0x351, 0x574
# the hover fan's top row reads level tiles $304-$307 (its pieces' word $FF1C plus the art tile carries into line 2 &
# tile $304), which AniPLC_CNZ's fifth declaration (ArtUnc_AniCNZ__4) animates
FAN_TILE, FAN_TILES = 0x304, 4
# (kind, mapping, art tile word as make_art_tile builds it, frames, sonic3k.asm setup)
SPECS = [
    ('balloon', f'{MOD}/Map - Balloon.asm', MISC_TILE, range(25), 'Obj_CNZBalloon / Ani_CNZBalloon'),
    ('bumper', 'General/Sprites/Level Misc/Map - Bumper.asm', 0x4000 | MISC_TILE + 0x13, range(2), 'Obj_Bumper / Ani_Bumper'),
    ('hover-fan', f'{MOD}/Map - Hover Fan.asm', 0x4000 | MISC_TILE + 0x97, range(8), 'Obj_CNZHoverFan (subtype bit 7)'),
    ('rising-platform', f'{MOD}/Map - Rising Platform.asm', 0x4000 | MISC_TILE + 0x6D, range(3), 'Obj_CNZRisingPlatform / Ani_CNZRisingPlatform'),
    ('trap-door', f'{MOD}/Map - Trap Door.asm', 0x4000 | MISC_TILE + 0x9F, range(3), 'Obj_CNZTrapDoor / Ani_CNZTrapDoor'),
    ('light-bulb', f'{MOD}/Map - Light Bulb.asm', 0x4000 | MISC_TILE + 0xB3, range(2), 'Obj_CNZLightBulb'),
]
# the bumper's score (Obj_EnemyScore at mapping frame 4, 10 points) on ArtTile_StarPost's line 0, as emit_animals renders
# the enemy score
SCORE_ART, SCORE_MAP = 'General/Sprites/Enemy Misc/EnemyPtsStarpost.nem', 'General/Sprites/Enemy Misc/Map - Enemy Points.asm'
# the colours AnPal_CNZ cycles on palette line 2 (the s3 line 3), palB's & palC's: (overlay suffix, intake_world.py
# PALETTE_BANKS index, colours)
LIGHT_BANKS = lib.read_original('zones/carnival-night/intake/intake_bouncers.py', 'LIGHT_BANKS', list)
CYCLING = (*LIGHT_BANKS[1][2], *LIGHT_BANKS[0][2])
# the objects' sounds: sfx_* ids from sonic3k.constants.asm, the original rips in place
SFX_NAMES = lib.read_original('zones/carnival-night/intake/intake_bouncers.py', 'SFX_NAMES', dict)


def _world():
    return lib.load_module(Path(__file__).with_name('intake_world.py'))


# the vram image w/ the fan's animated tiles at AniPLC offset fan_offset
@functools.cache
def _vram(fan_offset=0):
    level = bytearray(lib.decompress(f'{LEVEL}/Tiles/Primary.kosm'))
    level[FAN_TILE * 32:(FAN_TILE + FAN_TILES) * 32] = lib.source(FAN_ANI)[fan_offset * 32:(fan_offset + FAN_TILES) * 32]
    return lib.vram_image([(0, bytes(level)), (MISC_TILE, lib.decompress(MISC)), (BALLOON_TILE, lib.decompress(BALLOON))])


# a mapping frame's pieces w/ the object's art tile added to each piece's word as the vdp's sprite table gets it (the
# carry past the tile bits moves the palette line & priority, which the hover fan's $FF1C pieces need), drawn from
# vram tile 0 on line 0
def _placed(pieces, art_tile):
    placed = []
    for dy, size, hi, lo, x_hi, x_lo in pieces:
        word = ((hi << 8 | lo) + art_tile) & 0xFFFF
        placed.append([dy, size, word >> 8, word & 255, x_hi, x_lo])
    return placed


# the pixels of mask (non-zero where kept) cropped to their box w/ the pivot moved to match; None when none are kept
def _cropped(width, pixels, pivot, mask):
    kept = bytes(p if m else 0 for p, m in zip(pixels, mask))
    box = lib.crop_box(kept, width, len(kept) // width)
    if box is None:
        return None
    left, top, right, bottom = box
    return right - left, bottom - top, lib.crop(kept, width, box), {'x': pivot['x'] - left, 'y': pivot['y'] - top}


def _emit_pair(kind, frame, width, height, pixels, pivot, palettes, **metadata):
    for wet, palette in enumerate(palettes):
        lib.emit('objects', f'{kind}-{frame}' + ('-wet' if wet else ''), width, height, pixels, palette, pivot, kind=kind,
                 frame=frame, wet=bool(wet), **metadata)


# a frame showing a cycling colour also gets a light overlay per bank, kind '<kind>-light-<bank>' w/ frame
# frame * phases + phase: that bank's pixels alone, cropped, in the dry & water tables of the terrain's banks
# (intake_world.py PALETTE_BANKS), so a child row drawn over the frame on the stage clock cycles them as the terrain does
def _light_overlays(kind, frame, width, pixels, pivot, **metadata):
    world = _world()
    banks = []
    for suffix, index, colours in LIGHT_BANKS:
        cut = _cropped(width, pixels, pivot, [p in colours for p in pixels])
        if cut is None:
            continue
        bank = world.PALETTE_BANKS[index]
        for phase in range(bank['phases']):
            phases = tuple(phase if k == index else 0 for k in range(len(world.PALETTE_BANKS)))
            _emit_pair(f'{kind}-light-{suffix}', frame * bank['phases'] + phase, *cut,
                       [world.palette_at(wet, phases) for wet in (False, True)],
                       sourcePalette='sonic3k.asm:AnPal_CNZ / ' + bank['dry'] + ' / ' + bank['wet'], **metadata)
        banks.append(suffix)
    return banks


# the hover fan's animated top: AniPLC_CNZ's ArtUnc_AniCNZ__4 bank (6 frames of 4 ticks) as kind 'hover-fan-ani', frame
# frame * 6 + k the bank's k-th frame: the pixels any of its frames changes, cropped to their union's box; the base
# drops them. returns the base's mask
def _fan_tiles(frame, pieces, art_tile, **metadata):
    world = _world()
    bank = next(bank for bank in world.tile_banks(1) if bank['vramTile'] == FAN_TILE)
    assert bank['tiles'] == FAN_TILES and bank['source'] == FAN_ANI, bank
    renders = [lib.render_mapping(_vram(offset), _placed(pieces, art_tile), 0) for offset in bank['offsets']]
    width, height, first, pivot = renders[0]
    assert all(render[:2] == (width, height) for render in renders)
    changed = [len({render[2][i] for render in renders}) > 1 for i in range(len(first))]
    # * the animated pixels never show a cycling colour, so the tiles & the light overlays never overlap
    assert not any(c and render[2][i] in CYCLING for render in renders for i, c in enumerate(changed))
    box = lib.crop_box(bytes(changed), width, height)
    for k, (_, _, pixels, _) in enumerate(renders):
        kept = bytes(p if c else 0 for p, c in zip(pixels, changed))
        cut = lib.crop(kept, width, box)
        lib.emit_object_variants(f'hover-fan-ani-{frame * len(renders) + k}', box[2] - box[0], box[3] - box[1], cut,
                                 lib.palettes(f'{LEVEL}/Palettes/Main.bin', f'{LEVEL}/Palettes/Water.bin'),
                                 {'x': pivot['x'] - box[0], 'y': pivot['y'] - box[1]}, ('dry', 'wet'), world.object_sets(),
                                 'hover-fan-ani', frame * len(renders) + k, sourceAnimatedTiles=FAN_ANI,
                                 aniOffset=bank['offsets'][k], **metadata)
    return [not c for c in changed]


# every frame renders dry & wet (act 2's water) & in the lights' palette sets; the hover fan's top tiles & the cycling
# colours go on overlay kinds, then the bumper's score & the sounds
def prepare_bouncers(pals):
    vram, sets = _vram(), _world().object_sets()
    lights = {}
    for kind, mapping_source, art_tile, frames, routine in SPECS:
        mappings, _ = lib.mapping_frames(mapping_source)
        metadata = dict(sourceArt=[MISC, BALLOON] if kind == 'balloon' else MISC, sourceMapping=mapping_source,
                        artTile=art_tile, sourceRoutine='sonic3k.asm:' + routine)
        for frame in frames:
            width, height, pixels, pivot = lib.render_mapping(vram, _placed(mappings[frame], art_tile), 0)
            assert any(pixels), (kind, frame)
            keep = _fan_tiles(frame, mappings[frame], art_tile, **metadata) if kind == 'hover-fan' else None
            base_width, base_height, base, base_pivot = _cropped(width, pixels, pivot, keep) if keep else (width, height, pixels, pivot)
            lib.emit_object_variants(f'{kind}-{frame}', base_width, base_height, base, pals, base_pivot, ('dry', 'wet'), sets,
                                     kind, frame, **metadata)
            banks = _light_overlays(kind, frame, width, pixels, pivot, **metadata)
            if banks:
                lights.setdefault(kind, {})[frame] = banks
    art, (frames, _) = lib.decompress(SCORE_ART), lib.mapping_frames(SCORE_MAP)
    lib.emit_object('bumper-score', 0, art, frames[4], pals, 0, sourceArt=SCORE_ART, sourceMapping=SCORE_MAP,
                    sourceRoutine='sonic3k.asm:sub_32F56 / Obj_EnemyScore (mapping frame 4, 10 points)')
    lib.CATALOG.setdefault('objectRoles', {})['bouncerLights'] = {
        'kinds': lights, 'animatedTiles': {'hover-fan': 'hover-fan-ani'},
        'source': 'sonic3k.asm:AnPal_CNZ (AnPal_PalCNZ_3 / _4, AnPal_PalCNZ_5), AniPLC_CNZ (ArtUnc_AniCNZ__4)',
        'note': 'each listed kind draws a child row per bank over the frames that show its colours: <kind>-light-<bank> '
                'frame = frame * phases + the bank phase, hover-fan-ani frame = frame * 6 + the AniPLC frame, on the stage '
                'clock'}
    for sound_id, name in SFX_NAMES.items():
        rip = lib.SFX / f'S3K_{sound_id}.wav'
        lib.CATALOG['sounds'].append(lib.sound_record(name, rip, rip, {'soundTestId': sound_id,
                                                                        'transformation': 'original rip referenced in place'}))
