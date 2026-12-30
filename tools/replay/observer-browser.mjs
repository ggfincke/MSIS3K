// tools/replay/observer-browser.mjs
// step one of a zone's archives deterministically under an input tape & trace its state per simulation tick

// every trace row is labelled (row.t) by the tape tick its step ends on (tools/replay/stepper-browser.mjs numbers the dev play
// page's alike): a 60 fps archive records every tick, a 30 fps one its even ticks, a display-rate one a row per step
// that counts a tape tick, labelled by its last

import {VIEW} from '../core/engine.mjs'
import {EXTENSIONS, STORAGE_KEY} from '../core/turbowarp-extensions.mjs'
import {loadArchive, scanArchive, createStepper, nextTask} from './stepper-browser.mjs'
import {attachSkProbe} from './sk-probe.ts'
import {skRoute} from './sk-replay.ts'
import {
  formatTraceRow, fnv1a, EMPTY_LIST_HASH, listHash,
  snapshotFixedLists, verifyFixedLists, formatFixedListFault,
} from './observe-core.mjs'

// a display-rate run that goes this many frames w/o a tick has a stopped clock
const MAX_IDLE_FRAMES = 1000

const game = new URL(location.href).searchParams.get('game') ?? 'a'
const {vm, settings} = await loadArchive('/'+game+'.sb3', document.getElementById('app'))
const listFields = scanArchive(vm)
const runtime = vm.runtime
const stepper = createStepper(vm, settings)
const {clock, ticksPerStep, scalars, named} = stepper

const stage = runtime.getTargetForStage()
const lists = Object.values(stage.variables).filter(variable => variable.type === 'list')
const written = list => listFields.has(list.id) || listFields.has(list.name)
const writtenLists = lists.filter(written)
// immutable load-time baseline of every unwritten stage list, keyed by variable id
const fixedListBaselines = snapshotFixedLists(stage.variables, written)

// snapshot original vm state once after load so warm page reuse restores exact tick-0 state without reloading the sb3
const writtenListSet = new Set(writtenLists)
const initialSnapshot = runtime.targets.filter(target => target.isOriginal).map(target => {
  const vars = Object.values(target.variables)
  return {
    target,
    isStage: target.isStage,
    scalars: vars.filter(v => v.type === '').map(v => [v, v.value]),
    lists: vars.filter(v => v.type === 'list' && (!target.isStage || writtenListSet.has(v))).map(v => [v, v.value.slice()]),
    currentCostume: target.currentCostume,
    volume: target.volume,
    effects: {...target.effects},
    ...(!target.isStage && {
      x: target.x, y: target.y, direction: target.direction, size: target.size,
      visible: target.visible, rotationStyle: target.rotationStyle, layerOrder: target.getLayerOrder(),
    }),
  }
})
let hasRunOnce = false, runCount = 0, fixedListCorrupted = false, activeRuntimeMeta = {}, skProbe = null

function fixedListContext (extraContext = null) {
  return {
    clock,
    runCount,
    hasRunOnce,
    tick: session?.recorded ?? null,
    targetTicks: session?.tape?.ticks ?? null,
    frames: clock === 'tick' ? stepper.frames() : null,
    refresh: session?.refresh ?? null,
    jitter: session?.jitterSeed ?? null,
    glContextLost: Boolean(runtime.renderer?.gl?.isContextLost?.()),
    ...activeRuntimeMeta,
    ...(extraContext ?? {}),
  }
}

function checkFixedLists (checkpoint, extraContext = null) {
  const report = verifyFixedLists(stage.variables, fixedListBaselines, {
    checkpoint,
    sessionInitialLists: session?.initial?.lists ?? null,
    context: fixedListContext(extraContext),
  })
  if (!report.ok) fixedListCorrupted = true
  return report
}

function assertFixedLists (checkpoint, extraContext = null) {
  const report = checkFixedLists(checkpoint, extraContext)
  if (!report.ok) throw new Error(formatFixedListFault(report))
  return report
}

function restoreInitialState () {
  vm.stopAll()
  for (const target of [...runtime.targets]) if (!target.isOriginal) runtime.disposeTarget(target)
  for (const snap of initialSnapshot) {
    const {target} = snap
    for (const [variable, value] of snap.scalars) variable.value = value
    for (const [list, value] of snap.lists) { list.value = value.slice(); list._monitorUpToDate = true }
    target.setCostume(snap.currentCostume)
    target.volume = snap.volume
    target.clearEffects()
    for (const [effect, value] of Object.entries(snap.effects)) if (value !== 0) target.setEffect(effect, value)
    const drawable = runtime.renderer?._allDrawables?.[target.drawableID]
    if (drawable) {
      if ('clipbox' in drawable) drawable.clipbox = null
      if ('blendMode' in drawable) drawable.blendMode = 'default'
    }
    if (!snap.isStage) {
      target.setXY(snap.x, snap.y, true)
      target.setDirection(snap.direction)
      target.setSize(snap.size)
      target.setVisible(snap.visible)
      target.setRotationStyle(snap.rotationStyle)
    }
  }
  const ordered = initialSnapshot.filter(snap => !snap.isStage).sort((a, b) => a.layerOrder - b.layerOrder)
  for (const snap of ordered) snap.target.goToFront()
  if (pen) pen.clear()
  runtime.ext_Gamepad?.setAxisDeadzone?.({DEADZONE: 0.1})
  assertFixedLists('after-reset')
}

const hash = fnv1a

// one drawable's look, w/ every graphic effect & its rotation style; a render row marks a clone's name w/ #
// * the costume is the image it draws (asset id, rotation centre & resolution), not its name or number, so renamed or
//   renumbered costumes still compare equal while a swapped image or a moved centre differs
const EFFECTS = ['color', 'fisheye', 'whirl', 'pixelate', 'mosaic', 'brightness', 'ghost']
const costumeOf = target => {
  const costume = target.getCostumes()[target.currentCostume]
  return costume ? costume.assetId + '@' + costume.rotationCenterX + ',' + costume.rotationCenterY + '/' + costume.bitmapResolution : ''
}
// a renamed run names sprites & sprite locals by their new names (old -> new), so its rows read in the new vocabulary
let targetNames = {}, variableNames = {}
const nameOf = target => targetNames[target.getName()] ?? target.getName()
const look = (target, marker = '') => {
  const clip = runtime.renderer._allDrawables[target.drawableID]?.clipbox
  const fields = [nameOf(target) + marker, target.x, target.y, target.direction, target.size, costumeOf(target), ...EFFECTS.map(effect => target.effects[effect]), target.rotationStyle]
  if (clip) fields.push('clip', clip.x_min, clip.y_min, clip.x_max, clip.y_max)
  return fields.join('|')
}
// the sprites a run leaves out of its render & picture rows & clone counts, w/ their clones & stamps, so a build that
// adds sprites compares w/ an older one; empty unless the run names some
let ignoredTargets = new Set()
// visible drawables in layer order; hidden workers & the stage are excluded
const visible = () => runtime.targets.filter(target => !target.isStage && target.visible && !ignoredTargets.has(nameOf(target))).sort((a, b) => a.getLayerOrder() - b.getLayerOrder())
const renderRows = () => visible().map(target => look(target, target.isOriginal ? '' : '#'))

// a pen build stamps its world into the pen layer, under every sprite: the log keeps each stamp's look since the layer
// was last erased, so the picture is the log in stamp order, then the visible sprites back to front, all w/o the marker
// * the compiled blocks call ext_pen._stamp(target) & ext_pen.clear(); the interpreter's stamp calls this._stamp and its
// primitives look the method up on the instance per call, so both paths reach these wrappers
let stamps = [], skipPictureLog = false
const pen = runtime.ext_pen
if (pen) {
  const stampOnce = pen._stamp.bind(pen), eraseAll = pen.clear.bind(pen)
  pen._stamp = target => { if (!skipPictureLog && !ignoredTargets.has(nameOf(target))) stamps.push(look(target)); stampOnce(target) }
  pen.clear = () => { stamps = []; eraseAll() }
}
const pictureRows = () => [...stamps, ...visible().map(target => look(target))]

const encode = value => typeof value === 'number' ? value : String(value)
// each recorded tick's render & picture rows, by tick, until observe releases them (a comparison looks rows up only on a
// tick whose hashes differ, & releases every tick it has passed, so a page holds about one window of rows)
const rowsByTick = new Map(), picturesByTick = new Map()
// each stage list's values as hashed, by name (oldest first), so a differing fingerprint can show what it was taken of;
// null when no live comparison will ask for them
let listCopies = null
function releaseListCopies (upTo) {
  // * the newest copy at or before upTo stays: a list that hasn't changed since is still at those values
  for (const copies of listCopies?.values() ?? []) while (copies.length > 1 && copies[1].t <= upTo) copies.shift()
}

// a probe's sprite-local scalars, traced beside the stage's as 'Sprite.variable'
const spriteNamed = name => runtime.targets.find(target => target.isOriginal && !target.isStage && nameOf(target) === name)
const spriteLocals = names => names.map(qualified => {
  const at = qualified.indexOf('.'), target = spriteNamed(qualified.slice(0, at))
  const variable = target && Object.values(target.variables).find(candidate => candidate.type === '' && (variableNames[candidate.name] ?? candidate.name) === qualified.slice(at + 1))
  if (at < 0 || !variable) throw new Error('Unknown sprite variable ' + qualified)
  return {name: qualified, variable}
})
// a waited sound can resume its Scratch thread on different tape ticks as real playback ends
const soundProbes = new Map(), wrappedBanks = new WeakSet()
let pendingWaits = new WeakMap(), soundEvents = [], soundStep = 0, soundCall = null
for (const opcode of ['sound_play', 'sound_playuntildone']) {
  const primitive = runtime._primitives[opcode]
  runtime._primitives[opcode] = (args, util) => {
    const previous = soundCall
    soundCall = {thread: util.thread, waits: opcode === 'sound_playuntildone'}
    try { return primitive(args, util) } finally { soundCall = previous }
  }
}

// the player's native ended handler and a VM stop both resolve finished(); only the former follows the audio clock
const watchedPlayers = new WeakSet(), playingWait = new WeakMap()
function watchEnding (player, event) {
  if (!watchedPlayers.has(player)) {
    const onEnded = player.onEnded
    player.onEnded = function () {
      const waiting = playingWait.get(this)
      if (waiting) waiting.ended = true
      return onEnded.call(this)
    }
    watchedPlayers.add(player)
  }
  playingWait.set(player, event)
}

function recordSound (probe, owner, name, played, player) {
  const thread = soundCall?.thread
  const parent = thread && pendingWaits.get(thread)
  const audioClock = runtime.audioEngine?.audioContext
  const event = {owner, name, beforeTick: stepper.ran(), audioTime: audioClock?.currentTime, id: soundEvents.length}
  soundEvents.push(event)

  let root, chain
  if (parent?.event.ended && parent.settledStep === soundStep - 1) {
    // requests from this thread on its first step after playback share that completion
    event.after = parent.event.id
    root = parent.root
    chain = parent.chain
    chain.push(name)
    probe.chains.set(root, chain)
  } else {
    if (thread) pendingWaits.delete(thread)
    root = ++probe.count
    chain = []
    probe.last = name
    probe.order = hash(JSON.stringify(name) + '\n', probe.order)
  }
  if (soundCall?.waits && played?.then) {
    event.waited = true
    const wait = {root, chain, event, settledStep: null}
    pendingWaits.set(thread, wait)
    event.ended = false
    watchEnding(player, event)
    played.then(() => {
      if (playingWait.get(player) === event) playingWait.delete(player)
      event.settledBeforeTick = stepper.ran()
      event.settledAudioTime = audioClock?.currentTime
      wait.settledStep = soundStep
    }, () => {
      if (playingWait.get(player) === event) playingWait.delete(player)
      event.rejected = true
    })
  }
}

function watchBank (bank) {
  if (wrappedBanks.has(bank)) return
  wrappedBanks.add(bank)
  const play = bank.playSound.bind(bank)
  bank.playSound = (target, soundId) => {
    const owner = nameOf(target), probe = soundProbes.get(owner)
    const played = play(target, soundId)
    if (probe) {
      const name = target.sprite.sounds.find(sound => sound.soundId === soundId)?.name
      const player = soundCall?.waits ? bank.getSoundPlayer(soundId) : null
      recordSound(probe, owner, name, played, player)
    }
    return played
  }
}
function watchSounds (names) {
  soundProbes.clear()
  soundEvents = []
  pendingWaits = new WeakMap()
  soundStep = 0
  for (const name of names) {
    const bank = spriteNamed(name)?.sprite.soundBank
    if (!bank) throw new Error('No sound bank on sprite ' + name)
    soundProbes.set(name, {count: 0, last: '', order: 0x811c9dc5, chains: new Map()})
    watchBank(bank)
  }
}
function * soundFields (atEnd) {
  for (const [name, probe] of soundProbes) {
    yield [name + '@sound', probe.count + ':' + probe.last]
    yield [name + '@soundOrder', probe.order]
    // compare each observed continuation against its initiating request once the tape ends
    yield [name + '@soundChains', atEnd ? JSON.stringify([...probe.chains].sort(([a], [b]) => a - b)) : '[]']
  }
}

// the extensions the vm loaded (pen, and an allowlisted one only when the project uses it) & whether the security manager
// routes the allowlist to its local copies
const loadedExtensions = () => ({loaded: [...vm.extensionManager._loadedExtensions.keys()], securityManager: EXTENSIONS.every(entry => vm.extensionManager.securityManager.rewriteExtensionURL(entry.url) === entry.route)})

// a canvas snapshot redraws the frame the step left (the step draws only when dirty & the buffer isn't preserved), then
// reads it in the same task into one reused buffer the digest copies at once, so steps never wait on the hashing
// * readPixels right after draw() reads the drawing buffer before compositing; the self-compare at scale 1 & 2 checks it
const renderer = runtime.renderer
const nativeDraw = renderer.draw.bind(renderer), nativePenStamp = renderer.penStamp.bind(renderer)
let pixels = null
// * the render camera beside each sample: hq nearest sampling ties when a stamp's edge lands on a pixel centre, which
// happens at a camera half a pixel off; a display-rate archive draws at its blended camera (hfr_blend_camera_*)
const cameraAxes = ['x', 'y'].map(axis => named('hfr_blend_camera_' + axis) ?? named('camera_' + axis))
const cameraFraction = () => cameraAxes.map(variable => { const value = Number(variable?.value); return Number.isFinite(value) ? value - Math.floor(value) : null })
const hex = digest => [...new Uint8Array(digest).slice(0, 8)].map(byte => byte.toString(16).padStart(2, '0')).join('')
function snapshot (row, dump) {
  renderer.dirty = true
  nativeDraw()
  const gl = renderer.gl, width = gl.drawingBufferWidth, height = gl.drawingBufferHeight
  if (pixels?.length !== width * height * 4) pixels = new Uint8Array(width * height * 4)
  gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, pixels)
  if (gl.isContextLost?.()) throw new Error('Observer WebGL context lost')
  const url = dump ? gl.canvas.toDataURL('image/png') : null
  return {hashed: crypto.subtle.digest('SHA-256', pixels).then(digest => { if (row) row.s = hex(digest) }), url, width, height}
}
const base64 = bytes => {
  let text = ''
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(text)
}

// the scalars, probe extras & list fingerprints as they stand now, which a row's changes are measured from
function currentState (extra) {
  const state = {vars: {}, lists: {}}
  for (const variable of scalars) state.vars[variable.name] = encode(variable.value)
  for (const [name, value] of extra()) state.vars[name] = value
  for (const list of lists) state.lists[list.name] = listHash(list.value)
  return state
}
// folds what changed since the previous row into row.v (scalars & probe extras) & row.l (written lists' fingerprints)
function recordChanges (row, previous, extra) {
  const change = (name, value) => { if (!Object.is(value, previous.vars[name])) { (row.v ??= {})[name] = value; previous.vars[name] = value } }
  for (const variable of scalars) change(variable.name, encode(variable.value))
  for (const [name, value] of extra()) change(name, value)
  for (const list of writtenLists) {
    if (!list.value.length && previous.lists[list.name] === EMPTY_LIST_HASH) continue
    const value = listHash(list.value)
    if (value === previous.lists[list.name]) continue
    row.l ??= {}
    row.l[list.name] = previous.lists[list.name] = value
    listCopies?.get(list.name).push({t: row.t, values: list.value.slice()})
  }
}
// hashes the canvas into row.s (+ the camera as row.c) when the tick is a sample, & keeps the first dump past dumpTick
function sampleCanvas (s, row, t) {
  const sampled = s.every > 0 && t % s.every === 0, dumping = s.every > 0 && s.dumpTick !== null && !s.dump && t >= s.dumpTick
  if (!sampled && !dumping) return
  if (sampled) row.c = cameraFraction()
  const shot = snapshot(sampled ? row : null, dumping)
  if (sampled) {
    s.hashing.push(shot.hashed); s.samples++
    if (s.keep) s.kept.set(t, {width: shot.width, height: shot.height, bytes: pixels.slice()})
  }
  if (shot.url) s.dump = shot.url
}

// the current run (start)
let session = null
/**
 * One run's options, all optional.
 * @typedef {Object} StartOptions
 * @property {string[]} [ignoreTargets] sprites dropped from the rows
 * @property {string[]} [locals] probe-only 'Sprite.variable' scalars
 * @property {string[]} [sounds] sprites whose sound starts become probe-only scalars
 * @property {number} [snapshot] N: hashes the canvas as row.s on every row whose tick divides by N, w/ the render
 *   camera's fractional x & y as row.c
 * @property {number | null} [dumpTick] returns the canvas of the first row at or past that tick as a png data url
 * @property {boolean} [keep] holds each sampled canvas's pixels until released, for the pixel tie test
 * @property {number} [refresh] a display-rate archive's frame rate
 * @property {number | null} [jitter] a display-rate archive's jitter seed
 * @property {{targets?: Object<string, string>, variables?: Object<string, string>}} [rename] old sprite & variable
 *   names -> new ones
 */
/**
 * One run: start resets the game & trace & returns its initial state, advance steps until a row at or past a tick is
 * recorded (or the tape ends) & hands over the new rows, finish returns the rest.
 * @param {import('./tape.mjs').TapeEvents} tape its names already the archive's own (tools/replay/tape.mjs normalizeTape)
 * @param {StartOptions} [options]
 */
function start (tape, {ignoreTargets = [], locals = [], sounds = [], snapshot: every = 0, dumpTick = null, keep = false, refresh = VIEW.tickRate, jitter: jitterSeed = null, rename = {}, ignoreRender = false, ignorePicture = false} = {}, runtimeMeta = {}) {
  if (fixedListCorrupted) throw new Error('Observer page fixed lists already failed verification; discard page')
  activeRuntimeMeta = runtimeMeta && typeof runtimeMeta === 'object' ? {...runtimeMeta} : {}
  if (hasRunOnce) restoreInitialState()
  hasRunOnce = true
  runCount++
  rowsByTick.clear()
  picturesByTick.clear()
  stamps = []
  skipPictureLog = Boolean(ignorePicture)
  // a run that neither reads pixels nor compares render/picture rows draws nothing. stamps go too, since w/o the
  // redraws they pile up in the gpu process: 5 GB in the campaign at 144 Hz
  const simulationOnly = Boolean(ignoreRender && ignorePicture && !every && dumpTick === null)
  renderer.draw = simulationOnly ? () => {} : nativeDraw
  renderer.penStamp = simulationOnly ? () => {} : nativePenStamp
  const glSync = simulationOnly && activeRuntimeMeta.glBackend === 'swiftshader' &&
    (activeRuntimeMeta.glSync === 'flush' || activeRuntimeMeta.glSync === 'finish') ? activeRuntimeMeta.glSync : 'off'
  targetNames = rename.targets ?? {}
  variableNames = rename.variables ?? {}
  ignoredTargets = new Set(ignoreTargets)
  const traced = spriteLocals(locals)
  watchSounds(sounds)
  // every sprite's clone count, hidden clones included, as 'clones:Sprite'
  const sprites = runtime.targets.filter(target => target.isOriginal && !target.isStage && !ignoredTargets.has(nameOf(target)))
  const extra = () => [...traced.map(({name, variable}) => [name, encode(variable.value)]), ...soundFields(stepper.ran() >= tape.ticks), ...sprites.map(target => ['clones:' + nameOf(target), target.sprite.clones.length - 1])]
  skProbe?.dispose()
  skProbe = null
  const scoped = runtimeMeta?.sk
  if (scoped) {
    const route = skRoute(scoped.id, tape, scoped.archiveZone)
    skProbe = attachSkProbe(vm, route, refresh, () => stepper.ran() + 1, false, {
      archiveSha256: runtimeMeta.archiveSha256, tapeSha256: scoped.tapeSha256, inputSha256: scoped.inputSha256,
      events: tape.events, tapeTicks: tape.ticks,
    })
  }
  stepper.start(tick => tape.events[tick], tape.ticks, {refresh, jitter: jitterSeed, physical: scoped?.physical})
  const previous = currentState(extra)
  const initial = {vars: {...previous.vars}, lists: {...previous.lists}}
  // an unwritten list never changes, so its own array stands for its copy
  listCopies = runtimeMeta?.keepLists ? new Map(lists.map(list => [list.name, [{t: 0, values: writtenListSet.has(list) ? list.value.slice() : list.value}]])) : null
  session = {
    tape, every, dumpTick, keep, refresh, jitterSeed, simulationOnly, glSync, initial, previous, ticks: [], samples: 0, hashing: [], kept: new Map(), dump: null,
    recorded: 0, began: null,
    // the row of tick t: what changed since the last row, optional render/picture fingerprints, & a sampled canvas
    record (t) {
      const row = {t}
      recordChanges(row, previous, extra)
      if (!ignoreRender) {
        const rows = renderRows()
        rowsByTick.set(t, rows)
        row.r = hash(rows.join('\n')).toString(16)
      }
      if (!ignorePicture) {
        const picture = pictureRows()
        picturesByTick.set(t, picture)
        row.p = hash(picture.join('\n')).toString(16)
      }
      sampleCanvas(this, row, t)
      this.ticks.push(row)
      this.recorded = t
    },
  }
  return initial
}

async function advance (until) {
  const s = session, limit = Math.min(until, s.tape.ticks)
  if (s.began === null) s.began = performance.now()
  let idle = 0
  while (s.recorded < limit) {
    soundStep++
    const t = stepper.step()
    if (t !== null) { s.record(t); idle = 0 } else if (++idle > MAX_IDLE_FRAMES) throw new Error('The display-rate clock ran no tick in ' + MAX_IDLE_FRAMES + ' frames')
    await nextTask()
  }
  // * every sampled row's canvas hash lands before its row leaves the page, so a row is handed over complete
  await Promise.all(s.hashing)
  s.hashing = []
  const gl = renderer?.gl
  if (gl?.isContextLost?.()) throw new Error('Observer WebGL context lost')
  if (gl && s.glSync !== 'off') {
    if (s.glSync === 'flush') gl.flush()
    else if (s.glSync === 'finish') gl.finish()
    if (gl.isContextLost?.()) throw new Error('Observer WebGL context lost')
  }
  return {tick: s.recorded, done: s.recorded >= s.tape.ticks, rows: s.ticks.splice(0).map(row => formatTraceRow(row))}
}

function finish () {
  const s = session
  const elapsedMs = s.began === null ? 0 : Math.round(performance.now() - s.began)
  renderer.draw = nativeDraw
  renderer.penStamp = nativePenStamp
  listCopies = null
  if (renderer?.gl?.isContextLost?.()) throw new Error('Observer WebGL context lost')
  // * fail-closed check: verify every fixed stage list by id against load baseline
  assertFixedLists('finish')
  const timing = clock === 'tick' ? {refresh: s.refresh, jitter: s.jitterSeed, frames: stepper.frames()} : {ticksPerStep}
  const result = {...(soundProbes.size ? {soundEvents} : {}), initial: s.initial, ticks: s.ticks.splice(0).map(row => formatTraceRow(row)), clock, ...timing, pen: Boolean(pen), extensions: loadedExtensions(), elapsedMs}
  if (s.every) result.snapshot = {every: s.every, samples: s.samples, canvas: [renderer.gl.drawingBufferWidth, renderer.gl.drawingBufferHeight], hq: renderer.useHighQualityRender, dump: s.dump}
  return result
}

function resetStorage (seed) {
  localStorage.clear()
  if (runtime.ext_localstorage) {
    runtime.ext_localstorage.removeAll()
    if (seed) {
      for (const [key, value] of Object.entries(seed)) runtime.ext_localstorage.set({KEY: key, VALUE: value})
    }
  }
  if (seed) localStorage.setItem(STORAGE_KEY, JSON.stringify({time: 0, data: seed}))
  else localStorage.removeItem(STORAGE_KEY)
}

Object.defineProperty(window, 'msis3Observer', {value: Object.freeze({
  ready: true,
  clock,
  start,
  advance,
  // a 50 hz frame can finish one tick past the tape. return that same no-input step separately on the 60 hz reference
  terminalReference (tick) {
    const s = session
    if (clock !== 'real' || ticksPerStep !== 1 || s.recorded !== s.tape.ticks || tick !== s.recorded + 1 ||
        s.every || soundProbes.size || s.ticks.length) throw new Error('Invalid terminal reference request')
    assertFixedLists('natural-end')
    soundStep++
    const t = stepper.step()
    if (t !== tick) throw new Error('Reference clock ended at ' + t + ' instead of ' + tick)
    s.record(t)
    if (renderer.gl?.isContextLost?.()) throw new Error('Observer WebGL context lost')
    assertFixedLists('terminal-reference')
    return formatTraceRow(s.ticks.pop())
  },
  finish,
  skEvidence () {
    if (!skProbe) throw new Error('No scoped replay in progress')
    const {frames, samples, ticks, ...header} = skProbe.finish()
    skProbe = null
    session.skRows = {frames, samples, ticks}
    return {header, counts: {frames: frames.length, samples: samples.length, ticks: ticks.length}}
  },
  skRows (key, offset, count) {
    const rows = session.skRows[key]
    const block = JSON.stringify(rows.slice(offset, offset + count))
    if (offset + count >= rows.length) delete session.skRows[key]
    return block.slice(1, -1)
  },
  resetStorage,
  checkFixedLists,
  run: async (tape, options, runtimeMeta) => { start(tape, options, runtimeMeta); const {rows} = await advance(Infinity); return {...finish(), ticks: rows} },
  // a kept sample's pixels (rgba, bottom row first) as base64, or null once released
  pixels: tick => { const kept = session?.kept.get(tick); return kept ? {width: kept.width, height: kept.height, data: base64(kept.bytes)} : null },
  // drops the kept canvases, the render & picture rows & the outdated list copies of every tick up to upTo
  release: upTo => { releaseListCopies(upTo); for (const held of [session?.kept ?? new Map(), rowsByTick, picturesByTick]) for (const tick of held.keys()) if (tick <= upTo) held.delete(tick) },
  renderRows: tick => rowsByTick.get(tick) ?? null,
  pictureRows: tick => picturesByTick.get(tick) ?? null,
  listValues: (name, tick) => listCopies?.get(name)?.findLast(copy => copy.t <= tick)?.values ?? null,
  read: () => Object.fromEntries(scalars.map(variable => [variable.name, encode(variable.value)])),
  // the saved values in the local storage extension's msis3 namespace (w/o its write time), or null when there are none
  storage: () => { const saved = localStorage.getItem(STORAGE_KEY); return saved === null ? null : JSON.parse(saved).data ?? null },
}), writable: false, configurable: false})
document.getElementById('status').textContent = 'observer ready'
