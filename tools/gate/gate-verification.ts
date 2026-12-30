// tools/gate/gate-verification.ts
// bind the gate's tallies & structural verdicts to the exact archive bytes it selected, observed & froze

import {copyFile,readFile} from 'node:fs/promises'
import {createHash} from 'node:crypto'
import {isDeepStrictEqual} from 'node:util'

type Json=Record<string,any>
const sha=(bytes:Uint8Array)=>createHash('sha256').update(bytes).digest('hex')
const cut=(value:unknown)=>String(value).slice(0,12)

// an archive the gate selected: the path it read, the digest of those bytes & (from a build pointer) its build run
export type Selected={id:string;path:string;sha256:string;runId?:string}
export type Count={passed:number;failed:number;skipped:number}
export type OutcomeStatus='passed'|'failed'|'skipped'
// one archive's gated comparisons, its smoke tapes' apart from every other tape's
export type Outcome={smoke:Count;gameplay:Count}

// a zone's smoke tape & its per-act variants (launch base's act1-smoke & act2-smoke) count as smoke
export const isSmokeTape=(tape:string)=>/^(act\d+-)?smoke$/.test(tape)
export const emptyOutcome=():Outcome=>({smoke:{passed:0,failed:0,skipped:0},gameplay:{passed:0,failed:0,skipped:0}})

// counts one gated comparison of the archive under test, keyed by the path the gate selected it at
export function countOutcome(outcomes:Map<string,Outcome>,archive:{path:string},tape:string,result:boolean|OutcomeStatus) {
  const entry=outcomes.get(archive.path)??emptyOutcome()
  const bucket:OutcomeStatus=typeof result==='boolean'?(result?'failed':'passed'):result
  entry[isSmokeTape(tape)?'smoke':'gameplay'][bucket]++
  outcomes.set(archive.path,entry)
}

// why an observe summary is not of the selected archives' bytes, or null: one run per digest, in order, each hashing to it
export function observedDigestProblem(summary:Json|undefined,digests:string[]) {
  const runs=summary?.runs
  if(!Array.isArray(runs)||runs.length!==digests.length)return 'the observer ran '+(Array.isArray(runs)?runs.length:'no')+' archives, not '+digests.length
  const at=digests.findIndex((digest,i)=>runs[i]?.sha256!==digest)
  return at<0?null:'the observer read '+cut(runs[at]?.sha256)+' as '+'ab'[at]+', not the selected '+cut(digests[at])
}

const TOOLKIT_CHANGE='certified under another toolkit'
const TOOLCHAIN_CHANGE='certified under another toolchain'

// the toolkit record keys a certification's toolkit differs in from the live one; no record at all is one change
export function toolkitChanges(recorded:Json|undefined,live:Json) {
  if(!recorded)return ['missing']
  return [...new Set([...Object.keys(recorded),...Object.keys(live)])].filter(key=>!isDeepStrictEqual(recorded[key],live[key]))
}

// the rules the structural check runs (tools/certify/certification-profile.mjs), passed in so this module loads w/o the toolkit
export type CertificationRules={
  certificationPolicyHash:()=>Promise<string>
  // throws unless the latest receipt's run root is the zone's own & its retained receipt.json equals bytes
  checkCertificationReceipt:(zoneRoot:string,latest:Json,bytes:Buffer)=>Promise<unknown>
  profileReplaysMatch:(zoneRoot:string,names:string[],latest:Json,policySha256:string,opts?:Json)=>Promise<boolean>
}
// a zone's latest certification as read (its parsed json & raw bytes), its pointer file names & the toolkit live now
export type CertificationInputs={
  zoneRoot:string
  names:string[]
  latest:Json
  bytes:Buffer
  liveToolkit:Json
  liveToolchain?:Json
  liveAssetManifest?:Json
  released?:boolean
}

/**
 * Why a structurally certified latest receipt no longer covers the zone's build, or null when it does.
 *
 * It needs the same policy, an owned retained receipt equal to the latest one, the toolkit & optional toolchain/manifest
 * live now & unchanged replay inputs, so a toolkit/toolchain change reads apart from a source change. Throws on escape.
 */
export async function certificationProblem({zoneRoot,names,latest,bytes,liveToolkit,liveToolchain,liveAssetManifest,released}:CertificationInputs,rules:CertificationRules) {
  const policy=await rules.certificationPolicyHash()
  if(latest.policySha256!==policy)return 'certification policy has changed'
  // * the receipt's owner is checked before anything reads under its run root
  await rules.checkCertificationReceipt(zoneRoot,latest,bytes)
  const changes=toolkitChanges(latest.toolkitIdentity,liveToolkit)
  if(changes.length)return TOOLKIT_CHANGE+' ('+changes.join(', ')+')'
  if(liveToolchain!==undefined) {
    const tcChanges=toolkitChanges(latest.toolchain,liveToolchain)
    if(tcChanges.length)return TOOLCHAIN_CHANGE+' ('+tcChanges.join(', ')+')'
  }
  if(released&&(!latest.assetManifest||latest.assetManifest.mode!=='pinned'||latest.assetManifest.released!==true)) {
    return 'certification is not bound to a pinned private asset release'
  }
  if(liveAssetManifest!==undefined&&!isDeepStrictEqual(latest.assetManifest,liveAssetManifest)) {
    return 'certified under another private asset manifest'
  }
  const replayOpts=liveToolchain!==undefined||liveAssetManifest!==undefined||released
    ?{...(liveToolchain!==undefined?{toolchain:liveToolchain}:{}),...(liveAssetManifest!==undefined?{assetManifest:liveAssetManifest}:{}),...(released?{released:true}:{})}
    :undefined
  const matched=replayOpts
    ?await rules.profileReplaysMatch(zoneRoot,names,latest,policy,replayOpts)
    :await rules.profileReplaysMatch(zoneRoot,names,latest,policy)
  if(!matched)return 'stale certification inputs'
  return null
}

// why a late re-read of a build pointer no longer names the archive the gate selected (path, bytes & build run), or null
export function selectionProblem(selected:Selected,reread:Selected|{error:Error}) {
  if('error' in reread)return 'the build pointer no longer reads back ('+reread.error.message+')'
  if(reread.path===selected.path&&reread.sha256===selected.sha256&&reread.runId===selected.runId)return null
  return 'the build pointer moved to '+cut(reread.sha256)+' run '+cut(reread.runId)+' after the gate selected '+cut(selected.sha256)+' run '+cut(selected.runId)
}

// whether the end-of-run structural verdict fails the gate: a latest selection under --final or lane 8
export const structuralRequired=(latest:boolean,final:boolean,lanes:number[])=>latest&&(final||lanes.includes(8))

const INPUT_CHANGE="the checkout's build inputs changed after the gate selected run "

// why one latest pick no longer stands after the last tape: its pointer moved, or (fresh false) the checkout's build
// inputs no longer hash to its build run
export function lateProblem(selected:Selected,reread:Selected|{error:Error},fresh:boolean) {
  return selectionProblem(selected,reread)??(fresh?null:INPUT_CHANGE+cut(selected.runId))
}

// a moved pointer always takes precedence. the toolkit & toolchain also contribute to the run id,
// so report a known toolkit or toolchain mismatch ahead of a generic freshness failure
export function structuralVerdict(late:string|null|undefined,structural:Json|undefined,required:boolean) {
  const toolChanged=late?.startsWith(INPUT_CHANGE)&&(structural?.problem?.startsWith(TOOLKIT_CHANGE)||structural?.problem?.startsWith(TOOLCHAIN_CHANGE))
  const entry=late&&!toolChanged?{problem:late}:structural??{problem:'not checked (an archive folder)'}
  return {structural:entry,failed:required&&Boolean(entry.problem)}
}

// copies a selected archive & confirms the copy hashes to its selected digest, so a freeze never records other bytes
export async function copyVerified(path:string,destination:string,sha256:string) {
  await copyFile(path,destination)
  const copied=sha(await readFile(destination))
  if(copied!==sha256)throw new Error('Frozen copy '+destination+' hashes to '+cut(copied)+', not the selected '+cut(sha256))
}

export type GateTask=()=>unknown
export type GateTaskDescriptor={priority?:number;weight?:number;steps:GateTask|ReadonlyArray<GateTask>}
export type GateTaskItem=GateTask|ReadonlyArray<GateTask>|GateTaskDescriptor

// runs one group's steps in order; a thrown error never stops the remaining steps & rethrows after all finish
export async function runSequential(steps:ReadonlyArray<GateTask>) {
  let failed=false
  let firstError:unknown
  for(const step of steps) {
    try { await step() } catch(error) { if(!failed) { failed=true; firstError=error } }
  }
  if(failed)throw firstError
}

function normalizeTaskItem(item:GateTaskItem,order:number) {
  if(typeof item==='function')return [{priority:0,weight:1,order,run:item}]
  if(!('steps' in item))return item.length?[{priority:0,weight:item.length,order,run:item.length===1?item[0]:()=>runSequential(item)}]:[]
  const {priority=0,steps}=item
  if(typeof steps==='function')return [{priority,weight:item.weight??1,order,run:steps}]
  return steps.length?[{priority,weight:item.weight??steps.length,order,run:steps.length===1?steps[0]:()=>runSequential(steps)}]:[]
}

// runs queued tasks up to jobs at a time; honors priority ascending first (so fast L1/L2 fail before L3), then heavier
// multi-step groups ahead of shorter ones when jobs > 1, and a thrown error never drops remaining work
export async function runTaskPool(items:ReadonlyArray<GateTaskItem>,jobs:number) {
  if(!Number.isInteger(jobs)||jobs<1)throw new Error('jobs must be a positive integer')
  const entries=items.flatMap((item,order)=>normalizeTaskItem(item,order))
  const hasPriority=entries.some(entry=>entry.priority!==0)
  const queue=(jobs>1||hasPriority)
    ?[...entries].sort((left,right)=>(left.priority-right.priority)||(jobs>1?right.weight-left.weight:0)||(left.order-right.order))
    :entries
  let next=0
  let failed=false
  let firstError:unknown
  await Promise.all(Array.from({length:Math.min(jobs,queue.length)},async()=>{
    while(next<queue.length) {
      const {run}=queue[next++]
      try { await run() } catch(error) { if(!failed) { failed=true; firstError=error } }
    }
  }))
  if(failed)throw firstError
}
