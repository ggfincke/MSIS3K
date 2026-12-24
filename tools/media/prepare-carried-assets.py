# tools/media/prepare-carried-assets.py
# cut sonic's tails-carry pose (advance 3's two-hand overhead hold) into the sonic section of assets/characters-catalog.json
import json

import s3k_assets as lib

# read-only png, crop, mirror & emit helpers
PLAYER = lib.load_module(lib.PROJECT / 'tools/media/prepare-player-assets.py')
sha, read_png, crop, mirrored = lib.sha, PLAYER.read_png, PLAYER.crop, PLAYER.mirrored
SHEET = lib.PLAYER_REF / 'polish/advance3.png'
SHEET_SHA256 = lib.read_original('tools/media/prepare-carried-assets.py', 'SHEET_SHA256', str)
OUT = lib.PROJECT / 'assets/player/carried'
CATALOG = lib.PROJECT / 'assets/characters-catalog.json'
# * the engine copy is pixel-identical to both zone copies, which a characters build's other zones stand in for
ZONE_COPIES = lib.read_original('tools/media/prepare-carried-assets.py', 'ZONE_COPIES', list)


# the carried pose, left frames native & right frames mirrored, each pivoted the drop below its hand anchor
def carried(section, source):
    clip, rectangles, drop, ticks = PLAYER.CARRIED
    animation = {'left': [], 'right': [], 'ticksPerFrame': ticks, 'source': 'advance3-sonic', 'curationClipId': clip,
                 'nativeFacing': 'left', 'timing': 'the 12-tick pose length of S3K AniRaw_Tails_Carry; the sheet has no timing table'}
    for index, (left, top, width, height) in enumerate(rectangles):
        width, height, pixels, actual = crop(source, (left, top, left + width, top + height))
        hand = PLAYER.hand_anchor(width, height, pixels)
        pivot = {'x': hand['x'], 'y': hand['y'] + drop}
        for direction in ['left', 'right']:
            flip = direction == 'right'
            point = {'x': width - pivot['x'], 'y': pivot['y']} if flip else pivot
            rgba = mirrored(width, height, pixels) if flip else pixels
            name = f'char-sonic-carried-{direction}-{index}'
            PLAYER.emit(section, OUT, 'costumes', name, width, height, rgba, point, kind='carried', frame=index,
                        sourceId='advance3-sonic', sourceCrop=actual, curationFrameId=f'{clip}-f{index + 1:02d}',
                        sourceHandAnchor=hand, transformation=f'native crop; hands {drop} px above the pivot'
                        + ('; horizontal mirror' if flip else ''))
            animation[direction].append(name)
    section['animations']['carried'] = animation


# each engine frame's bytes against both zone copies of the same name & suffix
def zone_copies_match(section):
    return all(sha((lib.PROJECT / (prefix + record['name'].removeprefix('char-sonic-carried-') + '.png')).read_bytes())
               == record['sha256'] for record in section['costumes'] for prefix in ZONE_COPIES)


def main():
    assert sha(SHEET.read_bytes()) == SHEET_SHA256
    OUT.mkdir(parents=True, exist_ok=True)
    section = {'costumes': [], 'animations': {}}
    carried(section, read_png(SHEET))
    source_id, _, _, url, media_url, credit = PLAYER.SHEETS[0]
    section['sources'] = [
        {'id': source_id, 'path': lib.rel(SHEET), 'sha256': SHEET_SHA256, 'url': url, 'mediaUrl': media_url, 'credit': credit},
        PLAYER.curation_source('carry-curation-reference', [PLAYER.CARRIED[0]]),
    ]
    names = {record['name'] for record in section['costumes']}
    section['validation'] = {
        'assetCount': len(section['costumes']), 'allNamesUnique': len(names) == len(section['costumes']),
        'animationsResolved': all(name in names for group in section['animations'].values()
                                  for field in ['left', 'right'] for name in group[field]),
        'zoneCopiesIdentical': zone_copies_match(section),
    }
    assert all(section['validation'].values()), section['validation']
    # * only the sonic key changes, beside the tails & knuckles sections their own tools write
    lib.update_character_section(CATALOG, 'sonic', section)
    print(json.dumps(section['validation']))


if __name__ == '__main__':
    main()
