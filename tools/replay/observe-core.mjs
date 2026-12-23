// tools/replay/observe-core.mjs
// pure comparison, exact-json codec, pixel-tie verdict & trace-projection helpers shared by observe & tests

const NUL = '\u0000'
export const OBSERVER_CAPTURE_VERSION = 5
export const OBSERVE_CRASH_PREFIX = 'observe: crash '
export const EMPTY_LIST_HASH = '811c9dc5:0'
const ROW_KEY_ORDER = ['t', 'v', 'l', 'r', 'p', 'c', 's']
const SOUND_SUFFIXES = ['@sound', '@soundOrder', '@soundChains']
const SUPERSET_OPTION_KEYS = new Set(['ignoreTargets', 'locals', 'sounds', 'snapshot', 'dumpTick', 'ignoreRender', 'ignorePicture', 'rename', 'refresh', 'jitter'])
const HEX64 = /^[0-9a-f]{64}$/
const CRASH_CLASSES = new Set(['webgl', 'renderer', 'disconnect', 'timeout', 'close', 'unknown'])
const CACHED_HIT_KINDS = new Set(['hit', 'superset-hit'])

// plain json turns -0, NaN & infinities into 0 or null, so tag non-finite / -0 numbers & escape NUL-led strings
export const exact = (key, value) =>
  typeof value === 'number'
    ? (Number.isFinite(value) && !Object.is(value, -0) ? value : NUL + '#' + (Object.is(value, -0) ? '-0' : String(value)))
    : typeof value === 'string' && value.startsWith(NUL) ? NUL + value : value

export const restore = (key, value) =>
  typeof value !== 'string' || !value.startsWith(NUL) ? value
    : value[1] === '#' ? (value === NUL + '#-0' ? -0 : Number(value.slice(2))) : value.slice(1)

export const exactJson = value => JSON.stringify(value, exact)

// 32-bit fnv-1a keeps per-tick list fingerprints cheap; typed so 1 and '1' differ
export function fnv1a (text, seed = 0x811c9dc5) {
  let h = seed
  for (let i = 0; i < text.length; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 0x01000193) }
  return h >>> 0
}

export function listHash (items) {
  if (!items.length) return EMPTY_LIST_HASH
  let h = 0x811c9dc5
  for (const item of items) h = fnv1a((typeof item === 'number' ? 'n' : 's') + item + '\u0000', h)
  return (h >>> 0).toString(16) + ':' + items.length
}

const sampleItems = items => items.map(item => typeof item === 'string' && item.length > 40 ? item.slice(0, 39) + '~' : item)

// snapshot ostensibly constant stage lists by variable id right after load
export function snapshotFixedLists (stageVariables, isWritten) {
  const baselines = []
  for (const variable of Object.values(stageVariables ?? {})) {
    if (!variable || variable.type !== 'list' || isWritten(variable)) continue
    const value = Array.isArray(variable.value) ? variable.value : []
    baselines.push(Object.freeze({
      id: variable.id,
      name: variable.name,
      ref: variable,
      digest: listHash(value),
      length: value.length,
    }))
  }
  return baselines
}

// verify fixed stage lists by id against load baselines; on failure, re-hash immediately to capture repeated digest
export function verifyFixedLists (stageVariables, baselines, {checkpoint = 'unknown', sessionInitialLists = null, context = null} = {}) {
  const faults = []
  for (const baseline of baselines) {
    const {id, name, ref, digest: expectedDigest, length: expectedLength} = baseline
    const current = stageVariables?.[id]
    if (!current || current.type !== 'list' || !Array.isArray(current.value)) {
      faults.push({
        id, name,
        reason: !current ? 'missing-by-id' : current.type !== 'list' ? 'wrong-type' : 'non-array-value',
        sameRef: current === ref,
        currentName: current?.name ?? null,
        currentType: current?.type ?? null,
        expectedDigest, expectedLength,
        observedDigest: null, observedLength: null,
        repeatedDigest: null, repeatedLength: null,
        repeatedStable: null,
        sessionInitialDigest: sessionInitialLists?.[name] ?? null,
      })
      continue
    }
    const observedDigest = listHash(current.value)
    const observedLength = current.value.length
    const digestChanged = observedDigest !== expectedDigest
    const lengthChanged = observedLength !== expectedLength
    const refChanged = current !== ref
    const nameChanged = current.name !== name
    if (!digestChanged && !lengthChanged && !refChanged && !nameChanged) continue
    const repeatedDigest = listHash(current.value)
    const repeatedLength = current.value.length
    faults.push({
      id, name,
      reason: digestChanged || lengthChanged ? 'content-changed' : refChanged ? 'ref-replaced' : 'name-changed',
      sameRef: !refChanged,
      currentName: current.name,
      expectedDigest, expectedLength,
      observedDigest, observedLength,
      repeatedDigest, repeatedLength,
      repeatedStable: observedDigest === repeatedDigest && observedLength === repeatedLength,
      sessionInitialDigest: sessionInitialLists?.[name] ?? null,
      head: sampleItems(current.value.slice(0, 3)),
      tail: sampleItems(current.value.slice(-3)),
    })
  }
  return {ok: faults.length === 0, checkpoint, checked: baselines.length, faults, context}
}

export function formatFixedListFault (report) {
  const faults = report?.faults ?? []
  const names = faults.map(fault => fault.name).join(', ')
  const details = faults.map(fault =>
    fault.name + ' (id=' + fault.id +
    ' reason=' + fault.reason +
    ' sameRef=' + fault.sameRef +
    ' expected=' + fault.expectedDigest + ' len=' + fault.expectedLength +
    ' observed=' + fault.observedDigest + ' len=' + fault.observedLength +
    ' repeated=' + fault.repeatedDigest + ' len=' + fault.repeatedLength +
    ' stable=' + fault.repeatedStable +
    (fault.sessionInitialDigest !== null ? ' sessionInitial=' + fault.sessionInitialDigest : '') +
    ')',
  ).join('; ')
  const ctx = report?.context ? ' context=' + JSON.stringify(report.context) : ''
  return 'Stage fixed lists failed at ' + (report?.checkpoint ?? 'unknown') + ' (' + names + '): ' + details + ctx
}

// canonical deterministic capture payload excluding wall-clock elapsedMs, snapshot dump & audio timestamps
export function captureComparisonPayload (trace, storage) {
  const normalized = {
    initial: trace.initial,
    ticks: trace.ticks,
    clock: trace.clock,
    ...(trace.clock === 'tick'
      ? {refresh: trace.refresh, jitter: trace.jitter, frames: trace.frames}
      : {ticksPerStep: trace.ticksPerStep}),
    pen: trace.pen,
    extensions: trace.extensions,
    ...(trace.soundEvents !== undefined ? {
      soundEvents: trace.soundEvents.map(({audioTime: _a, settledAudioTime: _s, ...event}) => event),
    } : {}),
    ...(trace.snapshot !== undefined ? {
      snapshot: {
        every: trace.snapshot.every,
        samples: trace.snapshot.samples,
        canvas: trace.snapshot.canvas,
        hq: trace.snapshot.hq,
      },
    } : {}),
  }
  return [normalized, storage]
}

function isValidCachedHitRecord (record) {
  return Boolean(record) && typeof record === 'object' && !Array.isArray(record) &&
    (record.side === 'a' || record.side === 'b') &&
    CACHED_HIT_KINDS.has(record.kind) &&
    typeof record.keyHash === 'string' && HEX64.test(record.keyHash) &&
    typeof record.sourceHash === 'string' && HEX64.test(record.sourceHash) &&
    typeof record.archiveSha256 === 'string' && HEX64.test(record.archiveSha256) &&
    typeof record.compareDigest === 'string' && HEX64.test(record.compareDigest) &&
    typeof record.traceSha256 === 'string' && HEX64.test(record.traceSha256) &&
    typeof record.storageDigest === 'string' && HEX64.test(record.storageDigest) &&
    Number.isInteger(record.ticks) && record.ticks >= 0
}

// parse the structured crash diagnostic line emitted by observe-engine on OBSERVE_CRASH_EXIT
export function parseObserveCrashInfo (output) {
  if (typeof output !== 'string' || !output) return null
  const lines = output.split('\n')
  for (let i = lines.length - 1; i >= 0; i--) {
    const line = lines[i]
    if (!line.startsWith(OBSERVE_CRASH_PREFIX)) continue
    let info
    try { info = JSON.parse(line.slice(OBSERVE_CRASH_PREFIX.length)) } catch { return null }
    if (!info || typeof info !== 'object' || info.version !== 1 || !CRASH_CLASSES.has(info.crashClass) ||
        typeof info.mixed !== 'boolean' || !Array.isArray(info.cachedHits) || !info.cachedHits.every(isValidCachedHitRecord)) {
      return null
    }
    return info
  }
  return null
}

// decide whether a crashed observe run qualifies for mixed live/cached WebGL recovery (fresh Chromium, --trace-cache off)
export function mixedWebglRecoveryPlan (argv, output, selectedDigests = null) {
  if (!Array.isArray(argv) || argv[0] !== 'tools/replay/observe.mjs') return null
  if (argv.includes('--verify-cache-hit')) return null
  const info = parseObserveCrashInfo(output)
  if (!info || info.crashClass !== 'webgl' || !info.mixed || info.cachedHits.length !== 1) return null
  const [hit] = info.cachedHits
  if (selectedDigests) {
    const expectedArchive = selectedDigests[hit.side === 'a' ? 0 : 1]
    if (!expectedArchive || hit.archiveSha256 !== expectedArchive) return null
  }
  const retryArgv = [...argv]
  const cacheIndex = retryArgv.indexOf('--trace-cache')
  if (cacheIndex >= 0) retryArgv[cacheIndex + 1] = 'off'
  else retryArgv.push('--trace-cache', 'off')
  retryArgv.push('--verify-cache-hit', JSON.stringify(info.cachedHits))
  return {
    argv: retryArgv,
    info,
    cachedSides: [hit.side],
    label: 'mixed live/cached WebGL recovery: fresh Chromium, --trace-cache off, verifying cached side ' + hit.side + ' (' + hit.kind + ' ' + hit.sourceHash.slice(0, 12) + ')',
  }
}

// verify a fresh live retry against the exact original cached hit(s), including projected trace & storage
export function verifyLiveAgainstCachedHits (hits, subjects, traces, storage, shaFn) {
  if (!Array.isArray(hits) || !hits.length || !hits.every(isValidCachedHitRecord)) {
    return {ok: false, verified: [], mismatches: [{reason: 'invalid-hit-spec'}], message: 'Invalid --verify-cache-hit specification'}
  }
  const seenSides = new Set(), verified = [], mismatches = []
  for (const hit of hits) {
    if (seenSides.has(hit.side)) {
      mismatches.push({side: hit.side, reason: 'duplicate-side'})
      continue
    }
    seenSides.add(hit.side)
    const i = hit.side === 'a' ? 0 : 1
    const subject = subjects[i], trace = traces[i], store = storage[i]
    if (!subject || !trace) {
      mismatches.push({side: hit.side, reason: 'missing-live-side'})
      continue
    }
    const actualCompareDigest = shaFn(exactJson(captureComparisonPayload(trace, store)))
    const actualTraceSha256 = shaFn(JSON.stringify([trace.initial, trace.ticks]))
    const actualStorageDigest = shaFn(exactJson(store))
    const actualTicks = trace.ticks.length
    const parts = []
    if (subject.sha256 !== hit.archiveSha256) parts.push('archive ' + subject.sha256.slice(0, 12) + ' != ' + hit.archiveSha256.slice(0, 12))
    if (actualTicks !== hit.ticks) parts.push('ticks ' + actualTicks + ' != ' + hit.ticks)
    if (actualTraceSha256 !== hit.traceSha256) parts.push('trace ' + actualTraceSha256.slice(0, 12) + ' != ' + hit.traceSha256.slice(0, 12))
    if (actualStorageDigest !== hit.storageDigest) parts.push('storage ' + actualStorageDigest.slice(0, 12) + ' != ' + hit.storageDigest.slice(0, 12))
    if (actualCompareDigest !== hit.compareDigest) parts.push('capture ' + actualCompareDigest.slice(0, 12) + ' != ' + hit.compareDigest.slice(0, 12))
    if (parts.length) {
      mismatches.push({
        side: hit.side, kind: hit.kind, sourceHash: hit.sourceHash,
        expected: hit, actual: {archiveSha256: subject.sha256, compareDigest: actualCompareDigest, traceSha256: actualTraceSha256, storageDigest: actualStorageDigest, ticks: actualTicks},
        summary: 'side ' + hit.side + ' (' + hit.kind + ' ' + hit.sourceHash.slice(0, 12) + '): ' + parts.join(', '),
      })
    } else {
      verified.push({
        side: hit.side, kind: hit.kind, sourceHash: hit.sourceHash,
        compareDigest: actualCompareDigest, traceSha256: actualTraceSha256, storageDigest: actualStorageDigest, ticks: actualTicks,
      })
    }
  }
  if (mismatches.length) {
    return {
      ok: false, verified, mismatches,
      message: 'Mixed WebGL recovery mismatch against original cached hit: ' + mismatches.map(m => m.summary ?? (m.side + ' ' + m.reason)).join('; '),
    }
  }
  return {ok: true, verified, mismatches: []}
}

// offsets of a pixel's 4 or 8 neighbours
const NEIGHBOURS = {
  4: [[0, -1], [-1, 0], [1, 0], [0, 1]],
  8: [[-1, -1], [0, -1], [1, -1], [-1, 0], [1, 0], [-1, 1], [0, 1], [1, 1]],
}

const pixelWords = data => {
  const bytes = Buffer.from(data, 'base64')
  return new Uint32Array(bytes.buffer, bytes.byteOffset, bytes.length / 4)
}

const closeColours = (x, y, tolerance) => {
  if (x === y) return true
  for (let s = 0; s < 32; s += 8) if (Math.abs(((x >>> s) & 255) - ((y >>> s) & 255)) > tolerance) return false
  return true
}

const anyNeighbour = (canvas, x, y, offsets, test) =>
  offsets.some(([dx, dy]) => {
    const nx = x + dx, ny = y + dy
    return nx >= 0 && ny >= 0 && nx < canvas.width && ny < canvas.height && test(ny * canvas.width + nx)
  })

function pixelWays (a, b, offsets, tolerance) {
  const pa = pixelWords(a.data), pb = pixelWords(b.data), {width, height} = a
  const near = (image, x, y, value) => anyNeighbour(a, x, y, offsets, index => closeColours(image[index], value, tolerance))
  const ways = new Uint8Array(width * height)
  let differing = 0
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const i = y * width + x
    if (pa[i] !== pb[i]) { differing++; ways[i] = 1 + near(pb, x, y, pa[i]) + near(pa, x, y, pb[i]) }
  }
  return {ways, differing}
}

function unmatchedPixels (ways, canvas) {
  const {width, height} = canvas
  const besideBoth = (x, y) => anyNeighbour(canvas, x, y, NEIGHBOURS[4], index => ways[index] === 3)
  let unmatched = 0, at = null
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const w = ways[y * width + x]
    if (w === 0 || w === 3 || (w === 2 && (x === 0 || y === 0 || x === width - 1 || y === height - 1 || besideBoth(x, y)))) continue
    unmatched++
    at ??= [x, y]
  }
  return {unmatched, at}
}

// judge whether two differing canvas snapshots differ only by nearest-neighbour half-pixel tie breaks
export function pixelTie (a, b, neighbours, match, tolerance = 0) {
  if (!a || !b || a.width !== b.width || a.height !== b.height) return {tie: false, reason: 'canvases missing or of different sizes'}
  const {ways, differing} = pixelWays(a, b, NEIGHBOURS[neighbours], tolerance)
  const {unmatched, at} = unmatchedPixels(ways, a)
  const matched = differing ? 1 - unmatched / differing : 0
  return {tie: differing > 0 && matched >= match, differing, ...(unmatched ? {unmatched, matched: Number(matched.toFixed(4)), at} : {})}
}

export const nearHalf = (tieScale, tieMargin, ...fractions) =>
  fractions.flat().some(fraction => fraction !== null && fraction !== undefined && Math.abs(((fraction * tieScale) % 1) - 0.5) <= tieMargin * tieScale)

const actorOf = row => row.split('|', 1)[0].replace(/#$/, '')
const canvasSample = (ra, rb, tick, verdict) => ({tick, name: 'canvas', a: ra.s ?? null, b: rb.s ?? null, cameraA: ra.c ?? null, cameraB: rb.c ?? null, ...(verdict ? {pixels: verdict} : {})})

export const renamed = (names = {}) => object => object && Object.fromEntries(Object.entries(object).map(([name, value]) => [names[name] ?? name, value]))

export function renamer (map) {
  if (!map) return {initial: initial => initial, row: row => row}
  const vars = renamed(map.variables), lists = renamed(map.lists)
  return {
    initial: initial => ({vars: vars(initial.vars), lists: lists(initial.lists)}),
    row: row => ({
      ...row,
      ...(row.v ? {v: vars(row.v)} : {}),
      ...(row.l ? {l: lists(row.l)} : {}),
    }),
  }
}

// return a renamed copy of a trace without mutating the source trace or any aliased tick rows
export function renameTrace (trace, map) {
  if (!map) return trace
  const {initial, row} = renamer(map)
  return {
    ...trace,
    initial: initial(trace.initial),
    ticks: trace.ticks.map(item => (item.v || item.l ? row(item) : item)),
  }
}

// canonical tick-row field order shared by live capture & superset projection (camera c before canvas digest s)
export function formatTraceRow (row, {dropRender = false, dropPicture = false, dropSnapshot = false, filterVars = null} = {}) {
  const next = {t: row.t}
  if (row.v) {
    const v = filterVars ? filterVars(row.v) : row.v
    if (Object.keys(v).length) next.v = v
  }
  if (row.l) next.l = row.l
  if (!dropRender && 'r' in row) next.r = row.r
  if (!dropPicture && 'p' in row) next.p = row.p
  if (!dropSnapshot) {
    if ('c' in row) next.c = row.c
    if ('s' in row) next.s = row.s
  }
  return next
}

// a run's typed values at its tape's expected ticks: read at the first row at or past each tick. onMismatch hears each
// failure as it's found, so one survives a crash before the rest are checked
export function expectations (trace, tape, run, onMismatch = () => {}) {
  const mismatches = [], state = {...trace.initial.vars}
  let index = 0, checked = 0
  for (const tick of Object.keys(tape.expect).map(Number).sort((x, y) => x - y)) {
    while (index < trace.ticks.length && (index === 0 || trace.ticks[index - 1].t < tick)) Object.assign(state, trace.ticks[index++].v)
    const at = trace.ticks[index - 1]?.t
    for (const [name, value] of Object.entries(tape.expect[tick])) {
      checked++
      const actual = at >= tick ? state[name] ?? null : null
      if (Object.is(actual, value)) continue
      const mismatch = {tick, kind: 'expect', name, run, a: value, b: actual, at: at >= tick ? at : null}
      mismatches.push(mismatch)
      onMismatch(mismatch)
    }
  }
  return {checked, mismatches}
}

const unique = list => [...new Set(list ?? [])]
const sameList = (a, b) => a.length === b.length && a.every((item, i) => item === b[i])
const soundKeysOf = sprites => sprites.flatMap(sprite => SOUND_SUFFIXES.map(suffix => sprite + suffix))
const sortEntries = entries => entries.sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)

// filter ignoreTargets & rename maps to names actually present in an archive so unrelated multi-zone drop lists
// never poison single-zone trace cache keys
export function normalizeSideOptions (options, archiveTargets) {
  const present = archiveTargets ? new Set(archiveTargets) : null
  const ignoreTargets = present
    ? [...new Set((options.ignoreTargets ?? []).filter(name => present.has(name)))].sort()
    : [...new Set(options.ignoreTargets ?? [])].sort()
  const out = {...options, ignoreTargets}
  if (out.rename) {
    const targets = Object.fromEntries(sortEntries(
      Object.entries(out.rename.targets ?? {}).filter(([oldName, newName]) => oldName !== newName && (!present || present.has(oldName))),
    ))
    const variables = Object.fromEntries(sortEntries(
      Object.entries(out.rename.variables ?? {}).filter(([oldName, newName]) => oldName !== newName),
    ))
    if (Object.keys(targets).length || Object.keys(variables).length) out.rename = {targets, variables}
    else delete out.rename
  }
  return out
}

// whether a cached run's capture options are a strict superset of a requested run's options
export function isSupersetOptions (cachedOpts, cachedScale, reqOpts, reqScale) {
  if (Object.keys(cachedOpts ?? {}).some(key => !SUPERSET_OPTION_KEYS.has(key))) return false
  if (Object.keys(reqOpts ?? {}).some(key => !SUPERSET_OPTION_KEYS.has(key))) return false
  if (cachedOpts.dumpTick !== undefined && cachedOpts.dumpTick !== null) return false
  if (reqOpts.dumpTick !== undefined && reqOpts.dumpTick !== null) return false
  if (cachedOpts.refresh !== reqOpts.refresh || cachedOpts.jitter !== reqOpts.jitter) return false
  if (JSON.stringify(cachedOpts.ignoreTargets ?? []) !== JSON.stringify(reqOpts.ignoreTargets ?? [])) return false
  if (JSON.stringify(cachedOpts.rename ?? null) !== JSON.stringify(reqOpts.rename ?? null)) return false
  const cachedLocals = new Set(cachedOpts.locals ?? [])
  if ((reqOpts.locals ?? []).some(name => !cachedLocals.has(name))) return false
  const cachedSounds = new Set(cachedOpts.sounds ?? [])
  if ((reqOpts.sounds ?? []).some(name => !cachedSounds.has(name))) return false
  if (reqOpts.snapshot && (cachedOpts.snapshot !== reqOpts.snapshot || cachedScale !== reqScale)) return false
  if (!reqOpts.ignoreRender && cachedOpts.ignoreRender) return false
  if (!reqOpts.ignorePicture && cachedOpts.ignorePicture) return false
  return true
}

function filterSoundEvents (events, cachedSounds, reqSounds) {
  if (!events || !reqSounds.length) return undefined
  const reqSet = new Set(reqSounds)
  if (reqSet.size === new Set(cachedSounds).size && cachedSounds.every(sprite => reqSet.has(sprite))) return events
  const idMap = new Map()
  const out = []
  for (const event of events) {
    if (!reqSet.has(event.owner)) continue
    const id = out.length
    idMap.set(event.id, id)
    const next = {...event, id}
    if ('after' in next) {
      if (idMap.has(next.after)) next.after = idMap.get(next.after)
      else delete next.after
    }
    out.push(next)
  }
  return out
}

// strip extra probe/render/snapshot fields from a cached superset trace & preserve exact live serialization order
export function projectSupersetTrace (trace, cachedOpts, reqOpts) {
  const dropSnapshot = !reqOpts.snapshot && Boolean(cachedOpts.snapshot)
  const dropRender = Boolean(reqOpts.ignoreRender) && !cachedOpts.ignoreRender
  const dropPicture = Boolean(reqOpts.ignorePicture) && !cachedOpts.ignorePicture
  const cachedLocals = unique(cachedOpts.locals)
  const reqLocals = unique(reqOpts.locals)
  const cachedSounds = unique(cachedOpts.sounds)
  const reqSounds = unique(reqOpts.sounds)
  const cachedProbeKeys = new Set([...cachedLocals, ...soundKeysOf(cachedSounds)])
  const reqSoundKeys = soundKeysOf(reqSounds)
  const reorderVars = !sameList(cachedLocals, reqLocals) || !sameList(cachedSounds, reqSounds)

  // partition initial.vars around the probe region so stage scalars stay before locals/sounds & clones stay after
  const initialKeys = Object.keys(trace.initial?.vars ?? {})
  let lastProbe = -1
  for (let i = 0; i < initialKeys.length; i++) if (cachedProbeKeys.has(initialKeys[i])) lastProbe = i
  const afterProbe = new Set(lastProbe >= 0 ? initialKeys.slice(lastProbe + 1) : [])

  const filterVars = !reorderVars ? null : vars => {
    if (!vars) return vars
    const kept = {}
    const tail = []
    for (const [k, v] of Object.entries(vars)) {
      if (cachedProbeKeys.has(k)) continue
      if (afterProbe.has(k)) tail.push([k, v])
      else kept[k] = v
    }
    for (const k of reqLocals) if (Object.hasOwn(vars, k)) kept[k] = vars[k]
    for (const k of reqSoundKeys) if (Object.hasOwn(vars, k)) kept[k] = vars[k]
    for (const [k, v] of tail) kept[k] = v
    return kept
  }

  const rowOptions = {dropRender, dropPicture, dropSnapshot, filterVars}
  const ticks = trace.ticks.map(row => formatTraceRow(row, rowOptions))
  const {initial, ticks: _ticks, soundEvents, snapshot, ...rest} = trace
  const nextSoundEvents = filterSoundEvents(soundEvents, cachedSounds, reqSounds)
  return {
    initial: {vars: filterVars ? filterVars(initial.vars) : initial.vars, lists: initial.lists},
    ticks,
    ...(nextSoundEvents !== undefined ? {soundEvents: nextSoundEvents} : {}),
    ...rest,
    ...(!dropSnapshot && snapshot ? {snapshot} : {}),
  }
}

// a display frame can advance multiple ticks, but fixed-rate rows must follow the archive's stride
export function completeTrace (trace, clock, ticks) {
  if (trace?.clock !== clock || !Number.isSafeInteger(ticks) || ticks < 1 || !Array.isArray(trace.ticks)) return false
  const stride = clock === 'tick' ? null : trace.ticksPerStep
  if (clock !== 'tick' && (!Number.isSafeInteger(stride) || stride < 1)) return false
  let previous = 0
  for (const row of trace.ticks) {
    if (!Number.isSafeInteger(row?.t) || row.t <= previous || previous >= ticks) return false
    if (stride ? row.t !== previous + stride : row.t - previous > 4) return false
    previous = row.t
  }
  return previous >= ticks
}

// verify a cached or projected trace matches exact live serialization shape & requested probe/render/snapshot options
export function isCompatibleTrace (trace, reqOpts) {
  if (!trace || typeof trace !== 'object' || !trace.initial || typeof trace.initial !== 'object' ||
      !trace.initial.vars || !trace.initial.lists || !Array.isArray(trace.ticks)) return false
  const reqLocals = unique(reqOpts.locals)
  const reqSounds = unique(reqOpts.sounds)
  if (reqSounds.length) {
    if (!Array.isArray(trace.soundEvents)) return false
  } else if ('soundEvents' in trace) {
    return false
  }
  const expectedProbes = [...reqLocals, ...soundKeysOf(reqSounds)]
  if (expectedProbes.length) {
    const varIndex = new Map(Object.keys(trace.initial.vars).map((key, index) => [key, index]))
    let prev = -1
    for (const key of expectedProbes) {
      const idx = varIndex.get(key)
      if (idx === undefined || idx <= prev) return false
      prev = idx
    }
  }
  const every = reqOpts.snapshot ?? 0
  if (every > 0) {
    if (!trace.snapshot || trace.snapshot.every !== every) return false
  } else if ('snapshot' in trace) {
    return false
  }
  const wantRender = !reqOpts.ignoreRender, wantPicture = !reqOpts.ignorePicture
  for (const row of trace.ticks) {
    if (!row || typeof row !== 'object' || typeof row.t !== 'number') return false
    if (wantRender !== ('r' in row) || wantPicture !== ('p' in row)) return false
    const sampled = every > 0 && row.t % every === 0
    if (sampled ? !('c' in row && 's' in row) : ('c' in row || 's' in row)) return false
    let prev = -1
    for (const key of Object.keys(row)) {
      const rank = ROW_KEY_ORDER.indexOf(key)
      if (rank < 0 || rank <= prev) return false
      prev = rank
    }
  }
  return true
}

// merge comparison diffs, expectation mismatches & pixel ties in tick order without dropping any expectation mismatch
export function combineComparisonVerdict ({found = [], ties = [], mismatches = [], maxDifferences = 1}) {
  const orderedMismatches = [...mismatches].sort((x, y) => (x.tick ?? Infinity) - (y.tick ?? Infinity))
  const merged = [...found, ...orderedMismatches].sort((x, y) => (x.tick ?? Infinity) - (y.tick ?? Infinity))
  const firstDifference = merged[0] ?? null
  const differences = maxDifferences > 1
    ? [...merged, ...ties.slice(0, maxDifferences)].sort((x, y) => (x.tick ?? Infinity) - (y.tick ?? Infinity))
    : undefined
  return {firstDifference, identical: firstDifference === null, differences, mismatches: orderedMismatches}
}

// where a run's trace goes. a mismatch can't name its bad side, so no live trace of a failed comparison becomes a hit,
// & a cached one stays as it is
export const tracePlacement = ({live, failed}) => !live ? 'keep' : failed ? 'quarantine' : 'store'

// minimal scalars read by tools/replay/reach-check.mjs, tools/gate/gate.mjs water32 & L5 vanillaPair
export const REACH_SCALARS = new Set([
  'camera_x', 'camera_y', 's3k_water_visual_y', 's3k_act', 'mode_active', 's3k_zone_index',
  'mode', 'player_x', 'player_y', 'rings', 'deaths', 'obj_boss_hp', 'stage_ticks',
])

// reduce traces written into --out JSON without affecting in-memory comparison or trace cache entries
export function stripTracesForOut (traces, mode) {
  if (mode === 'full') return traces
  if (mode === 'none') return undefined
  const first = traces[0]
  if (!first) return []
  const pick = vars => {
    const out = {}
    for (const [k, v] of Object.entries(vars ?? {})) if (REACH_SCALARS.has(k)) out[k] = v
    return out
  }
  const ticks = []
  for (const row of first.ticks) {
    const v = pick(row.v)
    ticks.push(Object.keys(v).length ? {t: row.t, v} : {t: row.t})
  }
  return [{initial: {vars: pick(first.initial?.vars)}, ticks}]
}

// a comparison's first differing lists carry their raw values: this many differences, over this many lists
const VALUED_DIFFERENCES = 16, VALUED_LISTS = 8

// streaming per-tick comparison between two traces
export class Comparison {
  constructor ([A, B], config) {
    const {
      max = 1, shift = 0, renameB = renamer(null), lookup = null,
      ignored = new Set(), dropped = new Set(), ignoredInitial = new Set(), ignoredPattern = null,
      ignoreLists = false, ignoreRender = false, ignorePicture = false, ignoreSnapshot = false, ignoreStorage = false,
      targetGroups = [], soundChainNames = new Set(), renameMap = null,
      simulationValues = [], simulationZone = 0,
      tieMargin = 0, tieScale = 1, tieNeighbours = 4, tieMatch = 1, tieTolerance = 0, tieShare = 0.1, tieRun = 12,
      onFound = () => {},
    } = config
    Object.assign(this, {
      A, B, max, shift, renameB, lookup,
      ignored, dropped, ignoredInitial, ignoredPattern,
      ignoreLists, ignoreRender, ignorePicture, ignoreSnapshot, ignoreStorage,
      targetGroups, soundChainNames, renameMap,
      tieMargin, tieScale, tieNeighbours, tieMatch, tieTolerance, tieShare, tieRun, onFound,
    })
    this.simulation = new Set(simulationValues)
    this.simulationZone = simulationZone
    if (simulationZone && (!Number.isInteger(this.simulationZone) || this.simulationZone <= 0 ||
        !this.simulation.size || !Object.hasOwn(A.initial.vars, 's3k_zone_index'))) throw new Error('Invalid simulation zone')
    if (this.simulation.size && (A.clock !== 'tick' || B.clock !== 'real')) throw new Error('Simulation values require a display clock against fixed rate')
    for (const name of this.simulation) {
      if (![name, 'hfr_cur_' + name, 'hfr_blend_' + name, 'hfr_swapped'].every(key => Object.hasOwn(A.initial.vars, key)) ||
          !Object.hasOwn(B.initial.vars, name)) throw new Error('Missing simulation scalar for ' + name)
    }
    this.found = []
    this.ties = []
    this.counts = max > 1 ? new Map() : null
    this.differing = new Set()
    const initialB = renameB.initial(B.initial)
    this.sa = {vars: {...A.initial.vars}, lists: {...A.initial.lists}}
    this.sb = {vars: {...initialB.vars}, lists: {...initialB.lists}}
    this.tally = {samples: 0, ties: 0, run: 0, longest: 0, longestEnd: null, camera: null}
    this.touched = {v: {}, l: {}}
    this.ia = this.ib = this.passed = 0
    this.valued = {next: 0, count: 0, lists: new Set()}
    this.compare('variable', 0, this.sa.vars, this.sb.vars, this.comparedNames(this.sa.vars, this.sb.vars, 0))
    if (!this.ignoreLists && (this.counts || !this.found.length)) this.compare('list', 0, this.sa.lists, this.sb.lists, this.comparedNames(this.sa.lists, this.sb.lists, 0))
    this.countDiffering()
    for (const name of this.ignoredInitial) {
      if (name in this.sa.vars || name in this.sb.vars) this.touched.v[name] = true
      if (name in this.sa.lists || name in this.sb.lists) this.touched.l[name] = true
    }
  }

  keptName (name) {
    return !this.ignored.has(name) && !this.dropped.has(name) && !this.ignoredPattern?.test(name)
  }

  comparedNames (x, y, tick) {
    return new Set([...Object.keys(x ?? {}), ...Object.keys(y ?? {})].filter(name => this.keptName(name) && !(tick === 0 && this.ignoredInitial.has(name))))
  }

  add (diff) { this.found.push(diff); this.onFound(diff) }

  mark (key, same) { if (same) this.differing.delete(key); else this.differing.add(key) }

  compare (kind, tick, left, right, names) {
    for (const name of names) {
      if (kind === 'variable' && this.soundChainNames.has(name)) continue
      const swapped = kind === 'variable' && this.simulation.has(name) &&
        (!this.simulationZone || Number(left.s3k_zone_index) === this.simulationZone) && Number(left.hfr_swapped) === 1 &&
        Object.is(left[name], left['hfr_blend_' + name])
      const value = swapped ? left['hfr_cur_' + name] : left[name]
      const same = Object.is(value, right[name])
      if (this.counts) this.mark(kind === 'list' ? name + ' (list)' : name, same)
      if (!same && this.found.length < this.max) {
        // sparse rows can carry a mismatch beyond an authorized window without another write
        this.touched[kind === 'variable' ? 'v' : 'l'][name] = true
        this.add({tick, kind, name, a: value ?? null, b: right[name] ?? null})
        if (this.max === 1) return
      }
    }
  }

  countDiffering () { if (this.counts) for (const key of this.differing) this.counts.set(key, (this.counts.get(key) ?? 0) + 1) }

  fold (state, row) { Object.assign(state.vars, row.v); Object.assign(state.lists, row.l); Object.assign(this.touched.v, row.v); Object.assign(this.touched.l, row.l) }

  stopped () { return !this.counts && this.found.length > 0 }

  settled () { return this.stopped() ? Infinity : this.passed }

  // attach both sides' values to the list differences found since the last call, while their pages still hold them
  async addListValues () {
    const {valued, found} = this
    for (; valued.next < found.length; valued.next++) {
      const diff = found[valued.next]
      if (diff.kind !== 'list' || !this.lookup?.listValues || valued.count >= VALUED_DIFFERENCES) continue
      if (!valued.lists.has(diff.name) && valued.lists.size >= VALUED_LISTS) continue
      valued.count++
      valued.lists.add(diff.name)
      const [a, b] = await this.lookup.listValues(diff.name, diff.tick)
      diff.values = {a, b}
    }
  }

  async step () {
    const {A, B, shift} = this
    await this.addListValues()
    while (this.ia < A.rows.length && !this.stopped()) {
      const ra = A.rows[this.ia], tick = ra.t
      if (!B.done && B.recorded < tick + shift) return
      this.ia++
      this.fold(this.sa, ra)
      while (this.ib < B.rows.length && B.rows[this.ib].t <= tick + shift) this.fold(this.sb, this.renameB.row(B.rows[this.ib++]))
      let rb = B.rows[this.ib - 1]
      if (!shift && A.clock === 'tick' && B.clock === 'real' && rb?.t !== tick) {
        if (!B.done || tick !== rb?.t + 1 || this.ib !== B.rows.length || !this.lookup?.terminalReference) {
          throw new Error('Missing simulation reference at tick ' + tick)
        }
        rb = await this.lookup.terminalReference(tick)
        if (rb?.t !== tick) throw new Error('Invalid terminal reference at tick ' + tick)
        this.fold(this.sb, this.renameB.row(rb))
      }
      if (rb?.t !== tick + shift) { this.passed = tick; continue }
      await this.compareTick(ra, rb, tick)
      this.passed = tick
    }
  }

  async compareTick (ra, rb, tick) {
    const touchedNow = this.touched
    this.touched = {v: {}, l: {}}
    const before = this.found.length
    const open = () => this.counts || this.found.length === before
    for (const name of this.simulation) touchedNow.v[name] = true
    this.compare('variable', tick, this.sa.vars, this.sb.vars, this.comparedNames(touchedNow.v, {}, tick))
    if (!this.ignoreLists && open()) this.compare('list', tick, this.sa.lists, this.sb.lists, this.comparedNames(touchedNow.l, {}, tick))
    await this.addListValues()
    if (!this.ignoreRender && open()) await this.compareRows('render', 'renderRows', 'r', ra, rb, tick)
    if (!this.ignorePicture && open()) await this.compareRows('picture', 'pictureRows', 'p', ra, rb, tick)
    await this.compareSample(ra, rb, tick, before)
    this.countDiffering()
  }

  async compareRows (kind, accessor, key, ra, rb, tick) {
    if (this.counts) this.mark(kind, ra[key] === rb[key])
    if (ra[key] !== rb[key] && this.found.length < this.max) {
      // the digests settle it, so report them before the wait for rows can hang or crash
      this.onFound({tick, kind, a: ra[key], b: rb[key]})
      const [rowsA, rowsB] = await this.lookup.rows(accessor, tick)
      const index = rowsA.findIndex((row, i) => row !== rowsB[i])
      const at = index < 0 ? rowsA.length : index
      const differingRows = index >= 0 || rowsA.length !== rowsB.length
      const projections = differingRows ? this.targetGroups.map(targets => {
        const keep = row => !targets.includes(actorOf(row))
        const left = rowsA.filter(keep), right = rowsB.filter(keep)
        const first = left.findIndex((row, i) => row !== right[i])
        const stray = first >= 0 ? left[first] : right[left.length]
        return {targets, stray: stray === undefined ? null : actorOf(stray)}
      }) : []
      this.found.push({tick, kind, layer: at, a: rowsA[at] ?? null, b: rowsB[at] ?? null, ...(projections.length && {projections})})
    }
  }

  async compareSample (ra, rb, tick, before) {
    if (this.ignoreSnapshot || !('s' in ra || 's' in rb)) {
      if (this.counts) { this.differing.delete('snapshot'); this.differing.delete('snapshot-tie') }
      return
    }
    const same = ra.s === rb.s
    const verdict = await this.tieVerdict(ra, rb, tick), tie = Boolean(verdict?.tie)
    this.tallySample(ra, rb, tick, tie)
    if (this.counts) { this.mark('snapshot', same || tie); this.mark('snapshot-tie', !tie) }
    const sample = canvasSample(ra, rb, tick, verdict)
    if (tie) this.ties.push({kind: 'snapshot-tie', ...sample})
    else if (!same && (this.counts || this.found.length === before) && this.found.length < this.max) this.add({kind: 'snapshot', ...sample})
  }

  async tieVerdict (ra, rb, tick) {
    if (!(ra.s !== rb.s && this.tieMargin > 0 && nearHalf(this.tieScale, this.tieMargin, ra.c ?? [], rb.c ?? []))) return null
    if (!('s' in ra && 's' in rb)) return {tie: false, reason: 'canvas not kept'}
    return pixelTie(...await this.lookup.canvases(tick), this.tieNeighbours, this.tieMatch, this.tieTolerance)
  }

  tallySample (ra, rb, tick, tie) {
    const tally = this.tally
    tally.samples++
    const camera = JSON.stringify([ra.c, rb.c])
    if (tie) {
      tally.ties++
      if (camera !== tally.camera) tally.run++
      tally.camera = camera
      if (tally.run > tally.longest) { tally.longest = tally.run; tally.longestEnd = tick }
    } else { tally.run = 0; tally.camera = null }
  }

  checkTieCaps () {
    const {tally, found} = this
    if (this.tieMargin > 0 && found.length < this.max) {
      const share = tally.samples ? tally.ties / tally.samples : 0
      if (share > this.tieShare || tally.longest > this.tieRun) this.add({tick: tally.longestEnd, kind: 'snapshot-tie-cap', name: 'canvas', a: Number(share.toFixed(4)), b: tally.longest})
    }
  }

  checkStorage ([left, right]) {
    const {found, max} = this, end = this.A.rows.at(-1)?.t ?? 0
    if ((left === null) !== (right === null)) this.add({tick: end, kind: 'storage', name: null, a: left, b: right})
    else if (left !== null) for (const name of new Set([...Object.keys(left), ...Object.keys(right)])) {
      if (!this.keptName(name) || JSON.stringify(left[name]) === JSON.stringify(right[name])) continue
      if (found.length < max) this.add({tick: end, kind: 'storage', name, a: left[name] ?? null, b: right[name] ?? null})
    }
  }

  checkSoundChains ([left, right]) {
    for (const name of this.soundChainNames) {
      if (!this.keptName(name) || Object.is(left[name], right[name])) continue
      this.counts?.set(name, 1)
      if (this.found.length < this.max) this.add({
        kind: 'variable', name, atEnd: true, tick: this.A.rows.at(-1)?.t ?? 0,
        bTick: this.B.rows.at(-1)?.t ?? 0, a: left[name] ?? null, b: right[name] ?? null,
      })
    }
  }

  end (storage, finals) {
    const {tally} = this
    if (this.soundChainNames.size) this.checkSoundChains([finals[0], renamed(this.renameMap?.variables)(finals[1])])
    this.checkTieCaps()
    if (!this.ignoreStorage && this.found.length < this.max) this.checkStorage(storage)
    const tieRecord = this.tieMargin > 0 ? {samples: tally.samples, share: tally.samples ? Number((tally.ties / tally.samples).toFixed(4)) : 0, longestRun: tally.longest, longestRunEnd: tally.longestEnd} : null
    return {found: this.found, ties: this.ties, tieRecord, differingTicks: this.counts && Object.fromEntries([...this.counts].sort((x, y) => y[1] - x[1]))}
  }
}
