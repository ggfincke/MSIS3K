# zones/hydrocity/intake/prepare-polish-assets.py
# extract hydrocity's credited sprite poses & original animated water into its polish catalog, which follows the shared player catalog
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent.parent / 'tools/media'))
import s3k_assets as lib

# tools/media/prepare-player-assets.py is assets/player/'s one writer: its crop & emit helpers cut the zone's own poses, and the
# records of its catalog (run it first) feed the preview; the zone's loadCatalog appends this catalog's poses & animations
# to that catalog's (zones/hydrocity/index.py)
PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
SHARED = json.loads(PLAYER.CATALOG.read_text())
# hydrocity's own polish inputs (the knuckles sheet, the rush attachment & the previews) & the player-wide sheets
REF = lib.PROJECT / 'reference/hydrocity/polish'
SHEETS = lib.PLAYER_REF / 'polish'
OUT = ROOT / 'assets/polish'
MANIFEST = {'schemaVersion': 1, 'sonic': [], 'water': [], 'animations': {}, 'sources': []}
sha, read_png, png, crop, mirrored = lib.sha, PLAYER.read_png, PLAYER.png, PLAYER.crop, PLAYER.mirrored


def emit(section, name, width, height, pixels, pivot, **metadata):
    return PLAYER.emit(MANIFEST, OUT, section, name, width, height, pixels, pivot, **metadata)


# an animation or record by name, a shared one's from the player catalog
def animation(kind):
    return MANIFEST['animations'].get(kind) or SHARED['animations'][kind]


def record(name):
    return next(entry for catalog in [MANIFEST, SHARED] for section in ['sonic', 'boost', 'water'] for entry in catalog.get(section, []) if entry['name'] == name)


# each pose's box on the advance 3 sheet, as left, top, right, bottom
SONIC_CROPS = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'SONIC_CROPS', dict)


def sonic_poses(source):
    groups = SONIC_CROPS
    for kind, rectangles in groups.items():
        animation = {'left': [], 'right': [], 'ticksPerFrame': 6, 'source': 'advance3-sonic', 'timing': 'adapted six-tick presentation cycle; source sheet has no timing table'}
        # the s3 pole grip (AniSonic11) alternates its frames every two ticks, so the bar flutters at that rate
        if kind == 'bar':
            animation.update(ticksPerFrame=2, timing='two-tick flutter after the Sonic 3 HOLDING_ON animation (duration 1); source sheet has no timing table')
        for index, rectangle in enumerate(rectangles):
            width, height, pixels, actual = crop(source, rectangle)
            if kind == 'geyser':
                pivot = {'x': width // 2, 'y': height - 1}
                anchor = None
            else:
                anchor = PLAYER.hand_anchor(width, height, pixels)
                pivot = {'x': anchor['x'] + (12 if kind == 'bar' else 0), 'y': height if kind == 'bar' else anchor['y'] + (31 if kind == 'conveyor' else 11)}
            for direction in ['left', 'right']:
                right = direction == 'right'
                name = f'hydro-polish-{kind}-{direction}-{index}'
                point = {'x': width - pivot['x'], 'y': pivot['y']} if right else pivot
                animation[direction].append(emit('sonic', name, width, height, mirrored(width, height, pixels) if right else pixels, point, kind=kind, frame=index, sourceId='advance3-sonic', sourceCrop=actual, transformation='native crop' + ('; horizontal mirror' if right else ''), sourceHandAnchor=anchor))
        MANIFEST['animations'][kind] = animation


# hydrocity's dry-fan, underwater-fan & current reactions, in the player module's REACTIONS shape
REACTIONS = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'REACTIONS', dict)


# hydrocity's own reactions & their curation record
def reaction_poses(source):
    PLAYER.reaction_poses(MANIFEST, source, REACTIONS, OUT)
    MANIFEST['sources'].append(PLAYER.curation_source('reaction-curation-reference', [clip for clip, *_ in REACTIONS.values()]))


# the knuckles cutscene uses the Advance 3 Knuckles sheet w/ crop rects taken from a private sprite curation
# (its catalog original is byte-identical to our copy), so the intake needs no other project; catalogs record its
# path from the repo root (tools/media/prepare-player-assets.py REACTION_CATALOG_PATH)
CURATION_ROOT = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'CURATION_ROOT', str)
KNUCKLES_CATALOG = CURATION_ROOT + '/data/curation/knuckles.json'
KNUCKLES_CATALOG_SHA256 = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'KNUCKLES_CATALOG_SHA256', str)
KNUCKLES_SOURCE_SHA256 = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'KNUCKLES_SOURCE_SHA256', str)
# role: (clip, [(1-based clip frame, x, y, w, h)], description); clips chosen by inspecting their crops
KNUCKLES_POSES = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'KNUCKLES_POSES', dict)
# role: (ticks per step, [(pose index, steps)]); a pose the catalog's even timing loops too fast plays as a timeline
# the folded-arm idle's poses are eyes shut, half open & open, so it holds open and blinks
KNUCKLES_TIMELINES = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'KNUCKLES_TIMELINES', dict)


def knuckles_poses(source):
    sheet = REF / 'advance3-knuckles.png'
    assert sha(sheet.read_bytes()) == KNUCKLES_SOURCE_SHA256
    MANIFEST['knuckles'] = []
    for kind, (clip_id, poses, description) in KNUCKLES_POSES.items():
        # the catalog estimates 83 ms per pose: five ticks at 60 Hz
        animation = {'left': [], 'right': [], 'ticksPerFrame': 5, 'source': 'advance3-knuckles', 'curationClipId': clip_id, 'nativeFacing': 'left', 'description': description, 'timing': 'catalog estimate of 83.3 ms per pose; the sheet has no timing table'}
        for index, (frame, x, y, w, h) in enumerate(poses):
            # the catalog anchors each rect's bottom centre; keep it through the tight crop
            anchor = {'x': w / 2, 'y': h}
            width, height, pixels, actual = crop(source, (x, y, x + w, y + h))
            pivot = {'x': anchor['x'] - (actual[0] - x), 'y': anchor['y'] - (actual[1] - y)}
            for direction in ['left', 'right']:
                flip = direction != 'left'
                name = f'hydro-polish-{kind}-{direction}-{index}'
                point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
                animation[direction].append(emit('knuckles', name, width, height, mirrored(width, height, pixels) if flip else pixels, point, kind=kind, frame=index, sourceId='advance3-knuckles', sourceCrop=actual, curationFrameId=f'{clip_id}-f{frame:03d}', curationAnchor=anchor, transformation='native crop; catalog foot anchor' + ('; horizontal mirror' if flip else '')))
        if kind in KNUCKLES_TIMELINES:
            step, timeline = KNUCKLES_TIMELINES[kind]
            for direction in ['left', 'right']:
                animation[direction] = [animation[direction][pose] for pose, steps in timeline for _ in range(steps)]
            animation.update(ticksPerFrame=step, timing=f'adapted blink: open {timeline[0][1] * step} ticks, then half/shut/half for ' + '/'.join(str(steps * step) for _, steps in timeline[1:]) + '; the sheet has no timing table')
        MANIFEST['animations'][kind] = animation
    MANIFEST['sources'].append({'id': 'knuckles-curation-reference', 'catalogPath': KNUCKLES_CATALOG, 'catalogSha256': KNUCKLES_CATALOG_SHA256, 'sourceId': 'knuckles-sa3', 'sourceSha256': KNUCKLES_SOURCE_SHA256, 'clips': [clip for clip, _, _ in KNUCKLES_POSES.values()], 'relationship': 'read-only crop-rect and anchor reference; final pixels extracted from our identical preserved copy of the catalog original'})


# the source wave's dense pause poses, the size & pivot each must render at, and the note the catalog keeps
WATER_SURFACE = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'WATER_SURFACE', dict)


def water_surface():
    art = lib.decompress('Levels/HCZ/Nemesis Art/Wave Splash.nem')
    frames, _ = lib.mapping_frames('Levels/HCZ/Misc Object Data/Map - Wave Splash.asm')
    dry, wet = lib.palettes('Levels/HCZ/Palettes/1.bin', 'Levels/HCZ/Palettes/Act 1 Water.bin')
    names = []
    for pose in WATER_SURFACE['poses']:
        width, height, indices, original_pivot = lib.render_mapping(art, frames[pose], 0)
        assert (width, height, original_pivot) == WATER_SURFACE['shape']
        pixels = bytearray(width * height * 4)
        for y in range(height):
            palette = dry if y < 3 else wet
            for x in range(width):
                color = indices[y * width + x]
                if color:
                    dest = (y * width + x) * 4
                    pixels[dest:dest + 4] = palette[color * 3:color * 3 + 3] + b'\xff'
        name = f'hydro-polish-water-surface-dense-{pose}'
        names.append(emit('water', name, width, height, bytes(pixels), original_pivot, kind='waterSurface', sourceId='sonic3-wave', mappingFrame=pose, transformation='nemesis decode; original dense six-piece pause mapping; native 192px period; dry palette above water and wet palette below'))
    MANIFEST['animations']['waterSurface'] = {'frames': names, 'timelineTicks': [name for name in names for tick in range(10)], 'width': 192, 'ticksPerFrame': 10, 'sourcePoseDurationTicks': 10, 'source': 'sonic3-wave', 'presentationAdaptation': WATER_SURFACE['adaptation'], 'introPalette': 'unchanged: source wave uses palette line 0, opening event changes line 3'}


def contact_sheet():
    width, height = 960, 1240
    pixels = bytearray(bytes([27, 39, 59, 255]) * width * height)
    placements = []
    groups = [('conveyor', 20), ('bar', 155), ('hand', 290), ('geyser', 425), ('rushBoost', 560), ('rushSpark', 720), ('waterSurface', 840), ('idleWait', 920)]
    for kind, y in groups:
        group = animation(kind)
        x = 24
        for name in dict.fromkeys(group.get('right', group.get('frames'))):
            sw, sh, source = read_png(lib.PROJECT / record(name)['path'])
            scale = 1 if kind == 'waterSurface' else 3
            if x + sw * scale >= width:
                x = 24
                y += 30 if kind == 'waterSurface' else 120
            for dy in range(sh * scale):
                for dx in range(sw * scale):
                    color = source[((dy // scale) * sw + dx // scale) * 4:((dy // scale) * sw + dx // scale) * 4 + 4]
                    if color[3] and y + dy < height:
                        offset = ((y + dy) * width + x + dx) * 4
                        pixels[offset:offset + 4] = color
            placements.append({'name': name, 'x': x, 'y': y, 'scale': scale})
            x += sw * scale + 24
    path = REF / 'polish-preview.png'
    path.write_bytes(png(width, height, pixels))
    MANIFEST['preview'] = {'path': lib.rel(path), 'sha256': sha(path.read_bytes()), 'placements': placements, 'rows': 'conveyor / bar / hand / geyser / Rush boost / Rush sparks / original S3 dense water strips / idle wait source poses'}
    idle_path = REF / 'idle-preview.png'
    idle_path.write_bytes(png(width, height - 920, bytes(pixels[920 * width * 4:])))
    MANIFEST['preview']['idlePath'] = lib.rel(idle_path)
    MANIFEST['preview']['idleSha256'] = sha(idle_path.read_bytes())


def curation_checks():
    return {'reactionCurationHashVerified': lib.curation_matches(PLAYER.REACTION_CATALOG, PLAYER.REACTION_CATALOG_SHA256),
            'knucklesCurationHashVerified': lib.curation_matches(lib.PROJECT / KNUCKLES_CATALOG, KNUCKLES_CATALOG_SHA256)}


def main():
    curation = curation_checks()
    PLAYER.sheet_sources(MANIFEST)
    attachment = REF / 'rush-user-sheet.png'
    MANIFEST['sources'].append({'id': 'user-rush-attachment', 'path': lib.rel(attachment), 'sha256': sha(attachment.read_bytes()), 'relation': 'user visual reference; separate from downloaded source; pixel comparison recorded below'})
    rush = read_png(SHEETS / 'rush-boost.png')
    attachment_pixels = read_png(attachment)
    MANIFEST['attachmentComparison'] = {'sameDimensions': rush[:2] == attachment_pixels[:2], 'sameDecodedPixels': rush == attachment_pixels, 'downloadedSourceUsedForExtraction': True}
    sonic_poses(read_png(SHEETS / 'advance3.png'))
    water_surface()
    lib.source('s3.asm')
    MANIFEST['sources'].append({'id': 'sonic3-wave', 'repository': 'https://github.com/sonicretro/skdisasm', 'commit': lib.COMMIT, 'credit': 'SEGA / Sonic Team; preserved by the Sonic Retro disassembly contributors', 'records': list(lib.SOURCES.values()), 'routine': 'Obj_HCZWaveSplash / loc_1CEA4 / loc_1CEC6 in s3.asm'})
    # appended last so the earlier records and the preview keep their bytes
    reaction_poses(read_png(SHEETS / 'advance3.png'))
    knuckles_poses(read_png(REF / 'advance3-knuckles.png'))
    # the knuckles sheet came from the private curation's original, w/ its source inventory credit
    path = REF / 'advance3-knuckles.png'
    MANIFEST['sources'].append({'id': 'advance3-knuckles', 'path': lib.rel(path), 'sha256': sha(path.read_bytes()), 'url': 'https://www.sonicgalaxy.net/sprites-gba-sa-3/', 'mediaUrl': 'https://www.sonicgalaxy.net/wp-content/img/sprites/gba/sa3/knuckles.png', 'catalogOriginalPath': CURATION_ROOT + '/assets/originals/knuckles-sa3.png', 'catalogSourceInventory': CURATION_ROOT + '/review/source-inventory.json', 'credit': 'SEGA / Sonic Team; Ren "Foxx" Ramos: ripper'})
    contact_sheet()
    finish_manifest(curation)


# keep the approved hand-edited turn separate from the genuine tunnel poses
def column_twirl():
    path = SHEETS / 'column-twirl-v16.png'
    project = SHEETS / 'column-twirl-v16.piskel'
    source = read_png(path)
    source_id = 'advance3-column-twirl-v16'
    MANIFEST['sonic'] = [entry for entry in MANIFEST['sonic'] if entry.get('sourceId') != source_id]
    MANIFEST['sources'] = [entry for entry in MANIFEST['sources'] if entry['id'] != source_id]
    frames = []
    for index, width, height, pixels, actual, pivot in PLAYER.column_twirl_frames(source):
        frames.append(emit('sonic', f'hydro-polish-column-{index}', width, height, pixels, pivot,
                           kind='column', frame=index, sourceId=source_id, sourceCrop=actual,
                           transformation='lossless crop of approved v16 pixel edit; shared cell axis and foot baseline'))
    MANIFEST['animations']['column'] = {'right': frames, 'ticksPerFrame': 6, 'source': source_id,
                                       'timing': 'approved ten-frame loop at 10 fps in the 60 Hz engine; authored timing'}
    MANIFEST['sources'].append({'id': source_id, 'path': lib.rel(path), 'sha256': sha(path.read_bytes()),
                                'editorPath': lib.rel(project), 'editorSha256': sha(project.read_bytes()),
                                'credit': 'SEGA / Sonic Team; original Advance 3 sheet ripped by Ren "Foxx" Ramos; custom pixel edits approved by Garrett Fincke',
                                'relationship': 'approved v16 standing turn derived from Advance 3 sprites; custom front and quarter poses, not original game frames'})


LIMITATIONS = lib.read_original('zones/hydrocity/intake/prepare-polish-assets.py', 'LIMITATIONS', list)


# source metadata can be refreshed without rewriting matching native pngs
def finish_manifest(curation):
    column_twirl()
    owner, helper, player = Path(__file__).resolve(), Path(lib.__file__).resolve(), Path(PLAYER.__file__).resolve()
    MANIFEST['transformations'] = {'nativeScale': True, 'dependencies': 'existing ffmpeg for PNG decode; Python standard library; read-only helpers from tools/media/s3k_assets.py and tools/media/prepare-player-assets.py', 'sourceOwnerPath': lib.rel(owner), 'sourceOwnerSha256': sha(owner.read_bytes()), 'baseHelperPath': lib.rel(helper), 'baseHelperSha256': sha(helper.read_bytes()), 'playerHelperPath': lib.rel(player), 'playerHelperSha256': sha(player.read_bytes())}
    MANIFEST['limitations'] = LIMITATIONS
    records = [entry for section in ['sonic', 'water', 'knuckles'] for entry in MANIFEST.get(section, [])]
    source_records = [record for entry in MANIFEST['sources'] for record in entry.get('records', [entry]) if 'path' in record and 'sha256' in record]
    MANIFEST['validation'] = {'assetCount': len(records), 'assetBytes': sum(x['bytes'] for x in records), 'decodedRgbaBytes': sum(x['width'] * x['height'] * 4 for x in records), 'allNamesUnique': len({x['name'] for x in records}) == len(records), 'allHashesVerified': all(sha((lib.PROJECT / x['path']).read_bytes()) == x['sha256'] for x in records), 'sourceHashesVerified': all(sha((lib.PROJECT / x['path']).read_bytes()) == x['sha256'] for x in source_records), **curation, 'animationsResolved': all(name in {x['name'] for x in records} for group in MANIFEST['animations'].values() for field in ['right', 'left', 'frames', 'timelineTicks'] for name in group.get(field, []))}
    # a check that fails (False) stops the run; a curation catalog the run went without reads None
    assert all(value is not False for value in MANIFEST['validation'].values())
    lib.write_atomic(ROOT / 'polish-assets.json', (json.dumps(MANIFEST, indent=2) + '\n').encode())
    print(json.dumps(MANIFEST['validation']))


if __name__ == '__main__':
    arguments = [value for value in sys.argv[1:] if value != lib.WITHOUT_CURATION]
    if arguments == ['--refresh-records']:
        MANIFEST = json.loads((ROOT / 'polish-assets.json').read_text())
        finish_manifest(curation_checks())
    elif arguments:
        raise SystemExit(f'usage: prepare-polish-assets.py [--refresh-records] [{lib.WITHOUT_CURATION}]')
    else:
        main()
