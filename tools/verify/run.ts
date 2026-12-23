// tools/verify/run.ts
// preview the checkout's own tape inventory and submit only the requested verification tier

import {readFileSync, readdirSync, existsSync} from 'node:fs'
import {resolve, join} from 'node:path'
import {parseArgs} from 'node:util'
import {randomUUID} from 'node:crypto'
import {enqueue, preflight} from './entry.ts'
import {archiveId, pointerName} from '../core/archives.mjs'
import {PROFILES} from '../core/engine.mjs'

const root = resolve(import.meta.dirname, '../..')
const [mode,...args] = process.argv.slice(2)
const {values} = parseArgs({args, options: {
  zones: {type:'string'}, tapes: {type:'string'}, pre: {type:'string'}, out: {type:'string'},
  minutes: {type:'string'}, tier:{type:'string'}, label:{type:'string'}, soak:{type:'boolean'},
}})
const tier = mode === 'plan' ? values.tier ?? 'focused' : mode
if (!['focused','integrated','release'].includes(tier)) throw Error('Choose focused, integrated or release')
const focused = tier === 'focused', release = tier === 'release'
const all = readdirSync(join(root,'zones'),{withFileTypes:true}).filter(e=>e.isDirectory()).map(e=>e.name).sort()
const zones = values.zones?.split(',') ?? (focused ? ['hydrocity'] : all)
if (zones.some(z=>!all.includes(z))) throw Error('Unknown zone, choose from '+all.join(', '))
if (release && (values.zones || values.tapes)) throw Error('Release checks require the full scope')
if (!focused && values.tapes) throw Error('Use focused for selected tapes')
if (!release && values.soak) throw Error('Use release --soak')
if (focused && (zones.length !== 1 || zones.includes('multi'))) throw Error('Choose one standalone zone for focused checks')
if (tier === 'integrated' && !zones.includes('multi')) zones.push('multi')
const names = values.tapes?.split(',') ?? ['smoke']
const plan = zones.map(zone=>{
  const dir = join(root,'zones',zone)
  const json = (path:string)=>JSON.parse(readFileSync(join(dir,path),'utf8'))
  const tapes = readdirSync(join(dir,'tapes')).filter(n=>n.endsWith('.json') && !n.startsWith('probe-') && n!=='gate.json')
    .map(n=>n.slice(0,-5)).sort()
  const policy = json('tapes/gate.json')
  const eligible = tapes.filter(t=>!policy.soakTapes?.includes(t) && !t.startsWith('title-'))
  if (focused && names.some(t=>!tapes.includes(t))) throw Error('No such tape in '+zone)
  const profiles = json('manifest.json').archives.map((a:any)=>{
    const id = archiveId(PROFILES[a.profile],a.acts,a.tier,a.standalone)
    return {id, reuse:existsSync(join(dir,'evidence',pointerName(id)))?'check pointer and receipt':'missing'}
  })
  return {zone, profiles:focused ? profiles.filter((p:any)=>p.id==='turbowarp') : profiles,
    tapes:focused?names:tapes, webEligible:eligible.length}
})
const minutes = Number(values.minutes ?? (focused?10:undefined))
const limits = {jobs:1, minutes:Number.isSafeInteger(minutes)?minutes:'required', tier, soak:!!values.soak}
if (mode==='plan') {
  console.log(JSON.stringify({limits,plan},null,2))
  process.exit(0)
}
if (!Number.isSafeInteger(minutes) || minutes<1 || focused && minutes>10) throw Error('Supply --minutes N (focused maximum 10)')
preflight(focused ? zones[0] : undefined)
if (!values.pre || !existsSync(join(values.pre,'shas.txt'))) throw Error('Supply --pre DIR naming a frozen baseline')
const label = values.label ?? tier+'-'+randomUUID()
if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]*$/.test(label)) throw Error('Invalid label')
const out = resolve(values.out ?? join(root,'output/verification'))
const flags = focused ? ['--build-focused','--lanes','1','--tapes',names.join(',')] :
  ['--tier',values.soak?'soak':'acceptance','--tier-check','--final']
process.env.MSIS3_BUDGET_SECONDS = String(minutes*60)
console.log(JSON.stringify({limits, label, out, zones}))
enqueue([process.execPath,join(root,'tools/gate/gate.mjs'),'--jobs','1','--zones',zones.join(','),
  '--pre',resolve(values.pre),'--out',out,'--label',label,...flags])
