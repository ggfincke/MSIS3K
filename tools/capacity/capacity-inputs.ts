// tools/capacity/capacity-inputs.ts
// path isolation, live pointer checks, stage discovery & cryptographic receipt validation for capacity runs

import {isDeepStrictEqual} from 'node:util'
import {lstat, open, readdir, realpath, stat} from 'node:fs/promises'
import {constants, lstatSync, readlinkSync, realpathSync} from 'node:fs'
import {basename, dirname, isAbsolute, join, relative, resolve, sep} from 'node:path'
import {fileURLToPath} from 'node:url'
import {POINTER_SCHEMA, pointerId, pointerName, receiptRoot, sourceRoot} from '../core/archives.mjs'
import {TIERS} from '../core/tiers.mjs'
import {edit, sha} from '../core/toolkit.mjs'

export const CAPACITY_REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')
export const CAPACITY_PHYSICAL_REPO_ROOT = realpathSync(CAPACITY_REPO_ROOT)
export const CAPACITY_LIVE_ZONES_DIR = join(CAPACITY_REPO_ROOT, 'zones')
export const CAPACITY_PHYSICAL_LIVE_ZONES_DIR = lstatSync(CAPACITY_LIVE_ZONES_DIR, {throwIfNoEntry: false})
  ? realpathSync(CAPACITY_LIVE_ZONES_DIR)
  : join(CAPACITY_PHYSICAL_REPO_ROOT, 'zones')

const SHA256_RE = /^[a-f0-9]{64}$/
const SHA12_RE = /^[a-f0-9]{12}$/
const SAFE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]*$/
const LIVE_POINTER_PATTERN = 'zones/*/evidence/latest-build.json and latest-*-build.json'
const MEDIA_IMPORTS_CHUNK_BYTES = 64 * 1024
const MEDIA_IMPORTS_MAX_DEPTH = 64
const MEDIA_IMPORTS_MAX_TOP_KEYS = 1024
const MEDIA_IMPORTS_MAX_SCALAR_CHARS = 4096

// bounded receipt read caps (media-imports.json reaches ~228 MiB on 14-zone builds)
export const RECEIPT_READ_LIMITS = Object.freeze({
  smallJsonBytes: 32 * 1024 * 1024,
  compileJsonBytes: 128 * 1024 * 1024,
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

export interface ValidatedZonesReceipt {
  zones: Array<{id: string; index: number}>
  shared: string[] | null
  renamed: Record<string, Record<string, string>> | null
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
  return {
    sha256: compileSha,
    destination,
    plan: {manifestSha256, baselineArtifactSha256, sourceSetSha256, candidateSha256, sourceFiles, costs, limits},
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

function parseZonesReceipt(raw: unknown, filePath: string): ValidatedZonesReceipt {
  if (!isPlainObject(raw) || !Array.isArray(raw.zones) || raw.zones.length === 0) {
    throw new Error(`zones.json must be an object with a non-empty zones array: ${filePath}`)
  }
  const seenIds = new Set<string>()
  const zones = raw.zones.map((entry, idx) => {
    if (!isPlainObject(entry)) throw new Error(`zones.json zones[${idx}] must be an object`)
    const id = assertNonEmptyString(entry.id, `zones.json zones[${idx}].id`)
    const index = assertNonNegativeInt(entry.index, `zones.json zones[${idx}].index`)
    if (index !== idx + 1) throw new Error(`zones.json zones[${idx}].index must be ${idx + 1} (got ${index})`)
    if (seenIds.has(id)) throw new Error(`zones.json contains duplicate zone id "${id}"`)
    seenIds.add(id)
    return {id, index}
  })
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
  if (tok !== null || stack.length !== 0 || expect !== 'after-val') {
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
  }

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
  }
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

// each merged simulation owns one zone-entry receiver, independent of the labels in zones.json
export function assertZoneReceivers(zones: ValidatedZonesReceipt, targets: any[]) {
  let receivers = 0
  for (const target of targets) {
    for (const block of Object.values(target.blocks) as any[]) {
      if (block.opcode === 'event_whenbroadcastreceived' && block.fields?.BROADCAST_OPTION?.[0] === 's3k_zone_enter') receivers++
    }
  }
  if (receivers !== zones.zones.length) throw new Error(`zones.json lists ${zones.zones.length} zones for ${receivers} archive receivers`)
}

export function assertZonesMatchTargets(
  zones: ValidatedZonesReceipt,
  targetNames: Iterable<string>,
  context: string,
): void {
  const present = new Set(targetNames)
  const mapped = new Set(['Stage', 'S3K Zone Select', ...zones.shared ?? []])
  for (const mapping of Object.values(zones.renamed ?? {})) {
    for (const name of Object.values(mapping)) mapped.add(name)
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
      zones: raw.zones, archiveId, profile: raw.profile, acts: raw.acts,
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
    expectedTier: stage.expectedTier,
    expectedZoneCount: stage.expectedZoneCount,
  }
}
