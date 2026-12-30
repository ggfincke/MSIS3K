// tools/gate/checkpoints.ts
// atomic per-comparison gate checkpoints w/ exact effective identity & verified trace restore

import {execFileSync} from 'node:child_process'
import {createHash, randomBytes} from 'node:crypto'
import {mkdir, readFile, rename, rm, stat, writeFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {cpus} from 'node:os'
import {dirname, isAbsolute, join} from 'node:path'
import {gunzipSync, gzipSync} from 'node:zlib'
import {OBSERVE_OUT_VERSION} from '../replay/tape.mjs'
import {observedDigestProblem} from './gate-verification.ts'

export const CHECKPOINT_VERSION = 1
export const DEADLINE_EXIT_CODE = 124

const GL_ARGS: Record<string, ReadonlyArray<string>> = {
  swiftshader: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  'gl-egl': ['--use-gl=angle', '--use-angle=gl-egl', '--ignore-gpu-blocklist', '--enable-gpu'],
}
const GL_SYNC_MODES = new Set(['off', 'flush', 'finish'])
export const RENDERER_ENV_KEYS = [
  'LIBGL_ALWAYS_SOFTWARE', '__GLX_VENDOR_LIBRARY_NAME', 'MESA_GL_VERSION_OVERRIDE',
  'GALLIUM_DRIVER', 'VK_ICD_FILENAMES', 'OBSERVE_WARM_PAGES',
] as const

export const SCRIPT_PATHS = [
  'engine/constants.json',
  'engine/maps.json',
  'tools/gate/gate.mjs',
  'tools/gate/gate-policy.mjs',
  'tools/gate/gate-verification.ts',
  'tools/gate/archive-reuse.ts',
  'tools/gate/checkpoints.ts',
  'tools/verify/browser.ts',
  'tools/verify/entry.ts',
  'tools/replay/observe.mjs',
  'tools/replay/observe-worker.mjs',
  'tools/replay/observe-engine.mjs',
  'tools/replay/observe-core.mjs',
  'tools/replay/observer-browser.mjs',
  'tools/replay/stepper-browser.mjs',
  'tools/replay/sk-replay.ts',
  'tools/replay/sk-probe.ts',
  'tools/replay/web-parity-browser.ts',
  'tools/replay/web-parity-late.ts',
  'tools/replay/tape.mjs',
  'tools/replay/count-blocks.mjs',
  'tools/replay/vanilla-vm.ts',
  'tools/replay/rename-map.mjs',
  'tools/core/toolkit.mjs',
  'tools/core/toolkit-root.mjs',
  'tools/core/toolkit-pin.json',
  'tools/core/engine.mjs',
  'tools/core/limits.mjs',
  'tools/core/archives.mjs',
  'tools/core/archive-settings.mjs',
  'tools/core/turbowarp-extensions.mjs',
  'tools/core/costs.mjs',
  'tools/build/size.mjs',
  'reference/turbowarp-extensions/downloads.json',
  'web/archive-reader.ts',
  'web/art-owners.ts',
  'web/art-store.ts',
  'web/compile-names.ts',
  'web/loader.ts',
  'web/maps.ts',
  'web/pace.ts',
  'web/png-pixels.ts',
  'web/project-loader.ts',
  'web/runtime-patches.ts',
  'web/zone-art.ts',
] as const

export type TracesMode = 'none' | 'reach' | 'full'
export type CheckpointKind = 'observe' | 'l5-count' | 'l9-count' | 'l9-size'
export type JsonObject = Record<string, unknown>
export type SelectedArchive = {id?: string; path: string; sha256: string}

export type RendererFingerprint = {
  glBackend: string
  glArgs: string[]
  glSync: string
  rendererEnv: Record<string, string | null>
}

export type BrowserRendererIdentity = RendererFingerprint & {
  channel: string | null
  version: string
  executable: string | null
}

export type GateEnvironmentIdentity = {
  version: typeof CHECKPOINT_VERSION
  scriptsSha256: string
  scripts: Record<string, string | null>
  toolkit: JsonObject
  browser: BrowserRendererIdentity
  node: string
  host: {arch: string; platform: string; cpu: string | null}
}

export type CheckpointReceipt = {
  version: typeof CHECKPOINT_VERSION
  kind: CheckpointKind
  // a failed one is only read back by a run that keeps failures
  status: 'passed' | 'failed'
  keyHash: string
  createdAt: string
  label: string
  name: string
  stem: string
  lane: number | null
  zone: string
  tape: string | null
  tracesMode: TracesMode | null
  archives: {
    left: string
    right: string | null
    aSha256: string
    bSha256: string | null
  }
  payload: {
    file: string
    encoding: 'gzip'
    rawSha256: string
    gzipSha256: string
    rawBytes: number
    gzipBytes: number
  }
  key: JsonObject
}

export type CheckpointMeta = {
  name: string
  stem: string
  lane: number | null
  zone: string
  tape: string | null
  left: string
  right: string | null
  aSha256: string
  bSha256: string | null
}

export type CanonicalObserveFlags = {
  leftTapeSha256: string
  rightTapeSha256: string
  renameMapSha256: string | null
  localStorageSha256: string | null
  ignoreTarget: string | null
  traceSounds: string | null
  traceLocal: string | null
  expect: 'on' | 'off'
  refresh: string | null
  jitter: string | null
  simulationValues: string | null
  simulationZone: string | null
  otherFlags: Array<[string, string]>
}

export type ObserveSnapshotIdentity = {
  every: number
  scale: number
  tieMargin: number
  tieNeighbours: string | null
  tieMatch: string | null
  tieTolerance: string | null
  tieShare: number
  tieRun: number
}

export type ObserveKeyInput = {
  env: GateEnvironmentIdentity
  lane: number | null
  zone: string
  hostZone: string
  tape: string
  left: string
  right: string
  aSha256: string
  bSha256: string
  flags: CanonicalObserveFlags
  requiredExpect: [number, number] | null
  maxDifferences: number
  ignorePattern: string | null
  ignoreKinds: string[]
  targetGroups: string[][]
  snapshot: ObserveSnapshotIdentity | null
  gateClass: string | null
  designed: unknown
  waterPolicy: unknown
  zonePolicySha256: string
  hostPolicySha256: string
}

export type L5CountKeyInput = {
  env: GateEnvironmentIdentity
  zone: string
  id: string
  tape: string
  aSha256: string
  bSha256: string
  leftTapeSha256: string
  rightTapeSha256: string
  renameMapSha256: string | null
  track: string
  window: string | null
  zonePolicySha256: string
}

export type L9CountKeyInput = {
  env: GateEnvironmentIdentity
  zone: string
  hostZone: string
  id: string
  tape: string
  left: string
  right: string
  aSha256: string
  bSha256: string
  leftTapeSha256: string
  rightTapeSha256: string
  renameMapSha256: string | null
  window: string | null
  throughWindow: boolean
  zonePolicySha256: string
  hostPolicySha256: string
}

export type L9SizeKeyInput = {
  env: GateEnvironmentIdentity
  zone: string
  id: string
  aSha256: string
  bSha256: string | null
}

const SIZE_KEYS = ['textures', 'pcm', 'entries', 'encoded', 'sent', 'costumesPerTarget'] as const
const TRACES_ORDER: Record<TracesMode, ReadonlyArray<TracesMode>> = {
  full: ['full'],
  reach: ['reach', 'full'],
  none: ['none', 'reach', 'full'],
}

export const sha256 = (bytes: string | Uint8Array): string => createHash('sha256').update(bytes).digest('hex')

// deterministic JSON w/ sorted object keys for collision-free identity hashing
export function canonicalJson (value: unknown): string {
  if (value === null || typeof value !== 'object') return JSON.stringify(value)
  if (Array.isArray(value)) return '[' + value.map(item => canonicalJson(item === undefined ? null : item)).join(',') + ']'
  const entries = Object.entries(value as JsonObject).filter(([, v]) => v !== undefined).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)
  return '{' + entries.map(([k, v]) => JSON.stringify(k) + ':' + canonicalJson(v)).join(',') + '}'
}

export async function hashScripts (rootDir: string, paths: ReadonlyArray<string> = SCRIPT_PATHS) {
  const scripts: Record<string, string | null> = {}
  const sorted = [...paths].sort()
  for (const rel of sorted) {
    const bytes = await readFile(join(rootDir, rel)).catch((error: NodeJS.ErrnoException) => {
      if (error.code === 'ENOENT') return null
      throw error
    })
    scripts[rel] = bytes ? sha256(bytes) : null
  }
  return {scriptsSha256: sha256(canonicalJson(scripts)), scripts}
}

// shared gl & renderer env fingerprint used by both gate checkpoints and observe's trace cache
export function readRendererFingerprint (env: NodeJS.ProcessEnv = process.env): RendererFingerprint {
  const glBackend = env.OBSERVE_GL_BACKEND || 'swiftshader'
  const glArgs = GL_ARGS[glBackend]
  if (!glArgs) throw new Error('OBSERVE_GL_BACKEND must be swiftshader or gl-egl, not ' + glBackend)
  const glSync = env.OBSERVE_GL_SYNC || (glBackend === 'swiftshader' ? 'flush' : 'off')
  if (!GL_SYNC_MODES.has(glSync)) throw new Error('OBSERVE_GL_SYNC must be off, flush or finish, not ' + glSync)
  const rendererEnv = Object.fromEntries(RENDERER_ENV_KEYS.map(key => [key, env[key] ?? null]))
  return {glBackend, glArgs: [...glArgs], glSync, rendererEnv}
}

export function rendererFingerprintOf (browser: BrowserRendererIdentity): RendererFingerprint {
  return {
    glBackend: browser.glBackend,
    glArgs: [...browser.glArgs],
    glSync: browser.glSync,
    rendererEnv: Object.fromEntries(RENDERER_ENV_KEYS.map(key => [key, browser.rendererEnv?.[key] ?? null])),
  }
}

export function sameRendererFingerprint (a: unknown, b: unknown): boolean {
  if (!a || !b || typeof a !== 'object' || Array.isArray(a) || typeof b !== 'object' || Array.isArray(b)) return false
  return canonicalJson(a) === canonicalJson(b)
}

// probe playwright's chromium version via --version without launching a browser or taking an observe slot
export function probeBrowserRendererIdentity (toolkitDir: string, env: NodeJS.ProcessEnv = process.env): BrowserRendererIdentity {
  const renderer = readRendererFingerprint(env)
  const channel = env.OBSERVE_BROWSER_CHANNEL || null
  const require = createRequire(join(toolkitDir, 'package.json'))
  const {registry} = require('playwright-core/lib/coreBundle').registry
  const name = channel === 'chromium-tip-of-tree' ? 'chromium-tip-of-tree-headless-shell'
    : channel && registry.isChromiumAlias(channel) ? 'chromium' : channel ?? 'chromium-headless-shell'
  const executable = registry.findExecutable(name)?.executablePath?.()
  if (!executable) throw new Error('Could not resolve playwright browser executable for channel ' + (channel ?? 'default'))
  const output = execFileSync(executable, ['--version'], {encoding: 'utf8', timeout: 5000}).trim()
  const version = / (\d+(?:\.\d+){3})$/.exec(output)?.[1] ?? output
  if (!version) throw new Error('Browser executable ' + executable + ' reported an empty --version')
  return {channel, version, executable, ...renderer}
}

export async function buildEnvironmentIdentity (options: {
  rootDir: string
  toolkitDir: string
  toolkit: JsonObject
  env?: NodeJS.ProcessEnv
  browser?: BrowserRendererIdentity
}): Promise<GateEnvironmentIdentity> {
  const {scriptsSha256, scripts} = await hashScripts(options.rootDir)
  const browser = options.browser ?? probeBrowserRendererIdentity(options.toolkitDir, options.env)
  return {
    version: CHECKPOINT_VERSION,
    scriptsSha256,
    scripts,
    toolkit: options.toolkit,
    browser,
    node: process.version,
    host: {arch: process.arch, platform: process.platform, cpu: cpus()[0]?.model ?? null},
  }
}

// canonicalize observe CLI flags by hashing referenced tape/map/storage files so ephemeral --label paths never leak
export async function canonicalizeObserveFlags (options: {
  extra: ReadonlyArray<string>
  passed: ReadonlyArray<string>
  leftTapePath: string
  rightIsPre: boolean
  renameMapArgs: ReadonlyArray<string>
  readFileHash: (path: string) => Promise<string>
}): Promise<CanonicalObserveFlags> {
  const leftTapeSha256 = await options.readFileHash(options.leftTapePath)
  const combined = [...options.passed, ...(options.rightIsPre ? options.renameMapArgs : []), ...options.extra]
  let rightTapeSha256 = leftTapeSha256
  let renameMapSha256: string | null = null
  let expectedRenameSha: string | null = null
  let localStorageSha256: string | null = null
  let ignoreTarget: string | null = null
  let traceSounds: string | null = null
  let traceLocal: string | null = null
  let expect: 'on' | 'off' = 'on'
  let refresh: string | null = null
  let jitter: string | null = null
  let simulationValues: string | null = null
  let simulationZone: string | null = null
  const otherFlags: Array<[string, string]> = []

  for (let i = 0; i < combined.length; i += 2) {
    const flag = combined[i], value = combined[i + 1]
    if (!flag?.startsWith('--') || value === undefined) throw new Error('Malformed observe flag pair near ' + String(flag))
    if (flag === '--trace-cache') continue
    if (flag === '--rename-map') { renameMapSha256 = await options.readFileHash(value); continue }
    if (flag === '--rename-map-sha256') { expectedRenameSha = value; continue }
    if (flag === '--compare-tape') { rightTapeSha256 = await options.readFileHash(value); continue }
    if (flag === '--local-storage') { localStorageSha256 = await options.readFileHash(value); continue }
    if (flag === '--ignore-target') { ignoreTarget = value; continue }
    if (flag === '--trace-sounds') { traceSounds = value; continue }
    if (flag === '--trace-local') { traceLocal = value; continue }
    if (flag === '--expect') { expect = value === 'off' ? 'off' : 'on'; continue }
    if (flag === '--refresh') { refresh = value; continue }
    if (flag === '--jitter') { jitter = value; continue }
    if (flag === '--simulation-values') { simulationValues = value; continue }
    if (flag === '--simulation-zone') { simulationZone = value; continue }
    otherFlags.push([flag, value])
  }
  if (expectedRenameSha && renameMapSha256 && expectedRenameSha !== renameMapSha256) {
    throw new Error('Rename map sha256 mismatch: flag ' + expectedRenameSha + ', file ' + renameMapSha256)
  }
  return {
    leftTapeSha256, rightTapeSha256, renameMapSha256, localStorageSha256,
    ignoreTarget, traceSounds, traceLocal, expect, refresh, jitter,
    simulationValues, simulationZone, otherFlags,
  }
}

export function buildObserveBaseKey (input: ObserveKeyInput): JsonObject {
  const {env} = input
  return {
    version: CHECKPOINT_VERSION,
    kind: 'observe',
    env: {scriptsSha256: env.scriptsSha256, toolkit: env.toolkit, browser: env.browser, node: env.node, host: env.host},
    lane: input.lane,
    zone: input.zone,
    hostZone: input.hostZone,
    tape: input.tape,
    left: input.left,
    right: input.right,
    aSha256: input.aSha256,
    bSha256: input.bSha256,
    flags: input.flags,
    requiredExpect: input.requiredExpect,
    maxDifferences: input.maxDifferences,
    ignorePattern: input.ignorePattern,
    ignoreKinds: [...new Set(input.ignoreKinds)].sort(),
    targetGroups: input.targetGroups,
    snapshot: input.snapshot,
    gateClass: input.gateClass,
    designed: input.designed ?? null,
    waterPolicy: input.waterPolicy ?? null,
    zonePolicySha256: input.zonePolicySha256,
    hostPolicySha256: input.hostPolicySha256,
  }
}

export function observeKeyForTraces (baseKey: JsonObject, tracesMode: TracesMode) {
  const key = {...baseKey, tracesMode}
  return {tracesMode, key, keyHash: sha256(canonicalJson(key))}
}

export function observeKeyCandidates (baseKey: JsonObject, needed: TracesMode) {
  return TRACES_ORDER[needed].map(mode => observeKeyForTraces(baseKey, mode))
}

export function buildL5CountKey (input: L5CountKeyInput) {
  const {env} = input
  const key: JsonObject = {
    version: CHECKPOINT_VERSION,
    kind: 'l5-count',
    env: {scriptsSha256: env.scriptsSha256, toolkit: env.toolkit, node: env.node, host: env.host},
    zone: input.zone,
    id: input.id,
    tape: input.tape,
    aSha256: input.aSha256,
    bSha256: input.bSha256,
    leftTapeSha256: input.leftTapeSha256,
    rightTapeSha256: input.rightTapeSha256,
    renameMapSha256: input.renameMapSha256,
    track: input.track,
    window: input.window,
    zonePolicySha256: input.zonePolicySha256,
  }
  return {key, keyHash: sha256(canonicalJson(key))}
}

export function buildL9CountKey (input: L9CountKeyInput) {
  const {env} = input
  const key: JsonObject = {
    version: CHECKPOINT_VERSION,
    kind: 'l9-count',
    env: {scriptsSha256: env.scriptsSha256, toolkit: env.toolkit, node: env.node, host: env.host},
    zone: input.zone,
    hostZone: input.hostZone,
    id: input.id,
    tape: input.tape,
    left: input.left,
    right: input.right,
    aSha256: input.aSha256,
    bSha256: input.bSha256,
    leftTapeSha256: input.leftTapeSha256,
    rightTapeSha256: input.rightTapeSha256,
    renameMapSha256: input.renameMapSha256,
    window: input.window,
    throughWindow: input.throughWindow,
    zonePolicySha256: input.zonePolicySha256,
    hostPolicySha256: input.hostPolicySha256,
  }
  return {key, keyHash: sha256(canonicalJson(key))}
}

export function buildL9SizeKey (input: L9SizeKeyInput) {
  const {env} = input
  const key: JsonObject = {
    version: CHECKPOINT_VERSION,
    kind: 'l9-size',
    env: {scriptsSha256: env.scriptsSha256, toolkit: env.toolkit, node: env.node, host: env.host},
    zone: input.zone,
    id: input.id,
    aSha256: input.aSha256,
    bSha256: input.bSha256,
  }
  return {key, keyHash: sha256(canonicalJson(key))}
}

export async function writeFileAtomic (destination: string, data: string | Uint8Array): Promise<void> {
  await mkdir(dirname(destination), {recursive: true})
  const tmp = destination + '.' + process.pid + '.' + randomBytes(6).toString('hex') + '.tmp'
  try {
    await writeFile(tmp, data)
    await rename(tmp, destination)
  } catch (error) {
    await rm(tmp, {force: true}).catch(() => {})
    throw error
  }
}

// validate observe output structure, archive digests, terminal ticks & trace completeness (mirrors gate.mjs readOutput)
function observePayloadValid (
  data: any,
  digests: [string, string],
  neededTracesMode: TracesMode,
  expectedBrowser: BrowserRendererIdentity,
): boolean {
  if (!data || typeof data !== 'object' || data.version !== OBSERVE_OUT_VERSION) return false
  const summary = data.summary
  if (!summary || typeof summary.identical !== 'boolean') return false
  if (observedDigestProblem(summary, digests)) return false
  const browser = summary.identity?.browser
  if (browser?.version !== undefined && browser.version !== expectedBrowser.version) return false
  if (browser?.channel !== undefined && browser.channel !== (expectedBrowser.channel ?? 'chromium')) return false
  const renderer = summary.identity?.renderer
  if (renderer !== undefined && !sameRendererFingerprint(renderer, rendererFingerprintOf(expectedBrowser))) return false
  const {ticks, runs, terminalReference} = summary
  if (!Number.isSafeInteger(ticks) || ticks < 1 || !Array.isArray(runs) || runs.length !== 2) return false
  const [a, b] = runs
  if (!Number.isSafeInteger(a?.lastTick) || a.lastTick < ticks || !Number.isSafeInteger(b?.lastTick) || b.lastTick < ticks) {
    return false
  }
  if (a.lastTick !== b.lastTick || terminalReference) {
    if (a.clock !== 'tick' || a.refresh !== 50 || b.clock !== 'real' || b.ticksPerStep !== 1 ||
        a.lastTick !== ticks + 1 || b.lastTick !== ticks || terminalReference?.tick !== a.lastTick ||
        terminalReference.row?.t !== a.lastTick) return false
  }
  if (neededTracesMode !== 'none') {
    const trace = data.traces?.[0]
    if (!trace?.initial?.vars || !Array.isArray(trace.ticks) || !trace.ticks.length) return false
    if (!(trace.ticks.at(-1)?.t >= ticks)) return false
  }
  return true
}

type TickWindow = {from: number; to: number}

const isPlainObject = (value: unknown): value is Record<string, any> =>
  Boolean(value && typeof value === 'object' && !Array.isArray(value))

function parseExpectedWindow (spec: unknown): {ok: true; window: TickWindow | null} | {ok: false} {
  if (spec === null || spec === undefined) return {ok: true, window: null}
  if (typeof spec !== 'string') return {ok: false}
  const match = /^(\d+)\.\.(\d+)$/.exec(spec)
  if (!match) return {ok: false}
  const from = Number(match[1]), to = Number(match[2])
  if (!Number.isSafeInteger(from) || !Number.isSafeInteger(to) || from < 1 || to < from) return {ok: false}
  return {ok: true, window: {from, to}}
}

function parseExpectedTrackKeys (spec: unknown): string[] | null {
  if (typeof spec !== 'string') return null
  const keys = [...new Set(spec.split(',').map(name => name.trim()).filter(Boolean))]
  return keys.length ? keys : null
}

function validBlocksPerStepStats (stats: unknown): boolean {
  if (!isPlainObject(stats)) return false
  return typeof stats.mean === 'number' && Number.isFinite(stats.mean) &&
    typeof stats.p95 === 'number' && Number.isFinite(stats.p95)
}

function validTrackRows (rows: unknown): boolean {
  if (!Array.isArray(rows) || !rows.length) return false
  return rows.every(row =>
    Array.isArray(row) && row.length === 3 &&
    Number.isSafeInteger(row[0]) && Number.isSafeInteger(row[1]) && row[0] <= row[1],
  )
}

// validate one count-blocks record's protocol & window/whole-run stats without falling back across modes
function countSideStatsProblem (
  record: unknown,
  side: string,
  expectedWindow: TickWindow | null,
  throughWindow: boolean,
): string | null {
  if (!isPlainObject(record)) return side + ' record is not an object'
  const protocol = record.protocol
  if (!isPlainObject(protocol)) return side + ' missing protocol'
  if (!Number.isSafeInteger(protocol.ticks) || protocol.ticks < 1) return side + ' protocol.ticks invalid'
  if (expectedWindow) {
    const pWin = protocol.window
    if (!isPlainObject(pWin) || pWin.from !== expectedWindow.from || pWin.to !== expectedWindow.to) {
      return side + ' protocol.window does not match ' + expectedWindow.from + '..' + expectedWindow.to
    }
    if (throughWindow ? protocol.ticks !== expectedWindow.to : protocol.ticks < expectedWindow.to) {
      return side + ' protocol.ticks ' + protocol.ticks + ' disagrees w/ window ' + expectedWindow.from + '..' + expectedWindow.to
    }
    const win = record.window
    if (!isPlainObject(win) || win.from !== expectedWindow.from || win.to !== expectedWindow.to) {
      return side + ' window stats missing or endpoints disagree w/ ' + expectedWindow.from + '..' + expectedWindow.to
    }
    if (!Number.isSafeInteger(win.steps) || win.steps < 1) return side + ' window.steps invalid'
    if (!validBlocksPerStepStats(win.blocksPerStep)) return side + ' window.blocksPerStep invalid'
    return null
  }
  if (protocol.window !== undefined && protocol.window !== null) return side + ' unexpected protocol.window'
  if (record.window !== undefined && record.window !== null) return side + ' unexpected window stats'
  if (!validBlocksPerStepStats(record.blocksPerStep)) return side + ' blocksPerStep invalid'
  return null
}

// validate both sides of an l5 count checkpoint: digests, exact tracked keys, track equality & window stats
export function l5CountPayloadProblem (
  payload: unknown,
  expected: {key: JsonObject; aSha256: string; bSha256: string},
): string | null {
  if (!isPlainObject(payload)) return 'payload is not an object'
  const {a, b} = payload
  if (!isPlainObject(a) || !isPlainObject(b)) return 'missing a/b count records'
  if (a.archiveSha256 !== expected.aSha256 || b.archiveSha256 !== expected.bSha256) return 'archive sha mismatch'
  if (!isPlainObject(a.state) || !isPlainObject(b.state)) return 'missing state'
  const parsedWindow = parseExpectedWindow(expected.key.window)
  if (!parsedWindow.ok) return 'invalid expected window ' + String(expected.key.window)
  const statsProblem = countSideStatsProblem(a, 'a', parsedWindow.window, false) ??
    countSideStatsProblem(b, 'b', parsedWindow.window, false)
  if (statsProblem) return statsProblem
  const expectedTracks = parseExpectedTrackKeys(expected.key.track)
  if (!expectedTracks) return 'invalid expected track keys'
  if (!isPlainObject(a.track) || !isPlainObject(b.track)) return 'missing track maps'
  const aKeys = Object.keys(a.track), bKeys = Object.keys(b.track)
  if (aKeys.length !== expectedTracks.length || bKeys.length !== expectedTracks.length) {
    return 'track keys do not match expected set'
  }
  for (const name of expectedTracks) {
    if (!Object.hasOwn(a.track, name) || !Object.hasOwn(b.track, name)) return 'missing tracked variable ' + name
    if (!validTrackRows(a.track[name]) || !validTrackRows(b.track[name])) return 'invalid track rows for ' + name
    if (JSON.stringify(a.track[name]) !== JSON.stringify(b.track[name])) return 'track mismatch on ' + name
  }
  return null
}

// validate both sides of an l9 count checkpoint: digests, protocol/window endpoints & stats
export function l9CountPayloadProblem (
  payload: unknown,
  expected: {key: JsonObject; aSha256: string; bSha256: string},
): string | null {
  if (!isPlainObject(payload)) return 'payload is not an object'
  const {a, b} = payload
  if (!isPlainObject(a) || !isPlainObject(b)) return 'missing a/b count records'
  if (a.archiveSha256 !== expected.aSha256 || b.archiveSha256 !== expected.bSha256) return 'archive sha mismatch'
  const parsedWindow = parseExpectedWindow(expected.key.window)
  if (!parsedWindow.ok) return 'invalid expected window ' + String(expected.key.window)
  const throughWindow = Boolean(expected.key.throughWindow)
  if (throughWindow && !parsedWindow.window) return 'throughWindow requires a window'
  return countSideStatsProblem(a, 'a', parsedWindow.window, throughWindow) ??
    countSideStatsProblem(b, 'b', parsedWindow.window, throughWindow)
}

function validSizeTotals (record: any): boolean {
  if (!record || typeof record !== 'object') return false
  return SIZE_KEYS.every(key => typeof record[key] === 'number' && Number.isFinite(record[key]))
}

export class ArchiveTamperError extends Error {
  constructor (message: string) {
    super(message)
    this.name = 'ArchiveTamperError'
  }
}

export function createCheckpointStore (options: {
  dir: string
  resume: boolean
  label: string
  env: GateEnvironmentIdentity
  keepFailures?: boolean
}) {
  if (!options.dir || !isAbsolute(options.dir)) {
    throw new Error('MSIS3_CHECKPOINT_DIR must be an absolute path, got ' + JSON.stringify(options.dir))
  }
  const {dir, resume, label, env} = options
  const verified = new Map<string, {sha256: string; size: number; mtimeMs: number; ino: number}>()

  const relPayload = (keyHash: string) => join('entries', keyHash.slice(0, 2), keyHash + '.payload.json.gz')
  const receiptPath = (keyHash: string) => join(dir, 'entries', keyHash.slice(0, 2), keyHash + '.receipt.json')

  // re-stat & re-hash on-disk archives whenever unseen or metadata moved; throws ArchiveTamperError on drift
  async function revalidateArchive (archive: SelectedArchive): Promise<void> {
    let info
    try { info = await stat(archive.path) } catch (error: any) {
      throw new ArchiveTamperError('Selected archive unreadable: ' + archive.path + ' (' + error.message + ')')
    }
    const cached = verified.get(archive.path)
    if (cached && cached.sha256 === archive.sha256 && cached.size === info.size && cached.mtimeMs === info.mtimeMs && cached.ino === info.ino) {
      return
    }
    const digest = sha256(await readFile(archive.path))
    if (digest !== archive.sha256) throw new ArchiveTamperError('Selected archive changed: ' + archive.path)
    verified.set(archive.path, {sha256: digest, size: info.size, mtimeMs: info.mtimeMs, ino: info.ino})
  }

  async function save (params: {
    kind: CheckpointKind
    key: JsonObject
    keyHash: string
    tracesMode: TracesMode | null
    meta: CheckpointMeta
    payload: unknown
    failed?: boolean
  }): Promise<CheckpointReceipt> {
    if (params.kind === 'observe') {
      if (!params.tracesMode || !observePayloadValid(params.payload, [params.meta.aSha256, params.meta.bSha256 ?? ''], params.tracesMode, env.browser)) {
        throw new Error('Invalid observe checkpoint payload')
      }
    } else if (params.kind === 'l5-count') {
      const problem = l5CountPayloadProblem(params.payload, {
        key: params.key,
        aSha256: params.meta.aSha256,
        bSha256: params.meta.bSha256 ?? '',
      })
      if (problem) throw new Error('Invalid l5-count checkpoint payload: ' + problem)
    } else if (params.kind === 'l9-count') {
      const problem = l9CountPayloadProblem(params.payload, {
        key: params.key,
        aSha256: params.meta.aSha256,
        bSha256: params.meta.bSha256 ?? '',
      })
      if (problem) throw new Error('Invalid l9-count checkpoint payload: ' + problem)
    } else if (params.kind === 'l9-size') {
      const sizePayload = isPlainObject(params.payload) ? params.payload : null
      if (!sizePayload || !validSizeTotals(sizePayload.a) || (params.meta.bSha256 && !validSizeTotals(sizePayload.b))) {
        throw new Error('Invalid l9-size checkpoint payload')
      }
    }
    const rawText = JSON.stringify(params.payload) + '\n'
    const rawBytes = Buffer.from(rawText, 'utf8')
    const gzipBytes = gzipSync(rawBytes)
    const file = relPayload(params.keyHash)
    // * write payload first, receipt second so a crash never publishes a dangling receipt
    await writeFileAtomic(join(dir, file), gzipBytes)
    const receipt: CheckpointReceipt = {
      version: CHECKPOINT_VERSION,
      kind: params.kind,
      status: params.failed ? 'failed' : 'passed',
      keyHash: params.keyHash,
      createdAt: new Date().toISOString(),
      label,
      name: params.meta.name,
      stem: params.meta.stem,
      lane: params.meta.lane,
      zone: params.meta.zone,
      tape: params.meta.tape,
      tracesMode: params.tracesMode,
      archives: {
        left: params.meta.left,
        right: params.meta.right,
        aSha256: params.meta.aSha256,
        bSha256: params.meta.bSha256,
      },
      payload: {
        file,
        encoding: 'gzip',
        rawSha256: sha256(rawBytes),
        gzipSha256: sha256(gzipBytes),
        rawBytes: rawBytes.length,
        gzipBytes: gzipBytes.length,
      },
      key: params.key,
    }
    await writeFileAtomic(receiptPath(params.keyHash), JSON.stringify(receipt, null, 2) + '\n')
    return receipt
  }

  async function readVerified (expected: {
    kind: CheckpointKind
    key: JsonObject
    keyHash: string
    aSha256: string
    bSha256: string | null
    tracesMode: TracesMode | null
  }): Promise<{receipt: CheckpointReceipt; payload: any} | null> {
    let receipt: CheckpointReceipt
    try { receipt = JSON.parse(await readFile(receiptPath(expected.keyHash), 'utf8')) } catch { return null }
    if (receipt?.version !== CHECKPOINT_VERSION || receipt.kind !== expected.kind) return null
    if (receipt.status !== 'passed' && !(expected.kind === 'observe' && options.keepFailures && receipt.status === 'failed')) return null
    if (receipt.keyHash !== expected.keyHash || receipt.tracesMode !== expected.tracesMode) return null
    if (receipt.archives?.aSha256 !== expected.aSha256 || receipt.archives?.bSha256 !== expected.bSha256) return null
    if (canonicalJson(receipt.key) !== canonicalJson(expected.key)) return null
    const expectedFile = relPayload(expected.keyHash)
    if (receipt.payload?.file !== expectedFile || receipt.payload?.encoding !== 'gzip') return null
    let gzipBytes: Buffer, rawBytes: Buffer, payload: any
    try {
      gzipBytes = await readFile(join(dir, expectedFile))
      if (sha256(gzipBytes) !== receipt.payload.gzipSha256 || gzipBytes.length !== receipt.payload.gzipBytes) return null
      rawBytes = gunzipSync(gzipBytes)
      if (sha256(rawBytes) !== receipt.payload.rawSha256 || rawBytes.length !== receipt.payload.rawBytes) return null
      payload = JSON.parse(rawBytes.toString('utf8'))
    } catch { return null }
    return {receipt, payload}
  }

  async function loadObserve (params: {
    baseKey: JsonObject
    neededTracesMode: TracesMode
    a: SelectedArchive
    b: SelectedArchive
    stem: string
    runDir: string
    validatePayload: (data: any) => boolean
  }): Promise<{data: any; receipt: CheckpointReceipt} | null> {
    if (!resume) return null
    await revalidateArchive(params.a)
    await revalidateArchive(params.b)
    for (const candidate of observeKeyCandidates(params.baseKey, params.neededTracesMode)) {
      const hit = await readVerified({
        kind: 'observe',
        key: candidate.key,
        keyHash: candidate.keyHash,
        aSha256: params.a.sha256,
        bSha256: params.b.sha256,
        tracesMode: candidate.tracesMode,
      })
      if (!hit) continue
      const data = hit.payload
      if (!observePayloadValid(data, [params.a.sha256, params.b.sha256], params.neededTracesMode, env.browser)) continue
      if (!params.validatePayload(data)) continue
      // rewrite archive paths to this run's verified picks so reach-check never reads a deleted checkout path
      const restored = {
        ...data,
        summary: {
          ...data.summary,
          runs: [
            {...data.summary.runs[0], path: params.a.path},
            {...data.summary.runs[1], path: params.b.path},
          ],
        },
      }
      if (params.neededTracesMode === 'none') delete restored.traces
      await writeFileAtomic(join(params.runDir, params.stem + '.json'), JSON.stringify(restored) + '\n')
      return {data: restored, receipt: hit.receipt}
    }
    return null
  }

  async function saveObserve (params: {
    baseKey: JsonObject
    tracesMode: TracesMode
    meta: CheckpointMeta
    payload: any
    failed?: boolean
  }): Promise<CheckpointReceipt> {
    const {key, keyHash} = observeKeyForTraces(params.baseKey, params.tracesMode)
    return save({kind: 'observe', key, keyHash, tracesMode: params.tracesMode, meta: params.meta, payload: params.payload, failed: params.failed})
  }

  async function loadL5Count (params: {
    key: JsonObject
    keyHash: string
    a: SelectedArchive
    b: SelectedArchive
    stemPrefix: string
    runDir: string
    needsWindowStats?: boolean
  }): Promise<{a: any; b: any; receipt: CheckpointReceipt} | null> {
    if (!resume) return null
    await revalidateArchive(params.a)
    await revalidateArchive(params.b)
    const hit = await readVerified({
      kind: 'l5-count',
      key: params.key,
      keyHash: params.keyHash,
      aSha256: params.a.sha256,
      bSha256: params.b.sha256,
      tracesMode: null,
    })
    if (!hit) return null
    if (l5CountPayloadProblem(hit.payload, {key: params.key, aSha256: params.a.sha256, bSha256: params.b.sha256})) return null
    const {a, b} = hit.payload
    const restoredA = {...a, archive: params.a.path}
    const restoredB = {...b, archive: params.b.path}
    await writeFileAtomic(join(params.runDir, params.stemPrefix + '-new.json'), JSON.stringify(restoredA, null, 2) + '\n')
    await writeFileAtomic(join(params.runDir, params.stemPrefix + '-pre.json'), JSON.stringify(restoredB, null, 2) + '\n')
    return {a: restoredA, b: restoredB, receipt: hit.receipt}
  }

  async function loadL9Count (params: {
    key: JsonObject
    keyHash: string
    a: SelectedArchive
    b: SelectedArchive
    leftStem: string
    rightStem: string
    runDir: string
  }): Promise<{a: any; b: any; receipt: CheckpointReceipt} | null> {
    if (!resume) return null
    await revalidateArchive(params.a)
    await revalidateArchive(params.b)
    const hit = await readVerified({
      kind: 'l9-count',
      key: params.key,
      keyHash: params.keyHash,
      aSha256: params.a.sha256,
      bSha256: params.b.sha256,
      tracesMode: null,
    })
    if (!hit) return null
    if (l9CountPayloadProblem(hit.payload, {key: params.key, aSha256: params.a.sha256, bSha256: params.b.sha256})) return null
    const {a, b} = hit.payload
    const restoredA = {...a, archive: params.a.path}
    const restoredB = {...b, archive: params.b.path}
    await writeFileAtomic(join(params.runDir, params.leftStem + '.json'), JSON.stringify(restoredA, null, 2) + '\n')
    if (params.rightStem !== params.leftStem) {
      await writeFileAtomic(join(params.runDir, params.rightStem + '.json'), JSON.stringify(restoredB, null, 2) + '\n')
    }
    return {a: restoredA, b: restoredB, receipt: hit.receipt}
  }

  async function loadL9Size (params: {
    key: JsonObject
    keyHash: string
    a: SelectedArchive
    b: SelectedArchive | null
  }): Promise<{a: any; b: any; receipt: CheckpointReceipt} | null> {
    if (!resume) return null
    await revalidateArchive(params.a)
    if (params.b) await revalidateArchive(params.b)
    const hit = await readVerified({
      kind: 'l9-size',
      key: params.key,
      keyHash: params.keyHash,
      aSha256: params.a.sha256,
      bSha256: params.b?.sha256 ?? null,
      tracesMode: null,
    })
    if (!hit) return null
    const {a, b} = hit.payload ?? {}
    if (!validSizeTotals(a)) return null
    if (params.b && !validSizeTotals(b)) return null
    return {a, b: params.b ? b : null, receipt: hit.receipt}
  }

  return {
    dir,
    resume,
    env,
    revalidateArchive,
    save,
    saveObserve,
    loadObserve,
    loadL5Count,
    loadL9Count,
    loadL9Size,
  }
}
