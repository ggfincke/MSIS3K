# zones/mushroom-hill/intake/intake_badniks.py
# draw the mushroom hill badniks, their children and the cluckoid's leaves

import re

import s3k_assets as lib

SPRITES = 'General/Sprites'
LEVEL = 'Levels/MHZ'
MISC_ART = f'{LEVEL}/Nemesis Art/Misc Art.nem'
LEAF_TILE = 0x1C
# the dragonfly's tail turns over at each end of its climb, so its two frames repeat upside down this far on
UPSIDE_DOWN = 16
TRANSFORMATIONS = [
    'PLCKosM_MHZ1 and PLCKosM_MHZ2 supply the Madmole, Mushmeanie, Dragonfly and Cluckoid Arrow. Butterdroid and '
    'Cluckoid load uncompressed tiles through one object DPLC per mapping frame. Source frame numbers are kept, and '
    'Dragonfly tail frames 5 and 6 repeat upside down as 21 and 22.',
    'ArtNem_MHZMisc from tile $1C supplies the Cluckoid leaves on line 3: Map_MHZPollen as frames 0 to 3 and '
    'Map_MHZBigLeaves as frames 4 to 7. The first frame also carries the breath timing and the leaf starting offsets.',
    'The Madmole, the Mushmeanie cap and the leaves use seasonal lines, so the zone recolours them with '
    'its other objects.',
]


def _values(label, count):
    lines = lib.source('sonic3k.asm').decode().split('\n' + label + ':', 1)[1].splitlines()[1:]
    values = []
    for line in lines:
        match = re.match(r'\s*dc\.[bw]\s+([^;]+)', line)
        if not match:
            break
        values.extend(lib.asm_number(token) for token in match[1].split(','))
    if len(values) != count:
        raise ValueError(f'{label} has {len(values)} values, expected {count}')
    return values


def _tables():
    offsets = _values('word_8E438', 64)
    return {'breath': _values('byte_8E418', 31), 'leaf_x': offsets[::2], 'leaf_y': offsets[1::2]}


def _emit(kind, frame, image, pals, *, act=1, **metadata):
    width, height, pixels, pivot = image
    name, second = (f'h2-{kind}-{frame}', {'act': 2}) if act == 2 else (f'{kind}-{frame}', {})
    lib.emit_object_variants(name, width, height, pixels, pals, pivot, ('dry',), (), kind, frame, **second, **metadata)


def _moduled(name):
    folder = f'{SPRITES}/{name.split()[0]}'
    source, mapping = f'{folder}/{name}.kosm', f'{folder}/Map - {name}.asm'
    return lib.decompress(source), lib.mapping_frames(mapping)[0], {'sourceArt': source, 'sourceMapping': mapping}


def _slotted(name):
    folder = f'{SPRITES}/{name}'
    source, mapping, dplc = f'{folder}/{name}.unc', f'{folder}/Map - {name}.asm', f'{folder}/DPLC - {name}.asm'
    art, frames = lib.source(source), lib.mapping_frames(mapping)[0]
    loads = lib.dplc_frames(dplc, object_format=True)
    for frame, (pieces, load) in enumerate(zip(frames, loads, strict=True)):
        image = lib.render_mapping(lib.dplc_art(art, load, object_format=True), pieces, 1)
        yield frame, image, {'sourceArt': source, 'sourceMapping': mapping, 'sourceDplc': dplc,
                             'sourceRoutine': f'sonic3k.asm:Obj_{name} / Perform_DPLC'}


def _madmole(pals):
    art, frames, origin = _moduled('Madmole')
    for frame, pieces in enumerate(frames):
        kind, routine = ('madmole', 'loc_8D602') if frame < 5 else ('madmole-shot', 'loc_8D6E6')
        if frame == len(frames) - 1:
            kind, routine = 'madmole-mound', 'Obj_Madmole'
        _emit(kind, frame, lib.render_mapping(art, pieces, 0), pals, sourceRoutine=f'sonic3k.asm:{routine}', **origin)


def _mushmeanie(pals):
    art, frames, origin = _moduled('Mushmeanie')
    for frame, pieces in enumerate(frames):
        kind, line, routine = ('mushmeanie', 1, 'Obj_Mushmeanie') if frame else ('mushmeanie-cap', 2, 'loc_8DC14')
        image = lib.render_mapping(art, pieces, line)
        _emit(kind, frame, image, pals, sourceRoutine=f'sonic3k.asm:{routine}', **origin)


def _dragonfly(pals):
    art, frames, origin = _moduled('Dragonfly')
    for frame, pieces in enumerate(frames):
        # frame 9 is empty and the game hides the wings on it
        if not pieces:
            continue
        image = lib.render_mapping(art, pieces, 1)
        if frame < 5:
            _emit('dragonfly-head', frame, image, pals, sourceRoutine='sonic3k.asm:Obj_Dragonfly', **origin)
        elif frame < 7:
            width, height, pixels, pivot = image
            turned = (width, height, lib.flip(pixels, width, height, False, True),
                      {'x': pivot['x'], 'y': height - pivot['y']})
            for number, view in ((frame, image), (frame + UPSIDE_DOWN, turned)):
                _emit('dragonfly-tail', number, view, pals, sourceRoutine='sonic3k.asm:loc_8DE26', sourceFrame=frame,
                      **origin)
        else:
            _emit('dragonfly-wings', frame, image, pals, sourceRoutine='sonic3k.asm:loc_8DF3C', **origin)


def _leaves(pals):
    art = lib.decompress(MISC_ART)[LEAF_TILE * 32:]
    for first, name in ((0, 'Pollen Leaves'), (4, 'Big Leaves')):
        mapping = f'{LEVEL}/Misc Object Data/Map - {name}.asm'
        for source_frame, pieces in enumerate(lib.mapping_frames(mapping)[0]):
            frame = first + source_frame
            # the runtime takes both cluckoid tables from the first frame's record
            tables = {} if frame else {'cluckoidTables': _tables()}
            _emit('cluckoid-leaf', frame, lib.render_mapping(art, pieces, 3), pals, sourceArt=MISC_ART,
                  sourceMapping=mapping, sourceFrame=source_frame, artTileOffset=LEAF_TILE,
                  sourceRoutine='sonic3k.asm:loc_8E236', **tables)


def prepare(pals):
    _madmole(pals)
    _mushmeanie(pals)
    _dragonfly(pals)
    for frame, image, info in _slotted('Butterdroid'):
        _emit('butterdroid', frame, image, pals, **info)
    # only act 2 places cluckoids, and both acts share line 1
    for frame, image, info in _slotted('Cluckoid'):
        _emit('cluckoid', frame, image, pals, act=2, **info)
    art, frames, origin = _moduled('Cluckoid Arrow')
    _emit('cluckoid-arrow', 0, lib.render_mapping(art, frames[0], 1), pals, act=2,
          sourceRoutine='sonic3k.asm:loc_8E2BE / PLCKosM_MHZ2', **origin)
    _leaves(pals)
    if not any(sound['name'] == 'enemy-breath' for sound in lib.CATALOG['sounds']):
        path = lib.SFX / 'S3K_97.wav'
        lib.CATALOG['sounds'].append(lib.sound_record('enemy-breath', path, path, {'soundTestId': '97'}))
