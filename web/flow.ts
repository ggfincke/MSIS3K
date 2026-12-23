// web/flow.ts
// decide which menu page comes next & when a picked act may start, w/o touching the page or the game

export type Page='title'|'acts'|'characters'|'loading'|'pause'|'confirm'
export type Load='loading'|'loaded'|'failed'
export type Direction='up'|'down'|'left'|'right'
// an act (1 to 12) w/ its character, or the native code screen
export type Pick={act:number, character:number}|'code'

export interface Flow {
  page:Page
  // the highlighted item on this page
  index:number
  // a page that covers this one & returns to it
  over:''|'options'|'credits'
  act:number
  character:number
  confirm:'restart'|'quit'
  // whether the character page goes back to act select or to the title
  fromActs:boolean
  load:Load
  // the zones whose art is in, 1 to 6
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

const COUNTS={title:6,acts:12,characters:4,loading:1,pause:4,confirm:2}

export const firstFlow=(character:number):Flow=>({
  page:'title',index:0,over:'',act:1,character,confirm:'restart',fromActs:false,
  load:'loading',zones:[],pick:null,starting:false,running:false
})

const open=(flow:Flow,page:Page,index=0):Flow=>({...flow,page,index,over:''})

export const zoneOf=(act:number)=>Math.ceil(act/2)

// the code screen draws over the zone the game is in, whose art is in once it runs
const ready=(flow:Flow)=>flow.load==='loaded'&&
  (flow.zones.includes(zoneOf(flow.act))||(flow.running&&flow.pick==='code'))

function start(flow:Flow):Step {
  if(!flow.pick||flow.starting||!ready(flow)) return [flow]
  return [{...flow,starting:true},'start']
}

function choose(from:Flow,pick:Pick):Step {
  const flow={...from,pick}
  return start(flow.running&&ready(flow) ? flow : open(flow,'loading'))
}

function selectTitle(flow:Flow,index:number):Step {
  if(index===0) return [open({...flow,act:1,fromActs:false},'characters',flow.character)]
  if(index===1) return [open(flow,'acts')]
  if(index===2) return choose({...flow,act:1},'code')
  if(index===5) return [{...flow,over:'credits'},'credits']
  return [{...flow,over:'options'},index===4 ? 'controls' : 'options']
}

function select(from:Flow,index:number):Step {
  const flow={...from,index}
  switch(flow.page) {
    case 'title': return selectTitle(flow,index)
    case 'acts': return [open({...flow,act:index+1,fromActs:true},'characters',flow.character)]
    case 'characters': return choose({...flow,character:index},{act:flow.act,character:index})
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
    case 'acts': return [open(flow,'title',1)]
    case 'characters': return [flow.fromActs ? open(flow,'acts',flow.act-1) : open(flow,'title')]
    case 'loading':
      if(flow.starting) return [flow]
      return [flow.pick==='code' ? open({...flow,pick:null},'title',2) : open({...flow,pick:null},'characters',flow.character)]
    case 'pause': return [flow,'resume']
    case 'confirm': return [open(flow,'pause',flow.confirm==='restart' ? 1 : 3)]
  }
}

function move(flow:Flow,to:Direction):Flow {
  // the act page is a grid of two acts per zone
  if(flow.page==='acts'&&(to==='left'||to==='right')) return {...flow,index:flow.index^1}
  const count=COUNTS[flow.page], step=flow.page==='acts' ? 2 : 1
  const delta=to==='up' ? -step : to==='down' ? step : to==='left' ? -1 : 1
  return {...flow,index:(flow.index+count+delta)%count}
}

/** Take one event & return the state after it, w/ what the session has to do about it, if anything. */
export function next(flow:Flow,event:FlowEvent):Step {
  switch(event.type) {
    case 'select': return select(flow,event.index)
    case 'back': return back(flow)
    case 'move': return [move(flow,event.to)]
    case 'ask': return [open({...flow,confirm:event.confirm},'confirm')]
    case 'show': return [open({...flow,act:event.act},event.page)]
    case 'load': return start({...flow,load:event.load,zones:event.zones})
    case 'hold': return [{...open(flow,'loading'),act:event.act,starting:true}]
    case 'started': {
      const ended={...flow,pick:null,starting:false,running:event.running}
      return [flow.page==='loading' ? open(ended,'title') : ended]
    }
  }
}
