// tools/capacity/capacity-inputs.ts
// path isolation, live pointer checks, stage discovery & cryptographic receipt validation for capacity runs

import {isDeepStrictEqual} from 'node:util'
import {lstat, open, readdir, realpath, stat} from 'node:fs/promises'
import {constants, lstatSync, readlinkSync, realpathSync} from 'node:fs'
import {basename, dirname, isAbsolute, join, relative, resolve, sep} from 'node:path'
import {fileURLToPath} from 'node:url'
import {POINTER_SCHEMA, pointerId, pointerName, receiptRoot, sourceRoot} from '../core/archives.mjs'
import {TIERS} from '../core/tiers.mjs'
import {edit, media, sha} from '../core/toolkit.mjs'
import {checkArchiveClones, mapBudget} from '../build/map-budget.ts'
import {simulationZone} from './capacity-rates.ts'
import campaign from '../../engine/maps.json' with {type: 'json'}
import type {AssetBaseline, CloneReserve, ZoneComposition} from './capacity-types.ts'

export const CAPACITY_REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
export const CAPACITY_PHYSICAL_REPO_ROOT = realpathSync(CAPACITY_REPO_ROOT)
export const CAPACITY_LIVE_ZONES_DIR = join(CAPACITY_REPO_ROOT, 'zones')
export const CAPACITY_PHYSICAL_LIVE_ZONES_DIR = lstatSync(CAPACITY_LIVE_ZONES_DIR, {throwIfNoEntry: false})
  ? realpathSync(CAPACITY_LIVE_ZONES_DIR)
  : join(CAPACITY_PHYSICAL_REPO_ROOT, 'zones')

const SHA256_RE = /^[a-f0-9]{64}$/
const SHA1_RE = /^[a-f0-9]{40}$/
const SHA12_RE = /^[a-f0-9]{12}$/
const SAFE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]*$/
const RELEASE_VERSION_RE = /^v[1-9][0-9]*$/
const POSITIVE_INT_TEXT_RE = /^[1-9]\d*$/
const CATALOG_UNSAFE_PATH_RE = /[\x00-\x1f\x7f<>:"|?*\\]/
const CATALOG_RESERVED_SEG_RE = /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i
const UNSAFE_ID_RE = /[<>&'"]/g
const UNSAFE_ID_MAP: Record<string, string> = {'<': 'lt', '>': 'gt', '&': 'amp', "'": 'apos', '"': 'quot'}
const LIVE_POINTER_PATTERN = 'zones/*/evidence/latest-build.json and latest-*-build.json'
const ZONE_START = ':s3k_zone_start'
const CLOCK_START = ':s3k_clock_start'
const LITERAL_FIELD_BY_OPCODE: Record<string, string> = {
  text: 'TEXT',
  math_number: 'NUM',
  math_positive_number: 'NUM',
  math_whole_number: 'NUM',
  math_integer: 'NUM',
  math_angle: 'NUM',
}
const LITERAL_PRIM_TAGS = new Set([4, 5, 6, 7, 8, 10])
const MEDIA_IMPORTS_CHUNK_BYTES = 64 * 1024
const MEDIA_IMPORTS_MAX_DEPTH = 64
const MEDIA_IMPORTS_MAX_TOP_KEYS = 1024
const MEDIA_IMPORTS_MAX_SCALAR_CHARS = 4096
const CATALOG_MAX_COUNT = 2 ** 40
const ASSET_DESCRIPTOR_JSON_LIMITS = Object.freeze({maxDepth: 16, maxMembersPerContainer: 250_000, maxNodes: 1_000_000})
const ASSET_MANIFEST_JSON_LIMITS = Object.freeze({maxDepth: 16, maxMembersPerContainer: 1_000_000, maxNodes: 8_000_000})

// mirrors tools/assets/catalog.py format & candidate schemas
const CATALOG_ZONES_S3 = ['angel-island', 'carnival-night', 'hydrocity', 'icecap', 'launch-base', 'marble-garden'] as const
const CATALOG_SK_ACT_COUNTS: Readonly<Record<string, number>> = {
  'mushroom-hill': 2,
  'flying-battery': 2,
  'sandopolis': 2,
  'lava-reef': 3,
  'hidden-palace': 1,
  'sky-sanctuary': 2,
  'death-egg': 3,
  'doomsday': 1,
}
const CATALOG_ZONES_SK = [
  'mushroom-hill', 'flying-battery', 'sandopolis', 'lava-reef', 'hidden-palace', 'sky-sanctuary', 'death-egg', 'doomsday',
] as const
const CATALOG_ZONES_ALL = [...CATALOG_ZONES_S3, ...CATALOG_ZONES_SK] as const
const CATALOG_ZONES_SK_SET = new Set<string>(CATALOG_ZONES_SK)
export const CATALOG_BASE = ['shared', 'characters', 'audio'] as const
export const CATALOG_RUNTIME_S3 = [...CATALOG_BASE, ...CATALOG_ZONES_S3.map(z => 'zones/' + z)]
export const CATALOG_RUNTIME = [...CATALOG_RUNTIME_S3, ...CATALOG_ZONES_SK.map(z => 'zones/' + z)]
const CATALOG_COMPACT = [...CATALOG_RUNTIME_S3, 'scratch-edition']
const CATALOG_COMPACT_SK = [...CATALOG_BASE, ...CATALOG_ZONES_SK.map(z => 'zones/' + z), 'scratch-sk']
const CATALOG_GROUPS_S3 = [...CATALOG_COMPACT, 'regeneration']
const CATALOG_GROUPS = [...CATALOG_RUNTIME, 'scratch-edition', 'scratch-sk', 'regeneration']
const CATALOG_GROUP_SET = new Set<string>(CATALOG_GROUPS)
const CATALOG_INDEX_FILE_TO_GROUP = new Map<string, string>(
  CATALOG_GROUPS.map(key => [key.replace('/', '-') + '.txt', key]),
)
const CATALOG_DATA_SUFFIXES = new Set(['.png', '.wav', '.mp3', '.flac', '.json', '.bin', '.unc', '.ttf', '.svg'])
const CATALOG_COMMANDS = new Set([
  ...CATALOG_ZONES_S3.flatMap(z => [1, 2].map(act => `scratch_edition/records/commands/act-${z}-${act}.txt`)),
  'scratch_edition/records/commands/dictionary.txt',
  'scratch_edition/records/commands/lookups.json',
  'scratch_edition/records/commands/program.txt',
])
const CATALOG_COMMANDS_SK = new Set([
  ...CATALOG_ZONES_SK.flatMap(z =>
    Array.from({length: CATALOG_SK_ACT_COUNTS[z]}, (_, i) => `scratch_edition/sk/records/commands/act-${z}-${i + 1}.txt`),
  ),
  'scratch_edition/sk/records/commands/dictionary.txt',
  'scratch_edition/sk/records/commands/lookups.json',
  'scratch_edition/sk/records/commands/program.txt',
])
const CATALOG_REGENERATION_RE = new RegExp(
  `^reference/regeneration/(?:tools/media|zones/(?:${CATALOG_ZONES_ALL.join('|')})/intake)/[a-z0-9_-]+\\.(?:py|mjs)\\.json$`,
)
const CATALOG_HEX32_RE = /[0-9a-fA-F]{32}/
const CATALOG_ZONE_FORBIDDEN_RE = /\/(?:tapes|builds|generated|evidence|intake)\/|\/manifest\.json$/
const CATALOG_SPINDASH_REGEN = 'reference/regeneration/tools/media/prepare-advance-spindash.mjs.json'
const CATALOG_ENDING_INVENTORY = 'reference/ending/source-inventory-act1.json'
const CATALOG_SK_HELPERS = [
  'scratch_edition/actor.py',
  'scratch_edition/blocks.py',
  'scratch_edition/stored.py',
  'scratch_edition/sk/__init__.py',
  'scratch_edition/sk/content.py',
  'scratch_edition/sk/stored.py',
] as const
const CATALOG_SK_HELPERS_SET = new Set<string>(CATALOG_SK_HELPERS)
const CATALOG_REQUIRED_ROOT_FILES = ['assets.lock.json', '.nvmrc', 'package.json'] as const
const CATALOG_OPTIONAL_ROOT_FILES = ['.python-version', 'CREDITS.md'] as const
const CATALOG_ROOT_FILES_SET = new Set<string>([...CATALOG_REQUIRED_ROOT_FILES, ...CATALOG_OPTIONAL_ROOT_FILES])
const CATALOG_TERMINAL_ZONES = new Set(['sky-sanctuary', 'death-egg', 'doomsday'])
const CATALOG_EXTENSION_FILES = [
  'reference/turbowarp-extensions/README.md',
  'reference/turbowarp-extensions/clippingblending.js',
  'reference/turbowarp-extensions/clippingblending.patch',
  'reference/turbowarp-extensions/clippingblending.upstream.js',
  'reference/turbowarp-extensions/downloads.json',
  'reference/turbowarp-extensions/gamepad.js',
  'reference/turbowarp-extensions/local-storage.js',
] as const
const CATALOG_DEPENDENCY_SUFFIXES = ['.js', '.md', '.patch', '.json'] as const
const ASSET_FORMATS: Record<number, {groups: readonly string[]; compact: readonly string[]; compactSk: readonly string[]}> = {
  2: {groups: CATALOG_RUNTIME_S3, compact: [], compactSk: []},
  3: {groups: CATALOG_GROUPS_S3, compact: CATALOG_COMPACT, compactSk: []},
  4: {groups: CATALOG_GROUPS, compact: CATALOG_COMPACT, compactSk: CATALOG_COMPACT_SK},
}
const CANDIDATE_LOCK_FIELDS = [
  'candidate', 'trial', 'format', 'baseFormat', 'baseVersion', 'baseManifest',
  'version', 'manifest', 'groups', 'compact', 'compactSk',
  'added', 'updated', 'removed', 'excludedLocalEdits',
] as const
const CANDIDATE_MANIFEST_FIELDS = [
  'candidate', 'trial', 'format', 'baseFormat', 'baseVersion', 'baseManifest', 'version', 'entries',
] as const

// bounded receipt read caps (media-imports.json reaches ~228 MiB on 14-zone builds)
export const RECEIPT_READ_LIMITS = Object.freeze({
  smallJsonBytes: 32 * 1024 * 1024,
  compileJsonBytes: 128 * 1024 * 1024,
  assetManifestBytes: 256 * 1024 * 1024,
  mediaImportsBytes: 512 * 1024 * 1024,
})

export interface LivePointerSnapshot {
  pattern: string
  checkedFiles: Record<string, string>
  missingEvidenceDirs: string[]
}

export interface LivePointerVerification {
  pattern: string
  checkedCount: number
  checkedFiles: string[]
  missingEvidenceDirs: string[]
}

export interface ValidatedCompileSourceFile {
  path: string
  sha256: string
  byteLength: number
}

export interface ValidatedCompileReceipt {
  sha256: string
  destination: string | null
  plan: {
    manifestSha256: string
    baselineArtifactSha256: string
    sourceSetSha256: string
    candidateSha256: string
    sourceFiles: ValidatedCompileSourceFile[]
    preparedAssets?: number
    costs: Record<string, number>
    limits: Record<string, number>
  }
}

export interface ValidatedSettingsReceipt {
  inputSha256: string
  outputSha256: string
  inputByteLength: number
  outputByteLength: number
}

export interface ValidatedCompactionReceipt {
  inputSha256: string
  outputSha256: string
}

export interface HeldZone {
  id: string
  index: number
  // the real zone a synthetic copy stands in for (tools/build/build.mjs --replicate)
  source?: string
}

export interface ValidatedZonesReceipt {
  zones: HeldZone[]
  shared: string[] | null
  renamed: Record<string, Record<string, string>> | null
}

export interface ArchiveCloneCheck {
  zones: {id: string; source?: string; prefix?: string}[]
  acts: number[]
  profile: string
}

export interface SimulationGuard {
  position: number
  message: string
}

export interface SimulationReceiver {
  name: string
  message: string
  kind?: 'entry' | 'start' | 'clock' | 'clockStart'
  guard?: SimulationGuard | null
  hasBody?: boolean
}

export interface ValidatedReceipts {
  receiptsDir: string
  physicalReceiptsDir: string
  compile: ValidatedCompileReceipt
  settings: ValidatedSettingsReceipt
  compaction: ValidatedCompactionReceipt | null
  finalSha256: string
  finalByteLength: number | null
  owners: Record<string, string> | null
  tier: string | null
  zones: ValidatedZonesReceipt | null
  zoneCount: number | null
  composition: ZoneComposition | null
  clones: CloneReserve
  cloneCheck?: ArchiveCloneCheck
}

// what isolated-build.json says about its stage. composition stays unparsed until it is compared with the receipts
export interface StageRecord {
  replicate: number | null
  composition: unknown
  assets: AssetBaseline | null
  assetZones?: Set<string>
}

export interface ResolvedCapacityInputs {
  isolatedRoot: string | null
  physicalIsolatedRoot: string | null
  archiveId: string | null
  artifactPath: string | null
  workspaceDir: string | null
  receiptsDir: string | null
  expectedArchiveSha256: string | null
  expectedArchiveByteLength: number | null
  expectedCompiledSha256: string | null
  expectedTier: string | null
  zoneBinding?: ZoneBinding
  stageRecord?: StageRecord
  expectedZoneCount: number | null
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function assertSha256(value: unknown, label: string): string {
  if (typeof value !== 'string' || !SHA256_RE.test(value)) {
    throw new Error(`${label} must be a 64-character lowercase SHA-256 hex digest`)
  }
  return value
}

function assertNonEmptyString(value: unknown, label: string): string {
  if (typeof value !== 'string' || value.length === 0 || value.includes('\0')) {
    throw new Error(`${label} must be a non-empty string`)
  }
  return value
}

function assertNonNegativeInt(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) {
    throw new Error(`${label} must be a non-negative integer`)
  }
  return value
}

function assertNumberRecord(value: unknown, label: string): Record<string, number> {
  if (!isPlainObject(value)) throw new Error(`${label} must be a JSON object`)
  const out: Record<string, number> = {}
  for (const [key, item] of Object.entries(value)) {
    if (typeof item !== 'number' || !Number.isFinite(item)) {
      throw new Error(`${label}.${key} must be a finite number`)
    }
    out[key] = item
  }
  return out
}

// true when candidate equals parent or sits beneath it without treating "..foo" as a parent segment
export function isInside(parent: string, candidate: string): boolean {
  const rel = relative(resolve(parent), resolve(candidate))
  if (rel === '') return true
  if (rel === '..' || isAbsolute(rel)) return false
  return !rel.startsWith(`..${sep}`) && !rel.startsWith('../')
}

export function isStrictlyInside(parent: string, candidate: string): boolean {
  const rel = relative(resolve(parent), resolve(candidate))
  if (rel === '' || rel === '..' || isAbsolute(rel)) return false
  return !rel.startsWith(`..${sep}`) && !rel.startsWith('../')
}

// resolve physical target even when leaf directories do not exist yet or traverse a dangling symlink
export function resolvePhysicalPath(target: string, maxHops = 40): string {
  let current = resolve(target)
  for (let hop = 0; hop <= maxHops; hop++) {
    let existing = current
    while (!lstatSync(existing, {throwIfNoEntry: false})) {
      const next = dirname(existing)
      if (next === existing) return current
      existing = next
    }
    const suffix = relative(existing, current)
    try {
      const realExisting = realpathSync(existing)
      return suffix ? resolve(realExisting, suffix) : realExisting
    } catch (error: any) {
      if (error?.code !== 'ENOENT') throw error
      let linkAt = existing
      while (true) {
        const entry = lstatSync(linkAt, {throwIfNoEntry: false})
        if (entry?.isSymbolicLink()) {
          const linkParent = realpathSync(dirname(linkAt))
          const linkTarget = resolve(linkParent, readlinkSync(linkAt))
          const tail = relative(linkAt, current)
          current = tail ? resolve(linkTarget, tail) : linkTarget
          break
        }
        const next = dirname(linkAt)
        if (next === linkAt) throw error
        linkAt = next
      }
    }
  }
  throw new Error('Too many symbolic links while resolving ' + target)
}

function isProtectedPath(candidate: string): boolean {
  return (
    candidate === CAPACITY_REPO_ROOT ||
    candidate === CAPACITY_PHYSICAL_REPO_ROOT ||
    isInside(CAPACITY_LIVE_ZONES_DIR, candidate) ||
    isInside(CAPACITY_PHYSICAL_LIVE_ZONES_DIR, candidate)
  )
}

// refuse any write or stage path targeting the live zones/ tree or repo root directly (lexical & physical)
export function assertSafeOutputPath(target: string, flag: string): string {
  const resolved = resolve(target)
  const physical = resolvePhysicalPath(resolved)
  if (isProtectedPath(resolved) || isProtectedPath(physical)) {
    throw new Error(`${flag} must be isolated outside ${CAPACITY_LIVE_ZONES_DIR} and repo root (got ${resolved})`)
  }
  return resolved
}

// verify a named output file under dir stays physically inside dir and outside protected trees
export function assertSafeOutputFilePath(dir: string, fileName: string, flag: string): string {
  const dirResolved = resolve(dir)
  const dirPhysical = resolvePhysicalPath(dirResolved)
  const fileResolved = assertSafeOutputPath(join(dirResolved, fileName), flag)
  const filePhysical = resolvePhysicalPath(fileResolved)
  if (!isStrictlyInside(dirResolved, fileResolved) || !isStrictlyInside(dirPhysical, filePhysical)) {
    throw new Error(`${flag} file ${fileName} resolves outside ${dirResolved}`)
  }
  const existing = lstatSync(fileResolved, {throwIfNoEntry: false})
  if (existing?.isSymbolicLink()) {
    throw new Error(`${flag} refuses to write through symbolic link ${fileResolved}`)
  }
  if (existing && (!existing.isFile() || existing.nlink !== 1)) {
    throw new Error(`${flag} needs a regular file without additional hard links: ${fileResolved}`)
  }
  return fileResolved
}

export function assertValidArchiveId(raw: string): string {
  if (!SAFE_ID_RE.test(raw)) {
    throw new Error(`Invalid --archive id "${raw}"; expected letters, digits, dashes or underscores`)
  }
  return raw
}

export function assertValidZoneId(raw: unknown, label: string): string {
  if (typeof raw !== 'string' || !SAFE_ID_RE.test(raw)) {
    throw new Error(`Invalid zone id in ${label}: ${String(raw)}`)
  }
  return raw
}

export function assertValidTier(value: unknown, label: string): string {
  if (typeof value !== 'string' || !Object.hasOwn(TIERS, value)) {
    throw new Error(`${label} must be one of ${Object.keys(TIERS).join(', ')} (got ${String(value)})`)
  }
  return value
}

// validate a normalized workspace-relative path matching toolkit workspaceRelativePathV2 rules
export function assertWorkspaceRelativePath(value: unknown, label: string): string {
  if (typeof value !== 'string' || value.length === 0 || value.length > 4096 || value.includes('\0')) {
    throw new Error(`${label} must be a non-empty relative path`)
  }
  if (value.startsWith('/') || value.includes('\\') || /^[A-Za-z]:/.test(value)) {
    throw new Error(`${label} must be a normalized relative path without leading slash or drive prefix: ${value}`)
  }
  if (value.split('/').some(segment => !segment || segment === '.' || segment === '..')) {
    throw new Error(`${label} contains an invalid path segment: ${value}`)
  }
  return value
}

// check lexical & physical containment inside rootDir and stat the resolved entry
async function resolveContainedPath(
  rootDir: string,
  physicalRootDir: string,
  candidatePath: string,
  label: string,
  options: {noSymlinks?: boolean} = {},
  entryLabel = label,
) {
  const rootResolved = resolve(rootDir)
  const resolved = resolve(rootResolved, candidatePath)
  if (!isStrictlyInside(rootResolved, resolved)) {
    throw new Error(`${label} escapes ${rootResolved}: ${candidatePath}`)
  }
  if (options.noSymlinks) {
    let entry
    try {
      entry = await lstat(resolved)
    } catch (error: any) {
      throw new Error(`${entryLabel} is missing or unreadable (${error?.code ?? 'error'}): ${resolved}`)
    }
    if (entry.isSymbolicLink()) {
      throw new Error(`${entryLabel} must not be a symbolic link: ${resolved}`)
    }
  }
  let physical: string
  try {
    physical = await realpath(resolved)
  } catch (error: any) {
    throw new Error(`${entryLabel} is missing or unreadable (${error?.code ?? 'error'}): ${resolved}`)
  }
  if (!isStrictlyInside(physicalRootDir, physical)) {
    throw new Error(`${entryLabel} resolves outside ${rootResolved}: ${physical}`)
  }
  if (options.noSymlinks && physical !== join(physicalRootDir, relative(rootResolved, resolved))) {
    throw new Error(`${entryLabel} resolves outside its canonical location: ${resolved}`)
  }
  const info = await stat(physical)
  return {resolved, physical, info}
}

export async function resolveContainedFile(
  rootDir: string,
  physicalRootDir: string,
  candidatePath: string,
  label: string,
  options: {noSymlinks?: boolean} = {},
): Promise<{resolved: string; physical: string; size: number}> {
  const {resolved, physical, info} = await resolveContainedPath(rootDir, physicalRootDir, candidatePath, label, options)
  if (!info.isFile()) throw new Error(`${label} must be a regular file: ${resolved}`)
  return {resolved, physical, size: info.size}
}

export async function resolveContainedDir(
  rootDir: string,
  physicalRootDir: string,
  candidatePath: string,
  label: string,
  options: {noSymlinks?: boolean} = {},
): Promise<{resolved: string; physical: string}> {
  const {resolved, physical, info} = await resolveContainedPath(rootDir, physicalRootDir, candidatePath, label, options, `${label} directory`)
  if (!info.isDirectory()) throw new Error(`${label} must be a directory: ${resolved}`)
  return {resolved, physical}
}

const READ_FLAGS = constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK

// cap the allocation and read from the same descriptor we inspected
export async function readBoundedFile(filePath: string, maxBytes: number, label: string, owned = false): Promise<Buffer> {
  const handle = await open(filePath, READ_FLAGS)
  try {
    const info = await handle.stat()
    if (!info.isFile()) throw new Error(`${label} must be a regular file: ${filePath}`)
    if (owned && info.nlink !== 1) throw new Error(`${label} must have a single link: ${filePath}`)
    if (info.size > maxBytes) {
      throw new Error(`${label} size ${info.size} bytes exceeds read limit of ${maxBytes} bytes: ${filePath}`)
    }
    const bytes = Buffer.allocUnsafe(info.size)
    let offset = 0
    while (offset < info.size) {
      const {bytesRead} = await handle.read(bytes, offset, info.size - offset, null)
      if (bytesRead === 0) break
      offset += bytesRead
    }
    const end = await handle.stat()
    if (offset !== info.size || end.size !== info.size || end.ctimeMs !== info.ctimeMs) {
      throw new Error(`${label} changed while reading: ${filePath}`)
    }
    return bytes
  } finally {
    await handle.close()
  }
}

export async function readBoundedJson<T>(filePath: string, maxBytes: number, label: string): Promise<T> {
  const bytes = await readBoundedFile(filePath, maxBytes, label, true)
  try {
    return JSON.parse(bytes.toString('utf8')) as T
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    throw new Error(`Malformed JSON in ${label} (${filePath}): ${message}`)
  }
}

async function existsEntry(path: string): Promise<boolean> {
  try {
    await lstat(path)
    return true
  } catch (error: any) {
    if (error?.code === 'ENOENT') return false
    throw error
  }
}

// track build pointers only, distinguishing missing evidence directories from unreadable ones
export async function snapshotLivePointers(): Promise<LivePointerSnapshot> {
  const zoneEntries = await readdir(CAPACITY_LIVE_ZONES_DIR, {withFileTypes: true}).catch((error: any) => {
    throw new Error(`Unable to read live zones directory ${CAPACITY_LIVE_ZONES_DIR}: ${error?.code ?? error}`)
  })
  const checkedFiles: Record<string, string> = {}
  const missingEvidenceDirs: string[] = []
  for (const zoneEntry of zoneEntries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))) {
    if (!zoneEntry.isDirectory()) continue
    const evDir = join(CAPACITY_LIVE_ZONES_DIR, zoneEntry.name, 'evidence')
    let entries
    try {
      entries = await readdir(evDir, {withFileTypes: true})
    } catch (error: any) {
      if (error?.code === 'ENOENT') {
        missingEvidenceDirs.push(relative(CAPACITY_REPO_ROOT, evDir))
        continue
      }
      throw new Error(`Unreadable live evidence directory ${evDir} (${error?.code ?? 'error'})`)
    }
    const physicalEvDir = await realpath(evDir)
    for (const fileEntry of entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))) {
      if (!pointerId(fileEntry.name)) continue
      const full = join(evDir, fileEntry.name)
      const contained = await resolveContainedFile(evDir, physicalEvDir, fileEntry.name, 'live pointer')
      const bytes = await readBoundedFile(contained.physical, RECEIPT_READ_LIMITS.smallJsonBytes, 'live pointer', true)
      checkedFiles[relative(CAPACITY_REPO_ROOT, full)] = sha(bytes)
    }
  }
  return {pattern: LIVE_POINTER_PATTERN, checkedFiles, missingEvidenceDirs}
}

export async function verifyLivePointersUnchanged(before: LivePointerSnapshot): Promise<LivePointerVerification> {
  const after = await snapshotLivePointers()
  const beforeKeys = Object.keys(before.checkedFiles).sort()
  const afterKeys = Object.keys(after.checkedFiles).sort()
  for (const path of beforeKeys) {
    if (!(path in after.checkedFiles)) {
      throw new Error('Isolation violation: live pointer removed: ' + path)
    }
    if (after.checkedFiles[path] !== before.checkedFiles[path]) {
      throw new Error('Isolation violation: live pointer changed: ' + path)
    }
  }
  for (const path of afterKeys) {
    if (!(path in before.checkedFiles)) {
      throw new Error('Isolation violation: unexpected live pointer created: ' + path)
    }
  }
  return {
    pattern: after.pattern,
    checkedCount: afterKeys.length,
    checkedFiles: afterKeys,
    missingEvidenceDirs: after.missingEvidenceDirs,
  }
}

function parseCompileReceipt(raw: unknown, filePath: string): ValidatedCompileReceipt {
  if (!isPlainObject(raw)) throw new Error(`compile.json must be an object: ${filePath}`)
  const compileSha = assertSha256(raw.sha256, 'compile.json sha256')
  const destination = raw.destination === undefined ? null : assertNonEmptyString(raw.destination, 'compile.json destination')
  if (!isPlainObject(raw.plan)) throw new Error(`compile.json plan must be an object: ${filePath}`)
  const plan = raw.plan
  const manifestSha256 = assertSha256(plan.manifestSha256, 'compile.json plan.manifestSha256')
  const baselineArtifactSha256 = assertSha256(plan.baselineArtifactSha256, 'compile.json plan.baselineArtifactSha256')
  const sourceSetSha256 = assertSha256(plan.sourceSetSha256, 'compile.json plan.sourceSetSha256')
  const candidateSha256 = assertSha256(plan.candidateSha256, 'compile.json plan.candidateSha256')
  if (candidateSha256 !== compileSha) {
    throw new Error(`compile.json sha256 (${compileSha}) disagrees with plan.candidateSha256 (${candidateSha256})`)
  }
  if (!Array.isArray(plan.sourceFiles)) throw new Error(`compile.json plan.sourceFiles must be an array: ${filePath}`)
  const sourceFiles: ValidatedCompileSourceFile[] = plan.sourceFiles.map((entry, idx) => {
    if (!isPlainObject(entry)) throw new Error(`compile.json plan.sourceFiles[${idx}] must be an object`)
    return {
      path: assertWorkspaceRelativePath(entry.path, `compile.json plan.sourceFiles[${idx}].path`),
      sha256: assertSha256(entry.sha256, `compile.json plan.sourceFiles[${idx}].sha256`),
      byteLength: assertNonNegativeInt(entry.byteLength, `compile.json plan.sourceFiles[${idx}].byteLength`),
    }
  })
  const costs = assertNumberRecord(plan.costs, 'compile.json plan.costs')
  const limits = assertNumberRecord(plan.limits, 'compile.json plan.limits')
  for (const [key, value] of Object.entries(costs)) {
    if (value < 0) throw new Error(`compile.json plan.costs.${key} must be non-negative`)
  }
  for (const [key, value] of Object.entries(limits)) {
    if (value < 0) throw new Error(`compile.json plan.limits.${key} must be non-negative`)
  }
  if (plan.preparedAssets !== undefined && !Array.isArray(plan.preparedAssets)) {
    throw new Error('compile.json plan.preparedAssets must be an array')
  }
  return {
    sha256: compileSha,
    destination,
    plan: {
      manifestSha256, baselineArtifactSha256, sourceSetSha256, candidateSha256, sourceFiles, costs, limits,
      preparedAssets: plan.preparedAssets?.length,
    },
  }
}

function parseSettingsReceipt(raw: unknown, filePath: string): ValidatedSettingsReceipt {
  if (!isPlainObject(raw)) throw new Error(`settings.json must be an object: ${filePath}`)
  return {
    inputSha256: assertSha256(raw.inputSha256, 'settings.json inputSha256'),
    outputSha256: assertSha256(raw.outputSha256, 'settings.json outputSha256'),
    inputByteLength: assertNonNegativeInt(raw.inputByteLength, 'settings.json inputByteLength'),
    outputByteLength: assertNonNegativeInt(raw.outputByteLength, 'settings.json outputByteLength'),
  }
}

function parseCompactionReceipt(raw: unknown, filePath: string): ValidatedCompactionReceipt {
  if (!isPlainObject(raw)) throw new Error(`compaction.json must be an object: ${filePath}`)
  return {
    inputSha256: assertSha256(raw.inputSha256, 'compaction.json inputSha256'),
    outputSha256: assertSha256(raw.outputSha256, 'compaction.json outputSha256'),
  }
}

function parseOwnersReceipt(raw: unknown, filePath: string): Record<string, string> {
  if (!isPlainObject(raw)) throw new Error(`owners.json must be an object: ${filePath}`)
  const owners: Record<string, string> = {}
  for (const [key, value] of Object.entries(raw)) {
    if (typeof value !== 'string') throw new Error(`owners.json[${key}] must be a string: ${filePath}`)
    owners[key] = value
  }
  return owners
}

// read the ordered zones a zones.json or its build pointer lists
export function parseHeldZones(raw: unknown[], label: string): HeldZone[] {
  const seenIds = new Set<string>()
  return raw.map((entry, idx) => {
    if (!isPlainObject(entry)) throw new Error(`${label} zones[${idx}] must be an object`)
    const id = assertNonEmptyString(entry.id, `${label} zones[${idx}].id`)
    const index = assertNonNegativeInt(entry.index, `${label} zones[${idx}].index`)
    if (index !== idx + 1) throw new Error(`${label} zones[${idx}].index must be ${idx + 1} (got ${index})`)
    if (entry.preset !== undefined && !isDeepStrictEqual(entry.preset, {s3k_zone_index: index})) {
      throw new Error(`${label} zones[${idx}].preset must select zone ${index}`)
    }
    if (seenIds.has(id)) throw new Error(`${label} contains duplicate zone id "${id}"`)
    seenIds.add(id)
    if (entry.source === undefined) return {id, index}
    return {id, index, source: assertValidZoneId(entry.source, `${label} zones[${idx}].source`)}
  })
}

// order held zones as tools/build/build.mjs --replicate does, the real zones first and then each numbered round of copies
export function layoutHeldZones(realZones: string[], zoneCount: number): HeldZone[] {
  return Array.from({length: zoneCount}, (_, i) => {
    const source = realZones[i % realZones.length]
    const copy = Math.floor(i / realZones.length) + 1
    return copy === 1 ? {id: source, index: i + 1} : {id: `${source}-${copy}`, index: i + 1, source}
  })
}

// say what the held zones are from their recorded identities. a copy the build could not have placed there throws
export function describeZones(zones: HeldZone[], label = 'zones.json'): ZoneComposition {
  const realZones = zones.filter(zone => zone.source === undefined).map(zone => zone.id)
  if (realZones.length === 0) throw new Error(`${label} lists synthetic copies without a real zone`)
  const name = (zone: HeldZone) => zone.id + (zone.source === undefined ? ' (real)' : ` (copy of ${zone.source})`)
  for (const [i, expected] of layoutHeldZones(realZones, zones.length).entries()) {
    if (zones[i].id !== expected.id || zones[i].source !== expected.source) {
      throw new Error(`${label} zones[${i}] is ${name(zones[i])}, but the build puts ${name(expected)} there`)
    }
  }
  const campaignIds = campaign.zones.map(zone => zone.id)
  const unknown = realZones.filter(id => !campaignIds.includes(id))
  const missingZones = campaignIds.filter(id => !realZones.includes(id))
  const notes: string[] = []
  if (unknown.length) notes.push(`not campaign zones: ${unknown.join(', ')}`)
  else if (!isDeepStrictEqual(realZones, campaignIds.filter(id => realZones.includes(id)))) {
    notes.push('real zones are out of campaign order')
  }
  const copies = zones.flatMap(({id, index, source}) => source === undefined ? [] : [{id, source, index}])
  return {
    kind: copies.length ? 'replicated' : notes.length ? 'unverified' : missingZones.length ? 'partial' : 'campaign',
    realZones,
    copies,
    replicate: Math.ceil(zones.length / realZones.length),
    missingZones,
    notes,
  }
}

// weak evidence can cost a build its campaign label, but it never turns synthetic copies into real zones
function doubtZones(composition: ZoneComposition, note: string): ZoneComposition {
  const kind = composition.kind === 'replicated' ? 'replicated' : 'unverified'
  return {...composition, kind, notes: [...composition.notes, note]}
}

// hold isolated-build.json to the zones its receipts prove
function checkStageRecord(composition: ZoneComposition, record: StageRecord): ZoneComposition {
  if (record.assetZones) {
    for (const id of composition.realZones) {
      if (!record.assetZones.has(id)) throw new Error(`Staged asset descriptor lacks zone ${id} from zones.json`)
    }
  }
  if (record.composition !== undefined && !isDeepStrictEqual(record.composition, composition)) {
    throw new Error('isolated-build.json composition disagrees with zones.json')
  }
  if (record.replicate === null || record.replicate === composition.replicate) return composition
  const claim = `isolated-build.json replicate (${record.replicate}) disagrees with zones.json (${composition.replicate})`
  // older records kept the requested factor even when the zone count left it unused
  if (record.replicate < composition.replicate || record.composition !== undefined) throw new Error(claim)
  return doubtZones(composition, claim)
}

// check the clone reserve tools/build/build.mjs finish writes to its pointer against the maps each held zone loads
export function readCloneReserve(raw: unknown, zones: HeldZone[], acts: unknown, profile?: unknown): CloneReserve {
  if (raw === undefined) {
    return {status: 'missing', peak: null, acts: {}, worstMap: null, note: 'no build pointer with a clone budget'}
  }
  const label = 'stage build pointer clones'
  if (!isPlainObject(raw) || !Array.isArray(acts) || acts.some(act => typeof act !== 'number' || !Number.isSafeInteger(act) || act < 1)) {
    throw new Error(`${label} must be an object beside a positive integer acts array`)
  }
  const {maps, peak: rawPeak, ...rows} = raw
  const peak = assertNonNegativeInt(rawPeak, `${label}.peak`)
  const totals: Record<string, number> = {}
  for (const [act, row] of Object.entries(rows)) {
    totals[act] = assertNonNegativeInt((row as {total?: unknown} | null)?.total, `${label}.${act}.total`)
  }
  if (!isDeepStrictEqual(Object.keys(totals).sort(), acts.map(act => 'act' + act).sort())) {
    throw new Error(`${label} covers ${Object.keys(totals).join(', ') || 'no acts'}, not acts ${acts.join(', ')}`)
  }
  if (peak !== Math.max(...Object.values(totals))) throw new Error(`${label}.peak (${peak}) is not its largest act total`)
  if (maps === undefined) {
    return {status: 'unverified', peak, acts: totals, worstMap: null, note: 'older build pointer without a per-map reserve'}
  }
  if (profile === undefined) {
    return {status: 'unverified', peak, acts: totals, worstMap: null, note: 'no build profile for the per-map reserve'}
  }
  if (!isPlainObject(maps)) throw new Error(`${label}.maps must be an object`)
  const parts = zones.map(zone => clonePart(zone, maps[zone.id]))
  const expected = mapBudget(parts, acts, true, assertNonEmptyString(profile, 'stage build pointer profile'))
  if (!isDeepStrictEqual(raw, expected)) throw new Error(`${label} disagree with the required map populations`)
  const worstMap = Object.entries(expected.maps).flatMap(([id, rows]) =>
    Object.entries(rows).filter(([, row]) => row.total === peak).map(([act]) => id + '/' + act.slice(3)))[0]
  return {status: 'checked', peak, acts: totals, worstMap, note: null}
}

// recover the presentation and bird counts from the pointer. mapBudget checks them against the profile and routes
// before deriving the whole reserve, including numbered copies that release certification excludes.
function clonePart(zone: HeldZone, maps: unknown) {
  const label = 'stage build pointer clones.maps.' + zone.id
  if (!isPlainObject(maps)) throw new Error(label + ' must be an object')
  const route = campaign.zones.find(entry => entry.id === (zone.source ?? zone.id))
  const mapIds = route?.maps.filter(map => Object.hasOwn(maps, 'act' + map.act)).map(map => map.act) ?? []
  const cloneBudget: Record<string, unknown> = {}
  let peak = 0, birdSlots = 0
  for (const [key, row] of Object.entries(maps)) {
    const {hud, results, lives, options, code, birds} = assertNumberRecord(row, label + '.' + key)
    const total = hud + results + lives + options + code
    cloneBudget[key] = {hud, results, lives, options, code, total}
    peak = Math.max(peak, total)
    birdSlots = Math.max(birdSlots, birds)
  }
  return {
    zone: {...zone, prefix: heldPrefix(zone) ?? undefined},
    mapIds,
    presentation: {cloneBudget: {...cloneBudget, peak}},
    objects: {metadata: {placementAccounting: {maps, birdSlots}}},
  }
}

export function parseAssetBaseline(raw: unknown, label: string): AssetBaseline {
  if (!isPlainObject(raw) || (raw.source !== 'release' && raw.source !== 'candidate')) {
    throw new Error(`${label} must name a release or candidate source`)
  }
  return {
    source: raw.source,
    version: assertNonEmptyString(raw.version, `${label} version`),
    manifestSha256: assertSha256(raw.manifestSha256, `${label} manifest`),
  }
}

function parseZonesReceipt(raw: unknown, filePath: string): ValidatedZonesReceipt {
  if (!isPlainObject(raw) || !Array.isArray(raw.zones) || raw.zones.length === 0) {
    throw new Error(`zones.json must be an object with a non-empty zones array: ${filePath}`)
  }
  const zones = parseHeldZones(raw.zones, 'zones.json')
  let shared: string[] | null = null
  if (raw.shared !== undefined) {
    if (!Array.isArray(raw.shared) || raw.shared.some(item => typeof item !== 'string' || item.length === 0)) {
      throw new Error(`zones.json shared must be an array of non-empty target names: ${filePath}`)
    }
    shared = [...raw.shared]
  }
  let renamed: Record<string, Record<string, string>> | null = null
  if (raw.renamed !== undefined) {
    if (!isPlainObject(raw.renamed)) throw new Error(`zones.json renamed must be an object: ${filePath}`)
    renamed = {}
    for (const zone of zones) {
      const zoneMap = raw.renamed[zone.id]
      if (!isPlainObject(zoneMap)) throw new Error(`zones.json renamed missing mapping for zone "${zone.id}"`)
      const cleanMap: Record<string, string> = {}
      for (const [src, dst] of Object.entries(zoneMap)) {
        cleanMap[src] = assertNonEmptyString(dst, `zones.json renamed.${zone.id}.${src}`)
      }
      renamed[zone.id] = cleanMap
    }
  }
  if (!shared || !renamed || Object.keys(raw.renamed as object).length !== zones.length) {
    throw new Error('zones.json must identify its shared targets and every zone mapping')
  }
  return {zones, shared, renamed}
}

// stream-parse media-imports.json with strict RFC 8259 syntax & depth/byte bounds to extract validated top-level metadata
export async function readMediaImportsMetadata(
  filePath: string,
  maxBytes = RECEIPT_READ_LIMITS.mediaImportsBytes,
): Promise<{tier: string | null}> {
  const preStat = await stat(filePath)
  if (!preStat.isFile()) throw new Error(`receipt media-imports.json must be a regular file: ${filePath}`)
  if (preStat.size > maxBytes) {
    throw new Error(`receipt media-imports.json size ${preStat.size} bytes exceeds read limit of ${maxBytes} bytes: ${filePath}`)
  }

  const stack: Array<'{' | '['> = []
  let expect: 'root' | 'obj-key-or-end' | 'obj-key' | 'obj-colon' | 'value' | 'arr-val-or-end' | 'after-val' = 'root'
  let tok: null | 'string' | 'number' | 'literal' = null
  let strEsc = false
  let strUni = 0
  let strCapture = false
  let strIsKey = false
  let strBuf = ''
  let litTarget: 'true' | 'false' | 'null' = 'true'
  let litIdx = 0
  let numState: 'sign' | 'zero' | 'int' | 'dot' | 'frac' | 'exp-sign' | 'exp-digit' | 'exp' = 'int'
  let numCapture = false
  let numBuf = ''
  const seenTopKeys = new Set<string>()
  let currentTopKey: string | null = null
  let tier: string | null = null

  const fail = (reason: string): never => {
    throw new Error(`Malformed JSON in receipt media-imports.json (${filePath}): ${reason}`)
  }

  const rejectTopLevelScalar = (kind: string) => {
    if (stack.length !== 1) return
    if (currentTopKey === 'tier') fail(`top-level tier must be a string (got ${kind})`)
    if (currentTopKey === 'preserved' || currentTopKey === 'imports') {
      fail(`top-level ${currentTopKey} must be a JSON array (got ${kind})`)
    }
    if (currentTopKey === 'decodedImportedFrameBytes' || currentTopKey === 'textureBytes') {
      if (kind !== 'number') fail(`top-level ${currentTopKey} must be a non-negative integer (got ${kind})`)
    }
  }

  const finishNumber = () => {
    if (numState !== 'zero' && numState !== 'int' && numState !== 'frac' && numState !== 'exp') {
      fail('incomplete number token')
    }
    if (stack.length === 1) {
      rejectTopLevelScalar('number')
      if (currentTopKey === 'decodedImportedFrameBytes' || currentTopKey === 'textureBytes') {
        assertNonNegativeInt(Number(numBuf), `media-imports.json ${currentTopKey}`)
      }
      currentTopKey = null
    }
    tok = null
    expect = 'after-val'
  }

  const isWs = (code: number) => code === 0x20 || code === 0x09 || code === 0x0a || code === 0x0d
  const isHex = (code: number) =>
    (code >= 0x30 && code <= 0x39) || (code >= 0x41 && code <= 0x46) || (code >= 0x61 && code <= 0x66)

  const processText = (text: string) => {
    const len = text.length
    let i = 0
    while (i < len) {
      if (tok === 'string') {
        if (!strCapture && !strEsc && strUni === 0) {
          while (i < len) {
            const c = text.charCodeAt(i)
            if (c < 0x20) fail('unescaped control character in string')
            if (c === 0x22 || c === 0x5c) break
            i++
          }
          if (i >= len) break
        }
        const ch = text[i]
        const code = text.charCodeAt(i)
        i++
        if (strUni > 0) {
          if (!isHex(code)) fail('invalid unicode escape in string')
          if (strCapture) {
            if (strBuf.length >= MEDIA_IMPORTS_MAX_SCALAR_CHARS) fail('top-level string exceeds metadata capture cap')
            strBuf += ch
          }
          strUni--
          continue
        }
        if (strEsc) {
          if (
            ch !== '"' &&
            ch !== '\\' &&
            ch !== '/' &&
            ch !== 'b' &&
            ch !== 'f' &&
            ch !== 'n' &&
            ch !== 'r' &&
            ch !== 't' &&
            ch !== 'u'
          ) {
            fail('invalid escape sequence in string')
          }
          if (strCapture) {
            if (strBuf.length >= MEDIA_IMPORTS_MAX_SCALAR_CHARS) fail('top-level string exceeds metadata capture cap')
            strBuf += ch
          }
          strEsc = false
          if (ch === 'u') strUni = 4
          continue
        }
        if (code < 0x20) fail('unescaped control character in string')
        if (ch === '\\') {
          if (strCapture) {
            if (strBuf.length >= MEDIA_IMPORTS_MAX_SCALAR_CHARS) fail('top-level string exceeds metadata capture cap')
            strBuf += ch
          }
          strEsc = true
          continue
        }
        if (ch === '"') {
          tok = null
          if (strIsKey) {
            if (stack.length === 1) {
              const key = JSON.parse('"' + strBuf + '"') as string
              if (seenTopKeys.has(key)) fail(`duplicate top-level key "${key}"`)
              if (seenTopKeys.size >= MEDIA_IMPORTS_MAX_TOP_KEYS) fail('too many top-level keys')
              seenTopKeys.add(key)
              currentTopKey = key
            }
            expect = 'obj-colon'
          } else {
            if (stack.length === 1) {
              if (currentTopKey === 'tier') {
                const value = JSON.parse('"' + strBuf + '"') as string
                tier = assertValidTier(value, 'media-imports.json tier')
              } else {
                rejectTopLevelScalar('string')
              }
              currentTopKey = null
            }
            expect = 'after-val'
          }
          continue
        }
        if (strCapture) {
          if (strBuf.length >= MEDIA_IMPORTS_MAX_SCALAR_CHARS) fail('top-level string exceeds metadata capture cap')
          strBuf += ch
        }
        continue
      }

      if (tok === 'literal') {
        const ch = text[i]
        if (ch !== litTarget[litIdx]) fail(`invalid literal token near "${ch}"`)
        i++
        litIdx++
        if (litIdx === litTarget.length) {
          if (stack.length === 1) {
            rejectTopLevelScalar(litTarget)
            currentTopKey = null
          }
          tok = null
          expect = 'after-val'
        }
        continue
      }

      if (tok === 'number') {
        const ch = text[i]
        const code = text.charCodeAt(i)
        const isDigit = code >= 0x30 && code <= 0x39
        if (numState === 'sign') {
          if (ch === '0') numState = 'zero'
          else if (code >= 0x31 && code <= 0x39) numState = 'int'
          else fail('invalid number after minus sign')
        } else if (numState === 'zero') {
          if (ch === '.') numState = 'dot'
          else if (ch === 'e' || ch === 'E') numState = 'exp-sign'
          else if (isWs(code) || ch === ',' || ch === '}' || ch === ']') {
            finishNumber()
            continue
          } else fail('invalid leading zero in number')
        } else if (numState === 'int') {
          if (isDigit) numState = 'int'
          else if (ch === '.') numState = 'dot'
          else if (ch === 'e' || ch === 'E') numState = 'exp-sign'
          else if (isWs(code) || ch === ',' || ch === '}' || ch === ']') {
            finishNumber()
            continue
          } else fail('invalid character in number')
        } else if (numState === 'dot') {
          if (isDigit) numState = 'frac'
          else fail('expected digit after decimal point')
        } else if (numState === 'frac') {
          if (isDigit) numState = 'frac'
          else if (ch === 'e' || ch === 'E') numState = 'exp-sign'
          else if (isWs(code) || ch === ',' || ch === '}' || ch === ']') {
            finishNumber()
            continue
          } else fail('invalid character in fractional number')
        } else if (numState === 'exp-sign') {
          if (ch === '+' || ch === '-') numState = 'exp-digit'
          else if (isDigit) numState = 'exp'
          else fail('invalid exponent in number')
        } else if (numState === 'exp-digit') {
          if (isDigit) numState = 'exp'
          else fail('expected digit in exponent')
        } else if (numState === 'exp') {
          if (isDigit) numState = 'exp'
          else if (isWs(code) || ch === ',' || ch === '}' || ch === ']') {
            finishNumber()
            continue
          } else fail('invalid character in exponent')
        }
        if (numCapture) {
          if (numBuf.length >= 64) fail('top-level numeric metadata exceeds length cap')
          numBuf += ch
        }
        i++
        continue
      }

      const code = text.charCodeAt(i)
      if (isWs(code)) {
        i++
        continue
      }
      const ch = text[i]
      i++

      if (expect === 'root') {
        if (ch !== '{') fail('root must be a JSON object')
        stack.push('{')
        expect = 'obj-key-or-end'
        continue
      }
      if (expect === 'obj-key-or-end' || expect === 'obj-key') {
        if (ch === '}' && expect === 'obj-key-or-end') {
          stack.pop()
          if (stack.length === 1) currentTopKey = null
          expect = 'after-val'
          continue
        }
        if (ch !== '"') fail(`expected object key, got "${ch}"`)
        tok = 'string'
        strIsKey = true
        strCapture = stack.length === 1
        strBuf = ''
        strEsc = false
        strUni = 0
        continue
      }
      if (expect === 'obj-colon') {
        if (ch !== ':') fail(`expected ":", got "${ch}"`)
        expect = 'value'
        continue
      }
      if (expect === 'after-val') {
        if (stack.length === 0) fail(`unexpected trailing token "${ch}"`)
        const container = stack[stack.length - 1]
        if (ch === ',') {
          expect = container === '{' ? 'obj-key' : 'value'
          continue
        }
        if (ch === '}' && container === '{') {
          stack.pop()
          if (stack.length === 1) currentTopKey = null
          expect = 'after-val'
          continue
        }
        if (ch === ']' && container === '[') {
          stack.pop()
          if (stack.length === 1) currentTopKey = null
          expect = 'after-val'
          continue
        }
        fail(`expected "," or closing delimiter, got "${ch}"`)
      }
      // expect === 'value' || expect === 'arr-val-or-end'
      if (ch === ']' && expect === 'arr-val-or-end') {
        stack.pop()
        if (stack.length === 1) currentTopKey = null
        expect = 'after-val'
        continue
      }
      if (ch === '{') {
        if (stack.length === 1) rejectTopLevelScalar('object')
        if (stack.length >= MEDIA_IMPORTS_MAX_DEPTH) fail(`JSON nesting depth exceeds ${MEDIA_IMPORTS_MAX_DEPTH}`)
        stack.push('{')
        expect = 'obj-key-or-end'
        continue
      }
      if (ch === '[') {
        if (stack.length === 1 && currentTopKey !== 'preserved' && currentTopKey !== 'imports') {
          rejectTopLevelScalar('array')
        }
        if (stack.length >= MEDIA_IMPORTS_MAX_DEPTH) fail(`JSON nesting depth exceeds ${MEDIA_IMPORTS_MAX_DEPTH}`)
        stack.push('[')
        expect = 'arr-val-or-end'
        continue
      }
      if (ch === '"') {
        tok = 'string'
        strIsKey = false
        strCapture = stack.length === 1 && currentTopKey === 'tier'
        strBuf = ''
        strEsc = false
        strUni = 0
        continue
      }
      if (ch === 't' || ch === 'f' || ch === 'n') {
        tok = 'literal'
        litTarget = ch === 't' ? 'true' : ch === 'f' ? 'false' : 'null'
        litIdx = 1
        continue
      }
      if (ch === '-' || (code >= 0x30 && code <= 0x39)) {
        tok = 'number'
        numCapture =
          stack.length === 1 && (currentTopKey === 'decodedImportedFrameBytes' || currentTopKey === 'textureBytes')
        numBuf = numCapture ? ch : ''
        numState = ch === '-' ? 'sign' : ch === '0' ? 'zero' : 'int'
        continue
      }
      fail(`unexpected token "${ch}"`)
    }
  }

  const decoder = new TextDecoder('utf-8', {fatal: true})
  const handle = await open(filePath, READ_FLAGS)
  try {
    const fdStat = await handle.stat()
    if (!fdStat.isFile()) throw new Error(`receipt media-imports.json must be a regular file: ${filePath}`)
    if (fdStat.nlink !== 1) throw new Error(`receipt media-imports.json must have a single link: ${filePath}`)
    if (fdStat.size > maxBytes) {
      throw new Error(`receipt media-imports.json size ${fdStat.size} bytes exceeds read limit of ${maxBytes} bytes: ${filePath}`)
    }
    const chunk = Buffer.allocUnsafe(MEDIA_IMPORTS_CHUNK_BYTES)
    let totalRead = 0
    while (true) {
      const {bytesRead} = await handle.read(chunk, 0, chunk.length, null)
      if (bytesRead === 0) break
      totalRead += bytesRead
      if (totalRead > maxBytes) {
        throw new Error(`receipt media-imports.json size ${totalRead} bytes exceeds read limit of ${maxBytes} bytes: ${filePath}`)
      }
      try {
        processText(decoder.decode(chunk.subarray(0, bytesRead), {stream: true}))
      } catch (error) {
        if (error instanceof TypeError) fail('invalid UTF-8 encoding')
        throw error
      }
    }
    try {
      const end = await handle.stat()
      if (totalRead !== fdStat.size || end.size !== fdStat.size || end.ctimeMs !== fdStat.ctimeMs) {
        fail('receipt changed while reading')
      }
      const tail = decoder.decode()
      if (tail) processText(tail)
    } catch (error) {
      if (error instanceof TypeError) fail('truncated UTF-8 sequence')
      throw error
    }
  } finally {
    await handle.close()
  }

  if (tok === 'number') finishNumber()
  if (tok !== null || stack.length !== 0 || !Object.is(expect, 'after-val')) {
    fail('unexpected end of JSON input')
  }
  return {tier}
}

// load & strictly validate compile.json -> settings.json -> optional compaction.json plus optional sibling receipts
export async function loadValidatedReceipts(
  receiptsDirInput: string,
  options: {
    containedIn?: {root: string; physicalRoot: string}
    zoneBinding?: ZoneBinding
    stageRecord?: StageRecord
    expectedTier?: string | null
    expectedCompiledSha256?: string | null
  } = {},
): Promise<ValidatedReceipts> {
  const receiptsDir = resolve(receiptsDirInput)
  let physicalReceiptsDir: string
  if (options.containedIn) {
    const dir = await resolveContainedDir(
      options.containedIn.root,
      options.containedIn.physicalRoot,
      receiptsDir,
      'receipts',
      {noSymlinks: true},
    )
    physicalReceiptsDir = dir.physical
  } else {
    let entry
    try {
      entry = await lstat(receiptsDir)
    } catch (error: any) {
      throw new Error(`Receipts directory is missing or unreadable (${error?.code ?? 'error'}): ${receiptsDir}`)
    }
    if (entry.isSymbolicLink()) {
      throw new Error(`Receipts directory must not be a symbolic link: ${receiptsDir}`)
    }
    try {
      physicalReceiptsDir = await realpath(receiptsDir)
    } catch (error: any) {
      throw new Error(`Receipts directory is missing or unreadable (${error?.code ?? 'error'}): ${receiptsDir}`)
    }
    if (!(await stat(physicalReceiptsDir)).isDirectory()) {
      throw new Error(`Receipts path must be a directory: ${receiptsDir}`)
    }
  }

  const readRequired = async <T>(name: string, maxBytes: number): Promise<{path: string; value: T}> => {
    const file = await resolveContainedFile(receiptsDir, physicalReceiptsDir, name, `receipt ${name}`, {noSymlinks: true})
    return {path: file.resolved, value: await readBoundedJson<T>(file.physical, maxBytes, `receipt ${name}`)}
  }
  const readOptional = async <T>(name: string, maxBytes: number): Promise<{path: string; value: T} | null> => {
    const full = join(receiptsDir, name)
    if (!(await existsEntry(full))) return null
    const file = await resolveContainedFile(receiptsDir, physicalReceiptsDir, name, `receipt ${name}`, {noSymlinks: true})
    return {path: file.resolved, value: await readBoundedJson<T>(file.physical, maxBytes, `receipt ${name}`)}
  }

  const compileRaw = await readRequired<unknown>('compile.json', RECEIPT_READ_LIMITS.compileJsonBytes)
  const compile = parseCompileReceipt(compileRaw.value, compileRaw.path)
  const settingsRaw = await readRequired<unknown>('settings.json', RECEIPT_READ_LIMITS.smallJsonBytes)
  const settings = parseSettingsReceipt(settingsRaw.value, settingsRaw.path)
  if (settings.inputSha256 !== compile.sha256) {
    throw new Error(
      `Receipt chain mismatch: settings.json inputSha256 (${settings.inputSha256.slice(0, 12)}) != compile.json sha256 (${compile.sha256.slice(0, 12)})`,
    )
  }
  if (settings.inputSha256 === settings.outputSha256 && settings.inputByteLength !== settings.outputByteLength) {
    throw new Error(
      `Receipt chain mismatch: settings.json identical sha256 disagrees on byte lengths (${settings.inputByteLength} vs ${settings.outputByteLength})`,
    )
  }

  const compactionRaw = await readOptional<unknown>('compaction.json', RECEIPT_READ_LIMITS.smallJsonBytes)
  const compaction = compactionRaw ? parseCompactionReceipt(compactionRaw.value, compactionRaw.path) : null
  if (compaction && compaction.inputSha256 !== settings.outputSha256) {
    throw new Error(
      `Receipt chain mismatch: compaction.json inputSha256 (${compaction.inputSha256.slice(0, 12)}) != settings.json outputSha256 (${settings.outputSha256.slice(0, 12)})`,
    )
  }

  const finalSha256 = compaction ? compaction.outputSha256 : settings.outputSha256
  const finalSha12 = finalSha256.slice(0, 12)
  const finalByteLength = compaction ? null : settings.outputByteLength
  const receiptsBase = basename(physicalReceiptsDir)
  if ((options.containedIn || SHA12_RE.test(receiptsBase)) && receiptsBase !== finalSha12) {
    throw new Error(
      `Receipt ownership mismatch: receipts directory "${receiptsBase}" does not match final archive sha256 prefix ${finalSha12} (${receiptsDir})`,
    )
  }
  if (compile.destination !== null) {
    if (basename(compile.destination) !== 'compiled.sb3') {
      throw new Error(`Receipt ownership mismatch: compile.json destination must name compiled.sb3 (${compile.destination})`)
    }
    const expectedCompiled = join(physicalReceiptsDir, 'compiled.sb3')
    if (options.containedIn) {
      const destResolved = resolve(options.containedIn.root, compile.destination)
      if (!isStrictlyInside(options.containedIn.root, destResolved)) {
        throw new Error(`Receipt ownership mismatch: compile.json destination escapes isolated root (${compile.destination})`)
      }
      if (await existsEntry(destResolved)) {
        const destFile = await resolveContainedFile(
          receiptsDir,
          physicalReceiptsDir,
          destResolved,
          'compile.json destination',
          {noSymlinks: true},
        )
        if (destFile.physical !== expectedCompiled) {
          throw new Error(`Receipt ownership mismatch: compile.json destination (${compile.destination}) differs from ${expectedCompiled}`)
        }
      } else if (resolvePhysicalPath(destResolved) !== expectedCompiled) {
        throw new Error(`Receipt ownership mismatch: compile.json destination (${compile.destination}) differs from ${expectedCompiled}`)
      }
    } else {
      const destParent = basename(dirname(compile.destination))
      if (SHA12_RE.test(destParent) && destParent !== finalSha12) {
        throw new Error(
          `Receipt ownership mismatch: compile.json destination parent "${destParent}" does not match final archive sha256 prefix ${finalSha12}`,
        )
      }
    }
  }
  if (options.expectedCompiledSha256 && compile.sha256 !== options.expectedCompiledSha256) {
    throw new Error(
      `Receipt ownership mismatch: compile.json sha256 (${compile.sha256.slice(0, 12)}) differs from build pointer compiled sha256 (${options.expectedCompiledSha256.slice(0, 12)})`,
    )
  }

  const ownersRaw = await readOptional<unknown>('owners.json', RECEIPT_READ_LIMITS.smallJsonBytes)
  const owners = ownersRaw ? parseOwnersReceipt(ownersRaw.value, ownersRaw.path) : null

  const binding = options.zoneBinding
  let zones = null
  let composition: ZoneComposition | null = null
  if (binding || await existsEntry(join(receiptsDir, 'zones.json'))) {
    const file = await resolveContainedFile(receiptsDir, physicalReceiptsDir, 'zones.json', 'receipt zones.json', {noSymlinks: true})
    const bytes = await readBoundedFile(file.physical, RECEIPT_READ_LIMITS.smallJsonBytes, 'receipt zones.json', true)
    const raw = JSON.parse(bytes.toString('utf8'))
    zones = parseZonesReceipt(raw, file.resolved)
    if (binding && !isDeepStrictEqual(raw.zones, binding.zones)) throw new Error('zones.json differs from stage build pointer zones')
    if (raw.finalSha256 !== undefined && raw.finalSha256 !== finalSha256) throw new Error('zones.json archive digest mismatch')
    if (binding && (binding.sha256 || raw.finalSha256 !== undefined || binding.zones.some(z => isPlainObject(z) && z.compareSha256))) {
      if (sha(bytes) !== binding.sha256) throw new Error('zones.json differs from stage build pointer receipt digest')
      if (raw.zone !== 'multi' || raw.archiveId !== binding.archiveId || raw.profile !== binding.profile ||
          !isDeepStrictEqual(raw.acts, binding.acts) || raw.finalSha256 !== finalSha256 || raw.tier !== options.expectedTier) {
        throw new Error('zones.json archive identity differs from stage build pointer')
      }
    }
    composition = describeZones(zones.zones)
    if (options.stageRecord) composition = checkStageRecord(composition, options.stageRecord)
    if (raw.finalSha256 === undefined) composition = doubtZones(composition, 'zones.json does not name the archive it describes')
    if (raw.zones.some((zone: HeldZone & {preset?: unknown}) => zone.preset === undefined)) {
      composition = doubtZones(composition, 'zones.json lacks zone selection presets')
    }
  }
  const clones = readCloneReserve(binding?.clones, zones?.zones ?? [], binding?.acts, binding?.profile)
  const cloneCheck: ArchiveCloneCheck | undefined =
    clones.status === 'checked' && binding && zones
      ? {
          zones: zones.zones.map(zone => ({
            id: zone.id,
            ...(zone.source !== undefined ? {source: zone.source} : {}),
            ...(heldPrefix(zone) !== null ? {prefix: heldPrefix(zone)!} : {}),
          })),
          acts: [...(binding.acts as number[])],
          profile: binding.profile as string,
        }
      : undefined

  let tier: string | null = null
  const mediaPath = join(receiptsDir, 'media-imports.json')
  if (await existsEntry(mediaPath)) {
    const file = await resolveContainedFile(
      receiptsDir,
      physicalReceiptsDir,
      'media-imports.json',
      'receipt media-imports.json',
      {noSymlinks: true},
    )
    tier = (await readMediaImportsMetadata(file.physical, RECEIPT_READ_LIMITS.mediaImportsBytes)).tier
  }
  if (options.expectedTier !== undefined && options.expectedTier !== null && tier !== options.expectedTier) {
    throw new Error(
      `Tier mismatch: build pointer tier "${options.expectedTier}" differs from media-imports.json tier "${tier ?? 'missing'}" in ${receiptsDir}`,
    )
  }

  return {
    receiptsDir,
    physicalReceiptsDir,
    compile,
    settings,
    compaction,
    finalSha256,
    finalByteLength,
    owners,
    tier,
    zones,
    zoneCount: zones ? zones.zones.length : null,
    composition,
    clones,
    ...(cloneCheck ? {cloneCheck} : {}),
  }
}

// verify the archive's actual clone creators & bird lists against map-budget.ts before trusting a checked clone reserve
export function assertArchiveClones(receipts: ValidatedReceipts, project: Record<string, any>): void {
  if (receipts.clones.status !== 'checked') return
  if (!receipts.cloneCheck) throw new Error('Checked clone reserve lacks archive verification parameters')
  checkArchiveClones(project, {zoneId: 'multi', ...receipts.cloneCheck})
}

export function assertReceiptsMatchArchive(
  receipts: ValidatedReceipts,
  archiveSha256: string,
  archiveBytes: number,
): void {
  if (receipts.finalSha256 !== archiveSha256) {
    throw new Error(
      `Archive mismatch: measured archive sha256 (${archiveSha256.slice(0, 12)}) does not match receipt chain (${receipts.finalSha256.slice(0, 12)}) in ${receipts.receiptsDir}`,
    )
  }
  if (receipts.finalByteLength !== null && receipts.finalByteLength !== archiveBytes) {
    throw new Error(
      `Archive byte length mismatch: measured ${archiveBytes} bytes vs receipt ${receipts.finalByteLength} bytes in ${receipts.receiptsDir}`,
    )
  }
}

export function assertReceiptsMatchWorkspace(
  receipts: ValidatedReceipts,
  workspace: {
    manifest: unknown
    baselineKind: 'greenfield' | 'selectedProject'
    baselineSha256: string | null
    sourceFiles: ValidatedCompileSourceFile[]
  },
): void {
  const actualManifestSha = edit.editEvidenceCanonicalSha256V1(workspace.manifest)
  if (actualManifestSha !== receipts.compile.plan.manifestSha256) {
    throw new Error(
      `Workspace mismatch: scratch-workspace.json canonical sha256 (${actualManifestSha.slice(0, 12)}) does not match compile.json (${receipts.compile.plan.manifestSha256.slice(0, 12)})`,
    )
  }
  if (
    workspace.baselineKind === 'selectedProject' &&
    workspace.baselineSha256 !== receipts.compile.plan.baselineArtifactSha256
  ) {
    throw new Error(
      `Workspace mismatch: baseline sha256 (${String(workspace.baselineSha256).slice(0, 12)}) does not match compile.json (${receipts.compile.plan.baselineArtifactSha256.slice(0, 12)})`,
    )
  }
  const expected = receipts.compile.plan.sourceFiles
  if (workspace.sourceFiles.length !== expected.length) {
    throw new Error(
      `Workspace mismatch: measured ${workspace.sourceFiles.length} source files vs compile.json ${expected.length}`,
    )
  }
  for (let i = 0; i < expected.length; i++) {
    const actual = workspace.sourceFiles[i]
    const want = expected[i]
    if (actual.path !== want.path || actual.byteLength !== want.byteLength || actual.sha256 !== want.sha256) {
      throw new Error(
        `Workspace mismatch: source file ${actual.path} differs from compile.json entry ${want.path}`,
      )
    }
  }
  const actualSourceSetSha = edit.editEvidenceCanonicalSha256V1(workspace.sourceFiles)
  if (actualSourceSetSha !== receipts.compile.plan.sourceSetSha256) {
    throw new Error(
      `Workspace mismatch: sourceSetSha256 (${actualSourceSetSha.slice(0, 12)}) does not match compile.json (${receipts.compile.plan.sourceSetSha256.slice(0, 12)})`,
    )
  }
}

// the merge keys a zone's messages to its prefix, and a copy's prefix ends in its number (tools/build/build.mjs)
function heldPrefix({id, source}: HeldZone): string | null {
  const prefix = campaign.zones.find(zone => zone.id === (source ?? id))?.prefix
  return prefix ? prefix + (source === undefined ? '' : id.slice(source.length + 1)) : null
}

// true when every held zone resolves to a known campaign prefix (originals or numbered copies)
export function hasKnownZonePrefixes(receipt: ValidatedZonesReceipt): boolean {
  return !receipt.zones.some(zone => heldPrefix(zone) === null)
}

export function normalizeScratchId(raw: unknown): string {
  return String(raw).replace(UNSAFE_ID_RE, ch => UNSAFE_ID_MAP[ch])
}

export function parsePositiveIntLiteral(raw: unknown): number | null {
  if (typeof raw === 'number') return Number.isSafeInteger(raw) && raw >= 1 ? raw : null
  if (typeof raw === 'string' && POSITIVE_INT_TEXT_RE.test(raw)) {
    const parsed = Number(raw)
    return Number.isSafeInteger(parsed) && parsed >= 1 ? parsed : null
  }
  return null
}

// scratch-vm sb3.js deserializeBlocks pass 2 deletes every block ID referenced by a procedures_prototype input
function vmStrippedBlockIds(blocks: Record<string, any>): Set<string> {
  const removed = new Set<string>()
  for (const [blockId, block] of Object.entries(blocks)) {
    if (removed.has(blockId) || !isPlainObject(block) || block.opcode !== 'procedures_prototype') continue
    if (!isPlainObject(block.inputs)) continue
    for (const slot of Object.values(block.inputs)) {
      if (!Array.isArray(slot)) continue
      const mode = slot[0]
      if (typeof slot[1] === 'string' && slot[1]) removed.add(slot[1])
      if (mode !== 1 && mode !== 2 && typeof slot[2] === 'string' && slot[2]) removed.add(slot[2])
    }
  }
  return removed
}

function vmLiveBlocks(rawBlocks: Record<string, any>): Record<string, any> {
  const removed = vmStrippedBlockIds(rawBlocks)
  if (removed.size === 0) return rawBlocks
  const live: Record<string, any> = Object.create(null)
  for (const [id, block] of Object.entries(rawBlocks)) {
    if (!removed.has(id)) live[id] = block
  }
  return live
}

// scratch-vm blocks.js createBlock registers every deserialized block with topLevel && !shadow, even w/ a parent
function isVmRegisteredTopLevelBlock(block: unknown): block is Record<string, any> {
  return isPlainObject(block) && Boolean(block.topLevel) && !block.shadow
}

function isCleanTopLevelHat(block: Record<string, any>): boolean {
  return (
    block.topLevel === true &&
    (block.shadow === false || block.shadow === undefined) &&
    block.parent == null
  )
}

function isArchiveChildBlock(block: unknown, parentId: string, allowShadow = false): block is Record<string, any> {
  if (!isPlainObject(block) || block.parent !== parentId) return false
  if (block.topLevel !== undefined && block.topLevel !== false) return false
  if (block.shadow !== undefined && typeof block.shadow !== 'boolean') return false
  return allowShadow ? true : block.shadow !== true
}

function ownRecord(obj: unknown, key: unknown): Record<string, any> | null {
  if (!isPlainObject(obj) || typeof key !== 'string' || !Object.hasOwn(obj, key)) return null
  const value = obj[key]
  return isPlainObject(value) ? value : null
}

function hasNoOwnEntries(value: unknown): boolean {
  return value === undefined || (isPlainObject(value) && Object.keys(value).length === 0)
}

function targetLocalDeclIds(target: any): Set<string> {
  const ids = new Set<string>()
  for (const dict of [target?.variables, target?.lists, target?.broadcasts]) {
    if (!isPlainObject(dict)) continue
    for (const id of Object.keys(dict)) ids.add(normalizeScratchId(id))
  }
  return ids
}

interface ArchiveStageContext {
  zoneIndexVarId: string | null
  ambiguousZoneIndex: boolean
  broadcastsById: Map<string, string>
  broadcastNames: Set<string>
}

function readArchiveStageContext(targets: any[]): ArchiveStageContext {
  const stage = targets.find(target => target?.isStage === true)
  let zoneIndexVarId: string | null = null
  let ambiguousZoneIndex = false
  const scalarIdCounts = new Map<string, number>()
  if (isPlainObject(stage?.variables)) {
    for (const [id, entry] of Object.entries(stage.variables)) {
      const norm = normalizeScratchId(id)
      scalarIdCounts.set(norm, (scalarIdCounts.get(norm) ?? 0) + 1)
      if (!Array.isArray(entry) || entry[0] !== 's3k_zone_index') continue
      if (zoneIndexVarId !== null) ambiguousZoneIndex = true
      zoneIndexVarId = norm
    }
  }
  if (zoneIndexVarId !== null) {
    if ((scalarIdCounts.get(zoneIndexVarId) ?? 0) > 1) ambiguousZoneIndex = true
    for (const dict of [stage?.lists, stage?.broadcasts]) {
      if (!isPlainObject(dict)) continue
      for (const id of Object.keys(dict)) {
        if (normalizeScratchId(id) === zoneIndexVarId) ambiguousZoneIndex = true
      }
    }
  }
  const broadcastsById = new Map<string, string>()
  const collidingBroadcastIds = new Set<string>()
  const broadcastNames = new Set<string>()
  if (isPlainObject(stage?.broadcasts)) {
    for (const [id, name] of Object.entries(stage.broadcasts)) {
      if (typeof name !== 'string' || !name) continue
      const norm = normalizeScratchId(id)
      if (broadcastsById.has(norm)) collidingBroadcastIds.add(norm)
      broadcastsById.set(norm, name)
      broadcastNames.add(name)
    }
    for (const id of collidingBroadcastIds) broadcastsById.delete(id)
  }
  return {zoneIndexVarId, ambiguousZoneIndex, broadcastsById, broadcastNames}
}

// scratch-vm stores variables, lists & broadcasts in one target.variables dict keyed by normalized id
function hasArchiveZoneIndexShadow(target: any, stageZoneVarId: string | null, localDeclIds: ReadonlySet<string>): boolean {
  if (stageZoneVarId !== null && localDeclIds.has(stageZoneVarId)) return true
  if (!isPlainObject(target?.variables)) return false
  for (const entry of Object.values(target.variables)) {
    if (Array.isArray(entry) && entry[0] === 's3k_zone_index') return true
  }
  return false
}

function readArchiveBroadcastField(
  field: unknown,
  stage: ArchiveStageContext,
  localDeclIds?: ReadonlySet<string>,
): string | null {
  if (!Array.isArray(field) || field.length < 1 || field.length > 2) return null
  const [name, id] = field
  if (typeof name !== 'string' || !name) return null
  if (field.length === 2 && id != null) {
    if (typeof id !== 'string' || !id) return null
    const norm = normalizeScratchId(id)
    if (localDeclIds?.has(norm)) return null
    if (stage.broadcastsById.size > 0 && stage.broadcastsById.get(norm) !== name) return null
  } else if (stage.broadcastsById.size > 0 && !stage.broadcastNames.has(name)) {
    return null
  }
  return name
}

function isArchiveZoneIndexSlot(
  blocks: Record<string, any>,
  slot: unknown,
  parentId: string,
  stageZoneVarId: string,
): boolean {
  if (!Array.isArray(slot) || (slot[0] !== 2 && slot[0] !== 3)) return false
  const value = slot[1]
  if (Array.isArray(value)) {
    return value.length === 3 && value[0] === 12 && value[1] === 's3k_zone_index' &&
      typeof value[2] === 'string' && normalizeScratchId(value[2]) === stageZoneVarId
  }
  const block = ownRecord(blocks, value)
  if (!block || block.opcode !== 'data_variable' || !isArchiveChildBlock(block, parentId) || block.next != null) return false
  if (!hasNoOwnEntries(block.inputs) || !isPlainObject(block.fields) || Object.keys(block.fields).length !== 1) return false
  const field = block.fields.VARIABLE
  if (!Array.isArray(field) || field[0] !== 's3k_zone_index') return false
  if (field.length > 1 && field[1] != null) return typeof field[1] === 'string' && normalizeScratchId(field[1]) === stageZoneVarId
  return field.length === 1
}

function readArchiveGuardLiteralSlot(blocks: Record<string, any>, slot: unknown, parentId: string): number | null {
  if (!Array.isArray(slot) || (slot[0] !== 1 && slot[0] !== 2 && slot[0] !== 3)) return null
  const value = slot[1]
  if (Array.isArray(value)) {
    return value.length === 2 && LITERAL_PRIM_TAGS.has(value[0]) ? parsePositiveIntLiteral(value[1]) : null
  }
  const block = ownRecord(blocks, value)
  if (!block || !isArchiveChildBlock(block, parentId, true) || block.next != null || !hasNoOwnEntries(block.inputs)) return null
  if (!Object.hasOwn(LITERAL_FIELD_BY_OPCODE, block.opcode)) return null
  const fieldKey = LITERAL_FIELD_BY_OPCODE[block.opcode]
  if (!isPlainObject(block.fields) || Object.keys(block.fields).length !== 1) return null
  const field = block.fields[fieldKey]
  if (!Array.isArray(field) || !(field.length === 1 || (field.length === 2 && field[1] == null))) return null
  return parsePositiveIntLiteral(field[0])
}

function archiveBlockSlotId(slot: unknown): string | null {
  if (!Array.isArray(slot) || (slot[0] !== 2 && slot[0] !== 3)) return null
  return typeof slot[1] === 'string' ? slot[1] : null
}

// engine/game.py _zone_live emits operator_equals(s3k_zone_index, multi['index'])
function readArchiveZoneLiveCondition(
  blocks: Record<string, any>,
  slot: unknown,
  parentId: string,
  stageZoneVarId: string | null,
): number | null {
  const condId = stageZoneVarId ? archiveBlockSlotId(slot) : null
  if (!condId) return null
  const cond = ownRecord(blocks, condId)
  if (!cond || cond.opcode !== 'operator_equals' || !isArchiveChildBlock(cond, parentId) || cond.next != null) return null
  if (!hasNoOwnEntries(cond.fields) || !isPlainObject(cond.inputs) || Object.keys(cond.inputs).length !== 2) return null
  const op1 = cond.inputs.OPERAND1
  const op2 = cond.inputs.OPERAND2
  if (isArchiveZoneIndexSlot(blocks, op1, condId, stageZoneVarId!)) return readArchiveGuardLiteralSlot(blocks, op2, condId)
  if (isArchiveZoneIndexSlot(blocks, op2, condId, stageZoneVarId!)) return readArchiveGuardLiteralSlot(blocks, op1, condId)
  return null
}

function readArchiveBroadcastStatement(
  blocks: Record<string, any>,
  slot: unknown,
  parentId: string,
  stage: ArchiveStageContext,
  localDeclIds: ReadonlySet<string>,
): string | null {
  const stmtId = archiveBlockSlotId(slot)
  if (!stmtId) return null
  const stmt = ownRecord(blocks, stmtId)
  if (!stmt || stmt.opcode !== 'event_broadcast' || !isArchiveChildBlock(stmt, parentId) || stmt.next != null) return null
  if (!hasNoOwnEntries(stmt.fields) || !isPlainObject(stmt.inputs) || Object.keys(stmt.inputs).length !== 1) return null
  const input = stmt.inputs.BROADCAST_INPUT
  if (!Array.isArray(input) || (input[0] !== 1 && input[0] !== 2 && input[0] !== 3)) return null
  const value = input[1]
  if (Array.isArray(value)) {
    if (value[0] !== 11 || (value.length !== 2 && value.length !== 3)) return null
    return readArchiveBroadcastField(value.slice(1), stage, localDeclIds)
  }
  const menu = ownRecord(blocks, value)
  if (!menu || menu.opcode !== 'event_broadcast_menu' || !isArchiveChildBlock(menu, stmtId, true) || menu.next != null) {
    return null
  }
  if (!hasNoOwnEntries(menu.inputs) || !isPlainObject(menu.fields) || Object.keys(menu.fields).length !== 1) return null
  return readArchiveBroadcastField(menu.fields.BROADCAST_OPTION, stage, localDeclIds)
}

function isArchiveStopOtherScripts(blocks: Record<string, any>, slot: unknown, parentId: string): boolean {
  const stmtId = archiveBlockSlotId(slot)
  if (!stmtId) return false
  const stmt = ownRecord(blocks, stmtId)
  if (!stmt || stmt.opcode !== 'control_stop' || !isArchiveChildBlock(stmt, parentId) || stmt.next != null) return false
  if (!hasNoOwnEntries(stmt.inputs) || !isPlainObject(stmt.fields) || Object.keys(stmt.fields).length !== 1) return false
  const field = stmt.fields.STOP_OPTION
  return Array.isArray(field) && (field.length === 1 || (field.length === 2 && field[1] == null)) &&
    field[0] === 'other scripts in sprite'
}

function hasArchiveReceiverBody(blocks: Record<string, any>, hatId: string): boolean {
  const hat = ownRecord(blocks, hatId)
  if (!hat || typeof hat.next !== 'string' || !hat.next) return false
  const body = ownRecord(blocks, hat.next)
  return Boolean(
    body &&
    isArchiveChildBlock(body, hatId) &&
    typeof body.opcode === 'string' &&
    body.opcode.length > 0 &&
    body.opcode !== 'procedures_prototype',
  )
}

// engine/game.py _zone_entry: when s3k_zone_enter -> if s3k_zone_index = index then broadcast <prefix>:s3k_zone_start else stop other scripts
function readArchiveEntryGuard(
  blocks: Record<string, any>,
  hatId: string,
  stage: ArchiveStageContext,
  localDeclIds: ReadonlySet<string>,
): SimulationGuard | null {
  const hat = ownRecord(blocks, hatId)
  if (!hat || typeof hat.next !== 'string') return null
  const ifId = hat.next
  const ifBlock = ownRecord(blocks, ifId)
  if (!ifBlock || ifBlock.opcode !== 'control_if_else' || !isArchiveChildBlock(ifBlock, hatId) || ifBlock.next != null) {
    return null
  }
  if (!hasNoOwnEntries(ifBlock.fields) || !isPlainObject(ifBlock.inputs) || Object.keys(ifBlock.inputs).length !== 3) {
    return null
  }
  const position = readArchiveZoneLiveCondition(blocks, ifBlock.inputs.CONDITION, ifId, stage.zoneIndexVarId)
  const message = readArchiveBroadcastStatement(blocks, ifBlock.inputs.SUBSTACK, ifId, stage, localDeclIds)
  if (position === null || !message || !isArchiveStopOtherScripts(blocks, ifBlock.inputs.SUBSTACK2, ifId)) return null
  return {position, message}
}

// engine/game.py _scripts s3k_clock: when flag clicked -> if s3k_zone_index = index then broadcast <prefix>:s3k_clock_start
function readArchiveClockGuard(
  blocks: Record<string, any>,
  hatId: string,
  stage: ArchiveStageContext,
  localDeclIds: ReadonlySet<string>,
): SimulationGuard | null {
  const hat = ownRecord(blocks, hatId)
  if (!hat || typeof hat.next !== 'string') return null
  const ifId = hat.next
  const ifBlock = ownRecord(blocks, ifId)
  if (!ifBlock || ifBlock.opcode !== 'control_if' || !isArchiveChildBlock(ifBlock, hatId) || ifBlock.next != null) {
    return null
  }
  if (!hasNoOwnEntries(ifBlock.fields) || !isPlainObject(ifBlock.inputs) || Object.keys(ifBlock.inputs).length !== 2) {
    return null
  }
  const position = readArchiveZoneLiveCondition(blocks, ifBlock.inputs.CONDITION, ifId, stage.zoneIndexVarId)
  const message = readArchiveBroadcastStatement(blocks, ifBlock.inputs.SUBSTACK, ifId, stage, localDeclIds)
  if (position === null || !message || !message.endsWith(CLOCK_START)) return null
  return {position, message}
}

function archiveFlagReferencesClock(blocks: Record<string, any>, hatId: string): boolean {
  const hat = ownRecord(blocks, hatId)
  const first = ownRecord(blocks, hat?.next)
  if (!first) return false
  const sendsClock = (slot: unknown): boolean => {
    const stmt = Array.isArray(slot) ? ownRecord(blocks, slot[1]) : null
    if (!stmt || (stmt.opcode !== 'event_broadcast' && stmt.opcode !== 'event_broadcastandwait')) return false
    const input = stmt.inputs?.BROADCAST_INPUT
    const val = Array.isArray(input) ? input[1] : null
    const name = Array.isArray(val) && val[0] === 11
      ? val[1]
      : ownRecord(blocks, val)?.fields?.BROADCAST_OPTION?.[0]
    if (typeof name !== 'string') return false
    const lower = name.toLowerCase()
    return lower === 's3k_clock_start' || lower.endsWith(CLOCK_START) ||
      lower === 's3k_zone_start' || lower.endsWith(ZONE_START)
  }
  if (sendsClock([2, hat?.next])) return true
  if (first.opcode !== 'control_if' && first.opcode !== 'control_if_else') return false
  return sendsClock(first.inputs?.SUBSTACK) || sendsClock(first.inputs?.SUBSTACK2)
}

function isZoneBroadcastName(lower: string): boolean {
  return (
    lower === 's3k_zone_enter' ||
    lower === 's3k_zone_start' ||
    lower === 's3k_clock_start' ||
    lower.endsWith(ZONE_START) ||
    lower.endsWith(CLOCK_START)
  )
}

// engine.game._zone_entry puts one guarded enter and one keyed start on the same simulation.
// multi_zone.add_own records that simulation under the source zone's original name.
export function assertSimulationReceivers(
  receipt: ValidatedZonesReceipt,
  receivers: SimulationReceiver[],
  context: string,
) {
  const entries = receivers.filter(r => r.kind === 'entry' || (r.kind === undefined && r.message === 's3k_zone_enter'))
  const count = receipt.zones.length
  if (entries.length !== count) throw new Error(`zones.json lists ${count} zones for ${entries.length} ${context} receivers`)
  // legacy layouts with non-campaign names have no known prefixes and remain unverified
  if (!hasKnownZonePrefixes(receipt)) return
  const starts = receivers.filter(r =>
    r.kind === 'start' || (r.kind === undefined && (r.message.endsWith(ZONE_START) || r.message === 's3k_zone_start')),
  )
  const entryByOwner = new Map<string, SimulationReceiver>()
  for (const entry of entries) {
    if (entryByOwner.has(entry.name)) throw new Error(`Expected one ${context} entry and start per zone`)
    entryByOwner.set(entry.name, entry)
  }
  if (starts.length !== count || entryByOwner.size !== count) {
    throw new Error(`Expected one ${context} entry and start per zone`)
  }
  const startByMessage = new Map<string, SimulationReceiver>()
  for (const start of starts) {
    if (start.message === 's3k_zone_start' || startByMessage.has(start.message)) {
      throw new Error(`Expected one ${context} entry and start per zone`)
    }
    if (start.hasBody === false) {
      throw new Error(`Malformed ${context} simulation start receiver "${start.message}" on ${start.name}: missing body`)
    }
    startByMessage.set(start.message, start)
  }
  const clockStarts = receivers.filter(r =>
    r.kind === 'clockStart' || (r.kind === undefined && (r.message.endsWith(CLOCK_START) || r.message === 's3k_clock_start')),
  )
  const clockFlags = receivers.filter(r => r.kind === 'clock')
  // engine/game.py _scripts always emits a green-flag clock guard and keyed clock_start per multi-zone simulation
  if (clockStarts.length !== count || clockFlags.length !== count) {
    throw new Error(`Expected one ${context} clock guard and start per zone`)
  }
  const clockStartByMessage = new Map<string, SimulationReceiver>()
  for (const start of clockStarts) {
    if (start.message === 's3k_clock_start' || clockStartByMessage.has(start.message)) {
      throw new Error(`Expected one ${context} clock guard and start per zone`)
    }
    if (start.hasBody === false) {
      throw new Error(`Malformed ${context} simulation clock receiver "${start.message}" on ${start.name}: missing body`)
    }
    clockStartByMessage.set(start.message, start)
  }
  const clockFlagByOwner = new Map<string, SimulationReceiver>()
  for (const flag of clockFlags) {
    if (clockFlagByOwner.has(flag.name)) throw new Error(`Expected one ${context} clock guard and start per zone`)
    clockFlagByOwner.set(flag.name, flag)
  }

  for (const zone of receipt.zones) {
    const prefix = heldPrefix(zone)!
    const startMsg = prefix + ZONE_START
    const startRec = startByMessage.get(startMsg)
    const name = startRec?.name
    const entry = name ? entryByOwner.get(name) : undefined
    if (!name || !entry || simulationZone(name, prefix) !== (zone.source ? undefined : zone.id)) {
      throw new Error(`Invalid ${context} simulation receivers for ${zone.id}`)
    }
    entryByOwner.delete(name)
    if (!entry.guard || entry.guard.position !== zone.index || entry.guard.message !== startMsg) {
      throw new Error(`Invalid ${context} simulation entry guard for ${zone.id}`)
    }
    const mapping = receipt.renamed?.[zone.id] ?? {}
    const original = Object.keys(mapping).find(src => mapping[src] === name)
    if (!original || simulationZone(original) !== (zone.source ?? zone.id)) {
      throw new Error(`zones.json does not assign ${context} simulation "${name}" to ${zone.id}`)
    }
    const clockMsg = prefix + CLOCK_START
    const clockFlag = clockFlagByOwner.get(name)
    if (clockStartByMessage.get(clockMsg)?.name !== name || !clockFlag?.guard ||
        clockFlag.guard.position !== zone.index || clockFlag.guard.message !== clockMsg) {
      throw new Error(`Invalid ${context} simulation clock guard for ${zone.id}`)
    }
  }
}

export function assertZoneReceivers(zones: ValidatedZonesReceipt, targets: any[]) {
  const knownPrefixes = hasKnownZonePrefixes(zones)
  const stage = readArchiveStageContext(targets)
  if (knownPrefixes && (stage.ambiguousZoneIndex || !stage.zoneIndexVarId)) {
    throw new Error('Archive stage must declare a unique s3k_zone_index variable')
  }
  const receivers: SimulationReceiver[] = []
  for (const target of targets) {
    if (!isPlainObject(target?.blocks)) continue
    const blocks = vmLiveBlocks(target.blocks as Record<string, any>)
    const localDeclIds = targetLocalDeclIds(target)
    const shadowed = knownPrefixes && !target.isStage && hasArchiveZoneIndexShadow(target, stage.zoneIndexVarId, localDeclIds)
    for (const [blockId, block] of Object.entries(blocks)) {
      if (!isVmRegisteredTopLevelBlock(block)) continue
      if (block.opcode === 'event_whenbroadcastreceived') {
        const rawName = block.fields?.BROADCAST_OPTION?.[0]
        if (typeof rawName !== 'string' || !rawName) continue
        const lower = rawName.toLowerCase()
        if (!isZoneBroadcastName(lower)) continue
        if (target.isStage) throw new Error(`Unexpected stage zone receiver "${rawName}"`)
        if (!isCleanTopLevelHat(block) || rawName !== lower || !hasNoOwnEntries(block.inputs) ||
            !isPlainObject(block.fields) || Object.keys(block.fields).length !== 1 ||
            readArchiveBroadcastField(block.fields.BROADCAST_OPTION, stage) !== rawName) {
          throw new Error(`Malformed archive zone receiver "${rawName}" on ${String(target.name ?? '')}`)
        }
        if (shadowed) throw new Error(`Local s3k_zone_index shadows stage guard on ${String(target.name ?? '')}`)
        if (rawName === 's3k_zone_enter') {
          const guard = knownPrefixes ? readArchiveEntryGuard(blocks, blockId, stage, localDeclIds) : null
          receivers.push({name: target.name, message: rawName, kind: 'entry', guard})
        } else if (rawName === 's3k_zone_start' || rawName.endsWith(ZONE_START)) {
          const hasBody = hasArchiveReceiverBody(blocks, blockId)
          if (knownPrefixes && !hasBody) {
            throw new Error(`Malformed archive zone receiver "${rawName}" on ${String(target.name ?? '')}: missing body`)
          }
          receivers.push({name: target.name, message: rawName, kind: 'start', hasBody})
        } else {
          const hasBody = hasArchiveReceiverBody(blocks, blockId)
          if (knownPrefixes && !hasBody) {
            throw new Error(`Malformed archive zone receiver "${rawName}" on ${String(target.name ?? '')}: missing body`)
          }
          receivers.push({name: target.name, message: rawName, kind: 'clockStart', hasBody})
        }
      } else if (knownPrefixes && block.opcode === 'event_whenflagclicked') {
        const cleanHat = isCleanTopLevelHat(block) && hasNoOwnEntries(block.inputs) && hasNoOwnEntries(block.fields)
        const guard = cleanHat && !target.isStage && !shadowed ? readArchiveClockGuard(blocks, blockId, stage, localDeclIds) : null
        if (guard || archiveFlagReferencesClock(blocks, blockId) || /Simulation$/i.test(String(target.name ?? ''))) {
          if (target.isStage) throw new Error('Unexpected stage simulation clock flag')
          if (shadowed) throw new Error(`Local s3k_zone_index shadows stage guard on ${String(target.name ?? '')}`)
          if (!cleanHat) throw new Error(`Malformed archive simulation clock flag on ${String(target.name ?? '')}`)
          receivers.push({name: target.name, message: 'event_whenflagclicked', kind: 'clock', guard})
        }
      }
    }
  }
  assertSimulationReceivers(zones, receivers, 'archive')
}

export function assertZonesMatchTargets(
  zones: ValidatedZonesReceipt,
  targetNames: Iterable<string>,
  context: string,
): void {
  const present = new Set<string>()
  for (const name of targetNames) {
    if (present.has(name)) throw new Error(`Duplicate ${context} target "${name}"`)
    present.add(name)
  }
  const mapped = new Set(['Stage', 'S3K Zone Select', ...zones.shared ?? []])
  for (const mapping of Object.values(zones.renamed ?? {})) {
    for (const name of Object.values(mapping)) {
      if (mapped.has(name)) throw new Error(`zones.json assigns multiple owners to ${context} target "${name}"`)
      mapped.add(name)
    }
  }
  for (const name of present) if (!mapped.has(name)) throw new Error(`zones.json omits ${context} target ${name}`)
  for (const name of zones.shared ?? []) {
    if (!present.has(name)) {
      throw new Error(`zones.json shared target "${name}" is absent from ${context}`)
    }
  }
  if (zones.renamed) {
    for (const [zoneId, mapping] of Object.entries(zones.renamed)) {
      for (const dst of Object.values(mapping)) {
        if (!present.has(dst)) {
          throw new Error(`zones.json target "${dst}" for zone "${zoneId}" is absent from ${context}`)
        }
      }
    }
  }
}

interface ZoneBinding {
  zones: unknown[]
  sha256?: string
  profile: unknown
  acts: unknown
  clones?: unknown
  archiveId: string
}

interface ParsedBuildPointer {
  zoneBinding?: ZoneBinding
  sha256: string
  byteLength: number
  compiledSha256: string | null
  tier: string | null
  archivePath: string
  physicalArchivePath: string
  workspaceDir: string
  physicalWorkspaceDir: string
  receiptsDir: string
  physicalReceiptsDir: string
  zoneCount: number | null
}

async function readStagePointer(
  isolatedRoot: string,
  physicalIsolatedRoot: string,
  multiBase: string,
  archiveId: string,
): Promise<ParsedBuildPointer | null> {
  if (!(await existsEntry(multiBase))) return null
  const multi = await resolveContainedDir(isolatedRoot, physicalIsolatedRoot, multiBase, 'stage zones/multi', {noSymlinks: true})
  const evidenceDir = join(multi.resolved, 'evidence')
  if (!(await existsEntry(evidenceDir))) return null
  const evidence = await resolveContainedDir(isolatedRoot, physicalIsolatedRoot, evidenceDir, 'stage evidence', {noSymlinks: true})
  const pointerFull = join(evidence.resolved, pointerName(archiveId))
  if (!(await existsEntry(pointerFull))) return null
  const file = await resolveContainedFile(isolatedRoot, physicalIsolatedRoot, pointerFull, 'stage build pointer', {noSymlinks: true})
  const raw = await readBoundedJson<unknown>(file.physical, RECEIPT_READ_LIMITS.smallJsonBytes, 'stage build pointer')
  if (!isPlainObject(raw)) throw new Error(`Stage build pointer must be an object: ${file.resolved}`)
  if (raw.schemaVersion !== POINTER_SCHEMA) {
    throw new Error(`Stage build pointer has schema ${String(raw.schemaVersion)}, expected ${POINTER_SCHEMA}: ${file.resolved}`)
  }
  const pointerSha = assertSha256(raw.sha256, 'stage build pointer sha256')
  const byteLength = assertNonNegativeInt(raw.byteLength, 'stage build pointer byteLength')
  const tier = raw.tier === undefined ? null : assertValidTier(raw.tier, 'stage build pointer tier')
  const destination = assertNonEmptyString(raw.destination, 'stage build pointer destination')
  const sourceManifest = assertNonEmptyString(raw.sourceManifest, 'stage build pointer sourceManifest')
  const pointerReceiptRoot = assertNonEmptyString(raw.receiptRoot, 'stage build pointer receiptRoot')

  const buildsDir = await resolveContainedDir(isolatedRoot, physicalIsolatedRoot, join(multi.resolved, 'builds'), 'stage builds', {
    noSymlinks: true,
  })
  const archive = await resolveContainedFile(
    buildsDir.resolved,
    buildsDir.physical,
    resolve(multi.resolved, destination),
    'stage pointer archive',
    {noSymlinks: true},
  )

  const canonicalWorkspace = sourceRoot(multi.resolved, archiveId)
  const canonicalManifest = join(canonicalWorkspace, 'scratch-workspace.json')
  const manifest = await resolveContainedFile(
    isolatedRoot,
    physicalIsolatedRoot,
    resolve(multi.resolved, sourceManifest),
    'stage pointer sourceManifest',
    {noSymlinks: true},
  )
  if (manifest.resolved !== canonicalManifest) {
    throw new Error(
      `Stage build pointer sourceManifest (${manifest.resolved}) differs from canonical owner ${canonicalManifest}`,
    )
  }
  const workspace = await resolveContainedDir(
    isolatedRoot,
    physicalIsolatedRoot,
    dirname(manifest.resolved),
    'stage pointer workspace',
    {noSymlinks: true},
  )

  const canonicalReceipts = receiptRoot(multi.resolved, pointerSha.slice(0, 12))
  const receipts = await resolveContainedDir(
    isolatedRoot,
    physicalIsolatedRoot,
    resolve(multi.resolved, pointerReceiptRoot),
    'stage pointer receipts',
    {noSymlinks: true},
  )
  if (receipts.resolved !== canonicalReceipts) {
    throw new Error(
      `Stage build pointer receiptRoot (${receipts.resolved}) differs from canonical owner ${canonicalReceipts}`,
    )
  }

  let compiledSha256: string | null = null
  if (raw.compiled !== undefined) {
    if (!isPlainObject(raw.compiled)) throw new Error(`Stage build pointer compiled must be an object: ${file.resolved}`)
    compiledSha256 = assertSha256(raw.compiled.sha256, 'stage build pointer compiled.sha256')
    const compiledDest = assertNonEmptyString(raw.compiled.destination, 'stage build pointer compiled.destination')
    const expectedCompiled = join(receipts.resolved, 'compiled.sb3')
    const resolvedCompiled = resolve(multi.resolved, compiledDest)
    if (resolvedCompiled !== expectedCompiled) {
      throw new Error(
        `Stage build pointer compiled.destination (${resolvedCompiled}) differs from canonical owner ${expectedCompiled}`,
      )
    }
    if (await existsEntry(resolvedCompiled)) {
      await resolveContainedFile(receipts.resolved, receipts.physical, resolvedCompiled, 'stage pointer compiled archive', {
        noSymlinks: true,
      })
    }
  }

  let zoneCount: number | null = null
  if (raw.zones !== undefined || raw.zonesReceiptSha256 !== undefined) {
    if (!Array.isArray(raw.zones) || raw.zones.length === 0) {
      throw new Error(`Stage build pointer zones must be a non-empty array: ${file.resolved}`)
    }
    zoneCount = raw.zones.length
  }
  return {
    zoneBinding: Array.isArray(raw.zones) ? {
      zones: raw.zones, archiveId, profile: raw.profile, acts: raw.acts, clones: raw.clones,
      sha256: raw.zonesReceiptSha256 === undefined ? undefined : assertSha256(raw.zonesReceiptSha256, 'zones receipt sha256'),
    } : undefined,
    sha256: pointerSha,
    byteLength,
    compiledSha256,
    tier,
    archivePath: archive.resolved,
    physicalArchivePath: archive.physical,
    workspaceDir: workspace.resolved,
    physicalWorkspaceDir: workspace.physical,
    receiptsDir: receipts.resolved,
    physicalReceiptsDir: receipts.physical,
    zoneCount,
  }
}

export interface ValidatedAssetLock {
  format: 2 | 3 | 4
  version: string
  manifest: string | null
  groups: Record<string, number>
}

export interface ValidatedAssetCandidate {
  candidate: true
  trial: true
  format: 2 | 3 | 4
  baseFormat: 2 | 3 | 4
  baseVersion: string
  baseManifest: string
  version: string
  manifest: string
  groups: Record<string, number>
}

function assertExactKeys(value: unknown, expected: readonly string[], label: string): Record<string, unknown> {
  if (!isPlainObject(value)) throw new Error(`${label} must be a JSON object`)
  const keys = Object.keys(value)
  if (keys.length !== expected.length || expected.some(key => !Object.hasOwn(value, key))) {
    throw new Error(`${label} has unexpected metadata fields`)
  }
  return value
}

function assertCatalogNumber(value: unknown, label: string, min = 0): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < min || value > CATALOG_MAX_COUNT) {
    throw new Error(`${label} must be an integer in ${min}..${CATALOG_MAX_COUNT}`)
  }
  return value
}

function assertCatalogRelativePath(value: unknown, label: string): string {
  if (typeof value !== 'string' || !value || CATALOG_UNSAFE_PATH_RE.test(value)) {
    throw new Error(`${label} contains an invalid relative path`)
  }
  for (const part of value.split('/')) {
    if (!part || part.startsWith('.') || part.endsWith('.') || part.endsWith(' ') || CATALOG_RESERVED_SEG_RE.test(part)) {
      throw new Error(`${label} contains an unsafe path: ${value}`)
    }
  }
  if (value.normalize('NFC') !== value) throw new Error(`${label} contains a noncanonical path: ${value}`)
  return value
}

export function parseStrictAssetJson(bytes: Buffer, label: string, isManifest = false): Record<string, unknown> {
  let parsed: unknown
  try {
    parsed = media.scanStrictJson(bytes, isManifest ? ASSET_MANIFEST_JSON_LIMITS : ASSET_DESCRIPTOR_JSON_LIMITS).value
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    throw new Error(`Malformed JSON in ${label}: ${message}`)
  }
  if (!isPlainObject(parsed)) throw new Error(`${label} must be a JSON object`)
  return parsed
}

// mirrors tools/assets/catalog.py descriptor() checks on assets.lock.json
export function validateAssetLock(raw: unknown, label: string): ValidatedAssetLock {
  if (!isPlainObject(raw)) throw new Error(`${label} must be a JSON object`)
  const format = assertCatalogNumber(raw.format, `${label}.format`, 2)
  const spec = ASSET_FORMATS[format]
  if (!spec) throw new Error(`${label} has unsupported asset format ${format}`)
  const expectedFields = format === 4
    ? ['format', 'version', 'manifest', 'groups', 'compact', 'compactSk']
    : ['format', 'version', 'manifest', 'groups', 'compact']
  assertExactKeys(raw, expectedFields, label)
  if (!isDeepStrictEqual(raw.compact, spec.compact)) {
    throw new Error(`${label} has incompatible compact dependencies`)
  }
  if (format === 4 && !isDeepStrictEqual(raw.compactSk, spec.compactSk)) {
    throw new Error(`${label} has incompatible scratch-sk dependencies`)
  }
  const version = assertNonEmptyString(raw.version, `${label}.version`)
  let manifest: string | null = null
  if (version === 'preview') {
    if (raw.manifest !== null) throw new Error(`${label} preview cannot pin a production manifest`)
  } else {
    if (!RELEASE_VERSION_RE.test(version)) throw new Error(`${label} has invalid release version "${version}"`)
    manifest = assertSha256(raw.manifest, `${label}.manifest`)
  }
  const rawGroups = assertExactKeys(raw.groups, spec.groups, `${label}.groups`)
  const groups: Record<string, number> = {}
  for (const key of spec.groups) groups[key] = assertCatalogNumber(rawGroups[key], `${label}.groups.${key}`, 1)
  return {format: format as 2 | 3 | 4, version, manifest, groups}
}

// mirrors tools/assets/catalog.py validate_candidate() descriptor checks on candidate.json
export function validateAssetCandidate(raw: unknown, lock: ValidatedAssetLock, label: string): ValidatedAssetCandidate {
  const doc = assertExactKeys(raw, CANDIDATE_LOCK_FIELDS, label)
  if (doc.candidate !== true || doc.trial !== true) {
    throw new Error(`${label} must be marked candidate and trial`)
  }
  const format = assertCatalogNumber(doc.format, `${label}.format`, 2)
  const spec = ASSET_FORMATS[format]
  if (!spec || format < lock.format) throw new Error(`${label} has incompatible candidate asset format`)
  if (lock.manifest === null) throw new Error(`${label} requires a pinned base release`)
  if (doc.baseFormat !== lock.format || doc.baseVersion !== lock.version ||
      doc.baseManifest !== lock.manifest || doc.version !== lock.version + '+candidate') {
    throw new Error(`${label} does not match assets.lock.json`)
  }
  const manifest = assertSha256(doc.manifest, `${label}.manifest`)
  if (manifest === lock.manifest) {
    throw new Error(`${label} manifest cannot reuse the base release manifest`)
  }
  if (!isPlainObject(doc.groups) || Object.keys(doc.groups).length === 0) {
    throw new Error(`${label}.groups must be a non-empty object`)
  }
  const allowedGroups = new Set(spec.groups)
  const candGroupKeys = Object.keys(doc.groups)
  if (Object.keys(lock.groups).some(key => !Object.hasOwn(doc.groups as object, key)) ||
      candGroupKeys.some(key => !allowedGroups.has(key))) {
    throw new Error(`${label}.groups are incompatible with base release or format`)
  }
  if (Object.hasOwn(doc.groups, 'scratch-sk') && CATALOG_COMPACT_SK.some(key => !Object.hasOwn(doc.groups as object, key))) {
    throw new Error(`${label} scratch-sk group requires all eight lock-on zones and shared inputs`)
  }
  const groups: Record<string, number> = {}
  for (const [key, count] of Object.entries(doc.groups)) {
    groups[key] = assertCatalogNumber(count, `${label}.groups.${key}`, 1)
  }
  const expectedCompact = Object.hasOwn(groups, 'scratch-edition') ? spec.compact : []
  const expectedSk = Object.hasOwn(groups, 'scratch-sk') ? CATALOG_COMPACT_SK : []
  if (!isDeepStrictEqual(doc.compact, expectedCompact) || !isDeepStrictEqual(doc.compactSk, expectedSk)) {
    throw new Error(`${label} has incompatible compact dependencies`)
  }
  for (const field of ['added', 'updated', 'removed', 'excludedLocalEdits'] as const) {
    const items = doc[field]
    if (!Array.isArray(items)) throw new Error(`${label}.${field} must be an array`)
    let prev: string | null = null
    for (const item of items) {
      const rel = assertCatalogRelativePath(item, `${label}.${field}`)
      if (prev !== null && rel <= prev) throw new Error(`${label}.${field} must be sorted and unique`)
      prev = rel
    }
  }
  return {
    candidate: true,
    trial: true,
    format: format as 2 | 3 | 4,
    baseFormat: lock.format,
    baseVersion: lock.version,
    baseManifest: lock.manifest,
    version: doc.version as string,
    manifest,
    groups,
  }
}

export type StageAssetScope = 'runtime' | 'zone' | 'compact' | 'scratch-sk' | 'verification'

export interface CandidateSourceDigestCheck {
  exact?: ReadonlyMap<string, string>
  digestOnly?: ReadonlySet<string>
}

export interface ManifestValidationOptions {
  indexes?: Readonly<Record<string, readonly string[]>>
  sourceDigests?: CandidateSourceDigestCheck
}

function posixSuffix(name: string): string {
  const base = name.slice(name.lastIndexOf('/') + 1)
  const dot = base.lastIndexOf('.')
  return dot > 0 ? base.slice(dot) : ''
}

// mirrors tools/assets/catalog.py data_path() destination and type checks
function assertCatalogDataPath(key: string, name: string, label: string): void {
  assertCatalogRelativePath(name, label)
  if (!CATALOG_GROUP_SET.has(key)) throw new Error(`${label} uses invalid bundle key "${key}"`)
  if (key === 'scratch-edition' && CATALOG_COMMANDS.has(name)) return
  if (key === 'scratch-sk' && CATALOG_COMMANDS_SK.has(name)) return
  const suffix = posixSuffix(name)
  if (!CATALOG_DATA_SUFFIXES.has(suffix) && !name.endsWith('/media-catalog.json.gz')) {
    throw new Error(`${label} has unexpected input type: ${name}`)
  }
  if (CATALOG_HEX32_RE.test(name)) throw new Error(`${label} must use a logical media name: ${name}`)
  let valid = false
  if (key.startsWith('zones/')) {
    const zone = key.slice(6)
    const skActs = CATALOG_SK_ACT_COUNTS[zone] ?? 0
    const isSkInv = skActs > 0 && Array.from({length: skActs}, (_, i) => `reference/${zone}/source-inventory-act${i + 1}.json`).includes(name)
    valid =
      (name.startsWith(key + '/') && !CATALOG_ZONE_FORBIDDEN_RE.test(name)) ||
      (name.startsWith(`reference/${zone}/decoded/`) && (suffix === '.bin' || suffix === '.json' || suffix === '.unc')) ||
      isSkInv ||
      (name.startsWith(`reference/${zone}/music-rom/`) && (suffix === '.flac' || suffix === '.wav'))
  } else if (key === 'audio') {
    valid =
      (name.startsWith('assets/') || name.startsWith('reference/s3k/music-rom/') ||
        name.startsWith('reference/s3k/sonic3-sfx/') || name.startsWith('reference/player/sonic-unleashed-')) &&
      (suffix === '.wav' || suffix === '.flac' || suffix === '.json')
  } else if (key === 'scratch-edition') {
    valid = (name.startsWith('scratch_edition/media/') || name.startsWith('scratch_edition/records/')) &&
      !name.includes('/commands/')
  } else if (key === 'scratch-sk') {
    valid = (name.startsWith('scratch_edition/sk/media/') || name.startsWith('scratch_edition/sk/records/')) &&
      !name.includes('/commands/')
  } else if (key === 'regeneration') {
    valid = CATALOG_REGENERATION_RE.test(name)
  } else if (key === 'shared' && name.startsWith('reference/ending/')) {
    valid = name === CATALOG_ENDING_INVENTORY ||
      (name.startsWith('reference/ending/decoded/act1/') && (suffix === '.bin' || suffix === '.json' || suffix === '.unc'))
  } else {
    valid = name.startsWith('assets/') || name.startsWith('web/art/') ||
      name.startsWith('reference/sa3/') || name.startsWith('reference/s3k/tables/')
  }
  if (!valid) throw new Error(`${label} has unexpected input destination for ${key}: ${name}`)
}

function assertUniqueCatalogPaths(groups: Readonly<Record<string, readonly string[]>>, label: string): void {
  const seen = new Set<string>()
  for (const paths of Object.values(groups)) {
    for (const name of paths) {
      const folded = name.toLowerCase()
      if (seen.has(folded)) throw new Error(`${label} contains conflicting asset paths: ${name}`)
      seen.add(folded)
    }
  }
  for (const path of seen) {
    let idx = path.lastIndexOf('/')
    while (idx > 0) {
      const parent = path.slice(0, idx)
      if (seen.has(parent)) throw new Error(`${label} file conflicts with directory: ${path}`)
      idx = parent.lastIndexOf('/')
    }
  }
}

// mirrors tools/assets/catalog.py require_sk_inputs() for format-4 asset groups
function assertSkInputs(groups: Readonly<Record<string, readonly string[]>>, label: string): void {
  const keys = Object.keys(groups)
  if (keys.length === 0 || keys.some(key => groups[key].length === 0)) {
    throw new Error(`${label} has missing or empty asset group`)
  }
  if (CATALOG_RUNTIME.every(key => Object.hasOwn(groups, key))) {
    if (!groups.shared.includes(CATALOG_ENDING_INVENTORY)) {
      throw new Error(`${label} missing decoded ending inventory for row 27`)
    }
  }
  if (Object.hasOwn(groups, 'scratch-sk')) {
    if (CATALOG_COMPACT_SK.some(key => !Object.hasOwn(groups, key))) {
      throw new Error(`${label} missing scratch-sk dependency groups`)
    }
    const skSet = new Set(groups['scratch-sk'])
    const required = [
      ...CATALOG_COMMANDS_SK,
      'scratch_edition/sk/records/directory.json',
      'scratch_edition/sk/media/manifest.json',
      'scratch_edition/sk/media/sheet-pins.json',
    ]
    for (const req of required) {
      if (!skSet.has(req)) throw new Error(`${label} missing scratch-sk input: ${req}`)
    }
  }
  if (Object.hasOwn(groups, 'regeneration') && !groups.regeneration.includes(CATALOG_SPINDASH_REGEN)) {
    throw new Error(`${label} missing advance spin-dash regeneration input`)
  }
}

// mirrors tools/assets/evidence.py owner_modules()
function ownerModules(zone: string): string[] {
  const parts = zone === 'doomsday' ? [] : ['world', 'objects']
  if (zone === 'mushroom-hill') {
    parts.push('mushrooms', 'vines', 'badniks', 'story', 'miniboss', 'end_boss')
  }
  const modules = parts.map(part => `zones/${zone}/intake/intake_${part}.py`)
  if (CATALOG_TERMINAL_ZONES.has(zone)) modules.push('tools/media/prepare-endings.py')
  modules.push(`zones/${zone}/intake/intake_audio.py`)
  return modules
}

function splitStrictLines(raw: string, label: string): string[] {
  if (raw.includes('\r') || raw.startsWith('\ufeff')) throw new Error(`${label} must use LF line endings without BOM`)
  const trimmed = raw.endsWith('\n') ? raw.slice(0, -1) : raw
  if (!trimmed) throw new Error(`${label} must not be empty`)
  return trimmed.split('\n')
}

// read and validate tools/assets/paths/*.txt under a trusted checkout, candidate or stage root
export async function readAssetIndexes(
  rootDir: string,
  physicalRootDir: string,
  groups: Record<string, number>,
  options: {format: 2 | 3 | 4; label: string; requireDir?: boolean; requireKeys?: readonly string[]},
): Promise<Record<string, string[]> | null> {
  const relDir = join('tools', 'assets', 'paths')
  if (!(await existsEntry(join(rootDir, relDir)))) {
    if (options.requireDir) throw new Error(`${options.label} directory is missing: ${join(rootDir, relDir)}`)
    return null
  }
  const dir = await resolveContainedDir(rootDir, physicalRootDir, relDir, options.label, {noSymlinks: true})
  const entries = (await readdir(dir.physical, {withFileTypes: true})).sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))
  const indexes: Record<string, string[]> = {}
  for (const entry of entries) {
    if (entry.isSymbolicLink() || !entry.isFile()) {
      throw new Error(`${options.label} contains unexpected entry "${entry.name}"`)
    }
    const key = CATALOG_INDEX_FILE_TO_GROUP.get(entry.name)
    if (!key || !Object.hasOwn(groups, key)) {
      throw new Error(`${options.label} contains unexpected index file "${entry.name}"`)
    }
    const file = await resolveContainedFile(dir.resolved, dir.physical, entry.name, `${options.label} ${entry.name}`, {
      noSymlinks: true,
    })
    const bytes = await readBoundedFile(file.physical, RECEIPT_READ_LIMITS.smallJsonBytes, `${options.label} ${entry.name}`)
    const lines = splitStrictLines(bytes.toString('utf8'), `${options.label} ${entry.name}`)
    let prev: string | null = null
    for (const line of lines) {
      assertCatalogDataPath(key, line, `${options.label} ${entry.name}`)
      if (prev !== null && line <= prev) throw new Error(`${options.label} ${entry.name} must be sorted and unique`)
      prev = line
    }
    if (lines.length !== groups[key]) {
      throw new Error(`${options.label} ${entry.name} count (${lines.length}) disagrees with descriptor (${groups[key]})`)
    }
    indexes[key] = lines
  }
  for (const key of options.requireKeys ?? []) {
    if (!Object.hasOwn(indexes, key)) throw new Error(`${options.label} missing required index for "${key}"`)
  }
  if (Object.keys(indexes).length === 0) throw new Error(`${options.label} directory contains no valid path indexes`)
  assertUniqueCatalogPaths(indexes, options.label)
  if (options.format === 4) assertSkInputs(indexes, options.label)
  return indexes
}

// mirrors tools/assets/stage.py _allowlisted_stage_path() with include_index_files=False
function isAllowlistedStageSource(path: string, zonePrefixes: readonly string[], scope: StageAssetScope): boolean {
  if (CATALOG_ROOT_FILES_SET.has(path) || path.startsWith('engine/')) return true
  if (scope === 'verification' && (path.startsWith('web/') || path.startsWith('zones/multi/') ||
      zonePrefixes.some(prefix => path.startsWith(prefix)))) {
    return true
  }
  if (path.startsWith('tools/')) {
    if (path.startsWith('tools/assets/paths/')) return false
    if (scope === 'compact' || scope === 'scratch-sk' || scope === 'verification') return true
    return !path.startsWith('tools/compact/')
  }
  if (scope === 'compact' && path.startsWith('scratch_edition/')) {
    return !path.startsWith('scratch_edition/sk/') && !path.startsWith('scratch_edition/media/') &&
      !path.startsWith('scratch_edition/records/')
  }
  if ((scope === 'scratch-sk' || scope === 'verification') && path.startsWith('scratch_edition/')) {
    if (path.startsWith('scratch_edition/sk/')) {
      return !path.startsWith('scratch_edition/sk/media/') && !path.startsWith('scratch_edition/sk/records/')
    }
    return CATALOG_SK_HELPERS_SET.has(path)
  }
  if ((scope === 'runtime' || scope === 'compact') && path.startsWith('zones/multi/')) {
    return !path.startsWith('zones/multi/tapes/') && !path.includes('/intake/')
  }
  for (const prefix of zonePrefixes) {
    if (path.startsWith(prefix)) return !path.startsWith(prefix + 'tapes/') && !path.includes('/intake/')
  }
  return false
}

export function selectStageScope(keys: readonly string[], hasMultiManifest: boolean): StageAssetScope {
  const keySet = new Set(keys)
  if (keySet.has('scratch-sk') && keySet.has('regeneration') && CATALOG_RUNTIME.every(k => keySet.has(k))) {
    return 'verification'
  }
  if (keySet.has('scratch-sk')) return 'scratch-sk'
  if (keySet.has('scratch-edition')) return 'compact'
  if (hasMultiManifest && CATALOG_RUNTIME.every(k => keySet.has(k))) return 'runtime'
  return 'zone'
}

// mirrors tools/assets/stage.py _select_allowlist_sources() + check_sources() on a trusted checkout or stage root
export async function readSelectedCandidateSources(
  rootDir: string,
  physicalRootDir: string,
  selectedKeys: readonly string[],
  options: {scope: StageAssetScope; label: string; staged: boolean; requireAllowlist?: boolean},
): Promise<CandidateSourceDigestCheck | null> {
  const allowRel = 'tools/assets/source-allowlist.txt'
  const depsRel = 'tools/assets/dependencies.txt'
  const hasAllow = await existsEntry(join(rootDir, allowRel))
  const hasDeps = await existsEntry(join(rootDir, depsRel))
  if (!hasAllow || !hasDeps) {
    if (options.requireAllowlist || hasAllow !== hasDeps) {
      throw new Error(`${options.label} missing required inventory file: ${!hasAllow ? allowRel : depsRel}`)
    }
    return null
  }
  const readTextFile = async (rel: string) => {
    const file = await resolveContainedFile(rootDir, physicalRootDir, rel, `${options.label} ${rel}`, {noSymlinks: true})
    return (await readBoundedFile(file.physical, RECEIPT_READ_LIMITS.smallJsonBytes, `${options.label} ${rel}`)).toString('utf8')
  }
  const allowLines = splitStrictLines(await readTextFile(allowRel), `${options.label} ${allowRel}`)
  const allowSet = new Set<string>()
  let prevAllow: string | null = null
  for (const line of allowLines) {
    if (line !== line.trim() || !line) throw new Error(`${options.label} ${allowRel} has blank or padded entry`)
    if (prevAllow !== null && line <= prevAllow) throw new Error(`${options.label} ${allowRel} must be sorted and unique`)
    prevAllow = line
    allowSet.add(line)
  }
  const depLines = splitStrictLines(await readTextFile(depsRel), `${options.label} ${depsRel}`)
  let prevDep: string | null = null
  for (const line of depLines) {
    assertCatalogRelativePath(line, `${options.label} ${depsRel}`)
    if (!line.startsWith('reference/turbowarp-extensions/') ||
        !CATALOG_DEPENDENCY_SUFFIXES.some(ext => line.endsWith(ext)) || CATALOG_HEX32_RE.test(line)) {
      throw new Error(`${options.label} ${depsRel} has invalid dependency path: ${line}`)
    }
    if (prevDep !== null && line <= prevDep) throw new Error(`${options.label} ${depsRel} must be sorted and unique`)
    prevDep = line
  }
  const zones = selectedKeys.filter(key => key.startsWith('zones/')).map(key => key.slice(6))
  const required = [
    ...CATALOG_REQUIRED_ROOT_FILES,
    allowRel,
    'tools/assets/withheld.txt',
    depsRel,
    'tools/core/turbowarp-extensions.mjs',
    ...zones.map(z => `zones/${z}/manifest.json`),
    ...(options.scope === 'runtime' || options.scope === 'compact' || options.scope === 'verification'
      ? ['zones/multi/manifest.json'] : []),
    ...(options.scope === 'verification' ? ['web/index.html', 'engine/maps.json', 'tools/assets/quarantined.txt'] : []),
    ...(options.scope === 'scratch-sk' || options.scope === 'verification' ? CATALOG_SK_HELPERS : []),
  ]
  for (const req of required) {
    if (!allowSet.has(req)) throw new Error(`${options.label} missing required allowlist entry: ${req}`)
  }
  const zonePrefixes = zones.map(z => `zones/${z}/`)
  const exactPaths = new Set<string>()
  for (const path of allowLines) {
    if (!isAllowlistedStageSource(path, zonePrefixes, options.scope)) continue
    if (options.scope === 'compact' && path === 'zones/multi/manifest.json') continue
    exactPaths.add(path)
  }
  for (const dep of depLines) exactPaths.add(dep)
  const digestOnly = new Set<string>()
  for (const zone of zones) {
    if (!CATALOG_ZONES_SK_SET.has(zone)) continue
    const intake = `zones/${zone}/intake`
    const omitted = options.staged && !(await existsEntry(join(rootDir, intake)))
    for (const name of [`${intake}/intake.py`, ...ownerModules(zone)]) {
      if (omitted && name.startsWith(intake + '/')) digestOnly.add(name)
      else exactPaths.add(name)
    }
  }
  const exact = new Map<string, string>()
  for (const rel of exactPaths) {
    const file = await resolveContainedFile(rootDir, physicalRootDir, rel, `${options.label} ${rel}`, {noSymlinks: true})
    const bytes = await readBoundedFile(file.physical, RECEIPT_READ_LIMITS.smallJsonBytes, `${options.label} ${rel}`)
    exact.set(rel, sha(bytes))
  }
  return {exact, digestOnly}
}

function assertManifestEntries(
  entries: unknown,
  groups: Record<string, number>,
  label: string,
  options: {format?: 2 | 3 | 4; indexes?: Readonly<Record<string, readonly string[]>>} = {},
): Set<string> {
  const keys = Object.keys(groups)
  const doc = assertExactKeys(entries, keys, `${label}.entries`)
  const pathsByGroup: Record<string, string[]> = {}
  for (const key of keys) {
    const rows = doc[key]
    if (!isPlainObject(rows)) throw new Error(`${label}.entries.${key} must be an object`)
    const rowEntries = Object.entries(rows)
    if (rowEntries.length !== groups[key]) {
      throw new Error(`${label}.entries.${key} count (${rowEntries.length}) disagrees with descriptor (${groups[key]})`)
    }
    const expectedIndex = options.indexes && Object.hasOwn(options.indexes, key) ? options.indexes[key] : null
    if (expectedIndex) {
      if (rowEntries.length !== expectedIndex.length || expectedIndex.some(path => !Object.hasOwn(rows, path))) {
        throw new Error(`${label}.entries.${key} paths disagree with path index`)
      }
    }
    const names: string[] = []
    for (const [entryPath, record] of rowEntries) {
      assertCatalogDataPath(key, entryPath, `${label}.entries.${key}`)
      if (!Array.isArray(record) || record.length !== 2) {
        throw new Error(`${label}.entries.${key} contains an invalid asset record`)
      }
      assertCatalogNumber(record[0], `${label}.entries.${key} size`, 0)
      assertSha256(record[1], `${label}.entries.${key} sha256`)
      names.push(entryPath)
    }
    pathsByGroup[key] = names
  }
  assertUniqueCatalogPaths(pathsByGroup, `${label}.entries`)
  if (options.format === 4) assertSkInputs(pathsByGroup, `${label}.entries`)
  return new Set(keys.filter(key => key.startsWith('zones/')).map(key => key.slice(6)))
}

// mirrors tools/assets/catalog.py validate() checks on a release manifest
export function validateReleaseManifest(
  raw: unknown,
  lock: ValidatedAssetLock,
  label: string,
  options: ManifestValidationOptions = {},
): Set<string> {
  const doc = assertExactKeys(raw, ['format', 'version', 'source', 'provenance', 'entries', 'bundles'], label)
  if (doc.format !== lock.format || doc.version !== lock.version || doc.version === 'preview') {
    throw new Error(`${label} metadata disagrees with assets.lock.json`)
  }
  if (typeof doc.source !== 'string' || !SHA1_RE.test(doc.source) ||
      typeof doc.provenance !== 'string' || doc.provenance.length === 0) {
    throw new Error(`${label} lacks valid release provenance`)
  }
  const groups = ASSET_FORMATS[lock.format].groups
  const bundles = assertExactKeys(doc.bundles, groups, `${label}.bundles`)
  for (const key of groups) {
    const meta = assertExactKeys(bundles[key], ['size', 'sha256', 'files'], `${label}.bundles.${key}`)
    assertSha256(meta.sha256, `${label}.bundles.${key}.sha256`)
    assertCatalogNumber(meta.size, `${label}.bundles.${key}.size`, 1)
    if (assertCatalogNumber(meta.files, `${label}.bundles.${key}.files`, 1) !== lock.groups[key]) {
      throw new Error(`${label}.bundles.${key}.files disagrees with assets.lock.json`)
    }
  }
  return assertManifestEntries(doc.entries, lock.groups, label, {format: lock.format, indexes: options.indexes})
}

function requiredCandidateSourcePaths(cand: ValidatedAssetCandidate): string[] {
  const zones = Object.keys(cand.groups).filter(key => key.startsWith('zones/')).map(key => key.slice(6))
  return [
    ...CATALOG_REQUIRED_ROOT_FILES,
    'tools/assets/source-allowlist.txt',
    'tools/assets/withheld.txt',
    'tools/assets/dependencies.txt',
    'tools/core/turbowarp-extensions.mjs',
    ...CATALOG_EXTENSION_FILES,
    ...zones.map(z => `zones/${z}/manifest.json`),
    ...(CATALOG_RUNTIME.every(key => Object.hasOwn(cand.groups, key)) ? ['zones/multi/manifest.json'] : []),
    ...(Object.hasOwn(cand.groups, 'scratch-sk') ? CATALOG_SK_HELPERS : []),
    ...zones.filter(z => CATALOG_ZONES_SK_SET.has(z)).flatMap(z => [`zones/${z}/intake/intake.py`, ...ownerModules(z)]),
  ]
}

// mirrors tools/assets/catalog.py validate_candidate() manifest checks on a candidate manifest
export function validateCandidateManifest(
  raw: unknown,
  cand: ValidatedAssetCandidate,
  label: string,
  options: ManifestValidationOptions = {},
): Set<string> {
  const expected = cand.format === 4 ? [...CANDIDATE_MANIFEST_FIELDS, 'sourceDigests'] : CANDIDATE_MANIFEST_FIELDS
  const doc = assertExactKeys(raw, expected, label)
  if (cand.format === 4) {
    if (!isPlainObject(doc.sourceDigests) || Object.keys(doc.sourceDigests).length === 0) {
      throw new Error(`${label} is missing sourceDigests`)
    }
    const sourceDigests = doc.sourceDigests
    for (const [name, checksum] of Object.entries(sourceDigests)) {
      if (name !== '.nvmrc' && name !== '.python-version') assertCatalogRelativePath(name, `${label}.sourceDigests`)
      assertSha256(checksum, `${label}.sourceDigests.${name}`)
    }
    for (const req of requiredCandidateSourcePaths(cand)) {
      if (!Object.hasOwn(sourceDigests, req)) {
        throw new Error(`${label}.sourceDigests is missing required source: ${req}`)
      }
    }
    if (options.sourceDigests?.exact) {
      for (const [name, expectedSha] of options.sourceDigests.exact) {
        if (!Object.hasOwn(sourceDigests, name) || sourceDigests[name] !== expectedSha) {
          throw new Error(`${label}.sourceDigests is stale or missing: ${name}`)
        }
      }
    }
    if (options.sourceDigests?.digestOnly) {
      for (const name of options.sourceDigests.digestOnly) {
        if (!Object.hasOwn(sourceDigests, name)) {
          throw new Error(`${label}.sourceDigests is missing omitted source: ${name}`)
        }
      }
    }
  }
  for (const field of ['candidate', 'trial', 'format', 'baseFormat', 'baseVersion', 'baseManifest', 'version'] as const) {
    if (doc[field] !== cand[field]) throw new Error(`${label} metadata mismatch on ${field}`)
  }
  return assertManifestEntries(doc.entries, cand.groups, label, {format: cand.format, indexes: options.indexes})
}

// stage.py always copies the base lock. a staged candidate takes precedence over it, regardless of the live env.
async function stageAssets(root: string, physicalRoot: string, raw: unknown): Promise<Pick<StageRecord, 'assets' | 'assetZones'>> {
  if (raw == null) return {assets: null}
  const claim = parseAssetBaseline(raw, 'isolated-build.json assets')
  const readDescriptor = async (name: string) => {
    if (!(await existsEntry(join(root, name)))) return null
    const file = await resolveContainedFile(root, physicalRoot, name, name, {noSymlinks: true})
    const bytes = await readBoundedFile(file.physical, RECEIPT_READ_LIMITS.smallJsonBytes, name, true)
    return parseStrictAssetJson(bytes, `staged ${name}`)
  }
  const rawLock = await readDescriptor('assets.lock.json')
  const rawCandidate = await readDescriptor('candidate.json')
  const rawActive = rawCandidate ?? rawLock
  if (!rawActive) return {assets: null}
  if (claim.source !== (rawCandidate ? 'candidate' : 'release') ||
      claim.version !== rawActive.version || claim.manifestSha256 !== rawActive.manifest) {
    throw new Error('isolated-build.json assets disagree with the staged asset descriptor')
  }
  if (!rawLock) return {assets: null}
  const lock = validateAssetLock(rawLock, 'staged assets.lock.json')
  const candidate = rawCandidate ? validateAssetCandidate(rawCandidate, lock, 'staged candidate.json') : null
  const activeGroups = candidate ? candidate.groups : lock.groups
  const activeFormat = candidate ? candidate.format : lock.format
  const descriptorZones = new Set(Object.keys(activeGroups).filter(key => key.startsWith('zones/')).map(key => key.slice(6)))

  const readManifest = async (expectedSha: string, label: string) => {
    const rel = join('cache', 'assets', expectedSha + '.json')
    if (!(await existsEntry(join(root, rel)))) return null
    const file = await resolveContainedFile(root, physicalRoot, rel, label, {noSymlinks: true})
    const bytes = await readBoundedFile(file.physical, RECEIPT_READ_LIMITS.assetManifestBytes, label, true)
    if (!bytes.byteLength || sha(bytes) !== expectedSha) throw new Error(`${label} digest mismatch`)
    return parseStrictAssetJson(bytes, label, true)
  }

  const activeManifest = await readManifest(claim.manifestSha256, 'staged asset manifest')
  if (!activeManifest) return {assets: null, assetZones: descriptorZones}
  const indexes = await readAssetIndexes(root, physicalRoot, activeGroups, {
    format: activeFormat,
    label: 'staged asset path indexes',
    requireDir: false,
  })
  if (indexes) {
    for (const baseKey of CATALOG_BASE) {
      if (!Object.hasOwn(indexes, baseKey)) {
        throw new Error(`staged asset path indexes missing required base group "${baseKey}"`)
      }
    }
  }
  let sourceDigests: CandidateSourceDigestCheck | undefined
  let verifiedOnDisk = Boolean(indexes)
  if (candidate && candidate.format === 4) {
    if (indexes) {
      const stagedKeys = Object.keys(indexes)
      const hasMulti = await existsEntry(join(root, 'zones', 'multi', 'manifest.json'))
      const scope = selectStageScope(stagedKeys, hasMulti)
      const selectedSources = await readSelectedCandidateSources(root, physicalRoot, stagedKeys, {
        scope,
        label: 'staged candidate sources',
        staged: scope !== 'verification',
        requireAllowlist: false,
      })
      if (selectedSources) sourceDigests = selectedSources
      else verifiedOnDisk = false
    } else {
      verifiedOnDisk = false
    }
  }
  const manifestZones = candidate
    ? validateCandidateManifest(activeManifest, candidate, 'staged candidate manifest', {
        indexes: indexes ?? undefined,
        sourceDigests,
      })
    : validateReleaseManifest(activeManifest, lock, 'staged release manifest', {indexes: indexes ?? undefined})
  if (candidate && lock.manifest) {
    const baseManifest = await readManifest(lock.manifest, 'staged base asset manifest')
    if (baseManifest) validateReleaseManifest(baseManifest, lock, 'staged base asset manifest')
  }
  const indexedZones = indexes
    ? new Set(Object.keys(indexes).filter(key => key.startsWith('zones/')).map(key => key.slice(6)))
    : null
  if (!verifiedOnDisk) return {assets: null, assetZones: indexedZones ?? manifestZones}
  if (!indexedZones || indexedZones.size === 0) return {assets: null, assetZones: indexedZones ?? new Set()}
  return {assets: claim, assetZones: indexedZones}
}

async function resolveStageMetadata(
  isolatedRoot: string,
  physicalIsolatedRoot: string,
  explicitArchiveId: string | null,
  explicitArtifact: string | null,
  maxArchiveBytes: number,
): Promise<{
  archiveId: string
  artifactPath: string | null
  physicalArtifactPath: string | null
  workspaceDir: string | null
  physicalWorkspaceDir: string | null
  receiptsDir: string | null
  physicalReceiptsDir: string | null
  expectedArchiveSha256: string | null
  expectedArchiveByteLength: number | null
  expectedCompiledSha256: string | null
  expectedTier: string | null
  zoneBinding?: ZoneBinding
  stageRecord?: StageRecord
  expectedZoneCount: number | null
}> {
  const multiBase = join(isolatedRoot, 'zones', 'multi')
  const isoMetaFull = join(isolatedRoot, 'isolated-build.json')
  if (await existsEntry(isoMetaFull)) {
    const file = await resolveContainedFile(
      isolatedRoot,
      physicalIsolatedRoot,
      'isolated-build.json',
      'isolated-build.json',
      {noSymlinks: true},
    )
    const meta = await readBoundedJson<unknown>(file.physical, RECEIPT_READ_LIMITS.smallJsonBytes, 'isolated-build.json')
    if (!isPlainObject(meta)) throw new Error(`isolated-build.json must be an object: ${file.resolved}`)
    const archiveId = assertValidArchiveId(assertNonEmptyString(meta.archiveId, 'isolated-build.json archiveId'))
    if (explicitArchiveId !== null && archiveId !== explicitArchiveId) {
      throw new Error(
        `Isolated stage ${isolatedRoot} built archiveId "${archiveId}", which conflicts with --archive "${explicitArchiveId}"`,
      )
    }
    if (meta.stageDir !== undefined) {
      const metaStage = assertNonEmptyString(meta.stageDir, 'isolated-build.json stageDir')
      let physicalMetaStage: string
      try {
        physicalMetaStage = await realpath(metaStage)
      } catch {
        throw new Error(`isolated-build.json stageDir does not resolve to ${isolatedRoot}: ${metaStage}`)
      }
      if (physicalMetaStage !== physicalIsolatedRoot) {
        throw new Error(`isolated-build.json stageDir (${metaStage}) differs from --isolated-root (${isolatedRoot})`)
      }
    }
    const metaSha = assertSha256(meta.sha256, 'isolated-build.json sha256')
    const metaTier = meta.tier === undefined ? null : assertValidTier(meta.tier, 'isolated-build.json tier')
    const metaZoneCount =
      meta.zoneCount === undefined ? null : assertNonNegativeInt(meta.zoneCount, 'isolated-build.json zoneCount')
    if (metaZoneCount === 0) throw new Error('isolated-build.json zoneCount must be >= 1')
    const stageRecord: StageRecord = {
      replicate: meta.replicate === undefined ? null : assertNonNegativeInt(meta.replicate, 'isolated-build.json replicate'),
      composition: meta.composition,
      ...await stageAssets(isolatedRoot, physicalIsolatedRoot, meta.assets),
    }
    const multi = await resolveContainedDir(isolatedRoot, physicalIsolatedRoot, multiBase, 'stage zones/multi', {
      noSymlinks: true,
    })
    const buildsDir = await resolveContainedDir(
      isolatedRoot,
      physicalIsolatedRoot,
      join(multi.resolved, 'builds'),
      'stage builds',
      {noSymlinks: true},
    )
    const archive = await resolveContainedFile(
      buildsDir.resolved,
      buildsDir.physical,
      resolve(isolatedRoot, assertNonEmptyString(meta.archivePath, 'isolated-build.json archivePath')),
      'isolated-build.json archivePath',
      {noSymlinks: true},
    )
    const workspace = await resolveContainedDir(
      isolatedRoot,
      physicalIsolatedRoot,
      resolve(isolatedRoot, assertNonEmptyString(meta.workspaceDir, 'isolated-build.json workspaceDir')),
      'isolated-build.json workspaceDir',
      {noSymlinks: true},
    )
    const canonicalWorkspace = sourceRoot(multi.resolved, archiveId)
    if (workspace.resolved !== canonicalWorkspace) {
      throw new Error(
        `isolated-build.json workspaceDir (${workspace.resolved}) differs from canonical owner ${canonicalWorkspace}`,
      )
    }
    await resolveContainedFile(
      workspace.resolved,
      workspace.physical,
      'scratch-workspace.json',
      'isolated-build.json workspace manifest',
      {noSymlinks: true},
    )
    const receipts = await resolveContainedDir(
      isolatedRoot,
      physicalIsolatedRoot,
      resolve(isolatedRoot, assertNonEmptyString(meta.receiptsDir, 'isolated-build.json receiptsDir')),
      'isolated-build.json receiptsDir',
      {noSymlinks: true},
    )
    const canonicalReceipts = receiptRoot(multi.resolved, metaSha.slice(0, 12))
    if (receipts.resolved !== canonicalReceipts) {
      throw new Error(
        `isolated-build.json receiptsDir (${receipts.resolved}) differs from canonical owner ${canonicalReceipts}`,
      )
    }
    const pointer = await readStagePointer(isolatedRoot, physicalIsolatedRoot, multiBase, archiveId)
    if (pointer) {
      if (
        pointer.sha256 !== metaSha ||
        pointer.physicalArchivePath !== archive.physical ||
        pointer.physicalWorkspaceDir !== workspace.physical ||
        pointer.physicalReceiptsDir !== receipts.physical
      ) {
        throw new Error(`isolated-build.json disagrees with stage build pointer for archiveId "${archiveId}" in ${isolatedRoot}`)
      }
      if (metaZoneCount !== null && pointer.zoneCount !== null && pointer.zoneCount !== metaZoneCount) {
        throw new Error(
          `isolated-build.json zoneCount (${metaZoneCount}) disagrees with stage build pointer (${pointer.zoneCount})`,
        )
      }
      if (metaTier !== null && pointer.tier !== null && pointer.tier !== metaTier) {
        throw new Error(`isolated-build.json tier (${metaTier}) disagrees with stage build pointer (${pointer.tier})`)
      }
    }
    return {
      archiveId,
      artifactPath: archive.resolved,
      physicalArtifactPath: archive.physical,
      workspaceDir: workspace.resolved,
      physicalWorkspaceDir: workspace.physical,
      receiptsDir: receipts.resolved,
      physicalReceiptsDir: receipts.physical,
      expectedArchiveSha256: metaSha,
      expectedArchiveByteLength: pointer?.byteLength ?? null,
      expectedCompiledSha256: pointer?.compiledSha256 ?? null,
      zoneBinding: pointer?.zoneBinding,
      stageRecord,
      expectedTier: pointer?.tier ?? metaTier,
      expectedZoneCount: metaZoneCount ?? pointer?.zoneCount ?? null,
    }
  }

  const archiveId = explicitArchiveId ?? 'turbowarp-hfr'
  const pointer = await readStagePointer(isolatedRoot, physicalIsolatedRoot, multiBase, archiveId)
  if (pointer) {
    return {
      archiveId,
      artifactPath: pointer.archivePath,
      physicalArtifactPath: pointer.physicalArchivePath,
      workspaceDir: pointer.workspaceDir,
      physicalWorkspaceDir: pointer.physicalWorkspaceDir,
      receiptsDir: pointer.receiptsDir,
      physicalReceiptsDir: pointer.physicalReceiptsDir,
      expectedArchiveSha256: pointer.sha256,
      expectedArchiveByteLength: pointer.byteLength,
      expectedCompiledSha256: pointer.compiledSha256,
      zoneBinding: pointer.zoneBinding,
      expectedTier: pointer.tier,
      expectedZoneCount: pointer.zoneCount,
    }
  }

  let workspaceDir: string | null = null
  let physicalWorkspaceDir: string | null = null
  if (await existsEntry(multiBase)) {
    await resolveContainedDir(isolatedRoot, physicalIsolatedRoot, multiBase, 'stage zones/multi', {noSymlinks: true})
  }
  const genCandidate = join(multiBase, 'generated', archiveId)
  if (await existsEntry(genCandidate)) {
    const ws = await resolveContainedDir(isolatedRoot, physicalIsolatedRoot, genCandidate, 'stage generated workspace', {
      noSymlinks: true,
    })
    if (await existsEntry(join(ws.physical, 'scratch-workspace.json'))) {
      await resolveContainedFile(ws.resolved, ws.physical, 'scratch-workspace.json', 'stage workspace manifest', {
        noSymlinks: true,
      })
      workspaceDir = ws.resolved
      physicalWorkspaceDir = ws.physical
    }
  }

  let artifactPath: string | null = null
  let physicalArtifactPath: string | null = null
  const buildsDir = join(multiBase, 'builds')
  if (await existsEntry(buildsDir)) {
    const builds = await resolveContainedDir(isolatedRoot, physicalIsolatedRoot, buildsDir, 'stage builds', {noSymlinks: true})
    const prefix = `multi-${archiveId}-`
    const matches = (await readdir(builds.physical)).filter(name => name.startsWith(prefix) && name.endsWith('.sb3'))
    if (matches.length === 1) {
      const found = await resolveContainedFile(
        builds.resolved,
        builds.physical,
        join(builds.resolved, matches[0]),
        'stage archive',
        {noSymlinks: true},
      )
      artifactPath = found.resolved
      physicalArtifactPath = found.physical
    } else if (matches.length > 1) {
      if (!explicitArtifact) {
        throw new Error(`Multiple archives match ${prefix}*.sb3 inside ${isolatedRoot}; pass --artifact explicitly`)
      }
      const explicitFile = await resolveContainedFile(
        builds.resolved,
        builds.physical,
        explicitArtifact,
        '--artifact',
        {noSymlinks: true},
      )
      const matchPhysicals = await Promise.all(
        matches.map(async name =>
          (await resolveContainedFile(builds.resolved, builds.physical, join(builds.resolved, name), 'stage archive', {
            noSymlinks: true,
          })).physical,
        ),
      )
      if (!matchPhysicals.includes(explicitFile.physical)) {
        throw new Error(`Explicit --artifact ${explicitArtifact} is not one of the ${prefix}*.sb3 archives in ${isolatedRoot}`)
      }
      artifactPath = explicitFile.resolved
      physicalArtifactPath = explicitFile.physical
    }
  }

  let receiptsDir: string | null = null
  let physicalReceiptsDir: string | null = null
  if (physicalArtifactPath) {
    const hash12 = sha(await readBoundedFile(physicalArtifactPath, maxArchiveBytes, 'stage archive')).slice(0, 12)
    const recCandidate = join(multiBase, 'evidence', 'builds', hash12)
    if (await existsEntry(recCandidate)) {
      const rec = await resolveContainedDir(isolatedRoot, physicalIsolatedRoot, recCandidate, 'stage receipts', {
        noSymlinks: true,
      })
      receiptsDir = rec.resolved
      physicalReceiptsDir = rec.physical
    }
  }

  if (!artifactPath && !workspaceDir) {
    throw new Error(`No isolated workspace or archive for "${archiveId}" found in ${isolatedRoot}`)
  }
  return {
    archiveId,
    artifactPath,
    physicalArtifactPath,
    workspaceDir,
    physicalWorkspaceDir,
    receiptsDir,
    physicalReceiptsDir,
    expectedArchiveSha256: null,
    expectedArchiveByteLength: null,
    expectedCompiledSha256: null,
    expectedTier: null,
    expectedZoneCount: null,
  }
}

async function assertExplicitPathType(rawPath: string, kind: 'file' | 'dir', flag: string): Promise<{resolved: string; physical: string}> {
  const resolved = resolve(rawPath)
  let physical: string
  try {
    physical = await realpath(resolved)
  } catch (error: any) {
    throw new Error(`${flag} is missing or unreadable (${error?.code ?? 'error'}): ${resolved}`)
  }
  const info = await stat(physical)
  if (kind === 'file' && !info.isFile()) throw new Error(`${flag} must be a regular file: ${resolved}`)
  if (kind === 'dir' && !info.isDirectory()) throw new Error(`${flag} must be a directory: ${resolved}`)
  return {resolved, physical}
}

// resolve isolated stage or standalone explicit inputs and fail closed on any stage/explicit conflict
export async function resolveCapacityInputs(
  values: Record<string, unknown>,
  maxArchiveBytes: number,
): Promise<ResolvedCapacityInputs> {
  const explicitArchiveId = values.archive !== undefined ? assertValidArchiveId(String(values.archive)) : null
  const explicitArtifact = values.artifact ? await assertExplicitPathType(String(values.artifact), 'file', '--artifact') : null
  const explicitWorkspace = values.workspace ? await assertExplicitPathType(String(values.workspace), 'dir', '--workspace') : null
  const explicitReceipts = values.receipts ? await assertExplicitPathType(String(values.receipts), 'dir', '--receipts') : null

  if (!values['isolated-root']) {
    return {
      isolatedRoot: null,
      physicalIsolatedRoot: null,
      archiveId: explicitArchiveId,
      artifactPath: explicitArtifact?.resolved ?? null,
      workspaceDir: explicitWorkspace?.resolved ?? null,
      receiptsDir: explicitReceipts?.resolved ?? null,
      expectedArchiveSha256: null,
      expectedArchiveByteLength: null,
      expectedCompiledSha256: null,
      expectedTier: null,
      expectedZoneCount: null,
    }
  }

  const rootCheck = await assertExplicitPathType(String(values['isolated-root']), 'dir', '--isolated-root')
  if (isProtectedPath(rootCheck.resolved) || isProtectedPath(rootCheck.physical)) {
    throw new Error('--isolated-root must point to an isolated staging/output root, never the live repo or zones/')
  }

  const stage = await resolveStageMetadata(
    rootCheck.physical,
    rootCheck.physical,
    explicitArchiveId,
    explicitArtifact?.physical ?? null,
    maxArchiveBytes,
  )

  // reject any explicit override that escapes the isolated root or conflicts with the stage's pinned files
  const reconcile = (
    explicit: {resolved: string; physical: string} | null,
    discovered: string | null,
    discoveredPhysical: string | null,
    flag: string,
  ): string | null => {
    if (!explicit) return discovered
    if (!isStrictlyInside(rootCheck.physical, explicit.physical)) {
      throw new Error(`Mixed inputs: ${flag} (${explicit.resolved}) is outside --isolated-root (${rootCheck.resolved})`)
    }
    if (discoveredPhysical && explicit.physical !== discoveredPhysical) {
      throw new Error(
        `Mixed inputs: ${flag} (${explicit.resolved}) conflicts with --isolated-root ${discovered}`,
      )
    }
    return explicit.physical
  }

  return {
    isolatedRoot: rootCheck.physical,
    physicalIsolatedRoot: rootCheck.physical,
    archiveId: stage.archiveId,
    artifactPath: reconcile(explicitArtifact, stage.artifactPath, stage.physicalArtifactPath, '--artifact'),
    workspaceDir: reconcile(explicitWorkspace, stage.workspaceDir, stage.physicalWorkspaceDir, '--workspace'),
    receiptsDir: reconcile(explicitReceipts, stage.receiptsDir, stage.physicalReceiptsDir, '--receipts'),
    expectedArchiveSha256: stage.expectedArchiveSha256,
    expectedArchiveByteLength: stage.expectedArchiveByteLength,
    expectedCompiledSha256: stage.expectedCompiledSha256,
    zoneBinding: stage.zoneBinding,
    stageRecord: stage.stageRecord,
    expectedTier: stage.expectedTier,
    expectedZoneCount: stage.expectedZoneCount,
  }
}
