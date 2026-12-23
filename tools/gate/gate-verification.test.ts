// tools/gate/gate-verification.test.ts
// keep the gate's tallies & structural verdicts bound to the archive bytes it selected, observed & froze

import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {existsSync,readFileSync,readdirSync} from 'node:fs'
import {copyFile,mkdir,mkdtemp,readFile,rm,symlink,writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {dirname,join,resolve} from 'node:path'
import test,{type TestContext} from 'node:test'
import {fileURLToPath} from 'node:url'
import {writePointer} from '../core/archives.mjs'
import {OBSERVE_MISMATCH} from '../replay/tape.mjs'
import {runTaskPool,certificationProblem,copyVerified,lateProblem,observedDigestProblem,structuralRequired,structuralVerdict} from './gate-verification.ts'
import type {CertificationRules,Count} from './gate-verification.ts'

const sha=(value:string|Uint8Array)=>createHash('sha256').update(value).digest('hex')

test('an observe result stands only when each run hashes to its selected side, in order',()=>{
  const a=sha('new'),b=sha('pre')
  assert.equal(observedDigestProblem({runs:[{sha256:a},{sha256:b}]},[a,b]),null)
  assert.match(observedDigestProblem({runs:[{sha256:a},{sha256:sha('other')}]},[a,b])!,/read [0-9a-f]{12} as b, not the selected [0-9a-f]{12}/)
  assert.match(observedDigestProblem({runs:[{sha256:a}]},[a,b])!,/ran 1 archives, not 2/)
})

test('a late pointer move fails only a required verdict & an archive folder claims none',()=>{
  const selected={id:'turbowarp',path:'/zone/builds/a.sb3',sha256:sha('a'),runId:'run-a'}
  assert.equal(lateProblem(selected,{...selected},true),null)
  assert.match(lateProblem(selected,{...selected,sha256:sha('b')},true)!,/pointer moved to [0-9a-f]{12} run run-a after the gate selected/)
  assert.match(lateProblem(selected,{...selected,runId:'run-b'},true)!,/run run-b after the gate selected [0-9a-f]{12} run run-a/)
  assert.match(lateProblem(selected,{error:new Error('Archive differs from its pointer')},true)!,/no longer reads back \(Archive differs/)
  // only --final or lane 8 on a latest selection turns a late problem into a failure
  const moved='the build pointer moved'
  assert.equal(structuralVerdict(moved,undefined,structuralRequired(true,false,[1,5,9])).failed,false)
  assert.equal(structuralVerdict(moved,undefined,structuralRequired(true,false,[8])).failed,true)
  assert.deepEqual(structuralVerdict(undefined,undefined,structuralRequired(false,true,[8])),{structural:{problem:'not checked (an archive folder)'},failed:false})
})

test('a skipped certification reads a toolkit change apart from a source change',async()=>{
  const calls:string[]=[]
  const rules=(replays:boolean,owned=true):CertificationRules=>({
    certificationPolicyHash:async()=>'policy',
    checkCertificationReceipt:async()=>{calls.push('owner');if(!owned)throw new Error('outside its owner')},
    profileReplaysMatch:async()=>{calls.push('replays');return replays}
  })
  const recorded={policySha256:'policy',toolkitIdentity:{head:'tk-a'}}
  const of=(liveToolkit:Record<string,unknown>,latest:Record<string,unknown>=recorded)=>
    ({zoneRoot:'/zone',names:['latest-build.json'],latest,bytes:Buffer.from(JSON.stringify(latest)),liveToolkit})
  assert.equal(await certificationProblem(of({head:'tk-a'}),rules(true)),null)
  assert.equal(await certificationProblem(of({head:'tk-b'}),rules(false)),'certified under another toolkit (head)')
  assert.equal(await certificationProblem(of({head:'tk-a'}),rules(false)),'stale certification inputs')
  assert.equal(await certificationProblem(of({head:'tk-a'},{policySha256:'policy'}),rules(true)),'certified under another toolkit (missing)')
  assert.equal(await certificationProblem(of({head:'tk-a'},{...recorded,policySha256:'old'}),rules(true)),'certification policy has changed')
  // a receipt outside its owner stops before any replay check reads under its run root
  calls.length=0
  await assert.rejects(certificationProblem(of({head:'tk-a'}),rules(true,false)),/outside its owner/)
  assert.deepEqual(calls,['owner'])
})

test('a freeze copies only the bytes its certified pick hashed to',async t=>{
  const dir=await mkdtemp(join(tmpdir(),'msis3-freeze-'))
  t.after(()=>rm(dir,{recursive:true,force:true}))
  const source=join(dir,'pick.sb3'),selected=sha('certified')
  await writeFile(source,'certified')
  await copyVerified(source,join(dir,'kept.sb3'),selected)
  assert.equal(sha(await readFile(join(dir,'kept.sb3'))),selected)
  await writeFile(source,'rebuilt')
  await assert.rejects(copyVerified(source,join(dir,'moved.sb3'),selected),/hashes to [0-9a-f]{12}, not the selected [0-9a-f]{12}/)
})

// the real gate runs from a throwaway checkout: its own modules are linked, while the children it spawns & the
// toolkit-bound modules it imports are stubs that hash what they read & take their checkout state from state.json
const tools=resolve(dirname(fileURLToPath(import.meta.url)),'..')
const LINKED=['verify/entry.ts','gate/gate-verification.ts','gate/gate-policy.mjs','replay/observe-core.mjs','core/toolkit-root.mjs','core/engine.mjs','core/limits.mjs','core/archives.mjs','replay/tape.mjs']
const STATE="import {existsSync,readFileSync} from 'node:fs'\nconst state=()=>JSON.parse(readFileSync(new URL('../../state.json',import.meta.url),'utf8'))\n"
const STUBS:Record<string,string>={
  'gate/archive-reuse.ts':`import {certificationProblem} from './gate-verification.ts'
import * as rules from '../certify/certification-profile.mjs'
import {readIdentity} from '../core/toolkit.mjs'
import {readPointer} from '../core/archives.mjs'
import {zoneBuildRunId} from '../build/build-inputs.mjs'
export async function inspectBuild(zone, ids) {
  const run = await zoneBuildRunId(zone)
  const missing = []
  for (const id of ids) {
    const pick = await readPointer(new URL('../../zones/'+zone,import.meta.url).pathname,id).catch(()=>null)
    if (pick?.pointer.buildRunId !== run || pick.pointer.zones?.some(entry=>entry.source)) missing.push(id)
  }
  const file = new URL('../../zones/'+zone+'/evidence/latest-certification.json',import.meta.url)
  const bytes = await import('node:fs/promises').then(fs=>fs.readFile(file)).catch(()=>null)
  const certified = bytes && !missing.length && !await certificationClosureProblem(zone,JSON.parse(bytes),bytes)
  return {missing,kept:missing.length ? null : run,certified}
}
export async function certificationClosureProblem(zone, latest, bytes) {
  return certificationProblem({zoneRoot:new URL('../../zones/'+zone,import.meta.url).pathname,
    names:['latest-build.json'],latest,bytes,liveToolkit:await readIdentity()}, rules)
}
`,
  'core/toolkit.mjs':STATE+'export const checkToolkitDistribution=async()=>({})\nexport const readIdentity=async()=>state().toolkit\n',
  'build/build-inputs.mjs':STATE+'export const zoneBuildRunId=async(zone)=>(state().zoneRuns?.[zone]??state().runId)+"-"+state().toolkit.head\n',
  'certify/certification-profile.mjs':STATE+"export const certificationPolicyHash=async()=>'policy'\nexport const checkCertificationReceipt=async()=>null\nexport const profileReplaysMatch=async()=>state().replays\n",
  'certify/certify.mjs':'process.exit(0)\n',
  'replay/reach-check.mjs':`import {readdirSync,readFileSync} from 'node:fs'
import {join} from 'node:path'
const value=name=>process.argv[process.argv.indexOf(name)+1]
const dir=value('--traces'),zone=value('--zone')
const files=readdirSync(dir).filter(name=>name.startsWith(zone+'-')&&name.endsWith('.json'))
if(!files.length){console.error('no observe trace of '+zone);process.exit(1)}
for(const file of files){
  const data=JSON.parse(readFileSync(join(dir,file),'utf8'))
  if(!data.traces?.[0]?.ticks?.length){console.error(file+' missing trace');process.exit(1)}
}
console.log('total: '+JSON.stringify({files:files.length,ticks:60,cells:100,wet:0,violations:0,wetSlotsChecked:false}))
`,
  'replay/observe.mjs':`import {readFileSync,writeFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {OBSERVE_OUT_VERSION} from './tape.mjs'
const value=name=>{const i=process.argv.indexOf(name);return i>=0?process.argv[i+1]:undefined}
const sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const countExpect=path=>Object.values(JSON.parse(readFileSync(path,'utf8')).expect??{}).reduce((n,fields)=>n+Object.keys(fields??{}).length,0)
const traceShas=(process.env.GATE_TEST_TRACE_SHAS??'').split(',').filter(Boolean)
const runs=[value('--artifact'),value('--compare')].map((path,i)=>({path,lastTick:60,clock:'real',ticksPerStep:1,sha256:sha(readFileSync(path)),...(traceShas[i]?{traceSha256:traceShas[i]}:{})}))
if(process.env.GATE_TEST_OBSERVED==='swapped')runs.reverse()
const finalState={mode:'play',deaths:0,rings:0,player_x:0,player_y:0,stage_ticks:60}
const tapeA=value('--tape'),tapeB=value('--compare-tape')??tapeA
const expectOff=value('--expect')==='off'
const needA=countExpect(tapeA),needB=countExpect(tapeB)
const mode=process.env.GATE_TEST_EXPECT_MODE
let identical=true,firstDifference=null,expectSummary=undefined
if(!expectOff&&(needA>0||needB>0)){
  if(mode==='mismatch'){
    identical=false
    const miss={tick:10,kind:'expect',name:'mode',run:'a',a:'play',b:'title',at:10}
    firstDifference=miss
    expectSummary={checked:[needA,needB],mismatches:[miss]}
  }else if(mode==='empty-diff'){
    identical=false
    firstDifference={tick:10,kind:'variable',name:'x',a:1,b:2}
    expectSummary={checked:[needA,needB],mismatches:[]}
  }else if(mode!=='missing'){
    expectSummary={checked:[needA,needB],mismatches:[]}
  }
}
const tracesMode=value('--traces')??'none'
const traces=tracesMode==='none'?undefined:[{
  initial:{vars:{camera_x:0,camera_y:0,s3k_water_visual_y:0,s3k_act:1,mode_active:1}},
  ticks:[{t:process.env.GATE_TEST_TRUNCATED_TRACE==='1'?10:60}]
}]
const summary={identical,ticks:60,runs,finalState,externalRequests:0,...(firstDifference?{firstDifference}:{}),...(expectSummary?{expect:expectSummary}:{})}
writeFileSync(value('--out'),JSON.stringify({version:OBSERVE_OUT_VERSION,summary,differences:[],differingTicks:{},...(traces?{traces}:{})}))
process.exit(identical?0:1)
`,
  'replay/count-blocks.mjs':`import {readFileSync,renameSync,writeFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {basename} from 'node:path'
const value=name=>process.argv[process.argv.indexOf(name)+1],sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const state=new URL('../../state.json',import.meta.url),next=new URL('../../state-'+process.pid+'.json',import.meta.url)
if(process.env.GATE_TEST_LATE){writeFileSync(next,JSON.stringify({...JSON.parse(readFileSync(state,'utf8')),runId:'run-b'}));renameSync(next,state)}
const foreign=process.env.GATE_TEST_FOREIGN_TAPE===basename(value('--tape'),'.json')
writeFileSync(value('--out'),JSON.stringify({archive:process.argv[2],archiveSha256:sha(foreign?'foreign':readFileSync(process.argv[2])),blocksPerStep:{mean:10,p95:20},state:{mode:'play',x:0,ticks:60},track:{mode:[[0,60,'play']]}}))
`,
  'build/size.mjs':`import {existsSync,readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
const bytes=process.env.GATE_TEST_FOREIGN_SIZE?'foreign':readFileSync(process.argv[2])
console.log(JSON.stringify({archiveSha256:createHash('sha256').update(bytes).digest('hex'),groups:{groups:[{textureBytes:0,pcmBytes:0}]},projectJsonBytesSent:0,targets:[{costumes:0}]}))
`
}
type FixtureState={runId:string;zoneRuns?:Record<string,string>;toolkit:Record<string,string>;replays:boolean}
const FRESH:FixtureState={runId:'run-a',toolkit:{head:'tk-a'},replays:true}
const BUILD_RUN_ID=FRESH.runId+'-'+FRESH.toolkit.head
const setState=(root:string,state:FixtureState)=>writeFile(join(root,'state.json'),JSON.stringify(state))
// an empty zip whose comment tells the two sides apart (lane 9 reads its central directory)
const emptyZip=(comment:string)=>Buffer.concat([Buffer.from([0x50,0x4b,0x05,0x06]),Buffer.alloc(16),Buffer.from([comment.length,0]),Buffer.from(comment)])

// one zone w/ a certified latest build of run-a & an archive-folder pre side; it has a bare & an act smoke tape & a
// boss tape, and its policy's vanilla tapes are the act smoke & the boss
async function fixture(t:TestContext) {
  const root=await mkdtemp(join(tmpdir(),'msis3-gate-'))
  t.after(()=>rm(root,{recursive:true,force:true}))
  const zone=join(root,'zones','fixture'),built=emptyZip('new'),before=emptyZip('pre'),builtSha256=sha(built)
  for(const dir of ['tools/verify','tools/gate','tools/core','tools/replay','tools/build','tools/certify','pre/archives','zones/fixture/tapes','zones/fixture/builds'])await mkdir(join(root,dir),{recursive:true})
  await copyFile(join(tools,'gate','gate.mjs'),join(root,'tools','gate','gate.mjs'))
  for(const name of LINKED)await symlink(join(tools,name),join(root,'tools',name))
  for(const [name,source] of Object.entries(STUBS))await writeFile(join(root,'tools',name),source)
  await setState(root,FRESH)
  await writeFile(join(zone,'manifest.json'),JSON.stringify({archives:[{profile:'turbowarp',acts:[1,2]}]}))
  for(const tape of ['smoke','act2-smoke','act1-boss'])await writeFile(join(zone,'tapes',tape+'.json'),'{"inputs":[]}')
  await writeFile(join(zone,'tapes','gate.json'),JSON.stringify({stepTapes:['act2-smoke','act1-boss']}))
  await writeFile(join(zone,'builds','fixture-turbowarp.sb3'),built)
  await writeFile(join(root,'pre','archives','fixture-turbowarp-'+sha(before).slice(0,12)+'.sb3'),before)
  await writePointer(zone,'turbowarp',{profile:'turbowarp',acts:[1,2],destination:'builds/fixture-turbowarp.sb3',sha256:builtSha256,buildRunId:BUILD_RUN_ID})
  const latest={status:'structurally-certified',policySha256:'policy',runRoot:join(zone,'evidence','certify'),buildRunId:BUILD_RUN_ID,toolkitIdentity:FRESH.toolkit,
    profileVerification:{turbowarp:{status:'verified',finalSha256:builtSha256,compiledSha256:sha('compiled')}}}
  await writeFile(join(zone,'evidence','latest-certification.json'),JSON.stringify(latest))
  return {root,builtSha256}
}

type VerificationEntry={sha256:string;structural:{problem?:string;finalSha256?:string};smoke:Count;gameplayComparisons:Count;planned:number;executed:number;skipped:number}
type GateRun={status:number|null;output:string;summary:string;entry:VerificationEntry;verification:Record<string,VerificationEntry>;runDir:string}
// * a harness fault (no summary or verification written) fails here, never as an expected gate failure
function gate(root:string,label:string,flags:string[],env:Record<string,string>={},zone='fixture'):GateRun {
  const argv=[join(root,'tools','gate','gate.mjs'),'--label',label,'--pre',join(root,'pre'),'--out',join(root,'out'),'--zones',zone,...flags]
  const result=spawnSync(process.execPath,argv,{encoding:'utf8',env:{...process.env,...env},timeout:120_000})
  const runDir=join(root,'out','gate',label),output=result.stdout+result.stderr
  const read=(name:string)=>{try{return readFileSync(join(runDir,name),'utf8')}catch{return assert.fail('gate '+label+' wrote no '+name+':\n'+output)}}
  const verification=JSON.parse(read('verification.json')) as Record<string,VerificationEntry>
  return {status:result.status,output,summary:read('summary.txt'),entry:verification[zone+'-turbowarp'],verification,runDir}
}
const tallies=(entry:VerificationEntry)=>({smoke:entry.smoke,gameplay:entry.gameplayComparisons})

test('the gate CLI tallies each gated vanilla & act smoke comparison once & fails ones of other bytes',async t=>{
  const {root,builtSha256}=await fixture(t),flags=['--lanes','1,5,9','--final']
  const pass=gate(root,'pass',flags)
  assert.equal(pass.status,0,pass.output)
  assert.deepEqual(tallies(pass.entry),{smoke:{passed:3,failed:0,skipped:0},gameplay:{passed:2,failed:0,skipped:0}})
  assert.equal(pass.entry.planned,5)
  assert.equal(pass.entry.executed,5)
  assert.equal(pass.entry.skipped,0)
  assert.equal(pass.entry.structural.finalSha256,builtSha256)
  assert.match(pass.summary,/^L5 fixture\/turbowarp\/act2-smoke \(vanilla\): identical/m)
  assert.match(pass.summary,/^L9 fixture-turbowarp: textures 0/m)
  assert.match(pass.summary,/: structurally certified, .* \| smoke 3 passed, 0 failed, 0 skipped \| other tapes 2 passed, 0 failed, 0 skipped \| planned 5, executed 5 \|/)
  assert.match(pass.summary,/^coverage: planned 6, executed 6, skipped 0 \| L1 3\/3, L5 2\/2, L9 1\/1/m)
  // the observer plays each pair swapped, the counter reads other bytes for the boss tape & the sizer for every archive
  const unbound=gate(root,'unbound',flags,{GATE_TEST_OBSERVED:'swapped',GATE_TEST_FOREIGN_TAPE:'act1-boss',GATE_TEST_FOREIGN_SIZE:'1'})
  assert.equal(unbound.status,1,unbound.output)
  assert.deepEqual(tallies(unbound.entry),{smoke:{passed:1,failed:2,skipped:0},gameplay:{passed:0,failed:2,skipped:0}})
  assert.equal(unbound.summary.match(/^L1 fixture\/turbowarp\/\S+: observe failed: the observer read [0-9a-f]{12} as a, not the selected [0-9a-f]{12}/gm)?.length,3)
  assert.match(unbound.summary,/^L5 fixture\/turbowarp\/act1-boss \(vanilla\): count-blocks failed: Counter archive differs from the selected digest/m)
  assert.match(unbound.summary,/^L5 fixture\/turbowarp\/act2-smoke \(vanilla\): identical/m)
  assert.match(unbound.summary,/^L9 fixture-turbowarp: size read a different archive than the selected digest/m)
  assert.match(unbound.summary,/^gate unbound: FAIL \(5 failures\)/m)
})

test('the gate CLI fails a required verdict when the build inputs change during its comparisons',async t=>{
  const {root}=await fixture(t)
  const late=gate(root,'late',['--lanes','1,5,9','--final'],{GATE_TEST_LATE:'1'})
  assert.equal(late.status,1,late.output)
  // every comparison still passes, so the late structural check alone fails the gate
  assert.deepEqual(tallies(late.entry),{smoke:{passed:3,failed:0,skipped:0},gameplay:{passed:2,failed:0,skipped:0}})
  assert.match(late.entry.structural.problem!,/build inputs changed after the gate selected run run-a/)
  assert.match(late.summary,/: NOT CERTIFIED the checkout's build inputs changed/)
  assert.match(late.summary,/^gate late: FAIL \(1 failures\)/m)
})

test('under --allow-stale the gate CLI reads a toolkit-only change apart from a source change',async t=>{
  const {root}=await fixture(t),flags=['--lanes','5','--final','--allow-stale']
  const current=gate(root,'current',flags)
  assert.equal(current.status,0,current.output)
  await setState(root,{...FRESH,toolkit:{head:'tk-b'}})
  const toolkit=gate(root,'toolkit',flags)
  assert.equal(toolkit.status,1,toolkit.output)
  assert.equal(toolkit.entry.structural.problem,'certified under another toolkit (head)')
  await setState(root,{...FRESH,runId:'run-b',replays:false})
  const source=gate(root,'source',flags)
  assert.equal(source.status,1,source.output)
  assert.match(source.entry.structural.problem!,/build inputs changed/)
  assert.doesNotMatch(source.summary,/another toolkit/)
})

test('required assertions fail fatally before water32 and water32 requires qualifying snapshots',async t=>{
  const {root}=await fixture(t),zone=join(root,'zones','fixture')
  await writeFile(join(zone,'tapes','smoke.json'),JSON.stringify({inputs:[],expect:{'10':{mode:'play'}}}))
  await writeFile(join(zone,'tapes','gate.json'),JSON.stringify({stepTapes:['act2-smoke','act1-boss'],water:{class:'water32'}}))

  const mismatch=gate(root,'assert-mismatch',['--lanes','1','--tapes','smoke','--class','water32'],{GATE_TEST_EXPECT_MODE:'mismatch'})
  assert.equal(mismatch.status,1,mismatch.output)
  assert.match(mismatch.summary,/assertions failed: expectation mismatch at tick 10 mode/)
  assert.doesNotMatch(mismatch.summary,/water32 accepted/)

  const missing=gate(root,'assert-missing',['--lanes','1','--tapes','smoke'],{GATE_TEST_EXPECT_MODE:'missing'})
  assert.equal(missing.status,1,missing.output)
  assert.match(missing.summary,/assertions failed: missing required assertions/)

  const emptyShots=gate(root,'water-empty',['--lanes','1','--tapes','smoke','--class','water32'],{GATE_TEST_EXPECT_MODE:'empty-diff'})
  assert.equal(emptyShots.status,1,emptyShots.output)
  assert.match(emptyShots.summary,/water32 refused: no qualifying snapshot differences/)
})

test('skipped identical checks count separately, L6 trace consumers never skip, truncated traces & filtered-empty fail',async t=>{
  const {root,builtSha256}=await fixture(t),zone=join(root,'zones','fixture')
  const same43=emptyZip('same-43'),same43Sha=sha(same43)
  await writeFile(join(zone,'manifest.json'),JSON.stringify({archives:[{profile:'turbowarp',acts:[1,2]},{profile:'turbowarpHfr43',acts:[1,2]}]}))
  await writeFile(join(zone,'tapes','gate.json'),JSON.stringify({stepTapes:['act2-smoke','act1-boss'],water:{reach:true}}))
  await writeFile(join(zone,'builds','fixture-turbowarp-hfr-4x3.sb3'),same43)
  await writeFile(join(root,'pre','archives','fixture-turbowarp-hfr-4x3-'+same43Sha.slice(0,12)+'.sb3'),same43)
  await writePointer(zone,'turbowarp-hfr-4x3',{profile:'turbowarpHfr43',acts:[1,2],destination:'builds/fixture-turbowarp-hfr-4x3.sb3',sha256:same43Sha,buildRunId:BUILD_RUN_ID})
  const latest={status:'structurally-certified',policySha256:'policy',runRoot:join(zone,'evidence','certify'),buildRunId:BUILD_RUN_ID,toolkitIdentity:FRESH.toolkit,
    profileVerification:{
      turbowarp:{status:'verified',finalSha256:builtSha256,compiledSha256:sha('compiled')},
      'turbowarp-hfr-4x3':{status:'verified',finalSha256:same43Sha,compiledSha256:sha('compiled-43')},
    }}
  await writeFile(join(zone,'evidence','latest-certification.json'),JSON.stringify(latest))

  const skippedRun=gate(root,'skip-l4',['--lanes','4','--tapes','smoke'])
  assert.equal(skippedRun.status,0,skippedRun.output)
  const l4Skipped=skippedRun.verification['fixture-turbowarp-hfr-4x3']
  assert.deepEqual(l4Skipped.smoke,{passed:0,failed:0,skipped:1})
  assert.equal(l4Skipped.planned,1)
  assert.equal(l4Skipped.executed,0)
  assert.equal(l4Skipped.skipped,1)
  assert.match(skippedRun.summary,/^L4 fixture\/turbowarp-hfr-4x3\/smoke: skipped \(same archive sha\)/m)
  assert.match(skippedRun.summary,/^coverage: planned 1, executed 0, skipped 1 \| L4 0\/1 \(1 skipped\)/m)

  const withReach=gate(root,'l4-l6',['--lanes','4,6','--tapes','smoke'])
  assert.equal(withReach.status,0,withReach.output)
  const l4Live=withReach.verification['fixture-turbowarp-hfr-4x3']
  assert.deepEqual(l4Live.smoke,{passed:1,failed:0,skipped:0})
  assert.equal(l4Live.executed,1)
  assert.equal(l4Live.skipped,0)
  assert.match(withReach.summary,/^L6 reach-check fixture: total:/m)

  const truncated=gate(root,'l4-l6-trunc',['--lanes','4,6','--tapes','smoke'],{GATE_TEST_TRUNCATED_TRACE:'1'})
  assert.equal(truncated.status,1,truncated.output)
  assert.match(truncated.summary,/Observer trace ended at tick 10, before tape end 60/)

  // non-smoke filter under --tier fast with default lanes (no --lanes) must fail filtered-empty
  const filteredEmpty=gate(root,'filter-empty',['--tier','fast','--tapes','act1-boss'])
  assert.equal(filteredEmpty.status,1,filteredEmpty.output)
  assert.match(filteredEmpty.summary,/^FILTER EMPTY: requested tape\(s\) act1-boss selected no comparisons/m)
  assert.match(filteredEmpty.summary,/^gate filter-empty: FAIL \(1 failures\)/m)
})

// the fixture plus a multi-zone project holding it, w/ a latest build of run-a, its zones receipt & compare map, an
// archive-folder pre side for multi only & designed rules on the held zone's smoke tape
async function multiFixture(t:TestContext) {
  const {root,builtSha256}=await fixture(t)
  const heldZone=join(root,'zones','fixture'),multiZone=join(root,'zones','multi')
  const multiNew=emptyZip('multi-new'),multiPre=emptyZip('multi-pre')
  const multiNewSha=sha(multiNew),multiPreSha=sha(multiPre)
  const hashA='a'.repeat(64),hashB='b'.repeat(64)

  // remove pre standalone archive to prove --zones multi loads same-build new standalone controls instead of pre
  await rm(join(root,'pre','archives'),{recursive:true,force:true})
  await mkdir(join(root,'pre','archives'),{recursive:true})
  await writeFile(join(root,'pre','archives','multi-turbowarp-'+multiPreSha.slice(0,12)+'.sb3'),multiPre)
  await writeFile(join(heldZone,'tapes','smoke.json'),JSON.stringify({inputs:[],expect:{'13':{mode:'title',title_row:'5',s3k_character:0},'50':{mode:'clear'},'60':{mode:'clear'}}}))
  await writeFile(join(heldZone,'tapes','gate.json'),JSON.stringify({stepTapes:['smoke'],costWindows:[{id:'turbowarp',tape:'smoke',window:'10..50'}]}))

  const receiptDir=join(multiZone,'evidence','builds',multiNewSha.slice(0,12))
  for(const dir of [join(multiZone,'tapes'),join(multiZone,'builds'),receiptDir])await mkdir(dir,{recursive:true})
  await writeFile(join(multiZone,'manifest.json'),JSON.stringify({id:'multi',zones:[{id:'fixture'}],archives:[{profile:'turbowarp',acts:[1,2]}]}))
  await writeFile(join(multiZone,'tapes','own-smoke.json'),JSON.stringify({inputs:[],expect:{'10':{mode:'play'}}}))
  await writeFile(join(multiZone,'tapes','gate.json'),JSON.stringify({
    stepTapes:[],ownTapes:true,
    designed:{'fixture/smoke':[
      {why:'menu row',from:0,to:20,kinds:['variable'],variables:['title_row'],combinedOverrides:{'13':{title_row:'6'}}},
      {why:'dest',from:50,to:60,traceHashes:[hashA,hashB],combinedExpect:{'50':{mode:'play'},'60':{mode:'play'}}},
    ]},
  }))
  await writeFile(join(multiZone,'builds','multi-turbowarp.sb3'),multiNew)
  const map=JSON.stringify({targets:{}},null,2)+'\n'
  const zones=[{id:'fixture',index:1,preset:{s3k_zone_index:1},compare:'compare-fixture.json',compareSha256:sha(map),compareByteLength:Buffer.byteLength(map)}]
  const identity={profile:'turbowarp',acts:[1,2],tier:'max',zones}
  const receipt=JSON.stringify({...identity,zone:'multi',archiveId:'turbowarp',finalSha256:multiNewSha,shared:[],renamed:{fixture:{}}},null,2)+'\n'
  await writePointer(multiZone,'turbowarp',{...identity,zonesReceiptSha256:sha(receipt),destination:'builds/multi-turbowarp.sb3',sha256:multiNewSha,buildRunId:BUILD_RUN_ID})
  await writeFile(join(receiptDir,'zones.json'),receipt)
  await writeFile(join(receiptDir,'compare-fixture.json'),map)
  return {root,builtSha256,multiZone,multiNew,multiNewSha,multiPreSha,hashA,hashB,identity,receipt}
}

test('multi held L1/L9 use same-build new controls, check freshness, preserve own new-vs-pre & evaluate array designed rules',async t=>{
  const {root,builtSha256,multiNewSha,multiPreSha,hashA,hashB}=await multiFixture(t)

  const ok=gate(root,'multi-ok',['--lanes','1,9','--tapes','smoke,own-smoke'],{GATE_TEST_TRACE_SHAS:hashA+','+hashB},'multi')
  assert.equal(ok.status,0,ok.output)
  assert.match(ok.summary,new RegExp('archive fixture-turbowarp \\(held control\\): new '+builtSha256))
  assert.match(ok.summary,new RegExp('L1 multi/turbowarp/own-smoke: identical .* \\| new '+multiNewSha.slice(0,12)+' pre '+multiPreSha.slice(0,12)))
  assert.match(ok.summary,new RegExp('L1 multi/turbowarp/fixture/smoke: identical .* \\| multi '+multiNewSha.slice(0,12)+' fixture '+builtSha256.slice(0,12)))
  assert.match(ok.summary,new RegExp('L9 cost multi/turbowarp/fixture/smoke 10\\.\\.50 .* \\| multi '+multiNewSha.slice(0,12)+' fixture '+builtSha256.slice(0,12)))
  const combinedTape=JSON.parse(readFileSync(join(ok.runDir,'tapes','fixture-1-smoke-combined.json'),'utf8'))
  assert.deepEqual(combinedTape.expect,{'13':{mode:'title',title_row:'6',s3k_character:0},'50':{mode:'play'},'60':{mode:'play'}})

  // array traceHashes must still be evaluated even when observe reports identical
  const badHash=gate(root,'multi-bad-hash',['--lanes','1','--tapes','smoke'],{GATE_TEST_TRACE_SHAS:hashA+','+'0'.repeat(64)},'multi')
  assert.equal(badHash.status,1,badHash.output)
  assert.match(badHash.summary,/designed refused: destination trace differs from reviewed gameplay/)

  // stale held standalone control must fail before running lanes on --zones multi
  await setState(root,{...FRESH,zoneRuns:{fixture:'run-stale',multi:'run-a'}})
  const staleRes=spawnSync(process.execPath,[join(root,'tools','gate','gate.mjs'),'--label','multi-stale','--pre',join(root,'pre'),'--out',join(root,'out'),'--zones','multi','--lanes','1','--tapes','smoke'],{encoding:'utf8',timeout:120_000})
  assert.equal(staleRes.status,1,staleRes.stdout+staleRes.stderr)
  assert.match(readFileSync(join(root,'out','gate','multi-stale','summary.txt'),'utf8'),/STALE build: fixture \(held control\)/)
})

// an incomplete multi pointer (no run id, no held zones or receipt digest) under a stale nonfinal --allow-stale run
test('omitted & explicit --new latest refuse the same incomplete pointer before replay, while an archive folder still compares',async t=>{
  const {root,builtSha256,multiZone,multiNew,multiNewSha,hashA,hashB,identity,receipt}=await multiFixture(t)
  const env={GATE_TEST_TRACE_SHAS:hashA+','+hashB},flags=['--lanes','1','--tapes','smoke','--allow-stale']
  const {zones,...bare}=identity
  const pointer={...bare,destination:'builds/multi-turbowarp.sb3',sha256:multiNewSha}
  await writePointer(multiZone,'turbowarp',pointer)
  await setState(root,{...FRESH,zoneRuns:{fixture:'run-a',multi:'run-stale'}})
  for(const [label,extra] of [['latest-omitted',[]],['latest-explicit',['--new','latest']]] as const){
    const result=spawnSync(process.execPath,[join(root,'tools','gate','gate.mjs'),'--label',label,'--pre',join(root,'pre'),'--out',join(root,'out'),'--zones','multi',...flags,...extra],{encoding:'utf8',env:{...process.env,...env},timeout:120_000})
    const output=result.stdout+result.stderr,runDir=join(root,'out','gate',label)
    assert.notEqual(result.status,0,label+':\n'+output)
    assert.match(output,/multi invalid zones receipt: .*zones\.json bytes differ from pointer zonesReceiptSha256/,label)
    // the refusal comes from planning, so no observe pair ran or left a try folder
    assert.doesNotMatch(readFileSync(join(runDir,'summary.txt'),'utf8'),/^L1 /m,label)
    assert.equal(readdirSync(runDir).some(name=>/\.try\d$/.test(name)),false,label)
  }

  // an explicitly selected archive folder carries no pointer metadata & keeps comparing
  const folder=join(root,'picked')
  await mkdir(join(folder,'archives'),{recursive:true})
  await writeFile(join(folder,'archives','multi-turbowarp-'+multiNewSha.slice(0,12)+'.sb3'),multiNew)
  await copyFile(join(root,'zones','fixture','builds','fixture-turbowarp.sb3'),join(folder,'archives','fixture-turbowarp-'+builtSha256.slice(0,12)+'.sb3'))
  const picked=gate(root,'folder',[...flags,'--new',folder],env,'multi')
  assert.equal(picked.status,0,picked.output)
  assert.match(picked.summary,new RegExp('L1 multi/turbowarp/fixture/smoke: identical .* \\| multi '+multiNewSha.slice(0,12)+' fixture '+builtSha256.slice(0,12)))

  // restoring the held zones & receipt digest lets both latest spellings pass alike
  await writePointer(multiZone,'turbowarp',{...pointer,zones,zonesReceiptSha256:sha(receipt)})
  for(const [label,extra] of [['restored-omitted',[]],['restored-explicit',['--new','latest']]] as const){
    const run=gate(root,label,[...flags,...extra],env,'multi')
    assert.equal(run.status,0,label+':\n'+run.output)
    assert.match(run.summary,/^L1 multi\/turbowarp\/fixture\/smoke: identical/m,label)
  }
})

test('persistent worker NDJSON slot-wait and slot-taken pause and restart the watchdog while preserving final reply',async t=>{
  const {root}=await fixture(t)
  await writeFile(join(root,'tools','replay','observe-worker.mjs'),`import {createInterface} from 'node:readline'
import {readFileSync,writeFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {OBSERVE_OUT_VERSION} from './tape.mjs'
const sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const value=(argv,name)=>{const i=argv.indexOf(name);return i>=0?argv[i+1]:undefined}
const rl=createInterface({input:process.stdin,crlfDelay:Infinity})
for await (const line of rl){
  if(!line.trim())continue
  const {id,argv}=JSON.parse(line)
  process.stdout.write(JSON.stringify({id,event:'slot-wait',line:'observe: waiting for a slot: test'})+'\\n')
  await new Promise(done=>setTimeout(done,900))
  process.stdout.write(JSON.stringify({id,event:'slot-taken',line:'observe: took slot 0 after 1 s'})+'\\n')
  if(process.env.GATE_TEST_HANG_AFTER_TAKEN==='1'){await new Promise(done=>setTimeout(done,1200));continue}
  const runs=[value(argv,'--artifact'),value(argv,'--compare')].map(path=>({path,lastTick:60,clock:'real',ticksPerStep:1,sha256:sha(readFileSync(path))}))
  writeFileSync(value(argv,'--out'),JSON.stringify({version:OBSERVE_OUT_VERSION,summary:{identical:true,ticks:60,runs,finalState:{mode:'play',deaths:0,rings:0,player_x:0,player_y:0,stage_ticks:60},externalRequests:0},differences:[]}))
  process.stdout.write(JSON.stringify({id,code:0,stdout:'worker-ok\\n',output:'worker-ok\\n'})+'\\n')
}
`)

  const waited=gate(root,'worker-wait',['--lanes','1','--tapes','smoke','--run-timeout','0.01'])
  assert.equal(waited.status,0,waited.output)
  assert.doesNotMatch(waited.summary,/^RETRY /m)
  assert.equal(readFileSync(join(waited.runDir,'fixture-turbowarp-smoke.log'),'utf8'),'worker-ok\n')

  const hung=gate(root,'worker-hang',['--lanes','1','--tapes','smoke','--run-timeout','0.01'],{GATE_TEST_HANG_AFTER_TAKEN:'1'})
  assert.equal(hung.status,1,hung.output)
  assert.match(hung.summary,/^RETRY fixture-turbowarp-smoke: timeout after 0\.01 min/m)
  assert.match(hung.summary,/observe failed: timeout after 0\.01 min/)
})

test('a rejected refresh leader leaves every rate and sibling verdict scheduled within the worker limit',async()=>{
  const finished:string[]=[]
  const active=new Set<string>()
  let peak=0
  const failure=new Error('leader failed')
  const group=(id:string)=>[50,75,144].map(rate=>async()=>{
    assert.ok(!active.has(id))
    active.add(id)
    peak=Math.max(peak,active.size)
    await new Promise<void>(resolve=>setImmediate(resolve))
    finished.push(id+rate)
    active.delete(id)
    if(id==='a'&&rate===50)throw failure
  })
  await assert.rejects(runTaskPool([group('a'),group('b'),()=>finished.push('other')],2),error=>error===failure)
  assert.equal(peak,2)
  assert.deepEqual(finished.filter(item=>item.startsWith('a')),['a50','a75','a144'])
  assert.deepEqual(finished.filter(item=>item.startsWith('b')),['b50','b75','b144'])
  assert.equal(finished.filter(item=>item==='other').length,1)
})

test('runTaskPool runs higher-priority tasks before lower-priority multi-step groups',async()=>{
  const started:string[]=[]
  await runTaskPool([
    {priority:2,steps:[async()=>{started.push('L3-50')},async()=>{started.push('L3-75')},async()=>{started.push('L3-144')}]},
    {priority:3,steps:async()=>{started.push('L9')}},
    {priority:1,steps:async()=>{started.push('L1-a')}},
    {priority:1,steps:async()=>{started.push('L1-b')}},
  ],1)
  assert.deepEqual(started,['L1-a','L1-b','L3-50','L3-75','L3-144','L9'])
})

async function installRetryStubs (root:string) {
  await writeFile(join(root,'tools','replay','fault-stub.mjs'),`import {appendFileSync,existsSync,readFileSync,writeFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {OBSERVE_OUT_VERSION,OBSERVE_CRASH_EXIT,OBSERVE_MISMATCH} from './tape.mjs'
import {OBSERVE_CRASH_PREFIX} from './observe-core.mjs'
const sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const value=(argv,name)=>{const i=argv.indexOf(name);return i>=0?argv[i+1]:undefined}
const countExpect=path=>Object.values(JSON.parse(readFileSync(path,'utf8')).expect??{}).reduce((n,fields)=>n+Object.keys(fields).length,0)
// report sends a mismatch line ahead of the result, as observe does; hang & die end the try w/o any result
export function runFaultStub (argv, mode, report) {
  const logPath=process.env.GATE_TEST_ATTEMPTS
  const prior=existsSync(logPath)?readFileSync(logPath,'utf8').trim().split('\\n').filter(Boolean).length:0
  const attempt=prior+1
  appendFileSync(logPath,JSON.stringify({attempt,mode,pid:process.pid,argv})+'\\n')
  const paths=[value(argv,'--artifact'),value(argv,'--compare')]
  const shas=paths.map(path=>sha(readFileSync(path)))
  const makeHit=side=>({
    side,kind:'superset-hit',keyHash:sha('k-'+side),sourceHash:sha('s-'+side),
    archiveSha256:shas[side==='a'?0:1],compareDigest:sha('c-'+side),traceSha256:sha('t-'+side),storageDigest:sha('st-'+side),ticks:60,
  })
  const writeOk=()=>{
    const runs=paths.map((path,i)=>({path,lastTick:60,clock:'real',ticksPerStep:1,sha256:shas[i]}))
    const finalState={mode:'play',deaths:0,rings:0,player_x:0,player_y:0,stage_ticks:60}
    writeFileSync(value(argv,'--out'),JSON.stringify({version:OBSERVE_OUT_VERSION,summary:{identical:true,ticks:60,runs,finalState,externalRequests:0},differences:[]}))
  }
  const scenario=process.env.GATE_TEST_SCENARIO
  if(scenario.startsWith('marker-')){
    const lines=JSON.parse(process.env.GATE_TEST_MARKERS)[attempt-1]
    lines.forEach(report)
    if(attempt===1&&scenario!=='marker-crash')return scenario==='marker-hang'?{hang:true}:{die:true}
    if(attempt===1){
      const crash=OBSERVE_CRASH_PREFIX+JSON.stringify({version:1,crashClass:'renderer',mixed:false,cachedHits:[]})
      return {code:OBSERVE_CRASH_EXIT,stdout:'',output:crash+'\\nError: Observer page a crashed (renderer)\\n'}
    }
    const hashes=process.env.GATE_TEST_TRACE_SHAS.split(','),differences=lines.map(line=>({...JSON.parse(line.slice(OBSERVE_MISMATCH.length)),a:'6',b:'5'}))
    const runs=paths.map((path,i)=>({path,lastTick:60,clock:'real',ticksPerStep:1,sha256:shas[i],traceSha256:hashes[i]}))
    const finalState={mode:'play',deaths:0,rings:0,player_x:0,player_y:0,stage_ticks:60}
    const checked=[value(argv,'--tape'),value(argv,'--compare-tape')??value(argv,'--tape')].map(countExpect)
    const summary={identical:false,firstDifference:differences[0],ticks:60,runs,finalState,externalRequests:0,expect:{checked,mismatches:[]}}
    writeFileSync(value(argv,'--out'),JSON.stringify({version:OBSERVE_OUT_VERSION,summary,differences,differingTicks:{title_row:lines.length}}))
    return {code:1,stdout:'',output:''}
  }
  if(scenario==='fixed-list'){
    return {code:2,stdout:'',output:'Error: Stage fixed lists failed at finish (lbz_fg_runs): lbz_fg_runs (id=v1 reason=content-changed expected=a:3 observed=b:4 repeated=b:4 stable=true)\\n'}
  }
  if(scenario==='wrong-hit'){
    const hit={...makeHit('b'),archiveSha256:'0'.repeat(64)}
    const crash=OBSERVE_CRASH_PREFIX+JSON.stringify({version:1,crashClass:'webgl',mixed:true,cachedHits:[hit]})
    return {code:OBSERVE_CRASH_EXIT,stdout:'',output:crash+'\\n'}
  }
  if(scenario==='renderer-crash'){
    if(attempt===1){
      const crash=OBSERVE_CRASH_PREFIX+JSON.stringify({version:1,crashClass:'renderer',mixed:true,cachedHits:[makeHit('b')]})
      return {code:OBSERVE_CRASH_EXIT,stdout:'',output:crash+'\\nError: Observer page a crashed (renderer)\\n'}
    }
    writeOk()
    return {code:0,stdout:'',output:'recovered-renderer\\n'}
  }
  if(scenario==='recover-b'||scenario==='recover-a'){
    const cachedSide=scenario==='recover-a'?'a':'b'
    if(attempt===1){
      const crash=OBSERVE_CRASH_PREFIX+JSON.stringify({version:1,crashClass:'webgl',mixed:true,cachedHits:[makeHit(cachedSide)]})
      return {code:OBSERVE_CRASH_EXIT,stdout:'',output:crash+'\\nError: Observer page failed: Observer WebGL context lost\\n'}
    }
    writeOk()
    return {code:0,stdout:'',output:'recovered-webgl\\n'}
  }
  if(scenario==='mismatch'){
    if(attempt===1){
      const crash=OBSERVE_CRASH_PREFIX+JSON.stringify({version:1,crashClass:'webgl',mixed:true,cachedHits:[makeHit('b')]})
      return {code:OBSERVE_CRASH_EXIT,stdout:'',output:crash+'\\nError: Observer page failed: Observer WebGL context lost\\n'}
    }
    return {code:2,stdout:'',output:'Error: Mixed WebGL recovery mismatch against original cached hit: side b (superset-hit): storage differs\\n'}
  }
  if(scenario==='second-crash'){
    const crash=OBSERVE_CRASH_PREFIX+JSON.stringify({version:1,crashClass:'webgl',mixed:attempt===1,cachedHits:attempt===1?[makeHit('b')]:[]})
    return {code:OBSERVE_CRASH_EXIT,stdout:'',output:crash+'\\nError: Observer page failed: Observer WebGL context lost\\n'}
  }
  writeOk()
  return {code:0,stdout:'',output:''}
}
`)
  await writeFile(join(root,'tools','replay','observe.mjs'),`import {runFaultStub} from './fault-stub.mjs'
const result=runFaultStub(process.argv.slice(2),'subprocess',line=>process.stderr.write(line+'\\n'))
if(result.hang)await new Promise(done=>setTimeout(done,60000))
if(result.die)process.kill(process.pid,'SIGKILL')
if(result.output)process.stderr.write(result.output)
process.exit(result.code)
`)
  await writeFile(join(root,'tools','replay','observe-worker.mjs'),`import {createInterface} from 'node:readline'
import {runFaultStub} from './fault-stub.mjs'
const rl=createInterface({input:process.stdin,crlfDelay:Infinity})
for await (const line of rl){
  if(!line.trim())continue
  const {id,argv}=JSON.parse(line)
  const result=runFaultStub(argv,'pool',line=>process.stdout.write(JSON.stringify({id,event:'mismatch',line})+'\\n'))
  if(result.hang)continue
  if(result.die)process.kill(process.pid,'SIGKILL')
  process.stdout.write(JSON.stringify({id,...result})+'\\n')
}
`)
}

type RecordedAttempt={attempt:number;mode:string;pid:number;argv:string[]}
const readAttempts=(file:string):RecordedAttempt[]=>
  existsSync(file)?readFileSync(file,'utf8').trim().split('\n').filter(Boolean).map(line=>JSON.parse(line)):[]

test('mixed live/cached WebGL recovery works in both pool and subprocess, and fails closed on mismatch, second crash & fixed-list faults',async t=>{
  const {root}=await fixture(t)
  await installRetryStubs(root)
  for(const mode of ['pool','subprocess'] as const){
    const subEnv=mode==='subprocess'?{OBSERVE_SUBPROCESS:'1'}:{}

    // mixed WebGL recovery succeeds in a fresh process with --trace-cache off & exact hit check (side b in pool, side a in subprocess)
    const cachedSide=mode==='pool'?'b':'a'
    const recoverLog=join(root,'attempts-recover-'+mode+'.ndjson')
    const recovered=gate(root,'recover-'+mode,['--lanes','1','--tapes','smoke','--trace-cache','on'],{...subEnv,GATE_TEST_SCENARIO:'recover-'+cachedSide,GATE_TEST_ATTEMPTS:recoverLog})
    assert.equal(recovered.status,0,recovered.output)
    const recoverAttempts=readAttempts(recoverLog)
    assert.equal(recoverAttempts.length,2)
    assert.equal(recoverAttempts[0].mode,mode)
    assert.equal(recoverAttempts[1].mode,mode)
    assert.notEqual(recoverAttempts[0].pid,recoverAttempts[1].pid)
    assert.equal(recoverAttempts[1].argv[recoverAttempts[1].argv.indexOf('--trace-cache')+1],'off')
    const hits=JSON.parse(recoverAttempts[1].argv[recoverAttempts[1].argv.indexOf('--verify-cache-hit')+1])
    assert.equal(hits.length,1)
    assert.equal(hits[0].side,cachedSide)
    assert.equal(existsSync(join(recovered.runDir,'fixture-turbowarp-smoke.log.try1')),true)
    assert.match(recovered.summary,new RegExp('^RETRY fixture-turbowarp-smoke: browser crashed .*\\[mixed live/cached WebGL recovery: fresh Chromium, --trace-cache off, verifying cached side '+cachedSide,'m'))

    const badLog=join(root,'attempts-wrong-hit-'+mode+'.ndjson')
    const bad=gate(root,'wrong-hit-'+mode,['--lanes','1','--tapes','smoke'],{...subEnv,GATE_TEST_SCENARIO:'wrong-hit',GATE_TEST_ATTEMPTS:badLog})
    assert.equal(bad.status,1,bad.output)
    assert.equal(readAttempts(badLog).length,1)
    assert.match(bad.summary,/mismatched cached archive/)

    // retry mismatch against original cached hit fails closed with no third attempt
    const mismatchLog=join(root,'attempts-mismatch-'+mode+'.ndjson')
    const mismatch=gate(root,'mismatch-'+mode,['--lanes','1','--tapes','smoke'],{...subEnv,GATE_TEST_SCENARIO:'mismatch',GATE_TEST_ATTEMPTS:mismatchLog})
    assert.equal(mismatch.status,1,mismatch.output)
    assert.equal(readAttempts(mismatchLog).length,2)
    assert.equal(existsSync(join(mismatch.runDir,'fixture-turbowarp-smoke.log.try1')),true)
    assert.match(mismatch.summary,/^RETRY fixture-turbowarp-smoke:/m)
    assert.match(mismatch.summary,/Mixed WebGL recovery mismatch against original cached hit/)

    // second WebGL crash fails closed after strictly one retry
    const secondCrashLog=join(root,'attempts-second-crash-'+mode+'.ndjson')
    const secondCrash=gate(root,'second-crash-'+mode,['--lanes','1','--tapes','smoke'],{...subEnv,GATE_TEST_SCENARIO:'second-crash',GATE_TEST_ATTEMPTS:secondCrashLog})
    assert.equal(secondCrash.status,1,secondCrash.output)
    assert.equal(readAttempts(secondCrashLog).length,2)
    assert.equal(existsSync(join(secondCrash.runDir,'fixture-turbowarp-smoke.log.try1')),true)
    assert.match(secondCrash.summary,/^RETRY fixture-turbowarp-smoke: .*; the retry failed too: browser crashed/m)

    // fixed-list invariant failure (exit 2) is never retried
    const fixedLog=join(root,'attempts-fixed-'+mode+'.ndjson')
    const fixedFault=gate(root,'fixed-list-'+mode,['--lanes','1','--tapes','smoke'],{...subEnv,GATE_TEST_SCENARIO:'fixed-list',GATE_TEST_ATTEMPTS:fixedLog})
    assert.equal(fixedFault.status,1,fixedFault.output)
    assert.equal(readAttempts(fixedLog).length,1)
    assert.equal(existsSync(join(fixedFault.runDir,'fixture-turbowarp-smoke.log.try1')),false)
    assert.doesNotMatch(fixedFault.summary,/^RETRY /m)
    assert.match(fixedFault.summary,/Stage fixed lists failed at finish \(lbz_fg_runs\)/)

    // non-WebGL renderer crash still retries once without switching to --trace-cache off or --verify-cache-hit
    const rendererLog=join(root,'attempts-renderer-'+mode+'.ndjson')
    const renderer=gate(root,'renderer-'+mode,['--lanes','1','--tapes','smoke','--trace-cache','on'],{...subEnv,GATE_TEST_SCENARIO:'renderer-crash',GATE_TEST_ATTEMPTS:rendererLog})
    assert.equal(renderer.status,0,renderer.output)
    const rendererAttempts=readAttempts(rendererLog)
    assert.equal(rendererAttempts.length,2)
    assert.equal(rendererAttempts[1].argv[rendererAttempts[1].argv.indexOf('--trace-cache')+1],'on')
    assert.equal(rendererAttempts[1].argv.includes('--verify-cache-hit'),false)
    assert.doesNotMatch(renderer.summary,/mixed live\/cached WebGL recovery/)
  }
})

const marker=(tick:number,name:string,a:string,b:string)=>OBSERVE_MISMATCH+JSON.stringify({tick,kind:'variable',name,a:JSON.stringify(a),b:JSON.stringify(b)})
const designedMarker=marker(13,'title_row','6','5')

test('a real mismatch found behind a designed one before a hang or a crash fails the gate when the retry finds only the designed one',async t=>{
  const {root,hashA,hashB}=await multiFixture(t)
  await installRetryStubs(root)
  const markers=JSON.stringify([[designedMarker,marker(26,'obj_dx','1','2')],[designedMarker]])
  for(const mode of ['pool','subprocess'])for(const [scenario,why] of [['marker-hang','timeout after 0\\.02 min'],['marker-die','killed by SIGKILL']]){
    const label=scenario+'-'+mode,log=join(root,'attempts-'+label+'.ndjson')
    const run=gate(root,label,['--lanes','1','--tapes','smoke','--run-timeout','0.02'],
      {...(mode==='subprocess'?{OBSERVE_SUBPROCESS:'1'}:{}),GATE_TEST_SCENARIO:scenario,GATE_TEST_ATTEMPTS:log,GATE_TEST_MARKERS:markers,GATE_TEST_TRACE_SHAS:hashA+','+hashB},'multi')
    assert.equal(run.status,1,label+':\n'+run.output)
    assert.deepEqual(readAttempts(log).map(entry=>entry.mode),[mode,mode],label)
    assert.match(run.summary,new RegExp('^RETRY fixture-multi-smoke: '+why+' after 2 mismatch\\(es\\)','m'),label)
    assert.match(run.summary,/observe failed: 1 of 2 mismatches on try 1 did not reproduce, the first \{"tick":26,"kind":"variable","name":"obj_dx"/,label)
    assert.ok(readFileSync(join(run.runDir,'fixture-multi-smoke.log.try1'),'utf8').includes(OBSERVE_MISMATCH),label)
  }
})

test('a designed difference found before a browser crash passes when the retry finds it again beside an earlier designed one',async t=>{
  const {root,hashA,hashB}=await multiFixture(t)
  await installRetryStubs(root)
  const markers=JSON.stringify([[designedMarker],[marker(12,'title_row','6','5'),designedMarker]])
  for(const mode of ['pool','subprocess']){
    const log=join(root,'attempts-designed-'+mode+'.ndjson')
    const run=gate(root,'designed-'+mode,['--lanes','1','--tapes','smoke'],
      {...(mode==='subprocess'?{OBSERVE_SUBPROCESS:'1'}:{}),GATE_TEST_SCENARIO:'marker-crash',GATE_TEST_ATTEMPTS:log,GATE_TEST_MARKERS:markers,GATE_TEST_TRACE_SHAS:hashA+','+hashB},'multi')
    assert.equal(run.status,0,mode+':\n'+run.output)
    assert.deepEqual(readAttempts(log).map(entry=>entry.mode),[mode,mode])
    assert.match(run.summary,/^RETRY .*: browser crashed .* after 1 mismatch\(es\); the retry found them all/m)
    assert.match(run.summary,/^L1 multi\/turbowarp\/fixture\/smoke: DIFFERS at tick 12 .* \| designed: menu row; dest/m)
  }
})
