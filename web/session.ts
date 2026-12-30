// web/session.ts
// run the menus from the first frame, load the game behind them & keep both in step

import {createAudio} from './audio.ts'
import {campaign,idleGame,type Campaign} from './campaign.ts'
import {createControls} from './controls.ts'
import {createDisplay} from './display.ts'
import {zoneOf} from './flow.ts'
import {createImports} from './imports.ts'
import {createLoader,type CampaignFile,type Entry} from './loader.ts'
import {mapForStage,stageForMap,stages,zones} from './maps.ts'
import {createPages,type GameEffect} from './pages.ts'
import {loadSettings,saveSettings,validate,type Row,type Values} from './settings.ts'
import {createSprites,type SpritesController} from './sprites.ts'

const element=(id:string)=>document.getElementById(id)!
const menu=element('menu')
const player=element('player')

function transient(target:HTMLElement,ms:number) {
  let timer=0
  return (text:string)=>{
    clearTimeout(timer)
    target.textContent=text
    target.hidden=!text
    timer=window.setTimeout(()=>target.hidden=true,ms)
  }
}
const warn=transient(element('notice'),4300)
const caption=transient(element('caption'),1800)

// two frames, so what was just drawn is on screen before the page is held up
const painted=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))

function hudUpdate(game:Campaign, settings:Values) {
  const hud=element('hud')
  const {number}=game
  const compact=settings.hud==='compact'
  if(game.mode()!=='play'||settings.hud==='off'||!(compact||settings.speed)) {
    if(!hud.hidden) hud.hidden=true
    return
  }
  const parts=[]
  if(compact) {
    parts.push('Rings '+number('rings'),'Lives '+number('lives'))
    const seconds=Math.floor(number('s3k_timer_ticks')/60)
    if(settings.timer) parts.push(Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0'))
  }
  if(compact&&settings.score) parts.push('Score '+number('score'))
  if(settings.speed) parts.push(Math.abs(number('vx')).toFixed(1)+' px/tick')
  const text=parts.join('  ·  ')
  if(hud.textContent!==text) hud.textContent=text
  if(hud.hidden) hud.hidden=false
}

function bind(values:Values,key:string,code:string|number) {
  const other=Object.keys(values).find(k=>k!==key&&k.startsWith(key.slice(0,3))&&values[k]===code)
  const next={...values,[key]:code}
  if(other) next[other]=values[key]
  const checked=validate(next)
  if(checked[key]!==code) throw Error('That control is reserved. Choose another.')
  Object.assign(values,checked)
  if(other) warn('Swapped with '+other.slice(3).toLowerCase()+'.')
}

// browsers keep a page silent until the player does something
function unlockAudio(context:AudioContext) {
  const unlock=()=>{if(context.state==='suspended') void context.resume()}
  window.addEventListener('keydown',unlock,true)
  window.addEventListener('pointerdown',unlock,true)
  return ()=>{
    window.removeEventListener('keydown',unlock,true)
    window.removeEventListener('pointerdown',unlock,true)
  }
}

/** Keeps the parts that follow the settings together, so one call brings them all up to date. */
function createParts(scaffold:any,values:Values) {
  const display=createDisplay(scaffold,player,element('app'),element('stats'))
  const audio=createAudio(scaffold,text=>{if(values.captions)caption(text)},warn)
  const imports=createImports(values,audio)
  let sprites:SpritesController|null=null
  return {
    display,audio,imports,
    apply() {
      display.apply(values)
      audio.apply(values)
      sprites?.apply(values)
      player.classList.toggle('contrast',values.contrast==='high')
      player.classList.toggle('dim',values.contrast==='dim')
      player.classList.toggle('reduced',!!values.reduced)
      if(!values.captions) caption('')
    },
    // sonic's costumes exist only once the game has loaded. poses that don't fit leave the native art up
    async loaded() {
      if(sprites) return
      sprites=createSprites(scaffold,warn)
      await imports.attach(sprites).catch(error=>warn(error.message))
    },
    dispose() {
      audio.dispose()
      sprites?.dispose()
      display.dispose()
    }
  }
}

export function startSession(scaffold:any,file:CampaignFile) {
  const {vm}=scaffold, {runtime}=vm, values=loadSettings()
  const parts=createParts(scaffold,values), {display,audio,imports}=parts
  let game:Campaign|typeof idleGame=idleGame, live:Campaign|null=null
  let busy=false, hurt=false, previous=''
  let selection:Entry|null=null
  let active:Entry|null=null, held:Entry|null=null, prepared:Entry|null=null, pausePending=false
  let restoreTimer:(()=>void)|undefined

  const pages=createPages(menu,{
    options:{values,change,action,warn,available:imports.available},
    busy:()=>busy&&!held,
    status:()=>({lives:game.number('lives'),...loader.status()}),
    run,
    want(act,character,code) {
      pausePending=false
      selection=code&&active ? loader.want(active.zone,active.act) : loader.want(zoneOf(act),mapForStage(act,character))
    }
  })
  const controls=createControls(vm,{
    inMenu:()=>busy||!menu.hidden||game.mode()==='title'&&!game.number('s3k_zone_carry'),
    navigate(key) {
      if(busy&&!held) return
      if(!menu.hidden) pages.navigate(key)
      else if(key==='pause'&&live?.canPause()) void transition(live.pause)
    },
    blur() {
      if(!values.autoPause) return
      if(held||busy||pages.flow().pick||game.number('s3k_zone_carry')) pausePending=true
      else if(live&&menu.hidden&&live.mode()==='play') {
        pausePending=true
        sync()
      }
    },
    focus:()=>{pausePending=false},
    device:name=>pages.device(name==='gamepad')
  })
  // a failure shows once the player picks an act, on the page w/ the retry button
  const loader=createLoader(scaffold,file,()=>{
    // the menu waits only for this selection. the background completion mark still counts whole zones
    const {load,readyZone}=loader.status()
    pages.send({type:'load',load,zones:readyZone ? [readyZone] : []})
    if(held) releaseHold(held)
  })

  function releaseHold(entry:Entry) {
    if(held!==entry||prepared!==entry||!loader.ready(entry)) return
    // resume the vm so the restart can finish recording its menu key
    held=null
    previous=''
    sync()
  }

  function change(save=true) {
    if(!values.autoPause) pausePending=false
    game.apply(values)
    controls.apply(values)
    parts.apply()
    if(save&&!saveSettings(values)) warn('Storage unavailable. Settings will last for this page only.')
  }
  async function action(row:Row) {
    if(row.key==='fullscreen') return display.fullscreen()
    if(row.binding) {
      const code=await controls.rebind(row.key,row.key.startsWith('pad'))
      if(code!==null) {bind(values,row.key,code);change()}
      return
    }
    const message=await imports.open(row.key)
    if(!message||loader.signal.aborted) return
    change()
    warn(message)
  }
  function show(page:'title'|'pause') {
    const opening=menu.hidden
    menu.hidden=false
    if(opening) controls.release()
    pages.send({type:'show',page,act:page==='pause' ? game.act() : 1})
  }
  function sync() {
    const mode=game.mode()
    if(held||busy||!live||loader.signal.aborted) return
    // keep the loading page up until the first gameplay press can reach the vm
    if(prepared) {
      prepared=null
      menu.hidden=true
      controls.release()
      pages.send({type:'started',running:true})
    }
    // the receiving zone records held keys during its transient title, before play resumes
    if(game.number('s3k_zone_carry')) {
      previous='play'
      return
    }
    if(pausePending&&live.canPause()) {
      pausePending=false
      menu.hidden=true
      void transition(live.pause)
      return
    }
    if(mode===previous) return
    if(['pause','code','title'].includes(mode)) pausePending=false
    previous=mode
    if(mode==='title') show('title')
    else if(mode==='pause') show('pause')
    else {
      menu.hidden=true
      controls.release()
    }
  }
  async function transition(work:()=>Promise<void>) {
    busy=true
    controls.release()
    try {await work()}
    catch(error) {
      if(!loader.signal.aborted) {warn(String(error));console.error(error)}
    }
    finally {busy=false;previous='';sync()}
  }

  // the game waits for its first start, so its scripts compile behind the loading screen & not under a menu
  async function wake(entry:Entry,character:number) {
    await painted()
    loader.signal.throwIfAborted()
    const woken=campaign(vm,loader.signal,()=>!!held)
    await parts.loaded()
    if(!loader.ready(entry)) throw Error('Stage selection changed.')
    game=woken
    woken.apply(values)
    woken.openAt(entry.zone,character)
    vm.start()
    vm.greenFlag()
    await woken.ready()
    change(false)
    live=woken
    restoreTimer=guardMapLoads(woken)
  }
  async function start() {
    const {pick,character,act}=pages.flow()
    try {
      if(!pick) return
      const entry=selection
      if(!entry||!loader.ready(entry)) throw Error('Stage art is unavailable.')
      if(pick!=='code'&&(entry.zone!==zoneOf(act)||entry.act!==mapForStage(act,character))) {
        throw Error('Stage selection changed.')
      }
      if(!live) await wake(entry,character)
      if(pick!=='code') await audio.prepare(act)
      if(!loader.ready(entry)||pages.flow().pick!==pick) return
      values.character=character
      saveSettings(values)
      active=entry
      await (pick==='code' ? live!.code(character) : live!.start(act,character))
    } finally {
      if(!loader.signal.aborted&&!held) pages.send({type:'started',running:!!live})
    }
  }
  function run(effect:GameEffect) {
    if(effect==='retry') loader.load()
    else if(effect==='start') void transition(start)
    else void transition(()=>live!.choose(effect==='resume' ? 1 : effect==='restart' ? 2 : 4))
  }

  function afterStep() {
    if(!live) return
    sync()
    audio.tick()
    const hit=!!live.number('hurt_active')||!!live.number('s3k_dead')
    if(hit&&!hurt&&live.mode()==='play') controls.rumble()
    hurt=hit
    hudUpdate(live,values)
    if(live.mode()==='play'&&live.number('music_volume')!==values.music) {
      values.music=live.number('music_volume')
      saveSettings(values)
    }
  }
  // turbowarp can run several passes in one step. stop after the awaited load pass, before the
  // next pass stamps an unloaded map. keep runtime-patches' idle frame check in the same timer
  function guardMapLoads(game:Campaign) {
    const {timer}=runtime.sequencer, elapsed=timer.timeElapsed
    timer.timeElapsed=()=>{
      const map=game.number('s3k_act')
      if(active&&map!==active.act&&game.mode()==='play'&&game.number('s3k_zone_index')===active.zone&&
        !game.number('s3k_zone_carry')&&!pages.flow().starting&&!loader.art.ready(active.zone,map)) {
        runtime.requestRedraw()
      }
      return elapsed.call(timer)
    }
    return ()=>{timer.timeElapsed=elapsed}
  }
  // a handoff clears the screen before the receiving clock resolves its public row to an internal map
  function checkMap() {
    if(!live||!active||pages.flow().starting) return
    const zone=live.number('s3k_zone_index')
    let map=live.number('s3k_act')
    if(zone!==active.zone) {
      const stage=stageForMap(zone,live.number('s3k_zone_act'))
      const destination=stages[stage-1], character=live.number('s3k_character')
      if(!destination.modes.includes(character)) return
      if(destination.selectable) map=mapForStage(stage,character)
      else {
        // only the native clear or accepted code arms this handoff. a saved menu row cannot do so
        const route=zones[zone-1]
        if(!live.number('s3k_ddz_entry')||live.number('s3k_emeralds')!==route.requiredEmeralds) return
        map=route.maps[0].act
      }
    } else if(live.mode()!=='play'||live.number('s3k_zone_carry')||map===active.act) return
    const entry=active=loader.want(zone,map)
    if(loader.ready(entry)) return
    held=entry
    menu.hidden=false
    controls.release()
    const act=stageForMap(zone,map)
    pages.send({type:'hold',act})
    void audio.prepare(act).catch(error=>{
      if(held===entry&&!loader.signal.aborted) warn(String(error))
    }).then(()=>{
      if(held!==entry||loader.signal.aborted) return
      prepared=entry
      releaseHold(entry)
    })
  }
  const step=runtime._step.bind(runtime)
  runtime._step=()=>{
    if(held) return
    const began=performance.now()
    step()
    checkMap()
    if(!held) afterStep()
    if(menu.hidden) loader.art.frame(performance.now()-began)
    else loader.art.pace.hurry()
  }
  const stopUnlock=unlockAudio(scaffold.audioEngine.audioContext)
  document.addEventListener('fullscreenchange',()=>{if(pages.flow().over==='options') pages.draw()})
  // each save writes every setting, so take another tab's save before this one can put old values back
  window.addEventListener('storage',event=>{
    if(!event.newValue) return
    Object.assign(values,loadSettings())
    change(false)
    if(!menu.hidden&&pages.flow().over==='options') pages.draw()
  })
  window.addEventListener('pagehide',event=>{
    if(event.persisted) return
    stopUnlock()
    restoreTimer?.()
    loader.stop()
    vm.stopAll()
    controls.dispose()
    parts.dispose()
    runtime._step=step
  })
  change(false)
  show('title')
  loader.load()
}
