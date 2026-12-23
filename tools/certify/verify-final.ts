// tools/certify/verify-final.ts
// verify one build pointer's final archive, the exact bytes players get, & read the manifest's pointer set once

import {readFile,readdir} from 'node:fs/promises'
import {join,relative} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {root,sha,ir,media,authoring,evaluation} from '../core/toolkit.mjs'
import {COMPILE_LIMITS,BUILD_LIMITS,admissionLimitsOf} from '../core/limits.mjs'
import {bindCompareMap,bindZonesReceipt} from '../gate/gate-policy.mjs'
import {PROFILES,SETTINGS_MARKER} from '../core/engine.mjs'
import {archiveId,ownedPath,pointerId,pointerName,sourceRoot,POINTER_SCHEMA} from '../core/archives.mjs'
import {readOwnedReceipt,readGeneratedManifest,readProfileInputs,replayProfile,changedSources} from './certification-profile.mjs'
import {scratchExtensionProblems,turboWarpExtensionProblems,extensionResources} from '../core/turbowarp-extensions.mjs'

type Json=Record<string,any>
type Counts={error:number;warning:number;info:number}
type Diagnostic={severity:string;code:string;message:string}
type ManifestEntry={profile:string;acts:number[];tier?:string;standalone?:boolean}

// one pointer file read once: its raw bytes (re-compared before certify records its verdict) & what they parse to
export type PointerSnapshot={id:string;name:string;path:string;pointerSha256:string;pointer:Json;entry:ManifestEntry}

// what certify already holds for an id: the final bytes it read once, & for turbowarp its edit admission, round trip & replay
export type Given={bytes?:Buffer;admitted?:Json;roundtrip?:{result:Json;outputBytes:Uint8Array};replayed?:boolean}

// the run-wide facts every id must share: the live toolkit, the build run & a per-run cache of source file hashes
export type Context={liveToolkit:Json;buildRunId:string;hashes:Map<string,string>}

// the bounded evidence one final archive leaves in the certification receipt
export type FinalVerification={
  role:'final'
  id:string
  status:'verified'|'failed'
  problems:string[]
  profile:string
  tier:string
  acts:number[]
  schema:'turbowarp'|'scratch-official'|null
  pointerSha256:string
  finalSha256:string|null
  byteLength:number|null
  compiledSha256:string|null
  compileReceiptSha256:string|null
  settingsReceiptSha256:string|null
  compactionReceiptSha256:string|null
  sourceMapReceiptSha256:string|null
  zonesReceiptSha256:string|null
  compareMapSha256:Record<string,string>|null
  stages:Record<string,'passed'|'failed'|'not-run'>
  admission:Json|null
  graph:{counts:Counts;codes:Record<string,number>}|null
  static:{counts:Counts;codes:Record<string,number>;sample:Diagnostic[]}|null
  roundtrip:Json|null
  media:Json|null
  extensions:Json|null
  settings:Json|null
  clones:Json|null
  // * structural evidence only: certify runs no tape, so smoke & gameplay stay not-run here (tools/gate/gate.mjs reports them)
  smoke:'not-run'
  gameplay:'not-run'
}

const STAGES=['pointer','receipts','toolkit','sources','settings','clones','admission','schema','graph','static','extensions','roundtrip','media'] as const
const MAX_PROBLEMS=50,SAMPLE=20
const profileOf=(name:string)=>Object.values(PROFILES as Record<string,Json>).find(view=>view.name===name)
const byCode=(diagnostics:Diagnostic[])=>{const codes:Record<string,number>={};for(const item of diagnostics)codes[item.severity+':'+item.code]=(codes[item.severity+':'+item.code]??0)+1;return codes}

// the manifest's archive ids, as tools/build/build.mjs names them
export const manifestIds=(entries:ManifestEntry[])=>entries.map(entry=>archiveId(PROFILES[entry.profile],entry.acts,entry.tier??'max',entry.standalone??false))

// every pointer file of the zone read once, its id set exactly the manifest's & each pointer's profile, acts & tier its
// entry's; a missing, extra, unparsable or mislabelled pointer throws naming every one
export async function readPointerSet(zoneRoot:string,entries:ManifestEntry[]):Promise<Map<string,PointerSnapshot>> {
  const ids=manifestIds(entries),evidence=join(zoneRoot,'evidence')
  const names=(await readdir(evidence)).filter(name=>pointerId(name)!==null).sort()
  const found=names.map(name=>pointerId(name) as string),problems:string[]=[]
  for(const id of ids)if(!found.includes(id))problems.push('missing '+pointerName(id))
  for(const id of found)if(!ids.includes(id))problems.push(pointerName(id)+' names no manifest archive')
  if(new Set(ids).size!==ids.length)problems.push('the manifest names one archive id twice')
  const snapshots=new Map<string,PointerSnapshot>()
  for(const [index,id] of ids.entries()) {
    if(!found.includes(id))continue
    const path=join(evidence,pointerName(id)),bytes=await readFile(path),entry=entries[index]
    let pointer:Json
    try{pointer=JSON.parse(bytes.toString('utf8'))}catch{problems.push(pointerName(id)+' is not json');continue}
    const view=profileOf(pointer.profile)
    if(pointer.schemaVersion!==POINTER_SCHEMA)problems.push(pointerName(id)+' has schema '+pointer.schemaVersion)
    else if(view!==PROFILES[entry.profile]||!isDeepStrictEqual(pointer.acts,entry.acts)||pointer.tier!==(entry.tier??'max'))problems.push(pointerName(id)+' names profile '+pointer.profile+', acts '+pointer.acts+', tier '+pointer.tier+' for its manifest entry')
    snapshots.set(id,{id,name:pointerName(id),path,pointerSha256:sha(bytes),pointer,entry})
  }
  if(problems.length)throw new Error('The zone\'s build pointers differ from its manifest: '+problems.join('; '))
  return snapshots
}

// the ids whose pointer file changed since readPointerSet read it, a removed one included
export async function changedPointers(snapshots:Map<string,PointerSnapshot>):Promise<string[]> {
  const changed:string[]=[]
  for(const snapshot of snapshots.values()){const bytes=await readFile(snapshot.path).catch(()=>null);if(!bytes||sha(bytes)!==snapshot.pointerSha256)changed.push(snapshot.id)}
  return changed
}

// why a final archive's extensions break its runtime: a scratch one must stay extension free, a turbowarp one pass the
// shared metadata rule tools/build/build.mjs also applies, w/ its vendored copies the toolkit allowlist's pins & its pointer
// naming the archive's own urls; each final archive gets this check of its own
async function extensionProblems(json:Json,pointer:Json,tw:boolean):Promise<string[]> {
  if(!tw)return scratchExtensionProblems(json)
  const problems:string[]=[],allowlist=media.TURBOWARP_EXTENSION_ALLOWLIST_V1 as Json[]
  for(const entry of await extensionResources())if(!allowlist.some(pin=>pin.id===entry.id&&pin.url===entry.url&&pin.scriptSha256===entry.sha256))problems.push('vendored '+entry.id+' differs from the toolkit allowlist')
  problems.push(...turboWarpExtensionProblems(json))
  const sorted=(record:Json|undefined)=>JSON.stringify(Object.entries(record??{}).sort(([a],[b])=>a<b?-1:1))
  if(sorted(pointer.extensionURLs)!==sorted(json.extensionURLs))problems.push('the pointer\'s extensionURLs differ from the archive\'s')
  return problems
}

// why the build's source map (source-map.json) fails to name these final bytes: every entry must resolve in its own target
// to a top-level root at its recorded position, a definition exactly when it maps a procedure, w/ its aliases & comments
// present; the settings & section comments it names must exist too
export function sourceMapProblems(map:Json,project:Json,finalSha256:string,plan:Json):string[] {
  const problems:string[]=[],targets=project.targets as Json[]
  const blockOf=(target:Json|undefined,id:unknown)=>typeof id==='string'&&target&&Object.hasOwn(target.blocks??{},id)&&!Array.isArray(target.blocks[id])?target.blocks[id]:null
  const hasComment=(ref:Json|null|undefined)=>typeof ref?.commentId==='string'&&Object.hasOwn(targets[ref.targetIndex]?.comments??{},ref.commentId)
  if(map.schemaVersion!==1||map.kind!=='scratch-workspace-source-map'||map.planSha256!==plan.planSha256||
    map.finalSha256!==finalSha256||map.candidateSha256!==plan.candidateSha256)problems.push('the source map names another plan or archive')
  if(!Array.isArray(map.entries))return [...problems,'the source map lists no entries']
  const mapped=new Set(map.entries.map((entry:Json)=>JSON.stringify([entry.targetIndex,entry.blockId])))
  if(map.entries.length!==plan.costs.scriptRoots||mapped.size!==map.entries.length)problems.push('the source map must cover every compiled root exactly once')
  const unresolved=map.entries.filter((entry:Json)=>{
    const target=targets[entry.targetIndex],block=blockOf(target,entry.blockId)
    return !block||block.topLevel!==true||block.parent!==null||(block.opcode==='procedures_definition')!==(entry.ownerKind==='procedure')||(entry.x!==null&&block.x!==entry.x)||(entry.y!==null&&block.y!==entry.y)
      ||Object.values(entry.aliases??{}).some(id=>id!==null&&!blockOf(target,id))||(entry.commentIds??[]).some((commentId:string)=>!hasComment({targetIndex:entry.targetIndex,commentId}))
  })
  if(unresolved.length)problems.push(unresolved.length+' of '+map.entries.length+' source map entries do not resolve in the final archive, first '+unresolved[0].ownerKind+' '+unresolved[0].logicalId+' in target '+unresolved[0].targetIndex)
  if((map.settingsComment&&!hasComment(map.settingsComment))||(map.sectionComments??[]).some((ref:Json)=>!hasComment(ref)))problems.push('a settings or section comment the source map names is not in the final archive')
  return problems
}

// the receipt chain from the compiler's bytes to the final ones: compile.json -> settings.json -> (a capped tier's)
// compaction.json -> pointer, the compile under tools/core/limits.mjs & its manifest the generated one, unchanged
async function receiptChain(zoneRoot:string,snapshot:PointerSnapshot,finalSha256:string,record:FinalVerification,fail:(stage:string,why:string)=>void,replayed=false) {
  const {pointer,id}=snapshot,view=profileOf(pointer.profile) as Json
  const inputs=await readProfileInputs(zoneRoot,pointer)
  const compileBytes=await readOwnedReceipt(zoneRoot,pointer,'compile.json'),compile=JSON.parse(compileBytes.toString('utf8'))
  record.compiledSha256=inputs.evidence.compiledSha256
  record.compileReceiptSha256=sha(compileBytes)
  record.settingsReceiptSha256=inputs.evidence.settingsSha256
  if(compile.destination!==pointer.compiled.destination||compile.sha256!==inputs.evidence.compiledSha256||compile.plan?.candidateSha256!==compile.sha256)fail('receipts','the compiler\'s bytes differ from their plan or compile receipt')
  if(Object.entries(COMPILE_LIMITS).some(([key,value])=>compile.plan?.limits?.[key]!==value))fail('receipts','compiled under limits other than tools/core/limits.mjs')
  // * the manifest is read only at this id's canonical location, the check every reuse shares (a missing one fails too)
  const {manifest}=await readGeneratedManifest(zoneRoot,id,pointer,compile.plan).catch((error:Error)=>{throw new Error('receipts: '+error.message)})
  if(!isDeepStrictEqual(manifest.runtimeTargets,[view.runtimeTarget])||manifest.scenarios?.length!==0||manifest.assertions?.length!==0)fail('receipts','the generated manifest is not the profile\'s empty-scenario '+view.runtimeTarget.runtime+' target')
  const {settings,evidence}=inputs
  if(settings.inputSha256!==evidence.compiledSha256||settings.inputByteLength!==inputs.compiled.length)fail('settings','the settings receipt names other compiled bytes')
  if(evidence.compact) {
    const compactionBytes=await readOwnedReceipt(zoneRoot,pointer,'compaction.json'),compaction=JSON.parse(compactionBytes.toString('utf8'))
    record.compactionReceiptSha256=sha(compactionBytes)
    if(compaction.inputSha256!==settings.outputSha256||compaction.outputSha256!==finalSha256)fail('settings','the compaction receipt does not join the settings output to the final archive')
  } else if(settings.outputSha256!==finalSha256||settings.outputByteLength!==pointer.byteLength)fail('settings','the settings receipt names other final bytes')
  // * the post-compile passes replayed here w/ the pointer's own settings & tier must reproduce the final bytes
  if(!replayed)await replayProfile(inputs)
  return {compile,settings,evidence,limits:admissionLimitsOf(compile.plan.limits,authoring)}
}

// the detached settings comment the final archive must keep, on the stage, as the settings receipt wrote it
function settingsComment(project:Json,settings:Json):string|null {
  const found=project.targets.flatMap((target:Json)=>Object.values(target.comments??{}).filter((comment:any)=>comment.text.includes(SETTINGS_MARKER)).map(comment=>({target,comment:comment as Json})))
  if(found.length!==1||!found[0].target.isStage||found[0].comment.blockId!=null||found[0].comment.text!==settings.commentText)return 'the final archive lost or changed its detached settings marker'
  return null
}

function missingMapNames(map:Json,zoneId:string,project:Json):string[] {
  const problems:string[]=[]
  const sprites=new Set((project.targets as Json[]).filter(t=>!t.isStage).map(t=>t.name))
  const stage=(project.targets as Json[]).find(t=>t.isStage)
  const stageVars=new Set(Object.values(stage?.variables??{}).map((entry:any)=>entry[0]))
  const stageLists=new Set(Object.values(stage?.lists??{}).map((entry:any)=>entry[0]))
  const missingTarget=[...Object.values(map.targets??{}),...(map.drop?.targets??[])].find(name=>!sprites.has(name))
  if(missingTarget)problems.push('compare map for '+zoneId+' names absent archive target '+missingTarget)
  const missingVar=[...(map.drop?.variables??[]),...(map.fill?.variables??[])].find(name=>!stageVars.has(name))
  if(missingVar)problems.push('compare map for '+zoneId+' names absent stage variable '+missingVar)
  const missingList=[...(map.drop?.lists??[]),...(map.fill?.lists??[])].find(name=>!stageLists.has(name))
  if(missingList)problems.push('compare map for '+zoneId+' names absent stage list '+missingList)
  return problems
}

// verify a combined project's zones.json and every compare-<zone>.json against canonical bytes, pointer & final archive
async function verifyCompareMapReceipts(zoneRoot:string,snapshot:PointerSnapshot,finalSha256:string,project:Json,record:FinalVerification,fail:(stage:string,why:string)=>void) {
  const {pointer}=snapshot
  let zoneManifest:Json|null=null
  try {zoneManifest=JSON.parse(await readFile(join(zoneRoot,'manifest.json'),'utf8'))}
  catch(error:any) {if(error?.code!=='ENOENT'){fail('receipts','unreadable zone manifest ('+(error instanceof Error?error.message:String(error))+')');return}}
  const isMultiManifest=Array.isArray(zoneManifest?.zones),hasPointerZones=pointer.zones!==undefined||pointer.zonesReceiptSha256!==undefined
  if(!isMultiManifest&&!hasPointerZones)return
  if(zoneManifest&&!isMultiManifest&&hasPointerZones){fail('receipts','non-multi archive pointer carries combined zones metadata');return}
  let zonesBytes:Buffer
  try {
    zonesBytes=await readOwnedReceipt(zoneRoot,pointer,'zones.json')
    record.zonesReceiptSha256=sha(zonesBytes)
  } catch(error) {fail('receipts','unreadable zones.json ('+(error instanceof Error?error.message:String(error))+')');return}
  const {problems,receipt,zones}=bindZonesReceipt(zonesBytes,{
    zone:zoneManifest?.id,archiveId:snapshot.id,profile:pointer.profile,acts:pointer.acts,tier:pointer.tier,finalSha256,
    expectedZones:zoneManifest?.zones?.map((entry:Json)=>entry.id),pointerZones:pointer.zones,
    pointerZonesReceiptSha256:pointer.zonesReceiptSha256,requirePointer:true,
  })
  for(const problem of problems)fail('receipts',problem)
  if(problems.length)return
  const compareMapSha256:Record<string,string>={}
  for(const entry of zones as Json[]) {
    try {
      const compareBytes=await readOwnedReceipt(zoneRoot,pointer,entry.compare)
      const checked=bindCompareMap(entry,compareBytes,receipt)
      for(const problem of checked.problems)fail('receipts',problem)
      if(checked.problems.length)continue
      for(const problem of missingMapNames(checked.map,entry.id,project))fail('receipts',problem)
      compareMapSha256[entry.id]=checked.sha256
    } catch(error) {fail('receipts','unreadable '+entry.compare+' ('+(error instanceof Error?error.message:String(error))+')')}
  }
  record.compareMapSha256=compareMapSha256
}

/**
 * Verify one pointer's final archive: receipts, toolkit, sources, settings, clones, admission, schema, graph, static
 * counts, extensions, round trip & media, every check on the one buffer read here (or handed in), never re-read.
 * A failed check fails the record by stage; an unexpected error fails it too, so every id reports.
 */
export async function verifyFinalArchive(zoneRoot:string,snapshot:PointerSnapshot,context:Context,given:Given={}):Promise<{record:FinalVerification;replay:Json|null}> {
  const {pointer,id}=snapshot,view=profileOf(pointer.profile)
  const tw=view?.runtimeTarget?.runtime==='turbowarp'
  const record:FinalVerification={role:'final',id,status:'failed',problems:[],profile:pointer.profile,tier:pointer.tier,acts:pointer.acts,schema:view?(tw?'turbowarp':'scratch-official'):null,pointerSha256:snapshot.pointerSha256,finalSha256:null,byteLength:null,compiledSha256:null,compileReceiptSha256:null,settingsReceiptSha256:null,compactionReceiptSha256:null,sourceMapReceiptSha256:null,zonesReceiptSha256:null,compareMapSha256:null,
    stages:Object.fromEntries(STAGES.map(stage=>[stage,'not-run'])),admission:null,graph:null,static:null,roundtrip:null,media:null,extensions:null,settings:null,clones:null,smoke:'not-run',gameplay:'not-run'}
  const fail=(stage:string,why:string)=>{record.stages[stage]='failed';if(record.problems.length<MAX_PROBLEMS)record.problems.push(stage+': '+why)}
  const pass=(...stages:string[])=>{for(const stage of stages)if(record.stages[stage]==='not-run')record.stages[stage]='passed'}
  let replay:Json|null=null
  try {
    if(!view)throw new Error('unknown profile '+pointer.profile)
    // the final bytes, read once & only from the zone's own builds/; every later check reads this buffer
    const destination=await ownedPath(zoneRoot,join(zoneRoot,'builds'),pointer.destination).catch((error:Error)=>{throw new Error('pointer: its archive is not the zone\'s own under builds/ ('+error.message+')')})
    const bytes=given.bytes??await readFile(destination)
    const finalSha256=sha(bytes)
    record.finalSha256=finalSha256
    record.byteLength=bytes.length
    if(finalSha256!==pointer.sha256||bytes.length!==pointer.byteLength)throw new Error('pointer: '+relative(root,destination)+' differs from '+snapshot.name)
    if(pointer.buildRunId!==context.buildRunId)fail('pointer','built in run '+String(pointer.buildRunId).slice(0,12)+', not '+context.buildRunId.slice(0,12))
    pass('pointer')
    const changes=pointer.toolkit?Object.keys({...pointer.toolkit,...context.liveToolkit}).filter(key=>!isDeepStrictEqual(pointer.toolkit[key],context.liveToolkit[key])):['missing']
    if(changes.length)fail('toolkit','the toolkit changed since the build ('+changes.join(', ')+')')
    pass('toolkit')
    const {compile,settings,evidence,limits}=await receiptChain(zoneRoot,snapshot,finalSha256,record,fail,Boolean(given.replayed))
    replay=evidence
    pass('receipts','settings')
    // stale: the build's inputs, typed sources & settings sources must still hash as the build recorded them
    const stale=[...await changedSources(pointer.sourceFiles??[],root,context.hashes),...await changedSources(compile.plan.sourceFiles??[],sourceRoot(zoneRoot,id),context.hashes),...await changedSources(settings.sourceFiles??[],root,context.hashes)]
    if(!pointer.sourceFiles?.length)stale.push('the pointer records no build inputs')
    if(stale.length)fail('sources','changed since the build: '+stale.slice(0,10).join(', ')+(stale.length>10?' and '+(stale.length-10)+' more':''))
    pass('sources')
    record.settings={settings:pointer.settings,compact:evidence.compact,commentText:settings.commentText}
    // each act's world clones replace the other's, so the native ceiling holds per act
    const acts=(pointer.acts as number[]).map(act=>'act'+act)
    record.clones={...Object.fromEntries(acts.map(act=>[act,pointer.clones?.[act]?.total??null])),peak:pointer.clones?.peak??null}
    if(acts.some(act=>!(pointer.clones?.[act]?.total<=BUILD_LIMITS.clones)))fail('clones','more than the native '+BUILD_LIMITS.clones+' clone ceiling in an act, or none recorded')
    pass('clones')

    // admission under this profile's own compile ceilings, one archive unzip shared by inspection & the round trip
    const admitted=given.admitted??await media.admitSb3ForEdit(bytes,limits)
    if(admitted.archive.metrics.sha256!==finalSha256)throw new Error('admission: the admitted archive is not the final bytes')
    record.admission={limits:admitted.limits,archiveLimits:limits.limits,archive:admitted.archive.metrics,projectCounts:admitted.projectCounts,completedStages:admitted.completedStages}
    pass('admission')
    const inspection=await evaluation.inspectSelectedProjectFromAdmittedSb3(bytes,admitted.archive,{turboWarpOnly:tw})
    if(inspection.input.sha256!==finalSha256)throw new Error('inspection: inspected other bytes')
    // an inspection stops at its first failed stage, so a later one stays not-run & fails the record
    for(const stage of ['admission','schema','graph','static'] as const) {
      if(inspection.stages[stage]==='passed')pass(stage)
      else fail(stage,inspection.issues.find((issue:Json)=>issue.code.includes(stage.toUpperCase()))?.message??'stage '+inspection.stages[stage])
    }
    if(inspection.stages.schema==='failed')for(const error of inspection.schema?.errors?.slice(1,5)??[])fail('schema',error)
    if(!inspection.canRun)fail('graph','the toolkit marks the project unable to run')
    // * static warnings are counted, never failed; graph errors fail through its stage
    if(inspection.graph)record.graph={counts:inspection.graph.counts,codes:byCode(inspection.graph.diagnostics)}
    if(inspection.static)record.static={counts:inspection.static.counts,codes:byCode(inspection.static.diagnostics),sample:inspection.static.diagnostics.filter((item:Diagnostic)=>item.severity!=='info').slice(0,SAMPLE).map((item:Diagnostic)=>({severity:item.severity,code:item.code,message:String(item.message).slice(0,200)}))}

    const extensionIssues=await extensionProblems(admitted.project,pointer,tw)
    record.extensions={extensions:admitted.project.extensions??[],extensionURLs:admitted.project.extensionURLs??{},problems:extensionIssues}
    for(const issue of extensionIssues)fail('extensions',issue)
    const marker=settingsComment(admitted.project,settings)
    if(marker)fail('settings',marker)
    pass('extensions','settings')
    // the editor source map must name blocks of these final bytes, not the compiler's ids a compaction renamed
    try {
      const sourceMapBytes=await readOwnedReceipt(zoneRoot,pointer,'source-map.json')
      record.sourceMapReceiptSha256=sha(sourceMapBytes)
      for(const problem of sourceMapProblems(JSON.parse(sourceMapBytes.toString('utf8')),admitted.project,finalSha256,compile.plan))fail('receipts',problem)
    } catch(error) {fail('receipts','unreadable source map ('+(error instanceof Error?error.message:String(error))+')')}
    await verifyCompareMapReceipts(zoneRoot,snapshot,finalSha256,admitted.project,record,fail)

    // media preservation: every referenced asset present & the project & its media surviving an exact round trip
    record.media={metrics:admitted.media.metrics,missingReferencedAssetPaths:admitted.media.missingReferencedAssetPaths.slice(0,SAMPLE)}
    if(admitted.media.missingReferencedAssetPaths.length)fail('media',admitted.media.missingReferencedAssetPaths.length+' referenced assets are missing')
    pass('media')
    const roundtrip=given.roundtrip??await ir.roundTripAdmittedSb3(bytes,admitted.archive,{limits:limits.limits})
    const {jsonDiffs,assetDiffs,...result}=roundtrip.result
    record.roundtrip={...result,jsonDiffCount:jsonDiffs.length,assetDiffCount:assetDiffs.length,inputArchiveSha256:finalSha256,outputArchiveSha256:sha(roundtrip.outputBytes)}
    if(!result.lossless||!result.contentExact)fail('roundtrip','the final bytes did not survive an exact project-and-media round trip')
    pass('roundtrip')
  } catch(error) {
    const message=error instanceof Error?error.message:String(error)
    const stage=STAGES.find(name=>message.startsWith(name+': '))
    if(stage)fail(stage,message.slice(stage.length+2));else record.problems.push(message.slice(0,1000))
  }
  record.status=!record.problems.length&&Object.values(record.stages).every(stage=>stage==='passed')?'verified':'failed'
  return {record,replay}
}
