// tools/certify/certification-profile.mjs
// bind a profile's settings replay to the compiled archive and sidecar its build owns

import {authoringSmokeOf} from './authoring-smoke.ts'
import {constants as fsConstants} from 'node:fs'
import {lstat, open, readFile, realpath} from 'node:fs/promises'
import {basename, isAbsolute, join, relative, resolve, sep} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {POINTER_SCHEMA, ownedPath, pointerId, pointerName, readPointer, receiptRoot, sourceRoot} from '../core/archives.mjs'
import {configureArchive} from '../build/configure-archive.mjs'
import {SETTINGS_SOURCE_PATHS} from '../build/project-settings.mjs'
import {PROFILES, ZONE_ORDER} from '../core/engine.mjs'
import {TIERS} from '../core/tiers.mjs'
import {root, sha, edit, readIdentity} from '../core/toolkit.mjs'
import {importClosure, zoneBuildRunId} from '../build/build-inputs.mjs'
import {audioReceiptMissingMusic} from '../gate/gate-policy.mjs'

const HEX64 = /^[a-f0-9]{64}$/
export const SK_ZONE_IDS = ZONE_ORDER.slice(6).map(([id]) => id)
const isPlainObject = value => typeof value === 'object' && value !== null && !Array.isArray(value)
const READ_FLAGS = typeof fsConstants?.O_RDONLY === 'number'
  ? (fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0) | (fsConstants.O_NONBLOCK ?? 0))
  : 'r'
const sameFile = (a, b) => Boolean(a && b && a.isFile() && b.isFile() && a.dev === b.dev && a.ino === b.ino)
const inside = (parent, path) => {
  const local = relative(parent, path)
  return local !== '' && local !== '..' && !local.startsWith('..' + sep) && !isAbsolute(local)
}
const statNoent = path => lstat(path, {bigint: true}).catch(error => {
  if (error.code === 'ENOENT') return null
  throw error
})

// read only an already-checked regular file without following symlinks or blocking on a fifo
async function readRegularFile(path, expectedInfo = null) {
  const info = await statNoent(path)
  if (!info) throw Object.assign(new Error('Missing file: ' + path), {code: 'ENOENT'})
  if (!info.isFile()) throw new Error('Unexpected non-file at ' + path)
  if (expectedInfo && !sameFile(info, expectedInfo)) throw new Error('File identity changed: ' + path)
  const handle = await open(path, READ_FLAGS)
  try {
    const fdInfo = await handle.stat({bigint: true})
    if (!fdInfo.isFile()) throw new Error('Unexpected non-file at ' + path)
    if (!sameFile(fdInfo, info)) throw new Error('File changed during read: ' + path)
    return {info: fdInfo, bytes: await handle.readFile()}
  } finally {
    await handle.close().catch(() => {})
  }
}

export async function isSkBuild(zoneRoot, manifest) {
  const zone = basename(zoneRoot)
  if (zone !== 'multi') return SK_ZONE_IDS.includes(zone)
  manifest ??= JSON.parse(await readFile(join(zoneRoot, 'manifest.json'), 'utf8'))
  return manifest.zones.some(entry => SK_ZONE_IDS.includes(entry.id))
}

async function readCanonicalRegular(baseRoot, owner, path, label) {
  if (typeof path !== 'string' || !path) throw new Error(label + ' is missing or outside ' + owner + ': Expected a path under ' + owner)
  const resolved = resolve(baseRoot, path)
  if (!inside(owner, resolved)) throw new Error(label + ' is missing or outside ' + owner + ': ' + resolved + ' sits outside ' + owner)
  const info = await statNoent(resolved)
  if (!info) throw Object.assign(new Error(label + ' is missing or outside ' + owner + ': ENOENT: ' + resolved), {code: 'ENOENT'})
  if (!info.isFile()) throw new Error(label + ' is not a regular file: ' + resolved)
  const canonical = await ownedPath(baseRoot, owner, resolved).catch(error => {
    throw new Error(label + ' is missing or outside ' + owner + ': ' + error.message)
  })
  return (await readRegularFile(canonical, info)).bytes
}

// bind certification & release checks to the active private asset manifest (pinned assets.lock.json or trial candidate)
export async function readAssetManifest(rootDir = root, {env = process.env} = {}) {
  rootDir = resolve(rootDir)
  const lockPath = join(rootDir, 'assets.lock.json')
  const lockBytes = await readCanonicalRegular(rootDir, rootDir, lockPath, 'assets.lock.json')
  const lock = JSON.parse(lockBytes.toString('utf8'))
  if (!isPlainObject(lock) || !Number.isInteger(lock.format) || typeof lock.version !== 'string' || !lock.version) {
    throw new Error('assets.lock.json has invalid metadata: ' + lockPath)
  }
  const lockSha256 = sha(lockBytes)
  let manifestSha256 = null
  if (lock.manifest !== null) {
    if (typeof lock.manifest !== 'string' || !HEX64.test(lock.manifest)) {
      throw new Error('assets.lock.json has invalid manifest digest: ' + lockPath)
    }
    const manifestPath = join(rootDir, 'cache', 'assets', lock.manifest + '.json')
    const manifestBytes = await readCanonicalRegular(rootDir, join(rootDir, 'cache', 'assets'), manifestPath, 'cache/assets/' + lock.manifest + '.json')
    if (sha(manifestBytes) !== lock.manifest) {
      throw new Error('Pinned private asset manifest digest mismatch: ' + manifestPath)
    }
    manifestSha256 = lock.manifest
  }
  const stagedCandidatePath = join(rootDir, 'candidate.json')
  const hasStaged = await lstat(stagedCandidatePath).then(() => true, error => {
    if (error.code === 'ENOENT') return false
    throw error
  })
  const candidateDir = hasStaged ? rootDir : (env.MSIS3_ASSET_CANDIDATE ? resolve(rootDir, env.MSIS3_ASSET_CANDIDATE) : null)
  if (candidateDir) {
    if (lock.manifest === null) throw new Error('Candidate requires a pinned base release')
    if (!hasStaged) {
      const info = await lstat(candidateDir).catch(error => {
        throw new Error('MSIS3_ASSET_CANDIDATE directory is missing or unreadable: ' + candidateDir + ' (' + error.message + ')')
      })
      if (info.isSymbolicLink() || !info.isDirectory()) throw new Error('MSIS3_ASSET_CANDIDATE must be a real directory: ' + candidateDir)
    }
    if (await realpath(candidateDir) !== candidateDir) throw new Error('Link in candidate path: ' + candidateDir)
    const candPath = join(candidateDir, 'candidate.json')
    const candBytes = await readCanonicalRegular(candidateDir, candidateDir, candPath, 'candidate.json')
    const cand = JSON.parse(candBytes.toString('utf8'))
    if (!isPlainObject(cand) || cand.candidate !== true || cand.trial !== true ||
        typeof cand.manifest !== 'string' || !HEX64.test(cand.manifest) ||
        !Number.isInteger(cand.format) || typeof cand.version !== 'string' || !cand.version) {
      throw new Error('candidate.json is invalid or not marked trial: ' + candPath)
    }
    if (cand.baseManifest !== lock.manifest || cand.baseVersion !== lock.version || cand.baseFormat !== lock.format) {
      throw new Error('candidate.json does not match assets.lock.json: ' + candPath)
    }
    const candManifestOwner = hasStaged ? join(rootDir, 'cache', 'assets') : candidateDir
    const candManifestPath = hasStaged ? join(rootDir, 'cache', 'assets', cand.manifest + '.json') : join(candidateDir, 'manifest.json')
    const candManifestBytes = await readCanonicalRegular(candidateDir, candManifestOwner, candManifestPath, 'candidate manifest')
    if (sha(candManifestBytes) !== cand.manifest) {
      throw new Error('Candidate private asset manifest digest mismatch: ' + candManifestPath)
    }
    return {
      mode: 'candidate',
      released: false,
      format: cand.format,
      version: cand.version,
      manifestSha256: cand.manifest,
      lockSha256,
      baseFormat: lock.format,
      baseVersion: lock.version,
      baseManifestSha256: lock.manifest,
      candidateSha256: sha(candBytes),
    }
  }
  return {
    mode: manifestSha256 ? 'pinned' : 'preview',
    released: Boolean(manifestSha256),
    format: lock.format,
    version: lock.version,
    manifestSha256,
    lockSha256,
  }
}

// both reusing a certification and freezing it require the same version of every local verification rule
export async function certificationPolicyHash() {
  const files = [...await importClosure(['tools/certify/certify.mjs'])].sort()
  const entries = await Promise.all(files.map(async path => [path, sha(await readFile(join(root, path)))]))
  return sha(JSON.stringify(entries))
}

// the build writes these files directly under evidence/builds/<final hash prefix>
export async function readOwnedReceipt(zoneRoot, pointer, name) {
  if (!/^[a-f0-9]{64}$/.test(pointer.sha256)) throw new Error('Invalid final archive digest')
  const owner = receiptRoot(zoneRoot, pointer.sha256.slice(0, 12))
  if (pointer.receiptRoot !== owner || pointer.compiled.destination !== join(owner, 'compiled.sb3')) {
    throw new Error('Build receipt paths differ from their canonical owner: ' + owner)
  }
  const canonical = await ownedPath(zoneRoot, owner, join(owner, name))
  return (await readRegularFile(canonical)).bytes
}

// one archive id's generated manifest, read only at that id's canonical generated/<id>/scratch-workspace.json & still the
// manifest its compile hashed; a moved, missing or edited one throws, so a full verification & every reuse agree
export async function readGeneratedManifest(zoneRoot, id, pointer, plan) {
  const owner = sourceRoot(zoneRoot, id), path = join(owner, 'scratch-workspace.json')
  if (typeof pointer.sourceManifest !== 'string' || resolve(zoneRoot, pointer.sourceManifest) !== path) throw new Error('The ' + id + ' source manifest is not its canonical ' + relative(zoneRoot, path))
  const canonical = await ownedPath(zoneRoot, owner, path).catch(error => {
    throw new Error(error.code === 'ENOENT' ? 'The ' + id + ' generated manifest ' + path + ' is missing' : error.message)
  })
  const {bytes} = await readRegularFile(canonical).catch(error => {
    throw new Error(error.code === 'ENOENT' ? 'The ' + id + ' generated manifest ' + path + ' is missing' : error.message)
  })
  const manifest = JSON.parse(bytes.toString('utf8'))
  if (edit.editEvidenceCanonicalSha256V1(manifest) !== plan?.manifestSha256) throw new Error('The ' + id + ' generated manifest changed after compilation')
  return {path, bytes, manifest}
}

// read an &K build pointer and its archive only as canonical regular files so a fifo or symlink cannot block or escape
export async function readSkPointer(zoneRoot, id) {
  const name = pointerName(id), evidence = join(zoneRoot, 'evidence'), pointerPath = join(evidence, name)
  const pointerInfo = await statNoent(pointerPath)
  if (!pointerInfo) throw Object.assign(new Error('No build pointer ' + pointerPath + '; build the zone first'), {code: 'ENOENT'})
  if (!pointerInfo.isFile()) throw new Error('Build pointer is not a regular file: ' + pointerPath)
  const canonicalPointer = await ownedPath(zoneRoot, evidence, pointerPath)
  const {bytes: raw} = await readRegularFile(canonicalPointer, pointerInfo)
  const pointer = JSON.parse(raw.toString('utf8'))
  if (!isPlainObject(pointer)) {
    throw new Error('Build pointer ' + pointerPath + ' is not a JSON object')
  }
  if (pointer.schemaVersion !== POINTER_SCHEMA) {
    throw new Error('Build pointer ' + pointerPath + ' has schema ' + pointer.schemaVersion + ', not ' + POINTER_SCHEMA + '; rebuild')
  }
  const builds = join(zoneRoot, 'builds')
  if (typeof pointer.destination !== 'string' || !pointer.destination) {
    throw new Error('Archive of ' + name + ' is not the zone\'s own: Expected a path under ' + builds)
  }
  const resolvedArchive = resolve(zoneRoot, pointer.destination)
  if (!inside(builds, resolvedArchive)) {
    throw new Error('Archive of ' + name + ' is not the zone\'s own: ' + resolvedArchive + ' sits outside ' + builds)
  }
  const archiveInfo = await statNoent(resolvedArchive)
  if (!archiveInfo) throw new Error('Archive ' + resolvedArchive + ' of ' + name + ' is missing')
  if (!archiveInfo.isFile()) throw new Error('Archive of ' + name + ' is not a regular file: ' + resolvedArchive)
  const path = await ownedPath(zoneRoot, builds, resolvedArchive).catch(error => {
    throw new Error('Archive of ' + name + ' is not the zone\'s own: ' + error.message)
  })
  const {bytes} = await readRegularFile(path, archiveInfo)
  if (sha(bytes) !== pointer.sha256 || (pointer.byteLength !== undefined && bytes.length !== pointer.byteLength)) {
    throw new Error('Archive ' + path + ' differs from its pointer ' + name)
  }
  return {pointer, path, bytes, pointerSha256: sha(raw)}
}

// the run folder a certification names, which must be the zone's own under evidence/ before anything in it is read
async function ownedRunRoot(zoneRoot, latest) {
  return ownedPath(zoneRoot, join(zoneRoot, 'evidence'), latest?.runRoot).catch(error => {
    throw new Error('The certification run folder is not the zone\'s own: ' + error.message)
  })
}

/**
 * Check a zone's latest certification against the copy its run retained, for the gate, reuse & release alike.
 *
 * The run folder must be the zone's own under evidence/ & its receipt.json, checked before it is read, must hold exactly
 * the latest-certification.json bytes the caller parsed into latest. Throws on any difference; returns the receipt path.
 */
export async function checkCertificationReceipt(zoneRoot, latest, bytes) {
  if (!isDeepStrictEqual(JSON.parse(Buffer.from(bytes).toString('utf8')), latest)) throw new Error('The certification differs from the bytes given for it')
  const runRoot = await ownedRunRoot(zoneRoot, latest)
  const path = await ownedPath(zoneRoot, runRoot, join(runRoot, 'receipt.json')).catch(error => {
    throw new Error(error.code === 'ENOENT' ? 'The certification run lost its receipt ' + join(runRoot, 'receipt.json') : error.message)
  })
  const info = await statNoent(path)
  if (!info) throw new Error('The certification run lost its receipt ' + join(runRoot, 'receipt.json'))
  if (!info.isFile()) throw new Error('The certification receipt is not a regular file: ' + path)
  const {bytes: retained} = await readRegularFile(path, info)
  if (!retained.equals(Buffer.from(bytes))) throw new Error('certification receipt has changed')
  return path
}

export async function readProfileInputs(zoneRoot, pointer) {
  const compiled = await readOwnedReceipt(zoneRoot, pointer, 'compiled.sb3')
  const compiledSha256 = sha(compiled)
  if (compiledSha256 !== pointer.compiled.sha256) throw new Error('Compiled archive differs from its pointer: ' + pointer.destination)
  const settingsBytes = await readOwnedReceipt(zoneRoot, pointer, 'settings.json')
  const settings = JSON.parse(settingsBytes)
  const profile = Object.values(PROFILES).find(view => view.name === pointer.profile)
  if (!profile || !isDeepStrictEqual(profile.settings, pointer.settings) || !isDeepStrictEqual(profile.settings, settings.settings)) {
    throw new Error('Settings differ from profile ' + pointer.profile)
  }
  if (!Object.hasOwn(TIERS, pointer.tier)) throw new Error('Unknown replay tier ' + pointer.tier)
  const compact = Boolean(TIERS[pointer.tier].hostLimits.projectJsonSentBytes)
  const evidence = {profile: pointer.profile, tier: pointer.tier, compact, compiledSha256, settingsSha256: sha(settingsBytes), finalSha256: pointer.sha256}
  return {compiled, settings, settingsBytes, evidence}
}

// whether a settings replay reproduces the whole settings receipt & the final bytes, the rule every profile shares
export function settingsReplayMatches(replay, settings, finalSha256) {
  return isDeepStrictEqual(replay.receipt, settings) && sha(replay.candidateBytes) === finalSha256
}

export async function replayProfile({compiled, settings, evidence}) {
  const replay = await configureArchive(compiled, settings.settings, evidence.compact, settings.editorNotes)
  if (!settingsReplayMatches(replay, settings, evidence.finalSha256)) {
    throw new Error('The post-compile replay differs from the settings receipt or final archive for ' + evidence.profile)
  }
}

// the listed sources (each {path, sha256}) that no longer hash as recorded under base, each path hashed once per hashes map
export async function changedSources(entries, base, hashes = new Map()) {
  const changed = []
  for (const file of entries) {
    // a shared digest cache never grants ownership to a narrower source root
    const path = await ownedPath(base, base, file.path).catch(() => null)
    if (!path) { changed.push(file.path + ' is missing or escapes its root'); continue }
    if (!hashes.has(path)) {
      const read = await readRegularFile(path).catch(() => null)
      if (!read) { changed.push(file.path + ' is unreadable or not a regular file'); continue }
      hashes.set(path, sha(read.bytes))
    }
    if (hashes.get(path) !== file.sha256) changed.push(file.path)
  }
  return changed
}

// verify a frozen source tree under base against recorded {path, sha256, byteLength?} entries
async function verifyFrozenSourceEntries(base, entries, cache, label) {
  if (!Array.isArray(entries) || !entries.length) return label + ' list is missing or empty'
  const seen = new Set()
  for (const entry of entries) {
    if (!isPlainObject(entry) || typeof entry.path !== 'string' || !entry.path || !HEX64.test(entry.sha256)) {
      return label + ' has invalid entry shape'
    }
    if (entry.byteLength !== undefined && (!Number.isSafeInteger(entry.byteLength) || entry.byteLength < 0)) {
      return label + ' has invalid byte length for ' + entry.path
    }
    if (seen.has(entry.path)) return label + ' duplicate path: ' + entry.path
    const resolved = await ownedPath(base, base, entry.path).catch(() => null)
    if (!resolved) return label + ' missing or escapes root: ' + entry.path
    let digest = cache.get(resolved)
    if (!digest) {
      const read = await readRegularFile(resolved).catch(() => null)
      if (!read) return label + ' unreadable: ' + entry.path
      digest = {sha256: sha(read.bytes), byteLength: read.bytes.length}
      cache.set(resolved, digest)
    }
    if (digest.sha256 !== entry.sha256) return label + ' hash mismatch: ' + entry.path
    if (entry.byteLength !== undefined && digest.byteLength !== entry.byteLength) {
      return label + ' byte length mismatch: ' + entry.path
    }
    seen.add(entry.path)
  }
  return null
}

// verify the retained run evidence the gate requires (tools/gate/archive-reuse.ts verifyRetainedRunArtifacts)
export async function retainedEvidenceProblem(zoneRoot, latest, names, tw) {
  if (!isPlainObject(latest) || latest.schemaVersion !== 2) return 'certification schema is not 2'
  if (!tw?.pointer || !tw.compileBytes || !tw.settingsBytes || !tw.manifestBytes) return 'missing turbowarp build receipts'
  const twPointer = tw.pointer
  const hashes = latest.hashes
  if (!isPlainObject(hashes) || hashes.finalArchive !== twPointer.sha256 ||
      hashes.compiled !== twPointer.compiled?.sha256 || hashes.compileReceipt !== sha(tw.compileBytes) ||
      hashes.settingsReceipt !== sha(tw.settingsBytes) || hashes.typedManifest !== sha(tw.manifestBytes)) {
    return 'certification receipt hashes disagree with current build receipts'
  }
  if (latest.sourceFrozen !== true) return 'certification did not freeze its source closure'
  let runRoot
  try {
    runRoot = await ownedRunRoot(zoneRoot, latest)
    if (!(await statNoent(runRoot))?.isDirectory()) return 'certification run folder is not a real directory'
  } catch (error) {
    return error.message
  }
  const readRetainedBytes = async target => {
    if (typeof target !== 'string' || !target) return null
    const resolved = resolve(zoneRoot, target)
    if (!inside(runRoot, resolved)) return null
    const info = await statNoent(resolved).catch(() => null)
    if (!info?.isFile()) return null
    const canonical = await ownedPath(zoneRoot, runRoot, resolved).catch(() => null)
    if (!canonical) return null
    return readRegularFile(canonical, info).then(result => result.bytes, () => null)
  }
  const readRetainedJson = async target => {
    const bytes = await readRetainedBytes(target)
    if (!bytes) return null
    try {
      const json = JSON.parse(bytes.toString('utf8'))
      return isPlainObject(json) ? {bytes, json} : null
    } catch { return null }
  }
  if (latest.admission?.passed !== true || latest.admission?.sha256 !== twPointer.sha256 || typeof latest.admission?.path !== 'string') {
    return 'certification admission record missing or mismatched'
  }
  const admission = await readRetainedJson(latest.admission.path)
  if (!admission || admission.json.sha256 !== twPointer.sha256) return 'retained admission.json missing or mismatched'
  if (latest.roundtrip?.passed !== true || latest.roundtrip?.contentExact !== true || typeof latest.roundtrip?.path !== 'string') {
    return 'certification roundtrip record missing or mismatched'
  }
  const roundtrip = await readRetainedJson(latest.roundtrip.path)
  if (!roundtrip || roundtrip.json.inputArchiveSha256 !== twPointer.sha256 || roundtrip.json.lossless !== true || roundtrip.json.contentExact !== true) {
    return 'retained roundtrip.json missing or mismatched'
  }
  const originBuild = await readRetainedJson(join(runRoot, 'origin-build.json'))
  if (!originBuild || !isDeepStrictEqual(originBuild.json, twPointer)) return 'retained origin-build.json missing or mismatched'
  const originCompile = await readRetainedJson(join(runRoot, 'origin-compile.json'))
  if (!originCompile || !isDeepStrictEqual(originCompile.json, JSON.parse(tw.compileBytes.toString('utf8')))) {
    return 'retained origin-compile.json missing or mismatched'
  }
  const originSettings = await readRetainedJson(join(runRoot, 'origin-settings.json'))
  if (!originSettings || !isDeepStrictEqual(originSettings.json, JSON.parse(tw.settingsBytes.toString('utf8')))) {
    return 'retained origin-settings.json missing or mismatched'
  }
  const recordedSettingsPaths = Array.isArray(originSettings.json.sourceFiles)
    ? originSettings.json.sourceFiles.map(file => file?.path).sort()
    : null
  if (!isDeepStrictEqual(recordedSettingsPaths, [...SETTINGS_SOURCE_PATHS].sort())) {
    return 'retained settings source closure is incomplete'
  }
  const frozenCache = new Map()
  for (const [subdir, entries] of [
    ['maintained-source', twPointer.sourceFiles],
    ['typed-source', originCompile.json.plan?.sourceFiles],
    ['settings-source', originSettings.json.sourceFiles],
  ]) {
    const dir = await ownedPath(zoneRoot, runRoot, join(runRoot, subdir)).catch(() => null)
    if (!dir || !(await statNoent(dir))?.isDirectory()) return 'missing retained ' + subdir
    const problem = await verifyFrozenSourceEntries(dir, entries, frozenCache, subdir)
    if (problem) return problem
  }
  const replay = await readRetainedJson(join(runRoot, 'settings-replay.json'))
  if (!replay || replay.json.matched !== true || replay.json.outputSha256 !== twPointer.sha256) {
    return 'retained settings-replay.json missing or mismatched'
  }
  const frozenManifest = await readRetainedBytes(join(runRoot, 'typed-source', 'scratch-workspace.json'))
  if (!frozenManifest || sha(frozenManifest) !== hashes.typedManifest) {
    return 'retained typed-source/scratch-workspace.json missing or mismatched'
  }
  for (const name of names) {
    const id = pointerId(name)
    const saved = await readRetainedJson(join(runRoot, 'final-' + id + '.json'))
    if (!saved || saved.json.status !== 'verified' || !isDeepStrictEqual(saved.json, latest.profileVerification?.[id])) {
      return 'retained final-' + id + '.json missing or differs from certification receipt'
    }
  }
  if (latest.continuation === 'verified') {
    const finalSha256 = latest.profileVerification?.turbowarp?.finalSha256
    const smoke = await authoringSmokeOf(runRoot, latest.evaluation, finalSha256).catch(() => null)
    if (!smoke || !isDeepStrictEqual(smoke, latest.authoringSmoke)) {
      return 'retained continuation smoke evidence missing or mismatched'
    }
  }
  return null
}

// verify every profile's pointer, build receipts, generated manifest and sources against a certification receipt
export async function verifyProfileReceipts(zoneRoot, names, latest, {released = false, sk = false} = {}) {
  const hashes = new Map()
  let hasUnreleased = false, tw = null
  for (const name of names) {
    const id = pointerId(name)
    if (!id) return {ok: false, reason: 'invalid pointer name: ' + name}
    if (sk) {
      const pointerInfo = await statNoent(join(zoneRoot, 'evidence', name)).catch(() => null)
      if (!pointerInfo?.isFile()) return {ok: false, reason: 'build pointer is not a regular file: ' + name}
    }
    const {pointer, pointerSha256} = sk ? await readSkPointer(zoneRoot, id) : await readPointer(zoneRoot, id)
    if (sk && (!isPlainObject(pointer.toolchain) || !isPlainObject(pointer.toolkit) || pointer.buildRunId !== latest.buildRunId || !isDeepStrictEqual(pointer.toolkit, latest.toolkitIdentity))) {
      return {ok: false, reason: 'build pointer metadata differs for ' + id}
    }
    if (Array.isArray(pointer.unreleasedInputs) && pointer.unreleasedInputs.length > 0) hasUnreleased = true
    const {evidence, settings, settingsBytes} = await readProfileInputs(zoneRoot, pointer)
    if (!isDeepStrictEqual(latest.profileReplays?.[name], evidence)) return {ok: false, reason: 'profile replay evidence differs for ' + name}
    if (latest.toolchain !== undefined && !isDeepStrictEqual(pointer.toolchain, latest.toolchain)) return {ok: false, reason: 'toolchain differs for ' + id}
    if (pointer.toolchain !== undefined && sha(JSON.stringify({sourceFiles: pointer.sourceFiles, toolkit: pointer.toolkit, toolchain: pointer.toolchain})) !== pointer.buildRunId) {
      return {ok: false, reason: 'buildRunId does not match pointer inputs for ' + id}
    }
    if (released && pointer.unreleasedInputs?.length) return {ok: false, reason: 'unreleased inputs in ' + id}
    const record = latest.profileVerification?.[id]
    if (record?.status !== 'verified' || record.finalSha256 !== pointer.sha256 || record.compiledSha256 !== evidence.compiledSha256 || record.settingsReceiptSha256 !== evidence.settingsSha256) {
      return {ok: false, reason: 'final verification record differs for ' + id}
    }
    if (record.pointerSha256 !== pointerSha256) return {ok: false, reason: 'pointer digest differs for ' + id}
    const compileBytes = await readOwnedReceipt(zoneRoot, pointer, 'compile.json')
    if (record.compileReceiptSha256 !== sha(compileBytes)) return {ok: false, reason: 'compile.json changed for ' + id}
    if (evidence.compact && record.compactionReceiptSha256 !== sha(await readOwnedReceipt(zoneRoot, pointer, 'compaction.json'))) {
      return {ok: false, reason: 'compaction.json changed for ' + id}
    }
    if (record.sourceMapReceiptSha256 !== sha(await readOwnedReceipt(zoneRoot, pointer, 'source-map.json'))) {
      return {ok: false, reason: 'source-map.json changed for ' + id}
    }
    const audioBytes = await readOwnedReceipt(zoneRoot, pointer, 'audio.json').catch(error => {
      if (record.audioReceiptSha256 !== undefined || error.code !== 'ENOENT') throw error
      return null
    })
    if (audioBytes) {
      if ((sk && !HEX64.test(record.audioReceiptSha256 ?? '')) ||
          (record.audioReceiptSha256 !== undefined && record.audioReceiptSha256 !== sha(audioBytes))) {
        return {ok: false, reason: 'audio.json changed for ' + id}
      }
      const expectedZones = released && Array.isArray(pointer.zones) ? pointer.zones.map(entry => entry.id) : null
      if (audioReceiptMissingMusic(JSON.parse(audioBytes.toString('utf8')), {expectedZones}).length) {
        return {ok: false, reason: 'audio.json reports missing music for ' + id}
      }
    } else if (released || sk) {
      return {ok: false, reason: 'audio.json is missing for ' + id}
    }
    if (pointer.zones || pointer.zonesReceiptSha256 || record.zonesReceiptSha256 || record.compareMapSha256) {
      if (!Array.isArray(pointer.zones) || !pointer.zones.length || !record.compareMapSha256) return {ok: false, reason: 'combined zones metadata invalid for ' + id}
      if (pointer.zones.some(entry => entry?.source !== undefined)) return {ok: false, reason: 'replicated pointer in ' + id}
      const digest = sha(await readOwnedReceipt(zoneRoot, pointer, 'zones.json'))
      if (pointer.zonesReceiptSha256 !== digest || record.zonesReceiptSha256 !== digest) return {ok: false, reason: 'zones.json changed for ' + id}
      if (Object.keys(record.compareMapSha256).length !== pointer.zones.length) return {ok: false, reason: 'compare map set changed for ' + id}
      for (const entry of pointer.zones) {
        if (entry.compare !== 'compare-' + entry.id + '.json' || record.compareMapSha256[entry.id] !== entry.compareSha256) {
          return {ok: false, reason: 'compare map metadata differs for ' + entry.id}
        }
        if (entry.compareSha256 !== sha(await readOwnedReceipt(zoneRoot, pointer, entry.compare))) {
          return {ok: false, reason: entry.compare + ' changed for ' + id}
        }
      }
    }
    const plan = JSON.parse(compileBytes).plan
    const {bytes: manifestBytes} = await readGeneratedManifest(zoneRoot, id, pointer, plan)
    const stale = [
      ...await changedSources(pointer.sourceFiles ?? [], root, hashes),
      ...await changedSources(plan.sourceFiles ?? [], sourceRoot(zoneRoot, id), hashes),
      ...await changedSources(settings.sourceFiles ?? [], root, hashes),
    ]
    if (stale.length) return {ok: false, reason: 'sources changed for ' + id + ': ' + stale.slice(0, 5).join(', ')}
    if (id === 'turbowarp') tw = {pointer, compileBytes, settingsBytes, manifestBytes}
  }
  return {ok: true, hasUnreleased, tw}
}

// a skip needs the same policy, all the inputs from each successful replay, & a verified final record (tools/certify/verify-final.ts)
// for exactly these pointers whose pointer file, receipts, generated manifest, final bytes & sources are all unchanged
// * a structural-only receipt (continuation skipped) never covers a request for the continuation; any other state never covers
export async function profileReplaysMatch(zoneRoot, names, latest, policySha256, {continuation = false, toolchain = undefined, assetManifest = undefined, released = false, env = process.env} = {}) {
  if (latest.policySha256 !== policySha256 || !isDeepStrictEqual(latest.postCompileReplayed, names)) return false
  if (!isDeepStrictEqual(Object.keys(latest.profileVerification ?? {}).sort(), names.map(pointerId).sort())) return false
  if (toolchain !== undefined && !isDeepStrictEqual(latest.toolchain, toolchain)) return false
  if (assetManifest !== undefined && !isDeepStrictEqual(latest.assetManifest, assetManifest)) return false
  if (released && (!latest.assetManifest || latest.assetManifest.mode !== 'pinned' || latest.assetManifest.released !== true)) return false
  if (latest.continuation === 'skipped') {
    if (continuation || !isDeepStrictEqual(latest.authoringSmoke, {status: 'skipped'}) || latest.evaluation !== undefined || latest.replay !== undefined) return false
  } else if (latest.continuation === 'verified') {
    const finalSha256 = latest.profileVerification.turbowarp?.finalSha256
    if (latest.authoringSmoke?.status !== 'passed' || latest.evaluation?.disposition !== 'accepted') return false
    if (latest.replay?.disposition !== 'matched' || latest.replay.candidateSha256 !== finalSha256) return false
    // * the smoke evidence is bound to the run folder, so that folder must be the zone's own whoever calls this
    const runRoot = await ownedRunRoot(zoneRoot, latest)
    const smoke = await authoringSmokeOf(runRoot, latest.evaluation, finalSha256)
    if (!isDeepStrictEqual(smoke, latest.authoringSmoke)) return false
  } else return false
  if (latest.profileVerification?.turbowarp?.finalSha256 && latest.profileVerification?.['turbowarp-hfr']?.finalSha256 &&
      latest.profileVerification.turbowarp.finalSha256 === latest.profileVerification['turbowarp-hfr'].finalSha256) return false
  const sk = await isSkBuild(zoneRoot)
  const checked = await verifyProfileReceipts(zoneRoot, names, latest, {released, sk})
  if (!checked.ok) return false
  // recorded paths alone miss retained run evidence, new menu art, placement patches, loose tables, live toolkit & candidate metadata
  if (!sk) return true
  if (!checked.tw || !isPlainObject(latest.assetManifest)) return false
  if (await retainedEvidenceProblem(zoneRoot, latest, names, checked.tw)) return false
  if (latest.buildRunId !== await zoneBuildRunId(basename(zoneRoot), {released})) return false
  if (!isPlainObject(latest.toolkitIdentity) || !isDeepStrictEqual(latest.toolkitIdentity, await readIdentity())) return false
  const currentAssetManifest = await readAssetManifest(root, {env})
  const expectedAssetManifest = checked.hasUnreleased
    ? {...currentAssetManifest, released: false, unreleasedInputs: true}
    : currentAssetManifest
  return isDeepStrictEqual(latest.assetManifest, expectedAssetManifest)
}
