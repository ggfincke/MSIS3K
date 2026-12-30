// tools/verify/player-runtime.ts
// shared hosting, fault proxy, browser launch & instrumentation helpers for hfr player verification

import {spawn, type ChildProcess} from 'node:child_process'
import {once} from 'node:events'
import {existsSync} from 'node:fs'
import {mkdir, readFile} from 'node:fs/promises'
import {createServer, request as httpRequest, type IncomingMessage, type Server, type ServerResponse} from 'node:http'
import {createRequire} from 'node:module'
import {createServer as createNetServer, type AddressInfo} from 'node:net'
import {join, resolve} from 'node:path'
import {mapForStage, stages, zones} from '../../web/maps.ts'
import {checkRenderer} from './browser.ts'
import {toolkit} from '../core/toolkit-root.mjs'

export type GlMode = 'gl-egl' | 'swiftshader'
export type ArchiveFault = 'cut' | 'flip' | 'missing'
export type LaunchBrowserFn = (chromium: any, options: Record<string, any>) => Promise<any>

export interface CaseRequirements {
  inputs: ('export' | 'offline' | 'play')[]
  optionalInputs?: ('remaster' | 'zone' | 'play-artifact')[]
  instrumentation: string[]
  capabilities: string[]
}

export interface CheckRecord {
  name: string
  ok: boolean
  instrumentation?: boolean
  detail?: unknown
}

export interface CaseResult {
  id: string
  ok: boolean
  durationMs: number
  instrumentationOk: boolean
  checks: CheckRecord[]
  evidence: Record<string, unknown>
  errors: string[]
  screenshot?: string
  limitations: string[]
}

export interface VerifyOptions {
  campaign: 'default' | 'sk'
  exportDir?: string
  offlineHtml?: string
  playArtifact?: string
  zone: string
  remasterPath?: string
  outPath?: string
  shotsDir?: string
  gl: GlMode
  timeoutMs: number
  rounds: number
  holdMs: number
}

export interface ExportReceipt {
  format: string
  archive: string
  files: Record<string, {sha256: string; bytes: number}>
}

export interface ExportTarget {
  dir: string
  receipt: ExportReceipt
  archivePath: string
  archiveRoute: string
  archiveBytes: number
}

export interface ExportServer {
  url: string
  port: number
  hostingChecks: Record<string, unknown>
  close: () => Promise<void>
}

export interface FaultProxy {
  url: string
  servedFaults: string[]
  close: () => Promise<void>
}

export interface VerifyContext {
  root: string
  options: VerifyOptions
  launchBrowser: LaunchBrowserFn
  exportTarget?: ExportTarget
  exportServer?: ExportServer
}

export interface CaseDefinition {
  id: string
  group: 'flow' | 'acts' | 'art' | 'runtime' | 'audio' | 'smoke'
  summary: string
  requirements: CaseRequirements
  limitations: string[]
  run: (ctx: VerifyContext) => Promise<CaseResult>
}

export interface PageSession {
  browser: any
  context: any
  page: any
  errors: string[]
  expectedErrors: string[]
  crashed: Promise<never>
  close: () => Promise<void>
}

export interface OpenPageOptions {
  url: string
  allowedOrigin?: string | null
  offline?: boolean
  gl: GlMode
  timeoutMs: number
  localStorage?: Record<string, unknown>
  emulate240Hz?: boolean
  emulateGamepad?: boolean
  expectedConsolePatterns?: RegExp[]
  expectedRequestFailures?: boolean
  extraInit?: string | (() => void)
}

export const ACT_LOOPS = [...new Set(stages.map(stage => stage.audio))]

export const STORAGE_KEY = 'msis3-player:hfr-v1'
export const MARKS = {downloaded: 'msis3-downloaded', loaded: 'msis3-loaded', art: 'msis3-art-ready'} as const

const GL_ARGS: Record<GlMode, string[]> = {
  'gl-egl': ['--use-gl=angle', '--use-angle=gl-egl', '--ignore-gpu-blocklist', '--enable-gpu'],
  swiftshader: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
}

let cachedPlaywright: any = null

export function loadPlaywright(): any {
  if (!cachedPlaywright) cachedPlaywright = createRequire(join(toolkit, 'package.json'))('playwright')
  return cachedPlaywright
}

export const wait = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms))

export const shortError = (error: unknown): string =>
  (error instanceof Error ? error.message : String(error)).split('\n').slice(0, 2).join(' ')

export function addCheck(checks: CheckRecord[], name: string, ok: boolean, detail?: unknown): boolean {
  checks.push({name, ok, detail})
  return ok
}

export function requireInstrumentation(checks: CheckRecord[], name: string, ok: boolean, detail?: unknown): boolean {
  checks.push({name: 'instrumentation:' + name, ok, instrumentation: true, detail})
  return ok
}

export function finishCase(
  def: CaseDefinition,
  startedAt: number,
  checks: CheckRecord[],
  evidence: Record<string, unknown>,
  errors: string[],
  screenshot?: string,
): CaseResult {
  const instrumentationChecks = checks.filter(entry => entry.instrumentation)
  const instrumentationOk = instrumentationChecks.length > 0 && instrumentationChecks.every(entry => entry.ok)
  const allChecksOk = checks.every(entry => entry.ok)
  return {
    id: def.id,
    ok: instrumentationOk && allChecksOk && errors.length === 0,
    durationMs: Date.now() - startedAt,
    instrumentationOk,
    checks,
    evidence,
    errors,
    ...(screenshot ? {screenshot} : {}),
    limitations: def.limitations,
  }
}

export async function freePort(): Promise<number> {
  const probe = createNetServer()
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    await new Promise<void>((resolveListen, reject) => {
      const done = (fn: () => void) => {
        clearTimeout(timer)
        probe.off('error', onError)
        probe.off('listening', onListening)
        fn()
      }
      const onError = (error: Error) => done(() => reject(error))
      const onListening = () => done(resolveListen)
      timer = setTimeout(() => done(() => reject(new Error('freePort listen timed out'))), 5000)
      probe.once('error', onError)
      probe.once('listening', onListening)
      probe.listen(0, '127.0.0.1')
    })
    const {port} = probe.address() as AddressInfo
    return port
  } finally {
    clearTimeout(timer)
    if (probe.listening) {
      probe.close()
      await once(probe, 'close').catch(() => {})
    }
  }
}

export async function readExportTarget(exportDir: string): Promise<ExportTarget> {
  const dir = resolve(exportDir)
  const receiptPath = join(dir, 'receipt.json')
  const playPath = join(dir, 'play.ts')
  if (!existsSync(receiptPath)) throw new Error('Missing export receipt: ' + receiptPath)
  if (!existsSync(playPath)) throw new Error('Missing export hosting script: ' + playPath)
  const receipt = JSON.parse(await readFile(receiptPath, 'utf8')) as ExportReceipt
  if (receipt.format !== 'msis3-hfr-web-v1') throw new Error('Unsupported export format: ' + receipt.format)
  const archiveInfo = receipt.files?.[receipt.archive]
  if (!archiveInfo) throw new Error('Export receipt missing archive entry: ' + receipt.archive)
  const archivePath = join(dir, receipt.archive)
  if (!existsSync(archivePath)) throw new Error('Missing staged archive: ' + archivePath)
  return {
    dir,
    receipt,
    archivePath,
    archiveRoute: '/' + receipt.archive,
    archiveBytes: archiveInfo.bytes,
  }
}

export async function stopChildProcess(
  child: ChildProcess,
  detachedGroup = false,
  graceMs = 3000,
): Promise<void> {
  if (child.exitCode !== null || child.signalCode !== null) return
  const send = (sig: NodeJS.Signals) => {
    try {
      if (detachedGroup && process.platform !== 'win32' && child.pid) process.kill(-child.pid, sig)
      else child.kill(sig)
    } catch {
      try { child.kill(sig) } catch {}
    }
  }
  const exited = once(child, 'exit').then(() => true, () => true)
  send('SIGTERM')
  let timer: ReturnType<typeof setTimeout> | undefined
  const clean = await Promise.race([
    exited,
    new Promise<boolean>(resolveTimeout => { timer = setTimeout(() => resolveTimeout(false), graceMs) }),
  ])
  clearTimeout(timer)
  if (!clean && child.exitCode === null && child.signalCode === null) {
    send('SIGKILL')
    let killTimer: ReturnType<typeof setTimeout> | undefined
    await Promise.race([
      exited,
      new Promise<void>(resolveKill => { killTimer = setTimeout(resolveKill, 1500) }),
    ]).catch(() => {})
    clearTimeout(killTimer)
  }
}

export function httpProbe(
  url: string,
  method: 'GET' | 'HEAD',
  timeoutMs = 10_000,
): Promise<{status: number; headers: Record<string, string | string[] | undefined>}> {
  return new Promise((resolvePromise, reject) => {
    if (timeoutMs <= 0) {
      reject(new Error(`HTTP ${method} ${url} deadline expired`))
      return
    }
    let settled = false
    const finish = (fn: () => void) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      fn()
    }
    const req = httpRequest(url, {method}, res => {
      res.resume()
      res.once('error', error => finish(() => reject(error)))
      res.once('close', () => {
        if (!res.complete) finish(() => reject(new Error(`HTTP ${method} ${url} closed prematurely`)))
      })
      res.once('end', () => finish(() => resolvePromise({status: res.statusCode ?? 0, headers: res.headers})))
    })
    const timer = setTimeout(() => {
      const error = new Error(`HTTP ${method} ${url} timed out after ${timeoutMs} ms`)
      req.destroy(error)
      finish(() => reject(error))
    }, timeoutMs)
    req.once('error', error => finish(() => reject(error)))
    req.end()
  })
}

export async function startExportHosting(target: ExportTarget, timeoutMs = 30_000): Promise<ExportServer> {
  const port = await freePort()
  const readinessMs = Math.min(timeoutMs, 30_000)
  const deadline = Date.now() + readinessMs
  const server: ChildProcess = spawn(process.execPath, [join(target.dir, 'play.ts')], {
    cwd: target.dir,
    env: {...process.env, PORT: String(port)},
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  const close = () => stopChildProcess(server, false)
  let stderr = ''
  server.stderr?.on('data', chunk => { stderr += String(chunk) })

  try {
    await new Promise<void>((resolveReady, rejectReady) => {
      let stdout = ''
      let settled = false
      const done = (fn: () => void) => {
        if (settled) return
        settled = true
        clearTimeout(timer)
        server.stdout?.off('data', onStdout)
        server.off('exit', onExit)
        server.off('error', onError)
        fn()
      }
      const onStdout = (chunk: Buffer | string) => {
        stdout += String(chunk)
        if (stdout.includes('http://127.0.0.1:' + port + '/')) done(resolveReady)
      }
      const onExit = (code: number | null, signal: NodeJS.Signals | null) => {
        const why = code !== null ? String(code) : String(signal)
        done(() => rejectReady(new Error('Export play.ts exited early (' + why + '): ' + stderr.trim())))
      }
      const onError = (error: Error) => {
        done(() => rejectReady(new Error('Export play.ts spawn error: ' + shortError(error))))
      }
      const timer = setTimeout(() => {
        done(() => rejectReady(new Error('Export play.ts readiness timed out after ' + readinessMs + ' ms: ' + stderr.trim())))
      }, readinessMs)
      server.stdout?.on('data', onStdout)
      server.once('exit', onExit)
      server.once('error', onError)
    })

    const url = 'http://127.0.0.1:' + port + '/'
    const probeBudget = () => Math.min(10_000, deadline - Date.now())
    const indexRes = await httpProbe(url, 'GET', probeBudget())
    const archiveHead = await httpProbe(url.slice(0, -1) + target.archiveRoute, 'HEAD', probeBudget())
    const missingRes = await httpProbe(url + '__msis3_missing_probe__', 'GET', probeBudget())
    const hostingChecks = {
      indexStatus: indexRes.status,
      indexNoSniff: indexRes.headers['x-content-type-options'] === 'nosniff',
      archiveHeadStatus: archiveHead.status,
      archiveContentLength: Number(archiveHead.headers['content-length'] ?? 0),
      archiveEtagPresent: Boolean(archiveHead.headers.etag),
      missingStatus: missingRes.status,
    }
    const ok = hostingChecks.indexStatus === 200 && hostingChecks.indexNoSniff &&
      hostingChecks.archiveHeadStatus === 200 && hostingChecks.archiveContentLength === target.archiveBytes &&
      hostingChecks.archiveEtagPresent && hostingChecks.missingStatus === 404
    if (!ok) throw new Error('Export hosting route probe failed: ' + JSON.stringify(hostingChecks))
    return {url, port, hostingChecks, close}
  } catch (error) {
    await close()
    throw error
  }
}

function forwardToUpstream(
  req: IncomingMessage,
  res: ServerResponse,
  upstreamPort: number,
  fault: ArchiveFault | null,
) {
  if (fault === 'missing') {
    res.writeHead(404, {'Content-Type': 'text/plain'}).end('Injected 404')
    return
  }
  const headers = {...req.headers, host: '127.0.0.1:' + upstreamPort}
  const upstream = httpRequest(
    {hostname: '127.0.0.1', port: upstreamPort, path: req.url, method: req.method, headers, timeout: 30_000},
    upRes => {
    if (!fault) {
      res.writeHead(upRes.statusCode ?? 502, upRes.headers)
      upRes.pipe(res)
      return
    }
    const chunks: Buffer[] = []
    upRes.on('data', chunk => chunks.push(Buffer.from(chunk)))
    upRes.on('end', () => {
      const body = Buffer.concat(chunks)
      if (fault === 'flip') {
        const corrupted = Buffer.from(body)
        corrupted[corrupted.length >> 1] ^= 1
        res.writeHead(200, {...upRes.headers, 'content-length': String(corrupted.length)})
        res.end(corrupted)
        return
      }
      // cut: stream half the archive from play.ts then drop the socket
      res.writeHead(200, {...upRes.headers, 'content-length': String(body.length)})
      res.write(body.subarray(0, body.length >> 1), () => setTimeout(() => res.destroy(), 150))
    })
  })
  upstream.on('timeout', () => upstream.destroy(new Error('Upstream proxy request timed out')))
  upstream.on('error', () => {
    if (!res.headersSent) res.writeHead(502).end()
    else res.destroy()
  })
  upstream.end()
}

// thin proxy in front of the real play.ts hosting server so fault-retry tests still use actual hosting routes
export async function startFaultProxy(
  upstreamPort: number,
  archiveRoute: string,
  faults: ArchiveFault[],
): Promise<FaultProxy> {
  const queue = [...faults]
  const servedFaults: string[] = []
  const server: Server = createServer((req, res) => {
    const pathname = (req.url ?? '/').split('?')[0]
    const fault = pathname === archiveRoute && req.method === 'GET' ? (queue.shift() ?? null) : null
    if (fault) servedFaults.push(fault)
    forwardToUpstream(req, res, upstreamPort, fault)
  })
  let listenTimer: ReturnType<typeof setTimeout> | undefined
  await new Promise<void>((resolveListen, reject) => {
    const done = (fn: () => void) => {
      clearTimeout(listenTimer)
      server.off('error', onError)
      fn()
    }
    const onError = (error: Error) => done(() => reject(error))
    listenTimer = setTimeout(() => {
      server.close()
      done(() => reject(new Error('Fault proxy listen timed out')))
    }, 5000)
    server.once('error', onError)
    server.listen(0, '127.0.0.1', () => done(resolveListen))
  })
  const {port} = server.address() as AddressInfo
  return {
    url: 'http://127.0.0.1:' + port + '/',
    servedFaults,
    close: () => new Promise<void>(resolveClose => {
      let timer: ReturnType<typeof setTimeout> | undefined
      const done = () => {
        clearTimeout(timer)
        resolveClose()
      }
      timer = setTimeout(done, 3000)
      server.close(done)
      server.closeAllConnections?.()
    }),
  }
}

// the loader's mask reader is private. bundle it in memory for just the two map probes
// so both read the same archive metadata before the vm rewrites blocks and refills lists
export async function mapArtInit(zone: number, map: number): Promise<string> {
  const web = resolve(import.meta.dirname, '../../web')
  // mushroom hill and sky sanctuary both hold these. only the hill has a pollen bank
  const expected = ['terrain', 'objects', 'background', 'zone-shared', 'campaign-shared',
    ...(zones[zone - 1].id === 'mushroom-hill' ? ['pollen'] : [])]
  const loader = await readFile(join(web, 'project-loader.ts'), 'utf8')
  const esbuild = createRequire(join(toolkit, 'package.json'))('esbuild')
  const built = await esbuild.build({
    stdin: {resolveDir: web, loader: 'ts', contents: loader + `
      import {zoneOfSprite, zoneOfCostume as costumeOwner} from './art-owners.ts'
      ;(${observeMapArt})(${zone}, ${map}, ${JSON.stringify(expected)}, zoneOfSprite, costumeOwner, costumeMaps)
    `},
    bundle: true, write: false, format: 'iife', nodePaths: [join(toolkit, 'node_modules')],
  })
  return built.outputFiles[0].text
}

function observeMapArt(zone: number, map: number, expected: string[], owner: (target: any) => number,
  costumeOwner: (name: string) => number,
  costumeMaps: (target: any, zone: number, lists: Map<string, number[]>, simulations: Map<string, any>) => Uint8Array | undefined) {
  // a masked sprite that reads no costume table is a background behind an act guard
  const kindOf = (target: any) => {
    const reads = Object.values<any>(target.blocks).flatMap(block => block.opcode === 'data_itemoflist' ? block.fields.LIST[0] : [])
    if (reads.some(name => /_terrain_(low|high)_cell$/.test(name))) return 'terrain'
    if (reads.includes('obj_draw_table')) return 'objects'
    return reads.some(name => name.endsWith('_pollen_costumes')) ? 'pollen' : 'background'
  }
  const parse = JSON.parse
  JSON.parse = (...args) => {
    const project = parse(...args)
    const stage = project?.targets?.find?.((target: any) => target.isStage)
    if (!stage) return project
    JSON.parse = parse
    const v = (window as any).__msis3Verify
    const lists = new Map(Object.values<[string, number[]]>(stage.lists ?? {}))
    const simulations = new Map<string, any>()
    for (const target of project.targets) {
      for (const [name] of Object.values<[string, unknown]>(target.lists ?? {})) {
        if (name.endsWith(':src:obj_sheet')) simulations.set(name, target)
      }
    }
    const wanted = 1 << (map - 1)
    const terrain = {selected: [] as any[], unrelated: [] as any[]}
    const banks = [], required: Record<string, number> = {}
    for (const target of project.targets) {
      const local = owner(target)
      if (local && local !== zone) continue
      const masks = costumeMaps(target, local, lists, simulations)
      const kind = masks && kindOf(target)
      const slots = target.costumes.map((source: any, i: number) => {
        const mask = masks?.[i] ?? 0
        // the merged menus & cards hold a few costumes only one zone shows
        const only = local || costumeOwner(source.name)
        const elsewhere = only && only !== zone || mask && !(mask & wanted)
        const group = mask === wanted ? 'selected' : elsewhere ? 'unrelated' : 'shared'
        if (kind === 'terrain' && group !== 'shared') terrain[group].push(source)
        const scope = group === 'shared' && (only ? 'zone-shared' : 'campaign-shared')
        // an unreferenced slot still loads with the bank, but cannot prove a map uses that category
        if (kind && (mask & wanted)) required[kind] = (required[kind] ?? 0) + 1
        if (scope) required[scope] = (required[scope] ?? 0) + 1
        return {group, assetId: source.assetId}
      })
      banks.push({name: target.name, slots})
    }
    // a category the loader stopped scoping would otherwise drop out of the counts unnoticed
    const missing = expected.filter(name => !required[name])
    if (missing.length) throw Error('Missing map art for ' + zone + '/' + map + ': ' + missing.join(', '))
    if (!terrain.selected.length || !terrain.unrelated.length) throw Error('Missing map-specific terrain for ' + zone)
    v.onMapSources?.(project, terrain)
    v.trackMapArt(zone, map, banks, required)
    return project
  }
}

// browser-side init script serialized by playwright; only uses self-contained browser globals
function installVerifyRuntime(cfg: {
  zones: typeof zones
  storageKey: string
  localStorage: Record<string, unknown> | null
  emulate240Hz: boolean
  emulateGamepad: boolean
}) {
  const w = window as any
  if (cfg.localStorage) {
    try {
      localStorage.setItem(cfg.storageKey, JSON.stringify(cfg.localStorage))
    } catch {}
  }

  // optional 240 hz vsync pacing so headless chromium exercises idle frames & high-rate pad polling on normal frameLoop
  let heldRaf: FrameRequestCallback[] | null = null
  const nativeRaf = w.requestAnimationFrame.bind(w)
  const nativeCancel = w.cancelAnimationFrame.bind(w)
  let scheduleRaf: (cb: FrameRequestCallback) => number = nativeRaf
  let cancelRaf: (id: number) => void = nativeCancel

  if (cfg.emulate240Hz) {
    const period = 1000 / 240
    let queue = new Map<number, FrameRequestCallback>()
    let nextId = 0
    let due = 0
    const {port1, port2} = new MessageChannel()
    port1.onmessage = () => {
      if (performance.now() < due) return port2.postMessage(0)
      const now = due
      const ready = queue
      queue = new Map()
      due = 0
      for (const run of ready.values()) {
        try { run(now) } catch (error) { reportError(error) }
      }
    }
    scheduleRaf = (run: FrameRequestCallback) => {
      queue.set(++nextId, run)
      if (!due) {
        due = (Math.floor(performance.now() / period) + 1) * period
        port2.postMessage(0)
      }
      return nextId
    }
    cancelRaf = (id: number) => { queue.delete(id) }
  }

  w.requestAnimationFrame = (cb: FrameRequestCallback) => {
    if (heldRaf) {
      heldRaf.push(cb)
      return heldRaf.length
    }
    return scheduleRaf(cb)
  }
  w.cancelAnimationFrame = (id: number) => {
    if (!heldRaf) cancelRaf(id)
  }

  const v: any = w.__msis3Verify = {
    vm: null,
    pages: [] as [string, number][],
    tasks: [] as [number, number][],
    artMode: 'free' as 'free' | 'slow' | 'broken',
    artSlowMs: 0,
    artFaultText: 'Test art fault',
    skinsCreated: 0,
    blankSkinIds: [] as number[],
    drawHooked: false,
    drawFramesChecked: 0,
    placeholderViolations: [] as Record<string, unknown>[],
    frameLog: [] as any[],
    watchingFrames: false,
    audioHooked: false,
    audioStarts: [] as {
      sprite: string
      name: string
      at: number
      bufferId: number | null
      sampleRate: number
      length: number
      numberOfChannels: number
      duration: number
      loop: boolean
      loopStart: number
      loopEnd: number
    }[],
    standInStarts: 0,
    decodeCalls: [] as {
      id: number | null
      packedBytes: number
      fingerprint: string
      length: number
      numberOfChannels: number
      pcmBytes: number
      duration: number
      failed: boolean
      at: number
    }[],
    lastPlayAt: 0,
    padReadsDuringPress: 0,
    padLastPollAt: 0,
    padWorstGapMs: 0,
    padPollTotal: 0,
    pad: null as any,
  }

  if (cfg.emulateGamepad) {
    v.pad = {
      buttons: Array.from({length: 17}, () => ({pressed: false, value: 0})),
      axes: [0, 0, 0, 0],
      index: 0,
      id: 'MSIS3 Verify Standard Pad',
      mapping: 'standard',
      connected: true,
    }
    Object.defineProperty(navigator, 'getGamepads', {
      configurable: true,
      value: () => {
        const now = performance.now()
        v.padPollTotal++
        if (v.padLastPollAt) v.padWorstGapMs = Math.max(v.padWorstGapMs, now - v.padLastPollAt)
        v.padLastPollAt = now
        if (v.pad.buttons[9].pressed) v.padReadsDuringPress++
        return [v.pad]
      },
    })
  }

  // audio instrumentation tracks buffer identity, decode provenance & live loop state on started sources
  const bufferIds = new WeakMap<AudioBuffer, number>()
  let nextBufferId = 0
  const idOfBuffer = (buf: AudioBuffer | null | undefined): number | null => {
    if (!buf) return null
    let id = bufferIds.get(buf)
    if (!id) {
      id = ++nextBufferId
      bufferIds.set(buf, id)
    }
    return id
  }
  const fingerprintBytes = (data: ArrayBuffer | ArrayBufferView | null | undefined): string => {
    if (!data) return '0:0'
    const view = ArrayBuffer.isView(data)
      ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength)
      : new Uint8Array(data)
    const len = view.byteLength
    let hash = 2166136261 >>> 0
    const mix = (start: number, end: number) => {
      for (let i = start; i < end; i++) {
        hash ^= view[i]
        hash = Math.imul(hash, 16777619) >>> 0
      }
    }
    if (len <= 768) {
      mix(0, len)
    } else {
      mix(0, 256)
      const mid = (len >> 1) - 128
      mix(mid, mid + 256)
      mix(len - 256, len)
    }
    return len + ':' + hash.toString(16)
  }

  const startedNodeEntries = new WeakMap<AudioBufferSourceNode, any>()
  const entryNodes = new WeakMap<any, WeakRef<AudioBufferSourceNode>>()
  const syncStartedNode = (node: AudioBufferSourceNode, entry: any) => {
    entry.loop = Boolean(node.loop)
    entry.loopStart = Number((node.loopStart ?? 0).toFixed(3))
    entry.loopEnd = Number((node.loopEnd ?? 0).toFixed(3))
  }
  // web/audio.ts sets loop/loopStart/loopEnd after start(), so reflect live mutations without retaining nodes
  for (const prop of ['loop', 'loopStart', 'loopEnd'] as const) {
    const desc = Object.getOwnPropertyDescriptor(AudioBufferSourceNode.prototype, prop)
    if (desc?.configurable && desc.set && desc.get) {
      Object.defineProperty(AudioBufferSourceNode.prototype, prop, {
        configurable: true,
        enumerable: desc.enumerable,
        get: desc.get,
        set(value: any) {
          desc.set!.call(this, value)
          const entry = startedNodeEntries.get(this)
          if (entry) syncStartedNode(this, entry)
        },
      })
    }
  }

  const rawStart = AudioBufferSourceNode.prototype.start
  AudioBufferSourceNode.prototype.start = function (...args: any[]) {
    const result = rawStart.apply(this, args as any)
    const buffer = this.buffer
    if (buffer && buffer.length <= 1) v.standInStarts++
    const owner = v.ownerOfAudioNode(this, buffer)
    if (owner) {
      const entry = {
        sprite: owner.sprite,
        name: owner.name,
        at: Math.round(performance.now()),
        bufferId: idOfBuffer(buffer),
        sampleRate: buffer?.sampleRate ?? 0,
        length: buffer?.length ?? 0,
        numberOfChannels: buffer?.numberOfChannels ?? 0,
        duration: Number((buffer?.duration ?? 0).toFixed(2)),
        loop: Boolean(this.loop),
        loopStart: Number((this.loopStart ?? 0).toFixed(3)),
        loopEnd: Number((this.loopEnd ?? 0).toFixed(3)),
      }
      startedNodeEntries.set(this, entry)
      if (typeof WeakRef === 'function') entryNodes.set(entry, new WeakRef(this))
      v.audioStarts.push(entry)
      queueMicrotask(() => syncStartedNode(this, entry))
    }
    return result
  }
  // keep Function.length === 1 so scratch-audio stays on its Promise decodeAudioData branch
  const rawDecode = AudioContext.prototype.decodeAudioData
  AudioContext.prototype.decodeAudioData = function (data: ArrayBuffer, ...rest: any[]) {
    const packedBytes = data?.byteLength ?? 0
    const fingerprint = fingerprintBytes(data)
    const at = Math.round(performance.now())
    return Promise.resolve(rawDecode.apply(this, [data, ...rest] as any)).then(
      (buf: AudioBuffer) => {
        v.decodeCalls.push({
          id: idOfBuffer(buf),
          packedBytes,
          fingerprint,
          length: buf.length,
          numberOfChannels: buf.numberOfChannels,
          pcmBytes: buf.length * buf.numberOfChannels * 4,
          duration: Number(buf.duration.toFixed(2)),
          failed: false,
          at,
        })
        return buf
      },
      (error: unknown) => {
        v.decodeCalls.push({
          id: null,
          packedBytes,
          fingerprint,
          length: 0,
          numberOfChannels: 0,
          pcmBytes: 0,
          duration: 0,
          failed: true,
          at,
        })
        throw error
      },
    )
  }
  v.audioHooked = true

  v.readAudioStarts = () => {
    for (const entry of v.audioStarts) {
      const node = entryNodes.get(entry)?.deref()
      if (node) syncStartedNode(node, entry)
    }
    return v.audioStarts.slice()
  }

  v.ownerOfAudioNode = (node: any, buffer: AudioBuffer | null) => {
    const runtime = v.vm?.runtime
    if (!runtime) return null
    for (const spriteName of ['S3K Music', 'S3K Voice']) {
      const target = runtime.targets.find((t: any) => t.isOriginal && t.sprite?.name === spriteName)
      const players = target?.sprite?.soundBank?.soundPlayers
      if (!players) continue
      for (const sound of target.sprite.sounds) {
        const player = players[sound.soundId]
        if (player && player.outputNode === node) return {sprite: spriteName, name: sound.name}
      }
      if (buffer) {
        for (const sound of target.sprite.sounds) {
          const player = players[sound.soundId]
          if (player && player.buffer === buffer) return {sprite: spriteName, name: sound.name}
        }
      }
    }
    return null
  }

  let scratch: any
  Object.defineProperty(w, 'Scratch', {
    configurable: true,
    enumerable: true,
    get: () => scratch,
    set(value) {
      scratch = value
      if (!value?.vm || v.vm) return
      v.vm = value.vm
      const renderer = value.vm.runtime.renderer
      // the archive loader creates its blank before loading the extension that exposes Scratch.vm
      // at install, unrelated pending costumes share that one skin and the art store's 1x1 size
      value.vm.runtime.on('PROJECT_LOADED', () => {
        if (v.blankSkinIds.length) return
        const firstSource = new Map<number, string>()
        for (const target of value.vm.runtime.targets) {
          if (!target.isOriginal) continue
          for (const costume of target.sprite?.costumes ?? []) {
            const {size, skinId, assetId} = costume
            if (size?.[0] !== 1 || size[1] !== 1 || !assetId || !Number.isInteger(skinId)) continue
            const first = firstSource.get(skinId)
            if (first && first !== assetId) {
              v.blankSkinIds.push(skinId)
              return
            }
            firstSource.set(skinId, assetId)
          }
        }
      })
      if (renderer && typeof renderer.createBitmapSkin === 'function') {
        const makeBitmap = renderer.createBitmapSkin.bind(renderer)
        renderer.createBitmapSkin = (...args: any[]) => {
          const image = args[0]
          const isBlank = typeof ImageData !== 'undefined' && image instanceof ImageData &&
            image.width === 1 && image.height === 1 && image.data[3] === 0
          if (!isBlank && v.artMode === 'broken') throw new Error(v.artFaultText)
          if (!isBlank && v.artMode === 'slow' && v.artSlowMs > 0) {
            const until = performance.now() + v.artSlowMs
            while (performance.now() < until) {}
          }
          const skinId = makeBitmap(...args)
          if (isBlank) v.blankSkinIds.push(skinId)
          else v.skinsCreated++
          return skinId
        }
      }
      if (renderer && typeof renderer.draw === 'function') {
        const rawDraw = renderer.draw.bind(renderer)
        renderer.draw = (...args: any[]) => {
          v.captureMapFrame?.()
          v.checkDrawPlaceholders(value.vm.runtime, renderer)
          return rawDraw(...args)
        }
        v.drawHooked = true
      }
      if (renderer && typeof renderer.penStamp === 'function') {
        const rawStamp = renderer.penStamp.bind(renderer)
        renderer.penStamp = (layerId: number, drawableId: number) => {
          v.checkMapStamp?.(renderer, drawableId)
          return rawStamp(layerId, drawableId)
        }
      }
    },
  })

  let cachedDrawStage: any = null
  let cachedModeVar: any = null
  let cachedZoneVar: any = null
  let cachedTickVar: any = null

  v.checkDrawPlaceholders = (runtime: any, renderer: any) => {
    const menu = document.getElementById('menu')
    if (!menu?.hidden || !v.blankSkinIds.length) return
    const stage = runtime.getTargetForStage()
    if (!stage) return
    if (stage !== cachedDrawStage) {
      cachedDrawStage = stage
      cachedModeVar = stage.lookupVariableByNameAndType('mode', '')
      cachedZoneVar = stage.lookupVariableByNameAndType('s3k_zone_index', '')
      cachedTickVar = stage.lookupVariableByNameAndType('hfr_tick', '')
    }
    if (cachedModeVar?.value !== 'play') return
    v.drawFramesChecked++
    if (v.placeholderViolations.length >= 20) return
    const blanks = new Set<number>(v.blankSkinIds)
    for (const target of runtime.targets) {
      if (target.isStage || !target.visible) continue
      const costume = target.sprite?.costumes?.[target.currentCostume]
      const drawable = renderer._allDrawables?.[target.drawableID]
      const drawableSkinId = drawable?.skin?.id ?? drawable?._skin?.id
      if (blanks.has(costume?.skinId) || blanks.has(drawableSkinId)) {
        v.placeholderViolations.push({
          sprite: target.sprite?.name,
          costume: costume?.name,
          costumeSkinId: costume?.skinId,
          drawableSkinId,
          zone: Number(cachedZoneVar?.value),
          tick: Number(cachedTickVar?.value),
        })
      }
    }
  }

  try {
    new PerformanceObserver(list => {
      for (const entry of list.getEntries()) {
        v.tasks.push([Math.round(entry.startTime), Math.round(entry.duration)])
      }
    }).observe({type: 'longtask', buffered: true})
  } catch {}

  const recordMenu = () => {
    const menu = document.getElementById('menu')
    if (!menu) return
    if (menu.hidden) v.captureMapFrame?.()
    const page = menu.hidden
      ? 'hidden'
      : (menu.querySelector('.mm-screen')?.className.match(/mm-page-(\w+)/)?.[1] ??
        menu.firstElementChild?.className ?? 'empty')
    if (v.pages.at(-1)?.[0] !== page) v.pages.push([page, Math.round(performance.now())])
  }
  document.addEventListener('DOMContentLoaded', () => {
    const menu = document.getElementById('menu')
    if (menu) new MutationObserver(recordMenu).observe(menu, {subtree: true, childList: true, attributes: true})
    recordMenu()
  })

  const stageVar = (name: string) => v.vm?.runtime?.getTargetForStage()?.lookupVariableByNameAndType(name, '')
  v.readVar = (name: string) => stageVar(name)?.value
  v.setStageVar = (name: string, value: unknown) => {
    for (const key of [name, 'hfr_cur_' + name]) {
      const variable = stageVar(key)
      if (variable) variable.value = value
    }
  }
  v.read = () => {
    const stage = v.vm?.runtime?.getTargetForStage()
    if (!stage) return null
    const get = (name: string) => stage.lookupVariableByNameAndType(name, '')?.value
    const zone = Number(get('s3k_zone_index')) || 0
    const descriptor = cfg.zones[zone - 1]
    const actShown = ['aiz', 'icz', 'lbz', 'mhz'].includes(descriptor?.prefix) ? Number(get('s3k_act_shown')) || 0 : 0
    const actInZone = actShown || Number(get('s3k_act')) || 0
    const canvas = v.vm.runtime.renderer?.canvas
    return {
      mode: String(get('mode') ?? ''),
      zone,
      act: actInZone,
      map: Number(get('s3k_act')),
      campaignAct: descriptor?.maps.find(entry => entry.act === actInZone)?.stage ?? 0,
      character: Number(get('s3k_character')),
      liveCharacter: Number(get('s3k_char')),
      timerTicks: Number(get('s3k_timer_ticks')),
      tick: Number(get('hfr_tick')) || 0,
      stageTicks: Number(get('stage_ticks')) || 0,
      titleTicks: Number(get('title_ticks')) || 0,
      lives: Number(get('lives')),
      score: Number(get('score')),
      rings: Number(get('rings')),
      emeralds: Number(get('s3k_emeralds')),
      emeraldCount: Number(get('s3k_emerald_count')),
      nextLife: Number(get('s3k_next_life')),
      zoneEmerald: Number(get('s3k_zone_emerald')),
      zoneCarry: Number(get('s3k_zone_carry')),
      dead: Number(get('s3k_dead')),
      over: Number(get('s3k_over')),
      hurt: Number(get('hurt_active')),
      smooth: Number(get('hfr_smooth')),
      codeShake: Number(get('s3k_code_shake')),
      codeOk: Number(get('s3k_code_ok')),
      codeSlot: Number(get('s3k_code_slot')),
      x: Number(get('player_x')),
      y: Number(get('player_y')),
      vx: Number(get('vx')),
      menuHidden: Boolean(document.getElementById('menu')?.hidden),
      canvas: canvas ? [canvas.width, canvas.height] : [0, 0],
    }
  }
  v.playingSprites = () => {
    if (!v.vm?.runtime) return []
    return v.vm.runtime.targets.flatMap((t: any) =>
      Object.values<any>(t.sprite?.soundBank?.soundPlayers ?? {})
        .filter(p => p.isPlaying)
        .map(() => t.sprite.name),
    )
  }
  v.enterZone = (zone: number, act = 1) => {
    v.setStageVar('s3k_zone_pick', zone)
    v.setStageVar('s3k_zone_index', zone)
    v.setStageVar('s3k_zone_act', act)
    v.setStageVar('s3k_zone_carry', 1)
    v.vm.runtime.startHats('event_whenbroadcastreceived', {BROADCAST_OPTION: 's3k_zone_enter'})
  }
  v.watchFrames = () => {
    if (v.watchingFrames) return
    v.watchingFrames = true
    v.frameLog = []
    const sample = () => {
      const state = v.read()
      if (state) v.frameLog.push([Math.round(performance.now()), state.tick, state.stageTicks, state.mode,
        state.zone, state.menuHidden, state.map, state.character])
      if (v.watchingFrames) requestAnimationFrame(sample)
    }
    sample()
  }
  v.holdRaf = () => {
    if (!heldRaf) heldRaf = []
  }
  v.releaseRaf = () => {
    if (!heldRaf) return 0
    const queued = heldRaf
    heldRaf = null
    for (const cb of queued) scheduleRaf(cb)
    return queued.length
  }
  v.pressPad = (index: number, ms: number) =>
    new Promise<{reads: number; gapMs: number}>(done => {
      v.padReadsDuringPress = 0
      v.padWorstGapMs = 0
      v.pad.buttons[index] = {pressed: true, value: 1}
      setTimeout(() => {
        v.pad.buttons[index] = {pressed: false, value: 0}
        done({reads: v.padReadsDuringPress, gapMs: Math.round(v.padWorstGapMs)})
      }, ms)
    })
  v.pcmMb = () => {
    if (!v.vm?.runtime) return 0
    const seen = new Set<AudioBuffer>()
    for (const target of v.vm.runtime.targets) {
      for (const player of Object.values<any>(target.sprite?.soundBank?.soundPlayers ?? {})) {
        if (player.buffer) seen.add(player.buffer)
        if (player.outputNode?.buffer) seen.add(player.outputNode.buffer)
      }
    }
    let bytes = 0
    for (const buf of seen) bytes += buf.length * buf.numberOfChannels * 4
    return Number((bytes / 1e6).toFixed(1))
  }
  const ZONE_PREFIXES = cfg.zones.map(zone => zone.prefix)
  const zoneOfLiveTarget = (target: any): number => {
    const blocks = target?.blocks?._blocks ?? target?.blocks ?? {}
    const zones = new Set<number>()
    for (const block of Object.values<any>(blocks)) {
      if (block?.opcode !== 'event_whenbroadcastreceived') continue
      const raw = block.fields?.BROADCAST_OPTION
      const name = typeof raw?.value === 'string' ? raw.value : Array.isArray(raw) ? raw[0] : ''
      const z = ZONE_PREFIXES.indexOf(String(name).split(':')[0]) + 1
      if (z) zones.add(z)
    }
    return zones.size === 1 ? [...zones][0] : 0
  }
  // match every archive slot to its live record, including sprites hidden between stamps
  type Group = 'selected' | 'shared' | 'unrelated'
  type Bank = {name: string, slots: {group: Group, assetId: string}[]}
  v.trackMapArt = (zone: number, map: number, banks: Bank[], required: Record<string, number>) => {
    v.mapArt = (expectedZone: number, expectedMap: number) => {
      if (zone !== expectedZone || map !== expectedMap || !v.blankSkinIds.length) throw Error('Missing map art instrumentation')
      const sprites = new Map<string, any>()
      for (const target of v.vm.runtime.targets) {
        if (target.isOriginal) sprites.set(target.sprite.name, target.sprite)
      }
      const blanks = {selected: 0, shared: 0, unrelated: 0}
      const pending = new Set<string>()
      for (const {name, slots} of banks) {
        const costumes = sprites.get(name)?.costumes
        if (costumes?.length !== slots.length) throw Error('Missing costume bank for ' + name)
        slots.forEach(({group, assetId}, index) => {
          const costume = costumes[index]
          if (costume.assetId !== assetId) throw Error('Unexpected costume for ' + name + '/' + index)
          if (!Number.isInteger(costume.skinId) || v.blankSkinIds.includes(costume.skinId)) {
            blanks[group]++
            pending.add(assetId)
          }
        })
      }
      return {blanks, pending, required}
    }
    const playing = () => {
      const state = v.read()
      return state?.zone === zone && state.mode === 'play' && state.zoneCarry === 0 ? state : null
    }
    // the menu can uncover play between draws. freeze counts before another background slice can fill them
    v.captureMapFrame = () => {
      const state = playing()
      if (!state?.menuHidden) return
      v.captureMapFrame = null
      const {blanks} = v.mapArt(zone, map)
      v.firstMapFrame = {map: state.map, tick: state.tick, blanks, stamps: v.mapStamps}
    }
    // hidden sprites draw the map through the pen, where the visible sprite check can't see them
    v.mapStamps = 0
    v.checkMapStamp = (renderer: any, drawableId: number) => {
      const skin = renderer._allDrawables?.[drawableId]?.skin
      const skinId = skin?.id
      if (Number.isInteger(skinId) && !v.blankSkinIds.includes(skinId) && skin.isMetricsReady()) {
        v.mapStamps++
        return
      }
      if (v.placeholderViolations.length >= 20) return
      const state = playing()
      if (!state) return
      const target = v.vm.runtime.targets.find((entry: any) => entry.drawableID === drawableId)
      const costume = target?.sprite?.costumes?.[target.currentCostume]
      v.placeholderViolations.push({
        sprite: target?.sprite?.name, costume: costume?.name, costumeSkinId: costume?.skinId,
        drawableSkinId: skinId, zone, tick: state.tick, stamped: true,
      })
    }
  }
  v.blankCountForZone = (zone: number, map?: number) => {
    if (map) {
      const {blanks} = v.mapArt(zone, map)
      return blanks.selected + blanks.shared
    }
    if (!v.vm?.runtime || !v.blankSkinIds.length) return 0
    const blanks = new Set<number>(v.blankSkinIds)
    let count = 0
    for (const target of v.vm.runtime.targets) {
      if (!target.isOriginal || zoneOfLiveTarget(target) !== zone) continue
      for (const costume of target.sprite?.costumes ?? []) {
        if (blanks.has(costume.skinId)) count++
      }
    }
    return count
  }
  // blank costumes by the zone that shows them. 0 holds the ones every zone needs
  v.blanksByZone = () => {
    const blanks = new Set<number>(v.blankSkinIds)
    const counts: number[] = Array(ZONE_PREFIXES.length + 1).fill(0)
    for (const target of v.vm.runtime.targets) {
      if (!target.isOriginal) continue
      const local = zoneOfLiveTarget(target)
      for (const {name, skinId} of target.sprite?.costumes ?? []) {
        const owner = local || (name.includes(':') ? ZONE_PREFIXES.indexOf(name.split(':')[0]) + 1 : 0)
        if (blanks.has(skinId)) counts[owner]++
      }
    }
    return counts
  }

  v.actLoopStates = (loopNames: string[]) => {
    const music = v.vm?.runtime?.targets?.find((t: any) => t.isOriginal && t.sprite?.name === 'S3K Music')
    if (!music?.sprite?.soundBank?.soundPlayers) return null
    const out: Record<string, {
      length: number
      bufferId: number | null
      isPlaying: boolean
      outputLoop: boolean | null
      outputLoopStart: number | null
      outputLoopEnd: number | null
      outputBufferId: number | null
    }> = {}
    for (const name of loopNames) {
      const sound = music.sprite.sounds.find((s: any) => s.name === name)
      const player = sound ? music.sprite.soundBank.soundPlayers[sound.soundId] : null
      const outNode = player?.outputNode ?? null
      out[name] = {
        length: player?.buffer?.length ?? 0,
        bufferId: idOfBuffer(player?.buffer),
        isPlaying: Boolean(player?.isPlaying),
        outputLoop: outNode ? Boolean(outNode.loop) : null,
        outputLoopStart: outNode ? Number((outNode.loopStart ?? 0).toFixed(3)) : null,
        outputLoopEnd: outNode ? Number((outNode.loopEnd ?? 0).toFixed(3)) : null,
        outputBufferId: idOfBuffer(outNode?.buffer),
      }
    }
    return out
  }
}

export async function openPageSession(ctx: VerifyContext, options: OpenPageOptions): Promise<PageSession> {
  const {chromium} = loadPlaywright()
  const args = [
    ...GL_ARGS[options.gl],
    '--disable-dev-shm-usage',
    '--autoplay-policy=no-user-gesture-required',
    '--enable-precise-memory-info',
  ]
  const browser = await ctx.launchBrowser(chromium, {headless: true, args})
  const errors: string[] = []
  const expectedErrors: string[] = []
  const allowedOrigin = options.allowedOrigin === undefined ? new URL(options.url).origin : options.allowedOrigin
  const expectedConsole = options.expectedConsolePatterns ?? []

  try {
    const context = await browser.newContext({viewport: {width: 1280, height: 720}})
    if (options.offline) await context.setOffline(true)
    await context.route('**/*', (route: any) => {
      const reqUrl = route.request().url()
      const parsed = new URL(reqUrl)
      if (/^(https?|wss?):$/.test(parsed.protocol)) {
        if (!allowedOrigin || parsed.origin !== allowedOrigin) {
          errors.push('blocked external request: ' + reqUrl)
          return route.abort()
        }
      }
      return route.continue()
    })

    const page = await context.newPage()
    await checkRenderer(page,options.gl)
    page.setDefaultTimeout(options.timeoutMs)
    const crashed = new Promise<never>((_, reject) => page.on('crash', () => reject(new Error('Tab crashed'))))
    crashed.catch(() => {})

    page.on('pageerror', (error: Error) => errors.push('pageerror: ' + shortError(error)))
    page.on('console', (msg: any) => {
      const text = msg.text().split('\n')[0]
      if (msg.type() === 'error') {
        if (expectedConsole.some(pattern => pattern.test(text))) expectedErrors.push(text)
        else errors.push('console error: ' + text)
      }
    })
    page.on('requestfailed', (req: any) => {
      const text = 'requestfailed: ' + req.url() + ' (' + (req.failure()?.errorText ?? 'unknown') + ')'
      if (options.expectedRequestFailures) expectedErrors.push(text)
      else errors.push(text)
    })
    page.on('response', (res: any) => {
      if (res.status() >= 400) {
        const text = 'HTTP ' + res.status() + ': ' + res.url()
        if (options.expectedRequestFailures) expectedErrors.push(text)
        else errors.push(text)
      }
    })

    await page.addInitScript(installVerifyRuntime, {
      zones,
      storageKey: STORAGE_KEY,
      localStorage: options.localStorage ?? null,
      emulate240Hz: Boolean(options.emulate240Hz),
      emulateGamepad: Boolean(options.emulateGamepad),
    })
    if (options.extraInit) await page.addInitScript(options.extraInit)

    await Promise.race([page.goto(options.url, {waitUntil: 'domcontentloaded'}), crashed])
    return {
      browser,
      context,
      page,
      errors,
      expectedErrors,
      crashed,
      async close() {
        await context.close().catch(() => {})
        await browser.close().catch(() => {})
      },
    }
  } catch (error) {
    await browser.close().catch(() => {})
    throw error
  }
}

export async function waitTitle(page: any, timeoutMs = 30_000): Promise<void> {
  await page.waitForSelector('.mm-page-title [aria-current="true"]', {timeout: timeoutMs})
}

export async function clickMenuItem(page: any, screen: string, index: number): Promise<void> {
  await page.click('.mm-page-' + screen + ' [data-index="' + index + '"]')
}

export async function waitMark(page: any, markName: string, timeoutMs = 120_000): Promise<number> {
  await page.waitForFunction(
    (name: string) => performance.getEntriesByName(name).length > 0,
    markName,
    {timeout: timeoutMs},
  )
  return page.evaluate((name: string) => performance.getEntriesByName(name)[0]?.startTime ?? null, markName)
}

export async function readState(page: any): Promise<any> {
  return page.evaluate(() => (window as any).__msis3Verify?.read() ?? null)
}

export async function waitPlay(page: any, expected?: {zone?: number; act?: number; timeoutMs?: number}): Promise<any> {
  const timeout = expected?.timeoutMs ?? 120_000
  await page.waitForFunction(
    (want: {zone?: number; act?: number}) => {
      const state = (window as any).__msis3Verify?.read()
      if (!state || state.mode !== 'play' || !state.menuHidden || state.zoneCarry !== 0) return false
      if (want.zone !== undefined && state.zone !== want.zone) return false
      if (want.act !== undefined && state.act !== want.act) return false
      return true
    },
    {zone: expected?.zone, act: expected?.act},
    {timeout},
  )
  return readState(page)
}

export async function waitTicksAdvance(page: any, delta: number, timeoutMs = 20_000): Promise<any> {
  const start = await readState(page)
  const target = (start?.tick ?? 0) + delta
  await page.waitForFunction(
    (goal: number) => ((window as any).__msis3Verify?.read()?.tick ?? 0) >= goal,
    target,
    {timeout: timeoutMs},
  )
  return readState(page)
}

// later counts can't show an early start, since background loading fills the gaps within a few ticks
export function firstFrameReady(frame: any, map: number): boolean {
  return frame?.map === map && frame.blanks.selected === 0 && frame.blanks.shared === 0
}

export async function startActFromTitle(
  page: any,
  act: number,
  character = 1,
  timeoutMs = 120_000,
): Promise<any> {
  const map = mapForStage(act, character)
  await waitTitle(page, timeoutMs)
  await clickMenuItem(page, 'title', 1)
  await page.waitForSelector('.mm-page-acts', {timeout: 15_000})
  await clickMenuItem(page, 'acts', act - 1)
  await page.waitForSelector('.mm-page-characters', {timeout: 15_000})
  await clickMenuItem(page, 'characters', character)
  return waitPlay(page, {zone: stages[act - 1].zone, act: map, timeoutMs})
}

export async function openPauseMenu(page: any, maxTries = 12): Promise<void> {
  for (let i = 0; i < maxTries; i++) {
    const visible = await page.locator('.mm-page-pause').isVisible().catch(() => false)
    if (visible) return
    await page.keyboard.press('Enter', {delay: 80})
    const opened = await page.waitForSelector('.mm-page-pause', {timeout: 1500}).then(() => true, () => false)
    if (opened) return
    await wait(200)
  }
  throw new Error('Pause menu did not open after ' + maxTries + ' keyboard Enter presses')
}

export async function quitPlayToTitle(page: any): Promise<void> {
  await openPauseMenu(page)
  await clickMenuItem(page, 'pause', 3)
  await page.waitForSelector('.mm-page-confirm', {timeout: 10_000})
  await clickMenuItem(page, 'confirm', 1)
  await waitTitle(page, 20_000)
}

export function maxTickBurst(frameLog: any[]): number {
  let most = 0
  for (let i = 1; i < frameLog.length; i++) {
    if (frameLog[i][4] === frameLog[i - 1][4] && frameLog[i][1] > frameLog[i - 1][1]) {
      most = Math.max(most, frameLog[i][1] - frameLog[i - 1][1])
    }
  }
  return most
}

export async function verifyBaseInstrumentation(page: any, checks: CheckRecord[]): Promise<boolean> {
  const probe = await page.evaluate(() => {
    const v = (window as any).__msis3Verify
    const state = v?.read?.()
    return {
      hasVerify: Boolean(v),
      hasVm: Boolean(v?.vm),
      hasState: Boolean(state),
      drawHooked: Boolean(v?.drawHooked),
      audioHooked: Boolean(v?.audioHooked),
      modeType: typeof state?.mode,
      zoneValid: typeof state?.zone === 'number',
      tickValid: typeof state?.tick === 'number',
    }
  })
  const ok = probe.hasVerify && probe.hasVm && probe.hasState && probe.drawHooked &&
    probe.audioHooked && probe.modeType === 'string' && probe.zoneValid && probe.tickValid
  return requireInstrumentation(checks, 'vm-and-hooks', ok, probe)
}

export async function saveFailureShot(ctx: VerifyContext, page: any, name: string): Promise<string | undefined> {
  if (!ctx.options.shotsDir) return undefined
  try {
    await mkdir(ctx.options.shotsDir, {recursive: true})
    const path = join(ctx.options.shotsDir, name + '.png')
    await page.screenshot({path, timeout: 10_000})
    return path
  } catch {
    return undefined
  }
}

export function makeSyntheticWav(seconds = 0.25, hz = 440): Buffer {
  const rate = 44_100
  const samples = Math.floor(rate * seconds)
  const buf = Buffer.alloc(44 + samples * 2)
  buf.write('RIFF', 0)
  buf.writeUInt32LE(36 + samples * 2, 4)
  buf.write('WAVEfmt ', 8)
  buf.writeUInt32LE(16, 16)
  buf.writeUInt16LE(1, 20)
  buf.writeUInt16LE(1, 22)
  buf.writeUInt32LE(rate, 24)
  buf.writeUInt32LE(rate * 2, 28)
  buf.writeUInt16LE(2, 32)
  buf.writeUInt16LE(16, 34)
  buf.write('data', 36)
  buf.writeUInt32LE(samples * 2, 40)
  for (let i = 0; i < samples; i++) {
    buf.writeInt16LE(Math.round(8000 * Math.sin((2 * Math.PI * hz * i) / rate)), 44 + i * 2)
  }
  return buf
}

// build a valid OPCK v3 soundtrack archive matching web/soundtrack.ts
export function makeSyntheticOpck(entries: [string, Uint8Array][]): Buffer {
  const enc = new TextEncoder()
  const encoded = entries.map(([path, data]) => ({pathBytes: enc.encode(path), data}))
  const indexBytes = encoded.reduce((sum, entry) => sum + 2 + entry.pathBytes.length + 8, 0)
  let cursor = 20 + indexBytes
  const chunks: Buffer[] = []

  const header = Buffer.alloc(20)
  header.write('OPCK', 0, 'ascii')
  header.writeUInt32LE(3, 4)
  header.writeUInt32LE(indexBytes, 12)
  header.writeUInt32LE(encoded.length, 16)
  chunks.push(header)

  for (const entry of encoded) {
    const rec = Buffer.alloc(2 + entry.pathBytes.length + 8)
    rec.writeUInt16LE(entry.pathBytes.length, 0)
    Buffer.from(entry.pathBytes).copy(rec, 2)
    rec.writeUInt32LE(cursor, 2 + entry.pathBytes.length)
    rec.writeUInt32LE(entry.data.length, 2 + entry.pathBytes.length + 4)
    chunks.push(rec)
    cursor += entry.data.length
  }
  for (const entry of encoded) chunks.push(Buffer.from(entry.data))
  return Buffer.concat(chunks)
}

// valid OggS + Vorbis ID header (passes openSoundtrack rate check) w/ truncated payload so decodeAudioData rejects
export function makeUndecodableOggVorbis(sampleRate = 44_100): Uint8Array {
  const bytes = new Uint8Array(27 + 1 + 30 + 16)
  const view = new DataView(bytes.buffer)
  bytes.set(Buffer.from('OggS', 'ascii'), 0)
  bytes[26] = 1
  bytes[27] = 30
  bytes.set(Buffer.from('\x01vorbis', 'ascii'), 28)
  view.setUint32(28 + 12, sampleRate, true)
  bytes.fill(0xde, 58)
  return bytes
}
