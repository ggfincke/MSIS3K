// web/art-owners.ts
// tell which zone's art each sprite holds, from the messages it answers

// in campaign order. the build puts a zone's prefix on every message only that zone sends
const PREFIXES=['aiz','hcz','mgz','cnz','icz','lbz']

/** Return 1 to 6 for a sprite only one zone uses, or 0 for one the zones share. Its name can't say, as some don't fit. */
export function zoneOfSprite(target:any):number {
  const zones=new Set<number>()
  for(const block of Object.values<any>(target.blocks)) {
    if(block.opcode!=='event_whenbroadcastreceived') continue
    const zone=PREFIXES.indexOf(block.fields.BROADCAST_OPTION[0].split(':')[0])+1
    if(zone) zones.add(zone)
  }
  return zones.size===1 ? [...zones][0] : 0
}
