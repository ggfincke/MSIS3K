// tools/verify/scratch.ts
// per-case scratch runtime verification cli emitting json evidence for compact and hydrocity targets

import './entry.ts'
import {mkdir, writeFile} from 'node:fs/promises'
import {join, resolve} from 'node:path'
import {parseArgs} from 'node:util'
import {
  CASE_SPECS, getCaseSpec, missingRequiredFlags, type CaseResult, type CaseRunContext, type CliOptions, type GlMode,
  type SuiteReport,
} from './scratch-types.ts'

const ROOT = resolve(import.meta.dirname, '../..')

const USAGE = `node tools/verify/scratch.ts [options]
  --list                         print JSON case catalog and exit 0
  --case ID[,ID...]              run specific case(s); repeatable (default: all cases)
  --out DIR                      directory for per-case JSON evidence, saved .sb3s and report.json
  --compact FILE.sb3             compact 6-zone Scratch campaign archive (5,000,000 byte JSON cap)
  --hydrocity PATH               Hydrocity standalone .sb3 or release-hydrocity dir (5,242,880 byte JSON cap)
  --campaign-keys FILE.json      private campaign key tape JSON (10 segment edge arrays)
  --campaign-reference PATH      campaign receipt or its folder (also supplies exact input ticks for tally)
  --manifest FILE.json           optional compact build manifest JSON (for compiled.slots & sha256)
  --gl gl-egl|swiftshader        ANGLE WebGL backend (default: gl-egl)
  --cpu-throttle N               optional CPU throttle factor for optical loading (default: 1)
  --timeout-ms N                 per-case timeout in ms (default: 600000; 900000 for compact-campaign-tw)
  --transition-act N             standalone-segment act for compact-transition-tally (default: 7)
  --help                         show this help and exit 0
exits 0 when every requested case passes, 1 on failure, 2 on incomplete or missing inputs`

type CaseRunner = (opts: CliOptions, ctx: CaseRunContext) => Promise<CaseResult>

// listing cases on a clean checkout needs neither the editor toolkit nor the browser
async function loadRunners(): Promise<Record<string, CaseRunner>> {
  const stock = await import('./scratch-stock.ts')
  const editor = await import('./scratch-editor.ts')
  const campaign = await import('./scratch-campaign.ts')
  return {
    'compact-stock-movement': stock.runCompactStockMovement,
    'compact-optical-loading': stock.runCompactOpticalLoading,
    'compact-save-reopen': stock.runCompactSaveReopen,
    'compact-transition-tally': stock.runCompactTransitionTally,
    'compact-campaign-tw': campaign.runCompactCampaignTw,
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
  const gl = values.gl as GlMode
  if (gl !== 'gl-egl' && gl !== 'swiftshader') throw new Error('Expected --gl gl-egl or swiftshader')
  const cpuThrottle = Number(values['cpu-throttle'])
  if (!Number.isFinite(cpuThrottle) || cpuThrottle < 1) throw new Error('Expected --cpu-throttle >= 1')
  const transitionAct = Number(values['transition-act'])
  if (!Number.isInteger(transitionAct) || transitionAct < 1 || transitionAct > 12) {
    throw new Error('Expected integer --transition-act in 1..12')
  }
  const timeoutMs = values['timeout-ms'] !== undefined ? Number(values['timeout-ms']) : 0
  if (values['timeout-ms'] !== undefined && (!Number.isFinite(timeoutMs) || timeoutMs < 1000)) {
    throw new Error('Expected --timeout-ms >= 1000')
  }

  const rawCases = (values.case ?? []).flatMap(entry => entry.split(',')).map(s => s.trim()).filter(Boolean)
  const cases = rawCases.length ? [...new Set(rawCases)] : CASE_SPECS.map(spec => spec.id)
  for (const id of cases) getCaseSpec(id)

  const stamp = new Date().toISOString().replace(/[:.]/g, '-')
  const out = resolve(values.out ?? join(ROOT, 'output/verify-scratch', stamp))

  return {
    help: Boolean(values.help),
    opts: {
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
  const spec = getCaseSpec(caseId)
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

  const limitMs = opts.timeoutMs > 0 ? opts.timeoutMs : caseId === 'compact-campaign-tw' ? 900_000 : 600_000
  const started = Date.now()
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

  const cleanupAll = () => {
    if (!activeCleanup) {
      activeCleanup = drainCleanups().finally(() => { activeCleanup = null })
    }
    return activeCleanup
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

  const runnerPromise = Promise.resolve().then(() => runner(opts, ctx))
  runnerPromise.catch(() => {})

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
    await cleanupAll()
    if (timedOut || controller.signal.aborted) throw timeoutError
    return result
  } catch (error: any) {
    clearTimeout(timer)
    if (!controller.signal.aborted) {
      controller.abort(error instanceof Error ? error : new Error(String(error)))
    }
    await cleanupAll()
    // wait for underlying runner work to unwind before starting the next case
    let settleTimer: NodeJS.Timeout | undefined
    let runnerSettled = false
    try {
      await Promise.race([
        runnerPromise.then(() => { runnerSettled = true }, () => { runnerSettled = true }),
        new Promise<void>(resolve => {
          settleTimer = setTimeout(resolve, 15_000)
          settleTimer.unref?.()
        }),
      ])
    } finally {
      clearTimeout(settleTimer)
    }
    await cleanupAll()

    const isTimeout = timedOut || error?.code === 'ETIMEDOUT'
    const primaryError = isTimeout
      ? timeoutError.message
      : (error instanceof Error ? error.stack ?? error.message : String(error))
    const errors = [primaryError, ...cleanupErrors]
    if (!runnerSettled) errors.push(`Underlying runner for ${caseId} did not settle within 15000 ms after abort`)
    return {
      caseId,
      target: spec.target,
      engine: spec.engine,
      status: isTimeout ? 'incomplete' : 'failed',
      passed: false,
      incomplete: isTimeout,
      durationMs: Date.now() - started,
      saveLimit: spec.saveLimit,
      assetLimit: spec.assetLimit,
      errors,
      checks: {},
      evidence: isTimeout ? {timedOut: true, timeoutMs: limitMs, runnerSettled} : {runnerSettled},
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
    console.log(JSON.stringify({schemaVersion: 1, cases: CASE_SPECS}, null, 2))
    return
  }

  const runners = await loadRunners()
  const startedAt = new Date().toISOString()
  const started = Date.now()
  await mkdir(opts.out, {recursive: true})
  const results: CaseResult[] = []

  try {
    for (const caseId of opts.cases) {
      const result = await runCaseWithTimeout(caseId, opts, runners[caseId])
      results.push(result)
      await writeFile(join(opts.out, caseId + '.json'), JSON.stringify(result, null, 2) + '\n')
      if (result.incomplete || result.evidence?.runnerSettled === false) break
    }
  } finally {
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
    await writeFile(join(opts.out, 'report.json'), JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify(report, null, 2))
    if (!passed) process.exitCode = incomplete ? 2 : 1
  }
}

await main()
