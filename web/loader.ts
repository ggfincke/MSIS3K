// web/loader.ts
// set up the packaged player & load a checked campaign archive into it

import * as NS from '@turbowarp/scaffolding'
import {EXTENSIONS,securityManager} from '../tools/core/turbowarp-extensions.mjs'
import {zoneOfSprite} from './art-owners.ts'
import {useArchiveLoader} from './project-loader.ts'
import {patchRuntime} from './runtime-patches.ts'

export interface CampaignFile {path:string, size:number, sha256:string}
type Report = (percent:number)=>void
export type Load = 'loading'|'loaded'|'failed'

const SAMPLE_RATE = 44_100
const INTERRUPTED = 'The campaign download was interrupted.'
// the load benchmark reads these marks, so every player build has to set them
export const MARKS = {downloaded:'msis3-downloaded',loaded:'msis3-loaded',art:'msis3-art-ready'}
const ZONES = [1,2,3,4,5,6]
// the download's share of the meter
const DOWNLOAD = 57

async function fetchCampaign({path,size,sha256}:CampaignFile,report:Report,options:RequestInit) {
  // the browser's own words for a dropped connection don't help a player
  const dropped=()=>{throw Error(INTERRUPTED)}
  const response=await fetch(path,options).catch(dropped)
  if(!response.ok || !response.body) throw Error('Campaign unavailable (HTTP '+response.status+').')
  const reader=response.body.getReader()
  const bytes=new Uint8Array(size)
  let received=0, percent=-1
  for (;;) {
    const {value,done}=await reader.read().catch(dropped)
    if(done) break
    if(received+value.length>size) {
      await reader.cancel()
      throw Error('The campaign is larger than expected.')
    }
    bytes.set(value,received)
    received+=value.length
    const next=Math.floor(received/size*(DOWNLOAD-1))
    if(next!==percent) {
      percent=next
      report(percent)
    }
  }
  if(received!==size) throw Error(INTERRUPTED)
  const digest=await crypto.subtle.digest('SHA-256',bytes)
  const hash=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('')
  if(hash!==sha256) throw Error('The campaign checksum did not match.')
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

/** Load the campaign w/ the art its zones share. Each zone's own art follows in the background. */
export async function loadCampaign(scaffold:any,archive:ArrayBuffer) {
  await scaffold.loadProject(archive)
  const {stageWidth,stageHeight,frameLoop}=scaffold.vm.runtime
  if(stageWidth!==640 || stageHeight!==360 || frameLoop.framerate!==0) throw Error('Unexpected campaign display profile.')
  patchRuntime(scaffold.vm)
  performance.mark(MARKS.loaded)
}

export interface LoadStatus {
  load:Load
  // the zones whose art is in
  zones:number[]
  // how much of the wait for the wanted zone is over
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
  const abort=new AbortController(), art=useArchiveLoader(scaffold.vm,notify,zoneOfSprite)
  let load:Load='loading', fault='', tries=0, begun=false, received=0, start=DOWNLOAD, shown=''

  function status():LoadStatus {
    const percent=begun ? start+Math.floor((100-start)*art.progress()) : received
    return {load:art.fault() ? 'failed' : load,zones:ZONES.filter(art.ready),percent,fault:fault||art.fault()}
  }
  function notify() {
    const now=status(), key=Object.values(now).join('|')
    if(key===shown) return
    shown=key
    if(now.zones.length===ZONES.length&&!performance.getEntriesByName(MARKS.art).length) performance.mark(MARKS.art)
    changed()
  }
  async function run() {
    const cache:RequestCache=tries++ ? 'reload' : 'default'
    const archive=await fetchCampaign(file,percent=>{received=percent;notify()},{cache,signal:abort.signal})
    begun=true
    await loadCampaign(scaffold,archive)
  }
  return {
    status,art,
    stop:()=>abort.abort(),
    want(zone:number) {
      // a zone asked for once the game is in has the whole meter to itself
      start=load==='loaded' ? 0 : DOWNLOAD
      art.want(zone)
      notify()
    },
    load() {
      if(load==='loaded') return art.retry()
      if(begun) return location.reload()
      load='loading'
      fault=''
      received=0
      notify()
      run().then(()=>load='loaded',error=>{
        if(abort.signal.aborted) return
        console.error(error)
        load='failed'
        fault=error.message||'Unable to load the game.'
      }).then(notify)
    }
  }
}
