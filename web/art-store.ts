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
interface Skin {skinId:number, size:[number,number]}

const pathOf=({md5ext,assetId,dataFormat}:CostumeSource)=>md5ext??assetId+'.'+dataFormat

export function createArtStore(renderer:any,archive:Archive,inflate:Inflate) {
  const skins=new Map<string,Skin>(), canvases=new Map<string,ImageData>()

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
    return {skinId,size:[image.width,image.height]}
  }
  function vectorSkin(file:Uint8Array,source:CostumeSource):Skin {
    const skinId=renderer.createSVGSkin(new TextDecoder().decode(file),centerOf(source))
    return {skinId,size:renderer.getSkinSize(skinId)}
  }
  // the browser's decoder, the same way the vm calls it
  async function browserSkin(file:Uint8Array<ArrayBuffer>,source:CostumeSource):Promise<Skin> {
    const image=await createImageBitmap(new Blob([file],{type:'image/png'}))
    if(source.bitmapResolution!==1) return bitmapSkin(image,source)
    const doubled=new OffscreenCanvas(image.width*2,image.height*2), context=doubled.getContext('2d')!
    context.imageSmoothingEnabled=false
    context.drawImage(image,0,0,doubled.width,doubled.height)
    return bitmapSkin(doubled.transferToImageBitmap(),source)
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
    const key=[pathOf(source),source.rotationCenterX,source.rotationCenterY,source.bitmapResolution].join()
    const put=(skin:Skin)=>{
      skins.set(key,skin)
      record.skinId=skin.skinId
      record.size=[...skin.size]
    }
    const skin=skins.get(key)??build(source)
    return skin instanceof Promise ? skin.then(put) : put(skin)
  }
  return {blank,fill}
}
