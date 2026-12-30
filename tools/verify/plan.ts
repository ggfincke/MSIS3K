// tools/verify/plan.ts
// enumerate comparison inputs before admission so the full campaign and its controls stay visible

import {existsSync, readFileSync, readdirSync, statSync} from 'node:fs'
import {join, resolve} from 'node:path'
import {archiveId, pointerName} from '../core/archives.mjs'
import {PROFILES, ZONE_ORDER} from '../core/engine.mjs'
import {campaignMultiProblems, isSonicOnlyTape, POLICY_DEFAULTS, POLICY_KEYS, PolicyCheck} from '../gate/gate-policy.mjs'
import {isSmokeTape} from '../gate/gate-verification.ts'

const root = resolve(import.meta.dirname,'../..')
const json = (path:string) => JSON.parse(readFileSync(path,'utf8'))
const campaignZones:string[] = (ZONE_ORDER as string[][]).map(entry=>entry[0])
const campaignZoneSet = new Set(campaignZones)
const skStart = campaignZones.indexOf('mushroom-hill')
if (skStart < 0) throw Error('Missing mushroom-hill in ZONE_ORDER')
const skZoneIds:string[] = campaignZones.slice(skStart)
const skZones = new Set(skZoneIds)
const originalZones = campaignZones.slice(0,skStart)
const requiredProjects = new Set([...originalZones,'multi'])
type Archive = {profile:string, acts:number[], tier:string, standalone:boolean}
type Window = {id:string, tape:string, window?:string}
type Policy = {
  finalTapes:string[], stepTapes:string[], soakTapes:string[], costWindows:Window[],
  ownTapes:boolean, designed:Record<string,unknown>, water?:{reach?:boolean}
}
// canonical standalone zones cannot list zones; combined projects must list unique held zone ids
function manifestZones(zone:string, manifest:Record<string,unknown>):string[] | null {
  if (!manifest || typeof manifest!=='object' || Array.isArray(manifest)) {
    throw Error('Invalid manifest for '+zone)
  }
  const hasZones = Object.hasOwn(manifest,'zones')
  if (campaignZoneSet.has(zone)) {
    if (hasZones) throw Error('Invalid standalone manifest for '+zone+': standalone zone manifest cannot list zones')
    return null
  }
  if (zone!=='multi' && !hasZones) return null
  const entries = manifest.zones
  if (!Array.isArray(entries) || !entries.length) {
    throw Error('Invalid multi manifest for '+zone+': zones must be a non-empty list')
  }
  const ids:string[] = []
  for (const entry of entries) {
    const id = entry && typeof entry==='object' && typeof (entry as {id?:unknown}).id==='string'
      ? (entry as {id:string}).id : ''
    if (!id) throw Error('Invalid multi manifest for '+zone+': zones must list unique zone ids')
    ids.push(id)
  }
  if (new Set(ids).size!==ids.length) {
    throw Error('Invalid multi manifest for '+zone+': zones must list unique zone ids')
  }
  return ids
}
// only an absent manifest means a folder is no project. an unreadable one stays in scope, so planning it fails
function hasManifest(zone:string) {
  try { return Boolean(statSync(join(root,'zones',zone,'manifest.json'),{throwIfNoEntry:false})) }
  catch { return true }
}
// * the original zones & multi are always in scope, so a missing one fails instead of shrinking the plan.
// other non-&K zone manifests are discovered dynamically (&K uses --campaign sk)
export const all = [...new Set([...originalZones,'multi',...readdirSync(join(root,'zones'),{withFileTypes:true})
  .filter(e=>e.isDirectory() && !skZones.has(e.name) && hasManifest(e.name)).map(e=>e.name)])].sort()

const isAbsent = (error:unknown) => (error as NodeJS.ErrnoException).code==='ENOENT'
const tapesIn = (zone:string) => readdirSync(join(root,'zones',zone,'tapes'))
  .filter(n=>n.endsWith('.json') && !n.startsWith('probe-') && n!=='gate.json').map(n=>n.slice(0,-5)).sort()
// a held &K zone may have no tapes folder yet; its routes run under --campaign sk
function heldTapes(zone:string) {
  try { return tapesIn(zone) }
  catch (error) { if (skZones.has(zone) && isAbsent(error)) return []; throw error }
}
// * the gate's own policy checks, so a tape or archive it would refuse fails here instead of shrinking the plan.
// only a custom project may lack gate.json, & it runs the defaults
function policyOf(zone:string, ids:string[], tapes:string[], held:string[]):Policy {
  const path = join(root,'zones',zone,'tapes/gate.json')
  let text:string
  try { text = readFileSync(path,'utf8') }
  catch (error) { if (isAbsent(error) && !requiredProjects.has(zone)) return {...POLICY_DEFAULTS}; throw error }
  const policy = JSON.parse(text), unknown = Object.keys(policy).filter(key=>!POLICY_KEYS.includes(key))
  if (unknown.length) throw Error(path+' has unknown keys '+unknown.join(', '))
  const problems = new PolicyCheck(zone,ids,tapes,Object.fromEntries(held.map(id=>[id,heldTapes(id)]))).runAll(policy)
  if (problems.length) throw Error(path+': '+problems.join('; '))
  return {...POLICY_DEFAULTS,...policy}
}

function inventory(zone:string) {
  const dir = join(root,'zones',zone)
  const manifest = json(join(dir,'manifest.json'))
  const listed = manifestZones(zone,manifest)
  const isMulti = listed!==null
  const manifestHeld:string[] = listed ?? []
  const profiles = (manifest.archives as Archive[]).map(a=>{
    const id = archiveId(PROFILES[a.profile],a.acts,a.tier,a.standalone)
    const pointer = join(dir,'evidence',pointerName(id))
    return {id,acts:a.acts.length,reuse:existsSync(pointer)?'unverified':'missing'}
  })
  if (isMulti) {
    const problems = campaignMultiProblems({
      zoneId:manifest.id ?? zone, zoneIds:manifestHeld, archiveIds:profiles.map(p=>p.id),
      zoneOrder:campaignZones, skZones:skZoneIds, requireFullSk:false,
    })
    // the policy check only looks at campaigns w/ &K zones, so a partial one w/o them is refused here
    if (zone==='multi' && manifestHeld.filter(id=>originalZones.includes(id)).join()!==originalZones.join()) {
      problems.push('must hold '+originalZones.join(', ')+' once each in order')
    }
    if (problems.length) throw Error('Invalid multi manifest for '+zone+': '+problems.join('; '))
  }
  const held = manifestHeld.filter(id=>!skZones.has(id))
  const ownTapes = tapesIn(zone)
  const policy = policyOf(zone,profiles.map(p=>p.id),ownTapes,manifestHeld)
  const tapes = isMulti && !policy.ownTapes ? [] : ownTapes
  const eligible = tapes.filter(t=>!policy.soakTapes.includes(t) && !t.startsWith('title-'))
  return {zone,isMulti,held,tapes,policy,profiles,webEligible:eligible.length}
}

export function matrix(zones:string[], soak:boolean, focused?:string[]) {
  const selected = zones.map(inventory)
  if (focused && selected.some(s=>s.isMulti)) throw Error('Choose one standalone zone for focused checks')
  const controls = [...new Set(selected.flatMap(s=>s.held))].filter(z=>!zones.includes(z))
  const records = [...selected,...controls.map(inventory)]
  const lanes:Record<string,string[]> = {}
  function add(lane:number, ...items:string[]) {
    if (items.length) (lanes[lane] ??= []).push(...items)
  }
  for (const {zone,isMulti,tapes,policy,profiles,held} of selected) {
    if (focused) {
      for (const tape of focused) {
        if (!tapes.includes(tape)) throw Error('No tape ' + zone + '/' + tape)
        add(1,zone+'/'+tape)
      }
      continue
    }
    const hasTw = profiles.some(p=>p.id==='turbowarp')
    const hasHfr = hasTw && profiles.some(p=>p.id==='turbowarp-hfr')
    const pool = tapes.filter(t=>soak || !policy.soakTapes.includes(t))
    if (hasTw) add(1,...pool.map(t=>zone+'/'+t),...policy.finalTapes.filter(t=>tapes.includes(t)).map(t=>zone+'/'+t+' x2'))
    for (const {id,acts} of profiles) {
      add(9,zone+'/'+id)
      if (id.startsWith('scratch-')) {
        const names = acts <= 1 ? tapes.filter(t=>t==='smoke') : pool.filter(t=>soak || !id.endsWith('-standalone') ||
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
    if (hasHfr) {
      for (const t of pool.filter(t=>soak || isMulti || policy.stepTapes.includes(t))) {
        refresh(t,'pre')
        if (!t.startsWith('title-')) refresh(t,'control')
      }
    }
    if (hasTw) add(5,...policy.stepTapes.filter(t=>tapes.includes(t)).map(t=>zone+'/'+t))
    add(9,...policy.costWindows.filter(w=>profiles.some(p=>p.id===w.id) && tapes.includes(w.tape))
      .map(w=>[zone,w.id,w.tape,w.window].filter(Boolean).join('/')))
    for (const name of held) {
      const source = records.find(s=>s.zone===name)!
      if (source.isMulti) throw Error('Invalid held zone '+name+': held zone must be standalone')
      if (!hasTw) continue
      if (!source.profiles.some(p=>p.id==='turbowarp')) throw Error('Held zone '+name+' lacks turbowarp profile')
      for (const t of source.tapes) {
        if (!soak && source.policy.soakTapes.includes(t)) continue
        const id = name+'/'+t
        const step = soak || source.policy.stepTapes.includes(t)
        if (step || Object.hasOwn(policy.designed,id)) add(1,zone+'/'+id)
        if (hasHfr && step && !t.startsWith('title-')) refresh(id,'held')
      }
      add(9,...source.policy.costWindows.filter(w=>w.id==='turbowarp' && source.tapes.includes(w.tape))
        .map(w=>[zone,name,w.tape,w.window].filter(Boolean).join('/')))
    }
  }
  if (!focused) for (const record of records) if (!record.isMulti && record.policy.water?.reach) add(6,record.zone)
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
