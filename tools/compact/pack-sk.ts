// tools/compact/pack-sk.ts
// compile the shared campaign workspace and pack the stock Scratch &K archive under scratch-sk scope

import {createHash} from 'node:crypto'
import {execFileSync} from 'node:child_process'
import {mkdir, readFile, writeFile} from 'node:fs/promises'
import {availableParallelism} from 'node:os'
import {dirname, join, resolve} from 'node:path'
import campaign from '../../engine/maps.json' with {type: 'json'}
import {frameCache} from '../build/build-cache.mjs'
import {readInputWindows} from '../build/build-inputs.mjs'
import {EDITOR_SOURCE_PATH, editorNotes, editorSource, layoutColumns} from '../build/layout.mjs'
import {checkCompactPools} from '../build/map-budget.ts'
import {hudPanelFor, pixels, png, readPng} from '../build/raster.mjs'
import {dualMono, monoWav, stereoPcm} from '../build/sound-encode.mjs'
import {loadProject, readComposition} from '../build/zone-host.mjs'
import {BLANK_COSTUME, fenceCostume, PRESERVED_TARGETS} from '../core/engine.mjs'
import {ARCHIVE_LIMITS, COMPILE_LIMITS, RESOURCE_PROFILE} from '../core/limits.mjs'
import {authoring, checkToolkitDistribution, edit, ir, media, root, sha} from '../core/toolkit.mjs'
import '../verify/entry.ts'
import {packCompactDirectory} from './pack-compact.ts'

const ASSET_LIMIT = 10_000_000
const SK_MAPS = campaign.zones.filter(zone => zone.issuer >= 6)
  .flatMap(zone => zone.maps.map(map => zone.id + '/' + map.act))
const PROTOTYPE_MAPS = [...SK_MAPS.slice(0, 4), 'sky-sanctuary/2']
const md5 = (bytes: Uint8Array) => createHash('md5').update(bytes).digest('hex')

function nearestHalf(bytes: Buffer, name: string) {
  const source = readPng(bytes)
  const canvas = pixels(source.width >> 1, source.height >> 1)
  const at = (x: number, y: number) => (y * source.width + x) * 4
  if (source.width % 2 || source.height % 2) throw new Error(`${name} is not a nearest 2x upscale`)
  for (let y = 0; y < source.height; y += 2) {
    for (let x = 0; x < source.width; x += 2) {
      const o = at(x, y)
      for (const p of [at(x + 1, y), at(x, y + 1), at(x + 1, y + 1)]) {
        if (source.data.compare(source.data, o, o + 4, p, p + 4) !== 0)
          throw new Error(`${name} is not a nearest 2x upscale`)
      }
      source.data.copy(canvas.data, ((y >> 1) * canvas.width + (x >> 1)) * 4, o, o + 4)
    }
  }
  return png(canvas)
}

function preservedCostume(name: string, {lift, hudPanel}: any, view: any, costume: any, sourceBytes: Buffer) {
  const panel = costume.name === hudPanel ? hudPanelFor(view, sourceBytes) : sourceBytes
  const resolution = costume.bitmapResolution ?? 1
  const relabel = lift === 'resolution 2' && resolution === 1
  const halve = lift === 'resolution 2' && resolution === 2
  const bytes = halve ? nearestHalf(panel, `${name}/${costume.name}`) : panel
  const centre = panel === sourceBytes
    ? {x: costume.rotationCenterX, y: costume.rotationCenterY}
    : {x: view.halfWidth, y: costume.rotationCenterY}
  const changed = panel !== sourceBytes || relabel || halve
  const record = !changed ? costume : {
    ...costume,
    ...(bytes === sourceBytes ? {} : {assetId: md5(bytes), md5ext: md5(bytes) + '.png'}),
    ...(relabel ? {bitmapResolution: 2} : {}),
    rotationCenterX: halve ? centre.x / 2 : centre.x,
    rotationCenterY: halve ? centre.y / 2 : centre.y,
  }
  return {record, bytes}
}

function addPreservedTargets(baseline: any, content: any, view: any) {
  for (const spec of PRESERVED_TARGETS) {
    const source = content.target(spec.name)
    if (!source) throw new Error('Missing preserved presentation target ' + spec.name)
    const target = baseline.addSprite(spec.name, {visible: false})
    if (spec.art === 'composed') continue
    for (const costume of source.raw.costumes) {
      const sourceBytes = content.assets.find((a: any) => a.path === costume.md5ext)?.bytes
      if (!sourceBytes) throw new Error('Missing preserved costume ' + costume.md5ext)
      const {record, bytes} = preservedCostume(spec.name, spec, view, costume, sourceBytes)
      target.addCostume(record, bytes)
    }
  }
}

async function importArt(baseline: any, assignments: any[], frames: any) {
  const preparedFrames = new Map<string, Promise<any>>()
  const names = new Map<string, Set<string>>()
  for (const assignment of assignments) {
    const {targetName, entries, bitmapResolution} = assignment
    const target = baseline.target(targetName)
    if (!target) throw new Error('Unknown art target ' + targetName)
    if (!names.has(targetName)) names.set(targetName, new Set(target.raw.costumes.map((c: any) => c.name)))
    const taken = names.get(targetName)!
    const queued: {entry: any, frame: Promise<any>, pivot: any}[] = []
    const first: Promise<any>[] = []
    for await (const {entry, read} of readInputWindows(entries)) {
      if (taken.has(entry.name)) throw new Error(`Duplicate named costume ${targetName}/${entry.name}`)
      taken.add(entry.name)
      if (read.status === 'rejected') throw read.reason
      const source = read.value
      const sourceSha256 = sha(source)
      if (entry.sha256 && sourceSha256 !== entry.sha256) throw new Error('Asset intake changed ' + entry.path)
      const key = frames.key(sourceSha256, entry.pivot)
      let frame = preparedFrames.get(key)
      if (!frame) {
        frame = Promise.resolve(frames.get(key, source, entry.pivot))
        frame.catch(() => {})
        preparedFrames.set(key, frame)
        first.push(frame)
      }
      queued.push({entry, frame, pivot: entry.pivot})
    }
    for (const {entry, frame: pending, pivot} of queued) {
      const frame = await pending
      target.addCostume({
        name: entry.name, assetId: frame.md5ext.slice(0, -4), md5ext: frame.md5ext, dataFormat: 'png',
        bitmapResolution: bitmapResolution ?? entry.bitmapResolution ?? 1,
        rotationCenterX: pivot.x, rotationCenterY: pivot.y,
      }, frame.bytes)
    }
    media.chargePngBatchBudget(await Promise.all(first))
  }
}

async function addSounds(baseline: any, catalogs: any[], workDir: string) {
  const loaded = new Map<string, string>()
  for (const audio of catalogs) {
    const assignments = []
    for (const assignment of audio.mediaAssignments) {
      const source = audio.sounds.find((s: any) => s.name === assignment.sourceId)
      if (!source?.sha256) throw new Error('Missing recording for ' + assignment.name)
      const key = JSON.stringify([assignment.targetName, assignment.name])
      const value = JSON.stringify([source.sha256, source.sampleRate, source.sampleCount, source.channels,
        source.loop, source.loopStart, source.loopEnd, source.loopStartSample, source.loopEndSample])
      if (loaded.has(key)) {
        if (loaded.get(key) !== value) throw new Error('Conflicting playback properties for ' + key)
        continue
      }
      loaded.set(key, value)
      assignments.push(assignment)
    }
    await importSounds(baseline, audio, assignments, workDir)
  }
}

async function importSounds(baseline: any, audio: any, assignments: any[], workDir: string) {
  const musicTarget = audio.mapping.music.targetName
  for (const assignment of assignments) {
    const entry = audio.sounds.find((s: any) => s.name === assignment.sourceId)
    const source = await readFile(resolve(root, entry.path))
    if (sha(source) !== entry.sha256) throw new Error('Sound intake changed ' + entry.path)
    const pcm = stereoPcm(source)
    const dual = Boolean(pcm && dualMono(pcm))
    const wav = dual ? monoWav(pcm, false) : source
    const isMusic = assignment.targetName === musicTarget
    // strict decimal 10,000,000 byte asset ceiling for stock Scratch &K
    const needMp3 = isMusic && wav.length >= ASSET_LIMIT
    let bytes = wav
    let dataFormat = 'wav'
    if (needMp3) {
      const mp3Path = join(workDir, 'audio', entry.sha256 + '.mp3')
      await mkdir(dirname(mp3Path), {recursive: true})
      execFileSync('lame', ['--quiet', '--noreplaygain', '-b', '160', ...(dual ? ['-m', 'm'] : []), resolve(root, entry.path), mp3Path])
      bytes = await readFile(mp3Path)
      dataFormat = 'mp3'
    }
    if (bytes.length >= ASSET_LIMIT) {
      throw new Error(`SK sound ${assignment.name} is ${bytes.length} bytes, reaching limit ${ASSET_LIMIT}`)
    }
    const assetId = md5(bytes)
    baseline.target(assignment.targetName).addSound({
      name: assignment.name, assetId, md5ext: `${assetId}.${dataFormat}`,
      dataFormat, rate: entry.sampleRate, sampleCount: entry.sampleCount,
    }, bytes)
  }
}

function shortenCostumeNames(baseline: any, compactTargets: string[]) {
  const letters = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'
  const alnum = '0123456789' + letters
  const two = letters.length * 62
  const code = (i: number) => i < two
    ? letters[Math.floor(i / 62)] + alnum[i % 62]
    : letters[Math.floor((i - two) / 3844)] + alnum[Math.floor((i - two) / 62) % 62] + alnum[(i - two) % 62]
  for (const name of compactTargets) {
    // never shorten 'characters' before characters.adapt_project numbers mhz_character_frames
    if (name === 'characters') continue
    const target = baseline.target(name)
    if (!target) continue
    const costumes = target.raw.costumes
    costumes.forEach((costume: any, i: number) => { costumes[i] = {...costume, name: code(i)} })
  }
}

function checkSonicOrder(baseline: any, names: string[]) {
  // later zones number new poses after the first zone's fence. costume zero must still reach a fence
  const sonic = baseline.target('sonic')
  const costumes = sonic.raw.costumes
  const fence = names.indexOf(fenceCostume.record.name)
  if (fence >= 0 && fence < names.length - 1) {
    sonic.addCostume({...fenceCostume.record, name: 'held fence'}, fenceCostume.bytes)
    const duplicate = costumes.pop()
    costumes.splice(fence, 0, duplicate)
  }
  const size = names.length + Number(fence >= 0 && fence < names.length - 1)
  if (size !== costumes.length || names.some((name, i) =>
    name !== costumes[i].name && !(i === fence && costumes[i].name === 'held fence')))
    throw new Error('Sonic costume order differs from the engine pose table')
}

function addBlankCostumes(baseline: any) {
  for (const target of baseline.json.targets.filter((t: any) => !t.costumes.length)) {
    const blank = baseline.json.targets.flatMap((t: any) => t.costumes).find((c: any) => c.name === BLANK_COSTUME)
    const blankAsset = baseline.assets.find((a: any) => a.path === blank.md5ext)
    baseline.target(target.name).addCostume({...blank, bitmapResolution: 2}, blankAsset.bytes)
  }
}

async function compileSource(composeDir: string, outDir: string, prototype: boolean) {
  await checkToolkitDistribution()
  const meta = JSON.parse(await readFile(join(composeDir, 'sk-build-meta.json'), 'utf8'))
  const {zone: zoneId, pools, view} = meta
  checkCompactPools(pools, prototype)
  const zones = [...new Set((prototype ? PROTOTYPE_MAPS : SK_MAPS).map(key => key.split('/')[0]))]
  if (meta.prototype !== prototype || JSON.stringify(meta.zones) !== JSON.stringify(zones) || zoneId !== zones[0])
    throw new Error('Scratch campaign selection differs from composition metadata')
  const {zone, held} = await loadProject(zoneId)
  const content = held[0].content
  const composition = await readComposition(root, join(composeDir, 'composition.json'))
  const {definitions, audio, media: assignments, compactTargets, fencedTargets} = composition
  if (audio.length !== zones.length) throw new Error('Expected one audio catalog per held zone')

  const baseline = ir.ProjectIR.fromProjectJson({
    targets: [{
      ...content.stage.raw, variables: {}, lists: {}, broadcasts: {}, blocks: {}, comments: {},
      costumes: [], sounds: [], currentCostume: 0,
    }],
    monitors: [], extensions: [], meta: {...content.json.meta},
  })
  const backdrop = Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="${view.width}" height="360" viewBox="0 0 ${view.width} 360"><path fill="#242449" d="M0 0h${view.width}v360H0z"/></svg>`)
  const backdropId = md5(backdrop)
  baseline.stage.addCostume({
    name: zone.manifest.backdrop, assetId: backdropId, md5ext: `${backdropId}.svg`,
    dataFormat: 'svg', rotationCenterX: view.halfWidth, rotationCenterY: 180,
  }, backdrop)
  addPreservedTargets(baseline, content, view)

  for (const definition of definitions) {
    layoutColumns([definition.scripts ?? [], definition.procedures ?? []], [], {native: true})
  }
  for (const d of definitions.filter((def: any) => def.id !== 'stage')) {
    if (!baseline.target(d.name)) baseline.addSprite(d.name, {visible: false})
  }

  const frames = await frameCache(Math.min(4, availableParallelism()))
  try {
    await importArt(baseline, assignments, frames)
  } finally {
    await frames.close()
  }
  await addSounds(baseline, audio, outDir)
  addBlankCostumes(baseline)
  if (view.fencing) {
    for (const name of fencedTargets) baseline.target(name).addCostume(fenceCostume.record, fenceCostume.bytes)
  }
  checkSonicOrder(baseline, composition.sonicCostumes)
  shortenCostumeNames(baseline, compactTargets)

  // write typed workspace sources and compile cleanly under scratch-official (no TurboWarp extension profile)
  const targetEvidence = edit.targetEntityEvidenceSetV1(baseline.json)
  const files: {path: string, bytes: Buffer}[] = []
  const targets: any[] = []
  for (const [index, t] of baseline.json.targets.entries()) {
    const def = definitions.find((d: any) => t.isStage ? d.id === 'stage' : d.name === t.name)
    if (!def) throw new Error('Missing maintained logic owner ' + t.name)
    const target: any = {
      id: def.id, kind: t.isStage ? 'stage' : 'sprite', name: t.name,
      existing: {expectedSemanticFingerprintSha256: targetEvidence.find((e: any) => e.targetIndex === index).semanticFingerprintSha256},
      logicMode: 'replace', properties: t.isStage ? {volume: 70} : {visible: false, x: 0, y: 0, ...def.properties},
      declarations: def.declarations ?? [], scripts: [], procedures: [],
    }
    for (const category of ['scripts', 'procedures']) {
      for (const entry of def[category] ?? []) {
        const rel = `${def.id.replaceAll(':', '_')}/${category}/${entry.id.replaceAll(':', '_')}.json`
        files.push({path: rel, bytes: Buffer.from(JSON.stringify(entry.file) + '\n')})
        target[category].push({id: entry.id, path: rel})
      }
    }
    targets.push(target)
  }

  files.push({path: EDITOR_SOURCE_PATH, bytes: editorSource(definitions.flatMap(editorNotes), undefined)})
  const baselineBytes = await baseline.toSb3()
  const manifest = {
    schemaVersion: 2, editorSourcePath: EDITOR_SOURCE_PATH,
    baseline: {kind: 'selectedProject', path: 'baseline.sb3', expectedArtifactSha256: sha(baselineBytes)},
    targets, assets: [], runtimeTargets: [view.runtimeTarget], scenarios: [], assertions: [],
    output: {path: `sk-uncompacted.sb3`},
  }
  const compiled = await authoring.compileScratchWorkspaceV2({
    manifest, files: [{path: 'baseline.sb3', bytes: baselineBytes}, ...files],
    baselineBytes, preparedAssets: [], limits: COMPILE_LIMITS, resourceProfile: RESOURCE_PROFILE,
  })
  const unpacked = await media.unpackSb3(compiled.candidateBytes, {limits: ARCHIVE_LIMITS})
  await mkdir(outDir, {recursive: true})
  await writeFile(join(outDir, 'project.json'), unpacked.projectJsonText, 'utf8')
  for (const asset of unpacked.assets) {
    if (asset.bytes.length >= ASSET_LIMIT) throw new Error('Oversized Scratch asset ' + asset.path)
    await writeFile(join(outDir, asset.path), asset.bytes)
  }
}

const prototype = process.argv.includes('--prototype')
const args = process.argv.slice(2).filter(arg => arg !== '--prototype')
const mode = args[0]
if (mode === '--compile-source') {
  const [, composeDir, outDir] = args
  if (!composeDir || !outDir) throw new Error('Usage: pack-sk.ts --compile-source <compose-dir> <out-dir> [--prototype]')
  await compileSource(composeDir, outDir, prototype)
} else if (mode === '--pack') {
  const pos = args.slice(1).filter((a) => a !== '--extract')
  const [directory, output, sdkOrigin] = pos
  if (!directory || !output || !sdkOrigin) {
    throw new Error('Usage: pack-sk.ts --pack <staging-dir> <output.sb3> <sdk-origin> [--extract] [--prototype]')
  }
  const project = JSON.parse(await readFile(join(directory, 'project.json'), 'utf8'))
  const stage = project.targets.find((target: any) => target.isStage)
  const expected = prototype ? PROTOTYPE_MAPS : SK_MAPS
  const maps = Object.values<any>(stage.lists).filter(([name]) => name === 'pack acts')
  if (maps.length !== 1 || JSON.stringify(maps[0][1]) !== JSON.stringify(expected))
    throw new Error('Staged map directory differs from requested campaign')
  await packCompactDirectory({directory, output, sdkOrigin})
} else {
  throw new Error('Expected --compile-source or --pack')
}
