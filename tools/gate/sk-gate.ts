// tools/gate/sk-gate.ts
// replay the scoped campaign against certified local archives, resuming only revalidated work

import {spawn, type ChildProcess} from 'node:child_process'
import {randomUUID} from 'node:crypto'
import {
  closeSync, createReadStream, existsSync, fstatSync, fsyncSync, ftruncateSync, linkSync, lstatSync, mkdirSync, openSync,
  readdirSync, readFileSync, readlinkSync, realpathSync, renameSync, symlinkSync, unlinkSync, writeFileSync, writeSync, type Stats,
} from 'node:fs'
import {constants} from 'node:os'
import {basename, join, resolve} from 'node:path'
import {isDeepStrictEqual, parseArgs} from 'node:util'
import {readPointer} from '../core/archives.mjs'
import {toolkit} from '../core/toolkit-root.mjs'
import {assertSkEvidence, SK_ZONES, type SkEvidence} from '../replay/sk-replay.ts'
import {normalizeTape, OBSERVE_OUT_VERSION} from '../replay/tape.mjs'
import {atomic, batchDir, digest, hashFile} from '../verify/batch.ts'
import {artifactDigest, canReuseCase} from '../verify/case-proof.ts'
import {admit, candidateRoot, checkDescriptor, limitBudget, preflight, SK_RUNTIME} from '../verify/entry.ts'
import {skInputs, SK_PLAYER} from '../verify/sk-inputs.ts'
import {inspectBuild} from './archive-reuse.ts'
import {buildEnvironmentIdentity, DEADLINE_EXIT_CODE, probeBrowserRendererIdentity, rendererFingerprintOf, sameRendererFingerprint, type GateEnvironmentIdentity} from './checkpoints.ts'
import {checkSamples, controlPaths, readControls, splitControls} from './sk-controls.ts'
import {checkDiagnostic} from './sk-diagnostics.ts'
import {physicalSweeps} from './sk-frames.ts'
import {campaigns, checkEndingLayout, checkOutcome, rates, readRoute, selectRoutes} from './sk-routes.ts'

const root = resolve(import.meta.dirname,'../..')
const multi = join(root,'zones/multi')
const UUID4 = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const CHILD_RESERVE_MS = 5000
const hash = (data:unknown) => digest(JSON.stringify(data))
const isRecord = (value:unknown): value is Record<string,any> =>
  typeof value==='object' && value!==null && !Array.isArray(value)
const reason = (error:unknown) => error instanceof Error ? error.message : String(error)

export class BudgetExceededError extends Error {
  readonly exitCode = DEADLINE_EXIT_CODE
  constructor(phase:string, remainingMs:number, batch?:string) {
    const suffix = batch ? '; resume with --batch '+batch+' --resume' : ''
    super('&K gate time budget reached before '+phase+' ('+Math.max(0,remainingMs)+' ms left)'+suffix)
  }
}

class ChildExitError extends Error {
  readonly exitCode:number
  constructor(phase:string, exitCode:number) {
    super('&K gate child failed during '+phase+' (exit '+exitCode+')')
    this.exitCode = exitCode
  }
}

export function parseDeadline(raw = process.env.MSIS3_DEADLINE_MS):number {
  if (!raw || !/^\d+$/.test(raw.trim()))
    throw Error('Missing or invalid MSIS3_DEADLINE_MS workload deadline')
  const ms = Number(raw.trim())
  if (!Number.isSafeInteger(ms) || ms<=0)
    throw Error('Missing or invalid MSIS3_DEADLINE_MS workload deadline')
  return ms
}

export function checkBudget(phase:string, reserveMs = 0, batch?:string, now = Date.now()):number {
  const remaining = parseDeadline()-now
  if (remaining<=reserveMs) throw new BudgetExceededError(phase,remaining,batch)
  return remaining
}

export function diffInputs(saved:unknown, current:unknown):string[] {
  if (saved!==undefined) saved = JSON.parse(JSON.stringify(saved))
  const right = JSON.parse(JSON.stringify(current))
  if (isDeepStrictEqual(saved,right)) return []
  if (!isRecord(saved) || !isRecord(right)) return ['scope']
  const keys = [...new Set([...Object.keys(saved),...Object.keys(right)])].sort()
  return keys.filter(key=>!isDeepStrictEqual(saved[key],right[key]))
}

function read(path:string, label = 'evidence') {
  if (!existsSync(path)) throw Error('Missing '+label+': '+path)
  if (realpathSync(path)!==path) throw Error('Noncanonical '+label+': '+path)
  try {
    return JSON.parse(readFileSync(path,'utf8'))
  } catch (error) {
    throw Error('Unreadable '+label+' ('+path+'): '+reason(error))
  }
}

// observe-engine writes compact JSON with the tick array last. a long route can exceed
// v8's single-string limit, so parse batches at the boundary between complete tick objects
export async function readEvidence(path:string):Promise<SkEvidence> {
  if (!existsSync(path)) throw Error('Missing replay evidence: '+path)
  if (realpathSync(path)!==path) throw Error('Noncanonical replay evidence: '+path)
  const marker = ',"ticks":['
  let buffer = '', evidence:SkEvidence|undefined
  try {
    for await (const chunk of createReadStream(path,{encoding:'utf8',highWaterMark:4*1024*1024})) {
      const start = Math.max(0,buffer.length-marker.length)
      buffer += chunk
      if (!evidence) {
        const index = buffer.indexOf(marker,start)
        if (index<0) continue
        evidence = {...JSON.parse(buffer.slice(0,index)+'}'),ticks:[]}
        buffer = buffer.slice(index+marker.length)
      }
      const end = buffer.lastIndexOf('},{"tick":')
      if (end<0) continue
      for (const row of JSON.parse('['+buffer.slice(0,end+1)+']')) evidence!.ticks.push(row)
      buffer = buffer.slice(end+2)
    }
    if (!evidence || !buffer.endsWith(']}\n')) throw Error('Missing or truncated replay evidence: '+path)
    for (const row of JSON.parse('['+buffer.slice(0,-3)+']')) evidence.ticks.push(row)
    return evidence
  } catch (error) {
    if (error instanceof Error && error.message.startsWith('Missing or truncated replay evidence')) throw error
    throw Error('Unreadable replay evidence ('+path+'): '+reason(error))
  }
}

const activeChildren = new Set<ChildProcess>()
let signalsInstalled = false
function killGroup(child:ChildProcess, signal:NodeJS.Signals) {
  if (child.pid) try { process.kill(-child.pid,signal) } catch {}
}
function ensureChildCleanup() {
  if (signalsInstalled) return
  signalsInstalled = true
  process.on('exit',()=>{ for (const child of activeChildren) killGroup(child,'SIGKILL') })
  for (const signal of ['SIGINT','SIGTERM','SIGHUP'] as const) {
    process.on(signal,()=>{
      for (const child of activeChildren) killGroup(child,'SIGTERM')
      process.exit(128+constants.signals[signal])
    })
  }
}

// bound every child process group directly to MSIS3_DEADLINE_MS so a narrowed budget cannot overrun silently
export async function runBoundedTool(script:string, args:string[], phase:string, batch?:string) {
  const remaining = checkBudget(phase,CHILD_RESERVE_MS,batch)
  ensureChildCleanup()
  return new Promise<void>((resolveDone,reject)=>{
    const child = spawn(process.execPath,[script,...args],{stdio:'inherit',detached:true})
    activeChildren.add(child)
    let timedOut = false, settled = false
    let killTimer:NodeJS.Timeout|undefined
    const done = (error?:Error)=>{
      if (settled) return
      settled = true
      clearTimeout(timer)
      clearTimeout(killTimer)
      activeChildren.delete(child)
      if (error) reject(error)
      else resolveDone()
    }
    const timer = setTimeout(()=>{
      timedOut = true
      killGroup(child,'SIGTERM')
      killTimer = setTimeout(()=>killGroup(child,'SIGKILL'),5000)
      killTimer.unref()
    },remaining)
    child.once('error',error=>{
      const left = parseDeadline()-Date.now()
      if (timedOut || left<=0) done(new BudgetExceededError(phase,left,batch))
      else done(error)
    })
    child.once('close',(code,signal)=>{
      const left = parseDeadline()-Date.now()
      if (timedOut || code===DEADLINE_EXIT_CODE || left<=0) {
        // the leader may exit on term while a descendant ignores it
        killGroup(child,'SIGKILL')
        done(new BudgetExceededError(phase,left,batch))
        return
      }
      if (code===0) { done(); return }
      const exitCode = code ?? (signal ? 128+constants.signals[signal] : 1)
      done(new ChildExitError(phase,exitCode))
    })
  })
}

function options(args:string[]) {
  let values:Record<string,string|boolean|undefined>, tokens:Array<{kind:string,name?:string}>
  try {
    ;({values,tokens} = parseArgs({args,tokens:true,options:{
      campaign:{type:'string'},routes:{type:'string'},diagnostics:{type:'string'},gl:{type:'string'},
      batch:{type:'string'},resume:{type:'boolean'},out:{type:'string'},minutes:{type:'string'},
      export:{type:'string'},offline:{type:'string'},frames:{type:'string'},physical:{type:'string'},
    }}))
  } catch (error) {
    throw Error('Invalid &K gate arguments: '+reason(error))
  }
  const names = tokens.filter(t=>t.kind==='option').map(t=>t.name)
  if (new Set(names).size!==names.length || values.campaign!=='sk') throw Error('Specify --campaign sk once')
  for (const name of ['out','export','offline','frames','physical']) {
    if (values[name]!==undefined && !String(values[name]).trim()) throw Error('Empty --'+name)
  }
  const ids = selectRoutes(values.routes as string|undefined,values.diagnostics as string|undefined)
  const diagnostic = values.diagnostics!==undefined
  const minutes = Number(values.minutes ?? 30)
  const gl = (values.gl as string|undefined) ?? 'gl-egl'
  if (!Number.isSafeInteger(minutes) || minutes<1 || minutes>30 || !['swiftshader','gl-egl'].includes(gl))
    throw Error('Expected 1..30 minutes and gl-egl or swiftshader')
  const out = resolve((values.out as string|undefined) ?? join(root,'output/verification'))
  const batch = (values.batch as string|undefined) ?? 'sk-'+hash(ids).slice(0,12)
  if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,69}$/.test(batch)) throw Error('Invalid &K batch')
  const paths = {
    export:values.export ? resolve(values.export as string) : undefined,
    offline:values.offline ? resolve(values.offline as string) : undefined,
    frames:values.frames ? resolve(values.frames as string) : undefined,
  }
  if (diagnostic && Object.values(paths).some(value=>value!==undefined)) throw Error('Diagnostics accept only replay inputs')
  const streams = controlPaths(ids,resolve((values.physical as string|undefined) ?? join(root,'zones/mushroom-hill/inputs')))
  if (values.physical!==undefined && (!values.physical || !streams.length)) throw Error('Unexpected physical input directory')
  return {ids,diagnostic,minutes,gl,out,batch,paths,streams,resume:!!values.resume}
}

type Options = ReturnType<typeof options>
export type Job = {route:ReturnType<typeof readRoute>,rate:number,archive:{path:string,sha256:string},identity:string,
  controls?:ReturnType<typeof readControls>}

async function inputs({ids,diagnostic,paths,gl,streams}:Options) {
  const routes = ids.map(readRoute)
  const controls = streams.map(readControls)
  if (new Set(routes.map(row=>row.sha256)).size!==routes.length) throw Error('Substituted route bytes')
  const {readIdentity} = await import('../core/toolkit.mjs')
  const env = await buildEnvironmentIdentity({rootDir:root,toolkitDir:toolkit,toolkit:await readIdentity()})
  const browser = await hashFile(env.browser.executable!)
  const sk = await skInputs(SK_RUNTIME,'gate',paths)
  const sources:Record<string,string> = {}
  for (const path of ['tools/core','tools/gate','tools/replay','tools/verify','tools/play','tools/capacity','web','zones/multi/manifest.json'])
    sources[path] = await artifactDigest(join(root,path))
  const placements:Record<string,string> = {}
  for (const zone of SK_ZONES.slice(0,4)) for (const act of [1,2]) {
    for (const file of ['objects.json','rings.json']) {
      const rel = 'reference/'+zone+'/decoded/act'+act+'/'+file
      placements[rel] = await hashFile(join(root,rel))
    }
  }
  const released = !candidateRoot()
  const build = await inspectBuild('multi',['turbowarp','turbowarp-hfr'],{released})
  if (!build.certified || build.missing.length) throw Error('Missing or stale multi build or certification')
  const archive = async (id:string) => {
    const {path,pointer,pointerSha256} = await readPointer(multi,id)
    return {path,sha256:pointer.sha256,pointerSha256}
  }
  const fixed = await archive('turbowarp'), hfr = await archive('turbowarp-hfr')
  if (fixed.sha256===hfr.sha256 || !diagnostic && sk.archive!==hfr.sha256) throw Error('Wrong campaign archive')
  const certification = await hashFile(join(multi,'evidence/latest-certification.json'))
  const physical = diagnostic ? null : await physicalSweeps(paths.frames!,paths.export!,hfr.sha256)
  // cases.ts always runs the default playwright browser, even for a custom observe channel
  const playerBrowser = !diagnostic && env.browser.channel
    ? probeBrowserRendererIdentity(toolkit,{...process.env,OBSERVE_BROWSER_CHANNEL:''}) : env.browser
  const player = diagnostic ? null : {paths,web:await artifactDigest(paths.export!,true),
    offline:await artifactDigest(paths.offline!),receipt:await hashFile(paths.offline!+'.receipt.json'),
    browser:playerBrowser,binary:playerBrowser===env.browser ? browser : await hashFile(playerBrowser.executable!)}
  return {campaign:'sk',diagnostic,gl,rates,routes,controls,fixed,hfr,certification,sk,env,browser,sources,placements,physical,player}
}

function observation(dir:string,{controls,route,rate}:Job) {
  const original = read(route.path,'route tape '+route.id)
  const source = {path:route.path,tape:original,sha256:route.sha256}
  if (!route.id.startsWith('mushroom-hill/super-')) {
    if (controls) throw Error('Unexpected physical input for '+route.id)
    return source
  }
  const {setup,pairs} = splitControls(route.id,original)
  if (rate===60 && !controls) return {...source,setup,pairs}
  if (!controls || controls.id!==route.id || controls.rate!==rate ||
      digest(readFileSync(route.path))!==route.sha256 || !isDeepStrictEqual(readControls(controls),controls))
    throw Error('Changed setup or physical input for '+route.id)
  return {path:join(dir,'setup.json'),tape:setup,sha256:digest(JSON.stringify(setup,null,2)+'\n'),
    setup,pairs:controls.pairs}
}

function checkLength(evidence:SkEvidence, run:Record<string,any>, {route,rate}:Job) {
  // tape time includes load steps, but not idle display frames. only 50 hz can finish a second slot
  const complete = evidence.stop?.tapeTick===run.lastTick && (rate===60 || run.frames===evidence.frames.length)
  if (!complete || !Number.isSafeInteger(run.lastTick) || run.lastTick<route.ticks ||
      run.lastTick>route.ticks+(rate===50?1:0))
    throw Error('Replay length differs for '+route.id+' at '+rate+' Hz (expected '+route.ticks+
      ' tape ticks, reported '+run.lastTick+', last observed '+evidence.stop?.tapeTick+')')
}

function matchesObserveIdentity(observed:unknown, env:GateEnvironmentIdentity) {
  if (!isRecord(observed) || !isRecord(observed.browser)) return false
  return sameRendererFingerprint(observed.renderer,rendererFingerprintOf(env.browser)) &&
    isDeepStrictEqual(observed.toolkit,env.toolkit) &&
    observed.browser.channel===(env.browser.channel ?? 'chromium') &&
    observed.browser.version===env.browser.version
}

export async function proof(dir:string, job:Job, env:GateEnvironmentIdentity) {
  const {route,rate,archive,controls} = job
  const source = observation(dir,job)
  const report = read(join(dir,'observe.json'),'observe report for '+route.id+' at '+rate+' Hz')
  const summary = isRecord(report) && isRecord(report.summary) ? report.summary : null
  const run = summary && Array.isArray(summary.runs) && summary.runs.length===1 && isRecord(summary.runs[0])
    ? summary.runs[0] : null
  const evidence = await readEvidence(join(dir,'ticks.json'))
  const assertions:Record<string,object> = source.tape.expect ?? {}
  const checks = Object.values(assertions).reduce((sum,fields)=>sum+Object.keys(fields).length,0)
  const verify = rate===60 && !campaigns.includes(route.id)
  const expected = verify ? {checked:[checks],mismatches:[]} : Object.keys(assertions).length ? {skipped:true} : undefined
  if (!summary || !run || report.version!==OBSERVE_OUT_VERSION || summary.externalRequests!==0 ||
      summary.compareTape!==undefined || summary.identical!==undefined || !matchesObserveIdentity(summary.identity,env) ||
      run.sha256!==archive.sha256 || run.path!==archive.path || run.storageSeed!==null ||
      typeof run.traceSha256!=='string' || !/^[0-9a-f]{64}$/.test(run.traceSha256) ||
      summary.tape!==source.path || summary.ticks!==route.ticks || !isDeepStrictEqual(report.tape,source.tape) ||
      await hashFile(source.path)!==source.sha256 ||
      (rate===60 ? run.clock!=='real' || run.ticksPerStep!==1 : run.clock!=='tick' || run.refresh!==rate || run.jitter!==null) ||
      !isRecord(evidence.route) || evidence.route.id!==route.id || evidence.route.campaign!==true ||
      evidence.refresh!==rate || evidence.archiveSha256!==archive.sha256 ||
      evidence.tapeSha256!==source.sha256 || evidence.inputSha256!==controls?.sha256)
    throw Error('Unbound replay evidence for '+route.id+' at '+rate+' Hz')
  if (!isDeepStrictEqual(summary.expect,expected) || verify && !checks)
    throw Error('Failed or incomplete tape expectations for '+route.id+' at '+rate+' Hz')
  const input = normalizeTape(source.tape)
  try {
    assertSkEvidence(evidence,false,{
      archiveSha256:archive.sha256,tapeSha256:source.sha256,inputSha256:controls?.sha256 ?? null,
      events:input.events,tapeTicks:input.ticks,
    })
  } catch (error) {
    throw Error('Invalid tick evidence for '+route.id+' at '+rate+' Hz: '+reason(error))
  }
  checkLength(evidence,run,job)
  checkEndingLayout(evidence)
  if ('pairs' in source) checkSamples(evidence,source.pairs,source.setup)
  if (rate===50 && !evidence.ticks.some(row=>row.slot===2) ||
      rate>60 && !evidence.frames.some(row=>row.due===0)) throw Error('Missing multi-tick or idle frames')
  const result = campaigns.includes(route.id) ? checkOutcome(evidence) : checkDiagnostic(evidence,input.events)
  return {identity:hash(job),evidence:await artifactDigest(dir),result}
}

export async function verifySavedReplay(dir:string, file:string, job:Job, env:GateEnvironmentIdentity) {
  const label = job.route.id+' at '+job.rate+' Hz'
  let saved:unknown
  try { saved = read(file,'saved replay receipt for '+label) } catch (error) {
    throw Error('Invalid saved replay '+label+': '+reason(error))
  }
  if (!isRecord(saved) || typeof saved.attempt!=='string' || !UUID4.test(saved.attempt))
    throw Error('Invalid saved replay '+label+': malformed receipt or attempt id')
  let checked:Awaited<ReturnType<typeof proof>>
  try { checked = await proof(join(dir,saved.attempt),job,env) } catch (error) {
    throw Error('Invalid saved replay '+label+': '+reason(error))
  }
  if (!isDeepStrictEqual(saved,{attempt:saved.attempt,...checked}))
    throw Error('Invalid saved replay '+label+': saved receipt differs from verified evidence')
  return saved as {attempt:string,identity:string,evidence:string,result:unknown}
}

async function replay(dir:string, job:Job, env:GateEnvironmentIdentity, resume:boolean, batch:string) {
  const {route,archive,rate} = job
  const phase = route.id+'@'+rate
  const file = join(dir,hash(job)+'.json')
  if (resume && existsSync(file)) {
    checkBudget('revalidating '+phase,0,batch)
    const receipt = await verifySavedReplay(dir,file,job,env)
    checkBudget('accepting saved '+phase,0,batch)
    return receipt
  }
  checkBudget(phase,CHILD_RESERVE_MS,batch)
  const attempt = randomUUID(), folder = join(dir,attempt)
  runFs(phase,batch,'create replay folder',()=>mkdirSync(folder))
  const source = observation(folder,job)
  if (job.controls) runFs(phase,batch,'write replay setup',()=>atomic(source.path,source.tape))
  await runBoundedTool(join(root,'tools/replay/observe.mjs'),['--zone','multi','--artifact',archive.path,
    '--tape',source.path,'--sk-route',route.id,'--sk-evidence',join(folder,'ticks.json'),
    ...job.controls?['--sk-input',job.controls.path]:[],
    '--out',join(folder,'observe.json'),'--trace-cache','off','--traces','none',
    '--expect',rate===60 && !campaigns.includes(route.id)?'on':'off',...rate===60?[]:['--refresh',String(rate)]],phase,batch)
  checkBudget('verifying '+phase,0,batch)
  const receipt = {attempt,...await proof(folder,job,env)}
  checkBudget('saving '+phase,0,batch)
  runFs('saving '+phase,batch,'save replay receipt',()=>atomic(file,receipt))
  checkBudget('saving '+phase,0,batch)
  return receipt
}

type GateInputs = Awaited<ReturnType<typeof inputs>>

async function verifyPlayerReceipts(dir:string, gate:GateInputs) {
  const {player,gl,env} = gate
  if (!player) throw Error('Missing player inputs')
  const binding = {archive:gate.hfr.sha256,prototype:false,gl,exportDir:player.paths.export!,offlineHtml:player.paths.offline!}
  const args = ['--gl',gl,'--export',binding.exportDir,'--offline',binding.offlineHtml,'--campaign','sk']
  const scope = read(join(dir,'scope.json'),'player scope')
  const progress = read(join(dir,'progress.json'),'player progress')
  if (!isRecord(scope) || scope.suite!=='player' || !isDeepStrictEqual(scope.args,args) ||
      !Array.isArray(scope.selected) || !isDeepStrictEqual(scope.selected.toSorted(),SK_PLAYER.toSorted()) ||
      !isRecord(progress) || progress.batch!==basename(dir) || progress.action!=='player' ||
      typeof progress.attempt!=='string' || !UUID4.test(progress.attempt) || !isRecord(progress.acknowledged) ||
      progress.step!=='complete' || !isDeepStrictEqual(progress.remaining,[]) ||
      !Array.isArray(progress.passed) || !Array.isArray(progress.reused) ||
      !isDeepStrictEqual([...progress.passed,...progress.reused].sort(),SK_PLAYER.toSorted()))
    throw Error('Missing or incomplete player evidence in '+dir)
  const {started,...initial} = read(join(dir,progress.attempt+'.json'),'completed player attempt')
  if (!Number.isSafeInteger(started) || started!==progress.started || initial.suite!=='player' ||
      !isDeepStrictEqual(initial.selected,scope.selected) || !isDeepStrictEqual(initial.args,args) ||
      initial.node!==env.node || initial.platform!==env.host.arch || !isDeepStrictEqual(initial.toolkit,env.toolkit) ||
      !isDeepStrictEqual(initial.browser,player.browser) || initial.binary!==player.binary ||
      initial.files?.export!==player.web || initial.files?.offline!==player.offline ||
      initial.files?.offlineReceipt!==player.receipt ||
      ['web','tools/core','tools/play'].some(path=>initial.files?.[path]!==gate.sources[path]) ||
      !isDeepStrictEqual(initial.campaign,gate.sk))
    throw Error('Changed player inputs in '+dir)
  const receipts = []
  for (const key of SK_PLAYER) {
    const receipt = read(join(dir,key+'.json'),'player receipt '+key)
    const expected = hash({key,...initial})
    if (!isRecord(receipt) || receipt.identity!==expected || progress.acknowledged[key]!==hash(receipt) ||
        (receipt.attempt===progress.attempt)!==progress.passed.includes(key) ||
        !await canReuseCase(dir,'player',key,expected,binding))
      throw Error('Invalid or tampered player evidence for '+key)
    receipts.push(receipt)
  }
  return receipts
}

async function player(options:Options, gate:GateInputs) {
  const {out,batch,gl,paths,minutes} = options
  const id = batch+'-player', dir = join(out,'batches',id)
  const remaining = checkBudget('player cases',CHILD_RESERVE_MS,batch)
  const boundedMinutes = Math.max(1,Math.min(minutes,Math.ceil(remaining/60000)))
  await runBoundedTool(join(root,'tools/verify/cases.ts'),['player','--campaign','sk','--case','all','--gl',gl,
    '--export',paths.export!,'--offline',paths.offline!,'--minutes',String(boundedMinutes),'--batch',id,'--out',out,
    ...options.resume && lstatSync(dir,{throwIfNoEntry:false})?['--resume']:[]],'player cases',batch)
  checkBudget('verifying player cases',0,batch)
  return {dir,receipts:await verifyPlayerReceipts(dir,gate)}
}

// only an empty directory or abandoned scope writes can predate the first checkpoint
function savedScope(dir:string, opts:Options) {
  const path = join(dir,'scope.json')
  const scope = lstatSync(path,{throwIfNoEntry:false})
  if (!scope) {
    for (const entry of readdirSync(dir,{withFileTypes:true})) {
      const part = entry.name.split('.')
      if (!entry.isFile() || part.length!==4 || part[0]!=='scope' || part[1]!=='json' || part[3]!=='tmp' ||
          !(/^\d+$/.test(part[2]) || UUID4.test(part[2]))) throw Error('Missing saved batch scope: '+path)
    }
    return
  }
  if (!scope.isFile()) throw Error('Unsafe batch scope: '+path)
  const saved = read(path,'saved batch scope')
  // bind the request before invalidating a previous verdict. recheck every input after preflight
  if (!isRecord(saved) || saved.campaign!=='sk' || saved.diagnostic!==opts.diagnostic || saved.gl!==opts.gl ||
      !isDeepStrictEqual(saved.rates,rates) || !Array.isArray(saved.routes) ||
      !isDeepStrictEqual(saved.routes.map(row=>row?.id),opts.ids) || !Array.isArray(saved.controls) ||
      !isDeepStrictEqual(saved.controls.map(row=>({id:row?.id,rate:row?.rate,path:row?.path})),opts.streams) ||
      !(opts.diagnostic ? saved.player===null : isDeepStrictEqual(saved.player?.paths,opts.paths)))
    throw Error('Changed &K gate request for '+opts.batch)
  return saved
}

function discard(path:string) {
  try { unlinkSync(path) } catch (error) {
    if ((error as NodeJS.ErrnoException).code!=='ENOENT') console.error('Cannot remove '+path+': '+reason(error))
  }
}

type Progress = {batch:string,identity:string,remaining:string[],started:number,deadline:number}
const incomplete = (state:Progress,step:string) =>
  ({...state,step,updated:Date.now(),status:'incomplete',gameplayAcceptance:false})

function statEntry(path:string) {
  try { return lstatSync(path,{throwIfNoEntry:false}) } catch { return undefined }
}

// never let a late filesystem fault mask an expired workload deadline
function runFs<T>(phase:string, batch:string, label:string, fn:()=>T):T {
  try {
    return fn()
  } catch (error) {
    console.error('Cannot '+label+': '+reason(error))
    checkBudget(phase,0,batch)
    throw error
  }
}

function sameFile(info:Stats, current:Stats|undefined) {
  return current?.isFile() && current.nlink===1 && info.dev===current.dev && info.ino===current.ino
}

// a directory can stop accepting renames and unlinks. only rewrite the inode we verified
function revoke(path:string, info:Stats, state:Progress, staged?:number) {
  const record = incomplete(state,'interrupted')
  try {
    if (sameFile(info,lstatSync(path,{throwIfNoEntry:false}))) {
      publish(path,record)
      return
    }
  } catch (error) {
    console.error('Cannot replace coverage: '+reason(error))
  }
  let truncated = false
  try {
    const fd = staged ?? openSync(path,'r+')
    try {
      const current = fstatSync(fd)
      if (!sameFile(info,current)) throw Error('Changed coverage file')
      // pad with json whitespace to replace the old verdict in one write without resizing first
      const text = JSON.stringify(record)
      const pad = Math.max(0,current.size-Buffer.byteLength(text)-1)
      const bytes = Buffer.from(text+' '.repeat(pad)+'\n')
      try {
        if (writeSync(fd,bytes,0,bytes.length,0)!==bytes.length) throw Error('Short coverage write')
        fsyncSync(fd)
        return
      } catch (error) {
        console.error('Cannot overwrite coverage: '+reason(error))
        ftruncateSync(fd,0)
        truncated = true
        fsyncSync(fd)
      }
    } finally {
      if (staged===undefined) closeReport(fd)
    }
  } catch (error) {
    console.error('Cannot rewrite coverage: '+reason(error))
  }
  try {
    if (sameFile(info,lstatSync(path,{throwIfNoEntry:false}))) unlinkSync(path)
  } catch (error) {
    if (truncated) console.error('Revoked coverage by truncation; cannot remove '+path+': '+reason(error))
    else console.error('Cannot confirm revocation. Disregard '+path+': '+reason(error))
  }
}

function closeReport(fd:number) {
  try { closeSync(fd) } catch (error) { console.error('Cannot close coverage: '+reason(error)) }
}

function publish(path:string, record:unknown, initialize = false) {
  const temp = path+'.'+randomUUID()+'.tmp'
  const fd = openSync(temp,'wx',0o600)
  try {
    try {
      writeFileSync(fd,JSON.stringify(record,null,2)+'\n')
    } finally {
      closeSync(fd)
    }
    // a scope is write-once, even if another file appeared during input verification
    if (initialize) linkSync(temp,path)
    else renameSync(temp,path)
  } catch (error) {
    discard(temp)
    throw error
  }
  if (initialize) discard(temp)
}

// the coordinator follows a single verdict, including during resume and revocation
function startCoverage(dir:string, state:Progress, step:string) {
  const coverage = join(dir,'coverage.json'), progress = join(dir,'progress.json')
  const prior = lstatSync(coverage,{throwIfNoEntry:false})
  if (prior) {
    if (!prior.isFile() || prior.nlink!==1) throw Error('Unsafe batch verdict: '+coverage)
    if (realpathSync(coverage)!==coverage) throw Error('Noncanonical batch verdict: '+coverage)
    // a 0-byte coverage.json under a validated scope can come from revoke() truncating after unlink failure
    if (prior.size>0) {
      const saved = read(coverage,'batch verdict')
      if (!isRecord(saved) || saved.batch!==state.batch || saved.identity!==state.identity ||
          !Array.isArray(saved.remaining) || !['passed','diagnostic','incomplete'].includes(saved.status) ||
          saved.gameplayAcceptance!==(saved.status==='passed')) throw Error('Unrecognized batch verdict: '+coverage)
    }
  }
  const writeIncomplete = (label:string) => publish(coverage,incomplete(state,label))
  try { writeIncomplete(step) } catch (error) {
    if (prior && prior.size>0) revoke(coverage,prior,state)
    console.error('Cannot start coverage: '+reason(error))
    checkBudget('starting coverage',0,state.batch)
    throw error
  }
  // revoke the matching verdict even if the progress link is damaged. never replace an unrelated entry
  const link = lstatSync(progress,{throwIfNoEntry:false})
  if (link && (!link.isSymbolicLink() || readlinkSync(progress)!=='coverage.json'))
    throw Error('Unrecognized batch progress: '+progress)
  if (!link) runFs('linking progress',state.batch,'link progress',()=>symlinkSync('coverage.json',progress))
  const update = (next = state.remaining[0] ?? 'final checks') => {
    checkBudget('updating coverage',0,state.batch)
    runFs('updating coverage',state.batch,'update coverage',()=>writeIncomplete(next))
    checkBudget('updating coverage',0,state.batch)
  }
  return {coverage,update,state}
}

function finishCoverage({coverage,state}:ReturnType<typeof startCoverage>,
                        result:{status:string,gameplayAcceptance:boolean,accepted:unknown[],cases:unknown[]}) {
  const temp = coverage+'.'+randomUUID()+'.tmp'
  const now = Date.now()
  checkBudget('publishing coverage',0,state.batch,now)
  // keep the evidence readable but unaccepted if the process is stopped during the rename
  const header = (status:string, gameplayAcceptance:boolean, step:string) =>
    JSON.stringify({status,gameplayAcceptance,step}).slice(0,-1)
  const pending = header('incomplete',false,'publishing')
  const verdict = Buffer.from(header(result.status,result.gameplayAcceptance,'complete').padEnd(pending.length))
  if (verdict.length!==pending.length) throw Error('Unexpected coverage status')
  const evidence = {...state,accepted:result.accepted,cases:result.cases,updated:now}
  let fd:number|undefined, info:Stats|undefined, published = false
  try {
    fd = openSync(temp,'wx',0o600)
    writeFileSync(fd,pending+','+JSON.stringify(evidence,null,2).slice(1)+'\n',{flush:true})
    // retain the handle across the rename in case the directory stops accepting changes
    info = fstatSync(fd)
    checkBudget('publishing coverage',0,state.batch)
    renameSync(temp,coverage)
    published = true
    if (!sameFile(info,lstatSync(coverage))) throw Error('Changed coverage file')
    checkBudget('acknowledging coverage',0,state.batch)
    if (writeSync(fd,verdict,0,verdict.length,0)!==verdict.length) throw Error('Short coverage acknowledgement')
    fsyncSync(fd)
    checkBudget('closing coverage',0,state.batch)
    const staged = fd
    fd = undefined
    closeSync(staged)
    checkBudget('completion',0,state.batch)
  } catch (error) {
    if (info && (published || sameFile(info,statEntry(coverage)))) revoke(coverage,info,state,fd)
    if (fd!==undefined) {
      closeReport(fd)
      discard(temp)
    }
    if (!(error instanceof BudgetExceededError)) {
      console.error('Cannot commit coverage: '+reason(error))
      checkBudget('completion',0,state.batch)
    }
    throw error
  }
}

// find a resumed batch without creating anything, so an expired or mistyped request leaves nothing behind
function findBatch(out:string, batch:string) {
  const dir = join(out,'batches',batch)
  const info = lstatSync(dir,{throwIfNoEntry:false})
  if (!info) throw Error('Unknown batch '+batch)
  if (!info.isDirectory() || realpathSync(dir)!==dir) throw Error('Unsafe batch directory')
  return dir
}

export async function runSkGate(mode:string,args:string[]) {
  if (!['plan','integrated'].includes(mode)) throw Error('Use verify:plan or verify:integrated for --campaign sk')
  const opts = options(args)
  const {out,batch,diagnostic,ids,minutes,gl,resume,paths} = opts
  if (mode==='plan') {
    const missing = ids.filter(id=>!existsSync(join(root,'zones',id.replace('/','/tapes/')+'.json')))
    const missingPhysical = opts.streams.filter(row=>!existsSync(row.path))
    console.log(JSON.stringify({campaign:'sk',diagnostic,ids,rates,missing,missingPhysical,player:diagnostic?[]:SK_PLAYER},null,2))
    return
  }
  if (!diagnostic && (!paths.export || !paths.offline || !paths.frames))
    throw Error('Full &K checks require --export DIR --offline FILE --frames DIR (50, 75 and 144 subdirectories)')
  const priorDeadline = process.env.MSIS3_DEADLINE_MS
  if (priorDeadline!==undefined) parseDeadline(priorDeadline)
  limitBudget(minutes*60)
  try {
    if (!resume && !diagnostic && lstatSync(join(out,'batches',batch+'-player'),{throwIfNoEntry:false}))
      throw Error('Existing player batch '+batch+'-player. Use --batch '+batch+' --resume or choose another id')
    // only a new batch can refuse a bad descriptor before queueing. a resume has a verdict to revoke first
    if (!resume) checkDescriptor(SK_RUNTIME)
    process.env.MSIS3_BATCH_ID = batch
    process.env.MSIS3_PROGRESS = join(out,'batches',batch,'progress.json')
    process.env.OBSERVE_GL_BACKEND = gl
    admit(gl==='gl-egl',{allowExpired:true})
    const deadline = parseDeadline()
    const started = Date.now()
    const pending = ids.flatMap(id=>rates.map(rate=>id+'@'+rate))
    if (!diagnostic) pending.push('player')
    const existing = resume ? findBatch(out,batch) : undefined
    const saved = existing && savedScope(existing,opts)
    const begin = (dir:string,identity:string,step:string) =>
      startCoverage(dir,{batch,identity,started,deadline,remaining:pending},step)
    const prior = existing && saved ? begin(existing,hash(saved),'preflight') : undefined
    const remainingAtStart = checkBudget('startup',0,batch)
    if (resume) checkDescriptor(SK_RUNTIME)
    if (priorDeadline && remainingAtStart<(minutes*60-15)*1000) {
      console.error('Note: active workload deadline leaves '+Math.round(remainingAtStart/1000)+'s (shorter than --minutes '+minutes+')')
    }
    // keep the pinned preflight strict in child observers and the player batch too
    delete process.env.MSIS3_SK_INCOMPLETE_AUDIO
    const pinned = !candidateRoot()
    if (pinned) delete process.env.MSIS3_LOCAL_EDITS
    preflight(SK_RUNTIME,pinned)
    checkBudget('input verification',0,batch)
    prior?.update('input verification')
    const initial = await inputs(opts), identity = hash(initial)
    checkBudget('binding inputs',0,batch)
    const dir = existing ?? batchDir(out,batch,false), scope = join(dir,'scope.json')
    if (realpathSync(dir)!==dir) throw Error('Unsafe batch directory')
    if (!saved) {
      if (existing && savedScope(dir,opts)) throw Error('Batch scope appeared during preflight')
      runFs('publishing scope',batch,'publish scope',()=>publish(scope,initial,true))
      checkBudget('publishing scope',0,batch)
    } else {
      const changed = diffInputs(read(scope,'saved batch scope'),initial)
      if (changed.length || hash(saved)!==identity) throw Error('Changed &K gate inputs: '+(changed.join(', ') || 'identity'))
    }
    const jobs = initial.routes.flatMap(route=>rates.map(rate=>({route,rate,identity,
      controls:initial.controls.find(row=>row.id===route.id && row.rate===rate),
      archive:rate===60?initial.fixed:initial.hfr})))
    if (!prior) checkBudget('starting coverage',0,batch)
    const reports = prior ?? begin(dir,identity,pending[0])
    if (prior) prior.update()
    const accepted = []
    for (const job of jobs) {
      console.log(batch,pending[0],pending.length,'remaining')
      accepted.push(await replay(dir,job,initial.env,resume,batch))
      pending.shift()
      reports.update()
    }
    const playerRun = diagnostic ? null : await player(opts,initial)
    const cases = playerRun ? playerRun.receipts : []
    if (!diagnostic) {
      pending.shift()
      reports.update()
    }
    checkBudget('final input check',0,batch)
    const finalInputs = await inputs(opts)
    if (hash(finalInputs)!==identity) {
      const changed = diffInputs(initial,finalInputs)
      throw Error('Campaign inputs changed during verification'+(changed.length?': '+changed.join(', '):''))
    }
    for (const [index,row] of accepted.entries()) {
      checkBudget('final checkpoint check',0,batch)
      if (row.evidence!==await artifactDigest(join(dir,row.attempt)) ||
          !isDeepStrictEqual(row,read(join(dir,hash(jobs[index])+'.json'),'accepted replay receipt')))
        throw Error('Changed accepted checkpoint for '+jobs[index].route.id+' at '+jobs[index].rate+' Hz')
    }
    if (playerRun) {
      checkBudget('final player check',0,batch)
      if (!isDeepStrictEqual(cases,await verifyPlayerReceipts(playerRun.dir,finalInputs)))
        throw Error('Changed accepted player checkpoint')
    }
    if (hash(savedScope(dir,opts))!==identity) throw Error('Changed batch scope before coverage')
    checkBudget('recording coverage',0,batch)
    const result = {accepted,cases,
      status:diagnostic?'diagnostic':'passed',gameplayAcceptance:!diagnostic}
    finishCoverage(reports,result)
    console.log(batch,result.status,reports.coverage)
  } catch (error) {
    if (error instanceof BudgetExceededError || error instanceof ChildExitError) {
      console.error(error.message)
      process.exit(error.exitCode)
    }
    if (process.env.MSIS3_DEADLINE_MS===undefined) throw error
    const left = parseDeadline()-Date.now()
    if (left>0) throw error
    // any other failure this late is a spent budget too. only a batch that exists can be resumed
    console.error('Late failure: '+reason(error))
    const spent = new BudgetExceededError('completion',left,statEntry(join(out,'batches',batch)) ? batch : undefined)
    console.error(spent.message)
    process.exit(spent.exitCode)
  }
}
