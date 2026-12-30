// tools/gate/sk-routes.test.ts
// reject incomplete route inventories, injected campaign state and apparent transfers without a real exit

import assert from 'node:assert/strict'
import {test} from 'node:test'
import {campaigns, checkTape, diagnostics, rates, requiredRoutes, requireTransfers, selectRoutes} from './sk-routes.ts'
import {chordPairs, controlPaths, setupTape} from './sk-controls.ts'
import {requireSkCheckpoint, type SkEvidence, type SkTick} from '../replay/sk-replay.ts'
import {assertSkCatalog, SK_PLAYER, SK_STOCK} from '../verify/sk-inputs.ts'
import {completeSkChecks} from '../verify/case-proof.ts'
import {coversScope, scratchScope, skBuildScope, SK_PROTOTYPE, SK_RUNTIME} from '../verify/entry.ts'

test('lock-on acceptance cannot select empty, substituted, duplicated or diagnostic-only campaigns',()=>{
  assert.equal(campaigns.length,8)
  assert.deepEqual(rates,[60,50,75,144])
  assert.deepEqual(selectRoutes(),requiredRoutes)
  const rest = requiredRoutes.slice(1)
  for (const first of ['',campaigns[1],diagnostics[0],'multi/smoke','launch-base/act2-smoke','doomsday/wrap-retry'])
    assert.throws(()=>selectRoutes([first,...rest].join(',')))
  assert.throws(()=>selectRoutes(''))
  assert.throws(()=>selectRoutes(diagnostics.join(',')))
  assert.throws(()=>selectRoutes(undefined,campaigns[0]))
  assert.deepEqual(selectRoutes(undefined,diagnostics[0]),[diagnostics[0]])
  assertSkCatalog('player','sk',SK_PLAYER)
  assert.throws(()=>assertSkCatalog('player','sk',SK_PLAYER.slice(1)))
  assert.throws(()=>assertSkCatalog('scratch','sk',[...SK_STOCK,'compact-stock-movement']))
})

test('only user controls count toward an ending, even with a valid first-tick map preset',()=>{
  const start = {schemaVersion:1 as const,ticks:20,inputs:[{key:'z',from:12,to:17}]}
  assert.equal(checkTape(campaigns[0],start),20)
  assert.throws(()=>checkTape(campaigns[0],{...start,localStorage:{}}))
  for (const name of ['s3k_character','s3k_zone_index','s3k_emeralds','s3k_ddz_entry'])
    assert.throws(()=>checkTape(campaigns[0],{...start,inputs:[...start.inputs,{tick:1,set:{[name]:7}}]}))
})

test('selecting the destination or restoring an existing star post proves neither transfer nor recovery',()=>{
  const state = {mode:'play',s3k_zone_index:7,s3k_character:1,obj_checkpoint_number:2,
    checkpoint_x:7520,checkpoint_y:-400,s3k_act:1,s3k_dead:0,deaths:0,s3k_respawns:0,rings:0}
  const post = {number:2,x:7520,y:-400}, dead = {...state,s3k_dead:1,deaths:1}
  const ticks:SkTick[] = [
    {tick:1,before:{...state},after:state,post},
    {tick:2,before:state,after:dead},
    {tick:3,before:dead,after:{...state,deaths:1,s3k_respawns:1},spawn:{x:7520,y:-400}},
  ].map(row=>({...row,frame:row.tick,step:row.tick,slot:1,due:1,tapeTick:row.tick,sample:row.tick}))
  const evidence:SkEvidence = {version:1,route:{id:campaigns[0],zone:7,campaign:true},ticks,transfers:[],
    archiveSha256:'',tapeSha256:'',refresh:60,frames:[],samples:[],steps:3,checkpoints:[]}
  assert.throws(()=>requireSkCheckpoint(evidence,true))
  Object.assign(ticks[0].before,{obj_checkpoint_number:1,checkpoint_x:400,checkpoint_y:-1388})
  assert.equal(requireSkCheckpoint(evidence,true).respawn,3)
  ticks[2].spawn!.x++
  assert.throws(()=>requireSkCheckpoint(evidence,true))
  ticks.push({...ticks[2],before:{...state,s3k_act:2}})
  assert.throws(()=>requireTransfers(evidence,['7/1','7/2'],1))
})

test('prototype asset admission cannot cover full extraction or a finished stock campaign',()=>{
  assert.equal(SK_PROTOTYPE,'mushroom-hill,flying-battery,sky-sanctuary')
  assert.equal(scratchScope(['--campaign=sk','--prototype']),SK_PROTOTYPE)
  assert.equal(scratchScope(['--campaign','sk']),'scratch-sk')
  assert.throws(()=>scratchScope(['--campaign=sk','--campaign','default']))
  for (const flag of ['--compile-source','--extract']) {
    assert.equal(skBuildScope([flag,'--prototype']),SK_PROTOTYPE)
    assert.equal(skBuildScope([flag]),SK_RUNTIME)
  }
  assert.equal(skBuildScope(['--pack']),'scratch-sk')
  assert.ok(coversScope('scratch-sk',SK_RUNTIME))
  assert.ok(!coversScope(SK_PROTOTYPE,SK_RUNTIME))
  assert.ok(!coversScope(SK_RUNTIME,'scratch-sk'))
})

test('a partial receipt cannot stand in for a cleared stock route or decoded recordings',()=>{
  const checks = ['archive','peakReopened','everyMap','restrictions','seededHandoffs','limits','exits','transfers','cleanBrowser']
  assert.ok(completeSkChecks('sk-stock-routes',checks))
  for (const missing of checks)
    assert.ok(!completeSkChecks('sk-stock-routes',checks.filter(name=>name!==missing)))
  const audio = Array.from({length:12},(_,i)=>'stage-audio-'+(i+13))
  assert.ok(!completeSkChecks('sk-audio',[...audio,'recording-doomsday-act1']))
})

test('hfr chord edges must come from adjacent physical samples, never a second copy in the setup tape',()=>{
  const id = 'mushroom-hill/super-duo'
  assert.equal(controlPaths(campaigns,'inputs').length,0)
  assert.equal(controlPaths(diagnostics,'inputs').length,15)
  const jump = {key:'z',from:120,to:124}
  const keys = [{key:'z',from:132,to:138},{key:'x',from:133,to:138}]
  const tape = {schemaVersion:1 as const,ticks:260,inputs:keys}
  assert.deepEqual(setupTape(id,{...tape,inputs:[jump,...keys]}).inputs,[jump])
  assert.equal(chordPairs(id,tape).length,1)
  assert.throws(()=>chordPairs(id,{...tape,inputs:[keys[0],{...keys[1],from:135}]}))
  assert.throws(()=>chordPairs(id,{...tape,inputs:[...keys,{tick:1,set:{s3k_super_chord:1}}]}))
})
