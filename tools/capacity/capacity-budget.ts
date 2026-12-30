// tools/capacity/capacity-budget.ts
// measure generated workspace budgets, archive budgets, distinct media, lists, static/vm memory & report deltas

import {pairTrials} from './capacity-comparison.ts'
import {lstat, readdir, realpath, stat} from 'node:fs/promises'
import {join, resolve} from 'node:path'
import {setFlagsFromString} from 'node:v8'
import {runInNewContext} from 'node:vm'
import {authoring, media, sha} from '../core/toolkit.mjs'
import {BUILD_LIMITS, COMPILE_LIMITS, RESOURCE_PROFILE, admissionLimitsOf} from '../core/limits.mjs'
import {assetLoad, groupReport, sizeReport} from '../build/size.mjs'
import {pngPixels, textureBytes} from '../core/costs.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {createVanillaVm, loadQuietly} from '../replay/vanilla-vm.ts'
import {
  assertArchiveClones,
  assertReceiptsMatchArchive,
  assertReceiptsMatchWorkspace,
  assertSimulationReceivers,
  assertWorkspaceRelativePath,
  assertZoneReceivers,
  assertZonesMatchTargets,
  hasKnownZonePrefixes,
  loadValidatedReceipts,
  normalizeScratchId,
  parsePositiveIntLiteral,
  readBoundedFile,
  resolveContainedFile,
  type SimulationGuard,
  type SimulationReceiver,
  type ValidatedCompileSourceFile,
  type ValidatedReceipts,
} from './capacity-inputs.ts'
import type {
  ArchiveBudgetReport,
  BudgetEntry,
  BudgetStatus,
  CapacityReport,
  ComparisonReport,
  DistinctMediaSummary,
  ListEntrySummary,
  ListSummary,
  MediaFormatTotals,
  MetricDelta,
  StaticMemorySummary,
  ToolkitAdmissionSummary,
  WorkspaceBudgetReport,
} from './capacity-types.ts'

const WARN_RATIO = 0.8
const SHA256_RE = /^[a-f0-9]{64}$/

// structural zip/encoding failures always fail closed instead of falling through to diagnostic decoding
const CORRUPT_ADMISSION_CODES = new Set([
  'SB3_ARCHIVE_INVALID',
  'SB3_DUPLICATE_ENTRY',
  'SB3_INVALID_ENTRY_PATH',
  'SB3_DIRECTORY_ENTRY',
  'SB3_ENCRYPTED_ENTRY',
  'SB3_COMPRESSION_UNSUPPORTED',
  'SB3_ENTRY_TYPE_UNSUPPORTED',
  'SB3_MULTIDISK_UNSUPPORTED',
  'SB3_ENTRY_NAME_ENCODING_UNSUPPORTED',
  'SB3_PROJECT_JSON_MISSING',
  'SB3_PROJECT_JSON_ENCODING_INVALID',
  'SB3_ENTRY_CRC_MISMATCH',
])

// the compile plan's costs beside the limit each was charged against (the toolkit's workspace-compiler.ts)
const COMPILE_COST_LIMITS: [cost: string, limit: string, unit: BudgetEntry['unit']][] = [
  ['targets', 'maximumTargets', 'count'],
  ['blockRecords', 'maximumBlocks', 'count'],
  ['scriptRoots', 'maximumScripts', 'count'],
  ['declarations', 'maximumDeclarations', 'count'],
  ['costumes', 'maximumCostumes', 'count'],
  ['sounds', 'maximumSounds', 'count'],
  ['runtimeScalarSlots', 'maximumRuntimeScalarSlots', 'count'],
  ['indexedSemanticRecords', 'maximumIndexedSemanticRecords', 'count'],
  ['sourceFiles', 'maximumSourceFiles', 'count'],
  ['preparedAssets', 'maximumPreparedAssets', 'count'],
  ['sourceBytes', 'maximumSourceBytes', 'bytes'],
  ['projectJsonBytes', 'maximumProjectJsonBytes', 'bytes'],
  ['assetBytes', 'maximumAssetBytes', 'bytes'],
  ['sb3Bytes', 'maximumSb3Bytes', 'bytes'],
  ['decodedCostumeBytes', 'maximumDecodedCostumeBytes', 'bytes'],
  ['referencePixels', 'maximumDecodedCostumeBytes', 'pixels'],
]
// workspace-compiler.ts records every limit cost in plan.costs except sourceFiles and preparedAssets (arrays on plan)
const RECORDED_COMPILE_COSTS = new Set(
  COMPILE_COST_LIMITS.map(([cost]) => cost).filter(cost => cost !== 'sourceFiles' && cost !== 'preparedAssets'),
)

function mergeKnownCosts(base: Record<string, number>, extra?: Partial<Record<string, number>>): Record<string, number> {
  if (!extra) return base
  const merged = {...base}
  for (const [key, value] of Object.entries(extra)) {
    if (typeof value !== 'number' || !Number.isFinite(value)) continue
    merged[key] = merged[key] === undefined ? value : Math.max(merged[key], value)
  }
  return merged
}

// derive authoritative or lower-bound compile costs from validated receipts and optional workspace/archive measurements
function knownCompileCosts(
  receipts: ValidatedReceipts,
  extra?: Partial<Record<string, number>>,
): Record<string, number> {
  const {plan} = receipts.compile
  const known: Record<string, number> = {
    sourceFiles: plan.sourceFiles.length,
    sourceBytes: plan.sourceFiles.reduce((sum, file) => sum + file.byteLength, 0),
    sb3Bytes: receipts.settings.inputByteLength,
  }
  if (plan.preparedAssets !== undefined) known.preparedAssets = plan.preparedAssets
  return mergeKnownCosts(known, extra)
}

// only compare like quantities. listItems, for example, is a project total and has no project-wide limit.
function compileOverruns(receipts: ValidatedReceipts, extra?: Partial<Record<string, number>>): BudgetEntry[] {
  const {plan} = receipts.compile
  const known = knownCompileCosts(receipts, extra)
  return COMPILE_COST_LIMITS.flatMap(([cost, limit, unit]) => {
    const configured = plan.limits[limit]
    const recorded = plan.costs[cost]
    const derived = known[cost]
    const observed = recorded === undefined ? derived : derived === undefined ? recorded : Math.max(recorded, derived)
    if (configured === undefined || observed === undefined) return []
    // workspaceEditAdmissionLimitsV2 charges one reference pixel per four decoded bytes
    const ceiling = unit === 'pixels' ? Math.floor(configured / 4) : configured
    return observed > ceiling ? [budgetEntry('compileReceipt.' + cost, observed, ceiling, null, unit)] : []
  })
}

function workspaceCompileCosts(workspace: {
  targets: number
  scripts: number
  procedures: number
  declarations: number
  preparedAssets: number
}): Partial<Record<string, number>> {
  const scriptRoots = workspace.scripts + workspace.procedures
  return {
    targets: workspace.targets,
    scriptRoots,
    declarations: workspace.declarations,
    preparedAssets: workspace.preparedAssets,
    indexedSemanticRecords: workspace.targets + workspace.declarations + scriptRoots,
  }
}

// derive compile-cost bounds from archive counts; final json/sb3 bytes only match compiled bytes when hashes are identical
function archiveCompileCosts(
  receipts: ValidatedReceipts,
  archive: {
    archiveBytes: number
    projectJsonBytes: number
    counts: {
      targets: number
      blockRecords: number
      scriptRoots: number
      declarations: number
      comments: number
      costumes: number
      sounds: number
      runtimeScalarSlots: number
      indexedSemanticRecords: number
      assetBytes: number
      decodedCostumeBytes: number
      referencePixels: number
    }
  },
): Partial<Record<string, number>> {
  const identicalToCompiled = receipts.finalSha256 === receipts.compile.sha256
  const {counts} = archive
  return {
    targets: counts.targets,
    blockRecords: counts.blockRecords,
    scriptRoots: counts.scriptRoots,
    declarations: counts.declarations,
    costumes: counts.costumes,
    sounds: counts.sounds,
    runtimeScalarSlots: counts.runtimeScalarSlots,
    // settings can add comments without removing non-comment records, so subtracting comments stays a sound lower bound
    indexedSemanticRecords: identicalToCompiled
      ? counts.indexedSemanticRecords
      : Math.max(0, counts.indexedSemanticRecords - counts.comments),
    ...(identicalToCompiled ? {projectJsonBytes: archive.projectJsonBytes, sb3Bytes: archive.archiveBytes} : {}),
    assetBytes: counts.assetBytes,
    decodedCostumeBytes: counts.decodedCostumeBytes,
    referencePixels: counts.referencePixels,
  }
}

// report missing compile limits or missing/understated compile receipt costs so gaps stay explicit in missingEvidence
export function compileEvidenceNotes(
  receipts: ValidatedReceipts | null,
  workspace: WorkspaceBudgetReport | null,
  archive: ArchiveBudgetReport | null,
): string[] {
  if (!receipts) return []
  let known = knownCompileCosts(receipts)
  if (workspace) known = mergeKnownCosts(known, workspaceCompileCosts(workspace))
  if (archive) known = mergeKnownCosts(known, archiveCompileCosts(receipts, archive))
  const {plan} = receipts.compile
  const missingLimits = new Set<string>()
  const missingCosts: string[] = []
  const omittedCosts: string[] = []
  const understatedCosts: string[] = []
  for (const [cost, limit] of COMPILE_COST_LIMITS) {
    if (plan.limits[limit] === undefined) missingLimits.add(limit)
    const recorded = plan.costs[cost]
    const derived = known[cost]
    if (recorded === undefined && derived === undefined) missingCosts.push(cost)
    else if (recorded === undefined && RECORDED_COMPILE_COSTS.has(cost)) omittedCosts.push(cost)
    else if (recorded !== undefined && derived !== undefined && recorded < derived) understatedCosts.push(cost)
  }
  return [
    ...(missingLimits.size ? [`compile receipt limits (missing ${[...missingLimits].join(', ')})`] : []),
    ...(missingCosts.length ? [`compile receipt costs (missing ${missingCosts.join(', ')})`] : []),
    ...(omittedCosts.length ? [`compile receipt costs (omitted from plan.costs: ${omittedCosts.join(', ')})`] : []),
    ...(understatedCosts.length ? [`compile receipt costs (understated in plan.costs: ${understatedCosts.join(', ')})`] : []),
  ]
}

export interface CapacityReadLimits {
  maxArchiveBytes: number
  maxEntries: number
  maxProjectJsonBytes: number
  maxAssetBytes: number
  maxTotalAssetBytes: number
  maxJsonNodes: number
  maxJsonDepth: number
  maxWorkspaceManifestBytes: number
  maxWorkspaceSourceFiles: number
  maxWorkspaceSourceFileBytes: number
  maxWorkspaceTotalSourceBytes: number
}

// protective decode caps separate from BUILD_LIMITS/COMPILE_LIMITS so trusted over-budget builds still yield diagnostics
export const CAPACITY_READ_LIMITS: Readonly<CapacityReadLimits> = Object.freeze({
  maxArchiveBytes: BUILD_LIMITS.sb3Bytes * 2,
  maxEntries: BUILD_LIMITS.entries * 2,
  maxProjectJsonBytes: BUILD_LIMITS.projectJsonBytes * 2,
  maxAssetBytes: BUILD_LIMITS.bytesPerAsset * 2,
  maxTotalAssetBytes: BUILD_LIMITS.assetBytes * 2,
  maxJsonNodes: BUILD_LIMITS.jsonNodes * 2,
  maxJsonDepth: 256,
  maxWorkspaceManifestBytes: 512 * 1024 * 1024,
  maxWorkspaceSourceFiles: COMPILE_LIMITS.maximumSourceFiles * 2,
  maxWorkspaceSourceFileBytes: BUILD_LIMITS.sb3Bytes * 2,
  maxWorkspaceTotalSourceBytes: COMPILE_LIMITS.maximumSourceBytes * 2,
})

export interface MeasureWorkspaceOptions {
  validatedReceipts?: ValidatedReceipts | null
  readLimits?: Partial<CapacityReadLimits>
}

export interface MeasureArchiveOptions {
  workspaceMeasured?: boolean
  workspaceCompileMetrics?: ReadonlySet<string>
  workspaceCompileObserved?: ReadonlyMap<string, number>
  receiptsDir?: string | null
  runAdmission?: boolean
  measureVmHeap?: boolean
  archiveBytes?: Buffer
  validatedReceipts?: ValidatedReceipts | null
  readLimits?: Partial<CapacityReadLimits>
}

function resolveReadLimits(overrides?: Partial<CapacityReadLimits>): CapacityReadLimits {
  if (!overrides) return CAPACITY_READ_LIMITS
  const resolved: Record<string, number> = {...CAPACITY_READ_LIMITS}
  for (const [key, value] of Object.entries(overrides)) {
    if (value === undefined) continue
    if (!Object.hasOwn(resolved, key)) throw new RangeError('Unknown capacity read limit: ' + key)
    if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 1) {
      throw new RangeError(`Capacity read limit ${key} must be a positive safe integer`)
    }
    resolved[key] = value
  }
  return resolved as unknown as CapacityReadLimits
}

let exposedGc: (() => void) | null = null

// lazily expose v8 gc for deterministic node scratch-vm heap accounting
function getGc(): () => void {
  if (!exposedGc) {
    setFlagsFromString('--expose-gc')
    exposedGc = runInNewContext('gc') as () => void
  }
  return exposedGc
}

export function budgetEntry(
  metric: string,
  observed: number,
  limit: number | null,
  hardLimit: number | null,
  unit: BudgetEntry['unit'],
): BudgetEntry {
  if (typeof observed !== 'number' || !Number.isFinite(observed) || observed < 0) {
    throw new RangeError(
      `Budget metric ${metric} observed value must be a finite non-negative number (got ${String(observed)})`,
    )
  }
  if (limit !== null && (typeof limit !== 'number' || !Number.isFinite(limit) || limit < 0)) {
    throw new RangeError(
      `Budget metric ${metric} limit must be null or a finite non-negative number (got ${String(limit)})`,
    )
  }
  if (hardLimit !== null && (typeof hardLimit !== 'number' || !Number.isFinite(hardLimit) || hardLimit < 0)) {
    throw new RangeError(
      `Budget metric ${metric} hardLimit must be null or a finite non-negative number (got ${String(hardLimit)})`,
    )
  }
  const effective = limit ?? hardLimit
  const ratio = effective !== null && effective > 0 ? observed / effective : null
  const headroom = effective !== null ? effective - observed : null
  let status: BudgetStatus = 'ok'
  if (effective !== null && observed > effective) status = 'over'
  else if (hardLimit !== null && observed > hardLimit) status = 'over'
  else if (ratio !== null && ratio >= WARN_RATIO) status = 'warn'
  return {metric, observed, limit, hardLimit, ratio, headroom, unit, status}
}

// walk a directory recursively without following symlinks to sum file count and byte size on disk
async function directoryFootprint(dir: string): Promise<{files: number; bytes: number}> {
  let files = 0
  let bytes = 0
  const stack = [dir]
  while (stack.length > 0) {
    const current = stack.pop()!
    const entries = await readdir(current, {withFileTypes: true})
    for (const entry of entries) {
      if (entry.isSymbolicLink()) continue
      const full = join(current, entry.name)
      if (entry.isDirectory()) stack.push(full)
      else if (entry.isFile()) {
        const info = await lstat(full)
        if (info.isFile()) {
          files++
          bytes += info.size
        }
      }
    }
  }
  return {files, bytes}
}

// check container width, node count and depth before materializing diagnostic and workspace data
function parseBoundedJson(bytes: Uint8Array | string, limits: CapacityReadLimits) {
  return media.scanStrictJson(bytes, {
    maxNodes: limits.maxJsonNodes,
    maxDepth: limits.maxJsonDepth,
    maxMembersPerContainer: BUILD_LIMITS.membersPerContainer * 2,
  }).value
}

// traverse one branch at a time, with stack space bounded by the checked depth
function scanJsonTree(
  root: unknown,
  limits: Pick<CapacityReadLimits, 'maxJsonNodes' | 'maxJsonDepth'> = CAPACITY_READ_LIMITS,
): {
  nodes: number
  depth: number
  maxMembers: number
  maxStringCodeUnits: number
} {
  let nodes = 0
  let maxDepth = 0
  let maxMembers = 0
  let maxStringCodeUnits = 0
  function visit(value: unknown, depth: number) {
    if (++nodes > limits.maxJsonNodes) throw new Error(`JSON tree exceeds read limit of ${limits.maxJsonNodes} nodes`)
    if (typeof value === 'string') maxStringCodeUnits = Math.max(maxStringCodeUnits, value.length)
    if (value === null || typeof value !== 'object') return
    const nextDepth = depth + 1
    if (nextDepth > limits.maxJsonDepth) throw new Error(`JSON tree exceeds read limit of depth ${limits.maxJsonDepth}`)
    maxDepth = Math.max(maxDepth, nextDepth)
    if (Array.isArray(value)) {
      maxMembers = Math.max(maxMembers, value.length)
      for (const item of value) visit(item, nextDepth)
    } else {
      let members = 0
      for (const key in value) {
        if (!Object.hasOwn(value, key)) continue
        members++
        maxStringCodeUnits = Math.max(maxStringCodeUnits, key.length)
        visit((value as Record<string, unknown>)[key], nextDepth)
      }
      maxMembers = Math.max(maxMembers, members)
    }
  }
  visit(root, 0)
  return {nodes, depth: maxDepth, maxMembers, maxStringCodeUnits}
}

// combine toolkit jsonMetrics (nodes & maximumDepth) with scanned container/string maxima and reject non-finite fields
export function resolveArchiveJsonScan(
  project: unknown,
  admittedJsonMetrics: Record<string, unknown> | null | undefined,
  readLimits: Pick<CapacityReadLimits, 'maxJsonNodes' | 'maxJsonDepth'> = CAPACITY_READ_LIMITS,
): {
  nodes: number
  depth: number
  maxMembers: number
  maxStringCodeUnits: number
} {
  const scanned = scanJsonTree(project, readLimits)
  const result = admittedJsonMetrics
    ? {
        nodes: admittedJsonMetrics.nodes as number,
        depth: admittedJsonMetrics.maximumDepth as number,
        maxMembers: scanned.maxMembers,
        maxStringCodeUnits: scanned.maxStringCodeUnits,
      }
    : scanned
  for (const [field, value] of Object.entries(result)) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
      throw new RangeError(`Archive JSON metric ${field} must be a finite non-negative number (got ${String(value)})`)
    }
  }
  return result
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

// validate manifest targets & collect script/procedure/declaration totals and normalized relative source paths
function summarizeWorkspaceTargets(targets: unknown[]) {
  let scripts = 0
  let procedures = 0
  let declarations = 0
  let variableDeclarations = 0
  let listDeclarations = 0
  let broadcastDeclarations = 0
  let maxListItems = 0
  let maxList: {target: string; list: string; items: number} | null = null
  let stageCount = 0
  const sourcePaths = new Set<string>()
  const targetNames: string[] = []
  const scriptOwners = new Map<string, {name: string; isStage: boolean}[]>()
  const broadcasts = new Map<string, string>()
  const stageZoneIndexIds: string[] = []
  const stageAllDeclIds: {kind: string; id: string; name: unknown}[] = []
  const spriteDecls: {targetName: string; kind: string; id: unknown; name: unknown}[] = []

  for (const [ti, rawTarget] of targets.entries()) {
    if (!isPlainObject(rawTarget)) throw new Error(`workspace manifest targets[${ti}] must be an object`)
    if (rawTarget.kind !== 'stage' && rawTarget.kind !== 'sprite') {
      throw new Error(`workspace manifest targets[${ti}].kind must be "stage" or "sprite"`)
    }
    const isStage = rawTarget.kind === 'stage'
    if (isStage) stageCount++
    const targetName = typeof rawTarget.name === 'string' && rawTarget.name.length > 0 ? rawTarget.name : null
    if (!targetName) throw new Error(`workspace manifest targets[${ti}].name must be a non-empty string`)
    targetNames.push(targetName)

    if (rawTarget.scripts !== undefined && !Array.isArray(rawTarget.scripts)) {
      throw new Error(`workspace manifest targets[${ti}].scripts must be an array`)
    }
    for (const [si, script] of ((rawTarget.scripts as unknown[]) ?? []).entries()) {
      if (!isPlainObject(script)) throw new Error(`workspace manifest targets[${ti}].scripts[${si}] must be an object`)
      scripts++
      const path = assertWorkspaceRelativePath(script.path, `targets[${ti}].scripts[${si}].path`)
      sourcePaths.add(path)
      const owners = scriptOwners.get(path) ?? []
      owners.push({name: targetName, isStage})
      scriptOwners.set(path, owners)
    }

    if (rawTarget.procedures !== undefined && !Array.isArray(rawTarget.procedures)) {
      throw new Error(`workspace manifest targets[${ti}].procedures must be an array`)
    }
    for (const [pi, proc] of ((rawTarget.procedures as unknown[]) ?? []).entries()) {
      if (!isPlainObject(proc)) throw new Error(`workspace manifest targets[${ti}].procedures[${pi}] must be an object`)
      procedures++
      sourcePaths.add(assertWorkspaceRelativePath(proc.path, `targets[${ti}].procedures[${pi}].path`))
    }

    if (rawTarget.declarations !== undefined && !Array.isArray(rawTarget.declarations)) {
      throw new Error(`workspace manifest targets[${ti}].declarations must be an array`)
    }
    for (const [di, decl] of ((rawTarget.declarations as unknown[]) ?? []).entries()) {
      if (!isPlainObject(decl)) throw new Error(`workspace manifest targets[${ti}].declarations[${di}] must be an object`)
      declarations++
      if (decl.kind === 'variable') {
        variableDeclarations++
        if (isStage && typeof decl.id === 'string') {
          stageAllDeclIds.push({kind: 'variable', id: decl.id, name: decl.name})
          if (decl.name === 's3k_zone_index') stageZoneIndexIds.push(decl.id)
        } else if (!isStage) {
          spriteDecls.push({targetName, kind: 'variable', id: decl.id, name: decl.name})
        }
      } else if (decl.kind === 'broadcast') {
        broadcastDeclarations++
        if (isStage && typeof decl.id === 'string') {
          stageAllDeclIds.push({kind: 'broadcast', id: decl.id, name: decl.name})
          if (typeof decl.name === 'string') broadcasts.set(decl.id, decl.name)
        } else if (!isStage) {
          spriteDecls.push({targetName, kind: 'broadcast', id: decl.id, name: decl.name})
        }
      } else if (decl.kind === 'list') {
        listDeclarations++
        if (isStage && typeof decl.id === 'string') {
          stageAllDeclIds.push({kind: 'list', id: decl.id, name: decl.name})
        } else if (!isStage) {
          spriteDecls.push({targetName, kind: 'list', id: decl.id, name: decl.name})
        }
        if (decl.initialItems !== undefined && !Array.isArray(decl.initialItems)) {
          throw new Error(`workspace manifest targets[${ti}].declarations[${di}].initialItems must be an array`)
        }
        const items = Array.isArray(decl.initialItems) ? decl.initialItems.length : 0
        if (items > maxListItems) {
          maxListItems = items
          maxList = {target: targetName, list: String(decl.name ?? decl.id ?? ''), items}
        }
      } else {
        throw new Error(`workspace manifest targets[${ti}].declarations[${di}].kind is unsupported: ${String(decl.kind)}`)
      }
    }
  }
  if (stageCount !== 1) throw new Error(`workspace manifest must declare exactly one stage target (got ${stageCount})`)
  const stageZoneNormIds = new Set(stageZoneIndexIds.map(id => normalizeScratchId(id)))
  const stageZoneIndexAmbiguous =
    stageZoneIndexIds.length !== 1 ||
    stageAllDeclIds.filter(entry => stageZoneNormIds.has(normalizeScratchId(entry.id))).length > 1
  const localZoneIndexShadows = new Set<string>()
  for (const entry of spriteDecls) {
    if ((entry.kind === 'variable' && entry.name === 's3k_zone_index') ||
        (typeof entry.id === 'string' && stageZoneNormIds.has(normalizeScratchId(entry.id)))) {
      localZoneIndexShadows.add(entry.targetName)
    }
  }
  return {
    scripts,
    procedures,
    declarations,
    variableDeclarations,
    listDeclarations,
    broadcastDeclarations,
    maxListItems,
    maxList,
    targetNames,
    scriptOwners,
    broadcasts,
    stageZoneIndexIds,
    stageZoneIndexAmbiguous,
    localZoneIndexShadows,
    sourcePaths,
  }
}

function workspaceNodeEntries(raw: unknown): Record<string, unknown>[] | null {
  if (raw === undefined) return []
  if (!Array.isArray(raw)) return null
  const out: Record<string, unknown>[] = []
  for (const item of raw) {
    if (!isPlainObject(item) || typeof item.name !== 'string') return null
    out.push(item)
  }
  return out
}

function workspaceDeclId(value: unknown): string | null {
  if (!isPlainObject(value) || value.valueKind !== 'entity' || !isPlainObject(value.value)) return null
  return value.value.entityKind === 'declaration' && typeof value.value.id === 'string' ? value.value.id : null
}

function isWorkspaceZoneIndexOperand(value: unknown, stageZoneIndexId: string): boolean {
  if (!isPlainObject(value) || value.valueKind !== 'block' || !isPlainObject(value.value)) return false
  const node = value.value
  if (node.nodeKind !== 'ordinary' || node.opcode !== 'data_variable') return false
  const inputs = workspaceNodeEntries(node.inputs)
  const fields = workspaceNodeEntries(node.fields)
  if (!inputs || inputs.length !== 0 || !fields || fields.length !== 1 || fields[0].name !== 'VARIABLE') return false
  return workspaceDeclId(fields[0].value) === stageZoneIndexId
}

function readWorkspaceGuardLiteral(value: unknown): number | null {
  if (!isPlainObject(value) || value.valueKind !== 'literal') return null
  return parsePositiveIntLiteral(value.value)
}

function readWorkspaceZoneLiveCondition(value: unknown, stageZoneIndexId: string | null): number | null {
  if (!stageZoneIndexId || !isPlainObject(value) || value.valueKind !== 'block' || !isPlainObject(value.value)) return null
  const node = value.value
  if (node.nodeKind !== 'ordinary' || node.opcode !== 'operator_equals') return null
  const fields = workspaceNodeEntries(node.fields)
  const inputs = workspaceNodeEntries(node.inputs)
  if (!fields || fields.length !== 0 || !inputs || inputs.length !== 2) return null
  const byName = new Map(inputs.map(entry => [entry.name as string, entry.value]))
  if (byName.size !== 2 || !byName.has('OPERAND1') || !byName.has('OPERAND2')) return null
  const op1 = byName.get('OPERAND1')
  const op2 = byName.get('OPERAND2')
  if (isWorkspaceZoneIndexOperand(op1, stageZoneIndexId)) return readWorkspaceGuardLiteral(op2)
  if (isWorkspaceZoneIndexOperand(op2, stageZoneIndexId)) return readWorkspaceGuardLiteral(op1)
  return null
}

function workspaceSingleStatement(value: unknown): Record<string, unknown> | null {
  if (!isPlainObject(value) || value.valueKind !== 'statementSequence' || !isPlainObject(value.value)) return null
  const blocks = value.value.blocks
  if (!Array.isArray(blocks) || blocks.length !== 1 || !isPlainObject(blocks[0])) return null
  return blocks[0]
}

function readWorkspaceBroadcastStmt(stmt: Record<string, unknown> | null, broadcasts: Map<string, string>): string | null {
  if (!stmt || stmt.nodeKind !== 'ordinary' || stmt.opcode !== 'event_broadcast') return null
  const fields = workspaceNodeEntries(stmt.fields)
  const inputs = workspaceNodeEntries(stmt.inputs)
  if (!fields || fields.length !== 0 || !inputs || inputs.length !== 1 || inputs[0].name !== 'BROADCAST_INPUT') return null
  const id = workspaceDeclId(inputs[0].value)
  return id ? broadcasts.get(id) ?? null : null
}

function isWorkspaceStopOtherScripts(stmt: Record<string, unknown> | null): boolean {
  if (!stmt || stmt.nodeKind !== 'ordinary' || stmt.opcode !== 'control_stop') return false
  const inputs = workspaceNodeEntries(stmt.inputs)
  const fields = workspaceNodeEntries(stmt.fields)
  if (!inputs || inputs.length !== 0 || !fields || fields.length !== 1 || fields[0].name !== 'STOP_OPTION') return false
  const val = fields[0].value
  return isPlainObject(val) && (val.valueKind === 'enum' || val.valueKind === 'text') &&
    val.value === 'other scripts in sprite'
}

// parse engine/game.py _zone_entry or _scripts s3k_clock guard from a workspace v2 script json
function readWorkspaceGuard(
  body: unknown,
  kind: 'entry' | 'clock',
  broadcasts: Map<string, string>,
  stageZoneIndexId: string | null,
): SimulationGuard | null {
  if (!isPlainObject(body) || !Array.isArray(body.blocks) || body.blocks.length !== 1 || !isPlainObject(body.blocks[0])) {
    return null
  }
  const stmt = body.blocks[0]
  if (stmt.nodeKind !== 'ordinary' || stmt.opcode !== (kind === 'entry' ? 'control_if_else' : 'control_if')) return null
  const fields = workspaceNodeEntries(stmt.fields)
  const inputs = workspaceNodeEntries(stmt.inputs)
  if (!fields || fields.length !== 0 || !inputs || inputs.length !== (kind === 'entry' ? 3 : 2)) return null
  const byName = new Map(inputs.map(entry => [entry.name as string, entry.value]))
  const position = readWorkspaceZoneLiveCondition(byName.get('CONDITION'), stageZoneIndexId)
  const message = readWorkspaceBroadcastStmt(workspaceSingleStatement(byName.get('SUBSTACK')), broadcasts)
  if (position === null || !message) return null
  if (kind === 'entry') {
    if (!isWorkspaceStopOtherScripts(workspaceSingleStatement(byName.get('SUBSTACK2')))) return null
    return {position, message}
  }
  return message.endsWith(':s3k_clock_start') ? {position, message} : null
}

function workspaceFlagReferencesClock(body: unknown, broadcasts: Map<string, string>): boolean {
  if (!isPlainObject(body) || !Array.isArray(body.blocks) || !isPlainObject(body.blocks[0])) return false
  const first = body.blocks[0]
  const sendsClock = (stmt: Record<string, unknown> | null): boolean => {
    if (!stmt || stmt.nodeKind !== 'ordinary' ||
        (stmt.opcode !== 'event_broadcast' && stmt.opcode !== 'event_broadcastandwait')) {
      return false
    }
    const inputs = workspaceNodeEntries(stmt.inputs)
    const id = inputs ? workspaceDeclId(inputs.find(entry => entry.name === 'BROADCAST_INPUT')?.value) : null
    const msg = id ? broadcasts.get(id)?.toLowerCase() : null
    return msg === 's3k_clock_start' || Boolean(msg?.endsWith(':s3k_clock_start')) ||
      msg === 's3k_zone_start' || Boolean(msg?.endsWith(':s3k_zone_start'))
  }
  if (sendsClock(first)) return true
  if (first.opcode !== 'control_if' && first.opcode !== 'control_if_else') return false
  const inputs = workspaceNodeEntries(first.inputs)
  if (!inputs) return false
  const byName = new Map(inputs.map(entry => [entry.name as string, entry.value]))
  return sendsClock(workspaceSingleStatement(byName.get('SUBSTACK'))) ||
    sendsClock(workspaceSingleStatement(byName.get('SUBSTACK2')))
}

function isWorkspaceStatementBlock(block: unknown): boolean {
  if (!isPlainObject(block)) return false
  if (block.nodeKind === 'ordinary') return typeof block.opcode === 'string' && block.opcode.length > 0
  if (block.nodeKind === 'procedureCall') return typeof block.procedureId === 'string' && block.procedureId.length > 0
  return false
}

function hasWorkspaceReceiverBody(body: unknown): boolean {
  return isPlainObject(body) && Array.isArray(body.blocks) && body.blocks.length > 0 &&
    body.blocks.every(isWorkspaceStatementBlock)
}

// resolve a workspace script hat and its zone/clock selection guard against the stage declarations
function workspaceSimulationReceiver(
  source: unknown,
  owner: {name: string; isStage: boolean},
  broadcasts: Map<string, string>,
  stageZoneIndexId: string | null,
  shadowed: boolean,
): SimulationReceiver | null {
  if (!isPlainObject(source) || source.kind !== 'script' || !isPlainObject(source.root)) return null
  const {hat, rootKind, body} = source.root
  if (rootKind !== 'eventScript' || !isPlainObject(hat)) return null
  if (hat.opcode === 'event_whenbroadcastreceived') {
    const fields = workspaceNodeEntries(hat.fields)
    const inputs = workspaceNodeEntries(hat.inputs)
    const declId = fields ? workspaceDeclId(fields.find(entry => entry.name === 'BROADCAST_OPTION')?.value) : null
    const message = declId ? broadcasts.get(declId) : undefined
    if (!message) return null
    const lower = message.toLowerCase()
    const isZoneMsg =
      lower === 's3k_zone_enter' ||
      lower === 's3k_zone_start' ||
      lower === 's3k_clock_start' ||
      lower.endsWith(':s3k_zone_start') ||
      lower.endsWith(':s3k_clock_start')
    if (!isZoneMsg) return null
    if (owner.isStage) throw new Error(`Unexpected stage workspace zone receiver "${message}"`)
    if (message !== lower || hat.nodeKind !== 'ordinary' || !inputs || inputs.length !== 0 || !fields || fields.length !== 1) {
      throw new Error(`Malformed workspace zone receiver "${message}" on ${owner.name}`)
    }
    if (shadowed) throw new Error(`Local s3k_zone_index shadows stage guard on ${owner.name}`)
    if (message === 's3k_zone_enter') {
      return {name: owner.name, message, kind: 'entry', guard: readWorkspaceGuard(body, 'entry', broadcasts, stageZoneIndexId)}
    }
    if (message === 's3k_zone_start' || message.endsWith(':s3k_zone_start')) {
      const hasBody = hasWorkspaceReceiverBody(body)
      if (!hasBody) throw new Error(`Malformed workspace zone receiver "${message}" on ${owner.name}: missing body`)
      return {name: owner.name, message, kind: 'start', hasBody}
    }
    const hasBody = hasWorkspaceReceiverBody(body)
    if (!hasBody) throw new Error(`Malformed workspace zone receiver "${message}" on ${owner.name}: missing body`)
    return {name: owner.name, message, kind: 'clockStart', hasBody}
  }
  if (hat.opcode === 'event_whenflagclicked') {
    const fields = workspaceNodeEntries(hat.fields)
    const inputs = workspaceNodeEntries(hat.inputs)
    const cleanHat = hat.nodeKind === 'ordinary' && Boolean(fields && fields.length === 0 && inputs && inputs.length === 0)
    const guard = cleanHat && !owner.isStage && !shadowed ? readWorkspaceGuard(body, 'clock', broadcasts, stageZoneIndexId) : null
    if (guard || workspaceFlagReferencesClock(body, broadcasts) || /Simulation$/i.test(owner.name)) {
      if (owner.isStage) throw new Error('Unexpected stage workspace simulation clock flag')
      if (shadowed) throw new Error(`Local s3k_zone_index shadows stage guard on ${owner.name}`)
      if (!cleanHat) throw new Error(`Malformed workspace simulation clock flag on ${owner.name}`)
      return {name: owner.name, message: 'event_whenflagclicked', kind: 'clock', guard}
    }
  }
  return null
}

// inspect a generated workspace directory (scratch-workspace.json, baseline.sb3, editorSourcePath & target source files)
export async function measureWorkspace(
  workspaceDirInput: string,
  receiptsDirInput?: string | null,
  options: MeasureWorkspaceOptions = {},
): Promise<WorkspaceBudgetReport> {
  const readLimits = resolveReadLimits(options.readLimits)
  const workspaceDir = resolve(workspaceDirInput)
  let physicalWorkspaceDir: string
  try {
    physicalWorkspaceDir = await realpath(workspaceDir)
  } catch (error: any) {
    throw new Error(`Workspace directory is missing or unreadable (${error?.code ?? 'error'}): ${workspaceDir}`)
  }
  if (!(await stat(physicalWorkspaceDir)).isDirectory()) {
    throw new Error(`Workspace path must be a directory: ${workspaceDir}`)
  }

  const manifestFile = await resolveContainedFile(
    workspaceDir,
    physicalWorkspaceDir,
    'scratch-workspace.json',
    'workspace manifest',
  )
  const manifestBuf = await readBoundedFile(
    manifestFile.physical,
    readLimits.maxWorkspaceManifestBytes,
    'workspace manifest',
  )
  const manifestBytes = manifestBuf.byteLength
  let manifest: Record<string, unknown>
  try {
    const parsed = parseBoundedJson(manifestBuf, readLimits)
    if (!isPlainObject(parsed)) throw new Error('expected JSON object')
    manifest = parsed
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    throw new Error(`Malformed workspace manifest (${manifestFile.resolved}): ${message}`)
  }
  if (manifest.schemaVersion !== 2) {
    throw new Error(`Unsupported workspace manifest schemaVersion ${String(manifest.schemaVersion)} (expected 2)`)
  }
  if (!Array.isArray(manifest.targets) || manifest.targets.length === 0) {
    throw new Error(`Workspace manifest is missing required non-empty targets array: ${manifestFile.resolved}`)
  }
  if (!isPlainObject(manifest.baseline)) {
    throw new Error(`Workspace manifest is missing required baseline object: ${manifestFile.resolved}`)
  }
  const baselineKind = manifest.baseline.kind
  if (baselineKind !== 'selectedProject' && baselineKind !== 'greenfield') {
    throw new Error(`Unsupported workspace baseline kind: ${String(baselineKind)}`)
  }

  let baselineRelPath: string | null = null
  let expectedBaselineSha256: string | null = null
  if (baselineKind === 'selectedProject') {
    baselineRelPath = assertWorkspaceRelativePath(manifest.baseline.path, 'workspace/baseline/path')
    if (
      typeof manifest.baseline.expectedArtifactSha256 !== 'string' ||
      !SHA256_RE.test(manifest.baseline.expectedArtifactSha256)
    ) {
      throw new Error('workspace/baseline/expectedArtifactSha256 must be a 64-character lowercase SHA-256')
    }
    expectedBaselineSha256 = manifest.baseline.expectedArtifactSha256
  } else if (manifest.baseline.path !== undefined) {
    throw new Error('greenfield workspace baseline must not declare baseline.path')
  }

  const summary = summarizeWorkspaceTargets(manifest.targets)
  const manifestScan = scanJsonTree(manifest, readLimits)
  let maxStringCodeUnits = manifestScan.maxStringCodeUnits

  // collect every source file charged by workspace-compiler.ts (baseline, scripts, procedures, editorSourcePath & assets)
  const sourcePathSet = new Set<string>(summary.sourcePaths)
  if (baselineRelPath) sourcePathSet.add(baselineRelPath)
  if (manifest.editorSourcePath !== undefined) {
    sourcePathSet.add(assertWorkspaceRelativePath(manifest.editorSourcePath, 'workspace/editorSourcePath'))
  }
  for (const key of ['assetManifestPaths', 'clipManifestPaths'] as const) {
    if (manifest[key] === undefined) continue
    if (!Array.isArray(manifest[key])) throw new Error(`workspace/${key} must be an array`)
    for (const [idx, rel] of manifest[key].entries()) {
      sourcePathSet.add(assertWorkspaceRelativePath(rel, `workspace/${key}[${idx}]`))
    }
  }
  let preparedAssets = 0
  if (manifest.assets !== undefined) {
    if (!Array.isArray(manifest.assets)) throw new Error('workspace/assets must be an array')
    for (const [idx, asset] of manifest.assets.entries()) {
      if (!isPlainObject(asset)) throw new Error(`workspace/assets[${idx}] must be an object`)
      if (asset.kind === 'costumeSheet') {
        if (!Array.isArray(asset.frames)) throw new Error(`workspace/assets[${idx}].frames must be an array`)
        preparedAssets += asset.frames.length
      } else {
        preparedAssets++
      }
      if (asset.source !== undefined) {
        if (!isPlainObject(asset.source)) throw new Error(`workspace/assets[${idx}].source must be an object`)
        sourcePathSet.add(assertWorkspaceRelativePath(asset.source.path, `workspace/assets[${idx}].source.path`))
      }
    }
  }

  const sourcePaths = [...sourcePathSet].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))
  if (sourcePaths.length > readLimits.maxWorkspaceSourceFiles) {
    throw new Error(
      `Workspace declares ${sourcePaths.length} source files, exceeding read limit of ${readLimits.maxWorkspaceSourceFiles}`,
    )
  }

  let baselinePath: string | null = null
  let baselineBytes = 0
  let baselineSha256: string | null = null
  let sourceFiles = 0
  let sourceBytes = 0
  let largestSourceFile: {path: string; bytes: number} | null = null
  const measuredSourceFiles: ValidatedCompileSourceFile[] = []
  const scriptSources: {owner: {name: string; isStage: boolean}; source: unknown}[] = []

  for (const relPath of sourcePaths) {
    const file = await resolveContainedFile(workspaceDir, physicalWorkspaceDir, relPath, `workspace source ${relPath}`)
    if (file.size > readLimits.maxWorkspaceSourceFileBytes) {
      throw new Error(
        `Workspace source ${relPath} (${file.size} bytes) exceeds read limit of ${readLimits.maxWorkspaceSourceFileBytes} bytes`,
      )
    }
    if (sourceBytes + file.size > readLimits.maxWorkspaceTotalSourceBytes) {
      throw new Error(
        `Workspace total source bytes exceed read limit of ${readLimits.maxWorkspaceTotalSourceBytes} bytes at ${relPath}`,
      )
    }
    const buf = await readBoundedFile(file.physical, readLimits.maxWorkspaceSourceFileBytes, `workspace source ${relPath}`)
    if (sourceBytes + buf.byteLength > readLimits.maxWorkspaceTotalSourceBytes) {
      throw new Error(
        `Workspace total source bytes exceed read limit of ${readLimits.maxWorkspaceTotalSourceBytes} bytes at ${relPath}`,
      )
    }
    const fileSha = sha(buf)
    sourceFiles++
    sourceBytes += buf.byteLength
    if (!largestSourceFile || buf.byteLength > largestSourceFile.bytes) {
      largestSourceFile = {path: relPath, bytes: buf.byteLength}
    }
    measuredSourceFiles.push({path: relPath, sha256: fileSha, byteLength: buf.byteLength})

    if (relPath === baselineRelPath) {
      if (fileSha !== expectedBaselineSha256) {
        throw new Error(
          `Workspace baseline ${relPath} sha256 (${fileSha.slice(0, 12)}) differs from manifest expectedArtifactSha256 (${expectedBaselineSha256!.slice(0, 12)})`,
        )
      }
      baselinePath = file.resolved
      baselineBytes = buf.byteLength
      baselineSha256 = fileSha
    }
    if (relPath.endsWith('.json')) {
      let parsedSource: unknown
      try {
        parsedSource = parseBoundedJson(buf, readLimits)
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error)
        throw new Error(`Malformed workspace JSON source ${relPath}: ${message}`)
      }
      const scan = scanJsonTree(parsedSource, readLimits)
      if (scan.maxStringCodeUnits > maxStringCodeUnits) maxStringCodeUnits = scan.maxStringCodeUnits
      const owners = summary.scriptOwners.get(relPath)
      if (owners) {
        for (const owner of owners) scriptSources.push({owner, source: parsedSource})
      }
    }
  }

  const receiptsDir = options.validatedReceipts?.receiptsDir ?? (receiptsDirInput ? resolve(receiptsDirInput) : null)
  const validatedReceipts =
    options.validatedReceipts ?? (receiptsDir ? await loadValidatedReceipts(receiptsDir) : null)
  if (validatedReceipts) {
    assertReceiptsMatchWorkspace(validatedReceipts, {
      manifest,
      baselineKind,
      baselineSha256,
      sourceFiles: measuredSourceFiles,
    })
    if (validatedReceipts.zones) {
      assertZonesMatchTargets(validatedReceipts.zones, summary.targetNames, 'workspace manifest')
      if (hasKnownZonePrefixes(validatedReceipts.zones)) {
        if (summary.stageZoneIndexAmbiguous || summary.stageZoneIndexIds.length !== 1) {
          throw new Error('Workspace stage must declare a unique s3k_zone_index variable')
        }
        const stageZoneIndexId = summary.stageZoneIndexIds[0]
        const receivers: SimulationReceiver[] = []
        for (const {owner, source} of scriptSources) {
          const receiver = workspaceSimulationReceiver(
            source,
            owner,
            summary.broadcasts,
            stageZoneIndexId,
            summary.localZoneIndexShadows.has(owner.name),
          )
          if (receiver) receivers.push(receiver)
        }
        assertSimulationReceivers(validatedReceipts.zones, receivers, 'workspace')
      }
    }
  }

  const compiled = validatedReceipts?.compile.plan ?? null
  const compileLimitChanges = Object.entries(COMPILE_LIMITS).flatMap(([limit, current]) =>
    compiled && compiled.limits[limit] !== undefined && compiled.limits[limit] !== current
      ? [{limit, compiled: compiled.limits[limit], current}]
      : [])

  const disk = await directoryFootprint(physicalWorkspaceDir)
  const hard = authoring.workspaceBuildLimitTablesV2(RESOURCE_PROFILE).ceilings as Record<string, number>
  // workspace-compiler.ts charges both script roots and procedure definitions against maximumScripts
  const scriptRootsCharged = summary.scripts + summary.procedures

  const budgets: BudgetEntry[] = [
    budgetEntry('sourceFiles', sourceFiles, COMPILE_LIMITS.maximumSourceFiles, hard.maximumSourceFiles, 'count'),
    budgetEntry('sourceBytes', sourceBytes, COMPILE_LIMITS.maximumSourceBytes, hard.maximumSourceBytes, 'bytes'),
    budgetEntry('preparedAssets', preparedAssets, COMPILE_LIMITS.maximumPreparedAssets, hard.maximumPreparedAssets, 'count'),
    budgetEntry('targets', manifest.targets.length, COMPILE_LIMITS.maximumTargets, hard.maximumTargets, 'count'),
    budgetEntry('scripts', scriptRootsCharged, COMPILE_LIMITS.maximumScripts, hard.maximumScripts, 'count'),
    budgetEntry('declarations', summary.declarations, COMPILE_LIMITS.maximumDeclarations, hard.maximumDeclarations, 'count'),
    budgetEntry(
      'maxListItemsInManifest',
      summary.maxListItems,
      COMPILE_LIMITS.maximumListItemsPerList,
      hard.maximumListItemsPerList,
      'count',
    ),
    budgetEntry(
      'maxStringCodeUnits',
      maxStringCodeUnits,
      COMPILE_LIMITS.maximumStringCodeUnits,
      hard.maximumStringCodeUnits,
      'code-units',
    ),
    // the compiler refuses a plan over its own limits, so any row here comes from an edited or broken receipt
    ...(validatedReceipts
      ? compileOverruns(validatedReceipts, workspaceCompileCosts({
          targets: manifest.targets.length,
          scripts: summary.scripts,
          procedures: summary.procedures,
          declarations: summary.declarations,
          preparedAssets,
        }))
      : []),
  ]

  return {
    workspaceDir,
    manifestPath: manifestFile.resolved,
    baselinePath,
    receiptsDir,
    sourceFiles,
    sourceBytes,
    manifestBytes,
    baselineBytes,
    largestSourceFile,
    preparedAssets,
    targets: manifest.targets.length,
    scripts: summary.scripts,
    procedures: summary.procedures,
    declarations: summary.declarations,
    variableDeclarations: summary.variableDeclarations,
    listDeclarations: summary.listDeclarations,
    broadcastDeclarations: summary.broadcastDeclarations,
    maxListItemsInManifest: summary.maxListItems,
    maxListInManifest: summary.maxList,
    maxStringCodeUnits,
    workspaceDirFiles: disk.files,
    workspaceDirBytes: disk.bytes,
    compileReceiptCosts: validatedReceipts?.compile.plan.costs ?? null,
    compileReceiptLimits: validatedReceipts?.compile.plan.limits ?? null,
    compileLimitChanges,
    budgets,
  }
}

// detect true media codec (turbowarp labels flac sounds as mp3 in project.json)
function detectMediaFormat(declaredFormat: string, bytes: Buffer): string {
  if (declaredFormat === 'flac' || bytes.toString('latin1', 0, 4) === 'fLaC') return 'flac'
  return declaredFormat
}

// compute non-throwing edit-admission project counts across targets, lists, costumes & sounds
function computeProjectCounts(
  project: any,
  entryNames: Iterable<string>,
  readAsset: (name: string) => Buffer,
) {
  let blockRecords = 0
  let scriptRoots = 0
  let declarations = 0
  let listItems = 0
  let maxListItemsPerList = 0
  let runtimeScalarSlots = 0
  let comments = 0
  let costumes = 0
  let maxCostumesPerTarget = 0
  let sounds = 0
  let maxSoundsPerTarget = 0
  let decodedCostumeBytes = 0
  let referencePixels = 0

  for (const target of project.targets ?? []) {
    const blocks = target.blocks ?? {}
    for (const block of Object.values(blocks) as any[]) {
      blockRecords++
      if (!Array.isArray(block) && block?.topLevel) scriptRoots++
    }
    const vars = Object.values(target.variables ?? {})
    const lists = Object.values(target.lists ?? {}) as Array<[string, unknown[]]>
    const broadcasts = Object.keys(target.broadcasts ?? {})
    declarations += vars.length + lists.length + broadcasts.length
    runtimeScalarSlots += vars.length
    for (const [, items] of lists) {
      const len = Array.isArray(items) ? items.length : 0
      listItems += len
      runtimeScalarSlots += len
      if (len > maxListItemsPerList) maxListItemsPerList = len
    }
    comments += Object.keys(target.comments ?? {}).length
    const targetCostumes = target.costumes ?? []
    costumes += targetCostumes.length
    if (targetCostumes.length > maxCostumesPerTarget) maxCostumesPerTarget = targetCostumes.length
    for (const costume of targetCostumes) {
      if (costume.dataFormat === 'png') {
        const px = pngPixels(readAsset(costume.md5ext), costume.dataFormat)
        referencePixels += px
        decodedCostumeBytes += px * 4
      }
    }
    const targetSounds = target.sounds ?? []
    sounds += targetSounds.length
    if (targetSounds.length > maxSoundsPerTarget) maxSoundsPerTarget = targetSounds.length
  }

  const monitors = (project.monitors ?? []).length
  const targets = (project.targets ?? []).length
  const indexedSemanticRecords =
    targets + declarations + blockRecords + scriptRoots + comments + monitors + costumes + sounds

  let assetBytes = 0
  let largestAssetBytes = 0
  let largestAssetPath: string | null = null
  for (const name of entryNames) {
    if (name === 'project.json') continue
    const size = readAsset(name).byteLength
    assetBytes += size
    if (size > largestAssetBytes) {
      largestAssetBytes = size
      largestAssetPath = name
    }
  }

  return {
    targets,
    blockRecords,
    scriptRoots,
    declarations,
    listItems,
    maxListItemsPerList,
    runtimeScalarSlots,
    comments,
    monitors,
    costumes,
    maxCostumesPerTarget,
    sounds,
    maxSoundsPerTarget,
    indexedSemanticRecords,
    decodedCostumeBytes,
    referencePixels,
    assetBytes,
    largestAssetBytes,
    largestAssetPath,
  }
}

// summarize distinct media files vs records, resolution splits, codecs & unreferenced archive entries
function computeDistinctMedia(
  project: any,
  entryNames: Iterable<string>,
  readAsset: (name: string) => Buffer,
  grouped: ReturnType<typeof groupReport>,
): DistinctMediaSummary {
  const costumeFiles = new Set<string>()
  const soundFiles = new Set<string>()
  const refCounts = new Map<string, {format: string; bytes: number; references: number}>()
  const byFormat = new Map<string, {records: number; files: Set<string>; distinctBytes: number; residentBytes: number}>()
  const res1Files = new Set<string>()
  const res2Files = new Set<string>()
  const vecFiles = new Set<string>()
  const res = {
    resolution1: {records: 0, distinctFiles: 0, textureBytes: 0},
    resolution2: {records: 0, distinctFiles: 0, textureBytes: 0},
    vector: {records: 0, distinctFiles: 0},
  }

  const touch = (path: string, declaredFormat: string) => {
    const bytes = readAsset(path)
    const format = detectMediaFormat(declaredFormat, bytes)
    const ref = refCounts.get(path)
    if (ref) ref.references++
    else refCounts.set(path, {format, bytes: bytes.byteLength, references: 1})
    let fmt = byFormat.get(format)
    if (!fmt) {
      fmt = {records: 0, files: new Set(), distinctBytes: 0, residentBytes: 0}
      byFormat.set(format, fmt)
    }
    fmt.records++
    fmt.residentBytes += bytes.byteLength
    if (!fmt.files.has(path)) {
      fmt.files.add(path)
      fmt.distinctBytes += bytes.byteLength
    }
    return {bytes, format}
  }

  let costumeRecords = 0
  let soundRecords = 0
  let encodedSoundBytesUnique = 0
  for (const target of project.targets ?? []) {
    for (const costume of target.costumes ?? []) {
      costumeRecords++
      const {bytes} = touch(costume.md5ext, costume.dataFormat)
      costumeFiles.add(costume.md5ext)
      if (costume.dataFormat !== 'png') {
        res.vector.records++
        vecFiles.add(costume.md5ext)
      } else if ((costume.bitmapResolution ?? 1) === 1) {
        res.resolution1.records++
        res.resolution1.textureBytes += textureBytes(bytes, costume)
        res1Files.add(costume.md5ext)
      } else {
        res.resolution2.records++
        res.resolution2.textureBytes += textureBytes(bytes, costume)
        res2Files.add(costume.md5ext)
      }
    }
    for (const sound of target.sounds ?? []) {
      soundRecords++
      const {bytes} = touch(sound.md5ext, sound.dataFormat)
      if (!soundFiles.has(sound.md5ext)) {
        soundFiles.add(sound.md5ext)
        encodedSoundBytesUnique += bytes.byteLength
      }
    }
  }
  res.resolution1.distinctFiles = res1Files.size
  res.resolution2.distinctFiles = res2Files.size
  res.vector.distinctFiles = vecFiles.size

  let unreferencedEntries = 0
  let unreferencedBytes = 0
  for (const name of entryNames) {
    if (name === 'project.json' || refCounts.has(name)) continue
    unreferencedEntries++
    unreferencedBytes += readAsset(name).byteLength
  }

  const totalRecords = costumeRecords + soundRecords
  const distinctAssetFiles = refCounts.size
  const totalDistinctBytes = [...refCounts.values()].reduce((sum, item) => sum + item.bytes, 0)
  const totalGroup = (key: 'textureBytes' | 'pcmBytes' | 'encodedBytes') =>
    grouped.groups.reduce((sum: number, g: any) => sum + Number(g[key] ?? 0), 0)
  const totalTextureBytes = totalGroup('textureBytes')
  const formatRows: MediaFormatTotals[] = [...byFormat.entries()]
    .map(([format, item]) => ({
      format,
      records: item.records,
      distinctFiles: item.files.size,
      distinctBytes: item.distinctBytes,
      residentBytes: item.residentBytes,
    }))
    .sort((a, b) => b.distinctBytes - a.distinctBytes)
  const largestAssets = [...refCounts.entries()]
    .map(([path, info]) => ({path, ...info}))
    .sort((a, b) => b.bytes - a.bytes)
    .slice(0, 15)

  return {
    costumeRecords,
    distinctCostumeFiles: costumeFiles.size,
    soundRecords,
    distinctSoundFiles: soundFiles.size,
    totalRecords,
    distinctAssetFiles,
    recordToFileRatio: distinctAssetFiles > 0 ? Math.round((totalRecords / distinctAssetFiles) * 1000) / 1000 : 0,
    totalDistinctBytes,
    unreferencedEntries,
    unreferencedBytes,
    costumeResolutions: res,
    byFormat: formatRows,
    textureBytes: totalTextureBytes,
    decodedImageSourceBytes: totalTextureBytes,
    pcmBytes48k: totalGroup('pcmBytes'),
    encodedSoundBytesUnique,
    encodedSoundBytesResident: totalGroup('encodedBytes'),
    largestAssets,
  }
}

// measure scratch-vm 15.1 js heap in node using tools/replay/vanilla-vm.ts
async function measureVanillaVmHeap(bytes: Buffer) {
  const gc = getGc()
  const heapUsed = () => {
    gc()
    gc()
    return process.memoryUsage().heapUsed
  }
  let vm: any = createVanillaVm()
  const empty = heapUsed()
  await loadQuietly(vm, bytes)
  const loaded = heapUsed()
  const runtimeBlocks = vm.runtime.targets
    .filter((target: any) => target.isOriginal)
    .reduce((n: number, target: any) => n + Object.keys(target.blocks._blocks).length, 0)
  vm.stopAll()
  vm = null
  const projectHeapBytes = Math.max(0, loaded - empty)
  return {projectHeapBytes, runtimeBlocks}
}

// run authoritative toolkit edit admission under COMPILE_LIMITS and return admitted payload when accepted
export async function admitArchiveForCapacity(
  bytes: Buffer,
  expectedSha256?: string,
): Promise<{summary: ToolkitAdmissionSummary; admitted: any | null}> {
  const clampedLimits = {}
  try {
    const admitted = await media.admitSb3ForEdit(bytes, admissionLimitsOf(COMPILE_LIMITS, authoring))
    if (expectedSha256 && admitted.archive?.metrics?.sha256 !== expectedSha256) {
      throw new Error('Admitted archive sha256 disagrees with validated archive bytes')
    }
    return {
      summary: {ran: true, passed: true, stage: 'complete', code: null, error: null, clampedLimits},
      admitted,
    }
  } catch (error: any) {
    return {
      summary: {
        ran: true,
        passed: false,
        stage: typeof error?.stage === 'string' ? error.stage : null,
        code: typeof error?.detailCode === 'string' ? error.detailCode : typeof error?.code === 'string' ? error.code : null,
        error: error instanceof Error ? error.message : String(error),
        clampedLimits,
      },
      admitted: null,
    }
  }
}

// build full budget headroom entries against BUILD_LIMITS / COMPILE_LIMITS and live toolkit hard ceilings
function buildArchiveBudgets(
  archiveBytes: number,
  entries: number,
  projectJsonBytes: number,
  counts: ReturnType<typeof computeProjectCounts>,
  jsonScan: ReturnType<typeof scanJsonTree>,
): BudgetEntry[] {
  const hardArchive = media.resourceProfileV1(RESOURCE_PROFILE).archiveCeilings as Record<string, number>
  const hardEdit = media.resourceProfileV1(RESOURCE_PROFILE).editCeilings as Record<string, number>
  return [
    budgetEntry('sb3Bytes', archiveBytes, BUILD_LIMITS.sb3Bytes, hardArchive.maxCompressedBytes, 'bytes'),
    budgetEntry('entries', entries, BUILD_LIMITS.entries, hardArchive.maxEntries, 'count'),
    budgetEntry('projectJsonBytes', projectJsonBytes, BUILD_LIMITS.projectJsonBytes, hardArchive.maxProjectJsonBytes, 'bytes'),
    budgetEntry('assetBytes', counts.assetBytes, BUILD_LIMITS.assetBytes, hardArchive.maxTotalAssetBytes, 'bytes'),
    budgetEntry('bytesPerAsset', counts.largestAssetBytes, BUILD_LIMITS.bytesPerAsset, hardArchive.maxAssetBytes, 'bytes'),
    budgetEntry('targets', counts.targets, BUILD_LIMITS.targets, hardEdit.maxTargets, 'count'),
    budgetEntry('blocks', counts.blockRecords, BUILD_LIMITS.blocks, hardEdit.maxBlockRecords, 'count'),
    budgetEntry('scripts', counts.scriptRoots, BUILD_LIMITS.scripts, hardEdit.maxScriptRoots, 'count'),
    budgetEntry('declarations', counts.declarations, BUILD_LIMITS.declarations, hardEdit.maxDeclarationRecords, 'count'),
    budgetEntry('costumeRecords', counts.costumes, BUILD_LIMITS.costumeRecords, hardEdit.maxCostumeRecords, 'count'),
    budgetEntry(
      'costumesPerTarget',
      counts.maxCostumesPerTarget,
      BUILD_LIMITS.costumesPerTarget,
      hardEdit.maxCostumesPerTarget,
      'count',
    ),
    budgetEntry(
      'decodedCostumeBytes',
      counts.decodedCostumeBytes,
      BUILD_LIMITS.decodedCostumeBytes,
      hardEdit.maxPngDecodedRgbaBytes,
      'bytes',
    ),
    budgetEntry('sounds', counts.sounds, BUILD_LIMITS.sounds, hardEdit.maxSoundRecords, 'count'),
    budgetEntry('soundsPerTarget', counts.maxSoundsPerTarget, BUILD_LIMITS.soundsPerTarget, hardEdit.maxSoundsPerTarget, 'count'),
    budgetEntry('listItemsPerList', counts.maxListItemsPerList, BUILD_LIMITS.listItems, hardEdit.maxListItemsPerList, 'count'),
    budgetEntry(
      'runtimeScalarSlots',
      counts.runtimeScalarSlots,
      BUILD_LIMITS.runtimeScalarSlots,
      hardEdit.maxRuntimeScalarSlots,
      'count',
    ),
    budgetEntry(
      'indexedRecords',
      counts.indexedSemanticRecords,
      BUILD_LIMITS.indexedRecords,
      hardEdit.maxIndexedSemanticRecords,
      'count',
    ),
    budgetEntry('jsonNodes', jsonScan.nodes, BUILD_LIMITS.jsonNodes, hardEdit.maxJsonNodes, 'count'),
    budgetEntry(
      'membersPerContainer',
      jsonScan.maxMembers,
      BUILD_LIMITS.membersPerContainer,
      hardEdit.maxMembersPerContainer,
      'count',
    ),
    budgetEntry(
      'stringCodeUnits',
      jsonScan.maxStringCodeUnits,
      BUILD_LIMITS.stringCodeUnits,
      hardEdit.maxStringCodeUnits,
      'code-units',
    ),
  ]
}

// measure an isolated .sb3 archive with preflight bounds, admission before vm/inflation, receipt checks & distinct media
export async function measureArchive(
  archivePathInput: string,
  options: MeasureArchiveOptions = {},
): Promise<ArchiveBudgetReport> {
  const readLimits = resolveReadLimits(options.readLimits)
  const archivePath = resolve(archivePathInput)
  const bytes = options.archiveBytes ?? (await readBoundedFile(archivePath, readLimits.maxArchiveBytes, 'archive'))
  if (bytes.byteLength > readLimits.maxArchiveBytes) {
    throw new Error(`Archive size ${bytes.byteLength} bytes exceeds read limit of ${readLimits.maxArchiveBytes} bytes`)
  }
  const archiveHash = sha(bytes)

  const validatedReceipts =
    options.validatedReceipts ?? (options.receiptsDir ? await loadValidatedReceipts(options.receiptsDir) : null)
  if (validatedReceipts) {
    assertReceiptsMatchArchive(validatedReceipts, archiveHash, bytes.byteLength)
  }

  // apply toolkit edit admission before diagnostic unpacking and vm heap loading
  let toolkitAdmission: ToolkitAdmissionSummary
  let admitted: any | null = null
  if (options.runAdmission === false) {
    toolkitAdmission = {ran: false, passed: null, stage: null, code: null, error: null, clampedLimits: {}}
  } else {
    const admission = await admitArchiveForCapacity(bytes, archiveHash)
    toolkitAdmission = admission.summary
    admitted = admission.admitted
    if (!toolkitAdmission.passed && toolkitAdmission.code && CORRUPT_ADMISSION_CODES.has(toolkitAdmission.code)) {
      throw new Error(
        `Archive failed admission (${toolkitAdmission.code}) at ${toolkitAdmission.stage ?? 'archive'}: ${toolkitAdmission.error}`,
      )
    }
  }

  let project: any
  let projectJsonByteLength: number
  let entryNames: string[]
  let entryCount: number
  let readAsset: (name: string) => Buffer

  const assetReaderFrom = (assets: Array<{path: string; bytes: Uint8Array}>) => {
    const assetMap = new Map<string, Buffer>()
    for (const asset of assets) {
      assetMap.set(asset.path, Buffer.from(asset.bytes.buffer, asset.bytes.byteOffset, asset.bytes.byteLength))
    }
    return {
      names: ['project.json', ...assetMap.keys()],
      read: (name: string): Buffer => {
        const hit = assetMap.get(name)
        if (!hit) throw new Error('Archive missing entry ' + name)
        return hit
      },
    }
  }

  if (admitted) {
    // reuse bounded-inflated, crc-verified payload from toolkit admission without inflating a second time
    project = admitted.project
    projectJsonByteLength = admitted.archive.metrics.projectJsonBytes
    entryCount = admitted.archive.metrics.entryCount
    const mapped = assetReaderFrom(admitted.assets as Array<{path: string; bytes: Uint8Array}>)
    entryNames = mapped.names
    readAsset = mapped.read
  } else {
    // trusted over-budget or --no-admission diagnostic path via toolkit's bounded zip64/crc32 asset reader
    const unpacked = await media.unpackSb3(bytes, {
      limits: {
        maxCompressedBytes: readLimits.maxArchiveBytes,
        maxEntries: readLimits.maxEntries,
        maxProjectJsonBytes: readLimits.maxProjectJsonBytes,
        maxAssetBytes: readLimits.maxAssetBytes,
        maxTotalAssetBytes: readLimits.maxTotalAssetBytes,
      },
    })
    project = parseBoundedJson(unpacked.projectJsonText, readLimits)
    if (!isPlainObject(project) || !Array.isArray(project.targets)) {
      throw new Error('Archive project.json must be an object with a targets array: ' + archivePath)
    }
    projectJsonByteLength = Buffer.byteLength(unpacked.projectJsonText, 'utf8')
    const mapped = assetReaderFrom(unpacked.assets as Array<{path: string; bytes: Uint8Array}>)
    entryCount = mapped.names.length
    entryNames = mapped.names
    readAsset = mapped.read
  }

  const jsonScan = resolveArchiveJsonScan(project, admitted?.jsonMetrics, readLimits)
  if (validatedReceipts?.zones) {
    assertZoneReceivers(validatedReceipts.zones, project.targets)
    assertZonesMatchTargets(
      validatedReceipts.zones,
      (project.targets as any[]).map(target => String(target?.name ?? '')),
      'archive project.json',
    )
  }
  if (validatedReceipts) assertArchiveClones(validatedReceipts, project)

  const owners = validatedReceipts?.owners ?? null
  const tier = validatedReceipts?.tier ?? null
  const sized = sizeReport(project, projectJsonByteLength)
  const grouped = groupReport(project, new Map(entryNames.map(name => [name, () => readAsset(name)])), owners)
  const isSite = tier ? tier === 'site' : !Object.keys(project.extensionURLs ?? {}).length
  const load = assetLoad(project, isSite)

  const counts = computeProjectCounts(project, entryNames, readAsset)
  const distinctMedia = computeDistinctMedia(project, entryNames, readAsset, grouped)
  const listEntries: ListEntrySummary[] = sized.lists
  const topByItems = [...listEntries].sort((a, b) => b.items - a.items).slice(0, 15)
  const lists: ListSummary = {
    totalLists: listEntries.length,
    totalItems: counts.listItems,
    totalBytes: listEntries.reduce((sum, item) => sum + item.bytes, 0),
    runtimeScalarSlots: counts.runtimeScalarSlots,
    maxItems: counts.maxListItemsPerList,
    maxList: topByItems[0] ?? null,
    topByItems,
    topByBytes: listEntries.slice(0, 15),
  }

  let settings: Record<string, unknown> | null = null
  const stage = (project.targets ?? []).find((t: any) => t.isStage)
  if (stage) {
    try {
      settings = archiveSettings(stage)
    } catch {
      settings = null
    }
  }

  // skip vm heap measurement whenever toolkit admission refused the archive; divide heap by runtimeBlocks
  let vanillaVmHeap: StaticMemorySummary['vanillaVmHeap'] = null
  if (options.measureVmHeap !== false && toolkitAdmission.passed === true) {
    const measured = await measureVanillaVmHeap(bytes)
    vanillaVmHeap = {
      ...measured,
      bytesPerBlock: measured.runtimeBlocks > 0 ? Math.round(measured.projectHeapBytes / measured.runtimeBlocks) : 0,
    }
  }
  const staticMemory: StaticMemorySummary = {
    textureBytes: distinctMedia.textureBytes,
    decodedImageSourceBytes: distinctMedia.decodedImageSourceBytes,
    pcmBytes48k: distinctMedia.pcmBytes48k,
    encodedSoundBytesResident: distinctMedia.encodedSoundBytesResident,
    estimatedPackagedMediaBytes:
      distinctMedia.textureBytes + distinctMedia.decodedImageSourceBytes + distinctMedia.pcmBytes48k,
    vanillaVmHeap,
  }

  const budgets = buildArchiveBudgets(bytes.byteLength, entryCount, projectJsonByteLength, counts, jsonScan)
  if (validatedReceipts) {
    const archiveOverruns = compileOverruns(validatedReceipts, archiveCompileCosts(validatedReceipts, {
      archiveBytes: bytes.byteLength,
      projectJsonBytes: sized.projectJsonBytes,
      counts,
    }))
    if (!options.workspaceMeasured) budgets.push(...archiveOverruns)
    else if (options.workspaceCompileObserved) {
      for (const entry of archiveOverruns) {
        const wsObserved = options.workspaceCompileObserved.get(entry.metric)
        if (wsObserved === undefined || entry.observed > wsObserved) budgets.push(entry)
      }
    } else {
      const receiptOverruns = new Map(compileOverruns(validatedReceipts).map(entry => [entry.metric, entry.observed]))
      for (const entry of archiveOverruns) {
        const receiptObserved = receiptOverruns.get(entry.metric)
        const inWorkspace = options.workspaceCompileMetrics
          ? options.workspaceCompileMetrics.has(entry.metric)
          : receiptObserved !== undefined
        if (!inWorkspace || (receiptObserved !== undefined && entry.observed > receiptObserved)) {
          budgets.push(entry)
        }
      }
    }
  }
  const clones = validatedReceipts?.clones
  // a build-time reserve against scratch's clone ceiling. there is no toolkit limit for it
  if (clones?.status === 'checked' && clones.peak !== null) {
    budgets.push(budgetEntry('clones', clones.peak, BUILD_LIMITS.clones, null, 'count'))
  }
  return {
    archivePath,
    sha256: archiveHash,
    // report zoneCount only when backed by a validated zones.json receipt; standalone relationships stay null
    zoneCount: validatedReceipts?.zoneCount ?? null,
    ...(clones ? {clones} : {}),
    tier,
    settings,
    archiveBytes: bytes.byteLength,
    entries: entryCount,
    projectJsonBytes: sized.projectJsonBytes,
    projectJsonBytesSent: sized.projectJsonBytesSent,
    variableRecords: sized.variableRecords,
    restoredKeyBytes: sized.restoredKeyBytes,
    counts: {
      targets: counts.targets,
      blockRecords: counts.blockRecords,
      scriptRoots: counts.scriptRoots,
      declarations: counts.declarations,
      listItems: counts.listItems,
      runtimeScalarSlots: counts.runtimeScalarSlots,
      comments: counts.comments,
      monitors: counts.monitors,
      costumes: counts.costumes,
      maxCostumesPerTarget: counts.maxCostumesPerTarget,
      sounds: counts.sounds,
      maxSoundsPerTarget: counts.maxSoundsPerTarget,
      indexedSemanticRecords: counts.indexedSemanticRecords,
      jsonNodes: jsonScan.nodes,
      jsonDepth: jsonScan.depth,
      maxMembersPerContainer: jsonScan.maxMembers,
      maxStringCodeUnits: jsonScan.maxStringCodeUnits,
      decodedCostumeBytes: counts.decodedCostumeBytes,
      referencePixels: counts.referencePixels,
      assetBytes: counts.assetBytes,
      largestAssetBytes: counts.largestAssetBytes,
      largestAssetPath: counts.largestAssetPath,
    },
    assetLoad: load,
    groups: grouped.groups.map((g: any) => ({
      group: g.group,
      targets: g.targets.length,
      blocks: g.blocks,
      blockBytes: g.blockBytes,
      listBytes: g.listBytes,
      costumes: g.costumes,
      textureBytes: g.textureBytes,
      sounds: g.sounds,
      pcmBytes: g.pcmBytes,
    })),
    distinctMedia,
    lists,
    staticMemory,
    toolkitAdmission,
    budgets,
  }
}

function deltaRow(metric: string, base: number | null | undefined, target: number | null | undefined, unit: string): MetricDelta {
  const b = base ?? null
  const t = target ?? null
  const delta = b !== null && t !== null ? Math.round((t - b) * 1000) / 1000 : null
  const ratio = b !== null && t !== null && b !== 0 ? Math.round((t / b) * 1000) / 1000 : null
  for (const value of [b, t, delta, ratio]) {
    if (value !== null && !Number.isFinite(value)) throw new RangeError('Nonfinite comparison for ' + metric)
  }
  return {metric, base: b, target: t, delta, ratio, unit}
}

function cloneDelta(base: CapacityReport, target: CapacityReport): MetricDelta {
  const left = base.archive?.clones, right = target.archive?.clones
  const row = deltaRow('archive.clonePeak', left?.peak, right?.peak, 'count')
  const cloneStatus = {base: left?.status ?? 'missing', target: right?.status ?? 'missing'}
  if (cloneStatus.base !== 'checked' || cloneStatus.target !== 'checked') {
    row.delta = row.ratio = null
  }
  return {...row, cloneStatus}
}

// compare two saved capacity reports (e.g. 6-zone baseline vs 14-zone isolated build)
export function compareReports(base: CapacityReport, target: CapacityReport): ComparisonReport {
  const workspaceDeltas: MetricDelta[] = [
    deltaRow('workspace.sourceFiles', base.workspace?.sourceFiles, target.workspace?.sourceFiles, 'count'),
    deltaRow('workspace.sourceBytes', base.workspace?.sourceBytes, target.workspace?.sourceBytes, 'bytes'),
    deltaRow('workspace.manifestBytes', base.workspace?.manifestBytes, target.workspace?.manifestBytes, 'bytes'),
    deltaRow('workspace.baselineBytes', base.workspace?.baselineBytes, target.workspace?.baselineBytes, 'bytes'),
    deltaRow('workspace.targets', base.workspace?.targets, target.workspace?.targets, 'count'),
    deltaRow('workspace.scripts', base.workspace?.scripts, target.workspace?.scripts, 'count'),
    deltaRow('workspace.procedures', base.workspace?.procedures, target.workspace?.procedures, 'count'),
    deltaRow('workspace.declarations', base.workspace?.declarations, target.workspace?.declarations, 'count'),
    deltaRow('workspace.workspaceDirBytes', base.workspace?.workspaceDirBytes, target.workspace?.workspaceDirBytes, 'bytes'),
  ]
  const archiveDeltas: MetricDelta[] = [
    deltaRow('archive.archiveBytes', base.archive?.archiveBytes, target.archive?.archiveBytes, 'bytes'),
    deltaRow('archive.entries', base.archive?.entries, target.archive?.entries, 'count'),
    deltaRow('archive.projectJsonBytes', base.archive?.projectJsonBytes, target.archive?.projectJsonBytes, 'bytes'),
    deltaRow('archive.targets', base.archive?.counts.targets, target.archive?.counts.targets, 'count'),
    deltaRow('archive.blocks', base.archive?.counts.blockRecords, target.archive?.counts.blockRecords, 'count'),
    deltaRow('archive.scripts', base.archive?.counts.scriptRoots, target.archive?.counts.scriptRoots, 'count'),
    deltaRow('archive.declarations', base.archive?.counts.declarations, target.archive?.counts.declarations, 'count'),
    deltaRow('archive.listItems', base.archive?.lists.totalItems, target.archive?.lists.totalItems, 'count'),
    deltaRow('archive.runtimeScalarSlots', base.archive?.counts.runtimeScalarSlots, target.archive?.counts.runtimeScalarSlots, 'count'),
    deltaRow('archive.indexedRecords', base.archive?.counts.indexedSemanticRecords, target.archive?.counts.indexedSemanticRecords, 'count'),
    deltaRow('archive.jsonNodes', base.archive?.counts.jsonNodes, target.archive?.counts.jsonNodes, 'count'),
    cloneDelta(base, target),
  ]
  const mediaDeltas: MetricDelta[] = [
    deltaRow('media.costumeRecords', base.archive?.distinctMedia.costumeRecords, target.archive?.distinctMedia.costumeRecords, 'count'),
    deltaRow('media.distinctCostumeFiles', base.archive?.distinctMedia.distinctCostumeFiles, target.archive?.distinctMedia.distinctCostumeFiles, 'count'),
    deltaRow('media.soundRecords', base.archive?.distinctMedia.soundRecords, target.archive?.distinctMedia.soundRecords, 'count'),
    deltaRow('media.distinctSoundFiles', base.archive?.distinctMedia.distinctSoundFiles, target.archive?.distinctMedia.distinctSoundFiles, 'count'),
    deltaRow('media.distinctAssetFiles', base.archive?.distinctMedia.distinctAssetFiles, target.archive?.distinctMedia.distinctAssetFiles, 'count'),
    deltaRow('media.totalDistinctBytes', base.archive?.distinctMedia.totalDistinctBytes, target.archive?.distinctMedia.totalDistinctBytes, 'bytes'),
  ]
  const memoryDeltas: MetricDelta[] = [
    deltaRow('memory.textureBytes', base.archive?.staticMemory.textureBytes, target.archive?.staticMemory.textureBytes, 'bytes'),
    deltaRow('memory.pcmBytes48k', base.archive?.staticMemory.pcmBytes48k, target.archive?.staticMemory.pcmBytes48k, 'bytes'),
    deltaRow(
      'memory.estimatedPackagedMediaBytes',
      base.archive?.staticMemory.estimatedPackagedMediaBytes,
      target.archive?.staticMemory.estimatedPackagedMediaBytes,
      'bytes',
    ),
    deltaRow(
      'memory.vanillaVmHeapBytes',
      base.archive?.staticMemory.vanillaVmHeap?.projectHeapBytes,
      target.archive?.staticMemory.vanillaVmHeap?.projectHeapBytes,
      'bytes',
    ),
  ]
  const {compareLoads, excludedTrials, pairs} = pairTrials(base, target)
  const hfrDeltas: MetricDelta[] = []
  if (compareLoads && base.hfr && target.hfr) {
    const a = base.hfr.coldLoad, b = target.hfr.coldLoad
    if (a.transfer && a.transfer === b.transfer) {
      hfrDeltas.push(deltaRow('hfr.coldLoadMs', a.loadMs, b.loadMs, 'ms'))
      memoryDeltas.push(deltaRow('hfr.coldJsHeapDeltaBytes', a.jsHeapDeltaBytes, b.jsHeapDeltaBytes, 'bytes'))
      memoryDeltas.push(deltaRow('hfr.coldProcessRssDeltaBytes', a.processRssDeltaBytes, b.processRssDeltaBytes, 'bytes'))
      const exact = [a, b].every(load => load.processMemoryBefore.rssFallbackCount === 0 && load.processMemoryAfter.rssFallbackCount === 0)
      if (exact && base.hfr.footprintMethod === target.hfr.footprintMethod) {
        memoryDeltas.push(deltaRow('hfr.coldProcessFootprintDeltaBytes', a.processFootprintDeltaBytes, b.processFootprintDeltaBytes, 'bytes'))
      } else excludedTrials.push('cold process footprint, inconsistent methods or RSS fallback')
    } else excludedTrials.push('cold load, unknown or different HTTP transfers')
    const left = base.hfr.warmLoads, right = target.hfr.warmLoads
    if (left.length || right.length) {
      if (left.length === right.length && left.every((load, i) => load.transfer && load.transfer === right[i].transfer)) {
        hfrDeltas.push(deltaRow('hfr.warmLoadMedianMs', base.hfr.warmLoadMedianMs, target.hfr.warmLoadMedianMs, 'ms'))
      } else excludedTrials.push('warm load, different run counts or HTTP transfers')
    }
  }
  for (const [bRate, tRate] of pairs) {
    const hz = bRate.targetHz
    hfrDeltas.push(deltaRow(`hfr.${hz}hz.achievedFps`, bRate?.achievedFps, tRate?.achievedFps, 'fps'))
    hfrDeltas.push(deltaRow(`hfr.${hz}hz.frameP95Ms`, bRate?.frameIntervalMs.p95Ms, tRate?.frameIntervalMs.p95Ms, 'ms'))
    hfrDeltas.push(deltaRow(`hfr.${hz}hz.stepP95Ms`, bRate?.stepDurationMs.p95Ms, tRate?.stepDurationMs.p95Ms, 'ms'))
  }
  return {
    baseLabel: base.label,
    targetLabel: target.label,
    baseZoneCount: base.zoneCount,
    targetZoneCount: target.zoneCount,
    // reports saved before these existed stay null, so an old zone count never reads as a full campaign
    baseComposition: base.composition ?? null,
    targetComposition: target.composition ?? null,
    baseAssets: base.assets ?? null,
    targetAssets: target.assets ?? null,
    workspaceDeltas,
    archiveDeltas,
    mediaDeltas,
    memoryDeltas,
    hfrDeltas,
    excludedTrials,
  }
}
