# zones/launch-base/intake/intake_launch.py
# decode the launch pose and the two ground splashes from the native mappings and tile cues

from pathlib import Path

import s3k_assets as lib

PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
POLISH = {}
LAUNCH_FRAMES = lib.read_original('zones/launch-base/intake/intake_launch.py', 'LAUNCH_FRAMES', list)
TRANSFORMATIONS = [
    'The Act 1 launch uses AniSonic10, AniTails10 and AniKnuckles10 with their original mappings, DPLCs and '
    'line-zero palettes. Facing-left costumes mirror each image about its source origin. Dash dust animation 4 '
    'uses Splash Drown.unc with the Dash Dust mappings and cues at the launch surface.',
]


def _emit(name, image, palette, **metadata):
    width, height, indices, pivot = image
    if not any(indices):
        raise ValueError(f'empty launch frame {name}')
    return PLAYER.emit(POLISH, lib.ZONE / 'assets/polish', 'launchIntro', 'lbz-launch-' + name,
                       width, height, lib.rgba_bytes(indices, palette), pivot, **metadata)


def _frames(actor, frames, palette, mappings):
    base = f'General/Sprites/{actor}'
    art_path = f'{base}/Art/{actor}.unc'
    mapping, plc = f'{base}/Map - {actor}.asm', f'{base}/DPLC - {actor}.asm'
    art, cues = lib.source(art_path), lib.dplc_frames(plc)
    maps = mappings(mapping, actor, frames)
    lib.source(f'{base}/Anim - {actor}.asm')
    for frame in frames:
        width, height, pixels, pivot = lib.render_mapping(lib.dplc_art(art, cues[frame]), maps[frame])
        for side in ('right', 'left'):
            flip = side == 'left'
            image = (width, height, lib.flip(pixels, width, height, flip, False),
                     {'x': width - pivot['x'] if flip else pivot['x'], 'y': pivot['y']})
            _emit(f'{actor.lower()}-{frame}-{side}', image, palette,
                  sourceArt=art_path, sourceMapping=mapping, sourceDplc=plc, sourceFrame=frame, mirrored=flip)


def prepare(pals):
    POLISH['launchIntro'] = []
    # the rider intake reads only the requested character mappings, avoiding expressions in unrelated super poses
    mappings = lib.load_module(Path(__file__).with_name('intake_riders.py'))._maps
    knuckles = lib.genesis_rgb(lib.source('General/Sprites/Knuckles/Palettes/Main.bin')) + pals[0][48:]
    for actor, frames in LAUNCH_FRAMES:
        _frames(actor, frames, knuckles if actor == 'Knuckles' else pals[0], mappings)
    base = 'General/Sprites/Dash Dust'
    art_path, mapping, plc = f'{base}/Splash Drown.unc', f'{base}/Map - Dash Dust.asm', f'{base}/DPLC - Dash Dust.asm'
    lib.source(f'{base}/Anim - Dash Dust.asm')
    art, (maps, _), cues = lib.source(art_path), lib.mapping_frames(mapping), lib.dplc_frames(plc)
    for frame in range(0x16, 0x1E):
        image = lib.render_mapping(lib.dplc_art(art, cues[frame]), maps[frame])
        # the splash uses the same color entries in both playable palettes
        _emit(f'dust-{frame}', image, pals[0], sourceArt=art_path, sourceMapping=mapping, sourceDplc=plc,
              sourceFrame=frame)
