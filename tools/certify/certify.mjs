// tools/certify/certify.mjs
// certify every final archive of a zone's build structurally, never claiming smoke or gameplay acceptance

import '../verify/entry.ts'
import {authoringSmokeOf} from './authoring-smoke.ts'
import {readFile,writeFile,appendFile,mkdir,readdir,link,rm} from 'node:fs/promises'
import {isDeepStrictEqual} from 'node:util'
import {spawn} from 'node:child_process'
import {randomUUID} from 'node:crypto'
import {resolve,join,relative,isAbsolute,dirname,basename} from 'node:path'
import {root,toolkit,sha,ir,edit,media,authoring,toolkitIdentity} from '../core/toolkit.mjs'
import {applyProjectSettings,SETTINGS_SOURCE_PATHS} from '../build/project-settings.mjs'
import {readOwnedReceipt,readGeneratedManifest,profileReplaysMatch,settingsReplayMatches,certificationPolicyHash,checkCertificationReceipt,changedSources} from './certification-profile.mjs'
import {readPointerSet,changedPointers,verifyFinalArchive} from './verify-final.ts'
import {BUILD_LIMITS,COMPILE_LIMITS,AUTHORING_LIMITS,RESOURCE_PROFILE,admissionLimitsOf} from '../core/limits.mjs'
import {PROJECT_SETTINGS,SETTINGS_MARKER} from '../core/engine.mjs'
import {ownedPath,pointerId,readPointer,sourceRoot as sourceRootOf} from '../core/archives.mjs'

const args={}
const allowed=new Set(['zone','run-root','output','expected-sha256'])
let force=false,runContinuation=false
for(let i=2;i<process.argv.length;i+=2){
  if(process.argv[i]==='--force'&&!force){force=true;i--;continue}
  if(process.argv[i]==='--continuation'&&!runContinuation){runContinuation=true;i--;continue}
  const name=process.argv[i]?.slice(2),value=process.argv[i+1]
  if(!process.argv[i]?.startsWith('--')||!allowed.has(name)||value===undefined||value.startsWith('--')||Object.hasOwn(args,name))throw new Error('Use optional --zone, --run-root, --output and --expected-sha256 pairs and optional --force / --continuation')
  args[name]=value
}
const base=join(root,'zones',args.zone??'hydrocity'),evidenceRoot=join(base,'evidence'),outputRoot=join(base,'builds')
const zoneManifest=JSON.parse(await readFile(join(base,'manifest.json'),'utf8')),zoneId=zoneManifest.id
const runRoot=resolve(args['run-root']??join(evidenceRoot,'certification-'+new Date().toISOString().replaceAll(':','-')))
const inside=(parent,path)=>{const local=relative(parent,path);return local!==''&&!local.startsWith('..')&&!isAbsolute(local)}
if(!inside(evidenceRoot,runRoot))throw new Error('Certification evidence must stay inside '+relative(root,evidenceRoot))
if(args['expected-sha256']&&!/^[a-f0-9]{64}$/.test(args['expected-sha256']))throw new Error('Expected SHA-256 must contain 64 lowercase hexadecimal digits')
const toolkitChangesOf=(a,b)=>[...new Set([...Object.keys(a),...Object.keys(b)])].filter(key=>JSON.stringify(a[key])!==JSON.stringify(b[key]))
// an explicit --output must be a new file; the content-addressed default may already hold the final bytes, never others
const refuseConflict=async(destination,finalSha256)=>{
  let bytes
  try{bytes=await readFile(await ownedPath(base,outputRoot,destination))}catch(error){if(error.code==='ENOENT')return;throw error}
  if(args.output)throw new Error('Final output already exists: '+destination)
  if(sha(bytes)!==finalSha256)throw new Error('A different file already holds the certified name: '+destination)
}
// every pointer must come from the build run named, exactly one per manifest archive under its profile, acts & tier: a
// partly failed run leaves an older pointer whose run id differs
const mixedRuns=(snapshots,runId)=>{
  const mixed=[...snapshots.values()].filter(snapshot=>snapshot.pointer.buildRunId!==runId)
  return !runId||mixed.length?'The zone\'s build pointers come from different build runs: '+mixed.map(snapshot=>snapshot.name).join(', '):null
}
const pointerProblem=async runId=>{
  let snapshots
  try{snapshots=await readPointerSet(base,zoneManifest.archives)}catch(error){return error.message}
  return mixedRuns(snapshots,runId)
}
// a change to the certifier or any of its local replay rules requires fresh evidence
const policySha256=await certificationPolicyHash()
const profileNames=async()=>(await readdir(evidenceRoot)).filter(name=>pointerId(name)!==null).sort()
// skip a zone whose latest certification already covers this build: the same archive, build run & live toolkit, the
// receipts, typed manifest & sources it froze unchanged, every pointer's archive, its receipt & the export in place.
// anything else, a missing or changed export or an unreadable file included, certifies; so do --force, --output & --run-root
let current,liveToolkit
const unchanged=async(entries,sourceBase)=>!(await changedSources(entries??[],sourceBase)).length
// whether the latest certification names this pointer's archive, build run & toolkit
const latestNamesBuild=async(latest,pointer)=>latest.hashes.finalArchive===pointer.sha256&&(!args['expected-sha256']||args['expected-sha256']===pointer.sha256)&&latest.buildRunId===pointer.buildRunId&&Boolean(pointer.toolkit)&&!toolkitChangesOf(pointer.toolkit,liveToolkit).length&&!toolkitChangesOf(latest.toolkitIdentity,liveToolkit).length&&!await pointerProblem(pointer.buildRunId)
// whether every pointer reads back & the receipts, typed manifest & sources the latest certification froze are unchanged,
// its continuation at least the level requested
const frozenInputsUnchanged=async(latest,pointer)=>{
  if(!await profileReplaysMatch(base,await profileNames(),latest,policySha256,{continuation:runContinuation}))return false
  const compileBytes=await readOwnedReceipt(base,pointer,'compile.json'),settingsBytes=await readOwnedReceipt(base,pointer,'settings.json')
  const {bytes:manifestBytes}=await readGeneratedManifest(base,'turbowarp',pointer,JSON.parse(compileBytes).plan)
  if(sha(compileBytes)!==latest.hashes.compileReceipt||sha(settingsBytes)!==latest.hashes.settingsReceipt||sha(manifestBytes)!==latest.hashes.typedManifest)return false
  return await unchanged(pointer.sourceFiles,root)&&await unchanged(JSON.parse(compileBytes).plan.sourceFiles,sourceRootOf(base,'turbowarp'))&&await unchanged(JSON.parse(settingsBytes).sourceFiles,root)
}
const coveringReceipt=async()=>{
  const latestBytes=await readFile(join(evidenceRoot,'latest-certification.json')),latest=JSON.parse(latestBytes)
  if(latest.status!=='structurally-certified')return null
  current=await readPointer(base,'turbowarp')
  liveToolkit=await toolkitIdentity()
  // its receipt copy must sit in the zone's own run folder, byte for byte (tools/certify/certification-profile.mjs, which throws)
  const {pointer}=current,covering=await checkCertificationReceipt(base,latest,latestBytes)
  if(!await latestNamesBuild(latest,pointer))return null
  // the export it names must still hold the final bytes, or certifying again restores it (or refuses a conflict)
  if(sha(await readFile(await ownedPath(base,outputRoot,latest.destination)))!==pointer.sha256)return null
  return await frozenInputsUnchanged(latest,pointer)?covering:null
}
if(!force&&!args.output&&!args['run-root']){
  const covering=await coveringReceipt().catch(()=>null)
  if(covering){
    console.log(JSON.stringify({status:'skipped',reason:'the latest certification already covers this archive, build run and toolkit; pass --force to certify again',scope:'structural certification only',gameplayAcceptance:false,sha256:current.pointer.sha256,receipt:covering}))
    process.exit(0)
  }
}
await mkdir(evidenceRoot,{recursive:true})
await mkdir(runRoot,{recursive:false,mode:0o700})
const save=(name,value)=>writeFile(join(runRoot,name),JSON.stringify(value,null,2)+'\n',{flag:'wx',mode:0o600})
// the admission ceilings are the compile's, read from its plan once the build's receipts are trusted
let limits,editLimits
const receipt={schemaVersion:2,scope:'structural certification only',smokeTests:'not-run',gameplayScenarioCount:0,gameplayAssertionCount:0,gameplayAcceptance:false,runRoot,toolkit,node:process.execPath,status:'pending'}
let opened,failure,hostPath,session,temporary

// one authoring cli session (scripts/authoring/cli.ts session) runs every stage, so the toolkit loads once: a stage
// writes one json line to its stdin and reads one response line, the result or {ok: false, message}
const startSession=()=>{
  const child=spawn(process.execPath,['--import','tsx','scripts/authoring/cli.ts','session','--host-config',hostPath],{cwd:toolkit,env:{...process.env,SCRATCH_AGENT_RESOURCE_PROFILE:RESOURCE_PROFILE},stdio:['pipe','pipe','pipe']})
  const live={child,errors:'',waiting:[],code:undefined}
  let output=''
  child.stdout.setEncoding('utf8').on('data',text=>{
    output+=text
    for(let end=output.indexOf('\n');end>=0;end=output.indexOf('\n')){const line=output.slice(0,end);output=output.slice(end+1);live.waiting.shift()?.done(line)}
  })
  child.stderr.setEncoding('utf8').on('data',text=>live.errors+=text)
  child.stdin.on('error',()=>{})
  const ended=code=>{live.code??=code;for(const entry of live.waiting.splice(0))entry.fail(new Error('The authoring session exited ('+code+')'))}
  live.exited=new Promise(done=>{child.on('error',error=>{ended(error.message);done(error.message)});child.on('close',code=>{ended(code);done(code)})})
  return live
}
const command=async(stage,options)=>{
  session??=startSession()
  const from=session.errors.length,log=join(runRoot,stage+'.log')
  let line,result,cause
  try{
    line=await new Promise((done,fail)=>{if(session.code!==undefined)return fail(new Error('The authoring session exited ('+session.code+')'));session.waiting.push({done,fail});session.child.stdin.write(JSON.stringify({command:stage,...options})+'\n')})
    result=JSON.parse(line)
  }catch(error){cause=error}
  // a stage's log keeps its response line & the stderr the session wrote meanwhile (as each stage's process did), and
  // the session's later stderr joins the last stage's log when it exits
  await writeFile(log,(line??'')+'\n\n'+session.errors.slice(from)+(cause?'\n'+cause.message+'\n':''),{flag:'wx',mode:0o600})
  session.log=log
  session.logged=session.errors.length
  if(cause||result?.ok===false)throw new Error(stage+' failed'+(cause?' ('+cause.message+')':'')+'; inspect '+log)
  await save(stage+'.json',result)
  return result
}

try{
  const {pointer:build,bytes:final,path:finalPath}=current??=await readPointer(base,'turbowarp')
  // * the toolkit the build loaded must be the one live now, its whole record (the packages' versions included), and
  // every pointer must come from the same build run
  liveToolkit??=await toolkitIdentity()
  if(!build.toolkit)throw new Error('The build pointer records no toolkit identity; rebuild')
  const toolkitChanges=toolkitChangesOf(build.toolkit,liveToolkit)
  if(toolkitChanges.length)throw new Error('The toolkit changed since the build ('+toolkitChanges.join(', ')+'); rebuild')
  receipt.toolkitIdentity=liveToolkit
  // * each pointer file is read once here & compared byte for byte before the receipt is written
  const snapshots=await readPointerSet(base,zoneManifest.archives)
  if(!isDeepStrictEqual(snapshots.get('turbowarp').pointer,build))throw new Error('The turbowarp build pointer changed during certification')
  const problem=mixedRuns(snapshots,build.buildRunId)
  if(problem)throw new Error(problem)
  receipt.buildRunId=build.buildRunId
  // * readPointer kept the archive to builds/, readOwnedReceipt keeps the receipts to their canonical owner & the shared
  // manifest reader keeps it to generated/turbowarp, each checked before its read
  const sourceRoot=sourceRootOf(base,'turbowarp')
  const compileBytes=await readOwnedReceipt(base,build,'compile.json'),compile=JSON.parse(compileBytes)
  const settingsBytes=await readOwnedReceipt(base,build,'settings.json'),settings=JSON.parse(settingsBytes)
  const original=await readOwnedReceipt(base,build,'compiled.sb3')
  if(compile.destination!==build.compiled.destination||sha(original)!==compile.sha256||compile.plan?.candidateSha256!==compile.sha256||compile.sha256!==build.compiled.sha256)throw new Error('Original compiler bytes differ from their plan or receipt')
  const {path:manifestPath,bytes:manifestBytes,manifest}=await readGeneratedManifest(base,'turbowarp',build,compile.plan)
  if(manifest.schemaVersion!==2||manifest.baseline?.kind!=='selectedProject'||manifest.scenarios?.length!==0||manifest.assertions?.length!==0)throw new Error('This certifier accepts only an empty-scenario zone manifest; gameplay verification is separate')
  if(manifest.runtimeTargets?.length!==1||manifest.runtimeTargets[0].runtime!=='turbowarp'||manifest.runtimeTargets[0].scheduler!=='deterministic'||manifest.runtimeTargets[0].tickRate!==60)throw new Error('The certified build requires the deterministic 60 Hz TurboWarp target')
  // the compile takes every ceiling tools/core/limits.mjs names, so its plan holds them all & admission reads each from it
  if(Object.entries(COMPILE_LIMITS).some(([key,value])=>compile.plan.limits?.[key]!==value))throw new Error('The build compiled under limits other than tools/core/limits.mjs')
  const resolved=admissionLimitsOf(compile.plan.limits,authoring)
  limits=resolved.limits
  editLimits=resolved.editLimits
  receipt.archiveLimits=limits
  if(sha(final)!==build.sha256||final.length!==build.byteLength||settings.inputSha256!==compile.sha256||settings.outputSha256!==build.sha256||settings.inputByteLength!==original.length||settings.outputByteLength!==final.length)throw new Error('Final archive differs from the separate settings transformation or build receipt')
  if(args['expected-sha256']&&args['expected-sha256']!==build.sha256)throw new Error('The latest build differs from the requested final hash')
  // each act's world clones replace the other's, so the ceiling holds per act the build holds
  const acts=build.acts.map(act=>'act'+act)
  if(acts.some(act=>!(build.clones?.[act]?.total<=BUILD_LIMITS.clones)))throw new Error('Build reports more than the native 300 clone ceiling in an act')
  receipt.clones={...Object.fromEntries(acts.map(act=>[act,build.clones[act].total])),peak:build.clones.peak}
  if(JSON.stringify(settings.settings)!==JSON.stringify(PROJECT_SETTINGS)||JSON.stringify(build.settings)!==JSON.stringify(PROJECT_SETTINGS))throw new Error('Final build must preserve 640x360, 60 Hz, disabled fencing and the high-quality pen layer')
  if(JSON.stringify(settings.sourceFiles.map(file=>file.path).sort())!==JSON.stringify([...SETTINGS_SOURCE_PATHS].sort()))throw new Error('Settings source closure is incomplete')
  const freeze=async(entries,sourceBase,destinationRoot)=>{
    for(const file of entries){
      const source=await ownedPath(sourceBase,sourceBase,file.path)
      const bytes=await readFile(source)
      if(sha(bytes)!==file.sha256||(file.byteLength!==undefined&&bytes.length!==file.byteLength))throw new Error('Source changed after compilation: '+file.path)
      const destination=join(destinationRoot,relative(sourceBase,source))
      await mkdir(dirname(destination),{recursive:true})
      await writeFile(destination,bytes,{flag:'wx'})
    }
  }
  await freeze(build.sourceFiles,root,join(runRoot,'maintained-source'))
  await freeze(compile.plan.sourceFiles,sourceRoot,join(runRoot,'typed-source'))
  await freeze(settings.sourceFiles,root,join(runRoot,'settings-source'))
  await writeFile(join(runRoot,'typed-source','scratch-workspace.json'),manifestBytes,{flag:'wx'})
  await save('origin-compile.json',compile)
  await save('origin-settings.json',settings)
  await save('origin-build.json',build)
  const replayedSettings=await applyProjectSettings(original,build.settings,settings.editorNotes)
  // * the whole settings receipt, as every other profile's replay compares it, so the verifier may skip its own replay
  if(!settingsReplayMatches(replayedSettings,settings,build.sha256))throw new Error('Independent settings transformation does not reproduce the settings receipt or final archive')
  await save('settings-replay.json',{...replayedSettings.receipt,matched:true})
  receipt.hashes={compiled:sha(original),settingsReceipt:sha(settingsBytes),compileReceipt:sha(compileBytes),finalArchive:sha(final),typedManifest:sha(manifestBytes)}
  receipt.settings=PROJECT_SETTINGS
  receipt.originalArtifact=build.destination
  receipt.sourceManifest=manifestPath
  receipt.sourceFrozen=true

  // * every manifest archive's final bytes get their own structural verification (tools/certify/verify-final.ts), each archive read
  // once & checked sequentially; the turbowarp one runs below w/ the admission & round trip its continuation reuses
  const context={liveToolkit,buildRunId:build.buildRunId,hashes:new Map()}
  receipt.profileReplays={}
  receipt.profileVerification={}
  const verified=async(id,given)=>{
    const snapshot=snapshots.get(id),{record,replay}=await verifyFinalArchive(base,snapshot,context,given)
    receipt.profileVerification[id]=record
    if(replay)receipt.profileReplays[snapshot.name]=replay
    await save('final-'+id+'.json',record)
  }
  for(const id of snapshots.keys())if(id!=='turbowarp')await verified(id)
  receipt.postCompileReplayed=[...snapshots.values()].map(snapshot=>snapshot.name).sort()
  receipt.policySha256=policySha256

  // admit under the compile's ceilings; store compact media metrics rather than dumping every per-asset record
  const admitted=await media.admitSb3ForEdit(final,{limits,editLimits,resourceProfile:RESOURCE_PROFILE})
  const admission={sha256:build.sha256,completedStages:admitted.completedStages,limits:admitted.limits,archive:admitted.archive.metrics,jsonMetrics:admitted.jsonMetrics,projectCounts:admitted.projectCounts,media:{metrics:admitted.media.metrics,missingReferencedAssetPaths:admitted.media.missingReferencedAssetPaths.slice(0,20)}}
  await save('admission.json',admission)
  receipt.admission={passed:true,path:join(runRoot,'admission.json'),sha256:build.sha256}
  const roundtrip=await ir.roundTripAdmittedSb3(final,admitted.archive,{limits})
  const roundtripResult={...roundtrip.result,inputArchiveSha256:build.sha256,outputArchiveSha256:sha(roundtrip.outputBytes)}
  await save('roundtrip.json',roundtripResult)
  if(!roundtrip.result.lossless||!roundtrip.result.contentExact)throw new Error('Final delivery bytes did not survive an exact project-and-media round trip')
  receipt.roundtrip={passed:true,path:join(runRoot,'roundtrip.json'),contentExact:true,archiveByteIdentical:roundtripResult.outputArchiveSha256===build.sha256}
  const settingsComments=admitted.project.targets.flatMap(target=>Object.values(target.comments??{}).filter(comment=>comment.text.includes(SETTINGS_MARKER)))
  if(settingsComments.length!==1||settingsComments[0].text!==settings.commentText||settingsComments[0].blockId!=null)throw new Error('The final archive lost or changed its detached TurboWarp settings marker')
  await verified('turbowarp',{bytes:final,admitted,roundtrip,replayed:true})
  // the verifier read the turbowarp receipts again, so both reads must name the same bytes
  const twRecord=receipt.profileVerification.turbowarp
  if(twRecord.compiledSha256!==receipt.hashes.compiled||twRecord.compileReceiptSha256!==receipt.hashes.compileReceipt||twRecord.settingsReceiptSha256!==receipt.hashes.settingsReceipt)throw new Error('The turbowarp receipts changed during certification')
  // read-only: every scratch archive must stay free of turbowarp extensions, or scratch.mit.edu would refuse or break it
  const scratchIds=[...snapshots.keys()].filter(id=>id.startsWith('scratch-'))
  receipt.scratchArchivesChecked=scratchIds.map(id=>snapshots.get(id).name)
  receipt.scratchExtensionFree=scratchIds.every(id=>receipt.profileVerification[id].stages.extensions==='passed')
  const failed=Object.values(receipt.profileVerification).filter(record=>record.status!=='verified')
  if(failed.length)throw new Error('Final archive verification failed for '+failed.map(record=>record.id+' ('+record.problems.slice(0,3).join('; ')+')').join(', '))

  const destination=resolve(args.output??join(outputRoot,zoneId+'-turbowarp-structural-'+build.sha256.slice(0,12)+'.sb3'))
  if(!inside(outputRoot,destination))throw new Error('Certified artifact must stay inside '+relative(root,outputRoot))
  if(dirname(destination)!==outputRoot)await ownedPath(base,outputRoot,dirname(destination))
  await refuseConflict(destination,build.sha256)
  temporary=join(dirname(destination),'.'+basename(destination,'.sb3')+'-'+randomUUID()+'.sb3')
  if(runContinuation){
    // opt-in empty continuation: verifies toolkit open/plan/build/evaluate/export/replay preserve final bytes
    const continuationRoot=join(runRoot,'selected-final-workspace')
    await mkdir(continuationRoot)
    await writeFile(join(continuationRoot,'selected-final.sb3'),final,{flag:'wx'})
    const fingerprints=edit.targetEntityEvidenceSetV1(admitted.project)
    const continuation={schemaVersion:2,baseline:{kind:'selectedProject',path:'selected-final.sb3',expectedArtifactSha256:build.sha256},targets:admitted.project.targets.map((target,index)=>({id:'selected_'+index,kind:target.isStage?'stage':'sprite',name:target.name,existing:{expectedSemanticFingerprintSha256:fingerprints.find(entry=>entry.targetIndex===index).semanticFingerprintSha256},logicMode:'append'})),runtimeTargets:manifest.runtimeTargets,scenarios:[],assertions:[],output:{path:zoneId+'-structural.sb3'},
      ...Object.fromEntries(['extensionProfile','extensionStorage'].filter(key=>Object.hasOwn(manifest,key)).map(key=>[key,manifest[key]]))}
    const continuationPath=join(continuationRoot,'scratch-workspace.json')
    const continuationBytes=Buffer.from(JSON.stringify(continuation,null,2)+'\n')
    await writeFile(continuationPath,continuationBytes,{flag:'wx'})
    hostPath=join(runRoot,'host-config.json')
    await save('host-config.json',{schemaVersion:1,permissions:{sourceRoots:[continuationRoot],outputRoots:[outputRoot],evidenceRoot:join(runRoot,'workspace-evidence'),limits:AUTHORING_LIMITS,archiveLimits:limits,editLimits,preprocessingLimits:{maxDecodedWorkingBytes:0,maxPixelVisits:0}}})
    opened=await command('open',{manifest:continuationPath})
    const binding={workspace:opened.workspaceId}
    receipt.workspaceId=opened.workspaceId
    console.log(JSON.stringify({stage:'opened',scope:receipt.scope,workspaceId:opened.workspaceId,runRoot}))
    const planned=await command('plan',binding)
    if(planned.candidateSha256!==build.sha256)throw new Error('Selected-final continuation changed the planned archive bytes')
    const built=await command('build',{...binding,plan:planned.planId})
    if(built.candidateSha256!==build.sha256||sha(await readFile(built.candidate.path))!==build.sha256)throw new Error('Selected-final continuation changed the built archive bytes')
    receipt.buildId=built.buildId
    let evaluation
    try{evaluation=await command('evaluate',{...binding,build:built.buildId})}
    catch(error){throw new Error('The toolkit evaluation failed, so the build is not certified: '+error.message)}
    if(evaluation.candidateSha256!==build.sha256)throw new Error('Evaluation refers to a different archive')
    receipt.evaluation=evaluation
    receipt.authoringSmoke=await authoringSmokeOf(runRoot,evaluation,build.sha256)
    if(evaluation.disposition==='accepted'&&receipt.authoringSmoke.status!=='passed')
      throw new Error('The toolkit did not retain a passing browser smoke test for these bytes')
    if(evaluation.disposition!=='accepted')throw new Error('The toolkit evaluation did not accept the build (disposition '+evaluation.disposition+'), so it is not certified')
    if(sha(await readFile(continuationPath))!==sha(continuationBytes)||sha(await readFile(await ownedPath(base,outputRoot,finalPath)))!==build.sha256)throw new Error('Selected source or archive changed during certification')
    let exported=await command('export',{...binding,build:built.buildId,output:temporary})
    if(exported.status==='recovery-required'&&exported.recoverable)exported=await command('recover-export',{...binding,export:exported.exportId})
    if(exported.status!=='complete'||exported.candidateSha256!==build.sha256||sha(await readFile(temporary))!==build.sha256)throw new Error('Toolkit export is incomplete or changed final bytes')
    receipt.export=exported
    const replay=await command('replay',{...binding,build:built.buildId})
    if(replay.disposition!=='matched'||replay.candidateSha256!==build.sha256||replay.replayWrites!==0||replay.agents!==0)throw new Error('Exact authoring replay did not match')
    receipt.replay=replay
    receipt.continuation='verified'
  }else{
    // default structural certification skips the 0-assertion empty continuation; export exact verified final bytes
    receipt.continuation='skipped'
    receipt.authoringSmoke={status:'skipped'}
    await writeFile(temporary,final,{flag:'wx'})
  }
  // * nothing the verdict covers may move meanwhile: every pointer file byte for byte & every final archive's bytes, checked
  // before the certified export takes its name
  const moved=await changedPointers(snapshots)
  if(moved.length)throw new Error('Build pointers changed during certification: '+moved.join(', '))
  for(const snapshot of snapshots.values())if(sha(await readFile(await ownedPath(base,outputRoot,snapshot.pointer.destination)))!==snapshot.pointer.sha256)throw new Error('A final archive changed during certification: '+snapshot.pointer.destination)
  // a link never replaces a name, so a file that appeared meanwhile is checked like one that was there before
  await link(temporary,destination).catch(async error=>{if(error.code!=='EEXIST')throw error;await refuseConflict(destination,build.sha256)})
  if(sha(await readFile(await ownedPath(base,outputRoot,destination)))!==build.sha256)throw new Error('The certified export differs from the final archive: '+destination)
  receipt.destination=destination
  receipt.status='structurally-certified'
}catch(error){failure=error;receipt.status='failed';receipt.error=error.message}
finally{
  if(opened){
    try{receipt.closed=await command('close',{workspace:opened.workspaceId});if(receipt.closed.closed!==true)throw new Error('Authoring workspace did not close normally')}
    catch(error){failure??=error;receipt.status='failed';receipt.error=failure.message}
  }
  // the session's own cleanup (its host waits out every call) must finish cleanly, as each stage's process had to
  if(session){
    session.child.stdin.end()
    const code=await session.exited
    if(session.log&&session.errors.length>session.logged)await appendFile(session.log,session.errors.slice(session.logged))
    if(code!==0){failure??=new Error('The authoring session did not shut down cleanly (exit '+code+'): '+session.errors.slice(-2000).trim());receipt.status='failed';receipt.error=failure.message}
  }
  if(temporary)await rm(temporary,{force:true})
}
await save('receipt.json',receipt)
if(failure)throw new Error(failure.message+'; receipt: '+join(runRoot,'receipt.json'))
await writeFile(join(evidenceRoot,'latest-certification.json'),JSON.stringify(receipt,null,2)+'\n')
console.log(JSON.stringify({status:receipt.status,scope:receipt.scope,smokeTests:'not-run',authoringSmoke:receipt.authoringSmoke.status,gameplayAcceptance:false,destination:receipt.destination??null,sha256:receipt.hashes.finalArchive,finalArchivesVerified:Object.keys(receipt.profileVerification).length,receipt:join(runRoot,'receipt.json')}))
