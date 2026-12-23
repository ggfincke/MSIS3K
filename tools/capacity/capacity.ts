// tools/capacity/capacity.ts
// reusable phase 13 cli for isolated 14-zone builds, workspace/archive budgets, distinct media, lists, memory & hfr benchmarks

import {preflight} from '../verify/entry.ts'
import {lstat, mkdir, readdir, realpath, writeFile} from 'node:fs/promises'
import {basename, dirname, join, resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import {parseArgs} from 'node:util'
import {execFileSync, spawn} from 'node:child_process'
import {POINTER_SCHEMA, pointerName, receiptRoot, sourceRoot} from '../core/archives.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {sha} from '../core/toolkit.mjs'
import {
  CAPACITY_READ_LIMITS,
  admitArchiveForCapacity,
  compareReports,
  measureArchive,
  measureWorkspace,
} from './capacity-budget.ts'
import {formatCapacityMarkdown, formatComparisonMarkdown} from './capacity-format.ts'
import {
  CAPACITY_LIVE_ZONES_DIR,
  CAPACITY_PHYSICAL_LIVE_ZONES_DIR,
  CAPACITY_REPO_ROOT,
  RECEIPT_READ_LIMITS,
  assertReceiptsMatchArchive,
  assertSafeOutputFilePath,
  assertSafeOutputPath,
  assertValidArchiveId,
  assertValidTier,
  assertValidZoneId,
  assertZoneReceivers,
  assertZonesMatchTargets,
  loadValidatedReceipts,
  readBoundedFile,
  readBoundedJson,
  resolveCapacityInputs,
  resolveContainedDir,
  resolveContainedFile,
  snapshotLivePointers,
  verifyLivePointersUnchanged,
  type ValidatedReceipts,
} from './capacity-inputs.ts'
import type {
  CapacityReport,
  DisplayRequest,
  HfrReport,
  HfrSceneConfig,
  IsolatedBuildResult,
} from './capacity-types.ts'

const repoRoot = CAPACITY_REPO_ROOT
const liveZonesDir = CAPACITY_LIVE_ZONES_DIR

const HELP = `MSIS3 Phase 13 Capacity CLI (isolated inputs only, never overwrites live build pointers)

Usage:
  node tools/capacity/capacity.ts budget  [inputs] [budget options] [output options]
  node tools/capacity/capacity.ts hfr     [inputs] [hfr options] [output options]
  node tools/capacity/capacity.ts measure [inputs] [budget + hfr options] [output options]
  node tools/capacity/capacity.ts build   --stage DIR [--zone-count 14] [--replicate 3] [--archive turbowarp-hfr]
  node tools/capacity/capacity.ts compare --base A.json --target B.json [output options]

Isolated inputs (live pointers are only hashed to check isolation):
  --isolated-root DIR   Isolated build root produced by "build" (auto-discovers artifact/workspace/receipts inside DIR)
  --artifact FILE.sb3   Path to isolated .sb3 archive
  --workspace DIR       Path to isolated generated workspace (holding scratch-workspace.json)
  --receipts DIR        Path to isolated build receipts (holding compile.json, owners.json, zones.json)
  --archive ID          Archive id inside --isolated-root (default: turbowarp-hfr)
  --label TEXT          Report label (defaults to artifact/workspace basename)

Budget options:
  --no-vm-heap          Skip Node scratch-vm 15.1 JS heap measurement
  --no-admission        Skip authoritative toolkit admitSb3ForEdit check

HFR options:
  --rates CSV           Target Hz list (default: 60,120,144,240)
  --warm-runs N         Repeat loads in the same browser context (default: 1)
  --load-timeout-ms MS  Deadline for each VM load and compile (default: 600000)
  --load-diagnostics    Enable extra bounded deserialize diagnostics (do not compare timings against stock runs)
  --warmup-ms MS        Warmup duration before sampling each rate (default: 1500)
  --sample-ms MS        Measurement window per rate (default: 5000)
  --display MODE        auto | physical | synthetic (default: auto)
  --headed              Launch headed Chromium (required for physical display)
  --allow-synthetic-fallback  Permit synthetic scheduling for rates above physical display Hz
  --swiftshader         Force SwiftShader software WebGL backend
  --no-gpu-probe        Skip optional nvidia-smi / drm sysfs GPU probe
  --scene MODE          play | title (default: play)
  --zone-index N        1-based zone index to enter in play scene (default: 1)
  --act N               Act 1 or 2 (default: 1)
  --character N         Character index 0..3 (default: 0)
  --hold-key KEY        Key held during play sampling, or "none" (default: ArrowRight)
  --resolution PX       Backing height 0|720|1080|1440|2160 (default: 720)
  --unpackaged          Measure unpackaged runtime keeping encoded sound copies
  --channel NAME        Playwright browser channel override

Build options (isolated staging tree; zero writes to live repo):
  --stage DIR           Fresh isolated staging directory (required; must be outside live zones/)
  --zone-count N        Exact multi-zone count (default: 14)
  --replicate N         Zone replication factor (default: ceil(zone-count / base-zones))
  --archive ID          Multi-zone archive id to build (default: turbowarp-hfr)
  --max-old-space-mb N  Node heap limit for build.mjs (default: 20000)
  --copy-frame-cache    Copy live cache/frames into stage dir to speed up isolated rebuilds

Output options:
  --out DIR             Write capacity-report.json and capacity-report.md into DIR
  --json FILE           Write JSON report to FILE
  --md FILE             Write Markdown report to FILE
  --json-stdout         Print JSON instead of Markdown on stdout`

function validateOutputTargets(values: Record<string, any>): void {
  if (values.out) {
    const outDir = assertSafeOutputPath(String(values.out), '--out')
    assertSafeOutputFilePath(outDir, 'capacity-report.json', '--out')
    assertSafeOutputFilePath(outDir, 'capacity-report.md', '--out')
  }
  if (values.json) {
    const jsonPath = assertSafeOutputPath(String(values.json), '--json')
    assertSafeOutputFilePath(dirname(jsonPath), basename(jsonPath), '--json')
  }
  if (values.md) {
    const mdPath = assertSafeOutputPath(String(values.md), '--md')
    assertSafeOutputFilePath(dirname(mdPath), basename(mdPath), '--md')
  }
}

function parseRates(raw: string): number[] {
  const rates = raw.split(',').map(part => Number(part.trim()))
  if (rates.length === 0 || rates.some(hz => !Number.isInteger(hz) || hz < 15 || hz > 480)) {
    throw new Error('--rates must be a comma-separated list of integer refresh rates in 15..480 (e.g. 60,120,144,240)')
  }
  return rates
}

function parseIntFlag(raw: string | undefined, fallback: number, name: string, min: number): number {
  if (raw === undefined) return fallback
  const value = Number(raw)
  if (!Number.isInteger(value) || value < min) throw new Error(`${name} must be an integer >= ${min}`)
  return value
}

function parseHfrScene(values: Record<string, any>): HfrSceneConfig {
  const scene = String(values.scene ?? 'play')
  if (scene !== 'play' && scene !== 'title') throw new Error('--scene must be play or title')
  const zoneIndex = parseIntFlag(values['zone-index'], 1, '--zone-index', 1)
  const act = parseIntFlag(values.act, 1, '--act', 1)
  if (act !== 1 && act !== 2) throw new Error('--act must be 1 or 2')
  const character = parseIntFlag(values.character, 0, '--character', 0)
  if (character > 3) throw new Error('--character must be 0..3')
  const resolution = parseIntFlag(values.resolution, 720, '--resolution', 0)
  if (![0, 720, 1080, 1440, 2160].includes(resolution)) {
    throw new Error('--resolution must be one of 0, 720, 1080, 1440, 2160')
  }
  const rawHold = values['hold-key']
  const holdKey = rawHold === undefined ? (scene === 'play' ? 'ArrowRight' : null) : rawHold === 'none' ? null : String(rawHold)
  return {scene, zoneIndex, act: act as 1 | 2, character, holdKey, resolution, packagedRuntime: !values.unpackaged}
}

function parseHfrOptions(values: Record<string, any>) {
  const display = String(values.display ?? 'auto') as DisplayRequest
  if (!['auto', 'physical', 'synthetic'].includes(display)) {
    throw new Error('--display must be auto, physical, or synthetic')
  }
  return {
    rates: parseRates(String(values.rates ?? '60,120,144,240')),
    warmRuns: parseIntFlag(values['warm-runs'], 1, '--warm-runs', 0),
    loadTimeoutMs: parseIntFlag(values['load-timeout-ms'], 600_000, '--load-timeout-ms', 1),
    loadDiagnostics: Boolean(values['load-diagnostics']),
    warmupMs: parseIntFlag(values['warmup-ms'], 1500, '--warmup-ms', 0),
    sampleMs: parseIntFlag(values['sample-ms'], 5000, '--sample-ms', 250),
    display,
    headed: Boolean(values.headed),
    swiftshader: Boolean(values.swiftshader),
    allowSyntheticFallback: Boolean(values['allow-synthetic-fallback']),
    enableGpuProbe: !values['no-gpu-probe'],
    scene: parseHfrScene(values),
    browserChannel: values.channel ? String(values.channel) : undefined,
  }
}

// build a standalone report object with summarized budget alerts and verified-only zone count
function assembleReport(params: {
  label: string
  zoneCount: number | null
  isolatedInputs: CapacityReport['isolatedInputs']
  workspace: CapacityReport['workspace']
  archive: CapacityReport['archive']
  hfr: HfrReport | null
}): CapacityReport {
  const allBudgets = [
    ...(params.workspace?.budgets.map(b => ({scope: 'workspace.' + b.metric, status: b.status})) ?? []),
    ...(params.archive?.budgets.map(b => ({scope: 'archive.' + b.metric, status: b.status})) ?? []),
  ]
  const overBudgetMetrics = allBudgets.filter(b => b.status === 'over').map(b => b.scope)
  const warnBudgetMetrics = allBudgets.filter(b => b.status === 'warn').map(b => b.scope)
  return {
    schemaVersion: 1,
    generatedAt: new Date().toISOString(),
    label: params.label,
    zoneCount: params.zoneCount,
    isolatedInputs: params.isolatedInputs,
    workspace: params.workspace,
    archive: params.archive,
    hfr: params.hfr,
    summary: {
      overBudgetMetrics,
      warnBudgetMetrics,
      displayMode: params.hfr?.display.mode ?? null,
    },
  }
}

async function emitOutputs(jsonValue: unknown, markdown: string, values: Record<string, any>): Promise<void> {
  const jsonText = JSON.stringify(jsonValue, null, 2) + '\n'
  if (values.out) {
    const outDir = assertSafeOutputPath(String(values.out), '--out')
    await mkdir(outDir, {recursive: true})
    await writeFile(assertSafeOutputFilePath(outDir, 'capacity-report.json', '--out'), jsonText)
    await writeFile(assertSafeOutputFilePath(outDir, 'capacity-report.md', '--out'), markdown)
  }
  if (values.json) {
    const jsonPath = assertSafeOutputPath(String(values.json), '--json')
    const safeJson = assertSafeOutputFilePath(dirname(jsonPath), basename(jsonPath), '--json')
    await mkdir(dirname(safeJson), {recursive: true})
    await writeFile(safeJson, jsonText)
  }
  if (values.md) {
    const mdPath = assertSafeOutputPath(String(values.md), '--md')
    const safeMd = assertSafeOutputFilePath(dirname(mdPath), basename(mdPath), '--md')
    await mkdir(dirname(safeMd), {recursive: true})
    await writeFile(safeMd, markdown)
  }
  process.stdout.write(values['json-stdout'] ? jsonText : markdown)
}

// sum current rss of a process and its descendants to track isolated build peak memory
function subtreeRssBytes(rootPid: number): number | null {
  try {
    const lines = execFileSync('ps', ['-axww', '-o', 'pid=,ppid=,rss='], {stdio: ['ignore', 'pipe', 'ignore']})
      .toString()
      .trim()
      .split('\n')
    const byParent = new Map<number, number[]>()
    const rssOf = new Map<number, number>()
    for (const line of lines) {
      const match = line.trim().match(/^(\d+)\s+(\d+)\s+(\d+)$/)
      if (!match) continue
      const pid = Number(match[1])
      const ppid = Number(match[2])
      rssOf.set(pid, Number(match[3]) * 1024)
      const list = byParent.get(ppid)
      if (list) list.push(pid)
      else byParent.set(ppid, [pid])
    }
    let total = 0
    const stack = [rootPid]
    while (stack.length > 0) {
      const pid = stack.pop()!
      total += rssOf.get(pid) ?? 0
      for (const child of byParent.get(pid) ?? []) stack.push(child)
    }
    return total > 0 ? total : null
  } catch {
    return null
  }
}

async function readMultiZoneIds(): Promise<string[]> {
  const manifestPath = join(liveZonesDir, 'multi', 'manifest.json')
  const raw = await readBoundedJson<unknown>(manifestPath, RECEIPT_READ_LIMITS.smallJsonBytes, 'multi zone manifest')
  if (!raw || typeof raw !== 'object' || !Array.isArray((raw as {zones?: unknown}).zones)) {
    throw new Error('zones/multi/manifest.json must contain a non-empty zones array')
  }
  const zones = (raw as {zones: unknown[]}).zones
  if (zones.length === 0) throw new Error('zones/multi/manifest.json zones array must not be empty')
  const ids: string[] = []
  const seen = new Set<string>()
  for (const [idx, entry] of zones.entries()) {
    if (!entry || typeof entry !== 'object') {
      throw new Error(`zones/multi/manifest.json zones[${idx}] must be an object`)
    }
    const id = assertValidZoneId((entry as {id?: unknown}).id, `zones/multi/manifest.json zones[${idx}]`)
    if (seen.has(id)) throw new Error(`zones/multi/manifest.json contains duplicate zone id "${id}"`)
    seen.add(id)
    await resolveContainedDir(liveZonesDir, CAPACITY_PHYSICAL_LIVE_ZONES_DIR, id, `source zone ${id}`, {noSymlinks: true})
    ids.push(id)
  }
  return ids
}

async function assertEmptyOrAbsentStage(stageDirInput: string): Promise<void> {
  let info
  try {
    info = await lstat(stageDirInput)
  } catch (error: any) {
    if (error?.code === 'ENOENT') return
    throw error
  }
  if (!info.isDirectory()) throw new Error('--stage path exists and is not a directory: ' + stageDirInput)
  const entries = await readdir(stageDirInput)
  if (entries.length > 0) throw new Error('--stage directory must be empty or nonexistent: ' + stageDirInput)
}

// delegate single-threaded real-file staging to tools/assets/stage.py via pinned offline uv
async function runStageMaterializer(stageDir: string, zoneIds: string[], copyFrameCache: boolean): Promise<void> {
  const args = [
    'run',
    '--no-project',
    '--offline',
    '--python',
    '3.14',
    'python',
    '-B',
    join(repoRoot, 'tools', 'assets', 'stage.py'),
    '--stage',
    stageDir,
    ...zoneIds.flatMap(id => ['--zone', id]),
    ...(copyFrameCache ? ['--copy-frame-cache'] : []),
  ]
  const env: NodeJS.ProcessEnv = {...process.env, PYTHONDONTWRITEBYTECODE: '1', PYTHONNOUSERSITE: '1'}
  await new Promise<void>((resolveRun, rejectRun) => {
    const child = spawn('uv', args, {cwd: repoRoot, stdio: ['ignore', 'ignore', 'pipe'], env})
    const stderrChunks: Buffer[] = []
    let stderrBytes = 0
    child.stderr.on('data', (chunk: Buffer) => {
      if (stderrBytes < 65536) {
        stderrChunks.push(chunk.subarray(0, 65536 - stderrBytes))
        stderrBytes += chunk.byteLength
      }
    })
    child.on('error', rejectRun)
    child.on('close', code => {
      if (code === 0) {
        resolveRun()
        return
      }
      const detail = Buffer.concat(stderrChunks).toString('utf8').trim()
      rejectRun(
        new Error(
          detail
            ? `Failed to materialize isolated stage: ${detail}`
            : `Failed to materialize isolated stage (exit ${code ?? 1})`,
        ),
      )
    })
  })
}

// materialize an isolated stage of real allowlisted sources, runtime assets, extensions & pinned manifest
async function prepareIsolatedStage(
  stageDirInput: string,
  zoneIds: string[],
  copyFrameCache: boolean,
): Promise<string> {
  await assertEmptyOrAbsentStage(stageDirInput)
  await mkdir(stageDirInput, {recursive: true})
  const stageDir = await realpath(stageDirInput)
  assertSafeOutputPath(stageDir, '--stage')
  await assertEmptyOrAbsentStage(stageDir)
  await runStageMaterializer(stageDir, zoneIds, copyFrameCache)
  return stageDir
}

// run an isolated multi-zone build (default: 14 zones via --replicate 3 --zone-count 14) with live pointer verification
async function runIsolatedBuild(values: Record<string, any>): Promise<void> {
  if (!values.stage) throw new Error('build requires --stage DIR (an empty or new directory outside zones/)')
  const requestedStageDir = assertSafeOutputPath(String(values.stage), '--stage')
  const archiveId = assertValidArchiveId(String(values.archive ?? 'turbowarp-hfr'))
  const zoneCount = parseIntFlag(values['zone-count'], 14, '--zone-count', 1)
  const maxOldSpaceMb = parseIntFlag(values['max-old-space-mb'], 20000, '--max-old-space-mb', 1024)

  // validate zone manifest, replica bounds & stage emptiness BEFORE populating the stage directory
  const zoneIds = await readMultiZoneIds()
  const baseZoneCount = zoneIds.length
  const replicate = parseIntFlag(values.replicate, Math.ceil(zoneCount / baseZoneCount), '--replicate', 1)
  if (zoneCount < baseZoneCount || zoneCount > baseZoneCount * replicate) {
    throw new Error(
      `--zone-count ${zoneCount} must be between ${baseZoneCount} and ${baseZoneCount * replicate} (--replicate ${replicate})`,
    )
  }
  await assertEmptyOrAbsentStage(requestedStageDir)

  // verify live runtime inputs before staging; the guarded stage child re-verifies its materialized copy
  preflight('multi')
  const beforePointers = await snapshotLivePointers()
  const stageDir = await prepareIsolatedStage(requestedStageDir, zoneIds, Boolean(values['copy-frame-cache']))

  const started = Date.now()
  let peakRssBytes: number | null = null
  const stages: IsolatedBuildResult['stages'] = []
  let stage = 'load'
  let stageStarted = started
  let stagePeak: number | null = null
  const finishStage = () => {
    const now = Date.now()
    stages.push({stage, durationMs: now - stageStarted, peakRssBytes: stagePeak})
    stageStarted = now
    stagePeak = null
  }
  const buildArgs = [
    '--max-old-space-size=' + maxOldSpaceMb,
    join(stageDir, 'tools', 'build', 'build.mjs'),
    '--zone',
    'multi',
    '--replicate',
    String(replicate),
    '--zone-count',
    String(zoneCount),
    '--archive',
    archiveId,
  ]
  const childEnv: NodeJS.ProcessEnv = {
    ...process.env,
    MSIS3_CAPACITY_STAGE: stageDir,
    PYTHONDONTWRITEBYTECODE: '1',
  }
  delete childEnv.MSIS3_VERIFIED_ROOT
  delete childEnv.MSIS3_VERIFIED_ZONE
  const exitCode = await new Promise<number>((resolveExit, rejectExit) => {
    const child = spawn(process.execPath, buildArgs, {
      cwd: stageDir,
      stdio: ['inherit', 'inherit', 'inherit', 'ipc'],
      env: childEnv,
    })
    child.on('message', (message: unknown) => {
      if (!message || typeof message !== 'object' || !('stage' in message) || typeof message.stage !== 'string') return
      finishStage()
      stage = message.stage
    })
    const poll = setInterval(() => {
      if (!child.pid) return
      const rss = subtreeRssBytes(child.pid)
      if (rss !== null && (stagePeak === null || rss > stagePeak)) stagePeak = rss
      if (rss !== null && (peakRssBytes === null || rss > peakRssBytes)) peakRssBytes = rss
    }, 500)
    child.on('error', error => {
      clearInterval(poll)
      rejectExit(error)
    })
    child.on('close', code => {
      clearInterval(poll)
      resolveExit(code ?? 1)
    })
  })
  finishStage()
  const pointerCheck = await verifyLivePointersUnchanged(beforePointers)
  process.stderr.write(
    `Verified ${pointerCheck.checkedCount} live pointers unchanged (${pointerCheck.pattern}; missing evidence dirs: ${pointerCheck.missingEvidenceDirs.length})\n`,
  )
  await writeFile(
    assertSafeOutputFilePath(stageDir, 'build-stages.json', '--stage'),
    JSON.stringify({exitCode, stages}, null, 2) + '\n',
  )
  if (exitCode !== 0) throw new Error('Isolated build exited with code ' + exitCode)

  const multiDir = join(stageDir, 'zones', 'multi')
  const pointerFile = await resolveContainedFile(
    stageDir,
    stageDir,
    join(multiDir, 'evidence', pointerName(archiveId)),
    'stage build pointer',
    {noSymlinks: true},
  )
  const pointer = await readBoundedJson<{
    schemaVersion?: number
    destination?: string
    sha256?: string
    receiptRoot?: string
    tier?: unknown
  }>(pointerFile.physical, RECEIPT_READ_LIMITS.smallJsonBytes, 'stage build pointer')
  if (pointer.schemaVersion !== POINTER_SCHEMA || !pointer.destination || !pointer.sha256 || !pointer.receiptRoot) {
    throw new Error('Malformed stage build pointer: ' + pointerFile.resolved)
  }
  if (pointer.tier !== undefined) assertValidTier(pointer.tier, 'stage build pointer tier')
  const builtArchive = await resolveContainedFile(
    join(multiDir, 'builds'),
    join(multiDir, 'builds'),
    resolve(multiDir, pointer.destination),
    'built archive',
    {noSymlinks: true},
  )
  const builtWorkspace = await resolveContainedDir(
    stageDir,
    stageDir,
    sourceRoot(multiDir, archiveId),
    'built workspace',
    {noSymlinks: true},
  )
  const canonicalReceipts = receiptRoot(multiDir, pointer.sha256.slice(0, 12))
  const builtReceipts = await resolveContainedDir(
    stageDir,
    stageDir,
    resolve(multiDir, pointer.receiptRoot),
    'built receipts',
    {noSymlinks: true},
  )
  if (builtReceipts.resolved !== canonicalReceipts) {
    throw new Error(`Stage build pointer receiptRoot (${builtReceipts.resolved}) differs from canonical owner ${canonicalReceipts}`)
  }
  const builtArchiveSha = sha(await readBoundedFile(builtArchive.physical, CAPACITY_READ_LIMITS.maxArchiveBytes, 'built archive'))
  if (builtArchiveSha !== pointer.sha256) {
    throw new Error(`Built archive sha256 (${builtArchiveSha.slice(0, 12)}) disagrees with stage pointer (${pointer.sha256.slice(0, 12)})`)
  }

  const result: IsolatedBuildResult = {
    stageDir,
    zoneCount,
    replicate,
    archiveId,
    archivePath: builtArchive.resolved,
    workspaceDir: builtWorkspace.resolved,
    receiptsDir: builtReceipts.resolved,
    sha256: builtArchiveSha,
    durationMs: Date.now() - started,
    peakRssBytes,
    stages,
    livePointersVerifiedUnchanged: true,
  }
  await writeFile(
    assertSafeOutputFilePath(stageDir, 'isolated-build.json', '--stage'),
    JSON.stringify(result, null, 2) + '\n',
  )
  process.stdout.write(JSON.stringify(result, null, 2) + '\n')
}

export async function computeCapacityReport(
  command: 'budget' | 'hfr' | 'measure',
  values: Record<string, any>,
): Promise<CapacityReport> {
  const hfrConfig = command === 'hfr' || command === 'measure' ? parseHfrOptions(values) : null
  if (hfrConfig && values['no-admission']) {
    throw new Error('--no-admission is only supported for budget; hfr and measure require toolkit admission before browser')
  }

  const inputs = await resolveCapacityInputs(values, CAPACITY_READ_LIMITS.maxArchiveBytes)
  if (inputs.artifactPath && inputs.workspaceDir && !inputs.receiptsDir) {
    throw new Error('Provide --receipts to bind --workspace and --artifact to the same build')
  }
  if (command === 'budget' && !inputs.artifactPath && !inputs.workspaceDir) {
    throw new Error('budget requires --artifact FILE.sb3, --workspace DIR, or --isolated-root DIR')
  }
  if ((command === 'hfr' || command === 'measure') && !inputs.artifactPath) {
    throw new Error(`${command} requires --artifact FILE.sb3 or --isolated-root DIR`)
  }

  // validate receipts & archive digest up front so mixed or malformed inputs fail closed before heavy work
  let validatedReceipts: ValidatedReceipts | null = null
  if (inputs.receiptsDir) {
    validatedReceipts = await loadValidatedReceipts(inputs.receiptsDir, {
      ...(inputs.isolatedRoot && inputs.physicalIsolatedRoot
        ? {containedIn: {root: inputs.isolatedRoot, physicalRoot: inputs.physicalIsolatedRoot}}
        : {}),
      zoneBinding: inputs.zoneBinding,
      expectedTier: inputs.expectedTier,
      expectedCompiledSha256: inputs.expectedCompiledSha256,
    })
    if (inputs.expectedArchiveSha256 && validatedReceipts.finalSha256 !== inputs.expectedArchiveSha256) {
      throw new Error(
        `Stage mismatch: stage sha256 (${inputs.expectedArchiveSha256.slice(0, 12)}) differs from receipts (${validatedReceipts.finalSha256.slice(0, 12)})`,
      )
    }
    if (
      inputs.expectedZoneCount !== null &&
      validatedReceipts.zoneCount !== inputs.expectedZoneCount
    ) {
      throw new Error(
        `Stage mismatch: stage zoneCount (${inputs.expectedZoneCount}) differs from zones.json (${validatedReceipts.zoneCount})`,
      )
    }
  }

  let archiveBytes: Buffer | undefined
  let actualArchiveSha256: string | null = null
  if (inputs.artifactPath) {
    archiveBytes = await readBoundedFile(inputs.artifactPath, CAPACITY_READ_LIMITS.maxArchiveBytes, 'archive')
    actualArchiveSha256 = sha(archiveBytes)
    if (inputs.expectedArchiveSha256 && actualArchiveSha256 !== inputs.expectedArchiveSha256) {
      throw new Error(
        `Stage mismatch: archive sha256 (${actualArchiveSha256.slice(0, 12)}) differs from stage metadata (${inputs.expectedArchiveSha256.slice(0, 12)})`,
      )
    }
    if (inputs.expectedArchiveByteLength !== null && archiveBytes.byteLength !== inputs.expectedArchiveByteLength) {
      throw new Error(
        `Stage mismatch: archive byteLength (${archiveBytes.byteLength}) differs from stage build pointer (${inputs.expectedArchiveByteLength})`,
      )
    }
    if (validatedReceipts) {
      assertReceiptsMatchArchive(validatedReceipts, actualArchiveSha256, archiveBytes.byteLength)
    }
  }

  const workspace =
    inputs.workspaceDir
      ? await measureWorkspace(inputs.workspaceDir, inputs.receiptsDir, {validatedReceipts})
      : null
  const archive =
    (command === 'budget' || command === 'measure') && inputs.artifactPath
      ? await measureArchive(inputs.artifactPath, {
          receiptsDir: inputs.receiptsDir,
          runAdmission: !values['no-admission'],
          measureVmHeap: !values['no-vm-heap'],
          archiveBytes,
          validatedReceipts,
        })
      : null

  let hfr: HfrReport | null = null
  if (hfrConfig) {
    let canRunBrowser = true
    let resolvedSettings: Record<string, any> | null = archive?.settings ?? null
    if (command === 'hfr') {
      // apply authoritative toolkit edit admission before launching chromium
      const admission = await admitArchiveForCapacity(archiveBytes!, actualArchiveSha256!)
      if (!admission.summary.passed) {
        throw new Error(
          `Toolkit admission refused archive before browser run at ${admission.summary.stage ?? 'unknown'} (${admission.summary.code ?? 'error'}): ${admission.summary.error}`,
        )
      }
      const targets = admission.admitted.project.targets
      const stage = targets.find((target: {isStage?: boolean}) => target.isStage)
      if (!stage) throw new Error('Archive has no stage target')
      resolvedSettings = archiveSettings(stage)
      if (validatedReceipts?.zones) {
        assertZoneReceivers(validatedReceipts.zones, targets)
        assertZonesMatchTargets(
          validatedReceipts.zones,
          targets.map((target: any) => String(target?.name ?? '')),
          'archive project.json',
        )
      }
    } else if (archive && archive.toolkitAdmission.passed !== true) {
      canRunBrowser = false
      process.stderr.write(
        `Skipping HFR browser benchmark: toolkit admission refused archive at ${archive.toolkitAdmission.stage ?? 'unknown'} (${archive.toolkitAdmission.code ?? 'error'}): ${archive.toolkitAdmission.error}\n`,
      )
    }

    if (canRunBrowser) {
      const {runHfrBenchmark} = await import('./capacity-hfr.ts')
      hfr = await runHfrBenchmark({
        archivePath: inputs.artifactPath!,
        expectedSha256: actualArchiveSha256!,
        archiveBytes,
        archiveSettings: resolvedSettings,
        ...hfrConfig,
      })
    }
  }

  const verifiedZoneCount = archive ? archive.zoneCount : validatedReceipts?.zoneCount ?? null
  const fallbackLabel = inputs.artifactPath?.split('/').at(-1) ?? inputs.workspaceDir?.split('/').at(-1) ?? 'capacity'
  return assembleReport({
    label: values.label ? String(values.label) : fallbackLabel,
    zoneCount: verifiedZoneCount,
    isolatedInputs: {
      isolatedRoot: inputs.isolatedRoot,
      workspaceDir: inputs.workspaceDir,
      archivePath: inputs.artifactPath,
      receiptsDir: inputs.receiptsDir,
    },
    workspace,
    archive,
    hfr,
  })
}

async function runBudgetOrMeasure(command: 'budget' | 'hfr' | 'measure', values: Record<string, any>): Promise<void> {
  validateOutputTargets(values)
  const report = await computeCapacityReport(command, values)
  await emitOutputs(report, formatCapacityMarkdown(report), values)
}

async function runCompare(values: Record<string, any>): Promise<void> {
  validateOutputTargets(values)
  if (!values.base || !values.target) throw new Error('compare requires --base A.json and --target B.json')
  const base = await readBoundedJson<CapacityReport>(resolve(String(values.base)), RECEIPT_READ_LIMITS.smallJsonBytes, '--base')
  const target = await readBoundedJson<CapacityReport>(resolve(String(values.target)), RECEIPT_READ_LIMITS.smallJsonBytes, '--target')
  const diff = compareReports(base, target)
  await emitOutputs(diff, formatComparisonMarkdown(diff), values)
}

export async function main(argv = process.argv.slice(2)): Promise<void> {
  const [command, ...rest] = argv
  if (!command || command === '--help' || command === '-h') {
    process.stdout.write(HELP + '\n')
    return
  }
  const {values} = parseArgs({
    args: rest,
    strict: true,
    allowPositionals: false,
    options: {
      help: {type: 'boolean', short: 'h'},
      'isolated-root': {type: 'string'},
      artifact: {type: 'string'},
      workspace: {type: 'string'},
      receipts: {type: 'string'},
      archive: {type: 'string'},
      label: {type: 'string'},
      'no-vm-heap': {type: 'boolean'},
      'no-admission': {type: 'boolean'},
      rates: {type: 'string'},
      'warm-runs': {type: 'string'},
      'load-timeout-ms': {type: 'string'},
      'load-diagnostics': {type: 'boolean'},
      'warmup-ms': {type: 'string'},
      'sample-ms': {type: 'string'},
      display: {type: 'string'},
      headed: {type: 'boolean'},
      'allow-synthetic-fallback': {type: 'boolean'},
      swiftshader: {type: 'boolean'},
      'no-gpu-probe': {type: 'boolean'},
      scene: {type: 'string'},
      'zone-index': {type: 'string'},
      act: {type: 'string'},
      character: {type: 'string'},
      'hold-key': {type: 'string'},
      resolution: {type: 'string'},
      unpackaged: {type: 'boolean'},
      channel: {type: 'string'},
      stage: {type: 'string'},
      'zone-count': {type: 'string'},
      replicate: {type: 'string'},
      'max-old-space-mb': {type: 'string'},
      'copy-frame-cache': {type: 'boolean'},
      base: {type: 'string'},
      target: {type: 'string'},
      out: {type: 'string'},
      json: {type: 'string'},
      md: {type: 'string'},
      'json-stdout': {type: 'boolean'},
    },
  })
  if (values.help) {
    process.stdout.write(HELP + '\n')
    return
  }
  if (command === 'budget' || command === 'hfr' || command === 'measure') {
    await runBudgetOrMeasure(command, values)
  } else if (command === 'build') {
    await runIsolatedBuild(values)
  } else if (command === 'compare') {
    await runCompare(values)
  } else {
    throw new Error('Unknown command "' + command + '". Run with --help for usage.')
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(error => {
    process.stderr.write((error instanceof Error ? error.message : String(error)) + '\n')
    process.exitCode = 1
  })
}
