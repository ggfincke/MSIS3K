// web/flow.test.ts
// test that a pick made during the load waits for its zone, starts once & can be taken back until then

import assert from 'node:assert/strict'
import test from 'node:test'
import {firstFlow, next, type Effect, type Flow, type FlowEvent} from './flow.ts'

// run events in order & collect what the session was asked to do
function play(events:FlowEvent[], from:Flow=firstFlow(1)) {
  const effects:Effect[] = []
  let flow = from
  for(const event of events) {
    const [state,effect] = next(flow,event)
    flow = state
    if(effect) effects.push(effect)
  }
  return {flow,effects}
}
const pickAct = (act:number,character:number):FlowEvent[]=>
  [{type:'select',index:1},{type:'select',index:act-1},{type:'select',index:character}]
const loaded = (...zones:number[]):FlowEvent=>({type:'load',load:'loaded',zones})
const started:FlowEvent = {type:'started',running:true}

test('a pick made during the load starts once, when the game & its own zone are in',()=>{
  const waiting = play([...pickAct(9,3),{type:'load',load:'loading',zones:[]},loaded(1),loaded(1,2)])
  assert.equal(waiting.flow.page,'loading')
  assert.deepEqual(waiting.effects,[])

  const {flow,effects} = play([loaded(1,2,5),loaded(1,2,5,6)],waiting.flow)
  assert.deepEqual(effects,['start'])
  assert.deepEqual(flow.pick,{act:9,character:3})
  assert.equal(play([{type:'back'}],flow).flow.page,'loading')
})

test('back takes a waiting pick away, & the end of the load leaves the page alone',()=>{
  const {flow,effects} = play([...pickAct(4,2),{type:'back'},{type:'move',to:'right'},loaded(1,2)])
  assert.deepEqual(effects,[])
  assert.equal(flow.page,'characters')
  assert.equal(flow.index,3)
  assert.equal(flow.pick,null)
})

test('a running game starts a ready zone at once, but shows the card for one that is not',()=>{
  const running = play([loaded(1),{type:'select',index:0},{type:'select',index:0},started]).flow
  const ready = play(pickAct(2,1),running)
  assert.deepEqual(ready.effects,['start'])
  assert.equal(ready.flow.page,'characters')

  const late = play(pickAct(7,1),running)
  assert.deepEqual(late.effects,[])
  assert.equal(late.flow.page,'loading')
  assert.deepEqual(play([loaded(1,4)],late.flow).effects,['start'])

  // the code screen draws over whichever zone the game is in
  const code = play([{type:'select',index:2}],{...running,zones:[4]})
  assert.deepEqual(code.effects,['start'])
})

test('a zone the game has moved on to can be retried but not left',()=>{
  const held = play([loaded(1),{type:'hold',act:7}]).flow
  assert.equal(play([{type:'back'}],held).flow.page,'loading')
  assert.deepEqual(play([{type:'select',index:0}],held).effects,[])
  const failed = play([{type:'load',load:'failed',zones:[1]},{type:'select',index:0}],held)
  assert.deepEqual(failed.effects,['retry'])
  assert.equal(failed.flow.page,'loading')
})

test('acts 13 and 14 wrap cleanly in act select and wait for zone 7 art',()=>{
  const acts = play([{type:'select',index:1}]).flow
  assert.equal(play([{type:'move',to:'up'}],acts).flow.index,12)
  assert.equal(play([{type:'move',to:'up'},{type:'move',to:'right'}],acts).flow.index,13)
  assert.equal(play([{type:'move',to:'up'},{type:'move',to:'down'}],acts).flow.index,0)

  const waiting = play([...pickAct(13,3),loaded(1,2,3,4,5,6)])
  assert.equal(waiting.flow.page,'loading')
  assert.deepEqual(waiting.effects,[])
  const ready = play([loaded(1,2,3,4,5,6,7)],waiting.flow)
  assert.deepEqual(ready.effects,['start'])
  assert.deepEqual(ready.flow.pick,{act:13,character:3})

  const held = play([loaded(1,6),{type:'hold',act:13}]).flow
  assert.equal(held.page,'loading')
  assert.equal(held.act,13)
})
