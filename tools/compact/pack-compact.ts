// tools/compact/pack-compact.ts
// use the shared archive writer and inspect the exact compact campaign before publication

import '../verify/entry.ts'
import {readFile, readdir, realpath, writeFile} from 'node:fs/promises'
import {join} from 'node:path'
import {checkToolkitDistribution, evaluation, ir, media, sha, toolkit as toolkitRoot, toolkitIdentity} from '../core/toolkit.mjs'
import {scratchExtensionProblems} from '../core/turbowarp-extensions.mjs'
import {createVanillaVm, loadQuietly} from '../replay/vanilla-vm.ts'

const ARCHIVE_LIMITS = media.resourceProfileV1('compact-media').archiveDefaults
const [, , directory, output, sdkOrigin] = process.argv
if (!directory || !output?.endsWith('.sb3') || !sdkOrigin)
  throw new Error('Expected a staging directory, an .sb3 path and the Python serializer origin')
// the python serializer must be the client of the toolkit this process loads & stamps
const expectedOrigin = await realpath(join(toolkitRoot, 'python', 'scratch_agent', '__init__.py'))
if (sdkOrigin !== expectedOrigin) throw new Error(`Serialized with scratch_agent from ${sdkOrigin}, expected ${expectedOrigin}`)
await checkToolkitDistribution()
if (typeof ir.verifyProjectIdReferences !== 'function') throw new Error('The compact packer requires ir.verifyProjectIdReferences')
const toolkit = await toolkitIdentity()
const source = await readFile(join(directory, 'project.json'), 'utf8')
const project = JSON.parse(source)
const text = JSON.stringify(project)
if (text !== source) throw new Error('Serialize compact sources with JS number and property ordering')
const problems = scratchExtensionProblems(project)
if (problems.length) throw new Error(problems.join(', '))
// reject ambiguous palette ids and broken references before packing the project
const references = ir.verifyProjectIdReferences(project)
if (references.length) throw new Error('Invalid compact project references: ' + JSON.stringify(references.slice(0, 5)))
// reject ids the scratch or turbowarp editor toolbox reserves (incl. comments, which share short_id)
const toolboxClashes = (project.targets ?? []).flatMap((target) =>
  ['blocks', 'variables', 'lists', 'broadcasts', 'comments'].flatMap((kind) =>
    Object.keys(target[kind] ?? {})
      .filter((id) => ir.RESERVED_TOOLBOX_BLOCK_IDS.has(id))
      .map((id) => `${target.name} ${kind} ${id}`)))
if (toolboxClashes.length) throw new Error('Compact ids clash with the editor toolbox: ' + toolboxClashes.join(', '))
const assets = []
for (const path of (await readdir(directory)).sort()) {
  if (path === 'project.json') continue
  assets.push({path, bytes: await readFile(join(directory, path))})
}
const bytes = await media.packSb3(text, assets)
// one archive admission under the compact profile serves inspection & the round trip
const {archive: unpacked} = await media.admitSb3ForEdit(bytes, {resourceProfile: 'compact-media'})
const inspection = await evaluation.inspectSelectedProjectFromAdmittedSb3(bytes, unpacked)
if (!inspection.canRun || inspection.static?.counts.error > 0)
  throw new Error(JSON.stringify({issues: inspection.issues, static: inspection.static?.counts}))
const roundTrip = await ir.roundTripAdmittedSb3(bytes, unpacked, {limits: ARCHIVE_LIMITS})
if (!roundTrip.result.lossless || !roundTrip.result.contentExact) throw new Error('Compact round trip failed ' + JSON.stringify(roundTrip.result).slice(0,1200))

const vm = createVanillaVm()
let freshBytes
try {
  await loadQuietly(vm, bytes)
  freshBytes = Buffer.byteLength(vm.toJSON())
} finally {
  vm.quit()
}
const saveLimit = 5_000_000
if (Buffer.byteLength(text) > saveLimit) throw new Error("Compact project JSON exceeds the save limit")
if (freshBytes > saveLimit) throw new Error(`Stock VM saves ${freshBytes} bytes fresh`)
const report = {
  schemaVersion: 1, sha256: sha(bytes), archiveBytes: bytes.length,
  projectBytes: Buffer.byteLength(text), projectSha256: sha(text), assetCount: assets.length,
  saveLimit, headlessFreshBytes: freshBytes, stages: inspection.stages, static: inspection.static.counts,
  node: process.version, zlib: process.versions.zlib, resourceProfile: 'compact-media',
  roundTrip: roundTrip.result, toolkit,
}
await writeFile(output, bytes, {flag: 'wx'})
await writeFile(output.slice(0, -4) + '.json', JSON.stringify(report, null, 2) + '\n', {flag: 'wx'})
