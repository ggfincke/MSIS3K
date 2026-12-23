// tools/build/project-settings.mjs
// attach the game's turbowarp settings through the typed comment API

import {readFile} from 'node:fs/promises'
import {resolve} from 'node:path'
import {root,ir,edit,sha} from '../core/toolkit.mjs'
import {PROJECT_SETTINGS,SETTINGS_MARKER as MARKER} from '../core/engine.mjs'
import {ARCHIVE_LIMITS} from '../core/limits.mjs'

// this module & every repo module it imports, directly or through toolkit.mjs, which the settings receipt hashes & certify
// checks are all listed
export const SETTINGS_SOURCE_PATHS = Object.freeze(['tools/build/project-settings.mjs','tools/core/toolkit.mjs','tools/core/toolkit-root.mjs','tools/core/limits.mjs','tools/core/engine.mjs','engine/constants.json'])

// a note's procedureLabel: the prototype's proccode, the visible label w/ one %s or %b per parameter
export const editorNoteLabel=signature=>edit.canonicalProcedureSignatureV1(signature).proccode

// the fallback that reproduces the reference archives until the compiler's native notes (tools/build/layout.mjs
// editorSource) reach parity: notes identify the compiled prototype by its exact proccode, which also survives
// multi-zone namespacing
function attachEditorNotes(project,notes) {
  for(const note of notes) {
    const target=project.json.targets[note.targetIndex]
    if(!target)throw new Error('Editor note target is missing: '+note.targetIndex)
    const prototypes=Object.values(target.blocks).filter(block=>block.opcode==='procedures_prototype'&&block.mutation?.proccode===note.procedureLabel)
    if(prototypes.length!==1)throw new Error('Editor note requires one procedure: '+note.procedureLabel)
    const blockId=prototypes[0].parent,definition=target.blocks[blockId]
    if(definition?.opcode!=='procedures_definition')throw new Error('Editor note procedure definition is missing')
    if(definition.comment!==undefined) {
      const existing=target.comments?.[definition.comment]
      if(existing?.blockId===blockId&&existing.text===note.text)continue
      throw new Error('Conflicting editor comment: '+note.procedureLabel)
    }
    edit.applyCommentOperationV1(project,{targetIndex:note.targetIndex,blockId,operation:{
      kind:'comment.add',opId:'editor-note-'+note.procedureLabel,attachment:{kind:'attached'},text:note.text,
      layout:{x:note.workspace?.x??definition.x+700,y:note.workspace?.y??definition.y,width:360,height:180,minimized:false},
      expectedCommentMapState:edit.commentMapStateV1(project,note.targetIndex),
    }})
  }
}

export async function applyProjectSettings(bytes,settings=PROJECT_SETTINGS,editorNotes=[])
{
  const text=JSON.stringify(settings)+MARKER
  const project=await ir.ProjectIR.fromSb3(bytes,{limits:ARCHIVE_LIMITS})
  const targetIndex=project.json.targets.findIndex(target=>target.isStage)
  if(targetIndex<0)throw new Error('Project settings require a stage')
  const matches=project.json.targets.flatMap((target,index)=>Object.entries(target.comments??{}).filter(([,comment])=>comment.text.includes(MARKER)).map(([id,comment])=>({targetIndex:index,id,comment})))
  let commentId=matches[0]?.id
  if(matches.length)
  {
    if(matches.length!==1||matches[0].targetIndex!==targetIndex||matches[0].comment.blockId!=null||matches[0].comment.text!==text)throw new Error('Conflicting TurboWarp configuration comment; preserve and resolve it before building')
  }
  else
  {
    // the resolved primitive guards the current map and allocates a deterministic collision-free ID
    const expectedCommentMapState=edit.commentMapStateV1(project,targetIndex)
    const result=edit.applyCommentOperationV1(project,{targetIndex,operation:{
      kind:'comment.add',opId:'sa3-project-settings',attachment:{kind:'detached'},text,
      layout:{x:0,y:-180,width:440,height:120,minimized:true},expectedCommentMapState,
    }})
    commentId=result.commentId
  }
  attachEditorNotes(project,editorNotes)
  const candidateBytes=matches.length&&!editorNotes.length?bytes:await project.toSb3()
  const sourceFiles=await Promise.all(SETTINGS_SOURCE_PATHS.map(async path=>{
    const source=await readFile(resolve(root,path))
    return {path,sha256:sha(source),byteLength:source.length}
  }))
  return {candidateBytes,receipt:{schemaVersion:1,kind:'sa3-project-settings',api:'@scratch-agent/ir/edit.applyCommentOperationV1',
    inputSha256:sha(bytes),outputSha256:sha(candidateBytes),inputByteLength:bytes.length,outputByteLength:candidateBytes.length,
    settings,targetIndex,commentId,commentText:text,alreadyConfigured:matches.length===1,sourceFiles,
    ...(editorNotes.length?{editorNotes}:{})}}
}
