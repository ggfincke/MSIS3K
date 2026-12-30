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

const item = (text:string, click:()=>void, className='', tabIndex=-1) => {
  const el = document.createElement('button')
  el.type='button'
  el.textContent=text
  el.className=className
  el.tabIndex=tabIndex
  el.onclick=click
  return el
}

interface MountedOptions {
  panel:HTMLElement
  tabs:HTMLButtonElement[]
  back:HTMLButtonElement
  list:HTMLElement
  help:HTMLElement
  prompts:HTMLElement
  rowKey:string
  rowNodes:Array<{block:HTMLElement, control:HTMLButtonElement}>
  promptMode:string
}

// synthetic escape cancels an active controls.rebind() from touch or pointer input
function cancelPendingRebind() {
  if(typeof window==='undefined'||typeof KeyboardEvent==='undefined') return
  window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',code:'Escape',cancelable:true}))
  window.dispatchEvent(new KeyboardEvent('keyup',{key:'Escape',code:'Escape'}))
}

export function createOptions(root:HTMLElement,hooks:OptionsHooks) {
  let tab=0, cursor=0, more=false, busy=false, actionId=0
  let mounted:MountedOptions|null=null
  const values=hooks.values
  function rows():Row[] {
    const group = groups[tab]
    return [...group.basic,{key:'more',label:'Advanced',help:'Show or hide detailed settings for this category.'},
      ...(more?group.more:[]),{key:'reset',label:'Restore defaults',help:'Reset only this category. Local packs are kept.'}]
  }
  function open(index:number) {
    if(busy&&(!mounted||mounted.panel.parentNode!==root)) {
      if(rows()[cursor]?.binding) cancelPendingRebind()
      actionId++
      busy=false
    }
    changeTab(index)
  }
  function changeTab(index:number) {
    if(busy) return
    tab=(index+groups.length)%groups.length
    cursor=0
    more=false
    draw(true)
  }
  function handleBack() {
    if(busy) {
      if(rows()[cursor]?.binding) cancelPendingRebind()
      return
    }
    hooks.close()
  }
  function act(i:number, dir=1) {
    if(busy) {
      if(i===cursor&&rows()[cursor]?.binding) cancelPendingRebind()
      return
    }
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
      const id=++actionId, panel=mounted?.panel
      const samePanel=()=>Boolean(panel&&mounted?.panel===panel&&panel.parentNode===root)
      hooks.action(row).catch(error=>{
        if(id!==actionId||!samePanel()||root.hidden) return
        const message=typeof (error as {message?:unknown})?.message==='string'
          ? (error as {message:string}).message : String(error)
        hooks.warn(message)
      }).finally(()=>{
        if(id!==actionId) return
        busy=false
        if(samePanel()) draw()
      })
    }
    draw(true)
  }
  function mount():MountedOptions {
    root.innerHTML='<section class="op" role="dialog" aria-modal="true" aria-labelledby="op-title"><header><h1 id="op-title">Options</h1></header><nav aria-label="Option categories"></nav><div class="op-rows" role="region"></div><footer><p id="op-help" role="status" aria-live="polite"></p><span class="op-prompts" aria-hidden="true"></span></footer></section>'
    const panel=root.querySelector<HTMLElement>('.op')!
    const nav=panel.querySelector('nav')!
    const list=panel.querySelector<HTMLElement>('.op-rows')!
    const help=panel.querySelector<HTMLElement>('#op-help')!
    const prompts=panel.querySelector<HTMLElement>('.op-prompts')!
    const tabs=groups.map((group,i)=>{
      const btn=item(group.label,()=>changeTab(i))
      nav.append(btn)
      return btn
    })
    const back=item('‹ Back',handleBack,'op-back',0)
    back.setAttribute('aria-label','Back')
    nav.append(back)
    return {panel,tabs,back,list,help,prompts,rowKey:'',rowNodes:[],promptMode:''}
  }
  function draw(focusActive=false) {
    const fresh=!mounted||mounted.panel.parentNode!==root
    if(fresh) mounted=mount()
    const view=mounted!
    const fields=rows()
    view.tabs.forEach((btn,i)=>{
      const picked=i===tab
      btn.className=picked?'picked':''
      btn.tabIndex=picked?0:-1
      if(picked) btn.setAttribute('aria-current','true')
      else btn.removeAttribute('aria-current')
    })
    view.list.setAttribute('aria-label',groups[tab].label+' settings')
    const prevTab=view.rowKey.split(':')[0]
    const key=tab+':'+(more?'1':'0')
    let rebuiltRows=false
    if(view.rowKey!==key) {
      const oldScroll=view.list.scrollTop
      view.rowKey=key
      view.rowNodes=[]
      view.list.replaceChildren()
      fields.forEach((row,i)=>{
        const block=document.createElement('div')
        block.className='op-row'
        const name=item(row.label,()=>act(i),'op-label')
        const control=item('',()=>act(i),'op-value')
        block.append(name)
        if(row.choices) {
          const prev=item('‹',()=>act(i,-1),'op-arrow')
          prev.setAttribute('aria-label','Previous '+row.label)
          const next=item('›',()=>act(i),'op-arrow')
          next.setAttribute('aria-label','Next '+row.label)
          block.append(prev,control,next)
        } else block.append(control)
        view.list.append(block)
        view.rowNodes.push({block,control})
      })
      view.list.scrollTop=oldScroll
      rebuiltRows=true
    }
    fields.forEach((row,i)=>{
      const {block,control}=view.rowNodes[i]
      const active=i===cursor
      const text=row.key==='more'?more?'Hide':'Show':row.key==='reset'?'Reset':label(row,values[row.key],hooks.available)
      const shown=busy&&active?'Waiting…':text
      block.classList.toggle('picked',active)
      if(control.textContent!==shown) control.textContent=shown
      control.setAttribute('aria-label',row.label+' '+shown)
      control.tabIndex=active?0:-1
      if(active) {
        control.setAttribute('aria-current','true')
        control.setAttribute('aria-describedby','op-help')
      } else {
        control.removeAttribute('aria-current')
        control.removeAttribute('aria-describedby')
      }
      if(row.key==='more') control.setAttribute('aria-expanded',String(more))
      else control.removeAttribute('aria-expanded')
    })
    const row=fields[cursor]
    const pending=busy&&row.binding
    const missing=!hooks.available(row.key+'='+values[row.key])
    const helpText=pending?'Press the new control. Escape cancels.':
      missing?'Import the matching pack in this category. Original media plays until then.':row.help
    if(view.help.textContent!==helpText) view.help.textContent=helpText
    const mode=hooks.pad()?'pad':'key'
    if(view.promptMode!==mode) {
      view.promptMode=mode
      view.prompts.replaceChildren()
      const prompts=mode==='pad'?[['D-pad','Adjust'],['A','Select'],['LB RB','Category'],['B','Back']]:
        [['↑ ↓','Move'],['← →','Adjust'],['Enter','Select'],['Tab','Category'],['Esc','Back']]
      for(const [k,action] of prompts) {
        const kbd=document.createElement('kbd')
        kbd.textContent=k
        view.prompts.append(kbd,' '+action+'   ')
      }
    }
    const activeNode=view.rowNodes[cursor]
    if(activeNode) {
      const focused=typeof document!=='undefined'?document.activeElement:null
      const lost=!focused||!view.panel.contains(focused)
      if(!root.hidden&&(fresh||rebuiltRows||focusActive||lost)) {
        activeNode.control.focus({preventScroll:true})
        activeNode.block.scrollIntoView({block:row.key==='more'&&more?'start':'nearest',inline:'nearest'})
      }
      if(!root.hidden&&(fresh||prevTab!==String(tab))) {
        view.tabs[tab]?.scrollIntoView({block:'nearest',inline:'nearest'})
      }
    }
  }
  function navigate(key:string) {
    if(busy)return
    const fields=rows(), row=fields[cursor]
    if(key==='back'||key==='pause') return hooks.close()
    if(key==='tabNext'||key==='tabPrev') return changeTab(tab+(key==='tabNext'?1:-1))
    if(key==='accept') {
      const focused=typeof document!=='undefined'?document.activeElement:null
      if(focused instanceof Element&&focused.closest('.op-back')) return hooks.close()
      if(mounted) {
        const pickedTab=mounted.tabs.findIndex(btn=>btn===focused)
        if(pickedTab>=0&&pickedTab!==tab) return changeTab(pickedTab)
      }
      return act(cursor)
    }
    if((key==='left'||key==='right')&&(row.choices||row.key==='more')) return act(cursor,key==='left'?-1:1)
    if(key==='up'||key==='down') {
      cursor=(cursor+(key==='up'?-1:1)+fields.length)%fields.length
      draw(true)
    }
  }
  return {open,draw:()=>draw(false),navigate}
}
