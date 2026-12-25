# tools/media/prepare-player-assets.py
# extract the zone-independent sonic poses, player effects and unleashed sounds into assets/player/ & assets/player-catalog.json
from pathlib import Path
import json
import struct
import subprocess
import zlib

import s3k_assets as lib

POLISH = lib.PLAYER_REF / 'polish'
PLAYER = lib.PROJECT / 'assets/player'
SONIC, EFFECTS, SOUNDS = PLAYER / 'sonic', PLAYER / 'effects', PLAYER / 'sounds'
CATALOG = lib.PROJECT / 'assets/player-catalog.json'


def read_png(path):
    data = path.read_bytes()
    width, height = struct.unpack('>II', data[16:24])
    pixels = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'rgba', '-'])
    assert len(pixels) == width * height * 4
    return width, height, pixels


def png(width, height, pixels):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    raw = b''.join(b'\0' + pixels[y * width * 4:(y + 1) * width * 4] for y in range(height))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>2I5B', width, height, 8, 6, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b'')


def crop(source, rectangle, black_key=False):
    width, height, pixels = source
    x0, y0, x1, y1 = rectangle
    points = [(x, y) for y in range(y0, y1) for x in range(x0, x1) if pixels[(y * width + x) * 4 + 3] and (not black_key or pixels[(y * width + x) * 4:(y * width + x) * 4 + 3] != b'\0\0\0')]
    assert points
    left, top, right, bottom = min(x for x, y in points), min(y for x, y in points), max(x for x, y in points) + 1, max(y for x, y in points) + 1
    result = bytearray()
    for y in range(top, bottom):
        for x in range(left, right):
            pixel = pixels[(y * width + x) * 4:(y * width + x) * 4 + 4]
            result.extend(b'\0\0\0\0' if black_key and pixel[:3] == b'\0\0\0' else pixel)
    return right - left, bottom - top, bytes(result), [left, top, right, bottom]


# the two-hand overhead hold under tails, with the hand-to-pivot drop and pose duration
CARRIED = lib.read_original('tools/media/prepare-player-assets.py', 'CARRIED', tuple)


def hand_anchor(width, height, pixels):
    # centre the grip on the visible glove pixels in the top nine rows
    columns = []
    for offset in range(0, width * min(height, 9) * 4, 4):
        if pixels[offset + 3] and min(pixels[offset:offset + 3]) >= 140:
            columns.append(offset // 4 % width)
    return {'x': round((min(columns) + max(columns)) / 2), 'y': 3}


def column_twirl_frames(source):
    assert source[:2] == (400, 40)
    for index in range(10):
        left = index * 40
        width, height, pixels, actual = crop(source, (left, 0, left + 40, 40))
        pivot = {'x': left + 20 - actual[0], 'y': 37 - actual[1]}
        yield index, width, height, pixels, actual, pivot


def mirrored(width, height, pixels):
    return b''.join(pixels[(y * width + x) * 4:(y * width + x) * 4 + 4] for y in range(height) for x in range(width - 1, -1, -1))


# an rgba costume written under out and recorded in manifest[section]; returns its name
# all four zones' prepare-polish-assets.py call it w/ these params, so the signature stays flat (noqa PLR0913)
def emit(manifest, out, section, name, width, height, pixels, pivot, **metadata):  # noqa: PLR0913
    path = out / (name + '.png')
    data = png(width, height, pixels)
    lib.write_atomic(path, data)
    record = {'name': name, 'path': lib.rel(path), 'sha256': lib.sha(data), 'bytes': len(data), 'width': width, 'height': height, 'pivot': pivot, 'bitmapResolution': 1, **metadata}
    manifest[section].append(record)
    return name


# native cells share one registration point; subtract the transparent margins before mirroring each costume
# the tight overhead crops start at the glove, with its outline centered on the top row
def top_grip_pivot(image):
    width, _, pixels = image
    edge = [x for x in range(width) if pixels[4 * x + 3]]
    return {'x': (min(edge) + max(edge) + 1) / 2, 'y': 2.5}


def pose_sheet(manifest, out, section, key, sheet, origin, count, ticks=6):  # noqa: PLR0913
    path = PLAYER / 'pose-sheets' / (sheet + '.png')
    source = read_png(path)
    width, height = source[:2]
    assert width % count == 0
    cell = width // count
    source_id = 'pose-sheet-' + sheet
    manifest['sources'].append({'id': source_id, 'path': lib.rel(path), 'sha256': lib.sha(path.read_bytes()),
                                'credit': 'MSIS3 redraw using Sonic Advance 3 art and Sonic 3 & Knuckles pose references'})
    animation = {'right': [], 'left': [], 'ticksPerFrame': ticks, 'nativeFacing': 'right', 'source': source_id}
    for index in range(count):
        start = index * cell
        w, h, rgba, rect = crop(source, (start, 0, start + cell, height))
        px, py = origin[0] + start - rect[0], origin[1] - rect[1]
        for direction in ['right', 'left']:
            flip = direction == 'left'
            pivot = {'x': w - px if flip else px, 'y': py}
            pixels = mirrored(w, h, rgba) if flip else rgba
            name = emit(manifest, out, section, f'{sheet}-{direction}-{index}', w, h, pixels, pivot,
                        kind=key, frame=index, sourceId=source_id, sourceCrop=rect)
            animation[direction].append(name)
    manifest['animations'][key] = animation


SHEETS = lib.read_original('tools/media/prepare-player-assets.py', 'SHEETS', list)


def sheet_sources(manifest):
    for source_id, filename, page, url, media_url, credit in SHEETS:
        path = POLISH / filename
        manifest['sources'].append({'id': source_id, 'path': lib.rel(path), 'sha256': lib.sha(path.read_bytes()), 'url': url, 'mediaUrl': media_url, 'pagePath': lib.rel(POLISH / page), 'pageSha256': lib.sha((POLISH / page).read_bytes()), 'credit': credit})


def idle_wait(manifest, source):
    reference_path = POLISH / 'idle-curation-reference.json'
    reference = json.loads(reference_path.read_text())
    assert lib.sha((POLISH / 'advance3.png').read_bytes()) == reference['sourceSha256']
    frames = {frame['id']: frame for frame in reference['frames']}
    animation = {'left': [], 'right': [], 'ticksPerFrame': 8, 'loopStartTick': 112, 'source': 'advance3-sonic', 'timing': 'adapted eight-tick sit/recline poses, then twenty-four-tick thought-bubble poses; original game timing is not provided by the sheet', 'description': 'stand to seated, recline once, then repeat the five thought-bubble poses'}
    for index, pose in enumerate(pose for clip in reference['clips'] for pose in clip['frames']):
        rectangle = frames[pose['frameId']]['sourceRect']
        left, top = rectangle['x'], rectangle['y']
        width, height, pixels, actual = crop(source, (left, top, left + rectangle['w'], top + rectangle['h']))
        pivot = {'x': width / 2, 'y': height}
        duration = 8 if index < 14 else 24
        for direction in ['left', 'right']:
            name = f'hydro-polish-idle-wait-{direction}-{index}'
            emit(manifest, SONIC, 'sonic', name, width, height, mirrored(width, height, pixels) if direction == 'right' else pixels, pivot, kind='idleWait', frame=index, sourceId='advance3-sonic', sourceCrop=actual, curationFrameId=pose['frameId'], transformation='native crop; floor alignment' + ('; horizontal mirror' if direction == 'right' else ''))
            animation[direction].extend([name] * (duration // 8))
    manifest['animations']['idleWait'] = animation
    manifest['sources'].append({'id': 'idle-curation-reference', 'path': lib.rel(reference_path), 'sha256': lib.sha(reference_path.read_bytes()), 'catalogSha256': reference['catalogSha256'], 'relationship': 'read-only classification and source-coordinate reference; identical official Advance3 source bytes'})


# crop rects come from a private sprite curation catalog, whose advance3 source hash matches our preserved sheet;
# it sits beside this repository, and catalogs record its path from the repo root
REACTION_CATALOG_PATH = lib.read_original('tools/media/prepare-player-assets.py', 'REACTION_CATALOG_PATH', str)
REACTION_CATALOG = lib.PROJECT / REACTION_CATALOG_PATH
REACTION_CATALOG_SHA256 = lib.read_original('tools/media/prepare-player-assets.py', 'REACTION_CATALOG_SHA256', str)
REACTION_SOURCE_SHA256 = lib.read_original('tools/media/prepare-player-assets.py', 'REACTION_SOURCE_SHA256', str)
# kind: (clip, native facing, ticks per pose, 'foot' or 'body' alignment, crop rects, timing note)
REACTIONS = lib.read_original('tools/media/prepare-player-assets.py', 'REACTIONS', dict)
# reactions added after the first release, cut after every other sonic pose so earlier costume numbers hold
APPENDED_REACTIONS = lib.read_original('tools/media/prepare-player-assets.py', 'APPENDED_REACTIONS', list)


def curation_source(source_id, clips):
    return {'id': source_id, 'catalogPath': REACTION_CATALOG_PATH, 'catalogSha256': REACTION_CATALOG_SHA256, 'sourceId': 'sonic-sa3', 'sourceSha256': REACTION_SOURCE_SHA256, 'clips': clips, 'relationship': 'read-only crop-coordinate reference; final pixels extracted from our identical preserved Advance3 source'}


# reaction tables share one cut: foot-aligned poses pivot under the feet, body-aligned ones at the eleven-pixel player anchor;
# appended picks the APPENDED_REACTIONS pass, which runs after every other sonic pose
def reaction_poses(manifest, source, reactions, out, appended=False):
    assert lib.sha((POLISH / 'advance3.png').read_bytes()) == REACTION_SOURCE_SHA256
    for kind, (clip, native, ticks, alignment, rectangles, timing) in reactions.items():
        if (kind in APPENDED_REACTIONS) != appended:
            continue
        animation = {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-sonic', 'curationClipId': clip, 'nativeFacing': native, 'timing': 'adapted; ' + timing + '; source sheet has no timing table'}
        for index, (left, top, width, height, *clip_frame) in enumerate(rectangles):
            width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
            pivot = {'x': width / 2, 'y': height}
            if alignment == 'body':
                pivot['y'] = height / 2 + 11
            note = 'body-centre alignment at the existing eleven-pixel player anchor offset' if alignment == 'body' else 'foot alignment'
            for direction in ['left', 'right']:
                flip = direction != native
                name = f'hydro-polish-{kind}-{direction}-{index}'
                animation[direction].append(emit(manifest, out, 'sonic', name, width, height, mirrored(width, height, pixels) if flip else pixels, pivot, kind=kind, frame=index, sourceId='advance3-sonic', sourceCrop=actual, curationFrameId=f'{clip}-f{(clip_frame or [index + 1])[0]:02d}', transformation='native crop; ' + note + ('; horizontal mirror' if flip else '')))
        manifest['animations'][kind] = animation


# native-left poses keep the sheet's own alignment instead of per-frame centring
# standing frames in a clip share one baseline w/ the toe on the sheet's 36 px grid; the campaign idle pivot sits 11 px behind that toe
# rev balls share one floor w/ centres on the same grid, so frames never jitter against each other
POSES = lib.read_original('tools/media/prepare-player-assets.py', 'POSES', dict)


def standing_poses(manifest, source):
    assert lib.sha((POLISH / 'advance3.png').read_bytes()) == REACTION_SOURCE_SHA256
    for kind, (clip, alignment, ticks, rectangles, timing, native) in POSES.items():
        crops = [crop(source, (left, top, left + width, top + height)) for left, top, width, height in rectangles]
        floors = {actual[3] for _, _, _, actual in crops}
        assert len(floors) == 1
        floor = floors.pop()
        tallest = max(height for _, height, _, _ in crops)
        animation = {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-sonic', 'curationClipId': clip, 'nativeFacing': native, 'timing': 'adapted; ' + timing + '; source sheet has no timing table'}
        toes = set()
        for index, (width, height, pixels, actual) in enumerate(crops):
            left, top = actual[0], actual[1]
            if alignment == 'ball':
                # * the tallest ball's centre sits 10.5 px above the pivot, so the 1.0625 player scale lands it within 0.2 px of the player centre
                centre = (actual[0] + actual[2]) / 2
                assert centre % 36 == 0
                pivot = {'x': centre - left, 'y': floor - tallest / 2 + 10.5 - top}
                note = 'shared sheet floor; ball centre at the player centre'
            else:
                feet = [x for y in (height - 2, height - 1) for x in range(width) if pixels[(y * width + x) * 4 + 3]]
                if native == 'left':
                    toe = min(feet)
                    assert (left + toe - 11) % 36 == 0
                    pivot = {'x': toe + 11, 'y': height}
                else:
                    # a right-facing front-oblique stance centres the body over its nearer shoe, which alone reaches the bottom
                    # row; the pivot sits at that shoe's right edge, under the body like the idle pivot
                    toe = max(x for x in range(width) if pixels[((height - 1) * width + x) * 4 + 3]) + 1
                    toes.add((left + toe) % 36)
                    pivot = {'x': toe, 'y': height}
                note = 'shared sheet baseline; toe-anchored campaign idle pivot'
            for direction in ['left', 'right']:
                flip = direction != native
                name = f'hydro-polish-{kind}-{direction}-{index}'
                point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
                animation[direction].append(emit(manifest, SONIC, 'sonic', name, width, height, mirrored(width, height, pixels) if flip else pixels, point, kind=kind, frame=index, sourceId='advance3-sonic', sourceCrop=actual, curationFrameId=f'{clip}-f{index + 1:02d}', transformation='native crop; ' + note + ('; horizontal mirror' if flip else '')))
        # a right-facing clip's toes share one place on the sheet's 36 px grid
        assert len(toes) <= 1
        manifest['animations'][kind] = animation
    manifest['sources'].append(curation_source('hydro-pose-curation-reference', [clip for clip, *_ in POSES.values()]))


# the push (AniSonic04's $B6-$B9 under Status_Push): advance 3's both-palms-forward step in place, native left. one pivot
# keeps the 36 px cell (palms at +5) & floor (y 412): PUSH_REACH px behind the palms, 11 px (collision radius) over the
# 1.0625 scale. frame time: S3K's (0x800 - |gsp|) >> 6 plus 1 is 33 ticks at zero speed, a 132-tick cycle of 4 poses of 7
PUSH_CLIP = lib.read_original('tools/media/prepare-player-assets.py', 'PUSH_CLIP', str)
PUSH_RECTS = lib.read_original('tools/media/prepare-player-assets.py', 'PUSH_RECTS', list)
PUSH_FLOOR, PUSH_REACH = 412, 10
PUSH_TICKS = round(4 * ((0x800 >> 6) + 1) / len(PUSH_RECTS))


def push_poses(manifest, source):
    assert lib.sha((POLISH / 'advance3.png').read_bytes()) == REACTION_SOURCE_SHA256
    animation = {'left': [], 'right': [], 'ticksPerFrame': PUSH_TICKS, 'source': 'advance3-sonic', 'curationClipId': PUSH_CLIP, 'nativeFacing': 'left', 'timing': f'adapted; AniSonic04 shows 4 poses at 33 ticks each while the push holds ground speed 0, so the 7 poses run {PUSH_TICKS} ticks each; source sheet has no timing table'}
    for index, (left, top, width, height) in enumerate(PUSH_RECTS):
        width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
        assert actual[0] % 36 == 5 and actual[3] <= PUSH_FLOOR
        pivot = {'x': PUSH_REACH, 'y': PUSH_FLOOR - actual[1]}
        for direction in ['left', 'right']:
            flip = direction != 'left'
            name = f'hydro-polish-push-{direction}-{index}'
            point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
            animation[direction].append(emit(manifest, SONIC, 'sonic', name, width, height, mirrored(width, height, pixels) if flip else pixels, point, kind='push', frame=index, sourceId='advance3-sonic', sourceCrop=actual, curationFrameId=f'{PUSH_CLIP}-f{index + 1:02d}', transformation='native crop; shared sheet cell & floor; palms ' + str(PUSH_REACH) + ' px ahead of the pivot' + ('; horizontal mirror' if flip else '')))
    manifest['animations']['push'] = animation
    manifest['sources'].append(curation_source('push-curation-reference', [PUSH_CLIP]))


# the bubble shield's downward bounce, as frames of its mapping
BUBBLE_BOUNCE = lib.read_original('tools/media/prepare-player-assets.py', 'BUBBLE_BOUNCE', list)


# every shield, dust & star pose draws only from palette line 0, sonic's own, so no zone palette is read
def original_player_effects(manifest):
    dry = lib.genesis_rgb(lib.source(lib.SONIC_PALETTE)[:32])
    specs = [
        ('spinDust', 'Dash Dust', 'Dash Dust', range(10, 17)),
        ('fireShield', 'Shields', 'Fire Shield', range(24)),
        ('lightningShield', 'Shields', 'Lightning Shield', [*range(12), *range(14, 23)]),
        ('bubbleShield', 'Shields', 'Bubble Shield', range(13)),
    ]
    for kind, directory, stem, poses in specs:
        prefix = f'General/Sprites/{directory}/'
        art_path, mapping_path, dplc_path = prefix + stem + '.unc', prefix + 'Map - ' + stem + '.asm', prefix + 'DPLC - ' + stem + '.asm'
        art = lib.source(art_path)
        mappings, _ = lib.mapping_frames(mapping_path)
        loads = lib.dplc_frames(dplc_path)
        names = {}
        for frame in poses:
            width, height, indices, pivot = lib.render_mapping(lib.dplc_art(art, loads[frame]), mappings[frame])
            pixels = b''.join(dry[color * 3:color * 3 + 3] + bytes([255 if color % 16 else 0]) for color in indices)
            name = f'hydro-polish-{kind}-{frame}'
            names[frame] = emit(manifest, EFFECTS, 'boost', name, width, height, pixels, pivot, kind=kind, frame=frame, sourceId='sonic3-player-effects', sourceArt=art_path, sourceMapping=mapping_path, sourceDplc=dplc_path, transformation='original 4bpp tiles loaded by DPLC; native mappings and dry palette')
        if kind == 'spinDust':
            order, duration = list(range(10, 17)), 2
        else:
            animation_path = prefix + 'Anim - ' + stem + '.asm'
            text = lib.source(animation_path).decode()
            body = text.split('\nbyte_', 1)[1].split('\nbyte_', 1)[0]
            values = []
            for line in body.splitlines():
                if 'dc.b' in line:
                    values.extend(int(token.strip().replace('$', '0x'), 0) for token in line.split('dc.b', 1)[1].split(';', 1)[0].split(',') if token.strip())
            duration, order = values[0] + 1, values[1:values.index(255)]
        manifest['animations'][kind] = {'frames': [names[frame] for frame in order], 'ticksPerFrame': duration, 'source': 'sonic3-player-effects', 'sourceFrames': order, 'timing': 'original Sonic 3 animation duration + 1 at 60 Hz'}
        if kind == 'spinDust':
            animation = manifest['animations'][kind]
            animation['right'] = animation.pop('frames')
            animation['left'] = []
            for frame in order:
                record = next(item for item in manifest['boost'] if item['name'] == names[frame])
                width, height, pixels = read_png(lib.PROJECT / record['path'])
                animation['left'].append(emit(manifest, EFFECTS, 'boost', f'hydro-polish-spinDust-left-{frame}', width, height, mirrored(width, height, pixels), {'x': width - record['pivot']['x'], 'y': record['pivot']['y']}, kind=kind, frame=frame, sourceId='sonic3-player-effects', sourceArt=art_path, sourceMapping=mapping_path, sourceDplc=dplc_path, transformation='native mapped dust; horizontal mirror'))
        if kind == 'fireShield':
            manifest['animations']['fireDash'] = {'frames': [names[frame] for frame in range(9, 15)], 'ticksPerFrame': 2, 'source': 'sonic3-player-effects', 'timing': 'original fire-shield dash phase order; once through during ability'}
        if kind == 'bubbleShield':
            manifest['animations']['bubbleBounce'] = {'frames': [names[frame] for frame in BUBBLE_BOUNCE], 'ticksPerFrame': 6, 'source': 'sonic3-player-effects', 'timing': 'original bubble-shield downward-bounce frames'}
    prefix = 'General/Sprites/Shields/'
    spark_mappings, _ = lib.mapping_frames(prefix + 'Map - Lightning Shield.asm')
    spark_art = bytes(31 * 32) + lib.source(prefix + 'Sparks.unc')
    spark_names = []
    for frame in [12, 13]:
        width, height, indices, pivot = lib.render_mapping(spark_art, spark_mappings[frame])
        pixels = b''.join(dry[color * 3:color * 3 + 3] + bytes([255 if color % 16 else 0]) for color in indices)
        spark_names.append(emit(manifest, EFFECTS, 'boost', f'hydro-polish-lightningSpark-{frame}', width, height, pixels, pivot, kind='lightningSpark', frame=frame, sourceId='sonic3-player-effects', sourceArt=prefix + 'Sparks.unc', sourceMapping=prefix + 'Map - Lightning Shield.asm', transformation='original fixed spark tiles at shield VRAM offset 31'))
    manifest['animations']['lightningSpark'] = {'frames': spark_names, 'ticksPerFrame': 1, 'source': 'sonic3-player-effects', 'timing': 'source poses 12/13; renderer inserts blank source frame 23 in a 20-tick independent particle lifetime, with source +/-2 px initial component velocities'}
    mappings, _ = lib.mapping_frames(prefix + 'Map - Invincibility.asm')
    art = lib.source(prefix + 'Invincibility.unc')
    names = []
    for frame in range(1, 9):
        width, height, indices, pivot = lib.render_mapping(art, mappings[frame])
        pixels = b''.join(dry[color * 3:color * 3 + 3] + bytes([255 if color % 16 else 0]) for color in indices)
        names.append(emit(manifest, EFFECTS, 'boost', f'hydro-polish-invincibility-{frame}', width, height, pixels, pivot, kind='invincibility', frame=frame, sourceId='sonic3-player-effects', sourceArt=prefix + 'Invincibility.unc', sourceMapping=prefix + 'Map - Invincibility.asm', transformation='original mapped star; native scale and palette'))
    manifest['animations']['invincibility'] = {'frames': names, 'ticksPerFrame': 2, 'source': 'sonic3-player-effects', 'timing': 'adapted two-tick star cycle with four orbiting particles; S3 position-history trails not reproduced'}
    # records every disassembly file read so far in this run, as the zone's polish catalog always has
    manifest['sources'].append({'id': 'sonic3-player-effects', 'commit': lib.COMMIT, 'credit': 'SEGA / Sonic Team; preserved by Sonic Retro disassembly contributors', 'records': list(lib.SOURCES.values()), 'routines': 'Ani_DashSplashDrown / Obj_FireShield / Obj_LightningShield / Obj_BubbleShield / Obj_Invincibility'})


# the boost's & its sparks' boxes on the rush sheet, as left, top, right, bottom
RUSH_BOOST_RECTS = lib.read_original('tools/media/prepare-player-assets.py', 'RUSH_BOOST_RECTS', list)
RUSH_SPARK_RECTS = lib.read_original('tools/media/prepare-player-assets.py', 'RUSH_SPARK_RECTS', list)


def rush_effects(manifest, source):
    groups = {'rushBoost': RUSH_BOOST_RECTS, 'rushSpark': RUSH_SPARK_RECTS}
    for kind, rectangles in groups.items():
        animation = {'left': [], 'right': [], 'ticksPerFrame': 3, 'source': 'rush-boost', 'timing': 'adapted three-tick cycle; ripped sheet does not provide game timing'}
        for index, rectangle in enumerate(rectangles):
            width, height, pixels, actual = crop(source, rectangle, black_key=True)
            pivot = {'x': width / 2, 'y': height / 2 if kind == 'rushBoost' else height - 1}
            for direction in ['left', 'right']:
                name = f'hydro-polish-{kind}-{direction}-{index}'
                animation[direction].append(emit(manifest, EFFECTS, 'boost', name, width, height, mirrored(width, height, pixels) if direction == 'right' else pixels, pivot, kind=kind, frame=index, sourceId='rush-boost', sourceCrop=actual, transformation='native crop; black sheet background to transparent' + ('; horizontal mirror' if direction == 'right' else '')))
        manifest['animations'][kind] = animation


# the hollow tree's turn (AIZTree_PlayerFrames $6C-$77, which carnival night's wire cage sub_338C4 draws too): advance 3's
# twelve body poses (clip, alignment, ticks per pose, crop rects), cell k standing for source frame CARRIED_TURN_FIRST + k;
# each zone that carries sonic through it emits them into its own polish catalog (angel island's hollowTree)
# ! they stay out of assets/player-catalog.json, whose every sonic pose joins every zone's sonic sprite
CARRIED_TURN = lib.read_original('tools/media/prepare-player-assets.py', 'CARRIED_TURN', tuple)
CARRIED_TURN_FIRST = lib.read_original('tools/media/prepare-player-assets.py', 'CARRIED_TURN_FIRST', int)


# day sonic's unleashed move sounds, trimmed to their attack & 4 db quieter so they sit w/ the sonic 3 rips, except the
# boost roar & jet, which stay at full level; the jet keeps only its looped region (the rip's .txt loop points) for a
# renderer that repeats it while the boost holds
UNLEASHED = lib.PLAYER_REF / 'sonic-unleashed-sfx/Sonic Unleashed/Player Sounds/Sonic the Hedgehog'
UNLEASHED_SOUNDS = {
    'unleashed-jump': ('28_sn_jump.wav', 'atrim=end=0.75,afade=t=out:st=0.6:d=0.15'),
    'unleashed-homing': ('30_sn_homing_44100hz.wav', 'atrim=end=1.3,afade=t=out:st=1.05:d=0.25'),
    'unleashed-boost': ('35_sn_boost_00.wav', 'atrim=end=3.0,afade=t=out:st=2.2:d=0.8'),
    'unleashed-boost-loop': ('35_sn_boost_03_lp_48000hz.wav', 'atrim=start_sample=54:end_sample=102888,asetpts=PTS-STARTPTS'),
    'unleashed-stomp': ('54_sn_stomping.wav', 'atrim=end=0.7,afade=t=out:st=0.5:d=0.2'),
    'unleashed-stomp-land': ('55_sn_stomping_land.wav', 'atrim=end=1.1,afade=t=out:st=0.9:d=0.2'),
    # five takes each of the concrete, metal-plate & water walk steps; the water takes peak ~11 db under the others, so they
    # gain 4 db back and lose their long splash tail
    **{f'unleashed-step-{surface}-{take}': (f'footsteps/{folder}/00_sn_walk_{surface}_{take}.wav', trim)
       for surface, folder, trim in [('conc', '001_conc', 'anull'), ('mtlp', '002_metalpl', 'anull'), ('watr', '007_water', 'atrim=end=0.45,afade=t=out:st=0.3:d=0.15,volume=4dB')]
       for take in range(1, 6)},
}


# jason griffith's english gameplay lines, named by what each says (transcribed locally by whisper base.en & recorded
# beside the extracted pack); the pack's own names are only numbers
VOICES = lib.PLAYER_REF / 'sonic-unleashed-voices/Sonic Unleashed/Voices (ENG)/Sonic the Hedgehog'
VOICE_TRANSCRIPTS = lib.PLAYER_REF / 'sonic-unleashed-voices/transcripts-whisper-base-en.json'
UNLEASHED_VOICES = lib.read_original('tools/media/prepare-player-assets.py', 'UNLEASHED_VOICES', dict)


def unleashed_sounds(manifest):
    SOUNDS.mkdir(parents=True, exist_ok=True)
    manifest['sounds'] = []
    for name, (filename, trim) in UNLEASHED_SOUNDS.items():
        original, out = UNLEASHED / filename, SOUNDS / (name + '.wav')
        gain = '' if name.startswith('unleashed-boost') else ',volume=-4dB'
        lib.ffmpeg_wav(original, out, trim + gain)
        manifest['sounds'].append(lib.sound_record(name, out, original, {'loop': name.endswith('-loop'), 'transformation': f'ffmpeg {trim}{gain}; stereo 44100 Hz PCM'}))
    transcripts = json.loads(VOICE_TRANSCRIPTS.read_text())
    for name, relative in UNLEASHED_VOICES.items():
        original, out = VOICES / relative, SOUNDS / ('unleashed-voice-' + name + '.wav')
        # 5 db up, w/ a limiter so the loudest takes never clip
        lib.ffmpeg_wav(original, out, 'volume=5dB,alimiter=limit=0.89:level=disabled')
        manifest['sounds'].append(lib.sound_record('unleashed-voice-' + name, out, original, {'line': transcripts[relative.replace('.wav', '') + '.wav'], 'transformation': 'ffmpeg volume=5dB, alimiter limit 0.89; stereo 44100 Hz'}))
    voices = lib.PLAYER_REF / 'sonic-unleashed-voices-395240.zip'
    manifest['sources'].append({'id': 'unleashed-sonic-voices', 'path': lib.rel(voices), 'sha256': lib.sha(voices.read_bytes()), 'extractedPath': lib.rel(VOICES), 'transcriptsPath': lib.rel(VOICE_TRANSCRIPTS), 'transcriptsSha256': lib.sha(VOICE_TRANSCRIPTS.read_bytes()), 'transcriber': 'mlx-whisper, mlx-community/whisper-base.en-mlx', 'url': 'https://sounds.spriters-resource.com/xbox_360/sonicunleashed/asset/395240/', 'credit': 'SEGA / Sonic Team; voice of Sonic: Jason Griffith; ripped by Random Talking Bush with Chaofanatic (The Sounds Resource)'})
    archive = lib.PLAYER_REF / 'sonic-unleashed-player-sounds-427199.zip'
    manifest['sources'].append({'id': 'unleashed-player-sounds', 'path': lib.rel(archive), 'sha256': lib.sha(archive.read_bytes()), 'extractedPath': lib.rel(UNLEASHED), 'url': 'https://sounds.spriters-resource.com/xbox_360/sonicunleashed/asset/427199/', 'credit': 'SEGA / Sonic Team; ripped by Random Talking Bush (The Sounds Resource)'})


# the shared catalog, assets/player/'s one writer; a zone's polish catalog merges these records by name. art_only keeps
# the sound records & sources and writes no wav: the unleashed wavs only reproduce where first cut (ffmpeg's float filters),
# so an art change regenerated elsewhere passes --art-only
def main(art_only=False):
    previous = json.loads(CATALOG.read_text()) if art_only else None
    for record in previous['sounds'] if art_only else []:
        if lib.sha((lib.PROJECT / record['path']).read_bytes()) != record['sha256']:
            raise ValueError(f"{record['path']} differs from its catalog record, so --art-only can't keep it")
    manifest = {'schemaVersion': 1, 'sonic': [], 'boost': [], 'sounds': [], 'animations': {}, 'sources': []}
    sheet_sources(manifest)
    sheet = read_png(POLISH / 'advance3.png')
    idle_wait(manifest, sheet)
    rush_effects(manifest, read_png(POLISH / 'rush-boost.png'))
    reaction_poses(manifest, sheet, REACTIONS, SONIC)
    manifest['sources'].append(curation_source('reaction-curation-reference', [clip for clip, *_ in REACTIONS.values()]))
    original_player_effects(manifest)
    standing_poses(manifest, sheet)
    reaction_poses(manifest, sheet, REACTIONS, SONIC, appended=True)
    push_poses(manifest, sheet)
    if art_only:
        manifest['sounds'] = previous['sounds']
        manifest['sources'].extend(entry for entry in previous['sources'] if entry['id'].startswith('unleashed-'))
    else:
        unleashed_sounds(manifest)
    owner, helper = Path(__file__).resolve(), Path(lib.__file__).resolve()
    manifest['transformations'] = {'nativeScale': True, 'dependencies': 'existing ffmpeg for PNG decode and audio; Python standard library; tools/media/s3k_assets.py', 'sourceOwnerPath': lib.rel(owner), 'sourceOwnerSha256': lib.sha(owner.read_bytes()), 'baseHelperPath': lib.rel(helper), 'baseHelperSha256': lib.sha(helper.read_bytes())}
    records = manifest['sonic'] + manifest['boost']
    names = {record['name'] for record in records}
    assert len(names) == len(records)
    assert all(name in names for group in manifest['animations'].values() for field in ['right', 'left', 'frames'] for name in group.get(field, []))
    lib.write_atomic(CATALOG, (json.dumps(manifest, indent=2) + '\n').encode())
    print({section: len(manifest[section]) for section in ['sonic', 'boost', 'sounds']})


if __name__ == '__main__':
    import sys
    main(art_only='--art-only' in sys.argv[1:])
