// tools/release/hydrocity-thumbnail.ts
// compose the hydrocity scratch release's cover from act 2's menu shot & the prepared donor's sonic sprint, by hand-placed pixels

import {createHash} from 'node:crypto'
import {mkdirSync,readFileSync,writeFileSync,realpathSync,lstatSync} from 'node:fs'
import {dirname,resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {pixels,readPng,png} from '../build/raster.mjs'

interface DonorPin {
  path: string
  sha256: string
  prepared: {path: string; sha256: string}
}

interface PreparedDonorAsset {
  path: string
  sha256: string
  md5: string
  byteLength: number
  width: number
  height: number
}

interface PreparedDonorCostume {
  name: string
  assetId: string
  md5ext: string
  dataFormat: string
  bitmapResolution: number
  rotationCenterX: number
  rotationCenterY: number
}

interface PreparedDonorTarget {
  name: string
  costumes: PreparedDonorCostume[]
}

interface PreparedDonorManifest {
  schemaVersion: number
  source: {path: string; sha256: string}
  thumbnail: {target: string; costume: string; md5ext: string}
  assets: Record<string, PreparedDonorAsset>
  targets: PreparedDonorTarget[]
}

const PREPARED_ROOT='reference/sa3/prepared/'
const PREPARED_MANIFEST='reference/sa3/prepared/manifest.json'
const PREPARED_ASSETS='reference/sa3/prepared/assets/'
const THUMBNAIL_TARGET='sonic'
const THUMBNAIL_COSTUME='sprintnew-6'
const PNG_SIG=Buffer.from([137,80,78,71,13,10,26,10])
const HEX64=/^[0-9a-f]{64}$/,HEX32=/^[0-9a-f]{32}$/

const digest=(algo: 'sha256' | 'md5', bytes: Uint8Array): string=>createHash(algo).update(bytes).digest('hex')

function checkSafePreparedPath(rel: string, prefix: string, label: string): void {
  if(!rel.startsWith(prefix)||rel.includes('\\')||rel.split('/').some(part=>!part||part==='.'||part==='..')) {
    throw new Error('Unsafe '+label+' path: '+rel)
  }
}

function readDonorFile(repoRoot: string, name: string): Buffer {
  const path=resolve(repoRoot,name)
  if(realpathSync(path)!==path||!lstatSync(path).isFile())throw new Error('Invalid donor input '+name)
  return readFileSync(path)
}

// load & verify the pinned prepared sonic sprint frame without touching the original donor sb3
function loadVerifiedThumbnailFrame(repoRoot: string): Buffer {
  const donorPin=JSON.parse(readDonorFile(repoRoot,'reference/sa3/donor-pin.json').toString('utf8')) as DonorPin
  if(typeof donorPin?.path!=='string'||!HEX64.test(donorPin.sha256))throw new Error('Invalid donor-pin.json')
  if(donorPin.prepared?.path!==PREPARED_MANIFEST||!donorPin.prepared.sha256)throw new Error('Missing prepared donor pin')
  const manifestPath=PREPARED_MANIFEST
  checkSafePreparedPath(manifestPath,PREPARED_ROOT,'prepared donor manifest')
  const manifestBytes=readDonorFile(repoRoot,manifestPath)
  {
    if(!HEX64.test(donorPin.prepared.sha256)||digest('sha256',manifestBytes)!==donorPin.prepared.sha256) {
      throw new Error('Prepared donor manifest changed')
    }
  }
  const manifest=JSON.parse(manifestBytes.toString('utf8')) as PreparedDonorManifest
  if(manifest.schemaVersion!==1)throw new Error('Unsupported prepared donor manifest schema')
  if(manifest.source?.sha256!==donorPin.sha256||manifest.source?.path!==donorPin.path) {
    throw new Error('Prepared donor provenance differs from donor-pin.json')
  }
  const thumb=manifest.thumbnail
  if(thumb?.target!==THUMBNAIL_TARGET||thumb?.costume!==THUMBNAIL_COSTUME) {
    throw new Error('Prepared donor thumbnail metadata differs from expected sprint frame')
  }
  const target=manifest.targets?.find(entry=>entry.name===thumb.target)
  const costume=target?.costumes?.find(entry=>entry.name===thumb.costume)
  if(!costume||costume.md5ext!==thumb.md5ext||costume.dataFormat!=='png'||costume.assetId+'.png'!==costume.md5ext||costume.bitmapResolution!==2) {
    throw new Error('Prepared donor thumbnail costume record is invalid')
  }
  const asset=manifest.assets?.[costume.md5ext]
  if(!asset||!/^frame-[0-9]{5}\.png$/.test(asset.path.slice(PREPARED_ASSETS.length))||!HEX64.test(asset.sha256)||!HEX32.test(asset.md5)||asset.md5!==costume.assetId) {
    throw new Error('Prepared donor thumbnail asset metadata is invalid')
  }
  checkSafePreparedPath(asset.path,PREPARED_ASSETS,'prepared donor asset')
  const bytes=readDonorFile(repoRoot,asset.path)
  if(bytes.length!==asset.byteLength||bytes.length<24||!bytes.subarray(0,8).equals(PNG_SIG)
    ||bytes.readUInt32BE(8)!==13||bytes.toString('ascii',12,16)!=='IHDR'
    ||bytes.readUInt32BE(16)!==asset.width||bytes.readUInt32BE(20)!==asset.height
    ||digest('sha256',bytes)!==asset.sha256||digest('md5',bytes)!==asset.md5) {
    throw new Error('Prepared donor thumbnail asset changed '+asset.path)
  }
  return bytes
}

const root=resolve(dirname(fileURLToPath(import.meta.url)),'..','..')
const scene=readPng(readFileSync(resolve(root,'zones/hydrocity/assets/menu/act2.png')))
// the pinned sa3 donor's sprint frame, stored at twice the stage resolution, so every other pixel is one stage pixel
const source=readPng(loadVerifiedThumbnailFrame(root))
const sonic=pixels(source.width/2,source.height/2)
for(let y=0;y<sonic.height;y++)for(let x=0;x<sonic.width;x++) {
  const from=(y*2*source.width+x*2)*4
  source.data.copy(sonic.data,(y*sonic.width+x)*4,from,from+4)
}

// the act 2 shot, dimmed, w/ a navy panel for the wordmark on the right & speed streaks behind sonic on the left
const cover=pixels(480,360)
const navy=[4,12,35],blue=[15,63,169],cyan=[96,231,255],gold=[255,217,48],white=[255,255,255]
for(let y=0;y<360;y++)for(let x=0;x<480;x++) {
  const from=(Math.min(y,scene.height-1)*scene.width+x+80)*4
  scene.data.copy(cover.data,(y*480+x)*4,from,from+4)
}
cover.fill([[0,0],[480,0],[480,360],[0,360]],[...navy,65])
cover.fill([[275,0],[480,0],[480,360],[177,360]],[...navy,243])
cover.fill([[259,0],[267,0],[169,360],[161,360]],cyan)
for(const [x,y,w] of [[-24,132,202],[-15,171,190],[-40,213,212],[-15,246,185]]) {
  cover.slant(x,y,w,14,1.3,blue)
  cover.slant(x+18,y+3,w-30,3,1.3,cyan)
}

// a pixel silhouette separates the unmodified sprite from the busy masonry
const heroX=22,heroY=101,scale=6
for(const [radius,color] of [[1,navy],[0.5,white]] as const) {
  for(let y=0;y<sonic.height;y++)for(let x=0;x<sonic.width;x++)if(sonic.data[(y*sonic.width+x)*4+3]) {
    cover.rect(heroX+(x-radius)*scale,heroY+(y-radius)*scale,(1+radius*2)*scale,(1+radius*2)*scale,[...color])
  }
}
cover.blit(sonic,heroX,heroY,scale)
cover.type('MODERN',260,96,{scale:4,color:white,outline:navy,lean:0.25})
cover.type('SONIC',247,141,{scale:7,color:gold,outline:blue,lean:0.22})
for(let row=0;row<3;row++)cover.slant(267-row*7,211+row*10,160,3,0.5,[...cyan,220-row*50])
cover.fill([[0,286],[480,286],[480,360],[0,360]],navy)
cover.rect(0,286,480,5,gold)
cover.type('IN HYDROCITY',240,310,{scale:4,color:white,outline:blue,lean:0.18,align:'center'})

// the large copy doubles every pixel
const large=pixels(960,720)
large.blit(cover,0,0,2)
const output=resolve(root,'assets/release/hydrocity')
mkdirSync(output,{recursive:true})
writeFileSync(resolve(output,'thumbnail.png'),png(cover))
writeFileSync(resolve(output,'thumbnail-large.png'),png(large))
console.log('Wrote assets/release/hydrocity/thumbnail.png (480x360) and thumbnail-large.png (960x720)')
