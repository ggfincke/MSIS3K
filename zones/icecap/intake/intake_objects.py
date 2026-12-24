# zones/icecap/intake/intake_objects.py
# draw the ice machinery, animals and arena actors from their mapped art

from functools import cache
from pathlib import Path

import s3k_assets as lib

LEVEL = 'Levels/ICZ'
COMMON = 'General/Sprites'
MAPS = f'{LEVEL}/Misc Object Data'
MISC1 = f'{LEVEL}/Nemesis Art/Misc Art 1.nem'
MISC2 = f'{LEVEL}/Nemesis Art/Misc Art 2.nem'
WALL = f'{MAPS}/Map - Wall and Column.asm'
PLAT = f'{MAPS}/Map - Platforms.asm'
BRIDGE = f'{MAPS}/Map - Collapsing Bridge.asm'
CORK = f'{MAPS}/Map - Cork Floor.asm'
highlights = lib.load_module(Path(__file__).with_name('intake_highlights.py'))
# each list maps a gameplay frame to its source frame; object AI owns the timing
SPEC_FRAMES = lib.read_original('zones/icecap/intake/intake_objects.py', 'SPEC_FRAMES', dict)
# art, mapping, palette line & source frames
SPECS = {
    'collapse-platform': ('level', BRIDGE, 2, SPEC_FRAMES['collapse-platform']),
    'collapse-bridge': ('level', BRIDGE, 2, SPEC_FRAMES['collapse-bridge']),
    'cork-floor': ('level', CORK, 2, SPEC_FRAMES['cork-floor']),
    'segment-column': ('level', WALL, 2, SPEC_FRAMES['segment-column']),
    'ice-cube-fragment': (MISC1, PLAT, 2, SPEC_FRAMES['ice-cube-fragment']),
    'freeze-shell-shard': (MISC1, PLAT, 2, SPEC_FRAMES['freeze-shell-shard']),
    'ice-wall-fragment': (f'{LEVEL}/Nemesis Art/Intro Sprites.nem', PLAT, 2, SPEC_FRAMES['ice-wall-fragment']),
    'ice-wall': ('level', WALL, 2, SPEC_FRAMES['ice-wall']),
    'crushing-column': ('level', WALL, 2, SPEC_FRAMES['crushing-column']),
    'crushing-column-extension': ('level', WALL, 2, SPEC_FRAMES['crushing-column-extension']),
    'stalactite': ('level', WALL, 2, SPEC_FRAMES['stalactite']),
    'ice-spikes': ('level', WALL, 2, SPEC_FRAMES['ice-spikes']),
    'path-platform': (MISC1, PLAT, 2, SPEC_FRAMES['path-platform']), 'ice-cube': (MISC1, PLAT, 2, SPEC_FRAMES['ice-cube']),
    'freezer': (MISC1, PLAT, 1, SPEC_FRAMES['freezer']),
    'swinging-platform': (MISC1, PLAT, 1, SPEC_FRAMES['swinging-platform']),
    'swing-chain': (MISC1, PLAT, 2, SPEC_FRAMES['swing-chain']),
    'path-start-child': ('level', WALL, 2, SPEC_FRAMES['path-start-child']),
    'path-impact': (MISC1, PLAT, 2, SPEC_FRAMES['path-impact']),
    'freeze-shell': (MISC1, PLAT, 2, SPEC_FRAMES['freeze-shell']),
    'freezer-puff': (MISC1, PLAT, 2, SPEC_FRAMES['freezer-puff']),
    'harmful-ice': (MISC1, PLAT, 2, SPEC_FRAMES['harmful-ice']),
    'ice-hazard-particle': (MISC1, PLAT, 2, SPEC_FRAMES['ice-hazard-particle']),
    'tension-platform': (MISC2, PLAT, 2, SPEC_FRAMES['tension-platform']),
    'tension-platform-support': (MISC1, PLAT, 2, SPEC_FRAMES['tension-platform-support']),
    'ice-block': (MISC2, PLAT, 2, SPEC_FRAMES['ice-block']), 'snow-pile': (MISC2, PLAT, 2, SPEC_FRAMES['snow-pile']),
    'tension-bridge': (MISC1, f'{MAPS}/Map - ICZ Tension Bridge.asm', 2, SPEC_FRAMES['tension-bridge']),
    'button': (f'{COMMON}/Buttons/Gray Button.nem', f'{COMMON}/Buttons/Map - Button.asm', 0, SPEC_FRAMES['button']),
    'star-pointer': (f'{COMMON}/Star Pointer/Star Pointer.kosm', f'{COMMON}/Star Pointer/Map - Star Pointer.asm',
                     1, SPEC_FRAMES['star-pointer']),
    'star-spike': (f'{COMMON}/Star Pointer/Star Pointer.kosm', f'{COMMON}/Star Pointer/Map - Star Pointer.asm',
                   1, SPEC_FRAMES['star-spike']),
    'icz-penguinator-snowdust': (f'{LEVEL}/KosinskiM Art/Snowdust.kosm', f'{MAPS}/Map - Snowdust.asm', 1, list(range(6))),
    'signpost-stub': (f'{COMMON}/Signpost/Stub.nem', f'{COMMON}/Signpost/Map - Signpost Stub.asm',
                      0, SPEC_FRAMES['signpost-stub']),
}
DPLC = {
    'penguinator': ('Penguinator/Penguinator.unc', 'Penguinator/Map - Penguinator.asm', 'Penguinator/DPLC - Penguinator.asm'),
    'signpost': ('Signpost/End Signs.unc', 'Signpost/Map - End Signs.asm', 'Signpost/DPLC - End Signs.asm'),
    'giant-ring': ('SS Entry/Entry Ring.unc','SS Entry/Map - Entry Ring.asm','SS Entry/DPLC - Special Stage Entry Ring.asm'),
    'giant-ring-flash': ('SS Entry/Entry Flash.unc','SS Entry/Map - Entry Flash.asm','SS Entry/DPLC - Special Stage Entry Flash.asm'),
}


@cache
def mappings(path):
    return lib.mapping_frames(path)[0]


def composite(layers):
    left = min(x-p['x'] for x,y,(w,h,px,p) in layers)
    top = min(y-p['y'] for x,y,(w,h,px,p) in layers)
    width = max(x-p['x']+w for x,y,(w,h,px,p) in layers)-left
    height = max(y-p['y']+h for x,y,(w,h,px,p) in layers)-top
    pixels = bytearray(width*height)
    for x,y,(w,h,px,pivot) in layers:
        for yy in range(h):
            for xx in range(w):
                color = px[yy*w+xx]
                if color:
                    pixels[(y-pivot['y']-top+yy)*width+x-pivot['x']-left+xx] = color
    return width,height,bytes(pixels),{'x':-left,'y':-top}


def mapping_fragments(kind, art, mapping, indices, palettes, sets, *, centered=False):
    frame = 0
    for index in indices:
        for piece_index, piece in enumerate(mappings(mapping)[index]):
            width, height, pixels, pivot = lib.render_mapping(art, [piece], 2)
            if centered:
                pivot = {'x': width // 2, 'y': height // 2}
            lib.emit_object_variants(f'{kind}-{frame}', width, height, pixels, palettes, pivot,
                                     ('dry', 'wet'), sets, kind, frame, sourceMapping=mapping,
                                     sourceFrame=index, sourcePiece=piece_index)
            frame += 1


def prepare():
    pals = lib.palettes(f'{LEVEL}/Palettes/1.bin',f'{LEVEL}/Palettes/Act 2 Water.bin')
    sets = highlights.object_sets(pals[0])
    lib.CATALOG['objectIntakeGaps'] = lib.render_object_specs(list(lib.COMMON_SPECS.values()), pals, sets=sets)
    level = (lib.PROJECT/'reference/icecap/decoded/act1/tiles/combined.bin').read_bytes()[32:]
    for kind,(source,mapping,line,frames) in SPECS.items():
        art = level if source == 'level' else lib.decompress(source)
        for frame, index in enumerate(frames):
            logical_frame = index if kind in ('segment-column', 'cork-floor') else frame
            lib.emit_object(kind, logical_frame, art, mappings(mapping)[index], pals, line, sets=sets,
                            sourceMapping=mapping, sourceFrame=index)
    for kind,paths in DPLC.items():
        art,mapping,dplc = [f'{COMMON}/{p}' for p in paths]
        loads, tiles = lib.dplc_frames(dplc,object_format=True),lib.source(art)
        for frame,(pieces,load) in enumerate(zip(mappings(mapping),loads)):
            if pieces:
                lib.emit_object(kind,frame,lib.dplc_art(tiles,load,object_format=True),pieces,pals,
                                0 if kind=='signpost' else 1,sets=sets,sourceArt=art,sourceMapping=mapping)
    width, height, pixels, pivot = lib.render_mapping(level, mappings(WALL)[5], 2)
    lib.emit_object_variants('ice-spikes-1', width, height, lib.flip(pixels, width, height, False, True), pals,
                             {'x': pivot['x'], 'y': height - pivot['y']}, ('dry', 'wet'), sets, 'ice-spikes', 1,
                             sourceMapping=WALL, sourceFrame=5, flipY=True)
    mapping_fragments('collapse-platform-fragment', level, BRIDGE, [2], pals, sets)
    mapping_fragments('collapse-bridge-fragment', level, BRIDGE, [4, 5], pals, sets)
    mapping_fragments('cork-fragment', level, CORK, [1], pals, sets, centered=True)
    lib.load_module(Path(__file__).with_name('intake_encounters.py')).prepare(pals, composite)
    excluded = lib.emit_animals([('Penguin','Map - Animals 5.asm'),('Seal','Map - Animals 4.asm')],pals,
                                ('dry','wet'),'PLC_Animals_ICZ')
    lib.CATALOG.setdefault('excludedMappingFrames',[]).append(excluded)
