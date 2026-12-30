# zones/mushroom-hill/intake/intake_objects.py
# draw mushroom hill's engine-generic objects and freed animals, then recolour every object for each season

import s3k_assets as lib

MODULE = 'zones/mushroom-hill/intake/intake_objects.py'
LEVEL = lib.read_original(MODULE, 'LEVEL', str)
COMMON = lib.read_original(MODULE, 'COMMON', str)
# ArtNem_MHZMisc; seven of Obj_StillSprite's word_2B31A rows read it at these tile offsets and palette lines, w/ the
# lock-on's Map_StillSprites
MISC_ART = f'{LEVEL}/Nemesis Art/Misc Art.nem'
STILL_MAPPING = lib.read_original(MODULE, 'STILL_MAPPING', str)
STILL_FRAMES = lib.read_original(MODULE, 'STILL_FRAMES', dict)
GIANT_RING = lib.read_original(MODULE, 'GIANT_RING', list)
# the season palettes by the label objects/registry.py SEASONS draws them under: each file & the byte its two lines
# start at; MHZ2_ScreenInit and loc_550C4 load them into palette lines 3 and 4
SEASONS = lib.read_original(MODULE, 'SEASONS', dict)
# the seasonal lines' colours, as palette indices and as bytes of an rgb palette
SEASONAL = range(32, 64)
SEASONAL_RGB = slice(32 * 3, 64 * 3)
# lib.emit supplies these fields from each image and its encoded bytes
IMAGE_FIELDS = {'name', 'path', 'width', 'height', 'pivot', 'sha256', 'bytes', 'rgbaSha256', 'paletteVariants'}
ACT2 = 'h2-'


def still_sprites(pals):
    art = lib.decompress(MISC_ART)
    frames, _ = lib.mapping_frames(STILL_MAPPING)
    for frame, (offset, line) in STILL_FRAMES.items():
        lib.emit_object('still-sprite', frame, art[offset * 32:], frames[frame], pals, line, ('dry',),
                        sourceArt=MISC_ART, sourceMapping=STILL_MAPPING, artTileOffset=offset,
                        sourceRoutine='sonic3k.asm:Obj_StillSprite / word_2B31A')


def giant_ring(pals):
    for kind, art_path, mapping_path, dplc_path in GIANT_RING:
        art_source, mapping_source, dplc_source = (f'{COMMON}/{path}' for path in (art_path, mapping_path, dplc_path))
        art, (frames, _) = lib.source(art_source), lib.mapping_frames(mapping_source)
        loads = lib.dplc_frames(dplc_source, object_format=True)
        for frame, pieces in enumerate(frames):
            if pieces:
                lib.emit_object(kind, frame, lib.dplc_art(art, loads[frame], object_format=True), pieces, pals, 1,
                                ('dry',), sourceArt=art_source, sourceMapping=mapping_source, sourceDplc=dplc_source)


def prepare(pals):
    kinds = ['ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes']
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs([lib.COMMON_SPECS[kind] for kind in kinds], pals,
                                                              variants=('dry',))
    giant_ring(pals)
    still_sprites(pals)
    # PLC_Animals_MHZ: the squirrel at ArtTile_Animals1 and the chicken at ArtTile_Animals2. byte_2C7BA makes them types
    # 6 and 1, so the squirrel runs on Map_Animals2 here
    excluded = lib.emit_animals([('Squirrel', 'Map - Animals 2.asm'), ('Chicken', 'Map - Animals 1.asm')], pals,
                                ('dry',), 'sonic3k.asm:PLC_Animals_MHZ / byte_2C7BA / Obj_Animal')
    lib.CATALOG.setdefault('excludedMappingFrames', []).append(excluded)


def _season_lines():
    lines = {}
    for label, (path, start) in SEASONS.items():
        lines[label] = lib.genesis_rgb(lib.source(path)[start:start + 64])
        if len(lines[label]) != 96:
            raise ValueError(f'{path} has no two palette lines at byte {start}')
    return lines


def _image_palette(record):
    # lib.png_bytes writes an indexed IHDR then PLTE; retain each image's other lines
    with (lib.PROJECT / record['path']).open('rb') as png:
        png.seek(33)
        length = int.from_bytes(png.read(4), 'big')
        if png.read(4) != b'PLTE' or length < SEASONAL_RGB.stop:
            raise ValueError(f"{record['name']} draws the seasonal colours without a full palette")
        return bytearray(png.read(length))


def _bases(records):
    return [record for record in records if not any(record.get(key) for key in ('wet', 'paletteVariant'))]


def _twins(record, act, lines):
    """Emit a record under every season that changes its image, as palette variants the draw picks between."""
    pixels = lib.indexed_pixels(record)
    if set(pixels).isdisjoint(SEASONAL):
        return False
    palette = _image_palette(record)
    metadata = {key: value for key, value in record.items() if key not in IMAGE_FIELDS}
    for label, line in lines.items():
        palette[SEASONAL_RGB] = line
        if lib.sha(lib.rgba_bytes(pixels, palette)) == record['rgbaSha256']:
            continue
        twin = f"{record['name']}-{label}"
        record.setdefault('paletteVariants', {})[label] = twin
        lib.emit('objects', twin, record['width'], record['height'], pixels, bytes(palette), record['pivot'],
                 **{**metadata, 'paletteVariant': label}, act=act)
    return 'paletteVariants' in record


# whether an act 2 record is only its act 1 namesake in act 2's own colours
def _recolours(record, namesake, line):
    pixels = lib.indexed_pixels(namesake)
    if (record['width'], record['height'], record['pivot']) != (namesake['width'], namesake['height'], namesake['pivot']):
        return False
    if set(pixels).isdisjoint(SEASONAL):
        return record['rgbaSha256'] == namesake['rgbaSha256']
    palette = _image_palette(namesake)
    palette[SEASONAL_RGB] = line
    return record['rgbaSha256'] == lib.sha(lib.rgba_bytes(pixels, palette))


def seasons():
    """Twin every object image that shows a seasonal colour, once every other intake has emitted its art.

    seasonKinds lists the act 2 kinds the registry moves beside act 1's, where the draw reads the twins. An act 2 kind
    that redraws an act 1 frame keeps act 2's own art and stays in autumn, and seasonGaps names it.
    """
    lines, first = _season_lines(), _bases(lib.CATALOG['objects'])
    act2 = _bases(lib.CATALOG['act2']['objects'])
    names = {record['name']: record for record in first}
    gaps = {record['kind'] for record in act2 if (namesake := names.get(record['name'].removeprefix(ACT2)))
            and not _recolours(record, namesake, lines['autumn'])}
    for record in first:
        _twins(record, 1, lines)
    moved = set()
    for record in act2:
        if record['kind'] in gaps:
            continue
        if record['name'].removeprefix(ACT2) in names or _twins(record, 2, lines):
            moved.add(record['kind'])
    lib.CATALOG['seasonKinds'], lib.CATALOG['seasonGaps'] = sorted(moved), sorted(gaps)
