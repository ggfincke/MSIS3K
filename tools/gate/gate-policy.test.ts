// tools/gate/gate-policy.test.ts
// test gate policy validation, designed-difference adjudication, compare-map binding, zip64 counting & sonic-only tape projection

import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import test from 'node:test'
import {
  MAX_DIFFERENCES, POLICY_KEYS, PolicyCheck, comparisonLimit, hasDesignedChecks,
  applyCombinedExpectations, assertionProblem, waterPolicyRefusal,
  designedRefusal, designedListRefusal,
  canonicalJsonBytes, compareMapProblems, bindZonesReceipt, bindCompareMap,
  zipEntries, isSonicOnlyTape, projectSonicOnlyTape,
} from './gate-policy.mjs'

const HASH_A = 'a'.repeat(64), HASH_B = 'b'.repeat(64)
const sha = (bytes: Uint8Array) => createHash('sha256').update(bytes).digest('hex')

test('PolicyCheck accepts valid policies including soakTapes and rejects broken references', () => {
  const valid = {
    stepTapes: ['smoke'], finalTapes: ['smoke'], soakTapes: ['long'],
    hfrBlended: ['^hfr_'], traceLocals: ['S3K SFX.step'],
    water: {reach: true, class: 'water32'},
    costWindows: [{id: 'turbowarp', tape: 'smoke', window: '10..50'}],
    designed: {'aiz/smoke': {why: 'menu', from: 1, to: 10, kinds: ['snapshot'], snapshots: {'7': ['a'.repeat(16), 'b'.repeat(16)]}}},
  }
  assert.deepEqual(new PolicyCheck('multi', ['turbowarp'], ['smoke', 'long'], {aiz: ['smoke']}).runAll(valid), [])

  const bad = {
    soakTapes: ['missing-tape'], hfrBlended: ['[bad'], traceLocals: ['NoDot'],
    water: {reach: 'yes', class: 'other'},
    costWindows: [{id: 'unknown', tape: 'smoke', window: 'bad'}],
    designed: {'nope/smoke': {why: '', from: -1}},
  }
  const problems = new PolicyCheck('multi', ['turbowarp'], ['smoke'], {aiz: ['smoke']}).runAll(bad)
  assert.ok(problems.some(p => /soakTapes names no tape/.test(p)))
  assert.ok(problems.some(p => /bad regex/.test(p)))
  assert.ok(problems.some(p => /Sprite\.variable/.test(p)))
  assert.ok(problems.some(p => /water\.reach/.test(p)))
  assert.ok(problems.some(p => /designed key nope\/smoke/.test(p)))
})

test('PolicyCheck validates multi-window combinedExpect, combinedOverrides and narrow variables', () => {
  const check = (designed: Record<string, unknown>) =>
    new PolicyCheck('multi', ['turbowarp'], ['smoke'], {aiz: ['end', 'menu']}).runAll({designed})

  const menuWindow = {
    why: 'combined title adds ENTER CODE',
    from: 0, to: 51,
    kinds: ['picture', 'render', 'snapshot', 'variable'],
    targets: ['S3K Menu', 'S3K Menu Front'],
    variables: ['title_row'],
    combinedOverrides: {'13': {title_row: '6'}},
  }
  const destWindow = {
    why: 'enters next zone',
    from: 200, to: 220,
    traceHashes: [HASH_A, HASH_B],
    combinedExpect: {'200': {mode: 'play', s3k_zone_index: 2}, '220': {mode: 'play', s3k_zone_index: 2}},
  }
  assert.deepEqual(check({'aiz/end': [menuWindow, destWindow], 'aiz/menu': menuWindow}), [])

  // reject two combinedExpect windows, unbounded/overlapping siblings, unbounded overrides & missing variable kind
  assert.ok(check({'aiz/end': [destWindow, {...destWindow, from: 230, to: 240, combinedExpect: {'230': {mode: 'play'}, '240': {mode: 'play'}}}]}).some(p => /at most one combinedExpect/.test(p)))
  assert.ok(check({'aiz/end': [{why: 'open', from: 0}, destWindow]}).some(p => /bounded with kinds/.test(p)))
  assert.ok(check({'aiz/end': [{why: 'overlap', from: 190, to: 205, kinds: ['snapshot']}, destWindow]}).some(p => /must not overlap/.test(p)))
  assert.ok(check({'aiz/menu': {why: 'bad override', from: 0, combinedOverrides: {'13': {title_row: '6'}}}}).some(p => /combinedOverrides/.test(p)))
  assert.ok(check({'aiz/menu': {why: 'out of range', from: 0, to: 10, combinedOverrides: {'13': {title_row: '6'}}}}).some(p => /combinedOverrides/.test(p)))
  assert.ok(check({'aiz/menu': {why: 'bad vars', from: 0, to: 10, kinds: ['snapshot'], variables: ['title_row']}}).some(p => /kinds to include variable/.test(p)))
  assert.ok(check({'aiz/end': {...destWindow, combinedOverrides: {'200': {mode: 'play'}}}}).some(p => /cannot combine/.test(p)))
})

test('PolicyCheck keeps existing #123 multi gate.json shapes loadable and rejects null traceHashes', () => {
  const legacyMulti = {
    stepTapes: [],
    soakTapes: ['long'],
    ownTapes: true,
    traceSounds: ['S3K SFX'],
    traceLocals: ['S3K SFX.s3k_audio_step'],
    designed: {
      'aiz/act2-end': [
        {why: 'menu', from: 0, to: 17, kinds: ['picture', 'render', 'snapshot'], targets: ['S3K Menu', 'S3K Menu Front']},
        {why: 'open transition', from: 3948},
      ],
      'hcz/act2-boss': {why: 'open transition', from: 3623},
      'icz/launch-base-code': {
        why: 'destination', from: 259, to: 267, traceHashes: [HASH_A, HASH_B],
        combinedExpect: {'259': {mode: 'title'}, '267': {mode: 'play'}},
      },
      'icz/menu-characters-both-acts': [
        {why: 'picker', from: 224, to: 231, kinds: ['snapshot']},
        {why: 'picker', from: 665, to: 665, kinds: ['snapshot']},
      ],
    },
  }
  assert.deepEqual(Object.keys(legacyMulti).filter(key => !POLICY_KEYS.includes(key)), [])
  assert.deepEqual(new PolicyCheck('multi', ['turbowarp'], ['long'], {
    aiz: ['act2-end'],
    hcz: ['act2-boss'],
    icz: ['launch-base-code', 'menu-characters-both-acts'],
  }).runAll(legacyMulti), [])

  const nullHashes = new PolicyCheck('multi', ['turbowarp'], ['long'], {icz: ['launch-base-code']}).runAll({
    designed: {'icz/launch-base-code': {why: 'dest', from: 259, to: 267, traceHashes: null, combinedExpect: {'259': {mode: 'title'}, '267': {mode: 'play'}}}},
  })
  assert.ok(nullHashes.some(p => /needs combined expectations at both ends/.test(p)))
})

test('assertionProblem and waterPolicyRefusal fail missing or mismatched assertions and zero water shots', () => {
  assert.equal(assertionProblem({expect: {checked: [4, 4], mismatches: []}}, [4, 4]), null)
  assert.match(assertionProblem({}, [4, 4])!, /missing required assertions/)
  assert.match(assertionProblem({expect: {skipped: true}}, [4, 4])!, /skipped/)
  assert.match(assertionProblem({expect: {checked: [4, 0], mismatches: []}}, [4, 4])!, /checked 4\/0/)
  assert.match(assertionProblem({expect: {checked: [4, 4], mismatches: [{tick: 133, kind: 'expect', name: 's3k_act', run: 'a'}]}}, [4, 4])!, /tick 133/)

  const waterPolicy = {water: {class: 'water32'}}
  assert.match(waterPolicyRefusal({summary: {expect: {mismatches: [{tick: 133}]}}, differingTicks: {}, differences: []}, 'hydrocity', waterPolicy)!, /assertion mismatch/)
  assert.match(waterPolicyRefusal({summary: {}, differingTicks: {}, differences: []}, 'hydrocity', waterPolicy)!, /no qualifying snapshot/)
  assert.equal(waterPolicyRefusal({summary: {}, differingTicks: {snapshot: 1}, differences: [{tick: 7, kind: 'snapshot', a: 'a', b: 'b'}]}, 'hydrocity', waterPolicy), null)
})

test('applyCombinedExpectations replaces only bounded destination ticks and patches existing menu ticks', () => {
  const base = {
    '13': {mode: 'title', title_row: '5', s3k_character: 0},
    '19': {s3k_character: 1},
    '200': {mode: 'clear', s3k_code: 'OLD'},
    '210': {mode: 'clear', stage_ticks: 10},
    '220': {mode: 'clear', lives: 3},
  }
  const menu = {why: 'menu', from: 0, to: 51, kinds: ['variable'], variables: ['title_row'], combinedOverrides: {'13': {title_row: '6'}}}
  const dest = {why: 'dest', from: 200, to: 220, traceHashes: [HASH_A, HASH_B], combinedExpect: {'200': {mode: 'play', s3k_zone_index: 2}, '220': {mode: 'play', lives: 4}}}
  const applied = applyCombinedExpectations(base, [menu, dest])
  assert.equal(applied.changed, true)
  assert.deepEqual(applied.expect, {
    '13': {mode: 'title', title_row: '6', s3k_character: 0},
    '19': {s3k_character: 1},
    '200': {mode: 'play', s3k_zone_index: 2},
    '220': {mode: 'play', lives: 4},
  })
  assert.throws(() => applyCombinedExpectations(base, {...menu, combinedOverrides: {'14': {title_row: '6'}}}), /not an existing expected tick/)
})

test('designedRefusal & designedListRefusal enforce window bounds, targets, variables, hashes & checked counts', () => {
  const entry = {why: 'menu', from: 4, to: 14, kinds: ['render', 'snapshot'], targets: ['Menu'], snapshots: {'7': ['a'.repeat(16), 'b'.repeat(16)]}}
  const ok = {
    summary: {ticks: 20, runs: [{}, {}]},
    differingTicks: {render: 1, snapshot: 1},
    differences: [
      {tick: 7, kind: 'snapshot', a: 'a'.repeat(16), b: 'b'.repeat(16)},
      {tick: 10, kind: 'render', projections: [{targets: ['Menu'], stray: null}]},
    ],
  }
  assert.equal(designedRefusal(ok, entry), null)
  assert.match(designedRefusal({...ok, differences: [{tick: 2, kind: 'render'}]}, {...entry, snapshots: undefined})!, /before 4/)
  assert.match(designedRefusal({...ok, differences: [{tick: 7, kind: 'snapshot', a: '0'.repeat(16), b: 'b'.repeat(16)}]}, entry)!, /reviewed frames/)
  const stray = {...ok, differences: [ok.differences[0], {tick: 10, kind: 'render', projections: [{targets: ['Menu'], stray: 'Sonic'}]}]}
  assert.match(designedRefusal(stray, entry)!, /a row of Sonic/)

  // narrow variables allowlist accepts title_row and rejects any unrelated variable
  const varEntry = {why: 'menu row', from: 0, to: 51, kinds: ['variable', 'render'], targets: ['S3K Menu'], variables: ['title_row']}
  const varOk = {
    summary: {ticks: 200, runs: [{}, {}]},
    differingTicks: {title_row: 2, render: 1},
    differences: [
      {tick: 13, kind: 'variable', name: 'title_row', a: '6', b: '5'},
      {tick: 13, kind: 'render', projections: [{targets: ['S3K Menu'], stray: null}]},
    ],
  }
  assert.equal(designedRefusal(varOk, varEntry), null)
  assert.match(designedRefusal({...varOk, differences: [...varOk.differences, {tick: 13, kind: 'variable', name: 's3k_character', a: 1, b: 0}]}, varEntry)!, /variable difference s3k_character/)
  assert.match(designedRefusal({...varOk, differingTicks: {title_row: 2, mode: 1}}, varEntry)!, /variable difference mode/)

  // array with menu + combinedExpect preserves both sides' checked counts and evaluates hashes
  const destEntry = {why: 'dest', from: 100, to: 120, traceHashes: [HASH_A, HASH_B], combinedExpect: {'100': {mode: 'play'}, '120': {mode: 'play'}}}
  const multi = [varEntry, destEntry]
  assert.equal(hasDesignedChecks(multi), true)
  assert.ok(comparisonLimit(multi) > 226_090)
  const card = {from: 2938, to: 3426, kinds: ['render', 'picture', 'snapshot'], targets: ['Menu']}
  const frames = Array.from({length: 489}, (_, i) => ({
    tick: card.from + i, kind: 'render', projections: [{targets: ['Menu'], stray: null}],
  }))
  assert.ok(comparisonLimit(card) > 3 * frames.length)
  assert.equal(designedRefusal({...ok, differences: frames, differingTicks: {render: frames.length}}, card), null)
  const strayFrame = {...frames.at(-1), projections: [{targets: ['Menu'], stray: 'Player'}]}
  assert.match(designedRefusal({...ok, differingTicks: {render: frames.length}, differences: [...frames, strayFrame]}, card)!, /a row of Player/)
  const multiOk = {
    summary: {ticks: 120, runs: [{traceSha256: HASH_A}, {traceSha256: HASH_B}], expect: {checked: [6, 5], mismatches: []}},
    differingTicks: {title_row: 1, render: 1, player_x: 10},
    differences: [
      {tick: 13, kind: 'variable', name: 'title_row', a: '6', b: '5'},
      {tick: 13, kind: 'render', projections: [{targets: ['S3K Menu'], stray: null}]},
      {tick: 105, kind: 'variable', name: 'player_x', a: 176, b: 999},
    ],
  }
  assert.equal(designedListRefusal(multiOk, multi), null)
  assert.match(designedListRefusal({...multiOk, summary: {...multiOk.summary, expect: {checked: [6, 0], mismatches: []}}}, multi)!, /destination assertions failed/)
  assert.match(designedListRefusal({...multiOk, summary: {...multiOk.summary, runs: [{traceSha256: HASH_A}, {traceSha256: '0'.repeat(64)}]}}, multi)!, /reviewed gameplay/)
  assert.match(designedListRefusal({...multiOk, summary: {...multiOk.summary, expect: {checked: [6, 5], mismatches: [{tick: 13, kind: 'expect', name: 'title_row', run: 'a'}]}}}, multi)!, /destination assertions failed/)

  // truncated differences and unreviewed destinations never qualify
  const capped = {
    summary: {ticks: 500, runs: [{}, {}]},
    differingTicks: {x: 400},
    differences: Array.from({length: MAX_DIFFERENCES}, (_, i) => ({tick: 100 + i, kind: 'variable', name: 'x'})),
  }
  assert.match(designedListRefusal(capped, [{why: 'open', from: 100}])!, /more differences than recorded/)
  assert.match(designedRefusal(ok, {why: 'open', from: 0})!, /open window/)
  assert.match(designedRefusal(multiOk, {...destEntry, traceHashes: null})!, /no reviewed trace pair/)
  assert.match(designedListRefusal(capped, [{why: 'bounded', from: 100, to: 600}])!, /more differences than recorded/)
})

test('designedRefusal & designedListRefusal reject missing, wrong, extra, duplicate & unpinned snapshots, stray diffs & destination flaws', () => {
  const shotA = '1'.repeat(16), shotB = '2'.repeat(16), shotC = '3'.repeat(16), shotD = '4'.repeat(16)
  const menuWindow = {
    why: 'combined title menu',
    from: 0, to: 17,
    kinds: ['picture', 'render', 'snapshot'],
    targets: ['S3K Menu', 'S3K Menu Front'],
    snapshots: {'7': [shotA, shotB], '14': [shotC, shotD]},
  }
  const validMenu = {
    summary: {ticks: 100, runs: [{}, {}]},
    differingTicks: {render: 1, picture: 1, snapshot: 2},
    differences: [
      {tick: 7, kind: 'render', projections: [{targets: ['S3K Menu', 'S3K Menu Front'], stray: null}]},
      {tick: 7, kind: 'picture', projections: [{targets: ['S3K Menu', 'S3K Menu Front'], stray: null}]},
      {tick: 7, kind: 'snapshot', a: shotA, b: shotB},
      {tick: 14, kind: 'snapshot', a: shotC, b: shotD},
    ],
  }
  assert.equal(designedRefusal(validMenu, menuWindow), null)

  // missing snapshot, swapped/incorrect side, extra snapshot, duplicate tick & count mismatch
  assert.match(designedRefusal({...validMenu, differingTicks: {render: 1, picture: 1, snapshot: 1}, differences: validMenu.differences.slice(0, 3)}, menuWindow)!, /reviewed frames/)
  assert.match(designedRefusal({...validMenu, differences: [...validMenu.differences.slice(0, 3), {tick: 14, kind: 'snapshot', a: shotC, b: 'f'.repeat(16)}]}, menuWindow)!, /reviewed frames/)
  assert.match(designedRefusal({...validMenu, differences: [...validMenu.differences, {tick: 15, kind: 'snapshot', a: shotA, b: shotB}]}, menuWindow)!, /reviewed frames/)
  assert.match(designedRefusal({...validMenu, differences: [...validMenu.differences.slice(0, 3), {tick: 7, kind: 'snapshot', a: shotA, b: shotB}]}, menuWindow)!, /reviewed frames/)
  assert.match(designedRefusal({...validMenu, differingTicks: {render: 1, picture: 1, snapshot: 3}}, menuWindow)!, /reviewed frames/)

  // unpinned snapshot difference on a non-destination window fails closed
  const unpinned = {why: 'picker', from: 49, to: 63, kinds: ['snapshot']}
  const pickerDiff = {summary: {ticks: 100, runs: [{}, {}]}, differingTicks: {snapshot: 1}, differences: [{tick: 49, kind: 'snapshot', a: shotA, b: shotB}]}
  assert.match(designedRefusal(pickerDiff, unpinned)!, /no reviewed frames/)
  assert.match(designedListRefusal(pickerDiff, [unpinned])!, /no reviewed frames/)

  // stray diffs: outside window, disallowed kind, missing target projection & stray sprite
  assert.match(designedRefusal({...validMenu, differences: [...validMenu.differences, {tick: 18, kind: 'render', projections: [{targets: ['S3K Menu', 'S3K Menu Front'], stray: null}]}]}, menuWindow)!, /after 17/)
  assert.match(designedRefusal({...validMenu, differingTicks: {...validMenu.differingTicks, rings: 1}}, menuWindow)!, /variable difference/)
  assert.match(designedRefusal({...validMenu, differences: [{tick: 7, kind: 'render'}, ...validMenu.differences.slice(1)]}, menuWindow)!, /missing complete render rows/)
  assert.match(designedRefusal({...validMenu, differences: [{tick: 7, kind: 'picture', projections: [{targets: ['S3K Menu', 'S3K Menu Front'], stray: 'Sonic'}]}, ...validMenu.differences.slice(2)]}, menuWindow)!, /a row of Sonic/)

  // paired menu + destination window: rejects stray between windows, early stop, skipped expect & omitted traceHashes
  const destWindow = {
    why: 'enters next zone',
    from: 3948, to: 4060,
    traceHashes: [HASH_A, HASH_B],
    combinedExpect: {'3948': {s3k_zone_index: 2, mode: 'title'}, '4060': {s3k_zone_index: 2, mode: 'play'}},
  }
  const pairedOk = {
    summary: {ticks: 4060, runs: [{traceSha256: HASH_A}, {traceSha256: HASH_B}], expect: {checked: [15, 12], mismatches: []}},
    differingTicks: {render: 2, picture: 1, snapshot: 3, player_x: 10},
    differences: [
      ...validMenu.differences,
      {tick: 3950, kind: 'variable', name: 'player_x', a: 10, b: 20},
      {tick: 3955, kind: 'snapshot', a: '5'.repeat(16), b: '6'.repeat(16)},
    ],
  }
  assert.equal(designedListRefusal(pairedOk, [menuWindow, destWindow]), null)
  assert.match(designedListRefusal({...pairedOk, differences: [...pairedOk.differences, {tick: 500, kind: 'variable', name: 'rings', a: 1, b: 0}]}, [menuWindow, destWindow])!, /outside every window/)
  assert.match(designedListRefusal({...pairedOk, summary: {...pairedOk.summary, ticks: 4059}}, [menuWindow, destWindow])!, /destination assertions failed/)
  assert.match(designedListRefusal({...pairedOk, summary: {...pairedOk.summary, expect: {checked: [15, 12], skipped: true, mismatches: []}}}, [menuWindow, destWindow])!, /destination assertions failed/)
  const {traceHashes: _omitted, ...unapprovedDest} = destWindow
  assert.match(designedListRefusal(pairedOk, [menuWindow, unapprovedDest])!, /no reviewed trace pair/)
})

test('bindZonesReceipt & bindCompareMap bind combined compare maps to canonical bytes, archive/profile & zone identity', () => {
  const finalSha = 'c'.repeat(64)
  const aizMap = {drop: {variables: ['hcz_water'], lists: ['hcz_runs'], targets: ['HCZ Boss']}, fill: {variables: [], lists: []}}
  const hczMap = {targets: {'Boss': 'HCZ Boss'}, drop: {variables: ['aiz_fire'], lists: [], targets: ['AIZ Boss']}, fill: {variables: ['rings'], lists: []}}
  const aizBytes = canonicalJsonBytes(aizMap), hczBytes = canonicalJsonBytes(hczMap)
  const zones = [
    {id: 'angel-island', index: 1, preset: {s3k_zone_index: 1}, compare: 'compare-angel-island.json', compareSha256: sha(aizBytes), compareByteLength: aizBytes.length},
    {id: 'hydrocity', index: 2, preset: {s3k_zone_index: 2}, compare: 'compare-hydrocity.json', compareSha256: sha(hczBytes), compareByteLength: hczBytes.length},
  ]
  const zonesReceipt = {
    zone: 'multi',
    archiveId: 'turbowarp',
    profile: 'turbowarp',
    acts: [1, 2],
    tier: 'max',
    finalSha256: finalSha,
    zones,
    shared: ['S3K Menu'],
    renamed: {
      'angel-island': {'AIZ Boss': 'AIZ Boss'},
      'hydrocity': {'Boss': 'HCZ Boss'},
    },
    costumes: {'angel-island': {}, 'hydrocity': {}},
  }
  const zonesBytes = canonicalJsonBytes(zonesReceipt)
  const zonesReceiptSha256 = sha(zonesBytes)
  const expected = {
    zone: 'multi',
    archiveId: 'turbowarp',
    finalSha256: finalSha,
    profile: 'turbowarp',
    acts: [1, 2],
    tier: 'max',
    expectedZones: ['angel-island', 'hydrocity'],
    pointerZones: zones,
    pointerZonesReceiptSha256: zonesReceiptSha256,
    requirePointer: true,
  }

  const bound = bindZonesReceipt(zonesBytes, expected)
  assert.deepEqual(bound.problems, [])
  assert.equal(bound.zonesReceiptSha256, zonesReceiptSha256)
  assert.deepEqual(bindCompareMap(bound.zones[0], aizBytes, bound.receipt).problems, [])
  assert.deepEqual(bindCompareMap(bound.zones[1], hczBytes, bound.receipt).problems, [])

  // frozen-archive mode (no pointer) still binds exact archive/profile/zone identity & canonical bytes
  const frozen = bindZonesReceipt(zonesBytes, {...expected, pointerZones: undefined, pointerZonesReceiptSha256: undefined, requirePointer: false})
  assert.deepEqual(frozen.problems, [])

  // reject missing, non-canonical, stale pointer or mismatched archive/profile/zone identity
  assert.ok(bindZonesReceipt(null as unknown as Uint8Array, expected).problems.some(p => /missing zones\.json/.test(p)))
  const compactZones = Buffer.from(JSON.stringify(zonesReceipt))
  assert.ok(bindZonesReceipt(compactZones, {...expected, pointerZonesReceiptSha256: sha(compactZones)}).problems.some(p => /not canonical/.test(p)))
  assert.ok(bindZonesReceipt(zonesBytes, {...expected, pointerZonesReceiptSha256: '0'.repeat(64)}).problems.some(p => /pointer zonesReceiptSha256/.test(p)))
  assert.ok(bindZonesReceipt(zonesBytes, {...expected, finalSha256: 'd'.repeat(64)}).problems.some(p => /finalSha256/.test(p)))
  assert.ok(bindZonesReceipt(zonesBytes, {...expected, archiveId: 'turbowarp-hfr', profile: 'turbowarp-hfr'}).problems.some(p => /archiveId/.test(p)))
  assert.ok(bindZonesReceipt(zonesBytes, {...expected, zone: 'other'}).problems.some(p => /zone identity/.test(p)))
  assert.ok(bindZonesReceipt(zonesBytes, {...expected, expectedZones: ['hydrocity', 'angel-island']}).problems.some(p => /disagree with manifest/.test(p)))
  assert.ok(bindZonesReceipt(zonesBytes, {...expected, pointerZones: [zones[0]]}).problems.some(p => /differs from build pointer/.test(p)))

  // reject missing, swapped, non-canonical, wrong-zone or invalid compare map bytes
  assert.ok(bindCompareMap(zones[0], null as unknown as Uint8Array, bound.receipt).problems.some(p => /missing compare map/.test(p)))
  assert.ok(bindCompareMap(zones[0], hczBytes, bound.receipt).problems.some(p => /compareSha256/.test(p)))
  const compactAiz = Buffer.from(JSON.stringify(aizMap))
  assert.ok(bindCompareMap({...zones[0], compareSha256: sha(compactAiz), compareByteLength: compactAiz.length}, compactAiz, bound.receipt).problems.some(p => /not canonical/.test(p)))
  assert.ok(bindCompareMap({...zones[0], compare: 'compare-hydrocity.json'}, hczBytes, bound.receipt).problems.some(p => /invalid bound compare map/.test(p)))
  // even if someone re-hashes a swapped map into zones.json, renamed[id] & drop.targets still catch zone mismatch
  const swappedTargetMap = {...hczMap, targets: {'Boss': 'Wrong Boss'}}
  const swappedBytes = canonicalJsonBytes(swappedTargetMap)
  assert.ok(bindCompareMap({...zones[1], compareSha256: sha(swappedBytes), compareByteLength: swappedBytes.length}, swappedBytes, bound.receipt).problems.some(p => /targets differ/.test(p)))
  const dropShared = {...aizMap, drop: {...aizMap.drop, targets: ['S3K Menu']}}
  assert.ok(compareMapProblems(dropShared, {zoneId: 'angel-island', renamed: zonesReceipt.renamed['angel-island'], shared: zonesReceipt.shared}).some(p => /drops own or shared target/.test(p)))
  assert.ok(compareMapProblems({unknown: {}}).some(p => /invalid unknown section/.test(p)))
})

test('zipEntries counts standard zip and zip64 entries excluding project.json from encoded bytes', () => {
  // build a minimal 2-entry zip central directory (project.json + 123-byte asset)
  const makeCd = (name: string, size: number) => {
    const nameBuf = Buffer.from(name, 'utf8')
    const rec = Buffer.alloc(46 + nameBuf.length)
    rec.writeUInt32LE(0x02014b50, 0)
    rec.writeUInt32LE(size, 24)
    rec.writeUInt16LE(nameBuf.length, 28)
    nameBuf.copy(rec, 46)
    return rec
  }
  const cd = Buffer.concat([makeCd('project.json', 999), makeCd('a.png', 123)])
  const eocd = Buffer.alloc(22)
  eocd.writeUInt32LE(0x06054b50, 0)
  eocd.writeUInt32LE(cd.length, 12)
  eocd.writeUInt32LE(0, 16)
  assert.deepEqual(zipEntries(Buffer.concat([cd, eocd])), {entries: 2, encoded: 123})
  assert.throws(() => zipEntries(Buffer.from('not-a-zip')), /Not a zip archive/)
})

test('isSonicOnlyTape & projectSonicOnlyTape strip sonic-alone selector and reject other characters', () => {
  const sonic = {inputs: [{tick: 1, set: {s3k_character: 1, s3k_act_request: 2}}, {tick: 2, set: {s3k_character: 1}}], expect: {'10': {mode: 'play'}}}
  assert.equal(isSonicOnlyTape(sonic), true)
  const projected = projectSonicOnlyTape(sonic, 'sonic.json')
  assert.equal(projected.changed, true)
  assert.deepEqual(projected.tape.inputs, [{tick: 1, set: {s3k_act_request: 2}}])

  const tails = {inputs: [{tick: 1, set: {s3k_character: 2}}], expect: {}}
  assert.equal(isSonicOnlyTape(tails), false)
  assert.throws(() => projectSonicOnlyTape(tails, 'tails.json'), /character other than Sonic alone/)

  const asserted = {inputs: [], expect: {'5': {s3k_character: 1}}}
  assert.equal(isSonicOnlyTape(asserted), false)
  assert.throws(() => projectSonicOnlyTape(asserted, 'asserted.json'), /cannot assert a character selector/)
})
