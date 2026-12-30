// tools/replay/stepper-browser.mjs
// the deterministic session core observe's page & the dev play page share: the stub pad, the archive load, the determinism scan & the tape-tick stepper

// a tape tick is one step of the 60 fps archive (a 60 hz tick, or a step spent starting up or waiting inside a tick);
// the stepper names the tape tick each step ends on, per clock: tools/NOTES.md#tape-ticks
// * the gamepad extension polls the stub pad once per step, so at a display rate a mid-frame pad event lands next frame

import * as ScaffoldingNS from '@turbowarp/scaffolding'
import {VIEW} from '../core/engine.mjs'
import {EXTENSIONS, securityManager} from '../core/turbowarp-extensions.mjs'
import {archiveSettings, onePassTimer} from '../core/archive-settings.mjs'
import {PAD_BUTTONS, PAD_AXES} from './tape.mjs'

// mulberry32, a seeded generator for the refresh jitter & the page's Math.random
export const seeded = seed => () => {
  seed = (seed + 0x6d2b79f5) | 0
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296
}
const RANDOM_SEED = 1
// a jittered frame lasts the refresh interval give or take up to this share of it
const JITTER = 0.2

// the gamepad extension reads navigator.getGamepads before every step; the stub's one standard-mapping pad is absent
// until a tape's first pad event, then holds the buttons & axes the pad events set
// the browser's own getGamepads stays reachable for the dev page's recorder, which turns a real pad's polls into pad events
export {PAD_BUTTONS, PAD_AXES}
export const nativeGamepads = typeof navigator.getGamepads === 'function' ? navigator.getGamepads.bind(navigator) : () => []
const pad = {}
const resetPad = () => Object.assign(pad, {connected: false, buttons: Array(PAD_BUTTONS).fill(0), axes: Array(PAD_AXES).fill(0), timestamp: 0})
resetPad()
const padView = () => ({id: 'observe tape pad', index: 0, connected: true, mapping: 'standard', timestamp: pad.timestamp, axes: [...pad.axes], buttons: pad.buttons.map(value => ({pressed: value > 0, touched: value > 0, value}))})
Object.defineProperty(navigator, 'getGamepads', {configurable: true, value: () => [pad.connected ? padView() : null, null, null, null]})

// loads the archive at url into a scaffolding vm on app, laid out at the archive's own size, w/ the compiler on & turbo
// off; the archive's own turbowarp settings comment names its viewport & framerate (480, 640 or 840 wide, 60 or 30 fps
// or the display rate), & an archive w/o exactly one is refused (tools/core/archive-settings.mjs), as no built archive lacks it
export async function loadArchive (url, app) {
  const Scaffolding = ScaffoldingNS.Scaffolding ?? ScaffoldingNS.default
  const scaffold = new Scaffolding()
  scaffold.shouldConnectPeripherals = false
  scaffold.editableLists = false
  scaffold.setup()
  // a project may load only the allowlisted turbowarp extensions, unsandboxed from the server's vendored copies
  scaffold.setExtensionSecurityManager(securityManager(EXTENSIONS))
  scaffold.appendTo(app)
  const vm = scaffold.vm
  vm.runtime.compilerOptions.enabled = true
  vm.setTurboMode(false)
  await vm.setLocale('en-US')
  const response = await fetch(url)
  if (!response.ok) throw new Error('Game archive failed to load: '+response.status)
  await scaffold.loadProject(await response.arrayBuffer())
  const settings = archiveSettings(vm.runtime.getTargetForStage())
  if (vm.runtime.stageWidth !== settings.width || vm.runtime.stageHeight !== settings.height) throw new Error('Game archive did not establish the expected viewport')
  // the page lays the stage out at its own size, so a 21:9 archive's canvas is 840x360 at scale 1
  app.style.width = settings.width + 'px'
  app.style.height = settings.height + 'px'
  scaffold.relayout()
  return {scaffold, vm, settings}
}

// * a run is reproducible only when no script reads randomness, the wall clock, the mouse or a timed wait; only the
//   display-rate clock's own procedure may read the project timer, which the stepper drives
const NONDETERMINISTIC = new Set(['operator_random', 'sensing_current', 'sensing_mousex', 'sensing_mousey', 'sensing_mousedown', 'control_wait', 'sensing_timer'])
const TIMER_PROCEDURES = new Set(['hfr clock'])
// the list fields (name & id, as a block finds a stage list by either) every list-writing block names, so a stage list
// no block names keeps its loaded items for good
const LIST_WRITES = new Set(['data_addtolist', 'data_deleteoflist', 'data_deletealloflist', 'data_insertatlist', 'data_replaceitemoflist'])

// the refusal a nondeterministic block earns, naming its sprite & the custom block it sits in, or null for the display-rate
// clock's own timer read
function nondeterministicUse (target, blocks, block) {
  let top = block
  while (top.parent && blocks[top.parent]) top = blocks[top.parent]
  const proto = top.opcode === 'procedures_definition' ? blocks[top.inputs?.custom_block?.block] : null
  const procedure = proto?.mutation?.proccode ?? null
  if (block.opcode === 'sensing_timer' && TIMER_PROCEDURES.has(procedure)) return null
  return block.opcode + ' in ' + target.getName() + (procedure ? ' (' + procedure + ')' : '')
}

// refuses an archive a tape cannot replay & returns the list fields its blocks write, walking runtime blocks in memory
// without serializing and reparsing the full project.json
export function scanArchive (vm) {
  const listFields = new Set()
  const refusals = new Set()
  for (const target of vm.runtime.targets) {
    if (!target.isOriginal) continue
    const blocks = target.blocks._blocks
    for (const block of Object.values(blocks)) {
      if (!block || typeof block !== 'object') continue
      if (LIST_WRITES.has(block.opcode)) {
        const listField = block.fields?.LIST
        if (listField?.value !== undefined) listFields.add(listField.value)
        if (listField?.id !== undefined && listField.id !== null) listFields.add(listField.id)
      }
      const refusal = NONDETERMINISTIC.has(block.opcode) ? nondeterministicUse(target, blocks, block) : null
      if (refusal) refusals.add(refusal)
    }
  }
  if (refusals.size) throw new Error('Archive is not deterministic, refusing to observe it: ' + [...refusals].join(', '))
  return listFields
}

// promise-waiting blocks (volume changes, sounds) settle between frames, so each step ends at a task boundary
const channel = new MessageChannel()
export const nextTask = () => new Promise(resolve => { channel.port1.onmessage = () => resolve(); channel.port2.postMessage(0) })

// the stepper of one loaded archive: start resets the game (seeded Math.random, the stub pad, the clock) & greens the
// flag, step runs one runtime step & returns the tape tick it ends on, or null for a display-rate frame that ran none
export function createStepper (vm, settings) {
  // the frame loop never starts; each step is exactly one sequencer pass (tools/core/archive-settings.mjs onePassTimer), so
  // runs never depend on wall-clock time
  const runtime = vm.runtime
  runtime.currentStepTime = 1000 / VIEW.tickRate
  runtime.sequencer.timer = onePassTimer(runtime)

  // * a display-rate archive's clock reads the project timer, which would follow wall time here; the stub advances it a
  //   frame of the refresh rate (optionally jittered) per reading step, so a stalled step adds no time, as no 60 fps tick
  const clock = settings.framerate === 0 ? 'tick' : 'real'
  const ticksPerStep = clock === 'real' ? VIEW.tickRate / settings.framerate : null
  if (clock === 'real' && !Number.isInteger(ticksPerStep)) throw new Error('Game archive framerate ' + settings.framerate + ' does not divide the 60 hz tick')
  // w/o jitter the time is whole frames over the rate, so 60 hz reads exactly what a 60 hz display's frame count gives
  let steps = 0, frames = 0, readAt = 0, seconds = 0, resetAt = 0, rate = VIEW.tickRate, jitter = null
  const now = () => jitter ? seconds : frames / rate
  if (clock === 'tick') {
    runtime.ioDevices.clock.projectTimer = () => {
      if (readAt !== steps) { readAt = steps; frames++; if (jitter) seconds += (1 + JITTER * (2 * jitter() - 1)) / rate }
      return now() - resetAt
    }
    runtime.ioDevices.clock.resetProjectTimer = () => { resetAt = now() }
  }

  const stage = runtime.getTargetForStage()
  const scalars = Object.values(stage.variables).filter(variable => variable.type === '')
  const named = name => scalars.find(variable => variable.name === name)

  // the display-rate clock counts its ticks in hfr_tick, numbers its frames in hfr_frame (0 until its first) & sets each
  // frame's tick count in hfr_frame_ticks; the stepper sees each tick end when hfr_tick steps up, mid-frame, so the next
  // tick's events can land before it runs
  const hfr = clock === 'tick' ? {tick: named('hfr_tick'), frame: named('hfr_frame'), frameTicks: named('hfr_frame_ticks'), swapped: named('hfr_swapped')} : null
  if (hfr && !(hfr.tick && hfr.frame && hfr.frameTicks && hfr.swapped)) throw new Error('A display-rate archive needs the hfr_tick, hfr_frame, hfr_frame_ticks and hfr_swapped stage variables')
  let session = null
  if (hfr) {
    let tickValue = hfr.tick.value
    Object.defineProperty(hfr.tick, 'value', {configurable: true, enumerable: true, get: () => tickValue, set: value => {
      const prev = Number(tickValue), next = Number(value)
      const advanced = next === prev + 1
      const reset = prev > 0 && next === 0
      tickValue = value
      if (reset && session) { session.frame = null; session.inFrame = 0 }
      if (advanced) session?.ticked()
    }})
  }

  // a run of ticks tape ticks whose tick t applies eventsAt(t) (tools/replay/tape.mjs normalizeTape's events, in order); refresh
  // & jitter set a display-rate archive's frame rate & jitter seed
  function start (eventsAt, ticks, {refresh = VIEW.tickRate, jitter: jitterSeed = null, physical = null, beforeNextTick = null} = {}) {
    steps = frames = readAt = seconds = resetAt = 0
    rate = refresh
    jitter = jitterSeed === null ? null : seeded(jitterSeed)
    Math.random = seeded(RANDOM_SEED)
    resetPad()
    // clear any key left held at the end of a prior tape when reusing one loaded vm
    const keyboard = runtime.ioDevices?.keyboard
    if (Array.isArray(keyboard?._keysPressed)) keyboard._keysPressed.length = 0
    session = {
      eventsAt, ticks, ran: 0, applied: 0, owed: false, frame: null, inFrame: 0,
      // the optional second stream is indexed by VM step, including idle display frames
      physicalStep: 0,
      controls () {
        if (physical) this.send(physical[++this.physicalStep], this.physicalStep)
      },
      // a tick's events, once, before it runs
      apply (tick) {
        if (tick <= this.applied || tick > this.ticks) return
        this.applied = tick
        this.send(this.eventsAt(tick), tick)
      },
      send (events, tick) {
        for (const event of events ?? []) {
          if (event.key) vm.postIOData('keyboard', {key: event.key, isDown: event.down})
          else if (event.pad) {
            Object.assign(pad, {connected: true, timestamp: tick})
            for (const [index, value] of Object.entries(event.pad.buttons)) pad.buttons[index - 1] = value === true ? 1 : value === false ? 0 : value
            for (const [index, value] of Object.entries(event.pad.axes)) pad.axes[index - 1] = value
          } else for (const [name, value] of Object.entries(event.set)) {
            const variable = named(name)
            if (!variable) throw new Error('Tape sets unknown variable '+name)
            variable.value = value
            // while a blended frame is live, update the authoritative copy too so hfr_restore keeps the write even when
            // value equals the displayed blend (e.g. hfr_alpha 0) or across zero-tick frames before the next tick
            if (hfr && Number(hfr.swapped.value)) {
              const current = named('hfr_cur_' + name)
              if (current) current.value = value
            }
          }
        }
      },
      // a display-rate tick just ended; a later tick of the same frame runs before control returns, so its events apply now
      // (ran counts tape ticks)
      ticked () {
        this.ran++
        const frame = Number(hfr.frame.value)
        if (frame !== this.frame) { this.frame = frame; this.inFrame = 0 }
        this.inFrame++
        if (this.inFrame < Number(hfr.frameTicks.value)) {
          beforeNextTick?.(this.ran)
          this.apply(this.ran + 1)
        }
      },
    }
    vm.greenFlag()
  }

  function step () {
    const s = session
    if (clock === 'tick') {
      s.apply(s.ran + 1)
      const before = s.ran
      steps++
      s.controls()
      runtime._step()
      const frameNow = Number(hfr.frame.value), finished = frameNow === s.frame ? s.inFrame : 0, ticked = s.ran > before
      // a step before the clock's first frame counts as one tick, as the 60 fps build's load steps do
      // * a multi-zone zone entry restarts the clock at frame 0 where the 60 fps twin draws one more frame
      //   (engine/game.py s3k_zone_entry): that step owes its tick, paid by the first frame, so rows stay aligned
      if (frameNow === 0) {
        // clear the previous clock's frame cursor so a reset clock's frames never collide w/ it
        s.frame = null
        s.inFrame = 0
        if (ticked) s.owed = true
        else s.ran++
      } else if (s.owed && !ticked) {
        s.owed = false
        s.ran++
      } else if (finished < Number(hfr.frameTicks.value)) {
        s.ran++
      }
      return s.ran > before ? s.ran : null
    }
    const t = s.ran + ticksPerStep
    for (let tick = s.ran + 1; tick <= t; tick++) s.apply(tick)
    s.controls()
    runtime._step()
    s.ran = t
    return t
  }

  const padState = () => ({buttons: [...pad.buttons], axes: [...pad.axes]})
  return {clock, ticksPerStep, padState, stage, scalars, named, start, step, ran: () => session?.ran ?? 0, frames: () => frames}
}
