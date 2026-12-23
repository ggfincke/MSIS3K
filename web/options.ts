// web/options.ts
// navigate everyday settings and optional detail rows from either menu

import {groups,type Row,type Values} from './settings.ts'

export interface OptionsHooks {
  values:Values
  pad:()=>boolean
  close:()=>void
  change:()=>void
  action:(row:Row)=>Promise<void>
  warn:(message:string)=>void
  available:(value:string)=>boolean
}

function label(row:Row, value:Values[string], available:OptionsHooks['available']) {
  if(row.key==='fullscreen') return document.fullscreenElement?'Exit':'Enter'
  if(row.binding) return typeof value==='number'?(['A','B','X','Y','LB','RB','LT','RT','Back','Start','LS','RS','D-pad ↑','D-pad ↓','D-pad ←','D-pad →','Home'][value]??'Button '+(value+1)):String(value).replace(/^Key|^Arrow/,'')
  if(!row.choices) return 'Open'
  if(typeof value==='boolean') return value?'On':'Off'
  if(typeof value==='number') {
    if(row.key==='resolution') return value===0?'Auto':value===2160?'4K':value+'p'
    if(row.key==='frameCap') return value===0?'Display':value+' FPS'
    return value+'%'
  }
  return value.replace(/^./,c=>c.toUpperCase())+(available(row.key+'='+value)?'':' *')
}

const item = (text:string, click:()=>void, className='') => {
  const el = document.createElement('button')
  el.type='button'
  el.textContent=text
  el.className=className
  el.onclick=click
  return el
}

export function createOptions(root:HTMLElement,hooks:OptionsHooks) {
  let tab=0, cursor=0, more=false, busy=false
  const values=hooks.values
  function rows():Row[] {
    const group = groups[tab]
    return [...group.basic,{key:'more',label:'Advanced',help:'Show or hide detailed settings for this category.'},
      ...(more?group.more:[]),{key:'reset',label:'Restore defaults',help:'Reset only this category. Local packs are kept.'}]
  }
  function changeTab(index:number) {
    if(busy) return
    tab=(index+groups.length)%groups.length
    cursor=0
    more=false
    draw()
  }
  function act(i:number, dir=1) {
    if(busy)return
    cursor=i
    const row=rows()[i]
    if(row.key==='more') more=!more
    else if(row.key==='reset') {
      for(const field of [...groups[tab].basic,...groups[tab].more]) if(field.initial!==undefined) values[field.key]=field.initial
      hooks.change()
    } else if(row.choices) {
      const opts=row.choices
      values[row.key]=opts[(opts.indexOf(values[row.key])+dir+opts.length)%opts.length]
      hooks.change()
    } else {
      busy=true
      hooks.action(row).catch(error=>hooks.warn(error.message)).finally(()=>{busy=false;draw()})
    }
    draw()
  }
  function draw() {
    const oldScroll=root.querySelector('.op-rows')?.scrollTop??0
    root.innerHTML='<section class="op"><header>Options</header><nav></nav><div class="op-rows"></div><footer><p></p></footer></section>'
    const panel=root.querySelector('.op')!, nav=panel.querySelector('nav')!
    const list=panel.querySelector<HTMLElement>('.op-rows')!
    groups.forEach((group,i)=>nav.append(item(group.label,()=>changeTab(i),i===tab?'picked':'')))
    nav.append(item('‹ Back',()=>{if(!busy) hooks.close()},'op-back'))
    const fields=rows()
    fields.forEach((row,i)=>{
      const block=document.createElement('div')
      block.className='op-row'+(i===cursor?' picked':'')
      const text=row.key==='more'?more?'Hide':'Show':row.key==='reset'?'Reset':label(row,values[row.key],hooks.available)
      const name=item(row.label,()=>act(i),'op-label')
      const control=item(busy&&i===cursor?'Waiting…':text,()=>act(i),'op-value')
      control.setAttribute('aria-label',row.label+' '+text)
      block.append(name)
      if(row.choices) {
        const prev=item('‹',()=>act(i,-1),'op-arrow')
        prev.setAttribute('aria-label','Previous '+row.label)
        const next=item('›',()=>act(i),'op-arrow')
        next.setAttribute('aria-label','Next '+row.label)
        block.append(prev,control,next)
      } else block.append(control)
      list.append(block)
    })
    const row=fields[cursor]
    const pending=busy&&row.binding
    const missing=!hooks.available(row.key+'='+values[row.key])
    panel.querySelector('footer p')!.textContent=pending?'Press the new control. Escape cancels.':
      missing?'Import the matching pack in this category. Original media plays until then.':row.help
    const prompts=hooks.pad()?[['D-pad','Adjust'],['A','Select'],['LB RB','Category'],['B','Back']]:
      [['↑ ↓','Move'],['← →','Adjust'],['Enter','Select'],['Tab','Category'],['Esc','Back']]
    for(const [key,action] of prompts) {
      const kbd=document.createElement('kbd')
      kbd.textContent=key
      panel.querySelector('footer')!.append(kbd,' '+action+'   ')
    }
    list.scrollTop=oldScroll
    const selected=list.children[cursor] as HTMLElement
    selected.scrollIntoView({block:row.key==='more'&&more?'start':'nearest'})
  }
  function navigate(key:string) {
    if(busy)return
    const fields=rows(), row=fields[cursor]
    if(key==='back'||key==='pause') return hooks.close()
    if(key==='tabNext'||key==='tabPrev') return changeTab(tab+(key==='tabNext'?1:-1))
    if(key==='accept') return act(cursor)
    if((key==='left'||key==='right')&&(row.choices||row.key==='more')) return act(cursor,key==='left'?-1:1)
    if(key==='up'||key==='down') {
      cursor=(cursor+(key==='up'?-1:1)+fields.length)%fields.length
      draw()
    }
  }
  return {open:changeTab,draw,navigate}
}
