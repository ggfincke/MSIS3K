# zones/marble-garden/intake/prepare-polish-assets.py
# cut marble garden's sonic hang, carry & twirl poses and the advance 3 tails flight clips into its polish catalog
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent.parent / 'tools/media'))
import s3k_assets as lib

# read-only png, crop & emit helpers; the zone's loadCatalog merges this catalog over assets/player-catalog.json
PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
SONIC_SHEET = lib.PLAYER_REF / 'polish/advance3.png'
TWIRL_SHEET, TWIRL_PROJECT = lib.PLAYER_REF / 'polish/column-twirl-v16.png', lib.PLAYER_REF / 'polish/column-twirl-v16.piskel'
TAILS_SHEET = lib.PROJECT / 'reference/marble-garden/polish/tails-advance-3.png'
OUT = ROOT / 'assets/polish'
MANIFEST = {'schemaVersion': 1, 'sonic': [], 'tails': [], 'animations': {}, 'sources': []}
sha, read_png, crop, mirrored = lib.sha, PLAYER.read_png, PLAYER.crop, PLAYER.mirrored

# the separate sprite curation the crop rects were copied from; the pixels come from our pinned sheets, and catalogs
# record its paths from the repo root (tools/media/prepare-player-assets.py REACTION_CATALOG_PATH)
CURATION_ROOT = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'CURATION_ROOT', str)
SONIC_CATALOG = CURATION_ROOT + '/data/curation/sonic.json'
SONIC_CATALOG_SHA256 = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'SONIC_CATALOG_SHA256', str)
TAILS_CATALOG = CURATION_ROOT + '/data/curation/tails.json'
TAILS_CATALOG_SHA256 = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'TAILS_CATALOG_SHA256', str)
TAILS_PARTS = CURATION_ROOT + '/data/parts/tails-amy-rouge.json'
TAILS_PARTS_SHA256 = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'TAILS_PARTS_SHA256', str)
SONIC_SOURCE_SHA256 = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'SONIC_SOURCE_SHA256', str)
TAILS_SOURCE_SHA256 = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'TAILS_SOURCE_SHA256', str)
TAILS_ORIGINAL_SHA256 = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'TAILS_ORIGINAL_SHA256', str)
TWIRL_SOURCE_SHA256 = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'TWIRL_SOURCE_SHA256', str)


def emit(section, name, width, height, pixels, pivot, **metadata):
    return PLAYER.emit(MANIFEST, OUT, section, name, width, height, pixels, pivot, **metadata)


# left-facing poses as left frames & mirrored right frames under mgz-polish-<kind>-<direction>-<index>; image is the
# crop's (width, height, pixels)
def facing_pair(section, kind, index, image, pivot, transformation, **metadata):
    width, height, pixels = image
    names = {}
    for direction in ['left', 'right']:
        flip = direction == 'right'
        point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
        names[direction] = emit(section, f'mgz-polish-{kind}-{direction}-{index}', width, height, mirrored(width, height, pixels) if flip else pixels, point, kind=kind, frame=index, transformation=transformation + ('; horizontal mirror' if flip else ''), **metadata)
    return names


# the advance 3 two-hand overhead hold (poses 1-3) hangs sonic from the pulley & tails;
# the pivot sits 11 px below his centre at scale 1.0625, so the hang's 31 px puts his hands ~22 px above centre & the
# carry's 25 px ~16 px up, on tails' shoes under s3k's 28 px carry
def sonic_poses(source):
    assert sha(SONIC_SHEET.read_bytes()) == SONIC_SOURCE_SHA256
    clip, rectangles, carry_drop, carry_ticks = PLAYER.CARRIED
    kinds = {'hang': (31, 6, "adapted six-tick sway as hydrocity's conveyor hang"),
             'carried': (carry_drop, carry_ticks, 'the 12-tick pose length of S3K AniRaw_Tails_Carry')}
    for kind, (drop, ticks, timing) in kinds.items():
        animation = {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-sonic', 'curationClipId': clip, 'nativeFacing': 'left', 'timing': timing + '; the sheet has no timing table'}
        for index, (left, top, width, height) in enumerate(rectangles):
            width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
            hand = PLAYER.hand_anchor(width, height, pixels)
            names = facing_pair('sonic', kind, index, (width, height, pixels), {'x': hand['x'], 'y': hand['y'] + drop}, f'native crop; hands {drop} px above the pivot', sourceId='advance3-sonic', sourceCrop=actual, curationFrameId=f'{clip}-f{index + 1:02d}', sourceHandAnchor=hand)
            animation['left'].append(names['left'])
            animation['right'].append(names['right'])
        MANIFEST['animations'][kind] = animation


# hydrocity's approved v16 column twirl, cut w/ its crop table: ten 40 px cells sharing a centre axis and the floor
# just below opaque row 36
def twirl_poses():
    assert sha(TWIRL_SHEET.read_bytes()) == TWIRL_SOURCE_SHA256
    source = read_png(TWIRL_SHEET)
    frames = []
    for index, width, height, pixels, actual, pivot in PLAYER.column_twirl_frames(source):
        frames.append(emit('sonic', f'mgz-polish-twirl-{index}', width, height, pixels, pivot, kind='twirl', frame=index, sourceId='advance3-column-twirl-v16', sourceCrop=actual, transformation='lossless crop of the approved v16 pixel edit; shared cell axis and foot baseline (zones/hydrocity/intake/prepare-polish-assets.py column_twirl)'))
    MANIFEST['animations']['twirl'] = {'right': frames, 'ticksPerFrame': 6, 'source': 'advance3-column-twirl-v16', 'timing': 'hydrocity\'s approved ten-frame loop at 10 fps in the 60 Hz engine; authored timing'}


# role: (curation clip, sheet rects x, y, w, h copied from its frame ids, description); every clip faces left
TAILS_CLIPS = lib.read_original('zones/marble-garden/intake/prepare-polish-assets.py', 'TAILS_CLIPS', dict)


# the catalog estimates 83 ms per pose: five ticks at 60 Hz. the catalog anchors each rect's centre, which slides w/ the
# tails' spread; the pivot instead sits over the middle of the lowest three opaque rows (the shoes, or the tails under
# the hover) and 17 px above the lowest row, so the body holds still through the loop
def tails_clips(source):
    assert sha(TAILS_SHEET.read_bytes()) == TAILS_SOURCE_SHA256
    for kind, (clip, rectangles, description) in TAILS_CLIPS.items():
        animation = {'left': [], 'right': [], 'ticksPerFrame': 5, 'source': 'advance3-tails', 'curationClipId': clip, 'nativeFacing': 'left', 'description': description, 'timing': 'catalog estimate of 83.3 ms per pose; the sheet has no timing table'}
        for index, (left, top, width, height) in enumerate(rectangles):
            width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
            assert actual == [left, top, left + width, top + height]
            low = [x for y in range(height - 3, height) for x in range(width) if pixels[(y * width + x) * 4 + 3]]
            names = facing_pair('tails', kind, index, (width, height, pixels), {'x': (min(low) + max(low) + 1) / 2, 'y': height - 17}, 'native crop; pivot over the lowest rows\' middle, 17 px up', sourceId='advance3-tails', sourceCrop=actual, curationFrameId=f'tails-advance-3-x{left}-y{top}-w{width}-h{height}')
            animation['left'].append(names['left'])
            animation['right'].append(names['right'])
        MANIFEST['animations'][kind] = animation


def main():
    sonic_poses(read_png(SONIC_SHEET))
    twirl_poses()
    tails_clips(read_png(TAILS_SHEET))
    source_id, path, page, url, media_url, credit = PLAYER.SHEETS[0]
    MANIFEST['sources'] += [
        {'id': source_id, 'path': lib.rel(SONIC_SHEET), 'sha256': sha(SONIC_SHEET.read_bytes()), 'url': url, 'mediaUrl': media_url, 'credit': credit},
        {'id': 'advance3-column-twirl-v16', 'path': lib.rel(TWIRL_SHEET), 'sha256': sha(TWIRL_SHEET.read_bytes()), 'editorPath': lib.rel(TWIRL_PROJECT), 'editorSha256': sha(TWIRL_PROJECT.read_bytes()), 'credit': 'SEGA / Sonic Team; original Advance 3 sheet ripped by Ren "Foxx" Ramos; custom pixel edits approved by Garrett Fincke', 'relationship': 'hydrocity\'s approved v16 standing turn derived from Advance 3 sprites; custom front and quarter poses, not original game frames'},
        {'id': 'advance3-tails', 'path': lib.rel(TAILS_SHEET), 'sha256': sha(TAILS_SHEET.read_bytes()), 'url': 'https://www.sonicgalaxy.net/sprites-gba-sa-3/', 'mediaUrl': 'https://www.sonicgalaxy.net/wp-content/img/sprites/gba/sa3/tails.png', 'catalogPreparedPath': CURATION_ROOT + '/assets/prepared/tails-advance-3.png', 'catalogOriginalPath': CURATION_ROOT + '/assets/originals/tails-advance-3.png', 'catalogOriginalSha256': TAILS_ORIGINAL_SHA256, 'credit': 'SEGA / Sonic Team / Dimps; Renn "Foxx" Ramos: ripper; Sonic Galaxy mirror', 'relationship': 'byte-identical copy of the catalog\'s prepared (transparent-keyed) sheet'},
        {'id': 'sonic-curation-reference', 'catalogPath': SONIC_CATALOG, 'catalogSha256': SONIC_CATALOG_SHA256, 'sourceId': 'sonic-sa3', 'sourceSha256': SONIC_SOURCE_SHA256, 'clips': [PLAYER.CARRIED[0]], 'relationship': 'read-only crop-rect reference; final pixels extracted from our identical preserved Advance 3 sheet'},
        {'id': 'tails-curation-reference', 'catalogPath': TAILS_CATALOG, 'catalogSha256': TAILS_CATALOG_SHA256, 'partsPath': TAILS_PARTS, 'partsSha256': TAILS_PARTS_SHA256, 'sourceId': 'tails-advance-3', 'sourceSha256': TAILS_SOURCE_SHA256, 'clips': [clip for clip, _, _ in TAILS_CLIPS.values()], 'relationship': 'read-only crop-rect reference (rects from the frame ids and parts file); final pixels extracted from our pinned copy'},
    ]
    owner, helper, player = Path(__file__).resolve(), Path(lib.__file__).resolve(), Path(PLAYER.__file__).resolve()
    MANIFEST['transformations'] = {'nativeScale': True, 'dependencies': 'existing ffmpeg for PNG decode; Python standard library; read-only helpers from tools/media/s3k_assets.py and tools/media/prepare-player-assets.py', 'sourceOwnerPath': lib.rel(owner), 'sourceOwnerSha256': sha(owner.read_bytes()), 'baseHelperPath': lib.rel(helper), 'baseHelperSha256': sha(helper.read_bytes()), 'playerHelperPath': lib.rel(player), 'playerHelperSha256': sha(player.read_bytes())}
    MANIFEST['limitations'] = ['The hang and carry cut the same Advance 3 two-hand overhead hold w/ different pivots; Advance 3 has no carried pose, and the carry is composed from this hold under the separate Tails flight clip.', 'The top ride reuses the standing breath; S3K draws its normal standing animation on the top.', 'The twirl is hydrocity\'s approved v16 pixel edit, not original frames.', 'Advance 3 Tails clips are genuine ripped frames at the catalog\'s estimated five ticks per pose; the hover turns toward the front, so its mirrored right frames turn the other way.']
    records = MANIFEST['sonic'] + MANIFEST['tails']
    names = {record['name'] for record in records}
    MANIFEST['validation'] = {'assetCount': len(records), 'assetBytes': sum(x['bytes'] for x in records), 'decodedRgbaBytes': sum(x['width'] * x['height'] * 4 for x in records), 'allNamesUnique': len(names) == len(records), 'allHashesVerified': all(sha((lib.PROJECT / x['path']).read_bytes()) == x['sha256'] for x in records), 'sourceHashesVerified': all(sha((lib.PROJECT / x['path']).read_bytes()) == x['sha256'] for x in MANIFEST['sources'] if 'path' in x), 'sonicCurationHashVerified': sha((lib.PROJECT / SONIC_CATALOG).read_bytes()) == SONIC_CATALOG_SHA256 if (lib.PROJECT / SONIC_CATALOG).is_file() else None, 'tailsCurationHashVerified': sha((lib.PROJECT / TAILS_CATALOG).read_bytes()) == TAILS_CATALOG_SHA256 if (lib.PROJECT / TAILS_CATALOG).is_file() else None, 'animationsResolved': all(name in names for group in MANIFEST['animations'].values() for field in ['right', 'left'] for name in group.get(field, []))}
    assert all(value is not False for value in MANIFEST['validation'].values())
    lib.write_atomic(ROOT / 'polish-assets.json', (json.dumps(MANIFEST, indent=2) + '\n').encode())
    print(json.dumps(MANIFEST['validation']))


if __name__ == '__main__':
    main()
