// tools/verify/cases.ts
// execute one real-browser scenario at a time with independently validated checkpoints

import {execFileSync} from 'node:child_process'
import {randomUUID} from 'node:crypto'
import {existsSync, readFileSync, readdirSync} from 'node:fs'
import {join, resolve} from 'node:path'
import {parseArgs} from 'node:util'
import {limitBudget, admit, checkAvailable, scratchScope} from './entry.ts'
import {atomic, batchDir, digest, hashFile, runTool} from './batch.ts'
import {artifactDigest, canReuseCase, caseProof} from './case-proof.ts'
import {probeBrowserRendererIdentity} from '../gate/checkpoints.ts'
import {toolkit} from '../core/toolkit-root.mjs'

const root = resolve(import.meta.dirname,'../..')
const [suite,...argv] = process.argv.slice(2)
if (!['scratch','player'].includes(suite)) throw Error('Expected scratch or player')
const script = join(import.meta.dirname,suite+'.ts')
function list() {
  const catalog = JSON.parse(execFileSync(process.execPath,[script,'--list'],{encoding:'utf8'}))
  for (const entry of catalog.cases) {
    if (entry.id === 'npm-play-smoke') {
      entry.requiredFlags = ['--play-artifact']
      entry.requirements.optionalInputs = ['zone']
      entry.summary = 'Run the native player with the specified --play-artifact archive and verify movement controls.'
    }
  }
  return catalog
}
if (argv.length===1 && argv[0]==='--list') {
  console.log(JSON.stringify(list(),null,2))
  process.exit(0)
}
const inputs = suite==='player' ? ['export','offline','play-artifact','remaster'] :
  ['compact','hydrocity','campaign-keys','campaign-reference','manifest']
const flags = suite==='player' ? ['zone','timeout','rounds','hold-ms'] : ['timeout-ms','cpu-throttle','transition-act']
const options = Object.fromEntries([...inputs,...flags,'gl','batch','minutes','out','case'].map(key=>[key,{type:'string' as const}]))
const {values:{resume,...raw}} = parseArgs({args:argv,options:{...options,resume:{type:'boolean'}}})
const values:Record<string,string> = raw
if (!values.case) throw Error('Choose --case ID[,ID] or --case all. Use --list for required inputs.')
checkAvailable(suite === 'scratch' ? scratchScope(argv) : undefined)
const gl = values.gl ?? 'gl-egl'
if (!['gl-egl','swiftshader'].includes(gl)) throw Error('Unknown --gl')
const minutes = Number(values.minutes ?? 10)
if (!Number.isInteger(minutes) || minutes<1 || minutes>30) throw Error('Choose 1 to 30 minutes')
const out = resolve(values.out ?? join(root,'output/verification'))
const id = values.batch ?? suite+'-'+digest(values.case).slice(0,12)
if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/.test(id)) throw Error('Invalid batch id')
process.env.MSIS3_BATCH_ID = id
process.env.MSIS3_PROGRESS = join(out,'batches',id,'progress.json')
limitBudget(minutes*60)
admit(gl==='gl-egl')
const started = Date.now()
type Spec = {id:string, requiredFlags?:string[], requirements?:{inputs:string[]}}
const catalog:Spec[] = list().cases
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
if (values.compact && !values.manifest) {
  const adjacent = resolve(values.compact).replace(/\.sb3$/i,'.json')
  if (existsSync(adjacent)) values.manifest = adjacent
}
const args = ['--gl',gl]
for (const flag of [...inputs,...flags]) if (values[flag])
  args.push('--'+flag,inputs.includes(flag)?resolve(values[flag]):values[flag])
const scope = {suite,selected,args}
const attempt = randomUUID()
const dir = batchDir(out,id,!!resume)
const scopeFile = join(dir,'scope.json')
if (!resume) atomic(scopeFile,scope)
else if (JSON.stringify(JSON.parse(readFileSync(scopeFile,'utf8')))!==JSON.stringify(scope)) throw Error('Batch scope changed')
const browser = probeBrowserRendererIdentity(toolkit,{...process.env,OBSERVE_BROWSER_CHANNEL:'',OBSERVE_GL_BACKEND:gl})
const {readIdentity} = await import('../core/toolkit.mjs')
const sources = ['tools/core','tools/verify/cases.ts','tools/verify/case-proof.ts','tools/verify/browser.ts',
  'tools/verify/entry.ts','tools/verify/batch.ts','tools/gate/checkpoints.ts',
  ...readdirSync(import.meta.dirname).filter(n=>n.startsWith(suite)&&n.endsWith('.ts')).sort().map(n=>'tools/verify/'+n),
  ...(suite==='player'?['web','tools/play','package.json']:['tools/release','tools/gate/gate-policy.mjs','tools/replay/tape.mjs','zones/hydrocity/tapes/act1-boss-skip.json'])]
if (!browser.executable) throw Error('Cannot identify Chromium executable')
const binary = await hashFile(browser.executable)
const gpu = gl==='swiftshader' ? null : execFileSync('nvidia-smi',
  ['--query-gpu=uuid,driver_version','--format=csv,noheader'],{encoding:'utf8',timeout:5000}).trim()
async function identity() {
  const files:Record<string,string> = {}
  for (const file of sources) files[file] = await artifactDigest(join(root,file))
  for (const flag of inputs) if (values[flag]) files[flag] = await artifactDigest(values[flag],flag==='export')
  if (values.offline && existsSync(values.offline+'.receipt.json')) {
    files.offlineReceipt = await hashFile(values.offline+'.receipt.json')
  }
  return {suite,args,browser,binary,gpu,files,toolkit:await readIdentity(),node:process.version,platform:process.arch}
}
const initial = await identity()
atomic(join(dir,attempt+'.json'),{started,...initial})
const passed:string[] = [], reused:string[] = []
function note(step:string,remaining:string[]) {
  atomic(join(dir,'progress.json'),{batch:id,action:suite,attempt,started,updated:Date.now(),step,passed,reused,remaining})
  console.log(id,step,remaining.length,'remaining')
}
for (const [i,key] of selected.entries()) {
  note(key,selected.slice(i))
  const stamp = digest(JSON.stringify({key,...initial}))
  if (resume && await canReuseCase(dir,suite,key,stamp)) { reused.push(key); continue }
  const folder = join(dir,attempt,key)
  runTool(script,[...args,'--case',key,'--out',folder])
  const evidence = await caseProof(folder,suite,key)
  if (digest(JSON.stringify({key,...await identity()})) !== stamp) throw Error('Scenario inputs changed during '+key)
  atomic(join(dir,key+'.json'),{status:'passed',id:key,attempt,identity:stamp,evidence})
  passed.push(key)
}
note('complete',[])
