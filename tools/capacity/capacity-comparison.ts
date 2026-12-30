// tools/capacity/capacity-comparison.ts
// pair independently started trials only when the two reports measured the same workload

import {
  PACER_MAX_HZ,
  PACER_MIN_HZ,
  RATE_TOLERANCE,
  SYNTHETIC_MAX_HZ,
  physicalEvidenceValid,
  selectedMap,
  visibleStages,
  withinRateTolerance,
} from './capacity-rates.ts'
import {isDeepStrictEqual} from 'node:util'
import type {CapacityReport, DisplayEnvironment, HfrReport, HfrSceneConfig, RateRunReport} from './capacity-types.ts'

const SHA256_RE = /^[0-9a-f]{64}$/i
const LEGACY_TICK_FIELDS = new Set(['hfr_tick', 'title_ticks', 'stage_ticks', 'none'])
const PROGRESS_EPS = 1e-6
// timingStats rounds every field to 0.001 ms
const TIMING_ROUND_MS = 0.0005
// the runner only accepts whole target rates in this range
const TARGET_MIN_HZ = 15
const TARGET_MAX_HZ = 480

type TrialIdentity =
  | {kind: 'missing'}
  | {kind: 'invalid'}
  | {kind: 'legacy'}
  | {kind: 'verified'; zoneId: string; stage: number | null}

type ReportIdentity = {kind: 'empty'} | TrialIdentity

const round2 = (value: number) => Math.round(value * 100) / 100

const isRecord = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value)

const positiveFinite = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0

const nonNegativeFinite = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0

const safeInt = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value)

function withoutZoneIndex<T extends object>(value: T): Omit<T, 'zoneIndex'> {
  const copy = {...value} as Record<string, unknown>
  delete copy.zoneIndex
  return copy as Omit<T, 'zoneIndex'>
}

function lookupSelectedMap(zoneId: string, act: number, character: number) {
  try {
    return selectedMap(zoneId, act, character)
  } catch {
    return null
  }
}

function sceneValid(scene: HfrSceneConfig | undefined): scene is HfrSceneConfig {
  return isRecord(scene) &&
    (scene.scene === 'play' || scene.scene === 'title') &&
    Number.isSafeInteger(scene.zoneIndex) && scene.zoneIndex >= 1 &&
    (scene.act === 1 || scene.act === 2) &&
    Number.isSafeInteger(scene.character) && scene.character >= 0 && scene.character <= 3 &&
    (scene.holdKey === null || typeof scene.holdKey === 'string') &&
    Number.isSafeInteger(scene.resolution) && scene.resolution >= 0 &&
    typeof scene.packagedRuntime === 'boolean'
}

function displayValid(display: DisplayEnvironment | undefined): display is DisplayEnvironment {
  return isRecord(display) &&
    (display.backend === 'metal' || display.backend === 'gl-egl' || display.backend === 'swiftshader') &&
    typeof display.headless === 'boolean' &&
    (display.glRenderer === null || typeof display.glRenderer === 'string') &&
    positiveFinite(display.devicePixelRatio)
}

function zoneCountValid(report: CapacityReport, scene: HfrSceneConfig) {
  const archiveCount = isRecord(report.archive) ? report.archive.zoneCount : undefined
  if (archiveCount !== undefined && archiveCount !== null &&
      (!Number.isSafeInteger(archiveCount) || archiveCount < 1)) return false
  if (report.zoneCount !== null && report.zoneCount !== undefined) {
    if (!Number.isSafeInteger(report.zoneCount) || report.zoneCount < 1) return false
    if (archiveCount !== undefined && archiveCount !== null && archiveCount !== report.zoneCount) return false
    return scene.zoneIndex <= report.zoneCount
  }
  return archiveCount === undefined || archiveCount === null || scene.zoneIndex <= archiveCount
}

// receipts list originals first, then numbered copies in the same order as layoutHeldZones
function compositionSlot(report: CapacityReport, slot: number) {
  if (report.composition == null) return undefined
  if (!isRecord(report.composition)) return null
  const {realZones, copies} = report.composition
  if (!Array.isArray(realZones) || !realZones.length || !Array.isArray(copies) ||
      realZones.some(id => typeof id !== 'string' || !id.trim()) ||
      new Set(realZones).size !== realZones.length) return null
  const count = realZones.length + copies.length
  const archiveCount = isRecord(report.archive) ? report.archive.zoneCount : undefined
  if (slot > count || (report.zoneCount ?? archiveCount ?? count) !== count) return null
  for (const [i, copy] of copies.entries()) {
    const source = realZones[i % realZones.length]
    const round = Math.floor(i / realZones.length) + 2
    if (!isRecord(copy) || copy.index !== realZones.length + i + 1 ||
        copy.source !== source || copy.id !== source + '-' + round) return null
  }
  return slot <= realZones.length ? realZones[slot - 1] : copies[slot - realZones.length - 1].id
}

function failuresValid(failures: HfrReport['physicalFailures']) {
  return failures === undefined ||
    (Array.isArray(failures) && failures.every(item => isRecord(item) && positiveFinite(item.targetHz)))
}

function hasModernIdentity(rate: RateRunReport) {
  return isRecord(rate.startState) && (rate.startState.zoneId !== undefined || rate.startState.stage !== undefined)
}

function hasModernTrialEvidence(rate: RateRunReport) {
  // older synthetic measurements already reported headroom, but never recorded progress, physical proof or zone identity
  return rate.progress !== undefined || rate.handoffs !== undefined || rate.tickResets !== undefined ||
    rate.physical !== undefined || hasModernIdentity(rate) ||
    (isRecord(rate.startState) && rate.startState.sandopolisSandJump !== undefined)
}

function hasModernReportSchema(report: CapacityReport) {
  return report.composition !== undefined || report.assets !== undefined ||
    (isRecord(report.summary) && report.summary.missingEvidence !== undefined) ||
    (isRecord(report.archive) && report.archive.clones !== undefined) ||
    (isRecord(report.workspace) && report.workspace.compileLimitChanges !== undefined) ||
    (isRecord(report.hfr) && (report.hfr.physicalFailures !== undefined || report.hfr.display?.mode === 'incomplete'))
}

// verify startState agrees w/ hfr.scene and maps.json, returning corroborated zone identity when present
function inspectTrialIdentity(scene: HfrSceneConfig, rate: RateRunReport): TrialIdentity {
  if (!isRecord(rate)) return {kind: 'invalid'}
  const start = rate.startState
  if (start === undefined || start === null) return {kind: 'missing'}
  if (!isRecord(start)) return {kind: 'invalid'}
  if (start.scene !== scene.scene || start.mode !== scene.scene ||
      start.unlocked !== true || start.resetBeforeRate !== true ||
      !Number.isSafeInteger(start.zoneIndex) || start.zoneIndex !== scene.zoneIndex) return {kind: 'invalid'}
  const {character = 0} = start
  if (character !== scene.character) return {kind: 'invalid'}

  const hasZoneId = start.zoneId !== undefined
  const hasStage = start.stage !== undefined
  if (scene.scene === 'title') {
    // navigation waits for the first title tick before it records a start
    if (!positiveFinite(start.titleTicks)) return {kind: 'invalid'}
    if (hasStage || start.act !== undefined || start.actShown !== undefined) return {kind: 'invalid'}
    if (!hasZoneId) return {kind: 'legacy'}
    if (typeof start.zoneId !== 'string' || !visibleStages.some(map => map.id === start.zoneId)) {
      return {kind: 'invalid'}
    }
    return {kind: 'verified', zoneId: start.zoneId, stage: null}
  }

  if (!positiveFinite(start.stage_ticks)) return {kind: 'invalid'}
  if (!hasZoneId && !hasStage) {
    // head combined stages kept s3k_act_shown even in zones that did not update it
    if (start.act !== scene.act) return {kind: 'invalid'}
    if (start.actShown !== undefined && start.actShown !== 1 && start.actShown !== 2) return {kind: 'invalid'}
    return {kind: 'legacy'}
  }
  // modern play routes record zoneId, stage and actShown together (including variant routes like ssz knuckles)
  if (!hasZoneId || !hasStage || typeof start.zoneId !== 'string' ||
      !Number.isSafeInteger(start.stage) || start.actShown !== scene.act) {
    return {kind: 'invalid'}
  }
  const route = lookupSelectedMap(start.zoneId, scene.act, scene.character)
  if (!route || start.act !== route.act || start.stage !== route.stage || start.actShown !== route.shown) {
    return {kind: 'invalid'}
  }
  return {kind: 'verified', zoneId: start.zoneId, stage: route.stage}
}

function resolveReportIdentity(hfr: HfrReport): ReportIdentity {
  if (!hfr.rates.length) return {kind: 'empty'}
  let resolved: TrialIdentity | null = null
  let first: RateRunReport['startState'] | undefined
  for (const rate of hfr.rates) {
    const current = inspectTrialIdentity(hfr.scene, rate)
    if (current.kind === 'invalid') return {kind: 'invalid'}
    if (current.kind === 'missing') continue
    if (!resolved) {
      resolved = current
      first = rate.startState
    } else if (!isDeepStrictEqual(first, rate.startState)) {
      // the runner rejects any trial that starts differently from the first one
      return {kind: 'invalid'}
    }
  }
  return resolved ?? {kind: 'missing'}
}

// head recorded an independent start for every requested rate, even without a zone id
function legacyReport(report: CapacityReport) {
  const {rates} = report.hfr!
  return !hasModernReportSchema(report) && rates.length > 0 &&
    rates.every(rate => isRecord(rate.startState) && !hasModernTrialEvidence(rate))
}

// only normalize slot-dependent zoneIndex when both reports prove the same zone/stage identity
function identityCompatible(
  base: CapacityReport,
  target: CapacityReport,
  leftId: ReportIdentity,
  rightId: ReportIdentity,
): {ok: boolean; normalizeSlot: boolean} {
  const left = base.hfr!, right = target.hfr!
  const sameArchive = left.sha256.toLowerCase() === right.sha256.toLowerCase()
  const sameSlot = left.scene.zoneIndex === right.scene.zoneIndex
  const a = compositionSlot(base, left.scene.zoneIndex)
  const b = compositionSlot(target, right.scene.zoneIndex)
  const recordedZone = a ?? b
  if ((sameArchive && !sameSlot) || leftId.kind === 'invalid' || rightId.kind === 'invalid' || a === null || b === null ||
      (a && b && a !== b) ||
      (recordedZone && leftId.kind === 'verified' && leftId.zoneId !== recordedZone) ||
      (recordedZone && rightId.kind === 'verified' && rightId.zoneId !== recordedZone)) {
    return {ok: false, normalizeSlot: false}
  }
  if (leftId.kind === 'verified' && rightId.kind === 'verified') {
    const same = leftId.zoneId === rightId.zoneId && leftId.stage === rightId.stage
    return {ok: same, normalizeSlot: same && !sameSlot}
  }
  if (!sameSlot) return {ok: false, normalizeSlot: false}
  const leftSchema = hasModernReportSchema(base), rightSchema = hasModernReportSchema(target)
  if ((leftSchema && leftId.kind === 'legacy') || (rightSchema && rightId.kind === 'legacy')) {
    return {ok: false, normalizeSlot: false}
  }
  if (leftId.kind === 'verified' || rightId.kind === 'verified') {
    const other = leftId.kind === 'verified' ? rightId : leftId
    return {ok: sameArchive && (other.kind === 'empty' || other.kind === 'missing'), normalizeSlot: false}
  }
  if ((leftId.kind === 'empty' && rightId.kind === 'missing') ||
      (leftId.kind === 'missing' && rightId.kind === 'empty')) {
    return {ok: false, normalizeSlot: false}
  }
  return {ok: sameArchive || (legacyReport(base) && legacyReport(target)), normalizeSlot: false}
}

function loadMismatch(base: CapacityReport, target: CapacityReport): {reason: string | null; normalizeSlot: boolean} {
  const a = base.hfr!, b = target.hfr!
  if (typeof a.sha256 !== 'string' || !SHA256_RE.test(a.sha256) ||
      typeof b.sha256 !== 'string' || !SHA256_RE.test(b.sha256)) {
    return {reason: 'invalid archive digest', normalizeSlot: false}
  }
  if (!displayValid(a.display) || !displayValid(b.display)) {
    return {reason: 'missing display environment', normalizeSlot: false}
  }
  if (Boolean(a.loadDiagnostics) !== Boolean(b.loadDiagnostics)) {
    return {reason: 'different load diagnostics mode', normalizeSlot: false}
  }
  if (!sceneValid(a.scene) || !sceneValid(b.scene) ||
      !zoneCountValid(base, a.scene) || !zoneCountValid(target, b.scene) ||
      !Array.isArray(a.rates) || !Array.isArray(b.rates) ||
      !isDeepStrictEqual(withoutZoneIndex(a.scene), withoutZoneIndex(b.scene))) {
    return {reason: 'different scene or player settings', normalizeSlot: false}
  }
  const identity = identityCompatible(base, target, resolveReportIdentity(a), resolveReportIdentity(b))
  if (!identity.ok) return {reason: 'different scene or player settings', normalizeSlot: false}
  if (!isRecord(a.settings) || !isRecord(b.settings) || !isDeepStrictEqual(a.settings, b.settings)) {
    return {reason: 'different archive settings', normalizeSlot: false}
  }
  const display = ({display}: HfrReport) =>
    [display.backend, display.headless, display.glRenderer, display.devicePixelRatio]
  if (!isDeepStrictEqual(display(a), display(b))) {
    return {reason: 'different display environments', normalizeSlot: false}
  }
  if (!failuresValid(a.physicalFailures) || !failuresValid(b.physicalFailures)) {
    return {reason: 'invalid physical failure evidence', normalizeSlot: false}
  }
  return {reason: null, normalizeSlot: identity.normalizeSlot}
}

function matchedRate(rate: RateRunReport) {
  return rate.rateMatched === true && Number.isSafeInteger(rate.frames) && rate.frames > 0 &&
    safeInt(rate.targetHz) && rate.targetHz >= TARGET_MIN_HZ && rate.targetHz <= TARGET_MAX_HZ &&
    positiveFinite(rate.effectiveHz) && positiveFinite(rate.achievedFps) &&
    withinRateTolerance(rate.effectiveHz, rate.targetHz) && withinRateTolerance(rate.achievedFps, rate.targetHz)
}

// measureRate rounds elapsed time to milliseconds before reporting rates to two decimal places
const measuredRate = (count: number, durationMs: number) => Math.round(count * 1000 / durationMs * 100) / 100

// simulationProgress allows one tick of quantization even in a short final window
function ticksOnTime({spanMs, ticks}: {spanMs: number; ticks: number}) {
  const expected = spanMs * 0.06
  return Number.isSafeInteger(ticks) && ticks >= 0 &&
    Math.abs(ticks - expected) <= Math.max(1, expected * RATE_TOLERANCE)
}

function windowsValid(
  progress: NonNullable<RateRunReport['progress']>,
  frames: RateRunReport['frameIntervalMs'],
  strict: boolean,
) {
  const {windows, renders, spanMs, ticks, longestGapMs, worstWindowError} = progress
  if (!Array.isArray(windows) || !windows.length || windows.length >= renders) return false
  const expected = spanMs * 0.06
  if (expected < 60 && worstWindowError !== 0) return false
  // if dropping one interval leaves under a second, simulationProgress measured only the whole span
  if (expected >= 60 && spanMs - frames.minMs + TIMING_ROUND_MS + PROGRESS_EPS < 1000 &&
      Math.abs(worstWindowError - Math.abs(ticks / expected - 1)) > PROGRESS_EPS) return false
  // the first draw reaching a second closes the window
  const maxWindowMs = 1000 + Math.min(longestGapMs, frames.maxMs + TIMING_ROUND_MS) + PROGRESS_EPS
  let elapsed = 0, counted = 0
  for (const [i, window] of windows.entries()) {
    if (!isRecord(window) || !positiveFinite(window.spanMs) || !ticksOnTime(window) ||
        (i < windows.length - 1 && window.spanMs < 1000) ||
        (strict && window.spanMs > maxWindowMs)) return false
    elapsed += window.spanMs
    counted += window.ticks
  }
  return counted === ticks && Math.abs(elapsed - spanMs) <= Number.EPSILON * spanMs * (windows.length + 1)
}

function progressValid(rate: RateRunReport, strict: boolean) {
  const progress = rate.progress
  if (!Array.isArray(rate.handoffs) || rate.handoffs.length > 0 || rate.tickResets !== 0 ||
      !isRecord(progress) || progress.passed !== true || progress.complete !== true ||
      !nonNegativeFinite(progress.longestGapMs) || progress.longestGapMs > 100 ||
      !nonNegativeFinite(progress.worstWindowError) || progress.worstWindowError > RATE_TOLERANCE ||
      !positiveFinite(progress.durationMs) || Math.round(progress.durationMs) !== rate.durationMs ||
      progress.durationMs < rate.sampleMs - 1 || progress.durationMs > rate.sampleMs + 100 ||
      !positiveFinite(progress.spanMs) || progress.spanMs > progress.durationMs ||
      progress.durationMs - progress.spanMs > 200 ||
      !ticksOnTime(progress) || progress.ticks > rate.simTicks ||
      !Number.isSafeInteger(progress.renders) || progress.renders < 2 || progress.renders > rate.frames) {
    return false
  }
  // at most min(renders, ticks + 1) tick advances partition durationMs, and both end gaps are bounded by longestGapMs
  const minLongestGapMs = progress.durationMs / (Math.min(progress.renders, progress.ticks + 1) + 1)
  if (progress.longestGapMs + PROGRESS_EPS < minLongestGapMs ||
      progress.durationMs - progress.spanMs > progress.longestGapMs * 2 + PROGRESS_EPS) {
    return false
  }
  // draws bound both the intervals & spanMs, so a complete set of intervals adds up to it
  const {samples, meanMs} = rate.frameIntervalMs
  const extraMs = samples * meanMs - progress.spanMs
  const slackMs = samples * TIMING_ROUND_MS + PROGRESS_EPS
  if (extraMs > slackMs || (strict && extraMs < -slackMs)) return false
  return windowsValid(progress, rate.frameIntervalMs, strict) &&
    measuredRate(progress.renders, rate.durationMs) === rate.achievedFps
}

// timingStats reads each percentile at a fixed rank, so shared ranks match & the ranks bound the mean
function timingValid(stats: RateRunReport['frameIntervalMs']) {
  if (!isRecord(stats) || !safeInt(stats.samples) || stats.samples < 0) return false
  const {samples, meanMs, minMs, p50Ms, p95Ms, p99Ms, maxMs} = stats
  const values = [minMs, p50Ms, p95Ms, p99Ms, maxMs]
  if (![meanMs, ...values].every(nonNegativeFinite)) return false
  if (!samples) return [meanMs, ...values].every(value => value === 0)
  const last = samples - 1
  const ranks = [0, Math.floor(0.5 * last), Math.floor(0.95 * last), Math.floor(0.99 * last), last]
  let least = minMs, most = minMs
  for (let i = 1; i < values.length; i++) {
    const count = ranks[i] - ranks[i - 1]
    if (count ? values[i] < values[i - 1] : values[i] !== values[i - 1]) return false
    if (!count) continue
    least += values[i - 1] * (count - 1) + values[i]
    most += values[i] * count
  }
  // the mean & the percentiles are rounded separately
  const slackMs = samples * TIMING_ROUND_MS * 2 + PROGRESS_EPS
  return samples * meanMs >= least - slackMs && samples * meanMs <= most + slackMs
}

// intervals & steps are each measured back to back inside a trial whose duration is rounded to 1 ms
const fitsDuration = ({samples, meanMs}: RateRunReport['frameIntervalMs'], durationMs: number) =>
  samples * meanMs <= durationMs + 0.5 + samples * TIMING_ROUND_MS + PROGRESS_EPS

function baseRateEvidenceValid(report: HfrReport, rate: RateRunReport) {
  return matchedRate(rate) && timingValid(rate.frameIntervalMs) && timingValid(rate.stepDurationMs) &&
    Number.isSafeInteger(rate.warmupMs) && rate.warmupMs >= 0 &&
    positiveFinite(rate.sampleMs) && rate.sampleMs >= 1 &&
    positiveFinite(rate.durationMs) &&
    fitsDuration(rate.frameIntervalMs, rate.durationMs) && fitsDuration(rate.stepDurationMs, rate.durationMs) &&
    positiveFinite(rate.cssWidth) && positiveFinite(rate.cssHeight) &&
    positiveFinite(rate.viewportWidth) && positiveFinite(rate.viewportHeight) &&
    positiveFinite(rate.backingWidth) && positiveFinite(rate.backingHeight) &&
    nonNegativeFinite(rate.resolution) && rate.resolution === report.scene?.resolution &&
    (!rate.resolution || rate.backingHeight === rate.resolution)
}

// head runs only required matched effective/achieved fps and supported fallback tick fields
function legacyRateEvidenceValid(report: HfrReport, rate: RateRunReport) {
  const frameSamples = rate.frameIntervalMs?.samples
  const stepSamples = rate.stepDurationMs?.samples
  return baseRateEvidenceValid(report, rate) &&
    typeof rate.tickField === 'string' && LEGACY_TICK_FIELDS.has(rate.tickField) &&
    safeInt(frameSamples) && frameSamples >= (rate.frames > 1 ? 1 : 0) && frameSamples < rate.frames &&
    safeInt(stepSamples) && stepSamples > 0 && stepSamples <= rate.frames &&
    safeInt(rate.simTicks) && rate.simTicks >= 0 &&
    nonNegativeFinite(rate.simTicksPerSec)
}

function sustainedRateValid(report: HfrReport, rate: RateRunReport) {
  // head never recorded progress, so a synthetic trial w/ it is complete. physical fixtures can omit the zone id
  const strict = rate.schedulingMode === 'synthetic-interval' || hasModernIdentity(rate)
  const renders = rate.progress?.renders
  const frameSamples = rate.frameIntervalMs?.samples
  const stepSamples = rate.stepDurationMs?.samples
  const samplesValid = safeInt(frameSamples) && safeInt(stepSamples) &&
    (strict
      ? safeInt(renders) && frameSamples === renders - 1 && stepSamples === rate.frames
      : frameSamples > 0 && (!safeInt(renders) || frameSamples <= renders - 1) &&
        stepSamples > 0 && stepSamples <= rate.frames)
  return baseRateEvidenceValid(report, rate) && rate.tickField === 'hfr_tick' &&
    rate.durationMs >= rate.sampleMs - 1 && rate.durationMs <= rate.sampleMs + 100 &&
    samplesValid &&
    withinRateTolerance(rate.frames * 1000 / rate.durationMs, rate.targetHz) &&
    Number.isSafeInteger(rate.simTicks) && rate.simTicks > 0 &&
    rate.simTicksPerSec === measuredRate(rate.simTicks, rate.durationMs) && withinRateTolerance(rate.simTicksPerSec, 60) &&
    progressValid(rate, strict)
}

export function syntheticTrial(report: HfrReport, rate: RateRunReport) {
  const display = isRecord(report) ? report.display : undefined
  return isRecord(display) && isRecord(rate) &&
    (display.mode === 'synthetic' || display.mode === 'mixed') &&
    rate.schedulingMode === 'synthetic-interval' && rate.displayMode === 'synthetic' && !rate.physical
}

export function syntheticTrialValid(report: HfrReport, rate: RateRunReport) {
  if (!syntheticTrial(report, rate)) return false
  const clampedHz = Math.min(SYNTHETIC_MAX_HZ, Math.max(1, rate.targetHz))
  if (rate.effectiveHz !== round2(1000 / Math.floor(1000 / clampedHz))) return false
  if (!hasModernTrialEvidence(rate)) return legacyRateEvidenceValid(report, rate)
  return sustainedRateValid(report, rate)
}

function physicalScheduleValid({display}: HfrReport, rate: RateRunReport) {
  const hz = display.measuredDisplayHz
  if (display.headless !== false || !positiveFinite(hz) || rate.displayMode !== 'physical-display' ||
      (display.mode !== 'physical-display' && display.mode !== 'mixed')) return false
  if (rate.schedulingMode === 'display-raf') {
    return withinRateTolerance(hz, rate.targetHz) && rate.effectiveHz === round2(hz)
  }
  return rate.schedulingMode === 'display-raf-paced' && hz > rate.targetHz * (1 + RATE_TOLERANCE) &&
    rate.targetHz >= PACER_MIN_HZ && rate.targetHz <= PACER_MAX_HZ && rate.effectiveHz === rate.targetHz
}

export function physicalTrialValid(report: HfrReport, rate: RateRunReport) {
  if (!isRecord(report) || !isRecord(rate) || !sceneValid(report.scene)) return false
  const start = inspectTrialIdentity(report.scene, rate).kind
  if (start === 'invalid' || start === 'missing') return false
  const {display} = report
  const evidence = rate.physical
  const monitor = isRecord(evidence) ? evidence.monitor : undefined
  // saved JSON can contain non-strings where the live monitor check uses string operations
  if (!isRecord(display) || !isRecord(evidence) || !isRecord(monitor) ||
      ![monitor.connector, monitor.name, monitor.window, monitor.driver, monitor.edidSha256].every(v => typeof v === 'string') ||
      ![monitor.pid, monitor.width, monitor.height, monitor.refreshRate,
        evidence.controlHz, evidence.controlMs, evidence.focusChecks].every(positiveFinite) ||
      !physicalEvidenceValid(evidence) ||
      !physicalScheduleValid(report, rate) || display.hardwareGpu !== true ||
      (display.backend !== 'gl-egl' && display.backend !== 'metal') || display.glRenderer !== evidence.renderer ||
      !positiveFinite(display.measuredDisplayHz) ||
      !withinRateTolerance(display.measuredDisplayHz, evidence.monitor.refreshRate)) return false
  if (!sustainedRateValid(report, rate)) return false
  return rate.schedulingMode === 'display-raf'
    ? withinRateTolerance(evidence.controlHz, rate.targetHz)
    : evidence.controlHz >= rate.targetHz
}

function trialMismatch(a: RateRunReport, b: RateRunReport, normalizeSlot: boolean) {
  if ((Array.isArray(a.handoffs) && a.handoffs.length > 0) || (Array.isArray(b.handoffs) && b.handoffs.length > 0)) {
    return 'map handoff during sample'
  }
  if ((typeof a.tickResets === 'number' && a.tickResets > 0) || (typeof b.tickResets === 'number' && b.tickResets > 0)) {
    return 'simulation clock reset during sample'
  }
  if (!isRecord(a.startState) || !isRecord(b.startState) ||
      typeof a.tickField !== 'string' || !a.tickField || typeof b.tickField !== 'string' || !b.tickField) {
    return 'missing independent start evidence'
  }
  const startA = normalizeSlot ? withoutZoneIndex(a.startState) : a.startState
  const startB = normalizeSlot ? withoutZoneIndex(b.startState) : b.startState
  if (a.tickField !== b.tickField || !isDeepStrictEqual(startA, startB)) return 'different starting states'
  const sameRate = a.schedulingMode === 'display-raf'
    ? positiveFinite(a.effectiveHz) && positiveFinite(b.effectiveHz) &&
      withinRateTolerance(Math.max(a.effectiveHz, b.effectiveHz), Math.min(a.effectiveHz, b.effectiveHz))
    : a.effectiveHz === b.effectiveHz
  if (a.schedulingMode !== b.schedulingMode || a.displayMode !== b.displayMode || !sameRate) {
    return 'different scheduling'
  }
  const dimensions = (rate: RateRunReport) => [
    rate.resolution, rate.cssWidth, rate.cssHeight, rate.backingWidth, rate.backingHeight,
    rate.viewportWidth, rate.viewportHeight, rate.warmupMs, rate.sampleMs,
  ]
  if (!isDeepStrictEqual(dimensions(a), dimensions(b))) return 'different presentation or timing windows'
  if (![a, b].every(matchedRate)) return 'requested rate missed'
  return null
}

export function pairTrials(base: CapacityReport, target: CapacityReport) {
  const excludedTrials: string[] = []
  const pairs: [RateRunReport, RateRunReport][] = []
  const left = isRecord(base) ? base.hfr : null
  const right = isRecord(target) ? target.hfr : null
  if (!isRecord(left) || !isRecord(right)) return {compareLoads: false, excludedTrials, pairs}
  for (const report of [base, target]) {
    if (report.archive && (!isRecord(report.archive) || report.archive.sha256 !== report.hfr?.sha256)) {
      throw new Error('HFR measurement and archive digests differ')
    }
  }
  const {reason, normalizeSlot} = loadMismatch(base, target)
  if (reason) return {compareLoads: false, excludedTrials: ['HFR measurements, ' + reason], pairs}
  const legacy = legacyReport(base) && legacyReport(target)
  const failures = [...(left.physicalFailures ?? []), ...(right.physicalFailures ?? [])]
  const invalidTargetHz = [...left.rates, ...right.rates].some(rate => !positiveFinite(rate.targetHz))
  const rates = new Set(
    [...left.rates, ...right.rates, ...failures].map(rate => rate.targetHz).filter(positiveFinite),
  )
  for (const hz of [...rates].sort((a, b) => a - b)) {
    const a = left.rates.filter(rate => rate.targetHz === hz)
    const b = right.rates.filter(rate => rate.targetHz === hz)
    let mismatch = a.length === 1 && b.length === 1 ? trialMismatch(a[0], b[0], normalizeSlot) : 'missing or duplicate trial'
    if (!mismatch && a[0].schedulingMode === 'display-raf-paced') {
      const x = left.display.measuredDisplayHz, y = right.display.measuredDisplayHz
      if (!positiveFinite(x) || !positiveFinite(y) || !withinRateTolerance(Math.max(x, y), Math.min(x, y))) {
        mismatch = 'different display cadence'
      }
    }
    if (failures.some(failure => failure.targetHz === hz)) mismatch = 'incomplete physical trial'
    if (!mismatch && a[0].schedulingMode === 'synthetic-interval') {
      if (!syntheticTrial(left, a[0]) || !syntheticTrial(right, b[0])) mismatch = 'inconsistent display mode'
      else if ((!legacy && (!a[0].progress || !b[0].progress)) ||
          !syntheticTrialValid(left, a[0]) || !syntheticTrialValid(right, b[0])) mismatch = 'incomplete synthetic trial'
    } else if (!mismatch && legacy) {
      // comparison only. head never collected monitor or progress evidence for physical eligibility
      if (!physicalScheduleValid(left, a[0]) || !physicalScheduleValid(right, b[0]) ||
          !legacyRateEvidenceValid(left, a[0]) || !legacyRateEvidenceValid(right, b[0])) mismatch = 'incomplete physical trial'
    } else if (!mismatch) {
      if (!physicalTrialValid(left, a[0]) || !physicalTrialValid(right, b[0])) mismatch = 'incomplete physical trial'
      else if (a[0].physical!.monitor.edidSha256 !== b[0].physical!.monitor.edidSha256) mismatch = 'different physical monitors'
    }
    if (mismatch) excludedTrials.push(hz + ' Hz, ' + mismatch)
    else pairs.push([a[0], b[0]])
  }
  if (invalidTargetHz) excludedTrials.push('invalid target Hz, malformed trial')
  return {compareLoads: true, excludedTrials, pairs}
}
