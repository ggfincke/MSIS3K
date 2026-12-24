# tools/media/prepare-oneup-assets.py
# render the 1-up monitor's tails & knuckles faces per zone into the oneUp section of assets/characters-catalog.json
import gzip
import json

import s3k_assets as lib

OUT = lib.PROJECT / 'assets/player/oneup'
CATALOG = lib.PROJECT / 'assets/characters-catalog.json'
MONITOR_ART = lib.read_original('tools/media/prepare-oneup-assets.py', 'MONITOR_ART', str)
# * Map_Monitor's 1-up frame (subtype 1 + 1) reads its face at tile $310, ArtTile_PlayerLifeIcon, which PLC_07 (tails)
#   & PLC_05 (knuckles) load w/ the player's life icon in place of PLC_01's sonic one
ONEUP_FRAME, ICON_TILE_BYTES = 2, 0x310 * 32
CHARACTERS = lib.read_original('tools/media/prepare-oneup-assets.py', 'CHARACTERS', list)
ICONS = lib.read_original('tools/media/prepare-oneup-assets.py', 'ICONS', dict)
# Player_mode 3 loads Pal_Knuckles into line 0 (it differs from Pal_SonicTails in colours 2-4 only), and
# LoadWaterPalette (loc_7A22) patches the water line's colours 2-4 from Pal_WaterKnux's row for Current_zone
KNUCKLES_PALETTE, WATER_KNUX = 'General/Sprites/Knuckles/Palettes/Main.bin', 'Levels/Misc/Palettes/Water Knuckles Patch.bin'
KNUCKLES_COLOURS = range(2, 5)
# the draw-table zones: each one's media catalog, its object palettes (tools/media/s3k_assets.py palettes, as its intake
# passes them to render_object_specs) & its Current_zone
TABLE_ZONES = lib.read_original('tools/media/prepare-oneup-assets.py', 'TABLE_ZONES', dict)
# angel island's stamped poses whose art shows the face: the monitor's & the rising icon's (Obj_MonitorContents) 1-up
AIZ_POSES = [(act, kind) for act in [1, 2] for kind in ['monitor', 'monitor-content']]


def zone_catalog(zone, name):
    path = lib.PROJECT / 'zones' / zone / name
    return json.loads(gzip.decompress(path.read_bytes()) if name.endswith('.gz') else path.read_text())


# the monitor art w/ a player's life icon at tile $310 (tools/media/s3k_assets.py render_object_specs pads it the same way)
def monitor_art(character):
    art = lib.decompress(MONITOR_ART)
    assert len(art) <= ICON_TILE_BYTES
    return art.ljust(ICON_TILE_BYTES, b'\0') + lib.decompress(ICONS[character])


# a 64-colour palette w/ the character's line 0: knuckles' colours 2-4 from rgb (3 colours), the others as they are
def character_palette(palette, character, knuckles_rgb):
    if character != 'knuckles':
        return palette
    return palette[:6] + knuckles_rgb + palette[15:]


def knuckles_dry_rgb():
    sonic, knuckles = lib.source(lib.SONIC_PALETTE)[:32], lib.source(KNUCKLES_PALETTE)[:32]
    assert [i for i in range(16) if sonic[i * 2:i * 2 + 2] != knuckles[i * 2:i * 2 + 2]] == list(KNUCKLES_COLOURS)
    return lib.genesis_rgb(knuckles[4:10])


def knuckles_water_rgb(zone_id):
    return lib.genesis_rgb(lib.source(WATER_KNUX)[zone_id * 6:zone_id * 6 + 6])


def record(name, width, height, pivot, payload, rgba, **metadata):
    path = OUT / (name + '.png')
    lib.write_atomic(path, payload)
    return {'name': name, 'path': lib.rel(path), 'width': width, 'height': height, 'pivot': pivot, 'sha256': lib.sha(payload),
            'bytes': len(payload), 'rgbaSha256': lib.sha(rgba), **metadata}


# a draw-table zone's 1-up frame per character, dry & (where the zone has water) wet, after proving the same render
# rebuilds the zone's own sonic frames
def table_zone(zone, images):
    catalog_name, normal, water, zone_id = TABLE_ZONES[zone]
    pals = lib.palettes(normal, water)
    own = {item['name']: item for item in zone_catalog(zone, catalog_name)['objects'] if item.get('kind') == 'monitor'}
    frames, _ = lib.mapping_frames(lib.COMMON_SPECS['monitor'][2])
    knuckles = {False: knuckles_dry_rgb(), True: knuckles_water_rgb(zone_id) if water else None}
    result = {}
    for character in ['sonic', *CHARACTERS]:
        art = lib.common_frame_art('monitor', ONEUP_FRAME, monitor_art(character))
        width, height, pixels, pivot = lib.render_mapping(art, frames[ONEUP_FRAME], 0)
        names = []
        for wet, palette in enumerate(pals):
            palette = character_palette(palette, character, knuckles[bool(wet)])
            rgba = lib.rgba_bytes(pixels, palette)
            suffix = '-wet' if wet else ''
            if character == 'sonic':
                assert own[f'monitor-{ONEUP_FRAME}{suffix}']['rgbaSha256'] == lib.sha(rgba), (zone, wet)
                continue
            name = f'{zone}-oneup-{character}{suffix}'
            images.append(record(name, width, height, pivot, lib.png_bytes(width, height, pixels, palette), rgba,
                                 kind='monitor', frame=ONEUP_FRAME, wet=bool(wet), character=character, zone=zone,
                                 sourceArt=[MONITOR_ART, ICONS[character]], sourceMapping=lib.COMMON_SPECS['monitor'][2],
                                 sourcePalette=[normal, water] if character == 'tails' else [normal, water, KNUCKLES_PALETTE, WATER_KNUX],
                                 sourceRoutine='sonic3k.asm:Map_Monitor frame 2 / PLC_07 & PLC_05 at ArtTile_PlayerLifeIcon'))
            names.append(name)
        if character != 'sonic':
            result[character] = names
    return result


# one angel island 1-up pose's drawn art for a character, as (the patch index or None, the pose's image ref, the
# full-size rgba) in the order intake_objects.py build_native_library emits it: each scene's dry base, the full-screen
# wet image & each cut's patch
def aiz_art(intake, pose, character, knuckles):
    act, width, height = pose['act'], pose['width'], pose['height']
    frames, _ = lib.mapping_frames(intake.COMMON_MAPPINGS['monitor'])
    pieces = frames[ONEUP_FRAME] if pose['kind'] == 'monitor' else frames[ONEUP_FRAME][:1]
    art = lib.common_frame_art('monitor', ONEUP_FRAME, monitor_art(character))
    full_width, _, pixels, _ = lib.render_mapping(art, pieces, 0)
    indexed = lib.crop(pixels, full_width, pose['sourceBox']['crop'])
    assert character != 'sonic' or lib.sha(indexed) == pose['indexedSha256'], pose['key']
    pair = intake.palette_pair(act)
    dry, wet = (character_palette(palette, character, rgb) for palette, rgb in zip(pair, knuckles))
    configs = {'normal': (pair[0], [])}
    for config in intake.scene_palette_configurations(act):
        if config['name'] in configs:
            configs['source-' + config['name']] = configs[config['name']]
        configs[config['name']] = (config['palette'], config['banks'])
    drawn = []
    for scene, orientations in pose['dry'].items():
        palette, banks = configs[scene]
        active = {index for bank in banks for index in bank['indices']}
        assert list(orientations) == ['normal'] and not orientations['normal']['banks'] and not active & set(indexed)
        drawn.append((None, orientations['normal']['base'], lib.rgba_bytes(indexed, character_palette(palette, character, knuckles[0]))))
    if pose['water']['enabled']:
        assert list(pose['water']['orientations']) == ['normal'] and list(pose['water']['orientations']['normal']) == ['normal']
        water = pose['water']['orientations']['normal']['normal']
        drawn.append((None, water['fullScreenWet'], lib.rgba_bytes(indexed, wet)))
        patch_pixels = intake.water_pixels(indexed, act, False, [('normal', dry, wet)], wet)
        assert len(water['patches']) == height - water['firstCut']
        drawn += [(patch, ref, intake.water.wet_overlay_rgba(patch_pixels, width, height, wet, act, cut))
                  for patch, (ref, cut) in enumerate(zip(water['patches'], range(water['firstCut'], height)))]
    return drawn


# each sonic image a 1-up pose draws is the catalog's own (same rgba & size), so the twins replay the intake exactly
def aiz_check(intake, pose, records, sonic):
    for _, ref, rgba in sonic:
        shape = intake.canonical_shape(pose['width'], pose['height'], rgba, pose['pivot'])
        assert (shape is None) == (ref is None), pose['key']
        if ref is not None:
            image = records[ref['image']]
            assert [image['rgbaSha256'], image['width'], image['height']] == [lib.sha(shape['rgba']), shape['width'], shape['height']], ref


def aiz_slots(intake, poses, records):
    """Each slot of angel island's 1-up poses whose art changes w/ the face, w/ each character's canonical shape.

    A dry base or full-screen wet image is keyed ('image', sonic image) & a cut's patch ('patch', pose key, index),
    since one sonic patch image serves cuts whose twins differ (the face's colours reach the water's transition rows
    later than sonic's). A shape is intake_objects.py canonical_shape's, None where the character draws nothing.
    """
    knuckles = (knuckles_dry_rgb(), knuckles_water_rgb(0))
    slots = {}
    for pose in poses:
        sonic = aiz_art(intake, pose, 'sonic', knuckles)
        aiz_check(intake, pose, records, sonic)
        drawn = {character: aiz_art(intake, pose, character, knuckles) for character in CHARACTERS}
        for i, (patch, ref, sonic_rgba) in enumerate(sonic):
            if all(drawn[character][i][2] == sonic_rgba for character in CHARACTERS):
                continue
            assert ref is not None or patch is not None, pose['key']
            key = ('image', ref['image']) if patch is None else ('patch', pose['key'], patch)
            shapes = {character: intake.canonical_shape(pose['width'], pose['height'], drawn[character][i][2], pose['pivot'])
                      for character in CHARACTERS}
            entry = {'image': ref and ref['image'], **shapes}
            kept = slots.setdefault(key, entry)
            assert kept == entry, key
    return slots


# a twin's image record, one per distinct image & character, named in first-seen order
def aiz_image(intake, images, names, character, shape):
    width, height, rgba = shape['width'], shape['height'], shape['rgba']
    unique = (character, lib.sha(rgba), width, height)
    if unique not in names:
        names[unique] = f'aiz-oneup-{character}-{sum(name[0] == character for name in names) + 1:02d}'
        images.append(record(names[unique], width, height, shape['pivot'], intake.water.rgba_png_bytes(width, height, rgba), rgba,
                             kind='monitor', frame=ONEUP_FRAME, character=character, zone='angel-island',
                             sourceArt=[MONITOR_ART, ICONS[character]], sourceMapping=intake.COMMON_MAPPINGS['monitor'],
                             sourceRoutine='zones/angel-island/intake/intake_objects.py build_native_library on the life icon & line 0'))
    return names[unique]


# angel island's twins of player 1's face, which its native draw swaps in (zones/angel-island/objects/native_draw.py
# oneup_twins): the image slots & the patch slots (aiz_slots), each w/ its tails & knuckles image & source offset
def aiz_twins(images):
    intake = lib.load_module(lib.PROJECT / 'zones/angel-island/intake/intake_objects.py')
    catalog = zone_catalog('angel-island', 'media-catalog.json.gz')
    records = {item['name']: item for item in [*catalog['objects'], *catalog['act2']['objects']]}
    library_poses = catalog['nativeObjects']['poses']
    poses = [pose for pose in library_poses if pose['frame'] == ONEUP_FRAME and (pose['act'], pose['kind']) in AIZ_POSES]
    assert len(poses) == len(AIZ_POSES)
    slots = aiz_slots(intake, poses, records)
    # * an image slot's sonic image belongs to the 1-up poses alone, so its swap by component reaches no other art
    swapped = {key[1] for key in slots if key[0] == 'image'}
    assert not {text for pose in library_poses if pose not in poses for text in json.dumps(pose).split('"') if text in swapped}
    result, names = {'images': [], 'patches': []}, {}
    for key, entry in sorted(slots.items(), key=lambda item: [str(part) for part in item[0]]):
        item = {'image': entry['image']} if key[0] == 'image' else {'pose': key[1], 'patch': key[2]}
        for character in CHARACTERS:
            shape = entry[character]
            item[character] = shape and {'name': aiz_image(intake, images, names, character, shape), 'offset': shape['sourceLocalOffset']}
        result['images' if key[0] == 'image' else 'patches'].append(item)
    return result


def main():
    images = []
    zones = {zone: table_zone(zone, images) for zone in TABLE_ZONES}
    twins = aiz_twins(images)
    # the run owns assets/player/oneup, so a png it no longer writes is stale
    written = {lib.PROJECT / item['path'] for item in images}
    for stale in sorted(set(OUT.glob('*.png')) - written):
        stale.unlink()
    section = {'zones': zones, 'twins': {'angel-island': twins}, 'images': images,
               'sources': [{'id': 'skdisasm', 'repository': 'https://github.com/sonicretro/skdisasm', 'commit': lib.COMMIT,
                            'credit': 'SEGA / Sonic Team; preserved by the Sonic Retro disassembly contributors'}]}
    lib.update_character_section(CATALOG, 'oneUp', section)
    print({'images': len(images), 'zones': {zone: sum(len(names) for names in value.values()) for zone, value in zones.items()},
           'aizTwins': {slot: len(items) for slot, items in twins.items()}})


if __name__ == '__main__':
    main()
