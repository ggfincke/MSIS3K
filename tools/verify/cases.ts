// tools/verify/cases.ts
// execute one real-browser scenario at a time with independently validated checkpoints

import {execFileSync, spawn, type ChildProcess} from 'node:child_process'
import {randomUUID} from 'node:crypto'
import {
  closeSync, constants as fsConstants, existsSync, fstatSync, fsyncSync, ftruncateSync, linkSync, lstatSync, openSync,
  readFileSync, readdirSync, readSync, realpathSync, renameSync, unlinkSync, writeFileSync, writeSync, type Stats,
} from 'node:fs'
import {constants} from 'node:os'
import {join, resolve} from 'node:path'
import {isDeepStrictEqual, parseArgs} from 'node:util'
import {limitBudget, admit, campaignOption, checkAvailable, preflight, scratchScope, SK_RUNTIME} from './entry.ts'
import {assertSkCatalog, skInputs} from './sk-inputs.ts'
import {atomic, batchDir, digest, hashFile, runTool} from './batch.ts'
import {artifactDigest, canReuseCase, caseProof} from './case-proof.ts'
import {DEADLINE_EXIT_CODE, probeBrowserRendererIdentity} from '../gate/checkpoints.ts'
import {toolkit} from '../core/toolkit-root.mjs'

const root = resolve(import.meta.dirname,'../..')
const [suite,...argv] = process.argv.slice(2)
if (!['scratch','player'].includes(suite)) throw Error('Expected scratch or player')
const script = join(import.meta.dirname,suite+'.ts')
function list(timeout?:number) {
  const campaign = values.campaign ? ['--campaign',values.campaign] : []
  if (prototype) campaign.push('--prototype')
  const catalog = JSON.parse(execFileSync(process.execPath,[script,...campaign,'--list'],{encoding:'utf8',timeout}))
  if (sk) assertSkCatalog(suite,catalog.campaign,catalog.cases.map((item:Spec)=>item.id))
  for (const entry of catalog.cases) {
    if (entry.id === 'npm-play-smoke') {
      entry.requiredFlags = ['--play-artifact']
      entry.requirements.optionalInputs = ['zone']
      entry.summary = 'Run the native player with the specified --play-artifact archive and verify movement controls.'
    }
  }
  return catalog
}
const inputs = suite==='player' ? ['export','offline','play-artifact','remaster'] :
  ['compact','hydrocity','campaign-keys','campaign-reference','manifest']
const flags = suite==='player' ? ['campaign','zone','timeout','rounds','hold-ms'] : ['campaign','timeout-ms','cpu-throttle','transition-act']
const options = Object.fromEntries([...inputs,...flags,'gl','batch','minutes','out','case'].map(key=>[key,{type:'string' as const}]))
const {values:{resume,list:listing,prototype,...raw},tokens} = parseArgs({args:argv,tokens:true,options:{...options,
  resume:{type:'boolean'},list:{type:'boolean'},prototype:{type:'boolean'}}})
const values:Record<string,string> = raw
const sk = campaignOption(argv)==='sk'
const names = tokens.filter(token=>token.kind==='option').map(token=>token.name)
if (sk && new Set(names).size!==names.length) throw Error('Duplicate &K option')
if (sk && values.manifest!==undefined && !values.manifest.trim()) throw Error('Expected non-empty --manifest')
if (prototype && (!sk || suite!=='scratch')) throw Error('--prototype requires scratch --campaign sk')
if (sk && ['hydrocity','campaign-keys','campaign-reference','transition-act','zone','play-artifact'].some(k=>k in values))
  throw Error('Unrelated inputs in &K scope')
if (values.campaign !== undefined && !['default','sk'].includes(values.campaign)) throw Error('Expected --campaign default or sk')
if (listing) {
  if (resume || Object.keys(values).some(key=>key!=='campaign')) throw Error('Only --campaign can accompany --list')
  console.log(JSON.stringify(list(),null,2))
  process.exit(0)
}
if (!values.case) throw Error('Choose --case ID[,ID] or --case all. Use --list for required inputs.')
const assetScope = suite==='scratch' ? scratchScope(argv) : sk ? SK_RUNTIME : undefined
if (!sk) checkAvailable(assetScope)
const gl = values.gl ?? 'gl-egl'
if (!['gl-egl','swiftshader'].includes(gl)) throw Error('Unknown --gl')
const minutes = Number(values.minutes ?? 10)
if (!Number.isInteger(minutes) || minutes<1 || minutes>30) throw Error('Choose 1 to 30 minutes')
const out = resolve(values.out ?? join(root,'output/verification'))
const id = values.batch ?? suite+(prototype?'-sk-prototype-':sk?'-sk-':'-')+digest(values.case).slice(0,12)
if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/.test(id)) throw Error('Invalid batch id')

const UUID4 = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const SHA256 = /^[a-f0-9]{64}$/
const CHILD_RESERVE_MS = 5000
const SCOPE_KEYS = ['args','selected','suite'] as const
const ATTEMPT_KEYS = ['args','binary','browser','campaign','files','gpu','node','platform','selected','started','suite','toolkit'] as const
const PROGRESS_KEYS = ['action','attempt','batch','passed','remaining','reused','started','step','updated'] as const
const RECEIPT_KEYS = ['attempt','evidence','id','identity','status'] as const
class EmptyCheckpoint {
  readonly info:Stats
  constructor(info:Stats) { this.info = info }
}

type Spec = {id:string, requiredFlags?:string[], requirements?:{inputs:string[]}}
type SkScope = {suite:string, selected:string[], args:string[]}
type PriorCheckpoint = Record<string,any> | EmptyCheckpoint
type PublishOptions = {
  prior?:PriorCheckpoint
  phase:string
  final?:boolean
  validate?:()=>void
  revoke?:(info:Stats, fd:number|undefined, maxLinks:number, text:string)=>void
}

const isRecord = (value:unknown): value is Record<string,any> =>
  typeof value==='object' && value!==null && !Array.isArray(value)
const hasKeys = (value:Record<string,any>, keys:readonly string[]) =>
  isDeepStrictEqual(Object.keys(value).sort(),[...keys])
const reason = (error:unknown) => error instanceof Error ? error.message : String(error)

class SkBudgetExceededError extends Error {
  readonly exitCode = DEADLINE_EXIT_CODE
  constructor(phase:string, remainingMs:number) {
    super('&K cases time budget reached before '+phase+' ('+Math.max(0,remainingMs)+' ms left)')
  }
}

class ChildExitError extends Error {
  readonly exitCode:number
  constructor(phase:string, exitCode:number) {
    super('&K case child failed during '+phase+' (exit '+exitCode+')')
    this.exitCode = exitCode
  }
}

function parseDeadline(raw = process.env.MSIS3_DEADLINE_MS):number {
  if (!raw || !/^\d+$/.test(raw.trim()))
    throw Error('Missing or invalid MSIS3_DEADLINE_MS workload deadline')
  const ms = Number(raw.trim())
  if (!Number.isSafeInteger(ms) || ms<=0)
    throw Error('Missing or invalid MSIS3_DEADLINE_MS workload deadline')
  return ms
}

function checkSkBudget(phase:string, reserveMs = 0, now = Date.now()):number {
  const remaining = parseDeadline()-now
  if (remaining<=reserveMs) throw new SkBudgetExceededError(phase,remaining)
  return remaining
}

function runSkSync<T>(phase:string, fn:()=>T):T {
  checkSkBudget(phase)
  try {
    const value = fn()
    checkSkBudget(phase)
    return value
  } catch (error) {
    if (error instanceof SkBudgetExceededError) throw error
    checkSkBudget(phase)
    throw error
  }
}

async function runSkAsync<T>(phase:string, fn:()=>Promise<T>):Promise<T> {
  checkSkBudget(phase)
  try {
    const value = await fn()
    checkSkBudget(phase)
    return value
  } catch (error) {
    if (error instanceof SkBudgetExceededError) throw error
    checkSkBudget(phase)
    throw error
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

// bound every &K child process group to MSIS3_DEADLINE_MS so late exits or hangs cannot pass
async function runBoundedSkTool(scriptPath:string, toolArgs:string[], phase:string) {
  const remaining = checkSkBudget(phase,CHILD_RESERVE_MS)
  ensureChildCleanup()
  return new Promise<void>((resolveDone,reject)=>{
    const child = spawn(process.execPath,[scriptPath,...toolArgs],{stdio:'inherit',detached:true})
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
      if (timedOut || left<=0) done(new SkBudgetExceededError(phase,left))
      else done(error)
    })
    child.once('close',(code,signal)=>{
      const left = parseDeadline()-Date.now()
      if (timedOut || code===DEADLINE_EXIT_CODE || left<=0) {
        killGroup(child,'SIGKILL')
        done(new SkBudgetExceededError(phase,left))
        return
      }
      if (code===0) { done(); return }
      const exitCode = code ?? (signal ? 128+constants.signals[signal] : 1)
      done(new ChildExitError(phase,exitCode))
    })
  })
}

function statEntry(path:string) {
  try { return lstatSync(path,{throwIfNoEntry:false}) } catch { return undefined }
}

function discard(path:string, info:Stats, maxLinks = 1) {
  try {
    if (sameFile(info,statEntry(path),maxLinks) && realpathSync(path)===path) unlinkSync(path)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code!=='ENOENT') console.error('Cannot remove '+path+': '+reason(error))
  }
}

function closeFd(fd:number, label:string) {
  try { closeSync(fd) } catch (error) { console.error('Cannot close '+label+': '+reason(error)) }
}

function sameFile(info:Stats, current:Stats|undefined, maxLinks = 1) {
  return !!current?.isFile() && current.nlink>=1 && current.nlink<=maxLinks &&
    info.dev===current.dev && info.ino===current.ino
}

function unchanged(path:string, info:Stats, text:string, maxLinks = 1, fd?:number) {
  try {
    if (!sameFile(info,statEntry(path),maxLinks) || realpathSync(path)!==path) return false
    if (fd===undefined) return readFileSync(path,'utf8')===text
    // use the staged handle even when the process cannot open another file
    const current = fstatSync(fd)
    if (!sameFile(info,current,maxLinks) || current.size!==Buffer.byteLength(text)) return false
    const bytes = Buffer.alloc(current.size)
    return readSync(fd,bytes,0,bytes.length,0)===bytes.length && bytes.toString('utf8')===text
  } catch { return false }
}

// resume a first publication interrupted between link and unlink. only the exact staging name may share the inode
function recoverSkPublication(dir:string, name:string, validate:(record:Record<string,any>, temp:string)=>boolean) {
  const path = join(dir,name)
  const info = lstatSync(path,{throwIfNoEntry:false})
  if (!info?.isFile() || info.nlink!==2 || realpathSync(path)!==path) return
  const prefix = name+'.'
  const entry = readdirSync(dir).find(file=>file.startsWith(prefix) && file.endsWith('.tmp') &&
    UUID4.test(file.slice(prefix.length,-4)) && sameFile(info,statEntry(join(dir,file)),2))
  if (!entry) return
  const temp = join(dir,entry)
  const text = readFileSync(path,'utf8')
  const record = JSON.parse(text)
  if (!isRecord(record) || text!==JSON.stringify(record,null,2)+'\n' || !validate(record,entry)) return
  checkSkBudget('recovering '+name)
  if (unchanged(path,info,text,2) && unchanged(temp,info,text,2) && statEntry(path)?.nlink===2)
    unlinkSync(temp)
  if (!unchanged(path,info,text)) throw Error('Changed checkpoint: '+path)
}

// require a regular, unshared, canonical file before trusting or replacing a saved &K record
function readOwnedSkJson(path:string, label:string) {
  const info = lstatSync(path,{throwIfNoEntry:false})
  if (!info) return undefined
  if (!info.isFile() || info.nlink!==1 || realpathSync(path)!==path)
    throw Error('Unsafe '+label+': '+path)
  try {
    const saved = JSON.parse(readFileSync(path,'utf8'))
    if (!isRecord(saved)) throw Error('Expected an object')
    return saved
  } catch (error) {
    throw Error('Unrecognized '+label+' ('+path+'): '+reason(error))
  }
}

const nonempty = (value:unknown) => typeof value==='string' && value.trim().length>0
const isHash = (value:unknown) => typeof value==='string' && SHA256.test(value)
const hashMap = (value:unknown) => isRecord(value) && Object.keys(value).length>0 && Object.values(value).every(isHash)

function validSkIdentity({browser,binary,gpu,files,campaign,toolkit}:Record<string,any>) {
  return isHash(binary) && (gl==='swiftshader' ? gpu===null : nonempty(gpu)) &&
    isRecord(browser) && browser.channel===null && nonempty(browser.version) && nonempty(browser.executable) &&
    browser.glBackend===gl && Array.isArray(browser.glArgs) && browser.glArgs.length>0 &&
    browser.glArgs.every(nonempty) && ['off','flush','finish'].includes(browser.glSync) &&
    isRecord(browser.rendererEnv) && Object.values(browser.rendererEnv).every(v=>v===null || typeof v==='string') &&
    hashMap(files) && isHash(files['tools/verify/cases.ts']) && inputs.every(flag=>!values[flag] || isHash(files[flag])) &&
    isRecord(campaign) && isHash(campaign.archive) && hashMap(campaign.resources) &&
    isRecord(campaign.assets) && isHash(campaign.assets.sha256) &&
    Number.isSafeInteger(campaign.assets.files) && campaign.assets.files>0 &&
    Array.isArray(campaign.assets.groups) && campaign.assets.groups.length>0 && campaign.assets.groups.every(nonempty) &&
    isRecord(toolkit) && typeof toolkit.head==='string' && /^[a-f0-9]{40}$/.test(toolkit.head) &&
    (toolkit.dirtyDigest===null || isHash(toolkit.dirtyDigest)) && isHash(toolkit.distSha256) &&
    isHash(toolkit.sdkSha256) && isRecord(toolkit.packages) && Object.keys(toolkit.packages).length>0 &&
    Object.values(toolkit.packages).every(nonempty)
}

function readSkAttempt(dir:string, attemptId:string, expected:SkScope) {
  if (!UUID4.test(attemptId)) throw Error('Unrecognized batch attempt id: '+attemptId)
  const path = join(dir,attemptId+'.json')
  const saved = readOwnedSkJson(path,'batch attempt')
  if (!isRecord(saved) || !hasKeys(saved,ATTEMPT_KEYS) ||
      !Number.isSafeInteger(saved.started) || saved.started<=0 ||
      saved.suite!==expected.suite || !isDeepStrictEqual(saved.selected,expected.selected) ||
      !isDeepStrictEqual(saved.args,expected.args) || !validSkIdentity(saved) ||
      !nonempty(saved.node) || !nonempty(saved.platform)) {
    throw Error('Unrecognized batch attempt: '+path)
  }
  return saved
}

// verify a prior progress.json belongs to this batch, scope, and recorded attempt before replacing it
function checkSkProgress(dir:string, batchId:string, expected:SkScope):PriorCheckpoint|undefined {
  const path = join(dir,'progress.json')
  const info = lstatSync(path,{throwIfNoEntry:false})
  if (!info) return undefined
  if (!info.isFile() || info.nlink!==1 || realpathSync(path)!==path)
    throw Error('Unsafe batch progress: '+path)
  // a 0-byte progress.json under a validated scope can come from revokeProgress truncating after unlink failure
  if (info.size===0) return new EmptyCheckpoint(info)
  const saved = readOwnedSkJson(path,'batch progress')
  if (!saved) return undefined
  return validateSkProgress(saved,dir,batchId,expected)
}

function validateSkProgress(saved:Record<string,any>, dir:string, batchId:string, expected:SkScope) {
  const path = join(dir,'progress.json')
  const {acknowledged={},...progress} = saved
  if (!hasKeys(progress,PROGRESS_KEYS) || !isRecord(acknowledged) ||
      !Object.entries(acknowledged).every(([key,value])=>expected.selected.includes(key) && isHash(value)) ||
      saved.batch!==batchId || saved.action!==expected.suite ||
      typeof saved.attempt!=='string' || !UUID4.test(saved.attempt) ||
      !Number.isSafeInteger(saved.started) || saved.started<=0 ||
      !Number.isSafeInteger(saved.updated) || saved.updated<saved.started ||
      typeof saved.step!=='string' || !Array.isArray(saved.passed) ||
      !Array.isArray(saved.reused) || !Array.isArray(saved.remaining) ||
      ![...saved.passed,...saved.reused,...saved.remaining].every(item=>typeof item==='string')) {
    throw Error('Unrecognized batch progress: '+path)
  }
  const all = [...saved.passed,...saved.reused,...saved.remaining]
  const doneCount = saved.passed.length+saved.reused.length
  const stepValid = saved.step==='complete' || saved.step==='incomplete'
    ? saved.remaining.length===0
    : saved.remaining.length>0 && saved.remaining[0]===saved.step &&
      isDeepStrictEqual(saved.remaining,expected.selected.slice(doneCount))
  if (new Set(all).size!==all.length || !isDeepStrictEqual(all.toSorted(),expected.selected.toSorted()) || !stepValid) {
    throw Error('Unrecognized batch progress: '+path)
  }
  const attemptRecord = readSkAttempt(dir,saved.attempt,expected)
  if (attemptRecord.started!==saved.started) throw Error('Unrecognized batch progress: '+path)
  return saved
}

// verify a prior <case>.json belongs to this batch scope & attempt before reusing or replacing it
function checkSkCaseReceipt(dir:string, key:string, expected:SkScope) {
  const path = join(dir,key+'.json')
  const saved = readOwnedSkJson(path,'case receipt')
  if (!saved) return
  return validateSkReceipt(saved,dir,key,expected)
}

function validateSkReceipt(saved:Record<string,any>, dir:string, key:string, expected:SkScope) {
  const path = join(dir,key+'.json')
  if (!isRecord(saved) || !hasKeys(saved,RECEIPT_KEYS) ||
      saved.status!=='passed' || saved.id!==key ||
      typeof saved.attempt!=='string' || !UUID4.test(saved.attempt) ||
      typeof saved.identity!=='string' || !SHA256.test(saved.identity) ||
      typeof saved.evidence!=='string' || !SHA256.test(saved.evidence)) {
    throw Error('Unrecognized case receipt: '+path)
  }
  const {started:_started,...priorInitial} = readSkAttempt(dir,saved.attempt,expected)
  if (digest(JSON.stringify({key,...priorInitial}))!==saved.identity)
    throw Error('Unrecognized case receipt: '+path)
  return saved
}

function checkSkBatchRecords(dir:string, progress:PriorCheckpoint|undefined, expected:SkScope, resuming:boolean,
  staged?:Record<string,any>) {
  if (!resuming && progress) throw Error('Unexpected existing batch progress: '+join(dir,'progress.json'))
  const record = progress instanceof EmptyCheckpoint ? undefined : progress
  const acknowledged:Record<string,string> = {}
  const {started:_started,...initial} = record?.reused.length ? readSkAttempt(dir,record.attempt,expected) : {}
  for (const key of expected.selected) {
    const receipt = staged?.id===key ? staged : checkSkCaseReceipt(dir,key,expected)
    if (!resuming && receipt) throw Error('Unexpected existing case receipt: '+join(dir,key+'.json'))
    if (!record) continue
    const passed = record.passed.includes(key), reused = record.reused.includes(key)
    const stamp = record.acknowledged?.[key]
    if (!receipt) {
      if (passed || reused || stamp) throw Error('Case receipt disagrees with progress: '+key)
      continue
    }
    // the current case may have published before its acknowledgement. later cases cannot have run yet
    if (passed && receipt.attempt!==record.attempt ||
        !passed && key!==record.step && receipt.attempt===record.attempt ||
        reused && receipt.identity!==digest(JSON.stringify({key,...initial})) ||
        record.acknowledged && (passed || reused || stamp) && stamp!==digest(JSON.stringify(receipt)))
      throw Error('Case receipt disagrees with progress: '+key)
    if (stamp) acknowledged[key] = stamp
  }
  return {progress,acknowledged}
}

function clearProgress(path:string, info:Stats, staged:number|undefined, published:string) {
  if (unchanged(path,info,published,1,staged)) discard(path,info)
  if (!unchanged(path,info,published,1,staged)) return
  let truncated = false
  try {
    const fd = staged ?? openSync(path,fsConstants.O_RDWR | fsConstants.O_NOFOLLOW)
    try {
      if (!unchanged(path,info,published,1,fd)) return
      ftruncateSync(fd,0)
      fsyncSync(fd)
      truncated = true
    } finally {
      if (staged===undefined) closeFd(fd,'progress')
    }
  } catch (error) {
    console.error('Cannot truncate late progress: '+reason(error))
  }
  if (truncated || unchanged(path,info,published,1,staged)) discard(path,info)
  if (unchanged(path,info,published,1,staged)) console.error('Cannot confirm progress revocation. Disregard '+path)
}

function revokeProgress(
  path:string, info:Stats, fallback:Record<string,unknown>|undefined, staged:number|undefined, published:string,
) {
  if (!fallback) { clearProgress(path,info,staged,published); return }
  const record = {...fallback,updated:Math.max(Number(fallback.updated),Date.now())}
  const replacement = JSON.stringify(record,null,2)+'\n'
  const temp = path+'.'+randomUUID()+'.tmp'
  let tempInfo:Stats|undefined
  try {
    const fd = openSync(temp,'wx',0o600)
    try {
      tempInfo = fstatSync(fd)
      writeFileSync(fd,replacement,{flush:true})
    } finally {
      closeFd(fd,'revocation temp')
    }
    if (!unchanged(temp,tempInfo,replacement) || !unchanged(path,info,published,1,staged))
      throw Error('Changed progress during revocation')
    renameSync(temp,path)
    return
  } catch (error) {
    if (tempInfo) discard(temp,tempInfo)
    console.error('Cannot replace late progress: '+reason(error))
  }
  if (!unchanged(path,info,published,1,staged)) return
  let modified = false, truncated = false
  try {
    const fd = staged ?? openSync(path,fsConstants.O_RDWR | fsConstants.O_NOFOLLOW)
    try {
      const current = fstatSync(fd)
      if (!unchanged(path,info,published,1,fd)) return
      const text = JSON.stringify(record)
      const pad = Math.max(0,current.size-Buffer.byteLength(text)-1)
      const bytes = Buffer.from(text+' '.repeat(pad)+'\n')
      try {
        const written = writeSync(fd,bytes,0,bytes.length,0)
        if (written>0) modified = true
        if (written!==bytes.length) throw Error('Short progress write')
        fsyncSync(fd)
        return
      } catch (error) {
        console.error('Cannot overwrite late progress: '+reason(error))
        try {
          ftruncateSync(fd,0)
          fsyncSync(fd)
          truncated = true
        } catch (truncateError) {
          console.error('Cannot truncate late progress: '+reason(truncateError))
        }
      }
    } finally {
      if (staged===undefined) closeFd(fd,'progress')
    }
  } catch (error) {
    console.error('Cannot rewrite late progress: '+reason(error))
  }
  if (truncated || modified || unchanged(path,info,published,1,staged)) discard(path,info)
  if (unchanged(path,info,published,1,staged)) console.error('Cannot confirm progress revocation. Disregard '+path)
}

// write via unpredictable wx temp files, enforcing deadlines across link/rename and revoking late commits
function publishSkFile(path:string, record:unknown, {prior,phase,final,validate,revoke}:PublishOptions) {
  checkSkBudget(phase)
  const temp = path+'.'+randomUUID()+'.tmp'
  const original = prior===undefined ? undefined : lstatSync(path)
  const text = JSON.stringify(record,null,2)+'\n'
  let fd:number|undefined, info:Stats|undefined, tempRemoved = false
  try {
    fd = openSync(temp,'wx+',0o600)
    info = fstatSync(fd)
    writeFileSync(fd,text,{flush:true})
    validate?.()
    if (!unchanged(temp,info,text)) throw Error('Changed temporary file: '+temp)
    if (original) {
      const current = statEntry(path)
      const expectedPrior = prior instanceof EmptyCheckpoint
        ? sameFile(prior.info,current) && current?.size===0 && realpathSync(path)===path
        : isDeepStrictEqual(readOwnedSkJson(path,phase),prior)
      if (!expectedPrior || !sameFile(original,current)) throw Error('Changed checkpoint: '+path)
    }
    checkSkBudget(phase)
    if (final && revoke) {
      const owned = info
      process.once('exit',code=>{
        if (code && unchanged(path,owned,text,1,fd)) revoke(owned,fd,1,text)
      })
    }
    if (!original) {
      linkSync(temp,path)
      if (!sameFile(info,statEntry(temp),2)) throw Error('Changed temporary file: '+temp)
      unlinkSync(temp)
    } else {
      renameSync(temp,path)
    }
    tempRemoved = true
    checkSkBudget(phase)
    if (!unchanged(path,info,text,1,fd)) throw Error('Changed checkpoint: '+path)
    validate?.()
    checkSkBudget(phase)
    const staged = fd
    fd = undefined
    closeSync(staged)
    checkSkBudget(phase)
    if (final) {
      validate?.()
      if (!unchanged(path,info,text)) throw Error('Changed checkpoint: '+path)
      checkSkBudget(phase)
    }
  } catch (error) {
    const maxLinks = tempRemoved || original ? 1 : 2
    if (info && unchanged(path,info,text,maxLinks,fd)) {
      if (revoke) revoke(info,fd,maxLinks,text)
      else if (!original) discard(path,info,maxLinks)
    }
    if (info && !tempRemoved) discard(temp,info,maxLinks)
    if (fd!==undefined) closeFd(fd,phase)
    if (!(error instanceof SkBudgetExceededError)) checkSkBudget(phase)
    throw error
  }
}

// first scope publication can only coexist with abandoned scope temps
function checkInitialScope(dir:string, publishing?:string) {
  for (const entry of readdirSync(dir,{withFileTypes:true})) {
    if (publishing && (entry.name===publishing || entry.name==='scope.json')) continue
    const part = entry.name.split('.')
    const info = lstatSync(join(dir,entry.name))
    if (!entry.isFile() || !info.isFile() || info.nlink!==1 ||
        part.length!==4 || part[0]!=='scope' || part[1]!=='json' || part[3]!=='tmp' ||
        !(/^\d+$/.test(part[2]) || UUID4.test(part[2]))) throw Error('Unexpected file before batch scope: '+entry.name)
  }
}

// recover an empty or abandoned-temp &K batch without touching arbitrary or mismatched files
function bindSkScope(dir:string, scopeFile:string, expected:SkScope, resuming:boolean) {
  if (!resuming) { publishSkFile(scopeFile,expected,{phase:'publishing scope'}); return }
  const info = lstatSync(scopeFile,{throwIfNoEntry:false})
  if (!info) {
    checkInitialScope(dir)
    publishSkFile(scopeFile,expected,{phase:'publishing scope'})
    return
  }
  checkSkScope(scopeFile,expected)
}

function checkSkScope(scopeFile:string, expected:SkScope) {
  const saved = readOwnedSkJson(scopeFile,'batch scope')
  if (!isRecord(saved) || !hasKeys(saved,SCOPE_KEYS) ||
      typeof saved.suite!=='string' || !Array.isArray(saved.selected) || !Array.isArray(saved.args) ||
      !saved.selected.every(item=>typeof item==='string') || !saved.args.every(item=>typeof item==='string')) {
    throw Error('Unrecognized batch scope: '+scopeFile)
  }
  if (!isDeepStrictEqual(saved,expected)) throw Error('Batch scope changed')
}

function openSkBatchDir(outDir:string, batchId:string, resuming:boolean) {
  return runSkSync(resuming?'opening batch':'creating batch',()=>{
    if (resuming) {
      const existing = join(resolve(outDir,'batches'),batchId)
      if (!lstatSync(existing,{throwIfNoEntry:false})) throw Error('Unknown batch '+batchId)
    }
    const folder = batchDir(outDir,batchId,resuming)
    if (realpathSync(folder)!==folder || !lstatSync(folder).isDirectory()) throw Error('Unsafe batch directory')
    return folder
  })
}

// mark a matching batch incomplete before receipt checks, preflight or input hashing can fail
function resumeSkBatch(dir:string, batchId:string, scope:SkScope) {
  // only the first progress write uses a link. later updates replace the existing file by rename
  recoverSkPublication(dir,'progress.json',row=>{
    if (row.step!==scope.selected[0] || !isDeepStrictEqual(row.acknowledged,{})) return false
    validateSkProgress(row,dir,batchId,scope)
    // no case from this attempt could have run before its first progress write finished
    return scope.selected.every(key=>checkSkCaseReceipt(dir,key,scope)?.attempt!==row.attempt)
  })
  const prior = checkSkProgress(dir,batchId,scope)
  if (prior && !(prior instanceof EmptyCheckpoint) && scope.selected.includes(prior.step)) {
    const key = prior.step
    recoverSkPublication(dir,key+'.json',row=>{
      if (row.attempt!==prior.attempt || prior.acknowledged?.[key]) return false
      const receipt = validateSkReceipt(row,dir,key,scope)
      checkSkBatchRecords(dir,prior,scope,true,receipt)
      return true
    })
  }
  if (!prior || prior instanceof EmptyCheckpoint || prior.step!=='complete')
    return checkSkBatchRecords(dir,prior,scope,true)
  const path = join(dir,'progress.json')
  const info = lstatSync(path)
  const text = readFileSync(path,'utf8')
  if (!isDeepStrictEqual(JSON.parse(text),prior)) throw Error('Changed checkpoint: '+path)
  // keep all receipt claims until validation succeeds, including on repeated failed resumes
  const reopened = {...prior, updated:Math.max(prior.updated,Date.now()), step:'incomplete'}
  const validate = ()=>{
    checkSkScope(join(dir,'scope.json'),scope)
    if (readSkAttempt(dir,prior.attempt,scope).started!==prior.started) throw Error('Changed batch attempt')
  }
  try {
    publishSkFile(path,reopened,{prior,phase:'reopening batch progress',validate})
  } catch (error) {
    if (unchanged(path,info,text)) revokeProgress(path,info,reopened,undefined,text)
    throw error
  }
  // retain the original attempt and receipt ownership checks even after clearing the verdict
  const {acknowledged} = checkSkBatchRecords(dir,prior,scope,true)
  return {progress:reopened,acknowledged}
}

if (sk && process.env.MSIS3_DEADLINE_MS!==undefined) parseDeadline(process.env.MSIS3_DEADLINE_MS)
process.env.MSIS3_BATCH_ID = id
process.env.MSIS3_PROGRESS = join(out,'batches',id,'progress.json')
limitBudget(minutes*60)

try {
  admit(gl==='gl-egl',sk?{allowExpired:true}:undefined)
  if (sk) {
    checkSkBudget('startup')
    ensureChildCleanup()
  }
  const catalog:Spec[] = sk
    ? runSkSync('listing cases',()=>list(Math.max(1,checkSkBudget('listing cases'))).cases)
    : list().cases
  const selected = values.case==='all' ? catalog.map(item=>item.id) : values.case.split(',')
  if (!selected.length || new Set(selected).size!==selected.length) throw Error('Expected unique cases')
  for (const key of selected) {
    const spec = catalog.find(item=>item.id===key)
    if (!spec) throw Error('Unknown case '+key)
    const required = spec.requiredFlags?.map(flag=>flag.slice(2)) ?? spec.requirements!.inputs
    for (const input of required) {
      const flag = input==='play' ? 'play-artifact' : input
      if (!values[flag]) throw Error(key+' requires --'+flag)
    }
  }
  const implicitManifest = sk && suite==='scratch' && values.compact && values.manifest===undefined
  if (values.compact && !values.manifest) {
    const adjacent = resolve(values.compact).replace(/\.sb3$/i,'.json')
    if (implicitManifest || existsSync(adjacent)) values.manifest = adjacent
  }
  const args = ['--gl',gl]
  if (prototype) args.push('--prototype')
  for (const flag of [...inputs,...flags]) if (values[flag])
    args.push('--'+flag,inputs.includes(flag)?resolve(values[flag]):values[flag])

  const scope:SkScope = {suite,selected,args}
  const attempt = randomUUID()
  let resumedDir:string|undefined
  let saved:{progress?:PriorCheckpoint, acknowledged:Record<string,string>}|undefined
  if (sk && resume) {
    resumedDir = openSkBatchDir(out,id,true)
    const resumedScope = join(resumedDir,'scope.json')
    if (lstatSync(resumedScope,{throwIfNoEntry:false})) {
      const existingDir = resumedDir
      runSkSync('checking batch scope',()=>{
        // older scopes omitted the adjacent receipt. keep the original identity but pass its path to scratch
        const legacy = implicitManifest ? {...scope,args:args.toSpliced(args.indexOf('--manifest'),2)} : undefined
        recoverSkPublication(existingDir,'scope.json',(row,temp)=>{
          if (!isDeepStrictEqual(row,scope) && !isDeepStrictEqual(row,legacy)) return false
          checkInitialScope(existingDir,temp)
          return true
        })
        if (legacy && isDeepStrictEqual(readOwnedSkJson(resumedScope,'batch scope'),legacy)) scope.args = legacy.args
        checkSkScope(resumedScope,scope)
      })
      saved = runSkSync('checking saved batch records',()=>resumeSkBatch(existingDir,id,scope))
    }
  }
  if (sk) runSkSync('asset preflight',()=>{
    delete process.env.MSIS3_SK_INCOMPLETE_AUDIO
    preflight(assetScope)
  })
  const started = Date.now()
  const dir = resumedDir ?? (sk ? openSkBatchDir(out,id,!!resume) : batchDir(out,id,!!resume))
  const scopeFile = join(dir,'scope.json')
  if (!saved) {
    if (sk) runSkSync('binding batch scope',()=>bindSkScope(dir,scopeFile,scope,!!resume))
    else if (!resume) atomic(scopeFile,scope)
    else if (JSON.stringify(JSON.parse(readFileSync(scopeFile,'utf8')))!==JSON.stringify(scope)) throw Error('Batch scope changed')
    if (sk) saved = runSkSync('checking saved batch records',()=>
      checkSkBatchRecords(dir,checkSkProgress(dir,id,scope),scope,!!resume))
  }
  const acknowledged = saved?.acknowledged ?? {}

  const browser = sk
    ? runSkSync('probing browser',()=>probeBrowserRendererIdentity(toolkit,{...process.env,OBSERVE_BROWSER_CHANNEL:'',OBSERVE_GL_BACKEND:gl}))
    : probeBrowserRendererIdentity(toolkit,{...process.env,OBSERVE_BROWSER_CHANNEL:'',OBSERVE_GL_BACKEND:gl})
  const {readIdentity} = sk
    ? await runSkAsync('loading toolkit',()=>import('../core/toolkit.mjs'))
    : await import('../core/toolkit.mjs')
  const sources = ['tools/core','tools/verify/cases.ts','tools/verify/case-proof.ts','tools/verify/browser.ts',
    'tools/verify/entry.ts','tools/verify/batch.ts','tools/gate/checkpoints.ts',
    ...readdirSync(import.meta.dirname).filter(n=>n.startsWith(suite)&&n.endsWith('.ts')).sort().map(n=>'tools/verify/'+n),
    ...(suite==='player'?['web','tools/play','package.json']:sk?['tools/compact/pack-sk.ts']:
      ['tools/release','tools/gate/gate-policy.mjs','tools/replay/tape.mjs','zones/hydrocity/tapes/act1-boss-skip.json'])]
  if (!browser.executable) throw Error('Cannot identify Chromium executable')
  const binary = sk
    ? await runSkAsync('hashing browser',()=>hashFile(browser.executable!))
    : await hashFile(browser.executable)
  const gpu = gl==='swiftshader' ? null : sk
    ? runSkSync('probing gpu',()=>execFileSync('nvidia-smi',
      ['--query-gpu=uuid,driver_version','--format=csv,noheader'],
      {encoding:'utf8',timeout:Math.min(5000,Math.max(1,checkSkBudget('probing gpu')))}).trim())
    : execFileSync('nvidia-smi',
      ['--query-gpu=uuid,driver_version','--format=csv,noheader'],{encoding:'utf8',timeout:5000}).trim()

  async function identity(phase = 'verifying campaign inputs') {
    const files:Record<string,string> = {}
    for (const file of sources) {
      if (sk) checkSkBudget(phase)
      files[file] = await artifactDigest(join(root,file))
    }
    for (const flag of inputs) if (values[flag]) {
      if (sk) checkSkBudget(phase)
      files[flag] = await artifactDigest(values[flag],flag==='export')
    }
    if (values.offline && existsSync(values.offline+'.receipt.json')) {
      if (sk) checkSkBudget(phase)
      files.offlineReceipt = await hashFile(values.offline+'.receipt.json')
    }
    if (sk) checkSkBudget(phase)
    const campaign = sk ? await skInputs(assetScope!,suite,values) : undefined
    if (sk) checkSkBudget(phase)
    return {...scope,browser,binary,gpu,files,campaign,toolkit:await readIdentity(),node:process.version,platform:process.arch}
  }
  const initial = sk
    ? await runSkAsync('verifying campaign inputs',()=>identity('verifying campaign inputs'))
    : await identity()
  const binding = sk ? {archive:initial.campaign!.archive!,prototype:!!prototype,gl,
    compact:values.compact && resolve(values.compact),manifest:values.manifest && resolve(values.manifest),
    exportDir:values.export && resolve(values.export),offlineHtml:values.offline && resolve(values.offline)} : undefined
  const validateScope = ()=>checkSkScope(scopeFile,scope)
  const validateAttempt = ()=>{
    validateScope()
    if (!isDeepStrictEqual(readSkAttempt(dir,attempt,scope),{started,...initial}))
      throw Error('Changed batch attempt')
  }
  if (sk) publishSkFile(join(dir,attempt+'.json'),{started,...initial},{phase:'recording attempt',validate:validateScope})
  else atomic(join(dir,attempt+'.json'),{started,...initial})

  const passed:string[] = [], reused:string[] = []
  let lastProgress:PriorCheckpoint|undefined = saved?.progress
  function validateProgress() {
    validateAttempt()
    const checked = new Map<string,Record<string,any>>()
    for (const [key,stamp] of Object.entries(acknowledged)) {
      const receipt = checkSkCaseReceipt(dir,key,scope)
      if (!receipt || digest(JSON.stringify(receipt))!==stamp)
        throw Error('Changed or incomplete receipt for '+key)
      checked.set(key,receipt)
    }
    for (const key of passed) {
      const receipt = checked.get(key)
      if (!receipt || receipt.attempt!==attempt || receipt.identity!==digest(JSON.stringify({key,...initial})))
        throw Error('Changed or incomplete receipt for '+key)
    }
    for (const key of reused) {
      const receipt = checked.get(key)
      if (!receipt || receipt.attempt===attempt || receipt.identity!==digest(JSON.stringify({key,...initial})))
        throw Error('Changed or incomplete receipt for '+key)
    }
  }
  function writeSkProgress(step:string,remaining:string[]) {
    const phase = step==='complete' ? 'publishing complete progress' : 'updating progress for '+step
    const progressFile = join(dir,'progress.json')
    const now = Date.now()
    checkSkBudget(phase,0,now)
    const record = {batch:id,action:suite,attempt,started,updated:Math.max(started,now),step,
      passed:[...passed],reused:[...reused],remaining:[...remaining],acknowledged:{...acknowledged}}
    const prior = lastProgress
    const fallback = prior && !(prior instanceof EmptyCheckpoint) && prior.step!=='complete' ? prior : undefined
    publishSkFile(progressFile,record,{
      prior,phase,final:step==='complete',validate:validateProgress,
      revoke:prior===undefined ? undefined : (info,fd,_links,text)=>revokeProgress(progressFile,info,fallback,fd,text),
    })
    lastProgress = record
  }
  function note(step:string,remaining:string[]) {
    if (sk) writeSkProgress(step,remaining)
    else atomic(join(dir,'progress.json'),{batch:id,action:suite,attempt,started,updated:Date.now(),step,passed,reused,remaining})
    console.log(id,step,remaining.length,'remaining')
  }

  for (const [i,key] of selected.entries()) {
    note(key,selected.slice(i))
    const stamp = digest(JSON.stringify({key,...initial}))
    if (resume) {
      if (sk) {
        const prior = runSkSync('checking '+key,()=>checkSkCaseReceipt(dir,key,scope))
        if (prior && prior.attempt!==attempt && prior.identity===stamp &&
            acknowledged[key]===digest(JSON.stringify(prior)) &&
            await runSkAsync('reusing '+key,()=>canReuseCase(dir,suite,key,stamp,binding)) &&
            isDeepStrictEqual(runSkSync('rechecking '+key,()=>checkSkCaseReceipt(dir,key,scope)),prior)) {
          reused.push(key)
          continue
        }
        if (acknowledged[key]) {
          delete acknowledged[key]
          writeSkProgress(key,selected.slice(i))
        }
      } else if (await canReuseCase(dir,suite,key,stamp,binding)) {
        reused.push(key)
        continue
      }
    }
    const folder = join(dir,attempt,key)
    if (sk) {
      await runBoundedSkTool(script,[...args,'--case',key,'--out',folder],key)
      const evidence = await runSkAsync('verifying '+key,()=>caseProof(folder,suite,key,binding))
      const current = await runSkAsync('rechecking inputs for '+key,()=>identity('rechecking inputs for '+key))
      if (digest(JSON.stringify({key,...current})) !== stamp) throw Error('Scenario inputs changed during '+key)
      const keyFile = join(dir,key+'.json')
      const prior = runSkSync('checking '+key,()=>checkSkCaseReceipt(dir,key,scope))
      const receipt = {status:'passed',id:key,attempt,identity:stamp,evidence}
      publishSkFile(keyFile,receipt,{
        prior,phase:'publishing '+key,validate:validateAttempt,
        revoke:(info,fd,maxLinks)=>discard(keyFile,info,maxLinks),
      })
      // only a subsequent progress write can attest that publication returned within the budget
      acknowledged[key] = digest(JSON.stringify(receipt))
      // the last case has no next step to save its acknowledgement before final verification
      if (i===selected.length-1) writeSkProgress(key,[key])
    } else {
      runTool(script,[...args,'--case',key,'--out',folder])
      const evidence = await caseProof(folder,suite,key,binding)
      if (digest(JSON.stringify({key,...await identity()})) !== stamp) throw Error('Scenario inputs changed during '+key)
      atomic(join(dir,key+'.json'),{status:'passed',id:key,attempt,identity:stamp,evidence})
    }
    passed.push(key)
  }
  if (sk) {
    const finalIdentity = await runSkAsync('rechecking campaign inputs',()=>identity('rechecking campaign inputs'))
    if (!isDeepStrictEqual(initial,finalIdentity)) throw Error('Changed campaign inputs')
    for (const key of selected) {
      const stamp = digest(JSON.stringify({key,...initial}))
      const expectCurrent = passed.includes(key)
      const hasReceipt = runSkSync('rechecking '+key,()=>checkSkCaseReceipt(dir,key,scope))
      if (!hasReceipt || hasReceipt.identity!==stamp ||
          acknowledged[key]!==digest(JSON.stringify(hasReceipt)) ||
          (expectCurrent ? hasReceipt.attempt!==attempt : !reused.includes(key) || hasReceipt.attempt===attempt) ||
          !await runSkAsync('rechecking '+key,()=>canReuseCase(dir,suite,key,stamp,binding)) ||
          !isDeepStrictEqual(runSkSync('rechecking '+key,()=>checkSkCaseReceipt(dir,key,scope)),hasReceipt))
        throw Error('Changed or incomplete evidence for '+key)
    }
  }
  note('complete',[])
} catch (error) {
  if (error instanceof SkBudgetExceededError) {
    console.error(error.message)
    process.exit(error.exitCode)
  }
  if (error instanceof ChildExitError) {
    console.error(error.message)
    process.exit(error.exitCode)
  }
  if (sk) {
    let remaining = 1
    try { remaining = parseDeadline()-Date.now() } catch {}
    if (remaining<=0) {
      console.error(new SkBudgetExceededError('completion',remaining).message)
      process.exit(DEADLINE_EXIT_CODE)
    }
  }
  throw error
}
