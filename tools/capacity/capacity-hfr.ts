// tools/capacity/capacity-hfr.ts
// playwright hfr benchmark runner: bounded archive validation, cold/warm transfer accounting, isolated per-rate normal scheduling & guarded cleanup

import {launchServer} from '../verify/browser.ts'
import {isDeepStrictEqual, promisify} from 'node:util'
import {PACER_MIN_HZ, PACER_MAX_HZ, SYNTHETIC_MAX_HZ, hardwareRenderer, physicalEvidenceValid, withinRateTolerance, RATE_TOLERANCE} from './capacity-rates.ts'
import {createServer} from 'node:http'
import type {Socket} from 'node:net'
import {readdir, readFile, realpath} from 'node:fs/promises'
import {readBoundedFile} from './capacity-inputs.ts'
import {readFileSync} from 'node:fs'
import {createRequire} from 'node:module'
import {execFile, execFileSync} from 'node:child_process'
import {basename, dirname, join, resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {media, toolkit} from '../core/toolkit.mjs'
import {ARCHIVE_LIMITS, RESOURCE_PROFILE} from '../core/limits.mjs'
import {extensionResources} from '../core/turbowarp-extensions.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import type {
  DisplayEnvironment,
  DisplayRequest,
  GpuProbeMeta,
  GpuSample,
  HfrReport,
  HfrSceneConfig,
  LoadPhaseReport,
  ProcessMemoryByType,
  PhysicalMonitor,
  ProcessMemorySnapshot,
  RateRunReport,
  RenderBackend,
  SchedulingMode,
} from './capacity-types.ts'

export interface HfrRunOptions {
  archivePath: string
  expectedSha256: string
  archiveBytes?: Buffer
  archiveSettings?: Record<string, any> | null
  rates: number[]
  warmRuns: number
  loadTimeoutMs?: number
  loadDiagnostics?: boolean
  warmupMs: number
  sampleMs: number
  display: DisplayRequest
  headed: boolean
  swiftshader: boolean
  allowSyntheticFallback: boolean
  enableGpuProbe: boolean
  scene: Omit<HfrSceneConfig, 'zoneIndex'> & {zoneIndex?: number}
  browserChannel?: string
}

interface ArchiveTransferStats {
  requests: number
  revalidated: number
  fullResponses: number
  transferredBytes: number
}

interface HarnessPageHandle {
  page: any
  cdp: any
  errors: string[]
  crashed: Promise<never>
  isCrashed: () => boolean
  setProgressListener: (listener: ((event: Record<string, any>) => void) | null) => void
}

interface RateSchedulePlan {
  targetHz: number
  schedulingMode: SchedulingMode
  displayMode: 'physical-display' | 'synthetic'
  effectiveHz: number
  note: string | null
}

const require = createRequire(join(toolkit, 'package.json'))
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
const MAC = process.platform === 'darwin'
const SHA256_RE = /^[0-9a-f]{64}$/
const LAUNCH_TIMEOUT_MS = 60_000
const CONTEXT_TIMEOUT_MS = 30_000
const PAGE_OPEN_TIMEOUT_MS = 60_000
const PROBE_TIMEOUT_MS = 15_000
const SCENE_TIMEOUT_MS = 90_000
const RATE_GRACE_MS = 30_000
const CDP_TIMEOUT_MS = 30_000
const CLOSE_TIMEOUT_MS = 15_000
const SERVER_CLOSE_TIMEOUT_MS = 5_000
const LOAD_HEARTBEAT_MS = 15_000
const LOAD_PROGRESS_MAX_HOST_EVENTS = 256
const TERMINATE_JS_TIMEOUT_MS = 1_500
const ABORT_PAGE_CLOSE_TIMEOUT_MS = 5_000
const ABORT_DETACH_TIMEOUT_MS = 1_500
const KILL_TIMEOUT_MS = 5_000
const LOAD_STAGE_ORDER = ['fetch', 'unzip-parse', 'deserialize', 'install', 'snapshot', 'compile-all'] as const
const FOOTPRINT_METHOD = MAC
  ? 'macOS ps rss + footprint(1) phys_footprint across browser/renderer/gpu processes'
  : 'linux /proc VmRSS + /proc smaps_rollup Pss+SwapPss (no vram; rssFallbackCount tracks processes without PSS) across browser/renderer/gpu processes'

const GL_FLAGS: Record<RenderBackend, string[]> = {
  metal: ['--use-angle=metal', '--ignore-gpu-blocklist', '--enable-gpu'],
  'gl-egl': ['--use-gl=angle', '--use-angle=gl-egl', '--ignore-gpu-blocklist', '--enable-gpu'],
  swiftshader: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
}

const HTML =
  '<!doctype html><html lang="en"><meta charset="utf-8"><title>MSIS3 HFR capacity</title>' +
  '<style>html,body{margin:0;background:#000;overflow:hidden}#player{position:relative}#stats{display:none}</style>' +
  '<div id="player"><div id="app"></div><div id="stats"></div></div>' +
  '<script type="module" src="/capacity-browser.js"></script></html>'

function progress(stage: string) {
  process.stderr.write(new Date().toISOString() + ' ' + stage + '\n')
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

function round2(value: number): number {
  return Math.round(value * 100) / 100
}

function fmtMiB(bytes: number): string {
  return (bytes / 1048576).toFixed(1) + ' MiB'
}

function fmtSignedPct(pct: number): string {
  return (pct >= 0 ? '+' : '') + pct.toFixed(2) + '%'
}

function formatProcessMemoryDiag(
  mem: ProcessMemorySnapshot,
  before?: ProcessMemorySnapshot | null,
  gpu?: GpuSample | null,
  jsHeap?: {usedSize?: number; totalSize?: number} | null,
): string {
  const parts: string[] = []
  if (jsHeap && typeof jsHeap.usedSize === 'number') {
    parts.push(
      'heap=' +
        fmtMiB(jsHeap.usedSize) +
        (typeof jsHeap.totalSize === 'number' ? '/' + fmtMiB(jsHeap.totalSize) : ''),
    )
  }
  const rssDelta = before
    ? ' (' + (mem.rssBytes >= before.rssBytes ? '+' : '') + fmtMiB(mem.rssBytes - before.rssBytes) + ')'
    : ''
  const fpDelta = before
    ? ' (' + (mem.footprintBytes >= before.footprintBytes ? '+' : '') + fmtMiB(mem.footprintBytes - before.footprintBytes) + ')'
    : ''
  parts.push('rss=' + fmtMiB(mem.rssBytes) + rssDelta)
  parts.push(
    'fp=' +
      fmtMiB(mem.footprintBytes) +
      fpDelta +
      (mem.rssFallbackCount > 0 ? '[rssFallback=' + mem.rssFallbackCount + ']' : ''),
  )
  parts.push(
    'procs=' +
      mem.processCount +
      '(b=' +
      fmtMiB(mem.rssByType.browser) +
      ' r=' +
      fmtMiB(mem.rssByType.renderer) +
      ' g=' +
      fmtMiB(mem.rssByType['gpu-process']) +
      (mem.rssByType.other > 0 ? ' o=' + fmtMiB(mem.rssByType.other) : '') +
      ')',
  )
  if (gpu?.vramUsedBytes != null) {
    parts.push(
      'vram=' +
        fmtMiB(gpu.vramUsedBytes) +
        (gpu.gpuUtilPercent != null ? ' gpu=' + gpu.gpuUtilPercent + '%' : ''),
    )
  }
  return parts.join(' ')
}

function formatCompletedStages(completed: Record<string, number>): string {
  const items: string[] = []
  for (const stage of LOAD_STAGE_ORDER) {
    if (typeof completed[stage] === 'number') items.push(stage + '=' + completed[stage] + 'ms')
  }
  return items.length > 0 ? items.join(' ') : 'none'
}

// summarize browser-reported counters & heap for one incremental load stage event
function formatLoadStageDetail(event: Record<string, any> | null): string {
  if (!event) return ''
  const parts: string[] = []
  if (typeof event.detail === 'string' && event.detail) parts.push(event.detail)
  if (typeof event.bytes === 'number') parts.push('bytes=' + fmtMiB(event.bytes))
  if (event.stage === 'unzip-parse' || event.stage === 'deserialize') {
    if (typeof event.expectedTargets === 'number') parts.push('targets=' + event.expectedTargets)
    if (typeof event.assetRequestsStarted === 'number' || typeof event.assetRequestsCompleted === 'number') {
      const done = Number(event.assetRequestsCompleted) || 0
      const started = Number(event.assetRequestsStarted) || 0
      const exp =
        typeof event.expectedCostumes === 'number' || typeof event.expectedSounds === 'number'
          ? '/' + ((Number(event.expectedCostumes) || 0) + (Number(event.expectedSounds) || 0))
          : ''
      const fail = typeof event.assetRequestsFailed === 'number' && event.assetRequestsFailed > 0 ? ' fail=' + event.assetRequestsFailed : ''
      parts.push('requests=' + done + '/' + started + exp + fail)
    }
    if (typeof event.assetsCreated === 'number') parts.push('assets=' + event.assetsCreated)
    if (typeof event.bitmapSkins === 'number' || typeof event.svgSkins === 'number') {
      const skins = (Number(event.bitmapSkins) || 0) + (Number(event.svgSkins) || 0)
      const exp = typeof event.expectedCostumes === 'number' ? '/' + event.expectedCostumes : ''
      parts.push('skins=' + skins + exp)
    } else if (typeof event.expectedCostumes === 'number') {
      parts.push('costumes=' + event.expectedCostumes)
    }
    if (typeof event.soundsDecoded === 'number' || typeof event.soundsStarted === 'number') {
      const exp = typeof event.expectedSounds === 'number' ? '/' + event.expectedSounds : ''
      parts.push('sounds=' + (Number(event.soundsDecoded) || 0) + '/' + (Number(event.soundsStarted) || 0) + exp)
    } else if (typeof event.expectedSounds === 'number') {
      parts.push('sounds=' + event.expectedSounds)
    }
    if (typeof event.zipReadsStarted === 'number' && event.zipReadsStarted > 0) {
      const regex = typeof event.zipRegexFallbacks === 'number' && event.zipRegexFallbacks > 0 ? ' regex=' + event.zipRegexFallbacks : ''
      const readMiB = typeof event.zipReadBytes === 'number' && event.zipReadBytes > 0 ? ' ' + fmtMiB(event.zipReadBytes) : ''
      parts.push('zip=' + (Number(event.zipReadsCompleted) || 0) + '/' + event.zipReadsStarted + regex + readMiB)
    }
    if (typeof event.imageDecodesStarted === 'number' && event.imageDecodesStarted > 0) {
      const fail = typeof event.imageDecodesFailed === 'number' && event.imageDecodesFailed > 0 ? ' fail=' + event.imageDecodesFailed : ''
      const maxMs = typeof event.maxImageDecodeMs === 'number' && event.maxImageDecodeMs > 0 ? ' max=' + event.maxImageDecodeMs + 'ms' : ''
      parts.push('img=' + (Number(event.imageDecodesCompleted) || 0) + '/' + event.imageDecodesStarted + fail + maxMs)
    }
    if (typeof event.resolution1Encodes === 'number' && event.resolution1Encodes > 0) {
      parts.push('res1=' + event.resolution1Encodes + '(' + (Number(event.resolution1EncodeMs) || 0) + 'ms)')
    }
    if (event.milestonesMs && typeof event.milestonesMs === 'object') {
      const m = event.milestonesMs
      const msParts: string[] = []
      if (typeof m.firstRequest === 'number') msParts.push('req=' + m.firstRequest + 'ms')
      if (typeof m.requestsQueued === 'number') msParts.push('queued=' + m.requestsQueued + 'ms')
      if (typeof m.firstAsset === 'number') msParts.push('asset=' + m.firstAsset + 'ms')
      if (typeof m.firstSkin === 'number') msParts.push('skin=' + m.firstSkin + 'ms')
      if (typeof m.firstComplete === 'number') msParts.push('done1=' + m.firstComplete + 'ms')
      if (msParts.length > 0) parts.push('m=[' + msParts.join(' ') + ']')
    }
  } else if (event.stage === 'install') {
    if (typeof event.targetsInstalled === 'number') {
      const exp = typeof event.expectedTargets === 'number' ? '/' + event.expectedTargets : ''
      parts.push('targets=' + event.targetsInstalled + exp)
    } else if (typeof event.targets === 'number') {
      parts.push('targets=' + event.targets)
    }
    if (typeof event.extensionsLoading === 'number' && event.extensionsLoading > 0) {
      parts.push('ext=' + (Number(event.extensionsLoaded) || 0) + '/' + event.extensionsLoading)
    }
    if (typeof event.currentExtension === 'string' && event.currentExtension) {
      parts.push('extUrl=' + event.currentExtension)
    }
  } else if (event.stage === 'snapshot') {
    if (typeof event.targets === 'number') {
      const exp = typeof event.expectedTargets === 'number' ? '/' + event.expectedTargets : ''
      parts.push('targets=' + event.targets + exp)
    }
    if (typeof event.zoneCount === 'number') parts.push('zones=' + event.zoneCount)
    if (typeof event.blocksScanned === 'number') parts.push('blocks=' + event.blocksScanned)
    if (typeof event.scalars === 'number') parts.push('scalars=' + event.scalars)
    if (typeof event.writableLists === 'number') {
      parts.push('lists=' + event.writableLists + '(' + (Number(event.writableListItems) || 0) + ' items)')
    }
    if (typeof event.yields === 'number' && event.yields > 0) {
      parts.push('yields=' + event.yields + '(' + (Number(event.yieldMs) || 0) + 'ms)')
    }
  } else if (event.stage === 'compile-all') {
    if (typeof event.scripts === 'number' && typeof event.totalScripts === 'number') {
      const pct = event.totalScripts > 0 ? ((event.scripts / event.totalScripts) * 100).toFixed(1) + '%' : '100.0%'
      parts.push('scripts=' + event.scripts + '/' + event.totalScripts + '(' + pct + ')')
    }
    if (typeof event.functions === 'number') parts.push('funcs=' + event.functions)
    if (typeof event.totalChars === 'number') parts.push('chars=' + event.totalChars)
    if (typeof event.largestChars === 'number' && event.largestChars > 0) {
      parts.push(
        'largest=' +
          event.largestChars +
          (typeof event.largestName === 'string' && event.largestName ? '(' + event.largestName + ')' : ''),
      )
    }
    if (typeof event.errors === 'number' && event.errors > 0) parts.push('errors=' + event.errors)
    if (typeof event.target === 'string' && event.target) parts.push('target=' + JSON.stringify(event.target))
    if (typeof event.slowestScriptMs === 'number' && event.slowestScriptMs >= 50) {
      parts.push(
        'slowest=' +
          event.slowestScriptMs +
          'ms' +
          (typeof event.slowestTarget === 'string' && event.slowestTarget ? '(' + event.slowestTarget + ')' : ''),
      )
    }
    if (typeof event.yields === 'number' && event.yields > 0) {
      parts.push('yields=' + event.yields + '(' + (Number(event.yieldMs) || 0) + 'ms)')
    }
  }
  if (typeof event.jsHeapUsedBytes === 'number') {
    parts.push(
      'jsHeap=' +
        fmtMiB(event.jsHeapUsedBytes) +
        (typeof event.jsHeapTotalBytes === 'number' ? '/' + fmtMiB(event.jsHeapTotalBytes) : ''),
    )
  }
  return parts.join(' ')
}

function formatRateDiagnostics(
  plan: RateSchedulePlan,
  rateMetrics: any,
  pacingDiagnostics: Record<string, any> | undefined,
  processMemory: ProcessMemorySnapshot,
  gpu: GpuSample | null,
  heap: {usedSize: number; totalSize: number},
): string {
  const pd = pacingDiagnostics
  const effStatus = pd ? fmtSignedPct(pd.effectiveDeltaPct) + ' ' + (pd.effectiveRateMatched ? 'ok' : 'FAIL') : '-'
  const achStatus = pd ? fmtSignedPct(pd.achievedDeltaPct) + ' ' + (pd.achievedRateMatched ? 'ok' : 'FAIL') : '-'
  const fi = rateMetrics.frameIntervalMs
  const sd = rateMetrics.stepDurationMs
  const heapDelta =
    typeof pd?.jsHeapDeltaBytes === 'number'
      ? ' sampleHeapDelta=' + (pd.jsHeapDeltaBytes >= 0 ? '+' : '') + fmtMiB(pd.jsHeapDeltaBytes)
      : ''
  return (
    `rate ${plan.targetHz} Hz done [${plan.displayMode}/${plan.schedulingMode}]: ` +
    `eff=${rateMetrics.effectiveHz}Hz (${effStatus}) ach=${rateMetrics.achievedFps}fps (${achStatus}) ` +
    `matched=${rateMetrics.rateMatched} steps=${rateMetrics.frames} renders=${rateMetrics.progress.renders}/${rateMetrics.durationMs}ms ` +
    `frame=${fi.p50Ms}/${fi.p95Ms}/${fi.p99Ms}/${fi.maxMs}ms ` +
    `step=${sd.p50Ms}/${sd.p95Ms}/${sd.maxMs}ms ` +
    `over=${rateMetrics.overBudgetSteps}(eff=${pd?.overEffectiveBudgetSteps ?? '-'}) ` +
    `drop1.5x=${rateMetrics.droppedIntervals} drop2x=${pd?.severeDroppedIntervals ?? '-'} ` +
    `cpu=${pd?.stepSharePct ?? '-'}% ` +
    `sim=${rateMetrics.simTicksPerSec}/s(0tick=${pd?.zeroTickFrames ?? '-'} catchup=${pd?.catchupFrames ?? '-'} max=${rateMetrics.maxCatchupTicks})${heapDelta} | ` +
    formatProcessMemoryDiag(processMemory, null, gpu, heap)
  )
}


function sha256(bytes: Buffer): string {
  return createHash('sha256').update(bytes).digest('hex')
}

function median(values: number[]): number | null {
  if (values.length === 0) return null
  const sorted = values.slice().sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[mid] : Math.round((sorted[mid - 1] + sorted[mid]) / 2)
}

function emptyByType(): ProcessMemoryByType {
  return {browser: 0, renderer: 0, 'gpu-process': 0, other: 0}
}

function etagMatches(header: string | string[] | undefined, etag: string): boolean {
  if (!header) return false
  const raw = Array.isArray(header) ? header.join(',') : header
  return raw
    .split(',')
    .map(tag => tag.trim())
    .some(tag => tag === '*' || tag === etag || tag === 'W/' + etag)
}

// read one process's rss and footprint (pss+swappss on linux w/ explicit rss fallback flag, phys_footprint on macos)
function readProcessMemory(pid: number): {rss: number; footprint: number; rssFallback: boolean} {
  if (MAC) {
    let rss = 0
    let footprint = 0
    try {
      const kb = Number(
        execFileSync('ps', ['-o', 'rss=', '-p', String(pid)], {timeout: 3000, stdio: ['ignore', 'pipe', 'ignore']})
          .toString()
          .trim(),
      )
      if (Number.isFinite(kb)) rss = Math.round(kb * 1024)
    } catch {}
    try {
      const unit: Record<string, number> = {KB: 1024, MB: 1048576, GB: 1073741824}
      const match = execFileSync('footprint', [String(pid)], {timeout: 3000, stdio: ['ignore', 'pipe', 'ignore']})
        .toString()
        .match(/Footprint: ([\d.]+) (KB|MB|GB)/)
      if (match) footprint = Math.round(Number(match[1]) * unit[match[2]])
    } catch {}
    return {rss, footprint, rssFallback: false}
  }
  let rss = 0
  let footprint = 0
  let havePss = false
  try {
    const status = readFileSync('/proc/' + pid + '/status', 'utf8')
    const match = status.match(/^VmRSS:\s+(\d+) kB/m)
    if (match) rss = Number(match[1]) * 1024
  } catch {}
  try {
    const rollup = readFileSync('/proc/' + pid + '/smaps_rollup', 'utf8')
    const pssMatch = rollup.match(/^Pss:\s+(\d+) kB/m)
    const swapMatch = rollup.match(/^SwapPss:\s+(\d+) kB/m)
    if (pssMatch || swapMatch) {
      footprint = (Number(pssMatch?.[1] ?? 0) + Number(swapMatch?.[1] ?? 0)) * 1024
      havePss = true
    }
  } catch {}
  const rssFallback = !havePss && rss > 0
  return {rss, footprint: havePss ? footprint : rss, rssFallback}
}

// list chromium descendant processes owned by rootPid (or chromium direct children of this node process)
function listBrowserDescendants(rootPid: number): Array<{pid: number; type: keyof ProcessMemoryByType}> {
  let lines: string[] = []
  try {
    lines = execFileSync('ps', ['-axww', '-o', 'pid=,ppid=,command='], {
      maxBuffer: 8 * 1024 * 1024,
      timeout: 3000,
      stdio: ['ignore', 'pipe', 'ignore'],
    })
      .toString()
      .trim()
      .split('\n')
  } catch {
    return []
  }
  const byParent = new Map<number, Array<{pid: number; type: keyof ProcessMemoryByType}>>()
  for (const line of lines) {
    const match = line.trim().match(/^(\d+)\s+(\d+)\s+(.*)$/)
    if (!match) continue
    const pid = Number(match[1])
    const ppid = Number(match[2])
    const cmd = match[3]
    const rawType = cmd.match(/--type=([a-z-]+)/)?.[1]
    const type: keyof ProcessMemoryByType =
      rawType === 'renderer' || rawType === 'gpu-process' ? rawType : rawType ? 'other' : 'browser'
    const list = byParent.get(ppid)
    if (list) list.push({pid, type})
    else byParent.set(ppid, [{pid, type}])
  }
  const found: Array<{pid: number; type: keyof ProcessMemoryByType}> = [{pid: rootPid, type: 'browser'}]
  const seen = new Set<number>()
  const walk = (pid: number) => {
    for (const child of byParent.get(pid) ?? []) {
      if (child.pid === process.pid || seen.has(child.pid)) continue
      seen.add(child.pid)
      found.push(child)
      walk(child.pid)
    }
  }
  walk(rootPid)
  return found
}

// sum rss, footprint & pss-to-rss fallback count for this benchmark browser and its descendants
export function snapshotProcessMemory(browserPid: number): ProcessMemorySnapshot {
  const rssByType = emptyByType()
  const footprintByType = emptyByType()
  let processCount = 0
  let rssFallbackCount = 0
  for (const child of listBrowserDescendants(browserPid)) {
    const mem = readProcessMemory(child.pid)
    rssByType[child.type] += mem.rss
    footprintByType[child.type] += mem.footprint
    if (mem.rssFallback) rssFallbackCount++
    processCount++
  }
  const rssBytes = rssByType.browser + rssByType.renderer + rssByType['gpu-process'] + rssByType.other
  const footprintBytes =
    footprintByType.browser + footprintByType.renderer + footprintByType['gpu-process'] + footprintByType.other
  return {rssBytes, footprintBytes, rssByType, footprintByType, processCount, rssFallbackCount}
}

// use only the child retained by playwright, never a pid from a stale memory sample
export async function killBenchmarkBrowser(server: any) {
  const child = server.process?.()
  const exited = () => child && (child.exitCode != null || child.signalCode != null)
  if (exited()) return
  try {
    await boundedPhase(server.kill(), 'browser process termination', KILL_TIMEOUT_MS, {progressIntervalMs: 0})
  } catch (error) {
    if (!child) throw error
    if (!exited()) child.kill('SIGKILL')
  }
  if (!child) throw new Error('Benchmark browser exit unconfirmed')
  if (exited()) return
  let onExit: () => void
  const termination = new Promise<void>(resolve => {
    onExit = resolve
    child.once('exit', onExit)
  })
  try {
    await boundedPhase(termination, 'browser exit', KILL_TIMEOUT_MS, {progressIntervalMs: 0})
  } finally {
    child.off('exit', onExit!)
  }
  if (!exited()) throw new Error('Benchmark browser exit unconfirmed')
}

export function queryNvidiaSmi(): GpuSample | null {
  try {
    const out = execFileSync(
      'nvidia-smi',
      [
        '--query-gpu=name,memory.used,memory.total,utilization.gpu,utilization.memory,temperature.gpu',
        '--format=csv,noheader,nounits',
      ],
      {stdio: ['ignore', 'pipe', 'ignore'], timeout: 2000},
    )
      .toString()
      .trim()
      .split('\n')[0]
    if (!out) return null
    const [name, usedMiB, totalMiB, gpuUtil, memUtil, temp] = out.split(',').map(part => part.trim())
    const num = (value: string) => (Number.isFinite(Number(value)) ? Number(value) : null)
    const used = num(usedMiB)
    const total = num(totalMiB)
    return {
      source: 'nvidia-smi',
      name: name || null,
      vramUsedBytes: used !== null ? Math.round(used * 1048576) : null,
      vramTotalBytes: total !== null ? Math.round(total * 1048576) : null,
      gpuUtilPercent: num(gpuUtil),
      memUtilPercent: num(memUtil),
      temperatureC: num(temp),
    }
  } catch {
    return null
  }
}

async function queryDrmSysfs(): Promise<GpuSample | null> {
  if (process.platform !== 'linux') return null
  try {
    const cards = (await readdir('/sys/class/drm')).filter(name => /^card\d+$/.test(name)).sort()
    for (const card of cards) {
      const base = join('/sys/class/drm', card, 'device')
      try {
        const used = Number(readFileSync(join(base, 'mem_info_vram_used'), 'utf8').trim())
        const total = Number(readFileSync(join(base, 'mem_info_vram_total'), 'utf8').trim())
        if (!Number.isFinite(used)) continue
        let util: number | null = null
        try {
          const busy = Number(readFileSync(join(base, 'gpu_busy_percent'), 'utf8').trim())
          if (Number.isFinite(busy)) util = busy
        } catch {}
        return {
          source: 'drm-sysfs',
          name: card,
          vramUsedBytes: used,
          vramTotalBytes: Number.isFinite(total) ? total : null,
          gpuUtilPercent: util,
          memUtilPercent: null,
          temperatureC: null,
        }
      } catch {}
    }
  } catch {}
  return null
}

// probe once for optional hardware gpu telemetry (nvidia-smi or linux drm sysfs)
async function detectGpuProbe(enabled: boolean): Promise<{meta: GpuProbeMeta; sample: () => Promise<GpuSample | null>}> {
  if (!enabled) {
    return {
      meta: {available: false, source: null, name: null, vramTotalBytes: null, note: 'gpu probe disabled by flag'},
      sample: async () => null,
    }
  }
  const nv = queryNvidiaSmi()
  if (nv) {
    return {
      meta: {
        available: true,
        source: 'nvidia-smi',
        name: nv.name,
        vramTotalBytes: nv.vramTotalBytes,
        note: 'host-level nvidia-smi telemetry (vram/util reflects whole gpu)',
      },
      sample: async () => queryNvidiaSmi(),
    }
  }
  const drm = await queryDrmSysfs()
  if (drm) {
    return {
      meta: {
        available: true,
        source: 'drm-sysfs',
        name: drm.name,
        vramTotalBytes: drm.vramTotalBytes,
        note: 'host-level linux drm sysfs vram telemetry',
      },
      sample: () => queryDrmSysfs(),
    }
  }
  return {
    meta: {
      available: false,
      source: null,
      name: null,
      vramTotalBytes: null,
      note: 'no host gpu telemetry tool detected (nvidia-smi / drm sysfs unavailable); webgl renderer & gpu-process memory still recorded',
    },
    sample: async () => null,
  }
}

// bundle tools/capacity/capacity-browser.ts on demand using toolkit esbuild
async function bundleBrowserHarness(): Promise<Uint8Array> {
  const {build} = require('esbuild')
  const built = await build({
    entryPoints: [join(root, 'tools/capacity/capacity-browser.ts')],
    bundle: true,
    write: false,
    format: 'esm',
    platform: 'browser',
    target: 'es2022',
    nodePaths: [join(toolkit, 'node_modules')],
    external: ['node:*'],
    logLevel: 'silent',
  })
  return built.outputFiles[0].contents
}

// start a loopback server serving the harness, allowlisted extensions & archive with 200/304/byte transfer accounting
async function startHarnessServer(archiveBytes: Buffer, archiveHash: string) {
  const browserBundle = await bundleBrowserHarness()
  const extensions = await extensionResources()
  const resources = new Map<string, [Buffer | Uint8Array | string, string]>([
    ['/', [HTML, 'text/html']],
    ['/capacity-browser.js', [browserBundle, 'text/javascript']],
    ...extensions.map(({route, bytes}: {route: string; bytes: Buffer}): [string, [Buffer, string]] => [
      route,
      [bytes, 'text/javascript'],
    ]),
  ])
  const stats: ArchiveTransferStats = {requests: 0, revalidated: 0, fullResponses: 0, transferredBytes: 0}
  const sockets = new Set<Socket>()
  const etag = '"' + archiveHash + '"'
  const server = createServer((request, response) => {
    // network routing in playwright disables the http cache. confine loads at the document instead.
    response.setHeader(
      'Content-Security-Policy',
      "default-src 'self' blob: data:; connect-src 'self' blob: data:; script-src 'self' blob: 'unsafe-eval'; style-src 'self' 'unsafe-inline'; frame-src 'none'; object-src 'none'; base-uri 'none'",
    )
    const method = request.method ?? 'GET'
    if (method !== 'GET' && method !== 'HEAD') {
      response.writeHead(405, {Allow: 'GET, HEAD'}).end()
      return
    }
    let pathname = ''
    try {
      pathname = new URL(request.url ?? '/', 'http://127.0.0.1').pathname
    } catch {
      response.writeHead(400).end()
      return
    }
    if (pathname === '/game.sb3') {
      stats.requests++
      if (etagMatches(request.headers['if-none-match'], etag)) {
        stats.revalidated++
        response.writeHead(304, {ETag: etag, 'Cache-Control': 'public, max-age=3600'}).end()
        return
      }
      response.writeHead(200, {
        'Content-Type': 'application/octet-stream',
        'Content-Length': archiveBytes.byteLength,
        ETag: etag,
        'Cache-Control': 'public, max-age=3600',
      })
      if (method === 'HEAD') {
        response.end()
        return
      }
      response.once('finish', () => {
        stats.fullResponses++
        stats.transferredBytes += archiveBytes.byteLength
      })
      response.end(archiveBytes)
      return
    }
    const resource = resources.get(pathname)
    if (!resource) {
      response.writeHead(404).end()
      return
    }
    response.writeHead(200, {'Content-Type': resource[1], 'Cache-Control': 'no-store'})
    if (method === 'HEAD') response.end()
    else response.end(resource[0])
  })
  server.on('connection', socket => {
    sockets.add(socket)
    socket.on('close', () => sockets.delete(socket))
  })
  await new Promise<void>((done, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      server.off('error', reject)
      done()
    })
  })
  const address = server.address() as {port: number}
  return {
    origin: `http://127.0.0.1:${address.port}/`,
    getArchiveStats: (): ArchiveTransferStats => ({...stats}),
    close: async (timeoutMs = SERVER_CLOSE_TIMEOUT_MS) => {
      server.closeIdleConnections?.()
      for (const socket of sockets) socket.destroy()
      server.closeAllConnections?.()
      let deadline: ReturnType<typeof setTimeout> | undefined
      try {
        await Promise.race([
          new Promise<void>(done => {
            if (!server.listening) {
              done()
              return
            }
            server.close(() => done())
          }),
          new Promise<void>((_, reject) => {
            deadline = setTimeout(() => reject(new Error('HTTP server close timed out')), timeoutMs)
            deadline.unref?.()
          }),
        ])
      } finally {
        clearTimeout(deadline)
      }
    },
  }
}

// keep phase deadlines outside the page so a stalled or crashed renderer cannot hang the host
async function boundedPhase<T>(
  work: Promise<T>,
  description: string,
  timeoutMs: number,
  options: {
    progressIntervalMs?: number
    abort?: Promise<never>
    onProgress?: (elapsedMs: number) => string | void
    onTimeout?: () => void
    formatTimeout?: (elapsedMs: number) => string
  } = {},
): Promise<T> {
  const start = Date.now()
  const intervalMs = options.progressIntervalMs ?? 60_000
  const report =
    intervalMs > 0
      ? setInterval(() => {
          const elapsed = Date.now() - start
          let extra: string | void = undefined
          try {
            extra = options.onProgress?.(elapsed)
          } catch {}
          progress(description + ' still running after ' + elapsed + ' ms' + (extra ? ' | ' + extra : ''))
        }, intervalMs)
      : undefined
  let deadline: ReturnType<typeof setTimeout> | undefined
  let timedOut = false
  let timeoutSummary = ''
  // absorb late rejections if the host timeout or crash fires before cleanup tears down the page
  work.catch(() => {})
  try {
    const expired = new Promise<never>((_, reject) => {
      deadline = setTimeout(() => {
        timedOut = true
        try {
          options.onTimeout?.()
        } catch {}
        try {
          timeoutSummary = options.formatTimeout?.(timeoutMs) ?? ''
        } catch {}
        reject(new Error(description + ' exceeded ' + timeoutMs + ' ms' + (timeoutSummary ? ' | ' + timeoutSummary : '')))
      }, timeoutMs)
    })
    const contenders: Array<Promise<T>> = [work, expired]
    if (options.abort) contenders.push(options.abort)
    return await Promise.race(contenders)
  } finally {
    clearTimeout(deadline)
    if (report) clearInterval(report)
    if (timedOut) {
      progress(description + ' timed out after ' + timeoutMs + ' ms' + (timeoutSummary ? ' | ' + timeoutSummary : ''))
    }
  }
}

// acquire an async resource with a host deadline and clean it up if it resolves after timeout/abort, preserving primary error
export async function acquireBoundedResource<T>(
  create: () => Promise<T>,
  cleanup: (resource: T) => Promise<void> | void,
  description: string,
  timeoutMs: number,
  options: {abort?: Promise<never>; onLateCleanupError?: (error: unknown) => void} = {},
): Promise<T> {
  let abandoned = false
  const pending = Promise.resolve().then(create)
  pending.then(
    resource => {
      if (!abandoned) return
      Promise.resolve()
        .then(() => cleanup(resource))
        .catch(error => {
          if (options.onLateCleanupError) options.onLateCleanupError(error)
          else progress(`late ${description} cleanup warning: ${errorMessage(error)}`)
        })
    },
    () => {},
  )
  try {
    return await boundedPhase(pending, description, timeoutMs, {
      progressIntervalMs: 0,
      abort: options.abort,
      onTimeout: () => {
        abandoned = true
      },
    })
  } catch (error) {
    abandoned = true
    throw error
  }
}

async function readJsHeap(
  cdp: any,
  collectGc: boolean,
  abort?: Promise<never>,
): Promise<{usedSize: number; totalSize: number}> {
  const work = (async () => {
    if (collectGc) await cdp.send('HeapProfiler.collectGarbage')
    const heap = await cdp.send('Runtime.getHeapUsage')
    return {usedSize: Number(heap.usedSize) || 0, totalSize: Number(heap.totalSize) || 0}
  })()
  return boundedPhase(work, 'read JS heap', CDP_TIMEOUT_MS, {progressIntervalMs: 0, abort})
}

export async function closeHarnessPage(
  handle: Pick<HarnessPageHandle, 'page' | 'cdp'> &
    Partial<Pick<HarnessPageHandle, 'isCrashed' | 'setProgressListener'>>,
  options: {aborting?: boolean} = {},
): Promise<boolean> {
  try {
    handle.setProgressListener?.(null)
  } catch {}
  const crashed = Boolean(handle.isCrashed?.())
  const aborting = Boolean(options.aborting) || crashed
  let clean = true

  if (aborting) {
    if (handle.cdp && !crashed) {
      try {
        await boundedPhase(
          handle.cdp.send('Runtime.terminateExecution'),
          'terminate stalled JS execution',
          TERMINATE_JS_TIMEOUT_MS,
          {progressIntervalMs: 0},
        )
      } catch {}
    }
    let pageClosed = !handle.page
    if (handle.page) {
      try {
        await boundedPhase(handle.page.close(), 'close harness page', ABORT_PAGE_CLOSE_TIMEOUT_MS, {progressIntervalMs: 0})
        pageClosed = true
      } catch {
        clean = false
      }
    }
    // only detach cdp after abort if page close succeeded; detaching a wedged target hangs
    if (handle.cdp && pageClosed && !crashed) {
      try {
        await boundedPhase(handle.cdp.detach(), 'detach CDP session', ABORT_DETACH_TIMEOUT_MS, {progressIntervalMs: 0})
      } catch {}
    }
    return clean
  }

  if (handle.cdp) {
    try {
      await boundedPhase(handle.cdp.detach(), 'detach CDP session', 5_000, {progressIntervalMs: 0})
    } catch {
      clean = false
    }
  }
  if (handle.page) {
    try {
      await boundedPhase(handle.page.close(), 'close harness page', CLOSE_TIMEOUT_MS, {progressIntervalMs: 0})
    } catch {
      clean = false
    }
  }
  return clean
}

export async function openHarnessPage(
  context: any,
  origin: string,
  timeoutMs = PAGE_OPEN_TIMEOUT_MS,
): Promise<HarnessPageHandle> {
  let page: any = null
  let cdp: any = null
  let aborted = false
  const closeLatePage = (latePage: any) =>
    boundedPhase(Promise.resolve(latePage?.close?.()), 'close late harness page', ABORT_PAGE_CLOSE_TIMEOUT_MS, {
      progressIntervalMs: 0,
    })
  const detachLateCdp = (lateCdp: any) =>
    boundedPhase(Promise.resolve(lateCdp?.detach?.()), 'detach late CDP session', ABORT_DETACH_TIMEOUT_MS, {
      progressIntervalMs: 0,
    })

  try {
    return await boundedPhase(
      (async () => {
        const openedPage = await acquireBoundedResource(
          () => context.newPage(),
          closeLatePage,
          'open page',
          timeoutMs,
        )
        if (aborted) {
          await closeLatePage(openedPage).catch(() => {})
          throw new Error('open harness page aborted')
        }
        page = openedPage
        const errors: string[] = []
        let didCrash = false
        let progressListener: ((event: Record<string, any>) => void) | null = null
        let rejectCrash: ((error: Error) => void) | null = null
        const crashed = new Promise<never>((_, reject) => {
          rejectCrash = reject
        })
        crashed.catch(() => {})
        page.on('pageerror', (error: Error) => errors.push(error.message))
        page.on('request', (request: any) => {
          const url = request.url()
          if (/^https?:/.test(url) && !url.startsWith(origin)) errors.push('unexpected external request')
        })
        page.on('crash', () => {
          didCrash = true
          progress('browser page crashed')
          rejectCrash?.(new Error('Browser page crashed'))
        })
        await page.exposeFunction('__capacityProgress', (event: Record<string, any>) => {
          try {
            progressListener?.(event)
          } catch {}
        })
        if (aborted) throw new Error('open harness page aborted')
        await page.goto(origin, {timeout: timeoutMs})
        if (aborted) throw new Error('open harness page aborted')
        await page.waitForFunction(() => Boolean((window as any).capacityHarness?.ready), null, {
          timeout: timeoutMs,
        })
        if (aborted) throw new Error('open harness page aborted')
        const openedCdp = await acquireBoundedResource(
          () => context.newCDPSession(page),
          detachLateCdp,
          'open CDP session',
          timeoutMs,
        )
        if (aborted) {
          await detachLateCdp(openedCdp).catch(() => {})
          throw new Error('open harness page aborted')
        }
        cdp = openedCdp
        return {
          page,
          cdp,
          errors,
          crashed,
          isCrashed: () => didCrash,
          setProgressListener: (listener: ((event: Record<string, any>) => void) | null) => {
            progressListener = listener
          },
        }
      })(),
      'open harness page',
      timeoutMs,
      {
        progressIntervalMs: 0,
        onTimeout: () => {
          aborted = true
        },
      },
    )
  } catch (error) {
    aborted = true
    await closeHarnessPage({page, cdp}, {aborting: true}).catch(cleanupError =>
      progress('openHarnessPage cleanup warning: ' + errorMessage(cleanupError)),
    )
    throw error
  }
}

// tear down active page, context, browser client/server & loopback server while always preserving a primary error
export async function finalizeBenchmarkCleanup(resources: {
  activeHandle: HarnessPageHandle | null
  context: any
  browser: any
  browserServer: any
  server: {close: (timeoutMs?: number) => Promise<void>} | null
  primaryFailed: boolean
  browserWedged: boolean
  killBrowser?: (server: any) => Promise<void>
}): Promise<void> {
  const cleanupErrors: string[] = []
  let browserWedged = resources.browserWedged
  let browserClosed = false
  const killBrowser = resources.killBrowser ?? killBenchmarkBrowser

  if (resources.activeHandle) {
    try {
      const clean = await closeHarnessPage(resources.activeHandle, {aborting: resources.primaryFailed})
      if (!clean) browserWedged = true
    } catch (error) {
      cleanupErrors.push('page close: ' + errorMessage(error))
      browserWedged = true
    }
  }
  if (browserWedged) {
    cleanupErrors.push('page teardown wedged')
  }
  if (!browserWedged && resources.context) {
    try {
      await boundedPhase(resources.context.close(), 'browser context close', 10_000, {progressIntervalMs: 0})
    } catch (error) {
      cleanupErrors.push('context close: ' + errorMessage(error))
      browserWedged = true
    }
  }
  if (!browserWedged && resources.browser) {
    try {
      await boundedPhase(resources.browser.close(), 'browser client close', 5_000, {progressIntervalMs: 0})
      browserClosed = true
    } catch (error) {
      cleanupErrors.push('browser client close: ' + errorMessage(error))
      browserWedged = true
    }
  }
  if (resources.browserServer) {
    if (browserWedged) {
      progress('browser teardown wedged; terminating browser processes')
      await killBrowser(resources.browserServer).catch(error => cleanupErrors.push(errorMessage(error)))
    } else {
      progress('closing benchmark browser')
      // a macos browser or stalled renderer can hang playwright's close acknowledgement
      try {
        await boundedPhase(resources.browserServer.close(), 'browser close', CLOSE_TIMEOUT_MS, {progressIntervalMs: 0})
      } catch (error) {
        cleanupErrors.push('browser close: ' + errorMessage(error))
        progress('browser shutdown timed out or failed; terminating browser processes')
        await killBrowser(resources.browserServer).catch(error => cleanupErrors.push(errorMessage(error)))
      }
    }
  }
  if (resources.browser && !browserClosed) {
    try {
      await boundedPhase(resources.browser.close(), 'browser client close', 2_000, {progressIntervalMs: 0})
    } catch {}
  }
  if (resources.server) {
    try {
      await resources.server.close(SERVER_CLOSE_TIMEOUT_MS)
    } catch (error) {
      cleanupErrors.push('server close: ' + errorMessage(error))
    }
  }
  if (cleanupErrors.length > 0) {
    if (!resources.primaryFailed) throw new Error('Benchmark cleanup failed: ' + cleanupErrors.join('; '))
    progress('cleanup warnings: ' + cleanupErrors.join('; '))
  }
}

// execute one cold or warm archive load in a fresh page inside the shared browser context
async function runLoadPhase(params: {
  browserPid: number
  context: any
  origin: string
  getArchiveStats: () => ArchiveTransferStats
  kind: 'cold' | 'warm'
  loadTimeoutMs: number
  loadDiagnostics: boolean
  runIndex: number
  settings: {width: number; height: number}
  packagedRuntime: boolean
  sampleGpu: () => Promise<GpuSample | null>
  onBrowserWedged?: () => void
}): Promise<{phase: LoadPhaseReport; handle: HarnessPageHandle; glRenderer: string | null; firstSkZone: number}> {
  const phaseTag = params.kind + '#' + params.runIndex
  progress(params.kind + ' load ' + params.runIndex)
  const handle = await openHarnessPage(params.context, params.origin)
  let memBefore: ProcessMemorySnapshot | null = null
  const completedStages: Record<string, number> = {}
  let activeStage = 'init'
  let activeStageSince = Date.now()
  let lastEventAt = activeStageSince
  let lastEvent: Record<string, any> | null = null
  let loadStartedWall = activeStageSince
  let timedOutInLoad = false
  let hostProgressLines = 0
  let suppressedProgressLines = 0

  const summarizeLoadState = (includeProcessMem: boolean): string => {
    const nowWall = Date.now()
    const inStageMs = nowWall - activeStageSince
    const sinceEventMs = nowWall - lastEventAt
    const parts = [
      'active=' + activeStage + '(' + inStageMs + 'ms, lastEvent=' + sinceEventMs + 'ms ago)',
      'completed=[' + formatCompletedStages(completedStages) + ']',
    ]
    const detail = formatLoadStageDetail(lastEvent)
    if (detail) parts.push(detail)
    if (includeProcessMem) {
      parts.push(formatProcessMemoryDiag(snapshotProcessMemory(params.browserPid), memBefore))
    }
    return parts.join(' | ')
  }

  try {
    const heapBefore = await readJsHeap(handle.cdp, true, handle.crashed)
    memBefore = snapshotProcessMemory(params.browserPid)
    const gpuBefore = await params.sampleGpu()
    const statsBefore = params.getArchiveStats()
    progress(phaseTag + ' baseline | ' + formatProcessMemoryDiag(memBefore, null, gpuBefore, heapBefore))

    loadStartedWall = Date.now()
    activeStage = 'fetch'
    activeStageSince = loadStartedWall
    lastEventAt = loadStartedWall
    handle.setProgressListener(event => {
      const stage = typeof event?.stage === 'string' ? event.stage : 'unknown'
      const status = typeof event?.status === 'string' ? event.status : 'progress'
      const nowWall = Date.now()
      lastEventAt = nowWall
      lastEvent = event
      if (status === 'start') {
        activeStage = stage
        activeStageSince = nowWall
      } else if (status === 'done') {
        if (typeof event.stageMs === 'number') completedStages[stage] = event.stageMs
        if (activeStage === stage) {
          activeStage = 'between-stages'
          activeStageSince = nowWall
        }
      }
      if (status === 'progress') {
        if (hostProgressLines >= LOAD_PROGRESS_MAX_HOST_EVENTS) {
          suppressedProgressLines++
          if (suppressedProgressLines === 1) {
            progress(`${phaseTag} progress log cap (${LOAD_PROGRESS_MAX_HOST_EVENTS}) reached; suppressing further intermediate lines`)
          }
          return
        }
        hostProgressLines++
      }
      const timing =
        (typeof event.stageMs === 'number' ? 'stage=' + event.stageMs + 'ms ' : '') +
        (typeof event.elapsedMs === 'number' ? 'elapsed=' + event.elapsedMs + 'ms' : '')
      const detail = formatLoadStageDetail(event)
      const memDiag =
        status === 'done'
          ? ' | ' + formatProcessMemoryDiag(snapshotProcessMemory(params.browserPid), memBefore)
          : ''
      progress(
        `${phaseTag} ${stage} ${status}` +
          (timing ? ' ' + timing.trim() : '') +
          (detail ? ' ' + detail : '') +
          memDiag,
      )
    })

    progress('loading archive into vm')
    const load = handle.page.evaluate(
      (req: any) => (window as any).capacityHarness.loadArchive(req),
      {
        url: '/game.sb3',
        cacheMode: 'default',
        packagedRuntime: params.packagedRuntime,
        width: params.settings.width,
        height: params.settings.height,
        compileAll: true,
        loadDiagnostics: params.loadDiagnostics,
      },
    )
    const description = params.kind + ' VM load and compile #' + params.runIndex
    const loaded = await boundedPhase<any>(load, description, params.loadTimeoutMs, {
      progressIntervalMs: LOAD_HEARTBEAT_MS,
      abort: handle.crashed,
      onProgress: () => summarizeLoadState(true),
      formatTimeout: () => {
        timedOutInLoad = true
        return summarizeLoadState(true)
      },
    })
    handle.setProgressListener(null)
    if (handle.errors.length > 0) throw new Error('Page error during ' + params.kind + ' load: ' + handle.errors[0])

    progress('measuring loaded vm')
    const statsAfter = params.getArchiveStats()
    const deltaFull = statsAfter.fullResponses - statsBefore.fullResponses
    const deltaRevalidated = statsAfter.revalidated - statsBefore.revalidated
    const transferredBytes = statsAfter.transferredBytes - statsBefore.transferredBytes
    const transfer: 'no-request' | 'revalidated' | 'full' =
      deltaFull > 0 ? 'full' : deltaRevalidated > 0 ? 'revalidated' : 'no-request'
    const heapAfter = await readJsHeap(handle.cdp, true, handle.crashed)
    const memAfter = snapshotProcessMemory(params.browserPid)
    const gpuAfter = await params.sampleGpu()
    progress(
      `${phaseTag} complete: transfer=${transfer}(${transferredBytes} B) ` +
        `load=${loaded.loadMs}ms(fetch=${loaded.fetchMs}ms unzip=${loaded.unzipParseMs}ms deser=${loaded.deserializeMs}ms install=${loaded.installMs}ms) ` +
        `snapshot=${loaded.snapshotMs ?? '-'}ms compile=${loaded.compile?.ms ?? '-'}ms` +
        `(scripts=${loaded.compile?.scripts ?? '-'} funcs=${loaded.compile?.functions ?? '-'} errors=${loaded.compile?.errors ?? '-'} yields=${loaded.compile?.yields ?? 0}) | ` +
        formatProcessMemoryDiag(memAfter, memBefore, gpuAfter, heapAfter),
    )
    const phase: LoadPhaseReport = {
      kind: params.kind,
      runIndex: params.runIndex,
      httpCacheHit: transfer !== 'full',
      transfer,
      transferredBytes,
      loadMs: loaded.loadMs,
      fetchMs: loaded.fetchMs,
      unzipParseMs: loaded.unzipParseMs,
      deserializeMs: loaded.deserializeMs,
      installMs: loaded.installMs,
      compileAllMs: loaded.compile?.ms ?? null,
      compileFunctions: loaded.compile?.functions ?? null,
      compileErrors: loaded.compile?.errors ?? null,
      largestFunctionChars: loaded.compile?.largestChars ?? null,
      largestFunctionName: loaded.compile?.largestName ?? null,
      resolution1Encodes: loaded.resolution1Encodes,
      resolution1EncodeMs: loaded.resolution1EncodeMs,
      pcmBytes: loaded.pcmBytes,
      soundPlayers: loaded.soundPlayers,
      sampleRate: loaded.sampleRate,
      encodedResidentBytes: loaded.encodedResidentBytes,
      jsHeapBeforeBytes: heapBefore.usedSize,
      jsHeapAfterBytes: heapAfter.usedSize,
      jsHeapDeltaBytes: heapAfter.usedSize - heapBefore.usedSize,
      jsHeapTotalAfterBytes: heapAfter.totalSize,
      processMemoryBefore: memBefore,
      processMemoryAfter: memAfter,
      processRssDeltaBytes: memAfter.rssBytes - memBefore.rssBytes,
      processFootprintDeltaBytes: memAfter.footprintBytes - memBefore.footprintBytes,
      gpuBefore,
      gpuAfter,
      ...(loaded.deserializeDiagnostics ? {deserializeDiagnostics: loaded.deserializeDiagnostics} : {}),
    }
    return {phase, handle, glRenderer: loaded.glRenderer, firstSkZone: loaded.firstSkZone}
  } catch (error) {
    try {
      handle.setProgressListener(null)
    } catch {}
    if (!timedOutInLoad) {
      try {
        progress(
          `${phaseTag} failed after ${Date.now() - loadStartedWall} ms (${errorMessage(error)}) | ` +
            summarizeLoadState(true),
        )
      } catch {}
    }
    try {
      const clean = await closeHarnessPage(handle, {aborting: true})
      if (!clean) params.onBrowserWedged?.()
    } catch (cleanupError) {
      params.onBrowserWedged?.()
      progress(`${phaseTag} cleanup warning: ${errorMessage(cleanupError)}`)
    }
    throw error
  }
}

// resolve native physical raf, paced physical raf (60..240 hz) or synthetic setInterval scheduling for one target hz
function resolveRateScheduling(
  targetHz: number,
  options: HfrRunOptions,
  headless: boolean,
  measuredDisplayHz: number | null,
): RateSchedulePlan {
  if (!headless && options.display !== 'synthetic' && measuredDisplayHz !== null) {
    if (withinRateTolerance(measuredDisplayHz, targetHz)) {
      return {
        targetHz,
        schedulingMode: 'display-raf',
        displayMode: 'physical-display',
        effectiveHz: round2(measuredDisplayHz),
        note: null,
      }
    }
    if (measuredDisplayHz > targetHz * (1 + RATE_TOLERANCE) && targetHz >= PACER_MIN_HZ && targetHz <= PACER_MAX_HZ) {
      return {
        targetHz,
        schedulingMode: 'display-raf-paced',
        displayMode: 'physical-display',
        effectiveHz: targetHz,
        note: null,
      }
    }
  }
  const outsidePacerRange =
    !headless &&
    measuredDisplayHz !== null &&
    measuredDisplayHz > targetHz * (1 + RATE_TOLERANCE) &&
    (targetHz < PACER_MIN_HZ || targetHz > PACER_MAX_HZ)
  if (options.display === 'physical' && !options.allowSyntheticFallback) {
    if (outsidePacerRange) {
      throw new Error(
        `Requested --display physical for ${targetHz} Hz on a ${measuredDisplayHz} Hz display, ` +
          `but physical frame pacing only supports ${PACER_MIN_HZ}..${PACER_MAX_HZ} Hz` +
          ' (pass --display auto or --allow-synthetic-fallback to run synthetically)',
      )
    }
    throw new Error(
      `Requested --display physical for ${targetHz} Hz, but display refresh measured ${measuredDisplayHz ?? 'unknown'} Hz` +
        ' (pass --display auto or --allow-synthetic-fallback to run unsupported rates synthetically)',
    )
  }
  const clampedHz = Math.min(SYNTHETIC_MAX_HZ, Math.max(1, targetHz))
  const intervalMs = Math.max(1, Math.floor(1000 / clampedHz))
  const effectiveHz = round2(1000 / intervalMs)
  const reason = headless
    ? `${targetHz} Hz ran under synthetic TurboWarp FrameLoop setInterval (effective ${effectiveHz} Hz) because headless Chromium has no physical monitor vsync`
    : options.display === 'synthetic'
      ? `${targetHz} Hz forced to synthetic TurboWarp FrameLoop setInterval (effective ${effectiveHz} Hz; --display synthetic)`
      : outsidePacerRange
        ? `${targetHz} Hz is outside physical frame pacer limits (${PACER_MIN_HZ}..${PACER_MAX_HZ} Hz) on ${measuredDisplayHz} Hz display and ran via synthetic FrameLoop setInterval (effective ${effectiveHz} Hz)`
        : `${targetHz} Hz exceeded measured physical display refresh (${measuredDisplayHz ?? 'unknown'} Hz) and ran via synthetic FrameLoop setInterval (effective ${effectiveHz} Hz)`
  return {targetHz, schedulingMode: 'synthetic-interval', displayMode: 'synthetic', effectiveHz, note: reason}
}

// reuse caller-verified archive bytes & settings when provided, otherwise re-read & verify sha256 once
async function readValidatedArchive(
  archivePath: string,
  expectedSha256: string,
  givenBytes?: Buffer,
  givenSettings?: Record<string, any> | null,
): Promise<{bytes: Buffer; sha256: string; settings: Record<string, any>}> {
  let bytes: Buffer
  if (givenBytes) {
    bytes = givenBytes
  } else {
    bytes = await readBoundedFile(archivePath, ARCHIVE_LIMITS.maxCompressedBytes, 'HFR archive')
  }
  if (bytes.byteLength > ARCHIVE_LIMITS.maxCompressedBytes) {
    throw new Error(
      `Archive ${archivePath} is ${bytes.byteLength} bytes, exceeding bounded compressed limit ${ARCHIVE_LIMITS.maxCompressedBytes}`,
    )
  }
  const actualSha256 = sha256(bytes)
  if (actualSha256 !== expectedSha256) {
    throw new Error(
      `Archive SHA-256 mismatch on HFR re-read for ${archivePath}: expected ${expectedSha256}, got ${actualSha256}`,
    )
  }
  if (givenSettings) return {bytes, sha256: actualSha256, settings: givenSettings}
  const admitted = await media.readSb3(bytes, {limits: ARCHIVE_LIMITS})
  if (admitted.metrics.sha256 !== actualSha256) {
    throw new Error('Bounded toolkit archive read returned a different SHA-256 than the verified buffer')
  }
  const editCeilings = media.resourceProfileV1(RESOURCE_PROFILE).editCeilings
  const scanned = media.scanStrictJson(admitted.projectJsonText, {
    maxDepth: editCeilings.maxJsonDepth,
    maxMembersPerContainer: editCeilings.maxMembersPerContainer,
    maxNodes: editCeilings.maxJsonNodes,
  })
  const project = scanned.value as {targets?: Array<{isStage?: boolean}>}
  const stage = Array.isArray(project?.targets) ? project.targets.find(target => target?.isStage) : null
  if (!stage) throw new Error('Archive has no stage target')
  return {bytes, sha256: actualSha256, settings: archiveSettings(stage)}
}

function validateRunOptions(options: HfrRunOptions): {expectedSha256: string; loadTimeoutMs: number} {
  const expectedSha256 = typeof options.expectedSha256 === 'string' ? options.expectedSha256.trim().toLowerCase() : ''
  if (!SHA256_RE.test(expectedSha256)) {
    throw new Error('HfrRunOptions.expectedSha256 must be a 64-character hex SHA-256 digest')
  }
  const loadTimeoutMs = options.loadTimeoutMs ?? 600_000
  if (!Number.isInteger(loadTimeoutMs) || loadTimeoutMs < 1 || loadTimeoutMs > 2_147_483_647) {
    throw new RangeError('Load timeout must be an integer in 1..2147483647 ms')
  }
  if (!Array.isArray(options.rates) || options.rates.length === 0 || options.rates.some(hz => !Number.isInteger(hz) || hz < 15 || hz > 480)) {
    throw new RangeError('rates must be a non-empty list of integer Hz values in 15..480')
  }
  if (!Number.isInteger(options.warmRuns) || options.warmRuns < 0) {
    throw new RangeError('warmRuns must be a non-negative integer')
  }
  if (!Number.isInteger(options.warmupMs) || options.warmupMs < 0) {
    throw new RangeError('warmupMs must be a non-negative integer')
  }
  if (!Number.isInteger(options.sampleMs) || options.sampleMs < 1) {
    throw new RangeError('sampleMs must be a positive integer')
  }
  if (!['auto', 'physical', 'synthetic'].includes(options.display)) {
    throw new Error('display must be auto, physical, or synthetic')
  }
  return {expectedSha256, loadTimeoutMs}
}

function deriveOverallDisplayMode(rates: RateRunReport[]): DisplayEnvironment['mode'] {
  if (!rates.length) return 'incomplete'
  const hasPhysical = rates.some(rate => rate.displayMode === 'physical-display')
  const hasSynthetic = rates.some(rate => rate.displayMode === 'synthetic')
  if (hasPhysical && hasSynthetic) return 'mixed'
  if (hasPhysical) return 'physical-display'
  return 'synthetic'
}

function maxRssFallbackCount(coldLoad: LoadPhaseReport, warmLoads: LoadPhaseReport[], rates: RateRunReport[]): number {
  const snapshots: ProcessMemorySnapshot[] = [
    coldLoad.processMemoryBefore,
    coldLoad.processMemoryAfter,
    ...warmLoads.flatMap(run => [run.processMemoryBefore, run.processMemoryAfter]),
    ...rates.map(rate => rate.processMemory),
  ]
  return snapshots.reduce((max, snap) => Math.max(max, snap.rssFallbackCount), 0)
}

function collectBenchmarkCaveats(params: {
  displayNotes: string[]
  overallDisplayMode: DisplayEnvironment['mode']
  settings: Record<string, any>
  plans: RateSchedulePlan[]
  rates: RateRunReport[]
  rssFallbackPeak: number
  loadDiagnostics?: boolean
}): string[] {
  const caveats: string[] = [
    ...params.displayNotes,
    'cold load runs in the same browser after the pre-load display rAF probe, so the Chromium browser and compositor processes are already started before load timing',
  ]
  if (params.loadDiagnostics) {
    caveats.push('loadDiagnostics enabled: extra deserialize instrumentation ran during load; do not compare load timings against stock runs')
  }
  const archiveFramerate = Number(params.settings.framerate ?? 0)
  if (archiveFramerate > 0) {
    caveats.push(
      `archive is a fixed-rate build (${archiveFramerate} fps) rather than a display-rate HFR archive (framerate: 0); simulation speed scales with step rate`,
    )
  }
  const fallbackTicks = [...new Set(params.rates.map(rate => rate.tickField).filter(field => field !== 'hfr_tick'))]
  if (fallbackTicks.length > 0) {
    caveats.push('simulation tick accounting fell back from hfr_tick to ' + fallbackTicks.join(', '))
  }
  for (const plan of params.plans) {
    if (plan.note) caveats.push(plan.note)
  }
  for (const rate of params.rates) {
    if (rate.handoffs?.length || rate.tickResets) {
      for (const change of rate.handoffs ?? []) {
        caveats.push(`${rate.targetHz} Hz handoff ${change.fromZone}/${change.fromMap} to ${change.zone}/${change.map ?? '?'}: ${change.status}, ${change.elapsedMs?.toFixed(1)} ms observed.`)
      }
      caveats.push(`${rate.targetHz} Hz crossed ${rate.handoffs?.length ?? 0} map handoffs and ${rate.tickResets ?? 0} clock resets. Excluded from sustained timing.`)
    } else if (!rate.progress?.passed) {
      caveats.push(`${rate.targetHz} Hz did not sustain rendered 60 Hz simulation. Excluded from sustained timing.`)
    } else if (rate.schedulingMode === 'synthetic-interval' && rate.targetHz > SYNTHETIC_MAX_HZ) {
      caveats.push(
        `${rate.targetHz} Hz exceeds TurboWarp FrameLoop's ${SYNTHETIC_MAX_HZ} Hz cap; effective scheduler rate was ${rate.effectiveHz} Hz (achieved ${rate.achievedFps} fps)`,
      )
    } else if (!withinRateTolerance(rate.effectiveHz, rate.targetHz)) {
      caveats.push(
        `${rate.targetHz} Hz effective scheduler rate (${rate.effectiveHz} Hz) diverged by more than 3% from requested rate (achieved ${rate.achievedFps} fps)`,
      )
    } else if (!rate.rateMatched) {
      caveats.push(
        `${rate.targetHz} Hz achieved ${rate.achievedFps} fps (outside 3% tolerance of requested rate; effective scheduler rate ${rate.effectiveHz} Hz)`,
      )
    }
  }
  if (params.rssFallbackPeak > 0) {
    caveats.push(
      `process footprint fell back to VmRSS for up to ${params.rssFallbackPeak} process(es) lacking /proc smaps_rollup PSS data`,
    )
  }
  if (params.overallDisplayMode === 'physical-display' || params.overallDisplayMode === 'mixed') {
    caveats.push('browser requestAnimationFrame timings measure compositor callback cadence, not unique physical panel scanouts')
  }
  return [...new Set(caveats)]
}

// the snapshot returns zero only when no selectable &k map was found. enterScene verifies the held identity
export function sceneZoneIndex(firstSkZone: number, requested?: number): number {
  if (!Number.isSafeInteger(firstSkZone) || firstSkZone < 0) throw Error('Invalid archive zone selection')
  const index = requested === undefined ? (firstSkZone === 0 ? 1 : firstSkZone) : requested
  if (!Number.isSafeInteger(index) || index < 1) throw Error('Invalid requested zone index: ' + index)
  return index
}

// run the full browser hfr benchmark (bounded archive check, cold/warm transfer loads, isolated per-rate normal scheduling, heap/rss/gpu)
export async function runHfrBenchmark(options: HfrRunOptions): Promise<HfrReport> {
  const {expectedSha256, loadTimeoutMs} = validateRunOptions(options)
  if (options.scene.holdKey?.toLowerCase() === 'enter') throw new Error('Cannot hold the pause control during sampling')
  const headless = options.display === 'physical' ? false : !options.headed
  if (options.display === 'physical' && process.platform === 'linux' && !process.env.DISPLAY && !process.env.WAYLAND_DISPLAY) {
    throw new Error('--display physical requires an active graphical session (DISPLAY or WAYLAND_DISPLAY is unset)')
  }
  const backend: RenderBackend = options.swiftshader ? 'swiftshader' : MAC ? 'metal' : 'gl-egl'
  const archivePath = resolve(options.archivePath)
  const validated = await readValidatedArchive(archivePath, expectedSha256, options.archiveBytes, options.archiveSettings)
  const gpuProbe = await detectGpuProbe(options.enableGpuProbe)
  const {chromium} = require('playwright')
  const server = await startHarnessServer(validated.bytes, validated.sha256)
  const channel = options.browserChannel || process.env.OBSERVE_BROWSER_CHANNEL || undefined

  let browserServer: any = null
  let browser: any = null
  let browserPid: number | null = null
  let failed = false
  let browserWedged = false
  let context: any = null
  let activeHandle: HarnessPageHandle | null = null
  try {
    progress('launching ' + (channel ?? 'chromium') + ' on ' + backend)
    browserServer = await acquireBoundedResource(
      () =>
        launchServer(chromium, {
          host: '127.0.0.1',
          timeout: LAUNCH_TIMEOUT_MS,
          headless,
          channel,
          // chromium otherwise reports the same bucket for every in-page heap sample
          args: [...GL_FLAGS[backend], ...(!headless && !MAC && options.display !== 'synthetic' ? ['--ozone-platform=wayland'] : []), '--enable-precise-memory-info', '--js-flags=--expose-gc', '--disk-cache-size=2147483647'],
        }),
      (lateServer: any) => killBenchmarkBrowser(lateServer),
      'browser launch',
      LAUNCH_TIMEOUT_MS,
    )

    browserPid = browserServer.process().pid
    const liveBrowserPid = browserPid!
    try {
      browser = await acquireBoundedResource(
        () => chromium.connect(browserServer.wsEndpoint(), {timeout: CONTEXT_TIMEOUT_MS}),
        (lateBrowser: any) =>
          boundedPhase(Promise.resolve(lateBrowser?.close?.()), 'close late browser connection', 5_000, {
            progressIntervalMs: 0,
          }),
        'browser connection',
        CONTEXT_TIMEOUT_MS,
      )
    } catch (error) {
      browserWedged = true
      throw error
    }
    const viewportW = Math.max(
      Number(validated.settings.width) || 640,
      options.scene.resolution ? Math.round((options.scene.resolution * 16) / 9) : 1280,
    )
    const viewportH = Math.max(Number(validated.settings.height) || 360, options.scene.resolution || 720)
    try {
      context = await acquireBoundedResource(
        () => browser.newContext({viewport: {width: viewportW, height: viewportH}}),
        (lateContext: any) =>
          boundedPhase(Promise.resolve(lateContext?.close?.()), 'close late browser context', 5_000, {
            progressIntervalMs: 0,
          }),
        'create browser context',
        CONTEXT_TIMEOUT_MS,
      )
    } catch (error) {
      browserWedged = true
      throw error
    }

    // probe display refresh cadence before loading the project, then validate requested rate plans early
    progress('probing display cadence')
    const probeHandle = await openHarnessPage(context, server.origin)
    let probed: any
    let probeFailed = false
    try {
      probed = await boundedPhase(
        probeHandle.page.evaluate(() => (window as any).capacityHarness.probeDisplay(750)),
        'display refresh probe',
        PROBE_TIMEOUT_MS,
        {progressIntervalMs: 0, abort: probeHandle.crashed},
      )
      if (probeHandle.errors.length > 0) throw new Error('Page error during display probe: ' + probeHandle.errors[0])
    } catch (error) {
      probeFailed = true
      throw error
    } finally {
      if (!(await closeHarnessPage(probeHandle, {aborting: probeFailed}))) browserWedged = true
    }
    const ratePlans = options.rates.map(targetHz => resolveRateScheduling(targetHz, options, headless, probed.measuredDisplayHz))
    progress(
      `display probe: ${probed.measuredDisplayHz ?? 'unknown'} Hz ` +
        `(span=${probed.displayProbeSpanMs ?? '-'}ms p50=${probed.displayProbeP50Ms ?? '-'}ms p95=${probed.displayProbeP95Ms ?? '-'}ms n=${probed.displayProbeSamples}) | ` +
        'plans=[' +
        ratePlans.map(plan => `${plan.targetHz}->${plan.effectiveHz}Hz(${plan.schedulingMode})`).join(', ') +
        ']',
    )

    // cold load in fresh browser context
    const stageSize = {width: Number(validated.settings.width) || 640, height: Number(validated.settings.height) || 360}
    const loadDiagnostics = Boolean(options.loadDiagnostics)
    let active = await runLoadPhase({
      browserPid: liveBrowserPid,
      context,
      origin: server.origin,
      getArchiveStats: server.getArchiveStats,
      kind: 'cold',
      loadTimeoutMs,
      loadDiagnostics,
      runIndex: 1,
      settings: stageSize,
      packagedRuntime: options.scene.packagedRuntime,
      sampleGpu: gpuProbe.sample,
      onBrowserWedged: () => {
        browserWedged = true
      },
    })
    activeHandle = active.handle
    const coldLoad = active.phase

    // warm loads in new pages sharing the same browser context & http/gpu cache
    const warmLoads: LoadPhaseReport[] = []
    for (let i = 1; i <= options.warmRuns; i++) {
      const prevHandle = active.handle
      activeHandle = null
      if (!(await closeHarnessPage(prevHandle))) browserWedged = true
      active = await runLoadPhase({
        browserPid: liveBrowserPid,
        context,
        origin: server.origin,
        getArchiveStats: server.getArchiveStats,
        kind: 'warm',
        loadTimeoutMs,
        loadDiagnostics,
        runIndex: i,
        settings: stageSize,
        packagedRuntime: options.scene.packagedRuntime,
        sampleGpu: gpuProbe.sample,
        onBrowserWedged: () => {
          browserWedged = true
        },
      })
      activeHandle = active.handle
      warmLoads.push(active.phase)
    }

    const glRenderer = active.glRenderer
    const hardwareGpu = hardwareRenderer(glRenderer)
    const displayEnv = process.env.WAYLAND_DISPLAY || process.env.DISPLAY || (MAC && !headless ? 'macos-windowserver' : null)
    const memDiag = () => formatProcessMemoryDiag(snapshotProcessMemory(liveBrowserPid))
    const scene = {...options.scene, zoneIndex: sceneZoneIndex(active.firstSkZone, options.scene.zoneIndex)}
    const rates: RateRunReport[] = []
    const physicalFailures: NonNullable<HfrReport['physicalFailures']> = []
    let vmIdle = false
    const runTrial = async (plan: RateSchedulePlan) => {
      vmIdle = false
      progress('resetting and entering ' + options.scene.scene + ' for ' + plan.targetHz + ' Hz')
      const request = {
        ...scene,
        targetHz: plan.targetHz,
        effectiveHz: plan.effectiveHz,
        schedulingMode: plan.schedulingMode,
        warmupMs: options.warmupMs,
        sampleMs: options.sampleMs,
      }
      const enter = () => boundedPhase<{startState: RateRunReport['startState']}>(
        active.handle.page.evaluate((req: any) => (window as any).capacityHarness.enterScene(req), request),
        'enter ' + options.scene.scene + ' for ' + plan.targetHz + ' Hz',
        SCENE_TIMEOUT_MS,
        {abort: active.handle.crashed, onProgress: memDiag, formatTimeout: memDiag},
      )
      if (options.warmupMs > 0) {
        await enter()
        await boundedPhase(
          active.handle.page.evaluate((req: any) => (window as any).capacityHarness.warmRate(req), request),
          'warmup at ' + plan.targetHz + ' Hz',
          options.warmupMs + RATE_GRACE_MS,
          {abort: active.handle.crashed, onProgress: memDiag, formatTimeout: memDiag},
        )
      }
      const entered = await enter()
      if (active.handle.errors.length > 0) {
        throw new Error('Page error during scene entry for ' + plan.targetHz + ' Hz: ' + active.handle.errors[0])
      }

      if (rates.length && !isDeepStrictEqual(entered.startState, rates[0].startState)) {
        throw new Error('Scene reset produced a different starting state at ' + plan.targetHz + ' Hz: ' +
          JSON.stringify({expected: rates[0].startState, actual: entered.startState}))
      }
      progress(plan.schedulingMode + ' ' + plan.targetHz + ' Hz (effective ' + plan.effectiveHz + ' Hz)')
      const rateTimeoutMs = options.sampleMs + RATE_GRACE_MS
      const sampleRate = () => boundedPhase<any>(
        active.handle.page.evaluate((req: any) => (window as any).capacityHarness.measureRate(req), request),
        plan.schedulingMode + ' ' + plan.targetHz + ' Hz',
        rateTimeoutMs,
        {abort: active.handle.crashed, onProgress: memDiag, formatTimeout: memDiag},
      )
      // monitor checks leave the vm stopped. a timeout during setup or sampling can leave it running
      vmIdle = true
      const measured = plan.displayMode === 'synthetic' ? await sampleRate() : await measurePhysical({
        pid: liveBrowserPid, handle: active.handle, glRenderer,
        async measure() {
          vmIdle = false
          const result = await sampleRate()
          vmIdle = true
          return result
        },
        initialHz: probed.measuredDisplayHz, swiftshader: options.swiftshader,
      })
      if (active.handle.errors.length > 0) {
        throw new Error('Page error during ' + plan.targetHz + ' Hz run: ' + active.handle.errors[0])
      }
      const {pacingDiagnostics, glRenderer: measuredRenderer, hidden, ...rateMetrics} = measured
      const heap = await readJsHeap(active.handle.cdp, false, active.handle.crashed)
      const processMemory = snapshotProcessMemory(liveBrowserPid)
      const gpu = await gpuProbe.sample()
      if (active.handle.errors.length) throw Error('Page error during diagnostics: ' + active.handle.errors[0])
      progress(formatRateDiagnostics(plan, rateMetrics, pacingDiagnostics, processMemory, gpu, heap))
      rates.push({
        ...rateMetrics,
        displayMode: plan.displayMode,
        startState: entered.startState,
        jsHeapUsedBytes: heap.usedSize,
        jsHeapTotalBytes: heap.totalSize,
        processMemory,
        gpu,
      })
    }

    // finish independent synthetic measurements before a physical trial can take down the shared page
    for (const plan of ratePlans) if (plan.displayMode === 'synthetic') await runTrial(plan)
    let stopped = false
    for (const plan of ratePlans) {
      if (plan.displayMode === 'synthetic') continue
      if (stopped) {
        physicalFailures.push({targetHz: plan.targetHz, reason: 'Skipped after a previous physical trial left the page unavailable'})
        continue
      }
      try {
        await runTrial(plan)
      } catch (error) {
        failed = true
        const reason = errorMessage(error)
        physicalFailures.push({targetHz: plan.targetHz, reason})
        progress(plan.targetHz + ' Hz ' + reason)
        stopped = !vmIdle || active.handle.isCrashed() || active.handle.errors.length > 0
      }
    }
    rates.sort((a, b) => options.rates.indexOf(a.targetHz) - options.rates.indexOf(b.targetHz))

    const overallDisplayMode = deriveOverallDisplayMode(rates)
    const displayNotes = physicalFailures.map(({targetHz, reason}) => targetHz + ' Hz ' + reason)
    if (headless) displayNotes.push('headless chromium uses synthetic timer/compositor scheduling, not physical monitor vsync')
    if (!options.swiftshader && !hardwareGpu) {
      displayNotes.push('requested ' + backend + ' backend fell back to software renderer: ' + (glRenderer ?? 'unknown'))
    }
    const display: DisplayEnvironment = {
      mode: overallDisplayMode,
      headless,
      backend,
      glRenderer,
      hardwareGpu,
      measuredDisplayHz: probed.measuredDisplayHz,
      displayProbeSamples: probed.displayProbeSamples,
      displayProbeSpanMs: probed.displayProbeSpanMs ?? null,
      displayProbeMeanMs: probed.displayProbeMeanMs ?? null,
      displayProbeP50Ms: probed.displayProbeP50Ms,
      displayProbeP95Ms: probed.displayProbeP95Ms,
      screenWidth: probed.screenWidth,
      screenHeight: probed.screenHeight,
      devicePixelRatio: probed.devicePixelRatio,
      displayEnv,
      notes: displayNotes,
    }
    const caveats = collectBenchmarkCaveats({
      displayNotes,
      overallDisplayMode,
      settings: validated.settings,
      plans: ratePlans,
      rates,
      rssFallbackPeak: maxRssFallbackCount(coldLoad, warmLoads, rates),
      loadDiagnostics,
    })

    return {
      archivePath,
      sha256: validated.sha256,
      settings: validated.settings,
      scene,
      display,
      footprintMethod: FOOTPRINT_METHOD,
      gpuProbe: gpuProbe.meta,
      ...(loadDiagnostics ? {loadDiagnostics: true} : {}),
      coldLoad,
      warmLoads,
      warmLoadMedianMs: median(warmLoads.map(run => run.loadMs)),
      rates,
      ...(physicalFailures.length ? {physicalFailures} : {}),
      caveats,
    }
  } catch (error) {
    failed = true
    throw error
  } finally {
    const handleToClose = activeHandle
    activeHandle = null
    await finalizeBenchmarkCleanup({
      activeHandle: handleToClose,
      context,
      browser,
      browserServer,
      server,
      primaryFailed: failed,
      browserWedged,
    })
  }
}

const execute = promisify(execFile)
export async function hyprland(query: string): Promise<any> {
  const {stdout} = await execute('hyprctl', [query, '-j'], {timeout: 3000})
  return JSON.parse(stdout)
}

// a compositor output by itself could be nested or virtual. match the focused window to an enabled pci connector
async function physicalMonitor(pid: number): Promise<PhysicalMonitor> {
  const [active, monitors] = await Promise.all([hyprland('activewindow'), hyprland('monitors')])
  const output = monitors.find((item: any) => item.id === active.monitor && item.focused === true)
  if (active.pid !== pid || !active.mapped || active.hidden !== false || !active.address || !output ||
      !/^(DP|HDMI-A|eDP|DVI-[DI]|LVDS)-\d+(-\d+)*$/.test(output.name) ||
      /headless|virtual|dummy|nested|xvfb|wayland|x11/i.test([output.description, output.make, output.model].join(' '))) {
    throw Error('No focused physical output for the benchmark window')
  }
  const root = '/sys/class/drm'
  const matches = (await readdir(root)).filter(name => /^card\d+-/.test(name) && name.endsWith('-' + output.name))
  if (matches.length !== 1) throw Error('Missing or ambiguous DRM connector for ' + output.name)
  const connector = matches[0], path = join(root, connector)
  const gpu = join(root, connector.split('-')[0], 'device')
  const [device, driver, status, enabled, edid] = await Promise.all([
    realpath(gpu), realpath(join(gpu, 'driver')), readFile(join(path, 'status'), 'utf8'),
    readFile(join(path, 'enabled'), 'utf8'), readFile(join(path, 'edid')),
  ])
  if (!device.startsWith('/sys/devices/pci') || status.trim() !== 'connected' || enabled.trim() !== 'enabled' ||
      edid.length < 128 || edid.subarray(0, 8).toString('hex') !== '00ffffffffffff00' ||
      edid.subarray(0, 128).reduce((sum, value) => sum + value, 0) % 256 !== 0) {
    throw Error('No active physical DRM panel identification for ' + output.name)
  }
  return {pid, window: active.address, monitor: output.id, name: output.name, connector, driver: basename(driver),
    edidSha256: createHash('sha256').update(edid).digest('hex'), width: output.width, height: output.height,
    refreshRate: output.refreshRate}
}

// playwright can emulate document focus. independently check compositor ownership through the control & trial
export async function monitorWindow<T>(pid: number, measure: (monitor: PhysicalMonitor) => Promise<T>) {
  const monitor = await physicalMonitor(pid)
  let checks = 1, failed = false, current: Promise<void> | undefined
  const check = async () => {
    try {
      if (!isDeepStrictEqual(await physicalMonitor(pid), monitor)) failed = true
      checks++
    } catch { failed = true }
  }
  const timer = setInterval(() => {
    if (!current) current = check().finally(() => { current = undefined })
  }, 1000)
  let value: T
  try {
    value = await measure(monitor)
  } finally {
    clearInterval(timer)
    await current
  }
  await check()
  if (failed) throw Error('Physical monitor, refresh or focused browser window changed during measurement')
  return {monitor, checks, value}
}

// the initial scheduling probe may have been in a different window. repeat with the loaded vm stopped
async function measurePhysical(params: {
  pid: number
  handle: HarnessPageHandle
  measure: () => Promise<any>
  glRenderer: string | null
  initialHz: number
  swiftshader: boolean
}) {
  const {pid, handle, measure, glRenderer, initialHz, swiftshader} = params
  try {
    if (swiftshader || !hardwareRenderer(glRenderer)) throw Error('No identifiable hardware renderer on the game canvas')
    const {monitor, checks, value} = await monitorWindow(pid, async display => {
      const control = await boundedPhase<any>(
        handle.page.evaluate(() => (window as any).capacityHarness.probeDisplay(3000)),
        'stopped VM display control', PROBE_TIMEOUT_MS, {progressIntervalMs: 0, abort: handle.crashed},
      )
      const stamps: number[] = control.timestamps
      const missed = stamps.slice(1).reduce((sum, time, i) =>
        sum + Math.max(0, Math.round((time - stamps[i]) * display.refreshRate / 1000) - 1), 0)
      const controlMissedPercent = 100 * missed / (stamps.length - 1 + missed)
      if (!control.visible || !withinRateTolerance(initialHz, display.refreshRate) ||
          !withinRateTolerance(control.measuredDisplayHz, display.refreshRate) || controlMissedPercent > 0.5) {
        throw Error('Control missed refresh or lost visibility on ' + display.name)
      }
      return {control, controlMissedPercent, trial: await measure()}
    })
    const {trial, control, controlMissedPercent} = value
    const physical = {monitor, focusChecks: checks, renderer: trial.glRenderer, visible: trial.hidden === false,
      controlHz: control.measuredDisplayHz, controlMs: control.displayProbeSpanMs, controlMissedPercent}
    if (trial.glRenderer !== glRenderer || !physicalEvidenceValid(physical)) throw Error('Renderer or display evidence unavailable')
    return {...trial, physical}
  } catch (error) {
    throw Error('Incomplete physical trial: ' + errorMessage(error))
  }
}
