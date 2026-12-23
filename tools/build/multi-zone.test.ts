// tools/build/multi-zone.test.ts
// drive the real tools/build/multi_zone.py merge over three small zones & run the zone starts it writes for held sprites

import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {dirname, resolve} from 'node:path'
import {before, test} from 'node:test'
import {fileURLToPath} from 'node:url'
import {pythonEnv} from '../core/toolkit-root.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')

// the merged json is the toolkit's definition tree, read here only through the helpers below
type Tree = Record<string, any>
type Value = number | string
type Outcome = {merged: Tree} | {rejected: string}
type Write = [string, Value]

const OWNER = 'music:s3k_zone_owner'
// the parameter part tools/build/multi_zone_fixture.py gives play_step
const STEP_PARAMETER = {kind: 'parameter', localKey: 'n', name: 'n', parameterType: 'number', defaultValue: 0}

// --- a reader for the blocks the merge writes ---

const inputOf = (node: Tree, name: string) => {
  const entry = (node.inputs ?? []).find((input: Tree) => input.name === name)
  assert.ok(entry, `${node.opcode} has no ${name} input`)
  return entry.value as Tree
}
const declarationOf = (node: Tree, name: string) => {
  const entry = (node.fields ?? []).find((field: Tree) => field.name === name)
  assert.ok(entry?.value?.value?.entityKind === 'declaration', `${node.opcode} names no ${name} declaration`)
  return entry.value.value.id as string
}
const blocksOf = (sequence: Tree | undefined): Tree[] => sequence?.blocks ?? []
// a script's message, or undefined for any other hat
const messageOf = (script: Tree) => {
  const hat = script.file.root?.hat
  return hat?.opcode === 'event_whenbroadcastreceived' ? declarationOf(hat, 'BROADCAST_OPTION') : undefined
}
// one sprite's (and the stage's) variables & lists, running its scripts & procedures in order & logging each write;
// any block the merge is not expected to write throws
class Sprite {
  variables = new Map<string, Value>()
  lists = new Map<string, Value[]>()
  procedures = new Map<string, Tree>()
  log: Write[] = []
  scripts: Tree[]

  constructor(definition: Tree, stage?: Tree) {
    for (const d of [...(stage?.declarations ?? []), ...(definition.declarations ?? [])]) {
      if (d.kind === 'variable') this.variables.set(d.id, d.initialValue)
      if (d.kind === 'list') this.lists.set(d.id, [...d.initialItems])
    }
    for (const p of definition.procedures) this.procedures.set(p.id, p)
    this.scripts = definition.scripts
  }

  // a message's receivers in script order, returning what they wrote
  start(message: string) {
    this.log = []
    for (const script of this.scripts) if (messageOf(script) === message) this.run(blocksOf(script.file.root.body), {})
    return this.log
  }

  procedure(id: string) {
    const found = this.procedures.get(id)
    assert.ok(found, `no procedure ${id}`)
    return found
  }

  variable(id: string) {
    assert.ok(this.variables.has(id), `undeclared variable ${id}`)
    return this.variables.get(id) as Value
  }

  list(id: string) {
    const found = this.lists.get(id)
    assert.ok(found, `undeclared list ${id}`)
    return found
  }

  write(id: string, value: Value) {
    this.variable(id)
    this.variables.set(id, value)
    this.log.push([id, value])
  }

  run(blocks: Tree[], frame: Record<string, Value>) {
    for (const node of blocks) {
      if (node.nodeKind === 'procedureCall') {
        const callee = this.procedure(node.procedureId)
        assert.equal(callee.file.signature.warp, true, `${node.procedureId} must run without yielding`)
        const keys = callee.file.signature.parts.filter((part: Tree) => part.kind === 'parameter').map((part: Tree) => part.localKey)
        assert.deepEqual(node.arguments.map((argument: Tree) => argument.parameterId), keys, `call to ${node.procedureId}`)
        const bound = Object.fromEntries(node.arguments.map((argument: Tree) => [argument.parameterId, this.value(argument.value, frame)]))
        this.run(blocksOf(callee.file.body), bound)
        continue
      }
      switch (node.opcode) {
        case 'data_setvariableto':
          this.write(declarationOf(node, 'VARIABLE'), this.value(inputOf(node, 'VALUE'), frame) as Value)
          break
        case 'data_changevariableby':
          this.write(declarationOf(node, 'VARIABLE'),
            Number(this.variable(declarationOf(node, 'VARIABLE'))) + Number(this.value(inputOf(node, 'VALUE'), frame)))
          break
        case 'control_if':
          if (this.value(inputOf(node, 'CONDITION'), frame)) this.run(blocksOf(inputOf(node, 'SUBSTACK').value), frame)
          break
        case 'data_deletealloflist':
          this.list(declarationOf(node, 'LIST')).length = 0
          break
        case 'data_addtolist':
          this.list(declarationOf(node, 'LIST')).push(this.value(inputOf(node, 'ITEM'), frame) as Value)
          break
        default:
          throw new Error(`unexpected block ${node.opcode}`)
      }
    }
  }

  value(value: Tree, frame: Record<string, Value>): Value | boolean {
    if (value.valueKind === 'literal') return value.value
    assert.equal(value.valueKind, 'block', `unexpected value ${value.valueKind}`)
    const node = value.value
    if (node.nodeKind === 'parameterReporter') {
      assert.ok(node.parameterId in frame, `parameter ${node.parameterId} is not bound`)
      return frame[node.parameterId]
    }
    const operand = (name: string) => this.value(inputOf(node, name), frame) as Value
    switch (node.opcode) {
      case 'data_variable': return this.variable(declarationOf(node, 'VARIABLE'))
      case 'data_lengthoflist': return this.list(declarationOf(node, 'LIST')).length
      case 'operator_equals': return Number(operand('OPERAND1')) === Number(operand('OPERAND2'))
      case 'operator_not': return !this.value(inputOf(node, 'OPERAND'), frame)
      case 'operator_subtract': return Number(operand('NUM1')) - Number(operand('NUM2'))
      default: throw new Error(`unexpected reporter ${node.opcode}`)
    }
  }
}

// --- the cases ---

let outcomes: Record<string, Outcome> = {}
before(() => {
  const entries = ['tools/build/multi_zone.py']
  const closure = execFileSync('uv', ['run', 'python', '-B', 'tools/core/py_imports.py', ...entries],
    {cwd: root, env: pythonEnv, encoding: 'utf8'})
  assert.deepEqual(JSON.parse(closure).outside, [], 'the CLI guard must stay outside the composition imports')
  const out = execFileSync('uv', ['run', 'python', '-B', 'tools/build/multi_zone_fixture.py'],
    {cwd: root, env: pythonEnv, encoding: 'utf8', maxBuffer: 2 ** 26})
  outcomes = JSON.parse(out) as Record<string, Outcome>
})

function merged() {
  const outcome = outcomes.merge
  assert.ok(outcome && 'merged' in outcome, `the merge was refused: ${JSON.stringify(outcome)}`)
  return outcome.merged
}
function definition(name: string) {
  const found = merged().definitions.find((d: Tree) => d.name === name)
  assert.ok(found, `no merged definition ${name}`)
  return found as Tree
}
test('a held procedure a later zone changes keeps its parameters & takes the prefix on its label alone', () => {
  const music = definition('S3K Music')
  const byId = new Map<string, Tree>(music.procedures.map((p: Tree) => [p.id, p]))
  assert.deepEqual(byId.get('b:play_step')?.file.signature.parts, [{kind: 'label', text: 'b play step'}, STEP_PARAMETER])
  assert.deepEqual(byId.get('play_step')?.file.signature.parts, [{kind: 'label', text: 'play step'}, STEP_PARAMETER])
  // a label-only signature folds into one prefixed label, as before parameters were kept
  assert.deepEqual(byId.get('b:tick')?.file.signature.parts, [{kind: 'label', text: 'b tick'}])
  assert.equal(byId.has('c:play_step') || byId.has('c:tick'), false, 'c matches a, so it needs no copies')
  const cue = music.scripts.find((s: Tree) => messageOf(s) === 'b:music_cue')
  assert.deepEqual(blocksOf(cue.file.root.body).map((node: Tree) => [node.procedureId, node.arguments]), [
    ['b:play_step', [{parameterId: 'n', value: {valueKind: 'literal', value: 3}}]], ['b:tick', []]])
})

test('held locals follow their owner: none saved from owner 0, A -> B -> A, a same-zone restart & A -> C -> B', () => {
  const music = new Sprite(definition('S3K Music'), definition('Stage'))
  assert.equal(music.variable(OWNER), 0)
  assert.deepEqual(music.start('a:game_init'), [['steps', 0], ['wet', 0], [OWNER, 1], ['initial_steps', 0]])
  assert.deepEqual(music.start('a:music_cue'), [['steps', 5]])
  assert.deepEqual(music.start('b:game_init'),
    [['a:keep:steps', 5], ['a:keep:wet', 0], ['steps', 0], ['wet', 1], [OWNER, 2], ['initial_steps', 0]])
  // b's own copies run w/ its argument: step 3, then its step's extra 1, then its tick's 2
  assert.deepEqual(music.start('b:music_cue'), [['steps', 3], ['steps', 4], ['steps', 6]])
  assert.deepEqual(music.start('b:game_init'), [['initial_steps', 6]], 'a restart in the owning zone keeps its locals')
  assert.deepEqual(music.start('a:game_init'),
    [['b:keep:steps', 6], ['b:keep:wet', 1], ['steps', 5], ['wet', 0], [OWNER, 1], ['initial_steps', 5]])
  assert.deepEqual(music.start('c:game_init'),
    [['a:keep:steps', 5], ['a:keep:wet', 0], ['steps', 0], ['wet', 0], [OWNER, 3], ['initial_steps', 0]])
  assert.deepEqual(music.start('b:game_init'),
    [['c:keep:steps', 0], ['c:keep:wet', 0], ['steps', 6], ['wet', 1], [OWNER, 2], ['initial_steps', 6]])
})

test('a zone fills its held pose list before its own game_init receivers read it', () => {
  const pose = new Sprite(definition('Pose'))
  for (const [zone, last, frames] of [['b', 2, [1, 2]], ['c', 1, [3]], ['a', 0, [3]], ['b', 2, [1, 2]]] as const) {
    pose.start(zone + ':game_init')
    assert.equal(pose.variable('last'), last, `${zone} reads its own frames`)
    assert.deepEqual(pose.list('frames'), frames)
  }
})

test('the merge refuses a local list that would carry between zones', () => {
  assert.match(String((outcomes['split list write'] as Tree)?.rejected),
    /^Pose changes a local list its zones declare differently: frames$/)
  assert.match(String((outcomes['union list write'] as Tree)?.rejected),
    /^S3K Music changes a local list, which its media union would carry between zones$/)
})
