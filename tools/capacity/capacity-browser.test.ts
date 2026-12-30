// tools/capacity/capacity-browser.test.ts
// verify capacity trial pairing guards across synthetic, paced and physical display reports

import assert from 'node:assert/strict'
import test from 'node:test'
import {pairTrials} from './capacity-comparison.ts'
import {acquireBoundedResource, finalizeBenchmarkCleanup, openHarnessPage} from './capacity-hfr.ts'
import {
  computeDisplayProbeMetrics,
  createCapacityDisplay,
  navigateVmScene,
  simulationProgress,
  withinRateTolerance,
} from './capacity-rates.ts'
import type {
  ArchiveBudgetReport,
  CapacityReport,
  DisplayEnvironment,
  HfrReport,
  HfrSceneConfig,
  LoadPhaseReport,
  ProcessMemorySnapshot,
  RateRunReport,
} from './capacity-types.ts'

const SAMPLE_SHA = 'a'.repeat(64)

function emptyMemory(): ProcessMemorySnapshot {
  const byType = {browser: 0, renderer: 0, 'gpu-process': 0, other: 0}
  return {rssBytes: 0, footprintBytes: 0, rssByType: {...byType}, footprintByType: {...byType}, processCount: 1, rssFallbackCount: 0}
}

function makeLoadPhase(kind: 'cold' | 'warm'): LoadPhaseReport {
  return {
    kind, runIndex: 1, httpCacheHit: kind === 'warm', transfer: kind === 'warm' ? 'no-request' : 'full',
    transferredBytes: kind === 'warm' ? 0 : 1024, loadMs: 100, fetchMs: 10, unzipParseMs: 20, deserializeMs: 50,
    installMs: 20, compileAllMs: 15, compileFunctions: 10, compileErrors: 0, largestFunctionChars: 512,
    largestFunctionName: 'step', resolution1Encodes: 0, resolution1EncodeMs: 0, pcmBytes: 0, soundPlayers: 0,
    sampleRate: 48_000, encodedResidentBytes: 0, jsHeapBeforeBytes: 1000, jsHeapAfterBytes: 2000,
    jsHeapDeltaBytes: 1000, jsHeapTotalAfterBytes: 4000, processMemoryBefore: emptyMemory(),
    processMemoryAfter: emptyMemory(), processRssDeltaBytes: 0, processFootprintDeltaBytes: 0, gpuBefore: null, gpuAfter: null,
  }
}

function makeRate(overrides: Partial<RateRunReport> = {}): RateRunReport {
  const targetHz = overrides.targetHz ?? 50
  const effectiveHz = overrides.effectiveHz ?? targetHz
  const achievedFps = overrides.achievedFps ?? effectiveHz
  const stats = {samples: 25, meanMs: 20, p50Ms: 20, p95Ms: 20.5, p99Ms: 21, minMs: 19.5, maxMs: 21}
  return {
    targetHz, effectiveHz,
    rateMatched: overrides.rateMatched ?? (withinRateTolerance(effectiveHz, targetHz) && withinRateTolerance(achievedFps, targetHz)),
    startState: {scene: 'play', mode: 'play', zoneIndex: 1, act: 2, unlocked: true, resetBeforeRate: true, player_x: 6304, stage_ticks: 1},
    tickField: 'hfr_tick', cssWidth: 640, cssHeight: 360, viewportWidth: 1280, viewportHeight: 720, sampleMs: 600,
    budgetMs: Math.round((1000 / targetHz) * 1000) / 1000, schedulingMode: 'synthetic-interval', displayMode: 'synthetic',
    resolution: 720, backingWidth: 1280, backingHeight: 720, warmupMs: 250, durationMs: 600, frames: 30, achievedFps,
    frameIntervalMs: stats, stepDurationMs: {...stats, meanMs: 2, p50Ms: 2, p95Ms: 2.5, p99Ms: 3, minMs: 1.5, maxMs: 3},
    overBudgetSteps: 0, overBudgetShare: 0, droppedIntervals: 0, simTicks: 36, simTicksPerSec: 60, maxCatchupTicks: 1,
    jsHeapUsedBytes: 2000, jsHeapTotalBytes: 4000, processMemory: emptyMemory(), gpu: null, ...overrides,
  }
}

function makeHfrReport(overrides: {
  sha256?: string
  settings?: Record<string, unknown>
  scene?: Partial<HfrSceneConfig>
  display?: Partial<DisplayEnvironment>
  rates?: RateRunReport[]
} = {}): HfrReport {
  return {
    archivePath: 'fixture.sb3', sha256: overrides.sha256 ?? SAMPLE_SHA,
    settings: overrides.settings ?? {width: 640, height: 360, framerate: 0, hq: true},
    scene: {scene: 'play', zoneIndex: 1, act: 2, character: 0, holdKey: 'ArrowRight', resolution: 720, packagedRuntime: true, ...overrides.scene},
    display: {
      mode: 'synthetic', headless: true, backend: 'gl-egl', glRenderer: 'fixture-gl', hardwareGpu: true,
      measuredDisplayHz: 60, displayProbeSamples: 40, displayProbeP50Ms: 16.67, displayProbeP95Ms: 16.8,
      screenWidth: 1280, screenHeight: 720, devicePixelRatio: 1, displayEnv: null, notes: [], ...overrides.display,
    },
    footprintMethod: 'fixture', gpuProbe: {available: false, source: null, name: null, vramTotalBytes: null, note: 'disabled'},
    coldLoad: makeLoadPhase('cold'), warmLoads: [], warmLoadMedianMs: null,
    rates: overrides.rates ?? [makeRate({targetHz: 50})], caveats: [],
  }
}

function wrapHfrReport(label: string, hfr: HfrReport, archiveSha256?: string): CapacityReport {
  return {
    schemaVersion: 1, generatedAt: '2026-01-01T00:00:00.000Z', label, zoneCount: null,
    isolatedInputs: {isolatedRoot: null, workspaceDir: null, archivePath: hfr.archivePath, receiptsDir: null},
    workspace: null, archive: archiveSha256 ? ({sha256: archiveSha256} as ArchiveBudgetReport) : null, hfr,
    summary: {overBudgetMetrics: [], warnBudgetMetrics: [], displayMode: hfr.display.mode},
  }
}

function physicalReport(targetHz: number, displayHz: number, paced = false) {
  const renderer = 'NVIDIA GeForce RTX 3090'
  const effectiveHz = paced ? targetHz : displayHz
  const rate = makeRate({
    targetHz, effectiveHz, achievedFps: effectiveHz, schedulingMode: paced ? 'display-raf-paced' : 'display-raf',
    displayMode: 'physical-display', sampleMs: 2000, durationMs: 2000, frames: effectiveHz * 2,
    tickResets: 0, simTicks: 120, handoffs: [],
    progress: {passed: true, complete: true, renders: effectiveHz * 2, durationMs: 2000, spanMs: 1992,
      ticks: 120, longestGapMs: 20, worstWindowError: 0, windows: [{spanMs: 1992, ticks: 120}]},
    physical: {
      renderer, visible: true, focusChecks: 5, controlHz: displayHz, controlMs: 3000, controlMissedPercent: 0,
      monitor: {pid: 10, window: '0xabc', monitor: 0, name: 'DP-1', connector: 'card0-DP-1', driver: 'nvidia',
        edidSha256: SAMPLE_SHA, width: 1920, height: 1080, refreshRate: displayHz},
    },
  })
  return wrapHfrReport('physical', makeHfrReport({
    display: {mode: 'physical-display', headless: false, glRenderer: renderer, measuredDisplayHz: displayHz},
    rates: [rate],
  }))
}

test('pairTrials accepts compatible synthetic, paced and native display trials', () => {
  const base = wrapHfrReport('base', makeHfrReport())
  const same = wrapHfrReport('target', makeHfrReport({rates: [makeRate({targetHz: 50, achievedFps: 50.5})]}))
  const matched = pairTrials(base, same)
  assert.equal(matched.compareLoads, true)
  assert.deepEqual(matched.excludedTrials, [])
  assert.equal(matched.pairs.length, 1)

  assert.equal(pairTrials(physicalReport(120, 240, true), physicalReport(120, 239, true)).pairs.length, 1)
  assert.equal(pairTrials(physicalReport(144, 144), physicalReport(144, 143.5)).pairs.length, 1)
})

test('pairTrials rejects missing control or progress evidence after a JSON round trip', () => {
  const base = physicalReport(144, 144)
  for (const field of ['controlMissedPercent', 'longestGapMs']) {
    const missing = JSON.parse(JSON.stringify(base, (key, value) => key === field ? null : value))
    const result = pairTrials(base, missing)
    assert.deepEqual(result.excludedTrials, ['144 Hz, incomplete physical trial'])
    assert.equal(result.pairs.length, 0)
  }
})

test('15 Hz draws count the first advancing tick without hiding a stalled start', () => {
  const draws = Array.from({length: 15}, (_, i) => (i + 1) * 1000 / 15)
  const sample = {started: 0, end: 1000, initialTick: 0, draws, ticks: draws.map((_, i) => 4 * (i + 1)),
    invalid: false, outside: 0, released: 0, resets: 0, handoffs: [], hidden: false}
  const progress = simulationProgress(sample, 1000)
  assert.equal(progress.passed, true)
  assert.ok(progress.longestGapMs < 67)
  const stalled = simulationProgress({...sample, initialTick: 4}, 1000)
  assert.ok(stalled.longestGapMs > 100)
  assert.equal(stalled.passed, false)
})

test('pairTrials rejects incompatible digests, scenes, states, schedules and missed rates', () => {
  const base = wrapHfrReport('base', makeHfrReport())
  const paced240 = physicalReport(120, 240, true)

  assert.throws(() => pairTrials(wrapHfrReport('bad', makeHfrReport(), 'b'.repeat(64)), base), /HFR measurement and archive digests differ/)
  assert.deepEqual(pairTrials(base, wrapHfrReport('act1', makeHfrReport({scene: {act: 1}}))).excludedTrials, ['HFR measurements, different scene or player settings'])
  assert.deepEqual(pairTrials(base, wrapHfrReport('fixed', makeHfrReport({settings: {width: 640, height: 360, framerate: 60}}))).excludedTrials, ['HFR measurements, different archive settings'])
  assert.deepEqual(pairTrials(base, wrapHfrReport('sw', makeHfrReport({display: {backend: 'swiftshader'}}))).excludedTrials, ['HFR measurements, different display environments'])
  assert.deepEqual(pairTrials(base, wrapHfrReport('no-start', makeHfrReport({rates: [makeRate({tickField: ''})]}))).excludedTrials, ['50 Hz, missing independent start evidence'])
  assert.deepEqual(pairTrials(base, wrapHfrReport('drifted', makeHfrReport({rates: [makeRate({startState: {...makeRate().startState, player_x: 6450}})]}))).excludedTrials, ['50 Hz, different starting states'])
  assert.deepEqual(pairTrials(base, wrapHfrReport('sched', makeHfrReport({rates: [makeRate({targetHz: 50, schedulingMode: 'display-raf-paced', displayMode: 'physical-display'})]}))).excludedTrials, ['50 Hz, different scheduling'])
  assert.deepEqual(pairTrials(base, wrapHfrReport('res', makeHfrReport({rates: [makeRate({resolution: 1080, backingHeight: 1080})]}))).excludedTrials, ['50 Hz, different presentation or timing windows'])

  const quantized = wrapHfrReport('q144', makeHfrReport({rates: [makeRate({targetHz: 144, effectiveHz: 166.67, achievedFps: 144, rateMatched: true})]}))
  assert.deepEqual(pairTrials(quantized, quantized).excludedTrials, ['144 Hz, requested rate missed'])

  const paced120 = physicalReport(120, 120, true)
  assert.deepEqual(pairTrials(paced240, paced120).excludedTrials, ['120 Hz, different display cadence'])

  const partial = pairTrials(base, wrapHfrReport('extra', makeHfrReport({rates: [makeRate({targetHz: 50}), makeRate({targetHz: 100})]})))
  assert.equal(partial.pairs.length, 1)
  assert.deepEqual(partial.excludedTrials, ['100 Hz, missing or duplicate trial'])
})

interface MockElement {
  style: Record<string, string>
  hidden: boolean
  textContent: string
  className: string
  clientWidth: number
  clientHeight: number
  children: MockElement[]
  removed: boolean
  setAttribute: (_name: string, _value: string) => void
  appendChild: (child: MockElement) => MockElement
  remove: () => void
  querySelector: (_selector: string) => null
}

function makeMockElement(width = 1280, height = 720): MockElement {
  const el: MockElement = {
    style: {
      position: '', left: '', top: '', width: '', height: '', overflow: '', isolation: '',
      display: '', imageRendering: '', opacity: '', backgroundImage: '', inset: '', pointerEvents: '', zIndex: '',
    },
    hidden: false,
    textContent: '',
    className: '',
    clientWidth: width,
    clientHeight: height,
    children: [],
    removed: false,
    setAttribute() {},
    appendChild(child: MockElement) {
      el.children.push(child)
      return child
    },
    remove() {
      el.removed = true
    },
    querySelector() {
      return null
    },
  }
  return el
}

// install minimal dom globals and deterministic performance.now for exercising web/display.ts in node
function withMockDom<T>(
  getNow: () => number,
  fn: (hooks: {windowListeners: Array<[string, unknown]>; docListeners: Array<[string, unknown]>}) => T,
): T {
  const savedWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  const savedDocument = Object.getOwnPropertyDescriptor(globalThis, 'document')
  const savedComputed = Object.getOwnPropertyDescriptor(globalThis, 'getComputedStyle')
  const savedNow = Object.getOwnPropertyDescriptor(performance, 'now')
  const windowListeners: Array<[string, unknown]> = []
  const docListeners: Array<[string, unknown]> = []
  const removePair = (list: Array<[string, unknown]>, type: string, listener: unknown) => {
    const idx = list.findIndex(([t, fn]) => t === type && fn === listener)
    if (idx >= 0) list.splice(idx, 1)
  }

  Object.defineProperty(globalThis, 'window', {
    configurable: true,
    writable: true,
    value: {
      devicePixelRatio: 1,
      addEventListener: (type: string, listener: unknown) => windowListeners.push([type, listener]),
      removeEventListener: (type: string, listener: unknown) => removePair(windowListeners, type, listener),
    },
  })
  Object.defineProperty(globalThis, 'document', {
    configurable: true,
    writable: true,
    value: {
      createElement: () => makeMockElement(0, 0),
      addEventListener: (type: string, listener: unknown) => docListeners.push([type, listener]),
      removeEventListener: (type: string, listener: unknown) => removePair(docListeners, type, listener),
    },
  })
  Object.defineProperty(globalThis, 'getComputedStyle', {
    configurable: true,
    writable: true,
    value: () => ({position: 'relative', paddingLeft: '0', paddingRight: '0', paddingTop: '0', paddingBottom: '0'}),
  })
  Object.defineProperty(performance, 'now', {configurable: true, writable: true, value: getNow})

  try {
    return fn({windowListeners, docListeners})
  } finally {
    if (savedNow) Object.defineProperty(performance, 'now', savedNow)
    else delete (performance as any).now
    if (savedWindow) Object.defineProperty(globalThis, 'window', savedWindow)
    else delete (globalThis as any).window
    if (savedDocument) Object.defineProperty(globalThis, 'document', savedDocument)
    else delete (globalThis as any).document
    if (savedComputed) Object.defineProperty(globalThis, 'getComputedStyle', savedComputed)
    else delete (globalThis as any).getComputedStyle
  }
}

// mirror turbowarp scratch-vm's FrameLoop: binds stepCallback in constructor & captures it in start()
class SimulatedFrameLoop {
  runtime: {_step: () => void}
  running = false
  framerate = 30
  private cancelAnim: (() => void) | null = null
  private scheduleRaf: (cb: () => void) => () => void

  constructor(runtime: {_step: () => void}, scheduleRaf: (cb: () => void) => () => void) {
    this.runtime = runtime
    this.scheduleRaf = scheduleRaf
    this.stepCallback = this.stepCallback.bind(this)
  }

  stepCallback() {
    this.runtime._step()
  }

  setFramerate(fps: number) {
    this.framerate = fps
    this._restart()
  }

  _restart() {
    if (this.running) {
      this.stop()
      this.start()
    }
  }

  start() {
    this.running = true
    if (this.framerate === 0) {
      const cb = this.stepCallback
      let active = true
      let cancelCurrent: (() => void) | null = null
      const handle = () => {
        if (!active) return
        cancelCurrent = this.scheduleRaf(handle)
        cb()
      }
      cancelCurrent = this.scheduleRaf(handle)
      this.cancelAnim = () => {
        active = false
        cancelCurrent?.()
      }
    }
  }

  stop() {
    this.running = false
    this.cancelAnim?.()
    this.cancelAnim = null
  }
}

test('createCapacityDisplay paces simulated 240 Hz FrameLoop via stepCallback, wires stats & unhooks on dispose', () => {
  let fakeNow = 1000
  let nextRaf: (() => void) | null = null
  const scheduleRaf = (cb: () => void) => {
    nextRaf = cb
    return () => {
      if (nextRaf === cb) nextRaf = null
    }
  }
  const tick240Hz = (frames: number) => {
    const dt = 1000 / 240
    for (let i = 0; i < frames; i++) {
      fakeNow += dt
      const cb = nextRaf
      nextRaf = null
      cb?.()
    }
  }

  withMockDom(
    () => fakeNow,
    ({windowListeners, docListeners}) => {
      let steps = 0
      const runtime: any = {stageWidth: 640, stageHeight: 360, _step: () => {}}
      const frameLoop = new SimulatedFrameLoop(runtime, scheduleRaf)
      runtime.frameLoop = frameLoop
      const origStepCallback = frameLoop.stepCallback

      let resizedTo: [number, number] | null = null
      const scaffold = {
        vm: {runtime},
        width: 640,
        height: 360,
        renderer: {
          resize: (w: number, h: number) => {
            resizedTo = [w, h]
          },
        },
      }
      const player = makeMockElement(1280, 720)
      const app = makeMockElement(1280, 720)
      const stats = makeMockElement(0, 0)
      stats.hidden = false
      stats.style.display = ''

      const display = createCapacityDisplay(scaffold, player as any, app as any, stats as any)
      assert.notEqual(frameLoop.stepCallback, origStepCallback, 'display controller must hook frameLoop.stepCallback')
      assert.equal(stats.hidden, true)
      assert.equal(stats.style.display, 'none')

      // wrap runtime._step after createCapacityDisplay just like measureRate does
      const origStep = runtime._step
      runtime._step = () => {
        steps++
        origStep()
      }

      frameLoop.setFramerate(0)
      frameLoop.start()
      for (const cap of [60, 120, 144, 240]) {
        display.apply({resolution: 720, frameCap: cap, scaling: 'fit', filter: 'sharp', scanlines: 0, stats: cap === 120})
        tick240Hz(48)
        steps = 0
        tick240Hz(240)
        assert.ok(
          withinRateTolerance(steps, cap),
          `requested ${cap} Hz on 240 Hz FrameLoop executed ${steps} steps (expected ~${cap})`,
        )
        if (cap === 120) {
          assert.equal(stats.hidden, false)
          assert.equal(stats.style.display, '')
          const match = stats.textContent.match(/^(\d+\.\d+) steps\/s .* 1280x720$/)
          assert.ok(match, `expected stats overlay telemetry, got ${JSON.stringify(stats.textContent)}`)
          assert.ok(withinRateTolerance(Number(match[1]), 120))
        }
      }
      assert.deepEqual(resizedTo, [1280, 720])

      // dispose while FrameLoop is running must restore stepCallback, restart the loop unpaced & clean up dom hooks
      display.dispose()
      assert.equal(frameLoop.stepCallback, origStepCallback)
      assert.equal(stats.hidden, false)
      assert.equal(stats.style.display, '')
      assert.equal(app.children.length, 1)
      assert.equal(app.children[0].removed, true)
      assert.equal(windowListeners.length, 0)
      assert.equal(docListeners.length, 0)

      steps = 0
      tick240Hz(240)
      assert.equal(steps, 240, 'disposed display must unhook active FrameLoop so 240 Hz ticks run unpaced')
      assert.throws(() => display.apply({frameCap: 120}), /Cannot pace display rAF after display controller dispose/)
      frameLoop.stop()
    },
  )
})

test('createCapacityDisplay fails closed when paced frameLoop.stepCallback is missing or unhooked', () => {
  const fakeNow = 1000
  withMockDom(
    () => fakeNow,
    () => {
      const player = makeMockElement(1280, 720)
      const app = makeMockElement(1280, 720)
      const stats = makeMockElement(0, 0)

      // missing stepCallback (only private _stepCallback present, matching the #123 regression)
      const brokenScaffold = {
        vm: {runtime: {stageWidth: 640, stageHeight: 360, frameLoop: {framerate: 0, _stepCallback: () => {}}}},
        width: 640,
        height: 360,
      }
      const brokenDisplay = createCapacityDisplay(brokenScaffold, player as any, app as any, stats as any)
      assert.doesNotThrow(() => brokenDisplay.apply({resolution: 720, frameCap: 0}))
      assert.throws(() => brokenDisplay.apply({resolution: 720, frameCap: 60}), /frameLoop\.stepCallback is missing/)
      assert.throws(() => brokenDisplay.apply({resolution: 720, frameCap: 120}), /frameLoop\.stepCallback is missing/)
      brokenDisplay.dispose()

      // external overwrite of frameLoop.stepCallback after mounting must also fail closed when pacing is requested
      const frameLoop = new SimulatedFrameLoop({_step: () => {}}, () => () => {})
      const clobberedScaffold = {vm: {runtime: {stageWidth: 640, stageHeight: 360, frameLoop}}, width: 640, height: 360}
      const clobberedDisplay = createCapacityDisplay(clobberedScaffold, player as any, app as any, stats as any)
      const foreignCallback = () => {}
      frameLoop.stepCallback = foreignCallback
      assert.throws(() => clobberedDisplay.apply({resolution: 720, frameCap: 120}), /frameLoop\.stepCallback is not hooked/)
      clobberedDisplay.dispose()
      assert.equal(frameLoop.stepCallback, foreignCallback)
    },
  )
})

test('computeDisplayProbeMetrics uses elapsed span Hz while retaining interval distribution and 3% tolerance', () => {
  // 240 Hz quantized to 0.1 ms buckets: 120 x 4.2ms + 60 x 4.1ms = 750.0ms -> 240.00 Hz (p50 alone gave 238.1 Hz)
  const buildQuantized = (count: number, hz: number) => {
    const timestamps = [100]
    for (let i = 1; i <= count; i++) {
      timestamps.push(Math.round((100 + (i * 1000) / hz) * 10) / 10)
    }
    return timestamps
  }

  const probe240 = computeDisplayProbeMetrics(buildQuantized(180, 240))
  assert.equal(probe240.measuredDisplayHz, 240)
  assert.equal(probe240.elapsedSpanMs, 750)
  assert.equal(probe240.stats.samples, 180)
  assert.equal(probe240.stats.p50Ms, 4.2)
  assert.equal(probe240.stats.p95Ms, 4.2)
  assert.equal(probe240.stats.minMs, 4.1)
  assert.equal(probe240.stats.maxMs, 4.2)

  const probe144 = computeDisplayProbeMetrics(buildQuantized(108, 144))
  assert.equal(probe144.measuredDisplayHz, 144)
  assert.equal(probe144.stats.p50Ms, 6.9)
  assert.equal(probe144.stats.p95Ms, 7)

  const probe60 = computeDisplayProbeMetrics(buildQuantized(45, 60))
  assert.equal(probe60.measuredDisplayHz, 60)
  assert.equal(probe60.stats.p50Ms, 16.7)
  assert.equal(probe60.stats.p95Ms, 16.7)

  // duplicate timestamps are ignored and empty/single samples return null Hz
  const withDup = computeDisplayProbeMetrics([100, 100, 116.7, 133.3, 150])
  assert.equal(withDup.stats.samples, 3)
  assert.equal(withDup.measuredDisplayHz, 60)
  assert.equal(computeDisplayProbeMetrics([]).measuredDisplayHz, null)
  assert.equal(computeDisplayProbeMetrics([100]).measuredDisplayHz, null)

  // 3% criterion stays strict and diagnostic runs never pair against stock timing runs
  assert.equal(withinRateTolerance(232.8, 240), true)
  assert.equal(withinRateTolerance(232.7, 240), false)
  const stock = wrapHfrReport('stock', makeHfrReport())
  const diag = wrapHfrReport('diag', {...makeHfrReport(), loadDiagnostics: true})
  assert.deepEqual(pairTrials(stock, diag).excludedTrials, ['HFR measurements, different load diagnostics mode'])
})

// simulate engine/game.py title menu & stage startup across no-code, code, combined & single-act builds
function createSimulatedGameVm(config: {
  titleRows: string[]
  hasBothActs: boolean
  initialAct?: number
  isMulti?: boolean
  zoneCount?: number
  hasCharacter?: boolean
}) {
  const initialAct = config.initialAct ?? 1
  const makeVars = () => {
    const vars: Record<string, {name: string; value: unknown; type: string}> = {
      mode: {name: 'mode', value: 'title', type: ''},
      title_row: {name: 'title_row', value: 1, type: ''},
      title_ticks: {name: 'title_ticks', value: 0, type: ''},
      stage_ticks: {name: 'stage_ticks', value: 0, type: ''},
      hfr_tick: {name: 'hfr_tick', value: 0, type: ''},
      menu_space_prev: {name: 'menu_space_prev', value: 0, type: ''},
      s3k_act: {name: 's3k_act', value: initialAct, type: ''},
      player_x: {name: 'player_x', value: 100, type: ''},
      player_y: {name: 'player_y', value: -200, type: ''},
      vx: {name: 'vx', value: 0, type: ''},
      vy: {name: 'vy', value: 0, type: ''},
      grounded: {name: 'grounded', value: 1, type: ''},
      s3k_ctrl_locked: {name: 's3k_ctrl_locked', value: 0, type: ''},
    }
    if (config.hasBothActs) {
      vars.s3k_act_request = {name: 's3k_act_request', value: 0, type: ''}
      vars.act_row = {name: 'act_row', value: 1, type: ''}
    }
    if (config.isMulti) {
      vars.s3k_zone_index = {name: 's3k_zone_index', value: 1, type: ''}
      vars.s3k_zone_pick = {name: 's3k_zone_pick', value: 1, type: ''}
    }
    if (config.hasCharacter) {
      vars.s3k_character = {name: 's3k_character', value: 0, type: ''}
    }
    return vars
  }

  const stage = {variables: makeVars()}
  let spaceDown = false
  let running = false
  let timer: ReturnType<typeof setInterval> | null = null
  let resets = 0
  let startedZone = 1

  const frameLoop = {
    running: false,
    framerate: 60,
    stop() {
      running = false
      this.running = false
      if (timer) {
        clearInterval(timer)
        timer = null
      }
    },
  }

  const runtime: any = {
    frameLoop,
    getTargetForStage: () => stage,
    _step() {
      const v = stage.variables
      const confirmEdge = spaceDown && !Number(v.menu_space_prev.value)
      v.menu_space_prev.value = spaceDown ? 1 : 0
      if (v.mode.value === 'title') {
        v.title_ticks.value = Number(v.title_ticks.value) + 1
        if (confirmEdge) {
          const picked = config.titleRows[Number(v.title_row.value) - 1]
          if (picked === 'start') {
            if (config.hasBothActs) {
              if (Number(v.s3k_act_request.value) === 0) v.s3k_act_request.value = 1
              v.s3k_act.value = Number(v.s3k_act_request.value)
            }
            v.mode.value = 'play'
            v.stage_ticks.value = 0
            v.s3k_ctrl_locked.value = 1
            v.player_x.value = startedZone * 1000 + Number(v.s3k_act.value) * 100
          } else if (picked) {
            v.mode.value = picked
          }
        }
      } else if (v.mode.value === 'play') {
        v.stage_ticks.value = Number(v.stage_ticks.value) + 1
        v.hfr_tick.value = Number(v.hfr_tick.value) + 1
        if (Number(v.stage_ticks.value) >= 2) v.s3k_ctrl_locked.value = 0
      }
    },
  }

  const vm = {
    runtime,
    setTurboMode() {},
    setFramerate(fps: number) {
      frameLoop.framerate = fps
    },
    start() {
      if (running) return
      running = true
      frameLoop.running = true
      timer = setInterval(() => {
        if (running) runtime._step()
      }, 1)
    },
    greenFlag() {
      startedZone = config.isMulti ? Number(stage.variables.s3k_zone_index.value) : 1
      stage.variables.mode.value = 'title'
      stage.variables.title_row.value = 1
      stage.variables.title_ticks.value = 0
      stage.variables.stage_ticks.value = 0
      stage.variables.hfr_tick.value = 0
    },
    postIOData(_device: string, data: {key: string; isDown: boolean}) {
      if (data.key === ' ') spaceDown = data.isDown
    },
  }

  return {
    vm,
    stage,
    getResets: () => resets,
    options: {
      zoneCount: config.zoneCount ?? 1,
      resetToInitialState: () => {
        resets++
        frameLoop.stop()
        spaceDown = false
        stage.variables = makeVars()
      },
      clearPressedKeys: () => {
        spaceDown = false
      },
      titleTimeoutMs: 1000,
      playTimeoutMs: 1000,
      unlockTimeoutMs: 1000,
      spaceTimeoutMs: 1000,
    },
  }
}

test('navigateVmScene enters Act 2 across no-code, code & combined builds, rejects invalid single-act & resets independently', async () => {
  // no-code both-acts build (Angel Island / standalone: no ENTER CODE row)
  const noCode = createSimulatedGameVm({
    titleRows: ['start', 'acts', 'options', 'controls', 'character'],
    hasBothActs: true,
    hasCharacter: true,
  })
  const noCodeRes = await navigateVmScene(noCode.vm, {scene: 'play', zoneIndex: 1, act: 2, character: 1}, noCode.options)
  assert.equal(noCodeRes.startState.mode, 'play')
  assert.equal(noCodeRes.startState.act, 2)
  assert.equal(noCodeRes.startState.character, 1)

  // code both-acts build (Hydrocity / IceCap: ENTER CODE sits on row 2)
  const withCode = createSimulatedGameVm({
    titleRows: ['start', 'code', 'acts', 'options', 'controls', 'character'],
    hasBothActs: true,
    hasCharacter: true,
  })
  const codeRes = await navigateVmScene(withCode.vm, {scene: 'play', zoneIndex: 1, act: 2, character: 2}, withCode.options)
  assert.equal(codeRes.startState.mode, 'play')
  assert.equal(codeRes.startState.act, 2)
  assert.equal(codeRes.startState.character, 2)

  // combined multi-zone build entering zone 2 Act 2 + independent reset invariance + out-of-range zone rejection
  const combined = createSimulatedGameVm({
    titleRows: ['start', 'code', 'acts', 'options', 'controls', 'character'],
    hasBothActs: true,
    isMulti: true,
    zoneCount: 6,
    hasCharacter: true,
  })
  const firstCombined = await navigateVmScene(combined.vm, {scene: 'play', zoneIndex: 2, act: 2, character: 0}, combined.options)
  assert.equal(firstCombined.startState.zoneIndex, 2)
  assert.equal(firstCombined.startState.act, 2)
  // mutate play state as if an earlier rate ran, then verify independent reset yields identical startState
  combined.stage.variables.player_x.value = 9999
  combined.stage.variables.stage_ticks.value = 500
  const secondCombined = await navigateVmScene(combined.vm, {scene: 'play', zoneIndex: 2, act: 2, character: 0}, combined.options)
  assert.deepEqual(secondCombined.startState, firstCombined.startState)
  assert.equal(combined.getResets(), 2)
  await assert.rejects(
    () => navigateVmScene(combined.vm, {scene: 'play', zoneIndex: 7, act: 2, character: 0}, combined.options),
    /Requested zoneIndex 7 is unsupported/,
  )

  // single-act builds reject unsupported act requests and accept their supported act
  const singleAct1 = createSimulatedGameVm({titleRows: ['start', 'options', 'controls'], hasBothActs: false, initialAct: 1})
  await assert.rejects(
    () => navigateVmScene(singleAct1.vm, {scene: 'play', zoneIndex: 1, act: 2, character: 0}, singleAct1.options),
    /Archive only supports act 1; requested act 2 is unsupported/,
  )
  const singleAct2 = createSimulatedGameVm({titleRows: ['start', 'options', 'controls'], hasBothActs: false, initialAct: 2})
  await assert.rejects(
    () => navigateVmScene(singleAct2.vm, {scene: 'play', zoneIndex: 1, act: 1, character: 0}, singleAct2.options),
    /Archive only supports act 2; requested act 1 is unsupported/,
  )
  const validSingleAct2 = await navigateVmScene(singleAct2.vm, {scene: 'play', zoneIndex: 1, act: 2, character: 0}, singleAct2.options)
  assert.equal(validSingleAct2.startState.act, 2)

  const brokenSingleAct = createSimulatedGameVm({titleRows: ['start', 'options'], hasBothActs: false, initialAct: 0})
  await assert.rejects(
    () => navigateVmScene(brokenSingleAct.vm, {scene: 'play', zoneIndex: 1, act: 2, character: 0}, brokenSingleAct.options),
    /declares invalid single act/,
  )
})

test('timed-out resource acquisition and benchmark cleanup close late connections/contexts and preserve primary error', async () => {
  // late-resolving resource after timeout triggers late cleanup and preserves primary timeout error even if cleanup fails
  let resolveLate!: (resource: {closed: boolean}) => void
  const lateResource = {closed: false}
  let lateCleanupErrorSeen = false
  let markCleanupRan!: () => void
  const lateCleanupDone = new Promise<void>(resolve => {
    markCleanupRan = resolve
  })
  await assert.rejects(
    () =>
      acquireBoundedResource(
        () =>
          new Promise<{closed: boolean}>(res => {
            resolveLate = res
          }),
        async resource => {
          resource.closed = true
          markCleanupRan()
          throw new Error('late cleanup failure')
        },
        'mock browser connection',
        20,
        {
          onLateCleanupError: () => {
            lateCleanupErrorSeen = true
          },
        },
      ),
    /mock browser connection exceeded 20 ms/,
  )
  resolveLate(lateResource)
  await lateCleanupDone
  await new Promise(resolve => setTimeout(resolve, 10))
  assert.equal(lateResource.closed, true)
  assert.equal(lateCleanupErrorSeen, true)

  // openHarnessPage cleans up a page that resolves after the open timeout and preserves the timeout error
  let resolveLatePage!: (page: any) => void
  let latePageClosed = false
  const latePageContext = {
    newPage: () =>
      new Promise(res => {
        resolveLatePage = res
      }),
    newCDPSession: async () => ({detach: async () => {}}),
  }
  await assert.rejects(
    () => openHarnessPage(latePageContext, 'http://127.0.0.1:1/', 20),
    /open (page|harness page) exceeded 20 ms/,
  )
  resolveLatePage({
    close: async () => {
      latePageClosed = true
      throw new Error('late page close error')
    },
  })
  await new Promise(resolve => setTimeout(resolve, 20))
  assert.equal(latePageClosed, true)

  // finalizeBenchmarkCleanup preserves primary failures even when every teardown step rejects, and throws on clean-run failures
  let killed = false
  const failingResources = {
    activeHandle: {
      page: {close: async () => { throw new Error('page close boom') }},
      cdp: {send: async () => { throw new Error('cdp term boom') }, detach: async () => { throw new Error('cdp detach boom') }},
      errors: [],
      crashed: new Promise<never>(() => {}),
      isCrashed: () => false,
      setProgressListener: () => {},
    },
    context: {close: async () => { throw new Error('context close boom') }},
    browser: {close: async () => { throw new Error('browser close boom') }},
    browserServer: {close: async () => { throw new Error('server close boom') }},
    server: {close: async () => { throw new Error('http close boom') }},
    killBrowser: async () => {
      killed = true
      throw new Error('kill boom')
    },
  }
  await assert.doesNotReject(() =>
    finalizeBenchmarkCleanup({...failingResources, primaryFailed: true, browserWedged: false}),
  )
  assert.equal(killed, true)

  await assert.rejects(
    () =>
      finalizeBenchmarkCleanup({
        activeHandle: null,
        context: null,
        browser: null,
        browserServer: null,
        server: {close: async () => { throw new Error('http close boom') }},
        primaryFailed: false,
        browserWedged: false,
      }),
    /Benchmark cleanup failed: server close: http close boom/,
  )
})
