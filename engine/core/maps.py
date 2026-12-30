# engine/core/maps.py
# resolve public act choices to their internal maps without loading any game generators

import json
from pathlib import Path

# issuer is the permanent code id. the position in a project depends on the zones it holds
ZONES = json.loads(Path(__file__).resolve().parents[1].joinpath('maps.json').read_text(encoding='utf-8'))['zones']
BY_ID = {zone['id']: zone for zone in ZONES}


def zone_maps(zone_id):
    return BY_ID[zone_id]['maps']


def map_ids(zone_id, acts):
    """Expand public acts in map order, including character variants and boss arenas."""
    selected = set(acts)
    maps = zone_maps(zone_id)
    if not selected or not selected <= {entry['shown'] for entry in maps}:
        raise ValueError(f'Invalid public acts for {zone_id}: {acts}')
    return [entry['act'] for entry in maps if entry['shown'] in selected]


def selectable_acts(zone_id):
    return [entry['shown'] for entry in zone_maps(zone_id) if entry['selectable']]


def _validate_map(zone, act, entry):
    name = f"{zone['id']} map {act}"
    if entry['act'] != act or entry['checkpoint'] != act or entry['terrain'] != act:
        raise ValueError(f'Invalid map identities for {name}')
    target = entry['nextAct']
    if target is not None and not act < target <= len(zone['maps']):
        raise ValueError(f'Invalid map transfer for {name}')
    if not entry['modes'] or entry['modes'] != [mode for mode in range(4) if mode in entry['modes']]:
        raise ValueError(f'Invalid characters for {name}')
    # menus open the public act number as a map, so a choice can't sit on a variant
    if entry['selectable'] and entry['shown'] != act:
        raise ValueError(f'Invalid stage choice for {name}')
    if entry['preview'] != entry['shown'] or not entry['audio'] or not entry['musicId']:
        raise ValueError(f'Invalid preview or audio for {name}')


def _entry_modes(zone):
    return {mode for entry in zone['maps'] if entry['shown'] == 1 for mode in entry['modes']}


# follow each character from the zone's start to its exit: one start, every public act & no map left over
# * a private arena takes everyone but knuckles, who leaves from the map before it
def _validate_paths(zone):
    maps = zone['maps']
    targets = {entry['nextAct'] for entry in maps} - {None}
    reached = set()
    for mode in sorted({mode for entry in maps for mode in entry['modes']}):
        starts = [entry for entry in maps if mode in entry['modes'] and entry['act'] not in targets]
        path = starts[:1]
        while path and path[-1]['nextAct'] and mode in maps[path[-1]['nextAct'] - 1]['modes']:
            path.append(maps[path[-1]['nextAct'] - 1])
        if len(starts) != 1 or {entry['shown'] for entry in path} != {entry['shown'] for entry in maps}:
            raise ValueError(f"Invalid route through {zone['id']} for character {mode}")
        reached.update(entry['act'] for entry in path)
    arenas = [entry for entry in maps if entry['act'] in targets and not entry['selectable']]
    if len(reached) != len(maps) or any(entry['modes'] != [0, 1, 2] for entry in arenas):
        raise ValueError(f"Invalid private map in {zone['id']}")


# a run ends where the next zone has no map for its character. doomsday alone also asks for every emerald
def _validate_exit(zone, successor):
    ends = _entry_modes(zone) - (_entry_modes(successor) if successor else set())
    if zone['terminalModes'] != sorted(ends) or (successor and not _entry_modes(successor) <= _entry_modes(zone)):
        raise ValueError(f"Invalid endings for {zone['id']}")
    if zone.get('requiredEmeralds') != (None if successor else 127):
        raise ValueError(f"Invalid emerald rule for {zone['id']}")


def _validate():
    stages = []
    entries = [entry for zone in ZONES for entry in zone['maps']]
    tracks = {(entry['audio'], entry['musicId']) for entry in entries}
    if len({entry['sourceRow'] for entry in entries}) != len(entries) or any(
            len({track[i] for track in tracks}) != len(tracks) for i in (0, 1)):
        raise ValueError('Duplicate source row or music id')
    if len(BY_ID) != len(ZONES) or len({zone['prefix'] for zone in ZONES}) != len(ZONES):
        raise ValueError('Duplicate campaign zone or prefix')
    for issuer, zone in enumerate(ZONES):
        zone_id = zone['id']
        successor = ZONES[issuer + 1]['id'] if issuer + 1 < len(ZONES) else None
        if zone['issuer'] != issuer or zone['successor'] != successor:
            raise ValueError(f'Invalid campaign order for {zone_id}')
        shown = {}
        for act, entry in enumerate(zone['maps'], 1):
            _validate_map(zone, act, entry)
            if shown.setdefault(entry['shown'], entry['stage']) != entry['stage']:
                raise ValueError(f'Conflicting stages in {zone_id}')
        if selectable_acts(zone_id) != ([] if zone.get('requiredEmeralds') else list(shown)):
            raise ValueError(f'Invalid stage choices in {zone_id}')
        _validate_paths(zone)
        _validate_exit(zone, ZONES[issuer + 1] if successor else None)
        stages.extend(shown.values())
    if stages != list(range(1, 26)):
        raise ValueError('Expected campaign stages 1 through 25')


_validate()
