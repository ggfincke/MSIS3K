// tools/gate/archive-reuse.test.ts
// synthetic isolated tests for incremental profile reuse, certification closure & hardened baseline freezing

import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {existsSync, readFileSync, readdirSync} from 'node:fs'
import {copyFile, mkdir, mkdtemp, readFile, realpath, rm, symlink, writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {dirname, join, resolve} from 'node:path'
import test, {type TestContext} from 'node:test'
import {fileURLToPath} from 'node:url'
import {POINTER_SCHEMA, archiveId, pointerName, receiptRoot, sourceRoot, writePointer} from '../core/archives.mjs'
import {PROFILES} from '../core/engine.mjs'
import {COMPILE_LIMITS} from '../core/limits.mjs'
import {TIERS} from '../core/tiers.mjs'
import {
  assertFullFreezeZones,
  certificationClosureProblem,
  certifyArgs,
  freezeBaseline,
  inspectBuild,
  requiresContinuation,
  type InspectDeps,
} from './archive-reuse.ts'

type Json = Record<string, any>
const sha = (value: string | Uint8Array) => createHash('sha256').update(value).digest('hex')
const canonical = (value: unknown) => Buffer.from(JSON.stringify(value, null, 2) + '\n')
const toolsDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const TOOLKIT = {head: 'tk-a', dirtyDigest: null, distSha256: sha('dist'), sdkSha256: sha('sdk'), packages: {}}
const POLICY = sha('cert-policy-v1')
const SETTINGS_PATHS = ['tools/build/project-settings.mjs']

type ProfileSeed = {profile: string; acts: number[]; tier?: string; standalone?: boolean}
type SeedOptions = {
  zone: string
  archives: ProfileSeed[]
  heldZones?: string[]
  continuation?: 'verified' | 'skipped'
  writeCert?: boolean
}

async function seedZone(root: string, opts: SeedOptions) {
  const {zone, archives, heldZones, continuation = 'skipped', writeCert = true} = opts
  const zoneRoot = join(root, 'zones', zone)
  const manifestPath = join(zoneRoot, 'manifest.json')
  const manifest: Json = {
    id: zone,
    name: zone,
    archives,
    ...(heldZones ? {zones: heldZones.map(id => ({id}))} : {}),
  }
  await mkdir(join(zoneRoot, 'builds'), {recursive: true})
  await mkdir(join(zoneRoot, 'evidence'), {recursive: true})
  await writeFile(manifestPath, canonical(manifest))

  const settingsFile = join(root, SETTINGS_PATHS[0])
  await mkdir(dirname(settingsFile), {recursive: true})
  if (!existsSync(settingsFile)) await writeFile(settingsFile, '// synthetic settings\n')
  const settingsSrcBytes = await readFile(settingsFile)

  const requiredInputPaths = ['zones/' + zone + '/manifest.json']
  for (const held of heldZones ?? []) {
    const heldManifest = join(root, 'zones', held, 'manifest.json')
    if (!existsSync(heldManifest)) {
      await mkdir(dirname(heldManifest), {recursive: true})
      await writeFile(heldManifest, canonical({id: held, name: held, archives: [{profile: 'turbowarp', acts: [1, 2], tier: 'max'}]}))
    }
    requiredInputPaths.push('zones/' + held + '/manifest.json')
  }
  const sourceFiles = await Promise.all(requiredInputPaths.map(async path => {
    const bytes = await readFile(join(root, path))
    return {path, sha256: sha(bytes), byteLength: bytes.length}
  }))

  const toolchain = {node: process.version}
  const runId = sha(JSON.stringify({sourceFiles, toolkit: TOOLKIT, toolchain}))
  const ids: string[] = []
  const profileVerification: Record<string, Json> = {}
  const profileReplays: Record<string, Json> = {}
  const receiptsById: Record<string, {pointer: Json; finalBytes: Buffer; compiledSha: string; compileBytes: Buffer; settingsBytes: Buffer; manifestBytes: Buffer}> = {}

  for (const item of archives) {
    const tier = item.tier ?? 'max', standalone = Boolean(item.standalone)
    const view = (PROFILES as Record<string, Json>)[item.profile]
    const id = archiveId(view, item.acts, tier, standalone)
    ids.push(id)

    const srcDir = sourceRoot(zoneRoot, id)
    await mkdir(join(srcDir, 'scripts'), {recursive: true})
    const baselineBytes = Buffer.from('baseline-' + zone + '-' + id)
    const scriptRel = 'scripts/main.json', scriptBytes = Buffer.from('{"id":"main"}\n')
    await writeFile(join(srcDir, 'baseline.sb3'), baselineBytes)
    await writeFile(join(srcDir, scriptRel), scriptBytes)

    const wsManifest: Json = {
      schemaVersion: 2,
      baseline: {kind: 'selectedProject', path: 'baseline.sb3', expectedArtifactSha256: sha(baselineBytes)},
      targets: [{id: 'stage', kind: 'stage', name: 'Stage', scripts: [{id: 'main', path: scriptRel}], procedures: []}],
      assets: [],
      runtimeTargets: [view.runtimeTarget],
      scenarios: [],
      assertions: [],
      output: {path: zone + '-' + id + '.sb3'},
    }
    const wsBytes = canonical(wsManifest)
    const wsPath = join(srcDir, 'scratch-workspace.json')
    await writeFile(wsPath, wsBytes)

    const compiledBytes = Buffer.from('compiled-' + zone + '-' + id)
    const compiledSha = sha(compiledBytes)
    const compact = Boolean((TIERS as Record<string, Json>)[tier].hostLimits.projectJsonSentBytes)
    const postSettingsBytes = Buffer.from('settings-out-' + zone + '-' + id)
    const finalBytes = compact ? Buffer.from('compacted-' + zone + '-' + id) : postSettingsBytes
    const finalSha = sha(finalBytes)

    const dest = join(zoneRoot, 'builds', zone + '-' + id + '-' + finalSha.slice(0, 12) + '.sb3')
    await writeFile(dest, finalBytes)
    const recDir = receiptRoot(zoneRoot, finalSha.slice(0, 12))
    await mkdir(recDir, {recursive: true})
    const compiledPath = join(recDir, 'compiled.sb3')
    await writeFile(compiledPath, compiledBytes)

    const plan: Json = {
      schemaVersion: 2,
      manifestSha256: sha(JSON.stringify(wsManifest)),
      baselineArtifactSha256: sha(baselineBytes),
      candidateSha256: compiledSha,
      planSha256: sha('plan-' + zone + '-' + id),
      limits: {...COMPILE_LIMITS},
      costs: {scriptRoots: 1},
      sourceFiles: [
        {path: 'baseline.sb3', sha256: sha(baselineBytes), byteLength: baselineBytes.length},
        {path: scriptRel, sha256: sha(scriptBytes), byteLength: scriptBytes.length},
      ],
    }
    const compileBytes = canonical({sha256: compiledSha, destination: compiledPath, plan})
    await writeFile(join(recDir, 'compile.json'), compileBytes)

    const settingsObj: Json = {
      inputSha256: compiledSha,
      inputByteLength: compiledBytes.length,
      outputSha256: sha(postSettingsBytes),
      outputByteLength: postSettingsBytes.length,
      settings: view.settings,
      sourceFiles: [{path: SETTINGS_PATHS[0], sha256: sha(settingsSrcBytes), byteLength: settingsSrcBytes.length}],
      editorNotes: [],
    }
    const settingsBytes = canonical(settingsObj)
    await writeFile(join(recDir, 'settings.json'), settingsBytes)

    const upload = {projectJsonBytesSent: 100, largestAsset: {bytes: 50}}
    let compactionSha: string | null = null
    if (compact) {
      const compactionBytes = canonical({inputSha256: sha(postSettingsBytes), outputSha256: finalSha})
      compactionSha = sha(compactionBytes)
      await writeFile(join(recDir, 'compaction.json'), compactionBytes)
      await writeFile(join(recDir, 'upload.json'), canonical(upload))
    }

    const sourceMapBytes = canonical({
      schemaVersion: 1,
      kind: 'scratch-workspace-source-map',
      planSha256: plan.planSha256,
      candidateSha256: compiledSha,
      finalSha256: finalSha,
      entries: [{targetIndex: 0, blockId: 'b1', ownerKind: 'script', logicalId: 'main'}],
    })
    await writeFile(join(recDir, 'source-map.json'), sourceMapBytes)
    for (const extra of ['media-imports.json', 'objects.json', 'audio.json', 'owners.json']) {
      await writeFile(join(recDir, extra), canonical(extra === 'media-imports.json' ? {tier, preserved: [], imports: []} : {ok: true}))
    }

    let pointerExtra: Json = {}
    let zonesReceiptSha: string | null = null
    let compareMapSha256: Record<string, string> | null = null
    if (heldZones) {
      compareMapSha256 = {}
      const zonesEntries: Json[] = []
      const renamed: Record<string, Json> = {}
      for (const [index, held] of heldZones.entries()) {
        const cmpFile = 'compare-' + held + '.json'
        const cmpBytes = canonical({targets: {}})
        await writeFile(join(recDir, cmpFile), cmpBytes)
        compareMapSha256[held] = sha(cmpBytes)
        renamed[held] = {}
        zonesEntries.push({
          id: held,
          index: index + 1,
          preset: {s3k_zone_index: index + 1},
          compare: cmpFile,
          compareSha256: sha(cmpBytes),
          compareByteLength: cmpBytes.length,
        })
      }
      const zonesObj = {
        zone,
        archiveId: id,
        profile: view.name,
        acts: item.acts,
        tier,
        finalSha256: finalSha,
        zones: zonesEntries,
        shared: [],
        renamed,
        costumes: {},
      }
      const zonesBytes = canonical(zonesObj)
      await writeFile(join(recDir, 'zones.json'), zonesBytes)
      zonesReceiptSha = sha(zonesBytes)
      pointerExtra = {zones: zonesEntries, zonesReceiptSha256: zonesReceiptSha}
    }

    const pointerBody: Json = {
      status: 'compiled; play verification pending',
      profile: view.name,
      acts: item.acts,
      tier,
      buildRunId: runId,
      toolkit: TOOLKIT,
      toolchain,
      ...(compact ? {upload} : {}),
      destination: dest,
      sha256: finalSha,
      byteLength: finalBytes.length,
      compiled: {destination: compiledPath, sha256: compiledSha},
      sourceManifest: wsPath,
      sourceFiles,
      receiptRoot: recDir,
      settings: view.settings,
      ...pointerExtra,
    }
    await writePointer(zoneRoot, id, pointerBody)
    const pointerRaw = await readFile(join(zoneRoot, 'evidence', pointerName(id)))

    profileReplays[pointerName(id)] = {
      profile: view.name,
      tier,
      compact,
      compiledSha256: compiledSha,
      settingsSha256: sha(settingsBytes),
      finalSha256: finalSha,
    }
    profileVerification[id] = {
      role: 'final',
      id,
      status: 'verified',
      problems: [],
      profile: view.name,
      tier,
      acts: item.acts,
      pointerSha256: sha(pointerRaw),
      finalSha256: finalSha,
      byteLength: finalBytes.length,
      compiledSha256: compiledSha,
      compileReceiptSha256: sha(compileBytes),
      settingsReceiptSha256: sha(settingsBytes),
      compactionReceiptSha256: compactionSha,
      sourceMapReceiptSha256: sha(sourceMapBytes),
      zonesReceiptSha256: zonesReceiptSha,
      compareMapSha256,
    }
    receiptsById[id] = {pointer: {schemaVersion: POINTER_SCHEMA, ...pointerBody}, finalBytes, compiledSha, compileBytes, settingsBytes, manifestBytes: wsBytes}
  }

  let certRunRoot: string | null = null
  let exportPath: string | null = null
  if (writeCert) {
    const tw = receiptsById.turbowarp
    certRunRoot = join(zoneRoot, 'evidence', 'certification-synthetic')
    await mkdir(join(certRunRoot, 'typed-source'), {recursive: true})
    exportPath = join(zoneRoot, 'builds', zone + '-turbowarp-structural-' + tw.pointer.sha256.slice(0, 12) + '.sb3')
    await writeFile(exportPath, tw.finalBytes)
    const admissionPath = join(certRunRoot, 'admission.json')
    const roundtripPath = join(certRunRoot, 'roundtrip.json')
    await writeFile(admissionPath, canonical({sha256: tw.pointer.sha256}))
    await writeFile(roundtripPath, canonical({inputArchiveSha256: tw.pointer.sha256, lossless: true, contentExact: true}))
    for (const [dir, base, entries] of [
      ['maintained-source', root, tw.pointer.sourceFiles],
      ['typed-source', sourceRoot(zoneRoot, 'turbowarp'), JSON.parse(tw.compileBytes.toString()).plan.sourceFiles],
      ['settings-source', root, JSON.parse(tw.settingsBytes.toString()).sourceFiles],
    ] as const) {
      for (const {path} of entries) {
        const target = join(certRunRoot, dir, path)
        await mkdir(dirname(target), {recursive: true})
        await copyFile(join(base, path), target)
      }
    }
    await writeFile(join(certRunRoot, 'origin-build.json'), canonical(tw.pointer))
    await writeFile(join(certRunRoot, 'origin-compile.json'), tw.compileBytes)
    await writeFile(join(certRunRoot, 'origin-settings.json'), tw.settingsBytes)
    await writeFile(join(certRunRoot, 'settings-replay.json'), canonical({matched: true, outputSha256: tw.pointer.sha256}))
    await writeFile(join(certRunRoot, 'typed-source', 'scratch-workspace.json'), tw.manifestBytes)
    for (const id of ids) await writeFile(join(certRunRoot, 'final-' + id + '.json'), canonical(profileVerification[id]))

    const cert: Json = {
      schemaVersion: 2,
      status: 'structurally-certified',
      runRoot: certRunRoot,
      buildRunId: runId,
      policySha256: POLICY,
      toolkitIdentity: TOOLKIT,
      sourceFrozen: true,
      destination: exportPath,
      hashes: {
        compiled: tw.compiledSha,
        settingsReceipt: sha(tw.settingsBytes),
        compileReceipt: sha(tw.compileBytes),
        finalArchive: tw.pointer.sha256,
        typedManifest: sha(tw.manifestBytes),
      },
      admission: {passed: true, path: admissionPath, sha256: tw.pointer.sha256},
      roundtrip: {passed: true, path: roundtripPath, contentExact: true},
      postCompileReplayed: ids.map(pointerName).sort(),
      profileReplays,
      profileVerification,
      continuation,
      authoringSmoke: continuation === 'verified' ? {status: 'passed', artifactSha256: tw.pointer.sha256} : {status: 'skipped'},
      ...(continuation === 'verified' ? {evaluation: {disposition: 'accepted'}, replay: {disposition: 'matched', candidateSha256: tw.pointer.sha256}} : {}),
    }
    const certBytes = canonical(cert)
    await writeFile(join(certRunRoot, 'receipt.json'), certBytes)
    await writeFile(join(zoneRoot, 'evidence', 'latest-certification.json'), certBytes)
  }

  return {zoneRoot, ids, runId, receiptsById, certRunRoot, exportPath}
}

function makeDeps(root: string, runIds: Record<string, string>, overrides: Partial<InspectDeps> = {}): Partial<InspectDeps> {
  return {
    root,
    zoneBuildRunId: async zone => {
      if (!(zone in runIds)) throw new Error('No runId for ' + zone)
      return runIds[zone]
    },
    readToolkitIdentity: async () => TOOLKIT,
    certificationPolicyHash: async () => POLICY,
    checkCertificationReceipt: async (zoneRoot, latest, bytes) => {
      const retained = await readFile(join(latest.runRoot, 'receipt.json'))
      if (!retained.equals(bytes)) throw new Error('certification receipt has changed')
      return join(latest.runRoot, 'receipt.json')
    },
    profileReplaysMatch: async (_zoneRoot, names, latest, policy, opts) => {
      if (latest.policySha256 !== policy) return false
      if (JSON.stringify(latest.postCompileReplayed) !== JSON.stringify(names)) return false
      if (opts?.continuation && latest.continuation !== 'verified') return false
      return true
    },
    canonicalManifestSha256: manifest => sha(JSON.stringify(manifest)),
    settingsSourcePaths: SETTINGS_PATHS,
    ...overrides,
  }
}

test('inspectBuild validates per-profile hashes, manifests, compile evidence, compact receipts & compare maps incrementally', async t => {
  const root = await mkdtemp(join(tmpdir(), 'msis3-reuse-'))
  t.after(() => rm(root, {recursive: true, force: true}))

  const hydro = await seedZone(root, {
    zone: 'hydrocity',
    archives: [
      {profile: 'turbowarp', acts: [1, 2], tier: 'max'},
      {profile: 'turbowarpHfr', acts: [1, 2], tier: 'max'},
      {profile: 'scratch', acts: [1], tier: 'site'},
    ],
  })
  const deps = makeDeps(root, {hydrocity: hydro.runId})

  // complete valid zone reuses every profile & certification
  assert.deepEqual(await inspectBuild('hydrocity', hydro.ids, {deps}), {missing: [], kept: hydro.runId, certified: true})

  const frozen = join(hydro.certRunRoot!, 'typed-source', 'scripts/main.json')
  const retained = await readFile(frozen)
  await writeFile(frozen, '{}')
  assert.equal((await inspectBuild('hydrocity', hydro.ids, {deps})).certified, false)
  await writeFile(frozen, retained)
  const map = join(hydro.receiptsById.turbowarp.pointer.receiptRoot, 'source-map.json')
  const mapBytes = await readFile(map)
  const changed = JSON.parse(mapBytes.toString())
  changed.entries[0].logicalId = 'other'
  await writeFile(map, canonical(changed))
  assert.deepEqual((await inspectBuild('hydrocity', hydro.ids, {deps})).missing, ['turbowarp'])
  await writeFile(map, mapBytes)

  // corrupting one profile's generated source invalidates only that profile
  const hfrScript = join(sourceRoot(hydro.zoneRoot, 'turbowarp-hfr'), 'scripts', 'main.json')
  const origScript = await readFile(hfrScript)
  await writeFile(hfrScript, '{"id":"tampered"}\n')
  assert.deepEqual(await inspectBuild('hydrocity', hydro.ids, {deps}), {missing: ['turbowarp-hfr'], kept: null, certified: false})
  // subset query for unaffected turbowarp keeps turbowarp, but zone certification is still false while hfr is corrupt
  assert.deepEqual(await inspectBuild('hydrocity', ['turbowarp'], {deps}), {missing: [], kept: hydro.runId, certified: false})
  await writeFile(hfrScript, origScript)

  // corrupting generated manifest invalidates only that profile
  const hfrManifest = join(sourceRoot(hydro.zoneRoot, 'turbowarp-hfr'), 'scratch-workspace.json')
  const origManifest = await readFile(hfrManifest)
  await writeFile(hfrManifest, '{not-json')
  assert.deepEqual(await inspectBuild('hydrocity', hydro.ids, {deps}), {missing: ['turbowarp-hfr'], kept: null, certified: false})
  await writeFile(hfrManifest, origManifest)

  // corrupting compact tier's compaction.json invalidates only scratch-act1
  const scratchReceiptDir = hydro.receiptsById['scratch-act1'].pointer.receiptRoot
  const compactionPath = join(scratchReceiptDir, 'compaction.json')
  const origCompaction = await readFile(compactionPath)
  await rm(compactionPath)
  assert.deepEqual(await inspectBuild('hydrocity', hydro.ids, {deps}), {missing: ['scratch-act1'], kept: null, certified: false})
  await writeFile(compactionPath, origCompaction)

  // corrupting compile evidence (compiled.sb3) invalidates only that profile
  const hfrCompiled = hydro.receiptsById['turbowarp-hfr'].pointer.compiled.destination
  const origCompiled = await readFile(hfrCompiled)
  await writeFile(hfrCompiled, 'corrupt-compiled')
  assert.deepEqual(await inspectBuild('hydrocity', hydro.ids, {deps}), {missing: ['turbowarp-hfr'], kept: null, certified: false})
  await writeFile(hfrCompiled, origCompiled)

  // symlink escape in generated baseline is rejected
  const outsideFile = join(root, 'outside-baseline.sb3')
  const hfrBaseline = join(sourceRoot(hydro.zoneRoot, 'turbowarp-hfr'), 'baseline.sb3')
  const origBaseline = await readFile(hfrBaseline)
  await writeFile(outsideFile, origBaseline)
  await rm(hfrBaseline)
  await symlink(outsideFile, hfrBaseline)
  assert.deepEqual(await inspectBuild('hydrocity', hydro.ids, {deps}), {missing: ['turbowarp-hfr'], kept: null, certified: false})
  await rm(hfrBaseline)
  await writeFile(hfrBaseline, origBaseline)

  // multi zone validates zones.json & compare-<held>.json comparison maps
  const multi = await seedZone(root, {
    zone: 'multi',
    heldZones: ['hydrocity'],
    archives: [{profile: 'turbowarp', acts: [1, 2], tier: 'max'}],
  })
  const multiDeps = makeDeps(root, {hydrocity: hydro.runId, multi: multi.runId})
  assert.deepEqual(await inspectBuild('multi', multi.ids, {deps: multiDeps}), {missing: [], kept: multi.runId, certified: true})

  const comparePath = join(multi.receiptsById.turbowarp.pointer.receiptRoot, 'compare-hydrocity.json')
  await writeFile(comparePath, '{"targets":{"a":"b"}}\n')
  assert.deepEqual(await inspectBuild('multi', multi.ids, {deps: multiDeps}), {missing: ['turbowarp'], kept: null, certified: false})
})

test('inspectBuild propagates raw pin errors instead of swallowing them into a rebuild', async t => {
  const root = await mkdtemp(join(tmpdir(), 'msis3-pin-'))
  t.after(() => rm(root, {recursive: true, force: true}))
  const hydro = await seedZone(root, {zone: 'hydrocity', archives: [{profile: 'turbowarp', acts: [1, 2], tier: 'max'}]})
  const deps = makeDeps(root, {}, {
    zoneBuildRunId: async () => { throw new Error('Asset intake changed reference/hydrocity/raw.png') },
  })
  await assert.rejects(inspectBuild('hydrocity', hydro.ids, {deps}), /Asset intake changed reference\/hydrocity\/raw\.png/)
})

test('certification reuse checks full receipt closure, structural export digest & IceCap continuation', async t => {
  const root = await mkdtemp(join(tmpdir(), 'msis3-cert-'))
  t.after(() => rm(root, {recursive: true, force: true}))

  assert.equal(requiresContinuation('icecap'), true)
  assert.equal(requiresContinuation('hydrocity'), false)
  assert.deepEqual(certifyArgs('icecap'), ['tools/certify/certify.mjs', '--zone', 'icecap', '--force', '--continuation'])
  assert.deepEqual(certifyArgs('hydrocity'), ['tools/certify/certify.mjs', '--zone', 'hydrocity', '--force'])

  // IceCap without continuation cannot reuse certification on first run
  const icecap = await seedZone(root, {
    zone: 'icecap',
    archives: [{profile: 'turbowarp', acts: [1, 2], tier: 'max'}],
    continuation: 'skipped',
  })
  const iceDeps = makeDeps(root, {icecap: icecap.runId})
  assert.deepEqual(await inspectBuild('icecap', icecap.ids, {deps: iceDeps}), {missing: [], kept: icecap.runId, certified: false})

  // IceCap with verified continuation reuses both build & certification
  const iceVerified = await seedZone(root, {
    zone: 'icecap',
    archives: [{profile: 'turbowarp', acts: [1, 2], tier: 'max'}],
    continuation: 'verified',
  })
  const iceVerifiedDeps = makeDeps(root, {icecap: iceVerified.runId})
  assert.deepEqual(await inspectBuild('icecap', iceVerified.ids, {deps: iceVerifiedDeps}), {missing: [], kept: iceVerified.runId, certified: true})

  // tampering or deleting the structural export invalidates certification reuse
  const origExport = await readFile(iceVerified.exportPath!)
  await writeFile(iceVerified.exportPath!, 'wrong-export-bytes')
  assert.deepEqual(await inspectBuild('icecap', iceVerified.ids, {deps: iceVerifiedDeps}), {missing: [], kept: iceVerified.runId, certified: false})
  const certBytes = await readFile(join(iceVerified.zoneRoot, 'evidence', 'latest-certification.json'))
  const certJson = JSON.parse(certBytes.toString('utf8'))
  assert.match((await certificationClosureProblem('icecap', certJson, certBytes, {deps: iceVerifiedDeps}))!, /structural export digest differs/)
  await writeFile(iceVerified.exportPath!, origExport)

  // deleting a retained run artifact (roundtrip.json) invalidates certification reuse
  const rtPath = join(iceVerified.certRunRoot!, 'roundtrip.json')
  const origRt = await readFile(rtPath)
  await rm(rtPath)
  assert.deepEqual(await inspectBuild('icecap', iceVerified.ids, {deps: iceVerifiedDeps}), {missing: [], kept: iceVerified.runId, certified: false})
  await writeFile(rtPath, origRt)

  // toolkit mismatch reports exact prefix for structuralVerdict
  const tkProblem = await certificationClosureProblem('icecap', certJson, certBytes, {
    deps: makeDeps(root, {icecap: iceVerified.runId}, {readToolkitIdentity: async () => ({...TOOLKIT, head: 'tk-other'})}),
  })
  assert.equal(tkProblem, 'certified under another toolkit (head)')
})

test('freezeBaseline enforces all-project list including multi, pre/post checks, atomic sealing & interruption recovery', async t => {
  const root = await mkdtemp(join(tmpdir(), 'msis3-freeze-hardening-'))
  t.after(() => rm(root, {recursive: true, force: true}))

  const hydro = await seedZone(root, {zone: 'hydrocity', archives: [{profile: 'turbowarp', acts: [1, 2], tier: 'max'}]})
  const multi = await seedZone(root, {zone: 'multi', heldZones: ['hydrocity'], archives: [{profile: 'turbowarp', acts: [1, 2], tier: 'max'}]})
  const requiredZones = ['hydrocity', 'multi']

  // partial freeze omitting multi is refused
  assert.throws(() => assertFullFreezeZones(['hydrocity'], requiredZones), /all project zones including multi.*missing: multi/)
  assert.throws(() => assertFullFreezeZones(['hydrocity', 'hydrocity', 'multi'], requiredZones), /Duplicate freeze zone/)

  const idsOf = (zone: string) => zone === 'hydrocity' ? hydro.ids : multi.ids
  const pick = async (_src: string, zone: string, id: string) => {
    const p = JSON.parse(await readFile(join(root, 'zones', zone, 'evidence', pointerName(id)), 'utf8'))
    return {path: p.destination, sha256: p.sha256, runId: p.buildRunId, id}
  }
  const structuralOf = async (zone: string, picked: Record<string, any>) => {
    const cert = JSON.parse(await readFile(join(root, 'zones', zone, 'evidence', 'latest-certification.json'), 'utf8'))
    return Object.fromEntries(Object.keys(picked).map(id => [id, {
      receipt: join(cert.runRoot, 'receipt.json'),
      finalSha256: cert.profileVerification[id].finalSha256,
      compiledSha256: cert.profileVerification[id].compiledSha256,
    }]))
  }
  const runIds: Record<string, string> = {hydrocity: hydro.runId, multi: multi.runId}
  const baseOpts = (dir: string, extraDeps: Partial<InspectDeps> = {}) => ({
    dir,
    root,
    zones: ['hydrocity', 'multi'],
    requiredZones,
    idsOf,
    buildZones: async () => ({hydrocity: {failed: null, kept: hydro.runId, reused: true}, multi: {failed: null, kept: multi.runId, reused: true}}),
    pick,
    structuralOf,
    timing: () => 'reused',
    git: (...argv: string[]) => argv[0] === 'rev-parse' ? 'deadbeef' : '',
    deps: makeDeps(root, runIds, extraDeps),
    log: () => {},
    errorLog: () => {},
  })

  // pre-freeze raw pin error aborts before buildZones runs & leaves no shas.txt
  let built = false
  const pinDir = join(root, 'freeze-pin')
  await assert.rejects(freezeBaseline({
    ...baseOpts(pinDir, {zoneBuildRunId: async () => { throw new Error('Conflicting catalog pins for sprite.png') }}),
    buildZones: async () => { built = true; return {} },
  }), /Conflicting catalog pins/)
  assert.equal(built, false)
  assert.equal(existsSync(join(pinDir, 'shas.txt')), false)

  // post-build input drift aborts before sealing shas.txt
  const driftDir = join(root, 'freeze-drift')
  let calls = 0
  await assert.rejects(freezeBaseline(baseOpts(driftDir, {
    zoneBuildRunId: async zone => (++calls > 2 && zone === 'multi') ? sha('changed-mid-freeze') : runIds[zone],
  })), /Build inputs for multi changed during freeze \(post-build\)/)
  assert.equal(existsSync(join(driftDir, 'shas.txt')), false)
  assert.equal(existsSync(join(driftDir, '.freeze.lock')), false)

  // live-PID lock refuses concurrent freeze
  const lockDir = join(root, 'freeze-locked')
  await mkdir(lockDir, {recursive: true})
  await writeFile(join(lockDir, '.freeze.lock'), JSON.stringify({pid: process.pid}) + '\n')
  await assert.rejects(freezeBaseline(baseOpts(lockDir)), /Another freeze .* is already running/)

  // an unsealed attempt must never delete or replace preexisting evidence
  const failedDir = join(root, 'freeze-incomplete')
  await mkdir(join(failedDir, 'archives'), {recursive: true})
  const evidence = join(failedDir, 'archives', 'stale-junk.sb3')
  await writeFile(evidence, 'junk')
  await assert.rejects(freezeBaseline(baseOpts(failedDir)), /occupied/)
  assert.equal(await readFile(evidence, 'utf8'), 'junk')
  const resumeDir = join(root, 'freeze-resume')
  const sealed = await freezeBaseline(baseOpts(resumeDir))
  assert.equal(sealed.count, 2)
  assert.equal(existsSync(join(resumeDir, 'shas.txt')), true)
  assert.equal(existsSync(join(resumeDir, 'working-inputs.json')), true)
  assert.equal(existsSync(join(resumeDir, '.freeze.lock')), false)
  assert.equal(readdirSync(resumeDir).some(name => name.startsWith('.')), false)
  assert.equal(readdirSync(join(resumeDir, 'archives')).includes('stale-junk.sb3'), false)
  assert.equal(readdirSync(join(resumeDir, 'archives')).length, 2)

  // second freeze against sealed baseline is refused
  await assert.rejects(freezeBaseline(baseOpts(resumeDir)), /shas\.txt exists; a baseline is frozen once/)
})

test('gate.mjs owned region builds missing profiles sequentially, certifies IceCap with --continuation & enforces full freeze', async t => {
  const root = await realpath(await mkdtemp(join(tmpdir(), 'msis3-gate-freeze-')))
  t.after(() => rm(root, {recursive: true, force: true}))
  for (const dir of ['tools/verify', 'tools/gate', 'tools/core', 'tools/replay', 'tools/build', 'tools/certify']) {
    await mkdir(join(root, dir), {recursive: true})
  }
  await copyFile(join(toolsDir, 'gate', 'gate.mjs'), join(root, 'tools', 'gate', 'gate.mjs'))
  await copyFile(join(toolsDir, 'gate', 'archive-reuse.ts'), join(root, 'tools', 'gate', 'archive-reuse.ts'))
  for (const rel of [
    'gate/gate-verification.ts', 'gate/gate-policy.mjs',
    'replay/observe-core.mjs', 'replay/tape.mjs', 'core/toolkit-root.mjs',
    'core/engine.mjs', 'core/tiers.mjs', 'core/limits.mjs', 'core/archives.mjs',
  ]) {
    await symlink(join(toolsDir, rel), join(root, 'tools', rel))
  }
  // stub entry.ts (no queue), toolkit, project-settings, build-inputs, certification-profile, build.mjs & certify.mjs
  await writeFile(join(root, 'tools', 'verify', 'entry.ts'), 'export {}\n')
  await writeFile(join(root, 'tools', 'core', 'toolkit.mjs'), `import {createHash} from 'node:crypto'
export const root = ${JSON.stringify(root)}
export const sha = b => createHash('sha256').update(b).digest('hex')
export const readIdentity = async () => (${JSON.stringify(TOOLKIT)})
export const edit = {editEvidenceCanonicalSha256V1: m => sha(JSON.stringify(m))}
export const checkToolkitDistribution = async () => ({})
`)
  await writeFile(join(root, 'tools', 'build', 'project-settings.mjs'), `export const SETTINGS_SOURCE_PATHS = ${JSON.stringify(SETTINGS_PATHS)}\n`)
  await writeFile(join(root, 'tools', 'build', 'build-inputs.mjs'), `import {readFileSync} from 'node:fs'
export const zoneBuildRunId = async zone => {
  const state = JSON.parse(readFileSync(${JSON.stringify(join(root, 'state.json'))}, 'utf8'))
  if (state.pinError) throw new Error(state.pinError)
  return state.runIds[zone]
}
`)
  await writeFile(join(root, 'tools', 'certify', 'certification-profile.mjs'), `import {readFile} from 'node:fs/promises'
import {join} from 'node:path'
export const certificationPolicyHash = async () => ${JSON.stringify(POLICY)}
export const checkCertificationReceipt = async (_z, latest, bytes) => {
  const retained = await readFile(join(latest.runRoot, 'receipt.json'))
  if (!retained.equals(bytes)) throw new Error('certification receipt has changed')
  return join(latest.runRoot, 'receipt.json')
}
export const profileReplaysMatch = async (_z, names, latest, policy, opts) =>
  latest.policySha256 === policy && JSON.stringify(latest.postCompileReplayed) === JSON.stringify(names) && (!opts?.continuation || latest.continuation === 'verified')
`)

  const icecap = await seedZone(root, {
    zone: 'icecap',
    archives: [
      {profile: 'turbowarp', acts: [1, 2], tier: 'max'},
      {profile: 'turbowarpHfr', acts: [1, 2], tier: 'max'},
    ],
    continuation: 'skipped',
  })
  const multi = await seedZone(root, {
    zone: 'multi',
    heldZones: ['icecap'],
    archives: [{profile: 'turbowarp', acts: [1, 2], tier: 'max'}],
  })
  // remove both icecap pointers so both missing profiles rebuild individually sequentially before certification
  const twPointer = join(icecap.zoneRoot, 'evidence', pointerName('turbowarp'))
  const hfrPointer = join(icecap.zoneRoot, 'evidence', pointerName('turbowarp-hfr'))
  const savedTwPointer = await readFile(twPointer)
  const savedHfrPointer = await readFile(hfrPointer)
  await rm(twPointer)
  await rm(hfrPointer)
  const callsLog = join(root, 'calls.ndjson')

  await writeFile(join(root, 'tools', 'build', 'build.mjs'), `import {appendFileSync, writeFileSync} from 'node:fs'
appendFileSync(${JSON.stringify(callsLog)}, JSON.stringify({tool: 'build', argv: process.argv.slice(2)}) + '\\n')
if (process.env.TEST_FAIL_FIRST_PROFILE === '1' && process.argv.includes('turbowarp')) {
  console.error('Error: synthetic profile build failure')
  process.exit(1)
}
if (process.argv.includes('turbowarp')) writeFileSync(${JSON.stringify(twPointer)}, ${JSON.stringify(savedTwPointer.toString('utf8'))})
if (process.argv.includes('turbowarp-hfr')) writeFileSync(${JSON.stringify(hfrPointer)}, ${JSON.stringify(savedHfrPointer.toString('utf8'))})
`)
  await writeFile(join(root, 'tools', 'certify', 'certify.mjs'), `import {appendFileSync, readFileSync, writeFileSync} from 'node:fs'
import {join} from 'node:path'
appendFileSync(${JSON.stringify(callsLog)}, JSON.stringify({tool: 'certify', argv: process.argv.slice(2)}) + '\\n')
const zone = process.argv[process.argv.indexOf('--zone') + 1]
if (zone === 'icecap' && process.argv.includes('--continuation')) {
  const latestPath = join(${JSON.stringify(root)}, 'zones', 'icecap', 'evidence', 'latest-certification.json')
  const cert = JSON.parse(readFileSync(latestPath, 'utf8'))
  cert.continuation = 'verified'
  cert.authoringSmoke = {status: 'passed', artifactSha256: cert.hashes.finalArchive}
  cert.evaluation = {disposition: 'accepted'}
  cert.replay = {disposition: 'matched', candidateSha256: cert.hashes.finalArchive}
  const bytes = JSON.stringify(cert, null, 2) + '\\n'
  writeFileSync(join(cert.runRoot, 'receipt.json'), bytes)
  writeFileSync(latestPath, bytes)
}
`)
  await writeFile(join(root, 'state.json'), JSON.stringify({runIds: {icecap: icecap.runId, multi: multi.runId}}))

  // init minimal git repo so gate --freeze can read HEAD & status
  spawnSync('git', ['init'], {cwd: root})
  spawnSync('git', ['config', 'user.email', 'test@localhost'], {cwd: root})
  spawnSync('git', ['config', 'user.name', 'Test'], {cwd: root})
  await writeFile(join(root, 'README.md'), 'test\n')
  spawnSync('git', ['add', 'README.md'], {cwd: root})
  spawnSync('git', ['commit', '-m', 'init'], {cwd: root})

  // partial freeze omitting multi fails closed
  const partial = spawnSync(process.execPath, [join(root, 'tools', 'gate', 'gate.mjs'), '--freeze', join(root, 'out-partial'), '--zones', 'icecap'], {cwd: root, encoding: 'utf8'})
  assert.notEqual(partial.status, 0)
  assert.match(partial.stderr, /Freeze requires all project zones including multi/)
  assert.equal(existsSync(join(root, 'out-partial', 'shas.txt')), false)

  // if first profile build fails, stop immediately without building remaining profiles or certifying incomplete zone
  await writeFile(callsLog, '')
  const failedProfile = spawnSync(process.execPath, [join(root, 'tools', 'gate', 'gate.mjs'), '--freeze', join(root, 'out-fail-profile'), '--zones', 'icecap,multi'], {
    cwd: root,
    encoding: 'utf8',
    env: {...process.env, TEST_FAIL_FIRST_PROFILE: '1'},
  })
  assert.notEqual(failedProfile.status, 0)
  assert.deepEqual(readFileSync(callsLog, 'utf8').trim().split('\n').map(line => JSON.parse(line)), [
    {tool: 'build', argv: ['--zone', 'icecap', '--archive', 'turbowarp']},
  ])
  assert.equal(existsSync(join(root, 'out-fail-profile', 'shas.txt')), false)

  // raw pin error is never swallowed into a rebuild
  await writeFile(callsLog, '')
  await writeFile(join(root, 'state.json'), JSON.stringify({pinError: 'Asset intake changed reference/icecap/art.png', runIds: {icecap: icecap.runId, multi: multi.runId}}))
  const pinFailed = spawnSync(process.execPath, [join(root, 'tools', 'gate', 'gate.mjs'), '--freeze', join(root, 'out-pin'), '--zones', 'icecap,multi'], {cwd: root, encoding: 'utf8'})
  assert.notEqual(pinFailed.status, 0)
  assert.match(pinFailed.stderr, /Asset intake changed reference\/icecap\/art\.png/)
  assert.equal(readFileSync(callsLog, 'utf8').trim(), '')
  assert.equal(existsSync(join(root, 'out-pin', 'shas.txt')), false)
  await writeFile(join(root, 'state.json'), JSON.stringify({runIds: {icecap: icecap.runId, multi: multi.runId}}))

  // full freeze with explicit list rebuilds missing profiles individually sequentially, certifies icecap w/ --continuation & reuses multi
  await writeFile(callsLog, '')
  const full = spawnSync(process.execPath, [join(root, 'tools', 'gate', 'gate.mjs'), '--freeze', join(root, 'out-full'), '--zones', 'icecap,multi'], {cwd: root, encoding: 'utf8'})
  assert.equal(full.status, 0, full.stdout + full.stderr)
  const calls = readFileSync(callsLog, 'utf8').trim().split('\n').map(line => JSON.parse(line))
  assert.deepEqual(calls, [
    {tool: 'build', argv: ['--zone', 'icecap', '--archive', 'turbowarp']},
    {tool: 'build', argv: ['--zone', 'icecap', '--archive', 'turbowarp-hfr']},
    {tool: 'certify', argv: ['--zone', 'icecap', '--force', '--continuation']},
  ])
  assert.equal(existsSync(join(root, 'out-full', 'shas.txt')), true)

  // second freeze into a fresh dir reuses icecap continuation certification with zero build/certify calls
  await writeFile(callsLog, '')
  const second = spawnSync(process.execPath, [join(root, 'tools', 'gate', 'gate.mjs'), '--freeze', join(root, 'out-second'), '--zones', 'icecap,multi'], {cwd: root, encoding: 'utf8'})
  assert.equal(second.status, 0, second.stdout + second.stderr)
  assert.equal(readFileSync(callsLog, 'utf8').trim(), '')
})
