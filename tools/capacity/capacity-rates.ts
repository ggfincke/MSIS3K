// tools/capacity/capacity-rates.ts
// share pacing limits, display probe math, scene navigation & guarded hfr display mounting across browser and node

import {createDisplay, type DisplayController} from '../../web/display.ts'
import campaign from '../../engine/maps.json' with {type: 'json'}
import type {TimingStats} from './capacity-types.ts'

export const RATE_TOLERANCE = 0.03
export const PACER_MIN_HZ = 60
export const PACER_MAX_HZ = 240
export const SYNTHETIC_MAX_HZ = 250

const CNZ_TAILS_GLIDE_ROUTINE = 34
const APPARENT_ACT_ZONES = new Set(['angel-island', 'icecap', 'launch-base', 'mushroom-hill'])
const UNEXPECTED_PLAY_MODES = new Set(['code', 'options', 'controls', 'acts'])
const LOCK_FIELDS = [
  's3k_ctrl_locked',
  's3k_player_hold',
  'obj_controlled',
  'obj_boss_controlled',
  's3k_transition_lock',
  's3k_ring_hold',
  'aiz_opening',
  'lbz_intro',
  'icz_entry_phase',
  'mhz_opening_arm',
  'mhz_intro_carry',
  'mhz_tails_alone_glide',
] as const

const round2 = (value: number) => Math.round(value * 100) / 100
const round3 = (value: number) => Math.round(value * 1000) / 1000

export type StartState = Record<string, string | number | boolean>

export interface SceneNavigationRequest {
  scene: 'play' | 'title'
  zoneIndex: number
  act: 1 | 2
  character: number
}

export interface NavigateVmSceneOptions {
  zoneCount: number
  zoneId?: string
  resetToInitialState: () => void
  clearPressedKeys: () => void
  titleTimeoutMs?: number
  playTimeoutMs?: number
  unlockTimeoutMs?: number
  spaceTimeoutMs?: number
}

// the web player holds the full ordered campaign. a shorter archive identifies each simulation independently.
export const visibleStages = campaign.zones.flatMap((zone, index) =>
  zone.maps.filter(map => map.selectable).map(map => ({zone: index + 1, id: zone.id, ...map})))

export const skStages = visibleStages.filter(map => map.stage >= 13 && map.stage <= 24)

export function selectedMap(zoneId: string, shown: number, character: number) {
  const zone = campaign.zones.find(entry => entry.id === zoneId)
  const choice = zone?.maps.find(map => map.selectable && map.shown === shown)
  if (!choice) throw Error(zoneId + ' has no selectable act ' + shown)
  if (choice.modes.includes(character)) return choice
  // a private character route is eligible only if the public map cannot run that character
  const route = zone?.maps.find(map => !map.selectable && map.stage === choice.stage && map.modes.includes(character))
  if (!route) throw Error(zoneId + ' act ' + shown + ' does not support character ' + character)
  return route
}

export function simulationZone(name: string, prefix?: string) {
  const target = name.toLowerCase()
  const copy = prefix?.match(/[1-9]\d*$/)?.[0]
  for (const {id, prefix: key} of campaign.zones) {
    const label = id.replaceAll('-', ' ')
    const original = label + ' simulation'
    if (prefix === undefined && target === original) return id
    // multi_zone.final_name can prepend the label to an original when the archive also holds a copy
    if (prefix === key && (target === original || target === label + ' ' + original)) return id
    if (copy && prefix === key + copy && Number.isSafeInteger(Number(copy)) && Number(copy) >= 2 &&
        target === label + ' ' + copy + ' ' + original) return undefined
  }
  throw Error('Unknown or inconsistent simulation identity: ' + name + ' (' + prefix + ')')
}

export const withinRateTolerance = (actual: number, target: number) =>
  target > 0 && Math.abs(actual - target) / target <= RATE_TOLERANCE

// compute quantiles and bounds for frame intervals or step durations
export function timingStats(values: number[]): TimingStats {
  if (values.length === 0) {
    return {samples: 0, meanMs: 0, p50Ms: 0, p95Ms: 0, p99Ms: 0, minMs: 0, maxMs: 0}
  }
  const sorted = values.slice().sort((a, b) => a - b)
  const pick = (p: number) => sorted[Math.min(sorted.length - 1, Math.floor(p * (sorted.length - 1)))]
  const mean = values.reduce((sum, item) => sum + item, 0) / values.length
  return {
    samples: sorted.length,
    meanMs: round3(mean),
    p50Ms: round3(pick(0.5)),
    p95Ms: round3(pick(0.95)),
    p99Ms: round3(pick(0.99)),
    minMs: round3(sorted[0]),
    maxMs: round3(sorted[sorted.length - 1]),
  }
}

// derive display hz from total elapsed rAF span to avoid 0.1ms per-frame quantization bias while keeping interval stats
export function computeDisplayProbeMetrics(timestamps: number[]): {
  measuredDisplayHz: number | null
  elapsedSpanMs: number | null
  stats: TimingStats
} {
  const deltas: number[] = []
  let firstTs: number | null = null
  let lastTs: number | null = null
  for (const ts of timestamps) {
    if (typeof ts !== 'number' || !Number.isFinite(ts)) continue
    if (firstTs === null) {
      firstTs = ts
      lastTs = ts
      continue
    }
    const dt = ts - lastTs!
    if (dt <= 0) continue
    deltas.push(dt)
    lastTs = ts
  }
  const stats = timingStats(deltas)
  const rawSpanMs = firstTs !== null && lastTs !== null ? lastTs - firstTs : 0
  const elapsedSpanMs = deltas.length > 0 && rawSpanMs > 0 ? round3(rawSpanMs) : null
  const measuredDisplayHz = deltas.length > 0 && rawSpanMs > 0 ? round2((deltas.length * 1000) / rawSpanMs) : null
  return {measuredDisplayHz, elapsedSpanMs, stats}
}

export function stageFields(vm: any) {
  const stage = vm.runtime.getTargetForStage()
  const byName = new Map<string, {name: string; value: unknown; type: string}>()
  for (const variable of Object.values(stage.variables) as Array<{name: string; value: unknown; type: string}>) {
    if (!variable.type) byName.set(variable.name, variable)
  }
  return {
    has: (name: string) => byName.has(name),
    read: (name: string) => byName.get(name)?.value,
    num: (name: string) => Number(byName.get(name)?.value) || 0,
    set: (name: string, value: unknown) => {
      const entry = byName.get(name)
      if (entry) entry.value = value
    },
  }
}

// observe real runtime._step completions so scene transitions stop on the exact first matching tick
export function waitForStep(
  vm: any,
  predicate: () => boolean,
  timeoutMs: number,
  label: string,
  stopOnMatch = false,
): Promise<void> {
  const runtime = vm.runtime
  if (predicate()) {
    if (stopOnMatch) runtime.frameLoop.stop()
    return Promise.resolve()
  }
  return new Promise((resolve, reject) => {
    const origStep = runtime._step.bind(runtime)
    let settled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const cleanup = () => {
      if (timer !== undefined) clearTimeout(timer)
      if (runtime._step === wrappedStep) runtime._step = origStep
    }
    const finish = (error?: Error) => {
      if (settled) return
      settled = true
      cleanup()
      if (error) reject(error)
      else resolve()
    }
    const wrappedStep = () => {
      try {
        origStep()
      } catch (error) {
        finish(error instanceof Error ? error : new Error(String(error)))
        throw error
      }
      try {
        if (predicate()) {
          if (stopOnMatch) runtime.frameLoop.stop()
          finish()
        }
      } catch (error) {
        finish(error instanceof Error ? error : new Error(String(error)))
      }
    }
    runtime._step = wrappedStep
    timer = setTimeout(() => finish(new Error('Timed out waiting for ' + label)), timeoutMs)
  })
}

// pulse space so the 60 hz engine input latch observes one clean confirm press
async function pulseSpace(vm: any, fields: ReturnType<typeof stageFields>, timeoutMs: number) {
  await waitForStep(vm, () => !fields.num('menu_space_prev'), timeoutMs, 'menu space release')
  const fromMode = String(fields.read('mode'))
  vm.postIOData('keyboard', {key: ' ', isDown: true})
  try {
    await waitForStep(
      vm,
      () => !!fields.num('menu_space_prev') || String(fields.read('mode')) !== fromMode,
      timeoutMs,
      'menu confirm',
    )
  } finally {
    vm.postIOData('keyboard', {key: ' ', isDown: false})
  }
}

export function activeLocks(fields: ReturnType<typeof stageFields>): string[] {
  const locks: string[] = []
  const chase = fields.num('s3k_ddz_active') === 1
  if (chase && !playControlsAvailable(fields.read)) locks.push('doomsday steering locked')
  for (const name of LOCK_FIELDS) {
    if (chase && (name === 'obj_controlled' || name === 'obj_boss_controlled')) continue
    if (fields.has(name) && fields.num(name) > 0) locks.push(name + '=' + fields.num(name))
  }
  if (fields.has('s3k_level_started') && fields.num('s3k_level_started') === 0) locks.push('s3k_level_started=0')
  // the partner returns to cpu control a tick after the carry can clear. temporary tails can leave during play
  if (fields.num('mhz_intro_mode') === 1) locks.push('mhz_intro_mode=1')
  if (
    fields.has('s3k_cpu_routine') &&
    fields.num('s3k_cpu_routine') === CNZ_TAILS_GLIDE_ROUTINE &&
    fields.has('s3k_character') &&
    fields.num('s3k_character') === 2
  ) {
    locks.push('s3k_cpu_routine=' + CNZ_TAILS_GLIDE_ROUTINE)
  }
  if (fields.has('s3k_dead') && fields.num('s3k_dead') !== 0) locks.push('s3k_dead=' + fields.num('s3k_dead'))
  if (fields.has('s3k_over') && fields.num('s3k_over') !== 0) locks.push('s3k_over=' + fields.num('s3k_over'))
  return locks
}

// engine/game.py also opts in when a held map differs from its shown act. a lone act 1 can omit act 2's arena.
function shownActField(zoneId: string, act: number, hasActRequest: boolean) {
  const zone = campaign.zones.find(entry => entry.id === zoneId)
  const variant = zone?.maps.some(map => map.act !== map.shown && (hasActRequest || map.shown === act))
  return variant || APPARENT_ACT_ZONES.has(zoneId) ? 's3k_act_shown' : 's3k_act'
}

function validatePlaySelection(
  request: SceneNavigationRequest,
  fields: ReturnType<typeof stageFields>,
  isMulti: boolean,
  expectedMap: number,
  shownField: string | undefined,
): void {
  const mode = String(fields.read('mode'))
  if (mode !== 'play') throw new Error(`Expected play mode after navigation, got "${mode}"`)
  if (fields.num('stage_ticks') <= 0) throw new Error('Play mode did not advance stage_ticks')
  const actualZone = isMulti ? fields.num('s3k_zone_index') : 1
  if (actualZone !== request.zoneIndex) {
    throw new Error(`Expected zone ${request.zoneIndex} after navigation, got zone ${actualZone}`)
  }
  const actualAct = fields.num('s3k_act')
  if (actualAct !== expectedMap) {
    throw new Error(`Expected map ${expectedMap} for act ${request.act} after navigation, got map ${actualAct}`)
  }
  if (shownField && fields.num(shownField) !== request.act) {
    throw new Error(`Expected shown act ${request.act} after navigation, got ${fields.read(shownField)}`)
  }
  if (fields.has('s3k_character') && fields.num('s3k_character') !== request.character) {
    throw new Error(`Expected character ${request.character} after navigation, got ${fields.num('s3k_character')}`)
  }
}

// include motion and simulation progress so a skipped frame at entry cannot masquerade as an equivalent trial
function captureStartState(
  request: SceneNavigationRequest,
  fields: ReturnType<typeof stageFields>,
  isMulti: boolean,
  aizOpeningSkipped: boolean,
  zoneId?: string,
): StartState {
  const state: StartState = {
    scene: request.scene,
    mode: String(fields.read('mode')),
    zoneIndex: isMulti ? fields.num('s3k_zone_index') : 1,
    unlocked: true,
    resetBeforeRate: true,
  }
  if (zoneId) state.zoneId = zoneId
  if (fields.has('s3k_character')) state.character = fields.num('s3k_character')
  if (request.scene === 'title') return {...state, titleTicks: fields.num('title_ticks')}
  for (const name of ['player_x', 'player_y', 'vx', 'vy', 'grounded', 'stage_ticks', 'hfr_tick']) {
    if (fields.has(name)) state[name] = fields.num(name)
  }
  state.act = fields.num('s3k_act')
  if (!zoneId && fields.has('s3k_act_shown')) state.actShown = fields.num('s3k_act_shown')
  if (fields.has('checkpoint_x')) state.checkpointX = round2(fields.num('checkpoint_x'))
  if (fields.has('checkpoint_y')) state.checkpointY = round2(fields.num('checkpoint_y'))
  // the merged stage declares this optional flag even for zones without a forced checkpoint
  state.starPostHit = Boolean(fields.num('s3k_star_post_hit'))
  if (fields.has('rings')) state.rings = fields.num('rings')
  if (fields.has('lives')) state.lives = fields.num('lives')
  if (fields.has('deaths')) state.deaths = fields.num('deaths')
  if (fields.has('score')) state.score = fields.num('score')
  if (aizOpeningSkipped) state.aizOpeningSkipped = true
  return state
}

// boot via start + act request across no-code, code, combined & single-act builds and pause on the first unlocked tick
export async function navigateVmScene(
  vm: any,
  request: SceneNavigationRequest,
  options: NavigateVmSceneOptions,
): Promise<{startState: StartState}> {
  options.resetToInitialState()
  const fields = stageFields(vm)
  const isMulti = fields.has('s3k_zone_index')
  const {zoneCount, zoneId} = options
  if (isMulti !== fields.has('s3k_zone_pick') || !Number.isSafeInteger(zoneCount) ||
      zoneCount < 1 || (!isMulti && zoneCount !== 1)) {
    throw Error('Archive zone count and selection controls disagree')
  }
  if (!Number.isInteger(request.zoneIndex) || request.zoneIndex < 1 || request.zoneIndex > zoneCount) {
    throw new Error(
      `Requested zoneIndex ${request.zoneIndex} is unsupported (${zoneCount} zone${zoneCount === 1 ? '' : 's'} in archive)`,
    )
  }
  if (request.act !== 1 && request.act !== 2) {
    throw new Error(`Requested act ${String(request.act)} must be 1 or 2`)
  }
  if (request.scene !== 'play' && request.scene !== 'title') throw Error('Invalid capacity scene: ' + request.scene)
  if ('zoneId' in options && !visibleStages.some(map => map.id === zoneId)) {
    throw Error('Archive has no selectable zone at position ' + request.zoneIndex + ': ' + zoneId)
  }
  const route = request.scene === 'play' && zoneId ? selectedMap(zoneId, request.act, request.character) : null
  const expectedMap = route?.act ?? request.act
  const hasBothActs = fields.has('s3k_act_request')
  const shownField = zoneId ? shownActField(zoneId, request.act, hasBothActs) : undefined
  if (request.scene === 'play' && !hasBothActs) {
    if (!fields.has('s3k_act')) {
      throw new Error(`Archive does not declare s3k_act; requested act ${request.act} is unsupported`)
    }
    const supportedAct = fields.num('s3k_act')
    if (supportedAct !== 1 && supportedAct !== 2) {
      throw new Error(
        `Archive declares invalid single act ${String(fields.read('s3k_act'))}; requested act ${request.act} is unsupported`,
      )
    }
    if (supportedAct !== expectedMap) {
      throw new Error(`Archive only supports act ${supportedAct}; requested act ${request.act} is unsupported`)
    }
  }
  if (!fields.has('s3k_character') && request.character !== 0) {
    throw new Error(`Archive has no character selection; requested character ${request.character} is unsupported`)
  }
  if (fields.has('s3k_character') && (!Number.isInteger(request.character) || request.character < 0 || request.character > 3)) {
    throw new Error(`Requested character ${request.character} must be an integer in 0..3`)
  }

  const titleTimeoutMs = options.titleTimeoutMs ?? 20_000
  const playTimeoutMs = options.playTimeoutMs ?? 25_000
  const unlockTimeoutMs = options.unlockTimeoutMs ?? 25_000
  const spaceTimeoutMs = options.spaceTimeoutMs ?? 5_000

  try {
    if (isMulti) fields.set('s3k_zone_index', request.zoneIndex)
    vm.setTurboMode(false)
    vm.setFramerate(60)
    if (!vm.runtime.frameLoop.running) vm.start()
    vm.greenFlag()

    await waitForStep(
      vm,
      () => String(fields.read('mode')) === 'title' && fields.num('title_ticks') > 0,
      titleTimeoutMs,
      `zone ${request.zoneIndex} title screen`,
      request.scene === 'title',
    )
    if (isMulti && fields.num('s3k_zone_index') !== request.zoneIndex) {
      throw new Error(`Expected zone ${request.zoneIndex} on title screen, got ${fields.num('s3k_zone_index')}`)
    }
    if (request.scene === 'title') {
      if (fields.has('s3k_character')) fields.set('s3k_character', request.character)
      return {startState: captureStartState(request, fields, isMulti, false, zoneId)}
    }

    // start is always title row 1 across no-code, code, combined & single-act builds; s3k_act_request picks the act
    if (fields.has('s3k_character')) fields.set('s3k_character', request.character)
    if (hasBothActs) fields.set('s3k_act_request', request.act)
    const askedSkip = (zoneId === undefined || zoneId === 'angel-island') && request.act === 1 && fields.has('aiz_opening_skip')
    if (askedSkip) fields.set('aiz_opening_skip', 1)
    fields.set('title_row', 1)
    await pulseSpace(vm, fields, spaceTimeoutMs)
    await waitForStep(
      vm,
      () => {
        const mode = String(fields.read('mode'))
        if (UNEXPECTED_PLAY_MODES.has(mode)) {
          throw new Error(
            `Unexpected menu mode "${mode}" after title confirm for zone ${request.zoneIndex} act ${request.act}`,
          )
        }
        return mode === 'play' && fields.num('stage_ticks') > 0
      },
      playTimeoutMs,
      `zone ${request.zoneIndex} act ${request.act} play mode`,
    )
    const aizOpeningSkipped = askedSkip && fields.num('aiz_opening_skip') === 0
    if (askedSkip && !aizOpeningSkipped) fields.set('aiz_opening_skip', 0)
    validatePlaySelection(request, fields, isMulti, expectedMap, shownField)

    // icecap's snow bank & sandopolis act 1's sand arrival both wait for a fresh jump press before releasing control
    const isSandopolisAct1 =
      (zoneId === 'sandopolis' || (zoneId === undefined && !isMulti)) &&
      fields.num('s3k_act') === 1 &&
      fields.has('soz_entry_dy')
    let snowJump = false
    let sandJump = false
    let sandJumpDown = false
    try {
      await waitForStep(
        vm,
        () => {
          if (
            !snowJump &&
            (zoneId === undefined || zoneId === 'icecap') &&
            fields.num('icz_entry_phase') > 0 &&
            fields.num('icz_entry_snow_offset') === -0x12e &&
            fields.num('grounded') &&
            !fields.num('icz_entry_jump_was_held')
          ) {
            vm.postIOData('keyboard', {key: 'z', isDown: true})
            snowJump = true
          }
          if (
            !sandJump &&
            isSandopolisAct1 &&
            fields.num('s3k_player_hold') === 3 &&
            !fields.num('z_prev') &&
            !fields.num('s3k_jump_raw')
          ) {
            vm.postIOData('keyboard', {key: 'z', isDown: true})
            sandJump = true
            sandJumpDown = true
          } else if (sandJumpDown && fields.num('s3k_player_hold') !== 3) {
            vm.postIOData('keyboard', {key: 'z', isDown: false})
            sandJumpDown = false
          }
          return String(fields.read('mode')) === 'play' && fields.num('stage_ticks') > 0 && activeLocks(fields).length === 0
        },
        unlockTimeoutMs,
        `unlocked gameplay in zone ${request.zoneIndex} act ${request.act}`,
        true,
      )
    } catch (error) {
      if (error instanceof Error && error.message.startsWith('Timed out waiting for ')) {
        const locks = activeLocks(fields)
        throw new Error(
          `Timed out waiting for unlocked gameplay in zone ${request.zoneIndex} act ${request.act}` +
            ` (mode=${String(fields.read('mode'))}, stage_ticks=${fields.num('stage_ticks')}, active locks: ${locks.join(', ') || 'none'})`,
        )
      }
      throw error
    }
    if (snowJump || sandJumpDown) vm.postIOData('keyboard', {key: 'z', isDown: false})
    validatePlaySelection(request, fields, isMulti, expectedMap, shownField)
    const locks = activeLocks(fields)
    if (locks.length > 0) {
      throw new Error(`Scene remained locked after entry (${locks.join(', ')})`)
    }
    const startState = captureStartState(request, fields, isMulti, aizOpeningSkipped, zoneId)
    if (route && shownField) {
      startState.stage = route.stage
      startState.actShown = fields.num(shownField)
    }
    if (snowJump) startState.icecapSnowJump = true
    if (sandJump) startState.sandopolisSandJump = true
    return {startState}
  } catch (error) {
    vm.runtime.frameLoop.stop()
    options.clearPressedKeys()
    throw error
  }
}

// mount the shared hfr display controller, fail closed if paced frameLoop.stepCallback is absent & unhook on dispose
export function createCapacityDisplay(
  scaffold: any,
  player: HTMLElement,
  app: HTMLElement,
  stats: HTMLElement,
): DisplayController {
  const frameLoop = scaffold?.vm?.runtime?.frameLoop
  const origStepCallback = typeof frameLoop?.stepCallback === 'function' ? frameLoop.stepCallback : null
  const controller = createDisplay(scaffold, player, app, stats)
  const hookedStepCallback =
    origStepCallback !== null &&
    typeof frameLoop?.stepCallback === 'function' &&
    frameLoop.stepCallback !== origStepCallback
      ? frameLoop.stepCallback
      : null
  let disposed = false

  return {
    apply(settings: Record<string, any>) {
      const nextCap = Number(settings.frameCap)
      if (disposed) {
        if (nextCap > 0) throw new Error('Cannot pace display rAF after display controller dispose')
        return
      }
      if (nextCap > 0) {
        if (!frameLoop || typeof frameLoop.stepCallback !== 'function') {
          throw new Error(`Cannot pace display rAF at ${nextCap} Hz: VM frameLoop.stepCallback is missing`)
        }
        if (!hookedStepCallback || frameLoop.stepCallback !== hookedStepCallback) {
          throw new Error(`Cannot pace display rAF at ${nextCap} Hz: VM frameLoop.stepCallback is not hooked`)
        }
      }
      controller.apply(settings)
    },
    fullscreen() {
      if (disposed) return Promise.resolve()
      return controller.fullscreen()
    },
    dispose() {
      if (disposed) return
      disposed = true
      controller.dispose()
      if (frameLoop?.running && typeof frameLoop._restart === 'function') {
        frameLoop._restart()
      }
    },
  }
}

// both functions also run as source in the exported player
export function playControlsAvailable(read: (name: string) => unknown) {
  // doomsday routes steering through the boss controller, except during the opening, fall and forced recoil
  const steering = Number(read('s3k_ddz_active')) === 1
    ? Number(read('obj_controlled')) === 1 && Number(read('obj_boss_controlled')) === 1 &&
      Number(read('ddz_flight')) === 1 && Number(read('ddz_fall')) === 0 && Number(read('ddz_stun') ?? 0) <= 29 &&
      !Number(read('s3k_time_over')) && !Number(read('s3k_transition_state'))
    : !Number(read('obj_controlled')) && !Number(read('obj_boss_controlled'))
  return !Number(read('s3k_ctrl_locked')) && !Number(read('s3k_transition_lock')) &&
    !Number(read('s3k_player_hold')) && !Number(read('s3k_ring_hold')) && steering &&
    !Number(read('mhz_opening_arm')) && !Number(read('mhz_intro_carry')) &&
    !Number(read('mhz_tails_alone_glide')) && Number(read('mhz_intro_mode')) !== 1 &&
    Number(read('s3k_level_started') ?? 1) === 1
}

export function observeSimulation(runtime: any, scene: string, holdKey: string | null) {
  const stage = runtime.getTargetForStage()
  const fields = new Map<string, any>()
  for (const field of Object.values(stage.variables) as any[]) if (!field.type) fields.set(field.name, field)
  const read = (name: string) => fields.get(name)?.value
  const key = holdKey?.replace(/^Arrow(Left|Right|Up|Down)$/, '$1 arrow').toLowerCase()
  const zoneNow = () => Number(read('s3k_zone_index') ?? 1)
  const mapNow = () => Number(read('s3k_act'))
  const renderer = runtime.renderer
  const draw = renderer.draw, step = runtime._step
  const started = performance.now()
  const draws: number[] = [], ticks: number[] = []
  const handoffs: import('./capacity-types.ts').Handoff[] = []
  const timeoutMs = 10_000
  let previousLive: number | null = null, pending: typeof handoffs[number] | undefined
  let zone = zoneNow(), map = mapNow(), carrying = false
  let tick = Number(read('hfr_tick')), frame = Number(read('hfr_frame'))
  const initialTick = tick
  let steps = 0, resets = 0, outside = 0, released = 0, drew = false, ended = false
  let invalid = !Number.isSafeInteger(tick) || !Number.isSafeInteger(frame)
  let hidden = document.hidden || !document.hasFocus()
  const loseDisplay = () => { hidden = true }
  window.addEventListener('blur', loseDisplay)
  document.addEventListener('visibilitychange', loseDisplay)
  const expired = (at: number) => pending && at - (pending.previousLiveMs ?? pending.changedMs) >= timeoutMs
  function close(status: typeof handoffs[number]['status'], at: number) {
    if (!pending) return
    pending.status = status === 'resumed' && pending.previousLiveMs === null ? 'censored' : status
    pending.endMs = at
    pending.elapsedMs = at - (pending.previousLiveMs ?? pending.changedMs)
    pending = undefined
  }

  // a zone carry first publishes the destination with the old internal map still in the stage
  function observe(at: number) {
    const nextZone = zoneNow(), nextMap = mapNow(), carry = !!Number(read('s3k_zone_carry'))
    const nextTick = Number(read('hfr_tick')), nextFrame = Number(read('hfr_frame'))
    const inScene = read('mode') === scene && !Number(read('paused')) && !carry &&
      (scene !== 'play' || (!Number(read('s3k_over')) && !Number(read('s3k_dead'))))
    const live = inScene && (scene !== 'play' || playControlsAvailable(read))
    if (!live) outside++
    if (key && !runtime.ioDevices.keyboard.getKeyIsDown(key)) released++
    if (!Number.isSafeInteger(nextTick) || !Number.isSafeInteger(nextFrame)) invalid = true
    if (nextTick < tick || nextFrame < frame) resets++
    if (expired(at)) close('timeout', at)
    const changed = zone !== nextZone || (!carrying && map !== nextMap)
    if (changed) {
      close('superseded', at)
      pending = {frame: steps, fromZone: zone, fromMap: map, zone: nextZone, map: carry ? null : nextMap,
        previousLiveMs: previousLive, changedMs: at, endMs: null, elapsedMs: null, status: 'pending'}
      handoffs.push(pending)
      previousLive = null
    } else if (pending && carrying && !carry) pending.map = nextMap
    // the change itself can draw black or start an asynchronous art hold. require a later destination tick & draw
    if (drew && inScene && nextFrame > frame) {
      if (live) {
        draws.push(at)
        ticks.push(nextTick)
        if (!changed && !carrying && nextTick > tick) close('resumed', at)
      }
      // the scripted launch base ending can draw for seconds with controls locked before the carry
      if (!pending && !changed) previousLive = at
    }
    zone = nextZone
    map = nextMap
    carrying = carry
    tick = nextTick
    frame = nextFrame
  }
  renderer.draw = function (...args: any[]) {
    // turbowarp calls draw on clean steps too. only a dirty draw that returned can have rendered
    const dirty = this.dirty === true
    const result = draw.apply(this, args)
    if (dirty) drew = true
    return result
  }
  runtime._step = function (...args: any[]) {
    drew = false
    const result = step.apply(this, args)
    steps++
    if (!ended || pending) observe(performance.now())
    return result
  }
  return async () => {
    const end = performance.now()
    ended = true
    const sample = {started, initialTick, end, draws: draws.slice(), ticks: ticks.slice(), invalid, outside, released, resets, handoffs}
    // follow a late change past the sample boundary without counting any tail frames toward sustained rates
    try {
      while (pending && performance.now() - end < timeoutMs && !expired(performance.now())) {
        await new Promise(resolve => setTimeout(resolve, 16))
      }
      const at = performance.now()
      if (pending) close(expired(at) ? 'timeout' : 'censored', at)
      return {...sample, hidden: hidden || document.hidden || !document.hasFocus()}
    } finally {
      renderer.draw = draw
      runtime._step = step
      window.removeEventListener('blur', loseDisplay)
      document.removeEventListener('visibilitychange', loseDisplay)
    }
  }
}

type SimulationSample = Awaited<ReturnType<ReturnType<typeof observeSimulation>>>

// measure elapsed windows between completed game draws. a burst after a stall cannot repair the gap
export function simulationProgress(sample: SimulationSample, requestedMs: number) {
  const {draws, ticks, started, end} = sample
  const durationMs = end - started
  let lastProgress = started, longestGapMs = 0, windowStart = 0, rolling = 0, worstWindowError = 0
  const windows: Array<{spanMs: number, ticks: number}> = []
  const spanMs = draws.length >= 2 ? draws.at(-1)! - draws[0] : 0
  const count = ticks.length >= 2 ? ticks.at(-1)! - ticks[0] : 0
  for (let i = 0; i < draws.length; i++) {
    if (ticks[i] > (i ? ticks[i - 1] : sample.initialTick)) {
      longestGapMs = Math.max(longestGapMs, draws[i] - lastProgress)
      lastProgress = draws[i]
    }
    if (!i) continue
    // check the preceding second on every draw so a catch-up at the bucket boundary stays visible
    while (draws[i] - draws[rolling + 1] >= 1000) rolling++
    const expected = (draws[i] - draws[rolling]) * 0.06
    if (expected >= 60) worstWindowError = Math.max(worstWindowError, Math.abs((ticks[i] - ticks[rolling]) / expected - 1))
    const elapsed = draws[i] - draws[windowStart]
    if (elapsed >= 1000 || i === draws.length - 1) {
      windows.push({spanMs: elapsed, ticks: ticks[i] - ticks[windowStart]})
      windowStart = i
    }
  }
  longestGapMs = Math.max(longestGapMs, end - lastProgress)
  const onTime = (ms: number, delta: number) => Math.abs(delta - ms * 0.06) <= Math.max(1, ms * 0.06 * RATE_TOLERANCE)
  // a low refresh sample can miss part of a draw interval at each end
  const firstGap = draws[0] - started, lastGap = end - draws.at(-1)!
  const complete = !sample.invalid && !sample.resets && !sample.outside && !sample.released && !sample.handoffs.length &&
    durationMs >= requestedMs - 1 && durationMs <= requestedMs + 100 && draws.length >= 2 && spanMs > 0 &&
    firstGap >= 0 && firstGap <= 100 && lastGap >= 0 && lastGap <= 100
  const passed = complete && longestGapMs <= 100 && worstWindowError <= RATE_TOLERANCE &&
    onTime(spanMs, count) && windows.every(w => onTime(w.spanMs, w.ticks))
  return {passed, complete, windows, worstWindowError, longestGapMs, durationMs, spanMs, ticks: count, renders: draws.length}
}

// require an identifiable device from the game's own unmasked context
export function hardwareRenderer(value: unknown): value is string {
  return typeof value === 'string' && !/swiftshader|llvmpipe|software|softpipe|virgl|virtual|vmware|basic render|lavapipe/i.test(value) &&
    /(?:GeForce|Quadro|RTX|Radeon|Intel.*(?:Graphics|Arc)|Apple M|NVIDIA [A-Z]+\d)/i.test(value)
}

export function physicalEvidenceValid(evidence: import('./capacity-types.ts').PhysicalEvidence | undefined) {
  const monitor = evidence?.monitor
  return !!evidence && !!monitor && monitor.pid > 0 && /^0x[\da-f]+$/i.test(monitor.window) &&
    Number.isInteger(monitor.monitor) && monitor.monitor >= 0 && monitor.width > 0 && monitor.height > 0 &&
    /^(DP|HDMI-A|eDP|DVI-[DI]|LVDS)-\d+(-\d+)*$/.test(monitor.name) &&
    /^(nvidia|amdgpu|i915|xe|nouveau|radeon)$/.test(monitor.driver) &&
    monitor.connector?.replace(/^card\d+-/, '') === monitor.name && /^card\d+-/.test(monitor.connector) &&
    /^[\da-f]{64}$/.test(monitor.edidSha256) && evidence.focusChecks >= 2 && evidence.visible === true &&
    hardwareRenderer(evidence.renderer) && withinRateTolerance(evidence.controlHz, monitor.refreshRate) &&
    evidence.controlMs >= 1000 && Number.isFinite(evidence.controlMissedPercent) &&
    evidence.controlMissedPercent >= 0 && evidence.controlMissedPercent <= 0.5
}
