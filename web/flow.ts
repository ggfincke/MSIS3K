// web/flow.ts
// decide which menu page comes next & when a picked act may start, w/o touching the page or the game

import {stages,zones} from './maps.ts'

export type Page='title'|'acts'|'characters'|'loading'|'pause'|'confirm'
export type Load='loading'|'loaded'|'failed'
export type Direction='up'|'down'|'left'|'right'|'pageUp'|'pageDown'
// a global stage w/ its character, or the native code screen
export type Pick={act:number, character:number}|'code'

export interface Flow {
  page:Page
  // the highlighted item on this page
  index:number
  // a page that covers this one & returns to it
  over:''|'options'|'credits'
  act:number
  // last selectable stage played or browsed so act select returns to the same spot
  lastAct:number
  character:number
  confirm:'restart'|'quit'
  // whether the character page goes back to act select or to the title
  fromActs:boolean
  fromCode:boolean
  load:Load
  // held positions w/ all maps ready
  zones:number[]
  // the start the player asked for. it waits here until the game & its zone's art are in
  pick:Pick|null
  // a start under way can't be taken back, & neither can a zone the game has already moved on to
  starting:boolean
  // the game has started once, so the next start is short enough to go w/o a loading screen
  running:boolean
}
export type FlowEvent=
  {type:'select', index:number} | {type:'move', to:Direction} | {type:'back'} |
  {type:'ask', confirm:Flow['confirm']} | {type:'show', page:'title'|'pause', act:number} |
  {type:'load', load:Load, zones:number[]} | {type:'hold', act:number} | {type:'started', running:boolean}
export type Effect='start'|'retry'|'resume'|'restart'|'quit'|'options'|'controls'|'credits'
type Step=[Flow,Effect?]

const COUNTS={title:6,acts:stages.length,characters:4,loading:1,pause:4,confirm:2}
const PAGE_ROWS=6
const rows=zones.map((_,i)=>stages.filter(stage=>stage.zone===i+1&&stage.selectable)).filter(row=>row.length)
const modes=(act:number)=>stages[act-1]?.selectable ? stages[act-1].modes : []
const remember=(current:number,act:number)=>stages[act-1]?.selectable ? act : current

export const firstFlow=(character:number):Flow=>({
  page:'title',index:0,over:'',act:1,lastAct:1,character:modes(1).includes(character) ? character : 0,
  confirm:'restart',fromActs:false,fromCode:false,
  load:'loading',zones:[],pick:null,starting:false,running:false
})

const open=(flow:Flow,page:Page,index=0):Flow=>({...flow,page,index,over:''})

export function zoneOf(act:number) {
  const stage=stages[act-1]
  if(!stage) throw Error('Unknown stage '+act)
  return stage.zone
}

// the code screen draws over the zone the game is in, whose art is in once it runs
const ready=(flow:Flow)=>flow.load==='loaded'&&
  (flow.zones.includes(zoneOf(flow.act))||(flow.running&&flow.pick==='code'&&flow.zones.length>0))

function start(flow:Flow):Step {
  const {pick,act,character}=flow
  if(!pick||flow.starting||!modes(act).includes(character)) return [flow]
  if(pick==='code' ? !flow.fromCode||act!==1 : flow.fromCode||pick.act!==act||pick.character!==character) return [flow]
  if(!ready(flow)) return [flow]
  return [{...flow,starting:true},'start']
}

function choose(from:Flow,pick:Pick):Step {
  const lastAct=pick==='code' ? from.lastAct : remember(from.lastAct,pick.act)
  const flow={...from,lastAct,pick}
  return start(flow.running&&ready(flow) ? flow : open(flow,'loading'))
}

function selectTitle(flow:Flow,index:number):Step {
  if(index===0||index===2) {
    const allowed=modes(1), cursor=allowed.includes(flow.character) ? flow.character : allowed[0]
    return [open({...flow,act:1,fromActs:false,fromCode:index===2},'characters',cursor)]
  }
  if(index===1) return [open(flow,'acts',remember(1,flow.lastAct)-1)]
  if(index===5) return [{...flow,over:'credits'},'credits']
  return [{...flow,over:'options'},index===4 ? 'controls' : 'options']
}

function select(from:Flow,index:number):Step {
  if(!Number.isInteger(index)||index<0||index>=COUNTS[from.page]||from.over) return [from]
  const flow={...from,index}
  switch(flow.page) {
    case 'title': return selectTitle(flow,index)
    case 'acts': {
      const act=index+1, allowed=modes(act)
      if(!allowed.length) return [from]
      const cursor=allowed.includes(flow.character) ? flow.character : allowed[0]
      return [open({...flow,act,lastAct:act,fromActs:true,fromCode:false},'characters',cursor)]
    }
    case 'characters':
      if(flow.starting||!modes(flow.act).includes(index)||flow.fromCode&&flow.act!==1) return [from]
      return choose({...flow,character:index},flow.fromCode ? 'code' : {act:flow.act,character:index})
    case 'loading': return flow.load==='failed' ? [{...flow,load:'loading'},'retry'] : [flow]
    case 'pause':
      if(index===0) return [flow,'resume']
      if(index===2) return [{...flow,over:'options'},'options']
      return [open({...flow,confirm:index===1 ? 'restart' : 'quit'},'confirm')]
    case 'confirm': return index===0 ? back(flow) : [flow,flow.confirm]
  }
}

function back(flow:Flow):Step {
  if(flow.over) return [{...flow,over:''}]
  switch(flow.page) {
    case 'title': return [flow]
    case 'acts': return [open({...flow,lastAct:remember(flow.lastAct,flow.index+1)},'title',1)]
    case 'characters':
      if(flow.starting) return [flow]
      return [flow.fromActs ? open(flow,'acts',flow.act-1) : open(flow,'title',flow.fromCode ? 2 : 0)]
    case 'loading':
      if(flow.starting) return [flow]
      return [open({...flow,pick:null},'characters',flow.character)]
    case 'pause': return [flow,'resume']
    case 'confirm': return [open(flow,'pause',flow.confirm==='restart' ? 1 : 3)]
  }
}

function move(flow:Flow,to:Direction):Flow {
  if(flow.starting&&flow.page==='characters') return flow
  const delta=to==='up'||to==='left'||to==='pageUp' ? -1 : 1
  if(flow.page==='acts') {
    const row=rows.findIndex(entries=>entries.some(entry=>entry.stage===flow.index+1))
    if(row<0) return open(flow,'acts')
    const col=rows[row].findIndex(entry=>entry.stage===flow.index+1)
    const horizontal=to==='left'||to==='right'
    const paged=to==='pageUp'||to==='pageDown'
    const nextRow=paged
      ? (delta<0 ? (row===0 ? rows.length-1 : Math.max(0,row-PAGE_ROWS))
        : (row===rows.length-1 ? 0 : Math.min(rows.length-1,row+PAGE_ROWS)))
      : (row+rows.length+delta)%rows.length
    const choices=horizontal ? rows[row] : rows[nextRow]
    const at=horizontal ? (col+choices.length+delta)%choices.length : Math.min(col,choices.length-1)
    return {...flow,index:choices[at].stage-1}
  }
  const count=COUNTS[flow.page]
  const choices=flow.page==='characters' ? modes(flow.act) : Array.from({length:count},(_,i)=>i)
  if(!choices.length) return flow
  return {...flow,index:choices[(choices.indexOf(flow.index)+choices.length+delta)%choices.length]}
}

/** Take one event & return the state after it, w/ what the session has to do about it, if anything. */
export function next(flow:Flow,event:FlowEvent):Step {
  switch(event.type) {
    case 'select': return select(flow,event.index)
    case 'back': return back(flow)
    case 'move': return [move(flow,event.to)]
    case 'ask': return [open({...flow,confirm:event.confirm},'confirm')]
    case 'show': {
      // title resets its display act to 1 on quit; keep lastAct unless a real act is passed
      const lastAct=event.page==='pause'||event.act>1 ? remember(flow.lastAct,event.act) : flow.lastAct
      return [open({...flow,act:event.act,lastAct,pick:null,starting:false,fromCode:false},event.page)]
    }
    case 'load': return start({...flow,load:event.load,zones:event.zones})
    case 'hold': return [{...open(flow,'loading'),act:event.act,lastAct:remember(flow.lastAct,event.act),pick:null,starting:true}]
    case 'started': {
      const ended={...flow,pick:null,starting:false,running:event.running}
      return [flow.page==='loading' ? open(ended,'title') : ended]
    }
  }
}
