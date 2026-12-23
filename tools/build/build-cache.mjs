// tools/build/build-cache.mjs
// the build's caches across runs under cache/: png frames via @scratch-agent/sb3 & each archive's last compile by its inputs

import {readFile,writeFile,mkdir,rename} from 'node:fs/promises'
import {join,dirname,resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {createRequire} from 'node:module'
import {randomBytes,createHash} from 'node:crypto'
import {toolkit} from '../core/toolkit-root.mjs'
import {COMPILE_LIMITS,ARCHIVE_LIMITS} from '../core/limits.mjs'

// load only the toolkit's media package, not all of tools/core/toolkit.mjs
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..','..'),require=createRequire(join(toolkit,'package.json'))
const media=await import(require.resolve('@scratch-agent/sb3')),sha=bytes=>createHash('sha256').update(bytes).digest('hex')
export const CACHE_ROOT=join(root,'cache')

// write a file whole or not at all: a reader never sees a partial entry, and two runs filling the same entry race harmlessly
async function atomicWrite(path,bytes) {
  await mkdir(dirname(path),{recursive:true})
  const temporary=path+'.'+process.pid+'.'+randomBytes(4).toString('hex')+'.tmp'
  await writeFile(temporary,bytes);await rename(temporary,path)
}

// prepared frames on disk under cache/frames/ via @scratch-agent/sb3's verified cache & bounded worker pool
export async function frameCache(workers) {
  const cache=await media.openPngFrameCache({cacheDir:join(CACHE_ROOT,'frames'),workers})
  return {
    identity:cache.identity,
    key:(bytesSha256,pivot,options)=>cache.key({sourceSha256:bytesSha256,pivot,...options}),
    async get(key,bytes,pivot,options) {
      const frame=await cache.get({bytes,pivot,...options},key)
      return {...frame,bytes:Buffer.from(frame.bytes.buffer,frame.bytes.byteOffset,frame.bytes.byteLength),pixelVisits:frame.costs.pixelVisits}
    },
    close:()=>cache.close(),
  }
}

// an archive's last compile, by its id under cache/compiled/<slot>/ (tools/build/build.mjs cacheSlot): the key of every input
// the compile & settings pass read, the three archives' shas & the plan, settings & any compaction receipt; the archives
// stay where the build wrote them, so a hit costs no extra disk. what the key covers: tools/NOTES.md#compileKey
// * compact enters the key only when set (a capped tier's shortened ids), so the other archives' entries stay valid
export async function compileKey({manifest,files,baseline,settings,settingsPaths,toolkit:identity,compact,editorNotes=[]}) {
  const settingsSources=await Promise.all(settingsPaths.map(async path=>[path,sha(await readFile(join(root,path)))]))
  return sha(JSON.stringify({node:process.version,zlib:process.versions.zlib,toolkit:identity,limits:COMPILE_LIMITS,archiveLimits:ARCHIVE_LIMITS,settings:settings??null,settingsSources,...(editorNotes.length?{editorNotes}:{}),...(compact?{compactIds:true}:{}),
    manifest:{...manifest,baseline:{...manifest.baseline,expectedArtifactSha256:null}},
    baseline:{projectJson:sha(baseline.toProjectJsonText()),assets:baseline.assets.map(a=>[a.path,sha(a.bytes)])},
    files:files.map(f=>[f.path,sha(f.bytes)])}))
}
const entryPath=(slot,id)=>join(CACHE_ROOT,'compiled',slot,id+'.json')
// the cached compile for key, w/ each archive's bytes read back from where the build wrote it, or null when the entry
// is for other inputs or any archive is gone or changed
export async function readCompiled(slot,id,key,pathsOf) {
  const entry=JSON.parse(await readFile(entryPath(slot,id),'utf8').catch(()=>'null'))
  if(entry?.key!==key||!entry.editor)return null
  const paths=pathsOf(entry.finalSha256),out={entry}
  for(const name of ['baseline','compiled','final']) {
    out[name]=await readFile(paths[name]).catch(()=>null)
    if(!out[name]||sha(out[name])!==entry[name+'Sha256'])return null
  }
  return out
}
export const writeCompiled=(slot,id,entry)=>atomicWrite(entryPath(slot,id),JSON.stringify(entry)+'\n')
