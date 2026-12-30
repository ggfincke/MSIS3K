// tools/replay/web-parity-browser.ts
// load one archive through a web loader, then play tapes in it & trace state, looks & canvases

import {zoneOfSprite} from '../../web/art-owners.ts'
import {createPlayer, loadCampaign} from '../../web/loader.ts'
import {useArchiveLoader} from '../../web/project-loader.ts'
import type {ZoneArt} from '../../web/zone-art.ts'
import {archiveSettings} from '../core/archive-settings.mjs'
import {STORAGE_KEY} from '../core/turbowarp-extensions.mjs'
import {EMPTY_LIST_HASH, exactJson, fnv1a, listHash} from './observe-core.mjs'
import {createStepper, nextTask, scanArchive} from './stepper-browser.mjs'
import {attachSkProbe} from './sk-probe.ts'
import {
  assertSkMap, assertSkSlotValues, SK_HANDOFFS, skCrossMapValid, skEntryMap, skInitialMap, skRoute,
  type SkEvidence, type SkRoute, type SkTransfer,
} from './sk-replay.ts'
import {
  createLatePacer, findVisibleBlankSkin, LATE_ZONES, MIN_LATE_BLANK_COSTUMES, presetZoneAtTick,
  type LateEvidence, type LatePacer, type ZoneWait,
} from './web-parity-late.ts'

export type {LateEvidence, ZoneWait} from './web-parity-late.ts'

// late is the web loader w/ each zone's art held back until the game enters that zone
export type Loader = 'stock' | 'web' | 'late'
// each sprite's costumes in archive order, as [costume name, asset id]
export type ArchiveArt = Record<string, Array<[string, string]>>
export interface Pixels {step: number, width: number, height: number, data: string}

export interface GlInfo {
  renderer: string
  vendor: string
  version: string
  unmaskedRenderer: string | null
  unmaskedVendor: string | null
}

export interface LoadReport {
  loadMs: number
  heapPeak: number
  heapAfter: number
  targets: string[]
  canvas: [number, number]
  gl: GlInfo
}

export interface TapeInput {
  ticks: number
  events: Record<string, any[]>
  physical?: Record<string, any[]>
  localStorage?: Record<string, any>
}

export interface PlayOptions {
  refresh: number
  // the other side's canvas hashes by step, so this page can keep its own pixels at the first mismatch
  against?: Record<number, string>
  // a step whose pixels to keep whether or not it is a sample
  keep?: number
}

// a costume the tape stamped or showed
export interface Drawn {
  sprite: string
  costume: string
  // the image it draws: archive asset id, center & resolution
  art: string
  // times the ticks' rows drew it, & canvas samples w/ it on the stage
  draws: number
  samples: number
  firstSample: number | null
  area: number
}

export interface Chunk {done: boolean, step: number, tick: number, rows: string[], canvases: string[]}
export interface SlotAssertion {
  t: number
  step: number
  tick: number
  frame: number
  sample: number
  values: string
}
export interface Finish {
  steps: number
  ticks: number
  samples: number
  ms: number
  drawn: Drawn[]
  storage: string
  mismatch: Pixels | null
  late?: LateEvidence
  assertions?: SlotAssertion[]
  sk?: SkEvidence
}

interface Look {text: string, sprite: string, costume: any, onStage: boolean}
interface Row {t: number, step: number, v?: Record<string, unknown>, l?: Record<string, string>, q?: Record<string, number>, r?: number, p?: number}

const EFFECTS = ['color', 'fisheye', 'whirl', 'pixelate', 'mosaic', 'brightness', 'ghost']
const SAMPLE_EVERY = 7
// a change to one of these starts a run of steps that are all sampled, tickless ones too
const WATCHED = ['s3k_zone_index', 's3k_act', 'mode']
const WATCH_STEPS = 120
const MAX_IDLE_STEPS = 1000
const ZONES = [...LATE_ZONES]
const HEX64 = /^[0-9a-f]{64}$/
// the one sprite whose sound starts a tape may expect, traced as count:last name
const SOUND_SPRITE = 'S3K SFX'

let vm: any, runtime: any, renderer: any, stepper: any, stage: any
let lists: any[] = [], writtenLists: any[] = [], originals: any[] = [], initialTargets: any[] = []
// * the packaged runtime renumbers costume.assetId in load order, so every look & the inventory use the archive's own id
const assetIds = new Map<any, string>()
let stamps: Look[] = [], sounds = '0:'
let pixels = new Uint8Array(0)
let art: ZoneArt | null = null, latePacer: LatePacer | null = null, loaderMode: Loader = 'stock', blankSkin = -1
let archiveSha256 = ''
let session: Session | null = null

const encode = (value: unknown) => typeof value === 'number' ? value : String(value)
const fold = (seed: number, value: number) => Math.imul(seed ^ value, 0x01000193) >>> 0
const artOf = (costume: any) => assetIds.get(costume) + '@' + costume.rotationCenterX + ',' + costume.rotationCenterY + '/' + costume.bitmapResolution

async function fetched(path: string): Promise<Response> {
  const response = await fetch(path)
  if (!response.ok) throw new Error(path + ' failed to load: ' + response.status)
  return response
}

// everything a drawable's picture depends on, in the observer's field order
function lookOf(target: any): Look {
  const costume = target.getCostumes()[target.currentCostume], sprite = target.getName()
  const clip = renderer._allDrawables[target.drawableID]?.clipbox
  const fields = [sprite, target.x, target.y, target.direction, target.size, costume ? artOf(costume) : '', ...EFFECTS.map(effect => target.effects[effect]), target.rotationStyle]
  if (clip) fields.push('clip', clip.x_min, clip.y_min, clip.x_max, clip.y_max)
  const onStage = Math.abs(target.x) <= runtime.stageWidth / 2 && Math.abs(target.y) <= runtime.stageHeight / 2 && target.effects.ghost < 100
  return {text: fields.join('|'), sprite, costume, onStage}
}

// pairs each loaded costume w/ its archive entry, refusing any missing, renamed, reordered or placeholder one
function nameAssets(art: ArchiveArt): void {
  const loaded = originals.map(target => target.getName()).sort(), expected = Object.keys(art).sort()
  if (loaded.join('\n') !== expected.join('\n')) throw new Error('The loaded sprites differ from the archive: ' + loaded.length + ' of ' + expected.length)
  for (const target of originals) {
    const sprite = target.getName(), costumes = target.getCostumes(), entries = art[sprite]
    if (costumes.length !== entries.length) throw new Error(sprite + ' loaded ' + costumes.length + ' of ' + entries.length + ' costumes')
    entries.forEach(([name, assetId], i) => {
      if (costumes[i].name !== name) throw new Error(sprite + ' costume ' + i + ' is ' + costumes[i].name + ', but the archive has ' + name)
      if (costumes[i].broken) throw new Error(sprite + ' costume ' + name + ' loaded as the placeholder image')
      assetIds.set(costumes[i], assetId)
    })
  }
}

// svg skins finish on an image event after the load resolves
async function skinsReady(): Promise<void> {
  const deadline = performance.now() + 30_000
  for (const costume of originals.flatMap(target => target.getCostumes())) {
    while (!renderer._allSkins[costume.skinId]?.isMetricsReady()) {
      if (performance.now() > deadline) throw new Error('Costume ' + costume.name + ' still has no texture 30 s after the load')
      await new Promise(resolve => setTimeout(resolve, 20))
    }
  }
}

// the state each tape starts from, taken once after the load
function snapshotTargets(): void {
  const written = new Set(writtenLists)
  initialTargets = originals.map(target => {
    const variables: any[] = Object.values(target.variables)
    return {
      target,
      scalars: variables.filter(variable => variable.type === '').map(variable => [variable, variable.value]),
      lists: variables.filter(variable => variable.type === 'list' && (!target.isStage || written.has(variable))).map(variable => [variable, variable.value.slice()]),
      currentCostume: target.currentCostume, volume: target.volume, effects: {...target.effects},
      x: target.x, y: target.y, direction: target.direction, size: target.size,
      visible: target.visible, rotationStyle: target.rotationStyle, layer: target.isStage ? -1 : target.getLayerOrder(),
    }
  })
}

function restoreTarget(saved: any): void {
  const {target} = saved
  for (const [variable, value] of saved.scalars) variable.value = value
  for (const [list, value] of saved.lists) { list.value = value.slice(); list._monitorUpToDate = true }
  target.setCostume(saved.currentCostume)
  target.volume = saved.volume
  target.clearEffects()
  for (const [effect, value] of Object.entries(saved.effects)) if (value !== 0) target.setEffect(effect, value)
  const drawable = renderer._allDrawables[target.drawableID]
  if (drawable && 'clipbox' in drawable) drawable.clipbox = null
  if (drawable && 'blendMode' in drawable) drawable.blendMode = 'default'
  if (target.isStage) return
  target.setXY(saved.x, saved.y, true)
  target.setDirection(saved.direction)
  target.setSize(saved.size)
  target.setVisible(saved.visible)
  target.setRotationStyle(saved.rotationStyle)
}

function restoreInitialState(): void {
  vm.stopAll()
  for (const target of [...runtime.targets]) if (!target.isOriginal) runtime.disposeTarget(target)
  initialTargets.forEach(restoreTarget)
  for (const {target} of initialTargets.filter(saved => saved.layer >= 0).sort((a, b) => a.layer - b.layer)) target.goToFront()
  runtime.ext_pen.clear()
  runtime.ext_Gamepad?.setAxisDeadzone?.({DEADZONE: 0.1})
}

function resetStorage(seed: Record<string, any> | null): void {
  localStorage.clear()
  runtime.ext_localstorage?.removeAll()
  for (const [KEY, VALUE] of Object.entries(seed ?? {})) runtime.ext_localstorage?.set({KEY, VALUE})
  if (seed) localStorage.setItem(STORAGE_KEY, JSON.stringify({time: 0, data: seed}))
  else localStorage.removeItem(STORAGE_KEY)
}

// the stamp log holds each stamp's look since the pen layer was last erased, & the sound probe counts starts
function watchDrawing(): void {
  const pen = runtime.ext_pen, stamp = pen._stamp.bind(pen), clear = pen.clear.bind(pen)
  pen._stamp = (target: any) => {
    const costume = target.getCostumes()[target.currentCostume]
    const drawable = renderer._allDrawables?.[target.drawableID]
    const drawableSkinId = drawable?.skin?.id ?? drawable?._skin?.id ?? -1
    if (blankSkin >= 0 && (costume?.skinId === blankSkin || drawableSkinId === blankSkin)) {
      if (session) session.stampBlankHits++
      throw new Error(target.getName() + ' stamped a costume whose image had not arrived')
    }
    stamps.push(lookOf(target))
    stamp(target)
  }
  pen.clear = () => { stamps = []; clear() }
  const speaker = originals.find(target => target.getName() === SOUND_SPRITE)
  if (!speaker) throw new Error('The archive has no sprite ' + SOUND_SPRITE)
  const bank = speaker.sprite.soundBank, play = bank.playSound.bind(bank)
  bank.playSound = (target: any, soundId: string) => {
    const name = target.sprite.sounds.find((sound: any) => sound.soundId === soundId)?.name
    if (target.sprite === speaker.sprite) sounds = (parseInt(sounds) + 1) + ':' + name
    return play(target, soundId)
  }
}

const pause = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

async function finishArt(zones: number[]): Promise<void> {
  if (!art) return
  if (latePacer) {
    await latePacer.loadAll(zones)
    return
  }
  for (const zone of zones) {
    art.want(zone)
    art.pace.hurry()
    while (!art.ready(zone)) {
      if (art.fault()) throw new Error(art.fault())
      await pause(5)
    }
  }
}

function countBlankCostumes(): number {
  if (blankSkin < 0) return 0
  let count = 0
  for (const target of originals) {
    for (const costume of target.getCostumes()) if (costume.skinId === blankSkin) count++
  }
  return count
}

// the blank image is the one nearly every costume shares while the zones' art is held back
function findBlank(): void {
  const uses = new Map<number, number>()
  for (const {skinId} of originals.flatMap(target => target.getCostumes())) uses.set(skinId, (uses.get(skinId) ?? 0) + 1)
  const [skin, count] = [...uses].reduce((most, entry) => entry[1] > most[1] ? entry : most)
  if (count < MIN_LATE_BLANK_COSTUMES) throw new Error('Only ' + count + ' costumes were still blank after the load, so little would arrive late')
  blankSkin = skin
  const unready = latePacer ? latePacer.unreadyZones(ZONES) : ZONES.filter(zone => !art?.ready(zone))
  if (unready.length !== ZONES.length) {
    throw new Error('Late load preloaded zones before play started; only ' + unready.join(',') + ' remained unready')
  }
}

async function load(loader: Loader, base: string, expectedArchiveSha256?: string): Promise<LoadReport> {
  loaderMode = loader
  art = null
  latePacer = null
  blankSkin = -1
  archiveSha256 = ''
  const heap = () => (performance as any).memory?.usedJSHeapSize ?? 0
  let heapPeak = 0
  const sampler = setInterval(() => { heapPeak = Math.max(heapPeak, heap()) }, 250)
  const names: ArchiveArt = await (await fetched(base + '/art.json')).json()
  const archive = await (await fetched(base + '/archive.sb3')).arrayBuffer()
  const digest = sha256Hex(await crypto.subtle.digest('SHA-256', archive))
  if (expectedArchiveSha256 !== undefined && digest !== expectedArchiveSha256) {
    clearInterval(sampler)
    throw new Error('Loaded archive digest ' + digest + ' disagrees with expected ' + expectedArchiveSha256)
  }
  archiveSha256 = digest
  const began = performance.now()
  const scaffold = await createPlayer(document.getElementById('app')!)
  if (loader === 'stock') await scaffold.loadProject(archive)
  else if (loader === 'late') {
    art = useArchiveLoader(scaffold.vm, () => latePacer?.onChanged(), zoneOfSprite)
    latePacer = createLatePacer(art, ZONES)
    await loadCampaign(scaffold, archive)
  } else {
    art = useArchiveLoader(scaffold.vm, () => {}, zoneOfSprite)
    await loadCampaign(scaffold, archive)
    await finishArt(ZONES)
  }
  const loadMs = performance.now() - began
  clearInterval(sampler)
  vm = scaffold.vm
  runtime = vm.runtime
  renderer = runtime.renderer
  stage = runtime.getTargetForStage()
  originals = runtime.targets.filter((target: any) => target.isOriginal)
  if (loader === 'late') findBlank()
  nameAssets(names)
  await skinsReady()
  scaffold.relayout()
  const written = scanArchive(vm)
  lists = Object.values(stage.variables).filter((variable: any) => variable.type === 'list')
  writtenLists = lists.filter(list => written.has(list.id) || written.has(list.name))
  stepper = createStepper(vm, archiveSettings(stage))
  if (stepper.clock !== 'tick') throw new Error('Web parity needs a display-rate archive')
  snapshotTargets()
  watchDrawing()
  checkGl('load')
  const {drawingBufferWidth, drawingBufferHeight} = renderer.gl
  return {
    loadMs, heapPeak: Math.max(heapPeak, heap()), heapAfter: heap(),
    targets: originals.map(target => target.getName()), canvas: [drawingBufferWidth, drawingBufferHeight],
    gl: readGlInfo(),
  }
}

function readGlInfo(): GlInfo {
  const {gl} = renderer
  const info = gl.getExtension('WEBGL_debug_renderer_info')
  return {
    renderer: String(gl.getParameter(gl.RENDERER) ?? ''),
    vendor: String(gl.getParameter(gl.VENDOR) ?? ''),
    version: String(gl.getParameter(gl.VERSION) ?? ''),
    unmaskedRenderer: info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL) ?? '') : null,
    unmaskedVendor: info ? String(gl.getParameter(info.UNMASKED_VENDOR_WEBGL) ?? '') : null,
  }
}

function checkGl(when: string): void {
  const {gl} = renderer
  if (gl.isContextLost()) throw new Error('Lost the WebGL context at ' + when)
  const error = gl.getError()
  if (error) throw new Error('WebGL error ' + error + ' at ' + when)
}

const hex = (digest: ArrayBuffer) => [...new Uint8Array(digest).slice(0, 8)].map(byte => byte.toString(16).padStart(2, '0')).join('')
const sha256Hex = (digest: ArrayBuffer) => [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('')

// the premultiplied pixels a skin's texture holds on the gpu; use sees the texture while it is still bound
function readTexture(skin: any, use?: (width: number, height: number) => void): Uint8Array<ArrayBuffer> {
  const {gl} = renderer, texture = skin.getTexture([100, 100])
  const [width, height] = (skin._textureSize ?? skin.size).map(Math.floor)
  const data = new Uint8Array(width * height * 4), framebuffer = gl.createFramebuffer()
  renderer._doExitDrawRegion()
  gl.bindTexture(gl.TEXTURE_2D, texture)
  gl.bindFramebuffer(gl.FRAMEBUFFER, framebuffer)
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0)
  const complete = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE
  if (complete) gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, data)
  gl.bindFramebuffer(gl.FRAMEBUFFER, null)
  gl.deleteFramebuffer(framebuffer)
  if (!complete) throw new Error('Skin ' + skin.id + ' has no readable ' + width + 'x' + height + ' texture')
  use?.(width, height)
  return data
}

// one line per costume in order; textures adds a hash of its gpu pixels, taken once per skin
const textureHashes = new Map<number, Promise<string>>()
async function inventory(sprite: string, textures: boolean): Promise<string[]> {
  if (art && ZONES.some(zone => !art!.ready(zone))) {
    await finishArt(ZONES)
    await skinsReady()
  }
  const costumes: any[] = originals.find(target => target.getName() === sprite).getCostumes(), lines: string[] = []
  for (const [i, costume] of costumes.entries()) {
    const skin = renderer._allSkins[costume.skinId]
    if (textures && !textureHashes.has(skin.id)) textureHashes.set(skin.id, crypto.subtle.digest('SHA-256', readTexture(skin)).then(hex))
    const line = [sprite, i, costume.name, assetIds.get(costume), costume.rotationCenterX, costume.rotationCenterY, costume.bitmapResolution, costume.size, [...skin.rotationCenter].slice(0, 2), skin.size]
    if (textures) line.push(await textureHashes.get(skin.id))
    lines.push(exactJson(line))
  }
  checkGl('the inventory of ' + sprite)
  return lines
}

// negative control: blank every skin that draws this art, leaving its costumes' records alone
function withhold(art: string): number {
  const skins = new Set<number>(originals.flatMap(target => target.getCostumes()).filter(costume => artOf(costume) === art).map(costume => costume.skinId))
  const {gl} = renderer
  let opaque = 0
  for (const id of skins) {
    const before = readTexture(renderer._allSkins[id], (width, height) => {
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(width * height * 4))
    })
    for (let i = 3; i < before.length; i += 4) if (before[i]) opaque++
    if (readTexture(renderer._allSkins[id]).some(Boolean)) throw new Error('Skin ' + id + ' still has pixels after the blank')
  }
  checkGl('the withheld image')
  return opaque
}

// during the black handoff s3k_act still belongs to the old zone. resolve the destination
// from its public selection, including the knuckles variant, until the new clock takes over
function wantedMap(active: Session, zone: number): number {
  if (!active.probe) return 0
  const read = (name: string) => Number(stepper.named(name).value)
  if (active.currentZone === null) return skInitialMap(zone, active.tape)
  if (active.currentZone !== zone) {
    return skEntryMap(zone, read('s3k_zone_act'), read('s3k_character'))
  }
  const mode = stepper.named('mode').value
  const liveAct = read('s3k_act')
  if (read('hfr_frame') === 0 || liveAct === active.currentAct) {
    active.carryLingerAct = null
  }
  if (mode !== 'play') return active.currentAct
  if (active.carryLingerAct !== null && liveAct === active.carryLingerAct) return active.currentAct
  return liveAct
}

// * the player skips whole steps while a zone's art is on its way. a wait inside the stepper would still advance the tape
async function ready(): Promise<void> {
  if (!art || !session) return
  const liveZone = Number(stepper.named('s3k_zone_index').value)
  let preset: number | null = null
  const nextTick = session.tick + 1
  if (nextTick > session.peekedTick) {
    session.peekedTick = nextTick
    preset = presetZoneAtTick(session.tape.events, nextTick)
  }
  const zone = preset ?? liveZone
  if (!ZONES.includes(zone as (typeof LATE_ZONES)[number])) return
  if (loaderMode === 'late' && latePacer) {
    const act = wantedMap(session, zone)
    if (session.probe) assertSkMap(zone, act, SK_HANDOFFS.includes(session.sk!.id))
    const isEntry = session.currentZone === null
    const isHandoff = !isEntry && (zone !== session.currentZone || act !== session.currentAct)
    if (!isEntry && !isHandoff && art.ready(zone, act)) return
    const fromZone = isEntry ? null : session.currentZone
    session.currentZone = zone
    session.currentAct = act
    if (!isEntry && fromZone !== zone) {
      // the menu may have requested different art before the first stage actually loaded
      const fromAct = Number(session.probe?.lastTick()?.before.s3k_act)
      const carry = Number(stepper.named('s3k_zone_carry').value)
      const mode = stepper.named('mode').value
      const liveAct = Number(stepper.named('s3k_act').value)
      if (session.probe && !skCrossMapValid(fromAct, act, liveAct, carry, mode, Number(stepper.named('hfr_frame').value) === 0)) {
        throw new Error('Unexpected s3k_act ' + liveAct + ' during zone crossing ' + fromZone + '/' + fromAct + ' -> ' + zone + '/' + act)
      }
      session.carryLingerAct = liveAct === fromAct && fromAct !== act ? fromAct : null
    } else {
      session.carryLingerAct = null
    }
    const wasReady = art.ready(zone, act)
    const blankBefore = countBlankCostumes()
    const began = performance.now()
    if (!wasReady) {
      await latePacer.loadZone(zone, act)
      await skinsReady()
    }
    const waitMs = performance.now() - began
    const becameReady = art.ready(zone, act)
    const blankAfter = countBlankCostumes()
    const unreadyZonesAfter = latePacer.unreadyZones(ZONES)
    if (isEntry || isHandoff) {
      session.zoneWaits.push({
        kind: isEntry ? 'entry' : 'handoff',
        zone,
        ...(act ? {act} : {}),
        fromZone,
        step: session.step,
        tick: session.tick,
        wasReady,
        becameReady,
        waitMs,
        blankBefore,
        blankAfter,
        unreadyZonesAfter,
      })
    }
    return
  }
  if (art.ready(zone)) return
  await finishArt([zone])
  await skinsReady()
}

// one tape's run: what each step left, measured from the row before
class Session {
  rows: string[] = []
  canvases: any[] = []
  hashing: Promise<void>[] = []
  drawn = new Map<any, Drawn>()
  mismatch: Pixels | null = null
  step = 0
  tick = 0
  idle = 0
  samples = 0
  watchUntil = 0
  began = performance.now()
  watched = ''
  vars: Record<string, unknown> = {}
  listHashes: Record<string, string> = {}
  looks: Record<string, number> = {}
  currentZone: number | null = null
  currentAct = 0
  carryLingerAct: number | null = null
  sk?: SkRoute
  inputSha256?: string
  tapeSha256?: string
  probe?: ReturnType<typeof attachSkProbe>
  skEvidence?: SkEvidence
  assertions: SlotAssertion[] = []
  transfers?: SkTransfer[]
  peekedTick = 0
  initialBlankCostumes = 0
  initialUnreadyZones: number[] = []
  zoneWaits: ZoneWait[] = []
  visibleBlankChecks = 0
  visibleBlankHits = 0
  stampBlankHits = 0
  tape: TapeInput
  options: PlayOptions

  constructor(tape: TapeInput, options: PlayOptions) {
    this.tape = tape
    this.options = options
    this.watched = watchedValues()
    this.initialBlankCostumes = countBlankCostumes()
    this.initialUnreadyZones = art ? ZONES.filter(zone => !art!.ready(zone)) : []
    for (const [name, value] of scalarValues()) this.vars[name] = value
    for (const list of lists) this.listHashes[list.name] = listHash(list.value)
  }

  lateEvidence(): LateEvidence {
    return {
      initialBlankCostumes: this.initialBlankCostumes,
      initialUnreadyZones: this.initialUnreadyZones,
      waits: this.zoneWaits,
      ...(this.transfers ? {transfers: this.transfers} : {}),
      visibleBlankChecks: this.visibleBlankChecks,
      visibleBlankHits: this.visibleBlankHits,
      stampBlankHits: this.stampBlankHits,
    }
  }

  recordState(row: Row): void {
    for (const [name, value] of scalarValues()) if (!Object.is(value, this.vars[name])) (row.v ??= {})[name] = this.vars[name] = value
    for (const list of writtenLists) {
      if (!list.value.length && this.listHashes[list.name] === EMPTY_LIST_HASH) continue
      const value = listHash(list.value)
      if (value !== this.listHashes[list.name]) (row.l ??= {})[list.name] = this.listHashes[list.name] = value
    }
  }

  // the stepper has paid this slot but hasn't applied the next tape event yet
  recordSlot(t: number, names: string[]): void {
    const tick = this.probe?.lastTick()
    const step = this.step + 1
    if (!tick || tick.slot < 1 || tick.slot >= tick.due || tick.tapeTick + (step - tick.step) !== t) {
      throw Error('Unbound first slot at tape tick ' + t)
    }
    const values = Object.fromEntries(scalarValues(new Set(names)))
    assertSkSlotValues(tick, names, values, {
      step, previousState: this.vars, events: this.tape?.events, tapeTicks: this.tape?.ticks,
    })
    this.assertions.push({t, step, tick: tick.tick, frame: tick.frame, sample: tick.sample,
      values: exactJson(values)})
  }

  // r covers the visible sprites, p the stamps under them too, & q each sprite's share of p so a difference has names
  recordLooks(row: Row, shown: Array<Look & {clone: boolean}>): void {
    const looks: Record<string, number> = {}
    row.r = row.p = 0
    for (const look of [...stamps, ...shown]) {
      const value = fnv1a(look.text)
      row.p = fold(row.p, value)
      looks[look.sprite] = fold(looks[look.sprite] ?? 0, value)
      if ('clone' in look) row.r = fold(row.r, fold(value, Number(look.clone)))
      if (look.costume) this.use(look).draws++
    }
    for (const sprite of new Set([...Object.keys(this.looks), ...Object.keys(looks)])) {
      if (looks[sprite] !== this.looks[sprite]) (row.q ??= {})[sprite] = looks[sprite] ?? 0
    }
    this.looks = looks
  }

  use({sprite, costume}: Look): Drawn {
    let entry = this.drawn.get(costume)
    if (!entry) this.drawn.set(costume, entry = {sprite, costume: costume.name, art: artOf(costume), draws: 0, samples: 0, firstSample: null, area: costume.size[0] * costume.size[1] / costume.bitmapResolution ** 2})
    return entry
  }

  sampleCanvas(ended: boolean, shown: Look[]): void {
    const {width, height} = readCanvas(), {step, tick} = this, {against} = this.options
    const line: any[] = [step, tick, ended, null]
    this.canvases.push(line)
    this.samples++
    const onStage = new Map([...stamps, ...shown].filter(look => look.costume && look.onStage).map(look => [look.costume, look]))
    for (const look of onStage.values()) {
      const entry = this.use(look)
      entry.samples++
      entry.firstSample ??= step
    }
    const copy = step === this.options.keep || (against && !this.mismatch) ? pixels.slice() : null
    this.hashing.push(crypto.subtle.digest('SHA-256', pixels).then(digest => {
      line[3] = hex(digest)
      const wanted = step === this.options.keep || (against && against[step] !== line[3])
      if (copy && wanted && !(this.mismatch && this.mismatch.step <= step)) this.mismatch = {step, width, height, data: base64(copy)}
    }))
  }

  // * runs whole between two task boundaries, so nothing the page awaits can change what a step left
  record(ended: number | null): void {
    this.step++
    this.idle = ended === null ? this.idle + 1 : 0
    if (this.idle > MAX_IDLE_STEPS) throw new Error('The display clock ran no tick in ' + MAX_IDLE_STEPS + ' steps')
    if (ended !== null) this.tick = ended
    if (blankSkin >= 0) {
      this.visibleBlankChecks++
      const hit = findVisibleBlankSkin(runtime, renderer, blankSkin)
      if (hit) {
        this.visibleBlankHits++
        throw new Error(hit.sprite + (hit.clone ? ' clone' : '') + ' was visible at step ' + this.step + ' (tick ' + this.tick + ') with a costume whose image had not arrived (' + hit.costume + ')')
      }
    }
    const values = watchedValues()
    if (values !== this.watched) this.watchUntil = this.step + WATCH_STEPS
    this.watched = values
    const sampled = (ended !== null && ended % SAMPLE_EVERY === 0) || this.step <= this.watchUntil || this.step === this.options.keep
    if (ended === null && !sampled) return
    const shown = visibleLooks()
    if (ended !== null) {
      const row: Row = {t: ended, step: this.step}
      this.recordState(row)
      this.recordLooks(row, shown)
      this.rows.push(exactJson(row))
    }
    if (sampled) this.sampleCanvas(ended !== null, shown)
  }
}

const watchedValues = () => exactJson(WATCHED.map(name => stepper.named(name).value))

function * scalarValues(wanted?: Set<string>): Generator<[string, unknown]> {
  for (const variable of stepper.scalars) {
    if (!wanted || wanted.has(variable.name)) yield [variable.name, encode(variable.value)]
  }
  for (const target of originals) if (!target.isStage) {
    const name = 'clones:' + target.getName()
    if (!wanted || wanted.has(name)) yield [name, target.sprite.clones.length - 1]
  }
  const sound = SOUND_SPRITE + '@sound'
  if (!wanted || wanted.has(sound)) yield [sound, sounds]
}

const visibleLooks = () => runtime.targets.filter((target: any) => !target.isStage && target.visible)
  .sort((a: any, b: any) => a.getLayerOrder() - b.getLayerOrder())
  .map((target: any) => ({...lookOf(target), clone: !target.isOriginal}))

// redraws the frame the step left & reads it in the same task, since the drawing buffer isn't preserved
function readCanvas(): {width: number, height: number} {
  renderer.dirty = true
  renderer.draw()
  const {gl} = renderer, width = gl.drawingBufferWidth, height = gl.drawingBufferHeight
  if (pixels.length !== width * height * 4) pixels = new Uint8Array(width * height * 4)
  gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, pixels)
  if (gl.isContextLost()) throw new Error('Lost the WebGL context')
  return {width, height}
}

function base64(bytes: Uint8Array): string {
  let text = ''
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(text)
}

// every tape starts from the same reset, the first one too, so a trace doesn't depend on what the page played before
function start(
  tape: TapeInput,
  options: PlayOptions,
  sk?: SkRoute,
  names?: Record<string, string[]>,
  inputSha256?: string,
  tapeSha256?: string,
  expectedArchiveSha256?: string,
): string {
  session?.probe?.dispose()
  if (!sk && (tape.physical !== undefined || inputSha256 !== undefined)) {
    throw new Error('Unexpected physical controls without scoped route')
  }
  const route = sk ? skRoute(sk.id, tape) : undefined
  if (route) {
    if (sk!.zone !== route.zone || sk!.campaign !== route.campaign) {
      throw new Error('Scoped route mismatch for ' + sk!.id)
    }
    if (!HEX64.test(archiveSha256)) {
      throw new Error('Missing loaded archive digest before observing ' + route.id)
    }
    if (expectedArchiveSha256 !== undefined && expectedArchiveSha256 !== archiveSha256) {
      throw new Error('Supplied archive digest disagrees with loaded archive for ' + route.id)
    }
    if (typeof tapeSha256 !== 'string' || !HEX64.test(tapeSha256)) {
      throw new Error('Missing scoped tape digest before observing ' + route.id)
    }
    if (tape.physical !== undefined
      ? (typeof inputSha256 !== 'string' || !HEX64.test(inputSha256))
      : inputSha256 !== undefined) {
      throw new Error('Missing or unexpected scoped input digest before observing ' + route.id)
    }
  }
  resetStorage(tape.localStorage ?? null)
  restoreInitialState()
  stamps = []
  sounds = '0:'
  stepper.start((tick: number) => tape.events[tick], tape.ticks, {
    refresh: options.refresh,
    physical: tape.physical ?? null,
    beforeNextTick: (tick: number) => {
      if (names?.[tick]) session!.recordSlot(tick, names[tick])
    },
  })
  session = new Session(tape, options)
  if (route) {
    session.sk = route
    session.inputSha256 = inputSha256
    session.tapeSha256 = tapeSha256
    session.probe = attachSkProbe(vm, route, options.refresh, () => stepper.ran() + 1, true, {
      archiveSha256,
      tapeSha256: tapeSha256!,
      initialVars: session.vars,
      events: tape.events, tapeTicks: tape.ticks,
      ...(inputSha256 !== undefined ? {inputSha256} : {}),
      ...(names ? {expectNames: names} : {}),
    })
  }
  return exactJson({v: session.vars, l: session.listHashes})
}

async function advance(steps: number): Promise<Chunk> {
  const active = session!
  const until = active.step + steps
  while (active.step < until && active.tick < active.tape.ticks) {
    await ready()
    active.record(stepper.step())
    await nextTask()
  }
  if (active.probe && loaderMode === 'late' && active.tick >= active.tape.ticks) await ready()
  await Promise.all(active.hashing.splice(0))
  return {done: active.tick >= active.tape.ticks, step: active.step, tick: active.tick, rows: active.rows.splice(0), canvases: active.canvases.splice(0).map(exactJson)}
}

function finish(): Finish {
  checkGl('the end of a tape')
  const active = session!
  const saved = localStorage.getItem(STORAGE_KEY)
  const {step: steps, tick: ticks, samples, began, mismatch} = active
  if (active.probe) {
    if (ticks >= active.tape.ticks) {
      if (active.tape.physical && Object.keys(active.tape.physical).some(step => Number(step) > steps)) {
        throw new Error('Physical input extends past the last VM step')
      }
      const evidence = active.probe.finish()
      if (evidence.archiveSha256 !== archiveSha256 || evidence.tapeSha256 !== active.tapeSha256 ||
          evidence.inputSha256 !== active.inputSha256) {
        throw new Error('Scoped replay evidence lost supplied identity digests')
      }
      active.skEvidence = evidence
      active.transfers = evidence.transfers
    } else active.probe.dispose()
    active.probe = undefined
  }
  return {
    steps, ticks, samples, ms: performance.now() - began,
    drawn: [...active.drawn.values()],
    storage: exactJson(saved === null ? null : JSON.parse(saved).data ?? null),
    mismatch,
    ...(active.assertions.length ? {assertions: active.assertions} : {}),
    ...(active.skEvidence ? {sk: active.skEvidence} : {}),
    ...(loaderMode === 'late' ? {late: active.lateEvidence()} : {}),
  }
}

window.addEventListener('webglcontextlost', () => { throw new Error('Lost the WebGL context') }, true)
Object.assign(window, {webParity: {load, inventory, withhold, start, advance, finish}})
