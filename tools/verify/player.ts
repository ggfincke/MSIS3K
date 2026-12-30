// tools/verify/player.ts
// run real-browser verification cases against exported hfr hosting, offline html & npm play

import './entry.ts'
import {launchBrowser} from './browser.ts'
import {mkdir, writeFile} from 'node:fs/promises'
import {dirname, join, resolve} from 'node:path'
import {parseArgs} from 'node:util'
import {skCases} from './player-cases-sk.ts'
import {allActsRestartCase, zoneTransitionsCase} from './player-cases-acts.ts'
import {artSlowBrokenRetryCase, backgroundHiddenCase, noPlaceholderCase} from './player-cases-art.ts'
import {audioLazyDecodeCase, audioRemasterFallbackCase} from './player-cases-audio.ts'
import {titleCancelCodeCase} from './player-cases-flow.ts'
import {idleFramesBroadcastOrderCase, pauseDiagnosticsCase} from './player-cases-runtime.ts'
import {npmPlaySmokeCase, offlineHtmlSmokeCase} from './player-cases-smoke.ts'
import {
  readExportTarget,
  shortError,
  startExportHosting,
  type CaseDefinition,
  type CaseResult,
  type GlMode,
  type VerifyContext,
  type VerifyOptions,
} from './player-runtime.ts'

const ROOT = resolve(import.meta.dirname, '../..')

const CASES: readonly CaseDefinition[] = [
  titleCancelCodeCase,
  allActsRestartCase,
  zoneTransitionsCase,
  backgroundHiddenCase,
  artSlowBrokenRetryCase,
  noPlaceholderCase,
  pauseDiagnosticsCase,
  idleFramesBroadcastOrderCase,
  audioLazyDecodeCase,
  audioRemasterFallbackCase,
  offlineHtmlSmokeCase,
  npmPlaySmokeCase,
]

const USAGE = `node tools/verify/player.ts [options]
  --campaign default|sk      restrict inventory and selection to the specified campaign
  --list                     print JSON scenario inventory with requirements & exit 0
  --case ID[,ID...]          run one or more scenario IDs (repeatable, or "all")
  --export DIR               staged HFR web export directory (contains receipt.json & play.ts)
  --offline FILE.html        standalone offline export HTML from export-player.ts
  --play-artifact FILE.sb3   explicit archive for npm-play-smoke (optional if --zone is built)
  --zone NAME                zone for npm-play-smoke (default: hydrocity)
  --remaster FILE.bin        optional Sonic 3 A.I.R. audioremaster.bin for real remaster check
  --out PATH                 write JSON report to PATH (.json file or output directory)
  --gl gl-egl|swiftshader    WebGL backend (default: gl-egl)
  --timeout MS               default action/load timeout in ms (default: 120000)
  --rounds N                 gamepad pause diagnostic rounds (default: 12)
  --hold-ms MS               gamepad Start hold duration per round in ms (default: 250)
  --help                     show this usage text

Exit codes: 0 all selected cases passed with instrumentation verified; 1 verification failure; 2 CLI/input error.`

function parsePositiveInt(name: string, raw: string): number {
  const n = Number(raw)
  if (!Number.isInteger(n) || n <= 0) throw new Error('--' + name + ' requires a positive integer, got ' + raw)
  return n
}

function parseCli(argv: string[]) {
  const {values} = parseArgs({
    args: argv,
    options: {
      campaign: {type: 'string', default: 'default'},
      list: {type: 'boolean', default: false},
      help: {type: 'boolean', default: false},
      case: {type: 'string', multiple: true},
      export: {type: 'string'},
      offline: {type: 'string'},
      'play-artifact': {type: 'string'},
      zone: {type: 'string'},
      remaster: {type: 'string'},
      out: {type: 'string'},
      gl: {type: 'string', default: 'gl-egl'},
      timeout: {type: 'string', default: '120000'},
      rounds: {type: 'string', default: '12'},
      'hold-ms': {type: 'string', default: '250'},
    },
  })
  if (values.gl !== 'gl-egl' && values.gl !== 'swiftshader') {
    throw new Error('--gl must be gl-egl or swiftshader, got ' + values.gl)
  }
  const outArg = values.out ? resolve(values.out) : undefined
  const reportFile = outArg ? (outArg.endsWith('.json') ? outArg : join(outArg, 'report.json')) : undefined
  const shotsDir = outArg ? (outArg.endsWith('.json') ? join(dirname(outArg), 'shots') : join(outArg, 'shots')) : undefined

  if (!['default', 'sk'].includes(values.campaign)) throw Error('Expected --campaign default or sk')
  if (values.campaign === 'sk' && (values.zone !== undefined || values['play-artifact'] !== undefined)) {
    throw Error('--campaign sk uses the full campaign. Omit --zone and --play-artifact.')
  }
  const options: VerifyOptions = {
    campaign: values.campaign as VerifyOptions['campaign'],
    exportDir: values.export ? resolve(values.export) : undefined,
    offlineHtml: values.offline ? resolve(values.offline) : undefined,
    playArtifact: values['play-artifact'] ? resolve(values['play-artifact']) : undefined,
    zone: values.campaign === 'sk' ? 'multi' : values.zone ?? 'hydrocity',
    remasterPath: values.remaster ? resolve(values.remaster) : undefined,
    outPath: reportFile,
    shotsDir,
    gl: values.gl as GlMode,
    timeoutMs: parsePositiveInt('timeout', values.timeout),
    rounds: parsePositiveInt('rounds', values.rounds),
    holdMs: parsePositiveInt('hold-ms', values['hold-ms']),
  }
  const rawCases = (values.case ?? []).flatMap(item => item.split(',')).map(item => item.trim()).filter(Boolean)
  return {list: values.list, help: values.help, rawCases, options}
}

function selectCases(rawCases: string[], options: VerifyOptions, cases: readonly CaseDefinition[]): CaseDefinition[] {
  if (rawCases.includes('all')) {
    if (rawCases.length > 1) throw Error('Use --case all by itself')
    return [...cases]
  }
  if (rawCases.length > 0) {
    const picked: CaseDefinition[] = []
    for (const id of new Set(rawCases)) {
      const def = cases.find(entry => entry.id === id)
      if (!def) throw new Error('Unknown --case "' + id + '". Run --list for available cases.')
      picked.push(def)
    }
    return picked
  }
  // when --case is omitted, pick every case whose required inputs were supplied
  const picked = cases.filter(def => {
    if (def.requirements.inputs.includes('export') && !options.exportDir) return false
    if (def.requirements.inputs.includes('offline') && !options.offlineHtml) return false
    if (def.requirements.inputs.includes('play') && !options.playArtifact && !options.exportDir && !options.offlineHtml) return false
    return true
  })
  if (!picked.length) {
    throw new Error('No cases selected. Pass --case ID (or --export DIR / --offline FILE.html / --case npm-play-smoke).')
  }
  return picked
}

function checkRequirements(selected: CaseDefinition[], options: VerifyOptions): void {
  const missing: string[] = []
  for (const def of selected) {
    if (def.requirements.inputs.includes('export') && !options.exportDir) {
      missing.push(def.id + ' requires --export DIR')
    }
    if (def.requirements.inputs.includes('offline') && !options.offlineHtml) {
      missing.push(def.id + ' requires --offline FILE.html')
    }
  }
  if (missing.length) throw new Error('Missing required inputs: ' + missing.join('; '))
}

async function writeReport(path: string, report: Record<string, unknown>): Promise<void> {
  await mkdir(dirname(path), {recursive: true})
  await writeFile(path, JSON.stringify(report, null, 2) + '\n', 'utf8')
}

async function main(): Promise<void> {
  let parsed: ReturnType<typeof parseCli>
  try {
    parsed = parseCli(process.argv.slice(2))
  } catch (error) {
    console.error(shortError(error))
    process.exitCode = 2
    return
  }

  if (parsed.help) {
    console.log(USAGE)
    return
  }

  const campaign = parsed.options.campaign
  const cases = campaign === 'sk' ? skCases : CASES
  if (parsed.list) {
    console.log(JSON.stringify({
      schemaVersion: 1,
      campaign,
      cases: cases.map(({id, group, summary, requirements, limitations}) => ({
        id,
        group,
        summary,
        requirements,
        limitations,
      })),
    }, null, 2))
    return
  }

  let selected: CaseDefinition[]
  try {
    selected = selectCases(parsed.rawCases, parsed.options, cases)
    checkRequirements(selected, parsed.options)
  } catch (error) {
    console.error(shortError(error))
    process.exitCode = 2
    return
  }

  const startedAt = new Date().toISOString()
  const startedMs = Date.now()
  const ctx: VerifyContext = {root: ROOT, options: parsed.options, launchBrowser}
  const results: CaseResult[] = []

  try {
    if (selected.some(def => def.requirements.inputs.includes('export'))) {
      ctx.exportTarget = await readExportTarget(parsed.options.exportDir!)
      ctx.exportServer = await startExportHosting(ctx.exportTarget, parsed.options.timeoutMs)
    }

    for (const def of selected) {
      const result = await def.run(ctx)
      results.push(result)
    }
  } catch (error) {
    results.push({
      id: 'harness-setup',
      ok: false,
      durationMs: Date.now() - startedMs,
      instrumentationOk: false,
      checks: [],
      evidence: {},
      errors: [shortError(error)],
      limitations: [],
    })
  } finally {
    await ctx.exportServer?.close()
  }

  const passed = results.filter(r => r.ok).length
  const failed = results.length - passed
  const report = {
    schemaVersion: 1,
    campaign,
    ok: failed === 0 && results.length > 0,
    startedAt,
    finishedAt: new Date().toISOString(),
    durationMs: Date.now() - startedMs,
    node: process.version,
    gl: parsed.options.gl,
    inputs: {
      exportDir: parsed.options.exportDir ?? null,
      offlineHtml: parsed.options.offlineHtml ?? null,
      playArtifact: parsed.options.playArtifact ?? null,
      zone: parsed.options.zone,
      remasterPath: parsed.options.remasterPath ?? null,
    },
    summary: {total: results.length, passed, failed},
    cases: results,
  }

  if (parsed.options.outPath) await writeReport(parsed.options.outPath, report)
  console.log(JSON.stringify(report, null, 2))
  process.exitCode = report.ok ? 0 : 1
}

await main()
