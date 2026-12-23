// web/zone-art.ts
// fill in the costumes' images in the background, the wanted zone's first

import {createPace} from './pace.ts'

export interface Blank {
  // puts the image into the vm's costume record. only an image the browser has to decode makes this wait
  fill:()=>void|Promise<void>
}
export type ZoneArt=ReturnType<typeof createZoneArt>

// long enough to be worth a slice, short enough that a key press is never felt waiting
const SLICE_MS = 8
// the least & most a frame of play gives up. the least keeps a slow machine moving too
const FRAME_MS = [0.25,4]
const SHARED = 0

/**
 * Hold the costumes that are still blank, by zone, & fill them in a slice at a time.
 *
 * Shared art goes first, then the wanted zone, then the ones after it in campaign order. A failure stops the
 * work until retry, so blank art is never taken for finished art.
 */
export function createZoneArt(changed:()=>void) {
  const pace=createPace(SLICE_MS), blanks:Blank[][]=[]
  let wanted=1, needed=0, fault='', period=16, last=0
  let settle:{resolve:()=>void, reject:(error:unknown)=>void}
  const shared=new Promise<void>((resolve,reject)=>{settle={resolve,reject}})
  const left=(zone:number)=>blanks[zone]?.length??0
  const missing=()=>left(SHARED)+left(wanted)

  function next() {
    if(blanks[SHARED].length) return SHARED
    for(let i=0;i<blanks.length-1;i++) {
      const zone=(wanted-1+i)%(blanks.length-1)+1
      if(blanks[zone].length) return zone
    }
    return null
  }
  async function run() {
    try {
      for(let zone=next();zone!==null;zone=next()) {
        const filled=blanks[zone].at(-1)!.fill()
        if(filled) await filled
        blanks[zone].pop()
        if(!blanks[SHARED].length) settle.resolve()
        if(!pace.due()) continue
        changed()
        await pace.rest()
      }
      settle.resolve()
      pace.hurry()
    } catch(error) {
      fault=(error as Error).message
      settle.reject(error)
    }
    changed()
  }

  return {
    // the load shares these slices
    pace,
    // resolves when the shared art is in. the game can't start before that
    begin(zones:Blank[][]) {
      blanks.push(...zones)
      needed=missing()
      void run()
      return shared
    },
    want(zone:number) {
      if(zone===wanted) return
      wanted=zone
      if(blanks.length) needed=missing()
    },
    ready:(zone:number)=>blanks.length>0&&!left(SHARED)&&!left(zone),
    // how much of the wait for the wanted zone is over, 0 to 1
    progress:()=>!blanks.length ? 0 : needed ? 1-missing()/needed : 1,
    fault:()=>fault,
    retry() {
      if(!fault) return
      fault=''
      void run()
    },
    // call after each frame of play. a quarter of the time it left over goes to art
    frame(stepMs:number) {
      if(!blanks.some(list=>list.length)) return
      // the frame's own time keeps to the display's beat, however late its work runs
      const now=Number(document.timeline.currentTime), gap=now-last
      last=now
      // creeps up, so a missed frame isn't taken for a slower display
      if(gap>1) period=Math.min(gap,period*1.01)
      pace.frame(Math.max(FRAME_MS[0],Math.min(FRAME_MS[1],(period-stepMs)/4)))
    }
  }
}
