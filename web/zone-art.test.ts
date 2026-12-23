// web/zone-art.test.ts
// test which zone's art comes in first, that a failed image never counts as ready & that play sets the pace

import assert from 'node:assert/strict'
import test, {after} from 'node:test'
import {setTimeout as wait} from 'node:timers/promises'
import {createZoneArt} from './zone-art.ts'

const page = globalThis as any
page.window = page
page.document = {timeline:{currentTime:0}}
// node won't exit while a message port is open
const channels:MessageChannel[] = []
page.MessageChannel = class extends MessageChannel {
  constructor() {super();channels.push(this)}
}
after(()=>channels.forEach(channel=>channel.port1.close()))

// zone 0 is shared. every image logs its zone when it is put in
function art(counts:number[], fill:(zone:number)=>void|Promise<void>=()=>{}) {
  const log:number[] = [], zones = createZoneArt(()=>{})
  const blanks = counts.map((count,zone)=>Array.from({length:count},()=>({fill() {
    const filling = fill(zone)
    if(filling) return filling.then(()=>{log.push(zone)})
    log.push(zone)
  }})))
  return {zones,log,begin:()=>zones.begin(blanks)}
}
async function until(done:()=>boolean) {
  for(let i=0;!done();i++) {
    assert.ok(i<400,'The art never got there')
    await wait(5)
  }
}

test('shared art goes first, then the wanted zone, then the ones after it',async()=>{
  const {zones,log,begin} = art([2,1,1,1])
  zones.want(2)
  assert.equal(zones.ready(2),false)
  await begin()
  await until(()=>zones.ready(1))
  assert.deepEqual(log,[0,0,2,3,1])
  assert.equal(zones.progress(),1)
})

test('a zone asked for part way through moves to the front',async()=>{
  let release = ()=>{}
  const held = new Promise<void>(resolve=>{release=resolve})
  const {zones,log,begin} = art([1,2,1,1],zone=>zone===1 ? held : undefined)
  await begin()
  zones.want(3)
  release()
  await until(()=>zones.ready(3))
  await until(()=>zones.ready(1))
  assert.deepEqual(log,[0,1,3,1,2])
})

test('an image that fails holds its zone back until a retry puts it in',async()=>{
  let broken = true
  const {zones,log,begin} = art([1,2],zone=>{if(zone===1&&broken) throw Error('No image')})
  await begin()
  await until(()=>!!zones.fault())
  assert.equal(zones.fault(),'No image')
  assert.equal(zones.ready(1),false)
  broken = false
  zones.retry()
  await until(()=>zones.ready(1))
  assert.equal(zones.fault(),'')
  assert.deepEqual(log,[0,1,1])

  const shared = art([1,1],()=>{throw Error('No image')})
  await assert.rejects(shared.begin(),/No image/)
})

test('during play art only comes in after a frame, & a wait brings the rest at once',async()=>{
  // each image takes longer than a frame has to spare
  const slow = ()=>{const end=performance.now()+5;while(performance.now()<end);}
  const {zones,log,begin} = art([1,30],zone=>{if(zone) slow()})
  zones.frame(0)
  const started = begin()
  zones.pace.frame(0)
  await started
  await wait(50)
  const before = log.length
  page.document.timeline.currentTime += 16
  zones.frame(12)
  await wait(50)
  assert.ok(log.length>before&&log.length<=before+2,'One frame brought in '+(log.length-before)+' images')
  zones.pace.hurry()
  await until(()=>zones.ready(1))
})
