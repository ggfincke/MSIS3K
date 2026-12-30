// web/campaign.ts
// let the native menus own starting a run, changing zones and spending lives

import {mapForStage,stageForMap,stages,zones} from './maps.ts'
import type {Values} from './settings.ts'

interface Scalar {name:string, value:unknown, type:string}

function until(ready:()=>boolean,signal:AbortSignal,held:()=>boolean) {
  return new Promise<void>((resolve,reject)=>{
    // give the native menus eight seconds of running frames. a hidden tab or a long compile doesn't use them up
    let left=8000, last=performance.now()
    const poll=()=>{
      if(signal.aborted) return reject(signal.reason)
      const now=performance.now()
      // a restart can freeze the vm while a missing map waits for retry
      if(!held()) left-=Math.min(now-last,100)
      last=now
      if(ready()) resolve()
      else if(left<=0) reject(Error('The game did not respond. Try again.'))
      else requestAnimationFrame(poll)
    }
    poll()
  })
}

// what the page reads until the game has loaded
export const idleGame={mode:()=>'title', number:(_name:string)=>0, act:()=>1, apply(_values:Values) {}}
export type Campaign=ReturnType<typeof campaign>

export function campaign(vm:any,signal=new AbortController().signal,held=()=>false) {
  const wait=(ready:()=>boolean)=>until(ready,signal,held)
  const stage=vm.runtime.getTargetForStage()
  const fields = new Map((Object.values(stage.variables) as Scalar[]).filter(v=>!v.type).map(v=>[v.name,v]))
  const read=(name:string)=>fields.get(name)?.value
  const number=(name:string)=>Number(read(name))||0
  const mode=()=>String(read('mode'))
  function set(name:string,value:unknown) {
    const field=fields.get(name)
    if(!field) throw Error('Campaign field missing. '+name)
    field.value=value
  }

  function apply(values:Values) {
    const options={
      hfr_web_menu:1, hfr_smooth:+values.smooth, hfr_hud:+(values.hud==='minimal'),
      hfr_lead_frames:values.lead==='standard'?16:values.lead==='short'?8:0,
      hfr_fall_frames:values.fall==='standard'?6:values.fall==='short'?3:0,
      hfr_boost_trails:+values.trails, hfr_allow_boost:+values.boost,
      opt_detail:+(values.quality==='low'), opt_shake:+values.shake, opt_flash:+values.flash, opt_timer:+values.timer,
      opt_voice:+(values.voicePack!=='off'), music_volume:+values.music, voice_volume:+values.voice, sfx_volume:+values.sfx,
      opt_pad:0, opt_keys:1, s3k_key_left:'left arrow', s3k_key_right:'right arrow',
      s3k_key_up:'up arrow', s3k_key_down:'down arrow', s3k_key_jump:'z', s3k_key_boost:'x',
    }
    for(const [name,value] of Object.entries(options)) set(name,value)
    if(+values.music>0) set('opt_music_last',+values.music)
  }

  // the engine polls once per simulation tick, so an animation frame alone may miss a press
  async function pulse(key=' ') {
    const latch=key===' '?'menu_space_prev':'enter_prev'
    const send=(isDown:boolean)=>vm.postIOData('keyboard',{key,isDown})
    await wait(()=>!number(latch))
    const from=mode()
    send(true)
    try {await wait(()=>!!number(latch)||mode()!==from)}
    finally {send(false)}
    await wait(()=>!number(latch))
  }

  function selectCharacter(character:number) {
    if(mode()!=='title'||!stages[0].modes.includes(character)) throw Error('Invalid character selection.')
    set('s3k_character',character)
  }
  async function start(act:number,character:number) {
    const map=mapForStage(act,character)
    const {zone,shown}=stages[act-1]
    selectCharacter(character)
    set('title_row',3)
    await pulse()
    await wait(()=>mode()==='acts')
    set('s3k_zone_pick',zone)
    // the native picker takes the public row & resolves the character's map at begin_stage
    set('act_row',shown)
    await pulse()
    await wait(()=>mode()==='play'&&number('s3k_zone_index')===zone&&number('s3k_act')===map)
  }
  // the zone the green flag brings up. a start in another zone would have to load that one too
  function openAt(zone:number,character:number) {
    const choice=stages.find(stage=>stage.zone===zone&&stage.selectable)
    if(!choice) throw Error('Unavailable starting zone.')
    mapForStage(choice.stage,character)
    set('s3k_zone_index',zone)
  }
  async function code(character:number) {
    selectCharacter(character)
    set('title_row',2)
    await pulse()
    await wait(()=>mode()==='code')
  }
  function canPause() {
    return mode()==='play'&&!number('s3k_zone_carry')&&!number('s3k_dead')&&!number('s3k_over')
  }
  async function pause() {
    if(canPause()) await pulse('Enter')
  }
  async function choose(row:1|2|4) {
    set('pause_row',row)
    await pulse()
    await wait(()=>mode()!=='pause')
  }
  function act() {
    const zone=number('s3k_zone_index')
    // these zones can still be showing act 1 after loading the second map
    const apparent=['angel-island','icecap','launch-base','mushroom-hill'].includes(zones[zone-1]?.id)
    const shown=apparent ? number('s3k_act_shown') : 0
    return stageForMap(zone,shown||number('s3k_act'))
  }
  return {mode, number, act, apply, openAt, start, code, canPause, pause, choose, ready:()=>wait(()=>number('title_ticks')>0)}
}
