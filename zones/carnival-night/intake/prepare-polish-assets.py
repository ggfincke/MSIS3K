# zones/carnival-night/intake/prepare-polish-assets.py
# cut carnival night's twirl, cage turn, fan & carried sonic poses into its polish catalog
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent.parent / 'tools/media'))
import s3k_assets as lib

# read-only png, crop & emit helpers; the zone's load_catalog merges this catalog over assets/player-catalog.json
PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
SONIC_SHEET = lib.PLAYER_REF / 'polish/advance3.png'
TWIRL_SHEET, TWIRL_PROJECT = lib.PLAYER_REF / 'polish/column-twirl-v16.png', lib.PLAYER_REF / 'polish/column-twirl-v16.piskel'
OUT = ROOT / 'assets/polish'
MANIFEST = {'schemaVersion': 1, 'sonic': [], 'animations': {}, 'sources': []}
sha, read_png, crop = lib.sha, PLAYER.read_png, PLAYER.crop
SONIC_SOURCE_SHA256 = lib.read_original('zones/carnival-night/intake/prepare-polish-assets.py', 'SONIC_SOURCE_SHA256', str)
TWIRL_SOURCE_SHA256 = lib.read_original('zones/carnival-night/intake/prepare-polish-assets.py', 'TWIRL_SOURCE_SHA256', str)

# hydrocity's fan pose (zones/hydrocity/intake/prepare-polish-assets.py REACTIONS 'fan'): the hover fan's flips_remaining
# $7F tumble (sub_31E96) & the vacuum tube's anim $F (sub_32010) are both AniSonic0F, the spread-limb turn; the same
# clip, rects & body alignment, under this zone's names
FAN = lib.read_original('zones/carnival-night/intake/prepare-polish-assets.py', 'FAN', tuple)
TAILS_IDLE = lib.read_original('zones/carnival-night/intake/prepare-polish-assets.py', 'TAILS_IDLE', tuple)
TAILS_BALL = lib.read_original('zones/carnival-night/intake/prepare-polish-assets.py', 'TAILS_BALL', tuple)
# AniRaw_Tails_Carry's order, in carried_poses frames
CARRY_ORDER = lib.read_original('zones/carnival-night/intake/prepare-polish-assets.py', 'CARRY_ORDER', list)
LIMITATIONS = lib.read_original('zones/carnival-night/intake/prepare-polish-assets.py', 'LIMITATIONS', list)


def emit(name, width, height, pixels, pivot, **metadata):
    return PLAYER.emit(MANIFEST, OUT, 'sonic', name, width, height, pixels, pivot, **metadata)


# hydrocity's approved v16 column twirl (the cylinder's PlayerTwistFrames rider & the barber pole's
# flip_type 2 spin), cut w/ its crop table: ten 40 px cells sharing a centre axis and the floor just below opaque row 36
def twirl_poses():
    assert sha(TWIRL_SHEET.read_bytes()) == TWIRL_SOURCE_SHA256
    source = read_png(TWIRL_SHEET)
    frames = []
    for index, width, height, pixels, actual, pivot in PLAYER.column_twirl_frames(source):
        frames.append(emit(f'cnz-polish-twirl-{index}', width, height, pixels, pivot, kind='twirl', frame=index, sourceId='advance3-column-twirl-v16', sourceCrop=actual, transformation='lossless crop of the approved v16 pixel edit; shared cell axis and foot baseline (zones/hydrocity/intake/prepare-polish-assets.py column_twirl)'))
    MANIFEST['animations']['twirl'] = {'right': frames, 'ticksPerFrame': 6, 'source': 'advance3-column-twirl-v16', 'timing': 'hydrocity\'s approved ten-frame loop at 10 fps in the 60 Hz engine; authored timing'}


# the wire cage's RawAni_33AC6 turn, sonic's mapping frames $6C-$77 (the frames angel island's hollow tree draws):
# tools/media/prepare-player-assets.py CARRIED_TURN's twelve advance 3 body poses, cell k for frame $6C + k, pivoted on the
# body centre 11 px over it as angel island's hollowTree is (zones/angel-island/intake/prepare-polish-assets.py)
def wire_cage_poses(source):
    clip, anchor, ticks, rectangles = PLAYER.CARRIED_TURN
    assert anchor == 'body' and len(rectangles) == 12
    animation = {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-sonic', 'curationClipId': clip,
                 'firstSourceFrame': PLAYER.CARRIED_TURN_FIRST,
                 'timing': 'cells follow the source frame (sonic3k.asm RawAni_33AC6 by the cage angle); ticksPerFrame only steps the pose clock'}
    for index, (x, y, w, h) in enumerate(rectangles):
        width, height, pixels, actual = crop(source, (x, y, x + w, y + h))
        pivot = {'x': width / 2, 'y': height / 2 + 11}
        for facing in ['left', 'right']:
            flip = facing != 'left'
            point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
            rgba = PLAYER.mirrored(width, height, pixels) if flip else pixels
            animation[facing].append(emit(f'cnz-polish-wire-cage-{facing}-{index}', width, height, rgba, point, kind='wireCage', frame=index, sourceId='advance3-sonic', sourceCrop=actual, curationClipId=clip, nativeFacing='left', transformation='tight native source crop; body anchor' + ('; horizontal mirror' if flip else '')))
    MANIFEST['animations']['wireCage'] = animation


# body-aligned as tools/media/prepare-player-assets.py reaction_poses cuts it: the pivot at the eleven-pixel player anchor
def fan_poses(source):
    clip, native, ticks, rectangles, timing = FAN
    animation = {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-sonic', 'curationClipId': clip, 'nativeFacing': native, 'timing': 'adapted; ' + timing + '; source sheet has no timing table'}
    for index, (left, top, width, height) in enumerate(rectangles):
        width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
        pivot = {'x': width / 2, 'y': height / 2 + 11}
        for direction in ['left', 'right']:
            flip = direction != native
            animation[direction].append(emit(f'cnz-polish-fan-{direction}-{index}', width, height, PLAYER.mirrored(width, height, pixels) if flip else pixels, pivot, kind='fan', frame=index, sourceId='advance3-sonic', sourceCrop=actual, curationFrameId=f'{clip}-f{index + 1:02d}', transformation='native crop; body-centre alignment at the existing eleven-pixel player anchor offset' + ('; horizontal mirror' if flip else '')))
    MANIFEST['animations']['fan'] = animation




# the carried pose, left frames native & right frames mirrored, each pivoted drop px below its hand anchor
def carried_poses(source):
    clip, rectangles, drop, ticks = PLAYER.CARRIED
    animation = {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-sonic', 'curationClipId': clip, 'nativeFacing': 'left', 'timing': 'the 12-tick pose length of S3K AniRaw_Tails_Carry; the sheet has no timing table'}
    for index, (left, top, width, height) in enumerate(rectangles):
        width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
        hand = PLAYER.hand_anchor(width, height, pixels)
        pivot = {'x': hand['x'], 'y': hand['y'] + drop}
        for direction in ['left', 'right']:
            flip = direction == 'right'
            point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
            rgba = PLAYER.mirrored(width, height, pixels) if flip else pixels
            animation[direction].append(emit(f'cnz-polish-carried-{direction}-{index}', width, height, rgba, point, kind='carried', frame=index, sourceId='advance3-sonic', sourceCrop=actual, curationFrameId=f'{clip}-f{index + 1:02d}', sourceHandAnchor=hand, transformation=f'native crop; hands {drop} px above the pivot' + ('; horizontal mirror' if flip else '')))
    MANIFEST['animations']['carried'] = animation


# flight uses marble garden's pinned crops; idle and ball use the approved clips from the same advance 3 sheet
MGZ = lib.load_module(ROOT.parent / 'marble-garden/intake/prepare-polish-assets.py')
TAILS_CLIPS = {
    'tailsFly': MGZ.TAILS_CLIPS['tailsFly'],
    'tailsIdle': TAILS_IDLE,
    'tailsBall': TAILS_BALL,
}


# the flight pivot matches mgz's shoe anchor, idle uses the same floor, and the ball centres on the actor's body
# all pixels come from the hash-pinned sheet; curation ids are references rather than generated source art
def tails_poses():
    assert sha(MGZ.TAILS_SHEET.read_bytes()) == MGZ.TAILS_SOURCE_SHA256
    source = read_png(MGZ.TAILS_SHEET)
    MANIFEST['tails'] = []
    for kind, (clip, rectangles, description) in TAILS_CLIPS.items():
        animation = {'left': [], 'right': [], 'ticksPerFrame': 5, 'source': 'advance3-tails',
                     'curationClipId': clip, 'nativeFacing': 'left', 'description': description,
                     'timing': 'catalog estimate of 83.3 ms per pose; the sheet has no timing table'}
        for index, (left, top, width, height) in enumerate(rectangles):
            width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
            assert actual == [left, top, left + width, top + height]
            low = [x for y in range(height - 3, height) for x in range(width) if pixels[(y * width + x) * 4 + 3]]
            pivot = {'x': (min(low) + max(low) + 1) / 2, 'y': height - 17}
            if kind == 'tailsBall':
                pivot = {'x': width / 2, 'y': height / 2}
            for direction in ['left', 'right']:
                flip = direction == 'right'
                point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
                rgba = PLAYER.mirrored(width, height, pixels) if flip else pixels
                name = PLAYER.emit(MANIFEST, OUT, 'tails', f'cnz-polish-{kind}-{direction}-{index}',
                                   width, height, rgba, point, kind=kind, frame=index, sourceId='advance3-tails',
                                   sourceCrop=actual, curationFrameId=f'tails-advance-3-x{left}-y{top}-w{width}-h{height}',
                                   transformation='native crop; mgz shoe anchor or centred ball; mirrored for right')
                animation[direction].append(name)
        MANIFEST['animations'][kind] = animation
    MANIFEST['sources'] += [
        {'id': 'advance3-tails', 'path': lib.rel(MGZ.TAILS_SHEET), 'sha256': MGZ.TAILS_SOURCE_SHA256,
         'url': 'https://www.sonicgalaxy.net/sprites-gba-sa-3/', 'credit': 'SEGA / Sonic Team / Dimps; Renn "Foxx" Ramos'},
        {'id': 'tails-curation-reference', 'catalogPath': MGZ.TAILS_CATALOG,
         'catalogSha256': MGZ.TAILS_CATALOG_SHA256, 'partsPath': MGZ.TAILS_PARTS,
         'partsSha256': MGZ.TAILS_PARTS_SHA256, 'clips': [clip for clip, _, _ in TAILS_CLIPS.values()],
         'relationship': 'read-only crop references; pixels from the pinned advance 3 sheet'},
        {'id': 'mgz-flight-crop-owner', 'path': lib.rel(Path(MGZ.__file__)),
         'sha256': sha(Path(MGZ.__file__).read_bytes())},
    ]


def main():
    assert sha(SONIC_SHEET.read_bytes()) == SONIC_SOURCE_SHA256
    twirl_poses()
    sheet = read_png(SONIC_SHEET)
    wire_cage_poses(sheet)
    fan_poses(sheet)
    carried_poses(sheet)
    tails_poses()
    # carnival's carry follows AniRaw_Tails_Carry's order, without changing the existing s&t pose loop
    carried = MANIFEST['animations']['carried']
    order = CARRY_ORDER
    MANIFEST['animations']['cnzCarried'] = {
        **carried, **{direction: [carried[direction][index] for index in order] for direction in ['left', 'right']},
    }
    source_id, path, page, url, media_url, credit = PLAYER.SHEETS[0]
    MANIFEST['sources'] += [
        {'id': source_id, 'path': lib.rel(SONIC_SHEET), 'sha256': sha(SONIC_SHEET.read_bytes()), 'url': url, 'mediaUrl': media_url, 'credit': credit},
        {'id': 'advance3-column-twirl-v16', 'path': lib.rel(TWIRL_SHEET), 'sha256': sha(TWIRL_SHEET.read_bytes()), 'editorPath': lib.rel(TWIRL_PROJECT), 'editorSha256': sha(TWIRL_PROJECT.read_bytes()), 'credit': 'SEGA / Sonic Team; original Advance 3 sheet ripped by Ren "Foxx" Ramos; custom pixel edits approved by Garrett Fincke', 'relationship': 'hydrocity\'s approved v16 standing turn derived from Advance 3 sprites; custom front and quarter poses, not original game frames'},
        PLAYER.curation_source('reaction-curation-reference', [FAN[0]]),
        PLAYER.curation_source('carry-curation-reference', [PLAYER.CARRIED[0]]),
    ]
    owner, helper, player = Path(__file__).resolve(), Path(lib.__file__).resolve(), Path(PLAYER.__file__).resolve()
    MANIFEST['transformations'] = {'nativeScale': True, 'dependencies': 'existing ffmpeg for PNG decode; Python standard library; read-only helpers from tools/media/s3k_assets.py and tools/media/prepare-player-assets.py', 'sourceOwnerPath': lib.rel(owner), 'sourceOwnerSha256': sha(owner.read_bytes()), 'baseHelperPath': lib.rel(helper), 'baseHelperSha256': sha(helper.read_bytes()), 'playerHelperPath': lib.rel(player), 'playerHelperSha256': sha(player.read_bytes())}
    MANIFEST['limitations'] = LIMITATIONS
    records = [*MANIFEST['sonic'], *MANIFEST['tails']]
    names = {record['name'] for record in records}
    MANIFEST['validation'] = {'assetCount': len(records), 'assetBytes': sum(x['bytes'] for x in records), 'decodedRgbaBytes': sum(x['width'] * x['height'] * 4 for x in records), 'allNamesUnique': len(names) == len(records), 'allHashesVerified': all(sha((lib.PROJECT / x['path']).read_bytes()) == x['sha256'] for x in records), 'sourceHashesVerified': all(sha((lib.PROJECT / x['path']).read_bytes()) == x['sha256'] for x in MANIFEST['sources'] if 'path' in x), 'animationsResolved': all(name in names for group in MANIFEST['animations'].values() for field in ['right', 'left'] for name in group.get(field, []))}
    assert all(value is not False for value in MANIFEST['validation'].values())
    lib.write_atomic(ROOT / 'polish-assets.json', (json.dumps(MANIFEST, indent=2) + '\n').encode())
    print(json.dumps(MANIFEST['validation']))


if __name__ == '__main__':
    main()
