// tools/build/build-inputs.mjs
// a zone build's input closure & run id as tools/build/build.mjs stamps them, read by the gate's rebuild skip

import {pythonEnv} from '../core/toolkit-root.mjs'
import {readFile,readdir} from 'node:fs/promises'
import {gunzipSync} from 'node:zlib'
import {execFileSync} from 'node:child_process'
import {resolve,join,dirname,relative} from 'node:path'
import {root,sha,toolkitIdentity} from '../core/toolkit.mjs'
import {DONOR_PIN,ENGINE_CATALOGS,ENGINE_TABLES,readPreparedDonor} from './zone-host.mjs'
import {SETTINGS_SOURCE_PATHS} from './project-settings.mjs'
import {TIERS} from '../core/tiers.mjs'

// bound open files and buffered bytes to one window; consumers observe failures in source order
export async function* readInputWindows(entries) {
  const windowSize=8
  for(let start=0;start<entries.length;start+=windowSize) {
    const window=entries.slice(start,start+windowSize)
    const reads=await Promise.allSettled(window.map(async entry=>readFile(resolve(root,entry.path))))
    for(const [i,entry] of window.entries())yield {entry,read:reads[i]}
  }
}

// verify the raw frames and sounds, omitting catalog provenance such as art extraction sources
export function collectMediaPins(value,pins) {
  if(!value||typeof value!=='object')return
  if(value.path&&value.sha256&&(value.pivot||value.sampleCount!==undefined)) {
    const previous=pins.get(value.path)
    if(previous&&previous!==value.sha256)throw new Error('Conflicting catalog pins for '+value.path)
    pins.set(value.path,value.sha256)
    return
  }
  for(const child of Object.values(value))collectMediaPins(child,pins)
}

async function verifyRawInputs(held) {
  const catalogs=new Set([...ENGINE_CATALOGS,...held.flatMap(z=>z.zone.manifest.catalogs.map(path=>relative(root,resolve(z.zoneRoot,path))))])
  const {assetPins}=await readPreparedDonor(root)
  const pins=new Map(assetPins.map(({path,sha256})=>[path,sha256]))
  for(const path of catalogs) {
    const bytes=await readFile(join(root,path))
    collectMediaPins(JSON.parse(path.endsWith('.gz')?gunzipSync(bytes):bytes),pins)
  }
  const entries=Array.from(pins,([path,sha256])=>({path,sha256}))
  for await(const {entry,read} of readInputWindows(entries)) {
    if(read.status==='rejected')throw read.reason
    if(sha(read.value)!==entry.sha256)throw new Error('Asset intake changed '+entry.path)
  }
}

// the receipt records the build's input closure: code reachable by js or python import from the build's entries,
// the manifest, catalogs & reference data, art read by path & the donor pin: tools/NOTES.md#buildInputs
// * the walk holds the layer rule (layerRule below); an edge that breaks it fails the build by name
const zoneOf=path=>/^zones\/([^/]+)\//.exec(path)?.[1]
export const layerRule=(from,to)=>from.startsWith('engine/')?(to.startsWith('engine/')?null:'engine/ imports only engine/ and the standard library')
  :zoneOf(from)?(to.startsWith('engine/')||zoneOf(to)===zoneOf(from)?null:'zones/'+zoneOf(from)+'/ imports only engine/, the standard library and its own folder')
  :from.startsWith('tools/')&&zoneOf(to)?'tools/ reach a zone only through engine/compose.py':null

// a js file's relative imports, as repo paths (a bare specifier is node's or the toolkit's)
const jsImports=(path,text)=>[...text.matchAll(/(?:from|import)\s*'([^']+)'/g)].map(([,specifier])=>specifier).filter(specifier=>specifier.startsWith('.')).map(specifier=>relative(root,resolve(root,dirname(path),specifier)))

// the repo files reachable from entries by relative js import, the entries included; onEdge sees each import edge
export async function importClosure(entries,onEdge=()=>{}) {
  const seen=new Set(),pending=[...entries]
  while(pending.length) {
    const path=pending.pop()
    if(seen.has(path))continue
    seen.add(path)
    if(path.endsWith('.json'))continue
    for(const to of jsImports(path,await readFile(join(root,path),'utf8'))){onEdge(path,to);pending.push(to)}
  }
  return seen
}

// held is each zone the build composes ({name, zoneRoot, zone: {manifest}}), multi the multi-zone manifest's zones (or
// null) & engineCatalog the engine catalog (tools/build/zone-host.mjs loadProject); every pointer one run writes carries one id
// from its inputs & the toolkit state, so certify can tell a pointer a partly failed run left behind
export async function buildInputs({zoneName,held,multi,engineCatalog}) {
  const zonePath='zones/'+zoneName+'/'
  // the python composition's imports, walked by python itself (tools/core/py_imports.py)
  const python=['engine/compose.py',...held.map(z=>'zones/'+z.name+'/index.py'),...(multi?['tools/build/multi_zone.py']:[])]
  const {edges,outside}=JSON.parse(execFileSync('uv',['run','tools/core/py_imports.py',...python],{env:pythonEnv,cwd:root,encoding:'utf8',maxBuffer:2**26}))
  for(const [from,module] of outside)throw new Error('Layer rule: '+from+' imports '+module+', which is neither engine/, a zone nor the standard library')
  const imported=new Set(python)
  for(const [from,to] of edges) {
    const broken=layerRule(from,to)
    if(broken)throw new Error('Layer rule: '+from+' imports '+to+'; '+broken)
    imported.add(to)
  }
  for(const path of await importClosure(['tools/build/build.mjs'],(from,to)=>{
    const broken=layerRule(from,to)
    if(broken)throw new Error('Layer rule: '+from+' imports '+to+'; '+broken)
  }))imported.add(path)
  // * the settings receipt & the compile key hash SETTINGS_SOURCE_PATHS, a hand-kept list certify checks against itself
  const settingsClosure=[...await importClosure(['tools/build/project-settings.mjs'])].sort()
  if(JSON.stringify(settingsClosure)!==JSON.stringify([...SETTINGS_SOURCE_PATHS].sort()))throw new Error('tools/build/project-settings.mjs SETTINGS_SOURCE_PATHS must list exactly the files it imports: '+settingsClosure.join(', '))
  // the presentation draws each act's menu shot from the zone's assets/menu/ & the lives plate from the engine catalog's
  // hud art, neither of them an imported costume; the hud art must still match its catalog pin
  const overlay='assets/minimal-hud.json'
  const minimal=JSON.parse(await readFile(join(root,overlay)))
  imported.add(overlay)
  imported.add('assets/flac-pins.json')
  const hudArt=[...engineCatalog.hud,...Object.values(minimal)]
  for(const entry of hudArt)if(sha(await readFile(join(root,entry.path)))!==entry.sha256)throw new Error('Engine hud art changed '+entry.path)
  const zoneInputs=async z=>{
    const path='zones/'+z.name+'/'
    const decoded=(await Promise.all(Object.keys(z.zone.manifest.acts).map(async act=>{
      const dir=join(z.zone.manifest.decoded,'act'+act)
      return JSON.parse(await readFile(join(root,dir,'level.json'))).buildInputs.map(name=>join(dir,name))
    }))).flat()
    // the row pin & the placement patches (engine/objects/runtime.py read_placement_patches) are opt-in files of the zone folder
    const own=await readdir(z.zoneRoot),pin=['rows.pin.json','placement-patches.json'].filter(name=>own.includes(name)).map(name=>path+name)
    // an earned-only map may have no menu preview. compose still requires every image it actually draws.
    const menu=await readdir(join(z.zoneRoot,'assets','menu')).catch(error=>{
      if(error.code==='ENOENT')return []
      throw error
    })
    const menuShots=menu.filter(name=>name.endsWith('.png')).map(name=>path+'assets/menu/'+name)
    return [...['manifest.json',...z.zone.manifest.catalogs].map(name=>relative(root,join(z.zoneRoot,name))),...pin,...decoded,...menuShots]
  }
  const {manifestPath}=await readPreparedDonor(root)
  imported.add(manifestPath)
  // table reads are dependencies even when the importing module was cached
  for(const directory of ['assets/tables',...held.map(z=>'zones/'+z.name+'/assets/tables')]) {
    for(const file of (await readdir(join(root,directory))).sort()) {
      if(file.endsWith('.json'))imported.add(directory+'/'+file)
    }
  }
  const inputs=[...new Set([...imported,...(multi?[zonePath+'manifest.json']:[]),...(await Promise.all(held.map(zoneInputs))).flat(),DONOR_PIN,...ENGINE_CATALOGS,...ENGINE_TABLES,...hudArt.map(entry=>entry.path)])].sort()
  const sourceFiles=await Promise.all(inputs.map(async path=>{const bytes=await readFile(join(root,path));return {path,sha256:sha(bytes),byteLength:bytes.length}}))
  const toolkit=await toolkitIdentity()
  return {sourceFiles,toolkit}
}

// opt-in files a build finds by folder or name, so one that is gone changes the build without an error
const FOUND=/^(?:assets\/tables\/[^/]+\.json|zones\/([^/]+)\/(?:assets\/tables\/[^/]+\.json|assets\/menu\/[^/]+\.png|rows\.pin\.json|placement-patches\.json))$/

// the private inputs that aren't the pinned release's: edited, removed, added since or never released. the preflight has
// checked the cached manifest & a build records these
export async function unreleasedInputs(sourceFiles) {
  const {manifest}=JSON.parse(await readFile(join(root,'assets.lock.json'),'utf8'))
  const {entries}=JSON.parse(await readFile(join(root,'cache/assets',manifest+'.json'),'utf8'))
  const pinned=new Map(Object.values(entries).flatMap(group=>Object.entries(group)))
  const source=new Set((await readFile(join(root,'tools/assets/source-allowlist.txt'),'utf8')).split('\n'))
  const read=new Set(sourceFiles.map(({path})=>path))
  const removed=[...pinned.keys()].filter(path=>{
    const found=FOUND.exec(path)
    return found&&!read.has(path)&&(!found[1]||read.has('zones/'+found[1]+'/manifest.json'))
  })
  return [...sourceFiles.filter(({path,sha256})=>pinned.has(path)?pinned.get(path)[1]!==sha256:!source.has(path)).map(({path})=>path),...removed]
}

// * a baseline, a release check & a release go through this. the preflight only sees indexed paths, but a build also
// reads the files FOUND matches
async function requireReleased(sourceFiles,what) {
  const files=await unreleasedInputs(sourceFiles)
  if(files.length)throw new Error(what+' uses assets no release holds: '+files.slice(0,5).join(', ')+(files.length>5?', ...':'')+'. Release them or go back to the pinned ones. New source files belong in tools/assets/source-allowlist.txt')
}

// the toolchain beside the toolkit that archive bytes depend on: node (zlib), flac (turbowarp sounds, its version in
// each), the composing python (its math draws the generated art) & lame only for a zone w/ an archive whose tier may
// ship an mp3 (shipsMp3); an upgrade w/ unchanged sources must not leave a pointer looking current
let lameVersion=null,flacVersion=null,pythonVersion=null
export const shipsMp3=manifest=>manifest.archives.some(archive=>TIERS[archive.tier??'max']?.music!=='wav')
export const toolchain=mp3=>({node:process.version,zlib:process.versions.zlib,
  ...(mp3?{lame:lameVersion??=execFileSync('lame',['--version'],{encoding:'utf8'}).split('\n')[0]}:{}),
  flac:flacVersion??=execFileSync('flac',['--version'],{encoding:'utf8'}).trim(),
  python:pythonVersion??=execFileSync('uv',['run','python','-c','import sys; print(".".join(map(str, sys.version_info[:3])))'],{env:pythonEnv,cwd:root,encoding:'utf8'}).trim()})
export const runId=({sourceFiles,toolkit,mp3})=>sha(JSON.stringify({sourceFiles,toolkit,toolchain:toolchain(mp3)}))

// the run id a build of the zone would stamp now, read after validating the raw catalog inputs once across profiles and
// held zones. released refuses inputs the pinned release doesn't hold
export async function zoneBuildRunId(zoneName,{released=false}={}) {
  const manifestOf=async name=>JSON.parse(await readFile(join(root,'zones',name,'manifest.json'),'utf8'))
  const zone={manifest:await manifestOf(zoneName)},multi=zone.manifest.zones??null
  const held=await Promise.all((multi?multi.map(item=>item.id):[zoneName]).map(async name=>({name,zoneRoot:join(root,'zones',name),zone:{manifest:await manifestOf(name)}})))
  const engineCatalog=JSON.parse(await readFile(join(root,ENGINE_CATALOGS[0])))
  await verifyRawInputs(held)
  const inputs=await buildInputs({zoneName,held,multi,engineCatalog})
  if(released)await requireReleased(inputs.sourceFiles,zoneName)
  return runId({...inputs,mp3:shipsMp3(zone.manifest)})
}
