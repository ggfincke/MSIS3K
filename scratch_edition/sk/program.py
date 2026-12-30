# scratch_edition/sk/program.py
# compose, adapt, compact and measure the stock Scratch &K campaign

import argparse
import copy
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any

from engine.core.maps import ZONES as CAMPAIGN_ZONES
from scratch_edition.sk import ACTS, ASSET_LIMIT, PROTOTYPE_ACTS, SAVE_LIMIT, SIMULATION_NAME, ZONE, compact

ROOT = Path(__file__).resolve().parents[2]
_TW_OPCODE_RE = re.compile(
    r'^(?:Gamepad_|localstorage_|xeltallivclipblend_|tw_|lms|ls_|runtime_|sensing_get_gamepad|argument_editor_)',
    re.IGNORECASE,
)


def sk_site_tier() -> dict[str, Any]:
    """Return the site fidelity tier tightened to the strict 5,000,000 / 10,000,000 SK limits."""
    tiers = json.loads((ROOT / 'tools/core/tiers.json').read_text(encoding='utf-8'))
    tier = copy.deepcopy(tiers['site'])
    tier['hostLimits'] = {
        **tier.get('hostLimits', {}),
        'assetBytes': ASSET_LIMIT - 1,
        'projectJsonSentBytes': SAVE_LIMIT,
    }
    return tier


def build_view() -> dict[str, Any]:
    """Build the stock Scratch view configured by scratch_edition.sk.characters.configure_view."""
    from engine.core.view import PROFILES
    from scratch_edition.sk import characters

    base = copy.deepcopy(PROFILES['scratch'])
    base['mhzCharacters'] = True
    view = characters.configure_view(base)
    if not isinstance(view, dict):
        raise ValueError('scratch_edition.sk.characters.configure_view must return a view dict')
    if view.get('runtimeTarget', {}).get('runtime') != 'scratch-official':
        raise ValueError('SK campaign view must target scratch-official runtime')
    if view.get('gamepad'):
        raise ValueError('SK campaign view must keep gamepad disabled')
    if not view.get('fencing'):
        raise ValueError('SK campaign view must keep fencing enabled for stock Scratch')
    if not view.get('mhzCharacters'):
        raise ValueError('SK campaign view must enable mhzCharacters')
    return view


def _ast_has_tw_opcode(node: Any) -> bool:
    if isinstance(node, list):
        return any(_ast_has_tw_opcode(item) for item in node)
    if isinstance(node, dict):
        op = node.get('opcode')
        if isinstance(op, str) and _TW_OPCODE_RE.match(op):
            return True
        return any(_ast_has_tw_opcode(v) for v in node.values())
    return False


def _signature(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def _only(positions):
    from engine.core.blocks import V, or_

    terms = [V.sk_running_zone.eq(position) for position in positions]
    while len(terms) > 1:
        terms = [or_(terms[i], terms[i + 1]) if i + 1 < len(terms) else terms[i] for i in range(0, len(terms), 2)]
    return terms[0]


def _statement_key(block):
    # align identical conditions and loop headers even if their inner actions differ
    if not block.get('opcode', '').startswith('control_') or 'inputs' not in block:
        return _signature(block)
    inputs = [{**slot, 'value': None} if slot['value']['valueKind'] == 'statementSequence' else slot
              for slot in block['inputs']]
    return _signature({**block, 'inputs': inputs})


def _shared_statement(blocks):
    first = next(iter(blocks.values()))
    if not first.get('opcode', '').startswith('control_'):
        return first
    inputs = list(first.get('inputs', []))
    for i, slot in enumerate(inputs):
        if slot['value']['valueKind'] == 'statementSequence':
            bodies = {k: b['inputs'][i]['value']['value']['blocks'] for k, b in blocks.items()}
            inputs[i] = {**slot, 'value': {**slot['value'], 'value': {'blocks': _variants(bodies)}}}
    return {**first, 'inputs': inputs} if inputs else first


def _variants(bodies):
    """Keep common statements once, selecting only the differing spans by the running clock."""
    from engine.core.blocks import when

    groups = {}
    for position, body in bodies.items():
        groups.setdefault(_signature(body), []).append(position)
    if len(groups) == 1:
        return next(iter(bodies.values()))
    # intersect common subsequences in source order. never hoist a statement over a zone-specific action
    first = next(iter(bodies.values()))
    keys = [_statement_key(block) for block in first]
    common = {i: {} for i in range(len(first))}
    for position, body in bodies.items():
        match = SequenceMatcher(None, keys, [_statement_key(block) for block in body], autojunk=False)
        at = {i + k: j + k for i, j, length in match.get_matching_blocks() for k in range(length)}
        common = {i: {**locations, position: at[i]} for i, locations in common.items() if i in at}
    starts = dict.fromkeys(bodies, 0)
    result = []
    for i, stops in [*common.items(), (None, {p: len(body) for p, body in bodies.items()})]:
        spans = {}
        for position, body in bodies.items():
            span = body[starts[position]:stops[position]]
            if span:
                spans.setdefault(_signature(span), ([], span))[0].append(position)
            starts[position] = stops[position] + 1
        for owners, span in spans.values():
            result.append(when(_only(owners), span))
        if i is not None:
            result.append(_shared_statement({k: bodies[k][offset] for k, offset in stops.items()}))
    return result


def _units(targets, category, count):
    from engine.core.blocks import when

    scripts = category == 'scripts'
    groups = {}
    for position, target in targets.items():
        for entry in target.get(category, []):
            file = entry['file']
            header = file['root']['hat'] if scripts else file['signature']
            # calls resolve by id. a zone's editor label can differ without changing arguments or warp
            if not scripts:
                header = {**header, 'parts': [part for part in header['parts'] if part['kind'] != 'label']}
            key = entry['id'], _signature(header)
            groups.setdefault(key, {})[position] = entry
    result, used = [], set()
    for (name, _), group in groups.items():
        merged = next(iter(group.values())).copy()
        merged['file'] = merged['file'].copy()
        if scripts:
            merged['file']['root'] = merged['file']['root'].copy()
        elif len({_signature(entry['file']['signature']) for entry in group.values()}) > 1:
            signature = merged['file']['signature']
            arguments = [part for part in signature['parts'] if part['kind'] != 'label']
            label = {'kind': 'label', 'text': name.replace('_', ' ')}
            merged['file']['signature'] = {**signature, 'parts': [label, *arguments]}
            merged.pop('editorComment', None)
        if name in used:
            if not scripts:
                raise ValueError(f'Conflicting procedure signatures for {name}')
            merged['id'] = f'{name}:{min(group)}'
        used.add(name)
        sources = {k: entry['file']['root'] if scripts else entry['file'] for k, entry in group.items()}
        bodies = {k: source.get('body', {}).get('blocks', []) for k, source in sources.items()}
        blocks = _variants(bodies)
        if scripts and len(group) != count and blocks:
            blocks = [when(_only(group), blocks)]
        if blocks:
            destination = merged['file']['root'] if scripts else merged['file']
            destination['body'] = {'blocks': blocks}
        result.append(merged)
    return result


def _sprite(targets, count):
    from engine.core.blocks import block, receive, stop
    from scratch_agent.composition import union_declarations

    target = next(iter(targets.values())).copy()
    name = target['name']
    if any(t.get('properties') != target.get('properties') for t in targets.values()):
        raise ValueError(f'Incompatible sprite properties for {name}')
    groups = [t.get('declarations', []) for t in targets.values()]
    locals_, _ = union_declarations(groups, list(map(str, targets)))
    for group in groups:
        for declaration in group:
            if _signature(declaration) != _signature(locals_[declaration['id']]):
                raise ValueError(f"Unresolved local change in {name}: {declaration['id']}")
    target['declarations'] = list(locals_.values())
    target['scripts'] = _units(targets, 'scripts', count)
    target['procedures'] = _units(targets, 'procedures', count)
    if name != SIMULATION_NAME:
        target['scripts'].append(receive(target['id'] + ':leave', 's3k_zone_clear', [
            stop('other scripts in sprite'), block('looks_hide'), block('control_delete_this_clone'),
        ]))
    return target


def _separate_map_loads(sim, zone, selected):
    """Give the geometry-dependent part of each engine loader its own relocatable entry."""
    from engine.core.blocks import call, procedure
    from engine.core.maps import zone_maps
    from scratch_agent.composition import field_declarations, iter_nodes

    load = next(entry for entry in sim['procedures'] if entry['id'] == 's3k_load_act')
    owners = iter(zone_maps(zone))
    found = []
    for node in list(iter_nodes(load)):
        if not (blocks := node.get('blocks')):
            continue
        indices = {field: i for i, block in enumerate(blocks) if block.get('opcode') == 'data_setvariableto'
                   for field in field_declarations(block, {'data_setvariableto'}, 'VARIABLE')}
        if 'stage_length' not in indices:
            continue
        # leave the zone's arbitrary loadExtra hook in its original native context
        start, stop = indices['stage_length'], indices['checkpoint_y'] + 1
        act = next(owners)['act']
        key = f'{zone}/{act}'
        if key in selected:
            name = 'sk_load_' + key.replace('-', '_').replace('/', '_')
            label = 'load ' + key.replace('/', ' map ')
            sim['procedures'].append(procedure(name, blocks[start:stop], label=label))
            blocks[start:stop] = [call(name)]
            found.append(key)
    if found != [key for key in selected if key.startswith(zone + '/')]:
        raise ValueError(f'Unexpected map loading sequence for {zone}: {found}')


def _clock(sim, zone, selected, position):
    from engine.core.blocks import V, broadcast, call, flag, receive, stop, when

    _separate_map_loads(sim, zone, selected)
    scripts = {entry['id']: entry for entry in sim['scripts']}
    # the outgoing renderer keeps its own variant until the handoff stops its clock
    del scripts['s3k_zone_entry'], scripts['s3k_clock']
    if position != 1:
        del scripts['s3k_clock_run']
    else:
        start = scripts['s3k_clock_run']['file']['root']['body']['blocks']
        start[:0] = [call('sk_reset_session'), call('s3k_zone_reset')]
        # sample after the title's key bindings are restored, before the first menu tick
        frame = next(i for i, block in enumerate(start) if block.get('opcode') == 'control_forever')
        start[frame:frame] = [call('s3k_input_reset'), call('s3k_menu_keys_record')]
    entry = scripts['s3k_zone_run']['file']['root']['body']['blocks']
    entry[:] = [b for b in entry if b.get('procedureId') != 's3k_zone_refill']
    # resolve the internal map before loading the lists needed by game_init
    fill = next(i for i, b in enumerate(entry) if b.get('procedureId') == 'obj_rows_fill')
    entry[fill] = call('sk_prepare_zone')
    # every act change, including a checkpoint crossing, rebuilds derived row columns from the new pages
    load = next(proc for proc in sim['procedures'] if proc['id'] == 's3k_load_act')
    body = load['file']['body']['blocks']
    body[:0] = [call('obj_rows_fill')]
    body.extend([call('s3k_input_reset'), call('s3k_menu_keys_record'),
                 V.z_prev.set(V.s3k_held_jump), V.x_prev.set(V.s3k_held_boost), V.down_prev.set(V.s3k_held_down)])
    if selected == PROTOTYPE_ACTS and zone == 'sky-sanctuary':
        begin = next(p for p in sim['procedures'] if p['id'] == 'begin_stage')
        body = begin['file']['body']
        body['blocks'] = [when(V.s3k_character.eq(3), body['blocks'], else_=[V.mode.set('title')])]
    sim['scripts'] = list(scripts.values())
    if position == 1:
        switch = [stop('other scripts in sprite'), V.sk_running_zone.set(V.s3k_zone_index),
                  broadcast('s3k_zone_start')]
        if selected == PROTOTYPE_ACTS:
            switch = [when(V.s3k_zone_index.eq(3) & ~V.s3k_character.eq(3), [
                V.s3k_zone_index.set(V.sk_running_zone), V.mode.set('title'), V.s3k_zone_carry.set(0),
            ], else_=switch)]
        # these two hats serve every zone, including re-entry from a later zone
        return [flag('s3k_clock', [V.sk_running_zone.set(1), broadcast('s3k_clock_start')]),
                receive('s3k_zone_entry', 's3k_zone_enter', switch)]
    return []


def _map_owner(zone, name):
    from engine.core.maps import BY_ID

    if match := re.match(r'act(\d+)_', name):
        return int(match[1])
    prefix = BY_ID[zone]['prefix']
    if match := re.match(prefix + r'(\d+)_', name):
        return int(match[1])
    if re.match(prefix + r'_(terrain|background|sky|cave|bg)(_|$)', name):
        return 1
    return None


def _row_values(values, metadata, act):
    """Keep absolute row ids, including shared pools, with holes for inactive placements."""
    ranges = metadata['rowRanges']
    if not values or len(values) != metadata['stateRows']:
        return values
    pool_end, pool_start = ranges['act1']['count'], ranges.get('act2', {}).get('start', 1)
    spans = [ranges[f'act{act}']]
    if act > 2:
        spans.append({'start': pool_start, 'count': pool_end - pool_start + 1})
    blank = '' if isinstance(values[0], str) else 0
    keep = [blank] * max(span['start'] + span['count'] - 1 for span in spans)
    for span in spans:
        start = span['start'] - 1
        stop = start + span['count']
        keep[start:stop] = values[start:stop]
    return keep


def _stage(stages, zones, fields, written):
    from engine.core.blocks import L, V, chunked, named, sub
    from engine.core.campaign import MULTI_SCALARS, ZONE_CARRIED
    from engine.objects.runtime import _COLUMNS
    from scratch_agent.composition import union_declarations

    groups = [stage['declarations'] for stage in stages]
    declarations, owners = union_declarations(groups, list(zones))
    by_zone = {zone: {d['id']: d for d in group} for zone, group in zip(zones, groups, strict=True)}
    resets, session = [], []

    def reset(name, value):
        if isinstance(value, bool):
            return V[name].set({'valueKind': 'literal', 'value': value})
        return V[name].set(sub(value, 0) if isinstance(value, (int, float)) else value)

    row_fields = {'obj_' + name for name in (*_COLUMNS, 'front', 'win_max_before', 'win_min_after', 'win_unload')}
    for name, decl in declarations.items():
        values = {k: by_zone[zone][name] for k, zone in enumerate(zones, 1) if name in by_zone[zone]}
        if decl['kind'] == 'variable' and name not in MULTI_SCALARS:
            if name in ZONE_CARRIED:
                session.append(reset(name, decl['initialValue']))
            else:
                resets.extend(_variants({k: [reset(name, d['initialValue'])] for k, d in values.items()}))
        if decl['kind'] != 'list':
            continue
        if not any(d['initialItems'] for d in values.values()):
            if name in written:
                resets.append(L[name].clear())
            continue
        specific = len(owners[name]) != len(zones) or len({_signature(d['initialItems']) for d in values.values()}) > 1
        if not specific and name not in written and not name.startswith(('obj_', 'act1_', 'act2_', 'act3_', 'water_')):
            continue
        for key, page in fields.items():
            zone, act = key.split('/')
            if name not in by_zone[zone] or _map_owner(zone, name) not in (None, int(act)):
                continue
            items = by_zone[zone][name]['initialItems']
            if name in row_fields:
                items = _row_values(items, zones[zone]['objects']['metadata'], int(act))
            page[decl['name']] = items
        declarations[name] = {**decl, 'initialItems': []}
    stage = {**stages[0], 'declarations': [*declarations.values(), named('sk_running_zone', 1)]}
    return stage, [*chunked('sk_reset_session', session), *chunked('s3k_zone_reset', resets)]


def _terrain_slots(stage, groups, fields, written):
    """Share one destination per immutable terrain column across mutually exclusive maps."""
    from engine.core.maps import BY_ID
    from scratch_agent.composition import rewrite_references

    prefixes = '|'.join(dict.fromkeys(BY_ID[key.split('/')[0]]['prefix'] for key in fields))
    pattern = re.compile(f'(?:{prefixes})[0-9]*_(terrain_(?:low|high)_.+)')
    aliases, keep = {}, {}
    for declaration in stage['declarations']:
        name = declaration['id']
        match = pattern.fullmatch(name)
        if not match or name in written or declaration['kind'] != 'list':
            keep[name] = declaration
            continue
        slot = 'sk_' + match[1]
        aliases[name] = slot
        keep[slot] = {**declaration, 'id': slot, 'name': slot, 'initialItems': []}
    for key, page in fields.items():
        for name in tuple(page):
            if name in aliases:
                slot = aliases[name]
                if slot in page:
                    raise ValueError(f'Duplicate {slot} on {key}')
                page[slot] = page.pop(name)
    stage['declarations'] = list(keep.values())
    rewrite_references(groups, declarations=aliases)


def _art_key(entry, resolution):
    pivot = entry['pivot']
    return (entry.get('rgbaSha256') or entry.get('sha256') or entry['path'], entry.get('width'), entry.get('height'),
            resolution or entry.get('bitmapResolution', 1), pivot['x'], pivot['y'])


def _frame_numbers(assignment, kept):
    slots = []
    for entry in assignment['entries']:
        key = _art_key(entry, assignment.get('bitmapResolution'))
        if key not in kept:
            kept[key] = len(kept) + 1, {**entry, 'name': 'frame-' + str(len(kept) + 1)}
        slots.append(kept[key][0])
    return slots


def _object_art(target, stage, slots):
    """Translate original slot numbers to the shared renderer, leaving the fencing costume alone."""
    from engine.core.blocks import L, input_, list_
    from scratch_agent.composition import blocks_with, references

    stage['declarations'].append(list_('sk_object_frames', slots))
    # a reused reporter can occur at more than one site
    seen = set()
    for node in blocks_with(target, {'looks_switchcostumeto'}):
        if id(node) in seen:
            continue
        seen.add(id(node))
        socket = next(slot for slot in node['inputs'] if slot['name'] == 'COSTUME')
        value = socket['value']
        if value.get('valueKind') == 'literal' and value['value'] in (0, '0'):
            continue
        if 's3k_fence_costume' not in references(value)[1]:
            socket['value'] = input_(L.sk_object_frames[value])


def _menu_art(name, held, groups, prefixes):
    from tools.build.multi_zone import media_union

    records, rows = [], {}
    for entries in held.values():
        costumes = []
        for entry in entries:
            record = {'name': entry['name'], 'image': list(_art_key(entry, None))}
            rows[id(record)] = entry
            costumes.append(record)
        records.append({'costumes': costumes, 'sounds': []})
    union = media_union(name, [groups[name][k] for k in held], records, [prefixes[k - 1] for k in held])
    return [{**rows[id(record)], 'name': renamed or record['name']} for record, renamed in union['costumes']]


def _media(zones, groups, stages):
    from engine.core.maps import BY_ID

    assignments, fenced, shortened, indexed = {}, {}, {}, {}
    for position, (zone, parts) in enumerate(zones.items(), 1):
        actors, world = parts['objects'], parts['presentation']
        for name in [*world['fencedTargets'], *actors['fencedTargets']]:
            fenced[name] = None
        for name in [*world['compactTargets'], *actors['compactTargets']]:
            shortened[name] = None
        for assignment in world['media']:
            name = assignment['targetName']
            resolution = assignment.get('bitmapResolution')
            rows = assignments.setdefault(name, {}).setdefault(position, [])
            for entry in assignment['entries']:
                rows.append({**entry, 'bitmapResolution': resolution or entry.get('bitmapResolution', 1)})
        stage = stages[position - 1]
        for kind in ('media', 'giantMedia'):
            assignment = actors[kind]
            name = assignment['targetName']
            slots = _frame_numbers(assignment, indexed.setdefault(name, {}))
            if kind == 'media':
                _object_art(groups[name][position], stage, slots)
            else:
                # giant ring draws index the two palette-aware tables directly
                shortened[name] = None
                for decl in stage['declarations']:
                    if decl['id'] in ('s3k_giant_frames', 's3k_giant_flash'):
                        decl['initialItems'] = [slots[index - 1] for index in decl['initialItems']]

    media = [{'targetName': name, 'entries': [entry for _, entry in frames.values()], 'bitmapResolution': 2}
             for name, frames in indexed.items()]
    prefixes = [BY_ID[zone]['prefix'] for zone in zones]
    for name, held in assignments.items():
        if name in ('S3K Menu', 'S3K Menu Front', 'S3K Code'):
            art = _menu_art(name, held, groups, prefixes)
        else:
            by_name = {}
            for entries in held.values():
                for entry in entries:
                    other = by_name.setdefault(entry['name'], entry)
                    if _art_key(entry, None) != _art_key(other, None):
                        raise ValueError(f"Conflicting stock art for {name}/{entry['name']}")
            art = list(by_name.values())
        media.append({'targetName': name, 'entries': art})
    numbered = next(reversed(zones.values()))['presentation']['numberedCostumes']['sonic']
    return {'media': media, 'fencedTargets': list(fenced), 'compactTargets': list(shortened),
            'sonicCostumes': numbered}


def _local_tables(groups, stages):
    """Page differing sprite tables through the stage without changing the owning sprite's logic."""
    from scratch_agent.composition import rewrite_references

    for targets in groups.values():
        tables = {}
        for position, target in targets.items():
            for decl in target.get('declarations', []):
                if decl['kind'] == 'list':
                    tables.setdefault(decl['id'], {})[position] = decl
        for name, group in tables.items():
            if len({_signature(decl) for decl in group.values()}) < 2:
                continue
            for k, decl in group.items():
                target = targets[k]
                key = f"sk_{target['id']}_{name}"
                target['declarations'].remove(decl)
                rewrite_references(target, declarations={name: key})
                stages[k - 1]['declarations'].append({**decl, 'id': key, 'name': key})


# the toolkit's strict json scanner counts open containers, including the root
MAX_UNIT_DEPTH = 128
# containers around a procedure's first block, around each nested body & inside a call w/ its return check
_BODY_DEPTH, _NEST_DEPTH, _CALL_DEPTH = 3, 6, 13
_ID_PREFIX = re.compile(r'^(?:(?:' + '|'.join(zone['prefix'] for zone in CAMPAIGN_ZONES) + r'|s3k|obj|sk|is)[_-])+')


@dataclass(frozen=True)
class _Place:
    """Where a statement sequence sits in its unit."""

    # json containers open around it
    depth: int
    # nothing in the unit runs after it
    last: bool
    # each enclosing if's condition & whether it holds there, outermost first
    guards: tuple[tuple[dict, bool], ...]


@dataclass(frozen=True)
class _Unit:
    """A script or procedure being bounded, with what its helpers inherit."""

    entry: dict
    # the merged unit's label starts each helper's name, & its call name decides how helpers compile
    label: str
    owner: str
    parameters: dict[str, dict]
    warp: bool
    guards: tuple[tuple[dict, bool], ...] = ()
    # its stops already record an early return
    flagged: bool = False


def _json_depth(value):
    if isinstance(value, (dict, list)):
        return 1 + max(map(_json_depth, value.values() if isinstance(value, dict) else value), default=0)
    return 0


def _blocks_depth(blocks):
    return max(map(_json_depth, blocks), default=0)


def _bodies(block):
    """List each statement sequence nested in a block, with the if condition that settles whether it runs."""
    slots = {slot['name']: slot['value'] for slot in block.get('inputs', ())}
    ifs = block.get('opcode') in ('control_if', 'control_if_else') and 'CONDITION' in slots
    return [(value['value']['blocks'], ((slots['CONDITION'], name == 'SUBSTACK'),) if ifs else ())
            for name, value in slots.items() if value['valueKind'] == 'statementSequence']


def _with_bodies(block, bodies):
    # rebuild a block around new nested sequences, in the order _bodies listed them
    if not bodies:
        return block
    bodies = iter(bodies)
    return {**block, 'inputs': [
        {**slot, 'value': {**slot['value'], 'value': {'blocks': next(bodies)}}}
        if slot['value']['valueKind'] == 'statementSequence' else slot for slot in block['inputs']]}


def _own_depth(block):
    return _json_depth(_with_bodies(block, [[] for _ in _bodies(block)]))


def _is_return(block):
    return block.get('opcode') == 'control_stop' and block['fields'][0]['value']['value'] == 'this script'


def _tested(condition):
    """Split a condition's plain tests into the variable or list each reads and the value it needs."""
    node = condition['value'] if condition['valueKind'] == 'block' else {}
    values = [slot['value'] for slot in node.get('inputs', ())]
    if node.get('opcode') == 'operator_and':
        return [test for value in values for test in _tested(value)]
    if node.get('opcode') not in ('operator_equals', 'operator_gt'):
        return []
    left = values[0]['value'] if values[0]['valueKind'] == 'block' else {}
    if left.get('opcode') not in ('data_variable', 'data_itemoflist'):
        return []
    needed = values[1]['value'] if node['opcode'] == 'operator_equals' and values[1]['valueKind'] == 'literal' else None
    return [(left['fields'][0]['value']['value']['id'], needed)]


def _required(guards, name):
    # the closest plain test of one variable. a test inside a longer condition is an exception, not a subject
    return next((tests[0][1] for condition, holds in reversed(guards) if holds and len(tests := _tested(condition)) == 1
                 and tests[0][0] == name and type(tests[0][1]) is int), None)


def _topics(guards):
    """Describe the enclosing ifs, closest first, for a helper with no object kind of its own."""
    topics = []
    for condition, holds in reversed(guards):
        tests = _tested(condition)
        # one failed test out of several doesn't say which one failed
        for name, needed in tests if holds or len(tests) == 1 else ():
            if name in ('sk_running_zone', 'obj_current_kind_id') or name.startswith('obj_gate_'):
                continue
            state = isinstance(needed, str) and needed.replace('_', '').isalpha()
            topics.append(('' if holds == (needed != 0) else 'without ') + _words(needed if state else name))
    return topics


def _words(name):
    return ' '.join(re.split(r'[_-]+', _ID_PREFIX.sub('', name)))


def _call_name(signature):
    placeholders = {'boolean': '%b', 'number': '%n', 'stringOrNumber': '%s'}
    tokens = [part['text'] if part['kind'] == 'label' else placeholders[part['parameterType']]
              for part in signature['parts']]
    return ' '.join(tokens)


class _DepthBounder:
    """Move over-deep statement sequences of one sprite into helper blocks, without changing what runs."""

    def __init__(self, target, kinds, limit, taken):
        self.target, self.kinds, self.taken = target, kinds, taken
        # split a nested if early, but allow an indivisible reporter to use the full depth at the root
        self.limit = min(limit, MAX_UNIT_DEPTH)
        self.split_at = min(self.limit, MAX_UNIT_DEPTH - _NEST_DEPTH)
        self.names = {_call_name(entry['file']['signature']) for entry in target['procedures']}
        self.added, self.reused, self.owners = [], {}, {}
        self.returned = None

    def bound(self):
        """Bound every unit, then map each helper's call name to the call name of the unit it came from."""
        procedures = [part for entry in self.target['procedures'] for part in (entry, *self._bound_entry(entry))]
        procedures.extend(part for entry in self.target['scripts'] for part in self._bound_entry(entry))
        self.target['procedures'] = procedures
        return self.owners

    def _bound_entry(self, entry):
        if _json_depth(entry['file']) <= self.split_at:
            return []
        self.added = []
        file = entry['file']
        if 'root' in file:
            label = _words(entry['id'].replace(':', '_'))
            self._reduce(_Unit(entry, label, label, {}, False))
        else:
            signature = file['signature']
            label = ' '.join(part['text'] for part in signature['parts'] if part['kind'] == 'label')
            parameters = {part['localKey']: part for part in signature['parts'] if part['kind'] == 'parameter'}
            self._reduce(_Unit(entry, label, _call_name(signature), parameters, signature['warp']))
        for part in (entry, *self.added):
            if (depth := _json_depth(part['file'])) > self.limit:
                raise ValueError(f"{self.target['name']}/{part['id']} is still {depth} deep, over {self.limit}")
        return self.added

    def _reduce(self, unit):
        script = 'root' in unit.entry['file']
        holder = unit.entry['file']['root'] if script else unit.entry['file']
        place = _Place(_BODY_DEPTH + script, True, unit.guards)
        holder['body'] = {'blocks': self._fit(unit, holder['body']['blocks'], place)}

    def _fit(self, unit, blocks, place):
        """Replace the bodies that are too deep where they stand, keeping every block in order."""
        result = []
        for i, block in enumerate(blocks):
            last = place.last and i == len(blocks) - 1
            if place.depth + _json_depth(block) <= self.split_at:
                result.append(block)
            elif place.depth > _BODY_DEPTH and place.depth + _own_depth(block) > self.split_at:
                result.extend(self._hoist(unit, [block], replace(place, last=last)))
            else:
                result.append(self._fit_bodies(unit, block, replace(place, last=last)))
        return result

    def _fit_bodies(self, unit, block, place):
        # work after a loop's last block includes its next pass, so only an if passes on the final position
        last = place.last and block.get('opcode') in ('control_if', 'control_if_else')
        bodies = []
        for blocks, guard in _bodies(block):
            inner = _Place(place.depth + _NEST_DEPTH, last, (*place.guards, *guard))
            if inner.depth + _blocks_depth(blocks) > self.split_at:
                blocks = (self._hoist if self._cuts(blocks, inner) else self._fit)(unit, blocks, inner)
            bodies.append(blocks)
        return _with_bodies(block, bodies)

    def _cuts(self, blocks, place):
        # nested helpers handle the rest once no deeper body would leave room for a call
        if place.depth + _NEST_DEPTH + _CALL_DEPTH > self.split_at:
            return True
        if _BODY_DEPTH + _blocks_depth(blocks) > self.split_at:
            return False
        # one object's behavior reads better as a block than the group it was dispatched from
        return _required(place.guards, 'obj_current_kind_id') is not None or not self._meets_kind(blocks, place.depth)

    def _meets_kind(self, blocks, depth):
        return any(depth + _json_depth(block) > self.split_at and any(
            _required(guard, 'obj_current_kind_id') is not None or self._meets_kind(body, depth + _NEST_DEPTH)
            for body, guard in _bodies(block)) for block in blocks)

    def _hoist(self, unit, blocks, place):
        """Return the call that stands in for a sequence, plus the check that repeats its early return."""
        from engine.core.blocks import V, stop, when
        from scratch_agent.composition import iter_nodes

        flagged = any(map(_is_return, iter_nodes(blocks))) and (unit.flagged or not place.last)
        if flagged and not unit.flagged:
            blocks = self._record_returns(blocks)
        used = {node['parameterId'] for node in iter_nodes(blocks) if node.get('nodeKind') == 'parameterReporter'}
        if unknown := used - unit.parameters.keys():
            raise ValueError(f"Unknown parameters in {unit.entry['id']}: {sorted(unknown)}")
        parameters = {key: part for key, part in unit.parameters.items() if key in used}
        helper = self._helper(replace(unit, parameters=parameters, guards=place.guards, flagged=flagged), blocks)
        calls = [{'nodeKind': 'procedureCall', 'procedureId': helper, 'arguments': [
            {'parameterId': key, 'value': {'valueKind': 'block', 'value': {
                'nodeKind': 'parameterReporter', 'parameterId': key}}} for key in parameters]}]
        if flagged and not place.last:
            returned = V[self._return_flag()]
            calls.append(when(returned.eq(1), [*([] if unit.flagged else [returned.set(0)]), stop('this script')]))
        return calls

    def _record_returns(self, blocks):
        from engine.core.blocks import V

        result = []
        for block in blocks:
            if _is_return(block):
                result.append(V[self._return_flag()].set(1))
            result.append(_with_bodies(block, [self._record_returns(body) for body, _ in _bodies(block)]))
        return result

    def _return_flag(self):
        if self.returned is None:
            self.returned = self.target['id'] + ':sk_early_return'
            self.target['declarations'].append({
                'id': self.returned, 'kind': 'variable', 'name': 'sk early return', 'initialValue': 0})
        return self.returned

    def _helper(self, unit, blocks):
        """Add a helper block, or find the one this unit already made from the same blocks."""
        from scratch_agent.composition import iter_nodes

        aliases = {node['localAlias'] for node in iter_nodes(blocks) if 'localAlias' in node}
        notes = unit.entry.pop('editorAnchoredComments', [])
        moved = [note for note in notes if note['anchor'] in aliases]
        if len(moved) < len(notes):
            unit.entry['editorAnchoredComments'] = [note for note in notes if note not in moved]
        key = _signature([unit.owner, list(unit.parameters.values()), unit.warp, blocks, moved])
        if key not in self.reused:
            signature = {'parts': [{'kind': 'label', 'text': ''}, *unit.parameters.values()], 'warp': unit.warp}
            name = self._name(unit, blocks, signature)
            entry = {'id': name, 'file': {'schemaVersion': 2, 'kind': 'procedure', 'signature': signature,
                                          'body': {'blocks': blocks}}}
            if moved:
                entry['editorAnchoredComments'] = moved
            self.reused[key] = name
            self.owners[_call_name(signature)] = unit.owner
            self.added.append(entry)
            self._reduce(replace(unit, entry=entry))
        return self.reused[key]

    def _name(self, unit, blocks, signature):
        """Label a helper by its owner, zone and object kind, or by what its closest guard tests."""
        from scratch_agent.composition import references

        zone = _required(unit.guards, 'sk_running_zone')
        kind = _required(unit.guards, 'obj_current_kind_id')
        held = {names[kind - 1] if kind and kind <= len(names) else None
                for names in ([self.kinds[zone - 1][1]] if zone else [names for _, names in self.kinds])}
        # without a zone, a kind number only means one thing if every zone gives it the same name
        subject = held.pop() if len(held) == 1 else None
        topics = _topics(unit.guards) + [_words(name) for name in sorted(references(blocks)[0])] or ['steps']
        base = [unit.label, *([_words(self.kinds[zone - 1][0])] if zone else []), *([_words(subject)] if subject else [])]
        choices = [' '.join(base)] if subject else []
        choices += [' '.join([*base, topic]) for topic in topics]
        choices += [f'{choices[0]} {i}' for i in range(2, len(self.names) + 3)]
        for label in choices:
            signature['parts'][0]['text'] = label
            name = re.sub(r'\W+', '_', label)
            if name not in self.taken and _call_name(signature) not in self.names:
                self.taken.add(name)
                self.names.add(_call_name(signature))
                return name
        raise ValueError(f'No free helper name for {unit.label}')


def bound_unit_depths(definitions, kinds, *, limit=MAX_UNIT_DEPTH):
    """Keep every unit under the toolkit's nesting limit, returning each target's helper owners by call name.

    kinds pairs each running zone, in order, with its object kind names.
    """
    taken = {entry['id'] for target in definitions for key in ('scripts', 'procedures') for entry in target[key]}
    return {target['name']: _DepthBounder(target, kinds, limit, taken).bound() for target in definitions}


def _validate_workspace(definitions):
    from scratch_agent.composition import Unit, check_unique, unresolved

    globals_ = {decl['id'] for decl in definitions[0]['declarations']}
    check_unique(((target['id'], target['name']) for target in definitions), 'target')
    for target in definitions:
        declared = globals_ | {d['id'] for d in target.get('declarations', [])}
        units = [Unit(target['name'], entry['id'], entry['file']) for key in ('scripts', 'procedures')
                 for entry in target[key]]
        check_unique(((unit.id, target['name']) for unit in units), 'workspace unit')
        defined = {proc['id'] for proc in target['procedures']}
        if issues := unresolved(units, defined, declared):
            raise ValueError(f"{target['name']} has unresolved references: {[i.ref for i in issues[:10]]}")


def _assemble(archive, selected):
    from engine import compose
    from engine.core.blocks import V, block, call, procedure, when
    from engine.presentation.stage import clone, hide
    from scratch_agent.composition import field_declarations, resolve_refs
    from tools.build.multi_zone import LIST_WRITES

    zones, selector = archive['zones'], archive['zoneSelect']
    stages, groups, hats = [], {}, []
    for position, (zone, parts) in enumerate(zones.items(), 1):
        plan = compose.assembly(parts, {'id': 'sk_simulation', 'name': SIMULATION_NAME})
        stage, *targets = resolve_refs(plan['definitions'], parts)
        stages.append(stage)
        hats.extend(_clock(targets[-1], zone, selected, position))
        for target in targets:
            groups.setdefault(target['name'], {})[position] = target
    art = _media(zones, groups, stages)
    _local_tables(groups, stages)
    fields = {key: {} for key in selected}
    written = field_declarations(groups, LIST_WRITES, 'LIST')
    # the code picker keeps its glyphs until the next session
    written.discard('s3k_code_entry')
    kinds = [(zone, next(d['initialItems'] for d in stage['declarations'] if d['id'] == 'obj_kind_names'))
             for zone, stage in zip(zones, stages, strict=True)]
    stage, resets = _stage(stages, zones, fields, written)
    _terrain_slots(stage, groups, fields, written)
    merged = [_sprite(targets, len(zones)) for targets in groups.values()]
    simulation = next(t for t in merged if t['name'] == SIMULATION_NAME)
    simulation['scripts'][:0] = hats
    simulation['procedures'].extend(resets)
    simulation['procedures'].append(procedure('sk_prepare_zone', [call('obj_rows_fill')],
                                              warp=False, label='prepare zone data'))
    overlay = selector['target']
    # the old clone deletes itself. only the template renews it, without a second competing clear hat
    renew = next(entry for entry in overlay['procedures'] if entry['id'] == 's3k_zone_select_renew_warp')
    renew['file']['body']['blocks'] = [hide(), when(V.s3k_zone_select_clone, [block('control_delete_this_clone')],
                                                  else_=[clone()])]
    art['media'].append(selector['media'])
    definitions = [stage, *merged, overlay]
    owners = bound_unit_depths(definitions, kinds)[SIMULATION_NAME]
    _validate_workspace(definitions)
    for definition in definitions:
        if _ast_has_tw_opcode(definition):
            raise ValueError('Unexpected extension in stock target ' + definition['name'])
    pools = {key: zones[zone]['presentation']['cloneBudget']['act' + act] for key in selected
             for zone, act in [key.split('/')]}
    audio = [{key: parts['audio'][key] for key in ('sounds', 'mediaAssignments', 'mapping')}
             for parts in zones.values()]
    # the packer adds these to the compiled project, & compaction takes them off again
    return {'definitions': definitions, 'audio': audio, **art}, {
        'skMapFields': fields, 'skClonePools': pools, 'skHelperOwners': owners}


def compile_plain_campaign(work_dir: Path, *, prototype=False) -> tuple[dict, dict[str, bytes]]:
    """Assemble a single stock workspace with private map data kept outside the compiler."""
    from engine import compose
    from scratch_edition.sk import characters

    selected = PROTOTYPE_ACTS if prototype else ACTS
    held = list(dict.fromkeys(key.split('/')[0] for key in selected))
    view = build_view()
    if prototype:
        # composition still sees both sanctuary routes, but only one has a loadable page
        view['codeEntryMaps'] = selected
    work_dir = work_dir.resolve()
    archive = compose.multi_archive(held, view, [1, 2], sk_site_tier(), str(work_dir / 'ui'))
    workspace, extras = _assemble(archive, selected)
    sources = work_dir / 'compose'
    compose.write_composed(workspace, sources, 'composition.json')
    compose.write_reads(sources)
    metadata = {'zone': ZONE, 'view': view, 'pools': extras['skClonePools'], 'prototype': prototype, 'zones': held}
    (sources / 'sk-build-meta.json').write_text(json.dumps(metadata))
    compiled = work_dir / 'compiled'
    # its asset report goes to stderr, so --json leaves only the metrics on stdout
    subprocess.run(['node', 'tools/compact/pack-sk.ts', '--compile-source', str(sources), str(compiled),
                    *(['--prototype'] if prototype else [])],
                   cwd=ROOT, check=True, stdout=sys.stderr)
    project = json.loads((compiled / 'project.json').read_bytes())
    assets = {item['md5ext']: (compiled / item['md5ext']).read_bytes() for target in project['targets']
              for item in [*target['costumes'], *target['sounds']]}
    characters.adapt_project(project, assets)
    project.update(extras)
    return project, assets


def build_project(*, write_artifacts=False, work_dir=None, target_budget=4_300_000, prototype=False):
    if prototype and write_artifacts:
        raise ValueError('The prototype cannot replace full campaign records')
    if work_dir is None:
        with TemporaryDirectory(prefix='msis3-sk-build-') as tmp:
            return build_project(write_artifacts=write_artifacts, work_dir=Path(tmp), target_budget=target_budget,
                                 prototype=prototype)
    project, assets = compile_plain_campaign(work_dir, prototype=prototype)
    result = compact.compact_project(project, assets, write_files=write_artifacts, target_budget=target_budget)
    return result.project, result.assets, result.metrics


def measure(project, assets, metrics=None):
    return metrics if metrics is not None else compact.project_metrics(project, assets)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Compile and measure the stock Scratch lock-on campaign')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--extract', action='store_true')
    parser.add_argument('--prototype', action='store_true', help='Only Mushroom Hill, Flying Battery and Sanctuary map 2')
    parser.add_argument('--measure', action='store_true')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--target-budget', type=int, default=4_300_000)
    args = parser.parse_args(argv)
    if args.extract and args.prototype:
        parser.error('Prototype builds cannot overwrite campaign records')
    if args.output:
        from scratch_edition.sk import verification
        verification.build(args.output.absolute(), extract=args.extract, target_budget=args.target_budget,
                           prototype=args.prototype)
        return
    _, _, metrics = build_project(write_artifacts=args.extract, target_budget=args.target_budget,
                                  prototype=args.prototype)
    if args.json:
        print(json.dumps(metrics, indent=2))
    else:
        print('Prototype' if args.prototype else 'Campaign', 'candidate')
        for key in ('projectJsonBytes', 'estimatedVmFreshBytes', 'estimatedVmByMap', 'assetCount', 'largestAsset',
                    'maxListLength'):
            print(key, metrics[key])


if __name__ == '__main__':
    import os
    from runpy import run_path

    launcher = ROOT / 'tools/verify/coordinator.py'
    scope = run_path(str(launcher))['allocation']()
    if scope is None:
        os.execv(sys.executable, [sys.executable, '-B', str(launcher), 'python', *sys.orig_argv[1:]])
    if scope != os.environ.get('MSIS3_SCOPE') or not os.environ.get('MSIS3_DEADLINE_MS'):
        raise SystemExit('Missing MSIS3 workload allocation')
    main()
