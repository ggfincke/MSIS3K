// tools/verify/case-proof.ts
// bind each passing browser scenario to its actual artifacts and complete output tree

import {lstatSync, readFileSync, readdirSync, realpathSync} from 'node:fs'
import {createRequire} from 'node:module'
import {isDeepStrictEqual} from 'node:util'
import {join, relative, resolve} from 'node:path'
import {stages} from '../../web/maps.ts'
import {toolkit} from '../core/toolkit-root.mjs'
import {digest, hashFile} from './batch.ts'
import type {ExportedSb3Info} from './scratch-browser.ts'
import {PROTOTYPE_MAPS, RECORD_LIMIT, SK_MAPS, SK_ZONES, checkSkDirectory, skRegisters} from './scratch-sk-inventory.ts'
import {
  COMPACT_ASSET_LIMIT, COMPACT_SAVE_LIMIT, SCRATCH_LIST_LIMIT, SK_FLIGHT_FIRST_TICK, SK_PLAYABLE_WAIT_STEPS,
  SK_PLAYED_MIN_MOVE, SK_PLAYED_MIN_TICKS, SK_PLAYED_PROGRESS,
  SK_BELOW_SEVEN, SK_FBZ_HANDOFF, SK_ROUTE_ARENA, SK_ROUTE_CARRY, SK_ROUTE_RING_SUBTYPE, SK_ROUTE_SEVEN, SK_TIME_OVER, carriesProgress, skRoutePassword,
  skPlayedCharacter, skPlayedInput, skPlayedSaveName, skSaveProgress, skStandaloneExit, skStockCapacity, skStockFrame, skStockFrames, skStockRestart, skWaitProgress,
  type SkSaveSample as SaveSample, type StaticArchiveSummary,
} from './scratch-types.ts'

type FileInfo = {sha256:string, bytes:number}

export async function inventory(path:string) {
  const base = resolve(path)
  if (realpathSync(base) !== base) throw Error('Expected a canonical input: '+base)
  const files:Record<string,FileInfo> = Object.create(null)
  async function visit(file:string) {
    const stat = lstatSync(file)
    if (stat.isDirectory()) {
      for (const item of readdirSync(file).sort()) await visit(join(file,item))
    } else if (stat.isFile()) {
      files[relative(base,file) || '.'] = {sha256:await hashFile(file),bytes:stat.size}
    } else throw Error('Unexpected link or special file: '+file)
  }
  await visit(base)
  if (!Object.keys(files).length) throw Error('Empty input: '+base)
  return files
}

export async function artifactDigest(path:string, exported=false) {
  const files = await inventory(path)
  if (exported) {
    const receipt = JSON.parse(readFileSync(join(path,'receipt.json'),'utf8'))
    if (receipt.format !== 'msis3-hfr-web-v1' || !receipt.files?.['play.ts'] ||
        !receipt.files['public/index.html'] || !receipt.files[receipt.archive] ||
        receipt.archive !== 'archives/'+files[receipt.archive]?.sha256+'.sb3') throw Error('Incomplete player export')
    if (Object.hasOwn(receipt.files,'receipt.json') || Object.keys(receipt.files).length+1!==Object.keys(files).length)
      throw Error('Unexpected player export files')
    for (const file of Object.keys(receipt.files)) {
      const actual = files[file], expected = receipt.files[file]
      if (!actual || actual.sha256 !== expected.sha256 || actual.bytes !== expected.bytes)
        throw Error('Changed export file: '+file)
    }
  }
  return digest(JSON.stringify(files))
}

type Binding = {archive:string, prototype:boolean, gl:string, compact?:string, manifest?:string,
  exportDir?:string, offlineHtml?:string}

const visible = Array.from({length:12},(_,i)=>i+13)
const tracks = new Set(stages.filter(stage=>stage.zone>=7).map(stage=>stage.audio))
const cues = ['miniboss','end-boss','knuckles','invincibility','final-boss','act-complete','emerald','1-up','game-over','credits']
// pin the v2 route boundaries independently of the encoder under test
const validCodes = [...[0,1,2,3].map(mode=>'JWEBJB6V-'+mode),'J2EFJB44-2','KNEBJB6S-2','KSE92B8H-0','KSE92B8H-1']
const invalidCodes = ['JWEBJB6V-1-bad-checksum','KNE92B4L-3','KSER2B7Q-1','KSE92B8H-2','KSE92B8H-3','KWE92B4K-1']
const stockPlay = ['archiveStructureValid','staticWithinLimits','noBrokenAssets','noWebGlFault',
  'peakReopened','allSavesUnderLimit','cleanBrowser']
const required:Record<string,string[]> = {
  'sk-selection':['chase-hidden','reject-stale-doomsday-selection',...visible.map(stage=>'return-focus-'+stage),
    'reject-stale-knuckles-23','reject-stale-knuckles-24',...[0,1,2,3].map(mode=>'sky-route-'+mode)],
  'sk-restart':visible.map(stage=>'act-'+stage+'-play-and-restart'),
  'sk-codes':[...[...validCodes,...invalidCodes].map(code=>'character-before-code-'+code),
    ...validCodes.map(code=>'accepted-'+code),...invalidCodes.map(code=>'reject-unchanged-'+code)],
  'sk-controls':['reduced-effects','suppress-held-on-resume','remapped-special-rearmed','remapped-gamepad-suppression'],
  'sk-handoff':['direct-exit-carry'],
  'sk-load-retry':['interrupted-archive','art-failure-before-start','offline-map-retry',
    'instrumentation:cut-archive','instrumentation:vm-and-hooks','no-placeholder-draws'],
  'sk-offline-retry':['native-retry'],
  'sk-audio':[...[...tracks,...cues].map(name=>'recording-'+name),
    ...visible.map(stage=>'stage-audio-'+stage),'audio-earned-chase','stage-audio-25'],
  'sk-stock-characters':[...stockPlay,'titleRendered','characterSelectAllFourModes','mode0LockOnAndSidekick',
    'mode1SonicAloneAndBoost','mode2TailsAndFlight','mode3KnucklesRouteAndGlide','greenFlagRestartClean'],
  'sk-stock-gameplay':[...stockPlay,'checkpointAdvancesAndRecovers','rejectsWrongIssuerAndBadChecksum',
    'acceptsLaunchBasePasswordWithSelectedMode','newStartHasThreeLivesNoEmeralds','mushroomCapBounces',
    'vineGrabsAndReleases','distinctGiantRingsAwardDistinctEmeralds','sevenEmeraldsCapNoSuperEmeralds',
    'act2PlayableAndMoves','act2SeasonsAndCustomTerrainEvents','seededFbzCarriesExactScore',
    'mhzPasswordOpensFbz','gameOverAndTimeOverEndStates'],
  'sk-stock-routes':['archive','peakReopened','everyMap','restrictions','seededHandoffs','limits','exits',
    'transfers','cleanBrowser'],
  'sk-save-reopen':['archive','cleanSaves','opticalTransfer','moved','retainedProgress','cleanBrowser'],
  'sk-editor-graph':['archiveStructureValid','charactersMountHealthy','editedGreenFlag','staticWithinLimits',
    'toolkitGraphPassed','initialMountHealthy','onlyMovedScriptChanged','savedUnderLimit','reopenedMountHealthy',
    'savedGraphExact','reopenedGraphExact','reopenedPositionPreserved','cleanBrowser'],
}

export function completeSkChecks(id:string,names:string[]) {
  const found = new Set(names)
  return required[id]?.every(name=>found.has(name)) ?? false
}

function playerEvidence(id:string, evidence:Record<string,any>) {
  if (id==='sk-restart') return !!evidence.hosting && isDeepStrictEqual(
    evidence.acts?.map((row:{act:number})=>row.act),visible)
  return evidence.campaign==='sk' && evidence.source===(id==='sk-offline-retry'?'offline':'export') &&
    evidence.seeded===(id==='sk-handoff')
}

function archiveSummary(info:StaticArchiveSummary|undefined, path:string, sha256:string) {
  return !!info && info.path===path && info.sha256===sha256 &&
    Number.isSafeInteger(info.archiveBytes) && info.archiveBytes>0 &&
    Number.isSafeInteger(info.projectJsonBytes) && info.projectJsonBytes>0 &&
    /^[a-f0-9]{64}$/.test(info.projectJsonSha256) &&
    Number.isSafeInteger(info.targetCount) && info.targetCount>0 &&
    Number.isSafeInteger(info.maxListLength?.length) && info.maxListLength.length>0 &&
    info.maxListLength.length<=SCRATCH_LIST_LIMIT &&
    info.withinSaveLimit===true && info.withinAssetLimit===true && info.withinListLimit===true &&
    isDeepStrictEqual(info.extensionProblems,[])
}

function bootHealthy(boot:Record<string,any>|undefined, targets:number, saveLimit:number) {
  return !!boot && isDeepStrictEqual(boot.brokenAssets,[]) && boot.contextLost===false && boot.glError===0 &&
    Number.isSafeInteger(boot.freshBytes) && boot.freshBytes>0 && boot.freshBytes<=saveLimit &&
    boot.targetCount===targets
}

function editorLoad(load:Record<string,any>|undefined, sha256:string, targets:number) {
  return !!load && load.sha256===sha256 && load.contextLost===false &&
    isDeepStrictEqual(load.broken,[]) && load.targets===targets
}

function reopenedSave(
  saved:ExportedSb3Info, reopened:Record<string,any>|undefined, targets:number, saveLimit:number, assetLimit:number,
  compact:Record<string,any>,
) {
  const info:StaticArchiveSummary|undefined = reopened?.info
  return !!reopened && !!info && reopened.passed===true && isDeepStrictEqual(reopened.errors,[]) &&
    reopened.sameScripts===true && reopened.sameGraphAndState===true && reopened.sameMedia===true &&
    archiveSummary(info,saved.path,saved.archiveSha256) && info.archiveBytes===saved.archiveBytes &&
    info.projectJsonBytes===saved.vmJsonBytes && info.projectJsonSha256===saved.vmJsonSha256 &&
    Number.isSafeInteger(info.largestAsset?.bytes) && info.largestAsset.bytes>=0 && info.largestAsset.bytes<assetLimit &&
    info.targetCount===targets && bootHealthy(reopened.boot,targets,saveLimit) &&
    isRecord(reopened.restart) && skStockRestart(reopened.restart,compact.clones?.['mushroom-hill/1']?.total,
      !compact.maps.includes('doomsday/1'))
}

type StockProject = {targets:Record<string,any>[]}
type SkMapSpec = {zone:string, act:number, shown:number, nextAct:number|null, modes:readonly number[], requiredEmeralds?:number}

const SK_MAP_SPECS = new Map<string,SkMapSpec>(
  SK_ZONES.flatMap(zone=>zone.maps.map(map=>[
    zone.id+'/'+map.act,
    {zone:zone.id, act:map.act, shown:map.shown, nextAct:map.nextAct, modes:map.modes, requiredEmeralds:zone.requiredEmeralds},
  ] as const)),
)

const isRecord = (value:unknown): value is Record<string,any> =>
  typeof value==='object' && value!==null && !Array.isArray(value)

function finiteNumber(value:unknown):number {
  if (typeof value==='number') return Number.isFinite(value) ? value : NaN
  if (typeof value==='string' && value.trim()!=='') {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : NaN
  }
  return NaN
}

function intField(value:unknown):number {
  const num = finiteNumber(value)
  return Number.isSafeInteger(num) ? num : NaN
}

function validSample(sample:unknown, saveLimit:number):sample is SaveSample {
  return isRecord(sample) && typeof sample.label==='string' && sample.label.length>0 &&
    Number.isSafeInteger(sample.zoneIndex) && sample.zoneIndex>=1 && sample.zoneIndex<=SK_ZONES.length &&
    [0,1,2,3].includes(sample.character) &&
    Number.isSafeInteger(sample.act) && sample.act>=1 && Number.isSafeInteger(sample.tick) && sample.tick>=0 &&
    Number.isSafeInteger(sample.transitionState) && sample.transitionState>=0 &&
    ['boot','loading','title','acts','code_character','code','options','controls','play','pause','clear','ending'].includes(sample.phase) &&
    sample.withinLimit===true && Number.isSafeInteger(sample.bytes) &&
    sample.bytes>0 && sample.bytes<=saveLimit && sample.headroom===saveLimit-sample.bytes
}

function stageList(project:StockProject, name:string):unknown[]|null {
  const stage = project.targets.find(target=>target?.isStage)
  if (!stage || !isRecord(stage.lists)) return null
  const matches = Object.values<unknown>(stage.lists).filter(row=>
    Array.isArray(row) && row[0]===name && Array.isArray(row[1])) as [string,unknown[]][]
  return matches.length===1 ? matches[0][1] : null
}

function stageField(project:StockProject, slots:Record<string,unknown>, name:string):unknown {
  const stage = project.targets.find(target=>target?.isStage)
  if (!stage || !isRecord(stage.variables)) return undefined
  const scalars = Object.values<unknown>(stage.variables).filter(row=>Array.isArray(row) && row[0]===name) as [string,unknown][]
  if (Object.hasOwn(slots,name)) {
    if (scalars.length) return undefined
    const slot = slots[name]
    if (!Array.isArray(slot) || slot.length!==3 || slot[0]!==1 ||
        !Number.isSafeInteger(slot[1]) || slot[1]<1 || slot[2]!==name) return undefined
    const regs = stageList(project,'simulation registers')
    return regs && slot[1]<=regs.length ? regs[slot[1]-1] : undefined
  }
  return scalars.length===1 ? scalars[0][1] : undefined
}

let cachedJsZip:any = null

async function readProject(path:string, bytes:number, sha256:string, targets:number,
  receipt:Record<string,any>):Promise<StockProject|null> {
  // check the embedded project without inflating media on resume
  cachedJsZip ??= createRequire(join(toolkit,'package.json'))('jszip')
  try {
    const zip = await cachedJsZip.loadAsync(readFileSync(path))
    const data:Buffer|undefined = await zip.file('project.json')?.async('nodebuffer')
    if (!data || data.length!==bytes || digest(data)!==sha256) return null
    const project:StockProject = JSON.parse(data.toString('utf8'))
    if (!Array.isArray(project?.targets) || project.targets.length!==targets) return null
    const stages = project.targets.filter(target=>target.isStage)
    if (stages.length!==1) return null
    // check the register id and order before using the receipt's slots for any source or save
    skRegisters(stages[0],receipt)
    return project
  } catch {
    return null
  }
}

// scratch stores comparison reporters as booleans, even in simulation registers
function flagField(value:unknown):number {
  return typeof value==='boolean' ? Number(value) : intField(value)
}

function playableStart(key:string, state:Record<string,unknown>) {
  if (flagField(state.pending_load)!==0 || flagField(state.s3k_transition_lock)!==0 ||
      flagField(state.s3k_ctrl_locked)!==0 || flagField(state.s3k_player_hold)!==0) return false
  if (key==='doomsday/1') return flagField(state.obj_controlled)===1 && flagField(state.obj_boss_controlled)===1 &&
    flagField(state.ddz_flight)===1 && flagField(state.ddz_fall)===0 && intField(state.obj_boss_phase)>=1
  return flagField(state.obj_controlled)===0 && flagField(state.obj_boss_controlled)===0 &&
    flagField(state.grounded)===1 && (key!=='mushroom-hill/1' || flagField(state.mhz_intro_carry)===0) &&
    (key!=='lava-reef/3' || intField(state.lrz_phase)>=1)
}

const archiveKinds = ['table archive','command archive','shared commands','shared geometry']

function loadMode(spec:SkMapSpec, phase:string) {
  if (spec.act===3) return phase==='play'
  // s3k_zone_reset restores title before prepare zone data, including earned doomsday entries
  if (phase==='title' || phase==='pause') return true
  if (phase==='code') return spec.shown===1
  return !spec.requiredEmeralds && (phase==='acts' || phase==='play')
}

function transferSample(sample:SaveSample) {
  const match = /^loading-(archive|[a-z-]+\/\d+)-(0|[1-9]\d*)-(.+)$/.exec(sample.label)
  if (!match) return false
  const [,key,index,step] = match
  if (key==='archive') {
    if (sample.phase!=='boot' || sample.act!==1 || sample.zoneIndex!==1) return false
    if (step==='restart-1' || step==='retained-buffer') return index==='0'
  } else {
    const spec = SK_MAP_SPECS.get(key)
    if (index==='0' || !spec || spec.act!==sample.act) return false
    if (step==='begin') return sample.phase==='boot' ? key==='mushroom-hill/1' : index!=='1' && loadMode(spec,sample.phase)
    if (sample.phase!=='loading') return false
    if (step==='before-clear' || step==='complete') return true
  }
  if (/^decoded-[1-9]\d*$/.test(step)) return true
  const batch = /^record-[1-9]\d*-offset-(0|[1-9]\d*)$/.exec(step)
  return !!batch && Number(batch[1])<RECORD_LIMIT && Number(batch[1])%2048===0
}

type OpticalRecord = {id:number, size:number, kind:string, start:number}

// follow watchTransfers in order. a failed optical scan retries from offset zero before decoding
function transferReader(samples:SaveSample[], compact:Record<string,any>, project:StockProject) {
  const [first,counts,commands,lengths] = routeDirectory(project)
  const records:OpticalRecord[] = compact.records
  let at = 0
  const covered = new Set<number>(), residentCode = new Set<number>()
  const take = (label:string) => {
    if (samples[at]?.label!==label) return false
    at++
    return true
  }
  const read = (prefix:string, id:number, kind:string) => {
    const record = records[id-1]
    if (!record || record.id!==id || record.kind!==kind || !Number.isSafeInteger(record.size) ||
        record.size<0 || record.size>RECORD_LIMIT || (!record.size && !kind.endsWith('geometry'))) return false
    const batch = prefix+'record-'+id+'-offset-'
    if (record.size) {
      do {
        for (let offset = 0; offset<record.size; offset+=2048) {
          if (!take(batch+offset)) return false
        }
      } while (samples[at]?.label===batch+'0')
    }
    if (kind.endsWith('geometry') && !take(prefix+'decoded-'+id)) return false
    covered.add(id)
    return true
  }
  // each flag starts a new clone. its command cache is empty even when this run saw those pages before
  const archive = (loaded:number, flag:number, retained=false) => {
    const prefix = 'loading-archive-'+loaded+'-'
    if (!take(prefix+'restart-'+flag) || (retained && !take(prefix+'retained-buffer'))) return false
    residentCode.clear()
    for (const kind of archiveKinds) {
      for (const record of records) {
        if (record.kind===kind && !read(prefix,record.id,kind)) return false
      }
    }
    return true
  }
  const map = (load:unknown, index:number) => {
    if (!isRecord(load) || !Array.isArray(load.records)) return false
    if (!first || !counts || !commands || !lengths) return false
    const pos = compact.maps.indexOf(load.key)
    const spec = SK_MAP_SPECS.get(load.key)
    const start = intField(commands[pos]), length = intField(lengths[pos])
    if (pos<0 || !spec || !load.records.length || load.records.length!==counts[pos] ||
        !(start>0 && length>0 && start+length-1<=records.length) ||
        !Number.isSafeInteger(first[pos]) || !Number.isSafeInteger(load.items) || load.items<1 ||
        load.items!==compact.lists?.mapItems?.[load.key]) return false
    const prefix = 'loading-'+load.key+'-'+(index+1)+'-'
    if (!take(prefix+'begin') || !take(prefix+'before-clear')) return false
    for (let id = start; id<start+length; id++) {
      if (records[id-1].kind!=='act commands' ||
          (!residentCode.has(id) && !read(prefix,id,'act commands'))) return false
      residentCode.add(id)
    }
    const before = at
    for (const [offset,id] of load.records.entries()) {
      if (id!==Number(first[pos])+offset || !read(prefix,id,'geometry')) return false
    }
    const batches = at-before-load.records.length
    if (!batches || batches!==load.batches || !take(prefix+'complete')) return false
    return true
  }
  // load active map prefetches the map's command pages before calling its loader
  const betweenLoads = () => {
    while (at<samples.length && !samples[at].label.startsWith('loading-')) at++
  }
  return {archive, map, take, betweenLoads, covered, position:()=>at}
}

const firstBoot = (label:string) => label.startsWith('loading-archive-0-') || label.startsWith('loading-mushroom-hill/1-1-')

// the flag sets the map and mode, but the simulation resets progress only after opening the archive
function bootState(project:StockProject, slots:Record<string,unknown>) {
  const read = (name:string) => intField(stageField(project,slots,name))
  const character = read('s3k_character'), tick = read('stage_ticks'), transition = read('s3k_transition_state')
  const progress = {lives:read('lives'),score:read('score'),emeralds:read('s3k_emeralds')}
  const matches = (sample:SaveSample) => sample.zoneIndex===1 && sample.act===1 && sample.character===character &&
    sample.tick===tick && sample.transitionState===transition
  return {character,progress,matches}
}

// runSkStockRoutes visits every handoff mode before playing the last one. each selector reloads its map
function routeSequence(maps:string[]) {
  const loads:{key:string, phase:string, mode:number, labels:string[]}[] = []
  const handoffs:string[] = []
  const enter = (key:string, mode:number, phase:string, ...labels:string[]) => {
    const previous = loads.at(-1)
    if (!previous) phase = 'boot'
    else if (SK_MAP_SPECS.get(previous.key)?.zone!==SK_MAP_SPECS.get(key)?.zone) phase = 'title'
    loads.push({key,phase,mode,labels})
  }
  for (const zone of SK_ZONES) {
    for (const map of zone.maps) {
      const key = zone.id+'/'+map.act
      if (!maps.includes(key) || map.act===3) continue
      const played = skPlayedCharacter(map.modes)
      if (map.shown===1) enter(key,played,'code','password-'+key)
      if (zone.requiredEmeralds) {
        enter(key,played,'pause','retry-'+key,'played-'+key,'ending')
        continue
      }
      const next = zone.id+'/'+map.nextAct
      const modes = SK_MAP_SPECS.get(next)?.modes.filter(mode=>mode!==played) ?? []
      for (const mode of [...modes,played]) {
        enter(key,mode,'acts','selector-'+key,...(mode===played ? ['played-'+key] : []))
        if (!map.nextAct) continue
        handoffs.push(key+'->'+map.nextAct+'/'+mode)
        const tally = zone.id==='mushroom-hill' ? ['seeded-mhz-tally-'+mode] : []
        const path = map.nextAct===2 ? 'seeded-results-' : 'seeded-private-'
        const capture = map.nextAct===3 && mode===played
        enter(next,mode,'play',...tally,path+next,...(capture ? ['played-'+next] : []))
      }
      if (map.nextAct===2) continue
      const successor = zone.successor+'/1'
      if (zone.terminalModes.includes(played) || zone.id==='death-egg') loads.at(-1)!.labels.push('ending')
      else if (maps.includes(successor)) enter(successor,played,'title','exit-'+successor)
    }
  }
  // runLateRoutes starts each alternate exit from an unobserved act 2 selector
  if (maps.includes('doomsday/1')) {
    enter('lava-reef/2',3,'title')
    enter('hidden-palace/1',3,'title','arena-skip-hidden-palace/1')
    for (const mode of [0,1,2]) {
      enter('death-egg/2',mode,'title')
      enter('death-egg/3',mode,'play','seven-death-egg/3',...(mode===2 ? ['ending'] : []))
      if (mode!==2) enter('doomsday/1',mode,'title','seven-exit-doomsday/1')
    }
  }
  return {loads,handoffs}
}

function routeRestrictions(result:Record<string,any>, maps:string[], held:typeof SK_ZONES) {
  const prototype = !maps.includes('doomsday/1')
  const menus = [0,1,2,3].map(mode=>held.flatMap((zone,i)=>{
    const present = zone.maps.filter(map=>maps.includes(zone.id+'/'+map.act))
    const visible = (prototype && zone.id==='sky-sanctuary') ||
      (present.some(map=>map.selectable) && present.some(map=>map.modes.includes(mode)))
    return visible ? [i+1] : []
  }))
  if (!isDeepStrictEqual(result.menus,menus) || !Array.isArray(result.rejected)) return false
  if (prototype) return result.rejected.length===0
  const egg = skRoutePassword(held[6]).code, chase = skRoutePassword(held[7]).code
  const attempts = [[3,egg],[2,chase],[3,chase],[0,SK_BELOW_SEVEN.code],[1,SK_BELOW_SEVEN.code]] as const
  return result.rejected.length===attempts.length && attempts.every(([mode,code],i)=>{
    const row = result.rejected[i], state = row?.state
    return row?.mode===mode && row.code===code && state?.mode==='code' &&
      intField(state.s3k_character)===mode && intField(state.s3k_zone_index)===1 &&
      intField(state.s3k_code_ok)===0 && intField(state.s3k_code_shake)>0 && intField(state.s3k_ddz_entry)===0
  })
}

function matchesObservation(state:unknown, sample:SaveSample) {
  return isRecord(state) && state.mode===sample.phase && intField(state.s3k_zone_index)===sample.zoneIndex &&
    intField(state.s3k_act)===sample.act && intField(state.s3k_character)===sample.character &&
    intField(state.stage_ticks)===sample.tick && intField(state.s3k_transition_state)===sample.transitionState
}

function routeProgress(path:string, state:Record<string,unknown>, zone:typeof SK_ZONES[number]) {
  if (path==='selector' || path==='password' || path==='retry') {
    const code = path==='selector' ? undefined : skRoutePassword(zone)
    const score = code?.flooredScore ?? 0
    return state.s3k_code==='' && intField(state.s3k_zone_emerald)===0 &&
      intField(state.lives)===(code?.lives ?? 3)-Number(path==='retry') && intField(state.score)===score &&
      intField(state.s3k_next_life)===(Math.floor(score/50000)+1)*50000 &&
      intField(state.s3k_emeralds)===(code?.emeralds ?? 0) && intField(state.s3k_emerald_count)===(code?.emeraldCount ?? 0)
  }
  if (!['seeded-results','seeded-private','seven'].includes(path)) return true
  const seed = path==='seven' ? SK_ROUTE_SEVEN : SK_ROUTE_CARRY
  if (!Object.entries(seed).every(([name,value])=>intField(state[name])===value)) return false
  if (path==='seeded-results') {
    const relabel = ['mushroom-hill','lava-reef','death-egg'].includes(zone.id)
    return intField(state.s3k_saved_act)===2 && intField(state.s3k_dead)===0 &&
      (!relabel || intField(state.s3k_act_shown)===2)
  }
  const {s3k_timer_ticks:start,...arena} = SK_ROUTE_ARENA
  const saved = intField(state.s3k_saved_timer), live = intField(state.s3k_timer_ticks)
  return Object.entries(arena).every(([name,value])=>intField(state[name])===value) &&
    intField(state.s3k_saved_act)===3 && intField(state.s3k_act_shown)===2 &&
    start<=saved && saved<=live && live<=SK_TIME_OVER && live-start<=intField(state.stage_ticks)
}

// stock advances at most two simulation ticks per step during each 12,000-step route wait
const ROUTE_WAIT_TICKS = 2*12_000

// the private map inherits the act clock. only ticks elapsed since the seed can advance its timer
function handoffProgress(entry:Record<string,any>, diagnostic:unknown, ring:number, prior:SaveSample|undefined,
  loader:SaveSample|undefined, priorState:Record<string,any>|undefined) {
  if (!isRecord(diagnostic) || diagnostic.key!==entry.key || diagnostic.mode!==entry.mode ||
      diagnostic.seeded!==true || !isRecord(diagnostic.before) || !isRecord(diagnostic.after)) return false
  const {before,after} = diagnostic
  if (![before,after].every(row=>Array.isArray(row.collected) && row.collected.length===1 &&
      intField(row.collected[0])===ring)) return false
  const fields = Object.keys(SK_ROUTE_CARRY)
  if (entry.path!=='seeded-results') {
    const start = intField(before.stage_ticks)
    const end = intField(entry.state.stage_ticks)
    // wait for the map request, then for the clones and the first ready map snapshot
    if (!loader || loader.tick<start || loader.tick-start>ROUTE_WAIT_TICKS ||
        end<loader.tick || end-loader.tick>2*ROUTE_WAIT_TICKS) return false
    const previousTimer = intField(before.s3k_saved_timer)
    // selector and played saves leave the VM stopped until the seed. late seven-emerald runs start separately
    if (entry.path==='seven' && start>2+ROUTE_WAIT_TICKS) return false
    if (entry.path==='seeded-private' && (prior?.tick!==start || prior.act!==2 ||
        previousTimer!==intField(priorState?.s3k_saved_timer) ||
        prior.zoneIndex!==intField(entry.state.s3k_zone_index) || prior.character!==entry.mode)) return false
    // s3k_enter_map saves the checkpoint on the loader tick. the hud can pause on either side
    const timer = SK_ROUTE_ARENA.s3k_timer_ticks
    const saved = intField(entry.state.s3k_saved_timer), live = intField(entry.state.s3k_timer_ticks)
    if (!(previousTimer>=0 && previousTimer<=Math.min(start,SK_TIME_OVER) && start>=2 &&
        intField(before.s3k_timer_ticks)===timer && saved-timer<=loader.tick-start && live-saved<=end-loader.tick &&
        intField(after.stage_ticks)===end && intField(after.s3k_timer_ticks)===live &&
        intField(after.s3k_saved_timer)===saved)) return false
    fields.push('rings','s3k_life_flags','s3k_zone_emerald')
  }
  return fields.every(name=>intField(before[name])===intField(entry.state[name]) &&
    intField(after[name])===intField(entry.state[name]))
}

// none of the terminal maps award emeralds between the observed entry and the ending
function endingExit(exit:unknown, sample:SaveSample, entry:Record<string,any>|undefined, chase:boolean, prior:unknown) {
  if (!isRecord(exit) || Object.hasOwn(exit,'from') || !matchesObservation(exit.state,sample) ||
      !isRecord(exit.returned) || !isRecord(prior)) return false
  const {state,returned} = exit
  const ticks = intField(state.s3k_ending_ticks)
  // ending_tick returns to title on tick 4980. the prototype omits the chase register
  if (!(ticks>=0 && ticks<4980) || ![state,returned].every(row=>
    intField(row.s3k_over)===0 && intField(row.pending_load)===0 &&
    intField(row.s3k_transition_state)===0 && intField(row.s3k_transition_lock)===0 &&
    ['s3k_ddz_entry','s3k_ddz_active'].every(key=>chase ? intField(row[key])===0 : row[key]===undefined))) return false
  const emeralds = intField(state.s3k_emeralds)
  const lives = intField(state.lives), score = intField(state.score)
  return lives>=1 && lives<=99 && score>=0 && score<=9999990 &&
    lives===intField(prior.lives) && score===intField(prior.score) &&
    emeralds===intField(entry?.state?.s3k_emeralds) && emeralds===intField(prior.s3k_emeralds) &&
    ['lives','score'].every(name=>intField(state[name])===intField(returned[name])) &&
    intField(state.s3k_emerald_count)===intField(entry?.state?.s3k_emerald_count) &&
    intField(state.s3k_emerald_count)===intField(prior.s3k_emerald_count) &&
    state.s3k_code==='' && intField(state.s3k_ending_character)===sample.character &&
    emeralds>=0 && emeralds<=127 && intField(state.s3k_ending_complete)===Number(emeralds===127) &&
    returned.mode==='title' && intField(returned.title_row)===1 && returned.s3k_code==='' &&
    intField(returned.s3k_zone_index)===sample.zoneIndex &&
    intField(returned.s3k_act)===sample.act && intField(returned.stage_ticks)===sample.tick &&
    ['s3k_ending_ticks','s3k_ending_character','s3k_ending_complete']
      .every(name=>returned[name]===0 || returned[name]==='0') &&
    intField(returned.s3k_emeralds)===emeralds && intField(returned.s3k_emerald_count)===intField(state.s3k_emerald_count) &&
    intField(returned.s3k_character)===sample.character
}

function carriedExit(exit:unknown, entry:Record<string,any>, held:typeof SK_ZONES, prior:SaveSample|undefined, maps:string[]) {
  if (!isRecord(exit) || !isRecord(exit.before) || exit.path!==entry.path || exit.mode!==entry.mode ||
      exit.seeded!==true || !isDeepStrictEqual(exit.next,entry.state)) return false
  const from = held.find(zone=>zone.successor+'/1'===entry.key)
  const act = from?.maps.findLast(map=>map.modes.includes(entry.mode))?.act
  if (!from || !act || exit.from!==from.id || exit.before.mode!=='play' ||
      intField(exit.before.s3k_zone_index)!==held.indexOf(from)+1 ||
      intField(exit.before.s3k_act)!==act || !(intField(exit.before.stage_ticks)>=2) ||
      intField(exit.before.pending_load)!==0 || intField(exit.before.sk_resident_act)!==act ||
      intField(exit.before.sk_resident_map)!==maps.indexOf(from.id+'/'+act)+1 ||
      (entry.path==='arena-skip' && intField(exit.before.s3k_transition_state)!==0)) return false
  // the late selector goes straight from its confirm tap and waitMap to the exit snapshot
  if (entry.path==='arena-skip') {
    if (intField(exit.before.stage_ticks)>2+ROUTE_WAIT_TICKS) return false
  } else if (!prior || !matchesObservation(exit.before,prior)) return false
  const progress = from.id==='death-egg' ? SK_ROUTE_SEVEN : SK_ROUTE_CARRY
  return carriesProgress(exit.before,exit.next,{...progress,s3k_character:entry.mode})
}

// waitPlayable takes no simulation steps when the observation already shows free control
function matchesPlayedStart(key:string, observed:Record<string,unknown>, before:unknown, driven?:unknown) {
  if (!isRecord(before)) return false
  const tick = intField(observed.stage_ticks), start = intField(before.stage_ticks)
  // missing or malformed fields cannot establish that the player had to wait
  const fields = ['pending_load','s3k_transition_lock','s3k_ctrl_locked','s3k_player_hold','s3k_dead',
    's3k_over','s3k_transition_state','obj_controlled','obj_boss_controlled']
  if (key==='doomsday/1') fields.push('ddz_flight','ddz_fall')
  else fields.push('grounded')
  if (key==='mushroom-hill/1') fields.push('mhz_intro_carry')
  if (key==='lava-reef/3' && !Number.isFinite(intField(observed.lrz_phase))) return false
  if (key==='doomsday/1') {
    const phase = intField(observed.obj_boss_phase)
    if (!Number.isFinite(phase) || start<SK_FLIGHT_FIRST_TICK ||
        tick<SK_FLIGHT_FIRST_TICK && (phase!==0 || flagField(observed.ddz_flight)!==0)) return false
  }
  if (fields.some(name=>!Number.isFinite(flagField(observed[name]))) ||
      key==='death-egg/1' && !Number.isFinite(finiteNumber(observed.ground_speed))) return false
  const ready = playableStart(key,observed) && flagField(observed.s3k_dead)===0 &&
    flagField(observed.s3k_over)===0 && flagField(observed.s3k_transition_state)===0 &&
    (key!=='death-egg/1' || finiteNumber(observed.ground_speed)===0)
  if (ready) return isDeepStrictEqual(observed,before)
  // a last-step sandopolis jump cannot release the buried player within the tap's four ticks
  return start>tick && start-tick<=2*SK_PLAYABLE_WAIT_STEPS &&
    skWaitProgress(observed,before,key==='doomsday/1',isRecord(driven) ? driven : undefined)
}

// observe takes a snapshot of the resident map before recording the corresponding sample
function routeEntries(result:Record<string,any>, compact:Record<string,any>, samples:SaveSample[], played:Record<string,any>) {
  const maps:string[] = compact.maps
  const {entries,visited,exits,diagnostics} = result
  const held = SK_ZONES.filter(zone=>zone.maps.some(map=>maps.includes(zone.id+'/'+map.act)))
  if (!Array.isArray(entries) || !Array.isArray(visited) || !Array.isArray(exits) ||
      !Array.isArray(diagnostics) || !routeRestrictions(result,maps,held)) return false
  // the run seeds the same mushroom hill act 1 placement across all modes and maps
  const ring = (SK_ZONES[0].issuer*256+1)*256+SK_ROUTE_RING_SUBTYPE
  let index = 0, exit = 0, handoff = 0
  let prior:SaveSample|undefined
  for (const [i,sample] of samples.entries()) {
    if (sample.label.startsWith('loading-')) continue
    const previous = prior
    prior = sample
    // the ending and the mushroom hill relabel continue the current map's simulation clock
    if (sample.label==='ending' || sample.label==='seeded-results-mushroom-hill/2') {
      if (!previous || previous.zoneIndex!==sample.zoneIndex || previous.act!==sample.act ||
          previous.character!==sample.character || sample.tick<previous.tick) return false
      // each terminal path invokes the exit once, then waits up to 300 steps for ending mode
      if (sample.label==='ending' && sample.tick-previous.tick>ROUTE_WAIT_TICKS+2*300) return false
    }
    if (sample.label==='ending') {
      const entry = entries[index-1]
      const progress = previous?.label.startsWith('played-') ? played[entry?.key]?.after : entry?.state
      if (!endingExit(exits[exit++],sample,entry,maps.includes('doomsday/1'),progress)) return false
    }
    if (sample.label.startsWith('played-')) {
      const entry = entries[index-1]
      if (!i || !entry || sample.label!=='played-'+entry.key || sample.tick-samples[i-1].tick<SK_PLAYED_MIN_TICKS ||
          !matchesPlayedStart(entry.key,entry.state,played[entry.key]?.before,played[entry.key]?.driven)) return false
      // the prototype stops at flying battery and issues a code instead of entering sandopolis
      if (sample.label==='played-flying-battery/2' && !maps.includes('sandopolis/1')) {
        const zone = held[sample.zoneIndex-1]
        if (!zone || !skStandaloneExit(exits[exit++],played['flying-battery/2']?.after,zone.issuer)) return false
      }
      continue
    }
    if (!sample.label.includes('/')) continue
    const entry = entries[index]
    const key = visited[index++]
    if (!isRecord(entry) || !isRecord(entry.state) || !maps.includes(key) || entry.key!==key ||
        typeof entry.path!=='string' || sample.label!==entry.path+'-'+key || entry.mode!==sample.character ||
        entry.seeded!==!['password','selector','retry'].includes(entry.path)) return false
    const state = entry.state
    const zone = held[sample.zoneIndex-1]
    const bound = compact.clones?.[key]?.total
    const page = compact.bytecode?.pages?.[key]
    if (!skStockFrame(entry.frame) || !Number.isSafeInteger(bound) || bound>300 ||
        !Number.isSafeInteger(entry.clones) || entry.clones<1 || entry.clones>bound ||
        !Array.isArray(page) || entry.pc!==page[0] || entry.length!==page[1] ||
        entry.dictionarySize!==compact.bytecode.dictionaryEntries) return false
    if (!zone || !routeProgress(entry.path,state,zone)) return false
    if (['seeded-results','seeded-private','seven'].includes(entry.path)) {
      const from = entries[index-2]
      const priorState = previous?.label.startsWith('played-') ? played[from?.key]?.after : from?.state
      if (!handoffProgress(entry,diagnostics[handoff++],ring,previous,samples[i-1],priorState)) return false
    }
    if (!matchesObservation(state,sample) || sample.tick<2 || intField(state.pending_load)!==0 ||
        intField(state.sk_resident_map)!==maps.indexOf(key)+1 || intField(state.sk_resident_act)!==sample.act) return false
    if (key==='doomsday/1' && (intField(state.s3k_ddz_entry)!==0 || intField(state.s3k_ddz_active)!==1 ||
        intField(state.s3k_emeralds)!==127)) return false
    if (['exit','arena-skip','seven-exit'].includes(entry.path) && !carriedExit(exits[exit++],entry,held,previous,maps)) return false
  }
  return index===visited.length && index===entries.length && exit===exits.length && handoff===diagnostics.length
}

function validProgress(progress:unknown) {
  return isRecord(progress) && Number.isSafeInteger(progress.lives) && progress.lives>=1 && progress.lives<=99 &&
    Number.isSafeInteger(progress.score) && progress.score>=0 && progress.score<=9999990 &&
    Number.isSafeInteger(progress.emeralds) && progress.emeralds>=0 && progress.emeralds<=127
}

// results load under the tally, act switch, fade or unlocked swap. private arenas clear the transition first
const PLAY_LOAD_STATE = new Map([
  ['mushroom-hill/2',2], ['flying-battery/2',3], ['sandopolis/2',7], ['lava-reef/2',0],
  ['death-egg/2',3], ['lava-reef/3',0], ['death-egg/3',0],
])

function routeLoadProgress(
  expected:ReturnType<typeof routeSequence>['loads'][number], progress:unknown, start:SaveSample,
  previous:string[]|undefined, played:Record<string,any>, prior:SaveSample|undefined,
) {
  const {phase,key} = expected
  let {labels} = expected
  if (start.phase!==phase) return false
  // a remote zone resets its clocks before preparing the new map
  if (phase==='title' && (start.tick!==0 || start.transitionState!==0)) return false
  // local selectors, passwords and retries pause the prior map before begin_stage resets its clock
  // enter is held for one stock step. waiting for pause cannot add more play frames after release
  if ((phase==='acts' || phase==='code' || phase==='pause') && (!prior || prior.zoneIndex!==start.zoneIndex ||
      start.transitionState!==0 || start.tick<prior.tick || start.tick-prior.tick>2)) return false
  if (phase==='play') {
    if (!prior || prior.zoneIndex!==start.zoneIndex || start.transitionState!==PLAY_LOAD_STATE.get(key)) return false
    // late seven-emerald runs have no selector observation. waitMap precedes the private-map request
    const late = !previous?.length
    const first = late ? 2 : prior.tick
    const steps = 12_000 + (late ? 12_000 : key==='mushroom-hill/2' ? 2_000 : 0)
    if (start.tick<first || start.tick-first>2*steps) return false
  }
  // the opening password uses the green flag's resident map, before the code has been entered
  if (phase==='boot') return true
  const retry = labels.includes('retry-'+key)
  if (retry || labels.includes('password-'+key)) {
    const zone = SK_ZONES.find(zone=>zone.id===SK_MAP_SPECS.get(key)?.zone)
    if (!zone) return false
    const {lives,flooredScore:score,emeralds} = skRoutePassword(zone)
    return isDeepStrictEqual(progress,{lives:lives-Number(retry),score,emeralds})
  }
  // a local selection runs newGame before the loader. remote entries prepare the page first
  if (phase==='acts') return isDeepStrictEqual(progress,{lives:3,score:0,emeralds:0})
  // late selectors load before resetting the previous ending or seeded exit
  if (!labels.length) {
    if (phase!=='title' || !previous?.length) return false
    if (previous.includes('ending')) return matchesProgress(progress,played['doomsday/1']?.after)
    labels = previous
  }
  const seven = labels.some(label=>label.startsWith('seven-'))
  if (!seven && !labels.some(label=>/^(seeded-results|seeded-private|exit|arena-skip)-/.test(label))) return false
  const {lives,score,s3k_emeralds:emeralds} = seven ? SK_ROUTE_SEVEN : SK_ROUTE_CARRY
  return isDeepStrictEqual(progress,{lives,score,emeralds})
}

// crossActs waits for the clones and waitMap. only mushroom hill observes the tally before the relabel
function actSwapClock(key:string, samples:SaveSample[], begin:number, resident:number) {
  const prior = samples[begin-1], loader = samples[begin], first = samples[resident]
  if (!prior || !first) return false
  if (key==='mushroom-hill/2') {
    const entry = samples[resident+1]
    // the loader and tally share one wait after waitFreePlay
    return first.tick>=loader.tick && first.tick-loader.tick<=ROUTE_WAIT_TICKS &&
      first.tick-prior.tick<=2*2_000+ROUTE_WAIT_TICKS &&
      !!entry && entry.tick>=first.tick && entry.tick-first.tick<=2*300+2*ROUTE_WAIT_TICKS
  }
  // lava reef shifts the live stage. the other three restart their clock after loading
  const elapsed = key==='lava-reef/2' ? first.tick-loader.tick : first.tick
  return elapsed>=0 && loader.tick-prior.tick+elapsed<=2*ROUTE_WAIT_TICKS
}

function loaderCoverage(
  result:Record<string,any>, compact:Record<string,any>, project:StockProject, limit:number, restart=false,
  slots:Record<string,unknown>={}, played:Record<string,any>={},
) {
  const {loads,samples} = result
  const records:OpticalRecord[] = compact.records
  if (!Array.isArray(loads) || !Array.isArray(records) || !Array.isArray(samples) ||
      !records.every((row,i)=>row?.id===i+1)) return false
  const zones = stageList(project,'pack zones')
  const initial = bootState(project,slots)
  if (!isDeepStrictEqual(loads[0]?.progress,initial.progress)) return false
  if (!zones || !samples.every(sample=>{
    if (!validSample(sample,limit)) return false
    const key = zones[sample.zoneIndex-1]+'/'+sample.act
    if (!compact.maps.includes(key) || !SK_MAP_SPECS.get(key)?.modes.includes(sample.character)) return false
    if (!restart && !sample.label.startsWith('loading-')) return routeObservation(sample.label) && peakIdentity(sample,project,slots)
    if (!transferSample(sample)) return false
    if (firstBoot(sample.label)) return initial.matches(sample)
    return sample.phase!=='boot'
  })) return false
  const route = restart ? null : routeSequence(compact.maps)
  if (route && (loads.length!==route.loads.length || !isDeepStrictEqual(result.seededHandoffs,route.handoffs) ||
      !routeEntries(result,compact,samples,played))) return false
  const reader = transferReader(samples,compact,project)
  if (!reader.archive(0,1,restart && !!stageList(project,'level page buffer')?.length)) return false
  const seen = new Set<string>()
  for (const [index,load] of loads.entries()) {
    const begin = reader.position()
    if (!reader.map(load,index) || (index>0 && !validProgress(load.progress)) ||
        ((index===0 || restart) && load.key!==compact.maps[0])) return false
    const spec = SK_MAP_SPECS.get(load.key)!
    // switching pages changes neither the simulation clock nor the selected player and map
    for (let i=begin;i<reader.position();i++) {
      const sample = samples[i]
      if (zones[sample.zoneIndex-1]!==spec.zone || !sameTransfer(samples[begin],sample)) return false
    }
    // the opening password consumes the map prepared by the green flag, before any selector reload
    const resident = reader.position()
    reader.betweenLoads()
    const expected = route?.loads[index]
    if (expected?.phase==='play' && spec.act===2 && !actSwapClock(load.key,samples,begin,resident)) return false
    if (expected && (load.key!==expected.key ||
        !routeLoadProgress(expected,load.progress,samples[begin],route?.loads[index-1]?.labels,played,samples[begin-1]) ||
        (index>0 && samples[begin].character!==expected.mode) || reader.position()-resident!==expected.labels.length)) return false
    for (let i=resident;i<reader.position();i++) {
      const sample = samples[i]
      if (!expected || sample.label!==expected.labels[i-resident] || sample.character!==expected.mode ||
          sample.zoneIndex!==samples[begin].zoneIndex || sample.act!==spec.act) return false
    }
    seen.add(load.key)
  }
  return seen.size===(restart ? 1 : compact.maps.length) && reader.position()===samples.length &&
    reader.covered.size===result.records && (restart || result.records===records.length)
}

function routeDirectory(project:StockProject) {
  return ['pack first records','pack record counts','pack command records','pack command counts']
    .map(name=>stageList(project,name))
}

const savedFields = ['mode','s3k_zone_index','s3k_act','s3k_character','stage_ticks','s3k_transition_state','lives','score','s3k_emeralds',
  's3k_next_life','s3k_life_flags','s3k_saved_timer']

function retainedState(project:StockProject, slots:Record<string,unknown>, retained:Record<string,any>) {
  return savedFields.every(name=>{
    const value = stageField(project,slots,name)
    return value!==undefined && value===retained[name]
  })
}

function bootProgress(source:StockProject, slots:Record<string,unknown>, retained:Record<string,any>) {
  return savedFields.every(name=>['mode','s3k_zone_index','s3k_act'].includes(name) ||
    retained[name]===stageField(source,slots,name))
}

function idleCursor(project:StockProject, slots:Record<string,unknown>) {
  return stageList(project,'level page buffer')?.length===0 &&
    ['level page number','packed byte start','packed byte count'].every(name=>intField(stageField(project,slots,name))===0)
}

function freshStage(project:StockProject, source:StockProject) {
  const stage = project.targets.find(target=>target.isStage)
  const initial = source.targets.find(target=>target.isStage)
  return !!stage && !!initial && isDeepStrictEqual(stage.variables,initial.variables) &&
    isDeepStrictEqual(stage.lists,initial.lists)
}

// each reopen starts a new game in mushroom hill, including when the saved page was mid-transfer
function verifyRestart(restart:unknown, compact:Record<string,any>, project:StockProject, limit:number,
  slots:Record<string,unknown>) {
  if (!isRecord(restart) || restart.bytes>limit || !loaderCoverage(restart,compact,project,limit,true,slots) ||
      !isRecord(restart.retained) || !retainedState(project,slots,restart.retained) ||
      stageField(project,slots,'s3k_ddz_entry')!==restart.retained.s3k_ddz_entry) return false
  const samples:SaveSample[] = restart.samples
  const tick = intField(restart.retained.stage_ticks), transition = intField(restart.retained.s3k_transition_state)
  if (samples.some(sample=>sample.tick!==tick || sample.transitionState!==transition)) return false
  const peak = samples.reduce((best,current)=>current.bytes>best.bytes ? current : best)
  return isDeepStrictEqual(peak,restart.transferPeak)
}

function routeObservation(label:string) {
  return label.includes('/') || label==='ending' || label.startsWith('seeded-mhz-tally-')
}


// runSkStockRoutes probes every handoff mode, then takes the normal exit in the played mode
function routeSample(label:string, key:string, spec:SkMapSpec, character:number) {
  const played = character===skPlayedCharacter(spec.modes)
  if (label==='played-'+key) return played
  if (label==='password-'+key) return played && spec.shown===1
  if (label==='retry-'+key) return played && key==='doomsday/1'
  if (label==='selector-'+key) {
    const next = SK_MAP_SPECS.get(spec.zone+'/'+spec.nextAct)
    return !spec.requiredEmeralds && spec.act!==3 && (played || !!next?.modes.includes(character))
  }
  if (label==='seeded-results-'+key) return spec.act===2 && SK_MAP_SPECS.get(spec.zone+'/1')?.nextAct===2
  if (label==='seeded-private-'+key) return spec.act===3
  if (label==='seven-'+key) return key==='death-egg/3'
  if (label==='seven-exit-'+key) return key==='doomsday/1'
  if (label==='arena-skip-'+key) return key==='hidden-palace/1' && character===3
  return label==='exit-'+key && played && spec.act===1 && !spec.requiredEmeralds && spec.zone!=='mushroom-hill'
}

const characterObservations = ['mode0-sonic-tails','mode1-sonic','mode2-tails','mode3-knuckles','post-restart']

// a repeated green flag resets the map before it resets the previously selected character
function peakIdentity(peak:SaveSample, source:StockProject, slots:Record<string,unknown>) {
  const {label,phase,zoneIndex,act,character} = peak
  const zone = stageList(source,'pack zones')?.[zoneIndex-1]
  const key = zone+'/'+act
  const spec = SK_MAP_SPECS.get(key)
  if (!spec || !stageList(source,'pack acts')?.includes(key)) return false
  if (label==='fresh') return phase===stageField(source,slots,'mode') &&
    zoneIndex===intField(stageField(source,slots,'s3k_zone_index')) && act===intField(stageField(source,slots,'s3k_act')) &&
    character===intField(stageField(source,slots,'s3k_character'))
  const archive = /^loading-archive-(0|[1-9]\d*)-(.+)$/.exec(label)
  if (archive) {
    if (phase!=='boot' || key!=='mushroom-hill/1' || archive[2]==='retained-buffer') return false
    if (archive[1]==='0') return transferSample(peak) && character===intField(stageField(source,slots,'s3k_character'))
    const restart = /^restart-([1-9]\d*)$/.exec(archive[2])
    if (restart) return Number(restart[1])>1 && Number(restart[1])<=Number(archive[1])+1
    return transferSample(peak)
  }
  if (!spec.modes.includes(character)) return false
  if (label.startsWith('loading-')) {
    if (!label.startsWith('loading-'+key+'-') || !transferSample(peak)) return false
    return !label.startsWith('loading-'+key+'-1-') ||
      (key==='mushroom-hill/1' && character===intField(stageField(source,slots,'s3k_character')))
  }
  if (label==='ending') return phase==='ending' && (key==='sky-sanctuary/2' ||
    (key==='death-egg/3' && (character===1 || character===2)) || (key==='doomsday/1' && character===1))
  if (phase!=='play') return false
  if (label.includes('/')) return routeSample(label,key,spec,character)
  if (label.startsWith('seeded-mhz-tally-')) return key==='mushroom-hill/2' && peak.transitionState===2 &&
    label==='seeded-mhz-tally-'+character
  if (['seeded-mhz-to-fbz','fbz-from-code'].includes(label)) return key==='flying-battery/1' && character===1
  if (['act2-play','act2-custom-arena','after-end-states'].includes(label)) return key==='mushroom-hill/2' && character===1
  if (key!=='mushroom-hill/1') return false
  if (label==='password-lb-accepted') return character===3
  if (['post-restart','act1-cap-vine','giant-ring-hold'].includes(label)) return character===1
  return label===characterObservations[character]
}

function peakRecord(peak:SaveSample, source:StockProject, record:OpticalRecord|undefined, id:number) {
  if (record?.id!==id || (peak.label.includes('-decoded-') && !record.kind.endsWith('geometry'))) return false
  if (peak.label.startsWith('loading-archive-')) {
    return peak.phase==='boot' && archiveKinds.includes(record.kind)
  }
  const key = stageList(source,'pack zones')?.[peak.zoneIndex-1]+'/'+peak.act
  const position = stageList(source,'pack acts')?.indexOf(key) ?? -1
  if (position<0 || (record.kind!=='act commands' && record.kind!=='geometry')) return false
  const [first,counts,commands,lengths] = routeDirectory(source)
  const code = record.kind==='act commands'
  const start = intField((code ? commands : first)?.[position])
  return id>=start && id<start+intField((code ? lengths : counts)?.[position])
}

// one row per gameplay load, starting with its outgoing mode. the all-seven ring gives no hold
const gameplayLoads = [
  ['boot','password-lb-accepted'],
  ['boot','act1-cap-vine','giant-ring-hold','giant-ring-hold'],
  ['boot'],
  ['boot'], ['acts','act2-play','act2-custom-arena'], ['title','seeded-mhz-to-fbz'],
  ['boot'], ['title','fbz-from-code'],
  ['boot'], ['acts'], ['acts','after-end-states'],
]

function matchesProgress(progress:unknown, state:unknown) {
  return isRecord(progress) && isRecord(state) && progress.lives===intField(state.lives) &&
    progress.score===intField(state.score) && progress.emeralds===intField(state.s3k_emeralds)
}

// a green flag opens the archive before resetting the run. act select starts a new game before loading
function scenarioProgress(run:Record<string,any>, index:number, characters:boolean, anchor:SaveSample) {
  const progress = run.loads[index]?.progress
  if (!validProgress(progress)) return false
  if (characters) {
    if (index===2) return matchesProgress(progress,run.mode1?.after)
    // assist, flight and glide run after the movement snapshot, before the next flag
    const moved = index===1 ? run.mode0?.after : run['mode'+(index-1)]?.afterMove
    const start = intField(moved?.stage_ticks)
    return start>=2 && anchor.tick>start && anchor.transitionState===0 &&
      progress.emeralds===0 && progress.score>=intField(moved?.score)
  }
  // a same-zone retry loads before begin_stage clears the game-over clock
  if (gameplayLoads[index][0]!=='boot' && (anchor.transitionState!==0 ||
      anchor.tick!==(index===10 ? intField(run.afterGameOver?.stage_ticks) : 0))) return false
  switch (index) {
    case 1: return matchesProgress(progress,run.lbFreeState)
    case 2: return matchesProgress(progress,run.checkpointResult?.recovered)
    case 3: {
      const start = intField(run.allSevenStart?.stage_ticks)
      return start>=2 && anchor.tick>start && anchor.transitionState===0 && progress.emeralds===127
    }
    case 5:
    case 6: return run.seededHandoff?.seeded===true && run.seededHandoff.load===5 &&
      carriesProgress(run.seededHandoff.before,run.seededHandoff.after,SK_FBZ_HANDOFF) &&
      matchesProgress(progress,SK_FBZ_HANDOFF)
    case 7:
    case 8: return matchesProgress(progress,run.fbzFromCode)
    case 4:
    case 9:
    case 10: return isDeepStrictEqual(progress,{lives:3,score:0,emeralds:0})
    default: return false
  }
}

// these snapshots and save samples are taken without an intervening simulation step
function scenarioSnapshots(run:Record<string,any>):Record<string,unknown> {
  return {
    'password-lb-accepted':run.lbFreeState, 'act2-play':run.act2AfterMove, 'seeded-mhz-to-fbz':run.seededHandoff?.after,
    'fbz-from-code':run.fbzFromCode, 'after-end-states':run.afterTimeOver,
    'mode1-sonic':run.mode1?.after, 'post-restart':run.restart?.free,
  }
}

// each green flag opens the archive with the previous run's character, before the title selects another
function scenarioBoots(
  id:string, run:Record<string,any>, compact:Record<string,any>, source:StockProject, slots:Record<string,unknown>,
) {
  const {loads} = run
  const samples:SaveSample[] = run.samples
  const initial = bootState(source,slots)
  const zones = stageList(source,'pack zones')
  if (!zones || !Array.isArray(loads) || !Array.isArray(compact.records) ||
      !isDeepStrictEqual(loads[0]?.progress,initial.progress) || !initial.matches(samples[0]) ||
      !peakIdentity(samples[0],source,slots)) return false
  const characters = id==='sk-stock-characters'
  const modes = characters ? [initial.character,0,1,2,3] : [initial.character,3,1,1,1,1]
  const expected = characters ? characterObservations.map(label=>['boot',label]) : gameplayLoads
  const snapshots = scenarioSnapshots(run)
  if (loads.length!==expected.length) return false
  const reader = transferReader(samples,compact,source)
  if (!reader.take('fresh')) return false
  let flags = 0
  for (const [index,load] of loads.entries()) {
    const start = reader.position()
    const anchor = samples[start]
    if (!anchor || (index>0 && !scenarioProgress(run,index,characters,anchor))) return false
    const boot = anchor.label.startsWith('loading-archive-')
    if (boot) {
      if (anchor.character!==modes[flags] || !reader.archive(index,++flags)) return false
      // checkpoint and all-seven play continue after sampling. the other flags follow a snapshot directly
      const previous = samples[start-1]
      if (characters || ['password-lb-accepted','seeded-mhz-to-fbz','fbz-from-code'].includes(previous.label)) {
        if (anchor.tick!==previous.tick || anchor.transitionState!==previous.transitionState) return false
      } else if (flags===3) {
        if (anchor.tick<=previous.tick || anchor.transitionState!==0 ||
            anchor.tick!==intField(run.checkpointResult?.recovered?.stage_ticks)) return false
      }
    } else if (!flags) return false
    const begin = reader.position()
    if (!reader.map(load,index) || (boot && load.key!=='mushroom-hill/1') ||
        load.key!==zones[anchor.zoneIndex-1]+'/'+anchor.act) return false
    for (let i=start;i<reader.position();i++) {
      const sample = samples[i]
      if (!sameTransfer(anchor,sample) || (!index && !initial.matches(sample)) ||
          !scenarioPeak(id,sample,zones)) return false
      if (i<begin) {
        if (sample.phase!=='boot') return false
      } else if (!transferSample(sample) || (i===begin && (sample.phase==='boot')!==boot)) return false
    }
    const resident = reader.position()
    reader.betweenLoads()
    const [phase,...labels] = expected[index]
    if (samples[begin].phase!==phase || reader.position()-resident!==labels.length) return false
    for (let i=resident;i<reader.position();i++) {
      const sample = samples[i]
      if (sample.label!==labels[i-resident] || sample.zoneIndex!==anchor.zoneIndex || sample.act!==anchor.act ||
          !scenarioPeak(id,sample,zones) || !peakIdentity(sample,source,slots)) return false
      if (Object.hasOwn(snapshots,sample.label) && !matchesObservation(snapshots[sample.label],sample)) return false
      if (sample.label==='act1-cap-vine' && !(sample.tick>intField(run.freshNewStart?.stage_ticks))) return false
      if (sample.label==='act2-custom-arena' && (sample.tick<samples[i-1].tick ||
          sample.tick!==intField(run.seededHandoff?.before?.stage_ticks))) return false
      if (sample.label==='giant-ring-hold' && sample.tick<=samples[i-1].tick) return false
    }
  }
  return flags===modes.length && reader.position()===samples.length && reader.covered.size===run.records
}

function sameTransfer(start:SaveSample, sample:SaveSample) {
  return sample.zoneIndex===start.zoneIndex && sample.act===start.act && sample.character===start.character &&
    sample.tick===start.tick && sample.transitionState===start.transitionState
}

// character runs restart on the opening map. gameplay also visits act 2 and flying battery as sonic
function scenarioPeak(id:string, peak:SaveSample, zones:unknown[]) {
  if (peak.label==='fresh') return true
  const characters = id==='sk-stock-characters'
  if (!peak.label.startsWith('loading-')) {
    return !routeObservation(peak.label) && characters===(peak.label.startsWith('mode') || peak.label==='post-restart')
  }
  const key = zones[peak.zoneIndex-1]+'/'+peak.act
  if (key==='mushroom-hill/1') {
    if (!characters && peak.character===2) return false
    if (peak.label.startsWith('loading-archive-') || peak.label.endsWith('-begin')) return peak.phase==='boot'
    return peak.phase==='loading'
  }
  if (characters || peak.character!==1 || (key!=='mushroom-hill/2' && key!=='flying-battery/1')) return false
  return peak.label.endsWith('-begin') ? peak.phase===(key==='mushroom-hill/2' ? 'acts' : 'title') : peak.phase==='loading'
}

// decoding (including empty geometry) leaves the last fetch on stage until load_act clears it
function peakCursor(samples:SaveSample[], peak:SaveSample, records:OpticalRecord[]) {
  for (let i=samples.indexOf(peak);i>=0;i--) {
    const {label} = samples[i]
    if (label.endsWith('-complete')) break
    const batch = label.match(/-record-(\d+)-offset-(\d+)$/)
    if (!batch) continue
    const record = records[Number(batch[1])-1], offset = Number(batch[2])
    if (!record || !Number.isSafeInteger(record.start) || record.start<0 ||
        offset%2048!==0 || offset>=record.size) return null
    const count = Math.min(2048,record.size-offset)
    return {start:record.start+offset,count,buffer:samples[i]===peak ? count : 0}
  }
  return {start:0,count:0,buffer:0}
}

function peakProgress(peak:SaveSample, run:Record<string,any>, retained:Record<string,any>) {
  if (peak.label!=='fresh' && !firstBoot(peak.label)) {
    const emeralds = intField(retained.s3k_emeralds)
    if (!validProgress({lives:intField(retained.lives),score:intField(retained.score),emeralds}) ||
        intField(retained.s3k_emerald_count)!==emeralds.toString(2).replaceAll('0','').length) return false
  }
  const loading = /^loading-(archive|[a-z-]+\/\d+)-(\d+)-/.exec(peak.label)
  if (loading) {
    // archive labels count completed loads. map labels include the load in progress
    const index = Number(loading[2]) - Number(loading[1]!=='archive')
    const progress = run.loads[index]?.progress
    return (index===0 || validProgress(progress)) && matchesProgress(progress,retained)
  }
  if (peak.label.startsWith('seeded-mhz-tally-')) {
    return Object.entries(SK_ROUTE_CARRY).every(([name,value])=>intField(retained[name])===value)
  }
  const snapshots = scenarioSnapshots(run)
  if (Object.hasOwn(snapshots,peak.label)) {
    const state = snapshots[peak.label]
    return isRecord(state) && intField(state.s3k_emerald_count)===intField(retained.s3k_emerald_count) &&
      savedFields.every(name=>state[name]===retained[name])
  }
  // the next flag follows each character sample without another step
  const character = characterObservations.indexOf(peak.label)
  if (character>=0) return matchesProgress(run.loads[character+1]?.progress,retained)
  if (peak.label==='giant-ring-hold') {
    const holds = (run.samples as SaveSample[]).filter(sample=>sample.label===peak.label)
    const index = holds.indexOf(peak)
    const result = [run.ring1Result,run.ring2Result][index]
    return isRecord(result) && result.afterCount===index+1 && result.afterEmeralds===(index===0 ? 1 : 3) &&
      result.holdPeak>0 && result.holdPeak===intField(retained.s3k_ring_hold) &&
      intField(retained.s3k_emeralds)===result.afterEmeralds && intField(retained.s3k_emerald_count)===result.afterCount
  }
  if (peak.label!=='ending' && (!peak.label.includes('/') || peak.label.startsWith('played-'))) return true
  const ending = peak.label==='ending'
  const observations = (run.samples as SaveSample[]).filter(({label})=>ending ? label==='ending' :
    label.includes('/') && !label.startsWith('loading-') && !label.startsWith('played-'))
  const rows = ending ? run.exits.filter((exit:Record<string,any>)=>!Object.hasOwn(exit,'from')) : run.entries
  const state = rows[observations.indexOf(peak)]?.state
  return !!state && intField(state.s3k_emerald_count)===intField(retained.s3k_emerald_count) &&
    savedFields.every(name=>state[name]===retained[name]) &&
    (!ending || endingFields.every(name=>state[name]===retained[name]))
}

const endingFields = ['s3k_ending_ticks','s3k_ending_character','s3k_ending_complete']

function peakState(
  {peak,run}:{peak:SaveSample,run:Record<string,any>}, project:StockProject, retained:unknown,
  slots:Record<string,unknown>, records:OpticalRecord[],
  source:StockProject,
) {
  if (!peakIdentity(peak,source,slots)) return false
  const page = peak.label.match(/-(?:record|decoded)-(\d+)(?:-offset-\d+)?$/)
  if (page && !peakRecord(peak,source,records[Number(page[1])-1],Number(page[1]))) return false
  const cursor = peakCursor(run.samples,peak,records)
  if (!cursor || intField(stageField(project,slots,'level page number'))!==0 ||
      intField(stageField(project,slots,'packed byte start'))!==cursor.start ||
      intField(stageField(project,slots,'packed byte count'))!==cursor.count ||
      stageList(project,'level page buffer')?.length!==cursor.buffer || !isRecord(retained)) return false
  if (peak.label==='fresh' && (!freshStage(project,source) || !retainedState(source,slots,retained))) return false
  if (firstBoot(peak.label) && (!bootState(source,slots).matches(peak) || !bootProgress(source,slots,retained))) return false
  if (!peakProgress(peak,run,retained)) return false
  if (stageField(project,slots,'s3k_emerald_count')!==retained.s3k_emerald_count ||
      (peak.label==='giant-ring-hold' && stageField(project,slots,'s3k_ring_hold')!==retained.s3k_ring_hold)) return false
  if (peak.label==='ending' && !endingFields.every(name=>stageField(project,slots,name)===retained[name])) return false
  if (peak.label.startsWith('seeded-mhz-tally-') &&
      intField(stageField(project,slots,'s3k_emerald_count'))!==SK_ROUTE_CARRY.s3k_emerald_count) return false
  const matches = (get:(field:string)=>unknown) => get('mode')===peak.phase &&
    intField(get('s3k_zone_index'))===peak.zoneIndex && intField(get('s3k_character'))===peak.character &&
    intField(get('s3k_act'))===peak.act && intField(get('stage_ticks'))===peak.tick &&
    intField(get('s3k_transition_state'))===peak.transitionState
  return matches(name=>stageField(project,slots,name)) && matches(name=>retained[name])
}

async function verifySkRouteSaves(
  row:Record<string,any>, binding:Binding, sourceInfo:StaticArchiveSummary, receipt:Record<string,any>,
  readSave:(phase:string, saved:ExportedSb3Info|undefined)=>Promise<StockProject|null>,
):Promise<boolean> {
  const {evidence} = row
  const expectedMaps = binding.prototype ? PROTOTYPE_MAPS : SK_MAPS
  const expectedHeld = [...new Set(expectedMaps.map(key=>key.split('/')[0]))]
  const slots = receipt.compiled?.slots
  if (evidence.prototype!==binding.prototype || !isRecord(slots) ||
      !isDeepStrictEqual(receipt.metrics?.compaction?.maps,expectedMaps) ||
      row.checks?.sustainedPlay!==true || row.checks?.mapSavesReopened!==true) return false
  const samples:unknown = evidence.result?.samples
  if (!Array.isArray(samples) || !samples.length || !samples.every(sample=>validSample(sample,row.saveLimit))) return false
  const visited:unknown = evidence.result?.visited
  if (!Array.isArray(visited) || !expectedMaps.every(key=>visited.includes(key)) ||
      new Set(visited).size!==expectedMaps.length) return false
  const peak = samples.reduce((best,current)=>current.bytes>best.bytes ? current : best)
  const {saved:peakSaved, reopened:peakReopened, ...peakSample} = evidence.peakSave ?? {}
  const compact = receipt.metrics.compaction
  const cloneBound = Math.max(...expectedMaps.map(key=>compact.clones?.[key]?.total))
  if (evidence.result.contextLost!==false || !skStockCapacity(evidence.result.capacity,cloneBound)) return false
  if (evidence.result?.peakLabel!==peak.label || !isDeepStrictEqual(peakSample,peak) ||
      peakSaved?.vmJsonBytes!==peak.bytes ||
      peakSaved.archiveSha256===row.archiveSha256 || peakSaved.zipJsonSha256===sourceInfo.projectJsonSha256 ||
      !reopenedSave(peakSaved,peakReopened,sourceInfo.targetCount,row.saveLimit,row.assetLimit,compact)) return false
  const source = await readProject(row.archive,sourceInfo.projectJsonBytes,sourceInfo.projectJsonSha256,sourceInfo.targetCount,receipt)
  const playedSaves = evidence.playedSaves
  if (!isRecord(playedSaves) || !isDeepStrictEqual(Object.keys(playedSaves).toSorted(),expectedMaps.toSorted()))
    return false
  if (!source) return false
  checkSkDirectory(source,receipt.metrics,sourceInfo,expectedMaps)
  if (!loaderCoverage(evidence.result,compact,source,row.saveLimit,false,slots,playedSaves)) return false
  const directory = routeDirectory(source)
  const peakProject = await readSave('peak',peakSaved)
  if (!peakProject || !isDeepStrictEqual(routeDirectory(peakProject),directory) ||
      !isDeepStrictEqual(stageList(peakProject,'pack acts'),expectedMaps) ||
      !isDeepStrictEqual(stageList(peakProject,'pack zones'),expectedHeld) ||
      !verifyRestart(peakReopened.restart,compact,peakProject,row.saveLimit,slots) ||
      !peakState({peak,run:evidence.result},peakProject,peakReopened.restart.retained,slots,compact.records,source)) return false
  const seenJsonHashes = new Set<string>()
  // read and verify one played archive at a time so multiple archives are never retained in memory
  for (const [index,key] of expectedMaps.entries()) {
    const spec = SK_MAP_SPECS.get(key)
    const entry = playedSaves[key]
    if (!spec || !isRecord(entry)) return false
    const zonePos = expectedHeld.indexOf(spec.zone)+1
    const mapIndex = index+1
    if (entry.key!==key || entry.zone!==spec.zone || entry.zoneIndex!==zonePos ||
        entry.mapIndex!==mapIndex || entry.act!==spec.act ||
        entry.mode!==skPlayedCharacter(spec.modes)) return false
    const matches = samples.filter(sample=>sample.label==='played-'+key)
    if (matches.length!==1 || !isDeepStrictEqual(entry.sample,matches[0]) ||
        entry.sample.zoneIndex!==zonePos || entry.sample.character!==entry.mode ||
        entry.sample.phase!=='play' || entry.sample.act!==spec.act || entry.sample.transitionState!==0) return false
    const {before,after} = entry
    if (!isRecord(before) || !isRecord(after) || before.mode!=='play' || after.mode!=='play' ||
        !playableStart(key,before) || !skPlayedInput(key,before,entry.driven,after)) return false
    const beforeTick = intField(before.stage_ticks), afterTick = intField(after.stage_ticks)
    const observed = samples[samples.indexOf(matches[0])-1]
    if (!observed || beforeTick<observed.tick) return false
    const beforeX = finiteNumber(before.player_x), beforeY = finiteNumber(before.player_y)
    const afterX = finiteNumber(after.player_x), afterY = finiteNumber(after.player_y)
    const dist = Math.hypot(afterX-beforeX,afterY-beforeY)
    if (intField(before.s3k_zone_index)!==zonePos || intField(after.s3k_zone_index)!==zonePos ||
        intField(before.s3k_act)!==spec.act || intField(after.s3k_act)!==spec.act ||
        intField(before.sk_resident_map)!==mapIndex || intField(after.sk_resident_map)!==mapIndex ||
        intField(before.sk_resident_act)!==spec.act || intField(after.sk_resident_act)!==spec.act ||
        intField(before.s3k_character)!==entry.mode || intField(after.s3k_character)!==entry.mode ||
        intField(before.s3k_dead)!==0 || intField(after.s3k_dead)!==0 ||
        intField(before.s3k_over)!==0 || intField(after.s3k_over)!==0 ||
        intField(before.s3k_transition_state)!==0 || intField(after.s3k_transition_state)!==0 ||
        !Number.isSafeInteger(beforeTick) || !Number.isSafeInteger(afterTick) || beforeTick<0 ||
        afterTick<SK_PLAYED_MIN_TICKS || afterTick-beforeTick<SK_PLAYED_MIN_TICKS ||
        entry.elapsedTicks!==afterTick-beforeTick || entry.sample.tick!==afterTick ||
        !Number.isFinite(dist) || dist<SK_PLAYED_MIN_MOVE ||
        typeof entry.distance!=='number' || !Number.isFinite(entry.distance) || Math.abs(entry.distance-dist)>1e-6 ||
        !skStockFrames(entry.frameBefore,entry.frameAfter)) return false
    if (spec.requiredEmeralds && (intField(after.s3k_ddz_entry)!==0 || intField(after.s3k_ddz_active)!==1 ||
        intField(after.s3k_emeralds)!==spec.requiredEmeralds)) return false
    const saved:ExportedSb3Info|undefined = entry.saved
    if (!saved || saved.vmJsonBytes!==entry.sample.bytes ||
        (peak.label===entry.sample.label)!==(saved.zipJsonSha256===peakSaved.zipJsonSha256) ||
        saved.archiveSha256===row.archiveSha256 || saved.zipJsonSha256===sourceInfo.projectJsonSha256 ||
        seenJsonHashes.has(saved.zipJsonSha256)) return false
    seenJsonHashes.add(saved.zipJsonSha256)
    const project = await readSave(skPlayedSaveName(key),saved)
    if (!project || !reopenedSave(saved,entry.reopened,sourceInfo.targetCount,row.saveLimit,row.assetLimit,compact)) return false
    if (!isDeepStrictEqual(routeDirectory(project),directory) ||
        !isDeepStrictEqual(stageList(project,'pack acts'),expectedMaps) ||
        !isDeepStrictEqual(stageList(project,'pack zones'),expectedHeld) ||
        !idleCursor(project,slots) ||
        stageField(project,slots,'mode')!=='play' ||
        intField(stageField(project,slots,'s3k_zone_index'))!==zonePos ||
        intField(stageField(project,slots,'s3k_act'))!==spec.act ||
        intField(stageField(project,slots,'s3k_character'))!==entry.mode ||
        intField(stageField(project,slots,'stage_ticks'))!==afterTick ||
        intField(stageField(project,slots,'pending_load'))!==0 ||
        intField(stageField(project,slots,'s3k_dead'))!==0 ||
        intField(stageField(project,slots,'s3k_over'))!==0 ||
        intField(stageField(project,slots,'s3k_transition_state'))!==0 ||
        finiteNumber(stageField(project,slots,'player_x'))!==afterX ||
        finiteNumber(stageField(project,slots,'player_y'))!==afterY) return false
    if (spec.requiredEmeralds && (intField(stageField(project,slots,'s3k_ddz_entry'))!==0 ||
        intField(stageField(project,slots,'s3k_ddz_active'))!==1 ||
        intField(stageField(project,slots,'s3k_emeralds'))!==spec.requiredEmeralds)) return false
    const retained = entry.reopened.restart?.retained
    const controls = ['deaths','hurt_active','s3k_held_right','s3k_held_up','s3k_ctrl_locked','s3k_transition_lock',
      's3k_player_hold','obj_controlled','obj_boss_controlled',...(spec.requiredEmeralds ? ['ddz_flight','ddz_fall','obj_boss_phase'] : [])]
    controls.push(...SK_PLAYED_PROGRESS)
    if (!controls.every(name=>after[name]!==undefined && stageField(project,slots,name)===after[name] &&
        retained?.[name]===after[name])) return false
    if (!verifyRestart(entry.reopened.restart,compact,project,row.saveLimit,slots) ||
        !isRecord(retained) || retained.mode!=='play' || intField(retained.pending_load)!==0 ||
        intField(retained.s3k_zone_index)!==zonePos || intField(retained.s3k_act)!==spec.act ||
        intField(retained.s3k_character)!==entry.mode || intField(retained.stage_ticks)!==afterTick ||
        intField(retained.s3k_dead)!==0 || intField(retained.s3k_over)!==0 ||
        intField(retained.s3k_transition_state)!==0 ||
        finiteNumber(retained.player_x)!==afterX || finiteNumber(retained.player_y)!==afterY) return false
    if (spec.requiredEmeralds && (intField(retained.s3k_ddz_entry)!==0 ||
        intField(retained.s3k_ddz_active)!==1 || intField(retained.s3k_emeralds)!==spec.requiredEmeralds)) return false
  }
  return true
}

// scan record always consumes all batches before retrying. each retry adds one whole record
function wholeRecords(batches:number, ids:number[], records:OpticalRecord[]) {
  if (!Number.isSafeInteger(batches)) return false
  const sizes = ids.map(id=>Math.ceil(records[id-1].size/2048)).filter(Boolean)
  const extra = batches-sizes.reduce((sum,size)=>sum+size,0)
  if (!sizes.length || extra<0) return false
  const smallest = Math.min(...sizes)
  if (extra%smallest===0) return true
  // a shortest sum for each remainder uses fewer than smallest records, even for a huge retry count
  const limit = Math.min(extra,(smallest-1)*Math.max(...sizes))
  const sums = new Set([0])
  for (const sum of sums) for (const size of sizes) {
    const next = sum+size
    if (next>limit) continue
    if ((extra-next)%smallest===0) return true
    sums.add(next)
  }
  return false
}

// the password uses the same opening map as the verified fresh restart
function openingTransfer(movement:unknown, fresh:Record<string,any>, records:OpticalRecord[], limit:number, project:StockProject) {
  if (!isRecord(movement) || !Array.isArray(movement.loads) || movement.loads.length!==1 ||
      movement.records!==fresh.records || !validSample(movement.transferPeak,limit)) return false
  const peak = movement.transferPeak
  const load = movement.loads[0], expected = fresh.loads[0]
  // retry timing may change the peak, but every save includes the unchanged block graph
  const graphBytes = project.targets.reduce((total,target)=>total+Buffer.byteLength(JSON.stringify(target.blocks)),0)
  return isRecord(load) && load.key===expected.key && load.items===expected.items &&
    isDeepStrictEqual(load.records,expected.records) && isDeepStrictEqual(load.progress,expected.progress) &&
    wholeRecords(load.batches,expected.records,records) && peak.bytes>graphBytes &&
    fresh.samples.some((row:SaveSample)=>row.label===peak.label && row.phase===peak.phase && sameTransfer(row,peak))
}

function savePosition(phase:string, evidence:Record<string,any>, project:StockProject, source:StockProject,
  slots:Record<string,unknown>, records:OpticalRecord[]) {
  const {retained} = evidence.reopened[phase].restart
  const buffer = stageList(project,'level page buffer')?.length
  if (phase==='fresh') return buffer===0 && freshStage(project,source) && retainedState(source,slots,retained) &&
    evidence.saves.fresh.vmJsonBytes===evidence.boot.freshBytes
  if (phase==='loading') {
    // the clone can be partway through collecting the batch named by the stage cursor
    const encoded = evidence.loading?.bytes
    const start = intField(stageField(project,slots,'packed byte start'))
    const count = intField(stageField(project,slots,'packed byte count'))
    return retained.mode==='boot' && intField(retained.s3k_zone_index)===1 && intField(retained.s3k_act)===1 &&
      bootProgress(source,slots,retained) &&
      count>0 && count<=2048 && buffer!==undefined && buffer<=count &&
      buffer===evidence.loading?.buffer && Number.isSafeInteger(encoded) && encoded>=0 && encoded<=RECORD_LIMIT &&
      buffer+encoded>0 && Array.isArray(records) && records.some(record=>{
        const offset = start-record.start
        return archiveKinds.includes(record.kind) && Number.isSafeInteger(record.start) && record.start>=0 &&
          offset>=0 && offset%2048===0 && count===Math.min(2048,record.size-offset) &&
          (encoded===offset || (buffer===count && encoded>offset && encoded<=offset+count) ||
            (buffer===0 && encoded===offset+count))
      })
  }
  const {free,after,before,frame} = evidence.movement ?? {}
  if (!isRecord(free) || !isRecord(after) || !skStockFrames(before,frame)) return false
  return idleCursor(project,slots) && playableStart('mushroom-hill/1',free) &&
    [0,1].includes(flagField(after.s3k_ctrl_locked)) && retained.s3k_ctrl_locked===after.s3k_ctrl_locked &&
    stageField(project,slots,'s3k_ctrl_locked')===after.s3k_ctrl_locked &&
    [free,after].every(state=>intField(state.sk_resident_map)===1 && intField(state.sk_resident_act)===1) &&
    [free,after,retained].every(state=>state.mode==='play' && intField(state.s3k_zone_index)===1 &&
      intField(state.s3k_act)===1 && intField(state.s3k_character)===0 && intField(state.s3k_emerald_count)===4 &&
      ['pending_load','s3k_dead','s3k_over','s3k_transition_state'].every(name=>intField(state[name])===0)) &&
    ['pending_load','s3k_dead','s3k_over','s3k_emerald_count'].every(name=>stageField(project,slots,name)===after[name]) &&
    skSaveProgress(free,after) && finiteNumber(after.player_x)>finiteNumber(free.player_x)+80 &&
    retainedState(project,slots,after) && ['player_x','player_y'].every(name=>
      finiteNumber(stageField(project,slots,name))===finiteNumber(after[name]) &&
      finiteNumber(retained[name])===finiteNumber(after[name]))
}

async function stockSaves(folder:string, files:Record<string,FileInfo>, row:Record<string,any>, binding:Binding) {
  const {caseId:id, evidence} = row
  const sourceInfo:StaticArchiveSummary|undefined =
    id==='sk-stock-routes' || id==='sk-save-reopen' ? evidence.info : evidence.staticInfo
  if (!sourceInfo || !archiveSummary(sourceInfo,row.archive,row.archiveSha256) || !binding.manifest) return false
  const receipt = JSON.parse(readFileSync(binding.manifest,'utf8'))
  if (receipt.campaign!=='sk' || receipt.prototype!==binding.prototype || receipt.sha256!==binding.archive ||
      receipt.projectSha256!==sourceInfo.projectJsonSha256 || receipt.projectBytes!==sourceInfo.projectJsonBytes ||
      receipt.archiveBytes!==sourceInfo.archiveBytes || sourceInfo.projectJsonBytes>row.saveLimit ||
      !Number.isSafeInteger(sourceInfo.largestAsset?.bytes) || sourceInfo.largestAsset.bytes<0 ||
      sourceInfo.largestAsset.bytes>=row.assetLimit) return false
  const readSave = async (phase:string, saved:ExportedSb3Info|undefined) => {
    const name = join(id,phase+'.sb3')
    const file = files[name], path = resolve(folder,name)
    if (!file?.bytes || !saved || saved.path!==path || saved.archiveSha256!==file.sha256 ||
        saved.archiveBytes!==file.bytes || saved.jsonExactMatch!==true || saved.vmJsonSha256!==saved.zipJsonSha256 ||
        saved.vmJsonBytes!==saved.zipJsonBytes || !(saved.vmJsonBytes>0 && saved.vmJsonBytes<=row.saveLimit)) return null
    return readProject(path,saved.zipJsonBytes,saved.zipJsonSha256,sourceInfo.targetCount,receipt)
  }
  if (id!=='sk-editor-graph' && !bootHealthy(evidence.boot,sourceInfo.targetCount,row.saveLimit)) return false
  if (id==='sk-stock-routes') return verifySkRouteSaves(row,binding,sourceInfo,receipt,readSave)
  const compact = receipt.metrics.compaction
  const maps = binding.prototype ? PROTOTYPE_MAPS : SK_MAPS
  const zones = [...new Set(maps.map(key=>key.split('/')[0]))]
  const source = await readProject(row.archive,sourceInfo.projectJsonBytes,sourceInfo.projectJsonSha256,sourceInfo.targetCount,receipt)
  if (!source || !isDeepStrictEqual(compact.maps,maps) || !isDeepStrictEqual(stageList(source,'pack acts'),maps) ||
      !isDeepStrictEqual(stageList(source,'pack zones'),zones)) return false
  const slots = receipt.compiled.slots
  const directory = routeDirectory(source)
  if (!directory.every(list=>list?.length===maps.length)) return false
  const checkedReopen = (project:StockProject, saved:ExportedSb3Info, reopened:Record<string,any>) => {
    return isDeepStrictEqual(stageList(project,'pack acts'),maps) && isDeepStrictEqual(stageList(project,'pack zones'),zones) &&
      isDeepStrictEqual(routeDirectory(project),directory) && stageList(project,'level page buffer')!==null &&
      reopenedSave(saved,reopened,sourceInfo.targetCount,row.saveLimit,row.assetLimit,compact) &&
      verifyRestart(reopened.restart,compact,project,row.saveLimit,slots)
  }
  if (id==='sk-editor-graph') {
    const edited = await readSave('edited',evidence.saveExport)
    if (!edited) return false
    const {matchesSkEditorMove} = await import('./scratch-sk.ts')
    return matchesSkEditorMove(source,edited,evidence) && evidence.saveExport.archiveSha256!==row.archiveSha256 &&
      evidence.saveExport.zipJsonSha256!==sourceInfo.projectJsonSha256 &&
      checkedReopen(edited,evidence.saveExport,evidence.edited) &&
      editorLoad(evidence.initialLoad,row.archiveSha256,sourceInfo.targetCount) &&
      editorLoad(evidence.reopenedLoad,evidence.saveExport.archiveSha256,sourceInfo.targetCount)
  }
  if (id==='sk-save-reopen') {
    let played:StockProject|null = null
    for (const phase of ['fresh','loading','active','played']) {
      const saved = evidence.saves?.[phase]
      const project = await readSave(phase,saved)
      if (!project || !checkedReopen(project,saved,evidence.reopened?.[phase]) ||
          !savePosition(phase,evidence,project,source,slots,compact.records)) return false
      if (phase==='fresh' && !openingTransfer(evidence.movement,evidence.reopened.fresh.restart,compact.records,row.saveLimit,project))
        return false
      if (phase==='played') played = project
    }
    const resaved = await readSave('resaved',evidence.reopened?.played?.second)
    // allow metadata and zip encoding to change while preserving every target
    return !!played && !!resaved && isDeepStrictEqual(played.targets,resaved.targets)
  }
  const samples:SaveSample[] = evidence.run?.samples
  if (!Array.isArray(samples) || !samples.length || !samples.every(sample=>validSample(sample,row.saveLimit))) return false
  const peak = samples.reduce((best,current)=>current.bytes>best.bytes ? current : best)
  const {saved,reopened,...sample} = evidence.peakSave ?? {}
  if (samples[0].bytes!==evidence.boot.freshBytes || !scenarioBoots(id,evidence.run,compact,source,slots)) return false
  if (!isDeepStrictEqual(sample,peak) || saved?.vmJsonBytes!==peak.bytes) return false
  const project = await readSave('peak',saved)
  return !!project && saved.archiveSha256!==row.archiveSha256 && saved.zipJsonSha256!==sourceInfo.projectJsonSha256 &&
    checkedReopen(project,saved,reopened) && peakState({peak,run:evidence.run},project,reopened.restart.retained,slots,compact.records,source)
}

function scopedReport(report:Record<string,any>, suite:string, id:string, binding:Binding) {
  const row = (suite==='player' ? report.cases : report.results)[0]
  if (!/^[a-f0-9]{64}$/.test(binding.archive) || !isDeepStrictEqual(row.errors,[]) ||
      !row.evidence || typeof row.evidence!=='object' || Array.isArray(row.evidence) ||
      suite==='scratch' && !Object.keys(row.evidence).length ||
      !completeSkChecks(id,suite==='player' ? row.checks.map((check:{name:string})=>check.name) :
        Object.keys(row.checks))) return false
  if (suite==='player') return report.campaign==='sk' && report.gl===binding.gl && playerEvidence(id,row.evidence) &&
    row.checks.some((check:{instrumentation?:boolean})=>check.instrumentation===true) &&
    row.checks.some((check:{instrumentation?:boolean})=>!check.instrumentation) &&
    report.inputs?.zone==='multi' && report.inputs.exportDir===(binding.exportDir ?? null) &&
    report.inputs.offlineHtml===(binding.offlineHtml ?? null) &&
    isDeepStrictEqual(report.summary,{total:1,passed:1,failed:0})
  const opts = report.options
  return !!binding.compact && !!binding.manifest && opts?.campaign==='sk' && opts.prototype===binding.prototype &&
    opts.gl===binding.gl && opts.compact===binding.compact && opts.manifest===binding.manifest &&
    row.archive===binding.compact && row.archiveSha256===binding.archive && row.target==='sk' &&
    row.incomplete===false && row.engine===(id==='sk-editor-graph'?'editor':'stock') &&
    row.saveLimit===COMPACT_SAVE_LIMIT && row.assetLimit===COMPACT_ASSET_LIMIT &&
    isDeepStrictEqual(report.requestedCases,[id]) && isDeepStrictEqual(report.completedCases,[id]) &&
    isDeepStrictEqual(report.failedCases,[]) && isDeepStrictEqual(report.incompleteCases,[]) &&
    Object.keys(row.checks).length>0 && Object.values(row.checks).every(v=>v===true)
}

export async function caseProof(folder:string,suite:string,id:string,binding?:Binding) {
  const files = await inventory(folder)
  const report = JSON.parse(readFileSync(join(folder,'report.json'),'utf8'))
  const result = suite==='player' ? report.cases : report.results
  const valid = report.schemaVersion===1 && Array.isArray(result) && result.length===1 &&
    (suite==='player' ? report.ok===true && result[0].id===id && result[0].ok===true &&
      result[0].instrumentationOk===true && result[0].checks?.length>0 &&
      result[0].checks.every((check:{ok:boolean})=>check.ok===true)
    : report.passed===true && report.status==='passed' && report.incomplete===false &&
      result[0].caseId===id && result[0].passed===true && result[0].status==='passed' &&
      !result[0].incomplete && files[id+'.json'] &&
      JSON.stringify(JSON.parse(readFileSync(join(folder,id+'.json'),'utf8')))===JSON.stringify(result[0]))
  if (!valid || binding && !scopedReport(report,suite,id,binding) ||
      suite==='scratch' && id.startsWith('sk-') && (!binding || !await stockSaves(folder,files,result[0],binding)))
    throw Error('Incomplete or failed browser evidence for '+id)
  return digest(JSON.stringify(files))
}

export async function canReuseCase(dir:string, suite:string, id:string, identity:string, binding?:Binding) {
  try {
    if (!lstatSync(join(dir,id+'.json')).isFile()) return false
    const receipt = JSON.parse(readFileSync(join(dir,id+'.json'),'utf8'))
    if (receipt.status!=='passed' || receipt.identity!==identity || receipt.id!==id ||
        !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(receipt.attempt)) return false
    if (binding) {
      const path = join(dir,receipt.attempt+'.json')
      if (!lstatSync(path).isFile()) return false
      const {started,...initial} = JSON.parse(readFileSync(path,'utf8'))
      if (!Number.isSafeInteger(started) || initial.campaign?.archive!==binding.archive ||
          digest(JSON.stringify({key:id,...initial}))!==identity) return false
    }
    return receipt.evidence === await caseProof(join(dir,receipt.attempt,id),suite,id,binding)
  } catch {
    return false
  }
}
