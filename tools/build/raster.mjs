// tools/build/raster.mjs
// the rgba canvas, png encode & decode and the hud panel fit the build & release tools draw with (engine/presentation/raster.py's)

import {deflateSync,inflateSync} from 'node:zlib'

// 2, 5 & 8 are drawn apart from Z, S & B (a hooked 2 on a flat base, a flag-topped 5, an 8 pinched above its waist), since
// players copy a code by hand
const glyphs = {
  A: ['01110','10001','10001','11111','10001','10001','10001'], B: ['11110','10001','10001','11110','10001','10001','11110'],
  C: ['01111','10000','10000','10000','10000','10000','01111'], D: ['11110','10001','10001','10001','10001','10001','11110'],
  E: ['11111','10000','10000','11110','10000','10000','11111'], F: ['11111','10000','10000','11110','10000','10000','10000'],
  G: ['01111','10000','10000','10111','10001','10001','01111'], H: ['10001','10001','10001','11111','10001','10001','10001'],
  I: ['111','010','010','010','010','010','111'], J: ['00111','00010','00010','00010','10010','10010','01100'],
  K: ['10001','10010','10100','11000','10100','10010','10001'], L: ['10000','10000','10000','10000','10000','10000','11111'],
  M: ['10001','11011','10101','10101','10001','10001','10001'], N: ['10001','11001','10101','10011','10001','10001','10001'],
  O: ['01110','10001','10001','10001','10001','10001','01110'], P: ['11110','10001','10001','11110','10000','10000','10000'],
  Q: ['01110','10001','10001','10001','10101','10010','01101'], R: ['11110','10001','10001','11110','10100','10010','10001'],
  S: ['01111','10000','10000','01110','00001','00001','11110'], T: ['11111','00100','00100','00100','00100','00100','00100'],
  U: ['10001','10001','10001','10001','10001','10001','01110'], V: ['10001','10001','10001','10001','10001','01010','00100'],
  W: ['10001','10001','10001','10101','10101','10101','01010'], X: ['10001','10001','01010','00100','01010','10001','10001'],
  Y: ['10001','10001','01010','00100','00100','00100','00100'], Z: ['11111','00001','00010','00100','01000','10000','11111'],
  0: ['01110','10001','10011','10101','11001','10001','01110'], 1: ['00100','01100','00100','00100','00100','00100','01110'],
  2: ['01110','10001','10001','00010','00100','01000','11111'], 3: ['11110','00001','00001','01110','00001','00001','11110'],
  4: ['00010','00110','01010','10010','11111','00010','00010'], 5: ['11111','10000','11110','00001','00001','10001','01110'],
  6: ['01110','10000','10000','11110','10001','10001','01110'], 7: ['11111','00001','00010','00100','01000','01000','01000'],
  8: ['01110','10001','01010','01110','10001','10001','01110'], 9: ['01110','10001','10001','01111','00001','00001','01110'],
  ':': ['0','1','1','0','1','1','0'], '/': ['00001','00001','00010','00100','01000','10000','10000'],
  '-': ['00000','00000','00000','11111','00000','00000','00000'], '.': ['0','0','0','0','0','1','1'],
  '+': ['000','010','010','111','010','010','000'], ' ': ['000','000','000','000','000','000','000'],
  '&': ['01100','10010','10100','01000','10101','10010','01101'], '!': ['1','1','1','1','1','0','1'],
  ',': ['00','00','00','00','01','01','10'], '(': ['01','10','10','10','10','10','01'], ')': ['10','01','01','01','01','01','10'],
}

// use an original tiny bitmap font so ui art remains reproducible without system fonts
export function pixels(width, height) {
  const data = Buffer.alloc(width * height * 4)
  const rect = (x, y, w, h, color) => {
    for (let py = Math.max(0, y); py < Math.min(height, y + h); py++) {
      for (let px = Math.max(0, x); px < Math.min(width, x + w); px++) {
        const offset = (py * width + px) * 4
        data[offset] = color[0]; data[offset + 1] = color[1]; data[offset + 2] = color[2]; data[offset + 3] = color[3] ?? 255
      }
    }
  }
  const textWidth = (text, scale = 1) => [...text.toUpperCase()].reduce((sum, ch) => sum + ((glyphs[ch] ?? glyphs[' '])[0].length + 1) * scale, -scale)
  const text = (value, x, y, scale = 1, color = [255,255,255]) => {
    for (const ch of value.toUpperCase()) {
      const glyph = glyphs[ch] ?? glyphs[' ']
      glyph.forEach((row, py) => [...row].forEach((on, px) => { if (on === '1') rect(x + px * scale, y + py * scale, scale, scale, color) }))
      x += (glyph[0].length + 1) * scale
    }
  }
  const centerText = (value, y, scale, color) => text(value, Math.round((width - textWidth(value, scale)) / 2), y, scale, color)
  // the menu art layers translucent shapes, so these blend source-over instead of replacing
  const blend = (x, y, [r, g, b, a = 255]) => {
    if (x < 0 || y < 0 || x >= width || y >= height || !a) return
    const offset = (y * width + x) * 4, sa = a / 255, da = data[offset + 3] / 255 * (1 - sa), out = sa + da
    data[offset] = Math.round((r * sa + data[offset] * da) / out); data[offset + 1] = Math.round((g * sa + data[offset + 1] * da) / out)
    data[offset + 2] = Math.round((b * sa + data[offset + 2] * da) / out); data[offset + 3] = Math.round(out * 255)
  }
  // paint is a colour or (x,y) => colour; a pixel is inside when its centre is
  const fill = (points, paint) => {
    const xs = points.map(p => p[0]), ys = points.map(p => p[1])
    for (let y = Math.max(0, Math.floor(Math.min(...ys))); y < Math.min(height, Math.ceil(Math.max(...ys))); y++)
      for (let x = Math.max(0, Math.floor(Math.min(...xs))); x < Math.min(width, Math.ceil(Math.max(...xs))); x++)
        if (insidePolygon(points, x + 0.5, y + 0.5)) blend(x, y, typeof paint === 'function' ? paint(x, y) : paint)
  }
  // a parallelogram leaning right by lean x its height
  const slant = (x, y, w, h, lean, paint) => fill([[x + h * lean, y], [x + w + h * lean, y], [x + w, y + h], [x, y + h]], paint)
  const disc = (cx, cy, r, color) => fill(Array.from({ length: 48 }, (_, i) => [cx + r * Math.cos(i * Math.PI / 24), cy + r * Math.sin(i * Math.PI / 24)]), color)
  // an rgba image drawn at an integer scale
  const blit = (image, x, y, scale = 1) => {
    for (let sy = 0; sy < image.height; sy++) for (let sx = 0; sx < image.width; sx++) {
      const offset = (sy * image.width + sx) * 4, color = [...image.data.subarray(offset, offset + 4)]
      if (color[3]) for (let py = 0; py < scale; py++) for (let px = 0; px < scale; px++) blend(x + sx * scale + px, y + sy * scale + py, color)
    }
  }
  // the menus' italic: each pixel row of the glyphs shifts right by lean x its height above the baseline, under an optional
  // outline one glyph pixel wide or else a 1 px drop shadow (null for dark text on light chips); align takes 'left',
  // 'center' or 'right' of x. at 1x every shifted row moves a whole glyph pixel and breaks the strokes, so it leans half
  const slope = (scale, lean) => scale === 1 ? lean / 2 : lean
  const styledWidth = (value, scale = 1, lean = 0) => textWidth(value, scale) + Math.round(slope(scale, lean) * 7 * scale)
  const type = (value, x, y, { scale = 1, color = [255,255,255], lean = 0, outline = null, shadow = [4,8,28], align = 'left' } = {}) => {
    const full = styledWidth(value, scale, lean)
    lean = slope(scale, lean)
    x = align === 'center' ? Math.round(x - full / 2) : align === 'right' ? x - full : x
    const ink = (ox, oy, tone) => {
      let at = x + ox
      for (const ch of value.toUpperCase()) {
        const glyph = glyphs[ch] ?? glyphs[' ']
        glyph.forEach((row, py) => [...row].forEach((on, px) => {
          if (on === '1') for (let sy = 0; sy < scale; sy++) {
            const line = py * scale + sy
            rect(at + px * scale + Math.round(lean * (7 * scale - 1 - line)), y + oy + line, scale, 1, tone)
          }
        }))
        at += (glyph[0].length + 1) * scale
      }
    }
    if (outline) for (const [ox, oy] of [[-1,-1],[0,-1],[1,-1],[-1,0],[1,0],[-1,1],[0,1],[1,1]]) ink(ox * scale, oy * scale, outline)
    else if (shadow) ink(1, 1, shadow)
    ink(0, 0, color)
    return full
  }
  return { width, height, data, rect, text, centerText, textWidth, blend, fill, slant, disc, blit, styledWidth, type }
}

function crc32(data) {
  let crc = 0xffffffff
  for (const byte of data) {
    crc ^= byte
    for (let bit = 0; bit < 8; bit++) crc = crc & 1 ? (crc >>> 1) ^ 0xedb88320 : crc >>> 1
  }
  return (crc ^ 0xffffffff) >>> 0
}

export function png(canvas) {
  const chunk = (type, bytes) => {
    const name = Buffer.from(type), length = Buffer.alloc(4), checksum = Buffer.alloc(4)
    length.writeUInt32BE(bytes.length); checksum.writeUInt32BE(crc32(Buffer.concat([name, bytes])))
    return Buffer.concat([length, name, bytes, checksum])
  }
  const header = Buffer.alloc(13)
  header.writeUInt32BE(canvas.width, 0); header.writeUInt32BE(canvas.height, 4); header[8] = 8; header[9] = 6
  const scanlines = Buffer.alloc((canvas.width * 4 + 1) * canvas.height)
  for (let y = 0; y < canvas.height; y++) canvas.data.copy(scanlines, y * (canvas.width * 4 + 1) + 1, y * canvas.width * 4, (y + 1) * canvas.width * 4)
  return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]), chunk('IHDR', header), chunk('IDAT', deflateSync(scanlines)), chunk('IEND', Buffer.alloc(0))])
}

// a png's idat bodies in order, plus its palette & transparency chunks (null & empty when it holds none)
function pngChunks(bytes) {
  const chunks=[]
  let palette=null,alpha=Buffer.alloc(0)
  for(let at=8;at<bytes.length;) {
    const length=bytes.readUInt32BE(at),type=bytes.toString('latin1',at+4,at+8),body=bytes.subarray(at+8,at+8+length)
    if(type==='IDAT')chunks.push(body)
    if(type==='PLTE')palette=body
    if(type==='tRNS')alpha=body
    at+=length+12
  }
  return {chunks,palette,alpha}
}

// the samples of inflated scanlines once each line's filter is undone (step bytes per pixel)
function unfilterScanlines(raw,width,height,step) {
  const stride=width*step,samples=Buffer.alloc(stride*height)
  for(let y=0;y<height;y++) {
    const filter=raw[y*(stride+1)],line=raw.subarray(y*(stride+1)+1,(y+1)*(stride+1))
    for(let x=0;x<stride;x++) {
      const left=x<step?0:samples[y*stride+x-step],up=y?samples[(y-1)*stride+x]:0,corner=x<step||!y?0:samples[(y-1)*stride+x-step]
      const p=left+up-corner,pa=Math.abs(p-left),pb=Math.abs(p-up),pc=Math.abs(p-corner)
      const predictor=[0,left,up,(left+up)>>1,pa<=pb&&pa<=pc?left:pb<=pc?up:corner][filter]
      samples[y*stride+x]=(line[x]+predictor)&255
    }
  }
  return samples
}

// decode the 8-bit rgba pngs this file writes and the preserved hud panel uses, and the engine's 8-bit indexed art
export function readPng(input) {
  const bytes=Buffer.from(input.buffer,input.byteOffset,input.byteLength)
  const width=bytes.readUInt32BE(16),height=bytes.readUInt32BE(20),indexed=bytes[25]===3
  if(bytes[24]!==8||(bytes[25]!==6&&!indexed)||bytes[28]!==0)throw new Error('Only 8-bit non-interlaced rgba or indexed pngs are supported')
  const {chunks,palette,alpha}=pngChunks(bytes)
  const samples=unfilterScanlines(inflateSync(Buffer.concat(chunks)),width,height,indexed?1:4)
  if(!indexed)return {width,height,data:samples}
  // an indexed pixel takes its palette colour, opaque unless tRNS lists its index
  const data=Buffer.alloc(width*height*4)
  samples.forEach((index,i)=>{palette.copy(data,i*4,index*3,index*3+3);data[i*4+3]=index<alpha.length?alpha[index]:255})
  return {width,height,data}
}

// the preserved hud panel is 640 px wide: a narrower view keeps its centre, then restores the rings label over the
// cropped left edge; a wider view keeps both halves and fills the middle w/ the panel's centre column
export function hudPanelFor(view,bytes) {
  if(view.width===640)return bytes
  const source=readPng(bytes),canvas=pixels(view.width,source.height),crop=(source.width-view.width)/2
  const half=source.width/2,pad=-crop
  for(let y=0;y<source.height;y++)for(let x=0;x<view.width;x++) {
    const from=crop>0?(x<crop?x:x+crop):(x<half?x:x<half+2*pad?half:x-2*pad)
    source.data.copy(canvas.data,(y*view.width+x)*4,(y*source.width+from)*4,(y*source.width+from)*4+4)
  }
  return png(canvas)
}

// a point is inside a polygon when a ray from it crosses an odd number of edges
const insidePolygon=(points,x,y)=>points.reduce((inside,[ax,ay],i)=>{
  const [bx,by]=points[(i+1)%points.length]
  return (ay>y)!==(by>y)&&x<(bx-ax)*(y-ay)/(by-ay)+ax?!inside:inside
},false)
