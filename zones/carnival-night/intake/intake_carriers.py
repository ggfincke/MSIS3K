# zones/carnival-night/intake/intake_carriers.py
# carnival night's carrier & barrier object art: the cylinder, the cannon, the doors, the breakable wall & cork floor

from pathlib import Path

import s3k_assets as lib

LEVEL = lib.read_original('zones/carnival-night/intake/intake_carriers.py', 'LEVEL', str)
NEM, MOD = f'{LEVEL}/Nemesis Art', f'{LEVEL}/Misc Object Data'
MISC, PLATFORM = f'{NEM}/Misc Art.nem', f'{NEM}/Platform.nem'
CANNON_ART, CANNON_MAP, CANNON_DPLC = f'{LEVEL}/Uncompressed Art/Cannon.unc', f'{MOD}/Map - Cannon.asm', f'{MOD}/DPLC - Cannon.asm'
# PLC_16_17_18_19 loads ArtNem_CNZMisc at ArtTile_CNZMisc ($351) & ArtNem_CNZPlatform at ArtTile_CNZPlatform ($430);
# the cannon's sub_31B18 dmas its barrel pose's tiles to ArtTile_CNZCannon ($448)
MISC_TILE, PLATFORM_TILE, CANNON_TILE = 0x351, 0x430, 0x448
# (kind, mapping, art tile, palette line, frames, sonic3k.asm setup); the cylinder's four spin frames, the vertical door's
# cnz frame (byte_30E18's second entry), the horizontal door (byte_30FCE), the breakable wall's frames 0 & 2 (frame 1's
# pieces fly the break) & the cork floor whole (frame 1's pieces fly its break)
SPECS = [
    ('cylinder', f'{MOD}/Map - Cylinder.asm', MISC_TILE + 0x3D, 2, range(4), 'Obj_CNZCylinder'),
    ('door', 'Levels/HCZ/Misc Object Data/Map - (&CNZ &DEZ) Door.asm', MISC_TILE + 0xC5, 2, [1], 'Obj_Door / byte_30E18 / Map_HCZCNZDEZDoor'),
    ('door-horizontal', f'{MOD}/Map - Door Horizontal.asm', MISC_TILE + 0xC5, 2, [0], 'Obj_Door / loc_30FD2 / byte_30FCE'),
    ('breakable-wall', f'{MOD}/Map - (&SOZ) Breakable Wall.asm', MISC_TILE + 0xCF, 2, [0, 2], 'Obj_BreakableWall (CNZ branch) / Map_CNZSOZBreakableWall'),
    ('cork-floor', f'{MOD}/Map - Cork Floor.asm', PLATFORM_TILE, 2, [0], 'Obj_CorkFloor (CNZ branch) / Map_CNZCorkFloor'),
]
# the pieces BreakObjectToPieces flies, one costume per piece of the broken frame: the wall's frame 1 (8 pieces,
# word_21A7A / word_21A9A) & the cork floor's frame 1 (16, word_2A8E0)
PIECES = [
    ('breakable-wall', f'{MOD}/Map - (&SOZ) Breakable Wall.asm', MISC_TILE + 0xCF, 2, 1, 'Obj_BreakableWall / sub_2190E / BreakObjectToPieces'),
    ('cork-floor', f'{MOD}/Map - Cork Floor.asm', PLATFORM_TILE, 2, 1, 'Obj_CorkFloor / loc_2A5D8 / BreakObjectToPieces'),
]
# the colours AnPal_CNZ cycles on line 3 (the objects' line 2 here), palB's & palC's: (overlay suffix, intake_world.py
# PALETTE_BANKS index, colours)
LIGHT_BANKS = lib.read_original('zones/carnival-night/intake/intake_carriers.py', 'LIGHT_BANKS', list)
CYCLING = {index for _, _, indices in LIGHT_BANKS for index in indices}


def _vram():
    return lib.vram_image([(MISC_TILE, lib.decompress(MISC)), (PLATFORM_TILE, lib.decompress(PLATFORM))])


def _world():
    return lib.load_module(Path(__file__).with_name('intake_world.py'))


# LIGHT_BANKS' suffixes w/ their terrain bank (intake_world.py PALETTE_BANKS)
def _banks():
    world = _world()
    return [(suffix, world.PALETTE_BANKS[index]) for suffix, index, _ in LIGHT_BANKS]


# a frame w/ a cycling colour keeps its pixels at the act's base palette & gets overlays '<kind>-light-b' (palB) &
# '<kind>-light-c' (palC), frame k = that bank's colours alone at phase k (intake_world.py PALETTE_BANKS), so a child
# row over it cycles w/ the terrain; a flying piece's go under light_kind from frame first + k. returns the banks emitted
def _light_overlays(kind, art, pieces, line, light_kind=None, first=0, **metadata):
    world = _world()
    width, height, pixels, pivot = lib.render_mapping(art, pieces, line)
    emitted = []
    for suffix, bank_index, indices in LIGHT_BANKS:
        mask = bytes(p if p in indices else 0 for p in pixels)
        if not any(mask):
            continue
        xs = [i % width for i, p in enumerate(mask) if p]
        ys = [i // width for i, p in enumerate(mask) if p]
        left, top, right, bottom = min(xs), min(ys), max(xs) + 1, max(ys) + 1
        crop = b''.join(mask[y * width + left:y * width + right] for y in range(top, bottom))
        crop_pivot = {'x': pivot['x'] - left, 'y': pivot['y'] - top}
        bank = world.PALETTE_BANKS[bank_index]
        overlay = light_kind or f'{kind}-light-{suffix}'
        for phase in range(bank['phases']):
            phases = tuple(phase if k == bank_index else 0 for k in range(len(world.PALETTE_BANKS)))
            for wet in [False, True]:
                lib.emit('objects', f'{overlay}-{first + phase}' + ('-wet' if wet else ''), right - left, bottom - top, crop,
                         world.palette_at(wet, phases), crop_pivot, kind=overlay, frame=first + phase, wet=wet,
                         sourcePalette='sonic3k.asm:AnPal_CNZ / ' + bank['wet' if wet else 'dry'], **metadata)
        emitted.append(suffix)
    return emitted


# every frame renders dry & wet (act 2's water) & in the lights' palette sets (intake_world.py object_sets); a frame
# showing a cycling colour also gets its light overlays
def prepare_carriers(pals):
    vram, sets = _vram(), _world().object_sets()
    lights = {}
    for kind, mapping_source, tile, line, frames, routine in SPECS:
        art, (mappings, _) = vram[tile * 32:], lib.mapping_frames(mapping_source)
        metadata = dict(sourceArt=MISC if tile < PLATFORM_TILE else PLATFORM, sourceMapping=mapping_source, artTile=tile,
                        sourceRoutine='sonic3k.asm:' + routine)
        for frame in frames:
            lib.emit_object(kind, frame, art, mappings[frame], pals, line, sets=sets, **metadata)
            banks = _light_overlays(kind, art, mappings[frame], line, **metadata)
            if banks:
                assert len(frames) == 1, kind
                lights[kind] = banks
    # a piece showing a cycling colour (the cork floor's 4-15, each one bank's; no wall piece shows one) gets its
    # overlays under '<kind>-piece-light', its frames after the pieces before it: [piece, bank, first frame]
    piece_lights = {}
    for kind, mapping_source, tile, line, frame, routine in PIECES:
        art, (mappings, _) = vram[tile * 32:], lib.mapping_frames(mapping_source)
        metadata = dict(sourceArt=MISC if tile < PLATFORM_TILE else PLATFORM, sourceMapping=mapping_source, artTile=tile,
                        sourceRoutine='sonic3k.asm:' + routine)
        first, listed = 0, []
        for piece, entry in enumerate(mappings[frame]):
            lib.emit_object(f'{kind}-piece', piece, art, [entry], pals, line, sets=sets, piece=piece, **metadata)
            banks = _light_overlays(kind, art, [entry], line, light_kind=f'{kind}-piece-light', first=first, piece=piece,
                                    **metadata)
            assert len(banks) < 2, (kind, piece)
            for suffix in banks:
                listed.append([piece, suffix, first])
                first += next(world_bank['phases'] for name, world_bank in _banks() if name == suffix)
        if listed:
            piece_lights[f'{kind}-piece'] = listed
    lights['cannon'] = prepare_cannon(pals, vram, sets)
    lib.CATALOG.setdefault('objectRoles', {})['lights'] = {
        'kinds': lights, 'pieces': piece_lights, 'source': 'sonic3k.asm:AnPal_CNZ (AnPal_PalCNZ_3 / _4, AnPal_PalCNZ_5)',
        'note': 'each listed kind draws a child row per bank over its frame: <kind>-light-<bank> frame = the bank phase on '
                'the stage clock; each listed piece [piece, bank, first] flies w/ an overlay row of <kind>-light, frame '
                'first + the bank phase'}


# Obj_CNZCannon: base (mapping frame 9) is the parent & the barrel (frames 0-8, sub2_mapframe) its child, both from
# ArtTile_CNZMisc+$23, barrel tiles by sub_31B18's dplc at ArtTile_CNZCannon; the base draws over the barrel, so each
# pose is one barrel costume under the base, and the base's light overlays come from frame 9 alone
def prepare_cannon(pals, vram, sets):
    raw, (mappings, _) = lib.source(CANNON_ART), lib.mapping_frames(CANNON_MAP)
    loads = lib.dplc_frames(CANNON_DPLC)
    assert len(mappings) == 10 and len(loads) == 9
    base = MISC_TILE + 0x23
    metadata = dict(sourceArt=CANNON_ART, sourceMapping=CANNON_MAP, sourceDplc=CANNON_DPLC, baseArt=MISC, artTile=base,
                    sourceRoutine='sonic3k.asm:Obj_CNZCannon / sub_3192C / sub_31B18 (base frame 9 over barrel frame)')
    for frame in range(9):
        art = lib.vram_image([(0, vram[:CANNON_TILE * 32]), (CANNON_TILE, lib.dplc_art(raw, loads[frame]))])[base * 32:]
        pieces = mappings[9] + mappings[frame]
        # * the lights are the base's: the barrel under it shows none of the cycling colours
        _, _, barrel, _ = lib.render_mapping(art, mappings[frame], 2)
        assert not CYCLING & set(barrel), frame
        lib.emit_object('cannon', frame, art, pieces, pals, 2, sets=sets, **metadata)
    return _light_overlays('cannon', vram[base * 32:], mappings[9], 2, **metadata)
