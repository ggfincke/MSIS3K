// web/display.ts
// manage hfr player css fitting, backing resolution, filtering, scanlines, frame cap, fullscreen & fps stats

export type ScalingMode = 'fit' | 'integer'
export type FilterMode = 'sharp' | 'smooth'

export interface DisplaySettings {
  resolution: number
  frameCap: number
  scaling: ScalingMode
  filter: FilterMode
  scanlines: number
  stats: boolean
}

export interface DisplayController {
  apply(settings: Record<string, any>): void
  fullscreen(): Promise<void>
  dispose(): void
}

interface FitBox {
  cssW: number
  cssH: number
}

interface BackingSize {
  width: number
  height: number
}

const ALLOWED_RESOLUTIONS = new Set([0, 720, 1080, 1440, 2160])
const MIN_FRAME_CAP = 60
const MAX_FRAME_CAP = 240
const RELAYOUT_DEBOUNCE_MS = 60
const STATS_INTERVAL_MS = 250
const MAX_SAMPLES = 240
const SAMPLE_WINDOW_MS = 1500
const STALL_RESET_MS = 1000
const DEFAULT_SETTINGS: DisplaySettings = {
  resolution: 0,
  frameCap: 0,
  scaling: 'fit',
  filter: 'sharp',
  scanlines: 0,
  stats: false,
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

function normalizeSettings(input: Record<string, any> | null | undefined, prev: DisplaySettings): DisplaySettings {
  if (!input || typeof input !== 'object') return {...prev}
  let resolution = prev.resolution
  if (input.resolution !== undefined) {
    const raw = Number(input.resolution)
    resolution = ALLOWED_RESOLUTIONS.has(raw) ? raw : 0
  }
  let frameCap = prev.frameCap
  if (input.frameCap !== undefined) {
    const raw = Number(input.frameCap)
    frameCap = Number.isFinite(raw) && raw > 0 ? clamp(Math.round(raw), MIN_FRAME_CAP, MAX_FRAME_CAP) : 0
  }
  const scaling: ScalingMode = input.scaling === 'integer' || input.scaling === 'fit' ? input.scaling : prev.scaling
  const filter: FilterMode = input.filter === 'smooth' || input.filter === 'sharp' ? input.filter : prev.filter
  let scanlines = prev.scanlines
  if (input.scanlines !== undefined) {
    const raw = Number(input.scanlines)
    scanlines = Number.isFinite(raw) ? clamp(raw, 0, 100) : 0
  }
  const stats = input.stats !== undefined ? Boolean(input.stats) : prev.stats
  return {resolution, frameCap, scaling, filter, scanlines, stats}
}

// compute centered css box in player content area; integer mode snaps to whole physical display pixels per stage pixel
function computeFitBox(availW: number, availH: number, stageW: number, stageH: number, scaling: ScalingMode, dpr: number): FitBox {
  if (scaling === 'integer') {
    const physW = Math.floor(availW * dpr)
    const physH = Math.floor(availH * dpr)
    const factor = Math.floor(Math.min(physW / stageW, physH / stageH))
    if (factor >= 1) {
      return {cssW: (stageW * factor) / dpr, cssH: (stageH * factor) / dpr}
    }
  }
  const scale = Math.min(availW / stageW, availH / stageH)
  return {cssW: Math.max(1, stageW * scale), cssH: Math.max(1, stageH * scale)}
}

// compute exact physical backing dimensions (auto dpr or locked 720/1080/1440/2160 height preserving stage aspect)
function computeBackingSize(cssW: number, cssH: number, stageW: number, stageH: number, resolution: number, dpr: number): BackingSize {
  if (resolution > 0) {
    return {width: Math.max(1, Math.round((resolution * stageW) / stageH)), height: resolution}
  }
  return {width: Math.max(1, Math.round(cssW * dpr)), height: Math.max(1, Math.round(cssH * dpr))}
}

// snap scanline period & dark band to physical display pixels so lines stay crisp across resolutions & dpr
function scanlineGradient(cssH: number, stageH: number, dpr: number): string {
  const rowPhys = (cssH / stageH) * dpr
  const physPeriod = Math.max(2, Math.round(rowPhys))
  const physDark = Math.max(1, Math.floor(physPeriod / 2))
  const physLight = physPeriod - physDark
  const lightPx = physLight / dpr
  const periodPx = physPeriod / dpr
  return `repeating-linear-gradient(to bottom, transparent 0, transparent ${lightPx}px, rgba(0, 0, 0, 0.75) ${lightPx}px, rgba(0, 0, 0, 0.75) ${periodPx}px)`
}

function quantile(values: number[], p: number): number {
  if (values.length === 0) return 0
  const sorted = values.slice().sort((a, b) => a - b)
  return sorted[Math.floor(p * (sorted.length - 1))]
}

function measureInnerBox(el: HTMLElement): {availW: number; availH: number; padLeft: number; padTop: number} | null {
  if (el.clientWidth <= 0 || el.clientHeight <= 0) return null
  const style = getComputedStyle(el)
  const padLeft = parseFloat(style.paddingLeft) || 0
  const padRight = parseFloat(style.paddingRight) || 0
  const padTop = parseFloat(style.paddingTop) || 0
  const padBottom = parseFloat(style.paddingBottom) || 0
  const availW = el.clientWidth - padLeft - padRight
  const availH = el.clientHeight - padTop - padBottom
  if (availW <= 0 || availH <= 0) return null
  return {availW, availH, padLeft, padTop}
}

function applyCanvasFilter(canvas: HTMLCanvasElement | null, filter: FilterMode): void {
  if (!canvas) return
  if (filter === 'smooth') {
    canvas.style.imageRendering = 'auto'
    return
  }
  canvas.style.imageRendering = 'pixelated'
  if (canvas.style.imageRendering !== 'pixelated') {
    canvas.style.imageRendering = 'crisp-edges'
  }
}

function watchDpr(onChange: () => void): () => void {
  if (typeof window.matchMedia !== 'function') return () => {}
  let active = true
  let query: MediaQueryList | null = null
  const handle = () => {
    if (!active) return
    subscribe()
    onChange()
  }
  const subscribe = () => {
    query?.removeEventListener('change', handle)
    query = window.matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`)
    query.addEventListener('change', handle)
  }
  subscribe()
  return () => {
    active = false
    query?.removeEventListener('change', handle)
    query = null
  }
}

async function toggleFullscreen(player: HTMLElement): Promise<void> {
  const doc = document as Document & {
    webkitFullscreenElement?: Element | null
    webkitExitFullscreen?: () => Promise<void> | void
  }
  const el = player as HTMLElement & {
    webkitRequestFullscreen?: () => Promise<void> | void
  }
  if (doc.fullscreenElement || doc.webkitFullscreenElement) {
    if (typeof doc.exitFullscreen === 'function') await doc.exitFullscreen()
    else if (typeof doc.webkitExitFullscreen === 'function') await doc.webkitExitFullscreen()
    return
  }
  if (typeof el.requestFullscreen === 'function') await el.requestFullscreen()
  else if (typeof el.webkitRequestFullscreen === 'function') await el.webkitRequestFullscreen()
  else throw new Error('Fullscreen is not supported in this browser')
}

// track rolling fps, frame-interval p95 & step-duration p95 without per-frame dom churn
function createStatsTracker(statsEl: HTMLElement) {
  const origHidden = statsEl.hidden
  const origDisplay = statsEl.style.display
  const starts = new Float64Array(MAX_SAMPLES)
  const deltas = new Float64Array(MAX_SAMPLES)
  const steps = new Float64Array(MAX_SAMPLES)
  let head = 0
  let count = 0
  let lastStart = 0
  let lastPaint = 0
  let visible = false

  const reset = () => {
    head = 0
    count = 0
    lastStart = 0
    lastPaint = 0
  }

  const paint = (backingW: number, backingH: number, now: number) => {
    if (!visible) return
    lastPaint = now
    const resLabel = backingW > 0 && backingH > 0 ? `${backingW}x${backingH}` : '--'
    if (count < 2) {
      statsEl.textContent = `-- steps/s · p95 -- ms · step p95 -- ms · ${resLabel}`
      return
    }
    const newestIdx = (head - 1 + MAX_SAMPLES) % MAX_SAMPLES
    const newestStart = starts[newestIdx]
    const frameDeltas: number[] = []
    const stepDurs: number[] = []
    let oldestStart = newestStart
    let windowCount = 0
    for (let i = 0; i < count; i++) {
      const idx = (newestIdx - i + MAX_SAMPLES) % MAX_SAMPLES
      const t = starts[idx]
      if (i > 0 && newestStart - t > SAMPLE_WINDOW_MS) break
      oldestStart = t
      windowCount++
      stepDurs.push(steps[idx])
      if (deltas[idx] > 0) frameDeltas.push(deltas[idx])
    }
    const spanMs = newestStart - oldestStart
    const fps = windowCount > 1 && spanMs > 0 ? ((windowCount - 1) * 1000) / spanMs : 0
    const frameP95 = quantile(frameDeltas, 0.95)
    const stepP95 = quantile(stepDurs, 0.95)
    statsEl.textContent = `${fps.toFixed(1)} steps/s · p95 ${frameP95.toFixed(1)} ms · step p95 ${stepP95.toFixed(1)} ms · ${resLabel}`
  }

  const setVisible = (next: boolean, backingW: number, backingH: number) => {
    const changed = next !== visible
    visible = next
    statsEl.hidden = !visible
    statsEl.style.display = visible ? origDisplay : 'none'
    if (visible && changed) {
      reset()
      paint(backingW, backingH, performance.now())
    }
  }

  const record = (started: number, stepMs: number, backingW: number, backingH: number) => {
    if (!visible) return
    const dt = lastStart > 0 ? started - lastStart : 0
    if (dt > STALL_RESET_MS) {
      reset()
    }
    starts[head] = started
    deltas[head] = lastStart > 0 && dt <= STALL_RESET_MS ? dt : 0
    steps[head] = stepMs
    head = (head + 1) % MAX_SAMPLES
    if (count < MAX_SAMPLES) count++
    lastStart = started
    if (started - lastPaint >= STATS_INTERVAL_MS) {
      paint(backingW, backingH, started)
    }
  }

  const dispose = () => {
    statsEl.hidden = origHidden
    statsEl.style.display = origDisplay
  }

  return {setVisible, record, paint, reset, dispose}
}

// gate frameLoop.stepCallback at display cadence for framerate 0 without touching runtime._step or switching to setInterval
// * parent code may wrap vm.runtime._step after createDisplay; gating here ensures skipped rafs never invoke it
function createFramePacer(frameLoop: any, onStep: (started: number, stepMs: number) => void) {
  if (!frameLoop || typeof frameLoop.stepCallback !== 'function') {
    return {setCap: (_cap: number) => {}, dispose: () => {}}
  }
  const origStepCallback = frameLoop.stepCallback
  let cap = 0
  let disposed = false
  let lastRafAt = 0
  let rafPeriod = 1000 / 60
  let nextStepAt = 0

  const shouldStep = (now: number): boolean => {
    if (cap <= 0 || frameLoop.framerate !== 0) {
      nextStepAt = 0
      return true
    }
    if (lastRafAt > 0) {
      const rafDt = now - lastRafAt
      if (rafDt >= 2 && rafDt <= 50) {
        rafPeriod = rafPeriod * 0.85 + rafDt * 0.15
      }
    }
    lastRafAt = now
    const targetPeriod = 1000 / cap
    if (nextStepAt === 0 || now - nextStepAt > Math.max(250, targetPeriod * 4)) {
      nextStepAt = now + targetPeriod
      return true
    }
    // step on whichever vblank is closer to the ideal deadline so minor vblank jitter never drops frames
    if (now + rafPeriod * 0.5 < nextStepAt) return false
    nextStepAt += targetPeriod
    if (nextStepAt <= now) nextStepAt = now + targetPeriod
    return true
  }

  const wrappedStepCallback = () => {
    if (disposed) {
      origStepCallback()
      return
    }
    const started = performance.now()
    if (!shouldStep(started)) return
    origStepCallback()
    onStep(started, performance.now() - started)
  }

  frameLoop.stepCallback = wrappedStepCallback
  if (frameLoop.running && typeof frameLoop._restart === 'function') {
    frameLoop._restart()
  }

  return {
    setCap(nextCap: number) {
      if (nextCap !== cap) {
        cap = nextCap
        nextStepAt = 0
      }
    },
    dispose() {
      disposed = true
      if (frameLoop.stepCallback === wrappedStepCallback) {
        frameLoop.stepCallback = origStepCallback
      }
    },
  }
}

function createScanlinesOverlay(app: HTMLElement): HTMLDivElement {
  const overlay = document.createElement('div')
  overlay.className = 'msis3-scanlines'
  overlay.setAttribute('aria-hidden', 'true')
  overlay.style.position = 'absolute'
  overlay.style.inset = '0'
  overlay.style.pointerEvents = 'none'
  overlay.style.zIndex = '10'
  overlay.style.display = 'none'
  app.appendChild(overlay)
  return overlay
}

export function createDisplay(scaffold: any, player: HTMLElement, app: HTMLElement, stats: HTMLElement): DisplayController {
  const canvas: HTMLCanvasElement | null = scaffold?._canvas ?? scaffold?.renderer?.canvas ?? app.querySelector('canvas')
  const origPlayerPosition = player.style.position
  const origAppStyle = {
    position: app.style.position,
    left: app.style.left,
    top: app.style.top,
    width: app.style.width,
    height: app.style.height,
    overflow: app.style.overflow,
    isolation: app.style.isolation,
  }
  const origCanvasFilter = canvas ? canvas.style.imageRendering : ''
  const origRelayout = typeof scaffold?.relayout === 'function' ? scaffold.relayout : null

  if (getComputedStyle(player).position === 'static') {
    player.style.position = 'relative'
  }
  app.style.overflow = 'hidden'
  app.style.isolation = 'isolate'

  const scanlinesEl = createScanlinesOverlay(app)
  const statsTracker = createStatsTracker(stats)

  let state: DisplaySettings = {...DEFAULT_SETTINGS}
  let laidOut = false
  let backingW = canvas?.width ?? 0
  let backingH = canvas?.height ?? 0
  let relayoutTimer: ReturnType<typeof setTimeout> | null = null
  let disposed = false

  const framePacer = createFramePacer(scaffold?.vm?.runtime?.frameLoop, (started, stepMs) => {
    statsTracker.record(started, stepMs, backingW, backingH)
  })

  const updateScanlines = (cssH: number, stageH: number, dpr: number) => {
    if (state.scanlines <= 0) {
      scanlinesEl.style.display = 'none'
      return
    }
    scanlinesEl.style.display = 'block'
    scanlinesEl.style.opacity = String(state.scanlines / 100)
    scanlinesEl.style.backgroundImage = scanlineGradient(cssH, stageH, dpr)
  }

  const layoutNow = () => {
    if (disposed) return
    if (relayoutTimer !== null) {
      clearTimeout(relayoutTimer)
      relayoutTimer = null
    }
    const box = measureInnerBox(player)
    laidOut = Boolean(box)
    if (!box) return
    const stageW = scaffold?.vm?.runtime?.stageWidth || scaffold?.width || 640
    const stageH = scaffold?.vm?.runtime?.stageHeight || scaffold?.height || 360
    const dpr = window.devicePixelRatio || 1
    const {cssW, cssH} = computeFitBox(box.availW, box.availH, stageW, stageH, state.scaling, dpr)
    const left = Math.round((box.padLeft + (box.availW - cssW) / 2) * dpr) / dpr
    const top = Math.round((box.padTop + (box.availH - cssH) / 2) * dpr) / dpr

    app.style.position = 'absolute'
    app.style.left = `${left}px`
    app.style.top = `${top}px`
    app.style.width = `${cssW}px`
    app.style.height = `${cssH}px`

    // sync scaffolding's layer geometry & mouse hit rect directly so its resize hook cannot clobber our backing size
    if (scaffold?._layers) {
      scaffold._layers.style.transform = ''
      scaffold._layers.style.width = `${cssW}px`
      scaffold._layers.style.height = `${cssH}px`
      scaffold.layersRect = scaffold._layers.getBoundingClientRect()
    }
    if (scaffold?._overlays) {
      scaffold._overlays.style.transform = `scale(${cssW / stageW}, ${cssH / stageH})`
    }

    const backing = computeBackingSize(cssW, cssH, stageW, stageH, state.resolution, dpr)
    backingW = backing.width
    backingH = backing.height
    if (typeof scaffold?.renderer?.resize === 'function') {
      scaffold.renderer.resize(backingW / dpr, backingH / dpr)
    }

    applyCanvasFilter(canvas, state.filter)
    updateScanlines(cssH, stageH, dpr)
    statsTracker.paint(backingW, backingH, performance.now())
  }

  const scheduleRelayout = () => {
    if (disposed) return
    if (relayoutTimer !== null) clearTimeout(relayoutTimer)
    relayoutTimer = setTimeout(() => {
      relayoutTimer = null
      layoutNow()
    }, RELAYOUT_DEBOUNCE_MS)
  }

  // intercept scaffolding's window resize callback so relayout stays debounced & keeps our backing resolution
  const hookedRelayout = () => scheduleRelayout()
  if (origRelayout) {
    scaffold.relayout = hookedRelayout
  }

  const resizeObserver = typeof ResizeObserver === 'function' ? new ResizeObserver(scheduleRelayout) : null
  resizeObserver?.observe(player)
  window.addEventListener('resize', scheduleRelayout)
  document.addEventListener('fullscreenchange', scheduleRelayout)
  document.addEventListener('webkitfullscreenchange', scheduleRelayout)
  const stopWatchingDpr = watchDpr(scheduleRelayout)

  statsTracker.setVisible(state.stats, backingW, backingH)
  layoutNow()

  return {
    apply(settings: Record<string, any>) {
      if (disposed) return
      const previous = state
      state = normalizeSettings(settings, state)
      if (state.frameCap !== previous.frameCap) {
        framePacer.setCap(state.frameCap)
        statsTracker.reset()
      }
      if (state.stats !== previous.stats) statsTracker.setVisible(state.stats, backingW, backingH)
      if (!laidOut || state.resolution !== previous.resolution || state.scaling !== previous.scaling ||
          state.scanlines !== previous.scanlines) {
        layoutNow()
      } else if (state.filter !== previous.filter) {
        applyCanvasFilter(canvas, state.filter)
      }
    },
    fullscreen() {
      if (disposed) return Promise.resolve()
      return toggleFullscreen(player)
    },
    dispose() {
      if (disposed) return
      disposed = true
      if (relayoutTimer !== null) {
        clearTimeout(relayoutTimer)
        relayoutTimer = null
      }
      resizeObserver?.disconnect()
      window.removeEventListener('resize', scheduleRelayout)
      document.removeEventListener('fullscreenchange', scheduleRelayout)
      document.removeEventListener('webkitfullscreenchange', scheduleRelayout)
      stopWatchingDpr()
      framePacer.dispose()
      statsTracker.dispose()
      scanlinesEl.remove()
      if (origRelayout && scaffold.relayout === hookedRelayout) {
        scaffold.relayout = origRelayout
      }
      player.style.position = origPlayerPosition
      Object.assign(app.style, origAppStyle)
      if (canvas) canvas.style.imageRendering = origCanvasFilter
    },
  }
}
