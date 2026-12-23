// web/archive-reader.test.ts
// test that a game archive's files come back whole & that a damaged archive is refused w/ the file named

import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {join} from 'node:path'
import test from 'node:test'
import {crc32, deflateRawSync} from 'node:zlib'
import {toolkit} from '../tools/core/toolkit.mjs'
import type {openArchive as Open, Inflate} from './archive-reader.ts'

interface Packed {name:string, data:Buffer, stored?:boolean}

// the player's own inflate comes from a package only the bundler finds, so test the pair the way it ships
const {build} = createRequire(join(toolkit,'package.json'))('esbuild')
const built = await build({
  stdin:{contents:"export {openArchive} from './archive-reader.ts'; export {inflate} from './project-loader.ts'",resolveDir:import.meta.dirname},
  bundle:true, write:false, format:'esm', nodePaths:[join(toolkit,'node_modules')], logLevel:'silent'
})
const {openArchive, inflate} = await import('data:text/javascript;base64,'+Buffer.from(built.outputFiles[0].contents).toString('base64')) as
  {openArchive:typeof Open, inflate:Inflate}

const pace = {due:()=>false, rest:async()=>{}}
const open = (zip:Buffer)=>openArchive(new Uint8Array(zip).buffer,inflate,pace)
const fields = (...parts:[number,2|4|8][])=>Buffer.concat(parts.map(([value,size])=>{
  const field = Buffer.alloc(size)
  if(size===8) field.writeBigUInt64LE(BigInt(value))
  else field.writeUIntLE(value,0,size)
  return field
}))

function zip(files:Packed[], big=false) {
  const bodies:Buffer[] = [], directory:Buffer[] = []
  let at = 0
  for(const {name,data,stored} of files) {
    const packed = stored ? data : deflateRawSync(data), title = Buffer.from(name)
    const about = fields([stored ? 0 : 8,2],[0,4],[crc32(data),4],[packed.length,4],[data.length,4],[title.length,2],[0,2])
    const body = Buffer.concat([fields([0x04034b50,4],[20,2],[0,2]),about,title,packed])
    directory.push(fields([0x02014b50,4],[20,2],[20,2],[0,2]),about,fields([0,2],[0,2],[0,2],[0,4],[at,4]),title)
    bodies.push(body)
    at += body.length
  }
  const list = Buffer.concat(directory), count = big ? 0xffff : files.length
  // past 65,535 files the real count sits in a second record
  const record = fields([0x06064b50,4],[44,8],[45,2],[45,2],[0,4],[0,4],[files.length,8],[files.length,8],[list.length,8],[at,8])
  const locator = fields([0x07064b50,4],[0,4],[at+list.length,8],[1,4])
  const end = fields([0x06054b50,4],[0,2],[0,2],[count,2],[count,2],[list.length,4],[at,4],[0,2])
  return Buffer.concat([...bodies,list,...(big ? [record,locator] : []),end])
}

const files:Packed[] = [
  {name:'project.json',data:Buffer.from(JSON.stringify({targets:Array(500).fill('sprite')}))},
  {name:'sound.mp3',data:Buffer.from('already packed'),stored:true},
  {name:'empty.png',data:Buffer.alloc(0)},
]

test('every file comes back whole, w/ either kind of end record',async()=>{
  for(const big of [false,true]) {
    const archive = await open(zip(files,big))
    for(const {name,data} of files) assert.deepEqual(Buffer.from(archive.read(name)),data)
  }
})

test('a damaged, missing or cut-off file is refused by name',async()=>{
  const whole = zip(files), flipped = Buffer.from(whole)
  flipped[whole.indexOf('already packed')] ^= 1
  const archive = await open(flipped)
  assert.throws(()=>archive.read('sound.mp3'),/damaged at sound\.mp3/)
  assert.throws(()=>archive.read('other.png'),/missing other\.png/)
  assert.deepEqual(Buffer.from(archive.read('project.json')),files[0].data)

  const packed = Buffer.from(whole)
  packed.fill(0xff,42,60)
  await assert.rejects(async()=>(await open(packed)).read('project.json'),/damaged at project\.json/)
  await assert.rejects(open(whole.subarray(0,whole.length-30)),/incomplete/)
})
