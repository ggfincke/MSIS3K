// tools/capacity/web-load.ts
// time exported web players from cold/warm start to playable, or count the frames they miss in each act

import {launchServer} from '../verify/browser.ts'
import '../verify/entry.ts'
import {spawn, type ChildProcess} from 'node:child_process'
import {createHash} from 'node:crypto'
import {once} from 'node:events'
import {existsSync, realpathSync} from 'node:fs'
import {lstat, mkdir, readFile, realpath, writeFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {createServer, type AddressInfo} from 'node:net'
import {loadavg} from 'node:os'
import {join, resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {parseArgs, isDeepStrictEqual} from 'node:util'
import {isMainThread, parentPort, Worker} from 'node:worker_threads'
import {toolkit} from '../core/toolkit-root.mjs'
import {hyprland, killBenchmarkBrowser, monitorWindow, queryNvidiaSmi, snapshotProcessMemory} from './capacity-hfr.ts'
import type {Handoff, PhysicalMonitor} from './capacity-types.ts'
import {hardwareRenderer, observeSimulation, physicalEvidenceValid, playControlsAvailable, simulationProgress, skStages, visibleStages, withinRateTolerance} from './capacity-rates.ts'
import exitTape from '../../zones/multi/tapes/lbz2-ending-into-mhz1.json' with {type: 'json'}

const DOWNLOADED_MARK = 'msis3-downloaded'
// the first of these a build's player names is the one its art-ready time comes from
const ART_MARKS = ['msis3-art-ready', 'msis3-loaded']
const PLAYABLE_TICKS = 30
const SONIC = 1
const LAUNCH_BASE_EXIT = 12
const MUSHROOM_HILL_ENTRY = 13
const SANDOPOLIS_JUMP_KEY = 'z'
const HEX_SHA256 = /^[0-9a-f]{64}$/
const STAGE_ART_KEY = /^act-([1-9]\d*)$/
const STAGE_ART_PATH = /^public\/art\/act-([^/]+)\.png$/i
const LEGACY_STAGE_ART_PATH = /^public\/art\/act-([1-9]\d*)\.png$/
const SELECTABLE_SONIC = visibleStages.filter(map => map.modes.includes(SONIC))
const SELECTABLE_STAGES = new Set(visibleStages.map(map => map.stage))
const SK_STAGES = new Set(skStages.map(map => map.stage))
const SAMPLE_MS = 250
const WARMUP_MS = 5_000
const MILESTONE_LIMIT_MS = 900_000
const ACTION_LIMIT_MS = 60_000
const RELEASE_LIMIT_MS = 1_000
const BUSY_LOAD = 4
const REFRESH_RATES = [50, 75, 144]
const BAR = {medianPercent: 0.5, worstPercent: 1}
// lets the frame sampler be tried without a screen. its numbers are labelled software & never judged
const SOFTWARE_FRAMES = process.env.WEB_LOAD_SOFTWARE_FRAMES_SELFTEST === '1'

const SOFTWARE_ARGS = ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
  '--disable-dev-shm-usage', '--enable-precise-memory-info']
const HEADED_ARGS = ['--ozone-platform=wayland', '--use-gl=angle', '--use-angle=gl-egl', '--enable-gpu',
  '--ignore-gpu-blocklist', '--disable-dev-shm-usage', '--enable-precise-memory-info']
const USAGE = `node tools/capacity/web-load.ts --export label=DIR [--export label2=DIR] --out DIR [options]
  --runs N           cold loads or measured trials per act and export (default 5)
  --warm-runs N      warm reloads in the same browser context after each cold load (default 0)
  --headed           visible GPU-accelerated window (required for --frames)
  --cpu-slowdown N   CDP CPU throttling multiplier (default 1)
  --frames           one act, trial and export per invocation. Repeat with the same --out until complete
                     Exit 3 means more shards needed. Use a fresh output directory for each sweep.
  --acts all|13,21,24 Load runs enter the first selected stage (all = 13..24).
                     With --frames, all = 12..24 for the full gate. Stage 12 measures only the seeded exit to 13.
  --hz N             required physical refresh for --frames (50, 75 or 144, default inferred from the monitor)
  --seconds N        seconds per frame sample (default 60). Verdict requires 5+ runs of 60+ s without throttling
  --resolution N     backing height for --frames: 720, 1080, 1440 or 2160 (default 720)`

type Json = Record<string, any>
type CacheKind = 'cold' | 'warm'
type Transfer = 'full' | 'revalidated' | 'no-request'
type MemorySample = {at: number, memory: ReturnType<typeof snapshotProcessMemory>, vramBytes: number | null}

interface Options {
  sides: Side[]
  runs: number
  warmRuns: number
  out: string
  headed: boolean
  cpuSlowdown: number
  frames: boolean
  acts: number[]
  seconds: number
  hz: number | null
  resolution: number
}

interface Side {
  label: string
  dir: string
  // the archive's path, size & selectable stages from the export's receipt
  archive: string
  archiveBytes: number
  receiptSha256: string
  stages: number[]
  artMark: string
  origin: string
}

interface Session {
  context: any
  page: any
  cdp: any
  server: any
  pid: number
  renderer: string
  // page errors, failed requests & requests off this machine, in the order they happened
  errors: string[]
  archiveStatuses: number[]
  crashed: Promise<never>
  // one entry a second in a visible window: did the compositor's active window belong to this browser
  focus: boolean[]
  startFocus: () => void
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

type SandAttempt = {
  target: {zone: number, act: number, character: number}
  tick: number
  deaths: unknown
  awaitingDown: boolean
  delivered: boolean
  intact: boolean
  vm: any
  pressTick: number | null
  waitTick: number | null
  left: boolean
}

// answer one milestone question at a time on the page's own clock
export function checkPage() {
  if (location.protocol !== 'http:') return
  const w = window as any
  let before: string | null = null, usableMs: number | null = null, baseTick: number | null = null
  // sandopolis act 1's arrival, from the first look at him waiting in the sand until he can be played
  let sand: SandAttempt | null = null
  let activeKeyDown: {event: KeyboardEvent, vm: any, sand: SandAttempt, tick: number, delivered: boolean, broken: boolean} | null = null
  let releasing = false
  const hookedVms = new WeakSet<object>()
  const SAND_WAIT = 3, SAND_LEAP = 4
  const textInputs = new Set(['text', 'search', 'url', 'tel', 'email', 'password', 'number'])
  const vmJumpState = (vm: any): boolean | null => {
    const keyboard = vm?.runtime?.ioDevices?.keyboard
    return typeof keyboard?.getKeyIsDown === 'function' ? Boolean(keyboard.getKeyIsDown('z')) : null
  }
  const isJumpEvent = (event: KeyboardEvent) => {
    if (!event.isTrusted || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return false
    if (event.code) return event.code === 'KeyZ'
    return typeof event.key === 'string' && event.key.toLowerCase() === 'z'
  }
  const eventStillDispatching = (event: KeyboardEvent) => {
    if (typeof event.eventPhase === 'number' && event.eventPhase === 0) return false
    if ('currentTarget' in event && event.currentTarget === null) return false
    return true
  }
  const onVmJumpIo = (vm: any, isDown: boolean, wasDown: boolean, isDownAfter: boolean) => {
    if (!isDown) {
      if (activeKeyDown && activeKeyDown.vm === vm) activeKeyDown.broken = true
      if (sand && !sand.left && sand.delivered && sand.vm === vm) sand.intact = false
      return
    }
    const capture = activeKeyDown
    if (!capture || capture.vm !== vm || capture.broken || capture.delivered || !eventStillDispatching(capture.event)) {
      if (sand && !sand.left && sand.delivered && !wasDown) sand.intact = false
      return
    }
    if (wasDown || !isDownAfter || !sand || sand !== capture.sand || sand.left) return
    capture.delivered = true
    sand.delivered = true
    sand.intact = true
    sand.vm = vm
    sand.pressTick = capture.tick
    sand.tick = capture.tick
  }
  const hookVm = (vm: any) => {
    if (!vm || typeof vm !== 'object' || hookedVms.has(vm) || typeof vm.postIOData !== 'function') return
    hookedVms.add(vm)
    const original = vm.postIOData
    vm.postIOData = function (this: any, device: unknown, data: any, ...rest: unknown[]) {
      const isJumpKey = device === 'keyboard' && typeof data?.key === 'string' && data.key.toLowerCase() === 'z'
      const wasDown = isJumpKey ? Boolean(vmJumpState(this)) : false
      const result = original.call(this, device, data, ...rest)
      if (isJumpKey) onVmJumpIo(vm, Boolean(data?.isDown), wasDown, Boolean(vmJumpState(this)))
      return result
    }
  }
  const top = (x: number, y: number, inside: string) => !!document.elementFromPoint(x, y)?.closest(inside)
  const editableTarget = (target: Element | null) => {
    if (!target) return false
    if ((target as HTMLElement).isContentEditable) return true
    const tag = target.tagName?.toUpperCase()
    if (tag === 'TEXTAREA' || tag === 'SELECT') return true
    return tag === 'INPUT' && textInputs.has(((target as HTMLInputElement).type || 'text').toLowerCase())
  }
  const gameplayFocused = () => {
    const menu = document.getElementById('menu')
    return !document.hidden && document.hasFocus() && !(menu && !menu.hidden) &&
      top(innerWidth / 2, innerHeight / 2, '#app') && !editableTarget(document.activeElement)
  }
  const picked = () => document.querySelector<HTMLElement>('.mm-page-title [aria-current="true"]')
  // older players cover a title that is already in the page, so ask what a click there would reach
  const titleShown = () => {
    const box = picked()?.getBoundingClientRect()
    return !!box && top(box.x + box.width / 2, box.y + box.height / 2, '.mm-page-title')
  }
  window.addEventListener('keydown', event => {
    if (event.isTrusted) before = picked()?.dataset.index ?? null
    if (!sand?.awaitingDown || !isJumpEvent(event)) return
    const vm = w.webLoad?.vm
    hookVm(vm)
    const state = sandopolisState(sand.target)
    sand.awaitingDown = false
    if (!vm || !state || !state.readyToPress || state.deaths !== sand.deaths || !(state.tick >= sand.tick)) return
    const capture = {event, vm, sand, tick: state.tick, delivered: false, broken: false}
    activeKeyDown = capture
    queueMicrotask(() => {if (activeKeyDown === capture) activeKeyDown = null})
  }, true)
  window.addEventListener('keydown', event => {
    if (activeKeyDown?.event === event) activeKeyDown = null
  }, false)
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
    return {mode: read('mode'), zone: Number(read('s3k_zone_index')), act: Number(read('s3k_act')),
      live: read('mode') === 'play' && !Number(read('paused')) && !Number(read('s3k_zone_carry')) &&
        !Number(read('s3k_over')) && !Number(read('s3k_dead')) && w.playControlsAvailable(read),
      actShown: Number(read('s3k_act_shown')) || null, character: Number(read('s3k_character')),
      tick: Number(read('hfr_tick')), lives: Number(read('lives')), x: Number(read('player_x')),
      right: runtime.ioDevices.keyboard.getKeyIsDown('right arrow'), canvasHeight: runtime.renderer.canvas.height}
  }
  // physics_air_input replaces normal controls while hurt_active is set, and time over locks input
  const controllable = () => {
    const stage = w.webLoad?.vm?.runtime?.getTargetForStage()
    if (!stage) return false
    const read = (name: string) => stage.lookupVariableByNameAndType(name, '')?.value
    return !Number(read('hurt_active')) && !Number(read('s3k_time_over'))
  }
  const sandopolisState = ({zone, act, character}: {zone: number, act: number, character: number}) => {
    const runtime = w.webLoad?.vm?.runtime, stage = runtime?.getTargetForStage()
    if (!stage) return null
    const field = (name: string) => stage.lookupVariableByNameAndType(name, '')
    const read = (name: string) => field(name)?.value
    // a pause keeps the arrival. the title, another map or a death ends it
    const onMap = (read('mode') === 'play' || read('mode') === 'pause') && !Number(read('s3k_zone_carry')) &&
      !Number(read('s3k_over')) && !Number(read('s3k_dead')) &&
      Number(read('s3k_zone_index')) === zone && Number(read('s3k_act')) === act &&
      Number(read('s3k_character')) === character && Boolean(field('soz_entry_dy'))
    const hold = Number(read('s3k_player_hold'))
    const tick = Number(read('hfr_tick'))
    const active = read('mode') === 'play' && !Number(read('paused')) && gameplayFocused()
    const unlocked = !Number(read('s3k_ctrl_locked')) && !Number(read('s3k_transition_lock')) &&
      !Number(read('s3k_ring_hold')) && !Number(read('hurt_active')) && !Number(read('s3k_time_over')) &&
      Number(read('s3k_level_started') ?? 1) === 1
    const holdingValid = onMap && active && hold === SAND_WAIT && unlocked
    // only a tick spent waiting writes this, so it can still hold the last arrival's jump when a new wait begins
    const jumpRead = Boolean(Number(read('soz_jump_pressed')))
    const vmJumpDown = Boolean(runtime.ioDevices?.keyboard?.getKeyIsDown('z'))
    const jumpQueued = Boolean(Number(read('s3k_jump_queued')))
    const readyToPress = holdingValid && Number.isFinite(tick) && !jumpRead && !vmJumpDown &&
      !Number(read('z_prev')) && !Number(read('s3k_jump_raw')) && !Number(read('s3k_jump_spent')) &&
      !jumpQueued && !Number(read('s3k_jump_wait')) && !Number(read('s3k_sample_jump')) &&
      !Number(read('s3k_held_jump')) && !Number(read('s3k_input_cancel'))
    return {
      tick, hold, onMap, active, holdingValid, readyToPress, jumpRead, vmJumpDown, deaths: read('deaths'),
      zPrev: Boolean(Number(read('z_prev'))),
      jumpSpent: Boolean(Number(read('s3k_jump_spent'))),
      jumpQueued,
      cancel: Boolean(Number(read('s3k_input_cancel'))),
    }
  }
  const checks: Record<string, (arg: any) => any> = {
    title: () => titleShown() ? performance.now() : null,
    usable: () => usableMs,
    mark: name => performance.getEntriesByName(name)[0]?.startTime ?? null,
    mushroomSwitch: ({zone, act, character}) => {
      const now = scene()
      const stage = w.webLoad?.vm?.runtime?.getTargetForStage()
      const read = (name: string) => Number(stage?.lookupVariableByNameAndType(name, '')?.value)
      if (!now || now.mode !== 'play' || now.zone !== zone || now.act !== act || now.character !== character ||
          !now.right || !gameplayFocused() || read('deaths') !== 0)
        return {stopped: 'Mushroom Hill approach interrupted'}
      return now.live && controllable() && read('mhz_a1_phase') === 0 && read('obj_checkpoint_number') === 1
        ? performance.now() : null
    },
    playable: ({zone, act, character, ticks}) => {
      const now = scene()
      const live = now?.live && controllable() && now.zone === zone && now.act === act && now.character === character
      if (!live || !Number.isFinite(now.tick) || !top(innerWidth / 2, innerHeight / 2, '#app')) return baseTick = null
      if (baseTick === null || now.tick < baseTick) baseTick = now.tick
      if (now.tick - baseTick < ticks) return null
      baseTick = null
      return performance.now()
    },
    // no tick counts until he was seen waiting in the sand & our keyboard jump press reached the vm there
    sandopolisPlayable: ({jumpDown, ...target}) => {
      const vm = w.webLoad?.vm
      hookVm(vm)
      const vmJumpDown = vmJumpState(vm)
      if (!jumpDown && vmJumpDown === false) releasing = false
      const release = () => {
        releasing = true
        return {action: 'release'}
      }
      const letGo = () => (jumpDown || (releasing && vmJumpDown === true)) ? release() : null
      const forget = () => {
        sand = baseTick = null
        return letGo()
      }
      const state = sandopolisState(target)
      if (!state?.onMap || (sand && (state.deaths !== sand.deaths || !(state.tick >= sand.tick)))) return forget()
      if (sand) sand.tick = state.tick
      if (sand?.left) {
        // a restart from the pause menu drops him back into the sand
        if (state.hold !== 0 && state.hold !== SAND_LEAP) return forget()
        if (jumpDown || state.vmJumpDown) {
          baseTick = null
          return release()
        }
        if (!state.active) return baseTick = null
        const at = checks.playable(target)
        if (at === null) return null
        sand = null
        return {action: 'playable', at}
      }
      if (state.hold !== SAND_WAIT) {
        // a slow frame can run the whole leap, so the hold may already be over
        const leapt = state.jumpRead && (state.hold === SAND_LEAP || state.hold === 0)
        if (!sand?.delivered || !sand.intact || sand.vm !== vm || !jumpDown || !state.vmJumpDown || state.cancel || !leapt) {
          return forget()
        }
        sand.left = true
        baseTick = null
        return release()
      }
      if (!jumpDown) {
        if (releasing && state.vmJumpDown) return release()
        if (!state.readyToPress) {
          sand = null
          return null
        }
        sand = {
          target: {zone: target.zone, act: target.act, character: target.character},
          tick: state.tick, deaths: state.deaths,
          awaitingDown: true, delivered: false, intact: false, vm: null,
          pressTick: null, waitTick: null, left: false,
        }
        return {action: 'press'}
      }
      if (!sand) return forget()
      if (!sand.delivered) {
        if (!sand.awaitingDown) return forget()
        if (sand.waitTick === null) sand.waitTick = state.tick
        const missed = state.tick - sand.waitTick >= 2
        if (state.readyToPress && !missed) return null
        return forget()
      }
      if (!sand.intact || sand.vm !== vm || sand.pressTick === null) return forget()
      const stale = (state.zPrev || state.jumpSpent) && !state.jumpQueued
      const cancelled = state.cancel
      const missed = state.tick - sand.pressTick >= 2 && !state.jumpQueued
      if (state.holdingValid && !cancelled && !stale && !missed) return null
      return forget()
    },
  }
  w.webLoadCheck = ([name, arg]: [string, any]) => {
    // older players show a retry button of their own. newer ones say why on the loading page
    const retry = document.getElementById('retry')
    const fault = document.querySelector(retry && !retry.hidden ? '#status' : '.mm-fault')
    if (fault) return {stopped: fault.textContent || 'no message'}
    const result = checks[name](arg)
    return result === null ? null : typeof result === 'number' ? {at: result} : result
  }
}

// keep the warmup and timed window adjacent, including steps the player skips while waiting for art
async function sampleFrames({ms, warmupMs}: {ms: number, warmupMs: number}) {
  const w = window as any, runtime = w.webLoad?.vm?.runtime
  if (warmupMs && !runtime) throw Error('No game runtime for frame measurement')
  async function windowSample(length: number) {
    const stamps: number[] = [], calls: number[] = []
    let hidden = false
    const before = w.webLoadScene?.()
    const finish = runtime ? w.observeSimulation(runtime, 'play', 'ArrowRight') : null
    const start = performance.now()
    await new Promise<void>(done => requestAnimationFrame(function frame(now) {
      if (document.hidden || !document.hasFocus()) hidden = true
      stamps.push(now)
      calls.push(performance.now())
      if (calls.at(-1)! - start < length || now - stamps[0] < length) requestAnimationFrame(frame)
      else done()
    }))
    const observation = await finish?.()
    return {stamps, calls, hidden: hidden || observation?.hidden, observation, before, after: w.webLoadScene?.()}
  }
  const warmup = warmupMs ? await windowSample(warmupMs) : null
  return {...await windowSample(ms), warmup}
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

// playwright makes every page believe it has focus, so only the compositor can say which window does
async function requireFocus(pid: number) {
  for (let i = 0; i < 20; i++) {
    if ((await hyprland('activewindow')).pid === pid) return
    await new Promise(done => setTimeout(done, 250))
  }
  throw Error('Refusing headed numbers: the browser window is not the focused one.')
}

const readRenderer = () => {
  const gl = (window as any).webLoad?.vm?.runtime.renderer?.gl
  const info = gl?.getExtension('WEBGL_debug_renderer_info')
  return {name: info && gl.canvas.isConnected && !gl.isContextLost() ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : 'none',
    visible: document.visibilityState === 'visible' && document.hasFocus()}
}

const readRightKeyDown = () => {
  const keyboard = (window as any).webLoad?.vm?.runtime?.ioDevices?.keyboard
  return typeof keyboard?.getKeyIsDown === 'function' ? Boolean(keyboard.getKeyIsDown('right arrow')) : null
}

function watchPage(page: any, origin: string, archiveUrl: string | null) {
  const errors: string[] = [], archiveStatuses: number[] = []
  page.on('pageerror', (error: Error) => errors.push('page error: ' + reason(error)))
  // the player catches its own failures & only logs them
  page.on('console', (entry: any) => {if (entry.type() === 'error') errors.push('console error: ' + entry.text().slice(0, 300))})
  page.on('requestfailed', (request: any) => errors.push('failed request: ' + request.url() + ' ' + request.failure()?.errorText))
  page.on('response', (response: any) => {
    if (archiveUrl && response.url() === archiveUrl) archiveStatuses.push(response.status())
    if (response.status() >= 400) errors.push('HTTP ' + response.status() + ': ' + response.url())
  })
  const checkOrigin = (request: {url(): string}) => {
    const url = new URL(request.url())
    if (!/^(https?|wss?):$/.test(url.protocol)) return
    const expected = url.protocol.startsWith('ws') ? origin.replace(/^http/, 'ws') : origin
    if (url.origin !== expected) errors.push('request left localhost: ' + url.href)
  }
  page.on('request', checkOrigin)
  page.on('websocket', checkOrigin)
  const crashed = new Promise<never>((_, reject) => page.on('crash', () => reject(Error('The tab crashed.'))))
  watchCrash(crashed)
  return {errors, archiveStatuses, crashed}
}

async function attachPage(context: any, options: Options, side: Side) {
  const page = await context.newPage()
  page.setDefaultTimeout(ACTION_LIMIT_MS)
  const watched = watchPage(page, side.origin, options.frames ? null : side.origin + '/' + side.archive)
  const cdp = await context.newCDPSession(page)
  if (options.cpuSlowdown > 1) await cdp.send('Emulation.setCPUThrottlingRate', {rate: options.cpuSlowdown})
  return {page, cdp, ...watched}
}

async function openSession(options: Options, side: Side): Promise<Session> {
  const {chromium} = createRequire(join(toolkit, 'package.json'))('playwright')
  const {headed} = options
  const server = await launchServer(chromium, {headless: !headed, args: headed ? HEADED_ARGS : SOFTWARE_ARGS})
  try {
    const browser = await chromium.connect(server.wsEndpoint())
    const context = await browser.newContext({viewport: headed ? {width: 1920, height: 1080} : {width: 1280, height: 720}})
    await context.addInitScript({content: 'window.playControlsAvailable = ' + playControlsAvailable.toString() +
      (options.frames ? '; window.observeSimulation = ' + observeSimulation.toString() : '')})
    await context.addInitScript(recordPage)
    await context.addInitScript(checkPage)
    const attached = await attachPage(context, options, side)
    const pid = server.process().pid
    let timer: NodeJS.Timeout | undefined
    const session: Session = {
      context, server, pid, renderer: '', focus: [],
      startFocus() {
        clearInterval(timer)
        session.focus = []
        if (headed) timer = setInterval(() => hyprland('activewindow').then(w => session.focus.push(w.pid === pid), () => session.focus.push(false)), 1000)
      },
      stopFocus: () => clearInterval(timer),
      ...attached,
    }
    if (headed) {
      await requireFocus(pid)
      session.startFocus()
    }
    return session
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

interface CrashWatch {
  settled: boolean
  error: unknown
  listeners: Set<(error: unknown) => void>
}

const crashWatches = new WeakMap<Promise<never>, CrashWatch>()

// attach once per page crash promise so retries never retain callbacks or handles on it
function watchCrash(crashed: Promise<never>): CrashWatch {
  let watch = crashWatches.get(crashed)
  if (!watch) {
    watch = {settled: false, error: undefined, listeners: new Set()}
    crashWatches.set(crashed, watch)
    const settle = (error: unknown) => {
      if (watch!.settled) return
      watch!.settled = true
      watch!.error = error
      const listeners = [...watch!.listeners]
      watch!.listeners.clear()
      for (const notify of listeners) notify(error)
    }
    crashed.then(() => settle(Error('The tab crashed.')), settle)
  }
  return watch
}

// playwright times only its own polling, so race every reply w/ the deadline & a crash
async function within<T>(
  session: Session, name: string, deadline: number, run: () => Promise<T>, timeoutMessage?: string,
): Promise<T> {
  const crash = watchCrash(session.crashed)
  if (crash.settled) throw crash.error
  const message = timeoutMessage ?? 'Timed out waiting for "' + name + '"'
  const remaining = deadline - Date.now()
  if (remaining <= 0) throw Error(message)
  return new Promise<T>((resolve, reject) => {
    let done = false
    const finish = (ok: boolean, value: unknown) => {
      if (done) return
      done = true
      clearTimeout(timer)
      crash.listeners.delete(onCrash)
      if (ok) resolve(value as T)
      else reject(value)
    }
    const onCrash = (error: unknown) => finish(false, error)
    const timer = setTimeout(() => finish(false, Error(message)), remaining)
    crash.listeners.add(onCrash)
    let pending: Promise<T>
    try {
      pending = run()
    } catch (error) {
      finish(false, error)
      return
    }
    Promise.resolve(pending).then(
      value => finish(true, value),
      error => finish(false, error),
    )
  })
}

async function releaseKey(session: Session, name: string, key: string, deadline: number) {
  if (typeof session.page?.keyboard?.up !== 'function') return
  const crash = watchCrash(session.crashed)
  if (crash.settled) {
    // a crashed page may never answer, so send one direct release without waiting on it
    let pending: Promise<unknown>
    try {
      pending = Promise.resolve(session.page.keyboard.up(key))
    } catch {
      return
    }
    let immediate: NodeJS.Immediate | undefined
    await Promise.race([
      pending.catch(() => {}),
      new Promise<void>(done => { immediate = setImmediate(done) }),
    ]).finally(() => clearImmediate(immediate))
    return
  }
  await within(session, name, deadline, () => session.page.keyboard.up(key)).catch(() => {})
}

function pauseUntil(session: Session, name: string, deadline: number, ms: number) {
  let timer: NodeJS.Timeout | undefined
  return within(session, name, deadline, () => new Promise<void>(done => {
    timer = setTimeout(done, Math.max(0, Math.min(ms, deadline - Date.now())))
  })).finally(() => clearTimeout(timer))
}

async function askUntil(session: Session, name: string, query: [string, unknown], deadline: number) {
  const crash = watchCrash(session.crashed)
  if (crash.settled) throw crash.error
  const remaining = deadline - Date.now()
  if (remaining <= 0) throw Error('Timed out waiting for "' + name + '"')
  // playwright reads a timeout of 0 as no limit
  const timeout = Math.max(1, remaining)
  let found: any = null
  let lateHandle: any = null
  let settled = false
  let disposed = false
  const disposeOnce = (handle: any) => {
    if (disposed || typeof handle?.dispose !== 'function') return null
    disposed = true
    try {
      const pending = Promise.resolve(handle.dispose())
      pending.catch(() => {})
      return pending
    } catch {
      return null
    }
  }
  const wait = Promise.resolve(session.page.waitForFunction(askPage, query, {polling: 'raf', timeout}))
  wait.then(handle => {
    if (settled) disposeOnce(handle)
    else lateHandle = handle
  }, () => {})
  try {
    found = await within<any>(session, name, deadline, () => wait)
    return await within<any>(session, name, deadline, () => found.jsonValue())
  } finally {
    settled = true
    let handle = found ?? lateHandle
    found = lateHandle = null
    const pending = disposeOnce(handle)
    handle = null
    if (pending) {
      const disposeDeadline = Math.min(deadline, Date.now() + RELEASE_LIMIT_MS)
      if (!crash.settled && Date.now() < disposeDeadline) {
        await within(session, name, disposeDeadline, () => pending).catch(() => {})
      }
    }
  }
}

// wait for a page condition, but stop as soon as the player gives up or the tab dies
async function reach(session: Session, name: string, arg: unknown = null, timeout = MILESTONE_LIMIT_MS) {
  return readAnswer(name, await askUntil(session, name, [name, arg], Date.now() + timeout))
}

type SandopolisDecision =
  | {action: 'playable', at: number}
  | {action: 'press'}
  | {action: 'release'}

async function reachSandopolis(session: Session, arg: unknown, deadline: number): Promise<SandopolisDecision> {
  const answer: SandopolisDecision | {stopped: string} | null =
    await askUntil(session, 'playable', ['sandopolisPlayable', arg], deadline)
  if (!answer) throw Error('The player stopped before "playable": no response')
  if ('stopped' in answer) throw Error('The player stopped before "playable": ' + answer.stopped)
  return answer
}

// a title counts once a real key press has moved its selection, however long it was on screen before that
async function openTitle(session: Session, side: Side, milestones: Milestones) {
  const {page} = session
  await within(session, 'title', Date.now() + ACTION_LIMIT_MS, () => page.goto(side.origin + '/', {waitUntil: 'commit'}))
  milestones.titleVisibleMs = await reach(session, 'title')
  const end = Date.now() + MILESTONE_LIMIT_MS, deadline = end - RELEASE_LIMIT_MS
  while (milestones.titleUsableMs === null) {
    if (Date.now() >= deadline) throw Error('The title never answered a key press.')
    let pressed = false
    try {
      await within(session, 'usable', deadline, () => {
        pressed = true
        return page.keyboard.press('ArrowDown', {delay: 40})
      }, 'The title never answered a key press.')
    } catch (error) {
      if (pressed) await releaseKey(session, 'usable', 'ArrowDown', Math.min(end, Date.now() + RELEASE_LIMIT_MS))
      throw error
    }
    milestones.titleUsableMs = readAnswer('usable', await within(session, 'usable', deadline,
      () => page.evaluate(askPage, ['usable', null]), 'The title never answered a key press.'))
  }
}

export function stageChoice(stage: number) {
  if (stage !== LAUNCH_BASE_EXIT && !skStages.some(map => map.stage === stage)) throw Error('Out of scope stage ' + stage)
  const index = visibleStages.findIndex(map => map.stage === stage && map.modes.includes(SONIC))
  if (index < 0) throw Error('No selectable Sonic stage ' + stage)
  return {...visibleStages[index], index: stage - 1}
}

async function enterAct(session: Session, act: number) {
  const {page} = session
  const {index} = stageChoice(act)
  await within(session, 'enter act', Date.now() + ACTION_LIMIT_MS, () => page.locator('.mm-page-title [data-index="1"]').click())
  await within(session, 'enter act', Date.now() + ACTION_LIMIT_MS, () => page.locator('.mm-page-acts [data-index="' + index + '"]').click())
  await within(session, 'enter act', Date.now() + ACTION_LIMIT_MS, () => page.locator('.mm-page-characters [data-index="' + SONIC + '"]').click())
  return within<number | null>(session, 'enter act', Date.now() + ACTION_LIMIT_MS, () => page.evaluate(() => (window as any).webLoad.lastPickMs))
}

// sandopolis act 1 falls into the sand and waits for a real jump edge before releasing control
export async function playable(session: Session, stage: number, timeoutMs = MILESTONE_LIMIT_MS) {
  const {id, zone, act} = stageChoice(stage)
  const target = {zone, act, character: SONIC, ticks: PLAYABLE_TICKS}
  if (id !== 'sandopolis' || act !== 1) return reach(session, 'playable', target, timeoutMs)
  // keep a little of the limit back, so letting go of the key after a timeout still ends inside it
  const end = Date.now() + timeoutMs, deadline = end - Math.min(RELEASE_LIMIT_MS, timeoutMs / 4)
  const release = (until: number) => within(session, 'playable', until, () => session.page.keyboard.up(SANDOPOLIS_JUMP_KEY))
  const crash = watchCrash(session.crashed)
  let jumpDown = false, keyDirty = false
  try {
    for (;;) {
      if (crash.settled) throw crash.error
      if (Date.now() >= deadline) throw Error('Timed out waiting for "playable"')
      const decision = await reachSandopolis(session, {...target, jumpDown}, deadline)
      if (decision.action === 'playable') {
        keyDirty = false
        if (crash.settled) throw crash.error
        return decision.at
      }
      if (decision.action === 'press') {
        // the press can land even when its reply never comes, so it counts as down from here
        await within(session, 'playable', deadline, () => {
          jumpDown = true
          keyDirty = true
          return session.page.keyboard.down(SANDOPOLIS_JUMP_KEY)
        })
      } else {
        const retrying = !jumpDown
        await release(deadline)
        jumpDown = false
        if (retrying && Date.now() < deadline) await pauseUntil(session, 'playable', deadline, 1)
      }
    }
  } finally {
    if (keyDirty) await releaseKey(session, 'playable', SANDOPOLIS_JUMP_KEY, Math.min(end, Date.now() + RELEASE_LIMIT_MS))
  }
}

export async function walkLoad(session: Session, side: Side, act: number, milestones: Milestones) {
  if (act === LAUNCH_BASE_EXIT) throw Error('Launch Base is only available for exit timing')
  await openTitle(session, side, milestones)
  milestones.lastPickMs = await enterAct(session, act)
  milestones.playableMs = await playable(session, act)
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

function classifyTransfer(statuses: number[], transferBytes: number | null, expectedBytes: number): Transfer {
  // cached responses can still report 200, so prefer the same-origin resource timing entry
  if (transferBytes !== null) {
    if (transferBytes === 0) return 'no-request'
    return transferBytes >= expectedBytes ? 'full' : 'revalidated'
  }
  if (statuses.includes(304)) return 'revalidated'
  if (statuses.includes(200)) return 'full'
  return 'no-request'
}

async function measureLoad(
  session: Session, side: Side, act: number, cache: CacheKind, options: Options,
  sampler: Awaited<ReturnType<typeof startSampler>>,
) {
  const loadStart = loadavg()[0]
  const vramBefore = options.headed ? queryNvidiaSmi()?.vramUsedBytes ?? null : null
  const milestones = noMilestones(), failures: string[] = []
  session.startFocus()
  sampler.start(session.pid, options.headed)
  const stopHeap = watchHeap(session.cdp)
  await walkLoad(session, side, act, milestones).catch(error => failures.push(reason(error)))
  const heap = stopHeap(), processes = await sampler.stop()
  let lateTimer: NodeJS.Timeout | undefined
  const late = new Promise<null>(done => { lateTimer = setTimeout(done, 10_000, null).unref() })
  let page: Json | null = null, renderer: {name: string, visible: boolean} | null = null
  try {
    page = await Promise.race([session.page.evaluate(collectPage).catch(() => null), late])
    session.stopFocus()
    renderer = await Promise.race([session.page.evaluate(readRenderer).catch(() => null), late])
  } finally {
    clearTimeout(lateTimer)
  }
  session.renderer = renderer?.name ?? 'none'
  if (options.headed && !hardwareRenderer(session.renderer)) failures.push('missing hardware renderer on the game canvas')
  // marks outlive a run that stopped early, so read them from the page & not from how far the walk got
  const markAt = (name: string) => page?.marks.find((mark: [string, number]) => mark[0] === name)?.[1] ?? null
  milestones.downloadedMs = markAt(DOWNLOADED_MARK)
  milestones.artReadyMs = markAt(side.artMark)
  for (const [name, at] of Object.entries(milestones)) if (at === null) failures.push('missing milestone: ' + name)
  failures.push(...sessionFailures(session, options.headed))
  const archive = page?.resources.find((entry: Json) => entry.url === side.origin + '/' + side.archive)
  const transfer = classifyTransfer(session.archiveStatuses, archive?.transferBytes ?? null, side.archiveBytes)
  if (cache === 'cold') {
    if (!archive || archive.transferBytes < side.archiveBytes) failures.push('the archive was not downloaded in full')
  } else if (!archive || Math.max(archive.bodyBytes ?? 0, archive.transferBytes ?? 0) < side.archiveBytes) {
    failures.push('the archive was not loaded in full')
  }
  if (!heap.landed || !page?.heap.length || !processes.length) failures.push('no memory samples')
  const usable = milestones.titleUsableMs ?? Infinity, tasks: number[][] = page?.tasks ?? []
  const {lastPickMs, playableMs} = milestones
  return {
    side: side.label, cache, transfer, act, rendering: options.headed ? 'hardware' : 'software', renderer: session.renderer, failures,
    loadAverage: {start: round(loadStart), end: round(loadavg()[0])}, artMark: side.artMark,
    ...milestones, pickToPlayableMs: playableMs === null || lastPickMs === null ? null : playableMs - lastPickMs,
    archiveBytes: archive?.transferBytes ?? null,
    archiveBodyBytes: archive?.bodyBytes ?? null,
    totalBytes: page ? page.resources.reduce((sum: number, entry: Json) => sum + entry.transferBytes, 0) : null,
    blocks: {beforeTitle: blocks(tasks.filter(([start]) => start < usable)), afterTitle: blocks(tasks.filter(([start]) => start >= usable))},
    memory: {...peakMemory(processes, heap, page?.heap ?? []), vramBefore, vramPeak: peak(processes.flatMap(s => s.vramBytes ?? []))},
    raw: {page, heap, processes, focus: session.focus},
  }
}

async function loadRun(
  side: Side, options: Options, sampler: Awaited<ReturnType<typeof startSampler>>,
  onDone: (result: LoadRun) => Promise<void>,
) {
  const act = options.acts[0]
  const session = await openSession(options, side)
  try {
    await onDone(await measureLoad(session, side, act, 'cold', options, sampler))
    for (let i = 0; i < options.warmRuns; i++) {
      // open the next tab before closing the old one so closing the sole tab never closes the browser window
      const previous = session.page
      const next = await attachPage(session.context, options, side)
      await previous.close().catch(() => {})
      Object.assign(session, next)
      await onDone(await measureLoad(session, side, act, 'warm', options, sampler))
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
async function takeFrames(session: Session, seconds: number, warmupMs = 0): Promise<Json> {
  return within(
    session, 'frames', Date.now() + seconds * 1000 + warmupMs + 30_000,
    () => session.page.evaluate(sampleFrames, {ms: seconds * 1000, warmupMs}),
    'The page stopped getting frames.',
  )
}

export async function setResolution(session: Session, resolution: number) {
  const {page} = session
  await within(session, 'resolution', Date.now() + ACTION_LIMIT_MS, () => page.locator('.mm-page-title [data-index="3"]').click())
  const value = page.locator('button.op-value[aria-label^="Resolution "]')
  const wanted = 'Resolution ' + (resolution === 2160 ? '4K' : resolution + 'p')
  for (let i = 0; i < 5 && await within(session, 'resolution', Date.now() + ACTION_LIMIT_MS, () => value.getAttribute('aria-label')) !== wanted; i++) {
    await within(session, 'resolution', Date.now() + ACTION_LIMIT_MS, () => page.locator('button.op-label:text-is("Resolution")').click())
  }
  if (await within(session, 'resolution', Date.now() + ACTION_LIMIT_MS, () => value.getAttribute('aria-label')) !== wanted) {
    throw Error('The options menu has no ' + wanted + '.')
  }
  const end = Date.now() + ACTION_LIMIT_MS, deadline = end - RELEASE_LIMIT_MS
  let pressed = false
  try {
    await within(session, 'resolution', deadline, () => {
      pressed = true
      return page.keyboard.press('Escape', {delay: 70})
    })
  } catch (error) {
    if (pressed) await releaseKey(session, 'resolution', 'Escape', Math.min(end, Date.now() + RELEASE_LIMIT_MS))
    throw error
  }
  await within(session, 'resolution', Date.now() + ACTION_LIMIT_MS, () => page.locator('.mm-page-title').waitFor())
}

// seed the tape's last boss phase, leaving the ending, carry, art wait & destination clock to the game
async function followExit({seed, zone, act, character}: {seed: Record<string, number>, zone: number, act: number, character: number}) {
  const w = window as any, runtime = w.webLoad.vm.runtime
  const stage = runtime.getTargetForStage()
  const field = (name: string) => stage.lookupVariableByNameAndType(name, '')
  const before = w.webLoadScene()
  if (!before?.live || before.zone !== zone || before.act !== act || before.character !== character)
    throw Error('Left Launch Base before exit setup')
  for (const [name, value] of Object.entries(seed)) {
    const variable = field(name)
    if (!variable || (name.startsWith('s3k_zone_') && name !== 's3k_zone_emerald') ||
        ['mode', 's3k_act', 's3k_character', 'hfr_frame', 'hfr_tick'].includes(name)) throw Error('Invalid exit seed field ' + name)
    variable.value = value
    const current = field('hfr_cur_' + name)
    if (current && Number(field('hfr_swapped').value)) current.value = value
  }
  const finish = w.observeSimulation(runtime, 'play', null)
  const deadline = performance.now() + 90_000
  while (Number(field('s3k_zone_index').value) === zone && performance.now() < deadline) {
    await new Promise(resolve => requestAnimationFrame(resolve))
  }
  const observation = await finish()
  return {before, after: w.webLoadScene(), handoffs: observation.handoffs as Handoff[],
    invalid: observation.invalid, hidden: observation.hidden,
    score: Number(field('score').value), emeralds: Number(field('s3k_emeralds').value)}
}

async function sampleExit(session: Session, options: Options) {
  const {page} = session, loadStart = loadavg()[0]
  const source = stageChoice(LAUNCH_BASE_EXIT), destination = stageChoice(MUSHROOM_HILL_ENTRY)
  const seed = exitTape.inputs.find(event => event.tick === 81)?.set
  if (!seed) throw Error('Missing Launch Base ending setup')
  await enterAct(session, source.stage)
  await playable(session, source.stage)
  const renderer = await within<ReturnType<typeof readRenderer>>(session, 'renderer', Date.now() + ACTION_LIMIT_MS, () => page.evaluate(readRenderer))
  const exit: Awaited<ReturnType<typeof followExit>> = await within(
    session, 'exit', Date.now() + 110_000,
    () => page.evaluate(followExit, {seed, zone: source.zone, act: source.act, character: SONIC}),
    'Launch Base exit timed out',
  )
  const final = await within<ReturnType<typeof readRenderer>>(session, 'renderer', Date.now() + ACTION_LIMIT_MS, () => page.evaluate(readRenderer))
  const {before, after, handoffs} = exit, change = handoffs[0]
  const expected = exitTape.expect['2900']
  const failures: string[] = []
  if (exit.hidden || !renderer.visible || !final.visible) failures.push('lost page focus or visibility')
  if (options.headed && (!hardwareRenderer(renderer.name) || renderer.name !== final.name))
    failures.push('game renderer missing, changed or software')
  if (!after.live || after.zone !== destination.zone || after.act !== destination.act || after.character !== SONIC ||
      before.canvasHeight !== options.resolution || after.canvasHeight !== options.resolution)
    failures.push('wrong Launch Base exit or Mushroom Hill entry')
  if (exit.invalid || handoffs.length !== 1 || change.fromZone !== source.zone || change.fromMap !== source.act ||
      change.zone !== destination.zone || change.map !== destination.act || change.status !== 'resumed' ||
      change.previousLiveMs === null || change.elapsedMs === null || change.elapsedMs <= 0)
    failures.push('no completed Launch Base to Mushroom Hill handoff')
  if (after.lives !== expected.lives || exit.score !== expected.score || exit.emeralds !== expected.s3k_emeralds)
    failures.push('ending tally or carried progress differs from the exit tape')
  return {act: source.stage, kind: 'handoff' as const, seedTick: 81, failures, renderer: renderer.name,
    loadAverage: {start: round(loadStart), end: round(loadavg()[0])}, ...exit}
}

export async function sampleAct(session: Session, act: number, options: Options, refreshMs: number) {
  if (act === LAUNCH_BASE_EXIT) return sampleExit(session, options)
  const {page} = session
  const loadStart = loadavg()[0]
  const pick = await enterAct(session, act), ready = await playable(session, act)
  if (pick === null || !Number.isFinite(pick) || ready === null || ready < pick) throw Error('Missing stage entry timing')
  const tasks: number[][] = await within(session, 'sample', Date.now() + ACTION_LIMIT_MS, () =>
    page.evaluate(([from, to]: number[]) => {
      const record = (window as any).webLoad
      record.drain()
      return record.tasks.filter(([start]: number[]) => start >= from && start < to)
    }, [pick, ready]))
  const entry = {pickToPlayableMs: ready - pick, blocks: blocks(tasks)}
  const downEnd = Date.now() + ACTION_LIMIT_MS, downDeadline = downEnd - RELEASE_LIMIT_MS
  let rightDown = false, cleanupEnd = downEnd
  try {
    // keydown can deliver before rejecting or timing out, so cleanup starts when the call begins
    await within(session, 'ArrowRight down', downDeadline, () => {
      rightDown = true
      return page.keyboard.down('ArrowRight')
    })
    cleanupEnd = Infinity
    // the switch scene takes control from sonic. keep it outside both uninterrupted timing windows
    if (act === MUSHROOM_HILL_ENTRY) {
      const target = stageChoice(act)
      const resumed = await reach(session, 'mushroomSwitch',
        {zone: target.zone, act: target.act, character: SONIC}, ACTION_LIMIT_MS)
      if (resumed === null || resumed < ready) throw Error('Missing Mushroom Hill switch completion')
    }
    const renderer = await within<ReturnType<typeof readRenderer>>(session, 'renderer', Date.now() + ACTION_LIMIT_MS, () => page.evaluate(readRenderer))
    const sample = await takeFrames(session, options.seconds, WARMUP_MS)
    const {before, after, warmup, observation} = sample
    const final = await within<ReturnType<typeof readRenderer>>(session, 'renderer', Date.now() + ACTION_LIMIT_MS, () => page.evaluate(readRenderer))
    const upEnd = Date.now() + RELEASE_LIMIT_MS, upDeadline = upEnd - Math.min(250, Math.floor(RELEASE_LIMIT_MS / 4))
    cleanupEnd = upEnd
    await within(session, 'ArrowRight up', upDeadline, () => page.keyboard.up('ArrowRight'))
    let rightReleased = await within(session, 'ArrowRight up', upDeadline, () => page.evaluate(readRightKeyDown)) === false
    if (!rightReleased) {
      await releaseKey(session, 'ArrowRight up', 'ArrowRight', upEnd)
      rightDown = false
      const afterRetry = await within(session, 'ArrowRight up', upEnd, () => page.evaluate(readRightKeyDown)).catch(error => {
        if (watchCrash(session.crashed).settled) throw error
        return null
      })
      rightReleased = afterRetry === false
    } else {
      rightDown = false
    }
    const failures: string[] = []
    if (!rightReleased) failures.push('right key was not released in the game')
    const expected = stageChoice(act)
    const progress = simulationProgress(observation, options.seconds * 1000)
    const warmed = simulationProgress(warmup.observation, WARMUP_MS)
    if (!warmed.complete) failures.push('warmup interrupted or incomplete')
    if (!progress.passed) failures.push('incomplete or stalled 60 Hz simulation')
    if (sample.hidden || warmup.hidden || !renderer.visible || !final.visible) failures.push('lost page focus or visibility')
    if (options.headed && (!hardwareRenderer(renderer.name) || renderer.name !== final.name))
      failures.push('game renderer missing, changed or software')
    if (observation.handoffs.length || warmup.observation.handoffs.length) failures.push('map handoff during timing')
    if (observation.resets) failures.push('simulation clock reset during sustained timing')
    if (observation.outside) failures.push('game left live play')
    if (observation.released || warmup.observation.released || !warmup.before.right || !warmup.after.right || !before.right || !after.right)
      failures.push('right key was not held in the game')
    for (const scene of [warmup.before, warmup.after, before, after]) {
      if (scene.zone !== expected.zone || scene.act !== expected.act || scene.character !== SONIC || !scene.live)
        failures.push('left requested stage or character')
      if (scene.canvasHeight !== options.resolution) failures.push('the game drew at ' + scene.canvasHeight + 'p')
    }
    const stats = frameStats(sample, refreshMs)
    const ownIntervalMs = refreshInterval(sample.stamps)
    if (!withinRateTolerance(1000 / ownIntervalMs, 1000 / refreshMs)) failures.push('callback cadence differs from control')
    const missedDraws = Math.max(0, stats.frames - progress.renders)
    const missed = stats.missed + missedDraws
    const missedPercent = 100 * missed / (stats.frames - 1 + stats.missed)
    return {act, kind: 'sustained' as const, failures, entry, renderer: renderer.name, progress, observation,
      warmup: {...frameStats(warmup, refreshMs), progress: warmed, observation: warmup.observation,
        handoffs: warmup.observation.handoffs, before: warmup.before, after: warmup.after,
        stamps: warmup.stamps, calls: warmup.calls},
      handoffs: observation.handoffs, tickResets: observation.resets,
      loadAverage: {start: round(loadStart), end: round(loadavg()[0])}, ...stats, missedDraws, missed, missedPercent,
      ownIntervalMs, ticksPerSecond: 1000 * progress.ticks / progress.spanMs, before, after, stamps: sample.stamps, calls: sample.calls}
  } finally {
    if (rightDown) {
      await releaseKey(session, 'ArrowRight up', 'ArrowRight', Math.min(cleanupEnd, Date.now() + RELEASE_LIMIT_MS))
    }
  }
}

interface FrameShard {
  side: string
  act: number
  trial: number
}

async function framesRun(shard: FrameShard, side: Side, options: Options) {
  const result = {...shard, rendering: options.headed ? 'unverified' : 'software', renderer: '', refreshMs: 0, displayHz: null as number | null,
    focus: [] as boolean[], monitor: null as PhysicalMonitor | null, focusChecks: 0,
    loadAverage: {start: round(loadavg()[0]), end: 0}, control: null as Json | null, acts: [] as Awaited<ReturnType<typeof sampleAct>>[],
    failures: [] as string[]}
  const session = await openSession(options, side).catch(error => { result.failures.push(reason(error)) })
  if (!session) return result
  const sweep = async (monitor?: PhysicalMonitor) => {
    const {stamps, calls, hidden} = await takeFrames(session, options.seconds)
    if (hidden) throw Error('The blank control page was hidden.')
    result.refreshMs = refreshInterval(stamps)
    result.control = {...frameStats({stamps, calls}, result.refreshMs), stamps, calls}
    const hz = 1000 / result.refreshMs
    if (monitor) {
      result.displayHz = monitor.refreshRate
      result.monitor = monitor
      if (!(options.hz ? [options.hz] : REFRESH_RATES).some(rate => withinRateTolerance(monitor.refreshRate, rate)))
        throw Error('Unexpected physical refresh ' + monitor.refreshRate + ' Hz')
      if (!(result.control.spanMs >= options.seconds * 1000 && result.control.spanMs <= options.seconds * 1000 + 100))
        throw Error('Incomplete blank control')
      if (!withinRateTolerance(hz, result.displayHz!)) throw Error('The blank page ran at ' + round(hz) + ' Hz on a ' + result.displayHz + ' Hz display.')
      if (result.control.missedPercent > BAR.medianPercent) throw Error('The blank page missed ' + round(result.control.missedPercent, 2) + '% of its frames, so the machine is not quiet.')
    }
    await openTitle(session, side, noMilestones())
    await setResolution(session, options.resolution)
    const sample = await sampleAct(session, shard.act, options, result.refreshMs)
    result.acts.push(sample)
    result.renderer = sample.renderer
  }
  try {
    if (options.headed) {
      result.focusChecks = (await monitorWindow(session.pid, sweep)).checks
      if (hardwareRenderer(result.renderer)) result.rendering = 'hardware'
    } else await sweep()
  } catch (error) {
    result.failures.push(reason(error))
  } finally {
    session.stopFocus()
    result.failures.push(...sessionFailures(session, options.headed))
    result.focus = session.focus
    result.loadAverage.end = round(loadavg()[0])
    if (options.headed && [result, ...result.acts].some(({loadAverage}) => Math.max(loadAverage.start, loadAverage.end) > BUSY_LOAD))
      result.failures.push('busy machine during frame sweep')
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

const isRecord = (value: unknown): value is Json => typeof value === 'object' && value !== null && !Array.isArray(value)

async function verifyPreviewFile(
  dir: string, realDir: string, path: string, entry: unknown, label: string, key: string,
) {
  if (!isRecord(entry)) throw Error(label + ' is missing receipt metadata for stage preview ' + key)
  const {bytes, sha256} = entry
  if (!Number.isSafeInteger(bytes) || bytes <= 0 || typeof sha256 !== 'string' || !HEX_SHA256.test(sha256)) {
    throw Error(label + ' has invalid receipt metadata for stage preview ' + key)
  }
  const full = join(dir, path)
  let stat
  try {
    stat = await lstat(full)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') throw Error(label + ' is missing stage preview file ' + path)
    throw error
  }
  if (!stat.isFile() || await realpath(full) !== join(realDir, path)) {
    throw Error(label + ' has non-file or linked stage preview ' + path)
  }
  const data = await readFile(full)
  if (data.length !== bytes || createHash('sha256').update(data).digest('hex') !== sha256) {
    throw Error(label + ' has changed stage preview ' + key)
  }
}

async function readStagePreviews(
  dir: string, realDir: string, receipt: Json, fileNames: string[], label: string,
): Promise<number[]> {
  if (receipt.publicAssets !== undefined) {
    if (!isRecord(receipt.publicAssets) || !isRecord(receipt.publicAssets.art)) {
      throw Error(label + ' has invalid publicAssets.art in receipt.')
    }
    const art = receipt.publicAssets.art
    const verified = new Map<number, string>()
    for (const key of Object.keys(art)) {
      if (!key.startsWith('act-')) continue
      const match = STAGE_ART_KEY.exec(key)
      const stage = match ? Number(match[1]) : NaN
      if (!match || !SELECTABLE_STAGES.has(stage)) throw Error(label + ' has invalid stage preview key ' + key)
      const path = art[key]
      if (typeof path !== 'string' || !Object.hasOwn(receipt.files, path)) {
        throw Error(label + ' has missing or unrecorded stage preview path for ' + key)
      }
      const entry = receipt.files[path]
      const sha256 = isRecord(entry) ? entry.sha256 : null
      if (typeof sha256 !== 'string' || !HEX_SHA256.test(sha256) ||
          path !== 'public/art/' + key + '-' + sha256.slice(0, 16) + '.png') {
        throw Error(label + ' has invalid stage preview path for ' + key)
      }
      await verifyPreviewFile(dir, realDir, path, entry, label, key)
      verified.set(stage, path)
    }
    for (const name of fileNames) {
      if (!STAGE_ART_PATH.test(name)) continue
      const match = /^public\/art\/act-([1-9]\d*)-[0-9a-f]{16}\.png$/.exec(name)
      const stage = match ? Number(match[1]) : NaN
      if (!match || verified.get(stage) !== name) {
        throw Error(label + ' has unmapped or legacy stage preview file ' + name)
      }
    }
    // hashed art only comes w/ the full &K campaign, so a missing act means a damaged export whichever acts were asked for
    const missing = [...SK_STAGES].filter(stage => !verified.has(stage))
    if (missing.length) throw Error(label + ' is missing &K stage previews: ' + missing.join(', '))
    return SELECTABLE_SONIC.filter(map => verified.has(map.stage)).map(map => map.stage)
  }

  // explicitly supported old exports without &K kept plain public/art/act-<stage>.png names
  for (const name of fileNames) {
    if (!STAGE_ART_PATH.test(name)) continue
    const match = LEGACY_STAGE_ART_PATH.exec(name)
    const stage = match ? Number(match[1]) : NaN
    if (!match || !SELECTABLE_STAGES.has(stage) || SK_STAGES.has(stage)) {
      throw Error(label + ' requires hashed publicAssets.art stage previews for &K: ' + name)
    }
  }
  const stages: number[] = []
  for (const map of SELECTABLE_SONIC) {
    if (SK_STAGES.has(map.stage)) continue
    const key = 'act-' + map.stage, path = 'public/art/' + key + '.png'
    if (!Object.hasOwn(receipt.files, path)) continue
    await verifyPreviewFile(dir, realDir, path, receipt.files[path], label, key)
    stages.push(map.stage)
  }
  return stages
}

export async function readSide(value: string): Promise<Side> {
  const split = value.indexOf('=')
  if (split < 1) throw Error('--export takes label=DIR, not ' + value)
  const label = value.slice(0, split), dir = resolve(value.slice(split + 1))
  const realDir = await realpath(dir)
  const bytes = await readFile(join(dir, 'receipt.json'))
  const receiptSha256 = createHash('sha256').update(bytes).digest('hex')
  const receipt = JSON.parse(bytes.toString('utf8'))
  if (!isRecord(receipt) || !isRecord(receipt.files)) throw Error(label + ' has an invalid receipt.')
  const archive = receipt.archive
  if (typeof archive !== 'string' || !Object.hasOwn(receipt.files, archive) ||
      !isRecord(receipt.files[archive]) || !Number.isSafeInteger(receipt.files[archive].bytes) ||
      receipt.files[archive].bytes <= 0) {
    throw Error(label + ' has an invalid archive entry in its receipt.')
  }
  const fileNames = Object.keys(receipt.files)
  const scripts = fileNames.filter(name => /^public\/player-\w+\.js$/.test(name))
  const source = (await Promise.all(scripts.map(name => readFile(join(dir, name), 'utf8')))).join('\n')
  const artMark = ART_MARKS.find(mark => source.includes(mark))
  if (!artMark || !source.includes(DOWNLOADED_MARK)) throw Error(label + ' was exported before the player set load marks. Export it again.')
  const stages = await readStagePreviews(dir, realDir, receipt, fileNames, label)
  if (!stages.length) throw Error(label + ' has no selectable stage art in its receipt.')
  return {label, dir, receiptSha256, archive, archiveBytes: receipt.files[archive].bytes, stages, artMark, origin: ''}
}

function numberFlag(name: string, value: string, allowed: (n: number) => boolean) {
  const n = Number(value)
  if (!Number.isInteger(n) || !allowed(n)) throw Error('--' + name + ' cannot be ' + value)
  return n
}

export async function readOptions(args = process.argv.slice(2)): Promise<Options | null> {
  const {values} = parseArgs({args, options: {
    export: {type: 'string', multiple: true}, out: {type: 'string'}, runs: {type: 'string', default: '5'},
    'warm-runs': {type: 'string', default: '0'},
    headed: {type: 'boolean', default: false}, 'cpu-slowdown': {type: 'string', default: '1'}, frames: {type: 'boolean', default: false},
    hz: {type: 'string'}, acts: {type: 'string', default: 'all'}, seconds: {type: 'string', default: '60'}, resolution: {type: 'string', default: '720'},
    help: {type: 'boolean', default: false},
  }})
  if (values.help) {
    console.log(USAGE)
    return null
  }
  if (!values.out || !values.export || values.export.length > 2) throw Error('Give --out DIR and one or two --export label=DIR.')
  if (values.frames && !values.headed && !SOFTWARE_FRAMES) throw Error('--frames needs --headed. Software rendering says nothing about missed frames.')
  const warmRuns = numberFlag('warm-runs', values['warm-runs'], n => n >= 0)
  if (values.frames && warmRuns > 0) throw Error('--warm-runs is only for load runs, not --frames.')
  const sides = await Promise.all(values.export.map(readSide))
  if (new Set(sides.map(side => side.label)).size < sides.length) throw Error('Each --export needs its own label.')
  const selectable = skStages.filter(map => map.modes.includes(SONIC)).map(map => map.stage)
  const all = values.frames ? [LAUNCH_BASE_EXIT, ...selectable] : selectable
  const acts = values.acts === 'all' ? all
    : values.acts.split(',').map(act => numberFlag('acts', act, n => selectable.includes(n) || values.frames && n === LAUNCH_BASE_EXIT))
  if (!acts.length || new Set(acts).size !== acts.length) throw Error('Expected distinct selectable stages.')
  for (const side of sides) {
    const required = new Set(acts)
    if (required.has(LAUNCH_BASE_EXIT)) required.add(MUSHROOM_HILL_ENTRY)
    const missing = [...required].filter(stage => !side.stages.includes(stage))
    if (missing.length) throw Error(side.label + ' is missing requested stage previews: ' + missing.join(', '))
  }
  if (values.hz && !values.frames) throw Error('--hz requires --frames')
  return {
    hz: values.hz === undefined ? null : numberFlag('hz', values.hz, n => REFRESH_RATES.includes(n)),
    sides, acts, warmRuns, out: resolve(values.out), headed: values.headed, frames: values.frames,
    runs: numberFlag('runs', values.runs, n => n > 0), seconds: numberFlag('seconds', values.seconds, n => n > 0),
    cpuSlowdown: numberFlag('cpu-slowdown', values['cpu-slowdown'], n => n > 0),
    resolution: numberFlag('resolution', values.resolution, n => [720, 1080, 1440, 2160].includes(n)),
  }
}

type LoadRun = Awaited<ReturnType<typeof measureLoad>>
type FramesRun = Awaited<ReturnType<typeof framesRun>>

const seconds = (ms: number) => (ms / 1000).toFixed(2) + ' s'
const mib = (bytes: number) => Math.round(bytes / 1048576) + ' MiB'
const LOAD_ROWS: [string, (r: LoadRun) => number | null, (value: number) => string][] = [
  ['title usable', r => r.titleUsableMs, seconds],
  ['last pick to playable', r => r.pickToPlayableMs, seconds],
  ['playable', r => r.playableMs, seconds],
  // a player that frees zones marks this w/ only the picked one & the next in, an older one w/ every zone in
  ['background art ready', r => r.artReadyMs, seconds],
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

function loadTable({sides, warmRuns}: Options, runs: LoadRun[]) {
  const caches: CacheKind[] = warmRuns > 0 ? ['cold', 'warm'] : ['cold']
  const groups = sides.flatMap(side => caches.map(cache => ({
    label: warmRuns > 0 ? side.label + ' ' + cache : side.label,
    all: runs.filter(r => r.side === side.label && r.cache === cache),
  })))
  const passed = groups.map(group => group.all.filter(r => !r.failures.length))
  const head = ['median (lowest to highest)', ...groups.map((group, i) => group.label + ', ' + passed[i].length + ' of ' + group.all.length + ' runs passed')]
  return table([head, ...LOAD_ROWS.map(([label, pick, format]) => [label, ...passed.map(groupRuns => {
    const values = groupRuns.map(pick).filter(value => value !== null)
    return values.length ? spread(values, format) : '-'
  })])])
}

function sameDisplay(runs: FramesRun[]) {
  const first = runs[0], monitor = first?.monitor
  return !!monitor?.edidSha256 && !!monitor.connector && Number.isInteger(monitor.monitor) &&
    runs.every(run => run.renderer === first.renderer && run.displayHz === first.displayHz &&
      run.monitor?.edidSha256 === monitor.edidSha256 && run.monitor.connector === monitor.connector &&
      run.monitor.monitor === monitor.monitor)
}

// an act passes only when every run sampled it cleanly & stayed inside the bar
function judgeAct(act: number, sideRuns: FramesRun[], options: Options) {
  const runs = sideRuns.filter(run => run.act === act)
  const clean = runs.flatMap(run => run.failures.length ? [] : run.acts.filter(sample =>
    sample.act === act && !sample.failures.length))
  const physical = runs.length === options.runs && options.runs >= 5 && options.seconds >= 60 && options.cpuSlowdown === 1 &&
    runs.every((run, index) => run.trial === index + 1) && sameDisplay(runs) &&
    runs.every(run => run.rendering === 'hardware' && run.monitor && run.control && run.focus.length && run.focus.every(Boolean) &&
      run.acts.length === 1 && run.acts[0].act === act && run.acts[0].renderer === run.renderer &&
      run.control.spanMs >= options.seconds * 1000 && run.control.spanMs <= options.seconds * 1000 + 100 &&
      run.displayHz === run.monitor.refreshRate &&
      (options.hz ? [options.hz] : REFRESH_RATES).some(rate => withinRateTolerance(run.monitor!.refreshRate, rate)) &&
      physicalEvidenceValid({monitor: run.monitor, focusChecks: run.focusChecks, controlMs: run.control.spanMs,
        controlHz: 1000 / run.refreshMs, controlMissedPercent: run.control.missedPercent, renderer: run.renderer,
        visible: run.focus.every(Boolean)}))
  const software = runs[0]?.rendering === 'software'
  if (act === LAUNCH_BASE_EXIT) {
    const samples = clean.filter(sample => sample.kind === 'handoff').filter(sample =>
      sample.handoffs.length === 1 && sample.handoffs[0].status === 'resumed' &&
      Number.isFinite(sample.handoffs[0].elapsedMs) && sample.handoffs[0].elapsedMs! > 0)
    const elapsed = samples.map(sample => sample.handoffs[0].elapsedMs!)
    return {kind: 'handoff' as const, samples, elapsed, verdict: software ? 'software, not judged' :
      physical && samples.length === runs.length ? 'pass' : 'incomplete'}
  }
  const samples = clean.filter(sample => sample.kind === 'sustained').filter(sample =>
    sample.progress.passed && sample.progress.complete && sample.warmup.progress.complete &&
    sample.progress.durationMs >= options.seconds * 1000 - 1 && sample.progress.durationMs <= options.seconds * 1000 + 100 &&
    Number.isFinite(sample.progress.longestGapMs) && sample.progress.longestGapMs >= 0 && sample.progress.longestGapMs <= 100 &&
    Number.isFinite(sample.missedPercent) && sample.missedPercent >= 0)
  const missed = samples.map(sample => sample.missedPercent)
  const inside = samples.length === runs.length && median(missed) <= BAR.medianPercent && Math.max(...missed) <= BAR.worstPercent
  return {kind: 'sustained' as const, samples, missed, verdict: software ? 'software, not judged' : !physical || samples.length < runs.length ? 'incomplete' : inside ? 'pass' : 'over the bar'}
}

function framesTable(options: Options, runs: FramesRun[]) {
  const {sides, acts} = options
  const rows = [['side', 'act', 'runs', 'refresh', 'missed, median', 'missed, worst', 'longest frame', 'over 25 ms', 'ticks/s', 'result']]
  for (const {label} of sides) for (const act of acts) {
    const own = runs.filter(r => r.side === label), result = judgeAct(act, own, options)
    if (result.kind === 'handoff') {
      const timing = result.elapsed.length ? spread(result.elapsed, ms => round(ms) + ' ms') : '-'
      rows.push([label, '12 -> 13', result.samples.length + ' of ' + options.runs, '-', '-', '-', '-', '-', '-',
        result.verdict + '  handoff ' + timing])
      continue
    }
    const {samples, missed, verdict} = result
    const count = samples.length + ' of ' + options.runs
    if (!samples.length) {rows.push([label, String(act), count, '-', '-', '-', '-', '-', '-', verdict]); continue}
    const slowest = samples.reduce((a, b) => a.longestMs > b.longestMs ? a : b)
    rows.push([label, String(act), count, round(1000 / median(own.filter(r => r.act === act && r.refreshMs).map(r => r.refreshMs)), 1) + ' Hz',
      median(missed).toFixed(2) + '%', Math.max(...missed).toFixed(2) + '%',
      slowest.longestMs.toFixed(1) + ' ms at ' + (slowest.longestAtMs / 1000).toFixed(1) + ' s',
      String(samples.reduce((sum, sample) => sum + sample.over25Ms, 0)), median(samples.map(s => s.ticksPerSecond)).toFixed(1), verdict])
  }
  return table(rows)
}

function reportRun(kind: string, i: number, total: number, result: LoadRun | FramesRun) {
  const failures = [...result.failures, ...('acts' in result ? result.acts.flatMap(sample => sample.failures.map(text => 'act ' + sample.act + ': ' + text)) : [])]
  const {start, end} = result.loadAverage
  const tag = 'cache' in result ? kind + ' ' + result.cache + ' (' + result.transfer + ')' : kind
  console.log(tag + ' run ' + (i + 1) + '/' + total + '  ' + result.side + '  ' + result.rendering + '  load average ' + start + ' to ' + end +
    (Math.max(start, end) > BUSY_LOAD ? '  WARNING: busy machine, timings are not usable' : ''))
  if ('memory' in result) {
    const {cdpHeapSamples, cdpHeapSamplesDue, cdpHeapLongestWaitMs, pageHeapSamples, processSamples, processLongestGapMs} = result.memory
    console.log('  heap samples ' + cdpHeapSamples + ' of ' + cdpHeapSamplesDue + ' due, longest wait ' + seconds(cdpHeapLongestWaitMs ?? 0) +
      ', in page ' + pageHeapSamples + '. process samples ' + processSamples + ', longest gap ' + seconds(processLongestGapMs ?? 0))
  }
  for (const failure of failures) console.log('  FAILED  ' + failure)
  return failures.length === 0
}

// ab ba ab ba keeps slow drift on the machine from favoring one export
function trialOrder(options: Options) {
  return Array.from({length: options.runs}, (_, i) => i % 2 ? options.sides.toReversed() : options.sides)
}

function frameShards(options: Options): FrameShard[] {
  return trialOrder(options).flatMap((sides, i) => options.acts.flatMap(act =>
    sides.map(side => ({act, trial: i + 1, side: side.label}))))
}

// each allocation owns one control and one sample. never count a retry or mix exports between allocations
async function frameSweep(options: Options, servers: ChildProcess[]) {
  const shards = frameShards(options)
  const dir = join(options.out, 'frame-shards')
  await mkdir(dir, {recursive: true})
  const hash = createHash('sha256').update(JSON.stringify({options, node: process.version, skStages, exitTape}))
  for (const name of ['web-load.ts', 'capacity-rates.ts', 'capacity-hfr.ts']) {
    hash.update(await readFile(new URL(name, import.meta.url)))
  }
  const sweep = hash.digest('hex')
  const runs: FramesRun[] = []
  let started = new Date().toISOString()
  for (const [index, shard] of shards.entries()) {
    const path = join(dir, (index + 1) + '.json')
    const saved = await readFile(path, 'utf8').catch(error => {
      if (error.code !== 'ENOENT') throw error
      return null
    })
    if (saved !== null) {
      const entry = JSON.parse(saved)
      const {side, act, trial} = entry.run
      if (entry.sweep !== sweep || !isDeepStrictEqual({side, act, trial}, shard) || (index && entry.started !== started))
        throw Error('Mismatched frame shard ' + path + '. Use a fresh --out directory.')
      if (!index) started = entry.started
      runs.push(entry.run)
      continue
    }
    const side = {...options.sides.find(candidate => candidate.label === shard.side)!}
    await startExport(side, servers)
    const run = await framesRun(shard, side, options)
    await writeFile(path, JSON.stringify({sweep, started, run}), {flag: 'wx'})
    runs.push(run)
    reportRun('frames act ' + shard.act, index, shards.length, run)
    if (runs.length < shards.length) {
      console.log('Incomplete sweep. Repeat the same command for the next shard. Saved ' + path)
      process.exitCode = 3
      return
    }
  }
  const verdicts = options.sides.flatMap(({label}) => options.acts.map(act => ({
    side: label, act, verdict: judgeAct(act, runs.filter(run => run.side === label), options).verdict,
  })))
  // individual acts stand on their own, but the sweep compares all acts & exports on one display
  const allPassed = verdicts.every(item => item.verdict === 'pass')
  const passed = allPassed && sameDisplay(runs)
  const file = join(options.out, 'frames-' + started.replace(/[:.]/g, '-') + '.json')
  await writeFile(file, JSON.stringify({kind: 'frames', started, argv: process.argv.slice(2), node: process.version,
    options, sweep, runs, verdicts, passed}), {flag: 'wx'})
  console.log(framesTable(options, runs))
  if (allPassed && !passed) console.error('Incomparable sweep: renderer, refresh rate or physical monitor changed.')
  console.log('\nreport ' + file)
  process.exitCode = passed ? 0 : 1
}

async function main() {
  const options = await readOptions()
  if (!options) return
  await mkdir(options.out, {recursive: true})
  const servers: ChildProcess[] = []
  const stopServers = () => servers.forEach(server => server.kill())
  process.on('exit', stopServers)
  // playwright answers this by closing one browser, & the next run would open another
  process.once('SIGTERM', () => process.exit(143))
  if (options.frames) return frameSweep(options, servers).finally(stopServers)
  const started = new Date().toISOString(), file = join(options.out, 'load-' + started.replace(/[:.]/g, '-') + '.json')
  const results: LoadRun[] = []
  const sampler = await startSampler()
  const order = trialOrder(options).flat()
  const total = order.length * (1 + options.warmRuns)
  let clean = true
  const record = async (result: LoadRun) => {
    const index = results.length
    results.push(result)
    clean = reportRun('load', index, total, result) && clean
    await writeFile(file, JSON.stringify({kind: 'load', started, argv: process.argv.slice(2), node: process.version, options, runs: results}))
  }
  try {
    for (const side of options.sides) await startExport(side, servers)
    for (const side of order) await loadRun(side, options, sampler, record)
  } finally {
    stopServers()
    await sampler.close()
  }
  console.log('\n' + (options.headed ? 'visible window, ' + results[0].renderer : 'SOFTWARE rendering, never compare these with a visible window') +
    (options.cpuSlowdown > 1 ? ', cpu slowed ' + options.cpuSlowdown + 'x' : ''))
  console.log(loadTable(options, results))
  console.log('\nreport ' + file)
  process.exitCode = clean ? 0 : 1
}

const isMain = Boolean(
  process.argv[1] && existsSync(process.argv[1]) &&
  realpathSync(resolve(process.argv[1])) === realpathSync(fileURLToPath(import.meta.url)),
)

if (!isMainThread) serveMemorySamples()
else if (isMain) await main()
