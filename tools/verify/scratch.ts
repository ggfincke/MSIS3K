// tools/verify/scratch.ts
// per-case scratch runtime verification cli emitting json evidence for compact and hydrocity targets

import './entry.ts'
import {mkdir} from 'node:fs/promises'
import {join, resolve} from 'node:path'
import {parseArgs} from 'node:util'
import {atomic} from './batch.ts'
import {
  getCaseSpec, getCaseSpecs, missingRequiredFlags, parseCampaignProfile, resolveCasesForCampaign,
  type CampaignProfile, type CaseResult, type CaseRunContext, type CliOptions, type GlMode, type SuiteReport,
} from './scratch-types.ts'

const ROOT = resolve(import.meta.dirname, '../..')

const USAGE = `node tools/verify/scratch.ts [options]
  --campaign default|sk          verification profile (default: 6-zone compact + hydrocity; sk: eight-zone &K)
  --prototype                    require the five-map &K prototype, excluded from full verification
  --list                         print JSON case catalog for the selected campaign and exit 0
  --case ID[,ID...]              run specific case(s); repeatable (default: all cases in selected campaign)
  --out DIR                      directory for per-case JSON evidence, saved .sb3s and report.json
  --compact FILE.sb3             compact Scratch campaign archive (6-zone or --campaign sk; 5,000,000 byte JSON cap)
  --hydrocity PATH               Hydrocity standalone .sb3 or release-hydrocity dir (5,242,880 byte JSON cap)
  --campaign-keys FILE.json      private campaign key tape JSON (10 segment edge arrays)
  --campaign-reference PATH      campaign receipt or its folder (also supplies exact input ticks for tally)
  --manifest FILE.json           compact receipt, required for sk (defaults to adjacent .json)
  --gl gl-egl|swiftshader        ANGLE WebGL backend (default: gl-egl)
  --cpu-throttle N               optional CPU throttle factor for optical loading (default: 1)
  --timeout-ms N                 per-case timeout in ms (default: 600000; 900000 for compact-campaign-tw)
  --transition-act N             standalone-segment act for compact-transition-tally (default: 7)
  --help                         show this help and exit 0
exits 0 when every requested case passes, 1 on failure, 2 on incomplete or missing inputs`

type CaseRunner = (opts: CliOptions, ctx: CaseRunContext) => Promise<CaseResult>

// listing cases on a clean checkout needs neither the editor toolkit nor the browser
async function loadRunners(campaign: CampaignProfile): Promise<Record<string, CaseRunner>> {
  const editor = await import('./scratch-editor.ts')
  if (campaign === 'sk') {
    const sk = await import('./scratch-sk.ts')
    return {
      'sk-stock-characters': sk.runSkStockCharacters,
      'sk-stock-gameplay': sk.runSkStockGameplay,
      'sk-stock-routes': sk.runSkStockRoutes,
      'sk-save-reopen': sk.runSkSaveReopen,
      'sk-editor-graph': editor.runSkEditorGraph,
    }
  }
  const stock = await import('./scratch-stock.ts')
  const campaignMod = await import('./scratch-campaign.ts')
  return {
    'compact-stock-movement': stock.runCompactStockMovement,
    'compact-optical-loading': stock.runCompactOpticalLoading,
    'compact-save-reopen': stock.runCompactSaveReopen,
    'compact-transition-tally': stock.runCompactTransitionTally,
    'compact-campaign-tw': campaignMod.runCompactCampaignTw,
    'compact-editor-graph': editor.runCompactEditorGraph,
    'hydrocity-stock-cover': stock.runHydrocityStockCover,
    'hydrocity-editor-graph': editor.runHydrocityEditorGraph,
  }
}

function parseCli(argv: string[]): {help: boolean, opts: CliOptions} {
  const {values} = parseArgs({
    args: argv,
    strict: true,
    options: {
      campaign: {type: 'string', default: 'default'},
      prototype: {type: 'boolean', default: false},
      list: {type: 'boolean', default: false},
      help: {type: 'boolean', default: false},
      case: {type: 'string', multiple: true},
      out: {type: 'string'},
      compact: {type: 'string'},
      hydrocity: {type: 'string'},
      'campaign-keys': {type: 'string'},
      'campaign-reference': {type: 'string'},
      manifest: {type: 'string'},
      gl: {type: 'string', default: 'gl-egl'},
      'cpu-throttle': {type: 'string', default: '1'},
      'timeout-ms': {type: 'string'},
      'transition-act': {type: 'string', default: '7'},
    },
  })
  const campaign = parseCampaignProfile(values.campaign)
  if (values.prototype && campaign !== 'sk') throw Error('--prototype requires --campaign sk')
  const gl = values.gl as GlMode
  if (gl !== 'gl-egl' && gl !== 'swiftshader') throw new Error('Expected --gl gl-egl or swiftshader')
  const cpuThrottle = Number(values['cpu-throttle'])
  if (!Number.isFinite(cpuThrottle) || cpuThrottle < 1) throw new Error('Expected --cpu-throttle >= 1')
  const transitionAct = Number(values['transition-act'])
  if (!Number.isInteger(transitionAct) || transitionAct < 1 || transitionAct > 12) {
    throw new Error('Expected integer --transition-act in 1..12')
  }
  const timeoutMs = values['timeout-ms'] !== undefined ? Number(values['timeout-ms']) : 0
  if (values['timeout-ms'] !== undefined && (!Number.isInteger(timeoutMs) || timeoutMs < 1000 || timeoutMs > 2_147_483_647)) {
    throw new Error('Expected integer --timeout-ms in 1000..2147483647')
  }

  for (const flag of ['out', 'compact', 'manifest'] as const) {
    if (values[flag]?.trim() === '') throw Error('Empty --' + flag)
  }
  const rawCases = (values.case ?? []).flatMap(entry => entry.split(',')).map(s => s.trim())
  if (rawCases.includes('')) throw Error('Empty --case')
  const cases = resolveCasesForCampaign(rawCases, campaign)

  const stamp = new Date().toISOString().replace(/[:.]/g, '-')
  const out = resolve(values.out ?? join(ROOT, 'output/verify-scratch', stamp))

  return {
    help: Boolean(values.help),
    opts: {
      campaign,
      ...(campaign === 'sk' ? {prototype: values.prototype} : {}),
      cases,
      list: Boolean(values.list),
      out,
      compact: values.compact ? resolve(values.compact) : undefined,
      hydrocity: values.hydrocity ? resolve(values.hydrocity) : undefined,
      campaignKeys: values['campaign-keys'] ? resolve(values['campaign-keys']) : undefined,
      campaignReference: values['campaign-reference'] ? resolve(values['campaign-reference']) : undefined,
      manifest: values.manifest ? resolve(values.manifest) : undefined,
      gl,
      cpuThrottle,
      timeoutMs,
      transitionAct,
    },
  }
}

async function runCaseWithTimeout(caseId: string, opts: CliOptions, runner: CaseRunner): Promise<CaseResult> {
  const spec = getCaseSpec(caseId, opts.campaign)
  const missing = missingRequiredFlags(spec, opts)
  if (missing.length) {
    return {
      caseId,
      target: spec.target,
      engine: spec.engine,
      status: 'incomplete',
      passed: false,
      incomplete: true,
      durationMs: 0,
      saveLimit: spec.saveLimit,
      assetLimit: spec.assetLimit,
      errors: ['Missing required CLI flags: ' + missing.join(', ')],
      checks: {},
      evidence: {missingFlags: missing},
    }
  }

  const timeoutMs = opts.timeoutMs > 0 ? opts.timeoutMs : caseId === 'compact-campaign-tw' ? 900_000 : 600_000
  const started = Date.now()
  const deadline = Number(process.env.MSIS3_DEADLINE_MS)
  const limitMs = Number.isSafeInteger(deadline) && deadline > 0 ? Math.max(0, Math.min(timeoutMs, deadline - started)) : timeoutMs
  const controller = new AbortController()
  const cleanups = new Set<() => Promise<void> | void>()
  const cleanupErrors: string[] = []
  let activeCleanup: Promise<void> | null = null

  const drainCleanups = async () => {
    while (cleanups.size > 0) {
      const fns = [...cleanups]
      cleanups.clear()
      const settled = await Promise.allSettled(fns.map(async fn => await fn()))
      for (const item of settled) {
        if (item.status === 'rejected') {
          cleanupErrors.push('cleanup: ' + (item.reason instanceof Error ? item.reason.message : String(item.reason)))
        }
      }
    }
  }

  const cleanupAll = async () => {
    while (cleanups.size || activeCleanup) {
      activeCleanup ??= Promise.resolve().then(drainCleanups).finally(() => { activeCleanup = null })
      await activeCleanup
    }
  }

  const ctx: CaseRunContext = {
    signal: controller.signal,
    throwIfAborted: () => {
      if (controller.signal.aborted) {
        throw controller.signal.reason instanceof Error
          ? controller.signal.reason
          : Object.assign(new Error(`Case ${caseId} aborted`), {code: 'ETIMEDOUT'})
      }
    },
    trackCleanup: (fn) => {
      cleanups.add(fn)
      if (controller.signal.aborted) void cleanupAll()
      return () => { cleanups.delete(fn) }
    },
  }

  const timeoutError = Object.assign(new Error(`Case ${caseId} timed out after ${limitMs} ms`), {code: 'ETIMEDOUT'})
  let timedOut = false
  let timer: NodeJS.Timeout | undefined

  const runnerPromise = Promise.resolve().then(async () => {
    if (!limitMs) throw timeoutError
    const result = await runner(opts, ctx)
    await cleanupAll()
    return result
  })

  const timeoutPromise = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      timedOut = true
      controller.abort(timeoutError)
      void cleanupAll()
      reject(timeoutError)
    }, limitMs)
  })

  try {
    const result = await Promise.race([runnerPromise, timeoutPromise])
    clearTimeout(timer)
    if (Date.now() - started >= limitMs) timedOut = true
    if (timedOut) throw timeoutError
    if (ctx.disconnectError) cleanupErrors.push(ctx.disconnectError.message)
    if (cleanupErrors.length) {
      return {...result, passed: false, status: result.incomplete ? 'incomplete' : 'failed',
        evidence: ctx.disconnectError ? {...result.evidence, browserDisconnected: false} : result.evidence,
        errors: [...result.errors, ...cleanupErrors]}
    }
    return result
  } catch (error) {
    clearTimeout(timer)
    if (Date.now() - started >= limitMs) timedOut = true
    if (!controller.signal.aborted) {
      controller.abort(error instanceof Error ? error : new Error(String(error)))
    }
    // wait for underlying runner work to unwind before starting the next case
    let settleTimer: NodeJS.Timeout | undefined
    let runnerSettled = false
    try {
      await Promise.race([
        (async () => {
          await cleanupAll()
          await runnerPromise.catch(() => {})
          await cleanupAll()
          runnerSettled = true
        })(),
        new Promise<void>(resolve => {
          settleTimer = setTimeout(resolve, 15_000)
        }),
      ])
    } finally {
      clearTimeout(settleTimer)
    }
    const primaryError = timedOut
      ? timeoutError.message
      : (error instanceof Error ? error.stack ?? error.message : String(error))
    const errors = [primaryError, ...cleanupErrors]
    if (!runnerSettled && ctx.stillConnected?.()) {
      ctx.disconnectError ??= Error('Chromium was still connected when the runner cleanup deadline expired')
    }
    if (ctx.disconnectError && !primaryError.includes(ctx.disconnectError.message)) errors.push(ctx.disconnectError.message)
    if (!runnerSettled) errors.push(`Underlying runner for ${caseId} did not settle within 15000 ms after abort`)
    return {
      caseId,
      target: spec.target,
      engine: spec.engine,
      status: timedOut ? 'incomplete' : 'failed',
      passed: false,
      incomplete: timedOut,
      durationMs: Date.now() - started,
      saveLimit: spec.saveLimit,
      assetLimit: spec.assetLimit,
      errors,
      checks: {},
      evidence: {runnerSettled, ...timedOut && {timedOut: true, timeoutMs: limitMs},
        ...ctx.disconnectError && {browserDisconnected: false}},
    }
  }
}

async function main() {
  const {help, opts} = parseCli(process.argv.slice(2))
  if (help) {
    console.log(USAGE)
    return
  }
  if (opts.list) {
    const payload = opts.campaign === 'sk'
      ? {schemaVersion: 1, campaign: opts.campaign, cases: getCaseSpecs(opts.campaign)}
      : {schemaVersion: 1, cases: getCaseSpecs(opts.campaign)}
    console.log(JSON.stringify(payload, null, 2))
    return
  }

  const startedAt = new Date().toISOString()
  const started = Date.now()
  await mkdir(opts.out, {recursive: true})
  const results: CaseResult[] = []

  function writeReport() {
    const completedCases = results.map(r => r.caseId)
    const failedCases = results.filter(r => r.status === 'failed').map(r => r.caseId)
    const incompleteCases = [
      ...results.filter(r => r.status === 'incomplete' || r.incomplete).map(r => r.caseId),
      ...opts.cases.filter(id => !completedCases.includes(id)),
    ]
    const incomplete = incompleteCases.length > 0 || completedCases.length !== opts.cases.length
    const passed = !incomplete && failedCases.length === 0 && results.every(r => r.passed)
    const status = passed ? 'passed' : incomplete ? 'incomplete' : 'failed'
    const {list: _list, ...reportedOpts} = opts
    const report: SuiteReport = {
      schemaVersion: 1,
      startedAt,
      finishedAt: new Date().toISOString(),
      durationMs: Date.now() - started,
      status,
      passed,
      incomplete,
      requestedCases: opts.cases,
      completedCases,
      failedCases,
      incompleteCases,
      options: reportedOpts,
      results,
    }
    atomic(join(opts.out, 'report.json'), report)
    return report
  }

  // invalidate an earlier pass before any runner can be interrupted
  writeReport()
  let unsettled = false
  try {
    const runners = await loadRunners(opts.campaign)
    for (const caseId of opts.cases) {
      const result = await runCaseWithTimeout(caseId, opts, runners[caseId])
      unsettled = result.evidence.runnerSettled === false || result.evidence.browserDisconnected === false
      atomic(join(opts.out, caseId + '.json'), result)
      results.push(result)
      if (result.incomplete || unsettled) break
    }
  } finally {
    const report = writeReport()
    if (!report.passed) process.exitCode = report.incomplete ? 2 : 1
    console.log(JSON.stringify(report, null, 2))
    if (unsettled) process.stdout.write('', () => process.exit(process.exitCode))
  }
}

await main()
