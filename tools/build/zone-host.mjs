// tools/build/zone-host.mjs
// load a zone's manifest & inert prepared donor art, compose its factories in python (engine/compose.py) & assemble them

import {readFile,writeFile,mkdir,access,realpath,lstat} from 'node:fs/promises'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {resolve,join,dirname} from 'node:path'
import {execFile} from 'node:child_process'
import {promisify} from 'node:util'
import {pythonEnv} from '../core/toolkit-root.mjs'
import {root as repoRoot,sha} from '../core/toolkit.mjs'
import {ZONE_ORDER,DONOR_PIN,ENGINE_CATALOGS,ENGINE_TABLES,PRESERVED_TARGETS} from '../core/engine.mjs'

// the game-wide donor pin (pinned original sa3 archive provenance), the inert prepared donor manifest under
// reference/sa3/prepared/, the engine's own catalogs & its tracked source tables, each read once per build
export {DONOR_PIN,ENGINE_CATALOGS,ENGINE_TABLES}
export const PREPARED_DONOR_MANIFEST='reference/sa3/prepared/manifest.json'
const PREPARED_ROOT='reference/sa3/prepared/'
const PREPARED_ASSETS='reference/sa3/prepared/assets/'
const PNG_SIG=Buffer.from([137,80,78,71,13,10,26,10])
const HEX64=/^[0-9a-f]{64}$/,HEX32=/^[0-9a-f]{32}$/,HEX32_ANY=/[0-9a-fA-F]{32}/
const META_KEYS=['semver','vm','agent']
const STAGE_KEYS=['isStage','name','volume','layerOrder','tempo','videoTransparency','videoState','textToSpeechLanguage']
const COSTUME_KEYS=new Set(['name','assetId','md5ext','dataFormat','bitmapResolution','rotationCenterX','rotationCenterY'])
const md5=bytes=>createHash('md5').update(bytes).digest('hex')
const isPlainObject=value=>value!==null&&typeof value==='object'&&!Array.isArray(value)
const hasExactKeys=(value,keys)=>isPlainObject(value)&&Object.keys(value).length===keys.length&&keys.every(key=>Object.hasOwn(value,key))
const isPositiveInt=value=>Number.isInteger(value)&&value>0

function checkSafePreparedPath(rel,prefix,label) {
  if(typeof rel!=='string'||!rel.startsWith(prefix)||rel.includes('\\')||HEX32_ANY.test(rel))throw new Error('Unsafe '+label+' path: '+rel)
  const parts=rel.split('/')
  if(parts.some(part=>!part||part==='.'||part==='..'||part.startsWith('.')))throw new Error('Unsafe '+label+' path: '+rel)
}

function validatePreparedCostumes(costumes,targetName,referenced) {
  if(!Array.isArray(costumes)||!costumes.length)throw new Error('Prepared donor target '+targetName+' has no costumes')
  const seen=new Set()
  for(const costume of costumes) {
    if(!isPlainObject(costume)||Object.keys(costume).length!==COSTUME_KEYS.size||![...COSTUME_KEYS].every(k=>Object.hasOwn(costume,k)))throw new Error('Prepared donor costume in '+targetName+' holds unexpected fields')
    if(typeof costume.name!=='string'||!costume.name||seen.has(costume.name))throw new Error('Invalid or duplicate prepared costume '+targetName+'/'+costume.name)
    seen.add(costume.name)
    if(costume.dataFormat!=='png'||typeof costume.assetId!=='string'||!HEX32.test(costume.assetId)||costume.md5ext!==costume.assetId+'.png')throw new Error('Invalid prepared costume asset id '+targetName+'/'+costume.name)
    if(costume.bitmapResolution!==1&&costume.bitmapResolution!==2)throw new Error('Invalid prepared bitmapResolution '+targetName+'/'+costume.name)
    if(!Number.isFinite(costume.rotationCenterX)||!Number.isFinite(costume.rotationCenterY))throw new Error('Invalid prepared rotation center '+targetName+'/'+costume.name)
    referenced.add(costume.md5ext)
  }
}

function validatePreparedManifest(manifest,donorPin) {
  if(!hasExactKeys(manifest,['schemaVersion','source','meta','stage','targets','assets','thumbnail'])||manifest.schemaVersion!==1)throw new Error('Unsupported prepared donor manifest schema')
  if(!isPlainObject(manifest.source)||manifest.source.sha256!==donorPin.sha256||manifest.source.path!==donorPin.path)throw new Error('Prepared donor provenance differs from donor-pin.json')
  if(!hasExactKeys(manifest.meta,META_KEYS)||META_KEYS.some(key=>typeof manifest.meta[key]!=='string'))throw new Error('Prepared donor meta holds unexpected fields')
  const stage=manifest.stage
  if(!hasExactKeys(stage,STAGE_KEYS)||stage.isStage!==true||stage.name!=='Stage'||typeof stage.videoState!=='string'
    ||stage.textToSpeechLanguage!==null&&typeof stage.textToSpeechLanguage!=='string'
    ||['volume','layerOrder','tempo','videoTransparency'].some(key=>!Number.isFinite(stage[key])))throw new Error('Prepared donor stage holds unexpected fields')
  if(!Array.isArray(manifest.targets)||manifest.targets.length!==PRESERVED_TARGETS.length)throw new Error('Prepared donor targets differ from PRESERVED_TARGETS')
  const referenced=new Set()
  for(const [i,spec] of PRESERVED_TARGETS.entries()) {
    const target=manifest.targets[i]
    if(!hasExactKeys(target,['name','costumes'])||target.name!==spec.name)throw new Error('Prepared donor target order differs from PRESERVED_TARGETS at '+spec.name)
    validatePreparedCostumes(target.costumes,spec.name,referenced)
  }
  const thumb=manifest.thumbnail
  if(!hasExactKeys(thumb,['target','costume','md5ext']))throw new Error('Prepared donor thumbnail metadata is invalid')
  const thumbTarget=manifest.targets.find(t=>t.name===thumb.target)
  const thumbCostume=thumbTarget?.costumes.find(c=>c.name===thumb.costume)
  if(!thumbCostume||thumbCostume.md5ext!==thumb.md5ext)throw new Error('Prepared donor thumbnail does not match target costumes')
  if(!isPlainObject(manifest.assets))throw new Error('Prepared donor manifest is missing assets')
  const assetKeys=Object.keys(manifest.assets)
  if(assetKeys.length!==referenced.size||assetKeys.some(key=>!referenced.has(key)))throw new Error('Prepared donor asset list differs from referenced costumes')
  const seenPaths=new Set()
  for(const [md5ext,entry] of Object.entries(manifest.assets)) {
    if(!hasExactKeys(entry,['path','sha256','md5','byteLength','width','height']))throw new Error('Prepared donor asset metadata holds unexpected fields: '+md5ext)
    checkSafePreparedPath(entry.path,PREPARED_ASSETS,'prepared donor asset')
    if(!/^frame-[0-9]{5}\.png$/.test(entry.path.slice(PREPARED_ASSETS.length))||seenPaths.has(entry.path)||!HEX64.test(entry.sha256)||!HEX32.test(entry.md5)||entry.md5+'.png'!==md5ext
      ||!isPositiveInt(entry.byteLength)||!isPositiveInt(entry.width)||!isPositiveInt(entry.height))throw new Error('Invalid prepared donor asset metadata: '+md5ext)
    seenPaths.add(entry.path)
  }
}

function checkPreparedPng(bytes,entry,md5ext) {
  if(bytes.length!==entry.byteLength||bytes.length<24||!bytes.subarray(0,8).equals(PNG_SIG)
    ||bytes.readUInt32BE(8)!==13||bytes.toString('ascii',12,16)!=='IHDR'
    ||bytes.readUInt32BE(16)!==entry.width||bytes.readUInt32BE(20)!==entry.height
    ||sha(bytes)!==entry.sha256||md5(bytes)!==entry.md5)throw new Error('Prepared donor asset changed '+entry.path)
}

async function readDonorFile(root,name) {
  const path=resolve(root,name)
  if(await realpath(path)!==path||!(await lstat(path)).isFile())throw new Error('Invalid donor input '+name)
  return readFile(path)
}

// read & verify the donor pin and prepared manifest metadata (without reading the original sb3)
export async function readPreparedDonor(root=repoRoot) {
  const donorPin=JSON.parse((await readDonorFile(root,DONOR_PIN)).toString('utf8'))
  if(!isPlainObject(donorPin)||typeof donorPin.path!=='string'||!HEX64.test(donorPin.sha256))throw new Error('Invalid donor-pin.json')
  if(donorPin.prepared?.path!==PREPARED_DONOR_MANIFEST||!donorPin.prepared.sha256)throw new Error('Missing prepared donor pin')
  const manifestPath=PREPARED_DONOR_MANIFEST
  checkSafePreparedPath(manifestPath,PREPARED_ROOT,'prepared donor manifest')
  const manifestBytes=await readDonorFile(root,manifestPath)
  const manifestSha256=sha(manifestBytes)
  {
    if(!HEX64.test(donorPin.prepared.sha256)||manifestSha256!==donorPin.prepared.sha256)throw new Error('Prepared donor manifest changed')
  }
  const manifest=JSON.parse(manifestBytes.toString('utf8'))
  validatePreparedManifest(manifest,donorPin)
  const assetPins=Object.values(manifest.assets).map(({path,sha256})=>({path,sha256}))
  return {donorPin,manifestPath,manifestSha256,manifest,assetPins}
}

async function loadPreparedAssets(root,manifest) {
  const entries=Object.entries(manifest.assets),assets=[],windowSize=16
  for(let start=0;start<entries.length;start+=windowSize) {
    const window=entries.slice(start,start+windowSize)
    const reads=await Promise.all(window.map(([,entry])=>readDonorFile(root,entry.path)))
    for(const [i,[md5ext,entry]] of window.entries()) {
      checkPreparedPng(reads[i],entry,md5ext)
      assets.push({path:md5ext,bytes:reads[i]})
    }
  }
  return assets
}

const engineInputs=new Map()
async function loadEngineInputs(root) {
  if(!engineInputs.has(root))engineInputs.set(root,(async()=>{
    const {donorPin,manifestPath,manifestSha256,manifest,assetPins}=await readPreparedDonor(root)
    const assets=await loadPreparedAssets(root,manifest)
    const s=manifest.stage
    // reconstruct the inert stage shape with empty script/media containers in canonical key order for build.mjs
    const stageRaw={isStage:s.isStage,name:s.name,variables:{},lists:{},broadcasts:{},blocks:{},comments:{},currentCostume:0,costumes:[],sounds:[],volume:s.volume,layerOrder:s.layerOrder,tempo:s.tempo,videoTransparency:s.videoTransparency,videoState:s.videoState,textToSpeechLanguage:s.textToSpeechLanguage}
    const targetsByName=new Map(manifest.targets.map(target=>[target.name,target]))
    const engineCatalog=JSON.parse(await readFile(join(root,ENGINE_CATALOGS[0]),'utf8'))
    return {donorPin,preparedDonor:{manifestPath,manifestSha256,assetPaths:assetPins.map(pin=>pin.path)},prepared:{manifest,assets,stageRaw,targetsByName},engineCatalog}
  })().catch(error=>{engineInputs.delete(root);throw error}))
  return engineInputs.get(root)
}

// a zone folder's manifest ({manifest}, from manifest.json): the build reads nothing else from a zone's own files
const loadEntry=async zoneRoot=>({manifest:JSON.parse(await readFile(join(zoneRoot,'manifest.json'),'utf8'))})

async function loadHostEntry(name,root) {
  const zoneRoot=resolve(root,'zones',name)
  // a zone w/o its python entry fails before any donor or catalog load
  try{await access(join(zoneRoot,'index.py'))}catch{throw new Error('Unknown zone '+name+': zones/'+name+'/index.py is missing')}
  return {name,zoneRoot,zone:await loadEntry(zoneRoot)}
}

async function decodeDonor(root) {
  const {prepared:{manifest,assets,stageRaw,targetsByName}}=await loadEngineInputs(root)
  return {
    stage:{raw:{...stageRaw}},
    json:{meta:{...manifest.meta}},
    assets:[...assets],
    target(name) {
      const entry=targetsByName.get(name)
      return entry?{name:entry.name,raw:{name:entry.name,costumes:entry.costumes.map(costume=>({...costume}))}}:undefined
    },
  }
}

// a standalone caller gets its own inert donor view after its zone entry has been validated
export async function loadZoneHost(name,{root=repoRoot}={}) {
  const host=await loadHostEntry(name,root)
  return {...host,content:await decodeDonor(root)}
}

// a zone folder's manifest & the zones it composes: itself, or the multi-zone project's manifest zones (each w/ its own
// manifest's message prefix & sprite label), held in game order, with the donor pin & engine catalog they share
export async function loadProject(name,{root=repoRoot}={}) {
  const zoneRoot=resolve(root,'zones',name)
  try{await access(join(zoneRoot,'manifest.json'))}catch{throw new Error('Unknown zone '+name+': zones/'+name+'/manifest.json is missing')}
  const zone=await loadEntry(zoneRoot),multi=zone.manifest.zones??null
  // a zone's act 2 clear enters the project's next zone (engine/game.py), so the project holds its zones in game order
  const gameOrder=id=>ZONE_ORDER.findIndex(([z])=>z===id)
  if(multi?.some((entry,i)=>gameOrder(entry.id)<0||i>0&&gameOrder(entry.id)<=gameOrder(multi[i-1].id)))throw new Error('zones/'+name+'/manifest.json must list its zones in ZONE_ORDER (engine/session/progress.py)')
  const held=[]
  let content
  for(const id of multi?multi.map(entry=>entry.id):[name]) {
    const host=await loadHostEntry(id,root)
    // composeZone reads this donor and creates a separate mutable baseline for each zone
    content??=await decodeDonor(root)
    held.push({...host,content})
  }
  const {donorPin,preparedDonor,engineCatalog}=await loadEngineInputs(root)
  return {zoneRoot,zone,multi,held,donorPin,preparedDonor,engineCatalog}
}

// python's set order follows its hash seed; the compose & the merge emit none today, and a fixed seed keeps it so
export const PYTHON_ENV=pythonEnv
// engine/compose.py (the given checkout's) run w/ args, which writes the json file out, read back by readComposition
// * reads is every repo file the compose read beside its sources & pinned art (reads.json, engine/compose.py observed_reads)
async function composed(root,args,out) {
  try{await promisify(execFile)('uv',['run','engine/compose.py',...args],{cwd:root,env:PYTHON_ENV})}
  catch(error){throw new Error('engine/compose.py '+args.join(' ')+' failed: '+(error.stderr?.toString().trim()||error.message))}
  return readComposition(root,out)
}
// a composition engine/compose.py wrote to out (its reads.json beside it) & the file it came from, {path, sha256}:
// each generated byte array in it is a file named by a {$file: {path, sha256}} stand-in, read back & checked here
export async function readComposition(root,out) {
  const reads=JSON.parse(await readFile(join(dirname(out),'reads.json'),'utf8')),bytes=await readFile(out)
  const composition={reads,...JSON.parse(bytes.toString('utf8'),revive(root))}
  if(composition.assembly)plans.set(composition.physics,{assembly:composition.assembly,file:{path:resolve(out),sha256:sha(bytes)}})
  return composition
}
// the json reviver that swaps each {$file} stand-in for its checked bytes
function revive(root) {
  return (key,value)=>{
    if(value===null||typeof value!=='object'||Array.isArray(value)||Object.keys(value).length!==1||!('$file' in value))return value
    const bytes=readFileSync(resolve(root,value.$file.path))
    if(sha(bytes)!==value.$file.sha256)throw new Error('engine/compose.py output changed '+value.$file.path)
    return bytes
  }
}

// one zone's factories composed by its python twin (engine/compose.py --input, the zone's own checkout's) in dir:
// compose-input.json holds what the zone's compose receives, w/ the view by its PROFILES key (profile) & the tier as its
// TIERS entry, and the composition comes back from composition.json; the catalog, donor & donor names python loads itself
export async function composePython({name,zoneRoot},{profile,acts,tier,uiRoot,multi,standalone},dir) {
  const root=resolve(zoneRoot,'..','..'),input=join(dir,'compose-input.json')
  await mkdir(dir,{recursive:true})
  await writeFile(input,JSON.stringify({zone:name,profile,acts,tier,uiRoot,...(multi?{multi}:{}),...(standalone?{standalone}:{})}))
  return composed(root,['--input',input,'--out',dir],join(dir,'composition.json'))
}

// the multi-zone project's zone select ({target, media}, engine/compose.py --zone-select, the project's own checkout's)
// in dir: zones are the held zones in order, each {title, zone}: its name on the list & the zone folder whose menu shots
// its act cards show
export async function composeZoneSelect({zoneRoot},{profile,zones,uiRoot},dir) {
  const root=resolve(zoneRoot,'..','..'),input=join(dir,'zone-select-input.json')
  await mkdir(dir,{recursive:true})
  await writeFile(input,JSON.stringify({profile,uiRoot,zones}))
  return composed(root,['--zone-select',input,'--out',dir],join(dir,'zone-select.json'))
}

// each composition's assembly plan (engine/compose.py assembly) & composition file by its physics factory, and each
// assembled definitions list's composition file, for the multi-zone merge to rebuild it from (tools/build/multi-zone.mjs)
const plans=new WeakMap(),sources=new WeakMap()

// a plan w/ each {$ref: path} stand-in swapped for the object at path in root, that same object, never a copy
function resolveRefs(plan,root) {
  if(Array.isArray(plan))return plan.map(value=>resolveRefs(value,root))
  if(plan===null||typeof plan!=='object')return plan
  const keys=Object.keys(plan)
  if(keys.length===1&&keys[0]==='$ref')return plan.$ref.reduce((value,step)=>{
    if(value?.[step]===undefined)throw new Error('Unresolved assembly reference '+plan.$ref.join('.'))
    return value[step]
  },root)
  return Object.fromEntries(keys.map(key=>[key,resolveRefs(plan[key],root)]))
}

// one zone's composed factories as the build compiles them, as engine/compose.py assembly planned them: the stage
// first, its declarations each from its one owning factory, & the simulation sprite last; every entry is the factory's
// own object, so the layout placing the factories' entries places the definitions'
export function assemble({physics,game,presentation,objects,audio,manifest}) {
  const planned=plans.get(physics)
  if(!planned)throw new Error('assemble takes a composition composePython returned, w/ its assembly plan')
  const definitions=resolveRefs(planned.assembly.definitions,{physics,game,presentation,objects,audio})
  const simulation=definitions[planned.assembly.simulation]
  for(const [key,value] of Object.entries(manifest.simulation))if(JSON.stringify(simulation[key])!==JSON.stringify(value))throw new Error('The composition\'s simulation '+key+' differs from the manifest\'s')
  sources.set(definitions,planned.file)
  return {simulation,definitions}
}

// the composition file ({path, sha256}) an assembled definitions list came from
export function compositionOf(definitions) {
  const file=sources.get(definitions)
  if(!file)throw new Error('The multi-zone merge takes definitions assemble returned')
  return file
}
