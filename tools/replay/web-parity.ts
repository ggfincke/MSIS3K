// tools/replay/web-parity.ts
// play the same tapes through two web loaders, one page at a time, & fail on any difference in state or picture

import '../verify/entry.ts'
import {createServer, type Server} from 'node:http'
import type {AddressInfo} from 'node:net'
import {createRequire} from 'node:module'
import {mkdir, mkdtemp, readFile, readdir} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {dirname, join, resolve} from 'node:path'
import {parseArgs} from 'node:util'
import {root, sha, toolkit, toolkitIdentity} from '../core/toolkit.mjs'
import {PROFILES} from '../core/engine.mjs'
import {extensionResources} from '../core/turbowarp-extensions.mjs'
import {applyCombinedExpectations, bindZonesReceipt} from '../gate/gate-policy.mjs'
import {controlPaths, readControls, setupTape} from '../gate/sk-controls.ts'
import {launchBrowser} from '../verify/browser.ts'
import {normalizeTape} from './tape.mjs'
import {SK_HANDOFFS, SK_RATES, SK_STANDALONE_END, SK_ZONES, skRoute, skTapeId} from './sk-replay.ts'
import type {ArchiveArt, Chunk, Finish, LoadReport, Loader, Pixels, PlayOptions, TapeInput} from './web-parity-browser.ts'
import {
  CHECKPOINT_SCHEMA_VERSION, computePolicyDigest, executeResumedRun, executeSingleRun,
  type ParityDriver, type ParityPage, type RunSpec, type SideKey, type SideSpec,
} from './web-parity-checkpoint.ts'
import {
  buildRuntimeIdentity, runtimeIdentityProblems, type SkControls, type TapeRecord, type Trace,
} from './web-parity-diff.ts'
import {
  assertBudget, browserLaunchOptions, callTimeoutMs, DeadlineError, DEFAULT_RESERVES, GL_ARGS, GROUP_PLAN_POLICY,
  parseDeadlineMs, type GlMode,
} from './web-parity-plan.ts'

const USAGE = `node tools/replay/web-parity.ts --artifact MULTI_HFR.sb3 [options]
  --a LOADER, --b LOADER         stock, web, or late for web w/ each zone's art held back until it is needed (default stock against web)
  --b-artifact FILE              side b's archive (default: the same one)
  --tapes ZONE/TAPE,...          tapes to play, e.g. multi/aiz2-fall-into-hcz1
  --set quick|all                the zone handoffs & a tour per act, or every non-soak tape (default quick w/o --tapes)
  --set sk                       only named lock-on tapes, or both direct exits and Mushroom Hill checkpoint & map change
  --refresh HZ                   display rate (default 240)
  --textures                     also compare the pixels of every costume's gpu texture
  --resume                       checkpoint both sides atomically under --out, reuse only revalidated matches
  --reuse-a DIR                  an earlier run's finished DIR/a in place of playing side a
  --withhold auto                negative control on one tape: blank an image on side b, which has to fail
  --gl swiftshader|gl-egl        software rendering or the real gpu (default swiftshader)
  --out DIR                      a folder for traces, pictures & report.json (default: a new temporary one)
exits 0 when both sides match (or the control is caught), 1 on a difference, 2 when the check itself failed, 124 on deadline`

const require = createRequire(join(toolkit, 'package.json'))
const {build} = require('esbuild')
const {chromium} = require('playwright')
const {PNG} = require('pngjs')
const JSZip = require('jszip')

const HTML = '<!doctype html><html lang="en"><meta charset="utf-8"><title>MSIS3 web parity</title><link rel="icon" href="data:,"><div id="app" style="width:640px;height:360px"></div><script type="module" src="/page.js"></script></html>'
const HANDOFFS = ['aiz2-fall-into-hcz1', 'hcz2-clear-into-mgz1', 'mgz2-clear-into-cnz1', 'cnz2-cannon-into-icz1', 'icz2-exit-into-lbz1', 'lbz2-ending-into-mhz1'].map(name => 'multi/' + name)
const TOURS = [
  'angel-island/act1-tour', 'angel-island/act2-tour', 'hydrocity/act1-tour-play', 'hydrocity/act2-tour-play',
  'marble-garden/act1-tour', 'marble-garden/act2-tour', 'carnival-night/act1-tour', 'carnival-night/act2-tour',
  'icecap/act1-through-launch-base-code', 'icecap/act2-direct-to-code',
  'launch-base/act1-sonic-through-mushroom-hill-code', 'launch-base/act2-smoke',
  'mushroom-hill/act1-switch-sonic', 'mushroom-hill/act2-into-fbz1-sonic',
]
// every helper & policy module whose behavior affects replay, diffing, grouping or checkpoint validity
const POLICY_FILES = [
  'tools/replay/web-parity.ts',
  'tools/replay/web-parity-plan.ts',
  'tools/replay/web-parity-diff.ts',
  'tools/replay/web-parity-checkpoint.ts',
  'tools/replay/web-parity-browser.ts',
  'tools/replay/web-parity-late.ts',
  'tools/replay/sk-replay.ts',
  'tools/replay/sk-probe.ts',
  'engine/maps.json',
  'tools/replay/observe-core.mjs',
  'tools/replay/tape.mjs',
  'tools/replay/stepper-browser.mjs',
  'tools/gate/gate-policy.mjs',
  'tools/gate/sk-controls.ts',
  'tools/gate/sk-routes.ts',
  'tools/verify/batch.ts',
  'tools/core/engine.mjs',
  'tools/core/turbowarp-extensions.mjs',
  'tools/core/archive-settings.mjs',
  'tools/verify/browser.ts',
  'zones/multi/manifest.json',
  'zones/multi/tapes/gate.json',
]
// a stock load takes minutes on a busy machine, & one chunk of steps seconds
const LOAD_MINUTES = 45, CALL_MINUTES = 15, STEPS_PER_CHUNK = 1000
const SK_INPUTS_DIR = join(root, 'zones/mushroom-hill/inputs')

interface Artifact {
  path: string
  bytes: Buffer
  sha256: string
  zonesReceiptSha256: string
  art: Buffer
  artSha256: string
  zones: any[]
  owners: Map<string, string>
}

interface Prepared {
  run: RunSpec
  serve: Map<string, [string | Buffer, string]>
}

const readJson = async (path: string) => JSON.parse(await readFile(path, 'utf8'))
const list = (text?: string) => (text ?? '').split(',').map(item => item.trim()).filter(Boolean)
const seconds = (ms: number) => (ms / 1000).toFixed(1) + ' s'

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
  if (bound.problems.length || !bound.zonesReceiptSha256) {
    throw new Error(receipt + ': ' + (bound.problems.join(', ') || 'missing zones receipt digest'))
  }
  const shared = new Set(bound.receipt.shared), owners = new Map<string, string>()
  for (const {id} of bound.zones) for (const sprite of Object.values<string>(bound.receipt.renamed[id])) if (!shared.has(sprite)) owners.set(sprite, id)
  const artBytes = Buffer.from(JSON.stringify(art))
  return {
    path, bytes, sha256, zonesReceiptSha256: bound.zonesReceiptSha256,
    art: artBytes, artSha256: sha(artBytes), zones: bound.zones, owners,
  }
}

// every tape of the sets named & each one's reason to stay out of 'all'
export async function tapeIds(named: string[], set: string | undefined, zones: string[], refresh = 240): Promise<string[]> {
  if (set === 'sk') {
    const ids = named.length ? named : [...SK_HANDOFFS, 'mushroom-hill/act1-star-post', 'mushroom-hill/miniboss-sign-handoff-sonic']
    for (const id of ids) if (!skTapeId(id)) throw Error('Outside lock-on replay scope: ' + id)
    return [...new Set(ids)]
  }
  if (set !== undefined && set !== 'quick' && set !== 'all') throw new Error('--set takes quick, all or sk')
  const ids = [...named, ...(set === 'quick' || (!set && !named.length) ? [...HANDOFFS, ...TOURS] : [])]
  if (set === 'all') {
    const skRate = SK_RATES.some(rate => rate === refresh)
    for (const zone of ['multi', ...zones]) {
      const folder = join(root, 'zones', zone, 'tapes')
      const skZone = SK_ZONES.includes(zone)
      let entries: string[]
      try { entries = await readdir(folder) }
      catch (error) {
        if (skZone && (error as NodeJS.ErrnoException).code === 'ENOENT') continue
        throw error
      }
      let soakTapes: string[] = []
      try { ({soakTapes = []} = await readJson(join(folder, 'gate.json'))) }
      catch (error) {
        if (!(skZone && (error as NodeJS.ErrnoException).code === 'ENOENT')) throw error
      }
      const names = entries.filter(name => name.endsWith('.json') && !name.startsWith('probe-') && name !== 'gate.json').map(name => name.slice(0, -5)).sort()
      // * a title tape's cursor path & saved keys follow the 60 fps menu, so the gate keeps them off display-rate archives;
      //   physical super fixtures are recorded only at 50, 75 & 144 Hz
      const left = names.filter(name => {
        const id = zone + '/' + name
        return soakTapes.includes(name) || name.startsWith('title-') || SK_STANDALONE_END.test(id) ||
          (!skRate && controlPaths([id], SK_INPUTS_DIR).length > 0)
      })
      if (left.length) console.log('left out of all: ' + left.map(name => zone + '/' + name).join(', '))
      ids.push(...names.filter(name => !left.includes(name)).map(name => zone + '/' + name))
    }
  }
  return [...new Set(ids)]
}

async function readPhysicalControls(id: string, refresh: number): Promise<{physical: Record<string, any[]>, controls: SkControls} | null> {
  const sources = controlPaths([id], SK_INPUTS_DIR)
  if (!sources.length) return null
  const match = sources.find(entry => entry.rate === refresh)
  if (!match) throw new Error('Physical super controls for ' + id + ' require 50, 75 or 144 Hz, not ' + refresh)
  const controls = readControls(match)
  const bytes = await readFile(controls.path)
  if (sha(bytes) !== controls.sha256) throw new Error('Physical super controls changed during load: ' + controls.path)
  const parsed = normalizeTape(JSON.parse(bytes.toString('utf8')))
  if (parsed.localStorage !== undefined || Object.keys(parsed.expect).length ||
      Object.values(parsed.events).flat().some(event => 'set' in event)) {
    throw new Error('Physical super controls take only key and pad events: ' + controls.path)
  }
  return {physical: parsed.events, controls: {sha256: controls.sha256, pairs: controls.pairs}}
}

// a held zone's tape starts in its zone & expects what the combined project does there, as the gate's lane 1 plays it
export async function readTape(id: string, zones: any[], designed: Record<string, any>, refresh = 240): Promise<TapeRecord> {
  if (SK_STANDALONE_END.test(id)) throw Error('Use the combined act2-into-fbz1 tape for ' + id)
  const [zone, name, extra] = id.split('/'), entry = zones.find(held => held.id === zone)
  if (!name || extra !== undefined || (zone !== 'multi' && !entry)) throw new Error('Unknown tape ' + id + ', use ZONE/TAPE')
  let source = await readJson(join(root, 'zones', zone, 'tapes', name + '.json')).catch(error => { throw new Error('Unknown tape ' + id + ': ' + error.message) })
  const extraControls = await readPhysicalControls(id, refresh)
  if (extraControls) source = setupTape(id, source)
  if (entry) {
    source.expect = applyCombinedExpectations(source.expect, designed[id]).expect
    if (entry.index !== 1) source.inputs = [{tick: 1, set: entry.preset}, ...source.inputs]
  }
  const {expect, ...normalized} = normalizeTape(source)
  const input: TapeInput = extraControls ? {...normalized, physical: extraControls.physical} : normalized
  if (skTapeId(id)) {
    const sk = skRoute(id, input)
    const controls = extraControls?.controls
    const sha256 = sha(JSON.stringify(controls ? [input, expect, sk, controls.sha256] : [input, expect, sk]))
    return {id, sk, ...(controls ? {controls} : {}), sha256, input, expect}
  }
  return {id, sha256: sha(JSON.stringify([input, expect])), input, expect}
}

async function bundlePage(): Promise<string> {
  const built = await build({
    entryPoints: [join(root, 'tools/replay/web-parity-browser.ts')], bundle: true, write: false, format: 'esm', platform: 'browser',
    target: 'es2022', nodePaths: [join(toolkit, 'node_modules')], external: ['node:*'], logLevel: 'silent', absWorkingDir: root,
  })
  return built.outputFiles[0].text
}

async function listen(serve: Prepared['serve']): Promise<Server> {
  const server = createServer((request, response) => {
    const hit = serve.get(new URL(request.url!, 'http://localhost').pathname)
    if (!hit) response.writeHead(404).end()
    else response.writeHead(200, {'Content-Type': hit[1], 'Cache-Control': 'no-store'}).end(hit[0])
  })
  await new Promise<void>((done, fail) => server.once('error', fail).listen(0, '127.0.0.1', done))
  return server
}

function encodePng({width, height, data}: Pixels): Buffer {
  const png = new PNG({width, height}), bytes = Buffer.from(data, 'base64')
  // readPixels starts at the bottom row
  for (let y = 0; y < height; y++) bytes.copy(png.data, y * width * 4, (height - 1 - y) * width * 4, (height - y) * width * 4)
  return PNG.sync.write(png)
}

function decodePng(bytes: Buffer): Pixels {
  const png = PNG.sync.read(bytes), {width, height} = png
  const out = Buffer.alloc(width * height * 4)
  for (let y = 0; y < height; y++) png.data.copy(out, (height - 1 - y) * width * 4, y * width * 4, (y + 1) * width * 4)
  return {step: 0, width, height, data: out.toString('base64')}
}

// verify returned scoped replay digests instead of overwriting them
export function assertReturnedSkEvidence(
  end: Omit<Finish, 'mismatch'>,
  tape: Pick<TapeRecord, 'id' | 'sk' | 'sha256' | 'controls'>,
  archiveSha256: string,
  keep?: number,
): void {
  if (!tape.sk) {
    if (end.sk !== undefined) throw new Error('Unexpected scoped replay evidence for ' + tape.id)
    return
  }
  if (!end.sk) {
    if (keep === undefined) throw new Error('Missing scoped replay evidence for ' + tape.id)
    return
  }
  if (end.sk.archiveSha256 !== archiveSha256) {
    throw new Error('Scoped replay archive digest mismatch for ' + tape.id)
  }
  if (end.sk.tapeSha256 !== tape.sha256) {
    throw new Error('Scoped replay tape digest mismatch for ' + tape.id)
  }
  if (tape.controls ? end.sk.inputSha256 !== tape.controls.sha256 : end.sk.inputSha256 !== undefined) {
    throw new Error('Scoped replay input digest mismatch for ' + tape.id)
  }
}

// one side's archive in a fresh browser. anything that goes wrong in the page rejects the call then in flight
async function openPage(origin: string, glMode: GlMode, side: SideSpec, deadlineMs: number | null): Promise<ParityPage> {
  const executablePath = side.key.browser
  const browser = await launchBrowser(chromium, browserLaunchOptions(glMode, executablePath))
  let closed = false
  const close = async () => {
    if (closed) return
    closed = true
    await browser.close()
  }
  const failed = Promise.withResolvers<never>()
  const fail = (message: string) => failed.reject(new Error('Side ' + side.name + ': ' + message))
  failed.promise.catch(() => {})
  browser.on('disconnected', () => fail('the browser closed or crashed'))

  async function timed<T>(phase: string, defaultMs: number, task: () => Promise<T>): Promise<T> {
    const {timeoutMs, byDeadline} = callTimeoutMs(defaultMs, deadlineMs, DEFAULT_RESERVES.shutdownMs)
    const timer = setTimeout(() => {
      if (byDeadline && deadlineMs !== null) failed.reject(new DeadlineError(phase, deadlineMs, deadlineMs - Date.now()))
      else fail(phase + ' took over ' + Math.round(defaultMs / 60_000) + ' minutes')
    }, timeoutMs)
    try { return await Promise.race([task(), failed.promise]) } finally { clearTimeout(timer) }
  }

  try {
    const context = await browser.newContext({viewport: {width: 880, height: 480}})
    await context.route((url: URL) => !url.href.startsWith(origin), (route: any) => {
      fail('blocked a request to ' + route.request().url())
      return route.abort()
    })
    const page = await context.newPage()
    page.on('crash', () => fail('the page crashed'))
    page.on('pageerror', (error: Error) => fail('page error: ' + error.message))
    page.on('response', (response: any) => { if (response.status() >= 400) fail(response.url() + ' answered ' + response.status()) })
    page.on('console', (message: any) => { if (message.type() === 'error') fail('console error: ' + message.text()) })

    const call = <T>(name: string, ...args: unknown[]): Promise<T> =>
      timed(name, (name === 'load' ? LOAD_MINUTES : CALL_MINUTES) * 60_000, () =>
        page.evaluate(([fn, list]: any) => (window as any).webParity[fn](...list), [name, args]))

    await timed('goto', LOAD_MINUTES * 60_000, () => page.goto(origin))
    const loaded = await call<LoadReport>('load', side.loader, '/' + side.name, side.artifact.sha256)
    const runtime = buildRuntimeIdentity(browser.version(), executablePath, glMode, loaded.gl, loaded.canvas)
    const problems = runtimeIdentityProblems(runtime, glMode)
    if (problems.length) throw new Error('Side ' + side.name + ' runtime rejected: ' + problems.join('; '))
    const {loadMs, heapPeak, heapAfter, canvas} = loaded
    console.log('side ' + side.name + ' (' + side.loader + ' ' + side.artifact.sha256.slice(0, 12) + ') loaded in ' + seconds(loadMs) + ', js heap ' + (heapPeak / 2 ** 30).toFixed(2) + ' GiB at peak & ' + (heapAfter / 2 ** 30).toFixed(2) + ' GiB after, canvas ' + canvas.join('x') + ', renderer ' + (runtime.unmaskedRenderer || runtime.renderer))

    return {
      loaded,
      runtime,
      async inventory(textures: boolean): Promise<string[]> {
        const lines: string[] = []
        for (const sprite of loaded.targets) {
          assertBudget(deadlineMs, DEFAULT_RESERVES.chunkMs, 'inventory ' + sprite)
          for (const line of await call<string[]>('inventory', sprite, textures)) lines.push(line)
        }
        return lines
      },
      withhold: (art: string) => call<number>('withhold', art),
      async playTape(tape: TapeRecord, options: PlayOptions, label: string): Promise<{trace: Trace, mismatch: Pixels | null}> {
        const names = tape.sk && Object.fromEntries(Object.entries(tape.expect).map(([tick, values]) => [tick, Object.keys(values)]))
        const trace = {
          tape: tape.id, sha256: tape.sha256,
          initial: await call<string>(
            'start',
            tape.input,
            options,
            tape.sk,
            names,
            tape.controls?.sha256,
            tape.sk ? tape.sha256 : undefined,
            tape.sk ? side.artifact.sha256 : undefined,
          ),
          rows: [] as string[], canvases: [] as string[],
        }
        let told = Date.now()
        for (let done = false; !done;) {
          assertBudget(deadlineMs, DEFAULT_RESERVES.chunkMs, label + ' ' + tape.id)
          const chunk: Chunk = await call('advance', STEPS_PER_CHUNK)
          for (const row of chunk.rows) trace.rows.push(row)
          for (const canvasLine of chunk.canvases) trace.canvases.push(canvasLine)
          done = chunk.done || (options.keep !== undefined && chunk.step >= options.keep)
          if (!done && Date.now() - told > 30_000) {
            told = Date.now()
            console.error(label + ' ' + tape.id + ': tick ' + chunk.tick + ' of ' + tape.input.ticks)
          }
        }
        const {mismatch, ...end}: Finish = await call('finish')
        assertReturnedSkEvidence(end, tape, side.artifact.sha256, options.keep)
        return {trace: {...trace, end}, mismatch}
      },
      close,
    }
  } catch (error) {
    await close()
    throw error
  }
}

function readOptions() {
  const text = {type: 'string'} as const
  const {values} = parseArgs({options: {
    artifact: text, 'b-artifact': text, a: {...text, default: 'stock'}, b: {...text, default: 'web'}, tapes: text, set: text, campaign: text,
    refresh: text, textures: {type: 'boolean', default: false}, resume: {type: 'boolean', default: false}, 'reuse-a': text, withhold: text,
    gl: {...text, default: 'swiftshader'}, out: text, help: {type: 'boolean', default: false},
  }})
  if (values.help) return values
  if (values.campaign !== undefined) {
    if (values.campaign !== 'sk' || (values.set && values.set !== 'sk')) throw Error('--campaign sk requires scoped tapes')
    values.set = 'sk'
  }
  values.refresh ??= values.set === 'sk' ? '144' : '240'
  if (values.resume && (!values.out || values['reuse-a'] || values.withhold)) throw new Error('--resume needs --out and fresh comparisons')
  if (values.withhold && (values.resume || values['reuse-a'])) throw new Error('--withhold requires a fresh run without --resume or --reuse-a')
  if (!values.artifact) throw new Error('--artifact is missing\n' + USAGE)
  for (const side of ['a', 'b'] as const) if (!['stock', 'web', 'late'].includes(values[side])) throw new Error('--' + side + ' takes stock, web or late')
  if (!Object.hasOwn(GL_ARGS, values.gl)) throw new Error('--gl takes ' + Object.keys(GL_ARGS).join(' or '))
  if (!(Number(values.refresh) > 0 && Number(values.refresh) <= 1000)) throw new Error('--refresh takes a rate above 0 & up to 1000')
  if (values.withhold !== undefined && values.withhold !== 'auto') throw new Error('--withhold takes auto')
  if (values.withhold && (list(values.tapes).length !== 1 || (values.set && values.set !== 'sk'))) throw new Error('--withhold plays one tape, named w/ --tapes')
  if (values.set === 'sk') {
    if (!SK_RATES.some(rate => rate === Number(values.refresh))) throw Error('--set sk needs 50, 75 or 144 Hz')
  }
  return values
}

function makeSideKey(input: {
  artifact: Artifact, loader: Loader, page: string, refresh: number, textures: boolean,
  policy: string, glMode: GlMode, browser: string,
}): SideKey {
  const {artifact, loader, page, refresh, textures, policy, glMode, browser} = input
  return {
    schemaVersion: CHECKPOINT_SCHEMA_VERSION,
    archive: artifact.sha256,
    zonesReceipt: artifact.zonesReceiptSha256,
    loader,
    page,
    refresh,
    textures,
    policy,
    art: artifact.artSha256,
    glMode,
    gl: GL_ARGS[glMode],
    browser,
  }
}

async function prepare(values: ReturnType<typeof readOptions>): Promise<Prepared> {
  const deadlineMs = parseDeadlineMs(process.env.MSIS3_DEADLINE_MS)
  const artifact = await readArtifact(resolve(values.artifact!))
  const other = values['b-artifact'] ? await readArtifact(resolve(values['b-artifact'])) : artifact
  const presets = ({zones}: Artifact) => JSON.stringify(zones.map(({id, index, preset}) => [id, index, preset]))
  if (presets(artifact) !== presets(other)) throw new Error('The two archives hold different zones')
  const {designed} = await readJson(join(root, 'zones/multi/tapes/gate.json'))
  const refresh = Number(values.refresh)
  const ids = await tapeIds(list(values.tapes), values.set, artifact.zones.map(zone => zone.id), refresh), tapes: TapeRecord[] = []
  for (const id of ids) tapes.push(await readTape(id, artifact.zones, designed, refresh))
  const pageJs = await bundlePage(), extensions = await extensionResources()
  const serve: Prepared['serve'] = new Map([['/', [HTML, 'text/html']], ['/page.js', [pageJs, 'text/javascript']]])
  for (const {route, bytes} of extensions) serve.set(route, [bytes, 'text/javascript'])
  for (const [side, {art, bytes}] of Object.entries({a: artifact, b: other})) {
    serve.set('/' + side + '/art.json', [art, 'application/json']).set('/' + side + '/archive.sb3', [bytes, 'application/octet-stream'])
  }
  const out = values.out ? resolve(values.out) : await mkdtemp(join(tmpdir(), 'msis3-web-parity-'))
  await mkdir(out, {recursive: true})
  if (!values.resume && (await readdir(out)).length) throw new Error('--out ' + out + ' is not empty')
  const glMode = values.gl as GlMode, browser = chromium.executablePath()
  const policyFiles: Array<[string, string]> = await Promise.all(
    POLICY_FILES.map(async rel => [rel, sha(await readFile(join(root, rel)))] as [string, string]),
  )
  const policy = computePolicyDigest({
    toolkitIdentity: await toolkitIdentity(),
    processVersions: process.versions,
    browserBinarySha256: sha(await readFile(browser)),
    files: policyFiles,
    designed,
    groupingPolicy: GROUP_PLAN_POLICY,
  })
  const pageHash = sha(JSON.stringify([HTML, pageJs, extensions.map(({route, sha256}) => [route, sha256])]))
  const toSide = (name: 'a' | 'b', loader: Loader, artObj: Artifact): SideSpec => ({
    name,
    loader,
    artifact: {
      path: artObj.path, sha256: artObj.sha256, zonesReceiptSha256: artObj.zonesReceiptSha256,
      artSha256: artObj.artSha256, owners: artObj.owners,
    },
    key: makeSideKey({artifact: artObj, loader, page: pageHash, refresh, textures: values.textures, policy, glMode, browser}),
  })
  return {
    run: {
      out, glMode, refresh, textures: values.textures, withhold: Boolean(values.withhold), deadlineMs, tapes,
      a: toSide('a', values.a as Loader, artifact),
      b: toSide('b', values.b as Loader, other),
      policy: GROUP_PLAN_POLICY,
    },
    serve,
  }
}

async function main(): Promise<number> {
  const values = readOptions()
  if (values.help) { console.log(USAGE); return 0 }
  const {run, serve} = await prepare(values)
  const server = await listen(serve)
  const origin = 'http://127.0.0.1:' + (server.address() as AddressInfo).port + '/'
  const driver: ParityDriver = {
    openSide: (side, deadlineMs) => openPage(origin, run.glMode, side, deadlineMs),
    encodePng,
    decodePng,
  }
  try {
    const result = values.resume
      ? await executeResumedRun(run, driver)
      : await executeSingleRun(run, driver, values['reuse-a'] ? resolve(values['reuse-a']) : undefined)
    return result.exitCode
  } finally { server.close() }
}

if (import.meta.main) process.exitCode = await main().catch(error => { console.error('web-parity: ' + error.message); return 2 })
