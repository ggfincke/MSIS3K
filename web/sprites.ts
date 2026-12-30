// web/sprites.ts
// sonic sprite style, run cycle, palette & custom png overrides for the browser player

export type CharacterStyle = 'original' | 'classic' | 'custom'
export type RunCycle = 'auto' | 'modern' | 'classic'
export type Palette = 'original' | 'cool' | 'warm'

export interface SpritesController {
  apply (settings: Record<string, any>): void
  importFiles (files: File[]): Promise<void>
  dispose (): void
}

interface NormalizedSettings {
  characterStyle: CharacterStyle
  runCycle: RunCycle
  palette: Palette
}

interface CostumeFields {
  skinId: number
  bitmapResolution: number
  rotationCenterX: number
  rotationCenterY: number
  size: [number, number] | null
}

interface OriginalCostume extends CostumeFields {
  index: number
  name: string
  stageCenterX: number
  stageCenterY: number
  width: number
  height: number
}

interface CustomSprite {
  name: string
  imageData: ImageData
  width: number
  height: number
}

interface ClassicRunPlan {
  classicRunRight: number[]
  classicRunLeft: number[]
  classicMissingCount: number
  // maps each modern run costume index (dry & every wet prefix) to its classic run source index
  classicPairs: Map<number, number>
}

interface SonicBaseline extends ClassicRunPlan {
  target: any
  vm: any
  renderer: any
  costumeByName: Map<string, number>
  wetPrefixes: string[]
  originalCostumes: OriginalCostume[]
  runRightList: any
  runLeftList: any
  originalRunRight: any[]
  originalRunLeft: any[]
  originalColorEffect: number
}

const VALID_STYLES = new Set<string>(['original', 'classic', 'custom'])
const VALID_RUN_CYCLES = new Set<string>(['auto', 'modern', 'classic'])
const VALID_PALETTES = new Set<string>(['original', 'cool', 'warm'])

// scratch color effect wraps every 200 units (1 unit = 1.8 deg); 0 disables the hue shader
const PALETTE_COLOR_EFFECT: Record<Palette, number> = {
  original: 0,
  cool: -16,
  warm: 18,
}

const MAX_FILES = 1024
const MAX_FILE_BYTES = 2 * 1024 * 1024
const MAX_TOTAL_BYTES = 16 * 1024 * 1024
const MIN_DIM = 1
const MAX_DIM = 256
const MAX_WARNINGS = 10

const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]
const IHDR_BYTES = [0x49, 0x48, 0x44, 0x52]
const MIN_PNG_BYTES = 33
const WET_PREFIX_RE = /^([a-z0-9-]+-wet-)/
const CLASSIC_RUN_NAMES = new Set<string>(
  Array.from({length: 8}, (_, index) => [`run${index + 1}`, `<run${index + 1}`]).flat(),
)
const MODERN_RUN_NAMES = new Set<string>(
  Array.from({length: 8}, (_, index) => [`runnew2-${index}`, `Lrunnew2-${index}`]).flat(),
)

const DEFAULT_SETTINGS: NormalizedSettings = {
  characterStyle: 'original',
  runCycle: 'auto',
  palette: 'original',
}

function isRecord (value: unknown): value is Record<string, any> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function normalizeSettings (
  settings: Record<string, any> | null | undefined,
  warn: (message: string) => void,
): NormalizedSettings {
  const raw = isRecord(settings) ? settings : {}
  const characterStyle = typeof raw.characterStyle === 'string' && VALID_STYLES.has(raw.characterStyle)
    ? raw.characterStyle as CharacterStyle
    : DEFAULT_SETTINGS.characterStyle
  if (raw.characterStyle !== undefined && raw.characterStyle !== characterStyle) {
    warn(`Unknown characterStyle "${String(raw.characterStyle)}"; using "${characterStyle}"`)
  }
  const runCycle = typeof raw.runCycle === 'string' && VALID_RUN_CYCLES.has(raw.runCycle)
    ? raw.runCycle as RunCycle
    : DEFAULT_SETTINGS.runCycle
  if (raw.runCycle !== undefined && raw.runCycle !== runCycle) {
    warn(`Unknown runCycle "${String(raw.runCycle)}"; using "${runCycle}"`)
  }
  const palette = typeof raw.palette === 'string' && VALID_PALETTES.has(raw.palette)
    ? raw.palette as Palette
    : DEFAULT_SETTINGS.palette
  if (raw.palette !== undefined && raw.palette !== palette) {
    warn(`Unknown palette "${String(raw.palette)}"; using "${palette}"`)
  }
  return {characterStyle, runCycle, palette}
}

function extractBasename (name: string): string {
  const parts = String(name || '').split(/[\\/]/)
  return parts[parts.length - 1] ?? ''
}

function stripWetPrefix (name: string, wetPrefixes: string[]): string {
  for (const prefix of wetPrefixes) {
    if (name.startsWith(prefix)) return name.slice(prefix.length)
  }
  return name
}

// verify png magic bytes & ihdr chunk before browser decode to reject non-pngs & oversize bombs
function parsePngDimensions (buffer: ArrayBuffer): {width: number; height: number} | null {
  if (buffer.byteLength < MIN_PNG_BYTES) return null
  const view = new DataView(buffer)
  for (let i = 0; i < PNG_SIGNATURE.length; i++) {
    if (view.getUint8(i) !== PNG_SIGNATURE[i]) return null
  }
  if (view.getUint32(8, false) !== 13) return null
  for (let i = 0; i < IHDR_BYTES.length; i++) {
    if (view.getUint8(12 + i) !== IHDR_BYTES[i]) return null
  }
  const width = view.getUint32(16, false)
  const height = view.getUint32(20, false)
  return width >= MIN_DIM && height >= MIN_DIM ? {width, height} : null
}

function drawSourceToImageData (
  source: CanvasImageSource,
  width: number,
  height: number,
): ImageData {
  if (typeof document !== 'undefined' && typeof document.createElement === 'function') {
    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = height
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('2D canvas context unavailable')
    ctx.clearRect(0, 0, width, height)
    ctx.drawImage(source, 0, 0, width, height)
    return ctx.getImageData(0, 0, width, height)
  }
  if (typeof OffscreenCanvas !== 'undefined') {
    const canvas = new OffscreenCanvas(width, height)
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('2D canvas context unavailable')
    ctx.clearRect(0, 0, width, height)
    ctx.drawImage(source, 0, 0, width, height)
    return ctx.getImageData(0, 0, width, height)
  }
  throw new Error('Canvas unavailable for PNG decode')
}

async function decodePngToImageData (
  buffer: ArrayBuffer,
  expectedWidth: number,
  expectedHeight: number,
): Promise<ImageData> {
  const blob = new Blob([buffer], {type: 'image/png'})
  if (typeof createImageBitmap === 'function') {
    const bitmap = await createImageBitmap(blob)
    try {
      if (bitmap.width !== expectedWidth || bitmap.height !== expectedHeight) {
        throw new Error(`Decoded dimensions ${bitmap.width}x${bitmap.height} do not match PNG header`)
      }
      return drawSourceToImageData(bitmap, expectedWidth, expectedHeight)
    } finally {
      bitmap.close()
    }
  }
  if (typeof Image !== 'undefined' && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
    const url = URL.createObjectURL(blob)
    try {
      const image = await new Promise<HTMLImageElement>((resolve, reject) => {
        const element = new Image()
        element.onload = () => resolve(element)
        element.onerror = () => reject(new Error('PNG failed to decode'))
        element.src = url
      })
      const width = image.naturalWidth || image.width
      const height = image.naturalHeight || image.height
      if (width !== expectedWidth || height !== expectedHeight) {
        throw new Error(`Decoded dimensions ${width}x${height} do not match PNG header`)
      }
      return drawSourceToImageData(image, expectedWidth, expectedHeight)
    } finally {
      URL.revokeObjectURL(url)
    }
  }
  throw new Error('No browser PNG decoder available')
}

// preserve original foot pivot in stage units; exact integer upscales raise bitmapResolution to keep physical size
function computePivot (
  orig: OriginalCostume,
  width: number,
  height: number,
): {resolution: number; rotationCenterX: number; rotationCenterY: number; stageCenter: [number, number]} {
  const scaleX = width / Math.max(1, orig.width)
  const scaleY = height / Math.max(1, orig.height)
  if (scaleX >= 1 && scaleX === scaleY && Number.isInteger(scaleX)) {
    const resolution = orig.bitmapResolution * scaleX
    return {
      resolution,
      rotationCenterX: orig.stageCenterX * resolution,
      rotationCenterY: orig.stageCenterY * resolution,
      stageCenter: [orig.stageCenterX, orig.stageCenterY],
    }
  }
  const resolution = orig.bitmapResolution
  const stageCenterX = orig.stageCenterX * scaleX
  const stageCenterY = orig.stageCenterY * scaleY
  return {
    resolution,
    rotationCenterX: stageCenterX * resolution,
    rotationCenterY: stageCenterY * resolution,
    stageCenter: [stageCenterX, stageCenterY],
  }
}

function findSonic (scaffold: any): {target: any; vm: any; renderer: any} | null {
  const vm = scaffold?.vm
  const renderer = scaffold?.renderer ?? vm?.renderer ?? vm?.runtime?.renderer
  const targets = vm?.runtime?.targets
  if (!vm || !renderer || !Array.isArray(targets)) return null
  const target = targets.find((candidate: any) =>
    candidate?.isOriginal && typeof candidate.getName === 'function' && candidate.getName() === 'sonic',
  )
  return target ? {target, vm, renderer} : null
}

function snapshotCostume (costume: any, index: number, renderer: any): OriginalCostume {
  const res = typeof costume.bitmapResolution === 'number' && costume.bitmapResolution > 0
    ? costume.bitmapResolution
    : 2
  const skinSize = typeof renderer.getSkinSize === 'function' && costume.skinId != null
    ? renderer.getSkinSize(costume.skinId)
    : null
  const skinCenter = renderer._allSkins?.[costume.skinId]?.rotationCenter
  const width = skinSize
    ? Math.max(1, Math.round(skinSize[0] * res))
    : (Array.isArray(costume.size) ? Math.max(1, Math.round(costume.size[0])) : 1)
  const height = skinSize
    ? Math.max(1, Math.round(skinSize[1] * res))
    : (Array.isArray(costume.size) ? Math.max(1, Math.round(costume.size[1])) : 1)
  const stageCenterX = skinCenter && Number.isFinite(skinCenter[0])
    ? skinCenter[0]
    : (Number.isFinite(costume.rotationCenterX) ? costume.rotationCenterX / res : width / (2 * res))
  const stageCenterY = skinCenter && Number.isFinite(skinCenter[1])
    ? skinCenter[1]
    : (Number.isFinite(costume.rotationCenterY) ? costume.rotationCenterY / res : height / (2 * res))
  return {
    index,
    name: String(costume.name ?? ''),
    skinId: costume.skinId,
    bitmapResolution: res,
    rotationCenterX: Number.isFinite(costume.rotationCenterX) ? costume.rotationCenterX : stageCenterX * res,
    rotationCenterY: Number.isFinite(costume.rotationCenterY) ? costume.rotationCenterY : stageCenterY * res,
    stageCenterX,
    stageCenterY,
    width,
    height,
    size: Array.isArray(costume.size) ? [costume.size[0], costume.size[1]] : null,
  }
}

// map run1..8 / <run1..8 onto runnew2-0..7 / Lrunnew2-0..7 across dry & every detected water prefix
function buildClassicRunPlan (
  costumeByName: Map<string, number>,
  wetPrefixes: string[],
  originalRunRight: any[],
  originalRunLeft: any[],
): ClassicRunPlan {
  const classicRunRight: number[] = []
  const classicRunLeft: number[] = []
  const classicPairs = new Map<number, number>()
  let classicMissingCount = 0

  for (let frame = 0; frame < 8; frame++) {
    const rightIndex = costumeByName.get(`run${frame + 1}`)
    const leftIndex = costumeByName.get(`<run${frame + 1}`)
    if (rightIndex !== undefined) classicRunRight.push(rightIndex + 1)
    else {
      classicMissingCount++
      if (originalRunRight[frame] !== undefined) classicRunRight.push(originalRunRight[frame])
    }
    if (leftIndex !== undefined) classicRunLeft.push(leftIndex + 1)
    else {
      classicMissingCount++
      if (originalRunLeft[frame] !== undefined) classicRunLeft.push(originalRunLeft[frame])
    }
    for (const prefix of ['', ...wetPrefixes]) {
      const srcRight = costumeByName.get(`${prefix}run${frame + 1}`)
      const dstRight = costumeByName.get(`${prefix}runnew2-${frame}`)
      if (srcRight !== undefined && dstRight !== undefined) classicPairs.set(dstRight, srcRight)
      const srcLeft = costumeByName.get(`${prefix}<run${frame + 1}`)
      const dstLeft = costumeByName.get(`${prefix}Lrunnew2-${frame}`)
      if (srcLeft !== undefined && dstLeft !== undefined) classicPairs.set(dstLeft, srcLeft)
    }
  }
  return {classicRunRight, classicRunLeft, classicMissingCount, classicPairs}
}

function captureBaseline (target: any, vm: any, renderer: any): SonicBaseline {
  const costumes: any[] = Array.isArray(target?.sprite?.costumes) ? target.sprite.costumes : []
  const costumeByName = new Map<string, number>()
  const wetPrefixSet = new Set<string>()
  const originalCostumes: OriginalCostume[] = []

  for (let i = 0; i < costumes.length; i++) {
    const snap = snapshotCostume(costumes[i], i, renderer)
    originalCostumes.push(snap)
    if (snap.name && !costumeByName.has(snap.name)) costumeByName.set(snap.name, i)
    const wetMatch = WET_PREFIX_RE.exec(snap.name)
    if (wetMatch) wetPrefixSet.add(wetMatch[1])
  }

  const wetPrefixes = [...wetPrefixSet].sort()
  const lookupList = (name: string) =>
    typeof target.lookupVariableByNameAndType === 'function'
      ? target.lookupVariableByNameAndType(name, 'list')
      : null
  const runRightList = lookupList('sonic_anim_run_new_right')
  const runLeftList = lookupList('sonic_anim_run_new_left')
  const originalRunRight = Array.isArray(runRightList?.value) ? [...runRightList.value] : []
  const originalRunLeft = Array.isArray(runLeftList?.value) ? [...runLeftList.value] : []
  const classicPlan = buildClassicRunPlan(costumeByName, wetPrefixes, originalRunRight, originalRunLeft)

  return {
    target,
    vm,
    renderer,
    costumeByName,
    wetPrefixes,
    originalCostumes,
    runRightList,
    runLeftList,
    originalRunRight,
    originalRunLeft,
    ...classicPlan,
    originalColorEffect: Number(target?.effects?.color ?? 0),
  }
}

function writeList (listVar: any, values: any[]): void {
  if (!listVar || !Array.isArray(listVar.value)) return
  listVar.value.splice(0, listVar.value.length, ...values)
  listVar._monitorUpToDate = false
}

function applyCostumeFields (costume: any, fields: CostumeFields): void {
  costume.skinId = fields.skinId
  costume.bitmapResolution = fields.bitmapResolution
  costume.rotationCenterX = fields.rotationCenterX
  costume.rotationCenterY = fields.rotationCenterY
  if (fields.size) costume.size = [fields.size[0], fields.size[1]]
}

function syncSonicDrawables (baseline: SonicBaseline): void {
  const {vm, renderer, target} = baseline
  const costumes = target?.sprite?.costumes
  if (!Array.isArray(costumes) || typeof renderer.updateDrawableSkinId !== 'function') return
  const targets = Array.isArray(vm?.runtime?.targets) ? vm.runtime.targets : [target]
  for (const candidate of targets) {
    if (candidate?.sprite !== target.sprite || candidate.drawableID == null) continue
    const active = costumes[candidate.currentCostume]
    if (active && active.skinId != null) renderer.updateDrawableSkinId(candidate.drawableID, active.skinId)
  }
}

function applySonicColorEffect (baseline: SonicBaseline, effectValue: number): void {
  const {vm, target} = baseline
  const targets = Array.isArray(vm?.runtime?.targets) ? vm.runtime.targets : [target]
  for (const candidate of targets) {
    if (candidate?.sprite === target.sprite && typeof candidate.setEffect === 'function') {
      candidate.setEffect('color', effectValue)
    }
  }
}

// * never destroy a skin while any costume or drawable still references it
function destroyUnusedSkins (renderer: any, costumes: any[] | null, ownedSkins: Set<number>): void {
  if (!renderer || typeof renderer.destroySkin !== 'function' || ownedSkins.size === 0) {
    ownedSkins.clear()
    return
  }
  const inUse = new Set<number>()
  if (Array.isArray(costumes)) {
    for (const costume of costumes) {
      if (costume && costume.skinId != null) inUse.add(costume.skinId)
    }
  }
  for (const skinId of [...ownedSkins]) {
    if (inUse.has(skinId)) continue
    try {
      renderer.destroySkin(skinId)
    } catch {
      // ignore if renderer already tore down this skin
    }
    ownedSkins.delete(skinId)
  }
}

function resolveUseClassic (
  settings: NormalizedSettings,
  customSprites: Map<string, CustomSprite>,
  wetPrefixes: string[],
): boolean {
  if (settings.runCycle === 'classic') return true
  if (settings.runCycle === 'modern') return false
  if (settings.characterStyle === 'classic') return true
  if (settings.characterStyle !== 'custom' || customSprites.size === 0) return false
  let hasClassic = false
  let hasModern = false
  for (const name of customSprites.keys()) {
    const base = stripWetPrefix(name, wetPrefixes)
    if (CLASSIC_RUN_NAMES.has(base)) hasClassic = true
    if (MODERN_RUN_NAMES.has(base)) hasModern = true
  }
  return hasClassic && !hasModern
}

function resolveCustomForCostume (
  index: number,
  baseline: SonicBaseline,
  customSprites: Map<string, CustomSprite>,
  useClassic: boolean,
): {sprite: CustomSprite; pivotIndex: number} | null {
  const orig = baseline.originalCostumes[index]
  const direct = customSprites.get(orig.name)
  if (direct) return {sprite: direct, pivotIndex: index}

  const baseName = stripWetPrefix(orig.name, baseline.wetPrefixes)
  if (baseName !== orig.name) {
    const dryCustom = customSprites.get(baseName)
    if (dryCustom) return {sprite: dryCustom, pivotIndex: index}
  }

  if (!useClassic) return null
  const classicIndex = baseline.classicPairs.get(index)
  if (classicIndex === undefined) return null
  const classicOrig = baseline.originalCostumes[classicIndex]
  const directClassic = customSprites.get(classicOrig.name)
  if (directClassic) return {sprite: directClassic, pivotIndex: classicIndex}
  const classicBase = stripWetPrefix(classicOrig.name, baseline.wetPrefixes)
  if (classicBase !== classicOrig.name) {
    const dryClassic = customSprites.get(classicBase)
    if (dryClassic) return {sprite: dryClassic, pivotIndex: classicIndex}
  }
  return null
}

function bindCustomSkin (
  sprite: CustomSprite,
  pivotOrig: OriginalCostume,
  renderer: any,
  skinCache: Map<CustomSprite, Map<string, CostumeFields>>,
  ownedSkins: Set<number>,
): CostumeFields {
  const pivot = computePivot(pivotOrig, sprite.width, sprite.height)
  const key = `${pivot.resolution}:${pivot.stageCenter[0]}:${pivot.stageCenter[1]}`
  let variants = skinCache.get(sprite)
  if (!variants) {
    variants = new Map<string, CostumeFields>()
    skinCache.set(sprite, variants)
  }
  let cached = variants.get(key)
  if (cached && ownedSkins.has(cached.skinId)) return cached
  const skinId = renderer.createBitmapSkin(sprite.imageData, pivot.resolution, pivot.stageCenter)
  ownedSkins.add(skinId)
  cached = {
    skinId,
    bitmapResolution: pivot.resolution,
    rotationCenterX: pivot.rotationCenterX,
    rotationCenterY: pivot.rotationCenterY,
    size: [sprite.width, sprite.height],
  }
  variants.set(key, cached)
  return cached
}

async function loadValidatedPng (
  file: File,
  costumeByName: Map<string, number>,
  warn: (message: string) => void,
): Promise<CustomSprite | null> {
  const base = extractBasename(file.name)
  if (!/\.png$/i.test(base) || (file.type && file.type !== 'image/png')) {
    warn(`Skipped non-PNG sprite file "${base}"`)
    return null
  }
  const costumeName = base.slice(0, -4)
  if (!costumeByName.has(costumeName)) {
    warn(`Skipped sprite "${base}": no matching Sonic costume "${costumeName}"`)
    return null
  }
  if (file.size <= 0 || file.size > MAX_FILE_BYTES) {
    warn(`Skipped sprite "${base}": file size must be 1 to ${MAX_FILE_BYTES} bytes`)
    return null
  }

  let buffer: ArrayBuffer
  try {
    buffer = await file.arrayBuffer()
  } catch {
    warn(`Skipped sprite "${base}": failed to read file`)
    return null
  }

  const dims = parsePngDimensions(buffer)
  if (!dims) {
    warn(`Skipped sprite "${base}": invalid PNG header`)
    return null
  }
  if (dims.width > MAX_DIM || dims.height > MAX_DIM) {
    warn(`Skipped sprite "${base}": dimensions ${dims.width}x${dims.height} exceed ${MAX_DIM}x${MAX_DIM}`)
    return null
  }

  try {
    const imageData = await decodePngToImageData(buffer, dims.width, dims.height)
    return {name: costumeName, imageData, width: dims.width, height: dims.height}
  } catch {
    warn(`Skipped sprite "${base}": PNG decode failed`)
    return null
  }
}

/** Creates a Sonic sprite controller bound to a TurboWarp scaffolding instance.
 *
 * Switches classic/modern run cycles across dry & water costumes, applies reversible palette shifts without
 * touching physics, and loads bounded custom `<costume>.png` skins with pivot preservation and disposal.
 */
export function createSprites (scaffold: any, warn: (s: string) => void): SpritesController {
  const notify = typeof warn === 'function' ? warn : () => {}
  let disposed = false, importGeneration = 0
  let baseline: SonicBaseline | null = null
  let currentSettings: NormalizedSettings = {...DEFAULT_SETTINGS}
  let applied: NormalizedSettings | null = null
  const customSprites = new Map<string, CustomSprite>()
  const skinCache = new Map<CustomSprite, Map<string, CostumeFields>>()
  const ownedSkins = new Set<number>()
  let boundRuntime: any = null
  let warnedMissingClassic = false
  let warnedEmptyCustom = false

  const reapplyPalette = (): void => {
    if (disposed || !baseline) return
    applySonicColorEffect(baseline, PALETTE_COLOR_EFFECT[currentSettings.palette])
    baseline.vm?.runtime?.requestRedraw?.()
  }

  const onProjectStart = (): void => {
    // greenFlag clears effects after emitting PROJECT_START, so reapply on the following microtask
    queueMicrotask(reapplyPalette)
  }

  const onProjectLoaded = (): void => {
    if (disposed) return
    const state = ensureBaseline()
    if (state) reconcile(state)
  }

  function detachRuntimeListeners (): void {
    if (!boundRuntime) return
    const off = boundRuntime.off ?? boundRuntime.removeListener
    if (typeof off === 'function') {
      off.call(boundRuntime, 'PROJECT_START', onProjectStart)
      off.call(boundRuntime, 'PROJECT_RUN_START', reapplyPalette)
      off.call(boundRuntime, 'PROJECT_LOADED', onProjectLoaded)
    }
    boundRuntime = null
  }

  function attachRuntimeListeners (runtime: any): void {
    if (!runtime || runtime === boundRuntime) return
    detachRuntimeListeners()
    if (typeof runtime.on === 'function') {
      runtime.on('PROJECT_START', onProjectStart)
      runtime.on('PROJECT_RUN_START', reapplyPalette)
      runtime.on('PROJECT_LOADED', onProjectLoaded)
      boundRuntime = runtime
    }
  }

  function ensureBaseline (): SonicBaseline | null {
    const runtime = scaffold?.vm?.runtime
    if (runtime) attachRuntimeListeners(runtime)
    const found = findSonic(scaffold)
    if (!found) return null
    if (baseline && baseline.target === found.target) return baseline
    if (baseline) {
      destroyUnusedSkins(baseline.renderer, null, ownedSkins)
      skinCache.clear()
      warnedMissingClassic = false
    }
    baseline = captureBaseline(found.target, found.vm, found.renderer)
    applied = null
    attachRuntimeListeners(found.vm.runtime)
    return baseline
  }

  function reconcile (state: SonicBaseline): void {
    const useClassic = resolveUseClassic(currentSettings, customSprites, state.wetPrefixes)
    const useCustom = currentSettings.characterStyle === 'custom'

    if (useClassic && state.classicMissingCount > 0 && !warnedMissingClassic) {
      warnedMissingClassic = true
      notify('Some classic run costumes are missing; falling back to default poses for missing frames')
    }
    if (useCustom && customSprites.size === 0 && !warnedEmptyCustom) {
      warnedEmptyCustom = true
      notify('Custom character style active with no imported PNG files; using default poses')
    } else if (!useCustom || customSprites.size > 0) {
      warnedEmptyCustom = false
    }

    if (useClassic && state.classicRunRight.length === 8 && state.classicRunLeft.length === 8) {
      writeList(state.runRightList, state.classicRunRight)
      writeList(state.runLeftList, state.classicRunLeft)
    } else {
      writeList(state.runRightList, state.originalRunRight)
      writeList(state.runLeftList, state.originalRunLeft)
    }

    const costumes: any[] = state.target.sprite.costumes
    for (let i = 0; i < state.originalCostumes.length; i++) {
      const costume = costumes[i]
      if (!costume) continue
      const customChoice = useCustom ? resolveCustomForCostume(i, state, customSprites, useClassic) : null
      if (customChoice) {
        const pivotOrig = state.originalCostumes[customChoice.pivotIndex]
        const bound = bindCustomSkin(customChoice.sprite, pivotOrig, state.renderer, skinCache, ownedSkins)
        applyCostumeFields(costume, bound)
        continue
      }
      const classicSourceIndex = useClassic ? state.classicPairs.get(i) : undefined
      const source = classicSourceIndex !== undefined
        ? state.originalCostumes[classicSourceIndex]
        : state.originalCostumes[i]
      applyCostumeFields(costume, source)
    }

    syncSonicDrawables(state)
    destroyUnusedSkins(state.renderer, costumes, ownedSkins)
    applySonicColorEffect(state, PALETTE_COLOR_EFFECT[currentSettings.palette])
    state.vm?.runtime?.requestRedraw?.()
    applied = currentSettings
  }

  return {
    apply (settings: Record<string, any>): void {
      if (disposed) return
      currentSettings = normalizeSettings(settings, notify)
      const state = ensureBaseline()
      if (!state) {
        notify('Sonic sprite target not found; settings will apply once the project loads')
        return
      }
      if (applied?.characterStyle === currentSettings.characterStyle &&
          applied.runCycle === currentSettings.runCycle && applied.palette === currentSettings.palette) return
      reconcile(state)
    },

    async importFiles (files: File[]): Promise<void> {
      if (disposed) return
      const state = ensureBaseline()
      if (!state) {
        notify('Cannot import custom sprites before the Sonic target is loaded')
        return
      }
      const list = Array.from(files ?? [])
      if (list.length === 0) return
      const generation = ++importGeneration
      const current = () => !disposed && generation === importGeneration && baseline === state
      const pending = new Map<string, CustomSprite>()

      let warningCount = 0
      let suppressedWarnings = 0
      const warnBounded = (message: string): void => {
        if (!current()) return
        if (warningCount < MAX_WARNINGS) {
          warningCount++
          notify(message)
        } else {
          suppressedWarnings++
        }
      }

      if (list.length > MAX_FILES) {
        warnBounded(`Too many sprite files (${list.length}); only the first ${MAX_FILES} will be inspected`)
      }

      const limit = Math.min(list.length, MAX_FILES)
      let totalBytes = 0
      for (let i = 0; i < limit; i++) {
        if (!current()) return
        const file = list[i]
        if (!file || typeof file.name !== 'string') continue
        if (totalBytes + file.size > MAX_TOTAL_BYTES) {
          warnBounded(`Stopped importing sprites: total size exceeds ${MAX_TOTAL_BYTES} bytes`)
          break
        }
        totalBytes += Math.max(0, file.size || 0)

        const decoded = await loadValidatedPng(file, state.costumeByName, warnBounded)
        if (!current()) return
        if (decoded) pending.set(decoded.name, decoded)
      }

      if (suppressedWarnings > 0) {
        notify(`Skipped ${suppressedWarnings} additional sprite file warning(s)`)
      }
      if (!pending.size) throw Error('No valid poses matched the Sonic costume names.')
      if (ensureBaseline() !== state || !current()) return
      // replace poses only after a full import, so a superseded decode never evicts a newer skin
      for (const [name, sprite] of pending) {
        const previous = customSprites.get(name)
        if (previous) skinCache.delete(previous)
        customSprites.set(name, sprite)
      }
      if (currentSettings.characterStyle === 'custom') reconcile(state)
    },

    dispose (): void {
      if (disposed) return
      disposed = true
      detachRuntimeListeners()
      customSprites.clear()
      skinCache.clear()
      if (baseline) {
        const costumes: any[] = baseline.target?.sprite?.costumes
        writeList(baseline.runRightList, baseline.originalRunRight)
        writeList(baseline.runLeftList, baseline.originalRunLeft)
        if (Array.isArray(costumes)) {
          for (let i = 0; i < baseline.originalCostumes.length; i++) {
            if (costumes[i]) applyCostumeFields(costumes[i], baseline.originalCostumes[i])
          }
        }
        syncSonicDrawables(baseline)
        destroyUnusedSkins(baseline.renderer, costumes, ownedSkins)
        applySonicColorEffect(baseline, baseline.originalColorEffect)
        baseline.vm?.runtime?.requestRedraw?.()
        baseline = null
      }
      ownedSkins.clear()
    },
  }
}
