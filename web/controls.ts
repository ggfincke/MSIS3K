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
  padBaseline: Map<number, Set<number>>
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

const NATIVE_MENU_MODES = new Set(['pause', 'options', 'controls', 'acts', 'title'])
const REPEATABLE_MENU_COMMANDS = new Set<MenuCommand>(['up', 'down', 'left', 'right'])
const REBIND_IGNORED_CODES = new Set(['MetaLeft', 'MetaRight', 'OSLeft', 'OSRight'])
const TEXT_INPUT_TYPES = new Set(['text', 'search', 'url', 'tel', 'email', 'password', 'number'])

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

// finding a variable by name walks thousands of them, so each one found is kept & read live
// * a miss isn't kept, since the project loads after the controls are made
function createStageReader(vm: any): (name: string) => any {
  const found = new Map<string, {value: any}>()
  return name => {
    let variable = found.get(name)
    if (!variable) {
      variable = vm?.runtime?.getTargetForStage?.()?.lookupVariableByNameAndType?.(name, '')
      if (variable) found.set(name, variable)
    }
    return variable?.value
  }
}

// map a keyboard press to a menu navigation command when the shell menu is active
export function menuCommandForKey(code: string, shiftKey: boolean, settings: ControlSettings): MenuCommand | null {
  if (code === 'Tab') return shiftKey ? 'tabPrev' : 'tabNext'
  if (code === 'BracketLeft' || code === 'PageUp') return 'tabPrev'
  if (code === 'BracketRight' || code === 'PageDown') return 'tabNext'
  if (code === 'ArrowUp' || code === 'KeyW') return 'up'
  if (code === 'ArrowDown' || code === 'KeyS') return 'down'
  if (code === 'ArrowLeft' || code === 'KeyA') return 'left'
  if (code === 'ArrowRight' || code === 'KeyD') return 'right'
  if (code === 'Enter' || code === 'Space' || code === 'KeyZ') return 'accept'
  if (code === 'Escape' || code === 'Backspace' || code === 'KeyX') return 'back'
  if (code === 'KeyR') return 'restart'
  if (code === 'KeyQ') return 'quit'
  if (code === settings.keyPause) return 'pause'
  if (code === settings.keyUp) return 'up'
  if (code === settings.keyDown) return 'down'
  if (code === settings.keyLeft) return 'left'
  if (code === settings.keyRight) return 'right'
  if (code === settings.keyJump) return 'accept'
  if (code === settings.keyBoost) return 'back'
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
    const nativeKey = NATIVE_CODE_KEYS[code]
    if (nativeKey) return {kind: 'vm', key: nativeKey}
    const bound = boundGameplayVmKey(code, settings)
    return bound ? {kind: 'vm', key: bound} : null
  }
  if (NATIVE_MENU_MODES.has(mode)) {
    const nativeKey = NATIVE_MENU_KEYS[code]
    if (nativeKey) return {kind: 'vm', key: nativeKey}
    if (code === settings.keyPause) return {kind: 'vm', key: 'Enter'}
    const bound = boundGameplayVmKey(code, settings)
    return bound ? {kind: 'vm', key: bound} : null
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

function listConnectedGamepads(): Gamepad[] {
  if (typeof navigator === 'undefined' || typeof navigator.getGamepads !== 'function') return []
  const raw = navigator.getGamepads()
  if (!raw) return []
  const pads: Gamepad[] = []
  for (let i = 0; i < raw.length; i++) {
    const pad = raw[i]
    if (pad && pad.connected) pads.push(pad)
  }
  return pads
}

function hasGamepadActivity(pad: Gamepad, threshold: number): boolean {
  for (let i = 0; i < pad.buttons.length; i++) {
    if (isButtonDown(pad.buttons[i])) return true
  }
  return Math.abs(pad.axes[0] ?? 0) > threshold || Math.abs(pad.axes[1] ?? 0) > threshold
}

// prefer a pad w/ live input so a second controller or ghost linux hid device doesn't lock out play
function selectGamepad(pads: Gamepad[], activeIndex: number | null, threshold: number): Gamepad | null {
  for (const pad of pads) {
    if (hasGamepadActivity(pad, threshold)) return pad
  }
  if (activeIndex !== null) {
    const current = pads.find(pad => pad.index === activeIndex)
    if (current) return current
  }
  return pads.find(pad => pad.mapping === 'standard') ?? pads[0] ?? null
}

function readPadDirections(pad: Gamepad, threshold: number) {
  const x = pad.axes[0] ?? 0
  const y = pad.axes[1] ?? 0
  return {
    up: isButtonDown(pad.buttons[12]) || y < -threshold,
    down: isButtonDown(pad.buttons[13]) || y > threshold,
    left: isButtonDown(pad.buttons[14]) || x < -threshold,
    right: isButtonDown(pad.buttons[15]) || x > threshold,
  }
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

function snapshotPressedPadButtons(pads: Gamepad[]): Map<number, Set<number>> {
  const baseline = new Map<number, Set<number>>()
  for (const pad of pads) {
    const held = new Set<number>()
    for (let i = 0; i < pad.buttons.length; i++) {
      if (isButtonDown(pad.buttons[i])) held.add(i)
    }
    baseline.set(pad.index, held)
  }
  return baseline
}

export function createControls(vm: any, hooks: ControlHooks): Controls {
  const settings: ControlSettings = {...DEFAULT_SETTINGS}
  // refcount each vm key by input source so keyboard & gamepad never cancel each other mid-hold
  const vmSources = new Map<string, Set<string>>()
  const heldKeyCodes = new Set<string>()
  const suppressedCodes = new Set<string>()
  const suppressedPadButtons = new Set<number>()
  const padMenuDown = new Set<MenuCommand>()
  const padMenuRepeatAt = new Map<MenuCommand, number>()

  let activePadIndex: number | null = null
  let padPausePrev = false
  let lastDevice: InputDevice | null = null
  let wasInMenu = Boolean(hooks.inMenu())
  let blurred = false
  let disposed = false
  let rafId = 0
  let pendingRebind: PendingRebind | null = null

  const threshold = (): number => clampDeadZone(settings.deadZone) / 100
  const readStageVar = createStageReader(vm)

  function readVmMode(): string {
    const mode = readStageVar('mode')
    return typeof mode === 'string' ? mode : 'play'
  }

  function notifyDevice(name: InputDevice): void {
    if (lastDevice === name) return
    lastDevice = name
    hooks.device(name)
  }

  function postVm(key: string, isDown: boolean): void {
    vm?.postIOData?.('keyboard', {key, isDown})
  }

  function pressVmKey(vmKey: string, source: string): void {
    let sources = vmSources.get(vmKey)
    if (!sources) {
      sources = new Set()
      vmSources.set(vmKey, sources)
    }
    const wasDown = sources.size > 0
    sources.add(source)
    if (!wasDown) postVm(vmKey, true)
  }

  function releaseSource(source: string): void {
    for (const [vmKey, sources] of vmSources) {
      if (!sources.delete(source)) continue
      if (sources.size === 0) {
        vmSources.delete(vmKey)
        postVm(vmKey, false)
      }
    }
  }

  function releaseSourcesByPrefix(prefix: string): void {
    for (const [vmKey, sources] of vmSources) {
      let changed = false
      for (const source of sources) {
        if (source.startsWith(prefix)) {
          sources.delete(source)
          changed = true
        }
      }
      if (changed && sources.size === 0) {
        vmSources.delete(vmKey)
        postVm(vmKey, false)
      }
    }
  }

  function clearPadMenuState(): void {
    padMenuDown.clear()
    padMenuRepeatAt.clear()
  }

  function releasePadInputs(): void {
    releaseSourcesByPrefix('pad:')
    clearPadMenuState()
    suppressedPadButtons.clear()
    padPausePrev = false
  }

  function release(): void {
    for (const vmKey of vmSources.keys()) postVm(vmKey, false)
    vmSources.clear()
    suppressCurrentPadButtons(selectGamepad(listConnectedGamepads(), activePadIndex, threshold()))
    clearPadMenuState()
    padPausePrev = false
  }

  function suppressCurrentPadButtons(pad: Gamepad | null): void {
    if (!pad) return
    for (let i = 0; i < pad.buttons.length; i++) {
      if (isButtonDown(pad.buttons[i])) suppressedPadButtons.add(i)
    }
  }

  function syncMenuTransition(): boolean {
    const inMenu = Boolean(hooks.inMenu())
    if (inMenu === wasInMenu) return inMenu
    wasInMenu = inMenu
    release()
    for (const code of heldKeyCodes) suppressedCodes.add(code)
    const pad = selectGamepad(listConnectedGamepads(), activePadIndex, threshold())
    suppressCurrentPadButtons(pad)
    if (inMenu && pad) {
      const dirs = readPadDirections(pad, threshold())
      if (dirs.up) padMenuDown.add('up')
      if (dirs.down) padMenuDown.add('down')
      if (dirs.left) padMenuDown.add('left')
      if (dirs.right) padMenuDown.add('right')
    }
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
      cancelRebind()
      return
    }
    if (pendingRebind.pad || REBIND_IGNORED_CODES.has(code)) return
    suppressedCodes.add(code)
    notifyDevice('keyboard')
    const current = pendingRebind
    pendingRebind = null
    current.resolve(code)
  }

  function onKeyDown(event: KeyboardEvent): void {
    if (disposed) return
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
      const command = menuCommandForKey(code, event.shiftKey, settings)
      if (!command) {
        if (SCRATCH_PASSIVE_CODES.has(code)) event.stopImmediatePropagation()
        return
      }
      heldKeyCodes.add(code)
      event.preventDefault()
      event.stopImmediatePropagation()
      notifyDevice('keyboard')
      if (event.repeat && !REPEATABLE_MENU_COMMANDS.has(command)) return
      if (!REPEATABLE_MENU_COMMANDS.has(command)) suppressedCodes.add(code)
      hooks.navigate(command)
      syncMenuTransition()
      return
    }
    const mode = readVmMode()
    const over = Number(readStageVar('s3k_over')) > 0
    const action = resolveGameplayKey(code, settings, mode, over)
    if (!action) return
    heldKeyCodes.add(code)
    event.preventDefault()
    event.stopImmediatePropagation()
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
      if (menuCommandForKey(code, event.shiftKey, settings) || SCRATCH_PASSIVE_CODES.has(code)) {
        event.stopImmediatePropagation()
      }
      return
    }
    const mode = readVmMode()
    const over = Number(readStageVar('s3k_over')) > 0
    if (resolveGameplayKey(code, settings, mode, over)) event.stopImmediatePropagation()
  }

  function pollRebindPad(pads: Gamepad[]): void {
    if (!pendingRebind || !pendingRebind.pad) return
    for (const pad of pads) {
      let held = pendingRebind.padBaseline.get(pad.index)
      if (!held) {
        held = new Set()
        pendingRebind.padBaseline.set(pad.index, held)
      }
      for (let i = 0; i < pad.buttons.length; i++) {
        const down = isButtonDown(pad.buttons[i])
        if (!down) {
          held.delete(i)
          continue
        }
        if (held.has(i)) continue
        activePadIndex = pad.index
        suppressedPadButtons.add(i)
        notifyDevice('gamepad')
        const current = pendingRebind
        pendingRebind = null
        current.resolve(i)
        return
      }
    }
  }

  function isPadButtonActive(pad: Gamepad, index: number): boolean {
    if (!Number.isInteger(index) || index < 0 || index >= pad.buttons.length) return false
    const down = isButtonDown(pad.buttons[index])
    if (!down) {
      suppressedPadButtons.delete(index)
      return false
    }
    return !suppressedPadButtons.has(index)
  }

  function releaseClearedSuppressedButtons(pad: Gamepad): void {
    for (const index of suppressedPadButtons) {
      if (!isButtonDown(pad.buttons[index])) suppressedPadButtons.delete(index)
    }
  }

  function pollPadMenu(pad: Gamepad, now: number): void {
    const dirs = readPadDirections(pad, threshold())
    const commands: ReadonlyArray<readonly [MenuCommand, boolean]> = [
      ['up', dirs.up],
      ['down', dirs.down],
      ['left', dirs.left],
      ['right', dirs.right],
      ['accept', isPadButtonActive(pad, 0)],
      ['back', isPadButtonActive(pad, 1) || isPadButtonActive(pad, 8)],
      ['tabPrev', isPadButtonActive(pad, 4)],
      ['tabNext', isPadButtonActive(pad, 5)],
      ['pause', isPadButtonActive(pad, 9)],
    ]
    for (const [command, active] of commands) {
      if (!active) {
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
        continue
      }
      if (REPEATABLE_MENU_COMMANDS.has(command)) {
        const nextAt = padMenuRepeatAt.get(command) ?? Infinity
        if (now >= nextAt) {
          padMenuRepeatAt.set(command, now + MENU_REPEAT_INTERVAL_MS)
          hooks.navigate(command)
          if (!syncMenuTransition()) return
        }
      }
    }
  }

  function setPadVmAction(vmKey: string, sourceId: string, active: boolean): void {
    if (active) pressVmKey(vmKey, sourceId)
    else releaseSource(sourceId)
  }

  function pollPadGameplay(pad: Gamepad): void {
    const dirs = readPadDirections(pad, threshold())
    const mode = readVmMode()
    const over = Number(readStageVar('s3k_over')) > 0
    const jumpDown = isPadButtonActive(pad, settings.padJump)
    const boostDown = isPadButtonActive(pad, settings.padBoost)
    const pauseDown = isPadButtonActive(pad, settings.padPause)

    const nativeScreen = mode === 'code' || NATIVE_MENU_MODES.has(mode)
    const confirmDown = nativeScreen || over || mode === 'clear' ? isPadButtonActive(pad, 0) : jumpDown
    const backDown = nativeScreen || over ? isPadButtonActive(pad, 1) || isPadButtonActive(pad, 8) : boostDown
    const anyActive = dirs.left || dirs.right || dirs.up || dirs.down || confirmDown || backDown || pauseDown
    if (anyActive) notifyDevice('gamepad')

    setPadVmAction('ArrowLeft', 'pad:left', dirs.left)
    setPadVmAction('ArrowRight', 'pad:right', dirs.right)
    setPadVmAction('ArrowUp', 'pad:up', dirs.up)
    setPadVmAction('ArrowDown', 'pad:down', dirs.down)
    setPadVmAction('z', 'pad:jump', confirmDown)
    setPadVmAction('x', 'pad:boost', backDown)

    if (NATIVE_MENU_MODES.has(mode) || over) {
      setPadVmAction('Enter', 'pad:pause', pauseDown || isPadButtonActive(pad, 9))
      padPausePrev = pauseDown
      return
    }
    releaseSource('pad:pause')
    const pauseEdge = pauseDown && !padPausePrev
    padPausePrev = pauseDown
    if (pauseEdge && mode !== 'code') {
      suppressedPadButtons.add(settings.padPause)
      hooks.navigate('pause')
      syncMenuTransition()
    }
  }

  function pollGamepadFrame(now: number): void {
    if (disposed) return
    rafId = requestAnimationFrame(pollGamepadFrame)
    const inMenu = syncMenuTransition()
    if (blurred || document.hidden) {
      releasePadInputs()
      return
    }
    const pads = listConnectedGamepads()
    if (pendingRebind) {
      if (pendingRebind.pad) pollRebindPad(pads)
      return
    }
    if (!settings.controller && !inMenu) {
      releasePadInputs()
      return
    }
    const pad = selectGamepad(pads, activePadIndex, threshold())
    if (!pad) {
      activePadIndex = null
      releasePadInputs()
      return
    }
    activePadIndex = pad.index
    releaseClearedSuppressedButtons(pad)
    if (inMenu) pollPadMenu(pad, now)
    else pollPadGameplay(pad)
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
    suppressCurrentPadButtons(selectGamepad(listConnectedGamepads(), activePadIndex, threshold()))
    blurred = false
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
    if (activePadIndex === null) activePadIndex = event.gamepad.index
  }

  function onGamepadDisconnected(event: GamepadEvent): void {
    if (disposed) return
    if (activePadIndex === event.gamepad.index) activePadIndex = null
    releasePadInputs()
  }

  function apply(next: Record<string, any>): void {
    if (!next || typeof next !== 'object') return
    let bindingsChanged = false
    if (typeof next.deadZone === 'number' && Number.isFinite(next.deadZone)) {
      settings.deadZone = clampDeadZone(next.deadZone)
    }
    if (typeof next.vibration === 'boolean') settings.vibration = next.vibration
    if (typeof next.controller === 'boolean') {
      if (settings.controller && !next.controller && !hooks.inMenu()) releasePadInputs()
      settings.controller = next.controller
    }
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
    syncMenuTransition()
  }

  function rebind(action: string, pad: boolean): Promise<string | number | null> {
    if (disposed) return Promise.resolve(null)
    cancelRebind()
    release()
    return new Promise(resolve => {
      pendingRebind = {
        action,
        pad,
        resolve,
        padBaseline: pad ? snapshotPressedPadButtons(listConnectedGamepads()) : new Map(),
      }
    })
  }

  function rumble(): void {
    if (disposed || !settings.vibration || !settings.controller) return
    const pad = selectGamepad(listConnectedGamepads(), activePadIndex, threshold())
    if (pad) triggerGamepadRumble(pad)
  }

  function dispose(): void {
    if (disposed) return
    disposed = true
    cancelRebind()
    release()
    heldKeyCodes.clear()
    suppressedCodes.clear()
    suppressedPadButtons.clear()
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
