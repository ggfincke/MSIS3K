# tools/media/prepare-tails-assets.py
# cut advance 3 tails' poses & detached tail, decode his s3k life icon & record his flight sounds into the tails section of assets/characters-catalog.json
import json

import s3k_assets as lib

# read-only png, crop, mirror & emit helpers (the marble garden polish script reads them the same way)
PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
sha, read_png, crop, mirrored = lib.sha, PLAYER.read_png, PLAYER.crop, PLAYER.mirrored
OUT = lib.PROJECT / 'assets/player/tails'
CATALOG = lib.PROJECT / 'assets/characters-catalog.json'
# the catalog's prepared (transparent-keyed) advance 3 sheet, the copy marble garden's polish script pins
SHEET = lib.PROJECT / 'reference/marble-garden/polish/tails-advance-3.png'
SHEET_SHA256 = lib.read_original('tools/media/prepare-tails-assets.py', 'SHEET_SHA256', str)
# the private sprite curation the clips & rects come from, beside this repository (zones/marble-garden pins the same)
CURATION_ROOT = lib.read_original('tools/media/prepare-tails-assets.py', 'CURATION_ROOT', str)
CURATION = CURATION_ROOT + '/data/curation/tails.json'
CURATION_SHA256 = lib.read_original('tools/media/prepare-tails-assets.py', 'CURATION_SHA256', str)
PARTS = CURATION_ROOT + '/data/parts/tails-amy-rouge.json'
PARTS_SHA256 = lib.read_original('tools/media/prepare-tails-assets.py', 'PARTS_SHA256', str)
CLIP = lib.read_original('tools/media/prepare-tails-assets.py', 'CLIP', str)
# the catalog's 83.3 ms per pose, at 60 Hz
TICKS = lib.read_original('tools/media/prepare-tails-assets.py', 'TICKS', int)
# a standing pose's pivot sits this far behind the face's front (the cheek fur & bangs), under tails' body as sonic's
# idle pivot sits 11 px behind his toe; the head band is the rows 5 to 13 below the head's top
FACE_BACK, HEAD_BAND, HEAD_WIDTH = 9, (5, 13), 20
# the compact ball's cells on the sheet sit 36 px apart w/ centres at 32 mod 36, so its frames never jitter
BALL_GRID, BALL_CELL = 36, 32
# the spindash rev's ball is the frame's front 22 px
SPIN_HALF = lib.read_original('tools/media/prepare-tails-assets.py', 'SPIN_HALF', int)

# pose: (clip, its picked rects x, y, w, h, alignment, description); only the grip faces right. the rects are the parts
# file's frames (tails-advance-3-x<x>-y<y>-w<w>-h<h>) the clip lists. detail: tools/NOTES.md#prepare-tails-assets
POSES = lib.read_original('tools/media/prepare-tails-assets.py', 'POSES', dict)
# the loops that start past their first pose
LOOP_FROM = lib.read_original('tools/media/prepare-tails-assets.py', 'LOOP_FROM', dict)
# poses not in our catalogs: (the real pose they reuse, its ticks per pose, why)
FALLBACKS = {
    # AniTails04's $FD push runs (0x800 - |gsp|) >> 6 plus 1 frames a pose, 33 at rest over its 4 poses: the walk's 11
    # share that 132-tick cycle (tools/media/prepare-player-assets.py PUSH_TICKS derives sonic's the same way)
    'push': ('walk', round(4 * ((0x800 >> 6) + 1) / 11), 'no push in our catalogs; the walking stride in place at S3K\'s resting push rate'),
    # AniTails25 swims at 7 + 1 frames a pose & AniTails27 tires at 4 + 1
    'swim': ('fly', 8, 'no swim in our catalogs; the propeller flight at AniTails25\'s 8 frames a pose'),
    'swim_tired': ('fly_tired', 5, 'no tired swim in our catalogs; the exhausted flight at AniTails27\'s 5 frames a pose'),
}
# the pose keys in the placeholder's order (engine/presentation/tails_render.py & the moveset code against them)
BODY_POSES = lib.read_original('tools/media/prepare-tails-assets.py', 'BODY_POSES', list)
# Obj_Tails_Tail's AniTails_Tail scripts by pose key (frame time + 1): every advance 3 body but the roll's ball draws
# its own tails, so those keys hold the blank costume
TAIL_POSES = lib.read_original('tools/media/prepare-tails-assets.py', 'TAIL_POSES', dict)
# the detached tail phases (row0513-f12-19) hang down; a quarter turn counterclockwise trails them behind a left-facing
# ball, exactly as the sheet's own spinball w/ trailing tails (row0564-f11-18) draws them over its compact ball
TAIL = lib.read_original('tools/media/prepare-tails-assets.py', 'TAIL', tuple)
TAIL_COMPOSITE = lib.read_original('tools/media/prepare-tails-assets.py', 'TAIL_COMPOSITE', tuple)
# per composite frame: the turned tail's & the ball's (roll frame i % 4) places in it, measured by exact pixel match
TAIL_PLACES = lib.read_original('tools/media/prepare-tails-assets.py', 'TAIL_PLACES', list)
BALL_PLACES = lib.read_original('tools/media/prepare-tails-assets.py', 'BALL_PLACES', list)
# the hud lives piece (tools/media/prepare-engine-assets.py life_icon) w/ s3's ArtNem_TailsLifeIcon (PLC_07) in place of
# sonic's; Pal_SonicTails line 0 colours both
ICON_ART = lib.read_original('tools/media/prepare-tails-assets.py', 'ICON_ART', str)
# sfx_Flying ($BA) & sfx_FlyTired ($BB), which Tails_Move_FlySwim plays every 16 frames of flight, on the engine's
# characters cues (engine/presentation/audio.py CHARACTER_EFFECTS)
SOUNDS = lib.read_original('tools/media/prepare-tails-assets.py', 'SOUNDS', dict)
ENGINE = lib.load_module(lib.PROJECT / 'tools/media/prepare-engine-assets.py')


def opaque(image, x, y):
    width, _, pixels = image
    return pixels[(y * width + x) * 4 + 3] != 0


def pixel(image, x, y):
    width, _, pixels = image
    return pixels[(y * width + x) * 4:(y * width + x) * 4 + 4]


# the sheet's tight crop of rect, which must be the parts file's own tight frame; (width, height, pixels)
def cut(source, rect):
    left, top, width, height = rect
    width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
    assert actual == [left, top, left + width, top + height], rect
    return width, height, pixels


# a quarter turn counterclockwise: the bottom row becomes the right column
def quarter_turn(image):
    width, height, _ = image
    pixels = b''.join(pixel(image, width - 1 - y, x) for y in range(width) for x in range(height))
    return height, width, pixels


# the face's front: the leftmost opaque column of the head band, below the head's top in its front columns (a raised
# tail never sets that top)
def face_front(image):
    width, height, _ = image
    top = min(y for y in range(height) for x in range(min(HEAD_WIDTH, width)) if opaque(image, x, y))
    rows = range(top + HEAD_BAND[0], min(top + HEAD_BAND[1], height))
    return min(x for y in rows for x in range(width) if opaque(image, x, y))


# a pose's pivot at rect, on the clip's floor (the sheet row its poses stand on). face: FACE_BACK behind the
# face's front; shoes: over the lowest rows' middle (marble garden's flight cut); ball: the compact ball's grid cell
# centre; rev: SPIN_HALF behind the rev's front; body: sonic's death anchor, 11 px below the centre
def pivot_of(alignment, image, rect, floor):
    if alignment == 'grip':
        return PLAYER.top_grip_pivot(image)
    width, height, _ = image
    left, top = rect[0], rect[1]
    if alignment == 'body':
        return {'x': width / 2, 'y': height / 2 + 11}
    y = floor - top
    if alignment == 'face':
        return {'x': face_front(image) + FACE_BACK, 'y': y}
    if alignment == 'shoes':
        low = [x for row in range(height - 3, height) for x in range(width) if opaque(image, x, row)]
        return {'x': (min(low) + max(low) + 1) / 2, 'y': y}
    if alignment == 'rev':
        return {'x': SPIN_HALF, 'y': y}
    assert alignment == 'ball', alignment
    centre = left + width / 2
    cell = round((centre - BALL_CELL) / BALL_GRID) * BALL_GRID + BALL_CELL
    assert abs(centre - cell) <= 0.5, rect
    return {'x': cell - left, 'y': y}


class Costumes:
    """The tails costumes the run emits, each image & pivot once under its first name.

    A pair is one native crop & its mirror; a later identical crop at the same
    pivot reuses the earlier pair's names, so every costume entry is unique (the build refuses a repeated name).
    """

    def __init__(self):
        self.manifest = {'costumes': []}
        self.pairs = {}

    def emit(self, name, image, pivot, **metadata):
        width, height, pixels = image
        return PLAYER.emit(self.manifest, OUT, 'costumes', name, width, height, pixels, pivot, **metadata)

    def pair(self, stem, image, pivot, native='left', **metadata):
        width, height, pixels = image
        key = (width, height, pixels, pivot['x'], pivot['y'], native)
        if key not in self.pairs:
            note = metadata.pop('transformation')
            flipped = {'x': width - pivot['x'], 'y': pivot['y']}
            other = 'right' if native == 'left' else 'left'
            self.pairs[key] = {
                native: self.emit(stem.format(native), image, pivot, transformation=note, **metadata),
                other: self.emit(stem.format(other), (width, height, mirrored(width, height, pixels)), flipped,
                                 transformation=note + '; horizontal mirror', **metadata),
            }
        return self.pairs[key]


def frame_id(rect):
    return 'tails-advance-3-x{}-y{}-w{}-h{}'.format(*rect)


def crop_box(rect):
    return [rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3]]


def timed(clip, description, ticks=TICKS, **fields):
    return {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-tails', 'curationClipId': CLIP + clip,
            'nativeFacing': 'left', **fields, 'description': description,
            'timing': 'catalog estimate of 83.3 ms per pose; the sheet has no timing table'}


# one real pose's animation: each picked rect cut, pivoted on the clip's floor & paired by facing
def body_animation(costumes, source, pose):
    clip, rects, alignment, description = POSES[pose]
    floor = max(top + height for _, top, _, height in rects)
    native = 'right' if pose == 'hang' else 'left'
    animation = timed(clip, description, nativeFacing=native)
    for index, rect in enumerate(rects):
        image = cut(source, rect)
        names = costumes.pair(f'tails-{pose.replace("_", "-")}-{{}}-{index}', image,
                              pivot_of(alignment, image, rect, floor), native=native, kind='tails_' + pose, frame=index,
                              sourceId='advance3-tails', sourceCrop=crop_box(rect), curationFrameId=frame_id(rect),
                              transformation=f'native crop; {alignment} alignment')
        animation['left'].append(names['left'])
        animation['right'].append(names['right'])
    if pose == 'hang':
        for direction in ['left', 'right']:
            animation[direction].append(animation[direction][1])
    if pose in LOOP_FROM:
        animation['loopFrom'] = LOOP_FROM[pose]
    if pose == 'roll':
        animation['tail'] = 'tails_tail_directional'
    return animation


# the fraction of image's opaque pixels the composite holds at place (a tail's rest sit under the ball)
def match(image, composite, place):
    width, height, _ = composite
    points = [(x, y) for y in range(image[1]) for x in range(image[0]) if opaque(image, x, y)]
    hits = sum(1 for x, y in points if 0 <= x + place[0] < width and 0 <= y + place[1] < height
               and pixel(composite, x + place[0], y + place[1]) == pixel(image, x, y))
    return hits / len(points)


# the directional tail: each detached phase turned to trail the ball, pivoted on the roll ball's pivot where the sheet's
# own composite (TAIL_COMPOSITE) attaches it; the ball draws over it there, as Tails draws over Obj_Tails_Tail
def tail_directional(costumes, source, roll_pivots):
    clip, rects = TAIL
    animation = timed(clip, 'the detached tail phases trailing the ball, drawn under it; the pivot is the roll '
                            'ball\'s, so a stamp at the roll\'s place & direction attaches it as the sheet does',
                      TAIL_POSES['directional'], compositeClipId=CLIP + TAIL_COMPOSITE[0])
    roll = POSES['roll'][1]
    for index, rect in enumerate(rects):
        tail = quarter_turn(cut(source, rect))
        composite = cut(source, TAIL_COMPOSITE[1][index])
        assert match(cut(source, roll[index % 4]), composite, BALL_PLACES[index]) == 1, index
        assert match(tail, composite, TAIL_PLACES[index]) >= 0.9, index
        ball = roll_pivots[index % 4]
        pivot = {'x': BALL_PLACES[index][0] + ball['x'] - TAIL_PLACES[index][0],
                 'y': BALL_PLACES[index][1] + ball['y'] - TAIL_PLACES[index][1]}
        names = costumes.pair(f'tails-tail-directional-{{}}-{index}', tail, pivot, kind='tails_tail_directional',
                              frame=index, sourceId='advance3-tails', sourceCrop=crop_box(rect),
                              curationFrameId=frame_id(rect), compositeFrameId=frame_id(TAIL_COMPOSITE[1][index]),
                              transformation='native crop; lossless quarter turn counterclockwise; pivot at the roll '
                                             'ball\'s, placed as the sheet\'s composite places it')
        animation['left'].append(names['left'])
        animation['right'].append(names['right'])
    return animation


# every pose & tail key, real, fallback or blank, in the placeholder's order
def animations(costumes, source):
    result = {'tails_' + pose: body_animation(costumes, source, pose) for pose in BODY_POSES if pose in POSES}
    for pose, (real, ticks, description) in FALLBACKS.items():
        base = result['tails_' + real]
        result['tails_' + pose] = {'left': base['left'], 'right': base['right'], 'ticksPerFrame': ticks,
                                   'source': 'advance3-tails', 'fallbackOf': 'tails_' + real, 'nativeFacing': 'left',
                                   'description': 'fallback: ' + description}
    ordered = {key: result[key] for key in ['tails_' + pose for pose in BODY_POSES]}
    pivots = {entry['name']: entry['pivot'] for entry in costumes.manifest['costumes']}
    roll_pivots = [pivots[name] for name in ordered['tails_roll']['left']]
    blank = costumes.emit('tails-tail-blank', (1, 1, b'\0\0\0\0'), {'x': 0, 'y': 0}, kind='tails_tail_blank',
                          transformation='one transparent pixel: the body pose draws its own tails')
    for pose, ticks in TAIL_POSES.items():
        if pose == 'directional':
            ordered['tails_tail_directional'] = tail_directional(costumes, source, roll_pivots)
        else:
            ordered['tails_tail_' + pose] = {'left': [blank], 'right': [blank], 'ticksPerFrame': ticks, 'blank': True,
                                             'description': 'blank: every advance 3 body that takes this '
                                                            'AniTails_Tail script draws its own tails'}
    ordered['tails_hang'] = body_animation(costumes, source, 'hang')
    return ordered


# the hud lives piece on tails' icon art, as tools/media/prepare-engine-assets.py life_icon renders sonic's
def life_icon():
    width, height, payload, piece = ENGINE.render_life_icon(ICON_ART)
    path = OUT / 'tails-life-icon.png'
    lib.write_atomic(path, payload)
    return {'name': 'tails-life-icon', 'path': lib.rel(path), 'width': width, 'height': height,
            'pivot': {'x': width // 2, 'y': height // 2}, 'sha256': lib.sha(payload), 'bytes': len(payload),
            'kind': 'life-icon', 'paletteLine': 0, 'sourceArt': ICON_ART, 'sourceMapping': ENGINE.HUD_MAP,
            'sourceMappingFrame': 0, 'sourcePiece': piece, 'sourcePalette': lib.SONIC_PALETTE,
            'sourceRoutine': 's3.asm:ArtNem_TailsLifeIcon / sonic3k.asm:PLC_07 at ArtTile_PlayerLifeIcon',
            'transformation': 'nemesis decode; the hud lives piece (2x2 tiles, column-major) on palette line 0 of '
                              'SonicAndTails.bin (Pal_SonicTails); index 0 transparent; native 16x16'}


def sounds():
    records = []
    for sound_id, (name, cue, rom) in SOUNDS.items():
        original = lib.SFX / f'S3K_{sound_id}.wav'
        records.append(lib.sound_record(name, original, original, {
            'soundTestId': sound_id, 'romSound': rom, 'cue': cue, 'transformation': 'original rip referenced in place'}))
    return records


def sources(effects):
    clips = [CLIP + clip for clip, *_ in [*POSES.values(), TAIL, TAIL_COMPOSITE]]
    return [
        {'id': 'advance3-tails', 'path': lib.rel(SHEET), 'sha256': sha(SHEET.read_bytes()),
         'url': 'https://www.sonicgalaxy.net/sprites-gba-sa-3/',
         'mediaUrl': 'https://www.sonicgalaxy.net/wp-content/img/sprites/gba/sa3/tails.png',
         'credit': 'SEGA / Sonic Team / Dimps; Ren "Foxx" Ramos: ripper; Sonic Galaxy mirror',
         'relationship': 'byte-identical copy of the curation catalog\'s prepared (transparent-keyed) sheet'},
        {'id': 'tails-curation-reference', 'catalogPath': CURATION, 'catalogSha256': CURATION_SHA256, 'partsPath': PARTS,
         'partsSha256': PARTS_SHA256, 'sourceId': 'tails-advance-3', 'sourceSha256': SHEET_SHA256, 'clips': clips,
         'relationship': 'read-only crop-rect reference (rects from the parts file\'s frame ids); final pixels '
                         'extracted from our pinned copy'},
        {'id': 'skdisasm', 'repository': 'https://github.com/sonicretro/skdisasm', 'commit': lib.COMMIT,
         'credit': 'SEGA / Sonic Team; preserved by the Sonic Retro disassembly contributors'},
        {'id': 'sonic3-sfx', **lib.sfx_provenance(effects), 'credit': 'SEGA / Sonic Team; ripped by Mr Lange'},
    ]


# the curation's clips must list each rect's frame id
def curation_verified():
    path = lib.PROJECT / CURATION
    matches = [lib.curation_matches(path, CURATION_SHA256), lib.curation_matches(lib.PROJECT / PARTS, PARTS_SHA256)]
    if not all(matches):
        return False if False in matches else None
    clips = {clip['id']: [frame['frameId'] for frame in clip['frames']] for clip in json.loads(path.read_text())['clips']}
    return all(frame_id(rect) in clips[CLIP + clip] for clip, rects, *_ in [*POSES.values(), TAIL, TAIL_COMPOSITE]
               for rect in rects)


def validation(section, curation):
    records = [*section['costumes'], section['lifeIcon']]
    names = {record['name'] for record in section['costumes']}
    return {
        'assetCount': len(records), 'assetBytes': sum(record['bytes'] for record in records),
        'allNamesUnique': len(names) == len(section['costumes']),
        'allHashesVerified': all(sha((lib.PROJECT / record['path']).read_bytes()) == record['sha256']
                                 for record in [*records, *section['sounds']]),
        'curationVerified': curation,
        'animationsResolved': all(name in names for group in section['animations'].values()
                                  for field in ['left', 'right'] for name in group[field]),
    }


def main():
    assert sha(SHEET.read_bytes()) == SHEET_SHA256
    curation = curation_verified()
    OUT.mkdir(parents=True, exist_ok=True)
    costumes, effects = Costumes(), sounds()
    section = {'costumes': costumes.manifest['costumes'], 'animations': animations(costumes, read_png(SHEET)),
               'lifeIcon': life_icon(), 'sounds': effects, 'sources': sources(effects)}
    section['validation'] = validation(section, curation)
    assert all(value is not False for value in section['validation'].values()), section['validation']
    # the run owns assets/player/tails, so a png it no longer writes is stale
    written = {lib.PROJECT / record['path'] for record in [*section['costumes'], section['lifeIcon']]}
    for stale in sorted(set(OUT.glob('*.png')) - written):
        stale.unlink()
    # * only the tails key changes, so the other characters' sections keep their bytes
    lib.update_character_section(CATALOG, 'tails', section)
    print(json.dumps(section['validation']))


if __name__ == '__main__':
    main()
