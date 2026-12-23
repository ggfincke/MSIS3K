// tools/capacity/capacity-rates.ts
// share pacing limits, display probe math, scene navigation & guarded hfr display mounting across browser and node

import {createDisplay, type DisplayController} from '../../web/display.ts'
import type {TimingStats} from './capacity-types.ts'

export const RATE_TOLERANCE = 0.03
export const PACER_MIN_HZ = 60
export const PACER_MAX_HZ = 240
export const SYNTHETIC_MAX_HZ = 250

const CNZ_TAILS_GLIDE_ROUTINE = 34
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
  resetToInitialState: () => void
  clearPressedKeys: () => void
  titleTimeoutMs?: number
  playTimeoutMs?: number
  unlockTimeoutMs?: number
  spaceTimeoutMs?: number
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
  for (const name of LOCK_FIELDS) {
    if (fields.has(name) && fields.num(name) > 0) locks.push(name + '=' + fields.num(name))
  }
  if (fields.has('s3k_level_started') && fields.num('s3k_level_started') === 0) locks.push('s3k_level_started=0')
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

function validatePlaySelection(
  request: SceneNavigationRequest,
  fields: ReturnType<typeof stageFields>,
  isMulti: boolean,
): void {
  const mode = String(fields.read('mode'))
  if (mode !== 'play') throw new Error(`Expected play mode after navigation, got "${mode}"`)
  if (fields.num('stage_ticks') <= 0) throw new Error('Play mode did not advance stage_ticks')
  const actualZone = isMulti ? fields.num('s3k_zone_index') : 1
  if (actualZone !== request.zoneIndex) {
    throw new Error(`Expected zone ${request.zoneIndex} after navigation, got zone ${actualZone}`)
  }
  const actualAct = fields.num('s3k_act')
  if (actualAct !== request.act) {
    throw new Error(`Expected act ${request.act} after navigation, got act ${actualAct}`)
  }
  // only some zones use the apparent act, and the merged stage keeps it even in zones that don't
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
): StartState {
  const state: StartState = {
    scene: request.scene,
    mode: String(fields.read('mode')),
    zoneIndex: isMulti ? fields.num('s3k_zone_index') : 1,
    unlocked: true,
    resetBeforeRate: true,
  }
  if (fields.has('s3k_character')) state.character = fields.num('s3k_character')
  if (request.scene === 'title') return {...state, titleTicks: fields.num('title_ticks')}
  for (const name of ['player_x', 'player_y', 'vx', 'vy', 'grounded', 'stage_ticks', 'hfr_tick']) {
    if (fields.has(name)) state[name] = fields.num(name)
  }
  state.act = fields.num('s3k_act')
  if (fields.has('s3k_act_shown')) state.actShown = fields.num('s3k_act_shown')
  if (fields.has('checkpoint_x')) state.checkpointX = round2(fields.num('checkpoint_x'))
  if (fields.has('checkpoint_y')) state.checkpointY = round2(fields.num('checkpoint_y'))
  if (fields.has('s3k_star_post_hit')) state.starPostHit = Boolean(fields.num('s3k_star_post_hit'))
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
  const isMulti = fields.has('s3k_zone_index') && fields.has('s3k_zone_pick')
  const zoneCount = isMulti ? options.zoneCount : 1
  if (!Number.isInteger(request.zoneIndex) || request.zoneIndex < 1 || request.zoneIndex > zoneCount) {
    throw new Error(
      `Requested zoneIndex ${request.zoneIndex} is unsupported (${zoneCount} zone${zoneCount === 1 ? '' : 's'} in archive)`,
    )
  }
  if (request.act !== 1 && request.act !== 2) {
    throw new Error(`Requested act ${String(request.act)} must be 1 or 2`)
  }
  const hasBothActs = fields.has('s3k_act_request')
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
    if (supportedAct !== request.act) {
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
      return {startState: captureStartState(request, fields, isMulti, false)}
    }

    // start is always title row 1 across no-code, code, combined & single-act builds; s3k_act_request picks the act
    if (fields.has('s3k_character')) fields.set('s3k_character', request.character)
    if (hasBothActs) fields.set('s3k_act_request', request.act)
    const askedSkip = request.act === 1 && fields.has('aiz_opening_skip')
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
    validatePlaySelection(request, fields, isMulti)

    // icecap's snow bank waits for a new jump after the platform finishes sinking (zones/icecap/events/intro.py)
    let snowJump = false
    try {
      await waitForStep(
        vm,
        () => {
          if (
            !snowJump &&
            fields.num('icz_entry_phase') > 0 &&
            fields.num('icz_entry_snow_offset') === -0x12e &&
            fields.num('grounded') &&
            !fields.num('icz_entry_jump_was_held')
          ) {
            vm.postIOData('keyboard', {key: 'z', isDown: true})
            snowJump = true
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
    if (snowJump) vm.postIOData('keyboard', {key: 'z', isDown: false})
    validatePlaySelection(request, fields, isMulti)
    const locks = activeLocks(fields)
    if (locks.length > 0) {
      throw new Error(`Scene remained locked after entry (${locks.join(', ')})`)
    }
    const startState = captureStartState(request, fields, isMulti, aizOpeningSkipped)
    if (snowJump) startState.icecapSnowJump = true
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
