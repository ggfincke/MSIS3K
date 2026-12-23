// tools/export/export-hfr.ts
// stage the web player separately from its immutable six-zone campaign

import '../verify/entry.ts'
import {createRequire} from 'node:module'
import {mkdir, readFile, writeFile} from 'node:fs/promises'
import {resolve, join} from 'node:path'
import {parseArgs} from 'node:util'
import {root, toolkit, sha} from '../core/toolkit.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {extensionResources, usedExtensions} from '../core/turbowarp-extensions.mjs'
import {PROFILES, ZONE_ORDER} from '../core/engine.mjs'
import {zoneOfSprite} from '../../web/art-owners.ts'

const {values} = parseArgs({options:{artifact:{type:'string'},out:{type:'string'}}})
if (!values.artifact || !values.out) throw Error('Use --artifact CAMPAIGN.sb3 --out NEW_DIRECTORY')
const out = resolve(values.out), web = join(out, 'public')
const require = createRequire(join(toolkit,'package.json'))
const {build} = require('esbuild'), JSZip = require('jszip')
const source = join(root,'web')
const resources = await extensionResources()
const bytes = await readFile(resolve(values.artifact))
const archiveHash = sha(bytes)
const archive = 'archives/' + archiveHash + '.sb3'
const files:Record<string,{sha256:string,bytes:number}> = {}

async function save(name:string, data:Buffer|string) {
  const path = join(out,name)
  await writeFile(path,data,{flag:'wx'})
  files[name] = {sha256:sha(data),bytes:Buffer.byteLength(data)}
}

// the player fills in a zone's art late, so nothing may show it before the zone runs or depend on what an image looks like
function checkZoneArt(project:any) {
  const senses = /^(sensing_(touching|coloris|of$|distanceto)|looks_size$)/, own = /^(looks_show|looks_costumenumbername|control_create_clone_of)$/
  const zones = new Set<number>()
  for (const target of project.targets) {
    const zone = zoneOfSprite(target)
    zones.add(zone)
    for (const {opcode,fields} of Object.values<any>(target.blocks)) {
      const clones = fields?.CLONE_OPTION?.[0]??'_myself_'
      if (senses.test(opcode) || zone && own.test(opcode) || clones!=='_myself_') throw Error(target.name+' uses '+opcode+', which late zone art would change.')
    }
    if (zone && target.visible) throw Error(target.name+' starts on screen before its zone art is in.')
  }
  if (zones.size!==7) throw Error('Expected art for six zones & shared art.')
}

async function checkArchive() {
  const zip = await JSZip.loadAsync(bytes)
  const project = JSON.parse(await zip.file('project.json').async('string'))
  const stage = project.targets.find((t:any)=>t.isStage)
  const settings = archiveSettings(stage)
  if (JSON.stringify(settings) !== JSON.stringify(PROFILES.turbowarpHfr.settings)) throw Error('Expected the 16:9 HFR profile')
  checkZoneArt(project)
  const names = new Set(Object.values(stage.variables).map((pair:any)=>pair[0]))
  for (const name of ['s3k_zone_index','s3k_character','hfr_tick','hfr_web_menu','hfr_hud','hfr_allow_boost']) {
    if (!names.has(name)) throw Error('Rebuild the HFR campaign. Missing '+name)
  }
  const hud = project.targets.find((target:any)=>target.name==='SA3 HUD')
  if (!hud?.costumes.some((frame:any)=>frame.name==='minimal-labels')) {
    throw Error('Rebuild the HFR campaign with the minimal HUD before exporting.')
  }
  const allow = new Map(resources.map(r=>[r.id,r.url]))
  for (const [id,url] of Object.entries(project.extensionURLs??{})) {
    if (allow.get(id)!==url) throw Error('Unknown extension URL for '+id)
  }
  for (const extension of usedExtensions(project)) {
    if (project.extensionURLs?.[extension.id]!==extension.url) throw Error('Missing extension '+extension.id)
  }
  const music = project.targets.find((t:any)=>t.name==='S3K Music')
  for (const [id] of ZONE_ORDER.slice(0,6)) {
    for (const act of [1,2]) {
      if (!music?.sounds.some((s:any)=>s.name===id+'-act'+act)) throw Error('Missing act music for '+id)
    }
  }
  const costumes = new Map<string,string>()
  const checked = new Set<string>()
  for (const target of project.targets) {
    for (const media of [...target.costumes,...target.sounds]) {
      const path = media.md5ext ?? media.assetId+'.'+media.dataFormat
      if (!zip.file(path)) throw Error('Missing archive asset '+path)
      checked.add(path)
      if (target.name==='S3K Menu'||target.name==='sonic'||target.name==='characters') costumes.set(media.name,path)
    }
  }
  const images = new Map<string,Buffer>()
  const portraits = ['hydro-polish-victory-right-4', 'hydro-polish-victory-right-1', 'tails-victory-right-1', 'knuckles-victory-right-0']
  const picks = portraits.map((pose, index) => ['character-'+index, pose])
  picks.push(['title-1', 'hydro-title-sonic-1'])
  for (const [i,[id]] of ZONE_ORDER.slice(0,6).entries()) {
    const {prefix} = JSON.parse(await readFile(join(root,'zones',id,'manifest.json'),'utf8'))
    // the first zone's menu art keeps its plain names
    for (const act of [1,2]) picks.push(['card-'+(2*i+act), (i ? prefix+':' : '')+'hydro-title-card-'+act])
  }
  for (const [name, pose] of picks) {
    const ref = costumes.get(pose)
    if (!ref?.endsWith('.png')) throw Error('Missing menu art '+pose)
    images.set(name, await zip.file(ref).async('nodebuffer'))
  }
  return {images,settings,assets:checked.size,targets:project.targets.length}
}

async function writeCredits() {
  const license = await readFile(join(toolkit,'node_modules/@turbowarp/scaffolding/LICENSE'),'utf8')
  const credits = await readFile(join(root,'CREDITS.md'),'utf8')
  await save('public/credits.txt',[
    'MSIS3&K • HFR Edition','https://github.com/ggfincke/MSIS3K',
    'Optional music import • Sonic 3 A.I.R. remastered soundtrack by SpinnRG. Supplied locally by the player.',
    'Menu navigation inspired by Sonic 3 A.I.R. • https://github.com/Eukaryot/sonic3air',
    'TurboWarp Scaffolding • MPL-2.0 • https://github.com/TurboWarp/scaffolding',
    'Gamepad by GarboMuffin (MIT AND MPL-2.0), including arpruss gamepad work (MIT).',
    'Local Storage by infernostars and GarboMuffin (MIT AND MPL-2.0).',
    'Clipping & Blending by Vadik1 (MIT), with the MSIS3 flipped-scissor correction.',
    'Extension sources at https://extensions.turbowarp.org/ and reference/turbowarp-extensions in MSIS3.',
    credits.replace(/^#+ /gm,'').replaceAll('**','').replace(/\[([^\]]+)\]\(([^)]+)\)/g,'$1 ($2)'),
    license
  ].join('\n\n'))
}

async function bundlePlayer() {
  const built = await build({entryPoints:[join(source,'player.ts')],bundle:true,write:false,format:'iife',
    platform:'browser',target:'es2022',nodePaths:[join(toolkit,'node_modules')],external:['node:*','*.png'],
    loader:{'.svg':'dataurl','.ttf':'dataurl'},legalComments:'inline',logLevel:'silent',outfile:'player.js',minify:true,
    define:{__CAMPAIGN__:JSON.stringify({path:archive,size:bytes.length,sha256:archiveHash})}})
  let page = await readFile(join(source,'index.html'),'utf8')
  for (const file of built.outputFiles) {
    const type = file.path.endsWith('.css')?'css':'js'
    const name = 'player-'+sha(file.contents).slice(0,16)+'.'+type
    page = page.replace('player.'+type,name)
    await save('public/'+name,Buffer.from(file.contents))
  }
  await save('public/index.html',page)
}

const {images,...identity} = await checkArchive()
await mkdir(out)
for (const dir of [web,join(web,'art'),join(web,'extensions'),join(out,'archives')]) await mkdir(dir)
await save(archive,bytes)
for (const [name,data] of images) await save('public/art/'+name+'.png',data)
for (const name of ['loop', ...ZONE_ORDER.slice(0,6).flatMap((_,i)=>['act-'+(2*i+1),'act-'+(2*i+2)])]) {
  await save('public/art/'+name+'.png',await readFile(join(source,'art',name+'.png')))
}
for (const resource of resources) await save('public'+resource.route,resource.bytes)
await writeCredits()
await bundlePlayer()
for (const name of ['worker.ts','wrangler.jsonc','play.ts','README.md']) {
  await save(name,await readFile(join(source,'hosting',name)))
}
await save('PLAYER.md',await readFile(join(root,'tools/export/export-hfr.README.md')))
const receipt = {format:'msis3-hfr-web-v1',archive,...identity,files}
await writeFile(join(out,'receipt.json'),JSON.stringify(receipt,null,2)+'\n',{flag:'wx'})
console.log(JSON.stringify({out,archive,bytes:bytes.length,...identity,files:Object.keys(files).length}))
