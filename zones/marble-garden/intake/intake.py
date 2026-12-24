# zones/marble-garden/intake/intake.py
# marble garden's media over the shared sonic 3 intake library, run by tools/media/prepare-assets.py --zone marble-garden
import math
import struct
import time
from pathlib import Path

import s3k_assets as lib

# the terrain & background passes live beside this file, so the records hash it as a second owner
OWNERS = [Path(__file__).resolve().parent / 'intake_world.py']
world = lib.load_module(OWNERS[0])

COMMON, LEVEL = 'General/Sprites', 'Levels/MGZ'
NEM, KOSM, MOD = f'{LEVEL}/Nemesis Art', f'{LEVEL}/KosinskiM Art', f'{LEVEL}/Misc Object Data'
MISC1, MISC2, SIGNS = f'{NEM}/Misc Art 1.nem', f'{NEM}/Misc Art 2.nem', f'{NEM}/Direction Signs.nem'
WALL, BRIDGE = f'{MOD}/Map - Breakable Wall.asm', f'{MOD}/Map - Collapsing Bridge.asm'
MINIBOSS_ART, MINIBOSS_MAP = f'{KOSM}/Miniboss.kosm', f'{MOD}/Map - Miniboss.asm'
DEBRIS_ART, DEBRIS_MAP = f'{KOSM}/End Boss Debris.kosm', f'{MOD}/Map - End Boss Debris.asm'
SPIRE_ART, SPIRE_MAP = f'{NEM}/Spire.nem', f'{MOD}/Map - Miniboss Spires.asm'
BOSS_PALETTE = f'{LEVEL}/Palettes/End Boss.bin'
# the level-art objects draw from art tile $001 of the vram PLC_12_13 / PLC_14_15 build: level tiles, then Misc Art 1,
# Misc Art 2 & Direction Signs back to back from VRAM_TILES
VRAM = 'vram'
VRAM_NOTE = lib.read_original('zones/marble-garden/intake/intake.py', 'VRAM_NOTE', str)
VRAM_TILES = lib.read_original('zones/marble-garden/intake/intake.py', 'VRAM_TILES', tuple)
SPEC_FRAMES = lib.read_original('zones/marble-garden/intake/intake.py', 'SPEC_FRAMES', dict)
# (kind, art source or VRAM, mapping, palette line, mapping frames or None for all, s3.asm setup); act 1 section, dry only
OBJECT_SPECS = [
    ('breakable-wall', VRAM, WALL, 2, SPEC_FRAMES['breakable-wall'], 'Obj_BreakableWall (MGZ branch)'),
    ('bridge', VRAM, BRIDGE, 2, SPEC_FRAMES['bridge'], 'Obj_CollapsingBridge / byte_1E0CC'),
    ('still-sprite', SIGNS, 'Levels/Misc/Map - Still Sprites S3.asm', 2, SPEC_FRAMES['still-sprite'], 'Obj_StillSprite / word_2B31A'),
    ('platform', VRAM, f'{MOD}/Map - Floating Platform.asm', 2, None, 'Obj_FloatingPlatform'),
    ('smashing-pillar', VRAM, f'{MOD}/Map - Smashing Pillar.asm', 2, None, 'Obj_MGZLBZSmashingPillar'),
    ('swinging-platform', MISC1, f'{MOD}/Map - Swinging Platform.asm', 2, None, 'Obj_MGZSwingingPlatform'),
    # frame 7 is empty: the hit sparkle's off pose
    ('head-trigger', MISC2, f'{MOD}/Map - Head Trigger.asm', 1, range(7), 'Obj_MGZHeadTrigger'),
    ('spike-platform', VRAM, f'{MOD}/Map - Moving Spike Platform.asm', 2, None, 'Obj_MGZMovingSpikePlatform'),
    ('trigger-platform', VRAM, f'{MOD}/Map - Trigger Platform.asm', 2, None, 'Obj_MGZTriggerPlatform'),
    ('spike-ball', MISC1, f'{MOD}/Map - Swinging Spike Ball.asm', 1, None, 'Obj_MGZSwingingSpikeBall'),
    ('dash-trigger', MISC1, f'{MOD}/Map - Dash Trigger.asm', 1, None, 'Obj_MGZDashTrigger'),
    ('pulley', MISC1, f'{MOD}/Map - Pulley.asm', 1, None, 'Obj_MGZPulley'),
    ('top', MISC1, f'{MOD}/Map - Top Platform.asm', 1, SPEC_FRAMES['top'], 'Obj_MGZTopPlatform'),
    ('top-launcher', MISC2, f'{MOD}/Map - Top Platform.asm', 2, SPEC_FRAMES['top-launcher'], 'Obj_MGZTopLauncher'),
    # frame 7 is empty: the cap's invisible spring hitbox
    ('spiker', f'{COMMON}/Spiker/Spiker.kosm', f'{COMMON}/Spiker/Map - Spiker.asm', 1, range(7), 'Obj_Spiker'),
    ('mantis', f'{COMMON}/Mantis/Mantis.kosm', f'{COMMON}/Mantis/Map - Mantis.asm', 1, None, 'Obj_Mantis'),
    ('signpost-stub', f'{COMMON}/Signpost/Stub.nem', f'{COMMON}/Signpost/Map - Signpost Stub.asm', 0, None, 'ObjDat_SignpostStub'),
]
BOSS_FIRE_FRAMES = lib.read_original('zones/marble-garden/intake/intake.py', 'BOSS_FIRE_FRAMES', list)
# frames whose own setup picks another line: the spiker's shot (its projectile's make_art_tile(ArtTile_Spiker,0,0)) and
# the end boss's rocket fire (word_4B3AE, line 0)
FRAME_LINES = {('spiker', 5): 0, ('spiker', 6): 0} | {('mgz-end-boss', frame): 0 for frame in BOSS_FIRE_FRAMES}
# object-format dplc kinds (Perform_DPLC): (kind, uncompressed art, mapping, dplc, palette line, s3.asm setup)
DPLC_SPECS = [
    ('bubbles', f'{COMMON}/Bubbles Badnik/Bubbles Badnik.unc', f'{COMMON}/Bubbles Badnik/Map - Bubbles Badnik.asm', f'{COMMON}/Bubbles Badnik/DPLC - Bubbles Badnik.asm', 1, 'Obj_BubblesBadnik'),
    ('signpost', f'{COMMON}/Signpost/End Signs.unc', f'{COMMON}/Signpost/Map - End Signs.asm', f'{COMMON}/Signpost/DPLC - End Signs.asm', 0, 'Obj_EndSign / ObjSlot_EndSigns'),
]
# the giant ring & its flash, in the dplc spec shape, both on line 1 (ObjSlot_SSEntryRing / ObjSlot_SSEntryFlash)
GIANT_RING_SPECS = [
    ('giant-ring', f'{COMMON}/SS Entry/Entry Ring.unc', f'{COMMON}/SS Entry/Map - Entry Ring.asm', f'{COMMON}/SS Entry/DPLC - Special Stage Entry Ring.asm', 1, 'ObjSlot_SSEntryRing / AniRaw_SSEntryRing'),
    ('giant-ring-flash', f'{COMMON}/SS Entry/Entry Flash.unc', f'{COMMON}/SS Entry/Map - Entry Flash.asm', f'{COMMON}/SS Entry/DPLC - Special Stage Entry Flash.asm', 1, 'ObjSlot_SSEntryFlash / AniRaw_SSEntryFlash'),
]
EXCLUDED_FRAMES = lib.read_original('zones/marble-garden/intake/intake.py', 'EXCLUDED_FRAMES', list)
# the hit flashes' line 1 colours (the end boss's w/ their words) & each mgz-piece group's source frames
MINIBOSS_FLASH_COLOURS = lib.read_original('zones/marble-garden/intake/intake.py', 'MINIBOSS_FLASH_COLOURS', list)
BOSS_FLASH = lib.read_original('zones/marble-garden/intake/intake.py', 'BOSS_FLASH', list)
PIECE_FRAMES = lib.read_original('zones/marble-garden/intake/intake.py', 'PIECE_FRAMES', dict)
# the engine's cues, the watched edges, the results tally & the zone's objects play these sonic 3 rips; ids from the
# sfx_* enumeration in sonic3k.constants.asm (phase $33); a later admission goes last, where refresh appends it
SFX_NAMES = lib.read_original('zones/marble-garden/intake/intake.py', 'SFX_NAMES', dict)
# the looped mp3 tracks whose sample count is one VGM loop, checked by --refresh-records: none since the music is the
# rom render's (reference/s3k/music-rom), whose pieces refresh checks against music-rom.json
VGMS = {}
# act 2's tracks ride under act2, as hydrocity's do
ACT2_SOUNDS = lib.read_original('zones/marble-garden/intake/intake.py', 'ACT2_SOUNDS', set)
TRANSFORMATIONS = lib.read_original('zones/marble-garden/intake/intake.py', 'TRANSFORMATIONS', list)


# one dry costume from mapping, an (art, pieces) pair; act 2 media takes the h2- prefix under catalog act2
def emit_frame(kind, frame, mapping, palette, line, act=1, suffix='', **metadata):
    width, height, pixels, pivot = lib.render_mapping(*mapping, line)
    assert any(pixels), (kind, frame)
    name = ('h2-' if act == 2 else '') + f'{kind}-{frame}' + suffix
    lib.emit('objects', name, width, height, pixels, palette, pivot, kind=kind, frame=frame, wet=False, act=act, **metadata)


# the level tiles w/ AniPLC_MGZ frame 0, as the terrain pass renders them, padded to VRAM_TILES, then the three PLC art files
def vram(act):
    level = world.level(act)
    tiles = lib.terrain_art(*level['art']['tiles']['sources'], [lib.animated(bank['source'], bank['vramTile'], bank['tiles'], 0) for bank in level['animatedTiles']['declarations']])
    return lib.vram_image([(0, tiles), (VRAM_TILES[0], lib.decompress(MISC1)), (VRAM_TILES[1], lib.decompress(MISC2)), (VRAM_TILES[2], lib.decompress(SIGNS))])[32:]


# the common kinds, then each spec, the dplc kinds, the miniboss w/ its flash & the boss explosion; level-art frames
# must render the same from act 2's vram, so one costume set serves both acts
def prepare_objects(pals):
    specs = [lib.COMMON_SPECS[kind] for kind in ['ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes']]
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs(specs, pals, variants=('dry',))
    vram1, vram2 = vram(1), vram(2)
    for kind, art_source, mapping_source, line, frames, routine in OBJECT_SPECS:
        art, (mappings, _) = vram1 if art_source == VRAM else lib.decompress(art_source), lib.mapping_frames(mapping_source)
        for frame in frames or range(len(mappings)):
            frame_line = FRAME_LINES.get((kind, frame), line)
            if art_source == VRAM:
                assert lib.render_mapping(vram2, mappings[frame], frame_line) == lib.render_mapping(art, mappings[frame], frame_line), (kind, frame)
            emit_frame(kind, frame, (art, mappings[frame]), pals[0], frame_line, sourceArt=VRAM_NOTE if art_source == VRAM else art_source, sourceMapping=mapping_source, sourceRoutine='s3.asm:' + routine)
    for kind, art_source, mapping_source, dplc_source, line, routine in DPLC_SPECS:
        art, (mappings, _), loads = lib.source(art_source), lib.mapping_frames(mapping_source), lib.dplc_frames(dplc_source, object_format=True)
        for frame, pieces in enumerate(mappings):
            emit_frame(kind, frame, (lib.dplc_art(art, loads[frame], object_format=True), pieces), pals[0], line, sourceArt=art_source, sourceMapping=mapping_source, sourceDplc=dplc_source, sourceRoutine='s3.asm:' + routine)
    # sub_5682E / word_568A2 alternate three line 1 colours between Pal_MGZ and $EEE each tick for 32 ticks
    flash = bytearray(pals[0])
    for index in MINIBOSS_FLASH_COLOURS:
        flash[(16 + index) * 3:(17 + index) * 3] = lib.genesis_rgb(b'\x0e\xee')
    art, (mappings, _) = lib.decompress(MINIBOSS_ART), lib.mapping_frames(MINIBOSS_MAP)
    for frame in range(3):
        metadata = {'sourceArt': MINIBOSS_ART, 'sourceMapping': MINIBOSS_MAP, 'sourceRoutine': 's3.asm:Obj_MGZMiniboss / ObjDat_Tunnelbot'}
        emit_frame('mgz-miniboss', frame, (art, mappings[frame]), pals[0], 1, **metadata)
        emit_frame('mgz-miniboss', frame, (art, mappings[frame]), bytes(flash), 1, suffix='-flash', **metadata, paletteVariant='boss-flash', paletteRoutine='s3.asm:sub_5682E / word_568A2')
    art_source, mapping_source = f'{COMMON}/Boss Explosion/Boss Explosion.nem', f'{COMMON}/Boss Explosion/Map - Boss Explosion.asm'
    art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
    for frame, pieces in enumerate(mappings):
        lib.emit_object('boss-explosion', frame, art, pieces, pals, variants=('dry',), sourceArt=art_source, sourceMapping=mapping_source)
    prepare_pieces(pals, vram1)
    # appended last so every earlier costume keeps its index
    for kind, art_source, mapping_source, dplc_source, line, routine in GIANT_RING_SPECS:
        art, (mappings, _), loads = lib.source(art_source), lib.mapping_frames(mapping_source), lib.dplc_frames(dplc_source, object_format=True)
        for frame, pieces in enumerate(mappings):
            emit_frame(kind, frame, (lib.dplc_art(art, loads[frame], object_format=True), pieces), pals[0], line, sourceArt=art_source, sourceMapping=mapping_source, sourceDplc=dplc_source, sourceRoutine='s3.asm:' + routine)
    lib.CATALOG['objectRoles'] = OBJECT_ROLES


# the animals a defeat frees & their score (s3k_assets emit_animals): PLC_Animals_MGZ's Blue Flicky (type 5) & Chicken
# (type 1), both Map_Animals1, dry on line 0; appended after every other act 1 object so earlier costumes keep their
# index, where refresh appends them too, and after act 2's pass, which sets the excluded frames
def prepare_animals(pals):
    excluded = lib.emit_animals([('Blue Flicky', 'Map - Animals 1.asm'), ('Chicken', 'Map - Animals 1.asm')], pals, ('dry',), 'sonic3k.asm:PLC_Animals_MGZ / byte_2C7BA / Obj_Animal')
    lib.CATALOG['excludedMappingFrames'].append(excluded)


# * the mgz-piece pool draws one act 1 sheet in both acts (catalog pieces: group -> first frame & count); wall-2 shares
# wall-0's pieces (frames 2/3 repeat 0/1), a bridge's mirrored fragment frame (+2) reorders +1's sub-sprites (mirrorOrder)
def prepare_pieces(pals, vram_art):
    groups, count = {}, 0

    def piece(group, art, pieces, line, **metadata):
        nonlocal count
        emit_frame('mgz-piece', count, (art, pieces), pals[0], line, pieceGroup=group, **metadata)
        count += 1

    walls, _ = lib.mapping_frames(WALL)
    assert walls[2] == walls[0] and walls[3] == walls[1]
    bridges, _ = lib.mapping_frames(BRIDGE)
    for group, mapping_source, frames, frame in [('wall-0', WALL, walls, PIECE_FRAMES['wall-0']), ('bridge-0', BRIDGE, bridges, PIECE_FRAMES['bridge-0']), ('bridge-3', BRIDGE, bridges, PIECE_FRAMES['bridge-3']), ('bridge-6', BRIDGE, bridges, PIECE_FRAMES['bridge-6'])]:
        groups[group] = {'first': count, 'count': len(frames[frame]), 'sourceFrame': frame}
        for index, sub in enumerate(frames[frame]):
            piece(group, vram_art, [sub], 2, sourceArt=VRAM_NOTE, sourceMapping=mapping_source, sourceFrame=frame, sourcePiece=index, sourceRoutine='s3.asm:BreakObjectToPieces' if mapping_source == WALL else 's3.asm:Obj_CollapsingBridge (MGZ)')
        if mapping_source == WALL:
            groups['wall-2'] = {**groups['wall-0'], 'sourceFrame': 3, 'sameAs': 'wall-0'}
        else:
            mirrored = frames[frame + 1]
            assert sorted(mirrored) == sorted(frames[frame]) and len({tuple(sub) for sub in mirrored}) == len(mirrored)
            groups[group]['mirrorOrder'] = [frames[frame].index(sub) for sub in mirrored]
    for group, art_source, mapping_source, line, frames, routine in [('debris', DEBRIS_ART, DEBRIS_MAP, 2, PIECE_FRAMES['debris'], 'loc_565EC / ObjDat3_568C0'), ('spire', SPIRE_ART, SPIRE_MAP, 2, PIECE_FRAMES['spire'], 'loc_565EC'), ('miniboss-defeat', MINIBOSS_ART, MINIBOSS_MAP, 1, PIECE_FRAMES['miniboss-defeat'], 'loc_56880 / RawAni_5673C')]:
        art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
        groups[group] = {'first': count, 'count': len(frames), 'sourceFrames': frames}
        for frame in frames:
            piece(group, art, mappings[frame], line, sourceArt=art_source, sourceMapping=mapping_source, sourceFrame=frame, sourceRoutine='s3.asm:' + routine)
    # RawAni_5673C gives the five defeat pieces their frames
    groups['miniboss-defeat']['spawnOrder'] = [groups['miniboss-defeat']['sourceFrames'].index(frame) for frame in lib.asm_table('RawAni_5673C')]
    lib.CATALOG['pieces'] = groups


# the act 1 kinds' frame roles, read from their s3.asm routines and animation tables
OBJECT_ROLES = lib.read_original('zones/marble-garden/intake/intake.py', 'OBJECT_ROLES', dict)
# act 2's end boss & egg capsule, read the same way
BOSS_ROLES = lib.read_original('zones/marble-garden/intake/intake.py', 'BOSS_ROLES', dict)
CAPSULE_ROLES = lib.read_original('zones/marble-garden/intake/intake.py', 'CAPSULE_ROLES', dict)


# act 2 (h2-): the drill boss family in Pal_MGZEndBoss, which replaces palette line 1 only (PalLoad_Line1), the
# robotnik ship, the egg capsule & the scaled attack image
def prepare_objects_act2(pals):
    boss = bytearray(pals[0])
    boss[48:96] = lib.genesis_rgb(lib.source(BOSS_PALETTE))
    # MGZ2_BossPalAdjust / word_4B28E flash three line 1 colours
    flash = bytearray(boss)
    for index, word in zip(*BOSS_FLASH):
        flash[(16 + index) * 3:(17 + index) * 3] = lib.genesis_rgb(struct.pack('>H', word))
    boss, flash = bytes(boss), bytes(flash)
    art_source, mapping_source = f'{KOSM}/End Boss.kosm', f'{MOD}/Map - End Boss.asm'
    art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
    flash_frames = []
    for frame, pieces in enumerate(mappings):
        if frame == 29:
            continue
        line = FRAME_LINES.get(('mgz-end-boss', frame), 1)
        metadata = {'sourceArt': art_source, 'sourceMapping': mapping_source, 'sourcePalette': BOSS_PALETTE, 'sourceRoutine': 's3.asm:Obj_MGZEndBoss / Obj_MGZ2DrillingRobotnik / ObjDat_MGZDrillBoss'}
        emit_frame('mgz-end-boss', frame, (art, pieces), boss, line, act=2, **metadata)
        if line == 1:
            emit_frame('mgz-end-boss', frame, (art, pieces), flash, line, act=2, suffix='-flash', **metadata, paletteVariant='boss-flash', paletteRoutine='s3.asm:MGZ2_BossPalAdjust / word_4B28E')
            flash_frames.append(frame)
    # the flying capsule is the same art y-flipped at runtime (loc_47396)
    for kind, art_source, mapping_source, routine in [('robotnik-ship', f'{COMMON}/Robotnik/Ship.nem', f'{COMMON}/Robotnik/Map - Robotnik Ship.asm', 'Child1_MakeRoboShip3 / ObjDat_RobotnikShip'), ('egg-capsule', f'{COMMON}/Egg Capsule/Egg Capsule.nem', f'{COMMON}/Egg Capsule/Map - Egg Capsule S3.asm', 'Obj_EggCapsule / loc_47396')]:
        art, (mappings, _) = lib.decompress(art_source), lib.mapping_frames(mapping_source)
        for frame, pieces in enumerate(mappings):
            emit_frame(kind, frame, (art, pieces), boss, 0, act=2, sourceArt=art_source, sourceMapping=mapping_source, sourcePalette=BOSS_PALETTE, sourceRoutine='s3.asm:' + routine)
    prepare_zoom(boss)
    lib.CATALOG['excludedMappingFrames'] = EXCLUDED_FRAMES
    lib.CATALOG['act2']['objectRoles']['mgz-end-boss'] = {
        'source': 's3.asm:ObjDat_MGZDrillBoss, word_4B390-word_4B3AE, byte_4AEBC, byte_4AECC, off_4AF86, off_4AF86 spin tables byte_4B45B-byte_4B565, byte_4AF44, byte_4AF58, RawAni_4A948, loc_4ACC6',
        'angleIndex': 'angle / 2: 0 left, 1 down-left, 2 down, 3 down-right, 4 right, 5 up-right, 6 up, 7 left; x mirrored when flipped',
        'body': [0], 'divot': [1],
        'armByAngle': BOSS_ROLES['armByAngle'],
        'drillByAngle': BOSS_ROLES['drillByAngle'],
        'drillSpinByAngle': BOSS_ROLES['drillSpinByAngle'],
        'drillSpinTicks': BOSS_ROLES['drillSpinTicks'],
        'drillTipByAngle': BOSS_ROLES['drillTipByAngle'],
        'rocketByPose': BOSS_ROLES['rocketByPose'], 'rocketFireByPose': BOSS_ROLES['rocketFireByPose'], 'poseIndex': BOSS_ROLES['poseIndex'],
        'chainLinks': [22, 23], 'defeatDebris': BOSS_ROLES['defeatDebris'],
        'line0Frames': BOSS_FIRE_FRAMES, 'flashFrames': flash_frames, 'excluded': [29],
        'debris': 'the mgz-piece debris group (End Boss Debris.kosm on line 2)',
    }
    lib.CATALOG['act2']['objectRoles']['egg-capsule'] = CAPSULE_ROLES


# * sub_22CE0 reads a packed 128-px-wide 4bpp bitmap; index k steps (k + 4) / 4 px across & (k + 4) / 8 rows down, so 0
# draws the 64 rows twice into 128x128 & k draws 4 / (k + 4) of it; sub_22C90 clamps k at $1C, word_22C50 hides 0-3
def prepare_zoom(boss):
    scaled_source = f'{LEVEL}/Misc/MGZ End Boss Scaled.bin'
    rows = lib.bitmap_pixels(lib.source(scaled_source), 1)
    assert len(rows) == 128 * 64
    pixels = b''.join(rows[y * 128:(y + 1) * 128] * 2 for y in range(64))
    lib.emit('objects', 'h2-mgz-end-boss-scaled', 128, 128, pixels, boss, {'x': 0, 'y': 0}, kind='mgz-end-boss-scaled', frame=0, wet=False, act=2, sourceArt=scaled_source, sourcePalette=BOSS_PALETTE, sourceRoutine='s3.asm:loc_4ACFC / sub_22C90 / sub_22CE0')
    mapping_source = 'General/Sprites/Level Misc/Map - Scaled Art.asm'
    boxes, _ = lib.mapping_frames(mapping_source)
    sizes = []
    for index in range(0x1C + 1):
        # each step's image fits its mapping frame, which reserves whole 32-px tiles from the top-left origin
        side = math.ceil(512 / (index + 4))
        width, height, _, pivot = lib.render_mapping(bytes(0x100 * 32), boxes[index])
        assert pivot == {'x': 0, 'y': 0} and side <= width and side <= height and min(width, height) < side + 32, (index, side, width, height)
        sizes.append(round(400 / (index + 4), 4))
    lib.CATALOG['act2']['zoom'] = {'name': 'h2-mgz-end-boss-scaled', 'sizes': sizes, 'firstVisibleIndex': 4, 'pivot': 'top-left, the mapping origin', 'source': 's3.asm:loc_4ACFC / sub_22C90 / sub_22CE0 (size percent = 400 / (index + 4)); checked against General/Sprites/Level Misc/Map - Scaled Art.asm frame bounds', 'note': 'the index starts at 4 and grows by 1 every 4 ticks (loc_4ACFC / $40); sizes are percent of the 128x128 costume'}


# a rip referenced in place
def sfx_record(sound_id, name):
    rip = lib.SFX / f'S3K_{sound_id}.wav'
    return lib.sound_record(name, rip, rip, {'soundTestId': sound_id, 'transformation': 'original rip referenced in place'})


def prepare_sounds():
    target = lib.ZONE / 'assets/sounds'
    target.mkdir(parents=True, exist_ok=True)
    # each act track is the rom render's intro, played once, & one driver pass of its loop (reference/s3k/music-rom);
    # act-complete, the end boss's intro & loop, invincibility & the miniboss are engine tracks
    # (tools/media/prepare-engine-assets.py)
    for name in ['marble-garden-act1-intro', 'marble-garden-act1', 'marble-garden-act2-intro', 'marble-garden-act2']:
        record = lib.rom_music_record(name, target / (name + '.wav'))
        (lib.CATALOG['act2'] if name in ACT2_SOUNDS else lib.CATALOG)['sounds'].append(record)
    lib.CATALOG['sounds'] += [sfx_record(sound_id, name) for sound_id, name in SFX_NAMES.items()]


# save, then provenance w/ the layout & placement sources each act reads, then the validation receipt
def finish():
    lib.save_catalog()
    for relative in ['s3.asm', 'sonic3k.asm'] + [f'{LEVEL}/{kind}/{act}.bin' for act in [1, 2] for kind in ['Layout', 'Object Pos', 'Ring Pos']]:
        lib.source(relative)
    lib.provenance('Marble Garden Zone Acts 1 and 2', TRANSFORMATIONS, OWNERS)
    lib.validate_catalog({'world': 'dry terrain as cropped bases plus AniPLC_MGZ patches per bank, proven against the full render; MGZ1_Deform and MGZ2_BGDeform bands as deformed strips plus act 2\'s static lower plane; act 2 quake images, collapse columns and rising-floor boxes from their s3.asm tables; objects, the miniboss, the end boss and sounds catalogued'}, OWNERS)


# an sfx SFX_NAMES gained after the last full pass joins the end of act 1's sounds, where prepare_sounds places it; a
# catalog from before the animals gains them at the end of act 1's objects, where the full pass places them
def refresh():
    lib.refresh_records(VGMS)
    held = {record['name'] for record in lib.CATALOG['sounds']}
    lib.CATALOG['sounds'] += [sfx_record(sound_id, name) for sound_id, name in SFX_NAMES.items() if name not in held]
    if not any(record['kind'] == 'enemy-score' for record in lib.CATALOG['objects']):
        prepare_animals(lib.palettes(f'{LEVEL}/Palettes/Main.bin'))
    finish()
    print({'mode': 'refresh-records', 'sources': len(lib.SOURCES), 'assetsVerified': lib.output_count(lib.CATALOG)})


# * the pass order is the catalog's entry order and the provenance source order
def main():
    pals = lib.palettes(f'{LEVEL}/Palettes/Main.bin')
    lib.CATALOG['act2'] = {'terrain': [], 'background': [], 'objects': [], 'sounds': [], 'animations': {}, 'objectRoles': {}}
    started = time.perf_counter()
    for act in [1, 2]:
        chunks = world.chunk_renders(act)
        world.prepare_terrain(act, pals, chunks)
    terrain_seconds = round(time.perf_counter() - started, 1)
    prepare_objects(pals)
    prepare_objects_act2(pals)
    prepare_animals(pals)
    prepare_sounds()
    lib.CATALOG['status'] = 'prepared from original game data; integration validation remains with the player'
    finish()
    print({section: len(lib.CATALOG[section]) for section in ['terrain', 'background', 'objects', 'sounds']} | {'act2': {section: len(lib.CATALOG['act2'][section]) for section in ['terrain', 'background', 'objects', 'sounds']}, 'chunkPasses': {key: round(value, 1) for key, value in lib.PASS_STATS.items()}, 'worldSeconds': terrain_seconds})
