// tools/verify/run.ts
// preview actual coverage and resume one bounded workload against the selected frozen baseline

import {existsSync, readFileSync, readdirSync} from 'node:fs'
import {resolve, join} from 'node:path'
import {parseArgs} from 'node:util'
import {randomUUID} from 'node:crypto'
import {limitBudget, admit, checkAvailable, preflight} from './entry.ts'
import {atomic, batchDir, checkBaseline, digest, runTool} from './batch.ts'

const root = resolve(import.meta.dirname, '../..')
const [mode,...args] = process.argv.slice(2)
if (args.some(arg=>arg==='--campaign' || arg.startsWith('--campaign='))) {
  const {runSkGate} = await import('../gate/sk-gate.ts')
  await runSkGate(mode,args)
  process.exit(0)
}
const {all,matrix,repairs,repairMatrix} = await import('./plan.ts')
const {values} = parseArgs({args, options: {
  zones:{type:'string'}, tapes:{type:'string'}, pre:{type:'string'}, out:{type:'string'},
  minutes:{type:'string'}, tier:{type:'string'}, label:{type:'string'}, soak:{type:'boolean'},
  batch:{type:'string'}, resume:{type:'boolean'}, inspect:{type:'boolean'}, prepare:{type:'boolean'},
  freeze:{type:'string'}, cold:{type:'boolean'}, repairs:{type:'boolean'},
}})
const preview = mode === 'plan'
const tier = preview ? values.tier ?? 'focused' : mode
if (!['focused','integrated','release'].includes(tier)) throw Error('Choose focused, integrated or release')
const focused = tier === 'focused', release = tier === 'release'
if (values.repairs && (tier!=='integrated' || values.zones || values.tapes)) throw Error('Use integrated --repairs alone')
const zones = values.repairs ? ['icecap','multi'] : values.zones?.split(',') ?? (focused ? ['hydrocity'] : [...all])
if (zones.some(z=>!all.includes(z)) || new Set(zones).size!==zones.length) throw Error('Choose unique zones from '+all.join(', '))
if (release && (values.zones || values.tapes)) throw Error('Release checks require the full scope')
if (!focused && values.tapes) throw Error('Use focused for selected tapes')
if (!release && (values.soak || values.freeze || values.prepare)) throw Error('Use release for soak, preparation or freeze')
if ([values.soak, values.freeze !== undefined, values.prepare].filter(Boolean).length>1) throw Error('Choose one release operation')
if (!preview && (values.tier || values.inspect)) throw Error('--tier and --inspect are for verify:plan')
if (focused && (zones.length !== 1 || zones.includes('multi'))) throw Error('Choose one standalone zone for focused checks')
if (tier === 'integrated' && !zones.includes('multi')) zones.push('multi')
const tapeDir = join(root,'zones',zones[0],'tapes')
const names = values.tapes?.split(',') ?? (existsSync(join(tapeDir,'smoke.json')) ? ['smoke'] :
  readdirSync(tapeDir).filter(n=>/^act\d+-smoke\.json$/.test(n)).sort().map(n=>n.slice(0,-5)))
if (focused && !names.length) throw Error('Choose a tape with --tapes')
if (new Set(names).size!==names.length) throw Error('Duplicate tape')
const minutes = Number(values.minutes ?? (focused ? 10 : 30))
if (!Number.isSafeInteger(minutes) || minutes<1 || minutes>(focused?10:30)) throw Error('Budget must be 1–10 minutes interactive or 1–30 explicit')
const limits = {jobs:1, minutes, tier, soak:!!values.soak}
const out = resolve(values.out ?? join(root,'output/verification'))
const pre = values.pre && resolve(values.pre)
const scope = {tier,zones,tapes:values.repairs?repairs:focused?names:undefined,pre,cold:!!values.cold,
  freeze:values.freeze && resolve(values.freeze),prepare:!!values.prepare}
const batch = values.batch ?? values.label ?? tier+'-'+digest(JSON.stringify(scope)).slice(0,12)
if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/.test(batch)) throw Error('Invalid batch id')
if (!preview || values.inspect) checkAvailable(focused ? zones[0] : undefined)
if (!preview && !values.prepare && !values.freeze && (!pre || !existsSync(join(pre,'shas.txt')))) {
  throw Error('Supply --pre DIR naming a frozen baseline')
}
if (!preview || values.inspect) {
  limitBudget(minutes*60)
  process.env.MSIS3_BATCH_ID = batch
  process.env.MSIS3_PROGRESS = join(out,'batches',batch,'progress.json')
  admit(!preview && !values.prepare && !values.freeze && process.env.OBSERVE_GL_BACKEND === 'gl-egl')
}
const work = values.repairs ? repairMatrix() : matrix(zones, !!values.soak, focused?names:undefined)
const {plan} = work
const keys = plan.filter(p=>!p.control).flatMap(p=>p.profiles.map(a=>p.zone+'/'+a.id))
const action = values.repairs ? 'repairs' : values.prepare ? 'prepare' : values.freeze ? 'freeze' : values.soak ? 'soak' : tier
if (preview) {
  if (values.inspect) {
    const {inspectBuild} = await import('../gate/archive-reuse.ts')
    for (const row of plan) {
      const inspected = await inspectBuild(row.zone,row.profiles.map(p=>p.id))
      for (const profile of row.profiles) profile.reuse = inspected.missing.includes(profile.id)
        ? 'build' : inspected.certified ? 'certified' : 'built'
    }
  }
  const profiles = plan.flatMap(p=>p.profiles)
  const durations = join(out,'batches',batch,'durations.json')
  const history = existsSync(durations) ? JSON.parse(readFileSync(durations,'utf8')) : {}
  const archiveWork = profiles.filter(p=>['missing','build'].includes(p.reuse)).length
  const known = plan.flatMap(row=>row.profiles.map(p=>[row.zone+'/'+p.id,p.reuse]))
  const measured = known.filter(([key,reuse])=>reuse==='build' && history[key])
  const cost = {estimatedBuildSeconds:measured.length ? measured.reduce((s,[k])=>s+history[k],0) : null,
    measuredBuilds:measured.length, archiveWork, candidates:profiles.filter(p=>p.reuse==='unverified').length,
    comparisons:values.prepare || values.freeze ? 0 : work.comparisons, observedSeconds:history}
  console.log(JSON.stringify({limits,batch,action,cost,...work},null,2))
  process.exit(0)
}

// scope and progress are written before the gate has a chance to check its own log path
if (scope.freeze) {
  const {validateExplicitLogsDir} = await import('../gate/archive-reuse.ts')
  await validateExplicitLogsDir(scope.freeze, join(out, 'batches', batch))
}
const dir = batchDir(out, batch, !!values.resume)
const binding = join(dir,'scope.json')
if (values.resume) {
  if (JSON.stringify(JSON.parse(readFileSync(binding,'utf8'))) !== JSON.stringify(scope)) throw Error('Batch scope changed')
} else atomic(binding,scope)
const attempt = (values.label ?? batch)+'-'+randomUUID()
if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]+$/.test(attempt)) throw Error('Invalid label')
const started = Date.now()
const progress = join(dir,'progress.json')
const executed:string[] = [], reused:string[] = []
const note = (step:string, remaining:string[]) => {
  atomic(progress,{batch,attempt,action,step,executed,reused,remaining,started,updated:Date.now()})
  console.log(batch, step, remaining.length, 'remaining')
}
const record = join(dir,attempt+'.json')
atomic(record,{limits,scope,action,attempt,batch,started,keys,counts:work.counts})
note('preflight',keys)
preflight(focused?zones[0]:undefined,release || !!values.freeze)
const baseline = pre ? await checkBaseline(pre,keys) : undefined
if (baseline) console.log('Verified baseline',baseline)
const controls = plan.filter(p=>p.control)
const gate = join(root,'tools/gate/gate.mjs')
const build = join(root,'tools/build/build.mjs')
// * the gate only picks builds of the current inputs, so the release's own inputs before & after mean its own builds.
// the freeze checks this itself
const {zoneBuildRunId} = await import('../build/build-inputs.mjs')
const inputIds = async () => release && !values.freeze
  ? Promise.all(zones.map(zone=>zoneBuildRunId(zone,{released:true}))) : []
const inputsBefore = await inputIds()
const durations = join(dir,'durations.json')
const times = existsSync(durations) ? JSON.parse(readFileSync(durations,'utf8')) : {}
const order = (name:string) => name==='icecap' ? 0 : name==='hydrocity' ? 1 : name==='multi' ? 3 : 2
const todo = values.prepare ? [...plan].sort((a,b)=>order(a.zone)-order(b.zone)) : controls
const {inspectBuild,certifyArgs} = await import('../gate/archive-reuse.ts')
const pending:string[] = []
const projects = []
for (const row of todo) {
  const ids = row.profiles.map(p=>p.id)
  const state = await inspectBuild(row.zone,ids)
  const tasks = [...state.missing]
  if (!row.control && !state.certified) tasks.push('certify')
  for (const id of [...ids,...(row.control?[]:['certify'])]) {
    if (!tasks.includes(id)) reused.push(row.zone+'/'+id)
  }
  pending.push(...tasks.map(id=>row.zone+'/'+id))
  projects.push({row,ids,tasks})
}
for (const {row,ids,tasks} of projects) {
  for (const id of tasks) {
    const key = row.zone+'/'+id
    const cert = id==='certify'
    note((cert?'certify '+row.zone:'build '+key),pending)
    const start = Date.now()
    if (cert) {
      const [tool,...args] = certifyArgs(row.zone)
      runTool(join(root,tool),args)
    } else runTool(build,['--zone',row.zone,'--archive',id])
    times[key] = (Date.now()-start)/1000
    atomic(durations,times)
    executed.push(key)
    pending.shift()
  }
  if (tasks.length) {
    note('validate '+row.zone,[row.zone+'/validate',...pending])
    const state = await inspectBuild(row.zone,ids)
    if (state.missing.length || (!row.control && !state.certified)) {
      throw Error('Invalid output after '+row.zone+': '+(state.missing.join(', ')||'certification'))
    }
    note('validated '+row.zone,pending)
  }
}
if (values.freeze) {
  note('freeze',keys)
  runTool(gate,['--freeze',resolve(values.freeze),'--zones',zones.join(',')])
} else if (!values.prepare) {
  const flags = values.repairs ? ['--lanes','1','--tier','soak','--final','--no-skip-identical','--tapes',repairs.join(',')] :
    focused ? ['--build-focused','--lanes','1','--tapes',names.join(',')] :
    ['--tier',values.soak?'soak':'acceptance','--tier-check','--final']
  if (tier === 'integrated' && controls.length) flags.push('--comparison-controls')
  if (values.repairs) process.env.MSIS3_REPAIR_REVIEW = '1'
  else delete process.env.MSIS3_REPAIR_REVIEW
  if (values.cold || values.repairs) flags.push('--trace-cache','off')
  // save failed pairs from the first attempt so a bounded release can recheck them on resume
  if (release && !values.cold) process.env.MSIS3_KEEP_FAILURES ??= '1'
  // the gate reserves its own shutdown time when keeping failures
  if (process.env.MSIS3_KEEP_FAILURES !== '1') {
    process.env.MSIS3_DEADLINE_MS = String(Number(process.env.MSIS3_DEADLINE_MS)-5000)
  }
  process.env.MSIS3_CHECKPOINT_DIR = join(dir,'proof')
  process.env.MSIS3_RESUME = values.resume ? '1' : '0'
  note('gate',Object.entries(work.lanes).flatMap(([lane,items])=>items.map(id=>lane+'/'+id)))
  runTool(gate,['--jobs','1','--zones',zones.join(','),'--pre',pre!,'--out',out,'--label',attempt,...flags])
  const report = JSON.parse(readFileSync(join(out,'gate',attempt,'coverage.json'),'utf8'))
  if (report.deadlineHit || report.failures || report.remaining.length || report.journal.length !== work.comparisons)
    throw Error('Gate did not finish the planned matrix')
  for (const lane of new Set([...Object.keys(work.counts),...Object.keys(report.lanes)])) {
    const row = report.lanes[lane]
    if (!row || row.planned !== (work.counts[lane] ?? 0) || row.executed+row.reused+row.skipped !== row.planned)
      throw Error('Gate coverage differs from plan in L'+lane)
  }
}
if (JSON.stringify(await inputIds()) !== JSON.stringify(inputsBefore)) throw Error('Build inputs changed during the release check')
note('complete',[])
atomic(record,{limits,scope,action,attempt,batch,started,keys,counts:work.counts,executed,reused,baseline,finished:Date.now(),exit:0})
