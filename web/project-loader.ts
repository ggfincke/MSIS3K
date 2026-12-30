// web/project-loader.ts
// load a game archive into the vm w/o its costume queue, the slowest part of its own loader

import {inflate as run,inflateInit2} from 'pako/lib/zlib/inflate.js'
import ZStream from 'pako/lib/zlib/zstream.js'
import {openArchive,type Archive,type Inflate} from './archive-reader.ts'
import {zoneOfCostume} from './art-owners.ts'
import {createArtStore,type CostumeSource} from './art-store.ts'
import {shareCompileNames} from './compile-names.ts'
import {zones} from './maps.ts'
import type {Pace} from './pace.ts'
import {createZoneArt,type Blank,type ZoneArt} from './zone-art.ts'

type ArtStore = ReturnType<typeof createArtStore>

const FINISH = 4, STREAM_END = 1
interface Art {
  sources:CostumeSource[]
  // the vm's costume records, in order. their images come in later
  costumes:any[]
  current:number
  // the zone each costume comes in w/, in the same order
  zones:number[]
  maps?:Uint8Array
  // the vm's sprite, once there is one
  sprite:any
}
// the held position a sprite belongs to, or 0 for one the game can't start without
export type Owner = (target:any)=>number

export const inflate:Inflate=(packed,size,wrapped)=>{
  const stream=new ZStream(), output=new Uint8Array(size)
  inflateInit2(stream,wrapped ? 15 : -15)
  Object.assign(stream,{input:packed,next_in:0,avail_in:packed.length,output,next_out:0,avail_out:size})
  if(run(stream,FINISH)!==STREAM_END||stream.avail_in||stream.avail_out) throw Error('Damaged data')
  return output
}

// each mask holds maps on which the condition could take that branch. an unknown input can
// do either, so e.g. "active and map 3" can fail even on map 3
type Branches = [yes:number,no:number]
function conditionMaps(blocks:any,id:string,all:number,seen=new Set<string>()):Branches {
  const unknown:Branches=[all,all]
  // generated reporters are trees. bound the walk for cyclic or oversized inputs
  if(typeof id!=='string'||seen.has(id)||seen.size>=64) return unknown
  seen.add(id)
  const {opcode,inputs}=blocks[id]??{}
  if(!inputs) return unknown
  if(opcode==='operator_not') {
    const [yes,no]=conditionMaps(blocks,inputs.OPERAND?.[1],all,seen)
    return [no,yes]
  }
  const left=inputs.OPERAND1?.[1], right=inputs.OPERAND2?.[1]
  if(opcode==='operator_and'||opcode==='operator_or') {
    const [leftYes,leftNo]=conditionMaps(blocks,left,all,seen)
    const [rightYes,rightNo]=conditionMaps(blocks,right,all,seen)
    return opcode==='operator_and' ? [leftYes&rightYes,leftNo|rightNo] : [leftYes|rightYes,leftNo&rightNo]
  }
  if(opcode!=='operator_equals'||!Array.isArray(left)||!Array.isArray(right)) return unknown
  const [variable,literal]=left[0]===12 ? [left,right] : [right,left]
  if(variable[0]!==12||variable[1]!=='s3k_act'||![4,5,6,7,8,10].includes(literal[0])) return unknown
  if(typeof literal[1]!=='string'&&typeof literal[1]!=='number') return unknown
  const act=Number(literal[1])
  if(!Number.isInteger(act)||act<1||act>8) return unknown
  const bit=1<<(act-1)
  return [all&bit,all&~bit]
}

// follow for_act and dispatch_act branches back to the enclosing script, including the last map's else
function guardedMaps(blocks:any,id:string,all:number):number {
  const seen=new Set<string>()
  let mask=all
  while(blocks[id]?.parent) {
    const parent=blocks[id].parent, block=blocks[parent]
    if(typeof parent!=='string'||!block||seen.has(parent)) return all
    seen.add(parent)
    if(block.opcode==='control_if'||block.opcode==='control_if_else') {
      const [yes,no]=conditionMaps(blocks,block.inputs?.CONDITION?.[1],all)
      if(block.inputs?.SUBSTACK?.[1]===id) mask&=yes
      if(block.inputs?.SUBSTACK2?.[1]===id) mask&=no
    }
    id=parent
  }
  return mask
}

// the generator resolves rows, states & palette swaps by sheet. multiple sheets can still
// point at the same costume number after identical images are folded together
function objectMaps(simulation:any,lists:Map<string,number[]>,prefix:string,all:number,owners:Uint8Array) {
  if(!simulation) return
  const local=new Map(Object.values<[string,number[]]>(simulation.lists))
  const read=(name:string)=>local.get(prefix+':src:obj_'+name)??lists.get('obj_'+name)
  const masks=read('sheet_maps'), bases=read('sheet_base'), maximum=read('sheet_max'), table=read('draw_table')
  if(!bases?.length||masks?.length!==bases.length||maximum?.length!==bases.length||!table) return
  // engine/objects/draw.py has ten slots per frame, dry and wet for each of five effects
  bases.forEach((base,i)=>{
    const end=base-1+(maximum[i]+1)*10
    for(let slot=base-1;slot<end;slot++) owners[table[slot]-1]|=masks[i]||all
  })
  return owners
}

// the terrain passes share a numbered bank across maps. cells and patch groups index it directly,
// negative values select sequences, and values above the terrain blank select patch groups
function costumeMaps(target:any,zone:number,lists:Map<string,number[]>,simulations:Map<string,any>) {
  const descriptor=zones[zone-1]
  if(!descriptor||descriptor.issuer<6||descriptor.maps.length===1) return
  const simulation=simulations.get(descriptor.prefix+':src:obj_sheet')
  if(target===simulation) return
  const {blocks,costumes}=target, reads=new Set<string>(), switches:string[]=[]
  for(const id in blocks) {
    const block=blocks[id]
    if(block.opcode==='data_itemoflist') reads.add(block.fields.LIST[0])
    if(block.opcode==='looks_switchcostumeto') switches.push(id)
  }
  const owners=new Uint8Array(costumes.length)
  const all=(1<<descriptor.maps.length)-1
  if(reads.has('obj_draw_table')) {
    return objectMaps(simulation,lists,descriptor.prefix,all,owners)
  }
  let numbered=false
  for(const {act,terrain} of descriptor.maps) {
    const pollen=descriptor.prefix+act+'_pollen_costumes'
    if(reads.has(pollen)) {
      numbered=true
      for(const number of lists.get(pollen)??[]) owners[number-1]|=1<<(act-1)
    }
    const prefix=descriptor.prefix+(terrain===1 ? '' : terrain)
    for(const pass of ['low','high']) {
      const table=prefix+'_terrain_'+pass+'_'
      if(!reads.has(table+'cell')) continue
      numbered=true
      for(const field of ['cell','frames','group','intro']) {
        for(const number of lists.get(table+field)??[]) {
          if(number>0&&number<=owners.length) owners[number-1]|=1<<(act-1)
        }
      }
    }
  }
  // _fire_tables appends map 3 patches after the blank. their numbers can double as cell group ids.
  if(descriptor.id==='lava-reef') {
    for(const name of reads) {
      if(!/^lrz3_deform_[01]_(fire|glow|tint)$/.test(name)) continue
      numbered=true
      for(const number of lists.get(name)??[]) if(number>0&&number<=owners.length) owners[number-1]=1<<2
    }
  }
  if(numbered) return owners
  let mask=0
  for(const id of switches) {
    mask|=guardedMaps(blocks,id,all)
    if(mask===all) return
  }
  if(mask) return owners.fill(mask)
}

// take the costumes out of the project, so the vm has none of its own to load
async function takeCostumes(project:any,store:ArtStore,pace:Pace,owner?:Owner):Promise<Art[]> {
  const stage=project.targets.find((target:any)=>target.isStage)
  const lists=new Map(Object.values<[string,number[]]>(stage?.lists??{}))
  const simulations=new Map<string,any>()
  for(const target of project.targets) {
    for(const [name] of Object.values<[string,unknown]>(target.lists??{})) {
      if(name.endsWith(':src:obj_sheet')) simulations.set(name,target)
    }
  }
  const art:Art[]=[]
  for(const target of project.targets) {
    const {name,costumes:sources,currentCostume=0}=target, names=new Set(sources.map((source:CostumeSource)=>source.name))
    if(names.size!==sources.length||names.has('')) throw Error('The costumes of '+name+' need their own names.')
    const zone=owner?.(target)??0, maps=costumeMaps(target,zone,lists,simulations)
    // w/o an owner the load has to end w/ every image in
    const zones=sources.map((source:CostumeSource)=>owner&&!zone ? zoneOfCostume(source.name) : zone)
    target.costumes=[]
    delete target.currentCostume
    const current=Math.max(0,Math.min(currentCostume,sources.length-1))
    art.push({sources,costumes:sources.map(store.blank),current,zones,maps,sprite:null})
    if(pace.due()) await pace.rest()
  }
  return art
}

// late art has to reach the sprites that already show it
function showCostume(renderer:any,{sprite}:Art,index:number) {
  for(const target of sprite?.clones??[]) {
    if(target.currentCostume===index) renderer.updateDrawableSkinId(target.drawableID,sprite.costumes[index].skinId)
  }
}

function listBlanks(art:Art[],store:ArtStore,renderer:any):Blank[][] {
  const zones:Blank[][]=[[],[]]
  const pending=new Map<string,Promise<void>>()
  // the store shares pending skins. let a superseded decode leave its cache before a new attempt
  // so a late rejection can't become the replacement's failure too
  function fill(item:Art,i:number,current:()=>boolean):void|Promise<void> {
    if(!current()) return
    const source=item.sources[i], record=item.costumes[i]
    const key=()=>[record.md5,source.rotationCenterX,source.rotationCenterY,source.bitmapResolution].join()
    const prior=pending.size&&pending.get(key())
    if(prior) return prior.then(()=>fill(item,i,current))
    const skin={}
    const filled=store.fill(skin,source)
    function install() {
      if(!current()) return store.drop(skin,source)
      Object.assign(record,skin)
      showCostume(renderer,item,i)
    }
    if(!filled) return install()
    const id=key()
    const clear=()=>{pending.delete(id)}
    pending.set(id,filled.then(clear,clear))
    return filled.then(install)
  }
  // hidden sprites still hold a costume, so point them at the blank before its image goes
  function empty({sprite,costumes,sources}:Art,i:number) {
    const users=(sprite?.clones??[]).filter((target:any)=>target.currentCostume===i)
    if(users.some((target:any)=>target.visible)) return false
    for(const target of users) renderer.updateDrawableSkinId(target.drawableID,store.blankId)
    store.drop(costumes[i],sources[i])
    return true
  }
  for(const item of art) item.zones.forEach((zone,i)=>{
    const blank={maps:item.maps?.[i],fill:(current:()=>boolean)=>fill(item,i,current),empty:()=>empty(item,i)}
    ;(zones[zone]??=[]).push(blank)
  })
  // a zone w/o art of its own leaves a gap
  return Array.from(zones,list=>list??[])
}

// the vm asks its storage for each sound, so answer from the archive, one sound to a slice
function serveSounds(vm:any,archive:Archive,{rest}:Pace) {
  const {storage}=vm.runtime
  // the vm keeps going w/o a sound it can't read & drops the reason, so hold on to it
  const sounds:{open:boolean, fault?:unknown}={open:true}
  storage.addHelper({load:(type:any,id:string,format:string)=>{
    if(!sounds.open||type!==storage.AssetType.Sound) return null
    return rest().then(()=>new storage.Asset(type,id,format,archive.read(id+'.'+format)))
      .catch(error=>{
        sounds.fault??=error
        throw error
      })
  }},1000)
  return sounds
}

/**
 * Have the vm read the project's targets, resting after each one.
 *
 * The vm reads all the targets it is given in one go, which would hold the page for seconds. It draws them
 * in the order it makes them, so they go in from back to front.
 */
async function readTargets(vm:any,project:any,parts:Promise<any>[],{rest}:Pace) {
  const layers=[...project.targets].sort((a:any,b:any)=>a.layerOrder-b.layerOrder)
  for(const source of layers) {
    const part=vm.deserializeProject({...project,targets:[source]},null).then(({targets:[target],extensions}:any)=>{
      target.layerOrder=layers.indexOf(source)
      return {source,target,extensions}
    })
    // whoever awaits the parts hears about a failure
    part.catch(()=>{})
    parts.push(part)
    await rest()
  }
}

// put the targets back in the project's order, each w/ its costumes
function joinTargets(project:any,parts:any[],art:Art[]) {
  const made=new Map(parts.map(part=>[part.source,part.target])), {extensionURLs}=parts[0].extensions
  const targets=project.targets.map((source:any,i:number)=>{
    const target=made.get(source), {costumes,current}=art[i]
    for(const costume of costumes) target.sprite.costumes.push(costume)
    target.currentCostume=current
    art[i].sprite=target.sprite
    return target
  })
  return {targets,extensions:{extensionURLs,extensionIDs:new Set(parts.flatMap(part=>[...part.extensions.extensionIDs]))}}
}

async function loadProject(vm:any,buffer:ArrayBuffer,zoneArt:ZoneArt,owner?:Owner) {
  const {pace}=zoneArt, {renderer}=vm.runtime, archive=await openArchive(buffer,inflate,pace)
  const json=archive.read('project.json')
  await pace.rest()
  const project=JSON.parse(new TextDecoder().decode(json))
  if(!project.targets?.length) throw Error('The game archive holds no project.')
  if(project.monitors?.length) throw Error('The game archive shows variables on the stage, which this player cannot load.')
  project.projectVersion=3
  await pace.rest()
  const store=createArtStore(renderer,archive,inflate), art=await takeCostumes(project,store,pace,owner)
  const sounds=serveSounds(vm,archive,pace), install=vm.installTargets, parts:Promise<any>[]=[]
  // the vm ends each read by installing it. hold them all back until the shared costumes are in
  vm.installTargets=(targets:any[],extensions:any)=>({targets,extensions})
  try {
    await pace.rest()
    await readTargets(vm,project,parts,pace)
    await zoneArt.begin(listBlanks(art,store,renderer))
  } finally {
    await Promise.allSettled(parts)
    vm.installTargets=install
    sounds.open=false
  }
  const ready=await Promise.all(parts)
  if(!zoneArt.ready(0)) throw Error('Campaign load ended.')
  const {targets,extensions}=joinTargets(project,ready,art)
  const lost=targets.flatMap((target:any)=>target.sprite.sounds).find((sound:any)=>sound.broken)
  if(lost) throw sounds.fault??Error('The sound '+lost.name+' could not be read.')
  await vm.installTargets(targets,extensions,true)
  if(!zoneArt.ready(0)) throw Error('Campaign load ended.')
  shareCompileNames(vm)
  vm.runtime.handleProjectLoaded()
}

/**
 * Give the vm this loader & return the art it fills in.
 *
 * The load ends once every image the owner calls shared is in. The zones' own images go on after that, so
 * whoever names an owner has to wait for a zone's art before the game draws it. Whoever also tells the zone being
 * played has the zones behind it freed.
 */
export function useArchiveLoader(vm:any,changed=()=>{},owner?:Owner,playing?:()=>number):ZoneArt {
  const art=createZoneArt(changed,playing)
  // * scaffolding calls the instance's method, so its own steps after the load still run
  vm.loadProject=(buffer:ArrayBuffer)=>loadProject(vm,buffer,art,owner).catch(error=>{
    art.stop()
    throw error
  })
  return art
}
