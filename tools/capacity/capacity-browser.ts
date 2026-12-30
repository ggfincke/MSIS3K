// tools/capacity/capacity-browser.ts
// browser-side hfr benchmark harness bundled for playwright: display probe, cold/warm load, isolated scene reset & frame timing

import {
  PACER_MIN_HZ,
  PACER_MAX_HZ,
  SYNTHETIC_MAX_HZ,
  computeDisplayProbeMetrics,
  createCapacityDisplay,
  navigateVmScene,
  observeSimulation,
  skStages,
  simulationProgress,
  simulationZone,
  stageFields,
  timingStats,
  withinRateTolerance,
  type SceneNavigationRequest,
  type StartState,
} from './capacity-rates.ts'
import * as ScaffoldingNS from '@turbowarp/scaffolding'
import {EXTENSIONS, STORAGE_KEY, securityManager} from '../core/turbowarp-extensions.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import type {DisplayController} from '../../web/display.ts'
import type {DeserializeDiagnosticSample, DeserializeDiagnostics, SchedulingMode} from './capacity-types.ts'

interface LoadRequest {
  url: string
  cacheMode: RequestCache
  packagedRuntime: boolean
  width: number
  height: number
  compileAll: boolean
  loadDiagnostics?: boolean
}

type SceneRequest = SceneNavigationRequest

interface RateRequest {
  targetHz: number
  effectiveHz: number
  schedulingMode: SchedulingMode
  scene: 'play' | 'title'
  resolution: number
  warmupMs: number
  sampleMs: number
  holdKey: string | null
}

interface TargetSnapshot {
  target: any
  isStage: boolean
  layerOrder: number
  x: number
  y: number
  direction: number
  size: number
  visible: boolean
  currentCostume: number
  rotationStyle: string
  volume: number
  effects: Record<string, number>
  scalars: Array<{variable: any; value: unknown}>
  lists: Array<{variable: any; value: unknown[]}>
}

interface InitialVmSnapshot {
  zoneCount: number
  zones: (string | undefined)[]
  targets: TargetSnapshot[]
}

type LoadStageName = 'fetch' | 'unzip-parse' | 'deserialize' | 'install' | 'snapshot' | 'compile-all'

interface LoadProgressEvent {
  stage: LoadStageName
  status: 'start' | 'progress' | 'done'
  elapsedMs: number
  stageMs?: number
  detail?: string
  bytes?: number
  targets?: number
  expectedTargets?: number
  expectedCostumes?: number
  expectedSounds?: number
  assetRequestsStarted?: number
  assetRequestsCompleted?: number
  assetRequestsFailed?: number
  assetsCreated?: number
  bitmapSkins?: number
  svgSkins?: number
  soundsStarted?: number
  soundsDecoded?: number
  zipLookups?: number
  zipRegexFallbacks?: number
  zipReadsStarted?: number
  zipReadsCompleted?: number
  zipReadBytes?: number
  imageDecodesStarted?: number
  imageDecodesCompleted?: number
  imageDecodesFailed?: number
  imageDecodeMs?: number
  maxImageDecodeMs?: number
  milestonesMs?: DeserializeDiagnostics['milestonesMs']
  targetsInstalled?: number
  extensionsLoading?: number
  extensionsLoaded?: number
  currentExtension?: string
  resolution1Encodes?: number
  resolution1EncodeMs?: number
  zoneCount?: number
  blocksScanned?: number
  scalars?: number
  writableLists?: number
  writableListItems?: number
  pcmBytes?: number
  soundPlayers?: number
  encodedResidentBytes?: number
  scripts?: number
  totalScripts?: number
  functions?: number
  totalChars?: number
  largestChars?: number
  largestName?: string | null
  errors?: number
  target?: string
  slowestScriptMs?: number
  slowestTarget?: string | null
  yields?: number
  yieldMs?: number
  jsHeapUsedBytes?: number
  jsHeapTotalBytes?: number
  jsHeapLimitBytes?: number
}

function createLoadCounters() {
  return {
    expectedTargets: 0,
    expectedCostumes: 0,
    expectedSounds: 0,
    assetRequestsStarted: 0,
    assetRequestsCompleted: 0,
    assetRequestsFailed: 0,
    assetsCreated: 0,
    bitmapSkins: 0,
    svgSkins: 0,
    soundsStarted: 0,
    soundsDecoded: 0,
    zipLookups: 0,
    zipRegexFallbacks: 0,
    zipReadsStarted: 0,
    zipReadsCompleted: 0,
    zipReadBytes: 0,
    imageDecodesStarted: 0,
    imageDecodesCompleted: 0,
    imageDecodesFailed: 0,
    imageDecodeMs: 0,
    maxImageDecodeMs: 0,
    targetsInstalled: 0,
    extensionsLoading: 0,
    extensionsLoaded: 0,
    currentExtension: '',
  }
}

type LoadCounters = ReturnType<typeof createLoadCounters>

interface SnapshotCaptureResult {
  snapshot: InitialVmSnapshot
  blocksScanned: number
  scalars: number
  writableLists: number
  writableListItems: number
  yields: number
  yieldMs: number
}

const LOAD_PROGRESS_INTERVAL_MS = 2_000
const MAX_STAGE_PROGRESS_EVENTS = 256
const MAX_DESERIALIZE_DIAG_SAMPLES = 16
const COMPILE_TARGET_PROGRESS_MIN_MS = 1_000
const COMPILE_YIELD_INTERVAL_MS = 250
const SNAPSHOT_YIELD_INTERVAL_MS = 250
const SNAPSHOT_BLOCK_CHECK_MASK = 16_383
const ZONE_START = ':s3k_zone_start'
const CLOCK_START = ':s3k_clock_start'
const POSITIVE_INT_TEXT = /^[1-9]\d*$/
const LITERAL_FIELD_BY_OPCODE: Record<string, string> = {
  text: 'TEXT',
  math_number: 'NUM',
  math_positive_number: 'NUM',
  math_whole_number: 'NUM',
  math_integer: 'NUM',
  math_angle: 'NUM',
}

const LIST_WRITES = new Set([
  'data_addtolist',
  'data_deleteoflist',
  'data_deletealloflist',
  'data_insertatlist',
  'data_replaceitemoflist',
])

const now = () => performance.now()
const round2 = (value: number) => Math.round(value * 100) / 100
const round3 = (value: number) => Math.round(value * 1000) / 1000

// track turboWarp compiler `new Function` emissions & resolution-1 bitmap re-encodes
const compiled = {count: 0, chars: 0, maxChars: 0, maxSource: ''}
let trackingCompile = false
const OrigFunction = globalThis.Function
globalThis.Function = new Proxy(OrigFunction, {
  construct(target, parts) {
    if (trackingCompile) {
      const source = String(parts[parts.length - 1] ?? '')
      compiled.count++
      compiled.chars += source.length
      if (source.length > compiled.maxChars) {
        compiled.maxChars = source.length
        compiled.maxSource = source
      }
    }
    return Reflect.construct(target, parts)
  },
})

const encodes = {count: 0, ms: 0}
let onCanvasEncode: (() => void) | null = null
const origToDataURL = HTMLCanvasElement.prototype.toDataURL
HTMLCanvasElement.prototype.toDataURL = function (...parts: Parameters<typeof origToDataURL>) {
  const start = now()
  const url = origToDataURL.apply(this, parts)
  encodes.ms += now() - start
  encodes.count++
  if (onCanvasEncode && (encodes.count & 63) === 0) onCanvasEncode()
  return url
}

let activeScaffold: any = null
let checkRenderer: () => void = () => { throw new Error('No renderer loaded') }
let activeDisplay: DisplayController | null = null
let initialSnapshot: InitialVmSnapshot | null = null
let yieldChannel: MessageChannel | null = null
let yieldQueue: Array<() => void> = []

function readBrowserHeap(): {jsHeapUsedBytes?: number; jsHeapTotalBytes?: number; jsHeapLimitBytes?: number} {
  const mem = (performance as any).memory
  if (!mem || typeof mem.usedJSHeapSize !== 'number') return {}
  return {
    jsHeapUsedBytes: mem.usedJSHeapSize,
    jsHeapTotalBytes: typeof mem.totalJSHeapSize === 'number' ? mem.totalJSHeapSize : undefined,
    jsHeapLimitBytes: typeof mem.jsHeapSizeLimit === 'number' ? mem.jsHeapSizeLimit : undefined,
  }
}

function emitLoadProgress(event: LoadProgressEvent): void {
  const sink = (window as any).__capacityProgress
  if (typeof sink === 'function') {
    try {
      Promise.resolve(sink(event)).catch(() => {})
    } catch {}
  }
}

// build shared load counter subsets for progress events, stage completions & deserialize diagnostics
function snapshotExpectedCounters(counters: LoadCounters) {
  return {
    expectedTargets: counters.expectedTargets || undefined,
    expectedCostumes: counters.expectedCostumes || undefined,
    expectedSounds: counters.expectedSounds || undefined,
  }
}

function snapshotMediaCounters(counters: LoadCounters) {
  return {
    assetsCreated: counters.assetsCreated,
    bitmapSkins: counters.bitmapSkins,
    svgSkins: counters.svgSkins,
    soundsStarted: counters.soundsStarted,
    soundsDecoded: counters.soundsDecoded,
  }
}

function snapshotDiagnosticCounters(counters: LoadCounters) {
  return {
    assetRequestsFailed: counters.assetRequestsFailed,
    zipLookups: counters.zipLookups,
    zipRegexFallbacks: counters.zipRegexFallbacks,
    zipReadsStarted: counters.zipReadsStarted,
    zipReadsCompleted: counters.zipReadsCompleted,
    zipReadBytes: counters.zipReadBytes,
    imageDecodesStarted: counters.imageDecodesStarted,
    imageDecodesCompleted: counters.imageDecodesCompleted,
    imageDecodesFailed: counters.imageDecodesFailed,
    imageDecodeMs: Math.round(counters.imageDecodeMs),
    maxImageDecodeMs: Math.round(counters.maxImageDecodeMs),
  }
}

function snapshotInstallCounters(counters: LoadCounters, includeCurrentExtension = false) {
  return {
    targetsInstalled: counters.targetsInstalled,
    extensionsLoading: counters.extensionsLoading,
    extensionsLoaded: counters.extensionsLoaded,
    ...(includeCurrentExtension ? {currentExtension: counters.currentExtension || undefined} : {}),
  }
}

function snapshotLoadCounters(
  counters: LoadCounters,
  options: {
    includeDiagnostics: boolean
    milestonesMs: DeserializeDiagnostics['milestonesMs']
    includeInstall?: boolean
  },
) {
  return {
    ...snapshotExpectedCounters(counters),
    assetRequestsStarted: counters.assetRequestsStarted,
    assetRequestsCompleted: counters.assetRequestsCompleted,
    ...(options.includeDiagnostics ? snapshotDiagnosticCounters(counters) : {}),
    milestonesMs: options.milestonesMs,
    ...snapshotMediaCounters(counters),
    ...(options.includeInstall ? snapshotInstallCounters(counters, true) : {}),
    resolution1Encodes: encodes.count,
    resolution1EncodeMs: Math.round(encodes.ms),
  }
}

// yield one macrotask without 4ms/1s timer clamping so cdp, ipc and teardown stay responsive during long load stages
function yieldMacrotask(): Promise<void> {
  if (typeof MessageChannel !== 'function') {
    return new Promise(resolve => setTimeout(resolve, 0))
  }
  if (!yieldChannel) {
    yieldChannel = new MessageChannel()
    yieldChannel.port1.onmessage = () => {
      const callbacks = yieldQueue
      yieldQueue = []
      for (const resolve of callbacks) resolve()
    }
  }
  return new Promise(resolve => {
    yieldQueue.push(resolve)
    yieldChannel!.port2.postMessage(null)
  })
}

// temporarily wrap an object method and restore its exact own-vs-prototype state on cleanup
function patchMethod(
  target: any,
  key: string,
  wrap: (orig: (...args: any[]) => any) => (...args: any[]) => any,
): () => void {
  if (!target || typeof target[key] !== 'function') return () => {}
  const hadOwn = Object.prototype.hasOwnProperty.call(target, key)
  const orig = target[key]
  const wrapped = wrap(orig)
  target[key] = wrapped
  return () => {
    if (target[key] !== wrapped) return
    if (hadOwn) target[key] = orig
    else delete target[key]
  }
}

function readGlRenderer(gl: WebGLRenderingContext | WebGL2RenderingContext | null): string | null {
  if (!gl || gl.isContextLost()) return null
  const info = gl.getExtension('WEBGL_debug_renderer_info')
  if (info) return String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL))
  return null
}

// measure browser requestAnimationFrame cadence using elapsed span while retaining interval distribution
async function probeDisplay(durationMs = 750) {
  const timestamps: number[] = []
  let visible = true
  await new Promise<void>(resolve => {
    let start = 0
    const tick = (ts: number) => {
      if (document.hidden || !document.hasFocus()) visible = false
      if (start === 0) start = ts
      if (timestamps.length === 0 || ts > timestamps[timestamps.length - 1]) {
        timestamps.push(ts)
      }
      if (ts - start >= durationMs && timestamps.length >= 13) {
        resolve()
        return
      }
      if (ts - start >= durationMs * 2) {
        resolve()
        return
      }
      requestAnimationFrame(tick)
    }
    requestAnimationFrame(tick)
  })
  const probe = computeDisplayProbeMetrics(timestamps)
  return {
    visible, timestamps,
    measuredDisplayHz: probe.measuredDisplayHz,
    displayProbeSpanMs: probe.elapsedSpanMs,
    displayProbeMeanMs: probe.stats.samples > 0 ? probe.stats.meanMs : null,
    displayProbeSamples: probe.stats.samples,
    displayProbeP50Ms: probe.stats.samples > 0 ? probe.stats.p50Ms : null,
    displayProbeP95Ms: probe.stats.samples > 0 ? probe.stats.p95Ms : null,
    screenWidth: window.screen.width,
    screenHeight: window.screen.height,
    devicePixelRatio: window.devicePixelRatio || 1,
  }
}

interface StageZoneContext {
  isMulti: boolean
  zoneIndexVarId: string | null
  variables: Record<string, any>
}

type ZoneDispatch = StageZoneContext & {locals: Record<string, any>}

interface SimulationReceiver {
  name: string
  entries: number
  prefix?: string
  clockPrefix?: string
  position?: number
}

interface ZoneGuard {
  position: number
  prefix: string
}

function isPlainRecord(value: unknown): value is Record<string, any> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function ownBlock(blocks: Record<string, any>, id: unknown): Record<string, any> | null {
  if (typeof id !== 'string' || !id || !Object.prototype.hasOwnProperty.call(blocks, id)) return null
  const block = blocks[id]
  if (!isPlainRecord(block)) return null
  if (block.id !== undefined && block.id !== id) return null
  return block
}

function inputBlockId(block: Record<string, any>, name: string): string | null {
  if (!isPlainRecord(block.inputs) || !Object.prototype.hasOwnProperty.call(block.inputs, name)) return null
  const slot = block.inputs[name]
  if (!isPlainRecord(slot) || typeof slot.block !== 'string' || !slot.block) return null
  return slot.block
}

function fieldObject(block: Record<string, any>, name: string): Record<string, any> | null {
  if (!isPlainRecord(block.fields) || !Object.prototype.hasOwnProperty.call(block.fields, name)) return null
  const field = block.fields[name]
  return isPlainRecord(field) ? field : null
}

function hasNoInputs(block: Record<string, any>): boolean {
  return block.inputs === undefined || (isPlainRecord(block.inputs) && Object.keys(block.inputs).length === 0)
}

function hasNoFields(block: Record<string, any>): boolean {
  return block.fields === undefined || (isPlainRecord(block.fields) && Object.keys(block.fields).length === 0)
}

interface TargetDispatchScan {
  entryIds: string[]
  flagIds: string[]
  prefix?: string
  clockPrefix?: string
  badBroadcastHat: boolean
}

function hasSingleField(block: Record<string, any>, name: string): Record<string, any> | null {
  if (!isPlainRecord(block.fields) || Object.keys(block.fields).length !== 1) return null
  return fieldObject(block, name)
}

function isTopHat(block: Record<string, any>): boolean {
  return (
    block.topLevel === true &&
    (block.shadow === undefined || block.shadow === false) &&
    block.parent == null &&
    hasNoInputs(block)
  )
}

// compact-project-json drops false topLevel, so deserialized child blocks have false or undefined topLevel
function isChildBlock(block: Record<string, any>, parentId: string, allowShadow = false): boolean {
  if (block.parent !== parentId) return false
  if (block.topLevel !== undefined && block.topLevel !== false) return false
  if (block.shadow !== undefined && typeof block.shadow !== 'boolean') return false
  return allowShadow ? true : block.shadow !== true
}

// resolve stage s3k_zone_index and broadcast declarations once so guards bind to the live stage scalar
function readStageZoneContext(vm: any): StageZoneContext {
  const stage = vm.runtime.getTargetForStage()
  const variables: Record<string, any> = isPlainRecord(stage?.variables) ? stage.variables : {}
  let zoneIndexVarId: string | null = null
  for (const key in variables) {
    if (!Object.prototype.hasOwnProperty.call(variables, key)) continue
    const variable = variables[key]
    if (!isPlainRecord(variable)) continue
    if (variable.id !== undefined && variable.id !== key) {
      throw Error('Malformed stage variable id for ' + String(variable.name ?? key))
    }
    if (variable.type === '' && variable.name === 's3k_zone_index') {
      if (zoneIndexVarId !== null) throw Error('Ambiguous stage s3k_zone_index variable')
      zoneIndexVarId = key
    }
  }
  return {isMulti: zoneIndexVarId !== null, zoneIndexVarId, variables}
}

function hasLocalZoneIndexShadow(target: any, stageZoneVarId: string): boolean {
  const locals = target?.variables
  if (!isPlainRecord(locals)) return false
  for (const key in locals) {
    if (!Object.prototype.hasOwnProperty.call(locals, key)) continue
    if (key === stageZoneVarId) return true
    const variable = locals[key]
    if (isPlainRecord(variable) &&
        (variable.id === stageZoneVarId || (variable.type === '' && variable.name === 's3k_zone_index'))) {
      return true
    }
  }
  return false
}

// a receiver matches by name. the compiler resolves a menu id on the sprite before looking on the stage
function readBroadcastField(block: Record<string, any>, stage: StageZoneContext, locals?: Record<string, any>): string | null {
  const field = hasSingleField(block, 'BROADCAST_OPTION')
  if (!field || typeof field.value !== 'string' || !field.value) return null
  if (field.variableType !== undefined && field.variableType !== 'broadcast_msg') return null
  if (field.id === undefined && !locals) return field.value
  if (typeof field.id !== 'string' || !field.id || (locals && Object.hasOwn(locals, field.id))) return null
  if (!Object.hasOwn(stage.variables, field.id)) return locals ? null : field.value
  const decl = stage.variables[field.id]
  return isPlainRecord(decl) && decl.type === 'broadcast_msg' && decl.name === field.value ? field.value : null
}

function isZoneIndexVariable(
  blocks: Record<string, any>,
  id: string,
  parentId: string,
  stageZoneVarId: string,
): boolean {
  const block = ownBlock(blocks, id)
  if (!block || block.opcode !== 'data_variable' || !isChildBlock(block, parentId) || block.next != null) return false
  if (!hasNoInputs(block)) return false
  const field = hasSingleField(block, 'VARIABLE')
  if (!field || field.value !== 's3k_zone_index') return false
  if (field.variableType !== undefined && field.variableType !== '') return false
  if (field.id !== undefined && (typeof field.id !== 'string' || field.id !== stageZoneVarId)) return false
  return true
}

// operator_equals lowers integer literals as text primitives (tag 10), while scratch editors can save text or math_*
function readGuardLiteral(blocks: Record<string, any>, id: string, parentId: string): number | null {
  const block = ownBlock(blocks, id)
  if (!block || !isChildBlock(block, parentId, true) || block.next != null || !hasNoInputs(block)) return null
  if (!Object.prototype.hasOwnProperty.call(LITERAL_FIELD_BY_OPCODE, block.opcode)) return null
  const field = hasSingleField(block, LITERAL_FIELD_BY_OPCODE[block.opcode])
  if (!field) return null
  const raw = field.value
  if (typeof raw === 'number') return Number.isSafeInteger(raw) && raw >= 1 ? raw : null
  if (typeof raw === 'string') {
    if (!POSITIVE_INT_TEXT.test(raw)) return null
    const parsed = Number(raw)
    return Number.isSafeInteger(parsed) && parsed >= 1 ? parsed : null
  }
  return null
}

// engine/game.py _zone_live emits operator_equals(s3k_zone_index, multi['index'])
function readZoneLiveCondition(
  blocks: Record<string, any>,
  condId: string | null,
  parentId: string,
  stageZoneVarId: string,
): number | null {
  const cond = ownBlock(blocks, condId)
  if (!cond || cond.opcode !== 'operator_equals' || !isChildBlock(cond, parentId) || cond.next != null) return null
  if (!hasNoFields(cond) || !isPlainRecord(cond.inputs) || Object.keys(cond.inputs).length !== 2) return null
  const leftId = inputBlockId(cond, 'OPERAND1')
  const rightId = inputBlockId(cond, 'OPERAND2')
  if (!leftId || !rightId || leftId === rightId) return null
  if (isZoneIndexVariable(blocks, leftId, condId!, stageZoneVarId)) {
    return readGuardLiteral(blocks, rightId, condId!)
  }
  if (isZoneIndexVariable(blocks, rightId, condId!, stageZoneVarId)) {
    return readGuardLiteral(blocks, leftId, condId!)
  }
  return null
}

function readBroadcastStatement(
  blocks: Record<string, any>,
  stmtId: string | null,
  parentId: string,
  stage: ZoneDispatch,
): string | null {
  const stmt = ownBlock(blocks, stmtId)
  if (!stmt || stmt.opcode !== 'event_broadcast' || !isChildBlock(stmt, parentId) || stmt.next != null) return null
  if (!hasNoFields(stmt) || !isPlainRecord(stmt.inputs) || Object.keys(stmt.inputs).length !== 1) return null
  const menuId = inputBlockId(stmt, 'BROADCAST_INPUT')
  const menu = ownBlock(blocks, menuId)
  if (!menu || menu.opcode !== 'event_broadcast_menu' || !isChildBlock(menu, stmtId!, true) || menu.next != null) {
    return null
  }
  if (!hasNoInputs(menu)) return null
  return readBroadcastField(menu, stage, stage.locals)
}

function isStopOtherScripts(blocks: Record<string, any>, stmtId: string | null, parentId: string): boolean {
  const stmt = ownBlock(blocks, stmtId)
  if (!stmt || stmt.opcode !== 'control_stop' || !isChildBlock(stmt, parentId) || stmt.next != null) return false
  if (!hasNoInputs(stmt)) return false
  return hasSingleField(stmt, 'STOP_OPTION')?.value === 'other scripts in sprite'
}

// engine/game.py s3k_clock: when flag clicked -> if s3k_zone_index = pos -> broadcast <prefix>:s3k_clock_start
function readClockGuard(blocks: Record<string, any>, flagId: string, stage: ZoneDispatch): ZoneGuard | null {
  const hat = ownBlock(blocks, flagId)
  if (!hat || hat.opcode !== 'event_whenflagclicked' || !isTopHat(hat) || !hasNoFields(hat)) return null
  const ifId = hat.next
  const ifBlock = ownBlock(blocks, ifId)
  if (!ifBlock || ifBlock.opcode !== 'control_if' || !isChildBlock(ifBlock, flagId) || ifBlock.next != null) return null
  if (!hasNoFields(ifBlock) || !isPlainRecord(ifBlock.inputs) || Object.keys(ifBlock.inputs).length !== 2) return null
  const position = readZoneLiveCondition(blocks, inputBlockId(ifBlock, 'CONDITION'), ifId, stage.zoneIndexVarId!)
  const message = readBroadcastStatement(blocks, inputBlockId(ifBlock, 'SUBSTACK'), ifId, stage)
  if (position === null || !message || !message.endsWith(CLOCK_START)) return null
  const prefix = message.slice(0, -CLOCK_START.length)
  return prefix ? {position, prefix} : null
}

// engine/game.py _zone_entry: when s3k_zone_enter -> if s3k_zone_index = pos -> broadcast <prefix>:s3k_zone_start else stop other scripts
function readEntryGuard(blocks: Record<string, any>, entryId: string, stage: ZoneDispatch): ZoneGuard | null {
  const hat = ownBlock(blocks, entryId)
  if (!hat || hat.opcode !== 'event_whenbroadcastreceived' || !isTopHat(hat)) return null
  const ifId = hat.next
  const ifBlock = ownBlock(blocks, ifId)
  if (!ifBlock || ifBlock.opcode !== 'control_if_else' || !isChildBlock(ifBlock, entryId) || ifBlock.next != null) {
    return null
  }
  if (!hasNoFields(ifBlock) || !isPlainRecord(ifBlock.inputs) || Object.keys(ifBlock.inputs).length !== 3) return null
  const position = readZoneLiveCondition(blocks, inputBlockId(ifBlock, 'CONDITION'), ifId, stage.zoneIndexVarId!)
  const message = readBroadcastStatement(blocks, inputBlockId(ifBlock, 'SUBSTACK'), ifId, stage)
  const stopsOther = isStopOtherScripts(blocks, inputBlockId(ifBlock, 'SUBSTACK2'), ifId)
  if (position === null || !message || !message.endsWith(ZONE_START) || !stopsOther) return null
  const prefix = message.slice(0, -ZONE_START.length)
  return prefix ? {position, prefix} : null
}

// catch non-simulation sprites that hook green-flag zone dispatch without misclassifying S3K Zone Select
function flagReferencesZoneDispatch(blocks: Record<string, any>, flagId: string): boolean {
  const hat = ownBlock(blocks, flagId)
  const firstId = hat?.next
  const first = ownBlock(blocks, firstId)
  if (!first) return false
  const sendsZoneStart = (stmtId: string | null): boolean => {
    const stmt = ownBlock(blocks, stmtId)
    if (!stmt || (stmt.opcode !== 'event_broadcast' && stmt.opcode !== 'event_broadcastandwait')) return false
    const menu = ownBlock(blocks, inputBlockId(stmt, 'BROADCAST_INPUT'))
    const value = menu?.opcode === 'event_broadcast_menu' ? fieldObject(menu, 'BROADCAST_OPTION')?.value : undefined
    if (typeof value !== 'string') return false
    const lower = value.toLowerCase()
    return lower === 's3k_clock_start' || lower.endsWith(CLOCK_START) ||
      lower === 's3k_zone_start' || lower.endsWith(ZONE_START)
  }
  if (sendsZoneStart(firstId)) return true
  if (first.opcode !== 'control_if' && first.opcode !== 'control_if_else') return false
  if (sendsZoneStart(inputBlockId(first, 'SUBSTACK')) || sendsZoneStart(inputBlockId(first, 'SUBSTACK2'))) return true
  const cond = ownBlock(blocks, inputBlockId(first, 'CONDITION'))
  if (!cond || cond.opcode !== 'operator_equals') return false
  for (const key of ['OPERAND1', 'OPERAND2']) {
    const op = ownBlock(blocks, inputBlockId(cond, key))
    if (op?.opcode === 'data_variable' && fieldObject(op, 'VARIABLE')?.value === 's3k_zone_index') return true
  }
  return false
}

function recordZoneBroadcastHat(
  blocks: Record<string, any>,
  blockId: string,
  name: string,
  stage: StageZoneContext,
  scan: TargetDispatchScan,
): void {
  const block = blocks[blockId]
  const message = fieldObject(block, 'BROADCAST_OPTION')?.value
  if (typeof message !== 'string') {
    scan.badBroadcastHat = true
    return
  }
  const lower = message.toLowerCase()
  const isZoneMsg =
    lower === 's3k_zone_enter' ||
    lower === 's3k_zone_start' ||
    lower === 's3k_clock_start' ||
    lower.endsWith(ZONE_START) ||
    lower.endsWith(CLOCK_START)
  if (!isZoneMsg) return
  const body = ownBlock(blocks, block.next)
  if (message !== lower || !isTopHat(block) || readBroadcastField(block, stage) !== message ||
      !body || !isChildBlock(body, blockId) || typeof body.opcode !== 'string' || !body.opcode) {
    throw Error('Malformed zone receiver on ' + name)
  }
  if (message === 's3k_zone_enter') {
    scan.entryIds.push(blockId)
  } else if (message === 's3k_zone_start') {
    throw Error('Unkeyed zone start on ' + name)
  } else if (message === 's3k_clock_start') {
    throw Error('Unkeyed clock start on ' + name)
  } else if (message.endsWith(ZONE_START)) {
    const nextPrefix = message.slice(0, -ZONE_START.length)
    if (!nextPrefix) throw Error('Unkeyed zone start on ' + name)
    if (scan.prefix !== undefined) throw Error('Multiple zone starts on ' + name)
    scan.prefix = nextPrefix
  } else {
    const nextPrefix = message.slice(0, -CLOCK_START.length)
    if (!nextPrefix) throw Error('Unkeyed clock start on ' + name)
    if (scan.clockPrefix !== undefined) throw Error('Multiple clock starts on ' + name)
    scan.clockPrefix = nextPrefix
  }
}

function buildSimulationReceiver(
  target: any,
  name: string,
  blocks: unknown,
  stage: StageZoneContext,
  scan: TargetDispatchScan,
): SimulationReceiver | null {
  const hasZoneFlag = isPlainRecord(blocks) && scan.flagIds.some(id => flagReferencesZoneDispatch(blocks, id))
  const isCandidate =
    scan.entryIds.length > 0 ||
    scan.prefix !== undefined ||
    scan.clockPrefix !== undefined ||
    hasZoneFlag ||
    /Simulation$/i.test(name)
  if (!isCandidate) return null
  if (target.isStage) throw Error('Unexpected stage simulation receiver')
  if (scan.badBroadcastHat) throw Error('Malformed broadcast receiver on ' + name)
  if (!stage.isMulti) {
    if (hasZoneFlag) throw Error('Unexpected standalone zone guard on ' + name)
    return {name, entries: scan.entryIds.length, prefix: scan.prefix, clockPrefix: scan.clockPrefix}
  }
  if (!isPlainRecord(blocks)) throw Error('Missing simulation blocks on ' + name)
  if (hasLocalZoneIndexShadow(target, stage.zoneIndexVarId!)) {
    throw Error('Local s3k_zone_index shadows stage guard on ' + name)
  }
  if (scan.entryIds.length !== 1 || !scan.prefix || !scan.clockPrefix || scan.clockPrefix !== scan.prefix) {
    throw Error('Expected one zone entry and matching keyed starts on ' + name)
  }
  if (scan.flagIds.length !== 1) throw Error('Expected one green-flag clock guard on ' + name)
  const dispatch = {...stage, locals: target.variables ?? {}}
  const clockGuard = readClockGuard(blocks, scan.flagIds[0], dispatch)
  if (!clockGuard) throw Error('Invalid or missing clock zone guard on ' + name)
  const entryGuard = readEntryGuard(blocks, scan.entryIds[0], dispatch)
  if (!entryGuard) throw Error('Invalid or missing zone entry guard on ' + name)
  if (clockGuard.position !== entryGuard.position || clockGuard.prefix !== scan.prefix || entryGuard.prefix !== scan.prefix) {
    throw Error('Contradictory simulation guard on ' + name)
  }
  return {name, entries: scan.entryIds.length, prefix: scan.prefix, clockPrefix: scan.clockPrefix, position: clockGuard.position}
}

// bind each simulation to its embedded s3k_zone_index guard position; build.mjs appends copy rounds in held order
function simulationSlots(receivers: SimulationReceiver[], isMulti: boolean) {
  if (!receivers.length || (!isMulti && receivers.length !== 1)) {
    throw Error('Invalid simulation count: ' + receivers.length)
  }
  if (!isMulti) {
    const {name, entries, prefix, clockPrefix, position} = receivers[0]
    if (entries || prefix !== undefined || clockPrefix !== undefined || position !== undefined) {
      throw Error('Unexpected standalone zone receiver on ' + name)
    }
    return [simulationZone(name)]
  }
  const ordered = new Array<SimulationReceiver | undefined>(receivers.length)
  for (const receiver of receivers) {
    const {name, entries, prefix, clockPrefix, position} = receiver
    if (entries !== 1 || !prefix || clockPrefix !== prefix ||
        !Number.isSafeInteger(position) || position! < 1 || position! > receivers.length) {
      throw Error('Expected one guarded zone position and matching keyed starts on ' + name)
    }
    if (ordered[position! - 1]) throw Error('Duplicate simulation position ' + position + ' on ' + name)
    ordered[position! - 1] = receiver
  }
  const originals: string[] = []
  return ordered.map((receiver, index) => {
    if (!receiver) throw Error('Missing simulation at position ' + (index + 1))
    const {name, prefix} = receiver
    const id = simulationZone(name, prefix)
    const size = originals.length
    if (id) {
      if (index !== size || originals.includes(prefix!)) throw Error('Misplaced simulation: ' + name)
      originals.push(prefix!)
    } else if (!size || prefix !== originals[index % size] + (Math.floor(index / size) + 1)) {
      throw Error('Misplaced simulation copy: ' + name)
    }
    return id
  })
}

// snapshot post-load scalars, writable lists, sprite transforms & zone count so each rate resets independently
async function captureInitialSnapshot(vm: any, loadStart: number, snapshotStart: number): Promise<SnapshotCaptureResult> {
  const originalTargets = (vm.runtime.targets as Array<any>).filter(target => Boolean(target.isOriginal))
  const stage = readStageZoneContext(vm)
  const writtenLists = new Set<string>()
  const receivers: SimulationReceiver[] = []
  let blocksScanned = 0
  let scalarCount = 0
  let writableLists = 0
  let writableListItems = 0
  let yields = 0
  let yieldMs = 0
  let lastProgressAt = snapshotStart
  let lastYieldAt = snapshotStart

  const maybeReportAndYield = async (phase: string, targetsDone: number) => {
    const t = now()
    if (t - lastProgressAt >= LOAD_PROGRESS_INTERVAL_MS) {
      lastProgressAt = t
      emitLoadProgress({
        stage: 'snapshot',
        status: 'progress',
        detail: phase,
        stageMs: Math.round(t - snapshotStart),
        elapsedMs: Math.round(t - loadStart),
        targets: targetsDone,
        expectedTargets: originalTargets.length,
        blocksScanned,
        scalars: scalarCount,
        writableLists,
        writableListItems,
        yields,
        yieldMs: Math.round(yieldMs),
        ...readBrowserHeap(),
      })
    }
    if (t - lastYieldAt >= SNAPSHOT_YIELD_INTERVAL_MS) {
      const yieldStart = now()
      await yieldMacrotask()
      const yieldEnd = now()
      yields++
      yieldMs += yieldEnd - yieldStart
      lastYieldAt = yieldEnd
    }
  }

  for (let ti = 0; ti < originalTargets.length; ti++) {
    const target = originalTargets[ti]
    const name = String(target.getName?.() ?? '')
    const scan: TargetDispatchScan = {entryIds: [], flagIds: [], badBroadcastHat: false}
    const blocks = target.blocks?._blocks
    if (isPlainRecord(blocks)) {
      for (const blockId in blocks) {
        if (!Object.prototype.hasOwnProperty.call(blocks, blockId)) continue
        const block = blocks[blockId]
        blocksScanned++
        if (isPlainRecord(block)) {
          if (LIST_WRITES.has(block.opcode)) {
            const listField = block.fields?.LIST
            if (listField?.id) writtenLists.add(String(listField.id))
            if (listField?.value) writtenLists.add(String(listField.value))
          } else if (block.opcode === 'event_whenflagclicked') {
            scan.flagIds.push(blockId)
          } else if (block.opcode === 'event_whenbroadcastreceived') {
            recordZoneBroadcastHat(blocks, blockId, name, stage, scan)
          }
        }
        if ((blocksScanned & SNAPSHOT_BLOCK_CHECK_MASK) === 0) {
          await maybeReportAndYield('scan-blocks', ti + 1)
        }
      }
    }
    const receiver = buildSimulationReceiver(target, name, blocks, stage, scan)
    if (receiver) receivers.push(receiver)
    await maybeReportAndYield('scan-blocks', ti + 1)
  }
  const zones = simulationSlots(receivers, stage.isMulti)

  const targets: TargetSnapshot[] = []
  for (let ti = 0; ti < originalTargets.length; ti++) {
    const target = originalTargets[ti]
    const scalars: Array<{variable: any; value: unknown}> = []
    const lists: Array<{variable: any; value: unknown[]}> = []
    const variables = target.variables
    if (variables) {
      for (const varId in variables) {
        if (!Object.prototype.hasOwnProperty.call(variables, varId)) continue
        const variable = variables[varId]
        if (!variable) continue
        if (variable.type === '') {
          scalars.push({variable, value: variable.value})
          scalarCount++
        } else if (variable.type === 'list' && (writtenLists.has(String(variable.id)) || writtenLists.has(String(variable.name)))) {
          const copy = Array.isArray(variable.value) ? variable.value.slice() : []
          lists.push({variable, value: copy})
          writableLists++
          writableListItems += copy.length
        }
      }
    }
    targets.push({
      target,
      isStage: Boolean(target.isStage),
      layerOrder: typeof target.getLayerOrder === 'function' ? Number(target.getLayerOrder()) || 0 : 0,
      x: Number(target.x) || 0,
      y: Number(target.y) || 0,
      direction: Number(target.direction) || 90,
      size: Number(target.size) || 100,
      visible: Boolean(target.visible),
      currentCostume: Number(target.currentCostume) || 0,
      rotationStyle: String(target.rotationStyle ?? 'all around'),
      volume: Number(target.volume ?? 100),
      effects: {...(target.effects ?? {})},
      scalars,
      lists,
    })
    await maybeReportAndYield('copy-state', ti + 1)
  }
  targets.sort((a, b) => a.layerOrder - b.layerOrder)
  return {
    snapshot: {zoneCount: zones.length, zones, targets},
    blocksScanned,
    scalars: scalarCount,
    writableLists,
    writableListItems,
    yields,
    yieldMs: Math.round(yieldMs),
  }
}

function clearPressedKeys(vm: any): void {
  const keyboard = vm.runtime.ioDevices?.keyboard
  if (keyboard) {
    if (Array.isArray(keyboard._keysPressed)) keyboard._keysPressed.length = 0
    if ('lastKeyPressed' in keyboard) keyboard.lastKeyPressed = ''
  }
}

// restore clean post-load vm state before each rate so trials never share advancing gameplay state
function resetToInitialState(vm: any): void {
  if (!initialSnapshot) throw new Error('Initial VM snapshot missing; load archive first')
  const runtime = vm.runtime
  runtime.frameLoop.stop()
  clearPressedKeys(vm)
  vm.stopAll()
  runtime.ext_pen?.clear?.()
  try {
    window.localStorage?.removeItem(STORAGE_KEY)
  } catch {}
  for (const snap of initialSnapshot.targets) {
    for (const entry of snap.scalars) entry.variable.value = entry.value
    for (const entry of snap.lists) entry.variable.value = entry.value.slice()
    snap.target.setCostume?.(snap.currentCostume)
    snap.target.volume = snap.volume
    snap.target.clearEffects?.()
    for (const [effect, value] of Object.entries(snap.effects)) {
      if (value) snap.target.setEffect?.(effect, value)
    }
    if (!snap.isStage) {
      snap.target.setXY?.(snap.x, snap.y, true)
      snap.target.setDirection?.(snap.direction)
      snap.target.setSize?.(snap.size)
      snap.target.setVisible?.(snap.visible)
      snap.target.setRotationStyle?.(snap.rotationStyle)
      if (typeof runtime.renderer?.updateDrawableClipBox === 'function') {
        runtime.renderer.updateDrawableClipBox(snap.target.drawableID, null)
      }
      if (typeof runtime.renderer?.updateDrawableBlendMode === 'function') {
        runtime.renderer.updateDrawableBlendMode(snap.target.drawableID, 'default')
      }
      if ('clipbox' in snap.target) snap.target.clipbox = null
      if ('blendMode' in snap.target) snap.target.blendMode = 'default'
      snap.target.goToFront?.()
    }
  }
  runtime.ioDevices?.clock?.resetProjectTimer?.()
  activeDisplay?.apply({frameCap: 0})
}

// compile every non-procedure script with incremental progress and periodic yields so cdp & teardown stay responsive
async function runCompileAll(runtime: any, loadStart: number) {
  runtime.frameLoop?.stop?.()
  const worklist: Array<{target: any; targetName: string; id: string}> = []
  let originalTargets = 0
  for (const target of [...runtime.targets]) {
    if (!target.isOriginal) continue
    originalTargets++
    const targetName = typeof target.getName === 'function' ? String(target.getName()) : String(target.sprite?.name ?? '')
    for (const id of target.blocks.getScripts()) {
      if (target.blocks.getBlock(id)?.opcode === 'procedures_definition') continue
      worklist.push({target, targetName, id})
    }
  }
  const totalScripts = worklist.length

  let errors = 0
  let scripts = 0
  let yields = 0
  let yieldMs = 0
  let slowestScriptMs = 0
  let slowestTarget: string | null = null
  const onError = () => {
    errors++
  }
  runtime.on('COMPILE_ERROR', onError)
  const before = compiled.count
  compiled.chars = 0
  compiled.maxChars = 0
  compiled.maxSource = ''
  const start = now()
  let lastProgressAt = start
  let lastYieldAt = start
  let lastTargetName = worklist[0]?.targetName ?? ''
  emitLoadProgress({
    stage: 'compile-all',
    status: 'start',
    elapsedMs: Math.round(start - loadStart),
    targets: originalTargets,
    scripts: 0,
    totalScripts,
    target: worklist[0]?.targetName,
    ...readBrowserHeap(),
  })

  const emitCompileProgress = (t: number, targetName: string, detail?: string) => {
    lastProgressAt = t
    lastTargetName = targetName
    emitLoadProgress({
      stage: 'compile-all',
      status: 'progress',
      detail,
      stageMs: Math.round(t - start),
      elapsedMs: Math.round(t - loadStart),
      scripts,
      totalScripts,
      functions: compiled.count - before,
      totalChars: compiled.chars,
      largestChars: compiled.maxChars,
      errors,
      target: targetName,
      slowestScriptMs: Math.round(slowestScriptMs),
      slowestTarget,
      yields,
      yieldMs: Math.round(yieldMs),
      ...readBrowserHeap(),
    })
  }

  let ms = 0
  try {
    for (let i = 0; i < totalScripts; i++) {
      const item = worklist[i]
      const scriptStart = now()
      if (item.targetName !== lastTargetName && scriptStart - lastProgressAt >= COMPILE_TARGET_PROGRESS_MIN_MS) {
        emitCompileProgress(scriptStart, item.targetName, 'compiling')
      }
      trackingCompile = true
      try {
        runtime._pushThread(item.id, item.target, {})
      } finally {
        trackingCompile = false
      }
      const scriptElapsed = now() - scriptStart
      scripts++
      if (scriptElapsed > slowestScriptMs) {
        slowestScriptMs = scriptElapsed
        slowestTarget = item.targetName
      }
      const t = now()
      if (t - lastProgressAt >= LOAD_PROGRESS_INTERVAL_MS) {
        emitCompileProgress(t, item.targetName)
      }
      if (t - lastYieldAt >= COMPILE_YIELD_INTERVAL_MS && scripts < totalScripts) {
        const yieldStart = now()
        await yieldMacrotask()
        const yieldEnd = now()
        yields++
        yieldMs += yieldEnd - yieldStart
        lastYieldAt = yieldEnd
      }
    }
    ms = Math.round(now() - start)
  } finally {
    trackingCompile = false
    runtime.removeListener('COMPILE_ERROR', onError)
    runtime.stopAll()
  }

  const name =
    (/return\s+function\*?\s*([A-Za-z_$][\w$]*)/.exec(compiled.maxSource) ??
      /function\*?\s*([A-Za-z_$][\w$]*)/.exec(compiled.maxSource))?.[1] ?? null
  const result = {
    scripts,
    functions: compiled.count - before,
    totalChars: compiled.chars,
    errors,
    ms,
    largestChars: compiled.maxChars,
    largestName: name,
    yields,
    yieldMs: Math.round(yieldMs),
    slowestScriptMs: Math.round(slowestScriptMs),
    slowestTarget,
  }
  emitLoadProgress({
    stage: 'compile-all',
    status: 'done',
    stageMs: ms,
    elapsedMs: Math.round(now() - loadStart),
    scripts,
    totalScripts,
    functions: result.functions,
    totalChars: result.totalChars,
    largestChars: result.largestChars,
    largestName: result.largestName,
    errors,
    slowestScriptMs: result.slowestScriptMs,
    slowestTarget: result.slowestTarget,
    yields: result.yields,
    yieldMs: result.yieldMs,
    ...readBrowserHeap(),
  })
  return result
}

// mount scaffolding, fetch & load the archive with incremental stage progress, and return timings + decoded audio accounting
async function loadArchive(request: LoadRequest) {
  if (activeDisplay) {
    activeDisplay.dispose()
    activeDisplay = null
  }
  if (activeScaffold) {
    activeScaffold.vm.stopAll()
    activeScaffold = null
  }
  initialSnapshot = null
  const player = document.getElementById('player')!
  const app = document.getElementById('app')!
  const stats = document.getElementById('stats')!
  app.innerHTML = ''
  player.style.width = request.width + 'px'
  player.style.height = request.height + 'px'

  const Scaffolding = (ScaffoldingNS as any).Scaffolding ?? (ScaffoldingNS as any).default
  const scaffold = new Scaffolding()
  scaffold.resizeMode = 'preserve-ratio'
  scaffold.shouldConnectPeripherals = false
  scaffold.editableLists = false
  scaffold.usePackagedRuntime = request.packagedRuntime
  scaffold.setup()
  scaffold.setExtensionSecurityManager(securityManager(EXTENSIONS))
  scaffold._startDragging = () => {}
  scaffold.appendTo(app)
  const gl = scaffold.vm.runtime.renderer?.gl
  if (!gl?.canvas) throw new Error('Capacity measurement requires an active WebGL canvas')
  let lost = false
  gl.canvas.addEventListener('webglcontextlost', () => { lost = true }, {once: true})
  checkRenderer = () => {
    if (lost || gl.isContextLost()) throw new Error('Capacity renderer lost its WebGL context')
  }
  checkRenderer()
  const vm = scaffold.vm
  const runtime = vm.runtime
  runtime.compilerOptions.enabled = true
  vm.setTurboMode(false)
  await vm.setLocale('en-US')

  encodes.count = 0
  encodes.ms = 0
  const start = now()
  emitLoadProgress({stage: 'fetch', status: 'start', elapsedMs: 0, ...readBrowserHeap()})
  const response = await fetch(request.url, {cache: request.cacheMode})
  if (!response.ok) throw new Error('Failed to fetch archive: HTTP ' + response.status)
  const archive = await response.arrayBuffer()
  const fetched = now()
  const fetchMs = Math.round(fetched - start)
  emitLoadProgress({
    stage: 'fetch',
    status: 'done',
    stageMs: fetchMs,
    elapsedMs: fetchMs,
    bytes: archive.byteLength,
    ...readBrowserHeap(),
  })

  const enableDiagnostics = Boolean(request.loadDiagnostics)
  const loadCounters = createLoadCounters()
  const milestones: {
    firstRequest: number | null
    requestsQueued: number | null
    firstAsset: number | null
    firstSkin: number | null
    firstComplete: number | null
  } = {
    firstRequest: null,
    requestsQueued: null,
    firstAsset: null,
    firstSkin: null,
    firstComplete: null,
  }
  const diagSamples: DeserializeDiagnosticSample[] = []
  let deserializeHookStart: number | null = null
  let installHookStart: number | null = null
  let emittedDeserializeStart = false
  let emittedInstallStart = false
  let lastLoadProgressAt = fetched
  let deserializeEvents = 0
  let installEvents = 0

  const milestonesSnapshot = (): DeserializeDiagnostics['milestonesMs'] => {
    const base = deserializeHookStart ?? fetched
    const rel = (at: number | null) => (at === null ? null : Math.max(0, Math.round(at - base)))
    return {
      firstRequest: rel(milestones.firstRequest),
      requestsQueued: rel(milestones.requestsQueued),
      firstAsset: rel(milestones.firstAsset),
      firstSkin: rel(milestones.firstSkin),
      firstComplete: rel(milestones.firstComplete),
    }
  }

  const recordDiagSample = (at: number, heapUsed?: number) => {
    if (!enableDiagnostics) return
    const sample: DeserializeDiagnosticSample = {
      elapsedMs: Math.round(at - start),
      stageMs: Math.max(0, Math.round(at - (deserializeHookStart ?? fetched))),
      requestsStarted: loadCounters.assetRequestsStarted,
      requestsCompleted: loadCounters.assetRequestsCompleted,
      assetsCreated: loadCounters.assetsCreated,
      skinsCreated: loadCounters.bitmapSkins + loadCounters.svgSkins,
      soundsDecoded: loadCounters.soundsDecoded,
      zipReadsCompleted: loadCounters.zipReadsCompleted,
      imageDecodesCompleted: loadCounters.imageDecodesCompleted,
      jsHeapUsedBytes: typeof heapUsed === 'number' ? heapUsed : null,
    }
    if (diagSamples.length >= MAX_DESERIALIZE_DIAG_SAMPLES) diagSamples.shift()
    diagSamples.push(sample)
  }

  const maybeEmitLoadStageProgress = (stage: 'deserialize' | 'install', force = false, detail?: string) => {
    const t = now()
    if (!force && t - lastLoadProgressAt < LOAD_PROGRESS_INTERVAL_MS) return
    if (stage === 'deserialize') {
      if (deserializeEvents >= MAX_STAGE_PROGRESS_EVENTS) return
      deserializeEvents++
    } else {
      if (installEvents >= MAX_STAGE_PROGRESS_EVENTS) return
      installEvents++
    }
    lastLoadProgressAt = t
    const stageBase =
      stage === 'deserialize' ? (deserializeHookStart ?? fetched) : (installHookStart ?? deserializeHookStart ?? fetched)
    const heap = readBrowserHeap()
    if (stage === 'deserialize') recordDiagSample(t, heap.jsHeapUsedBytes)
    emitLoadProgress({
      stage,
      status: 'progress',
      detail,
      stageMs: Math.max(0, Math.round(t - stageBase)),
      elapsedMs: Math.round(t - start),
      ...snapshotLoadCounters(loadCounters, {
        includeDiagnostics: enableDiagnostics,
        milestonesMs: milestonesSnapshot(),
        includeInstall: true,
      }),
      ...heap,
    })
  }

  const markDeserializeStarted = (at: number, projectJSON?: any) => {
    if (emittedDeserializeStart) return
    emittedDeserializeStart = true
    deserializeHookStart = at
    if (Array.isArray(projectJSON?.targets)) {
      loadCounters.expectedTargets = projectJSON.targets.length
      let costumes = 0
      let sounds = 0
      for (const target of projectJSON.targets) {
        if (Array.isArray(target?.costumes)) costumes += target.costumes.length
        if (Array.isArray(target?.sounds)) sounds += target.sounds.length
      }
      loadCounters.expectedCostumes = costumes
      loadCounters.expectedSounds = sounds
    }
    const expected = snapshotExpectedCounters(loadCounters)
    emitLoadProgress({
      stage: 'unzip-parse',
      status: 'done',
      stageMs: Math.max(0, Math.round(at - fetched)),
      elapsedMs: Math.round(at - start),
      ...expected,
      ...readBrowserHeap(),
    })
    emitLoadProgress({
      stage: 'deserialize',
      status: 'start',
      elapsedMs: Math.round(at - start),
      ...expected,
      ...readBrowserHeap(),
    })
    lastLoadProgressAt = at
  }

  const markInstallStarted = (at: number, targetCount?: number) => {
    if (!emittedDeserializeStart) markDeserializeStarted(at)
    if (emittedInstallStart) return
    emittedInstallStart = true
    installHookStart = at
    const heap = readBrowserHeap()
    recordDiagSample(at, heap.jsHeapUsedBytes)
    emitLoadProgress({
      stage: 'deserialize',
      status: 'done',
      stageMs: Math.max(0, Math.round(at - (deserializeHookStart ?? fetched))),
      elapsedMs: Math.round(at - start),
      ...snapshotLoadCounters(loadCounters, {
        includeDiagnostics: enableDiagnostics,
        milestonesMs: milestonesSnapshot(),
      }),
      ...heap,
    })
    emitLoadProgress({
      stage: 'install',
      status: 'start',
      elapsedMs: Math.round(at - start),
      targets: targetCount ?? (loadCounters.expectedTargets || undefined),
      ...heap,
    })
    lastLoadProgressAt = at
  }

  performance.clearMarks?.('scratch-vm-deserialize-start')
  performance.clearMarks?.('scratch-vm-deserialize-end')
  let markObserver: PerformanceObserver | null = null
  if (typeof PerformanceObserver === 'function') {
    try {
      markObserver = new PerformanceObserver(list => {
        for (const entry of list.getEntries()) {
          if (entry.name === 'scratch-vm-deserialize-start') markDeserializeStarted(entry.startTime)
          else if (entry.name === 'scratch-vm-deserialize-end') markInstallStarted(entry.startTime)
        }
      })
      markObserver.observe({type: 'mark', buffered: false})
    } catch {
      markObserver = null
    }
  }

  // low-overhead stock progress on actual asset requests & completions via scratch-vm's built-in ASSET_PROGRESS
  const expectedTotalRequests = () => loadCounters.expectedCostumes + loadCounters.expectedSounds
  const onAssetProgress = (finished: number, total: number) => {
    loadCounters.assetRequestsStarted = Number(total) || 0
    loadCounters.assetRequestsCompleted = Number(finished) || 0
    if (loadCounters.assetRequestsStarted === 1 && milestones.firstRequest === null) {
      milestones.firstRequest = now()
      if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize', true, 'requests-started')
      return
    }
    const expTotal = expectedTotalRequests()
    if (expTotal > 0 && loadCounters.assetRequestsStarted >= expTotal && milestones.requestsQueued === null) {
      milestones.requestsQueued = now()
      if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize', true, 'requests-queued')
      return
    }
    if (loadCounters.assetRequestsCompleted === 1 && milestones.firstComplete === null) {
      milestones.firstComplete = now()
      if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize', true, 'first-complete')
      return
    }
    if (!emittedInstallStart && ((loadCounters.assetRequestsStarted + loadCounters.assetRequestsCompleted) & 1023) === 0) {
      maybeEmitLoadStageProgress('deserialize')
    }
  }
  runtime.on?.('ASSET_PROGRESS', onAssetProgress)

  const restores: Array<() => void> = [
    () => runtime.removeListener?.('ASSET_PROGRESS', onAssetProgress),
    patchMethod(vm, 'deserializeProject', orig => function (this: any, ...args: any[]) {
      markDeserializeStarted(now(), args[0])
      // extra zip extraction diagnostics stay opt-in so stock load timing is unaffected
      if (enableDiagnostics && args[1] && typeof args[1].file === 'function') {
        const zip = args[1]
        const wrappedEntries = new WeakSet<object>()
        const wrapEntry = (entry: any) => {
          if (!entry || typeof entry !== 'object' || typeof entry.async !== 'function' || wrappedEntries.has(entry)) return
          wrappedEntries.add(entry)
          restores.push(
            patchMethod(entry, 'async', origAsync => function (this: any, ...asyncArgs: any[]) {
              loadCounters.zipReadsStarted++
              if (!emittedInstallStart && (loadCounters.zipReadsStarted === 1 || (loadCounters.zipReadsStarted & 1023) === 0)) {
                maybeEmitLoadStageProgress('deserialize')
              }
              const result = origAsync.apply(this, asyncArgs)
              if (result && typeof result.then === 'function') {
                result.then(
                  (data: any) => {
                    loadCounters.zipReadsCompleted++
                    if (data && typeof data.byteLength === 'number') loadCounters.zipReadBytes += data.byteLength
                    if (!emittedInstallStart && (loadCounters.zipReadsCompleted & 1023) === 0) {
                      maybeEmitLoadStageProgress('deserialize')
                    }
                  },
                  () => {},
                )
              }
              return result
            }),
          )
        }
        restores.push(
          patchMethod(zip, 'file', origFile => function (this: any, ...fileArgs: any[]) {
            loadCounters.zipLookups++
            if (fileArgs[0] instanceof RegExp) loadCounters.zipRegexFallbacks++
            const found = origFile.apply(this, fileArgs)
            if (Array.isArray(found)) {
              for (const item of found) wrapEntry(item)
            } else {
              wrapEntry(found)
            }
            return found
          }),
        )
      }
      return orig.apply(this, args)
    }),
    patchMethod(vm, 'installTargets', orig => function (this: any, ...args: any[]) {
      markInstallStarted(now(), Array.isArray(args[0]) ? args[0].length : undefined)
      const result = orig.apply(this, args)
      if (result && typeof result.then === 'function') {
        result.then(() => maybeEmitLoadStageProgress('install', true, 'targets-installed'), () => {})
      }
      return result
    }),
    patchMethod(runtime.storage, 'createAsset', orig => function (this: any, ...args: any[]) {
      const asset = orig.apply(this, args)
      loadCounters.assetsCreated++
      if (loadCounters.assetsCreated === 1 && milestones.firstAsset === null) {
        milestones.firstAsset = now()
        if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize', true, 'first-asset')
      } else if (!emittedInstallStart && (loadCounters.assetsCreated & 255) === 0) {
        maybeEmitLoadStageProgress('deserialize')
      }
      return asset
    }),
    patchMethod(runtime.renderer, 'createBitmapSkin', orig => function (this: any, ...args: any[]) {
      const skinId = orig.apply(this, args)
      loadCounters.bitmapSkins++
      if (milestones.firstSkin === null) {
        milestones.firstSkin = now()
        if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize', true, 'first-skin')
      } else if (!emittedInstallStart && (loadCounters.bitmapSkins & 255) === 0) {
        maybeEmitLoadStageProgress('deserialize')
      }
      return skinId
    }),
    patchMethod(runtime.renderer, 'createSVGSkin', orig => function (this: any, ...args: any[]) {
      const skinId = orig.apply(this, args)
      loadCounters.svgSkins++
      if (milestones.firstSkin === null) {
        milestones.firstSkin = now()
        if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize', true, 'first-skin')
      } else if (!emittedInstallStart && (loadCounters.svgSkins & 255) === 0) {
        maybeEmitLoadStageProgress('deserialize')
      }
      return skinId
    }),
    patchMethod(runtime.audioEngine, 'decodeSoundPlayer', orig => function (this: any, ...args: any[]) {
      loadCounters.soundsStarted++
      if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize')
      const result = orig.apply(this, args)
      if (result && typeof result.then === 'function') {
        result.then(
          () => {
            loadCounters.soundsDecoded++
            if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize')
          },
          () => {},
        )
      }
      return result
    }),
    patchMethod(vm.extensionManager, 'loadExtensionURL', orig => function (this: any, ...args: any[]) {
      loadCounters.extensionsLoading++
      loadCounters.currentExtension = String(args[0] ?? '')
      maybeEmitLoadStageProgress('install', true, 'extension-load')
      const result = orig.apply(this, args)
      if (result && typeof result.then === 'function') {
        result.then(
          () => {
            loadCounters.extensionsLoaded++
            maybeEmitLoadStageProgress('install', true, 'extension-loaded')
          },
          () => {},
        )
      }
      return result
    }),
    patchMethod(runtime, 'addTarget', orig => function (this: any, ...args: any[]) {
      const result = orig.apply(this, args)
      loadCounters.targetsInstalled++
      if (emittedInstallStart && (loadCounters.targetsInstalled & 15) === 0) maybeEmitLoadStageProgress('install')
      return result
    }),
  ]
  if (enableDiagnostics) {
    restores.push(
      patchMethod(runtime, 'wrapAssetRequest', orig => function (this: any, ...args: any[]) {
        const result = orig.apply(this, args)
        if (result && typeof result.then === 'function') {
          result.then(undefined, () => {
            loadCounters.assetRequestsFailed++
          })
        }
        return result
      }),
    )
    if (typeof globalThis.createImageBitmap === 'function') {
      restores.push(
        patchMethod(globalThis, 'createImageBitmap', orig => function (this: any, ...args: any[]) {
          loadCounters.imageDecodesStarted++
          const decodeStart = now()
          const result = orig.apply(this, args)
          if (result && typeof result.then === 'function') {
            result.then(
              () => {
                const elapsed = now() - decodeStart
                loadCounters.imageDecodesCompleted++
                loadCounters.imageDecodeMs += elapsed
                if (elapsed > loadCounters.maxImageDecodeMs) loadCounters.maxImageDecodeMs = elapsed
                if (!emittedInstallStart && (loadCounters.imageDecodesCompleted & 255) === 0) {
                  maybeEmitLoadStageProgress('deserialize')
                }
              },
              () => {
                loadCounters.imageDecodesFailed++
              },
            )
          }
          return result
        }),
      )
    }
  }
  onCanvasEncode = () => {
    if (!emittedInstallStart) maybeEmitLoadStageProgress('deserialize')
  }

  emitLoadProgress({stage: 'unzip-parse', status: 'start', elapsedMs: fetchMs, bytes: archive.byteLength, ...readBrowserHeap()})
  try {
    await scaffold.loadProject(archive)
  } finally {
    onCanvasEncode = null
    markObserver?.disconnect()
    for (let i = restores.length - 1; i >= 0; i--) restores[i]()
  }
  const loaded = now()

  const mark = (name: string) => performance.getEntriesByName(name).at(-1)?.startTime
  const deserializeStart = mark('scratch-vm-deserialize-start') ?? deserializeHookStart ?? fetched
  const deserializeEnd = mark('scratch-vm-deserialize-end') ?? installHookStart ?? loaded
  const unzipParseMs = Math.max(0, Math.round(deserializeStart - fetched))
  const deserializeMs = Math.max(0, Math.round(deserializeEnd - deserializeStart))
  const installMs = Math.max(0, Math.round(loaded - deserializeEnd))
  if (!emittedDeserializeStart) markDeserializeStarted(deserializeStart)
  if (!emittedInstallStart) markInstallStarted(deserializeEnd, runtime.targets.length)
  emitLoadProgress({
    stage: 'install',
    status: 'done',
    stageMs: installMs,
    elapsedMs: Math.round(loaded - start),
    targets: runtime.targets.length,
    expectedTargets: loadCounters.expectedTargets || undefined,
    ...snapshotMediaCounters(loadCounters),
    ...snapshotInstallCounters(loadCounters),
    resolution1Encodes: encodes.count,
    resolution1EncodeMs: Math.round(encodes.ms),
    ...readBrowserHeap(),
  })

  const snapshotStart = now()
  emitLoadProgress({stage: 'snapshot', status: 'start', elapsedMs: Math.round(snapshotStart - start), ...readBrowserHeap()})

  let pcmBytes = 0
  let soundPlayers = 0
  const assets = new Set<any>()
  for (const target of runtime.targets) {
    if (!target.isOriginal) continue
    for (const sound of target.sprite.sounds) {
      const buffer = target.sprite.soundBank.soundPlayers[sound.soundId]?.buffer
      if (buffer) {
        pcmBytes += buffer.length * buffer.numberOfChannels * 4
        soundPlayers++
      }
      if (sound.asset?.data) assets.add(sound.asset)
    }
  }
  const encodedResidentBytes = [...assets].reduce((sum, asset) => sum + asset.data.byteLength, 0)
  const settings = archiveSettings(runtime.getTargetForStage())
  const glRenderer = readGlRenderer(runtime.renderer?.gl ?? null)

  activeScaffold = scaffold
  activeDisplay = createCapacityDisplay(scaffold, player, app, stats)
  const snapshotResult = await captureInitialSnapshot(vm, start, snapshotStart)
  initialSnapshot = snapshotResult.snapshot
  const snapshotEnd = now()
  const snapshotMs = Math.round(snapshotEnd - snapshotStart)
  emitLoadProgress({
    stage: 'snapshot',
    status: 'done',
    stageMs: snapshotMs,
    elapsedMs: Math.round(snapshotEnd - start),
    targets: snapshotResult.snapshot.targets.length,
    zoneCount: snapshotResult.snapshot.zoneCount,
    blocksScanned: snapshotResult.blocksScanned,
    scalars: snapshotResult.scalars,
    writableLists: snapshotResult.writableLists,
    writableListItems: snapshotResult.writableListItems,
    pcmBytes,
    soundPlayers,
    encodedResidentBytes,
    yields: snapshotResult.yields,
    yieldMs: snapshotResult.yieldMs,
    ...readBrowserHeap(),
  })

  const compile = request.compileAll ? await runCompileAll(runtime, start) : null
  const deserializeDiagnostics: DeserializeDiagnostics | null = enableDiagnostics
    ? {
        expectedTargets: loadCounters.expectedTargets,
        expectedCostumes: loadCounters.expectedCostumes,
        expectedSounds: loadCounters.expectedSounds,
        assetRequestsStarted: loadCounters.assetRequestsStarted,
        assetRequestsCompleted: loadCounters.assetRequestsCompleted,
        ...snapshotMediaCounters(loadCounters),
        ...snapshotDiagnosticCounters(loadCounters),
        milestonesMs: milestonesSnapshot(),
        samples: diagSamples,
      }
    : null
  checkRenderer()
  return {
    loadMs: Math.round(loaded - start),
    fetchMs,
    unzipParseMs,
    deserializeMs,
    installMs,
    snapshotMs,
    resolution1Encodes: encodes.count,
    resolution1EncodeMs: Math.round(encodes.ms),
    pcmBytes,
    soundPlayers,
    sampleRate: runtime.audioEngine.audioContext.sampleRate,
    encodedResidentBytes,
    stage: [runtime.stageWidth, runtime.stageHeight],
    firstSkZone: initialSnapshot.zones.findIndex(id => skStages.some(map => map.id === id)) + 1,
    settings,
    glRenderer,
    compile,
    ...(deserializeDiagnostics ? {deserializeDiagnostics} : {}),
  }
}

// use one 60 hz tick per navigation step so setup stalls cannot advance gameplay past the starting point
async function enterScene(request: SceneRequest): Promise<{startState: StartState}> {
  if (!activeScaffold || !initialSnapshot) throw new Error('No archive loaded')
  const vm = activeScaffold.vm
  const runtime = vm.runtime
  const clock = runtime.ioDevices.clock
  const {projectTimer, resetProjectTimer} = clock
  const step = runtime._step
  let frames = 0
  clock.projectTimer = () => frames / 60
  clock.resetProjectTimer = () => { frames = 0 }
  runtime._step = () => {
    frames++
    step.call(runtime)
  }
  try {
    const zoneId = initialSnapshot.zones[request.zoneIndex - 1]
    if (!zoneId) throw Error('Unknown or synthetic simulation at held position ' + request.zoneIndex)
    return await navigateVmScene(vm, request, {
      zoneCount: initialSnapshot.zoneCount,
      zoneId,
      resetToInitialState: () => resetToInitialState(vm),
      clearPressedKeys: () => clearPressedKeys(vm),
    })
  } finally {
    runtime.frameLoop.stop()
    runtime._step = step
    clock.projectTimer = projectTimer
    clock.resetProjectTimer = resetProjectTimer
    clock.resetProjectTimer()
  }
}

function selectTickField(fields: ReturnType<typeof stageFields>, scene: 'play' | 'title'): string {
  if (fields.has('hfr_tick')) return 'hfr_tick'
  if (scene === 'title' && fields.has('title_ticks')) return 'title_ticks'
  if (fields.has('stage_ticks')) return 'stage_ticks'
  return 'none'
}

// derive effective scheduler hz from the live vm framerate, pacer cap or measured display cadence
function resolveEffectiveHz(request: RateRequest, runtime: any): number {
  if (request.schedulingMode === 'synthetic-interval') {
    const actualFramerate = Number(runtime.frameLoop.framerate) || Math.min(SYNTHETIC_MAX_HZ, Math.max(1, request.targetHz))
    const intervalMs = Math.max(1, Math.floor(1000 / actualFramerate))
    return round2(1000 / intervalMs)
  }
  if (request.schedulingMode === 'display-raf-paced') {
    return Math.min(PACER_MAX_HZ, Math.max(PACER_MIN_HZ, Math.round(request.targetHz)))
  }
  return round2(request.effectiveHz > 0 ? request.effectiveHz : request.targetHz)
}

function startScheduling(request: RateRequest) {
  if (!activeScaffold || !activeDisplay) throw new Error('No archive loaded')
  const vm = activeScaffold.vm
  const runtime = vm.runtime
  const frameCap =
    request.schedulingMode === 'display-raf-paced'
      ? Math.min(PACER_MAX_HZ, Math.max(PACER_MIN_HZ, Math.round(request.targetHz)))
      : 0
  activeDisplay.apply({
    resolution: request.resolution,
    frameCap,
    scaling: 'fit',
    filter: 'sharp',
    scanlines: 0,
    stats: false,
  })
  vm.setTurboMode(false)
  if (request.schedulingMode === 'synthetic-interval') {
    vm.setFramerate(request.targetHz)
  } else {
    vm.setFramerate(0)
  }
  const effectiveHz = resolveEffectiveHz(request, runtime)
  // discard host setup time before the first measured frame, even when the stopped vm cached its last timestamp
  if (!runtime.frameLoop.running) {
    const fields = stageFields(vm)
    const clock = runtime.ioDevices.clock
    runtime.updateCurrentMSecs()
    clock.resetProjectTimer()
    if (fields.has('hfr_last_time')) fields.set('hfr_last_time', clock.projectTimer())
    vm.start()
  }

  return effectiveHz
}

// warm the requested scheduler and rendering path, then reset gameplay before measuring
async function warmRate(request: RateRequest) {
  const vm = activeScaffold.vm
  startScheduling(request)
  if (request.holdKey) vm.postIOData('keyboard', {key: request.holdKey, isDown: true})
  try {
    await new Promise(resolve => setTimeout(resolve, request.warmupMs))
  } finally {
    vm.runtime.frameLoop.stop()
    if (request.holdKey) vm.postIOData('keyboard', {key: request.holdKey, isDown: false})
  }
}

// sample normal-scheduling frame intervals & step durations at one target refresh rate
async function measureRate(request: RateRequest) {
  if (!activeScaffold || !activeDisplay) throw new Error('No archive loaded')
  const vm = activeScaffold.vm
  const runtime = vm.runtime
  const fields = stageFields(vm)
  const tickField = selectTickField(fields, request.scene)

  const effectiveHz = startScheduling(request)
  const budgetMs = 1000 / request.targetHz
  const effectiveBudgetMs = effectiveHz > 0 ? 1000 / effectiveHz : budgetMs
  const stepDurations: number[] = []
  let recording = false
  let simTicks = 0
  let tickResets = 0
  let prevSim = 0
  let maxCatchupTicks = 0
  let zeroTickFrames = 0
  let catchupFrames = 0
  let stepSumMs = 0
  let observation: Awaited<ReturnType<ReturnType<typeof observeSimulation>>>

  const origStep = runtime._step.bind(runtime)
  runtime._step = () => {
    const started = now()
    origStep()
    const elapsed = now() - started
    if (!recording) return
    stepDurations.push(elapsed)
    stepSumMs += elapsed
    if (tickField !== 'none') {
      const curSim = fields.num(tickField)
      if (prevSim >= 0 && curSim >= prevSim) {
        const delta = curSim - prevSim
        simTicks += delta
        if (delta === 0) zeroTickFrames++
        else if (delta > 1) catchupFrames++
        if (delta > maxCatchupTicks) maxCatchupTicks = delta
      } else tickResets++
      prevSim = curSim
    }
  }

  let heapStart = readBrowserHeap()
  let heapEnd = heapStart
  if (request.holdKey) vm.postIOData('keyboard', {key: request.holdKey, isDown: true})
  try {
    prevSim = tickField === 'none' ? 0 : fields.num(tickField)
    heapStart = readBrowserHeap()
    const finish = observeSimulation(runtime, request.scene, request.holdKey)
    recording = true
    await new Promise(resolve => setTimeout(resolve, request.sampleMs))
    recording = false
    observation = await finish()
    heapEnd = readBrowserHeap()
  } finally {
    runtime.frameLoop.stop()
    runtime._step = origStep
    if (request.holdKey) vm.postIOData('keyboard', {key: request.holdKey, isDown: false})
  }

  checkRenderer()
  const progress = simulationProgress(observation, request.sampleMs)
  const {draws, handoffs, hidden} = observation
  const frameIntervals = draws.slice(1).map((at, index) => at - draws[index])
  const durationMs = Math.round(progress.durationMs)
  const frames = stepDurations.length
  const achievedFps = durationMs > 0 ? round2((progress.renders * 1000) / durationMs) : 0
  const simTicksPerSec = durationMs > 0 ? round2((simTicks * 1000) / durationMs) : 0
  const overBudgetSteps = stepDurations.filter(ms => ms > budgetMs).length
  const overEffectiveBudgetSteps = stepDurations.filter(ms => ms > effectiveBudgetMs).length
  const droppedIntervals = frameIntervals.filter(ms => ms > budgetMs * 1.5).length
  const severeDroppedIntervals = frameIntervals.filter(ms => ms > budgetMs * 2).length
  const effectiveRateMatched = withinRateTolerance(effectiveHz, request.targetHz)
  const achievedRateMatched = withinRateTolerance(achievedFps, request.targetHz)
  const sustained = progress.passed && !tickResets && withinRateTolerance(simTicksPerSec, 60) && tickField === 'hfr_tick' &&
    withinRateTolerance(frames * 1000 / durationMs, request.targetHz)
  const rateMatched = sustained && effectiveRateMatched && achievedRateMatched
  const canvas: HTMLCanvasElement | null = activeScaffold._canvas ?? document.querySelector('#app canvas')
  const rect = (canvas ?? document.getElementById('app'))?.getBoundingClientRect()

  const stepStats = timingStats(stepDurations)
  const headroomPassed = rateMatched && stepStats.p95Ms <= budgetMs

  return {
    targetHz: request.targetHz,
    effectiveHz,
    rateMatched,
    headroomPassed,
    budgetMs: round3(budgetMs),
    schedulingMode: request.schedulingMode,
    resolution: request.resolution,
    cssWidth: rect ? round2(rect.width) : 0,
    cssHeight: rect ? round2(rect.height) : 0,
    viewportWidth: window.innerWidth,
    viewportHeight: window.innerHeight,
    backingWidth: canvas?.width ?? 0,
    backingHeight: canvas?.height ?? 0,
    warmupMs: request.warmupMs,
    sampleMs: request.sampleMs,
    durationMs,
    frames,
    achievedFps,
    frameIntervalMs: timingStats(frameIntervals),
    stepDurationMs: stepStats,
    overBudgetSteps,
    overBudgetShare: frames > 0 ? round3(overBudgetSteps / frames) : 0,
    droppedIntervals,
    handoffs,
    progress,
    hidden: hidden || !canvas?.isConnected || runtime.renderer.gl.canvas !== canvas,
    glRenderer: readGlRenderer(runtime.renderer?.gl),
    tickResets,
    simTicks,
    simTicksPerSec,
    maxCatchupTicks,
    tickField,
    pacingDiagnostics: {
      runtimeFramerate: Number(runtime.frameLoop.framerate) || 0,
      effectiveBudgetMs: round3(effectiveBudgetMs),
      effectiveRateMatched,
      achievedRateMatched,
      effectiveDeltaPct: request.targetHz > 0 ? round2(((effectiveHz - request.targetHz) / request.targetHz) * 100) : 0,
      achievedDeltaPct: request.targetHz > 0 ? round2(((achievedFps - request.targetHz) / request.targetHz) * 100) : 0,
      overEffectiveBudgetSteps,
      severeDroppedIntervals,
      zeroTickFrames,
      catchupFrames,
      stepSharePct: durationMs > 0 ? round2((stepSumMs / durationMs) * 100) : 0,
      jsHeapStartBytes: heapStart.jsHeapUsedBytes ?? null,
      jsHeapEndBytes: heapEnd.jsHeapUsedBytes ?? null,
      jsHeapDeltaBytes:
        typeof heapStart.jsHeapUsedBytes === 'number' && typeof heapEnd.jsHeapUsedBytes === 'number'
          ? heapEnd.jsHeapUsedBytes - heapStart.jsHeapUsedBytes
          : null,
    },
  }
}

;(window as any).capacityHarness = Object.freeze({
  ready: true,
  probeDisplay,
  loadArchive,
  enterScene,
  warmRate,
  measureRate,
})
