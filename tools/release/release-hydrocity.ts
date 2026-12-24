// tools/release/release-hydrocity.ts
// package the standalone two-act scratch archive w/ its cover, compacted block ids, upload copy & exact hashes

import '../verify/entry.ts'
import {readFile,writeFile,mkdir} from 'node:fs/promises'
import {resolve,join} from 'node:path'
import {createHash} from 'node:crypto'
import {evaluation,ir,media,root,sha} from '../core/toolkit.mjs'
import {ARCHIVE_LIMITS,RESOURCE_PROFILE} from '../core/limits.mjs'
import {readPointer} from '../core/archives.mjs'
import {checkCertificationReceipt} from '../certify/certification-profile.mjs'
import {sentBytes} from '../core/costs.mjs'
import {scratchExtensionProblems} from '../core/turbowarp-extensions.mjs'
import {TIERS} from '../core/tiers.mjs'
import {readPng} from '../build/raster.mjs'
import {checkToolboxIds} from '../build/configure-archive.mjs'
import {zoneBuildRunId} from '../build/build-inputs.mjs'
import {COMPACT_PACK_OPTIONS,savedBytes,largestAsset,checkSiteLimits} from '../compact/compact-scratch-upload.ts'

const [option,value]=process.argv.slice(2)
if(option!=='--out'||!value||process.argv.length!==4)throw new Error('Use --out NEW_DIRECTORY')
const out=resolve(value),assets=join(root,'assets/release/hydrocity'),title='Modern Sonic in Hydrocity'
const zoneRoot=join(root,'zones/hydrocity'),id='scratch-act12-standalone'
// the manifest's standalone archive (zones/hydrocity/manifest.json): both acts, no code entry or next-zone hand-off
const {pointer,path,bytes,pointerSha256}=await readPointer(zoneRoot,id)
if(pointer.profile!=='scratch'||JSON.stringify(pointer.acts)!=='[1,2]')throw new Error('Expected the two-act Scratch build')
// the strict preflight covers today's files. the same run id means the build was made from exactly these
if(pointer.buildRunId!==await zoneBuildRunId('hydrocity',{released:true}))throw new Error('The standalone archive was built from other inputs than the checkout holds now. Build and certify it again')
// * only bytes the zone's latest certification verified are released: its run retained this exact receipt, and it holds a
// verified record (tools/certify/verify-final.ts) of this standalone archive naming these final bytes & this pointer file
const certificationBytes=await readFile(join(zoneRoot,'evidence/latest-certification.json')),certification=JSON.parse(certificationBytes.toString('utf8'))
if(certification.status!=='structurally-certified'||!pointer.buildRunId||certification.buildRunId!==pointer.buildRunId)throw new Error('The '+id+' build (run '+pointer.buildRunId+') is not the latest certified run ('+certification.buildRunId+', '+certification.status+'); build and certify Hydrocity')
const certificationReceipt=await checkCertificationReceipt(zoneRoot,certification,certificationBytes)
const record=certification.profileVerification?.[id]
if(record?.status!=='verified'||record.finalSha256!==sha(bytes)||record.pointerSha256!==pointerSha256)throw new Error('The latest certification holds no verified record of these '+id+' bytes and pointer; certify Hydrocity')
const {projectJsonText,assets:archiveAssets}=await media.unpackSb3(bytes,{limits:ARCHIVE_LIMITS}),project=JSON.parse(projectJsonText)
if(project.targets.some((target:{name:string})=>target.name==='S3K Code'))throw new Error('The scratch-act12-standalone build holds the code sprite; rebuild Hydrocity')
const projectJsonBytes=Buffer.byteLength(JSON.stringify(project)),projectJsonBytesSent=sentBytes(project,projectJsonBytes)

// tools/release/hydrocity-thumbnail.ts draws the cover & its doubled copy
const thumbnail=await readFile(join(assets,'thumbnail.png')),image=readPng(thumbnail)
if(image.width!==480||image.height!==360)throw new Error('The cover must be 480x360')
const assetId=createHash('md5').update(thumbnail).digest('hex'),md5ext=assetId+'.png'
const block=(opcode:string,next:string|null,parent:string|null,fields:Record<string,[string,null]>={},topLevel=false)=>({opcode,next,parent,inputs:{},fields,shadow:false,topLevel,...(topLevel?{x:40,y:40}:{})})

// the cover shows over the stage until the green flag hides it; after stopping play, the editor's loose show stack
// restores it for a scratch save, whose stage becomes the project's thumbnail
project.targets.push({
  isStage:false,name:'Thumbnail',variables:{},lists:{},broadcasts:{},
  blocks:{
    cover_flag:block('event_whenflagclicked','cover_hide',null,{},true),
    cover_hide:block('looks_hide',null,'cover_flag'),
    cover_show:{...block('looks_show','cover_front',null,{},true),y:160},
    cover_front:block('looks_gotofrontback',null,'cover_show',{FRONT_BACK:['front',null]}),
  },
  comments:{},currentCostume:0,
  costumes:[{assetId,name:'Hydrocity cover',bitmapResolution:1,md5ext,dataFormat:'png',rotationCenterX:240,rotationCenterY:180}],
  sounds:[],volume:100,layerOrder:Math.max(...project.targets.map((target:{layerOrder?:number})=>target.layerOrder??0))+1,
  visible:true,x:0,y:0,size:100,direction:90,draggable:false,rotationStyle:"don't rotate",
})
const problems=scratchExtensionProblems(project)
if(problems.length)throw new Error('Unsupported Scratch content: '+problems.join(', '))

// lossless compaction, then post-mutation admission, schema/graph inspection, lossless round-trip & site tier caps
const covered=JSON.stringify(project),{project:compacted,blocks}=ir.compactProjectIds(project,{blocks:true,declarations:false,comments:false,arguments:false,verifyReferences:true}),json=JSON.stringify(compacted)
checkToolboxIds(compacted)
const packedAssets=[...archiveAssets,{path:md5ext,bytes:thumbnail}]
const packed=await media.packSb3(json,packedAssets,COMPACT_PACK_OPTIONS)
const artifact=Buffer.from(packed.buffer,packed.byteOffset,packed.byteLength),saved=await savedBytes(artifact),asset=largestAsset(packedAssets)
checkSiteLimits(saved,asset)
const admitted=await media.admitSb3ForEdit(artifact,{limits:ARCHIVE_LIMITS,resourceProfile:RESOURCE_PROFILE})
const inspected=await evaluation.inspectSelectedProjectFromAdmittedSb3(artifact,admitted.archive,{turboWarpOnly:false})
if(!inspected.canRun||inspected.stages.schema==='failed'||inspected.stages.graph==='failed')throw new Error('Post-cover Scratch archive failed toolkit inspection')
const roundtrip=await ir.roundTripAdmittedSb3(artifact,admitted.archive,{limits:ARCHIVE_LIMITS})
if(!roundtrip.result.lossless||!roundtrip.result.contentExact)throw new Error('Post-cover Scratch archive failed exact round-trip verification')
const limits=TIERS.site.hostLimits

const archiveName=title+'.sb3'
const files=new Map<string,Buffer>([
  [archiveName,artifact],
  ['thumbnail.png',thumbnail],
  ['thumbnail-large.png',await readFile(join(assets,'thumbnail-large.png'))],
  ['UPLOAD.md',await readFile(join(root,'tools/release/UPLOAD.md'))],
  ['CREDITS.md',await readFile(join(root,'CREDITS.md'))],
])
const receipt={
  schemaVersion:1,title,acts:[1,2],profile:'scratch',stage:{width:480,height:360,fps:30},
  source:{path,sha256:pointer.sha256,pointerSha256,buildRunId:pointer.buildRunId,certification:certificationReceipt,projectJsonBytes,projectJsonBytesSent},
  archive:{file:archiveName,sha256:sha(artifact),byteLength:artifact.length},
  thumbnail:{file:'thumbnail.png',sha256:sha(thumbnail),width:480,height:360,method:'hand composition of the game\'s own pixel art (tools/release/hydrocity-thumbnail.ts)'},
  changes:['a cover sprite that hides on the green flag; after stopping play, click its loose show stack to restore it','block ids shortened (lossless; every target round-trips exactly)'],
  compaction:{blocks,projectJsonBytesBefore:Buffer.byteLength(covered),projectJsonBytesAfter:Buffer.byteLength(json),projectJsonBytesSentBefore:sentBytes(project,Buffer.byteLength(covered)),projectJsonBytesSentAfter:sentBytes(compacted,Buffer.byteLength(json)),scratchSavedJsonBytes:saved},
  limits:{projectJsonSentBytes:limits.projectJsonSentBytes,largestAsset:asset,assetBytes:limits.assetBytes},
  verification:'the source build run\'s certification verified the source archive, and this script re-verifies the post-cover compacted bytes via toolkit admission, Scratch-official schema & graph inspection, exact project-and-media round trip, extension rules & site limits; check gameplay separately by replaying tapes against the source archive (tools/README.md)',
}
files.set('release.json',Buffer.from(JSON.stringify(receipt,null,2)+'\n'))
files.set('SHA256SUMS',Buffer.from([...files].map(([name,data])=>sha(data)+'  '+name).join('\n')+'\n'))

// a release gets a new directory, so rerunning cannot replace an earlier export
await mkdir(out)
for(const [name,data] of files)await writeFile(join(out,name),data,{flag:'wx'})
console.log(JSON.stringify({out,...receipt},null,2))
