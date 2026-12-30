// web/controls.ts
// bridge keyboard & gamepad input between the hfr shell menus and the scratch vm

export type InputDevice = 'keyboard' | 'gamepad'

export type MenuCommand =
  | 'up'
  | 'down'
  | 'left'
  | 'right'
  | 'accept'
  | 'back'
  | 'tabNext'
  | 'tabPrev'
  | 'pause'
  | 'restart'
  | 'quit'

export interface ControlHooks {
  inMenu: () => boolean
  navigate: (command: MenuCommand) => void
  blur: () => void
  focus?: () => void
  device: (name: InputDevice) => void
}

export interface ControlSettings {
  deadZone: number
  vibration: boolean
  controller: boolean
  keyJump: string
  keyBoost: string
  keyLeft: string
  keyRight: string
  keyUp: string
  keyDown: string
  keyPause: string
  padJump: number
  padBoost: number
  padPause: number
}

export interface Controls {
  apply(settings: Record<string, any>): void
  release(): void
  rebind(action: string, pad: boolean): Promise<string | number | null>
  rumble(): void
  dispose(): void
}

type GameplayKeyAction =
  | {kind: 'vm'; key: string}
  | {kind: 'pause'}
  | {kind: 'block'}

interface PendingRebind {
  action: string
  pad: boolean
  resolve: (value: string | number | null) => void
}

type PadHolds = Set<number | 'x' | 'y'>
type PadPolls = {retired: boolean}

interface PadSnapshot {
  pad: Gamepad
  connectPad: Gamepad | null
  id: string
  blanks?: PadPolls
  named?: PadPolls
  suppressedBy?: Gamepad
  // keep the event device's focus snapshot separate from an earlier poll in the same slot
  eventHeld?: PadHolds
}

interface PendingDisconnect extends PadSnapshot {
  suppressed?: PadHolds
  sawConnectEvent: boolean
}

interface LivePad extends PadSnapshot {
  missed?: boolean
  awaitingNamed?: PadHolds
  // an earlier poll at this index may still turn out to belong to a different device
  unnamed?: {
    pad: Gamepad
    latest: Gamepad
    latestHeld: PadHolds
    sharedHeld?: PadHolds
    eventHeld: PadHolds
    pending: boolean
  }
  continuing?: {pad: Gamepad; held: PadHolds}
  jumpSince?: number
  jumpDirections?: PadDirections
  downSince?: number
  boostSince?: number
  sawConnectEvent: boolean
  seenInPoll: boolean
}

interface ShellMenuState {
  screen: string
  vertical: boolean
  horizontal: boolean
  accept: boolean
  back: boolean
  tabs: boolean
  pause: boolean
}

interface PadDirections {
  up: boolean
  down: boolean
  left: boolean
  right: boolean
}

interface NativePadFlags {
  dirs: PadDirections
  confirmDown: boolean
  backDown: boolean
  pauseDown: boolean
  nativeEnter: boolean
}

// defaults match engine/core/blocks.py DEFAULT_KEYS (opt_keys=1) and standard gamepad indices
export const DEFAULT_SETTINGS: ControlSettings = {
  deadZone: 25,
  vibration: true,
  controller: true,
  keyJump: 'KeyZ',
  keyBoost: 'KeyX',
  keyLeft: 'ArrowLeft',
  keyRight: 'ArrowRight',
  keyUp: 'ArrowUp',
  keyDown: 'ArrowDown',
  keyPause: 'Enter',
  padJump: 0,
  padBoost: 2,
  padPause: 9,
}

const KEY_TO_VM: ReadonlyArray<readonly [keyof ControlSettings, string]> = [
  ['keyLeft', 'ArrowLeft'],
  ['keyRight', 'ArrowRight'],
  ['keyUp', 'ArrowUp'],
  ['keyDown', 'ArrowDown'],
  ['keyJump', 'z'],
  ['keyBoost', 'x'],
]

// native scratch code-entry keys (engine/session/progress.py s3k_code_tick)
const NATIVE_CODE_KEYS: Readonly<Record<string, string>> = {
  ArrowLeft: 'ArrowLeft',
  ArrowRight: 'ArrowRight',
  ArrowUp: 'ArrowUp',
  ArrowDown: 'ArrowDown',
  KeyZ: 'z',
  Space: ' ',
  KeyX: 'x',
  KeyQ: 'q',
  Escape: 'x',
}

// native scratch pause & menu keys (engine/session/input.py s3k_menu_keys_record, engine/game.py)
const NATIVE_MENU_KEYS: Readonly<Record<string, string>> = {
  ArrowLeft: 'ArrowLeft',
  ArrowRight: 'ArrowRight',
  ArrowUp: 'ArrowUp',
  ArrowDown: 'ArrowDown',
  Enter: 'Enter',
  Space: ' ',
  KeyZ: 'z',
  KeyX: 'x',
  KeyR: 'r',
  KeyQ: 'q',
  KeyO: 'o',
  KeyF: 'f',
  KeyM: 'm',
}

// default scratch keys blocked from scaffolding when not handled as a binding or menu command
const SCRATCH_GAMEPLAY_CODES = new Set([
  'ArrowLeft',
  'ArrowRight',
  'ArrowUp',
  'ArrowDown',
  'KeyZ',
  'KeyX',
])

// scratch menu shortcut keys blocked from reaching scaffolding while the hfr shell menu is open
const SCRATCH_PASSIVE_CODES = new Set(['KeyM', 'KeyO', 'KeyF'])

interface StageVar {
  value: any
  _monitorUpToDate?: boolean
}

type QueuedVmKey = 'z' | 'x' | 'ArrowDown'
type TapOwner = 'key' | `pad:${number}`

interface QueuedFieldSpec {
  raw: string
  sample: string
  queued: string
  wait?: string
  spent?: string
  pair?: boolean
}

interface SavedDirection {
  owners: TapOwner[]
  // vmSources gives a new set to a new press after the last source releases
  hold?: Set<string>
}

interface TapPosition {
  frame: number
  depth: number
}

interface RepressedTap extends TapPosition {
  directions: SavedDirection[]
  eligible: boolean
  steer?: boolean
  boostWithoutDown?: boolean
}

interface ReplacementTap extends RepressedTap {
  pad: TapOwner
  jump: TapOwner | null
  jumpRepressed?: boolean
  exposedJumpFrame?: number
  down: TapOwner | null
  exposedDownFrame?: number
  // pad-only rows paid before disconnect still counted against later presses when sampled
  drainedAt: number[]
  overflow?: {frame: number; due: number; directions: SavedDirection[]; down: TapOwner | null}
  due: number
}

interface TrackedTap {
  position?: TapPosition
  directions?: SavedDirection[]
  shared?: Partial<Record<QueuedVmKey, TapOwner[]>>
  boostWithoutDown?: boolean
  waitingBoost?: {pad: TapOwner; paired?: boolean; down?: TapOwner}
  promotion?: {
    action: 'jump' | 'boost'
    directions: SavedDirection[]
    bridge: TapOwner | null
    newDown: boolean
    position: TapPosition
    repressed?: RepressedTap
  }
  jump: TapOwner | null
  boost: TapOwner | null
  down: TapOwner | null
  chord: {jump: TapOwner; boost: TapOwner} | null
}

interface QueuedKeyState {
  dropped?: boolean
  droppedAt?: number
  holdOwner: TapOwner | null
  sampledHold?: Set<string>
  pendingOwner: TapOwner | null
  lastRaw: boolean
  activeTap: TrackedTap | null
}

interface VmTapRow {
  jump: boolean
  boost: boolean
  down: boolean
  chord: boolean
}

interface TapCounts {
  jump: number
  boost: number
  down: number
  pair: number
}

const NATIVE_MENU_MODES = new Set(['pause', 'options', 'controls', 'acts', 'title', 'code_character', 'ending'])
const isNativeMenuMode = (mode: string): boolean => mode === 'code' || NATIVE_MENU_MODES.has(mode)
// vm keys queued by engine/session/input.py s3k_input_sample (directions other than down are never queued)
const TAP_ROW_WIDTH = 9
const MAX_QUEUED_TAPS = 8
const QUEUED_VM_FIELDS: Readonly<Record<QueuedVmKey, QueuedFieldSpec>> = {
  z: {raw: 's3k_jump_raw', sample: 's3k_sample_jump', queued: 's3k_jump_queued', wait: 's3k_jump_wait', spent: 's3k_jump_spent', pair: true},
  x: {raw: 's3k_boost_raw', sample: 's3k_sample_boost', queued: 's3k_boost_queued', wait: 's3k_boost_wait', spent: 's3k_boost_spent', pair: true},
  ArrowDown: {raw: 's3k_down_raw', sample: 's3k_sample_down', queued: 's3k_down_queued'},
}
const QUEUED_VM_KEYS: readonly QueuedVmKey[] = ['z', 'x', 'ArrowDown']
const TAP_DIRECTIONS = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown']
const isQueuedVmKey = (vmKey: string): vmKey is QueuedVmKey =>
  vmKey === 'z' || vmKey === 'x' || vmKey === 'ArrowDown'
const REPEATABLE_MENU_COMMANDS = new Set<MenuCommand>(['up', 'down', 'left', 'right'])
const REBIND_IGNORED_CODES = new Set(['MetaLeft', 'MetaRight', 'OSLeft', 'OSRight'])
const TEXT_INPUT_TYPES = new Set(['text', 'search', 'url', 'tel', 'email', 'password', 'number'])

const DEFAULT_SHELL_MENU: ShellMenuState = {
  screen: '',
  vertical: true,
  horizontal: true,
  accept: true,
  back: true,
  tabs: true,
  pause: true,
}

const MENU_REPEAT_DELAY_MS = 360
const MENU_REPEAT_INTERVAL_MS = 110
const RUMBLE_DURATION_MS = 140
const TRIGGER_THRESHOLD = 0.5

const clampDeadZone = (value: number): number => Math.max(0, Math.min(90, value))

const isButtonDown = (button: GamepadButton | undefined): boolean =>
  Boolean(button && (button.pressed || button.value > TRIGGER_THRESHOLD))

const hasBrowserModifier = (event: KeyboardEvent): boolean =>
  event.ctrlKey || event.metaKey || event.altKey

const isBrowserFunctionKey = (code: string): boolean => /^F([1-9]|1[0-2])$/.test(code)

// fallback maps synthetic events w/o KeyboardEvent.code to standard physical codes
function eventCode(event: KeyboardEvent): string {
  if (event.code) return event.code
  if (event.key === ' ') return 'Space'
  if (event.key.length === 1 && /^[a-z]$/i.test(event.key)) return 'Key' + event.key.toUpperCase()
  if (event.key.length === 1 && /^[0-9]$/.test(event.key)) return 'Digit' + event.key
  return event.key
}

// leave text typing untouched while still letting menu buttons & sliders navigate cleanly
function isEditableTarget(target: EventTarget | null): boolean {
  if (!target || typeof target !== 'object') return false
  const el = target as {tagName?: string; type?: string; isContentEditable?: boolean}
  if (el.isContentEditable) return true
  const tag = el.tagName?.toUpperCase()
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (tag === 'INPUT') return TEXT_INPUT_TYPES.has((el.type ?? 'text').toLowerCase())
  return false
}

function parseStageBool(value: any): boolean {
  if (typeof value === 'boolean') return value
  if (typeof value === 'number') return value !== 0 && !Number.isNaN(value)
  if (typeof value === 'string') {
    const trimmed = value.trim().toLowerCase()
    return trimmed !== '' && trimmed !== '0' && trimmed !== 'false'
  }
  return Boolean(value)
}

function sourceOwner(source: string): TapOwner | null {
  if (source.startsWith('key:')) return 'key'
  if (!source.startsWith('pad:')) return null
  const rest = source.slice(4)
  const sep = rest.indexOf(':')
  const index = Number(sep >= 0 ? rest.slice(0, sep) : rest)
  return Number.isInteger(index) && index >= 0 ? `pad:${index}` : null
}

function matchesOwner(owner: TapOwner | null, target: TapOwner | 'pad'): boolean {
  if (!owner) return false
  return target === 'pad' ? owner.startsWith('pad:') : owner === target
}

function tapHasOwner(tap: TrackedTap, target: TapOwner | 'pad'): boolean {
  if (tap.waitingBoost && matchesOwner(tap.waitingBoost.pad, target)) return true
  if (tap.shared && Object.values(tap.shared).some(owners => owners.some(owner => matchesOwner(owner, target)))) return true
  if (tap.promotion && matchesOwner(tap.promotion.bridge, target)) return true
  if (tap.directions?.some(dir => dir.owners.some(owner => matchesOwner(owner, target)))) return true
  if (tap.promotion?.directions.some(dir => dir.owners.some(owner => matchesOwner(owner, target)))) return true
  if (tap.chord) {
    return matchesOwner(tap.chord.jump, target)
      || matchesOwner(tap.chord.boost, target)
      || matchesOwner(tap.down, target)
  }
  return matchesOwner(tap.jump, target)
    || matchesOwner(tap.boost, target)
    || matchesOwner(tap.down, target)
}

function tapHasOtherOwner(tap: TrackedTap, target: TapOwner | 'pad'): boolean {
  const other = (owner: TapOwner | null) => owner !== null && !matchesOwner(owner, target)
  if (tap.chord) return other(tap.chord.jump) || other(tap.chord.boost) || other(tap.down)
  return other(tap.jump) || other(tap.boost) || other(tap.down)
}

function handoffTapSlot(
  tap: TrackedTap,
  key: QueuedVmKey,
  target: TapOwner | 'pad',
  survivor: TapOwner,
): void {
  if (key === 'ArrowDown') {
    if (matchesOwner(tap.down, target)) tap.down = survivor
    return
  }
  if (tap.chord) {
    if (key === 'z' && matchesOwner(tap.chord.jump, target)) tap.chord.jump = survivor
    if (key === 'x' && matchesOwner(tap.chord.boost, target)) tap.chord.boost = survivor
    const promotion = tap.promotion
    if (promotion && matchesOwner(promotion.bridge, target)) {
      const first = promotion.action === 'boost' ? 'jump' : 'boost'
      // returning to the original key can't undo its release between the two samples
      if (key === (first === 'jump' ? 'z' : 'x') && survivor !== tap.chord[first]) promotion.bridge = survivor
    }
    return
  }
  if (key === 'z' && matchesOwner(tap.jump, target)) tap.jump = survivor
  if (key === 'x' && matchesOwner(tap.boost, target)) tap.boost = survivor
}

// a pad swap extends a sampled press. either pad's queued edge survives loss of the other
function shareTapSlot(tap: TrackedTap, key: QueuedVmKey, survivor: TapOwner): void {
  const buttons = tap.chord ?? tap
  const first = tap.promotion?.action === 'boost' ? 'z' : 'x'
  const bridge = key === first ? tap.promotion?.bridge : null
  const owner = bridge ?? (key === 'ArrowDown' ? tap.down : key === 'z' ? buttons.jump : buttons.boost)
  if (owner && owner !== 'key' && owner !== survivor && survivor !== 'key') {
    const shared = tap.shared ??= {}
    const owners = shared[key] ??= []
    if (!owners.includes(owner)) owners.push(owner)
  }
  handoffTapSlot(tap, key, 'pad', survivor)
}

interface TapCandidate {
  list: TrackedTap[]
  tail: TrackedTap | null
  keys: QueuedVmKey[]
}

function countTrackedTaps(list: TrackedTap[], offset = 0): TapCounts {
  let jump = 0
  let boost = 0
  let down = 0
  let pair = 0
  for (let i = offset; i < list.length; i++) {
    const tap = list[i]
    if (tap.chord) pair++
    else {
      if (tap.jump) jump++
      if (tap.boost) boost++
    }
    if (tap.down) down++
  }
  return {jump, boost, down, pair}
}

function matchTapCandidate(
  list: TrackedTap[],
  rows: VmTapRow[] | null,
  targetCounts: TapCounts,
): TrackedTap[] | null {
  if (rows !== null) {
    if (list.length < rows.length) return null
    const offset = list.length - rows.length
    for (let i = 0; i < rows.length; i++) {
      const tap = list[offset + i]
      const row = rows[i]
      if (row.chord) {
        if (!tap.chord || Boolean(tap.down) !== row.down) return null
      } else if (tap.chord || Boolean(tap.jump) !== row.jump || Boolean(tap.boost) !== row.boost || Boolean(tap.down) !== row.down) {
        return null
      }
    }
    return list.slice(offset)
  }
  for (let offset = 0; offset <= list.length; offset++) {
    const counts = countTrackedTaps(list, offset)
    if (counts.jump === targetCounts.jump && counts.boost === targetCounts.boost
      && counts.down === targetCounts.down && counts.pair === targetCounts.pair) {
      return list.slice(offset)
    }
  }
  return null
}

// enumerate the possible sampler outcomes (promote, append chord, append ordinary, or no-op) for one rising-edge batch
function buildTapCandidates(
  risen: Partial<Record<QueuedVmKey, TapOwner>>,
  tracked: TrackedTap[],
  keyStates: Record<QueuedVmKey, QueuedKeyState>,
  lastTailWaiting: boolean,
  frame: number,
): TapCandidate[] {
  const candidates: TapCandidate[] = []
  if (!risen.z && !risen.x && !risen.ArrowDown) {
    return [{list: [...tracked], tail: null, keys: []}]
  }
  if (lastTailWaiting && tracked.length > 0) {
    const prevTail = tracked[tracked.length - 1]
    if (!prevTail.chord && ((prevTail.jump && risen.x) || (prevTail.boost && risen.z))) {
      const jumpOwner = prevTail.jump ?? risen.z ?? keyStates.z.holdOwner
      const boostOwner = prevTail.boost ?? risen.x ?? keyStates.x.holdOwner
      if (jumpOwner && boostOwner) {
        const held = prevTail.jump ? keyStates.z.holdOwner : keyStates.x.holdOwner
        const promoted: TrackedTap = {
          position: prevTail.position,
          directions: prevTail.directions,
          shared: prevTail.shared,
          boostWithoutDown: prevTail.boostWithoutDown,
          promotion: {
            action: prevTail.jump ? 'boost' : 'jump', directions: [], newDown: !!risen.ArrowDown,
            position: {frame, depth: tracked.length},
            bridge: held === (prevTail.jump ?? prevTail.boost) ? null : held,
          },
          jump: null,
          boost: null,
          down: prevTail.down ?? risen.ArrowDown ?? null,
          chord: {jump: jumpOwner, boost: boostOwner},
        }
        const keys: QueuedVmKey[] = ['z', 'x']
        if (risen.ArrowDown || keyStates.ArrowDown.activeTap === prevTail) keys.push('ArrowDown')
        candidates.push({list: [...tracked.slice(0, -1), promoted], tail: promoted, keys})
      }
    }
  }
  // the sampler can promote the waiting tail at capacity, but cannot append a ninth row
  if (tracked.length >= MAX_QUEUED_TAPS) {
    candidates.push({list: tracked, tail: null, keys: []})
    return candidates
  }
  // a lone x can promote a waiting jump, but only a fresh jump can append a new pair
  if (risen.z) {
    const jumpOwner = risen.z
    const boostOwner = risen.x ?? keyStates.x.holdOwner
    if (jumpOwner && boostOwner) {
      const chordRow: TrackedTap = {
        jump: null,
        boost: null,
        down: risen.ArrowDown ?? null,
        chord: {jump: jumpOwner, boost: boostOwner},
      }
      if (!risen.x && boostOwner !== 'key') chordRow.waitingBoost = {pad: boostOwner}
      const keys: QueuedVmKey[] = risen.ArrowDown ? ['z', 'x', 'ArrowDown'] : ['z', 'x']
      candidates.push({list: [...tracked, chordRow], tail: chordRow, keys})
    }
  }
  const jumpRisen = risen.z ?? null
  const boostRisen = risen.x ?? null
  const downRisen = risen.ArrowDown ?? null
  if (jumpRisen || boostRisen || downRisen) {
    const ordRow: TrackedTap = {jump: jumpRisen, boost: boostRisen, down: downRisen, chord: null}
    const keys: QueuedVmKey[] = []
    if (jumpRisen) keys.push('z')
    if (boostRisen) keys.push('x')
    if (downRisen) keys.push('ArrowDown')
    candidates.push({list: [...tracked, ordRow], tail: ordRow, keys})
  }
  if (boostRisen && (jumpRisen || downRisen)) {
    const noBoostRow: TrackedTap = {jump: jumpRisen, boost: null, down: downRisen, chord: null}
    const keys: QueuedVmKey[] = []
    if (jumpRisen) keys.push('z')
    if (downRisen) keys.push('ArrowDown')
    candidates.push({list: [...tracked, noBoostRow], tail: noBoostRow, keys})
  }
  candidates.push({list: [...tracked], tail: null, keys: []})
  return candidates
}

// strip target's slots from one queued row in place, demoting cross-device chords to the surviving half
function pruneTapRow(
  row: any[],
  tap: TrackedTap,
  target: TapOwner | 'pad',
  canDemoteBoost: boolean,
): void {
  if (tap.chord) {
    const cancelJump = matchesOwner(tap.chord.jump, target)
    const cancelBoost = matchesOwner(tap.chord.boost, target)
    if (cancelJump || cancelBoost) {
      row[8] = 0
      row[0] = !cancelJump ? 1 : 0
      // the sampler saved steering eligibility when boost rose, in either chord order
      row[1] = cancelJump && !cancelBoost && canDemoteBoost ? 1 : 0
      if (!row[1]) row[2] = 0
      tap.jump = !cancelJump ? tap.chord.jump : null
      tap.boost = cancelJump && !cancelBoost && canDemoteBoost ? tap.chord.boost : null
      tap.chord = null
    }
  } else {
    if (matchesOwner(tap.jump, target)) {
      row[0] = 0
      tap.jump = null
    }
    if (matchesOwner(tap.boost, target)) {
      row[1] = 0
      row[2] = 0
      tap.boost = null
    }
  }
  // a demoted action restores directions from the frame that queued its half of the chord
  for (const snapshot of [tap.directions, tap.promotion?.directions]) {
    snapshot?.forEach((dir, index) => {
      dir.owners = dir.owners.filter(owner => !matchesOwner(owner, target))
      if (snapshot === tap.directions) row[3 + index] = Number(dir.owners.length > 0)
    })
  }
  if (matchesOwner(tap.down, target)) {
    row[7] = 0
    tap.down = null
  }
  if (tap.boost && !row[6] && !row[7] && tap.boostWithoutDown) row[2] = 1
}

// finding a variable by name walks thousands of them, so each one found is kept & read live
// * misses and replaced stage targets aren't kept, since the project loads or swaps after controls are made
function createStageLookup(vm: any): {
  get: (name: string, type?: '' | 'list') => StageVar | null
  stage: () => any
} {
  let currentStage: any = null
  const found = new Map<string, StageVar>()
  const resolveStage = () => {
    const getStage = vm?.runtime?.getTargetForStage
    const next = typeof getStage === 'function' ? getStage.call(vm.runtime) ?? null : null
    if (next !== currentStage) {
      currentStage = next
      found.clear()
    }
    return currentStage
  }
  return {
    stage: resolveStage,
    get(name, type = '') {
      const target = resolveStage()
      if (!target || typeof target !== 'object') return null
      const cacheKey = type ? type + ':' + name : name
      const cached = found.get(cacheKey)
      if (cached) return cached
      const lookup = target.lookupVariableByNameAndType
      if (typeof lookup !== 'function') return null
      const variable = lookup.call(target, name, type)
      if (variable && typeof variable === 'object') {
        found.set(cacheKey, variable)
        return variable
      }
      return null
    },
  }
}

// map a keyboard press to a menu navigation command when the shell menu is active
export function menuCommandForKey(code: string, shiftKey: boolean, settings: ControlSettings): MenuCommand | null {
  if (code === 'Tab') return shiftKey ? 'tabPrev' : 'tabNext'
  if (code === 'BracketLeft' || code === 'PageUp') return 'tabPrev'
  if (code === 'BracketRight' || code === 'PageDown') return 'tabNext'
  if (code === 'Enter') return 'accept'
  if (code === 'Escape') return 'back'
  if (code === settings.keyUp) return 'up'
  if (code === settings.keyDown) return 'down'
  if (code === settings.keyLeft) return 'left'
  if (code === settings.keyRight) return 'right'
  if (code === settings.keyJump) return 'accept'
  if (code === settings.keyBoost) return 'back'
  if (code === settings.keyPause) return 'pause'
  if (code === 'ArrowUp' || code === 'KeyW') return 'up'
  if (code === 'ArrowDown' || code === 'KeyS') return 'down'
  if (code === 'ArrowLeft' || code === 'KeyA') return 'left'
  if (code === 'ArrowRight' || code === 'KeyD') return 'right'
  if (code === 'Space' || code === 'KeyZ') return 'accept'
  if (code === 'Backspace' || code === 'KeyX') return 'back'
  if (code === 'KeyR') return 'restart'
  if (code === 'KeyQ') return 'quit'
  return null
}

function boundGameplayVmKey(code: string, settings: ControlSettings): string | null {
  for (const [field, vmKey] of KEY_TO_VM) {
    if (settings[field] === code) return vmKey
  }
  return null
}

// route non-menu keyboard events for gameplay, native code entry & native pause screens
export function resolveGameplayKey(
  code: string,
  settings: ControlSettings,
  mode: string,
  over: boolean,
): GameplayKeyAction | null {
  if (mode === 'code') {
    if (code === 'Escape') return {kind: 'vm', key: 'x'}
    const bound = boundGameplayVmKey(code, settings)
    if (bound) return {kind: 'vm', key: bound}
    const nativeKey = NATIVE_CODE_KEYS[code]
    return nativeKey ? {kind: 'vm', key: nativeKey} : null
  }
  if (NATIVE_MENU_MODES.has(mode)) {
    if (code === 'Enter') return {kind: 'vm', key: 'Enter'}
    const bound = boundGameplayVmKey(code, settings)
    if (bound) return {kind: 'vm', key: bound}
    if (code === settings.keyPause) return {kind: 'vm', key: 'Enter'}
    const nativeKey = NATIVE_MENU_KEYS[code]
    return nativeKey ? {kind: 'vm', key: nativeKey} : null
  }
  const bound = boundGameplayVmKey(code, settings)
  if (bound) return {kind: 'vm', key: bound}
  if (over) {
    if (code === 'Enter' || code === settings.keyPause) return {kind: 'vm', key: 'Enter'}
    if (code === 'Space') return {kind: 'vm', key: ' '}
    if (code === 'KeyZ') return {kind: 'vm', key: 'z'}
    if (code === 'KeyX') return {kind: 'vm', key: 'x'}
  } else if (code === settings.keyPause || code === 'Escape' || code === 'Enter') {
    return {kind: 'pause'}
  }
  if (code === 'KeyM') return {kind: 'vm', key: 'm'}
  if (code === 'Space') return {kind: 'vm', key: ' '}
  if (mode === 'clear' && code === 'KeyQ') return {kind: 'vm', key: 'q'}
  if (SCRATCH_GAMEPLAY_CODES.has(code)) return {kind: 'block'}
  return null
}

// an event and its poll can disagree on whether the controller name is available
function compatiblePadId(a: string, b: string): boolean {
  return !a || !b || a === b
}

function listConnectedGamepads(): Gamepad[] {
  if (typeof navigator === 'undefined' || typeof navigator.getGamepads !== 'function') return []
  const raw = navigator.getGamepads()
  if (!raw) return []
  const pads: Gamepad[] = []
  for (let i = 0; i < raw.length; i++) {
    const pad = raw[i]
    if (pad && pad.connected && typeof pad.index === 'number' && Number.isInteger(pad.index)) pads.push(pad)
  }
  return pads
}

function triggerGamepadRumble(pad: Gamepad): void {
  try {
    const anyPad = pad as any
    const actuator = anyPad.vibrationActuator
    if (actuator && typeof actuator.playEffect === 'function') {
      const result = actuator.playEffect(actuator.type || 'dual-rumble', {
        startDelay: 0,
        duration: RUMBLE_DURATION_MS,
        weakMagnitude: 0.45,
        strongMagnitude: 0.7,
      })
      result?.catch?.(() => {})
      return
    }
    const haptic = anyPad.hapticActuators?.[0]
    if (haptic && typeof haptic.pulse === 'function') {
      haptic.pulse(0.6, RUMBLE_DURATION_MS)?.catch?.(() => {})
    }
  } catch {
    // ignore browsers or controllers that reject haptics
  }
}

function isElementHidden(el: Element | null): boolean {
  return Boolean(el && ((el as Element & {hidden?: boolean}).hidden
    || (typeof el.hasAttribute === 'function' && el.hasAttribute('hidden'))))
}

function queryMenu(selector: string): Element | null {
  if (typeof document === 'undefined') return null
  if (typeof document.querySelector === 'function') {
    const match = document.querySelector(selector ? '#menu:not([hidden]) ' + selector : '#menu:not([hidden])')
    if (match) return match
  }
  if (typeof document.getElementById === 'function') {
    const menu = document.getElementById('menu')
    if (!menu || isElementHidden(menu)) return null
    if (!selector) return menu
    return typeof menu.querySelector === 'function' ? menu.querySelector(selector) : null
  }
  return null
}

// inspect the visible shell page so ignored menu buttons cannot monopolize pad selection
function readShellMenuState(): ShellMenuState {
  if (queryMenu('.op')) {
    const picked = queryMenu('.op-row.picked')
    const horizontal = !picked || (typeof picked.querySelector === 'function'
      && Boolean(picked.querySelector('.op-arrow') || picked.querySelector('[aria-expanded]')))
    return {screen: 'options', vertical: true, horizontal, accept: true, back: true, tabs: true, pause: true}
  }
  if (queryMenu('.credits')) {
    return {screen: 'credits', vertical: true, horizontal: false, accept: true, back: true, tabs: true, pause: true}
  }
  if (queryMenu('.mm-page-title')) {
    return {screen: 'title', vertical: true, horizontal: true, accept: true, back: false, tabs: false, pause: true}
  }
  const acts = queryMenu('.mm-page-acts')
  if (acts) {
    const active = typeof acts.querySelector === 'function'
      ? acts.querySelector('.mm-act.is-active, .mm-act[aria-current="true"], .mm-zone .mm-item.is-active, .mm-zone .mm-item[aria-current="true"]')
      : null
    const row = active && typeof active.closest === 'function'
      ? active.closest('.mm-zone') ?? active.parentElement
      : active?.parentElement ?? null
    const choices = row && typeof row.querySelectorAll === 'function'
      ? row.querySelectorAll('.mm-act, .mm-item').length : 0
    const rows = typeof acts.querySelectorAll === 'function'
      ? acts.querySelectorAll('.mm-zone').length : 0
    const vertical = rows !== 1
    return {screen: 'acts', vertical, horizontal: choices !== 1, accept: true, back: true, tabs: vertical, pause: true}
  }
  const characters = queryMenu('.mm-page-characters')
  if (characters) {
    const active = !isElementHidden(queryMenu('.mm-back'))
    const cards = typeof characters.querySelectorAll === 'function'
      ? characters.querySelectorAll('.mm-character').length : 0
    const movable = active && cards !== 1
    return {screen: 'characters', vertical: movable, horizontal: movable, accept: active, back: active, tabs: false, pause: active}
  }
  if (queryMenu('.mm-page-loading')) {
    const retry = Boolean(queryMenu('.mm-item'))
    const back = !isElementHidden(queryMenu('.mm-back'))
    return {screen: 'loading', vertical: false, horizontal: false, accept: retry, back, tabs: false, pause: retry}
  }
  if (queryMenu('.mm-page-pause')) {
    return {screen: 'pause', vertical: true, horizontal: true, accept: true, back: true, tabs: false, pause: true}
  }
  if (queryMenu('.mm-page-confirm')) {
    return {screen: 'confirm', vertical: true, horizontal: true, accept: true, back: true, tabs: false, pause: true}
  }
  return DEFAULT_SHELL_MENU
}

// match engine/game.py, engine/session/progress.py & engine/session/endings.py screen handlers
function isPadActiveForNativeMode(mode: string, over: boolean, flags: NativePadFlags): boolean {
  const {dirs, confirmDown, backDown, pauseDown, nativeEnter} = flags
  const vertical = dirs.up || dirs.down
  const horizontal = dirs.left || dirs.right
  if (over) return confirmDown || backDown || nativeEnter
  switch (mode) {
    case 'clear': return confirmDown
    case 'ending': return confirmDown || nativeEnter
    case 'controls': return confirmDown || backDown || nativeEnter
    case 'code': return vertical || horizontal || confirmDown || backDown
    case 'code_character': return horizontal || confirmDown || backDown
    case 'title': return vertical || horizontal || confirmDown
    case 'acts': return vertical || horizontal || confirmDown || backDown
    case 'pause': return vertical || confirmDown || nativeEnter
    case 'options': return vertical || horizontal || backDown || nativeEnter
    default: return vertical || horizontal || confirmDown || backDown || pauseDown
  }
}

export function createControls(vm: any, hooks: ControlHooks): Controls {
  const settings: ControlSettings = {...DEFAULT_SETTINGS}
  // refcount each vm key by input source so keyboard & gamepad never cancel each other mid-hold
  const vmSources = new Map<string, Set<string>>()
  const trackedTaps: TrackedTap[] = []
  const keyStates: Record<QueuedVmKey, QueuedKeyState> = {
    z: {holdOwner: null, pendingOwner: null, lastRaw: false, activeTap: null},
    x: {holdOwner: null, pendingOwner: null, lastRaw: false, activeTap: null},
    ArrowDown: {holdOwner: null, pendingOwner: null, lastRaw: false, activeTap: null},
  }
  const heldKeyCodes = new Set<string>()
  const suppressedCodes = new Set<string>()
  const livePads = new Map<number, LivePad>()
  const pendingDisconnects = new Map<number, PendingDisconnect[]>()
  const retiredPolls = new WeakSet<Gamepad>()
  // browsers can supply a fresh object on every poll before the first named connection
  const blankPolls = new WeakMap<Gamepad, PadPolls>()
  const namedPolls = new WeakMap<Gamepad, PadPolls>()
  const blockedByDisconnect = new Map<number, string>()
  const suppressedPadInputs = new Map<number, PadHolds>()
  const padMenuDown = new Set<MenuCommand>()
  const padMenuRepeatAt = new Map<MenuCommand, number>()

  let activePadIndex: number | null = null
  let padPausePrev = false
  let lastDevice: InputDevice | null = null
  let wasInMenu = Boolean(hooks.inMenu())
  let lastShellState: ShellMenuState | null = null
  let blurred = typeof document !== 'undefined' && (document.hidden || document.hasFocus?.() === false)
  let disposed = false
  let rafId = 0
  let pendingRebind: PendingRebind | null = null
  let lastTapStage: any = null
  let lastSampleFrame: number | null = null
  let cancelPending = false
  let lastTailWaiting = false
  let droppedChord = false
  let droppedBoostFrame: number | null = null
  let droppedTick = 0
  let replacementPair: ReplacementTap | undefined
  // a disabled boost waits one sample for jump without a row to hold its previous pad owners
  let waitingBoostPads: TapOwner[] = []

  const threshold = (): number => clampDeadZone(settings.deadZone) / 100
  const stageLookup = createStageLookup(vm)
  const lookupStageVar = (name: string, type: '' | 'list' = ''): StageVar | null => stageLookup.get(name, type)
  const readStageVar = (name: string): any => lookupStageVar(name)?.value
  const writeStageVar = (name: string, value: any): void => {
    const variable = lookupStageVar(name)
    if (variable) variable.value = value
  }

  function readVmMode(): string {
    const mode = readStageVar('mode')
    // zone entry briefly initializes the native title while carrying held gameplay keys
    if (mode === 'title' && readStageBool('s3k_zone_carry')) return 'play'
    return typeof mode === 'string' ? mode : 'play'
  }

  function isOverActive(): boolean {
    const value = readStageVar('s3k_over')
    return (typeof value === 'number' || typeof value === 'string' || typeof value === 'boolean') && Number(value) > 0
  }

  function readStageBool(name: string): boolean | null {
    const variable = lookupStageVar(name)
    if (!variable || variable.value === undefined || variable.value === null) return null
    return parseStageBool(variable.value)
  }

  function readStageNumber(name: string): number | null {
    const variable = lookupStageVar(name)
    if (!variable || variable.value === undefined || variable.value === null) return null
    const {value} = variable
    if (typeof value === 'boolean') return value ? 1 : 0
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : 0
  }

  // a shared keyboard edge survives every pad disconnect, regardless of press order
  function sourceForHold(vmKey: string): TapOwner | null {
    const sources = vmSources.get(vmKey)
    if (!sources) return null
    let pad: TapOwner | null = null
    for (const source of sources) {
      const owner = sourceOwner(source)
      if (owner === 'key') return owner
      pad ??= owner
    }
    return pad
  }

  function hasSourcesMatching(target: TapOwner | 'pad'): boolean {
    for (const sources of vmSources.values()) {
      for (const source of sources) {
        if (matchesOwner(sourceOwner(source), target)) return true
      }
    }
    return false
  }

  function resetTapOwnership(pendingCancel: boolean, preserveHeld = false): void {
    trackedTaps.length = 0
    waitingBoostPads = []
    lastTailWaiting = false
    droppedChord = false
    droppedBoostFrame = null
    replacementPair = undefined
    for (const pad of livePads.values()) pad.jumpSince = pad.boostSince = pad.downSince = undefined
    cancelPending = pendingCancel
    for (const key of QUEUED_VM_KEYS) {
      const held = preserveHeld && vmSources.has(key)
      keyStates[key].holdOwner = held ? sourceForHold(key) : null
      keyStates[key].sampledHold = held ? vmSources.get(key) : undefined
      keyStates[key].pendingOwner = null
      keyStates[key].lastRaw = held
      keyStates[key].dropped = false
      keyStates[key].activeTap = null
    }
  }

  function readVmTapRows(): VmTapRow[] | null {
    const tapsList = lookupStageVar('s3k_input_taps', 'list')
    if (!tapsList || !Array.isArray(tapsList.value)) return null
    const rawValues = tapsList.value as any[]
    const count = Math.floor(rawValues.length / TAP_ROW_WIDTH)
    const rows: VmTapRow[] = []
    for (let i = 0; i < count; i++) {
      const base = i * TAP_ROW_WIDTH
      const chord = parseStageBool(rawValues[base + 8])
      rows.push({
        jump: !chord && parseStageBool(rawValues[base]),
        boost: !chord && parseStageBool(rawValues[base + 1]),
        down: parseStageBool(rawValues[base + 7]),
        chord,
      })
    }
    return rows
  }

  function fallbackTrackedTaps(rows: VmTapRow[] | null, counts: TapCounts): TrackedTap[] {
    const fallbackOwner = (key: QueuedVmKey): TapOwner | null => keyStates[key].holdOwner ?? sourceForHold(key)
    const zOwner = fallbackOwner('z')
    const xOwner = fallbackOwner('x')
    const dOwner = fallbackOwner('ArrowDown')
    if (rows !== null) {
      return rows.map(row => ({
        jump: row.jump ? zOwner : null,
        boost: row.boost ? xOwner : null,
        down: row.down ? dOwner : null,
        chord: row.chord && zOwner && xOwner ? {jump: zOwner, boost: xOwner} : null,
      }))
    }
    const rebuilt: TrackedTap[] = []
    for (let i = 0; i < counts.pair; i++) {
      rebuilt.push({jump: null, boost: null, down: null, chord: zOwner && xOwner ? {jump: zOwner, boost: xOwner} : null})
    }
    for (let i = 0; i < counts.jump; i++) rebuilt.push({jump: zOwner, boost: null, down: null, chord: null})
    for (let i = 0; i < counts.boost; i++) rebuilt.push({jump: null, boost: xOwner, down: null, chord: null})
    for (let i = 0; i < counts.down; i++) rebuilt.push({jump: null, boost: null, down: dOwner, chord: null})
    return rebuilt
  }

  // reconcile shadow tap ownership w/ the vm's live sampler queue before any key transition or cancel check
  function syncTapState(): boolean {
    const stage = stageLookup.stage()
    if (stage !== lastTapStage) {
      lastTapStage = stage
      resetTapOwnership(false)
    }
    const cancelVal = readStageNumber('s3k_input_cancel')
    if (cancelVal === null) return false
    if (cancelVal) {
      droppedChord = false
      replacementPair = undefined
      waitingBoostPads = []
      for (const key of QUEUED_VM_KEYS) keyStates[key].dropped = false
    }
    if (cancelVal >= 2) {
      if (!cancelPending) {
        cancelPending = true
        trackedTaps.length = 0
        lastTailWaiting = false
        for (const key of QUEUED_VM_KEYS) {
          keyStates[key].lastRaw = false
          keyStates[key].activeTap = null
        }
      }
      return true
    }
    if (cancelVal === 1) {
      trackedTaps.length = 0
      lastTailWaiting = false
      for (const key of QUEUED_VM_KEYS) keyStates[key].activeTap = null
      return true
    }
    cancelPending = false

    // hfr_clock advances immediately before input_sample, including on frames with no physics tick
    const frame = readStageNumber('hfr_frame')
    if (frame !== null && lastSampleFrame !== null && frame < lastSampleFrame) {
      resetTapOwnership(false, true)
    }
    const raw = QUEUED_VM_KEYS.map(key => readStageBool(QUEUED_VM_FIELDS[key].raw) === true)
    const sampled = frame !== lastSampleFrame || QUEUED_VM_KEYS.some((key, i) => raw[i] !== keyStates[key].lastRaw)
    const priorFrame = lastSampleFrame
    lastSampleFrame = frame
    // every source change syncs first. after idle frames a new raw edge belongs to the first unseen sample
    const sampleFrame = priorFrame !== null && frame !== null && frame > priorFrame ? priorFrame + 1 : frame
    const risen: Partial<Record<QueuedVmKey, TapOwner>> = {}
    const priorJumpOwner = keyStates.z.holdOwner
    for (const [index, key] of QUEUED_VM_KEYS.entries()) {
      const state = keyStates[key]
      const rawNow = raw[index]
      if (sampled) state.sampledHold = rawNow ? vmSources.get(key) : undefined
      if (!state.lastRaw && rawNow) {
        const owner = sourceForHold(key) ?? state.pendingOwner ?? state.holdOwner
        if (owner) {
          state.holdOwner = owner
          risen[key] = owner
        }
        state.pendingOwner = null
      } else if (rawNow && sampled && state.dropped && state.holdOwner === 'key') {
        // the dropped edge stays spent, but a pad can be the last source still holding it
        state.holdOwner = sourceForHold(key) ?? state.holdOwner
      } else if (rawNow && sampled && !state.dropped) {
        // a new sampled owner can take over a pad edge, but never replace a keyboard edge
        const owner = sourceForHold(key)
        if (owner && state.activeTap) shareTapSlot(state.activeTap, key, owner)
        if (owner) state.holdOwner = owner
      } else if (!rawNow) {
        state.dropped = false
        state.activeTap = null
        if (!vmSources.has(key)) {
          state.holdOwner = null
          state.pendingOwner = null
        }
      }
      state.lastRaw = rawNow
    }

    const counts: TapCounts = {
      jump: Math.max(0, readStageNumber('s3k_jump_queued') ?? 0),
      boost: Math.max(0, readStageNumber('s3k_boost_queued') ?? 0),
      down: Math.max(0, readStageNumber('s3k_down_queued') ?? 0),
      pair: Math.max(0, readStageNumber('s3k_pair_queued') ?? 0),
    }
    const vmTapWait = readStageBool('s3k_tap_wait') === true
    const vmRows = readVmTapRows()
    const totalQueued = vmRows ? vmRows.length : (counts.jump + counts.boost + counts.down + counts.pair)
    // a tick can already have drained a row since the sampler ran out of room
    const depth = trackedTaps.length
    const full = depth === MAX_QUEUED_TAPS
    const promotion = trackedTaps.at(-1)?.promotion
    if (sampled && promotion?.bridge && priorFrame === promotion.position.frame && frame !== priorFrame &&
        sourceForHold('z') === 'key' && sourceForHold('x') === 'key') {
      promotion.repressed = {
        frame: promotion.position.frame + 1, depth, directions: snapshotDirections(),
        eligible: readStageBool('s3k_pair_ready') === true,
        steer: readStageBool('s3k_replacement_steer') === true,
        boostWithoutDown: readStageBool('s3k_boost_without_down') === true,
      }
    }
    // a disabled boost had no earlier row. without the pad the jump can pair on its next sample only
    const tail = trackedTaps.at(-1)
    if (sampled && tail?.waitingBoost && tail.position?.frame === priorFrame && frame !== priorFrame) {
      const paired = sourceForHold('z') === 'key' && sourceForHold('x') === 'key' &&
        readStageBool('s3k_pair_ready') === true
      tail.waitingBoost.paired = paired
      if (paired) tail.waitingBoost.down = risen.ArrowDown
    }
    // the next sample can replace jump even if the keyboard released boost in the meantime
    if (sampled && droppedChord && droppedBoostFrame !== null && priorFrame === droppedBoostFrame &&
        frame !== null && frame > priorFrame &&
        priorJumpOwner?.startsWith('pad:') &&
        (readStageNumber('s3k_char') !== 0 || readStageBool('hfr_allow_boost') === false)) {
      const pad = priorJumpOwner
      const owner = sourceForHold('z')
      const jump = owner === pad ? null : owner
      // remember the other pad's sampled edge even if it releases before the active pad
      const alternate = [...livePads].find(([index, live]) =>
        `pad:${index}` !== pad && live.jumpSince === priorFrame)
      const directions = snapshotDirections()
      let downEdge = risen.ArrowDown ?? null
      if (alternate && alternate[1].jumpDirections) {
        const {left, right, up, down} = alternate[1].jumpDirections
        if (alternate[1].downSince === priorFrame && downEdge !== 'key') downEdge = `pad:${alternate[0]}`
        for (const [index, held] of [left, right, up, down].entries()) {
          if (held) directions[index].owners.push(`pad:${alternate[0]}`)
        }
      }
      replacementPair = {
        pad, jump: jump ?? (alternate ? `pad:${alternate[0]}` : null), down: downEdge,
        frame: priorFrame + 1, depth, due: droppedTick + depth, directions, drainedAt: [],
        eligible: sourceForHold('x') === 'key' && readStageBool('s3k_replacement_ready') !== false,
      }
      if (jump) {
        keyStates.z.holdOwner = jump
        droppedChord = false
      }
    }
    const priorBoostPads = waitingBoostPads
    if (sampled) waitingBoostPads = []
    if (!keyStates.z.lastRaw || !keyStates.x.lastRaw) droppedChord = false
    else if (risen.z || risen.x) {
      // a later jump can fill the queue alone while the original boost is still spent
      droppedChord = full && !lastTailWaiting && !!risen.z && !keyStates.x.dropped &&
        readStageBool('s3k_jump_spent') === true && readStageBool('s3k_boost_spent') === true
      droppedBoostFrame = droppedChord && risen.x === 'key' ? frame : null
      if (droppedChord) droppedTick = readStageNumber('hfr_tick') ?? 0
    }
    const candidates = totalQueued ? buildTapCandidates(risen, trackedTaps, keyStates, lastTailWaiting, sampleFrame ?? 0) : []
    if (sampled) {
      for (const key of TAP_DIRECTIONS) {
        const owner = sourceForHold(key)
        if (owner) carryDirection(key, owner)
      }
    }
    let matched: TapCandidate | null = null
    let drained = totalQueued ? 0 : trackedTaps.length
    for (const candidate of candidates) {
      const next = matchTapCandidate(candidate.list, vmRows, counts)
      if (next !== null) {
        drained = candidate.list.length - next.length
        matched = {list: next, tail: candidate.tail, keys: candidate.keys}
        break
      }
    }
    // pad-only rows already drained before disconnect also shift the surviving jump's delivery tick
    if (replacementPair) {
      for (const tap of trackedTaps.slice(0, drained)) {
        if ((tap.position?.frame ?? 0) < replacementPair.frame && !tapHasOtherOwner(tap, replacementPair.pad) &&
            !tap.shared) {
          replacementPair.due--
          replacementPair.depth--
          if (frame !== null) replacementPair.drainedAt.push(frame)
        }
      }
    }
    if (matched) {
      trackedTaps.splice(0, trackedTaps.length, ...matched.list)
      if (matched.tail && trackedTaps.includes(matched.tail)) {
        if (sampleFrame !== null) matched.tail.position ??= {frame: sampleFrame, depth}
        if (priorBoostPads.length && risen.z && !risen.x && matched.tail.chord && !matched.tail.promotion) {
          matched.tail.shared = {x: priorBoostPads}
        }
        if (risen.x) matched.tail.boostWithoutDown = readStageBool('s3k_boost_without_down') === true
        for (const key of matched.keys) keyStates[key].activeTap = matched.tail
      }
    } else if (totalQueued) {
      trackedTaps.splice(0, trackedTaps.length, ...fallbackTrackedTaps(vmRows, counts))
    } else {
      trackedTaps.length = 0
    }
    // after delivery a continuous hold can still need its spent bit cleared at handoff
    if (replacementPair && (readStageNumber('hfr_tick') ?? 0) > (replacementPair.overflow?.due ?? replacementPair.due) &&
        (!replacementPair.jump || !keyStates.z.dropped || (keyStates.z.droppedAt !== replacementPair.frame - 1 &&
          keyStates.z.droppedAt !== replacementPair.overflow?.frame)) &&
        (!keyStates.x.dropped || keyStates.x.droppedAt !== replacementPair.frame - 1)) {
      replacementPair = undefined
    }
    function snapshotDirections() {
      return TAP_DIRECTIONS.map(key => {
        const owners: TapOwner[] = []
        const hold = vmSources.get(key)
        for (const source of hold ?? []) {
          const owner = sourceOwner(source)
          if (owner) owners.push(owner)
        }
        return {owners, hold}
      })
    }
    for (const tap of trackedTaps) {
      tap.directions ??= snapshotDirections()
      if (tap.promotion && !tap.promotion.directions.length) tap.promotion.directions = snapshotDirections()
    }
    for (const key of QUEUED_VM_KEYS) {
      const active = keyStates[key].activeTap
      if (active && !trackedTaps.includes(active)) keyStates[key].activeTap = null
    }
    lastTailWaiting = vmTapWait
    for (const key of ['z', 'x'] as const) {
      if (risen[key] || (droppedChord && risen.z)) {
        keyStates[key].dropped = full && !keyStates[key].activeTap && readStageBool(QUEUED_VM_FIELDS[key].spent!) === true
        keyStates[key].droppedAt = frame ?? undefined
      }
    }
    // the surviving pad's Down can take the last slot while its earlier Jump is still masked
    if (replacementPair && !replacementPair.overflow && frame !== null && keyStates.z.dropped &&
        risen.z && risen.z === replacementPair.jump && frame > replacementPair.frame &&
        tail?.down === risen.z && !tail.jump && !tail.chord && !tail.boost && tail.position &&
        (tail.position.frame === replacementPair.frame || tail.position.frame === replacementPair.exposedDownFrame)) {
      replacementPair.overflow = {
        frame, due: (readStageNumber('hfr_tick') ?? 0) - drained + depth,
        directions: snapshotDirections(), down: risen.ArrowDown ?? null,
      }
    }
    return true
  }

  // cancel=1 preserves already-consumed holds; 2 clears before reading so unsampled or queued presses still fire
  function needsPreserveCancel(): boolean {
    for (const key of QUEUED_VM_KEYS) {
      if (!vmSources.has(key)) continue
      const fields = QUEUED_VM_FIELDS[key]
      if (readStageBool(fields.raw) === false) continue
      if (fields.spent && readStageBool(fields.spent) === true) return true
      const active = keyStates[key].activeTap
      if (active && trackedTaps.includes(active)) continue
      return true
    }
    return false
  }

  function requestInputCancel(value: 1 | 2): void {
    const cancel = lookupStageVar('s3k_input_cancel')
    if (cancel && (Number(cancel.value) || 0) < value) cancel.value = value
  }

  // split a promoted pair back into its two display frames, including the original down edge
  function splitPromotion(tap: TrackedTap, row: any[], target: TapOwner | 'pad', canDemoteBoost: boolean) {
    const {chord, promotion} = tap
    if (!chord || !promotion || !(matchesOwner(promotion.bridge, target) ||
      matchesOwner(chord.jump, target) || matchesOwner(chord.boost, target))) return null
    const first = promotion.action === 'boost' ? 'jump' : 'boost'
    const repressed = matchesOwner(promotion.bridge, target) ? promotion.repressed : undefined
    const earlier: TrackedTap = {
      position: tap.position,
      shared: tap.shared,
      jump: first === 'jump' ? chord.jump : null,
      boost: first === 'boost' ? chord.boost : null,
      boostWithoutDown: tap.boostWithoutDown, directions: tap.directions,
      down: promotion.newDown ? null : tap.down, chord: null,
    }
    const original = [Number(!!earlier.jump), Number(!!earlier.boost), earlier.boost ? row[2] : 0,
      0, 0, 0, 0, Number(!!earlier.down), 0]
    const key = first === 'jump' ? 'z' : 'x'
    const state = keyStates[key]
    if (state.activeTap === tap && !repressed) {
      state.activeTap = earlier
      if (matchesOwner(promotion.bridge, target) && sourceForHold(key) === 'key') {
        // the keyboard released this button before promotion. sample its new press separately
        state.lastRaw = false
        state.activeTap = null
        writeStageVar(QUEUED_VM_FIELDS[key].raw, 0)
        writeStageVar(QUEUED_VM_FIELDS[key].spent!, 0)
      }
    }
    if (!promotion.newDown) {
      if (keyStates.ArrowDown.activeTap === tap) keyStates.ArrowDown.activeTap = earlier
      tap.down = null
      row[7] = 0
    }
    if (!repressed && (promotion.action === 'jump' || canDemoteBoost)) tap[promotion.action] = chord[promotion.action]
    tap.chord = repressed ? {jump: 'key', boost: 'key'} : null
    tap.position = promotion.position
    tap.promotion = undefined
    tap.directions = promotion.directions
    row[0] = Number(!!tap.jump)
    row[1] = Number(!!tap.boost)
    if (!tap.boost && !tap.chord) row[2] = 0
    row[8] = Number(!!tap.chord)
    return {earlier, original, repressed}
  }

  // remove only target's queued tap slots from s3k_input_taps so surviving keyboard or second-pad inputs stay intact
  function surgicallyCancelOwner(tapsList: StageVar, target: TapOwner | 'pad'): void {
    const rawValues = tapsList.value as any[]
    const rowCount = Math.floor(rawValues.length / TAP_ROW_WIDTH)
    let waitingTail = trackedTaps.at(-1)
    // capture slot ownership before pruning changes the rows in place
    const removedKeys = QUEUED_VM_KEYS.filter(key => {
      const tap = keyStates[key].activeTap
      if (!tap) return false
      const buttons = tap.chord ?? tap
      const owner = key === 'ArrowDown' ? tap.down : key === 'z' ? buttons.jump : buttons.boost
      return matchesOwner(owner, target)
    })
    let clearedCurrentJumpChord = false
    let clearedCurrentBoostChord = false

    const nextRaw: any[] = []
    const nextTracked: TrackedTap[] = []
    const canDemoteBoost = (readStageNumber('s3k_char') ?? 0) === 0 &&
      (readStageNumber('s3k_zone_index') === 14 || readStageBool('hfr_allow_boost') !== false)
    const replacement = replacementPair
    const replacing = replacement && matchesOwner(replacement.pad, target)
    if (droppedChord && !canDemoteBoost && matchesOwner(keyStates.z.holdOwner, target) &&
        !matchesOwner(keyStates.x.holdOwner, target)) {
      if (!(replacing && replacement.jump && replacement.eligible)) {
        writeStageVar('s3k_boost_spent', 0)
        writeStageVar('s3k_boost_wait', Number(!!readStageBool('s3k_boost_fresh')))
        keyStates.x.dropped = false
      }
      droppedChord = false
    }

    // replay the masked jump at its sample position. down on that frame shares the delivery tick
    let inserted = false
    function restoreReplacement(i: number, tap?: TrackedTap, row?: any[]) {
      if (!replacement || inserted || (tap && (tap.position?.frame ?? 0) < replacement.frame)) return
      inserted = true
      replacement.depth += nextTracked.length - i
      replacement.due += nextTracked.length - i
      if (!matchesOwner(replacement.pad, target)) return
      replacementPair = undefined
      const {jump, depth, eligible, frame, directions} = replacement
      // the original pad may have released jump before the replacement pad was cancelled
      if ((!jump || !eligible) && keyStates.x.dropped && keyStates.x.droppedAt === frame - 1 && keyStates.x.holdOwner === 'key') {
        keyStates.x.dropped = false
        writeStageVar('s3k_boost_spent', 0)
      }
      if (!jump && !replacement.down) return
      const full = depth >= MAX_QUEUED_TAPS
      const same = tap && row && tap.position?.frame === frame
      // a paid pad-only row can move the estimate ahead of a Down still in the live queue
      const delivered = !same && (readStageNumber('hfr_tick') ?? 0) > replacement.due
      const edge: TrackedTap = same ? tap : {
        position: {frame, depth}, jump: null, boost: null, down: replacement.down, chord: null, directions,
      }
      const values = same ? row : Array(TAP_ROW_WIDTH).fill(0)
      if (same) {
        edge.directions = directions
        edge.down = replacement.down
      }
      values[7] = Number(!!edge.down)
      // the surviving pad's continuous down already has an edge in this row
      const heldDown = vmSources.get('ArrowDown')
      if (edge.down && activePadIndex !== null && heldDown?.has('pad:' + activePadIndex + ':down') &&
          livePads.get(activePadIndex)?.downSince === frame - 1) {
        const state = keyStates.ArrowDown
        state.lastRaw = true
        state.holdOwner = sourceForHold('ArrowDown')
        state.pendingOwner = null
        state.sampledHold = heldDown
        state.activeTap = delivered || full ? null : edge
        writeStageVar('s3k_down_raw', 1)
      }
      // a continuous handoff can also replace a dropped jump without ever lowering the raw button
      if (jump && activePadIndex !== null && jump === 'pad:' + activePadIndex &&
          livePads.get(activePadIndex)?.jumpSince === frame - 1 && sourceForHold('z') === jump &&
          (!keyStates.z.lastRaw || replacement.exposedJumpFrame !== undefined ||
            (full && keyStates.z.droppedAt === frame - 1))) {
        const state = keyStates.z
        state.lastRaw = true
        state.holdOwner = jump
        state.pendingOwner = null
        state.sampledHold = vmSources.get('z')
        state.activeTap = delivered || full ? null : edge
        state.dropped = full
        if (full) {
          state.droppedAt = frame
          // cancelling the replacement pad must release the keyboard half of a dropped chord too
          droppedChord = eligible && !!keyStates.x.dropped && keyStates.x.droppedAt === frame - 1
          droppedBoostFrame = null
        }
        writeStageVar('s3k_jump_raw', 1)
        writeStageVar('s3k_jump_spent', Number(full || eligible))
        if (full || eligible) writeStageVar('s3k_jump_wait', 0)
      }
      if (full) return
      if (jump && eligible) {
        edge.chord = {jump, boost: 'key'}
        values[8] = 1
      } else if (jump) {
        edge.jump = jump
        values[0] = 1
      }
      for (const key of ['z', 'x'] as const) {
        const state = keyStates[key]
        if (!jump || !state.dropped || state.droppedAt !== frame - 1) continue
        state.dropped = false
        if (key === 'z' && replacement.jumpRepressed) state.sampledHold = undefined
        if (!eligible) writeStageVar(QUEUED_VM_FIELDS[key].spent!, 0)
        if (!delivered && (eligible || key === 'z')) state.activeTap = edge
      }
      if (!same && !delivered) {
        pruneTapRow(values, edge, target, canDemoteBoost)
        nextTracked.push(edge)
        nextRaw.push(...values)
      }
    }

    function depthChange(index: number, frame: number) {
      const paid = replacing && frame >= replacement.frame ? replacement.drainedAt.filter(at => frame <= at).length : 0
      return nextTracked.length - index - paid
    }

    // replay only the first re-press that would have fit after merging Down into the masked Jump
    function restoreOverflow(index: number, before?: TrackedTap) {
      const press = replacement?.overflow
      if (!replacing || !replacement.jump || !press || (before && (before.position?.frame ?? 0) <= press.frame)) return
      replacement.overflow = undefined
      const shift = depthChange(index, press.frame)
      if (shift >= 0 || nextTracked.length >= MAX_QUEUED_TAPS) return
      const edge: TrackedTap = {
        position: {frame: press.frame, depth: MAX_QUEUED_TAPS + shift}, directions: press.directions,
        jump: replacement.jump, boost: null, down: press.down, chord: null,
      }
      const delivered = (readStageNumber('hfr_tick') ?? 0) > press.due + shift
      if (keyStates.z.dropped && keyStates.z.droppedAt === press.frame) {
        keyStates.z.dropped = false
        keyStates.z.activeTap = delivered ? null : edge
        writeStageVar('s3k_jump_spent', 0)
      }
      if (delivered) return
      if (edge.down && keyStates.ArrowDown.holdOwner === edge.down && keyStates.ArrowDown.lastRaw &&
          !keyStates.ArrowDown.activeTap) keyStates.ArrowDown.activeTap = edge
      const values = Array(TAP_ROW_WIDTH).fill(0)
      values[0] = 1
      values[7] = Number(!!edge.down)
      pruneTapRow(values, edge, target, canDemoteBoost)
      nextTracked.push(edge)
      nextRaw.push(...values)
    }

    // a pad bridged two separate keyboard presses. reconstruct the middle frame before the new press
    function restoreKeyPress(tap: TrackedTap, row: any[], again: RepressedTap, jump: boolean) {
      const roomAtPromotion = (tap.position?.depth ?? 0) < MAX_QUEUED_TAPS
      // a disabled boost waits without a row. a button dropped at capacity is spent until release
      const paired = again.eligible && (roomAtPromotion || !canDemoteBoost)
      if (paired && canDemoteBoost) return
      const middle: TrackedTap = {
        ...tap, chord: null, jump: !jump && canDemoteBoost ? 'key' : null,
        boost: jump && canDemoteBoost ? 'key' : null,
      }
      const values = row.slice()
      values[0] = Number(!!middle.jump)
      values[1] = Number(!!middle.boost)
      if (!middle.boost) values[2] = 0
      values[8] = 0
      pruneTapRow(values, middle, target, canDemoteBoost)
      if (roomAtPromotion && (middle.jump || middle.boost || middle.down)) {
        nextRaw.push(...values)
        nextTracked.push(middle)
        if (keyStates.ArrowDown.activeTap === tap) keyStates.ArrowDown.activeTap = middle
        again.depth++
      }
      tap.position = again
      tap.directions = again.directions
      tap.down = null
      row[7] = 0
      if (paired) return

      // after landing or a dropped button the new press is an ordinary tap on its own frame
      tap.chord = null
      tap.jump = jump ? 'key' : null
      tap.boost = jump ? null : 'key'
      row[0] = Number(jump)
      row[1] = Number(!jump)
      row[8] = 0
      row[2] = Number(!jump && !!again.steer)
      tap.boostWithoutDown = !jump && again.boostWithoutDown
      const second = keyStates[jump ? 'x' : 'z']
      if (second.activeTap === tap) {
        second.activeTap = canDemoteBoost && roomAtPromotion ? middle : null
        writeStageVar(jump ? 's3k_boost_spent' : 's3k_jump_spent', Number(canDemoteBoost && !roomAtPromotion))
      }
      if (again.depth < MAX_QUEUED_TAPS && keyStates[jump ? 'z' : 'x'].activeTap === tap) {
        const action = jump ? 'jump' : 'boost'
        writeStageVar('s3k_' + action + '_spent', 0)
        if (again.eligible && again.frame === lastSampleFrame) {
          waitingTail = tap
          writeStageVar('s3k_' + action + '_wait', 1)
          writeStageVar('s3k_tap_wait', 1)
          lastTailWaiting = true
        }
      }
    }

    for (let i = 0; i < rowCount && i < trackedTaps.length; i++) {
      const tap = trackedTaps[i]
      const row = rawValues.slice(i * TAP_ROW_WIDTH, (i + 1) * TAP_ROW_WIDTH)
      restoreReplacement(i, tap, row)
      restoreOverflow(i, tap)
      // the first live sample after switching pads can duplicate either masked edge
      if (replacing && replacement.exposedJumpFrame !== undefined && tap.position?.frame === replacement.exposedJumpFrame &&
          tap.jump === replacement.jump && tap.jump) {
        tap.jump = null
        row[0] = 0
      }
      if (replacement?.down && replacing && replacement.exposedDownFrame !== undefined &&
          tap.position?.frame === replacement.exposedDownFrame) {
        tap.down = null
        row[7] = 0
      }
      const wasChord = tap.chord
      const currentJump = tap === keyStates.z.activeTap
      const currentBoost = tap === keyStates.x.activeTap
      // earlier splits and cancellations change the depth at enqueue time. later ticks don't
      const delta = depthChange(i, tap.position?.frame ?? 0)
      if (tap.position) tap.position.depth += delta
      if (tap.promotion) tap.promotion.position.depth += delta
      if (tap.promotion?.repressed) tap.promotion.repressed.depth += delta
      const waiting = tap.waitingBoost
      if (tap.chord && waiting && matchesOwner(waiting.pad, target)) {
        if (waiting.paired && waiting.down && !tap.down) {
          tap.down = waiting.down
          row[7] = 1
          const next = trackedTaps[i + 1]
          if (next?.position?.frame === (tap.position?.frame ?? 0) + 1 && next.down) {
            next.down = null
            if (keyStates.ArrowDown.activeTap === next) keyStates.ArrowDown.activeTap = tap
          }
        } else if (waiting.paired === false && tap.chord.boost === 'key') tap.chord.boost = waiting.pad
        tap.waitingBoost = undefined
      }
      const split = splitPromotion(tap, row, target, canDemoteBoost)
      if (split) {
        const {earlier, original} = split
        pruneTapRow(original, earlier, target, canDemoteBoost)
        if ((earlier.position?.depth ?? 0) < MAX_QUEUED_TAPS && nextTracked.length < MAX_QUEUED_TAPS &&
            (earlier.jump || earlier.boost || earlier.down)) {
          nextRaw.push(...original)
          nextTracked.push(earlier)
        } else if (tap.position) tap.position.depth--
        if (split.repressed) {
          restoreKeyPress(tap, row, split.repressed, !!earlier.jump)
          const next = trackedTaps[i + 1]
          if (next?.position?.frame === split.repressed.frame && next.down) {
            tap.down = next.down
            row[7] = 1
            next.down = null
            if (keyStates.ArrowDown.activeTap === next) keyStates.ArrowDown.activeTap = tap
          }
        }
      }
      pruneTapRow(row, tap, target, canDemoteBoost)
      // a physics tick after promotion can free space that didn't exist when the second edge rose
      const room = nextTracked.length < MAX_QUEUED_TAPS && (tap.position?.depth ?? 0) < MAX_QUEUED_TAPS
      if (wasChord && !tap.chord && !split?.repressed) {
        if (currentJump || !vmSources.has('z')) clearedCurrentJumpChord = true
        if (currentBoost || !vmSources.has('x')) clearedCurrentBoostChord = true
        // only an edge from the latest sample can still pair on the next frame
        for (const action of ['jump', 'boost'] as const) {
          const state = keyStates[action === 'jump' ? 'z' : 'x']
          if (tap !== state.activeTap || matchesOwner(wasChord[action], target)) continue
          if (tap[action] && !room) {
            if (action === 'jump') clearedCurrentJumpChord = false
            else clearedCurrentBoostChord = false
            continue
          }
          if (tap !== waitingTail || !readStageBool('s3k_pair_ready') || !readStageBool('s3k_' + action + '_fresh')) continue
          writeStageVar('s3k_' + action + '_wait', 1)
          if (tap[action]) {
            writeStageVar('s3k_tap_wait', 1)
            lastTailWaiting = true
          }
        }
      }
      if (room && (tap.chord || tap.jump || tap.boost || tap.down)) {
        nextRaw.push(...row)
        nextTracked.push(tap)
      }
    }

    restoreReplacement(rowCount)
    restoreOverflow(rowCount)

    // mutate s3k_input_taps in place to keep the list array reference stable for compiled vm scripts
    rawValues.splice(0, rawValues.length, ...nextRaw)
    tapsList._monitorUpToDate = false
    trackedTaps.splice(0, trackedTaps.length, ...nextTracked)

    const counts = countTrackedTaps(nextTracked)
    writeStageVar('s3k_jump_queued', counts.jump)
    writeStageVar('s3k_boost_queued', counts.boost)
    writeStageVar('s3k_down_queued', counts.down)
    writeStageVar('s3k_pair_queued', counts.pair)

    if (clearedCurrentJumpChord && !keyStates.z.activeTap?.chord) writeStageVar('s3k_jump_spent', 0)
    if (clearedCurrentBoostChord && !keyStates.x.activeTap?.chord) writeStageVar('s3k_boost_spent', 0)

    for (const key of QUEUED_VM_KEYS) {
      const state = keyStates[key]
      const removed = removedKeys.includes(key) || matchesOwner(state.holdOwner, target)
      const active = state.activeTap
      if (active && (removedKeys.includes(key) || !trackedTaps.includes(active))) {
        // splitting an earlier chord can displace the final row. match the sampler's full-queue rule
        if (!removed && key !== 'ArrowDown' && (active.chord || (key === 'z' ? active.jump : active.boost))) {
          writeStageVar(QUEUED_VM_FIELDS[key].wait!, 0)
          writeStageVar(QUEUED_VM_FIELDS[key].spent!, 1)
          state.dropped = true
          state.droppedAt = lastSampleFrame ?? undefined
          if (active.chord) {
            droppedChord = true
            droppedTick = readStageNumber('hfr_tick') ?? 0
            droppedBoostFrame = active.chord.boost === 'key' && readStageBool('s3k_boost_fresh') ? lastSampleFrame : null
          }
        }
        state.activeTap = null
      }
      if (removed && (state.dropped || !vmSources.has(key) || vmSources.get(key) !== state.sampledHold)) {
        clearSampledHold(key)
      }
    }
    // promotion subtracts the surviving action's wait flag from its queue counter
    if (!waitingTail || nextTracked.at(-1) !== waitingTail ||
        !(waitingTail.jump && readStageBool('s3k_jump_wait') || waitingTail.boost && readStageBool('s3k_boost_wait'))) {
      writeStageVar('s3k_tap_wait', 0)
      lastTailWaiting = false
    }
  }

  function clearSampledHold(key: QueuedVmKey): void {
    const fields = QUEUED_VM_FIELDS[key]
    writeStageVar(fields.sample, 0)
    writeStageVar(fields.raw, 0)
    if (fields.wait) writeStageVar(fields.wait, 0)
    if (fields.spent && readStageBool(fields.spent) === true) writeStageVar(fields.spent, 0)
    const state = keyStates[key]
    state.lastRaw = false
    state.dropped = false
    state.sampledHold = undefined
    state.holdOwner = null
    state.pendingOwner = null
    state.activeTap = null
  }

  function cancelPadOwner(target: TapOwner | 'pad', clearMenu: boolean): void {
    const hasPadSource = hasSourcesMatching(target)
    const hasTrackedPadTap = trackedTaps.some(tap => tapHasOwner(tap, target)) ||
      waitingBoostPads.some(owner => matchesOwner(owner, target)) || matchesOwner(replacementPair?.pad ?? null, target)
    const hasPendingPadEdge = QUEUED_VM_KEYS.some(key =>
      matchesOwner(keyStates[key].pendingOwner, target) || matchesOwner(keyStates[key].holdOwner, target))
    const synced = (hasPadSource || hasTrackedPadTap || hasPendingPadEdge) ? syncTapState() : false

    const prefix = target === 'pad' ? 'pad:' : target + ':'
    releaseSourcesByPrefix(prefix, false)
    if (clearMenu) {
      clearPadMenuState()
      padPausePrev = false
    }
    if (replacementPair && matchesOwner(replacementPair.jump, target)) replacementPair.jump = null
    if (replacementPair && matchesOwner(replacementPair.down, target)) replacementPair.down = null
    for (const direction of replacementPair?.directions ?? []) {
      direction.owners = direction.owners.filter(owner => !matchesOwner(owner, target))
    }
    if (!synced) return

    waitingBoostPads = waitingBoostPads.filter(owner => !matchesOwner(owner, target))
    for (const tap of trackedTaps) {
      if (!tap.shared) continue
      for (const key of QUEUED_VM_KEYS) {
        const owners = tap.shared[key]
        if (!owners) continue
        const remaining = owners.filter(owner => !matchesOwner(owner, target))
        tap.shared[key] = remaining
        const previous = remaining.at(-1)
        if (previous) handoffTapSlot(tap, key, target, previous)
      }
    }

    // keep an overlapped live hold's queued tap alive by handing its slot to the surviving input
    for (const key of QUEUED_VM_KEYS) {
      const survivor = sourceForHold(key)
      const state = keyStates[key]
      // a replacement pad can release after sampling but before the original pad disconnects
      if (state.activeTap && state.holdOwner && !matchesOwner(state.holdOwner, target)) {
        handoffTapSlot(state.activeTap, key, target, state.holdOwner)
      }
      if (state.dropped || !survivor || matchesOwner(survivor, target) || vmSources.get(key) !== state.sampledHold) continue
      if (matchesOwner(state.holdOwner, target)) state.holdOwner = survivor
      if (matchesOwner(state.pendingOwner, target)) state.pendingOwner = survivor
      const active = state.activeTap
      if (active && trackedTaps.includes(active)) {
        // a release between samples doesn't split the current down edge from its direction
        if (key === 'ArrowDown' && matchesOwner(active.down, target)) {
          carryDirection(key, survivor, active)
        }
        handoffTapSlot(active, key, target, survivor)
      }
    }

    const hasOwnedTap = trackedTaps.some(tap => tapHasOwner(tap, target))
    const hasOwnedSample = QUEUED_VM_KEYS.some(key =>
      keyStates[key].lastRaw && matchesOwner(keyStates[key].holdOwner, target))
    for (const key of QUEUED_VM_KEYS) {
      const state = keyStates[key]
      if (!vmSources.has(key)) {
        if (matchesOwner(state.pendingOwner, target)) state.pendingOwner = null
        if (matchesOwner(state.holdOwner, target) && !state.lastRaw) state.holdOwner = null
      }
    }
    if (!hasOwnedTap && !hasOwnedSample && !matchesOwner(replacementPair?.pad ?? null, target)) return

    const tapsList = lookupStageVar('s3k_input_taps', 'list')
    const hasSurvivingTap = trackedTaps.some(tap => tapHasOtherOwner(tap, target)) ||
      !!replacementPair?.jump || !!replacementPair?.down
    const hasSurvivingHeld = vmSources.size > 0
    const hasSurvivingSample = QUEUED_VM_KEYS.some(key =>
      keyStates[key].lastRaw && !matchesOwner(keyStates[key].holdOwner, target))

    if (!hasSurvivingTap && !hasSurvivingHeld && !hasSurvivingSample) {
      requestInputCancel(2)
      resetTapOwnership(true)
      return
    }
    if (tapsList && Array.isArray(tapsList.value)) {
      surgicallyCancelOwner(tapsList, target)
      return
    }
    requestInputCancel(needsPreserveCancel() ? 1 : 2)
    const cancelVal = readStageNumber('s3k_input_cancel')
    // counter-only stages seed the next hold from the saved sample. keep only keys still down
    if (cancelVal === 1) {
      for (const key of QUEUED_VM_KEYS) {
        if (keyStates[key].lastRaw && !vmSources.has(key)) clearSampledHold(key)
      }
    }
    resetTapOwnership(cancelVal === 2, cancelVal === 1)
  }

  function notifyDevice(name: InputDevice): void {
    if (lastDevice === name) return
    lastDevice = name
    hooks.device(name)
  }

  function postVm(key: string, isDown: boolean): void {
    if (typeof vm?.postIOData === 'function') vm.postIOData('keyboard', {key, isDown})
  }

  function pressVmKey(vmKey: string, source: string): void {
    let sources = vmSources.get(vmKey)
    if (sources?.has(source)) return
    if (isQueuedVmKey(vmKey) || TAP_DIRECTIONS.includes(vmKey)) syncTapState()
    if (!sources) {
      sources = new Set()
      vmSources.set(vmKey, sources)
    }
    const wasDown = sources.size > 0
    sources.add(source)
    if (!wasDown) {
      if (isQueuedVmKey(vmKey)) {
        const owner = sourceOwner(source)
        const state = keyStates[vmKey]
        // a tap between samples cannot take ownership of the previous raw, wait or spent bits
        if (owner && !state.lastRaw) {
          state.holdOwner = owner
          state.pendingOwner = owner
          state.activeTap = null
        }
      }
      postVm(vmKey, true)
    }
  }

  // keep both steering snapshots through a continuous handoff, even if the survivor lets go before delivery
  function carryDirection(key: string, survivor: TapOwner, downEdge?: TrackedTap): void {
    const index = TAP_DIRECTIONS.indexOf(key)
    if (index < 0) return
    const hold = vmSources.get(key)
    for (const tap of downEdge ? [downEdge] : trackedTaps) {
      for (const snapshot of [tap.directions, tap.promotion?.directions]) {
        const dir = snapshot?.[index]
        if (!dir || (!downEdge && dir.hold !== hold) || !dir.owners.length) continue
        if (!dir.owners.includes(survivor)) dir.owners.push(survivor)
      }
    }
  }

  function finishRelease(vmKey: string, sources: Set<string>): void {
    const survivor = sources.size ? sourceForHold(vmKey) : null
    if (isQueuedVmKey(vmKey)) {
      const state = keyStates[vmKey]
      // before the first sample only sources still pressing this button can own the edge
      if (!state.lastRaw) {
        state.pendingOwner = survivor
        state.holdOwner = state.pendingOwner
        state.activeTap = null
      }
    }
    if (sources.size) return
    vmSources.delete(vmKey)
    postVm(vmKey, false)
  }

  function releaseSource(source: string): void {
    for (const [vmKey, sources] of vmSources) {
      if (!sources.has(source)) continue
      if (isQueuedVmKey(vmKey) || TAP_DIRECTIONS.includes(vmKey)) syncTapState()
      sources.delete(source)
      finishRelease(vmKey, sources)
    }
  }

  function releaseSourcesByPrefix(prefix: string, sync = true): void {
    if (sync) {
      let touchesQueued = false
      for (const [vmKey, sources] of vmSources) {
        if (!isQueuedVmKey(vmKey) && !TAP_DIRECTIONS.includes(vmKey)) continue
        for (const source of sources) {
          if (source.startsWith(prefix)) {
            touchesQueued = true
            break
          }
        }
        if (touchesQueued) break
      }
      if (touchesQueued) syncTapState()
    }
    for (const [vmKey, sources] of vmSources) {
      let changed = false
      for (const source of sources) {
        if (source.startsWith(prefix)) {
          sources.delete(source)
          changed = true
        }
      }
      if (!changed) continue
      finishRelease(vmKey, sources)
    }
  }

  function clearPadMenuState(): void {
    padMenuDown.clear()
    padMenuRepeatAt.clear()
  }

  function releasePadInputs(index: number): void {
    releaseSourcesByPrefix('pad:' + index + ':')
    clearPadMenuState()
    padPausePrev = false
  }

  function release(): void {
    wasInMenu = Boolean(hooks.inMenu())
    // an idle display frame may already have queued an action in the native sampler
    requestInputCancel(2)
    for (const vmKey of vmSources.keys()) postVm(vmKey, false)
    vmSources.clear()
    resetTapOwnership(true)
    for (const code of heldKeyCodes) suppressedCodes.add(code)
    // a disconnect observed during suppression must not hand the released keys to another pad
    activePadIndex = null
    suppressHeldPads()
    clearPadMenuState()
    padPausePrev = false
    lastShellState = null
  }

  function heldPadInputs(pad: Gamepad, held: PadHolds = new Set()): PadHolds {
    held.clear()
    const buttons = pad.buttons ?? []
    const axes = pad.axes ?? []
    for (let i = 0; i < buttons.length; i++) if (isButtonDown(buttons[i])) held.add(i)
    if (Math.abs(axes[0] ?? 0) > threshold()) held.add('x')
    if (Math.abs(axes[1] ?? 0) > threshold()) held.add('y')
    return held
  }

  function suppressHeldPad(pad: Gamepad): void {
    const live = livePads.get(pad.index)
    if (live) live.suppressedBy = pad
    if (live?.awaitingNamed && live.connectPad) heldPadInputs(live.connectPad, live.awaitingNamed)
    else if (live?.connectPad?.id && !live.unnamed) live.eventHeld = heldPadInputs(live.connectPad)
    const unnamed = live?.unnamed
    // freeze the named device's buttons now. a later disconnect must not suppress a new press
    if (live && unnamed) {
      unnamed.sharedHeld = undefined
      heldPadInputs(live.pad, unnamed.eventHeld)
      unnamed.pending = true
    }
    const held = heldPadInputs(unnamed?.latest ?? pad)
    if (held.size) suppressedPadInputs.set(pad.index, held)
    else suppressedPadInputs.delete(pad.index)
  }

  function suppressHeldPads(): void {
    syncGamepads()
    for (const live of livePads.values()) suppressHeldPad(live.pad)
    // the release itself may coincide with the missed poll
    for (const [index, pending] of pendingDisconnects) {
      const last = pending.at(-1)
      if (!livePads.has(index) && last) {
        if (last.pad.connected) last.suppressed = heldPadInputs(last.pad)
        if (last.connectPad?.connected) last.eventHeld = heldPadInputs(last.connectPad)
      }
    }
  }

  function resetPadInputs(): void {
    activePadIndex = null
    cancelPadOwner('pad', true)
    suppressHeldPads()
  }

  function syncMenuTransition(): boolean {
    const inMenu = Boolean(hooks.inMenu())
    if (inMenu === wasInMenu) return inMenu
    release()
    return inMenu
  }

  function cancelRebind(): void {
    if (!pendingRebind) return
    const current = pendingRebind
    pendingRebind = null
    current.resolve(null)
  }

  function handleRebindKey(event: KeyboardEvent, code: string): void {
    if (!pendingRebind) return
    if (hasBrowserModifier(event) || isBrowserFunctionKey(code)) return
    event.preventDefault()
    event.stopImmediatePropagation()
    if (event.repeat) return
    if (code === 'Escape') {
      suppressedCodes.add(code)
      // sample live pad state so buttons released before escape rearm and held ones stay suppressed
      suppressHeldPads()
      cancelRebind()
      return
    }
    if (pendingRebind.pad || REBIND_IGNORED_CODES.has(code)) return
    suppressedCodes.add(code)
    notifyDevice('keyboard')
    suppressHeldPads()
    const current = pendingRebind
    pendingRebind = null
    current.resolve(code)
  }

  const isOptionsOpen = (): boolean => Boolean(queryMenu('.op'))

  function onKeyDown(event: KeyboardEvent): void {
    if (disposed || blurred || document.hidden) return
    const code = eventCode(event)
    if (pendingRebind) {
      handleRebindKey(event, code)
      return
    }
    if (hasBrowserModifier(event) || isEditableTarget(event.target)) return
    const inMenu = syncMenuTransition()
    if (suppressedCodes.has(code)) {
      if (event.repeat) {
        event.preventDefault()
        event.stopImmediatePropagation()
        return
      }
      // a non-repeat keydown means an earlier keyup was lost (e.g. native file picker)
      suppressedCodes.delete(code)
    }
    if (inMenu) {
      // keep native tab traversal outside options so keyboard focus never traps on a menu
      if (code === 'Tab' && !isOptionsOpen()) return
      const command = menuCommandForKey(code, event.shiftKey, settings)
      if (!command) {
        if (SCRATCH_PASSIVE_CODES.has(code)) event.stopImmediatePropagation()
        return
      }
      if (event.repeat && !heldKeyCodes.has(code)) {
        event.preventDefault()
        event.stopImmediatePropagation()
        return
      }
      heldKeyCodes.add(code)
      event.preventDefault()
      event.stopImmediatePropagation()
      notifyDevice('keyboard')
      if (event.repeat && !REPEATABLE_MENU_COMMANDS.has(command)) return
      if (!REPEATABLE_MENU_COMMANDS.has(command)) suppressedCodes.add(code)
      if (!lastShellState) lastShellState = readShellMenuState()
      hooks.navigate(command)
      if (syncMenuTransition()) syncShellScreen(null, null)
      return
    }
    const mode = readVmMode()
    const over = isOverActive()
    const action = resolveGameplayKey(code, settings, mode, over)
    if (!action) return
    event.preventDefault()
    event.stopImmediatePropagation()
    if (event.repeat && !heldKeyCodes.has(code)) return
    heldKeyCodes.add(code)
    notifyDevice('keyboard')
    if (action.kind === 'block') return
    if (action.kind === 'pause') {
      if (event.repeat) return
      suppressedCodes.add(code)
      hooks.navigate('pause')
      syncMenuTransition()
      return
    }
    pressVmKey(action.key, 'key:' + code)
  }

  function onKeyUp(event: KeyboardEvent): void {
    if (disposed) return
    const code = eventCode(event)
    // macos swallows keyup for keys released while cmd is held, so drop held key sources on meta release
    if (REBIND_IGNORED_CODES.has(code)) {
      releaseSourcesByPrefix('key:')
      heldKeyCodes.clear()
      suppressedCodes.clear()
    }
    const wasHeld = heldKeyCodes.delete(code)
    const wasSuppressed = suppressedCodes.delete(code)
    releaseSource('key:' + code)
    if (pendingRebind) {
      if (wasSuppressed) event.stopImmediatePropagation()
      return
    }
    if (isEditableTarget(event.target)) return
    if (wasHeld || wasSuppressed) {
      event.stopImmediatePropagation()
      return
    }
    if (hasBrowserModifier(event)) return
    if (syncMenuTransition()) {
      if (code === 'Tab' && !isOptionsOpen()) return
      if (menuCommandForKey(code, event.shiftKey, settings) || SCRATCH_PASSIVE_CODES.has(code)) {
        event.stopImmediatePropagation()
      }
      return
    }
    const mode = readVmMode()
    const over = isOverActive()
    if (resolveGameplayKey(code, settings, mode, over)) event.stopImmediatePropagation()
  }

  function pollRebindPad(pads: Gamepad[]): void {
    if (!pendingRebind) return
    for (const pad of pads) {
      const buttons = pad.buttons ?? []
      for (let i = 0; i < buttons.length; i++) {
        if (!isPadButtonActive(pad, i)) continue
        if (!pendingRebind.pad && i !== 1 && i !== 8) continue
        activePadIndex = pad.index
        for (const live of livePads.values()) suppressHeldPad(live.pad)
        notifyDevice('gamepad')
        const current = pendingRebind
        pendingRebind = null
        current.resolve(current.pad ? i : null)
        return
      }
    }
  }

  function isPadButtonActive(pad: Gamepad, index: number): boolean {
    const buttons = pad.buttons
    if (!buttons || !Number.isInteger(index) || index < 0 || index >= buttons.length) return false
    return isButtonDown(buttons[index]) && !suppressedPadInputs.get(pad.index)?.has(index)
  }

  // stale polls can carry a name even after a different device takes the same index
  function retireSnapshots(previous: PadSnapshot, live?: LivePad): void {
    retireBlanks(previous, live?.pad)
    retireNamed(previous, live?.pad)
    for (const pad of [previous.pad, previous.connectPad]) {
      if (pad && pad !== live?.pad && pad !== live?.connectPad) retiredPolls.add(pad)
    }
  }

  function consumePendingDisconnect(index: number, pos: number): void {
    const pending = pendingDisconnects.get(index)
    if (!pending) return
    const [removed] = pending.splice(pos, 1)
    retireSnapshots(removed, livePads.get(index))
    if (pending.length === 0) pendingDisconnects.delete(index)
  }

  function registerLivePad(live: LivePad): void {
    const {index} = live.pad
    // an exact snapshot returning after a missed poll still owns its suppressed inputs
    const pending = pendingDisconnects.get(index)
    const previous = pending?.at(-1)
    if (pending && previous && (previous.pad.connected || previous.connectPad === live.pad) &&
        (previous.pad === live.pad || previous.connectPad === live.pad ||
          (!live.sawConnectEvent && samePollGroup(previous, live.pad)))) {
      pending.pop()
      if (!pending.length) pendingDisconnects.delete(index)
      live.blanks = previous.blanks
      live.named = previous.named
      live.suppressedBy = previous.suppressedBy
      live.eventHeld = previous.eventHeld
      live.id = previous.id || live.id
      live.connectPad ??= previous.connectPad
      live.sawConnectEvent ||= previous.sawConnectEvent
      if (previous.suppressed) suppressedPadInputs.set(index, previous.suppressed)
      restoreEventHolds(live, live.pad)
      if (previous.pad !== live.pad && !previous.pad.id) rememberBlank(live, previous.pad)
      if (previous.pad !== live.pad && previous.pad.id) rememberNamed(live, previous.pad)
      blankPolls.delete(live.pad)
      namedPolls.delete(live.pad)
    } else if (previous) {
      previous.suppressed = undefined
      retireSnapshots(previous, live)
    }
    livePads.set(index, live)
  }

  function blockStalePolledPad(index: number, id: string): void {
    const stalePolled = listConnectedGamepads().find(item => item.index === index)
    if (stalePolled && compatiblePadId(id, stalePolled.id)) {
      blockedByDisconnect.set(index, id || stalePolled.id || '')
    }
  }

  function retiredPoll(pad: Gamepad): boolean {
    return retiredPolls.has(pad) || blankPolls.get(pad)?.retired === true || namedPolls.get(pad)?.retired === true
  }

  function samePollGroup(live: PadSnapshot, pad: Gamepad): boolean {
    return pad.id ? !!live.named && namedPolls.get(pad) === live.named
      : !!live.blanks && blankPolls.get(pad) === live.blanks
  }

  function rememberNamed(live: LivePad, pad: Gamepad): void {
    live.named ??= {retired: false}
    namedPolls.set(pad, live.named)
  }

  function retireNamed(live: PadSnapshot, keep?: Gamepad): void {
    if (!live.named) return
    if (keep && namedPolls.get(keep) === live.named) namedPolls.delete(keep)
    live.named.retired = true
    live.named = undefined
  }

  // the event and poll can arrive in either order. retire earlier same-name snapshots only once both agree
  function confirmNamed(live: LivePad, pad: Gamepad): void {
    retireNamed(live, pad)
    if (live.connectPad && live.connectPad !== pad) retiredPolls.add(live.connectPad)
    if (live.suppressedBy && live.suppressedBy !== pad) suppressedPadInputs.delete(pad.index)
    if (live.awaitingNamed) {
      if (live.awaitingNamed.size) suppressedPadInputs.set(pad.index, live.awaitingNamed)
      else suppressedPadInputs.delete(pad.index)
      live.suppressedBy = pad
    }
    live.connectPad = pad
    live.awaitingNamed = undefined
    live.eventHeld = undefined
  }

  // the previous poll vanished before the announced controller was sampled
  function promoteNamed(live: LivePad, pad: Gamepad): void {
    retiredPolls.add(live.pad)
    confirmNamed(live, pad)
    live.pad = pad
    live.seenInPoll = false
    live.missed = false
    cancelLivePad(pad.index)
  }

  function rememberBlank(live: LivePad, pad: Gamepad): void {
    live.blanks ??= {retired: false}
    blankPolls.set(pad, live.blanks)
  }

  function retireBlanks(live: PadSnapshot, keep?: Gamepad): void {
    if (!live.blanks) return
    if (keep && blankPolls.get(keep) === live.blanks) blankPolls.delete(keep)
    live.blanks.retired = true
    live.blanks = undefined
  }

  function disconnectPad(live: PadSnapshot, source: 'poll' | Gamepad): void {
    const {index} = live.pad
    const current = livePads.get(index)
    const unnamed = current?.unnamed
    if (!live.pad.connected) retireBlanks(live)
    livePads.delete(index)
    const suppressed = suppressedPadInputs.get(index)
    suppressedPadInputs.delete(index)
    if (source !== 'poll') {
      retireSnapshots(live)
      retiredPolls.add(source)
      blockStalePolledPad(index, live.id || source.id || '')
      if (unnamed) {
        retiredPolls.add(unnamed.pad)
        retiredPolls.add(unnamed.latest)
        const previous = unnamed.pad.id || unnamed.latest.id
        if (previous) blockStalePolledPad(index, previous)
      }
    } else {
      let pending = pendingDisconnects.get(index)
      if (!pending) {
        pending = []
        pendingDisconnects.set(index, pending)
      }
      pending.push({
        pad: live.pad, connectPad: live.connectPad, id: live.id, blanks: live.blanks,
        named: live.named, suppressedBy: live.suppressedBy, eventHeld: live.eventHeld, suppressed, sawConnectEvent: !!current?.sawConnectEvent,
      })
    }
    cancelLivePad(index)
  }

  function cancelLivePad(index: number): void {
    const wasActive = activePadIndex === index
    if (wasActive) {
      activePadIndex = null
      preserveOverlappingHolds(index)
    }
    cancelPadOwner(`pad:${index}`, wasActive)
  }

  // the first named poll or an exact disconnect can distinguish a replacement from a late connect
  function splitUnnamedPad(live: LivePad, id: string, disconnected = false): void {
    const {unnamed, pad} = live
    if (!unnamed) return
    retireBlanks(live, pad)
    retiredPolls.add(unnamed.pad)
    if (id && !disconnected) {
      disconnectPad({pad: unnamed.pad, connectPad: null, id}, 'poll')
    } else {
      // an unnamed removal must not consume the next named device's disconnect
      suppressedPadInputs.delete(pad.index)
      cancelLivePad(pad.index)
    }
    if (id) blockStalePolledPad(pad.index, id)
    const replacement: LivePad = {pad, connectPad: pad, id: live.id, sawConnectEvent: true, seenInPoll: false}
    // a newer anonymous poll may belong to the replacement. don't replay its last held buttons
    if (unnamed.latest !== unnamed.pad && !retiredPoll(unnamed.latest)) {
      rememberBlank(replacement, unnamed.latest)
      if (unnamed.latestHeld.size) replacement.continuing = {pad: unnamed.latest, held: unnamed.latestHeld}
    }
    registerLivePad(replacement)
    if (unnamed.eventHeld.size) suppressedPadInputs.set(pad.index, unnamed.eventHeld)
  }

  // a replacement can be announced before the first poll, even across an empty slot between two stale reads
  function currentPoll(pad: Gamepad): boolean {
    if (retiredPoll(pad)) return false
    const blocked = blockedByDisconnect.get(pad.index)
    if (blocked !== undefined && compatiblePadId(blocked, pad.id)) return false
    const live = livePads.get(pad.index)
    return !live || live.seenInPoll || (!live.unnamed && !live.pad.connected) || compatiblePadId(live.id, pad.id)
  }

  function restoreEventHolds(live: LivePad, pad: Gamepad): void {
    if (!live.eventHeld || live.connectPad !== pad) return
    if (live.eventHeld.size) suppressedPadInputs.set(pad.index, live.eventHeld)
    else suppressedPadInputs.delete(pad.index)
    live.eventHeld = undefined
    live.suppressedBy = pad
  }

  function updateLivePad(live: LivePad, pad: Gamepad): void {
    if (live.pad !== pad && live.pad.id) rememberNamed(live, live.pad)
    if (live.awaitingNamed && live.connectPad === pad) confirmNamed(live, pad)
    restoreEventHolds(live, pad)
    namedPolls.delete(pad)
    if (live.continuing) {
      if (live.continuing.pad === pad) mergeSuppression(pad.index, live.continuing.held)
      live.continuing = undefined
    }
    const {unnamed} = live
    if (unnamed) {
      // a fresh named snapshot can identify the event device before the old poll disconnects
      const named = pad.id && pad.id === live.id && pad !== unnamed.pad && pad !== unnamed.latest
      if (pad === live.connectPad || named) {
        suppressedPadInputs.set(pad.index, unnamed.eventHeld)
        if (unnamed.sharedHeld) mergeSuppression(pad.index, unnamed.sharedHeld)
      } else if (unnamed.pending && pad !== unnamed.latest) mergeSuppression(pad.index, unnamed.eventHeld)
      unnamed.pending = false
    }
    if (unnamed && !pad.id && pad !== live.connectPad) {
      if (unnamed.latest !== pad && unnamed.latest !== unnamed.pad) rememberBlank(live, unnamed.latest)
      blankPolls.delete(pad)
      unnamed.latest = pad
      heldPadInputs(pad, unnamed.latestHeld)
      return
    }
    // late polls and disconnects from blank snapshots must not replace the named pad
    if (unnamed) {
      if (pad !== unnamed.pad) retiredPolls.add(unnamed.pad)
      if (pad !== unnamed.latest) retiredPolls.add(unnamed.latest)
    } else if (!live.pad.id && pad !== live.pad) {
      if (pad.id) retiredPolls.add(live.pad)
      else rememberBlank(live, live.pad)
    }
    if (pad.id) retireBlanks(live, pad)
    else blankPolls.delete(pad)
    live.unnamed = undefined
    live.pad = pad
    if (!live.id && pad.id) live.id = pad.id
    live.seenInPoll = true
  }

  // polling and disconnect events can arrive in either order, even across same-id slot reuse
  function syncGamepads(): Gamepad[] {
    const rawPads = listConnectedGamepads()
    for (const live of [...livePads.values()]) {
      if (live.eventHeld && live.connectPad) removeReleasedInputs(live.connectPad, live.eventHeld)
      if (live.awaitingNamed && live.connectPad?.connected) {
        removeReleasedInputs(live.connectPad, live.awaitingNamed)
        if (!live.pad.connected || !rawPads.some(pad => pad.index === live.pad.index))
          promoteNamed(live, live.connectPad)
      }
      // the slot can still be blocked while the same object proves a release
      if (live.continuing && rawPads.includes(live.continuing.pad)) {
        removeReleasedInputs(live.continuing.pad, live.continuing.held)
      }
      if (!live.unnamed) continue
      const old = live.unnamed.pad
      if (!live.pad.connected) {
        retiredPolls.add(old)
        retiredPolls.add(live.unnamed.latest)
        disconnectPad(live, 'poll')
        continue
      }
      removeReleasedInputs(live.pad, live.unnamed.eventHeld)
      if (live.unnamed.sharedHeld) removeReleasedInputs(live.pad, live.unnamed.sharedHeld)
      const current = rawPads.find(pad => pad.index === old.index)
      const id = old.id || current?.id || ''
      if (!compatiblePadId(live.id, id)) splitUnnamedPad(live, id)
      else if (!old.connected) splitUnnamedPad(live, '')
    }
    for (const [index, blockedId] of blockedByDisconnect) {
      const current = rawPads.find(pad => pad.index === index)
      if (!current || !compatiblePadId(blockedId, current.id)) {
        blockedByDisconnect.delete(index)
      } else if (!blockedId && current.id) {
        blockedByDisconnect.set(index, current.id)
      }
    }
    const pads = rawPads.filter(currentPoll)
    for (const live of [...livePads.values()]) {
      const current = pads.find(pad => pad.index === live.pad.index)
      // a retired snapshot can briefly obscure a confirmed replacement. keep its holds until a real removal
      if (!current && live.seenInPoll && live.pad.connected &&
          rawPads.some(pad => pad.index === live.pad.index && retiredPoll(pad))) {
        rearmNeutralInputs(live.pad)
        continue
      }
      // one empty poll between identical connected snapshots is not a new press
      if (!current && live.seenInPoll && live.pad.connected && !live.missed && !live.unnamed) {
        live.missed = true
        rearmNeutralInputs(live.pad)
        continue
      }
      // a connection event can precede the first poll that includes the new pad
      if (!current && !live.seenInPoll && live.pad.connected) {
        // an unnamed removal may acquire its id on the last stale poll
        const retired = pendingDisconnects.get(live.pad.index)?.at(-1)
        const stale = rawPads.find(pad => pad.index === live.pad.index)
        if (retired && !retired.id && stale?.id && !compatiblePadId(live.id, stale.id)) retired.id = stale.id
        // a frozen event snapshot cannot release suppression or keep an earlier poll's inputs held
        if (live.unnamed) cancelLivePad(live.pad.index)
        else rearmNeutralInputs(live.pad)
        continue
      }
      if (!current || !live.pad.connected || !compatiblePadId(live.id, current.id) ||
          live.missed && current !== live.pad && current !== live.connectPad && !samePollGroup(live, current))
        disconnectPad(live, 'poll')
      live.missed = false
    }
    // a connected snapshot can report a release while its slot is missing from the poll
    for (const [index, pending] of pendingDisconnects) {
      const last = pending.at(-1)
      if (!livePads.has(index) && last) {
        if (last.suppressed && last.pad.connected) removeReleasedInputs(last.pad, last.suppressed)
        if (last.eventHeld && last.connectPad?.connected) removeReleasedInputs(last.connectPad, last.eventHeld)
      }
    }
    for (const pad of pads) {
      const existing = livePads.get(pad.index)
      if (existing) {
        updateLivePad(existing, pad)
      } else {
        registerLivePad({
          pad,
          connectPad: null,
          id: pad.id ?? '',
          sawConnectEvent: false,
          seenInPoll: true,
        })
      }
      rearmNeutralInputs(pad)
    }
    return pads
  }

  function rearmNeutralInputs(pad: Gamepad): void {
    const held = suppressedPadInputs.get(pad.index)
    if (!held) return
    removeReleasedInputs(pad, held)
    if (!held.size) suppressedPadInputs.delete(pad.index)
  }

  function removeReleasedInputs(pad: Gamepad, held: PadHolds): void {
    if (!held.size) return
    const buttons = pad.buttons ?? []
    const axes = pad.axes ?? []
    for (const input of held) {
      const active = typeof input === 'number' ? isButtonDown(buttons[input])
        : Math.abs(axes[input === 'x' ? 0 : 1] ?? 0) > threshold()
      if (!active) held.delete(input)
    }
  }

  function readPadDirections(pad: Gamepad): PadDirections {
    const held = suppressedPadInputs.get(pad.index)
    const axes = pad.axes ?? []
    const x = held?.has('x') ? 0 : axes[0] ?? 0
    const y = held?.has('y') ? 0 : axes[1] ?? 0
    const limit = threshold()
    return {
      up: isPadButtonActive(pad, 12) || y < -limit,
      down: isPadButtonActive(pad, 13) || y > limit,
      left: isPadButtonActive(pad, 14) || x < -limit,
      right: isPadButtonActive(pad, 15) || x > limit,
    }
  }

  // only buttons that affect the current screen count as activity for controller selection
  function readPadInput(
    pad: Gamepad,
    inMenu: boolean,
    mode: string,
    over: boolean,
    shell: ShellMenuState,
  ) {
    const dirs = readPadDirections(pad)
    const standard = inMenu || isNativeMenuMode(mode) || over
    const confirmDown = isPadButtonActive(pad, standard || mode === 'clear' ? 0 : settings.padJump)
    const backDown = standard ? isPadButtonActive(pad, 1) || isPadButtonActive(pad, 8)
      : isPadButtonActive(pad, settings.padBoost)
    const tabPrev = inMenu && isPadButtonActive(pad, 4)
    const tabNext = inMenu && isPadButtonActive(pad, 5)
    const boundPause = isPadButtonActive(pad, settings.padPause)
    const pauseDown = inMenu
      ? isPadButtonActive(pad, 9) || (boundPause && ![0, 1, 4, 5, 8, 9].includes(settings.padPause))
      : boundPause
    const nativeEnter = !inMenu && (NATIVE_MENU_MODES.has(mode) || over) && (boundPause || isPadButtonActive(pad, 9))
    const active = inMenu
      ? (shell.vertical && (dirs.up || dirs.down))
        || (shell.horizontal && (dirs.left || dirs.right))
        || (shell.accept && confirmDown)
        || (shell.back && backDown)
        || (shell.tabs && (tabPrev || tabNext))
        || (shell.pause && pauseDown)
      : isPadActiveForNativeMode(mode, over, {dirs, confirmDown, backDown, pauseDown, nativeEnter})
    return {pad, dirs, confirmDown, backDown, tabPrev, tabNext, pauseDown, nativeEnter, active}
  }

  type PadInput = ReturnType<typeof readPadInput>

  // keep the active pad while it is still driving input so a second controller can't reset its hold state
  function selectGamepad(
    pads: Gamepad[],
    inMenu: boolean,
    mode: string,
    over: boolean,
    shell: ShellMenuState = DEFAULT_SHELL_MENU,
    obscured = false,
  ): PadInput | null {
    const inputs = pads.map(pad => readPadInput(pad, inMenu, mode, over, shell))
    // a second pad does not drive the vm. remember when its overlapping hold began before a handoff
    if (pads.length > 1 || obscured) {
      const frame = !inMenu && !over && mode === 'play' ? readStageNumber('hfr_frame') : null
      for (const input of inputs) {
        const live = livePads.get(input.pad.index)
        if (!live) continue
        live.jumpSince = input.confirmDown && frame !== null ? Math.min(live.jumpSince ?? frame, frame) : undefined
        live.jumpDirections = live.jumpSince !== undefined ? input.dirs : undefined
        live.downSince = input.dirs.down && frame !== null ? Math.min(live.downSince ?? frame, frame) : undefined
        live.boostSince = input.backDown && frame !== null ? Math.min(live.boostSince ?? frame, frame) : undefined
      }
    }
    const current = inputs.find(input => input.pad.index === activePadIndex)
    if (current?.active) return current
    return inputs.find(input => input.active) ?? current
      ?? inputs.find(input => input.pad.mapping === 'standard') ?? inputs[0] ?? null
  }

  function mergeSuppression(padIndex: number, inputs: PadHolds): void {
    if (!inputs.size) return
    let held = suppressedPadInputs.get(padIndex)
    if (!held) {
      held = new Set()
      suppressedPadInputs.set(padIndex, held)
    }
    for (const input of inputs) held.add(input)
  }

  function newlyEnabledPadInputs(pad: Gamepad, prev: ShellMenuState, next: ShellMenuState, held: PadHolds): void {
    const buttons = pad.buttons ?? []
    const axes = pad.axes ?? []
    const maybeBtn = (idx: number) => {
      if (Number.isInteger(idx) && idx >= 0 && isButtonDown(buttons[idx])) held.add(idx)
    }
    if (!prev.vertical && next.vertical) {
      maybeBtn(12)
      maybeBtn(13)
      if (Math.abs(axes[1] ?? 0) > threshold()) held.add('y')
    }
    if (!prev.horizontal && next.horizontal) {
      maybeBtn(14)
      maybeBtn(15)
      if (Math.abs(axes[0] ?? 0) > threshold()) held.add('x')
    }
    if (!prev.accept && next.accept) maybeBtn(0)
    if (!prev.back && next.back) {
      maybeBtn(1)
      maybeBtn(8)
    }
    if (!prev.tabs && next.tabs) {
      maybeBtn(4)
      maybeBtn(5)
    }
    if (!prev.pause && next.pause) {
      maybeBtn(9)
      if (![0, 1, 4, 5, 8, 9].includes(settings.padPause)) maybeBtn(settings.padPause)
    }
  }

  function hasNewlyEnabledCapability(prev: ShellMenuState, next: ShellMenuState): boolean {
    return (!prev.vertical && next.vertical)
      || (!prev.horizontal && next.horizontal)
      || (!prev.accept && next.accept)
      || (!prev.back && next.back)
      || (!prev.tabs && next.tabs)
      || (!prev.pause && next.pause)
  }

  // suppress held pad inputs on page changes (all pads) or newly enabled same-page capabilities
  function syncShellScreen(pads: Gamepad[] | null, keepIndex: number | null): boolean {
    const next = readShellMenuState()
    const prev = lastShellState
    lastShellState = next
    if (!prev || !prev.screen) return false
    if (next.screen !== prev.screen) {
      if (pads === null) syncGamepads()
      for (const live of livePads.values()) suppressHeldPad(live.pad)
      clearPadMenuState()
      return true
    }
    if (hasNewlyEnabledCapability(prev, next)) {
      if (pads === null) syncGamepads()
      for (const {pad, unnamed} of livePads.values()) {
        if (pad.index !== keepIndex) suppressHeldPad(pad)
        else {
          const held: PadHolds = new Set()
          newlyEnabledPadInputs(unnamed?.latest ?? pad, prev, next, held)
          mergeSuppression(pad.index, held)
          if (unnamed) {
            newlyEnabledPadInputs(pad, prev, next, unnamed.eventHeld)
            unnamed.pending = true
          }
        }
      }
    }
    return false
  }

  function pollPadMenu(input: PadInput, now: number, shell: ShellMenuState, pads: Gamepad[]): void {
    const {dirs, confirmDown, backDown, tabPrev, tabNext, pauseDown} = input
    const commands: ReadonlyArray<readonly [MenuCommand, boolean, boolean]> = [
      ['up', dirs.up, shell.vertical],
      ['down', dirs.down, shell.vertical],
      ['left', dirs.left, shell.horizontal],
      ['right', dirs.right, shell.horizontal],
      ['accept', confirmDown, shell.accept],
      ['back', backDown, shell.back],
      ['tabPrev', tabPrev, shell.tabs],
      ['tabNext', tabNext, shell.tabs],
      ['pause', pauseDown, shell.pause],
    ]
    for (const [command, pressed, enabled] of commands) {
      // syncShellScreen suppresses newly enabled holds per device. don't latch ignored commands by slot
      if (!pressed || !enabled) {
        padMenuDown.delete(command)
        padMenuRepeatAt.delete(command)
        continue
      }
      notifyDevice('gamepad')
      if (!padMenuDown.has(command)) {
        padMenuDown.add(command)
        if (REPEATABLE_MENU_COMMANDS.has(command)) padMenuRepeatAt.set(command, now + MENU_REPEAT_DELAY_MS)
        hooks.navigate(command)
        if (!syncMenuTransition()) return
        if (syncShellScreen(pads, input.pad.index)) return
        continue
      }
      if (REPEATABLE_MENU_COMMANDS.has(command)) {
        const nextAt = padMenuRepeatAt.get(command) ?? Infinity
        if (now >= nextAt) {
          padMenuRepeatAt.set(command, now + MENU_REPEAT_INTERVAL_MS)
          hooks.navigate(command)
          if (!syncMenuTransition()) return
          if (syncShellScreen(pads, input.pad.index)) return
        }
      }
    }
  }

  function setPadVmAction(vmKey: string, sourceId: string, active: boolean): void {
    if (active) pressVmKey(vmKey, sourceId)
    else releaseSource(sourceId)
  }

  // hand off a continuous gameplay hold before disconnect clears its raw sampler bit
  function preserveOverlappingHolds(index: number): void {
    if (blurred || document.hidden || pendingRebind || !settings.controller || wasInMenu || hooks.inMenu()) return
    const pads = listConnectedGamepads().filter(pad => {
      const live = livePads.get(pad.index)
      return pad.index !== index && !retiredPoll(pad) && !blockedByDisconnect.has(pad.index) &&
        live && compatiblePadId(live.id, pad.id)
    })
    if (!pads.length || readVmMode() !== 'play' || isOverActive()) return
    // save the sampled directions before selecting among remaining pads updates their live inputs
    if (droppedChord) syncTapState()
    const next = selectGamepad(pads, false, 'play', false)
    if (!next?.active) return
    transferGameplayHolds(index, next)
  }

  function transferGameplayHolds(index: number, next: PadInput): void {
    const transfer = (key: string, action: string, pressed: boolean) => {
      // expose both halves of a chord before the next sample, even on a post-poll disconnect
      if (pressed) {
        pressVmKey(key, 'pad:' + next.pad.index + ':' + action)
        const survivor: TapOwner = `pad:${next.pad.index}`
        const live = livePads.get(next.pad.index)
        const saved = replacementPair?.directions[TAP_DIRECTIONS.indexOf(key)]
        if (replacementPair && saved?.owners.includes(survivor) && live?.jumpSince === replacementPair.frame - 1) {
          saved.hold = vmSources.get(key)
        }
        carryDirection(key, survivor)
        if (isQueuedVmKey(key)) {
          const state = keyStates[key]
          if (key === 'ArrowDown' && !state.lastRaw && lastSampleFrame !== null && replacementPair?.down &&
              replacementPair.pad === `pad:${index}` && live?.downSince === replacementPair.frame - 1) {
            replacementPair.exposedDownFrame = lastSampleFrame + 1
          }
          const since = key === 'z' ? live?.jumpSince : live?.boostSince
          // a second press on the surviving pad needs a fresh sample after the masked jump is restored
          if (key === 'z' && replacementPair?.jump === survivor && since !== replacementPair.frame - 1 &&
              state.dropped && state.holdOwner === `pad:${index}`) replacementPair.jumpRepressed = true
          if (state.dropped && state.holdOwner === `pad:${index}` && since !== undefined &&
              state.droppedAt !== undefined && lastSampleFrame !== null && since < lastSampleFrame) {
            if (since < state.droppedAt) state.holdOwner = survivor
            else if (key === 'z' && ((replacementPair?.jump === survivor && since === replacementPair.frame - 1) ||
                (droppedChord && since === droppedBoostFrame && keyStates.x.holdOwner === 'key'))) {
              if (replacementPair?.pad === state.holdOwner) replacementPair.jump = survivor
              state.holdOwner = survivor
              droppedChord = false
            }
          }
          if (!state.dropped && state.sampledHold === vmSources.get(key)) {
            if (state.holdOwner === `pad:${index}`) {
              if (key === 'x' && !state.activeTap && readStageBool('s3k_boost_wait') &&
                  !waitingBoostPads.includes(state.holdOwner)) waitingBoostPads.push(state.holdOwner)
              state.holdOwner = survivor
            }
            if (state.activeTap) shareTapSlot(state.activeTap, key, survivor)
          }
        }
        activePadIndex = next.pad.index
      }
    }
    transfer('z', 'jump', next.confirmDown)
    transfer('x', 'boost', next.backDown)
    transfer('ArrowLeft', 'left', next.dirs.left)
    transfer('ArrowRight', 'right', next.dirs.right)
    transfer('ArrowUp', 'up', next.dirs.up)
    transfer('ArrowDown', 'down', next.dirs.down)
  }

  function pollPadGameplay(input: PadInput, mode: string, over: boolean): void {
    const {pad, dirs, confirmDown, backDown, pauseDown, nativeEnter} = input
    if (input.active) notifyDevice('gamepad')
    const prefix = 'pad:' + pad.index + ':'

    setPadVmAction('ArrowLeft', prefix + 'left', dirs.left)
    setPadVmAction('ArrowRight', prefix + 'right', dirs.right)
    setPadVmAction('ArrowUp', prefix + 'up', dirs.up)
    setPadVmAction('ArrowDown', prefix + 'down', dirs.down)
    setPadVmAction('z', prefix + 'jump', confirmDown)
    setPadVmAction('x', prefix + 'boost', backDown)

    if (NATIVE_MENU_MODES.has(mode) || over) {
      setPadVmAction('Enter', prefix + 'pause', nativeEnter)
      padPausePrev = pauseDown
      return
    }
    releaseSource(prefix + 'pause')
    const pauseEdge = pauseDown && !padPausePrev
    padPausePrev = pauseDown
    if (pauseEdge && mode !== 'code' && mode !== 'clear' && !readStageBool('s3k_zone_carry')) {
      suppressHeldPad(pad)
      hooks.navigate('pause')
      syncMenuTransition()
    }
  }

  // a connected object can still show releases while hidden. only a current poll may start an action
  function releaseHiddenInputs(input: PadInput, inMenu: boolean): void {
    const {pad, dirs, confirmDown, backDown, tabPrev, tabNext, pauseDown, nativeEnter} = input
    if (inMenu) {
      const held: Partial<Record<MenuCommand, boolean>> = {
        ...dirs, accept: confirmDown, back: backDown, tabPrev, tabNext, pause: pauseDown,
      }
      for (const command of padMenuDown) {
        if (held[command]) continue
        padMenuDown.delete(command)
        padMenuRepeatAt.delete(command)
      }
    } else {
      const held = {...dirs, jump: confirmDown, boost: backDown, pause: nativeEnter}
      for (const [action, down] of Object.entries(held)) {
        if (!down) releaseSource('pad:' + pad.index + ':' + action)
      }
    }
    if (!pauseDown) padPausePrev = false
  }

  function pollGamepadFrame(now: number): void {
    if (disposed) return
    rafId = requestAnimationFrame(pollGamepadFrame)
    const inMenu = syncMenuTransition()
    if (blurred || document.hidden) {
      cancelPadOwner('pad', true)
      return
    }
    const pads = syncGamepads()
    if (pendingRebind) {
      pollRebindPad(pads)
      return
    }
    const mode = inMenu ? '' : readVmMode()
    // settings.controller only gates gameplay; shell and native menu/code screens stay pad-navigable
    if (!settings.controller && !inMenu && !isNativeMenuMode(mode)) {
      activePadIndex = null
      cancelPadOwner('pad', true)
      return
    }
    if (inMenu) syncShellScreen(pads, null)
    else lastShellState = null
    const shell = inMenu ? (lastShellState ?? readShellMenuState()) : DEFAULT_SHELL_MENU
    const over = !inMenu && (pads.length > 0 || activePadIndex !== null) && isOverActive()
    // save the first re-press sample before another idle frame can replace its steering or eligibility
    const tail = trackedTaps.at(-1)
    if ((pads.length && trackedTaps.length === MAX_QUEUED_TAPS) || (droppedChord && !replacementPair) ||
        (tail?.promotion?.bridge && tail.promotion.position.frame === lastSampleFrame) ||
        (tail?.waitingBoost && tail.position?.frame === lastSampleFrame)) syncTapState()
    // a retired snapshot can hide the active controller while the other pad's hold continues
    const obscured = activePadIndex !== null && livePads.get(activePadIndex)?.seenInPoll &&
      !pads.some(item => item.index === activePadIndex)
    if (obscured && activePadIndex !== null) {
      const live = livePads.get(activePadIndex)
      if (live) releaseHiddenInputs(readPadInput(live.pad, inMenu, mode, over, shell), inMenu)
    }
    if (pads.length === 1 && !obscured) {
      const live = livePads.get(pads[0].index)
      if (live) live.jumpSince = live.boostSince = live.downSince = undefined
    }
    const input = selectGamepad(pads, inMenu, mode, over, shell, obscured)
    if (!input) return
    const {pad} = input
    if (activePadIndex !== null && pad.index !== activePadIndex) {
      const previous = activePadIndex
      if (obscured && (padMenuDown.size || padPausePrev || hasSourcesMatching(`pad:${previous}`))) return
      if (replacementPair) syncTapState()
      if (replacementPair?.pad === 'pad:' + previous && replacementPair.jump === 'pad:' + pad.index &&
          input.confirmDown && !keyStates.z.lastRaw && lastSampleFrame !== null &&
          livePads.get(pad.index)?.jumpSince === replacementPair.frame - 1) {
        replacementPair.exposedJumpFrame = lastSampleFrame + 1
      }
      if (!inMenu && mode === 'play' && !over) transferGameplayHolds(previous, input)
      releasePadInputs(previous)
    }
    activePadIndex = pad.index
    if (inMenu) pollPadMenu(input, now, shell, pads)
    else pollPadGameplay(input, mode, over)
  }

  function onBlur(): void {
    if (disposed) return
    blurred = true
    heldKeyCodes.clear()
    suppressedCodes.clear()
    cancelRebind()
    release()
    hooks.blur()
  }

  function onFocus(): void {
    if (disposed || document.hidden) return
    // only a pad release caused by focus can end a shared hold here. keyboard releases wait for the next sample
    const padHolds = QUEUED_VM_KEYS.filter(key =>
      keyStates[key].sampledHold === vmSources.get(key) && matchesOwner(sourceForHold(key), 'pad'))
    resetPadInputs()
    // old queued rows survive a released hold. a boost can still be waiting for a chord without a row
    if (!blurred && padHolds.length && syncTapState()) {
      for (const key of padHolds) {
        const state = keyStates[key]
        const {wait} = QUEUED_VM_FIELDS[key]
        if (state.lastRaw && state.holdOwner === 'key' && !vmSources.has(key) && !state.activeTap &&
            !(wait && readStageBool(wait))) clearSampledHold(key)
      }
    }
    blurred = false
    hooks.focus?.()
  }

  function onVisibilityChange(): void {
    if (disposed) return
    if (document.hidden) {
      heldKeyCodes.clear()
      suppressedCodes.clear()
      cancelRebind()
      release()
      if (!blurred) {
        blurred = true
        hooks.blur()
      }
    } else if (document.hasFocus()) {
      onFocus()
    }
  }

  function onGamepadConnected(event: GamepadEvent): void {
    if (disposed) return
    const pad = event?.gamepad
    const index = pad?.index
    if (!pad || typeof index !== 'number' || !Number.isInteger(index)) return
    const id = pad.id ?? ''
    retiredPolls.delete(pad)
    blankPolls.delete(pad)
    namedPolls.delete(pad)
    // a replacement can connect while the old pad is still in the browser's poll
    const blocked = blockedByDisconnect.get(index)
    if (blocked !== undefined && compatiblePadId(blocked, id)) blockedByDisconnect.delete(index)
    const live = livePads.get(index)
    if (live) {
      live.id ||= live.pad.id
      if (live.pad === pad || live.connectPad === pad) {
        // a replacement may have been polled before its own connection event arrived
        if (live.pad === pad && live.connectPad !== pad && (id || live.connectPad)) {
          confirmNamed(live, pad)
          live.id = id
          retireBlanks(live, pad)
        }
        live.id ||= id
        if (live.id) retireBlanks(live, pad)
        live.sawConnectEvent = true
        return
      }
      // a poll can see a new pad before its own gamepadconnected event fires
      const current = listConnectedGamepads().find(item => item.index === index)
      if (current && !live.missed && !live.sawConnectEvent && live.pad.connected && compatiblePadId(live.id, id) &&
          compatiblePadId(live.id || id, current.id)) {
        live.sawConnectEvent = true
        live.connectPad = pad
        if (live.id && id) live.awaitingNamed = new Set()
        if (!live.id && id) {
          // focus may predate the connect event. shared holds expire if the two devices prove distinct
          const suppressed = suppressedPadInputs.get(index)
          const sharedHeld = suppressed && new Set(suppressed)
          if (sharedHeld) removeReleasedInputs(pad, sharedHeld)
          const latest = current.id ? live.pad : current
          live.unnamed = {
            pad: live.pad, latest, latestHeld: heldPadInputs(latest), sharedHeld, eventHeld: new Set(), pending: false,
          }
          live.pad = pad
          live.seenInPoll = false
        }
        live.id ||= id || current.id || ''
        return
      }
      if (current?.id && !compatiblePadId(current.id, id)) live.id ||= current.id
      // two devices can share a name. reject the retired objects without blocking the replacement's id
      retiredPolls.add(live.pad)
      if (live.connectPad) retiredPolls.add(live.connectPad)
      if (live.unnamed && live.unnamed.pad !== pad) retiredPolls.add(live.unnamed.pad)
      if (live.unnamed && live.unnamed.latest !== pad) retiredPolls.add(live.unnamed.latest)
      disconnectPad(live, 'poll')
      if (!compatiblePadId(live.id, id)) blockStalePolledPad(index, live.id)
    }
    registerLivePad({
      pad,
      connectPad: pad,
      id,
      sawConnectEvent: true,
      seenInPoll: false,
    })
  }

  function onGamepadDisconnected(event: GamepadEvent): void {
    if (disposed) return
    const pad = event?.gamepad
    const index = pad?.index
    if (!pad || typeof index !== 'number' || !Number.isInteger(index)) return
    const id = pad.id ?? ''
    const live = livePads.get(index)
    const pending = pendingDisconnects.get(index)

    if (pending) {
      const last = pending.at(-1)
      if (!live && last?.connectPad?.connected && last.connectPad !== pad && last.connectPad.id === id &&
          !pending.some(entry => entry.connectPad === pad)) {
        retiredPolls.add(pad)
        return
      }
      const exactIdx = pending.findIndex(entry => entry.pad === pad || entry.connectPad === pad)
      if (exactIdx >= 0) {
        consumePendingDisconnect(index, exactIdx)
        // a reconnected object may still have a removal pending from an earlier turn in this slot
        if (live?.pad !== pad && live?.connectPad !== pad) return
      }
    }

    if (retiredPoll(pad)) return
    // a stale poll can land after the connection event, even if its disconnect comes after the new poll
    if (live?.connectPad?.connected && live.connectPad !== pad && !live.unnamed &&
        (live.awaitingNamed || live.connectPad.id) && (live.pad === pad || samePollGroup(live, pad))) {
      if (live.pad === pad || live.awaitingNamed) {
        live.awaitingNamed ??= live.eventHeld
        promoteNamed(live, live.connectPad)
      } else retiredPolls.add(pad)
      return
    }
    if (live?.unnamed && (live.unnamed.pad === pad || live.blanks && blankPolls.get(pad) === live.blanks)) {
      splitUnnamedPad(live, id, true)
      return
    }
    if (live && (live.pad === pad || live.connectPad === pad)) {
      disconnectPad(live, pad)
      return
    }

    // match delayed disconnect events against earlier poll-observed removals without dropping a same-id replacement
    if (pending) {
      // match a known name before consuming a removal whose name was unavailable
      const named = pending.findIndex(entry => entry.id === id)
      const idIdx = named >= 0 ? named : pending.findIndex(entry => compatiblePadId(entry.id, id))
      if (idIdx >= 0) {
        const polledNow = listConnectedGamepads().find(item => item.index === index)
        const liveStillPresent = Boolean(live && (
          !live.seenInPoll
            ? live.pad.connected
            : polledNow && compatiblePadId(live.id, polledNow.id)
        ))
        if (!live || liveStillPresent) {
          consumePendingDisconnect(index, idIdx)
          retiredPolls.add(pad)
          return
        }
      }
    }

    retiredPolls.add(pad)
    if (live && !compatiblePadId(live.id, id)) {
      if (live.unnamed) splitUnnamedPad(live, id, true)
      return
    }
    // an unknown disconnect cannot displace a still connected, explicitly announced device
    if (live && live.connectPad === live.pad && live.pad.connected) return
    if (live) {
      disconnectPad(live, pad)
    } else {
      blockStalePolledPad(index, id)
    }
  }

  function apply(next: Record<string, any>): void {
    if (!next || typeof next !== 'object') return
    let bindingsChanged = false
    if (typeof next.deadZone === 'number' && Number.isFinite(next.deadZone)) {
      settings.deadZone = clampDeadZone(next.deadZone)
    }
    if (typeof next.vibration === 'boolean') settings.vibration = next.vibration
    const controllerChanged = typeof next.controller === 'boolean' && settings.controller !== next.controller
    if (controllerChanged) settings.controller = next.controller
    const keyFields = ['keyJump', 'keyBoost', 'keyLeft', 'keyRight', 'keyUp', 'keyDown', 'keyPause'] as const
    for (const field of keyFields) {
      if (typeof next[field] === 'string' && next[field].length > 0 && settings[field] !== next[field]) {
        settings[field] = next[field]
        bindingsChanged = true
      }
    }
    const padFields = ['padJump', 'padBoost', 'padPause'] as const
    for (const field of padFields) {
      if (typeof next[field] === 'number' && Number.isInteger(next[field]) && next[field] >= 0 && settings[field] !== next[field]) {
        settings[field] = next[field]
        bindingsChanged = true
      }
    }
    if (bindingsChanged) release()
    else if (controllerChanged) resetPadInputs()
    syncMenuTransition()
  }

  function rebind(action: string, pad: boolean): Promise<string | number | null> {
    if (disposed) return Promise.resolve(null)
    cancelRebind()
    release()
    return new Promise(resolve => {
      pendingRebind = {action, pad, resolve}
    })
  }

  function rumble(): void {
    if (disposed || !settings.vibration || !settings.controller) return
    const inMenu = hooks.inMenu()
    const shell = inMenu ? readShellMenuState() : DEFAULT_SHELL_MENU
    const input = selectGamepad(
      listConnectedGamepads().filter(currentPoll),
      inMenu,
      inMenu ? '' : readVmMode(),
      !inMenu && isOverActive(),
      shell,
    )
    if (input) triggerGamepadRumble(input.pad)
  }

  function dispose(): void {
    if (disposed) return
    disposed = true
    cancelRebind()
    release()
    heldKeyCodes.clear()
    suppressedCodes.clear()
    livePads.clear()
    pendingDisconnects.clear()
    blockedByDisconnect.clear()
    suppressedPadInputs.clear()
    if (rafId && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(rafId)
      rafId = 0
    }
    if (typeof window !== 'undefined') {
      window.removeEventListener('keydown', onKeyDown, true)
      window.removeEventListener('keyup', onKeyUp, true)
      window.removeEventListener('blur', onBlur)
      window.removeEventListener('focus', onFocus)
      window.removeEventListener('gamepadconnected', onGamepadConnected)
      window.removeEventListener('gamepaddisconnected', onGamepadDisconnected)
    }
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }

  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', onKeyDown, true)
    window.addEventListener('keyup', onKeyUp, true)
    window.addEventListener('blur', onBlur)
    window.addEventListener('focus', onFocus)
    window.addEventListener('gamepadconnected', onGamepadConnected)
    window.addEventListener('gamepaddisconnected', onGamepadDisconnected)
  }
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', onVisibilityChange)
  }
  if (typeof requestAnimationFrame === 'function') {
    rafId = requestAnimationFrame(pollGamepadFrame)
  }

  return {apply, release, rebind, rumble, dispose}
}
