// tools/capacity/web-load.ts
// time exported web players from a cold start to playable, or count the frames they miss in each act

import {launchServer} from '../verify/browser.ts'
import '../verify/entry.ts'
import {execFile, spawn, type ChildProcess} from 'node:child_process'
import {once} from 'node:events'
import {mkdir, readFile, writeFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {createServer, type AddressInfo} from 'node:net'
import {loadavg} from 'node:os'
import {join, resolve} from 'node:path'
import {parseArgs, promisify} from 'node:util'
import {isMainThread, parentPort, Worker} from 'node:worker_threads'
import {toolkit} from '../core/toolkit-root.mjs'
import {killBenchmarkBrowser, queryNvidiaSmi, snapshotProcessMemory} from './capacity-hfr.ts'
import {withinRateTolerance} from './capacity-rates.ts'

const DOWNLOADED_MARK = 'msis3-downloaded'
// the first of these a build's player names is the one its art-ready time comes from
const ART_MARKS = ['msis3-art-ready', 'msis3-loaded']
const PLAYABLE_TICKS = 30
const SONIC = 1
const SAMPLE_MS = 250
const WARMUP_MS = 5_000
const MILESTONE_LIMIT_MS = 900_000
const ACTION_LIMIT_MS = 60_000
const BUSY_LOAD = 4
const BAR = {medianPercent: 0.5, worstPercent: 1}
// lets the frame sampler be tried without a screen. its numbers are labelled software & never judged
const SOFTWARE_FRAMES = process.env.WEB_LOAD_SOFTWARE_FRAMES_SELFTEST === '1'

const SOFTWARE_ARGS = ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
  '--disable-dev-shm-usage', '--enable-precise-memory-info']
const HEADED_ARGS = ['--ozone-platform=wayland', '--use-gl=angle', '--use-angle=gl-egl', '--enable-gpu',
  '--ignore-gpu-blocklist', '--disable-dev-shm-usage', '--enable-precise-memory-info']

type Json = Record<string, any>
type MemorySample = {at: number, memory: ReturnType<typeof snapshotProcessMemory>, vramBytes: number | null}

interface Options {
  sides: Side[]
  runs: number
  out: string
  headed: boolean
  cpuSlowdown: number
  frames: boolean
  acts: number[]
  seconds: number
  resolution: number
}

interface Side {
  label: string
  dir: string
  // the archive's path & size from the export's receipt
  archive: string
  archiveBytes: number
  artMark: string
  origin: string
}

interface Session {
  page: any
  cdp: any
  server: any
  pid: number
  renderer: string
  // page errors, failed requests & requests off this machine, in the order they happened
  errors: string[]
  crashed: Promise<never>
  // one entry a second in a visible window: did the compositor's active window belong to this browser
  focus: boolean[]
  stopFocus: () => void
}

interface Milestones {
  downloadedMs: number | null
  titleVisibleMs: number | null
  titleUsableMs: number | null
  lastPickMs: number | null
  playableMs: number | null
  artReadyMs: number | null
}

const noMilestones = (): Milestones =>
  ({downloadedMs: null, titleVisibleMs: null, titleUsableMs: null, lastPickMs: null, playableMs: null, artReadyMs: null})
const execute = promisify(execFile)
const round = (value: number, digits = 1) => Number(value.toFixed(digits))
const reason = (error: unknown) => (error instanceof Error ? error.message : String(error)).split('\n')[0]
const median = (values: number[]) => {
  const sorted = values.toSorted((a, b) => a - b), mid = sorted.length >> 1
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2
}

// page side. both functions are sent to the browser as source, so they can only use what they define

// keep what the milestones need, before any of the player's own scripts run
function recordPage() {
  if (location.protocol !== 'http:') return
  const w = window as any
  const record = w.webLoad = {vm: null as any, tasks: [] as number[][], heap: [] as number[][], lastPickMs: null as number | null,
    drain: () => {}}
  // turbowarp publishes its vm to unsandboxed extensions as Scratch.vm, & every campaign loads three of them
  let scratch: any
  Object.defineProperty(w, 'Scratch', {configurable: true, enumerable: true, get: () => scratch, set(value) {
    scratch = value
    if (value?.vm) record.vm = value.vm
  }})
  const keep = (entries: PerformanceEntry[]) => record.tasks.push(...entries.map(e => [e.startTime, e.duration]))
  const observer = new PerformanceObserver(list => keep(list.getEntries()))
  observer.observe({type: 'longtask', buffered: true})
  record.drain = () => keep(observer.takeRecords())
  setInterval(() => record.heap.push([performance.now(), (performance as any).memory.usedJSHeapSize]), 500)
  window.addEventListener('click', event => {if (event.isTrusted) record.lastPickMs = performance.now()}, true)
}

// answer one milestone question at a time on the page's own clock
function checkPage() {
  if (location.protocol !== 'http:') return
  const w = window as any
  let before: string | null = null, usableMs: number | null = null, baseTick: number | null = null
  const top = (x: number, y: number, inside: string) => !!document.elementFromPoint(x, y)?.closest(inside)
  const picked = () => document.querySelector<HTMLElement>('.mm-page-title [aria-current="true"]')
  // older players cover a title that is already in the page, so ask what a click there would reach
  const titleShown = () => {
    const box = picked()?.getBoundingClientRect()
    return !!box && top(box.x + box.width / 2, box.y + box.height / 2, '.mm-page-title')
  }
  window.addEventListener('keydown', event => {if (event.isTrusted) before = picked()?.dataset.index ?? null}, true)
  // a redraw sets the attribute again w/o moving it, so compare the item & not the event
  new MutationObserver((_, observer) => {
    const now = picked()?.dataset.index
    if (before === null || now === undefined || now === before || !titleShown()) return
    usableMs = performance.now()
    observer.disconnect()
  }).observe(document, {subtree: true, attributes: true, attributeFilter: ['aria-current']})
  const scene = w.webLoadScene = () => {
    const runtime = w.webLoad.vm?.runtime, stage = runtime?.getTargetForStage()
    if (!stage) return null
    const read = (name: string) => stage.lookupVariableByNameAndType(name, '')?.value
    return {mode: read('mode'), zone: Number(read('s3k_zone_index')), act: Number(read('s3k_act')), character: Number(read('s3k_character')),
      tick: Number(read('hfr_tick')), lives: Number(read('lives')), x: Number(read('player_x')),
      right: runtime.ioDevices.keyboard.getKeyIsDown('right arrow'), canvasHeight: runtime.renderer.canvas.height}
  }
  const checks: Record<string, (arg: any) => number | null> = {
    title: () => titleShown() ? performance.now() : null,
    usable: () => usableMs,
    mark: name => performance.getEntriesByName(name)[0]?.startTime ?? null,
    playable: ({zone, act, character, ticks}) => {
      const now = scene()
      const live = now?.mode === 'play' && now.zone === zone && now.act === act && now.character === character
      if (!live || !top(innerWidth / 2, innerHeight / 2, '#app')) return baseTick = null
      if (baseTick === null || now.tick < baseTick) baseTick = now.tick
      if (now.tick - baseTick < ticks) return null
      baseTick = null
      return performance.now()
    },
  }
  w.webLoadCheck = ([name, arg]: [string, any]) => {
    // older players show a retry button of their own. newer ones say why on the loading page
    const retry = document.getElementById('retry')
    const fault = document.querySelector(retry && !retry.hidden ? '#status' : '.mm-fault')
    if (fault) return {stopped: fault.textContent || 'no message'}
    const at = checks[name](arg)
    return at === null ? null : {at}
  }
}

// read every frame time & the ticks between them. a page w/o the game reports no ticks
function sampleFrames(ms: number) {
  const w = window as any, stage = w.webLoad?.vm?.runtime.getTargetForStage()
  const tick = stage?.lookupVariableByNameAndType('hfr_tick', ''), mode = stage?.lookupVariableByNameAndType('mode', '')
  const stamps = new Float64Array(ms + 1000), calls = new Float64Array(ms + 1000)
  const rounded = (times: Float64Array) => Array.from(times.subarray(0, count), t => Math.round(t * 1000) / 1000)
  let count = 0, ticks = 0, last = Number(tick?.value), outOfPlay = 0
  return new Promise<Json>(done => requestAnimationFrame(function frame(now) {
    if (tick) {
      const value = Number(tick.value)
      if (count && value > last) ticks += value - last
      last = value
      if (mode.value !== 'play') outOfPlay++
    }
    calls[count] = performance.now()
    stamps[count++] = now
    if (now - stamps[0] < ms && count < stamps.length) requestAnimationFrame(frame)
    else done({stamps: rounded(stamps), calls: rounded(calls), ticks: tick ? ticks : null, outOfPlay})
  }))
}

function collectPage() {
  const w = window as any
  w.webLoad.drain()
  return {
    timeOrigin: performance.timeOrigin, tasks: w.webLoad.tasks, heap: w.webLoad.heap, lastPickMs: w.webLoad.lastPickMs,
    scene: w.webLoadScene(), status: document.querySelector('#status, .mm-strip')?.textContent ?? null,
    marks: performance.getEntriesByType('mark').map(e => [e.name, e.startTime]),
    resources: (performance.getEntriesByType('resource') as PerformanceResourceTiming[])
      .map(e => ({url: e.name, transferBytes: e.transferSize, bodyBytes: e.encodedBodySize, durationMs: e.duration, endMs: e.responseEnd})),
  }
}

// a memory snapshot blocks for tens of milliseconds, so it stays off the thread that presses the keys
function serveMemorySamples() {
  const port = parentPort!
  let samples: MemorySample[] = [], timer: NodeJS.Timeout, pid = 0, gpu = false
  const sample = () => {
    const at = Date.now()
    const vramBytes = gpu && samples.length % 4 === 0 ? queryNvidiaSmi()?.vramUsedBytes ?? null : null
    samples.push({at, memory: snapshotProcessMemory(pid), vramBytes})
    timer = setTimeout(sample, Math.max(0, SAMPLE_MS - (Date.now() - at)))
  }
  port.on('message', request => {
    clearTimeout(timer)
    if (!request) return port.postMessage(samples)
    samples = []
    ;({pid, gpu} = request)
    sample()
  })
  port.postMessage('ready')
}

async function startSampler() {
  const worker = new Worker(new URL(import.meta.url))
  await once(worker, 'message')
  return {
    start: (pid: number, gpu: boolean) => worker.postMessage({pid, gpu}),
    async stop(): Promise<MemorySample[]> {
      worker.postMessage(null)
      return (await once(worker, 'message'))[0]
    },
    close: () => worker.terminate(),
  }
}

// one question in flight at a time. v8 answers late while a long task runs, so count what was due too
function watchHeap(cdp: any) {
  const samples: Json[] = []
  let due = 0, waiting = false
  const timer = setInterval(async () => {
    due++
    if (waiting) return
    waiting = true
    const askedAt = Date.now()
    const usage = await cdp.send('Runtime.getHeapUsage').catch(() => null)
    if (usage) samples.push({askedAt, answeredAt: Date.now(), ...usage})
    waiting = false
  }, SAMPLE_MS)
  return () => {
    clearInterval(timer)
    return {due, landed: samples.length, samples: samples.slice()}
  }
}

async function hyprland(query: string): Promise<any> {
  const {stdout} = await execute('hyprctl', [query, '-j'], {timeout: 3000})
  return JSON.parse(stdout)
}

// playwright makes every page believe it has focus, so only the compositor can say which window does
async function requireFocus(pid: number) {
  for (let i = 0; i < 20; i++) {
    if ((await hyprland('activewindow')).pid === pid) return
    await new Promise(done => setTimeout(done, 250))
  }
  throw Error('Refusing headed numbers: the browser window is not the focused one.')
}

const readRenderer = () => {
  const gl = document.createElement('canvas').getContext('webgl')
  const info = gl?.getExtension('WEBGL_debug_renderer_info')
  return {name: info ? String(gl!.getParameter(info.UNMASKED_RENDERER_WEBGL)) : 'none', visible: document.visibilityState === 'visible'}
}

function watchPage(page: any, origins: string[]) {
  const errors: string[] = []
  page.on('pageerror', (error: Error) => errors.push('page error: ' + reason(error)))
  // the player catches its own failures & only logs them
  page.on('console', (entry: any) => {if (entry.type() === 'error') errors.push('console error: ' + entry.text().slice(0, 300))})
  page.on('requestfailed', (request: any) => errors.push('failed request: ' + request.url() + ' ' + request.failure()?.errorText))
  page.on('response', (response: any) => {if (response.status() >= 400) errors.push('HTTP ' + response.status() + ': ' + response.url())})
  page.on('request', (request: any) => {
    const url = new URL(request.url())
    if (/^(https?|wss?):$/.test(url.protocol) && !origins.includes(url.origin)) errors.push('request left localhost: ' + url.href)
  })
  const crashed = new Promise<never>((_, reject) => page.on('crash', () => reject(Error('The tab crashed.'))))
  crashed.catch(() => {})
  return {errors, crashed}
}

async function openSession(options: Options): Promise<Session> {
  const {chromium} = createRequire(join(toolkit, 'package.json'))('playwright')
  const {headed} = options
  const server = await launchServer(chromium, {headless: !headed, args: headed ? HEADED_ARGS : SOFTWARE_ARGS})
  try {
    const browser = await chromium.connect(server.wsEndpoint())
    const page = await browser.newPage({viewport: headed ? {width: 1920, height: 1080} : {width: 1280, height: 720}})
    page.setDefaultTimeout(ACTION_LIMIT_MS)
    const watched = watchPage(page, options.sides.map(side => side.origin))
    const cdp = await page.context().newCDPSession(page)
    if (options.cpuSlowdown > 1) await cdp.send('Emulation.setCPUThrottlingRate', {rate: options.cpuSlowdown})
    await page.addInitScript(recordPage)
    await page.addInitScript(checkPage)
    const pid = server.process().pid, renderer = await page.evaluate(readRenderer), focus: boolean[] = []
    let timer: NodeJS.Timeout | undefined
    if (headed) {
      if (!/NVIDIA/i.test(renderer.name)) throw Error('Refusing headed numbers: WebGL runs on ' + renderer.name + '.')
      if (!renderer.visible) throw Error('Refusing headed numbers: the page is not visible.')
      await requireFocus(pid)
      timer = setInterval(() => hyprland('activewindow').then(w => focus.push(w.pid === pid), () => focus.push(false)), 1000)
    }
    return {page, cdp, server, pid, renderer: renderer.name, focus, stopFocus: () => clearInterval(timer), ...watched}
  } catch (error) {
    await killBenchmarkBrowser(server)
    throw error
  }
}

// everything that went wrong around the page, read before the browser goes away
function sessionFailures({errors, focus}: Session, headed: boolean) {
  const lost = focus.filter(own => !own).length
  return [...errors, ...(lost ? ['window lost focus in ' + lost + ' of ' + focus.length + ' checks'] : []),
    ...(headed && !focus.length ? ['window focus was never checked'] : [])]
}

const askPage = (query: [string, unknown]) => (window as any).webLoadCheck?.(query)

function readAnswer(name: string, answer: {at: number, stopped?: string} | null) {
  if (answer?.stopped) throw Error('The player stopped before "' + name + '": ' + answer.stopped)
  return answer?.at ?? null
}

// wait for a page condition, but stop as soon as the player gives up or the tab dies
async function reach(session: Session, name: string, arg: unknown = null) {
  const found = session.page.waitForFunction(askPage, [name, arg], {polling: 'raf', timeout: MILESTONE_LIMIT_MS})
  found.catch(() => {})
  return readAnswer(name, await (await Promise.race([found, session.crashed])).jsonValue())
}

// a title counts once a real key press has moved its selection, however long it was on screen before that
async function openTitle(session: Session, side: Side, milestones: Milestones) {
  const {page} = session
  await page.goto(side.origin + '/', {waitUntil: 'commit'})
  milestones.titleVisibleMs = await reach(session, 'title')
  const deadline = Date.now() + MILESTONE_LIMIT_MS
  while (milestones.titleUsableMs === null) {
    if (Date.now() > deadline) throw Error('The title never answered a key press.')
    await Promise.race([page.keyboard.press('ArrowDown', {delay: 40}), session.crashed])
    milestones.titleUsableMs = readAnswer('usable', await Promise.race([page.evaluate(askPage, ['usable', null]), session.crashed]))
  }
}

async function enterAct({page}: Session, act: number) {
  await page.locator('.mm-page-title [data-index="1"]').click()
  await page.locator('.mm-page-acts [data-index="' + (act - 1) + '"]').click()
  await page.locator('.mm-page-characters [data-index="' + SONIC + '"]').click()
  return page.evaluate(() => (window as any).webLoad.lastPickMs)
}

const playable = (session: Session, act: number) =>
  reach(session, 'playable', {zone: Math.ceil(act / 2), act: 2 - act % 2, character: SONIC, ticks: PLAYABLE_TICKS})

async function walkLoad(session: Session, side: Side, milestones: Milestones) {
  await openTitle(session, side, milestones)
  milestones.lastPickMs = await enterAct(session, 1)
  milestones.playableMs = await playable(session, 1)
  milestones.artReadyMs = await reach(session, 'mark', side.artMark)
}

const peak = (values: number[]) => values.length ? Math.max(...values) : null

function peakMemory(samples: MemorySample[], heap: ReturnType<ReturnType<typeof watchHeap>>, pageHeap: number[][]) {
  const kinds = ['browser', 'renderer', 'gpu-process'] as const
  return {
    // both heap numbers count array buffers & can read far above the footprint, which is resident memory plus swap
    pageHeapBytes: peak(pageHeap.map(([, bytes]) => bytes)), pageHeapSamples: pageHeap.length,
    cdpHeapBytes: peak(heap.samples.map(s => s.usedSize + s.backingStorageSize)),
    cdpHeapSamples: heap.landed, cdpHeapSamplesDue: heap.due, cdpHeapLongestWaitMs: peak(heap.samples.map(s => s.answeredAt - s.askedAt)),
    rssBytes: peak(samples.map(s => s.memory.rssBytes)), footprintBytes: peak(samples.map(s => s.memory.footprintBytes)),
    rssByProcess: Object.fromEntries(kinds.map(kind => [kind, peak(samples.map(s => s.memory.rssByType[kind]))])),
    footprintByProcess: Object.fromEntries(kinds.map(kind => [kind, peak(samples.map(s => s.memory.footprintByType[kind]))])),
    processSamples: samples.length,
    processLongestGapMs: peak(samples.slice(1).map((s, i) => s.at - samples[i].at)),
  }
}

const blocks = (tasks: number[][]) => ({
  count: tasks.length, longestMs: peak(tasks.map(([, ms]) => ms)) ?? 0,
  over50Ms: tasks.reduce((sum, [, ms]) => sum + ms - 50, 0),
})

async function loadRun(side: Side, options: Options, sampler: Awaited<ReturnType<typeof startSampler>>) {
  const loadStart = loadavg()[0]
  const vramBefore = options.headed ? queryNvidiaSmi()?.vramUsedBytes ?? null : null
  const milestones = noMilestones(), failures: string[] = []
  const session = await openSession(options)
  try {
    sampler.start(session.pid, options.headed)
    const stopHeap = watchHeap(session.cdp)
    await walkLoad(session, side, milestones).catch(error => failures.push(reason(error)))
    const heap = stopHeap(), processes = await sampler.stop()
    const late = new Promise<null>(done => setTimeout(done, 10_000, null).unref())
    const page: Json | null = await Promise.race([session.page.evaluate(collectPage).catch(() => null), late])
    session.stopFocus()
    // marks outlive a run that stopped early, so read them from the page & not from how far the walk got
    const markAt = (name: string) => page?.marks.find((mark: [string, number]) => mark[0] === name)?.[1] ?? null
    milestones.downloadedMs = markAt(DOWNLOADED_MARK)
    milestones.artReadyMs = markAt(side.artMark)
    for (const [name, at] of Object.entries(milestones)) if (at === null) failures.push('missing milestone: ' + name)
    failures.push(...sessionFailures(session, options.headed))
    const archive = page?.resources.find((entry: Json) => entry.url === side.origin + '/' + side.archive)
    if (!archive || archive.transferBytes < side.archiveBytes) failures.push('the archive was not downloaded in full')
    if (!heap.landed || !page?.heap.length || !processes.length) failures.push('no memory samples')
    const usable = milestones.titleUsableMs ?? Infinity, tasks: number[][] = page?.tasks ?? []
    const {lastPickMs, playableMs} = milestones
    return {
      side: side.label, rendering: options.headed ? 'hardware' : 'software', renderer: session.renderer, failures,
      loadAverage: {start: round(loadStart), end: round(loadavg()[0])}, artMark: side.artMark,
      ...milestones, pickToPlayableMs: playableMs === null || lastPickMs === null ? null : playableMs - lastPickMs,
      archiveBytes: archive?.transferBytes ?? null,
      totalBytes: page ? page.resources.reduce((sum: number, entry: Json) => sum + entry.transferBytes, 0) : null,
      blocks: {beforeTitle: blocks(tasks.filter(([start]) => start < usable)), afterTitle: blocks(tasks.filter(([start]) => start >= usable))},
      memory: {...peakMemory(processes, heap, page?.heap ?? []), vramBefore, vramPeak: peak(processes.flatMap(s => s.vramBytes ?? []))},
      raw: {page, heap, processes, focus: session.focus},
    }
  } finally {
    session.stopFocus()
    await killBenchmarkBrowser(session.server)
  }
}

const gapsBetween = (times: number[]) => times.slice(1).map((at, i) => at - times[i])

// the display's own interval, from a page w/ nothing to draw. frame times come rounded, so average the normal gaps
function refreshInterval(stamps: number[]) {
  const gaps = gapsBetween(stamps), middle = median(gaps)
  const normal = gaps.filter(gap => Math.abs(gap - middle) < middle / 2)
  return normal.reduce((sum, gap) => sum + gap, 0) / normal.length
}

// count against the display's interval & not the game's own, or a steady half rate would look perfect
// * a frame that starts late keeps its slot's time, so long frames are measured from when they really ran
function frameStats({stamps, calls}: Json, refreshMs: number) {
  const slots = gapsBetween(stamps), gaps = gapsBetween(calls), longest = Math.max(...gaps)
  const missed = slots.reduce((sum, gap) => sum + Math.max(0, Math.round(gap / refreshMs) - 1), 0)
  return {
    frames: stamps.length, missed, missedPercent: 100 * missed / (slots.length + missed),
    longestMs: longest, longestAtMs: calls[gaps.indexOf(longest)] - calls[0],
    over25Ms: gaps.filter(gap => gap > 25).length, spanMs: stamps.at(-1)! - stamps[0],
  }
}

// a covered window stops getting frames, so a sample that runs far past its length is an error too
async function takeFrames(session: Session, seconds: number): Promise<Json> {
  const late = new Promise<never>((_, reject) => setTimeout(reject, seconds * 1000 + 30_000, Error('The page stopped getting frames.')).unref())
  return Promise.race([session.page.evaluate(sampleFrames, seconds * 1000), late, session.crashed])
}

async function setResolution({page}: Session, resolution: number) {
  await page.locator('.mm-page-title [data-index="3"]').click()
  const value = page.locator('button.op-value[aria-label^="Resolution "]')
  const wanted = 'Resolution ' + (resolution === 2160 ? '4K' : resolution + 'p')
  for (let i = 0; i < 5 && await value.getAttribute('aria-label') !== wanted; i++) await page.locator('button.op-label:text-is("Resolution")').click()
  if (await value.getAttribute('aria-label') !== wanted) throw Error('The options menu has no ' + wanted + '.')
  await page.keyboard.press('Escape', {delay: 70})
  await page.locator('.mm-page-title').waitFor()
}

// pausing is ignored while sonic is down, so keep asking until the menu opens
async function quitToTitle({page}: Session) {
  for (let i = 0; !await page.locator('.mm-pause').isVisible(); i++) {
    if (i === 15) throw Error('The pause menu never opened.')
    await page.keyboard.press('Enter', {delay: 70})
    await page.locator('.mm-pause').waitFor({timeout: 2000}).catch(() => {})
  }
  await page.locator('.mm-page-pause [data-index="3"]').click()
  await page.locator('.mm-page-confirm [data-index="1"]').click()
  await page.locator('.mm-page-title').waitFor()
}

async function sampleAct(session: Session, act: number, options: Options, refreshMs: number) {
  const {page} = session, scene = () => page.evaluate(() => (window as any).webLoadScene())
  const loadStart = loadavg()[0]
  await enterAct(session, act)
  await playable(session, act)
  await page.keyboard.down('ArrowRight')
  try {
    await page.waitForTimeout(WARMUP_MS)
    const before = await scene(), sample = await takeFrames(session, options.seconds), after = await scene()
    const failures: string[] = []
    if (sample.outOfPlay) failures.push('the game left play for ' + sample.outOfPlay + ' frames')
    if (!before.right || !after.right) failures.push('the right key was not held in the game')
    if (before.zone !== after.zone || before.act !== after.act) failures.push('the act changed during the sample')
    if (after.canvasHeight !== options.resolution) failures.push('the game drew at ' + after.canvasHeight + 'p')
    const stats = frameStats(sample, refreshMs)
    return {act, failures, loadAverage: {start: round(loadStart), end: round(loadavg()[0])}, ...stats,
      ownIntervalMs: refreshInterval(sample.stamps), ticksPerSecond: 1000 * sample.ticks / stats.spanMs, before, after, stamps: sample.stamps, calls: sample.calls}
  } finally {
    await page.keyboard.up('ArrowRight').catch(() => {})
  }
}

async function framesRun(side: Side, options: Options) {
  const result = {side: side.label, rendering: options.headed ? 'hardware' : 'software', renderer: '', refreshMs: 0, displayHz: null as number | null,
    loadAverage: {start: round(loadavg()[0]), end: 0}, control: null as Json | null, acts: [] as Awaited<ReturnType<typeof sampleAct>>[],
    failures: [] as string[]}
  const session = await openSession(options)
  try {
    result.renderer = session.renderer
    const {stamps, calls} = await takeFrames(session, options.seconds)
    result.refreshMs = refreshInterval(stamps)
    result.control = {...frameStats({stamps, calls}, result.refreshMs), stamps, calls}
    const hz = 1000 / result.refreshMs
    if (options.headed) {
      result.displayHz = (await hyprland('monitors')).find((monitor: Json) => monitor.focused).refreshRate
      if (!withinRateTolerance(hz, result.displayHz!)) throw Error('The blank page ran at ' + round(hz) + ' Hz on a ' + result.displayHz + ' Hz display.')
      if (result.control.missedPercent > BAR.medianPercent) throw Error('The blank page missed ' + round(result.control.missedPercent, 2) + '% of its frames, so the machine is not quiet.')
    }
    await openTitle(session, side, noMilestones())
    await setResolution(session, options.resolution)
    for (const [i, act] of options.acts.entries()) {
      if (i) await quitToTitle(session)
      result.acts.push(await sampleAct(session, act, options, result.refreshMs))
    }
  } catch (error) {
    result.failures.push(reason(error))
  } finally {
    session.stopFocus()
    result.failures.push(...sessionFailures(session, options.headed))
    result.loadAverage.end = round(loadavg()[0])
    await killBenchmarkBrowser(session.server)
  }
  return result
}

async function freePort() {
  const probe = createServer().listen(0, '127.0.0.1')
  await once(probe, 'listening')
  const {port} = probe.address() as AddressInfo
  probe.close()
  await once(probe, 'close')
  return port
}

// serve an export w/ its own play.ts, the way a player would open it
async function startExport(side: Side, servers: ChildProcess[]) {
  const port = await freePort()
  const server = spawn(process.execPath, [join(side.dir, 'play.ts')], {env: {...process.env, PORT: String(port)}, stdio: ['ignore', 'pipe', 'inherit']})
  servers.push(server)
  const exited = once(server, 'exit').then(() => {throw Error(side.label + '\'s play.ts stopped before it was ready.')})
  await Promise.race([once(server.stdout!, 'data'), exited])
  exited.catch(() => {})
  side.origin = 'http://127.0.0.1:' + port
}

async function readSide(value: string): Promise<Side> {
  const split = value.indexOf('=')
  if (split < 1) throw Error('--export takes label=DIR, not ' + value)
  const label = value.slice(0, split), dir = resolve(value.slice(split + 1))
  const receipt = JSON.parse(await readFile(join(dir, 'receipt.json'), 'utf8'))
  const scripts = Object.keys(receipt.files).filter(name => /^public\/player-\w+\.js$/.test(name))
  const source = (await Promise.all(scripts.map(name => readFile(join(dir, name), 'utf8')))).join('\n')
  const artMark = ART_MARKS.find(mark => source.includes(mark))
  if (!artMark || !source.includes(DOWNLOADED_MARK)) throw Error(label + ' was exported before the player set load marks. Export it again.')
  return {label, dir, archive: receipt.archive, archiveBytes: receipt.files[receipt.archive].bytes, artMark, origin: ''}
}

function numberFlag(name: string, value: string, allowed: (n: number) => boolean) {
  const n = Number(value)
  if (!Number.isInteger(n) || !allowed(n)) throw Error('--' + name + ' cannot be ' + value)
  return n
}

async function readOptions(): Promise<Options> {
  const {values} = parseArgs({options: {
    export: {type: 'string', multiple: true}, out: {type: 'string'}, runs: {type: 'string', default: '5'},
    headed: {type: 'boolean', default: false}, 'cpu-slowdown': {type: 'string', default: '1'}, frames: {type: 'boolean', default: false},
    acts: {type: 'string', default: 'all'}, seconds: {type: 'string', default: '60'}, resolution: {type: 'string', default: '720'},
  }})
  if (!values.out || !values.export || values.export.length > 2) throw Error('Give --out DIR and one or two --export label=DIR.')
  if (values.frames && !values.headed && !SOFTWARE_FRAMES) throw Error('--frames needs --headed. Software rendering says nothing about missed frames.')
  const sides = await Promise.all(values.export.map(readSide))
  if (new Set(sides.map(side => side.label)).size < sides.length) throw Error('Each --export needs its own label.')
  const acts = values.acts === 'all' ? Array.from({length: 12}, (_, i) => i + 1) : values.acts.split(',').map(act => numberFlag('acts', act, n => n >= 1 && n <= 12))
  return {
    sides, acts, out: resolve(values.out), headed: values.headed, frames: values.frames,
    runs: numberFlag('runs', values.runs, n => n > 0), seconds: numberFlag('seconds', values.seconds, n => n > 0),
    cpuSlowdown: numberFlag('cpu-slowdown', values['cpu-slowdown'], n => n > 0),
    resolution: numberFlag('resolution', values.resolution, n => [720, 1080, 1440, 2160].includes(n)),
  }
}

type LoadRun = Awaited<ReturnType<typeof loadRun>>
type FramesRun = Awaited<ReturnType<typeof framesRun>>

const seconds = (ms: number) => (ms / 1000).toFixed(2) + ' s'
const mib = (bytes: number) => Math.round(bytes / 1048576) + ' MiB'
const LOAD_ROWS: [string, (r: LoadRun) => number | null, (value: number) => string][] = [
  ['title usable', r => r.titleUsableMs, seconds],
  ['last pick to playable', r => r.pickToPlayableMs, seconds],
  ['playable', r => r.playableMs, seconds],
  ['all art ready', r => r.artReadyMs, seconds],
  ['downloaded', r => r.downloadedMs, seconds],
  ['archive bytes', r => r.archiveBytes, mib],
  ['longest block before title', r => r.blocks.beforeTitle.longestMs, seconds],
  ['blocked past 50 ms before title', r => r.blocks.beforeTitle.over50Ms, seconds],
  ['longest block after title', r => r.blocks.afterTitle.longestMs, seconds],
  ['blocked past 50 ms after title', r => r.blocks.afterTitle.over50Ms, seconds],
  ['peak js heap, in page', r => r.memory.pageHeapBytes, mib],
  ['peak js heap, devtools', r => r.memory.cdpHeapBytes, mib],
  ['peak memory & swap, all processes', r => r.memory.footprintBytes, mib],
  ['peak memory & swap, browser', r => r.memory.footprintByProcess.browser, mib],
  ['peak memory & swap, renderer', r => r.memory.footprintByProcess.renderer, mib],
  ['peak memory & swap, gpu process', r => r.memory.footprintByProcess['gpu-process'], mib],
  ['video memory added at peak', r => r.memory.vramPeak === null || r.memory.vramBefore === null ? null : r.memory.vramPeak - r.memory.vramBefore, mib],
]

// median w/ the lowest & highest run beside it
const spread = (values: number[], format: (value: number) => string) =>
  format(median(values)) + (values.length > 1 ? ' (' + format(Math.min(...values)) + ' to ' + format(Math.max(...values)) + ')' : '')

function table(rows: string[][]) {
  const widths = rows[0].map((_, i) => Math.max(...rows.map(row => row[i].length)))
  return rows.map(row => row.map((cell, i) => cell.padEnd(widths[i])).join('  ').trimEnd()).join('\n')
}

function loadTable({sides}: Options, runs: LoadRun[]) {
  const passed = sides.map(side => runs.filter(r => r.side === side.label && !r.failures.length))
  const head = ['median (lowest to highest)', ...sides.map((side, i) => side.label + ', ' + passed[i].length + ' of ' + runs.filter(r => r.side === side.label).length + ' runs passed')]
  return table([head, ...LOAD_ROWS.map(([label, pick, format]) => [label, ...passed.map(runs => {
    const values = runs.map(pick).filter(value => value !== null)
    return values.length ? spread(values, format) : '-'
  })])])
}

// an act passes only when every run sampled it cleanly & stayed inside the bar
function judgeAct(act: number, runs: FramesRun[]) {
  const samples = runs.map(r => r.failures.length ? undefined : r.acts.find(sample => sample.act === act && !sample.failures.length)).filter(sample => !!sample)
  const missed = samples.map(sample => sample.missedPercent)
  const inside = samples.length === runs.length && median(missed) <= BAR.medianPercent && Math.max(...missed) <= BAR.worstPercent
  return {samples, missed, verdict: runs[0].rendering === 'software' ? 'software, not judged' : samples.length < runs.length ? 'incomplete' : inside ? 'pass' : 'over the bar'}
}

function framesTable({sides, acts}: Options, runs: FramesRun[]) {
  const rows = [['side', 'act', 'runs', 'refresh', 'missed, median', 'missed, worst', 'longest frame', 'over 25 ms', 'ticks/s', 'result']]
  for (const {label} of sides) for (const act of acts) {
    const own = runs.filter(r => r.side === label), {samples, missed, verdict} = judgeAct(act, own)
    const count = samples.length + ' of ' + own.length
    if (!samples.length) {rows.push([label, String(act), count, '-', '-', '-', '-', '-', '-', verdict]); continue}
    const slowest = samples.reduce((a, b) => a.longestMs > b.longestMs ? a : b)
    rows.push([label, String(act), count, round(1000 / median(own.filter(r => r.refreshMs).map(r => r.refreshMs)), 1) + ' Hz',
      median(missed).toFixed(2) + '%', Math.max(...missed).toFixed(2) + '%',
      slowest.longestMs.toFixed(1) + ' ms at ' + (slowest.longestAtMs / 1000).toFixed(1) + ' s',
      String(samples.reduce((sum, sample) => sum + sample.over25Ms, 0)), median(samples.map(s => s.ticksPerSecond)).toFixed(1), verdict])
  }
  return table(rows)
}

function reportRun(kind: string, i: number, total: number, result: LoadRun | FramesRun) {
  const failures = [...result.failures, ...('acts' in result ? result.acts.flatMap(sample => sample.failures.map(text => 'act ' + sample.act + ': ' + text)) : [])]
  const {start, end} = result.loadAverage
  console.log(kind + ' run ' + (i + 1) + '/' + total + '  ' + result.side + '  ' + result.rendering + '  load average ' + start + ' to ' + end +
    (Math.max(start, end) > BUSY_LOAD ? '  WARNING: busy machine, timings are not usable' : ''))
  if ('memory' in result) {
    const {cdpHeapSamples, cdpHeapSamplesDue, cdpHeapLongestWaitMs, pageHeapSamples, processSamples, processLongestGapMs} = result.memory
    console.log('  heap samples ' + cdpHeapSamples + ' of ' + cdpHeapSamplesDue + ' due, longest wait ' + seconds(cdpHeapLongestWaitMs ?? 0) +
      ', in page ' + pageHeapSamples + '. process samples ' + processSamples + ', longest gap ' + seconds(processLongestGapMs ?? 0))
  }
  for (const failure of failures) console.log('  FAILED  ' + failure)
  return failures.length === 0
}

async function main() {
  const options = await readOptions(), kind = options.frames ? 'frames' : 'load'
  await mkdir(options.out, {recursive: true})
  const started = new Date().toISOString(), file = join(options.out, kind + '-' + started.replace(/[:.]/g, '-') + '.json')
  const servers: ChildProcess[] = [], results: any[] = []
  const stopServers = () => servers.forEach(server => server.kill())
  process.on('exit', stopServers)
  // playwright answers this by closing one browser, & the next run would open another
  process.once('SIGTERM', () => process.exit(143))
  const sampler = options.frames ? null : await startSampler()
  // ab ba ab ba, so a slow drift on the machine lands on both sides
  const order = Array.from({length: options.runs}, (_, i) => i % 2 ? options.sides.toReversed() : options.sides).flat()
  let clean = true
  try {
    for (const side of options.sides) await startExport(side, servers)
    for (const [i, side] of order.entries()) {
      const result = sampler ? await loadRun(side, options, sampler) : await framesRun(side, options)
      results.push(result)
      clean = reportRun(kind, i, order.length, result) && clean
      // save after every run, since a full set of acts runs for over an hour
      await writeFile(file, JSON.stringify({kind, started, argv: process.argv.slice(2), node: process.version, options, runs: results}))
    }
  } finally {
    stopServers()
    await sampler?.close()
  }
  console.log('\n' + (options.headed ? 'visible window, ' + results[0].renderer : 'SOFTWARE rendering, never compare these with a visible window') +
    (options.cpuSlowdown > 1 ? ', cpu slowed ' + options.cpuSlowdown + 'x' : ''))
  console.log(options.frames ? framesTable(options, results) : loadTable(options, results))
  console.log('\nreport ' + file)
  const inBar = !options.frames || !options.headed || options.sides.every(({label}) => options.acts.every(act => judgeAct(act, results.filter(r => r.side === label)).verdict === 'pass'))
  process.exitCode = clean && inBar ? 0 : 1
}

if (isMainThread) await main()
else serveMemorySamples()
