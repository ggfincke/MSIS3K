// web/runtime-patches.ts
// cut the script work turbowarp repeats every frame, w/o changing what runs or in which order

type Visit = (script:any, target:any)=>void

const BROADCAST = 'event_whenbroadcastreceived', NAME = 'BROADCAST_OPTION'

// * the patch sits on the runtime instance, so its prototype keeps turbowarp's own walk over every receiver
function visitEvery(runtime:any, visit:Visit, target?:any) {
  Object.getPrototypeOf(runtime).allScriptsByOpcodeDo.call(runtime,BROADCAST,visit,target)
}

// one sprite's receivers by broadcast name, which its clones share
// * kept on turbowarp's own script list, so whatever resets that list drops this too
function receiversOf(runtime:any, target:any):Map<string,any[]> {
  const {scripts}=target.blocks._cache
  if(!scripts[BROADCAST]) visitEvery(runtime,()=>{},target)
  return scripts[BROADCAST].byName??=Map.groupBy(scripts[BROADCAST],(script:any)=>script.fieldsOfInputs[NAME].value)
}

// * targets are read live & backwards as turbowarp does, since bringing a sprite to the front reorders them
function visitReceivers(runtime:any, name:string, visit:Visit) {
  const targets=runtime.executableTargets
  for(let i=targets.length-1;i>=0;i--) {
    const target=targets[i], scripts=receiversOf(runtime,target).get(name)
    if(scripts) for(const script of scripts) visit(script,target)
  }
}

// both walks' scripts & targets for one name, turbowarp's own first
function compareWalks(runtime:any, name:string) {
  const every:any[]=[], found:any[]=[]
  visitEvery(runtime,(script,target)=>{if(script.fieldsOfInputs[NAME].value===name) every.push(script,target)})
  visitReceivers(runtime,name,(script,target)=>found.push(script,target))
  return {receivers:every.length/2,same:every.length===found.length&&every.every((item,i)=>item===found[i])}
}

// adding ?check-receivers to the address compares the two walks on every broadcast & counts them in receiverCheck
function checkedVisit() {
  const counts={calls:0,receivers:0,differences:0}
  Object.assign(window,{receiverCheck:counts})
  return (runtime:any, name:string, visit:Visit)=>{
    const {receivers,same}=compareWalks(runtime,name)
    counts.calls++
    counts.receivers+=receivers
    if(!same) {
      counts.differences++
      console.error('The scripts that receive '+name+' were found in another order.')
    }
    visitReceivers(runtime,name,visit)
  }
}

/**
 * Start a broadcast's receivers without testing every other receiver's name.
 *
 * Only startHats knows the name & only allScriptsByOpcodeDo walks the scripts, so the first leaves a note for the second.
 * startHats uppercases the name in place, so the note is its whole fields object. Everything else stays turbowarp's.
 */
function indexBroadcasts(runtime:any) {
  const {startHats,allScriptsByOpcodeDo}=runtime
  const visitNamed=new URLSearchParams(location.search).has('check-receivers')?checkedVisit():visitReceivers
  let noted:any=null
  runtime.startHats=(opcode:string, fields:any, target:any)=>{
    noted=opcode===BROADCAST&&!target?fields:null
    try {return startHats.call(runtime,opcode,fields,target)}
    finally {noted=null}
  }
  function works():boolean {
    // no walk happens here, it only shows that startHats still asks for one w/ the name uppercased
    let asked=''
    runtime.allScriptsByOpcodeDo=()=>{asked=noted?.[NAME]}
    runtime.startHats(BROADCAST,{[NAME]:'probe'})
    const names=new Set<string>()
    visitEvery(runtime,script=>names.add(script.fieldsOfInputs[NAME].value))
    return asked==='PROBE'&&names.size>0&&[...names].every(name=>compareWalks(runtime,name).same)
  }
  let working=false
  try {working=works()} catch {}
  if(!working) {
    delete runtime.startHats
    delete runtime.allScriptsByOpcodeDo
    console.warn('The script runtime changed, so every broadcast checks every receiver again.')
    return
  }
  runtime.allScriptsByOpcodeDo=(opcode:string, visit:Visit, target:any)=>{
    const name=noted?.[NAME]
    if(name===undefined) allScriptsByOpcodeDo.call(runtime,opcode,visit,target)
    else visitNamed(runtime,name,visit)
  }
}

/**
 * Ask for the redraw that a frame w/o a tick leaves out while Smooth motion is off.
 *
 * Turbowarp repeats every script for up to 12.5 ms until something asks for a redraw, & such a frame draws nothing.
 * The clock numbers each frame it runs, so a new number w/ no ticks means this pass was one of those.
 */
function endIdleFrames(runtime:any) {
  const {sequencer}=runtime, {timer}=sequencer, stage=runtime.getTargetForStage()
  const [smooth,ticks,frame]=['hfr_smooth','hfr_frame_ticks','hfr_frame'].map(name=>stage.lookupVariableByNameAndType(name,''))
  if(!smooth||!ticks||!frame||!timer?.start||!timer.timeElapsed) {
    console.warn('The frame clock changed, so frames without a tick repeat their scripts with Smooth motion off.')
    return
  }
  let last=0
  sequencer.timer={
    start() {
      last=frame.value
      timer.start()
    },
    // the sequencer reads the time before each pass, then whether a redraw was asked for
    // * a zone entry sets the number back to 0, & its loading passes have to go on
    timeElapsed() {
      if(!+smooth.value&&!+ticks.value&&+frame.value&&frame.value!==last) runtime.requestRedraw()
      return timer.timeElapsed()
    },
  }
}

/** Patch the runtime of a loaded project. */
export function patchRuntime(vm:any) {
  indexBroadcasts(vm.runtime)
  endIdleFrames(vm.runtime)
}
