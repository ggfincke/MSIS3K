// tools/verify/plan.ts
// enumerate comparison inputs before admission so the full campaign and its controls stay visible

import {existsSync, readFileSync, readdirSync} from 'node:fs'
import {join, resolve} from 'node:path'
import {archiveId, pointerName} from '../core/archives.mjs'
import {PROFILES} from '../core/engine.mjs'
import {isSonicOnlyTape, POLICY_DEFAULTS} from '../gate/gate-policy.mjs'
import {isSmokeTape} from '../gate/gate-verification.ts'

const root = resolve(import.meta.dirname,'../..')
const json = (path:string) => JSON.parse(readFileSync(path,'utf8'))
type Archive = {profile:string, acts:number[], tier:string, standalone:boolean}
type Window = {id:string, tape:string, window?:string}
type Policy = {
  finalTapes:string[], stepTapes:string[], soakTapes:string[], costWindows:Window[],
  ownTapes:boolean, designed:Record<string,unknown>, water?:{reach?:boolean}
}
export const all = readdirSync(join(root,'zones'),{withFileTypes:true})
  .filter(e=>e.isDirectory() && existsSync(join(root,'zones',e.name,'manifest.json'))).map(e=>e.name).sort()

function inventory(zone:string) {
  const dir = join(root,'zones',zone)
  const manifest = json(join(dir,'manifest.json'))
  const policy:Policy = {...POLICY_DEFAULTS,...json(join(dir,'tapes/gate.json'))}
  const held:string[] = (manifest.zones ?? []).map((entry:{id:string})=>entry.id)
  const tapes = held.length && !policy.ownTapes ? [] : readdirSync(join(dir,'tapes'))
    .filter(n=>n.endsWith('.json') && !n.startsWith('probe-') && n!=='gate.json').map(n=>n.slice(0,-5)).sort()
  const eligible = tapes.filter(t=>!policy.soakTapes.includes(t) && !t.startsWith('title-'))
  const profiles = (manifest.archives as Archive[]).map(a=>{
    const id = archiveId(PROFILES[a.profile],a.acts,a.tier,a.standalone)
    const pointer = join(dir,'evidence',pointerName(id))
    return {id,acts:a.acts.length,reuse:existsSync(pointer)?'unverified':'missing'}
  })
  return {zone,held,tapes,policy,profiles,webEligible:eligible.length}
}

export function matrix(zones:string[], soak:boolean, focused?:string[]) {
  const selected = zones.map(inventory)
  const controls = [...new Set(selected.flatMap(s=>s.held))].filter(z=>!zones.includes(z))
  const records = [...selected,...controls.map(inventory)]
  const lanes:Record<string,string[]> = {}
  function add(lane:number, ...items:string[]) {
    if (items.length) (lanes[lane] ??= []).push(...items)
  }
  for (const {zone,tapes,policy,profiles,held} of selected) {
    if (focused) {
      for (const tape of focused) {
        if (!tapes.includes(tape)) throw Error('No tape ' + zone + '/' + tape)
        add(1,zone+'/'+tape)
      }
      continue
    }
    const pool = tapes.filter(t=>soak || !policy.soakTapes.includes(t))
    add(1,...pool.map(t=>zone+'/'+t),...policy.finalTapes.map(t=>zone+'/'+t+' x2'))
    for (const {id,acts} of profiles) {
      add(9,zone+'/'+id)
      if (id.startsWith('scratch-')) {
        const names = acts <= 1 ? ['smoke'] : pool.filter(t=>soak || !id.endsWith('-standalone') ||
          isSmokeTape(t) || t.startsWith('title-') || t.includes('-code'))
        for (const t of names) {
          if (isSonicOnlyTape(json(join(root,'zones',zone,'tapes',t+'.json')))) add(2,zone+'/'+id+'/'+t)
        }
      }
      if (id.startsWith('turbowarp-hfr-')) {
        add(4,...tapes.filter(t=>t==='smoke'||t.endsWith('-tour')).map(t=>zone+'/'+id+'/'+t))
      }
    }
    const refresh = (tape:string, kind:string) => add(3,...[50,75,144].map(hz=>zone+'/'+tape+' '+kind+' '+hz))
    if (profiles.some(p=>p.id==='turbowarp-hfr')) {
      for (const t of pool.filter(t=>soak || held.length || policy.stepTapes.includes(t))) {
        refresh(t,'pre')
        if (!t.startsWith('title-')) refresh(t,'control')
      }
    }
    add(5,...policy.stepTapes.map(t=>zone+'/'+t))
    add(9,...policy.costWindows.map(w=>[zone,w.id,w.tape,w.window].filter(Boolean).join('/')))
    for (const name of held) {
      const source = records.find(s=>s.zone===name)!
      for (const t of source.tapes) {
        if (!soak && source.policy.soakTapes.includes(t)) continue
        const id = name+'/'+t
        const step = soak || source.policy.stepTapes.includes(t)
        if (step || Object.hasOwn(policy.designed,id)) add(1,zone+'/'+id)
        if (step && !t.startsWith('title-')) refresh(id,'held')
      }
      add(9,...source.policy.costWindows.filter(w=>w.id==='turbowarp')
        .map(w=>[zone,name,w.tape,w.window].filter(Boolean).join('/')))
    }
  }
  if (!focused) for (const record of records) if (record.policy.water?.reach) add(6,record.zone)
  const plan = records.map(({zone,profiles,webEligible,tapes})=>({
    zone, control:controls.includes(zone), webEligible, tapes:focused ?? tapes,
    profiles:focused || controls.includes(zone) ? profiles.filter(p=>p.id==='turbowarp') : profiles,
  }))
  const counts = Object.fromEntries(Object.entries(lanes).map(([k,v])=>[k,v.length]))
  return {plan, counts, comparisons:Object.values(counts).reduce((a,b)=>a+b,0), lanes}
}

// the four held routes need the gate's original compare maps and combined expectations
export const repairs = [
  'act1-through-launch-base-code','act1-knuckles-through-launch-base-code','act2-direct-to-code',
  'act2-tails-to-code','objects-bridge-sidekick','cnz2-title-through-icecap-to-code',
]

export function repairMatrix() {
  const work = matrix(['icecap','multi'],true)
  const expected = new Set(repairs.flatMap(id=>id.startsWith('cnz2-') ? ['multi/'+id] :
    ['icecap/'+id,'multi/icecap/'+id]))
  const items = work.lanes[1].filter(id=>expected.has(id))
  if (items.length!==expected.size || new Set(items).size!==expected.size) throw Error('Incomplete repair inventory')
  for (const row of work.plan) {
    row.tapes = row.control ? [] : row.tapes.filter(name=>repairs.includes(name))
  }
  return {...work, counts:{1:items.length} as Record<string,number>,
    comparisons:items.length,lanes:{1:items} as Record<string,string[]>}
}
