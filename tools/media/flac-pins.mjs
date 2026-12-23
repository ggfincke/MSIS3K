// tools/media/flac-pins.mjs
// write assets/flac-pins.json: the flac bytes every catalog sound must encode to, keyed by the sha of the wav encoded

import {pythonEnv} from '../core/toolkit-root.mjs'
import {readFile,writeFile,readdir,access} from 'node:fs/promises'
import {join,resolve,dirname} from 'node:path'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {availableParallelism} from 'node:os'
import {execFileSync} from 'node:child_process'
import {stereoPcm,dualMono,monoWav,flacOf,flacVersion,FLAC_FLAGS} from '../build/sound-encode.mjs'

// usage: node tools/media/flac-pins.mjs rewrites the pins from this machine's flac; --check exits 1 when a pin is missing or
// this machine's flac encodes other bytes, & writes nothing
// * a pin names the wav the encoder is given, so a sound has one per form a tier may ship it in (formsOf)
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..','..'),sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const check=process.argv[2]==='--check'
if(process.argv.length>(check?3:2))throw new Error('Use node tools/media/flac-pins.mjs [--check]')
const OUT=join(root,'assets','flac-pins.json')

// the wavs a tier may hand the encoder for one intake sound: a dual-mono wav's left channel, else the wav as it is &,
// for true stereo, the laptop tier's channel mean (tools/build/build.mjs soundPlan)
function formsOf(source) {
  const pcm=stereoPcm(source)
  if(!pcm)return [['as it is',source]]
  return dualMono(pcm)?[['mono, the left channel',monoWav(pcm,false)]]:[['as it is',source],['mono, the channel mean',monoWav(pcm,true)]]
}

// every zone's sounds as its compose takes them (engine/compose.py --sounds: its catalogs' w/ the player's, the
// characters' & the engine's), one entry per file
const zones=[]
for(const name of (await readdir(join(root,'zones'))).sort())if(await access(join(root,'zones',name,'index.py')).then(()=>true,()=>false)&&!JSON.parse(await readFile(join(root,'zones',name,'manifest.json'),'utf8')).zones)zones.push(name)
const sounds=new Map()
for(const zone of zones)for(const entry of JSON.parse(execFileSync('uv',['run','engine/compose.py','--sounds',zone],{env:pythonEnv,cwd:root,encoding:'utf8',maxBuffer:2**28})))if(!sounds.has(entry.path))sounds.set(entry.path,entry)

const pins={},pending=[...sounds.values()]
async function worker() {
  for(let entry;(entry=pending.pop());) {
    const source=await readFile(join(root,entry.path))
    if(sha(source)!==entry.sha256)throw new Error('Sound intake changed '+entry.path)
    for(const [form,wav] of formsOf(source))pins[sha(wav)]={flac:sha(await flacOf(wav,entry.name+' ('+form+')')),sound:entry.name,form}
  }
}
await Promise.all(Array.from({length:Math.min(8,availableParallelism())},worker))

// one pin per line, by wav sha, so a re-intaken sound diffs as its own lines
const text='{\n"encoder":'+JSON.stringify(flacVersion())+',\n"flags":'+JSON.stringify(FLAC_FLAGS)+',\n"pins":{\n'+Object.keys(pins).sort().map(key=>JSON.stringify(key)+':'+JSON.stringify(pins[key])).join(',\n')+'\n}\n}\n'
if(!check){await writeFile(OUT,text);console.log('wrote '+OUT+' ('+Object.keys(pins).length+' pins for '+sounds.size+' sounds, '+flacVersion()+')')}
else {
  const committed=JSON.parse(await readFile(OUT,'utf8')).pins
  const wrong=Object.keys(pins).filter(key=>committed[key]?.flac!==pins[key].flac)
  for(const key of wrong)console.error((committed[key]?'DIFFERS ':'MISSING ')+pins[key].sound+' ('+pins[key].form+')')
  console.log(wrong.length?wrong.length+' of '+Object.keys(pins).length+' pins differ under '+flacVersion():'all '+Object.keys(pins).length+' pins hold under '+flacVersion())
  process.exitCode=wrong.length?1:0
}
