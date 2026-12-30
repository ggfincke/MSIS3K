// web/maps.ts
// translate between held campaign positions, internal maps & the stages shown in menus

import descriptor from '../engine/maps.json' with {type:'json'}

// the web campaign holds the full list in order. issuer ids belong to progress codes
export const zones=descriptor.zones

export const stages=zones.flatMap(({id,maps},index)=>{
  const numbers=new Set(maps.map(map=>map.stage))
  return Array.from(numbers,stage=>{
    const variants=maps.filter(map=>map.stage===stage)
    const {shown,preview,audio,musicId}=variants.find(map=>map.selectable)??variants[0]
    return {
      stage,zone:index+1,id,shown,singleton:numbers.size===1,
      selectable:variants.some(map=>map.selectable),
      modes:[...new Set(variants.flatMap(map=>map.modes))],preview,audio,musicId
    }
  })
})

export function stageForMap(zone:number,act:number):number {
  const map=zones[zone-1]?.maps.find(entry=>entry.act===act)
  if(!map) throw Error('Unknown campaign map '+zone+'/'+act)
  return map.stage
}

export function mapForStage(stage:number,character:number):number {
  const choice=stages.find(entry=>entry.stage===stage)
  if(choice?.selectable) {
    const maps=zones[choice.zone-1].maps
    // a boss arena has an incoming transfer. a character's alternate start does not
    const start=maps.find(map=>map.stage===stage&&map.modes.includes(character)&&
      (map.selectable||!maps.some(previous=>previous.nextAct===map.act)))
    if(start) return start.act
  }
  throw Error('Unavailable stage or character.')
}
