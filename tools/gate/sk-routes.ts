// tools/gate/sk-routes.ts
// keep input-only campaigns separate from seeded checks and require each physical handoff in order

import {isDeepStrictEqual} from 'node:util'
import {existsSync, readFileSync, realpathSync} from 'node:fs'
import {join, resolve} from 'node:path'
import {zones} from '../../web/maps.ts'
import {KEY_LAYOUTS} from '../core/engine.mjs'
import {normalizeTape} from '../replay/tape.mjs'
import {
  SK_FIRST, SK_HANDOFFS, SK_RATES, SK_ZONES, skIntField, skTapeId, skWaitWrites,
  type SkEvidence, type SkExpectedIdentities, type SkSample, type SkState, type SkTick, type SkTransfer,
} from '../replay/sk-replay.ts'
import {digest} from '../verify/batch.ts'
import {SK_RUNTIME} from '../verify/entry.ts'

const root = resolve(import.meta.dirname,'../..')
export const modes = ['duo','sonic','tails','knuckles']
export const rates = [60,...SK_RATES]
const outcomes = modes.flatMap((name,mode)=>['incomplete','complete'].map(result=>({
  id:'mushroom-hill/campaign-'+name+'-'+result,mode,complete:result==='complete',
})))
export const campaigns = outcomes.map(row=>row.id)
export const diagnostics = [
  ...SK_HANDOFFS,
  ...modes.flatMap(mode=>['complete','incomplete'].map(result=>
    (mode==='knuckles'?'sky-sanctuary':'death-egg')+'/ending-'+mode+'-'+result)),
  'mushroom-hill/act1-star-post',
  ...SK_ZONES.slice(0,4).flatMap(zone=>[1,2].map(act=>zone+'/act'+act+'-giant-rings')),
  ...modes.map(mode=>'mushroom-hill/super-'+mode),'mushroom-hill/super-blocked',
  ...modes.map(mode=>'mushroom-hill/act2-into-fbz1-'+mode),
  'mushroom-hill/giant-ring-full','death-egg/gravity-retry','death-egg/wrap-retry',
]
export const requiredRoutes = [...campaigns,...diagnostics]

/** @internal Parse a finite numeric stage field, rejecting empty strings and booleans. */
export function finiteField(state:SkState|undefined, name:string):number {
  if (!state || !Object.hasOwn(state,name)) return NaN
  const value = state[name]
  if (typeof value==='number') return Number.isFinite(value) ? value : NaN
  if (typeof value==='string' && value.trim()!=='') {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : NaN
  }
  return NaN
}

/** @internal Parse a Scratch/TW 0/1 or boolean flag, rejecting missing or empty values. */
export function boolBit(state:SkState|undefined, name:string):number {
  if (!state || !Object.hasOwn(state,name)) return NaN
  const value = state[name]
  if (typeof value==='boolean') return value ? 1 : 0
  if (value===0 || value===1) return value
  if (typeof value==='string') {
    const text = value.trim()
    if (text==='0' || text==='false') return 0
    if (text==='1' || text==='true') return 1
  }
  return NaN
}

export function selectRoutes(routes?:string, diagnostic?:string) {
  if (SK_FIRST!==7 || SK_ZONES.join(',')!==SK_RUNTIME || !isDeepStrictEqual(rates,[60,50,75,144]) ||
      !isDeepStrictEqual(SK_HANDOFFS,['multi/lbz2-ending-into-mhz1','multi/lbz2-glide-into-mhz1-knuckles']))
    throw Error('Unexpected campaign inventory')
  const ids = diagnostic!==undefined ? diagnostic.split(',') : routes?.split(',') ?? requiredRoutes
  if (!ids.length || new Set(ids).size!==ids.length || ids.some(id=>!skTapeId(id)) ||
      (diagnostic!==undefined ? routes!==undefined || ids.some(id=>!diagnostics.includes(id)) :
        !isDeepStrictEqual(ids.toSorted(),requiredRoutes.toSorted()))) throw Error('Invalid or incomplete &K routes')
  return ids
}

export function checkTape(id:string, tape:Parameters<typeof normalizeTape>[0]) {
  if (!requiredRoutes.includes(id)) throw Error('Unrelated route '+id)
  const input = normalizeTape(tape)
  if (input.localStorage!==undefined || !tape.inputs.length) throw Error('Unexpected storage or empty tape '+id)
  const seeds = tape.inputs.filter(row=>'set' in row)
  if (campaigns.includes(id)) {
    if (seeds.length || !tape.inputs.every(row=>'key' in row || 'pad' in row))
      throw Error('Expected input-only route '+id)
  } else if (!seeds.length) throw Error('Expected seeded diagnostic '+id)
  for (const {set,tick} of seeds) {
    if (id==='mushroom-hill/act1-star-post') {
      for (const field of ['s3k_act','s3k_act_request','s3k_saved_act','s3k_act_shown','s3k_saved_shown']) {
        if (field in set && skIntField(set,field)!==1) throw Error('Expected Mushroom Hill Act 1')
      }
    }
    if ('s3k_ddz_entry' in set || 's3k_ddz_active' in set || 's3k_zone_index' in set &&
        (!SK_HANDOFFS.includes(id) || tick!==1 || skIntField(set,'s3k_zone_index')!==6))
      throw Error('Unexpected zone seed '+id)
  }
  return input.ticks
}

export function readRoute(id:string) {
  if (!requiredRoutes.includes(id)) throw Error('Unrelated route '+id)
  const [zone,name] = id.split('/')
  const path = join(root,'zones',zone,'tapes',name+'.json')
  if (!existsSync(path)) throw Error('Missing route tape '+id+': '+path)
  if (realpathSync(path)!==path) throw Error('Noncanonical route '+id)
  const bytes = readFileSync(path)
  let parsed:Parameters<typeof normalizeTape>[0]
  try { parsed = JSON.parse(bytes.toString('utf8')) } catch (error) {
    throw Error('Invalid JSON in route tape '+id+': '+(error instanceof Error ? error.message : String(error)))
  }
  try {
    return {id,path,sha256:digest(bytes),ticks:checkTape(id,parsed)}
  } catch (error) {
    throw Error('Invalid route tape '+id+': '+(error instanceof Error ? error.message : String(error)))
  }
}

const map = (state:SkState) => {
  const zone = skIntField(state,'s3k_zone_index'), act = skIntField(state,'s3k_act')
  return Number.isSafeInteger(zone) && Number.isSafeInteger(act) ? zone+'/'+act : ''
}

const RING_COUNTS = [[5,6],[2,2],[7,4],[3,5]]
const SPILL_POOL = 32
type Placement = {id:number,subtype:number,x:number,y:number}
type RingPoint = {x:number,y:number,hidden?:boolean}
type GiantRingEntry = {x:number,y:number,near:(state:SkState)=>boolean}
type ActRingInventory = {
  giant:Map<number,GiantRingEntry>
  ordinary:RingPoint[]
  monitors:RingPoint[]
  shieldMonitors:RingPoint[]
  cargo:number
}
const actInventoryCache = new Map<string,ActRingInventory>()

function foldActY(dy:number, zone:number, act:number) {
  return zone===9 && act===2 ? ((dy+1024)%2048+2048)%2048-1024 : dy
}

function inNearby(state:SkState, x:number, y:number, zone:number, act:number) {
  const dx = finiteField(state,'player_x')-x, dy = foldActY(finiteField(state,'player_y')+y,zone,act)
  return Math.abs(dx)<800 && Math.abs(dy)<560
}

function actRingInventory(zone:number, act:number):ActRingInventory {
  const cacheKey = zone+'/'+act
  const cached = actInventoryCache.get(cacheKey)
  if (cached) return cached
  const count = RING_COUNTS[zone-SK_FIRST]?.[act-1]
  if (!count) throw Error('No giant rings on map '+zone+'/'+act)
  const {id,issuer} = zones[zone-1]
  const actDir = join(root,'reference',id,'decoded','act'+act)
  const path = join(actDir,'objects.json')
  if (!existsSync(path)) throw Error('Missing decoded giant ring placements for '+id+'/'+act+': '+path)
  let rows:Placement[]
  try { rows = JSON.parse(readFileSync(path,'utf8')) } catch (error) {
    throw Error('Unreadable giant ring placements for '+id+'/'+act+': '+(error instanceof Error ? error.message : String(error)))
  }
  const ringsPath = join(actDir,'rings.json')
  if (!existsSync(ringsPath)) throw Error('Missing decoded ring placements for '+id+'/'+act+': '+ringsPath)
  let layoutRings:Array<{x:number,y:number}>
  try { layoutRings = JSON.parse(readFileSync(ringsPath,'utf8')) } catch (error) {
    throw Error('Unreadable ring placements for '+id+'/'+act+': '+(error instanceof Error ? error.message : String(error)))
  }
  if (!Array.isArray(layoutRings) || layoutRings.some(r=>!r || !Number.isSafeInteger(r.x) || !Number.isSafeInteger(r.y)))
    throw Error('Invalid ring placement list on '+id+'/'+act)
  const giant = new Map<number,GiantRingEntry>()
  const ordinary:RingPoint[] = layoutRings.map(({x,y})=>({x,y}))
  const monitors:RingPoint[] = [], shieldMonitors:RingPoint[] = []
  let cargo = 0
  for (const row of rows) {
    if (row.id===133) {
      const {subtype,x,y} = row
      const key = (issuer*256+act)*256+subtype
      if (![subtype,x,y].every(Number.isSafeInteger) || subtype<0 || subtype>255 || giant.has(key))
        throw Error('Invalid giant ring placement '+key)
      giant.set(key,{x,y,near:state=>{
        // check_playerinrange includes left and top. scratch y increases upwards
        const dx = finiteField(state,'player_x')-x, dy = foldActY(finiteField(state,'player_y')+y,zone,act)
        return skIntField(state,'s3k_zone_index')===zone && skIntField(state,'s3k_act')===act &&
          dx>=-24 && dx<24 && dy>-40 && dy<=40
      }})
    } else if (row.id===0) {
      if (!Number.isSafeInteger(row.x) || !Number.isSafeInteger(row.y)) throw Error('Invalid stray ring on '+id+'/'+act)
      ordinary.push({x:row.x,y:row.y})
    } else if ((row.id===1 || row.id===128) && row.subtype===3) {
      if (!Number.isSafeInteger(row.x) || !Number.isSafeInteger(row.y)) throw Error('Invalid ring monitor on '+id+'/'+act)
      monitors.push({x:row.x,y:row.y,hidden:row.id===128})
    } else if ((row.id===1 || row.id===128) && [5,6,7].includes(row.subtype)) {
      if (!Number.isSafeInteger(row.x) || !Number.isSafeInteger(row.y)) throw Error('Invalid shield monitor on '+id+'/'+act)
      shieldMonitors.push({x:row.x,y:row.y,hidden:row.id===128})
    } else if (zone===8 && row.id===207 && row.subtype===1) {
      // zones/flying-battery/objects/registry.py spawns 6 cargo rings for subtype-1 egg prisons
      cargo += 6
    }
  }
  if (giant.size!==count) throw Error('Unexpected giant ring inventory on '+id+'/'+act)
  const entry:ActRingInventory = {giant,ordinary,monitors,shieldMonitors,cargo}
  actInventoryCache.set(cacheKey,entry)
  return entry
}

/** @internal Match the engine's issuer, internal act and raw subtype, including zero and the high bit. */
export function giantRings(zone:number, act:number) {
  const {giant} = actRingInventory(zone,act)
  return new Map([...giant].map(([key,entry])=>[key,entry.near]))
}

// engine/core/campaign.py ZONE_CARRIED: run state plus menu and display-rate options preserved across zone entries
const OPTIONS_ONLY_INT = ['opt_keys','sfx_volume','voice_volume']
const OPTIONS_ONLY_BIT = ['opt_shake','opt_flash','opt_timer','opt_detail','opt_pad','opt_voice']
const HOST_STEPS = {hfr_lead_frames:[0,8,16],hfr_fall_frames:[0,3,6]}
const HOST_ONLY_INT = Object.keys(HOST_STEPS)
const HOST_ONLY_BIT = ['hfr_web_menu','hfr_hud','hfr_boost_trails','hfr_allow_boost']
const CARRIED = ['lives','score','s3k_emeralds','s3k_emerald_count','s3k_character']
const OPTION_INT_IF_RECORDED = [...OPTIONS_ONLY_INT,'music_volume','opt_music_last',...HOST_ONLY_INT]
const OPTION_BIT_IF_RECORDED = ['hfr_smooth',...OPTIONS_ONLY_BIT,...HOST_ONLY_BIT]
// menus.py adds each channel's exact default. web/settings.ts also offers five-point steps
const volumeSteps = (initial:number) => [...Array.from({length:11},(_,i)=>10*i),initial].sort((a,b)=>a-b)
const MUSIC_STEPS = volumeSteps(95)
const VOLUME_STEPS = {music_volume:MUSIC_STEPS,sfx_volume:volumeSteps(32),voice_volume:volumeSteps(46)}
const MENU_PADS = ['s3k_pad_a','s3k_pad_b','s3k_pad_start','s3k_pad_select'] as const
const ALL_PADS = [
  ...MENU_PADS,
  's3k_pad_left','s3k_pad_right','s3k_pad_up','s3k_pad_down','s3k_pad_jump','s3k_pad_boost',
] as const

function validOptionValues(state:SkState) {
  if (Object.hasOwn(state,'opt_keys') && ![1,2,3].includes(skIntField(state,'opt_keys'))) return false
  const web = boolBit(state,'hfr_web_menu')===1
  const volume = (value:number, steps:number[]) => steps.includes(value) ||
    web && value>=0 && value<=100 && value%5===0
  for (const [name,steps] of Object.entries(VOLUME_STEPS)) {
    if (Object.hasOwn(state,name) && !volume(skIntField(state,name),steps)) return false
  }
  if (Object.hasOwn(state,'opt_music_last')) {
    const last = skIntField(state,'opt_music_last')
    if (!(last>0 && volume(last,MUSIC_STEPS))) return false
  }
  for (const [name,steps] of Object.entries(HOST_STEPS)) {
    if (Object.hasOwn(state,name) && !steps.includes(skIntField(state,name))) return false
  }
  for (const name of OPTION_BIT_IF_RECORDED) {
    if (Object.hasOwn(state,name)) {
      const bit = boolBit(state,name)
      if (bit!==0 && bit!==1) return false
    }
  }
  return true
}

function padDisabled(state:SkState|undefined) {
  if (!state) return false
  return (Object.hasOwn(state,'opt_pad') && boolBit(state,'opt_pad')===0) ||
    (Object.hasOwn(state,'hfr_web_menu') && boolBit(state,'hfr_web_menu')===1)
}

function optionalSame(left:SkState, right:SkState, names:string[], same:(name:string)=>boolean) {
  return names.every(name=>!Object.hasOwn(left,name) && !Object.hasOwn(right,name) || same(name))
}

function sameOptions(left:SkState, right:SkState) {
  const sameInt = (name:string) => skIntField(left,name)===skIntField(right,name)
  const sameBit = (name:string) => boolBit(left,name)===boolBit(right,name)
  return optionalSame(left,right,OPTION_INT_IF_RECORDED,sameInt) &&
    optionalSame(left,right,OPTION_BIT_IF_RECORDED,sameBit)
}

function sameRun(left:SkState, arrived:SkState) {
  const same = (name:string) => skIntField(left,name)===skIntField(arrived,name)
  return CARRIED.every(same) && optionalSame(left,arrived,['s3k_next_life'],same) && sameOptions(left,arrived)
}

// global mute runs before a possible arrow step in the options menu
function musicChange(before:SkState, after:SkState, canStep:boolean) {
  const volume = skIntField(before,'music_volume'), last = skIntField(before,'opt_music_last')
  const next = skIntField(after,'music_volume'), saved = skIntField(after,'opt_music_last')
  const matches = (level:number, memory:number) =>
    (Number.isNaN(next) || next===level) && (Number.isNaN(saved) || saved===memory)
  if (matches(volume,last)) return true
  if (Number.isNaN(volume)) return canStep
  if (volume===0 && Number.isNaN(last)) return true
  const muted = volume>0 ? 0 : last, remembered = volume>0 ? volume : last
  if (matches(muted,remembered)) return true
  if (!canStep) return false
  const step = (level:number, memory:number) =>
    (level===100 && next===100 || Math.abs(MUSIC_STEPS.indexOf(next)-MUSIC_STEPS.indexOf(level))===1) &&
    matches(next,next || memory)
  return step(volume,last) || step(muted,remembered)
}

function validOptionStep(before:SkState, after:SkState) {
  if (!validOptionValues(before) || !validOptionValues(after)) return false
  const sameInt = (name:string) => skIntField(before,name)===skIntField(after,name)
  const sameBit = (name:string) => boolBit(before,name)===boolBit(after,name)
  if (!optionalSame(before,after,HOST_ONLY_INT,sameInt) || !optionalSame(before,after,HOST_ONLY_BIT,sameBit))
    return false
  let changed = 0
  for (const name of [...OPTIONS_ONLY_INT,...OPTIONS_ONLY_BIT,'hfr_smooth','music_volume','opt_music_last']) {
    if (Object.hasOwn(before,name)!==Object.hasOwn(after,name)) return false
    if (!Object.hasOwn(before,name) || name==='music_volume' || name==='opt_music_last') continue
    if (OPTIONS_ONLY_INT.includes(name) ? sameInt(name) : sameBit(name)) continue
    if (before.mode==='pause' && name==='hfr_smooth') continue
    if (before.mode!=='options' || ++changed>1) return false
    if (name==='sfx_volume' || name==='voice_volume') {
      const steps = VOLUME_STEPS[name]
      if (Math.abs(steps.indexOf(skIntField(after,name))-steps.indexOf(skIntField(before,name)))!==1) return false
    }
  }
  return musicChange(before,after,before.mode==='options' && changed===0)
}

// zones/mushroom-hill/events/story.py only borrows temporary tails (3) for solo sonic's fresh checkpoint-0 opening
function soloOpeningPartner(state:SkState) {
  if (map(state)!=='7/1' || skIntField(state,'obj_checkpoint_number')!==0) return false
  if (Object.hasOwn(state,'s3k_ring_hold') && skIntField(state,'s3k_ring_hold')!==0) return false
  const hasArm = Object.hasOwn(state,'mhz_opening_arm'), hasMode = Object.hasOwn(state,'mhz_intro_mode')
  if (hasArm || hasMode) {
    const armed = hasArm && boolBit(state,'mhz_opening_arm')===1
    const active = hasMode && skIntField(state,'mhz_intro_mode')===2 &&
      (!Object.hasOwn(state,'mhz_intro_state') || [1,2,3,4].includes(skIntField(state,'mhz_intro_state')))
    return armed || active
  }
  return true
}

// assist.py _grab establishes duo carry (sidekick 4, assist 2, boss control 1) together and drops it on ring hold
function carryConsistent(state:SkState) {
  const partner = skIntField(state,'s3k_sidekick')
  const hasAssist = Object.hasOwn(state,'s3k_assist')
  const assist = hasAssist ? skIntField(state,'s3k_assist') : NaN
  if (hasAssist && ![0,1,2].includes(assist)) return false
  if (partner!==4 && assist!==2) return true
  if (partner!==4 || hasAssist && assist!==2) return false
  if (Object.hasOwn(state,'s3k_ring_hold') && skIntField(state,'s3k_ring_hold')!==0) return false
  const alive = !Object.hasOwn(state,'s3k_dead') || skIntField(state,'s3k_dead')===0
  if (alive && Object.hasOwn(state,'obj_boss_controlled') && boolBit(state,'obj_boss_controlled')!==1) return false
  return true
}

// stage_start in engine/player/characters.py resolves the picked mode. a duo partner is cpu, fly-in, scripted, carrying or
// parked (1..5), but doomsday has none. sonic alone only borrows tails (3) for the mushroom hill opening
function requireRoster(state:SkState, mode:number, settled = true) {
  if (skIntField(state,'s3k_character')!==mode) throw Error('Wrong selected character')
  if (skIntField(state,'s3k_char')!==(mode<2?0:mode-1)) throw Error('Wrong active character')
  if (!settled) return
  const partner = skIntField(state,'s3k_sidekick')
  const duo = mode===0 && skIntField(state,'s3k_zone_index')!==14
  if (duo ? !(partner>=1 && partner<=5) : partner!==0 && !(mode===1 && partner===3 && soloOpeningPartner(state)))
    throw Error('Wrong partner '+partner+' on '+map(state))
  if (!duo && Object.hasOwn(state,'s3k_assist') && skIntField(state,'s3k_assist')!==0)
    throw Error('Unexpected assist '+state.s3k_assist+' on '+map(state))
  if (duo && !carryConsistent(state)) throw Error('Invalid carry state on '+map(state))
}

// air_input spends the jump edge, so check the delivered controls before physics. a queued
// tap can reset z_prev even if jump stayed held across ticks, including during idle frames
function validFreshAssistCall({before,after,frame}:SkTick, prior?:SkTick) {
  if (before.mode!=='play' || after.mode!=='play' || skIntField(before,'s3k_sidekick')!==1) return false
  for (const name of ['s3k_char','s3k_dead','s3k_ring_hold','s3k_transition_lock','s3k_player_hold']) {
    if (Object.hasOwn(before,name) && skIntField(before,name)!==0) return false
  }
  for (const name of ['s3k_ctrl_locked','obj_boss_controlled','grounded','hurt_active']) {
    if (Object.hasOwn(before,name) && boolBit(before,name)!==0) return false
  }
  for (const name of ['s3k_held_up','s3k_held_jump']) {
    if (Object.hasOwn(before,name) && boolBit(before,name)!==1) return false
  }
  if (!prior || prior.before.mode!=='play' || prior.after.mode!=='play' || map(prior.before)!==map(before) ||
      skIntField(prior.before,'s3k_dead')!==0 || boolBit(prior.after,'s3k_held_jump')!==1 ||
      skIntField(prior.after,'s3k_jump_queued')!==0) return true
  return frame!==prior.frame && (frame>prior.frame+1 || boolBit(before,'s3k_jump_fresh')!==0)
}

// s3k_sidekick_tick runs player 2's pass only as the cpu (1) or a legal carry (4), then saves that state
function partnerPassed(before:SkState, after:SkState) {
  const afterPartner = skIntField(after,'s3k_sidekick')
  const beforePartner = skIntField(before,'s3k_sidekick')
  if (afterPartner!==1 && afterPartner!==4) return false
  if (Object.hasOwn(after,'s3k_sidekick_was') && skIntField(after,'s3k_sidekick_was')!==afterPartner) return false
  if (afterPartner===1) return Object.hasOwn(after,'s3k_sidekick_was') || [1,2,4].includes(beforePartner)
  if (![1,4].includes(beforePartner) || !carryConsistent(before) || !carryConsistent(after)) return false
  if (Object.hasOwn(before,'s3k_dead') && skIntField(before,'s3k_dead')!==0) return false
  if (Object.hasOwn(before,'s3k_ring_hold') && skIntField(before,'s3k_ring_hold')!==0) return false
  if (Object.hasOwn(before,'s3k_transition_lock') && skIntField(before,'s3k_transition_lock')!==0) return false
  if (Object.hasOwn(before,'s3k_player_hold') && skIntField(before,'s3k_player_hold')!==0) return false
  if (beforePartner===1) {
    if (Object.hasOwn(before,'s3k_assist')) {
      const assist = skIntField(before,'s3k_assist')
      if (assist!==0 && assist!==1) return false
    }
    if (Object.hasOwn(before,'obj_boss_controlled') && boolBit(before,'obj_boss_controlled')!==0) return false
    if (Object.hasOwn(before,'hurt_active') && boolBit(before,'hurt_active')!==0) return false
    if (Object.hasOwn(after,'hurt_active') && boolBit(after,'hurt_active')!==0) return false
  }
  return true
}

const respawnedAtStart = (before:SkState, after:SkState) =>
  before.mode==='play' && after.mode==='play' &&
  skIntField(before,'s3k_dead')!==0 && skIntField(after,'s3k_dead')===0 &&
  skIntField(after,'s3k_respawns')===skIntField(before,'s3k_respawns')+1 &&
  skIntField(after,'obj_checkpoint_number')===0

// engine/game.py pause restart (row 2 or r shortcut) costs a life and calls begin_stage; resume does neither
function restartedFromPause(before:SkState, after:SkState) {
  return before.mode==='pause' && after.mode==='play' &&
    skIntField(before,'lives')>=2 && skIntField(after,'lives')===skIntField(before,'lives')-1 &&
    skIntField(after,'s3k_dead')===0 &&
    (!Object.hasOwn(after,'s3k_over') || skIntField(after,'s3k_over')===0) &&
    skIntField(after,'obj_checkpoint_number')===0 &&
    (!Object.hasOwn(after,'stage_ticks') || skIntField(after,'stage_ticks')===0) &&
    (!Object.hasOwn(after,'s3k_timer_ticks') || skIntField(after,'s3k_timer_ticks')===0) &&
    (!Object.hasOwn(after,'s3k_respawns') || skIntField(after,'s3k_respawns')===0) &&
    (!Object.hasOwn(after,'deaths') || skIntField(after,'deaths')===0) &&
    (!Object.hasOwn(after,'rings') || skIntField(after,'rings')===0) &&
    (!Object.hasOwn(after,'pending_load') || boolBit(after,'pending_load')===1)
}

function readValidBit(state:SkState|undefined, name:string, label:string, tick:number) {
  if (!state || !Object.hasOwn(state,name)) return NaN
  const bit = boolBit(state,name)
  if (bit!==0 && bit!==1) throw Error('Invalid '+label+' '+name+' at tick '+tick)
  return bit
}

// read_controls clears disabled pads. either face button contributes to jump
function checkPadAndPhysical(
  state:SkState|undefined,
  phys:SkState|undefined,
  tick:number,
  disabled:boolean,
  label:string,
) {
  if (phys) {
    for (const name of ALL_PADS) {
      const pv = readValidBit(phys,name,'physical',tick)
      if (disabled && pv===1) throw Error('Disabled gamepad input '+name+' at tick '+tick)
    }
    for (const action of ['left','right','up','down','boost']) {
      const sample = 's3k_sample_'+action
      const held = readValidBit(phys,sample,'physical',tick)
      if (held!==1 && boolBit(phys,'s3k_pad_'+action)===1)
        throw Error('Inconsistent physical '+sample+' at tick '+tick)
    }
    const pa = boolBit(Object.hasOwn(phys,'s3k_pad_a') ? phys : state,'s3k_pad_a')
    const pb = boolBit(Object.hasOwn(phys,'s3k_pad_b') ? phys : state,'s3k_pad_b')
    const pj = readValidBit(phys,'s3k_pad_jump','physical',tick)
    const jump = skIntField(phys,'s3k_zone_index')<SK_FIRST ? 's3k_held_jump' : 's3k_sample_jump'
    const sj = readValidBit(phys,jump,'physical',tick)
    if (pj===0 && (pa===1 || pb===1) || pj===1 && pa===0 && pb===0)
      throw Error('Inconsistent physical s3k_pad_jump at tick '+tick)
    if ((pj===1 || pa===1 || pb===1) && sj!==1)
      throw Error('Inconsistent physical '+jump+' at tick '+tick)
  }
  if (!state) return
  for (const name of MENU_PADS) {
    const sv = readValidBit(state,name,label,tick)
    if (disabled && sv===1) throw Error('Disabled gamepad input '+name+' at tick '+tick)
    const pv = readValidBit(phys,name,'physical',tick)
    if (!Number.isNaN(pv) && !Number.isNaN(sv) && sv!==pv)
      throw Error('Inconsistent physical '+name+' at tick '+tick)
  }
}

// a frame or reset copies these physical actions before the chord masks held inputs
function checkRawSample({physical,resolved,sample}:SkSample) {
  if (skIntField(physical,'s3k_zone_index')<SK_FIRST) return
  for (const action of ['jump','boost','down']) {
    const raw = 's3k_'+action+'_raw'
    if (!resolved || !Object.hasOwn(resolved,raw)) continue
    const bit = boolBit(resolved,raw)
    if (bit!==boolBit(physical,'s3k_sample_'+action)) throw Error('Inconsistent '+raw+' at sample '+sample)
  }
}

// the pad extension polls once per vm step, even when a layout change rereads the keys
function checkPadStep(first:SkSample, next:SkSample, tick:number) {
  if (first.step!==next.step) return
  for (const name of ALL_PADS) {
    const a = boolBit(first.physical,name), b = boolBit(next.physical,name)
    if (!Number.isNaN(a) && !Number.isNaN(b) && a!==b)
      throw Error('Inconsistent physical '+name+' at tick '+tick)
  }
}

function checkPadEnd(row:SkTick, physical:SkState|undefined, disabled:boolean) {
  checkPadAndPhysical(row.after,physical,row.tick,disabled,'tick')
  const saved = readValidBit(row.after,'menu_start_prev','tick',row.tick)
  const start = menuPad(row.after,physical,'s3k_pad_start')
  if (disabled && saved===1 || !Number.isNaN(saved) && !Number.isNaN(start) && saved!==start ||
      (start===1 || saved===1) && boolBit(row.after,'enter_prev')===0)
    throw Error('Inconsistent menu_start_prev after tick '+row.tick)
}

function padBecameActive({before,after}:SkTick) {
  return MENU_PADS.some(name=>boolBit(before,name)!==1 && boolBit(after,name)===1) ||
    menuEdge(before,after,'menu_start_prev')
}

// a layout step can coincide with global mute, but not a second option change
function possibleLayoutPoll({before,after,menuReads}:SkTick, seeded=false) {
  if (before.mode!=='options' || Object.hasOwn(before,'opt_keys') || menuReads===0) return false
  const muted = {...before}
  for (const name of ['music_volume','opt_music_last']) if (Object.hasOwn(after,name)) muted[name] = after[name]
  if (!sameOptions(muted,after) || !musicChange(before,after,false)) return false
  // an explicit read can reapply a seeded key. otherwise the surviving bindings must allow two layouts
  if (menuReads!==undefined) return menuReads===1
  if (seeded) return true
  return KEY_LAYOUTS.filter((layout:string[])=>MENU_BINDINGS.every((action,i)=>{
    const key = 's3k_key_'+action
    return before[key]===undefined || after[key]===undefined || layout[i]===before[key]
  })).length>1
}

function recordedLayout(state:SkState) {
  if (Object.hasOwn(state,'opt_keys')) return skIntField(state,'opt_keys')
  const possible = KEY_LAYOUTS.map((layout:string[],i:number)=>({layout,i})).filter(({layout})=>
    MENU_BINDINGS.every((action,i)=>state['s3k_key_'+action]===undefined || state['s3k_key_'+action]===layout[i]))
  return possible.length===1 ? possible[0].i+1 : NaN
}

// the option acts on the old pad poll. only the keyboard and the previous menu bits survive a reread unchanged
function layoutStep({before,after}:SkTick, onPad:boolean, disabled:boolean, seeded=false) {
  // the keys row is directly above gamepad. the menu moves up, then down, before applying the step
  if (onPad && (boolBit(before,'menu_up_prev')===1 || boolBit(after,'menu_up_prev')===0 ||
      menuEdge(before,after,'menu_down_prev') && boolBit(after,'s3k_pad_down')===0)) return false
  const old = seeded ? skIntField(before,'opt_keys') : recordedLayout(before)
  const delta = (recordedLayout(after)-old+3)%3
  return ['left','right'].some((dir,i)=>{
    if (delta && delta!==2-i) return false
    const key = 'menu_'+dir+'_prev', other = i ? 'left' : 'right'
    const pad = (name:string) => disabled ? 0 : boolBit(before,'s3k_pad_'+name)
    if (boolBit(before,key)===1 || boolBit(after,key)===0 &&
        (pad(dir)===0 || boolBit(before,key)===0 && pad(dir)!==1)) return false
    if (boolBit(before,'menu_'+other+'_prev')!==0) return true
    return pad(other)!==1 && !(menuEdge(before,after,'menu_'+other+'_prev') &&
      (padDisabled(after) || boolBit(after,'s3k_pad_'+other)===0))
  })
}

type LegacyPadRead = {
  disabled:boolean, onPad?:boolean, refreshed?:boolean, refresh?:SkState, step?:number, seeded?:boolean
  initial?:SkState
}

// older rows can first expose a pad button one slot after a layout refresh
function checkDelayedButtons(refresh:SkState, state:SkState, tick:number, writes?:SkState) {
  for (const [button,key] of [['a','menu_z_prev'],['b','menu_x_prev'],['select','menu_x_prev'],['start','enter_prev']]) {
    const name = 's3k_pad_'+button
    const known = boolBit(refresh,name), observed = boolBit(state,name)
    const held = writes?.[key]===undefined ? boolBit(state,key) : NaN
    const start = button==='start' ? boolBit(state,'menu_start_prev') : NaN
    const bits = [known,observed,start]
    if (bits.includes(1) && (bits.includes(0) || held===0))
      throw Error('Inconsistent held '+name+' at tick '+tick)
    if (bits.includes(1)) refresh[name] = 1
    else if (bits.includes(0) || held===0) refresh[name] = 0
  }
}

function checkLegacyPads(row:SkTick, read:LegacyPadRead, writes?:SkState):LegacyPadRead {
  const {before,after,tick} = row
  const seeded = read.seeded || !!writes && MENU_BINDINGS.some(action=>writes['s3k_key_'+action]!==undefined)
  if (row.slot===1 || skIntField(before,'s3k_zone_index')<SK_FIRST) {
    read = {disabled:padDisabled(before),step:row.step}
    if (!read.disabled) read.initial = Object.fromEntries(MENU_PADS.map(name=>[name,before[name]]))
  }
  let {disabled,refresh} = read
  checkPadAndPhysical(before,undefined,tick,disabled,'tick')
  if (refresh) checkDelayedButtons(refresh,before,tick,writes)
  const paths = expectedTickResets(row)
  const required = paths.length && paths.every(path=>path.length)
  const possible = possibleLayoutPoll(row,seeded)
  const observed = disabled && possible && padBecameActive(row)
  const toggle = before.mode==='options' && boolBit(before,'opt_pad')+boolBit(after,'opt_pad')===1
  if (toggle && disabled && boolBit(after,'opt_pad')===1 && !layoutStep(row,false,true)) throw Error('Missing gamepad toggle at tick '+tick)
  const options = before.mode==='options' && skIntField(before,'s3k_zone_index')>=SK_FIRST
  const step = options && layoutStep(row,!!read.onPad,disabled,seeded)
  if ((required || observed) && options && !step)
    throw Error('Missing layout arrow press at tick '+tick)
  // an omitted layout cannot prove a reread. a held pad rules out rereading with input switched off
  const active = MENU_PADS.some(name=>boolBit(after,name)===1) || boolBit(after,'menu_start_prev')===1
  const refreshed = !!required || observed || row.slot>1 && step && possible && !(padDisabled(after) && active)
  const previous = refresh
  let pollStep = read.step
  if (refreshed) {
    const same = read.step===row.step && !disabled
    disabled = padDisabled(after)
    refresh = options && !disabled ? same ? refresh ?? read.initial ?? {} : {} : undefined
    // absent arrow history leaves the first enabled poll open until a button or a layout step is observed
    pollStep = required || observed || same || ['left','right'].some(dir=>menuEdge(before,after,'menu_'+dir+'_prev'))
      ? row.step : undefined
  }
  if ((previous || refreshed) && options && after.mode!=='options') {
    const noEdge = (key:string) => boolBit(before,key)===1 || boolBit(after,key)===0
    const held = (key:string, pad:string) => optionEdge(row,undefined,key,pad,refreshed)===false ||
      writes?.[key]===undefined && (boolBit(previous,pad)===1 ||
        key==='menu_x_prev' && boolBit(previous,'s3k_pad_select')===1)
    if (noEdge('menu_q_prev') && noEdge('menu_o_prev') && held('menu_x_prev','s3k_pad_b') && held('enter_prev','s3k_pad_start'))
      throw Error('Missing options exit edge at tick '+tick)
  }
  if (refresh) checkDelayedButtons(refresh,after,tick)
  checkPadEnd(row,undefined,disabled)
  const onPad = toggle || read.onPad && before.mode==='options' && !refreshed &&
    ['menu_up_prev','menu_down_prev'].every(key=>boolBit(before,key)===1 || boolBit(after,key)===0)
  return {disabled,refresh,onPad,refreshed,step:pollStep,initial:read.initial,seeded:seeded && !(options && required)}
}

type SlotSamples = {
  before:SkSample
  resets:SkSample[]
  after:SkSample
}

// enforce monotonic tick, frame, step & per-frame slot order; lock-on zones share one sample per frame
function checkTickSlotOrder(row:SkTick, prior:SkTick|undefined, checkSample:boolean, label:string) {
  const zone = skIntField(row.before,'s3k_zone_index')
  if (!Number.isSafeInteger(row.tick) || row.tick<1 || !Number.isSafeInteger(row.frame) || row.frame<1 ||
      !Number.isSafeInteger(row.step) || row.step<1 || !Number.isSafeInteger(row.slot) ||
      !Number.isSafeInteger(row.due) || row.slot<1 || row.slot>row.due ||
      checkSample && (!Number.isSafeInteger(row.sample) || row.sample<1))
    throw Error('Invalid tick order at tick '+row.tick+label)
  if (!prior) {
    if (row.slot!==1) throw Error('Invalid initial slot at tick '+row.tick+label)
    return
  }
  if (row.tick!==prior.tick+1) throw Error('Out-of-order tick at tick '+row.tick+label)
  const paid = prior.paidStep
  if (paid!==undefined && (!Number.isSafeInteger(paid) || paid<prior.step))
    throw Error('Invalid HFR payment step at tick '+prior.tick+label)
  if (row.frame===prior.frame) {
    const sampleOk = !checkSample || (zone>=SK_FIRST ? row.sample===prior.sample : row.sample>prior.sample)
    const stepOk = paid!==undefined ? row.step===paid : row.step>=prior.step
    if (row.slot!==prior.slot+1 || row.due!==prior.due || !sampleOk || !stepOk)
      throw Error('Invalid slot order at tick '+row.tick+label)
    return
  }
  // launch base waits for its act load and pays the remaining slots. only a zone exit caps its frame
  const canCap = skIntField(prior.before,'s3k_zone_index')<SK_FIRST ?
    skIntField(prior.before,'s3k_zone_index')!==skIntField(prior.after,'s3k_zone_index') :
    Boolean(prior.commit) || map(prior.before)!==map(prior.after) ||
    (['title','acts','code','code_character','pause','clear'].includes(String(prior.before.mode)) &&
      prior.after.mode==='play' && (!Object.hasOwn(prior.after,'pending_load') || boolBit(prior.after,'pending_load')===1))
  const stepOk = paid!==undefined ? row.step>paid : row.step>prior.step
  if (row.frame<prior.frame || row.slot!==1 || !stepOk || (prior.slot<prior.due && !canCap) ||
      (checkSample && row.sample<=prior.sample))
    throw Error('Invalid frame order at tick '+row.tick+label)
}

// engine/game.py callers of s3k_input_reset inside clock_tick, paired with the live mode when each runs
function expectedTickResets(tick:SkTick):string[][] {
  const {before,after} = tick
  const zone = skIntField(before,'s3k_zone_index')
  if (!(zone>=SK_FIRST)) return [[]]
  const from = String(before.mode), to = String(after.mode)
  const beforeDead = skIntField(before,'s3k_dead'), afterDead = skIntField(after,'s3k_dead')
  if (from==='play' && to==='pause') {
    const dead = Object.hasOwn(before,'s3k_dead') ? beforeDead : 0
    const over = Object.hasOwn(before,'s3k_over') ? skIntField(before,'s3k_over') : 0
    return dead===0 && over===0 ? [['pause']] : []
  }
  const confirmMayFire = !(Object.hasOwn(before,'confirm_edge') && boolBit(before,'confirm_edge')===0)
  if (from==='pause') {
    const hasOver = Object.hasOwn(after,'s3k_over'), over = hasOver ? skIntField(after,'s3k_over') : NaN
    const hasPending = Object.hasOwn(after,'pending_load'), pending = hasPending ? boolBit(after,'pending_load') : NaN
    const hasLives = Object.hasOwn(before,'lives') && Object.hasOwn(after,'lives')
    const hasDead = Object.hasOwn(after,'s3k_dead')
    const confirm = boolBit(before,'confirm_edge'), row = skIntField(before,'pause_row')
    // a reset can refresh Start after the menu read an earlier slot's pad settings
    const prev = boolBit(before,'enter_prev'), entered = boolBit(after,'enter_prev')
    const start = boolBit(before,'s3k_pad_start'), refreshed = boolBit(after,'s3k_pad_start')
    const mayToggle = prev!==1 && (start===1 || entered!==0)
    const mustToggle = prev===0 && (start===1 || entered===1 && refreshed!==1)
    const qPrev = boolBit(before,'menu_q_prev'), q = boolBit(after,'menu_q_prev')
    const mayQuit = qPrev!==1 && q!==0, mustQuit = qPrev===0 && q===1
    const resume = (!hasOver || over===0) && (!hasPending || pending===0) &&
      (!hasLives || skIntField(after,'lives')===skIntField(before,'lives'))
    const restart = (!hasOver || over===0) && (!hasPending || pending===1) && (!hasDead || afterDead===0) &&
      (!hasLives || skIntField(before,'lives')>=2 && skIntField(after,'lives')===skIntField(before,'lives')-1)
    const gameOver = (!hasOver || over===1) && (!hasPending || pending===0) && (!hasDead || afterDead===2) &&
      (!hasLives || skIntField(before,'lives')<=1 && skIntField(after,'lives')===0)
    // enter, selected row, restart (including the unrecorded r shortcut), q, then o
    const options:string[][] = []
    for (const toggled of mustToggle ? [true] : mayToggle ? [false,true] : [false]) {
      const choices = !confirmMayFire ? [] : !Object.hasOwn(before,'pause_row') ? [1,2,3,4] :
        row>=1 && row<=4 ? [row] : []
      if (confirm!==1) choices.push(0)
      for (const choice of choices) {
        const prefix = toggled ? ['play'] : []
        let mode = toggled ? 'play' : 'pause'
        if (choice===1) { mode='play'; prefix.push(mode) }
        if (choice===3) mode='options'
        if (choice===4) { prefix.push(mode); mode='title' }
        const finish = (current:string, resets:string[]) => {
          if (!mustQuit && (to===current || current==='pause' && to==='options')) options.push(resets)
          if (mayQuit && to==='title') options.push([...resets,current])
        }
        if (choice!==2 && resume) finish(mode,prefix)
        if (gameOver) finish('play',[...prefix,mode])
        // leaving the chase clears ddz_active, so a subsequent paid restart returns to title
        if (zone===14 && (choice===4 || boolBit(before,'s3k_ddz_active')===0)) {
          if (hasLives && (skIntField(before,'lives')<2 || skIntField(after,'lives')!==skIntField(before,'lives')-1)) continue
          finish('title',[...prefix,mode,mode])
        } else if (restart) finish('play',[...prefix,mode,mode])
      }
    }
    return options
  }
  if (from==='clear' && to==='title') return confirmMayFire ? [['clear'],['clear','title'],['clear','play']] : [['clear']]
  if (from==='acts' && to==='title') return confirmMayFire ? [[],['acts']] : [[]]
  if (from==='clear' && to==='play') return [['clear']]
  if (['title','acts','code'].includes(from) && to==='play') return [[from]]
  if (from==='play' && to==='title')
    return zone===14 && Number.isSafeInteger(beforeDead) && beforeDead!==0 ? [['play'],['play','play']] : [['play']]
  if (from==='ending' && to==='title') return [['ending']]
  if (from==='play' && to==='ending') return [['play']]
  if (from==='play' && to==='play' && Number.isSafeInteger(beforeDead) && beforeDead!==0 && afterDead===0)
    return [['play']]
  if (from==='options') {
    if (layoutChanged(before,after)) return tick.menuReads===undefined || tick.menuReads===1 ? [[to]] : []
    if (possibleLayoutPoll(tick)) return tick.menuReads===1 ? [[to]] : [[],[to]]
    if (tick.menuReads) return []
  }
  return [[]]
}

function matchInTickReset(entry:SkSample, row:SkTick, mode:string) {
  if (entry.kind!=='reset' || entry.frame!==row.frame || entry.step!==row.step || entry.physical.mode!==mode)
    return false
  const zone = skIntField(row.before,'s3k_zone_index')
  if (skIntField(entry.physical,'s3k_zone_index')!==zone) return false
  const act = skIntField(entry.physical,'s3k_act')
  if (row.after.mode==='play' && ['title','acts','code','clear'].includes(String(row.before.mode)))
    return act===skIntField(row.after,'s3k_act')
  return act===skIntField(row.before,'s3k_act') || act===skIntField(row.after,'s3k_act')
}

function postFrameResetCount(last:SkTick, frameResets:SkSample[], nextTick?:SkTick, transfer?:SkTransfer) {
  const fromZone = skIntField(last.before,'s3k_zone_index'), toZone = skIntField(last.after,'s3k_zone_index')
  if (last.commit) {
    const entry = frameResets.at(-1)
    if (!entry || last.commit.step<last.step || nextTick && last.commit.step>=nextTick.step ||
        entry.step!==last.commit.step || entry.physical.mode!=='play' ||
        map(entry.physical)!==map(last.before)) return -1
    checkPadAndPhysical(undefined,entry.physical,last.tick,padDisabled(last.after),'reset')
    return 1
  }
  if (fromZone!==toZone) {
    const leave = fromZone>=SK_FIRST ? 1 : 0, arrive = toZone>=SK_FIRST ? 2 : 0
    const count = leave+arrive
    if (frameResets.length<count) return -1
    const tail = frameResets.slice(frameResets.length-count)
    for (const entry of tail) checkPadAndPhysical(undefined,entry.physical,last.tick,padDisabled(last.after),'reset')
    let offset = 0, prevStep = last.step
    if (leave) {
      const entry = tail[offset++]
      const act = skIntField(entry.physical,'s3k_act')
      if (entry.step!==last.step || entry.physical.mode!==String(last.after.mode) ||
          skIntField(entry.physical,'s3k_zone_index')!==toZone ||
          act!==skIntField(last.before,'s3k_act') && act!==skIntField(last.after,'s3k_act')) return -1
    }
    const destAct = nextTick ? skIntField(nextTick.before,'s3k_act') : NaN
    // zone entry records Start from keys_apply before begin_stage resets input again
    if (arrive && nextTick) {
      const start = boolBit(tail[offset].physical,'s3k_pad_start')
      const saved = readValidBit(nextTick.before,'menu_start_prev','arrival',nextTick.tick)
      if (padDisabled(last.after) && saved===1 || !Number.isNaN(start) && !Number.isNaN(saved) && start!==saved)
        throw Error('Inconsistent Start on arrival at tick '+nextTick.tick)
    }
    if (transfer?.resetStep!==undefined) {
      if (!Number.isSafeInteger(transfer.resetStep) || transfer.resetStep<(last.paidStep??last.step)) return -1
      prevStep = transfer.resetStep
    }
    for (;offset<count;offset++) {
      const entry = tail[offset]
      if (entry.step<prevStep || nextTick && entry.step>=nextTick.step ||
          entry.physical.mode!=='title' || skIntField(entry.physical,'s3k_zone_index')!==toZone ||
          Number.isSafeInteger(destAct) && skIntField(entry.physical,'s3k_act')!==destAct) return -1
      prevStep = entry.step
    }
    return count
  }
  return 0
}

// partition a frame's in-tick resets strictly in slot order so no slot reuses or skips another's reset
function partitionFrameResets(frameTicks:SkTick[], inTickResets:SkSample[]):SkSample[][]|null {
  const options = frameTicks.map(expectedTickResets)
  const owned:SkSample[][] = []
  const search = (slotIdx:number, offset:number):boolean => {
    if (slotIdx===frameTicks.length) return offset===inTickResets.length
    const tick = frameTicks[slotIdx]
    for (const modes of options[slotIdx]) {
      if (offset+modes.length>inTickResets.length) continue
      let ok = true
      for (let m=0;m<modes.length;m++) {
        if (!matchInTickReset(inTickResets[offset+m],tick,modes[m])) { ok = false; break }
      }
      if (!ok) continue
      owned[slotIdx] = inTickResets.slice(offset,offset+modes.length)
      if (search(slotIdx+1,offset+modes.length)) return true
    }
    return false
  }
  return search(0,0) ? owned : null
}

function checkIdleSamples(
  samples:SkSample[],
  fromIdx:number,
  toIdx:number,
  previous:SkTick,
  prevStep:number,
  next:SkTick|undefined,
  label:string,
) {
  let lastFrame = previous.frame, lastStep = Math.max(prevStep,previous.paidStep ?? previous.step)
  const state = next?.before ?? previous.after
  const disabled = padDisabled(previous.after)
  for (let s=fromIdx;s<toIdx;s++) {
    const entry = samples[s]
    if (!entry || entry.sample!==s+1 || entry.kind!=='frame' || entry.frame<=lastFrame ||
        skIntField(state,'s3k_zone_index')<SK_FIRST || entry.physical.mode!==state.mode ||
        map(entry.physical)!==map(state) || entry.step<=lastStep ||
        next && (entry.frame>=next.frame || entry.step>=next.step))
      throw Error('Unexpected input sample '+((entry?.sample) ?? (s+1))+label)
    checkPadAndPhysical(undefined,entry.physical,previous.tick,disabled,'idle')
    lastFrame = entry.frame
    lastStep = entry.step
  }
}

// launch base reads held keys directly. the character mask runs in the poll, the lock immediately after it
function checkLaunchKeys(state:SkState, physical:SkState, tick:number, locked:number) {
  const character = skIntField(state,'s3k_char')
  if (![0,1,2].includes(character)) throw Error('Invalid Launch Base character at tick '+tick)
  const boost = readValidBit(state,'hfr_allow_boost','tick',tick)
  for (const action of ['left','right','up','down','jump','boost']) {
    const name = 's3k_held_'+action
    const sampled = readValidBit(physical,name,'physical',tick)
    const masked = locked || action==='boost' && (character!==0 || boost===0)
    if (Number.isNaN(sampled) || readValidBit(state,name,'tick',tick)!==(masked ? 0 : sampled))
      throw Error('Inconsistent Launch Base '+name+' at tick '+tick)
  }
}

// the legacy poll records buttons on the tick, not the physical sample. menu keys close before stage_load
function checkLaunchPoll(row:SkTick, prior:SkTick|undefined, physical:SkState) {
  const {before,after,tick,step,paidStep} = row
  for (const name of ['hfr_allow_boost','hfr_web_menu']) {
    if (Object.hasOwn(before,name)!==(paidStep!==undefined))
      throw Error('Unexpected Launch Base input profile at tick '+tick)
  }
  for (const name of MENU_PADS) {
    const pad = boolBit(before,name)
    if (pad!==boolBit(after,name) || prior?.step===step && pad!==boolBit(prior.after,name))
      throw Error('Changed Launch Base '+name+' during step '+step)
  }
  if (before.mode!=='title') return
  let confirm = false
  for (const name of ['menu_z_prev','menu_space_prev','menu_start_prev']) {
    const held = boolBit(before,name), next = boolBit(after,name)
    if (Number.isNaN(held) || Number.isNaN(next) || prior && held!==boolBit(prior.after,name))
      throw Error('Broken Launch Base '+name+' at tick '+tick)
    if (!held && next) confirm = true
  }
  const z = boolBit(after,'menu_z_prev'), jump = boolBit(physical,'s3k_held_jump')
  const title = skIntField(before,'title_row'), next = skIntField(after,'title_row')
  if (boolBit(before,'s3k_pad_a') && !z || boolBit(before,'s3k_pad_start') && boolBit(after,'enter_prev')!==1 ||
      skIntField(before,'opt_keys')===1 && jump!==(z || boolBit(before,'s3k_pad_b')) ||
      boolBit(before,'confirm_edge')!==Number(confirm) || (after.mode==='play')!==(title===1 && confirm))
    throw Error('Inconsistent Launch Base confirm at tick '+tick)
  if (title<1 || title>6 || next<1 || next>6 || ![0,1,5].includes(Math.abs(title-next)) ||
      prior && title!==skIntField(prior.after,'title_row') || skIntField(before,'s3k_char')!==0)
    throw Error('Invalid Launch Base title state at tick '+tick)
  if (after.mode==='play' && (skIntField(before,'s3k_character')!==skIntField(after,'s3k_character') ||
      skIntField(before,'s3k_act_request')!==2 || skIntField(after,'s3k_act_request')!==2 ||
      skIntField(after,'s3k_act')!==2 || boolBit(after,'s3k_ctrl_locked')!==0 ||
      boolBit(after,'pending_load')!==1 || paidStep!==undefined && paidStep<=step))
    throw Error('Invalid Launch Base Act 2 start at tick '+tick)
}

// pair every frame sample and reset across ticks in per-slot order, rejecting reused, missing or stray resets
function pairFrameSamples(
  ticks:SkTick[],
  startIndex:number,
  samples:SkSample[],
  label:string,
  checkLeading:boolean,
  transfers?:Map<number,SkTransfer>,
):Map<number,SlotSamples> {
  const paired = new Map<number,SlotSamples>()
  if (startIndex>=ticks.length) return paired
  const firstTick = ticks[startIndex]
  const firstSample = samples[firstTick.sample-1]
  if (!firstSample || firstSample.kind!=='frame' || firstSample.sample!==firstTick.sample ||
      firstSample.frame!==firstTick.frame)
    throw Error('Missing frame sample at tick '+firstTick.tick+label)
  for (let i=checkLeading ? 0 : firstSample.sample-1;i<samples.length;i++) checkRawSample(samples[i])
  if (checkLeading) {
    let bootSeen = false, leadFrame = 0, leadStep = 0
    const firstZone = skIntField(firstTick.before,'s3k_zone_index')
    for (let s=0;s<firstSample.sample-1;s++) {
      const entry = samples[s]
      if (!entry || entry.sample!==s+1) throw Error('Invalid leading input sample '+(s+1)+label)
      if (entry.kind==='reset') {
        if (bootSeen || s!==0 || entry.frame!==0 || entry.step<1 || entry.step>firstSample.step ||
            !(firstZone>=SK_FIRST) || entry.physical.mode!=='title' ||
            map(entry.physical)!==map(firstTick.before))
          throw Error('Unexpected leading input reset at sample '+entry.sample+label)
        bootSeen = true
        leadStep = entry.step
      } else if (firstZone<SK_FIRST || entry.kind!=='frame' || entry.physical.mode!=='title' ||
          map(entry.physical)!==map(firstTick.before) || entry.frame<=leadFrame || entry.frame>=firstSample.frame ||
          entry.step<=leadStep || entry.step>=firstSample.step) {
        throw Error('Unexpected leading input sample '+entry.sample+label)
      } else {
        leadFrame = entry.frame
        leadStep = entry.step
      }
      checkPadAndPhysical(undefined,entry.physical,firstTick.tick,padDisabled(firstTick.before),'boot')
    }
    if (firstZone>=SK_FIRST && !bootSeen) throw Error('Missing boot input reset'+label)
  }
  let prevStep = 0, prevEndIdx = -1
  for (let i=startIndex;i<ticks.length;) {
    const frame = ticks[i].frame
    let end = i+1
    while (end<ticks.length && ticks[end].frame===frame) end++
    const frameTicks = ticks.slice(i,end)
    const first = frameTicks[0], last = frameTicks.at(-1)!
    const nextTick = end<ticks.length ? ticks[end] : undefined
    const zone = skIntField(first.before,'s3k_zone_index')
    if (zone<SK_FIRST) {
      // launch base polls each slot, then stage_start polls again under the chosen character
      let lastSampleNum = 0, lastResetStep = 0
      for (let k=0;k<frameTicks.length;k++) {
        const row = frameTicks[k], fs = samples[row.sample-1]
        if (!fs || fs.kind!=='frame' || fs.sample!==row.sample || fs.frame!==frame || fs.step!==row.step ||
            fs.physical.mode!==String(row.before.mode) || map(fs.physical)!==map(row.before))
          throw Error('Missing or mismatched frame sample at tick '+row.tick+label)
        if (k===0) {
          if (prevEndIdx>=0 && prevEndIdx!==fs.sample-1) throw Error('Unexpected legacy idle sample'+label)
        } else if (fs.sample!==lastSampleNum+1 || fs.step<lastResetStep) {
          throw Error('Unexpected input reset between slots at tick '+row.tick+label)
        }
        lastSampleNum = fs.sample
        lastResetStep = fs.step
        checkPadAndPhysical(row.before,fs.physical,row.tick,padDisabled(row.before),'tick')
        checkLaunchPoll(row,ticks[i+k-1],fs.physical)
        const locked = boolBit(row.before,'s3k_ctrl_locked')
        if (Number.isNaN(locked)) throw Error('Invalid Launch Base control lock at tick '+row.tick+label)
        checkLaunchKeys(row.before,fs.physical,row.tick,locked)
        const resets:SkSample[] = []
        if (row.before.mode==='title' && row.after.mode==='play') {
          const polls = locked+1
          for (let n=0;n<polls;n++) {
            const entry = samples[lastSampleNum]
            if (!entry || entry.sample!==lastSampleNum+1 || !matchInTickReset(entry,row,'title'))
              throw Error('Missing or mismatched Launch Base start poll at tick '+row.tick+label)
            checkPadAndPhysical(undefined,entry.physical,row.tick,padDisabled(row.before),'reset')
            for (const action of ['left','right','up','down','jump','boost']) {
              const name = 's3k_held_'+action
              if (readValidBit(entry.physical,name,'reset',row.tick)!==readValidBit(fs.physical,name,'physical',row.tick))
                throw Error('Inconsistent Launch Base start '+name+' at tick '+row.tick+label)
            }
            lastSampleNum = entry.sample
            lastResetStep = entry.step
            resets.push(entry)
          }
          checkLaunchKeys(row.after,resets.at(-1)!.physical,row.tick,0)
        }
        const after = resets.at(-1) ?? fs
        checkPadEnd(row,after.physical,padDisabled(row.before))
        paired.set(i+k,{before:fs,resets,after})
      }
      const frameResets:SkSample[] = []
      let idx = lastSampleNum
      while (idx<samples.length && samples[idx].kind==='reset') {
        if (samples[idx].sample!==idx+1 || samples[idx].frame!==frame || samples[idx].step<lastResetStep)
          throw Error('Misplaced input reset sample at frame '+frame+label)
        lastResetStep = samples[idx].step
        frameResets.push(samples[idx])
        idx++
      }
      const postCount = postFrameResetCount(last,frameResets,nextTick,transfers?.get(last.tick))
      if (postCount<0 || postCount!==frameResets.length)
        throw Error('Missing or unexpected input reset at tick '+last.tick+label)
      prevStep = Math.max(lastResetStep,last.step)
      prevEndIdx = idx
      i = end
      continue
    }
    const fs = samples[first.sample-1]
    if (!fs || fs.kind!=='frame' || fs.sample!==first.sample || fs.frame!==frame || fs.step!==first.step ||
        fs.physical.mode!==String(first.before.mode) || map(fs.physical)!==map(first.before))
      throw Error('Missing or mismatched frame sample at tick '+first.tick+label)
    if (prevEndIdx>=0) checkIdleSamples(samples,prevEndIdx,fs.sample-1,ticks[i-1],prevStep,first,label)
    const frameResets:SkSample[] = []
    let idx = fs.sample, lastResetStep = fs.step
    while (idx<samples.length && samples[idx].kind==='reset') {
      if (samples[idx].sample!==idx+1 || samples[idx].frame!==frame || samples[idx].step<lastResetStep)
        throw Error('Misplaced input reset sample at frame '+frame+label)
      lastResetStep = samples[idx].step
      frameResets.push(samples[idx])
      idx++
    }
    const postCount = postFrameResetCount(last,frameResets,nextTick,transfers?.get(last.tick))
    if (postCount<0) throw Error('Missing or unexpected post-frame input reset at tick '+last.tick+label)
    const partition = partitionFrameResets(frameTicks,frameResets.slice(0,frameResets.length-postCount))
    if (!partition) throw Error('Missing or unexpected input reset on frame '+frame+label)
    let curSample = fs, curPadDisabled = padDisabled(first.before)
    for (let k=0;k<frameTicks.length;k++) {
      const owned = partition[k], beforeSample = curSample
      const row = frameTicks[k]
      checkPadAndPhysical(row.before,beforeSample.physical,row.tick,curPadDisabled,'tick')
      for (const entry of owned) {
        const disabled = padDisabled(row.after)
        checkPadAndPhysical(undefined,entry.physical,row.tick,disabled,'reset')
        if (disabled===curPadDisabled) checkPadStep(curSample,entry,row.tick)
        curSample = entry
        curPadDisabled = disabled
      }
      checkPadEnd(row,curSample.physical,curPadDisabled)
      paired.set(i+k,{before:beforeSample,resets:owned,after:curSample})
    }
    for (const entry of frameResets.slice(frameResets.length-postCount)) {
      const disabled = padDisabled(last.after)
      if (disabled===curPadDisabled) checkPadStep(curSample,entry,last.tick)
      curSample = entry
      curPadDisabled = disabled
    }
    prevStep = Math.max(lastResetStep,last.step)
    prevEndIdx = idx
    i = end
  }
  if (prevEndIdx>=0) checkIdleSamples(samples,prevEndIdx,samples.length,ticks.at(-1)!,prevStep,undefined,label)
  return paired
}

// enter_prev records keyboard Enter or Start. zone entry records it anew before the arrival tick
function checkPlayInputs(
  row:SkTick,
  previous:SkState|undefined,
  crossedPrior:boolean,
  phys?:SkState,
  prevPhys?:SkState,
  writes?:SkState,
) {
  const {before,after,tick} = row
  if (writes?.enter_prev===undefined && boolBit(before,'menu_start_prev')===1 && boolBit(before,'enter_prev')===0)
    throw Error('Inconsistent saved Start before tick '+tick)
  for (const name of ['enter_prev','menu_start_prev']) {
    const prev = readValidBit(previous,name,'tick',tick), cur = readValidBit(before,name,'tick',tick)
    if (!Number.isNaN(prev) && !Number.isNaN(cur) && prev!==cur)
      throw Error('Broken '+name+' before tick '+tick)
  }
  if (before.mode!=='play' || skIntField(before,'s3k_dead')!==0 ||
      Object.hasOwn(before,'s3k_over') && skIntField(before,'s3k_over')!==0) return
  const start = Object.hasOwn(phys ?? {},'s3k_pad_start') ? boolBit(phys,'s3k_pad_start') : boolBit(before,'s3k_pad_start')
  const entered = readValidBit(after,'enter_prev','tick',tick)
  const enterPrev = Object.hasOwn(before,'enter_prev') ? boolBit(before,'enter_prev') : boolBit(previous,'enter_prev')
  if (after.mode==='pause' && (enterPrev===1 || entered===0 && (start!==1 || !padDisabled(after))))
    throw Error('Pause without a fresh Enter or Start at tick '+tick)
  const startPrev = Object.hasOwn(before,'menu_start_prev') ? boolBit(before,'menu_start_prev')
    : Object.hasOwn(previous ?? {},'s3k_pad_start') ? boolBit(previous,'s3k_pad_start')
    : crossedPrior ? NaN : boolBit(prevPhys,'s3k_pad_start')
  const fresh = Number.isNaN(enterPrev) ? start===1 && startPrev===0 :
    enterPrev===0 && (start===1 || (after.mode==='play' || after.mode==='ending') && entered===1)
  if (fresh && after.mode!=='pause') throw Error('Ignored pause input at tick '+tick)
  if (after.mode==='play' && skIntField(after,'s3k_dead')===0) {
    const saved = readValidBit(after,'menu_start_prev','tick',tick)
    const pad = readValidBit(after,'s3k_pad_start','tick',tick)
    if (pad===1 && entered===0 ||
        map(before)===map(after) && !Number.isNaN(start) &&
        (!Number.isNaN(pad) && pad!==start || !Number.isNaN(saved) && saved!==start))
      throw Error('Inconsistent Start input at tick '+tick)
  }
}

export function requireTransfers(
  evidence:Pick<SkEvidence,'ticks'|'transfers'|'route'> & Partial<Pick<SkEvidence,'samples'>>,
  path:string[],
  mode:number,
  events?:SkExpectedIdentities['events'],
) {
  const label = ' in '+evidence.route.id
  const played:string[] = [], partnered = new Set<string>()
  const inRun71 = (state:SkState) => ['play','pause','options'].includes(String(state.mode)) && map(state)==='7/1'
  const samples = evidence.samples?.length ? evidence.samples : undefined
  if (SK_HANDOFFS.includes(evidence.route.id) && (!samples || evidence.ticks[0]?.before.mode!=='title' ||
      !evidence.ticks.some(row=>row.before.mode==='title' && row.after.mode==='play' && map(row.after)==='6/2')))
    throw Error('Missing Launch Base title start'+label)
  const transferByTick = new Map<number,SkTransfer>()
  let prevTransferTick = 0
  for (const entry of evidence.transfers) {
    if (!Number.isSafeInteger(entry.tick) || entry.tick<=prevTransferTick)
      throw Error('Unordered or duplicate transfer at tick '+entry.tick+label)
    prevTransferTick = entry.tick
    transferByTick.set(entry.tick,entry)
  }
  for (let i=0;i<evidence.ticks.length;i++) {
    const row = evidence.ticks[i], prior = i>0 ? evidence.ticks[i-1] : undefined
    if (row.tick!==i+1) throw Error('Non-sequential tick '+row.tick+label)
    checkTickSlotOrder(row,prior,Boolean(samples),label)
  }
  const paired = samples ? pairFrameSamples(evidence.ticks,0,samples,label,true,transferByTick) : undefined
  let prevPhys:SkState|undefined
  const initialBindings = paired ? {} : seededBindings(events,1,evidence.ticks[0]?.tapeTick)
  let padRead:LegacyPadRead = {disabled:false,seeded:Object.keys(initialBindings).length>0}
  for (let i=0;i<evidence.ticks.length;i++) {
    const row = evidence.ticks[i], {before,after,tick} = row
    const prior = i>0 ? evidence.ticks[i-1] : undefined
    const priorTransfer = prior ? transferByTick.get(prior.tick) : undefined
    const transferHere = transferByTick.get(tick)
    const crossedPrior = Boolean(prior && skIntField(prior.before,'s3k_zone_index')!==skIntField(prior.after,'s3k_zone_index'))
    if (Object.hasOwn(before,'s3k_zone_carry') && skIntField(before,'s3k_zone_carry')!==0)
      throw Error('Unexpected zone carry before tick '+tick+label)
    if (prior && priorTransfer) {
      const arrived = priorTransfer.zone+'/'+priorTransfer.act
      if (row.frame<=prior.frame || map(before)!==arrived || before.mode!=='play' ||
          priorTransfer.fromZone!==priorTransfer.zone &&
          Object.hasOwn(before,'s3k_ddz_entry') && boolBit(before,'s3k_ddz_entry')!==0)
        throw Error('Unbound handoff arrival at tick '+tick+label)
    } else if (prior && (map(before)!==map(prior.after) || before.mode!==prior.after.mode)) {
      throw Error('Unrecorded stage or mode change before tick '+tick+label)
    }
    if (!transferHere) {
      const initialPlayPick = ['title','acts','code'].includes(String(before.mode)) && after.mode==='play'
      if (row.commit || skIntField(before,'s3k_zone_index')!==skIntField(after,'s3k_zone_index') ||
          Object.hasOwn(after,'s3k_zone_carry') && skIntField(after,'s3k_zone_carry')!==0 ||
          !initialPlayPick && map(before)!==map(after))
        throw Error('Unrecorded map change at tick '+tick+label)
    }
    let previous = crossedPrior ? undefined : prior?.after
    const writes = previous && events && prior && prior.tapeTick<row.tapeTick
      ? skWaitWrites(events,prior.tapeTick,row.tapeTick) : undefined
    if (writes) previous = {...previous,...writes}
    if (prior && !sameOptions(previous ?? prior.after,before))
      throw Error('Changed options before tick '+tick+label)
    if (!validOptionStep(before,after)) throw Error('Invalid option value or change at tick '+tick+label)
    const slotSamples = paired?.get(i)
    if (!slotSamples) {
      if (crossedPrior) padRead.seeded = false
      const saved = previous && row.slot>1 && before.mode==='options'
        ? legacyMenuHistory(previous,before,tick) : before
      padRead = checkLegacyPads({...row,before:saved},padRead,writes)
    }
    checkPlayInputs(row,previous,crossedPrior,slotSamples?.before.physical,prevPhys,writes)
    prevPhys = slotSamples?.after.physical
    if (prior && Object.hasOwn(before,'s3k_assist')) {
      const beforeAssist = skIntField(before,'s3k_assist')
      if (crossedPrior || prior.commit) {
        if (beforeAssist!==0) throw Error('Unexpected assist state before tick '+tick+label)
      } else if (Object.hasOwn(prior.after,'s3k_assist') && beforeAssist!==skIntField(prior.after,'s3k_assist')) {
        throw Error('Unexpected assist state before tick '+tick+label)
      }
    }
    if (Object.hasOwn(before,'s3k_assist') && Object.hasOwn(after,'s3k_assist') &&
        skIntField(before,'s3k_assist')===0 && [1,2].includes(skIntField(after,'s3k_assist')) &&
        !validFreshAssistCall(row,prior))
      throw Error('Impossible Tails assist call at tick '+tick+label)
    // the crossing tick already names the next zone, but its roster only resolves when that stage begins
    const settled = skIntField(before,'s3k_zone_index')===skIntField(after,'s3k_zone_index')
    if (after.mode==='play') requireRoster(after,mode,settled)
    if (mode===1 && inRun71(before)) {
      const priorSettled = prior && skIntField(prior.before,'s3k_zone_index')===skIntField(prior.after,'s3k_zone_index')
      if (priorSettled && inRun71(prior.after) &&
          skIntField(prior.after,'s3k_sidekick')===0 && skIntField(before,'s3k_sidekick')===3)
        throw Error('Partner reappeared on 7/1'+label)
      if (settled && inRun71(after) && skIntField(before,'s3k_sidekick')===0 &&
          skIntField(after,'s3k_sidekick')===3 &&
          !respawnedAtStart(before,after) && !restartedFromPause(before,after))
        throw Error('Partner reappeared on 7/1'+label)
    }
    if (before.mode!=='play') continue
    requireRoster(before,mode)
    const current = map(before)
    if (!current) throw Error('Invalid map state'+label)
    if (current!==played.at(-1)) played.push(current)
    const sameMap = map(after)===current
    const noPendingMap = !Object.hasOwn(after,'s3k_map_pending') || skIntField(after,'s3k_map_pending')===0
    if (sameMap && noPendingMap && after.mode==='play' && partnerPassed(before,after)) partnered.add(current)
  }
  const missing = mode===0 ? played.filter(at=>at!=='14/1' && !partnered.has(at)) : []
  if (missing.length) throw Error('Tails never took part on '+missing.join(', ')+label)
  const actual = evidence.transfers.map(row=>{
    const from = row.fromZone+'/'+row.fromAct, to = row.zone+'/'+row.act
    const source = evidence.ticks[row.tick-1], arrival = evidence.ticks[row.tick]
    const sameZone = row.fromZone===row.zone
    const deferred = sameZone && row.act===3
    // deferred maps commit outside clock_tick. the next tick must belong to the new map on a later frame
    if (!source || source.tick!==row.tick || !arrival || arrival.frame<=source.frame ||
        source.before.mode!=='play' || source.after.mode!=='play' || arrival.before.mode!=='play' ||
        map(source.before)!==from || map(arrival.before)!==to ||
        row.frame!==source.frame || row.slot!==source.slot || row.due!==source.due ||
        skIntField(source.after,'s3k_zone_index')!==row.zone)
      throw Error('Unbound handoff at tick '+row.tick+label)
    if (sameZone) {
      if (row.fromAct===row.act ||
          Object.hasOwn(source.after,'s3k_zone_carry') && skIntField(source.after,'s3k_zone_carry')!==0)
        throw Error('Unexpected zone carry on act transfer at tick '+row.tick+label)
      if (deferred) {
        if (!source.commit || skIntField({s3k_act:source.commit.act},'s3k_act')!==3 ||
            row.step!==source.commit.step || source.commit.step<source.step || source.commit.step>=arrival.step ||
            map(source.after)!==from || skIntField(source.after,'s3k_map_pending')!==3 ||
            Object.hasOwn(source.after,'s3k_dead') && skIntField(source.after,'s3k_dead')!==0 ||
            Object.hasOwn(source.after,'s3k_over') && skIntField(source.after,'s3k_over')!==0 ||
            Object.hasOwn(arrival.before,'s3k_map_pending') && skIntField(arrival.before,'s3k_map_pending')!==0)
          throw Error('Uncommitted arena handoff at tick '+row.tick+label)
      } else if (source.commit || row.step!==source.step || map(source.after)!==to) {
        throw Error('Unbound act handoff at tick '+row.tick+label)
      }
    } else {
      const afterAct = skIntField(source.after,'s3k_act')
      if (source.commit || row.step!==source.step || skIntField(source.after,'s3k_zone_carry')!==1 ||
          afterAct!==row.fromAct && afterAct!==row.act) {
        throw Error('Unbound zone handoff at tick '+row.tick+label)
      }
    }
    if (samples) {
      for (const side of [source,arrival]) {
        const s = samples[side.sample-1]
        if (!s || s.kind!=='frame' || s.sample!==side.sample || s.frame!==side.frame)
          throw Error('Missing crossing frame sample at tick '+side.tick+label)
      }
    }
    // death egg arms the chase as it leaves. begin_stage spends the flag before doomsday's first tick
    if (!sameZone && boolBit(source.after,'s3k_ddz_entry')!==Number(row.zone===14))
      throw Error('Wrong Doomsday entry at tick '+row.tick+label)
    // the crossing tick can still score and the arrival tick can already score, so only the gap between them must match
    if (!sameRun(source.after,arrival.before))
      throw Error('Changed run across handoff at tick '+row.tick+label)
    return [from,to]
  })
  const expected = path.slice(1).map((to,i)=>[path[i],to])
  if (!isDeepStrictEqual(played,path) || !isDeepStrictEqual(actual,expected))
    throw Error('Missing or substituted handoff'+label)
}

export function openContact(state:SkState) {
  const lock = skIntField(state,'s3k_transition_lock')
  return state.mode==='play' && skIntField(state,'s3k_dead')===0 && skIntField(state,'s3k_ring_hold')===0 &&
    skIntField(state,'s3k_player_hold')===0 && (lock===0 || lock===1)
}

// assist._grab and _carrying run after object_contacts: existing carries touch at before, new grabs touch inside both boxes
function ringContacted(
  before:SkState,
  after:SkState,
  zone:number,
  act:number,
  ring:GiantRingEntry,
) {
  if (!carryConsistent(before) || !carryConsistent(after)) return false
  const duo = skIntField(before,'s3k_character')===0 && skIntField(before,'s3k_char')===0
  const wasCarry = duo && skIntField(before,'s3k_assist')===2 && skIntField(before,'s3k_sidekick')===4 &&
    boolBit(before,'obj_boss_controlled')===1
  const isCarry = duo && skIntField(after,'s3k_assist')===2 && skIntField(after,'s3k_sidekick')===4 &&
    boolBit(after,'obj_boss_controlled')===1
  const stepInRange = () => {
    const dx = finiteField(after,'player_x')-finiteField(before,'player_x')
    const dy = foldActY(finiteField(after,'player_y')-finiteField(before,'player_y'),zone,act)
    return Math.abs(dx)<=24 && Math.abs(dy)<=24
  }
  if (wasCarry && isCarry) return ring.near(before) && partnerPassed(before,after) && stepInRange()
  if (wasCarry && !isCarry) {
    if (skIntField(after,'s3k_assist')!==0 || boolBit(after,'obj_boss_controlled')!==0 || !stepInRange()) return false
    if (ring.near(after)) return true
    const droppedAfterHang = skIntField(after,'s3k_sidekick')===1 && partnerPassed(before,after) &&
      (!Object.hasOwn(after,'vx') || finiteField(after,'vx')===0) &&
      (!Object.hasOwn(after,'vy') || finiteField(after,'vy')===1)
    return ring.near(before) && droppedAfterHang
  }
  if (!wasCarry && isCarry) {
    // grab_box places contact within [-16,16) in x and (after_y-20,after_y-4] in y relative to hang at (tails_x,tails_y-28)
    if (!partnerPassed(before,after)) return false
    const dx = finiteField(after,'player_x')-ring.x
    const dy = foldActY(finiteField(after,'player_y')+ring.y,zone,act)
    return dx>-40 && dx<40 && dy>-36 && dy<60
  }
  return ring.near(after)
}

// both players walk the same nearby list. only sonic breaks monitors. lightning and
// flying battery cargo can move rings away from their decoded positions
function ringGainCaps(zone:number, act:number, ring:GiantRingEntry, before:SkState, p2:boolean) {
  const inv = actRingInventory(zone,act)
  const attracted = skIntField(before,'obj_shield')===6
  const ordinary = attracted ? inv.ordinary.length : inv.ordinary.filter(({x,y})=>
    inNearby(before,x,y,zone,act) &&
    (p2 || Math.abs(x-ring.x)<42 && Math.abs(foldActY(y-ring.y,zone,act))<64)).length
  // hidden monitors can rise before contact
  const reachable = ({x,y,hidden}:RingPoint) => Math.abs(x-ring.x)<46 &&
    (hidden ? Math.abs(x-finiteField(before,'player_x'))<800 : inNearby(before,x,y,zone,act))
  const fixed = ordinary+inv.monitors.filter(reachable).length*10+inv.cargo
  return {fixed,total:fixed+SPILL_POOL,shield:inv.shieldMonitors.some(reachable)}
}

function freshHitPreconditions(before:SkState, after:SkState, superDrain:number) {
  if (superDrain!==0) return false
  if (Object.hasOwn(before,'hurt_active') && boolBit(before,'hurt_active')!==0) return false
  if (Object.hasOwn(before,'s3k_super_active') && boolBit(before,'s3k_super_active')!==0) return false
  if (Object.hasOwn(after,'s3k_super_active') && boolBit(after,'s3k_super_active')!==0) return false
  if (Object.hasOwn(before,'invulnerable_ticks') &&
      !(skIntField(before,'invulnerable_ticks')>=0 && skIntField(before,'invulnerable_ticks')<=1)) return false
  if (Object.hasOwn(before,'obj_invincibility_ticks') &&
      !(skIntField(before,'obj_invincibility_ticks')>=0 && skIntField(before,'obj_invincibility_ticks')<=1)) return false
  if (Object.hasOwn(after,'s3k_hurt_ticks') && skIntField(after,'s3k_hurt_ticks')!==0) return false
  if (Object.hasOwn(after,'invulnerable_ticks') && skIntField(after,'invulnerable_ticks')!==120) return false
  return true
}

// a fresh scatter replaces the old pool with 64-tick cooldowns. old spills can
// contribute to the lost balance, but only ordinary pickups remain after the hit
function scatteredPayout(before:SkState, after:SkState, award:number, gas:number, caps:ReturnType<typeof ringGainCaps>) {
  if (Object.hasOwn(before,'obj_shield') && skIntField(before,'obj_shield')!==0) return false
  if (!caps.shield && Object.hasOwn(after,'obj_shield') && skIntField(after,'obj_shield')!==0) return false
  const loss = skIntField(after,'ring_loss'), rings = skIntField(after,'rings')
  const hit = (paid:number) => {
    const balance = skIntField(before,'rings')+paid
    const extra = Object.hasOwn(after,'ring_loss') ? loss-balance : Math.max(0,1-balance)
    const remaining = caps.fixed-Math.max(0,extra-SPILL_POOL)
    return balance+extra>0 && extra>=0 && extra<=caps.total &&
      rings>=award-paid-gas && rings<=award-paid+remaining
  }
  // an emerald closes damage immediately. a full-set award can precede or follow a hit
  return hit(0) || award>0 && hit(award)
}

function gasDrain(before:SkState, after:SkState, p2=false) {
  if (skIntField(before,'s3k_zone_index')!==10) return 0
  const immune = skIntField(before,'obj_shield')===7 || skIntField(after,'obj_shield')===7 ||
    skIntField(after,'s3k_dead')!==0
  return Number(!immune)+Number(p2)
}

function superDrainDue(before:SkState, after:SkState) {
  const zone = skIntField(before,'s3k_zone_index'), beforeRings = skIntField(before,'rings')
  // engine/player/super_forms.py _playing excludes carries, boss holds, locks and ended stages from draining
  return boolBit(before,'s3k_super_active')===1 && beforeRings>0 &&
    skIntField(before,'s3k_transition_lock')===0 &&
    (!Object.hasOwn(before,'s3k_over') || skIntField(before,'s3k_over')===0) &&
    (!Object.hasOwn(before,'s3k_time_over') || skIntField(before,'s3k_time_over')===0) &&
    (!Object.hasOwn(before,'s3k_transition_state') || skIntField(before,'s3k_transition_state')===0) &&
    (!Object.hasOwn(before,'obj_boss_controlled') || boolBit(before,'obj_boss_controlled')===0) &&
    (!Object.hasOwn(before,'s3k_assist') || skIntField(before,'s3k_assist')!==2) &&
    (!Object.hasOwn(before,'s3k_sidekick') || skIntField(before,'s3k_sidekick')!==4) &&
    (!Object.hasOwn(before,'s3k_ctrl_locked') || boolBit(before,'s3k_ctrl_locked')===0) &&
    (!Object.hasOwn(before,'obj_boss_defeated') || boolBit(before,'obj_boss_defeated')===0) &&
    (zone!==10 || ((!Object.hasOwn(before,'s3k_hud_timer') || boolBit(before,'s3k_hud_timer')===1) &&
      (!Object.hasOwn(before,'s3k_level_started') || skIntField(before,'s3k_level_started')===1))) &&
    (!Object.hasOwn(before,'s3k_super_ticks') || skIntField(before,'s3k_super_ticks')===1) &&
    (beforeRings>1
      ? boolBit(after,'s3k_super_active')===1 &&
        (!Object.hasOwn(after,'s3k_super_ticks') || skIntField(after,'s3k_super_ticks')===61)
      : boolBit(after,'s3k_super_active')===0 &&
        (!Object.hasOwn(after,'s3k_super_ticks') || skIntField(after,'s3k_super_ticks')===0))
}

// ring_loss persists after damage. validate a new transfer even when the final
// total also fits the ordinary reward range. an emerald clears hurt_active on contact
function validPayout(before:SkState, after:SkState, ring:GiantRingEntry, full:boolean) {
  const initial = skIntField(before,'rings'), final = skIntField(after,'rings')
  const oldLoss = skIntField(before,'ring_loss'), loss = skIntField(after,'ring_loss')
  if (Object.hasOwn(before,'ring_loss') && !(oldLoss>=0) || Object.hasOwn(after,'ring_loss') && !(loss>=0)) return false
  const changed = Number.isFinite(oldLoss) && Number.isFinite(loss) && oldLoss!==loss
  if (!full && !Object.hasOwn(before,'rings') && !Object.hasOwn(after,'rings')) return !changed
  if (!(initial>=0 && initial<=999 && final>=0 && final<=999)) return false
  const p2 = full && skIntField(before,'s3k_character')===0 && partnerPassed(before,after)
  const caps = ringGainCaps(skIntField(before,'s3k_zone_index'),skIntField(before,'s3k_act'),ring,before,p2)
  const drain = Number(full && superDrainDue(before,after)), gas = gasDrain(before,after,p2)
  const award = full ? 50 : 0
  const balance = initial+award-drain
  const bounded = final>=Math.min(999,balance-gas) && final<=balance+caps.total
  const hurt = boolBit(before,'hurt_active')===0 && boolBit(after,'hurt_active')===1
  const clearedHit = !full && skIntField(after,'invulnerable_ticks')===120 && skIntField(before,'invulnerable_ticks')<=1
  if (!hurt && !clearedHit && !changed && bounded) return true
  if (full && !hurt || !freshHitPreconditions(before,after,drain)) return false
  if (!full && !Object.hasOwn(after,'invulnerable_ticks') && !Object.hasOwn(after,'ring_loss')) return false
  const absorbed = !changed && bounded &&
    (caps.shield || (!Object.hasOwn(before,'obj_shield') || skIntField(before,'obj_shield')>0) &&
      (!Object.hasOwn(after,'obj_shield') || skIntField(after,'obj_shield')===0))
  return absorbed || scatteredPayout(before,after,award,gas,caps)
}

/** @internal Check contact eligibility before movement and the corresponding award after movement. */
export function ringPaid(before:SkState, after:SkState, mask:number) {
  if (!openContact(before) || after.mode!=='play' || map(before)!==map(after)) return false
  const zone = skIntField(after,'s3k_zone_index'), act = skIntField(after,'s3k_act')
  const ring = actRingInventory(zone,act).giant.get(skIntField(after,'s3k_special_last'))
  const next = skIntField(after,'s3k_emeralds'), hold = skIntField(after,'s3k_ring_hold')
  if (!ring || !inNearby(before,ring.x,ring.y,zone,act) || !validPayout(before,after,ring,mask===127)) return false
  if (mask===127) return ringContacted(before,after,zone,act,ring) && next===mask && hold===0 &&
    boolBit(after,'s3k_zone_emerald')===boolBit(before,'s3k_zone_emerald')
  if (Object.hasOwn(before,'s3k_super_active') && boolBit(before,'s3k_super_active')!==0) return false
  if (Object.hasOwn(after,'s3k_assist') && skIntField(after,'s3k_assist')!==0) return false
  if (Object.hasOwn(after,'obj_boss_controlled') && boolBit(after,'obj_boss_controlled')!==0) return false
  if (Object.hasOwn(after,'hurt_active') && boolBit(after,'hurt_active')!==0) return false
  return ring.near(after) && next===mask*2+1 && hold===221 && skIntField(after,'s3k_dead')===0 &&
    boolBit(after,'s3k_zone_emerald')===1 && carryConsistent(after)
}

// older traces only recorded the layout, before diagnostics could expose a custom jump binding
function jumpIsZ(state:SkState) {
  if (!Object.hasOwn(state,'s3k_key_jump')) return skIntField(state,'opt_keys')===1
  return state.s3k_key_jump===90 || String(state.s3k_key_jump).toLowerCase()==='z'
}

function sampledZ(physical:SkState|undefined, padA:number, padB:number) {
  const jump = boolBit(physical,'s3k_sample_jump')
  if (jump===0) return 0
  if (jump===1 && (padA===0 && padB===0 || boolBit(physical,'s3k_pad_jump')===0)) return 1
  return NaN
}

// the combined enter bit cannot distinguish a held start from a literal key after a diagnostic write
function tapeEnterDown(events:SkExpectedIdentities['events'], tick:number) {
  let held = false
  for (const [time,list] of Object.entries(events ?? {})) {
    if (Number(time)>tick) continue
    for (const event of list) if (event.key==='Enter') held = event.down===true
  }
  return held
}

function endingSkip(
  prior:SkState,
  {before,after,tick,slot}:SkTick,
  physPrior?:SkState,
  physBefore?:SkState,
  reset?:SkState,
  history?:{sampled:boolean, zReleased:boolean, writes?:SkState, enterDown?:boolean, enterReleased?:boolean},
) {
  const physAfter = reset ?? physBefore
  if (!validOptionValues(prior) || !sameOptions(prior,before) || !validOptionStep(before,after))
    throw Error('Invalid ending options at tick '+tick)
  const readBit = (state:SkState|undefined, name:string, label:string) => readValidBit(state,name,label,tick)
  // legacy traces may omit either source. keep an unknown bit distinct from a release
  const reconcile = (name:string, left:number, right:number) => {
    if (Number.isNaN(left)) return right
    if (Number.isFinite(right) && left!==right) throw Error('Inconsistent ending '+name+' at tick '+tick)
    return left
  }
  const previous = (name:string) => reconcile(name,readBit(prior,name,'ending'),readBit(before,name,'ending'))
  const current = (name:string) => readBit(after,name,'ending')
  const priorPadOff = padDisabled(prior), beforePadOff = padDisabled(before), afterPadOff = padDisabled(after)
  checkPadAndPhysical(prior,physPrior,tick,priorPadOff,'ending')
  checkPadAndPhysical(before,physBefore,tick,beforePadOff,'ending')
  checkPadAndPhysical(after,physAfter,tick,afterPadOff,'ending')
  for (const [state,disabled] of [[prior,priorPadOff],[before,beforePadOff],[after,afterPadOff]] as const) {
    if (disabled && readBit(state,'menu_start_prev','ending')===1)
      throw Error('Disabled gamepad menu_start_prev at tick '+tick)
  }
  const padBit = (state:SkState, phys:SkState|undefined, disabled:boolean, name:string) => {
    const value = reconcile(name,readBit(phys,name,'physical'),readBit(state,name,'ending'))
    return disabled ? reconcile(name,value,0) : value
  }
  // the extension polls once per step, including ticks without a recorded physical sample
  const priorPad = (name:string) => padBit(prior,physPrior,priorPadOff,name)
  const pads:Record<string,number> = {}
  for (const name of ALL_PADS) {
    const value = reconcile(name,padBit(before,physBefore,beforePadOff,name),padBit(after,physAfter,afterPadOff,name))
    pads[name] = slot>1 ? reconcile(name,priorPad(name),value) : value
  }
  const {s3k_pad_a:padA,s3k_pad_b:padB,s3k_pad_start:padStart} = pads
  const priorPadA = priorPad('s3k_pad_a')
  const wasStart = reconcile('menu_start_prev',previous('menu_start_prev'),priorPad('s3k_pad_start'))
  const nowStart = reconcile('menu_start_prev',current('menu_start_prev'),padStart)
  const seededEnter = history?.writes?.enter_prev!==undefined
  const wasEnter = reconcile('enter_prev',previous('enter_prev'),!seededEnter && wasStart===1 ? 1 : NaN)
  const nowEnter = reconcile('enter_prev',current('enter_prev'),nowStart===1 ? 1 : NaN)
  const wasQ = previous('menu_q_prev'), nowQ = current('menu_q_prev')
  if (jumpIsZ(after) && reset && !Object.hasOwn(reset,'s3k_sample_jump'))
    throw Error('Missing keyboard sample on ending reset at tick '+tick)
  const fromFrame = slot===1 && jumpIsZ(before) ? sampledZ(physBefore,padA,padB) : NaN
  const fromReset = jumpIsZ(after) ? sampledZ(reset,padA,padB) : NaN
  const keyZ = reconcile('keyboard confirm',fromFrame,fromReset)
  const priorKey = jumpIsZ(prior) && history?.sampled ? sampledZ(physPrior,priorPadA,priorPad('s3k_pad_b')) : NaN
  // menu_key combines keyboard Z and pad A before finding the edge
  // a diagnostic write replaces the last menu bit, even when the preceding sample proved a release
  const seededZ = history?.writes?.menu_z_prev!==undefined
  const observedZ = reconcile('menu_z_prev',previous('menu_z_prev'),seededZ ? NaN : priorPadA===1 ? 1 : priorKey)
  const wasZ = reconcile('menu_z_prev',observedZ,!seededZ && history?.zReleased ? 0 : NaN)
  const nowZ = reconcile('menu_z_prev',current('menu_z_prev'),padA===1 ? 1 : keyZ)
  const wasSpace = previous('menu_space_prev'), nowSpace = current('menu_space_prev')
  const edge = wasZ===0 && nowZ===1 || wasSpace===0 && nowSpace===1
  const noEdge = (wasZ===1 || nowZ===0) && (wasSpace===1 || nowSpace===0)
  // clock_tick writes confirm once. returning to the title resets the sampler but keeps that edge
  const recorded = Object.hasOwn(before,'confirm_edge') || Object.hasOwn(after,'confirm_edge')
  // a new pad A press alone can't prove an edge when the previous keyboard Z state is missing
  const confirm = recorded ? readBit(before,'confirm_edge','ending') : Number(edge)
  if (recorded) {
    if (confirm!==readBit(after,'confirm_edge','ending')) throw Error('Changed confirm_edge at tick '+tick)
    if (edge && confirm!==1 || noEdge && confirm===1)
      throw Error('Inconsistent confirm_edge at tick '+tick)
  }
  // a held start can restore the combined bit after a diagnostic reset without a keyboard press
  const heldStart = wasStart!==0 && nowStart!==0 && !history?.enterReleased
  const enter = wasEnter===0 && nowEnter===1 && !(seededEnter && heldStart && !history?.enterDown)
  const skip = confirm===1 || wasStart===0 && nowStart===1 || wasQ===0 && nowQ===1 || enter
  // an ignored start, q or enter press doesn't weaken a recorded absence of confirmation
  const noConfirm = recorded ? confirm===0 : !skip && skIntField(before,'s3k_ending_ticks')>=59
  const zReleased = nowZ===0 || (wasZ===0 && noConfirm)
  return {skip,zReleased}
}

// the ending starts before the play clock advances. older probes omit some optional counters
const ENDING_COUNTERS = ['s3k_timer_ticks','lives','score','s3k_next_life','rings','deaths','s3k_respawns','s3k_special_count']
const ENDING_CLEARS = ['s3k_transition_state','s3k_transition_lock','s3k_transition_ticks','s3k_ring_hold',
  's3k_ddz_active','s3k_ddz_entry','s3k_super_active','pending_load','s3k_over','s3k_dead']
const ENDING_REQUIRED = [...ENDING_CLEARS,'title_row','s3k_special_last']
const ENDING_INPUTS = ['confirm_edge','menu_z_prev','menu_space_prev','menu_q_prev','enter_prev']
const TITLE_MENUS = ['title','options','controls','acts','code_character','code']

function endingInputs(state:SkState) {
  if (![1,2,3].includes(skIntField(state,'opt_keys'))) return false
  if (Object.hasOwn(state,'opt_pad') || Object.hasOwn(state,'s3k_pad_start')) {
    if (!Number.isFinite(boolBit(state,'menu_start_prev'))) return false
  }
  return ENDING_INPUTS.every(name=>Number.isFinite(boolBit(state,name)))
}

function endingProgress(origin:SkState, prior:SkState|undefined, full:boolean) {
  const counters = ['stage_ticks','title_ticks',...ENDING_COUNTERS]
  if (full && (!endingInputs(origin) || ENDING_REQUIRED.some(name=>!Object.hasOwn(origin,name)))) return false
  // zone entry clears the placement list. none of the three terminal zones has giant rings
  if (prior && prior.s3k_special_last!==origin.s3k_special_last) return false
  if (Object.hasOwn(origin,'s3k_special_last') && origin.s3k_special_last!=='' &&
      (full || skIntField(origin,'s3k_special_last')!==0)) return false
  const title = skIntField(origin,'title_row')
  if (Object.hasOwn(origin,'title_row') && !(title>=1 && title<=6)) return false
  // death egg exits on the last results tick. the seeded sky rescue can bypass its first lock tick
  const terminal = map(origin)
  for (const name of ENDING_CLEARS) {
    if (!Object.hasOwn(origin,name)) continue
    const value = skIntField(origin,name)
    if (name==='s3k_transition_ticks') {
      if (!(value>=(terminal==='13/3' ? 450 : 0))) return false
    } else if (name==='s3k_transition_state') {
      if (value!==(terminal==='13/3' ? 2 : 0)) return false
    } else if (name==='s3k_transition_lock') {
      if (terminal==='12/2' ? ![0,2].includes(value) : value!==Number(terminal==='13/3')) return false
    } else if (name==='s3k_super_active' && terminal!=='14/1') {
      if (![0,1].includes(value)) return false
    } else if (value!==Number(terminal==='14/1' && ['s3k_ddz_active','s3k_super_active'].includes(name))) return false
  }
  return counters.every(name=>{
    if (!full && !Object.hasOwn(origin,name) && (!prior || !Object.hasOwn(prior,name))) return true
    const value = skIntField(origin,name)
    if (!(value>=0) || prior && value!==skIntField(prior,name)) return false
    if (name==='lives') return value>=1 && value<=99
    if (name==='score') return value<=9999990
    if (name==='rings') return value<=999
    if (name==='s3k_special_count') return value===0
    if (name==='s3k_timer_ticks') return value<=35999
    if (name==='s3k_next_life') return value>0 && value<=10000000 && value%50000===0 &&
      (!Object.hasOwn(origin,'score') || value===(Math.floor(skIntField(origin,'score')/50000)+1)*50000)
    return true
  })
}

// the tick opens with the previous key states and closes after recording the new ones
function menuEdge(before:SkState, after:SkState, name:string) {
  return boolBit(before,name)===0 && boolBit(after,name)===1
}

const MENU_DIRECTIONS = ['left','right','up','down']
const MENU_BINDINGS = [...MENU_DIRECTIONS,'jump','boost']

function layoutChanged(before:SkState, after:SkState) {
  if (before.mode!=='options') return false
  if (Object.hasOwn(before,'opt_keys') && Object.hasOwn(after,'opt_keys'))
    return skIntField(before,'opt_keys')!==skIntField(after,'opt_keys')
  return MENU_BINDINGS.some(action=>{
    const name = 's3k_key_'+action
    return Object.hasOwn(before,name) && Object.hasOwn(after,name) && before[name]!==after[name]
  })
}

// the live gate requires the current recorder fields. standalone diagnostics can read older sparse rows
export function checkEndingLayout(evidence:SkEvidence) {
  const campaign = campaigns.includes(evidence.route.id)
  if (!campaign && !evidence.route.id.includes('/ending-')) return
  let started = false
  for (const {before,after,tick} of evidence.ticks) {
    if (before.mode==='ending' || after.mode==='ending') started = true
    if (!started) continue
    for (const state of [before,after]) {
      const layout = KEY_LAYOUTS[skIntField(state,'opt_keys')-1]
      if (state.s3k_key_jump===undefined || campaign && state.s3k_key_jump!==layout?.[4])
        throw Error('Missing or inconsistent ending jump binding at tick '+tick)
      if (state.s3k_key_boost===undefined || campaign && state.s3k_key_boost!==layout?.[5] ||
          !Number.isFinite(boolBit(state,'menu_x_prev')) ||
          (before.mode==='options' || before.mode==='title') && !Number.isFinite(boolBit(state,'menu_o_prev')))
        throw Error('Missing or inconsistent ending back input at tick '+tick)
      for (const [i,dir] of MENU_DIRECTIONS.entries()) {
        const key = state['s3k_key_'+dir]
        if (key===undefined || !Number.isFinite(boolBit(state,'menu_'+dir+'_prev')) ||
            campaign && key!==layout?.[i]) throw Error('Missing or inconsistent ending controls at tick '+tick)
      }
    }
  }
}

function menuPad(state:SkState, physical:SkState|undefined, name:string, disabled=false) {
  if (disabled) return 0
  return boolBit(physical && Object.hasOwn(physical,name) ? physical : state,name)
}

// older captures omitted horizontal bindings but still recorded the selected layout
function menuBinding(state:SkState, action:string) {
  return state['s3k_key_'+action] ?? KEY_LAYOUTS[skIntField(state,'opt_keys')-1]?.[MENU_BINDINGS.indexOf(action)]
}

// any action can reveal a literal key unless its gameplay pad input masks the key
function keyboardSample(state:SkState, physical:SkState|undefined, key:string) {
  for (const action of MENU_BINDINGS) {
    if (menuBinding(state,action)!==key) continue
    const sample = boolBit(physical,'s3k_sample_'+action)
    if (sample===0 || sample===1 && menuPad(state,physical,'s3k_pad_'+action,padDisabled(state))===0) return sample
  }
  return NaN
}

function menuArrow(state:SkState, physical:SkState|undefined, dir:string, fresh:boolean, first=NaN) {
  const disabled = fresh && padDisabled(state)
  const pad = menuPad(state,physical,'s3k_pad_'+dir,disabled)
  // a layout reset may stop sampling this arrow before the menu records it
  if (pad===1 || first===1) return 1
  if (first===0 && pad===0) return 0
  if (!fresh) return NaN
  const sample = boolBit(physical,'s3k_sample_'+dir)
  if (menuBinding(state,dir)===dir+' arrow' && Number.isFinite(sample)) return sample
  const key = keyboardSample(state,physical,dir+' arrow')
  if (key===1 || pad===0 || sample===0) return key
  return NaN
}

// retain explicit tape bindings when an older snapshot omits them, until options reapplies the layout
function menuSeeds(bindings:SkState, writes?:SkState) {
  if (!writes) return
  for (const action of MENU_BINDINGS) {
    const key = 's3k_key_'+action
    if (Object.hasOwn(writes,key)) bindings[key] = writes[key]
  }
}

function seededBindings(events:SkExpectedIdentities['events'], reset:number, through:number) {
  const bindings:SkState = {}
  for (const [time,list] of Object.entries(events ?? {})) {
    if (Number(time)>reset && Number(time)<=through) for (const event of list) menuSeeds(bindings,event.set)
  }
  return bindings
}

// the last two arrival reads are keys_apply and begin_stage, in that order
function zoneLayoutTick(row:SkTick, samples?:SkSample[]) {
  if (!samples) return row.tapeTick
  const last = samples.findLastIndex(sample=>sample.frame===row.frame)
  const init = samples[last-1]
  if (!init || init.frame!==row.frame || init.kind!=='reset') return row.tapeTick
  if (row.paidStep===undefined) return init.step
  // after the departure slot is paid, the tape waits on its next row until frame zero
  return row.tapeTick+(row.paidStep-row.step)+Number(init.step>row.paidStep)
}

function menuHistory(row:SkTick, samples?:SlotSamples) {
  const {after} = row
  const state = !samples || samples.resets.length ? after : row.before
  const fresh = row.slot===1 || !!samples?.resets.length
  const physical = samples?.after.physical
  const inferred:SkState = {}
  for (const dir of MENU_DIRECTIONS) {
    const key = 'menu_'+dir+'_prev'
    if (Object.hasOwn(after,key)) continue
    const first = row.slot===1 && samples?.resets.length
      ? keyboardSample(row.before,samples.before.physical,dir+' arrow') : NaN
    const held = menuArrow(state,physical,dir,fresh,first)
    if (Number.isFinite(held)) inferred[key] = held
  }
  const disabled = !!samples && fresh && padDisabled(state)
  const b = menuPad(state,physical,'s3k_pad_b',disabled)
  const select = menuPad(state,physical,'s3k_pad_select',disabled)
  let x = fresh ? keyboardSample(state,physical,'x') : NaN
  if (row.slot===1 && samples?.resets.length) {
    const first = keyboardSample(row.before,samples.before.physical,'x')
    if (Number.isFinite(first)) {
      if (Number.isFinite(x) && first!==x) throw Error('Changed menu back key at tick '+row.tick)
      x = first
    }
  }
  const back = b===1 || select===1 || x===1 ? 1 : b===0 && select===0 && x===0 ? 0 : NaN
  if (Number.isFinite(back)) {
    if (Object.hasOwn(after,'menu_x_prev') && boolBit(after,'menu_x_prev')!==back)
      throw Error('Inconsistent menu back input at tick '+row.tick)
    if (!Object.hasOwn(after,'menu_x_prev')) inferred.menu_x_prev = back
  }
  return Object.keys(inferred).length ? {...inferred,...after} : after
}

function titleMovement(prior:SkState, tick:SkTick, physical:SkState|undefined, reset?:SkState, writes?:SkState) {
  const {before,after} = tick
  const row = skIntField(before,'title_row'), next = skIntField(after,'title_row')
  const applied = layoutChanged(before,after)
  if (applied && !KEY_LAYOUTS.some((layout:string[],index:number)=>
    (!Object.hasOwn(after,'opt_keys') || skIntField(after,'opt_keys')===index+1) &&
    MENU_BINDINGS.every((action,i)=>after['s3k_key_'+action]===undefined || after['s3k_key_'+action]===layout[i])))
    return false
  // a seeded diagnostic can override a binding before this slot. only a layout change rewrites it within the slot
  for (const action of MENU_BINDINGS) {
    const binding = 's3k_key_'+action
    const expected = writes?.[binding] ?? prior[binding]
    if (expected!==undefined && Object.hasOwn(before,binding) && expected!==before[binding]) return false
    if (!applied && before[binding]!==undefined && Object.hasOwn(after,binding) && after[binding]!==before[binding]) return false
  }
  const horizontal = {min:0,max:0}, vertical = {min:0,max:0}
  const fresh = !!reset || tick.slot===1
  const read = reset ?? physical, state = reset || !physical && (applied || possibleLayoutPoll(tick)) ? after : before
  for (const dir of MENU_DIRECTIONS) {
    const name = 'menu_'+dir+'_prev', step = dir==='up' || dir==='left' ? -1 : 1
    const axis = dir==='left' || dir==='right' ? horizontal : vertical
    let first = NaN
    if (reset && tick.slot===1) {
      first = keyboardSample(before,physical,dir+' arrow')
      const last = keyboardSample(after,reset,dir+' arrow')
      if (Number.isFinite(first) && Number.isFinite(last) && first!==last) return false
    }
    const held = menuArrow(state,read,dir,fresh,first)
    const old = boolBit(before,name), current = boolBit(after,name)
    if ([prior,before,after].some(state=>Object.hasOwn(state,name) && !Number.isFinite(boolBit(state,name)))) return false
    const history = writes && Object.hasOwn(writes,name) ? writes : prior
    if (Number.isFinite(old) && Object.hasOwn(history,name) && old!==boolBit(history,name) ||
        Number.isFinite(current) && Number.isFinite(held) && held!==current) return false
    const was = Number.isFinite(old) ? old : boolBit(history,name)
    const now = Number.isFinite(current) ? current : held
    // even without pad bits, a swapped sample requires the pad direction or its bound arrow
    if (fresh && now===0 && boolBit(read,'s3k_sample_'+dir)===1 &&
        MENU_DIRECTIONS.some(other=>menuBinding(state,dir)===other+' arrow' && boolBit(after,'menu_'+other+'_prev')===0))
      return false
    if (was===1 || now===0) continue
    // sparse history can leave one edge optional without weakening the other direction
    const certain = was===0 && now===1
    if (certain || step<0) axis.min+=step
    if (certain || step>0) axis.max+=step
  }
  const hasRow = Object.hasOwn(before,'title_row')
  const character = skIntField(before,'s3k_character'), selected = skIntField(after,'s3k_character')
  if (before.mode==='code_character' || before.mode==='title' && (row===6 || !hasRow && character!==selected)) {
    const delta = (selected-character+4)%4
    const step = delta===3 ? -1 : delta
    if (step<horizontal.min || step>horizontal.max) return false
  }
  if (before.mode!=='title' || !hasRow) return true
  for (let delta=vertical.min;delta<=vertical.max;delta++) if (next===(row-1+delta+6)%6+1) return true
  return false
}

// options reads the menu before applying a layout. a reset may then pick up a pad toggle from slot one
function optionEdge(row:SkTick, samples:SlotSamples|undefined, key:string, pad:string, refreshed=false) {
  const {before,after,slot} = row
  const prior = boolBit(before,key), held = boolBit(after,key)
  if (prior===1) return false
  const press = prior===0 ? true : undefined
  if (slot>1 && before.mode==='options' &&
      (samples ? samples.resets.length : refreshed)) {
    // the menu acted before the second read. both B and Select stand in for X
    const pads = key==='menu_x_prev' ? [pad,'s3k_pad_select'] : [pad]
    const original = pads.map(name=>menuPad(before,samples?.before.physical,name))
    if (original.includes(1)) return press
    // a reset changes the pad reading, but the literal keyboard key is stable throughout the slot
    const literal = key==='menu_x_prev' ? 'x' : key==='menu_z_prev' ? 'z' : 'enter'
    const keyboard = keyboardSample(after,samples?.after.physical,literal)
    if (keyboard===1) return press
    if (keyboard===0 && original.every(value=>value===0)) return false
    for (const name of pads) {
      const refreshed = menuPad(after,samples?.after.physical,name,padDisabled(after))
      const active = name==='s3k_pad_start' && Number.isNaN(refreshed) ? boolBit(after,'menu_start_prev') : refreshed
      if (active!==0 && held===1) return undefined
    }
  }
  if (held===0) return false
  return held===1 ? press : undefined
}

// older menu traces may omit confirmation but still show every key that could have caused it
function legacyMenuConfirm(prior:SkState, before:SkState, after:SkState, disabled:boolean) {
  let possible = false
  for (const key of ['menu_z_prev','menu_space_prev','menu_start_prev']) {
    if (key==='menu_start_prev' && (before.mode!=='title' || disabled)) continue
    let old = boolBit(before,key)
    let held = boolBit(after,key)
    if (key==='menu_start_prev') {
      if (!Number.isFinite(old)) old = boolBit(prior,'s3k_pad_start')
      if (!Number.isFinite(held)) held = boolBit(after,'s3k_pad_start')
      if (!Number.isFinite(held) && boolBit(after,'enter_prev')===0) held = 0
    }
    if (old===0 && held===1) return 1
    if (old!==1 && held!==0) possible = true
  }
  return possible ? NaN : 0
}

// the previous tick and any intervening tape writes supply omitted history, never the new confirmation
function legacyMenuHistory(prior:SkState, before:SkState, tick:number) {
  const state = {...before}
  for (const key of ['menu_z_prev','menu_space_prev','menu_start_prev','menu_x_prev','menu_q_prev','menu_o_prev',
    'enter_prev','menu_left_prev','menu_right_prev','menu_up_prev','menu_down_prev']) {
    if (!Object.hasOwn(prior,key)) continue
    if (!Object.hasOwn(before,key)) state[key] = prior[key]
    else if (boolBit(before,key)!==boolBit(prior,key)) throw Error('Broken '+key+' before tick '+tick)
  }
  return state
}

// the title acts on its old row before moving the cursor. only the web menu bypasses the character picker
function endingMenuStep(prior:SkState, tick:SkTick, samples:SlotSamples|undefined, wasDisabled=false, refreshed=false) {
  const {before,after} = tick, full = !!samples
  const row = skIntField(before,'title_row'), next = skIntField(after,'title_row')
  const title = before.mode==='title', picker = before.mode==='code_character'
  const hasRow = Object.hasOwn(before,'title_row')
  const moved = Math.abs(skIntField(after,'s3k_character')-skIntField(before,'s3k_character'))
  const canPick = picker || title && (!hasRow || row===6)
  if (moved===2 || moved!==0 && !canPick) return false
  if (hasRow && (row!==skIntField(prior,'title_row') ||
      (title ? ![0,1,5].includes(Math.abs(next-row)) : next!==row))) return false
  let confirm = boolBit(before,'confirm_edge')
  if (full) {
    const keys = ['menu_z_prev','menu_space_prev','menu_q_prev','enter_prev']
    if (Object.hasOwn(before,'menu_x_prev')) keys.push('menu_x_prev')
    if (Object.hasOwn(before,'menu_o_prev')) keys.push('menu_o_prev')
    if (Object.hasOwn(before,'menu_start_prev')) keys.push('menu_start_prev')
    if (keys.some(key=>boolBit(prior,key)!==boolBit(before,key))) return false
    const pressed = menuEdge(before,after,'menu_space_prev') || title && menuEdge(before,after,'menu_start_prev') ||
      optionEdge(tick,samples,'menu_z_prev','s3k_pad_a')
    if (pressed!==undefined && confirm!==Number(pressed) || confirm!==boolBit(after,'confirm_edge')) return false
  } else if (title || picker || before.mode==='controls' || before.mode==='acts') {
    const inferred = legacyMenuConfirm(prior,before,after,tick.slot===1 ? padDisabled(before) : wasDisabled)
    const recorded = boolBit(after,'confirm_edge')
    if (!Number.isFinite(confirm)) confirm = Number.isFinite(recorded) ? recorded : inferred
    if (Number.isFinite(inferred) && confirm!==inferred || Number.isFinite(recorded) && confirm!==recorded) return false
  }
  if (!title) {
    if (before.mode==='acts' && confirm===1) return false
    const options = before.mode==='options', controls = before.mode==='controls'
    const back = optionEdge(tick,samples,'menu_x_prev','s3k_pad_b',refreshed)
    const enter = (controls || options) && optionEdge(tick,samples,'enter_prev','s3k_pad_start',refreshed)
    if (back || enter || menuEdge(before,after,'menu_q_prev') || options && menuEdge(before,after,'menu_o_prev') ||
        controls && confirm===1) return after.mode==='title'
    // a missing history bit can hide an edge. older options traces also omitted the O shortcut
    const noPress = (key:string) => boolBit(before,key)===1 || boolBit(after,key)===0
    const noBack = back===false && noPress('menu_q_prev')
    if (after.mode==='title' && noBack && enter===false &&
        (!controls || confirm===0) && (!options || noPress('menu_o_prev'))) return false
    if (picker) {
      if (after.mode!=='title' && Number.isFinite(confirm))
        return after.mode===(confirm ? 'code' : 'code_character')
    }
    return before.mode===after.mode || after.mode==='title' || picker && after.mode==='code'
  }
  if (confirm===1 && row===1 && !(map(before)==='13/3' && skIntField(before,'s3k_character')===3)) return false
  // missing confirmation or cursor history leaves only the possible row actions and the standing title
  if (confirm!==0 && moved===0 && (!hasRow || row>=2 && row<=5)) {
    const code = boolBit(before,'hfr_web_menu')===1 ? 'code' : 'code_character'
    const targets = [code,'acts','options','controls']
    if (hasRow ? after.mode===targets[row-2] : targets.includes(String(after.mode))) return true
    if ((!full || !hasRow) && (!hasRow || row===2) && !Object.hasOwn(before,'hfr_web_menu') &&
        (after.mode==='code' || after.mode==='code_character')) return true
    if (confirm===1 && hasRow) return false
  }
  // the options shortcut also works without confirmation while the title is visible
  if (menuEdge(before,after,'menu_o_prev')) return after.mode==='options'
  if (boolBit(before,'menu_o_prev')===1 || boolBit(after,'menu_o_prev')===0) return after.mode==='title'
  return after.mode==='title' || after.mode==='options'
}

/** @internal Require one unbroken ending from its first tick through a fresh skip or the automatic title return. */
export function requireReturn(ticks:SkEvidence['ticks'], end:number, samples?:SkEvidence['samples'],
  events?:SkExpectedIdentities['events']) {
  // legacy diagnostic fixtures use an empty array. live receipts require samples in assertSkEvidence
  if (samples?.length===0) samples = undefined
  const startTick = ticks[end]
  const ending = startTick?.after
  const endMap = ending ? map(ending) : ''
  if (!startTick || !ending || !endMap || !(skIntField(ending,'s3k_zone_index')>=SK_FIRST) ||
      startTick.before.mode!=='play' || map(startTick.before)!==endMap)
    throw Error('Missing ending start')
  // the ending advances its own clock. returning to the title leaves the completed run intact
  const origin = startTick.before
  const stageTick = skIntField(origin,'stage_ticks'), emeralds = skIntField(origin,'s3k_emeralds')
  const character = skIntField(origin,'s3k_character')
  const count = emeralds.toString(2).split('1').length-1
  if (!(stageTick>=0 && emeralds>=0 && emeralds<=127 && character>=0 && character<=3) ||
      skIntField(origin,'s3k_emerald_count')!==count || !endingProgress(origin,ticks[end-1]?.after,!!samples))
    throw Error('Invalid ending progress')
  const titleClock = (state:SkState, tick:number) =>
    !Object.hasOwn(origin,'title_ticks') && !Object.hasOwn(state,'title_ticks') ||
    Object.hasOwn(origin,'title_ticks') && tick>=0 && skIntField(state,'title_ticks')===tick
  const preserved = (state:SkState) => map(state)===endMap && state.s3k_code==='' &&
    skIntField(state,'stage_ticks')===stageTick && skIntField(state,'s3k_emeralds')===emeralds &&
    skIntField(state,'s3k_emerald_count')===count && state.s3k_special_last===origin.s3k_special_last &&
    optionalSame(origin,state,ENDING_COUNTERS,name=>skIntField(origin,name)===skIntField(state,name)) &&
    optionalSame(origin,state,ENDING_CLEARS,name=>Object.hasOwn(origin,name) && skIntField(state,name)===0) &&
    (!samples || endingInputs(state))
  const matches = (state:SkState, tick:number) => state.mode==='ending' && preserved(state) &&
    optionalSame(origin,state,['title_row'],name=>skIntField(origin,name)===skIntField(state,name)) &&
    titleClock(state,skIntField(origin,'title_ticks')) && skIntField(state,'s3k_ending_ticks')===tick &&
    skIntField(state,'s3k_character')===character && skIntField(state,'s3k_ending_character')===character &&
    boolBit(state,'s3k_ending_complete')===Number(emeralds===127)
  const cleared = (state:SkState, tick:number) => TITLE_MENUS.includes(String(state.mode)) &&
    optionalSame(origin,state,['title_row'],name=>Object.hasOwn(origin,name) && skIntField(state,name)>=1 && skIntField(state,name)<=6) &&
    skIntField(state,'s3k_character')>=0 && skIntField(state,'s3k_character')<=3 && preserved(state) && titleClock(state,tick) &&
    ['s3k_ending_ticks','s3k_ending_character','s3k_ending_complete'].every(name=>skIntField(state,name)===0)
  if (!matches(ending,0)) throw Error('Missing ending start')
  // walk from slot 1 of the ending-start frame so earlier same-frame resets are consumed in per-slot order
  let firstOnEndFrame = end
  while (firstOnEndFrame>0 && ticks[firstOnEndFrame-1].frame===startTick.frame) firstOnEndFrame--
  for (let i=firstOnEndFrame;i<ticks.length;i++) {
    checkTickSlotOrder(ticks[i],i>firstOnEndFrame ? ticks[i-1] : undefined,Boolean(samples),'')
  }
  const paired = samples ? pairFrameSamples(ticks,firstOnEndFrame,samples,'',false) : undefined
  const endSlot = paired?.get(end)
  if (samples && (!endSlot || endSlot.resets.length!==1 || endSlot.resets[0].physical.mode!=='play' ||
      map(endSlot.resets[0].physical)!==endMap))
    throw Error('Missing ending start reset sample at tick '+startTick.tick)
  let prevSampleAfter = endSlot?.after
  let prevKeySampled = Boolean(endSlot?.resets.length || startTick.slot===1)
  let prevZReleased = false
  let returned = -1
  let titleTicks = 0
  let padRead:LegacyPadRead = {disabled:padDisabled(ending)}
  let bindings:SkState = {}
  if (events) {
    // the boot poll applies the layout after the tape writes for that step
    const boot = samples?.[0]
    let reset = boot?.frame===0 && boot.kind==='reset' ? boot.step : 1
    for (let i=end;i>=0;i--) {
      const {before,after,tapeTick} = ticks[i]
      if (skIntField(before,'s3k_zone_index')!==skIntField(after,'s3k_zone_index')) {
        reset = zoneLayoutTick(ticks[i],samples)
        break
      }
      if (layoutChanged(before,after)) {
        reset = tapeTick
        break
      }
    }
    bindings = seededBindings(events,reset,startTick.tapeTick)
  }
  let history = menuHistory({
    ...startTick,before:{...bindings,...startTick.before},after:{...bindings,...ending},
  },endSlot)
  for (let i=end+1;i<ticks.length;i++) {
    const row = ticks[i], {before,after,tick} = row
    const slotSamples = paired?.get(i)
    const writes = events && skWaitWrites(events,ticks[i-1].tapeTick,row.tapeTick)
    menuSeeds(bindings,writes)
    if (returned>=0 && i===returned+1) padRead.seeded = Object.keys(bindings).length>0
    const priorMenu = writes ? {...history,...writes} : history
    const menuBefore = Object.keys(bindings).length ? {...bindings,...before} : before
    if (layoutChanged(before,after)) bindings = {}
    const menuAfter = Object.keys(bindings).length ? {...bindings,...after} : after
    const menuRow = {...row,before:menuBefore,after:menuAfter}
    if (!titleMovement(history,menuRow,slotSamples?.before.physical,slotSamples?.resets.at(-1)?.physical,writes))
      throw Error('Inconsistent menu arrows at tick '+tick)
    history = menuHistory(menuRow,slotSamples)
    if (returned>=0) {
      const prior = ticks[i-1].after
      const wasDisabled = padRead.disabled
      // the pad refresh and the menu action must see the same history, including intervening tape writes
      const back = priorMenu.menu_x_prev
      const saved = !slotSamples ? legacyMenuHistory(priorMenu,before,tick) :
        back===undefined ? before : {menu_x_prev:back,...before}
      if (!slotSamples) padRead = checkLegacyPads({...row,before:saved},padRead,writes)
      const next = titleTicks + Number(before.mode==='title')
      if (!sameOptions(writes ? {...prior,...writes} : prior,before) || !validOptionStep(before,after))
        throw Error('Invalid title options at tick '+tick)
      // a layout reset refreshes both the keyboard and pad before the menu records its held keys
      const physical = slotSamples?.after.physical
      const fresh = row.slot===1 || !!slotSamples?.resets.length
      const disabled = fresh && padDisabled(slotSamples?.resets.length ? after : before)
      const padA = menuPad(after,physical,'s3k_pad_a',disabled)
      let keyZ = fresh && jumpIsZ(menuAfter)
        ? sampledZ(physical,padA,menuPad(after,physical,'s3k_pad_b',disabled)) : NaN
      if (row.slot===1 && slotSamples?.resets.length && jumpIsZ(menuBefore)) {
        const first = slotSamples.before.physical
        const firstZ = sampledZ(first,menuPad(before,first,'s3k_pad_a',padDisabled(before)),
          menuPad(before,first,'s3k_pad_b',padDisabled(before)))
        if (Number.isFinite(firstZ)) {
          if (Number.isFinite(keyZ) && keyZ!==firstZ) throw Error('Changed menu Z key at tick '+tick)
          keyZ = firstZ
        }
      }
      const z = padA===1 ? 1 : keyZ
      if (Number.isFinite(z) && Object.hasOwn(after,'menu_z_prev') && z!==boolBit(after,'menu_z_prev'))
        throw Error('Inconsistent title keyboard sample at tick '+tick)
      const menu = {...row,before:saved,after:history}
      if (!endingMenuStep(priorMenu,menu,slotSamples,wasDisabled,padRead.refreshed) || before.mode!==prior.mode ||
          skIntField(before,'s3k_character')!==skIntField(prior,'s3k_character') ||
          !cleared(before,titleTicks) || !cleared(after,next))
        throw Error('Left the title or broke the title clock after the ending at tick '+tick)
      titleTicks = next
      continue
    }
    // engine/session/endings.py ignores skips before tick 60 and returns by itself at 4980
    const elapsed = i-end
    if (row.slot>1 && row.step!==ticks[i-1].step) throw Error('Late ending slot at tick '+tick)
    if (!matches(before,elapsed-1)) throw Error('Broken ending before tick '+tick)
    const sampleBefore = slotSamples?.before
    const resetAfter = slotSamples?.resets[0]
    if (samples && after.mode==='title') {
      if (!slotSamples || slotSamples.resets.length!==1 || !resetAfter ||
          resetAfter.physical.mode!=='ending' || map(resetAfter.physical)!==endMap)
        throw Error('Missing ending return reset sample at tick '+tick)
    } else if (samples && slotSamples?.resets.length) {
      throw Error('Unexpected ending reset sample at tick '+tick)
    }
    const {skip,zReleased} = endingSkip(
      priorMenu,menuRow,prevSampleAfter?.physical,sampleBefore?.physical,resetAfter?.physical,
      {sampled:prevKeySampled,zReleased:prevZReleased,writes,
        enterReleased:boolBit(ticks[i-1].after,'enter_prev')===0,
        enterDown:writes?.enter_prev!==undefined && tapeEnterDown(events,row.tapeTick)},
    )
    prevZReleased = zReleased
    prevSampleAfter = slotSamples?.after
    prevKeySampled = Boolean(resetAfter || row.slot===1)
    if (elapsed<4980 && matches(after,elapsed)) {
      if (elapsed>=60 && skip) throw Error('Ignored ending skip at tick '+tick)
      continue
    }
    if (elapsed<60 || after.mode!=='title' || !cleared(after,0) || skIntField(after,'s3k_character')!==character ||
        (Object.hasOwn(after,'title_row') && skIntField(after,'title_row')!==1))
      throw Error('Broken ending or uncleared return at tick '+tick)
    if (elapsed<4980 && !skip)
      throw Error('No fresh ending skip at tick '+tick+(Object.hasOwn(before,'confirm_edge')?'':
        '. Record confirm_edge, menu_z_prev, menu_space_prev, menu_q_prev, enter_prev and menu_start_prev'))
    returned = i
  }
  if (returned<0) throw Error('Missing title return after the ending')
}

/** @internal No fresh contacts can change the reward while the hold is closed. */
export function sameHold(before:SkState, after:SkState, gas=0) {
  const stable = ['ring_loss','s3k_special_last','s3k_ring_row','s3k_ring_flip']
  if (!optionalSame(before,after,stable,name=>skIntField(before,name)===skIntField(after,name))) return false
  if (!Object.hasOwn(before,'rings') && !Object.hasOwn(after,'rings')) return true
  const prev = skIntField(before,'rings'), next = skIntField(after,'rings')
  return next>=Math.max(0,prev-gas) && next<=prev && prev<=999
}

export function checkOutcome(evidence:SkEvidence) {
  const outcome = outcomes.find(row=>row.id===evidence.route.id)
  if (!outcome || evidence.route.zone!==SK_FIRST || !evidence.route.campaign) throw Error('Missing campaign outcome')
  const {mode,complete} = outcome
  const doomsday = mode<2 && complete
  const path = ['7/1','7/2','8/1','8/2','9/1','9/2','10/1','10/2',
    ...mode===3 ? ['11/1','12/2'] : ['10/3','11/1','12/1','13/1','13/2','13/3'],
    ...doomsday ? ['14/1'] : []]
  requireTransfers(evidence,path,mode)
  const {ticks} = evidence
  const start = ticks.findIndex(row=>row.after.mode==='play')
  const end = ticks.findIndex(row=>row.after.mode==='ending')
  const preStart = ticks.slice(0,start)
  const preModes = ['title','options','controls']
  const runModes = ['play','pause','options']
  const freshStart = (state:SkState) =>
    skIntField(state,'s3k_emeralds')===0 && skIntField(state,'s3k_emerald_count')===0 &&
    (!Object.hasOwn(state,'lives') || skIntField(state,'lives')===3) &&
    (!Object.hasOwn(state,'score') || skIntField(state,'score')===0) &&
    (!Object.hasOwn(state,'rings') || skIntField(state,'rings')===0) &&
    (!Object.hasOwn(state,'s3k_zone_emerald') || boolBit(state,'s3k_zone_emerald')===0) &&
    (!Object.hasOwn(state,'obj_checkpoint_number') || skIntField(state,'obj_checkpoint_number')===0) &&
    (!Object.hasOwn(state,'s3k_dead') || skIntField(state,'s3k_dead')===0) &&
    (!Object.hasOwn(state,'s3k_over') || skIntField(state,'s3k_over')===0) &&
    (!Object.hasOwn(state,'deaths') || skIntField(state,'deaths')===0) &&
    (!Object.hasOwn(state,'s3k_respawns') || skIntField(state,'s3k_respawns')===0) &&
    (!Object.hasOwn(state,'stage_ticks') || skIntField(state,'stage_ticks')===0) &&
    (!Object.hasOwn(state,'s3k_timer_ticks') || skIntField(state,'s3k_timer_ticks')===0) &&
    (!Object.hasOwn(state,'s3k_ddz_entry') || boolBit(state,'s3k_ddz_entry')===0) &&
    (!Object.hasOwn(state,'s3k_ddz_active') || boolBit(state,'s3k_ddz_active')===0) &&
    (!Object.hasOwn(state,'s3k_code') || state.s3k_code==='')
  if (start<0 || end<=start || ticks[0].before.mode!=='title' || ticks[start].before.mode!=='title' ||
      skIntField(ticks[start].before,'s3k_character')!==mode ||
      map(ticks[start].before)!==path[0] || map(ticks[start].after)!==path[0] ||
      preStart.some(({before,after})=>!preModes.includes(String(before.mode)) || !preModes.includes(String(after.mode))) ||
      !freshStart(ticks[start].after) || ticks[end].before.mode!=='play' ||
      map(ticks[end].before)!==path.at(-1) || ticks.at(-1)?.after.mode!=='title')
    throw Error('Missing title, fresh start, ending or title return')
  if (skIntField(ticks[start].after,'s3k_ring_hold')!==0) throw Error('Unexpected giant ring hold at campaign start')
  const matchesSpecialLast = (state:SkState, count:number, last:number|'') => {
    if (!Object.hasOwn(state,'s3k_special_last')) return true
    if (count===0) return state.s3k_special_last==='' || state.s3k_special_last===0 || state.s3k_special_last==='0'
    return skIntField(state,'s3k_special_last')===last
  }
  const awards = new Set<number>(), taken = new Set<number>()
  let mask = 0, zoneRings = 0, hold = 0, lastSpecial:number|'' = '', inverted = false, normal = false
  for (let i=start;i<=end;i++) {
    const row = ticks[i], {before,after,tick} = row, prior = i>0 ? ticks[i-1] : undefined
    const crossedPrior = Boolean(prior && skIntField(prior.before,'s3k_zone_index')!==skIntField(prior.after,'s3k_zone_index'))
    if (i>start && !runModes.includes(String(before.mode)) ||
        i<end && !runModes.includes(String(after.mode))) throw Error('Campaign interrupted')
    const next = skIntField(after,'s3k_emeralds')
    if (!Number.isSafeInteger(next)) throw Error('Invalid emerald state at tick '+tick)
    if (i>start && (skIntField(before,'s3k_emeralds')!==mask || skIntField(before,'s3k_emerald_count')!==awards.size))
      throw Error('Unexpected emerald progress before tick '+tick)
    if (i>start && (skIntField(before,'s3k_special_count')!==zoneRings || !matchesSpecialLast(before,zoneRings,lastSpecial)))
      throw Error('Unexpected giant ring count before tick '+tick)
    if (i>start && skIntField(before,'s3k_ring_hold')!==hold)
      throw Error('Broken giant ring hold before tick '+tick)
    if (i>start && hold>0 && !crossedPrior && prior && !sameHold(prior.after,before))
      throw Error('Changed giant ring reward before hold tick '+tick)
    const count = skIntField(after,'s3k_special_count')
    const afterHold = skIntField(after,'s3k_ring_hold')
    if (!Number.isSafeInteger(afterHold) || afterHold<0 || afterHold>221)
      throw Error('Invalid giant ring hold at tick '+tick)
    let awardedEmerald = false
    if (next!==mask || count!==zoneRings) {
      const key = skIntField(after,'s3k_special_last')
      if (count!==zoneRings+1 || taken.has(key) || !ringPaid(before,after,mask))
        throw Error('Unearned giant ring '+key+' at tick '+tick)
      taken.add(key)
      zoneRings++
      lastSpecial = key
      if (next!==mask) { awards.add(key); awardedEmerald = true }
      mask = next
    } else if (!matchesSpecialLast(after,zoneRings,lastSpecial)) {
      throw Error('Changed giant ring placement at tick '+tick)
    }
    const crossedZone = skIntField(before,'s3k_zone_index')!==skIntField(after,'s3k_zone_index')
    if (awardedEmerald) {
      hold = 221
    } else if (hold===0) {
      if (afterHold!==0) throw Error('Unexpected giant ring hold at tick '+tick)
    } else {
      // giant_ring.py decrements hold once per living play tick; pause holds it, death/restart/map/ending clear it
      const livingStep = before.mode==='play' && after.mode==='play' && map(before)===map(after) &&
        skIntField(before,'s3k_dead')===0 && skIntField(after,'s3k_dead')===0
      const died = before.mode==='play' && skIntField(before,'s3k_dead')===0 && skIntField(after,'s3k_dead')!==0 &&
        (!Object.hasOwn(before,'deaths') || !Object.hasOwn(after,'deaths') ||
          skIntField(after,'deaths')===skIntField(before,'deaths')+1)
      const pauseHeld = (before.mode==='play' && after.mode==='pause') ||
        (before.mode==='pause' && (after.mode==='pause' || after.mode==='options')) ||
        (before.mode==='options' && (after.mode==='options' || after.mode==='pause')) ||
        (before.mode==='pause' && after.mode==='play' && skIntField(after,'lives')===skIntField(before,'lives') &&
          (!Object.hasOwn(after,'s3k_over') || skIntField(after,'s3k_over')===0))
      const pauseReset = before.mode==='pause' && after.mode==='play' &&
        (restartedFromPause(before,after) ||
          (skIntField(before,'lives')<=1 && skIntField(after,'lives')===0 &&
            (!Object.hasOwn(after,'s3k_over') || skIntField(after,'s3k_over')===1) &&
            skIntField(after,'s3k_dead')!==0))
      const mapChanged = map(before)!==map(after) && !crossedZone
      const ok = livingStep ? afterHold===hold-1
        : pauseHeld ? afterHold===hold
        : (died || pauseReset || mapChanged || after.mode==='ending') ? afterHold===0
        : crossedZone ? (afterHold===0 || afterHold===hold-1)
        : false
      if (!ok) throw Error('Broken giant ring hold at tick '+tick)
      // both contact passes reopen on the release tick. gas runs after closed contacts
      if (livingStep || pauseHeld) {
        if (Object.hasOwn(before,'s3k_zone_emerald') && boolBit(before,'s3k_zone_emerald')!==1 ||
            Object.hasOwn(after,'s3k_zone_emerald') && boolBit(after,'s3k_zone_emerald')!==1)
          throw Error('Changed emerald flag during giant ring hold at tick '+tick)
        if ((pauseHeld || afterHold>0) && !sameHold(before,after,livingStep ? gasDrain(before,after) : 0))
          throw Error('Changed giant ring reward during hold at tick '+tick)
      }
      hold = crossedZone ? 0 : afterHold
    }
    if (ticks[i].commit) hold = 0
    if (skIntField(after,'s3k_emerald_count')!==awards.size) throw Error('Wrong emerald count')
    if (before.mode==='play' && skIntField(before,'s3k_zone_index')===14 &&
        (!doomsday || mask!==127 || boolBit(before,'s3k_ddz_active')!==1 || boolBit(before,'s3k_ddz_entry')!==0))
      throw Error('Unearned Doomsday')
    // s3k_zone_reset clears the taken placements on zone entry while the emerald mask carries over
    if (crossedZone) {
      zoneRings = 0
      lastSpecial = ''
      continue
    }
    if (after.mode==='play' && skIntField(after,'s3k_zone_index')===14 &&
        (!doomsday || mask!==127 || boolBit(after,'s3k_ddz_active')!==1 || boolBit(after,'s3k_ddz_entry')!==0))
      throw Error('Unearned Doomsday')
    if (after.mode==='play' && skIntField(after,'s3k_zone_index')===13) {
      if (skIntField(after,'s3k_gravity')===-1) inverted = true
      if (inverted && skIntField(after,'s3k_gravity')===1) normal = true
    }
  }
  const ending = ticks[end].after
  if ((mask===127)!==complete || boolBit(ending,'s3k_ending_complete')!==Number(complete) ||
      skIntField(ending,'s3k_ending_character')!==mode || map(ending)!==path.at(-1) ||
      mode!==3 && !normal || ending.s3k_code!=='')
    throw Error('Wrong ending or gravity for '+outcome.id)
  requireReturn(ticks,end,evidence.samples)
  return {mode,complete,path,awards:[...awards]}
}
