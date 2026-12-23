// tools/capacity/capacity-comparison.ts
// pair independently started trials only when the two reports measured the same workload

import {withinRateTolerance} from './capacity-rates.ts'
import {isDeepStrictEqual} from 'node:util'
import type {CapacityReport, HfrReport, RateRunReport} from './capacity-types.ts'

function loadMismatch(a: HfrReport, b: HfrReport) {
  if (Boolean(a.loadDiagnostics) !== Boolean(b.loadDiagnostics)) return 'different load diagnostics mode'
  if (!isDeepStrictEqual(a.scene, b.scene)) return 'different scene or player settings'
  if (!isDeepStrictEqual(a.settings, b.settings)) return 'different archive settings'
  const display = ({display}: HfrReport) =>
    [display.backend, display.headless, display.glRenderer, display.devicePixelRatio]
  if (!isDeepStrictEqual(display(a), display(b))) return 'different display environments'
  return null
}

function trialMismatch(a: RateRunReport, b: RateRunReport) {
  if (!a.startState || !b.startState || !a.tickField || !b.tickField) return 'missing independent start evidence'
  if (a.tickField !== b.tickField || !isDeepStrictEqual(a.startState, b.startState)) return 'different starting states'
  const sameRate = a.schedulingMode === 'display-raf'
    ? withinRateTolerance(Math.max(a.effectiveHz, b.effectiveHz), Math.min(a.effectiveHz, b.effectiveHz))
    : a.effectiveHz === b.effectiveHz
  if (a.schedulingMode !== b.schedulingMode || a.displayMode !== b.displayMode || !sameRate)
    return 'different scheduling'
  const dimensions = (rate: RateRunReport) => [
    rate.resolution, rate.cssWidth, rate.cssHeight, rate.backingWidth, rate.backingHeight,
    rate.viewportWidth, rate.viewportHeight, rate.warmupMs, rate.sampleMs,
  ]
  if (!isDeepStrictEqual(dimensions(a), dimensions(b))) return 'different presentation or timing windows'
  if (![a, b].every(rate => rate.rateMatched && rate.frames > 0 &&
    withinRateTolerance(rate.effectiveHz, rate.targetHz) && withinRateTolerance(rate.achievedFps, rate.targetHz)))
    return 'requested rate missed'
  return null
}

export function pairTrials(base: CapacityReport, target: CapacityReport) {
  const excludedTrials: string[] = []
  const pairs: [RateRunReport, RateRunReport][] = []
  const left = base.hfr, right = target.hfr
  if (!left || !right) return {compareLoads: false, excludedTrials, pairs}
  for (const report of [base, target]) {
    if (report.archive && report.archive.sha256 !== report.hfr?.sha256)
      throw new Error('HFR measurement and archive digests differ')
  }
  const reason = loadMismatch(left, right)
  if (reason) return {compareLoads: false, excludedTrials: ['HFR measurements, ' + reason], pairs}
  const rates = new Set([...left.rates, ...right.rates].map(rate => rate.targetHz))
  for (const hz of [...rates].sort((a, b) => a - b)) {
    const a = left.rates.filter(rate => rate.targetHz === hz)
    const b = right.rates.filter(rate => rate.targetHz === hz)
    let mismatch = a.length === 1 && b.length === 1 ? trialMismatch(a[0], b[0]) : 'missing or duplicate trial'
    if (!mismatch && a[0].schedulingMode === 'display-raf-paced') {
      const x = left.display.measuredDisplayHz, y = right.display.measuredDisplayHz
      if (!x || !y || !withinRateTolerance(Math.max(x, y), Math.min(x, y))) mismatch = 'different display cadence'
    }
    if (mismatch) excludedTrials.push(hz + ' Hz, ' + mismatch)
    else pairs.push([a[0], b[0]])
  }
  return {compareLoads: true, excludedTrials, pairs}
}
