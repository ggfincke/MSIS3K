// tools/media/prepare-advance-spindash.mjs
// extract the official advance spin poses every zone's sonic draws, & their catalog assets/advance-spindash.json

import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { root, toolkit, media, sha } from '../core/toolkit.mjs'

// the crop boxes, the sheet's hash & where the private sprite catalog they came from sits
const originalPath = 'reference/regeneration/tools/media/prepare-advance-spindash.mjs.json'
const original = JSON.parse(await readFile(resolve(root, originalPath), 'utf8'))
const require = createRequire(`${toolkit}/package.json`)
const { PNG } = require('pngjs')
const sourcePath = resolve(root, 'reference/player/polish/advance3.png')
const sourceBytes = await readFile(sourcePath)
const SOURCE_SHA256 = original.sourceSha256
if (sha(sourceBytes) !== SOURCE_SHA256) throw new Error('Preserved Sonic Advance 3 source changed')
const source = PNG.sync.read(sourceBytes)
const pipeline = new media.AssetPipelineJobV2()
const output = resolve(root, 'assets/sonic-advance-spindash')
await mkdir(output, { recursive: true })

// this native closed-ball cycle has four distinct quill phases, unlike the old flat oval pair
const rects = original.rects
const frames = []
for (const [index, rect] of rects.entries()) {
  // the advance 3 source row faces left (counter-clockwise), so right-facing frames mirror horizontally
  for (const mirrored of [true, false]) {
    const image = new PNG({ width: rect.width, height: rect.height })
    for (let y = 0; y < rect.height; y++) for (let x = 0; x < rect.width; x++) {
      const sx = rect.x + (mirrored ? rect.width - 1 - x : x)
      const from = ((rect.y + y) * source.width + sx) * 4
      source.data.copy(image.data, (y * rect.width + x) * 4, from, from + 4)
    }
    const facing = mirrored ? 'right' : 'left'
    const id = `advance_spindash_${facing}_${index + 1}`
    const name = `${facing === 'left' ? '<' : ''}advance_spindash_${index + 1}`
    const file = `${facing}-${index + 1}.png`
    const pivot = { x: rect.width / 2, y: rect.height }
    const prepared = await pipeline.preparePngFrame({ bytes: PNG.sync.write(image), pivot })
    const path = resolve(output, file)
    await writeFile(path, prepared.bytes)
    frames.push({ id, name, path: relative(root, path), sha256: sha(prepared.bytes), width: prepared.width, height: prepared.height, pivot,
      bitmapResolution: 1, sourceCrop: rect, sourceId: 'advance3-sonic',
      transformation: `native RGBA crop; floor-aligned pivot${mirrored ? '; horizontal mirror' : ''}`,
      curationFrameId: `sonic-curated-sa3-explicit-015-f0${index + 1}`,
      typedPreparation: { sourceSha256: prepared.sourceSha256, transformSha256: prepared.transformSha256, outputSha256: prepared.outputSha256 },
    })
  }
}
const catalog = {
  schemaVersion: 1,
  sourceOwner: { path: relative(root, fileURLToPath(import.meta.url)), sha256: sha(await readFile(fileURLToPath(import.meta.url))) },
  source: { id: 'advance3-sonic', path: relative(root, sourcePath), sha256: SOURCE_SHA256,
    url: 'https://www.spriters-resource.com/game_boy_advance/sonicadv3/asset/7143/',
    mediaUrl: 'https://www.spriters-resource.com/media/assets/7/7143.png?updated=1755472435',
    credit: 'Original sprites: SEGA / Sonic Team / Dimps; ripped by Ren "Foxx" Ramos. Embedded sheet asks for credit where credit is due; source sheet remains intact.',
  },
  selection: {
    // beside this repository, from the repo root
    catalog: original.catalog,
    catalogSha256: original.catalogSha256,
    clipId: 'sonic-curated-sa3-explicit-015', description: 'Four official closed-body spin rotation phases in source order.',
    role: 'Spin-dash charge presentation; authentic source pixels with adapted engine timing, not a claim of original-game animation IDs.',
    ticksPerFrame: '7 - floor(spin_charge / 4), retaining 5/4/3 ticks at charge 8/12/16',
    physics: 'Existing charge 8, +2 per tap and cap 16 are unchanged.',
  },
  frames,
  validation: { frameCount: frames.length, decodedRgbaBytes: frames.reduce((sum, frame) => sum + frame.width * frame.height * 4, 0),
    assetBytes: (await Promise.all(frames.map(async frame => (await readFile(resolve(root, frame.path))).length))).reduce((sum, n) => sum + n, 0),
    pixelScale: 1, recoloring: false, nativeAlphaPreserved: true, clonesAdded: 0 },
}
await writeFile(resolve(root, 'assets/advance-spindash.json'), JSON.stringify(catalog, null, 2) + '\n')
console.log(JSON.stringify(catalog.validation))
