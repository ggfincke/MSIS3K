// tools/verify/scratch-campaign.ts
// distinct turbowarp scaffolding route for full 12-act 13-boss replay, checkpoints, save sampling and reference comparison

import {mkdir, readFile, stat, writeFile} from 'node:fs/promises'
import {join, resolve} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {bootVmInPage, openRuntimeSession} from './scratch-browser.ts'
import {
  CAMPAIGN_TRACE_FIELDS, COMPACT_ASSET_LIMIT, COMPACT_SAVE_LIMIT, EXPECTED_CAMPAIGN_ACTS, EXPECTED_CAMPAIGN_BOSSES,
  inspectArchiveStatic, loadCompactSlots, type CampaignEdge, type CaseResult, type CaseRunContext, type CliOptions,
  type SaveSample,
} from './scratch-types.ts'

// scripted angel island opening encounter sets obj_boss_hp=96 in act 1 and resets 96->0 on act 2 entry
const AIZ_OPENING_NONBOSS_COUNTER = 96

type TraceRow = (string | number)[]
type AppliedEdge = [number, number, number, string, boolean]

interface ReferenceReceipt {
  path: string
  keys?: CampaignEdge[][]
  trace: TraceRow[]
  applied: AppliedEdge[]
  end: TraceRow
  status: string
}

// resolve either a direct receipt.json path or a historical campaign folder holding receipt.json
export async function loadReferenceReceipt(refPath: string): Promise<ReferenceReceipt> {
  const resolved = resolve(refPath)
  const info = await stat(resolved)
  const file = info.isDirectory() ? join(resolved, 'receipt.json') : resolved
  const parsed = JSON.parse(await readFile(file, 'utf8'))
  if (!Array.isArray(parsed.trace) || !Array.isArray(parsed.applied) || !Array.isArray(parsed.end)) {
    throw new Error('Reference campaign receipt missing trace, applied, or end: ' + file)
  }
  return {
    path: file,
    keys: parsed.keys,
    trace: parsed.trace,
    applied: parsed.applied,
    end: parsed.end,
    status: String(parsed.status ?? ''),
  }
}

interface BossFightRun {
  act: number
  startHp: number
  run: number[]
}

interface InvalidBossHpRun {
  act: number
  startIndex: number
  values: number[]
  endedAtZero: boolean
}

// summarize per-act scores, visited acts and run-length compressed boss HP trajectories from 21-field trace rows
function analyzeTrace(trace: TraceRow[]) {
  const actsVisited = new Set<number>()
  const lastSampleScores: Record<string, number> = {}
  const bossHpRuns: Record<string, number[]> = {}
  const checkpoints: Record<string, {firstTick: number, lastTick: number, score: number, phase: string}> = {}
  let act2Leading96StartedOnEnter = false
  let act2Leading96Defeated = false

  for (const row of trace) {
    const act = Number(row[0])
    const tick = Number(row[1])
    const score = Number(row[13])
    const bossHp = Number(row[14])
    const bossDefeated = Number(row[15])
    const phase = String(row[18])
    if (!Number.isInteger(act) || act < 1 || act > EXPECTED_CAMPAIGN_ACTS) continue
    const key = String(act)
    actsVisited.add(act)
    lastSampleScores[key] = score
    const runs = (bossHpRuns[key] ??= [])
    const changed = runs.length === 0 || runs.at(-1) !== bossHp
    if (act === 2) {
      if (runs.length === 0 && bossHp === AIZ_OPENING_NONBOSS_COUNTER && phase === 'enter') {
        act2Leading96StartedOnEnter = true
      }
      if (runs.length === 1 && runs[0] === AIZ_OPENING_NONBOSS_COUNTER) {
        if (bossHp === AIZ_OPENING_NONBOSS_COUNTER && bossDefeated > 0) act2Leading96Defeated = true
        if (bossHp === 0 && bossDefeated > 0) act2Leading96Defeated = true
      }
    }
    if (changed) runs.push(bossHp)
    if (!checkpoints[key]) {
      checkpoints[key] = {firstTick: tick, lastTick: tick, score, phase}
    } else {
      checkpoints[key].lastTick = tick
      checkpoints[key].score = score
      checkpoints[key].phase = phase
    }
  }

  // validate fight runs from raw bossHpRuns, excluding only the exact act 2 leading 96->0 scripted reset
  const bossFights: BossFightRun[] = []
  const excludedNonBossResets: {act: number, fromHp: number, toHp: number}[] = []
  const invalidBossHpRuns: InvalidBossHpRun[] = []
  const act1CarriedOpeningCounter = bossHpRuns['1']?.at(-1) === AIZ_OPENING_NONBOSS_COUNTER

  for (let act = 1; act <= EXPECTED_CAMPAIGN_ACTS; act++) {
    const runs = bossHpRuns[String(act)] ?? []
    let i = 0
    while (i < runs.length) {
      if (!(runs[i] > 0)) {
        i++
        continue
      }
      const startIndex = i
      while (i < runs.length && runs[i] > 0) i++
      const values = runs.slice(startIndex, i)
      const endedAtZero = i < runs.length && runs[i] === 0

      if (act === 1 && !endedAtZero && values.length === 1 && values[0] === AIZ_OPENING_NONBOSS_COUNTER) {
        continue
      }
      if (
        act === 2
        && startIndex === 0
        && endedAtZero
        && values.length === 1
        && values[0] === AIZ_OPENING_NONBOSS_COUNTER
        && act1CarriedOpeningCounter
        && act2Leading96StartedOnEnter
        && !act2Leading96Defeated
      ) {
        excludedNonBossResets.push({act, fromHp: AIZ_OPENING_NONBOSS_COUNTER, toHp: 0})
        continue
      }

      const validCountdown = endedAtZero
        && values.length >= 2
        && values.at(-1) === 1
        && values.every((hp, idx) => idx === 0 || hp === values[idx - 1] - 1)
      if (validCountdown) {
        bossFights.push({act, startHp: values[0], run: [...values, 0]})
      } else {
        invalidBossHpRuns.push({act, startIndex, values, endedAtZero})
      }
    }
  }

  return {
    actsVisited: [...actsVisited].sort((a, b) => a - b),
    lastSampleScores,
    bossHpRuns,
    bossDefeats: bossFights.length,
    bossFights,
    excludedNonBossResets,
    invalidBossHpRuns,
    checkpoints,
  }
}

// compare applied [act, tick, key, down] tuples and collect per-act frame offsets when timing shifts only on loads
function compareAppliedEdges(actual: AppliedEdge[], expected: AppliedEdge[]) {
  const sameLength = actual.length === expected.length
  let firstMismatch: Record<string, unknown> | null = null
  const offsetsByAct: Record<string, Set<number>> = {}
  const count = Math.min(actual.length, expected.length)
  for (let i = 0; i < count; i++) {
    const a = actual[i]
    const b = expected[i]
    if (a[1] !== b[1] || a[2] !== b[2] || a[3] !== b[3] || a[4] !== b[4]) {
      firstMismatch = {index: i, actual: a, expected: b}
      break
    }
    const actKey = String(a[1])
    ;(offsetsByAct[actKey] ??= new Set()).add(a[0] - b[0])
  }
  const absoluteFrameOffsets = Object.fromEntries(
    Object.entries(offsetsByAct).map(([act, set]) => [act, [...set].sort((x, y) => x - y)]),
  )
  return {
    sameAppliedActTicksAndButtons: sameLength && firstMismatch === null,
    actualCount: actual.length,
    expectedCount: expected.length,
    firstMismatch,
    absoluteFrameOffsets,
  }
}

function compareTerminalVector(actual: TraceRow | null, expected: TraceRow): {matched: boolean, diffs: Record<string, unknown>[]} {
  if (!actual || actual.length !== expected.length) {
    return {matched: false, diffs: [{field: 'length', actual: actual?.length ?? null, expected: expected.length}]}
  }
  const diffs: Record<string, unknown>[] = []
  for (let i = 0; i < expected.length; i++) {
    const a = actual[i]
    const b = expected[i]
    const field = CAMPAIGN_TRACE_FIELDS[i] ?? String(i)
    const numA = typeof a === 'number' || (typeof a === 'string' && a !== '' && Number.isFinite(Number(a)))
    const numB = typeof b === 'number' || (typeof b === 'string' && b !== '' && Number.isFinite(Number(b)))
    const same = numA && numB ? Math.abs(Number(a) - Number(b)) < 1e-6 : String(a) === String(b)
    if (!same) diffs.push({field, actual: a, expected: b})
  }
  return {matched: diffs.length === 0, diffs}
}

// compact-campaign-tw: full 12-act 13-boss replay in distinct turbowarp scaffolding route with reference comparison
export async function runCompactCampaignTw(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const archivePath = resolve(opts.compact!)
  const keysPath = resolve(opts.campaignKeys!)
  const keysJson = JSON.parse(await readFile(keysPath, 'utf8'))
  const route: CampaignEdge[][] = keysJson.keys
  if (!Array.isArray(route) || route.length !== 10) {
    throw new Error(`Expected 10 campaign key segments in ${keysPath}, got ${Array.isArray(route) ? route.length : typeof route}`)
  }
  const reference = await loadReferenceReceipt(opts.campaignReference!)
  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const {slots, manifestUsed} = await loadCompactSlots(archivePath, staticInfo.sha256, opts.manifest)
  ctx?.throwIfAborted()

  const session = await openRuntimeSession({mode: 'turbowarp', archivePath, gl: opts.gl, ctx})
  try {
    const boot = await bootVmInPage(session, {slots, seed: 7001, deterministicStep: true, syncGpu: false})
    const startState = await session.page.evaluate(async (cfg: {route: CampaignEdge[][], fields: readonly string[], limit: number}) => {
      const g = (window as any).__msis3
      g.vm.greenFlag()
      await g.until(() => g.v('campaign phase') === 'title', 2000)
      g.index()
      g.tap('z')
      await g.until(() => g.v('campaign phase') === 'play' && g.n('campaign act index') === 1 && g.n('stage_ticks') >= 2, 3500)
      g.index()
      const data = () => cfg.fields.map(k => g.v(k))
      const saveSamples: SaveSample[] = []
      const recordSave = (label: string) => {
        const bytes = g.saveBytes()
        saveSamples.push({
          label,
          phase: String(g.v('campaign phase')),
          act: g.n('campaign act index'),
          tick: g.n('stage_ticks'),
          transitionState: g.n('s3k_transition_state'),
          bytes,
          headroom: cfg.limit - bytes,
          withinLimit: bytes <= cfg.limit,
        })
      }
      recordSave('campaign-start-act1')
      ;(window as any).__campaign = {
        tapes: cfg.route,
        data,
        saveSamples,
        recordSave,
        cursor: {position: 0, segment: 0, frame: 0},
        prevPhase: String(g.v('campaign phase')),
        prevTransition: g.n('s3k_transition_state'),
        prevBossDefeated: g.n('obj_boss_defeated'),
      }
      return data()
    }, {route, fields: CAMPAIGN_TRACE_FIELDS, limit: COMPACT_SAVE_LIMIT})

    const trace: TraceRow[] = []
    const applied: AppliedEdge[] = []
    let cause = ''
    let endRow: TraceRow | null = null
    let totalFrames = 0

    // step in 500-frame chunks (matching historical link.ts) up to 70,000 frames max
    for (let offset = 0; offset < 70_000; offset += 500) {
      ctx?.throwIfAborted()
      const chunk = await session.page.evaluate(() => {
        const g = (window as any).__msis3
        const state = (window as any).__campaign
        const c = state.cursor
        const chunkTrace: (string | number)[][] = []
        const chunkApplied: [number, number, number, string, boolean][] = []
        let stopCause = ''

        for (let j = 0; j < 500; j++) {
          const map = g.n('campaign act index')
          const tick = g.n('stage_ticks')
          const phase = String(g.v('campaign phase'))
          const trans = g.n('s3k_transition_state')
          const defeated = g.n('obj_boss_defeated')

          if (phase !== state.prevPhase) {
            if (phase === 'enter' || phase === 'complete') state.recordSave(`phase-${phase}-act${map}`)
            state.prevPhase = phase
          }
          if (trans !== state.prevTransition) {
            if (trans > 0) state.recordSave(`tally-${trans}-act${map}`)
            state.prevTransition = trans
          }
          if (defeated > state.prevBossDefeated) {
            state.recordSave(`boss-defeated-act${map}`)
          }
          state.prevBossDefeated = defeated

          if (phase === 'complete') {
            stopCause = 'complete'
            break
          }
          if (phase === 'play') {
            if (g.n('deaths') || g.n('s3k_dead')) {
              stopCause = 'death'
              break
            }
            const idx = map <= 2 ? 0 : map <= 9 ? map - 2 : map - 3
            if (idx !== c.segment) {
              g.hold([])
              c.segment = idx
              c.position = 0
            }
            const tape = state.tapes[idx]
            if (!tape) {
              stopCause = 'missing-segment-' + idx
              break
            }
            while (c.position < tape.length && tape[c.position][0] <= tick) {
              const [, key, down] = tape[c.position++]
              g.press(key, down)
              chunkApplied.push([c.frame, map, tick, key, down])
            }
            if (tick > tape.at(-1)[0] + 3900) {
              stopCause = 'tape-end'
              break
            }
          }
          if (c.frame % 8 === 0) chunkTrace.push(state.data())
          g.step()
          c.frame++
        }
        return {end: state.data(), trace: chunkTrace, applied: chunkApplied, cause: stopCause, frame: c.frame}
      })

      trace.push(...chunk.trace)
      applied.push(...chunk.applied)
      endRow = chunk.end
      totalFrames = chunk.frame
      if (chunk.cause) {
        cause = chunk.cause
        break
      }
    }

    ctx?.throwIfAborted()
    const tail = await session.page.evaluate(async () => {
      const g = (window as any).__msis3
      const state = (window as any).__campaign
      g.hold([])
      state.recordSave('campaign-end')
      const {png, ...finalFrame} = await g.frameDigest(true)
      const samples: SaveSample[] = state.saveSamples
      const peak = samples.reduce((best, cur) => (cur.bytes > best.bytes ? cur : best), samples[0])
      return {samples, peak, finalFrame, png, contextLost: g.renderer.gl.isContextLost()}
    })

    const actualAnalysis = analyzeTrace(trace)
    const refAnalysis = analyzeTrace(reference.trace)
    const appliedComparison = compareAppliedEdges(applied, reference.applied)
    const terminalComparison = compareTerminalVector(endRow, reference.end)
    const sameKeys = reference.keys ? isDeepStrictEqual(route, reference.keys) : true
    const scoresMatch = isDeepStrictEqual(actualAnalysis.lastSampleScores, refAnalysis.lastSampleScores)
    const bossRunsMatch = isDeepStrictEqual(actualAnalysis.bossHpRuns, refAnalysis.bossHpRuns)

    ctx?.throwIfAborted()
    const outDir = join(opts.out, 'compact-campaign-tw')
    await mkdir(outDir, {recursive: true})
    ctx?.throwIfAborted()
    const finalFramePath = join(outDir, 'final-frame.png')
    await writeFile(finalFramePath, Buffer.from(tail.png, 'base64'))
    const summaryPath = join(outDir, 'campaign-summary.json')
    const summary = {
      archive: archivePath,
      archiveSha256: staticInfo.sha256,
      keysPath,
      referencePath: reference.path,
      status: cause || 'timeout',
      completedFrame: totalFrames,
      startState,
      endRow,
      traceRows: trace.length,
      appliedEdges: applied.length,
      actualAnalysis,
      refAnalysis,
      appliedComparison,
      terminalComparison,
      saveSampleCount: tail.samples.length,
      peakSave: tail.peak,
      saveSamples: tail.samples,
    }
    ctx?.throwIfAborted()
    await writeFile(summaryPath, JSON.stringify(summary, null, 2) + '\n')

    const checks: Record<string, boolean> = {
      staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
      noBrokenAssets: boot.brokenAssets.length === 0,
      completedCampaign: cause === 'complete' && endRow !== null && String(endRow[18]) === 'complete' && Number(endRow[10]) === 0,
      allTwelveActsVisited: actualAnalysis.actsVisited.length === EXPECTED_CAMPAIGN_ACTS
        && actualAnalysis.actsVisited.every((act, i) => act === i + 1),
      allThirteenBossesDefeated: actualAnalysis.bossDefeats === EXPECTED_CAMPAIGN_BOSSES
        && actualAnalysis.bossFights.length === EXPECTED_CAMPAIGN_BOSSES
        && actualAnalysis.invalidBossHpRuns.length === 0,
      bossRunsMatchReference: bossRunsMatch
        && refAnalysis.bossDefeats === EXPECTED_CAMPAIGN_BOSSES
        && refAnalysis.invalidBossHpRuns.length === 0,
      perActScoresMatchReference: scoresMatch,
      appliedInputsMatchReference: appliedComparison.sameAppliedActTicksAndButtons,
      terminalStateMatchesReference: terminalComparison.matched && reference.status === 'complete',
      identicalInputKeys: sameKeys,
      allSaveSamplesUnderLimit: boot.freshBytes <= COMPACT_SAVE_LIMIT
        && tail.samples.length > 0 && tail.samples.every((s: SaveSample) => s.withinLimit),
      finalFrameRendered: tail.finalFrame.nonEmpty && !tail.contextLost,
      cleanBrowser: session.errors.length === 0 && session.unexpected.length === 0,
    }
    const incomplete = cause !== 'complete'
      || actualAnalysis.actsVisited.length < EXPECTED_CAMPAIGN_ACTS
      || actualAnalysis.bossDefeats < EXPECTED_CAMPAIGN_BOSSES
    const passed = !incomplete && Object.values(checks).every(Boolean)
    return {
      caseId: 'compact-campaign-tw',
      target: 'compact',
      engine: 'turbowarp',
      status: passed ? 'passed' : incomplete ? 'incomplete' : 'failed',
      passed,
      incomplete,
      durationMs: Date.now() - started,
      saveLimit: COMPACT_SAVE_LIMIT,
      assetLimit: COMPACT_ASSET_LIMIT,
      archive: archivePath,
      archiveSha256: staticInfo.sha256,
      errors: [...session.errors, ...session.unexpected.map(u => 'unexpected request: ' + u)],
      checks,
      evidence: {
        manifestUsed,
        summaryPath,
        keysPath,
        referencePath: reference.path,
        boot,
        cause: cause || 'timeout',
        completedFrame: totalFrames,
        traceRows: trace.length,
        appliedEdges: applied.length,
        actsVisited: actualAnalysis.actsVisited,
        bossDefeats: actualAnalysis.bossDefeats,
        bossFights: actualAnalysis.bossFights,
        excludedNonBossResets: actualAnalysis.excludedNonBossResets,
        invalidBossHpRuns: actualAnalysis.invalidBossHpRuns,
        checkpoints: actualAnalysis.checkpoints,
        lastSampleScores: actualAnalysis.lastSampleScores,
        appliedComparison,
        terminalComparison,
        peakSave: tail.peak,
        saveSampleCount: tail.samples.length,
        finalFramePath,
        finalFrame: tail.finalFrame,
      },
    }
  } finally {
    await session.close()
  }
}
