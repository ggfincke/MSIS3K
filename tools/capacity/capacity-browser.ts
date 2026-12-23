// tools/capacity/capacity-browser.ts
// browser-side hfr benchmark harness bundled for playwright: display probe, cold/warm load, isolated scene reset & frame timing

import {
  PACER_MIN_HZ,
  PACER_MAX_HZ,
  SYNTHETIC_MAX_HZ,
  computeDisplayProbeMetrics,
  createCapacityDisplay,
  navigateVmScene,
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
  if (!gl) return null
  const info = gl.getExtension('WEBGL_debug_renderer_info')
  if (info) return String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL))
  return String(gl.getParameter(gl.RENDERER))
}

function probeGlRenderer(): string | null {
  if (activeScaffold?.vm?.runtime?.renderer?.gl) {
    return readGlRenderer(activeScaffold.vm.runtime.renderer.gl)
  }
  const canvas = document.createElement('canvas')
  const gl = canvas.getContext('webgl2') ?? canvas.getContext('webgl')
  const name = readGlRenderer(gl)
  gl?.getExtension('WEBGL_lose_context')?.loseContext()
  return name
}

// measure browser requestAnimationFrame cadence using elapsed span while retaining interval distribution
async function probeDisplay(durationMs = 750) {
  const timestamps: number[] = []
  await new Promise<void>(resolve => {
    let start = 0
    const tick = (ts: number) => {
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
    measuredDisplayHz: probe.measuredDisplayHz,
    displayProbeSpanMs: probe.elapsedSpanMs,
    displayProbeMeanMs: probe.stats.samples > 0 ? probe.stats.meanMs : null,
    displayProbeSamples: probe.stats.samples,
    displayProbeP50Ms: probe.stats.samples > 0 ? probe.stats.p50Ms : null,
    displayProbeP95Ms: probe.stats.samples > 0 ? probe.stats.p95Ms : null,
    screenWidth: window.screen.width,
    screenHeight: window.screen.height,
    devicePixelRatio: window.devicePixelRatio || 1,
    glRenderer: null as string | null,
  }
}

// snapshot post-load scalars, writable lists, sprite transforms & zone count so each rate resets independently
async function captureInitialSnapshot(vm: any, loadStart: number, snapshotStart: number): Promise<SnapshotCaptureResult> {
  const originalTargets = (vm.runtime.targets as Array<any>).filter(target => Boolean(target.isOriginal))
  const writtenLists = new Set<string>()
  let zoneReceivers = 0
  let simTargets = 0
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
    if (typeof target.getName === 'function' && /Simulation$/.test(target.getName())) simTargets++
    let hasZoneEnter = false
    const blocks = target.blocks?._blocks
    if (blocks) {
      for (const blockId in blocks) {
        if (!Object.prototype.hasOwnProperty.call(blocks, blockId)) continue
        const block = blocks[blockId]
        blocksScanned++
        if (block) {
          if (LIST_WRITES.has(block.opcode)) {
            const listField = block.fields?.LIST
            if (listField?.id) writtenLists.add(String(listField.id))
            if (listField?.value) writtenLists.add(String(listField.value))
          } else if (block.opcode === 'event_whenbroadcastreceived' && block.fields?.BROADCAST_OPTION?.value === 's3k_zone_enter') {
            hasZoneEnter = true
          }
        }
        if ((blocksScanned & SNAPSHOT_BLOCK_CHECK_MASK) === 0) {
          await maybeReportAndYield('scan-blocks', ti + 1)
        }
      }
    }
    if (hasZoneEnter) zoneReceivers++
    await maybeReportAndYield('scan-blocks', ti + 1)
  }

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
  const zoneCount = zoneReceivers > 0 ? zoneReceivers : Math.max(1, simTargets)
  return {
    snapshot: {zoneCount, targets},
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
    return await navigateVmScene(vm, request, {
      zoneCount: initialSnapshot.zoneCount,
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
  const frameIntervals: number[] = []
  const stepDurations: number[] = []
  let recording = false
  let lastStart = 0
  let simStart = 0
  let prevSim = 0
  let maxCatchupTicks = 0
  let zeroTickFrames = 0
  let catchupFrames = 0
  let stepSumMs = 0
  let recordBegan = 0

  const origStep = runtime._step.bind(runtime)
  runtime._step = () => {
    const started = now()
    origStep()
    const elapsed = now() - started
    if (!recording) return
    if (lastStart > 0) frameIntervals.push(started - lastStart)
    lastStart = started
    stepDurations.push(elapsed)
    stepSumMs += elapsed
    if (tickField !== 'none') {
      const curSim = fields.num(tickField)
      if (prevSim >= 0 && curSim >= prevSim) {
        const delta = curSim - prevSim
        if (delta === 0) zeroTickFrames++
        else if (delta > 1) catchupFrames++
        if (delta > maxCatchupTicks) maxCatchupTicks = delta
      }
      prevSim = curSim
    }
  }

  let heapStart = readBrowserHeap()
  let heapEnd = heapStart
  if (request.holdKey) vm.postIOData('keyboard', {key: request.holdKey, isDown: true})
  try {
    simStart = tickField === 'none' ? 0 : fields.num(tickField)
    prevSim = simStart
    heapStart = readBrowserHeap()
    recordBegan = now()
    recording = true
    await new Promise(resolve => setTimeout(resolve, request.sampleMs))
    recording = false
    heapEnd = readBrowserHeap()
  } finally {
    runtime.frameLoop.stop()
    runtime._step = origStep
    if (request.holdKey) vm.postIOData('keyboard', {key: request.holdKey, isDown: false})
  }

  checkRenderer()
  if (String(fields.read('mode')) !== request.scene || fields.num('paused') > 0) {
    throw new Error('Sample left the requested scene or paused')
  }
  const durationMs = Math.round(now() - recordBegan)
  const simEnd = tickField === 'none' ? 0 : fields.num(tickField)
  const simTicks = tickField === 'none' ? 0 : Math.max(0, simEnd - simStart)
  const frames = stepDurations.length
  const achievedFps = durationMs > 0 ? round2((frames * 1000) / durationMs) : 0
  const simTicksPerSec = durationMs > 0 ? round2((simTicks * 1000) / durationMs) : 0
  const overBudgetSteps = stepDurations.filter(ms => ms > budgetMs).length
  const overEffectiveBudgetSteps = stepDurations.filter(ms => ms > effectiveBudgetMs).length
  const droppedIntervals = frameIntervals.filter(ms => ms > budgetMs * 1.5).length
  const severeDroppedIntervals = frameIntervals.filter(ms => ms > budgetMs * 2).length
  const effectiveRateMatched = withinRateTolerance(effectiveHz, request.targetHz)
  const achievedRateMatched = withinRateTolerance(achievedFps, request.targetHz)
  const rateMatched = frames > 0 && effectiveRateMatched && achievedRateMatched
  const canvas: HTMLCanvasElement | null = activeScaffold._canvas ?? document.querySelector('#app canvas')
  const rect = (canvas ?? document.getElementById('app'))?.getBoundingClientRect()

  const stepStats = timingStats(stepDurations)
  const headroomPassed = frames > 0 && stepStats.p95Ms <= budgetMs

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
  probeGlRenderer,
  loadArchive,
  enterScene,
  warmRate,
  measureRate,
})
