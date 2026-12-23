// tools/capacity/capacity-inputs.test.ts
// verify matched capacity inputs, compiler/archive totals & mixed-stage rejection

import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {cp, link, mkdir, mkdtemp, readFile, realpath, rm, symlink, writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {dirname, join} from 'node:path'
import {after, before, describe, test} from 'node:test'
import {pointerName, receiptRoot, writePointer} from '../core/archives.mjs'
import {admitArchiveForCapacity, budgetEntry, measureArchive, resolveArchiveJsonScan} from './capacity-budget.ts'
import {runHfrBenchmark} from './capacity-hfr.ts'
import {loadValidatedReceipts, readMediaImportsMetadata} from './capacity-inputs.ts'
import {computeCapacityReport} from './capacity.ts'
import type {CapacityReport} from './capacity-types.ts'
import {PROFILES} from '../core/engine.mjs'
import {COMPILE_LIMITS, RESOURCE_PROFILE} from '../core/limits.mjs'
import {applyProjectSettings} from '../build/project-settings.mjs'
import {authoring, edit, ir, media, sha} from '../core/toolkit.mjs'

const DEFAULT_ARCHIVE_ID = 'turbowarp-hfr'
const SVG_BYTES = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
const SVG_MD5 = createHash('md5').update(SVG_BYTES).digest('hex')
const SVG_MD5EXT = `${SVG_MD5}.svg`

interface StageFixtureOptions {
  name: string
  zoneCount: number
  archiveId?: string
  receiverCount?: number
}

interface StageFixture {
  stageDir: string
  archivePath: string
  workspaceDir: string
  receiptsDir: string
  pointerPath: string
  isolatedBuildPath: string
  archiveBytes: Buffer
  sha256: string
  zoneCount: number
  expectedScripts: number
  expectedProcedures: number
  expectedScriptRoots: number
}

const runBudget = (values: Record<string, any>): Promise<CapacityReport> =>
  computeCapacityReport('budget', {...values, 'no-vm-heap': true})

const runHfr = (values: Record<string, any>): Promise<CapacityReport> =>
  computeCapacityReport('hfr', {...values, rates: '60', display: 'synthetic'})

// inspect project.json bytes, top-level script roots & zone-entry receivers directly from raw zip bytes
async function inspectArchiveFile(archivePath: string) {
  const bytes = await readFile(archivePath)
  const unpacked = await media.readSb3(bytes)
  const project = JSON.parse(unpacked.projectJsonText) as {targets?: Array<{blocks?: Record<string, unknown>}>}
  let scriptRoots = 0
  let zoneReceivers = 0
  for (const target of project.targets ?? []) {
    for (const block of Object.values(target.blocks ?? {})) {
      if (!block || Array.isArray(block) || typeof block !== 'object') continue
      const record = block as {opcode?: string; topLevel?: boolean; fields?: {BROADCAST_OPTION?: unknown[]}}
      if (record.topLevel === true) scriptRoots++
      if (record.opcode === 'event_whenbroadcastreceived' && record.fields?.BROADCAST_OPTION?.[0] === 's3k_zone_enter') {
        zoneReceivers++
      }
    }
  }
  return {
    sha256: sha(bytes),
    archiveBytes: bytes.byteLength,
    projectJsonBytes: unpacked.metrics.projectJsonBytes,
    scriptRoots,
    zoneReceivers,
  }
}

async function compiledProjectJsonBytes(receiptsDir: string): Promise<number | null> {
  const bytes = await readFile(join(receiptsDir, 'compiled.sb3')).catch(() => null)
  return bytes ? (await media.readSb3(bytes)).metrics.projectJsonBytes : null
}

function procedureSource(label: string, value: number, y: number): Buffer {
  return Buffer.from(
    JSON.stringify({
      schemaVersion: 2,
      kind: 'procedure',
      signature: {parts: [{kind: 'label', text: label}], warp: true},
      body: {
        blocks: [
          {
            nodeKind: 'ordinary',
            opcode: 'data_setvariableto',
            fields: [{name: 'VARIABLE', value: {valueKind: 'entity', value: {entityKind: 'declaration', id: 's3k_zone_index'}}}],
            inputs: [{name: 'VALUE', value: {valueKind: 'literal', value}}],
          },
        ],
      },
      workspace: {x: 0, y},
    }) + '\n',
  )
}

function zoneEnterScriptSource(resetProcId: string, stepProcId: string): Buffer {
  return Buffer.from(
    JSON.stringify({
      schemaVersion: 2,
      kind: 'script',
      root: {
        rootKind: 'eventScript',
        hat: {
          nodeKind: 'ordinary',
          opcode: 'event_whenbroadcastreceived',
          fields: [{name: 'BROADCAST_OPTION', value: {valueKind: 'entity', value: {entityKind: 'declaration', id: 's3k_zone_enter'}}}],
          inputs: [],
        },
        body: {
          blocks: [
            {nodeKind: 'procedureCall', procedureId: resetProcId, arguments: []},
            {nodeKind: 'procedureCall', procedureId: stepProcId, arguments: []},
          ],
        },
      },
      workspace: {x: 0, y: 240},
    }) + '\n',
  )
}

// build a minimal valid baseline sb3 with Stage, S3K Zone Select, sonic & one simulation sprite per zone
async function buildBaselineProject(workspaceDir: string, zoneCount: number) {
  const costume = {name: 'blank', assetId: SVG_MD5, md5ext: SVG_MD5EXT, dataFormat: 'svg', rotationCenterX: 0, rotationCenterY: 0}
  const stageTarget = {
    isStage: true,
    name: 'Stage',
    variables: {},
    lists: {},
    broadcasts: {},
    blocks: {},
    comments: {},
    currentCostume: 0,
    costumes: [{...costume, name: 'backdrop1'}],
    sounds: [],
    volume: 70,
    layerOrder: 0,
    tempo: 60,
    videoTransparency: 50,
    videoState: 'on',
    textToSpeechLanguage: null,
  }
  const baseline = ir.ProjectIR.fromProjectJson(
    {targets: [stageTarget], monitors: [], extensions: [], meta: {semver: '3.0.0', vm: '0.2.0', agent: ''}},
    [{path: SVG_MD5EXT, bytes: SVG_BYTES}],
  )
  baseline.addSprite('S3K Zone Select', {visible: false, costumes: [costume]})
  baseline.addSprite('sonic', {visible: false, costumes: [costume]})
  for (let i = 1; i <= zoneCount; i++) baseline.addSprite(`Zone ${i} Simulation`, {visible: false, costumes: [costume]})

  const baselineBytes = Buffer.from(await baseline.toSb3())
  await mkdir(workspaceDir, {recursive: true})
  await writeFile(join(workspaceDir, 'baseline.sb3'), baselineBytes)
  const evidence = edit.targetEntityEvidenceSetV1(baseline.json) as Array<{targetIndex: number; semanticFingerprintSha256: string}>
  const fingerprint = (index: number) => evidence.find(entry => entry.targetIndex === index)!.semanticFingerprintSha256
  return {baselineBytes, baselineSha: sha(baselineBytes), fingerprint}
}

// build typed workspace sources with 2 procedures per zone and 1 s3k_zone_enter receiver for the first receiverCount zones
async function buildWorkspaceInputs(workspaceDir: string, zoneCount: number, receiverCount: number, archiveId: string) {
  const {baselineBytes, baselineSha, fingerprint} = await buildBaselineProject(workspaceDir, zoneCount)
  const files: Array<{path: string; bytes: Buffer}> = [{path: 'baseline.sb3', bytes: baselineBytes}]
  const addSource = async (relPath: string, bytes: Buffer) => {
    await mkdir(dirname(join(workspaceDir, relPath)), {recursive: true})
    await writeFile(join(workspaceDir, relPath), bytes)
    files.push({path: relPath, bytes})
  }
  const makeTarget = (id: string, kind: 'stage' | 'sprite', name: string, index: number, declarations: unknown[] = []) => ({
    id,
    kind,
    name,
    existing: {expectedSemanticFingerprintSha256: fingerprint(index)},
    logicMode: 'replace' as const,
    declarations,
    scripts: [] as Array<{id: string; path: string}>,
    procedures: [] as Array<{id: string; path: string}>,
  })
  const targets = [
    makeTarget('stage', 'stage', 'Stage', 0, [
      {id: 's3k_zone_enter', kind: 'broadcast', name: 's3k_zone_enter'},
      {id: 's3k_zone_index', kind: 'variable', name: 's3k_zone_index', initialValue: 1},
    ]),
    makeTarget('s3k_zone_select', 'sprite', 'S3K Zone Select', 1),
    makeTarget('sonic', 'sprite', 'sonic', 2),
  ]
  const zones: Array<{id: string; index: number}> = []
  const renamed: Record<string, Record<string, string>> = {}
  const owners: Record<string, string> = {}

  for (let i = 1; i <= zoneCount; i++) {
    const zoneId = `zone-${i}`
    const simName = `Zone ${i} Simulation`
    const stepId = `zone_${i}_step`
    const resetId = `zone_${i}_reset`
    const stepPath = `${zoneId}/procedures/step.json`
    const resetPath = `${zoneId}/procedures/reset.json`
    await addSource(stepPath, procedureSource(`zone ${i} step`, i, 0))
    await addSource(resetPath, procedureSource(`zone ${i} reset`, 0, 120))
    owners[stepId] = 'game'
    owners[resetId] = 'game'

    const target = makeTarget(`zone_${i}_sim`, 'sprite', simName, 2 + i)
    target.procedures.push({id: stepId, path: stepPath}, {id: resetId, path: resetPath})
    if (i <= receiverCount) {
      const enterPath = `${zoneId}/scripts/enter.json`
      await addSource(enterPath, zoneEnterScriptSource(resetId, stepId))
      target.scripts.push({id: `zone_${i}_enter`, path: enterPath})
    }
    targets.push(target)
    zones.push({id: zoneId, index: i})
    renamed[zoneId] = {[simName]: simName}
  }

  const manifest = {
    schemaVersion: 2 as const,
    baseline: {kind: 'selectedProject' as const, path: 'baseline.sb3', expectedArtifactSha256: baselineSha},
    targets,
    assets: [],
    runtimeTargets: [PROFILES.turbowarpHfr.runtimeTarget],
    scenarios: [],
    assertions: [],
    output: {path: `multi-${archiveId}.sb3`},
  }
  await writeFile(join(workspaceDir, 'scratch-workspace.json'), JSON.stringify(manifest, null, 2) + '\n')
  return {baselineBytes, files, manifest, zones, renamed, owners}
}

// compile a representative isolated multi-zone stage with the real workspace compiler & settings pass
async function buildCompiledStage(parentDir: string, options: StageFixtureOptions): Promise<StageFixture> {
  const archiveId = options.archiveId ?? DEFAULT_ARCHIVE_ID
  const receiverCount = options.receiverCount ?? options.zoneCount
  const stageDir = join(parentDir, options.name)
  const multiDir = join(stageDir, 'zones', 'multi')
  const workspaceDir = join(multiDir, 'generated', archiveId)
  const buildsDir = join(multiDir, 'builds')
  const {baselineBytes, files, manifest, zones, renamed, owners} = await buildWorkspaceInputs(
    workspaceDir,
    options.zoneCount,
    receiverCount,
    archiveId,
  )

  const compiled = await authoring.compileScratchWorkspaceV2({
    manifest,
    files,
    baselineBytes,
    preparedAssets: [],
    limits: COMPILE_LIMITS,
    resourceProfile: RESOURCE_PROFILE,
  })
  const configured = await applyProjectSettings(compiled.candidateBytes, PROFILES.turbowarpHfr.settings)
  const compiledBytes = Buffer.from(compiled.candidateBytes)
  const archiveBytes = Buffer.from(configured.candidateBytes)
  const compiledSha = sha(compiledBytes)
  const finalSha = sha(archiveBytes)
  const sha12 = finalSha.slice(0, 12)

  const archivePath = join(buildsDir, `multi-${archiveId}-${sha12}.sb3`)
  const receiptsDir = receiptRoot(multiDir, sha12)
  const compiledPath = join(receiptsDir, 'compiled.sb3')
  const pointerPath = join(multiDir, 'evidence', pointerName(archiveId))
  const isolatedBuildPath = join(stageDir, 'isolated-build.json')

  await mkdir(buildsDir, {recursive: true})
  await mkdir(receiptsDir, {recursive: true})
  await writeFile(archivePath, archiveBytes)
  await writeFile(compiledPath, compiledBytes)
  await writeFile(join(receiptsDir, 'compile.json'), JSON.stringify({sha256: compiledSha, destination: compiledPath, plan: compiled.plan}, null, 2) + '\n')
  await writeFile(join(receiptsDir, 'settings.json'), JSON.stringify(configured.receipt, null, 2) + '\n')
  await writeFile(join(receiptsDir, 'zones.json'), JSON.stringify({zones, shared: ['sonic'], renamed}, null, 2) + '\n')
  await writeFile(join(receiptsDir, 'owners.json'), JSON.stringify(owners, null, 2) + '\n')
  await writeFile(join(receiptsDir, 'media-imports.json'), JSON.stringify({tier: 'max', preserved: [], imports: []}, null, 2) + '\n')
  await writePointer(multiDir, archiveId, {
    profile: PROFILES.turbowarpHfr.name,
    acts: [1, 2],
    tier: 'max',
    destination: archivePath,
    sha256: finalSha,
    byteLength: archiveBytes.byteLength,
    compiled: {destination: compiledPath, sha256: compiledSha},
    sourceManifest: join(workspaceDir, 'scratch-workspace.json'),
    receiptRoot: receiptsDir,
    settings: configured.receipt.settings,
    zones,
  })
  await writeFile(
    isolatedBuildPath,
    JSON.stringify(
      {
        stageDir,
        zoneCount: options.zoneCount,
        replicate: Math.ceil(options.zoneCount / 6),
        archiveId,
        archivePath,
        workspaceDir,
        receiptsDir,
        sha256: finalSha,
        durationMs: 1,
        peakRssBytes: null,
        stages: [],
        livePointersVerifiedUnchanged: true,
      },
      null,
      2,
    ) + '\n',
  )

  return {
    stageDir,
    archivePath,
    workspaceDir,
    receiptsDir,
    pointerPath,
    isolatedBuildPath,
    archiveBytes,
    sha256: finalSha,
    zoneCount: options.zoneCount,
    expectedScripts: receiverCount,
    expectedProcedures: options.zoneCount * 2,
    expectedScriptRoots: receiverCount + options.zoneCount * 2,
  }
}

// verify a matched budget report against the actual compiler receipt & final archive bytes
async function assertMatchedBudgetReport(
  report: CapacityReport,
  expected: {zoneCount: number; archivePath: string; receiptsDir: string; scripts?: number; procedures?: number},
): Promise<void> {
  assert.ok(report.workspace && report.archive, 'report must include workspace and archive budgets')
  assert.equal(report.archive.toolkitAdmission.passed, true)

  const receipts = await loadValidatedReceipts(expected.receiptsDir)
  const inspected = await inspectArchiveFile(expected.archivePath)
  assert.equal(report.archive.sha256, inspected.sha256)
  assert.equal(report.archive.sha256, receipts.finalSha256)
  assert.equal(report.archive.archiveBytes, inspected.archiveBytes)

  assert.equal(report.archive.projectJsonBytes, inspected.projectJsonBytes)
  assert.equal(report.archive.budgets.find(entry => entry.metric === 'projectJsonBytes')?.observed, inspected.projectJsonBytes)
  assert.equal(report.workspace.compileReceiptCosts?.projectJsonBytes, receipts.compile.plan.costs.projectJsonBytes)
  const compiledJsonBytes = await compiledProjectJsonBytes(expected.receiptsDir)
  if (compiledJsonBytes !== null) assert.equal(compiledJsonBytes, receipts.compile.plan.costs.projectJsonBytes)

  assert.ok(report.workspace.scripts > 0 && report.workspace.procedures > 0)
  if (expected.scripts !== undefined) assert.equal(report.workspace.scripts, expected.scripts)
  if (expected.procedures !== undefined) assert.equal(report.workspace.procedures, expected.procedures)
  const totalScriptRoots = report.workspace.scripts + report.workspace.procedures
  assert.equal(totalScriptRoots, receipts.compile.plan.costs.scriptRoots)
  assert.equal(report.workspace.compileReceiptCosts?.scriptRoots, totalScriptRoots)
  assert.equal(report.workspace.budgets.find(entry => entry.metric === 'scripts')?.observed, totalScriptRoots)
  assert.equal(report.archive.counts.scriptRoots, totalScriptRoots)
  assert.equal(report.archive.counts.scriptRoots, inspected.scriptRoots)
  assert.equal(report.archive.budgets.find(entry => entry.metric === 'scripts')?.observed, totalScriptRoots)
  assert.equal(report.workspace.sourceBytes, receipts.compile.plan.costs.sourceBytes)

  assert.equal(report.zoneCount, expected.zoneCount)
  assert.equal(report.archive.zoneCount, expected.zoneCount)
  assert.equal(inspected.zoneReceivers, expected.zoneCount)
}

describe('capacity inputs on compiled 6-zone and 14-zone stages', () => {
  let root = ''
  let stage6: StageFixture
  let stage14: StageFixture

  before(async () => {
    root = await realpath(await mkdtemp(join(tmpdir(), 'msis3-capacity-t3-')))
    stage6 = await buildCompiledStage(root, {name: 'stage6', zoneCount: 6})
    stage14 = await buildCompiledStage(root, {name: 'stage14', zoneCount: 14})
  })

  after(async () => {
    if (root) await rm(root, {recursive: true, force: true})
  })

  test('matched inputs agree with compiler roots (procedures included), JSON bytes, zone count & identity', async () => {
    for (const stage of [stage6, stage14]) {
      const report = await runBudget({'isolated-root': stage.stageDir})
      await assertMatchedBudgetReport(report, {
        zoneCount: stage.zoneCount,
        archivePath: stage.archivePath,
        receiptsDir: stage.receiptsDir,
        scripts: stage.expectedScripts,
        procedures: stage.expectedProcedures,
      })
    }

    const explicit6 = await runBudget({
      artifact: stage6.archivePath,
      workspace: stage6.workspaceDir,
      receipts: stage6.receiptsDir,
    })
    await assertMatchedBudgetReport(explicit6, {
      zoneCount: 6,
      archivePath: stage6.archivePath,
      receiptsDir: stage6.receiptsDir,
      scripts: stage6.expectedScripts,
      procedures: stage6.expectedProcedures,
    })

    // standalone archive without receipts keeps an unknown zone count instead of guessing
    const standalone6 = await runBudget({artifact: stage6.archivePath})
    assert.equal(standalone6.workspace, null)
    assert.equal(standalone6.zoneCount, null)
    assert.equal(standalone6.archive?.zoneCount, null)
    assert.equal(standalone6.archive?.toolkitAdmission.passed, true)
    assert.equal(standalone6.archive?.sha256, stage6.sha256)
    assert.equal(standalone6.archive?.counts.scriptRoots, stage6.expectedScriptRoots)
  })

  test('mixed 6-zone and 14-zone archive, workspace and receipts fail even when archive admission passes', async () => {
    assert.equal((await admitArchiveForCapacity(stage6.archiveBytes, stage6.sha256)).summary.passed, true)
    assert.equal((await admitArchiveForCapacity(stage14.archiveBytes, stage14.sha256)).summary.passed, true)

    await assert.rejects(
      () => runBudget({'isolated-root': stage14.stageDir, artifact: stage6.archivePath}),
      /Mixed inputs: --artifact .* is outside --isolated-root/,
    )
    await assert.rejects(
      () => runBudget({artifact: stage6.archivePath, workspace: stage14.workspaceDir, receipts: stage14.receiptsDir}),
      /Archive mismatch/,
    )
    await assert.rejects(
      () => runBudget({artifact: stage6.archivePath, workspace: stage14.workspaceDir, receipts: stage6.receiptsDir}),
      /Workspace mismatch/,
    )
    await assert.rejects(
      () => runBudget({artifact: stage6.archivePath, workspace: stage14.workspaceDir}),
      /Provide --receipts to bind --workspace and --artifact/,
    )
  })

  test('zone-entry receivers, HFR workspace/re-read guards & stage metadata binding fail closed', async () => {
    // valid target mapping & sha chain, but 6 zones claimed for 5 s3k_zone_enter receivers
    const badReceivers = await buildCompiledStage(root, {name: 'bad-receivers', zoneCount: 6, receiverCount: 5})
    await assert.rejects(
      () => runBudget({'isolated-root': badReceivers.stageDir}),
      /zones\.json lists 6 zones for 5 archive receivers/,
    )
    await assert.rejects(
      () => runHfr({'isolated-root': badReceivers.stageDir}),
      /zones\.json lists 6 zones for 5 archive receivers/,
    )

    // hfr checks workspace bindings & archive re-read digest before starting any browser
    await assert.rejects(
      () => runHfr({artifact: stage6.archivePath, workspace: stage14.workspaceDir, receipts: stage6.receiptsDir}),
      /Workspace mismatch/,
    )
    await assert.rejects(
      () =>
        runHfrBenchmark({
          archivePath: stage6.archivePath,
          expectedSha256: stage14.sha256,
          rates: [60],
          warmRuns: 0,
          warmupMs: 0,
          sampleMs: 250,
          display: 'synthetic',
          headed: false,
          swiftshader: false,
          allowSyntheticFallback: false,
          enableGpuProbe: false,
          scene: {scene: 'play', zoneIndex: 1, act: 1, character: 0, holdKey: null, resolution: 720, packagedRuntime: true},
        }),
      /Archive SHA-256 mismatch on HFR re-read/,
    )

    // mutate the local badReceivers fixture rather than shared stage14 so tests stay order-independent
    await writeFile(badReceivers.archivePath, stage6.archiveBytes)
    await assert.rejects(
      () => runBudget({'isolated-root': badReceivers.stageDir}),
      /Stage mismatch: archive sha256 .* differs from stage metadata/,
    )
  })

  test('admitted and bounded --no-admission paths agree with finite archive JSON metrics & budgets', async () => {
    const admitted = await runBudget({artifact: stage6.archivePath})
    const scanned = await runBudget({artifact: stage6.archivePath, 'no-admission': true})
    assert.ok(admitted.archive && scanned.archive)
    assert.equal(admitted.archive.toolkitAdmission.ran, true)
    assert.equal(admitted.archive.toolkitAdmission.passed, true)
    assert.equal(scanned.archive.toolkitAdmission.ran, false)
    assert.equal(scanned.archive.toolkitAdmission.passed, null)

    assert.equal(scanned.archive.entries, admitted.archive.entries)
    assert.equal(scanned.archive.projectJsonBytes, admitted.archive.projectJsonBytes)
    for (const key of ['jsonNodes', 'jsonDepth', 'maxMembersPerContainer', 'maxStringCodeUnits'] as const) {
      const a = admitted.archive.counts[key]
      const b = scanned.archive.counts[key]
      assert.ok(Number.isSafeInteger(a) && a > 0, `admitted ${key} must be a positive safe integer, got ${String(a)}`)
      assert.equal(b, a, `--no-admission ${key} must match admitted value`)
    }
    assert.deepEqual(scanned.archive.budgets, admitted.archive.budgets)
    for (const entry of [...admitted.archive.budgets, ...scanned.archive.budgets]) {
      assert.ok(Number.isFinite(entry.observed), `${entry.metric} observed must be finite`)
      if (entry.limit !== null) assert.ok(Number.isFinite(entry.limit), `${entry.metric} limit must be finite`)
      if (entry.hardLimit !== null) assert.ok(Number.isFinite(entry.hardLimit), `${entry.metric} hardLimit must be finite`)
      if (entry.ratio !== null) assert.ok(Number.isFinite(entry.ratio), `${entry.metric} ratio must be finite`)
      if (entry.headroom !== null) assert.ok(Number.isFinite(entry.headroom), `${entry.metric} headroom must be finite`)
    }
    const membersRow = admitted.archive.budgets.find(entry => entry.metric === 'membersPerContainer')
    const stringsRow = admitted.archive.budgets.find(entry => entry.metric === 'stringCodeUnits')
    assert.equal(membersRow?.observed, admitted.archive.counts.maxMembersPerContainer)
    assert.equal(stringsRow?.observed, admitted.archive.counts.maxStringCodeUnits)

    // --no-admission diagnostic path stays bounded through toolkit unpackSb3 limits
    await assert.rejects(
      () =>
        measureArchive(stage6.archivePath, {
          runAdmission: false,
          measureVmHeap: false,
          readLimits: {maxProjectJsonBytes: 1},
        }),
      /project\.json exceeds 1 bytes/,
    )
  })

  test('budgetEntry and resolveArchiveJsonScan reject non-finite or missing metric inputs', () => {
    const badNumbers = [Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY, -1, undefined as unknown as number]
    for (const bad of badNumbers) {
      assert.throws(() => budgetEntry('membersPerContainer', bad, 400_000, 400_000, 'count'), RangeError)
      assert.throws(() => budgetEntry('membersPerContainer', 10, bad, 400_000, 'count'), RangeError)
      assert.throws(() => budgetEntry('membersPerContainer', 10, 400_000, bad, 'count'), RangeError)
    }

    const sampleProject = {targets: [{blocks: {a: 'hello-world', b: [1, 2, 3]}}]}
    assert.throws(() => resolveArchiveJsonScan(sampleProject, {nodes: 10, maxDepth: 4}), RangeError)
    assert.throws(() => resolveArchiveJsonScan(sampleProject, {nodes: Number.NaN, maximumDepth: 4}), RangeError)
    assert.throws(
      () => resolveArchiveJsonScan(sampleProject, {nodes: 10, maximumDepth: Number.POSITIVE_INFINITY}),
      RangeError,
    )

    const resolved = resolveArchiveJsonScan(sampleProject, {nodes: 9, maximumDepth: 5})
    assert.deepEqual(resolved, {nodes: 9, depth: 5, maxMembers: 3, maxStringCodeUnits: 11})
  })

  test('top-level media-imports tier resists spoofing past 4 KiB and cross-checks pointer.tier', async () => {
    const tierStage = await buildCompiledStage(root, {name: 'tier-spoof', zoneCount: 2})
    const mediaPath = join(tierStage.receiptsDir, 'media-imports.json')
    const pointerRaw = JSON.parse(await readFile(tierStage.pointerPath, 'utf8'))

    // nested "tier": "site" padding > 8 KiB before real top-level "tier": "max" must not flip assetLoad.site
    const decoyPreserved = Array.from({length: 80}, (_, i) => ({
      target: 'sonic',
      name: `decoy-${i}`,
      tier: 'site',
      note: '"tier": "site" ' + 'x'.repeat(80),
    }))
    await writeFile(
      mediaPath,
      JSON.stringify({preserved: decoyPreserved, imports: [], tier: 'max', decodedImportedFrameBytes: 0, textureBytes: 0}) + '\n',
    )
    const maxReport = await runBudget({'isolated-root': tierStage.stageDir})
    assert.equal(maxReport.archive?.tier, 'max')
    assert.equal(maxReport.archive?.assetLoad.site, false)

    // real top-level "tier": "site" past 4 KiB flips assetLoad.site when pointer.tier matches
    const decoyMax = decoyPreserved.map(item => ({...item, tier: 'max', note: '"tier": "max" ' + 'y'.repeat(80)}))
    await writeFile(mediaPath, JSON.stringify({preserved: decoyMax, imports: [], tier: 'site'}) + '\n')
    await assert.rejects(() => runBudget({'isolated-root': tierStage.stageDir}), /Tier mismatch: build pointer tier "max"/)

    await writeFile(tierStage.pointerPath, JSON.stringify({...pointerRaw, tier: 'site'}, null, 2) + '\n')
    const siteReport = await runBudget({'isolated-root': tierStage.stageDir})
    assert.equal(siteReport.archive?.tier, 'site')
    assert.equal(siteReport.archive?.assetLoad.site, true)

    // missing media-imports.json fails closed when pointer asserts a tier
    await rm(mediaPath)
    await assert.rejects(() => runBudget({'isolated-root': tierStage.stageDir}), /Tier mismatch: build pointer tier "site"/)

    // direct metadata parser rejects duplicate keys, unknown tiers, non-string tiers, trailing tokens & non-object roots
    const badFile = join(root, 'bad-media-imports.json')
    const badPayloads: Array<[string, RegExp]> = [
      ['{"tier":"max","tier":"site"}', /duplicate top-level key "tier"/],
      ['{"tier":"max","\\u0074ier":"site"}', /duplicate top-level key "tier"/],
      ['{"tier":"bogus"}', /media-imports\.json tier must be one of/],
      ['{"tier":null}', /top-level tier must be a string/],
      ['{"tier":123}', /top-level tier must be a string/],
      ['[]', /root must be a JSON object/],
      ['{"tier":"max"} trailing', /unexpected trailing token/],
    ]
    for (const [payload, pattern] of badPayloads) {
      await writeFile(badFile, payload)
      await assert.rejects(() => readMediaImportsMetadata(badFile), pattern)
    }
    await writeFile(badFile, '{"\\u0074ier":"site","preserved":[],"imports":[]}')
    assert.deepEqual(await readMediaImportsMetadata(badFile), {tier: 'site'})
  })

  test('receipt ownership rejects symlinked receipts, mismatched owner dir, compile destination & pointer mismatch', async () => {
    const ownerStage = await buildCompiledStage(root, {name: 'receipt-owner', zoneCount: 2})
    const mediaPath = join(ownerStage.receiptsDir, 'media-imports.json')
    const decoyPath = join(ownerStage.receiptsDir, 'decoy-media.json')

    // symlink inside receiptsDir must fail closed
    await writeFile(decoyPath, JSON.stringify({tier: 'max', preserved: [], imports: []}) + '\n')
    await rm(mediaPath)
    await link(decoyPath, mediaPath)
    await assert.rejects(() => loadValidatedReceipts(ownerStage.receiptsDir), /must have a single link/)
    await rm(mediaPath)
    await symlink(decoyPath, mediaPath)
    await assert.rejects(() => loadValidatedReceipts(ownerStage.receiptsDir), /must not be a symbolic link/)
    await rm(mediaPath)
    await writeFile(mediaPath, JSON.stringify({tier: 'max', preserved: [], imports: []}) + '\n')

    // receipts copied under a wrong 12-hex directory prefix must fail ownership
    const wrongOwnerDir = join(dirname(ownerStage.receiptsDir), '000000000000')
    await cp(ownerStage.receiptsDir, wrongOwnerDir, {recursive: true})
    await assert.rejects(() => loadValidatedReceipts(wrongOwnerDir), /Receipt ownership mismatch: receipts directory/)

    // compile.json destination naming another receipt hash or non-compiled.sb3 must fail
    const compilePath = join(ownerStage.receiptsDir, 'compile.json')
    const origCompile = JSON.parse(await readFile(compilePath, 'utf8'))
    await writeFile(compilePath, JSON.stringify({...origCompile, destination: join(wrongOwnerDir, 'compiled.sb3')}) + '\n')
    await assert.rejects(() => loadValidatedReceipts(ownerStage.receiptsDir), /Receipt ownership mismatch: compile\.json destination/)
    await writeFile(compilePath, JSON.stringify(origCompile, null, 2) + '\n')

    // stage build pointer compiled.sha256 disagreement must fail
    const origPointer = JSON.parse(await readFile(ownerStage.pointerPath, 'utf8'))
    const zonePath = join(ownerStage.receiptsDir, 'zones.json')
    const original = await readFile(zonePath)
    const swapped = JSON.parse(original.toString('utf8'))
    delete swapped.renamed[swapped.zones[0].id]
    swapped.zones[0].id = 'foreign'
    swapped.renamed.foreign = {}
    await writeFile(zonePath, JSON.stringify(swapped))
    await assert.rejects(() => runBudget({'isolated-root': ownerStage.stageDir}), /differs from stage build pointer zones/)
    await rm(zonePath)
    await assert.rejects(() => runBudget({'isolated-root': ownerStage.stageDir}), /zones.json/)
    await writeFile(zonePath, original)
    await writeFile(
      ownerStage.pointerPath,
      JSON.stringify({...origPointer, compiled: {...origPointer.compiled, sha256: 'b'.repeat(64)}}, null, 2) + '\n',
    )
    await assert.rejects(
      () => runBudget({'isolated-root': ownerStage.stageDir}),
      /Receipt ownership mismatch: compile\.json sha256/,
    )

    // stage build pointer receiptRoot pointing outside canonical evidence/builds/<sha12> must fail
    await writeFile(ownerStage.pointerPath, JSON.stringify({...origPointer, receiptRoot: wrongOwnerDir}, null, 2) + '\n')
    await assert.rejects(
      () => runBudget({'isolated-root': ownerStage.stageDir}),
      /Stage build pointer receiptRoot .* differs from canonical owner/,
    )
  })
})
