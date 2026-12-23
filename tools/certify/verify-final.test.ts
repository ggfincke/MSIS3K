// tools/certify/verify-final.test.ts
// keep certification tied to one archive, its receipts, its build run & its source map

import {authoringSmokeOf} from './authoring-smoke.ts'
import assert from 'node:assert/strict'
import {mkdir,mkdtemp,realpath,rm,writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import test from 'node:test'
import {pointerName,receiptRoot,sourceRoot,writePointer} from '../core/archives.mjs'
import {profileReplaysMatch,settingsReplayMatches} from './certification-profile.mjs'
import {PROFILES} from '../core/engine.mjs'
import {edit,sha} from '../core/toolkit.mjs'
import {readPointerSet,sourceMapProblems,verifyFinalArchive} from './verify-final.ts'

type Json=Record<string,any>

const LANE={lane:'turboWarpBrowser',scenarioId:'default-smoke',accepted:true,issues:[],traceSha256:sha('trace')}
const tempRoot=async(prefix:string)=>realpath(await mkdtemp(join(tmpdir(),prefix)))

// a retained smoke result naming finalSha256: small ones stay bare, larger ones sit in the toolkit's versioned envelope
const smokeResult=(finalSha256:string,wrapped=true)=>{
  const content={kind:'authoring-candidate-evaluation-v3',schemaVersion:3,candidateSha256:finalSha256,disposition:'accepted',lanes:[LANE]}
  return JSON.stringify(wrapped?{kind:'authoring-evaluation-components-v1',schemaVersion:1,content}:content)
}

// write a result into the run folder & name it the way certify's evaluation does
async function retainSmoke(run:string,file:string,text:string,finalSha256:string) {
  const path=join(run,file)
  await writeFile(path,text)
  return {candidateSha256:finalSha256,disposition:'accepted',result:{path,sha256:sha(text),byteLength:Buffer.byteLength(text)}}
}

// one turbowarp pointer w/ its archive, receipts, source map, canonical generated manifest & typed source, its smoke
// result in a run folder the zone owns, & the latest certification a reuse compares them against
async function writeFixture(zone:string) {
  const id='turbowarp',name=pointerName(id),entry={profile:id,acts:[1,2]}
  const final=Buffer.from('final-a'),compiled=Buffer.from('compiled-a'),finalSha256=sha(final),compiledSha256=sha(compiled)
  const owner=receiptRoot(zone,finalSha256.slice(0,12)),source=sourceRoot(zone,id),run=join(zone,'evidence','certification-test')
  for(const dir of [join(zone,'builds'),owner,source,run])await mkdir(dir,{recursive:true})
  const settings=PROFILES.turbowarp.settings,sidecar=JSON.stringify({settings})
  const manifest={schemaVersion:2,scenarios:[],assertions:[]},manifestText=JSON.stringify(manifest)
  const compile=JSON.stringify({plan:{manifestSha256:edit.editEvidenceCanonicalSha256V1(manifest),sourceFiles:[{path:'input.ts',sha256:sha('original')}]}})
  const sourceMap=JSON.stringify({schemaVersion:1,kind:'scratch-workspace-source-map',entries:[]})
  const paths={archive:join(zone,'builds/main.sb3'),compiled:join(owner,'compiled.sb3'),receipt:join(owner,'compile.json'),
    map:join(owner,'source-map.json'),manifest:join(source,'scratch-workspace.json'),input:join(source,'input.ts')}
  for(const [path,bytes] of [[paths.archive,final],[paths.compiled,compiled],[join(owner,'settings.json'),sidecar],[paths.receipt,compile],
    [paths.map,sourceMap],[paths.manifest,manifestText],[paths.input,'original']] as const)await writeFile(path,bytes)
  await writePointer(zone,id,{...entry,tier:'max',settings,buildRunId:'run-a',toolkit:{},destination:'builds/main.sb3',sha256:finalSha256,
    byteLength:final.length,receiptRoot:owner,sourceManifest:paths.manifest,compiled:{destination:paths.compiled,sha256:compiledSha256}})
  const snapshot=(await readPointerSet(zone,[entry])).get(id)!
  const result=smokeResult(finalSha256),evaluation=await retainSmoke(run,'result.json',result,finalSha256)
  const latest={runRoot:run,continuation:'verified',evaluation,authoringSmoke:await authoringSmokeOf(run,evaluation,finalSha256),
    replay:{disposition:'matched',candidateSha256:finalSha256},policySha256:sha('policy'),postCompileReplayed:[name],
    profileReplays:{[name]:{profile:id,tier:'max',compact:false,finalSha256,compiledSha256,settingsSha256:sha(sidecar)}},
    profileVerification:{[id]:{status:'verified',pointerSha256:snapshot.pointerSha256,finalSha256,compiledSha256,
      settingsReceiptSha256:sha(sidecar),compileReceiptSha256:sha(compile),sourceMapReceiptSha256:sha(sourceMap)}}}
  return {name,snapshot,latest,paths,final,compiled,compile,sourceMap,manifest,manifestText,result,evidence:evaluation.result.path}
}

test('certification rejects swapped archives, stale evidence & mixed build runs',async t=>{
  const zone=await tempRoot('msis3-verify-')
  t.after(()=>rm(zone,{recursive:true,force:true}))
  const {name,snapshot,latest,paths,final,compiled,compile,sourceMap,manifest,manifestText,result,evidence}=await writeFixture(zone)
  const reusable=(from:Json=latest)=>profileReplaysMatch(zone,[name],from,latest.policySha256)
  assert.equal(latest.authoringSmoke.status,'passed')
  assert.equal(await reusable(),true)
  // the smoke evidence counts only from a run folder the zone owns under evidence/
  await assert.rejects(reusable({...latest,runRoot:zone}),/certification run folder is not the zone's own/)
  await writeFile(evidence,result.replace('accepted','rejected'))
  await assert.rejects(reusable,/smoke evaluation changed/)
  await writeFile(evidence,result)

  // the pointer checks precede decoding, so equal-length stand-ins exercise byte identity alone
  const verify=async(buildRunId:string)=>(await verifyFinalArchive(zone,snapshot,{buildRunId,liveToolkit:{},hashes:new Map()})).record
  await writeFile(paths.archive,'final-b')
  const swapped=await verify('run-a')
  assert.equal(swapped.stages.pointer,'failed')
  assert.match(swapped.problems[0],/^pointer: .* differs from latest-build\.json$/)
  await assert.rejects(reusable,/differs from its pointer/)
  await writeFile(paths.archive,final)
  const mixed=await verify('run-b')
  assert.equal(mixed.stages.pointer,'failed')
  assert.ok(mixed.problems.includes('pointer: built in run run-a, not run-b'))

  await writeFile(paths.compiled,'compiled-b')
  await assert.rejects(reusable,/Compiled archive differs from its pointer/)
  await writeFile(paths.compiled,compiled)
  await writeFile(paths.receipt,compile+'\n')
  assert.equal(await reusable(),false)
  await writeFile(paths.receipt,compile)
  await writeFile(paths.map,sourceMap+'\n')
  assert.equal(await reusable(),false)
  await writeFile(paths.map,sourceMap)
  assert.equal(await reusable(),true)

  // an edited or missing generated manifest blocks reuse as it fails a full verification
  await writeFile(paths.manifest,JSON.stringify({...manifest,scenarios:[{id:'added'}]}))
  await assert.rejects(reusable,/turbowarp generated manifest changed after compilation/)
  await rm(paths.manifest)
  await assert.rejects(reusable,/turbowarp generated manifest .* is missing/)
  const missing=await verify('run-a')
  assert.equal(missing.stages.receipts,'failed')
  assert.ok(missing.problems.some(problem=>/^receipts: The turbowarp generated manifest .* is missing$/.test(problem)),missing.problems.join('\n'))
  await writeFile(paths.manifest,manifestText)
  assert.equal(await reusable(),true)
  await writeFile(paths.input,'changed')
  assert.equal(await reusable(),false)
})

test('a reuse needs continuation evidence at the level requested & a full settings replay',async t=>{
  const zone=await tempRoot('msis3-continuation-')
  t.after(()=>rm(zone,{recursive:true,force:true}))
  const {name,latest,final}=await writeFixture(zone)
  const reusable=(from:Json,continuation=false)=>profileReplaysMatch(zone,[name],from,latest.policySha256,{continuation})
  const {evaluation,replay,...rest}=latest,structural={...rest,continuation:'skipped',authoringSmoke:{status:'skipped'}}
  assert.equal(await reusable(latest,true),true)
  // a structural-only receipt covers a plain request, never an explicit --continuation
  assert.equal(await reusable(structural),true)
  assert.equal(await reusable(structural,true),false)
  assert.equal(await reusable({...structural,evaluation}),false)
  for(const state of [undefined,'partial'])assert.equal(await reusable({...latest,continuation:state}),false)
  // a verified receipt must hold matching smoke, an accepted evaluation & a matched replay of these bytes
  assert.equal(await reusable({...latest,authoringSmoke:{...latest.authoringSmoke,status:'not-run'}},true),false)
  assert.equal(await reusable({...latest,evaluation:{...evaluation,disposition:'rejected'}},true),false)
  assert.equal(await reusable({...latest,replay:{...replay,candidateSha256:sha('final-b')}},true),false)
  assert.equal(await reusable({...latest,authoringSmoke:{...latest.authoringSmoke,lanes:[]}},true),false)

  // the old primary check read only the final hash, comment id & settings, so a field beyond those must fail too
  const receipt={settings:PROFILES.turbowarp.settings,commentId:'c1',commentText:'text',outputByteLength:final.length,sourceFiles:[]}
  assert.equal(settingsReplayMatches({receipt,candidateBytes:final},receipt,sha(final)),true)
  assert.equal(settingsReplayMatches({receipt:{...receipt,sourceFiles:[{path:'other'}]},candidateBytes:final},receipt,sha(final)),false)
  assert.equal(settingsReplayMatches({receipt,candidateBytes:Buffer.from('final-b')},receipt,sha(final)),false)
})

test('smoke evidence binds either retained shape, inside its own run, to one final archive',async t=>{
  const run=await tempRoot('msis3-smoke-')
  t.after(()=>rm(run,{recursive:true,force:true}))
  const finalSha256=sha('final-a')
  const bind=async(file:string,text:string,candidate=finalSha256)=>authoringSmokeOf(run,await retainSmoke(run,file,text,finalSha256),candidate)
  const bare=await bind('bare.json',smokeResult(finalSha256,false))
  assert.equal(bare.status,'passed')
  assert.deepEqual((await bind('wrapped.json',smokeResult(finalSha256))).lanes,bare.lanes)
  await assert.rejects(bind('unversioned.json',JSON.stringify({content:{candidateSha256:finalSha256,disposition:'accepted',lanes:[LANE]}})),/not a v3 authoring evaluation/)
  await assert.rejects(bind('extra.json',JSON.stringify({...JSON.parse(smokeResult(finalSha256)),components:[]})),/invalid evidence envelope/)
  await assert.rejects(bind('other.json',smokeResult(finalSha256),sha('final-b')),/does not identify this final archive/)
  // the lexical check refuses a path outside the run before any read
  const outside={candidateSha256:finalSha256,disposition:'accepted',result:{path:join(run,'..','outside.json'),sha256:sha(''),byteLength:0}}
  await assert.rejects(authoringSmokeOf(run,outside,finalSha256),/outside certification run/)
})

test('sourceMapProblems validates root resolution, procedure kind, aliases & comments',()=>{
  const plan={planSha256:'plan-1',candidateSha256:'cand-1',costs:{scriptRoots:2}}
  const project={targets:[
    {isStage:true,blocks:{b1:{opcode:'event_whenflagclicked',topLevel:true,parent:null,x:10,y:20}},comments:{c1:{text:'settings'}}},
    {isStage:false,blocks:{p1:{opcode:'procedures_definition',topLevel:true,parent:null,x:40,y:80},a1:{opcode:'motion_movesteps',topLevel:false,parent:'p1'}},comments:{c2:{text:'note'}}},
  ]}
  const valid={
    schemaVersion:1,kind:'scratch-workspace-source-map',planSha256:'plan-1',candidateSha256:'cand-1',finalSha256:'final-1',
    settingsComment:{targetIndex:0,commentId:'c1'},sectionComments:[{targetIndex:1,commentId:'c2'}],
    entries:[
      {targetIndex:0,blockId:'b1',ownerKind:'script',logicalId:'flag',x:10,y:20},
      {targetIndex:1,blockId:'p1',ownerKind:'procedure',logicalId:'step',x:40,y:80,aliases:{body:'a1'},commentIds:['c2']},
    ],
  }
  assert.deepEqual(sourceMapProblems(valid,project,'final-1',plan),[])
  assert.match(sourceMapProblems(valid,project,'other-sha',plan).join('\n'),/names another plan or archive/)
  assert.match(sourceMapProblems({...valid,entries:[valid.entries[0]]},project,'final-1',plan).join('\n'),/cover every compiled root/)
  const badBlock={...valid,entries:[valid.entries[0],{...valid.entries[1],blockId:'missing'}]}
  assert.match(sourceMapProblems(badBlock,project,'final-1',plan).join('\n'),/1 of 2 source map entries do not resolve/)
  const badComment={...valid,settingsComment:{targetIndex:0,commentId:'gone'}}
  assert.match(sourceMapProblems(badComment,project,'final-1',plan).join('\n'),/settings or section comment/)
})
