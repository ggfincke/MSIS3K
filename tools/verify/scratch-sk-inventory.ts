// tools/verify/scratch-sk-inventory.ts
// bind the stock campaign receipt to the archived map directory, clone pools and register order

import {readFile} from 'node:fs/promises'
import {resolve} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {inflateSync} from 'node:zlib'
import {certifiedCompactClones, mapLocalId, mapProcedures, normalizeId} from '../build/map-budget.ts'
import {SITE_LOAD} from '../core/limits.mjs'
import campaign from '../../engine/maps.json' with {type: 'json'}
import {
  COMPACT_ASSET_LIMIT, COMPACT_SAVE_LIMIT, SCRATCH_LIST_LIMIT, SK_SIMULATION_SPRITE, sha256,
  type SlotMap, type StaticArchiveSummary,
} from './scratch-types.ts'

export const SK_ZONES = campaign.zones.filter(zone => zone.issuer >= 6)
export const SK_MAPS = SK_ZONES.flatMap(zone => zone.maps.map(map => zone.id + '/' + map.act))
export const PROTOTYPE_MAPS = [...SK_MAPS.slice(0, 4), 'sky-sanctuary/2']
const COMPILER_LIMIT = 150_000
export const RECORD_LIMIT = 199_999

function count(value: unknown, max: number, min = 0): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= min && value <= max
}

function list(target: any, name: string): any[] {
  const entries = Object.values<any>(target.lists).filter(row => row[0] === name)
  if (entries.length !== 1 || !Array.isArray(entries[0][1])) throw Error('Missing or ambiguous list ' + name)
  return entries[0][1]
}

export function skRegisters(stage: any, receipt: any): SlotMap {
  const names = receipt.metrics.compaction.bytecode.registers
  const bindings = receipt.compiled?.slots
  const id = 'regs-' + sha256(JSON.stringify(names))
  const values = list(stage, 'simulation registers')
  if (!Array.isArray(names) || !count(names.length, COMPILER_LIMIT, 1) || new Set(names).size !== names.length
      || !bindings || typeof bindings !== 'object' || Array.isArray(bindings)
      || Object.keys(bindings).length !== names.length || values.length !== names.length
      || stage.lists[id]?.[1] !== values) throw Error('Stale or incomplete register directory')
  const scalars = new Set(Object.values<any>(stage.variables).map(row => row[0]))
  for (const [i, name] of names.entries()) {
    if (typeof name !== 'string' || !name || scalars.has(name) || !Object.hasOwn(bindings, name)
        || !isDeepStrictEqual(bindings[name], [1, i + 1, name])) throw Error('Invalid simulation register ' + (i + 1))
  }
  return bindings
}

function entryCall(blocks: any, parent: string, name: string, ids: string[]) {
  const id = blocks[parent].next
  const body = blocks[id]
  if (typeof id !== 'string' || body?.opcode !== 'procedures_call' || body.parent !== parent
      || body.shadow || body.topLevel || Object.keys(body.fields ?? {}).length
      || body.mutation?.proccode !== name || typeof body.mutation.argumentids !== 'string'
      || !isDeepStrictEqual(JSON.parse(body.mutation.argumentids), ids)
      || !isDeepStrictEqual(Object.keys(body.inputs ?? {}), ids))
    throw Error('Invalid entry call to ' + name)
  return body
}

function runnerInput(blocks: any, block: any, key: string) {
  const input = block?.inputs?.[key]
  if (!Array.isArray(input) || input.length !== 2 || input[0] !== 2 || typeof input[1] !== 'string')
    throw Error('Invalid map runner input ' + key)
  return blocks[input[1]]
}

// stock scratch can serialize the same number as a text or numeric shadow
function runnerNumber(input: any) {
  const literal = input?.[1]
  if (!Array.isArray(input) || input.length !== 2 || input[0] !== 1 ||
      !Array.isArray(literal) || literal.length !== 2 || ![4, 10].includes(literal[0]) ||
      typeof literal[1] !== 'number' && typeof literal[1] !== 'string') return NaN
  const value = Number(literal[1])
  return Number.isSafeInteger(value) && String(value) === String(literal[1]) ? value : NaN
}

function reporterSlot(input: any) {
  if (!Array.isArray(input)) return false
  return input[0] === 2 && input.length === 2 || input[0] === 3 && input.length === 3 &&
    (isDeepStrictEqual(input[2], [10, '']) || runnerNumber([1, input[2]]) === 0)
}

function localField(field: any, [name, id]: string[]) {
  return Array.isArray(field) && field.length === 2 && field[0] === name &&
    typeof field[1] === 'string' && normalizeId(field[1]) === id
}

function readsLocal(blocks: any, input: any, variable: string[]) {
  const source = input?.[1]
  const reporter = typeof source === 'string' ? blocks[source] : undefined
  return reporterSlot(input) && (reporter ? reporter.opcode === 'data_variable' && reporter.next == null &&
    !Object.keys(reporter.inputs ?? {}).length && localField(reporter.fields?.VARIABLE, variable)
    : Array.isArray(source) && source[0] === 12 && localField(source.slice(1), variable))
}

function runnerTest(blocks: any, block: any, op: string, variable: string[], value = 0) {
  const test = runnerInput(blocks, block, 'CONDITION')
  if (test?.opcode !== op || test.next != null || !readsLocal(blocks, test.inputs?.OPERAND1, variable) ||
      Object.keys(test.inputs).length !== 2 || Object.keys(test.fields ?? {}).length ||
      runnerNumber(test.inputs.OPERAND2) !== value) throw Error('Invalid interpreter pause condition')
}

function stopsScript(stop: any, option = 'this script') {
  const field = stop?.fields?.STOP_OPTION
  return stop?.opcode === 'control_stop' && Array.isArray(field) && field[0] === option &&
    stop.next == null && !Object.keys(stop.inputs ?? {}).length
}

function runnerList(sim: any, name: string) {
  const entries = Object.entries<any>(sim.lists).filter(([, row]) => row[0] === name)
  if (entries.length !== 1 || !isDeepStrictEqual(entries[0][1], [name, []]))
    throw Error('Invalid interpreter list ' + name)
  const id = normalizeId(entries[0][0])
  const ids = [sim.variables, sim.lists, sim.broadcasts].flatMap(group => Object.keys(group ?? {}))
  if (!id || Object.hasOwn(Object.prototype, id) || ids.filter(raw => normalizeId(raw) === id).length !== 1)
    throw Error('Ambiguous interpreter list ' + name)
  return [name, id]
}

function listRead(blocks: any, read: any, dest: string[], list: string[], index?: string[]) {
  const input = read?.inputs?.VALUE
  const value = typeof input?.[1] === 'string' ? blocks[input[1]] : undefined
  if (read?.opcode !== 'data_setvariableto' || !localField(read.fields?.VARIABLE, dest) ||
      Object.keys(read.inputs ?? {}).length !== 1 || !reporterSlot(input) || !value || value.next != null ||
      !localField(value.fields?.LIST, list) || Object.keys(value.inputs ?? {}).length !== Number(!!index) ||
      (index ? value.opcode !== 'data_itemoflist' || !readsLocal(blocks, value.inputs.INDEX, index)
        : value.opcode !== 'data_lengthoflist')) throw Error('Invalid interpreter read into ' + dest[0])
}

// a missing link ends the script even if the archive contains a block named "null" or "undefined"
function runnerNext(blocks: any, block: any) {
  if (typeof block?.next !== 'string') throw Error('Missing interpreter step')
  return blocks[block.next]
}

// both a deferred argument and the caller's pc use the same length, read and delete sequence
function stackPop(blocks: any, length: any, size: string[], stack: string[], dest: string[]) {
  const read = runnerNext(blocks, length), remove = runnerNext(blocks, read)
  listRead(blocks, length, size, stack)
  listRead(blocks, read, dest, stack, size)
  if (remove?.opcode !== 'data_deleteoflist' || !localField(remove.fields?.LIST, stack) ||
      Object.keys(remove.inputs ?? {}).length !== 1 || !readsLocal(blocks, remove.inputs.INDEX, size))
    throw Error('Invalid interpreter pop from ' + stack[0])
  return remove
}

type MapProcedure = ReturnType<typeof mapProcedures>['procedure']
type NativeTargets = {reserved: Set<string>, procedure: MapProcedure}

// each argument pops the last value off the stack into a local, in reverse argument order
function nativeCall(sim: any, block: any, {reserved, procedure}: NativeTargets, deferred: boolean) {
  const {blocks} = sim
  const pops = []
  while (block?.opcode === 'data_setvariableto') {
    const argument = runnerNext(blocks, block), remove = runnerNext(blocks, argument)
    if (remove?.opcode !== 'data_deleteoflist' || pops.length >= 4) throw Error('Invalid native argument stack')
    pops.push(block)
    block = runnerNext(blocks, remove)
  }
  const name = block?.mutation?.proccode
  if (block?.opcode !== 'procedures_call' || typeof name !== 'string' || !name || reserved.has(name) ||
      block.next != null || Object.keys(block.fields ?? {}).length || typeof block.mutation.argumentids !== 'string')
    throw Error('Invalid native map call')
  // the compiler allocates one slot per native target across immediate & waiting calls
  reserved.add(name)
  const {ids, definition} = procedure(name)
  if (deferred) {
    const warp = blocks[definition.inputs.custom_block[1]].mutation.warp
    if ((warp !== false && warp !== 'false') || definition.next == null)
      throw Error('Invalid waiting procedure ' + name)
  }
  if (!isDeepStrictEqual(JSON.parse(block.mutation.argumentids), ids) || ids.length !== pops.length ||
      Object.keys(block.inputs ?? {}).length !== ids.length || !ids.every(id => Object.hasOwn(block.inputs, id)))
    throw Error('Invalid native arguments for ' + name)
  if (!ids.length) return
  const stack = runnerList(sim, 'sk_vm_stack')
  const size = ['sk_vm_len', mapLocalId(sim, 'sk_vm_len')]
  for (const [i, length] of pops.reverse().entries()) {
    const key = 'sk_vm_p' + i, local = [key, mapLocalId(sim, key)]
    stackPop(blocks, length, size, stack, local)
    if (!readsLocal(blocks, block.inputs[ids[i]], local)) throw Error('Invalid native argument ' + key)
  }
}

// the native dispatcher numbers waiting calls from one. the caller splits the same range at its midpoint
function checkDeferred(sim: any, block: any, pause: string[], lo: number, hi: number, targets: NativeTargets) {
  const {blocks} = sim
  if (hi - lo > 1) {
    const mid = Math.floor((lo + hi) / 2)
    if (block?.opcode !== 'control_if_else' || block.next != null || Object.keys(block.inputs ?? {}).length !== 3 ||
        Object.keys(block.fields ?? {}).length) throw Error('Missing deferred branch')
    runnerTest(blocks, block, 'operator_lt', pause, mid + 1)
    checkDeferred(sim, runnerInput(blocks, block, 'SUBSTACK'), pause, lo, mid, targets)
    checkDeferred(sim, runnerInput(blocks, block, 'SUBSTACK2'), pause, mid, hi, targets)
    return
  }
  nativeCall(sim, block, targets, true)
}

// walk both generated decision trees in dispatch order. an unattached write cannot satisfy a pause
function dispatchLeaves(sim: any, root: any, selector: string) {
  const {blocks} = sim
  const variable = [selector, mapLocalId(sim, selector)]
  const leaves: any[] = []
  function visit(block: any) {
    if (block?.opcode !== 'control_if_else') {
      leaves.push(block)
      return
    }
    if (block.next != null || !block.inputs?.CONDITION || Object.keys(block.fields ?? {}).length ||
        Object.keys(block.inputs).some(key => !['CONDITION', 'SUBSTACK', 'SUBSTACK2'].includes(key)))
      throw Error('Invalid interpreter dispatch')
    for (const key of ['SUBSTACK', 'SUBSTACK2']) {
      // unused opcodes still occupy a selector index when the emitter omits their substack
      if (selector === 'sk_vm_op' && !Object.hasOwn(block.inputs, key)) leaves.push(undefined)
      else visit(runnerInput(blocks, block, key))
      if (key === 'SUBSTACK') runnerTest(blocks, block, 'operator_lt', variable, leaves.length + 1)
    }
  }
  visit(root)
  return leaves
}

// both the return instruction and the resident runner must restore the caller's pc
function checkReturn(sim: any, length: any, calls: string[], pc: string[]) {
  const size = ['sk_vm_len', mapLocalId(sim, 'sk_vm_len')]
  if (stackPop(sim.blocks, length, size, calls, pc).next != null)
    throw Error('Unexpected code after interpreter return')
}

function checkJump(blocks: any, jump: any, pc: string[], arg: string[]) {
  if (jump?.opcode !== 'data_setvariableto' || Object.keys(jump.fields ?? {}).length !== 1 ||
      !localField(jump.fields?.VARIABLE, pc) || jump.next != null ||
      Object.keys(jump.inputs ?? {}).length !== 1 || !readsLocal(blocks, jump.inputs.VALUE, arg))
    throw Error('Invalid interpreter jump')
}

// a bytecode call saves the already advanced pc before jumping to the operand
function checkBytecodeCall(blocks: any, save: any, calls: string[], pc: string[], arg: string[]) {
  if (save.opcode !== 'data_addtolist' || Object.keys(save.fields ?? {}).length !== 1 || !localField(save.fields?.LIST, calls) ||
      Object.keys(save.inputs ?? {}).length !== 1 || !readsLocal(blocks, save.inputs.ITEM, pc))
    throw Error('Invalid interpreter bytecode call')
  checkJump(blocks, runnerNext(blocks, save), pc, arg)
}

// the math table is unconditional, even on maps that use none of its functions
const mathHelper = 'apply math function'

// runtime.py omits these leaves and their procedures together when a dispatch table is empty
const tableOpcodes = new Map<number, [name: string, pops: number]>([
  [3, ['read variable', 0]], [4, ['write variable', 1]], [5, ['change variable', 1]], [6, ['read list item', 1]],
  [7, ['replace list item', 2]], [8, ['append list item', 1]], [9, ['delete list item', 1]], [10, ['clear selected list', 0]],
  [11, ['insert list item', 2]], [12, ['read list length', 0]], [13, ['find list index', 1]], [14, ['check list membership', 1]],
  [39, ['call native procedure', 0]], [40, ['send message', 0]],
])

// the helper consumes its operands from locals. a two-operand instruction pops b before a
function checkTableCall(sim: any, block: any, [name, pops]: [string, number]) {
  if (pops) {
    const size = ['sk_vm_len', mapLocalId(sim, 'sk_vm_len')], stack = runnerList(sim, 'sk_vm_stack')
    for (const key of pops === 2 ? ['sk_vm_b', 'sk_vm_a'] : ['sk_vm_a']) {
      const pop = stackPop(sim.blocks, block, size, stack, [key, mapLocalId(sim, key)])
      block = runnerNext(sim.blocks, pop)
    }
  }
  if (block?.opcode !== 'procedures_call' || block.mutation?.proccode !== name ||
      block.mutation.argumentids !== '[]' || Object.keys(block.inputs ?? {}).length || Object.keys(block.fields ?? {}).length ||
      (name !== 'call native procedure' && block.next != null)) throw Error('Invalid interpreter call to ' + name)
}

// page faults retry the same instruction. a resident instruction advances once before dispatch
function checkInstruction(sim: any, fault: any, entry: string[], pc: string[], atomic: Set<string>) {
  const {blocks} = sim
  const op = runnerNext(blocks, fault), arg = runnerNext(blocks, op), advance = runnerNext(blocks, arg)
  listRead(blocks, op, ['sk_vm_op', mapLocalId(sim, 'sk_vm_op')], runnerList(sim, 'sk_cmd_ops'), entry)
  const operand = ['sk_vm_arg', mapLocalId(sim, 'sk_vm_arg')]
  listRead(blocks, arg, operand, runnerList(sim, 'sk_cmd_operands'), entry)
  if (advance?.opcode !== 'data_changevariableby' || !localField(advance.fields?.VARIABLE, pc) ||
      Object.keys(advance.inputs ?? {}).length !== 1 || runnerNumber(advance.inputs.VALUE) !== 1)
    throw Error('Invalid interpreter program counter advance')
  const dispatch = runnerNext(blocks, advance)
  if (dispatch?.opcode !== 'control_if_else') throw Error('Missing interpreter dispatch')
  const ops = dispatchLeaves(sim, dispatch, 'sk_vm_op')
  if (ops.length !== 43) throw Error('Incomplete interpreter dispatch')
  for (const [index, op] of ops.entries()) {
    const table = tableOpcodes.get(index + 1)
    if (Boolean(op) !== (!table || atomic.has(table[0]))) throw Error('Invalid interpreter opcode ' + (index + 1))
    if (op && table) checkTableCall(sim, op, table)
  }
  // return, math, jump and bytecode call have fixed selectors even when the optional tables are empty
  const calls = runnerList(sim, 'sk_vm_calls')
  checkReturn(sim, ops[0], calls, pc)
  checkTableCall(sim, ops[20], [mathHelper, 1])
  checkJump(blocks, ops[31], pc, operand)
  checkBytecodeCall(blocks, ops[37], calls, pc, operand)
  return ops
}

function checkNativeDispatch(sim: any, ops: any[], native: any, pause: string[], writes: Set<any>, targets: NativeTargets) {
  const {blocks} = sim
  let index = 0
  for (const leaf of dispatchLeaves(sim, native, 'sk_vm_arg')) {
    if (writes.delete(leaf)) {
      if (leaf.next != null || runnerNumber(leaf.inputs.VALUE) !== ++index) throw Error('Invalid deferred signal order')
    } else nativeCall(sim, leaf, targets, false)
  }
  if (writes.size) throw Error('Missing deferred signal')
  const calls = ops.filter(b =>
    b?.opcode === 'procedures_call' && b.mutation?.proccode === 'call native procedure')
  const call = calls[0]
  // scratch_edition/sk/bytecode.py assigns OP_CALL_NATIVE the one-based opcode 39
  if (calls.length !== 1 || ops[39 - 1] !== call) throw Error('Invalid native dispatch call')
  if (!index) {
    if (call.next != null) throw Error('Unexpected native pause return')
    return 0
  }
  const stop = runnerNext(blocks, call)
  if (stop?.opcode !== 'control_if' || stop.next != null || Object.keys(stop.inputs ?? {}).length !== 2 ||
      !stopsScript(runnerInput(blocks, stop, 'SUBSTACK'))) throw Error('Invalid native pause return')
  runnerTest(blocks, stop, 'operator_gt', pause)
  return index
}

function readsEntry(blocks: any, input: any) {
  const reporter = blocks[input?.[1]]
  const value = reporter?.fields?.VALUE
  return reporterSlot(input) && typeof input[1] === 'string' &&
    reporter?.opcode === 'argument_reporter_string_number' && !reporter.shadow && !reporter.topLevel &&
    reporter.next == null && !Object.keys(reporter.inputs ?? {}).length &&
    isDeepStrictEqual(Object.keys(reporter.fields ?? {}), ['VALUE']) &&
    (isDeepStrictEqual(value, ['entry']) || isDeepStrictEqual(value, ['entry', null]))
}

// positive entries save the caller's pc and push a sentinel. a zero entry resumes the suspended call
function checkResidentEntry(sim: any, init: any, resident: any) {
  const {blocks} = sim
  const pc = ['sk_vm_pc', mapLocalId(sim, 'sk_vm_pc')], calls = runnerList(sim, 'sk_vm_calls')
  const test = runnerInput(blocks, init, 'CONDITION')
  const save = runnerInput(blocks, init, 'SUBSTACK'), push = runnerNext(blocks, save), jump = runnerNext(blocks, push)
  if (Object.keys(init.inputs).length !== 2 || test?.opcode !== 'operator_gt' || test.next != null ||
      Object.keys(test.inputs ?? {}).length !== 2 || !readsEntry(blocks, test.inputs.OPERAND1) ||
      runnerNumber(test.inputs.OPERAND2) !== 0 ||
      ![save, push].every(b => b?.opcode === 'data_addtolist' && localField(b.fields?.LIST, calls) &&
        Object.keys(b.inputs ?? {}).length === 1) ||
      !readsLocal(blocks, save.inputs.ITEM, pc) || runnerNumber(push.inputs.ITEM) !== -1 ||
      jump?.opcode !== 'data_setvariableto' || !localField(jump.fields?.VARIABLE, pc) || jump.next != null ||
      Object.keys(jump.inputs ?? {}).length !== 1 || !readsEntry(blocks, jump.inputs.VALUE))
    throw Error('Invalid resident interpreter entry')
  runnerTest(blocks, resident, 'operator_lt', pc, 1)
  checkReturn(sim, runnerNext(blocks, resident), calls, pc)
  return pc
}

function checkProgramBounds(blocks: any, bounds: any, pc: string[], program: string[]) {
  const test = runnerInput(blocks, bounds, 'CONDITION')
  const input = test?.inputs?.OPERAND2
  const length = typeof input?.[1] === 'string' ? blocks[input[1]] : undefined
  if (Object.keys(bounds.inputs).length !== 2 || test?.opcode !== 'operator_gt' || test.next != null ||
      Object.keys(test.inputs ?? {}).length !== 2 || !readsLocal(blocks, test.inputs.OPERAND1, pc) ||
      !reporterSlot(input) || length?.opcode !== 'data_lengthoflist' || length.next != null ||
      !localField(length.fields?.LIST, program) || Object.keys(length.inputs ?? {}).length ||
      !stopsScript(runnerInput(blocks, bounds, 'SUBSTACK'), 'all'))
    throw Error('Invalid interpreter program bounds')
}

function checkPauseLoop(sim: any, start: any, loop: any, branch: any, guard: any,
  {labels, procedure, atomic}: {labels: string[], procedure: MapProcedure, atomic: Set<string>}) {
  const {blocks} = sim
  const pause = ['sk_vm_pause', mapLocalId(sim, 'sk_vm_pause')]
  const init = runnerNext(blocks, start), resident = runnerNext(blocks, init)
  if (init?.opcode !== 'control_if' || resident?.opcode !== 'control_repeat_until')
    throw Error('Missing resident interpreter')
  const pc = checkResidentEntry(sim, init, resident)
  const bounds = runnerInput(blocks, resident, 'SUBSTACK'), read = runnerNext(blocks, bounds), fault = runnerNext(blocks, read)
  if (bounds?.opcode !== 'control_if' || read?.opcode !== 'data_setvariableto' || fault?.opcode !== 'control_if')
    throw Error('Missing interpreter page check')
  const entry = ['sk_vm_entry', mapLocalId(sim, 'sk_vm_entry')]
  const program = runnerList(sim, 'sk_cmd_program')
  checkProgramBounds(blocks, bounds, pc, program)
  listRead(blocks, read, entry, program, pc)
  runnerTest(blocks, fault, 'operator_equals', entry)
  const dispatch = checkInstruction(sim, fault, entry, pc, atomic)
  const signal = runnerInput(blocks, fault, 'SUBSTACK')
  const writes = Object.values<any>(blocks).filter(b =>
    (b.fields?.VARIABLE?.[0] === pause[0] || normalizeId(b.fields?.VARIABLE?.[1]) === pause[1]) &&
    ['data_setvariableto', 'data_changevariableby', 'control_for_each'].includes(b.opcode))
  if (!writes.includes(start) || !writes.includes(signal) || !writes.every(b =>
    b.opcode === 'data_setvariableto' && localField(b.fields.VARIABLE, pause) &&
    isDeepStrictEqual(Object.keys(b.inputs ?? {}), ['VALUE'])) ||
    runnerNumber(start.inputs.VALUE) !== 0 || runnerNumber(signal.inputs.VALUE) !== -1 ||
    !stopsScript(runnerNext(blocks, signal)))
    throw Error('Invalid interpreter pause signal')
  const deferred = writes.filter(b => b !== start && b !== signal)
  if ((branch.opcode === 'control_if_else') !== !!deferred.length ||
      Object.keys(branch.inputs).length !== (deferred.length ? 3 : 2)) throw Error('Invalid deferred map signals')
  const name = 'call native procedure'
  if (deferred.length || atomic.has(name)) {
    const {definition} = procedure(name)
    const reserved = new Set([...atomic, 'run sk code at %s', 'find command page', ...labels])
    const targets = {reserved, procedure}
    const count = checkNativeDispatch(sim, dispatch, blocks[definition.next], pause, new Set(deferred), targets)
    if (count) {
      checkDeferred(sim, runnerInput(blocks, branch, 'SUBSTACK2'), pause, 0, count, targets)
    }
  }
  runnerTest(blocks, loop, 'operator_equals', pause)
  runnerTest(blocks, branch, 'operator_lt', pause)
  runnerTest(blocks, guard, 'operator_equals', pause)
  const fetch = runnerInput(blocks, branch, 'SUBSTACK'), stop = runnerInput(blocks, guard, 'SUBSTACK')
  if (fetch?.opcode !== 'procedures_call' || fetch.mutation?.proccode !== 'find command page' || fetch.next != null ||
      fetch.mutation.argumentids !== '[]' || Object.keys(fetch.inputs ?? {}).length || Object.keys(fetch.fields ?? {}).length ||
      guard.next != null || !stopsScript(stop)) throw Error('Invalid map interpreter pause handling')
}

// the first call forwards the map address. only the later resume call can pass zero
function checkRunner(sim: any, labels: string[]) {
  const blocks = sim.blocks
  const runner = 'run sk code at %s', ready = 'run ready code %s'
  // the resident pass and its table helpers run atomically. the driver and map loaders can wait
  const symbols = new Set(Object.values<any>(blocks).map(b => b?.mutation?.proccode))
  const atomic = new Set([ready, mathHelper])
  for (const [name] of tableOpcodes.values()) if (symbols.has(name)) atomic.add(name)
  const {procedure, checkLinks} = mapProcedures(sim, [runner, ...labels], atomic)
  const {defId, definition, ids, names} = procedure(runner)
  const target = procedure(ready)
  const call = entryCall(blocks, defId, ready, target.ids)
  const input = call.inputs[target.ids[0]]
  const loop = typeof call.next === 'string' ? blocks[call.next] : undefined
  const branch = runnerInput(blocks, loop, 'SUBSTACK')
  if (names[0] !== 'entry' || target.names[0] !== 'entry'
      || loop?.opcode !== 'control_repeat_until' || loop.next != null
      || !['control_if', 'control_if_else'].includes(branch?.opcode)
      || !readsEntry(blocks, input) || blocks[input[1]].parent !== definition.next)
    throw Error('Invalid map entry forwarding')
  const resume = entryCall(blocks, loop.inputs.SUBSTACK[1], ready, target.ids)
  if (runnerNumber(resume.inputs[target.ids[0]]) !== 0
      || typeof resume.next !== 'string' || blocks[resume.next]?.opcode !== 'control_if')
    throw Error('Invalid map interpreter resume')
  checkPauseLoop(sim, blocks[target.definition.next], loop, branch, blocks[resume.next], {labels, procedure, atomic})
  checkLinks()
  return {runner, ids, procedure}
}

// each held map owns a contiguous range at the end of the program and a single entry in the editor
function checkLoaders(stage: any, sim: any, maps: string[], pages: Record<string, unknown>, spans: number[][]) {
  const blocks = sim.blocks
  const labels = maps.map(key => 'load ' + key.replace('/', ' map '))
  const {runner, ids, procedure} = checkRunner(sim, labels)
  const starts = list(stage, 'pack command records'), counts = list(stage, 'pack command counts')
  if (!pages || Array.isArray(pages) || !isDeepStrictEqual(Object.keys(pages), maps)
      || starts.length !== maps.length || counts.length !== maps.length)
    throw Error('Invalid map command directory')
  let cursor = 0
  for (const [index, key] of maps.entries()) {
    const {defId} = procedure(labels[index])
    const body = entryCall(blocks, defId, runner, ids)
    const page = pages[key]
    if (body.next != null || !Array.isArray(page) || page.length !== 2
        || !isDeepStrictEqual(body.inputs, {[ids[0]]: [1, [4, page[0]]]})
        || !count(page[1], COMPILER_LIMIT, 1) || spans[cursor]?.[0] !== page[0])
      throw Error('Stale loader entry for ' + key)
    const first = cursor
    let remaining = page[1]
    while (remaining > 0 && cursor < spans.length) remaining -= spans[cursor++][1]
    if (remaining !== 0 || starts[index] !== spans[first][2] || counts[index] !== cursor - first)
      throw Error('Incomplete command pages for ' + key)
  }
  if (cursor !== spans.length) throw Error('Unclaimed map commands')
}

function checkRecords(stage: any, sim: any, compact: any, maps: string[]) {
  const starts = list(sim, 'record start directory')
  const sizes = list(sim, 'record size directory')
  const kinds = list(sim, 'record kinds')
  const addresses = list(sim, 'record code starts')
  const counts = list(sim, 'record code counts')
  const first = list(stage, 'pack first records')
  const lengths = list(stage, 'pack record counts')
  const actStarts = list(stage, 'pack act starts')
  const actSizes = list(stage, 'pack act sizes')
  const records = compact.records
  if (!Array.isArray(records) || !records.length
      || [starts, sizes, kinds, addresses, counts, list(sim, 'record adler directory')].some(xs => xs.length !== records.length)
      || [first, lengths, actStarts, actSizes].some(xs => xs.length !== maps.length)) throw Error('Incomplete record directory')
  const spans: number[][] = []
  const order = ['geometry', 'shared geometry', 'table archive', 'command archive', 'shared commands', 'act commands']
  let offset = 0, pc = 1, previous = 0
  for (const [i, record] of records.entries()) {
    if (!count(sizes[i], RECORD_LIMIT) || starts[i] !== (sizes[i] ? offset : -i - 1)
        || !isDeepStrictEqual(record, {id: i + 1, kind: kinds[i], start: starts[i], size: sizes[i]}))
      throw Error('Invalid optical extent ' + (i + 1))
    const kind = order.indexOf(kinds[i])
    if (kind < previous || (kind >= 4) !== (counts[i] > 0)) throw Error('Invalid optical page order')
    if (kind === 5) spans.push([addresses[i], counts[i], i + 1])
    previous = kind
    offset += sizes[i]
    if (!count(counts[i], COMPILER_LIMIT) || addresses[i] !== (counts[i] ? pc : 0))
      throw Error('Invalid command address ' + (i + 1))
    pc += counts[i]
  }
  const bytecode = compact.bytecode
  if (!count(bytecode.dictionaryEntries, COMPILER_LIMIT, 1) || !count(bytecode.programInstructions, COMPILER_LIMIT, 1)
      || pc !== bytecode.programInstructions + 1 || !kinds.includes('table archive') || !kinds.includes('command archive'))
    throw Error('Invalid command or table inventory')
  checkLoaders(stage, sim, maps, bytecode.pages, spans)
  let next = 1
  for (const [i, key] of maps.entries()) {
    const end = next - 1 + lengths[i]
    if (first[i] !== next || !count(lengths[i], records.length, 1) || end > records.length
        || kinds.slice(next - 1, end).some(kind => kind !== 'geometry')
        || actStarts[i] !== starts[next - 1]
        || actSizes[i] !== sizes.slice(next - 1, end).reduce((a, b) => a + b, 0)
        || !count(compact.lists?.mapItems?.[key], Number.MAX_SAFE_INTEGER, 1))
      throw Error('Missing map data or commands for ' + key)
    next = end + 1
  }
  if (kinds.slice(next - 1).includes('geometry')) throw Error('Unclaimed geometry records')
}

// mirror scratch_edition/stored.py's unfiltered 4-bit layout, excluding the padding around the 15 tiles
function decodeSheet(png: Buffer) {
  const stride = 1025
  const chunks: Buffer[] = []
  if (png.readUInt32BE(16) !== 2048 || png.readUInt32BE(20) !== 1024 || png[24] !== 4 || png[25] !== 3)
    throw Error('Unexpected optical image dimensions or encoding')
  for (let at = 8; at < png.length;) {
    const length = png.readUInt32BE(at)
    if (at + length + 12 > png.length) throw Error('Truncated optical sheet')
    if (png.toString('ascii', at + 4, at + 8) === 'IDAT') chunks.push(png.subarray(at + 8, at + 8 + length))
    at += length + 12
  }
  const raw = inflateSync(Buffer.concat(chunks), {maxOutputLength: stride * 1024})
  if (raw.length !== stride * 1024) throw Error('Incomplete optical sheet')
  const data = Buffer.alloc(15 * 204 * 340)
  for (let tile = 0; tile < 15; tile++) {
    for (let y = 0; y < 340; y++) {
      const row = (Math.floor(tile / 5) * 340 + y) * stride
      if (raw[row] !== 0) throw Error('Filtered optical sheet')
      const start = row + 1 + tile % 5 * 204
      raw.copy(data, (tile * 340 + y) * 204, start, start + 204)
    }
  }
  return data
}

async function checkSheets(project: any, sim: any, compact: any, readAsset: (path: string) => Promise<Buffer>) {
  const sheets = project.targets.find((t: any) => t.name === 'Level data sheets')?.costumes
  if (!sheets?.length || !Array.isArray(compact.sheets) || sheets.length !== compact.sheets.length)
    throw Error('Missing optical sheets')
  const bank: Buffer[] = []
  for (const [i, costume] of sheets.entries()) {
    const sheet = compact.sheets[i]
    const png = await readAsset(costume.md5ext)
    const data = decodeSheet(png)
    if (sheet.md5ext !== costume.md5ext || sheet.name !== costume.name || costume.bitmapResolution !== 2
        || costume.rotationCenterX !== 1 || costume.rotationCenterY !== 1
        || sheet.pngBytes !== png.length || sheet.dataSha256 !== sha256(data)) throw Error('Stale optical sheet ' + i)
    bank.push(data)
  }
  const bytes = Buffer.concat(bank)
  const adlers = list(sim, 'record adler directory')
  let offset = 0
  for (const [i, record] of compact.records.entries()) {
    let a = 1, b = 0
    const end = offset + record.size
    if (end > bytes.length) throw Error('Truncated optical inventory')
    while (offset < end) {
      a = (a + bytes[offset++]) % 65521
      b = (b + a) % 65521
    }
    if (b * 65536 + a !== adlers[i]) throw Error('Unexpected optical payload ' + (i + 1))
  }
  if (bytes.length - offset >= bank[0].length || bytes.subarray(offset).some(Boolean))
    throw Error('Unclaimed optical data')
  return bytes
}

function checkCapacity(metrics: any, info: StaticArchiveSummary) {
  const {bytecode, lists, records} = metrics.compaction
  const fields = lists.fieldLengths
  const lengths = Object.values<number>(fields)
  if (!lengths.every(n => count(n, SCRATCH_LIST_LIMIT))
      || metrics.maxListLength !== Math.max(info.maxListLength.length, ...lengths)
      || metrics.withinRawLimit !== true || metrics.withinAssetLimit !== true || metrics.withinListLimit !== true
      || metrics.saveLimit !== COMPACT_SAVE_LIMIT || metrics.assetLimit !== COMPACT_ASSET_LIMIT
      || metrics.listLimit !== SCRATCH_LIST_LIMIT || metrics.largestAsset?.bytes !== info.largestAsset.bytes
      || fields.sk_cmd_program !== bytecode.programInstructions || fields.sk_cmd_ops !== bytecode.dictionaryEntries
      || fields.sk_cmd_operands !== bytecode.dictionaryEntries || fields['simulation registers'] !== bytecode.registers.length
      || fields.sk_encoded_bytes !== Math.max(...records.map((record: any) => record.size))
      || fields['level page buffer'] !== 2048 || !count(fields.sk_field_buf, SCRATCH_LIST_LIMIT, 16_384))
    throw Error('Invalid &K capacity receipt')
}

// recheck the source project's loader operands and command spans on resume without inflating media
export function checkSkDirectory(project: any, metrics: any, info: StaticArchiveSummary, maps: string[]) {
  const stage = project.targets.find((target: any) => target.isStage)
  const sims = project.targets.filter((target: any) => !target.isStage && target.name === SK_SIMULATION_SPRITE)
  const held = [...new Set(maps.map(key => key.split('/')[0]))]
  if (sims.length !== 1 || !isDeepStrictEqual(list(stage, 'pack acts'), maps)
      || !isDeepStrictEqual(list(stage, 'pack zones'), held) || info.maxListLength.length > COMPILER_LIMIT)
    throw Error('Expected one shared simulation and the complete ordered &K directory')
  checkRecords(stage, sims[0], metrics.compaction, maps)
  checkCapacity(metrics, info)
  return {stage, sim: sims[0], held}
}

export async function checkSkReceipt(
  project: any, info: StaticArchiveSummary, readAsset: (path: string) => Promise<Buffer>, manifest?: string, prototype = false,
  onRecords?: (compact: any, bytes: Buffer) => void,
) {
  const manifestUsed = manifest ? resolve(manifest) : info.path.replace(/\.sb3$/i, '.json')
  const receipt = JSON.parse(await readFile(manifestUsed, 'utf8'))
  const maps = prototype ? PROTOTYPE_MAPS : SK_MAPS
  const compact = receipt.metrics?.compaction
  const requests = project.targets.reduce((total: number, t: any) => total + t.costumes.length + t.sounds.length, 0)
  const warning = requests > SITE_LOAD.warnRequests ? 'Asset requests exceed ' + SITE_LOAD.warnRequests : null
  if (!info.path.endsWith('.sb3') || !info.withinAssetLimit || !info.withinSaveLimit || !info.withinListLimit
      || info.extensionProblems.length || receipt.schemaVersion !== 1 || receipt.campaign !== 'sk'
      || receipt.status !== 'candidate' || receipt.zone !== SK_ZONES[0].id || receipt.prototype !== prototype
      || receipt.sha256 !== info.sha256 || receipt.projectSha256 !== info.projectJsonSha256
      || receipt.archiveBytes !== info.archiveBytes || receipt.projectBytes !== info.projectJsonBytes
      || receipt.assetRequests !== requests || receipt.loadWarning !== warning
      || receipt.metrics?.projectJsonBytes !== info.projectJsonBytes
      || !count(receipt.metrics?.maxListLength, 200_000) || receipt.metrics?.assetCount !== info.assetCount
      || receipt.assetCount !== info.assetCount || receipt.saveLimit !== COMPACT_SAVE_LIMIT
      || !count(receipt.headlessFreshBytes, COMPACT_SAVE_LIMIT, 1) || receipt.static?.error !== 0
      || receipt.roundTrip?.lossless !== true || receipt.roundTrip?.contentExact !== true
      || !count(receipt.sources?.files, Number.MAX_SAFE_INTEGER, 1) || !/^[a-f0-9]{64}$/.test(receipt.sources?.sha256)
      || compact?.prototype !== prototype || !isDeepStrictEqual(compact.maps, maps))
    throw Error('Invalid, mismatched or wrong-scope &K receipt ' + manifestUsed)
  const {stage, sim, held} = checkSkDirectory(project, receipt.metrics, info, maps)
  const bytes = await checkSheets(project, sim, compact, readAsset)
  const {programInstructions, dictionaryEntries, pages} = compact.bytecode
  const commands = {programInstructions, dictionaryEntries, pages: pages as Record<string, [number, number]>}
  const cloneBounds = certifiedCompactClones(project, compact, prototype, bytes)
  const slots = skRegisters(stage, receipt)
  onRecords?.(compact, bytes)
  return {slots, manifestUsed, maps, held, prototype, commands, cloneBounds,
    mapItems: compact.lists.mapItems as Record<string, number>}
}
