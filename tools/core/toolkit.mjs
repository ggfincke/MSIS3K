// tools/core/toolkit.mjs
// load the installed workbench without editing its checkout or dependencies, & name the exact toolkit state it loads

import {createRequire} from 'node:module'
import {resolve,dirname,relative,join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {execFileSync} from 'node:child_process'
import {readdir,readFile} from 'node:fs/promises'
import {readFileSync} from 'node:fs'
import {toolkit,pythonEnv} from './toolkit-root.mjs'

export const root = resolve(dirname(fileURLToPath(import.meta.url)),'..','..')
export {toolkit}
// main's squash of #11 shares the exact source tree w/ the pre-squash branch head, so a checkout at or past either loads
const pin = JSON.parse(readFileSync(resolve(root,'tools','core','toolkit-pin.json'),'utf8'))
const supportedBase = [pin.commit,pin.equivalentCommit].some(commit => {
  try {
    const git = (...args) => execFileSync('git',['-C',toolkit,...args],{stdio:['ignore','pipe','ignore']})
    if(git('rev-parse',commit+'^{tree}').toString().trim()!==pin.baseTree)return false
    git('merge-base','--is-ancestor',commit,'HEAD')
    return true
  } catch {return false}
})
if(!supportedBase)throw new Error('Missing toolkit base '+pin.baseTree+' at '+toolkit+': check out Agentic Scratch '+pin.commit+' (or '+pin.equivalentCommit+') or a descendant (tools/core/toolkit-pin.json)')
const require = createRequire(resolve(toolkit,'package.json'))
const ENTRY_POINTS = ['@scratch-agent/ir','@scratch-agent/ir/edit','@scratch-agent/ir/authoring','@scratch-agent/sb3'].map(name => require.resolve(name))
export const ir = await import(ENTRY_POINTS[0])
export const edit = await import(ENTRY_POINTS[1])
export const authoring = await import(ENTRY_POINTS[2])
export const media = await import(ENTRY_POINTS[3])
export const evaluation = await import(require.resolve('@scratch-agent/eval'))
export const sha = bytes => createHash('sha256').update(bytes).digest('hex')

// descendants of a supported commit can still drop APIs used by the build or the final verifier
const required = {
  ir: ['ProjectIR','RESERVED_TOOLBOX_BLOCK_IDS','compactProjectIds','roundTripAdmittedSb3'],
  edit: ['applyCommentOperationV1','canonicalProcedureSignatureV1','commentMapStateV1',
    'editEvidenceCanonicalSha256V1','targetEntityEvidenceSetV1'],
  authoring: ['WORKSPACE_EDITOR_SOURCE_PATH_V2','compileScratchWorkspaceV2','remapWorkspaceSourceMapV2',
    'resolveWorkspaceBuildLimitsV2','workspaceArchiveLimitsV2','workspaceBuildLimitTablesV2','workspaceEditAdmissionLimitsV2'],
  media: ['AssetPipelineJobV2','FLAC_ENCODE_FLAGS_V1','TURBOWARP_EXTENSION_ALLOWLIST_V1','admitSb3ForEdit',
    'chargePngBatchBudget','encodeVerifiedFlacV1','foldStereoPcm16ToMonoWav','getFlacEncoderVersionV1',
    'isDualMonoPcm16','loadPinnedExtensionScriptsV1','openPngFrameCache','packSb3','readStereoPcm16Wav',
    'readWavChunks','readSb3','scanStrictJson','resourceProfileV1','unpackSb3'],
  evaluation: ['inspectSelectedProjectFromAdmittedSb3'],
}
const missing = Object.entries({ir,edit,authoring,media,evaluation}).flatMap(([name,api]) =>
  required[name].filter(key => api[key] == null).map(key => name+'.'+key))
if (missing.length) throw new Error('Missing toolkit exports at '+toolkit+': '+missing.join(', ')+' (rebuild '+pin.commit+')')

// the packages the harness borrows from the toolkit's node_modules beside the entry points: the bundler, browser & zip
// reader the play, observe & capacity pages use, the png codec, turbowarp's player, scratch-vm's source & tsx
// (certify's authoring cli)
const BORROWED = ['esbuild','playwright','playwright-core','jszip','pngjs','@turbowarp/scaffolding','@scratch/scratch-vm','tsx']
// the toolkit's own packages the harness loads: the entry points' two & the two the cli (scripts/authoring/cli.ts)
// imports; the identity covers these & every toolkit package they depend on
const LOADED = ['@scratch-agent/ir','@scratch-agent/sb3','@scratch-agent/edit','@scratch-agent/eval','@scratch-agent/mcp']
const SCOPE = '@scratch-agent/'

// a hash of each .js file of the dist directories by toolkit-relative path, byte length & bytes, in path order; the
// build-history files beside them (.tsbuildinfo, maps, declarations) differ between machines for one commit
async function distHash(dists) {
  const files = (await Promise.all(dists.map(async dist => (await readdir(dist,{recursive:true,withFileTypes:true})).filter(entry => entry.isFile() && entry.name.endsWith('.js')).map(entry => relative(toolkit,join(entry.parentPath,entry.name)))))).flat().sort()
  const dist = createHash('sha256')
  for (const path of files) {
    const bytes = await readFile(join(toolkit,path))
    dist.update(path+'\0'+bytes.length+'\0').update(bytes)
  }
  return dist.digest('hex')
}

// the toolkit state the harness loads: the checkout's commit, a digest of its uncommitted edits (null when clean), a hash
// of the built dist files & the other loaded packages' versions; read once per process, a failed read retried
// how each digest is taken: tools/NOTES.md#toolkitIdentity
let identity
export const toolkitIdentity = () => identity ??= readIdentity().catch(error => { identity = null; throw error })
// verify the distribution before accepting a cache entry or starting an expensive composition
export async function checkToolkitDistribution() {
  const doctor=join(toolkit,'scripts/tools/doctor.ts')
  const result=execFileSync(process.execPath,['--import','tsx',doctor,'--json'],{cwd:toolkit,env:pythonEnv,encoding:'utf8'})
  return JSON.parse(result)
}

async function clientIdentity() {
  const names=['pyproject.toml','uv.lock','package-lock.json','node_modules/.package-lock.json']
  const python=join(toolkit,'python/scratch_agent')
  const entries=await readdir(python,{recursive:true,withFileTypes:true})
  for(const entry of entries)if(entry.isFile() && /\.(py|typed|json)$/.test(entry.name))
    names.push(relative(toolkit,join(entry.parentPath,entry.name)))
  const digest=createHash('sha256')
  for(const name of names.sort()) {
    const bytes=await readFile(join(toolkit,name))
    digest.update(name+'\0'+bytes.length+'\0').update(bytes)
  }
  return digest.digest('hex')
}

export async function readIdentity() {
  const git = (...args) => execFileSync('git',['-C',toolkit,...args],{maxBuffer:1<<30})
  const head = git('rev-parse','HEAD').toString().trim()
  const status = git('status','--porcelain').toString()
  let dirtyDigest = null
  if (status !== '') {
    const untracked = git('ls-files','--others','--exclude-standard','-z').toString().split('\0').filter(Boolean).sort()
    const dirty = createHash('sha256').update(git('diff','--binary','HEAD'))
    for (const path of untracked) {
      const bytes = await readFile(join(toolkit,path))
      dirty.update(path+'\0'+bytes.length+'\0').update(bytes)
    }
    dirtyDigest = dirty.digest('hex')
  }
  // a package's manifest from its own folder under node_modules, where npm's workspaces hoist every one (an exports map
  // may hide it from require)
  const packageJson = async name => JSON.parse(await readFile(join(toolkit,'node_modules',name,'package.json'),'utf8'))
  // walk the loaded toolkit packages' dependencies: a toolkit package adds its dist, the top directory holding its main
  // entry, & its own dependencies; any other is pinned by version
  const dists = new Map(),outside = new Set(BORROWED)
  for (const queue = [...LOADED]; queue.length;) {
    const name = queue.shift()
    if (dists.has(name)) continue
    const manifest = await packageJson(name)
    dists.set(name,join(toolkit,'node_modules',name,manifest.main.replace(/^\.\//,'').split('/')[0]))
    for (const dependency of Object.keys(manifest.dependencies ?? {})) if (dependency.startsWith(SCOPE)) queue.push(dependency); else outside.add(dependency)
  }
  const packages = Object.fromEntries(await Promise.all([...outside].sort().map(async name => [name,(await packageJson(name)).version])))
  return {head,dirtyDigest,distSha256:await distHash([...dists.values()]),sdkSha256:await clientIdentity(),packages}
}
