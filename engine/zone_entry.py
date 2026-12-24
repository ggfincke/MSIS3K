# engine/zone_entry.py
# what every zone entry (zones/<zone>/index.py) reads the same way: its catalogs and each built act's decoded data

import gzip as gz
from pathlib import Path

from engine.core.acts import act_names
from engine.core.js_compat import js_entries, js_loads, js_string, js_truthy, node_path_join
from engine.objects.runtime import read_placement_patches, read_placements


# node's utf8 decoding puts U+FFFD in place of a bad byte
def _read_json(path):
    return js_loads(Path(path).read_text(encoding='utf-8', errors='replace'))


# a missing key's value in a thrown message, as js concatenates undefined
def _text(value):
    return 'undefined' if value is None else js_string(value)


# the playable characters' sections of assets/characters-catalog.json (engine/player/characters.py CharacterCatalog)
CHARACTERS = ('tails', 'knuckles')


# the zone's media catalog (gzipped when gzip: angel island's json passed github's 100 MB limit) w/ the shared player
# catalog plus the zone's polish-assets.json, whose sonic art & animations append so the poses keep their costume
# numbers (a redefinition raises); sounds are act 1's, act 2's, polish's & CHARACTERS', & polish's characters theirs
def load_zone_catalog(zone_root, *, label, gzip=False):
    # a zone twin may hand its folder as a Path
    zone_root = str(zone_root)
    if gzip:
        packed = Path(node_path_join(zone_root, 'media-catalog.json.gz')).read_bytes()
        catalog = js_loads(gz.decompress(packed).decode('utf-8', errors='replace'))
    else:
        catalog = _read_json(node_path_join(zone_root, 'media-catalog.json'))
    player = _read_json(node_path_join(zone_root, '../../assets/player-catalog.json'))
    polish = _read_json(node_path_join(zone_root, 'polish-assets.json'))
    characters = _read_json(node_path_join(zone_root, '../../assets/characters-catalog.json'))
    sonic, animations, zone_sounds = polish.get('sonic', []), polish.get('animations', {}), polish.get('sounds', [])
    rest = {key: value for key, value in polish.items() if key not in ('sonic', 'animations', 'sounds')}
    for name, _ in js_entries(animations):
        if js_truthy(player['animations'].get(name)):
            raise ValueError('The ' + label + ' polish catalog redefines the player animation ' + name)
    for entry in sonic:
        if any(own.get('name') == entry.get('name') for own in player['sonic']):
            raise ValueError('The ' + label + ' polish catalog redefines the player costume ' + _text(entry.get('name')))
    catalog['polish'] = {
        **player, **rest,
        'sonic': [*player['sonic'], *sonic],
        'animations': {**player['animations'], **animations},
        'sounds': [*player['sounds'], *zone_sounds],
        'characters': {name: characters[name] for name in CHARACTERS},
        # sonic's poses a characters build adds where the zone lacks them (engine/presentation/stage.py), the tails assist's
        # carried pose
        'characterPoses': characters['sonic'],
        # player 1's 1-up face per zone (tools/media/prepare-oneup-assets.py), which a characters build swaps in
        'oneUp': characters['oneUp'],
    }
    # the characters' own sounds follow (tails' flight); only a characters build's cues play them (engine/presentation/audio.py)
    character_sounds = [sound for name in CHARACTERS for sound in characters[name].get('sounds', [])]
    return {'catalog': catalog, 'sounds': [*catalog['sounds'], *catalog['act2']['sounds'], *catalog['polish']['sounds'],
                                           *character_sounds]}


# each built act's decoded data by act key ('act1', 'act2'), read once per compose for every factory that reads it: its
# placements (w/ the zone's placement patches), its collision (the entry's collision_data) & whatever extra(act) adds
def read_acts(manifest, acts, collision_data, extra=None):
    extra = extra or (lambda act: {})
    patches = read_placement_patches(manifest['id'])
    return {
        act_names(act)['key']: {
            'placements': read_placements(manifest['decoded'], act, patches),
            'collision': collision_data(act),
            **extra(act),
        }
        for act in acts
    }


# the decoded acts' collision data by act key, as engine/player/collision.py create_player_physics & the worlds take it
def act_collision(decoded):
    return {key: act['collision'] for key, act in js_entries(decoded)}
