# scratch_edition/sk/bytecode.py
# lossless Scratch-block-to-bytecode compiler and reference VM executor for stock Scratch compaction

from dataclasses import dataclass, field
import json
import math
import random
import re
from typing import Any

from scratch_edition import stored as base_stored
from scratch_edition.sk import ACTS, COMPILER_LIST_LIMIT, LIST_LIMIT, stored

# bytecode opcodes matching the stock Scratch interpreter in scratch_edition/sk/runtime.py
OP_RETURN = 1
OP_PUSH_CONST = 2
OP_PUSH_VAR = 3
OP_SET_VAR = 4
OP_CHANGE_VAR = 5
OP_LIST_ITEM = 6
OP_LIST_REPLACE = 7
OP_LIST_ADD = 8
OP_LIST_DELETE = 9
OP_LIST_DELETE_ALL = 10
OP_LIST_INSERT = 11
OP_LIST_LENGTH = 12
OP_LIST_ITEMNUM = 13
OP_LIST_CONTAINS = 14
OP_ADD = 15
OP_SUB = 16
OP_MUL = 17
OP_DIV = 18
OP_MOD = 19
OP_ROUND = 20
OP_MATHOP = 21
OP_RANDOM = 22
OP_JOIN = 23
OP_LETTER_OF = 24
OP_LENGTH = 25
OP_LT = 26
OP_GT = 27
OP_EQ = 28
OP_AND = 29
OP_OR = 30
OP_NOT = 31
OP_JUMP = 32
OP_JUMP_IF_FALSE = 33
OP_JUMP_IF_TRUE = 34
OP_REPEAT_PUSH = 35
OP_REPEAT_NEXT = 36
OP_POP_LOOP = 37
OP_CALL_BC = 38
OP_CALL_NATIVE = 39
OP_BROADCAST = 40
OP_PUSH_SLOT = 41
OP_SET_SLOT = 42
OP_CHANGE_SLOT = 43

MATHOP_ORDER = (
    'abs', 'floor', 'ceiling', 'sqrt', 'sin', 'cos', 'tan',
    'asin', 'acos', 'atan', 'ln', 'log', 'e ^', '10 ^',
)
MATHOP_IDS = {name: index for index, name in enumerate(MATHOP_ORDER, 1)}

_SAFE_TEXT_RE = re.compile(r'^[ ./0-9A-Za-z_-]{0,64}$')
_SAFE_NUM_RE = re.compile(r'^-?[0-9]+(?:\.[0-9]+)?$')
_NUMERIC_PRIMITIVES = frozenset({4, 5, 6, 7, 8})
# procedures that stay native unconditionally (frame loop, input poll, act loader, runtime helpers)
# repeated walks and probes dominate both players' frames in the stock vm
NEVER_COMPILE = frozenset({
    'prepare_zone_data', 'obj_rows_fill', 'clock_tick', 's3k_input_poll', 's3k_load_act',
    's3k_object_row', 's3k_ring_row', 'objects_motion',
    's3k_platform_contact', 's3k_tile_point', 's3k_sensor', 's3k_object_delta', 's3k_body_probes',
    's3k_machinery_motion', 'choose_target', 's3k_target_los', 'physics_update_water', 'physics_tick',
    'sway_and_animate_mushroom_cap', 'physics_sample_input', 's3k_shield_object_motion', 'physics_substep',
    's3k_ground_contact', 's3k_body_contacts_step', 'object_contacts', 'object_contacts_p2',
})
# hot per-substep physics & tile collision prefixes deferred unless needed to fit target budget
HOT_PREFIXES = (
    'physics_tick', 's3k_ground_', 's3k_sensor_', 's3k_probe_', 's3k_tile_',
    's3k_wall_', 's3k_ceiling_', 's3k_slope_', 'update_airborne', 'apply_gravity',
)
# headroom below base_stored.INDEX_LIMIT (10,888) and LIST_LIMIT (200,000)
MAX_DICTIONARY = 10_000
MAX_PROGRAM = COMPILER_LIST_LIMIT

_SUPPORTED_STATEMENTS = frozenset({
    'data_setvariableto', 'data_changevariableby',
    'data_addtolist', 'data_deleteoflist', 'data_deletealloflist',
    'data_insertatlist', 'data_replaceitemoflist',
    'control_if', 'control_if_else', 'control_repeat', 'control_repeat_until', 'control_stop',
    'procedures_call', 'event_broadcast',
})
_SUPPORTED_REPORTERS = frozenset({
    'data_variable', 'data_itemoflist', 'data_itemnumoflist', 'data_lengthoflist', 'data_listcontainsitem',
    'operator_add', 'operator_subtract', 'operator_multiply', 'operator_divide', 'operator_mod',
    'operator_round', 'operator_mathop', 'operator_random',
    'operator_join', 'operator_letter_of', 'operator_length',
    'operator_lt', 'operator_gt', 'operator_equals', 'operator_and', 'operator_or', 'operator_not',
})


@dataclass
class DispatchTables:
    """Exact per-op symbol tables referenced by compiled bytecode (1-based indexed)."""

    slots: list[str] = field(default_factory=list)
    vars_read: list[str] = field(default_factory=list)
    vars_set: list[str] = field(default_factory=list)
    vars_change: list[str] = field(default_factory=list)
    lists_item: list[str] = field(default_factory=list)
    lists_replace: list[str] = field(default_factory=list)
    lists_add: list[str] = field(default_factory=list)
    lists_delete: list[str] = field(default_factory=list)
    lists_delete_all: list[str] = field(default_factory=list)
    lists_insert: list[str] = field(default_factory=list)
    lists_length: list[str] = field(default_factory=list)
    lists_itemnum: list[str] = field(default_factory=list)
    lists_contains: list[str] = field(default_factory=list)
    # (proccode, tuple_of_prototype_argumentids)
    native_procs: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    broadcasts: list[str] = field(default_factory=list)

    def index_of(self, attr: str, item: Any) -> int:
        table: list[Any] = getattr(self, attr)
        if item not in table:
            table.append(item)
        return table.index(item) + 1


@dataclass
class CompiledTarget:
    """Result of compiling eligible procedures of one Scratch target into bytecode."""

    dictionary: list[tuple[int, object]]
    program: list[int]
    entry_points: dict[str, int]
    compiled_defs: dict[str, str]
    dispatch: DispatchTables
    removed_blocks: int
    compiled_count: int
    branches: dict[tuple[str, str], int] = field(default_factory=dict)


def _normalize_literal(raw: Any, *, numeric_box: bool) -> tuple[bool, object]:
    """Validate and normalize a Scratch literal so it satisfies catalog.COMMAND_LINE exactly."""
    if isinstance(raw, bool):
        return True, int(raw)
    if isinstance(raw, int):
        return True, raw
    if isinstance(raw, float):
        if not math.isfinite(raw):
            return False, None
        text = repr(raw)
        if 'e' in text or 'E' in text:
            return False, None
        if not _SAFE_NUM_RE.fullmatch(text):
            return False, None
        return True, float(text) if '.' in text else int(text)
    if isinstance(raw, str):
        if numeric_box and raw != '':
            try:
                num = int(raw)
                return True, num
            except ValueError:
                try:
                    flt = float(raw)
                    if math.isfinite(flt):
                        text = repr(flt)
                        if _SAFE_NUM_RE.fullmatch(text):
                            return True, flt
                except ValueError:
                    pass
        if _SAFE_TEXT_RE.fullmatch(raw):
            return True, raw
        return False, None
    return False, None


def _parse_mutation_args(mutation: dict | None) -> list[str]:
    if not mutation:
        return []
    raw = mutation.get('argumentids', '[]')
    if isinstance(raw, list):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return ['?']


def _children(blocks):
    children: dict[str, list[str]] = {}
    for bid, block in blocks.items():
        if isinstance(block, dict) and block.get('parent'):
            children.setdefault(block['parent'], []).append(bid)
    return children


def _proc_candidates(target: dict) -> list[tuple[str, str, int, bool]]:
    """Return (def_id, proccode, subtree_blocks, is_warp) for every procedure in target."""
    blocks = target['blocks']
    children = _children(blocks)
    found = []
    for bid, block in blocks.items():
        if not isinstance(block, dict) or block.get('opcode') != 'procedures_definition':
            continue
        proto_ref = (block.get('inputs') or {}).get('custom_block')
        if not proto_ref or not isinstance(proto_ref[1], str):
            continue
        proto = blocks.get(proto_ref[1])
        if not isinstance(proto, dict):
            continue
        mutation = proto.get('mutation') or {}
        proccode = mutation.get('proccode', '')
        warp = mutation.get('warp') in (True, 'true')
        if _parse_mutation_args(mutation):
            continue
        found.append((bid, proccode, len(_subtree_ids(children, bid)), warp))
    return found


def _check_input(blocks: dict, entry: Any, *, allow_broadcast: bool = False) -> bool:
    if not entry or not isinstance(entry, list) or len(entry) < 2:
        return True
    val = entry[1]
    if val is None:
        return True
    if isinstance(val, str):
        return _check_expr(blocks, val)
    if isinstance(val, list) and val:
        kind = val[0]
        if kind in _NUMERIC_PRIMITIVES:
            return _normalize_literal(val[1], numeric_box=True)[0]
        if kind == 10:
            return _normalize_literal(val[1], numeric_box=False)[0]
        if kind == 12:
            return isinstance(val[1], str)
        if kind == 11 and allow_broadcast:
            return isinstance(val[1], str)
        return False
    return False


def _check_expr(blocks: dict, bid: str) -> bool:
    block = blocks.get(bid)
    if not isinstance(block, dict):
        return False
    op = block.get('opcode')
    if op not in _SUPPORTED_REPORTERS:
        return False
    if op == 'operator_mathop':
        operator = (block.get('fields') or {}).get('OPERATOR', [None])[0]
        if operator not in MATHOP_IDS:
            return False
    for entry in (block.get('inputs') or {}).values():
        if not _check_input(blocks, entry):
            return False
    return True


def _all_defined_procs(target: dict) -> dict[str, tuple[int, bool]]:
    """Map every procedure proccode in target to (arg_count, has_bool_arg)."""
    blocks = target['blocks']
    defined: dict[str, tuple[int, bool]] = {}
    for block in blocks.values():
        if not isinstance(block, dict) or block.get('opcode') != 'procedures_definition':
            continue
        proto_ref = (block.get('inputs') or {}).get('custom_block')
        if not proto_ref or not isinstance(proto_ref[1], str):
            continue
        proto = blocks.get(proto_ref[1])
        if not isinstance(proto, dict):
            continue
        mutation = proto.get('mutation') or {}
        proccode = mutation.get('proccode', '')
        args = _parse_mutation_args(mutation)
        defined[proccode] = (len(args), '%b' in proccode)
    return defined


def _check_chain(blocks: dict, start_id: str | None, defined_procs: dict[str, tuple[int, bool]]) -> bool:
    cur = start_id
    while cur is not None:
        block = blocks.get(cur)
        if not isinstance(block, dict):
            return False
        op = block.get('opcode')
        if op not in _SUPPORTED_STATEMENTS:
            return False
        inputs = block.get('inputs') or {}
        if op == 'control_stop':
            opt = (block.get('fields') or {}).get('STOP_OPTION', [None])[0]
            if opt != 'this script':
                return False
        elif op == 'procedures_call':
            mutation = block.get('mutation') or {}
            proccode = mutation.get('proccode')
            spec = defined_procs.get(proccode)
            if spec is None:
                return False
            arg_count, has_bool = spec
            arg_ids = _parse_mutation_args(mutation)
            if has_bool or len(arg_ids) != arg_count or arg_count > 4:
                return False
            for aid in arg_ids:
                if not _check_input(blocks, inputs.get(aid)):
                    return False
        elif op == 'event_broadcast':
            bc = inputs.get('BROADCAST_INPUT')
            if not (isinstance(bc, list) and len(bc) >= 2 and isinstance(bc[1], list) and bc[1][0] == 11):
                return False
        elif op in ('control_if', 'control_if_else', 'control_repeat', 'control_repeat_until'):
            for key, entry in inputs.items():
                if key in ('SUBSTACK', 'SUBSTACK2'):
                    sub = entry[1] if isinstance(entry, list) and len(entry) >= 2 else None
                    if sub is not None and not (isinstance(sub, str) and _check_chain(blocks, sub, defined_procs)):
                        return False
                elif not _check_input(blocks, entry):
                    return False
        else:
            for entry in inputs.values():
                if not _check_input(blocks, entry):
                    return False
        cur = block.get('next')
    return True


class _Emitter:
    """Emit raw (op, operand) instructions with symbolic jump/call fixups."""

    def __init__(self, blocks: dict, compiled_procs: set[str], dispatch: DispatchTables):
        self.blocks = blocks
        self.compiled_procs = compiled_procs
        self.dispatch = dispatch
        self.code: list[tuple[int, object]] = []
        self.call_fixups: list[tuple[int, str]] = []
        self.entry_points: dict[str, int] = {}

    def _emit(self, op: int, operand: object = 0) -> int:
        idx = len(self.code)
        self.code.append((op, operand))
        return idx

    def _patch(self, idx: int, target_pc: int) -> None:
        op, _ = self.code[idx]
        self.code[idx] = (op, target_pc)

    def _pc(self) -> int:
        return len(self.code) + 1

    def _emit_input(self, entry: Any, *, default: object = '') -> None:
        if not entry or not isinstance(entry, list) or len(entry) < 2 or entry[1] is None:
            self._emit(OP_PUSH_CONST, default)
            return
        val = entry[1]
        if isinstance(val, str):
            self._emit_expr(val)
            return
        kind = val[0]
        if kind in _NUMERIC_PRIMITIVES:
            ok, norm = _normalize_literal(val[1], numeric_box=True)
            if not ok:
                raise ValueError(f'Unencodable numeric literal: {val[1]!r}')
            self._emit(OP_PUSH_CONST, norm)
        elif kind == 10:
            ok, norm = _normalize_literal(val[1], numeric_box=False)
            if not ok:
                raise ValueError(f'Unencodable text literal: {val[1]!r}')
            self._emit(OP_PUSH_CONST, norm)
        elif kind == 12:
            self._emit(OP_PUSH_VAR, self.dispatch.index_of('vars_read', val[1]))
        else:
            raise ValueError(f'Unsupported primitive input kind: {kind}')

    def _emit_expr(self, bid: str) -> None:
        block = self.blocks[bid]
        op = block['opcode']
        inputs = block.get('inputs') or {}
        fields = block.get('fields') or {}
        if op == 'data_variable':
            self._emit(OP_PUSH_VAR, self.dispatch.index_of('vars_read', fields['VARIABLE'][0]))
            return
        if op == 'data_itemoflist':
            self._emit_input(inputs.get('INDEX'), default=1)
            self._emit(OP_LIST_ITEM, self.dispatch.index_of('lists_item', fields['LIST'][0]))
            return
        if op == 'data_itemnumoflist':
            self._emit_input(inputs.get('ITEM'), default='')
            self._emit(OP_LIST_ITEMNUM, self.dispatch.index_of('lists_itemnum', fields['LIST'][0]))
            return
        if op == 'data_lengthoflist':
            self._emit(OP_LIST_LENGTH, self.dispatch.index_of('lists_length', fields['LIST'][0]))
            return
        if op == 'data_listcontainsitem':
            self._emit_input(inputs.get('ITEM'), default='')
            self._emit(OP_LIST_CONTAINS, self.dispatch.index_of('lists_contains', fields['LIST'][0]))
            return
        binary = {
            'operator_add': ('NUM1', 'NUM2', OP_ADD, 0),
            'operator_subtract': ('NUM1', 'NUM2', OP_SUB, 0),
            'operator_multiply': ('NUM1', 'NUM2', OP_MUL, 0),
            'operator_divide': ('NUM1', 'NUM2', OP_DIV, 0),
            'operator_mod': ('NUM1', 'NUM2', OP_MOD, 0),
            'operator_random': ('FROM', 'TO', OP_RANDOM, 0),
            'operator_join': ('STRING1', 'STRING2', OP_JOIN, ''),
            'operator_letter_of': ('LETTER', 'STRING', OP_LETTER_OF, ''),
            'operator_lt': ('OPERAND1', 'OPERAND2', OP_LT, ''),
            'operator_gt': ('OPERAND1', 'OPERAND2', OP_GT, ''),
            'operator_equals': ('OPERAND1', 'OPERAND2', OP_EQ, ''),
            'operator_and': ('OPERAND1', 'OPERAND2', OP_AND, 0),
            'operator_or': ('OPERAND1', 'OPERAND2', OP_OR, 0),
        }
        if op in binary:
            k1, k2, code, default = binary[op]
            self._emit_input(inputs.get(k1), default=default)
            self._emit_input(inputs.get(k2), default=default)
            self._emit(code, 0)
            return
        if op == 'operator_round':
            self._emit_input(inputs.get('NUM'), default=0)
            self._emit(OP_ROUND, 0)
        elif op == 'operator_mathop':
            self._emit_input(inputs.get('NUM'), default=0)
            self._emit(OP_MATHOP, MATHOP_IDS[fields['OPERATOR'][0]])
        elif op == 'operator_length':
            self._emit_input(inputs.get('STRING'), default='')
            self._emit(OP_LENGTH, 0)
        elif op == 'operator_not':
            self._emit_input(inputs.get('OPERAND'), default=0)
            self._emit(OP_NOT, 0)
        else:
            raise ValueError(f'Unsupported reporter opcode: {op}')

    def _emit_chain(self, start_id: str | None, loop_depth: int) -> None:
        cur = start_id
        while cur is not None:
            block = self.blocks[cur]
            op = block['opcode']
            inputs = block.get('inputs') or {}
            fields = block.get('fields') or {}
            if op == 'data_setvariableto':
                self._emit_input(inputs.get('VALUE'), default='')
                self._emit(OP_SET_VAR, self.dispatch.index_of('vars_set', fields['VARIABLE'][0]))
            elif op == 'data_changevariableby':
                self._emit_input(inputs.get('VALUE'), default=0)
                self._emit(OP_CHANGE_VAR, self.dispatch.index_of('vars_change', fields['VARIABLE'][0]))
            elif op == 'data_replaceitemoflist':
                self._emit_input(inputs.get('INDEX'), default=1)
                self._emit_input(inputs.get('ITEM'), default='')
                self._emit(OP_LIST_REPLACE, self.dispatch.index_of('lists_replace', fields['LIST'][0]))
            elif op == 'data_addtolist':
                self._emit_input(inputs.get('ITEM'), default='')
                self._emit(OP_LIST_ADD, self.dispatch.index_of('lists_add', fields['LIST'][0]))
            elif op == 'data_deleteoflist':
                self._emit_input(inputs.get('INDEX'), default=1)
                self._emit(OP_LIST_DELETE, self.dispatch.index_of('lists_delete', fields['LIST'][0]))
            elif op == 'data_deletealloflist':
                self._emit(OP_LIST_DELETE_ALL, self.dispatch.index_of('lists_delete_all', fields['LIST'][0]))
            elif op == 'data_insertatlist':
                self._emit_input(inputs.get('ITEM'), default='')
                self._emit_input(inputs.get('INDEX'), default=1)
                self._emit(OP_LIST_INSERT, self.dispatch.index_of('lists_insert', fields['LIST'][0]))
            elif op == 'control_if':
                self._emit_input(inputs.get('CONDITION'), default=0)
                jf = self._emit(OP_JUMP_IF_FALSE, 0)
                sub = (inputs.get('SUBSTACK') or [None, None])[1]
                self._emit_chain(sub, loop_depth)
                self._patch(jf, self._pc())
            elif op == 'control_if_else':
                self._emit_input(inputs.get('CONDITION'), default=0)
                jf = self._emit(OP_JUMP_IF_FALSE, 0)
                sub1 = (inputs.get('SUBSTACK') or [None, None])[1]
                sub2 = (inputs.get('SUBSTACK2') or [None, None])[1]
                self._emit_chain(sub1, loop_depth)
                jmp = self._emit(OP_JUMP, 0)
                self._patch(jf, self._pc())
                self._emit_chain(sub2, loop_depth)
                self._patch(jmp, self._pc())
            elif op == 'control_repeat':
                self._emit_input(inputs.get('TIMES'), default=0)
                rp = self._emit(OP_REPEAT_PUSH, 0)
                body_pc = self._pc()
                sub = (inputs.get('SUBSTACK') or [None, None])[1]
                self._emit_chain(sub, loop_depth + 1)
                self._emit(OP_REPEAT_NEXT, body_pc)
                self._patch(rp, self._pc())
            elif op == 'control_repeat_until':
                head_pc = self._pc()
                self._emit_input(inputs.get('CONDITION'), default=0)
                jt = self._emit(OP_JUMP_IF_TRUE, 0)
                sub = (inputs.get('SUBSTACK') or [None, None])[1]
                self._emit_chain(sub, loop_depth)
                self._emit(OP_JUMP, head_pc)
                self._patch(jt, self._pc())
            elif op == 'control_stop':
                for _ in range(loop_depth):
                    self._emit(OP_POP_LOOP, 0)
                self._emit(OP_RETURN, 0)
            elif op == 'procedures_call':
                mutation = block['mutation']
                callee = mutation['proccode']
                arg_ids = tuple(_parse_mutation_args(mutation))
                if not arg_ids and callee in self.compiled_procs:
                    idx = self._emit(OP_CALL_BC, 0)
                    self.call_fixups.append((idx, callee))
                else:
                    for aid in arg_ids:
                        self._emit_input(inputs.get(aid), default='')
                    self._emit(OP_CALL_NATIVE, self.dispatch.index_of('native_procs', (callee, arg_ids)))
            elif op == 'event_broadcast':
                msg = inputs['BROADCAST_INPUT'][1][1]
                self._emit(OP_BROADCAST, self.dispatch.index_of('broadcasts', msg))
            else:
                raise ValueError(f'Unsupported statement opcode: {op}')
            cur = block.get('next')

    def compile_proc(self, def_id: str, proccode: str) -> None:
        self.entry_points[proccode] = self._pc()
        self._emit_chain(self.blocks[def_id].get('next'), loop_depth=0)
        self._emit(OP_RETURN, 0)

    def finalize(self, branches):
        for idx, callee in self.call_fixups:
            self._patch(idx, self.entry_points[callee])
        return relocate(self.code, self.entry_points, branches)


class Program(list):
    """A flat one-based address space with a contiguous tail for each compiled map loader."""

    def __init__(self):
        super().__init__()
        self.pages: dict[str, tuple[int, int]] = {}


_ADDRESS_OPS = {OP_JUMP, OP_JUMP_IF_FALSE, OP_JUMP_IF_TRUE, OP_REPEAT_PUSH, OP_REPEAT_NEXT, OP_CALL_BC}


def relocate(code, entry_points, branches):
    """Move map loaders behind shared code, fixing every PC before interning instructions."""
    owners = {entry_points[label]: key for key in ACTS if (label := 'load ' + key.replace('/', ' map ')) in entry_points}
    starts = sorted({*entry_points.values(), *branches.values()})
    if not starts or starts[0] != 1:
        raise ValueError('Missing initial bytecode label')
    spans = dict(zip(starts, [*starts[1:], len(code) + 1], strict=True))
    ordered = sorted(starts, key=lambda pc: ACTS.index(owners[pc]) + 1 if pc in owners else 0)
    program = Program()
    moved = {}
    for start in ordered:
        size = spans[start] - start
        if start in owners:
            program.pages[owners[start]] = (len(moved) + 1, size)
        for pc in range(start, spans[start]):
            moved[pc] = len(moved) + 1
    for labels in (entry_points, branches):
        for label, pc in labels.items():
            labels[label] = moved[pc]

    dictionary, indices = [], {}
    for pc in moved:
        op, operand = code[pc - 1]
        if op in _ADDRESS_OPS:
            operand = moved[operand]
        key = base_stored._entry_key(op, operand)
        if key not in indices:
            dictionary.append((op, operand))
            indices[key] = len(dictionary)
        program.append(indices[key])
    return dictionary, program


def _is_hot(proccode: str) -> bool:
    return proccode.replace(' ', '_').startswith(HOT_PREFIXES)


def _subtree_ids(children: dict, root_id: str) -> set[str]:
    found: set[str] = set()
    stack = [root_id]
    while stack:
        cur = stack.pop()
        if cur in found:
            continue
        found.add(cur)
        stack.extend(children.get(cur, ()))
    return found


_DISPATCH_WEIGHTS = {
    'vars_read': 1.25, 'vars_set': 3.2, 'vars_change': 3.2,
    'lists_item': 1.25, 'lists_replace': 4.0, 'lists_add': 3.2, 'lists_delete': 3.2,
    'lists_delete_all': 3.2, 'lists_insert': 4.0, 'lists_length': 1.25,
    'lists_itemnum': 1.25, 'lists_contains': 1.25,
    'native_procs': 3.5, 'broadcasts': 3.2,
}


def _proc_symbol_footprint(blocks: dict, def_id: str, proccode: str) -> dict[str, set]:
    """Measure the exact dispatch symbols one procedure touches if compiled to bytecode."""
    temp_dispatch = DispatchTables()
    emitter = _Emitter(blocks, {proccode}, temp_dispatch)
    emitter.compile_proc(def_id, proccode)
    return {attr: set(getattr(temp_dispatch, attr)) for attr in _DISPATCH_WEIGHTS}


def _select_by_marginal_gain(
    blocks: dict,
    eligible: list[tuple[int, int, str, str]],
    max_removed_blocks: int | None,
) -> list[tuple[str, str, int]]:
    """Greedily pick procedures whose removed blocks beat the new dispatch blocks they introduce."""
    pool = []
    for priority, neg_count, proccode, def_id in eligible:
        pool.append((priority, -neg_count, proccode, def_id, _proc_symbol_footprint(blocks, def_id, proccode)))

    selected: list[tuple[str, str, int]] = []
    covered: dict[str, set] = {attr: set() for attr in _DISPATCH_WEIGHTS}
    removed_so_far = 0

    for priority in (0, 1):
        bucket = [item for item in pool if item[0] == priority]
        while bucket:
            best_idx = -1
            best_key = None
            for idx, (_, count, proccode, _, fp) in enumerate(bucket):
                added_cost = sum(len(fp[attr] - covered[attr]) * weight for attr, weight in _DISPATCH_WEIGHTS.items())
                net = (count - 3) - added_cost
                if net <= 0:
                    continue
                key = (net, count, proccode)
                if best_key is None or key > best_key:
                    best_key = key
                    best_idx = idx
            if best_idx < 0:
                break
            _, count, proccode, def_id, fp = bucket.pop(best_idx)
            if max_removed_blocks is not None and removed_so_far >= max_removed_blocks:
                return selected
            selected.append((def_id, proccode, count))
            removed_so_far += max(0, count - 3)
            for attr in _DISPATCH_WEIGHTS:
                covered[attr].update(fp[attr])
    return selected


def _contact_branches(blocks, candidates, emitter, defined, owners):
    """Keep the row loop and kind guards native. Only matching rows enter the interpreter."""
    entries = {}
    children = _children(blocks)

    def walk(head):
        while head:
            block = blocks[head]
            for key in ('SUBSTACK', 'SUBSTACK2'):
                slot = block.get('inputs', {}).get(key)
                if not slot or not isinstance(slot[1], str):
                    continue
                start = slot[1]
                nodes = _subtree_ids(children, start)
                if len(nodes) > 180 or block['opcode'] not in {'control_if', 'control_if_else'}:
                    walk(start)
                elif (len(nodes) >= 12 and _check_chain(blocks, start, defined)
                      and all(blocks[node]['opcode'] != 'control_stop' for node in nodes)):
                    entries[head, key] = emitter._pc()
                    emitter._emit_chain(start, 0)
                    emitter._emit(OP_RETURN)
            head = block.get('next')

    for bid, name, _, warp in candidates:
        if warp and owners.get(name, name) in {'object contacts', 'object contacts p2'}:
            walk(blocks[bid].get('next'))
    return entries


def compile_target(
    target: dict,
    *,
    min_blocks: int = 16,
    max_removed_blocks: int | None = None,
    include_hot: bool = False,
    use_marginal_filter: bool = True,
    owners: dict[str, str] | None = None,
) -> CompiledTarget:
    """Select eligible 0-arg warp procedures on target and compile them to compact bytecode.

    owners maps a helper to the procedure it was split from, so a hot walk stays native with all its parts.
    """
    owners = owners or {}
    blocks = target['blocks']
    candidates = _proc_candidates(target)
    defined_procs = _all_defined_procs(target)

    eligible: list[tuple[int, int, str, str]] = []
    for def_id, proccode, count, warp in candidates:
        owner = owners.get(proccode, proccode)
        if not warp or (count < min_blocks and not proccode.startswith('load ')) or owner.replace(' ', '_') in NEVER_COMPILE:
            continue
        hot = _is_hot(owner)
        if hot and not include_hot:
            continue
        if not _check_chain(blocks, blocks[def_id].get('next'), defined_procs):
            continue
        eligible.append((1 if hot else 0, -count, proccode, def_id))
    eligible.sort()

    if use_marginal_filter:
        selected = _select_by_marginal_gain(blocks, eligible, max_removed_blocks)
    else:
        selected = [(def_id, proccode, -neg_count) for _, neg_count, proccode, def_id in eligible]

    # geometry loaders stay independently addressable even if their short native version would be cheaper
    labels = {'load ' + key.replace('/', ' map ') for key in ACTS}
    required = [(bid, name, -neg) for _, neg, name, bid in eligible if name in labels]
    if len(required) != sum(name in labels for _, name, _, _ in candidates):
        raise ValueError('A campaign map loader cannot be represented in stock bytecode')
    # price reset writes alongside their readers. a native reset alone keeps every register public
    resets = [(bid, name, -neg) for _, neg, name, bid in eligible if name.startswith('s3k zone reset')]
    priority = required + resets
    chosen = {name for _, name, _ in priority}
    selected = priority + [proc for proc in selected if proc[1] not in chosen]

    # compile selected procs, trimming the tail if dictionary or instruction caps would be exceeded
    while selected:
        compiled_set = {proccode for _, proccode, _ in selected}
        dispatch = DispatchTables()
        emitter = _Emitter(blocks, compiled_set, dispatch)
        for def_id, proccode, _ in selected:
            emitter.compile_proc(def_id, proccode)
        branches = _contact_branches(blocks, candidates, emitter, defined_procs, owners)
        dictionary, program = emitter.finalize(branches)
        if len(dictionary) <= MAX_DICTIONARY and len(program) <= MAX_PROGRAM:
            # verify every dictionary entry matches catalog.COMMAND_LINE
            for op, operand in dictionary:
                stored._format_command_line(op, operand)
            compiled_defs = {def_id: proccode for def_id, proccode, _ in selected}
            removed_blocks = sum(max(0, count - 3) for _, _, count in selected)
            return CompiledTarget(
                dictionary=dictionary, program=program, entry_points=emitter.entry_points,
                compiled_defs=compiled_defs, dispatch=dispatch,
                removed_blocks=removed_blocks, compiled_count=len(selected), branches=branches,
            )
        if len(selected) == len(required):
            raise ValueError('Required map loaders and contact branches exceed bytecode limits')
        ratio = min(MAX_PROGRAM / len(program), MAX_DICTIONARY / len(dictionary))
        del selected[max(len(required), int(len(selected) * ratio)):]

    return CompiledTarget(
        dictionary=[], program=Program(), entry_points={}, compiled_defs={},
        dispatch=DispatchTables(), removed_blocks=0, compiled_count=0,
    )


def strip_compiled_bodies(target: dict, compiled: CompiledTarget) -> dict[str, str]:
    """Delete compiled procedure bodies from target['blocks'], returning def_id -> proccode."""
    blocks = target['blocks']
    children = _children(blocks)
    for def_id in compiled.compiled_defs:
        first_stmt = blocks[def_id].get('next')
        if first_stmt is not None:
            for bid in _subtree_ids(children, first_stmt):
                blocks.pop(bid, None)
            blocks[def_id]['next'] = None
    for parent, key in compiled.branches:
        head = blocks[parent]['inputs'][key][1]
        body = _subtree_ids(children, head)
        # one interpreter call replaces the branch body
        compiled.removed_blocks += len(body) - 1
        for bid in body:
            blocks.pop(bid)
    for cid, comment in list(target.get('comments', {}).items()):
        if comment.get('blockId') and comment['blockId'] not in blocks:
            del target['comments'][cid]
    return dict(compiled.compiled_defs)


def pack_private_variables(project, compiled):
    """Keep interpreter-only scalars together so each write needs one list block instead of a branch per name."""
    stage = next(t for t in project['targets'] if t['isStage'])
    dispatch = compiled.dispatch
    # live controls, boss probes and external inputs stay addressable in the editor
    public = {'mhz end wait', 'mhz end phase', 's3k_cpu_routine', 'obj_boss_hp', 'mode', 'title_ticks', 's3k_act'}
    public.update({'s3k_zone_index', 's3k_zone_pick', 's3k_character', 's3k_ddz_entry', 's3k_emeralds',
                   's3k_super_active', 's3k_super_chord', 's3k_gravity', 's3k_saved_act'})
    public.update({'s3k_zone_card', 's3k_zone_shown', 's3k_zone_act', 's3k_zone_carry', 'sk_running_zone'})
    public.update(m.get('params', {}).get('VARIABLE') for m in project.get('monitors', []))
    for target in project['targets']:
        for block in target['blocks'].values():
            if isinstance(block, list):
                if block[0] == 12:
                    public.add(block[1])
                continue
            if block.get('opcode') == 'sensing_of':
                public.add(block.get('fields', {}).get('PROPERTY', [None])[0])
            if ref := block.get('fields', {}).get('VARIABLE'):
                public.add(ref[0])
            for slot in block.get('inputs', {}).values():
                for part in slot[1:]:
                    if isinstance(part, list) and part[0] == 12:
                        public.add(part[1])
    private = set(dispatch.vars_set + dispatch.vars_change) - public
    values = []
    for key, (name, value) in list(stage['variables'].items()):
        if name in private:
            dispatch.slots.append(name)
            values.append(value)
            del stage['variables'][key]
    updates = {}
    for table, op, packed in ((dispatch.vars_read, OP_PUSH_VAR, OP_PUSH_SLOT),
                               (dispatch.vars_set, OP_SET_VAR, OP_SET_SLOT),
                               (dispatch.vars_change, OP_CHANGE_VAR, OP_CHANGE_SLOT)):
        native = []
        for i, name in enumerate(table, 1):
            if name in dispatch.slots:
                updates[op, i] = (packed, dispatch.slots.index(name) + 1)
            else:
                native.append(name)
                updates[op, i] = (op, len(native))
        table[:] = native
    compiled.dictionary = [updates.get(entry, entry) for entry in compiled.dictionary]
    return values


# --- pure-Python reference VM executor (matches Scratch 3.0 semantics for synthetic round-trip tests) ---


def _to_num(value: Any) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return 0.0 if math.isnan(value) else float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0.0
        try:
            num = float(text)
            return 0.0 if math.isnan(num) else num
        except ValueError:
            return 0.0
    return 0.0


def _to_str(value: Any) -> str:
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _scratch_compare(a: Any, b: Any) -> int:
    # Scratch Cast.compare: numeric comparison when both are non-whitespace numbers, else case-insensitive string
    def numeric(v):
        if isinstance(v, (int, float)):
            return None if math.isnan(v) else float(v)
        if isinstance(v, str) and v.strip() != '':
            try:
                num = float(v)
                return None if math.isnan(num) else num
            except ValueError:
                return None
        return None

    na, nb = numeric(a), numeric(b)
    if na is not None and nb is not None:
        return -1 if na < nb else (1 if na > nb else 0)
    sa, sb = _to_str(a).lower(), _to_str(b).lower()
    return -1 if sa < sb else (1 if sa > sb else 0)


def _is_true(value: Any) -> bool:
    return _scratch_compare(value, 'true') == 0


def _apply_mathop(op_id: int, value: float) -> float:
    name = MATHOP_ORDER[op_id - 1]
    if name == 'abs':
        return abs(value)
    if name == 'floor':
        return float(math.floor(value))
    if name == 'ceiling':
        return float(math.ceil(value))
    if name == 'sqrt':
        return math.sqrt(value)
    if name == 'sin':
        return round(math.sin(math.radians(value)), 10)
    if name == 'cos':
        return round(math.cos(math.radians(value)), 10)
    if name == 'tan':
        return math.tan(math.radians(value))
    if name == 'asin':
        return math.degrees(math.asin(value))
    if name == 'acos':
        return math.degrees(math.acos(value))
    if name == 'atan':
        return math.degrees(math.atan(value))
    if name == 'ln':
        return math.log(value)
    if name == 'log':
        return math.log10(value)
    if name == 'e ^':
        return math.exp(value)
    if name == '10 ^':
        return 10.0 ** value
    raise ValueError(f'Unknown mathop {op_id}')


def execute_bytecode(
    compiled: CompiledTarget,
    entry_pc: int,
    *,
    variables: dict[str, Any],
    lists: dict[str, list[Any]],
    native_handlers: dict[str, Any] | None = None,
    broadcasts: list[str] | None = None,
    max_steps: int = 500_000,
) -> None:
    """Run a compiled procedure in memory. Native calls require an explicit handler."""
    native_handlers = native_handlers or {}
    broadcasts = broadcasts if broadcasts is not None else []
    dispatch = compiled.dispatch
    stack: list[Any] = []
    calls: list[int] = [-1]
    loops: list[int] = []
    pc = entry_pc
    steps = 0

    while pc >= 1:
        steps += 1
        if steps > max_steps:
            raise RuntimeError(f'Bytecode VM exceeded {max_steps} steps')
        op, arg = compiled.dictionary[compiled.program[pc - 1] - 1]
        pc += 1
        if op == OP_RETURN:
            pc = calls.pop()
        elif op == OP_PUSH_CONST:
            stack.append(arg)
        elif op == OP_PUSH_SLOT:
            stack.append(variables[dispatch.slots[arg - 1]])
        elif op == OP_SET_SLOT:
            variables[dispatch.slots[arg - 1]] = stack.pop()
        elif op == OP_CHANGE_SLOT:
            name = dispatch.slots[arg - 1]
            variables[name] = _to_num(variables[name]) + _to_num(stack.pop())
        elif op == OP_PUSH_VAR:
            stack.append(variables[dispatch.vars_read[arg - 1]])
        elif op == OP_SET_VAR:
            variables[dispatch.vars_set[arg - 1]] = stack.pop()
        elif op == OP_CHANGE_VAR:
            name = dispatch.vars_change[arg - 1]
            variables[name] = _to_num(variables[name]) + _to_num(stack.pop())
        elif op == OP_LIST_ITEM:
            idx = int(math.floor(_to_num(stack.pop())))
            lst = lists[dispatch.lists_item[arg - 1]]
            stack.append(lst[idx - 1] if 1 <= idx <= len(lst) else '')
        elif op == OP_LIST_REPLACE:
            val = stack.pop()
            idx = int(math.floor(_to_num(stack.pop())))
            lst = lists[dispatch.lists_replace[arg - 1]]
            if 1 <= idx <= len(lst):
                lst[idx - 1] = val
        elif op == OP_LIST_ADD:
            lst = lists[dispatch.lists_add[arg - 1]]
            val = stack.pop()
            if len(lst) < LIST_LIMIT:
                lst.append(val)
        elif op == OP_LIST_DELETE:
            raw_idx = stack.pop()
            lst = lists[dispatch.lists_delete[arg - 1]]
            if raw_idx == 'last':
                if lst:
                    lst.pop()
            else:
                idx = int(math.floor(_to_num(raw_idx)))
                if 1 <= idx <= len(lst):
                    lst.pop(idx - 1)
        elif op == OP_LIST_DELETE_ALL:
            lists[dispatch.lists_delete_all[arg - 1]].clear()
        elif op == OP_LIST_INSERT:
            idx = int(math.floor(_to_num(stack.pop())))
            val = stack.pop()
            lst = lists[dispatch.lists_insert[arg - 1]]
            if len(lst) < LIST_LIMIT and 1 <= idx <= len(lst) + 1:
                lst.insert(idx - 1, val)
        elif op == OP_LIST_LENGTH:
            stack.append(len(lists[dispatch.lists_length[arg - 1]]))
        elif op == OP_LIST_ITEMNUM:
            needle = stack.pop()
            lst = lists[dispatch.lists_itemnum[arg - 1]]
            found = next((i for i, item in enumerate(lst, 1) if _scratch_compare(item, needle) == 0), 0)
            stack.append(found)
        elif op == OP_LIST_CONTAINS:
            needle = stack.pop()
            lst = lists[dispatch.lists_contains[arg - 1]]
            stack.append(any(_scratch_compare(item, needle) == 0 for item in lst))
        elif op == OP_ADD:
            b, a = _to_num(stack.pop()), _to_num(stack.pop())
            stack.append(a + b)
        elif op == OP_SUB:
            b, a = _to_num(stack.pop()), _to_num(stack.pop())
            stack.append(a - b)
        elif op == OP_MUL:
            b, a = _to_num(stack.pop()), _to_num(stack.pop())
            stack.append(a * b)
        elif op == OP_DIV:
            b, a = _to_num(stack.pop()), _to_num(stack.pop())
            stack.append(a / b if b != 0 else float('inf'))
        elif op == OP_MOD:
            b, a = _to_num(stack.pop()), _to_num(stack.pop())
            stack.append(a % b)
        elif op == OP_ROUND:
            stack.append(math.floor(_to_num(stack.pop()) + 0.5))
        elif op == OP_MATHOP:
            stack.append(_apply_mathop(arg, _to_num(stack.pop())))
        elif op == OP_RANDOM:
            low, high = sorted((_to_num(stack.pop()), _to_num(stack.pop())))
            if low.is_integer() and high.is_integer():
                stack.append(random.randint(int(low), int(high)))
            else:
                stack.append(low + random.random() * (high - low))
        elif op == OP_JOIN:
            b, a = _to_str(stack.pop()), _to_str(stack.pop())
            stack.append(a + b)
        elif op == OP_LETTER_OF:
            text, idx = _to_str(stack.pop()), int(math.floor(_to_num(stack.pop())))
            stack.append(text[idx - 1] if 1 <= idx <= len(text) else '')
        elif op == OP_LENGTH:
            stack.append(len(_to_str(stack.pop())))
        elif op == OP_LT:
            b, a = stack.pop(), stack.pop()
            stack.append(_scratch_compare(a, b) < 0)
        elif op == OP_GT:
            b, a = stack.pop(), stack.pop()
            stack.append(_scratch_compare(a, b) > 0)
        elif op == OP_EQ:
            b, a = stack.pop(), stack.pop()
            stack.append(_scratch_compare(a, b) == 0)
        elif op == OP_AND:
            b, a = stack.pop(), stack.pop()
            stack.append(_is_true(a) and _is_true(b))
        elif op == OP_OR:
            b, a = stack.pop(), stack.pop()
            stack.append(_is_true(a) or _is_true(b))
        elif op == OP_NOT:
            stack.append(not _is_true(stack.pop()))
        elif op == OP_JUMP:
            pc = arg
        elif op == OP_JUMP_IF_FALSE:
            if not _is_true(stack.pop()):
                pc = arg
        elif op == OP_JUMP_IF_TRUE:
            if _is_true(stack.pop()):
                pc = arg
        elif op == OP_REPEAT_PUSH:
            count = int(math.floor(_to_num(stack.pop()) + 0.5))
            if count > 0:
                loops.append(count)
            else:
                pc = arg
        elif op == OP_REPEAT_NEXT:
            rem = loops[-1] - 1
            if rem > 0:
                loops[-1] = rem
                pc = arg
            else:
                loops.pop()
        elif op == OP_POP_LOOP:
            loops.pop()
        elif op == OP_CALL_BC:
            calls.append(pc)
            pc = arg
        elif op == OP_CALL_NATIVE:
            proc_name, arg_ids = dispatch.native_procs[arg - 1]
            call_args = [stack.pop() for _ in range(len(arg_ids))][::-1]
            if proc_name not in native_handlers:
                raise ValueError(f'Missing native handler for {proc_name}')
            native_handlers[proc_name](variables, lists, *call_args)
        elif op == OP_BROADCAST:
            broadcasts.append(dispatch.broadcasts[arg - 1])
        else:
            raise ValueError(f'Unknown bytecode op {op}')
