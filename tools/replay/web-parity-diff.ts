// tools/replay/web-parity-diff.ts
// trace/inventory validation, full state delta recording, canvas comparison & semantic pass adjudication

import {PROFILES, VIEW} from '../core/engine.mjs'
import {exactJson, restore} from './observe-core.mjs'
import type {Drawn, Finish, GlInfo, Loader, Pixels, TapeInput} from './web-parity-browser.ts'
import {
  LATE_ZONES, MIN_LATE_BLANK_COSTUMES, presetZoneAtTick, type LateEvidence, type ZoneWait,
} from './web-parity-late.ts'
import type {GlMode} from './web-parity-plan.ts'

export const SAMPLE_EVERY = 7
export const WATCHED_VARS = ['s3k_zone_index', 's3k_act', 'mode'] as const
export const WATCH_STEPS = 120
export const MAX_IDLE_STEPS = 1000
export const MAX_FRAME_TICKS = PROFILES.turbowarpHfr.maxFrameTicks

export interface TraceValidationOptions {
  refresh?: number
  loader?: Loader
}

export interface JudgeOptions {
  refresh?: number
  aLoader?: Loader
  bLoader?: Loader
}

export type State = Record<string, unknown>

export interface TapeRecord {
  id: string
  sha256: string
  input: TapeInput
  expect: Record<string, State>
}

export interface Trace {
  tape: string
  sha256: string
  initial: string
  rows: string[]
  canvases: string[]
  end: Omit<Finish, 'mismatch'>
}

export interface RuntimeIdentity {
  browserVersion: string
  executablePath: string
  glMode: GlMode
  renderer: string
  vendor: string
  version: string
  unmaskedRenderer: string | null
  unmaskedVendor: string | null
  canvas: [number, number]
}

export interface NamedDelta {
  name: string
  a: unknown
  b: unknown
  converged?: boolean
}

export interface RowStateDelta {
  index: number
  tick: [number | null, number | null]
  step: [number | null, number | null]
  missing: 'a' | 'b' | null
  vars: NamedDelta[]
  lists: NamedDelta[]
  looks: NamedDelta[]
  fields: NamedDelta[]
}

export interface EndDelta {
  name: 'steps' | 'ticks' | 'storage' | 'rows'
  a: unknown
  b: unknown
}

export interface ExpectMiss {
  tick: number
  name: string
  actual: unknown
  expected: unknown
}

export interface StateDeltas {
  rows: RowStateDelta[]
  end: EndDelta[]
  expects: {a: ExpectMiss[], b: ExpectMiss[]}
}

export interface ArchivedFrameSource {
  side: 'a' | 'b'
  loader: Loader
  archivePath: string
  archiveSha256: string
  zonesReceiptSha256: string
  artSha256: string
  traceFile: string
  traceSha256: string
  canvasHash: string
  pngFile: string | null
  pngSha256: string | null
  runtime: RuntimeIdentity | null
}

export interface CanvasDifference {
  step: number
  tick: number
  ended: boolean
  a: string
  b: string
  count: number
  pixels: Pixels | null
  width?: number
  height?: number
  totalPixels?: number
  differing?: number
  note?: string
  paired?: {
    tape: string
    tapeSha256: string
    a: ArchivedFrameSource
    b: ArchivedFrameSource
  }
}

export interface Verdict {
  tape: string
  steps: number
  ticks: number
  samples: number
  pictures: number
  expects: number[]
  wantedExpects: number
  costumes: number
  zoneCostumes: number
  msPerKilotick: number[]
  // what makes the check itself worthless, & what the two sides disagree on
  faults: string[]
  differences: string[]
  stateDeltas: StateDeltas
  canvas: CanvasDifference | null
  late?: {a?: LateEvidence, b?: LateEvidence}
}

export interface SemanticOutcome {
  verdicts: Verdict[]
  inventory: string[]
  costumes: number
  withheld: Drawn | null
}

const HEX16 = /^[0-9a-f]{16}$/
const SOFTWARE_RENDERER = /swiftshader|llvmpipe|softpipe|software|basic render driver/i
const FIELD_LABELS: Record<string, string> = {t: 'tick number', step: 'step number', r: 'visible sprites', p: 'picture'}

const isObject = (value: unknown): value is State => typeof value === 'object' && value !== null && !Array.isArray(value)
const differingKeys = (a: State = {}, b: State = {}) =>
  [...new Set([...Object.keys(a), ...Object.keys(b)])].filter(key => !Object.is(a[key], b[key])).sort()
const watchedTuple = (state: State) => exactJson(WATCHED_VARS.map(name => state[name]))

// upper bound on simulation ticks one display-rate stepper frame can advance at refresh hz
export function maxTicksPerStep(refresh?: number): number {
  if (refresh === undefined) return MAX_FRAME_TICKS
  if (!(Number.isFinite(refresh) && refresh > 0)) {
    throw new Error('refresh must be a positive finite number, not ' + String(refresh))
  }
  return Math.min(MAX_FRAME_TICKS, Math.max(1, Math.ceil(VIEW.tickRate / refresh)))
}

export function buildRuntimeIdentity(
  browserVersion: string,
  executablePath: string,
  glMode: GlMode,
  gl: GlInfo,
  canvas: [number, number],
): RuntimeIdentity {
  return {
    browserVersion, executablePath, glMode,
    renderer: gl.renderer, vendor: gl.vendor, version: gl.version,
    unmaskedRenderer: gl.unmaskedRenderer, unmaskedVendor: gl.unmaskedVendor,
    canvas: [canvas[0], canvas[1]],
  }
}

export function effectiveRendererName(runtime: RuntimeIdentity): string {
  return (runtime.unmaskedRenderer || runtime.renderer || '').trim()
}

export function runtimeIdentityProblems(runtime: unknown, expectedGlMode: GlMode): string[] {
  if (!isObject(runtime)) return ['missing runtime identity']
  const problems: string[] = []
  if (typeof runtime.browserVersion !== 'string' || !runtime.browserVersion.trim()) problems.push('missing browserVersion')
  if (typeof runtime.executablePath !== 'string' || !runtime.executablePath.trim()) problems.push('missing executablePath')
  if (runtime.glMode !== expectedGlMode) problems.push('glMode is ' + String(runtime.glMode) + ', expected ' + expectedGlMode)
  if (typeof runtime.renderer !== 'string') problems.push('missing gl renderer')
  if (typeof runtime.vendor !== 'string') problems.push('missing gl vendor')
  if (typeof runtime.version !== 'string') problems.push('missing gl version')
  if (runtime.unmaskedRenderer !== null && typeof runtime.unmaskedRenderer !== 'string') problems.push('invalid unmaskedRenderer')
  if (runtime.unmaskedVendor !== null && typeof runtime.unmaskedVendor !== 'string') problems.push('invalid unmaskedVendor')
  const canvas = runtime.canvas
  if (!Array.isArray(canvas) || canvas.length !== 2 || !canvas.every(n => Number.isSafeInteger(n) && n > 0)) {
    problems.push('invalid canvas dimensions')
  }
  if (!problems.length) {
    const renderer = effectiveRendererName(runtime as unknown as RuntimeIdentity)
    if (!renderer) problems.push('empty effective WebGL renderer')
    else if (expectedGlMode === 'gl-egl' && SOFTWARE_RENDERER.test(renderer)) {
      problems.push('requested gl-egl but effective WebGL renderer is software (' + renderer + ')')
    } else if (expectedGlMode === 'swiftshader' && !/swiftshader/i.test(renderer)) {
      problems.push('requested swiftshader but effective WebGL renderer is ' + renderer)
    }
  }
  return problems
}

export function sameRuntimeIdentity(a: RuntimeIdentity, b: RuntimeIdentity): string[] {
  const fields: Array<keyof RuntimeIdentity> = [
    'browserVersion', 'executablePath', 'glMode', 'renderer', 'vendor', 'version',
    'unmaskedRenderer', 'unmaskedVendor', 'canvas',
  ]
  const diffs: string[] = []
  for (const field of fields) {
    if (JSON.stringify(a[field]) !== JSON.stringify(b[field])) {
      diffs.push(field + ' ' + JSON.stringify(a[field]) + ' / ' + JSON.stringify(b[field]))
    }
  }
  return diffs
}

// * the last tick's drawn frame leaves blended values in some variables until the next tick puts its own back, so an
//   expected value is read from the copy the game restores (engine/game.py hfr_restore)
export function settled(state: State, name: string): unknown {
  const own = 'hfr_cur_' + name, blend = 'hfr_blend_' + name
  if (!Number(state.hfr_swapped) || !(own in state)) return state[name]
  return blend in state && String(state[blend]) !== String(state[name]) ? state[name] : state[own]
}

export function wantedExpectCount(tape: TapeRecord): number {
  return Object.values(tape.expect).flatMap(names => Object.keys(names)).length
}

export function checkExpects(trace: Trace, tape: TapeRecord): {checked: number, misses: ExpectMiss[], messages: string[]} {
  const state: State = JSON.parse(trace.initial, restore).v
  const misses: ExpectMiss[] = [], messages: string[] = []
  let checked = 0
  for (const line of trace.rows) {
    const row = JSON.parse(line, restore)
    Object.assign(state, row.v)
    for (const [name, wanted] of Object.entries(tape.expect[row.t] ?? {})) {
      checked++
      const actual = settled(state, name)
      if (!Object.is(actual, wanted)) {
        misses.push({tick: row.t, name, actual, expected: wanted})
        messages.push('tick ' + row.t + ' ' + name + ' is ' + JSON.stringify(actual) + ', expected ' + JSON.stringify(wanted))
      }
    }
  }
  return {checked, misses, messages}
}

export function picturesOf(trace: Trace): number {
  return new Set(trace.canvases.map(line => JSON.parse(line)[3])).size
}

export function validateInventoryLines(lines: unknown, textures: boolean, side: string): string[] {
  if (!Array.isArray(lines) || !lines.length) return ['side ' + side + ' inventory is empty']
  const expectedLength = textures ? 11 : 10
  for (let i = 0; i < lines.length; i++) {
    if (typeof lines[i] !== 'string') return ['side ' + side + ' inventory line ' + i + ' is not a string']
    let parsed: unknown
    try { parsed = JSON.parse(lines[i]) } catch { return ['side ' + side + ' inventory line ' + i + ' is invalid JSON'] }
    if (!Array.isArray(parsed) || parsed.length !== expectedLength) {
      return ['side ' + side + ' inventory line ' + i + ' has ' + (Array.isArray(parsed) ? parsed.length : 'non-array') + ' fields, expected ' + expectedLength]
    }
    if (typeof parsed[0] !== 'string' || !Number.isSafeInteger(parsed[1]) || parsed[1] < 0 ||
        typeof parsed[2] !== 'string' || typeof parsed[3] !== 'string') {
      return ['side ' + side + ' inventory line ' + i + ' has malformed costume metadata']
    }
    if (textures && (typeof parsed[10] !== 'string' || !HEX16.test(parsed[10]))) {
      return ['side ' + side + ' inventory line ' + i + ' lacks a valid texture hash']
    }
  }
  return []
}

interface ParsedRowMeta {
  t: number
  step: number
  prevStep: number
  zone: number | null
}

function mergeIntervals(intervals: Array<[number, number]>): Array<[number, number]> {
  if (!intervals.length) return []
  const sorted = [...intervals].sort((a, b) => a[0] - b[0] || a[1] - b[1])
  const merged: Array<[number, number]> = [sorted[0]]
  for (let i = 1; i < sorted.length; i++) {
    const [start, end] = sorted[i], last = merged[merged.length - 1]
    if (start <= last[1] + 1) last[1] = Math.max(last[1], end)
    else merged.push([start, end])
  }
  return merged
}

function isZoneNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && (LATE_ZONES as readonly number[]).includes(value)
}

function isZoneWaitShape(wait: unknown): wait is ZoneWait {
  if (!isObject(wait)) return false
  if (wait.kind !== 'entry' && wait.kind !== 'handoff') return false
  if (!isZoneNumber(wait.zone)) return false
  if (wait.fromZone !== null && !isZoneNumber(wait.fromZone)) return false
  if (!Number.isSafeInteger(wait.step) || (wait.step as number) < 0) return false
  if (!Number.isSafeInteger(wait.tick) || (wait.tick as number) < 0) return false
  if (typeof wait.wasReady !== 'boolean' || typeof wait.becameReady !== 'boolean') return false
  if (typeof wait.waitMs !== 'number' || !Number.isFinite(wait.waitMs) || wait.waitMs < 0) return false
  if (!Number.isSafeInteger(wait.blankBefore) || (wait.blankBefore as number) < 0) return false
  if (!Number.isSafeInteger(wait.blankAfter) || (wait.blankAfter as number) < 0) return false
  return Array.isArray(wait.unreadyZonesAfter) && wait.unreadyZonesAfter.every(isZoneNumber)
}

function validateLateEvidence(
  late: unknown,
  tape: TapeRecord,
  initialVars: State,
  parsedRows: ParsedRowMeta[],
  endSteps: number,
  prefix: string,
): string[] {
  if (!isObject(late)) return [prefix + 'missing late-loader wait evidence']
  const problems: string[] = []
  if (!Number.isSafeInteger(late.initialBlankCostumes) || (late.initialBlankCostumes as number) < MIN_LATE_BLANK_COSTUMES) {
    problems.push(prefix + 'late initialBlankCostumes ' + String(late.initialBlankCostumes) + ' is below ' + MIN_LATE_BLANK_COSTUMES)
  }
  if (!Array.isArray(late.initialUnreadyZones) || !LATE_ZONES.every(z => (late.initialUnreadyZones as unknown[]).includes(z))) {
    problems.push(prefix + 'late initialUnreadyZones did not start with all zones unready')
  }
  if (!Number.isSafeInteger(late.visibleBlankChecks) || (late.visibleBlankChecks as number) < endSteps) {
    problems.push(prefix + 'late visibleBlankChecks ' + String(late.visibleBlankChecks) + ' did not cover all ' + endSteps + ' steps')
  }
  if (late.visibleBlankHits !== 0) problems.push(prefix + 'late saw ' + String(late.visibleBlankHits) + ' visible blank-skin hits')
  if (late.stampBlankHits !== 0) problems.push(prefix + 'late saw ' + String(late.stampBlankHits) + ' stamp blank-skin hits')
  if (!Array.isArray(late.waits) || !late.waits.every(isZoneWaitShape)) {
    return [...problems, prefix + 'late waits array has invalid shape']
  }
  const waits = late.waits as ZoneWait[]
  const initialZone = presetZoneAtTick(tape.input.events, 1) ?? Number(initialVars.s3k_zone_index)
  if (!isZoneNumber(initialZone)) {
    return [...problems, prefix + 'late trace lacks valid initial s3k_zone_index']
  }
  const expected: Array<{kind: 'entry' | 'handoff', zone: number, fromZone: number | null, minStep: number, maxStep: number}> = [
    {kind: 'entry', zone: initialZone, fromZone: null, minStep: 0, maxStep: 0},
  ]
  let currentZone = initialZone
  for (const row of parsedRows) {
    if (row.step >= endSteps) continue
    if (row.zone !== null && isZoneNumber(row.zone) && row.zone !== currentZone) {
      expected.push({kind: 'handoff', zone: row.zone, fromZone: currentZone, minStep: row.prevStep, maxStep: row.step})
      currentZone = row.zone
    }
  }
  const loaded = new Set<number>()
  let cursor = 0
  for (let i = 0; i < expected.length; i++) {
    const exp = expected[i]
    let foundIndex = -1
    for (let j = cursor; j < waits.length; j++) {
      const wait = waits[j]
      if (wait.kind === exp.kind && wait.zone === exp.zone && wait.fromZone === exp.fromZone &&
          wait.step >= exp.minStep && wait.step <= exp.maxStep) {
        foundIndex = j
        break
      }
    }
    if (foundIndex < 0) {
      problems.push(prefix + 'missing late ' + exp.kind + ' wait for zone ' + exp.zone)
      continue
    }
    const wait = waits[foundIndex]
    cursor = foundIndex + 1
    if (!wait.becameReady) problems.push(prefix + 'late ' + exp.kind + ' wait for zone ' + exp.zone + ' did not become ready')
    if (!loaded.has(exp.zone)) {
      if (wait.wasReady) problems.push(prefix + 'late ' + exp.kind + ' wait for zone ' + exp.zone + ' was already ready before wait')
      if (!(wait.blankAfter < wait.blankBefore)) {
        problems.push(prefix + 'late ' + exp.kind + ' wait for zone ' + exp.zone + ' replaced no blank costumes (' + wait.blankBefore + ' -> ' + wait.blankAfter + ')')
      }
      for (const upcoming of expected.slice(i + 1)) {
        if (upcoming.zone !== exp.zone && !loaded.has(upcoming.zone) && !wait.unreadyZonesAfter.includes(upcoming.zone)) {
          problems.push(prefix + 'late ' + exp.kind + ' wait for zone ' + exp.zone + ' preloaded upcoming handoff zone ' + upcoming.zone)
        }
      }
      loaded.add(exp.zone)
    }
  }
  return problems
}

// structural & semantic integrity of a single side's saved trace (used on live runs & checkpoint revalidation)
export function validateTraceIntegrity(
  trace: unknown,
  tape: TapeRecord,
  side: string,
  options: TraceValidationOptions = {},
): string[] {
  const prefix = 'side ' + side + ' '
  if (!isObject(trace)) return [prefix + 'trace is not an object']
  if (trace.tape !== tape.id) return [prefix + 'trace tape is ' + String(trace.tape) + ', expected ' + tape.id]
  if (trace.sha256 !== tape.sha256) return [prefix + 'trace sha256 does not match ' + tape.id]
  if (typeof trace.initial !== 'string' || !Array.isArray(trace.rows) || !Array.isArray(trace.canvases) || !isObject(trace.end)) {
    return [prefix + 'trace is missing required sections']
  }
  let initial: unknown
  try { initial = JSON.parse(trace.initial, restore) } catch { return [prefix + 'initial state is not valid JSON'] }
  if (!isObject(initial) || !isObject(initial.v) || !isObject(initial.l)) return [prefix + 'initial state lacks v/l maps']
  const end = trace.end as Record<string, unknown>
  if (!Number.isSafeInteger(end.steps) || (end.steps as number) < 0 ||
      !Number.isSafeInteger(end.ticks) || (end.ticks as number) < 0 ||
      !Number.isSafeInteger(end.samples) || (end.samples as number) < 0 ||
      typeof end.ms !== 'number' || !Number.isFinite(end.ms) || end.ms < 0 ||
      !Array.isArray(end.drawn) || typeof end.storage !== 'string') {
    return [prefix + 'end summary has invalid shape']
  }
  const endSteps = end.steps as number, endTicks = end.ticks as number, endSamples = end.samples as number
  const maxStepTicks = maxTicksPerStep(options.refresh)
  const problems: string[] = []
  if (!trace.rows.length) problems.push(prefix + 'has no rows')

  const state: State = {...initial.v}
  let prevWatched = watchedTuple(state)
  let prevT = 0, prevStep = 0
  const parsedRows: ParsedRowMeta[] = []
  const rowByStep = new Map<number, number>()
  const watchWindows: Array<[number, number]> = []

  for (let i = 0; i < trace.rows.length; i++) {
    if (typeof trace.rows[i] !== 'string') return [prefix + 'row ' + i + ' is not a string']
    let row: unknown
    try { row = JSON.parse(trace.rows[i], restore) } catch { return [prefix + 'row ' + i + ' is not valid JSON'] }
    if (!isObject(row) || !Number.isSafeInteger(row.t) || (row.t as number) < 1 ||
        !Number.isSafeInteger(row.step) || (row.step as number) < 1) {
      return [prefix + 'row ' + i + ' lacks positive integer t/step']
    }
    const tick = row.t as number, step = row.step as number
    if (step <= prevStep) return [prefix + 'row ' + i + ' step ' + step + ' does not advance past ' + prevStep]
    if (step - prevStep > MAX_IDLE_STEPS + 1) {
      problems.push(prefix + 'row ' + i + ' idle step gap ' + (step - prevStep) + ' exceeds ' + (MAX_IDLE_STEPS + 1))
    }
    if (step > endSteps) problems.push(prefix + 'row ' + i + ' step ' + step + ' exceeds end.steps ' + endSteps)
    if (tick <= prevT) return [prefix + 'row ' + i + ' tick ' + tick + ' does not advance past ' + prevT]
    if (tick - prevT > maxStepTicks) {
      problems.push(prefix + 'row ' + i + ' skipped ticks (' + prevT + ' -> ' + tick + ', max ' + maxStepTicks + ' per step)')
    }
    if (isObject(row.v)) Object.assign(state, row.v)
    const nextWatched = watchedTuple(state)
    if (nextWatched !== prevWatched) {
      const requiredEnd = Math.min(endSteps, prevStep + 1 + WATCH_STEPS)
      if (step <= requiredEnd) watchWindows.push([step, requiredEnd])
      prevWatched = nextWatched
    }
    const zoneVal = state.s3k_zone_index === undefined ? null : Number(state.s3k_zone_index)
    parsedRows.push({t: tick, step, prevStep, zone: Number.isSafeInteger(zoneVal) ? zoneVal : null})
    rowByStep.set(step, tick)
    prevT = tick
    prevStep = step
  }

  if (parsedRows.length) {
    const lastRow = parsedRows[parsedRows.length - 1]
    if (endTicks !== lastRow.t) problems.push(prefix + 'end ticks ' + endTicks + ' differs from last row tick ' + lastRow.t)
    if (endSteps !== lastRow.step) problems.push(prefix + 'end steps ' + endSteps + ' differs from last row step ' + lastRow.step)
    if (endTicks < tape.input.ticks) problems.push(prefix + 'stopped at tick ' + endTicks + ' of ' + tape.input.ticks)
    if (endTicks >= tape.input.ticks + maxStepTicks) {
      problems.push(prefix + 'overran tape ticks (' + endTicks + ' vs ' + tape.input.ticks + ', max ' + maxStepTicks + ' per step)')
    }
    if (parsedRows.length >= 2 && parsedRows[parsedRows.length - 2].t >= tape.input.ticks) {
      problems.push(prefix + 'continued recording rows past tape end (' + parsedRows[parsedRows.length - 2].t + ' >= ' + tape.input.ticks + ')')
    }
  }

  if (endSamples !== trace.canvases.length) {
    problems.push(prefix + 'samples count ' + endSamples + ' differs from ' + trace.canvases.length + ' canvases')
  }
  const canvasSteps = new Set<number>()
  let prevCanvasStep = 0, prevCanvasTick = 0, rowCursor = -1
  for (let i = 0; i < trace.canvases.length; i++) {
    if (typeof trace.canvases[i] !== 'string') return [prefix + 'canvas ' + i + ' is not a string']
    let entry: unknown
    try { entry = JSON.parse(trace.canvases[i]) } catch { return [prefix + 'canvas ' + i + ' is not valid JSON'] }
    if (!Array.isArray(entry) || entry.length !== 4 ||
        !Number.isSafeInteger(entry[0]) || entry[0] < 1 ||
        !Number.isSafeInteger(entry[1]) || entry[1] < 0 ||
        typeof entry[2] !== 'boolean' || typeof entry[3] !== 'string' || !HEX16.test(entry[3])) {
      return [prefix + 'canvas ' + i + ' has invalid sample tuple']
    }
    const [step, tick, ended] = entry as [number, number, boolean, string]
    if (step <= prevCanvasStep) return [prefix + 'canvas ' + i + ' step ' + step + ' does not advance past ' + prevCanvasStep]
    if (step > endSteps) problems.push(prefix + 'canvas ' + i + ' step ' + step + ' exceeds end.steps ' + endSteps)
    if (tick < prevCanvasTick) return [prefix + 'canvas ' + i + ' tick ' + tick + ' moves backwards from ' + prevCanvasTick]
    if (tick > endTicks) problems.push(prefix + 'canvas ' + i + ' tick ' + tick + ' exceeds end.ticks ' + endTicks)
    while (rowCursor + 1 < parsedRows.length && parsedRows[rowCursor + 1].step <= step) rowCursor++
    const latestRow = rowCursor >= 0 ? parsedRows[rowCursor] : null
    if (ended) {
      if (!latestRow || latestRow.step !== step || latestRow.t !== tick) {
        problems.push(prefix + 'canvas ' + i + ' ended sample (' + step + ', ' + tick + ') does not match any row')
      }
    } else {
      if (rowByStep.has(step)) problems.push(prefix + 'canvas ' + i + ' tickless sample lands on ticking step ' + step)
      const expectedTick = latestRow ? latestRow.t : 0
      if (tick !== expectedTick) {
        problems.push(prefix + 'canvas ' + i + ' tickless sample tick ' + tick + ' differs from latest row tick ' + expectedTick)
      }
    }
    canvasSteps.add(step)
    prevCanvasStep = step
    prevCanvasTick = tick
  }

  let missingPeriodic = 0, firstPeriodic: ParsedRowMeta | null = null
  for (const row of parsedRows) {
    if (row.t % SAMPLE_EVERY === 0 && !canvasSteps.has(row.step)) {
      missingPeriodic++
      firstPeriodic ??= row
    }
  }
  if (missingPeriodic > 0 && firstPeriodic) {
    problems.push(prefix + 'missing ' + missingPeriodic + ' required periodic canvas samples (first at tick ' + firstPeriodic.t + ', step ' + firstPeriodic.step + ')')
  }

  let missingWatch = 0, firstWatchStep = -1
  for (const [start, finish] of mergeIntervals(watchWindows)) {
    for (let step = start; step <= finish; step++) {
      if (!canvasSteps.has(step)) {
        missingWatch++
        if (firstWatchStep < 0) firstWatchStep = step
      }
    }
  }
  if (missingWatch > 0) {
    problems.push(prefix + 'missing ' + missingWatch + ' required watched-transition canvas samples (first at step ' + firstWatchStep + ')')
  }

  if (options.loader === 'late') {
    problems.push(...validateLateEvidence(end.late, tape, initial.v, parsedRows, endSteps, prefix))
  }
  return problems
}

function collectMapDeltas(
  index: number,
  rowA: State | undefined,
  rowB: State | undefined,
  stateA: State,
  stateB: State,
): NamedDelta[] {
  const keys = index === 0
    ? differingKeys(stateA, stateB)
    : [...new Set([...Object.keys(rowA ?? {}), ...Object.keys(rowB ?? {})])]
      .filter(key => !Object.is(rowA?.[key], rowB?.[key]) || !Object.is(stateA[key], stateB[key]))
      .sort()
  return keys.map(name => ({
    name,
    a: stateA[name],
    b: stateB[name],
    ...(Object.is(stateA[name], stateB[name]) ? {converged: true} : {}),
  }))
}

function formatRowSummary(delta: RowStateDelta, count: number): string {
  const names = [
    ...delta.vars.map(({name, a, b}) => name + ' ' + JSON.stringify(a) + ' / ' + JSON.stringify(b)),
    ...delta.lists.map(({name}) => name + ' (list)'),
    ...delta.looks.map(({name}) => name + ' (look)'),
    ...delta.fields.map(({name}) => FIELD_LABELS[name] ?? name),
  ]
  const tick = delta.tick[0] ?? delta.tick[1] ?? 0
  return count + ' rows differ, first at tick ' + tick + ': ' + names.slice(0, 20).join(', ') +
    (names.length > 20 ? ' & ' + (names.length - 20) + ' more' : '')
}

// walk every row of both traces & record ALL unexpected state deltas without truncation
export function compareRowsDetailed(a: Trace, b: Trace): {differences: string[], rows: RowStateDelta[], end: EndDelta[]} {
  const linesA = [a.initial, ...a.rows], linesB = [b.initial, ...b.rows]
  const varsA: State = {}, varsB: State = {}, listsA: State = {}, listsB: State = {}, looksA: State = {}, looksB: State = {}
  const rowDeltas: RowStateDelta[] = [], endDeltas: EndDelta[] = [], found: string[] = []
  const maxLen = Math.max(linesA.length, linesB.length)
  for (let i = 0; i < maxLen; i++) {
    const lineA = linesA[i], lineB = linesB[i]
    const rowA = lineA === undefined ? null : JSON.parse(lineA, restore)
    const rowB = lineB === undefined ? null : JSON.parse(lineB, restore)
    if (rowA?.v) Object.assign(varsA, rowA.v)
    if (rowB?.v) Object.assign(varsB, rowB.v)
    if (rowA?.l) Object.assign(listsA, rowA.l)
    if (rowB?.l) Object.assign(listsB, rowB.l)
    if (rowA?.q) Object.assign(looksA, rowA.q)
    if (rowB?.q) Object.assign(looksB, rowB.q)
    if (lineA === lineB) continue
    const missing: 'a' | 'b' | null = !rowA ? 'a' : !rowB ? 'b' : null
    const vars = missing ? collectMissingMap(rowA?.v, rowB?.v, missing) : collectMapDeltas(i, rowA?.v, rowB?.v, varsA, varsB)
    const lists = missing ? collectMissingMap(rowA?.l, rowB?.l, missing) : collectMapDeltas(i, rowA?.l, rowB?.l, listsA, listsB)
    const looks = missing ? collectMissingMap(rowA?.q, rowB?.q, missing) : collectMapDeltas(i, rowA?.q, rowB?.q, looksA, looksB)
    const fields = ['t', 'step', 'r', 'p']
      .filter(key => !Object.is(rowA?.[key], rowB?.[key]))
      .map(name => ({name, a: rowA?.[name], b: rowB?.[name]}))
    rowDeltas.push({
      index: i,
      tick: [rowA ? (rowA.t ?? 0) : null, rowB ? (rowB.t ?? 0) : null],
      step: [rowA ? (rowA.step ?? 0) : null, rowB ? (rowB.step ?? 0) : null],
      missing, vars, lists, looks, fields,
    })
  }
  const paired = rowDeltas.filter(delta => delta.missing === null)
  if (paired.length) found.push(formatRowSummary(paired[0], paired.length))
  if (linesA.length !== linesB.length) {
    found.push('row count ' + a.rows.length + ' / ' + b.rows.length)
    endDeltas.push({name: 'rows', a: a.rows.length, b: b.rows.length})
  }
  for (const key of ['steps', 'ticks', 'storage'] as const) {
    if (a.end[key] !== b.end[key]) {
      found.push(key + ' ' + a.end[key] + ' / ' + b.end[key])
      endDeltas.push({name: key, a: a.end[key], b: b.end[key]})
    }
  }
  return {differences: found, rows: rowDeltas, end: endDeltas}
}

function collectMissingMap(a: State | undefined, b: State | undefined, missing: 'a' | 'b'): NamedDelta[] {
  const present = (missing === 'a' ? b : a) ?? {}
  return Object.keys(present).sort().map(name => ({
    name,
    a: missing === 'a' ? undefined : present[name],
    b: missing === 'b' ? undefined : present[name],
  }))
}

export function compareCanvases(a: Trace, b: Trace): {differences: string[], canvas: CanvasDifference | null} {
  const [rowsA, rowsB] = [a, b].map(trace => trace.canvases.map(line => JSON.parse(line)))
  const place = ([step, tick, ended]: any[]) => 'step ' + step + ' (tick ' + tick + (ended ? '' : ', no tick ran') + ')'
  const moved = rowsA.findIndex((row, i) => !rowsB[i] || row[0] !== rowsB[i][0] || row[1] !== rowsB[i][1] || row[2] !== rowsB[i][2])
  if (moved >= 0 || rowsA.length !== rowsB.length) {
    return {
      differences: ['the sides sampled different steps: ' + rowsA.length + ' / ' + rowsB.length + ' canvases, first apart at ' + (rowsA[moved] ? place(rowsA[moved]) : 'the end')],
      canvas: null,
    }
  }
  const apart = rowsA.map((row, i) => [row, rowsB[i]]).filter(([left, right]) => left[3] !== right[3])
  if (!apart.length) return {differences: [], canvas: null}
  const [[left, right]] = apart
  return {
    differences: [apart.length + ' of ' + rowsA.length + ' canvases differ, first at ' + place(left)],
    canvas: {step: left[0], tick: left[1], ended: Boolean(left[2]), a: left[3], b: right[3], count: apart.length, pixels: null},
  }
}

export function compareInventories(a: string[], b: string[]): string[] {
  const apart = a.flatMap((line, i) => line === b[i] ? [] : [i])
  const found = a.length === b.length ? [] : ['costume count ' + a.length + ' / ' + b.length]
  return apart.length ? [...found, apart.length + ' costumes differ, first ' + a[apart[0]] + ' / ' + b[apart[0]]] : found
}

// a tape passes only when it did something on both sides & they agree on all of it
export function judge(
  a: Trace,
  b: Trace,
  tape: TapeRecord,
  owners: Map<string, string>,
  options: JudgeOptions = {},
): Verdict {
  const {steps, ticks, samples, drawn} = a.end
  const faults: string[] = [
    ...validateTraceIntegrity(a, tape, 'a', {refresh: options.refresh, loader: options.aLoader}),
    ...validateTraceIntegrity(b, tape, 'b', {refresh: options.refresh, loader: options.bLoader}),
  ]
  const wanted = wantedExpectCount(tape)
  const expects = [a, b].map(trace => checkExpects(trace, tape))
  for (const [i, trace] of [a, b].entries()) {
    const side = 'side ' + 'ab'[i] + ' '
    for (const [name, count] of Object.entries({
      steps: trace.end.steps, ticks: trace.rows.length,
      'canvas samples': trace.canvases.length, 'drawn costumes': trace.end.drawn.length,
    })) if (!count) faults.push(side + 'has no ' + name)
    if (picturesOf(trace) === 1) faults.push(side + 'drew one unchanging picture')
    if (trace.end.ticks < tape.input.ticks) faults.push(side + 'stopped at tick ' + trace.end.ticks + ' of ' + tape.input.ticks)
    if (!expects[i].checked || expects[i].checked !== wanted) faults.push(side + 'checked ' + expects[i].checked + ' of ' + wanted + ' expected values')
  }
  const rowDiff = compareRowsDetailed(a, b)
  const canvases = compareCanvases(a, b)
  const missed = expects.flatMap(({messages}, i) =>
    messages.length ? ['side ' + 'ab'[i] + ' missed ' + messages.length + ' expected values: ' + messages.slice(0, 5).join('; ')] : [])
  const late = a.end.late || b.end.late ? {
    ...(a.end.late ? {a: a.end.late} : {}),
    ...(b.end.late ? {b: b.end.late} : {}),
  } : undefined
  return {
    tape: tape.id, steps, ticks, samples, pictures: picturesOf(a),
    expects: expects.map(({checked, misses}) => checked - misses.length),
    wantedExpects: wanted,
    costumes: drawn.length,
    zoneCostumes: drawn.filter(({sprite}) => owners.has(sprite)).length,
    msPerKilotick: [a, b].map(({end}) => end.ticks > 0 ? Math.round(end.ms / end.ticks * 1000) : 0),
    faults: [...new Set(faults)],
    differences: [...missed, ...rowDiff.differences, ...canvases.differences],
    stateDeltas: {rows: rowDiff.rows, end: rowDiff.end, expects: {a: expects[0].misses, b: expects[1].misses}},
    canvas: canvases.canvas,
    ...(late ? {late} : {}),
  }
}

// the terrain costume most seen on side a, which side b then draws blank
export function pickTerrain(trace: Trace, owners: Map<string, string>): Drawn {
  const [picked] = trace.end.drawn.filter(({sprite, samples}) => owners.has(sprite) && /terrain|foreground/i.test(sprite) && samples)
    .sort((a, b) => b.samples * b.area - a.samples * a.area)
  if (!picked) throw new Error(trace.tape + ' sampled no canvas w/ zone terrain on it, so nothing can be withheld')
  const firstSample = Math.min(...trace.end.drawn.filter(({art, samples}) => art === picked.art && samples).map(entry => entry.firstSample!))
  return {...picked, firstSample}
}

export function differingPixels(a: Pixels, b: Pixels): number {
  const [left, right] = [a, b].map(({data}) => Buffer.from(data, 'base64'))
  if (left.length !== right.length) throw new Error('Paired canvas frames have different byte lengths: ' + left.length + ' / ' + right.length)
  let count = 0
  for (let i = 0; i < left.length; i += 4) if (left.compare(right, i, i + 4, i, i + 4)) count++
  return count
}

// why the negative control proves nothing, or null when only the pictures showed the blank image
export function controlProblem({verdicts, inventory, withheld}: SemanticOutcome): string | null {
  if (verdicts.length !== 1 || !withheld) return 'negative control requires exactly one tape with withheld art'
  const {canvas, faults, differences, stateDeltas} = verdicts[0]
  if (inventory.length || faults.length) return 'the run was unsound before the blank image counted'
  if (!canvas) return 'no canvas differs'
  if (differences.length !== 1 || stateDeltas.rows.length || stateDeltas.end.length ||
      stateDeltas.expects.a.length || stateDeltas.expects.b.length) return 'more than the canvases differs'
  if (canvas.step < withheld.firstSample!) return 'the canvases part at step ' + canvas.step + ', before the image is drawn'
  if (canvas.note) return canvas.note
  if (canvas.paired && (!canvas.paired.a.pngFile || !canvas.paired.b.pngFile)) return 'paired canvas frames were not both captured'
  if (canvas.differing !== undefined && canvas.differing <= 0) return 'paired canvas frames had no differing pixels'
  return null
}

// validate every semantic pass criterion for a completed group or full aggregate run
export function validateSemanticPass(input: {
  expectedTapeIds: string[]
  outcome: SemanticOutcome
  withhold: boolean
  requireZoneCostumes: boolean
}): {ok: boolean, exitCode: 0 | 1 | 2, problems: string[]} {
  const {expectedTapeIds, outcome, withhold, requireZoneCostumes} = input
  const {verdicts, inventory, costumes} = outcome
  const actualIds = verdicts.map(verdict => verdict.tape)
  if (actualIds.length !== expectedTapeIds.length || actualIds.some((id, i) => id !== expectedTapeIds[i])) {
    return {ok: false, exitCode: 2, problems: ['verdicts do not cover the exact requested tapes in order']}
  }
  if (!(Number.isSafeInteger(costumes) && costumes > 0)) {
    return {ok: false, exitCode: 2, problems: ['no costumes were inventoried']}
  }
  if (withhold) {
    const problem = controlProblem(outcome)
    return problem ? {ok: false, exitCode: 1, problems: [problem]} : {ok: true, exitCode: 0, problems: []}
  }
  const faults = verdicts.flatMap(verdict => verdict.faults.map(msg => verdict.tape + ': ' + msg))
  if (faults.length) return {ok: false, exitCode: 2, problems: faults}
  if (requireZoneCostumes && !verdicts.some(verdict => verdict.zoneCostumes > 0)) {
    return {ok: false, exitCode: 2, problems: ['No tape drew a zone\'s costume']}
  }
  const diffs: string[] = [...inventory]
  for (const verdict of verdicts) {
    if (verdict.expects.length !== 2 || verdict.expects.some(count => count !== verdict.wantedExpects)) {
      diffs.push(verdict.tape + ': expected assertions unmet')
    }
    for (const line of verdict.differences) diffs.push(verdict.tape + ': ' + line)
    if (verdict.canvas && !verdict.differences.length) diffs.push(verdict.tape + ': canvas differs')
    if (!verdict.differences.length && (verdict.stateDeltas.rows.length || verdict.stateDeltas.end.length ||
        verdict.stateDeltas.expects.a.length || verdict.stateDeltas.expects.b.length)) {
      diffs.push(verdict.tape + ': state deltas recorded')
    }
  }
  return diffs.length ? {ok: false, exitCode: 1, problems: diffs} : {ok: true, exitCode: 0, problems: []}
}
