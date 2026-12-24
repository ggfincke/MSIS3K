# zones/hydrocity/intake/intake.py
# hydrocity's media passes over the shared sonic 3 intake library, run by tools/media/prepare-assets.py --zone hydrocity
import json
import struct
import time

import s3k_assets as lib

COMMON, LEVEL = 'General/Sprites', 'Levels/HCZ'
# each kind's palette line & art byte offset
OBJECT_ART = lib.read_original('zones/hydrocity/intake/intake.py', 'OBJECT_ART', dict)
# the common kinds sit at their places in this list, which is the act 1 object entry order
OBJECT_SPECS = [
    ('blastoid', f'{COMMON}/Blastoid/Blastoid.kosm', f'{COMMON}/Blastoid/Map - Blastoid.asm', *OBJECT_ART['blastoid']),
    ('buggernaut', f'{COMMON}/Buggernaut/Buggernaut.nem', f'{COMMON}/Buggernaut/Map - Buggernaut.asm', *OBJECT_ART['buggernaut']),
    ('turbo-spiker', f'{COMMON}/Turbo Spiker/Turbo Spiker.kosm', f'{COMMON}/Turbo Spiker/Map - Turbo Spiker.asm', *OBJECT_ART['turbo-spiker']),
    ('mega-chopper', f'{COMMON}/Mega Chopper/Mega Chopper.kosm', f'{COMMON}/Mega Chopper/Map - Mega Chopper.asm', *OBJECT_ART['mega-chopper']),
    ('pointdexter', f'{COMMON}/Pointdexter/Pointdexter.kosm', f'{COMMON}/Pointdexter/Map - Pointdexter.asm', *OBJECT_ART['pointdexter']),
    lib.COMMON_SPECS['ring'],
    lib.COMMON_SPECS['checkpoint'],
    ('bubbler', f'{COMMON}/Bubbles/Bubbles.nem', f'{COMMON}/Bubbles/Map - Bubbler.asm', *OBJECT_ART['bubbler']),
    lib.COMMON_SPECS['explosion'],
    ('fan', f'{LEVEL}/Nemesis Art/Misc Art.nem', f'{LEVEL}/Misc Object Data/Map - Fan.asm', *OBJECT_ART['fan']),
    ('large-fan', f'{LEVEL}/KosinskiM Art/Large Fan.kosm', f'{LEVEL}/Misc Object Data/Map - Large Fan.asm', *OBJECT_ART['large-fan']),
    ('handwheel', f'{LEVEL}/Nemesis Art/Misc Art.nem', f'{LEVEL}/Misc Object Data/Map - Hand Launcher.asm', *OBJECT_ART['handwheel']),
    ('platform', f'{LEVEL}/Nemesis Art/Misc Art.nem', f'{LEVEL}/Misc Object Data/Map - Floating Platform.asm', *OBJECT_ART['platform']),
    ('bar', f'{LEVEL}/Nemesis Art/Misc Art.nem', f'{LEVEL}/Misc Object Data/Map - Breakable Bar.asm', *OBJECT_ART['bar']),
    ('block', f'{LEVEL}/Nemesis Art/Misc Art.nem', f'{LEVEL}/Misc Object Data/Map - Block.asm', *OBJECT_ART['block']),
    ('button', f'{LEVEL}/Nemesis Art/Button.nem', f'{LEVEL}/Misc Object Data/Map - Button.asm', *OBJECT_ART['button']),
    ('conveyor-spike', f'{LEVEL}/Nemesis Art/Spike Ball.nem', f'{LEVEL}/Misc Object Data/Map - Conveyor Spike.asm', *OBJECT_ART['conveyor-spike']),
    ('water-rush', f'{LEVEL}/Nemesis Art/Water Rush.nem', f'{LEVEL}/Misc Object Data/Map - Water Rush.asm', *OBJECT_ART['water-rush']),
    ('water-rush-block', f'{LEVEL}/Nemesis Art/Misc Art.nem', f'{LEVEL}/Misc Object Data/Map - Water Rush Block.asm', *OBJECT_ART['water-rush-block']),
    ('water-wall-debris', f'{LEVEL}/KosinskiM Art/Geyser Horizontal.kosm', f'{LEVEL}/Misc Object Data/Map - Water Wall Debris.asm', *OBJECT_ART['water-wall-debris']),
    ('wave-splash', f'{LEVEL}/Nemesis Art/Wave Splash.nem', f'{LEVEL}/Misc Object Data/Map - Wave Splash.asm', *OBJECT_ART['wave-splash']),
    ('water-splash', f'{LEVEL}/Animated Tiles/Water Splash.unc', f'{LEVEL}/Misc Object Data/Map - Water Splash.asm', *OBJECT_ART['water-splash']),
    ('water-splash-2', f'{LEVEL}/Animated Tiles/Water Splash 2.unc', f'{LEVEL}/Misc Object Data/Map - Water Splash 2.asm', *OBJECT_ART['water-splash-2']),
    ('big-shaker', f'{LEVEL}/Nemesis Art/Miniboss.nem', f'{LEVEL}/Misc Object Data/Map - Miniboss.asm', *OBJECT_ART['big-shaker']),
]
# the sonic 3 rips the zone's cues play (ids from sonic3k.constants.asm); a later admission goes last, where refresh appends it
SFX_NAMES = lib.read_original('zones/hydrocity/intake/intake.py', 'SFX_NAMES', dict)
# the spring, ring & bubbler animation scripts' poses in play order
SPRING_UP = lib.read_original('zones/hydrocity/intake/intake.py', 'SPRING_UP', list)
SPRING_HORIZONTAL = lib.read_original('zones/hydrocity/intake/intake.py', 'SPRING_HORIZONTAL', list)
SPRING_DIAGONAL = lib.read_original('zones/hydrocity/intake/intake.py', 'SPRING_DIAGONAL', list)
BUBBLE_GROW = lib.read_original('zones/hydrocity/intake/intake.py', 'BUBBLE_GROW', list)
OBJECT_LOOPS = lib.read_original('zones/hydrocity/intake/intake.py', 'OBJECT_LOOPS', dict)
# the looped mp3 tracks whose sample count is one VGM loop, checked by --refresh-records: none since the music is the
# rom render's (reference/s3k/music-rom), whose pieces refresh checks against music-rom.json
VGMS = {}
TRANSFORMATIONS = lib.read_original('zones/hydrocity/intake/intake.py', 'TRANSFORMATIONS', list)


def decoded_dir(act):
    return lib.PROJECT / f'reference/hydrocity/decoded/act{act}'


def palettes(act=1):
    return lib.palettes(f'{LEVEL}/Palettes/{act}.bin', f'{LEVEL}/Palettes/Act {act} Water.bin')


# the palette indices & phase order AnPal_HCZ1's waterfall cycle records, & the indices as a set
WATERFALL = lib.read_original('zones/hydrocity/intake/intake.py', 'WATERFALL', dict)
WATERFALL_COLOURS = lib.read_original('zones/hydrocity/intake/intake.py', 'WATERFALL_COLOURS', set)


# AnPal_HCZ1 rotates the waterfall colours
def waterfall_cycle(pixels, phase):
    return lib.palette_cycle(pixels, phase, 35, 4)


# sonic3k.asm sub_6AC48 copies a word_6ACD4 row into normal line 1 on each tick of the $20 hit cooldown (s3.asm
# sub_48A8C / word_48B18): the flash row on even ticks, the restore row on odd ones, and the restore row stays once the
# cooldown ends, so from the first hit on colour 4 keeps the row's, not Miniboss.bin's; the water palette is untouched
BOSS_COLOURS = lib.read_original('zones/hydrocity/intake/intake.py', 'BOSS_COLOURS', list)
BOSS_ROWS = lib.read_original('zones/hydrocity/intake/intake.py', 'BOSS_ROWS', dict)


def boss_palettes(pals, row=None):
    result = []
    for wet, palette in enumerate(pals):
        data = bytearray(palette)
        words = list(struct.unpack('>16H', lib.source(f'{LEVEL}/Palettes/Miniboss' + (' Water' if wet else '') + '.bin')))
        if row and not wet:
            for index, value in zip(BOSS_COLOURS, BOSS_ROWS[row]):
                words[index] = value
        for index, word in enumerate(words):
            data[(16 + index) * 3:(17 + index) * 3] = bytes([((word >> 1) & 7) * 255 // 7, ((word >> 5) & 7) * 255 // 7, ((word >> 9) & 7) * 255 // 7])
        result.append(bytes(data))
    return result


def prepare_boss_assets(pals):
    art_source = f'{LEVEL}/Nemesis Art/Miniboss.nem'
    mapping_source = f'{LEVEL}/Misc Object Data/Map - Miniboss.asm'
    art = lib.decompress(art_source)
    frames, _ = lib.mapping_frames(mapping_source)
    normal, flashed = boss_palettes(pals), boss_palettes(pals, 'flash')
    lib.CATALOG['objects'] = [item for item in lib.CATALOG['objects'] if item['kind'] != 'big-shaker']
    for frame, pieces in enumerate(frames):
        width, height, pixels, pivot = lib.render_mapping(art, pieces, 0 if 14 <= frame <= 21 else 1)
        for wet in [False, True]:
            for flash in [False, True]:
                name = f'big-shaker-{frame}' + ('-wet' if wet else '') + ('-flash' if flash else '')
                lib.emit('objects', name, width, height, pixels, (flashed if flash else normal)[int(wet)], pivot, kind='big-shaker', frame=frame, wet=wet, sourceArt=art_source, sourceMapping=mapping_source, sourcePalette=f'{LEVEL}/Palettes/Miniboss' + (' Water' if wet else '') + '.bin', **({'paletteVariant': 'boss-flash', 'paletteRoutine': 's3.asm:sub_48A8C / word_48B18; wet palette retained'} if flash else {}))
    lib.CATALOG['objectIntakeGaps'] = [item for item in lib.CATALOG.get('objectIntakeGaps', []) if item['kind'] != 'big-shaker']
    art_source = f'{COMMON}/Boss Explosion/Boss Explosion.nem'
    mapping_source = f'{COMMON}/Boss Explosion/Map - Boss Explosion.asm'
    art = lib.decompress(art_source)
    frames, _ = lib.mapping_frames(mapping_source)
    lib.CATALOG['objects'] = [item for item in lib.CATALOG['objects'] if item['kind'] != 'boss-explosion']
    for frame, pieces in enumerate(frames):
        lib.emit_object('boss-explosion', frame, art, pieces, pals, sourceArt=art_source, sourceMapping=mapping_source)


# the splash poses each stream their own bank of the uncompressed art
def object_frame_art(kind, frame, art):
    if kind == 'water-splash' and frame < 4:
        return art[frame * 768:(frame + 1) * 768]
    if kind == 'water-splash-2' and frame < 5:
        return art[frame * 384:(frame + 1) * 384]
    return lib.common_frame_art(kind, frame, art)


def prepare_objects(pals):
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs(OBJECT_SPECS, pals, object_frame_art)


# the giant ring (ObjSlot_SSEntryRing, ArtTile_Explosion line 1) & its flash (ObjSlot_SSEntryFlash, ArtTile_Player_1 line 1)
# load each pose through their object dplcs: (kind, uncompressed art, mapping, dplc)
GIANT_RING_SPECS = [
    ('giant-ring', f'{COMMON}/SS Entry/Entry Ring.unc', f'{COMMON}/SS Entry/Map - Entry Ring.asm', f'{COMMON}/SS Entry/DPLC - Special Stage Entry Ring.asm'),
    ('giant-ring-flash', f'{COMMON}/SS Entry/Entry Flash.unc', f'{COMMON}/SS Entry/Map - Entry Flash.asm', f'{COMMON}/SS Entry/DPLC - Special Stage Entry Flash.asm'),
]


# * the rings are drawn dry only, so every placed ring must sit wholly above the water at any camera x that shows it;
# DynamicWaterHeight_HCZ<act> lists (height | $8000, camera x bound) pairs, the first bound above camera x applying
def assert_giant_rings_dry():
    for act, table in [(1, 'word_5324'), (2, 'word_5344')]:
        values = lib.asm_table(table)
        steps = [(values[i] & 0x7FFF, values[i + 1]) for i in range(0, len(values), 2)]
        step = lambda camera_x: next(i for i, (_, bound) in enumerate(steps) if bound > camera_x)
        rings = [o for o in json.loads((decoded_dir(act) / 'objects.json').read_text()) if o['label'] == 'Obj_SSEntryRing']
        assert rings, act
        for ring in rings:
            # the widest view (840 px) shows the ring from camera x ring - 840 up to the ring itself; 32 px is half the
            # tallest pose
            heights = [height for height, _ in steps[step(ring['x'] - 840):step(ring['x']) + 1]]
            assert ring['y'] + 32 <= min(heights), (act, ring, heights)


# one dry costume a pose on level palette line 1, appended after every other act 1 object so earlier costumes keep their
# index; act 2's line 1 matches act 1's, so both acts draw these
def prepare_giant_rings(pals):
    assert_giant_rings_dry()
    for kind, art_source, mapping_source, dplc_source in GIANT_RING_SPECS:
        art, (mappings, _), loads = lib.source(art_source), lib.mapping_frames(mapping_source), lib.dplc_frames(dplc_source, object_format=True)
        for frame, pieces in enumerate(mappings):
            width, height, pixels, pivot = lib.render_mapping(lib.dplc_art(art, loads[frame], object_format=True), pieces, 1)
            lib.emit('objects', f'{kind}-{frame}', width, height, pixels, pals[0], pivot, kind=kind, frame=frame, wet=False, sourceArt=art_source, sourceMapping=mapping_source, sourceDplc=dplc_source, sourceRoutine='s3.asm:' + ('ObjSlot_SSEntryRing / AniRaw_SSEntryRing' if kind == 'giant-ring' else 'ObjSlot_SSEntryFlash / AniRaw_SSEntryFlash'))


# the animals a defeat frees & their score (s3k_assets emit_animals): PLC_Animals_HCZ's Rabbit (type 0, Map_Animals5)
# & Seal (type 3, Map_Animals4), dry & wet on line 0, which neither the intro set nor the waterfall cycle touches;
# appended after every other act 1 object so earlier costumes keep their index, where refresh appends them too
def prepare_animals(pals):
    excluded = lib.emit_animals([('Rabbit', 'Map - Animals 5.asm'), ('Seal', 'Map - Animals 4.asm')], pals, ('dry', 'wet'), 'sonic3k.asm:PLC_Animals_HCZ / byte_2C7BA / Obj_Animal')
    lib.CATALOG['excludedMappingFrames'].append(excluded)


# a dry post-hit costume for each big shaker pose the restore row recolours, appended after every other act 1 object so
# earlier costumes keep their index & linked from its pose as paletteVariants['boss-hit']; the poses it leaves alone
# draw their normal costume after a hit too
def prepare_boss_hit(pals):
    art_source = f'{LEVEL}/Nemesis Art/Miniboss.nem'
    mapping_source = f'{LEVEL}/Misc Object Data/Map - Miniboss.asm'
    art = lib.decompress(art_source)
    frames, _ = lib.mapping_frames(mapping_source)
    normal, hit = boss_palettes(pals)[0], boss_palettes(pals, 'hit')[0]
    for frame, pieces in enumerate(frames):
        width, height, pixels, pivot = lib.render_mapping(art, pieces, 0 if 14 <= frame <= 21 else 1)
        if lib.rgba_bytes(pixels, hit) != lib.rgba_bytes(pixels, normal):
            twin = lib.emit('objects', f'big-shaker-{frame}-hit', width, height, pixels, hit, pivot, kind='big-shaker', frame=frame, wet=False, sourceArt=art_source, sourceMapping=mapping_source, sourcePalette=f'{LEVEL}/Palettes/Miniboss.bin', paletteVariant='boss-hit', paletteRoutine='sonic3k.asm:sub_6AC48 / word_6ACD4 restore row (s3.asm:sub_48A8C / word_48B18); wet palette retained')
            next(item for item in lib.CATALOG['objects'] if item['name'] == f'big-shaker-{frame}').setdefault('paletteVariants', {})['boss-hit'] = twin['name']


# each animated bank's first vram tile & tile count, & act 2's line banks' first tile & source byte ranges
TILE_BANKS = lib.read_original('zones/hydrocity/intake/intake.py', 'TILE_BANKS', dict)
LINE_BANKS = lib.read_original('zones/hydrocity/intake/intake.py', 'LINE_BANKS', dict)


# the shared nine-pose pulse plus act 1's background banks & water, or act 2's water & line banks
def terrain_tiles(main_frame=0, pulse_frame=0, act=1):
    banks = f'{LEVEL}/Animated Tiles/'
    replacements = [lib.animated(banks + '0.unc', *TILE_BANKS['pulse'], pulse_frame), lib.animated(banks + 'Act1 Upper BG 1.unc', *TILE_BANKS['upper-1'], 0), lib.animated(banks + 'Act1 Upper BG 2.unc', *TILE_BANKS['upper-2'], 0), lib.animated(banks + 'Act1 Lower BG 1.unc', *TILE_BANKS['lower-1'], 0), lib.animated(banks + 'Act1 Lower BG 2.unc', *TILE_BANKS['lower-2'], 0), lib.animated(banks + 'Act1 0.unc', *TILE_BANKS['main'], main_frame)]
    # AnimateTiles_HCZ2 slides these background line banks w/ the parallax offsets; keep the zero-offset dma
    # * Act2 4 at offset zero sends its last six tiles first (word_26F46)
    if act == 2:
        replacements = [lib.animated(banks + '0.unc', *TILE_BANKS['pulse'], pulse_frame), lib.animated(banks + 'Act2 0.unc', *TILE_BANKS['act2-main'], main_frame), (banks + 'Act2 1.unc', *LINE_BANKS['Act2 1']), (banks + 'Act2 2.unc', *LINE_BANKS['Act2 2']), (banks + 'Act2 3.unc', *LINE_BANKS['Act2 3']), (banks + 'Act2 4.unc', *LINE_BANKS['Act2 4'])]
    return lib.terrain_tiles(f'{LEVEL}/Tiles/Primary.kosm', f'{LEVEL}/Tiles/Act {act} Secondary.kosm', replacements)


def render_chunks(tiles, act=1):
    return lib.render_chunks(tiles, [f'{LEVEL}/Blocks/Primary.kos', f'{LEVEL}/Blocks/Act {act} Secondary.kos'], [f'{LEVEL}/Chunks/Primary.kos', f'{LEVEL}/Chunks/Act {act} Secondary.kos'])


# an act 1 chunk pass's frame 0, its three banks (each bank's frames w/ the others at frame 0) & its rendered frame at
# tick t (the oracle, from the combined timeline)
def act1_pass(renders, chunk_id, priority):
    banks = [
        {'bank': 'main', 'frames': [renders[(k, 0)][chunk_id][priority] for k in range(3)], 'order': MAIN_ORDER, 'durations': MAIN_DURATIONS},
        {'bank': 'pulse', 'frames': [renders[(0, k)][chunk_id][priority] for k in range(9)], 'order': PULSE_ORDER, 'durations': PULSE_DURATIONS},
        {'bank': 'cycle', 'frames': [waterfall_cycle(renders[(0, 0)][chunk_id][priority], k) for k in range(4)], 'order': WATERFALL['order'], 'durations': [8] * 4},
    ]
    return renders[(0, 0)][chunk_id][priority], banks, lambda t: waterfall_cycle(renders[(MAIN_TICKS[t % 8], PULSE_TICKS[t % 48])][chunk_id][priority], t // 8 % 4)


# act 1's chunk passes as 32 px cells over three banks: AniPLC_HCZ1's water (3 frames over 8 ticks) & the shared pulse
# (48 ticks), and AnPal_HCZ1's waterfall cycle (4 phases over 32), proven over their 96-tick common period; then the
# background as the full reference image & 512x32 strips on that 96-tick cycle
def prepare_terrain(pals):
    layout = json.loads((decoded_dir(1) / 'layout.json').read_text())
    used = sorted(set(n for row in layout['foreground']['rows'] for n in row))
    assert len(PULSE_TICKS) == 48 and len(MAIN_TICKS) == 8 and len(ACT2_MAIN_TICKS) == 16
    combinations = [(MAIN_TICKS[tick % 8], PULSE_TICKS[tick % 48], tick // 8 % 4) for tick in range(96)]
    timeline_keys = {combo[:2] for combo in combinations}
    renders = {key: render_chunks(terrain_tiles(*key)) for key in sorted(timeline_keys | {(k, 0) for k in range(3)} | {(0, p) for p in range(9)})}
    prepare_cells(1, pals, renders, used)
    width, height, buf = lib.background_pixels(renders[(0, 0)], layout['background'])
    for wet in [False, True]:
        lib.emit('background', f'background-{"wet" if wet else "dry"}', width, height, buf, pals[int(wet)], {'x': 0, 'y': 0}, wet=wet, frame=0, strip=None, runtimeImport=False, transparent=False)
    bg_renders = {combo: lib.background_pixels(renders[combo], layout['background'])[2] for combo in sorted(timeline_keys)}
    width = 512
    for strip in range(32):
        for wet in [False, True]:
            names = []
            unique_images = {}
            for combo in combinations:
                pixels = waterfall_cycle(bg_renders[combo[:2]][strip * 32 * width:(strip + 1) * 32 * width], combo[2])
                key = lib.sha(pixels)
                if key not in unique_images:
                    frame = len(unique_images)
                    name = f'background-strip-{strip:02d}-{"wet" if wet else "dry"}' + (f'-a{frame}' if frame else '')
                    item = lib.emit('background', name, width, 32, pixels, pals[int(wet)], {'x': 0, 'y': 0}, wet=wet, strip=strip, frame=frame, transparent=False)
                    unique_images[key] = item
                names.append(unique_images[key]['name'])
            if len(unique_images) > 1:
                next(iter(unique_images.values()))['animation'] = {'periodTicks': 96, 'frames': names, 'durationsTicks': [1] * 96}
    lib.CATALOG['animations']['terrain'] = {'source': 's3.asm:AniPLC_HCZ1', 'periodTicks': 96, 'mainWater': {'tileStart': TILE_BANKS['main'][0], 'tileCount': TILE_BANKS['main'][1], 'frames': MAIN_ORDER, 'durationsTicks': MAIN_DURATIONS}, 'pulse': {'tileStart': TILE_BANKS['pulse'][0], 'tileCount': TILE_BANKS['pulse'][1], 'frames': PULSE_ORDER, 'durationsTicks': PULSE_DURATIONS}, 'waterfallPalette': {'source': 's3.asm:AnPal_HCZ1', 'indices': WATERFALL['indices'], 'frames': WATERFALL['order'], 'durationsTicks': [8] * 4, 'note': 'ordinary level rate; original boss speed-up is controlled by the boss state'}, 'banks': [
        {'bank': 'main', 'kind': 'tiles', 'tileStart': TILE_BANKS['main'][0], 'tileCount': TILE_BANKS['main'][1], 'frames': MAIN_ORDER, 'durationsTicks': MAIN_DURATIONS, 'periodTicks': 8, 'source': 's3.asm:AniPLC_HCZ1'},
        {'bank': 'pulse', 'kind': 'tiles', 'tileStart': TILE_BANKS['pulse'][0], 'tileCount': TILE_BANKS['pulse'][1], 'frames': PULSE_ORDER, 'durationsTicks': PULSE_DURATIONS, 'periodTicks': 48, 'source': 's3.asm:AniPLC_HCZ1'},
        {'bank': 'cycle', 'kind': 'palette', 'indices': WATERFALL['indices'], 'frames': WATERFALL['order'], 'durationsTicks': [8] * 4, 'periodTicks': 32, 'source': 's3.asm:AnPal_HCZ1'},
    ]}
    lib.CATALOG['status'] = 'terrain and background prepared; object/audio intake continues'


# the bridge's, still sprites' & water wall's palette lines, & the still sprite poses act 1 places
EXTRA_LINES = lib.read_original('zones/hydrocity/intake/intake.py', 'EXTRA_LINES', dict)
STILL_FRAMES = lib.read_original('zones/hydrocity/intake/intake.py', 'STILL_FRAMES', list)


# the common monitor, spring & spikes, then hydrocity's bridge, still sprites & water wall
def prepare_extra_objects(pals):
    terrain_art = bytearray()
    for tile in terrain_tiles():
        terrain_art.extend(tile[i] * 16 + tile[i + 1] for i in range(0, 64, 2))
    common_failures = lib.render_object_specs([lib.COMMON_SPECS[kind] for kind in ['monitor', 'spring', 'spikes']], pals)
    assert not common_failures
    specs = [
        ('bridge', None, f'{LEVEL}/Misc Object Data/Map - Collapsing Bridge.asm', EXTRA_LINES['bridge']),
        ('still-sprite', None, 'Levels/Misc/Map - Still Sprites S3.asm', EXTRA_LINES['still-sprite']),
        ('water-wall', f'{LEVEL}/KosinskiM Art/Geyser Horizontal.kosm', f'{LEVEL}/Misc Object Data/Map - Waterfall.asm', EXTRA_LINES['water-wall']),
    ]
    for kind, art_source, mapping_source, palette in specs:
        art = lib.decompress(art_source) if art_source else bytes(terrain_art[32:])
        frames, _ = lib.mapping_frames(mapping_source)
        for frame, pieces in enumerate(frames):
            if kind == 'still-sprite' and frame not in STILL_FRAMES:
                continue
            frame_art, frame_palette, frame_source = art, palette, art_source
            if kind == 'water-wall':
                if frame == 1:
                    frame_source = f'{LEVEL}/KosinskiM Art/Geyser Vertical.kosm'
                    frame_art = lib.decompress(frame_source)
                elif frame >= 2:
                    frame_art = art[1536:]
                    if frame >= 8:
                        frame_palette = 1
            lib.emit_object(kind, frame, frame_art, pieces, pals, frame_palette, sourceArt=frame_source or 'HCZ combined tile art at byte 32', sourceMapping=mapping_source)
    lib.CATALOG['excludedMappingFrames'] = [
        {'kind': 'bubbler', 'frames': list(range(9, 19)) + list(range(32, 42)), 'reason': 'air-countdown digits use dynamic VRAM art (ArtUnc_AirCountdown at ArtTile_DashDust); the engine catalog holds them for every zone (tools/media/prepare-engine-assets.py)'},
        {'kind': 'platform', 'frames': [1], 'reason': 'Act 2 block platform; not placed in Act 1'},
    ]
    # a gap leaves the catalog only when its frame is an excluded one
    excluded = {(item['kind'], frame) for item in lib.CATALOG['excludedMappingFrames'] for frame in item['frames']}
    lib.CATALOG['objectIntakeGaps'] = [g for g in lib.CATALOG['objectIntakeGaps'] if (g['kind'], g['frame']) not in excluded]


# an act's AniPLC banks from its decoded level, by vram tile: each frame's tile offset over the bank's tile count & its
# ticks, duration + 1 since AnimateTiles_DoAniPLC counts the byte down past zero (a global duration >= 0 overrides the
# frames')
def aniplc(act):
    banks = {}
    for bank in json.loads((decoded_dir(act) / 'level.json').read_text())['animatedTiles']['declarations']:
        banks[bank['vramTile']] = ([offset // bank['tiles'] for offset, _ in bank['frameData']], [(bank['duration'] if bank['duration'] >= 0 else duration) + 1 for _, duration in bank['frameData']])
    return banks


def ticks_of(order, durations):
    return [frame for frame, duration in zip(order, durations) for _ in range(duration)]


# AniPLC_HCZ1's water at $30C (3 frames over 8 ticks) & the nine-pose pulse at $115 both acts share (16 steps over 48
# ticks); AniPLC_HCZ2's water at $25E (4 frames over 16)
(MAIN_ORDER, MAIN_DURATIONS), (PULSE_ORDER, PULSE_DURATIONS) = aniplc(1)[0x30C], aniplc(1)[0x115]
(ACT2_MAIN_ORDER, ACT2_MAIN_DURATIONS), ACT2_PULSE = aniplc(2)[0x25E], aniplc(2)[0x115]
assert ACT2_PULSE == (PULSE_ORDER, PULSE_DURATIONS)
PULSE_TICKS, MAIN_TICKS = ticks_of(PULSE_ORDER, PULSE_DURATIONS), ticks_of(MAIN_ORDER, MAIN_DURATIONS)


# HCZ1_Resize's opening palette: its colours, the camera bounds that set & clear it, & its indices as a set
INTRO_EVENT = lib.read_original('zones/hydrocity/intake/intake.py', 'INTRO_EVENT', dict)
INTRO_COLOURS = lib.read_original('zones/hydrocity/intake/intake.py', 'INTRO_COLOURS', set)


def prepare_palette_variants(pals):
    intro = bytearray(pals[0])
    for index, word in zip(INTRO_EVENT['indices'], INTRO_EVENT['words']):
        intro[index * 3:index * 3 + 3] = bytes([((word >> 1) & 7) * 255 // 7, ((word >> 5) & 7) * 255 // 7, ((word >> 9) & 7) * 255 // 7])
    for section in ['terrain', 'background', 'objects']:
        originals = lib.CATALOG[section][:]
        for item in originals:
            pixels = lib.indexed_pixels(item)
            metadata = {key: value for key, value in item.items() if key not in ['name', 'path', 'width', 'height', 'pivot', 'sha256', 'bytes', 'rgbaSha256', 'animation', 'patches']}
            if item['wet'] is False and INTRO_COLOURS & set(pixels):
                name = item['name'] + '-intro'
                lib.emit(section, name, item['width'], item['height'], pixels, intro, item['pivot'], **metadata, paletteVariant='intro', transparent=section != 'background')
                item['paletteVariants'] = {'intro': name}
            if section == 'objects' and WATERFALL_COLOURS & set(pixels):
                names = [item['name']]
                for phase in [1, 2, 3]:
                    name = item['name'] + f'-pal{phase}'
                    lib.emit(section, name, item['width'], item['height'], waterfall_cycle(pixels, phase), pals[int(item['wet'])], item['pivot'], **metadata, paletteCyclePhase=phase)
                    names.append(name)
                item['paletteCycle'] = {'frames': names, 'durationsTicks': [8] * 4, 'source': 's3.asm:AnPal_HCZ1'}
    lib.CATALOG['paletteEvents'] = {'intro': INTRO_EVENT}


# a rip copied byte for byte beside the zone's other sounds
def sfx_record(sound_id, name):
    original, out = lib.SFX / f'S3K_{sound_id}.wav', lib.ZONE / f'assets/sounds/{name}.wav'
    lib.write_atomic(out, original.read_bytes())
    return lib.sound_record(name, out, original, {'soundTestId': sound_id, 'transformation': 'byte-identical copy of original rip'})


def prepare_sounds():
    target = lib.ZONE / 'assets/sounds'
    target.mkdir(parents=True, exist_ok=True)
    # the act track is one driver pass of mus_HCZ1 from the rom render (no intro: the song loops from its start); the
    # miniboss & invincibility are engine tracks (tools/media/prepare-engine-assets.py)
    lib.CATALOG['sounds'].append(lib.rom_music_record('hydrocity-act1', target / 'hydrocity-act1.wav'))
    lib.CATALOG['sounds'] += [sfx_record(sound_id, name) for sound_id, name in SFX_NAMES.items()]


def prepare_animation_metadata():
    lib.CATALOG['animations']['objects'] = {
        'water-splash': {'frames': ['water-splash-' + str(i) for i in range(4)], 'durationsTicks': [8] * 4, 'loop': True, 'source': 's3.asm'},
        'water-skid-splash': {'frames': ['water-splash-2-' + str(i) for i in range(5)], 'durationsTicks': [3] * 5, 'loop': True, 'source': 's3.asm'},
        'ring-spin': {'frames': OBJECT_LOOPS['ring-spin'], 'durationsTicks': [2] * 4, 'loop': True, 'source': 'General/Sprites/Ring/Anim - Ring.asm'},
        'spring-up': {'frames': ['spring-' + str(i) for i in SPRING_UP], 'durationsTicks': [1] * 9, 'loop': False, 'returnFrame': 'spring-0', 'source': 'General/Sprites/Level Misc/Anim - Spring.asm'},
        'spring-horizontal': {'frames': ['spring-' + str(i) for i in SPRING_HORIZONTAL], 'durationsTicks': [1] * 9, 'loop': False, 'returnFrame': 'spring-3', 'source': 'General/Sprites/Level Misc/Anim - Spring.asm'},
        'spring-diagonal': {'frames': ['spring-' + str(i) for i in SPRING_DIAGONAL], 'durationsTicks': [1] * 9, 'loop': False, 'returnFrame': 'spring-7', 'source': 'General/Sprites/Level Misc/Anim - Spring.asm'},
        'checkpoint-spin': {'frames': ['checkpoint-0', 'checkpoint-4'], 'durationsTicks': [4, 4], 'loop': True, 'source': 'General/Sprites/Starpost/Anim - Starpost.asm'},
        'bubbler-idle': {'frames': OBJECT_LOOPS['bubbler-idle'], 'durationsTicks': [16] * 3, 'loop': True, 'source': 'General/Sprites/Bubbles/Anim - Bubbler.asm'},
        'bubble-grow': {'frames': ['bubbler-' + str(i) for i in BUBBLE_GROW], 'durationsTicks': [15] * 5, 'loop': False, 'source': 'General/Sprites/Bubbles/Anim - Bubbler.asm'},
    }
    for meta in lib.CATALOG['animations']['objects'].values():
        lib.source(meta['source'])
    extra = lib.ZONE / 'object-animations.json'
    if extra.exists():
        behavior = json.loads(extra.read_text())
        lib.CATALOG['animations']['objects'].update(behavior['animations'])
        lib.CATALOG['animations']['behaviorSource'] = {'path': lib.rel(extra), 'sha256': lib.sha(extra.read_bytes()), 'source': behavior['source'], 'clock': behavior['clock']}


# AniPLC_HCZ2 holds each of the four water frames for global duration 3 + 1 ticks; w/ the 48-tick pulse the act repeats every 48 ticks
ACT2_MAIN_TICKS = ticks_of(ACT2_MAIN_ORDER, ACT2_MAIN_DURATIONS)
ACT2_TICKS = [(ACT2_MAIN_TICKS[tick % 16], PULSE_TICKS[tick]) for tick in range(48)]


# the timeline's tile sets plus each bank's frames w/ the other bank at frame 0
def act2_chunk_renders():
    return {combo: render_chunks(terrain_tiles(*combo, act=2), act=2) for combo in sorted(set(ACT2_TICKS) | {(k, 0) for k in range(4)} | {(0, k) for k in range(9)})}


# one background costume per distinct image over the act 2 timeline; the first keeps the plain name and carries the timeline
def emit_timeline(section, base, images, width, height, palette, pivot, **metadata):
    names, seen = [], {}
    for pixels in images:
        key = lib.sha(pixels)
        if key not in seen:
            frame = len(seen)
            seen[key] = lib.emit(section, base + (f'-a{frame}' if frame else ''), width, height, pixels, palette, pivot, frame=frame, act=2, **metadata)
        names.append(seen[key]['name'])
    if len(seen) > 1:
        next(iter(seen.values()))['animation'] = {'periodTicks': 48, 'frames': names, 'durationsTicks': [1] * 48}


# an act 2 chunk pass's frame 0, its two banks & its rendered frame at tick t
def act2_pass(renders, chunk_id, priority):
    banks = [
        {'bank': 'main', 'frames': [renders[(k, 0)][chunk_id][priority] for k in range(4)], 'order': ACT2_MAIN_ORDER, 'durations': ACT2_MAIN_DURATIONS},
        {'bank': 'pulse', 'frames': [renders[(0, k)][chunk_id][priority] for k in range(9)], 'order': PULSE_ORDER, 'durations': PULSE_DURATIONS},
    ]
    return renders[(0, 0)][chunk_id][priority], banks, lambda t: renders[ACT2_TICKS[t]][chunk_id][priority]


# act 2's chunk passes as 32 px cells over AniPLC_HCZ2's water (4 frames over 16 ticks) & the shared pulse, proven over
# their 48-tick common period
def prepare_terrain_act2(pals, renders):
    rows = json.loads((decoded_dir(2) / 'layout.json').read_text())['foreground']['rows']
    prepare_cells(2, pals, renders, sorted(set(n for row in rows for n in row)))
    lib.CATALOG['act2']['animations']['terrain'] = {'source': 's3.asm:AniPLC_HCZ2', 'periodTicks': 48, 'mainWater': {'tileStart': TILE_BANKS['act2-main'][0], 'tileCount': TILE_BANKS['act2-main'][1], 'frames': ACT2_MAIN_ORDER, 'durationsTicks': ACT2_MAIN_DURATIONS, 'note': 'zoneanimdecl global duration 3; each frame shows for duration + 1 ticks, as the act 1 per-frame durations do'}, 'pulse': {'tileStart': TILE_BANKS['pulse'][0], 'tileCount': TILE_BANKS['pulse'][1], 'frames': PULSE_ORDER, 'durationsTicks': PULSE_DURATIONS}, 'palette': 'none: AnPal_HCZ2 is rts', 'backgroundLineBanks': {'source': 's3.asm:AnimateTiles_HCZ2', 'banks': {'Act2 1': LINE_BANKS['Act2 1'][0], 'Act2 2': LINE_BANKS['Act2 2'][0], 'Act2 3': LINE_BANKS['Act2 3'][0], 'Act2 4': LINE_BANKS['Act2 4'][0]}, 'note': 'held at the zero-offset DMA; the parallax-driven tile sliding is not reproduced'}, 'banks': [
        {'bank': 'main', 'kind': 'tiles', 'tileStart': TILE_BANKS['act2-main'][0], 'tileCount': TILE_BANKS['act2-main'][1], 'frames': ACT2_MAIN_ORDER, 'durationsTicks': ACT2_MAIN_DURATIONS, 'periodTicks': 16, 'source': 's3.asm:AniPLC_HCZ2'},
        {'bank': 'pulse', 'kind': 'tiles', 'tileStart': TILE_BANKS['pulse'][0], 'tileCount': TILE_BANKS['pulse'][1], 'frames': PULSE_ORDER, 'durationsTicks': PULSE_DURATIONS, 'periodTicks': 48, 'source': 's3.asm:AniPLC_HCZ2'},
    ]}


# the resting water lines of the zone manifest's water (act 1's levels from its drawFrom on, act 2's top & its lowest
# level), each asserted a multiple of 32 so a 32 px cell row is wholly dry or wet
def water_lines():
    water = json.loads((lib.ZONE / 'manifest.json').read_text())['water']
    act1, act2 = water['1'], water['2']
    lines = {1: [level['y'] for level in act1['levels'] if level['fromLeft'] >= act1['drawFrom']], 2: [act2['top'], max(level['y'] for level in act2['levels'])]}
    assert lines[1] and all(line % lib.CELL == 0 for act in lines.values() for line in act), lines
    return lines


# an act's chunk passes as 32 px cells, dry & wet whole (prepare_palette_variants gives act 1's dry cells holding the
# intro colours their twins)
def prepare_cells(act, pals, renders, used):
    lib.cell_table(act, variants=['dry', 'wet'], waterLines=water_lines()[act], wetRule='a cell is wet iff its top (chunk row * 128 + cy * 32) is at or below the resting line, so no cell is mixed')
    variants, pass_of = [('dry', False, pals[0]), ('wet', True, pals[1])], act1_pass if act == 1 else act2_pass
    for chunk_id in used:
        for priority, label in enumerate(['low', 'high']):
            frame0, banks, oracle = pass_of(renders, chunk_id, priority)
            lib.emit_cell_pass('' if act == 1 else 'h2-', frame0, banks, variants, oracle, chunk_id, label, act)


# HCZ2_Deform scrolls each HCZ2_BGDeformIndex group at camera x * k/16, k falling from 8 by one per group;
# HCZ2_BGDeformArray gives the band heights, and its $7FFF band fills the rest of the 1,024-px map
def act2_background_bands():
    heights, index = lib.asm_table('HCZ2_BGDeformArray'), lib.asm_table('HCZ2_BGDeformIndex')
    speeds, position, numerator = {}, 0, 8
    while index[position] != 0xFF:
        count = index[position] + 1
        speeds.update({offset // 2: numerator for offset in index[position + 1:position + 1 + count]})
        position, numerator = position + 1 + count, numerator - 1
    assert sorted(speeds) == list(range(len(heights)))
    bands, top = [], 0
    for band, height in enumerate(heights):
        height = 1024 - top if height == 0x7FFF else height
        bands.append((band, top, height, speeds[band]))
        top += height
    assert top == 1024
    return bands


# HCZ2BGE_Normal draws only each bg row's first 512 px (Draw_TileRow, $20 blocks) into the 64x32-cell plane, which
# HScroll wraps every 512 px, so parallax shows the 4-chunk palace on repeat; HCZ2_WallMove draws the map at its real
# positions w/ plain deformation, which is how the moving wall in columns 4-7 shows in the wall chase
def prepare_background_act2(pals, renders):
    layout = json.loads((decoded_dir(2) / 'layout.json').read_text())['background']
    by_combo = {combo: lib.background_pixels(renders[combo], layout)[2] for combo in sorted(set(ACT2_TICKS))}
    timeline = [by_combo[combo] for combo in ACT2_TICKS]
    width, strip = layout['widthChunks'] * 128, 0
    # sub-strips of at most 32 px never cross a band edge, so each strip scrolls at one speed
    bands = act2_background_bands()
    for band, top, height, speed in bands:
        for y in range(top, top + height, 32):
            rows = min(32, top + height - y)
            images = [b''.join(pixels[(y + row) * width:(y + row) * width + 512] for row in range(rows)) for pixels in timeline]
            for wet in [False, True]:
                emit_timeline('background', f'h2-bg-strip-{strip:02d}-{"wet" if wet else "dry"}', images, 512, rows, pals[int(wet)], {'x': 0, 'y': 0}, wet=wet, strip=strip, band=band, top=y, speedNumerator=speed, speedDenominator=16, wrapWidth=512, transparent=False)
            strip += 1
    # the wall-chase wall is the bounding box of the chunks placed right of the palace
    cells = [(cx, cy) for cy, row in enumerate(layout['rows']) for cx, chunk_id in enumerate(row[4:8], 4) if chunk_id]
    left, right = min(cx for cx, _ in cells) * 128, (max(cx for cx, _ in cells) + 1) * 128
    top, bottom = min(cy for _, cy in cells) * 128, (max(cy for _, cy in cells) + 1) * 128
    # wall mode holds the plane at camera y - $500, so the $700 water line crosses the wall at plane y $200 and the
    # wall is cut there into a top half drawn dry above the line and a bottom half drawn wet below it
    split = 0x700 - 0x500
    assert top < split < bottom
    for part, y0, y1 in [('top', top, split), ('bottom', split, bottom)]:
        images = [b''.join(pixels[y * width + left:y * width + right] for y in range(y0, y1)) for pixels in timeline]
        for wet in [False, True]:
            emit_timeline('background', f'h2-bg-wall-{part}-{"wet" if wet else "dry"}', images, right - left, y1 - y0, pals[int(wet)], {'x': 0, 'y': 0}, wet=wet, strip=None, left=left, top=y0, mode='wall', wallPart=part, transparent=False)
    lib.CATALOG['act2']['backgroundBands'] = {'source': 's3.asm:HCZ2_Deform / HCZ2_BGDeformArray / HCZ2_BGDeformIndex', 'cameraYDivisor': 4, 'wrapWidth': 512, 'bands': [{'band': band, 'top': top, 'height': height, 'speedNumerator': speed, 'speedDenominator': 16} for band, top, height, speed in bands], 'wallMode': {'source': 's3.asm:HCZ2_BackgroundInit / HCZ2_WallMove', 'backgroundX': 'camera x - $200 + wall offset', 'backgroundY': 'camera y - $500', 'deformation': 'plain'}}


# emits an act 2 object's dry & wet costumes; mapping is the (art, mapping pieces) pair it renders
def emit_act2_object(name, kind, frame, mapping, pals, palette, suffix='', **metadata):
    width, height, pixels, pivot = lib.render_mapping(*mapping, palette)
    for wet in [False, True]:
        lib.emit('objects', f'h2-{name}' + ('-wet' if wet else '') + suffix, width, height, pixels, pals[int(wet)], pivot, kind=kind, frame=frame, wet=wet, act=2, **metadata)


# each act 2 kind's art tile offset & palette line, the slide & bridge still sprites' offsets by pose, & the signpost's
# spin order, faces & edges
ACT2_TILES = lib.read_original('zones/hydrocity/intake/intake.py', 'ACT2_TILES', dict)
ACT2_LINES = lib.read_original('zones/hydrocity/intake/intake.py', 'ACT2_LINES', dict)
ACT2_STILL_TILES = lib.read_original('zones/hydrocity/intake/intake.py', 'ACT2_STILL_TILES', dict)
SIGNPOST = lib.read_original('zones/hydrocity/intake/intake.py', 'SIGNPOST', dict)


def prepare_objects_act2(pals):
    block_platform, slide = f'{LEVEL}/Nemesis Art/Act 2 Block Platform.nem', f'{LEVEL}/Nemesis Art/Act 2 Slide.nem'
    misc = f'{LEVEL}/Nemesis Art/Misc Art.nem'
    # art tile offsets and palette lines come from each object's s3.asm setup
    specs = [
        ('jawz', f'{COMMON}/Jawz/Jawz.kosm', ACT2_TILES['jawz'], f'{COMMON}/Jawz/Map - Jawz.asm', ACT2_LINES['jawz'], None, 'Obj_Jawz / ObjDat_Jawz'),
        ('snake-block', block_platform, ACT2_TILES['snake-block'], f'{LEVEL}/Misc Object Data/Map - Floating Platform.asm', ACT2_LINES['snake-block'], [1], 'Obj_HCZSnakeBlocks'),
        ('spinning-column', block_platform, ACT2_TILES['spinning-column'], f'{LEVEL}/Misc Object Data/Map - Spinning Column.asm', ACT2_LINES['spinning-column'], None, 'Obj_HCZSpinningColumn'),
        ('tension-bridge', block_platform, ACT2_TILES['tension-bridge'], 'Levels/Misc/Map - Tension Bridge.asm', ACT2_LINES['tension-bridge'], None, 'Obj_TensionBridge'),
        ('door', misc, ACT2_TILES['door'], f'{LEVEL}/Misc Object Data/Map - (&CNZ) Door S3.asm', ACT2_LINES['door'], [0], 'Obj_Door / byte_2FAA8'),
        # frame 6 points past the slide art at an empty tile: the drop's hidden wait pose
        ('water-drop', slide, ACT2_TILES['water-drop'], f'{LEVEL}/Misc Object Data/Map - Water Drop.asm', ACT2_LINES['water-drop'], range(6), 'Obj_WaterDrop'),
        # act 2 palette line 2 differs from act 1, so the shared bars and blocks are redrawn
        ('bar', misc, ACT2_TILES['bar'], f'{LEVEL}/Misc Object Data/Map - Breakable Bar.asm', ACT2_LINES['bar'], None, 'Obj_HCZBreakableBar'),
        ('block', misc, ACT2_TILES['block'], f'{LEVEL}/Misc Object Data/Map - Block.asm', ACT2_LINES['block'], None, 'Obj_HCZBlock'),
        ('signpost-stub', f'{COMMON}/Signpost/Stub.nem', ACT2_TILES['signpost-stub'], f'{COMMON}/Signpost/Map - Signpost Stub.asm', ACT2_LINES['signpost-stub'], None, 'ObjDat_SignpostStub'),
        ('cutscene-button', f'{COMMON}/Buttons/Gray Button.nem', ACT2_TILES['cutscene-button'], f'{COMMON}/Buttons/Map - Button.asm', ACT2_LINES['cutscene-button'], [0, 1], 'Obj_CutsceneButton / ObjDat_CutsceneButton'),
    ]
    for kind, art_source, offset, mapping_source, line, frames, routine in specs:
        art = lib.decompress(art_source)[offset * 32:]
        mappings, _ = lib.mapping_frames(mapping_source)
        for frame in frames or range(len(mappings)):
            emit_act2_object(f'{kind}-{frame}', kind, frame, (art, mappings[frame]), pals, line, sourceArt=art_source, sourceMapping=mapping_source, artTileOffset=offset, sourceRoutine='s3.asm:' + routine)
    # Obj_HCZWaterSplash subtype 0 streams a 768-byte bank per pose under shared geometry
    splash_source, splash_mapping = f'{LEVEL}/Animated Tiles/Water Splash.unc', f'{LEVEL}/Misc Object Data/Map - Water Splash.asm'
    splash, (mappings, _) = lib.decompress(splash_source), lib.mapping_frames(splash_mapping)
    for frame in range(4):
        emit_act2_object(f'waterfall-splash-{frame}', 'waterfall-splash', frame, (splash[frame * 768:(frame + 1) * 768], mappings[frame]), pals, 2, sourceArt=splash_source, sourceMapping=splash_mapping, sourceRoutine='s3.asm:Obj_HCZWaterSplash / loc_37A3C')
    # Obj_BreakableWall in HCZ: level art from tile 1; subtype 2 is the Knuckles wall on its own art & line.
    # a break advances the frame by one and BreakObjectToPieces flies each piece of that frame separately
    terrain_art = bytes(tile[i] * 16 + tile[i + 1] for tile in terrain_tiles(act=2) for i in range(0, 64, 2))[32:]
    wall_mapping, knuckles_wall = f'{LEVEL}/Misc Object Data/Map - Breakable Wall.asm', f'{LEVEL}/Nemesis Art/Act 2 Knuckles Wall.nem'
    mappings, _ = lib.mapping_frames(wall_mapping)
    for frame, art, art_source, line in [(0, terrain_art, 'HCZ act 2 combined tile art at byte 32', ACT2_LINES['breakable-wall']), (2, lib.decompress(knuckles_wall), knuckles_wall, ACT2_LINES['knuckles-wall'])]:
        emit_act2_object(f'breakable-wall-{frame}', 'breakable-wall', frame, (art, mappings[frame]), pals, line, sourceArt=art_source, sourceMapping=wall_mapping, sourceRoutine='s3.asm:Obj_BreakableWall')
        for piece, pieces in enumerate(mappings[frame + 1]):
            emit_act2_object(f'breakable-wall-{frame + 1}-p{piece}', 'breakable-wall-piece', frame + 1, (art, [pieces]), pals, line, piece=piece, sourceArt=art_source, sourceMapping=wall_mapping, sourceRoutine='s3.asm:sub_1FBA4 / BreakObjectToPieces')
    # word_2B31A subtypes $F-$12 are act 2 slide tube bends, $13 the bridge post; all on line 2
    still_mapping = 'Levels/Misc/Map - Still Sprites S3.asm'
    mappings, _ = lib.mapping_frames(still_mapping)
    for frame, art_source, offset in [(15, slide, ACT2_STILL_TILES[15]), (16, slide, ACT2_STILL_TILES[16]), (17, slide, ACT2_STILL_TILES[17]), (18, slide, ACT2_STILL_TILES[18]), (19, block_platform, ACT2_STILL_TILES[19])]:
        emit_act2_object(f'still-sprite-{frame}', 'still-sprite', frame, (lib.decompress(art_source)[offset * 32:], mappings[frame]), pals, 2, sourceArt=art_source, sourceMapping=still_mapping, artTileOffset=offset, sourceRoutine='s3.asm:Obj_StillSprite / word_2B31A')
    # Obj_EndSign loads each pose's tiles through its object dplc
    sign_art, sign_mapping, sign_dplc = f'{COMMON}/Signpost/End Signs.unc', f'{COMMON}/Signpost/Map - End Signs.asm', f'{COMMON}/Signpost/DPLC - End Signs.asm'
    art, (mappings, _), loads = lib.source(sign_art), lib.mapping_frames(sign_mapping), lib.dplc_frames(sign_dplc, object_format=True)
    for frame, pieces in enumerate(mappings):
        emit_act2_object(f'signpost-{frame}', 'signpost', frame, (lib.dplc_art(art, loads[frame], object_format=True), pieces), pals, 0, sourceArt=sign_art, sourceMapping=sign_mapping, sourceDplc=sign_dplc, sourceRoutine='s3.asm:Obj_EndSign / ObjSlot_EndSigns')
    prepare_boss_act2(pals)
    # the exit after the act 2 results: the cutscene geyser at ArtTile_HCZCutsceneGeyser draws Map_HCZWaterWall frame 1,
    # and its eight debris pieces a later part of the same art, both on line 2; appended after the boss
    geyser = f'{LEVEL}/KosinskiM Art/Geyser Vertical.kosm'
    for kind, offset, mapping_source, frames, routine in [
        ('end-geyser', ACT2_TILES['end-geyser'], f'{LEVEL}/Misc Object Data/Map - Waterfall.asm', [1], 'loc_495C6 / ObjDat3_49BC0'),
        ('end-debris', ACT2_TILES['end-debris'], f'{LEVEL}/Misc Object Data/Map - Water Wall Debris.asm', range(8), 'sub_49AF4 / loc_2E9AA'),
    ]:
        art, (mappings, _) = lib.decompress(geyser)[offset * 32:], lib.mapping_frames(mapping_source)
        for frame in frames:
            emit_act2_object(f'{kind}-{frame}', kind, frame, (art, mappings[frame]), pals, 2, sourceArt=geyser, sourceMapping=mapping_source, artTileOffset=offset, sourceRoutine='s3.asm:' + routine)
    animations = {
        'jawz-swim': {'frames': ['h2-jawz-0', 'h2-jawz-1'], 'durationsTicks': [1, 1], 'loop': True, 'source': 's3.asm:byte_55722'},
        'waterfall-splash': {'frames': [f'h2-waterfall-splash-{frame}' for frame in range(4)], 'durationsTicks': [8] * 4, 'loop': True, 'source': 's3.asm:loc_37A3C'},
        'signpost-spin': {'frames': [f'h2-signpost-{frame}' for frame in SIGNPOST['spin']], 'durationsTicks': [2] * 16, 'loop': True, 'source': 's3.asm:AniRaw_EndSigns'},
        # HCZ1BGE_DoTransition spawns Obj_HCZWaterSplash subtype 1: the act 1 skid splash, same art and palette line 0
        'transition-splash': {'frames': [f'water-splash-2-{frame}' for frame in range(5)], 'durationsTicks': [3] * 5, 'loop': True, 'source': 's3.asm:HCZ1BGE_DoTransition / loc_37A8A', 'note': 'line 0 is identical in both acts, so the act 1 costumes are reused'},
    }
    lib.CATALOG['act2']['animations']['objects'] = animations
    lib.CATALOG['act2']['objectRoles']['eggman-monitor'] = {'frames': ['monitor-3', 'monitor-3-wet'], 'source': 's3.asm:Obj_MonitorInit (anim = subtype) / Ani_Monitor byte_1DB5C', 'note': 'subtype 2 shows mapping frame 3; monitors use line 0, identical in both acts, so the act 1 costumes are reused'}
    lib.CATALOG['act2']['objectRoles']['signpost'] = {'faces': SIGNPOST['faces'], 'edges': SIGNPOST['edges'], 'source': 's3.asm:FrameArray_EndSign / AniRaw_EndSigns'}


# the end boss's flashed line 1 colours, the words its restore row puts back, & each part's mapping frames
END_BOSS_COLOURS = lib.read_original('zones/hydrocity/intake/intake.py', 'END_BOSS_COLOURS', list)
END_BOSS_RESTORE = lib.read_original('zones/hydrocity/intake/intake.py', 'END_BOSS_RESTORE', list)
END_BOSS_FRAMES = lib.read_original('zones/hydrocity/intake/intake.py', 'END_BOSS_FRAMES', dict)


def prepare_boss_act2(pals):
    # Pal_HCZEndBoss replaces normal line 1 and clears line 0 colour 15; the water palette is left unchanged
    palette_source = f'{LEVEL}/Palettes/End Boss.bin'
    boss = bytearray(pals[0])
    boss[48:96] = lib.genesis_rgb(lib.source(palette_source))
    boss[45:48] = bytes(3)
    # sub_49A06 / word_49A72 flash three line 1 colours to $EEE in the normal palette only
    flash = bytearray(boss)
    for index in END_BOSS_COLOURS:
        flash[(16 + index) * 3:(17 + index) * 3] = lib.genesis_rgb(b'\x0e\xee')
    # sonic3k.asm sub_6BBC4 writes word_6BC36's restore row on odd cooldown ticks (s3.asm sub_49A06 / word_49A78), which
    # stays after the first hit, when one colour keeps the row's & not End Boss.bin's
    hit = bytearray(boss)
    for index, word in zip(END_BOSS_COLOURS, END_BOSS_RESTORE):
        hit[(16 + index) * 3:(17 + index) * 3] = lib.genesis_rgb(struct.pack('>H', word))
    normal, flashed = [bytes(boss), pals[1]], [bytes(flash), pals[1]]
    art_source, mapping_source = f'{LEVEL}/Nemesis Art/End Boss.nem', f'{LEVEL}/Misc Object Data/Map - End Boss.asm'
    art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
    # the ship and its line-1 children use frames 0-7; every later frame belongs to a line-0 water child
    for frame, pieces in enumerate(mappings):
        line = 1 if frame < 8 else 0
        emit_act2_object(f'end-boss-{frame}', 'end-boss', frame, (art, pieces), normal, line, sourceArt=art_source, sourceMapping=mapping_source, sourcePalette=palette_source, sourceRoutine='s3.asm:Obj_HCZEndBoss')
        if line == 1:
            emit_act2_object(f'end-boss-{frame}', 'end-boss', frame, (art, pieces), flashed, line, suffix='-flash', sourceArt=art_source, sourceMapping=mapping_source, sourcePalette=palette_source, paletteVariant='boss-flash', paletteRoutine='s3.asm:sub_49A06 / word_49A72; wet palette retained')
    for kind, art_source, mapping_source, routine in [('robotnik-ship', 'General/Sprites/Robotnik/Ship.nem', 'General/Sprites/Robotnik/Map - Robotnik Ship.asm', 'Obj_RobotnikShip2 / ObjDat_RobotnikShip'), ('egg-capsule', 'General/Sprites/Egg Capsule/Egg Capsule.nem', 'General/Sprites/Egg Capsule/Map - Egg Capsule S3.asm', 'Obj_EggCapsule / ObjDat_EggCapsule')]:
        art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
        for frame, pieces in enumerate(mappings):
            emit_act2_object(f'{kind}-{frame}', kind, frame, (art, pieces), normal, 0, sourceArt=art_source, sourceMapping=mapping_source, sourcePalette=palette_source, sourceRoutine='s3.asm:' + routine)
    # a dry post-hit costume for each line-1 pose the restore row recolours, after every other act 2 object so earlier
    # costumes keep their index, linked from its pose as paletteVariants['boss-hit']
    art_source, mapping_source = f'{LEVEL}/Nemesis Art/End Boss.nem', f'{LEVEL}/Misc Object Data/Map - End Boss.asm'
    art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
    for frame, pieces in enumerate(mappings[:8]):
        width, height, pixels, pivot = lib.render_mapping(art, pieces, 1)
        if lib.rgba_bytes(pixels, bytes(hit)) != lib.rgba_bytes(pixels, bytes(boss)):
            twin = lib.emit('objects', f'h2-end-boss-{frame}-hit', width, height, pixels, bytes(hit), pivot, kind='end-boss', frame=frame, wet=False, act=2, sourceArt=art_source, sourceMapping=mapping_source, sourcePalette=palette_source, paletteVariant='boss-hit', paletteRoutine='sonic3k.asm:sub_6BBC4 / word_6BC36 restore row (s3.asm:sub_49A06 / word_49A78); wet palette retained')
            next(item for item in lib.CATALOG['act2']['objects'] if item['name'] == f'h2-end-boss-{frame}').setdefault('paletteVariants', {})['boss-hit'] = twin['name']
    lib.CATALOG['act2']['objectRoles']['end-boss'] = {
        'source': 's3.asm:Obj_HCZEndBoss child setup (ObjDat_HCZEndBoss, word_49B6E-ObjDat3_49B9C) and raw animations byte_49C3C-byte_49D33',
        'body': END_BOSS_FRAMES['body'], 'hull': END_BOSS_FRAMES['hull'], 'propeller': END_BOSS_FRAMES['propeller'],
        'depthCharge': END_BOSS_FRAMES['depthCharge'], 'column': END_BOSS_FRAMES['column'], 'whirlpool': END_BOSS_FRAMES['whirlpool'],
        'platform': END_BOSS_FRAMES['platform'], 'platformSide': END_BOSS_FRAMES['platformSide'],
        'chargeSplash': END_BOSS_FRAMES['chargeSplash'], 'unreferenced': END_BOSS_FRAMES['unreferenced'],
        'flashFrames': list(range(8)),
    }


# act 2's rips by sound test id, from the sfx_* enumeration in sonic3k.constants.asm (which counts from $33):
# sfx_Rumble2, sfx_Crash, sfx_Geyser, sfx_Collapse, sfx_Signpost, sfx_Register
ACT2_SFX_NAMES = lib.read_original('zones/hydrocity/intake/intake.py', 'ACT2_SFX_NAMES', dict)


def prepare_sounds_act2():
    target = lib.ZONE / 'assets/sounds'
    prepared = []
    for sound_id, name in ACT2_SFX_NAMES.items():
        original = lib.SFX / f'S3K_{sound_id}.wav'
        out = target / (name + '.wav')
        lib.write_atomic(out, original.read_bytes())
        prepared.append((name, out, original, {'soundTestId': sound_id, 'transformation': 'byte-identical copy of original rip'}))
    # the rom render's pieces (reference/s3k/music-rom): act 2's track & the knuckles theme each play their intro once,
    # then loop one driver pass; the end boss's intro & loop and act-complete are engine tracks
    # (tools/media/prepare-engine-assets.py)
    rom = [lib.rom_music_record(name, target / (name + '.wav')) for name in ['hydrocity-act2-intro', 'hydrocity-act2', 'knuckles-intro', 'knuckles']]
    lib.CATALOG['act2']['sounds'] += [lib.sound_record(name, path, original, metadata) for name, path, original, metadata in prepared] + rom


# save, then provenance w/ the layout & placement sources each act reads, then the validation receipt
def finish():
    lib.save_catalog()
    for relative in ['s3.asm', 'sonic3k.asm', f'{LEVEL}/Layout/1.bin', f'{LEVEL}/Object Pos/1.bin', f'{LEVEL}/Ring Pos/1.bin', f'{LEVEL}/Layout/2.bin', f'{LEVEL}/Object Pos/2.bin', f'{LEVEL}/Ring Pos/2.bin']:
        lib.source(relative)
    lib.provenance('Hydrocity Zone Acts 1 and 2', TRANSFORMATIONS)
    lib.validate_catalog({'bigShaker': 'original miniboss dry/water palettes, dry source hit flash and post-hit restore row, 36 mapping poses in both palettes plus flash variants; original 24-pixel twist lookup and separate six-pose boss-explosion intake'})


# an sfx SFX_NAMES gained after the last full pass joins the end of act 1's sounds, where prepare_sounds places it; a
# catalog from before the animals gains them at the end of act 1's objects, where the full pass places them
def refresh():
    lib.refresh_records(VGMS)
    held = {record['name'] for record in lib.CATALOG['sounds']}
    lib.CATALOG['sounds'] += [sfx_record(sound_id, name) for sound_id, name in SFX_NAMES.items() if name not in held]
    if not any(record['kind'] == 'enemy-score' for record in lib.CATALOG['objects']):
        prepare_animals(palettes())
    prepare_animation_metadata()
    finish()
    print({'mode': 'refresh-records', 'sources': len(lib.SOURCES), 'assetsVerified': lib.output_count(lib.CATALOG)})


# * the pass order is the catalog's entry order and the provenance source order
def main():
    pals = palettes()
    started = time.perf_counter()
    prepare_terrain(pals)
    seconds = {'act1Terrain': round(time.perf_counter() - started, 1)}
    prepare_objects(pals)
    prepare_extra_objects(pals)
    # the boss pass runs after the palette variants so the act 1 object order matches the maintained catalog
    prepare_palette_variants(pals)
    prepare_boss_assets(pals)
    prepare_giant_rings(pals)
    prepare_boss_hit(pals)
    prepare_animals(pals)
    prepare_sounds()
    prepare_animation_metadata()
    lib.CATALOG['act2'] = {'terrain': [], 'background': [], 'objects': [], 'sounds': [], 'animations': {}, 'objectRoles': {}}
    pals2 = palettes(2)
    started = time.perf_counter()
    renders2 = act2_chunk_renders()
    prepare_terrain_act2(pals2, renders2)
    seconds['act2Terrain'] = round(time.perf_counter() - started, 1)
    prepare_background_act2(pals2, renders2)
    prepare_objects_act2(pals2)
    prepare_sounds_act2()
    lib.CATALOG['status'] = 'prepared from original game data; integration validation remains with the player'
    finish()
    print({'terrain': len(lib.CATALOG['terrain']), 'background': len(lib.CATALOG['background']), 'act2': {section: len(lib.CATALOG['act2'][section]) for section in ['terrain', 'background', 'objects', 'sounds']}, 'chunkPasses': {key: round(value, 1) for key, value in lib.PASS_STATS.items()}, 'seconds': seconds})
