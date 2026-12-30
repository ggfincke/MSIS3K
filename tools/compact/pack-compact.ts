// tools/compact/pack-compact.ts
// use the shared archive writer and inspect the exact compact campaign before publication

import '../verify/entry.ts'
import {realpathSync} from 'node:fs'
import {readFile, readdir, realpath, writeFile} from 'node:fs/promises'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {checkToolkitDistribution, evaluation, ir, media, sha, toolkit as toolkitRoot, toolkitIdentity} from '../core/toolkit.mjs'
import {SITE_LOAD} from '../core/limits.mjs'
import {scratchExtensionProblems} from '../core/turbowarp-extensions.mjs'
import {createVanillaVm, loadQuietly} from '../replay/vanilla-vm.ts'

const ARCHIVE_LIMITS = media.resourceProfileV1('compact-media').archiveDefaults
const SAVE_LIMIT = 5_000_000
const ASSET_LIMIT = 10_000_000
const LIST_LIMIT = 200_000

export interface PackCompactOptions {
  directory: string
  output: string
  sdkOrigin: string
}

export async function packCompactDirectory({directory, output, sdkOrigin}: PackCompactOptions) {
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
  if (Buffer.byteLength(source) > SAVE_LIMIT) throw new Error('Compact project JSON exceeds the save limit')
  const requests = project.targets.reduce((n: number, target: any) => n + target.costumes.length + target.sounds.length, 0)
  const problems = scratchExtensionProblems(project)
  if (problems.length) throw new Error(problems.join(', '))
  // reject lists past the 200k stock Scratch ceiling
  for (const target of project.targets ?? []) {
    for (const [label, items] of Object.values<[string, unknown[]]>(target.lists ?? {})) {
      if (items.length > LIST_LIMIT) throw new Error(`${target.name} list ${label} exceeds ${LIST_LIMIT} items`)
    }
  }
  // reject ambiguous palette ids and broken references before packing the project
  const references = ir.verifyProjectIdReferences(project)
  if (references.length) throw new Error('Invalid compact project references: ' + JSON.stringify(references.slice(0, 5)))
  // reject ids the scratch or turbowarp editor toolbox reserves (incl. comments, which share short_id)
  const toolboxClashes = (project.targets ?? []).flatMap((target: any) =>
    ['blocks', 'variables', 'lists', 'broadcasts', 'comments'].flatMap((kind) =>
      Object.keys(target[kind] ?? {})
        .filter((id) => ir.RESERVED_TOOLBOX_BLOCK_IDS.has(id))
        .map((id) => `${target.name} ${kind} ${id}`)))
  if (toolboxClashes.length) throw new Error('Compact ids clash with the editor toolbox: ' + toolboxClashes.join(', '))
  const assets: {path: string, bytes: Buffer}[] = []
  for (const path of (await readdir(directory)).sort()) {
    if (path === 'project.json') continue
    const bytes = await readFile(join(directory, path))
    if (bytes.length >= ASSET_LIMIT) throw new Error(`Compact asset ${path} is ${bytes.length} bytes (limit < ${ASSET_LIMIT})`)
    assets.push({path, bytes})
  }
  const bytes = await media.packSb3(text, assets)
  // one archive admission under the compact profile serves inspection & the round trip
  const {archive: unpacked} = await media.admitSb3ForEdit(bytes, {resourceProfile: 'compact-media'})
  const inspection = await evaluation.inspectSelectedProjectFromAdmittedSb3(bytes, unpacked)
  if (!inspection.canRun || inspection.static?.counts.error > 0)
    throw new Error(JSON.stringify({issues: inspection.issues, static: inspection.static?.counts}))
  const roundTrip = await ir.roundTripAdmittedSb3(bytes, unpacked, {limits: ARCHIVE_LIMITS})
  if (!roundTrip.result.lossless || !roundTrip.result.contentExact)
    throw new Error('Compact round trip failed ' + JSON.stringify(roundTrip.result).slice(0, 1200))

  const vm = createVanillaVm()
  let freshBytes: number
  try {
    await loadQuietly(vm, bytes)
    freshBytes = Buffer.byteLength(vm.toJSON())
  } finally {
    vm.quit()
  }
  if (freshBytes > SAVE_LIMIT) throw new Error(`Stock VM saves ${freshBytes} bytes fresh`)
  const report = {
    schemaVersion: 1, sha256: sha(bytes), archiveBytes: bytes.length,
    projectBytes: Buffer.byteLength(text), projectSha256: sha(text), assetCount: assets.length,
    saveLimit: SAVE_LIMIT, headlessFreshBytes: freshBytes, stages: inspection.stages, static: inspection.static.counts,
    node: process.version, zlib: process.versions.zlib, resourceProfile: 'compact-media',
    roundTrip: roundTrip.result, toolkit,
    assetRequests: requests,
    loadWarning: requests > SITE_LOAD.warnRequests ? `Asset requests exceed ${SITE_LOAD.warnRequests}` : null,
  }
  await writeFile(output, bytes, {flag: 'wx'})
  await writeFile(output.slice(0, -4) + '.json', JSON.stringify(report, null, 2) + '\n', {flag: 'wx'})
  return report
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [, , directory, output, sdkOrigin] = process.argv
  await packCompactDirectory({directory, output, sdkOrigin})
}
