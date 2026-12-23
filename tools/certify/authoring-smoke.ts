// tools/certify/authoring-smoke.ts
// bind the toolkit's implicit smoke scenario to its retained result and the precise final archive

import {readFile,realpath} from 'node:fs/promises'
import {isAbsolute,relative,resolve,sep} from 'node:path'
import {createHash} from 'node:crypto'

type Evaluation = {
  candidateSha256:string
  disposition:string
  result:{path:string;sha256:string;byteLength:number}
}
type Lane = {
  scenarioId:string
  lane:string
  accepted:boolean
  issues:string[]
  traceSha256:string
}

const inside=(parent:string,path:string)=>{
  const local=relative(parent,path)
  return local!=='' && local!=='..' && !local.startsWith('..'+sep) && !isAbsolute(local)
}

// the evaluation a retained result holds: a small one bare, a larger one in the toolkit's versioned component envelope
// (packages/eval/src/authoring/bounded-evidence.ts), whose lanes keep their trace hashes; any other shape throws
function evaluationOf(document:any) {
  const wrapped=document?.kind==='authoring-evaluation-components-v1'
  if(wrapped && (document.schemaVersion!==1 || Object.keys(document).sort().join(',')!=='content,kind,schemaVersion'))
    throw new Error('Retained smoke evaluation has an invalid evidence envelope')
  const result=wrapped?document.content:document
  if(result?.kind!=='authoring-candidate-evaluation-v3' || result.schemaVersion!==3 || !Array.isArray(result.lanes))
    throw new Error('Retained smoke evaluation is not a v3 authoring evaluation')
  return result
}

export async function authoringSmokeOf(runRoot:string, evaluation:Evaluation, finalSha256:string) {
  const ref=evaluation.result
  // lexically inside the run before any file access, then still inside once both sides resolve their symlinks
  if(typeof ref?.path!=='string' || !inside(resolve(runRoot),resolve(ref.path)))throw new Error('Smoke evidence outside certification run')
  const path=await realpath(ref.path)
  if(!inside(await realpath(runRoot),path))throw new Error('Smoke evidence outside certification run')
  const bytes=await readFile(path)
  if(bytes.length!==ref.byteLength || createHash('sha256').update(bytes).digest('hex')!==ref.sha256)
    throw new Error('Retained smoke evaluation changed')
  const result=evaluationOf(JSON.parse(bytes.toString('utf8')))
  if(result.candidateSha256!==finalSha256 || evaluation.candidateSha256!==finalSha256 || result.disposition!==evaluation.disposition)
    throw new Error('Smoke evaluation does not identify this final archive and verdict')
  const lanes=result.lanes.filter((row:Lane)=>row.scenarioId==='default-smoke')
    .map(({lane,accepted,issues,traceSha256}:Lane)=>({lane,accepted,issues,traceSha256}))
  const passed=lanes.some((row:Lane)=>row.lane==='turboWarpBrowser') &&
    lanes.every((row:Lane)=>row.accepted===true && row.issues.length===0 && /^[a-f0-9]{64}$/.test(row.traceSha256))
  return {status:passed?'passed':lanes.length?'failed':'not-run',finalSha256,resultSha256:ref.sha256,lanes}
}
