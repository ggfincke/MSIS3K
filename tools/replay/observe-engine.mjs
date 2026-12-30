// tools/replay/observe-engine.mjs
// reusable browser replay runner, trace cache w/ superset reuse & persistent archive page pool for observe & workers

import {launchBrowser} from '../verify/browser.ts'
import {createServer} from 'node:http'
import {createHash} from 'node:crypto'
import {readFile, writeFile, mkdir, rm, link, stat, lstat, rename} from 'node:fs/promises'
import {execFileSync} from 'node:child_process'
import {unlinkSync} from 'node:fs'
import {tmpdir, homedir, cpus} from 'node:os'
import {gzipSync, gunzipSync} from 'node:zlib'
import {createRequire} from 'node:module'
import {resolve, join, dirname, relative} from 'node:path'
import {fileURLToPath} from 'node:url'
import {root, toolkit, sha, toolkitIdentity} from '../core/toolkit.mjs'
import {readPointer} from '../core/archives.mjs'
import {normalizeTape, OBSERVE_OUT_VERSION, OBSERVE_CRASH_EXIT, OBSERVE_SLOT_WAIT, OBSERVE_SLOT_TAKEN, OBSERVE_MISMATCH} from './tape.mjs'
import {SK_FIRST, SK_ZONES, skRoute} from './sk-replay.ts'
import {STORAGE_KEY, extensionResources} from '../core/turbowarp-extensions.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {compareMapProblems} from '../gate/gate-policy.mjs'
import {readRendererFingerprint, sameRendererFingerprint} from '../gate/checkpoints.ts'
import {
  OBSERVER_CAPTURE_VERSION, OBSERVE_CRASH_PREFIX, exactJson, restore, Comparison, expectations, renamer, renameTrace,
  normalizeSideOptions, isSupersetOptions, projectSupersetTrace, completeTrace, isCompatibleTrace,
  combineComparisonVerdict, tracePlacement, stripTracesForOut, captureComparisonPayload,
  verifyLiveAgainstCachedHits, formatFixedListFault,
} from './observe-core.mjs'

const require = createRequire(join(toolkit, 'package.json'))
const {build} = require('esbuild')
const {chromium} = require('playwright')
const JSZip = require('jszip')

const HTML = '<!doctype html><html lang="en"><meta charset="utf-8"><title>MSIS3 observer</title><small id="status">loading</small><div id="app" style="width:640px;height:360px"></div><script type="module" src="/observer.js"></script></html>'
const TRACE_CACHE_VERSION = OBSERVER_CAPTURE_VERSION
const ALLOWED_ARGS = new Set(['zone', 'tape', 'artifact', 'compare', 'compare-tape', 'simulation-values', 'simulation-zone', 'shift', 'out', 'ignore', 'ignore-initial', 'ignore-pattern', 'ignore-kind', 'ignore-target', 'target-groups', 'trace-local', 'trace-sounds', 'max-differences', 'local-storage', 'snapshot', 'snapshot-scale', 'snapshot-dump', 'snapshot-tie-margin', 'tie-neighbours', 'tie-match', 'tie-tolerance', 'tie-share', 'tie-run', 'refresh', 'jitter', 'rename-map', 'rename-map-sha256', 'expect', 'trace-cache', 'traces', 'verify-cache-hit'])
for (const option of ['sk-route', 'sk-evidence', 'sk-input']) ALLOWED_ARGS.add(option)
const HOST = {arch: process.arch, platform: process.platform, cpu: cpus()[0]?.model ?? null}

// sidecars need a live, single-archive run. the normal output and cache contracts stay independent
async function scopedReplay (args, tape) {
  if (!['sk-route', 'sk-evidence', 'sk-input'].some(name => name in args)) return null
  const id = args['sk-route'], archiveZone = args.zone
  if (!id || !args['sk-evidence'] || !args.tape || !archiveZone || args.compare || args['compare-tape'] ||
      args.jitter || args['verify-cache-hit'] || args['trace-cache'] === 'on') {
    throw new Error('--sk-route ZONE/TAPE --sk-evidence FILE needs --zone and --tape, one live archive and a fixed refresh')
  }
  if (args.out && resolve(args.out) === resolve(args['sk-evidence'])) throw new Error('Use a separate evidence file')
  const index = SK_ZONES.indexOf(id.split('/')[0])
  if (archiveZone === 'multi' && index >= 0) {
    tape.events[1] = [{set: {s3k_zone_index: SK_FIRST + index}}, ...tape.events[1] ?? []]
  }
  skRoute(id, tape, archiveZone)
  if (!args['sk-input']) return {id, archiveZone}
  const bytes = await readFile(resolve(args['sk-input']))
  const controls = normalizeTape(JSON.parse(bytes.toString('utf8')))
  if (controls.localStorage || Object.keys(controls.expect).length || Object.values(controls.events).flat().some(event => event.set)) {
    throw new Error('--sk-input takes only key and pad events indexed by VM step')
  }
  return {id, archiveZone, physical: controls.events, inputSha256: sha(bytes)}
}

// long campaigns exceed the browser protocol's single-message limit if every sampled field
// is marshalled as a separate object. keep the sidecar plain JSON, in bounded chunks
async function * evidenceJson (header, counts, read) {
  yield JSON.stringify(header).slice(0, -1)
  for (const [key, length] of Object.entries(counts)) {
    yield ',"' + key + '":['
    const count = key === 'ticks' ? 256 : 1024
    for (let offset = 0; offset < length; offset += count) {
      if (offset) yield ','
      yield await read([key, offset, count])
    }
    yield ']'
  }
  yield '}\n'
}
// a long text keeps its head & a digest of the whole, so a mismatch line stays under the 4,096 bytes a pipe takes whole
const cut = text => text.length > 80 ? text.slice(0, 60) + '~' + sha(text).slice(0, 16) : text
// typed json keeps 1 & '1' apart
const mismatchLine = ({tick, kind, name = null, run, a = null, b = null}) =>
  OBSERVE_MISMATCH + JSON.stringify({tick, kind, name: name && cut(name), run, a: cut(exactJson(a)), b: cut(exactJson(b))})
const isWebglLossMessage = message => typeof message === 'string' && (message.includes('Observer WebGL context lost') || message.includes('Could not get WebGL context:'))

export function parseObserveArgv (argv) {
  const args = {}
  for (let i = 0; i < argv.length; i += 2) {
    const name = argv[i]?.slice(2), value = argv[i + 1]
    if (!argv[i]?.startsWith('--') || !ALLOWED_ARGS.has(name) || value === undefined || value.startsWith('--') || Object.hasOwn(args, name)) {
      throw new Error('Unexpected observe flag near ' + (argv[i] ?? ''))
    }
    args[name] = value
  }
  return args
}

// a fast desktop needs 80 s to load the campaign & a hosted runner is up to 2.5 times slower
const LOAD_LIMIT_SECONDS = 600

// machine-wide slot lockfile semaphore (OBSERVE_SLOTS, default 3)
function createSlotManager () {
  const uid = process.getuid?.()
  const dir = join(tmpdir(), 'msis3-observe-slots-' + (uid ?? 'user'))
  const slots = Number(process.env.OBSERVE_SLOTS ?? 3)
  if (!(Number.isInteger(slots) && slots >= 1)) throw new Error('OBSERVE_SLOTS must be a whole number of at least 1, not ' + process.env.OBSERVE_SLOTS)
  const alive = pid => { try { process.kill(pid, 0); return true } catch (error) { return error.code === 'EPERM' } }
  let held = null, taking = null, generation = 0, seq = 0

  async function reclaim (path, text) {
    const guard = path + '.reclaim'
    try { await mkdir(guard) } catch (error) {
      if (error.code !== 'EEXIST') throw error
      if (Date.now() - (await stat(guard).catch(() => null))?.mtimeMs > 10000) await rm(guard, {recursive: true, force: true})
      return
    }
    try { if (await readFile(path, 'utf8').catch(() => null) === text) await rm(path, {force: true}) } finally { await rm(guard, {recursive: true, force: true}) }
  }

  async function acquire (logErr) {
    await mkdir(dir, {recursive: true, mode: 0o700})
    const infoDir = await lstat(dir)
    if (!infoDir.isDirectory() || (uid !== undefined && (infoDir.uid !== uid || (infoDir.mode & 0o077)))) throw new Error('Observer slot directory must be private and owned by this user: ' + dir)
    const mine = join(dir, process.pid + '-' + Date.now() + '-' + (++seq) + '.pid')
    await writeFile(mine, String(process.pid), {flag: 'wx', mode: 0o600})
    const since = Date.now()
    let acquired = null
    try {
      for (let waited = false; ; waited = true) {
        for (let i = 0; i < slots; i++) {
          const path = join(dir, i + '.lock')
          try {
            await link(mine, path)
            acquired = path
            if (waited) logErr(OBSERVE_SLOT_TAKEN + ' ' + i + ' after ' + Math.round((Date.now() - since) / 1000) + ' s')
            return path
          } catch (error) { if (error.code !== 'EEXIST') throw error }
          const info = await lstat(path).catch(error => { if (error.code !== 'ENOENT') throw error })
          if (!info) continue
          if (!info.isFile() || (uid !== undefined && info.uid !== uid)) throw new Error('Unexpected observer slot owner or type: ' + path)
          const text = await readFile(path, 'utf8').catch(error => { if (error.code !== 'ENOENT') throw error; return null })
          const pid = Number(text)
          if (text !== null && (text === '' ? Date.now() - info.mtimeMs > 10000 : !(Number.isInteger(pid) && pid > 0 && alive(pid)))) await reclaim(path, text)
        }
        if (!waited) logErr(OBSERVE_SLOT_WAIT + ': all ' + slots + ' in ' + dir + ' are held')
        await new Promise(done => setTimeout(done, 2000))
      }
    } catch (error) {
      if (acquired) await rm(acquired, {force: true}).catch(() => {})
      throw error
    } finally { await rm(mine, {force: true}).catch(() => {}) }
  }

  process.on('exit', () => { if (held) try { unlinkSync(held) } catch {} })
  return {
    take (logErr) {
      if (taking) return taking
      const gen = generation
      taking = acquire(logErr).then(path => {
        if (gen !== generation) { try { unlinkSync(path) } catch {} return }
        held = path
      }, error => {
        if (gen === generation) taking = null
        throw error
      })
      return taking
    },
    release () {
      generation++
      if (held) { try { unlinkSync(held) } catch {} held = null }
      taking = null
    },
  }
}

export async function createObserveEngine ({persistent = false, maxWarmPages = 2, mode = persistent ? 'worker' : 'subprocess'} = {}) {
  // ! node queues output in memory once a pipe is full, & a killed run loses that queue. blocking writes keep every
  // mismatch line printed before the kill
  for (const stream of [process.stdout, process.stderr]) stream._handle?.setBlocking?.(true)
  const channel = process.env.OBSERVE_BROWSER_CHANNEL || undefined
  // share gl & renderer env fingerprint w/ gate checkpoints so renderer changes invalidate trace caches too
  const renderer = readRendererFingerprint(process.env)
  const {glBackend, glArgs, glSync, rendererEnv} = renderer

  // bundle observer-browser.mjs & probe toolkit identity once per engine (hoisted out of every comparison!)
  const bundled = await build({
    entryPoints: [join(root, 'tools/replay/observer-browser.mjs')],
    bundle: true, write: false, format: 'esm', platform: 'browser', target: 'es2022',
    nodePaths: [join(toolkit, 'node_modules')], external: ['node:*'], logLevel: 'silent', absWorkingDir: root,
  })
  const extensionFiles = await extensionResources()
  const pageJs = bundled.outputFiles[0].contents
  // * include host capture engine bytes & renderer fingerprint so host capture/env changes invalidate cached captures
  const hostEngineSha = sha(await readFile(fileURLToPath(import.meta.url)))
  const observerIdentity = sha(JSON.stringify({
    captureVersion: OBSERVER_CAPTURE_VERSION,
    hostEngine: hostEngineSha,
    page: sha(bundled.outputFiles[0].text.split(relative(root, toolkit)).join('<toolkit>')),
    html: sha(HTML),
    extensions: extensionFiles.map(({route, bytes}) => [route, sha(bytes)]),
    gl: glBackend,
    glArgs,
    glSync,
    rendererEnv,
  }))
  const toolkitId = await toolkitIdentity()
  const slotManager = createSlotManager()

  // archive bytes & parsed metadata cached by path/sha within a persistent worker
  const archiveMetaCache = new Map()
  const servedArchives = new Map()
  const servedRefs = new Map()
  const staticResources = new Map([
    ['/', [HTML, 'text/html']],
    ['/observer.js', [pageJs, 'text/javascript']],
    ...extensionFiles.map(({route, bytes}) => [route, [bytes, 'text/javascript']]),
  ])

  const server = createServer((request, response) => {
    let pathname
    try { pathname = new URL(request.url, 'http://localhost').pathname } catch { response.writeHead(400).end(); return }
    const hit = staticResources.get(pathname) ?? servedArchives.get(pathname)
    if (!hit) { response.writeHead(404).end(); return }
    response.writeHead(200, {'Content-Type': hit[1], 'Cache-Control': 'no-store'}).end(hit[0])
  })

  let origin = null, browser = null, startup = null, closing = false, lostError = null, lostMeta = null
  let cachedBrowserVersion = null, activeRuns = 0, browserLaunchSeq = 0, browserPid = null, nextPageId = 1
  const pendingCalls = new Set()
  // warm pages keyed by `${sha256}:${scale ?? 1}` -> array of {key, context, page, clock, inUse, lastUsed, blockedCount, guards}
  const warmPages = []
  let pendingPages = 0

  function evictSlot (slot) {
    slot.failed = true
    const idx = warmPages.indexOf(slot)
    if (idx < 0) return
    warmPages.splice(idx, 1)
    if (!slot.inUse && !closing) void slot.context.close().catch(() => {})
  }

  function lose (error, meta = null) {
    if (!lostError) {
      lostError = error
      lostMeta = meta
    }
    for (const reject of pendingCalls) reject(lostError)
  }

  async function whileConnected (operation) {
    if (lostError) throw lostError
    const loss = Promise.withResolvers()
    pendingCalls.add(loss.reject)
    try { return await Promise.race([operation(), loss.promise]) } finally { pendingCalls.delete(loss.reject) }
  }

  async function ensureBrowser (logErr) {
    if (browser && !lostError) return browser
    if (startup) return startup
    startup = (async () => {
      lostError = null
      lostMeta = null
      closing = false
      try {
        await slotManager.take(logErr)
        if (!server.listening) {
          await new Promise((done, fail) => server.once('error', fail).listen(0, '127.0.0.1', done))
          origin = `http://127.0.0.1:${server.address().port}/`
        }
        const launched = await launchBrowser(chromium, {headless: true, channel, args: glArgs})
        browser = launched
        browserLaunchSeq++
        browserPid = typeof launched.process === 'function' ? launched.process()?.pid ?? null : null
        launched.on('disconnected', () => {
          // a late disconnect after a close timeout belongs to the previous browser
          if (browser !== launched) return
          for (const slot of warmPages) slot.failed = true
          warmPages.length = 0
          browser = null
          browserPid = null
          if (!closing) {
            if (activeRuns > 0) lose(new Error('Observer browser disconnected (it crashed or was killed or closed)'), {crashClass: 'disconnect', side: null, phase: 'browser'})
            else slotManager.release()
          }
        })
        cachedBrowserVersion = launched.version()
        return launched
      } catch (error) {
        if (!browser) slotManager.release()
        throw error
      }
    })()
    try { return await startup } finally { startup = null }
  }

  async function probeBrowserVersion (useCache, logErr) {
    if (cachedBrowserVersion) return cachedBrowserVersion
    if (useCache) {
      try {
        const {registry} = require('playwright-core/lib/coreBundle').registry
        const name = channel === 'chromium-tip-of-tree' ? 'chromium-tip-of-tree-headless-shell'
          : channel && registry.isChromiumAlias(channel) ? 'chromium' : channel ?? 'chromium-headless-shell'
        const executable = registry.findExecutable(name).executablePath()
        const output = execFileSync(executable, ['--version'], {encoding: 'utf8', timeout: 5000}).trim()
        const version = / (\d+(?:\.\d+){3})$/.exec(output)?.[1]
        if (version) { cachedBrowserVersion = version; return version }
      } catch {}
    }
    return (await ensureBrowser(logErr)).version()
  }

  async function closeBrowser () {
    for (const slot of warmPages) slot.failed = true
    warmPages.length = 0
    if (!browser) return null
    const target = browser
    browser = null
    browserPid = null
    closing = true
    let timer
    try {
      return await Promise.race([
        target.close().then(() => null, error => 'close rejected: ' + String(error?.message ?? error).split('\n')[0]),
        new Promise(done => { timer = setTimeout(done, 10000, 'close timed out after 10 s') }),
      ])
    } finally { clearTimeout(timer); closing = false }
  }

  async function archiveMeta (subject) {
    const cached = archiveMetaCache.get(subject.sha256)
    if (cached) return cached
    const project = JSON.parse(await (await JSZip.loadAsync(subject.bytes)).file('project.json').async('string'))
    const clock = archiveSettings(project.targets.find(target => target.isStage)).framerate === 0 ? 'tick' : 'real'
    const targetNames = project.targets.filter(target => !target.isStage).map(target => target.name)
    const meta = {clock, targetNames}
    archiveMetaCache.set(subject.sha256, meta)
    return meta
  }

  async function evictIdlePages (partnerKey = null) {
    while (warmPages.length + pendingPages > maxWarmPages) {
      const idle = warmPages.filter(slot => !slot.inUse).sort((a, b) => a.lastUsed - b.lastUsed)
      if (!idle.length) break
      // a cached partner may still need its page for rows, pixels or the terminal tick
      const victim = idle.find(slot => slot.key !== partnerKey) ?? idle[0]
      warmPages.splice(warmPages.indexOf(victim), 1)
      await victim.context.close().catch(() => {})
    }
  }

  async function checkoutPage (side, snapshotScale, storageSeed, logErr, partnerKey) {
    const key = side.pageKey
    if (persistent && browser && !lostError) {
      const reusable = warmPages.find(slot => slot.key === key && !slot.inUse && !slot.failed && !slot.page?.isClosed?.())
      if (reusable) {
        reusable.inUse = true
        reusable.lastUsed = Date.now()
        reusable.externalRequests = 0
        reusable.blocked = false
        reusable.pageError = null
        reusable.sideName = side.name
        reusable.phase = 'before-warm-reuse'
        reusable.reuseCount++
        const diagCtx = {
          mode, pid: process.pid, browserLaunchSeq, browserPid,
          side: side.name, archiveSha256: side.subject.sha256,
          pageId: reusable.pageId, reuseCount: reusable.reuseCount,
        }
        try {
          const fixedCheck = await whileConnected(() => reusable.page.evaluate(ctx => window.msis3Observer.checkFixedLists('before-warm-reuse', ctx), diagCtx))
          if (!fixedCheck?.ok) {
            const detail = formatFixedListFault(fixedCheck)
            logErr('observe: fixed-list fault ' + detail)
            throw new Error(detail)
          }
          reusable.phase = 'reset-storage'
          await whileConnected(() => reusable.page.evaluate(seed => window.msis3Observer.resetStorage(seed), storageSeed?.values ?? null))
          logErr('observe: page side=' + side.name + ' archive=' + side.subject.sha256.slice(0, 12) + ' source=warm pageId=' + reusable.pageId + ' reuse=' + reusable.reuseCount + ' warmPages=' + warmPages.length + ' browser=#' + browserLaunchSeq + ' browserPid=' + (browserPid ?? '-'))
          return reusable
        } catch (error) {
          reusable.failed = true
          await releasePage(reusable, true)
          throw error
        }
      }
    }
    const target = await ensureBrowser(logErr)
    if (target.version() !== side.key.browser.version) throw new Error('Browser changed after cache lookup')
    const route = '/a-' + side.subject.sha256.slice(0, 16) + '.sb3'
    servedArchives.set(route, [side.subject.bytes, 'application/octet-stream'])
    servedRefs.set(route, (servedRefs.get(route) ?? 0) + 1)
    let context = null, slot = null
    if (persistent) pendingPages++
    try {
      // reserve before yielding so simultaneous misses each make room before loading
      if (persistent) await evictIdlePages(partnerKey)
      context = await target.newContext({
        viewport: {width: 880, height: 480},
        ...(snapshotScale === null ? {} : {deviceScaleFactor: snapshotScale}),
      })
      slot = {
        key, context, page: null, clock: null, inUse: true, lastUsed: Date.now(),
        externalRequests: 0, blocked: false, pageError: null, failed: false, guards: new Set(),
        pageId: nextPageId++, reuseCount: 0, sideName: side.name, archiveSha256: side.subject.sha256, phase: 'load',
      }
      await context.route(url => !url.href.startsWith(origin), reqRoute => {
        slot.externalRequests++
        slot.blocked = true
        logErr('blocked external request ' + reqRoute.request().url())
        const aborted = reqRoute.abort()
        slot.guards.add(aborted)
        aborted.finally(() => slot.guards.delete(aborted)).catch(() => {})
        return aborted
      })
      if (storageSeed) {
        await context.addInitScript(([local, sKey, value]) => {
          if (location.href.startsWith(local)) localStorage.setItem(sKey, value)
        }, [origin, STORAGE_KEY, JSON.stringify({time: 0, data: storageSeed.values})])
      }
      const page = await context.newPage()
      slot.page = page
      page.on('crash', () => {
        const active = slot.inUse
        evictSlot(slot)
        if (active) lose(new Error('Observer page ' + slot.sideName + ' crashed (its renderer process died: out of memory, a gpu fault or a kill)'), {crashClass: 'renderer', side: slot.sideName, phase: slot.phase})
      })
      page.on('close', () => {
        const active = slot.inUse
        evictSlot(slot)
        if (!closing && active) lose(new Error('Observer page ' + slot.sideName + ' closed under the run (its browser was closed or killed)'), {crashClass: 'close', side: slot.sideName, phase: slot.phase})
      })
      // the gpu process can die without a page crash. don't cache frames from a lost context
      await page.addInitScript(() => {
        window.addEventListener('webglcontextlost', () => { throw new Error('Observer WebGL context lost') }, true)
      })
      const failed = new Promise((_, reject) => page.on('pageerror', error => {
        slot.pageError ??= error.message
        const failure = new Error('Observer page failed: ' + error.message)
        if (slot.inUse && isWebglLossMessage(error.message)) lose(failure, {crashClass: 'webgl', side: slot.sideName, phase: slot.phase})
        evictSlot(slot)
        reject(failure)
      }))
      failed.catch(() => {})
      await whileConnected(() => page.goto(origin + '?game=a-' + side.subject.sha256.slice(0, 16)))
      // * treat a load timeout as a retryable machine accident (OBSERVE_CRASH_EXIT), never a silent non-retried exit 2
      try {
        await whileConnected(() => Promise.race([page.waitForFunction(() => window.msis3Observer?.ready, null, {timeout: LOAD_LIMIT_SECONDS * 1000}), failed]))
      } catch (error) {
        slot.failed = true
        if (error?.name === 'TimeoutError' || /Timeout \d+ms exceeded/.test(String(error?.message ?? ''))) {
          lose(new Error('Observer page ' + slot.sideName + ' load timed out after ' + LOAD_LIMIT_SECONDS + ' s'), {crashClass: 'timeout', side: slot.sideName, phase: 'load'})
          throw lostError
        }
        throw error
      }
      slot.clock = await whileConnected(() => page.evaluate(() => window.msis3Observer.clock))
      if (slot.clock !== side.clock) throw new Error('Archive ' + side.name + ' runs on the ' + slot.clock + ' clock, but its settings name the ' + side.clock + ' clock')
      if (persistent) warmPages.push(slot)
      logErr('observe: page side=' + side.name + ' archive=' + side.subject.sha256.slice(0, 12) + ' source=fresh pageId=' + slot.pageId + ' reuse=0 warmPages=' + warmPages.length + ' browser=#' + browserLaunchSeq + ' browserPid=' + (browserPid ?? '-'))
      return slot
    } catch (error) {
      if (slot) {
        slot.inUse = false
        evictSlot(slot)
        await Promise.allSettled([...slot.guards])
      }
      if (context) await context.close().catch(() => {})
      throw error
    } finally {
      if (persistent) pendingPages--
      const left = (servedRefs.get(route) ?? 1) - 1
      if (left <= 0) { servedRefs.delete(route); servedArchives.delete(route) }
      else servedRefs.set(route, left)
    }
  }

  async function releasePage (slot, hadError) {
    if (!slot) return
    slot.lastUsed = Date.now()
    if (!persistent || hadError || slot.failed || slot.blocked || lostError || !browser) {
      evictSlot(slot)
      slot.inUse = false
      await slot.context.close().catch(() => {})
    } else {
      slot.inUse = false
      await evictIdlePages()
    }
  }

  async function runOne (argv, {onStdout = s => console.log(s), onStderr = s => console.error(s), requestId = null} = {}) {
    const args = parseObserveArgv(argv)
    if (args.expect !== undefined && !['on', 'off'].includes(args.expect)) throw new Error('--expect takes on or off')
    if (args['trace-cache'] !== undefined && !['on', 'off'].includes(args['trace-cache'])) throw new Error('--trace-cache takes on or off')
    if (args.traces !== undefined && !['full', 'reach', 'none'].includes(args.traces)) throw new Error('--traces takes full, reach or none')
    const verifyCacheHits = args['verify-cache-hit'] === undefined ? null : JSON.parse(args['verify-cache-hit'])
    if (verifyCacheHits !== null) {
      if (args['trace-cache'] !== 'off') throw new Error('--verify-cache-hit requires --trace-cache off')
      if (!Array.isArray(verifyCacheHits) || !verifyCacheHits.length) throw new Error('--verify-cache-hit requires a non-empty array of cached hit records')
    }
    const tracesMode = args.traces ?? 'full'
    const checkExpect = args.expect !== 'off'
    const zoneRoot = join(root, 'zones', args.zone ?? 'hydrocity')
    const ignored = new Set(args.ignore?.split(',').map(n => n.trim()).filter(Boolean) ?? [])
    const ignoredInitial = new Set(args['ignore-initial']?.split(',').map(n => n.trim()).filter(Boolean) ?? [])
    const ignoredPattern = args['ignore-pattern'] === undefined ? null : new RegExp(args['ignore-pattern'])
    const ignoredKinds = new Set(args['ignore-kind']?.split(',').map(k => k.trim()) ?? [])
    if ([...ignoredKinds].some(k => !['list', 'render', 'picture', 'snapshot', 'storage'].includes(k))) throw new Error('--ignore-kind accepts list, render, picture, snapshot and storage')
    const ignoreLists = ignoredKinds.has('list'), ignoreRender = ignoredKinds.has('render'), ignorePicture = ignoredKinds.has('picture'), ignoreSnapshot = ignoredKinds.has('snapshot'), ignoreStorage = ignoredKinds.has('storage')
    const listOption = option => args[option]?.split(',').map(n => n.trim()).filter(Boolean) ?? []
    const targetGroups = JSON.parse(args['target-groups'] ?? '[]')
    if (!Array.isArray(targetGroups) || !targetGroups.every(g => Array.isArray(g) && g.every(n => typeof n === 'string'))) throw new Error('--target-groups needs an array of sprite name lists')
    const ignoredTargets = listOption('ignore-target')
    const traceOptions = {ignoreTargets: ignoredTargets, locals: listOption('trace-local'), sounds: listOption('trace-sounds')}
    const maxDifferences = Number(args['max-differences'] ?? 1)
    if (!Number.isInteger(maxDifferences) || maxDifferences < 1) throw new Error('--max-differences must be a positive integer')
    const shift = Number(args.shift ?? 0)
    if (!Number.isInteger(shift) || shift < 0) throw new Error('--shift must be a non-negative integer')
    const refresh = Number(args.refresh ?? 60), jitterSeed = args.jitter === undefined ? null : Number(args.jitter)
    if (!(refresh > 0 && refresh <= 1000)) throw new Error('--refresh must be a frame rate above 0 and up to 1000')
    if (jitterSeed !== null && !Number.isInteger(jitterSeed)) throw new Error('--jitter must be an integer seed')
    const snapshotEvery = Number(args.snapshot ?? 0), snapshotScale = args['snapshot-scale'] === undefined ? null : Number(args['snapshot-scale'])
    const snapshotDump = args['snapshot-dump'] === undefined ? null : Number(args['snapshot-dump'])
    if (args.snapshot !== undefined && !(Number.isInteger(snapshotEvery) && snapshotEvery >= 1)) throw new Error('--snapshot must be a positive integer')
    if ((snapshotScale !== null || snapshotDump !== null) && !snapshotEvery) throw new Error('--snapshot-scale and --snapshot-dump need --snapshot')
    if (snapshotScale !== null && !(snapshotScale > 0)) throw new Error('--snapshot-scale must be a positive number')
    if (snapshotDump !== null && (!Number.isInteger(snapshotDump) || snapshotDump < 1 || !args.out)) throw new Error('--snapshot-dump takes a tape tick of at least 1 and needs --out')
    const tieMargin = Number(args['snapshot-tie-margin'] ?? 0)
    if (!(tieMargin >= 0 && tieMargin < 0.5)) throw new Error('--snapshot-tie-margin must be a number from 0 below 0.5')
    if (tieMargin && !snapshotEvery) throw new Error('--snapshot-tie-margin needs --snapshot')
    if (['tie-neighbours', 'tie-match', 'tie-tolerance', 'tie-share', 'tie-run'].some(n => n in args) && !tieMargin) throw new Error('--tie-neighbours, --tie-match, --tie-tolerance, --tie-share and --tie-run need --snapshot-tie-margin')
    const tieNeighbours = Number(args['tie-neighbours'] ?? 4), tieMatch = Number(args['tie-match'] ?? 1), tieTolerance = Number(args['tie-tolerance'] ?? 0), tieShare = Number(args['tie-share'] ?? 0.1), tieRun = Number(args['tie-run'] ?? 12)
    if (![4, 8].includes(tieNeighbours)) throw new Error('--tie-neighbours is 4 or 8')
    if (!(tieMatch > 0 && tieMatch <= 1)) throw new Error('--tie-match must be a share above 0 and up to 1')
    if (!(Number.isInteger(tieTolerance) && tieTolerance >= 0 && tieTolerance <= 255)) throw new Error('--tie-tolerance must be an integer from 0 to 255')
    if (!(tieShare >= 0 && tieShare <= 1) || !(Number.isInteger(tieRun) && tieRun >= 0)) throw new Error('--tie-share must be a share from 0 to 1 and --tie-run a non-negative integer')
    const tieScale = Number(args['snapshot-scale'] ?? 1)
    if (snapshotEvery && args.compare && shift % snapshotEvery) throw new Error('--shift must be a multiple of --snapshot')
    const preloadedStorage = args['local-storage'] === undefined ? null : JSON.parse(await readFile(resolve(args['local-storage']), 'utf8'))
    if (preloadedStorage !== null && (typeof preloadedStorage !== 'object' || Array.isArray(preloadedStorage))) throw new Error('--local-storage takes a JSON object of saved values')
    const mapBytes = args['rename-map'] === undefined ? null : await readFile(resolve(args['rename-map']))
    if ('rename-map-sha256' in args && (!mapBytes || sha(mapBytes) !== args['rename-map-sha256'])) {
      throw new Error('Comparison map no longer matches the selected archive receipt')
    }
    const renameMap = mapBytes === null ? null : JSON.parse(mapBytes.toString('utf8'))
    if (mapBytes !== null && (!args.compare || compareMapProblems(renameMap).length)) {
      throw new Error('--rename-map needs --compare and valid rename sections')
    }
    const soundChainNames = new Set(traceOptions.sounds.flatMap(sprite => {
      const name = sprite + '@soundChains'
      return [name, renameMap?.variables?.[name] ?? name]
    }))
    const dropped = new Set([...renameMap?.drop?.variables ?? [], ...renameMap?.drop?.lists ?? []])
    ignoredTargets.push(...renameMap?.drop?.targets ?? [])
    for (const name of [...renameMap?.fill?.variables ?? [], ...renameMap?.fill?.lists ?? []]) ignoredInitial.add(name)

    async function loadArtifact (path) {
      if (path) { const bytes = await readFile(resolve(path)); return {path: resolve(path), bytes, sha256: sha(bytes)} }
      const {pointer, path: archive, bytes} = await readPointer(zoneRoot, 'turbowarp')
      return {path: archive, bytes, sha256: pointer.sha256}
    }

    const tapePath = resolve(args.tape ?? join(zoneRoot, 'tapes/smoke.json'))
    const tapeBytes = await readFile(tapePath)
    const tape = JSON.parse(tapeBytes.toString('utf8'))
    const compareTapePath = args['compare-tape'] ? resolve(args['compare-tape']) : tapePath
    const tapes = [normalizeTape(tape), normalizeTape(compareTapePath === tapePath ? tape : JSON.parse(await readFile(compareTapePath, 'utf8')), {rename: renameMap})]
    const sk = await scopedReplay(args, tapes[0])
    const tapeSha256 = sk && sha(tapeBytes)
    const subjects = [await loadArtifact(args.artifact)]
    if (args.compare) subjects.push(await loadArtifact(args.compare))
    // a plain pair (same ticks & names on both sides, normal-size windows) keeps its lists' raw values as evidence;
    // the pages release them in step
    const keepLists = subjects.length === 2 && !ignoreLists && shift === 0 && !renameMap && tapes[0].ticks === tapes[1].ticks && snapshotEvery <= 7
    const storageSeeds = subjects.map((_, i) => tapes[i].localStorage ? {from: 'tape', values: tapes[i].localStorage} : preloadedStorage ? {from: 'flag', values: preloadedStorage} : null)

    const cacheRoot = resolve(process.env.OBSERVE_TRACE_CACHE || join(process.env.XDG_CACHE_HOME || join(homedir(), '.cache'), 'msis3', 'observe-traces'))
    const traceCache = sk || args['trace-cache'] === 'off' || snapshotDump !== null ? null : cacheRoot
    const entryPath = hash => join(traceCache, hash.slice(0, 2), hash + '.json.gz')
    const indexPath = baseHash => join(traceCache, 'superset', baseHash.slice(0, 2), baseHash + '.json')

    const readEntryByHash = async (hash, expectedKey, sideName) => {
      let entry
      try {
        entry = JSON.parse(gunzipSync(await readFile(entryPath(hash))), restore)
        if (exactJson(entry.key) === exactJson(expectedKey) &&
            entry.digest === sha(exactJson([entry.trace, entry.storage])) &&
            isCompatibleTrace(entry.trace, expectedKey.options) &&
            completeTrace(entry.trace, expectedKey.clock, tapes[sideName === 'a' ? 0 : 1].ticks)) return entry
      } catch (error) {
        if (error.code !== 'ENOENT') onStderr('trace cache ' + sideName + ': unreadable entry ' + entryPath(hash) + ' (' + error.message + ')')
        return null
      }
      return null
    }

    const trySupersetCache = async (side) => {
      const idx = await readFile(indexPath(side.baseHash), 'utf8').then(JSON.parse, () => null)
      if (!Array.isArray(idx)) return null
      for (const candidateHash of idx) {
        let entry
        try { entry = JSON.parse(gunzipSync(await readFile(entryPath(candidateHash))), restore) } catch { continue }
        if (!entry?.key || entry.digest !== sha(exactJson([entry.trace, entry.storage]))) continue
        if (entry.key.version !== side.key.version || entry.key.archive !== side.key.archive || entry.key.clock !== side.key.clock ||
            entry.key.tape !== side.key.tape || entry.key.observer !== side.key.observer ||
            !sameRendererFingerprint(entry.key.renderer, side.key.renderer) ||
            exactJson(entry.key.storage) !== exactJson(side.key.storage) ||
            exactJson(entry.key.toolkit) !== exactJson(side.key.toolkit) ||
            exactJson(entry.key.browser) !== exactJson(side.key.browser) ||
            entry.key.launchChannel !== side.key.launchChannel ||
            exactJson(entry.key.host) !== exactJson(side.key.host)) continue
        if (!isSupersetOptions(entry.key.options, entry.key.scale, side.key.options, side.key.scale)) continue
        const projected = projectSupersetTrace(entry.trace, entry.key.options, side.key.options)
        if (!completeTrace(projected, side.clock, tapes[side.i].ticks) || !isCompatibleTrace(projected, side.key.options)) continue
        return {
          key: entry.key,
          storage: entry.storage,
          trace: projected,
          supersetHash: candidateHash,
        }
      }
      return null
    }

    const writeTrace = async (path, side, trace, storage) => {
      const temporary = path + '.' + process.pid + '.tmp'
      await mkdir(dirname(path), {recursive: true})
      const traceJson = exactJson(trace)
      const storageJson = exactJson(storage)
      const digest = createHash('sha256').update('[').update(traceJson).update(',').update(storageJson).update(']').digest('hex')
      // assemble envelope once from the serialized trace & storage fragments
      const envelope = '{"key":' + exactJson(side.key) + ',"digest":' + JSON.stringify(digest) + ',"trace":' + traceJson + ',"storage":' + storageJson + '}'
      await writeFile(temporary, gzipSync(envelope))
      await rename(temporary, path)
    }

    const writeEntry = async (side, trace, storage) => {
      await writeTrace(entryPath(side.keyHash), side, trace, storage)
      // record in superset index so subset requests (e.g. L3-hfr-vs-fixed) reuse richer L1 / L3-pre traces
      const iPath = indexPath(side.baseHash), iTmp = iPath + '.' + process.pid + '.tmp'
      const current = await readFile(iPath, 'utf8').then(JSON.parse, () => [])
      const next = Array.isArray(current) ? [...new Set([side.keyHash, ...current])].slice(0, 8) : [side.keyHash]
      await mkdir(dirname(iPath), {recursive: true})
      await writeFile(iTmp, JSON.stringify(next))
      await rename(iTmp, iPath)
    }

    // keep a failed comparison's live traces & what differed as evidence, in a folder no cache lookup reads
    const quarantine = async (found, traces, storage) => {
      const dir = join(cacheRoot, 'quarantine', Date.now() + '-' + process.pid), live = sides.filter(side => side.live)
      await mkdir(dir, {recursive: true})
      await writeFile(join(dir, 'evidence.json'), exactJson({
        tick: found[0].tick, differences: found.filter(diff => diff.tick === found[0].tick || diff.values),
        sides: sides.map(side => ({
          side: side.name, cache: side.cacheStatus, archive: side.subject.path, tape: side.i ? compareTapePath : tapePath,
          keyHash: side.keyHash, sourceHash: side.cached?.supersetHash ?? null, key: side.key, pageId: side.slot?.pageId ?? null, reuse: side.slot?.reuseCount ?? null,
        })),
        mode, pid: process.pid, glBackend, glSync, argv,
      }) + '\n')
      for (const side of live) await writeTrace(join(dir, side.name + '.json.gz'), side, traces[side.i], storage[side.i])
      return dir
    }

    const checkedOut = []
    let sides = null, runError = null, runAborted = false
    activeRuns++

    try {
      const identity = {browser: {channel: channel ?? 'chromium', version: await probeBrowserVersion(Boolean(traceCache), onStderr)}, renderer, toolkit: toolkitId}
      const metas = await Promise.all(subjects.map(archiveMeta))
      const clocks = metas.map(m => m.clock)
      if (('refresh' in args || 'jitter' in args) && !clocks.includes('tick') && !(sk && refresh === 60)) {
        throw new Error('--refresh and --jitter need a display-rate archive')
      }
      const testTies = subjects.length === 2 && tieMargin > 0 && !ignoreSnapshot
      const runOptions = subjects.map((_, i) => normalizeSideOptions({
        ...traceOptions,
        ...(snapshotEvery ? {snapshot: snapshotEvery, dumpTick: snapshotDump} : {}),
        ...(ignoreRender ? {ignoreRender: true} : {}),
        ...(ignorePicture ? {ignorePicture: true} : {}),
        keep: testTies,
        refresh,
        jitter: jitterSeed,
        ...(i && renameMap ? {rename: {targets: renameMap.targets ?? {}, variables: renameMap.variables ?? {}}} : {}),
      }, metas[i].targetNames))

      const cacheKeyOf = (i, clock, options) => {
        const {keep, refresh: rate, jitter, ...rest} = options
        return {
          version: TRACE_CACHE_VERSION,
          archive: subjects[i].sha256,
          clock,
          tape: sha(JSON.stringify(tapes[i])),
          options: {...rest, ...(clock === 'tick' ? {refresh: rate, jitter} : {})},
          storage: storageSeeds[i]?.values ?? null,
          scale: snapshotScale,
          observer: observerIdentity,
          renderer,
          toolkit: identity.toolkit,
          browser: identity.browser,
          launchChannel: channel ?? null,
          host: HOST,
        }
      }
      const baseKeyHashOf = (i, clock, options) => sha(JSON.stringify({
        version: TRACE_CACHE_VERSION, archive: subjects[i].sha256, clock, tape: sha(JSON.stringify(tapes[i])),
        refresh: clock === 'tick' ? options.refresh : null, jitter: clock === 'tick' ? options.jitter : null,
        storage: storageSeeds[i]?.values ?? null, observer: observerIdentity, renderer,
      }))

      sides = subjects.map((subject, i) => ({
        i, name: 'ab'[i], subject, offset: i ? shift : 0, clock: clocks[i], slot: null, page: null,
        pageKey: subject.sha256 + ':' + (snapshotScale ?? 1),
        live: false, cached: null, cacheStatus: traceCache ? 'miss' : 'off',
        phase: 'init', targetTicks: tapes[i].ticks, windows: 0, ensureTick: null,
        initial: null, rows: [], recorded: 0, done: false, at: 0, replayed: 0,
        key: cacheKeyOf(i, clocks[i], runOptions[i]),
        baseHash: baseKeyHashOf(i, clocks[i], runOptions[i]),
        keyHash: null, dupOf: null,
      }))
      for (const side of sides) side.keyHash = sha(JSON.stringify(side.key))

      // share one browser capture when both sides have identical capture keys, while keeping logical comparison separate
      if (sides.length === 2 && shift === 0 && sides[0].keyHash === sides[1].keyHash) sides[1].dupOf = sides[0]

      if (traceCache) {
        for (const side of sides) {
          if (side.dupOf) {
            side.cached = side.dupOf.cached
            side.cacheStatus = side.cached ? 'dedup-hit' : 'dedup-miss'
            onStderr('trace cache ' + side.name + ': ' + (side.cached ? 'hit ' : 'dedup ') + side.keyHash.slice(0, 12))
            if (side.cached) Object.assign(side, {phase: 'cached', initial: side.cached.trace.initial, rows: side.cached.trace.ticks, recorded: side.cached.trace.ticks.at(-1)?.t ?? 0, done: true})
            continue
          }
          side.cached = await readEntryByHash(side.keyHash, side.key, side.name)
          if (!side.cached) {
            const projected = await trySupersetCache(side)
            if (projected) {
              side.cached = projected
              side.cacheStatus = 'superset-hit'
              onStderr('trace cache ' + side.name + ': superset-hit ' + projected.supersetHash.slice(0, 12))
            }
          } else {
            side.cacheStatus = 'hit'
            onStderr('trace cache ' + side.name + ': hit ' + side.keyHash.slice(0, 12))
          }
          if (!side.cached) {
            side.cacheStatus = 'miss'
            onStderr('trace cache ' + side.name + ': miss ' + side.keyHash.slice(0, 12))
          }
          if (side.cached) Object.assign(side, {phase: 'cached', initial: side.cached.trace.initial, rows: side.cached.trace.ticks, recorded: side.cached.trace.ticks.at(-1)?.t ?? 0, done: true})
        }
      }

      onStderr(
        'observe: run mode=' + mode + ' pid=' + process.pid + (requestId !== null ? ' req=' + requestId : '') +
        ' gl=' + glBackend + ' glSync=' + glSync + ' cache=' + (traceCache ? 'on' : 'off') +
        ' browser=' + identity.browser.version + '#' + browserLaunchSeq + ' warm=' + warmPages.length +
        ' tape=' + relative(root, tapePath) + ':' + tapes[0].ticks + ' ' +
        sides.map(s => s.name + '=' + s.subject.sha256.slice(0, 12) + ':' + s.clock + ':' + s.cacheStatus).join(' ') +
        (verifyCacheHits ? ' verify=' + verifyCacheHits.map(h => h.side + ':' + h.kind + ':' + String(h.compareDigest ?? '').slice(0, 12)).join(',') : ''),
      )

      const call = (page, fn, arg) => whileConnected(() => page.evaluate(fn, arg))
      const TIE_WINDOW = 16, WINDOW = (snapshotEvery || 7) * TIE_WINDOW

      async function openSide (side) {
        side.phase = 'checkout'
        const partner = sides[1 - side.i]
        const partnerKey = partner?.cached && !partner.page ? partner.pageKey : null
        const slot = await checkoutPage(side, snapshotScale, storageSeeds[side.i], onStderr, partnerKey)
        if (runAborted) { await releasePage(slot, true); throw runError }
        checkedOut.push(slot)
        side.slot = slot
        side.page = slot.page
        side.phase = 'start'
        slot.phase = 'start'
        const runtimeMeta = {
          glBackend, glSync, mode, pid: process.pid, browserLaunchSeq, browserPid,
          side: side.name, archiveSha256: side.subject.sha256,
          pageId: slot.pageId, reuseCount: slot.reuseCount,
          keepLists: side.live && keepLists,
          ...(sk ? {sk: {...sk, tapeSha256}} : {}),
        }
        return call(side.page, ([t, options, meta]) => window.msis3Observer.start(t, options, meta), [tapes[side.i], runOptions[side.i], runtimeMeta])
      }

      // a cached side that a live replay contradicts is reported like any mismatch, so a crash here can't lose it
      function contradicts (side, tick, message) {
        onStderr(mismatchLine({tick, kind: 'cache', run: side.name}))
        throw new Error(message)
      }

      async function ensure (side, tick) {
        if (side.live) return
        const cacheId = side.cached?.supersetHash ?? side.keyHash
        side.phase = 'ensure'
        side.ensureTick = tick
        if (!side.page) {
          onStderr('trace cache ' + side.name + ': replaying the cached run for rows at tick ' + tick)
          if (exactJson(await openSide(side)) !== exactJson(side.initial)) contradicts(side, 0, 'Trace cache entry ' + cacheId + ' differs from a live run of the same inputs at tick 0; delete it')
        }
        side.slot.phase = 'ensure'
        while (side.at < tick) {
          const chunk = await call(side.page, t => window.msis3Observer.advance(t), Math.min(tick, side.at + WINDOW))
          side.windows++
          for (const row of chunk.rows) if (exactJson(row) !== exactJson(side.rows[side.replayed++])) contradicts(side, row.t, 'Trace cache entry ' + cacheId + ' differs from a live run of the same inputs at tick ' + row.t + '; delete it')
          side.at = chunk.tick
          if (chunk.done && side.at < tick) throw new Error('Run ' + side.name + ' ended at tick ' + side.at + ' before tick ' + tick)
          await call(side.page, u => window.msis3Observer.release(u), Math.min(side.at, tick - 1))
        }
      }

      let terminal = null
      const lookup = {
        // evidence only, so a failed read is noted in its place & the comparison goes on
        listValues: keepLists && ((name, tick) => Promise.all(sides.map(side => {
          const {live, page} = side.dupOf ?? side
          return live ? call(page, ([n, t]) => window.msis3Observer.listValues(n, t), [name, tick]).catch(error => 'not available: ' + error.message)
            : 'not available: read from the trace cache'
        }))),
        terminalReference: async tick => {
          const reference = sides[1]
          if (terminal || refresh !== 50 || !ignoreRender || !ignorePicture || !ignoreStorage ||
              snapshotEvery || tick !== tapes[0].ticks + 1 || tick !== tapes[1].ticks + 1) {
            throw new Error('Unexpected unmatched terminal tick ' + tick)
          }
          await ensure(reference, tick - 1)
          const storage = await call(reference.page, () => window.msis3Observer.storage())
          if (reference.cached && exactJson(storage) !== exactJson(reference.cached.storage)) {
            contradicts(reference, tick - 1, 'Rehydrated storage differs before terminal tick ' + tick)
          }
          const row = await call(reference.page, t => window.msis3Observer.terminalReference(t), tick)
          terminal = {tick, row, storage}
          return row
        },
        rows: async (accessor, tick) => {
          if (sides[1]?.dupOf === sides[0] && shift === 0) {
            await ensure(sides[0], tick)
            const rows = await call(sides[0].page, ([name, t]) => window.msis3Observer[name](t), [accessor, tick])
            return [rows, rows]
          }
          return Promise.all(sides.map(async side => {
            await ensure(side, tick + side.offset)
            return call(side.page, ([name, t]) => window.msis3Observer[name](t), [accessor, tick + side.offset])
          }))
        },
        canvases: async tick => {
          if (sides[1]?.dupOf === sides[0] && shift === 0) {
            await ensure(sides[0], tick)
            const canvas = await call(sides[0].page, t => window.msis3Observer.pixels(t), tick)
            return [canvas, canvas]
          }
          return Promise.all(sides.map(async side => {
            await ensure(side, tick + side.offset)
            return call(side.page, t => window.msis3Observer.pixels(t), tick + side.offset)
          }))
        },
      }

      const liveSides = sides.filter(side => !side.cached && !side.dupOf)
      await Promise.all(liveSides.map(async side => { side.live = true; side.initial = await openSide(side) }))
      if (sides[1]?.dupOf && sides[0].live) {
        sides[1].initial = sides[0].initial
        sides[1].rows = sides[0].rows
      }

      // always compare both logical sides (e.g. list-only rename maps) even when side b shares side a's raw capture
      const compared = sides.length === 2 ? new Comparison(sides, {
        max: maxDifferences, shift, renameB: renamer(renameMap), lookup,
        ignored, dropped, ignoredInitial, ignoredPattern,
        ignoreLists, ignoreRender, ignorePicture, ignoreSnapshot, ignoreStorage,
        targetGroups, soundChainNames, renameMap,
        simulationValues: args['simulation-values']?.split(',').filter(Boolean) ?? [],
        simulationZone: Number(args['simulation-zone'] ?? 0),
        tieMargin, tieScale, tieNeighbours, tieMatch, tieTolerance, tieShare, tieRun,
        onFound: diff => onStderr(mismatchLine(diff)),
      }) : null

      const releaseSettled = () => Promise.all(sides.filter(side => side.page).map(side => call(side.page, u => window.msis3Observer.release(u), (compared ? compared.settled() : Infinity) + side.offset)))
      for (let until = WINDOW; sides.some(side => side.live && !side.done); until += WINDOW) {
        const moving = sides.filter(side => side.live && !side.done)
        for (const side of moving) { side.phase = 'advance'; if (side.slot) side.slot.phase = 'advance' }
        const chunks = await Promise.all(moving.map(side => call(side.page, t => window.msis3Observer.advance(t), until + side.offset)))
        moving.forEach((side, k) => {
          side.windows++
          for (const row of chunks[k].rows) side.rows.push(row)
          Object.assign(side, {recorded: chunks[k].tick, at: chunks[k].tick, done: chunks[k].done})
        })
        if (sides[1]?.dupOf && sides[0].live) {
          sides[1].recorded = sides[0].recorded
          sides[1].done = sides[0].done
        }
        await compared?.step()
        await releaseSettled()
      }
      await compared?.step()

      const finished = await Promise.all(sides.map(side => {
        if (!side.live) return null
        side.phase = 'finish'
        if (side.slot) side.slot.phase = 'finish'
        return call(side.page, () => window.msis3Observer.finish())
      }))
      if (sk) {
        const {header, counts} = await call(sides[0].page, () => window.msis3Observer.skEvidence())
        if (sk.physical && Object.keys(sk.physical).some(step => Number(step) > header.steps)) {
          throw new Error('Physical input extends past the last VM step')
        }
        if (header.archiveSha256 !== subjects[0].sha256 || header.tapeSha256 !== tapeSha256 ||
            header.inputSha256 !== sk.inputSha256) {
          throw new Error('Scoped replay identity differs from the supplied inputs')
        }
        const read = range => call(sides[0].page, args => window.msis3Observer.skRows(...args), range)
        await writeFile(resolve(args['sk-evidence']), evidenceJson(header, counts, read))
      }
      const traces = sides.map(side => {
        if (side.dupOf) return null
        if (!side.live) return side.cached.trace
        const {initial, ticks, ...rest} = finished[side.i]
        for (const row of ticks) side.rows.push(row)
        return {initial, ticks: side.rows, ...rest}
      })
      const storage = await Promise.all(sides.map(side => {
        if (side.dupOf) return null
        if (terminal && side.i === 1) return terminal.storage
        if (!side.live) return side.cached.storage
        side.phase = 'storage'
        if (side.slot) side.slot.phase = 'storage'
        return call(side.page, () => window.msis3Observer.storage())
      }))
      // verify fixed stage lists on any rehydrated cached-side page before returning it to the warm pool
      for (const side of sides) {
        if (side.live || !side.slot || side.slot.failed || lostError) continue
        side.phase = 'rehydrated-check'
        side.slot.phase = 'rehydrated-check'
        const fixedCheck = await call(side.page, ctx => window.msis3Observer.checkFixedLists('rehydrated-return', ctx), {
          mode, pid: process.pid, browserLaunchSeq, browserPid,
          side: side.name, archiveSha256: side.subject.sha256,
          pageId: side.slot.pageId, reuseCount: side.slot.reuseCount,
          ensureTick: side.ensureTick,
        })
        if (!fixedCheck?.ok) {
          side.slot.failed = true
          const detail = formatFixedListFault(fixedCheck)
          onStderr('observe: fixed-list fault ' + detail)
          throw new Error(detail)
        }
      }
      for (const side of sides) { side.phase = 'done'; if (side.slot) side.slot.phase = 'idle' }
      if (sides[1]?.dupOf) {
        traces[1] = traces[0]
        storage[1] = storage[0]
        sides[1].rows = sides[0].rows
        sides[1].recorded = sides[0].recorded
        sides[1].done = true
      }

      for (const side of sides) {
        if (!completeTrace(traces[side.i], side.clock, tapes[side.i].ticks)) throw new Error('Incomplete trace on side ' + side.name)
      }

      // settle route aborts & capture externalRequests before closing or returning pages
      await Promise.allSettled(checkedOut.flatMap(slot => [...slot.guards]))
      const externalRequests = checkedOut.reduce((n, slot) => n + slot.externalRequests, 0)
      for (const side of sides) {
        if (side.slot?.blocked) side.blocked = true
        if (side.slot?.pageError) side.subject.pageError ??= side.slot.pageError
      }

      let unclosed = null
      if (!persistent) {
        unclosed = await closeBrowser()
        // release slot immediately after chromium closes, BEFORE gzip/writeFile!
        slotManager.release()
      } else {
        for (const slot of checkedOut) await releasePage(slot, Boolean(lostError))
        checkedOut.length = 0
      }

      if (lostError) throw lostError
      subjects.forEach((subject, i) => {
        if (subject.pageError) throw new Error('Observer page failed: ' + subject.pageError)
        const {clock, refresh: r, jitter, frames, ticksPerStep, pen, extensions, elapsedMs} = traces[i]
        Object.assign(subject, {
          lastTick: traces[i].ticks.at(-1)?.t,
          traceSha256: sha(JSON.stringify([traces[i].initial, traces[i].ticks])),
          clock, ...(clock === 'tick' ? {refresh: r, jitter, frames} : {ticksPerStep}),
          pen, extensions, elapsedMs, storageSeed: storageSeeds[i]?.from ?? null,
        })
      })

      if (verifyCacheHits) {
        for (const hit of verifyCacheHits) {
          if (hit.keyHash !== sides.find(side => side.name === hit.side)?.keyHash) throw new Error('Mixed WebGL recovery cache key mismatch')
        }
        const check = verifyLiveAgainstCachedHits(verifyCacheHits, subjects, traces, storage, sha)
        if (!check.ok) {
          onStderr('observe: verify-cache-hit failed: ' + check.message)
          throw new Error(check.message)
        }
        for (const item of check.verified) {
          onStderr('observe: verified cached side ' + item.side + ' (' + item.kind + ' ' + item.sourceHash.slice(0, 12) + '): exact match digest=' + item.compareDigest.slice(0, 12) + ' trace=' + item.traceSha256.slice(0, 12) + ' storage=' + item.storageDigest.slice(0, 12) + ' ticks=' + item.ticks)
        }
      }

      const finals = traces.map(trace => {
        const state = {...trace.initial.vars}
        for (const row of trace.ticks) Object.assign(state, row.v)
        return state
      })
      const outcome = compared?.end(storage, finals), failed = Boolean(outcome?.found.length)
      const expects = checkExpect ? traces.map((trace, i) => expectations(trace, tapes[i], 'ab'[i], mismatch => onStderr(mismatchLine(mismatch)))) : null
      const expectSummary = !tapes.slice(0, traces.length).some(t => Object.keys(t.expect).length) ? null
        : checkExpect ? {
            checked: expects.map(e => e.checked),
            mismatches: expects.flatMap(e => e.mismatches).sort((x, y) => (x.tick ?? Infinity) - (y.tick ?? Infinity)),
          } : {skipped: true}
      // * w/o a cache this would be disk work main never did before its verdict, so only --out keeps evidence there
      if (failed && traceCache && sides.some(side => side.live)) {
        // ! the verdict stands whatever happens here, so a failed write is only reported
        try { onStderr('observe: comparison failed; its live traces are in ' + await quarantine(outcome.found, traces, storage)) } catch (error) {
          onStderr('observe: could not keep the failed comparison\'s evidence (' + error.message + ')')
        }
      }
      if (traceCache) {
        const blockedKeys = new Set(sides.filter(side => side.blocked).map(side => side.keyHash))
        for (const side of sides) {
          if (side.dupOf) continue
          if (blockedKeys.has(side.keyHash)) await rm(entryPath(side.keyHash), {force: true})
          else if (tracePlacement({live: side.live, failed}) === 'store' && !unclosed) await writeEntry(side, traces[side.i], storage[side.i])
        }
      }

      if (snapshotEvery) {
        const dumps = traces.map(trace => trace.snapshot?.dump ?? null)
        for (const [i, trace] of traces.entries()) {
          if (!trace.snapshot) continue
          const {dump, ...record} = trace.snapshot
          subjects[i].snapshot = {...record, scale: snapshotScale ?? 1}
          traces[i] = {...trace, snapshot: subjects[i].snapshot}
          if (snapshotDump === null) continue
          if (!dumps[i]) throw new Error('Tape ended before --snapshot-dump tick ' + snapshotDump)
          await writeFile(resolve(args.out) + '.' + 'ab'[i] + '-' + snapshotDump + '.png', Buffer.from(dumps[i].replace(/^data:image\/png;base64,/, ''), 'base64'))
        }
      }

      // non-mutating rename so shared-capture traces[0] stays intact in its own vocabulary
      if (renameMap && traces[1]) traces[1] = renameTrace(traces[1], renameMap)
      const endState = finals[0]
      const summary = {
        tape: tapePath, ...(compareTapePath === tapePath ? {} : {compareTape: compareTapePath}),
        ticks: tapes[0].ticks, ...(shift ? {shift} : {}),
        ...(terminal && {terminalReference: {tick: terminal.tick, row: terminal.row}}),
        identity,
        runs: subjects.map(({bytes, ...subject}) => subject),
        finalState: Object.fromEntries(['mode', 'player_x', 'player_y', 'vx', 'vy', 'grounded', 'rings', 'deaths', 'stage_ticks'].map(k => [k, endState[k]])),
        externalRequests,
        localStorage: storage,
        ...(expectSummary && {expect: expectSummary}),
      }
      const extra = {}
      let exitCode = 0
      if (traces.length === 2) {
        const {found, ties, tieRecord, differingTicks} = outcome
        const verdict = combineComparisonVerdict({found, ties, mismatches: expectSummary?.mismatches ?? [], maxDifferences})
        summary.ignored = [...ignored]
        if (ignoredInitial.size) summary.ignoredInitial = [...ignoredInitial]
        if (ignoredPattern) summary.ignoredPattern = ignoredPattern.source
        if (ignoredKinds.size) summary.ignoredKind = [...ignoredKinds].join(',')
        if (traceOptions.ignoreTargets.length) summary.ignoredTargets = traceOptions.ignoreTargets
        if (traceOptions.locals.length) summary.tracedLocals = traceOptions.locals
        if (traceOptions.sounds.length) summary.tracedSounds = traceOptions.sounds
        if (renameMap) Object.assign(summary, {renameMap: resolve(args['rename-map']), renameMapSha256: sha(mapBytes)})
        if (tieRecord) summary.snapshotTies = {margin: tieMargin, neighbours: tieNeighbours, match: tieMatch, tolerance: tieTolerance, shareCap: tieShare, runCap: tieRun, count: ties.length, ...tieRecord}
        summary.firstDifference = verdict.firstDifference
        summary.identical = verdict.identical
        if (maxDifferences > 1) { extra.differences = verdict.differences; extra.differingTicks = differingTicks }
        if (!summary.identical) exitCode = 1
      } else if (expectSummary?.mismatches?.length) {
        exitCode = 1
      }
      // a differing list's values go to the files, not the printed summary
      onStdout(JSON.stringify(summary, (key, value) => key === 'firstDifference' && value?.values ? {...value, values: undefined} : value, 2))
      if (extra.differences?.length) {
        const cell = value => { const text = typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value); return text.length > 40 ? text.slice(0, 39) + '~' : text }
        // the worker sends its console log twice over the pipe. keep full evidence in the output file
        const printed = persistent && args.out ? extra.differences.slice(0, 400) : extra.differences
        const rows = [['tick', 'kind', 'name', 'a', 'b'], ...printed.map(d => [d.tick, d.kind, d.kind === 'render' ? 'layer ' + d.layer : d.kind === 'picture' ? 'row ' + d.layer : d.name, cell(d.a), cell(d.b)])]
        const widths = rows[0].map((_, i) => rows.reduce((width, row) => Math.max(width, String(row[i]).length), 0))
        onStdout('\nfirst ' + printed.length + ' differences:')
        for (const row of rows) onStdout(row.map((v, i) => String(v).padEnd(widths[i])).join('  ').trimEnd())
        onStdout('\ndiffering ticks per name:')
        for (const [name, count] of Object.entries(extra.differingTicks)) onStdout(name + ': ' + count + ' ticks')
      }
      if (args.out) {
        const outTraces = stripTracesForOut(traces, tracesMode)
        const payload = {version: OBSERVE_OUT_VERSION, summary, ...extra, tape, ...(outTraces !== undefined ? {traces: outTraces} : {})}
        await writeFile(resolve(args.out), JSON.stringify(payload) + '\n')
      }
      return {code: exitCode, unclosed}
    } catch (error) {
      runError = error
      runAborted = true
      const lastBrowserPid = browserPid
      if (!lostError && isWebglLossMessage(error?.message)) {
        const activeSide = sides?.find(s => s.slot?.inUse && s.phase !== 'done' && s.phase !== 'cached') ?? null
        lose(error instanceof Error ? error : new Error(String(error)), {
          crashClass: 'webgl',
          side: activeSide?.name ?? null,
          phase: activeSide?.phase ?? null,
        })
      }
      for (const slot of checkedOut) await releasePage(slot, true)
      checkedOut.length = 0
      const sidesDiag = Object.fromEntries((sides ?? []).map(s => [s.name, {
        archiveSha256: s.subject.sha256,
        clock: s.clock,
        cache: s.cacheStatus,
        phase: s.phase,
        recorded: s.recorded,
        target: s.targetTicks,
        windows: s.windows,
        ensureTick: s.ensureTick,
        pageId: s.slot?.pageId ?? null,
        reuse: s.slot?.reuseCount ?? null,
      }]))
      const meta = lostMeta ?? {crashClass: null, side: null, phase: null}
      const sideProgress = (sides ?? []).map(s =>
        s.name + ':' + s.subject.sha256.slice(0, 12) + ':' + s.cacheStatus + ':' + s.phase + ':' + s.recorded + '/' + s.targetTicks + ':win=' + s.windows + (s.slot ? ':page=' + s.slot.pageId + ':reuse=' + s.slot.reuseCount : ''),
      ).join(',')
      onStderr(
        'observe: failure kind=' + (lostError ? (meta.crashClass ?? 'unknown') : 'invariant') +
        ' side=' + (meta.side ?? '-') + ' phase=' + (meta.phase ?? '-') +
        ' mode=' + mode + ' pid=' + process.pid + (requestId !== null ? ' req=' + requestId : '') +
        ' browser=#' + browserLaunchSeq + ':' + (lastBrowserPid ?? '-') +
        ' gl=' + glBackend + ' glSync=' + glSync + ' warm=' + warmPages.length +
        ' sides=[' + sideProgress + ']',
      )
      if (lostError) {
        const err = lostError
        const crashClass = meta.crashClass ?? 'unknown'
        lostError = null
        lostMeta = null
        await closeBrowser().catch(() => {})
        slotManager.release()
        const cachedSides = (sides ?? []).filter(s => s.cached && !s.dupOf)
        const liveOnlySides = (sides ?? []).filter(s => !s.cached && !s.dupOf)
        const mixed = sides?.length === 2 && !sides[1]?.dupOf && cachedSides.length === 1 && liveOnlySides.length === 1
        const cachedHits = mixed ? cachedSides.map(s => ({
          side: s.name,
          kind: s.cacheStatus,
          keyHash: s.keyHash,
          sourceHash: s.cached.supersetHash ?? s.keyHash,
          archiveSha256: s.subject.sha256,
          compareDigest: sha(exactJson(captureComparisonPayload(s.cached.trace, s.cached.storage))),
          traceSha256: sha(JSON.stringify([s.cached.trace.initial, s.cached.trace.ticks])),
          storageDigest: sha(exactJson(s.cached.storage)),
          ticks: s.cached.trace.ticks.length,
        })) : []
        const crashInfo = {
          version: 1,
          crashClass,
          reason: String(err?.message ?? err),
          side: meta.side ?? null,
          phase: meta.phase ?? null,
          mixed,
          mode,
          pid: process.pid,
          browserLaunchSeq,
          browserPid: lastBrowserPid,
          glBackend,
          glSync,
          cachedHits,
          sides: sidesDiag,
        }
        onStderr(OBSERVE_CRASH_PREFIX + JSON.stringify(crashInfo))
        const msg = String(err) + (error === err ? '' : ' (then: ' + String(error?.message ?? error).split('\n')[0] + ')')
        onStderr(msg)
        return {code: OBSERVE_CRASH_EXIT, error: msg, crashInfo}
      }
      onStderr(String(error?.stack ?? error))
      return {code: 2, error: String(error?.message ?? error)}
    } finally {
      activeRuns--
      if (!persistent && runError) {
        await closeBrowser().catch(() => {})
        slotManager.release()
      }
    }
  }

  async function dispose () {
    const unclosed = await closeBrowser()
    slotManager.release()
    if (server.listening) server.close()
    return unclosed
  }

  return {runOne, dispose}
}
