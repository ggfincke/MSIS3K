// tools/play/dev-browser.mjs
// step a zone's 60 fps archive under observe's clock at a chosen pace & record the session as an observe tape

// the page runs the stepper observe's page runs (tools/replay/stepper-browser.mjs), so its tick t is observe's tick t: the live
// keys & pad are tape events, each edge quantized to the next odd tick (tools/README.md "Tape format") & applied there,
// and the saved tape replays the session exactly; pacing is the page's own, off requestAnimationFrame

import {VIEW} from '../core/engine.mjs'
import {STORAGE_KEY} from '../core/turbowarp-extensions.mjs'
import {normalizeTape} from '../replay/tape.mjs'
import {loadArchive, scanArchive, createStepper, nextTask, nativeGamepads, PAD_BUTTONS, PAD_AXES} from '../replay/stepper-browser.mjs'

const $ = id => document.getElementById(id)
const status = $('status')
const fail = message => { status.textContent = message; throw new Error(message) }
const params = new URL(location.href).searchParams
const zone = document.body.dataset.zone

// the server lists every archive it holds; ?archive=ID picks one and the first is the default
const archivesRes = await fetch('/archives.json')
if (!archivesRes.ok) fail('Archive list failed to load: ' + archivesRes.status)
const archives = await archivesRes.json()
const selected = archives.find(archive => archive.id === params.get('archive')) ?? archives[0]
const picker = $('archive')
for (const archive of archives) picker.append(new Option(archive.label, archive.id, false, archive === selected))
picker.addEventListener('change', () => { params.set('archive', picker.value); location.search = params })

// the ?tape=PATH (from the checkout root) &at=N params: the session replays that tape's events up to tick N at full
// speed, then hands over; at defaults to the tape's last tick
let source = null, at = null
if (params.has('tape')) {
  const response = await fetch('/dev/tape?path=' + encodeURIComponent(params.get('tape')))
  if (!response.ok) fail('Tape ' + params.get('tape') + ': ' + await response.text())
  source = await response.json()
  normalizeTape(source)
  at = params.has('at') ? Number(params.get('at')) : source.ticks
  if (!Number.isInteger(at) || at < 1 || at > source.ticks) fail('at must be a tick from 1 to the tape\'s ' + source.ticks)
}

const app = $('app')
const {scaffold, vm, settings} = await loadArchive('/archives/' + selected.id + '.sb3', app)
// * a display-rate archive's clock reads the project timer & a 30 fps archive runs two ticks a step, so neither steps
// one tape tick per paced tick; observe still replays a recorded tape on both (its gate lanes)
if (settings.framerate !== VIEW.tickRate) fail('Record mode needs a 60 fps TurboWarp archive; this one runs at ' + (settings.framerate ? settings.framerate + ' fps' : 'the display rate') + '. Replay its tapes with tools/replay/observe.mjs')
scanArchive(vm)
const stepper = createStepper(vm, settings)

// the stage fills the screen box at the archive's aspect; the size never reaches the simulation
const screen = $('screen')
const fit = () => {
  const scale = Math.max(0.25, Math.min(screen.clientWidth / settings.width, screen.clientHeight / settings.height))
  app.style.width = Math.floor(settings.width * scale) + 'px'
  app.style.height = Math.floor(settings.height * scale) + 'px'
  scaffold.relayout()
}
const resize = new ResizeObserver(fit)
resize.observe(screen)

// the draws a batch of ticks would make are skipped, & the batch draws its last frame once
const renderer = vm.runtime.renderer, drawNow = renderer.draw.bind(renderer)
let skipDraw = false
renderer.draw = () => { if (!skipDraw) drawNow() }

const TICK_MS = 1000 / VIEW.tickRate
// a frame spends up to this long on ticks, so max & fast rates keep the page responsive
const BUDGET_MS = 12
// a tape event's tick for an edge seen now: the next tick to run, or the one after it when that one is even
const firstOdd = tick => tick % 2 ? tick : tick + 1
const nextEdge = () => firstOdd(stepper.ran() + 1)
// an open hold's release, while it is open
const OPEN = Number.MAX_SAFE_INTEGER

// the recording: the tape inputs in the order they began (a hold is added on its press & gets its to on release), the
// saved values at the flag, bookmarks, the expect samples & the last odd tick's sample
const rec = {inputs: [], held: new Map(), storage: null, bookmarks: [], expect: {}, last: null, events: {}, dirty: true}
// * tick t applies the events normalizeTape gives the inputs as they stand, so a live tick applies what the saved tape's
// tick applies, in the same order
function eventsAt (tick) {
  if (rec.dirty) {
    rec.events = normalizeTape({schemaVersion: 1, ticks: OPEN, inputs: rec.inputs.map(input => input.key !== undefined && input.to === undefined ? {...input, to: OPEN} : input)}).events
    rec.dirty = false
  }
  return rec.events[tick]
}
const add = input => { rec.inputs.push(input); rec.dirty = true }

// a browser key as a tape names it (tools/replay/tape.mjs KEYS, read backwards); any other key keeps its browser name
const TAPE_KEYS = {ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down', ' ': 'space', Enter: 'enter'}
// a hold pairs by physical key, so a release posts the key its press posted even when shift changed its name
function press (code, key) {
  if (rec.held.has(code)) return
  const hold = {key: TAPE_KEYS[key] ?? key, from: nextEdge()}
  rec.held.set(code, hold)
  add(hold)
}
function release (code) {
  const hold = rec.held.get(code)
  if (!hold) return
  rec.held.delete(code)
  hold.to = Math.max(nextEdge(), hold.from + 2)
  rec.dirty = true
}
const releaseAll = () => { for (const code of [...rec.held.keys()]) release(code) }

// a real pad's buttons & axes as the stub pad last got them; a poll before each live tick turns each change into a pad
// event, merged into one already waiting for the same tick; axes round to 0.01 & read 0 under 0.05, so drift at rest
// records nothing
let padSeen = stepper.padState()
const round = value => Math.round(value * 100) / 100
// the buttons that differ from the stub pad's as a pad event names them (1-based; a full press or release is a boolean)
function padButtonChanges (real) {
  const changes = {}
  for (let i = 0; i < PAD_BUTTONS; i++) {
    const button = real?.buttons[i], value = button ? (button.pressed && !(button.value > 0) ? 1 : round(button.value)) : 0
    if (value !== padSeen.buttons[i]) { changes[i + 1] = value === 1 ? true : value === 0 ? false : value; padSeen.buttons[i] = value }
  }
  return changes
}
// the axes that differ from the stub pad's, rounded & w/ the dead zone applied
function padAxisChanges (real) {
  const changes = {}
  for (let i = 0; i < PAD_AXES; i++) {
    const raw = real?.axes[i] ?? 0, value = Math.abs(raw) < 0.05 ? 0 : round(raw)
    if (value !== padSeen.axes[i]) { changes[i + 1] = value; padSeen.axes[i] = value }
  }
  return changes
}
function pollPad () {
  const real = [...nativeGamepads()].find(candidate => candidate?.connected)
  const buttons = padButtonChanges(real), axes = padAxisChanges(real)
  if (!Object.keys(buttons).length && !Object.keys(axes).length) return
  const tick = nextEdge(), last = rec.inputs.at(-1)
  if (last?.pad && last.tick === tick) { Object.assign(last.pad.buttons, buttons); Object.assign(last.pad.axes, axes); rec.dirty = true }
  else add({tick, pad: {buttons, axes}})
}

// the typed values each expect sample holds (the trace compares "0" & 0 as different), every 300 ticks on the odd tick
// after (301, 601, ...) & at the last odd tick at save
const SAMPLED = ['player_x', 'player_y', 'rings', 'mode', 's3k_act', 'stage_ticks', 'lives'].map(name => [name, stepper.named(name)]).filter(([, variable]) => variable)
const encode = value => typeof value === 'number' ? value : String(value)
function sample (t) {
  if (t % 2 === 0) return
  rec.last = {t, values: Object.fromEntries(SAMPLED.map(([name, variable]) => [name, encode(variable.value)]))}
  if (t > 1 && t % 300 === 1) rec.expect[t] = rec.last.values
}

// the session as a tape: open holds release at the next odd tick past the last run tick, & the tape runs to its last event
function tape () {
  const ran = stepper.ran()
  if (ran < 1) throw new Error('Nothing recorded yet')
  const close = firstOdd(ran + 1)
  const inputs = rec.inputs.map(input => input.key !== undefined ? {key: input.key, from: input.from, to: input.to ?? Math.max(close, input.from + 2)} : structuredClone(input))
  const ticks = Math.max(ran, ...inputs.map(input => input.key !== undefined ? input.to : input.tick))
  const expect = {...rec.expect, ...(rec.last ? {[rec.last.t]: rec.last.values} : {})}
  const description = ['recorded on the dev play page (tools/play/dev-browser.mjs) from the ' + selected.id + ' archive, ' + ran + ' ticks' + (source ? ', ticks 1-' + at + ' replayed from ' + params.get('tape') : ''),
    ...rec.bookmarks.map(mark => 'bookmark at tick ' + mark.tick + ': ' + mark.note)].join('; ')
  const out = {schemaVersion: 1, ticks, inputs, ...(rec.storage ? {localStorage: rec.storage} : {}), expect, description}
  normalizeTape(out)
  return out
}

// a source tape's inputs up to tick n: holds that run past n release at the next odd tick after it, as the player's
// hands start empty
function truncated (inputs, n) {
  const handOver = firstOdd(n + 1)
  return inputs.flatMap(input => input.set || input.pad ? (input.tick <= n ? [structuredClone(input)] : []) : input.from > n ? [] : [{key: input.key, from: input.from, to: input.to <= n ? input.to : handOver}])
}

// pacing: running at a rate (Infinity is max), or paused w/ steps owed; target is the tick a ?tape run hands over at;
// until is a run-until test
const RATES = [0.05, 0.2, 0.5, 1, 3, 10, Infinity]
const pace = {live: false, running: false, rate: 1, owed: 0, steps: 0, target: null, until: null, last: null}

// a run-until condition is a javascript expression over the stage scalars by name (mode != 'play', hurt_active == 1)
function compileUntil (text) {
  const scope = new Proxy({}, {has: (_, name) => typeof name === 'string' && stepper.named(name) !== undefined, get: (_, name) => typeof name === 'string' ? stepper.named(name)?.value : undefined})
  const test = new Function('scope', 'with (scope) { return (' + text + '\n) }')
  return {text, test: () => test(scope)}
}

// a frame is the next animation frame, or 50 ms when the page gets none (an embedded view that is not painted); the owed
// ticks catch up to 100 ms of play a frame, so pacing holds either way
const FALLBACK_MS = 50, CATCH_UP_MS = 100
let disposed = false, cancelWait = null
const frame = () => new Promise(resolve => {
  const done = now => { cancelWait = null; resolve(now) }
  const timer = setTimeout(() => { cancelAnimationFrame(request); done(performance.now()) }, FALLBACK_MS)
  const request = requestAnimationFrame(now => { clearTimeout(timer); done(now) })
  cancelWait = () => { clearTimeout(timer); cancelAnimationFrame(request); done(performance.now()) }
})
async function tick () {
  if (pace.target === null) pollPad()
  sample(stepper.step())
  await nextTask()
}
function handOver () {
  padSeen = stepper.padState()
  pace.target = null
  pace.running = true
  setRate(1)
  status.textContent = 'Handed over at tick ' + stepper.ran() + '; recording'
}
// a fast run (to a hand-over tick, until a test holds, or at max) waits a timer turn between batches, not a frame
const isFast = () => pace.target !== null || pace.until !== null || (pace.running && pace.rate === Infinity)
const soon = () => new Promise(resolve => {
  const done = now => { cancelWait = null; resolve(now) }
  const timer = setTimeout(() => done(performance.now()), 0)
  cancelWait = () => { clearTimeout(timer); done(performance.now()) }
})
// the ticks owed after this frame: the leftover plus the time since the last, capped at a catch-up, & none off the clock
function owedTicks (now, fast) {
  if (!pace.running || fast) return 0
  return Math.min(pace.owed + Math.max(0, now - (pace.last ?? now)) / TICK_MS * pace.rate, Math.max(1, CATCH_UP_MS / TICK_MS * pace.rate))
}
// whether the batch runs its next tick, spending what pacing owes; reaching a hand-over tick ends the batch
function claimTick (fast) {
  if (pace.target !== null) { if (stepper.ran() >= pace.target) { handOver(); return false } return true }
  if (fast) return true
  if (pace.running) { if (pace.owed < 1) return false; pace.owed--; return true }
  if (pace.steps > 0) { pace.steps--; return true }
  return false
}
// one frame's ticks, w/ draws skipped until the caller draws the last; a thrown tick pauses & shows its message
async function runBatch (now, fast) {
  let ran = 0
  skipDraw = true
  try {
    while (performance.now() - now < BUDGET_MS) {
      if (!claimTick(fast)) break
      await tick()
      ran++
      if (pace.until && pace.until.test()) { status.textContent = 'Paused at tick ' + stepper.ran() + ': ' + pace.until.text; pace.until = null; pause() }
      if (!pace.running && !pace.steps && pace.target === null && pace.until === null) break
    }
  } catch (error) {
    pace.until = null
    pause()
    status.textContent = error.message
  } finally { skipDraw = false }
  return ran
}
async function pump () {
  while (!disposed) {
    const now = await (isFast() ? soon() : frame())
    if (disposed) break
    const fast = isFast()
    pace.owed = owedTicks(now, fast)
    pace.last = now
    if (await runBatch(now, fast)) drawNow()
    readout()
  }
}

const tickView = $('tick'), rateView = $('rate'), pauseButton = $('pause')
const readout = () => {
  tickView.textContent = 'tick ' + stepper.ran()
  pauseButton.textContent = pace.running ? 'Pause' : 'Resume'
}
for (const rate of RATES) rateView.append(new Option(rate === Infinity ? 'max' : rate + 'x', String(rate), false, rate === 1))
function setRate (rate) { pace.rate = rate; rateView.value = String(rate) }
rateView.addEventListener('change', () => { setRate(Number(rateView.value)); rateView.blur() })
function pause () { pace.running = false; pace.steps = 0 }
function resume () { if (pace.live && pace.target === null) { pace.until = null; pace.running = true } }
function stepBy (n) { if (!pace.live || pace.target !== null) return; pace.running = false; pace.until = null; pace.steps += n }
function runUntil (text) {
  if (!pace.live || pace.target !== null) return
  pace.until = compileUntil(text)
  pace.running = false
  status.textContent = 'Running until ' + text
}

// a bookmark keeps the tick it was asked at; the note field takes its text & Enter files it, Escape drops it
let pending = null
const note = $('note')
function askBookmark () {
  if (!pace.live) return
  pending = {tick: stepper.ran(), resume: pace.running}
  pause()
  note.placeholder = 'note for tick ' + pending.tick + ', Enter keeps it'
  note.focus()
}
function bookmark (text, tick = stepper.ran()) {
  rec.bookmarks.push({tick, note: text.trim() || 'bookmark'})
  status.textContent = 'Bookmark at tick ' + tick
}
note.addEventListener('keydown', event => {
  if (event.key !== 'Enter' && event.key !== 'Escape') return
  if (pending && event.key === 'Enter') bookmark(note.value, pending.tick)
  if (pending?.resume) resume()
  pending = null
  note.value = ''
  note.placeholder = 'bookmark note'
  note.blur()
})

// saves go through the play server to a path under the checkout, never over an existing file
const savePath = $('path')
const stamp = new Date().toISOString().replace(/\.\d+Z$/, '').replace(/[-:]/g, '').replace('T', '-')
savePath.value = 'output/recordings/' + zone + '-' + stamp + '.json'
async function save (path = savePath.value) {
  const response = await fetch('/dev/save', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({path, tape: tape()})})
  const text = await response.text()
  if (!response.ok) throw new Error(text)
  status.textContent = 'Saved ' + text
  return text
}

// the session: the flag goes up on Start (which also unlocks the page's audio), w/ the saved values the origin holds
// then; a ?tape session starts w/ the source's inputs up to its hand-over tick
function begin () {
  if (source) {
    // * the run starts w/ the tape's saved values, as observe seeds them, & replaces whatever this origin held
    if (source.localStorage) localStorage.setItem(STORAGE_KEY, JSON.stringify({time: 0, data: source.localStorage}))
    else localStorage.removeItem(STORAGE_KEY)
  }
  const saved = localStorage.getItem(STORAGE_KEY)
  rec.storage = saved === null ? null : JSON.parse(saved).data ?? null
  if (source) { rec.inputs = truncated(source.inputs, at); rec.dirty = true }
  stepper.start(eventsAt, OPEN)
  pace.live = true
  if (source) { pace.target = at; status.textContent = 'Replaying ' + params.get('tape') + ' to tick ' + at } else { pace.running = true; status.textContent = 'Recording' }
  pump()
}
const start = $('start')
start.disabled = false
// * resume is not awaited: w/o a real gesture it never settles, & the session must not wait on audio
start.addEventListener('click', () => {
  start.disabled = true
  start.blur()
  scaffold.audioEngine?.audioContext?.resume()
  begin()
})
$('restart').addEventListener('click', () => location.reload())
pauseButton.addEventListener('click', () => { if (pace.running) pause(); else resume(); pauseButton.blur() })
$('step1').addEventListener('click', event => { stepBy(1); event.currentTarget.blur() })
$('step10').addEventListener('click', event => { stepBy(10); event.currentTarget.blur() })
$('untilForm').addEventListener('submit', event => { event.preventDefault(); try { runUntil($('until').value) } catch (error) { status.textContent = error.message }; $('until').blur() })
$('mark').addEventListener('click', () => askBookmark())
$('save').addEventListener('click', () => save().catch(error => { status.textContent = error.message }))

// keys: the dev hotkeys drive the page; every other key, w/o ctrl, alt or meta, is the game's, captured before
// scaffolding's own listeners see it & recorded; keys typed into the page's fields stay there
const typing = target => target instanceof HTMLInputElement || target instanceof HTMLSelectElement || target instanceof HTMLTextAreaElement
const HOTKEYS = {Backquote: () => { if (pace.running) pause(); else resume() }, F8: event => stepBy(event.shiftKey ? 10 : 1), F2: () => askBookmark()}
const onKeyDown = event => {
  if (typing(event.target) || event.ctrlKey || event.altKey || event.metaKey) return
  event.preventDefault()
  event.stopImmediatePropagation()
  if (HOTKEYS[event.code]) { if (!event.repeat) HOTKEYS[event.code](event); return }
  if (!event.repeat && pace.live && pace.target === null) press(event.code, event.key)
}
const onKeyUp = event => {
  if (typing(event.target) || HOTKEYS[event.code]) return
  event.preventDefault()
  event.stopImmediatePropagation()
  release(event.code)
}
const onVisibility = () => { if (document.hidden) { releaseAll(); pause() } }
window.addEventListener('keydown', onKeyDown, true)
window.addEventListener('keyup', onKeyUp, true)
window.addEventListener('blur', releaseAll)
document.addEventListener('visibilitychange', onVisibility)
window.addEventListener('pagehide', event => {
  if (event.persisted || disposed) return
  disposed = true
  pause()
  pace.live = false
  pace.target = null
  pace.until = null
  cancelWait?.()
  releaseAll()
  resize.disconnect()
  window.removeEventListener('keydown', onKeyDown, true)
  window.removeEventListener('keyup', onKeyUp, true)
  window.removeEventListener('blur', releaseAll)
  document.removeEventListener('visibilitychange', onVisibility)
  vm.stopAll()
  void scaffold.audioEngine?.audioContext?.close?.()
})

// automation & probes: the recorder & the pacing controls, read-only state otherwise
Object.defineProperty(window, 'msis3Dev', {value: Object.freeze({
  ready: true,
  archive: () => structuredClone(selected),
  state: () => ({tick: stepper.ran(), live: pace.live, running: pace.running, rate: pace.rate, target: pace.target, until: pace.until?.text ?? null, inputs: rec.inputs.length, held: rec.held.size, bookmarks: rec.bookmarks.length}),
  read: names => Object.fromEntries(names.map(name => [name, encode(stepper.named(name)?.value ?? null)])),
  pause, resume, step: stepBy, rate: setRate, runUntil,
  bookmark: text => bookmark(text),
  tape,
  save,
  // the frame on screen as a png data url, drawn now, so a paused page gives one too
  snapshot: () => new Promise(resolve => { renderer.requestSnapshot(resolve); renderer.dirty = true; drawNow() }),
}), writable: false, configurable: false})
readout()
status.textContent = source ? 'Ready: Start replays ' + params.get('tape') + ' to tick ' + at + ', then hands over' : 'Ready: Start records from the green flag'
