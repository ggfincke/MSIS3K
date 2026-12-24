# zones/angel-island/intake/prepare-polish-assets.py
# curate angel island's advance presentation poses and isolated cinematic palette variants

import json
import struct
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent.parent / 'tools/media'))
import s3k_assets as lib

PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
OUT = ROOT / 'assets/polish'
SONIC = lib.PLAYER_REF / 'polish/advance3.png'
KNUCKLES = lib.PROJECT / 'reference/hydrocity/polish/advance3-knuckles.png'
SONIC_SHA = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'SONIC_SHA', str)
# the genuine advance 3 super sonic sheet (sonic galaxy mirror, ripped by bonzai) & its page; its flight cells are the
# opening's story art (intake_objects.py intro_sonic), its recoil cells the knockout's first poses here
SUPER = lib.PLAYER_REF / 'polish/sa3-supersonic-robotnik-2.png'
SUPER_SHA = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'SUPER_SHA', str)
SUPER_PAGE = lib.PLAYER_REF / 'polish/sa3-supersonic-robotnik-2-page.html'
SUPER_BACKGROUND = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'SUPER_BACKGROUND', tuple)
KNUCKLES_SHA = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'KNUCKLES_SHA', str)
BLUE = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'BLUE', list)
SUPER_CYCLE = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'SUPER_CYCLE', list)
MANIFEST = {'schemaVersion': 1, 'sonic': [], 'knuckles': [], 'animations': {}, 'sources': []}

# these crop facts already belong to the credited shared, hydrocity and marble garden curations
SONIC_POSES = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'SONIC_POSES', dict)
KNUCKLES_POSES = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'KNUCKLES_POSES', dict)


class PoseCrop(NamedTuple):
    width: int
    height: int
    # rgba bytes
    pixels: bytes
    # the anchor in the crop's px
    pivot: dict
    # the source sheet box the crop came from
    actual: tuple


def emit(section, role, index, crop, clip, native='left', source_id=None, **metadata):
    names = {}
    width, height, pixels, pivot, actual = crop
    for facing in ['left', 'right']:
        flip = facing != native
        point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
        rgba = PLAYER.mirrored(width, height, pixels) if flip else pixels
        name = PLAYER.emit(MANIFEST, OUT, section, f'aiz-polish-{role}-{facing}-{index}', width, height, rgba, point,
                           kind=role, frame=index, sourceId=source_id or ('advance3-sonic' if section == 'sonic' else 'advance3-knuckles'), sourceCrop=actual,
                           curationClipId=clip, nativeFacing=native, transformation='tight native source crop; explicit anchor' + ('; horizontal mirror' if flip else ''), **metadata)
        MANIFEST[section][-1]['rgbaSha256'] = lib.sha(rgba)
        names[facing] = name
    return names


def append_pair(animation, names):
    for facing in ['left', 'right']:
        animation[facing].append(names[facing])


def super_palettes():
    text = lib.source('sonic3k.asm').decode('latin-1')
    body = text.split('PalCycle_SuperSonic:', 1)[1].split('PalCycle_SuperSonicUnderwaterAIZICZ:', 1)[0]
    rows = [tuple(lib.asm_number(word) for word in line.split('dc.w', 1)[1].split(';', 1)[0].split(',')) for line in body.splitlines() if 'dc.w' in line]
    assert len(rows) == 10 and all(len(row) == 3 for row in rows)
    return rows


# only the three blue body shades change; the shared player catalog and persistent progression remain untouched
def super_pixels(pixels, words):
    rgb = lib.genesis_rgb(struct.pack('>3H', *words))
    swaps = {bytes(colour): rgb[index * 3:index * 3 + 3] for index, colour in enumerate(BLUE)}
    return b''.join(swaps.get(pixels[at:at + 3], pixels[at:at + 3]) + pixels[at + 3:at + 4] for at in range(0, len(pixels), 4))


def sonic_poses(source):
    palettes = super_palettes()
    for role, (clip, anchor, ticks, rectangles) in SONIC_POSES.items():
        animation = {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-sonic', 'timing': 'adapted presentation timing; sheet provides no native timing table', 'curationClipId': clip}
        super_variants = [{'left': [], 'right': [], 'sourceWords': list(words)} for words in palettes] if role in ['introFlight', 'introLand'] else []
        for index, (x, y, w, h) in enumerate(rectangles):
            width, height, pixels, actual = PLAYER.crop(source, (x, y, x + w, y + h))
            if anchor == 'hand':
                hand = PLAYER.hand_anchor(width, height, pixels)
                pivot = {'x': hand['x'], 'y': 34}
            else:
                pivot = {'x': width / 2, 'y': height / 2 + 11 if anchor == 'body' else height}
            append_pair(animation, emit('sonic', role, index, PoseCrop(width, height, pixels, pivot, actual), clip))
            for phase, words in enumerate(palettes if super_variants else []):
                append_pair(super_variants[phase], emit('sonic', role + '-super-' + str(phase), index, PoseCrop(width, height, super_pixels(pixels, words), pivot, actual), clip,
                                                      cinematicOnly=True, sourcePalette='sonic3k.asm:PalCycle_SuperSonic', sourcePalettePhase=phase, sourcePaletteWords=list(words),
                                                      paletteAdaptation='Advance3 body geometry with source S3K three-colour Super palette; no new pixel geometry'))
        MANIFEST['animations'][role] = animation
        if super_variants:
            MANIFEST['animations'][role + 'Super'] = {**animation, **super_variants[8], 'paletteVariants': super_variants,
                                                     'cinematicOnly': True, 'sourcePalettePeriodTicks': 21,
                                                     'sourcePaletteCycle': SUPER_CYCLE, 'sourcePaletteTicksPerPhase': 7,
                                                     'sourcePaletteNote': 'pinned FixBugs=false intro sub_679B8 skips phase 9; all ten source fade/cycle rows retained conservatively'}


# loc_67712's knockout: Player_1 keeps line 1's super gold until SuperHyper_PalCycle_Revert fades it blue, so
# the super sheet's recoil plays while the gold holds, then the advance 3 hurt tumble, one entry a tick
# detail: zones/angel-island/docs/NOTES.md#KNOCKOUT_RECOIL
KNOCKOUT_RECOIL = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'KNOCKOUT_RECOIL', list)
KNOCKOUT_TUMBLE = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'KNOCKOUT_TUMBLE', list)
KNOCKOUT_REVERT = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'KNOCKOUT_REVERT', list)
KNOCKOUT_TIMING = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'KNOCKOUT_TIMING', str)
KNOCKOUT_TUMBLE_START, KNOCKOUT_END = KNOCKOUT_REVERT[0][0], KNOCKOUT_REVERT[-1][0]


def knockout_pose(sonic, super_sheet):
    palettes = super_palettes()
    width, height, pixels = super_sheet
    opaque = bytes(SUPER_BACKGROUND) + b'\xff'
    keyed = (width, height, b''.join(b'\0\0\0\0' if pixels[at:at + 4] == opaque else pixels[at:at + 4] for at in range(0, len(pixels), 4)))
    images, timeline = {}, []

    def pose(key, source, box, words, source_id, native):
        if key not in images:
            w, h, cell, actual = PLAYER.crop(source, box)
            cell = super_pixels(cell, words) if words else cell
            images[key] = emit('sonic', 'aizKnockout', len(images), PoseCrop(w, h, cell, {'x': w / 2, 'y': h}, actual), 'aiz-opening-knockout', native=native, source_id=source_id,
                               cinematicOnly=True, **({'sourcePalette': 'sonic3k.asm:PalCycle_SuperSonic', 'sourcePaletteWords': list(words)} if words else {}))
        return images[key]
    for tick in range(KNOCKOUT_RECOIL[0][0], KNOCKOUT_END):
        if tick < KNOCKOUT_TUMBLE_START:
            start, box = [entry for entry in KNOCKOUT_RECOIL if entry[0] <= tick][-1]
            names = pose(('recoil', start), keyed, box, None, 'advance3-super-sonic', 'right')
        else:
            index = (tick - KNOCKOUT_TUMBLE_START) // 5
            row = [row for start, row in KNOCKOUT_REVERT if start <= tick][-1]
            names = pose(('tumble', index, row), sonic, KNOCKOUT_TUMBLE[index], palettes[row] if row else None, 'advance3-sonic', 'left')
        timeline.append(names)
    timeline.insert(0, timeline[0])
    MANIFEST['animations']['aizKnockout'] = {'left': [names['left'] for names in timeline], 'right': [names['right'] for names in timeline], 'ticksPerFrame': 1,
                                             'firstTick': KNOCKOUT_RECOIL[0][0] - 1, 'source': 'advance3-super-sonic / advance3-sonic', 'nativeFacing': 'right', 'cinematicOnly': True,
                                             'timing': KNOCKOUT_TIMING}


# the story laugh's stand-in frames & the native scripts they answer
NATIVE_ROLES = lib.read_original('zones/angel-island/intake/prepare-polish-assets.py', 'NATIVE_ROLES', list)


def knuckles_poses(source):
    for role, (clip, rectangles) in KNUCKLES_POSES.items():
        animation = {'left': [], 'right': [], 'ticksPerFrame': 5, 'source': 'advance3-knuckles', 'curationClipId': clip,
                     'timing': 'adapted five-tick source pose; sheet provides no native timing table'}
        for index, (frame, x, y, w, h) in enumerate(rectangles):
            width, height, pixels, actual = PLAYER.crop(source, (x, y, x + w, y + h))
            pivot = {'x': w / 2 - actual[0] + x, 'y': h - actual[1] + y}
            append_pair(animation, emit('knuckles', role, index, PoseCrop(width, height, pixels, pivot, actual), clip, curationFrame=frame))
        MANIFEST['animations'][role] = animation
    MANIFEST['animations']['knuxLand'] = {**MANIFEST['animations']['knuxButton'], 'description': 'same genuine landing crouch poses as the button press'}
    # the story's knuckles draws through the native story kind cutscene-knuckles, which intake_objects.py
    # cutscene_knuckles cuts from advance 3
    MANIFEST['nativeRoles'] = NATIVE_ROLES
    MANIFEST['unresolvedRoles'] = []


def main():
    assert lib.sha(SONIC.read_bytes()) == SONIC_SHA
    assert lib.sha(KNUCKLES.read_bytes()) == KNUCKLES_SHA
    sources = [
        ('advance3-sonic', SONIC, SONIC_SHA, 'https://www.spriters-resource.com/game_boy_advance/sonicadv3/asset/7143/'),
        ('advance3-knuckles', KNUCKLES, KNUCKLES_SHA, 'https://www.sonicgalaxy.net/sprites-gba-sa-3/'),
    ]
    MANIFEST['sources'] = [{'id': source_id, 'path': lib.rel(path), 'sha256': digest, 'url': url,
                            'credit': 'SEGA / Sonic Team; ripped by Ren "Foxx" Ramos, embedded on preserved source sheets'} for source_id, path, digest, url in sources]
    MANIFEST['sources'].append({'id': 'advance3-super-sonic', 'path': lib.rel(SUPER), 'sha256': SUPER_SHA, 'url': 'https://www.sonicgalaxy.net/sprites-gba-sa-3/',
                                'mediaUrl': 'https://www.sonicgalaxy.net/wp-content/img/sprites/gba/sa3/supersonic-robotnik-2.png', 'pagePath': lib.rel(SUPER_PAGE),
                                'pageSha256': lib.sha(SUPER_PAGE.read_bytes()), 'credit': 'SEGA / Sonic Team / Dimps; ripped by Bonzai, as credited on the sheet ("Ripped by Bonzai, Credit would be nice")'})
    MANIFEST['curationFacts'] = [{'path': path, 'sha256': lib.sha((lib.PROJECT / path).read_bytes()), 'relationship': 'read-only embedded crop and anchor facts; no other-zone code imported'}
                                 for path in ['tools/media/prepare-player-assets.py', 'zones/hydrocity/intake/prepare-polish-assets.py', 'zones/marble-garden/intake/prepare-polish-assets.py']]
    assert lib.sha(SUPER.read_bytes()) == SUPER_SHA
    sonic = PLAYER.read_png(SONIC)
    sonic_poses(sonic)
    PLAYER.pose_sheet(MANIFEST, OUT, 'sonic', 'rampTumble', 'sonic-ramp', (32, 32), 12, ticks=1)
    # the trunk uses the same centred drawings, turned a quarter turn at draw time
    MANIFEST['animations']['hollowTree'] = MANIFEST['animations']['rampTumble']
    PLAYER.pose_sheet(MANIFEST, OUT, 'sonic', 'vineSpin', 'sonic-vine', (46, 46), 8, ticks=1)
    knockout_pose(sonic, PLAYER.read_png(SUPER))
    knuckles_poses(PLAYER.read_png(KNUCKLES))
    MANIFEST['sources'].append({'id': 'source-super-palette', 'records': list(lib.SOURCES.values()), 'relationship': 'source colours only; all Super imagery is a recorded cinematic-only palette adaptation of Advance3 source poses'})
    records = MANIFEST['sonic'] + MANIFEST['knuckles']
    names = {record['name'] for record in records}
    assert len(names) == len(records)
    assert all(lib.sha((lib.PROJECT / record['path']).read_bytes()) == record['sha256'] for record in records)
    assert all(name in names for animation in MANIFEST['animations'].values() for facing in ['left', 'right'] for name in animation.get(facing, []))
    MANIFEST['validation'] = {'assetCount': len(records), 'decodedRgbaBytes': sum(record['width'] * record['height'] * 4 for record in records),
                              'hashesVerified': True, 'animationReferencesVerified': True, 'sourceNativePixels': 'Advance crops and MSIS3 ramp/vine redraws; cinematic Super variants change only three recorded blue RGB shades',
                              'sourceOwnerSha256': lib.sha(Path(__file__).read_bytes()), 'gameplayAcceptance': False}
    MANIFEST['limitations'] = ['source pose timing is adapted for the existing 60 Hz engine; no original Advance3 timing table is present',
                               'Super palette variants are cinematic-only; no persistent Super/Hyper progression or gameplay state is implemented',
                               'Knuckles laughs with Advance3 talk-bank stand-in poses (nativeRoles): Advance3 has no laugh pose',
                               'engine UI and final compiled target assignment are measured separately; these files alone do not establish whole-archive admission']
    # sonic's poses import at their native pixels at resolution 2 on a sprite drawn at twice its size (tools/build/build.mjs
    # importArt), so the runtime uploads each png as is: 4 bytes a pixel
    budget = {'schemaVersion': 1, 'complete': False, 'scope': 'prepared AIZ Advance presentation media only; source-native actors are in nativeObjects',
              'targets': [{'name': 'sonic', 'subsystem': 'advance-presentation-additions', 'costumes': len(MANIFEST['sonic']), 'reservedCostumes': 0,
                           'textureBytes': sum(record['width'] * record['height'] * 4 for record in MANIFEST['sonic']), 'transform': 'native pixels at resolution 2'},
                          {'name': 'AIZ Advance Knuckles', 'subsystem': 'advance-story-additions', 'costumes': len(MANIFEST['knuckles']), 'reservedCostumes': 2,
                           'textureBytes': sum(record['width'] * record['height'] * 4 for record in MANIFEST['knuckles'])}],
              'missingArt': MANIFEST['unresolvedRoles'], 'remainingAdmission': ['actual engine UI media inventory', 'final compiled target assignments and costumes', 'any later presentation changes'],
              'sourceOwnerSha256': lib.sha(Path(__file__).read_bytes()), 'gameplayAcceptance': False}
    lib.write_atomic(ROOT / 'polish-assets.json', (json.dumps(MANIFEST, indent=2) + '\n').encode())
    lib.write_atomic(ROOT / 'presentation-asset-budget.json', (json.dumps(budget, indent=2) + '\n').encode())
    print(json.dumps({'validation': MANIFEST['validation'], 'budget': budget}, indent=2))


if __name__ == '__main__':
    main()
