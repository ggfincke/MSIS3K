// tools/compact/compact-scratch-upload.ts
// shorten a scratch archive's internal ids through the toolkit, losslessly, and measure the json scratch's editor would save against the site cap

import '../verify/entry.ts'
import {readFile,writeFile} from 'node:fs/promises'
import {resolve} from 'node:path'
import {ir,media,sha} from '../core/toolkit.mjs'
import {ARCHIVE_LIMITS} from '../core/limits.mjs'
import {TIERS} from '../core/tiers.mjs'
import {checkToolboxIds} from '../build/configure-archive.mjs'
import {createVanillaVm,loadQuietly} from '../replay/vanilla-vm.ts'
import {COMPACT_IDS_OPTIONS,COMPACT_PACK_OPTIONS} from '../core/compact-options.ts'

export {COMPACT_PACK_OPTIONS}

type AssetEntry={path:string;bytes:Uint8Array}

// the project.json scratch's editor would save: vanilla scratch-vm's re-serialization of the loaded archive
export async function savedBytes(archive:Uint8Array) {
  const vm=createVanillaVm()
  await loadQuietly(vm,archive)
  return Buffer.byteLength(vm.toJSON())
}

// the largest asset entry & its bytes
export function largestAsset(assets:readonly AssetEntry[]) {
  let largest={name:'',bytes:0}
  for(const entry of assets) {
    const bytes=entry.bytes.byteLength
    if(bytes>largest.bytes)largest={name:entry.path,bytes}
  }
  return largest
}

// the site tier's host caps (tools/core/tiers.mjs), which a compacted archive must meet
export function checkSiteLimits(saved:number,asset:{name:string;bytes:number}) {
  const limits=TIERS.site.hostLimits
  if(limits.projectJsonSentBytes===undefined||limits.assetBytes===undefined)throw new Error('Missing Scratch site upload limits')
  if(saved>limits.projectJsonSentBytes)throw new Error('Scratch would save '+saved+' bytes of project.json, above its '+limits.projectJsonSentBytes+' byte cap')
  if(asset.bytes>limits.assetBytes)throw new Error('Scratch would refuse '+asset.name+' at '+asset.bytes+' bytes, above its '+limits.assetBytes+' byte asset cap')
}

// node tools/compact/compact-scratch-upload.ts INPUT.sb3 OUTPUT.sb3 writes the compacted archive & OUTPUT.sb3.json, its receipt,
// both exclusively; every asset passes through unchanged
if(import.meta.main) {
  const [input,output]=process.argv.slice(2)
  if(!input||!output||process.argv.length!==4)throw new Error('Use INPUT.sb3 OUTPUT.sb3')
  const source=await readFile(resolve(input))
  const {projectJsonText:before,assets}=await media.unpackSb3(source,{limits:ARCHIVE_LIMITS})
  const {project,blocks,declarations}=ir.compactProjectIds(JSON.parse(before),COMPACT_IDS_OPTIONS)
  checkToolboxIds(project)
  const after=JSON.stringify(project)
  const candidate=await media.packSb3(after,assets,COMPACT_PACK_OPTIONS)
  const saved=await savedBytes(candidate),asset=largestAsset(assets)
  checkSiteLimits(saved,asset)
  const receipt={source:resolve(input),sourceSha256:sha(source),sha256:sha(candidate),blocks,declarations,projectJsonBytesBefore:Buffer.byteLength(before),projectJsonBytesAfter:Buffer.byteLength(after),scratchSavedJsonBytes:saved,largestAsset:asset,archiveBytes:candidate.byteLength}
  await writeFile(resolve(output),candidate,{flag:'wx'})
  await writeFile(resolve(output)+'.json',JSON.stringify(receipt,null,2)+'\n',{flag:'wx'})
  console.log(JSON.stringify(receipt,null,2))
}
