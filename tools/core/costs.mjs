// tools/core/costs.mjs
// the cost rules the build checks an archive against & the reports recount: a scratch save's sent bytes & a costume's texture

// * the scratch editor re-serializes a project before its save, inlining each variable reporter record into the input
// that holds it; measured over three builds via vm.toJSON(), that leaves every other byte alone & saves 135 per record
export const VARIABLE_RECORD_SAVING=135
export const variableRecords=project=>project.targets.reduce((n,t)=>n+Object.values(t.blocks).filter(b=>!Array.isArray(b)&&b.opcode==='data_variable').length,0)
// * the toolkit's compiler already inlines those records & leaves out each block's empty inputs & fields & a false
// topLevel (agentic-scratch packages/ir/src/project/compact-project-json.ts); the editor writes each back, w/ its comma
const RESTORED_KEY_BYTES=Object.entries({inputs:'{}',fields:'{}',topLevel:'false'}).map(([key,value])=>[key,JSON.stringify(key).length+value.length+2])
export const restoredKeyBytes=project=>project.targets.reduce((n,t)=>n+Object.values(t.blocks).reduce((m,b)=>Array.isArray(b)?m:m+RESTORED_KEY_BYTES.reduce((k,[key,bytes])=>Object.hasOwn(b,key)?k:k+bytes,0),0),0)
export const sentBytes=(project,diskBytes)=>diskBytes-VARIABLE_RECORD_SAVING*variableRecords(project)+restoredKeyBytes(project)

// a png's pixels from its IHDR, decoded at 4 bytes a pixel
// * an svg (the backdrop, scratch's 2048 px fence) rasterizes only when drawn, at the draw's scale, so it counts none
export const pngPixels=(bytes,dataFormat)=>{
  if(dataFormat!=='png')return 0
  const header=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength)
  return header.getUint32(16)*header.getUint32(20)
}
// * the texture a costume record uploads: the vm upscales every resolution 1 bitmap 2x (nearest) at load, so it holds
// 16 bytes per png pixel, a resolution 2 bitmap 4; one texture per record, w/o any dedupe by asset
export const textureBytes=(bytes,costume)=>pngPixels(bytes,costume.dataFormat)*((costume.bitmapResolution??1)===1?16:4)
