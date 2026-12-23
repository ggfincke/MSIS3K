// web/session.ts
// run the menus from the first frame, load the game behind them & keep both in step

import {createAudio} from './audio.ts'
import {campaign,idleGame,type Campaign} from './campaign.ts'
import {createControls} from './controls.ts'
import {createDisplay} from './display.ts'
import {zoneOf} from './flow.ts'
import {createImports} from './imports.ts'
import {createLoader,type CampaignFile} from './loader.ts'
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
  // the zone the game is in, & whether the game waits there for the zone's art
  let zone=1, held=false

  const pages=createPages(menu,{
    options:{values,change,action,warn,available:imports.available},
    busy:()=>busy,
    status:()=>({lives:game.number('lives'),...loader.status()}),
    run,
    want:act=>loader.want(zoneOf(act))
  })
  const controls=createControls(vm,{
    inMenu:()=>busy||!menu.hidden||!!game.number('s3k_zone_carry')||game.mode()==='title',
    navigate(key) {
      if(busy) return
      if(!menu.hidden) pages.navigate(key)
      else if(key==='pause'&&live) void transition(live.pause)
    },
    blur() {
      if(values.autoPause&&live&&!busy&&menu.hidden&&live.mode()==='play') void transition(live.pause)
    },
    device:name=>pages.device(name==='gamepad')
  })
  // a failure shows once the player picks an act, on the page w/ the retry button
  const loader=createLoader(scaffold,file,()=>{
    pages.send({type:'load',...loader.status()})
    if(!held||!loader.art.ready(zone)) return
    held=false
    pages.send({type:'started',running:true})
    previous=''
    sync()
  })

  function change(save=true) {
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
    if(!message) return
    change()
    warn(message)
  }
  function show(page:'title'|'pause') {
    if(menu.hidden) controls.release()
    menu.hidden=false
    pages.send({type:'show',page,act:page==='pause' ? game.act() : 1})
  }
  function sync() {
    const mode=game.mode()
    if(mode===previous||busy||!live) return
    previous=mode
    if(mode==='title'&&!game.number('s3k_zone_carry')) show('title')
    else if(mode==='pause') show('pause')
    else {
      controls.release()
      menu.hidden=true
    }
  }
  async function transition(work:()=>Promise<void>) {
    busy=true
    controls.release()
    try {await work()}
    catch(error) {warn(String(error));console.error(error)}
    finally {busy=false;previous='';sync()}
  }

  // the game waits for its first start, so its scripts compile behind the loading screen & not under a menu
  async function wake(act:number) {
    await painted()
    const woken=campaign(vm)
    game=woken
    await parts.loaded()
    woken.apply(values)
    zone=zoneOf(act)
    woken.openAt(zone)
    vm.start()
    vm.greenFlag()
    await woken.ready()
    change(false)
    live=woken
  }
  async function start() {
    const pick=pages.flow().pick!
    if(pick!=='code') {
      values.character=pick.character
      saveSettings(values)
    }
    // decodes while the scripts compile, so the act doesn't open in silence
    const music=pick==='code' ? null : audio.prepare(pick.act)
    try {
      if(!live) await wake(pages.flow().act)
      await music
      await (pick==='code' ? live!.code() : live!.start(pick.act,pick.character))
    } finally {pages.send({type:'started',running:!!live})}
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
  // a zone clears the stage in the step that brings it up & draws from the next one on. in between it can wait
  function checkZone() {
    const now=live ? live.number('s3k_zone_index') : zone
    if(now===zone) return
    zone=now
    loader.want(zone)
    if(loader.art.ready(zone)) return
    held=true
    controls.release()
    menu.hidden=false
    const act=2*zone-2+(live!.number('s3k_zone_act')||1)
    void audio.prepare(act)
    pages.send({type:'hold',act})
  }
  const step=runtime._step.bind(runtime)
  runtime._step=()=>{
    if(held) return
    const began=performance.now()
    step()
    afterStep()
    checkZone()
    if(menu.hidden) loader.art.frame(performance.now()-began)
    else loader.art.pace.hurry()
  }
  const stopUnlock=unlockAudio(scaffold.audioEngine.audioContext)
  document.addEventListener('fullscreenchange',()=>{if(pages.flow().over==='options') pages.draw()})
  window.addEventListener('pagehide',event=>{
    if(event.persisted) return
    stopUnlock()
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
