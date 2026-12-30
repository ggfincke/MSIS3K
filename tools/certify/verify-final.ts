// tools/certify/verify-final.ts
// verify one build pointer's final archive, the exact bytes players get, & read the manifest's pointer set once

import {readFile,readdir} from 'node:fs/promises'
import {basename,join,relative} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {root,sha,ir,media,authoring,evaluation} from '../core/toolkit.mjs'
import {COMPILE_LIMITS,admissionLimitsOf} from '../core/limits.mjs'
import {certifiedClones} from '../build/map-budget.ts'
import {audioArchiveContext,audioReceiptMissingMusic,audioReceiptTracks,audioRequiredIntro,audioRequiredTracks,bindCompareMap,bindZonesReceipt,campaignMultiProblems} from '../gate/gate-policy.mjs'
import {PROFILES,SETTINGS_MARKER,ZONE_ORDER} from '../core/engine.mjs'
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

// the run-wide facts every id must share: the live toolkit, optional toolchain, the build run & a source hash cache
export type Context={liveToolkit:Json;liveToolchain?:Json;buildRunId:string;hashes:Map<string,string>}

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
  audioReceiptSha256:string|null
  toolchain:Json|null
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
const CAMPAIGN_ZONE_IDS=(ZONE_ORDER as [string,string][]).map(([id])=>id)
const SK_ZONE_IDS=CAMPAIGN_ZONE_IDS.slice(6)
const CREATE_AUDIO_ZONES=new Set(CAMPAIGN_ZONE_IDS.slice(0,7))
const CREATE_SK_AUDIO_ZONES=new Set(CAMPAIGN_ZONE_IDS.slice(7))
// the only S3K Music sounds create_audio omits from measured audio.json track objects when no create_sk_audio zone measures them
const CREATE_AUDIO_UNMEASURED=new Set(['1-up','game-over','emerald','miniboss-intro','invincibility-intro','drowning'])
const PROTOTYPE_STAGE_LISTS=new Set(['pack acts','pack first records','pack zones'])
// the variables the music sprite plays by name; an override of fade holds silence
const MUSIC_VARIABLES=['s3k_music_name','s3k_music_requested','s3k_music_override','s3k_music_once_name']
const isMusicVariable=(name:unknown,base:string)=>typeof name==='string'&&(name===base||name.endsWith('_'+base)||name.endsWith(':'+base))
const profileOf=(name:string)=>Object.values(PROFILES as Record<string,Json>).find(view=>view.name===name)
const byCode=(diagnostics:Diagnostic[])=>{const codes:Record<string,number>={};for(const item of diagnostics)codes[item.severity+':'+item.code]=(codes[item.severity+':'+item.code]??0)+1;return codes}

// reject compact/prototype archive structures that are never release-eligible for the full campaign
export function prototypeArchiveProblems(project:Json):string[] {
  const problems:string[]=[]
  for(const target of (project?.targets??[]) as Json[]) {
    if(!target?.isStage&&target?.name==='Campaign Simulation') {
      problems.push('prototype compact archive target Campaign Simulation is not release-eligible')
    }
    if(target?.isStage) {
      for(const list of Object.values(target.lists??{}) as any[]) {
        if(Array.isArray(list)&&PROTOTYPE_STAGE_LISTS.has(list[0])) {
          problems.push('prototype compact archive stage list '+list[0]+' is not release-eligible')
        }
      }
    }
  }
  return problems
}

const sb3Literal=(input:unknown):string|null=>
  Array.isArray(input)&&Array.isArray(input[1])&&input[1][0]===10&&typeof input[1][1]==='string'?input[1][1]:null

function sb3VarName(input:unknown,blocks:Json):string|null {
  if(!Array.isArray(input))return null
  const value=input[1]
  if(Array.isArray(value)&&value[0]===12&&typeof value[1]==='string')return value[1]
  if(typeof value==='string') {
    const block=blocks[value]
    if(block&&!Array.isArray(block)&&block.opcode==='data_variable'&&typeof block.fields?.VARIABLE?.[0]==='string') {
      return block.fields.VARIABLE[0]
    }
  }
  return null
}

function sb3EqVarLiteral(block:Json|undefined,blocks:Json):{variable:string;value:string}|null {
  if(!block||Array.isArray(block)||block.opcode!=='operator_equals')return null
  const o1=block.inputs?.OPERAND1,o2=block.inputs?.OPERAND2
  const v1=sb3VarName(o1,blocks),l2=sb3Literal(o2)
  if(v1&&l2!==null)return {variable:v1,value:l2}
  const v2=sb3VarName(o2,blocks),l1=sb3Literal(o1)
  if(v2&&l1!==null)return {variable:v2,value:l1}
  return null
}

// every track a script can ask the music sprite for: the text set on a variable it plays, or on one copied into it
// (a zone's fade holds the next track in a variable of its own)
function requestedTracks(project:Json):Set<string> {
  const writes=new Map<string,{literals:string[];sources:string[]}>()
  for(const target of (project?.targets??[]) as Json[]) {
    const blocks:Json=target?.blocks??{}
    for(const block of Object.values(blocks) as Json[]) {
      const name=block?.opcode==='data_setvariableto'?block.fields?.VARIABLE?.[0]:null
      if(typeof name!=='string')continue
      if(!writes.has(name))writes.set(name,{literals:[],sources:[]})
      const literal=sb3Literal(block.inputs?.VALUE),source=sb3VarName(block.inputs?.VALUE,blocks)
      if(literal!==null)writes.get(name)!.literals.push(literal)
      else if(source!==null)writes.get(name)!.sources.push(source)
    }
  }
  const played=new Set([...writes.keys()].filter(name=>MUSIC_VARIABLES.some(base=>isMusicVariable(name,base)))),tracks=new Set<string>()
  // a set visits the names added while it's walked, so each source is followed once
  for(const name of played) {
    for(const literal of writes.get(name)?.literals??[])if(literal&&literal!=='fade')tracks.add(literal)
    for(const source of writes.get(name)?.sources??[])played.add(source)
  }
  return tracks
}

// what the music sprite's own blocks name: missing-music stop guards, sounds played outright & each intro w/ the track
// whose branch picks it (null for one picked outright)
function musicBlockNames(blocks:Json):{guarded:Set<string>;played:Set<string>;intros:{intro:string;track:string|null}[]} {
  const guarded=new Set<string>(),played=new Set<string>(),branches=new Map<string,string>(),intros:{intro:string;track:string|null}[]=[]
  const blockOf=(input:unknown):Json|undefined=>Array.isArray(input)&&typeof input[1]==='string'?blocks[input[1]]:undefined
  for(const block of Object.values(blocks) as Json[]) {
    if(block?.opcode==='control_if') {
      const cond=blockOf(block.inputs?.CONDITION),body=blockOf(block.inputs?.SUBSTACK),eq=sb3EqVarLiteral(cond,blocks)
      if(eq?.value&&isMusicVariable(eq.variable,'s3k_music_name')) {
        if(body?.opcode==='control_stop'&&body.fields?.STOP_OPTION?.[0]==='this script')guarded.add(eq.value)
        for(let id=block.inputs?.SUBSTACK?.[1];typeof id==='string'&&!branches.has(id);id=blocks[id]?.next)branches.set(id,eq.value)
      }
      const once=cond?.opcode==='operator_not'?sb3EqVarLiteral(blockOf(cond.inputs?.OPERAND),blocks):null
      if(once?.value&&isMusicVariable(once.variable,'s3k_music_once_name'))guarded.add(once.value)
    }
    if(block?.opcode==='event_whenbroadcastreceived'&&isMusicVariable(block.fields?.BROADCAST_OPTION?.[0],'music_drowning')) {
      played.add('drowning')
    }
    if(block?.opcode==='sound_playuntildone'||block?.opcode==='sound_play') {
      // a reporter covers the menu, whose own field then names nothing that plays
      const input=block.inputs?.SOUND_MENU,name=sb3Literal(input)??(input?.[0]===1?blockOf(input)?.fields?.SOUND_MENU?.[0]:null)
      if(typeof name==='string'&&name)played.add(name)
    }
  }
  for(const [id,block] of Object.entries(blocks) as [string,Json][]) {
    if(block?.opcode!=='data_setvariableto'||!isMusicVariable(block.fields?.VARIABLE?.[0],'s3k_music_intro'))continue
    const intro=sb3Literal(block.inputs?.VALUE)
    if(intro)intros.push({intro,track:branches.get(id)??null})
  }
  return {guarded,played,intros}
}

const SOUND_FORMATS=new Set(['wav','mp3','flac'])
const HEX_MD5=/^[0-9a-fA-F]{32}$/
const isPositiveInt=(value:unknown):value is number=>typeof value==='number'&&Number.isSafeInteger(value)&&value>0
const normalizeAssetId=(id:string)=>HEX_MD5.test(id)?id.toLowerCase():id

// a conflicting asset id must not hide a shared archive path
function soundAssetKeys(sound:Json):Set<string> {
  const keys=new Set<string>()
  if(typeof sound.assetId==='string'&&sound.assetId)keys.add(normalizeAssetId(sound.assetId))
  if(typeof sound?.md5ext==='string'&&sound.md5ext) {
    const dot=sound.md5ext.lastIndexOf('.')
    if(dot>0)keys.add(normalizeAssetId(sound.md5ext.slice(0,dot)))
  }
  return keys
}

function validSoundRecord(sound:Json):boolean {
  if(!sound||typeof sound!=='object'||Array.isArray(sound))return false
  if(typeof sound.name!=='string'||!sound.name||typeof sound.assetId!=='string'||!sound.assetId)return false
  if(!isPositiveInt(sound.rate)||!isPositiveInt(sound.sampleCount))return false
  if(sound.dataFormat!==undefined&&(typeof sound.dataFormat!=='string'||!SOUND_FORMATS.has(sound.dataFormat)))return false
  if(sound.md5ext!==undefined) {
    if(typeof sound.md5ext!=='string'||!sound.md5ext.startsWith(sound.assetId+'.'))return false
    const ext=sound.md5ext.slice(sound.assetId.length+1)
    if(!SOUND_FORMATS.has(ext)||(sound.dataFormat!==undefined&&ext!==sound.dataFormat))return false
  }
  return true
}

// tracks create_audio puts on S3K Music w/o measured audio.json metadata, minus any measured by a create_sk_audio zone
function unmeasuredAllowedTracks(zoneIds:string[],selectedActs:number[]|null|undefined,combined:boolean):Set<string> {
  const expectedMeasured=new Set<string>(),candidateUnmeasured=new Set<string>()
  for(const id of zoneIds) {
    const tracks=audioRequiredTracks(id,selectedActs,{combined}) as string[]
    if(CREATE_SK_AUDIO_ZONES.has(id)) {
      for(const name of tracks)expectedMeasured.add(name)
    } else if(CREATE_AUDIO_ZONES.has(id)) {
      for(const name of tracks) {
        if(CREATE_AUDIO_UNMEASURED.has(name))candidateUnmeasured.add(name)
        else expectedMeasured.add(name)
      }
    }
  }
  return new Set([...candidateUnmeasured].filter(name=>!expectedMeasured.has(name)))
}

// index S3K Music sound entries & normalized asset ownership across every target in the archive
function collectSoundAssets(project:Json,musicTarget:Json) {
  const soundsByName=new Map<string,Json[]>(),duplicateNames=new Set<string>(),assetOwners=new Map<string,string[]>()
  const registerAsset=(sound:Json,label:string)=>{
    for(const key of soundAssetKeys(sound)) {
      const owners=assetOwners.get(key)??[]
      owners.push(label);assetOwners.set(key,owners)
    }
  }
  const malformedList=musicTarget.sounds!==undefined&&!Array.isArray(musicTarget.sounds)
  const musicSounds=Array.isArray(musicTarget.sounds)?(musicTarget.sounds as Json[]):[]
  let unnamedCount=0
  for(const sound of musicSounds) {
    if(sound&&typeof sound==='object'&&!Array.isArray(sound)&&typeof sound.name==='string'&&sound.name) {
      const list=soundsByName.get(sound.name)??[]
      if(list.length)duplicateNames.add(sound.name)
      list.push(sound);soundsByName.set(sound.name,list)
      registerAsset(sound,sound.name)
    } else {
      unnamedCount++
      if(sound&&typeof sound==='object'&&!Array.isArray(sound))registerAsset(sound,'<unnamed>')
    }
  }
  for(const target of (project?.targets??[]) as Json[]) {
    if(target===musicTarget||!Array.isArray(target?.sounds))continue
    const targetName=typeof target?.name==='string'&&target.name?target.name:'<target>'
    for(const sound of target.sounds as Json[]) {
      if(!sound||typeof sound!=='object'||Array.isArray(sound))continue
      const soundName=typeof sound.name==='string'&&sound.name?sound.name:'<unnamed>'
      registerAsset(sound,targetName+'/'+soundName)
    }
  }
  return {soundsByName,duplicateNames,assetOwners,unnamedCount,malformedList}
}

// check S3K Music sound presence, valid metadata, receipt sample/rate match & unique asset identities across targets
function soundMetadataProblems(
  project:Json,
  musicTarget:Json,
  required:Set<string>,
  trackMetadata:Map<string,Json>,
  {allowedUnmeasured,requireSkRate=false}:{allowedUnmeasured?:Set<string>;requireSkRate?:boolean}={},
):string[] {
  const problems:string[]=[]
  const {soundsByName,duplicateNames,assetOwners,unnamedCount,malformedList}=collectSoundAssets(project,musicTarget)
  if(malformedList)problems.push('S3K Music sounds list is malformed')
  if(unnamedCount)problems.push('S3K Music has malformed unnamed sound entries ('+unnamedCount+')')
  if(duplicateNames.size)problems.push('S3K Music has duplicate sound entries for: '+[...duplicateNames].sort().join(', '))
  const sorted=[...required].sort(),missing:string[]=[],malformed=new Set<string>(),unmeasured=new Set<string>()
  const mismatched=new Set<string>(),sharedByAsset=new Map<string,string[]>()
  for(const name of sorted) {
    const entries=soundsByName.get(name)
    if(!entries?.length){missing.push(name);continue}
    const meta=trackMetadata.get(name)
    for(const sound of entries) {
      for(const key of soundAssetKeys(sound)) {
        const distinctOwners=[...new Set(assetOwners.get(key)??[])].sort()
        if(distinctOwners.length>1&&!sharedByAsset.has(key))sharedByAsset.set(key,distinctOwners)
      }
      if(!validSoundRecord(sound)){malformed.add(name);continue}
      if(meta) {
        const expectedRate=meta.sampleRate??(requireSkRate?44100:null)
        const rateMismatch=expectedRate!==null&&sound.rate!==expectedRate
        const durationMismatch=meta.durationSeconds!==null&&Math.abs(sound.sampleCount/sound.rate-meta.durationSeconds)>1/sound.rate
        if(sound.sampleCount!==meta.sampleCount||rateMismatch||durationMismatch) {
          mismatched.add(name+' (archive '+sound.sampleCount+'@'+sound.rate+', receipt '+meta.sampleCount+(expectedRate?'@'+expectedRate:'')+')')
        }
      } else if(allowedUnmeasured&&!allowedUnmeasured.has(name)) {
        unmeasured.add(name)
      } else if(requireSkRate&&sound.rate!==44100) {
        mismatched.add(name+' (archive '+sound.sampleCount+'@'+sound.rate+', expected 44100 Hz)')
      }
    }
  }
  if(missing.length)problems.push('S3K Music is missing required recordings: '+missing.join(', '))
  if(malformed.size)problems.push('S3K Music has malformed recording metadata for: '+[...malformed].sort().join(', '))
  if(unmeasured.size)problems.push('S3K Music required recordings lack measured audio.json metadata: '+[...unmeasured].sort().join(', '))
  if(mismatched.size)problems.push('S3K Music recording metadata disagrees with audio.json for: '+[...mismatched].sort().join(', '))
  if(sharedByAsset.size) {
    const groups=[...sharedByAsset.values()].map(names=>names.join(', ')).sort()
    problems.push('S3K Music reuses shared audio assets across distinct recordings: '+groups.join('; '))
  }
  return problems
}

/**
 * Check S3K Music for missing-music stop guards (engine/presentation/audio.py) & recordings the archive needs but lacks.
 *
 * It needs the tracks, reachable intros & drowning sound the generator gives its zones and selected acts, those its
 * audio.json mappings (receipts) name, every sound its scripts play or request, & the intro of each. Every required
 * recording must carry valid metadata matching its receipt & a unique asset identity; a single-act build keeps the
 * intro branch of a track it never requests, which needs nothing, even beside an unused copy of it.
 */
export function archiveMissingRecordings(
  project:Json,
  {expectedZones=null,acts,requireFullCampaign=false,receipts=[]}:{expectedZones?:string[]|null;acts?:number[];requireFullCampaign?:boolean;receipts?:unknown[]}={},
):string[] {
  const musicTargets=((project?.targets??[]) as Json[]).filter(t=>!t?.isStage&&t?.name==='S3K Music')
  if(!musicTargets.length)return ['archive is missing S3K Music target']
  const musicTarget=musicTargets[0]
  const zoneIds=requireFullCampaign?CAMPAIGN_ZONE_IDS:expectedZones??[]
  const combined=requireFullCampaign||zoneIds.length>1,selectedActs=requireFullCampaign?null:acts
  const ctx=audioArchiveContext(zoneIds,{acts:acts??null,receipts,combined,requireFullCampaign}) as {
    problems:string[];aligned:boolean;actsErr:string|null;trackMetadata:Map<string,Json>;receiptStreamed:Set<string>;
    optionalIntros:Set<string>;hasNonCreateSkZone:boolean;engineIntros:string[]
  }
  const problems:string[]=[...ctx.problems]
  if(musicTargets.length>1)problems.push('archive has duplicate S3K Music targets')
  if(requireFullCampaign&&expectedZones!==null&&!isDeepStrictEqual(expectedZones,CAMPAIGN_ZONE_IDS)) {
    problems.push('full campaign expectedZones must list all '+CAMPAIGN_ZONE_IDS.length+' campaign zones in order')
  }
  if(zoneIds.length&&!receipts.length)problems.push('archive is missing audio.json receipts')
  const {guarded,played,intros}=musicBlockNames(musicTarget.blocks??{})
  const receiptTrackNames=ctx.aligned
    ?receipts.flatMap((record,index)=>audioReceiptTracks(record,{zoneId:zoneIds[index]}) as string[])
    :receipts.flatMap(record=>audioReceiptTracks(record) as string[])
  const required=new Set<string>([...played,...requestedTracks(project),...receiptTrackNames])
  if(!ctx.actsErr) {
    for(const id of zoneIds) {
      const tracks=audioRequiredTracks(id,selectedActs,{combined}) as string[]
      if(!tracks.length)problems.push('archive has no campaign audio tracks for '+String(id)+' acts '+String(selectedActs))
      for(const name of tracks)required.add(name)
    }
  }
  for(const track of [...required]) {
    const intro=audioRequiredIntro(track) as string|null
    if(intro)required.add(intro)
  }
  const reachableIntros=new Set<string>()
  for(const {intro,track} of intros) {
    if(track===null||required.has(track)){required.add(intro);reachableIntros.add(intro)}
  }
  const allowedUnmeasured=ctx.aligned&&!ctx.actsErr?unmeasuredAllowedTracks(zoneIds,selectedActs,combined):undefined
  if(allowedUnmeasured) {
    const soundNames=new Set<string>((Array.isArray(musicTarget.sounds)?musicTarget.sounds:[]).map((s:Json)=>s?.name).filter((n:unknown):n is string=>typeof n==='string'))
    for(const intro of [...reachableIntros].sort()) {
      if(!ctx.receiptStreamed.has(intro)&&!allowedUnmeasured.has(intro)) {
        problems.push('S3K Music has reachable intro branch for '+intro+' omitted from audio.json')
      }
    }
    for(const intro of [...ctx.optionalIntros].sort()) {
      if(!ctx.receiptStreamed.has(intro)&&soundNames.has(intro)) {
        problems.push('S3K Music has optional intro recording '+intro+' omitted from audio.json')
      }
    }
  }
  if(guarded.size)problems.push('S3K Music contains missing-music stop guards for: '+[...guarded].sort().join(', '))
  const requireSkRate=zoneIds.length>0&&zoneIds.every(id=>SK_ZONE_IDS.includes(id))
  problems.push(...soundMetadataProblems(project,musicTarget,required,ctx.trackMetadata,{allowedUnmeasured,requireSkRate}))
  return problems
}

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
async function verifyCompareMapReceipts(zoneRoot:string,snapshot:PointerSnapshot,finalSha256:string,project:Json,record:FinalVerification,fail:(stage:string,why:string)=>void):Promise<{zoneManifest:Json|null;isMultiManifest:boolean}> {
  const {pointer}=snapshot
  let zoneManifest:Json|null=null
  try {zoneManifest=JSON.parse(await readFile(join(zoneRoot,'manifest.json'),'utf8'))}
  catch(error:any) {if(error?.code!=='ENOENT'){fail('receipts','unreadable zone manifest ('+(error instanceof Error?error.message:String(error))+')');return {zoneManifest:null,isMultiManifest:false}}}
  const isMultiManifest=Array.isArray(zoneManifest?.zones),hasPointerZones=pointer.zones!==undefined||pointer.zonesReceiptSha256!==undefined
  if(!isMultiManifest&&!hasPointerZones)return {zoneManifest,isMultiManifest:false}
  if(zoneManifest&&!isMultiManifest&&hasPointerZones){fail('receipts','non-multi archive pointer carries combined zones metadata');return {zoneManifest,isMultiManifest:false}}
  if(zoneManifest&&isMultiManifest) {
    const multiProblems=campaignMultiProblems({
      zoneId:zoneManifest.id,zoneIds:zoneManifest.zones.map((entry:Json)=>entry.id),
      archiveIds:manifestIds(zoneManifest.archives),zoneOrder:CAMPAIGN_ZONE_IDS,skZones:SK_ZONE_IDS,requireFullSk:false,
    })
    for(const problem of multiProblems)fail('receipts','zones/'+zoneManifest.id+'/manifest.json: '+problem)
  }
  if(Array.isArray(pointer.zones)&&pointer.zones.some((entry:Json)=>entry?.source!==undefined)) {
    fail('receipts','replicated build pointer cannot be certified')
  }
  let zonesBytes:Buffer
  try {
    zonesBytes=await readOwnedReceipt(zoneRoot,pointer,'zones.json')
    record.zonesReceiptSha256=sha(zonesBytes)
  } catch(error) {fail('receipts','unreadable zones.json ('+(error instanceof Error?error.message:String(error))+')');return {zoneManifest,isMultiManifest}}
  const {problems,receipt,zones}=bindZonesReceipt(zonesBytes,{
    zone:zoneManifest?.id,archiveId:snapshot.id,profile:pointer.profile,acts:pointer.acts,tier:pointer.tier,finalSha256,
    expectedZones:zoneManifest?.zones?.map((entry:Json)=>entry.id),pointerZones:pointer.zones,
    pointerZonesReceiptSha256:pointer.zonesReceiptSha256,requirePointer:true,
  })
  for(const problem of problems)fail('receipts',problem)
  if(problems.length)return {zoneManifest,isMultiManifest}
  const compareMapSha256:Record<string,string>={}
  for(const entry of zones as Json[]) {
    try {
      const compareBytes=await readOwnedReceipt(zoneRoot,pointer,entry.compare)
      const checked=bindCompareMap(entry,compareBytes,receipt)
      for(const problem of checked.problems)fail('receipts',problem)
      if(checked.problems.length)continue
      if(!checked.sha256)throw Error('Missing compare map digest')
      for(const problem of missingMapNames(checked.map,entry.id,project))fail('receipts',problem)
      compareMapSha256[entry.id]=checked.sha256
    } catch(error) {fail('receipts','unreadable '+entry.compare+' ('+(error instanceof Error?error.message:String(error))+')')}
  }
  record.compareMapSha256=compareMapSha256
  return {zoneManifest,isMultiManifest}
}

/**
 * Verify one pointer's final archive: receipts, toolkit, sources, settings, clones, admission, schema, graph, static
 * counts, extensions, round trip & media, every check on the one buffer read here (or handed in), never re-read.
 * A failed check fails the record by stage; an unexpected error fails it too, so every id reports.
 */
export async function verifyFinalArchive(zoneRoot:string,snapshot:PointerSnapshot,context:Context,given:Given={}):Promise<{record:FinalVerification;replay:Json|null}> {
  const {pointer,id}=snapshot,view=profileOf(pointer.profile)
  const tw=view?.runtimeTarget?.runtime==='turbowarp'
  const record:FinalVerification={role:'final',id,status:'failed',problems:[],profile:pointer.profile,tier:pointer.tier,acts:pointer.acts,schema:view?(tw?'turbowarp':'scratch-official'):null,pointerSha256:snapshot.pointerSha256,finalSha256:null,byteLength:null,compiledSha256:null,compileReceiptSha256:null,settingsReceiptSha256:null,compactionReceiptSha256:null,sourceMapReceiptSha256:null,audioReceiptSha256:null,toolchain:pointer.toolchain??null,zonesReceiptSha256:null,compareMapSha256:null,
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
    if(pointer.toolchain!==undefined||context.liveToolchain!==undefined) {
      const validToolchain=typeof pointer.toolchain==='object'&&pointer.toolchain!==null&&!Array.isArray(pointer.toolchain)
      if(!validToolchain||sha(JSON.stringify({sourceFiles:pointer.sourceFiles,toolkit:pointer.toolkit,toolchain:pointer.toolchain}))!==pointer.buildRunId) {
        fail('pointer','buildRunId does not match pointer sourceFiles, toolkit and toolchain')
      }
    }
    pass('pointer')
    const changes=pointer.toolkit?Object.keys({...pointer.toolkit,...context.liveToolkit}).filter(key=>!isDeepStrictEqual(pointer.toolkit[key],context.liveToolkit[key])):['missing']
    if(changes.length)fail('toolkit','the toolkit changed since the build ('+changes.join(', ')+')')
    if(context.liveToolchain!==undefined) {
      const tcChanges=pointer.toolchain?Object.keys({...pointer.toolchain,...context.liveToolchain}).filter(key=>!isDeepStrictEqual(pointer.toolchain[key],context.liveToolchain![key])):['missing']
      if(tcChanges.length)fail('toolkit','the toolchain changed since the build ('+tcChanges.join(', ')+')')
    }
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

    // admission under this profile's own compile ceilings, one archive unzip shared by inspection & the round trip
    const admitted=given.admitted??await media.admitSb3ForEdit(bytes,limits)
    if(admitted.archive.metrics.sha256!==finalSha256)throw new Error('admission: the admitted archive is not the final bytes')
    record.admission={limits:admitted.limits,archiveLimits:limits.limits,archive:admitted.archive.metrics,projectCounts:admitted.projectCounts,completedStages:admitted.completedStages}
    pass('admission')
    try {record.clones=certifiedClones(pointer,basename(zoneRoot),admitted.project,snapshot.entry.standalone)}
    catch(error) {fail('clones',error instanceof Error?error.message:String(error))}
    pass('clones')
    const inspection=await evaluation.inspectSelectedProjectFromAdmittedSb3(bytes,admitted.archive,{turboWarpOnly:tw})
    if(inspection.input.sha256!==finalSha256)throw new Error('inspection: inspected other bytes')
    // an inspection stops at its first failed stage, so a later one stays not-run & fails the record
    for(const stage of ['admission','schema','graph','static'] as const) {
      if(inspection.stages[stage]==='passed')pass(stage)
      else fail(stage,inspection.issues.find((issue:Json)=>issue.code.includes(stage.toUpperCase()))?.message??'stage '+inspection.stages[stage])
    }
    if(inspection.stages.schema==='failed')for(const error of inspection.schema?.errors?.slice(1,5)??[])fail('schema',error)
    for(const problem of prototypeArchiveProblems(admitted.project))fail('schema',problem)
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
    const {zoneManifest,isMultiManifest}=await verifyCompareMapReceipts(zoneRoot,snapshot,finalSha256,admitted.project,record,fail)

    // media preservation: every referenced asset present, complete audio & exact project-and-media round trip
    record.media={metrics:admitted.media.metrics,missingReferencedAssetPaths:admitted.media.missingReferencedAssetPaths.slice(0,SAMPLE)}
    if(admitted.media.missingReferencedAssetPaths.length)fail('media',admitted.media.missingReferencedAssetPaths.length+' referenced assets are missing')
    const expectedZones:string[]=isMultiManifest&&Array.isArray(zoneManifest?.zones)
      ?zoneManifest.zones.map((entry:Json)=>entry.id)
      :[zoneManifest?.id??basename(zoneRoot)]
    let receipts:unknown[]=[]
    const audioSeen=new Set<string>()
    try {
      const audioBytes=await readOwnedReceipt(zoneRoot,pointer,'audio.json'),audio=JSON.parse(audioBytes.toString('utf8'))
      record.audioReceiptSha256=sha(audioBytes)
      receipts=isMultiManifest?expectedZones.map(id=>audio?.[id]):[audio]
      const audioProblems=audioReceiptMissingMusic(audio,{...(isMultiManifest?{expectedZones}:{zone:expectedZones[0]}),acts:pointer.acts})
      for(const problem of audioProblems){audioSeen.add(problem);fail('media',problem)}
    } catch(error) {fail('media','unreadable audio.json ('+(error instanceof Error?error.message:String(error))+')')}
    const requireFullCampaign=Boolean(isMultiManifest&&expectedZones.some(zoneId=>SK_ZONE_IDS.includes(zoneId)))
    for(const problem of archiveMissingRecordings(admitted.project,{expectedZones,acts:pointer.acts,requireFullCampaign,receipts})) {
      if(!audioSeen.has(problem))fail('media',problem)
    }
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
