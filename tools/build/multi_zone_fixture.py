# tools/build/multi_zone_fixture.py
# run tools/build/multi-zone.test.ts merge cases through the real tools/build/multi_zone.py merge_zones, reporting no verdicts

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# run as a script, python puts tools/build/ first on the path, where multi_zone sits; engine/ imports from the repo root
if __name__ == '__main__':
    sys.path.insert(1, str(ROOT))

from engine.core.audio_targets import MUSIC_TARGET
from engine.core.blocks import L, V, call, list_, named, procedure, receive
from engine.core.js_compat import js_dumps
from multi_zone import merge_zones
from scratch_agent.procedures import define, number_param

# the three zones: a, b & c, each w/ its own simulation & the two sprites the merge holds once
ZONES = [('zone-a', 'a', 'A'), ('zone-b', 'b', 'B'), ('zone-c', 'c', 'C')]
# the held music sprite's local only b & c declare, w/ the stored value each starts from
WET = {'b': 1, 'c': 0}
# the pose sprite's local list b & c declare w/ different items, which a refills nothing for
FRAMES = {'b': [1, 2], 'c': [3]}
# the step each zone's music cue plays
CUE = {'a': 5, 'b': 3, 'c': 7}


# a baseline sprite record, alike in every zone so the merge may hold it once
def _sprite(name, costume, sounds=()):
    return {'name': name, 'isStage': False, 'costumes': [{'name': costume, 'assetId': costume, 'dataFormat': 'svg'}],
            'sounds': [{'name': sound, 'assetId': sound, 'dataFormat': 'wav'} for sound in sounds],
            'currentCostume': 0, 'visible': False, 'size': 100, 'direction': 90, 'rotationStyle': 'all around',
            'x': 0, 'y': 0}


# the music sprite: a step procedure w/ a parameter that b changes, a label-only tick that b changes, & a cue calling
# both; the steps local is stored alike, the wet one only where b & c declare it
def _music(prefix, cue_list_write):
    step = define('play_step', ['play step', number_param('n')],
                  lambda n: [V['steps'].set(n), *([V['steps'].change(1)] if prefix == 'b' else [])])
    tick = procedure('tick', [V['steps'].change(2 if prefix == 'b' else 1)])
    locals_ = [named('steps'), *([named('wet', WET[prefix])] if prefix in WET else [])]
    if cue_list_write:
        locals_.append(list_('queue', []))
    cue = [step.call(CUE[prefix]), *([call('tick')] if prefix == 'b' else [])]
    if cue_list_write and prefix == 'a':
        cue.append(L['queue'].append(1))
    init = receive('music_init', 'game_init', [V.initial_steps.set(V.steps)])
    return {'id': 'music', 'name': MUSIC_TARGET, 'declarations': locals_,
            'scripts': [init, receive('music_cue', 'music_cue', cue)], 'procedures': [step, tick]}


# the pose sprite: each zone's game_init reads the pose list's length, which its fill must have set first
def _pose(prefix, split_list_write):
    frames = [list_('frames', FRAMES[prefix])] if prefix in FRAMES else []
    body = [V['last'].set(L['frames'].length if frames else 0)]
    if split_list_write and prefix == 'c':
        body.append(L['frames'].append(4))
    return {'id': 'pose', 'name': 'Pose', 'declarations': [named('last'), *frames],
            'scripts': [receive('pose_init', 'game_init', body)], 'procedures': []}


def _part(zone, prefix, label, *, split_list_write=False, cue_list_write=False):
    stage = {'id': 'stage', 'name': 'Stage', 'scripts': [], 'procedures': [], 'declarations': [
        {'id': 'game_init', 'kind': 'broadcast', 'name': 'game_init'},
        {'id': 'music_cue', 'kind': 'broadcast', 'name': 'music_cue'},
        {'id': 's3k_zone_clear', 'kind': 'broadcast', 'name': 's3k_zone_clear'},
        named('initial_steps'),
    ]}
    simulation = {'id': 'sim', 'name': 'Sim', 'declarations': [], 'scripts': [], 'procedures': []}
    part = {
        'zone': {'id': zone, 'prefix': prefix, 'label': label},
        'baseline': {'json': {'targets': [
            {'name': 'Stage', 'isStage': True, 'costumes': [], 'sounds': []},
            _sprite('Sim', 'sim'), _sprite(MUSIC_TARGET, 'blank', ['track ' + prefix]), _sprite('Pose', 'pose'),
        ]}},
        'definitions': [stage, simulation, _music(prefix, cue_list_write), _pose(prefix, split_list_write)],
        'simulation': 'Sim',
        'compactTargets': [],
    }
    # * each part gets fresh objects: keying rewrites definitions in place & media refs are keyed by object identity
    return json.loads(js_dumps(part))


def merge(**writes) -> dict:
    """Merge the three zones under one case's list writes; returns the merged result or the refusal's message."""
    parts = [_part(zone, prefix, label, **writes) for zone, prefix, label in ZONES]
    extra = {'target': {'id': 'pick', 'name': 'Zone Pick', 'declarations': [], 'scripts': [], 'procedures': []}}
    try:
        return {'merged': json.loads(js_dumps(merge_zones(parts=parts, extra=extra)))}
    except ValueError as error:
        return {'rejected': str(error)}


# usage: uv run python -B tools/build/multi_zone_fixture.py; prints {case: {merged: MergeResult} | {rejected: message}}
if __name__ == '__main__':
    print(json.dumps({'merge': merge(), 'split list write': merge(split_list_write=True),
                      'union list write': merge(cue_list_write=True)}))
