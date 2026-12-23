// tools/build/configure-archive.mjs
// the passes that turn a compiled archive into the final one: the project settings, then a capped tier's shortened ids

import {ir,media,sha} from '../core/toolkit.mjs'
import {ARCHIVE_LIMITS} from '../core/limits.mjs'
import {applyProjectSettings} from './project-settings.mjs'
import {COMPACT_IDS_OPTIONS,COMPACT_PACK_OPTIONS} from '../core/compact-options.ts'

// fail on a compacted id the scratch or turbowarp toolbox also uses: the editor looks its own blocks up by id in the open
// sprite, so a project block or variable under one of those ids breaks the palette
export function checkToolboxIds(project) {
  const clashes=project.targets.flatMap(target=>['blocks','variables','lists','broadcasts'].flatMap(kind=>
    Object.keys(target[kind]??{}).filter(id=>ir.RESERVED_TOOLBOX_BLOCK_IDS.has(id)).map(id=>target.name+' '+kind+' '+id)))
  if(clashes.length)throw new Error('Compacted ids clash with the editor toolbox: '+clashes.join(', '))
}

// shorten internal block & declaration ids through the toolkit's checked inverse maps & zip64-aware packer
// the source order, visible names, literal values & assets stay unchanged
// * renamed holds each target's renames in the toolkit's remap shape ({blocks}, old -> new); comments keep their ids
export async function compactIds(bytes) {
  const {projectJsonText,assets}=await media.unpackSb3(bytes,{limits:ARCHIVE_LIMITS})
  const renamed=new Map()
  const {project,blocks,declarations}=ir.compactProjectIds(JSON.parse(projectJsonText),{
    ...COMPACT_IDS_OPTIONS,onBlockIds:(index,ids)=>renamed.set(index,{blocks:ids}),
  })
  checkToolboxIds(project)
  const candidateBytes=await media.packSb3(JSON.stringify(project),assets,COMPACT_PACK_OPTIONS)
  return {candidateBytes,renamed,receipt:{inputSha256:sha(bytes),outputSha256:sha(candidateBytes),blocks,declarations}}
}

// the project settings applied to a compiled archive, then (for a tier w/ a project.json cap) its block ids shortened
// * the build's compile key hashes this module & every module it imports, and certify replays it on every pointer
export async function configureArchive(bytes,settings,compact,editorNotes=[]) {
  const settled=await applyProjectSettings(bytes,settings,editorNotes)
  if(!compact)return settled
  const compacted=await compactIds(settled.candidateBytes)
  return {candidateBytes:compacted.candidateBytes,receipt:settled.receipt,compaction:compacted.receipt,renamed:compacted.renamed}
}
