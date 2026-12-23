// web/project-loader.ts
// load a game archive into the vm w/o its costume queue, the slowest part of its own loader

import {inflate as run,inflateInit2} from 'pako/lib/zlib/inflate.js'
import ZStream from 'pako/lib/zlib/zstream.js'
import {openArchive,type Archive,type Inflate} from './archive-reader.ts'
import {createArtStore,type CostumeSource} from './art-store.ts'
import {shareCompileNames} from './compile-names.ts'
import type {Pace} from './pace.ts'
import {createZoneArt,type Blank,type ZoneArt} from './zone-art.ts'

type ArtStore = ReturnType<typeof createArtStore>

const FINISH = 4, STREAM_END = 1
interface Art {
  sources:CostumeSource[]
  // the vm's costume records, in order. their images come in later
  costumes:any[]
  current:number
  zone:number
  // the vm's sprite, once there is one
  sprite:any
}
// the zone a sprite belongs to, 1 to 6, or 0 for one the game can't start without
export type Owner = (target:any)=>number

export const inflate:Inflate=(packed,size,wrapped)=>{
  const stream=new ZStream(), output=new Uint8Array(size)
  inflateInit2(stream,wrapped ? 15 : -15)
  Object.assign(stream,{input:packed,next_in:0,avail_in:packed.length,output,next_out:0,avail_out:size})
  if(run(stream,FINISH)!==STREAM_END||stream.avail_in||stream.avail_out) throw Error('Damaged data')
  return output
}

// take the costumes out of the project, so the vm has none of its own to load
function takeCostumes(project:any,store:ArtStore,owner:Owner):Art[] {
  return project.targets.map((target:any)=>{
    const {name,costumes:sources,currentCostume=0}=target, names=new Set(sources.map((source:CostumeSource)=>source.name))
    if(names.size!==sources.length||names.has('')) throw Error('The costumes of '+name+' need their own names.')
    target.costumes=[]
    delete target.currentCostume
    const current=Math.max(0,Math.min(currentCostume,sources.length-1))
    return {sources,costumes:sources.map(store.blank),current,zone:owner(target),sprite:null}
  })
}

// late art has to reach the sprites that already show it
function showCostume(renderer:any,{sprite}:Art,index:number) {
  for(const target of sprite?.clones??[]) {
    if(target.currentCostume===index) renderer.updateDrawableSkinId(target.drawableID,sprite.costumes[index].skinId)
  }
}

function listBlanks(art:Art[],store:ArtStore,renderer:any):Blank[][] {
  const zones:Blank[][]=Array.from({length:Math.max(1,...art.map(({zone})=>zone))+1},()=>[])
  for(const item of art) {
    item.sources.forEach((source,i)=>zones[item.zone].push({fill() {
      const filled=store.fill(item.costumes[i],source)
      return filled ? filled.then(()=>showCostume(renderer,item,i)) : showCostume(renderer,item,i)
    }}))
  }
  return zones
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

async function loadProject(vm:any,buffer:ArrayBuffer,zoneArt:ZoneArt,owner:Owner) {
  const {pace}=zoneArt, {renderer}=vm.runtime, archive=await openArchive(buffer,inflate,pace)
  const project=JSON.parse(new TextDecoder().decode(archive.read('project.json')))
  if(!project.targets?.length) throw Error('The game archive holds no project.')
  if(project.monitors?.length) throw Error('The game archive shows variables on the stage, which this player cannot load.')
  project.projectVersion=3
  await pace.rest()
  const store=createArtStore(renderer,archive,inflate), art=takeCostumes(project,store,owner)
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
  const {targets,extensions}=joinTargets(project,await Promise.all(parts),art)
  const lost=targets.flatMap((target:any)=>target.sprite.sounds).find((sound:any)=>sound.broken)
  if(lost) throw sounds.fault??Error('The sound '+lost.name+' could not be read.')
  await vm.installTargets(targets,extensions,true)
  shareCompileNames(vm)
  vm.runtime.handleProjectLoaded()
}

/**
 * Give the vm this loader & return the art it fills in.
 *
 * The load ends once every image the owner calls shared is in. The zones' own images go on after that, so
 * whoever names an owner has to wait for a zone's art before the game draws it.
 */
export function useArchiveLoader(vm:any,changed=()=>{},owner:Owner=()=>0):ZoneArt {
  const art=createZoneArt(changed)
  // * scaffolding calls the instance's method, so its own steps after the load still run
  vm.loadProject=(buffer:ArrayBuffer)=>loadProject(vm,buffer,art,owner)
  return art
}
