# scratch_edition/sk/compact.py
# stock-Scratch sanitizer, list offloader, bytecode compactor, ID compactor and save-size estimator for &K

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from scratch_edition import blocks as B
from scratch_edition.sk import (
    ACTS, ASSET_LIMIT, COMPILER_LIST_LIMIT, LIST_LIMIT, MAX_RECORD_BYTES, PROTOTYPE_ACTS, SAVE_LIMIT, SIMULATION_NAME,
)
from scratch_edition.sk import bytecode as BC, content, runtime, stored

_TW_OPCODE_RE = re.compile(
    r'^(?:Gamepad_|localstorage_|xeltallivclipblend_|tw_|lms|ls_|runtime_|sensing_get_gamepad|argument_editor_)',
    re.IGNORECASE,
)
_TW_SETTINGS_MARKER = '// _twconfig_'
CLONE_LIMIT = 300
PAGE_BUFFER_ITEMS = 2048
# small lists stay inline on Stage so tiny config/code tables avoid loader overhead
MIN_OFFLOAD_ITEMS = 32
MIN_OFFLOAD_BYTES = 256
# Scratch VM vm.toJSON() restores omitted empty inputs/fields & topLevel:false on every non-array block
_RESTORED_KEYS = (
    ('inputs', len('"inputs":{},')),
    ('fields', len('"fields":{},')),
    ('topLevel', len('"topLevel":false,')),
)


@dataclass(frozen=True)
class CompactResult:
    """Compacted stock-Scratch project, verified assets, optical records & size metrics."""

    project: dict
    assets: dict[str, bytes]
    sheets: tuple[stored.Sheet, ...]
    metrics: dict[str, Any]


# --- 1. stock-Scratch sanitization (strip any TurboWarp extensions/opcodes/settings) ---


def _is_tw_opcode(opcode: Any) -> bool:
    return isinstance(opcode, str) and bool(_TW_OPCODE_RE.match(opcode))


def _subtree(blocks: dict, root_id: str) -> set[str]:
    children: dict[str, list[str]] = {}
    for bid, blk in blocks.items():
        if isinstance(blk, dict) and blk.get('parent'):
            children.setdefault(blk['parent'], []).append(bid)
    found: set[str] = set()
    stack = [root_id]
    while stack:
        cur = stack.pop()
        if cur in found:
            continue
        found.add(cur)
        stack.extend(children.get(cur, ()))
    return found


def _unlink_statement(blocks: dict, bid: str) -> None:
    blk = blocks.get(bid)
    if not isinstance(blk, dict):
        return
    parent_id = blk.get('parent')
    next_id = blk.get('next')
    if parent_id and parent_id in blocks and isinstance(blocks[parent_id], dict):
        parent = blocks[parent_id]
        if parent.get('next') == bid:
            parent['next'] = next_id
        else:
            for key, slot in list((parent.get('inputs') or {}).items()):
                if isinstance(slot, list) and len(slot) >= 2 and slot[1] == bid:
                    if next_id is not None:
                        slot[1] = next_id
                    else:
                        del parent['inputs'][key]
    if next_id and next_id in blocks and isinstance(blocks[next_id], dict):
        blocks[next_id]['parent'] = parent_id
    # remove statement and any child input/shadow subtrees (not next_id)
    blk['next'] = None
    for sub_id in _subtree(blocks, bid):
        blocks.pop(sub_id, None)


def _replace_reporter(blocks: dict, bid: str) -> None:
    blk = blocks.get(bid)
    if not isinstance(blk, dict):
        return
    opcode = blk.get('opcode', '')
    parent_id = blk.get('parent')
    is_bool = opcode in {'Gamepad_gamepadConnected', 'Gamepad_buttonDown'}
    if parent_id and parent_id in blocks and isinstance(blocks[parent_id], dict):
        parent = blocks[parent_id]
        for key, slot in list((parent.get('inputs') or {}).items()):
            if isinstance(slot, list) and len(slot) >= 2 and slot[1] == bid:
                if is_bool:
                    del parent['inputs'][key]
                else:
                    default = [4, 0] if opcode.startswith('Gamepad_') else [10, '']
                    parent['inputs'][key] = [1, default]
    for sub_id in _subtree(blocks, bid):
        blocks.pop(sub_id, None)


def sanitize_stock_scratch(project: dict) -> dict[str, int]:
    """Remove all TurboWarp-only extension blocks, metadata and config comments from project."""
    removed_blocks = 0
    removed_comments = 0
    for target in project.get('targets', ()):
        blocks = target.get('blocks') or {}
        tw_ids = [bid for bid, blk in list(blocks.items()) if isinstance(blk, dict) and _is_tw_opcode(blk.get('opcode'))]
        for bid in tw_ids:
            if bid not in blocks:
                continue
            blk = blocks[bid]
            op = blk.get('opcode', '')
            if op in {'localstorage_get', 'Gamepad_gamepadConnected', 'Gamepad_buttonDown',
                      'Gamepad_buttonValue', 'Gamepad_axisValue', 'Gamepad_axisDirection', 'Gamepad_axisMagnitude'}:
                _replace_reporter(blocks, bid)
            else:
                _unlink_statement(blocks, bid)
            removed_blocks += 1
        comments = target.get('comments') or {}
        for cid in [k for k, c in list(comments.items()) if isinstance(c, dict) and _TW_SETTINGS_MARKER in str(c.get('text', ''))]:
            comments.pop(cid, None)
            removed_comments += 1

    project.pop('extensionURLs', None)
    project.pop('extensionStorage', None)
    uses_pen = any(
        isinstance(blk, dict) and str(blk.get('opcode', '')).startswith('pen_')
        for target in project.get('targets', ())
        for blk in (target.get('blocks') or {}).values()
    )
    project['extensions'] = ['pen'] if uses_pen else []
    return {'removedBlocks': removed_blocks, 'removedComments': removed_comments}


# --- 2. list classification & offloading ---


def _can_pack_list(values: list) -> bool:
    if not values or len(values) > LIST_LIMIT:
        return False
    if all(isinstance(v, str) for v in values):
        return all(len(v) <= stored.TEXT_LIMIT and all(32 <= ord(ch) < 127 for ch in v) for v in values)
    if all(type(v) in (int, float) for v in values):
        return True
    return False


def _stage_list_readers(project: dict) -> dict[str, set[str]]:
    """Map every Stage list name to the set of target names whose blocks reference it."""
    stage = next(t for t in project['targets'] if t.get('isStage'))
    readers: dict[str, set[str]] = {name: set() for _, (name, _) in (stage.get('lists') or {}).items()}
    for target in project['targets']:
        tname = target['name']
        for blk in (target.get('blocks') or {}).values():
            if isinstance(blk, list):
                if len(blk) >= 2 and blk[0] == 13 and blk[1] in readers:
                    readers[blk[1]].add(tname)
                continue
            if not isinstance(blk, dict):
                continue
            field = (blk.get('fields') or {}).get('LIST')
            if isinstance(field, list) and field and field[0] in readers:
                readers[field[0]].add(tname)
            for slot in (blk.get('inputs') or {}).values():
                if isinstance(slot, list):
                    for part in slot[1:]:
                        if isinstance(part, list) and len(part) >= 2 and part[0] == 13 and part[1] in readers:
                            readers[part[1]].add(tname)
    return readers


def _bytes(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode())


def _clone_bounds(pools, maps):
    if not isinstance(pools, dict) or pools.keys() != maps.keys():
        raise ValueError('Expected a presentation clone budget for every held map')
    totals = {}
    for key, counts in pools.items():
        if not isinstance(counts, dict) or any(type(n) is not int or n < 0 for n in counts.values()):
            raise ValueError(f'Invalid clone pools for {key}')
        if not {'hud', 'results', 'lives', 'code', 'options', 'total'} <= counts.keys():
            raise ValueError(f'Missing presentation pools for {key}')
        if sum(n for name, n in counts.items() if name != 'total') != counts['total']:
            raise ValueError(f'Incorrect clone total for {key}')
        # reserve four attacking birds even when stamped. other stamped effects need no clones
        totals[key] = counts['total'] + 4
    result = {}
    for key, count in totals.items():
        # zone_clear waits for prior sprites. reloads can overlap any previous pool in the same zone
        zone = key.split('/')[0]
        overlap = max(n for other, n in totals.items() if other.startswith(zone + '/'))
        peak = count + overlap + 2 + 1
        if peak > CLONE_LIMIT:
            raise ValueError(f'{key} needs up to {peak} clones')
        result[key] = {'pools': pools[key], 'active': count, 'transition': overlap, 'selector': 2,
                       'simulations': 1, 'total': peak}
    return result


def _shared_constants(project, maps):
    # only promote immutable data present on every page. writable fields need their pristine copy on each reload
    writes = {'data_addtolist', 'data_deleteoflist', 'data_deletealloflist', 'data_insertatlist', 'data_replaceitemoflist'}
    names = set.intersection(*(set(fields) for fields in maps.values()))
    for target in project['targets']:
        for block in target['blocks'].values():
            if isinstance(block, dict) and block.get('opcode') in writes:
                names.discard(block['fields']['LIST'][0])
    shared = {}
    for name in sorted(names):
        values = next(iter(maps.values()))[name]
        if values and all(fields[name] == values for fields in maps.values()):
            shared[name] = values
            for fields in maps.values():
                del fields[name]
    return shared


def _classify_and_extract_lists(project, sim_target):
    """Page the assembly's indexed map values and keep shared data in one archive."""
    maps = project.pop('skMapFields')
    if tuple(maps) not in (ACTS, PROTOTYPE_ACTS) or any(not fields for fields in maps.values()):
        raise ValueError('Expected complete, ordered &K map pages or the explicit prototype')
    stage = next(t for t in project['targets'] if t.get('isStage'))
    declarations = {name: lid for lid, (name, _) in stage['lists'].items()}
    if len(declarations) != len(stage['lists']):
        raise ValueError('Ambiguous Stage list name')
    paged, localized = set(), set()
    readers = _stage_list_readers(project)
    for monitor in project.get('monitors', ()):
        if monitor.get('id') in stage['lists']:
            readers[stage['lists'][monitor['id']][0]].add(stage['name'])
    for key, fields in maps.items():
        for name, values in fields.items():
            if name not in declarations or stage['lists'][declarations[name]][1] != []:
                raise ValueError(f'{key}: expected empty Stage destination {name}')
            if not isinstance(values, list) or (values and not _can_pack_list(values)):
                raise ValueError(f'{key}: invalid optical list {name}')
            paged.add(name)
    shared = _shared_constants(project, maps)
    promoted = len(shared)
    for lid, (name, values) in list(stage['lists'].items()):
        if name not in paged:
            if len(values) <= MIN_OFFLOAD_ITEMS and _bytes(values) <= MIN_OFFLOAD_BYTES:
                continue
            if not _can_pack_list(values):
                continue
            shared[name] = values
        stage['lists'][lid][1] = []
        if readers[name] <= {sim_target['name']}:
            if name in dict(sim_target['lists'].values()) or lid in sim_target['lists']:
                raise ValueError(f'Duplicate simulation list {name}')
            sim_target['lists'][lid] = stage['lists'].pop(lid)
            localized.add(name)

    def stage_bytes(fields):
        return sum(_bytes(values) - 2 for name, values in fields.items() if name not in localized)

    common = stage_bytes(shared)
    lengths = {name: len(values) for name, values in shared.items()}
    for fields in maps.values():
        for name, values in fields.items():
            lengths[name] = max(lengths.get(name, 0), len(values))
    sizes = {key: stage_bytes(fields) for key, fields in maps.items()}
    return maps, shared, {
        'promotedConstants': promoted,
        'localizedSimLists': len(localized), 'sharedLists': len(shared), 'sharedStageBytes': common,
        'fieldLengths': lengths, 'mapStageBytes': sizes,
        'mapItems': {key: sum(map(len, fields.values())) for key, fields in maps.items()},
        'activeStageBytes': {key: common + size for key, size in sizes.items()},
    }


def _pack_registers(project, compiled):
    stage = next(t for t in project['targets'] if t['isStage'])
    before = dict(stage['variables'].values())
    if len(before) != len(stage['variables']):
        raise ValueError('Ambiguous Stage variable name')
    original = list(compiled.dictionary)
    dispatch = compiled.dispatch
    operands = {
        BC.OP_PUSH_VAR: (BC.OP_PUSH_SLOT, list(dispatch.vars_read)),
        BC.OP_SET_VAR: (BC.OP_SET_SLOT, list(dispatch.vars_set)),
        BC.OP_CHANGE_VAR: (BC.OP_CHANGE_SLOT, list(dispatch.vars_change)),
    }
    registers = BC.pack_private_variables(project, compiled)
    slots = compiled.dispatch.slots
    if not isinstance(slots, list) or not slots or any(type(name) is not str or not name for name in slots):
        raise ValueError('Expected ordered simulation register names')
    remaining = dict(stage['variables'].values())
    removed = [name for name in before if name not in remaining]
    if slots != removed or len(slots) != len(set(slots)) or registers != [before[name] for name in slots]:
        raise ValueError('Simulation register order disagrees with compiled declarations')
    used = set()
    positions = {name: i for i, name in enumerate(slots, 1)}
    for (source, operand), (op, index) in zip(original, compiled.dictionary, strict=True):
        if source in operands:
            packed, names = operands[source]
            if type(operand) is not int or not 1 <= operand <= len(names):
                raise ValueError('Invalid variable dispatch operand')
            name = names[operand - 1]
            if name in positions and (op, index) != (packed, positions[name]):
                raise ValueError(f'Stale register operand for {name}')
            if name not in positions and op != source:
                raise ValueError(f'Unexpected register for public variable {name}')
        elif op in (BC.OP_PUSH_SLOT, BC.OP_SET_SLOT, BC.OP_CHANGE_SLOT):
            raise ValueError('Unexpected register opcode')
        if op in (BC.OP_PUSH_SLOT, BC.OP_SET_SLOT, BC.OP_CHANGE_SLOT):
            if type(index) is not int or not 1 <= index <= len(slots):
                raise ValueError(f'Invalid register operand {index}')
            used.add(index)
    if used != set(range(1, len(slots) + 1)):
        raise ValueError('Missing simulation register operands')
    if 'sk_registers' in stage['lists'] or 'simulation registers' in dict(stage['lists'].values()):
        raise ValueError('Duplicate simulation register file')
    stage['lists']['sk_registers'] = ['simulation registers', registers]


# --- 3. deterministic project-wide ID compaction ---


def _remap_target_ids(target: dict, decl_map: dict[str, str], next_id) -> None:
    # remap target-local variables & lists first (Stage already mapped in decl_map)
    if not target.get('isStage'):
        for bucket in ('variables', 'lists'):
            old_map = target.get(bucket) or {}
            new_map = {}
            for old_id, val in old_map.items():
                new_id = next_id()
                decl_map[old_id] = new_id
                new_map[new_id] = val
            target[bucket] = new_map

    # remap blocks & comments
    old_blocks = target.get('blocks') or {}
    block_map = {old_id: next_id() for old_id in old_blocks}
    old_comments = target.get('comments') or {}
    comment_map = {old_id: next_id() for old_id in old_comments}

    def remap_slot_value(val):
        if isinstance(val, str):
            return block_map.get(val, val)
        if isinstance(val, list) and len(val) >= 3 and val[0] in (11, 12, 13):
            return [val[0], val[1], decl_map.get(val[2], val[2]), *val[3:]]
        return val

    new_blocks = {}
    for old_id, blk in old_blocks.items():
        new_id = block_map[old_id]
        if isinstance(blk, list):
            new_blocks[new_id] = remap_slot_value(blk)
            continue
        nb = dict(blk)
        if nb.get('next') is not None:
            nb['next'] = block_map.get(nb['next'], nb['next'])
        if nb.get('parent') is not None:
            nb['parent'] = block_map.get(nb['parent'], nb['parent'])
        if nb.get('comment') is not None:
            nb['comment'] = comment_map.get(nb['comment'], nb['comment'])
        if 'inputs' in nb:
            nb['inputs'] = {
                k: [slot[0], *(remap_slot_value(p) for p in slot[1:])]
                for k, slot in nb['inputs'].items()
            }
        if 'fields' in nb:
            new_fields = {}
            for k, field in nb['fields'].items():
                if k in B.DECLARATION_FIELDS and isinstance(field, list) and len(field) >= 2 and field[1] is not None:
                    new_fields[k] = [field[0], decl_map.get(field[1], field[1])]
                else:
                    new_fields[k] = list(field) if isinstance(field, list) else field
            nb['fields'] = new_fields
        new_blocks[new_id] = nb
    target['blocks'] = new_blocks

    new_comments = {}
    for old_id, comment in old_comments.items():
        nc = dict(comment)
        if nc.get('blockId') is not None:
            nc['blockId'] = block_map.get(nc['blockId'], nc['blockId'])
        new_comments[comment_map[old_id]] = nc
    target['comments'] = new_comments


def compact_project_ids(project: dict, slots: list[str] | None = None) -> None:
    """Deterministically shorten all variable, list, broadcast, block & comment IDs without toolbox clashes."""
    counter = 0

    def next_id() -> str:
        nonlocal counter
        token = B.short_id(counter)
        counter += 1
        return token

    stage = next(t for t in project['targets'] if t.get('isStage'))
    stage_decl_map: dict[str, str] = {}
    for bucket in ('variables', 'lists', 'broadcasts'):
        old_map = stage.get(bucket) or {}
        new_map = {}
        for old_id, val in old_map.items():
            new_id = next_id()
            # bind the ordered register names to their declaration without storing a second name table
            if bucket == 'lists' and old_id == 'sk_registers' and slots is not None:
                encoded = json.dumps(slots, ensure_ascii=False, separators=(',', ':')).encode()
                new_id = 'regs-' + hashlib.sha256(encoded).hexdigest()
            stage_decl_map[old_id] = new_id
            new_map[new_id] = val
        stage[bucket] = new_map

    _remap_target_ids(stage, stage_decl_map, next_id)
    for target in project['targets']:
        if not target.get('isStage'):
            _remap_target_ids(target, dict(stage_decl_map), next_id)

    # update monitor IDs referencing Stage declarations if any
    for monitor in project.get('monitors') or ():
        if isinstance(monitor, dict) and monitor.get('id') in stage_decl_map:
            monitor['id'] = stage_decl_map[monitor['id']]


# --- 4. size measurement & budget estimation ---


def estimate_vm_json_bytes(project: dict, disk: int | None = None) -> int:
    """Estimate stock Scratch VM vm.toJSON() serialized bytes (restoring empty inputs/fields & topLevel:false)."""
    if disk is None:
        disk = _bytes(project)
    extra = 0
    for target in project.get('targets', ()):
        for blk in (target.get('blocks') or {}).values():
            if not isinstance(blk, dict):
                continue
            for key, cost in _RESTORED_KEYS:
                if key not in blk:
                    extra += cost
    return disk + extra


def project_metrics(project: dict, assets: dict[str, bytes], *, list_stats: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute exact disk, estimated fresh/played VM save sizes, asset bounds & per-target breakdown."""
    from scratch_agent.js_compat import js_dumps

    disk_bytes = len(js_dumps(project).encode('utf-8'))
    vm_fresh = estimate_vm_json_bytes(project, disk_bytes)
    stats = list_stats or {}
    estimates = {key: vm_fresh + extra for key, extra in stats.get('activeStageBytes', {}).items()}
    # upper envelope for a page swap, including one byte batch in the public IPC list
    overlap = 2 * max(stats.get('mapStageBytes', {}).values(), default=0)
    loader = vm_fresh + stats.get('sharedStageBytes', 0) + overlap + PAGE_BUFFER_ITEMS * 4
    max_list = 0
    max_list_name = None
    per_target = []
    for target in project.get('targets', ()):
        for _, (lname, vals) in (target.get('lists') or {}).items():
            if len(vals) > max_list:
                max_list = len(vals)
                max_list_name = f'{target["name"]}: {lname}'
        per_target.append({
            'name': target['name'],
            'blocks': len(target.get('blocks') or {}),
            'blockBytes': len(json.dumps(target.get('blocks') or {}, separators=(',', ':')).encode('utf-8')),
            'lists': len(target.get('lists') or {}),
            'listBytes': len(json.dumps(target.get('lists') or {}, separators=(',', ':')).encode('utf-8')),
            'costumes': len(target.get('costumes') or []),
            'costumeBytes': len(json.dumps(target.get('costumes') or [], separators=(',', ':')).encode('utf-8')),
        })
    for name, length in stats.get('fieldLengths', {}).items():
        if length > max_list:
            max_list_name, max_list = name, length
    largest_asset = max(((name, len(data)) for name, data in assets.items()), key=lambda pair: pair[1], default=(None, 0))
    return {
        'projectJsonBytes': disk_bytes,
        'withinRawLimit': disk_bytes <= SAVE_LIMIT,
        'estimatedVmFreshBytes': vm_fresh,
        'estimatedVmAct1SavedBytes': estimates.get(ACTS[0], vm_fresh),
        'estimatedVmAct2SavedBytes': estimates.get(ACTS[1], vm_fresh),
        'estimatedVmByMap': estimates,
        'estimatedVmLoaderOverlapBytes': loader,
        'estimateExcludes': ['dynamic scalar and list growth', 'VM normalization beyond restored keys'],
        'saveLimit': SAVE_LIMIT,
        'withinSaveLimitFresh': vm_fresh <= SAVE_LIMIT,
        'withinSaveLimitPlayed': loader <= SAVE_LIMIT,
        'assetCount': len(assets),
        'assetBytes': sum(map(len, assets.values())),
        'largestAsset': {'md5ext': largest_asset[0], 'bytes': largest_asset[1]},
        'assetLimit': ASSET_LIMIT,
        'withinAssetLimit': largest_asset[1] < ASSET_LIMIT,
        'maxListLength': max_list,
        'maxListName': max_list_name,
        'listLimit': LIST_LIMIT,
        'withinListLimit': max_list <= LIST_LIMIT,
        'targets': sorted(per_target, key=lambda row: row['blockBytes'] + row['listBytes'] + row['costumeBytes'], reverse=True),
    }


def _find_sim_target(project: dict, sim_name: str) -> dict:
    matches = [t for t in project['targets'] if not t['isStage'] and t['name'] == sim_name]
    if len(matches) != 1:
        raise ValueError(f'Expected one {sim_name} sprite')
    return matches[0]


def _stage_layout(map_fields, shared_fields, compiled, list_stats, write_files):
    with stored.staged_records(
        map_fields=map_fields,
        shared_fields=shared_fields,
        dictionary=compiled.dictionary,
        program=compiled.program,
    ) as (rec_dir, rec_list):
        geo = stored.geometry(rec_dir)
        expected = {'dictionary.txt', 'lookups.json', 'program.txt',
                    *(f"act-{key.replace('/', '-')}.txt" for key in map_fields)}
        if {p.name for p in (rec_dir / 'commands').iterdir()} != expected:
            raise ValueError('Unexpected SK command inventory')
        if tuple(geo.acts) != tuple(map_fields) or any(r.size > MAX_RECORD_BYTES for r in rec_list):
            raise ValueError('Invalid SK record sizes or map order')
        lengths = {name: len(items) for name, items in geo.tables.items()}
        lengths.update({'sk_cmd_program': len(compiled.program), 'sk_cmd_ops': len(compiled.dictionary),
                        'sk_cmd_operands': len(compiled.dictionary),
                        'simulation registers': len(compiled.dispatch.slots), 'sk_pack_alpha': len(stored.PACK_ALPHABET),
                        'pack strings': len(geo.strings), 'pack field names': len(geo.field_names),
                        'sk_encoded_bytes': max(r.size for r in rec_list), 'level page buffer': PAGE_BUFFER_ITEMS,
                        'sk_decoded_rows': len(geo.tables) + 2})
        lengths['sk_field_buf'] = max(16_384, *list_stats['fieldLengths'].values())
        if max(lengths.values()) > LIST_LIMIT:
            raise ValueError('SK loader list exceeds Scratch limit')
        list_stats['fieldLengths'].update(lengths)
        sheet_tuple = stored.sheets(rec_dir)
        shared_ids = tuple(r.id for r in rec_list if r.kind == 'shared geometry')
        table_id = next(r.id for r in rec_list if r.kind == 'table archive')
        cmd_id = next(r.id for r in rec_list if r.kind == 'command archive')
        probe_rec, probe_png = stored.probe_costume()
        layout = runtime.RuntimeLayout(
            shared_record_ids=shared_ids,
            table_archive_id=table_id,
            command_archive_id=cmd_id,
            map_fields={key: tuple(sorted(fields)) for key, fields in map_fields.items()},
            all_field_names=tuple(geo.field_names),
            record_directory=stored.directory(rec_dir),
            pack_acts=stored.pack_acts(rec_dir),
            sheet_costumes=stored.costumes(rec_dir),
            probe_costume=probe_rec,
        )
        files = stored.record_files(rec_dir) if write_files else {}
        return layout, sheet_tuple, probe_png, rec_list, files


def compact_project(
    project: dict,
    assets: dict[str, bytes],
    *,
    sim_name: str = SIMULATION_NAME,
    records_dir: Path | None = None,
    media_dir: Path | None = None,
    write_files: bool = False,
    target_budget: int = 4_300_000,
    min_proc_blocks: int = 16,
    root: Path = content.ROOT,
) -> CompactResult:
    """Transform an assembled &K stock-Scratch sb3 dict + assets into a compact optical-sheet build."""
    sanitized = sanitize_stock_scratch(project)
    sim_target = _find_sim_target(project, sim_name)

    # offload large Stage lists & localize Simulation-only lists to the clone
    map_fields, shared_fields, list_stats = _classify_and_extract_lists(project, sim_target)
    clones = _clone_bounds(project.pop('skClonePools'), map_fields)
    owners = project.pop('skHelperOwners')
    prototype = tuple(map_fields) == PROTOTYPE_ACTS
    if prototype and write_files:
        raise ValueError('Prototype records must not replace campaign assets')

    # compile eligible Simulation procedures to bytecode if needed (or always when min_proc_blocks allows)
    pre_vm = estimate_vm_json_bytes(project)
    # compile cold/medium procs first; escalate to hot procs only if still over target_budget
    compiled = BC.compile_target(sim_target, min_blocks=min_proc_blocks, include_hot=False, owners=owners)
    est_after_cold = pre_vm - compiled.removed_blocks * 155 + 260_000 + max(
        list_stats['activeStageBytes'].values())
    if est_after_cold > target_budget:
        compiled = BC.compile_target(sim_target, min_blocks=min_proc_blocks, include_hot=True, owners=owners)
    if not compiled.compiled_count:
        raise ValueError('No compiled SK command stream')
    BC.strip_compiled_bodies(sim_target, compiled)
    _pack_registers(project, compiled)
    if max(len(compiled.program), len(compiled.dictionary), len(compiled.dispatch.slots)) > COMPILER_LIST_LIMIT:
        raise ValueError('SK compiler list exceeds 150,000 items')

    layout, sheet_tuple, probe_png, rec_list, record_files = _stage_layout(
        map_fields, shared_fields, compiled, list_stats, write_files)
    # inject optical sprites, loader, clone wrapper & bytecode VM
    runtime.install_runtime(project, sim_target, layout, compiled)
    # add sheet & probe assets and prune unreferenced assets
    updated_assets = dict(assets)
    for sheet in sheet_tuple:
        updated_assets[sheet.md5ext] = sheet.png
    updated_assets[layout.probe_costume['md5ext']] = probe_png
    referenced = {
        item['md5ext']
        for target in project['targets']
        for item in (*target.get('costumes', ()), *target.get('sounds', ()))
    }
    updated_assets = {k: v for k, v in updated_assets.items() if k in referenced}
    if missing := referenced - updated_assets.keys():
        raise ValueError(f'Missing {len(missing)} referenced media assets after SK compaction')

    # validate every asset MD5 and strict < 10,000,000 byte limit
    for md5ext, payload in updated_assets.items():
        if len(payload) >= ASSET_LIMIT:
            raise ValueError(f'SK asset {md5ext} is {len(payload)} bytes (limit < {ASSET_LIMIT})')
        if hashlib.md5(payload, usedforsecurity=False).hexdigest() != md5ext.split('.')[0]:
            raise ValueError(f'SK asset {md5ext} md5 mismatch')

    compact_project_ids(project, compiled.dispatch.slots)
    metrics = project_metrics(project, updated_assets, list_stats=list_stats)
    if any(len(items) > COMPILER_LIST_LIMIT for target in project['targets'] for _, items in target['lists'].values()):
        raise ValueError('SK initial list exceeds compiler limit')
    if not metrics['withinListLimit']:
        raise ValueError('SK list exceeds Scratch limit')
    metrics['compaction'] = {
        'prototype': prototype, 'maps': list(map_fields), 'clones': clones,
        'sanitized': sanitized,
        'lists': list_stats,
        'bytecode': {
            'compiledProcs': compiled.compiled_count,
            'compiledBranches': len(compiled.branches),
            'registers': compiled.dispatch.slots,
            'pages': compiled.program.pages,
            'removedBlocks': compiled.removed_blocks,
            'dictionaryEntries': len(compiled.dictionary),
            'programInstructions': len(compiled.program),
        },
        'sheets': [{'name': s.name, 'md5ext': s.md5ext, 'pngBytes': len(s.png), 'dataSha256': s.data_sha256} for s in sheet_tuple],
        'records': [{'id': r.id, 'kind': r.kind, 'start': r.start, 'size': r.size} for r in rec_list],
    }
    if prototype:
        from tools.assets.catalog import SK_MAPS

        placements = {f'{zone}/{i}': objects + rings for zone, rows in SK_MAPS.items()
                      for i, (_, objects, rings) in enumerate(rows, 1)}
        # include shared code and media in the extrapolation. charge at least one average page per missing map
        measured = sum(placements[key] for key in map_fields)
        missing = [key for key in ACTS if key not in map_fields]
        scale = 1 + sum(max(1 / len(map_fields), placements[key] / measured) for key in missing)
        requests = sum(len(t['costumes']) + len(t['sounds']) for t in project['targets'])
        metrics['projection'] = {
            'mapsMissing': missing, 'sourcePlacements': placements,
            'scenario': 'scale all prototype costs by placement count with an average-map floor, no further reuse',
            'estimatedVmFreshBytes': round(scale * metrics['estimatedVmFreshBytes']),
            'estimatedVmLoaderOverlapBytes': round(scale * metrics['estimatedVmLoaderOverlapBytes']),
            'assetRecords': round(scale * requests),
            'uncertainty': 'unbuilt logic, recordings, art and mutable lists are unknown. not an upper bound',
        }
    if write_files:
        content.extract_inventory(updated_assets, sheet_tuple, media_dir=media_dir or content.MEDIA_DIR,
                                  records=(records_dir or stored.RECORDS_DIR, record_files), root=root)
    return CompactResult(project=project, assets=updated_assets, sheets=sheet_tuple, metrics=metrics)
