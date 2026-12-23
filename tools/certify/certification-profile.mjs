// tools/certify/certification-profile.mjs
// bind a profile's settings replay to the compiled archive and sidecar its build owns

import {authoringSmokeOf} from './authoring-smoke.ts'
import {readFile} from 'node:fs/promises'
import {join, relative, resolve} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {ownedPath, pointerId, readPointer, receiptRoot, sourceRoot} from '../core/archives.mjs'
import {configureArchive} from '../build/configure-archive.mjs'
import {PROFILES} from '../core/engine.mjs'
import {TIERS} from '../core/tiers.mjs'
import {root, sha, edit} from '../core/toolkit.mjs'
import {importClosure} from '../build/build-inputs.mjs'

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
  return readFile(await ownedPath(zoneRoot, owner, join(owner, name)))
}

// one archive id's generated manifest, read only at that id's canonical generated/<id>/scratch-workspace.json & still the
// manifest its compile hashed; a moved, missing or edited one throws, so a full verification & every reuse agree
export async function readGeneratedManifest(zoneRoot, id, pointer, plan) {
  const owner = sourceRoot(zoneRoot, id), path = join(owner, 'scratch-workspace.json')
  if (typeof pointer.sourceManifest !== 'string' || resolve(zoneRoot, pointer.sourceManifest) !== path) throw new Error('The ' + id + ' source manifest is not its canonical ' + relative(zoneRoot, path))
  const bytes = await ownedPath(zoneRoot, owner, path).then(readFile, error => {
    throw new Error(error.code === 'ENOENT' ? 'The ' + id + ' generated manifest ' + path + ' is missing' : error.message)
  })
  const manifest = JSON.parse(bytes.toString('utf8'))
  if (edit.editEvidenceCanonicalSha256V1(manifest) !== plan?.manifestSha256) throw new Error('The ' + id + ' generated manifest changed after compilation')
  return {path, bytes, manifest}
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
  if (!(await readFile(path)).equals(Buffer.from(bytes))) throw new Error('certification receipt has changed')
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
  return {compiled, settings, evidence}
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
    if (!hashes.has(path)) hashes.set(path, sha(await readFile(path)))
    if (hashes.get(path) !== file.sha256) changed.push(file.path)
  }
  return changed
}

// a skip needs the same policy, all the inputs from each successful replay, & a verified final record (tools/certify/verify-final.ts)
// for exactly these pointers whose pointer file, receipts, generated manifest, final bytes & sources are all unchanged
// * a structural-only receipt (continuation skipped) never covers a request for the continuation; any other state never covers
export async function profileReplaysMatch(zoneRoot, names, latest, policySha256, {continuation = false} = {}) {
  if (latest.policySha256 !== policySha256 || !isDeepStrictEqual(latest.postCompileReplayed, names)) return false
  if (!isDeepStrictEqual(Object.keys(latest.profileVerification ?? {}).sort(), names.map(pointerId).sort())) return false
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
  const hashes = new Map()
  for (const name of names) {
    const {pointer, pointerSha256} = await readPointer(zoneRoot, pointerId(name))
    const {evidence, settings} = await readProfileInputs(zoneRoot, pointer)
    if (!isDeepStrictEqual(latest.profileReplays?.[name], evidence)) return false
    const record = latest.profileVerification[pointerId(name)]
    if (record?.status !== 'verified' || record.finalSha256 !== pointer.sha256 || record.compiledSha256 !== evidence.compiledSha256 || record.settingsReceiptSha256 !== evidence.settingsSha256) return false
    if (record.pointerSha256 !== pointerSha256) return false
    const compileBytes = await readOwnedReceipt(zoneRoot, pointer, 'compile.json')
    if (record.compileReceiptSha256 !== sha(compileBytes)) return false
    if (evidence.compact && record.compactionReceiptSha256 !== sha(await readOwnedReceipt(zoneRoot, pointer, 'compaction.json'))) return false
    if (record.sourceMapReceiptSha256 !== sha(await readOwnedReceipt(zoneRoot, pointer, 'source-map.json'))) return false
    if (pointer.zones || pointer.zonesReceiptSha256 || record.zonesReceiptSha256 || record.compareMapSha256) {
      if (!Array.isArray(pointer.zones) || !pointer.zones.length || !record.compareMapSha256) return false
      const digest = sha(await readOwnedReceipt(zoneRoot, pointer, 'zones.json'))
      if (pointer.zonesReceiptSha256 !== digest || record.zonesReceiptSha256 !== digest) return false
      if (Object.keys(record.compareMapSha256).length !== pointer.zones.length) return false
      for (const entry of pointer.zones) {
        if (entry.compare !== 'compare-' + entry.id + '.json' || record.compareMapSha256[entry.id] !== entry.compareSha256) return false
        if (entry.compareSha256 !== sha(await readOwnedReceipt(zoneRoot, pointer, entry.compare))) return false
      }
    }
    const plan = JSON.parse(compileBytes).plan
    await readGeneratedManifest(zoneRoot, pointerId(name), pointer, plan)
    const stale = [...await changedSources(pointer.sourceFiles ?? [], root, hashes), ...await changedSources(plan.sourceFiles ?? [], sourceRoot(zoneRoot, pointerId(name)), hashes), ...await changedSources(settings.sourceFiles ?? [], root, hashes)]
    if (stale.length) return false
  }
  return true
}
