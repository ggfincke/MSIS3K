// tools/certify/certification-integration.test.ts
// opt-in checks of verification, reuse, containment, smoke shapes, toolkit drift & release refusals on copies of real zones

import assert from 'node:assert/strict'
import {execFile} from 'node:child_process'
import {existsSync} from 'node:fs'
import {cp,lstat,mkdir,mkdtemp,readFile,realpath,rename,rm,symlink,writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {basename,join,relative,resolve} from 'node:path'
import test from 'node:test'
import {authoringSmokeOf} from './authoring-smoke.ts'
import {ownedPath,pointerName,readPointer,receiptRoot,sourceRoot} from '../core/archives.mjs'
import {certificationPolicyHash,checkCertificationReceipt,profileReplaysMatch,readGeneratedManifest,readOwnedReceipt} from './certification-profile.mjs'
import {certificationProblem,lateProblem,structuralRequired,structuralVerdict} from '../gate/gate-verification.ts'
import {root,sha,toolkitIdentity} from '../core/toolkit.mjs'
import {verifyFinalArchive} from './verify-final.ts'
import type {PointerSnapshot} from './verify-final.ts'

type Json=Record<string,any>
// a disposable copy of one real zone: its folder, the re-rooted latest certification & the bytes written for it
type Zone={tmp:string;zone:string;latest:Json;bytes:Buffer}

// each env var names a real zone folder; nothing is read from them unless set
const HYDROCITY=process.env.MSIS3_REAL_HYDROCITY,ICECAP=process.env.MSIS3_REAL_ICECAP,BARE=process.env.MSIS3_REAL_BARE_SMOKE
const LATEST='latest-certification.json',SITE='scratch-act1',STANDALONE='scratch-act12-standalone'

// a real file's text w/ every occurrence of the real zone folder moved to the copy's; a file naming no path throws
function rebase(bytes:Buffer,real:string,zone:string) {
  const text=bytes.toString('utf8')
  assert.ok(text.includes(real),'expected '+real+' in the real evidence')
  return text.replaceAll(real,zone)
}

/**
 * Copy the named ids' pointers, final archives, receipt folders & generated sources out of a real zone, re-rooted at
 * tmp/zones/<name>, w/ its latest certification re-rooted too. Re-rooting changes each pointer file, so the copy's
 * certification records the copied pointer hashes; compile receipts & every other hashed receipt stay byte identical.
 */
async function copyZone(tmp:string,realPath:string,ids:string[]):Promise<Zone> {
  const real=await realpath(realPath),zone=join(tmp,'zones',basename(real))
  assert.ok(['icecap','hydrocity'].includes(basename(real)))
  const original=await readFile(await ownedPath(real,join(real,'evidence'),join(real,'evidence',LATEST)))
  const source=JSON.parse(original.toString('utf8'))
  await checkCertificationReceipt(real,source,original)
  const run=await ownedPath(real,join(real,'evidence'),source.runRoot)
  const latest=JSON.parse(rebase(original,real,zone))
  latest.runRoot=join(zone,relative(real,run))
  const copyTree=async(path:string)=>{
    const folder=await ownedPath(real,real,path)
    await cp(folder,join(zone,relative(real,folder)),{recursive:true,filter:async entry=>{
      assert.ok(!(await lstat(entry)).isSymbolicLink(),'link in source evidence: '+entry)
      return true
    }})
  }
  for(const id of ids) {
    const {pointer,path}=await readPointer(real,id),sha12=pointer.sha256.slice(0,12)
    await copyTree(receiptRoot(real,sha12))
    await copyTree(sourceRoot(real,id))
    await cp(path,join(zone,relative(real,path)))
    const text=rebase(await readFile(join(real,'evidence',pointerName(id))),real,zone)
    await writeFile(join(zone,'evidence',pointerName(id)),text)
    latest.profileVerification[id].pointerSha256=sha(text)
  }
  await mkdir(latest.runRoot,{recursive:true})
  // only the retained smoke result is copied out of a continuation run, never its whole workspace evidence
  if(source.evaluation?.result) {
    const result=await ownedPath(real,run,source.evaluation.result.path)
    const target=join(latest.runRoot,relative(run,result))
    latest.evaluation.result.path=target
    await cp(result,target)
  }
  return {tmp,zone,latest,bytes:await writeCertification(zone,latest)}
}

// the bytes a certification is written with, both as the zone's latest & as its run's retained receipt (+ an optional tail)
async function writeCertification(zone:string,latest:Json,tail='') {
  const bytes=Buffer.from(JSON.stringify(latest))
  await writeFile(join(zone,'evidence',LATEST),bytes)
  await writeFile(join(latest.runRoot,'receipt.json'),Buffer.concat([bytes,Buffer.from(tail)]))
  return bytes
}

// a real zone's latest certification & its pointers hash the same before & after the copies are mutated
async function originals(realPath:string,ids:string[]) {
  const real=resolve(realPath),files=[LATEST,...ids.map(pointerName)].map(name=>join(real,'evidence',name))
  return Promise.all(files.map(async file=>file+' '+sha(await readFile(file))))
}

// a disposable root under TMPDIR, removed once the test ends however it ends
async function disposable(t:{after:(done:()=>Promise<void>)=>void}) {
  const tmp=await realpath(await mkdtemp(join(tmpdir(),'msis3-integration-')))
  t.after(()=>rm(tmp,{recursive:true,force:true}))
  return tmp
}

async function snapshotOf(zone:string,id:string):Promise<PointerSnapshot> {
  const path=join(zone,'evidence',pointerName(id)),bytes=await readFile(path),pointer=JSON.parse(bytes.toString('utf8'))
  return {id,name:pointerName(id),path,pointerSha256:sha(bytes),pointer,entry:{profile:pointer.profile,acts:pointer.acts}}
}

const verifyCopy=async(zone:string,id:string)=>{
  const snapshot=await snapshotOf(zone,id)
  return (await verifyFinalArchive(zone,snapshot,{buildRunId:snapshot.pointer.buildRunId,liveToolkit:snapshot.pointer.toolkit,hashes:new Map()})).record
}

// F02: an edited, then a removed, secondary manifest fails a full verification at receipts (& reuse, when given, throws);
// the original bytes are then restored
// ! a copy's compile.json still names the real zone, so its receipts stage fails anyway: only the message carries this
async function manifestRefused(zone:string,id:string,reuse?:()=>Promise<boolean>) {
  const path=join(sourceRoot(zone,id),'scratch-workspace.json'),original=await readFile(path)
  const refused=async(reason:RegExp)=>{
    if(reuse)await assert.rejects(reuse(),reason)
    const record=await verifyCopy(zone,id)
    assert.ok(record.problems.some(problem=>problem.startsWith('receipts: ')&&reason.test(problem)),record.problems.join('\n'))
  }
  await writeFile(path,JSON.stringify({...JSON.parse(original.toString('utf8')),scenarios:[{id:'added'}]}))
  await refused(new RegExp('The '+id+' generated manifest changed after compilation'))
  await rm(path)
  await refused(new RegExp('The '+id+' generated manifest .* is missing'))
  await writeFile(path,original)
}

// F17: lexical escapes are refused before any read & links to identical bytes outside their owner after realpath
async function containment({tmp,zone,latest}:Zone) {
  const run=latest.runRoot,evaluation=latest.evaluation,finalSha256=latest.authoringSmoke.finalSha256
  const bound=(path:string)=>authoringSmokeOf(run,{...evaluation,result:{...evaluation.result,path}},finalSha256)
  // the lexical target does not exist, so only the lexical check can name it outside the run
  await assert.rejects(bound(join(run,'..','absent.json')),/^Error: Smoke evidence outside certification run$/)
  const outside=join(tmp,'outside-result.json'),linked=join(run,'linked-result.json')
  await cp(evaluation.result.path,outside)
  await symlink(outside,linked)
  await assert.rejects(bound(linked),/^Error: Smoke evidence outside certification run$/)
  await rm(linked)
  const {path}=await readPointer(zone,'turbowarp'),away=join(tmp,'outside.sb3')
  await rename(path,away)
  await symlink(away,path)
  await assert.rejects(readPointer(zone,'turbowarp'),/is not the zone's own: .* resolves outside its canonical location/)
  await rm(path)
  await rename(away,path)
  const escaped={...latest,runRoot:join(zone,'..','run')}
  await assert.rejects(checkCertificationReceipt(zone,escaped,Buffer.from(JSON.stringify(escaped))),/run folder is not the zone's own: .* sits outside/)
  const outsideRun=join(tmp,'outside-run'),linkedRun=join(zone,'evidence','linked-run'),relinked={...latest,runRoot:linkedRun}
  await mkdir(outsideRun)
  await writeFile(join(outsideRun,'receipt.json'),JSON.stringify(relinked))
  await symlink(outsideRun,linkedRun)
  await assert.rejects(checkCertificationReceipt(zone,relinked,Buffer.from(JSON.stringify(relinked))),/run folder is not the zone's own: .* resolves outside its canonical location/)
  await rm(linkedRun)
}

// F27: the real wrapped result binds as recorded & its own content, retained bare, binds to the same lanes
async function smokeShapes({latest}:Zone) {
  const run=latest.runRoot,evaluation=latest.evaluation,finalSha256=latest.profileVerification.turbowarp.finalSha256
  const wrapped=await authoringSmokeOf(run,evaluation,finalSha256)
  assert.equal(wrapped.status,'passed')
  assert.deepEqual(wrapped,latest.authoringSmoke)
  const document=JSON.parse(await readFile(evaluation.result.path,'utf8'))
  assert.equal(document.kind,'authoring-evaluation-components-v1')
  const bare=JSON.stringify(document.content),path=join(run,'bare-result.json')
  await writeFile(path,bare)
  const unwrapped=await authoringSmokeOf(run,{...evaluation,result:{...evaluation.result,path,sha256:sha(bare),byteLength:Buffer.byteLength(bare)}},finalSha256)
  assert.deepEqual(unwrapped,{...wrapped,resultSha256:sha(bare)})
  await rm(path)
  if(!BARE)return
  // * a real toolkit result retained bare: it binds to its own candidate, its verdict comes from its own lanes
  const text=await readFile(BARE),own=JSON.parse(text.toString('utf8')),copy=join(run,'toolkit-bare-result.json')
  assert.equal(own.kind,'authoring-candidate-evaluation-v3')
  await writeFile(copy,text)
  const smoke=await authoringSmokeOf(run,{candidateSha256:own.candidateSha256,disposition:own.disposition,result:{path:copy,sha256:sha(text),byteLength:text.length}},own.candidateSha256)
  assert.equal(smoke.lanes.length,own.lanes.filter((lane:Json)=>lane.scenarioId==='default-smoke').length)
  assert.ok(smoke.lanes.length>0)
  await rm(copy)
}

// F30: the live toolkit leaves only the replay verdict; a toolkit changed after selection is named apart from (& ahead
// of) the generic input change the gate's late check reports; the recorded policy stands in, the freshness subtest checks it
async function toolkitDrift({zone,latest,bytes}:Zone,fresh:boolean) {
  const rules={certificationPolicyHash:async()=>latest.policySha256,checkCertificationReceipt,profileReplaysMatch}
  const live=await toolkitIdentity(),names=latest.postCompileReplayed
  const {path,pointer}=await readPointer(zone,'turbowarp'),selected={id:'turbowarp',path,sha256:pointer.sha256,runId:pointer.buildRunId}
  assert.equal(await certificationProblem({zoneRoot:zone,names,latest,bytes,liveToolkit:live},rules),fresh?null:'stale certification inputs')
  const changed={...live,head:'0'.repeat(40)}
  const problem=await certificationProblem({zoneRoot:zone,names,latest,bytes,liveToolkit:changed},rules)
  assert.equal(problem,'certified under another toolkit (head)')
  const late=lateProblem(selected,selected,false)
  assert.match(late!,/build inputs changed after the gate selected run/)
  assert.deepEqual(structuralVerdict(late,{problem},structuralRequired(true,true,[])),{structural:{problem},failed:true})
}

test('real icecap continuation evidence verifies, reuses & refuses changed copies',{skip:ICECAP?false:'set MSIS3_REAL_ICECAP to a certified icecap zone folder'},async t=>{
  const ids=['turbowarp','turbowarp-hfr'],before=await originals(ICECAP!,ids),copy=await copyZone(await disposable(t),ICECAP!,ids)
  const {zone,latest}=copy,reuse=()=>profileReplaysMatch(zone,latest.postCompileReplayed,latest,latest.policySha256,{continuation:true})
  // * stale evidence fails this subtest & F02's reuse leg (stale sources return false before the manifest is read);
  // the others compare restores against this baseline instead
  const fresh=await reuse()
  await t.test('the certification was made under this checkout\'s policy & build inputs & covers the copy',async()=>{
    assert.equal(latest.continuation,'verified')
    assert.equal(await certificationPolicyHash(),latest.policySha256)
    assert.equal(fresh,true)
  })
  await t.test('F02 a changed or missing secondary manifest fails verification & throws out of reuse',async()=>{
    await manifestRefused(zone,'turbowarp-hfr',reuse)
    assert.equal(await reuse(),fresh)
  })
  await t.test('F17 lexical & symlinked escapes are refused for smoke evidence, archives & run folders',async()=>{
    await containment(copy)
    assert.equal(await reuse(),fresh)
  })
  await t.test('F27 the retained smoke result binds wrapped & bare to the recorded verdict',()=>smokeShapes(copy))
  await t.test('F30 a toolkit changed after selection reads apart from a source change',()=>toolkitDrift(copy,fresh))
  await t.test('the real evidence is unchanged',async()=>assert.deepEqual(await originals(ICECAP!,ids),before))
})

// the public source & hydrocity's private inputs, by the lists the asset check reads: a release checks them all & hashes
// the build's inputs before it reads the certification
// * copies, never links: the asset check refuses a link & a linked script would release the real checkout
async function copyCheckout(tmp:string) {
  const {manifest}=JSON.parse(await readFile(join(root,'assets.lock.json'),'utf8'))
  const lists=['source-allowlist','dependencies',...['shared','characters','audio','zones-hydrocity'].map(key=>'paths/'+key)]
  const names=await Promise.all(lists.map(async name=>(await readFile(join(root,'tools/assets',name+'.txt'),'utf8')).trim().split('\n')))
  await Promise.all([...names.flat(),'cache/assets/'+manifest+'.json'].map(path=>cp(join(root,path),join(tmp,path))))
}

// run the checkout's release script from a disposable root holding the hydrocity copy, into a fresh output folder
async function release({tmp}:Zone,label:string) {
  const out=join(tmp,'release-'+label)
  return new Promise<{code:number;stderr:string;out:string}>(done=>execFile(process.execPath,[join(tmp,'tools','release','release-hydrocity.ts'),'--out',out],
    {cwd:tmp,maxBuffer:2**26},(error,_stdout,stderr)=>done({code:error?Number(error.code??1):0,stderr,out})))
}

// five certifications the release must refuse before writing anything, each w/ the reason it must give
const REFUSALS:[string,(latest:Json)=>string,RegExp][]=[
  ['missing-profile',latest=>{delete latest.profileVerification[STANDALONE];return ''},/holds no verified record of these scratch-act12-standalone bytes and pointer/],
  ['other-archive',latest=>{latest.profileVerification[STANDALONE].finalSha256=latest.profileVerification[SITE].finalSha256;return ''},/holds no verified record of these scratch-act12-standalone bytes and pointer/],
  ['other-pointer',latest=>{latest.profileVerification[STANDALONE].pointerSha256=latest.profileVerification[SITE].pointerSha256;return ''},/holds no verified record of these scratch-act12-standalone bytes and pointer/],
  ['other-run',latest=>{latest.buildRunId='0'.repeat(64);return ''},/is not the latest certified run/],
  ['changed-receipt',()=>'\n',/certification receipt has changed/],
]

async function releaseRefusals(copy:Zone) {
  for(const [label,change,reason] of REFUSALS) {
    const latest=structuredClone(copy.latest),tail=change(latest)
    await writeCertification(copy.zone,latest,tail)
    const {code,stderr,out}=await release(copy,label),errors=stderr.split('\n').filter(line=>line.startsWith('Error:'))
    assert.notEqual(code,0,label)
    assert.equal(errors.length,1,label+'\n'+stderr.slice(0,2000))
    assert.match(errors[0],reason,label)
    assert.equal(existsSync(out),false,label)
  }
}

// the unchanged certification releases exactly the certified standalone bytes, pointer & retained receipt
async function releasePositive(copy:Zone) {
  await writeCertification(copy.zone,copy.latest)
  const {code,stderr,out}=await release(copy,'positive')
  assert.equal(code,0,stderr.slice(0,2000))
  const receipt=JSON.parse(await readFile(join(out,'release.json'),'utf8')),record=copy.latest.profileVerification[STANDALONE]
  assert.equal(receipt.source.sha256,record.finalSha256)
  assert.equal(receipt.source.pointerSha256,record.pointerSha256)
  assert.equal(receipt.source.certification,join(copy.latest.runRoot,'receipt.json'))
}

test('real hydrocity secondary manifests & the release refuse changed evidence',{skip:HYDROCITY?false:'set MSIS3_REAL_HYDROCITY to a certified hydrocity zone folder'},async t=>{
  // the release script reads zones/hydrocity under its root, so the copy must keep that name
  assert.equal(basename(resolve(HYDROCITY!)),'hydrocity')
  const ids=[SITE,STANDALONE],before=await originals(HYDROCITY!,ids),copy=await copyZone(await disposable(t),HYDROCITY!,ids)
  await copyCheckout(copy.tmp)
  await t.test('F02 every copied secondary manifest is the one its compile hashed',async()=>{
    for(const id of ids) {
      const {pointer}=await readPointer(copy.zone,id),plan=JSON.parse((await readOwnedReceipt(copy.zone,pointer,'compile.json')).toString('utf8')).plan
      await readGeneratedManifest(copy.zone,id,pointer,plan)
    }
  })
  await t.test('F02 a changed or missing site manifest fails verification at receipts',()=>manifestRefused(copy.zone,SITE))
  await t.test('F05 the release refuses all five changed certifications before any output',()=>releaseRefusals(copy))
  await t.test('F05 the unchanged certification releases the certified bytes',()=>releasePositive(copy))
  await t.test('the real evidence is unchanged',async()=>assert.deepEqual(await originals(HYDROCITY!,ids),before))
})
