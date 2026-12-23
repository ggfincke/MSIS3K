// tools/replay/web-parity.ts
// play the same tapes through two web loaders, one page at a time, & fail on any difference in state or picture

import '../verify/entry.ts'
import {createServer, type Server} from 'node:http'
import type {AddressInfo} from 'node:net'
import {createRequire} from 'node:module'
import {mkdir, mkdtemp, readFile, readdir, writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {dirname, join, resolve} from 'node:path'
import {parseArgs} from 'node:util'
import {gunzipSync, gzipSync} from 'node:zlib'
import {root, sha, toolkit, toolkitIdentity} from '../core/toolkit.mjs'
import {PROFILES} from '../core/engine.mjs'
import {extensionResources} from '../core/turbowarp-extensions.mjs'
import {applyCombinedExpectations, bindZonesReceipt} from '../gate/gate-policy.mjs'
import {exactJson, restore} from './observe-core.mjs'
import {normalizeTape} from './tape.mjs'
import type {ArchiveArt, Chunk, Drawn, Finish, LoadReport, Loader, Pixels, PlayOptions, TapeInput} from './web-parity-browser.ts'

const USAGE = `node tools/replay/web-parity.ts --artifact MULTI_HFR.sb3 [options]
  --a LOADER, --b LOADER         stock, web, or late for web w/ each zone's art held back until it is needed (default stock against web)
  --b-artifact FILE              side b's archive (default: the same one)
  --tapes ZONE/TAPE,...          tapes to play, e.g. multi/aiz2-fall-into-hcz1
  --set quick|all                the five handoffs & a tour per act, or every non-soak tape (default quick w/o --tapes)
  --refresh HZ                   display rate (default 240)
  --textures                     also compare the pixels of every costume's gpu texture
  --resume                       checkpoint successful groups under --out, reuse only exact verified matches
  --reuse-a DIR                  an earlier run's finished DIR/a in place of playing side a
  --withhold auto                negative control on one tape: blank an image on side b, which has to fail
  --gl swiftshader|gl-egl        software rendering or the real gpu (default swiftshader)
  --out DIR                      a folder for traces, pictures & report.json (default: a new temporary one)
exits 0 when both sides match (or the control is caught), 1 on a difference, 2 when the check itself failed`

const require = createRequire(join(toolkit, 'package.json'))
const {build} = require('esbuild')
const {chromium} = require('playwright')
const {PNG} = require('pngjs')
const JSZip = require('jszip')

const HTML = '<!doctype html><html lang="en"><meta charset="utf-8"><title>MSIS3 web parity</title><link rel="icon" href="data:,"><div id="app" style="width:640px;height:360px"></div><script type="module" src="/page.js"></script></html>'
const GL_ARGS: Record<string, string[]> = {
  swiftshader: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  'gl-egl': ['--use-gl=angle', '--use-angle=gl-egl', '--ignore-gpu-blocklist', '--enable-gpu'],
}
const HANDOFFS = ['aiz2-fall-into-hcz1', 'hcz2-clear-into-mgz1', 'mgz2-clear-into-cnz1', 'cnz2-cannon-into-icz1', 'icz2-exit-into-lbz1'].map(name => 'multi/' + name)
const TOURS = [
  'angel-island/act1-tour', 'angel-island/act2-tour', 'hydrocity/act1-tour-play', 'hydrocity/act2-tour-play',
  'marble-garden/act1-tour', 'marble-garden/act2-tour', 'carnival-night/act1-tour', 'carnival-night/act2-tour',
  'icecap/act1-through-launch-base-code', 'icecap/act2-direct-to-code',
  'launch-base/act1-sonic-through-mushroom-hill-code', 'launch-base/act2-smoke',
]
// a stock load takes minutes on a busy machine, & one chunk of steps seconds
const LOAD_MINUTES = 45, CALL_MINUTES = 15, STEPS_PER_CHUNK = 1000

type State = Record<string, unknown>
interface Artifact {path: string, bytes: Buffer, sha256: string, art: Buffer, zones: any[], owners: Map<string, string>}
interface Tape {id: string, sha256: string, input: TapeInput, expect: Record<string, State>}
interface Side {name: 'a' | 'b', loader: Loader, artifact: Artifact}
interface Trace {tape: string, sha256: string, initial: string, rows: string[], canvases: string[], end: Omit<Finish, 'mismatch'>}
interface Page {loaded: LoadReport, call: <T>(name: string, ...args: unknown[]) => Promise<T>, close: () => Promise<void>}
interface Run {
  out: string, gl: string, refresh: number, textures: boolean, withhold: boolean
  a: Side, b: Side, tapes: Tape[]
  origin: string, page: string, policy: string, serve: Map<string, [string | Buffer, string]>
}
interface CanvasDifference {step: number, tick: number, a: string, b: string, count: number, pixels: Pixels | null, differing?: number, note?: string}
interface Verdict {
  tape: string, steps: number, ticks: number, samples: number, pictures: number, expects: number[], costumes: number, zoneCostumes: number
  msPerKilotick: number[]
  // what makes the check itself worthless, & what the two sides disagree on
  faults: string[], differences: string[]
  canvas: CanvasDifference | null
}

const readJson = async (path: string) => JSON.parse(await readFile(path, 'utf8'))
const list = (text?: string) => (text ?? '').split(',').map(item => item.trim()).filter(Boolean)
const seconds = (ms: number) => (ms / 1000).toFixed(1) + ' s'
const fileOf = (tape: string) => tape.replace('/', '-')

// the archive's own costume ids & its bound zone receipt, which names each zone's preset & sprites
async function readArtifact(path: string): Promise<Artifact> {
  const bytes = await readFile(path), sha256 = sha(bytes)
  const project = JSON.parse(await (await JSZip.loadAsync(bytes)).file('project.json').async('string'))
  const art: ArchiveArt = Object.fromEntries(project.targets.map((target: any) => [target.name, target.costumes.map((costume: any) => [costume.name, costume.assetId])]))
  const manifest = await readJson(join(root, 'zones/multi/manifest.json'))
  const spec = manifest.archives.find((entry: any) => entry.profile === 'turbowarpHfr'), profile = PROFILES[spec.profile].name
  const receipt = join(dirname(dirname(path)), 'evidence', 'builds', sha256.slice(0, 12), 'zones.json')
  const bound = bindZonesReceipt(await readFile(receipt), {
    zone: 'multi', archiveId: profile, finalSha256: sha256, profile, acts: spec.acts, tier: spec.tier ?? 'max',
    expectedZones: manifest.zones.map((zone: any) => zone.id),
  })
  if (bound.problems.length) throw new Error(receipt + ': ' + bound.problems.join(', '))
  const shared = new Set(bound.receipt.shared), owners = new Map<string, string>()
  for (const {id} of bound.zones) for (const sprite of Object.values<string>(bound.receipt.renamed[id])) if (!shared.has(sprite)) owners.set(sprite, id)
  return {path, bytes, sha256, art: Buffer.from(JSON.stringify(art)), zones: bound.zones, owners}
}

// every tape of the sets named & each one's reason to stay out of 'all'
async function tapeIds(named: string[], set: string | undefined, zones: string[]): Promise<string[]> {
  if (set !== undefined && set !== 'quick' && set !== 'all') throw new Error('--set takes quick or all')
  const ids = [...named, ...(set === 'quick' || (!set && !named.length) ? [...HANDOFFS, ...TOURS] : [])]
  if (set === 'all') for (const zone of ['multi', ...zones]) {
    const folder = join(root, 'zones', zone, 'tapes'), {soakTapes = []} = await readJson(join(folder, 'gate.json'))
    const names = (await readdir(folder)).filter(name => name.endsWith('.json') && !name.startsWith('probe-') && name !== 'gate.json').map(name => name.slice(0, -5)).sort()
    // * a title tape's cursor path & saved keys follow the 60 fps menu, so the gate keeps them off display-rate archives
    const left = names.filter(name => soakTapes.includes(name) || name.startsWith('title-'))
    if (left.length) console.log('left out of all: ' + left.map(name => zone + '/' + name).join(', '))
    ids.push(...names.filter(name => !left.includes(name)).map(name => zone + '/' + name))
  }
  return [...new Set(ids)]
}

// a held zone's tape starts in its zone & expects what the combined project does there, as the gate's lane 1 plays it
async function readTape(id: string, zones: any[], designed: Record<string, any>): Promise<Tape> {
  const [zone, name, extra] = id.split('/'), entry = zones.find(held => held.id === zone)
  if (!name || extra !== undefined || (zone !== 'multi' && !entry)) throw new Error('Unknown tape ' + id + ', use ZONE/TAPE')
  const source = await readJson(join(root, 'zones', zone, 'tapes', name + '.json')).catch(error => { throw new Error('Unknown tape ' + id + ': ' + error.message) })
  if (entry) {
    source.expect = applyCombinedExpectations(source.expect, designed[id]).expect
    if (entry.index !== 1) source.inputs.unshift({tick: 1, set: entry.preset})
  }
  const {expect, ...input} = normalizeTape(source)
  return {id, sha256: sha(JSON.stringify([input, expect])), input, expect}
}

async function bundlePage(): Promise<string> {
  const built = await build({
    entryPoints: [join(root, 'tools/replay/web-parity-browser.ts')], bundle: true, write: false, format: 'esm', platform: 'browser',
    target: 'es2022', nodePaths: [join(toolkit, 'node_modules')], external: ['node:*'], logLevel: 'silent', absWorkingDir: root,
  })
  return built.outputFiles[0].text
}

async function listen(serve: Run['serve']): Promise<Server> {
  const server = createServer((request, response) => {
    const hit = serve.get(new URL(request.url!, 'http://localhost').pathname)
    if (!hit) response.writeHead(404).end()
    else response.writeHead(200, {'Content-Type': hit[1], 'Cache-Control': 'no-store'}).end(hit[0])
  })
  await new Promise<void>((done, fail) => server.once('error', fail).listen(0, '127.0.0.1', done))
  return server
}

// one side's archive in a fresh browser. anything that goes wrong in the page rejects the call then in flight
async function openPage(run: Run, side: Side): Promise<Page> {
  const browser = await chromium.launch({headless: true, args: [...GL_ARGS[run.gl], '--enable-precise-memory-info']})
  const failed = Promise.withResolvers<never>(), fail = (message: string) => failed.reject(new Error('Side ' + side.name + ': ' + message))
  failed.promise.catch(() => {})
  browser.on('disconnected', () => fail('the browser closed or crashed'))
  async function call<T>(name: string, ...args: unknown[]): Promise<T> {
    const minutes = name === 'load' ? LOAD_MINUTES : CALL_MINUTES
    const timer = setTimeout(() => fail(name + ' took over ' + minutes + ' minutes'), minutes * 60_000)
    try { return await Promise.race([page.evaluate(([fn, list]: any) => (window as any).webParity[fn](...list), [name, args]), failed.promise]) } finally { clearTimeout(timer) }
  }
  const context = await browser.newContext({viewport: {width: 880, height: 480}})
  await context.route((url: URL) => !url.href.startsWith(run.origin), (route: any) => {
    fail('blocked a request to ' + route.request().url())
    return route.abort()
  })
  const page = await context.newPage()
  page.on('crash', () => fail('the page crashed'))
  page.on('pageerror', (error: Error) => fail('page error: ' + error.message))
  page.on('response', (response: any) => { if (response.status() >= 400) fail(response.url() + ' answered ' + response.status()) })
  page.on('console', (message: any) => { if (message.type() === 'error') fail('console error: ' + message.text()) })
  try {
    await Promise.race([page.goto(run.origin), failed.promise])
    return {loaded: await call<LoadReport>('load', side.loader, '/' + side.name), call, close: () => browser.close()}
  } catch (error) {
    await browser.close()
    throw error
  }
}

// plays one tape, up to a step whose pixels to keep when options name one
async function playTape(page: Page, tape: Tape, options: PlayOptions, label: string): Promise<{trace: Trace, mismatch: Pixels | null}> {
  const trace = {tape: tape.id, sha256: tape.sha256, initial: await page.call<string>('start', tape.input, options), rows: [] as string[], canvases: [] as string[]}
  let told = Date.now()
  for (let done = false; !done;) {
    const chunk: Chunk = await page.call('advance', STEPS_PER_CHUNK)
    for (const row of chunk.rows) trace.rows.push(row)
    for (const canvas of chunk.canvases) trace.canvases.push(canvas)
    done = chunk.done || (options.keep !== undefined && chunk.step >= options.keep)
    if (!done && Date.now() - told > 30_000) {
      told = Date.now()
      console.error(label + ' ' + tape.id + ': tick ' + chunk.tick + ' of ' + tape.input.ticks)
    }
  }
  const {mismatch, ...end}: Finish = await page.call('finish')
  return {trace: {...trace, end}, mismatch}
}

const packed = (value: unknown) => gzipSync(JSON.stringify(value))
const unpacked = async (path: string) => JSON.parse(gunzipSync(await readFile(path)).toString('utf8'))

// everything a side's trace depends on besides its tapes
const sideKey = (run: Run, side: Side) => ({
  archive: side.artifact.sha256, loader: side.loader, page: run.page, refresh: run.refresh, textures: run.textures,
  policy: run.policy, art: sha(side.artifact.art), gl: GL_ARGS[run.gl], browser: chromium.executablePath(),
})

async function saveInventory(run: Run, side: Side, page: Page): Promise<string[]> {
  const lines: string[] = []
  for (const sprite of page.loaded.targets) for (const line of await page.call<string[]>('inventory', sprite, run.textures)) lines.push(line)
  await writeFile(join(run.out, side.name, 'inventory.json.gz'), packed(lines))
  return lines
}

async function openSide(run: Run, side: Side): Promise<Page> {
  await mkdir(join(run.out, side.name))
  const page = await openPage(run, side), {loadMs, heapPeak, heapAfter, canvas} = page.loaded
  console.log('side ' + side.name + ' (' + side.loader + ' ' + side.artifact.sha256.slice(0, 12) + ') loaded in ' + seconds(loadMs) + ', js heap ' + (heapPeak / 2 ** 30).toFixed(2) + ' GiB at peak & ' + (heapAfter / 2 ** 30).toFixed(2) + ' GiB after, canvas ' + canvas.join('x'))
  return page
}

async function evidence(folder: string, tapes: Tape[]) {
  const paths = ['inventory.json.gz', ...tapes.map(tape => fileOf(tape.id) + '.json.gz')]
  const records: Record<string,string> = {}
  for (const path of paths) records[path] = sha(await readFile(join(folder,path)))
  return records
}

async function playSideA(run: Run): Promise<string> {
  const folder = join(run.out, 'a'), page = await openSide(run, run.a)
  try {
    await saveInventory(run, run.a, page)
    for (const tape of run.tapes) {
      const {trace} = await playTape(page, tape, {refresh: run.refresh}, 'side a')
      await writeFile(join(folder, fileOf(tape.id) + '.json.gz'), packed(trace))
    }
  } finally { await page.close() }
  // * written last, so a folder that has it is a finished side
  await writeFile(join(folder, 'side.json'), JSON.stringify({files: await evidence(folder,run.tapes), key: sideKey(run, run.a), loaded: page.loaded, tapes: Object.fromEntries(run.tapes.map(tape => [tape.id, tape.sha256]))}, null, 2) + '\n')
  return folder
}

async function reuseSideA(run: Run, folder: string): Promise<string> {
  const saved = await readJson(join(folder, 'side.json')).catch(error => { throw new Error(folder + ' holds no finished side a: ' + error.message) })
  const key: State = sideKey(run, run.a)
  const stale = Object.keys(key).filter(name => JSON.stringify(key[name]) !== JSON.stringify(saved.key?.[name]))
  if (stale.length) throw new Error('Cannot reuse ' + folder + ': another ' + stale.join(', '))
  for (const {id, sha256} of run.tapes) if (saved.tapes[id] !== sha256) throw new Error('Cannot reuse ' + folder + ': ' + (saved.tapes[id] ? 'another version of ' : 'it never played ') + id)
  for (const [name,digest] of Object.entries(await evidence(folder,run.tapes))) {
    if (saved.files?.[name] !== digest) throw new Error('Missing or changed reference evidence: '+name)
  }
  console.log('side a reused from ' + folder)
  return folder
}

// * the last tick's drawn frame leaves blended values in some variables until the next tick puts its own back, so an
//   expected value is read from the copy the game restores (engine/game.py hfr_restore)
function settled(state: State, name: string): unknown {
  const own = 'hfr_cur_' + name, blend = 'hfr_blend_' + name
  if (!Number(state.hfr_swapped) || !(own in state)) return state[name]
  return blend in state && String(state[blend]) !== String(state[name]) ? state[name] : state[own]
}

function checkExpects(trace: Trace, tape: Tape): {checked: number, misses: string[]} {
  const state: State = JSON.parse(trace.initial, restore).v, misses: string[] = []
  let checked = 0
  for (const line of trace.rows) {
    const row = JSON.parse(line, restore)
    Object.assign(state, row.v)
    for (const [name, wanted] of Object.entries(tape.expect[row.t] ?? {})) {
      checked++
      const value = settled(state, name)
      if (!Object.is(value, wanted)) misses.push('tick ' + row.t + ' ' + name + ' is ' + JSON.stringify(value) + ', expected ' + JSON.stringify(wanted))
    }
  }
  return {checked, misses}
}

const differingKeys = (a: State = {}, b: State = {}) => [...new Set([...Object.keys(a), ...Object.keys(b)])].filter(key => !Object.is(a[key], b[key]))

// the first row the sides disagree on, w/ what differs in it
function compareRows(a: Trace, b: Trace): string[] {
  const linesA = [a.initial, ...a.rows], linesB = [b.initial, ...b.rows], found: string[] = []
  const at = linesA.findIndex((line, i) => line !== linesB[i])
  if (at >= 0 && linesB[at] !== undefined) {
    const [rowA, rowB] = [linesA, linesB].map(lines => JSON.parse(lines[at], restore))
    const names = [
      ...differingKeys(rowA.v, rowB.v).map(name => name + ' ' + JSON.stringify(rowA.v?.[name]) + ' / ' + JSON.stringify(rowB.v?.[name])),
      ...differingKeys(rowA.l, rowB.l).map(name => name + ' (list)'),
      ...differingKeys(rowA.q, rowB.q).map(name => name + ' (look)'),
      ...['t', 'step', 'r', 'p'].filter(key => rowA[key] !== rowB[key]).map(key => ({t: 'tick number', step: 'step number', r: 'visible sprites', p: 'picture'})[key]!),
    ]
    const count = linesA.filter((line, i) => line !== linesB[i]).length
    found.push(count + ' rows differ, first at tick ' + (rowA.t ?? 0) + ': ' + names.slice(0, 20).join(', ') + (names.length > 20 ? ' & ' + (names.length - 20) + ' more' : ''))
  }
  if (linesA.length !== linesB.length) found.push('row count ' + a.rows.length + ' / ' + b.rows.length)
  for (const key of ['steps', 'ticks', 'storage'] as const) if (a.end[key] !== b.end[key]) found.push(key + ' ' + a.end[key] + ' / ' + b.end[key])
  return found
}

function compareCanvases(a: Trace, b: Trace): {differences: string[], canvas: CanvasDifference | null} {
  const [rowsA, rowsB] = [a, b].map(trace => trace.canvases.map(line => JSON.parse(line)))
  const place = ([step, tick, ended]: any[]) => 'step ' + step + ' (tick ' + tick + (ended ? '' : ', no tick ran') + ')'
  const moved = rowsA.findIndex((row, i) => !rowsB[i] || row[0] !== rowsB[i][0] || row[1] !== rowsB[i][1] || row[2] !== rowsB[i][2])
  if (moved >= 0 || rowsA.length !== rowsB.length) {
    return {differences: ['the sides sampled different steps: ' + rowsA.length + ' / ' + rowsB.length + ' canvases, first apart at ' + (rowsA[moved] ? place(rowsA[moved]) : 'the end')], canvas: null}
  }
  const apart = rowsA.map((row, i) => [row, rowsB[i]]).filter(([left, right]) => left[3] !== right[3])
  if (!apart.length) return {differences: [], canvas: null}
  const [[left, right]] = apart
  return {
    differences: [apart.length + ' of ' + rowsA.length + ' canvases differ, first at ' + place(left)],
    canvas: {step: left[0], tick: left[1], a: left[3], b: right[3], count: apart.length, pixels: null},
  }
}

const picturesOf = (trace: Trace) => new Set(trace.canvases.map(line => JSON.parse(line)[3])).size

// a tape passes only when it did something on both sides & they agree on all of it
function judge(a: Trace, b: Trace, tape: Tape, owners: Map<string, string>): Verdict {
  const {steps, ticks, samples, drawn} = a.end, faults: string[] = []
  const expects = [a, b].map(trace => checkExpects(trace, tape)), wanted = Object.values(tape.expect).flatMap(names => Object.keys(names)).length
  for (const [i, trace] of [a, b].entries()) {
    const side = 'side ' + 'ab'[i] + ' '
    for (const [name, count] of Object.entries({steps: trace.end.steps, ticks: trace.rows.length, 'canvas samples': trace.canvases.length, 'drawn costumes': trace.end.drawn.length})) if (!count) faults.push(side + 'has no ' + name)
    if (picturesOf(trace) === 1) faults.push(side + 'drew one unchanging picture')
    if (trace.end.ticks < tape.input.ticks) faults.push(side + 'stopped at tick ' + trace.end.ticks + ' of ' + tape.input.ticks)
    if (!expects[i].checked || expects[i].checked !== wanted) faults.push(side + 'checked ' + expects[i].checked + ' of ' + wanted + ' expected values')
  }
  const canvases = compareCanvases(a, b)
  const missed = expects.flatMap(({misses}, i) => misses.length ? ['side ' + 'ab'[i] + ' missed ' + misses.length + ' expected values: ' + misses.slice(0, 5).join('; ')] : [])
  return {
    tape: tape.id, steps, ticks, samples, pictures: picturesOf(a), expects: expects.map(({checked, misses}) => checked - misses.length),
    costumes: drawn.length, zoneCostumes: drawn.filter(({sprite}) => owners.has(sprite)).length,
    msPerKilotick: [a, b].map(({end}) => Math.round(end.ms / end.ticks * 1000)),
    faults, differences: [...missed, ...compareRows(a, b), ...canvases.differences], canvas: canvases.canvas,
  }
}

function printVerdict(verdict: Verdict): void {
  const {tape, ticks, steps, samples, pictures, expects, costumes, zoneCostumes, msPerKilotick, faults, differences} = verdict
  const bad = [...faults, ...differences]
  console.log((bad.length ? 'FAIL ' : 'same ') + tape + ': ' + ticks + ' ticks, ' + steps + ' steps, ' + samples + ' canvases (' + pictures + ' distinct), ' + expects.join(' & ') + ' expects met, ' + costumes + ' costumes drawn (' + zoneCostumes + ' zone), ' + msPerKilotick.map(seconds).join(' & ') + ' per 1,000 ticks')
  for (const line of bad) console.log('  ' + line)
}

function compareInventories(a: string[], b: string[]): string[] {
  const apart = a.flatMap((line, i) => line === b[i] ? [] : [i])
  const found = a.length === b.length ? [] : ['costume count ' + a.length + ' / ' + b.length]
  return apart.length ? [...found, apart.length + ' costumes differ, first ' + a[apart[0]] + ' / ' + b[apart[0]]] : found
}

// the terrain costume most seen on side a, which side b then draws blank
function pickTerrain(trace: Trace, owners: Map<string, string>): Drawn {
  const [picked] = trace.end.drawn.filter(({sprite, samples}) => owners.has(sprite) && /terrain|foreground/i.test(sprite) && samples)
    .sort((a, b) => b.samples * b.area - a.samples * a.area)
  if (!picked) throw new Error(trace.tape + ' sampled no canvas w/ zone terrain on it, so nothing can be withheld')
  const firstSample = Math.min(...trace.end.drawn.filter(({art, samples}) => art === picked.art && samples).map(entry => entry.firstSample!))
  return {...picked, firstSample}
}

interface Outcome {verdicts: Verdict[], inventory: string[], costumes: number, withheld: Drawn | null}

async function playSideB(run: Run, folderA: string): Promise<Outcome> {
  const traceOf = (tape: Tape): Promise<Trace> => unpacked(join(folderA, fileOf(tape.id) + '.json.gz')), {owners} = run.a.artifact
  const verdicts: Verdict[] = [], page = await openSide(run, run.b)
  try {
    let lines: string[] = [], inventory: string[] = []
    const checkInventory = async () => {
      lines = await saveInventory(run, run.b, page)
      inventory = compareInventories(await unpacked(join(folderA, 'inventory.json.gz')), lines)
      console.log(inventory.length ? 'FAIL costumes' : 'same costumes: ' + lines.length + ' in order' + (run.textures ? ', w/ equal textures' : ', textures not compared'))
      for (const line of inventory) console.log('  ' + line)
    }
    // the inventory needs every image, so late art has to play first
    if (run.b.loader !== 'late') await checkInventory()
    const {loaded: loadedA} = await readJson(join(folderA, 'side.json'))
    if (String(loadedA.canvas) !== String(page.loaded.canvas)) throw new Error('The canvases are ' + loadedA.canvas.join('x') + ' & ' + page.loaded.canvas.join('x'))
    const withheld = run.withhold ? pickTerrain(await traceOf(run.tapes[0]), owners) : null
    if (withheld) {
      const opaque = await page.call<number>('withhold', withheld.art)
      if (!opaque) throw new Error('The withheld image ' + withheld.art + ' was already blank')
      console.log('withheld ' + withheld.sprite + ' ' + withheld.costume + ' (' + withheld.art + ', ' + opaque + ' opaque pixels), first on side a\'s canvas at step ' + withheld.firstSample + ', in ' + withheld.samples + ' samples')
    }
    for (const tape of run.tapes) {
      const a = await traceOf(tape), against = Object.fromEntries(a.canvases.map(line => JSON.parse(line)).map(([step, , , hash]) => [step, hash]))
      const {trace, mismatch} = await playTape(page, tape, {refresh: run.refresh, against}, 'side b')
      await writeFile(join(run.out, 'b', fileOf(tape.id) + '.json.gz'), packed(trace))
      const verdict = judge(a, trace, tape, owners)
      if (verdict.canvas) {
        if (mismatch?.step !== verdict.canvas.step) throw new Error('Side b kept no picture of step ' + verdict.canvas.step)
        verdict.canvas.pixels = mismatch
      }
      verdicts.push(verdict)
      printVerdict(verdict)
    }
    if (run.b.loader === 'late') await checkInventory()
    return {verdicts, inventory, costumes: lines.length, withheld}
  } finally { await page.close() }
}

async function savePng(path: string, {width, height, data}: Pixels): Promise<void> {
  const png = new PNG({width, height}), bytes = Buffer.from(data, 'base64')
  // readPixels starts at the bottom row
  for (let y = 0; y < height; y++) bytes.copy(png.data, y * width * 4, (height - 1 - y) * width * 4, (height - y) * width * 4)
  await writeFile(path, PNG.sync.write(png))
}

function differingPixels(a: Pixels, b: Pixels): number {
  const [left, right] = [a, b].map(({data}) => Buffer.from(data, 'base64'))
  let count = 0
  for (let i = 0; i < left.length; i += 4) if (left.compare(right, i, i + 4, i, i + 4)) count++
  return count
}

// side a's page is gone by the time a canvas differs, so a new one replays each such tape up to that step
async function saveCanvases(run: Run, verdicts: Verdict[]): Promise<void> {
  const apart = verdicts.filter(({canvas}) => canvas)
  if (!apart.length) return
  console.log('loading side a again for the pictures of ' + apart.length + ' tapes')
  const page = await openPage(run, run.a)
  try {
    for (const {tape: id, canvas} of apart) {
      const {step, a, pixels} = canvas!, {trace, mismatch} = await playTape(page, run.tapes.find(tape => tape.id === id)!, {refresh: run.refresh, keep: step}, 'side a again')
      const again = trace.canvases.map(line => JSON.parse(line)).find(row => row[0] === step)?.[3]
      if (!mismatch || again !== a) throw new Error(id + ' drew another picture at step ' + step + ' when side a replayed it (' + again + ', not ' + a + ')')
      canvas!.differing = differingPixels(mismatch, pixels!)
      await savePng(join(run.out, fileOf(id) + '-a.png'), mismatch)
      await savePng(join(run.out, fileOf(id) + '-b.png'), pixels!)
      console.log(id + ' step ' + step + ': ' + canvas!.differing + ' of ' + mismatch.width * mismatch.height + ' pixels differ, both pictures saved')
    }
  } finally { await page.close() }
}

// why the negative control proves nothing, or null when only the pictures showed the blank image
function controlProblem({verdicts: [verdict], inventory, withheld}: Outcome): string | null {
  const {canvas, faults, differences} = verdict
  if (inventory.length || faults.length) return 'the run was unsound before the blank image counted'
  if (!canvas) return 'no canvas differs'
  if (differences.length !== 1) return 'more than the canvases differs'
  if (canvas.step < withheld!.firstSample!) return 'the canvases part at step ' + canvas.step + ', before the image is drawn'
  return null
}

function readOptions() {
  const text = {type: 'string'} as const
  const {values} = parseArgs({options: {
    artifact: text, 'b-artifact': text, a: {...text, default: 'stock'}, b: {...text, default: 'web'}, tapes: text, set: text,
    refresh: {...text, default: '240'}, textures: {type: 'boolean', default: false}, resume: {type: 'boolean', default: false}, 'reuse-a': text, withhold: text,
    gl: {...text, default: 'swiftshader'}, out: text, help: {type: 'boolean', default: false},
  }})
  if (values.help) return values
  if (values.resume && (!values.out || values['reuse-a'] || values.withhold)) throw new Error('--resume needs --out and fresh comparisons')
  if (!values.artifact) throw new Error('--artifact is missing\n' + USAGE)
  for (const side of ['a', 'b'] as const) if (!['stock', 'web', 'late'].includes(values[side])) throw new Error('--' + side + ' takes stock, web or late')
  if (!GL_ARGS[values.gl]) throw new Error('--gl takes ' + Object.keys(GL_ARGS).join(' or '))
  if (!(Number(values.refresh) > 0 && Number(values.refresh) <= 1000)) throw new Error('--refresh takes a rate above 0 & up to 1000')
  if (values.withhold !== undefined && values.withhold !== 'auto') throw new Error('--withhold takes auto')
  if (values.withhold && (list(values.tapes).length !== 1 || values.set)) throw new Error('--withhold plays one tape, named w/ --tapes')
  return values
}

async function prepare(values: ReturnType<typeof readOptions>): Promise<Run> {
  const artifact = await readArtifact(resolve(values.artifact!)), other = values['b-artifact'] ? await readArtifact(resolve(values['b-artifact'])) : artifact
  const presets = ({zones}: Artifact) => JSON.stringify(zones.map(({id, index, preset}) => [id, index, preset]))
  if (presets(artifact) !== presets(other)) throw new Error('The two archives hold different zones')
  const {designed} = await readJson(join(root, 'zones/multi/tapes/gate.json'))
  const ids = await tapeIds(list(values.tapes), values.set, artifact.zones.map(zone => zone.id)), tapes: Tape[] = []
  for (const id of ids) tapes.push(await readTape(id, artifact.zones, designed))
  const page = await bundlePage(), extensions = await extensionResources()
  const serve: Run['serve'] = new Map([['/', [HTML, 'text/html']], ['/page.js', [page, 'text/javascript']]])
  for (const {route, bytes} of extensions) serve.set(route, [bytes, 'text/javascript'])
  for (const [side, {art, bytes}] of Object.entries({a: artifact, b: other})) serve.set('/' + side + '/art.json', [art, 'application/json']).set('/' + side + '/archive.sb3', [bytes, 'application/octet-stream'])
  const out = values.out ? resolve(values.out) : await mkdtemp(join(tmpdir(), 'msis3-web-parity-'))
  await mkdir(out, {recursive: true})
  if (!values.resume && (await readdir(out)).length) throw new Error('--out ' + out + ' is not empty')
  return {
    out, gl: values.gl, refresh: Number(values.refresh), textures: values.textures, withhold: Boolean(values.withhold), tapes,
    a: {name: 'a', loader: values.a as Loader, artifact}, b: {name: 'b', loader: values.b as Loader, artifact: other},
    policy: sha(JSON.stringify([await toolkitIdentity(), process.versions, sha(await readFile(import.meta.filename)),
      sha(await readFile(chromium.executablePath())), sha(await readFile(join(root,'tools/replay/observe-core.mjs'))),
      sha(await readFile(join(root,'tools/gate/gate-policy.mjs'))), designed])),
    origin: '', serve, page: sha(JSON.stringify([HTML, page, extensions.map(({route, sha256}) => [route, sha256])])),
  }
}

async function main(): Promise<number> {
  const values = readOptions()
  if (values.help) { console.log(USAGE); return 0 }
  const run = await prepare(values)
  if (!values.resume) return compare(run, values['reuse-a'])
  return resume(run)
}

// a new attempt keeps its own traces even when the budget interrupts the browser
async function resume(run: Run) {
  const groupSize = 4
  let remaining = run.tapes.length
  for (let start = 0; start < run.tapes.length; start += groupSize) {
    const tapes = run.tapes.slice(start, start + groupSize)
    const id = sha(JSON.stringify([sideKey(run,run.a),sideKey(run,run.b),tapes.map(t=>[t.id,t.sha256])]))
    const dir = join(run.out,id)
    await mkdir(dir,{recursive:true})
    const receipt = join(dir, 'verified.json')
    const saved = await readJson(receipt).catch((error: NodeJS.ErrnoException) => {
      if (error.code !== 'ENOENT') throw error
    })
    if (saved) {
      if (!/^attempt-[a-zA-Z0-9]+$/.test(saved.attempt)) throw Error('Invalid attempt path')
      const path = join(dir,saved.attempt)
      if (saved.id !== id || saved.digest !== await evidenceHash(path,tapes)) throw Error('Changed replay proof in '+dir)
      console.log('Verified saved tapes',tapes.map(t=>t.id))
    } else {
      const out = await mkdtemp(join(dir,'attempt-'))
      console.log('Remaining including current group:',remaining,'of',run.tapes.length)
      const result = await compare({...run,out,tapes})
      if (result !== 0) return result
      const record = {id,attempt:out.slice(dir.length+1),digest:await evidenceHash(out,tapes)}
      await writeFile(receipt,JSON.stringify(record)+'\n',{flag:'wx'})
    }
    remaining -= tapes.length
  }
  console.log(run.tapes.length,'tapes verified')
  return 0
}

async function evidenceHash(out: string, tapes: Tape[]) {
  return sha(JSON.stringify([sha(await readFile(join(out,'report.json'))),
    sha(await readFile(join(out,'a/side.json'))), await evidence(join(out,'a'),tapes), await evidence(join(out,'b'),tapes)]))
}

async function compare(run: Run, reuse?: string): Promise<number> {
  const server = await listen(run.serve)
  run.origin = 'http://127.0.0.1:' + (server.address() as AddressInfo).port + '/'
  try {
    const outcome = await playSideB(run, reuse ? await reuseSideA(run, resolve(reuse)) : await playSideA(run))
    await saveCanvases(run, outcome.verdicts)
    const {verdicts, inventory, costumes, withheld} = outcome
    const problem = run.withhold ? controlProblem(outcome) : null
    const report = {
      sides: [run.a, run.b].map(side => ({...sideKey(run, side), path: side.artifact.path})), costumes, inventory, withheld, controlProblem: problem,
      tapes: verdicts.map(verdict => ({...verdict, canvas: verdict.canvas && {...verdict.canvas, pixels: undefined}})),
    }
    await writeFile(join(run.out, 'report.json'), exactJson(report) + '\n')
    console.log('report in ' + run.out)
    if (run.withhold) {
      console.log(problem ? 'CONTROL FAILED: ' + problem : 'control caught at tick ' + verdicts[0].canvas!.tick)
      return problem ? 1 : 0
    }
    if (!verdicts.some(verdict => verdict.zoneCostumes)) throw new Error('No tape drew a zone\'s costume')
    if (verdicts.some(verdict => verdict.faults.length)) return 2
    const failed = verdicts.filter(verdict => verdict.differences.length).length
    console.log(failed || inventory.length ? failed + ' of ' + verdicts.length + ' tapes differ' : verdicts.length + ' tapes match')
    return failed || inventory.length ? 1 : 0
  } finally { server.close() }
}

if (import.meta.main) process.exitCode = await main().catch(error => { console.error('web-parity: ' + error.message); return 2 })
