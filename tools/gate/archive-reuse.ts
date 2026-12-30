// tools/gate/archive-reuse.ts
// verify incremental build profiles, certification closure & atomic baseline freezing

import {createHash, randomUUID} from 'node:crypto'
import {
  closeSync,
  constants as fsConstants,
  createReadStream,
  fstatSync,
  fsync,
  fsyncSync,
  linkSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  openSync,
  readdirSync,
  readSync,
  rmdirSync,
  unlinkSync,
  writeSync,
  type BigIntStats,
} from 'node:fs'
import {lstat, mkdir, open, readdir, readFile, realpath, type FileHandle} from 'node:fs/promises'
import {constants, tmpdir} from 'node:os'
import {basename, dirname, isAbsolute, join, relative, resolve, sep} from 'node:path'
import {fileURLToPath} from 'node:url'
import {isDeepStrictEqual} from 'node:util'
import {POINTER_SCHEMA, archiveId, ownedPath, pointerId, pointerName, receiptRoot, sourceRoot} from '../core/archives.mjs'
import {PROFILES, ZONE_ORDER} from '../core/engine.mjs'
import {COMPILE_LIMITS} from '../core/limits.mjs'
import {TIERS} from '../core/tiers.mjs'
import {audioReceiptMissingMusic, bindCompareMap, bindZonesReceipt, campaignMultiProblems} from './gate-policy.mjs'
import {toolkitChanges} from './gate-verification.ts'

type Json = Record<string, any>
type FileDigest = {sha256: string; byteLength: number}
type HashCache = Map<string, FileDigest>
type ManifestArchive = {id: string; profile: string; acts: number[]; tier: string; standalone: boolean; view: Json}
type ZoneManifestInfo = {
  zoneRoot: string
  manifest: Json
  entries: ManifestArchive[]
  byId: Map<string, ManifestArchive>
  isMulti: boolean
}
type ProfileCheck =
  | {
    ok: true
    id: string
    pointer: Json
    pointerSha256: string
    archivePath: string
    compiledSha256: string
    compileBytes: Buffer
    settingsBytes: Buffer
    manifestBytes: Buffer
    audioBytes: Buffer
    audioJson: Json
  }
  | {ok: false; id: string; reason: string}

export type BuildInspection = {missing: string[]; kept: string | null; certified: boolean}

export type InspectDeps = {
  root: string
  zoneBuildRunId: (zone: string, opts?: {released?: boolean}) => Promise<string>
  readToolkitIdentity: () => Promise<Json>
  certificationPolicyHash: () => Promise<string>
  checkCertificationReceipt: (zoneRoot: string, latest: Json, bytes: Buffer) => Promise<unknown>
  profileReplaysMatch: (
    zoneRoot: string,
    names: string[],
    latest: Json,
    policySha256: string,
    opts?: {continuation?: boolean; toolchain?: Json; assetManifest?: Json; released?: boolean; env?: NodeJS.ProcessEnv},
  ) => Promise<boolean>
  canonicalManifestSha256: (manifest: Json) => string
  settingsSourcePaths: ReadonlyArray<string>
  readToolchain?: (zone: string, manifest: Json) => Promise<Json>
  readAssetManifest?: (rootDir: string, opts?: {env?: NodeJS.ProcessEnv}) => Promise<Json>
}

export type InspectOptions = {deps?: Partial<InspectDeps>; released?: boolean; env?: NodeJS.ProcessEnv}

export type CampaignReleaseProblem = {step: string; file: string; reason: string}

export type CampaignReleaseReport = {
  ok: boolean
  zone: string
  profiles: string[]
  released: boolean
  buildRunId: string | null
  assetManifest: Json | null
  toolchain: Json | null
  toolkit: Json | null
  archives: Record<string, {path: string; sha256: string; byteLength: number; pointerSha256: string}>
  certification: {receipt: string; receiptSha256: string; runRoot: string} | null
  problems: CampaignReleaseProblem[]
}

export type CampaignReleaseOptions = {
  zone?: string
  profiles?: string[]
  released?: boolean
  env?: NodeJS.ProcessEnv
  deps?: Partial<InspectDeps>
}

export type FreezeSnapshot = {
  head: string
  dirty: boolean
  trackedStatus: string
  toolkit: Json
  policy: string
  runIds: Record<string, string>
}

export type FreezePick = {path: string; pointerSha256?: string; sha256: string; runId: string; id: string; certification?: Json}
export type ZoneBuildOutcome = {failed: string | null; kept?: string | null; build?: number; certify?: number; reused?: boolean; deadline?: boolean}

export type FreezeOptions = {
  dir: string
  logsDir?: string
  root?: string
  zones: string[]
  requiredZones: string[]
  idsOf: (zone: string) => string[]
  buildZones: (zones: string[], logs: string) => Promise<Record<string, ZoneBuildOutcome>>
  pick: (source: string, zone: string, id: string) => Promise<FreezePick>
  structuralOf: (zone: string, picked: Record<string, FreezePick>) => Promise<Record<string, Json>>
  timing: (outcome: ZoneBuildOutcome) => string
  git: (...argv: string[]) => string
  deps?: Partial<InspectDeps>
  deadlineReached?: () => boolean
  log?: (line: string) => void
  errorLog?: (line: string) => void
}

const DEFAULT_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const CAMPAIGN_ZONE_IDS: ReadonlyArray<string> = (ZONE_ORDER as [string, string][]).map(([id]) => id)
const SK_ZONE_IDS: ReadonlyArray<string> = CAMPAIGN_ZONE_IDS.slice(6)
const CAMPAIGN_RELEASE_PROFILES: ReadonlyArray<string> = ['turbowarp', 'turbowarp-hfr']
const DEADLINE_EXIT_CODE = 124
const sha = (bytes: Uint8Array | string) => createHash('sha256').update(bytes).digest('hex')
const cut = (value: unknown) => String(value).slice(0, 12)
const isSha256 = (value: unknown): value is string => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value)
const isPlainObject = (value: unknown): value is Json => typeof value === 'object' && value !== null && !Array.isArray(value)
const isZoneName = (value: unknown): value is string =>
  typeof value === 'string' && value.length > 0 && !/[\\/]/.test(value) && value !== '.' && value !== '..'

// zones whose first structural certification must include the toolkit continuation & browser smoke check
export const CONTINUATION_ZONES: ReadonlySet<string> = new Set(['icecap'])
export const requiresContinuation = (zone: string): boolean => CONTINUATION_ZONES.has(zone)
export const certifyArgs = (zone: string): string[] =>
  ['tools/certify/certify.mjs', '--zone', zone, '--force', ...(requiresContinuation(zone) ? ['--continuation'] : [])]

async function defaultInspectDeps(overrides: Partial<InspectDeps> = {}): Promise<InspectDeps> {
  const root = overrides.root ?? DEFAULT_ROOT
  const [buildInputs, toolkit, certProfile, settingsMod] = await Promise.all([
    overrides.zoneBuildRunId ? null : import('../build/build-inputs.mjs'),
    overrides.readToolkitIdentity && overrides.canonicalManifestSha256 ? null : import('../core/toolkit.mjs'),
    overrides.certificationPolicyHash && overrides.checkCertificationReceipt && overrides.profileReplaysMatch
      ? null : import('../certify/certification-profile.mjs'),
    overrides.settingsSourcePaths ? null : import('../build/project-settings.mjs'),
  ])
  const readToolchain = overrides.readToolchain ?? (
    typeof buildInputs?.toolchain === 'function' && typeof buildInputs?.shipsMp3 === 'function'
      ? async (_zone: string, manifest: Json) => buildInputs.toolchain(buildInputs.shipsMp3(manifest))
      : undefined
  )
  const readAssetManifest = overrides.readAssetManifest ?? (
    typeof certProfile?.readAssetManifest === 'function'
      ? (rootDir: string, opts?: {env?: NodeJS.ProcessEnv}) => certProfile.readAssetManifest(rootDir, opts)
      : undefined
  )
  // certification-profile.mjs uses `= undefined` defaults in JS destructuring, which tsc narrows to undefined under allowJs
  const profileReplaysMatch: InspectDeps['profileReplaysMatch'] = overrides.profileReplaysMatch ?? (
    certProfile!.profileReplaysMatch as InspectDeps['profileReplaysMatch']
  )
  return {
    root,
    zoneBuildRunId: overrides.zoneBuildRunId ?? buildInputs!.zoneBuildRunId,
    readToolkitIdentity: overrides.readToolkitIdentity ?? toolkit!.readIdentity,
    certificationPolicyHash: overrides.certificationPolicyHash ?? certProfile!.certificationPolicyHash,
    checkCertificationReceipt: overrides.checkCertificationReceipt ?? certProfile!.checkCertificationReceipt,
    profileReplaysMatch,
    canonicalManifestSha256: overrides.canonicalManifestSha256 ?? ((manifest: Json) => toolkit!.edit.editEvidenceCanonicalSha256V1(manifest)),
    settingsSourcePaths: overrides.settingsSourcePaths ?? settingsMod!.SETTINGS_SOURCE_PATHS,
    ...(readToolchain ? {readToolchain} : {}),
    ...(readAssetManifest ? {readAssetManifest} : {}),
  }
}

async function hashFile(filePath: string, cache?: HashCache): Promise<FileDigest> {
  const cached = cache?.get(filePath)
  if (cached) return cached
  const handle = await open(filePath, fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0) | (fsConstants.O_NONBLOCK ?? 0))
  try {
    const st = fstatSync(handle.fd, {bigint: true})
    if (!st.isFile()) throw new Error('Not a regular file: ' + filePath)
    // a build can still be writing. bound the stream and reject any change since opening the file
    const hash = createHash('sha256')
    let byteLength = 0
    if (st.size > 0n) {
      const stream = createReadStream(filePath, {fd: handle.fd, autoClose: false, end: Number(st.size) - 1})
      for await (const chunk of stream) {
        byteLength += chunk.length
        hash.update(chunk)
      }
    }
    const after = safeLstatSync(filePath)
    if (!after || BigInt(byteLength) !== st.size || st.dev !== after.dev || st.ino !== after.ino || st.size !== after.size ||
        st.mtimeNs !== after.mtimeNs || st.ctimeNs !== after.ctimeNs) {
      throw new Error('File changed while hashing: ' + filePath)
    }
    const digest = {sha256: hash.digest('hex'), byteLength}
    cache?.set(filePath, digest)
    return digest
  } finally {
    await handle.close()
  }
}

async function readOwnedBytes(baseRoot: string, owner: string, target: string): Promise<Buffer> {
  const resolved = await ownedPath(baseRoot, owner, target)
  if (!lstatSync(resolved).isFile()) throw new Error('Not a regular file: ' + resolved)
  return readFile(resolved)
}

async function readOwnedJson(baseRoot: string, owner: string, target: string): Promise<{bytes: Buffer; json: Json}> {
  const bytes = await readOwnedBytes(baseRoot, owner, target)
  const parsed = JSON.parse(bytes.toString('utf8'))
  if (!isPlainObject(parsed)) throw new Error('Expected JSON object at ' + target)
  return {bytes, json: parsed}
}

async function readZoneManifest(root: string, zone: string): Promise<ZoneManifestInfo> {
  if (!isZoneName(zone)) throw new Error('Invalid zone name: ' + String(zone))
  const zoneRoot = join(root, 'zones', zone)
  const manifestPath = await ownedPath(root, join(root, 'zones'), join(zoneRoot, 'manifest.json'))
  const manifest = JSON.parse(await readFile(manifestPath, 'utf8'))
  if (!isPlainObject(manifest) || !Array.isArray(manifest.archives) || !manifest.archives.length) {
    throw new Error('Invalid zone manifest for ' + zone)
  }
  const byId = new Map<string, ManifestArchive>()
  const entries: ManifestArchive[] = []
  for (const raw of manifest.archives) {
    const tier = raw.tier ?? 'max', standalone = Boolean(raw.standalone)
    const view = (PROFILES as Record<string, Json>)[raw.profile]
    if (!view) throw new Error('Unknown view profile ' + String(raw.profile) + ' in zones/' + zone + '/manifest.json')
    if (!Object.hasOwn(TIERS, tier)) throw new Error('Unknown tier ' + String(tier) + ' in zones/' + zone + '/manifest.json')
    const id = archiveId(view, raw.acts, tier, standalone)
    if (byId.has(id)) throw new Error('Duplicate archive ' + id + ' in zones/' + zone + '/manifest.json')
    const entry: ManifestArchive = {id, profile: raw.profile, acts: raw.acts, tier, standalone, view}
    byId.set(id, entry)
    entries.push(entry)
  }
  return {zoneRoot, manifest, entries, byId, isMulti: Array.isArray(manifest.zones)}
}

// verify a list of {path, sha256, byteLength?} entries against actual file hashes under base
async function verifySourceEntries(
  base: string,
  entries: unknown,
  cache: HashCache,
  label: string,
  requiredPaths: ReadonlyArray<string> = [],
): Promise<string | null> {
  if (!Array.isArray(entries) || !entries.length) return label + ' list is missing or empty'
  const seen = new Set<string>()
  for (const entry of entries) {
    if (!isPlainObject(entry) || typeof entry.path !== 'string' || !entry.path || !isSha256(entry.sha256)) {
      return label + ' has invalid entry shape'
    }
    if (entry.byteLength !== undefined && (!Number.isSafeInteger(entry.byteLength) || entry.byteLength < 0)) {
      return label + ' has invalid byte length for ' + entry.path
    }
    if (seen.has(entry.path)) return label + ' duplicate path: ' + entry.path
    const resolved = await ownedPath(base, base, entry.path).catch(() => null)
    if (!resolved) return label + ' missing or escapes root: ' + entry.path
    const digest = await hashFile(resolved, cache).catch(() => null)
    if (!digest) return label + ' unreadable: ' + entry.path
    if (digest.sha256 !== entry.sha256) return label + ' hash mismatch: ' + entry.path
    if (entry.byteLength !== undefined && digest.byteLength !== entry.byteLength) {
      return label + ' byte length mismatch: ' + entry.path
    }
    seen.add(entry.path)
  }
  for (const required of requiredPaths) {
    if (!seen.has(required)) return label + ' missing required entry: ' + required
  }
  return null
}

function requiredManifestSourcePaths(manifest: Json): string[] | null {
  if (!Array.isArray(manifest.targets) || !manifest.targets.length) return null
  const paths = ['baseline.sb3']
  for (const target of manifest.targets) {
    if (!isPlainObject(target)) return null
    for (const category of ['scripts', 'procedures'] as const) {
      if (!Array.isArray(target[category])) return null
      for (const item of target[category]) {
        if (!isPlainObject(item) || typeof item.path !== 'string' || !item.path) return null
        paths.push(item.path)
      }
    }
  }
  if (typeof manifest.editorSourcePath === 'string' && manifest.editorSourcePath) paths.push(manifest.editorSourcePath)
  return paths
}

async function verifyCompileAndManifest(
  zoneRoot: string,
  entry: ManifestArchive,
  pointer: Json,
  receiptDir: string,
  deps: InspectDeps,
  cache: HashCache,
): Promise<{compiledDigest: FileDigest; compileBytes: Buffer; compile: Json; manifestBytes: Buffer} | string> {
  if (pointer.compiled?.destination !== join(receiptDir, 'compiled.sb3') || !isSha256(pointer.compiled?.sha256)) {
    return 'invalid compiled archive receipt metadata'
  }
  const compiledPath = await ownedPath(zoneRoot, receiptDir, pointer.compiled.destination).catch(() => null)
  if (!compiledPath) return 'compiled archive missing or outside receipt root'
  const compiledDigest = await hashFile(compiledPath, cache).catch(() => null)
  if (!compiledDigest || compiledDigest.sha256 !== pointer.compiled.sha256) return 'compiled archive hash mismatch'
  const compileLoaded = await readOwnedJson(zoneRoot, receiptDir, join(receiptDir, 'compile.json')).catch(() => null)
  if (!compileLoaded) return 'compile.json missing or corrupt'
  const {bytes: compileBytes, json: compile} = compileLoaded
  if (compile.destination !== pointer.compiled.destination || compile.sha256 !== pointer.compiled.sha256) {
    return 'compile.json disagrees with pointer compiled archive'
  }
  const plan = compile.plan
  if (!isPlainObject(plan) || plan.candidateSha256 !== compile.sha256 || !isSha256(plan.manifestSha256) || !isSha256(plan.planSha256)) {
    return 'compile.json plan evidence is incomplete or mismatched'
  }
  if (Object.entries(COMPILE_LIMITS).some(([key, value]) => plan.limits?.[key] !== value)) {
    return 'compile.json limits differ from tools/core/limits.mjs'
  }
  const srcRoot = sourceRoot(zoneRoot, entry.id), expectedManifest = join(srcRoot, 'scratch-workspace.json')
  if (typeof pointer.sourceManifest !== 'string' || resolve(zoneRoot, pointer.sourceManifest) !== expectedManifest) {
    return 'sourceManifest is not canonical generated/' + entry.id + '/scratch-workspace.json'
  }
  const manifestLoaded = await readOwnedJson(zoneRoot, srcRoot, expectedManifest).catch(() => null)
  if (!manifestLoaded) return 'generated manifest missing or corrupt'
  const {bytes: manifestBytes, json: manifest} = manifestLoaded
  if (deps.canonicalManifestSha256(manifest) !== plan.manifestSha256) return 'generated manifest changed after compilation'
  if (manifest.schemaVersion !== 2 || manifest.baseline?.kind !== 'selectedProject' || manifest.baseline?.path !== 'baseline.sb3' ||
      !isSha256(manifest.baseline?.expectedArtifactSha256) || manifest.scenarios?.length !== 0 || manifest.assertions?.length !== 0 ||
      !isDeepStrictEqual(manifest.runtimeTargets, [entry.view.runtimeTarget])) {
    return 'generated manifest schema or target is invalid'
  }
  if (plan.baselineArtifactSha256 !== undefined && plan.baselineArtifactSha256 !== manifest.baseline.expectedArtifactSha256) {
    return 'compile plan baseline hash differs from generated manifest'
  }
  const requiredPaths = requiredManifestSourcePaths(manifest)
  if (!requiredPaths) return 'generated manifest targets are malformed'
  const generatedProblem = await verifySourceEntries(srcRoot, plan.sourceFiles, cache, 'generated source', requiredPaths)
  if (generatedProblem) return generatedProblem
  const baselineEntry = plan.sourceFiles.find((file: Json) => file.path === 'baseline.sb3')
  if (baselineEntry?.sha256 !== manifest.baseline.expectedArtifactSha256) return 'baseline.sb3 hash disagrees with generated manifest'
  const map = await readOwnedJson(zoneRoot, receiptDir, join(receiptDir, 'source-map.json')).catch(() => null)
  if (!map || !Array.isArray(map.json.entries)) return 'source-map.json missing or corrupt'
  const roots = new Set<string>()
  for (const [index, target] of manifest.targets.entries()) {
    for (const kind of ['script', 'procedure']) {
      for (const item of target[kind+'s']) roots.add(JSON.stringify([index,kind,item.id]))
    }
  }
  const blocks = new Set<string>()
  for (const row of map.json.entries) {
    if (!isPlainObject(row) || typeof row.blockId !== 'string' || !row.blockId ||
        !roots.delete(JSON.stringify([row.targetIndex,row.ownerKind,row.logicalId]))) return 'incorrect source map entry'
    const id = row.targetIndex + '/' + row.blockId
    if (blocks.has(id)) return 'duplicate source map block'
    blocks.add(id)
  }
  if (roots.size) return 'source map missing generated scripts or procedures'
  const sourceMap = map.json
  if (sourceMap.schemaVersion !== 1 || sourceMap.kind !== 'scratch-workspace-source-map' ||
      sourceMap.planSha256 !== plan.planSha256 || sourceMap.candidateSha256 !== plan.candidateSha256 ||
      sourceMap.finalSha256 !== pointer.sha256 || sourceMap.entries.length !== plan.costs?.scriptRoots) {
    return 'source-map.json disagrees with compile plan or final archive'
  }
  return {compiledDigest, compileBytes, compile, manifestBytes}
}

async function verifySettingsAndReceipts(
  info: ZoneManifestInfo,
  entry: ManifestArchive,
  pointer: Json,
  receiptDir: string,
  compiledDigest: FileDigest,
  compile: Json,
  deps: InspectDeps,
  cache: HashCache,
  requireZoneAudio = false,
): Promise<{settingsBytes: Buffer; audioBytes: Buffer; audioJson: Json} | string> {
  const {zoneRoot} = info
  const settingsLoaded = await readOwnedJson(zoneRoot, receiptDir, join(receiptDir, 'settings.json')).catch(() => null)
  if (!settingsLoaded) return 'settings.json missing or corrupt'
  const {bytes: settingsBytes, json: settings} = settingsLoaded
  if (!isDeepStrictEqual(settings.settings, entry.view.settings) ||
      settings.inputSha256 !== pointer.compiled.sha256 || settings.inputByteLength !== compiledDigest.byteLength) {
    return 'settings.json disagrees with compiled archive or profile settings'
  }
  const compact = Boolean((TIERS as Record<string, Json>)[entry.tier].hostLimits.projectJsonSentBytes)
  if (compact) {
    const compactionLoaded = await readOwnedJson(zoneRoot, receiptDir, join(receiptDir, 'compaction.json')).catch(() => null)
    if (!compactionLoaded || compactionLoaded.json.inputSha256 !== settings.outputSha256 || compactionLoaded.json.outputSha256 !== pointer.sha256) {
      return 'compaction.json missing or mismatched'
    }
    const uploadLoaded = await readOwnedJson(zoneRoot, receiptDir, join(receiptDir, 'upload.json')).catch(() => null)
    const limits = (TIERS as Record<string, Json>)[entry.tier].hostLimits
    if (!uploadLoaded || !isDeepStrictEqual(uploadLoaded.json, pointer.upload) ||
        !Number.isSafeInteger(pointer.upload.projectJsonBytesSent) || pointer.upload.projectJsonBytesSent <= 0 ||
        !Number.isSafeInteger(pointer.upload.largestAsset?.bytes) || pointer.upload.largestAsset.bytes <= 0 ||
        pointer.upload.largestAsset.bytes > limits.assetBytes) return 'upload.json missing, corrupt or over budget'
  } else if (settings.outputSha256 !== pointer.sha256 || settings.outputByteLength !== pointer.byteLength) {
    return 'settings.json disagrees with final archive'
  }
  const recordedSettingsPaths = Array.isArray(settings.sourceFiles) ? settings.sourceFiles.map((f: Json) => f?.path).sort() : null
  if (!isDeepStrictEqual(recordedSettingsPaths, [...deps.settingsSourcePaths].sort())) {
    return 'settings.json source closure is incomplete'
  }
  const settingsSourceProblem = await verifySourceEntries(deps.root, settings.sourceFiles, cache, 'settings source')
  if (settingsSourceProblem) return settingsSourceProblem

  let audioBytes: Buffer | null = null
  let audioJson: Json | null = null
  for (const companion of ['media-imports.json', 'objects.json', 'audio.json', 'owners.json']) {
    const loaded = await readOwnedJson(zoneRoot, receiptDir, join(receiptDir, companion)).catch(() => null)
    if (!loaded || !Object.keys(loaded.json).length) return companion + ' missing or corrupt'
    if (companion === 'media-imports.json' && (loaded.json.tier !== entry.tier ||
        !Array.isArray(loaded.json.imports) || !Array.isArray(loaded.json.preserved) ||
        loaded.json.textureBytes !== pointer.textureBytes ||
        loaded.json.decodedImportedFrameBytes !== pointer.decodedImportedFrameBytes)) return 'media receipt mismatch'
    if (companion === 'audio.json') {
      const expectedZones = requireZoneAudio && info.isMulti ? info.manifest.zones.map((z: Json) => z.id) : null
      const audioProblems = audioReceiptMissingMusic(loaded.json, {expectedZones})
      if (audioProblems.length) return audioProblems[0]
      audioBytes = loaded.bytes
      audioJson = loaded.json
    }
  }
  return {settingsBytes, audioBytes: audioBytes!, audioJson: audioJson!}
}

async function verifyMultiReceipts(
  info: ZoneManifestInfo,
  id: string,
  pointer: Json,
  receiptDir: string,
): Promise<string | null> {
  if (!info.isMulti) {
    if (pointer.zones !== undefined || pointer.zonesReceiptSha256 !== undefined) return 'non-multi pointer carries zones metadata'
    return null
  }
  const multiProblems = campaignMultiProblems({
    zoneId: info.manifest.id,
    zoneIds: info.manifest.zones.map((entry: Json) => entry.id),
    archiveIds: info.entries.map(entry => entry.id),
    zoneOrder: CAMPAIGN_ZONE_IDS,
    skZones: SK_ZONE_IDS,
    requireFullSk: false,
  })
  if (multiProblems.length) return multiProblems[0]
  if (!Array.isArray(pointer.zones) || !pointer.zones.length || !isSha256(pointer.zonesReceiptSha256)) {
    return 'multi pointer lacks zones or zonesReceiptSha256'
  }
  if (pointer.zones.some((entry: Json) => entry?.source !== undefined)) return 'replicated build pointer cannot be reused'
  const zonesBytes = await readOwnedBytes(info.zoneRoot, receiptDir, join(receiptDir, 'zones.json')).catch(() => null)
  if (!zonesBytes) return 'zones.json missing or outside receipt root'
  const bound = bindZonesReceipt(zonesBytes, {
    zone: info.manifest.id,
    archiveId: id,
    profile: pointer.profile,
    acts: pointer.acts,
    tier: pointer.tier,
    finalSha256: pointer.sha256,
    expectedZones: info.manifest.zones.map((entry: Json) => entry.id),
    pointerZones: pointer.zones,
    pointerZonesReceiptSha256: pointer.zonesReceiptSha256,
    requirePointer: true,
  })
  if (bound.problems.length) return bound.problems[0]
  for (const heldEntry of bound.zones as Json[]) {
    const compareBytes = await readOwnedBytes(info.zoneRoot, receiptDir, join(receiptDir, heldEntry.compare)).catch(() => null)
    if (!compareBytes) return heldEntry.compare + ' missing or outside receipt root'
    const checked = bindCompareMap(heldEntry, compareBytes, bound.receipt)
    if (checked.problems.length) return checked.problems[0]
  }
  return null
}

async function inspectProfile(
  zone: string,
  info: ZoneManifestInfo,
  entry: ManifestArchive,
  expectedRunId: string | null,
  liveToolkit: Json,
  deps: InspectDeps,
  cache: HashCache,
  opts: {released?: boolean; liveToolchain?: Json; requireZoneAudio?: boolean} = {},
): Promise<ProfileCheck> {
  const fail = (reason: string): ProfileCheck => ({ok: false, id: entry.id, reason})
  const evidenceDir = join(info.zoneRoot, 'evidence')
  const pointerLoaded = await readOwnedJson(info.zoneRoot, evidenceDir, join(evidenceDir, pointerName(entry.id))).catch(() => null)
  if (!pointerLoaded) return fail('build pointer missing or corrupt')
  const {bytes: pointerBytes, json: pointer} = pointerLoaded
  if (pointer.schemaVersion !== POINTER_SCHEMA) return fail('pointer schema mismatch')
  if (!isSha256(pointer.sha256) || !Number.isSafeInteger(pointer.byteLength) || pointer.byteLength <= 0) {
    return fail('pointer lacks valid final digest or byteLength')
  }
  if (expectedRunId !== null && pointer.buildRunId !== expectedRunId) return fail('pointer buildRunId is stale')
  const {sourceFiles, toolkit, toolchain} = pointer
  if (!isPlainObject(toolchain) || sha(JSON.stringify({sourceFiles, toolkit, toolchain})) !== pointer.buildRunId) {
    return fail('pointer inputs do not reproduce the recorded build identity')
  }
  if (opts.liveToolchain !== undefined) {
    const tcDiff = toolkitChanges(toolchain, opts.liveToolchain)
    if (tcDiff.length) return fail('pointer toolchain differs from live toolchain (' + tcDiff.join(', ') + ')')
  }
  if (opts.released && Array.isArray(pointer.unreleasedInputs) && pointer.unreleasedInputs.length > 0) {
    return fail('pointer records unreleased inputs: ' + pointer.unreleasedInputs.slice(0, 5).join(', '))
  }
  if (pointer.zones !== undefined && !Array.isArray(pointer.zones)) return fail('invalid zone list')
  if (pointer.profile !== entry.view.name || !isDeepStrictEqual(pointer.acts, entry.acts) || pointer.tier !== entry.tier) {
    return fail('pointer profile, acts or tier disagrees with manifest')
  }
  if (!isDeepStrictEqual(pointer.settings, entry.view.settings)) return fail('pointer settings differ from profile')
  if (!isPlainObject(pointer.toolkit) || toolkitChanges(pointer.toolkit, liveToolkit).length > 0) {
    return fail('pointer toolkit differs from live toolkit')
  }
  if (pointer.zones?.some((item: Json) => item?.source !== undefined)) return fail('replicated build pointer')
  const archivePath = await ownedPath(info.zoneRoot, join(info.zoneRoot, 'builds'), pointer.destination).catch(() => null)
  if (!archivePath || basename(archivePath) !== zone + '-' + entry.id + '-' + pointer.sha256.slice(0, 12) + '.sb3') {
    return fail('missing or noncanonical final archive')
  }
  const finalDigest = await hashFile(archivePath, cache).catch(() => null)
  if (!finalDigest || finalDigest.sha256 !== pointer.sha256 || finalDigest.byteLength !== pointer.byteLength) {
    return fail('final archive bytes differ from pointer')
  }
  const requiredInputs = ['zones/' + zone + '/manifest.json', ...(info.isMulti ? info.manifest.zones.map((z: Json) => 'zones/' + z.id + '/manifest.json') : [])]
  const sourceProblem = await verifySourceEntries(deps.root, pointer.sourceFiles, cache, 'build input', requiredInputs)
  if (sourceProblem) return fail(sourceProblem)
  const expectedReceiptDir = receiptRoot(info.zoneRoot, pointer.sha256.slice(0, 12))
  if (pointer.receiptRoot !== expectedReceiptDir) return fail('receiptRoot is not canonical')
  const compileResult = await verifyCompileAndManifest(info.zoneRoot, entry, pointer, expectedReceiptDir, deps, cache)
  if (typeof compileResult === 'string') return fail(compileResult)
  const requireZoneAudio = Boolean(opts.requireZoneAudio || opts.released ||
    (info.isMulti && info.manifest.zones.some((z: Json) => SK_ZONE_IDS.includes(z.id))))
  const settingsResult = await verifySettingsAndReceipts(
    info, entry, pointer, expectedReceiptDir, compileResult.compiledDigest, compileResult.compile, deps, cache, requireZoneAudio,
  )
  if (typeof settingsResult === 'string') return fail(settingsResult)
  const multiProblem = await verifyMultiReceipts(info, entry.id, pointer, expectedReceiptDir)
  if (multiProblem) return fail(multiProblem)
  return {
    ok: true,
    id: entry.id,
    pointer,
    pointerSha256: sha(pointerBytes),
    archivePath,
    compiledSha256: compileResult.compiledDigest.sha256,
    compileBytes: compileResult.compileBytes,
    settingsBytes: settingsResult.settingsBytes,
    manifestBytes: compileResult.manifestBytes,
    audioBytes: settingsResult.audioBytes,
    audioJson: settingsResult.audioJson,
  }
}

async function verifyRetainedRunArtifacts(
  zoneRoot: string,
  runRoot: string,
  latest: Json,
  allIds: ReadonlyArray<string>,
  tw: Extract<ProfileCheck, {ok: true}>,
): Promise<string | null> {
  const twPointer = tw.pointer
  if (latest.sourceFrozen !== true) return 'certification did not freeze its source closure'
  if (latest.admission?.passed !== true || latest.admission?.sha256 !== twPointer.sha256 || typeof latest.admission?.path !== 'string') {
    return 'certification admission record missing or mismatched'
  }
  const admission = await readOwnedJson(zoneRoot, runRoot, latest.admission.path).catch(() => null)
  if (!admission || admission.json.sha256 !== twPointer.sha256) return 'retained admission.json missing or mismatched'
  if (latest.roundtrip?.passed !== true || latest.roundtrip?.contentExact !== true || typeof latest.roundtrip?.path !== 'string') {
    return 'certification roundtrip record missing or mismatched'
  }
  const roundtrip = await readOwnedJson(zoneRoot, runRoot, latest.roundtrip.path).catch(() => null)
  if (!roundtrip || roundtrip.json.inputArchiveSha256 !== twPointer.sha256 || roundtrip.json.lossless !== true || roundtrip.json.contentExact !== true) {
    return 'retained roundtrip.json missing or mismatched'
  }
  const originBuild = await readOwnedJson(zoneRoot, runRoot, join(runRoot, 'origin-build.json')).catch(() => null)
  if (!originBuild || !isDeepStrictEqual(originBuild.json, twPointer)) {
    return 'retained origin-build.json missing or mismatched'
  }
  const originCompile = await readOwnedJson(zoneRoot, runRoot, join(runRoot, 'origin-compile.json')).catch(() => null)
  if (!originCompile || !isDeepStrictEqual(originCompile.json, JSON.parse(tw.compileBytes.toString()))) {
    return 'retained origin-compile.json missing or mismatched'
  }
  const originSettings = await readOwnedJson(zoneRoot, runRoot, join(runRoot, 'origin-settings.json')).catch(() => null)
  if (!originSettings || !isDeepStrictEqual(originSettings.json, JSON.parse(tw.settingsBytes.toString()))) {
    return 'retained origin-settings.json missing or mismatched'
  }
  const frozen = new Map<string, FileDigest>()
  for (const [subdir, entries] of [
    ['maintained-source', twPointer.sourceFiles],
    ['typed-source', originCompile.json.plan.sourceFiles],
    ['settings-source', originSettings.json.sourceFiles],
  ] as const) {
    const base = await ownedPath(zoneRoot, runRoot, join(runRoot, subdir)).catch(() => null)
    if (!base) return 'missing retained ' + subdir
    const problem = await verifySourceEntries(base, entries, frozen, subdir)
    if (problem) return problem
  }
  const replay = await readOwnedJson(zoneRoot, runRoot, join(runRoot, 'settings-replay.json')).catch(() => null)
  if (!replay || replay.json.matched !== true || replay.json.outputSha256 !== twPointer.sha256) {
    return 'retained settings-replay.json missing or mismatched'
  }
  const frozenManifest = await readOwnedBytes(zoneRoot, runRoot, join(runRoot, 'typed-source', 'scratch-workspace.json')).catch(() => null)
  if (!frozenManifest || sha(frozenManifest) !== latest.hashes?.typedManifest) {
    return 'retained typed-source/scratch-workspace.json missing or mismatched'
  }
  for (const id of allIds) {
    const saved = await readOwnedJson(zoneRoot, runRoot, join(runRoot, 'final-' + id + '.json')).catch(() => null)
    if (!saved || saved.json.status !== 'verified' || !isDeepStrictEqual(saved.json, latest.profileVerification?.[id])) {
      return 'retained final-' + id + '.json missing or differs from certification receipt'
    }
  }
  return null
}

type CertClosureOptions = {
  expectedRunId?: string | null
  liveToolkit?: Json
  liveToolchain?: Json
  liveAssetManifest?: Json
  released?: boolean
  env?: NodeJS.ProcessEnv
  validatedProfiles?: Map<string, Extract<ProfileCheck, {ok: true}>>
  cache?: HashCache
  deps?: Partial<InspectDeps>
}

/**
 * Validate a zone's certification receipt closure, structural export digest, retained artifacts & continuation state.
 *
 * Returns null only when the receipt fully covers every manifest profile under the live policy, toolkit, toolchain and
 * private asset manifest; throws on receipt ownership escapes or byte mismatch against the retained receipt copy.
 */
export async function certificationClosureProblem(
  zone: string,
  latest: Json | null | undefined,
  bytes: Buffer | null | undefined,
  options: CertClosureOptions = {},
): Promise<string | null> {
  if (!isPlainObject(latest) || !bytes) return 'no certification receipt'
  if (latest.status !== 'structurally-certified') return 'latest certification ' + String(latest.status)
  if (latest.schemaVersion !== 2) return 'certification schema ' + String(latest.schemaVersion) + ', not 2'
  const deps = await defaultInspectDeps(options.deps)
  const info = await readZoneManifest(deps.root, zone)
  const policy = await deps.certificationPolicyHash()
  if (latest.policySha256 !== policy) return 'certification policy has changed'
  // * check receipt ownership & retained receipt byte equality before reading anything inside runRoot
  await deps.checkCertificationReceipt(info.zoneRoot, latest, bytes)
  const liveToolkit = options.liveToolkit ?? await deps.readToolkitIdentity()
  const changes = toolkitChanges(latest.toolkitIdentity, liveToolkit)
  if (changes.length) return 'certified under another toolkit (' + changes.join(', ') + ')'
  const liveToolchain = options.liveToolchain ?? (
    deps.readToolchain && (latest.toolchain !== undefined || options.released)
      ? await deps.readToolchain(zone, info.manifest)
      : undefined
  )
  if (liveToolchain !== undefined && (latest.toolchain !== undefined || options.released)) {
    const tcChanges = toolkitChanges(latest.toolchain, liveToolchain)
    if (tcChanges.length) return 'certified under another toolchain (' + tcChanges.join(', ') + ')'
  }
  if (typeof latest.buildRunId !== 'string' || !latest.buildRunId) return 'certification lacks buildRunId'
  if (options.expectedRunId && latest.buildRunId !== options.expectedRunId) {
    return 'certified run ' + cut(latest.buildRunId) + ', expected run ' + cut(options.expectedRunId)
  }
  const allIds = info.entries.map(entry => entry.id)
  const expectedNames = allIds.map(pointerName).sort()
  const evidenceEntries = await readdir(join(info.zoneRoot, 'evidence')).catch(() => null)
  const actualNames = evidenceEntries?.filter(name => pointerId(name) !== null).sort() ?? []
  if (!isDeepStrictEqual(actualNames, expectedNames)) return 'zone build pointers differ from manifest'
  const continuation = requiresContinuation(zone)
  if (continuation && latest.continuation !== 'verified') return 'certification requires verified continuation for ' + zone

  const cache = options.cache ?? new Map<string, FileDigest>()
  const profiles = new Map(options.validatedProfiles)
  for (const entry of info.entries) {
    if (profiles.has(entry.id)) continue
    const checked = await inspectProfile(zone, info, entry, latest.buildRunId, liveToolkit, deps, cache, {
      released: options.released,
      liveToolchain,
    })
    if (!checked.ok) return 'profile ' + entry.id + ' invalid: ' + checked.reason
    profiles.set(entry.id, checked)
  }
  const tw = profiles.get('turbowarp')
  if (!tw) return 'zone manifest has no turbowarp profile'
  const hfr = profiles.get('turbowarp-hfr')
  if (hfr && hfr.pointer.sha256 === tw.pointer.sha256) {
    return 'turbowarp and turbowarp-hfr archives must not share identical bytes'
  }
  const hasUnreleased = [...profiles.values()].some(
    profile => Array.isArray(profile.pointer.unreleasedInputs) && profile.pointer.unreleasedInputs.length > 0,
  )
  if (options.released && hasUnreleased) return 'certified build uses unreleased inputs'
  const liveAssetManifest = options.liveAssetManifest ?? (
    deps.readAssetManifest && (latest.assetManifest !== undefined || options.released)
      ? await deps.readAssetManifest(deps.root, {env: options.env})
      : undefined
  )
  const expectedAssetManifest = liveAssetManifest !== undefined
    ? (hasUnreleased ? {...liveAssetManifest, released: false, unreleasedInputs: true} : liveAssetManifest)
    : undefined
  if (options.released && (!latest.assetManifest || latest.assetManifest.mode !== 'pinned' || latest.assetManifest.released !== true)) {
    return 'certification is not bound to a pinned private asset release'
  }
  if (expectedAssetManifest !== undefined && (latest.assetManifest !== undefined || options.released) &&
      !isDeepStrictEqual(latest.assetManifest, expectedAssetManifest)) {
    return 'certified under another private asset manifest'
  }
  for (const [id, profile] of profiles) {
    if (profile.pointer.buildRunId !== latest.buildRunId) {
      return 'profile ' + id + ' buildRunId differs from certification receipt'
    }
    const record = latest.profileVerification?.[id]
    if (latest.toolchain !== undefined && !isDeepStrictEqual(profile.pointer.toolchain, latest.toolchain)) {
      return 'profile ' + id + ' toolchain differs from certification receipt'
    }
    if (record?.audioReceiptSha256 !== undefined && record.audioReceiptSha256 !== sha(profile.audioBytes)) {
      return 'profile ' + id + ' audio.json digest differs from certification receipt'
    }
  }
  const hashes = latest.hashes
  if (!isPlainObject(hashes) || hashes.finalArchive !== tw.pointer.sha256 || hashes.compiled !== tw.compiledSha256 ||
      hashes.compileReceipt !== sha(tw.compileBytes) || hashes.settingsReceipt !== sha(tw.settingsBytes) ||
      hashes.typedManifest !== sha(tw.manifestBytes)) {
    return 'certification receipt hashes disagree with current build receipts'
  }
  const exportPath = await ownedPath(info.zoneRoot, join(info.zoneRoot, 'builds'), latest.destination).catch(() => null)
  if (!exportPath) return 'structural export missing or outside builds/'
  const exportDigest = await hashFile(exportPath, cache).catch(() => null)
  if (!exportDigest || exportDigest.sha256 !== tw.pointer.sha256 || exportDigest.byteLength !== tw.pointer.byteLength) {
    return 'structural export digest differs from certified archive'
  }
  const runRoot = await ownedPath(info.zoneRoot, join(info.zoneRoot, 'evidence'), latest.runRoot)
  const retainedProblem = await verifyRetainedRunArtifacts(info.zoneRoot, runRoot, latest, allIds, tw)
  if (retainedProblem) return retainedProblem
  const replayOpts = {
    continuation,
    ...(options.env !== undefined ? {env: options.env} : {}),
    ...(liveToolchain !== undefined && latest.toolchain !== undefined ? {toolchain: liveToolchain} : {}),
    ...(expectedAssetManifest !== undefined && latest.assetManifest !== undefined ? {assetManifest: expectedAssetManifest} : {}),
    ...(options.released ? {released: true} : {}),
  }
  if (!await deps.profileReplaysMatch(info.zoneRoot, expectedNames, latest, policy, replayOpts)) {
    return 'stale certification inputs'
  }
  return null
}

/**
 * Inspect a zone's requested archive ids against live inputs, receipts, manifests, compare maps & certification closure.
 *
 * Raw pin and input closure errors from zoneBuildRunId propagate rather than being swallowed into a rebuild.
 */
export async function inspectBuild(zone: string, ids?: string[], options: InspectOptions = {}): Promise<BuildInspection> {
  const deps = await defaultInspectDeps(options.deps)
  const info = await readZoneManifest(deps.root, zone)
  const requested = ids ?? info.entries.map(entry => entry.id)
  if (!Array.isArray(requested) || !requested.length) throw new Error('inspectBuild requires at least one archive id')
  const uniqueIds = [...new Set(requested)]
  for (const id of uniqueIds) {
    if (!info.byId.has(id)) throw new Error('Unknown archive ' + id + ' in zones/' + zone + '/manifest.json')
  }
  // * never swallow raw pin, layer rule or input closure failures
  const runId = options.released ? await deps.zoneBuildRunId(zone, {released: true}) : await deps.zoneBuildRunId(zone)
  const liveToolkit = await deps.readToolkitIdentity()
  const liveToolchain = deps.readToolchain ? await deps.readToolchain(zone, info.manifest) : undefined
  const cache: HashCache = new Map()
  const missing: string[] = []
  const validated = new Map<string, Extract<ProfileCheck, {ok: true}>>()
  for (const id of uniqueIds) {
    const checked = await inspectProfile(zone, info, info.byId.get(id)!, runId, liveToolkit, deps, cache, {
      released: options.released,
      liveToolchain,
    })
    if (checked.ok) validated.set(id, checked)
    else missing.push(id)
  }
  const kept = missing.length ? null : runId
  if (!kept) return {missing, kept: null, certified: false}

  const certPath = join(info.zoneRoot, 'evidence', 'latest-certification.json')
  const certLoaded = await readOwnedJson(info.zoneRoot, join(info.zoneRoot, 'evidence'), certPath).catch(() => null)
  if (!certLoaded) return {missing, kept, certified: false}
  const certProblem = await certificationClosureProblem(zone, certLoaded.json, certLoaded.bytes, {
    expectedRunId: runId,
    liveToolkit,
    liveToolchain,
    released: options.released,
    env: options.env,
    validatedProfiles: validated,
    cache,
    deps,
  }).catch(() => 'invalid certification')
  return {missing, kept, certified: certProblem === null}
}

/**
 * Verify that the combined 14-zone &K campaign release archives (turbowarp & turbowarp-hfr) are built, certified,
 * bound to live source inputs, tool versions & a pinned format-4 private asset release, with complete audio and no
 * single-zone or prototype substitutes.
 */
export async function verifyCampaignRelease(options: CampaignReleaseOptions = {}): Promise<CampaignReleaseReport> {
  const zone = options.zone ?? 'multi'
  const profiles = [...(options.profiles ?? CAMPAIGN_RELEASE_PROFILES)]
  const released = options.released ?? true
  const env = options.env ?? process.env
  const problems: CampaignReleaseProblem[] = []
  const addProblem = (step: string, file: string, reason: string) => { problems.push({step, file, reason}) }

  if (zone !== 'multi') {
    addProblem('scope', 'zones/' + zone + '/manifest.json', 'campaign release requires zones/multi, not single zone ' + zone)
  }
  const uniqueProfiles = [...new Set(profiles)]
  for (const required of CAMPAIGN_RELEASE_PROFILES) {
    if (!uniqueProfiles.includes(required)) {
      addProblem('scope', 'zones/' + zone + '/manifest.json', 'campaign release requires archive profile ' + required)
    }
  }
  for (const extra of uniqueProfiles) {
    if (!CAMPAIGN_RELEASE_PROFILES.includes(extra)) {
      addProblem('scope', 'zones/' + zone + '/manifest.json', 'campaign release accepts only turbowarp and turbowarp-hfr, not ' + extra)
    }
  }
  if (released) {
    if (env.MSIS3_LOCAL_EDITS === '1') {
      addProblem('environment', 'assets.lock.json', 'MSIS3_LOCAL_EDITS=1 is forbidden for campaign release')
    }
    if (env.MSIS3_SK_INCOMPLETE_AUDIO === '1') {
      addProblem('environment', 'engine/presentation/audio.py', 'MSIS3_SK_INCOMPLETE_AUDIO=1 is forbidden for campaign release')
    }
    if (env.MSIS3_ASSET_CANDIDATE) {
      addProblem('environment', String(env.MSIS3_ASSET_CANDIDATE), 'MSIS3_ASSET_CANDIDATE trial pack is forbidden for campaign release')
    }
  }

  const deps = await defaultInspectDeps(options.deps)
  const manifestFile = 'zones/' + zone + '/manifest.json'
  let info: ZoneManifestInfo | null = null
  try {
    info = await readZoneManifest(deps.root, zone)
  } catch (error) {
    addProblem('manifest', manifestFile, error instanceof Error ? error.message : String(error))
  }
  if (info) {
    if (!info.isMulti) {
      addProblem('manifest', manifestFile, manifestFile + ' is a single-zone manifest, not combined multi')
    }
    const multiProblems = campaignMultiProblems({
      zoneId: info.manifest.id,
      zoneIds: info.isMulti ? info.manifest.zones.map((entry: Json) => entry.id) : [],
      archiveIds: info.entries.map(entry => entry.id),
      zoneOrder: CAMPAIGN_ZONE_IDS,
      skZones: SK_ZONE_IDS,
      requireFullSk: true,
    })
    for (const reason of multiProblems) addProblem('manifest', manifestFile, reason)
  }

  let assetManifest: Json | null = null
  if (!deps.readAssetManifest) {
    addProblem('asset-manifest', 'assets.lock.json', 'private asset manifest reader is unavailable')
  } else {
    try {
      assetManifest = await deps.readAssetManifest(deps.root, {env})
      if (released) {
        if (assetManifest.mode !== 'pinned' || assetManifest.released !== true) {
          const file = assetManifest.mode === 'candidate' ? 'candidate.json' : 'assets.lock.json'
          addProblem('asset-manifest', file, 'campaign release requires a pinned private asset release, got mode ' + String(assetManifest.mode))
        }
        if (assetManifest.format !== 4) {
          addProblem('asset-manifest', 'assets.lock.json', 'campaign release requires format-4 &K private asset pack, got format ' + String(assetManifest.format) + ' (' + String(assetManifest.version) + ')')
        }
        if (!isSha256(assetManifest.manifestSha256)) {
          addProblem('asset-manifest', 'assets.lock.json', 'pinned private asset manifest digest is missing or invalid')
        }
      }
    } catch (error) {
      addProblem('asset-manifest', 'assets.lock.json', error instanceof Error ? error.message : String(error))
    }
  }

  let liveToolkit: Json | null = null
  try { liveToolkit = await deps.readToolkitIdentity() }
  catch (error) { addProblem('toolkit', 'tools/core/toolkit-pin.json', error instanceof Error ? error.message : String(error)) }

  let liveToolchain: Json | null = null
  if (info) {
    if (!deps.readToolchain) {
      addProblem('toolchain', 'tools/build/build-inputs.mjs', 'live toolchain reader is unavailable')
    } else {
      try { liveToolchain = await deps.readToolchain(zone, info.manifest) }
      catch (error) { addProblem('toolchain', 'tools/build/build-inputs.mjs', error instanceof Error ? error.message : String(error)) }
    }
  }

  let buildRunId: string | null = null
  if (info) {
    try { buildRunId = await deps.zoneBuildRunId(zone, {released}) }
    catch (error) { addProblem('build-inputs', manifestFile, error instanceof Error ? error.message : String(error)) }
  }

  const archives: Record<string, {path: string; sha256: string; byteLength: number; pointerSha256: string}> = {}
  const validated = new Map<string, Extract<ProfileCheck, {ok: true}>>()
  const cache: HashCache = new Map()
  if (info && liveToolkit) {
    const pointerShas: Record<string, string> = {}
    for (const id of CAMPAIGN_RELEASE_PROFILES) {
      const ptrPath = join(info.zoneRoot, 'evidence', pointerName(id))
      const loaded = await readOwnedJson(info.zoneRoot, join(info.zoneRoot, 'evidence'), ptrPath).catch(() => null)
      if (loaded && isSha256(loaded.json.sha256)) pointerShas[id] = loaded.json.sha256
    }
    if (pointerShas.turbowarp && pointerShas['turbowarp-hfr'] && pointerShas.turbowarp === pointerShas['turbowarp-hfr']) {
      addProblem('profiles', 'zones/' + zone + '/evidence/' + pointerName('turbowarp-hfr'), 'turbowarp and turbowarp-hfr must not share identical archive bytes')
    }
    for (const id of CAMPAIGN_RELEASE_PROFILES) {
      const entry = info.byId.get(id)
      const ptrFile = 'zones/' + zone + '/evidence/' + pointerName(id)
      if (!entry) {
        addProblem('profile:' + id, manifestFile, 'missing archive entry ' + id)
        continue
      }
      const checked = await inspectProfile(zone, info, entry, buildRunId, liveToolkit, deps, cache, {
        released,
        liveToolchain: liveToolchain ?? undefined,
        requireZoneAudio: true,
      })
      if (!checked.ok) {
        addProblem('profile:' + id, ptrFile, checked.reason)
      } else {
        validated.set(id, checked)
        archives[id] = {
          path: checked.archivePath,
          sha256: checked.pointer.sha256,
          byteLength: checked.pointer.byteLength,
          pointerSha256: checked.pointerSha256,
        }
      }
    }
  }

  let certification: {receipt: string; receiptSha256: string; runRoot: string} | null = null
  if (info && liveToolkit) {
    const certRel = 'zones/' + zone + '/evidence/latest-certification.json'
    const certLoaded = await readOwnedJson(info.zoneRoot, join(info.zoneRoot, 'evidence'), join(info.zoneRoot, 'evidence', 'latest-certification.json')).catch(() => null)
    if (!certLoaded) {
      addProblem('certification', certRel, 'missing or unreadable latest-certification.json')
    } else {
      const closureProblem = await certificationClosureProblem(zone, certLoaded.json, certLoaded.bytes, {
        expectedRunId: buildRunId,
        liveToolkit,
        liveToolchain: liveToolchain ?? undefined,
        liveAssetManifest: assetManifest ?? undefined,
        released,
        env,
        validatedProfiles: validated,
        cache,
        deps,
      }).catch(error => error instanceof Error ? error.message : String(error))
      if (closureProblem) {
        addProblem('certification', certRel, closureProblem)
      } else {
        for (const id of CAMPAIGN_RELEASE_PROFILES) {
          const profile = validated.get(id)
          const record = certLoaded.json.profileVerification?.[id]
          if (profile && record?.audioReceiptSha256 !== sha(profile.audioBytes)) {
            addProblem('certification', certRel, 'profile ' + id + ' lacks bound audio.json digest in certification receipt')
          }
        }
        if (liveToolchain && !isDeepStrictEqual(certLoaded.json.toolchain, liveToolchain)) {
          addProblem('certification', certRel, 'certification receipt lacks matching toolchain record')
        }
        if (!problems.some(p => p.step === 'certification')) {
          certification = {
            receipt: join(certLoaded.json.runRoot, 'receipt.json'),
            receiptSha256: sha(certLoaded.bytes),
            runRoot: certLoaded.json.runRoot,
          }
        }
      }
    }
  }

  return {
    ok: problems.length === 0,
    zone,
    profiles: uniqueProfiles,
    released,
    buildRunId,
    assetManifest,
    toolchain: liveToolchain,
    toolkit: liveToolkit,
    archives,
    certification,
    problems,
  }
}

export async function assertCampaignRelease(options: CampaignReleaseOptions = {}): Promise<CampaignReleaseReport> {
  const report = await verifyCampaignRelease(options)
  if (!report.ok) {
    throw new Error('Campaign release check failed:\n' + report.problems.map(p => '  [' + p.step + '] ' + p.file + ': ' + p.reason).join('\n'))
  }
  return report
}

// enforce all-project freeze coverage (every standalone zone & multi-zone project, no duplicates or omissions)
export function assertFullFreezeZones(zones: ReadonlyArray<string>, requiredZones: ReadonlyArray<string>): string[] {
  const required = [...new Set(requiredZones)].sort()
  if (!required.length) throw new Error('No zones found to freeze')
  const seen = new Set<string>()
  for (const zone of zones) {
    if (!required.includes(zone)) throw new Error('Unknown freeze zone: ' + zone)
    if (seen.has(zone)) throw new Error('Duplicate freeze zone: ' + zone)
    seen.add(zone)
  }
  const missing = required.filter(zone => !seen.has(zone))
  if (missing.length) {
    throw new Error('Freeze requires all project zones including multi (' + required.join(', ') + '); missing: ' + missing.join(', '))
  }
  return required
}

type OwnedFile = {
  path: string
  dev: bigint
  ino: bigint
  size: bigint
  mtimeNs: bigint
  sha256: string
}

type OwnedDir = {
  path: string
  dev: bigint
  ino: bigint
}

type VerifiedArchiveMeta = {
  ctimeNs: bigint
  nlink: bigint
}

type RemoveFileResult =
  | {status: 'removed' | 'missing' | 'foreign'}
  | {status: 'error'; error: unknown}

type FreezeLedger = {
  freezeDir: string
  ownedFreezeDir: OwnedDir
  committed: boolean
  lock: OwnedFile | null
  tempLogsDir: OwnedDir | null
  tempFiles: Map<string, OwnedFile>
  stagingDir: OwnedDir | null
  stagingFiles: Map<string, OwnedFile>
  archivesDir: OwnedDir | null
  publishedArchives: Map<string, OwnedFile>
  workingInputs: OwnedFile | null
  shas: OwnedFile | null
}

type DeadlineCheck = (phase: string) => void

type FreezeCommitParams = {
  dir: string
  expectedFiles: Map<string, string>
  stagedMeta: Map<string, VerifiedArchiveMeta>
  workingInputs: Json
  shas: string[]
  ledger: FreezeLedger
  checkDeadline: DeadlineCheck
  recheckEvidence: () => Promise<() => void>
}

const EMPTY_SHA256 = sha(Buffer.alloc(0))

function createFreezeLedger(ownedFreezeDir: OwnedDir): FreezeLedger {
  return {
    freezeDir: ownedFreezeDir.path,
    ownedFreezeDir,
    committed: false,
    lock: null,
    tempLogsDir: null,
    tempFiles: new Map(),
    stagingDir: null,
    stagingFiles: new Map(),
    archivesDir: null,
    publishedArchives: new Map(),
    workingInputs: null,
    shas: null,
  }
}

function safeLstatSync(path: string): BigIntStats | null {
  try {
    return lstatSync(path, {bigint: true, throwIfNoEntry: false}) ?? null
  } catch (error: any) {
    if (error?.code === 'ENOENT' || error?.code === 'ENOTDIR') return null
    throw error
  }
}

function entryExistsSync(path: string): boolean {
  return safeLstatSync(path) !== null
}

function createOwnedDirSync(path: string, parentDir?: OwnedDir): OwnedDir {
  if (parentDir && !matchesOwnedDirSync(parentDir)) {
    throw new Error('Parent directory changed before creating ' + path)
  }
  mkdirSync(path, {recursive: false})
  if (parentDir && !matchesOwnedDirSync(parentDir)) {
    throw new Error('Parent directory changed while creating ' + path)
  }
  const st = lstatSync(path, {bigint: true})
  if (!st.isDirectory()) throw new Error('Created directory changed unexpectedly: ' + path)
  return {path, dev: st.dev, ino: st.ino}
}

function matchesOwnedDirSync(owned: OwnedDir): boolean {
  const st = safeLstatSync(owned.path)
  return Boolean(st && st.isDirectory() && st.dev === owned.dev && st.ino === owned.ino)
}

// stop at the recorded size so a growing file can't hold the loop. cleanup uses this, so it never checks the deadline
function hashFdSync(fd: number, size: bigint): string {
  const hash = createHash('sha256')
  const buf = Buffer.allocUnsafe(64 * 1024)
  let left = Number(size)
  while (left > 0) {
    const n = readSync(fd, buf, 0, Math.min(buf.length, left), null)
    if (n === 0) break
    hash.update(buf.subarray(0, n))
    left -= n
  }
  return hash.digest('hex')
}

function matchesOwnedFileStatSync(owned: OwnedFile, meta?: VerifiedArchiveMeta): boolean {
  const st = safeLstatSync(owned.path)
  if (!st || !st.isFile() || st.dev !== owned.dev || st.ino !== owned.ino ||
      st.size !== owned.size || st.mtimeNs !== owned.mtimeNs) {
    return false
  }
  if (meta && (st.ctimeNs !== meta.ctimeNs || st.nlink !== meta.nlink)) return false
  return true
}

function matchesOwnedFileSync(owned: OwnedFile): boolean {
  if (!matchesOwnedFileStatSync(owned)) return false
  const flags = fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0) | (fsConstants.O_NONBLOCK ?? 0)
  let fd: number | null = null
  try {
    fd = openSync(owned.path, flags)
    const fdStat = fstatSync(fd, {bigint: true})
    if (!fdStat.isFile() || fdStat.dev !== owned.dev || fdStat.ino !== owned.ino ||
        fdStat.size !== owned.size || fdStat.mtimeNs !== owned.mtimeNs) {
      return false
    }
    if (hashFdSync(fd, owned.size) !== owned.sha256) return false
    const afterStat = fstatSync(fd, {bigint: true})
    return afterStat.size === owned.size && afterStat.mtimeNs === owned.mtimeNs
  } catch {
    return false
  } finally {
    if (fd !== null) try { closeSync(fd) } catch {}
  }
}

function removeOwnedFileSync(owned: OwnedFile, parentDir?: OwnedDir): RemoveFileResult {
  if (parentDir && !matchesOwnedDirSync(parentDir)) return {status: 'foreign'}
  const st = safeLstatSync(owned.path)
  if (!st) return {status: 'missing'}
  if (!matchesOwnedFileSync(owned)) return {status: 'foreign'}
  if (parentDir && !matchesOwnedDirSync(parentDir)) return {status: 'foreign'}
  if (!matchesOwnedFileStatSync(owned)) return {status: 'foreign'}
  try {
    unlinkSync(owned.path)
    return {status: 'removed'}
  } catch (error: any) {
    if (error?.code === 'ENOENT') return {status: 'missing'}
    return {status: 'error', error}
  }
}

function removeOwnedEmptyDirSync(owned: OwnedDir, parentDir?: OwnedDir): boolean {
  if (parentDir && !matchesOwnedDirSync(parentDir)) return false
  if (!matchesOwnedDirSync(owned)) return false
  try {
    rmdirSync(owned.path)
    return true
  } catch {
    return false
  }
}

function removeOwnedDirTreeSync(ownedDir: OwnedDir, ownedFiles: Iterable<OwnedFile>, parentDir?: OwnedDir): boolean {
  if (parentDir && !matchesOwnedDirSync(parentDir)) return false
  if (!matchesOwnedDirSync(ownedDir)) return false
  for (const file of ownedFiles) {
    if ((parentDir && !matchesOwnedDirSync(parentDir)) || !matchesOwnedDirSync(ownedDir)) return false
    removeOwnedFileSync(file, ownedDir)
  }
  return removeOwnedEmptyDirSync(ownedDir, parentDir)
}

// revoke only uncommitted artifacts & temps owned by this run; foreign/modified files & log contents stay untouched
function cleanupLedgerSync(ledger: FreezeLedger, opts: {keepLock?: boolean} = {}): {shasRevokeError: unknown} {
  let shasRevokeError: unknown = null
  const parent = ledger.ownedFreezeDir
  if (!ledger.committed) {
    if (ledger.shas) {
      const res = removeOwnedFileSync(ledger.shas, parent)
      if (res.status === 'foreign') {
        shasRevokeError = new Error('file was replaced or modified after sealing')
      } else if (res.status === 'error') {
        shasRevokeError = res.error
      }
      ledger.shas = null
    }
    if (ledger.workingInputs) {
      removeOwnedFileSync(ledger.workingInputs, parent)
      ledger.workingInputs = null
    }
    if (ledger.archivesDir) {
      removeOwnedDirTreeSync(ledger.archivesDir, ledger.publishedArchives.values(), parent)
      ledger.publishedArchives.clear()
      ledger.archivesDir = null
    }
  }
  if (ledger.stagingDir) {
    removeOwnedDirTreeSync(ledger.stagingDir, ledger.stagingFiles.values(), parent)
    ledger.stagingFiles.clear()
    ledger.stagingDir = null
  }
  for (const [key, file] of [...ledger.tempFiles]) {
    removeOwnedFileSync(file, parent)
    ledger.tempFiles.delete(key)
  }
  if (ledger.tempLogsDir) {
    // never delete log directory contents; only remove our empty temp dir
    removeOwnedEmptyDirSync(ledger.tempLogsDir)
    ledger.tempLogsDir = null
  }
  if (!opts.keepLock && ledger.lock) {
    removeOwnedFileSync(ledger.lock, parent)
    ledger.lock = null
  }
  return {shasRevokeError}
}

function assertFreezeLockOwnedSync(ledger: FreezeLedger): void {
  if (!matchesOwnedDirSync(ledger.ownedFreezeDir)) {
    throw new Error('Freeze destination directory changed during freeze')
  }
  if (!ledger.lock || !matchesOwnedFileSync(ledger.lock)) {
    throw new Error('Freeze lock ownership lost; refusing to continue or seal')
  }
}

function ownedRootNames(ledger: FreezeLedger): Set<string> {
  const allowed = new Set<string>()
  const addIfDirect = (path: string) => {
    if (dirname(path) === ledger.freezeDir) allowed.add(basename(path))
  }
  if (ledger.lock) addIfDirect(ledger.lock.path)
  if (ledger.stagingDir) addIfDirect(ledger.stagingDir.path)
  for (const file of ledger.tempFiles.values()) addIfDirect(file.path)
  if (ledger.archivesDir) addIfDirect(ledger.archivesDir.path)
  if (ledger.workingInputs) addIfDirect(ledger.workingInputs.path)
  if (ledger.shas) addIfDirect(ledger.shas.path)
  return allowed
}

function assertFreezeRootUnoccupiedSync(dir: string, ledger: FreezeLedger): void {
  assertFreezeLockOwnedSync(ledger)
  const allowed = ownedRootNames(ledger)
  if (readdirSync(dir).some(name => !allowed.has(name))) {
    throw new Error('Freeze destination is occupied. Preserve it and select an empty directory.')
  }
  if (ledger.stagingDir && !matchesOwnedDirSync(ledger.stagingDir)) {
    throw new Error('Freeze staging directory changed unexpectedly')
  }
  if (ledger.archivesDir && !matchesOwnedDirSync(ledger.archivesDir)) {
    throw new Error('Freeze archives directory changed unexpectedly')
  }
  if (ledger.workingInputs && !matchesOwnedFileSync(ledger.workingInputs)) {
    throw new Error('Published working-inputs.json changed unexpectedly')
  }
  if (ledger.shas && !matchesOwnedFileSync(ledger.shas)) {
    throw new Error('Published shas.txt changed unexpectedly')
  }
  for (const tempFile of ledger.tempFiles.values()) {
    if (!matchesOwnedFileSync(tempFile)) {
      throw new Error('Freeze temporary file changed unexpectedly: ' + basename(tempFile.path))
    }
  }
}

function isProcessAlive(pid: number): boolean {
  if (!Number.isInteger(pid) || pid <= 0) return false
  try { process.kill(pid, 0); return true } catch (error: any) { return error?.code === 'EPERM' }
}

function writeFsyncedFileSync(
  path: string,
  content: string,
  opts: {parentDir?: OwnedDir; onCreated?: (owned: OwnedFile) => void; mode?: number} = {},
): OwnedFile {
  const {parentDir, onCreated, mode = 0o644} = opts
  const bytes = Buffer.from(content, 'utf8')
  if (parentDir && !matchesOwnedDirSync(parentDir)) {
    throw new Error('Parent directory changed before creating ' + path)
  }
  const openFlags = fsConstants.O_WRONLY | fsConstants.O_CREAT | fsConstants.O_EXCL | (fsConstants.O_NOFOLLOW ?? 0)
  const fd = openSync(path, openFlags, mode)
  try {
    if (parentDir && !matchesOwnedDirSync(parentDir)) {
      throw new Error('Parent directory changed while creating ' + path)
    }
    const initStat = fstatSync(fd, {bigint: true})
    if (!initStat.isFile() || initStat.size !== 0n) {
      throw new Error('Unexpected destination state while creating ' + path)
    }
    const owned: OwnedFile = {
      path,
      dev: initStat.dev,
      ino: initStat.ino,
      size: initStat.size,
      mtimeNs: initStat.mtimeNs,
      sha256: EMPTY_SHA256,
    }
    onCreated?.(owned)
    const hash = createHash('sha256')
    let offset = 0
    while (offset < bytes.length) {
      const written = writeSync(fd, bytes, offset, bytes.length - offset)
      if (written <= 0) throw new Error('Short write while creating ' + path)
      const chunk = offset === 0 && written === bytes.length ? bytes : bytes.subarray(offset, offset + written)
      hash.update(chunk)
      offset += written
      const st = fstatSync(fd, {bigint: true})
      if (st.size !== BigInt(offset)) throw new Error('File modified during write: ' + path)
      owned.size = st.size
      owned.mtimeNs = st.mtimeNs
      owned.sha256 = hash.copy().digest('hex')
    }
    fsyncSync(fd)
    const finalStat = fstatSync(fd, {bigint: true})
    if (finalStat.size !== owned.size || finalStat.mtimeNs !== owned.mtimeNs) {
      throw new Error('File modified during write: ' + path)
    }
    return owned
  } finally {
    closeSync(fd)
  }
}

async function acquireFreezeLock(dir: string, ledger: FreezeLedger): Promise<OwnedFile> {
  const lockPath = join(dir, '.freeze.lock')
  const payload = JSON.stringify({pid: process.pid, startedAt: new Date().toISOString()}) + '\n'
  try {
    return writeFsyncedFileSync(lockPath, payload, {
      parentDir: ledger.ownedFreezeDir,
      onCreated: owned => { ledger.lock = owned },
      mode: 0o600,
    })
  } catch (error: any) {
    if (error?.code !== 'EEXIST') throw error
    const existing = await readFile(lockPath, 'utf8').then(text => JSON.parse(text)).catch(() => null)
    if (existing && isProcessAlive(existing.pid)) {
      throw new Error('Another freeze (pid ' + existing.pid + ') is already running in ' + dir)
    }
    throw new Error('Existing freeze lock. Preserve this attempt and select another directory.')
  }
}

async function syncDirectory(dir: string): Promise<void> {
  const handle = await open(dir, 'r').catch(() => null)
  if (!handle) return
  try { await handle.sync().catch(() => {}) } finally { await handle.close() }
}

// exclusive-create under verified staging/root dirs & update exact size/mtime/sha256 synchronously after each write
async function copyFileVerified(
  sourcePath: string,
  destinationPath: string,
  expectedSha256: string,
  opts: {parentDir: OwnedDir; rootDir: OwnedDir; checkDeadline: DeadlineCheck; onCreated?: (owned: OwnedFile) => void},
): Promise<OwnedFile> {
  const {parentDir, rootDir, checkDeadline, onCreated} = opts
  const assertDirsUnchanged = () => {
    if (!matchesOwnedDirSync(rootDir) || !matchesOwnedDirSync(parentDir)) {
      throw new Error('Freeze staging directory changed during copy')
    }
  }
  if (!lstatSync(sourcePath).isFile()) throw new Error('Not a regular file: ' + sourcePath)
  assertDirsUnchanged()
  const openFlags = fsConstants.O_WRONLY | fsConstants.O_CREAT | fsConstants.O_EXCL | (fsConstants.O_NOFOLLOW ?? 0)
  const fd = openSync(destinationPath, openFlags, 0o644)
  try {
    assertDirsUnchanged()
    const initStat = fstatSync(fd, {bigint: true})
    if (!initStat.isFile() || initStat.size !== 0n) {
      throw new Error('Unexpected destination state while creating ' + destinationPath)
    }
    const owned: OwnedFile = {
      path: destinationPath,
      dev: initStat.dev,
      ino: initStat.ino,
      size: initStat.size,
      mtimeNs: initStat.mtimeNs,
      sha256: EMPTY_SHA256,
    }
    let expectedCtimeNs = initStat.ctimeNs
    onCreated?.(owned)
    const hash = createHash('sha256')
    const src = await open(sourcePath, fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0))
    try {
      const srcStat = fstatSync(src.fd, {bigint: true})
      if (!srcStat.isFile()) throw new Error('Not a regular file: ' + sourcePath)
      const buf = Buffer.allocUnsafe(64 * 1024)
      let expectedSize = 0n
      // copy only the size seen on open. a source that grows fails the stat check after the loop
      while (expectedSize < srcStat.size) {
        checkDeadline('stage')
        const {bytesRead} = await src.read(buf, 0, Math.min(buf.length, Number(srcStat.size - expectedSize)), null)
        if (bytesRead === 0) break
        assertDirsUnchanged()
        const preStat = fstatSync(fd, {bigint: true})
        if (preStat.size !== owned.size || preStat.mtimeNs !== owned.mtimeNs || preStat.ctimeNs !== expectedCtimeNs) {
          throw new Error('Staged copy ' + destinationPath + ' was modified during copy')
        }
        const slice = bytesRead === buf.length ? buf : buf.subarray(0, bytesRead)
        let offset = 0
        while (offset < slice.length) {
          const written = writeSync(fd, slice, offset, slice.length - offset)
          if (written <= 0) throw new Error('Short write while copying ' + destinationPath)
          const chunk = offset === 0 && written === slice.length ? slice : slice.subarray(offset, offset + written)
          hash.update(chunk)
          offset += written
          expectedSize += BigInt(written)
          const postStat = fstatSync(fd, {bigint: true})
          if (postStat.size !== expectedSize) {
            throw new Error('Staged copy ' + destinationPath + ' was modified during copy')
          }
          owned.size = postStat.size
          owned.mtimeNs = postStat.mtimeNs
          owned.sha256 = hash.copy().digest('hex')
          expectedCtimeNs = postStat.ctimeNs
        }
      }
      const srcAfter = fstatSync(src.fd, {bigint: true})
      if (srcAfter.size !== srcStat.size || srcAfter.mtimeNs !== srcStat.mtimeNs) {
        throw new Error('Source archive changed during copy: ' + sourcePath)
      }
    } finally {
      await src.close()
    }
    assertDirsUnchanged()
    await new Promise<void>((done, fail) => fsync(fd, err => err ? fail(err) : done()))
    assertDirsUnchanged()
    const finalStat = fstatSync(fd, {bigint: true})
    if (finalStat.size !== owned.size || finalStat.mtimeNs !== owned.mtimeNs || finalStat.ctimeNs !== expectedCtimeNs) {
      throw new Error('Staged copy ' + destinationPath + ' was modified during copy')
    }
    const actualSha256 = hash.digest('hex')
    if (actualSha256 !== expectedSha256) {
      throw new Error('Frozen copy ' + destinationPath + ' hashes to ' + cut(actualSha256) + ', not ' + cut(expectedSha256))
    }
    return owned
  } finally {
    closeSync(fd)
  }
}

function isSameOrInside(parent: string, child: string): boolean {
  const rel = relative(parent, child)
  return rel === '' || (!rel.startsWith('..' + sep) && rel !== '..' && !isAbsolute(rel))
}

function sharesExistingInode(targetDir: string, candidatePath: string): boolean {
  const targetStat = safeLstatSync(targetDir)
  if (!targetStat || !targetStat.isDirectory()) return false
  let current = resolve(candidatePath)
  while (true) {
    const st = safeLstatSync(current)
    if (st && st.dev === targetStat.dev && st.ino === targetStat.ino) return true
    const parent = dirname(current)
    if (parent === current) return false
    current = parent
  }
}

function defaultDeadlineChecker(): (() => boolean) | undefined {
  const raw = process.env.MSIS3_DEADLINE_MS
  if (raw === undefined || raw === '') return undefined
  const ms = Number(raw)
  if (!Number.isFinite(ms) || ms <= 0) {
    throw new Error('MSIS3_DEADLINE_MS must be a positive epoch timestamp in milliseconds')
  }
  return () => Date.now() >= ms
}

// let the filesystem follow links before interpreting .. inside a link target. only append missing directories
async function resolveCanonicalTarget(targetPath: string): Promise<string> {
  const missing: string[] = []
  let current = resolve(targetPath)
  while (true) {
    try {
      return join(await realpath(current), ...missing.reverse())
    } catch (error: any) {
      if (error?.code !== 'ENOENT' || dirname(current) === current) throw error
      if (safeLstatSync(current)?.isSymbolicLink()) {
        throw new Error('Freeze path traverses a dangling symlink: ' + targetPath)
      }
      missing.push(basename(current))
      current = dirname(current)
    }
  }
}

async function assertExplicitLogsDirOutsideFreeze(
  canonicalFreezeDir: string,
  explicitLogsDir: string,
  rawLogsDir: string | undefined,
): Promise<string> {
  const resolvedLogs = await resolveCanonicalTarget(explicitLogsDir)
  if (isSameOrInside(canonicalFreezeDir, resolvedLogs) || sharesExistingInode(canonicalFreezeDir, resolvedLogs)) {
    throw new Error('Freeze logsDir must sit outside the freeze destination: ' + rawLogsDir)
  }
  return resolvedLogs
}

export async function validateExplicitLogsDir(freezeDir: string, logsDir: string | undefined): Promise<string | null> {
  if (logsDir === undefined) return null
  if (typeof logsDir !== 'string' || !logsDir.trim()) {
    throw new Error('Freeze logsDir must be a non-empty path')
  }
  const resolved = resolve(logsDir)
  if (isSameOrInside(freezeDir, resolved)) {
    throw new Error('Freeze logsDir must sit outside the freeze destination: ' + logsDir)
  }
  const canonicalFreeze = await resolveCanonicalTarget(freezeDir)
  await assertExplicitLogsDirOutsideFreeze(canonicalFreeze, resolved, logsDir)
  return resolved
}

async function prepareExplicitLogsDir(
  realFreezeDir: string,
  explicitLogsDir: string,
  rawLogsDir: string | undefined,
): Promise<string> {
  const resolvedLogs = await assertExplicitLogsDirOutsideFreeze(realFreezeDir, explicitLogsDir, rawLogsDir)
  await mkdir(resolvedLogs, {recursive: true})
  const realLogsDir = await realpath(explicitLogsDir)
  if (isSameOrInside(realFreezeDir, realLogsDir) || sharesExistingInode(realFreezeDir, realLogsDir)) {
    throw new Error('Freeze logsDir must sit outside the freeze destination: ' + rawLogsDir)
  }
  // the gate uses predictable build filenames. a retry must leave every earlier log intact
  return mkdtempSync(join(realLogsDir, 'attempt-'))
}

async function hashOpenFile(handle: FileHandle, size: bigint, checkDeadline: () => void): Promise<string> {
  const hash = createHash('sha256')
  const buf = Buffer.allocUnsafe(64 * 1024)
  let left = Number(size)
  while (left > 0) {
    checkDeadline()
    const {bytesRead} = await handle.read(buf, 0, Math.min(buf.length, left), null)
    if (bytesRead === 0) break
    hash.update(buf.subarray(0, bytesRead))
    left -= bytesRead
  }
  return hash.digest('hex')
}

async function verifyArchiveDirectory(
  archivesDir: string,
  expected: Map<string, string>,
  checkDeadline?: DeadlineCheck,
  phase = 'archive verification',
  ownership?: {dir: OwnedDir; files: Map<string, OwnedFile>; rootDir?: OwnedDir; lock?: OwnedFile | null},
): Promise<Map<string, VerifiedArchiveMeta>> {
  const assertEnv = () => {
    if (ownership?.rootDir && !matchesOwnedDirSync(ownership.rootDir)) {
      throw new Error('Freeze destination directory changed during ' + phase)
    }
    if (ownership && !matchesOwnedDirSync(ownership.dir)) {
      throw new Error('Frozen archives directory changed during ' + phase)
    }
    if (ownership?.lock !== undefined && (!ownership.lock || !matchesOwnedFileSync(ownership.lock))) {
      throw new Error('Freeze lock ownership lost during ' + phase)
    }
  }
  checkDeadline?.(phase)
  assertEnv()
  const expectedNames = [...expected.keys()].sort()
  if (!isDeepStrictEqual(readdirSync(archivesDir).sort(), expectedNames)) {
    throw new Error('Frozen archives directory entries do not match expected certified set')
  }
  const verifiedMeta = new Map<string, VerifiedArchiveMeta>()
  const readFlags = fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0) | (fsConstants.O_NONBLOCK ?? 0)
  for (const name of expectedNames) {
    checkDeadline?.(phase)
    assertEnv()
    const filePath = join(archivesDir, name)
    const owned = ownership?.files.get(name)
    if (ownership && !owned) {
      throw new Error('Frozen archive ' + filePath + ' lacks ownership record during ' + phase)
    }
    const handle = await open(filePath, readFlags)
    try {
      const fdBefore = fstatSync(handle.fd, {bigint: true})
      if (!fdBefore.isFile()) throw new Error('Not a regular file: ' + filePath)
      if (owned && (fdBefore.dev !== owned.dev || fdBefore.ino !== owned.ino ||
          fdBefore.size !== owned.size || fdBefore.mtimeNs !== owned.mtimeNs || fdBefore.nlink !== 1n)) {
        throw new Error('Frozen archive ' + filePath + ' was replaced or modified during ' + phase)
      }
      const digest = await hashOpenFile(handle, fdBefore.size, () => checkDeadline?.(phase))
      if (digest !== expected.get(name)) {
        throw new Error('Frozen archive ' + filePath + ' hashes to ' + cut(digest) + ', not ' + cut(expected.get(name)))
      }
      const fdAfter = fstatSync(handle.fd, {bigint: true})
      if (fdAfter.dev !== fdBefore.dev || fdAfter.ino !== fdBefore.ino || fdAfter.size !== fdBefore.size ||
          fdAfter.mtimeNs !== fdBefore.mtimeNs || fdAfter.ctimeNs !== fdBefore.ctimeNs || fdAfter.nlink !== fdBefore.nlink) {
        throw new Error('Frozen archive ' + filePath + ' changed during ' + phase)
      }
      verifiedMeta.set(name, {ctimeNs: fdAfter.ctimeNs, nlink: fdAfter.nlink})
    } finally {
      await handle.close()
    }
    if (owned && !matchesOwnedFileStatSync(owned, verifiedMeta.get(name))) {
      throw new Error('Frozen archive ' + filePath + ' changed during ' + phase)
    }
  }
  // recheck dir identity, exact entry list & every archive synchronously after all hashes complete
  assertEnv()
  if (!isDeepStrictEqual(readdirSync(archivesDir).sort(), expectedNames)) {
    throw new Error('Frozen archives directory entries do not match expected certified set')
  }
  if (ownership) {
    for (const name of expectedNames) {
      const owned = ownership.files.get(name)
      const meta = verifiedMeta.get(name)
      if (!owned || !meta || !matchesOwnedFileStatSync(owned, meta)) {
        throw new Error('Frozen archive ' + join(archivesDir, name) + ' changed during ' + phase)
      }
    }
  }
  return verifiedMeta
}

async function snapshotFreezeInputs(
  zones: ReadonlyArray<string>,
  git: (...argv: string[]) => string,
  deps: InspectDeps,
  checkDeadline: DeadlineCheck,
  phase: string,
  before?: FreezeSnapshot,
): Promise<FreezeSnapshot> {
  // report drift as soon as it is known, before the next deadline can mask it
  checkDeadline(phase)
  const head = git('rev-parse', 'HEAD')
  if (before && head !== before.head) throw new Error('Git HEAD changed during freeze (' + phase + '): ' + cut(before.head) + ' -> ' + cut(head))
  const dirty = Boolean(git('status', '--porcelain'))
  const trackedStatus = git('status', '--porcelain', '--untracked-files=no')
  if (before && trackedStatus !== before.trackedStatus) throw new Error('Tracked working tree changed during freeze (' + phase + ')')
  checkDeadline(phase)
  const toolkit = await deps.readToolkitIdentity()
  if (before) {
    const toolkitDiff = toolkitChanges(before.toolkit, toolkit)
    if (toolkitDiff.length) throw new Error('Toolkit changed during freeze (' + phase + '): ' + toolkitDiff.join(', '))
  }
  checkDeadline(phase)
  const policy = await deps.certificationPolicyHash()
  if (before && policy !== before.policy) throw new Error('Certification policy changed during freeze (' + phase + ')')
  const runIds: Record<string, string> = {}
  for (const zone of zones) {
    checkDeadline(phase)
    runIds[zone] = await deps.zoneBuildRunId(zone)
    if (before && runIds[zone] !== before.runIds[zone]) {
      throw new Error('Build inputs for ' + zone + ' changed during freeze (' + phase + '): ' + cut(before.runIds[zone]) + ' -> ' + cut(runIds[zone]))
    }
  }
  return {head, dirty, trackedStatus, toolkit, policy, runIds}
}

async function collectCertifiedPicks(
  options: FreezeOptions,
  before: FreezeSnapshot,
  deps: InspectDeps,
  checkDeadline: DeadlineCheck,
  deadlineExpired: () => boolean,
): Promise<{picks: Record<string, Record<string, FreezePick>>; uncertified: string[]}> {
  const picks: Record<string, Record<string, FreezePick>> = {}
  const uncertified: string[] = []
  const stopOnDeadline = () => {
    if (!deadlineExpired()) return false
    if (uncertified.length) return true
    checkDeadline('collect')
    return true
  }
  for (const zone of options.zones) {
    if (stopOnDeadline()) break
    const ids = options.idsOf(zone)
    const inspected = await inspectBuild(zone, ids, {deps})
    if (inspected.missing.length || inspected.kept !== before.runIds[zone] || !inspected.certified) {
      uncertified.push(zone + ': incomplete or uncertified after build')
      continue
    }
    if (stopOnDeadline()) break
    picks[zone] = {}
    for (const id of ids) {
      if (stopOnDeadline()) break
      picks[zone][id] = await options.pick('latest', zone, id)
    }
    if (stopOnDeadline()) break
    const structural = await options.structuralOf(zone, picks[zone])
    for (const id of ids) {
      if (picks[zone][id].runId !== before.runIds[zone]) {
        uncertified.push(zone + '-' + id + ': pointer run ' + cut(picks[zone][id].runId) + ' differs from freeze run ' + cut(before.runIds[zone]))
      } else if (!structural[id]?.receipt || structural[id].problem || structural[id].finalSha256 !== picks[zone][id].sha256) {
        uncertified.push(zone + '-' + id + ': ' + (structural[id]?.problem ?? 'missing matching structural receipt'))
      } else {
        picks[zone][id].certification = structural[id]
      }
    }
    if (stopOnDeadline()) break
  }
  return {picks, uncertified}
}

/**
 * Reread every pointer, certification and build input against what was staged.
 *
 * Returns a synchronous check for the seal. Pointer and certification files are stamped before this slow pass starts,
 * so one replaced after its own turn here still stops the freeze.
 */
async function recheckFreezeEvidence(
  options: FreezeOptions,
  before: FreezeSnapshot,
  picks: Record<string, Record<string, FreezePick>>,
  deps: InspectDeps,
  checkDeadline: DeadlineCheck,
): Promise<() => void> {
  const {zones, idsOf} = options
  const readStamps = () => zones.map(zone => {
    const dir = join(deps.root, 'zones', zone, 'evidence')
    const pointers = readdirSync(dir).filter(name => pointerId(name) !== null).sort()
    const paths = new Set([join(dir, 'latest-certification.json'), ...pointers.map(name => join(dir, name))])
    for (const id of idsOf(zone)) paths.add(picks[zone][id].certification!.receipt)
    return [...paths].map(path => {
      const st = safeLstatSync(path)
      return [path, st && [st.dev, st.ino, st.size, st.mtimeNs, st.ctimeNs]]
    })
  })
  const stamps = readStamps()
  // * compare each result before the next deadline check so changed evidence is never reported as a timeout
  for (const zone of zones) {
    for (const id of idsOf(zone)) {
      checkDeadline('pre-seal')
      const reread = await options.pick('latest', zone, id), picked = picks[zone][id]
      if (reread.path !== picked.path || reread.pointerSha256 !== picked.pointerSha256 ||
          reread.sha256 !== picked.sha256 || reread.runId !== before.runIds[zone]) {
        throw new Error('Build pointer moved during freeze for ' + zone + '-' + id)
      }
    }
    checkDeadline('pre-seal')
    const fresh = await options.structuralOf(zone, picks[zone])
    for (const id of idsOf(zone)) {
      if (!isDeepStrictEqual(fresh[id], picks[zone][id].certification)) {
        throw new Error('Certification changed during freeze for ' + zone + '/' + id)
      }
    }
  }
  // inputs have no stamps, so they go last & closest to the seal
  await snapshotFreezeInputs(zones, options.git, deps, checkDeadline, 'pre-seal', before)
  return () => {
    if (!isDeepStrictEqual(readStamps(), stamps)) throw new Error('Build pointer or certification changed before sealing')
  }
}

async function stageVerifiedCopies(
  freezeDir: string,
  options: FreezeOptions,
  results: Record<string, ZoneBuildOutcome>,
  picks: Record<string, Record<string, FreezePick>>,
  ledger: FreezeLedger,
  checkDeadline: DeadlineCheck,
) {
  const log = options.log ?? console.log
  checkDeadline('stage')
  assertFreezeLockOwnedSync(ledger)
  const stagingPath = join(freezeDir, '.archives-staging-' + process.pid + '-' + randomUUID())
  const ownedStaging = createOwnedDirSync(stagingPath, ledger.ownedFreezeDir)
  ledger.stagingDir = ownedStaging
  const artifacts: Json[] = [], shas: string[] = [], expectedFiles = new Map<string, string>()
  for (const zone of options.zones) {
    checkDeadline('stage')
    assertFreezeLockOwnedSync(ledger)
    log('built & certified ' + zone + ' (' + options.timing(results[zone]) + ')')
    for (const id of options.idsOf(zone)) {
      checkDeadline('stage')
      assertFreezeLockOwnedSync(ledger)
      const {path, sha256, runId, pointerSha256, certification} = picks[zone][id]
      const file = basename(path)
      if (expectedFiles.has(file)) throw new Error('Duplicate frozen archive filename: ' + file)
      await copyFileVerified(path, join(stagingPath, file), sha256, {
        parentDir: ownedStaging,
        rootDir: ledger.ownedFreezeDir,
        checkDeadline,
        onCreated: owned => { ledger.stagingFiles.set(file, owned) },
      })
      expectedFiles.set(file, sha256)
      artifacts.push({zone, id, file, sha256, pointerSha256, buildRunId: runId, certification})
      shas.push(sha256 + '  ' + file)
    }
  }
  const stagedMeta = await verifyArchiveDirectory(stagingPath, expectedFiles, checkDeadline, 'stage verification', {
    dir: ownedStaging,
    files: ledger.stagingFiles,
    rootDir: ledger.ownedFreezeDir,
    lock: ledger.lock,
  })
  checkDeadline('post-stage')
  return {artifacts, shas, expectedFiles, stagedMeta}
}

// check the source first so nothing slow sits between the folder check & the link. verified metadata replaces a rehash
function publishOwnedFileSync(
  source: OwnedFile,
  destinationPath: string,
  existError: string,
  parentDir: OwnedDir,
  verifiedMeta?: VerifiedArchiveMeta,
): OwnedFile {
  if (!(verifiedMeta ? matchesOwnedFileStatSync(source, verifiedMeta) : matchesOwnedFileSync(source))) {
    throw new Error('Staged ' + basename(destinationPath) + ' changed before publish')
  }
  if (!matchesOwnedDirSync(parentDir)) {
    throw new Error('Freeze destination directory changed before publish')
  }
  try {
    linkSync(source.path, destinationPath)
  } catch (error: any) {
    if (error?.code === 'EEXIST') throw new Error(existError)
    throw error
  }
  // a replacement directory can contain a different link to the same inode. leave it untouched
  if (!matchesOwnedDirSync(parentDir)) {
    throw new Error('Freeze destination directory changed during publish, could not revoke ' + basename(destinationPath) + ' safely')
  }
  return {...source, path: destinationPath}
}

function dropOwnedTempFileSync(tempFile: OwnedFile, ledger: FreezeLedger, label: string): void {
  const removed = removeOwnedFileSync(tempFile, ledger.ownedFreezeDir)
  ledger.tempFiles.delete(tempFile.path)
  if (removed.status === 'foreign' || removed.status === 'error') {
    throw new Error('Temporary ' + label + ' could not be cleaned up safely')
  }
}

async function publishStagedArchives(
  archivesDir: string,
  stagedMeta: Map<string, VerifiedArchiveMeta>,
  occupiedMsg: string,
  ledger: FreezeLedger,
  checkDeadline: DeadlineCheck,
): Promise<void> {
  assertFreezeLockOwnedSync(ledger)
  let ownedArchives: OwnedDir
  try {
    ownedArchives = createOwnedDirSync(archivesDir, ledger.ownedFreezeDir)
  } catch (error: any) {
    if (error?.code === 'EEXIST') throw new Error(occupiedMsg)
    throw error
  }
  ledger.archivesDir = ownedArchives

  const changedMsg = 'Freeze staging or archives directory changed during publish'
  for (const name of [...stagedMeta.keys()].sort()) {
    checkDeadline('publish')
    assertFreezeLockOwnedSync(ledger)
    const staged = ledger.stagingFiles.get(name)
    if (!staged || !ledger.stagingDir || !matchesOwnedDirSync(ledger.stagingDir)) throw new Error(changedMsg)
    const published = publishOwnedFileSync(staged, join(archivesDir, name), occupiedMsg, ownedArchives, stagedMeta.get(name))
    ledger.publishedArchives.set(name, published)
    // the published name holds the same inode, so dropping the staged one loses nothing & needs no rehash
    if (!matchesOwnedFileStatSync(staged)) throw new Error(changedMsg)
    unlinkSync(staged.path)
    ledger.stagingFiles.delete(name)
  }
  const removedStaging = ledger.stagingDir !== null && removeOwnedEmptyDirSync(ledger.stagingDir, ledger.ownedFreezeDir)
  ledger.stagingDir = null
  if (!removedStaging) throw new Error('Freeze staging directory contained unexpected entries during publish')
  await syncDirectory(archivesDir)
}

// the final rehash read every byte under this metadata, so a stat match is enough to notice any later change
function assertPublishedIntactSync(
  ledger: FreezeLedger,
  verifiedArchives: Map<string, VerifiedArchiveMeta>,
  phase: string,
): void {
  assertFreezeRootUnoccupiedSync(ledger.freezeDir, ledger)
  const {archivesDir, publishedArchives} = ledger
  const names = [...verifiedArchives.keys()].sort()
  const intact = archivesDir !== null && isDeepStrictEqual(readdirSync(archivesDir.path).sort(), names) &&
    names.every(name => {
      const owned = publishedArchives.get(name)
      return owned !== undefined && matchesOwnedFileStatSync(owned, verifiedArchives.get(name))
    }) && matchesOwnedDirSync(archivesDir)
  if (!intact) throw new Error('Published freeze artifacts changed before ' + phase)
}

async function commitAndSealFreeze({
  dir,
  expectedFiles,
  stagedMeta,
  workingInputs,
  shas,
  ledger,
  checkDeadline,
  recheckEvidence,
}: FreezeCommitParams): Promise<void> {
  const archivesDir = join(dir, 'archives')
  const workingInputsPath = join(dir, 'working-inputs.json')
  const shasPath = join(dir, 'shas.txt')
  const occupiedMsg = 'Freeze destination is occupied. Preserve it and select an empty directory.'
  const sealedMsg = shasPath + ' exists; a baseline is frozen once'
  if (entryExistsSync(shasPath)) throw new Error(sealedMsg)
  assertFreezeRootUnoccupiedSync(dir, ledger)
  checkDeadline('commit')

  const tmpInputsPath = join(dir, '.working-inputs.json.tmp-' + process.pid + '-' + randomUUID())
  const tmpInputs = writeFsyncedFileSync(tmpInputsPath, JSON.stringify(workingInputs, null, 2) + '\n', {
    parentDir: ledger.ownedFreezeDir,
    onCreated: owned => { ledger.tempFiles.set(tmpInputsPath, owned) },
  })

  // * seal shas.txt strictly last via fsynced temp file + exclusive hard link so partial runs never look frozen
  const sortedShas = [...shas].sort((a, b) => a.slice(66) < b.slice(66) ? -1 : a.slice(66) > b.slice(66) ? 1 : 0).join('\n') + '\n'
  const tmpShasPath = join(dir, '.shas.txt.tmp-' + process.pid + '-' + randomUUID())
  const tmpShas = writeFsyncedFileSync(tmpShasPath, sortedShas, {
    parentDir: ledger.ownedFreezeDir,
    onCreated: owned => { ledger.tempFiles.set(tmpShasPath, owned) },
  })
  checkDeadline('commit')

  try {
    await publishStagedArchives(archivesDir, stagedMeta, occupiedMsg, ledger, checkDeadline)
    const verifiedArchives = await verifyArchiveDirectory(archivesDir, expectedFiles, checkDeadline, 'final rehash', {
      dir: ledger.archivesDir!,
      files: ledger.publishedArchives,
      rootDir: ledger.ownedFreezeDir,
      lock: ledger.lock,
    })
    const assertEvidenceUnmoved = await recheckEvidence()

    // keep working-inputs publication, the last checks & shas.txt sealing synchronous w/o yields
    if (entryExistsSync(shasPath)) throw new Error(sealedMsg)
    assertFreezeRootUnoccupiedSync(dir, ledger)
    ledger.workingInputs = publishOwnedFileSync(tmpInputs, workingInputsPath, occupiedMsg, ledger.ownedFreezeDir)
    dropOwnedTempFileSync(tmpInputs, ledger, 'working-inputs.json')

    if (entryExistsSync(shasPath)) throw new Error(sealedMsg)
    assertPublishedIntactSync(ledger, verifiedArchives, 'sealing')
    assertEvidenceUnmoved()
    checkDeadline('seal')
    ledger.shas = publishOwnedFileSync(tmpShas, shasPath, sealedMsg, ledger.ownedFreezeDir)
    dropOwnedTempFileSync(tmpShas, ledger, 'shas.txt')
    await syncDirectory(dir)
    // the sync yields, so look at the whole published set again before calling it committed
    assertPublishedIntactSync(ledger, verifiedArchives, 'completion')
    assertEvidenceUnmoved()
    checkDeadline('completion')
    ledger.committed = true
  } catch (error) {
    // revoke only artifacts owned by this run so failure or deadline never deletes foreign files or blocks resume
    const {shasRevokeError} = cleanupLedgerSync(ledger, {keepLock: true})
    await syncDirectory(dir).catch(() => {})
    if (shasRevokeError) {
      const reason = shasRevokeError instanceof Error ? shasRevokeError.message : String(shasRevokeError)
      if ((error as {exitCode?: unknown})?.exitCode === DEADLINE_EXIT_CODE) {
        throw Object.assign(
          new Error('Freeze stopped by MSIS3_DEADLINE_MS after sealing and could not revoke ' + shasPath + ': ' + reason),
          {exitCode: DEADLINE_EXIT_CODE},
        )
      }
      throw new Error('Freeze failed after sealing and could not revoke ' + shasPath + ': ' + reason)
    }
    throw error
  }
}

async function runFreezeBuilds(
  realFreezeDir: string,
  explicitLogsDir: string | null,
  options: FreezeOptions,
  ledger: FreezeLedger,
): Promise<Record<string, ZoneBuildOutcome>> {
  let buildLogsDir: string
  let ownedTempLogs: OwnedDir | null = null
  if (explicitLogsDir !== null) {
    buildLogsDir = await prepareExplicitLogsDir(realFreezeDir, explicitLogsDir, options.logsDir)
  } else {
    // isolate scratch logs outside freezeDir & never delete log contents
    const realTmpBase = await realpath(tmpdir())
    if (isSameOrInside(realFreezeDir, realTmpBase) || sharesExistingInode(realFreezeDir, realTmpBase)) {
      throw new Error('Freeze destination cannot contain temp directory; pass an explicit logsDir outside the freeze destination')
    }
    const tempLogsPath = mkdtempSync(join(realTmpBase, 'msis3-freeze-logs-'))
    const st = lstatSync(tempLogsPath, {bigint: true})
    if (!st.isDirectory()) throw new Error('Created temp logs directory changed unexpectedly: ' + tempLogsPath)
    ownedTempLogs = {path: tempLogsPath, dev: st.dev, ino: st.ino}
    ledger.tempLogsDir = ownedTempLogs
    buildLogsDir = tempLogsPath
  }
  try {
    return await options.buildZones(options.zones, buildLogsDir)
  } finally {
    if (ownedTempLogs !== null) {
      removeOwnedEmptyDirSync(ownedTempLogs)
      if (ledger.tempLogsDir === ownedTempLogs) ledger.tempLogsDir = null
    }
  }
}

/**
 * Freeze all project zones into a baseline directory with pre/post input checks, staged verified copies & atomic
 * shas.txt sealing strictly last.
 */
export async function freezeBaseline(options: FreezeOptions): Promise<{count: number; dir: string; durationSeconds: number}> {
  const {dir, zones, requiredZones, timing, git} = options
  const freezeDir = resolve(dir)
  const log = options.log ?? console.log
  const errorLog = options.errorLog ?? console.error
  const deps = await defaultInspectDeps({...options.deps, ...(options.root ? {root: options.root} : {})})
  assertFullFreezeZones(zones, requiredZones)
  const initialShasPath = join(freezeDir, 'shas.txt')
  if (entryExistsSync(initialShasPath)) throw new Error(initialShasPath + ' exists; a baseline is frozen once')
  const explicitLogsDir = await validateExplicitLogsDir(freezeDir, options.logsDir)

  let budgetExpired = false
  const deadlineError = (phase: string) => {
    budgetExpired = true
    return Object.assign(new Error('Freeze stopped by MSIS3_DEADLINE_MS before ' + phase), {exitCode: DEADLINE_EXIT_CODE})
  }
  const isDeadlineReached = options.deadlineReached ?? defaultDeadlineChecker()
  const deadlineExpired = () => {
    if (budgetExpired || isDeadlineReached?.()) {
      budgetExpired = true
      return true
    }
    return false
  }
  const checkDeadline: DeadlineCheck = phase => {
    if (deadlineExpired()) throw deadlineError(phase)
  }
  checkDeadline('startup')
  await mkdir(freezeDir, {recursive: true})
  const realFreezeDir = await realpath(freezeDir)
  const freezeStat = lstatSync(realFreezeDir, {bigint: true})
  if (!freezeStat.isDirectory()) throw new Error('Freeze destination is not a directory: ' + dir)
  const ownedFreezeDir: OwnedDir = {path: realFreezeDir, dev: freezeStat.dev, ino: freezeStat.ino}
  if (explicitLogsDir !== null) {
    await assertExplicitLogsDirOutsideFreeze(realFreezeDir, explicitLogsDir, options.logsDir)
  }

  const shasPath = join(realFreezeDir, 'shas.txt')
  const ledger = createFreezeLedger(ownedFreezeDir)
  const cleanupSync = () => { cleanupLedgerSync(ledger) }
  process.on('exit', cleanupSync)
  const signalHandlers: Array<[NodeJS.Signals, () => void]> = []
  for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP'] as const) {
    if (process.listenerCount(signal) > 0) continue
    const handler = () => {
      cleanupSync()
      process.exit(128 + constants.signals[signal])
    }
    signalHandlers.push([signal, handler])
    process.on(signal, handler)
  }
  const started = Date.now()
  try {
    await acquireFreezeLock(realFreezeDir, ledger)
    if (entryExistsSync(shasPath)) throw new Error(shasPath + ' exists; a baseline is frozen once')
    assertFreezeRootUnoccupiedSync(realFreezeDir, ledger)

    checkDeadline('snapshot')
    // pre-freeze input snapshot validates raw pins & input closures for every zone upfront
    const before = await snapshotFreezeInputs(zones, git, deps, checkDeadline, 'snapshot')
    checkDeadline('build')
    const results = await runFreezeBuilds(realFreezeDir, explicitLogsDir, options, ledger)
    // report genuine build/certify failures ahead of any later deadline hit, matching gate.mjs failure precedence
    for (const zone of zones) if (results[zone]?.failed) errorLog(results[zone].failed + ' (' + timing(results[zone]) + ')')
    if (zones.some(zone => results[zone]?.failed)) throw new Error('Freeze aborted: one or more zones failed to build or certify')
    if (zones.some(zone => results[zone]?.deadline)) throw deadlineError('post-build')
    checkDeadline('post-build')
    const incompleteZones = zones.filter(zone => !results[zone])
    if (incompleteZones.length) throw new Error('Freeze aborted: missing build outcome for ' + incompleteZones.join(', '))
    assertFreezeLockOwnedSync(ledger)

    await snapshotFreezeInputs(zones, git, deps, checkDeadline, 'post-build', before)
    checkDeadline('collect')

    const {picks, uncertified} = await collectCertifiedPicks(options, before, deps, checkDeadline, deadlineExpired)
    for (const line of uncertified) errorLog('NOT CERTIFIED ' + line)
    if (uncertified.length) throw new Error('Freeze aborted: ' + uncertified.length + ' uncertified archive(s)')
    checkDeadline('stage')

    const {artifacts, shas, expectedFiles, stagedMeta} = await stageVerifiedCopies(
      realFreezeDir, options, results, picks, ledger, checkDeadline,
    )

    const inputs = {source: 'working-tree', head: before.head, dirty: before.dirty, toolkit: before.toolkit,
      certificationPolicySha256: before.policy, artifacts}
    await commitAndSealFreeze({
      dir: realFreezeDir,
      expectedFiles,
      stagedMeta,
      workingInputs: inputs,
      shas,
      ledger,
      checkDeadline,
      recheckEvidence: () => recheckFreezeEvidence(options, before, picks, deps, checkDeadline),
    })

    const durationSeconds = Math.round((Date.now() - started) / 1000)
    log(shas.length + ' archives frozen in ' + dir + ' in ' + durationSeconds + ' s')
    return {count: shas.length, dir, durationSeconds}
  } finally {
    process.off('exit', cleanupSync)
    for (const [signal, handler] of signalHandlers) process.off(signal, handler)
    cleanupLedgerSync(ledger)
  }
}
