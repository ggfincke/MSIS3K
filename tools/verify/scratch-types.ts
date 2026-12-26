// tools/verify/scratch-types.ts
// shared contracts, size caps, case catalog and static sb3 checks for scratch runtime verification

import {createHash} from 'node:crypto'
import {readFile, stat} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {basename, join, resolve} from 'node:path'
import {TIERS} from '../core/tiers.mjs'
import {toolkit} from '../core/toolkit-root.mjs'
import {scratchExtensionProblems} from '../core/turbowarp-extensions.mjs'

const require = createRequire(join(toolkit, 'package.json'))

// compact 6-zone campaign uses 5,000,000 json & <10,000,000 per asset; hydrocity standalone uses site tier 5 MiB / 10 MiB
export const COMPACT_SAVE_LIMIT = 5_000_000
export const COMPACT_ASSET_LIMIT = 10_000_000
export const HYDROCITY_SAVE_LIMIT = TIERS.site.hostLimits.projectJsonSentBytes ?? 5_242_880
export const HYDROCITY_ASSET_LIMIT = TIERS.site.hostLimits.assetBytes ?? 10_485_760
export const SCRATCH_LIST_LIMIT = 200_000
export const EXPECTED_CAMPAIGN_ACTS = 12
export const EXPECTED_CAMPAIGN_BOSSES = 13

// 1-based indices inside Stage's `scene registers` list for compact fields not stored as standalone variables
export const COMPACT_SCENE_REGISTERS: Readonly<Record<string, number>> = Object.freeze({
  score: 61,
  obj_boss_hp: 138,
  icz_outro_ready: 762,
})

export const COMPACT_STATE_FIELDS = Object.freeze([
  'campaign phase', 'campaign act index', 'campaign menu pick', 'stage_ticks', 'player_x', 'player_y', 'vx', 'vy',
  'grounded', 'rolling', 'ground_speed', 'camera_x', 'camera_y', 's3k_collision_plane', 'obj_standing',
  'obj_controlled', 's3k_dead', 'deaths', 'rings', 'lives', 's3k_act', 's3k_act_shown', 's3k_display_act',
  's3k_water_visual_y', 'mode', 'score', 's3k_transition_state', 'obj_boss_started', 'obj_boss_hp',
  'obj_boss_defeated', 'icz_outro_ready',
])

export const HYDROCITY_STATE_FIELDS = Object.freeze([
  'mode', 's3k_act', 'stage_ticks', 'player_x', 'player_y', 'vx', 'vy', 'grounded', 'rings', 'score', 'lives',
  'deaths', 's3k_transition_state', 'obj_boss_hp', 'obj_boss_defeated', 'player_pose',
])

// keep trace rows in the same order as the comparison reference
export const CAMPAIGN_TRACE_FIELDS = Object.freeze([
  'campaign act index', 'stage_ticks', 'player_x', 'player_y', 'vx', 'vy', 'grounded', 'obj_standing',
  'obj_controlled', 's3k_dead', 'deaths', 'rings', 'lives', 'score', 'obj_boss_hp', 'obj_boss_defeated',
  's3k_transition_state', 's3k_act_shown', 'campaign phase', 'boost', 's3k_hurt_ticks',
])

export type GlMode = 'gl-egl' | 'swiftshader'
export type CaseTarget = 'compact' | 'hydrocity'
export type CaseEngine = 'stock' | 'turbowarp' | 'editor'
export type CaseStatus = 'passed' | 'failed' | 'incomplete'

export interface CaseSpec {
  id: string
  target: CaseTarget
  engine: CaseEngine
  saveLimit: number
  assetLimit: number
  description: string
  requiredFlags: readonly string[]
  optionalFlags: readonly string[]
}

export const CASE_SPECS: readonly CaseSpec[] = Object.freeze([
  {
    id: 'compact-stock-movement',
    target: 'compact',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'real browser stock vm + renderer load, fresh/played 5,000,000 cap, opening movement and green flag restart movement',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'compact-optical-loading',
    target: 'compact',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'real browser stock vm optical loading across all 12 acts, hidden sheets, byte integrity, 5,000,000 mid/post cap and mid-transfer restart recovery',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl', '--cpu-throttle'],
  },
  {
    id: 'compact-save-reopen',
    target: 'compact',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'fresh and played sb3 exports reopened in clean stock vm with persisted state comparison and post-reopen green flag restart movement',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'compact-transition-tally',
    target: 'compact',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'real browser stock vm act boss, results tally and act-handoff optical transition save-size samples against the 5,000,000 cap',
    requiredFlags: ['--compact', '--campaign-keys'],
    optionalFlags: ['--manifest', '--gl', '--transition-act', '--campaign-reference'],
  },
  {
    id: 'compact-campaign-tw',
    target: 'compact',
    engine: 'turbowarp',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'distinct turbowarp route full 12 acts and 13 bosses replay, transition/tally save samples, per-act checkpoints, terminal state and reference comparison',
    requiredFlags: ['--compact', '--campaign-keys', '--campaign-reference'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'compact-editor-graph',
    target: 'compact',
    engine: 'editor',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'toolkit admission/schema/graph/round-trip plus offline scratch-blocks mount, block move edit, sb3 save and clean reopen',
    requiredFlags: ['--compact'],
    optionalFlags: ['--gl'],
  },
  {
    id: 'hydrocity-stock-cover',
    target: 'hydrocity',
    engine: 'stock',
    saveLimit: HYDROCITY_SAVE_LIMIT,
    assetLimit: HYDROCITY_ASSET_LIMIT,
    description: 'real browser stock vm hydrocity standalone cover, 5,242,880 cap, movement, act1-boss-skip tally/transition samples, cover restore, clean reopen and green flag restart',
    requiredFlags: ['--hydrocity'],
    optionalFlags: ['--gl'],
  },
  {
    id: 'hydrocity-editor-graph',
    target: 'hydrocity',
    engine: 'editor',
    saveLimit: HYDROCITY_SAVE_LIMIT,
    assetLimit: HYDROCITY_ASSET_LIMIT,
    description: 'toolkit admission/schema/graph/round-trip plus offline scratch-blocks mount of hydrocity standalone, move edit, 5,242,880 save and clean reopen',
    requiredFlags: ['--hydrocity'],
    optionalFlags: ['--gl'],
  },
])

export type SlotEntry = [number, number, string]
export type SlotMap = Record<string, SlotEntry>
export type CampaignEdge = [number, string, boolean]

export interface CaseRunContext {
  signal: AbortSignal
  throwIfAborted: () => void
  trackCleanup: (fn: () => Promise<void> | void) => () => void
}

export interface CliOptions {
  cases: string[]
  list: boolean
  out: string
  compact?: string
  hydrocity?: string
  campaignKeys?: string
  campaignReference?: string
  manifest?: string
  gl: GlMode
  cpuThrottle: number
  timeoutMs: number
  transitionAct: number
}

export interface SaveSample {
  label: string
  phase: string
  act: number
  tick: number
  transitionState: number
  bytes: number
  headroom: number
  withinLimit: boolean
}

export interface StaticArchiveSummary {
  path: string
  sha256: string
  archiveBytes: number
  projectJsonBytes: number
  projectJsonSha256: string
  targetCount: number
  assetCount: number
  largestAsset: {name: string, bytes: number}
  maxListLength: {target: string, list: string, length: number}
  extensionProblems: string[]
  withinSaveLimit: boolean
  withinAssetLimit: boolean
  withinListLimit: boolean
}

export interface CaseResult {
  caseId: string
  target: CaseTarget
  engine: CaseEngine
  status: CaseStatus
  passed: boolean
  incomplete: boolean
  durationMs: number
  saveLimit: number
  assetLimit: number
  archive?: string
  archiveSha256?: string
  errors: string[]
  checks: Record<string, boolean>
  evidence: Record<string, unknown>
}

export interface SuiteReport {
  schemaVersion: 1
  startedAt: string
  finishedAt: string
  durationMs: number
  status: CaseStatus
  passed: boolean
  incomplete: boolean
  requestedCases: string[]
  completedCases: string[]
  failedCases: string[]
  incompleteCases: string[]
  options: Omit<CliOptions, 'list'>
  results: CaseResult[]
}

export function sha256(bytes: Uint8Array | string): string {
  return createHash('sha256').update(bytes).digest('hex')
}

export function getCaseSpec(id: string): CaseSpec {
  const spec = CASE_SPECS.find(item => item.id === id)
  if (!spec) throw new Error('Unknown verification case: ' + id)
  return spec
}

// resolve either a standalone hydrocity .sb3 or a release-hydrocity.ts directory containing release.json
export async function resolveHydrocityInput(inputPath: string): Promise<{
  archivePath: string
  releaseJsonPath: string | null
  releaseReceipt: Record<string, any> | null
}> {
  const resolved = resolve(inputPath)
  const info = await stat(resolved)
  if (!info.isDirectory()) {
    return {archivePath: resolved, releaseJsonPath: null, releaseReceipt: null}
  }
  const releaseJsonPath = join(resolved, 'release.json')
  const receipt = JSON.parse(await readFile(releaseJsonPath, 'utf8'))
  const file = receipt?.archive?.file
  if (typeof file !== 'string' || file !== basename(file)) {
    throw new Error('Invalid archive.file in ' + releaseJsonPath)
  }
  const archivePath = join(resolved, file)
  const bytes = await readFile(archivePath)
  if (bytes.length !== receipt.archive.byteLength) {
    throw new Error(`Hydrocity release byteLength mismatch: expected ${receipt.archive.byteLength}, got ${bytes.length}`)
  }
  const actualSha = sha256(bytes)
  if (actualSha !== receipt.archive.sha256) {
    throw new Error(`Hydrocity release sha256 mismatch: expected ${receipt.archive.sha256}, got ${actualSha}`)
  }
  return {archivePath, releaseJsonPath, releaseReceipt: receipt}
}

// read optional compiled.slots manifest and merge with built-in compact scene register bindings
export async function loadCompactSlots(
  archivePath: string,
  archiveSha256: string,
  manifestPath?: string,
): Promise<{slots: SlotMap, manifestUsed: string | null}> {
  const slots: SlotMap = {}
  for (const [name, index] of Object.entries(COMPACT_SCENE_REGISTERS)) {
    slots['builtin_' + name] = [0, index, name]
  }
  const candidate = manifestPath ? resolve(manifestPath) : archivePath.replace(/\.sb3$/i, '.json')
  let raw: string | null = null
  try {
    raw = await readFile(candidate, 'utf8')
  } catch (error: any) {
    if (manifestPath || error?.code !== 'ENOENT') throw error
  }
  if (!raw) return {slots, manifestUsed: null}
  const parsed = JSON.parse(raw)
  if (manifestPath && typeof parsed.sha256 === 'string' && parsed.sha256 !== archiveSha256) {
    throw new Error(`Manifest ${candidate} describes another archive than ${archivePath}`)
  }
  if (parsed?.compiled?.slots && typeof parsed.compiled.slots === 'object') {
    for (const [key, entry] of Object.entries<any>(parsed.compiled.slots)) {
      if (Array.isArray(entry) && entry.length === 3) {
        slots[key] = [Number(entry[0]), Number(entry[1]), String(entry[2])]
      }
    }
  }
  return {slots, manifestUsed: candidate}
}

// inspect sb3 archive limits statically before launching a browser
export async function inspectArchiveStatic(
  archivePath: string,
  options: {saveLimit: number, assetLimit: number, strictAssetLt?: boolean},
): Promise<StaticArchiveSummary> {
  const bytes = await readFile(archivePath)
  const zip = await require('jszip').loadAsync(bytes)
  const projectFile = zip.file('project.json')
  if (!projectFile) throw new Error('Archive missing project.json: ' + archivePath)
  const projectBuf: Buffer = await projectFile.async('nodebuffer')
  const project = JSON.parse(projectBuf.toString('utf8'))
  const extensionProblems = scratchExtensionProblems(project)

  let maxListLength = {target: '', list: '', length: 0}
  const referencedAssets = new Set<string>()
  for (const target of project.targets ?? []) {
    for (const [listName, items] of Object.values<[string, unknown[]]>(target.lists ?? {})) {
      if (Array.isArray(items) && items.length > maxListLength.length) {
        maxListLength = {target: target.name, list: listName, length: items.length}
      }
    }
    for (const item of [...(target.costumes ?? []), ...(target.sounds ?? [])]) {
      if (item.md5ext) referencedAssets.add(item.md5ext)
    }
  }

  let largestAsset = {name: '', bytes: 0}
  for (const name of referencedAssets) {
    const entry = zip.file(name)
    if (!entry) throw new Error('Archive missing referenced asset: ' + name)
    const data: Buffer = await entry.async('nodebuffer')
    const md5 = createHash('md5').update(data).digest('hex')
    if (md5 !== name.split('.')[0]) throw new Error('An asset does not match its MD5 file name in ' + archivePath)
    if (data.length > largestAsset.bytes) largestAsset = {name, bytes: data.length}
  }

  const withinAssetLimit = options.strictAssetLt
    ? largestAsset.bytes < options.assetLimit
    : largestAsset.bytes <= options.assetLimit
  return {
    path: archivePath,
    sha256: sha256(bytes),
    archiveBytes: bytes.length,
    projectJsonBytes: projectBuf.length,
    projectJsonSha256: sha256(projectBuf),
    targetCount: (project.targets ?? []).length,
    assetCount: referencedAssets.size,
    largestAsset,
    maxListLength,
    extensionProblems,
    withinSaveLimit: projectBuf.length <= options.saveLimit,
    withinAssetLimit,
    withinListLimit: maxListLength.length <= SCRATCH_LIST_LIMIT,
  }
}

export function missingRequiredFlags(spec: CaseSpec, opts: CliOptions): string[] {
  const missing: string[] = []
  for (const flag of spec.requiredFlags) {
    if (flag === '--compact' && !opts.compact) missing.push(flag)
    else if (flag === '--hydrocity' && !opts.hydrocity) missing.push(flag)
    else if (flag === '--campaign-keys' && !opts.campaignKeys) missing.push(flag)
    else if (flag === '--campaign-reference' && !opts.campaignReference) missing.push(flag)
  }
  return missing
}
