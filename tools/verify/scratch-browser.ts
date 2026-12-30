// tools/verify/scratch-browser.ts
// serve stock scratch, turbowarp and offline editor bundles over loopback using the shared browser launcher

import {createHash} from 'node:crypto'
import {createReadStream, existsSync, readFileSync} from 'node:fs'
import {mkdir, open, readFile, stat, unlink} from 'node:fs/promises'
import {createServer, type Server} from 'node:http'
import type {AddressInfo} from 'node:net'
import {createRequire} from 'node:module'
import {dirname, join} from 'node:path'
import {checkRenderer, launchBrowser} from './browser.ts'
import {toolkit} from '../core/toolkit-root.mjs'
import type {CaseRunContext, GlMode, SlotMap} from './scratch-types.ts'

const require = createRequire(join(toolkit, 'package.json'))
const esbuild = require('esbuild')
const playwright = require('playwright')
const JSZip = require('jszip')

export const STOCK_LIBS = ['scratch-vm', 'scratch-render', 'scratch-storage', 'scratch-svg-renderer'] as const
const MODULES = join(toolkit, 'node_modules')
const LIB_DIRS = STOCK_LIBS.map(name => join(MODULES, '@scratch', name, 'dist/web'))
const SCAFFOLDING_PATH = join(MODULES, '@turbowarp/scaffolding/dist/scaffolding-min.js')

const GL_ARGS: Record<GlMode, readonly string[]> = Object.freeze({
  'gl-egl': ['--use-gl=angle', '--use-angle=gl-egl', '--ignore-gpu-blocklist'],
  swiftshader: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
})

const COMMON_ARGS = [
  '--autoplay-policy=no-user-gesture-required',
  '--disable-background-networking',
  '--disable-background-timer-throttling',
]

let cachedAudioBundle: Buffer | null = null
let cachedEditorBundle: Buffer | null = null

async function getAudioBundle(): Promise<Buffer> {
  if (cachedAudioBundle) return cachedAudioBundle
  const built = await esbuild.build({
    stdin: {contents: 'window.StockAudio = require("scratch-audio/dist.js")', resolveDir: toolkit},
    bundle: true, format: 'iife', write: false, minify: true, logLevel: 'silent',
  })
  cachedAudioBundle = Buffer.from(built.outputFiles[0].contents)
  return cachedAudioBundle
}

async function getEditorBundle(): Promise<Buffer> {
  if (cachedEditorBundle) return cachedEditorBundle
  const built = await esbuild.build({
    stdin: {
      contents: 'import * as S from "scratch-blocks"; window.S = S; window.StockAudio = require("scratch-audio/dist.js")',
      resolveDir: toolkit, loader: 'ts',
    },
    bundle: true, format: 'iife', write: false, minify: true, logLevel: 'silent',
  })
  cachedEditorBundle = Buffer.from(built.outputFiles[0].contents)
  return cachedEditorBundle
}

export function packageVersion(name: string): string {
  const pkgPath = join(MODULES, name, 'package.json')
  if (!existsSync(pkgPath)) return 'missing'
  return JSON.parse(readFileSync(pkgPath, 'utf8')).version ?? 'unknown'
}

export function hasScratchBlocks(): boolean {
  return existsSync(join(MODULES, 'scratch-blocks', 'package.json'))
}

export type SessionMode = 'stock' | 'turbowarp' | 'editor'

export interface BrowserSession {
  mode: SessionMode
  archivePath: string
  origin: string
  browser: any
  context: any
  page: any
  errors: string[]
  unexpected: string[]
  warnings: string[]
  close: () => Promise<void>
}

export interface OpenSessionOptions {
  mode: SessionMode
  archivePath: string
  gl: GlMode
  viewport?: {width: number, height: number}
  cpuThrottle?: number
  ctx?: CaseRunContext
}

async function closeServerSafely(server: Server): Promise<void> {
  if (!server.listening) return
  await new Promise<void>(resolve => {
    server.close(() => resolve())
    server.closeAllConnections()
  })
}

// playwright owns the process. wait for the disconnect that releases the browser lease
async function closeBrowserSafely(browser: any, ctx?: CaseRunContext, graceMs = 5000): Promise<void> {
  if (!browser) return
  // a late launch can leave less than the close grace period before the runner reports
  if (ctx) ctx.stillConnected = () => browser.isConnected?.() === true
  const disconnected = browser.isConnected?.() === false
    ? Promise.resolve()
    : new Promise<void>(resolve => {
        if (typeof browser.once === 'function') browser.once('disconnected', () => resolve())
        else resolve()
      })
  let closeTimer: NodeJS.Timeout | undefined
  try {
    await Promise.race([
      Promise.resolve().then(() => browser.close()).catch(() => {}),
      new Promise<void>(resolve => {
        closeTimer = setTimeout(resolve, graceMs)
        closeTimer.unref?.()
      }),
    ])
  } finally {
    clearTimeout(closeTimer)
  }
  let waitTimer: NodeJS.Timeout | undefined
  try {
    await Promise.race([
      disconnected,
      new Promise<void>(resolve => {
        waitTimer = setTimeout(resolve, 2000)
        waitTimer.unref?.()
      }),
    ])
  } finally {
    clearTimeout(waitTimer)
  }
  if (ctx) delete ctx.stillConnected
  if (browser.isConnected?.()) {
    const error = Error('Chromium did not disconnect before cleanup expired')
    // a finally block must not replace the original failure with the lease failure
    if (!ctx) throw error
    ctx.disconnectError = error
  }
}

function contentTypeOf(path: string): string {
  const ext = path.split('.').pop()?.toLowerCase() ?? ''
  const table: Record<string, string> = {
    html: 'text/html; charset=utf-8',
    js: 'application/javascript; charset=utf-8',
    sb3: 'application/octet-stream',
    svg: 'image/svg+xml',
    png: 'image/png',
    wav: 'audio/wav',
    mp3: 'audio/mpeg',
    ogg: 'audio/ogg',
    css: 'text/css; charset=utf-8',
  }
  return table[ext] ?? 'application/octet-stream'
}

function pageHtml(mode: SessionMode): string {
  if (mode === 'turbowarp') {
    return '<!doctype html><meta charset="utf-8"><div id="app" style="width:480px;height:360px"></div>'
      + '<script src="/scaffolding.js"></script>'
  }
  if (mode === 'editor') {
    return '<!doctype html><meta charset="utf-8"><style>html,body,#editor{width:100%;height:100%;margin:0;overflow:hidden}</style>'
      + '<canvas width="480" height="360" hidden></canvas><div id="editor"></div>'
      + STOCK_LIBS.map(lib => `<script src="/${lib}.js"></script>`).join('')
      + '<script src="/editor.js"></script>'
  }
  return '<!doctype html><meta charset="utf-8"><canvas width="480" height="360"></canvas>'
    + STOCK_LIBS.map(lib => `<script src="/${lib}.js"></script>`).join('')
    + '<script src="/audio.js"></script>'
}

// resolve a loopback asset path to a disk file path, rejecting traversal
async function resolveStaticFile(path: string, mode: SessionMode, archivePath: string): Promise<string | null> {
  if (path === 'project.sb3') return archivePath
  if (mode === 'turbowarp' && path === 'scaffolding.js') return SCAFFOLDING_PATH
  const libIndex = STOCK_LIBS.findIndex(lib => path === lib + '.js')
  if (libIndex >= 0) return join(LIB_DIRS[libIndex], path)
  if (/^chunks\/[a-zA-Z0-9_.-]+\.js$/.test(path)) {
    for (const dir of LIB_DIRS) {
      const candidate = join(dir, path)
      try {
        await stat(candidate)
        return candidate
      } catch {}
    }
  }
  if (mode === 'editor' && /^media\/(?:[\w-]+\/)*[\w.-]+$/.test(path)) {
    const candidate = join(MODULES, 'scratch-blocks', path)
    if (existsSync(candidate)) return candidate
  }
  return null
}

// stream the archive and local runtime bundles over loopback with zero external network access
export async function openRuntimeSession(options: OpenSessionOptions): Promise<BrowserSession> {
  const {mode, archivePath, gl, cpuThrottle, ctx} = options
  ctx?.throwIfAborted()
  if (ctx?.disconnectError) throw ctx.disconnectError
  const viewport = options.viewport ?? (mode === 'editor' ? {width: 1440, height: 900} : {width: 480, height: 360})
  const audioBundle = mode === 'stock' ? await getAudioBundle() : null
  const editorBundle = mode === 'editor' ? await getEditorBundle() : null
  ctx?.throwIfAborted()
  const html = pageHtml(mode)
  const unexpected: string[] = []
  const errors: string[] = []
  const warnings: string[] = []

  const server: Server = createServer(async (req, res) => {
    try {
      const reqPath = new URL(req.url ?? '/', 'http://127.0.0.1').pathname.slice(1)
      if (reqPath === '' || reqPath === 'index.html') {
        res.writeHead(200, {'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store'})
        res.end(html)
        return
      }
      if (reqPath === 'favicon.ico') {
        res.writeHead(204)
        res.end()
        return
      }
      if (reqPath === 'audio.js' && audioBundle) {
        res.writeHead(200, {'content-type': 'application/javascript; charset=utf-8', 'cache-control': 'no-store'})
        res.end(audioBundle)
        return
      }
      if (reqPath === 'editor.js' && editorBundle) {
        res.writeHead(200, {'content-type': 'application/javascript; charset=utf-8', 'cache-control': 'no-store'})
        res.end(editorBundle)
        return
      }
      const file = await resolveStaticFile(reqPath, mode, archivePath)
      if (!file) {
        unexpected.push('/' + reqPath)
        res.writeHead(404)
        res.end()
        return
      }
      const info = await stat(file)
      if (res.destroyed) return
      res.writeHead(200, {
        'content-type': contentTypeOf(reqPath),
        'content-length': info.size,
        'cache-control': 'no-store',
      })
      const stream = createReadStream(file)
      stream.on('error', err => res.destroy(err))
      res.on('close', () => stream.destroy())
      stream.pipe(res)
    } catch (error) {
      res.destroy(error as Error)
    }
  })

  await new Promise<void>((done, fail) => {
    server.once('error', fail)
    server.listen(0, '127.0.0.1', done)
  })
  const port = (server.address() as AddressInfo).port
  const origin = `http://127.0.0.1:${port}`

  let browser: any
  let closePromise: Promise<void> | null = null
  let untrack: () => void = () => {}
  const onAbort = () => { void close().catch(() => {}) }

  const close = () => {
    if (!closePromise) {
      closePromise = (async () => {
        ctx?.signal.removeEventListener('abort', onAbort)
        try {
          await closeBrowserSafely(browser, ctx)
        } finally {
          await closeServerSafely(server)
          untrack()
        }
      })()
    }
    return closePromise
  }

  untrack = ctx?.trackCleanup(close) ?? (() => {})
  ctx?.signal.addEventListener('abort', onAbort, {once: true})

  try {
    ctx?.throwIfAborted()
    const launched = await launchBrowser(playwright.chromium, {
      headless: true,
      args: [...GL_ARGS[gl], ...COMMON_ARGS],
    })
    if (ctx?.signal.aborted) {
      // abort may already have closed the server while chromium was starting
      await closeBrowserSafely(launched, ctx)
      ctx.throwIfAborted()
    }
    browser = launched
    const context = await browser.newContext({viewport, deviceScaleFactor: 1, serviceWorkers: 'block'})
    await context.route('**/*', (route: any) => {
      const url = new URL(route.request().url())
      if (url.origin === origin || url.protocol === 'blob:' || url.protocol === 'data:') return route.continue()
      unexpected.push(url.href.slice(0, 200))
      return route.abort()
    })
    const page = await context.newPage()
    await checkRenderer(page, gl)
    page.on('pageerror', (err: Error) => errors.push(err.message))
    page.on('crash', () => errors.push('Chromium renderer process crashed'))
    page.on('console', (msg: any) => {
      if (msg.type() === 'error') errors.push(msg.text().slice(0, 300))
      else if (msg.type() === 'warning' && warnings.length < 30) warnings.push(msg.text().slice(0, 300))
    })
    await page.goto(origin + '/index.html')
    if (cpuThrottle && cpuThrottle > 1) {
      const cdp = await context.newCDPSession(page)
      await cdp.send('Emulation.setCPUThrottlingRate', {rate: cpuThrottle})
    }
    ctx?.throwIfAborted()
    return {mode, archivePath, origin, browser, context, page, errors, unexpected, warnings, close}
  } catch (error) {
    await close()
    throw error
  }
}

export interface BootedVmInfo {
  freshBytes: number
  localLoadMs: number
  renderer: string | null
  targetCount: number
  brokenAssets: string[]
  contextLost: boolean
  glError: number
  scheduler: 'stock' | 'deterministic'
  syncGpu: boolean
}

export interface BootVmOptions {
  slots?: SlotMap
  simSprite?: string
  startAndGreenFlag?: boolean
  seed?: number
  // stock cases keep scratch-vm wall-clock scheduling & 500ms WARP_TIME; tape replays opt in explicitly
  deterministicStep?: boolean
  // synchronize webgl after each step (default true in stock mode, matching scratch-5g/entries.ts)
  syncGpu?: boolean
}

// load the served /project.sb3 in stock scratch-vm or turbowarp scaffolding and install window.__msis3 helpers
export async function bootVmInPage(
  session: BrowserSession,
  options: BootVmOptions = {},
): Promise<BootedVmInfo> {
  const isTurboWarp = session.mode === 'turbowarp'
  const {
    slots = {},
    simSprite = 'Campaign Simulation',
    startAndGreenFlag = false,
    seed = 7001,
    deterministicStep = isTurboWarp,
    syncGpu = !isTurboWarp,
  } = options
  return session.page.evaluate(async (cfg: {
    isTurboWarp: boolean
    slots: SlotMap
    simSprite: string
    startAndGreenFlag: boolean
    seed: number
    deterministicStep: boolean
    syncGpu: boolean
  }) => {
    const w = window as any
    const pick = (mod: any, key: string) => (typeof mod === 'function' ? mod : mod?.[key] ?? mod?.default)
    let vm: any
    let renderer: any
    let localLoadMs = 0

    const bytes = await (await fetch('/project.sb3')).arrayBuffer()
    const t0 = performance.now()
    if (cfg.isTurboWarp) {
      const mount = document.getElementById('app') ?? document.createElement('div')
      mount.style.cssText = 'width:480px;height:360px'
      if (!mount.parentElement) document.body.replaceChildren(mount)
      const scaffolding = new w.Scaffolding.Scaffolding()
      scaffolding.shouldConnectPeripherals = false
      scaffolding.setup()
      scaffolding.appendTo(mount)
      vm = scaffolding.vm
      vm.runtime.compilerOptions.enabled = true
      vm.setTurboMode(false)
      await scaffolding.loadProject(bytes)
      renderer = vm.runtime.renderer
    } else {
      vm = new (pick(w.VirtualMachine, 'VirtualMachine'))()
      renderer = new (pick(w.ScratchRender, 'ScratchRender'))(document.querySelector('canvas'))
      vm.attachRenderer(renderer)
      vm.attachStorage(new (pick(w.ScratchStorage, 'ScratchStorage'))())
      vm.attachV2BitmapAdapter(new w.ScratchSVGRenderer.BitmapAdapter())
      vm.attachAudioEngine(new (pick(w.StockAudio, 'AudioEngine'))())
      vm.setCompatibilityMode(true)
      await vm.loadProject(bytes)
    }
    localLoadMs = performance.now() - t0

    const rt = vm.runtime
    const encoder = new TextEncoder()
    const saveBytes = () => encoder.encode(vm.toJSON()).length
    const freshBytes = saveBytes()
    const vars: Record<string, any> = {}

    const index = () => {
      const stage = rt.getTargetForStage()
      for (const v of Object.values<any>(stage.variables)) vars[v.name] = v
      const simClone = rt.targets.find((t: any) => !t.isOriginal && t.getName() === cfg.simSprite)
      const simOrig = rt.targets.find((t: any) => t.isOriginal && t.getName() === cfg.simSprite)
      const simTarget = simClone ?? simOrig
      if (simTarget) {
        for (const v of Object.values<any>(simTarget.variables)) vars[v.name] = v
      }
      for (const [owner, idx, name] of Object.values<any>(cfg.slots)) {
        const listName = owner ? 'simulation registers' : 'scene registers'
        if (vars[listName]) {
          vars[name] = {
            get value() { return vars[listName]?.value[idx - 1] },
            set value(val: unknown) { vars[listName].value[idx - 1] = val },
          }
        }
      }
    }
    index()

    const maxListLength = () => {
      let max = {target: '', list: '', length: 0}
      for (const t of rt.targets) {
        for (const v of Object.values<any>(t.variables)) {
          if (v.type === 'list' && Array.isArray(v.value) && v.value.length > max.length) {
            max = {target: t.getName(), list: v.name, length: v.value.length}
          }
        }
      }
      return max
    }

    const v = (name: string) => vars[name]?.value
    const n = (name: string) => Number(v(name))
    const set = (values: Record<string, unknown>) => {
      for (const [key, val] of Object.entries(values)) {
        if (!vars[key]) throw new Error('Unknown VM variable: ' + key)
        vars[key].value = val
      }
    }
    const readFields = (names: readonly string[]) => Object.fromEntries(names.map(k => [k, v(k)]))

    const keys = new Set<string>()
    const press = (key: string, isDown: boolean) => {
      if (isDown === keys.has(key)) return
      if (isDown) keys.add(key)
      else keys.delete(key)
      vm.postIOData('keyboard', {key, isDown})
    }
    const hold = (next: string[]) => {
      for (const key of [...keys]) if (!next.includes(key)) press(key, false)
      for (const key of next) press(key, true)
    }

    if (!cfg.isTurboWarp) vm.start()
    clearInterval(rt._steppingInterval)
    rt.currentStepTime = 1000 / 30
    if (cfg.deterministicStep) {
      let used = false
      rt.sequencer.timer = {
        start() { used = false },
        timeElapsed() { const old = used; used = true; return old ? 25 : 0 },
      }
      if (!cfg.isTurboWarp) {
        Object.defineProperty(rt.sequencer.constructor, 'WARP_TIME', {get: () => Infinity, configurable: true})
      }
    }

    let random = cfg.seed
    const step = (checkStall = true) => {
      const before = Math.random
      Math.random = () => ((random = (Math.imul(1664525, random) + 1013904223) >>> 0) / 4294967296)
      try {
        rt._step()
      } finally {
        Math.random = before
      }
      if (cfg.syncGpu) {
        renderer.gl.finish()
        if (renderer.gl.isContextLost()) throw new Error('WebGL context lost')
      }
      if (checkStall && (v('campaign phase') === 'error' || !rt.threads.length)) {
        throw new Error('Runtime stalled: ' + JSON.stringify({
          phase: v('campaign phase'), act: v('campaign act index'), mode: v('mode'),
          ticks: v('stage_ticks'), threads: rt.threads.length,
        }))
      }
    }
    const tap = (key: string) => { press(key, true); step(); press(key, false); step() }
    const sleep = () => new Promise<void>(r => setTimeout(r, 0))
    const until = async (ok: () => boolean, max = 2000) => {
      let i = 0
      while (!ok() && i++ < max) {
        step()
        if (i % 20 === 0) await sleep()
      }
      if (!ok()) {
        throw new Error('Condition timeout after ' + max + ' steps: ' + JSON.stringify({
          phase: v('campaign phase'), act: v('campaign act index'), mode: v('mode'),
          ticks: v('stage_ticks'), pick: v('campaign menu pick'),
        }))
      }
    }

    const enterAct = async (act: number) => {
      if (v('campaign phase') !== 'select') tap('m')
      await until(() => v('campaign phase') === 'select')
      for (let i = 0; i < 14 && n('campaign menu pick') !== act; i++) tap('ArrowRight')
      if (n('campaign menu pick') !== act) throw new Error('Menu could not pick act ' + act)
      press('z', true); step(); press('z', false)
      await until(() => v('campaign phase') === 'play' && n('campaign act index') === act && n('stage_ticks') >= 2, 3500)
      index()
    }

    const digestBytes = async (buf: Uint8Array) => {
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', new Uint8Array(buf)))
      return Array.from(hash, b => b.toString(16).padStart(2, '0')).join('')
    }

    const frameDigest = async (capture = false) => {
      // turbowarp skips clean draws, but the browser may have discarded the buffer since the last step
      if (cfg.isTurboWarp) renderer.dirty = true
      renderer.draw()
      const gl = renderer.gl
      if (gl.isContextLost()) throw new Error('WebGL context lost')
      const err = gl.getError()
      if (err) throw new Error('WebGL error ' + err)
      const px = new Uint8Array(gl.drawingBufferWidth * gl.drawingBufferHeight * 4)
      gl.readPixels(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight, gl.RGBA, gl.UNSIGNED_BYTE, px)
      if (cfg.isTurboWarp) {
        const readError = gl.getError()
        if (readError) throw new Error('WebGL readPixels error ' + readError)
      }
      // require visible non-black rgb pixels so black opaque (0,0,0,255) & transparent clears fail
      let nonBlackPixels = 0
      for (let i = 0; i < px.length; i += 4) {
        if (px[i + 3] !== 0 && (px[i] !== 0 || px[i + 1] !== 0 || px[i + 2] !== 0)) {
          nonBlackPixels++
        }
      }
      const nonEmpty = nonBlackPixels > 0
      // capture while the same drawing buffer is still available, before yielding to the browser
      const png = capture ? gl.canvas.toDataURL('image/png').split(',')[1] : undefined
      return {
        png,
        sha256: await digestBytes(px),
        nonEmpty,
        nonBlackPixels,
        width: gl.drawingBufferWidth,
        height: gl.drawingBufferHeight,
      }
    }

    const originals = rt.targets.filter((t: any) => t.isOriginal)
    const brokenAssets = originals.flatMap((t: any) =>
      [...t.sprite.costumes, ...t.sprite.sounds]
        .filter((item: any) => item.broken || !item.asset || (item.skinId == null && item.soundId == null))
        .map((item: any) => `${t.getName()}/${item.name}`),
    )
    const gl = renderer.gl
    const debugExt = gl.getExtension('WEBGL_debug_renderer_info')
    const rendererName = debugExt ? gl.getParameter(debugExt.UNMASKED_RENDERER_WEBGL) : null

    if (cfg.startAndGreenFlag) {
      vm.greenFlag()
      step(false)
      index()
    }

    w.__msis3 = {
      vm, rt, renderer, vars, index, v, n, set, readFields, press, hold, tap, step, until, sleep, enterAct,
      saveBytes, maxListLength, frameDigest, digestBytes, resetSeed: (next = cfg.seed) => { random = next },
    }
    return {
      freshBytes, localLoadMs, renderer: rendererName, targetCount: originals.length, brokenAssets,
      contextLost: gl.isContextLost(), glError: gl.getError(),
      scheduler: cfg.deterministicStep ? 'deterministic' : 'stock',
      syncGpu: cfg.syncGpu,
    }
  }, {isTurboWarp, slots, simSprite, startAndGreenFlag, seed, deterministicStep, syncGpu})
}

export interface ExportedSb3Info {
  path: string
  archiveBytes: number
  archiveSha256: string
  vmJsonBytes: number
  vmJsonSha256: string
  zipJsonBytes: number
  zipJsonSha256: string
  jsonExactMatch: boolean
}

let exportCounter = 0

// stream vm.saveProjectSb3() chunks back to node and verify the written archive's project.json against vm.toJSON()
export async function exportVmSb3(
  session: BrowserSession,
  destPath: string,
  vmLookup = 'window.__msis3.vm',
  ctx?: CaseRunContext,
): Promise<ExportedSb3Info> {
  ctx?.throwIfAborted()
  await mkdir(dirname(destPath), {recursive: true})
  ctx?.throwIfAborted()
  const fnName = '__msis3ExportChunk_' + (++exportCounter)
  const file = await open(destPath, 'w')
  let closing: Promise<void> | undefined
  const closeFile = () => closing ??= file.close()
  let removing: Promise<void> | undefined
  const discard = () => removing ??= closeFile().catch(() => {}).then(() => unlink(destPath))
  const untrackFile = ctx?.trackCleanup(discard) ?? (() => {})
  const archiveHash = createHash('sha256')
  let archiveBytes = 0

  let vmMeta: {vmJsonBytes: number, vmJsonSha256: string, blobSize: number}
  let completed = false
  try {
    ctx?.throwIfAborted()
    await session.page.exposeFunction(fnName, async (chunkBase64: string) => {
      ctx?.throwIfAborted()
      if (closing) throw new Error('Export file closed')
      const buf = Buffer.from(chunkBase64, 'base64')
      await file.writeFile(buf)
      archiveBytes += buf.length
      archiveHash.update(buf)
    })
    ctx?.throwIfAborted()
    vmMeta = await session.page.evaluate(async ({fnName, vmLookup}: {fnName: string, vmLookup: string}) => {
      const vm = vmLookup === 'window.vm' ? (window as any).vm : (window as any).__msis3.vm
      const peak = vmLookup === 'window.__sk.peak' ? (window as any).__sk.peak : null
      if (vmLookup === 'window.__sk.peak' && (!peak?.json || !peak.blob)) throw Error('Missing peak stock VM export')
      const jsonText: string = peak ? peak.json : vm.toJSON()
      const jsonBytes = new TextEncoder().encode(jsonText)
      const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', jsonBytes))
      const vmJsonSha256 = Array.from(digest, b => b.toString(16).padStart(2, '0')).join('')
      const blob: Blob = peak ? peak.blob : await vm.saveProjectSb3()
      const chunkSize = 131072
      for (let start = 0; start < blob.size; start += chunkSize) {
        const bytes = new Uint8Array(await blob.slice(start, start + chunkSize).arrayBuffer())
        let binary = ''
        for (let i = 0; i < bytes.length; i += 8192) {
          binary += String.fromCharCode(...bytes.subarray(i, i + 8192))
        }
        await (window as any)[fnName](btoa(binary))
      }
      return {vmJsonBytes: jsonBytes.length, vmJsonSha256, blobSize: blob.size}
    }, {fnName, vmLookup})
    await closeFile()
    ctx?.throwIfAborted()
    if (archiveBytes !== vmMeta.blobSize) {
      throw new Error(`Exported sb3 truncated: wrote ${archiveBytes} of ${vmMeta.blobSize} bytes`)
    }
    const archiveSha256 = archiveHash.digest('hex')
    const bytes = await readFile(destPath, {signal: ctx?.signal})
    ctx?.throwIfAborted()
    const zip = await JSZip.loadAsync(bytes)
    ctx?.throwIfAborted()
    const project = zip.file('project.json')
    if (!project) throw Error('Missing project.json in exported sb3')
    const projectBuf: Buffer = await project.async('nodebuffer')
    ctx?.throwIfAborted()
    const zipJsonSha256 = createHash('sha256').update(projectBuf).digest('hex')
    completed = true
    return {
      path: destPath,
      archiveBytes,
      archiveSha256,
      vmJsonBytes: vmMeta.vmJsonBytes,
      vmJsonSha256: vmMeta.vmJsonSha256,
      zipJsonBytes: projectBuf.length,
      zipJsonSha256,
      jsonExactMatch: zipJsonSha256 === vmMeta.vmJsonSha256,
    }
  } finally {
    untrackFile()
    if (!completed) await discard().catch(() => {})
  }
}
