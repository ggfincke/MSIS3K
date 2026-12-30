// tools/gate/sk-frames.ts
// require the completed physical sweeps and their individual controls, never an unfinished shard directory

import {createHash} from 'node:crypto'
import {readdirSync, readFileSync, realpathSync} from 'node:fs'
import {join, resolve} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {physicalEvidenceValid, simulationProgress, skStages, withinRateTolerance} from '../capacity/capacity-rates.ts'
import {SK_RATES} from '../replay/sk-replay.ts'
import {hashFile} from '../verify/batch.ts'

const root = resolve(import.meta.dirname,'../..')
const acts = [12,...skStages.map(row=>row.stage)]
const PLAYABLE_TICKS = 30
const WARMUP_MS = 5000
// maxFrameTicks in engine/core/view.py. the runtime steps once per animation frame
const MAX_FRAME_TICKS = 4
type Json = Record<string,any>
type FrameKind = 'control' | 'warmup' | 'sustained'
type SimulationSample = Parameters<typeof simulationProgress>[0]

function read(path:string) {
  if (realpathSync(path)!==path) throw Error('Noncanonical physical receipt')
  return JSON.parse(readFileSync(path,'utf8'))
}

const isObject = (value:unknown): value is Json => typeof value==='object' && value!==null && !Array.isArray(value)
const nonnegative = (value:unknown): value is number => Number.isFinite(value) && (value as number)>=0
const count = (value:unknown): value is number => Number.isSafeInteger(value) && (value as number)>=0
const empty = (value:unknown) => Array.isArray(value) && value.length===0

// web-load uses the median to exclude dropped slots from the refresh estimate
function refreshInterval(slots:number[]) {
  const sorted = slots.toSorted((a,b)=>a-b)
  const middle = (sorted[Math.floor(sorted.length/2)]+sorted[Math.floor((sorted.length-1)/2)])/2
  const normal = slots.filter(gap=>Math.abs(gap-middle)<middle/2)
  return normal.reduce((sum,gap)=>sum+gap,0)/normal.length
}

// entry long-task summaries count tasks >= 50 ms. they start one after another before the stage is playable,
// so only the last can run past it
function checkBlocks(blocks:unknown, pickToPlayableMs:number) {
  if (!isObject(blocks) || !count(blocks.count) ||
      !nonnegative(blocks.longestMs) || !nonnegative(blocks.over50Ms))
    throw Error('Incomplete entry block metrics')
  if (blocks.count===0 ? blocks.longestMs!==0 || blocks.over50Ms!==0
      : blocks.longestMs<50 || blocks.over50Ms<blocks.longestMs-50-1e-6 ||
        blocks.over50Ms>blocks.count*(blocks.longestMs-50)+1e-6 || pickToPlayableMs<=0 ||
        blocks.over50Ms+50*blocks.count-blocks.longestMs>pickToPlayableMs+1e-6)
    throw Error('Inconsistent entry block metrics')
}

// mirror web-load's frameStats on raw rAF slot timestamps and actual callback times
function frameStats(stamps:unknown[], calls:unknown[], refreshMs:number) {
  const slots:number[] = []
  let dropped = 0, longestMs = 0, longestAtMs = 0, over25Ms = 0
  for (let i=0;i<stamps.length;i++) {
    const stamp = stamps[i], call = calls[i]
    if (!nonnegative(stamp) || !nonnegative(call) || call<stamp ||
        i && (stamp<=(stamps[i-1] as number) || call<=(calls[i-1] as number)))
      throw Error('Invalid frame timestamp')
    if (!i) continue
    const slot = stamp-(stamps[i-1] as number), gap = call-(calls[i-1] as number)
    slots.push(slot)
    dropped += Math.max(0,Math.round(slot/refreshMs)-1)
    if (gap>25) over25Ms++
    if (gap>longestMs) {
      longestMs = gap
      longestAtMs = (calls[i-1] as number)-(calls[0] as number)
    }
  }
  const frames = stamps.length
  return {
    slots, dropped, frames,
    missed: dropped,
    missedPercent: 100*dropped/(slots.length+dropped),
    longestMs, longestAtMs, over25Ms,
    spanMs: (stamps.at(-1) as number)-(stamps[0] as number),
  }
}

// slot timestamps measure missed refreshes. callback times measure actual stalls
function checkFrames(data:Json, duration:number, refreshMs:number, kind:FrameKind) {
  const {stamps,calls,frames,spanMs} = data
  if (!Array.isArray(stamps) || !Array.isArray(calls) || frames!==stamps.length || calls.length!==frames || frames<2)
    throw Error('Incomplete callback window')
  const stats = frameStats(stamps,calls,refreshMs)
  if (spanMs!==stats.spanMs || stats.spanMs<duration || stats.spanMs>duration+100 ||
      Math.abs((calls.at(-1) as number)-(calls[0] as number)-duration)>100)
    throw Error('Incomplete callback window')
  // sampleFrames exits on the first callback where both clocks reach duration
  if (frames>=3 && (stamps[frames-2] as number)-(stamps[0] as number)>=duration &&
      (calls[frames-2] as number)-(calls[0] as number)>=duration)
    throw Error('Incomplete callback window')
  if (data.longestMs!==stats.longestMs || data.longestAtMs!==stats.longestAtMs || data.over25Ms!==stats.over25Ms)
    throw Error('Inconsistent frame metrics')
  if (kind==='warmup') {
    if (data.missed!==stats.missed || data.missedPercent!==stats.missedPercent)
      throw Error('Inconsistent frame metrics')
    return
  }
  const interval = refreshInterval(stats.slots)
  if (kind==='control') {
    if (interval!==refreshMs || !withinRateTolerance(1000/interval,1000/refreshMs) ||
        data.missed!==stats.missed || data.missedPercent!==stats.missedPercent)
      throw Error('Inconsistent frame metrics')
    return
  }
  if (!isObject(data.progress) || !count(data.progress.renders) || data.progress.renders>frames)
    throw Error('Incomplete simulation measurements')
  const missedDraws = Math.max(0,frames-data.progress.renders)
  const missed = stats.dropped+missedDraws
  if (interval!==data.ownIntervalMs || !withinRateTolerance(1000/interval,1000/refreshMs) ||
      data.missedDraws!==missedDraws || data.missed!==missed ||
      data.missedPercent!==100*missed/(frames-1+stats.dropped))
    throw Error('Inconsistent frame metrics')
}

// match each completed draw to its rAF callback slot, bound local ticks/frame & derive progress directly
function checkObservation(data:Json, duration:number, warmup:boolean) {
  const {observation,progress,stamps,calls,before,after} = data
  if (!isObject(observation) || !isObject(progress) || !empty(data.handoffs) ||
      !isDeepStrictEqual(data.handoffs,observation.handoffs) ||
      observation.invalid!==false || observation.outside!==0 || observation.released!==0 ||
      observation.resets!==0 || observation.hidden!==false ||
      !nonnegative(observation.started) || !nonnegative(observation.end) || !count(observation.initialTick) ||
      observation.started>calls[0] || observation.end<calls.at(-1) ||
      calls.at(-1)-observation.started<duration || observation.initialTick!==before.tick ||
      !Array.isArray(observation.draws) || !Array.isArray(observation.ticks) ||
      observation.draws.length<2 || observation.ticks.length!==observation.draws.length)
    throw Error('Incomplete simulation measurements')
  const {started,end,draws,ticks} = observation
  let k = 0, prevK = -1, prevTick = observation.initialTick as number
  for (let j=0;j<draws.length;j++) {
    const at = draws[j], tick = ticks[j]
    if (!nonnegative(at) || at<started || at>end || (j>0 && at<=(draws[j-1] as number)) ||
        !count(tick) || tick<prevTick)
      throw Error('Invalid simulation observation')
    while (k<calls.length && calls[k]<at) k++
    if (k>=calls.length || k<=prevK || at<stamps[k])
      throw Error('Inconsistent draw and callback timing')
    if (tick-prevTick>MAX_FRAME_TICKS*(k-prevK))
      throw Error('Exceeded maximum simulation ticks per frame')
    prevK = k
    prevTick = tick
  }
  if (after.tick<prevTick || after.tick-prevTick>MAX_FRAME_TICKS*(calls.length-1-prevK))
    throw Error('Inconsistent edge simulation ticks')
  const expected = simulationProgress(observation as SimulationSample,duration)
  if (!isDeepStrictEqual(progress,expected) || expected.complete!==true || (!warmup && expected.passed!==true))
    throw Error('Inconsistent or stalled simulation')
}

function checkScene(scene:unknown, resolution:number, expected?:{zone:number, act:number}) {
  if (!isObject(scene) || scene.mode!=='play' || scene.live!==true || scene.character!==1 ||
      !count(scene.tick) || scene.canvasHeight!==resolution ||
      (expected && (scene.right!==true || scene.zone!==expected.zone || scene.act!==expected.act)))
    throw Error('Invalid physical scene')
}

function sample(run:Json, options:Json, act:number, exit:Json) {
  const {monitor,renderer,control,focus,focusChecks,displayHz} = run
  const duration = options.seconds*1000
  const data = Array.isArray(run.acts) && run.acts.length===1 ? run.acts[0] : null
  if (run.rendering!=='hardware' || !empty(run.failures) || !isObject(data) || !isObject(control) ||
      !isObject(run.loadAverage) || !isObject(data.loadAverage) ||
      !empty(data.failures) || data.act!==act || data.renderer!==renderer || displayHz!==monitor.refreshRate ||
      !nonnegative(run.refreshMs) || run.refreshMs<=0 ||
      ![monitor.pid,monitor.monitor,monitor.width,monitor.height,focusChecks].every(Number.isSafeInteger) ||
      ![monitor.window,monitor.name,monitor.connector,monitor.driver,monitor.edidSha256].every(value=>typeof value==='string') ||
      !Number.isFinite(displayHz) || !withinRateTolerance(displayHz,options.hz) || !Array.isArray(focus) ||
      ![run,data].every(({loadAverage})=>[loadAverage.start,loadAverage.end].every(n=>nonnegative(n) && n<=4)) ||
      !physicalEvidenceValid({monitor,renderer,controlMs:control.spanMs,focusChecks,
        visible:focus.length>0 && focus.every((v:unknown)=>v===true),
        controlHz:1000/run.refreshMs,controlMissedPercent:control.missedPercent})) throw Error('Incomplete physical control')
  checkFrames(control,duration,run.refreshMs,'control')
  checkScene(data.before,options.resolution)
  checkScene(data.after,options.resolution)
  // entering mushroom hill restarts hfr_tick at zero, so the destination only has to advance from there
  if (act===12) {
    const transfer = Array.isArray(data.handoffs) && data.handoffs.length===1 && isObject(data.handoffs[0]) ? data.handoffs[0] : null
    if (data.kind!=='handoff' || data.seedTick!==81 || data.hidden!==false || data.invalid!==false ||
        !transfer || transfer.status!=='resumed' ||
        data.before.zone!==6 || data.before.act!==2 || data.after.zone!==7 || data.after.act!==1 ||
        data.before.tick<PLAYABLE_TICKS || data.after.tick<1 ||
        data.after.lives!==exit.lives || data.score!==exit.score || data.emeralds!==exit.s3k_emeralds ||
        transfer.fromZone!==6 || transfer.fromMap!==2 || transfer.zone!==7 || transfer.map!==1 ||
        !count(transfer.frame) || transfer.frame<2 || !nonnegative(transfer.previousLiveMs) ||
        !nonnegative(transfer.changedMs) || !nonnegative(transfer.endMs) || transfer.changedMs<=transfer.previousLiveMs ||
        transfer.endMs<=transfer.changedMs || transfer.elapsedMs!==transfer.endMs-transfer.previousLiveMs ||
        transfer.elapsedMs<=0 || transfer.elapsedMs>=10000) throw Error('Incomplete exit measurement')
    return 0
  }
  const expected = skStages.find(row=>row.stage===act)!
  if (data.kind!=='sustained' || !isObject(data.entry) || !nonnegative(data.entry.pickToPlayableMs) ||
      !isObject(data.warmup)) throw Error('Incomplete or over-budget sustained sample')
  for (const scene of [data.warmup.before,data.warmup.after,data.before,data.after]) checkScene(scene,options.resolution,expected)
  checkBlocks(data.entry.blocks,data.entry.pickToPlayableMs)
  checkFrames(data.warmup,WARMUP_MS,run.refreshMs,'warmup')
  checkObservation(data.warmup,WARMUP_MS,true)
  checkFrames(data,duration,run.refreshMs,'sustained')
  checkObservation(data,duration,false)
  if (data.missedPercent>1 || data.tickResets!==0 ||
      data.ticksPerSecond!==1000*data.progress.ticks/data.progress.spanMs ||
      data.warmup.before.tick<PLAYABLE_TICKS || data.before.tick!==data.warmup.after.tick ||
      data.warmup.observation.started+1e-6<data.entry.pickToPlayableMs ||
      data.observation.started<data.warmup.observation.end ||
      data.stamps[0]<=data.warmup.stamps.at(-1) || data.calls[0]<=data.warmup.calls.at(-1))
    throw Error('Incomplete or over-budget sustained sample')
  return data.missedPercent as number
}

export async function physicalSweeps(folder:string,exportDir:string,archive:string) {
  const receipt = await hashFile(join(exportDir,'receipt.json'))
  const exitTape = read(join(root,'zones/multi/tapes/lbz2-ending-into-mhz1.json'))
  const reports:Record<number,string> = {}
  for (const hz of SK_RATES) {
    const dir = join(folder,String(hz))
    const files = readdirSync(dir).filter(file=>/^frames-.*\.json$/.test(file))
    if (files.length!==1) throw Error('Expected one completed frame sweep at '+hz)
    const path = join(dir,files[0])
    const report = read(path)
    if (!isObject(report)) throw Error('Incomplete or unrelated physical sweep at '+hz)
    const {kind,options,node,started,sweep,runs,verdicts,passed} = report
    const side = isObject(options) && Array.isArray(options.sides) && options.sides.length===1 ? options.sides[0] : null
    if (kind!=='frames' || passed!==true || typeof started!=='string' || !Number.isFinite(Date.parse(started)) ||
        node!==process.version || !isObject(options) || options.frames!==true || options.headed!==true || options.warmRuns!==0 ||
        ![720,1080,1440,2160].includes(options.resolution) ||
        options.hz!==hz || options.cpuSlowdown!==1 || !Number.isSafeInteger(options.runs) || options.runs<5 ||
        !Number.isSafeInteger(options.seconds) || options.seconds<60 || !isObject(side) ||
        typeof side.label!=='string' || !side.label || !Array.isArray(side.stages) || !acts.every(act=>side.stages.includes(act)) ||
        side.receiptSha256!==receipt || side.archive!=='archives/'+archive+'.sb3' ||
        !isDeepStrictEqual(options.acts,acts) || !Array.isArray(runs) || runs.length!==options.runs*acts.length ||
        !isDeepStrictEqual(verdicts,acts.map(act=>({side:side.label,act,verdict:'pass'}))))
      throw Error('Incomplete or unrelated physical sweep at '+hz)
    const hash = createHash('sha256').update(JSON.stringify({options,node,skStages,exitTape}))
    for (const name of ['web-load.ts','capacity-rates.ts','capacity-hfr.ts']) hash.update(readFileSync(join(root,'tools/capacity',name)))
    if (hash.digest('hex')!==sweep) throw Error('Stale frame sweep at '+hz)
    for (const [index,act] of acts.entries()) {
      const missed:number[] = []
      for (let trial=0;trial<options.runs;trial++) {
        const i = trial*acts.length+index, run = runs[i]
        const shard = read(join(dir,'frame-shards',i+1+'.json'))
        if (!isObject(run) || !isObject(run.monitor) || !isObject(runs[0]) || !isObject(runs[0].monitor))
          throw Error('Missing or substituted frame shard')
        // each shard opens a new browser on the same physical output
        const monitor = {...runs[0].monitor,pid:run.monitor.pid,window:run.monitor.window}
        if (!isDeepStrictEqual(shard,{sweep,started,run}) || run.act!==act || run.trial!==trial+1 ||
            run.side!==side.label || run.renderer!==runs[0].renderer || run.displayHz!==runs[0].displayHz ||
            !isDeepStrictEqual(run.monitor,monitor)) throw Error('Missing or substituted frame shard')
        missed.push(sample(run,options,act,exitTape.expect['2900']))
      }
      missed.sort((a,b)=>a-b)
      const middle = Math.floor(missed.length/2)
      if ((missed[middle]+missed[Math.floor((missed.length-1)/2)])/2>0.5) throw Error('Over-budget frame median')
    }
    reports[hz] = await hashFile(path)
  }
  return reports
}
