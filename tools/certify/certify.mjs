// tools/certify/certify.mjs
// certify every final archive of a zone's build structurally, never claiming smoke or gameplay acceptance

import '../verify/entry.ts'
import {authoringSmokeOf} from './authoring-smoke.ts'
import {readFile,writeFile,appendFile,mkdir,readdir,link,lstat,rm,open} from 'node:fs/promises'
import {lstatSync,renameSync,unlinkSync,constants as fsConstants} from 'node:fs'
import {isDeepStrictEqual} from 'node:util'
import {spawn} from 'node:child_process'
import {randomUUID} from 'node:crypto'
import {resolve,join,relative,isAbsolute,dirname,basename,sep} from 'node:path'
import {root,toolkit,sha,ir,edit,media,authoring,toolkitIdentity,readIdentity} from '../core/toolkit.mjs'
import {toolchain,shipsMp3,zoneBuildRunId} from '../build/build-inputs.mjs'
import {applyProjectSettings,SETTINGS_SOURCE_PATHS} from '../build/project-settings.mjs'
import {SK_ZONE_IDS,isSkBuild,readAssetManifest,readOwnedReceipt,readGeneratedManifest,readSkPointer,verifyProfileReceipts,retainedEvidenceProblem,profileReplaysMatch,settingsReplayMatches,certificationPolicyHash,checkCertificationReceipt,changedSources} from './certification-profile.mjs'
import {manifestIds,readPointerSet,changedPointers,verifyFinalArchive} from './verify-final.ts'
import {COMPILE_LIMITS,AUTHORING_LIMITS,RESOURCE_PROFILE,admissionLimitsOf} from '../core/limits.mjs'
import {PROFILES,PROJECT_SETTINGS,SETTINGS_MARKER,ZONE_ORDER} from '../core/engine.mjs'
import {campaignMultiProblems} from '../gate/gate-policy.mjs'
import {POINTER_SCHEMA,ownedPath,pointerId,pointerName,readPointer,sourceRoot as sourceRootOf} from '../core/archives.mjs'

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
const CAMPAIGN_ZONE_IDS=ZONE_ORDER.map(([id])=>id)
const DEADLINE_EXIT_CODE=124
const deadlineRaw=process.env.MSIS3_DEADLINE_MS
const deadlineMs=deadlineRaw===undefined||deadlineRaw===''?null:Number(deadlineRaw)
if(deadlineMs!==null&&(!Number.isFinite(deadlineMs)||deadlineMs<=0))throw new Error('MSIS3_DEADLINE_MS must be a positive epoch timestamp in milliseconds')
const base=join(root,'zones',args.zone??'hydrocity'),evidenceRoot=join(base,'evidence'),outputRoot=join(base,'builds')
const zoneManifest=JSON.parse(await readFile(join(base,'manifest.json'),'utf8')),zoneId=zoneManifest.id
const sk=await isSkBuild(base,zoneManifest)
let receipt
const failedVerification=()=>{
  const failed=Object.values(receipt?.profileVerification??{}).filter(record=>record.status!=='verified')
  return failed.length?new Error('Final archive verification failed for '+failed.map(record=>record.id+' ('+record.problems.slice(0,3).join('; ')+')').join(', ')):null
}
const checkDeadline=stage=>{
  if(deadlineMs!==null&&Date.now()>=deadlineMs){
    if(sk){const hard=failedVerification();if(hard)throw hard}
    throw Object.assign(new Error('MSIS3_DEADLINE_MS reached before '+stage+' for zone '+zoneId),{exitCode:DEADLINE_EXIT_CODE})
  }
}
const beforeRun=stage=>{
  try{checkDeadline(stage)}
  catch(error){console.error(error.message);process.exit(DEADLINE_EXIT_CODE)}
}
if(Array.isArray(zoneManifest.zones)){
  const multiProblems=campaignMultiProblems({zoneId,zoneIds:zoneManifest.zones.map(entry=>entry.id),archiveIds:manifestIds(zoneManifest.archives),zoneOrder:CAMPAIGN_ZONE_IDS,skZones:SK_ZONE_IDS,requireFullSk:false})
  if(multiProblems.length)throw new Error('zones/'+zoneId+'/manifest.json: '+multiProblems.join('; '))
}
const runRoot=resolve(args['run-root']??join(evidenceRoot,'certification-'+new Date().toISOString().replaceAll(':','-')))
const inside=(parent,path)=>{const local=relative(parent,path);return local!==''&&local!=='..'&&!local.startsWith('..'+sep)&&!isAbsolute(local)}
if(!inside(evidenceRoot,runRoot))throw new Error('Certification evidence must stay inside '+relative(root,evidenceRoot))
if(args['expected-sha256']&&!/^[a-f0-9]{64}$/.test(args['expected-sha256']))throw new Error('Expected SHA-256 must contain 64 lowercase hexadecimal digits')
const toolkitChangesOf=(a,b)=>[...new Set([...Object.keys(a),...Object.keys(b)])].filter(key=>JSON.stringify(a[key])!==JSON.stringify(b[key]))
const buildRunMatches=pointer=>typeof pointer?.toolchain==='object'&&pointer.toolchain!==null&&!Array.isArray(pointer.toolchain)&&sha(JSON.stringify({sourceFiles:pointer.sourceFiles,toolkit:pointer.toolkit,toolchain:pointer.toolchain}))===pointer.buildRunId
const assetManifestFor=(manifest,pointers)=>{
  const unreleased=pointers.some(pointer=>Array.isArray(pointer?.unreleasedInputs)&&pointer.unreleasedInputs.length>0)
  return unreleased?{...manifest,released:false,unreleasedInputs:true}:manifest
}
const READ_FLAGS=typeof fsConstants?.O_RDONLY==='number'?(fsConstants.O_RDONLY|(fsConstants.O_NOFOLLOW??0)|(fsConstants.O_NONBLOCK??0)):'r'
const sameFile=(a,b)=>Boolean(a&&b&&a.isFile()&&b.isFile()&&a.dev===b.dev&&a.ino===b.ino)
const statNoent=path=>lstat(path,{bigint:true}).catch(error=>{if(error.code==='ENOENT')return null;throw error})
const statNoentSync=path=>lstatSync(path,{bigint:true,throwIfNoEntry:false})??null
const removeOwned=async(path,info)=>{
  if(!info)return
  const current=await statNoent(path)
  if(sameFile(current,info))await rm(path,{force:true})
}
const readRegularFile=async(path,expectedInfo=null)=>{
  const info=await statNoent(path)
  if(!info)throw Object.assign(new Error('Missing file: '+path),{code:'ENOENT'})
  if(!info.isFile())throw new Error('Unexpected non-file at '+path)
  if(expectedInfo&&!sameFile(info,expectedInfo))throw new Error('File identity changed: '+path)
  const handle=await open(path,READ_FLAGS)
  try{
    const fdInfo=await handle.stat({bigint:true})
    if(!fdInfo.isFile())throw new Error('Unexpected non-file at '+path)
    if(!sameFile(fdInfo,info))throw new Error('File changed during read: '+path)
    return {info:fdInfo,bytes:await handle.readFile()}
  }finally{
    await handle.close().catch(()=>{})
  }
}
const readCanonicalRegular=async(owner,path)=>{
  if(typeof path!=='string'||!path)throw new Error('Expected a path under '+owner)
  const resolved=resolve(base,path)
  if(!inside(owner,resolved))throw new Error(resolved+' sits outside '+owner)
  const info=await statNoent(resolved)
  if(!info)throw Object.assign(new Error('Missing file: '+resolved),{code:'ENOENT'})
  if(!info.isFile())throw new Error('Unexpected non-file at '+resolved)
  const canonical=await ownedPath(base,owner,resolved)
  const result=await readRegularFile(canonical,info)
  return {path:canonical,...result}
}
const verifyOwnedBytes=async(path,expectedInfo,expectedBytes,label)=>{
  const {bytes}=await readRegularFile(path,expectedInfo)
  if(!bytes.equals(expectedBytes))throw new Error(label+' bytes changed: '+path)
}
const verifyLiveToolkit=async(expectedToolkit,when)=>{
  const currentToolkit=await readIdentity()
  const changes=toolkitChangesOf(expectedToolkit,currentToolkit)
  if(changes.length)throw new Error('The toolkit changed '+when+' ('+changes.join(', ')+'); rebuild')
  return currentToolkit
}
// an explicit --output must be a new file; the content-addressed default may already hold the final bytes, never others
const refuseConflict=async(destination,finalSha256,finalByteLength)=>{
  let bytes
  if(sk){
    const info=await statNoent(destination)
    if(!info)return
    if(!info.isFile())throw new Error('Unexpected non-file at '+destination)
    bytes=(await readCanonicalRegular(outputRoot,destination)).bytes
  }else{
    try{bytes=await readFile(await ownedPath(base,outputRoot,destination))}catch(error){if(error.code==='ENOENT')return;throw error}
  }
  if(args.output)throw new Error('Final output already exists: '+destination)
  if(sha(bytes)!==finalSha256||(sk&&finalByteLength!==undefined&&bytes.length!==finalByteLength))throw new Error('A different file already holds the certified name: '+destination)
}
// every pointer must come from the build run named, exactly one per manifest archive under its profile, acts & tier: a
// partly failed run leaves an older pointer whose run id differs
const mixedRuns=(snapshots,runId)=>{
  const mixed=[...snapshots.values()].filter(snapshot=>snapshot.pointer.buildRunId!==runId)
  return !runId||mixed.length?'The zone\'s build pointers come from different build runs: '+mixed.map(snapshot=>snapshot.name).join(', '):null
}
// read every manifest build pointer, checking regular-file types before any read in &K mode so a fifo cannot block
const readCheckedPointerSet=async()=>{
  if(!sk)return readPointerSet(base,zoneManifest.archives)
  const evInfo=await statNoent(evidenceRoot)
  if(!evInfo?.isDirectory())throw new Error('Certification evidence directory is not a real directory: '+evidenceRoot)
  await ownedPath(base,base,evidenceRoot)
  const entries=zoneManifest.archives,ids=manifestIds(entries)
  const names=await profileNames(),found=names.map(name=>pointerId(name))
  const problems=[]
  for(const id of ids)if(!found.includes(id))problems.push('missing '+pointerName(id))
  for(const id of found)if(!ids.includes(id))problems.push(pointerName(id)+' names no manifest archive')
  if(new Set(ids).size!==ids.length)problems.push('the manifest names one archive id twice')
  for(const name of new Set([...names,...ids.map(pointerName)])){
    const path=join(evidenceRoot,name)
    const info=await statNoent(path)
    if(info&&!info.isFile())throw new Error('Build pointer is not a regular file: '+path)
  }
  const snapshots=new Map()
  for(const [index,id] of ids.entries()){
    if(!found.includes(id))continue
    const name=pointerName(id),path=join(evidenceRoot,name),entry=entries[index]
    const {bytes}=await readCanonicalRegular(evidenceRoot,path)
    let pointer
    try{pointer=JSON.parse(bytes.toString('utf8'))}catch{problems.push(name+' is not json');continue}
    const view=Object.values(PROFILES).find(candidate=>candidate.name===pointer.profile)
    if(pointer.schemaVersion!==POINTER_SCHEMA)problems.push(name+' has schema '+pointer.schemaVersion)
    else if(view!==PROFILES[entry.profile]||!isDeepStrictEqual(pointer.acts,entry.acts)||pointer.tier!==(entry.tier??'max'))problems.push(name+' names profile '+pointer.profile+', acts '+pointer.acts+', tier '+pointer.tier+' for its manifest entry')
    snapshots.set(id,{id,name,path,pointerSha256:sha(bytes),pointer,entry})
  }
  if(problems.length)throw new Error('The zone\'s build pointers differ from its manifest: '+problems.join('; '))
  return snapshots
}
const pointerProblem=async runId=>{
  let snapshots
  try{snapshots=await readCheckedPointerSet()}catch(error){return error.message}
  return mixedRuns(snapshots,runId)
}
// a change to the certifier or any of its local replay rules requires fresh evidence
if(sk)beforeRun('startup')
const policySha256=await certificationPolicyHash()
const profileNames=async()=>(await readdir(evidenceRoot)).filter(name=>pointerId(name)!==null).sort()
// skip a zone whose latest certification already covers this build: the same archive, build run, live toolkit,
// toolchain & private asset manifest, the receipts, typed manifest & sources it froze unchanged, every pointer's
// archive, its receipt & the export in place. anything else certifies; so do --force, --output & --run-root
const latestPath=join(evidenceRoot,'latest-certification.json')
const receiptPath=join(runRoot,'receipt.json')
let current,liveToolkit,liveToolchain,liveAssetManifest
const unchanged=async(entries,sourceBase)=>!(await changedSources(entries??[],sourceBase)).length
// whether the latest certification names this pointer's archive, build run, toolkit & toolchain
const latestNamesBuild=async(latest,pointer,toolkitState,toolchainState)=>latest.hashes?.finalArchive===pointer.sha256&&(!args['expected-sha256']||args['expected-sha256']===pointer.sha256)&&latest.buildRunId===pointer.buildRunId&&Boolean(pointer.toolkit)&&!toolkitChangesOf(pointer.toolkit,toolkitState).length&&!toolkitChangesOf(latest.toolkitIdentity,toolkitState).length&&buildRunMatches(pointer)&&isDeepStrictEqual(pointer.toolchain,toolchainState)&&isDeepStrictEqual(latest.toolchain,toolchainState)&&!await pointerProblem(pointer.buildRunId)
// whether every pointer reads back & the receipts, typed manifest, toolchain, manifest & sources the latest certification froze are unchanged
const frozenInputsUnchanged=async(latest,pointer,latestBytes,toolkitState,toolchainState,assetManifestState)=>{
  const snapshots=await readCheckedPointerSet()
  const expectedAssetManifest=assetManifestFor(assetManifestState,[...snapshots.values()].map(snapshot=>snapshot.pointer))
  if(!isDeepStrictEqual(latest.assetManifest,expectedAssetManifest))return false
  const checkReplays=async()=>profileReplaysMatch(base,await profileNames(),latest,policySha256,{continuation:runContinuation,toolchain:toolchainState,assetManifest:expectedAssetManifest})
  if(!sk&&!await checkReplays())return false
  const compileBytes=await readOwnedReceipt(base,pointer,'compile.json'),settingsBytes=await readOwnedReceipt(base,pointer,'settings.json')
  const {bytes:manifestBytes}=await readGeneratedManifest(base,'turbowarp',pointer,JSON.parse(compileBytes).plan)
  if(sha(compileBytes)!==latest.hashes.compileReceipt||sha(settingsBytes)!==latest.hashes.settingsReceipt||sha(manifestBytes)!==latest.hashes.typedManifest)return false
  if(!await unchanged(pointer.sourceFiles,root)||!await unchanged(JSON.parse(compileBytes).plan.sourceFiles,sourceRootOf(base,'turbowarp'))||!await unchanged(JSON.parse(settingsBytes).sourceFiles,root))return false
  if(!sk)return true
  // re-run live input discovery, then confirm candidate metadata, live toolkit, pointers, archives, export, retained evidence & receipts still match
  if(!await checkReplays())return false
  if(!isDeepStrictEqual(await readAssetManifest(root),assetManifestState))return false
  if(toolkitChangesOf(toolkitState,await readIdentity()).length)return false
  const finalNames=await profileNames()
  if(!isDeepStrictEqual(finalNames,[...snapshots.values()].map(snapshot=>snapshot.name).sort()))return false
  for(const snapshot of snapshots.values()){
    const {bytes}=await readCanonicalRegular(evidenceRoot,snapshot.path)
    if(sha(bytes)!==snapshot.pointerSha256)return false
  }
  for(const snapshot of snapshots.values()){
    const {bytes}=await readCanonicalRegular(outputRoot,snapshot.pointer.destination)
    if(sha(bytes)!==snapshot.pointer.sha256||bytes.length!==snapshot.pointer.byteLength)return false
  }
  const {bytes:exportBytes}=await readCanonicalRegular(outputRoot,latest.destination)
  if(sha(exportBytes)!==pointer.sha256||exportBytes.length!==pointer.byteLength)return false
  const {bytes:latestNow}=await readCanonicalRegular(evidenceRoot,latestPath)
  if(!latestNow.equals(latestBytes))return false
  await checkCertificationReceipt(base,latest,latestBytes)
  if(await retainedEvidenceProblem(base,latest,finalNames,{pointer,compileBytes,settingsBytes,manifestBytes}))return false
  return true
}
const coveringReceipt=async()=>{
  const latestBytes=sk?(await readCanonicalRegular(evidenceRoot,latestPath)).bytes:await readFile(latestPath)
  const latest=JSON.parse(latestBytes)
  if(latest.status!=='structurally-certified'||(sk&&latest.schemaVersion!==2))return null
  const picked=sk?await readSkPointer(base,'turbowarp'):await readPointer(base,'turbowarp')
  const toolkitState=sk?await readIdentity():await toolkitIdentity()
  const toolchainState=toolchain(shipsMp3(zoneManifest))
  const assetManifestState=await readAssetManifest(root)
  // its receipt copy must sit in the zone's own run folder, byte for byte (tools/certify/certification-profile.mjs, which throws)
  const {pointer}=picked,covering=await checkCertificationReceipt(base,latest,latestBytes)
  if(!await latestNamesBuild(latest,pointer,toolkitState,toolchainState))return null
  // the export it names must still hold the final bytes, or certifying again restores it (or refuses a conflict)
  const exportBytes=sk?(await readCanonicalRegular(outputRoot,latest.destination)).bytes:await readFile(await ownedPath(base,outputRoot,latest.destination))
  if(sha(exportBytes)!==pointer.sha256||(sk&&exportBytes.length!==pointer.byteLength))return null
  return await frozenInputsUnchanged(latest,pointer,latestBytes,toolkitState,toolchainState,assetManifestState)?{receipt:covering,sha256:pointer.sha256}:null
}
if(!force&&!args.output&&!args['run-root']){
  if(sk)beforeRun('coverage')
  const covered=await coveringReceipt().catch(()=>null)
  if(covered){
    if(sk)beforeRun('reuse')
    console.log(JSON.stringify({status:'skipped',reason:'the latest certification already covers this archive, build run and toolkit; pass --force to certify again',scope:'structural certification only',gameplayAcceptance:false,sha256:covered.sha256,receipt:covered.receipt}))
    process.exit(0)
  }
}
beforeRun('startup')
if(sk){
  const evInfo=await statNoent(evidenceRoot)
  if(evInfo&&!evInfo.isDirectory())throw new Error('Certification evidence directory is not a real directory: '+evidenceRoot)
}
await mkdir(evidenceRoot,{recursive:true})
if(sk){
  const evInfo=await statNoent(evidenceRoot)
  if(!evInfo?.isDirectory())throw new Error('Certification evidence directory is not a real directory: '+evidenceRoot)
  await ownedPath(base,base,evidenceRoot)
  const runParent=dirname(runRoot)
  if(runParent!==evidenceRoot){
    const parentInfo=await statNoent(runParent)
    if(!parentInfo?.isDirectory())throw new Error('Certification run parent must be a canonical directory under '+relative(root,evidenceRoot))
    await ownedPath(base,evidenceRoot,runParent)
  }
}
await mkdir(runRoot,{recursive:false,mode:0o700})
if(sk){
  const runInfo=await statNoent(runRoot)
  if(!runInfo?.isDirectory())throw new Error('Certification run directory is not a real directory: '+runRoot)
  await ownedPath(base,evidenceRoot,runRoot)
}
const jsonText=value=>JSON.stringify(value,null,2)+'\n'
const save=(name,value)=>writeFile(join(runRoot,name),jsonText(value),{flag:'wx',mode:0o600})
// stage in a unique sibling temp file & hardlink to path so EEXIST, fstat or partial-write failures never leave an empty target or remove unrelated files
const createExclusive=async(path,data)=>{
  if(await statNoent(path))throw Object.assign(new Error('File already exists: '+path),{code:'EEXIST'})
  const bytes=Buffer.isBuffer(data)?data:Buffer.from(data)
  const name=basename(path)
  const staging=join(dirname(path),(name.startsWith('.')?name:'.'+name)+'.'+randomUUID()+'.tmp')
  const handle=await open(staging,'wx',0o600)
  let info=null,closed=false,linked=false
  try{
    info=await handle.stat({bigint:true})
    if(!info.isFile())throw new Error('Unexpected non-file staged at '+staging)
    await handle.writeFile(bytes)
    const written=await handle.stat({bigint:true})
    if(!sameFile(written,info)||written.size!==BigInt(bytes.length))throw new Error('Incomplete write to '+staging)
    try{await handle.close()}finally{closed=true}
    const staged=await statNoent(staging)
    if(!sameFile(staged,info)||staged.size!==BigInt(bytes.length))throw new Error('Staged file changed before link: '+staging)
    await link(staging,path)
    linked=true
    const created=await statNoent(path)
    if(!sameFile(created,info)||created.size!==BigInt(bytes.length))throw new Error('Created file changed after link: '+path)
    await removeOwned(staging,info)
    return written
  }catch(error){
    if(!closed)await handle.close().catch(()=>{})
    if(linked)await removeOwned(path,info).catch(()=>{})
    if(info)await removeOwned(staging,info).catch(()=>{})
    throw error
  }
}
// the admission ceilings are the compile's, read from its plan once the build's receipts are trusted
let limits,editLimits
receipt={schemaVersion:2,scope:'structural certification only',smokeTests:'not-run',gameplayScenarioCount:0,gameplayAssertionCount:0,gameplayAcceptance:false,runRoot,toolkit,node:process.execPath,status:'pending'}
let opened,failure,hostPath,session,temporary,temporaryInfo=null,linkedExport,snapshots,initialLatest=null,publishedLatest=null
// compare each fetched live input before the next deadline check so an expired clock cannot mask a detected mismatch
const verifyLiveBuildInputs=async stage=>{
  checkDeadline(stage)
  const liveRunId=await zoneBuildRunId(basename(base))
  if(liveRunId!==receipt.buildRunId)throw new Error('The buildRunId differs from the current build inputs; rebuild')
  checkDeadline(stage)
  await verifyLiveToolkit(liveToolkit,'during certification')
  checkDeadline(stage)
  if(!isDeepStrictEqual(await readAssetManifest(root),liveAssetManifest))throw new Error('The private asset manifest changed during certification')
  checkDeadline(stage)
  const liveNames=await profileNames()
  if(!isDeepStrictEqual(liveNames,[...snapshots.values()].map(snapshot=>snapshot.name).sort()))throw new Error('Build pointers changed during certification')
  for(const snapshot of snapshots.values()){
    const {bytes}=await readCanonicalRegular(evidenceRoot,snapshot.path)
    if(sha(bytes)!==snapshot.pointerSha256)throw new Error('Build pointers changed during certification: '+snapshot.id)
  }
  for(const snapshot of snapshots.values()){
    checkDeadline('hash '+snapshot.id)
    const {bytes}=await readCanonicalRegular(outputRoot,snapshot.pointer.destination)
    if(sha(bytes)!==snapshot.pointer.sha256||bytes.length!==snapshot.pointer.byteLength)throw new Error('A final archive changed during certification: '+snapshot.pointer.destination)
  }
  checkDeadline('verify receipts and sources')
  const checkedReceipts=await verifyProfileReceipts(base,liveNames,receipt,{sk:true})
  if(!checkedReceipts.ok||!checkedReceipts.tw)throw new Error('Build receipts or generated sources changed during certification'+(checkedReceipts.reason?': '+checkedReceipts.reason:''))
  checkDeadline('verify retained evidence')
  const retainedProblem=await retainedEvidenceProblem(base,receipt,liveNames,checkedReceipts.tw)
  if(retainedProblem)throw new Error('Retained certification evidence changed during certification: '+retainedProblem)
}
const verifyLatestUnchanged=async(snapshot,when)=>{
  const currentLatest=await statNoent(latestPath)
  if(currentLatest&&!currentLatest.isFile())throw new Error('Unexpected non-file at '+latestPath)
  if(snapshot){
    if(!currentLatest)throw new Error('Existing latest certification vanished '+when+': '+latestPath)
    if(!sameFile(currentLatest,snapshot.info))throw new Error('Existing latest certification changed '+when+': '+latestPath)
    await verifyOwnedBytes(latestPath,snapshot.info,snapshot.bytes,'Existing latest certification')
  }else if(currentLatest){
    throw new Error('Existing latest certification appeared '+when+': '+latestPath)
  }
}
const assertPreRenameSync=(pending,pendingInfo,receiptInfo,priorBackup,priorBackupInfo,destInfo)=>{
  if(!sameFile(statNoentSync(pending),pendingInfo))throw new Error('Staged latest certification changed before publication: '+pending)
  if(!sameFile(statNoentSync(receiptPath),receiptInfo))throw new Error('Staged receipt changed before publication: '+receiptPath)
  if(destInfo&&!sameFile(statNoentSync(receipt.destination),destInfo))throw new Error('Certified export changed before publication: '+receipt.destination)
  if(priorBackupInfo&&!sameFile(statNoentSync(priorBackup),priorBackupInfo))throw new Error('Certification backup changed before publication: '+priorBackup)
  const latestNow=statNoentSync(latestPath)
  if(latestNow&&!latestNow.isFile())throw new Error('Unexpected non-file at '+latestPath)
  if(initialLatest){
    if(!sameFile(latestNow,initialLatest.info))throw new Error('Existing latest certification changed before publication: '+latestPath)
  }else if(latestNow){
    throw new Error('Existing latest certification appeared before publication: '+latestPath)
  }
}
// preserve a linked export on failure whenever another certification references it or latestPath cannot be confirmed independent
const shouldPreserveLinkedExport=async(destination,staged)=>{
  try{
    const latestStat=await statNoent(latestPath)
    if(!latestStat)return false
    if(publishedLatest&&sameFile(latestStat,publishedLatest))return false
    if(!latestStat.isFile())return true
    const {bytes}=await readCanonicalRegular(evidenceRoot,latestPath)
    const parsed=JSON.parse(bytes.toString('utf8'))
    if(typeof parsed?.destination!=='string'||!parsed.destination)return true
    const referenced=resolve(base,parsed.destination)
    if(referenced===destination)return true
    const refInfo=await statNoent(referenced).catch(()=>null)
    return sameFile(refInfo,staged)
  }catch{
    return true
  }
}
const fail=error=>{
  if(sk&&error?.exitCode===DEADLINE_EXIT_CODE){const hard=failedVerification();if(hard)error=hard}
  failure??=error
  receipt.status='failed'
  receipt.error=failure.message
  if(failure.exitCode===DEADLINE_EXIT_CODE)receipt.deadlineHit=true
}
const cleanupFailure=error=>{
  if(!sk)throw error
  fail(error)
}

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
  checkDeadline('verify-build')
  if(sk){
    const existing=await statNoent(latestPath)
    if(existing){
      if(!existing.isFile())throw new Error('Unexpected non-file at '+latestPath)
      initialLatest=await readCanonicalRegular(evidenceRoot,latestPath)
    }
  }
  const {pointer:build,bytes:final,path:finalPath}=current=sk?await readSkPointer(base,'turbowarp'):await readPointer(base,'turbowarp')
  // * the toolkit, toolchain & private asset manifest the build loaded must be the ones live now, and
  // every pointer must come from the same build run
  liveToolkit=sk?await readIdentity():await toolkitIdentity()
  liveToolchain=toolchain(shipsMp3(zoneManifest))
  liveAssetManifest=await readAssetManifest(root)
  if(!build.toolkit)throw new Error('The build pointer records no toolkit identity; rebuild')
  const toolkitChanges=toolkitChangesOf(build.toolkit,liveToolkit)
  if(toolkitChanges.length)throw new Error('The toolkit changed since the build ('+toolkitChanges.join(', ')+'); rebuild')
  if(!build.toolchain)throw new Error('The build pointer records no toolchain identity; rebuild')
  const toolchainChanges=toolkitChangesOf(build.toolchain,liveToolchain)
  if(toolchainChanges.length)throw new Error('The toolchain changed since the build ('+toolchainChanges.join(', ')+'); rebuild')
  if(!buildRunMatches(build))throw new Error('The build pointer buildRunId does not match its sourceFiles, toolkit and toolchain; rebuild')
  receipt.toolkitIdentity=liveToolkit
  receipt.toolchain=liveToolchain
  // * each pointer file is read once here & compared byte for byte before the receipt is written
  snapshots=await readCheckedPointerSet()
  if(!isDeepStrictEqual(snapshots.get('turbowarp').pointer,build))throw new Error('The turbowarp build pointer changed during certification')
  if(snapshots.has('turbowarp')&&snapshots.has('turbowarp-hfr')&&snapshots.get('turbowarp').pointer.sha256===snapshots.get('turbowarp-hfr').pointer.sha256)throw new Error('turbowarp and turbowarp-hfr pointers must not share the same archive digest')
  const problem=mixedRuns(snapshots,build.buildRunId)
  if(problem)throw new Error(problem)
  receipt.buildRunId=build.buildRunId
  receipt.assetManifest=assetManifestFor(liveAssetManifest,[...snapshots.values()].map(snapshot=>snapshot.pointer))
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
  if(JSON.stringify(settings.settings)!==JSON.stringify(PROJECT_SETTINGS)||JSON.stringify(build.settings)!==JSON.stringify(PROJECT_SETTINGS))throw new Error('Final build must preserve 640x360, 60 Hz, disabled fencing and the high-quality pen layer')
  if(JSON.stringify(settings.sourceFiles.map(file=>file.path).sort())!==JSON.stringify([...SETTINGS_SOURCE_PATHS].sort()))throw new Error('Settings source closure is incomplete')
  const freeze=async(entries,sourceBase,destinationRoot)=>{
    for(const file of entries){
      const source=await ownedPath(sourceBase,sourceBase,file.path)
      const bytes=sk?(await readRegularFile(source)).bytes:await readFile(source)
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
  const context={liveToolkit,liveToolchain,buildRunId:build.buildRunId,hashes:new Map()}
  receipt.profileReplays={}
  receipt.profileVerification={}
  const verified=async(id,given)=>{
    checkDeadline('verify-'+id)
    const snapshot=snapshots.get(id)
    let passGiven=given
    if(sk&&!passGiven?.bytes&&typeof snapshot.pointer.destination==='string'&&snapshot.pointer.destination){
      const resolvedArchive=resolve(base,snapshot.pointer.destination)
      if(inside(outputRoot,resolvedArchive)){
        const archiveInfo=await statNoent(resolvedArchive)
        if(archiveInfo&&!archiveInfo.isFile())throw new Error('Archive is not a regular file: '+resolvedArchive)
        if(archiveInfo){
          const {bytes}=await readCanonicalRegular(outputRoot,resolvedArchive)
          passGiven={...passGiven,bytes}
        }
      }
    }
    const {record,replay}=await verifyFinalArchive(base,snapshot,context,passGiven)
    receipt.profileVerification[id]=record
    if(replay)receipt.profileReplays[snapshot.name]=replay
    await save('final-'+id+'.json',record)
  }
  for(const id of snapshots.keys())if(id!=='turbowarp')await verified(id)
  receipt.postCompileReplayed=[...snapshots.values()].map(snapshot=>snapshot.name).sort()
  receipt.policySha256=policySha256

  // admit under the compile's ceilings; store compact media metrics rather than dumping every per-asset record
  if(sk)checkDeadline('admit')
  const admitted=await media.admitSb3ForEdit(final,{limits,editLimits,resourceProfile:RESOURCE_PROFILE})
  const admission={sha256:build.sha256,completedStages:admitted.completedStages,limits:admitted.limits,archive:admitted.archive.metrics,jsonMetrics:admitted.jsonMetrics,projectCounts:admitted.projectCounts,media:{metrics:admitted.media.metrics,missingReferencedAssetPaths:admitted.media.missingReferencedAssetPaths.slice(0,20)}}
  await save('admission.json',admission)
  receipt.admission={passed:true,path:join(runRoot,'admission.json'),sha256:build.sha256}
  if(sk)checkDeadline('roundtrip')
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
  receipt.clones=twRecord.clones
  if(twRecord.compiledSha256!==receipt.hashes.compiled||twRecord.compileReceiptSha256!==receipt.hashes.compileReceipt||twRecord.settingsReceiptSha256!==receipt.hashes.settingsReceipt)throw new Error('The turbowarp receipts changed during certification')
  // read-only: every scratch archive must stay free of turbowarp extensions, or scratch.mit.edu would refuse or break it
  const scratchIds=[...snapshots.keys()].filter(id=>id.startsWith('scratch-'))
  receipt.scratchArchivesChecked=scratchIds.map(id=>snapshots.get(id).name)
  receipt.scratchExtensionFree=scratchIds.every(id=>receipt.profileVerification[id].stages.extensions==='passed')
  const failed=failedVerification()
  if(failed)throw failed

  checkDeadline('export')
  const destination=resolve(args.output??join(outputRoot,zoneId+'-turbowarp-structural-'+build.sha256.slice(0,12)+'.sb3'))
  if(!inside(outputRoot,destination))throw new Error('Certified artifact must stay inside '+relative(root,outputRoot))
  if(sk){
    const outInfo=await statNoent(outputRoot)
    if(!outInfo?.isDirectory())throw new Error('Certified artifact directory is not a real directory: '+outputRoot)
    await ownedPath(base,base,outputRoot)
  }
  if(dirname(destination)!==outputRoot){
    if(sk){
      const destParent=await statNoent(dirname(destination))
      if(!destParent?.isDirectory())throw new Error('Certified artifact parent is not a real directory: '+dirname(destination))
    }
    await ownedPath(base,outputRoot,dirname(destination))
  }
  await refuseConflict(destination,build.sha256,build.byteLength)
  temporary=join(dirname(destination),'.'+basename(destination,'.sb3')+'-'+randomUUID()+'.sb3')
  if(runContinuation){
    checkDeadline('continuation')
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
    if(sk&&await statNoent(temporary))throw Object.assign(new Error('Temporary export path already exists: '+temporary),{code:'EEXIST'})
    let exported=await command('export',{...binding,build:built.buildId,output:temporary})
    if(exported.status==='recovery-required'&&exported.recoverable)exported=await command('recover-export',{...binding,export:exported.exportId})
    if(sk){
      const {info:exportedInfo,bytes:exportedBytes}=await readCanonicalRegular(outputRoot,temporary)
      if(exported.status!=='complete'||exported.candidateSha256!==build.sha256||sha(exportedBytes)!==build.sha256||exportedBytes.length!==build.byteLength)throw new Error('Toolkit export is incomplete or changed final bytes')
      temporaryInfo=exportedInfo
    }else if(exported.status!=='complete'||exported.candidateSha256!==build.sha256||sha(await readFile(temporary))!==build.sha256){
      throw new Error('Toolkit export is incomplete or changed final bytes')
    }
    receipt.export=exported
    const replay=await command('replay',{...binding,build:built.buildId})
    if(replay.disposition!=='matched'||replay.candidateSha256!==build.sha256||replay.replayWrites!==0||replay.agents!==0)throw new Error('Exact authoring replay did not match')
    receipt.replay=replay
    receipt.continuation='verified'
  }else{
    // default structural certification skips the 0-assertion empty continuation; export exact verified final bytes
    receipt.continuation='skipped'
    receipt.authoringSmoke={status:'skipped'}
    if(sk)temporaryInfo=await createExclusive(temporary,final)
    else await writeFile(temporary,final,{flag:'wx'})
  }
  // * nothing the verdict covers may move meanwhile: in &K mode defer linking the export until right before
  // publishing latest-certification.json so shutdown, staging & final validation never expose an uncertified export
  if(sk){
    await verifyOwnedBytes(temporary,temporaryInfo,final,'Temporary export')
  }else{
    checkDeadline('publish')
    if(!isDeepStrictEqual(await readAssetManifest(root),liveAssetManifest))throw new Error('The private asset manifest changed during certification')
    const moved=await changedPointers(snapshots)
    if(moved.length)throw new Error('Build pointers changed during certification: '+moved.join(', '))
    for(const snapshot of snapshots.values()){
      if(sha(await readFile(await ownedPath(base,outputRoot,snapshot.pointer.destination)))!==snapshot.pointer.sha256)throw new Error('A final archive changed during certification: '+snapshot.pointer.destination)
    }
    // a link never replaces a name, so a file that appeared meanwhile is checked like one that was there before
    try{await link(temporary,destination)}catch(error){if(error.code!=='EEXIST')throw error;await refuseConflict(destination,build.sha256)}
    if(sha(await readFile(await ownedPath(base,outputRoot,destination)))!==build.sha256)throw new Error('The certified export differs from the final archive: '+destination)
  }
  receipt.destination=destination
}catch(error){fail(error)}
finally{
  if(opened){
    try{receipt.closed=await command('close',{workspace:opened.workspaceId});if(receipt.closed.closed!==true)throw new Error('Authoring workspace did not close normally')}
    catch(error){fail(error)}
  }
  // the session's own cleanup (its host waits out every call) must finish cleanly, as each stage's process had to
  if(session){
    session.child.stdin.end()
    const code=await session.exited
    if(session.log&&session.errors.length>session.logged)await appendFile(session.log,session.errors.slice(session.logged)).catch(cleanupFailure)
    if(code!==0)fail(new Error('The authoring session did not shut down cleanly (exit '+code+'): '+session.errors.slice(-2000).trim()))
  }
  if(sk){
    if(failure&&temporary&&temporaryInfo){
      await removeOwned(temporary,temporaryInfo).catch(cleanupFailure)
      temporaryInfo=null
    }
  }else if(temporary){
    await rm(temporary,{force:true}).catch(cleanupFailure)
  }
}
if(!failure&&sk){
  // stage receipt, pending & owned backup copy first, then revalidate inputs/receipts/retained evidence, link export & publish
  const pending=join(runRoot,'pending-certification.json')
  const priorBackup=join(runRoot,'.prior-latest-'+randomUUID()+'.json')
  let receiptInfo=null,pendingInfo=null,priorBackupInfo=null
  try{
    checkDeadline('receipt')
    await verifyLatestUnchanged(initialLatest,'during certification')
    receipt.status='structurally-certified'
    const certifiedText=jsonText(receipt)
    const certifiedBytes=Buffer.from(certifiedText)
    receiptInfo=await createExclusive(receiptPath,certifiedBytes)
    checkDeadline('stage latest certification')
    pendingInfo=await createExclusive(pending,certifiedBytes)
    checkDeadline('backup latest certification')
    await verifyLatestUnchanged(initialLatest,'during staging')
    if(initialLatest){
      priorBackupInfo=await createExclusive(priorBackup,initialLatest.bytes)
    }
    await verifyLiveBuildInputs('final publish inputs')
    checkDeadline('verify staged certification')
    await verifyOwnedBytes(temporary,temporaryInfo,current.bytes,'Temporary export')
    await verifyOwnedBytes(receiptPath,receiptInfo,certifiedBytes,'Staged receipt')
    await verifyOwnedBytes(pending,pendingInfo,certifiedBytes,'Staged latest certification')
    if(priorBackupInfo){
      await verifyOwnedBytes(priorBackup,priorBackupInfo,initialLatest.bytes,'Certification backup')
    }
    await verifyLatestUnchanged(initialLatest,'before export link')
    checkDeadline('export link')
    let linkedNow=false
    try{
      await link(temporary,receipt.destination)
      linkedNow=true
      linkedExport={destination:receipt.destination,staged:temporaryInfo}
    }catch(error){
      if(error.code!=='EEXIST')throw error
      await refuseConflict(receipt.destination,current.pointer.sha256,current.pointer.byteLength)
    }
    const {info:destInfo,bytes:destBytes}=await readCanonicalRegular(outputRoot,receipt.destination)
    if(sha(destBytes)!==current.pointer.sha256||destBytes.length!==current.pointer.byteLength)throw new Error('The certified export differs from the final archive: '+receipt.destination)
    if(linkedNow&&!sameFile(destInfo,temporaryInfo))throw new Error('The certified export changed during confirmation: '+receipt.destination)
    await removeOwned(temporary,temporaryInfo)
    temporaryInfo=null
    checkDeadline('pre-publish check')
    await verifyOwnedBytes(receiptPath,receiptInfo,certifiedBytes,'Staged receipt')
    await verifyOwnedBytes(pending,pendingInfo,certifiedBytes,'Staged latest certification')
    if(priorBackupInfo){
      await verifyOwnedBytes(priorBackup,priorBackupInfo,initialLatest.bytes,'Certification backup')
    }
    await verifyLatestUnchanged(initialLatest,'before publication')
    assertPreRenameSync(pending,pendingInfo,receiptInfo,priorBackup,priorBackupInfo,destInfo)
    checkDeadline('latest certification')
    renameSync(pending,latestPath)
    publishedLatest=pendingInfo
    pendingInfo=null
    // check deadline immediately and synchronously before any async confirmation read
    checkDeadline('latest certification')
    await verifyOwnedBytes(latestPath,publishedLatest,certifiedBytes,'Published latest certification')
    checkDeadline('latest certification confirmation')
    await verifyOwnedBytes(receiptPath,receiptInfo,certifiedBytes,'Retained receipt')
    checkDeadline('latest certification confirmation')
    const {bytes:confirmedExport}=await readCanonicalRegular(outputRoot,receipt.destination)
    if(sha(confirmedExport)!==receipt.hashes.finalArchive||confirmedExport.length!==current.pointer.byteLength)throw new Error('The certified export differs from the final archive: '+receipt.destination)
    checkDeadline('latest certification confirmation')
  }catch(error){
    fail(error)
    if(publishedLatest){
      try{
        const currentLatest=statNoentSync(latestPath)
        if(sameFile(currentLatest,publishedLatest)){
          if(priorBackupInfo){
            const backupNow=statNoentSync(priorBackup)
            if(!sameFile(backupNow,priorBackupInfo))throw new Error('Backup identity changed before rollback: '+priorBackup)
            renameSync(priorBackup,latestPath)
            priorBackupInfo=null
          }else{
            try{unlinkSync(latestPath)}catch(unlinkError){if(unlinkError.code!=='ENOENT')throw unlinkError}
          }
        }
      }catch(rollbackError){
        console.error('Cannot roll back '+latestPath+': '+rollbackError.message+(priorBackupInfo?'; preserving backup '+priorBackup:''))
      }
    }
    if(priorBackupInfo){
      if(!publishedLatest){
        await removeOwned(priorBackup,priorBackupInfo).catch(cleanupError=>console.error('Cannot remove '+priorBackup+': '+cleanupError.message))
      }else{
        try{
          const latestAfterFailure=await statNoent(latestPath)
          if(initialLatest&&sameFile(latestAfterFailure,initialLatest.info)){
            await removeOwned(priorBackup,priorBackupInfo)
          }else{
            console.error('Preserving previous certification backup at '+priorBackup)
          }
        }catch(cleanupError){
          console.error('Cannot verify or remove '+priorBackup+': '+cleanupError.message)
        }
      }
    }
    if(temporary&&temporaryInfo){
      await removeOwned(temporary,temporaryInfo).catch(cleanupError=>console.error('Cannot remove '+temporary+': '+cleanupError.message))
      temporaryInfo=null
    }
    await removeOwned(pending,pendingInfo).catch(cleanupError=>console.error('Cannot remove '+pending+': '+cleanupError.message))
    await removeOwned(receiptPath,receiptInfo).catch(cleanupError=>console.error('Cannot remove '+receiptPath+': '+cleanupError.message))
  }
  if(!failure&&priorBackupInfo){
    await removeOwned(priorBackup,priorBackupInfo).catch(cleanupError=>console.error('Cannot remove '+priorBackup+': '+cleanupError.message))
  }
}
if(failure){
  // roll back only a link this run created that no independent certification depends on
  if(linkedExport){
    const {destination,staged}=linkedExport
    if(sk&&await shouldPreserveLinkedExport(destination,staged)){
      console.error('Preserving shared certified export at '+destination)
    }else{
      try{await removeOwned(destination,staged)}
      catch(rollbackError){console.error('Cannot roll back '+destination+': '+rollbackError.message)}
    }
    delete receipt.destination
  }
  let receiptSaved=true
  if(sk){
    try{await createExclusive(receiptPath,jsonText(receipt))}
    catch(writeError){
      receiptSaved=false
      console.error('Cannot write failure receipt '+receiptPath+': '+writeError.message)
    }
  }else{
    await save('receipt.json',receipt)
  }
  const suffix=receiptSaved?'; receipt: '+receiptPath:''
  if(failure.exitCode===DEADLINE_EXIT_CODE){
    console.error(failure.message+suffix)
    process.exit(DEADLINE_EXIT_CODE)
  }
  throw new Error(failure.message+suffix)
}
if(!sk){
  receipt.status='structurally-certified'
  await save('receipt.json',receipt)
  await writeFile(latestPath,JSON.stringify(receipt,null,2)+'\n')
}
console.log(JSON.stringify({status:receipt.status,scope:receipt.scope,smokeTests:'not-run',authoringSmoke:receipt.authoringSmoke.status,gameplayAcceptance:false,destination:receipt.destination??null,sha256:receipt.hashes.finalArchive,finalArchivesVerified:Object.keys(receipt.profileVerification).length,receipt:join(runRoot,'receipt.json')}))
