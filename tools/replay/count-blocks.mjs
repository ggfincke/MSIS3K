// tools/replay/count-blocks.mjs
// run one archive headless in scratch-vm's interpreter on its own clock & count executed blocks per step

import '../verify/entry.ts'
import {readFile, writeFile, mkdir, rename} from 'node:fs/promises'
import {resolve, join, dirname, relative} from 'node:path'
import {createHash} from 'node:crypto'
import {fileURLToPath} from 'node:url'
import {homedir, cpus} from 'node:os'
import {normalizeTape, archiveNames} from './tape.mjs'
import {archiveSettings, applyEvent} from '../core/archive-settings.mjs'
import {createVanillaVm, loadQuietly, stepDeterministically} from './vanilla-vm.ts'

const [archive, ...rest] = process.argv.slice(2)
const args = {}
const allowed = new Set(['seconds', 'right-at', 'key', 'at', 'out', 'tape', 'window', 'top', 'track', 'histogram', 'rename-map', 'cache', 'through-window'])
const USAGE = 'Use: count-blocks.mjs ARCHIVE.sb3 [--seconds 30] [--right-at 8] [--key z --at 5] [--top 15] [--out file.json], or ARCHIVE.sb3 --tape TAPE.json [--window FROM..TO [--through-window on] [--histogram VARIABLE]] [--track A,B] [--rename-map FILE] [--top 15] [--cache on|off] [--out file.json]'
for (let i = 0; i < rest.length; i += 2) {
  const name = rest[i]?.slice(2), value = rest[i + 1]
  if (!rest[i]?.startsWith('--') || !allowed.has(name) || value === undefined || value.startsWith('--') || Object.hasOwn(args, name)) throw new Error(USAGE)
  args[name] = value
}
if (!archive || archive.startsWith('--')) throw new Error(USAGE)
if (args.tape ? ['seconds', 'right-at', 'key', 'at'].some(name => name in args) : 'window' in args || 'track' in args) throw new Error('--tape replaces --seconds, --right-at, --key and --at; --window and --track need --tape')
if ('through-window' in args && (!args.window || args['through-window'] !== 'on')) throw new Error('--through-window takes on and needs --window')
if ('histogram' in args && !('window' in args)) throw new Error('--histogram needs --window')
if ('rename-map' in args && !args.tape) throw new Error('--rename-map needs --tape')
if ('cache' in args && (!args.tape || !['on', 'off'].includes(args.cache))) throw new Error('--cache takes on or off and needs --tape')
// an archive older than a vocabulary rename (tools/replay/observe.mjs --rename-map): the tape, --track & --histogram name its
// variables in the new vocabulary, so each new name reads the archive's old one (tools/replay/tape.mjs archiveNames)
const renameMap = args['rename-map'] ? JSON.parse(await readFile(resolve(args['rename-map']), 'utf8')) : null
const archiveName = archiveNames(renameMap)
const top = Number(args.top ?? 15)
if (!Number.isInteger(top) || top < 1) throw new Error('--top must be a positive integer')
const tracked = args.track?.split(',').map(name => name.trim()).filter(Boolean) ?? []
const seconds = Number(args.seconds ?? 30), rightAt = Number(args['right-at'] ?? 8)
const key = args.key ?? 'z', keyAt = Number(args.at ?? 5)
if (![seconds, rightAt, keyAt].every(Number.isFinite) || !(rightAt < seconds)) throw new Error('--seconds, --right-at and --at must be numbers, with --right-at before --seconds')

// a tape is observe's format (tools/replay/tape.mjs): key holds press at `from` & release at `to`, sets write stage variables
// before that tick runs
let tape = null, tickWindow = null
if (args.tape) {
  tape = {path: resolve(args.tape), ...normalizeTape(JSON.parse(await readFile(resolve(args.tape), 'utf8')), {rename: renameMap})}
  if (args.window) {
    const [from, to] = args.window.split('..').map(Number)
    if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || to < from || to > tape.ticks) throw new Error('--window must be FROM..TO ticks inside 1..' + tape.ticks)
    tickWindow = {from, to}
    if (args['through-window']) {
      tape.ticks = to
      tape.expect = Object.fromEntries(Object.entries(tape.expect).filter(([tick]) => Number(tick) <= to))
    }
  }
}

const archiveBytes = await readFile(resolve(archive))
const sha = bytes => createHash('sha256').update(bytes).digest('hex')
const archiveSha256 = sha(archiveBytes)
// print the summary (& write it to --out) & exit
async function report (summary) {
  const json = JSON.stringify(summary, null, 2)
  if (args.out) await writeFile(resolve(args.out), json + '\n')
  console.log(json)
  process.exit(0)
}

// the result cache: a tape run's summary is a pure function of its inputs, so a matching stored run is read back instead
// of stepped (COUNT_BLOCKS_CACHE, default ~/.cache/msis3/count-blocks; --cache off skips it); the key & what is stored:
// tools/NOTES.md#COUNT_CACHE_VERSION
const COUNT_CACHE_VERSION = 3
const cacheDir = tape && args.cache !== 'off' ? resolve(process.env.COUNT_BLOCKS_CACHE || join(process.env.XDG_CACHE_HOME || join(homedir(), '.cache'), 'msis3', 'count-blocks')) : null
let cacheEntry = null
if (cacheDir) {
  // hash only the execution files (not toolkit.mjs, since toolkitIdentity() is hashed separately in key.toolkit)
  const checkout = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
  const codeFiles = ['tools/replay/count-blocks.mjs', 'tools/replay/tape.mjs', 'tools/core/archive-settings.mjs', 'tools/replay/vanilla-vm.ts']
  const code = await Promise.all(codeFiles.map(async rel => {
    const path = join(checkout, rel)
    return [relative(checkout, path), sha(await readFile(path, 'utf8'))]
  }))
  code.sort()
  const {toolkitIdentity} = await import('../core/toolkit.mjs')
  const key = {version: COUNT_CACHE_VERSION, archive: archiveSha256, tape: sha(JSON.stringify({...tape, path: undefined})), window: tickWindow, top, track: tracked, histogram: args.histogram ?? null, renameMap,
    code, toolkit: await toolkitIdentity(), node: process.version, host: {arch: process.arch, platform: process.platform, cpu: cpus()[0]?.model ?? null}}
  const keyHash = sha(JSON.stringify(key))
  cacheEntry = {key, keyHash, path: join(cacheDir, keyHash.slice(0, 2), keyHash + '.json')}
  // an entry that is missing, unreadable or stored under another key is a miss
  const stored = await readFile(cacheEntry.path, 'utf8').then(JSON.parse, () => null)
  if (stored?.summary?.archiveSha256 === archiveSha256 && JSON.stringify(stored.key) === JSON.stringify(key)) {
    console.error('count-blocks cache: hit ' + keyHash.slice(0, 12))
    await report({...stored.summary, archive: resolve(archive), protocol: {...stored.summary.protocol, tape: tape.path}})
  }
  console.error('count-blocks cache: miss ' + keyHash.slice(0, 12))
}

// the gallery extensions get tools/replay/vanilla-vm.ts's stubs, since this vm cannot run them
const vm = createVanillaVm()
await loadQuietly(vm, archiveBytes)
const runtime = vm.runtime

// label a top-level script by its procedure proccode, broadcast name or hat opcode
function scriptLabel (blocks, topId) {
  const top = blocks.getBlock(topId)
  if (top.opcode === 'procedures_definition') return blocks.getBlock(top.inputs.custom_block.block).mutation.proccode
  if (top.opcode === 'event_whenbroadcastreceived') return 'when I receive ' + top.fields.BROADCAST_OPTION.value
  return top.opcode
}

// executed blocks count per opcode & per the top-level script holding the running stack block (a procedure's under its
// definition); inside a --window also toward windowBlocks, the window's opcode tally & --histogram's [value, count]
// pairs. one pass per step & the histogram's order: tools/NOTES.md#byOpcode
let total = 0, playing = false, inWindow = false
const byOpcode = new Map(), byScript = new Map(), scriptKeys = new WeakMap()
const windowByOpcode = new Map(), histogram = new Map()
// the tally entry for the script holding a thread's running stack block, made on first sight; one entry per target &
// script label, shared by every stack block of that script
function scriptEntryOf (thread) {
  const blocks = thread.blockContainer, stackId = thread.peekStack()
  let keys = scriptKeys.get(blocks)
  if (!keys) scriptKeys.set(blocks, keys = new Map())
  let entry = keys.get(stackId)
  if (!entry) {
    const topId = blocks.getTopLevelScript(stackId) ?? thread.topBlock
    entry = {target: thread.target.sprite?.name ?? thread.target.getName(), script: blocks.getBlock(topId) ? scriptLabel(blocks, topId) : String(topId), blocks: 0, windowBlocks: 0}
    const id = entry.target + '\u0000' + entry.script
    entry = byScript.get(id) ?? (byScript.set(id, entry), entry)
    keys.set(stackId, entry)
  }
  return entry
}
for (const opcode of Object.keys(runtime._primitives)) {
  const primitive = runtime._primitives[opcode]
  runtime._primitives[opcode] = function (argValues, util) {
    total++
    runtime.redrawRequested = true
    if (playing) {
      byOpcode.set(opcode, (byOpcode.get(opcode) ?? 0) + 1)
      if (inWindow) {
        windowByOpcode.set(opcode, (windowByOpcode.get(opcode) ?? 0) + 1)
        if (opcode === 'data_setvariableto' && argValues.VARIABLE.name === archiveName(args.histogram)) histogram.set(argValues.VALUE, (histogram.get(argValues.VALUE) ?? 0) + 1)
      }
      const entry = scriptEntryOf(util.thread)
      entry.blocks++
      if (inWindow) entry.windowBlocks++
    }
    return primitive.call(this, argValues, util)
  }
}

// per-step samples of executed blocks & wall time, tagged w/ whether gameplay input had started
const steps = []
const step = runtime._step.bind(runtime)
runtime._step = () => {
  inWindow = Boolean(tickWindow) && windowHas(steps.length)
  const before = total, started = process.hrtime.bigint(), play = playing
  step()
  steps.push({blocks: total - before, ms: Number(process.hrtime.bigint() - started) / 1e6, play})
}

const press = (name, isDown) => vm.postIOData('keyboard', {key: name, isDown})
const stage = runtime.getTargetForStage()
const variable = name => Object.values(stage.variables).find(v => v.name === archiveName(name) && v.type === '')?.value
const stop = () => { if (runtime.quit) runtime.quit(); else clearInterval(runtime._steppingInterval) }
// the sim tick counter at play start shows how many 60 Hz ticks each step ran
let playTicks, playFrom = 0, ticksPerStep
// a tape's window keeps the steps whose ticks overlap FROM..TO; step i (from 0) runs ticks i * ticksPerStep + 1 onward
const windowHas = i => (i + 1) * ticksPerStep >= tickWindow.from && i * ticksPerStep + 1 <= tickWindow.to
// --track keeps each named stage variable's raw value after every step as run-length [fromTick, toTick, value] rows,
// the ticks being those the steps ran; JSON keeps the value's type, so the string "3" and the number 3 differ
const track = Object.fromEntries(tracked.map(name => [name, []]))
for (const name of tracked) if (!Object.values(stage.variables).some(v => v.name === archiveName(name) && v.type === '')) throw new Error('--track names unknown stage variable ' + name)
// * a tape run on a 60 fps archive must match the tape's expect block (read after each tick's step, compared loosely)
//   before it reports or caches; a 30 fps run checks none & is never cached: tools/NOTES.md#expectTicks
let expectTicks = []
const expectMismatches = []
let expectAt = 0, expectChecked = 0
const loose = (x, y) => x === y || String(x) === String(y) || (x !== '' && y !== '' && Number(x) === Number(y))
function checkExpect (tick, at) {
  for (const [name, expected] of Object.entries(tape.expect[tick])) {
    const found = Object.values(stage.variables).find(v => v.name === name && v.type === '')
    if (!found) throw new Error('Tape expects unknown stage variable ' + name + ' at tick ' + tick)
    expectChecked++
    if (!loose(found.value, expected)) expectMismatches.push({tick, at, name, expected, actual: found.value})
  }
}
runtime.start()
vm.greenFlag()
if (tape) {
  // a tape is stepped back to back off the vm's clock; a step runs the archive's ticks per frame (two at scratch's 30 fps),
  // so tick t's events apply before step ceil(t / ticksPerStep), & each step ends at a task boundary so promise waits settle
  stop()
  const {framerate} = archiveSettings(stage)
  if (framerate !== 30 && framerate !== 60) throw new Error('--tape needs a 30 or 60 fps archive; a display-rate archive ticks off its own timer')
  ticksPerStep = 60 / framerate
  stepDeterministically(runtime, framerate)
  if (framerate === 60) expectTicks = Object.keys(tape.expect).map(Number).sort((a, b) => a - b)
  playing = true
  for (let index = 1; index <= Math.ceil(tape.ticks / ticksPerStep); index++) {
    for (let tick = (index - 1) * ticksPerStep + 1; tick <= Math.min(index * ticksPerStep, tape.ticks); tick++) {
      for (const event of tape.events[tick] ?? []) applyEvent(vm, stage, event)
    }
    runtime._step()
    const from = (index - 1) * ticksPerStep + 1, to = Math.min(index * ticksPerStep, tape.ticks)
    for (const name of tracked) {
      const rows = track[name], value = variable(name), last = rows.at(-1)
      if (last && Object.is(last[2], value)) last[1] = to
      else rows.push([from, to, value])
    }
    if (playTicks === undefined && variable('mode') === 'play') { playTicks = variable('stage_ticks'); playFrom = steps.length }
    for (; expectAt < expectTicks.length && expectTicks[expectAt] <= to; expectAt++) checkExpect(expectTicks[expectAt], to)
    await new Promise(done => setImmediate(done))
  }
  if (expectMismatches.length) {
    const shown = expectMismatches.slice(0, 5).map(({tick, at, name, expected, actual}) => 'tick ' + tick + ' (step to ' + at + ') ' + name + ' expected ' + JSON.stringify(expected) + ', got ' + JSON.stringify(actual))
    throw new Error('Vanilla replay missed ' + expectMismatches.length + ' of ' + expectChecked + ' tape expectations, so it did not follow the tape and is not cached: ' + shown.join('; ') + (expectMismatches.length > 5 ? '; ...' : ''))
  }
} else {
  setTimeout(() => press(key, true), keyAt * 1000)
  setTimeout(() => press(key, false), keyAt * 1000 + 300)
  setTimeout(() => { playing = true; playTicks = variable('stage_ticks'); press('ArrowRight', true) }, rightAt * 1000)
  await new Promise(done => setTimeout(done, seconds * 1000))
  stop()
}

const quantile = (sorted, p) => sorted[Math.floor(p * (sorted.length - 1))]
const stats = values => {
  const sorted = values.slice().sort((a, b) => a - b), mean = values.reduce((a, b) => a + b, 0) / values.length
  const round = value => Math.round(value * 100) / 100
  return {mean: round(mean), p50: round(quantile(sorted, 0.5)), p95: round(quantile(sorted, 0.95)), max: round(sorted.at(-1))}
}
const play = steps.filter(sample => sample.play)
if (play.length === 0) throw new Error('No steps ran after --right-at; the VM fell too far behind its clock')
const perStep = count => Math.round(count / play.length)
const windowed = tickWindow && steps.filter((_, i) => windowHas(i))
const perWindowStep = count => Math.round(count / windowed.length)
const histogramTotal = [...histogram.values()].reduce((a, b) => a + b, 0)
// a tape measures ticks per step from its first step in play, past the title
const playedSteps = tape ? steps.length - playFrom : play.length
const summary = {
  archive: resolve(archive), archiveSha256,
  protocol: tape ? {tape: tape.path, ticks: tape.ticks, ticksPerStep, ...tickWindow && {window: tickWindow}, expectChecked} : {seconds, key, keyAt, rightAt, stepsPerSec: Math.round(steps.length / seconds)},
  steps: steps.length,
  playSteps: play.length,
  overallMeanBlocksPerStep: Math.round(total / steps.length),
  blocksPerStep: stats(play.map(sample => sample.blocks)),
  // wall time includes the counting wrappers, so read it as relative cost only
  msPerStep: stats(play.map(sample => sample.ms)),
  ...windowed && {window: {
    ...tickWindow, steps: windowed.length, blocksPerStep: stats(windowed.map(sample => sample.blocks)), msPerStep: stats(windowed.map(sample => sample.ms)),
    byScript: [...byScript.values()].filter(entry => entry.windowBlocks > 0).sort((a, b) => b.windowBlocks - a.windowBlocks).slice(0, top).map(({target, script, windowBlocks}) => ({target, script, blocks: perWindowStep(windowBlocks)})),
    byOpcode: [...windowByOpcode].sort((a, b) => b[1] - a[1]).slice(0, 20).map(([opcode, count]) => ({opcode, blocks: perWindowStep(count)})),
    ...args.histogram && {histogram: {variable: args.histogram, total: histogramTotal, perStep: Math.round(histogramTotal / windowed.length * 100) / 100, values: [...histogram].sort((a, b) => b[1] - a[1])}},
  }},
  state: {mode: variable('mode'), act: variable('s3k_act'), x: variable('player_x'), y: variable('player_y'), deaths: variable('deaths'), ticks: variable('stage_ticks'), ticksPerPlayStep: Math.round((variable('stage_ticks') - playTicks) / playedSteps * 100) / 100},
  byScript: [...byScript.values()].sort((a, b) => b.blocks - a.blocks).slice(0, top).map(({target, script, blocks}) => ({target, script, blocks: perStep(blocks)})),
  byOpcode: [...byOpcode].sort((a, b) => b[1] - a[1]).slice(0, 20).map(([opcode, count]) => ({opcode, blocks: perStep(count)})),
  ...tracked.length && {track},
}
// written to a temporary name & renamed; cache verified 60 fps tape runs & deterministic 30 fps tape runs
if (cacheEntry && (expectChecked > 0 || (tape && ticksPerStep === 2 && steps.length > 0))) {
  const temporary = cacheEntry.path + '.' + process.pid + '.tmp'
  await mkdir(dirname(cacheEntry.path), {recursive: true})
  await writeFile(temporary, JSON.stringify({key: cacheEntry.key, summary}))
  await rename(temporary, cacheEntry.path)
}
await report(summary)
