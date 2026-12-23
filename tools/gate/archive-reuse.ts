// tools/gate/archive-reuse.ts
// verify incremental build profiles, certification closure & atomic baseline freezing

import {createHash, randomUUID} from 'node:crypto'
import {createReadStream, existsSync, lstatSync, rmSync} from 'node:fs'
import {copyFile, link, mkdir, open, readdir, readFile, rename, rm, unlink, writeFile} from 'node:fs/promises'
import {basename, dirname, join, resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {isDeepStrictEqual} from 'node:util'
import {POINTER_SCHEMA, archiveId, ownedPath, pointerId, pointerName, receiptRoot, sourceRoot} from '../core/archives.mjs'
import {PROFILES} from '../core/engine.mjs'
import {COMPILE_LIMITS} from '../core/limits.mjs'
import {TIERS} from '../core/tiers.mjs'
import {bindCompareMap, bindZonesReceipt} from './gate-policy.mjs'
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
  }
  | {ok: false; id: string; reason: string}

export type BuildInspection = {missing: string[]; kept: string | null; certified: boolean}

export type InspectDeps = {
  root: string
  zoneBuildRunId: (zone: string) => Promise<string>
  readToolkitIdentity: () => Promise<Json>
  certificationPolicyHash: () => Promise<string>
  checkCertificationReceipt: (zoneRoot: string, latest: Json, bytes: Buffer) => Promise<unknown>
  profileReplaysMatch: (zoneRoot: string, names: string[], latest: Json, policySha256: string, opts?: {continuation?: boolean}) => Promise<boolean>
  canonicalManifestSha256: (manifest: Json) => string
  settingsSourcePaths: ReadonlyArray<string>
}

export type InspectOptions = {deps?: Partial<InspectDeps>}

export type FreezeSnapshot = {
  head: string
  dirty: boolean
  trackedStatus: string
  toolkit: Json
  policy: string
  runIds: Record<string, string>
}

export type FreezePick = {path: string; pointerSha256?: string; sha256: string; runId: string; id: string; certification?: Json}
export type ZoneBuildOutcome = {failed: string | null; kept?: string | null; build?: number; certify?: number; reused?: boolean}

export type FreezeOptions = {
  dir: string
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
  log?: (line: string) => void
  errorLog?: (line: string) => void
}

const DEFAULT_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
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
  return {
    root,
    zoneBuildRunId: overrides.zoneBuildRunId ?? buildInputs!.zoneBuildRunId,
    readToolkitIdentity: overrides.readToolkitIdentity ?? toolkit!.readIdentity,
    certificationPolicyHash: overrides.certificationPolicyHash ?? certProfile!.certificationPolicyHash,
    checkCertificationReceipt: overrides.checkCertificationReceipt ?? certProfile!.checkCertificationReceipt,
    profileReplaysMatch: overrides.profileReplaysMatch ?? certProfile!.profileReplaysMatch,
    canonicalManifestSha256: overrides.canonicalManifestSha256 ?? ((manifest: Json) => toolkit!.edit.editEvidenceCanonicalSha256V1(manifest)),
    settingsSourcePaths: overrides.settingsSourcePaths ?? settingsMod!.SETTINGS_SOURCE_PATHS,
  }
}

async function hashFile(filePath: string, cache?: HashCache): Promise<FileDigest> {
  const cached = cache?.get(filePath)
  if (cached) return cached
  if (!lstatSync(filePath).isFile()) throw new Error('Not a regular file: ' + filePath)
  const digest = await new Promise<FileDigest>((done, fail) => {
    const hash = createHash('sha256')
    let byteLength = 0
    const stream = createReadStream(filePath)
    stream.on('data', (chunk: Buffer | string) => {
      const buf = typeof chunk === 'string' ? Buffer.from(chunk) : chunk
      byteLength += buf.length
      hash.update(buf)
    })
    stream.on('error', fail)
    stream.on('end', () => done({sha256: hash.digest('hex'), byteLength}))
  })
  cache?.set(filePath, digest)
  return digest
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
  zoneRoot: string,
  entry: ManifestArchive,
  pointer: Json,
  receiptDir: string,
  compiledDigest: FileDigest,
  compile: Json,
  deps: InspectDeps,
  cache: HashCache,
): Promise<{settingsBytes: Buffer} | string> {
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

  for (const companion of ['media-imports.json', 'objects.json', 'audio.json', 'owners.json']) {
    const loaded = await readOwnedJson(zoneRoot, receiptDir, join(receiptDir, companion)).catch(() => null)
    if (!loaded || !Object.keys(loaded.json).length) return companion + ' missing or corrupt'
    if (companion === 'media-imports.json' && (loaded.json.tier !== entry.tier ||
        !Array.isArray(loaded.json.imports) || !Array.isArray(loaded.json.preserved) ||
        loaded.json.textureBytes !== pointer.textureBytes ||
        loaded.json.decodedImportedFrameBytes !== pointer.decodedImportedFrameBytes)) return 'media receipt mismatch'
  }
  return {settingsBytes}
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
  const settingsResult = await verifySettingsAndReceipts(
    info.zoneRoot, entry, pointer, expectedReceiptDir, compileResult.compiledDigest, compileResult.compile, deps, cache,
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
  validatedProfiles?: Map<string, Extract<ProfileCheck, {ok: true}>>
  cache?: HashCache
  deps?: Partial<InspectDeps>
}

/**
 * Validate a zone's certification receipt closure, structural export digest, retained artifacts & continuation state.
 *
 * Returns null only when the receipt fully covers every manifest profile under the live policy and toolkit; throws on
 * receipt ownership escapes or byte mismatch against the retained receipt copy.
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
    const checked = await inspectProfile(zone, info, entry, latest.buildRunId, liveToolkit, deps, cache)
    if (!checked.ok) return 'profile ' + entry.id + ' invalid: ' + checked.reason
    profiles.set(entry.id, checked)
  }
  const tw = profiles.get('turbowarp')
  if (!tw) return 'zone manifest has no turbowarp profile'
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
  if (!await deps.profileReplaysMatch(info.zoneRoot, expectedNames, latest, policy, {continuation})) {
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
  const runId = await deps.zoneBuildRunId(zone)
  const liveToolkit = await deps.readToolkitIdentity()
  const cache: HashCache = new Map()
  const missing: string[] = []
  const validated = new Map<string, Extract<ProfileCheck, {ok: true}>>()
  for (const id of uniqueIds) {
    const checked = await inspectProfile(zone, info, info.byId.get(id)!, runId, liveToolkit, deps, cache)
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
    validatedProfiles: validated,
    cache,
    deps,
  }).catch(() => 'invalid certification')
  return {missing, kept, certified: certProblem === null}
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

function isProcessAlive(pid: number): boolean {
  if (!Number.isInteger(pid) || pid <= 0) return false
  try { process.kill(pid, 0); return true } catch (error: any) { return error?.code === 'EPERM' }
}

async function acquireFreezeLock(dir: string): Promise<string> {
  const lockPath = join(dir, '.freeze.lock')
  const payload = JSON.stringify({pid: process.pid, startedAt: new Date().toISOString()}) + '\n'
  try {
    await writeFile(lockPath, payload, {flag: 'wx', mode: 0o600})
    return lockPath
  } catch (error: any) {
    if (error?.code !== 'EEXIST') throw error
    const existing = await readFile(lockPath, 'utf8').then(text => JSON.parse(text)).catch(() => null)
    if (existing && isProcessAlive(existing.pid)) {
      throw new Error('Another freeze (pid ' + existing.pid + ') is already running in ' + dir)
    }
    throw new Error('Existing freeze lock. Preserve this attempt and select another directory.')
  }
}

async function writeFsyncedFile(path: string, content: string, mode = 0o644): Promise<void> {
  const handle = await open(path, 'wx', mode)
  try {
    await handle.writeFile(content, 'utf8')
    await handle.sync()
  } finally {
    await handle.close()
  }
}

async function syncDirectory(dir: string): Promise<void> {
  const handle = await open(dir, 'r').catch(() => null)
  if (!handle) return
  try { await handle.sync().catch(() => {}) } finally { await handle.close() }
}

async function copyFileVerified(sourcePath: string, destinationPath: string, expectedSha256: string): Promise<void> {
  await copyFile(sourcePath, destinationPath)
  const copied = await hashFile(destinationPath)
  if (copied.sha256 !== expectedSha256) {
    throw new Error('Frozen copy ' + destinationPath + ' hashes to ' + cut(copied.sha256) + ', not ' + cut(expectedSha256))
  }
}

async function verifyArchiveDirectory(archivesDir: string, expected: Map<string, string>): Promise<void> {
  const names = (await readdir(archivesDir)).sort()
  const expectedNames = [...expected.keys()].sort()
  if (!isDeepStrictEqual(names, expectedNames)) {
    throw new Error('Frozen archives directory entries do not match expected certified set')
  }
  for (const name of expectedNames) {
    const filePath = join(archivesDir, name)
    const digest = await hashFile(filePath)
    if (digest.sha256 !== expected.get(name)) {
      throw new Error('Frozen archive ' + filePath + ' hashes to ' + cut(digest.sha256) + ', not ' + cut(expected.get(name)))
    }
  }
}

async function snapshotFreezeInputs(
  zones: ReadonlyArray<string>,
  git: (...argv: string[]) => string,
  deps: InspectDeps,
): Promise<FreezeSnapshot> {
  const head = git('rev-parse', 'HEAD')
  const dirty = Boolean(git('status', '--porcelain'))
  const trackedStatus = git('status', '--porcelain', '--untracked-files=no')
  const toolkit = await deps.readToolkitIdentity()
  const policy = await deps.certificationPolicyHash()
  const runIds: Record<string, string> = {}
  for (const zone of zones) runIds[zone] = await deps.zoneBuildRunId(zone)
  return {head, dirty, trackedStatus, toolkit, policy, runIds}
}

function assertFreezeInputsUnchanged(before: FreezeSnapshot, after: FreezeSnapshot, zones: ReadonlyArray<string>, phase: string): void {
  if (after.head !== before.head) throw new Error('Git HEAD changed during freeze (' + phase + '): ' + cut(before.head) + ' -> ' + cut(after.head))
  if (after.trackedStatus !== before.trackedStatus) throw new Error('Tracked working tree changed during freeze (' + phase + ')')
  const toolkitDiff = toolkitChanges(before.toolkit, after.toolkit)
  if (toolkitDiff.length) throw new Error('Toolkit changed during freeze (' + phase + '): ' + toolkitDiff.join(', '))
  if (after.policy !== before.policy) throw new Error('Certification policy changed during freeze (' + phase + ')')
  for (const zone of zones) {
    if (after.runIds[zone] !== before.runIds[zone]) {
      throw new Error('Build inputs for ' + zone + ' changed during freeze (' + phase + '): ' + cut(before.runIds[zone]) + ' -> ' + cut(after.runIds[zone]))
    }
  }
}

async function collectCertifiedPicks(
  options: FreezeOptions,
  before: FreezeSnapshot,
  deps: InspectDeps,
): Promise<{picks: Record<string, Record<string, FreezePick>>; uncertified: string[]}> {
  const picks: Record<string, Record<string, FreezePick>> = {}
  const uncertified: string[] = []
  for (const zone of options.zones) {
    const ids = options.idsOf(zone)
    const inspected = await inspectBuild(zone, ids, {deps})
    if (inspected.missing.length || inspected.kept !== before.runIds[zone] || !inspected.certified) {
      uncertified.push(zone + ': incomplete or uncertified after build')
      continue
    }
    picks[zone] = {}
    for (const id of ids) picks[zone][id] = await options.pick('latest', zone, id)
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
  }
  return {picks, uncertified}
}

async function stageVerifiedCopies(
  options: FreezeOptions,
  results: Record<string, ZoneBuildOutcome>,
  picks: Record<string, Record<string, FreezePick>>,
  tempPaths: Set<string>,
  log: (line: string) => void,
) {
  const stagingDir = join(options.dir, '.archives-staging-' + process.pid + '-' + randomUUID())
  await mkdir(stagingDir, {recursive: false})
  tempPaths.add(stagingDir)
  const artifacts: Json[] = [], shas: string[] = [], expectedFiles = new Map<string, string>()
  for (const zone of options.zones) {
    log('built & certified ' + zone + ' (' + options.timing(results[zone]) + ')')
    for (const id of options.idsOf(zone)) {
      const {path, sha256, runId, pointerSha256, certification} = picks[zone][id]
      const file = basename(path)
      if (expectedFiles.has(file)) throw new Error('Duplicate frozen archive filename: ' + file)
      await copyFileVerified(path, join(stagingDir, file), sha256)
      expectedFiles.set(file, sha256)
      artifacts.push({zone, id, file, sha256, pointerSha256, buildRunId: runId, certification})
      shas.push(sha256 + '  ' + file)
    }
  }
  await verifyArchiveDirectory(stagingDir, expectedFiles)
  return {stagingDir, artifacts, shas, expectedFiles}
}

async function commitAndSealFreeze(
  dir: string,
  stagingDir: string,
  expectedFiles: Map<string, string>,
  workingInputs: Json,
  shas: string[],
  tempPaths: Set<string>,
): Promise<void> {
  const archivesDir = join(dir, 'archives')
  if (existsSync(archivesDir) || existsSync(join(dir, 'working-inputs.json'))) {
    throw Error('Freeze destination is occupied. Preserve it and select an empty directory.')
  }
  await rename(stagingDir, archivesDir)
  tempPaths.delete(stagingDir)
  await verifyArchiveDirectory(archivesDir, expectedFiles)

  const tmpInputs = join(dir, '.working-inputs.json.tmp-' + process.pid + '-' + randomUUID())
  tempPaths.add(tmpInputs)
  await writeFsyncedFile(tmpInputs, JSON.stringify(workingInputs, null, 2) + '\n')
  await rename(tmpInputs, join(dir, 'working-inputs.json'))
  tempPaths.delete(tmpInputs)

  // * seal shas.txt strictly last via fsynced temp file + exclusive hard link so partial runs never look frozen
  const shasPath = join(dir, 'shas.txt')
  const sortedShas = [...shas].sort((a, b) => a.slice(66) < b.slice(66) ? -1 : a.slice(66) > b.slice(66) ? 1 : 0).join('\n') + '\n'
  const tmpShas = join(dir, '.shas.txt.tmp-' + process.pid + '-' + randomUUID())
  tempPaths.add(tmpShas)
  await writeFsyncedFile(tmpShas, sortedShas)
  await link(tmpShas, shasPath).catch(error => {
    if (error?.code === 'EEXIST') throw new Error(shasPath + ' exists; a baseline is frozen once')
    throw error
  })
  await unlink(tmpShas)
  tempPaths.delete(tmpShas)
  await syncDirectory(dir)
}

/**
 * Freeze all project zones into a baseline directory with pre/post input checks, staged verified copies & atomic
 * shas.txt sealing strictly last.
 */
export async function freezeBaseline(options: FreezeOptions): Promise<{count: number; dir: string; durationSeconds: number}> {
  const {dir, zones, requiredZones, idsOf, buildZones, pick, timing, git} = options
  const log = options.log ?? console.log
  const errorLog = options.errorLog ?? console.error
  const deps = await defaultInspectDeps({...options.deps, ...(options.root ? {root: options.root} : {})})
  assertFullFreezeZones(zones, requiredZones)
  const shasPath = join(dir, 'shas.txt')
  if (existsSync(shasPath)) throw new Error(shasPath + ' exists; a baseline is frozen once')
  await mkdir(dir, {recursive: true})

  const tempPaths = new Set<string>()
  const cleanupSync = () => {
    for (const path of tempPaths) {
      try { rmSync(path, {recursive: true, force: true}) } catch {}
    }
    tempPaths.clear()
  }
  process.on('exit', cleanupSync)
  const started = Date.now()
  try {
    const lockPath = await acquireFreezeLock(dir)
    tempPaths.add(lockPath)
    if (existsSync(shasPath)) throw new Error(shasPath + ' exists; a baseline is frozen once')
    if ((await readdir(dir)).some(name => name !== '.freeze.lock')) {
      throw Error('Freeze destination is occupied. Preserve it and select an empty directory.')
    }

    // pre-freeze input snapshot validates raw pins & input closures for every zone upfront
    const before = await snapshotFreezeInputs(zones, git, deps)
    const results = await buildZones(zones, dir)
    for (const zone of zones) if (results[zone]?.failed) errorLog(results[zone].failed + ' (' + timing(results[zone]) + ')')
    if (zones.some(zone => results[zone]?.failed)) throw new Error('Freeze aborted: one or more zones failed to build or certify')

    const afterBuild = await snapshotFreezeInputs(zones, git, deps)
    assertFreezeInputsUnchanged(before, afterBuild, zones, 'post-build')

    const {picks, uncertified} = await collectCertifiedPicks(options, before, deps)
    for (const line of uncertified) errorLog('NOT CERTIFIED ' + line)
    if (uncertified.length) throw new Error('Freeze aborted: ' + uncertified.length + ' uncertified archive(s)')

    const {stagingDir, artifacts, shas, expectedFiles} = await stageVerifiedCopies(options, results, picks, tempPaths, log)

    // post-copy check ensures inputs & pointers stayed unchanged while copying archives
    const afterCopy = await snapshotFreezeInputs(zones, git, deps)
    assertFreezeInputsUnchanged(before, afterCopy, zones, 'post-copy')
    for (const zone of zones) {
      for (const id of idsOf(zone)) {
        const reread = await pick('latest', zone, id)
        if (reread.path !== picks[zone][id].path || reread.pointerSha256 !== picks[zone][id].pointerSha256 ||
            reread.sha256 !== picks[zone][id].sha256 || reread.runId !== before.runIds[zone]) {
          throw new Error('Build pointer moved during freeze copy for ' + zone + '-' + id)
        }
      }
      const fresh = await options.structuralOf(zone, picks[zone])
      for (const id of idsOf(zone)) {
        if (!isDeepStrictEqual(fresh[id], picks[zone][id].certification)) {
          throw Error('Certification changed during copy for ' + zone + '/' + id)
        }
      }
    }

    const inputs = {source: 'working-tree', head: before.head, dirty: before.dirty, toolkit: before.toolkit,
      certificationPolicySha256: before.policy, artifacts}
    await commitAndSealFreeze(dir, stagingDir, expectedFiles, inputs, shas, tempPaths)

    const durationSeconds = Math.round((Date.now() - started) / 1000)
    log(shas.length + ' archives frozen in ' + dir + ' in ' + durationSeconds + ' s')
    return {count: shas.length, dir, durationSeconds}
  } finally {
    process.off('exit', cleanupSync)
    for (const path of [...tempPaths]) {
      await rm(path, {recursive: true, force: true}).catch(() => {})
      tempPaths.delete(path)
    }
  }
}
