// tools/replay/web-parity-checkpoint.ts
// atomic dual-side checkpointing, full evidence revalidation, mismatch frame archiving & aggregate reporting

import {createHash, randomBytes} from 'node:crypto'
import {mkdir, open, readFile, rename, rm} from 'node:fs/promises'
import {basename, dirname, join, relative} from 'node:path'
import {gunzipSync, gzipSync} from 'node:zlib'
import {exactJson} from './observe-core.mjs'
import type {Drawn, LoadReport, Loader, Pixels, PlayOptions} from './web-parity-browser.ts'
import {
  compareInventories, controlProblem, differingPixels, judge, pickTerrain, picturesOf,
  runtimeIdentityProblems, sameRuntimeIdentity, validateInventoryLines, validateSemanticPass,
  validateTraceIntegrity, wantedExpectCount, checkExpects,
  type ArchivedFrameSource, type JudgeOptions, type RuntimeIdentity, type SemanticOutcome, type TapeRecord, type Trace, type Verdict,
} from './web-parity-diff.ts'
import {
  assertBudget, DEADLINE_EXIT_CODE, DeadlineError, DEFAULT_RESERVES, GROUP_PLAN_POLICY,
  planTapeGroups, type DeadlineReserves, type GlMode, type GroupPlanPolicy,
} from './web-parity-plan.ts'

export const CHECKPOINT_SCHEMA_VERSION = 2

export interface SideKey {
  schemaVersion: number
  archive: string
  zonesReceipt: string
  loader: Loader
  page: string
  refresh: number
  textures: boolean
  policy: string
  art: string
  glMode: GlMode
  gl: string[]
  browser: string
}

export interface ArtifactSpec {
  path: string
  sha256: string
  zonesReceiptSha256: string
  artSha256: string
  owners: Map<string, string>
}

export interface SideSpec {
  name: 'a' | 'b'
  loader: Loader
  artifact: ArtifactSpec
  key: SideKey
}

export interface RunSpec {
  out: string
  glMode: GlMode
  refresh: number
  textures: boolean
  withhold: boolean
  deadlineMs: number | null
  a: SideSpec
  b: SideSpec
  tapes: TapeRecord[]
  policy?: GroupPlanPolicy
}

export interface SideCheckpoint {
  schemaVersion: number
  side: 'a' | 'b'
  complete: boolean
  key: SideKey
  runtime: RuntimeIdentity
  loaded: LoadReport
  files: Record<string, string>
  tapes: Record<string, string>
  coldSessions: number
}

export interface VerifiedReceipt {
  schemaVersion: number
  groupId: string
  files: Record<string, string>
}

export interface SavedTrace {
  file: string
  sha256: string
  trace: Trace
}

export interface ValidatedSide {
  checkpoint: SideCheckpoint
  inventory: string[] | null
  inventorySha256: string | null
  traces: Map<string, SavedTrace>
  complete: boolean
  runtime: RuntimeIdentity
}

export interface ParityPage {
  loaded: LoadReport
  runtime: RuntimeIdentity
  inventory: (textures: boolean) => Promise<string[]>
  withhold: (art: string) => Promise<number>
  playTape: (tape: TapeRecord, options: PlayOptions, label: string) => Promise<{trace: Trace, mismatch: Pixels | null}>
  close: () => Promise<void>
}

export interface ParityDriver {
  openSide: (side: SideSpec, deadlineMs: number | null) => Promise<ParityPage>
  encodePng: (pixels: Pixels) => Buffer
  decodePng?: (bytes: Buffer) => Pixels
  now?: () => number
  log?: (line: string) => void
  reserves?: DeadlineReserves
}

export interface SideProgressSummary {
  complete: boolean
  completedTapes: string[]
  remainingTapes: string[]
  inventory: boolean
  coldSessions: number
}

export interface GroupSummary {
  index: number
  id: string
  dir: string
  tapes: string[]
  totalTicks: number
  estimatedMs: number
  status: 'verified' | 'failed' | 'fault' | 'incomplete' | 'pending'
  reused: boolean
  sideA: SideProgressSummary
  sideB: SideProgressSummary
}

export interface AggregateReport {
  schemaVersion: number
  mode: 'single' | 'resume'
  status: 'passed' | 'failed' | 'fault' | 'incomplete'
  stoppedReason: 'deadline' | null
  deadlineMs: number | null
  runtime: RuntimeIdentity | null
  groupingPolicy: GroupPlanPolicy | null
  sides: Array<SideKey & {path: string, runtime: RuntimeIdentity | null}>
  requestedTapes: string[]
  completedTapes: string[]
  remaining: string[]
  progress: {completed: number, remaining: number, total: number, completedGroups: number, totalGroups: number}
  costumes: number | null
  inventory: string[]
  withheld: Drawn | null
  controlProblem: string | null
  tapes: Verdict[]
  groups: GroupSummary[]
}

export interface PolicyDigestInput {
  toolkitIdentity: unknown
  processVersions: unknown
  browserBinarySha256: string
  files: Array<[string, string]>
  designed: unknown
  groupingPolicy?: GroupPlanPolicy
}

const HEX64 = /^[0-9a-f]{64}$/
const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

export const shaBytes = (value: string | Uint8Array): string => createHash('sha256').update(value).digest('hex')
export const rgbaHash = (pixels: Pixels): string => shaBytes(Buffer.from(pixels.data, 'base64')).slice(0, 16)
export const fileOf = (tapeId: string): string => tapeId.replace('/', '-')
export const packGzip = (value: unknown): Buffer => gzipSync(JSON.stringify(value))
export const unpackGzip = async <T = unknown>(path: string): Promise<T> => JSON.parse(gunzipSync(await readFile(path)).toString('utf8'))
const readJson = async <T = any>(path: string): Promise<T> => JSON.parse(await readFile(path, 'utf8'))
const judgeOptions = (run: RunSpec): JudgeOptions => ({
  refresh: run.refresh, aLoader: run.a.loader, bLoader: run.b.loader,
  aArchiveSha256: run.a.artifact.sha256, bArchiveSha256: run.b.artifact.sha256,
})

// verify decoded or live mismatch pixels match the exact runtime canvas size & trace canvas RGBA hash
export function verifyMismatchPixels(
  pixels: Pixels,
  expectedCanvas: [number, number],
  expectedHash: string,
  label: string,
): void {
  if (!Number.isSafeInteger(pixels.width) || pixels.width <= 0 ||
      !Number.isSafeInteger(pixels.height) || pixels.height <= 0) {
    throw new Error(label + ' has invalid dimensions ' + pixels.width + 'x' + pixels.height)
  }
  if (pixels.width !== expectedCanvas[0] || pixels.height !== expectedCanvas[1]) {
    throw new Error(label + ' dimensions ' + pixels.width + 'x' + pixels.height + ' do not match canvas ' + expectedCanvas.join('x'))
  }
  const rgba = Buffer.from(pixels.data, 'base64')
  const expectedBytes = pixels.width * pixels.height * 4
  if (rgba.length !== expectedBytes) {
    throw new Error(label + ' RGBA byte length ' + rgba.length + ' does not match ' + expectedBytes)
  }
  const actualHash = shaBytes(rgba).slice(0, 16)
  if (actualHash !== expectedHash) {
    throw new Error(label + ' RGBA hash ' + actualHash + ' does not match canvas hash ' + expectedHash)
  }
}

async function readVerifiedPng(input: {
  path: string
  decodePng: ParityDriver['decodePng']
  expectedCanvas: [number, number]
  expectedHash: string
  step: number
  label: string
}): Promise<{pixels: Pixels, pngSha256: string} | {error: string}> {
  const {path, decodePng, expectedCanvas, expectedHash, step, label} = input
  if (!decodePng) return {error: label + ' cannot be verified without decodePng'}
  let bytes: Buffer
  try { bytes = await readFile(path) } catch (error) {
    return {error: label + ' missing or unreadable: ' + (error as Error).message}
  }
  let decoded: Pixels
  try { decoded = decodePng(bytes) } catch (error) {
    return {error: label + ' failed PNG decode: ' + (error as Error).message}
  }
  try {
    verifyMismatchPixels(decoded, expectedCanvas, expectedHash, label)
  } catch (error) {
    return {error: (error as Error).message}
  }
  return {pixels: {...decoded, step}, pngSha256: shaBytes(bytes)}
}

async function saveVerifiedMismatchPng(input: {
  path: string
  pixels: Pixels
  encodePng: ParityDriver['encodePng']
  decodePng: ParityDriver['decodePng']
  expectedCanvas: [number, number]
  expectedHash: string
  step: number
  label: string
}): Promise<{pixels: Pixels, pngSha256: string}> {
  const {path, pixels, encodePng, decodePng, expectedCanvas, expectedHash, step, label} = input
  verifyMismatchPixels(pixels, expectedCanvas, expectedHash, label)
  const pngBytes = encodePng(pixels)
  if (decodePng) {
    const roundTripped = decodePng(pngBytes)
    verifyMismatchPixels(roundTripped, expectedCanvas, expectedHash, label + ' encoded PNG')
  }
  await atomicWriteFile(path, pngBytes)
  return {pixels: {...pixels, step}, pngSha256: shaBytes(pngBytes)}
}

export function computePolicyDigest(input: PolicyDigestInput): string {
  const sortedFiles = [...input.files].sort(([a], [b]) => a.localeCompare(b))
  return shaBytes(JSON.stringify([
    CHECKPOINT_SCHEMA_VERSION,
    input.groupingPolicy ?? GROUP_PLAN_POLICY,
    input.toolkitIdentity,
    input.processVersions,
    input.browserBinarySha256,
    sortedFiles,
    input.designed,
  ]))
}

export function groupCheckpointId(
  keyA: SideKey,
  keyB: SideKey,
  tapes: readonly TapeRecord[],
  policy: GroupPlanPolicy = GROUP_PLAN_POLICY,
): string {
  return shaBytes(JSON.stringify([
    CHECKPOINT_SCHEMA_VERSION,
    policy,
    keyA,
    keyB,
    tapes.map(tape => tape.controls ? [tape.id, tape.sha256, tape.controls.sha256] : [tape.id, tape.sha256]),
  ]))
}

function assertSideSpec(side: SideSpec): void {
  if (!HEX64.test(side.artifact.sha256) || side.key.archive !== side.artifact.sha256) {
    throw new Error('Refusing side ' + side.name + ' run spec: archive key disagrees with artifact digest')
  }
}

// write temp sibling, fsync & rename so an interrupted run never leaves half-written json or traces
export async function atomicWriteFile(path: string, data: string | Uint8Array): Promise<void> {
  await mkdir(dirname(path), {recursive: true})
  const tmp = join(dirname(path), '.' + basename(path) + '.' + process.pid + '.' + randomBytes(6).toString('hex') + '.tmp')
  let handle: Awaited<ReturnType<typeof open>> | null = null
  try {
    handle = await open(tmp, 'wx')
    await handle.writeFile(data)
    await handle.sync()
    await handle.close()
    handle = null
    await rename(tmp, path)
  } catch (error) {
    if (handle) await handle.close().catch(() => {})
    await rm(tmp, {force: true}).catch(() => {})
    throw error
  }
}

export async function atomicWriteJson(path: string, value: unknown, exact = false): Promise<void> {
  const text = (exact ? exactJson(value) : JSON.stringify(value, null, 2)) + '\n'
  await atomicWriteFile(path, text)
}

function compareSideKeys(expected: SideKey, actual: unknown): string[] {
  if (!isObject(actual)) return ['missing side key']
  const keys = [...new Set([...Object.keys(expected), ...Object.keys(actual)])].sort()
  return keys.filter(key => JSON.stringify((expected as unknown as Record<string, unknown>)[key]) !== JSON.stringify(actual[key]))
}

function validateSingleSideSanity(trace: Trace, tape: TapeRecord, side: 'a' | 'b', key: SideKey): string[] {
  const problems = validateTraceIntegrity(trace, tape, side, {refresh: key.refresh, loader: key.loader, archiveSha256: key.archive})
  if (problems.length) return problems
  const prefix = 'side ' + side + ' '
  for (const [name, count] of Object.entries({
    steps: trace.end.steps,
    ticks: trace.rows.length,
    'canvas samples': trace.canvases.length,
    'drawn costumes': trace.end.drawn.length,
  })) if (!count) problems.push(prefix + 'has no ' + name)
  if (picturesOf(trace) === 1) problems.push(prefix + 'drew one unchanging picture')
  if (trace.end.ticks < tape.input.ticks) problems.push(prefix + 'stopped at tick ' + trace.end.ticks + ' of ' + tape.input.ticks)
  const wanted = wantedExpectCount(tape)
  const {checked} = checkExpects(trace, tape)
  if (!checked || checked !== wanted) problems.push(prefix + 'checked ' + checked + ' of ' + wanted + ' expected values')
  return problems
}

// revalidate a side checkpoint directory from actual bytes & parsed traces/inventory; throws on any tampering
export async function revalidateSideCheckpoint(input: {
  sideDir: string
  side: 'a' | 'b'
  expectedKey: SideKey
  tapes: readonly TapeRecord[]
  expectedRuntime: RuntimeIdentity | null
  requireComplete?: boolean
  allowSupersetTapes?: boolean
}): Promise<ValidatedSide | null> {
  const {sideDir, side, expectedKey, tapes, expectedRuntime, requireComplete = false, allowSupersetTapes = false} = input
  if (!HEX64.test(expectedKey.archive)) {
    throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': invalid expected archive digest')
  }
  const manifestPath = join(sideDir, 'side.json')
  let saved: SideCheckpoint
  try {
    saved = await readJson<SideCheckpoint>(manifestPath)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT' && !requireComplete) return null
    throw new Error('Cannot read side ' + side + ' checkpoint in ' + sideDir + ': ' + (error as Error).message)
  }
  if (!isObject(saved) || saved.schemaVersion !== CHECKPOINT_SCHEMA_VERSION || saved.side !== side || typeof saved.complete !== 'boolean') {
    throw new Error('Refusing invalid side ' + side + ' checkpoint schema in ' + sideDir)
  }
  const stale = compareSideKeys(expectedKey, saved.key)
  if (stale.length) throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': changed ' + stale.join(', '))
  const runtimeProblems = runtimeIdentityProblems(saved.runtime, expectedKey.glMode)
  if (runtimeProblems.length) throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': ' + runtimeProblems.join('; '))
  if (expectedRuntime) {
    const runtimeDiff = sameRuntimeIdentity(expectedRuntime, saved.runtime)
    if (runtimeDiff.length) throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': runtime changed (' + runtimeDiff.join(', ') + ')')
  }
  if (!isObject(saved.loaded) || JSON.stringify(saved.loaded.canvas) !== JSON.stringify(saved.runtime.canvas)) {
    throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': loaded canvas disagrees with runtime')
  }
  if (!isObject(saved.files) || !isObject(saved.tapes)) {
    throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': missing files or tapes map')
  }
  if (requireComplete && !saved.complete) {
    throw new Error('Refusing incomplete side ' + side + ' checkpoint in ' + sideDir)
  }
  const byId = new Map(tapes.map(tape => [tape.id, tape]))
  const expectedFileForTape = new Map(tapes.map(tape => [fileOf(tape.id) + '.json.gz', tape]))
  for (const [name, digest] of Object.entries(saved.files)) {
    if (typeof digest !== 'string' || !HEX64.test(digest)) {
      throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': invalid digest for ' + name)
    }
    if (name.includes('/') || name.includes('\\') || name === '.' || name === '..') {
      throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': unsafe filename ' + name)
    }
    if (!allowSupersetTapes && name !== 'inventory.json.gz' && !expectedFileForTape.has(name)) {
      throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': unexpected file ' + name)
    }
  }
  for (const [id, tapeSha] of Object.entries(saved.tapes)) {
    const expectedTape = byId.get(id)
    if (!expectedTape && !allowSupersetTapes) {
      throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': unexpected tape ' + id)
    }
    if (expectedTape && tapeSha !== expectedTape.sha256) {
      throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': another version of ' + id)
    }
    const traceFile = fileOf(id) + '.json.gz'
    if (!Object.hasOwn(saved.files, traceFile)) {
      throw new Error('Refusing side ' + side + ' checkpoint in ' + sideDir + ': missing file digest for ' + id)
    }
  }
  if (saved.complete) {
    if (!Object.hasOwn(saved.files, 'inventory.json.gz')) {
      throw new Error('Refusing complete side ' + side + ' checkpoint without inventory in ' + sideDir)
    }
    for (const tape of tapes) {
      if (saved.tapes[tape.id] !== tape.sha256) {
        throw new Error('Refusing complete side ' + side + ' checkpoint missing ' + tape.id + ' in ' + sideDir)
      }
    }
  }
  let inventory: string[] | null = null
  let inventorySha256: string | null = null
  if (Object.hasOwn(saved.files, 'inventory.json.gz')) {
    const raw = await readEvidenceBytes(join(sideDir, 'inventory.json.gz'), saved.files['inventory.json.gz'])
    inventorySha256 = saved.files['inventory.json.gz']
    try { inventory = JSON.parse(gunzipSync(raw).toString('utf8')) } catch {
      throw new Error('Refusing corrupt inventory evidence in ' + join(sideDir, 'inventory.json.gz'))
    }
    const invProblems = validateInventoryLines(inventory, expectedKey.textures, side)
    if (invProblems.length) throw new Error('Refusing invalid inventory evidence in ' + sideDir + ': ' + invProblems.join('; '))
  }
  const traces = new Map<string, SavedTrace>()
  for (const tape of tapes) {
    if (!Object.hasOwn(saved.tapes, tape.id)) continue
    const traceFile = fileOf(tape.id) + '.json.gz'
    const digest = saved.files[traceFile]
    const raw = await readEvidenceBytes(join(sideDir, traceFile), digest)
    let trace: Trace
    try { trace = JSON.parse(gunzipSync(raw).toString('utf8')) } catch {
      throw new Error('Refusing corrupt trace evidence in ' + join(sideDir, traceFile))
    }
    const traceProblems = validateSingleSideSanity(trace, tape, side, expectedKey)
    if (traceProblems.length) {
      throw new Error('Refusing invalid trace evidence for ' + tape.id + ' in ' + sideDir + ': ' + traceProblems.join('; '))
    }
    traces.set(tape.id, {file: traceFile, sha256: digest, trace})
  }
  return {checkpoint: saved, inventory, inventorySha256, traces, complete: saved.complete, runtime: saved.runtime}
}

async function readEvidenceBytes(path: string, expectedSha256: string): Promise<Buffer> {
  let raw: Buffer
  try { raw = await readFile(path) } catch {
    throw new Error('Refusing missing evidence file: ' + path)
  }
  if (shaBytes(raw) !== expectedSha256) throw new Error('Refusing modified evidence file: ' + path)
  return raw
}

function stripVerdictPixels(verdict: Verdict): Verdict {
  return {...verdict, canvas: verdict.canvas ? {...verdict.canvas, pixels: null} : null}
}

// revalidate a completed group checkpoint by checking receipt digests & re-running all semantic checks on actual files
export async function revalidateGroupCheckpoint(input: {
  groupDir: string
  groupId: string
  run: RunSpec
  tapes: readonly TapeRecord[]
  expectedRuntime: RuntimeIdentity | null
}): Promise<{runtime: RuntimeIdentity, costumes: number, inventory: string[], verdicts: Verdict[], sideA: ValidatedSide, sideB: ValidatedSide} | null> {
  const {groupDir, groupId, run, tapes, expectedRuntime} = input
  assertSideSpec(run.a)
  assertSideSpec(run.b)
  const receiptPath = join(groupDir, 'verified.json')
  let receipt: VerifiedReceipt
  try {
    receipt = await readJson<VerifiedReceipt>(receiptPath)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return null
    throw new Error('Refusing unreadable verified receipt in ' + groupDir + ': ' + (error as Error).message)
  }
  if (!isObject(receipt) || receipt.schemaVersion !== CHECKPOINT_SCHEMA_VERSION || receipt.groupId !== groupId || !isObject(receipt.files)) {
    throw new Error('Refusing invalid verified receipt in ' + groupDir)
  }
  const requiredTop = ['report.json', 'a/side.json', 'b/side.json', 'a/inventory.json.gz', 'b/inventory.json.gz',
    ...tapes.flatMap(tape => ['a/' + fileOf(tape.id) + '.json.gz', 'b/' + fileOf(tape.id) + '.json.gz'])]
  const actualKeys = Object.keys(receipt.files).sort()
  const expectedKeys = [...requiredTop].sort()
  if (JSON.stringify(actualKeys) !== JSON.stringify(expectedKeys)) {
    throw new Error('Refusing verified receipt with mismatched file set in ' + groupDir)
  }
  for (const [rel, digest] of Object.entries(receipt.files)) {
    if (typeof digest !== 'string' || !HEX64.test(digest)) throw new Error('Refusing invalid receipt digest for ' + rel)
    await readEvidenceBytes(join(groupDir, rel), digest)
  }
  const sideA = await revalidateSideCheckpoint({
    sideDir: join(groupDir, 'a'), side: 'a', expectedKey: run.a.key, tapes, expectedRuntime, requireComplete: true,
  })
  if (!sideA || !sideA.inventory) throw new Error('Refusing verified group without side a evidence in ' + groupDir)
  const sideB = await revalidateSideCheckpoint({
    sideDir: join(groupDir, 'b'), side: 'b', expectedKey: run.b.key, tapes, expectedRuntime: sideA.runtime, requireComplete: true,
  })
  if (!sideB || !sideB.inventory) throw new Error('Refusing verified group without side b evidence in ' + groupDir)
  const inventory = compareInventories(sideA.inventory, sideB.inventory)
  const verdicts = tapes.map(tape => judge(sideA.traces.get(tape.id)!.trace, sideB.traces.get(tape.id)!.trace, tape, run.a.artifact.owners, judgeOptions(run)))
  const outcome: SemanticOutcome = {verdicts, inventory, costumes: sideB.inventory.length, withheld: null}
  const pass = validateSemanticPass({
    expectedTapeIds: tapes.map(tape => tape.id), outcome, withhold: false, requireZoneCostumes: false,
  })
  if (!pass.ok) throw new Error('Refusing verified group that fails semantic pass in ' + groupDir + ': ' + pass.problems.join('; '))
  const savedReportRaw = await readFile(join(groupDir, 'report.json'), 'utf8')
  const expectedReportRaw = exactJson(buildGroupReport(run, sideA.runtime, outcome, tapes)) + '\n'
  if (savedReportRaw !== expectedReportRaw) {
    throw new Error('Refusing modified group report.json in ' + groupDir)
  }
  return {runtime: sideA.runtime, costumes: sideB.inventory.length, inventory, verdicts: verdicts.map(stripVerdictPixels), sideA, sideB}
}

function buildGroupReport(run: RunSpec, runtime: RuntimeIdentity | null, outcome: SemanticOutcome, tapes: readonly TapeRecord[]) {
  const {verdicts, inventory, costumes, withheld} = outcome
  const problem = run.withhold ? controlProblem(outcome) : null
  return {
    schemaVersion: CHECKPOINT_SCHEMA_VERSION,
    runtime,
    sides: [run.a, run.b].map(side => ({...side.key, path: side.artifact.path, runtime})),
    requestedTapes: tapes.map(tape => tape.id),
    costumes,
    inventory,
    withheld,
    controlProblem: problem,
    tapes: verdicts.map(stripVerdictPixels),
  }
}

interface MutableSideState {
  dir: string
  side: 'a' | 'b'
  key: SideKey
  runtime: RuntimeIdentity | null
  loaded: LoadReport | null
  files: Record<string, string>
  tapes: Record<string, string>
  inventory: string[] | null
  traces: Map<string, SavedTrace>
  complete: boolean
  coldSessions: number
}

function initMutableSide(dir: string, side: SideSpec, validated: ValidatedSide | null): MutableSideState {
  if (!validated) {
    return {
      dir, side: side.name, key: side.key, runtime: null, loaded: null,
      files: {}, tapes: {}, inventory: null, traces: new Map(), complete: false, coldSessions: 0,
    }
  }
  return {
    dir, side: side.name, key: side.key, runtime: validated.runtime, loaded: validated.checkpoint.loaded,
    files: {...validated.checkpoint.files}, tapes: {...validated.checkpoint.tapes},
    inventory: validated.inventory, traces: new Map(validated.traces),
    complete: validated.complete, coldSessions: validated.checkpoint.coldSessions,
  }
}

async function persistSideCheckpoint(state: MutableSideState): Promise<void> {
  if (!state.runtime || !state.loaded) throw new Error('Cannot checkpoint side ' + state.side + ' before a page loads')
  const record: SideCheckpoint = {
    schemaVersion: CHECKPOINT_SCHEMA_VERSION,
    side: state.side,
    complete: state.complete,
    key: state.key,
    runtime: state.runtime,
    loaded: state.loaded,
    files: state.files,
    tapes: state.tapes,
    coldSessions: state.coldSessions,
  }
  await atomicWriteJson(join(state.dir, 'side.json'), record)
}

function adoptRuntime(current: RuntimeIdentity | null, incoming: RuntimeIdentity, glMode: GlMode, context: string): RuntimeIdentity {
  const problems = runtimeIdentityProblems(incoming, glMode)
  if (problems.length) throw new Error(context + ': ' + problems.join('; '))
  if (current) {
    const diffs = sameRuntimeIdentity(current, incoming)
    if (diffs.length) throw new Error(context + ': runtime mismatch (' + diffs.join(', ') + ')')
  }
  return incoming
}

async function commitInventory(state: MutableSideState, lines: string[], textures: boolean): Promise<void> {
  const problems = validateInventoryLines(lines, textures, state.side)
  if (problems.length) throw new Error('Invalid side ' + state.side + ' inventory: ' + problems.join('; '))
  const packed = packGzip(lines)
  const digest = shaBytes(packed)
  await atomicWriteFile(join(state.dir, 'inventory.json.gz'), packed)
  state.files['inventory.json.gz'] = digest
  state.inventory = lines
  await persistSideCheckpoint(state)
}

async function commitTrace(state: MutableSideState, tape: TapeRecord, trace: Trace): Promise<SavedTrace> {
  const packed = packGzip(trace)
  const digest = shaBytes(packed)
  const file = fileOf(tape.id) + '.json.gz'
  await atomicWriteFile(join(state.dir, file), packed)
  state.files[file] = digest
  state.tapes[tape.id] = tape.sha256
  const saved: SavedTrace = {file, sha256: digest, trace}
  state.traces.set(tape.id, saved)
  await persistSideCheckpoint(state)
  return saved
}

// run side a for all remaining tapes in a group, checkpointing inventory & every tape atomically
async function executeSideA(input: {
  run: RunSpec
  tapes: readonly TapeRecord[]
  stateA: MutableSideState
  driver: ParityDriver
  runRuntime: RuntimeIdentity | null
}): Promise<RuntimeIdentity> {
  const {run, tapes, stateA, driver} = input
  const now = driver.now ?? Date.now
  const reserves = driver.reserves ?? DEFAULT_RESERVES
  let runtime = input.runRuntime ?? stateA.runtime
  const remaining = tapes.filter(tape => !stateA.traces.has(tape.id))
  const needInventory = !stateA.inventory
  if (!remaining.length && !needInventory) {
    if (!stateA.complete) {
      stateA.complete = true
      await persistSideCheckpoint(stateA)
    }
    return runtime!
  }
  const openAndBind = async (phase: string) => {
    assertBudget(run.deadlineMs, reserves.launchMs, phase, now)
    const page = await driver.openSide(run.a, run.deadlineMs)
    try {
      runtime = adoptRuntime(runtime, page.runtime, run.glMode, 'side a')
      stateA.runtime = runtime
      stateA.loaded = page.loaded
      stateA.coldSessions++
      return page
    } catch (error) {
      await page.close()
      throw error
    }
  }
  if (run.a.loader === 'late') {
    let invNeeded = needInventory
    for (const tape of remaining) {
      const page = await openAndBind('side a late launch for ' + tape.id)
      try {
        assertBudget(run.deadlineMs, reserves.tapeMs, 'side a tape ' + tape.id, now)
        const {trace} = await page.playTape(tape, {refresh: run.refresh}, 'side a')
        await commitTrace(stateA, tape, trace)
        if (invNeeded) {
          assertBudget(run.deadlineMs, reserves.tapeMs, 'side a inventory', now)
          await commitInventory(stateA, await page.inventory(run.textures), run.textures)
          invNeeded = false
        }
      } finally { await page.close() }
    }
    if (invNeeded) {
      const page = await openAndBind('side a late inventory')
      try { await commitInventory(stateA, await page.inventory(run.textures), run.textures) } finally { await page.close() }
    }
  } else {
    const page = await openAndBind('side a launch')
    try {
      if (needInventory) {
        assertBudget(run.deadlineMs, reserves.tapeMs, 'side a inventory', now)
        await commitInventory(stateA, await page.inventory(run.textures), run.textures)
      }
      for (const tape of remaining) {
        assertBudget(run.deadlineMs, reserves.tapeMs, 'side a tape ' + tape.id, now)
        const {trace} = await page.playTape(tape, {refresh: run.refresh}, 'side a')
        await commitTrace(stateA, tape, trace)
      }
    } finally { await page.close() }
  }
  stateA.complete = true
  await persistSideCheckpoint(stateA)
  return runtime!
}

// run side b for all remaining tapes; late loader gets one fresh cold browser per tape
async function executeSideB(input: {
  run: RunSpec
  groupDir: string
  tapes: readonly TapeRecord[]
  stateA: MutableSideState
  stateB: MutableSideState
  driver: ParityDriver
  runRuntime: RuntimeIdentity
}): Promise<{
  runtime: RuntimeIdentity
  withheld: Drawn | null
  bPixels: Map<string, {pixels: Pixels, pngFile: string, pngSha256: string}>
}> {
  const {run, groupDir, tapes, stateA, stateB, driver} = input
  const now = driver.now ?? Date.now
  const log = driver.log ?? console.log
  const reserves = driver.reserves ?? DEFAULT_RESERVES
  let runtime = input.runRuntime
  let withheld: Drawn | null = null
  const bPixels = new Map<string, {pixels: Pixels, pngFile: string, pngSha256: string}>()
  const remaining = tapes.filter(tape => !stateB.traces.has(tape.id))
  const needInventory = !stateB.inventory
  const recaptureB: Array<{tape: TapeRecord, step: number, expectedHash: string}> = []

  // revalidate any already-checkpointed mismatch PNGs so missing or stale -b.png files are recaptured fresh
  for (const tape of tapes) {
    const savedB = stateB.traces.get(tape.id)
    if (!savedB) continue
    const aTrace = stateA.traces.get(tape.id)!.trace
    const verdict = judge(aTrace, savedB.trace, tape, run.a.artifact.owners, judgeOptions(run))
    const pngFile = fileOf(tape.id) + '-b.png'
    const pngPath = join(groupDir, pngFile)
    if (!verdict.canvas) {
      await rm(pngPath, {force: true}).catch(() => {})
      continue
    }
    const checked = await readVerifiedPng({
      path: pngPath,
      decodePng: driver.decodePng,
      expectedCanvas: (stateB.runtime ?? runtime).canvas,
      expectedHash: verdict.canvas.b,
      step: verdict.canvas.step,
      label: tape.id + ' side b mismatch PNG',
    })
    if ('pixels' in checked) {
      bPixels.set(tape.id, {pixels: checked.pixels, pngFile, pngSha256: checked.pngSha256})
    } else {
      await rm(pngPath, {force: true}).catch(() => {})
      recaptureB.push({tape, step: verdict.canvas.step, expectedHash: verdict.canvas.b})
    }
  }

  const saveMismatchB = async (tape: TapeRecord, pixels: Pixels, expectedHash: string, step: number) => {
    const pngFile = fileOf(tape.id) + '-b.png'
    const saved = await saveVerifiedMismatchPng({
      path: join(groupDir, pngFile),
      pixels,
      encodePng: driver.encodePng,
      decodePng: driver.decodePng,
      expectedCanvas: (stateB.runtime ?? runtime).canvas,
      expectedHash,
      step,
      label: tape.id + ' side b mismatch frame',
    })
    bPixels.set(tape.id, {pixels: saved.pixels, pngFile, pngSha256: saved.pngSha256})
  }

  const openAndBind = async (phase: string) => {
    assertBudget(run.deadlineMs, reserves.launchMs, phase, now)
    const page = await driver.openSide(run.b, run.deadlineMs)
    try {
      runtime = adoptRuntime(runtime, page.runtime, run.glMode, 'side b')
      stateB.runtime = runtime
      stateB.loaded = page.loaded
      stateB.coldSessions++
      return page
    } catch (error) {
      await page.close()
      throw error
    }
  }

  const runOneTape = async (page: ParityPage, tape: TapeRecord) => {
    assertBudget(run.deadlineMs, reserves.tapeMs, 'side b tape ' + tape.id, now)
    const aTrace = stateA.traces.get(tape.id)!.trace
    const against = Object.fromEntries(aTrace.canvases.map(line => JSON.parse(line)).map(([step, , , hash]) => [step, hash]))
    const {trace, mismatch} = await page.playTape(tape, {refresh: run.refresh, against}, 'side b')
    const verdict = judge(aTrace, trace, tape, run.a.artifact.owners, judgeOptions(run))
    // * write & verify -b.png BEFORE committing the B trace so an interruption never leaves a committed mismatch without matching PNG evidence
    if (verdict.canvas) {
      if (mismatch?.step !== verdict.canvas.step) throw new Error('Side b kept no picture of step ' + verdict.canvas.step)
      await saveMismatchB(tape, mismatch, verdict.canvas.b, verdict.canvas.step)
    } else {
      await rm(join(groupDir, fileOf(tape.id) + '-b.png'), {force: true}).catch(() => {})
    }
    await commitTrace(stateB, tape, trace)
    printVerdict(verdict, log)
  }

  const recaptureOneB = async (page: ParityPage, item: {tape: TapeRecord, step: number, expectedHash: string}) => {
    assertBudget(run.deadlineMs, reserves.tapeMs, 'side b mismatch recapture ' + item.tape.id, now)
    const {trace, mismatch} = await page.playTape(item.tape, {refresh: run.refresh, keep: item.step}, 'side b recapture')
    const again = trace.canvases.map(line => JSON.parse(line)).find(row => row[0] === item.step)?.[3]
    if (!mismatch || mismatch.step !== item.step || again !== item.expectedHash) {
      throw new Error(item.tape.id + ' drew another picture at step ' + item.step + ' when side b recaptured it (' + again + ', not ' + item.expectedHash + ')')
    }
    await saveMismatchB(item.tape, mismatch, item.expectedHash, item.step)
  }

  if (!remaining.length && !needInventory && !recaptureB.length) {
    if (!stateB.complete) {
      stateB.complete = true
      await persistSideCheckpoint(stateB)
    }
    return {runtime, withheld, bPixels}
  }

  if (run.b.loader === 'late') {
    let invNeeded = needInventory
    for (const item of recaptureB) {
      const page = await openAndBind('side b late recapture for ' + item.tape.id)
      try { await recaptureOneB(page, item) } finally { await page.close() }
    }
    for (const tape of remaining) {
      const page = await openAndBind('side b late launch for ' + tape.id)
      try {
        if (run.withhold && !withheld) {
          withheld = await applyWithhold(page, stateA.traces.get(tape.id)!.trace, run.a.artifact.owners, log)
        }
        await runOneTape(page, tape)
        if (invNeeded) {
          assertBudget(run.deadlineMs, reserves.tapeMs, 'side b inventory', now)
          await commitInventory(stateB, await page.inventory(run.textures), run.textures)
          logInventory(stateA.inventory!, stateB.inventory!, run.textures, log)
          invNeeded = false
        }
      } finally { await page.close() }
    }
    if (invNeeded) {
      const page = await openAndBind('side b late inventory')
      try {
        await commitInventory(stateB, await page.inventory(run.textures), run.textures)
        logInventory(stateA.inventory!, stateB.inventory!, run.textures, log)
      } finally { await page.close() }
    }
  } else {
    const page = await openAndBind('side b launch')
    try {
      if (needInventory) {
        assertBudget(run.deadlineMs, reserves.tapeMs, 'side b inventory', now)
        await commitInventory(stateB, await page.inventory(run.textures), run.textures)
        logInventory(stateA.inventory!, stateB.inventory!, run.textures, log)
      }
      if (run.withhold) {
        withheld = await applyWithhold(page, stateA.traces.get(tapes[0].id)!.trace, run.a.artifact.owners, log)
      }
      for (const item of recaptureB) await recaptureOneB(page, item)
      for (const tape of remaining) await runOneTape(page, tape)
    } finally { await page.close() }
  }
  stateB.complete = true
  await persistSideCheckpoint(stateB)
  return {runtime, withheld, bPixels}
}

async function applyWithhold(page: ParityPage, traceA: Trace, owners: Map<string, string>, log: (line: string) => void): Promise<Drawn> {
  const withheld = pickTerrain(traceA, owners)
  const opaque = await page.withhold(withheld.art)
  if (!opaque) throw new Error('The withheld image ' + withheld.art + ' was already blank')
  log('withheld ' + withheld.sprite + ' ' + withheld.costume + ' (' + withheld.art + ', ' + opaque + ' opaque pixels), first on side a\'s canvas at step ' + withheld.firstSample + ', in ' + withheld.samples + ' samples')
  return withheld
}

function logInventory(invA: string[], invB: string[], textures: boolean, log: (line: string) => void): void {
  const diff = compareInventories(invA, invB)
  log(diff.length ? 'FAIL costumes' : 'same costumes: ' + invB.length + ' in order' + (textures ? ', w/ equal textures' : ', textures not compared'))
  for (const line of diff) log('  ' + line)
}

const seconds = (ms: number) => (ms / 1000).toFixed(1) + ' s'

export function printVerdict(verdict: Verdict, log: (line: string) => void = console.log): void {
  const {tape, ticks, steps, samples, pictures, expects, costumes, zoneCostumes, msPerKilotick, faults, differences, late} = verdict
  const bad = [...faults, ...differences]
  const lateNote = late
    ? ', late waits ' + Object.entries(late).map(([side, ev]) => side + ':' + ev.waits.filter(w => !w.wasReady && w.becameReady).length + '/' + ev.waits.length).join(' ')
    : ''
  log((bad.length ? 'FAIL ' : 'same ') + tape + ': ' + ticks + ' ticks, ' + steps + ' steps, ' + samples + ' canvases (' + pictures + ' distinct), ' + expects.join(' & ') + ' expects met, ' + costumes + ' costumes drawn (' + zoneCostumes + ' zone), ' + msPerKilotick.map(seconds).join(' & ') + ' per 1,000 ticks' + lateNote)
  for (const line of bad) log('  ' + line)
}

function archivedSource(input: {
  side: SideSpec
  traceRel: string
  traceSha256: string
  canvasHash: string
  pngFile: string | null
  pngSha256: string | null
  runtime: RuntimeIdentity | null
}): ArchivedFrameSource {
  const {side, traceRel, traceSha256, canvasHash, pngFile, pngSha256, runtime} = input
  return {
    side: side.name,
    loader: side.loader,
    archivePath: side.artifact.path,
    archiveSha256: side.artifact.sha256,
    zonesReceiptSha256: side.artifact.zonesReceiptSha256,
    artSha256: side.artifact.artSha256,
    traceFile: traceRel,
    traceSha256,
    canvasHash,
    pngFile,
    pngSha256,
    runtime,
  }
}

// replay side a up to each tape's first canvas mismatch, save paired pngs & attach archived source identities
async function capturePairedMismatchFrames(input: {
  run: RunSpec
  groupDir: string
  tapes: readonly TapeRecord[]
  verdicts: Verdict[]
  stateA: MutableSideState
  stateB: MutableSideState
  bPixels: Map<string, {pixels: Pixels, pngFile: string, pngSha256: string}>
  driver: ParityDriver
  runRuntime: RuntimeIdentity
}): Promise<void> {
  const {run, groupDir, tapes, verdicts, stateA, stateB, bPixels, driver, runRuntime} = input
  const apart = verdicts.filter(verdict => verdict.canvas)
  if (!apart.length) return
  const now = driver.now ?? Date.now
  const log = driver.log ?? console.log
  const reserves = driver.reserves ?? DEFAULT_RESERVES
  const relDir = relative(run.out, groupDir)
  const relPath = (file: string) => relDir ? join(relDir, file) : file
  const tapeById = new Map(tapes.map(tape => [tape.id, tape]))

  const resolveBFrame = async (tapeId: string, expectedHash: string, step: number) => {
    const expectedCanvas = (stateB.runtime ?? runRuntime).canvas
    const inMem = bPixels.get(tapeId)
    if (inMem) {
      verifyMismatchPixels(inMem.pixels, expectedCanvas, expectedHash, tapeId + ' side b mismatch frame')
      return inMem
    }
    const pngFile = fileOf(tapeId) + '-b.png'
    const checked = await readVerifiedPng({
      path: join(groupDir, pngFile),
      decodePng: driver.decodePng,
      expectedCanvas,
      expectedHash,
      step,
      label: tapeId + ' side b mismatch PNG',
    })
    if ('error' in checked) {
      throw new Error('Refusing unverified or missing side b mismatch PNG for ' + tapeId + ': ' + checked.error)
    }
    return {pixels: checked.pixels, pngFile, pngSha256: checked.pngSha256}
  }

  // populate archived source identities immediately even if deadline stops side a replay
  const traceLocation = (dir: string, file: string) => {
    const full = join(dir, file)
    const rel = relative(run.out, full)
    return rel && !rel.startsWith('..') ? rel : full
  }
  const verifiedB = new Map<string, {pixels: Pixels, pngFile: string, pngSha256: string}>()
  for (const verdict of apart) {
    const tape = tapeById.get(verdict.tape)!
    const traceA = stateA.traces.get(tape.id)!
    const traceB = stateB.traces.get(tape.id)!
    const frameB = await resolveBFrame(tape.id, verdict.canvas!.b, verdict.canvas!.step)
    verifiedB.set(tape.id, frameB)
    verdict.canvas!.paired = {
      tape: tape.id,
      tapeSha256: tape.sha256,
      a: archivedSource({
        side: run.a, traceRel: traceLocation(stateA.dir, traceA.file), traceSha256: traceA.sha256,
        canvasHash: verdict.canvas!.a, pngFile: null, pngSha256: null, runtime: stateA.runtime,
      }),
      b: archivedSource({
        side: run.b, traceRel: traceLocation(stateB.dir, traceB.file), traceSha256: traceB.sha256,
        canvasHash: verdict.canvas!.b, pngFile: relPath(frameB.pngFile),
        pngSha256: frameB.pngSha256, runtime: stateB.runtime,
      }),
    }
  }

  const replayOne = async (page: ParityPage, verdict: Verdict) => {
    const tape = tapeById.get(verdict.tape)!
    const canvas = verdict.canvas!
    assertBudget(run.deadlineMs, reserves.tapeMs, 'side a mismatch capture ' + tape.id, now)
    const {trace, mismatch} = await page.playTape(tape, {refresh: run.refresh, keep: canvas.step}, 'side a again')
    const again = trace.canvases.map(line => JSON.parse(line)).find(row => row[0] === canvas.step)?.[3]
    if (!mismatch || mismatch.step !== canvas.step || again !== canvas.a) {
      throw new Error(tape.id + ' drew another picture at step ' + canvas.step + ' when side a replayed it (' + again + ', not ' + canvas.a + ')')
    }
    const pngFileA = fileOf(tape.id) + '-a.png'
    const savedA = await saveVerifiedMismatchPng({
      path: join(groupDir, pngFileA),
      pixels: mismatch,
      encodePng: driver.encodePng,
      decodePng: driver.decodePng,
      expectedCanvas: runRuntime.canvas,
      expectedHash: canvas.a,
      step: canvas.step,
      label: tape.id + ' side a mismatch frame',
    })
    canvas.width = savedA.pixels.width
    canvas.height = savedA.pixels.height
    canvas.totalPixels = savedA.pixels.width * savedA.pixels.height
    canvas.paired!.a.pngFile = relPath(pngFileA)
    canvas.paired!.a.pngSha256 = savedA.pngSha256
    const frameB = verifiedB.get(tape.id)!
    canvas.differing = differingPixels(savedA.pixels, frameB.pixels)
    log(tape.id + ' step ' + canvas.step + ': ' + canvas.differing + ' of ' + canvas.totalPixels + ' pixels differ, both pictures saved')
  }

  try {
    if (run.a.loader === 'late') {
      for (const verdict of apart) {
        assertBudget(run.deadlineMs, reserves.launchMs, 'side a late launch for mismatch ' + verdict.tape, now)
        const page = await driver.openSide(run.a, run.deadlineMs)
        try {
          adoptRuntime(runRuntime, page.runtime, run.glMode, 'side a mismatch replay')
          await replayOne(page, verdict)
        } finally { await page.close() }
      }
    } else {
      assertBudget(run.deadlineMs, reserves.launchMs, 'side a launch for mismatch capture', now)
      log('loading side a again for the pictures of ' + apart.length + ' tapes')
      const page = await driver.openSide(run.a, run.deadlineMs)
      try {
        adoptRuntime(runRuntime, page.runtime, run.glMode, 'side a mismatch replay')
        for (const verdict of apart) await replayOne(page, verdict)
      } finally { await page.close() }
    }
  } catch (error) {
    if (error instanceof DeadlineError) {
      for (const verdict of apart) {
        if (!verdict.canvas!.paired!.a.pngFile) verdict.canvas!.note = 'deadline reached before side a frame capture'
      }
      return
    }
    throw error
  }
}

function sideProgress(state: MutableSideState, tapes: readonly TapeRecord[]): SideProgressSummary {
  const completedTapes = tapes.filter(tape => state.traces.has(tape.id)).map(tape => tape.id)
  const remainingTapes = tapes.filter(tape => !state.traces.has(tape.id)).map(tape => tape.id)
  return {
    complete: state.complete,
    completedTapes,
    remainingTapes,
    inventory: state.inventory !== null,
    coldSessions: state.coldSessions,
  }
}

async function writeVerifiedReceipt(groupDir: string, groupId: string, tapes: readonly TapeRecord[]): Promise<void> {
  const rels = ['report.json', 'a/side.json', 'b/side.json', 'a/inventory.json.gz', 'b/inventory.json.gz',
    ...tapes.flatMap(tape => ['a/' + fileOf(tape.id) + '.json.gz', 'b/' + fileOf(tape.id) + '.json.gz'])]
  const files: Record<string, string> = {}
  for (const rel of rels) files[rel] = shaBytes(await readFile(join(groupDir, rel)))
  const record: VerifiedReceipt = {schemaVersion: CHECKPOINT_SCHEMA_VERSION, groupId, files}
  await atomicWriteJson(join(groupDir, 'verified.json'), record)
}

function buildAggregateReport(input: {
  run: RunSpec
  mode: 'single' | 'resume'
  status: 'passed' | 'failed' | 'fault' | 'incomplete'
  stoppedReason: 'deadline' | null
  runtime: RuntimeIdentity | null
  groupingPolicy: GroupPlanPolicy | null
  costumes: number | null
  inventory: string[]
  withheld: Drawn | null
  controlProblem: string | null
  verdicts: Verdict[]
  groups: GroupSummary[]
}): AggregateReport {
  const {run, mode, status, stoppedReason, runtime, groupingPolicy, costumes, inventory, withheld, controlProblem: problem, verdicts, groups} = input
  const requestedTapes = run.tapes.map(tape => tape.id)
  const completedSet = new Set(groups.length
    ? groups.filter(group => group.status === 'verified').flatMap(group => group.tapes)
    : verdicts.map(verdict => verdict.tape))
  const completedTapes = requestedTapes.filter(id => completedSet.has(id))
  const remaining = requestedTapes.filter(id => !completedSet.has(id))
  const completedGroups = groups.filter(group => group.status === 'verified').length
  return {
    schemaVersion: CHECKPOINT_SCHEMA_VERSION,
    mode,
    status,
    stoppedReason,
    deadlineMs: run.deadlineMs,
    runtime,
    groupingPolicy,
    sides: [run.a, run.b].map(side => ({...side.key, path: side.artifact.path, runtime})),
    requestedTapes,
    completedTapes,
    remaining,
    progress: {
      completed: completedTapes.length,
      remaining: remaining.length,
      total: requestedTapes.length,
      completedGroups,
      totalGroups: groups.length,
    },
    costumes,
    inventory,
    withheld,
    controlProblem: problem,
    tapes: verdicts.map(stripVerdictPixels),
    groups,
  }
}

// single non-resume run (supports --reuse-a and --withhold, refuses combining them)
export async function executeSingleRun(
  run: RunSpec,
  driver: ParityDriver,
  reuseADir?: string,
): Promise<{exitCode: number, report: AggregateReport}> {
  if (run.withhold && reuseADir) throw new Error('--withhold requires a fresh run without --reuse-a')
  assertSideSpec(run.a)
  assertSideSpec(run.b)
  const log = driver.log ?? console.log
  let stateA: MutableSideState
  let runRuntime: RuntimeIdentity | null = null
  if (reuseADir) {
    const validated = await revalidateSideCheckpoint({
      sideDir: reuseADir, side: 'a', expectedKey: run.a.key, tapes: run.tapes,
      expectedRuntime: null, requireComplete: true, allowSupersetTapes: true,
    })
    if (!validated) throw new Error(reuseADir + ' holds no finished side a')
    stateA = initMutableSide(reuseADir, run.a, validated)
    runRuntime = validated.runtime
    log('side a reused from ' + reuseADir)
  } else {
    stateA = initMutableSide(join(run.out, 'a'), run.a, null)
  }
  const stateB = initMutableSide(join(run.out, 'b'), run.b, null)
  let withheld: Drawn | null = null
  let bPixels = new Map<string, {pixels: Pixels, pngFile: string, pngSha256: string}>()
  try {
    if (!reuseADir) runRuntime = await executeSideA({run, tapes: run.tapes, stateA, driver, runRuntime})
    const resB = await executeSideB({
      run, groupDir: run.out, tapes: run.tapes, stateA, stateB, driver, runRuntime: runRuntime!,
    })
    runRuntime = resB.runtime
    withheld = resB.withheld
    bPixels = resB.bPixels
  } catch (error) {
    if (error instanceof DeadlineError) {
      const partialVerdicts = collectPartialVerdicts(run, run.tapes, stateA, stateB)
      const inventory = stateA.inventory && stateB.inventory ? compareInventories(stateA.inventory, stateB.inventory) : []
      const hasFailure = inventory.length > 0 || partialVerdicts.some(v => v.differences.length > 0)
      const hasFault = partialVerdicts.some(v => v.faults.length > 0)
      const status = hasFault ? 'fault' : hasFailure ? 'failed' : 'incomplete'
      const exitCode = hasFault ? 2 : hasFailure ? 1 : DEADLINE_EXIT_CODE
      const report = buildAggregateReport({
        run, mode: 'single', status, stoppedReason: 'deadline', runtime: runRuntime, groupingPolicy: null,
        costumes: stateB.inventory?.length ?? null, inventory,
        withheld, controlProblem: null, verdicts: partialVerdicts, groups: [],
      })
      await atomicWriteJson(join(run.out, 'report.json'), report, true)
      return {exitCode, report}
    }
    throw error
  }
  const inventory = compareInventories(stateA.inventory!, stateB.inventory!)
  const verdicts = run.tapes.map(tape => judge(stateA.traces.get(tape.id)!.trace, stateB.traces.get(tape.id)!.trace, tape, run.a.artifact.owners, judgeOptions(run)))
  await capturePairedMismatchFrames({
    run, groupDir: run.out, tapes: run.tapes, verdicts, stateA, stateB, bPixels, driver, runRuntime: runRuntime!,
  })
  const outcome: SemanticOutcome = {verdicts, inventory, costumes: stateB.inventory!.length, withheld}
  const problem = run.withhold ? controlProblem(outcome) : null
  const pass = validateSemanticPass({
    expectedTapeIds: run.tapes.map(tape => tape.id), outcome, withhold: run.withhold, requireZoneCostumes: !run.withhold,
  })
  const status = pass.ok ? 'passed' : pass.exitCode === 1 ? 'failed' : 'fault'
  const report = buildAggregateReport({
    run, mode: 'single', status, stoppedReason: null, runtime: runRuntime, groupingPolicy: null,
    costumes: outcome.costumes, inventory, withheld, controlProblem: problem, verdicts, groups: [],
  })
  await atomicWriteJson(join(run.out, 'report.json'), report, true)
  log('report in ' + run.out)
  if (run.withhold) {
    log(problem ? 'CONTROL FAILED: ' + problem : 'control caught at tick ' + verdicts[0].canvas!.tick)
    return {exitCode: pass.exitCode, report}
  }
  if (pass.exitCode === 2 && !verdicts.some(v => v.zoneCostumes > 0)) {
    throw new Error('No tape drew a zone\'s costume')
  }
  if (pass.exitCode === 2) return {exitCode: 2, report}
  const failed = verdicts.filter(verdict => verdict.differences.length).length
  log(failed || inventory.length ? failed + ' of ' + verdicts.length + ' tapes differ' : verdicts.length + ' tapes match')
  return {exitCode: pass.exitCode, report}
}

function collectPartialVerdicts(run: RunSpec, tapes: readonly TapeRecord[], stateA: MutableSideState, stateB: MutableSideState): Verdict[] {
  const out: Verdict[] = []
  for (const tape of tapes) {
    const a = stateA.traces.get(tape.id), b = stateB.traces.get(tape.id)
    if (a && b) out.push(judge(a.trace, b.trace, tape, run.a.artifact.owners, judgeOptions(run)))
  }
  return out
}

// resumed multi-group run: deterministic duration-aware groups, dual-side atomic checkpoints & aggregate report
export async function executeResumedRun(
  run: RunSpec,
  driver: ParityDriver,
): Promise<{exitCode: number, report: AggregateReport}> {
  if (run.withhold) throw new Error('--resume cannot be combined with --withhold')
  assertSideSpec(run.a)
  assertSideSpec(run.b)
  const log = driver.log ?? console.log
  const policy = run.policy ?? GROUP_PLAN_POLICY
  const planned = planTapeGroups(run.tapes, {
    aLoader: run.a.loader, bLoader: run.b.loader, textures: run.textures, policy,
  })
  const groupsDir = join(run.out, 'groups')
  await mkdir(groupsDir, {recursive: true})

  const groupSummaries: GroupSummary[] = planned.map(group => {
    const id = groupCheckpointId(run.a.key, run.b.key, group.tapes, policy)
    return {
      index: group.index,
      id,
      dir: join('groups', id),
      tapes: group.tapes.map(tape => tape.id),
      totalTicks: group.totalTicks,
      estimatedMs: group.estimatedMs,
      status: 'pending',
      reused: false,
      sideA: {complete: false, completedTapes: [], remainingTapes: group.tapes.map(t => t.id), inventory: false, coldSessions: 0},
      sideB: {complete: false, completedTapes: [], remainingTapes: group.tapes.map(t => t.id), inventory: false, coldSessions: 0},
    }
  })

  let runRuntime: RuntimeIdentity | null = null
  let costumes: number | null = null
  const allInventoryDiffs: string[] = []
  const allVerdicts: Verdict[] = []

  const flushAggregate = async (status: AggregateReport['status'], stoppedReason: 'deadline' | null) => {
    const report = buildAggregateReport({
      run, mode: 'resume', status, stoppedReason, runtime: runRuntime, groupingPolicy: policy,
      costumes, inventory: allInventoryDiffs, withheld: null, controlProblem: null,
      verdicts: allVerdicts, groups: groupSummaries,
    })
    await atomicWriteJson(join(run.out, 'report.json'), report, true)
    return report
  }

  for (let i = 0; i < planned.length; i++) {
    const group = planned[i]
    const summary = groupSummaries[i]
    const groupDir = join(groupsDir, summary.id)
    await mkdir(groupDir, {recursive: true})

    const reused = await revalidateGroupCheckpoint({
      groupDir, groupId: summary.id, run, tapes: group.tapes, expectedRuntime: runRuntime,
    })
    if (reused) {
      runRuntime = adoptRuntime(runRuntime, reused.runtime, run.glMode, 'group ' + (i + 1))
      costumes = reused.costumes
      allVerdicts.push(...reused.verdicts)
      summary.status = 'verified'
      summary.reused = true
      summary.sideA = sideProgress(initMutableSide(join(groupDir, 'a'), run.a, reused.sideA), group.tapes)
      summary.sideB = sideProgress(initMutableSide(join(groupDir, 'b'), run.b, reused.sideB), group.tapes)
      log('Verified saved group ' + (i + 1) + '/' + planned.length + ': ' + summary.tapes.join(', '))
      if (i + 1 < planned.length) await flushAggregate('incomplete', null)
      continue
    }

    const validatedA = await revalidateSideCheckpoint({
      sideDir: join(groupDir, 'a'), side: 'a', expectedKey: run.a.key, tapes: group.tapes, expectedRuntime: runRuntime,
    })
    if (validatedA) runRuntime = adoptRuntime(runRuntime, validatedA.runtime, run.glMode, 'saved side a')
    const validatedB = await revalidateSideCheckpoint({
      sideDir: join(groupDir, 'b'), side: 'b', expectedKey: run.b.key, tapes: group.tapes, expectedRuntime: runRuntime,
    })
    if (validatedB) runRuntime = adoptRuntime(runRuntime, validatedB.runtime, run.glMode, 'saved side b')

    const stateA = initMutableSide(join(groupDir, 'a'), run.a, validatedA)
    const stateB = initMutableSide(join(groupDir, 'b'), run.b, validatedB)
    summary.sideA = sideProgress(stateA, group.tapes)
    summary.sideB = sideProgress(stateB, group.tapes)

    const remainingTotal = run.tapes.length - allVerdicts.length
    log('Group ' + (i + 1) + '/' + planned.length + ' (' + group.tapes.length + ' tapes, ' + group.totalTicks + ' ticks, est ' + seconds(group.estimatedMs) + '); remaining ' + remainingTotal + ' of ' + run.tapes.length)

    let bPixels = new Map<string, {pixels: Pixels, pngFile: string, pngSha256: string}>()
    try {
      runRuntime = await executeSideA({run, tapes: group.tapes, stateA, driver, runRuntime})
      summary.sideA = sideProgress(stateA, group.tapes)
      const resB = await executeSideB({
        run, groupDir, tapes: group.tapes, stateA, stateB, driver, runRuntime,
      })
      runRuntime = resB.runtime
      bPixels = resB.bPixels
      summary.sideA = sideProgress(stateA, group.tapes)
      summary.sideB = sideProgress(stateB, group.tapes)
    } catch (error) {
      if (error instanceof DeadlineError) {
        summary.sideA = sideProgress(stateA, group.tapes)
        summary.sideB = sideProgress(stateB, group.tapes)
        const partial = collectPartialVerdicts(run, group.tapes, stateA, stateB)
        const invDiff = stateA.inventory && stateB.inventory ? compareInventories(stateA.inventory, stateB.inventory) : []
        if (stateB.inventory) costumes = stateB.inventory.length
        const hasFault = partial.some(v => v.faults.length > 0)
        const hasDiff = invDiff.length > 0 || partial.some(v => v.differences.length > 0)
        if (hasFault || hasDiff) {
          allInventoryDiffs.push(...invDiff)
          allVerdicts.push(...partial)
          summary.status = hasFault ? 'fault' : 'failed'
          const report = await flushAggregate(summary.status, 'deadline')
          return {exitCode: hasFault ? 2 : 1, report}
        }
        summary.status = 'incomplete'
        const report = await flushAggregate('incomplete', 'deadline')
        log('Budget reached (' + error.message + '); ' + report.remaining.length + ' tapes remaining')
        return {exitCode: DEADLINE_EXIT_CODE, report}
      }
      throw error
    }

    const inventory = compareInventories(stateA.inventory!, stateB.inventory!)
    const verdicts = group.tapes.map(tape => judge(stateA.traces.get(tape.id)!.trace, stateB.traces.get(tape.id)!.trace, tape, run.a.artifact.owners, judgeOptions(run)))
    await capturePairedMismatchFrames({
      run, groupDir, tapes: group.tapes, verdicts, stateA, stateB, bPixels, driver, runRuntime: runRuntime!,
    })
    const outcome: SemanticOutcome = {verdicts, inventory, costumes: stateB.inventory!.length, withheld: null}
    await atomicWriteJson(join(groupDir, 'report.json'), buildGroupReport(run, runRuntime, outcome, group.tapes), true)
    costumes = outcome.costumes
    allInventoryDiffs.push(...inventory)
    allVerdicts.push(...verdicts)

    const pass = validateSemanticPass({
      expectedTapeIds: group.tapes.map(tape => tape.id), outcome, withhold: false, requireZoneCostumes: false,
    })
    if (!pass.ok) {
      summary.status = pass.exitCode === 1 ? 'failed' : 'fault'
      const report = await flushAggregate(summary.status, null)
      return {exitCode: pass.exitCode, report}
    }
    await writeVerifiedReceipt(groupDir, summary.id, group.tapes)
    summary.status = 'verified'
    if (i + 1 < planned.length) await flushAggregate('incomplete', null)
  }

  const finalOutcome: SemanticOutcome = {
    verdicts: allVerdicts,
    inventory: allInventoryDiffs,
    costumes: costumes ?? 0,
    withheld: null,
  }
  const finalPass = validateSemanticPass({
    expectedTapeIds: run.tapes.map(tape => tape.id),
    outcome: finalOutcome,
    withhold: false,
    requireZoneCostumes: true,
  })
  const finalStatus = finalPass.ok ? 'passed' : finalPass.exitCode === 1 ? 'failed' : 'fault'
  const report = await flushAggregate(finalStatus, null)
  if (!finalPass.ok) {
    if (finalPass.exitCode === 2 && !allVerdicts.some(v => v.zoneCostumes > 0)) {
      throw new Error('No tape drew a zone\'s costume')
    }
    return {exitCode: finalPass.exitCode, report}
  }
  log(run.tapes.length + ' tapes verified across ' + planned.length + ' groups')
  return {exitCode: 0, report}
}
