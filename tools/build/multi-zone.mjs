// tools/build/multi-zone.mjs
// merge the composed zones of the multi-zone project into one stage & one set of targets, w/ each zone's compare map

import {createHash} from 'node:crypto'
import {crc32} from 'node:zlib'
import {readFile,writeFile,mkdir,rm} from 'node:fs/promises'
import {join} from 'node:path'
import {execFile} from 'node:child_process'
import {promisify} from 'node:util'
import {root,ir,sha} from '../core/toolkit.mjs'
import {layoutColumns} from './layout.mjs'
import {HELD_COSTUME_TARGETS} from '../core/engine.mjs'
import {PYTHON_ENV,compositionOf} from './zone-host.mjs'

// an asset's bytes made distinct for zone copy n w/ what they decode to kept: a png gains a text chunk before IEND, an
// svg a trailing comment, a flac an n-byte padding block after its streaminfo (taking its last-block flag) & a pcm wav
// flips the low bit of its nth sample from the end, so its chunks stay as they are
// * a flac is found by its bytes, since a turbowarp archive labels its flac sounds mp3 (tools/build/build.mjs)
function distinct(bytes,dataFormat,n) {
  const note=Buffer.from('zone copy '+n)
  if(dataFormat==='png') {
    const data=Buffer.concat([Buffer.from('Comment\0'),note]),type=Buffer.from('tEXt'),chunk=Buffer.alloc(12+data.length)
    chunk.writeUInt32BE(data.length,0);type.copy(chunk,4);data.copy(chunk,8);chunk.writeUInt32BE(crc32(Buffer.concat([type,data])),8+data.length)
    return Buffer.concat([bytes.subarray(0,bytes.length-12),chunk,bytes.subarray(bytes.length-12)])
  }
  if(dataFormat==='svg')return Buffer.concat([bytes,Buffer.from('\n<!-- '+note+' -->\n')])
  if(dataFormat==='flac'||bytes.toString('latin1',0,4)==='fLaC') {
    if(bytes.toString('latin1',0,4)!=='fLaC'||(bytes[4]&0x7f)!==0)throw new Error('A zone copy needs a flac w/ a streaminfo block')
    const head=Buffer.from(bytes.subarray(0,42)),padding=Buffer.alloc(4+n)
    padding[0]=(head[4]&0x80)|1;padding.writeUIntBE(n,1,3);head[4]&=0x7f
    return Buffer.concat([head,padding,bytes.subarray(42)])
  }
  if(dataFormat==='wav') {
    const view=Buffer.from(bytes),bits=view.readUInt16LE(34)
    let at=12
    while(at+8<=view.length&&view.toString('ascii',at,at+4)!=='data')at+=8+view.readUInt32LE(at+4)+(view.readUInt32LE(at+4)&1)
    if(view.toString('ascii',12,16)!=='fmt '||at+8>view.length||bits%8)throw new Error('A zone copy needs a pcm wav w/ a data chunk')
    const width=bits/8,samples=view.readUInt32LE(at+4)/width
    if(samples<n)throw new Error('A zone copy\'s wav holds fewer samples than its copy number')
    view[at+8+(samples-n)*width]^=1
    return view
  }
  throw new Error('A zone copy cannot make a '+dataFormat+' asset distinct')
}

// the costume names each sprite a later zone numbers by (engine/presentation/stage.py HELD_COSTUME_TARGETS) holds after
// parts, the zones composed so far in the project's order: the first zone's, then each next zone's that the earlier lack
export function heldCostumes(parts) {
  return Object.fromEntries(HELD_COSTUME_TARGETS.map(name=>[name,[...new Set(parts.flatMap(part=>part.baseline.json.targets.find(t=>t.name===name)?.costumes.map(c=>c.name)??[]))]]))
}

// a json value as a content-addressed module file under dir, {path (from dir), sha256}, each written once (written)
async function writeModule(dir,written,value) {
  const bytes=Buffer.from(JSON.stringify(value)),sha256=sha(bytes),path='modules/'+sha256+'.json'
  if(!written.has(sha256)){written.add(sha256);await writeFile(join(dir,path),bytes)}
  return {path,sha256}
}
async function readModule(dir,{path,sha256}) {
  const bytes=await readFile(join(dir,path))
  if(sha(bytes)!==sha256)throw new Error('tools/build/multi_zone.py output changed '+path)
  return JSON.parse(bytes.toString('utf8'))
}

// send only layout changes, preserving the insertion order used by the definition digest
const placementKeys=new Set(['editorCommentWorkspace','editorCommentSize','editorAnchoredWorkspace'])
const layoutOf=definitions=>definitions.map(d=>[d.scripts??[],d.procedures??[]].map(entries=>entries.map(entry=>
  [entry.file.workspace??null,Object.fromEntries(Object.entries(entry).filter(([key])=>placementKeys.has(key)))])))

// a merged baseline target (tools/build/multi_zone.py TargetSource): a copy of a part's target record w/ the media it lists
// & its final name & layer order
function targetOf(parts,{part,target,costumes,sounds,...named}) {
  const copy=value=>JSON.parse(JSON.stringify(value))
  const media=(kind,refs)=>refs.map(ref=>ref&&Object.assign(copy(parts[ref[0]].baseline.json.targets[ref[1]][kind][ref[2]]),ref.length>3?{name:ref[3]}:{}))
  const record=copy(parts[part].baseline.json.targets[target])
  if(costumes)record.costumes=media('costumes',costumes)
  if(sounds)record.sounds=media('sounds',sounds)
  return Object.assign(record,named)
}

// parts are the zones in the project's order & extra the project's own sprite (the zone pick); the merge runs in python
// (tools/build/multi_zone.py merge_zones, its files in dir), while node keeps what touches the built archive. part shape &
// the split: tools/NOTES.md#merge_zones
// * no definitions cross as json: python rebuilds each zone's from its composition & node's layout (sha-checked), and
// returns the merged ones as module files & the targets as references into the parts' records
export async function mergeZones({parts,extra,native=false},dir) {
  const input=join(dir,'merge-input.json'),output=join(dir,'merged.json'),written=new Set()
  await rm(join(dir,'modules'),{recursive:true,force:true})
  await mkdir(join(dir,'modules'),{recursive:true})
  const write=value=>writeModule(dir,written,value)
  const inputParts=await Promise.all(parts.map(async ({zone,baseline,definitions,simulation,compactTargets})=>({
    zone,simulation,compactTargets,composition:compositionOf(definitions),layout:await write(layoutOf(definitions)),
    definitions:definitions.map(d=>sha(Buffer.from(JSON.stringify(d)))),targets:await Promise.all(baseline.json.targets.map(write))})))
  await writeFile(input,JSON.stringify({parts:inputParts,extra:await write(extra.target)}))
  try{await promisify(execFile)('uv',['run','tools/build/multi_zone.py','--input',input,'--out',output],{cwd:root,env:PYTHON_ENV})}
  catch(error){throw new Error('tools/build/multi_zone.py --input '+input+' failed: '+(error.stderr?.toString().trim()||error.message))}
  const merged=JSON.parse(await readFile(output,'utf8')),definitions=await Promise.all(merged.definitions.map(entry=>readModule(dir,entry)))
  for(const {target,entries} of merged.placements) {
    const definition=definitions[target]
    const placed=new Set(entries.map(([category,i])=>definition[category][i]))
    const retained=[...definition.scripts,...definition.procedures].filter(entry=>!placed.has(entry))
    layoutColumns([[...placed]],retained,{native})
  }
  // a zone copy (tools/build/build.mjs --replicate: zone.source the zone it copies, zone.copy its number from 2) stands in for a
  // distinct zone: each asset of its own sprites that no other source zone holds (the zone's own art & music) ships w/
  // bytes of its own, while one every source zone holds (the engine's) stays one file, as a real zone's would
  const holders=new Map(),copies=new Map()
  for(const part of parts)for(const asset of part.baseline.assets) {
    if(!holders.has(asset.path))holders.set(asset.path,{asset,sources:new Set()})
    holders.get(asset.path).sources.add(part.zone.source??part.zone.id)
  }
  const copied=(part,raw)=>{
    if(!part?.zone.copy)return raw
    const record=entry=>{
      const held=holders.get(entry.md5ext)
      if(held.sources.size>1)return entry
      const key=part.zone.copy+'/'+entry.md5ext
      if(!copies.has(key)) {
        const bytes=distinct(held.asset.bytes,entry.dataFormat,part.zone.copy),assetId=createHash('md5').update(bytes).digest('hex')
        copies.set(key,{path:assetId+'.'+entry.dataFormat,bytes})
      }
      const path=copies.get(key).path
      return {...entry,assetId:path.slice(0,path.indexOf('.')),md5ext:path}
    }
    return {...raw,costumes:raw.costumes.map(record),sounds:raw.sounds.map(record)}
  }
  // the baseline: merge_zones' targets (the first zone's stage, then the sprites in layer order) w/ every part's assets,
  // the first of each path, & the copies' own
  const targets=merged.targets.map((source,i)=>copied(parts[merged.targetParts[i]],targetOf(parts,source)))
  const assets=new Map()
  for(const part of parts)for(const asset of part.baseline.assets)if(!assets.has(asset.path))assets.set(asset.path,asset)
  for(const asset of copies.values())assets.set(asset.path,asset)
  const baseline=ir.ProjectIR.fromProjectJson({...parts[0].baseline.json,targets},[...assets.values()])
  baseline.addSprite(extra.target.name,{visible:false,layerOrder:targets.length})
  return {baseline,definitions,shared:merged.shared,costumes:merged.costumes,renamed:merged.renamed,compare:merged.compare,compactTargets:merged.compactTargets,owners:merged.owners}
}
