// tools/replay/web-parity-checkpoint.test.ts
// focused synthetic tests for grouping, atomic checkpoints, mismatch PNG verification, trace density & late-art pacing

import assert from 'node:assert/strict'
import {mkdtemp, readFile, rm, writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import test from 'node:test'
import {setTimeout as wait} from 'node:timers/promises'
import {createZoneArt} from '../../web/zone-art.ts'
import {exactJson} from './observe-core.mjs'
import type {Drawn, GlInfo, LoadReport, Loader, Pixels} from './web-parity-browser.ts'
import {
  CHECKPOINT_SCHEMA_VERSION, computePolicyDigest, executeResumedRun, executeSingleRun,
  fileOf, groupCheckpointId, packGzip, revalidateGroupCheckpoint, rgbaHash, shaBytes,
  verifyMismatchPixels,
  type ParityDriver, type ParityPage, type RunSpec, type SideKey, type SideSpec,
} from './web-parity-checkpoint.ts'
import {
  buildRuntimeIdentity, compareRowsDetailed, judge, maxTicksPerStep, runtimeIdentityProblems,
  SAMPLE_EVERY, validateSemanticPass, validateTraceIntegrity, WATCH_STEPS,
  type RuntimeIdentity, type TapeRecord, type Trace,
} from './web-parity-diff.ts'
import {
  createLatePacer, findVisibleBlankSkin, LATE_ZONES, MIN_LATE_BLANK_COSTUMES,
  type LateEvidence, type ZoneWait,
} from './web-parity-late.ts'
import {
  browserLaunchOptions, DEADLINE_EXIT_CODE, GL_ARGS, GROUP_PLAN_POLICY, parseDeadlineMs, planTapeGroups,
  type DeadlineReserves, type GlMode,
} from './web-parity-plan.ts'

const ZERO_RESERVES: DeadlineReserves = {launchMs: 10, tapeMs: 5, chunkMs: 1, shutdownMs: 1}
const GL_GPU: GlInfo = {
  renderer: 'ANGLE (NVIDIA, Vulkan 1.3)',
  vendor: 'Google Inc. (NVIDIA)',
  version: 'WebGL 2.0',
  unmaskedRenderer: 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3090 Direct3D11)',
  unmaskedVendor: 'Google Inc. (NVIDIA)',
}
const GL_SWIFTSHADER: GlInfo = {
  renderer: 'WebKit WebGL',
  vendor: 'WebKit',
  version: 'WebGL 2.0',
  unmaskedRenderer: 'ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device))',
  unmaskedVendor: 'Google Inc. (Google)',
}
const CANVAS_SIZE: [number, number] = [2, 2]
const RUNTIME_GPU: RuntimeIdentity = buildRuntimeIdentity('136.0.7103.25', '/bin/chrome', 'gl-egl', GL_GPU, CANVAS_SIZE)

function makeTape(id: string, ticks: number, expectVal = 1, events: Record<string, any[]> = {}): TapeRecord {
  const input = {ticks, events}
  const expect = {[String(ticks)]: {x: expectVal}}
  return {id, sha256: shaBytes(JSON.stringify([input, expect])), input, expect}
}

function makeInventory(textures: boolean): string[] {
  const base = ['Hydrocity Terrain low', 0, 'tile-0', 'asset001', 16, 16, 1, [32, 32], [16, 16], [32, 32]]
  if (textures) base.push('0123456789abcdef')
  return [exactJson(base)]
}

function makePixels(step: number, rgba: [number, number, number, number], width = CANVAS_SIZE[0], height = CANVAS_SIZE[1]): Pixels {
  const buf = Buffer.alloc(width * height * 4)
  for (let i = 0; i < buf.length; i += 4) {
    buf[i] = rgba[0]; buf[i + 1] = rgba[1]; buf[i + 2] = rgba[2]; buf[i + 3] = rgba[3]
  }
  return {step, width, height, data: buf.toString('base64')}
}

// synthetic lossless frame codec for tests (raw header + bottom-up rgba bytes)
function encodeSynthPng(pixels: Pixels): Buffer {
  const raw = Buffer.from(pixels.data, 'base64')
  const header = Buffer.alloc(8)
  header.writeUInt32BE(pixels.width, 0)
  header.writeUInt32BE(pixels.height, 4)
  return Buffer.concat([header, raw])
}

function decodeSynthPng(bytes: Buffer): Pixels {
  if (bytes.length < 8) throw new Error('truncated synthetic PNG')
  return {
    step: 0,
    width: bytes.readUInt32BE(0),
    height: bytes.readUInt32BE(4),
    data: bytes.subarray(8).toString('base64'),
  }
}

function makeLateEvidence(input: {
  steps: number
  initialZone: number
  handoffs?: Array<{fromZone: number, zone: number, step: number, tick: number}>
}): LateEvidence {
  const {steps, initialZone, handoffs = []} = input
  const loaded = new Set<number>()
  let blanks = MIN_LATE_BLANK_COSTUMES + 20_000
  const waits: ZoneWait[] = []
  const record = (kind: 'entry' | 'handoff', zone: number, fromZone: number | null, step: number, tick: number) => {
    const wasReady = loaded.has(zone)
    const blankBefore = blanks
    if (!wasReady) {
      blanks -= 8_000
      loaded.add(zone)
    }
    waits.push({
      kind, zone, fromZone, step, tick,
      wasReady, becameReady: true, waitMs: 12.5,
      blankBefore, blankAfter: blanks,
      unreadyZonesAfter: LATE_ZONES.filter(z => !loaded.has(z)),
    })
  }
  record('entry', initialZone, null, 0, 0)
  for (const h of handoffs) record('handoff', h.zone, h.fromZone, h.step, h.tick)
  return {
    initialBlankCostumes: MIN_LATE_BLANK_COSTUMES + 20_000,
    initialUnreadyZones: [...LATE_ZONES],
    waits,
    visibleBlankChecks: steps,
    visibleBlankHits: 0,
    stampBlankHits: 0,
  }
}

interface TraceBuildOptions {
  xValue?: number
  lastCanvasHash?: string
  firstCanvasHash?: string
  extraVars?: Record<string, unknown>
  rowOverrides?: Record<number, {v?: Record<string, unknown>, l?: Record<string, string>, q?: Record<string, number>, r?: number, p?: number}>
  storage?: string
  drawn?: Drawn[]
  zoneSprite?: boolean
  stepsPerRow?: number
  ticksPerRow?: number
  initialZone?: number
  handoffAtTick?: {tick: number, zone: number}
  loader?: Loader
}

// build a dense, schema-compliant synthetic trace matching web-parity-browser's row & canvas sampling rules
function makeTrace(tape: TapeRecord, options: TraceBuildOptions = {}): Trace {
  const ticks = tape.input.ticks
  const stepsPerRow = options.stepsPerRow ?? 4
  const ticksPerRow = options.ticksPerRow ?? 1
  const initialZone = options.initialZone ?? 1
  const xVal = options.xValue ?? (tape.expect[String(ticks)]?.x ?? 1)
  const initial = exactJson({
    v: {x: 0, hfr_swapped: 0, s3k_zone_index: initialZone, s3k_act: 1, mode: 'play'},
    l: {stage_list: 'aaaa:1'},
  })
  const rows: string[] = []
  const rowList: Array<{t: number, step: number}> = []
  const watchSteps = new Set<number>()
  let step = 0
  let handoffMeta: {fromZone: number, zone: number, step: number, tick: number} | null = null
  for (let t = ticksPerRow; ; t += ticksPerRow) {
    const tick = Math.min(t, ticks)
    const prevStep = step
    step += stepsPerRow
    const override = options.rowOverrides?.[tick]
    const row: Record<string, unknown> = {t: tick, step, r: override?.r ?? 11, p: override?.p ?? 22}
    const v: Record<string, unknown> = {...(override?.v ?? {})}
    if (tick === ticksPerRow && !Object.hasOwn(v, 'x')) v.x = 0.5
    if (tick === ticks) {
      if (!Object.hasOwn(v, 'x')) v.x = xVal
      if (options.extraVars) Object.assign(v, options.extraVars)
      row.r = override?.r ?? 33
      row.p = override?.p ?? 44
    }
    if (options.handoffAtTick && tick === options.handoffAtTick.tick) {
      v.s3k_zone_index = options.handoffAtTick.zone
      handoffMeta = {fromZone: initialZone, zone: options.handoffAtTick.zone, step, tick}
      for (let s = prevStep + 1; s <= prevStep + 1 + WATCH_STEPS; s++) watchSteps.add(s)
    }
    if (Object.keys(v).length) row.v = v
    if (override?.l) row.l = override.l
    if (override?.q) row.q = override.q
    rows.push(exactJson(row))
    rowList.push({t: tick, step})
    if (tick >= ticks) break
  }
  const endSteps = step
  const rowByStep = new Map(rowList.map(r => [r.step, r.t]))
  const lastSampleStep = [...rowList].reverse().find(r => r.t % SAMPLE_EVERY === 0)?.step ?? endSteps
  const sampleSteps = new Set<number>([rowList[0].step, lastSampleStep])
  for (const r of rowList) if (r.t % SAMPLE_EVERY === 0) sampleSteps.add(r.step)
  for (const s of watchSteps) if (s >= 1 && s <= endSteps) sampleSteps.add(s)
  const orderedSteps = [...sampleSteps].sort((a, b) => a - b)
  const canvases: string[] = []
  let latestTick = 0
  let rowIdx = 0
  for (const s of orderedSteps) {
    while (rowIdx < rowList.length && rowList[rowIdx].step <= s) {
      latestTick = rowList[rowIdx].t
      rowIdx++
    }
    const ended = rowByStep.has(s)
    const tick = ended ? rowByStep.get(s)! : latestTick
    const hash = s === orderedSteps[orderedSteps.length - 1]
      ? (options.lastCanvasHash ?? '2222222222222222')
      : (options.firstCanvasHash ?? '1111111111111111')
    canvases.push(exactJson([s, tick, ended, hash]))
  }
  const sprite = options.zoneSprite === false ? 'Stage' : 'Hydrocity Terrain low'
  const drawn: Drawn[] = options.drawn ?? [
    {sprite, costume: 'tile-0', art: 'asset001@16,16/1', draws: 2, samples: 1, firstSample: orderedSteps[orderedSteps.length - 1], area: 1024},
  ]
  const late = options.loader === 'late'
    ? makeLateEvidence({steps: endSteps, initialZone, handoffs: handoffMeta ? [handoffMeta] : []})
    : undefined
  return {
    tape: tape.id,
    sha256: tape.sha256,
    initial,
    rows,
    canvases,
    end: {
      steps: endSteps,
      ticks: rowList[rowList.length - 1].t,
      samples: canvases.length,
      ms: 500,
      drawn,
      storage: options.storage ?? 'null',
      ...(late ? {late} : {}),
    },
  }
}

function makeSideSpec(name: 'a' | 'b', loader: Loader, options: {
  glMode?: GlMode
  refresh?: number
  textures?: boolean
  zonesReceipt?: string
  policy?: string
  archiveSha?: string
} = {}): SideSpec {
  const glMode = options.glMode ?? 'gl-egl'
  const archiveSha = options.archiveSha ?? shaBytes('archive-' + name)
  const zonesReceipt = options.zonesReceipt ?? shaBytes('zones-receipt')
  const artSha = shaBytes('art')
  const policy = options.policy ?? computePolicyDigest({
    toolkitIdentity: {head: 'abc'},
    processVersions: {node: '24.22.1'},
    browserBinarySha256: shaBytes('chrome-bin'),
    files: [['tools/replay/web-parity.ts', shaBytes('wp')], ['tools/verify/browser.ts', shaBytes('vb')]],
    designed: {},
  })
  const key: SideKey = {
    schemaVersion: CHECKPOINT_SCHEMA_VERSION,
    archive: archiveSha,
    zonesReceipt,
    loader,
    page: shaBytes('page'),
    refresh: options.refresh ?? 240,
    textures: options.textures ?? false,
    policy,
    art: artSha,
    glMode,
    gl: GL_ARGS[glMode],
    browser: '/bin/chrome',
  }
  return {
    name,
    loader,
    artifact: {
      path: '/fake/' + name + '.sb3',
      sha256: archiveSha,
      zonesReceiptSha256: zonesReceipt,
      artSha256: artSha,
      owners: new Map([['Hydrocity Terrain low', 'hydrocity']]),
    },
    key,
  }
}

function makeRunSpec(out: string, tapes: TapeRecord[], options: {
  aLoader?: Loader
  bLoader?: Loader
  glMode?: GlMode
  refresh?: number
  textures?: boolean
  withhold?: boolean
  deadlineMs?: number | null
  zonesReceipt?: string
  policy?: string
} = {}): RunSpec {
  const archiveSha = shaBytes('shared-archive')
  return {
    out,
    glMode: options.glMode ?? 'gl-egl',
    refresh: options.refresh ?? 240,
    textures: options.textures ?? false,
    withhold: options.withhold ?? false,
    deadlineMs: options.deadlineMs ?? null,
    a: makeSideSpec('a', options.aLoader ?? 'stock', {...options, archiveSha}),
    b: makeSideSpec('b', options.bLoader ?? 'web', {...options, archiveSha}),
    tapes,
    policy: GROUP_PLAN_POLICY,
  }
}

async function withTempDir<T>(fn: (dir: string) => Promise<T>): Promise<T> {
  const dir = await mkdtemp(join(tmpdir(), 'msis3-wp-test-'))
  try { return await fn(dir) } finally { await rm(dir, {recursive: true, force: true}) }
}

test('browserLaunchOptions binds headless launch to the exact measured executablePath', () => {
  const opts = browserLaunchOptions('gl-egl', '/opt/chromium/chrome')
  assert.equal(opts.headless, true)
  assert.equal(opts.executablePath, '/opt/chromium/chrome')
  assert.deepEqual(opts.args, [...GL_ARGS['gl-egl'], '--enable-precise-memory-info'])

  const swOpts = browserLaunchOptions('swiftshader', '/opt/chromium/chrome')
  assert.equal(swOpts.executablePath, '/opt/chromium/chrome')
  assert.deepEqual(swOpts.args, [...GL_ARGS.swiftshader, '--enable-precise-memory-info'])

  assert.throws(() => browserLaunchOptions('gl-egl', ''), /executablePath/)
  assert.throws(() => browserLaunchOptions('gl-egl', '   '), /executablePath/)
})

test('planTapeGroups creates deterministic duration-aware order-preserving groups & accounts for late B', () => {
  const tapes = [
    makeTape('multi/long-1', 4255),
    makeTape('multi/long-2', 4266),
    makeTape('icecap/short-1', 180),
    makeTape('icecap/short-2', 190),
    makeTape('icecap/short-3', 175),
    makeTape('icecap/short-4', 200),
    makeTape('icecap/short-5', 210),
    makeTape('icecap/short-6', 160),
    makeTape('icecap/short-7', 170),
    makeTape('multi/huge', 6608),
  ]
  const webA = planTapeGroups(tapes, {aLoader: 'stock', bLoader: 'web', textures: false})
  const webB = planTapeGroups(tapes, {aLoader: 'stock', bLoader: 'web', textures: false})
  assert.deepEqual(webA, webB)
  assert.deepEqual(webA.flatMap(g => g.tapes.map(t => t.id)), tapes.map(t => t.id))
  assert.deepEqual(webA[0].tapes.map(t => t.id), ['multi/long-1'])
  assert.deepEqual(webA[1].tapes.map(t => t.id), ['multi/long-2'])
  assert.equal(webA[2].tapes.length, 7)
  assert.deepEqual(webA[3].tapes.map(t => t.id), ['multi/huge'])

  const lateGroups = planTapeGroups(tapes, {aLoader: 'stock', bLoader: 'late', textures: false})
  assert.deepEqual(lateGroups.flatMap(g => g.tapes.map(t => t.id)), tapes.map(t => t.id))
  assert.ok(lateGroups.every(g => g.tapes.length <= GROUP_PLAN_POLICY.maxTapesPerLateGroup))
  assert.ok(lateGroups.length > webA.length)
})

test('parseDeadlineMs validates epoch ms strictly & runtimeIdentityProblems enforces gl mode', () => {
  assert.equal(parseDeadlineMs(undefined), null)
  assert.equal(parseDeadlineMs(''), null)
  assert.equal(parseDeadlineMs('1800000000000'), 1800000000000)
  assert.throws(() => parseDeadlineMs('not-a-number'))
  assert.throws(() => parseDeadlineMs('-100'))
  assert.throws(() => parseDeadlineMs('1234.5'))

  assert.deepEqual(runtimeIdentityProblems(RUNTIME_GPU, 'gl-egl'), [])
  const swFallback = buildRuntimeIdentity('136.0.7103.25', '/bin/chrome', 'gl-egl', GL_SWIFTSHADER, [640, 360])
  assert.ok(runtimeIdentityProblems(swFallback, 'gl-egl').some(msg => msg.includes('software')))
  const swValid = buildRuntimeIdentity('136.0.7103.25', '/bin/chrome', 'swiftshader', GL_SWIFTSHADER, [640, 360])
  assert.deepEqual(runtimeIdentityProblems(swValid, 'swiftshader'), [])
  const gpuOnSw = buildRuntimeIdentity('136.0.7103.25', '/bin/chrome', 'swiftshader', GL_GPU, [640, 360])
  assert.ok(runtimeIdentityProblems(gpuOnSw, 'swiftshader').length > 0)
})

test('validateTraceIntegrity & judge reject matching sparse/truncated rows & samples while allowing multi-tick frames', () => {
  const tape = makeTape('hydrocity/dense', 42)
  const owners = new Map([['Hydrocity Terrain low', 'hydrocity']])

  // dense 240 hz trace passes
  const good240 = makeTrace(tape, {stepsPerRow: 4, ticksPerRow: 1})
  assert.deepEqual(validateTraceIntegrity(good240, tape, 'a', {refresh: 240}), [])
  const okVerdict = judge(good240, good240, tape, owners, {refresh: 240})
  assert.deepEqual(okVerdict.faults, [])

  // matching sparse rows on BOTH sides (skipping ticks 2..41) must fault & fail semantic pass
  const sparse: Trace = {
    ...good240,
    rows: [good240.rows[0], good240.rows[good240.rows.length - 1]],
  }
  const sparseVerdict = judge(sparse, sparse, tape, owners, {refresh: 240})
  assert.ok(sparseVerdict.faults.some(msg => msg.includes('skipped ticks')))
  const sparsePass = validateSemanticPass({
    expectedTapeIds: [tape.id],
    outcome: {verdicts: [sparseVerdict], inventory: [], costumes: 1, withheld: null},
    withhold: false,
    requireZoneCostumes: true,
  })
  assert.equal(sparsePass.ok, false)
  assert.equal(sparsePass.exitCode, 2)

  // matching truncated rows (last row stops at tick 20 even if end.ticks claims 42) must fault
  const truncated: Trace = {
    ...good240,
    rows: good240.rows.slice(0, 20),
    end: {...good240.end, ticks: 42, steps: 42 * 4},
  }
  const truncVerdict = judge(truncated, truncated, tape, owners, {refresh: 240})
  assert.ok(truncVerdict.faults.some(msg => msg.includes('differs from last row')))

  // matching sparse/truncated periodic canvas samples on BOTH sides must fault
  const droppedCanvases: Trace = {
    ...good240,
    canvases: [good240.canvases[0], good240.canvases[good240.canvases.length - 1]],
    end: {...good240.end, samples: 2},
  }
  const droppedVerdict = judge(droppedCanvases, droppedCanvases, tape, owners, {refresh: 240})
  assert.ok(droppedVerdict.faults.some(msg => msg.includes('missing') && msg.includes('periodic canvas samples')))

  // missing watched-transition window canvas samples must fault
  const handoffTape = makeTape('multi/aiz2-to-hcz1', 60)
  const fullHandoff = makeTrace(handoffTape, {stepsPerRow: 2, ticksPerRow: 1, handoffAtTick: {tick: 20, zone: 2}})
  assert.deepEqual(validateTraceIntegrity(fullHandoff, handoffTape, 'a', {refresh: 240}), [])
  const missingWatchCanvases = fullHandoff.canvases.filter(line => JSON.parse(line)[0] !== 45)
  const droppedWatch: Trace = {
    ...fullHandoff,
    canvases: missingWatchCanvases,
    end: {...fullHandoff.end, samples: missingWatchCanvases.length},
  }
  const watchFaults = validateTraceIntegrity(droppedWatch, handoffTape, 'a', {refresh: 240})
  assert.ok(watchFaults.some(msg => msg.includes('watched-transition canvas samples')))

  // multi-tick stepper frames: 30 hz allows 2 ticks/step, 240 hz rejects 2 ticks/step, 15 hz rejects 5 ticks/step
  assert.equal(maxTicksPerStep(240), 1)
  assert.equal(maxTicksPerStep(60), 1)
  assert.equal(maxTicksPerStep(30), 2)
  assert.equal(maxTicksPerStep(15), 4)
  assert.equal(maxTicksPerStep(10), 4)

  const multiTick30 = makeTrace(tape, {stepsPerRow: 1, ticksPerRow: 2})
  assert.deepEqual(validateTraceIntegrity(multiTick30, tape, 'a', {refresh: 30}), [])
  assert.ok(validateTraceIntegrity(multiTick30, tape, 'a', {refresh: 240}).some(msg => msg.includes('skipped ticks')))

  const overCap = makeTrace(tape, {stepsPerRow: 1, ticksPerRow: 5})
  assert.ok(validateTraceIntegrity(overCap, tape, 'a', {refresh: 15}).some(msg => msg.includes('skipped ticks')))
})

test('resumed dual-side checkpoints respect MSIS3_DEADLINE_MS, open one fresh late B per cold tape & write aggregate remaining', async () => {
  await withTempDir(async out => {
    const tapes = [makeTape('hydrocity/t1', 28), makeTape('hydrocity/t2', 35), makeTape('hydrocity/t3', 42)]
    let clock = 1000
    const opens: Array<{side: 'a' | 'b', closed: boolean, played: string[]}> = []

    const makeDriver = (): ParityDriver => ({
      now: () => clock,
      reserves: ZERO_RESERVES,
      log: () => {},
      encodePng: encodeSynthPng,
      decodePng: decodeSynthPng,
      async openSide(side: SideSpec): Promise<ParityPage> {
        const record = {side: side.name, closed: false, played: [] as string[]}
        opens.push(record)
        const loaded: LoadReport = {loadMs: 50, heapPeak: 100, heapAfter: 80, targets: ['Hydrocity Terrain low'], canvas: CANVAS_SIZE, gl: GL_GPU}
        return {
          loaded,
          runtime: RUNTIME_GPU,
          async inventory(textures) { clock += 10; return makeInventory(textures) },
          async withhold() { return 100 },
          async playTape(tape) {
            record.played.push(tape.id)
            clock += 100
            return {trace: makeTrace(tape, {loader: side.loader}), mismatch: null}
          },
          async close() { record.closed = true },
        }
      },
    })

    // run 1: deadline stops mid-side A after t1 & t2
    const run1 = makeRunSpec(out, tapes, {aLoader: 'stock', bLoader: 'late', deadlineMs: clock + 215})
    const res1 = await executeResumedRun(run1, makeDriver())
    assert.equal(res1.exitCode, DEADLINE_EXIT_CODE)
    assert.equal(res1.report.status, 'incomplete')
    assert.equal(res1.report.stoppedReason, 'deadline')
    assert.deepEqual(res1.report.remaining, ['hydrocity/t1', 'hydrocity/t2', 'hydrocity/t3'])
    assert.deepEqual(res1.report.groups[0].sideA.completedTapes, ['hydrocity/t1', 'hydrocity/t2'])
    assert.deepEqual(res1.report.groups[0].sideA.remainingTapes, ['hydrocity/t3'])
    assert.ok(opens.every(entry => entry.closed))

    // run 2: finishes side A (only t3!), then runs 1 fresh late B cold tape (t1 + inv) & stops before t2 launch
    const run2 = makeRunSpec(out, tapes, {aLoader: 'stock', bLoader: 'late', deadlineMs: clock + 218})
    const res2 = await executeResumedRun(run2, makeDriver())
    assert.equal(res2.exitCode, DEADLINE_EXIT_CODE)
    assert.equal(res2.report.groups[0].sideA.complete, true)
    assert.deepEqual(res2.report.groups[0].sideB.completedTapes, ['hydrocity/t1'])
    assert.deepEqual(res2.report.groups[0].sideB.remainingTapes, ['hydrocity/t2', 'hydrocity/t3'])
    assert.ok(opens.every(entry => entry.closed))

    // run 3: finishes remaining late B cold tapes (t2, t3) with one fresh browser each & passes
    const run3 = makeRunSpec(out, tapes, {aLoader: 'stock', bLoader: 'late', deadlineMs: clock + 5000})
    const res3 = await executeResumedRun(run3, makeDriver())
    assert.equal(res3.exitCode, 0)
    assert.equal(res3.report.status, 'passed')
    assert.deepEqual(res3.report.remaining, [])
    assert.deepEqual(res3.report.completedTapes, ['hydrocity/t1', 'hydrocity/t2', 'hydrocity/t3'])
    assert.equal(res3.report.groups[0].sideB.coldSessions, 3)

    const bOpens = opens.filter(entry => entry.side === 'b')
    assert.equal(bOpens.length, 3)
    assert.deepEqual(bOpens.map(entry => entry.played), [['hydrocity/t1'], ['hydrocity/t2'], ['hydrocity/t3']])
    assert.ok(opens.every(entry => entry.closed))

    // run 4: already verified on disk -> 0 browser launches even with expired deadline!
    const opensBefore = opens.length
    const run4 = makeRunSpec(out, tapes, {aLoader: 'stock', bLoader: 'late', deadlineMs: 1})
    const res4 = await executeResumedRun(run4, makeDriver())
    assert.equal(res4.exitCode, 0)
    assert.equal(opens.length, opensBefore)
    assert.equal(res4.report.groups[0].reused, true)
  })
})

test('revalidation refuses modified traces, forged receipts, changed zones receipts & changed renderer/policy', async () => {
  await withTempDir(async out => {
    const tapes = [makeTape('hydrocity/t1', 28)]
    const run = makeRunSpec(out, tapes)
    const driver: ParityDriver = {
      log: () => {},
      encodePng: encodeSynthPng,
      decodePng: decodeSynthPng,
      async openSide(): Promise<ParityPage> {
        return {
          loaded: {loadMs: 10, heapPeak: 10, heapAfter: 10, targets: ['Hydrocity Terrain low'], canvas: CANVAS_SIZE, gl: GL_GPU},
          runtime: RUNTIME_GPU,
          inventory: async textures => makeInventory(textures),
          withhold: async () => 100,
          playTape: async tape => ({trace: makeTrace(tape), mismatch: null}),
          close: async () => {},
        }
      },
    }
    const initial = await executeResumedRun(run, driver)
    assert.equal(initial.exitCode, 0)
    const groupId = initial.report.groups[0].id
    const groupDir = join(out, 'groups', groupId)

    const alteredZonesRun = makeRunSpec(out, tapes, {zonesReceipt: shaBytes('other-zones-receipt')})
    assert.notEqual(groupCheckpointId(alteredZonesRun.a.key, alteredZonesRun.b.key, tapes), groupId)
    await assert.rejects(
      () => revalidateGroupCheckpoint({groupDir, groupId, run: alteredZonesRun, tapes, expectedRuntime: null}),
      /changed zonesReceipt/,
    )

    const otherRuntime = buildRuntimeIdentity('137.0.0.0', '/bin/chrome', 'gl-egl', GL_GPU, CANVAS_SIZE)
    await assert.rejects(
      () => revalidateGroupCheckpoint({groupDir, groupId, run, tapes, expectedRuntime: otherRuntime}),
      /runtime changed/,
    )

    const bTracePath = join(groupDir, 'b', fileOf(tapes[0].id) + '.json.gz')
    const origBytes = await readFile(bTracePath)
    await writeFile(bTracePath, packGzip(makeTrace(tapes[0], {xValue: 999})))
    await assert.rejects(() => executeResumedRun(run, driver), /Refusing modified evidence/)

    const forgedTraceBytes = packGzip(makeTrace(tapes[0], {xValue: 999}))
    await writeFile(bTracePath, forgedTraceBytes)
    const bSidePath = join(groupDir, 'b', 'side.json')
    const bSide = JSON.parse(await readFile(bSidePath, 'utf8'))
    bSide.files[fileOf(tapes[0].id) + '.json.gz'] = shaBytes(forgedTraceBytes)
    await writeFile(bSidePath, JSON.stringify(bSide, null, 2) + '\n')
    const receiptPath = join(groupDir, 'verified.json')
    const receipt = JSON.parse(await readFile(receiptPath, 'utf8'))
    receipt.files['b/' + fileOf(tapes[0].id) + '.json.gz'] = shaBytes(forgedTraceBytes)
    receipt.files['b/side.json'] = shaBytes(await readFile(bSidePath))
    await writeFile(receiptPath, JSON.stringify(receipt, null, 2) + '\n')
    await assert.rejects(() => executeResumedRun(run, driver), /fails semantic pass/)

    await writeFile(bTracePath, origBytes)
  })
})

test('records ALL unexpected state deltas without truncation & paired frames at first canvas mismatch w/ verified RGBA hashes', async () => {
  await withTempDir(async out => {
    const tape = makeTape('hydrocity/diff', 28)
    const mismatchStep = 28 * 4
    const pixelsA = makePixels(mismatchStep, [255, 0, 0, 255])
    const pixelsB = makePixels(mismatchStep, [0, 0, 255, 255])
    const hashA = rgbaHash(pixelsA)
    const hashB = rgbaHash(pixelsB)
    const manyVarsA: Record<string, number> = {}
    const manyVarsB: Record<string, number> = {}
    for (let i = 0; i < 25; i++) {
      manyVarsA['v_' + i] = i
      manyVarsB['v_' + i] = i + 100
    }
    const traceA = makeTrace(tape, {
      rowOverrides: {
        1: {v: {x: 0.5, ...manyVarsA}, l: {stage_list: 'aaaa:1'}, q: {'Hydrocity Terrain low': 10}, r: 11, p: 22},
        28: {v: {x: 1, late_var: 1}, r: 33, p: 44},
      },
      lastCanvasHash: hashA,
      storage: '{"slot":1}',
    })
    const traceB = makeTrace(tape, {
      rowOverrides: {
        1: {v: {x: 0.5, ...manyVarsB}, l: {stage_list: 'bbbb:1'}, q: {'Hydrocity Terrain low': 20}, r: 11, p: 99},
        28: {v: {x: 2, late_var: 2}, r: 33, p: 44},
      },
      lastCanvasHash: hashB,
      storage: '{"slot":2}',
    })

    const run = makeRunSpec(out, [tape])
    const driver: ParityDriver = {
      log: () => {},
      encodePng: encodeSynthPng,
      decodePng: decodeSynthPng,
      async openSide(side): Promise<ParityPage> {
        return {
          loaded: {loadMs: 10, heapPeak: 10, heapAfter: 10, targets: ['Hydrocity Terrain low'], canvas: CANVAS_SIZE, gl: GL_GPU},
          runtime: RUNTIME_GPU,
          inventory: async textures => makeInventory(textures),
          withhold: async () => 100,
          async playTape(_tape, opts) {
            if (side.name === 'a') return {trace: traceA, mismatch: opts.keep === mismatchStep ? pixelsA : null}
            return {trace: traceB, mismatch: pixelsB}
          },
          close: async () => {},
        }
      },
    }

    const {exitCode, report} = await executeSingleRun(run, driver)
    assert.equal(exitCode, 1)
    assert.equal(report.status, 'failed')
    const verdict = report.tapes[0]
    assert.equal(verdict.stateDeltas.rows.length, 2)
    assert.equal(verdict.stateDeltas.rows[0].vars.length, 25)
    assert.equal(verdict.stateDeltas.rows[0].lists.length, 1)
    assert.equal(verdict.stateDeltas.rows[0].looks.length, 1)
    assert.deepEqual(verdict.stateDeltas.rows[1].vars.map(d => d.name), ['late_var', 'x'])
    assert.deepEqual(verdict.stateDeltas.end, [{name: 'storage', a: '{"slot":1}', b: '{"slot":2}'}])
    assert.equal(verdict.stateDeltas.expects.b.length, 1)

    assert.ok(verdict.canvas)
    assert.equal(verdict.canvas.step, mismatchStep)
    assert.equal(verdict.canvas.differing, 4)
    assert.equal(verdict.canvas.totalPixels, 4)
    assert.ok(verdict.canvas.paired)
    assert.equal(verdict.canvas.paired.tape, tape.id)
    assert.equal(verdict.canvas.paired.tapeSha256, tape.sha256)
    assert.equal(verdict.canvas.paired.a.archiveSha256, run.a.artifact.sha256)
    assert.equal(verdict.canvas.paired.a.zonesReceiptSha256, run.a.artifact.zonesReceiptSha256)
    assert.equal(verdict.canvas.paired.a.pngFile, 'hydrocity-diff-a.png')
    assert.equal(verdict.canvas.paired.b.pngFile, 'hydrocity-diff-b.png')
    assert.equal(verdict.canvas.paired.a.pngSha256, shaBytes(await readFile(join(out, 'hydrocity-diff-a.png'))))
    assert.equal(verdict.canvas.paired.b.pngSha256, shaBytes(await readFile(join(out, 'hydrocity-diff-b.png'))))
    assert.deepEqual(verdict.canvas.paired.a.runtime, RUNTIME_GPU)
    assert.deepEqual(verdict.canvas.paired.b.runtime, RUNTIME_GPU)
  })
})

test('mismatch PNG is written & verified before B trace commit, & stale or missing -b.png is rejected & recaptured on resume', async () => {
  await withTempDir(async out => {
    const tape = makeTape('hydrocity/png-order', 28)
    const mismatchStep = 28 * 4
    const pixelsA = makePixels(mismatchStep, [255, 0, 0, 255])
    const pixelsB = makePixels(mismatchStep, [0, 255, 0, 255])
    const wrongPixels = makePixels(mismatchStep, [12, 34, 56, 255])
    const wrongDimPixels = makePixels(mismatchStep, [0, 255, 0, 255], 4, 2)
    const hashA = rgbaHash(pixelsA)
    const hashB = rgbaHash(pixelsB)

    // verifyMismatchPixels rejects mismatched dimensions & mismatched RGBA hash
    assert.doesNotThrow(() => verifyMismatchPixels(pixelsB, CANVAS_SIZE, hashB, 'ok'))
    assert.throws(() => verifyMismatchPixels(wrongDimPixels, CANVAS_SIZE, hashB, 'dims'), /dimensions/)
    assert.throws(() => verifyMismatchPixels(wrongPixels, CANVAS_SIZE, hashB, 'hash'), /RGBA hash/)

    const traceA = makeTrace(tape, {lastCanvasHash: hashA})
    const traceB = makeTrace(tape, {lastCanvasHash: hashB})
    const run = makeRunSpec(out, [tape])
    const groupId = groupCheckpointId(run.a.key, run.b.key, [tape])
    const groupDir = join(out, 'groups', groupId)
    const bPngPath = join(groupDir, fileOf(tape.id) + '-b.png')
    const bSidePath = join(groupDir, 'b', 'side.json')

    // 1. if PNG encoding/verification fails during side B, B trace must NOT be committed on disk
    const badDriver: ParityDriver = {
      log: () => {},
      encodePng: encodeSynthPng,
      decodePng: decodeSynthPng,
      async openSide(side): Promise<ParityPage> {
        return {
          loaded: {loadMs: 10, heapPeak: 10, heapAfter: 10, targets: ['Hydrocity Terrain low'], canvas: CANVAS_SIZE, gl: GL_GPU},
          runtime: RUNTIME_GPU,
          inventory: async textures => makeInventory(textures),
          withhold: async () => 100,
          async playTape() {
            if (side.name === 'a') return {trace: traceA, mismatch: null}
            return {trace: traceB, mismatch: wrongPixels}
          },
          close: async () => {},
        }
      },
    }
    await assert.rejects(() => executeResumedRun(run, badDriver), /RGBA hash/)
    const bSideAfterFail = JSON.parse(await readFile(bSidePath, 'utf8'))
    assert.equal(Object.hasOwn(bSideAfterFail.tapes, tape.id), false)

    // 2. complete a normal mismatching resumed run so side B trace & -b.png are committed
    let bRecaptures = 0
    const goodDriver: ParityDriver = {
      log: () => {},
      encodePng: encodeSynthPng,
      decodePng: decodeSynthPng,
      async openSide(side): Promise<ParityPage> {
        return {
          loaded: {loadMs: 10, heapPeak: 10, heapAfter: 10, targets: ['Hydrocity Terrain low'], canvas: CANVAS_SIZE, gl: GL_GPU},
          runtime: RUNTIME_GPU,
          inventory: async textures => makeInventory(textures),
          withhold: async () => 100,
          async playTape(_tape, opts) {
            if (side.name === 'a') return {trace: traceA, mismatch: opts.keep === mismatchStep ? pixelsA : null}
            if (opts.keep === mismatchStep) bRecaptures++
            return {trace: traceB, mismatch: pixelsB}
          },
          close: async () => {},
        }
      },
    }
    const first = await executeResumedRun(run, goodDriver)
    assert.equal(first.exitCode, 1)
    assert.equal(bRecaptures, 0)
    const validPngBytes = await readFile(bPngPath)

    // 3. corrupt/stale -b.png with wrong pixels on disk -> resume must reject stale file & recapture fresh matching -b.png
    await writeFile(bPngPath, encodeSynthPng(wrongPixels))
    const staleResumed = await executeResumedRun(run, goodDriver)
    assert.equal(staleResumed.exitCode, 1)
    assert.equal(bRecaptures, 1)
    assert.deepEqual(await readFile(bPngPath), validPngBytes)
    assert.equal(staleResumed.report.tapes[0].canvas?.paired?.b.pngSha256, shaBytes(validPngBytes))
    assert.equal(staleResumed.report.tapes[0].canvas?.differing, 4)

    // 4. missing -b.png after committed B trace -> resume must recapture fresh matching -b.png
    await rm(bPngPath, {force: true})
    const missingResumed = await executeResumedRun(run, goodDriver)
    assert.equal(missingResumed.exitCode, 1)
    assert.equal(bRecaptures, 2)
    assert.deepEqual(await readFile(bPngPath), validPngBytes)
    assert.equal(missingResumed.report.tapes[0].canvas?.paired?.b.pngSha256, shaBytes(validPngBytes))
  })
})

test('createLatePacer blocks web/pace.ts timer preloading, forces real unready->ready waits & findVisibleBlankSkin catches blank drawables', async () => {
  const page = globalThis as any
  const prevWindow = page.window
  const prevChannel = globalThis.MessageChannel
  const channels: MessageChannel[] = []
  page.window = page
  globalThis.MessageChannel = class extends prevChannel {
    constructor() { super(); channels.push(this) }
  }
  try {
    const filledByZone: number[] = []
    let pacer: ReturnType<typeof createLatePacer> | null = null
    const art = createZoneArt(() => pacer?.onChanged())
    pacer = createLatePacer(art, [1, 2, 3])
    const blanks = [0, 1, 2, 3].map(zone => Array.from({length: 3}, () => ({
      fill() { filledByZone.push(zone) },
    })))
    await art.begin(blanks)

    // call frame(0) & wait past web/pace.ts HIDDEN_MS (500 ms): ZERO zone costumes may preload
    art.pace.frame(0)
    await wait(600)
    assert.deepEqual(filledByZone, [0, 0, 0])
    assert.deepEqual(pacer.unreadyZones([1, 2, 3]), [1, 2, 3])
    assert.equal(art.ready(1), false)
    assert.equal(art.ready(2), false)
    assert.equal(art.ready(3), false)

    // cold entry to zone 2 transitions 2 unready->ready while zones 1 & 3 stay strictly unready
    await pacer.loadZone(2)
    await wait(60)
    assert.equal(art.ready(2), true)
    assert.deepEqual(pacer.unreadyZones([1, 2, 3]), [1, 3])
    assert.deepEqual(filledByZone, [0, 0, 0, 2, 2, 2])

    // cold handoff to zone 3 transitions 3 unready->ready while zone 1 stays unready
    await pacer.loadZone(3)
    await wait(60)
    assert.equal(art.ready(3), true)
    assert.deepEqual(pacer.unreadyZones([1, 2, 3]), [1])
    assert.deepEqual(filledByZone, [0, 0, 0, 2, 2, 2, 3, 3, 3])

    // inventory loadAll completes the remaining zones
    await pacer.loadAll([1, 2, 3])
    assert.deepEqual(pacer.unreadyZones([1, 2, 3]), [])
  } finally {
    for (const ch of channels) ch.port1.close()
    globalThis.MessageChannel = prevChannel
    if (prevWindow === undefined) delete page.window
    else page.window = prevWindow
  }

  // visible blank-skin inspection catches both costume.skinId and stale renderer drawable skinId, ignoring hidden targets
  const blankSkin = 7
  const makeTarget = (name: string, visible: boolean, isOriginal: boolean, costumeSkin: number, drawableID: number) => ({
    visible,
    isOriginal,
    currentCostume: 0,
    drawableID,
    getName: () => name,
    getCostumes: () => [{name: 'tile-0', skinId: costumeSkin}],
  })
  const renderer = {_allDrawables: {1: {skin: {id: 7}}, 2: {skin: {id: 9}}, 3: {skin: {id: 7}}}}
  assert.equal(findVisibleBlankSkin({targets: [makeTarget('HiddenZone', false, true, 7, 1)]}, renderer, blankSkin), null)
  assert.equal(findVisibleBlankSkin({targets: [makeTarget('ReadySprite', true, true, 9, 2)]}, renderer, blankSkin), null)
  const costumeHit = findVisibleBlankSkin({targets: [makeTarget('Terrain', true, true, 7, 2)]}, renderer, blankSkin)
  assert.equal(costumeHit?.sprite, 'Terrain')
  assert.equal(costumeHit?.clone, false)
  const drawableHit = findVisibleBlankSkin({targets: [makeTarget('Badnik', true, false, 9, 3)]}, renderer, blankSkin)
  assert.equal(drawableHit?.sprite, 'Badnik')
  assert.equal(drawableHit?.clone, true)
  assert.equal(drawableHit?.drawableSkinId, 7)

  // late-loader trace validation accepts real cold entry+handoff & rejects preloaded or missing waits
  const handoffTape = makeTape('multi/aiz2-fall-into-hcz1', 42)
  const coldTrace = makeTrace(handoffTape, {loader: 'late', initialZone: 1, handoffAtTick: {tick: 21, zone: 2}})
  assert.deepEqual(validateTraceIntegrity(coldTrace, handoffTape, 'b', {refresh: 240, loader: 'late'}), [])

  const preloadedHandoff: Trace = {
    ...coldTrace,
    end: {
      ...coldTrace.end,
      late: {
        ...coldTrace.end.late!,
        waits: coldTrace.end.late!.waits.map(w => w.kind === 'handoff' ? {...w, wasReady: true} : w),
      },
    },
  }
  const preloadedFaults = validateTraceIntegrity(preloadedHandoff, handoffTape, 'b', {refresh: 240, loader: 'late'})
  assert.ok(preloadedFaults.some(msg => msg.includes('already ready')))

  const leakedUpcoming: Trace = {
    ...coldTrace,
    end: {
      ...coldTrace.end,
      late: {
        ...coldTrace.end.late!,
        waits: coldTrace.end.late!.waits.map(w => w.kind === 'entry' ? {...w, unreadyZonesAfter: [3, 4, 5, 6, 7]} : w),
      },
    },
  }
  const leakedFaults = validateTraceIntegrity(leakedUpcoming, handoffTape, 'b', {refresh: 240, loader: 'late'})
  assert.ok(leakedFaults.some(msg => msg.includes('preloaded upcoming handoff zone 2')))

  const uncheckedVisible: Trace = {
    ...coldTrace,
    end: {...coldTrace.end, late: {...coldTrace.end.late!, visibleBlankChecks: 0}},
  }
  assert.ok(validateTraceIntegrity(uncheckedVisible, handoffTape, 'b', {refresh: 240, loader: 'late'}).some(msg => msg.includes('visibleBlankChecks')))
})

test('withheld negative control stays fresh, passes only when canvas alone differs & enforces zone costumes on normal runs', async () => {
  await withTempDir(async out => {
    const tape = makeTape('hydrocity/ctrl', 28)
    const mismatchStep = 28 * 4
    const run = makeRunSpec(out, [tape], {withhold: true})
    const pixelsA = makePixels(mismatchStep, [255, 255, 0, 255])
    const pixelsB = makePixels(mismatchStep, [0, 0, 0, 0])
    const hashA = rgbaHash(pixelsA)
    const hashB = rgbaHash(pixelsB)
    const driver: ParityDriver = {
      log: () => {},
      encodePng: encodeSynthPng,
      decodePng: decodeSynthPng,
      async openSide(side): Promise<ParityPage> {
        let blanked = false
        return {
          loaded: {loadMs: 10, heapPeak: 10, heapAfter: 10, targets: ['Hydrocity Terrain low'], canvas: CANVAS_SIZE, gl: GL_GPU},
          runtime: RUNTIME_GPU,
          inventory: async textures => makeInventory(textures),
          async withhold() { blanked = true; return 512 },
          async playTape(_tape, opts) {
            if (side.name === 'a') return {trace: makeTrace(tape, {lastCanvasHash: hashA}), mismatch: opts.keep === mismatchStep ? pixelsA : null}
            return {trace: makeTrace(tape, {lastCanvasHash: blanked ? hashB : hashA}), mismatch: blanked ? pixelsB : null}
          },
          close: async () => {},
        }
      },
    }
    await assert.rejects(() => executeSingleRun(run, driver, join(out, 'a')), /fresh run/)
    await assert.rejects(() => executeResumedRun(run, driver), /cannot be combined/)

    const res = await executeSingleRun(run, driver)
    assert.equal(res.exitCode, 0)
    assert.equal(res.report.controlProblem, null)
    assert.equal(res.report.tapes[0].canvas?.differing, 4)

    const noZoneTrace = makeTrace(tape, {zoneSprite: false})
    const noZoneVerdict = judge(noZoneTrace, noZoneTrace, tape, run.a.artifact.owners, {refresh: 240})
    const sem = validateSemanticPass({
      expectedTapeIds: [tape.id],
      outcome: {verdicts: [noZoneVerdict], inventory: [], costumes: 1, withheld: null},
      withhold: false,
      requireZoneCostumes: true,
    })
    assert.equal(sem.ok, false)
    assert.equal(sem.exitCode, 2)
    assert.ok(sem.problems[0].includes('zone'))

    const negZero = makeTrace(tape, {rowOverrides: {1: {v: {x: -0}}}})
    const posZero = makeTrace(tape, {rowOverrides: {1: {v: {x: 0}}}})
    const diff = compareRowsDetailed(negZero, posZero)
    assert.equal(diff.rows.length, 1)
    assert.ok(Object.is(diff.rows[0].vars[0].a, -0))
    assert.ok(Object.is(diff.rows[0].vars[0].b, 0))
  })
})

test('multi-group resume aggregates completed & remaining tapes, and --reuse-a enforces exact runtime & evidence', async () => {
  await withTempDir(async out => {
    const t1 = makeTape('multi/long-a', 4500)
    const t2 = makeTape('multi/long-b', 4500)
    let clock = 1000
    const openedSides: string[] = []
    const driver = (runtime: RuntimeIdentity): ParityDriver => ({
      now: () => clock,
      reserves: ZERO_RESERVES,
      log: () => {},
      encodePng: encodeSynthPng,
      decodePng: decodeSynthPng,
      async openSide(side): Promise<ParityPage> {
        openedSides.push(side.name)
        return {
          loaded: {loadMs: 10, heapPeak: 10, heapAfter: 10, targets: ['Hydrocity Terrain low'], canvas: CANVAS_SIZE, gl: GL_GPU},
          runtime,
          inventory: async textures => { clock += 10; return makeInventory(textures) },
          withhold: async () => 100,
          playTape: async tape => { clock += 50; return {trace: makeTrace(tape), mismatch: null} },
          close: async () => {},
        }
      },
    })

    const r1 = await executeResumedRun(makeRunSpec(out, [t1, t2], {deadlineMs: clock + 125}), driver(RUNTIME_GPU))
    assert.equal(r1.exitCode, DEADLINE_EXIT_CODE)
    assert.equal(r1.report.groups.length, 2)
    assert.equal(r1.report.groups[0].status, 'verified')
    assert.equal(r1.report.groups[1].status, 'incomplete')
    assert.deepEqual(r1.report.completedTapes, ['multi/long-a'])
    assert.deepEqual(r1.report.remaining, ['multi/long-b'])

    const otherRuntime = buildRuntimeIdentity('136.0.7103.99', '/bin/chrome', 'gl-egl', GL_GPU, CANVAS_SIZE)
    await assert.rejects(
      () => executeResumedRun(makeRunSpec(out, [t1, t2], {deadlineMs: clock + 5000}), driver(otherRuntime)),
      /runtime mismatch/,
    )

    const before = openedSides.length
    const r3 = await executeResumedRun(makeRunSpec(out, [t1, t2], {deadlineMs: clock + 5000}), driver(RUNTIME_GPU))
    assert.equal(r3.exitCode, 0)
    assert.equal(r3.report.status, 'passed')
    assert.equal(r3.report.groups[0].reused, true)
    assert.equal(r3.report.groups[1].reused, false)
    assert.deepEqual(r3.report.remaining, [])
    assert.deepEqual(openedSides.slice(before), ['a', 'b'])

    const reuseOut = join(out, 'single-reuse')
    const sideADir = join(out, r3.report.groups[0].dir, 'a')
    const reuseRes = await executeSingleRun(makeRunSpec(reuseOut, [t1]), driver(RUNTIME_GPU), sideADir)
    assert.equal(reuseRes.exitCode, 0)
    await assert.rejects(
      () => executeSingleRun(makeRunSpec(join(out, 'single-reuse-bad'), [t1]), driver(otherRuntime), sideADir),
      /runtime mismatch/,
    )
  })
})
