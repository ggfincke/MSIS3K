// web/loader.ts
// set up the packaged player & load a checked campaign archive into it

import * as NS from '@turbowarp/scaffolding'
import {EXTENSIONS,securityManager} from '../tools/core/turbowarp-extensions.mjs'
import {zoneOfSprite} from './art-owners.ts'
import {stageForMap,zones} from './maps.ts'
import {useArchiveLoader} from './project-loader.ts'
import {patchRuntime} from './runtime-patches.ts'

export interface CampaignFile {path:string, size:number, sha256:string}
type Report = (percent:number)=>void
export type Load = 'loading'|'loaded'|'failed'

const SAMPLE_RATE = 44_100
const INTERRUPTED = 'The campaign download was interrupted.'
const STALLED = 'The campaign download stopped responding.'
// a connection that sends nothing for this long won't start again by itself
const STALL_MS = 30_000
// the load benchmark reads these marks, so every player build has to set them. art is in once play has all it may hold
export const MARKS = {downloaded:'msis3-downloaded',loaded:'msis3-loaded',art:'msis3-art-ready'}
const ZONES = zones.map((_,i)=>i+1)
// the download's share of the meter
const DOWNLOAD = 57

// the browser's own words for a dropped connection don't help a player
function arrives<T>(step:Promise<T>):Promise<T> {
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error(STALLED)),STALL_MS)
    step.then(resolve,()=>reject(Error(INTERRUPTED))).finally(()=>clearTimeout(timer))
  })
}

async function fetchBytes({path,size}:CampaignFile,report:Report,options:RequestInit) {
  const response=await arrives(fetch(path,options))
  // an update may have replaced the archive this page names, & only a fresh page can find the new one
  if(response.status===404||response.status===410) {
    throw Error('Campaign unavailable (HTTP '+response.status+'). If Retry fails too, reload the page.')
  }
  if(!response.ok || !response.body) throw Error('Campaign unavailable (HTTP '+response.status+').')
  const reader=response.body.getReader()
  const bytes=new Uint8Array(size)
  let received=0, percent=-1
  for (;;) {
    const {value,done}=await arrives(reader.read())
    if(done) break
    if(received+value.length>size) throw Error('The campaign is larger than expected.')
    bytes.set(value,received)
    received+=value.length
    const next=Math.floor(received/size*(DOWNLOAD-1))
    if(next!==percent) {
      percent=next
      report(percent)
    }
  }
  if(received!==size) throw Error(INTERRUPTED)
  return bytes
}

async function fetchCampaign(file:CampaignFile,report:Report,cache:RequestCache,signal:AbortSignal) {
  // a try that fails ends its request, so the next one never shares the connection w/ it
  const request=new AbortController(), end=()=>request.abort()
  signal.addEventListener('abort',end)
  const bytes=await fetchBytes(file,report,{cache,signal:request.signal}).catch(error=>{
    end()
    throw error
  }).finally(()=>signal.removeEventListener('abort',end))
  signal.throwIfAborted()
  const digest=await crypto.subtle.digest('SHA-256',bytes)
  const hash=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('')
  if(hash!==file.sha256) throw Error('The campaign checksum did not match.')
  signal.throwIfAborted()
  performance.mark(MARKS.downloaded)
  return bytes.buffer
}

export async function createPlayer(app:HTMLElement) {
  const Scaffolding=NS.Scaffolding ?? NS.default, Packages=NS.Packages ?? NS.default.Packages
  const scaffold=new Scaffolding()
  scaffold.resizeMode='preserve-ratio'
  scaffold.shouldConnectPeripherals=false
  scaffold.editableLists=false
  scaffold.usePackagedRuntime=true
  // setup builds the audio engine, so it gets one at the game's own rate & nothing is resampled
  const {AudioEngine}=Packages
  Packages.AudioEngine=function() {return new AudioEngine(new AudioContext({sampleRate:SAMPLE_RATE}))} as unknown as typeof AudioEngine
  try {scaffold.setup()}
  finally {Packages.AudioEngine=AudioEngine}
  scaffold.setExtensionSecurityManager(securityManager(EXTENSIONS))
  scaffold._startDragging=()=>{}
  scaffold.appendTo(app)
  const {vm}=scaffold
  vm.runtime.compilerOptions.enabled=true
  vm.setTurboMode(false)
  await vm.setLocale('en-US')
  return scaffold
}

// the held position the game is in, or 0 until it first starts. a project loads w/ the first zone already in the field
function playedZone(vm:any) {
  const {runtime}=vm
  let field:any
  return ()=>{
    if(!runtime.frameLoop.running) return 0
    field??=runtime.getTargetForStage()?.lookupVariableByNameAndType('s3k_zone_index','')
    return Number(field?.value)||0
  }
}

/** Load the campaign w/ the art its zones share. Each zone's own art follows in the background. */
export async function loadCampaign(scaffold:any,archive:ArrayBuffer,signal?:AbortSignal) {
  await scaffold.loadProject(archive)
  signal?.throwIfAborted()
  const {stageWidth,stageHeight,frameLoop}=scaffold.vm.runtime
  if(stageWidth!==640 || stageHeight!==360 || frameLoop.framerate!==0) throw Error('Unexpected campaign display profile.')
  patchRuntime(scaffold.vm)
  performance.mark(MARKS.loaded)
}

export interface Entry {
  readonly zone:number
  readonly act:number
  readonly generation:number
}

export interface LoadStatus {
  load:Load
  // the zones whose art is in
  zones:number[]
  // the current pick can start before the rest of its zone is in
  readyZone:number
  // how much of the wait for the wanted map is over
  percent:number
  fault:string
}

/**
 * Load the campaign in the background & say when anything about it changes.
 *
 * A failed download can be tried again in place, so music the player imported stays. Once the vm has begun
 * reading a project there is no clean way back, so a later failure reloads the page.
 */
export function createLoader(scaffold:any,file:CampaignFile,changed:()=>void) {
  const abort=new AbortController(), art=useArchiveLoader(scaffold.vm,notify,zoneOfSprite,playedZone(scaffold.vm))
  let entry:Entry|null=null, fetching=false
  let load:Load='loading', fault='', tries=0, begun=false, received=0, start=DOWNLOAD, shown=''

  function ready(request:Entry) {
    return load==='loaded'&&art.ready(request.zone,request.act,request.generation)
  }
  function status():LoadStatus {
    const percent=begun ? start+Math.floor((100-start)*art.progress()) : received
    const problem=load==='loaded' ? art.fault() : fault
    const readyZone=entry&&ready(entry) ? entry.zone : 0
    return {load:problem ? 'failed' : load,zones:ZONES.filter(zone=>art.ready(zone)),readyZone,percent,fault:problem}
  }
  function notify() {
    if(abort.signal.aborted) return
    const now=status(), key=Object.values(now).join('|')
    if(key===shown) return
    shown=key
    if(art.settled()&&!performance.getEntriesByName(MARKS.art).length) performance.mark(MARKS.art)
    changed()
  }
  async function run() {
    const cache:RequestCache=tries++ ? 'reload' : 'default'
    const archive=await fetchCampaign(file,percent=>{received=percent;notify()},cache,abort.signal)
    abort.signal.throwIfAborted()
    begun=true
    await loadCampaign(scaffold,archive,abort.signal)
  }
  return {
    status,art,ready,
    signal:abort.signal,
    stop() {
      abort.abort()
      art.stop()
      entry=null
    },
    want(zone:number,act:number) {
      abort.signal.throwIfAborted()
      stageForMap(zone,act)
      const request=entry={zone,act,generation:art.want(zone,act)}
      // a zone asked for once the game is in has the whole meter to itself
      start=load==='loaded' ? 0 : DOWNLOAD
      notify()
      return request
    },
    load() {
      if(fetching||abort.signal.aborted) return
      if(load==='loaded') return art.retry()
      if(begun) return location.reload()
      fetching=true
      load='loading'
      fault=''
      received=0
      notify()
      run().then(()=>{
        if(!abort.signal.aborted) load='loaded'
      },error=>{
        if(abort.signal.aborted) return
        if(begun) art.stop()
        console.error(error)
        load='failed'
        fault=error.message||'Unable to load the game.'
      }).finally(()=>{
        fetching=false
        notify()
      })
    }
  }
}
