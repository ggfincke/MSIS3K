# zones/launch-base/intake/intake_miniboss.py
# decode the twin hammer, its opening box, boss explosions and the act sign

import s3k_assets as lib

LEVEL = lib.read_original('zones/launch-base/intake/intake_miniboss.py', 'LEVEL', str)
COMMON = lib.read_original('zones/launch-base/intake/intake_miniboss.py', 'COMMON', str)
BOSS_PALETTE = f'{LEVEL}/Palettes/Miniboss.bin'
LEVEL_PALETTE = f'{LEVEL}/Palettes/1.bin'
BODY, BOX = 'lbz-miniboss', 'lbz-boss-box-piece'
FLASH_OFFSET, FLIP_OFFSET = 9, 12
POLISH = {}
TRANSFORMATIONS = lib.read_original('zones/launch-base/intake/intake_miniboss.py', 'TRANSFORMATIONS', list)


def _frames(kind, art_path, map_path, palette, line, routine):
    art = lib.decompress(art_path)
    frames, _ = lib.mapping_frames(map_path)
    for frame, pieces in enumerate(frames):
        rendered = lib.render_mapping(art, pieces, line)
        meta = dict(kind=kind, frame=frame, wet=False, sourceArt=art_path, sourceMapping=map_path,
                    sourceFrame=frame, sourcePalette=BOSS_PALETTE if kind == BODY else LEVEL_PALETTE,
                    sourceRoutine='sonic3k.asm:' + routine)
        yield rendered, palette, meta


def _emit(rendered, palette, meta):
    width, height, pixels, pivot = rendered
    assert any(pixels), (meta['kind'], meta['frame'])
    name = f"{meta['kind']}-{meta['frame']}" + ('-wet' if meta['wet'] else '')
    lib.emit('objects', name, width, height, pixels, palette, pivot, **meta)


def _boss(palette):
    arena = bytearray(palette)
    arena[48:96] = lib.genesis_rgb(lib.source(BOSS_PALETTE))
    assert arena[51:54] == bytes([255] * 3)
    flash = bytearray(arena)
    flash[51:54] = bytes(3)
    frames = _frames(BODY, f'{LEVEL}/KosinskiM Art/Miniboss.kosm', f'{LEVEL}/Misc Object Data/Map - Miniboss.asm',
                     bytes(arena), 1, 'ObjDat_LBZMiniboss')
    for rendered, colours, meta in frames:
        _emit(rendered, colours, meta)
        _emit(rendered, bytes(flash), {**meta, 'frame': meta['frame'] + FLASH_OFFSET, 'paletteRoutine': 'BossFlash'})


def _box(palette):
    frames = _frames(BOX, f'{LEVEL}/KosinskiM Art/Miniboss Box.kosm',
                     f'{LEVEL}/Misc Object Data/Map - Miniboss Box.asm', palette, 2, 'ObjDat3_8D23C')
    for rendered, colours, meta in frames:
        _emit(rendered, colours, meta)
        # byte_8D1D4 uses y flips on the frame 6 latch and both families of outer panels
        if meta['frame'] < 9:
            width, height, pixels, pivot = rendered
            flipped = width, height, lib.flip(pixels, width, height, False, True), dict(x=pivot['x'], y=height-pivot['y'])
            _emit(flipped, colours, {**meta, 'frame': meta['frame'] + FLIP_OFFSET, 'flipY': True})


def _sign(pals):
    folder = f'{COMMON}/Signpost'
    art_path = f'{folder}/End Signs.unc'
    map_path = f'{folder}/Map - End Signs.asm'
    dplc_path = f'{folder}/DPLC - End Signs.asm'
    art = lib.source(art_path)
    mappings, _ = lib.mapping_frames(map_path)
    loads = lib.dplc_frames(dplc_path, object_format=True)
    for index, (pieces, load) in enumerate(zip(mappings, loads, strict=True)):
        loaded = lib.dplc_art(art, load, object_format=True)
        meta = dict(kind='signpost', frame=index, wet=False, sourceFrame=index, sourceArt=art_path,
                    sourceMapping=map_path, sourceDplc=dplc_path, sourceRoutine='sonic3k.asm:ObjSlot_EndSigns')
        rendered = lib.render_mapping(loaded, pieces, 0)
        _emit(rendered, pals[0], meta)
        _emit(rendered, pals[1], {**meta, 'wet': True, 'sourcePalette': f'{LEVEL}/Palettes/Act 2 Water.bin'})


def prepare(pals):
    """Emit the dry Act 1 costumes through intake.py's hook."""
    for ident, name in (('50', 'boss-activate'), ('7E', 'ground-slide')):
        path = lib.SFX / f'S3K_{ident}.wav'
        lib.CATALOG['sounds'].append(lib.sound_record(name, path, path, {'soundTestId': ident}))
    palette = pals[0]
    _boss(palette)
    _box(palette)
    _sign(pals)
    for kind, folder, art, mapping, routine in (
        ('signpost-stub', 'Signpost', 'Stub', 'Signpost Stub', 'ObjDat_SignpostStub'),
        ('boss-explosion', 'Boss Explosion', 'Boss Explosion', 'Boss Explosion', 'ObjDat_BossExplosion1'),
    ):
        for rendered, colours, meta in _frames(kind, f'{COMMON}/{folder}/{art}.nem',
                                               f'{COMMON}/{folder}/Map - {mapping}.asm', palette, 0, routine):
            _emit(rendered, colours, meta)
            if kind == 'signpost-stub':
                _emit(rendered, pals[1], {**meta, 'wet': True, 'sourcePalette': f'{LEVEL}/Palettes/Act 2 Water.bin'})
