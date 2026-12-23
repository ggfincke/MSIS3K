// tools/media/presentation-inventory.ts
// inventory angel island's composed presentation & record its menu shots, rewriting the zone's presentation-asset-budget.json

// usage: node tools/media/presentation-inventory.ts (after zones/angel-island/intake/prepare-polish-assets.py); it reaches the zone
// only through its python compose (tools/build/zone-host.mjs composePython), so the presentation is the one the build composes,
// and writes the generated ui art under the zone's gitignored generated/presentation-inventory/<profile>/ui

import {readFile,writeFile} from 'node:fs/promises'
import {join,relative,isAbsolute} from 'node:path'
import {createHash} from 'node:crypto'
import {root} from '../core/toolkit.mjs'
import {TIERS} from '../core/tiers.mjs'
import {textureBytes as costumeTexture} from '../core/costs.mjs'
import {hudPanelFor} from '../build/raster.mjs'
import {loadZoneHost,composePython} from '../build/zone-host.mjs'
import {PRESERVED_TARGETS,PROFILES,actNames} from '../core/engine.mjs'

if(process.argv.length!==2)throw new Error('Use: node tools/media/presentation-inventory.ts (no options)')
// only angel island keeps a presentation-asset-budget.json
const ZONE='angel-island',PROFILE='turbowarp',zoneRoot=join(root,'zones',ZONE),view=PROFILES[PROFILE]
const sha=(bytes:Uint8Array)=>createHash('sha256').update(bytes).digest('hex')
const json=async(path:string)=>JSON.parse(await readFile(path,'utf8'))
// a path the receipt records: from the repo root when it lies inside it
const recorded=(path:string)=>isAbsolute(path)&&!relative(root,path).startsWith('..')?relative(root,path):path

// the menu shots the presentation reads (zones/angel-island/world/presentation.py menuShot) are committed in-game captures, as
// hydrocity's: 640x328 frames of the turbowarp build w/ the hud & menus hidden, recorded as they are
async function menuShots(){
  const records=[]
  for(const act of [1,2]){
    const path=join(zoneRoot,actNames(act).menuShot),bytes=await readFile(path)
    records.push({act,path:recorded(path),sha256:sha(bytes),source:'in-game capture'})
  }
  return records
}

const shots=await menuShots(),host=await loadZoneHost(ZONE,{root})
const acts=Object.keys(host.zone.manifest.acts).map(Number),generated=join(zoneRoot,'generated','presentation-inventory',view.name)
// engine/compose.py writes the generated ui art under uiRoot
const {presentation}=await composePython(host,{profile:PROFILE,acts,tier:TIERS.max,uiRoot:join(generated,'ui')},join(generated,'compose'))
const worldNames=new Set(presentation.compactTargets),assignments=presentation.media.filter((assignment:{targetName:string})=>!worldNames.has(assignment.targetName))
const targets=[]
for(const target of presentation.targets.filter((target:{name:string})=>!worldNames.has(target.name))){
  const owned=assignments.filter((assignment:{targetName:string})=>assignment.targetName===target.name),preserved=PRESERVED_TARGETS.find(item=>item.name===target.name)
  let costumes=0,textureBytes=0
  const entries=[]
  // a preserved target's donor costumes ship as tools/build/build.mjs composeZone's PRESERVED_TARGETS loop ships them; a
  // composed one (art 'composed') ships only its assignment's art: the hud panel rescaled (hudPanelFor) &, under lift
  // 'resolution 2', each costume at resolution 2, its 2x art halved to native pixels (nearestHalf), 1/4 of the png
  if(preserved&&preserved.art!=='composed'){
    for(const costume of host.content.target(target.name).raw.costumes){
      const bytes=host.content.assets.find((asset:{path:string})=>asset.path===costume.md5ext)?.bytes
      if(!bytes)throw new Error('Missing preserved AIZ presentation asset '+target.name+'/'+costume.name)
      const panel=costume.name===preserved.hudPanel?hudPanelFor(view,bytes):bytes
      const resolution=costume.bitmapResolution??1,lifted=preserved.lift==='resolution 2',halve=lifted&&resolution===2
      textureBytes+=costumeTexture(panel,{dataFormat:costume.dataFormat,bitmapResolution:lifted?2:resolution})/(halve?4:1);costumes++
      entries.push({name:costume.name,source:'preserved donor',sha256:sha(bytes)})
    }
  }
  // an assignment's art ships at its bitmapResolution, else each entry's (tools/build/build.mjs importArt)
  for(const assignment of owned){
    for(const entry of assignment.entries){
      const factor=(assignment.bitmapResolution??entry.bitmapResolution??1)===1?16:4
      costumes++;textureBytes+=entry.width*entry.height*factor
      entries.push({name:entry.name,path:recorded(entry.path),sha256:entry.sha256})
    }
  }
  const reservedCostumes=(costumes===0?1:0)+(view.fencing&&presentation.fencedTargets.includes(target.name)?1:0)
  targets.push({name:target.name,subsystem:'actual-engine-presentation',costumes,reservedCostumes,textureBytes,entries})
}
const sourceInputs=['zones/angel-island/world/presentation.py','tools/media/presentation-inventory.ts','zones/angel-island/polish-assets.json',
  'assets/player-catalog.json','assets/engine-catalog.json','assets/advance-spindash.json','assets/characters-catalog.json',
  'reference/sa3/donor-pin.json']
const receipt={schemaVersion:1,complete:true,scope:'actual engine presentation media assignments plus preserved donor media; real AIZ source world excluded to avoid counting it twice',
  gameplayAcceptance:false,profile:view.name,sourceInputs:await Promise.all(sourceInputs.map(async path=>({path,sha256:sha(await readFile(join(root,path)))}))),
  shots,targets,recordsIncludingReservations:targets.reduce((sum,target)=>sum+target.costumes+target.reservedCostumes,0),
  textureBytes:targets.reduce((sum,target)=>sum+target.textureBytes,0),generatedUiAssets:presentation.assets.length,
  cloneBudget:presentation.cloneBudget,sharingPolicy:'conservative full additional AIZ presentation; shared player, hud and effects may already exist in combined baseline',
  limitations:['this inventory constructs the actual existing presentation factory but does not compile or establish AIZ gameplay',
    'Advance Knuckles media has a separate provisional target receipt until its later source story renderer is wired',
    'final assembled archive admission and any later presentation changes still require checking']}
// the budget keeps its other targets (the Advance Knuckles library) & replaces the ones this run inventories, so a rerun
// lists each once
const previous=await json(join(zoneRoot,'presentation-asset-budget.json')),inventoried=new Set(targets.map(target=>target.name))
const additions=previous.targets.filter((target:{name:string})=>!inventoried.has(target.name))
const combinedTargets=[...targets.map(({entries,...target})=>target),...additions]
const budget={...previous,complete:previous.missingArt.length===0,scope:'actual engine UI/player/effects plus prepared Advance Knuckles source library; native world and objects counted separately',
  targets:combinedTargets,recordsIncludingReservations:combinedTargets.reduce((sum,target)=>sum+target.costumes+target.reservedCostumes,0),
  textureBytes:combinedTargets.reduce((sum,target)=>sum+target.textureBytes,0),enginePresentation:receipt,
  remainingAdmission:['final compiled target assignments and archive admission','any later presentation changes']}
await writeFile(join(zoneRoot,'presentation-asset-budget.json'),JSON.stringify(budget,null,2)+'\n')
console.log('wrote zones/'+ZONE+'/presentation-asset-budget.json ('+budget.recordsIncludingReservations+' records w/ reservations, '+shots.length+' menu shots)')
