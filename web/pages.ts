// web/pages.ts
// draw the current menu page & turn clicks, keys & pad presses into flow events

import type {MenuCommand} from './controls.ts'
import {firstFlow,next,type Effect,type FlowEvent} from './flow.ts'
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
  want:(act:number)=>void
}

function showCredits(root:HTMLElement,back:()=>void,pad:boolean) {
  root.innerHTML='<section class="credits"><header>Credits</header><pre>Loading credits…</pre><footer class="mm-footer"><span><kbd></kbd>Scroll</span><button><kbd></kbd>Back</button></footer></section>'
  root.querySelector('button')!.onclick=back
  const [scroll,exit]=root.querySelectorAll('kbd')
  scroll.textContent=pad?'D-pad':'↑ ↓'
  exit.textContent=pad?'B':'Esc'
  const body=root.querySelector('pre')!
  fetch('./credits.txt').then(response=>{
    if(!response.ok) throw Error()
    return response.text()
  }).then(text=>body.textContent=text).catch(()=>body.textContent='Credits are unavailable. Please try again.')
}

export function createPages(root:HTMLElement,hooks:PageHooks) {
  let flow=firstFlow(+hooks.options.values.character), pad=false
  const options=createOptions(root,{...hooks.options,pad:()=>pad,close:()=>send({type:'back'})})

  function draw() {
    if(flow.over==='options') return options.draw()
    if(flow.over) return
    renderMenu(root,{...flow,pad,...hooks.status()},index=>{
      if(!hooks.busy()) send(index<0 ? {type:'back'} : {type:'select',index})
    })
  }
  function send(event:FlowEvent) {
    const [state,effect]=next(flow,event), {act}=flow
    flow=state
    if(flow.act!==act) hooks.want(flow.act)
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
      root.querySelector('pre')!.scrollBy(0,key==='down' ? 80 : key==='up' ? -80 : 0)
      return
    }
    if(key==='accept') return send({type:'select',index:flow.index})
    if(key==='restart'||key==='quit') {
      if(flow.page==='pause') send({type:'ask',confirm:key})
      return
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
