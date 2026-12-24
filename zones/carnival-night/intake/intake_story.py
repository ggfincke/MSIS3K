# zones/carnival-night/intake/intake_story.py
# carnival night's act 2 story art: the cutscene knuckles & his mirror, the gray buttons & the bubbler

import s3k_assets as lib

COMMON = lib.read_original('zones/carnival-night/intake/intake_story.py', 'COMMON', str)
KNUX = f'{COMMON}/Knuckles/Cutscene'
KNUX_ART, KNUX_MAP, KNUX_DPLC, KNUX_PAL = f'{KNUX}/Cutscene Main.unc', f'{KNUX}/Map - Cutscene Knuckles.asm', f'{KNUX}/DPLC - Cutscene Knuckles.asm', f'{KNUX}/Pal.bin'
KNUX_ROUTINE = lib.read_original('zones/carnival-night/intake/intake_story.py', 'KNUX_ROUTINE', str)
# the Map_CutsceneKnux frames the two act 2 scripts show: spin & ball, the walk, the stand & the laugh
KNUX_POSES = lib.read_original('zones/carnival-night/intake/intake_story.py', 'KNUX_POSES', list)
KNUX_FRAMES = [*KNUX_POSES[0], *range(0xA, 0x12), *KNUX_POSES[1]]
# the x-flipped twin of frame f is frame f + MIRRORED
MIRRORED = lib.read_original('zones/carnival-night/intake/intake_story.py', 'MIRRORED', int)
# the engine's knuckles sprite turns about his feet, y_radius ($13) below the object's centre
Y_RADIUS = lib.read_original('zones/carnival-night/intake/intake_story.py', 'Y_RADIUS', int)
BUTTON_ART, BUTTON_MAP = f'{COMMON}/Buttons/Gray Button.nem', f'{COMMON}/Buttons/Map - Button.asm'
# Obj_CutsceneButton & Obj_CNZWaterLevelButton both set up from ObjDat_CutsceneButton (line 0): up & pressed
BUTTON_KINDS = lib.read_original('zones/carnival-night/intake/intake_story.py', 'BUTTON_KINDS', list)
BUBBLER_ART, BUBBLER_MAP = f'{COMMON}/Bubbles/Bubbles.nem', f'{COMMON}/Bubbles/Map - Bubbler.asm'
TRANSFORMATION = lib.read_original('zones/carnival-night/intake/intake_story.py', 'TRANSFORMATION', str)


def _emit_knuckles(frame, rendered, palette, **metadata):
    width, height, pixels, pivot = rendered
    assert any(pixels), frame
    lib.emit('objects', f'h2-cutscene-knuckles-{frame}', width, height, pixels, palette, {'x': pivot['x'], 'y': pivot['y'] + Y_RADIUS}, kind='cutscene-knuckles', frame=frame, wet=False, act=2,
             sourceArt=KNUX_ART, sourceMapping=KNUX_MAP, sourceDplc=KNUX_DPLC, sourcePalette=KNUX_PAL, sourceRoutine=KNUX_ROUTINE, **metadata)


# Perform_DPLC reads count - 1 & packs each entry's tile offset above a four-bit count, the object dplc format; the
# mirror is the genesis x-flip of every piece (x -> -x - width), so the whole frame flips about its origin
def prepare_knuckles(pals):
    palette = bytearray(pals[0])
    palette[16 * 3:32 * 3] = lib.genesis_rgb(lib.source(KNUX_PAL))
    art, (mappings, _), loads = lib.source(KNUX_ART), lib.mapping_frames(KNUX_MAP), lib.dplc_frames(KNUX_DPLC, object_format=True)
    rendered = {frame: lib.render_mapping(lib.dplc_art(art, loads[frame], object_format=True), mappings[frame], 1) for frame in KNUX_FRAMES}
    for frame in KNUX_FRAMES:
        _emit_knuckles(frame, rendered[frame], bytes(palette))
    for frame in KNUX_FRAMES:
        width, height, pixels, pivot = rendered[frame]
        _emit_knuckles(frame + MIRRORED, (width, height, lib.flip(pixels, width, height, True, False), {'x': width - pivot['x'], 'y': pivot['y']}), bytes(palette), sourceFrame=frame, mirrored=True)


# an act 2 line 0 frame dry & wet as h2-<kind>-<frame>
def _emit_line0(kind, frame, art, pieces, pals, **metadata):
    width, height, pixels, pivot = lib.render_mapping(art, pieces, 0)
    assert any(pixels), (kind, frame)
    lib.emit_object_variants(f'h2-{kind}-{frame}', width, height, pixels, pals, pivot, ('dry', 'wet'), (), kind, frame, act=2, **metadata)


def prepare_story(pals):
    prepare_knuckles(pals)
    art, (mappings, _) = lib.decompress(BUTTON_ART), lib.mapping_frames(BUTTON_MAP)
    for kind, routine in BUTTON_KINDS:
        for frame in [0, 1]:
            _emit_line0(kind, frame, art, mappings[frame], pals, sourceArt=BUTTON_ART, sourceMapping=BUTTON_MAP, sourceRoutine='sonic3k.asm:' + routine)
    art, (mappings, _) = lib.decompress(BUBBLER_ART), lib.mapping_frames(BUBBLER_MAP)
    for frame in range(9):
        _emit_line0('bubbler', frame, art, mappings[frame], pals, sourceArt=BUBBLER_ART, sourceMapping=BUBBLER_MAP, sourceRoutine='sonic3k.asm:Obj_Bubbler / Map_Bubbler')
