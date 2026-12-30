// tools/verify/plan.test.ts
// protect coverage expansion and reject corrupt or incomplete baseline receipts

import {test} from 'node:test'
import {coversScope, limitBudget, scratchScope} from './entry.ts'
import assert from 'node:assert/strict'
import {mkdtemp, mkdir, realpath, rm, writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {all, matrix, repairMatrix} from './plan.ts'
import {canReuseCase, caseProof} from './case-proof.ts'
import {batchDir, checkBaseline, digest} from './batch.ts'

test('campaign coverage includes held controls and preserves acceptance when soak expands', () => {
  const partial = matrix(['icecap','multi'],false)
  assert.deepEqual(partial.plan.filter(r=>r.control).map(r=>r.zone).sort(),
    all.filter(z=>!['icecap','multi'].includes(z)))
  assert.ok(partial.plan.filter(r=>r.control).every(r=>r.profiles.length===1 && r.profiles[0].id==='turbowarp'))
  const review = repairMatrix()
  assert.equal(review.comparisons,11)
  assert.ok(review.lanes[1].includes('multi/icecap/objects-bridge-sidekick'))
  const acceptance = matrix(all,false)
  const soak = matrix(all,true)
  for (const [lane,entries] of Object.entries(acceptance.lanes)) {
    const full = new Set(soak.lanes[lane])
    for (const item of entries) assert.ok(full.has(item),lane+' '+item)
  }
  for (const name of ['act1-through-launch-base-code','act1-knuckles-through-launch-base-code',
    'act2-direct-to-code','act2-tails-to-code']) {
    assert.ok(soak.lanes[1].includes('multi/icecap/'+name))
    assert.ok(soak.lanes[1].includes('icecap/'+name))
  }
  assert.ok(soak.lanes[1].includes('multi/cnz2-title-through-icecap-to-code'))
  assert.ok(acceptance.lanes[1].includes('icecap/objects-bridge-sidekick'))
  assert.deepEqual(matrix(['icecap'],false,['smoke']).lanes,{'1':['icecap/smoke']})
})

test('a batch must opt in to resume and baseline evidence must cover every requested profile',async t=>{
  const root = await realpath(await mkdtemp(join(tmpdir(),'verification-')))
  t.after(()=>rm(root,{recursive:true,force:true}))
  const dir = batchDir(root,'private',false)
  assert.throws(()=>batchDir(root,'private',false),/Existing batch/)
  assert.throws(()=>batchDir(root,'absent',true),/Unknown batch/)
  assert.equal(batchDir(root,'private',true),dir)
  assert.throws(()=>batchDir(root,'../oops',false),/Invalid/)
  const content = 'fixture', sha256 = digest(content)
  const item = {zone:'icecap',id:'turbowarp',file:'icecap-turbowarp-'+sha256.slice(0,12)+'.sb3',sha256,certification:{finalSha256:sha256}}
  const archive = join(dir,'archives',item.file)
  await mkdir(join(dir,'archives'))
  await writeFile(archive,content)
  await writeFile(join(dir,'working-inputs.json'),JSON.stringify({head:'abc',dirty:true,artifacts:[item]}))
  await writeFile(join(dir,'shas.txt'),sha256+'  '+item.file+'\n')
  assert.equal((await checkBaseline(dir,['icecap/turbowarp'])).dirty,true)
  await assert.rejects(checkBaseline(dir,['multi/turbowarp']),/Missing baseline/)
  await writeFile(archive,'changed')
  await assert.rejects(checkBaseline(dir,['icecap/turbowarp']),/Bad baseline/)
})

test('browser resume rejects changed files, stale inputs and incomplete case reports',async t=>{
  const dir = await realpath(await mkdtemp(join(tmpdir(),'case-proof-')))
  t.after(()=>rm(dir,{recursive:true,force:true}))
  const id = 'demo', attempt = 'ad1c0199-e258-4f93-9afc-a51cce03c774'
  const folder = join(dir,attempt,id)
  await mkdir(folder,{recursive:true})
  const result = {id,ok:true,instrumentationOk:true,checks:[{ok:true}]}
  const file = join(folder,'report.json')
  await writeFile(file,JSON.stringify({schemaVersion:1,ok:true,cases:[result]}))
  await writeFile(join(folder,'frame.png'),'fixture')
  const evidence = await caseProof(folder,'player',id)
  await writeFile(join(dir,id+'.json'),JSON.stringify({id,attempt,evidence,status:'passed',identity:'live'}))
  assert.equal(await canReuseCase(dir,'player',id,'live'),true)
  assert.equal(await canReuseCase(dir,'player',id,'other'),false)
  await writeFile(join(folder,'frame.png'),'different')
  assert.equal(await canReuseCase(dir,'player',id,'live'),false)
  result.instrumentationOk = false
  await writeFile(file,JSON.stringify({schemaVersion:1,ok:true,cases:[result]}))
  await assert.rejects(caseProof(folder,'player',id),/Incomplete/)
})

test('a campaign preflight cannot grant compact access or extend an inherited budget', () => {
  assert.ok(coversScope('multi', 'icecap'))
  assert.ok(!coversScope('multi', 'mushroom-hill'))
  assert.ok(coversScope('multi,mushroom-hill', 'mushroom-hill'))
  assert.ok(!coversScope('multi,mushroom-hill', 'flying-battery'))
  assert.ok(!coversScope('multi', 'compact'))
  assert.ok(!coversScope('icecap', 'multi'))
  assert.ok(!coversScope('icecap', 'launch-base'))
  assert.ok(coversScope('hydrocity,icecap', 'icecap'))
  assert.ok(!coversScope('hydrocity,icecap', 'multi'))
  assert.equal(scratchScope([]), 'compact')
  assert.equal(scratchScope(['--case', 'hydrocity', '--case=other,compact-stock-movement']), 'compact')
  assert.equal(scratchScope(['--case', 'hydrocity']), 'hydrocity')
  const deadline = process.env.MSIS3_DEADLINE_MS
  const prior = process.env.MSIS3_BUDGET_SECONDS
  try {
    process.env.MSIS3_BUDGET_SECONDS = '45'
    const parent = Date.now() + 30_000
    process.env.MSIS3_DEADLINE_MS = String(parent)
    limitBudget(1800)
    assert.equal(Number(process.env.MSIS3_DEADLINE_MS), parent)
    assert.equal(process.env.MSIS3_BUDGET_SECONDS, '45')
    limitBudget(20)
    assert.equal(process.env.MSIS3_BUDGET_SECONDS, '20')
    assert.ok(Number(process.env.MSIS3_DEADLINE_MS) <= Date.now() + 20_000)
  } finally {
    if (deadline === undefined) delete process.env.MSIS3_DEADLINE_MS
    else process.env.MSIS3_DEADLINE_MS = deadline
    if (prior === undefined) delete process.env.MSIS3_BUDGET_SECONDS
    else process.env.MSIS3_BUDGET_SECONDS = prior
  }
})
