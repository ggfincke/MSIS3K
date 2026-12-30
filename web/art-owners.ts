// web/art-owners.ts
// tell which zone's art each sprite holds, from the messages it answers, & each costume the zones' shared sprites hold

import {zones} from './maps.ts'

// in campaign order. the build puts a zone's prefix on every message only that zone sends
const PREFIXES=zones.map(zone=>zone.prefix)

/** Return the held position for a sprite only one zone uses, or 0 for one the zones share. Its name can't say, as some don't fit. */
export function zoneOfSprite(target:any):number {
  const zones=new Set<number>()
  for(const block of Object.values<any>(target.blocks)) {
    if(block.opcode!=='event_whenbroadcastreceived') continue
    const zone=PREFIXES.indexOf(block.fields.BROADCAST_OPTION[0].split(':')[0])+1
    if(zone) zones.add(zone)
  }
  return zones.size===1 ? [...zones][0] : 0
}

/**
 * Return the held position for a shared sprite's costume that only one zone shows, or 0.
 *
 * The build merges the zones' menus & cards into one sprite. Art that differs from an earlier zone's takes its own
 * zone's prefix, & the build refuses a script that could name another zone's.
 */
export function zoneOfCostume(name:string):number {
  const at=name.indexOf(':')
  return at<0 ? 0 : PREFIXES.indexOf(name.slice(0,at))+1
}
