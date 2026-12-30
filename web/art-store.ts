// web/art-store.ts
// turn archive images into renderer skins, one per image, center & resolution

import type {Archive,Inflate} from './archive-reader.ts'
import {decodePng,doublePixels} from './png-pixels.ts'

// a costume as project.json writes it
export interface CostumeSource {
  name:string
  assetId:string
  md5ext?:string
  dataFormat:string
  bitmapResolution?:number
  rotationCenterX:number
  rotationCenterY:number
}
interface Skin {
  skinId:number
  size:[number,number]
  // how many costumes show it
  uses:number
}

const pathOf=({md5ext,assetId,dataFormat}:CostumeSource)=>md5ext??assetId+'.'+dataFormat
const keyOf=(source:CostumeSource)=>
  [pathOf(source),source.rotationCenterX,source.rotationCenterY,source.bitmapResolution].join()

// a browser w/o image bitmaps decodes through an image element, as the vm does there
async function readImage(file:Uint8Array<ArrayBuffer>):Promise<ImageBitmap|HTMLImageElement> {
  const blob=new Blob([file],{type:'image/png'})
  if(typeof createImageBitmap==='function') return createImageBitmap(blob)
  const image=new Image(), url=URL.createObjectURL(blob)
  image.src=url
  try {await image.decode()}
  finally {URL.revokeObjectURL(url)}
  return image
}
function doubleImage(image:ImageBitmap|HTMLImageElement):ImageBitmap|HTMLCanvasElement {
  const width=image.width*2, height=image.height*2, offscreen=typeof OffscreenCanvas==='function'
  // the renderer copies a canvas that may be reused, which would round its partly clear pixels again
  const canvas=offscreen ? new OffscreenCanvas(width,height) :
    Object.assign(document.createElement('canvas'),{width,height,reusable:false})
  const context=canvas.getContext('2d') as CanvasRenderingContext2D
  context.imageSmoothingEnabled=false
  context.drawImage(image,0,0,width,height)
  return canvas instanceof HTMLCanvasElement ? canvas : canvas.transferToImageBitmap()
}
const close=(image:object)=>{if('close' in image) (image as ImageBitmap).close()}

export function createArtStore(renderer:any,archive:Archive,inflate:Inflate) {
  const skins=new Map<string,Skin|Promise<Skin>>(), canvases=new Map<string,ImageData>()

  // the browser frees ImageData late, so 120,000 of them would hold 600 MB. the renderer copies each one at once
  function canvas(width:number,height:number) {
    const key=width+'x'+height
    let image=canvases.get(key)
    if(!image) canvases.set(key,image=new ImageData(width,height))
    return image
  }

  // the renderer keeps a copy of each image for touch tests, which the game never makes
  function dropCopy(skinId:number) {
    const silhouette=renderer._allSkins[skinId]._silhouette
    silhouette._colorData=silhouette._lazyData=null
    silhouette._width=silhouette._height=0
  }
  // the vm draws every bitmap at resolution 2
  function centerOf({dataFormat,bitmapResolution,rotationCenterX,rotationCenterY}:CostumeSource):[number,number] {
    const scale=dataFormat!=='svg'&&bitmapResolution===1 ? 2 : 1
    return [rotationCenterX*scale,rotationCenterY*scale]
  }
  function bitmapSkin(image:any,source:CostumeSource):Skin {
    const [x,y]=centerOf(source), skinId=renderer.createBitmapSkin(image,2,[x/2,y/2])
    dropCopy(skinId)
    return {skinId,size:[image.width,image.height],uses:0}
  }
  function vectorSkin(file:Uint8Array,source:CostumeSource):Skin {
    const skinId=renderer.createSVGSkin(new TextDecoder().decode(file),centerOf(source))
    return {skinId,size:renderer.getSkinSize(skinId),uses:0}
  }
  // the browser's decoder, the same way the vm calls it
  async function browserSkin(file:Uint8Array<ArrayBuffer>,source:CostumeSource):Promise<Skin> {
    const image=await readImage(file)
    try {
      if(source.bitmapResolution!==1) return bitmapSkin(image,source)
      const doubled=doubleImage(image)
      try {return bitmapSkin(doubled,source)}
      finally {close(doubled)}
    } finally {close(image)}
  }
  function build(source:CostumeSource):Skin|Promise<Skin> {
    const path=pathOf(source), file=archive.read(path)
    if(source.dataFormat==='svg') return vectorSkin(file,source)
    const plain=decodePng(file,inflate,canvas)
    if(!plain) return browserSkin(file,source).catch(()=>{throw Error('The game archive is damaged at '+path+'.')})
    return bitmapSkin(source.bitmapResolution===1 ? doublePixels(plain,canvas) : plain,source)
  }

  // the vm's own costume record, w/o its image yet
  const blankId=renderer.createBitmapSkin(new ImageData(1,1),2,[0,0])
  function blank(source:CostumeSource):any {
    const [x,y]=centerOf(source)
    return {
      asset:null,assetId:source.assetId,name:source.name,md5:pathOf(source),dataFormat:source.dataFormat,
      skinId:blankId,size:[1,1],bitmapResolution:source.dataFormat==='svg' ? source.bitmapResolution : 2,
      rotationCenterX:x,rotationCenterY:y
    }
  }
  // only an image the browser has to decode makes this wait
  function fill(record:any,source:CostumeSource):void|Promise<void> {
    const key=keyOf(source)
    const put=(skin:Skin)=>{
      skins.set(key,skin)
      skin.uses++
      record.skinId=skin.skinId
      record.size=[...skin.size]
    }
    const skin=skins.get(key)??build(source)
    if(!(skin instanceof Promise)) return put(skin)
    skins.set(key,skin)
    return skin.then(put,error=>{
      if(skins.get(key)===skin) skins.delete(key)
      throw error
    })
  }
  // give back one fill's image. the renderer frees it once no costume shows it
  function drop(record:any,source:CostumeSource) {
    const key=keyOf(source), skin=skins.get(key) as Skin
    record.skinId=blankId
    record.size=[1,1]
    if(--skin.uses) return
    skins.delete(key)
    renderer.destroySkin(skin.skinId)
  }
  return {blankId,blank,fill,drop}
}
