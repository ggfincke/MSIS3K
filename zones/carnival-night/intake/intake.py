# zones/carnival-night/intake/intake.py
# carnival night's media over the shared sonic 3 intake library, run by tools/media/prepare-assets.py --zone carnival-night
import time
from pathlib import Path

import s3k_assets as lib

# the terrain & background passes & the badniks' art live beside this file, so the records hash them as owners too
OWNERS = [Path(__file__).resolve().parent / name for name in ['intake_world.py', 'intake_badniks.py', 'intake_carriers.py', 'intake_bouncers.py', 'intake_boss.py', 'intake_story.py']]
world, badniks, carriers, bouncers, boss, story = (lib.load_module(owner) for owner in OWNERS)

COMMON, LEVEL = 'General/Sprites', 'Levels/CNZ'
# the giant ring & its flash, both on line 1 (ObjSlot_SSEntryRing / ObjSlot_SSEntryFlash)
GIANT_RING_SPECS = [
    ('giant-ring', f'{COMMON}/SS Entry/Entry Ring.unc', f'{COMMON}/SS Entry/Map - Entry Ring.asm', f'{COMMON}/SS Entry/DPLC - Special Stage Entry Ring.asm', 1, 'ObjSlot_SSEntryRing / AniRaw_SSEntryRing'),
    ('giant-ring-flash', f'{COMMON}/SS Entry/Entry Flash.unc', f'{COMMON}/SS Entry/Map - Entry Flash.asm', f'{COMMON}/SS Entry/DPLC - Special Stage Entry Flash.asm', 1, 'ObjSlot_SSEntryFlash / AniRaw_SSEntryFlash'),
]
# act 1's end sign in the same shape, & its stub (art, mapping), both on line 0 (ObjSlot_EndSigns / ObjDat_SignpostStub)
SIGN_SPEC = ('signpost', f'{COMMON}/Signpost/End Signs.unc', f'{COMMON}/Signpost/Map - End Signs.asm', f'{COMMON}/Signpost/DPLC - End Signs.asm', 0, 'Obj_EndSign / ObjSlot_EndSigns')
STUB_ART, STUB_MAP = f'{COMMON}/Signpost/Stub.nem', f'{COMMON}/Signpost/Map - Signpost Stub.asm'
KNUCKLES_PALETTE = 'General/Sprites/Knuckles/Palettes/Main.bin'
# the engine's cues, the watched edges & the results tally play these sonic 3 rips; ids from the sfx_* enumeration in
# sonic3k.constants.asm (phase $33); a later admission goes last
SFX_NAMES = lib.read_original('zones/carnival-night/intake/intake.py', 'SFX_NAMES', dict)
# the rom render's tracks (reference/s3k/music-rom): both acts' loops, and act 2's knuckles cutscene theme, whose intro
# plays once before its loop (hydrocity writes the same pieces for its own catalog)
MUSIC = lib.read_original('zones/carnival-night/intake/intake.py', 'MUSIC', list)
ACT2_SOUNDS = lib.read_original('zones/carnival-night/intake/intake.py', 'ACT2_SOUNDS', set)
# the notes on AnPal_CNZ's cycles & CNZ1_Deform's bands, which spell out their tables
WORLD_RULES = lib.read_original('zones/carnival-night/intake/intake.py', 'WORLD_RULES', list)
TRANSFORMATIONS = [
    'Kosinski, moduled Kosinski, and Nemesis decoded from original binary game assets with project-local dependency-free Python.',
    '8x8 4bpp tiles assembled into original 16x16 blocks and 128x128 chunks; x/y flips, palette lines, and priority preserved. Each chunk pass is cut into 32x32 cells; each pixel is assigned the banks that change it (its AniPLC_CNZ tile bank and every AnPal_CNZ palette bank whose colours it takes in any frame of that bank). The pixels no bank changes are the cell\'s static base (cellTable, layer 0), and each pixel group of one bank set is a patch on layer k (cellSets {layer: k}) whose frames run over the lcm of its banks\' periods on the stage clock; the intake proves base plus patches equal the cell rendered whole for every tick of the lcm of the banks the cell holds, in the dry palette and, where act 2\'s resting water ($A90) can reach, the Pal_CNZ_Water palette with the AnPal_CNZ water tables.',
    *WORLD_RULES,
    'Object mappings preserve original piece order, signed offsets, column-major sprite tiles, and pivot origins; the common kinds render in Pal_CNZ dry and Pal_CNZ_Water wet.',
    'The giant ring and its flash load each pose through their object DPLCs on palette line 1 of Pal_CNZ.',
    'The animals a defeated badnik frees (PLC_Animals_CNZ: Rabbit with Map_Animals5 and Blue Flicky with Map_Animals1, by the byte_2C7BA types 0 and 5) and the enemy score render on palette line 0, dry and wet.',
    'Badniks (PLCKosM_CNZ, palette line 1, dry and wet): the Clamer loads each pose through its object DPLC (Clamer.unc) and its shot (frame 9) from Clamer Shot.kosm at ArtTile_Clamer+$70; the Sparkle and the Batbot from their moduled Kosinski art. The Sparkle body frames 0 and 1 are also rendered y-flipped (frames 16 and 17), as Render_Sprites draws them after loc_89212 toggles render_flags bit 1.',
    'The act 1 miniboss (PLC_5C_5D: ArtNem_CNZMiniboss with Map_CNZMiniboss, and ArtNem_BossExplosion on line 0, dry and wet) renders on palette line 1 of Pal_CNZMiniboss (PalLoad_Line1): every mapping frame, -flash twins in word_6E150\'s grey set for the frames a hit flash can reach, and the body\'s colour $A pixels as overlays in each colour its palette scripts write.',
    'Music: the lock-on ROM render (reference/s3k/music-rom, mus_CNZ1 and mus_CNZ2 loop pieces, no intro); act-complete, the miniboss and the end boss are shared tracks of the engine catalog; effects reference the original rips in place.',
    'The act 2 end boss (PLC_6E: ArtNem_CNZEndBoss with Map_CNZEndBoss) renders dry on palette line 1 of Pal_CNZEndBoss (PalLoad_Line1): every mapping frame but the empty 9, plain flash twins at frame + 16 in word_6ED12\'s greys, and the magnets y-flipped at frame + 32; Robotnik\'s ship and head (Map_RobotnikShip) and the S&K egg capsule render dry on line 0.',
    story.TRANSFORMATION,
    'The act 1 end sign (Map_EndSigns, each pose through its object DPLC) and its stub (Map_SignpostStub) render dry on palette line 0 (Sonic\'s), but Knuckles\' face on Pal_Knuckles.',
]


def emit_frame(kind, frame, art, pieces, palette, line, act=1, **metadata):
    width, height, pixels, pivot = lib.render_mapping(art, pieces, line)
    assert any(pixels), (kind, frame)
    name = ('h2-' if act == 2 else '') + f'{kind}-{frame}'
    lib.emit('objects', name, width, height, pixels, palette, pivot, kind=kind, frame=frame, wet=False, act=act, **metadata)


# every frame of a kind that loads each pose through its object dplc, dry; frame_palettes names a frame's own line 0 file
def emit_dplc_kind(spec, palette, frame_palettes=None):
    kind, art_source, mapping_source, dplc_source, line, routine = spec
    art, (mappings, _), loads = lib.source(art_source), lib.mapping_frames(mapping_source), lib.dplc_frames(dplc_source, object_format=True)
    for frame, pieces in enumerate(mappings):
        colours, metadata, own = palette, {}, (frame_palettes or {}).get(frame)
        if own:
            line_0 = lib.genesis_rgb(lib.source(own))
            colours, metadata = line_0 + palette[len(line_0):], {'sourcePalette': own}
        emit_frame(kind, frame, lib.dplc_art(art, loads[frame], object_format=True), pieces, colours, line, **metadata, sourceArt=art_source, sourceMapping=mapping_source, sourceDplc=dplc_source, sourceRoutine='sonic3k.asm:' + routine)


# the common kinds in both water states, then the giant rings
def prepare_objects(pals):
    specs = [lib.COMMON_SPECS[kind] for kind in ['ring', 'checkpoint', 'explosion', 'monitor', 'spring', 'spikes']]
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs(specs, pals)
    for spec in GIANT_RING_SPECS:
        emit_dplc_kind(spec, pals[0])
    lib.CATALOG['objectRoles'] = {}


def prepare_animals(pals):
    excluded = lib.emit_animals([('Rabbit', 'Map - Animals 5.asm'), ('Blue Flicky', 'Map - Animals 1.asm')], pals, ('dry', 'wet'), 'sonic3k.asm:PLC_Animals_CNZ / byte_2C7BA / Obj_Animal')
    lib.CATALOG.setdefault('excludedMappingFrames', []).append(excluded)


# the end sign lands far above act 2's water & leaves w/ the camera, so its dry frames serve both acts; it goes after
# every other act 1 object so their costumes keep their index, where refresh appends it too
def prepare_sign(pals):
    art, (mappings, _) = lib.decompress(STUB_ART), lib.mapping_frames(STUB_MAP)
    for frame, pieces in enumerate(mappings):
        emit_frame('signpost-stub', frame, art, pieces, pals[0], 0, sourceArt=STUB_ART, sourceMapping=STUB_MAP, sourceRoutine='sonic3k.asm:ObjDat_SignpostStub')
    # frame 2 is knuckles' face, which only his own game lands on, so it takes his palette
    emit_dplc_kind(SIGN_SPEC, pals[0], {2: KNUCKLES_PALETTE})


def sfx_record(sound_id, name):
    rip = lib.SFX / f'S3K_{sound_id}.wav'
    return lib.sound_record(name, rip, rip, {'soundTestId': sound_id, 'transformation': 'original rip referenced in place'})


def add_music(name):
    target = lib.ZONE / 'assets/sounds'
    target.mkdir(parents=True, exist_ok=True)
    record = lib.rom_music_record(name, target / (name + '.wav'))
    (lib.CATALOG['act2'] if name in ACT2_SOUNDS else lib.CATALOG)['sounds'].append(record)


def prepare_sounds():
    for name in MUSIC:
        add_music(name)
    lib.CATALOG['sounds'] += [sfx_record(sound_id, name) for sound_id, name in SFX_NAMES.items()]


def finish():
    lib.save_catalog()
    for relative in ['sonic3k.asm'] + [f'{LEVEL}/{kind}/{act}.bin' for act in [1, 2] for kind in ['Layout', 'Object Pos', 'Ring Pos']]:
        lib.source(relative)
    lib.provenance('Carnival Night Zone Acts 1 and 2', TRANSFORMATIONS, OWNERS)
    lib.validate_catalog({'world': 'terrain as static cell bases plus AnPal_CNZ and AniPLC_CNZ patch layers, proven against the whole render; CNZ1_Deform bands as 512 px strips with palette patches and the $308 camera tiles as 8x8 stamps; common objects, giant rings, animals and sounds catalogued'}, OWNERS)


# a track MUSIC or an sfx SFX_NAMES gained after the last full pass joins the end of its act's sounds, where
# prepare_sounds places it; a catalog from before the end sign gains it at the end of act 1's objects
def refresh():
    lib.refresh_records({})
    held = {record['name'] for record in lib.CATALOG['sounds'] + lib.CATALOG['act2']['sounds']}
    for name in MUSIC:
        if name not in held:
            add_music(name)
    lib.CATALOG['sounds'] += [sfx_record(sound_id, name) for sound_id, name in SFX_NAMES.items() if name not in held]
    if not any(record['kind'] == 'signpost' for record in lib.CATALOG['objects']):
        prepare_sign(load_palettes())
    finish()


def load_palettes():
    return lib.palettes(f'{LEVEL}/Palettes/Main.bin', f'{LEVEL}/Palettes/Water.bin')


# * the pass order is the catalog's entry order and the provenance source order
def main():
    pals = load_palettes()
    lib.CATALOG['act2'] = {'terrain': [], 'background': [], 'objects': [], 'sounds': [], 'animations': {}, 'objectRoles': {}}
    started = time.perf_counter()
    for act in [1, 2]:
        world.prepare_terrain(act)
    terrain_seconds = round(time.perf_counter() - started, 1)
    prepare_objects(pals)
    prepare_animals(pals)
    badniks.prepare(pals)
    carriers.prepare_carriers(pals)
    bouncers.prepare_bouncers(pals)
    boss.prepare(pals)
    story.prepare_story(pals)
    prepare_sign(pals)
    prepare_sounds()
    lib.CATALOG['status'] = 'prepared from original game data; integration validation remains with the player'
    finish()
    print({section: len(lib.CATALOG[section]) for section in ['terrain', 'background', 'objects', 'sounds']} | {'act2': {section: len(lib.CATALOG['act2'][section]) for section in ['terrain', 'background', 'objects', 'sounds']}, 'world': world.STATS, 'worldSeconds': terrain_seconds})
