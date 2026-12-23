// web/archive-reader.ts
// index an sb3 archive in place & unpack one checked entry at a time

import type {Pace} from './pace.ts'

type Bytes = Uint8Array<ArrayBuffer>
// unpack to exactly size bytes or throw. wrapped data has a zlib header & checksum
export type Inflate = (packed:Uint8Array, size:number, wrapped:boolean)=>Bytes

interface Entry {start:number, packed:number, size:number, crc:number, deflated:boolean}
export interface Archive {read:(name:string)=>Bytes}

const END=0x06054b50, END64=0x06064b50, LOCATOR64=0x07064b50, DIRECTORY=0x02014b50, LOCAL=0x04034b50
const CRC_TABLE=Int32Array.from({length:256},(_,n)=>{
  for(let bit=0;bit<8;bit++) n=n&1 ? 0xedb88320^(n>>>1) : n>>>1
  return n
})

function crc32(data:Uint8Array) {
  let crc=-1
  for(let i=0;i<data.length;i++) crc=(crc>>>8)^CRC_TABLE[(crc^data[i])&0xff]
  return (crc^-1)>>>0
}

// where the directory starts & ends & how many entries it holds
function findDirectory(view:DataView) {
  const damaged=()=>Error('The game archive is incomplete.')
  let end=view.byteLength-22
  while(end>=0&&view.getUint32(end,true)!==END) end--
  if(end<0) throw damaged()
  // an archive past 65,535 entries keeps the real count in a second end record
  if(end>=20&&view.getUint32(end-20,true)===LOCATOR64) {
    const at=Number(view.getBigUint64(end-12,true))
    if(at+56>end||view.getUint32(at,true)!==END64) throw damaged()
    const [count,length,start]=[32,40,48].map(field=>Number(view.getBigUint64(at+field,true)))
    if(start+length>at) throw damaged()
    return {count,start,limit:start+length}
  }
  const count=view.getUint16(end+10,true), length=view.getUint32(end+12,true), start=view.getUint32(end+16,true)
  if(start+length>end) throw damaged()
  return {count,start,limit:start+length}
}

function readEntry(view:DataView,at:number,name:string,limit:number):Entry {
  const damaged=()=>Error('The game archive is damaged at '+name+'.')
  const flags=view.getUint16(at+8,true), method=view.getUint16(at+10,true)
  const packed=view.getUint32(at+20,true), size=view.getUint32(at+24,true), local=view.getUint32(at+42,true)
  if(flags&1||(method!==0&&method!==8)||(method===0&&packed!==size)) throw damaged()
  if(local+30>limit||view.getUint32(local,true)!==LOCAL) throw damaged()
  const start=local+30+view.getUint16(local+26,true)+view.getUint16(local+28,true)
  if(start+packed>limit) throw damaged()
  return {start,packed,size,crc:view.getUint32(at+16,true),deflated:method===8}
}

export async function openArchive(buffer:ArrayBuffer,inflate:Inflate,pace:Pace):Promise<Archive> {
  const bytes=new Uint8Array(buffer), view=new DataView(buffer), text=new TextDecoder()
  const {count,start,limit}=findDirectory(view)
  const entries=new Map<string,Entry>()
  let at=start
  for(let i=0;i<count;i++) {
    if(at+46>limit||view.getUint32(at,true)!==DIRECTORY) throw Error('The game archive is damaged.')
    const length=view.getUint16(at+28,true)
    const name=text.decode(bytes.subarray(at+46,at+46+length))
    if(entries.has(name)) throw Error('The game archive holds '+name+' twice.')
    entries.set(name,readEntry(view,at,name,start))
    at+=46+length+view.getUint16(at+30,true)+view.getUint16(at+32,true)
    if(pace.due()) await pace.rest()
  }
  if(at!==limit) throw Error('The game archive is damaged.')
  return {
    read(name) {
      const entry=entries.get(name)
      if(!entry) throw Error('The game archive is missing '+name+'.')
      const packed=bytes.subarray(entry.start,entry.start+entry.packed)
      let data:Bytes
      try {data=entry.deflated ? inflate(packed,entry.size,false) : packed.slice()}
      catch {throw Error('The game archive is damaged at '+name+'.')}
      if(crc32(data)!==entry.crc) throw Error('The game archive is damaged at '+name+'.')
      return data
    }
  }
}
