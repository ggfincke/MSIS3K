// tools/build/build.mjs
// compile one zone's source into the archives its manifest lists (hydrocity: two-act turbowarp builds at 60 fps & the display rate, and per-act & two-act scratch builds) through the typed toolkit, or the multi-zone project (zones/multi) from the zones it holds

import '../verify/entry.ts'
import {pythonEnv} from '../core/toolkit-root.mjs'
import {readFile,writeFile,mkdir} from 'node:fs/promises'
import {readFileSync} from 'node:fs'
import {resolve,join,dirname,relative} from 'node:path'
import {createHash} from 'node:crypto'
import {gunzipSync} from 'node:zlib'
import {execFileSync} from 'node:child_process'
import {availableParallelism} from 'node:os'
import {root,ir,edit,authoring,media,sha,readIdentity,checkToolkitDistribution} from '../core/toolkit.mjs'
import {readInputWindows,buildInputs,runId,importClosure,toolchain,shipsMp3,unreleasedInputs} from './build-inputs.mjs'
import {frameCache,compileKey,readCompiled,writeCompiled} from './build-cache.mjs'
import {editorNoteLabel,SETTINGS_SOURCE_PATHS} from './project-settings.mjs'
import {configureArchive} from './configure-archive.mjs'
import {stereoPcm,dualMono,monoWav,flacOf,flacVersion} from './sound-encode.mjs'
import {PROFILES,fenceCostume,PRESERVED_TARGETS,BLANK_COSTUME,HELD_COSTUME_TARGETS,NUMERIC_COSTUME_TARGETS} from '../core/engine.mjs'
import {layoutColumns,simulationColumns,editorNotes as notesOf,editorSource,EDITOR_SOURCE_PATH} from './layout.mjs'
import {hudPanelFor,readPng,pixels,png} from './raster.mjs'
import {sentBytes,textureBytes} from '../core/costs.mjs'
import {STORAGE_NAMESPACE,scratchExtensionProblems,turboWarpExtensionProblems,extensionResources} from '../core/turbowarp-extensions.mjs'
import {BUILD_LIMITS,COMPILE_LIMITS,ARCHIVE_LIMITS,RESOURCE_PROFILE,admissionLimitsOf} from '../core/limits.mjs'
import {TIERS} from '../core/tiers.mjs'
import {mergeZones,heldCostumes} from './multi-zone.mjs'
import {ENGINE_CATALOGS,loadProject,composePython,composeZoneSelect,assemble} from './zone-host.mjs'
import {archiveId,receiptRoot as receiptRootOf,sourceRoot as sourceRootOf,writePointer} from '../core/archives.mjs'

const FLAC_PINS = JSON.parse(readFileSync(join(root,'assets/flac-pins.json'),'utf8'))

// capacity builds report transitions out of band, keeping timings out of reproducibility keys
function reportStage(stage) {
  if(process.env.MSIS3_CAPACITY_STAGE===root)process.send?.({stage})
}

// --archive may repeat, one id each
const args={archive:[]}
const allowed=new Set(['zone','replicate','archive','zone-count','native-editor'])
for(let i=2;i<process.argv.length;i+=2){
  const name=process.argv[i]?.slice(2),value=process.argv[i+1]
  if(!process.argv[i]?.startsWith('--')||!allowed.has(name)||value===undefined||value.startsWith('--')||name!=='archive'&&Object.hasOwn(args,name))throw new Error('Use optional --zone and --replicate pairs and any number of --archive pairs')
  if(name==='archive')args.archive.push(value);else args[name]=value
}
// * node's bundled zlib encodes every png costume, so its exact version (.nvmrc) decides archive bytes; MSIS3_ALLOW_NODE=1
// builds under another one on purpose
const NODE_VERSION='v'+readFileSync(join(root,'.nvmrc'),'utf8').trim()
if(process.version!==NODE_VERSION&&!process.env.MSIS3_ALLOW_NODE)throw new Error('The build needs Node '+NODE_VERSION+' (.nvmrc), not '+process.version+': its zlib decides every costume\'s bytes. Run it under that version, or set MSIS3_ALLOW_NODE=1 to build with this one')
// the tools the build shells out to, named before any work when one is missing (lame only once a tier ships an mp3)
for(const tool of ['uv','git','flac'])try{execFileSync(tool,['--version'],{stdio:'ignore'})}catch{throw new Error('The build needs '+tool+' on the PATH')}
 {
  await checkToolkitDistribution()
  console.log('Effective limits',JSON.stringify({compile:COMPILE_LIMITS,...admissionLimitsOf(COMPILE_LIMITS,authoring)}))
}
// the tools read engine data from engine/constants.json (tools/core/engine.mjs), which engine/constants.py writes from the
// engine twins; a stale copy would build old values, so the run stops until it is rewritten
try{execFileSync('uv',['run','engine/constants.py','--check'],{env:pythonEnv,cwd:root,stdio:['ignore','ignore','pipe']})}
catch(error){throw new Error('engine/constants.py --check failed: '+(error.stderr?.toString().trim()||error.message))}
// the zone's manifest.json lists its archives, and its python entry (zones/<zone>/index.py) composes its factories
// through engine/compose.py; the multi-zone project's manifest instead lists the zones it holds (zones), in order, by id;
// a held zone's message prefix & sprite label are its own manifest's prefix & label (tools/build/zone-host.mjs)
if(args['native-editor']!==undefined&&args['native-editor']!=='1')throw new Error('--native-editor takes 1')
const native=args['native-editor']==='1'
const zoneName=args.zone??'hydrocity'
const {zoneRoot:manifestRoot,zone,multi,held,donorPin,preparedDonor,engineCatalog}=await loadProject(zoneName)
// --replicate N holds the multi-zone project's zones N times over to measure a project of that many zones: copy k
// (from 2) of a zone is a zone of its own (id <id>-k, prefix <prefix>k, label '<label> k') composed from its source's
// host w/ its own asset bytes (tools/build/multi-zone.mjs); a held zone's id, prefix & label default to its name & manifest
const replicate=Number(args.replicate??1)
if(!Number.isInteger(replicate)||replicate<1)throw new Error('--replicate takes a positive integer')
if(replicate>1&&!multi)throw new Error('--replicate needs a multi-zone project')
for(let k=2;k<=replicate;k++)for(const base of held.slice(0,multi.length))held.push({...base,id:base.name+'-'+k,source:base.name,copy:k,prefix:base.zone.manifest.prefix+k,label:base.zone.manifest.label+' '+k})
if(args['zone-count'] !== undefined) {
  const count=Number(args['zone-count'])
  if(!multi || !Number.isSafeInteger(count) || count<multi.length || count>held.length)
    throw new Error('--zone-count must include every original zone and fit within --replicate')
  held.length=count
}
const heldId=z=>z.id??z.name,heldPrefix=z=>z.prefix??z.zone.manifest.prefix,heldLabel=z=>z.label??z.zone.manifest.label
const save=async(path,value)=>{await mkdir(dirname(path),{recursive:true});await writeFile(path,JSON.stringify(value,null,2)+'\n')}
const md5=bytes=>createHash('md5').update(bytes).digest('hex')
// a resolution 2 png that is a nearest-2x upscale (each 2x2 block one colour, as the donor's sonic & boost art is) at its
// native pixels: drawn at resolution 2 by a sprite at twice the size, nearest filtering samples the same colour at every
// screen pixel from a quarter of the texture
function nearestHalf(bytes,name) {
  const source=readPng(bytes),canvas=pixels(source.width>>1,source.height>>1),at=(x,y)=>(y*source.width+x)*4
  const fail=()=>{throw new Error(name+' is not a nearest 2x upscale, so it cannot ship at its native pixels')}
  if(source.width%2||source.height%2)fail()
  for(let y=0;y<source.height;y+=2)for(let x=0;x<source.width;x+=2) {
    const o=at(x,y)
    for(const p of [at(x+1,y),at(x,y+1),at(x+1,y+1)])if(source.data.compare(source.data,o,o+4,p,p+4)!==0)fail()
    source.data.copy(canvas.data,((y>>1)*canvas.width+(x>>1))*4,o,o+4)
  }
  return png(canvas)
}
// the manifest lists the archives; hydrocity's turbowarp & its high-refresh variant hold both acts, and scratch's save cap
// splits its profile into one archive per act beside a two-act one that tracks the combined size. a standalone archive
// drops the code hand-off (engine/game.py create_game); each --archive ID builds only those ids, in manifest order
// * an archive's tier (tools/core/tiers.mjs) names the host limits it is built for: scratch.mit.edu's archives are site, and
// max, which takes no lossy lever, & laptop, which meets a turbowarp tab's footprint, are turbowarp only
const archives=zone.manifest.archives.map(({profile,acts,tier='max',standalone=false})=>{
  if(!Object.hasOwn(PROFILES,profile))throw new Error('Unknown view profile '+profile+' in zones/'+zoneName+'/manifest.json')
  if(!Object.hasOwn(TIERS,tier))throw new Error('Unknown tier '+tier+' in zones/'+zoneName+'/manifest.json')
  const view=PROFILES[profile],site=view.runtimeTarget.runtime==='scratch-official'
  if(site!==(tier==='site'))throw new Error('The '+profile+' archive cannot build at tier '+tier+': scratch.mit.edu archives are site and every other tier is turbowarp only')
  if(standalone&&multi)throw new Error('The multi-zone project cannot build a standalone archive')
  return {id:archiveId(view,acts,tier,standalone),profile,view,acts,tier,standalone}
})
// * every archive id names its own pointer, source folder & compile cache entry, which archives building at once must
// not share, so the manifest lists each id once
for(const [i,{id}] of archives.entries())if(archives.findIndex(a=>a.id===id)!==i)throw new Error('Archive '+id+' is listed twice in zones/'+zoneName+'/manifest.json')
for(const id of args.archive)if(!archives.some(a=>a.id===id))throw new Error('No archive '+id+' in zones/'+zoneName+'/manifest.json')
const builds=archives.filter(({id})=>!args.archive.length||args.archive.includes(id))
if(!builds.length)throw new Error('No archive in zones/'+zoneName+'/manifest.json')

// one source identity covers the zone's entire archive set
const {sourceFiles,toolkit}=await buildInputs({zoneName,held,multi,engineCatalog}).catch(explainIntake),mp3=shipsMp3(zone.manifest)
const baseRunId=runId({sourceFiles,toolkit,mp3}),unreleased=await unreleasedInputs(sourceFiles)
if(unreleased.length)console.error('Unreleased build, '+unreleased.length+' inputs differ from the pinned assets: '+unreleased.slice(0,5).join(', ')+(unreleased.length>5?', ...':''))
const buildRunId=replicate===1&&!native?baseRunId:sha(JSON.stringify({baseRunId,native,replicas:held.map(heldId)}))


// replicas must never advance real build pointers, and an alternate (native or replicated) build keeps its compile cache
// entry beside its own archives, so it never evicts the normal build's entry for the same archive id
const alternate=native||replicate>1&&process.env.MSIS3_CAPACITY_STAGE!==root
const zoneRoot=alternate?join(root,'cache','capacity',buildRunId,zoneName):manifestRoot
const cacheSlot=alternate?join('capacity',buildRunId,zoneName):zoneName

// * the closure was hashed before the compose (a child's by its parent), so a source edited since would leave a pointer
// naming bytes the build never read; the build stops before it writes one
async function checkSourcesUnchanged() {
  if(JSON.stringify(await readIdentity())!==JSON.stringify(toolkit))throw new Error('Toolkit changed during the build')
  for(const file of sourceFiles)if(sha(await readFile(join(root,file.path)).catch(()=>''))!==file.sha256)throw new Error('Source changed during the build: '+file.path)
}

// the sources a cached compile is keyed on beside its data: the settings pass's, the post-compile passes' (the import
// closure of tools/build/configure-archive.mjs) & this script w/ its cache module, which wire them. tools/NOTES.md#compileKey
const KEYED_SOURCE_PATHS=[...new Set([...SETTINGS_SOURCE_PATHS,...await importClosure(['tools/build/configure-archive.mjs']),'tools/build/build.mjs','tools/build/build-cache.mjs'])].sort()

// * python reports every repo file its compose read beside its sources & the art its catalogs pin; one the input closure
// lacks would change archives under an unchanged run id, so the build stops by name (engine/compose.py observed_reads)
const closure=new Set([...sourceFiles.map(file=>file.path),...preparedDonor.assetPaths])
function checkReads(reads,who) {
  for(const path of reads)if(!closure.has(path))throw new Error('Input closure: '+who+' reads '+path+', which the build\'s input closure (tools/build/build-inputs.mjs) does not list')
}

// an assignment's bitmapResolution ships its resolution 1 art at that resolution w/ the pivots unchanged & its sprite
// draws at 100 * scale * resolution percent, so every stamp covers the same pixels & the runtime uploads each png as is
// (a quarter of the texture memory); PRESERVED_TARGETS' lift 'resolution 2' ships the same way
// * a size block would undo the scale, so the sprite may hold one only as a block its assignment lists in sizeBlocks
// (one whose size it doubled)
function checkResolution(definitions,targetName,resolution,scale=1,sizeBlocks=[]) {
  const def=definitions.find(d=>d.name===targetName),size=def?.properties?.size??100,listed=new Set(sizeBlocks.map(b=>JSON.stringify(b)))
  if(size!==100*scale*resolution)throw new Error(targetName+' ships its art at resolution '+resolution+' but its size is '+size+', not '+100*scale*resolution)
  JSON.stringify([def.scripts??[],def.procedures??[]],(key,value)=>{
    if(/^looks_(setsizeto|changesizeby|size)$/.test(value?.opcode)&&!listed.has(JSON.stringify(value)))throw new Error(targetName+' ships its art at resolution '+resolution+' but its scripts use a size block its assignment does not list')
    return value
  })
}

// * a fenced view's placer & stamper switch to costume number 0, which reaches the fence only on a target the build
// appends it to (engine/core/fence.py), so a target holds a literal 0 costume switch exactly when it is fenced
function checkFenced(definitions,fenced) {
  for(const def of definitions.filter(d=>d.id!=='stage')) {
    let switches=false
    JSON.stringify([def.scripts??[],def.procedures??[]],(key,value)=>{
      if(value?.opcode==='looks_switchcostumeto'&&value.inputs?.some(i=>i.name==='COSTUME'&&i.value.valueKind==='literal'&&i.value.value===0))switches=true
      return value
    })
    if(switches!==fenced.includes(def.name))throw new Error(def.name+(switches?' switches to the fence costume but is not fenced':' is fenced but never switches to the fence costume'))
  }
}

// a message starts a target's hats in the order its archive lists their top-level blocks, and the multi project's
// per-zone local swap rests on that order: each media union sprite's owner receivers come first, so each runs before
// the zone's own receivers of its game_init there (tools/build/multi_zone.py merge_zones)
// * the toolkit keeps every target's scripts in the order the definitions emit them, w/ no contract saying so; the
// compile plan names each script's hat block, so every archive's top-level hats must follow its scripts exactly
function checkHatOrder(definitions,plan,project) {
  const hatOf=new Map(plan.resolvedReferences.filter(r=>r.entityKind==='script').map(r=>[r.targetIndex+'/'+r.logicalId,r.serializedIdentity]))
  for(const [index,t] of project.targets.entries()) {
    const def=definitions.find(d=>t.isStage?d.id==='stage':d.name===t.name)
    const emitted=(def.scripts??[]).map(s=>hatOf.get(index+'/'+s.id)),hats=Object.entries(t.blocks).filter(([,b])=>!Array.isArray(b)&&b.topLevel&&b.opcode!=='procedures_definition').map(([id])=>id)
    if(hats.length!==emitted.length||hats.some((id,i)=>id!==emitted[i]))throw new Error(t.name+' lists its hats in another order than its definition emits its scripts, which the multi project\'s local swap relies on')
  }
}

// the error for a picture or sound that isn't the one its catalog lists: which catalogs list it & how to refresh them
async function intakeChanged(kind,path) {
  const catalogs=new Set(['assets/minimal-hud.json',...ENGINE_CATALOGS,...held.flatMap(z=>z.zone.manifest.catalogs.map(name=>relative(root,resolve(z.zoneRoot,name))))]),listing=[]
  for(const name of catalogs) {
    const bytes=await readFile(join(root,name))
    if((name.endsWith('.gz')?gunzipSync(bytes):bytes).includes(JSON.stringify(path)))listing.push(name)
  }
  return new Error(kind+' intake changed '+path+': '+(listing.join(' and ')||'its catalog')+' lists another hash. If you edited it, run npm run assets:refresh and build again with MSIS3_LOCAL_EDITS=1')
}
// the input closure checks the hud art & python the art it reads, so their errors get the same hint
async function explainIntake(error) {
  const path=/^(?:ValueError: Asset intake|Engine hud art) changed (.+)$/m.exec(error.message)?.[1]
  throw path?await intakeChanged('Asset',path):error
}

// every frame this build run has prepared or read back from the frame cache (tools/build/build-cache.mjs frameCache), by its
// key there, shared by every profile, so art several archives ship is read or prepared once (the pipeline is a pure
// function of the bytes & pivot); frames is that cache, opened before the first build
const preparedFrames=new Map()
let frames

// look up or queue the frames of one art assignment's costumes, in order, w/ the names it takes checked against the
// target's (names holds each target's taken names across the assignments); first collects the frames this run is the
// first to need
async function queueAssignment(baseline,definitions,names,{targetName,entries,bitmapResolution,scale,sizeBlocks}) {
  const target=baseline.target(targetName)
  if(!target)throw new Error('Unknown art target '+targetName)
  if(bitmapResolution!==undefined)checkResolution(definitions,targetName,bitmapResolution,scale,sizeBlocks)
  if(!names.has(targetName))names.set(targetName,new Set(target.raw.costumes.map(c=>c.name)))
  const taken=names.get(targetName),costumes=[],first=[]
  for await(const {entry,read} of readInputWindows(entries)) {
    if(taken.has(entry.name))throw new Error('Duplicate named costume '+targetName+'/'+entry.name)
    taken.add(entry.name)
    if(bitmapResolution!==undefined&&(entry.bitmapResolution??1)!==1)throw new Error(targetName+'/'+entry.name+' is drawn at resolution '+entry.bitmapResolution+', but an assignment\'s bitmapResolution takes resolution 1 art')
    if(read.status==='rejected')throw read.reason
    const source=read.value,sourceSha256=sha(source)
    if(entry.sha256&&sourceSha256!==entry.sha256)throw await intakeChanged('Asset',entry.path)
    const pivot=entry.pivot,key=frames.key(sourceSha256,pivot)
    let frame=preparedFrames.get(key)
    // a frame that fails is reported in order below, never as an unhandled rejection
    if(!frame){frame=frames.get(key,source,pivot);frame.catch(()=>{});preparedFrames.set(key,frame);first.push(frame)}
    costumes.push({entry,frame,pivot,sourceSha256})
  }
  return {target,targetName,bitmapResolution,costumes,first}
}

// every generated frame enters via the media pipeline before joining the typed baseline: each assignment's frames are
// looked up or queued at once, then join their targets in the assignments' order
// * each target assignment keeps its own pipeline job's budgets, charged w/ the frames it is the first in
// this run to need, as the one job per assignment it replaced was
async function importArt(baseline,definitions,assignments,imports) {
  const names=new Map(),queued=[]
  for(const assignment of assignments)queued.push(await queueAssignment(baseline,definitions,names,assignment))
  for(const {target,targetName,bitmapResolution,costumes,first} of queued) {
    for(const {entry,frame:pending,pivot,sourceSha256} of costumes) {
      const frame=await pending
      target.addCostume({name:entry.name,assetId:frame.md5ext.slice(0,-4),md5ext:frame.md5ext,dataFormat:'png',bitmapResolution:bitmapResolution??entry.bitmapResolution??1,rotationCenterX:pivot.x,rotationCenterY:pivot.y},frame.bytes)
      imports.push({target:targetName,name:entry.name,sourcePath:entry.path,sourceSha256,transformSha256:frame.transformSha256,outputSha256:frame.outputSha256,width:frame.width,height:frame.height,pivot})
    }
    media.chargePngBatchBudget(await Promise.all(first))
  }
}

// * python numbers a sprite's costumes by the list it predicts (engine/presentation/stage.py numberedCostumes) while node
// assembles the sprite, so the two must agree before a pose table can be trusted: exactly, or as the first costumes of a
// sprite the multi-zone project holds once; modeOf gives 'exact', 'prefix' or null per sprite name
function checkNumberedCostumes(baseline,numbered,modeOf,who) {
  for(const [name,expected] of Object.entries(numbered)) {
    const mode=modeOf(name),held=baseline.target(name)?.raw.costumes.map(c=>c.name)??[]
    if(!mode)continue
    const at=expected.findIndex((costume,i)=>held[i]!==costume)
    if(at>=0||mode==='exact'&&held.length!==expected.length)throw new Error(who+' numbers '+name+'\'s costumes in another order than the build holds them: costume '+((at<0?expected.length:at)+1)+' is '+(held[at<0?expected.length:at]??'missing')+', not '+(expected[at]??'the end'))
  }
}

// the record, bytes & transforms of one costume of a preserved presentation target; only the hud panel depends on the
// view width (hudPanelFor rescales the preserved sa3 panel to it)
// * lift 'resolution 2' ships every costume at resolution 2 & its native pixels for a sprite drawn at twice its size:
// resolution 1 art as it is, and the donor's resolution 2 art (nearest-2x upscales) halved w/ its centre
function preservedCostume(name,{lift,hudPanel},view,costume,sourceBytes) {
  const panel=costume.name===hudPanel?hudPanelFor(view,sourceBytes):sourceBytes
  const resolution=costume.bitmapResolution??1,relabel=lift==='resolution 2'&&resolution===1,halve=lift==='resolution 2'&&resolution===2
  const bytes=halve?nearestHalf(panel,name+'/'+costume.name):panel
  const transforms=[...(panel===sourceBytes?[]:['hudPanelFor '+view.width]),...(relabel?['resolution 2']:halve?['nearest half']:[])]
  const centre=panel===sourceBytes?{x:costume.rotationCenterX,y:costume.rotationCenterY}:{x:view.halfWidth,y:costume.rotationCenterY}
  const record=!transforms.length?costume:{...costume,...(bytes===sourceBytes?{}:{assetId:md5(bytes),md5ext:md5(bytes)+'.png'}),...(relabel?{bitmapResolution:2}:{}),rotationCenterX:halve?centre.x/2:centre.x,rotationCenterY:halve?centre.y/2:centre.y}
  return {record,bytes,transforms}
}

// the preserved presentation targets join the baseline as hidden sprites w/ their donor costumes; the returned list is
// the receipt of each costume that shipped
function addPreservedTargets(baseline,content,view) {
  const preserved=[]
  for(const spec of PRESERVED_TARGETS) {
    const {name,art}=spec,source=content.target(name)
    if(!source)throw new Error('Missing preserved presentation target '+name)
    const target=baseline.addSprite(name,{visible:false})
    // a composed target keeps its layer slot here & takes its art from the composition's media (importArt)
    if(art==='composed')continue
    for(const costume of source.raw.costumes) {
      const sourceBytes=content.assets.find(a=>a.path===costume.md5ext)?.bytes
      if(!sourceBytes)throw new Error('Missing preserved costume '+costume.md5ext)
      const {record,bytes,transforms}=preservedCostume(name,spec,view,costume,sourceBytes)
      target.addCostume(record,bytes);preserved.push({target:name,kind:'costume',name:costume.name,sha256:sha(bytes),sourceArchive:donorPin.sha256,...(transforms.length?{sourceSha256:sha(sourceBytes),transform:transforms.join(', ')}:{})})
    }
  }
  return preserved
}

// how one intake sound ships under the tier's levers: a stereo wav whose channels match on every frame ships as mono in
// every tier, which keeps its pcm, and a host limit is checked against that lossless form
function soundPlan(source,music,levers) {
  const pcm=stereoPcm(source),dual=Boolean(pcm&&dualMono(pcm)),wav=dual?monoWav(pcm,false):source
  const mp3=music&&(levers.music==='mp3'||levers.music==='mp3-where-breaching'&&wav.length>levers.hostLimits.assetBytes)
  const downmix=Boolean(pcm)&&!dual&&(music?levers.monoMusic:levers.monoEffects),mono=dual||downmix
  return {pcm,dual,wav,mp3,downmix,mono}
}

// * a flac's bytes carry its encoder's version & follow its build, so each must be the one assets/flac-pins.json pins
// for the wav it encodes (tools/media/flac-pins.mjs writes the pins); another flac would change every turbowarp archive's sha
function checkFlacPin(name,wav,flac) {
  const pin=FLAC_PINS.pins[sha(wav)],got=sha(flac)
  if(!pin)throw new Error('No FLAC pin for the sound '+name+'; run node tools/media/flac-pins.mjs and commit assets/flac-pins.json')
  if(pin.flac!==got)throw new Error('The FLAC of the sound '+name+' is '+got+', not the pinned '+pin.flac+' (assets/flac-pins.json, written with '+FLAC_PINS.encoder+'); this machine runs '+flacVersion())
}

// the bytes & codec one planned sound ships as; codec is what the bytes hold, and the record's dataFormat labels a
// flac mp3 (addSounds)
async function encodeSound(entry,{pcm,wav,mp3,downmix,mono},flac,sourceRoot) {
  let bytes=wav,codec='wav'
  if(mp3) {
    const path=join(sourceRoot,'audio',entry.name+'.mp3')
    await mkdir(dirname(path),{recursive:true})
    execFileSync('lame',['--quiet','--noreplaygain','-b','160',...(mono?['-m','m']:[]),resolve(root,entry.path),path])
    bytes=await readFile(path);codec='mp3'
  }
  else if(downmix)bytes=monoWav(pcm,true)
  if(flac&&!mp3){const encoded=await flacOf(bytes,'the sound '+entry.name);checkFlacPin(entry.name,bytes,encoded);bytes=encoded;codec='flac'}
  return {bytes,codec}
}

// the transform a sound's receipt names, or null when it ships w/ its channels as they are
function soundTransform({mp3,dual,mono}) {
  if(!mono)return null
  return mp3?'lame -m m ('+(dual?'dual mono':'stereo downmix')+')':dual?'dual-mono wav -> mono wav (left channel, lossless)':'stereo wav -> mono wav (rounded channel mean)'
}

// the lossy lever the tier applied & the host limit or tier that asked for it (dual mono -> mono keeps the pcm)
function soundLever({mp3,downmix},levers,tier) {
  return {kind:mp3?'mp3':downmix?'mono':'none',reason:!mp3&&!downmix?'none':levers.music==='mp3-where-breaching'?'site asset cap':'tier '+tier}
}

// every sound of the zone's audio mapping joins its target, encoded by the archive's tier
// * the archive's tier picks each sound's lossy lever (tools/core/tiers.mjs): max ships every intake wav, site encodes
// music as mp3 only past scratch.mit.edu's asset cap, laptop all music as mono mp3. each lever: tools/NOTES.md#levers
// ! a turbowarp archive ships each wav as flac labelled mp3 (turbowarp desktop's schema takes only wav & mp3), so its
// "mp3" sounds are really lossless flac unless the tier asked lame for one; a scratch archive keeps wav
async function addSounds(baseline,imports,{audio,sounds,view,tier,sourceRoot}) {
  const levers=TIERS[tier],musicTarget=audio.mapping.music.targetName,flac=view.runtimeTarget.runtime!=='scratch-official'
  // lame is asked for its version only once a tier ships an mp3, so a build that ships none needs no lame
  let lame=null
  const lameVersion=()=>lame??=execFileSync('lame',['--version'],{encoding:'utf8'}).split('\n')[0],encoder=flac?flacVersion():null
  for(const assignment of audio.mediaAssignments) {
    const entry=sounds.find(s=>s.name===assignment.sourceId),source=await readFile(resolve(root,entry.path))
    if(sha(source)!==entry.sha256)throw await intakeChanged('Sound',entry.path)
    const plan=soundPlan(source,assignment.targetName===musicTarget,levers)
    const {bytes,codec}=await encodeSound(entry,plan,flac,sourceRoot)
    const dataFormat=codec==='flac'?'mp3':codec
    const channels=plan.pcm?(plan.mono?1:2):null,transform=soundTransform(plan),lever=soundLever(plan,levers,tier)
    const assetId=md5(bytes)
    baseline.target(assignment.targetName).addSound({name:assignment.name,assetId,md5ext:assetId+'.'+dataFormat,dataFormat,rate:entry.sampleRate,sampleCount:entry.sampleCount},bytes)
    imports.push({target:assignment.targetName,name:assignment.name,kind:'sound',sourcePath:entry.path,sourceSha256:sha(source),outputSha256:sha(bytes),sampleRate:entry.sampleRate,sampleCount:entry.sampleCount,channels,...(transform?{transform}:{}),...(codec==='mp3'?{encoder:lameVersion(),bitrateKbps:160}:{}),...(codec==='flac'?{encoder}:{}),lever})
  }
}

// the world & object sprites pick costumes only by number, and every name check before this ran on the catalog names,
// so they ship under two-character names: a letter, then a letter or digit, which never reads as a number to turbowarp's
// literal typing or scratch's name-first lookup
// * each record is replaced by a renamed copy, since the blank & the fence records are shared between targets & builds
// * past the 3,224 two-character names a sprite's later costumes take three characters (a letter, then two letters or
// digits), so every sprite at or under 3,224 costumes keeps its names (carnival night's terrain passes hold more)
function shortenCostumeNames(baseline,imports,compactTargets) {
  const compactNames=new Map()
  const letters='abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ',alnum='0123456789'+letters,two=letters.length*62
  const code=i=>i<two?letters[Math.floor(i/62)]+alnum[i%62]:letters[Math.floor((i-two)/3844)]+alnum[Math.floor((i-two)/62)%62]+alnum[(i-two)%62]
  for(const name of compactTargets) {
    const costumes=baseline.target(name).raw.costumes
    if(costumes.length>two+letters.length*3844)throw new Error('Too many costumes to shorten in '+name)
    costumes.forEach((costume,i)=>{compactNames.set(name+'/'+costume.name,code(i));costumes[i]={...costume,name:code(i)}})
  }
  for(const entry of imports)if(compactNames.has(entry.target+'/'+entry.name))entry.compactName=compactNames.get(entry.target+'/'+entry.name)
}

// a sprite w/o art (it never shows) gets the blank at resolution 2, so no costume record is resolution 1
function addBlankCostumes(baseline) {
  for(const target of baseline.json.targets.filter(t=>!t.costumes.length)) {
    const blank=baseline.json.targets.flatMap(t=>t.costumes).find(c=>c.name===BLANK_COSTUME)
    baseline.target(target.name).addCostume({...blank,bitmapResolution:2},baseline.assets.find(a=>a.path===blank.md5ext).bytes)
  }
}

// one zone's composition for one archive (a manifest archive's profile, view, acts, tier & standalone): its baseline w/
// every costume & sound and its target definitions (the stage first); uiRoot is where engine/compose.py writes its ui
// art, multiOpt the multi-zone project's opt-in & standalone the archive's (engine/game.py create_game)
async function composeZone(z,{profile,view,acts,tier,standalone},sourceRoot,uiRoot,multiOpt) {
  reportStage('compose '+heldId(z))
  const {zone,content}=z
  const baseline=ir.ProjectIR.fromProjectJson({targets:[{...content.stage.raw,variables:{},lists:{},broadcasts:{},blocks:{},comments:{},costumes:[],sounds:[],currentCostume:0}],monitors:[],extensions:[],meta:{...content.json.meta}})
  const backdrop=Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="${view.width}" height="360" viewBox="0 0 ${view.width} 360"><path fill="#242449" d="M0 0h${view.width}v360H0z"/></svg>`)
  const backdropId=md5(backdrop)
  baseline.stage.addCostume({name:zone.manifest.backdrop,assetId:backdropId,md5ext:backdropId+'.svg',dataFormat:'svg',rotationCenterX:view.halfWidth,rotationCenterY:180},backdrop)
  const preserved=addPreservedTargets(baseline,content,view)
  // the zone's python entry composes in generated/<id>/compose/<zone>/ & may draw new art from a preserved donor costume,
  // numbered in the order addPreservedTargets adds them (tools/build/zone-host.mjs composePython)
  const {objects,physics,game,presentation,audio,reads}=await composePython(z,{profile,acts,tier:TIERS[tier],uiRoot,multi:multiOpt,standalone},join(sourceRoot,'compose',heldId(z))).catch(explainIntake)
  checkReads(reads,'zones/'+z.name)
  for(const act of acts) {
    if(presentation.cloneBudget?.['act'+act]?.total===undefined)throw new Error(zone.manifest.name+'\'s presentation returned no clone budget for act '+act+' (cloneBudget.act'+act+'.total)')
    if(!(presentation.cloneBudget['act'+act].total<=BUILD_LIMITS.clones))throw new Error(zone.manifest.name+' act '+act+' exceeds the native clone budget')
  }
  const {simulation,definitions}=assemble({physics,game,presentation,objects,audio,manifest:zone.manifest})
  // simulation columns (tools/build/layout.mjs simulationColumns); other targets stack scripts above procedures
  layoutColumns(simulationColumns({game,presentation,physics,objects}),[],{native})
  for(const d of definitions.filter(d=>d!==simulation))layoutColumns([[...(d.scripts??[]),...(d.procedures??[])]],[],{native})
  for(const d of definitions.filter(d=>d.id!=='stage'))if(!baseline.target(d.name))baseline.addSprite(d.name,{visible:false})

  // every generated frame enters via the media pipeline before joining the typed baseline
  // * each target's art is its own pipeline job, since one job's pixel-visit budget no longer covers both acts' art
  const imports=[]
  // the objects factory picks the object art its acts draw; the renderer picks act 2's h2- names while act 2 plays; the
  // giant ring's stamper owns its own art
  const assignments=[...presentation.media,objects.media,objects.giantMedia]
  for(const {name,lift,scale} of PRESERVED_TARGETS)if(lift==='resolution 2')checkResolution(definitions,name,2,scale)
  reportStage('media '+heldId(z))
  await importArt(baseline,definitions,assignments,imports)
  // a sprite the multi-zone project holds once is numbered over the merged sprite, which buildMulti checks
  checkNumberedCostumes(baseline,presentation.numberedCostumes,name=>multiOpt&&HELD_COSTUME_TARGETS.includes(name)?null:'exact',zone.manifest.name)
  await addSounds(baseline,imports,{audio,sounds:audio.sounds,view,tier,sourceRoot})
  addBlankCostumes(baseline)
  // appended last so it never becomes a sprite's starting costume
  const fenced=[...presentation.fencedTargets,...objects.fencedTargets]
  if(view.fencing)checkFenced(definitions,fenced)
  if(view.fencing)for(const name of fenced)baseline.target(name).addCostume(fenceCostume.record,fenceCostume.bytes)
  const compactTargets=[...presentation.compactTargets,...objects.compactTargets]
  shortenCostumeNames(baseline,imports,compactTargets)
  // the factory that emitted each simulation procedure, which size.mjs attributes the simulation's blocks to
  const owners=Object.fromEntries(Object.entries({physics,game,presentation,objects}).flatMap(([owner,factory])=>factory.procedures.map(p=>[p.id,owner])))
  return {baseline,definitions,simulation,imports,preserved,compactTargets,objects,audio,presentation,owners}
}

// each target's logic source files under sourceRoot, and the compile manifest's entry for each target
async function writeTargetSources(baseline,definitions,sourceRoot,settings) {
  const targetEvidence=edit.targetEntityEvidenceSetV1(baseline.json)
  await mkdir(sourceRoot,{recursive:true})
  const files=[],targets=[],editorNotes=[],notes=[]
  for(const [index,t]of baseline.json.targets.entries()) {
    const def=definitions.find(d=>t.isStage?d.id==='stage':d.name===t.name)
    if(!def)throw new Error('Missing maintained logic owner '+t.name)
    const target={id:def.id,kind:t.isStage?'stage':'sprite',name:t.name,existing:{expectedSemanticFingerprintSha256:targetEvidence.find(e=>e.targetIndex===index).semanticFingerprintSha256},logicMode:'replace',properties:t.isStage?{volume:70}:{visible:false,x:0,y:0,...def.properties},declarations:def.declarations??[],scripts:[],procedures:[]}
    for(const category of ['scripts','procedures'])for(const entry of def[category]??[]) {
      const path=(def.sourceDir?def.sourceDir.replaceAll(':','_')+'/':'')+category+'/'+entry.id.replaceAll(':','_')+'.json',bytes=Buffer.from(JSON.stringify(entry.file)+'\n')
      await mkdir(dirname(join(sourceRoot,path)),{recursive:true});await writeFile(join(sourceRoot,path),bytes);files.push({path,bytes});target[category].push({id:entry.id,path})
      if(!native&&entry.editorComment)editorNotes.push({targetIndex:index,procedureLabel:editorNoteLabel(entry.file.signature),text:entry.editorComment,workspace:entry.editorCommentWorkspace})
    }
    if(native)notes.push(...notesOf(def))
    targets.push(target)
  }
  if(native) {
    if(EDITOR_SOURCE_PATH!==authoring.WORKSPACE_EDITOR_SOURCE_PATH_V2)throw new Error('Mismatched editor source path')
    const bytes=editorSource(notes,settings)
    await writeFile(join(sourceRoot,EDITOR_SOURCE_PATH),bytes)
    files.push({path:EDITOR_SOURCE_PATH,bytes})
  }
  return {files,targets,editorNotes}
}

// the baseline, compiled & settled archives of one build: a cached compile's own, else packed, compiled & configured now
async function compileOrReuse({cached,baseline,manifestOf,files,sourceRoot,view,compact,editorNotes}) {
  reportStage('baseline')
  const baselineBytes=cached?.baseline??await baseline.toSb3(),manifest=manifestOf(sha(baselineBytes))
  if(!cached)await writeFile(join(sourceRoot,'baseline.sb3'),baselineBytes)
  await save(join(sourceRoot,'scratch-workspace.json'),manifest)
  reportStage('compile')
  const compiled=cached?{candidateBytes:cached.compiled,plan:cached.entry.plan,editor:cached.entry.editor}:await authoring.compileScratchWorkspaceV2({manifest,files:[{path:'baseline.sb3',bytes:baselineBytes},...files],baselineBytes,preparedAssets:[],limits:COMPILE_LIMITS,resourceProfile:RESOURCE_PROFILE})
  reportStage('configure')
  const configured=cached?{candidateBytes:cached.final,receipt:cached.entry.receipt,compaction:cached.entry.compaction}:await configureArchive(compiled.candidateBytes,view.settings,compact,editorNotes)
  return {baselineBytes,compiled,configured}
}

// * a scratch archive must stay extension free; a turbowarp one lists exactly the extensions its blocks use
// (tools/core/turbowarp-extensions.mjs turboWarpExtensionProblems), from the vendored copies the toolkit's allowlist pins
async function checkExtensions(archive,id,tw) {
  if(!tw) {
    const problems=scratchExtensionProblems(archive.json)
    if(problems.length)throw new Error('Scratch archive '+id+' '+problems.join(', '))
    return
  }
  const allowlist=media.TURBOWARP_EXTENSION_ALLOWLIST_V1
  for(const entry of await extensionResources())if(!allowlist.some(pin=>pin.id===entry.id&&pin.url===entry.url&&pin.scriptSha256===entry.sha256))throw new Error('Vendored extension '+entry.id+' differs from the toolkit allowlist')
  const problems=turboWarpExtensionProblems(archive.json)
  if(problems.length)throw new Error('TurboWarp archive '+id+' '+problems.join(', '))
}

// a name turbowarp's compiler reads as a number (its createConstantInput test)
const numericName=name=>name.trim()!==''&&!Number.isNaN(Number(name))
// every costume switch of a target as {menu} (an open costume menu's value) or {reporter} (the block or [type, value]
// primitive that covers the menu)
const costumeSwitches=t=>Object.values(t.blocks).filter(b=>!Array.isArray(b)&&b.opcode==='looks_switchcostumeto').map(({inputs:{COSTUME:[mode,input]}})=>
  mode===1?{menu:t.blocks[input].fields.COSTUME[0]}:{reporter:typeof input==='string'?t.blocks[input]:input})

// the compiler refills each obscured costume menu from the target's first costume name, so a shortened sprite's menus
// hold only numbers or that name, and its names stay unique & non-numeric
// * the rename is safe only while the sprite never picks or reads a costume by name, so a text literal, a join or the
// costume name reporter on one fails the build
function checkShortenedNames(archive,compactTargets) {
  for(const t of archive.json.targets.filter(t=>compactTargets.includes(t.name))) {
    const names=t.costumes.map(c=>c.name),blocks=Object.values(t.blocks).filter(b=>!Array.isArray(b))
    if(new Set(names).size!==names.length||names.some(name=>!Number.isNaN(Number(name))))throw new Error('Shortened costume names in '+t.name+' must be unique and non-numeric')
    for(const block of blocks.filter(b=>b.opcode==='looks_costume')) {
      const field=block.fields.COSTUME[0]
      if(!(typeof field==='number'||field!==''&&!Number.isNaN(Number(field))||field===names[0]))throw new Error('Costume menu in '+t.name+' names '+field+' after its costumes were shortened')
    }
    const byName=({reporter})=>Array.isArray(reporter)?reporter[0]===10&&!numericName(String(reporter[1])):['operator_join','operator_letter_of'].includes(reporter?.opcode)
    if(costumeSwitches(t).some(byName)||blocks.some(b=>b.opcode==='looks_costumenumbername'&&b.fields.NUMBER_NAME[0]==='name'))throw new Error(t.name+' picks or reads a costume by name, but its costumes ship under shortened names')
  }
}

// * turbowarp keeps a numeric constant a string, project-wide, when it equals a costume or sound name, & a string that
// reaches a costume switch is looked up by name first. so only engine/presentation/stage.py NUMERIC_COSTUME_TARGETS hold
// numeric names, they switch by arithmetic alone, & no open costume menu holds a number that names a costume there
const ARITHMETIC=new Set(['operator_add','operator_subtract','operator_multiply','operator_divide','operator_mod','operator_round','operator_mathop'])
function checkMediaNames(archive) {
  for(const t of archive.json.targets) {
    const costumes=t.costumes.map(c=>c.name),numeric=[...costumes,...t.sounds.map(s=>s.name)].filter(numericName)
    if(numeric.length&&(!NUMERIC_COSTUME_TARGETS.includes(t.name)||t.sounds.some(s=>numericName(s.name))))throw new Error(t.name+' holds the numeric-looking media name '+numeric[0]+', which would retype that literal in every script of the project (engine/presentation/stage.py NUMERIC_COSTUME_TARGETS)')
    for(const {menu,reporter} of costumeSwitches(t)) {
      if(menu!==undefined&&numericName(String(menu))&&costumes.includes(String(menu)))throw new Error(t.name+' switches to costume '+menu+' by a menu, which names a costume there and so never reaches the number')
      if(numeric.length&&!ARITHMETIC.has(reporter?.opcode))throw new Error(t.name+' holds numeric costume names, so its costume switches must take arithmetic, never a menu, a variable or a list item')
    }
  }
}

// the tier's host caps (tools/core/tiers.mjs): a site archive's upload record & its checks against scratch.mit.edu's, or null
// for a tier w/o a project.json cap
function uploadRecord(archive,tier,acts) {
  const projectJsonBytes=Buffer.byteLength(JSON.stringify(archive.json)),host=TIERS[tier].hostLimits
  const upload=host.projectJsonSentBytes?{
    projectJsonBytes,projectJsonBytesSent:sentBytes(archive.json,projectJsonBytes),
    projectJsonWarnBytes:host.projectJsonSentWarnBytes,projectJsonLimitBytes:host.projectJsonSentBytes,
    largestAsset:archive.assets.reduce((top,a)=>a.bytes.length>top.bytes?{path:a.path,bytes:a.bytes.length}:top,{path:null,bytes:0}),
    assetLimitBytes:host.assetBytes,
  }:null
  if(upload&&upload.largestAsset.bytes>upload.assetLimitBytes)throw new Error('Scratch would refuse '+upload.largestAsset.path+' at '+upload.largestAsset.bytes+' bytes')
  // the 5 MiB project.json cap is reported, not enforced: the scratch archives are an experiment
  if(upload&&upload.projectJsonBytesSent>upload.projectJsonLimitBytes)console.warn('Scratch act '+acts.join('+')+' project.json is estimated at '+upload.projectJsonBytesSent+' bytes sent ('+upload.projectJsonBytes+' on disk), above its '+upload.projectJsonLimitBytes+' byte cap')
  else if(upload&&upload.projectJsonBytesSent>upload.projectJsonWarnBytes)console.warn('Scratch act '+acts.join('+')+' project.json sends about '+upload.projectJsonBytesSent+' bytes, above the '+upload.projectJsonWarnBytes+' budget')
  return upload
}

// the decoded bytes of the imported frames, and the texture bytes the runtime uploads for the archive's png costume
// records (tools/core/costs.mjs textureBytes)
function archiveCosts(archive,imports) {
  const decodedBytes=imports.filter(i=>i.width).reduce((n,i)=>n+i.width*i.height*4,0)
  const assetBytes=new Map(archive.assets.map(a=>[a.path,a.bytes]))
  const textures=archive.json.targets.flatMap(t=>t.costumes).reduce((n,c)=>n+textureBytes(assetBytes.get(c.md5ext),c),0)
  return {decodedBytes,textures}
}

// the build's receipt files under receiptRoot; extra maps each further receipt file to its value
async function writeReceipts(receiptRoot,{compiled,compiledSha,compiledPath,configured,tier,preserved,imports,costs,upload,extra}) {
  await save(join(receiptRoot,'source-map.json'),compiled.editor)
  await save(join(receiptRoot,'compile.json'),{sha256:compiledSha,destination:compiledPath,plan:compiled.plan})
  await save(join(receiptRoot,'settings.json'),configured.receipt)
  if(configured.compaction)await save(join(receiptRoot,'compaction.json'),configured.compaction)
  await save(join(receiptRoot,'media-imports.json'),{tier,preserved,imports,decodedImportedFrameBytes:costs.decodedBytes,textureBytes:costs.textures})
  for(const [name,value] of Object.entries(extra))await save(join(receiptRoot,name),value)
  if(upload)await save(join(receiptRoot,'upload.json'),upload)
}

// compile a composed project & write its archive, receipts & build pointer; receipts maps each extra receipt file to its value; originalMap, cloneBudget & pointerExtra ride in the
// pointer
// * a compile whose every input matches the archive's last one (tools/build/build-cache.mjs compileKey) reuses that compile's
// baseline, compiled & final archives, plan & settings receipt instead of packing, compiling & configuring again
async function finish({id,view,acts,tier,sourceRoot,baseline,definitions,imports,preserved,compactTargets,receipts,originalMap,cloneBudget,pointerExtra={}}) {
  reportStage('sources')
  const {files,targets,editorNotes}=await writeTargetSources(baseline,definitions,sourceRoot,view.settings)
  // turbowarp profiles opt into the toolkit's turbowarp extension profile (gamepad & local storage); the compiler lists an
  // extension, its url & its storage only when a block uses it, so an archive w/o those blocks keeps its bytes
  const tw=view.runtimeTarget.runtime==='turbowarp'
  const manifestOf=baselineSha=>({schemaVersion:2,baseline:{kind:'selectedProject',path:'baseline.sb3',expectedArtifactSha256:baselineSha},targets,assets:[],runtimeTargets:[view.runtimeTarget],scenarios:[],assertions:[],output:{path:zone.manifest.id+'-'+id+'.sb3'},
    ...(native?{editorSourcePath:EDITOR_SOURCE_PATH}:{}),
    ...(tw?{extensionProfile:'turbowarp-v1',extensionStorage:{localstorage:{namespace:STORAGE_NAMESPACE}}}:{})})
  // * a tier w/ a project.json cap ships the settled archive w/ its block ids shortened, the step after the settings
  const compact=Boolean(TIERS[tier].hostLimits.projectJsonSentBytes)
  const key=await compileKey({manifest:manifestOf(null),files,baseline,settings:view.settings,settingsPaths:KEYED_SOURCE_PATHS,editorNotes,toolkit,compact})
  // builds/ holds only the archive to play or upload; the compiler's pre-settings archive stays w/ its receipts
  const archivesOf=finalSha=>({baseline:join(sourceRoot,'baseline.sb3'),compiled:join(receiptRootOf(zoneRoot,finalSha.slice(0,12)),'compiled.sb3'),final:join(zoneRoot,'builds',zone.manifest.id+'-'+id+'-'+finalSha.slice(0,12)+'.sb3')})
  const cached=await readCompiled(cacheSlot,id,key,archivesOf)
  const {baselineBytes,compiled,configured}=await compileOrReuse({cached,baseline,manifestOf,files,sourceRoot,view,compact,editorNotes})
  reportStage('inspect')
  const compiledSha=sha(compiled.candidateBytes),finalSha=sha(configured.candidateBytes)
  if(!cached)compiled.editor=authoring.remapWorkspaceSourceMapV2(compiled.editor,configured.renamed??new Map(),finalSha)
  const archive=await ir.ProjectIR.fromSb3(configured.candidateBytes,{limits:ARCHIVE_LIMITS})
  // the plan names each hat by its compiled id, which a capped tier's compaction shortens w/o moving a block
  checkHatOrder(definitions,compiled.plan,compact?(await ir.ProjectIR.fromSb3(compiled.candidateBytes,{limits:ARCHIVE_LIMITS})).json:archive.json)
  checkMediaNames(archive)
  await checkExtensions(archive,id,tw)
  checkShortenedNames(archive,compactTargets)
  const upload=uploadRecord(archive,tier,acts)
  const receiptRoot=receiptRootOf(zoneRoot,finalSha.slice(0,12));await mkdir(receiptRoot,{recursive:true});await mkdir(join(zoneRoot,'builds'),{recursive:true})
  const {compiled:compiledPath,final:destination}=archivesOf(finalSha)
  if(!cached){await writeFile(compiledPath,compiled.candidateBytes);await writeFile(destination,configured.candidateBytes)}
  const costs=archiveCosts(archive,imports)
  reportStage('receipts')
  // bind the combined project's zones receipt & pointer to this archive's exact bytes & identity
  const boundReceipts=Object.hasOwn(receipts,'zones.json')
    ?{...receipts,'zones.json':{zone:zone.manifest.id,archiveId:id,profile:view.name,acts,tier,finalSha256:finalSha,...receipts['zones.json']}}
    :receipts
  const zonesReceiptSha256=Object.hasOwn(boundReceipts,'zones.json')?sha(Buffer.from(JSON.stringify(boundReceipts['zones.json'],null,2)+'\n')):null
  await writeReceipts(receiptRoot,{compiled,compiledSha,compiledPath,configured,tier,preserved,imports,costs,upload,extra:boundReceipts})
  await checkSourcesUnchanged()
  // play, observe & certify read the turbowarp pointer; a tier's page settings (its audio context rate) ride in the pointer,
  // which play's page applies, and a promotion copies them into release.json
  await writePointer(zoneRoot,id,{status:'compiled; play verification pending',profile:view.name,acts,tier,...(TIERS[tier].page?{page:TIERS[tier].page}:{}),buildRunId,toolkit,toolchain:toolchain(mp3),destination,sha256:finalSha,byteLength:configured.candidateBytes.length,compiled:{destination:compiledPath,sha256:compiledSha},sourceManifest:join(sourceRoot,'scratch-workspace.json'),sourceFiles,...(unreleased.length?{unreleasedInputs:unreleased}:{}),receiptRoot,settings:configured.receipt.settings,originalMap,clones:cloneBudget,decodedImportedFrameBytes:costs.decodedBytes,textureBytes:costs.textures,extensionURLs:archive.json.extensionURLs??{},...(upload?{upload}:{}),...(zonesReceiptSha256?{zonesReceiptSha256}:{}),...pointerExtra})
  if(!cached)await writeCompiled(cacheSlot,id,{key,baselineSha256:sha(baselineBytes),compiledSha256:compiledSha,finalSha256:finalSha,plan:compiled.plan,editor:compiled.editor,receipt:configured.receipt,...(configured.compaction?{compaction:configured.compaction}:{})})
  return {id,profile:view.name,acts,destination,sha256:finalSha,archiveBytes:configured.candidateBytes.length,targets:targets.length,importedMedia:imports.length,decodedImportedFrameBytes:costs.decodedBytes,textureBytes:costs.textures,clones:Object.fromEntries(acts.map(act=>['act'+act,cloneBudget['act'+act].total])),...(upload?{upload}:{}),costs:compiled.plan.costs}
}

// one id names everything a build writes (tools/core/archives.mjs archiveId)
const actSizes=(manifest,acts)=>Object.entries(manifest.acts).map(([act,a])=>({act:Number(act),width:a.widthChunks*128,height:a.heightChunks*128})).filter(({act})=>acts.includes(act))

async function buildProfile(archive) {
  const {view,acts,tier,standalone}=archive,id=archiveId(view,acts,tier,standalone),sourceRoot=sourceRootOf(zoneRoot,id)
  const part=await composeZone(held[0],archive,sourceRoot,join(sourceRoot,'ui'),null)
  return finish({id,view,acts,tier,sourceRoot,...part,
    receipts:{'objects.json':part.objects.metadata,'audio.json':part.audio.mapping,'owners.json':part.owners},
    originalMap:{source:zone.manifest.source,acts:actSizes(zone.manifest,acts)},cloneBudget:part.presentation.cloneBudget})
}

// the multi-zone project: each zone composed as its own archive composes it, w/ the multi opt-in (held: the costumes of
// the earlier zones' sprites it numbers by), then merged (tools/build/multi-zone.mjs, tools/build/multi_zone.py) w/ the act select's
// zone pick on top; each zone's compare map & tape preset ride in the receipts
async function buildMulti(archive) {
  const {view,acts,tier}=archive,id=archiveId(view,acts,tier),sourceRoot=sourceRootOf(zoneRoot,id),parts=[]
  for(const [i,z] of held.entries()) {
    const part=await composeZone(z,archive,sourceRoot,join(sourceRoot,'ui',heldId(z)),{index:i+1,count:held.length,zones:held.map(heldId),held:heldCostumes(parts)})
    parts.push({...part,zone:{id:heldId(z),prefix:heldPrefix(z),label:heldLabel(z),...(z.copy?{source:z.source,copy:z.copy}:{})},simulation:part.simulation.name})
  }
  // the zone select draws each zone's act cards from the start pngs its own act select shows (its presentation's menuShot)
  const picks=held.map(z=>({title:(z.copy?heldLabel(z):z.zone.manifest.name).toUpperCase(),zone:z.name}))
  const zoneSelect=await composeZoneSelect({zoneRoot:manifestRoot},{profile:archive.profile,zones:picks,uiRoot:join(sourceRoot,'ui','multi')},join(sourceRoot,'compose','multi'))
  checkReads(zoneSelect.reads,'the zone select')
  reportStage('merge')
  const merged=await mergeZones({parts,native,extra:{target:zoneSelect.target}},join(sourceRoot,'merge'))
  for(const [i,part] of parts.entries())checkNumberedCostumes(merged.baseline,part.presentation.numberedCostumes,name=>HELD_COSTUME_TARGETS.includes(name)?'prefix':null,heldLabel(held[i]))
  // each zone's imports name its own archive's sprites, so the receipt adds the zone & the sprite's name in this project
  const imports=parts.flatMap(part=>part.imports.map(entry=>({...entry,zone:part.zone.id,finalTarget:merged.renamed[part.zone.id]?.[entry.target]??entry.target})))
  await importArt(merged.baseline,merged.definitions,[zoneSelect.media],imports)
  // a zone's world clones exist only while it plays, so each act's budget is the largest zone's
  const cloneBudget=Object.fromEntries(acts.map(act=>['act'+act,{total:Math.max(...parts.map(part=>part.presentation.cloneBudget['act'+act].total))}]))
  cloneBudget.peak=Math.max(...acts.map(act=>cloneBudget['act'+act].total))
  const byZone=value=>Object.fromEntries(parts.map(part=>[part.zone.id,value(part)]))
  const compareEntries=parts.map(part=>{
    const file='compare-'+part.zone.id+'.json',value=merged.compare[part.zone.id],bytes=Buffer.from(JSON.stringify(value,null,2)+'\n')
    return {part,file,value,sha256:sha(bytes),byteLength:bytes.length}
  })
  const zones=compareEntries.map(({part,file,sha256,byteLength},i)=>({id:part.zone.id,...(part.zone.source?{source:part.zone.source}:{}),index:i+1,preset:{s3k_zone_index:i+1},compare:file,compareSha256:sha256,compareByteLength:byteLength}))
  return finish({id,view,acts,tier,sourceRoot,baseline:merged.baseline,definitions:merged.definitions,imports,preserved:parts.flatMap(part=>part.preserved),compactTargets:merged.compactTargets,
    receipts:{'objects.json':byZone(part=>part.objects.metadata),'audio.json':byZone(part=>part.audio.mapping),
      'owners.json':Object.assign({},...parts.map(part=>part.owners),merged.owners),
      'zones.json':{zones,shared:merged.shared,renamed:merged.renamed,costumes:merged.costumes},...Object.fromEntries(compareEntries.map(({file,value})=>[file,value]))},
    originalMap:{zones:held.map(z=>({id:heldId(z),source:z.zone.manifest.source,acts:actSizes(z.zone.manifest,acts)}))},cloneBudget,pointerExtra:{zones}})
}

// keep the active archive inside the shared four-core allocation
const frameWorkers=Math.min(4,availableParallelism())

// one line per archive: what it is for, where it went, its size, its texture bytes and the clone & scratch save budgets it was checked against
const megabytes=bytes=>(bytes/1e6).toFixed(1)+' MB'
{
  frames=await frameCache(frameWorkers)
  try {
    for(const archive of builds) {
      const {view,acts}=archive,result=await (multi?buildMulti:buildProfile)(archive)
      const target=result.profile==='scratch'?'scratch.mit.edu, act '+acts.join(''):(result.profile==='turbowarp'?'turbowarp':'turbowarp at the display rate, '+(view.width===480?'4:3':view.width===840?'21:9':'16:9'))+', acts '+acts.join(' + ')
      const clones=Object.entries(result.clones).map(([act,count])=>act+' '+count+'/'+BUILD_LIMITS.clones).join(', ')
      const upload=result.upload?', project.json '+megabytes(result.upload.projectJsonBytes)+' on disk, '+megabytes(result.upload.projectJsonBytesSent)+' estimated sent (warn '+megabytes(result.upload.projectJsonWarnBytes)+', limit '+megabytes(result.upload.projectJsonLimitBytes)+')':''
      console.log(result.id.padEnd(18)+' '+relative(root,result.destination)+'\n'+' '.repeat(19)+target+': '+megabytes(result.archiveBytes)+', textures '+megabytes(result.textureBytes)+', clones '+clones+upload)
    }
  }
  finally{await frames.close()}
}
