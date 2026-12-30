// web/zone-art.ts
// fill the wanted map's costumes first, then the ones play needs next, & free the zones behind it

import {createPace} from './pace.ts'

export interface Blank {
  // bit n-1 means internal map n uses this costume. zero or absent is shared across the zone
  maps?:number
  fill:(current:()=>boolean)=>void|Promise<void>
  // give the image back, or return false while it is on screen
  empty?:()=>boolean
}
interface Queue {
  zone:number
  maps:number
  // still to fill, filled, & filled but on screen when its zone was freed
  blanks:Blank[]
  filled:Blank[]
  shown:Blank[]
  fault:string
  generation:number
  pending?:Promise<void>
}
export type ZoneArt=ReturnType<typeof createZoneArt>

// long enough to be worth a slice, short enough that a key press is never felt waiting
const SLICE_MS = 8
// the least & most a frame of play gives up. the least keeps a slow machine moving too
const FRAME_MS = [0.25,4]
const SHARED = 0

function queues(blanks:Blank[],zone:number):Queue[] {
  const groups=new Map<number,Queue>()
  for(const blank of blanks) {
    const maps=blank.maps??0
    let group=groups.get(maps)
    if(!group) groups.set(maps,group={zone,maps,blanks:[],filled:[],shown:[],fault:'',generation:0})
    group.blanks.push(blank)
  }
  return [...groups.values()]
}

const uses=(queue:Queue,act:number)=>!act||!queue.maps||!!(queue.maps&(1<<(act-1)))
const left=(groups:Queue[])=>groups.reduce((count,group)=>count+group.blanks.length,0)

// a decode under way belongs to an older request, so it can't fill anything now
function cancel(group:Queue) {
  group.generation++
  group.pending=undefined
  group.fault=''
}

/**
 * Fill the costumes a slice at a time. One used by several maps has one queue entry, & only those maps wait for it.
 *
 * Given the zone being played, at most two zones stay in memory. They are that zone & the wanted one or, while those
 * are the same, the zone after it. Without it every zone comes in & stays.
 */
export function createZoneArt(changed:()=>void,playing?:()=>number) {
  const pace=createPace(SLICE_MS), zones:Queue[][]=[]
  let order:Queue[]=[], required:Queue[]=[], surplus:Queue[]=[]
  let retarget:(()=>void)|undefined
  let wanted=1, act=0, at=1, generation=0, needed=0, running=false, stopped=false, period=16, last=0
  let settle:{resolve:()=>void, reject:(error:unknown)=>void}
  const shared=new Promise<void>((resolve,reject)=>{settle={resolve,reject}})

  function prioritize() {
    const local=zones[wanted]??[]
    required=[...zones[SHARED],...local.filter(group=>uses(group,act))]
    needed=left(required)
    at=playing?.()||wanted
    const others=playing ? (at===wanted&&zones[wanted+1])||[] :
      [...zones.slice(wanted+1).flat(),...zones.slice(1,wanted).flat()]
    order=[...required,...local.filter(group=>!uses(group,act)),...others]
    surplus=playing ? zones.flat().filter(group=>group.zone!==at&&!order.includes(group)) : []
    surplus.forEach(cancel)
    for(const group of zones.flat()) group.filled.push(...group.shown.splice(0))
  }
  function next() {
    if(stopped||zones[SHARED].some(group=>group.fault)) return
    return order.find(group=>group.blanks.length&&!group.fault)
  }
  // free one image. one still on screen stays until the zones change again
  function free(group:Queue) {
    const blank=group.filled.pop()!
    const list=blank.empty?.()===false ? group.shown : group.blanks
    list.push(blank)
  }
  function filled(group:Queue) {
    group.filled.push(group.blanks.pop()!)
  }
  function failed(group:Queue,error:unknown) {
    group.fault=(error as Error)?.message||'Could not load the stage art.'
    if(group.zone===SHARED) settle.reject(error)
    changed()
  }
  // browser decodes can outlive their request. a replacement must own the next pop, even on the same map
  function fill(group:Queue) {
    if(group.pending) return group.pending
    const started=group.generation
    const current=()=>!stopped&&started===group.generation
    const filling=group.blanks.at(-1)!.fill(current)
    if(!filling) return filled(group)
    return group.pending=filling.then(()=>{
      if(!current()) return
      group.pending=undefined
      filled(group)
      if(!group.blanks.length) changed()
    },error=>{
      if(!current()) return
      group.pending=undefined
      failed(group,error)
    })
  }
  async function run() {
    if(running||stopped||!zones.length) return
    running=true
    for(;;) {
      // free the zones behind first, so a new one never comes in on top of them
      const spent=stopped ? undefined : surplus.find(group=>group.filled.length)
      const group=spent??next()
      if(!group) break
      try {
        if(spent) free(spent)
        else {
          const filling=fill(group)
          if(filling&&group.zone===SHARED) await filling
          else if(filling) await Promise.race([filling,new Promise<void>(resolve=>retarget=resolve)])
          retarget=undefined
        }
      } catch(error) {
        failed(group,error)
      }
      if(group.zone===SHARED&&!left(zones[SHARED])) settle.resolve()
      if(stopped) break
      if(!pace.due()) {
        if(!group.blanks.length) changed()
        continue
      }
      changed()
      await pace.rest()
    }
    pace.hurry()
    running=false
    if(!stopped) changed()
  }

  return {
    pace,
    // resolves when the shared art is in. the game can't start before that
    begin(blanks:Blank[][]) {
      if(stopped||zones.length) throw Error('Campaign load ended.')
      zones.push(...blanks.map(queues))
      prioritize()
      if(!left(zones[SHARED])) settle.resolve()
      void run()
      return shared
    },
    want(zone:number,map=0) {
      wanted=zone
      act=map
      generation++
      retarget?.()
      if(zones.length) {
        prioritize()
        for(const group of required) if(group.zone!==SHARED) cancel(group)
        if(!running) queueMicrotask(run)
      }
      return generation
    },
    // without a map this reports the whole zone for the background completion mark
    ready(zone:number,map=0,request?:number) {
      return !stopped&&!!zones[zone]&&!left(zones[SHARED])&&
        (request===undefined||request===generation&&zone===wanted&&map===act)&&
        zones[zone].every(group=>!uses(group,map)||!group.blanks.length)
    },
    progress:()=>!zones.length ? 0 : needed ? 1-left(required)/needed : 1,
    // everything that may come in for now is in
    settled:()=>zones.length>0&&!left(order),
    fault:()=>required.find(group=>group.fault)?.fault??'',
    retry() {
      const failed=required.filter(group=>group.zone!==SHARED&&group.fault)
      if(!failed.length) return
      for(const group of failed) group.fault=''
      retarget?.()
      changed()
      void run()
    },
    stop() {
      stopped=true
      retarget?.()
      pace.hurry()
      if(zones.length) settle.reject(Error('Campaign load ended.'))
    },
    // call after each frame of play. a quarter of the time it left over goes to art
    frame(stepMs:number) {
      // a start from the menu moves the game to the zone it already wanted
      if(playing&&zones.length&&(playing()||wanted)!==at) {
        prioritize()
        void run()
      }
      if(!running) return
      // the frame's own time keeps to the display's beat, however late its work runs
      const now=Number(document.timeline.currentTime), gap=now-last
      last=now
      // creeps up, so a missed frame isn't taken for a slower display
      if(gap>1) period=Math.min(gap,period*1.01)
      pace.frame(Math.max(FRAME_MS[0],Math.min(FRAME_MS[1],(period-stepMs)/4)))
    }
  }
}
