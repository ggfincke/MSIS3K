// tools/verify/shards.ts
// split the campaign's part of the full gate into jobs & check that all jobs together hold every comparison once

import {all, matrix} from './plan.ts'

export type Shard = {
  // a zone's name, then the part of it
  id: string
  zone: string
  // what gate.mjs takes as --lanes & --tapes. a zone in one job has neither, so new lanes & tapes join it
  lanes?: number[]
  tapes?: string[]
  // compares archives of this checkout only, so its job doesn't build the base
  alone?: boolean
}

const REPLAYS = 1, REFRESH = 3, REACH = 6, COUNTS = 9
// builds & certifies, so it compares nothing
export const CERTIFY = 8
// the lanes whose recordings lane 6 reads
const TRACED = [1,2,3,4]

// lane 3 compares the campaign's own recordings w/ the base & each zone's w/ this checkout, so its two halves have their own names
const refreshed = matrix(['multi'],false).lanes[REFRESH].map(item => item.split(' ')[0].split('/'))
const tapes = (depth: number) => [...new Set(refreshed.filter(path => path.length === depth).map(path => path[depth-1]))]

// the lanes that compare the campaign w/ each zone's own archive
export const HELD = [REPLAYS,COUNTS]

// ! lane 8 beside one of those wants the zones' own archives certified too, & only the campaign is
// * lane 6 reads one job's recordings, so each job that replays the campaign runs it & needs a tape that enters hydrocity
export const SHARDS: Shard[] = [
  ...all.filter(zone => zone !== 'multi').map(zone => ({id:zone,zone})),
  {id:'multi/replays',zone:'multi',lanes:[REPLAYS,REACH]},
  {id:'multi/routes',zone:'multi',lanes:[REFRESH,REACH,CERTIFY],tapes:tapes(2)},
  {id:'multi/zones',zone:'multi',lanes:[REFRESH,REACH],tapes:tapes(3),alone:true},
  {id:'multi/counts',zone:'multi',lanes:[COUNTS]},
]

// a size belongs to an archive & lane 6 to a zone, so no tape filter drops those
function tapeOf(lane: number, item: string) {
  const path = item.split(' ')[0].split('/')
  return lane === COUNTS ? path[2] : lane === REACH ? undefined : path.at(-1)
}

/** List what gate.mjs plans for a job as LANE/ITEM, the names its journal uses. */
export function itemsOf({zone, lanes, tapes}: Shard) {
  return Object.entries(matrix([zone],false).lanes).flatMap(([key,items]) => {
    const lane = Number(key)
    if (lanes && !lanes.includes(lane)) return []
    return items.filter(item => {
      const tape = tapeOf(lane,item)
      return !tapes || tape === undefined || tapes.includes(tape)
    }).map(item => lane+'/'+item)
  })
}

/** Name every comparison the jobs miss or repeat & every filter that would plan nothing. */
export function problems(shards: Shard[] = SHARDS) {
  const found: string[] = [], held = new Map<string,string>()
  for (const shard of shards) {
    const items = itemsOf(shard), ran = new Set(items.map(item => Number(item.split('/')[0])))
    if (!items.length) found.push(shard.id+' plans nothing')
    for (const lane of shard.lanes ?? []) if (lane !== CERTIFY && !ran.has(lane)) found.push(shard.id+' plans nothing in lane '+lane)
    const names = new Set(items.map(item => tapeOf(Number(item.split('/')[0]),item.slice(2))))
    for (const tape of shard.tapes ?? []) if (!names.has(tape)) found.push(shard.id+' plans nothing for '+tape)
    // ! --tapes turns gate.mjs's soak filter off, & lane 1 of the campaign then plays any zone's soak recording of that name
    if (shard.zone === 'multi' && shard.tapes && ran.has(REPLAYS)) found.push(shard.id+' filters lane '+REPLAYS+' by tape')
    if (matrix([shard.zone],false).lanes[REACH] && TRACED.some(lane => ran.has(lane)) && !ran.has(REACH)) {
      found.push(shard.id+' replays water without lane '+REACH)
    }
    for (const item of items) {
      if (item.startsWith(REACH+'/')) continue
      if (held.has(item)) found.push(item+' is in '+held.get(item)+' & '+shard.id)
      held.set(item,shard.id)
    }
  }
  for (const [lane,items] of Object.entries(matrix(all,false).lanes)) for (const item of items) {
    if (Number(lane) !== REACH && !held.delete(lane+'/'+item)) found.push(lane+'/'+item+' is in no job')
  }
  for (const [item,id] of held) found.push(item+' in '+id+' is not in the full plan')
  for (const {id, zone, lanes} of shards) {
    if (zone === 'multi' && (!lanes || lanes.includes(CERTIFY) && lanes.some(lane => HELD.includes(lane)))) found.push(id+' wants every zone certified')
  }
  // each archive is certified by the one job that runs its zone's lane 8
  for (const zone of all) {
    const jobs = shards.filter(shard => shard.zone === zone && (!shard.lanes || shard.lanes.includes(CERTIFY)))
    if (jobs.length !== 1) found.push(zone+' is certified by '+jobs.length+' jobs')
  }
  return found
}

if (import.meta.main) {
  for (const shard of SHARDS) {
    const counts = Object.entries(Object.groupBy(itemsOf(shard),item => item.split('/')[0]))
    console.log([shard.id.padEnd(16),String(itemsOf(shard).length).padStart(4),...counts.map(([lane,items]) => 'L'+lane+' '+items!.length)].join('  '))
  }
  const found = problems()
  for (const line of found) console.error(line)
  console.log(found.length ? 'The jobs do not match the full plan'
    : SHARDS.length+' jobs hold all '+matrix(all,false).comparisons+' comparisons. Lane 6 reads the recordings of its own job, so it runs in four')
  if (found.length) process.exitCode = 1
}
