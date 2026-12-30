// tools/gate/sk-controls.ts
// drive chord edges from recorded vm steps while keeping the setup and jump on the simulation tape

import {existsSync, readFileSync, realpathSync} from 'node:fs'
import {join} from 'node:path'
import {normalizeTape} from '../replay/tape.mjs'
import {SK_FIRST, SK_RATES, skIntField, skWaitWrites, type SkEvidence, type SkSample, type SkState, type SkTick} from '../replay/sk-replay.ts'
import type {TapeInput} from '../replay/web-parity-browser.ts'
import {digest} from '../verify/batch.ts'
import {boolBit, finiteField} from './sk-routes.ts'

type Tape = Parameters<typeof normalizeTape>[0]
type SetupEvents = TapeInput['events']
type Pair = {first:number,second:number,release:number,button:number}
type Button = {raw:number,fresh:number,wait:number,spent:number,held:number,prev:number}
type Tap = {jump:number,boost:number,down:number,downHeld:number,chord:number}
type Paired = {boot:SkSample,frames:Array<{sample:SkSample,ticks:Array<{tick:SkTick,resets:SkSample[]}>}>}
// what engine/session/input.py + physics jump/coyote buffers keep between samples
type Input = {
  jump:Button,boost:Button,down:number,downHeld:number,downPrev:number,stomp:number,ready:number,waiting:number,
  chord:number,taps:Tap[],jumpBuffer:number,coyote:number,knuxArmed:number,tailsIntro:number,spinCharge:number,
}
type SuperRoute = {
  orders:string[]
  buttons:number[]
  act:number
  characters:number[]
  starts:number[]
  blocked:boolean
}
type SetupInfo = {
  setupChar:number|undefined
  charSetTick:number
  arrowsAt:(tick:number)=>number
  heldAt:(tick:number)=>number
  enterAt:(tick:number)=>number
  spaceAt:(tick:number)=>number
}
const SUPER_ROUTES:Record<string,SuperRoute> = {
  'mushroom-hill/super-duo':{orders:['zx'],buttons:[1],act:2,characters:[0],starts:[132,133],blocked:false},
  'mushroom-hill/super-sonic':{orders:['xz'],buttons:[2],act:2,characters:[1],starts:[132,133],blocked:false},
  'mushroom-hill/super-tails':{orders:['zx'],buttons:[1],act:2,characters:[2],starts:[132,133],blocked:false},
  'mushroom-hill/super-knuckles':{orders:['xz'],buttons:[2],act:2,characters:[3],starts:[132,133],blocked:false},
  'mushroom-hill/super-blocked':{orders:['xz','xz'],buttons:[2,2],act:1,characters:[0,1],starts:[30,31,192,193],blocked:true},
}
const BUTTONS = [['jump','edge_z'],['boost','edge_x']] as const
const EDGES = ['edge_z','edge_x','edge_down']
const KEY_BITS:Record<string,number> = {z:1,x:2,down:4,arrowdown:4}
const PAD_FIELDS = [
  's3k_pad_left','s3k_pad_right','s3k_pad_up','s3k_pad_down','s3k_pad_jump','s3k_pad_boost',
  's3k_pad_a','s3k_pad_b','s3k_pad_start','s3k_pad_select',
]
// mushroom hill's _unlocked fields beside mode. it never opts into levelStarted, even in combined builds
const LOCKS = ['s3k_dead','s3k_over','s3k_transition_lock','s3k_ring_hold','hurt_active','s3k_time_over','s3k_ctrl_locked']
// extra holds and states super_forms.py eligible() excludes beyond _unlocked()
const INELIGIBLE = ['s3k_transition_state','obj_boss_controlled','s3k_assist','s3k_player_hold',
  'obj_controlled','s3k_super_active','obj_boss_defeated','move_lock','s3k_char_state','obj_standing']
const FREE_HOLDS = ['obj_controlled','obj_boss_controlled','s3k_ring_hold','s3k_player_hold','s3k_transition_lock']
const MOVE_POSES = ['homing','stomp','glide','fly','swim']
const CONTINUOUS = ['edge_z','edge_x','edge_down','s3k_char_state','s3k_assist','s3k_jumping','s3k_super_active',
  's3k_ctrl_locked']
// gate fields that cannot change between ticks except through an explicit setup set event
const GATE_CONTINUOUS_INT = [
  's3k_char','s3k_sidekick','s3k_transition_lock','s3k_transition_state','s3k_ring_hold','hurt_active',
  's3k_time_over','s3k_player_hold','obj_controlled','obj_boss_defeated','move_lock','obj_standing',
  'obj_invincibility_ticks','obj_shield','obj_boss_started','obj_checkpoint_number','grounded','rings',
  's3k_emeralds','mhz_opening_arm','hfr_allow_boost','in_water','obj_tunnel','mhz_tails_alone_glide',
  'mhz_intro_carry','opt_keys','pause_row','menu_z_prev','menu_space_prev','enter_prev',
]
const GATE_CONTINUOUS_FLOAT = ['vy','ground_speed']
const FORBIDDEN_SETUP_EXACT = new Set([
  'mode','pending_load','s3k_act','s3k_zone_act','s3k_zone_carry','s3k_map_pending',
  's3k_dead','s3k_over','s3k_time_over','obj_boss_controlled','obj_controlled',
  's3k_ctrl_locked','s3k_player_hold','s3k_ring_hold','s3k_transition_lock','s3k_transition_state',
  's3k_super_active','s3k_super_chord','s3k_super_ticks','s3k_pair_ready','s3k_pair_queued',
  's3k_input_cancel','s3k_char','s3k_char_state','s3k_assist','s3k_jumping','opt_keys','opt_pad',
  'confirm_edge','pause_row','enter_prev','mhz_intro_carry','mhz_opening_arm',
])
const FORBIDDEN_SETUP_PREFIX = /^(edge_|menu_|s3k_(key|sample|held|pad|jump|boost|down|ctrl)_)/
// mode pairs engine/game.py can step between without calling s3k_input_reset
const NON_RESET_MODES = new Set([
  'title>acts','acts>title','title>options','options>title','title>controls','controls>title',
  'title>code','code>title','title>code_character','code_character>title','code_character>code',
  'pause>options','options>pause','play>clear',
])
// engine fields written exclusively as 0/1 or boolean flags
const FLAG_BITS = new Set([
  'menu_z_prev','menu_space_prev','enter_prev',
  's3k_jumping','s3k_super_active','s3k_super_chord','s3k_pair_ready','s3k_down_raw',
  's3k_jump_raw','s3k_jump_fresh','s3k_jump_wait','s3k_jump_spent',
  's3k_boost_raw','s3k_boost_fresh','s3k_boost_wait','s3k_boost_spent',
  's3k_sample_jump','s3k_sample_boost','s3k_sample_down','s3k_sample_up','s3k_sample_left','s3k_sample_right',
  's3k_held_jump','s3k_held_boost','s3k_held_down','s3k_held_up','s3k_held_left','s3k_held_right',
  ...PAD_FIELDS,
  'edge_z','edge_x','edge_down','grounded','hurt_active','s3k_time_over','s3k_ctrl_locked','s3k_player_hold',
  'obj_boss_controlled','obj_controlled','obj_boss_started','obj_boss_defeated',
  'in_water','mhz_opening_arm','mhz_tails_alone_glide','mhz_intro_carry','hfr_allow_boost','pending_load',
])
const DEAD_STATES = [-1,0,1,2]
const OVER_STATES = [0,1,2]
const ASSIST_STATES = [0,1,2]
const LOCK_STATES = [0,1,2]
const validCharState = (char:number, state:number) => state>=0 && state<=(char===0 ? 0 : char===1 ? 1 : 5)

function routeSpec(id:string|undefined):SuperRoute {
  if (typeof id!=='string' || !Object.hasOwn(SUPER_ROUTES,id)) throw Error('Unsupported super control route '+String(id))
  return SUPER_ROUTES[id]
}

export function controlPaths(ids:string[], dir:string) {
  return ids.filter(id=>Object.hasOwn(SUPER_ROUTES,id)).flatMap(id=>
    SK_RATES.map(rate=>({id,rate,path:join(dir,id.split('/')[1]+'-'+rate+'.json')})))
}

export function chordPairs(id:string, tape:Tape) {
  const {events,localStorage,expect} = normalizeTape(tape)
  // jump drops the rider and confirms resume, so it must arrive second in both blocked samples
  const order = Object.hasOwn(SUPER_ROUTES,id) ? SUPER_ROUTES[id].orders : undefined
  const keys = tape.inputs.filter(row=>'key' in row).sort((a,b)=>a.from-b.from)
  if (!order || localStorage!==undefined || Object.keys(expect).length || !Object.keys(events).length ||
      keys.length!==tape.inputs.length || keys.length!==order.length*2) throw Error('Expected only chord keys for '+id)
  return order.map((buttons,i)=>{
    const first = keys[i*2], second = keys[i*2+1]
    if (first.key+second.key!==buttons || first.from+1!==second.from || first.to!==second.to ||
        i && keys[i*2-1].to>=first.from) throw Error('Expected adjacent chord samples for '+id)
    return {first:first.from,second:second.from,release:first.to,button:first.key==='z'?1:2}
  })
}

export function readControls(source:ReturnType<typeof controlPaths>[number]) {
  if (!existsSync(source.path)) throw Error('Missing physical input '+source.id+' at '+source.rate+' Hz: '+source.path)
  if (realpathSync(source.path)!==source.path) throw Error('Noncanonical physical input')
  const bytes = readFileSync(source.path)
  let parsed:Tape
  try { parsed = JSON.parse(bytes.toString('utf8')) } catch (error) {
    throw Error('Invalid JSON in physical input '+source.id+' at '+source.rate+' Hz: '+(error instanceof Error ? error.message : String(error)))
  }
  try {
    return {...source,sha256:digest(bytes),pairs:chordPairs(source.id,parsed)}
  } catch (error) {
    throw Error('Invalid physical input '+source.id+' at '+source.rate+' Hz: '+(error instanceof Error ? error.message : String(error)))
  }
}

// the stepper adds both streams. remove the exact chord events so a tick event cannot supply a missing sample
export function splitControls(id:string,tape:Tape) {
  const spec = Object.hasOwn(SUPER_ROUTES,id) ? SUPER_ROUTES[id] : undefined
  if (!spec) throw Error('Unexpected chord layout in '+id)
  const {starts} = spec
  const chord = tape.inputs.filter(row=>'key' in row && starts.includes(row.from) && ['z','x'].includes(row.key))
  const inputs = tape.inputs.filter(row=>!chord.includes(row))
  if (chord.length!==starts.length || inputs.some(row=>'pad' in row ||
      'key' in row && ['z','x'].includes(row.key.toLowerCase()) && row.to>=starts[0]))
    throw Error('Unexpected chord layout in '+id)
  const pairs = chordPairs(id,{schemaVersion:1,ticks:tape.ticks,inputs:chord})
  return {setup:{...tape,inputs},pairs}
}

export function setupTape(id:string,tape:Tape) {
  return splitControls(id,tape).setup
}

function readBit(state:SkState, name:string) {
  const bit = boolBit(state,name)
  if (Number.isNaN(bit)) throw Error('Invalid recorded flag '+name)
  return bit
}

function read(state:SkState, name:string) {
  if (FLAG_BITS.has(name)) return readBit(state,name)
  const value = skIntField(state,name)
  if (Number.isNaN(value)) throw Error('Missing recorded '+name)
  return value
}

function readFloat(state:SkState, name:string) {
  const value = finiteField(state,name)
  if (Number.isNaN(value)) throw Error('Missing recorded '+name)
  return value
}

function match(state:SkState, wanted:Record<string,number>, place:string) {
  for (const [name,value] of Object.entries(wanted)) {
    if (read(state,name)!==value) throw Error('Unexpected '+name+' '+place)
  }
}

const unlocked = (state:SkState) => state.mode==='play' && LOCKS.every(name=>read(state,name)===0)
const free = (state:SkState) => FREE_HOLDS.every(name=>read(state,name)===0)

// engine/player/super_forms.py eligible() for mushroom hill (controlLock, playerHold, dry, non-inverted)
function eligible(state:SkState) {
  if (!unlocked(state) || !INELIGIBLE.every(name=>read(state,name)===0)) return false
  if (read(state,'grounded')!==0 || read(state,'s3k_jumping')!==1 || readFloat(state,'vy')>4 ||
      read(state,'s3k_emeralds')!==127 || read(state,'rings')<50) return false
  const char = read(state,'s3k_char'), mode = read(state,'s3k_character')
  if (char===0) {
    if ((mode!==0 && mode!==1) || read(state,'obj_invincibility_ticks')!==0 ||
        [5,6,7].includes(read(state,'obj_shield'))) return false
  } else if (char===1 ? mode!==2 : char===2 ? mode!==3 : true) return false
  if (Object.hasOwn(state,'in_water') && read(state,'in_water')!==0 && readFloat(state,'vy')>2) return false
  if (Object.hasOwn(state,'obj_player_pose') && state.obj_player_pose!=='') return false
  if (Object.hasOwn(state,'obj_tunnel') && read(state,'obj_tunnel')!==0) return false
  if (Object.hasOwn(state,'mhz_tails_alone_glide') && read(state,'mhz_tails_alone_glide')!==0) return false
  if (Object.hasOwn(state,'mhz_intro_carry') && read(state,'mhz_intro_carry')!==0) return false
  return true
}

// every recorded variable the model predicts
function saved(input:Input) {
  const {taps} = input
  const wanted:Record<string,number> = {s3k_pair_ready:input.ready,s3k_super_chord:input.chord,s3k_down_raw:input.down,
    s3k_pair_queued:taps.filter(tap=>tap.chord).length,s3k_down_queued:taps.filter(tap=>tap.down).length}
  for (const [name] of BUTTONS) {
    const {raw,fresh,wait,spent} = input[name], prefix = 's3k_'+name+'_'
    Object.assign(wanted,{[prefix+'raw']:raw,[prefix+'fresh']:fresh,[prefix+'wait']:wait,[prefix+'spent']:spent,
      [prefix+'queued']:taps.filter(tap=>tap[name] && !tap.chord).length})
  }
  return wanted
}

function expire(input:Input) {
  input.taps = []
  input.chord = input.waiting = input.jump.wait = input.boost.wait = 0
}

// only sonic boosts here, and display-rate builds can turn it off
const boosts = (state:SkState) => read(state,'s3k_char')===0 &&
  (!Object.hasOwn(state,'hfr_allow_boost') || read(state,'hfr_allow_boost')===1)

// engine/game.py callers of s3k_input_reset inside clock_tick, paired with the mode live when it runs
function expectedResets({before,after}:SkTick):string[][] {
  const from = String(before.mode), to = String(after.mode)
  if (from==='play' && to==='pause') {
    return read(before,'s3k_dead')===0 && read(before,'s3k_over')===0 &&
      read(after,'s3k_dead')===0 && read(after,'s3k_over')===0 && readBit(after,'pending_load')===0 ? [['pause']] : []
  }
  if (from==='pause' && to==='play') {
    if (read(before,'s3k_dead')!==0 || read(before,'s3k_over')!==0) return []
    const over = read(after,'s3k_over'), pending = readBit(after,'pending_load')
    const hasLives = Object.hasOwn(before,'lives') && Object.hasOwn(after,'lives')
    if (over!==0) {
      if (over!==1 || read(after,'s3k_dead')!==2 || pending!==0 ||
          hasLives && (read(before,'lives')>1 || read(after,'lives')!==0)) return []
      return [['pause']]
    }
    if (pending===1) {
      if (read(after,'s3k_dead')!==0 ||
          hasLives && (read(before,'lives')<2 || read(after,'lives')!==read(before,'lives')-1)) return []
      return [['pause','pause']]
    }
    if (read(after,'s3k_dead')!==0 || hasLives && read(after,'lives')!==read(before,'lives')) return []
    return [['play']]
  }
  if (['title','acts','clear'].includes(from) && to==='play') return [[from]]
  if (['pause','clear','play','ending'].includes(from) && to==='title') return [[from]]
  if (from==='play' && to==='ending') return [['play']]
  if (from==='play' && to==='play' && read(before,'s3k_dead')!==0 && read(after,'s3k_dead')===0) return [['play']]
  if (from==='options' && to==='options' && Object.hasOwn(before,'opt_keys') &&
      read(before,'opt_keys')!==read(after,'opt_keys')) return [['options']]
  if (from!==to && !NON_RESET_MODES.has(from+'>'+to)) return []
  return [[]]
}

// pair the boot reset, frame samples and in-tick resets without letting dual-slot frames steal each other's resets
function pairSamples({frames:recordedFrames,samples,ticks}:SkEvidence):Paired {
  const boot = samples[0]
  if (!ticks.length || !boot || boot.kind!=='reset' || boot.sample!==1 || boot.frame!==0 ||
      !Number.isSafeInteger(boot.step) || boot.step<1 || boot.step>ticks[0].step ||
      boot.physical.mode!==ticks[0].before.mode || read(boot.physical,'s3k_zone_index')!==SK_FIRST ||
      read(boot.physical,'s3k_act')!==read(ticks[0].before,'s3k_act'))
    throw Error('Missing or unexpected boot input reset')
  const frames:Paired['frames'] = []
  let next = 0
  for (let i=1;i<samples.length;i++) {
    const row = samples[i]
    if (row.kind!=='frame') throw Error('Unexpected input reset at step '+row.step)
    const prevFrame = frames.at(-1)?.sample
    if (row.sample!==i+1 || row.frame!==frames.length+1 || !Number.isSafeInteger(row.step) ||
        row.step<boot.step || (prevFrame && row.step<=prevFrame.step))
      throw Error('Invalid frame sample order at step '+row.step)
    const target = ticks[next]?.before ?? ticks.at(-1)!.after
    const priorAfter = next>0 ? ticks[next-1].after : undefined
    if (row.physical.mode!==target.mode || (priorAfter && row.physical.mode!==priorAfter.mode))
      throw Error('Unexpected sample mode at step '+row.step)
    if (read(row.physical,'s3k_zone_index')!==SK_FIRST || read(row.physical,'s3k_act')!==read(target,'s3k_act') ||
        (priorAfter && read(row.physical,'s3k_act')!==read(priorAfter,'s3k_act')))
      throw Error('Unexpected sample stage at step '+row.step)
    const group:Paired['frames'][number]['ticks'] = []
    for (;ticks[next]?.sample===row.sample;next++) {
      const tick = ticks[next]
      if (tick.frame!==row.frame || !Number.isSafeInteger(tick.step) || tick.step<row.step ||
          tick.slot!==group.length+1 || (next>0 && tick.before.mode!==ticks[next-1].after.mode))
        throw Error('Invalid simulation slot at tick '+tick.tick)
      const options = expectedResets(tick)
      const matched = options.find(modes=>modes.every((mode,k)=>{
        const entry = samples[i+1+k]
        return entry?.kind==='reset' && entry.sample===i+2+k && entry.frame===tick.frame &&
          entry.step===tick.step && entry.physical.mode===mode &&
          read(entry.physical,'s3k_zone_index')===SK_FIRST &&
          read(entry.physical,'s3k_act')===read(tick.after,'s3k_act')
      }))
      if (!matched) throw Error('Missing or unexpected input reset at tick '+tick.tick)
      group.push({tick,resets:matched.map(()=>samples[++i])})
    }
    frames.push({sample:row,ticks:group})
  }
  if (next!==ticks.length) throw Error('Missing input sample for tick '+ticks[next].tick)
  if (recordedFrames.length) {
    if (recordedFrames.length!==frames.length) throw Error('Frame table disagrees with input samples')
    for (let k=0;k<frames.length;k++) {
      const entry = recordedFrames[k], {sample:row,ticks:group} = frames[k]
      const expectedSlots = entry.cappedAt ?? entry.due
      if (entry.frame!==row.frame || entry.step!==row.step || entry.zone!==SK_FIRST ||
          !Number.isSafeInteger(entry.due) || entry.due<0 || group.length>entry.due ||
          group.length!==expectedSlots)
        throw Error('Frame table disagrees with slot count at frame '+row.frame)
    }
  }
  return {boot,frames}
}

// s3k_input_reset: a button held through it is neither fresh nor pressed again. its poll ignores the control lock
function reset(input:Input, physical:SkState, state:SkState, recordHeld = false) {
  const live = unlocked({...state,mode:physical.mode})
  expire(input)
  input.ready = 0
  input.down = input.downHeld = input.downPrev = readBit(physical,'s3k_sample_down')
  for (const [name] of BUTTONS) {
    const button = input[name], raw = readBit(physical,'s3k_sample_'+name)
    Object.assign(button,{raw,fresh:0,spent:button.spent && raw})
    button.held = live && button.spent ? 0 : raw
    button.prev = recordHeld ? button.held : raw
  }
  if (!boosts(state)) input.boost.held = 0
}

// s3k_input_sample. compute eligibility from recorded fields; eight waiting taps need a stalled clock these rates never hit
function sample(input:Input, {physical}:SkSample, state:SkState) {
  const {jump,boost} = input, held = read(physical,'s3k_sample_down'), down = held && !input.down ? 1 : 0
  input.down = held
  for (const [name] of BUTTONS) {
    const button = input[name], raw = read(physical,'s3k_sample_'+name)
    button.fresh = raw && !button.raw ? 1 : 0
    button.raw = raw
    if (!raw) button.spent = 0
  }
  if (!unlocked(state)) return expire(input)
  const [z,x] = [jump,boost].map(({raw,fresh,wait})=>raw && (fresh || wait))
  input.ready = Number((z || x || input.taps.some(tap=>tap.chord)) && eligible(state))
  if (input.ready && z && x) {
    const last = input.waiting ? input.taps.pop()! : {jump:0,boost:0,down:0,downHeld:held,chord:0}
    input.taps.push({...last,down:last.down || down,chord:1})
    for (const button of [jump,boost]) Object.assign(button,{wait:0,spent:1})
    input.waiting = 0
    return
  }
  const tap = {jump:jump.fresh,boost:boosts(state) ? boost.fresh : 0,down,downHeld:held,chord:0}
  if (tap.jump || tap.boost || down) input.taps.push(tap)
  input.waiting = Number(Boolean(input.ready && (tap.jump || tap.boost)))
  for (const button of [jump,boost]) button.wait = Number(Boolean(input.ready && button.fresh && !button.spent))
}

// s3k_input_poll, then the control lock's own poll
function deliver(input:Input, state:SkState) {
  const {jump,boost,taps} = input, live = unlocked(state)
  for (const [name] of BUTTONS) {
    const button = input[name]
    button.held = live && (button.spent || taps.some(tap=>tap[name] && !tap.chord)) ? 0 : button.raw
  }
  input.stomp = 0
  let downHeld = input.down, downAlt:number|undefined
  if (!live) expire(input)
  else {
    if (taps.some(tap=>tap.down)) downHeld = 0
    input.chord = 0
    const tap = taps.length>(input.waiting ? 1 : 0) ? taps.shift()! : undefined
    if (tap?.chord) {
      input.chord = input.ready
      jump.held = boost.held = 0
    } else if (tap) {
      if (tap.jump) { Object.assign(jump,{held:1,prev:0}); downHeld = tap.downHeld }
      if (tap.boost) {
        Object.assign(boost,{held:1,prev:0})
        // a non-jump boost tap only restores directions when _boost_steers is live
        if (!tap.jump && !tap.down && tap.downHeld!==downHeld) downAlt = tap.downHeld
      }
    }
    if (tap?.down) { input.stomp = 1; downHeld = 1 }
  }
  if (!boosts(state)) boost.held = 0
  input.downHeld = downHeld
  return downAlt
}

const heldKeys = (input:Input, released:boolean) =>
  Object.fromEntries(BUTTONS.map(([name])=>['s3k_held_'+name,released ? 0 : input[name].held]))

// physics_sample_input's edges come from held keys no earlier tick saved. only specific routines clear specific edges
function checkEdges(input:Input, {before,after,tick}:SkTick, locked:boolean) {
  const played = before.mode==='play' && after.mode==='play' && read(before,'s3k_dead')===0
  const transformed = readBit(before,'s3k_super_active')===0 && readBit(after,'s3k_super_active')===1
  const scriptLocked = readBit(before,'s3k_ctrl_locked')===0 && readBit(after,'s3k_ctrl_locked')===1
  const act = read(before,'s3k_act')
  // act 1/2 story locks and act 2 end boss escape all clear edges alongside held action/vertical buttons
  const storyLock = (!Object.hasOwn(before,'obj_boss_started') || readBit(before,'obj_boss_started')===0) &&
    read(before,'s3k_char')!==2 &&
    (act===1 ? read(before,'obj_checkpoint_number')===0 : act===2 && read(before,'obj_checkpoint_number')<7) &&
    (!Object.hasOwn(after,'s3k_held_left') || readBit(after,'s3k_held_left')===0) &&
    (!Object.hasOwn(after,'s3k_held_right') || readBit(after,'s3k_held_right')===0)
  const bossEscapeLock = act===2 && Object.hasOwn(before,'obj_boss_started') &&
    readBit(before,'obj_boss_started')===1 && readBit(before,'grounded')===1
  const scriptCleared = played && scriptLocked && (storyLock || bossEscapeLock) &&
    ['jump','boost','down'].every(name=>readBit(after,'s3k_held_'+name)===0) &&
    (!Object.hasOwn(after,'s3k_held_up') || readBit(after,'s3k_held_up')===0) &&
    EDGES.every(name=>readBit(after,name)===0)
  const tailsArmed = played && readBit(before,'mhz_opening_arm')===1 && readBit(after,'mhz_opening_arm')===0 &&
    act===1 && read(before,'s3k_character')===2 && read(before,'obj_checkpoint_number')===0
  const tailsGlide = played && (input.tailsIntro===1 || tailsArmed), tailsFall = played && input.tailsIntro===2
  const grabbed = readBit(before,'obj_controlled')===0 && readBit(after,'obj_controlled')===1 &&
    readBit(after,'obj_boss_controlled')===0 && read(after,'s3k_ring_hold')===0 &&
    read(after,'s3k_transition_lock')===0 && readBit(after,'s3k_player_hold')===0
  const calledTails = read(before,'s3k_assist')===0 && read(after,'s3k_assist')!==0
  const fresh:Record<string,number> = {
    edge_down:locked ? 0 : (unlocked(before) ? input.stomp : Number(input.down===1 && input.downPrev===0)),
  }
  for (const [name,edge] of BUTTONS) fresh[edge] = Number(!locked && input[name].held===1 && input[name].prev===0)
  for (const edge of EDGES) {
    const seen = readBit(after,edge)
    if (!played) {
      if (seen!==readBit(before,edge)) throw Error('Unexpected '+edge+' at tick '+tick)
      continue
    }
    if (transformed || tailsGlide) {
      if (seen!==0) throw Error('Unexpected '+edge+' at tick '+tick)
      continue
    }
    const mayClear = scriptCleared || (edge==='edge_z' && (grabbed || calledTails || tailsFall))
    if (seen!==fresh[edge] && !(mayClear && seen===0)) throw Error('Unexpected '+edge+' at tick '+tick)
  }
  if (!played) return {played,fresh,transformed,scriptCleared,tailsArmed,tailsGlide,tailsFall}
  for (const [name] of BUTTONS) input[name].prev = input[name].held
  input.downPrev = locked ? input.down : input.downHeld
  return {played,fresh,transformed,scriptCleared,tailsArmed,tailsGlide,tailsFall}
}

// update post-tick jump/coyote buffers, spindash charge, knuckles' armed jump and act 1 tails opening state
function advanceBuffers(
  input:Input,
  {before,after}:SkTick,
  {transformed,tailsArmed}:ReturnType<typeof checkEdges>,
  downAtRest:boolean,
) {
  const char = read(before,'s3k_char'), isFree = free(before)
  const stateBefore = read(before,'s3k_char_state'), stateAfter = read(after,'s3k_char_state')
  const jumpBefore = readBit(before,'s3k_jumping'), jumpAfter = readBit(after,'s3k_jumping')
  const deadOrHurt = readBit(after,'hurt_active')!==0 || read(after,'s3k_dead')!==0
  const groundInput = isFree && readBit(before,'grounded')===1 && readBit(before,'hurt_active')===0 &&
    !transformed && stateBefore===0
  const downHeld = readBit(before,'s3k_held_down'), speed = Math.abs(readFloat(before,'ground_speed'))
  const spinRelease = input.spinCharge===1 && downHeld===0
  // physics_ground_input calls physics_jump (consuming both buffers) whenever jump_buffer > 0 without down-at-rest or spin release
  const groundJumped = groundInput && input.jumpBuffer>0 && !spinRelease && (downHeld===0 || speed>=2)
  const groundConsumedBuffer = groundInput && ((downAtRest && readBit(after,'edge_z')===1) ||
    (input.jumpBuffer>0 && (downHeld===0 || speed>=2)))
  const airFree = isFree && readBit(before,'grounded')===0 && readBit(before,'hurt_active')===0 && !transformed
  const airInterrupt = char===0 && (readBit(after,'edge_down')===1 || readBit(after,'edge_x')===1 ||
    (readBit(after,'edge_z')===1 && Object.hasOwn(before,'s3k_held_up') && readBit(before,'s3k_held_up')===1 &&
      [5,6,7].includes(read(before,'obj_shield'))))
  const coyoteJumped = airFree && stateBefore===0 && input.jumpBuffer>0 && input.coyote>0 && !airInterrupt
  const jumped = (jumpBefore===0 && jumpAfter===1) || groundJumped || coyoteJumped
  if (isFree && readBit(before,'grounded')===1 && readBit(before,'hurt_active')===0 && !transformed &&
      !(char===2 && stateBefore===3) && !jumped && jumpAfter===0 && free(after) && !deadOrHurt) input.coyote = 6
  if (!free(after) || deadOrHurt || jumped || stateAfter===2 || transformed) input.coyote = 0
  if (!free(after) || deadOrHurt || transformed || jumped || groundConsumedBuffer ||
      (stateBefore===0 && stateAfter!==0) || (char===1 && stateBefore===1 && readBit(after,'edge_z')===1) ||
      String(after.player_pose)==='homing' || stateAfter===2) input.jumpBuffer = 0
  if (!free(after) || deadOrHurt || transformed || readBit(after,'grounded')===0 || downHeld===0) input.spinCharge = 0
  else if (groundInput && downAtRest && readBit(after,'edge_z')===1) input.spinCharge = 1
  if (char!==2 || readBit(after,'grounded')===1 || deadOrHurt || !free(after) || stateAfter!==0) input.knuxArmed = 0
  else if (jumpAfter===1) input.knuxArmed = 1
  if (tailsArmed) input.tailsIntro = 1
  else if (input.tailsIntro===1 && readBit(before,'grounded')===1) input.tailsIntro = readBit(after,'grounded')===1 ? 0 : 2
  else if (input.tailsIntro===2 && readBit(after,'grounded')===1) input.tailsIntro = 0
  if (deadOrHurt) input.tailsIntro = 0
}

// enforce per-move button/state preconditions and the six-tick jump and coyote buffers from physics.py, tails.py & knuckles.py
function checkActions(input:Input, row:SkTick, edges:ReturnType<typeof checkEdges>, resets:SkSample[]) {
  const {before,after,tick} = row, place = 'at tick '+tick
  const {played,fresh,transformed,scriptCleared,tailsArmed,tailsGlide,tailsFall} = edges
  const char = read(before,'s3k_char'), charAfter = read(after,'s3k_char'), isFree = free(before)
  const poseBefore = String(before.player_pose), poseAfter = String(after.player_pose)
  const stateBefore = read(before,'s3k_char_state'), stateAfter = read(after,'s3k_char_state')
  const assistBefore = read(before,'s3k_assist'), assistAfter = read(after,'s3k_assist')
  const jumpBefore = readBit(before,'s3k_jumping'), jumpAfter = readBit(after,'s3k_jumping')
  if (![0,1,2].includes(char) || ![0,1,2].includes(charAfter) ||
      ![0,1,2,3].includes(read(before,'s3k_character')) || ![0,1,2,3].includes(read(after,'s3k_character')) ||
      !validCharState(char,stateBefore) || !validCharState(charAfter,stateAfter) ||
      !ASSIST_STATES.includes(assistBefore) || !ASSIST_STATES.includes(assistAfter) ||
      !LOCK_STATES.includes(read(before,'s3k_transition_lock')) ||
      !LOCK_STATES.includes(read(after,'s3k_transition_lock')))
    throw Error('Invalid recorded move state '+place)
  for (const state of [before,after]) {
    for (const name of ['grounded','hurt_active','s3k_time_over','s3k_player_hold','obj_controlled','obj_boss_defeated'])
      readBit(state,name)
  }
  const shouldTransform = played && readBit(before,'s3k_super_chord')===1 && eligible(before)
  if (readBit(before,'s3k_super_active')===0 && readBit(after,'s3k_super_active')!==Number(shouldTransform))
    throw Error('Unexpected transformation '+place)
  if (poseAfter==='fly' || poseAfter==='swim') throw Error('Unexpected player_pose '+place)
  if (!played) {
    if ((stateBefore===0 && stateAfter!==0) || (assistBefore===0 && assistAfter!==0) ||
        (jumpBefore===0 && jumpAfter!==0) || (MOVE_POSES.includes(poseAfter) && poseAfter!==poseBefore))
      throw Error('Move outside play '+place)
    const isPause = before.mode==='play' && after.mode==='pause'
    const isResume = before.mode==='pause' && after.mode==='play' && resets.length===1 && resets[0].physical.mode==='play'
    if ((resets.length && !isPause && !isResume) || read(after,'s3k_dead')!==0)
      input.jumpBuffer = input.coyote = input.knuxArmed = input.tailsIntro = input.spinCharge = 0
    return
  }
  if (!isFree || transformed) input.jumpBuffer = input.coyote = 0
  else {
    if (input.jumpBuffer>0) input.jumpBuffer--
    if (input.coyote>0) input.coyote--
    if (fresh.edge_z===1 && !tailsGlide && !tailsFall && !(scriptCleared && readBit(after,'edge_z')===0))
      input.jumpBuffer = 6
  }
  const airFree = isFree && readBit(before,'grounded')===0 && readBit(before,'hurt_active')===0 && !transformed
  if (poseBefore!=='stomp' && poseAfter==='stomp' && !(char===0 && airFree && readBit(after,'edge_down')===1))
    throw Error('Stomp without a Down press '+place)
  if (poseBefore!=='homing' && poseAfter==='homing' &&
      !(char===0 && airFree && readBit(after,'edge_z')===1 && readBit(after,'edge_down')===0))
    throw Error('Homing without a Jump press '+place)
  if (poseAfter==='glide' && !(char===2 && stateAfter===1)) throw Error('Unexpected glide pose '+place)
  if (char===0 && stateAfter!==0) throw Error('Unexpected s3k_char_state '+place)
  if (char===1 && stateBefore===0 && stateAfter!==0 &&
      !(stateAfter===1 && (tailsArmed || airFree && jumpBefore===1 && readFloat(before,'vy')<=4 && readBit(after,'edge_z')===1)))
    throw Error('Flight without an eligible Jump press '+place)
  // a glide started near a floor or wall can enter slide (3), climb (4) or fall (2) during the same tick's substeps
  const knuxStarted = stateAfter===1 || stateAfter===2 || stateAfter===4 || (stateAfter===3 && readBit(after,'grounded')===1)
  if (char===2 && stateBefore===0 && stateAfter!==0 &&
      !(knuxStarted && airFree && (jumpBefore===1 || input.knuxArmed===1) && readFloat(before,'vy')<=4 && readBit(after,'edge_z')===1))
    throw Error('Glide without an eligible Jump press '+place)
  if (assistBefore===0 && assistAfter!==0 &&
      !(char===0 && read(before,'s3k_sidekick')===1 && airFree && readBit(before,'s3k_held_up')===1 && fresh.edge_z===1))
    throw Error('Assist without an Up+Jump press '+place)
  const downAtRest = readBit(before,'s3k_held_down')===1 && Math.abs(readFloat(before,'ground_speed'))<1
  if (jumpBefore===0 && jumpAfter===1) {
    const hurtFree = readBit(before,'hurt_active')===0 && !transformed
    const flatGround = !Object.hasOwn(before,'surface_angle') || readFloat(before,'surface_angle')===0
    // down at rest turns a fresh z press into spin charge, or suppresses a buffered jump on flat ground without boost
    const downBlocksJump = downAtRest && (readBit(after,'edge_z')===1 ||
      (readBit(before,'s3k_held_boost')===0 && flatGround))
    const groundJump = isFree && readBit(before,'grounded')===1 && hurtFree && input.jumpBuffer>0 &&
      !downBlocksJump && !(char===2 && stateBefore===3)
    const coyoteJump = airFree && stateBefore===0 && input.jumpBuffer>0 && input.coyote>0
    const wallJump = isFree && char===2 && stateBefore===4 && hurtFree && readBit(after,'edge_z')===1
    const carryJump = !isFree && hurtFree && readBit(after,'edge_z')===1 &&
      (readBit(before,'obj_controlled')!==0 || readBit(before,'obj_boss_controlled')!==0 || assistBefore===2) &&
      (assistBefore!==2 || readBit(before,'s3k_held_down')===1)
    const bossScriptJump = readBit(after,'obj_boss_defeated')!==0 && readBit(before,'s3k_ctrl_locked')!==0
    if (!groundJump && !coyoteJump && !wallJump && !carryJump && !bossScriptJump)
      throw Error('Jump without a press '+place)
  }
  advanceBuffers(input,row,edges,downAtRest)
}

// verify gate-only fields carried continuously from prior.after to row.before modulo legal setup set writes
function checkGateContinuity(row:SkTick, priorTick:SkTick, events?:SetupEvents, tapeTicks?:number) {
  const writes = events ? skWaitWrites(events,priorTick.tapeTick,row.tapeTick,tapeTicks) : {}
  const prior = priorTick.after, {before,tick} = row
  for (const name of GATE_CONTINUOUS_INT) {
    if (!Object.hasOwn(prior,name) || !Object.hasOwn(before,name)) continue
    const expected = Object.hasOwn(writes,name) ? read(writes,name) : read(prior,name)
    if (read(before,name)!==expected) throw Error('Changed '+name+' before tick '+tick)
  }
  for (const name of GATE_CONTINUOUS_FLOAT) {
    if (!Object.hasOwn(prior,name) || !Object.hasOwn(before,name)) continue
    const expected = Object.hasOwn(writes,name) ? readFloat(writes,name) : readFloat(prior,name)
    if (readFloat(before,name)!==expected) throw Error('Changed '+name+' before tick '+tick)
  }
  if (Object.hasOwn(prior,'obj_player_pose') && Object.hasOwn(before,'obj_player_pose')) {
    const expected = Object.hasOwn(writes,'obj_player_pose') ? String(writes.obj_player_pose) : String(prior.obj_player_pose)
    if (String(before.obj_player_pose)!==expected) throw Error('Changed obj_player_pose before tick '+tick)
  }
}

// follow one tick from its poll to its saved keys, and require authorized presses behind every action
function checkTick(
  input:Input,
  row:SkTick,
  priorTick:SkTick|undefined,
  resets:SkSample[],
  events?:SetupEvents,
  tapeTicks?:number,
) {
  const {before,after,tick} = row, place = 'at tick '+tick
  const prior = priorTick?.after
  const locked = readBit(before,'s3k_ctrl_locked')===1
  const downAlt = deliver(input,before)
  match(before,{...saved(input),...heldKeys(input,locked)},place)
  const downBefore = readBit(before,'s3k_held_down')
  if (locked) {
    if (downBefore!==0) throw Error('Unexpected s3k_held_down '+place)
  } else if (downAlt!==undefined) {
    if (downBefore!==input.downHeld && downBefore!==downAlt) throw Error('Unexpected s3k_held_down '+place)
    input.downHeld = downBefore
  } else if (downBefore!==input.downHeld) {
    throw Error('Unexpected s3k_held_down '+place)
  }
  if (prior ? (CONTINUOUS.some(name=>read(before,name)!==read(prior,name)) ||
      String(before.player_pose)!==String(prior.player_pose))
      : (['s3k_char_state','s3k_assist','s3k_jumping','s3k_super_active','s3k_ctrl_locked'].some(name=>read(before,name)!==0) ||
      MOVE_POSES.includes(String(before.player_pose))))
    throw Error('Changed edge or move before tick '+tick)
  if (priorTick) checkGateContinuity(row,priorTick,events,tapeTicks)
  const edges = checkEdges(input,row,locked)
  if (locked && readBit(after,'s3k_ctrl_locked')===0 && !resets.length) {
    const act = read(before,'s3k_act')
    const validUnlock = act===1 && read(after,'obj_checkpoint_number')===1 ||
      act===2 && (read(after,'obj_checkpoint_number')===7 || readBit(after,'obj_boss_defeated')===1)
    if (!validUnlock) throw Error('Unexpected s3k_ctrl_locked release '+place)
  }
  let released = locked || edges.tailsGlide || edges.scriptCleared
  checkActions(input,row,edges,resets)
  input.chord = 0
  const recordHeld = after.mode==='play' && (before.mode!=='play' || read(before,'s3k_dead')!==0)
  for (const {physical,resolved} of resets) {
    reset(input,physical,after,recordHeld)
    match(resolved,{...saved(input),s3k_input_cancel:0},place)
    released = false
  }
  const bossBoardJump = released && locked && !resets.length && readBit(after,'obj_boss_defeated')===1
  const a1Crouch = released && locked && !resets.length && edges.played && read(before,'s3k_act')===1 &&
    read(before,'s3k_char')!==2 && read(before,'obj_checkpoint_number')===0
  const afterHeld:Record<string,number> = {s3k_held_boost:released ? 0 : input.boost.held}
  if (!bossBoardJump) afterHeld.s3k_held_jump = released ? 0 : input.jump.held
  else readBit(after,'s3k_held_jump')
  if (!a1Crouch) afterHeld.s3k_held_down = released ? 0 : input.downHeld
  else readBit(after,'s3k_held_down')
  match(after,{...saved(input),...afterHeld},place)
}

// replay the chord buttons through the input code, from the green flag's reset to the last tick
function checkInput(evidence:SkEvidence, paired = pairSamples(evidence), events?:SetupEvents, tapeTicks?:number) {
  const button = () => ({raw:0,fresh:0,wait:0,spent:0,held:0,prev:0})
  const input:Input = {
    jump:button(),boost:button(),down:0,downHeld:0,downPrev:0,stomp:0,ready:0,waiting:0,chord:0,taps:[],
    jumpBuffer:0,coyote:0,knuxArmed:0,tailsIntro:0,spinCharge:0,
  }
  const {ticks} = evidence
  reset(input,paired.boot.physical,ticks[0].before)
  match(paired.boot.resolved,{...saved(input),s3k_input_cancel:0},'at step '+paired.boot.step)
  let next = 0
  for (const {sample:row,ticks:group} of paired.frames) {
    sample(input,row,ticks[next]?.before ?? ticks.at(-1)!.after)
    match(row.resolved,{...saved(input),s3k_input_cancel:0},'at step '+row.step)
    for (const {tick,resets} of group) {
      checkTick(input,tick,ticks[next-1],resets,events,tapeTicks)
      next++
    }
  }
}

function checkPairs(id:string, pairs:Pair[], spec:SuperRoute) {
  if (!Array.isArray(pairs) || pairs.length!==spec.buttons.length)
    throw Error('Unexpected chord pair count for '+id)
  for (let i=0;i<pairs.length;i++) {
    const pair = pairs[i]
    if (!pair || ![pair.first,pair.second,pair.release].every(Number.isSafeInteger) ||
        pair.first<1 || pair.second!==pair.first+1 || pair.release<=pair.second ||
        pair.button!==spec.buttons[i] || (i>0 && pairs[i-1].release>=pair.first))
      throw Error('Invalid chord pair '+i+' for '+id)
  }
}

// validate setup events upfront for forbidden writes, pad events, character/stage identity and late chord keys
function inspectSetup(events:SetupEvents|undefined, spec:SuperRoute, firstChordTick:number):SetupInfo|null {
  if (!events) return null
  const ordered = Object.entries(events).map(([tick,list])=>{
    if (!/^[1-9]\d*$/.test(tick) || !Array.isArray(list)) throw Error('Invalid setup event tick '+tick)
    return [Number(tick),list] as const
  }).sort((a,b)=>a[0]-b[0])
  let setupChar:number|undefined, charSetTick = 0, mask = 0
  for (const [tick,list] of ordered) {
    for (const event of list) {
      if (!event || typeof event!=='object') continue
      if ('pad' in event) throw Error('Unexpected pad event in setup')
      if ('set' in event && event.set && typeof event.set==='object') {
        for (const [name] of Object.entries(event.set)) {
          if (FORBIDDEN_SETUP_EXACT.has(name) || FORBIDDEN_SETUP_PREFIX.test(name))
            throw Error('Forbidden setup write '+name+' at tick '+tick)
          if (name==='s3k_zone_index' && (tick!==1 || skIntField(event.set,'s3k_zone_index')!==SK_FIRST))
            throw Error('Invalid setup zone preset at tick '+tick)
          if (name==='s3k_act_request' && skIntField(event.set,'s3k_act_request')!==spec.act)
            throw Error('Invalid setup act preset at tick '+tick)
          if (name==='s3k_character') {
            const picked = skIntField(event.set,'s3k_character')
            if (!spec.characters.includes(picked) || (setupChar!==undefined && setupChar!==picked))
              throw Error('Invalid setup character preset at tick '+tick)
            setupChar = picked
            charSetTick = charSetTick || tick
          }
        }
        continue
      }
      if (typeof event.key!=='string') continue
      const lower = event.key.toLowerCase()
      const bit = KEY_BITS[lower]
      if (!bit) continue
      if (tick>=firstChordTick && (bit & 3)!==0) throw Error('Setup overlaps physical chord at tick '+tick)
      if (event.down) mask |= bit
      else mask &= ~bit
    }
    if (tick<firstChordTick) continue
    if ((mask & 3)!==0) throw Error('Setup overlaps physical chord at tick '+tick)
  }
  if ((mask & 3)!==0) throw Error('Setup overlaps physical chord at tick '+firstChordTick)
  const keyMaskAt = (target:number, keyTest:(lower:string)=>number) => {
    let bits = 0
    for (const [tick,list] of ordered) {
      if (tick>target) break
      for (const event of list) {
        if (!event || typeof event!=='object' || typeof event.key!=='string') continue
        const bit = keyTest(event.key.toLowerCase())
        if (!bit) continue
        if (event.down) bits |= bit
        else bits &= ~bit
      }
    }
    return bits
  }
  return {
    setupChar,
    charSetTick,
    arrowsAt: target => keyMaskAt(target, lower =>
      lower==='left' || lower==='arrowleft' ? 1 : lower==='right' || lower==='arrowright' ? 2 : 0),
    heldAt: target => keyMaskAt(target, lower => KEY_BITS[lower] ?? 0),
    enterAt: target => keyMaskAt(target, lower => lower==='enter' ? 1 : 0),
    spaceAt: target => keyMaskAt(target, lower => lower===' ' || lower==='space' ? 1 : 0),
  }
}

function checkCleanInputs(state:SkState, place:string) {
  for (const name of PAD_FIELDS) {
    if (Object.hasOwn(state,name) && readBit(state,name)!==0) throw Error('Unexpected gamepad input '+name+' '+place)
  }
  if (Object.hasOwn(state,'opt_keys') && read(state,'opt_keys')!==1) throw Error('Unexpected opt_keys '+place)
  if (Object.hasOwn(state,'s3k_zone_carry') && read(state,'s3k_zone_carry')!==0)
    throw Error('Unexpected s3k_zone_carry '+place)
  if (Object.hasOwn(state,'s3k_map_pending') && read(state,'s3k_map_pending')!==0)
    throw Error('Unexpected s3k_map_pending '+place)
}

const onStage = (state:SkState, act:number) => read(state,'s3k_zone_index')===SK_FIRST && read(state,'s3k_act')===act

function checkStage(state:SkState, spec:SuperRoute, place:string) {
  if (read(state,'s3k_zone_index')!==SK_FIRST) throw Error('Unexpected zone '+place)
  const act = read(state,'s3k_act')
  if (act!==1 && act!==2) throw Error('Invalid s3k_act '+place)
  if ((state.mode==='play' || state.mode==='pause') && act!==spec.act) throw Error('Unexpected s3k_act '+place)
}

function checkCharacter(state:SkState, spec:SuperRoute, place:string) {
  const mode = read(state,'s3k_character')
  if (![0,1,2,3].includes(mode)) throw Error('Invalid s3k_character '+place)
  const inStage = state.mode==='play' || state.mode==='pause'
  if (inStage && !spec.characters.includes(mode)) throw Error('Wrong character '+mode+' '+place)
  if (inStage && Object.hasOwn(state,'s3k_char') && read(state,'s3k_char')!==(mode<2 ? 0 : mode-1))
    throw Error('Mismatched s3k_char '+place)
}

// idle frames already see the next tick's setup keys. validate both frame samples and reset samples
function checkButtons(
  evidence:SkEvidence,
  pairs:Pair[],
  paired:Paired,
  spec:SuperRoute,
  setupInfo:SetupInfo|null,
  setup?:Tape,
  events?:SetupEvents,
  transform?:SkTick,
) {
  const full = setup!==undefined
  if (paired.boot.step>=pairs[0].first) throw Error('Physical chord starts before boot reset')
  const checkSample = (row:SkSample, tick:number, queued:number) => {
    checkCleanInputs(row.physical,'at step '+row.step)
    const pair = pairs.find(entry=>row.step>=entry.first && row.step<entry.release)
    let expected = pair ? (row.step===pair.first ? pair.button : 3) : 0
    if (setupInfo) {
      const held = setupInfo.heldAt(tick)
      if (row.step>=pairs[0].first && (held & 3)!==0) throw Error('Setup overlaps physical chord at step '+row.step)
      expected |= full ? held : (held & 3)
      if (full) {
        const arrows = setupInfo.arrowsAt(tick)
        for (const [key,bit] of [['s3k_sample_left',1],['s3k_sample_right',2]] as const) {
          if (Object.hasOwn(row.physical,key) && readBit(row.physical,key)!==Number(Boolean(arrows & bit)))
            throw Error('Unexpected direction at step '+row.step)
        }
      }
    }
    const actual = boolBit(row.physical,'s3k_sample_jump')+2*boolBit(row.physical,'s3k_sample_boost')+
      (full ? 4*boolBit(row.physical,'s3k_sample_down') : 0)
    if (Number.isNaN(actual) || ((setupInfo || row.step>=pairs[0].first) && actual!==expected))
      throw Error('Unexpected physical buttons at step '+row.step)
    if (skIntField(row.resolved,'s3k_pair_queued')!==queued) throw Error('Unexpected chord queue at step '+row.step)
  }
  checkSample(paired.boot,paired.boot.step,0)
  let next = 0
  const terminalTick = (evidence.stop?.tapeTick ?? evidence.ticks.at(-1)!.tapeTick)+1
  for (const {sample:row,ticks:group} of paired.frames) {
    while (next<evidence.ticks.length && evidence.ticks[next].frame<row.frame) next++
    const frameTick = group[0]?.tick.tapeTick ?? evidence.ticks[next]?.tapeTick ?? terminalTick
    const queued = transform && row.step>=pairs[0].second && row.frame<=transform.frame ? 1 : 0
    checkSample(row,frameTick,queued)
    for (const {tick,resets} of group) {
      for (const entry of resets) checkSample(entry,tick.tapeTick,0)
    }
  }
  for (let i=0;i<evidence.ticks.length;i++) {
    const row = evidence.ticks[i], prior = evidence.ticks[i-1], place = 'at tick '+row.tick
    for (const state of [row.before,row.after]) {
      checkCleanInputs(state,place)
      checkStage(state,spec,place)
      checkCharacter(state,spec,place)
      readBit(state,'obj_boss_controlled')
      readBit(state,'pending_load')
      if (!DEAD_STATES.includes(read(state,'s3k_dead'))) throw Error('Invalid recorded s3k_dead '+place)
      if (!OVER_STATES.includes(read(state,'s3k_over'))) throw Error('Invalid recorded s3k_over '+place)
    }
    if (readBit(row.before,'pending_load')!==0) throw Error('Unclean pending_load before tick '+row.tick)
    if (row.before.mode==='play' && row.after.mode==='play' && read(row.before,'s3k_dead')===0 &&
        readBit(row.after,'pending_load')!==0) throw Error('Unexpected pending_load '+place)
    if ((row.before.mode==='play' || row.before.mode==='pause') &&
        (row.after.mode==='play' || row.after.mode==='pause')) {
      if (read(row.after,'s3k_character')!==read(row.before,'s3k_character'))
        throw Error('Changed s3k_character '+place)
      if (Object.hasOwn(row.before,'s3k_char') && read(row.after,'s3k_char')!==read(row.before,'s3k_char'))
        throw Error('Changed s3k_char '+place)
    }
    if (setupInfo) {
      const selected = read(row.before,'s3k_character')
      if (!prior && setupInfo.setupChar!==undefined && row.tapeTick>=setupInfo.charSetTick &&
          selected!==setupInfo.setupChar) throw Error('Character contradicts setup '+place)
      const next = read(row.after,'s3k_character')
      if (next!==selected) {
        const fresh = setupInfo.arrowsAt(row.tapeTick) & ~(prior ? setupInfo.arrowsAt(prior.tapeTick) : 0)
        const picker = row.before.mode==='code_character' || (row.before.mode==='title' && row.after.mode==='title' &&
          (!Object.hasOwn(row.before,'title_row') || read(row.before,'title_row')===6))
        if (!picker || next!==(selected+4+(fresh>>1)-(fresh&1))%4) throw Error('Changed s3k_character '+place)
      }
      if (row.before.mode==='title' && row.after.mode==='play' && Object.hasOwn(row.before,'s3k_act_request')) {
        const request = read(row.before,'s3k_act_request')
        if ((request===2 ? 2 : 1)!==read(row.after,'s3k_act')) throw Error('Wrong requested act '+place)
      }
    }
    if (prior) {
      if (row.tapeTick<=prior.tapeTick) throw Error('Nonmonotonic tapeTick '+place)
      const writes = events ? skWaitWrites(events,prior.tapeTick,row.tapeTick,setup?.ticks) : {}
      const expectedChar = Object.hasOwn(writes,'s3k_character')
        ? read(writes,'s3k_character') : read(prior.after,'s3k_character')
      if (row.before.mode!==prior.after.mode ||
          read(row.before,'s3k_zone_index')!==read(prior.after,'s3k_zone_index') ||
          read(row.before,'s3k_act')!==read(prior.after,'s3k_act') ||
          read(row.before,'s3k_dead')!==read(prior.after,'s3k_dead') ||
          read(row.before,'s3k_over')!==read(prior.after,'s3k_over') ||
          readBit(row.before,'obj_boss_controlled')!==readBit(prior.after,'obj_boss_controlled') ||
          read(row.before,'s3k_character')!==expectedChar)
        throw Error('Changed stage state before tick '+row.tick)
    }
    if (row.before.mode==='play' && row.after.mode==='pause') {
      if (setupInfo && (setupInfo.enterAt(row.tapeTick)===0 || (prior && setupInfo.enterAt(prior.tapeTick)!==0)))
        throw Error('Pause without Enter '+place)
      if ((full || Object.hasOwn(row.before,'enter_prev')) &&
          (readBit(row.before,'enter_prev')!==0 || readBit(row.after,'enter_prev')!==1))
        throw Error('Pause without Enter '+place)
    }
    const before = readBit(row.before,'s3k_super_active'), after = readBit(row.after,'s3k_super_active')
    if (before!==(prior ? readBit(prior.after,'s3k_super_active') : 0))
      throw Error('Unexpected super form before tick '+row.tick)
    if (row===transform ? (before!==0 || after!==1) : (before===0 && after!==0))
      throw Error('Unexpected super form '+place)
    if ((row.after.mode==='title' || read(row.after,'s3k_dead')!==0) && after!==0)
      throw Error('Super form survived reset or death '+place)
    if (readBit(row.before,'s3k_super_chord')!==Number(row===transform) || readBit(row.after,'s3k_super_chord')!==0)
      throw Error('Unexpected chord delivery '+place)
  }
}

// fields PARITY_FIELDS records that super_forms.py _playing() requires for chord pairing and transformation
const canPair = (state:SkState) => state.mode==='play' && read(state,'s3k_dead')===0 &&
  read(state,'s3k_over')===0 && readBit(state,'obj_boss_controlled')===0
const canKeep = (state:SkState) => state.mode==='play' && read(state,'s3k_dead')===0 && read(state,'s3k_over')===0
const isPaused = (state:SkState) => state.mode==='pause' && read(state,'s3k_dead')===0 && read(state,'s3k_over')===0

// Z follows the frame sample across every slot. Space and Enter follow the simulation tape instead
function checkResumeKeys(
  row:SkTick, prior:SkTick|undefined, paired:Paired, setup:SetupInfo|null, resume:SkTick, full:boolean,
) {
  const {before,after,tick} = row
  const fields = ['confirm_edge','menu_z_prev','menu_space_prev','enter_prev','pause_row']
  if (!full && !fields.some(key=>Object.hasOwn(before,key) || Object.hasOwn(after,key))) return
  const jump = (t:SkTick)=>readBit(paired.frames[t.frame-1].sample.physical,'s3k_sample_jump')
  const pressed = (key:string)=>readBit(before,key)===0 && readBit(after,key)===1
  const confirm = Number(pressed('menu_z_prev') || pressed('menu_space_prev'))
  if (readBit(before,'menu_z_prev')!==(prior ? jump(prior) : 0) || readBit(after,'menu_z_prev')!==jump(row) ||
      readBit(before,'confirm_edge')!==confirm || readBit(after,'confirm_edge')!==confirm ||
      (tick<resume.tick && confirm) || (tick<=resume.tick && pressed('enter_prev')) ||
      (row===resume && (read(before,'pause_row')!==1 || !pressed('menu_z_prev') || pressed('menu_space_prev'))))
    throw Error('Inconsistent resume keys at tick '+tick)
  for (const [key,held] of [['menu_space_prev',setup?.spaceAt],['enter_prev',setup?.enterAt]] as const) {
    const previous = prior ? (held ? held(prior.tapeTick) : readBit(prior.after,key)) : 0
    const recorded = readBit(after,key)
    if (readBit(before,key)!==previous || (held && recorded!==held(row.tapeTick)))
      throw Error('Inconsistent '+key+' at tick '+tick)
  }
}

// verify blocked opening carry drop (allowing 1-tick boost-queue defer on idle first frame) and pause resume
function checkBlockedPair(
  index:number,
  evidence:SkEvidence,
  paired:Paired,
  firstEntry:{index:number,frame:Paired['frames'][number]},
  secondEntry:{index:number,frame:Paired['frames'][number]},
  endEntry:{index:number,frame:Paired['frames'][number]},
  tickResets:Map<SkTick,SkSample[]>,
  setupInfo:SetupInfo|null,
  setup?:Tape,
) {
  const firstFrame = firstEntry.frame, secondFrame = secondEntry.frame, endFrame = endEntry.frame
  const firstRow = firstFrame.sample, row = secondFrame.sample, endRow = endFrame.sample
  const firstTickIdx = evidence.ticks.findIndex(t=>t.frame>=firstRow.frame)
  const tickIdx = evidence.ticks.findIndex(t=>t.frame>=row.frame)
  const firstTick = evidence.ticks[firstTickIdx], tick = evidence.ticks[tickIdx]
  const priorFirst = firstTickIdx>0 ? evidence.ticks[firstTickIdx-1] : undefined
  if (!firstTick || !tick || tick.slot!==1 || tick.frame>=endRow.frame) throw Error('Missing blocked sample')
  const mode = index ? 'pause' : 'play'
  if (firstRow.physical.mode!==mode || row.physical.mode!==mode || endRow.physical.mode!=='play' ||
      !onStage(firstRow.physical,1) || !onStage(row.physical,1) || !onStage(endRow.physical,1))
    throw Error('Missing blocked sample')
  if (Object.hasOwn(tick.before,'s3k_emeralds') && read(tick.before,'s3k_emeralds')!==127 ||
      Object.hasOwn(tick.before,'rings') && read(tick.before,'rings')<50)
    throw Error('Missing blocked sample')
  for (let fi=secondEntry.index;fi<paired.frames.length && paired.frames[fi].sample.frame<=tick.frame;fi++) {
    const samplePhys = paired.frames[fi].sample.physical
    if (samplePhys.mode!==mode || !onStage(samplePhys,1)) throw Error('Missing blocked sample')
  }
  if (!index) {
    const carried = (state:SkState) => canKeep(state) && onStage(state,1) && readBit(state,'obj_boss_controlled')===1 &&
      (!Object.hasOwn(state,'mhz_intro_mode') || read(state,'mhz_intro_mode')===read(state,'s3k_character')+1) &&
      (!Object.hasOwn(state,'mhz_intro_state') || [1,2].includes(read(state,'mhz_intro_state')))
    if ((priorFirst && !carried(priorFirst.after)) || !carried(firstTick.before) ||
        firstFrame.ticks.some(({tick:t,resets})=>resets.length || !carried(t.before) || !carried(t.after)) ||
        tickResets.get(tick)!.length || !carried(tick.before) || !canKeep(tick.after) || !onStage(tick.after,1))
      throw Error('Missing blocked sample')
    const mayDefer = firstFrame.ticks.length===0 && (!setup || boosts(firstTick.before))
    const mustDefer = firstFrame.ticks.length===0 && Boolean(setup) && boosts(firstTick.before)
    let dropIdx = tickIdx, dropTick = tick
    if (readBit(tick.after,'obj_boss_controlled')===0) {
      if (mustDefer && readBit(tick.before,'grounded')===0 && readBit(tick.after,'hurt_active')===0)
        throw Error('Missing blocked sample')
    } else {
      const nextTick = evidence.ticks[tickIdx+1]
      if (!mayDefer || !nextTick || nextTick.frame>=endRow.frame || tickResets.get(nextTick)!.length ||
          !carried(nextTick.before) || !canKeep(nextTick.after) || !onStage(nextTick.after,1) ||
          readBit(nextTick.after,'obj_boss_controlled')!==0)
        throw Error('Missing blocked sample')
      dropIdx = tickIdx+1
      dropTick = nextTick
    }
    if (setup && readBit(dropTick.before,'grounded')===0 && readBit(dropTick.after,'hurt_active')===0 &&
        (readBit(dropTick.after,'s3k_jumping')!==1 || readBit(dropTick.after,'obj_controlled')!==0))
      throw Error('Missing blocked sample')
    // loc_14534 counts at least 18 calls before regrab, with at most two calls per tick in duo
    for (const next of evidence.ticks.slice(dropIdx+1,dropIdx+9)) {
      if (readBit(next.before,'obj_boss_controlled') || readBit(next.after,'obj_boss_controlled'))
        throw Error('Early carrier regrab at tick '+next.tick)
    }
    for (let ti=dropIdx+1;ti<evidence.ticks.length && evidence.ticks[ti].frame<=endRow.frame;ti++) {
      const t = evidence.ticks[ti]
      if (tickResets.get(t)!.length || !canKeep(t.before) || !canKeep(t.after) ||
          !onStage(t.before,1) || !onStage(t.after,1))
        throw Error('Missing blocked sample')
    }
    for (let fi=secondEntry.index;fi<=endEntry.index;fi++) {
      const f = paired.frames[fi].sample
      if (f.physical.mode!=='play' || !onStage(f.physical,1)) throw Error('Missing blocked sample')
    }
    return
  }
  const paused = (state:SkState) => isPaused(state) && onStage(state,1)
  // an idle release frame records the released keys on the next simulation tick
  for (let ti=firstTickIdx;ti<evidence.ticks.length;ti++) {
    const current = evidence.ticks[ti]
    checkResumeKeys(current,evidence.ticks[ti-1],paired,setupInfo,tick,setup!==undefined)
    if (current.frame>=endRow.frame && evidence.ticks[ti+1]?.frame!==current.frame) break
  }
  const priorTick = tickIdx>0 ? evidence.ticks[tickIdx-1] : undefined
  const resets = tickResets.get(tick)!
  const setupResume = setupInfo!==null && (
    (setupInfo.enterAt(tick.tapeTick)===1 && (!priorTick || setupInfo.enterAt(priorTick.tapeTick)===0)) ||
    (setupInfo.spaceAt(tick.tapeTick)===1 && (!priorTick || setupInfo.spaceAt(priorTick.tapeTick)===0))
  )
  if ((priorFirst && !paused(priorFirst.after)) || !paused(firstTick.before) ||
      firstFrame.ticks.some(({tick:t,resets:r})=>r.length || !paused(t.before) || !paused(t.after)) ||
      !paused(tick.before) || setupResume ||
      !canKeep(tick.after) || !onStage(tick.after,1) || readBit(tick.after,'pending_load')!==0 ||
      resets.length!==1 || resets[0].physical.mode!=='play')
    throw Error('Missing blocked sample')
  for (let ti=tickIdx+1;ti<evidence.ticks.length && evidence.ticks[ti].frame<=endRow.frame;ti++) {
    const t = evidence.ticks[ti]
    if (tickResets.get(t)!.length || !canKeep(t.before) || !canKeep(t.after) ||
        !onStage(t.before,1) || !onStage(t.after,1))
      throw Error('Missing blocked sample')
  }
  for (let fi=secondEntry.index;fi<=endEntry.index;fi++) {
    const f = paired.frames[fi].sample
    if (f.frame>tick.frame && (f.physical.mode!=='play' || !onStage(f.physical,1)))
      throw Error('Missing blocked sample')
  }
}

export function checkSamples(evidence:SkEvidence, pairs:Pair[], setup?:Tape, setupEvents?:SetupEvents) {
  const spec = routeSpec(evidence.route?.id)
  if (evidence.route.zone!==SK_FIRST) throw Error('Unexpected route zone for '+evidence.route.id)
  checkPairs(evidence.route.id,pairs,spec)
  const paired = pairSamples(evidence)
  const frames = new Map(paired.frames.map((frame,index)=>[frame.sample.step,{index,frame}]))
  const tickResets = new Map<SkTick,SkSample[]>()
  for (const frame of paired.frames) for (const {tick,resets} of frame.ticks) tickResets.set(tick,resets)
  const events = setup ? normalizeTape(setup).events : setupEvents
  const firstPairEntry = frames.get(pairs[0].first)
  if (!firstPairEntry) throw Error('Missing recorded chord or release')
  const terminalTick = (evidence.stop?.tapeTick ?? evidence.ticks.at(-1)!.tapeTick)+1
  const firstChordTick = firstPairEntry.frame.ticks[0]?.tick.tapeTick ??
    evidence.ticks.find(t=>t.frame>=firstPairEntry.frame.sample.frame)?.tapeTick ?? terminalTick
  const setupInfo = inspectSetup(events,spec,firstChordTick)
  let transform:SkTick|undefined
  for (const [index,{first,second,release}] of pairs.entries()) {
    const firstEntry = frames.get(first), secondEntry = frames.get(second), endEntry = frames.get(release)
    const firstFrame = firstEntry?.frame, secondFrame = secondEntry?.frame, endFrame = endEntry?.frame
    const firstRow = firstFrame?.sample, row = secondFrame?.sample, endRow = endFrame?.sample
    if (!firstRow || !row || !endRow || firstRow.frame+1!==row.frame || endRow.frame<=row.frame)
      throw Error('Missing recorded chord or release')
    if (spec.blocked) {
      checkBlockedPair(index,evidence,paired,firstEntry!,secondEntry!,endEntry!,tickResets,setupInfo,setup)
      continue
    }
    const firstTickIdx = evidence.ticks.findIndex(t=>t.frame>=firstRow.frame)
    const tickIdx = evidence.ticks.findIndex(t=>t.frame>=row.frame)
    const firstTick = evidence.ticks[firstTickIdx], tick = evidence.ticks[tickIdx]
    const priorFirst = firstTickIdx>0 ? evidence.ticks[firstTickIdx-1] : undefined
    const lastFirst = firstFrame!.ticks.at(-1)?.tick
    const afterTransform = tickIdx>=0 ? evidence.ticks[tickIdx+1] : undefined
    if (firstRow.physical.mode!=='play' || row.physical.mode!=='play' ||
        !onStage(firstRow.physical,spec.act) || !onStage(row.physical,spec.act) ||
        !firstTick || !tick || tick.slot!==1 || tick.frame>endRow.frame ||
        (priorFirst && (!canPair(priorFirst.after) || !onStage(priorFirst.after,spec.act) ||
          readBit(priorFirst.after,'s3k_super_active')!==0)) ||
        !canPair(firstTick.before) || !onStage(firstTick.before,spec.act) ||
        firstFrame!.ticks.some(({tick:t,resets})=>resets.length || !canKeep(t.before) || !canKeep(t.after) ||
          !onStage(t.before,spec.act) || !onStage(t.after,spec.act) ||
          readBit(t.before,'s3k_super_active')!==0 || readBit(t.after,'s3k_super_active')!==0) ||
        (lastFirst && !canPair(lastFirst.after)) ||
        tickResets.get(tick)!.length || !canPair(tick.before) || !canKeep(tick.after) ||
        !onStage(tick.before,spec.act) || !onStage(tick.after,spec.act) ||
        readBit(tick.before,'s3k_super_active')!==0 || readBit(tick.after,'s3k_super_active')!==1 ||
        readBit(tick.before,'s3k_super_chord')!==1 || readBit(tick.after,'s3k_super_chord')!==0 ||
        (afterTransform && (!canKeep(afterTransform.before) || !onStage(afterTransform.before,spec.act) ||
          readBit(afterTransform.before,'s3k_super_active')!==1 ||
          readBit(afterTransform.before,'s3k_super_chord')!==0))) {
      throw Error('Recorded pair did not cause transformation')
    }
    for (let fi=secondEntry!.index;fi<=endEntry!.index;fi++) {
      const f = paired.frames[fi].sample
      if (!onStage(f.physical,spec.act) || (f.frame<=tick.frame && f.physical.mode!=='play'))
        throw Error('Recorded pair did not cause transformation')
    }
    transform = tick
  }
  checkButtons(evidence,pairs,paired,spec,setupInfo,setup,events,transform)
  // web parity saves only the buttons, chord and form. the gate always passes the setup and saves the rest
  if (setup) checkInput(evidence,paired,events,setup.ticks)
}
