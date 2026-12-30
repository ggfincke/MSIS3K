// tools/gate/sk-diagnostics.ts
// check seeded contacts, control samples and recovery independently of input-only campaign clears

import {requireSkCheckpoint, SK_FIRST, SK_HANDOFFS, SK_ZONES, skIntField, type SkEvidence, type SkExpectedIdentities, type SkState} from '../replay/sk-replay.ts'
import {boolBit, diagnostics, finiteField, giantRings, modes, openContact, requireReturn, requireTransfers, ringPaid, sameHold} from './sk-routes.ts'

const REWARD_FIELDS = ['s3k_special_count','s3k_special_last','s3k_emeralds','s3k_emerald_count','s3k_zone_emerald','rings'] as const
const REQUIRED_INPUTS = ['s3k_held_jump','s3k_held_boost'] as const
const OPTIONAL_INPUTS = ['knux_special_raw','knux_special_raw_edge','tails_fire_held'] as const
const REQUIRED_EDGES = ['edge_z','edge_x','edge_down'] as const
// the hook marker can choose a target before the player fires. only the grapple advances its age
const OPTIONAL_ACTIONS = ['homing_active','boost_active','air_boost_ticks','air_dash_ticks','stomp_active','s3k_shield_action',
  'knux_special','knux_special_edge','knux_dig_active','tails_fire_ticks','tails_hook_age'] as const

function sameRewards(state:SkState, first:SkState) {
  return REWARD_FIELDS.every(field=>skIntField(state,field)===skIntField(first,field))
}

function liveOnMap(state:SkState, zone:number, act:number) {
  return state.mode==='play' && skIntField(state,'s3k_dead')===0 &&
    skIntField(state,'s3k_zone_index')===zone && skIntField(state,'s3k_act')===act
}

// require the full hold, a clean departure on the same map, and an unrewarded return before the next award
function requireRecontact(
  ticks:SkEvidence['ticks'],
  index:number,
  limit:number,
  zone:number,
  act:number,
  near:(state:SkState)=>boolean,
  full:boolean,
) {
  const first = ticks[index].after
  const key = skIntField(first,'s3k_special_last')
  const released = index+(full?0:221)
  if (released>=limit) throw Error('Missing hold or release at '+key)
  for (let i=index;i<=released;i++) {
    const {before,after} = ticks[i]
    if (!liveOnMap(after,zone,act) || skIntField(after,'s3k_ring_hold')!==released-i ||
        !sameRewards(after,first) ||
        i>index && (!liveOnMap(before,zone,act) || skIntField(before,'s3k_ring_hold')!==released-i+1 ||
          !sameRewards(before,first) || !sameHold(first,before) || i<released && !sameHold(before,after))) throw Error('Missing hold or release at '+key)
  }
  let departed = full, returned = false
  for (let i=released+1;i<limit;i++) {
    const {before,after} = ticks[i]
    if (!liveOnMap(before,zone,act) || !liveOnMap(after,zone,act) ||
        skIntField(before,'s3k_ring_hold')!==0 || skIntField(after,'s3k_ring_hold')!==0 ||
        ((!returned || full) && (!sameRewards(before,first) || !sameRewards(after,first))) ||
        near(after) && skIntField(after,'rings')>=skIntField(before,'rings')+50)
      throw Error('Changed giant ring reward at '+key)
    if (!openContact(before) || !openContact(after)) continue
    if (!departed) {
      if (Number.isFinite(finiteField(after,'player_x')) && Number.isFinite(finiteField(after,'player_y')) &&
          !near(after)) departed = true
    } else if (near(after)) {
      returned = true
    }
  }
  if (!departed) throw Error('Never left giant ring '+key)
  if (!returned) throw Error('Missing recontact at '+key)
}

function contacts({route,ticks,transfers}:SkEvidence) {
  if (transfers.length) throw Error('Unexpected map transfer in '+route.id)
  const [zoneName,name] = route.id.split('/')
  const full = name==='giant-ring-full'
  const act = full ? 1 : Number(name[3])
  const zone = SK_FIRST+SK_ZONES.indexOf(zoneName)
  const pending = giantRings(zone,act)
  const awards:Array<{index:number,key:number,near:(state:SkState)=>boolean}> = []
  for (const [i,{before,after}] of ticks.entries()) {
    const beforeCount = skIntField(before,'s3k_special_count')
    const count = skIntField(after,'s3k_special_count')
    if (beforeCount!==awards.length || !Number.isSafeInteger(count))
      throw Error('Invalid giant ring count at tick '+ticks[i].tick)
    if (count===beforeCount) {
      if (skIntField(after,'s3k_emeralds')!==skIntField(before,'s3k_emeralds') ||
          skIntField(after,'s3k_emerald_count')!==skIntField(before,'s3k_emerald_count') ||
          skIntField(after,'s3k_ring_hold')>skIntField(before,'s3k_ring_hold'))
        throw Error('Unexpected giant ring reward outside contact')
      continue
    }
    const key = skIntField(after,'s3k_special_last')
    const near = pending.get(key)
    if (!liveOnMap(before,zone,act) || !liveOnMap(after,zone,act) || !near || !near(after) || count!==beforeCount+1 ||
        !ringPaid(before,after,skIntField(before,'s3k_emeralds')))
      throw Error('Wrong or duplicate placement '+key)
    const prior = full ? 7 : awards.length
    const total = full ? 7 : prior+1
    if (skIntField(before,'s3k_emerald_count')!==prior || skIntField(before,'s3k_emeralds')!==2**prior-1 ||
        skIntField(after,'s3k_emerald_count')!==total || skIntField(after,'s3k_emeralds')!==2**total-1 ||
        (full ? boolBit(after,'s3k_zone_emerald')!==boolBit(before,'s3k_zone_emerald') : boolBit(after,'s3k_zone_emerald')!==1) ||
        !(skIntField(before,'rings')>=0 && skIntField(before,'rings')<=999) ||
        skIntField(after,'rings')!==Math.min(999,skIntField(before,'rings')+(full?50:0)))
      throw Error('Wrong giant ring reward')
    pending.delete(key)
    awards.push({index:i,key,near})
  }
  if (full ? awards.length!==1 : pending.size!==0) throw Error('Missing giant ring contacts')
  for (let k=0;k<awards.length;k++) {
    const {index,near} = awards[k]
    requireRecontact(ticks,index,awards[k+1]?.index ?? ticks.length,zone,act,near,full)
  }
  return {awarded:awards.map(row=>row.key),duplicate:true}
}

function leakedAction(before:SkState, after:SkState, afterChord:boolean) {
  // s3k_super_tick clears edges and cancels air moves, so inspect the poll result too
  for (const state of [before,after]) {
    if (REQUIRED_INPUTS.some(field=>boolBit(state,field)!==0) ||
        REQUIRED_EDGES.some(field=>boolBit(state,field)!==0) ||
        skIntField(state,'s3k_char_state')!==0 || skIntField(state,'s3k_assist')!==0) return true
    if (OPTIONAL_INPUTS.some(field=>Object.hasOwn(state,field) && boolBit(state,field)!==0) ||
        OPTIONAL_ACTIONS.some(field=>Object.hasOwn(state,field) && boolBit(state,field)!==0)) return true
    if (['homing','stomp','glide','fly','swim'].includes(String(state.player_pose))) return true
    if (afterChord && (skIntField(state,'s3k_jump_queued')!==0 || skIntField(state,'s3k_boost_queued')!==0)) return true
  }
  return false
}

function form({route,samples,ticks}:SkEvidence) {
  const mode = modes.indexOf(route.id.split('-').at(-1)!)
  const frameSamples = samples.filter(sample=>sample.kind==='frame')
  const keyByFrame = new Map(frameSamples.map(sample=>[sample.frame,
    boolBit(sample.physical,'s3k_sample_jump')+2*boolBit(sample.physical,'s3k_sample_boost')]))
  if (mode<0) {
    const transformed = ticks.some(({before,after})=>boolBit(before,'s3k_super_active')!==0 ||
      boolBit(after,'s3k_super_active')!==0 || boolBit(before,'s3k_super_chord')!==0 ||
      boolBit(after,'s3k_super_chord')!==0)
    const queued = frameSamples.some(sample=>skIntField(sample.resolved,'s3k_pair_queued')!==0)
    const openingBlocked = ticks.some(row=>row.before.mode==='play' && skIntField(row.before,'s3k_act')===1 &&
      boolBit(row.before,'obj_boss_controlled')===1 && skIntField(row.before,'s3k_emeralds')===127 &&
      skIntField(row.before,'rings')>=50 && keyByFrame.get(row.frame)===3)
    const pauseBlocked = ticks.some(row=>row.before.mode==='pause' && skIntField(row.before,'s3k_emeralds')===127 &&
      skIntField(row.before,'rings')>=50 && keyByFrame.get(row.frame)===3)
    if (transformed || queued || !openingBlocked || !pauseBlocked || ticks.at(-1)?.after.mode!=='play')
      throw Error('Missing blocked chord or illegal transformation')
    return {blocked:true}
  }
  const active = ticks.findIndex(row=>boolBit(row.after,'s3k_super_active')===1)
  const start = ticks[active]
  const first = mode%2===0 ? 1 : 2
  const charId = mode<2 ? 0 : mode-1
  const chordIdx = frameSamples.findIndex((sample,i)=>i>0 && keyByFrame.get(sample.frame)===3 &&
    keyByFrame.get(frameSamples[i-1].frame)===first && (i<2 || keyByFrame.get(frameSamples[i-2].frame)===0))
  const chordFrame = chordIdx>=0 ? frameSamples[chordIdx].frame : 0
  const prevFrame = chordIdx>=0 ? frameSamples[chordIdx-1].frame : 0
  if (!start || !chordFrame || ticks.find(row=>row.frame>=chordFrame)!==start ||
      !liveOnMap(start.before,SK_FIRST,2) || !liveOnMap(start.after,SK_FIRST,2) ||
      boolBit(start.before,'s3k_super_active')!==0 || boolBit(start.before,'grounded')!==0 ||
      skIntField(start.before,'s3k_character')!==mode || skIntField(start.after,'s3k_character')!==mode ||
      skIntField(start.before,'s3k_char')!==charId || skIntField(start.after,'s3k_char')!==charId ||
      boolBit(start.before,'s3k_super_chord')!==1 || skIntField(start.before,'s3k_emeralds')!==127 ||
      !(skIntField(start.before,'rings')>=50) || boolBit(start.after,'s3k_super_chord')!==0 ||
      skIntField(frameSamples[chordIdx].resolved,'s3k_pair_queued')!==1 ||
      skIntField(start.after,'s3k_super_ticks')!==60)
    throw Error('Missing physical chord or transformation')
  // the pending first button and both spent buttons must stay silent through release, including multi-tick frames
  const releaseIdx = frameSamples.findIndex((sample,i)=>i>chordIdx && keyByFrame.get(sample.frame)===0)
  const releaseFrame = releaseIdx>=0 ? frameSamples[releaseIdx].frame : 0
  const released = ticks.find(row=>row.frame>=releaseFrame)
  const queued = frameSamples.slice(chordIdx,releaseIdx+1).some(({resolved})=>
    ['s3k_jump_queued','s3k_boost_queued'].some(field=>Object.hasOwn(resolved,field) && skIntField(resolved,field)!==0))
  if (!releaseFrame || !released || queued || ticks.some(({frame,before,after})=>frame>=prevFrame && frame<=released.frame &&
      leakedAction(before,after,frame>=chordFrame)))
    throw Error('Ordinary action leaked through transformation')
  const drain = ticks[active+60]
  const depleted = ticks.slice(active+61).some(({before,after})=>boolBit(before,'s3k_super_active')===1 &&
    skIntField(before,'rings')===1 && boolBit(after,'s3k_super_active')===0 &&
    skIntField(after,'rings')===0 && skIntField(after,'s3k_super_ticks')===0)
  const birdsOk = mode===2
    ? ticks.some(row=>boolBit(row.after,'s3k_super_active')===1 && boolBit(row.after,'bird_active')===1) &&
      boolBit(ticks.at(-1)?.after,'bird_active')===0
    : !ticks.some(row=>Object.hasOwn(row.after,'bird_active') && boolBit(row.after,'bird_active')!==0)
  if (!drain || boolBit(drain.before,'s3k_super_active')!==1 || boolBit(drain.after,'s3k_super_active')!==1 ||
      skIntField(drain.before,'s3k_super_ticks')!==1 ||
      skIntField(drain.before,'rings')!==skIntField(start.after,'rings') ||
      skIntField(drain.after,'rings')!==skIntField(start.after,'rings')-1 ||
      skIntField(drain.after,'s3k_super_ticks')!==61 || !depleted ||
      boolBit(ticks.at(-1)?.after,'s3k_super_active')!==0 || !birdsOk)
    throw Error('Missing drain, depletion or birds')
  return {mode,at:start.tick,drain:drain.tick}
}

function retry({route,samples,ticks,transfers}:SkEvidence, events?:SkExpectedIdentities['events']) {
  const chase = route.id==='death-egg/wrap-retry'
  const zone = chase ? 14 : 13
  if (chase) {
    requireTransfers({route,samples,ticks,transfers},['13/2','13/3','14/1'],1,events)
    if (skIntField(ticks[transfers[1].tick-1]?.before ?? {},'s3k_emeralds')!==127)
      throw Error('Missing earned chase entry')
  }
  const live = ticks.filter(row=>skIntField(row.before,'s3k_zone_index')===zone && row.before.mode==='play')
  const event = live.findIndex(({before,after})=>chase ?
    finiteField(before,'ddz_left')-finiteField(after,'ddz_left')>8100 &&
    finiteField(before,'player_x')-finiteField(after,'player_x')>8100 &&
    boolBit(after,'s3k_ddz_active')===1 : skIntField(before,'s3k_gravity')===1 && skIntField(after,'s3k_gravity')===-1)
  const death = live.findIndex(({before,after},i)=>i>event && skIntField(after,'deaths')===skIntField(before,'deaths')+1 &&
    skIntField(after,'s3k_dead')>0)
  if (event<0 || death<0 || !live.slice(death+1).some(({before,after})=>skIntField(after,'lives')===skIntField(live[event].after,'lives')-1 &&
      skIntField(after,'s3k_respawns')===skIntField(before,'s3k_respawns')+1 &&
      skIntField(after,'s3k_dead')===0 && skIntField(after,'s3k_gravity')===1 &&
      (!chase || boolBit(after,'s3k_ddz_active')===1))) throw Error('Missing gravity or wrap and live retry')
  return {event:live[event].tick}
}

export function checkDiagnostic(evidence:SkEvidence, events?:SkExpectedIdentities['events']) {
  const {id} = evidence.route
  if (!diagnostics.includes(id)) throw Error('Unknown diagnostic '+id)
  if (id.endsWith('star-post')) {
    const post = requireSkCheckpoint(evidence,true)
    const outsideAct1 = evidence.ticks.some(({before,after})=>[before,after].some(state=>
      ['acts','code','code_character'].includes(String(state.mode)) ||
      (['play','pause','options'].includes(String(state.mode)) &&
        (skIntField(state,'s3k_zone_index')!==SK_FIRST || skIntField(state,'s3k_act')!==1 ||
          ['s3k_saved_act','s3k_act_shown','s3k_saved_shown'].some(field=>Object.hasOwn(state,field) && skIntField(state,field)!==1)))))
    if (evidence.route.zone!==SK_FIRST || post.zone!==SK_FIRST || post.act!==1 || evidence.transfers.length || outsideAct1)
      throw Error('Expected Mushroom Hill Act 1')
    return post
  }
  if (id.includes('giant-ring')) return contacts(evidence)
  if (id.includes('/super-')) return form(evidence)
  if (id.endsWith('-retry')) return retry(evidence,events)
  if (id.includes('/ending-')) {
    const mode = modes.indexOf(id.split('-').at(-2)!)
    const complete = id.endsWith('-complete')
    const path = mode===3 ? ['12/2'] : ['13/2','13/3',...complete && mode<2 ? ['14/1'] : []]
    requireTransfers(evidence,path,mode,events)
    if (!evidence.ticks.some(({after})=>after.mode==='ending' && skIntField(after,'s3k_ending_character')===mode &&
        boolBit(after,'s3k_ending_complete')===Number(complete) && skIntField(after,'s3k_ending_ticks')>=540 &&
        skIntField(after,'s3k_emeralds')===(complete?127:63)) || evidence.ticks.at(-1)?.after.mode!=='title')
      throw Error('Missing seeded ending or title')
    requireReturn(evidence.ticks,evidence.ticks.findIndex(row=>row.after.mode==='ending'),evidence.samples,events)
    return {mode,complete,path}
  }
  const exit = SK_HANDOFFS.includes(id)
  const mode = exit ? id.endsWith('knuckles') ? 3 : 1 : modes.indexOf(id.split('-').at(-1)!)
  requireTransfers(evidence,exit?['6/2','7/1']:['7/2','8/1'],mode,events)
  const arrival = evidence.ticks.find(({before})=>before.mode==='play' &&
    skIntField(before,'s3k_zone_index')===(exit?7:8))?.before
  if (!arrival || arrival.s3k_code!=='' || skIntField(arrival,'lives')!==(exit?6:3) ||
      skIntField(arrival,'score')!==(exit?63647:31100) || skIntField(arrival,'s3k_emeralds')!==(exit?5:0) ||
      skIntField(arrival,'s3k_emerald_count')!==(exit?2:0)) throw Error('Wrong carried progress at '+id)
  return {mode,transfers:evidence.transfers}
}
