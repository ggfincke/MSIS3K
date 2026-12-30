// tools/replay/web-parity-diff.ts
// trace/inventory validation, full state delta recording, canvas comparison & semantic pass adjudication

import {zones} from '../../web/maps.ts'
import {KEY_LAYOUTS, PROFILES, VIEW} from '../core/engine.mjs'
import {checkSamples} from '../gate/sk-controls.ts'
import {exactJson, restore} from './observe-core.mjs'
import type {Drawn, Finish, GlInfo, Loader, Pixels, TapeInput} from './web-parity-browser.ts'
import {
  LATE_ZONES, MIN_LATE_BLANK_COSTUMES, presetZoneAtTick, type LateEvidence, type ZoneWait,
} from './web-parity-late.ts'
import type {GlMode} from './web-parity-plan.ts'
import {
  assertSkEvidence, assertSkMap, assertSkSlotValues, deferredCommit, SK_FIRST, SK_HANDOFFS, SK_PARITY_FIELDS, SK_RESETS, SK_SAMPLED,
  skArrivalValue, skCanonicalInt, skClearedFlag, skCrossMapValid, skEntryMap, skGated, skInitialMap, skIntField, skOpenedStep, skSlotClockAt,
  skFrameResets, skPolledValue, skPollPositions, skResetAct, skRespawned, skSlotResets, skWaitWrites,
  type SkEvidence, type SkRoute, type SkSample, type SkState, type SkTick, type SkTransfer,
} from './sk-replay.ts'

export const SAMPLE_EVERY = 7
export const WATCHED_VARS = ['s3k_zone_index', 's3k_act', 'mode'] as const
export const WATCH_STEPS = 120
export const MAX_IDLE_STEPS = 1000
export const MAX_FRAME_TICKS = PROFILES.turbowarpHfr.maxFrameTicks

export interface TraceValidationOptions {
  refresh?: number
  loader?: Loader
  archiveSha256?: string
}

export interface JudgeOptions {
  refresh?: number
  aLoader?: Loader
  bLoader?: Loader
  aArchiveSha256?: string
  bArchiveSha256?: string
}

export type State = Record<string, unknown>

export interface SkControls {
  sha256: string
  pairs: Array<{first: number, second: number, release: number, button: number}>
}

export interface TapeRecord {
  id: string
  sk?: SkRoute
  controls?: SkControls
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
  name: 'steps' | 'ticks' | 'storage' | 'rows' | 'assertions' | 'sk'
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
const HEX64 = /^[0-9a-f]{64}$/
const SOFTWARE_RENDERER = /swiftshader|llvmpipe|softpipe|software|basic render driver/i
const FIELD_LABELS: Record<string, string> = {t: 'tick number', step: 'step number', r: 'visible sprites', p: 'picture'}

const isObject = (value: unknown): value is State => typeof value === 'object' && value !== null && !Array.isArray(value)
const differingKeys = (a: State = {}, b: State = {}) =>
  [...new Set([...Object.keys(a), ...Object.keys(b)])].filter(key => !Object.is(a[key], b[key])).sort()
const watchedTuple = (state: State) => exactJson(WATCHED_VARS.map(name => state[name]))
// engine/game.py _interpolation & zone blend declarations: the only scalars hfr_blend swaps
const BLENDED_SCALARS = new Set([
  'camera_x', 'camera_y', 'player_x', 'player_y', 'obj_player_anchor_x', 'obj_player_anchor_y',
  'target_x', 'target_y', 's3k_water_visual_y', 's3k_p2_player_x', 's3k_p2_player_y',
  'aiz_fg1', 'aiz_ship_draw_x', 'aiz_ship_draw_y',
  's3k_wall_offset',
  'mgz2_bg_fly_x', 'mgz_capsule_x', 'mgz_capsule_y', 'mgz_button_y', 'mgz_zoom_x', 'mgz_zoom_y',
  'cnz_tails_x', 'cnz_tails_y', 'cnz_bg_offset',
  'icz_entry_board_x', 'icz_entry_board_y', 'icz_entry_snow_offset',
  'fbz_hull_x', 'fbz_hull_y', 'fbz_body_x', 'fbz_body_y', 'fbz_left', 'fbz_right', 'fbz_angle',
  'lrz_lava', 'lrz_current',
  'dez_boss_x', 'dez_boss_y',
  'ddz_hull_x', 'ddz_hull_y', 'ddz_wreck_x', 'ddz_wreck_y', 'ddz_sky',
])
const DERIVED_BLENDED = new Set(['hcz_bg2_y', 'hcz_bg2_first_strip'])
const encodeScalar = (value: unknown) => typeof value === 'number' ? value : String(value)
const isZeroScalar = (value: unknown) => Object.is(value, 0) || value === '0'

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
  if (!(state.hfr_swapped === 1 || state.hfr_swapped === '1') || !Object.hasOwn(state, own)) return state[name]
  if (DERIVED_BLENDED.has(name)) return state[own]
  if (!BLENDED_SCALARS.has(name) || !Object.hasOwn(state, blend)) return state[name]
  return Object.is(state[blend], state[name]) ? state[own] : state[name]
}

export function wantedExpectCount(tape: TapeRecord): number {
  return Object.values(tape.expect).flatMap(names => Object.keys(names)).length
}

function resolveFirstSlot(
  entry: unknown,
  tick: number,
  step: number,
  expected: State,
  context: {sk?: SkEvidence, tape: TapeInput, previousState?: State, frameTicks: unknown},
): {values?: State, reason?: string} {
  const {sk, tape, previousState} = context
  if (!sk || !Array.isArray(sk.ticks)) {
    return {reason: 'missing scoped replay evidence for first-slot assertion at tape tick ' + tick}
  }
  if (!isObject(entry) || entry.t !== tick || entry.step !== step || typeof entry.values !== 'string' ||
      ![entry.tick, entry.frame, entry.sample].every(value => Number.isSafeInteger(value) && Number(value) > 0)) {
    return {reason: 'missing first-slot assertion at tape tick ' + tick}
  }
  const simTick = Number(entry.tick), frame = Number(entry.frame), sample = Number(entry.sample)
  const sim = sk.ticks[simTick - 1], next = sk.ticks[simTick]
  if (!sim || !next || sim.tick !== simTick || sim.frame !== frame || sim.sample !== sample ||
      ![sim.slot, sim.due, sim.step, sim.tapeTick].every(Number.isSafeInteger) ||
      sim.slot < 1 || sim.slot >= sim.due || sim.paidStep !== step || sim.tapeTick + (step - sim.step) !== tick ||
      next.frame !== frame || next.slot !== sim.slot + 1 || next.step !== step || next.tapeTick !== tick + 1) {
    return {reason: 'unbound first-slot assertion timing at tape tick ' + tick}
  }
  let values: unknown
  try { values = JSON.parse(entry.values, restore) }
  catch { return {reason: 'invalid first-slot assertion JSON at tape tick ' + tick} }
  if (!isObject(values)) return {reason: 'invalid first-slot assertion values at tape tick ' + tick}
  try {
    const clock = skSlotClockAt(sk, simTick)
    if (!clock) return {reason: 'unbound first-slot clock at tape tick ' + tick}
    // a later slot can cap or reset the same frame. otherwise the row still holds the raw clamp value
    const capStep = sk.frames[frame - 1].capStep
    if (sim.due === 4 && (capStep === undefined || capStep > step) && Object.hasOwn(values, 'hfr_frame_ticks') &&
        !Object.is(values.hfr_frame_ticks, context.frameTicks)) {
      return {reason: 'first-slot clamp type disagrees with frame at tape tick ' + tick}
    }
    assertSkSlotValues(sim, Object.keys(expected), values, {
      step, previousState, initialFlags: sk.ticks[0].before, nextFlags: next.before,
      localFrame: clock.localFrame,
      localPaid: clock.localPaid,
      events: tape.events, tapeTicks: tape.ticks,
    })
  }
  catch (error) { return {reason: (error as Error).message} }
  return {values}
}

export function checkExpects(trace: Trace, tape: TapeRecord): {checked: number, misses: ExpectMiss[], messages: string[]} {
  const state: State = JSON.parse(trace.initial, restore).v
  const misses: ExpectMiss[] = [], messages: string[] = []
  let checked = 0, previous = 0, slot = 0
  function check(tick: number, values: State, midFrame = false) {
    for (const [name, wanted] of Object.entries(tape.expect[tick] ?? {})) {
      checked++
      const actual = midFrame || (tape.sk && !BLENDED_SCALARS.has(name)) ? values[name] : settled(values, name)
      if (!Object.is(actual, wanted)) {
        misses.push({tick, name, actual, expected: wanted})
        messages.push('tick ' + tick + ' ' + name + ' is ' + JSON.stringify(actual) + ', expected ' + JSON.stringify(wanted))
      }
    }
  }
  for (const [index, line] of trace.rows.entries()) {
    let row: any
    try { row = JSON.parse(line, restore) } catch { row = null }
    // the integrity check names the fault. an unread row's expectations stay unchecked
    if (typeof row !== 'object' || !Number.isSafeInteger(row?.t)) {
      messages.push('row ' + index + ' is malformed')
      continue
    }
    if (tape.sk && row.t > previous + 1) {
      for (let mid = previous + 1; mid < row.t; mid++) {
        const expected = tape.expect[mid]
        if (!expected) continue
        const first = resolveFirstSlot(trace.end.assertions?.[slot++], mid, row.step, expected, {
          sk: trace.end.sk, tape: tape.input, previousState: state,
          frameTicks: row.v?.hfr_frame_ticks ?? state.hfr_frame_ticks,
        })
        if (first.values) check(mid, first.values, true)
      }
    }
    Object.assign(state, row.v)
    check(row.t, state)
    previous = row.t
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
  rawZone: unknown
  act: number
  rawAct: unknown
  mode: unknown
  carry: number
  rawCarry: unknown
  zoneAct: number
  character: number
  hfrTick: number
  rawHfrTick: unknown
  hfrFrame: number
  rawHfrFrame: unknown
  hfrFrameTicks: number | null
  rawHfrFrameTicks: unknown
  rawHfrSwapped: unknown
  probeState?: State
}

const parseScalarInt = (value: unknown): number =>
  typeof value === 'number' || (typeof value === 'string' && value !== '') ? Number(value) : NaN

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

// reconstruct ownership from row deltas, independently of the probe's transfer log.
// carry only masks the outgoing act during a real cross-zone handoff before the new clock starts
function scopedMapProblems(
  tape: TapeRecord,
  initial: State,
  rows: ParsedRowMeta[],
  waits: ZoneWait[] | null,
  transfers: unknown,
  sk?: SkEvidence,
): string[] {
  if (!Array.isArray(transfers)) return ['missing scoped map transfers']
  const problems: string[] = []
  const initialCarry = initial.s3k_zone_carry === undefined ? 0 : parseScalarInt(initial.s3k_zone_carry)
  if (initialCarry !== 0) problems.push('unexpected initial s3k_zone_carry')
  // the last slot can cross after a menu selection in an earlier slot of the same step
  const simSteps = sk ? new Map(sk.ticks.map(row => [row.step, row])) : null
  const handoff = SK_HANDOFFS.includes(tape.id)
  let zone = tape.sk!.zone, act = skInitialMap(zone, tape.input), mode = initial.mode
  let liveAct = parseScalarInt(initial.s3k_act)
  assertSkMap(zone, act, handoff)
  let transferIndex = 0, waitIndex = 0, lastTick = 0
  let carrying = false
  let lingerAct: number | null = null
  function checkWait(fromZone: number | null, step: number, tick: number) {
    if (!waits) return
    const wait = waits[waitIndex++]
    if (!wait || wait.kind !== (fromZone === null ? 'entry' : 'handoff') || wait.fromZone !== fromZone ||
        wait.zone !== zone || wait.act !== act || wait.step !== step || wait.tick !== tick) {
      problems.push('missing map art check for ' + zone + '/' + act + ' at step ' + step)
    }
  }
  checkWait(null, 0, 0)
  for (const row of rows) {
    if (row.zone === null || typeof row.mode !== 'string' || !Number.isSafeInteger(row.act)) {
      return [...problems, 'missing scoped map state at step ' + row.step]
    }
    const fromZone = zone
    const priorArt = act
    const cross = row.zone !== zone
    const outgoing = simSteps?.get(row.step)
    const fromAct = outgoing ? skIntField(outgoing.before, 's3k_act') : liveAct
    if (cross) {
      zone = row.zone
      act = skEntryMap(zone, row.zoneAct, row.character)
      if (!skCrossMapValid(fromAct, act, row.act, row.carry, row.mode, row.hfrFrame === 0)) {
        problems.push('unexpected map or carry at step ' + row.step)
      }
      carrying = row.carry === 1
      lingerAct = carrying && row.mode === 'play' && row.act === fromAct && fromAct !== act ? fromAct : null
    } else {
      if (row.carry === 0) {
        carrying = false
        lingerAct = null
      } else if (carrying && row.carry === 1 && !simSteps?.has(row.step)) {
        if (row.act !== act && row.act !== lingerAct) {
          problems.push('unexpected s3k_act at step ' + row.step)
        }
        if (row.mode !== 'play' || row.act === act) lingerAct = null
      } else {
        problems.push('unexpected s3k_zone_carry at step ' + row.step)
        carrying = false
        lingerAct = null
      }
      if (row.mode === 'play' && !(lingerAct !== null && row.act === lingerAct)) {
        act = row.act
      }
    }
    if (cross || act !== priorArt) checkWait(fromZone, row.step, row.t)
    // restart + quit can retire an arena while its art stays up. the last slot owns the change
    const beforeMode = outgoing?.before.mode ?? mode
    const active = beforeMode === 'play' || beforeMode === 'pause' || beforeMode === 'clear'
    const local = active && row.act !== fromAct && (outgoing || row.mode === 'play' && !carrying)
    if (cross || local) {
      const destination = cross ? act : row.act
      const change = transfers[transferIndex++]
      const simTick = isObject(change) ? Number(change.tick) : NaN
      const probeRow = sk?.ticks[simTick - 1]
      const probeTransfer = sk?.transfers[transferIndex - 1]
      const validIdentity = sk
        ? Boolean(probeRow && probeTransfer && change.frame === probeRow.frame && change.slot === probeRow.slot &&
            change.due === probeRow.due && exactJson(change) === exactJson(probeTransfer))
        : Boolean(isObject(change) && Number.isSafeInteger(change.frame) && Number(change.frame) >= 1 &&
            Number(change.frame) <= row.step && Number.isSafeInteger(change.slot) && Number(change.slot) >= 1 &&
            Number.isSafeInteger(change.due) && Number(change.slot) <= Number(change.due))
      if (!isObject(change) || change.step !== row.step || change.zone !== zone || change.act !== destination ||
          change.fromZone !== fromZone || change.fromAct !== fromAct || !Number.isSafeInteger(change.tick) ||
          simTick <= lastTick || simTick > row.t || !validIdentity) {
        problems.push('missing scoped map transfer for ' + zone + '/' + destination + ' at step ' + row.step)
      } else lastTick = simTick
    }
    liveAct = row.act
    mode = row.mode
  }
  if (transferIndex !== transfers.length || (waits && waitIndex !== waits.length)) {
    problems.push('unmatched scoped transfers or waits')
  }
  return problems
}

// between the engine's own writes a scalar keeps its last row's value & type, unless the tape or a physical read sets it
function carriedValue(key: string, prior: ParsedRowMeta, written: SkState, read?: SkSample): unknown {
  if (read && SK_SAMPLED.includes(key) && Object.hasOwn(read.physical, key)) return encodeScalar(read.physical[key])
  return Object.hasOwn(written, key) ? encodeScalar(written[key]) : prior.probeState?.[key]
}

interface RowContext {
  row: ParsedRowMeta
  prior?: ParsedRowMeta
  // the last row before the first tick, which still shows the clears made at boot
  boot?: ParsedRowMeta
  // the step's last read of the physical controls
  read?: SkSample
}

// match the resets in this step to their slots. a resumed step may start without a new frame poll
function waitPollSlots(sim: SkTick, evidence: SkEvidence, read: SkSample | undefined) {
  const ticks = evidence.ticks.slice(sim.tick - sim.slot, sim.tick).filter(tick => tick.step === sim.step)
  const first = ticks[0].slot === 1
  if (first && !read) return []
  const resets: SkSample[] = []
  for (let i = (read?.sample ?? 0) - 1; i >= sim.sample; i--) {
    const sample = evidence.samples[i]
    if (sample.step !== sim.step || sample.kind !== 'reset') break
    resets.unshift(sample)
  }
  return skPollPositions(ticks, resets, ticks.length).map(({poll}) => ticks.slice(poll + 1))
}

// each paid slot consumes its cancellation. later writes can replace the sample without another poll
function waitButtons({row, prior, read}: RowContext, ticks: SkTick[], tape: TapeInput) {
  const physical = read?.physical ?? prior?.probeState
  if (!physical) return false
  const writes = ticks.map((tick,i) => skWaitWrites(tape.events, i ? ticks[i-1].tapeTick :
    read ? tick.tapeTick - 1 : prior!.t, tick.tapeTick, tape.ticks))
  if (!read && writes.length && !Object.hasOwn(writes[0], 's3k_input_cancel'))
    writes[0].s3k_input_cancel = Number(physical.s3k_input_cancel ?? 0)
  return SK_SAMPLED.every(key => {
    const value = skPolledValue(key, physical, writes)
    const actual = row.probeState?.[key]
    return value === null ? isZeroScalar(actual) : value !== undefined && Object.is(actual, encodeScalar(value))
  })
}

// stepper applies a step's tape events before the vm resumes. commit and load can resume on different steps
function checkNonCrossingRow(
  {row, prior, boot, read}: RowContext,
  sim: SkTick,
  frame: SkEvidence['frames'][number],
  evidence: SkEvidence,
  tape: TapeInput,
  prefix: string,
): string | null {
  const {step} = row
  const {campaign} = evidence.route
  const initial = evidence.ticks[0].before
  const {after, commit} = sim
  const expected = {...after}
  let cursor = sim.tapeTick
  function applyThrough(through: number) {
    const target = sim.tapeTick + (through - sim.step)
    Object.assign(expected, skWaitWrites(tape.events, cursor, target, tape.ticks))
    cursor = target
  }
  const zone = skIntField(after, 's3k_zone_index')
  const deferred = deferredCommit(zone, skIntField(sim.before, 's3k_act'), after, sim.tick)
  const loading = skIntField(after, 'pending_load') === 1
  // w/o an engine value to name the type, either one is possible here & later rows must keep it
  const cleared = (key: string): 0 | '0' =>
    skClearedFlag(sim, key, tape.events, initial, boot?.probeState, evidence.ticks[sim.tick]?.before) ??
      (typeof row.probeState?.[key] === 'string' ? '0' : 0)
  const loadClear = loading || commit ? cleared('pending_load') : 0
  if (commit && step >= commit.step) {
    applyThrough(commit.step)
    expected.s3k_act = commit.act
    const zero = cleared('s3k_map_pending')
    expected.s3k_map_pending = zero
    // s3k_enter_map runs physics_reset, so these lose any tape write up to its step. it never clears game over
    for (const key of ['s3k_dead', 'obj_boss_controlled', 's3k_super_chord', 's3k_super_active']) {
      const inactive = isZeroScalar(after[key]) || (key === 's3k_super_chord' && after[key] === false)
      expected[key] = inactive && Object.is(row.probeState?.[key], encodeScalar(after[key])) ? after[key] : zero
    }
    // game_init and presentation_init can suspend the campaign before the cap and _load_pass
    if (frame.capStep !== undefined && step >= frame.capStep) {
      applyThrough(frame.capStep)
      expected.pending_load = loadClear
    } else {
      expected.pending_load = loadClear === '0' ? '1' : 1
    }
  } else if (!deferred) {
    if (loading) expected.pending_load = loadClear
    if (skIntField(after, 's3k_map_pending') === 3) {
      expected.s3k_map_pending = cleared('s3k_map_pending')
    }
  }
  applyThrough(step)
  const blendForbidden = sim.paidStep === undefined || step < sim.paidStep || loading || Boolean(commit) ||
    (zone >= SK_FIRST && (sim.before.mode !== 'play' || after.mode !== 'play'))
  const swappedOk = Object.hasOwn(expected, 'hfr_swapped')
    ? Object.is(row.rawHfrSwapped, encodeScalar(expected.hfr_swapped)) : isZeroScalar(row.rawHfrSwapped)
  if (blendForbidden && row.rawHfrSwapped !== undefined && !swappedOk) {
    return prefix + 'scoped hfr_swapped disagrees with frame state at step ' + step
  }
  for (const key of Object.keys(after)) {
    if (!campaign && key === 's3k_zone_index' && row.rawZone === undefined) continue
    if (!row.probeState || !Object.hasOwn(row.probeState, key)) {
      return prefix + 'missing scoped field ' + key + ' at step ' + step
    }
    const actual = row.probeState[key]
    // a capture ending at commit can lack both a cap and a payment to date the load clearance
    if (commit && step === commit.step && frame.capStep === undefined && sim.paidStep === undefined &&
        key === 'pending_load' && Object.is(actual, loadClear)) continue
    if (!Object.is(actual, encodeScalar(expected[key]))) {
      return prefix + 'scoped ' + key + ' disagrees with simulated tick ' + sim.tick + ' at step ' + step
    }
  }
  if (campaign && !Object.hasOwn(after, 's3k_zone_carry') && !isZeroScalar(row.rawCarry)) {
    return prefix + 'scoped s3k_zone_carry disagrees with simulated tick ' + sim.tick + ' at step ' + step
  }
  // bind the first wait row before later rows start using it as their baseline
  // enter_map resets controls after the broadcast waits, before switching to the private act
  if (step === commit?.step && (read?.kind !== 'reset' || read.frame !== sim.frame ||
      !controlRead(read.physical, zone, skIntField(sim.before, 's3k_act'), 'play'))) {
    return prefix + 'invalid arena reset at step ' + step
  }
  if (step === sim.step && (loading || commit || deferred) && zone >= SK_FIRST) {
    const slots = commit?.step === step ? [[]] : waitPollSlots(sim, evidence, read)
    if ((!read && !prior) || !slots.some(ticks => waitButtons({row, prior, read}, ticks, tape)))
      return prefix + 'scoped control reads disagree with physical input at step ' + step
  }
  // the probe's snapshots omit rings & the physical samples, but a load or arena wait leaves both alone
  if (prior && step > sim.step && (loading || commit || deferred)) {
    const written = skWaitWrites(tape.events, prior.t, row.t, tape.ticks)
    // the frame cap clears pending_load alone. the physics reset happened at the commit
    const kept = commit && step === commit.step ? [] : Object.keys(after).filter(key =>
      !(commit && step === frame.capStep && key === 'pending_load'))
    for (const key of ['rings', ...SK_SAMPLED, ...kept]) {
      if (!Object.is(row.probeState?.[key], carriedValue(key, prior, written, read))) {
        return prefix + 'scoped ' + key + ' changed during the wait of simulated tick ' + sim.tick + ' at step ' + step
      }
    }
  }
  return null
}

// _leave_zone clears ownership, pending loads and forms. the destination resets death and game over on entry
const FORM_CLEARS = new Set(['s3k_super_active', 's3k_super_chord'])
function checkCrossingFields(
  row: ParsedRowMeta,
  source: SkTick,
  tape: TapeInput,
  prefix: string,
): string | null {
  const writes = skWaitWrites(tape.events, source.tapeTick, row.t, tape.ticks)
  const fromZone = skIntField(source.before, 's3k_zone_index')
  const clearsMap = skArrivalValue(fromZone, 's3k_map_pending') !== undefined
  for (const [key, value] of Object.entries(source.after)) {
    if (key === 'mode' || key === 's3k_zone_carry' || key === 's3k_act') continue
    const actual = row.probeState?.[key]
    let expected = value
    if (Object.hasOwn(writes, key)) expected = writes[key]
    else if (key === 'pending_load' || (key === 's3k_map_pending' && clearsMap)) {
      const zero = skClearedFlag(source, key, tape.events)
      if (zero === null && isZeroScalar(actual)) continue
      expected = zero ?? 0
    } else if (key === 'obj_boss_controlled' || (fromZone >= SK_FIRST && FORM_CLEARS.has(key)) ||
        (key === 's3k_ddz_active' && zones[fromZone - 1]?.id === 'doomsday')) {
      if (isZeroScalar(actual) || (key === 's3k_super_chord' && value === false && actual === 'false')) continue
      return prefix + 'scoped ' + key + ' was not cleared at crossing step ' + row.step
    }
    if (!Object.is(actual, encodeScalar(expected))) return prefix + 'scoped ' + key + ' disagrees with crossing at step ' + row.step
  }
  return null
}

interface Arrival {
  source: SkTick
  crossing: SkTransfer
  // the outgoing clock's final row, absent when the reset happened on the same step
  departure?: ParsedRowMeta
  // the step where begin_stage opened the stage, if it did
  opened?: number
  // the last row since the reset, or none on the reset's own row
  prior?: ParsedRowMeta
}

function controlRead(physical: SkState, zone: number, act: number, mode: unknown): boolean {
  return physical.mode === mode && skCanonicalInt(physical.s3k_zone_index) === zone &&
    skCanonicalInt(physical.s3k_act) === act && SK_SAMPLED.every(key => typeof physical[key] === 'boolean')
}

// both init and begin_stage read controls while still on the title. the first idle frame polls after the load
function arrivalRead(read: SkSample | undefined, crossing: SkTransfer, step: number, idleMode?: 'title' | 'play'): boolean {
  if (!read || read.step !== step || read.kind !== (idleMode ? 'frame' : 'reset') ||
      read.frame !== crossing.frame + Number(!!idleMode)) return false
  return controlRead(read.physical, crossing.zone, crossing.act, idleMode ?? 'title')
}

const HELD_ACTIONS = ['jump', 'boost', 'left', 'right', 'up', 'down']

// keyboard events take effect per slot. the gamepad extension caches its poll for the entire step
function pollChanged(tick: SkTick, prior: SkTick | undefined, tape: TapeInput): boolean {
  if (!prior) return false
  return tick.step !== prior.step ||
    !!tape.events[tick.tapeTick]?.some(event => event.key ||
      ['opt_pad', 'hfr_web_menu'].some(key => Object.hasOwn(event.set ?? {}, key)) ||
      HELD_ACTIONS.some(key => Object.hasOwn(event.set ?? {}, 's3k_key_' + key)))
}

function sameButtons(a: SkState, b: SkState) {
  return SK_SAMPLED.every(key => {
    const pad = key.replace('sample', 'pad')
    return a[key] === b[key] && a[pad] === b[pad]
  })
}

// disabling the pad writes numeric zero without refreshing the cached buttons
function cachedPads(samples: SkSample[], first: number, end: number) {
  return SK_SAMPLED.every(key => {
    const pad = key.replace('sample', 'pad')
    let cached: boolean | undefined
    for (let i = first; i < end; i++) {
      if (i === first || samples[i].step !== samples[i-1].step) cached = undefined
      const value = samples[i].physical[pad]
      if (typeof value !== 'boolean') continue
      if (cached !== undefined && value !== cached) return false
      cached = value
    }
    return true
  })
}

interface PollContext {
  inputs: ReturnType<typeof inputPolls>
  entryPolls: EntryPoll[]
  initTick?: number
  padSince?: number
  tape: TapeInput
  layoutTick: number
  prior?: ParsedRowMeta
}

function eventsBetween(stream: TapeInput['events'] | undefined, from: number, through: number) {
  if (!stream || through <= from) return []
  if (through === from + 1) return stream[through] ?? []
  return Object.entries(stream).flatMap(([at, list]) => Number(at) > from && Number(at) <= through ? list : [])
}

// tape events use browser names. block arguments use exact TurboWarp names or their first character
const EVENT_KEYS = new Map([
  [' ', 'space'], ['Enter', 'enter'], ['Backspace', 'backspace'], ['Delete', 'delete'],
  ['Shift', 'shift'], ['CapsLock', 'caps lock'], ['ScrollLock', 'scroll lock'], ['Control', 'control'],
  ['Escape', 'escape'], ['Insert', 'insert'], ['Home', 'home'], ['End', 'end'],
  ['PageUp', 'page up'], ['PageDown', 'page down'],
])
const ARROWS = ['Left', 'Up', 'Right', 'Down']
for (const direction of ARROWS) {
  const name = direction.toLowerCase() + ' arrow'
  EVENT_KEYS.set(direction, name)
  EVENT_KEYS.set('Arrow' + direction, name)
}
const BINDING_NAMES = new Set([...EVENT_KEYS.values(), 'any'])

function bindingName(value: unknown) {
  if (typeof value === 'number') {
    if (value >= 48 && value <= 90) return String.fromCharCode(value)
    if (value === 32) return 'space'
    if (Number.isInteger(value) && value >= 37 && value <= 40)
      return EVENT_KEYS.get(ARROWS[value - 37])!
  }
  const name = String(value)
  if (BINDING_NAMES.has(name)) return name
  if (name[0] === ' ') return 'space'
  if (name[0] === '\r') return 'enter'
  if (name[0] === '\u001b') return 'escape'
  return name.charAt(0).toUpperCase()
}

// a new binding reads an already held key, even when that action did not change
function boundKeyMatches(keys: Set<string>, value: unknown, held: boolean) {
  const name = bindingName(value)
  return (name === 'any' ? keys.size > 0 : keys.has(name)) === held
}

function appliedLayout(tick: SkTick) {
  return tick.before.mode === 'options' && (tick.menuReads === 1 ||
    tick.menuReads === undefined && Object.hasOwn(tick.before, 'opt_keys') && Object.hasOwn(tick.after, 'opt_keys') &&
    !Object.is(tick.before.opt_keys, tick.after.opt_keys))
}

// older compact ticks omit menuReads. only applying a layout polls again inside options
function frameLayouts(ticks: SkTick[], samples: SkSample[]) {
  if (!ticks.some(tick => tick.before.mode === 'options' && tick.menuReads === undefined)) return [ticks]
  const first = ticks[0], zone = skIntField(first.before, 's3k_zone_index')
  if (zone < SK_FIRST) return [ticks]
  const resets = skFrameResets(ticks, samples)
  if (!resets) return []
  // two options slots can share one reset. keep only orders that account for every recorded read
  return departureLayouts(ticks).filter(slots => {
    const outgoing = slots.filter(tick => skIntField(tick.after, 's3k_zone_index') === zone || skRespawned(tick))
    return outgoing.length && skPollPositions(outgoing, resets, outgoing.length).length
  })
}


const PRESETS: State[] = KEY_LAYOUTS.map((keys: string[], i: number) =>
  ({opt_keys: i + 1, s3k_key_jump: keys[4], s3k_key_boost: keys[5]}))
const POLL_FIELDS = ['opt_keys', 's3k_key_jump', 's3k_key_boost']

function sameBinding(field: string, a: unknown, b: unknown) {
  if (field === 'opt_keys') return String(a) === String(b) || Number(a) === Number(b)
  return bindingName(a) === bindingName(b)
}

function bindingWrites(tape: TapeInput, from: number, through: number) {
  const writes: State = {}
  for (const {set} of eventsBetween(tape.events, from, through)) {
    for (const field of [...POLL_FIELDS, 'opt_pad', 'hfr_web_menu']) {
      if (set?.[field] !== undefined) writes[field] = set[field]
    }
  }
  return writes
}

// init and the layout menu call s3k_keys_apply. Scratch floors the two list indices separately
function appliedBindings(cursor: unknown): State {
  const value = Number(cursor) || 0
  const offset = (value - 1) * KEY_LAYOUTS[0].length
  const keys = KEY_LAYOUTS.flat()
  return {s3k_key_jump: keys[Math.floor(offset + 5) - 1] ?? '', s3k_key_boost: keys[Math.floor(offset + 6) - 1] ?? ''}
}

// options changes the cursor by one before wrapping it, including after a raw tape write
function layoutSteps(cursor: unknown) {
  return [-1, 1].map(delta => {
    const next = (Number(cursor) || 0) + delta
    const opt_keys = next < 1 ? PRESETS.length : next > PRESETS.length ? 1 : next
    return {opt_keys, ...appliedBindings(opt_keys)}
  })
}

// rows stringify booleans. the flag loads saved options after tick 1, then tape writes win
function optionValue(tape: TapeInput, field: 'opt_keys' | 'opt_pad', through: number, value: unknown) {
  if (value !== 'true' && value !== 'false') return value
  const version = tape.localStorage?.options_version
  const saved = typeof version !== 'object' && Number(version) === 1 ? tape.localStorage?.[field] : undefined
  const raw = bindingWrites(tape, 1, through)[field] ?? saved
  return typeof raw === 'boolean' && String(raw) === value ? raw : value
}

// a menu can toggle the pad but never controls whether the web shell owns it
function padSettings({tape, prior, padSince = 1}: PollContext, tick: SkTick) {
  const through = tick.tapeTick
  const before = prior?.probeState
  const hfr_web_menu = bindingWrites(tape, 0, through).hfr_web_menu ?? before?.hfr_web_menu ?? 0
  const pad = bindingWrites(tape, padSince, through).opt_pad ?? optionValue(tape, 'opt_pad', through, before?.opt_pad)
  return (pad === undefined ? [0, 1] : [pad]).map(opt_pad => ({opt_pad, hfr_web_menu}))
}

// one possible layout and pad setting must explain both actions for the whole frame
function pollOrders(context: PollContext, ticks: SkTick[]) {
  const {tape, prior, layoutTick} = context
  const previous = prior && prior.t >= layoutTick ? prior : undefined
  const start = previous?.t ?? layoutTick
  const earlier = bindingWrites(tape, layoutTick, start)
  const known: State = {}
  for (const name of POLL_FIELDS) {
    const value = previous?.probeState?.[name] ?? earlier[name]
    if (value !== undefined) known[name] = value
  }
  // init reapplies the carried cursor, including non-preset tape values
  const carried = layoutTick === context.initTick ? bindingWrites(tape, 1, layoutTick).opt_keys : undefined
  if (known.opt_keys !== undefined) known.opt_keys = optionValue(tape, 'opt_keys', start, known.opt_keys)
  const presets = carried === undefined || PRESETS.some(state => sameBinding('opt_keys', state.opt_keys, carried))
    ? PRESETS : [...PRESETS, {opt_keys: carried, ...appliedBindings(carried)}]
  // a raw option write moves the cursor without applying the corresponding keys
  const possible = (preset: State, field: string) =>
    earlier[field] !== undefined || known[field] === undefined || sameBinding(field, known[field], preset[field])
  const layouts = presets.filter(preset => possible(preset, 'opt_keys'))
  let initial = layouts.filter(preset => POLL_FIELDS.every(field => possible(preset, field)))
  // retain the known cursor when a legacy row includes a custom key
  if (!initial.length) initial = layouts.length ? layouts : PRESETS
  const first = bindingWrites(tape, start, ticks[0].tapeTick)
  const pads = padSettings(context, ticks[0])
  let paths: State[][] = initial.flatMap(preset => pads.map(pad => [{...preset, ...known, ...first, ...pad}]))
  for (const [i, tick] of ticks.entries()) {
    const writes = i ? bindingWrites(tape, ticks[i-1].tapeTick, tick.tapeTick) : {}
    paths = paths.flatMap(path => {
      const state = {...path.at(-1), ...writes}
      if (appliedLayout(tick)) return layoutSteps(state.opt_keys).map(layout => [...path, {...state, ...layout}])
      if (tick.before.mode !== 'options') return [[...path, state]]
      // older traces omit the selected option. only one row can change per slot
      const choices = [[...path, state], [...path, {...state, opt_pad: 1 - (Number(state.opt_pad) || 0)}]]
      // launch base applies a layout without generating a reset sample
      if (skIntField(tick.before, 's3k_zone_index') < SK_FIRST) {
        for (const layout of layoutSteps(state.opt_keys)) choices.push([...path, {...state, ...layout}])
      }
      return choices
    })
  }
  return paths
}

function matchesBindings(state: State, row: ParsedRowMeta) {
  return [...POLL_FIELDS, 'opt_pad', 'hfr_web_menu'].every(field => {
    const observed = row.probeState?.[field]
    if (observed === undefined) return true
    if (field === 'opt_pad' || field === 'hfr_web_menu') return String(state[field]) === String(observed)
    return sameBinding(field, state[field], observed)
  })
}

// the first tick's inputs precede physical events. later slots update keys immediately but
// their pad changes wait for the next VM step, even when the tick resets input
function inputPolls(tape: TapeInput, rows: ParsedRowMeta[]) {
  type Buttons = Record<string, boolean | number>
  const updates = new Map<number, Buttons>()
  const changes: Array<{step: number, tick: number, name: string, down: boolean}> = []
  const record = (events: TapeInput['events'][string], step: number, tick: number) => {
    for (const {pad, key, down} of events) {
      if (pad) {
        const poll = step + Number(tick > 0)
        updates.set(poll, Object.assign(updates.get(poll) ?? {}, pad.buttons))
      } else if (key) {
        const name = key.length === 1 && key !== ' ' ? key.toUpperCase() : EVENT_KEYS.get(key)
        if (name) changes.push({step, tick, name, down})
      }
    }
  }
  let cursor = 0
  for (const [at, events] of Object.entries(tape.events)) {
    const tick = Number(at)
    while (cursor < rows.length && rows[cursor].t < tick) cursor++
    const prior = rows[cursor - 1]
    if (tick === (prior?.t ?? 0) + 1) record(events, (prior?.step ?? 0) + 1, -1)
    else if (rows[cursor]) record(events, rows[cursor].step, tick)
  }
  for (const [step, events] of Object.entries(tape.physical ?? {})) record(events, Number(step), 0)
  changes.sort((a, b) => a.step - b.step || a.tick - b.tick)
  const held: Buttons = {}
  const polls = [...updates.keys()].sort((a, b) => a - b).map(step => {
    Object.assign(held, updates.get(step))
    return {step, jump: !!(held[1] || held[2]), boost: !!(held[3] || held[4] || held[8])}
  })
  return ({step, tapeTick}: Pick<SkTick, 'step' | 'tapeTick'>) => {
    const keys = new Set<string>()
    for (const event of changes) {
      if (event.step > step || event.step === step && event.tick > tapeTick) break
      if (event.down) keys.add(event.name)
      else keys.delete(event.name)
    }
    return {keys, pad: polls.findLast(entry => entry.step <= step)}
  }
}

interface PollOrder {
  order: State[]
  inputs: Array<ReturnType<PollContext['inputs']>>
}

function matchesPoll(sample: SkState, state: State, {keys, pad}: ReturnType<PollContext['inputs']>) {
  // engine/core/blocks.py wraps variables in boolean sockets with an explicit comparison to 1
  const enabled = pad && Number(state.opt_pad) === 1 && Number(state.hfr_web_menu) !== 1
  return SK_SAMPLED.every(key => {
    const recorded = sample[key.replace('sample', 'pad')]
    const button = enabled && (key === 's3k_sample_jump' ? pad.jump : pad.boost)
    if (recorded !== undefined && (enabled ? recorded !== button : !isZeroScalar(recorded))) return false
    return button ? sample[key] === true : boundKeyMatches(keys, state[key.replace('sample', 'key')], Boolean(sample[key]))
  })
}

function compatiblePoll(a: SkState, b: SkState, last: number, end: number, {order, inputs}: PollOrder) {
  if (last === end) return sameButtons(a, b)
  return matchesPoll(a, order[last+1], inputs[Math.max(last, 0)]) && matchesPoll(b, order[end+1], inputs[end])
}

interface EntryPoll {
  row: ParsedRowMeta
  physical: SkState
  inputs: ReturnType<PollContext['inputs']>
  writes: State
}

// zone init reapplies the saved layout. begin_stage polls again after the awaited broadcasts,
// with any keys or pad settings written while the title was up
function matchesEntry(state: State, polls: EntryPoll[]) {
  for (const [i, poll] of polls.entries()) {
    state = {...state, ...poll.writes}
    if (i === 0) Object.assign(state, appliedBindings(state.opt_keys))
    if (!matchesBindings(state, poll.row) || !matchesPoll(poll.physical, state, poll.inputs)) return false
  }
  return true
}

// resets run inside clock_tick before stage_load waits. keep ambiguous same-step slots separate
function earlierResets(samples: SkSample[], index: number, ticks: SkTick[], zone: number,
  context: PollOrder) {
  // -1 represents the frame poll, just before the first slot
  let positions = [{at: index, last: -1}]
  const source = ticks[ticks.length-1]
  // a respawn can restore a checkpoint that triggers an exit later in the same tick
  const respawn = skRespawned(source)
  const outgoing = respawn ? ticks : ticks.slice(0, -1)
  for (const [i,tick] of outgoing.entries()) {
    const next: typeof positions = []
    for (const path of skSlotResets(tick)) {
      for (const {at, last} of positions) {
        if (path.every((mode, offset) => {
          const read = samples[at + offset]
          const act = skResetAct(tick, path.length, offset)
          return read?.frame === tick.frame && read.step === tick.step && read.kind === 'reset' &&
            controlRead(read.physical, zone, act, mode) &&
            compatiblePoll(samples[at + offset - 1].physical, read.physical, offset ? i : last, i, context)
        })) {
          next.push({at: at + path.length, last: path.length ? i : last})
        }
      }
    }
    positions = next
  }
  // leave_zone is the first read with the new zone index
  return positions.find(({at, last}) => samples[at] && skCanonicalInt(samples[at].physical.s3k_zone_index) !== zone &&
    compatiblePoll(samples[at-1].physical, samples[at].physical, last, ticks.length-1, context))
}

// launch base polls once per slot. both stage loads and respawns reset the final boss,
// so neither can precede the exit in the same frame
function launchBaseReads(samples: SkSample[], ticks: SkTick[], zone: number, tape: TapeInput): boolean {
  return ticks.every((tick, i) => {
    if (i < ticks.length - 1 && (skIntField(tick.after, 'pending_load') === 1 || skRespawned(tick))) return false
    const read = samples[tick.sample - 1]
    const prior = i && ticks[i-1].before.mode !== 'options' && !pollChanged(tick, ticks[i-1], tape)
      ? samples[tick.sample-2]?.physical : undefined
    return tick.sample === ticks[0].sample + i && read?.kind === 'frame' &&
      read.frame === tick.frame && read.step === tick.step &&
      skCanonicalInt(read.physical.s3k_zone_index) === zone && read.physical.mode === tick.before.mode &&
      skCanonicalInt(read.physical.s3k_act) === skCanonicalInt(tick.before.s3k_act) &&
      HELD_ACTIONS.every(action => {
        const key = 's3k_held_' + action
        return typeof read.physical[key] === 'boolean' && (!prior || read.physical[key] === prior[key])
      })
  })
}

// a compact frame has at most four slots. each assignment must explain the reset samples and keys together
function departureLayouts(ticks: SkTick[]): SkTick[][] {
  let choices = [ticks]
  for (const [i, tick] of ticks.entries()) {
    if (tick.before.mode !== 'options' || tick.menuReads !== undefined) continue
    const paths = skSlotResets(tick)
    choices = choices.flatMap(slots => paths.map(path => slots.with(i, {...tick, menuReads: path.length})))
  }
  return choices
}

// leave_zone reads the destination index with the outgoing act
function departureReads(
  samples: SkSample[], {source, crossing}: Arrival, row: ParsedRowMeta, ticks: SkTick[], context: PollContext,
): boolean {
  const {tape} = context
  const {frame, step, fromZone, zone, resetStep} = crossing
  const act = skCanonicalInt(source.after.s3k_act)
  const first = ticks[0]
  if (samples[first.sample - 2]?.frame === frame) return false
  // sample numbers start at one, so this starts just past the frame poll
  let index = source.sample
  if (fromZone < SK_FIRST) {
    if (!launchBaseReads(samples, ticks, fromZone, tape)) return false
    // an older options slot may have changed either setting. keep both histories on sparse rows
    const starts = new Set([context.layoutTick, context.padSince ?? 1])
    if (![...starts].some(layoutTick => pollOrders({...context, layoutTick}, ticks).some(order => {
      const last = order.at(-1)!
      return (resetStep === step || matchesBindings(last, row)) && matchesEntry(last, context.entryPolls)
    }))) return false
  } else {
    if (!controlRead(samples[index - 1].physical, fromZone, skCanonicalInt(first.before.s3k_act), first.before.mode)) return false
    const inputs = ticks.map(context.inputs)
    const sameStep = resetStep === step
    const clear = source.before.mode === 'clear' && source.after.mode === 'title'
    const cursor = pollOrders(context, ticks).map(order => {
      const last = order.at(-1)!
      // matchesEntry checks the departure row too when init ran in the same step
      if (!sameStep && !matchesBindings(last, row)) return
      if (!matchesEntry(last, context.entryPolls)) return
      return earlierResets(samples, index, ticks, fromZone, {order, inputs})
    }).find(Boolean)
    if (!cursor) return false
    index = cursor.at
    const poll = samples[index].physical
    const take = (mode: unknown) => {
      const read = samples[index++]
      return read?.frame === frame && read.step === step && read.kind === 'reset' &&
        controlRead(read.physical, zone, act, mode) && sameButtons(poll, read.physical) &&
        (sameStep || SK_SAMPLED.every(key => Object.is(row.probeState?.[key], encodeScalar(read.physical[key]))))
    }
    // clear can both advance and take Q in one tick. returning to title reads once before changing mode
    if (clear && !take('clear')) return false
    if (!take(source.after.mode)) return false
  }
  if (resetStep !== undefined && !arrivalRead(samples[index++], crossing, resetStep)) return false
  if (fromZone >= SK_FIRST) {
    if (!cachedPads(samples, source.sample - 1, index)) return false
    if (resetStep === step && ['s3k_pad_jump', 's3k_pad_boost'].some(key =>
      samples[index-1].physical[key] !== samples[index-2].physical[key])) return false
  }
  const next = samples[index]
  return next?.frame !== frame || (resetStep !== undefined && next.step > resetStep)
}

// s3k_zone_reset wipes its own step's tape writes, since the stepper applies those first. it leaves the title up & the
// carry set while game_init & presentation_init wait, then begin_stage drops the carry & resets the run again
function checkArrivalRow(row: ParsedRowMeta, arrival: Arrival, tape: TapeInput, prefix: string, read?: SkSample): string | null {
  const {source, crossing, prior} = arrival
  const {zone} = crossing, opens = row.step === arrival.opened
  const written = skWaitWrites(tape.events, prior?.t ?? source.tapeTick, row.t, tape.ticks)
  const mode = prior ? prior.mode : 'title'
  const carry = prior ? prior.rawCarry : encodeScalar(source.after.s3k_zone_carry)
  // a refused entry skips the load pass and runs its first idle frame in this same step
  const refused = row.hfrFrame === 1 && arrival.opened === undefined && skGated(zone) &&
    row.step >= crossing.resetStep! + 2
  if ((row.hfrFrame === 1 && (opens || (arrival.opened === undefined && !refused))) ||
      skCanonicalInt(row.rawZone) !== zone || skCanonicalInt(row.rawAct) !== crossing.act ||
      (opens || refused ? !isZeroScalar(row.rawCarry) : !Object.is(row.rawCarry, carry)) ||
      (row.rawHfrSwapped !== undefined && !isZeroScalar(row.rawHfrSwapped)) ||
      row.mode !== (opens ? 'play' : refused ? 'title' : mode)) {
    return prefix + 'scoped map or mode disagrees with crossing reset at step ' + row.step
  }
  if (row.hfrFrame === 0 && ((!prior || opens) ? !arrivalRead(read, crossing, row.step) : !!read)) {
    return prefix + 'scoped control read disagrees with crossing reset at step ' + row.step
  }
  const kept: ParsedRowMeta = prior ?? arrival.departure ?? {...row, probeState: Object.fromEntries(
    Object.entries(source.after).map(([name, value]) => [name, encodeScalar(value)]))}
  const seen = row.probeState ?? {}
  for (const key of SK_SAMPLED) {
    if (!Object.hasOwn(seen, key)) return prefix + 'missing scoped ' + key + ' at crossing step ' + row.step
  }
  for (const key of new Set([...Object.keys(source.after), ...SK_RESETS, ...SK_SAMPLED])) {
    if (key === 'mode' || key === 's3k_zone_carry' || (!Object.hasOwn(seen, key) && !Object.hasOwn(source.after, key))) continue
    // _resolve_map & s3k_input_reset set these again. the act is checked above & a read shows in the samples
    if ((!prior || opens) && key === 's3k_act') continue
    const actual = seen[key]
    // zone_reset restores only the destination's declarations. _init then rewrites the form and load flags
    const reset = skArrivalValue(zone, key)
    let start = opens ? reset : undefined
    // act select runs newGame after init. a code or a campaign exit carries the earned emeralds
    if (opens && key === 's3k_emeralds' && skIntField(source.after, 's3k_zone_carry') === 0) start = 0
    if (!prior && reset !== undefined) start ??= 0
    if (refused && key === 's3k_ddz_active' && reset === 1) start = 0
    // _leave_zone clears the outgoing arena and chase flags before a same-step reset
    if (!prior && !arrival.departure && (key === 's3k_map_pending' || key === 's3k_ddz_active') && !Object.hasOwn(written, key) &&
        skArrivalValue(crossing.fromZone, key) !== undefined) start = 0
    if (!prior && !opens && ['s3k_dead', 's3k_over', 'rings', 'obj_boss_controlled'].includes(key) && actual !== 0) {
      return prefix + 'scoped ' + key + ' disagrees with numeric zone reset at step ' + row.step
    }
    const ok = start === undefined
      ? Object.is(actual, carriedValue(key, kept, written, read))
      : skCanonicalInt(actual) === start || (key === 's3k_super_chord' && source.after[key] === false && actual === 'false')
    // a zone without an arena never wrote the shared map flag, so its value cannot establish a literal type
    const literal = start === 0 && (key === 'pending_load' || key === 's3k_map_pending')
      ? skClearedFlag(source, skArrivalValue(crossing.fromZone, key) === undefined ? 'pending_load' : key, tape.events) : null
    if (!ok || (literal !== null && !Object.is(actual, literal))) {
      return prefix + 'scoped ' + key + ' disagrees with crossing reset at step ' + row.step
    }
  }
  arrival.prior = row
  return null
}

// bind HFR trace rows & scoped probe evidence 1-to-1 against stepper-browser's exact schedule across resets
function scopedRowClockProblems(
  evidence: SkEvidence,
  parsedRows: ParsedRowMeta[],
  endSteps: number,
  endTicks: number,
  prefix: string,
  tape: TapeInput,
): string[] {
  for (const row of parsedRows) {
    const hfrTick = skCanonicalInt(row.rawHfrTick)
    const hfrFrame = skCanonicalInt(row.rawHfrFrame)
    const hfrFrameTicks = skCanonicalInt(row.rawHfrFrameTicks)
    if (!Number.isSafeInteger(hfrTick) || hfrTick < 0 ||
        !Number.isSafeInteger(hfrFrame) || hfrFrame < 0 ||
        !Number.isSafeInteger(hfrFrameTicks) || hfrFrameTicks < 0) {
      return [prefix + 'missing HFR clock state at step ' + row.step]
    }
  }
  const crossByTick = new Map(evidence.transfers.filter(change => change.zone !== change.fromZone).map(change => [change.tick, change]))
  const ticksByFrame = new Map<number, SkTick[]>()
  for (const sim of evidence.ticks) {
    const list = ticksByFrame.get(sim.frame)
    if (list) list.push(sim)
    else ticksByFrame.set(sim.frame, [sim])
  }
  const reads = new Map<number, SkSample>()
  const repeated = new Set<number>()
  for (const sample of evidence.samples) {
    if (reads.has(sample.step)) repeated.add(sample.step)
    reads.set(sample.step, sample)
  }
  let rowIndex = 0, ran = 0, owed = false, localFrame = 0, localPaid = 0
  function matchRow(
    step: number,
    expectedT: number,
    expectedFrame: number,
    expectedTick: number,
    expectedDue: number,
    canStringDue: boolean,
  ): string | null {
    const row = parsedRows[rowIndex++]
    if (!row || row.step !== step) {
      return prefix + 'trace rows disagree with HFR clock step schedule at step ' + (row?.step ?? step)
    }
    if (row.t !== expectedT) {
      return prefix + 'scoped simulation ticks disagree with trace tick advance at step ' + row.step
    }
    const frameOk = expectedFrame > 0
      ? Object.is(row.rawHfrFrame, expectedFrame)
      : isZeroScalar(row.rawHfrFrame)
    const tickOk = expectedTick > 0
      ? Object.is(row.rawHfrTick, expectedTick)
      : isZeroScalar(row.rawHfrTick)
    if (!frameOk || !tickOk) {
      return prefix + 'scoped HFR counters disagree with trace row at step ' + row.step
    }
    const dueOk = Object.is(row.rawHfrFrameTicks, expectedDue) ||
      (canStringDue && row.rawHfrFrameTicks === String(expectedDue))
    if (!dueOk) {
      return prefix + 'scoped frame due count disagrees with trace row at step ' + row.step
    }
    return null
  }
  for (let step = 1; step < evidence.frames[0].step && step <= endSteps; step++) {
    ran++
    const err = matchRow(step, ran, 0, 0, 0, true)
    if (err) return [err]
    const row = parsedRows[rowIndex - 1]
    if (skCanonicalInt(row.rawZone) !== evidence.route.zone || !isZeroScalar(row.rawCarry) ||
        (row.rawHfrSwapped !== undefined && !isZeroScalar(row.rawHfrSwapped))) {
      return [prefix + 'scoped boot row disagrees with route zone at step ' + step]
    }
  }
  const boot = parsedRows[rowIndex - 1]
  const inputs = inputPolls(tape, parsedRows)
  let padSince = 1
  let initTick: number | undefined
  let layoutTicks = [1]
  let arrival: Arrival | undefined
  for (let frameIndex = 0; frameIndex < evidence.frames.length; frameIndex++) {
    const frame = evidence.frames[frameIndex]
    localFrame++
    if (frame.due === 0) {
      if (arrival && localFrame === 1) {
        const {crossing, opened} = arrival
        const read = reads.get(frame.step)
        if (repeated.has(frame.step) || (opened === undefined ? !skGated(crossing.zone) : opened >= frame.step) ||
            !arrivalRead(read, crossing, frame.step, opened === undefined ? 'title' : 'play') ||
            evidence.samples[read!.sample]?.frame === frame.frame) {
          return [prefix + 'invalid first control read after crossing at step ' + frame.step]
        }
      }
      if (owed) {
        owed = false
        ran++
        const err = matchRow(frame.step, ran, localFrame, localPaid, 0, true)
        if (err) return [err]
        const row = parsedRows[rowIndex - 1]
        if (skCanonicalInt(row.rawZone) !== frame.zone || !isZeroScalar(row.rawCarry) ||
            (row.rawHfrSwapped !== undefined && !isZeroScalar(row.rawHfrSwapped))) {
          return [prefix + 'scoped post-reset row disagrees with crossing at step ' + frame.step]
        }
        if (arrival) {
          const error = checkArrivalRow(row, arrival, tape, prefix, reads.get(row.step))
          if (error) return [error]
        }
      }
      continue
    }
    const frameTicks = ticksByFrame.get(frame.frame) ?? []
    const lastTick = frameTicks[frameTicks.length - 1]
    const frameEndStep = lastTick.paidStep ?? endSteps
    const crossing = crossByTick.get(lastTick.tick)
    const sameStepReset = Boolean(crossing && crossing.resetStep === frameEndStep)
    const framePrior = parsedRows[rowIndex - 1]
    arrival = crossing ? {source: lastTick, crossing, opened: skOpenedStep(evidence.samples, crossing)} : undefined
    for (let step = frame.step; step <= frameEndStep; step++) {
      let paidNow = 0, unpaidNow = false
      let stepTick: SkTick | undefined
      for (const sim of frameTicks) {
        if (sim.step <= step) stepTick = sim
        if (sim.step === step && sim.tapeTick !== ran + 1 + paidNow) {
          return [prefix + 'scoped simulation tick ' + sim.tick + ' disagrees with trace rows']
        }
        if (sim.paidStep === step) paidNow++
        else if (sim.step <= step && (sim.paidStep === undefined || sim.paidStep > step)) unpaidNow = true
      }
      ran += paidNow + Number(unpaidNow)
      localPaid += paidNow
      if (step === frameEndStep && sameStepReset) {
        localFrame = 0
        localPaid = 0
        owed = true
        const err = matchRow(step, ran, 0, 0, 0, true)
        if (err) return [err]
        const error = checkArrivalRow(parsedRows[rowIndex - 1], arrival!, tape, prefix, reads.get(step))
        if (error) return [error]
      } else {
        const cappedHere = frame.capStep !== undefined && step >= frame.capStep
        const due = cappedHere ? frame.cappedAt! : frame.due
        const err = matchRow(step, ran, localFrame, localPaid, due, due === 0 || due === 4 || cappedHere)
        if (err) return [err]
        const row = parsedRows[rowIndex - 1]
        const stepCrossing = stepTick ? crossByTick.get(stepTick.tick) : undefined
        if (!stepTick) {
          return [prefix + 'missing simulated tick for trace row at step ' + step]
        }
        if (!stepCrossing) {
          if (stepTick.commit?.step === step && step > stepTick.step && repeated.has(step)) {
            return [prefix + 'duplicate arena reset at step ' + step]
          }
          const context = {row, prior: parsedRows[rowIndex - 2], boot, read: reads.get(step)}
          const rowErr = checkNonCrossingRow(context, stepTick, frame, evidence, tape, prefix)
          if (rowErr) return [rowErr]
        } else {
          // same-step resets went through checkArrivalRow. this row still belongs to the outgoing clock
          const carryOk = Object.is(row.rawCarry, encodeScalar(stepTick.after.s3k_zone_carry))
          const actOk = Object.is(row.rawAct, encodeScalar(stepTick.after.s3k_act))
          const modeOk = row.mode === stepTick.after.mode
          const swappedOk = row.rawHfrSwapped === undefined || isZeroScalar(row.rawHfrSwapped)
          if (skCanonicalInt(row.rawZone) !== stepCrossing.zone || !carryOk || !actOk || !modeOk || !swappedOk) {
            return [prefix + 'scoped map or mode disagrees with crossing at step ' + step]
          }
          const error = checkCrossingFields(row, stepTick, tape, prefix)
          if (error) return [error]
          arrival!.departure = row
        }
      }
    }
    if (!arrival && !frameTicks.some(tick => tick.before.mode === 'options')) continue
    const layouts = frameLayouts(frameTicks, evidence.samples)
    if (!layouts.length) return [prefix + 'inconsistent layout resets at frame ' + frame.frame]
    if (arrival) {
      const row = parsedRows[rowIndex - 1]
      const departure = arrival
      const entryPolls: EntryPoll[] = []
      const reset = departure.crossing.resetStep
      if (reset !== undefined) {
        // frame zero pays one tape row per step, starting with the reset itself
        const start = rowIndex - Number(sameStepReset)
        let previous = lastTick.tapeTick
        for (const step of [reset, departure.opened]) {
          if (step === undefined) continue
          const entry = parsedRows[start + step - reset], read = reads.get(step)
          if (entry?.step !== step || !read) return [prefix + 'missing zone entry poll at step ' + step]
          const writes = bindingWrites(tape, previous, entry.t)
          entryPolls.push({row: entry, physical: read.physical, inputs: inputs({step, tapeTick: entry.t}), writes})
          previous = entry.t
        }
      }
      if (!layoutTicks.some(layoutTick => layouts.some(slots => {
        const context = {tape, inputs, layoutTick, initTick, padSince, prior: framePrior, entryPolls}
        return departureReads(evidence.samples, departure, row, slots, context)
      }))) {
        return [prefix + 'invalid control samples at zone departure step ' + arrival.crossing.step]
      }
    }
    const option = frameTicks.findLast(tick => tick.before.mode === 'options' && !appliedLayout(tick))
    if (option) padSince = option.tapeTick
    if (!arrival) {
      layoutTicks = [...new Set(layouts.flatMap(slots => slots.findLast(appliedLayout)?.tapeTick ?? layoutTicks))]
    }
    if (crossing && crossing.resetStep !== undefined) {
      initTick = ran + Number(!sameStepReset)
      layoutTicks = [initTick]
      // each awaited init broadcast takes at least one sequencer pass, even if begin_stage refuses entry
      const firstLiveStep = arrival?.opened ?? evidence.frames[frameIndex + 1]?.step
      if (firstLiveStep !== undefined && firstLiveStep < crossing.resetStep + 2) {
        return [prefix + 'scoped stage entered before initialization finished at step ' + firstLiveStep]
      }
      if (!sameStepReset) {
        localFrame = 0
        localPaid = 0
        owed = false
      }
      const nextFrameStep = evidence.frames[frameIndex + 1]?.step ?? (endSteps + 1)
      for (let step = Math.max(frameEndStep + 1, crossing.resetStep); step < nextFrameStep && step <= endSteps; step++) {
        if (repeated.has(step)) return [prefix + 'duplicate crossing control read at step ' + step]
        ran++
        const err = matchRow(step, ran, 0, 0, 0, true)
        if (err) return [err]
        const error = checkArrivalRow(parsedRows[rowIndex - 1], arrival!, tape, prefix, reads.get(step))
        if (error) return [error]
      }
    }
  }
  if (rowIndex !== parsedRows.length || ran !== endTicks) {
    return [prefix + 'scoped HFR evidence disagrees with recorded trace rows']
  }
  const finalRow = parsedRows[parsedRows.length - 1], stop = evidence.stop!
  const carryMatch = evidence.route.campaign
    ? Object.is(finalRow?.rawCarry, stop.carry)
    : (finalRow?.rawCarry === undefined && stop.carry === undefined)
  if (!finalRow || !Object.is(finalRow.rawZone, stop.zone) || !Object.is(finalRow.rawAct, stop.act) ||
      !Object.is(finalRow.mode, stop.mode) || !carryMatch ||
      !Object.is(finalRow.rawHfrFrame, stop.hfrFrame) ||
      !Object.is(finalRow.rawHfrTick, stop.hfrTick) ||
      !Object.is(finalRow.rawHfrFrameTicks, stop.hfrFrameTicks)) {
    return [prefix + 'terminal trace row disagrees with scoped replay stop state at step ' + (finalRow?.step ?? endSteps)]
  }
  return []
}

function validateScopedEvidence(input: {
  sk: unknown
  tape: TapeRecord
  initialVars: State
  // every scalar seen from the first state through the terminal row
  seenVars: State
  parsedRows: ParsedRowMeta[]
  endSteps: number
  endTicks: number
  options: TraceValidationOptions
  prefix: string
}): {evidence?: SkEvidence, problems: string[]} {
  const {sk, tape, initialVars, seenVars, parsedRows, endSteps, endTicks, options, prefix} = input
  if (!isObject(sk)) return {problems: [prefix + 'missing scoped replay evidence. Re-record this trace.']}
  const evidence = sk as unknown as SkEvidence
  const problems: string[] = []
  if (!isObject(evidence.route) || evidence.route.id !== tape.sk!.id || evidence.route.zone !== tape.sk!.zone ||
      evidence.route.campaign !== tape.sk!.campaign) {
    problems.push(prefix + 'scoped replay route does not match ' + tape.id)
  }
  if (evidence.steps !== endSteps) {
    problems.push(prefix + 'scoped replay steps ' + String(evidence.steps) + ' differs from end.steps ' + endSteps)
  }
  if (options.refresh !== undefined && evidence.refresh !== options.refresh) {
    problems.push(prefix + 'scoped replay refresh ' + String(evidence.refresh) + ' differs from ' + options.refresh)
  }
  if (typeof evidence.archiveSha256 !== 'string' || !HEX64.test(evidence.archiveSha256)) {
    problems.push(prefix + 'missing or invalid scoped replay archive digest. Re-record this trace.')
  } else if (options.archiveSha256 !== undefined &&
      (!HEX64.test(options.archiveSha256) || evidence.archiveSha256 !== options.archiveSha256)) {
    problems.push(prefix + 'scoped replay archive digest mismatch')
  }
  if (evidence.tapeSha256 !== tape.sha256) {
    problems.push(prefix + 'scoped replay tape digest mismatch')
  }
  if (tape.input.physical !== undefined && !tape.controls) {
    problems.push(prefix + 'missing physical input identity for scoped tape')
  }
  if (tape.controls
    ? (!HEX64.test(tape.controls.sha256) || evidence.inputSha256 !== tape.controls.sha256)
    : evidence.inputSha256 !== undefined) {
    problems.push(prefix + 'scoped replay physical input digest mismatch')
  }
  try {
    assertSkEvidence(evidence, true, {
      ...(options.archiveSha256 !== undefined ? {archiveSha256: options.archiveSha256} : {}),
      allowLegacyMenuReads: options.archiveSha256 === undefined,
      tapeSha256: tape.sha256,
      inputSha256: tape.controls?.sha256 ?? null,
      initialVars: seenVars,
      events: tape.input.events,
      tapeTicks: tape.input.ticks,
    })
  } catch (error) {
    return {problems: [...problems, prefix + 'invalid scoped replay evidence: ' + (error as Error).message]}
  }
  if (evidence.transfers.some(change => change.zone !== change.fromZone)) {
    const fields = [...SK_PARITY_FIELDS, ...SK_SAMPLED, 's3k_zone_index', 'rings',
      'hfr_tick', 'hfr_frame', 'hfr_frame_ticks', 'hfr_swapped']
    if (SK_HANDOFFS.includes(evidence.route.id)) fields.push('lbz_final_end')
    for (const key of fields) {
      if (!Object.hasOwn(initialVars, key)) problems.push(prefix + 'missing initial crossing field ' + key)
    }
  }
  if (evidence.stop?.tapeTick !== endTicks) problems.push(prefix + 'live replay stop differs from end.ticks')
  if (evidence.ticks.length > endTicks) {
    problems.push(prefix + 'scoped simulation ticks exceed end.ticks ' + endTicks)
  }
  try {
    problems.push(...scopedRowClockProblems(evidence, parsedRows, endSteps, endTicks, prefix, tape.input))
  } catch (error) {
    problems.push(prefix + 'invalid scoped replay rows: ' + (error as Error).message)
  }
  if (tape.controls) {
    if (tape.input.physical && Object.keys(tape.input.physical).some(step => Number(step) > endSteps)) {
      problems.push(prefix + 'physical input extends past end.steps ' + endSteps)
    }
    try { checkSamples(evidence, tape.controls.pairs, undefined, tape.input.events) }
    catch (error) { problems.push(prefix + 'invalid physical super controls: ' + (error as Error).message) }
  }
  if (options.loader !== 'late') {
    try {
      for (const problem of scopedMapProblems(tape, initialVars, parsedRows, null, evidence.transfers, evidence)) {
        problems.push(prefix + problem)
      }
    } catch { problems.push(prefix + 'invalid scoped map selection') }
  }
  return {evidence, problems}
}

function validateLateEvidence(
  late: unknown,
  tape: TapeRecord,
  initialVars: State,
  parsedRows: ParsedRowMeta[],
  endSteps: number,
  prefix: string,
  sk?: SkEvidence,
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
  if (tape.sk) {
    const seen = new Set<string>()
    for (const wait of waits) {
      try { assertSkMap(wait.zone, Number(wait.act), SK_HANDOFFS.includes(tape.id)) }
      catch { problems.push(prefix + 'invalid scoped map wait') }
      const key = wait.zone + '/' + wait.act
      if (!wait.becameReady || (!wait.wasReady && wait.blankBefore <= wait.blankAfter)) {
        problems.push(prefix + 'failed map art wait for ' + key)
      }
      if (seen.has(key) && !wait.wasReady) problems.push(prefix + 'lost loaded art for ' + key)
      seen.add(key)
    }
    if (sk && exactJson(late.transfers ?? null) !== exactJson(sk.transfers)) {
      problems.push(prefix + 'late transfers disagree with scoped replay evidence')
    }
    try {
      for (const problem of scopedMapProblems(tape, initialVars, parsedRows, waits, late.transfers, sk)) problems.push(prefix + problem)
    } catch { problems.push(prefix + 'invalid scoped map selection') }
  }
  const initialZone = presetZoneAtTick(tape.input.events, 1) ?? Number(initialVars.s3k_zone_index)
  if (!isZoneNumber(initialZone)) {
    return [...problems, prefix + 'late trace lacks valid initial s3k_zone_index']
  }
  const expected: Array<{kind: 'entry' | 'handoff', zone: number, fromZone: number | null, minStep: number, maxStep: number}> = [
    {kind: 'entry', zone: initialZone, fromZone: null, minStep: 0, maxStep: 0},
  ]
  let currentZone = initialZone
  for (const row of parsedRows) {
    // scoped late runs call ready once more after the final step
    if (row.step > endSteps || (row.step === endSteps && !tape.sk)) continue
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
  try { return traceProblems(trace, tape, side, options) }
  catch (error) { return ['side ' + side + ' trace is malformed: ' + (error as Error).message] }
}

function traceProblems(trace: unknown, tape: TapeRecord, side: string, options: TraceValidationOptions): string[] {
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
      !Array.isArray(end.drawn) || end.drawn.some(item => !isObject(item) || typeof item.sprite !== 'string') ||
      typeof end.storage !== 'string') {
    return [prefix + 'end summary has invalid shape']
  }
  const endSteps = end.steps as number, endTicks = end.ticks as number, endSamples = end.samples as number
  const maxStepTicks = maxTicksPerStep(options.refresh)
  const problems: string[] = []
  if (!trace.rows.length) problems.push(prefix + 'has no rows')

  const state: State = {...initial.v}
  let prevWatched = watchedTuple(state)
  let prevT = 0, prevStep = 0, slot = 0
  const parsedRows: ParsedRowMeta[] = []
  const rowByStep = new Map<number, number>()
  const watchWindows: Array<[number, number]> = []
  const probeKeys = new Set<string>()
  if (tape.sk && isObject(end.sk) && Array.isArray(end.sk.ticks)) {
    for (const key of ['rings', ...SK_SAMPLED, 's3k_pad_jump', 's3k_pad_boost', 's3k_input_cancel',
      's3k_key_jump', 's3k_key_boost', 'opt_keys', 'opt_pad', 'hfr_web_menu']) probeKeys.add(key)
    for (const sim of end.sk.ticks) {
      if (isObject(sim) && isObject(sim.after)) {
        for (const key of Object.keys(sim.after)) probeKeys.add(key)
      }
    }
  }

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
    const zoneVal = state.s3k_zone_index === undefined ? null : parseScalarInt(state.s3k_zone_index)
    let probeState: State | undefined
    if (probeKeys.size) {
      probeState = {}
      for (const key of probeKeys) {
        if (Object.hasOwn(state, key)) probeState[key] = state[key]
      }
    }
    parsedRows.push({
      t: tick, step, prevStep,
      zone: Number.isSafeInteger(zoneVal) ? zoneVal : null, rawZone: state.s3k_zone_index,
      act: parseScalarInt(state.s3k_act), rawAct: state.s3k_act, mode: state.mode,
      carry: state.s3k_zone_carry === undefined ? 0 : parseScalarInt(state.s3k_zone_carry),
      rawCarry: state.s3k_zone_carry,
      zoneAct: parseScalarInt(state.s3k_zone_act), character: parseScalarInt(state.s3k_character),
      hfrTick: parseScalarInt(state.hfr_tick), rawHfrTick: state.hfr_tick,
      hfrFrame: parseScalarInt(state.hfr_frame), rawHfrFrame: state.hfr_frame,
      hfrFrameTicks: state.hfr_frame_ticks === undefined ? null : parseScalarInt(state.hfr_frame_ticks),
      rawHfrFrameTicks: state.hfr_frame_ticks,
      rawHfrSwapped: state.hfr_swapped,
      ...(probeState ? {probeState} : {}),
    })
    rowByStep.set(step, tick)
    prevT = tick
    prevStep = step
  }

  let skEvidence: SkEvidence | undefined
  if (tape.sk) {
    for (const key of Object.keys(state)) {
      if (key.startsWith('hfr_cur_')) {
        const base = key.slice('hfr_cur_'.length)
        if (!BLENDED_SCALARS.has(base) && !DERIVED_BLENDED.has(base)) {
          problems.push(prefix + 'unexpected interpolation field ' + key)
          break
        }
      } else if (key.startsWith('hfr_blend_')) {
        const base = key.slice('hfr_blend_'.length)
        if (!BLENDED_SCALARS.has(base)) {
          problems.push(prefix + 'unexpected interpolation field ' + key)
          break
        }
      }
    }
    const checked = validateScopedEvidence({
      sk: end.sk, tape, initialVars: initial.v, seenVars: state, parsedRows, endSteps, endTicks, options, prefix,
    })
    skEvidence = checked.evidence
    problems.push(...checked.problems)
    let prevRowTick = 0, previousState: State | undefined
    for (const row of parsedRows) {
      if (row.t > prevRowTick + 1) {
        for (let mid = prevRowTick + 1; mid < row.t; mid++) {
          const expected = tape.expect[mid]
          if (!expected) continue
          const resolved = Array.isArray(end.assertions)
            ? resolveFirstSlot(end.assertions[slot++], mid, row.step, expected, {
              sk: skEvidence, tape: tape.input, previousState, frameTicks: row.rawHfrFrameTicks,
            })
            : {reason: 'missing first-slot assertion at tape tick ' + mid}
          if (!resolved.values) {
            problems.push(prefix + (resolved.reason ?? 'missing first-slot assertion at tape tick ' + mid))
          }
        }
      }
      prevRowTick = row.t
      previousState = row.probeState
    }
  } else {
    for (let i = 0; i < parsedRows.length; i++) {
      const row = parsedRows[i], prev = parsedRows[i - 1]
      if (row.hfrFrameTicks !== null && (!Number.isSafeInteger(row.hfrFrameTicks) || row.hfrFrameTicks < 0 ||
          row.hfrFrameTicks > maxStepTicks || (Number.isSafeInteger(row.hfrFrame) && row.hfrFrame === 0 && row.hfrFrameTicks !== 0))) {
        problems.push(prefix + 'invalid hfr_frame_ticks at step ' + row.step)
        break
      }
      if (prev && Number.isSafeInteger(prev.hfrFrame) && Number.isSafeInteger(row.hfrFrame) &&
          prev.hfrFrame === 0 && row.hfrFrame === 0 && prev.zone === row.zone && row.step !== prev.step + 1) {
        problems.push(prefix + 'skipped step between adjacent frame-zero rows at step ' + row.step)
        break
      }
    }
  }
  if (tape.sk && end.assertions !== undefined && (!Array.isArray(end.assertions) || end.assertions.length !== slot)) {
    problems.push(prefix + 'unexpected first-slot assertion evidence')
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
    problems.push(...validateLateEvidence(end.late, tape, initial.v, parsedRows, endSteps, prefix, skEvidence))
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
  compareScopedEnd(a, b, found, endDeltas)
  return {differences: found, rows: rowDeltas, end: endDeltas}
}

function compareScopedEnd(a: Trace, b: Trace, found: string[], endDeltas: EndDelta[]): void {
  const assertionsA = a.end.assertions ?? [], assertionsB = b.end.assertions ?? []
  if (exactJson(assertionsA) !== exactJson(assertionsB)) {
    const maxLen = Math.max(assertionsA.length, assertionsB.length)
    let first = 0
    while (first < maxLen && exactJson(assertionsA[first] ?? null) === exactJson(assertionsB[first] ?? null)) first++
    found.push('first-slot assertions differ at ' + first)
    endDeltas.push({name: 'assertions', a: assertionsA[first] ?? null, b: assertionsB[first] ?? null})
  }
  const skA = a.end.sk, skB = b.end.sk
  if (skA !== undefined || skB !== undefined) {
    if (!skA || !skB) {
      found.push('scoped replay evidence missing on one side')
      endDeltas.push({name: 'sk', a: Boolean(skA), b: Boolean(skB)})
      return
    }
    for (const field of ['version', 'tapeSha256', 'inputSha256', 'route', 'refresh', 'steps'] as const) {
      if (exactJson(skA[field] ?? null) !== exactJson(skB[field] ?? null)) {
        found.push('scoped replay ' + field + ' differs')
        endDeltas.push({name: 'sk', a: {[field]: skA[field] ?? null}, b: {[field]: skB[field] ?? null}})
        return
      }
    }
    for (const field of ['frames', 'samples', 'ticks', 'transfers', 'checkpoints'] as const) {
      const listA = skA[field], listB = skB[field]
      if (!Array.isArray(listA) || !Array.isArray(listB)) {
        found.push('missing scoped replay ' + field + '. Re-record scoped replay evidence.')
        return
      }
      if (exactJson(listA) === exactJson(listB)) continue
      const maxLen = Math.max(listA.length, listB.length)
      let first = 0
      while (first < maxLen && exactJson(listA[first] ?? null) === exactJson(listB[first] ?? null)) first++
      found.push('scoped replay ' + field + ' differs at ' + first)
      endDeltas.push({name: 'sk', a: {[field]: listA[first] ?? null}, b: {[field]: listB[first] ?? null}})
      return
    }
    // comparing two distinct archives (--b-artifact) expects distinct archive-bound fingerprints
    const stopForCompare = (sk: SkEvidence) => skA.archiveSha256 === skB.archiveSha256 || !sk.stop
      ? sk.stop
      : {...sk.stop, fingerprint: 0}
    if (exactJson(stopForCompare(skA)) !== exactJson(stopForCompare(skB))) {
      found.push('scoped replay stop differs')
      endDeltas.push({name: 'sk', a: skA.stop, b: skB.stop})
    }
    return
  }
  const transfersA = a.end.late?.transfers, transfersB = b.end.late?.transfers
  if ((transfersA !== undefined || transfersB !== undefined) && exactJson(transfersA ?? null) !== exactJson(transfersB ?? null)) {
    found.push('scoped transfers differ')
    endDeltas.push({name: 'sk', a: transfersA ?? null, b: transfersB ?? null})
  }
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
  const faults: string[] = [
    ...validateTraceIntegrity(a, tape, 'a', {refresh: options.refresh, loader: options.aLoader, archiveSha256: options.aArchiveSha256}),
    ...validateTraceIntegrity(b, tape, 'b', {refresh: options.refresh, loader: options.bLoader, archiveSha256: options.bArchiveSha256}),
  ]
  try { return compareTraces(a, b, tape, owners, faults) }
  catch (error) {
    // the comparison can only fail to read a trace that already has a fault. anything else is a bug here
    if (!faults.length) throw error
    return {
      tape: tape.id, steps: 0, ticks: 0, samples: 0, pictures: 0, expects: [0, 0], wantedExpects: wantedExpectCount(tape),
      costumes: 0, zoneCostumes: 0, msPerKilotick: [0, 0], faults: [...new Set(faults)], differences: [],
      stateDeltas: {rows: [], end: [], expects: {a: [], b: []}}, canvas: null,
    }
  }
}

function compareTraces(a: Trace, b: Trace, tape: TapeRecord, owners: Map<string, string>, faults: string[]): Verdict {
  const {steps, ticks, samples, drawn} = a.end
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
