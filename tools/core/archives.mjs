// tools/core/archives.mjs
// name a manifest archive's id, its build pointer, source & receipt folders, and write & read the pointer a build leaves

import {readFile,writeFile,mkdir,realpath} from 'node:fs/promises'
import {resolve,join,dirname,relative,isAbsolute,sep} from 'node:path'
import {createHash} from 'node:crypto'

const sha=bytes=>createHash('sha256').update(bytes).digest('hex')

export const POINTER_SCHEMA=1
// one id names everything a build writes: turbowarp profiles ('turbowarp', 'turbowarp-hfr', ...) hold both acts,
// 'scratch-act1' & 'scratch-act2' one each & 'scratch-act12' both; a tier other than max & site appends its name
// ('turbowarp-laptop') & a standalone archive '-standalone' ('scratch-act12-standalone')
export const archiveId=(view,acts,tier='max',standalone=false)=>(view.name==='scratch'?view.name+'-act'+acts.join(''):view.name)+(tier==='max'||tier==='site'?'':'-'+tier)+(standalone?'-standalone':'')
// the turbowarp archive's pointer is the zone's latest-build.json, which play, observe & certify read first
export const pointerName=id=>id==='turbowarp'?'latest-build.json':'latest-'+id+'-build.json'
// a file name's archive id, or null for a file that is no build pointer
export const pointerId=name=>/^latest-(.+-)?build\.json$/.test(name)?name.slice('latest-'.length,-'-build.json'.length)||'turbowarp':null
// the typed source the build compiles from, and the receipts it writes under the first 12 hex digits of the archive's sha
export const sourceRoot=(zoneRoot,id)=>join(zoneRoot,'generated',id)
export const receiptRoot=(zoneRoot,sha12)=>join(zoneRoot,'evidence','builds',sha12)

export async function writePointer(zoneRoot,id,pointer) {
  const path=join(zoneRoot,'evidence',pointerName(id))
  await mkdir(dirname(path),{recursive:true});await writeFile(path,JSON.stringify({schemaVersion:POINTER_SCHEMA,...pointer},null,2)+'\n')
}

// a path (absolute or relative to the zone folder) under owner, itself under the zone folder, w/ no symlink below the
// zone folder: the lexical check runs before any file access & the realpath one before the caller reads; returns it resolved
export async function ownedPath(zoneRoot,owner,path) {
  if(typeof path!=='string'||!path)throw new Error('Expected a path under '+owner)
  const resolved=resolve(zoneRoot,path),local=relative(owner,resolved)
  if(local===''||local==='..'||local.startsWith('..'+sep)||isAbsolute(local))throw new Error(resolved+' sits outside '+owner)
  if(await realpath(resolved)!==join(await realpath(zoneRoot),relative(zoneRoot,resolved)))throw new Error(resolved+' resolves outside its canonical location')
  return resolved
}

// an archive's pointer, the sha of its raw bytes & the archive it names, which must sit in the zone's builds/; a pointer
// of another schema, or one whose archive moved, left builds/ or changed, throws
export async function readPointer(zoneRoot,id) {
  const name=pointerName(id),pointerPath=join(zoneRoot,'evidence',name)
  const raw=await readFile(pointerPath).catch(()=>{throw new Error('No build pointer '+pointerPath+'; build the zone first')})
  const pointer=JSON.parse(raw.toString('utf8'))
  if(pointer.schemaVersion!==POINTER_SCHEMA)throw new Error('Build pointer '+pointerPath+' has schema '+pointer.schemaVersion+', not '+POINTER_SCHEMA+'; rebuild')
  const path=await ownedPath(zoneRoot,join(zoneRoot,'builds'),pointer.destination).catch(error=>{
    throw new Error(error.code==='ENOENT'?'Archive '+resolve(zoneRoot,pointer.destination)+' of '+name+' is missing':'Archive of '+name+' is not the zone\'s own: '+error.message)
  })
  const bytes=await readFile(path).catch(()=>{throw new Error('Archive '+path+' of '+name+' is missing')})
  if(sha(bytes)!==pointer.sha256)throw new Error('Archive '+path+' differs from its pointer '+name)
  return {pointer,path,bytes,pointerSha256:sha(raw)}
}
