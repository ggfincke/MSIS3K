// web/png-pixels.ts
// unpack the plain png files the game's art tools write, w/o the browser's image queue

import type {Inflate} from './archive-reader.ts'

export interface Pixels {width:number, height:number, data:Uint8ClampedArray<ArrayBuffer>}
// where to put an image's pixels, so the caller can reuse the memory
export type Canvas = (width:number, height:number)=>Pixels

const HEAD=33, FRAME=12, NAMES={header:0x49484452,data:0x49444154,end:0x49454e44}
// a full screen of pixels takes longer than a frame of play can spare, & the browser unpacks one off the page's thread
const LARGE=1<<17

/**
 * Decode a small 8-bit rgba png with one data chunk, no row filters & only clear or solid pixels.
 *
 * Returns null for any other png. The browser has to decode those, since its rounding of partly clear
 * pixels & its color handling can't be matched here.
 */
export function decodePng(file:Uint8Array<ArrayBuffer>,inflate:Inflate,canvas:Canvas):Pixels|null {
  const view=new DataView(file.buffer,file.byteOffset,file.length)
  if(file.length<HEAD+2*FRAME||view.getUint32(0)!==0x89504e47||view.getUint32(4)!==0x0d0a1a0a) return null
  if(view.getUint32(8)!==13||view.getUint32(12)!==NAMES.header) return null
  // depth 8, rgba, & the standard compression, filter & interlace methods
  if(view.getUint32(24)!==0x08060000||file[28]!==0) return null
  const width=view.getUint32(16), height=view.getUint32(20), length=view.getUint32(HEAD), end=HEAD+FRAME+length
  if(!width||!height||width*height>LARGE||view.getUint32(HEAD+4)!==NAMES.data) return null
  if(end+FRAME!==file.length||view.getUint32(end)!==0||view.getUint32(end+4)!==NAMES.end) return null
  const stride=width*4
  let rows:Uint8Array
  try {rows=inflate(file.subarray(HEAD+8,HEAD+8+length),(stride+1)*height,true)}
  catch {return null}
  const pixels=canvas(width,height), {data}=pixels
  for(let y=0;y<height;y++) {
    const from=y*(stride+1)
    if(rows[from]!==0) return null
    data.set(rows.subarray(from+1,from+1+stride),y*stride)
  }
  for(let i=3;i<data.length;i+=4) if(data[i]!==0&&data[i]!==255) return null
  return pixels
}

// the vm doubles a resolution 1 image, so every costume ends up at resolution 2
export function doublePixels({width,height,data}:Pixels,canvas:Canvas):Pixels {
  const pixels=canvas(width*2,height*2)
  const from=new Uint32Array(data.buffer), to=new Uint32Array(pixels.data.buffer)
  for(let y=0;y<height*2;y++) for(let x=0;x<width*2;x++) to[y*width*2+x]=from[(y>>1)*width+(x>>1)]
  return pixels
}
