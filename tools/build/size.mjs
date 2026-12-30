// tools/build/size.mjs
// attribute an archive's project.json bytes, estimate what a scratch save sends & report textures, audio, block owners
// & the asset requests a scratch.mit.edu load makes

import '../verify/entry.ts'
import {readFile,readdir} from 'node:fs/promises'
import {resolve,join} from 'node:path'
import {inflateRawSync} from 'node:zlib'
import {pathToFileURL,fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {VARIABLE_RECORD_SAVING,variableRecords,restoredKeyBytes,sentBytes,pngPixels,textureBytes} from '../core/costs.mjs'
import {receiptRoot} from '../core/archives.mjs'
import {PRESERVED_TARGETS} from '../core/engine.mjs'
import {SITE_LOAD} from '../core/limits.mjs'

// every stored or deflated entry in a zip's central directory (zip64-capable), read on demand by name
function unzipEntries(bytes) {
  let end=bytes.length-22
  while(end>=0&&(bytes.readUInt32LE(end)!==0x06054b50||end+22+bytes.readUInt16LE(end+20)!==bytes.length))end--
  if(end<0)throw new Error('Not a zip archive')
  let directory=bytes.readUInt32LE(end+16),directorySize=bytes.readUInt32LE(end+12)
  if(end>=20&&bytes.readUInt32LE(end-20)===0x07064b50) {
    const record=Number(bytes.readBigUInt64LE(end-12))
    if(bytes.readUInt32LE(record)!==0x06064b50)throw new Error('Invalid ZIP64 directory')
    directory=Number(bytes.readBigUInt64LE(record+48))
    directorySize=Number(bytes.readBigUInt64LE(record+40))
  }
  const entries=new Map(),directoryEnd=directory+directorySize
  let zipEntries=0,encodedAssetBytes=0
  for(let at=directory;at<directoryEnd;) {
    if(bytes.readUInt32LE(at)!==0x02014b50)throw new Error('Bad zip central directory entry at '+at)
    zipEntries++
    const method=bytes.readUInt16LE(at+10),nameLength=bytes.readUInt16LE(at+28),extraLen=bytes.readUInt16LE(at+30),commentLen=bytes.readUInt16LE(at+32)
    const name=bytes.toString('utf8',at+46,at+46+nameLength)
    let compSize=bytes.readUInt32LE(at+20),uncompSize=bytes.readUInt32LE(at+24),local=bytes.readUInt32LE(at+42)
    if(compSize===0xffffffff||uncompSize===0xffffffff||local===0xffffffff) {
      let field=at+46+nameLength,extraEnd=field+extraLen
      while(field+4<=extraEnd&&bytes.readUInt16LE(field)!==1)field+=4+bytes.readUInt16LE(field+2)
      if(field+4>extraEnd)throw new Error('Missing ZIP64 extra field for '+name)
      let cursor=field+4
      if(uncompSize===0xffffffff){uncompSize=Number(bytes.readBigUInt64LE(cursor));cursor+=8}
      if(compSize===0xffffffff){compSize=Number(bytes.readBigUInt64LE(cursor));cursor+=8}
      if(local===0xffffffff){local=Number(bytes.readBigUInt64LE(cursor))}
    }
    if(name!=='project.json')encodedAssetBytes+=uncompSize
    const cSize=compSize,loc=local
    entries.set(name,()=>{
      const start=loc+30+bytes.readUInt16LE(loc+26)+bytes.readUInt16LE(loc+28),data=bytes.subarray(start,start+cSize)
      if(method===0)return data
      if(method===8)return inflateRawSync(data)
      throw new Error('Unsupported zip method '+method+' for '+name)
    })
    at+=46+nameLength+extraLen+commentLen
  }
  return {entries,zipEntries,encodedAssetBytes}
}

const bytesOf=value=>Buffer.byteLength(JSON.stringify(value))

// a script is a top-level block & everything reachable through next & inputs (substacks are inputs); it is named by
// its hat's broadcast or its procedure's prototype
function scripts(target) {
  const blocks=target.blocks,result=[]
  const name=top=>{
    if(top.opcode==='procedures_definition')return 'define '+(blocks[top.inputs.custom_block?.[1]]?.mutation?.proccode??'?')
    if(top.opcode==='event_whenbroadcastreceived')return 'when I receive '+top.fields.BROADCAST_OPTION[0]
    return top.opcode
  }
  for(const [id,top] of Object.entries(blocks)) {
    if(Array.isArray(top)||!top.topLevel)continue
    const seen=new Set(),pending=[id]
    let bytes=0
    while(pending.length) {
      const at=pending.pop(),block=blocks[at]
      if(seen.has(at)||!block)continue
      seen.add(at);bytes+=bytesOf(block)
      if(Array.isArray(block))continue
      if(block.next)pending.push(block.next)
      for(const input of Object.values(block.inputs??{}))for(const part of input.slice(1))if(typeof part==='string'&&blocks[part])pending.push(part)
    }
    result.push({target:target.name,script:name(top),blocks:seen.size,bytes})
  }
  return result
}

export function sizeReport(project,diskBytes) {
  const lists=project.targets.flatMap(t=>Object.values(t.lists??{}).map(record=>({target:t.name,list:record[0],items:record[1].length,bytes:bytesOf(record)}))).sort((a,b)=>b.bytes-a.bytes)
  return {
    projectJsonBytes:diskBytes,variableRecords:variableRecords(project),restoredKeyBytes:restoredKeyBytes(project),projectJsonBytesSent:sentBytes(project,diskBytes),
    targets:project.targets.map(t=>({target:t.name,blocks:Object.keys(t.blocks).length,blockBytes:Object.values(t.blocks).reduce((n,b)=>n+bytesOf(b),0),costumes:t.costumes.length,costumeBytes:t.costumes.reduce((n,c)=>n+bytesOf(c),0)})),
    lists,
    topScripts:project.targets.flatMap(scripts).sort((a,b)=>b.bytes-a.bytes).slice(0,15),
  }
}

// every costume & sound record is one asset request at a scratch.mit.edu load, a file shared by records once per record;
// the estimate is the requests past the first burst at the sustained rate (tools/core/limits.mjs SITE_LOAD), and a site
// archive past warnRequests carries a warning
export function assetLoad(project,site,warnRequests=SITE_LOAD.warnRequests) {
  const costumes=project.targets.flatMap(t=>t.costumes),sounds=project.targets.flatMap(t=>t.sounds),requests=costumes.length+sounds.length
  const loadSeconds=Math.max(0,(requests-SITE_LOAD.burstRequests)/SITE_LOAD.requestsPerSecond)
  const warning=site&&requests>warnRequests?'site archive makes '+requests.toLocaleString('en-US')+' asset requests, past the '+warnRequests.toLocaleString('en-US')+' budget (about '+Math.round(loadSeconds)+' s to load at '+SITE_LOAD.requestsPerSecond+' a second)':null
  return {costumeRecords:costumes.length,soundRecords:sounds.length,assetRequests:requests,uniqueAssets:new Set([...costumes,...sounds].map(a=>a.md5ext)).size,loadSeconds,site,warnRequests,warning}
}

// * the groups follow the engine's target names: the sa3 donor sprites (engine/presentation/stage.py PRESERVED_TARGETS), the
// engine's S3K * sprites, the audio workers, then the zone's own art & logic; a name no rule claims lands in 'other'
const donorSprites=PRESERVED_TARGETS.map(target=>target.name)
export const targetGroup=target=>target.isStage?'Stage'
  :donorSprites.includes(target.name)?'engine donor sprites'
  :/Simulation$/.test(target.name)?'simulation'
  :/Music$/.test(target.name)?'zone music'
  :/(SFX|Boost Loop|Voice)$/.test(target.name)?'engine audio'
  :/ Terrain /.test(target.name)?'zone terrain'
  :/ (background|backdrop|sky|mural|caverns)( \d+)?$/i.test(target.name)?'zone backgrounds'
  :/ objects$/.test(target.name)?'zone objects'
  :/ (Knuckles|Water Surface|Water Effects)$/.test(target.name)?'zone Knuckles/water'
  :/^S3K /.test(target.name)?'engine sprites':'other'

// a wav's channels from its fmt chunk; a flac's from its streaminfo (the block right after 'fLaC', its channel count less
// one in bits 1-3 of byte 20); an mp3's from its first frame header's mode (3 is a single channel)
// * a flac is found by its bytes, since a turbowarp archive labels its flac sounds mp3 (tools/build/build.mjs) & older ones flac
function channels(bytes,dataFormat) {
  if(dataFormat==='flac'||bytes.toString('latin1',0,4)==='fLaC') {
    if(bytes.toString('latin1',0,4)!=='fLaC'||(bytes[4]&0x7f)!==0)throw new Error('FLAC without a streaminfo block')
    return ((bytes[20]>>1)&7)+1
  }
  if(dataFormat==='wav') {
    for(let at=12;at+8<=bytes.length;at+=8+bytes.readUInt32LE(at+4)+(bytes.readUInt32LE(at+4)&1))if(bytes.toString('latin1',at,at+4)==='fmt ')return bytes.readUInt16LE(at+10)
    throw new Error('WAV without a fmt chunk')
  }
  let at=bytes.toString('latin1',0,3)==='ID3'?10+((bytes[6]<<21)|(bytes[7]<<14)|(bytes[8]<<7)|bytes[9]):0
  while(at+3<bytes.length&&!(bytes[at]===0xff&&(bytes[at+1]&0xe0)===0xe0))at++
  return bytes[at+3]>>6===3?1:2
}

// a lazy read over the archive's entries: each asset's bytes are read once, and a missing one throws
function assetReader(entries) {
  const read=new Map()
  return md5ext=>{
    if(!read.has(md5ext)){const entry=entries.get(md5ext);if(!entry)throw new Error('Archive has no '+md5ext);read.set(md5ext,entry())}
    return read.get(md5ext)
  }
}

// a group's zeroed totals & its set of counted asset files
function emptyGroup(name) {
  return {group:name,targets:[],blocks:0,blockBytes:0,listBytes:0,costumes:0,costumeRecordBytes:0,pngBytes:0,rgbaBytes:0,textureBytes:0,sounds:0,soundRecordBytes:0,audioBytes:0,pcmBytes:0,encodedBytes:0,assets:new Set()}
}

// add a target's costumes to its group, a shared file's png bytes once; returns the target's texture bytes
function tallyCostumes(g,t,asset) {
  let targetTextures=0
  for(const c of t.costumes) {
    const bytes=asset(c.md5ext)
    g.costumes++;g.costumeRecordBytes+=bytesOf(c);g.rgbaBytes+=pngPixels(bytes,c.dataFormat)*4
    const texture=textureBytes(bytes,c)
    g.textureBytes+=texture;targetTextures+=texture
    if(!g.assets.has(c.md5ext)){g.assets.add(c.md5ext);if(c.dataFormat==='png')g.pngBytes+=bytes.length}
  }
  return targetTextures
}

// add a target's sounds to its group, a shared file's audio bytes once
function tallySounds(g,t,asset) {
  for(const sound of t.sounds) {
    const bytes=asset(sound.md5ext)
    g.sounds++;g.soundRecordBytes+=bytesOf(sound);g.encodedBytes+=bytes.length;g.pcmBytes+=Math.round(sound.sampleCount/sound.rate*48000)*channels(bytes,sound.dataFormat)*4
    if(!g.assets.has(sound.md5ext)){g.assets.add(sound.md5ext);g.audioBytes+=bytes.length}
  }
}

// a simulation script belongs to its procedure's owner, or to the game for its hats; scripts() walks it
function tallyOwners(simulations,owners) {
  const byOwner=new Map(),ownerOf=new Map(Object.entries(owners??{}).map(([id,owner])=>['define '+id.replaceAll('_',' '),owner]))
  for(const script of simulations.flatMap(scripts)) {
    const procedure=script.script.startsWith('define '),owner=procedure?ownerOf.get(script.script)??(owners?'unattributed':'no owners.json'):'game'
    if(!byOwner.has(owner))byOwner.set(owner,{owner,procedures:0,scripts:0,blocks:0,bytes:0})
    const o=byOwner.get(owner)
    if(procedure)o.procedures++;else o.scripts++
    o.blocks+=script.blocks;o.bytes+=script.bytes
  }
  return byOwner
}

// each target group's records, textures & decoded audio, and the simulation's blocks by the factory that emitted each
// procedure; owners maps a procedure id to physics, game, presentation, objects or vm. how each byte counts:
// tools/NOTES.md#groupReport
// * decoded rgba & texture bytes count every costume record, as the renderer holds a skin for each; encoded bytes count
// every sound record, as an unpackaged runtime keeps each record's own file copy beside the pcm (U-2)
export function groupReport(project,entries,owners) {
  const groups=new Map(),targetTextureBytes={},asset=assetReader(entries)
  for(const t of project.targets) {
    const name=targetGroup(t)
    if(!groups.has(name))groups.set(name,emptyGroup(name))
    const g=groups.get(name)
    g.targets.push(t.name);g.blocks+=Object.keys(t.blocks).length;g.blockBytes+=Object.values(t.blocks).reduce((n,b)=>n+bytesOf(b),0)
    g.listBytes+=Object.values(t.lists??{}).reduce((n,record)=>n+bytesOf(record),0)
    targetTextureBytes[t.name]=tallyCostumes(g,t,asset)
    tallySounds(g,t,asset)
  }
  const byOwner=tallyOwners(project.targets.filter(t=>targetGroup(t)==='simulation'),owners)
  return {groups:[...groups.values()].map(({assets,...g})=>g),targetTextureBytes,simulationOwners:[...byOwner.values()].sort((a,b)=>b.bytes-a.bytes)}
}

// a build writes owners.json & media-imports.json (which names the tier) beside its other receipts, under the first 12
// hex digits of the archive's sha-256
async function findReceipt(bytes,name) {
  const zones=fileURLToPath(new URL('../../zones/',import.meta.url)),receipt=createHash('sha256').update(bytes).digest('hex').slice(0,12)
  for(const zone of await readdir(zones)) {
    const path=join(receiptRoot(join(zones,zone),receipt),name)
    try{return {path,value:JSON.parse(await readFile(path,'utf8'))}}catch{}
  }
  return {path:null,value:null}
}

if(import.meta.url===pathToFileURL(process.argv[1]).href) {
  const [archive,...rest]=process.argv.slice(2)
  // --owners names an owners.json for an archive whose receipt has none, such as a build from before the build wrote it;
  // --warn-requests replaces the site request budget (tools/core/limits.mjs SITE_LOAD.warnRequests)
  const valued=['--owners','--warn-requests'],isValue=arg=>arg!==undefined&&!arg.startsWith('--'),valueOf=name=>rest.includes(name)?rest[rest.indexOf(name)+1]:null
  const usage='Use: size.mjs ARCHIVE.sb3 [--json] [--owners OWNERS.json] [--warn-requests N]'
  if(!archive||archive.startsWith('--')||!rest.every((arg,i)=>arg==='--json'||valued.includes(arg)&&isValue(rest[i+1])||valued.includes(rest[i-1])&&isValue(arg)))throw new Error(usage)
  const ownersPath=valueOf('--owners'),warnRequests=valueOf('--warn-requests')===null?SITE_LOAD.warnRequests:Number(valueOf('--warn-requests'))
  if(!Number.isInteger(warnRequests)||warnRequests<0)throw new Error(usage)
  const bytes=await readFile(resolve(archive)),{entries,zipEntries,encodedAssetBytes}=unzipEntries(bytes)
  if(!entries.has('project.json'))throw new Error('Archive has no project.json')
  const json=entries.get('project.json')(),project=JSON.parse(json),report=sizeReport(project,json.length)
  const found=ownersPath?{path:resolve(ownersPath),value:JSON.parse(await readFile(resolve(ownersPath),'utf8'))}:await findReceipt(bytes,'owners.json')
  const {targetTextureBytes,...grouped}=groupReport(project,entries,found.value)
  report.groups={owners:found.path,...grouped}
  report.archiveSha256=createHash('sha256').update(bytes).digest('hex')
  report.zipEntries=zipEntries
  report.encodedAssetBytes=encodedAssetBytes
  // a receipt from before the tier field names none
  report.tier=(await findReceipt(bytes,'media-imports.json')).value?.tier??null
  // * an archive w/o a receipt counts as site when it loads no extension url, as scratch.mit.edu takes none
  report.assetLoad=assetLoad(project,report.tier?report.tier==='site':!Object.keys(project.extensionURLs??{}).length,warnRequests)
  report.encodedSoundBytesResident=grouped.groups.reduce((n,g)=>n+g.encodedBytes,0)
  for(const t of report.targets)t.textureBytes=targetTextureBytes[t.target]
  if(rest.includes('--json'))console.log(JSON.stringify(report,null,2))
  else {
    const n=value=>value.toLocaleString('en-US')
    const table=(title,rows)=>{
      console.log('\n'+title)
      const widths=rows[0].map((_,i)=>Math.max(...rows.map(row=>String(row[i]).length)))
      for(const row of rows)console.log('  '+row.map((cell,i)=>i?String(cell).padStart(widths[i]):String(cell).padEnd(widths[i])).join('  '))
    }
    console.log('tier '+(report.tier??'unknown (no media-imports.json receipt)'))
    console.log('project.json '+n(report.projectJsonBytes)+' bytes on disk, '+n(report.projectJsonBytesSent)+' as sent ('+n(report.variableRecords)+' variable reporter records x '+VARIABLE_RECORD_SAVING+', '+n(report.restoredKeyBytes)+' bytes of empty block keys the editor writes back)')
    const load=report.assetLoad
    console.log('asset requests '+n(load.assetRequests)+' ('+n(load.costumeRecords)+' costume records, '+n(load.soundRecords)+' sound records; '+n(load.uniqueAssets)+' unique asset files), about '+n(Math.round(load.loadSeconds*10)/10)+' s to load on scratch.mit.edu ('+SITE_LOAD.burstRequests+' at once, then '+SITE_LOAD.requestsPerSecond+' a second)')
    if(load.warning)console.log('WARNING '+load.warning)
    const textureLabel='texture bytes (runtime: resolution 1 upscaled 2x)'
    table('targets by block bytes',[['target','blocks','block bytes','costumes','costume bytes',textureLabel],...[...report.targets].sort((a,b)=>b.blockBytes-a.blockBytes).map(t=>[t.target,n(t.blocks),n(t.blockBytes),n(t.costumes),n(t.costumeBytes),n(t.textureBytes)])])
    table('lists by bytes',[['target','list','items','bytes'],...report.lists.map(l=>[l.target,l.list,n(l.items),n(l.bytes)])])
    table('top scripts by bytes',[['target','script','blocks','bytes'],...report.topScripts.map(s=>[s.target,s.script,n(s.blocks),n(s.bytes)])])
    const {groups,simulationOwners,owners}=report.groups,keys=['blocks','blockBytes','listBytes','costumes','costumeRecordBytes','pngBytes','rgbaBytes','textureBytes','sounds','soundRecordBytes','audioBytes','pcmBytes']
    table('target groups',[['group','blocks','block bytes','list bytes','costumes','costume records','png bytes','png rgba',textureLabel,'sounds','sound records','audio bytes','pcm bytes'],...groups.map(g=>[g.group,...keys.map(key=>n(g[key]))]),['total',...keys.map(key=>n(groups.reduce((sum,g)=>sum+g[key],0)))]])
    // * each runtime keeps a decoded source per costume record beside its texture, at the texture's bytes: scratch-render
    // a silhouette colour copy in the js heap, turbowarp an ImageBitmap (resolution 2) or a 2x canvas (resolution 1)
    const textures=groups.reduce((sum,g)=>sum+g.textureBytes,0)
    console.log('\ntextures '+n(textures)+' bytes; decoded image sources '+n(textures)+' bytes (resolution 1 records x 16 per png pixel, resolution 2 x 4; scratch-render: silhouette colour copies in the js heap, turbowarp: ImageBitmaps & 2x canvases)')
    console.log('\nencoded sound bytes resident unless packaged '+n(report.encodedSoundBytesResident)+' (each sound record keeps its file beside its pcm)')
    table('simulation blocks by owner ('+(owners??'no owners.json')+')',[['owner','procedures','scripts','blocks','bytes'],...simulationOwners.map(o=>[o.owner,n(o.procedures),n(o.scripts),n(o.blocks),n(o.bytes)])])
  }
}
