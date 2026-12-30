// tools/verify/sk-inputs.ts
// bind scoped browser and replay runs to the campaign inputs actually used by the build

import {execFileSync} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {join, resolve} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {toolkit} from '../core/toolkit-root.mjs'
import {extensionResources} from '../core/turbowarp-extensions.mjs'
import {verifyOfflineExport} from '../play/offline-bundle.ts'
import {artifactDigest} from './case-proof.ts'
import {hashFile} from './batch.ts'

const root = resolve(import.meta.dirname,'../..')
const json = (path:string) => JSON.parse(readFileSync(path,'utf8'))

export const SK_PLAYER = ['sk-selection','sk-restart','sk-codes','sk-controls','sk-audio','sk-handoff','sk-load-retry','sk-offline-retry']
export const SK_STOCK = ['sk-stock-characters','sk-stock-gameplay','sk-stock-routes','sk-save-reopen','sk-editor-graph']

export function assertSkCatalog(suite:string, campaign:unknown, ids:string[]) {
  const expected = suite==='scratch' ? SK_STOCK : SK_PLAYER
  if (campaign!=='sk' || !isDeepStrictEqual(ids.toSorted(),expected.toSorted())) throw Error('Unexpected &K case catalog')
}

type Extensions = Awaited<ReturnType<typeof extensionResources>>

async function checkOffline(path:string, extensions:Extensions) {
  const {profile,archiveSha256} = await verifyOfflineExport(path,{extensions})
  if (!['turbowarp','turbowarp-hfr'].includes(profile))
    throw Error('Expected a complete &K offline player')
  return {profile, archive:archiveSha256}
}

async function checkExport(dir:string, extensions:Extensions) {
  const {verifyHfrSources} = await import('../export/export-hfr.ts')
  return verifyHfrSources(dir,extensions)
}

// standalone player checks may use local builds. the integrated gate also verifies both certifications
async function checkPlayerBuild(profile:string, archive:string) {
  const {inspectBuild} = await import('../gate/archive-reuse.ts')
  const {pointerName} = await import('../core/archives.mjs')
  const build = await inspectBuild('multi',[profile])
  if (!build.kept || build.missing.length) throw Error('Missing or stale campaign build for '+profile)
  const pointer = json(join(root,'zones/multi/evidence',pointerName(profile)))
  if (pointer.sha256!==archive || pointer.buildRunId!==build.kept || pointer.profile!==profile)
    throw Error('Player differs from the current campaign build')
}

export async function skInputs(scope:string, suite:string, paths:Record<string,string|undefined>) {
  const assets = JSON.parse(execFileSync('uv',['run','--no-project','--offline','--no-cache','--python','3.14',
    'python','-B','-m','tools.verify.sk_inputs',scope,suite],{cwd:root,encoding:'utf8',
    env:{...process.env,PYTHONPATH:join(toolkit,'python'),PYTHONNOUSERSITE:'1'}}))
  const resources:Record<string,string> = {}
  const stock = suite==='scratch'
  const modules = stock ? ['scratch-blocks/dist','scratch-audio/dist.js',
    ...['scratch-vm','scratch-render','scratch-storage','scratch-svg-renderer'].map(name=>'@scratch/'+name+'/dist/web')]
    : ['@turbowarp/scaffolding/dist/scaffolding-min.js']
  for (const name of modules) resources[name] = await artifactDigest(join(toolkit,'node_modules',name))
  for (const name of ['assets.lock.json','engine/maps.json','engine/constants.json','tools/build/map-budget.ts',
    'tools/assets/catalog.py','tools/assets/evidence.py','tools/assets/library.py','tools/verify/sk_inputs.py',
    'tools/verify/sk-inputs.ts']) resources[name] = await hashFile(join(root,name))
  let archive:string|undefined
  if (stock) {
    if (!paths.manifest || !paths.compact) throw Error('Missing compact archive or receipt')
    const receipt = json(paths.manifest)
    archive = await hashFile(paths.compact)
    if (receipt.sha256!==archive || !isDeepStrictEqual(assets.sources,receipt.sources) ||
        receipt.prototype!==(scope!=='scratch-sk') || receipt.campaign!=='sk') throw Error('Stale &K compact receipt')
  } else {
    const extensions = await extensionResources()
    for (const entry of extensions) resources[entry.file] = entry.sha256
    resources.handoff = await hashFile(join(root,'zones/multi/tapes/lbz2-ending-into-mhz1.json'))
    let profile = 'turbowarp-hfr'
    if (paths.export) archive = await checkExport(paths.export,extensions)
    if (paths.offline) {
      const offline = await checkOffline(paths.offline,extensions)
      if (archive && (offline.archive!==archive || offline.profile!==profile)) throw Error('Offline player and campaign differ')
      archive = offline.archive
      profile = offline.profile
    }
    if (suite==='player' && archive) await checkPlayerBuild(profile,archive)
  }
  return {assets,resources,archive}
}
