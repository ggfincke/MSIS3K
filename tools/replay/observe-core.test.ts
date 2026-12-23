// tools/replay/observe-core.test.ts
// test exact-json codec, comparison state machine, pixel-tie verdict, superset projection & tape normalization

import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import test from 'node:test'
import {
  Comparison, exactJson, restore, pixelTie, nearHalf, expectations, renamer, renameTrace,
  formatTraceRow, normalizeSideOptions, isSupersetOptions, projectSupersetTrace,
  completeTrace, isCompatibleTrace, combineComparisonVerdict, stripTracesForOut,
  OBSERVE_CRASH_PREFIX, captureComparisonPayload, parseObserveCrashInfo,
  mixedWebglRecoveryPlan, verifyLiveAgainstCachedHits,
  snapshotFixedLists, verifyFixedLists, formatFixedListFault, tracePlacement,
} from './observe-core.mjs'
import {normalizeTape} from './tape.mjs'

const sha = (value: string) => createHash('sha256').update(value).digest('hex')

test('exactJson & restore preserve -0, NaN, infinities and NUL-prefixed strings losslessly', () => {
  const input = {negZero: -0, posZero: 0, nan: NaN, inf: Infinity, ninf: -Infinity, nul: '\u0000#NaN', plain: 'ok'}
  const round = JSON.parse(exactJson(input), restore)
  assert.ok(Object.is(round.negZero, -0))
  assert.ok(Object.is(round.posZero, 0))
  assert.ok(Number.isNaN(round.nan))
  assert.equal(round.inf, Infinity)
  assert.equal(round.ninf, -Infinity)
  assert.equal(round.nul, '\u0000#NaN')
  assert.equal(round.plain, 'ok')
})

test('pixelTie distinguishes 1-px neighbor shifts from genuine pixel mismatches & checks nearHalf', () => {
  const makeCanvas = (pixels: number[], width = 4, height = 4) => {
    const buf = Buffer.alloc(width * height * 4)
    for (let i = 0; i < pixels.length; i++) buf.writeUInt32LE(pixels[i] >>> 0, i * 4)
    return {width, height, data: buf.toString('base64')}
  }
  const A = 0xff0000ff, B = 0xff00ff00, C = 0xffff0000
  const base = Array(16).fill(A)
  base[5] = B; base[6] = B
  // shifted right by 1 px -> every differing pixel has its partner color in a 4-neighbour
  const shifted = Array(16).fill(A)
  shifted[6] = B; shifted[7] = B
  assert.equal(pixelTie(makeCanvas(base), makeCanvas(shifted), 4, 1, 0).tie, true)

  // completely new color C with no neighbor match -> must reject tie
  const foreign = [...base]
  foreign[5] = C
  assert.equal(pixelTie(makeCanvas(base), makeCanvas(foreign), 4, 1, 0).tie, false)

  assert.equal(nearHalf(1, 0.0625, [0.5]), true)
  assert.equal(nearHalf(1, 0.0625, [0.0]), false)
})

test('Comparison honors shift, ignoredInitial, simulation-values & storage differences', async () => {
  const side = (clock: string, initial: Record<string, any>, rows: any[], offset = 0) => ({
    clock, offset, done: true, recorded: rows.at(-1)?.t ?? 0, initial: {vars: initial, lists: {}}, rows,
  })
  const A = side('tick', {x: 0, hfr_cur_x: 0, hfr_blend_x: 0, hfr_swapped: 1, initOnly: 1}, [
    {t: 1, v: {x: 5.5, hfr_blend_x: 5.5, hfr_cur_x: 6, initOnly: 2}},
  ])
  const B = side('real', {x: 0, initOnly: 999}, [
    {t: 1, v: {x: 6, initOnly: 2}},
  ])
  const cmp = new Comparison([A, B], {
    max: 10, ignoredInitial: new Set(['initOnly']), ignoredPattern: /^hfr_/, simulationValues: ['x'],
  })
  await cmp.step()
  const ok = cmp.end([null, null], [{x: 6}, {x: 6}])
  assert.deepEqual(ok.found, [])

  // storage mismatch shows up when storage is not ignored
  const storageDiff = cmp.end([{k: '1'}, {k: '2'}], [{x: 6}, {x: 6}])
  assert.equal(storageDiff.found.length, 1)
  assert.equal(storageDiff.found[0].kind, 'storage')
})

test('a sparse difference stays visible until the two states converge', async () => {
  const side = (row: number) => ({
    clock: 'tick', offset: 0, done: true, recorded: 3, initial: {vars: {}, lists: {}},
    rows: [{t: 1, v: {title_row: row}}, {t: 2}, {t: 3, v: {title_row: 1}}],
  })
  const comparison = new Comparison([side(6), side(5)], {max: 10})
  await comparison.step()
  assert.deepEqual(comparison.found.map(diff => diff.tick), [1, 2])
})

test('normalizeSideOptions, isSupersetOptions, projectSupersetTrace & stripTracesForOut', () => {
  const norm = normalizeSideOptions({ignoreTargets: ['Other', 'Hero', 'Hero'], rename: {targets: {Other: 'X', Hero: 'Hero'}, variables: {}}}, ['Hero'])
  assert.deepEqual(norm.ignoreTargets, ['Hero'])
  assert.equal('rename' in norm, false)

  const cached = {ignoreTargets: [], locals: ['S3K SFX.step'], sounds: ['S3K SFX'], snapshot: 7, ignoreRender: false, ignorePicture: false}
  const subset = {ignoreTargets: [], locals: [], sounds: [], ignoreRender: true, ignorePicture: true}
  assert.equal(isSupersetOptions(cached, 1, subset, null), true)
  assert.equal(isSupersetOptions(subset, null, cached, 1), false)

  const trace = {
    initial: {vars: {camera_x: 10, 'S3K SFX.step': 1, 'S3K SFX@sound': '0:', 'S3K SFX@soundOrder': 1, 'S3K SFX@soundChains': '[]', extra: 42}, lists: {}},
    ticks: [{t: 1, v: {camera_x: 20, 'S3K SFX.step': 2, extra: 43}, r: 'aaa', p: 'bbb', s: 'ccc', c: [0, 0]}],
    snapshot: {every: 7, samples: 1},
    soundEvents: [{id: 0}],
  }
  const projected = projectSupersetTrace(trace, cached, subset)
  assert.equal('snapshot' in projected, false)
  assert.equal('soundEvents' in projected, false)
  assert.equal('S3K SFX.step' in projected.initial.vars, false)
  assert.equal('r' in projected.ticks[0], false)
  assert.equal('p' in projected.ticks[0], false)
  assert.equal('s' in projected.ticks[0], false)
  assert.equal(projected.ticks[0].v.camera_x, 20)

  assert.equal(stripTracesForOut([trace], 'none'), undefined)
  const reach = stripTracesForOut([trace], 'reach')
  assert.equal(reach.length, 1)
  assert.deepEqual(reach[0].initial.vars, {camera_x: 10})
  assert.deepEqual(reach[0].ticks, [{t: 1, v: {camera_x: 20}}])
})

test('normalizeTape enforces tick bounds, reverse-rename collisions & keeps localStorage unrenamed', () => {
  const tape = {
    schemaVersion: 1, ticks: 20,
    localStorage: {opt_keys: '2'},
    inputs: [{key: 'right', from: 2, to: 10}, {tick: 5, set: {new_x: 100}}],
    expect: {'10': {new_x: 100}},
  }
  const normalized = normalizeTape(tape, {rename: {variables: {old_x: 'new_x', old_opt: 'opt_keys'}}})
  assert.deepEqual(normalized.events[5], [{set: {old_x: 100}}])
  assert.deepEqual(normalized.expect['10'], {old_x: 100})
  assert.deepEqual(normalized.localStorage, {opt_keys: '2'})

  assert.throws(() => normalizeTape(tape, {rename: {variables: {a: 'dup', b: 'dup'}}}), /both become dup/)
  assert.throws(() => normalizeTape({...tape, inputs: [{key: 'z', from: 10, to: 5}]}), /release after it presses/)
  assert.throws(() => normalizeTape({...tape, inputs: [{tick: 25, set: {x: 1}}]}), /outside 1\.\.20/)

  const check = expectations({initial: {vars: {x: 1}}, ticks: [{t: 1, v: {x: 2}}]}, {expect: {'1': {x: 3}}}, 'a')
  assert.equal(check.checked, 1)
  assert.equal(check.mismatches.length, 1)
})

test('projectSupersetTrace matches exact live serialization order & isCompatibleTrace rejects incompatible hits', () => {
  const cachedOpts = {
    ignoreTargets: [],
    locals: ['A.step', 'B.step'],
    sounds: ['S3K SFX', 'Extra'],
    snapshot: 7,
    ignoreRender: false,
    ignorePicture: false,
  }
  const reqOpts = {
    ignoreTargets: [],
    locals: ['B.step'],
    sounds: ['S3K SFX'],
    snapshot: 7,
    ignoreRender: false,
    ignorePicture: false,
  }
  const cachedTrace = {
    initial: {
      vars: {
        camera_x: 10,
        'A.step': 1,
        'B.step': 2,
        'S3K SFX@sound': '0:',
        'S3K SFX@soundOrder': 1,
        'S3K SFX@soundChains': '[]',
        'Extra@sound': '0:',
        'Extra@soundOrder': 1,
        'Extra@soundChains': '[]',
        'clones:Hero': 0,
      },
      lists: {},
    },
    ticks: [
      formatTraceRow({t: 1, v: {'A.step': 2}, r: 'r1', p: 'p1'}),
      formatTraceRow({t: 7, v: {camera_x: 20, 'A.step': 3, 'B.step': 4, 'Extra@sound': '1:hit', 'clones:Hero': 1}, r: 'r7', p: 'p7', c: [0.5, 0], s: '0123456789abcdef'}),
    ],
    soundEvents: [
      {owner: 'Extra', name: 'hit', beforeTick: 1, id: 0},
      {owner: 'S3K SFX', name: 'jump', beforeTick: 2, id: 1},
      {owner: 'S3K SFX', name: 'ring', beforeTick: 3, id: 2, after: 1},
    ],
    clock: 'real',
    ticksPerStep: 1,
    pen: true,
    extensions: {loaded: [], securityManager: true},
    elapsedMs: 12,
    snapshot: {every: 7, samples: 1, canvas: [640, 360], hq: true, dump: null},
  }
  const liveEquivalent = {
    initial: {
      vars: {
        camera_x: 10,
        'B.step': 2,
        'S3K SFX@sound': '0:',
        'S3K SFX@soundOrder': 1,
        'S3K SFX@soundChains': '[]',
        'clones:Hero': 0,
      },
      lists: {},
    },
    ticks: [
      {t: 1, r: 'r1', p: 'p1'},
      {t: 7, v: {camera_x: 20, 'B.step': 4, 'clones:Hero': 1}, r: 'r7', p: 'p7', c: [0.5, 0], s: '0123456789abcdef'},
    ],
    soundEvents: [
      {owner: 'S3K SFX', name: 'jump', beforeTick: 2, id: 0},
      {owner: 'S3K SFX', name: 'ring', beforeTick: 3, id: 1, after: 0},
    ],
    clock: 'real',
    ticksPerStep: 1,
    pen: true,
    extensions: {loaded: [], securityManager: true},
    elapsedMs: 12,
    snapshot: {every: 7, samples: 1, canvas: [640, 360], hq: true, dump: null},
  }

  assert.equal(isSupersetOptions(cachedOpts, 1, reqOpts, 1), true)
  const projected = projectSupersetTrace(cachedTrace, cachedOpts, reqOpts)
  assert.equal(exactJson([projected.initial, projected.ticks]), exactJson([liveEquivalent.initial, liveEquivalent.ticks]))
  assert.equal(exactJson(projected), exactJson(liveEquivalent))
  assert.equal(isCompatibleTrace(projected, reqOpts), true)

  // reordered locals must also serialize in requested order for exact rehydration
  const reorderedOpts = {...cachedOpts, locals: ['B.step', 'A.step'], sounds: []}
  const reordered = projectSupersetTrace(cachedTrace, cachedOpts, reorderedOpts)
  assert.deepEqual(Object.keys(reordered.initial.vars), ['camera_x', 'B.step', 'A.step', 'clones:Hero'])
  assert.deepEqual(Object.keys(reordered.ticks[1].v), ['camera_x', 'B.step', 'A.step', 'clones:Hero'])
  assert.equal(isCompatibleTrace(reordered, reorderedOpts), true)

  // reject reversed s-before-c rows, wrong local order & unknown options
  const reversedShot = {
    ...liveEquivalent,
    ticks: [{t: 1, r: 'r1', p: 'p1'}, {t: 7, v: liveEquivalent.ticks[1].v, r: 'r7', p: 'p7', s: '0123456789abcdef', c: [0.5, 0]}],
  }
  assert.equal(isCompatibleTrace(reversedShot, reqOpts), false)
  assert.equal(isCompatibleTrace(cachedTrace, reorderedOpts), false)
  assert.equal(isSupersetOptions({...cachedOpts, unknown: true}, 1, reqOpts, 1), false)
})

test('shared-capture comparison catches list-only renames & renameTrace does not mutate aliased traces', async () => {
  const rawTrace = {
    initial: {vars: {x: 1}, lists: {obj_x: 'abc:1'}},
    ticks: [{t: 1, v: {x: 2}}, {t: 2, l: {obj_x: 'def:2'}}],
  }
  const sideA = {clock: 'real', offset: 0, done: true, recorded: 2, initial: rawTrace.initial, rows: rawTrace.ticks}
  const sideB = {clock: 'real', offset: 0, done: true, recorded: 2, initial: rawTrace.initial, rows: rawTrace.ticks}
  const renameMap = {lists: {obj_x: 'obj_x_renamed'}}

  const cmp = new Comparison([sideA, sideB], {max: 10, renameB: renamer(renameMap), renameMap})
  await cmp.step()
  const result = cmp.end([null, null], [{x: 2}, {x: 2}])
  assert.equal(result.found[0].tick, 0)
  assert.equal(result.found[0].kind, 'list')
  assert.equal(result.found[0].name, 'obj_x')

  const renamedB = renameTrace(rawTrace, renameMap)
  assert.notEqual(renamedB, rawTrace)
  assert.equal('obj_x' in rawTrace.initial.lists, true)
  assert.equal('obj_x_renamed' in renamedB.initial.lists, true)
  assert.equal('obj_x' in rawTrace.ticks[1].l, true)
  assert.equal('obj_x_renamed' in renamedB.ticks[1].l, true)
  assert.equal('l' in renamedB.ticks[0], false)
  assert.equal('v' in renamedB.ticks[1], false)
})

test('combineComparisonVerdict keeps all expectation mismatches & earliest failing tick across both sides', () => {
  const trace = {initial: {vars: {s3k_act: 1}}, ticks: [{t: 133, v: {s3k_act: 1}}]}
  const tape = {expect: {'133': {s3k_act: 99}}}
  const expectA = expectations(trace, tape, 'a')
  const expectB = expectations(trace, tape, 'b')
  const mismatches = [...expectA.mismatches, ...expectB.mismatches]

  // expectation-only failure must populate differences so visual exceptions (e.g. water32) never see an empty list
  const expectOnly = combineComparisonVerdict({found: [], ties: [], mismatches, maxDifferences: 400})
  assert.equal(expectOnly.identical, false)
  assert.equal(expectOnly.firstDifference.kind, 'expect')
  assert.equal(expectOnly.firstDifference.tick, 133)
  assert.deepEqual(expectOnly.differences.map(d => [d.kind, d.run, d.tick]), [['expect', 'a', 133], ['expect', 'b', 133]])

  // earlier expectation mismatch beats later comparison diffs even when found is already at maxDifferences
  const laterDiff = {tick: 200, kind: 'snapshot', name: 'canvas', a: '111', b: '222'}
  const cappedOne = combineComparisonVerdict({found: [laterDiff], ties: [], mismatches, maxDifferences: 1})
  assert.equal(cappedOne.firstDifference.kind, 'expect')
  assert.equal(cappedOne.firstDifference.tick, 133)

  const cappedMany = combineComparisonVerdict({found: [laterDiff, {tick: 210, kind: 'variable', name: 'x', a: 1, b: 2}], ties: [], mismatches, maxDifferences: 2})
  assert.equal(cappedMany.firstDifference.tick, 133)
  assert.deepEqual(cappedMany.differences.map(d => [d.kind, d.tick]), [['expect', 133], ['expect', 133], ['snapshot', 200], ['variable', 210]])
})

test('mixedWebglRecoveryPlan & verifyLiveAgainstCachedHits enforce explicit WebGL classification and exact projected hit + storage equality', () => {
  const cachedOpts = {ignoreTargets: [], locals: ['A.step'], sounds: ['S3K SFX'], snapshot: 7, ignoreRender: false, ignorePicture: false}
  const reqOpts = {ignoreTargets: [], locals: [], sounds: [], ignoreRender: true, ignorePicture: true}
  const rawCached = {
    initial: {vars: {x: 0, 'A.step': 1, 'S3K SFX@sound': '0:', 'S3K SFX@soundOrder': 1, 'S3K SFX@soundChains': '[]'}, lists: {lbz_fg_runs: '6fdbeda3:3'}},
    ticks: [
      formatTraceRow({t: 1, v: {x: -0, 'A.step': 2}, r: 'r1', p: 'p1'}),
      formatTraceRow({t: 7, v: {x: 5}, r: 'r7', p: 'p7', c: [0, 0], s: 'abcd'}),
    ],
    soundEvents: [{owner: 'S3K SFX', name: 'ring', beforeTick: 1, audioTime: 0.12, id: 0}],
    clock: 'real',
    ticksPerStep: 1,
    pen: true,
    extensions: {loaded: ['pen'], securityManager: true},
    elapsedMs: 11,
    snapshot: {every: 7, samples: 1, canvas: [640, 360], hq: true, dump: null},
  }
  const projected = projectSupersetTrace(rawCached, cachedOpts, reqOpts)
  const stored = {opt_keys: '1'}
  const shaA = sha('archive-a'), shaB = sha('archive-b')
  const makeHit = (side: 'a' | 'b', archiveSha256: string) => ({
    side,
    kind: 'superset-hit' as const,
    keyHash: sha('key-' + side),
    sourceHash: sha('super-' + side),
    archiveSha256,
    compareDigest: sha(exactJson(captureComparisonPayload(projected, stored))),
    traceSha256: sha(JSON.stringify([projected.initial, projected.ticks])),
    storageDigest: sha(exactJson(stored)),
    ticks: projected.ticks.length,
  })

  // side b cached -> replaces --trace-cache on with off and appends --verify-cache-hit
  const hitB = makeHit('b', shaB)
  const webglLogB = OBSERVE_CRASH_PREFIX + JSON.stringify({version: 1, crashClass: 'webgl', mixed: true, cachedHits: [hitB]}) + '\nError: Observer page failed: Observer WebGL context lost'
  assert.equal(parseObserveCrashInfo(webglLogB)?.crashClass, 'webgl')
  const planB = mixedWebglRecoveryPlan(['tools/replay/observe.mjs', '--trace-cache', 'on', '--out', '/tmp/o.json'], webglLogB, [shaA, shaB])
  assert.ok(planB)
  assert.equal(planB.argv[planB.argv.indexOf('--trace-cache') + 1], 'off')
  assert.deepEqual(JSON.parse(planB.argv[planB.argv.indexOf('--verify-cache-hit') + 1]), [hitB])

  // side a cached -> appends --trace-cache off and verifies side a
  const hitA = makeHit('a', shaA)
  const webglLogA = OBSERVE_CRASH_PREFIX + JSON.stringify({version: 1, crashClass: 'webgl', mixed: true, cachedHits: [hitA]})
  const planA = mixedWebglRecoveryPlan(['tools/replay/observe.mjs', '--out', '/tmp/o.json'], webglLogA, [shaA, shaB])
  assert.ok(planA)
  assert.equal(planA.argv[planA.argv.indexOf('--trace-cache') + 1], 'off')
  assert.deepEqual(planA.cachedSides, ['a'])

  // refuse non-WebGL crashes, non-mixed crashes, second retry & wrong archive digest
  const rendererLog = OBSERVE_CRASH_PREFIX + JSON.stringify({version: 1, crashClass: 'renderer', mixed: true, cachedHits: [hitB]})
  assert.equal(mixedWebglRecoveryPlan(['tools/replay/observe.mjs', '--out', '/tmp/o.json'], rendererLog, [shaA, shaB]), null)
  const nonMixedLog = OBSERVE_CRASH_PREFIX + JSON.stringify({version: 1, crashClass: 'webgl', mixed: false, cachedHits: []})
  assert.equal(mixedWebglRecoveryPlan(['tools/replay/observe.mjs', '--out', '/tmp/o.json'], nonMixedLog, [shaA, shaB]), null)
  assert.equal(mixedWebglRecoveryPlan(planB.argv, webglLogB, [shaA, shaB]), null)
  assert.equal(mixedWebglRecoveryPlan(['tools/replay/observe.mjs', '--out', '/tmp/o.json'], webglLogB, [shaA, sha('other')]), null)

  // live retry matches projected trace & storage even when wall-clock elapsedMs differs
  const liveMatch = {...projected, elapsedMs: 999}
  const subjects = [{sha256: shaA}, {sha256: shaB}]
  assert.equal(verifyLiveAgainstCachedHits([hitB], subjects, [liveMatch, liveMatch], [null, stored], sha).ok, true)
  assert.equal(verifyLiveAgainstCachedHits([hitA], subjects, [liveMatch, liveMatch], [stored, null], sha).ok, true)

  // reject signed-zero drift (-0 -> 0), storage drift & archive drift on retry
  const zeroDrift = {...liveMatch, ticks: [{t: 1, v: {x: 0}}, liveMatch.ticks[1]]}
  const traceFail = verifyLiveAgainstCachedHits([hitB], subjects, [liveMatch, zeroDrift], [null, stored], sha)
  assert.equal(traceFail.ok, false)
  assert.match(traceFail.message, /side b.*capture/)

  const storageFail = verifyLiveAgainstCachedHits([hitB], subjects, [liveMatch, liveMatch], [null, {opt_keys: '2'}], sha)
  assert.equal(storageFail.ok, false)
  assert.match(storageFail.message, /side b.*storage/)

  const archiveFail = verifyLiveAgainstCachedHits([hitA], [{sha256: sha('wrong')}, {sha256: shaB}], [liveMatch, liveMatch], [stored, null], sha)
  assert.equal(archiveFail.ok, false)
  assert.match(archiveFail.message, /side a.*archive/)
})

test('fixed stage list verification checks by id vs load, captures repeated digest/length & formats contextual faults', () => {
  const writtenList = {id: 'v_written', name: 'obj_x', type: 'list', value: [1, 2]}
  const fixedList = {id: 'v_fixed', name: 'lbz_fg_runs', type: 'list', value: [10, 20, 30]}
  const stageVars: Record<string, any> = {v_written: writtenList, v_fixed: fixedList}
  const baselines = snapshotFixedLists(stageVars, (list: any) => list.id === 'v_written')
  assert.equal(baselines.length, 1)
  assert.equal(baselines[0].id, 'v_fixed')

  // mutating a written list never triggers a fixed-list fault
  writtenList.value.push(3)
  assert.equal(verifyFixedLists(stageVars, baselines, {checkpoint: 'finish'}).ok, true)

  // persistent mutation captures matching repeated digest, length & context
  fixedList.value.push(99)
  const mutated = verifyFixedLists(stageVars, baselines, {
    checkpoint: 'finish',
    sessionInitialLists: {lbz_fg_runs: baselines[0].digest},
    context: {side: 'a', pageId: 2, reuseCount: 1},
  })
  assert.equal(mutated.ok, false)
  assert.equal(mutated.faults.length, 1)
  assert.equal(mutated.faults[0].id, 'v_fixed')
  assert.equal(mutated.faults[0].expectedLength, 3)
  assert.equal(mutated.faults[0].observedLength, 4)
  assert.equal(mutated.faults[0].repeatedLength, 4)
  assert.equal(mutated.faults[0].repeatedDigest, mutated.faults[0].observedDigest)
  assert.equal(mutated.faults[0].repeatedStable, true)
  const formatted = formatFixedListFault(mutated)
  assert.match(formatted, /at finish \(lbz_fg_runs\)/)
  assert.match(formatted, /id=v_fixed/)
  assert.match(formatted, /repeated=/)
  assert.match(formatted, /len=4/)
  assert.match(formatted, /"side":"a"/)

  // transient read instability shows repeatedStable=false with distinct observed & repeated digests
  let valueReads = 0
  const flakyList: any = {id: 'v_fixed', name: 'lbz_fg_runs', type: 'list'}
  Object.defineProperty(flakyList, 'value', {
    enumerable: true,
    get: () => (++valueReads <= 3 ? [10, 20, 31] : [10, 20, 32, 33]),
  })
  const transient = verifyFixedLists({v_fixed: flakyList}, baselines, {checkpoint: 'before-warm-reuse'})
  assert.equal(transient.ok, false)
  assert.equal(transient.faults[0].repeatedStable, false)
  assert.notEqual(transient.faults[0].observedDigest, transient.faults[0].repeatedDigest)
  assert.equal(transient.faults[0].observedLength, 3)
  assert.equal(transient.faults[0].repeatedLength, 4)

  // replaced variable reference fails closed even when list contents match
  const replaced = verifyFixedLists({v_fixed: {id: 'v_fixed', name: 'lbz_fg_runs', type: 'list', value: [10, 20, 30]}}, baselines, {checkpoint: 'after-reset'})
  assert.equal(replaced.ok, false)
  assert.equal(replaced.faults[0].reason, 'ref-replaced')
  assert.equal(replaced.faults[0].sameRef, false)

  // missing list by id fails closed
  const missing = verifyFixedLists({}, baselines, {checkpoint: 'rehydrated-return'})
  assert.equal(missing.ok, false)
  assert.equal(missing.faults[0].reason, 'missing-by-id')
})

test('a final extra simulation tick requires and compares its matching fixed-rate reference', async () => {
  const side = (clock: string, values: number[]) => ({
    clock, done: true, recorded: values.length, initial: {vars: {}, lists: {}},
    rows: values.map((x, i) => ({t: i + 1, v: {x}})),
  })
  const sides = [side('tick', [1, 2]), side('real', [1])]
  await assert.rejects(new Comparison(sides, {max: 10}).step(), /Missing simulation reference/)
  for (const x of [2, 3]) {
    const comparison = new Comparison(sides, {max: 10, lookup: {terminalReference: async (t: number) => ({t, v: {x}})}})
    await comparison.step()
    assert.deepEqual(comparison.found.map(diff => diff.tick), x === 2 ? [] : [2])
    assert.equal(sides[1].rows.length, 1)
  }
})

test('cache admission checks the tape end and the clock stride', () => {
  const valid = (rows: number[], clock = 'tick') =>
    completeTrace({ticks: rows.map(t => ({t})), clock, ticksPerStep: 1}, clock, 4)
  assert.equal(valid([1, 2, 3, 5]), true)
  assert.equal(valid([1, 2, 3, 5], 'real'), false)
  for (const rows of [[], [1, 2, 3], [1, 3, 3, 4], [1, 4, 5]]) assert.equal(valid(rows), false)
})

test('a live trace of a failed comparison never becomes a cache hit, a cached side stays & the values are the original ones', async () => {
  const side = (hash: string, live: boolean) => ({
    live, clock: 'real', offset: 0, done: true, recorded: 2, initial: {vars: {}, lists: {obj_dx: 'aa:1'}},
    rows: [{t: 1, l: {obj_dx: hash}}, {t: 2, l: {obj_dx: 'cc:1'}}],
  })
  const run = async (left: string, right: string) => {
    const sides = [side(left, true), side(right, false)]
    const lookup = {listValues: async (name: string, tick: number) => [[name, tick], 'not available']}
    const comparison = new Comparison(sides, {max: 10, lookup})
    await comparison.step()
    const {found} = comparison.end([null, null], [{}, {}])
    return {found, placed: sides.map(({live}) => tracePlacement({live, failed: found.length > 0}))}
  }
  const failed = await run('ff:1', 'bb:1')
  assert.deepEqual(failed.found, [{tick: 1, kind: 'list', name: 'obj_dx', a: 'ff:1', b: 'bb:1', values: {a: ['obj_dx', 1], b: 'not available'}}])
  assert.equal(combineComparisonVerdict({found: failed.found}).identical, false)
  assert.deepEqual(failed.placed, ['quarantine', 'keep'])
  assert.deepEqual((await run('bb:1', 'bb:1')).placed, ['store', 'keep'])
})
