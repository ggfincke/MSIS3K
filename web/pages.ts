// web/pages.ts
// draw the current menu page & turn clicks, keys & pad presses into flow events

import type {MenuCommand} from './controls.ts'
import {firstFlow,next,type Effect,type FlowEvent} from './flow.ts'
import {stages} from './maps.ts'
import {renderMenu} from './menus.ts'
import {createOptions,type OptionsHooks} from './options.ts'

export type GameEffect=Exclude<Effect,'options'|'controls'|'credits'>
interface PageHooks {
  options:Omit<OptionsHooks,'pad'|'close'>
  // input waits while the game is between two states
  busy:()=>boolean
  status:()=>{lives:number, percent:number, fault:string}
  run:(effect:GameEffect)=>void
  // the act the player is looking at has changed, so its art should come first
  want:(act:number,character:number,code:boolean)=>void
}

function updateCreditsPrompts(root:HTMLElement,pad:boolean) {
  const keys=root.querySelectorAll('.credits .mm-footer kbd')
  if(keys.length<2) return
  keys[0].textContent=pad?'D-pad':'↑ ↓'
  keys[1].textContent=pad?'B':'Esc'
}

function showCredits(root:HTMLElement,back:()=>void,pad:boolean) {
  root.innerHTML='<section class="credits" role="dialog" aria-modal="true" aria-labelledby="mm-credits-title"><header><h1 id="mm-credits-title">Credits</h1></header><pre tabindex="0" aria-label="Credits" aria-busy="true">Loading credits…</pre><footer class="mm-footer"><span aria-hidden="true"><kbd></kbd> Scroll</span><button type="button" class="mm-back" aria-label="Back"><kbd aria-hidden="true"></kbd>Back</button></footer></section>'
  root.querySelector<HTMLButtonElement>('.mm-back')!.onclick=back
  updateCreditsPrompts(root,pad)
  const body=root.querySelector('pre')!
  body.focus({preventScroll:true})
  fetch('./credits.txt').then(response=>{
    if(!response.ok) throw Error()
    return response.text()
  }).then(text=>{
    if(!body.isConnected) return
    body.textContent=text
    body.setAttribute('aria-busy','false')
  }).catch(()=>{
    if(!body.isConnected) return
    body.textContent='Credits are unavailable. Please try again.'
    body.setAttribute('aria-busy','false')
  })
}

export function createPages(root:HTMLElement,hooks:PageHooks) {
  let flow=firstFlow(+hooks.options.values.character), pad=false
  const options=createOptions(root,{...hooks.options,pad:()=>pad,close:()=>send({type:'back'})})

  function draw() {
    if(flow.over==='options') return options.draw()
    if(flow.over==='credits') return updateCreditsPrompts(root,pad)
    if(flow.over) return
    renderMenu(root,{...flow,pad,...hooks.status()},index=>{
      if(!hooks.busy()) send(index<0 ? {type:'back'} : {type:'select',index})
    })
  }
  function send(event:FlowEvent) {
    // a pointer can pick a different map from the keyboard cursor's preview
    const stage=stages[flow.act-1]
    if(event.type==='select'&&flow.page==='characters'&&!flow.over&&!flow.starting&&
      stage?.selectable&&stage.modes.includes(event.index)&&!(flow.fromCode&&flow.act!==1)) {
      hooks.want(flow.act,event.index,flow.fromCode)
    }
    const [state,effect]=next(flow,event)
    const entering=state.page==='characters'&&flow.page!=='characters'
    flow=state
    if(entering) hooks.want(flow.act,flow.index,flow.fromCode)
    if(effect==='options'||effect==='controls') return options.open(effect==='controls' ? 4 : 0)
    if(effect==='credits') return showCredits(root,()=>send({type:'back'}),pad)
    // a load that ends mustn't disturb the page the player is on
    if(event.type!=='load'||flow.page==='loading') draw()
    if(effect) hooks.run(effect)
  }
  function navigate(command:MenuCommand) {
    // start also confirms, except on the pause page, where it resumes
    const key=command==='pause'&&pad&&(flow.over||flow.page!=='pause') ? 'accept' : command
    if(flow.over==='options') return options.navigate(key)
    if(key==='back'||key==='pause') return send({type:'back'})
    if(flow.over==='credits') {
      if(key==='accept') return send({type:'back'})
      const body=root.querySelector('pre')
      if(!body) return
      const step=Math.max(80,Math.round(body.clientHeight*0.85))
      const dy=key==='down'?80:key==='up'?-80:key==='tabNext'?step:key==='tabPrev'?-step:0
      if(dy) body.scrollBy(0,dy)
      return
    }
    if(key==='accept') {
      const focused=typeof document!=='undefined' ? document.activeElement : null
      if(focused instanceof Element&&focused.closest('.mm-back')) return send({type:'back'})
      return send({type:'select',index:flow.index})
    }
    if(key==='restart'||key==='quit') {
      if(flow.page==='pause') send({type:'ask',confirm:key})
      return
    }
    if(flow.page==='acts'&&(key==='tabPrev'||key==='tabNext')) {
      return send({type:'move',to:key==='tabPrev'?'pageUp':'pageDown'})
    }
    if(key==='up'||key==='down'||key==='left'||key==='right') send({type:'move',to:key})
  }
  return {
    draw,send,navigate,
    flow:()=>flow,
    device(isPad:boolean) {
      pad=isPad
      if(!root.hidden) draw()
    }
  }
}
