# tools/media/prepare-knuckles-assets.py
# cut playable knuckles' advance 3 poses & decode his s3k life icon into assets/player/knuckles/ & the catalog's knuckles section

import s3k_assets as lib

# tools/media/prepare-player-assets.py's crop, mirror & emit helpers & push rule; prepare-engine-assets.py's hud piece
PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
ENGINE = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')
OUT = lib.PROJECT / 'assets/player/knuckles'
CATALOG = lib.PROJECT / 'assets/characters-catalog.json'
SHEET = lib.PROJECT / 'reference/hydrocity/polish/advance3-knuckles.png'
SHEET_SHA256 = lib.read_original('tools/media/prepare-knuckles-assets.py', 'SHEET_SHA256', str)
# the private sprite curation the crop rects come from (its catalog original is byte-identical to our sheet);
# catalogs record its path from the repo root, like zones/hydrocity/intake/prepare-polish-assets.py's knuckles cutscene
CURATION_ROOT = lib.read_original('tools/media/prepare-knuckles-assets.py', 'CURATION_ROOT', str)
CURATION = CURATION_ROOT + '/data/curation/knuckles.json'
CURATION_SHA256 = lib.read_original('tools/media/prepare-knuckles-assets.py', 'CURATION_SHA256', str)
CLIP = lib.read_original('tools/media/prepare-knuckles-assets.py', 'CLIP', str)
LIFE_ICON_ART = lib.read_original('tools/media/prepare-knuckles-assets.py', 'LIFE_ICON_ART', str)
# Pal_Knuckles, which a knuckles game loads into palette line 0 (the hud's lives piece draws on line 0)
KNUCKLES_PALETTE = lib.read_original('tools/media/prepare-knuckles-assets.py', 'KNUCKLES_PALETTE', str)
# a body-aligned pose's opaque centre sits this far above its pivot, sonic's rev ball rule
# (tools/media/prepare-player-assets.py standing_poses): at the 1.0625 scale it lands within 0.2 px of the player centre
BODY_LIFT = lib.read_original('tools/media/prepare-knuckles-assets.py', 'BODY_LIFT', float)
# the push fallback's stepping-walk poses; AniKnuckles04's frame time is Sonic's, ($800 - |ground_vel|) >> 6 plus 1:
# 33 ticks at zero speed over its 4 ROM poses, a 132-tick cycle spread over these
PUSH_RECTS = lib.read_original('tools/media/prepare-knuckles-assets.py', 'PUSH_RECTS', list)
PUSH_TICKS = round(4 * ((0x800 >> 6) + 1) / len(PUSH_RECTS))
# the top share of a reach pose's rows that holds its hands (the feet below can reach as far)
HAND_ROWS = lib.read_original('tools/media/prepare-knuckles-assets.py', 'HAND_ROWS', float)

# pose: [(clip, [(1-based clip frame, x, y, w, h)])], alignment, ticks per frame, note; every
# pose faces left on the sheet. detail: tools/NOTES.md#knuckles_poses
POSES = lib.read_original('tools/media/prepare-knuckles-assets.py', 'POSES', dict)
# the push's ticks follow from its pose count, so its entry is built here, in the emit order
KNUCKLES_POSES = {
    'idle': POSES['idle'], 'walk': POSES['walk'], 'run': POSES['run'], 'roll': POSES['roll'],
    'spindash': POSES['spindash'], 'skid': POSES['skid'],
    'push': ([('05-19-27', PUSH_RECTS)], 'reach', PUSH_TICKS,
             'fallback: the fists-forward stepping walk, no push in our catalogs; AniKnuckles04\'s 132-tick zero-speed '
             'cycle over its eight poses'),
    'duck': POSES['duck'], 'look_up': POSES['look_up'], 'hurt': POSES['hurt'], 'death': POSES['death'],
    'victory': POSES['victory'], 'glide': POSES['glide'], 'glide_turn': POSES['glide_turn'], 'fall': POSES['fall'],
    'slide': POSES['slide'], 'getup': POSES['getup'], 'climb': POSES['climb'], 'climb_idle': POSES['climb_idle'],
    'hang': POSES['hang'], 'ledge': POSES['ledge'],
}
# a pose whose frames play as a timeline of its cut poses (indices), the rest play their poses in order
TIMELINES = lib.read_original('tools/media/prepare-knuckles-assets.py', 'TIMELINES', dict)
# a pose whose frames are absolute views, unmirrored: each facing lists the same costumes, the right one reversed
ABSOLUTE = lib.read_original('tools/media/prepare-knuckles-assets.py', 'ABSOLUTE', set)
# a pose sharing another's costumes (same frames & alignment)
SHARED = lib.read_original('tools/media/prepare-knuckles-assets.py', 'SHARED', dict)
# a pose standing on another pose's floor (the same sheet clip), so the latch & the climb keep one baseline
FLOORS = lib.read_original('tools/media/prepare-knuckles-assets.py', 'FLOORS', dict)


# the opaque pixels of an rgba crop as (x, y) points
def opaque(width, height, pixels):
    return [(x, y) for y in range(height) for x in range(width) if pixels[(y * width + x) * 4 + 3]]


def half(value):
    return round(value * 2) / 2


# a cut pose's pivot in its own pixels, native (left) facing; floor is the clip's shared sheet floor
def pivot_of(alignment, width, height, pixels, actual, floor):
    if alignment == 'grip':
        return PLAYER.top_grip_pivot((width, height, pixels))
    points = opaque(width, height, pixels)
    if alignment == 'body':
        return {'x': width / 2, 'y': height / 2 + BODY_LIFT}
    if alignment == 'reach':
        hands = min(x for x, y in points if y < height * HAND_ROWS)
        return {'x': hands + PLAYER.PUSH_REACH, 'y': floor - actual[1]}
    # a pixel's centre is half a pixel past its index, so the mirror's pivot stays on the mirrored body
    return {'x': half(sum(x + 0.5 for x, _ in points) / len(points)), 'y': floor - actual[1]}


# a pose's crops per clip, each ((width, height, pixels, actual), clip frame), w/ each clip's floor (lowest opaque row)
def crops_of(source, pose):
    result = []
    for clip, rectangles in KNUCKLES_POSES[pose][0]:
        crops = [(PLAYER.crop(source, (x, y, x + w, y + h)), frame) for frame, x, y, w, h in rectangles]
        result.append((clip, crops, max(actual[3] for (_, _, _, actual), _ in crops)))
    return result


# one pose's cut poses, each (width, height, pixels, actual, pivot, curation frame id), sharing their clip's floor
def cut(source, pose):
    alignment = KNUCKLES_POSES[pose][1]
    shared_floor = crops_of(source, FLOORS[pose])[0][2] if pose in FLOORS else None
    poses = []
    for clip, crops, floor in crops_of(source, pose):
        floor = max(floor, shared_floor or floor)
        for (width, height, pixels, actual), frame in crops:
            pivot = pivot_of(alignment, width, height, pixels, actual, floor)
            poses.append((width, height, pixels, actual, pivot, f'{CLIP}{clip}-f{frame:03d}'))
    return poses


def emit(catalog, name, width, height, pixels, pivot, **metadata):
    return PLAYER.emit(catalog, OUT, 'costumes', name, width, height, pixels, pivot, **metadata)


# a pose's costumes by facing: the native left cut & its mirror, or an absolute view's one cut for both
def pose_costumes(catalog, source, pose):
    alignment, kind = KNUCKLES_POSES[pose][1], 'knuckles_' + pose
    left, right = [], []
    for index, (width, height, pixels, actual, pivot, frame_id) in enumerate(cut(source, pose)):
        common = {'kind': kind, 'frame': index, 'sourceId': 'advance3-knuckles', 'sourceCrop': actual,
                  'curationFrameId': frame_id}
        stem = 'knuckles-' + pose.replace('_', '-')
        if pose in ABSOLUTE:
            left.append(emit(catalog, f'{stem}-{index}', width, height, pixels, pivot, **common,
                             transformation=f'native crop; {alignment} alignment; absolute view, unmirrored'))
            continue
        mirrored = {'x': width - pivot['x'], 'y': pivot['y']}
        left.append(emit(catalog, f'{stem}-left-{index}', width, height, pixels, pivot, **common,
                         transformation=f'native crop; {alignment} alignment'))
        right.append(emit(catalog, f'{stem}-right-{index}', width, height, PLAYER.mirrored(width, height, pixels),
                          mirrored, **common, transformation=f'native crop; {alignment} alignment; horizontal mirror'))
    return left, (left[::-1] if pose in ABSOLUTE else right)


# every pose's animation, w/ its costumes emitted into catalog['costumes']
def animations(catalog, source):
    result, cuts = {}, {}
    for pose, (clips, alignment, ticks, note) in KNUCKLES_POSES.items():
        if pose in SHARED:
            left, right = cuts[SHARED[pose]]
        else:
            left, right = cuts[pose] = pose_costumes(catalog, source, pose)
        if pose in TIMELINES:
            left, right = [left[i] for i in TIMELINES[pose]], [right[i] for i in TIMELINES[pose]]
        result['knuckles_' + pose] = {
            'left': left, 'right': right, 'ticksPerFrame': ticks, 'source': 'advance3-knuckles', 'alignment': alignment,
            'curationClipIds': [CLIP + clip for clip, _ in clips], 'nativeFacing': 'left', 'note': note,
        }
    return result


# the hud's lives piece from the knuckles icon art on Pal_Knuckles as line 0 (prepare-engine-assets.py lives_piece)
def life_icon():
    payload, piece = ENGINE.lives_piece(LIFE_ICON_ART, KNUCKLES_PALETTE)
    width = height = 16
    path = OUT / 'knuckles-life-icon.png'
    lib.write_atomic(path, payload)
    return {'name': 'knuckles-life-icon', 'path': lib.rel(path), 'width': width, 'height': height,
            'pivot': {'x': width // 2, 'y': height // 2}, 'sha256': lib.sha(payload), 'bytes': len(payload),
            'kind': 'life-icon', 'paletteLine': 0, 'sourceArt': LIFE_ICON_ART, 'sourceMapping': ENGINE.HUD_MAP,
            'sourceMappingFrame': 0, 'sourcePiece': piece, 'sourcePalette': KNUCKLES_PALETTE,
            'sourceRoutine': 'sonic3k.asm:ArtTile_PlayerLifeIcon / PLC ArtNem_KnucklesLifeIcon; Pal_Knuckles',
            'transformation': 'nemesis decode; the hud lives piece (2x2 tiles, column-major) on Pal_Knuckles as '
                              'palette line 0; index 0 transparent; native 16x16'}


def sources():
    return [
        {'id': 'advance3-knuckles', 'path': lib.rel(SHEET), 'sha256': SHEET_SHA256,
         'url': 'https://www.sonicgalaxy.net/sprites-gba-sa-3/',
         'mediaUrl': 'https://www.sonicgalaxy.net/wp-content/img/sprites/gba/sa3/knuckles.png',
         'catalogOriginalPath': CURATION_ROOT + '/assets/originals/knuckles-sa3.png',
         'credit': 'SEGA / Sonic Team; Ren "Foxx" Ramos: ripper'},
        {'id': 'knuckles-curation-reference', 'catalogPath': CURATION, 'catalogSha256': CURATION_SHA256,
         'relationship': 'read-only crop-rect reference; final pixels extracted from our identical preserved sheet'},
        {'id': 'skdisasm', 'repository': 'https://github.com/sonicretro/skdisasm', 'commit': lib.COMMIT,
         'credit': 'SEGA / Sonic Team; preserved by the Sonic Retro disassembly contributors',
         'records': list(lib.SOURCES.values())},
    ]


# the catalog's knuckles section rewritten in place, so the other characters' sections keep their bytes
def main():
    assert lib.sha(SHEET.read_bytes()) == SHEET_SHA256
    source = PLAYER.read_png(SHEET)
    section = {'costumes': []}
    section['animations'] = animations(section, source)
    section['lifeIcon'] = life_icon()
    section['sources'] = sources()
    # the curation sits beside the main checkout (a worktree lacks it): checked when present, never recorded
    curation = lib.PROJECT / CURATION
    assert not curation.is_file() or lib.sha(curation.read_bytes()) == CURATION_SHA256
    names = [entry['name'] for entry in section['costumes']]
    assert len(set(names)) == len(names)
    assert all(name in names for animation in section['animations'].values() for name in animation['left'] + animation['right'])
    lib.update_character_section(CATALOG, 'knuckles', section)
    print({'costumes': len(names), 'animations': len(section['animations']), 'lifeIcon': section['lifeIcon']['sha256']})


if __name__ == '__main__':
    main()
