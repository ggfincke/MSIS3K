// tools/compact/compact-records.test.ts
// verify genuine scratch_edition/records/ key order for shared tables & angel island art against the scratch loaders

import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {dirname, resolve} from 'node:path'
import {before, test} from 'node:test'
import {fileURLToPath} from 'node:url'
import {pythonEnv} from '../core/toolkit-root.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')

// reader-side constants copied from level_data.py, angel_island.py & scratch-vm LIST_ITEM_LIMIT, never from stored.py
const LIST_LIMIT = 200_000
// decode shared numeric tables dispatches bank slot 1..25 into these lists, in order (level_data.py)
const SHARED_LISTS: readonly string[] = [
  'original art token', 'ride operations', 'aiz_world_s2_1_foreground_layout_0',
  'ride right inputs', 'ride destinations', 'cnz_terrain_low_cell',
  'ride left inputs', 'original enemy left reach', 'campaign bin first rows',
  'original enemy right reach', 'original enemy rows', 'opening flight starts',
  'campaign bin run lengths', 'ride const tables', 'opening flight steps',
  'aiz_badnik_cat_dy', 'opening flight run lengths', 'campaign bin offsets',
  'aiz_badnik_sine', 'snale_reflect_speed', 'aiz_native_priority',
  'aiz_native_high', 'mgz2_chunk_art', 's3k_arctan_table', 'ribot_swing_offset',
]
// the art loader appends slots into one list, so pin the names in their original order here
const ART_ACT_1_LISTS: readonly string[] = [
  'c_costume', 'c_dir', 'c_dx', 'c_dy', 'c_page',
  'e_bank_count', 'e_bank_first', 'e_base', 'e_water',
  'entry_of', 'frame_pose', 'initial high', 'initial priority',
  'patches', 'row_sheet', 'w_first_cut', 'w_full', 'w_patch_start',
]
const ART_ACT_2_LISTS: readonly string[] = [
  'bank_frames', 'c_costume', 'c_dir', 'c_dx', 'c_dy', 'c_page',
  'e_bank_count', 'e_bank_first', 'e_base', 'e_water',
  'entry_of', 'frame_pose', 'initial high', 'initial priority',
  'patches', 'pose_high', 'row_screen', 'row_sheet', 'source rows',
  'w_first_cut', 'w_full', 'w_height', 'w_patch_start', 'w_pivot',
]

type Files = Record<string, string>
type Outcome = {records: Record<string, string>} | {rejected: string}
type ArtDecoded = {ok: true, lists: Record<string, number[]>} | {ok: false, error: string}

const json = (value: unknown) => JSON.stringify(value)

// --- the scratch readers ---

// scratch-vm's add to list does nothing once the list holds LIST_LIMIT items
function append<T>(list: T[], value: T) {
  if (list.length < LIST_LIMIT) list.push(value)
}

// decode shared numeric tables: 25 sequential tables dispatched into SHARED_LISTS by slot (level_data.py)
function decodeSharedTables(bytes: Uint8Array) {
  const tables: Record<string, number[]> = {}
  let pos = 0
  const byte = (label: string, slot: number) => {
    if (pos >= bytes.length) throw new Error(`shared table slot ${slot} (${label}) reads past record end`)
    return bytes[pos++]
  }
  for (let slot = 1; slot <= SHARED_LISTS.length; slot++) {
    const label = SHARED_LISTS[slot - 1]
    const len = byte(label, slot) * 256 + byte(label, slot), scale = byte(label, slot)
    assert.ok(scale > 0, `shared table slot ${slot} (${label}) has zero scale`)
    const values: number[] = []
    let prev = 0, run = 0
    for (let i = 0; i < len; i++) {
      if (run > 0) {
        run -= 1
      } else {
        const op = byte(label, slot)
        if (op < 128) prev += op - 64
        else if (op < 192) run = op - 127
        else if (op < 255) prev += (op - 192) * 256 + (byte(label, slot) - 8064)
        else prev = ((byte(label, slot) * 256 + byte(label, slot)) * 256) + byte(label, slot) - 8_388_608
      }
      append(values, prev / scale)
    }
    tables[label] = values
  }
  assert.equal(pos, bytes.length, 'shared tables record has trailing bytes past slot 25')
  return tables
}

// verify Angel Island art checksum skips bytes 9..12 (1-based), computing Adler-32 over header 1..8 & payload 13..end
function artAdler32(bytes: Uint8Array, end: number) {
  let s1 = 1, s2 = 0
  for (let i = 0; i < end; i++) {
    if (i >= 8 && i < 12) continue
    s1 = (s1 + bytes[i]) % 65521
    s2 = (s2 + s1) % 65521
  }
  return s2 * 65536 + s1
}

// verify Angel Island art checksum + decode Angel Island art list + load active Angel Island art (angel_island.py)
function decodeArtRecord(bytes: Uint8Array, expectedAct: number, expectedLabels: readonly string[]): ArtDecoded {
  if (bytes.length < 12 || bytes[0] !== 70 || bytes[1] !== 76 || bytes[2] !== 1 || bytes[3] !== expectedAct) {
    return {ok: false, error: 'header'}
  }
  if (bytes[4] * 256 + bytes[5] !== expectedLabels.length) return {ok: false, error: 'header'}
  const end = bytes[6] * 256 + bytes[7] + 12
  if (bytes.length !== end) return {ok: false, error: 'truncated'}
  const expectedChecksum = (bytes[8] * 256 + bytes[9]) * 65536 + (bytes[10] * 256 + bytes[11])
  if (artAdler32(bytes, end) !== expectedChecksum) return {ok: false, error: 'checksum'}
  let pos = 12
  const readU16 = () => {
    const out = bytes[pos] * 256 + bytes[pos + 1]
    pos += 2
    return out
  }
  const lists: Record<string, number[]> = {}
  for (let slot = 1; slot <= expectedLabels.length; slot++) {
    if (pos + 6 > end) return {ok: false, error: 'truncated'}
    if (bytes[pos] !== slot || bytes[pos + 1] >= 2) return {ok: false, error: 'slot'}
    const scale = bytes[pos + 1] + 1
    pos += 2
    const count = readU16(), low = readU16() - 32768
    const buf: number[] = []
    let prev = 0
    while (buf.length < count && pos < end) {
      const op = bytes[pos++]
      if (op < 128) {
        prev += op - 64
        append(buf, prev / scale)
      } else if (op < 192 || op === 240) {
        if (buf.length === 0) return {ok: false, error: 'invalid art copy'}
        const n = op < 192 ? op - 126 : readU16(), last = buf[buf.length - 1]
        for (let i = 0; i < n; i++) append(buf, last)
      } else if (op < 240 || op === 241) {
        const n = op < 240 ? op - 190 : readU16()
        for (let i = 0; i < n; i++) append(buf, ++prev / scale)
      } else if (op === 242 || op === 243) {
        prev = low + (op === 242 ? bytes[pos++] : readU16())
        append(buf, prev / scale)
      } else if (op === 244 || op === 245) {
        const shortDist = op === 245 ? bytes[pos++] : 0
        const n = bytes[pos++] + 3, dist = op === 245 ? shortDist : readU16()
        if (dist <= 0 || dist > buf.length) return {ok: false, error: 'invalid art copy'}
        for (let i = 0; i < n; i++) append(buf, buf[buf.length - dist])
        prev = buf[buf.length - 1] * scale
      } else {
        return {ok: false, error: 'opcode'}
      }
    }
    if (buf.length !== count) return {ok: false, error: 'count'}
    lists[expectedLabels[slot - 1]] = buf
  }
  return pos === end ? {ok: true, lists} : {ok: false, error: 'trailing'}
}

// --- genuine record key-order fixtures ---

// read tracked source keys in JSON insertion order so sentinel checks catch key swaps or drops in records/
function trackedListKeys(relative: string) {
  const doc = JSON.parse(readFileSync(resolve(root, 'scratch_edition/records', relative), 'utf8')) as {
    lists: Record<string, unknown>,
  }
  return Object.keys(doc.lists)
}

// unique sentinel per shared table label, exercising s24 literals, repeats, 2-byte & 1-byte deltas & fractional scale
function sharedSentinel(label: string) {
  const slot = SHARED_LISTS.indexOf(label) + 1
  if (slot === 0) return [-999_999]
  const base = slot * 10_000
  return [base, base, base, base - 200, base - 199, slot % 2 ? slot / 4 : -slot]
}

// unique sentinel per Angel Island art label, exercising ints, half-steps, repeats, ramps & back-references
function artSentinel(act: 1 | 2, label: string) {
  const labels = act === 1 ? ART_ACT_1_LISTS : ART_ACT_2_LISTS
  const slot = labels.indexOf(label) + 1
  if (slot === 0) return [-9_999]
  const base = act * 1000 + slot * 10
  if (slot === 1) return [base, base + 3, base - 2, base + 5, base, base + 3, base - 2, base + 5]
  return slot % 2 ? [base, base, base, base + 1, base + 2, -slot] : [base + 0.5, base + 0.5, base + 1, base + 1.5, -slot - 0.5]
}

const keyedLists = (keys: readonly string[], sentinel: (label: string) => number[]) =>
  Object.fromEntries(keys.map(label => [label, sentinel(label)]))

function swapped(keys: readonly string[], a: string, b: string) {
  const out = [...keys], i = out.indexOf(a), j = out.indexOf(b)
  assert.ok(i >= 0 && j >= 0 && i !== j, `cannot swap ${a} and ${b}`)
  ;[out[i], out[j]] = [out[j], out[i]]
  return out
}

// sentinel fixtures for 25 shared tables and 18/24 art lists in tracked source order, plus swapped & missing variants
function orderedFiles(): Files {
  const sharedKeys = trackedListKeys('tables/shared.json')
  const art1Keys = trackedListKeys('art/angel-island-1.json')
  const art2Keys = trackedListKeys('art/angel-island-2.json')
  return {
    'directory.json': json({
      acts: [],
      records: [
        {id: 1, kind: 'shared tables', source: 'tables/shared.json'},
        {id: 2, kind: 'art', source: 'art/angel-island-1.json'},
        {id: 3, kind: 'art', source: 'art/angel-island-2.json'},
        {id: 4, kind: 'shared tables', source: 'tables/shared-reordered.json'},
        {id: 5, kind: 'shared tables', source: 'tables/shared-missing.json'},
        {id: 6, kind: 'art', source: 'art/act1-reordered.json'},
        {id: 7, kind: 'art', source: 'art/act1-missing.json'},
        {id: 8, kind: 'art', source: 'art/act2-reordered.json'},
        {id: 9, kind: 'art', source: 'art/act2-missing.json'},
      ],
    }),
    'tables/shared.json': json({lists: keyedLists(sharedKeys, sharedSentinel)}),
    'art/angel-island-1.json': json({act: 1, lists: keyedLists(art1Keys, label => artSentinel(1, label))}),
    'art/angel-island-2.json': json({act: 2, lists: keyedLists(art2Keys, label => artSentinel(2, label))}),
    'tables/shared-reordered.json': json({
      lists: keyedLists(swapped(SHARED_LISTS, 'opening flight starts', 'campaign bin run lengths'), sharedSentinel),
    }),
    'tables/shared-missing.json': json({
      lists: keyedLists(SHARED_LISTS.filter(label => label !== 'ribot_swing_offset'), sharedSentinel),
    }),
    'art/act1-reordered.json': json({
      act: 1, lists: keyedLists(swapped(ART_ACT_1_LISTS, 'c_dx', 'c_dy'), label => artSentinel(1, label)),
    }),
    'art/act1-missing.json': json({
      act: 1, lists: keyedLists(ART_ACT_1_LISTS.filter(label => label !== 'w_patch_start'), label => artSentinel(1, label)),
    }),
    'art/act2-reordered.json': json({
      act: 2, lists: keyedLists(swapped(ART_ACT_2_LISTS, 'pose_high', 'row_screen'), label => artSentinel(2, label)),
    }),
    'art/act2-missing.json': json({
      act: 2, lists: keyedLists(ART_ACT_2_LISTS.filter(label => label !== 'w_pivot'), label => artSentinel(2, label)),
    }),
  }
}

// --- tests ---

let outcomes: Record<string, Outcome> = {}
before(() => {
  const cases: Record<string, Files> = {ordered: orderedFiles()}
  const out = execFileSync('uv', ['run', 'python', '-B', 'tools/compact/compact_records_fixture.py'],
    {cwd: root, env: pythonEnv, input: json(cases), encoding: 'utf8', maxBuffer: 2 ** 26})
  outcomes = JSON.parse(out) as Record<string, Outcome>
})

// an accepted case's record payloads by id
function accepted(name: string) {
  const outcome = outcomes[name]
  assert.ok(outcome && 'records' in outcome, `${name} was refused: ${json(outcome)}`)
  return (id: number) => Buffer.from(outcome.records[id], 'hex')
}

test('shared numeric tables decode all 25 loader slots in order and catch a swap or missing slot', () => {
  const record = accepted('ordered')
  const expected = keyedLists(SHARED_LISTS, sharedSentinel)
  assert.deepEqual(decodeSharedTables(record(1)), expected)
  // swapping across the bank slot < 13 split preserves count 25, so only per-label sentinels catch it
  const reordered = decodeSharedTables(record(4))
  assert.equal(Object.keys(reordered).length, SHARED_LISTS.length)
  assert.notDeepEqual(reordered, expected)
  assert.deepEqual(reordered['opening flight starts'], expected['campaign bin run lengths'])
  assert.deepEqual(reordered['campaign bin run lengths'], expected['opening flight starts'])
  assert.throws(() => decodeSharedTables(record(5)), /shared table slot 25 \(ribot_swing_offset\) reads past record end/)
})

test('angel island art records decode 18/24 loader slots in order and catch swaps, missing lists & bad slots', () => {
  const record = accepted('ordered')
  for (const [act, labels, validId, reorderedId, missingId, swapA, swapB] of [
    [1, ART_ACT_1_LISTS, 2, 6, 7, 'c_dx', 'c_dy'],
    [2, ART_ACT_2_LISTS, 3, 8, 9, 'pose_high', 'row_screen'],
  ] as const) {
    const expected = keyedLists(labels, label => artSentinel(act, label))
    assert.deepEqual(decodeArtRecord(record(validId), act, labels), {ok: true, lists: expected})
    // a swap still has the right count & a valid recomputed checksum
    const reordered = decodeArtRecord(record(reorderedId), act, labels)
    if (!reordered.ok) assert.fail(`act ${act} reordered record failed wire checks: ${reordered.error}`)
    assert.equal(Object.keys(reordered.lists).length, labels.length)
    assert.notDeepEqual(reordered.lists, expected)
    assert.deepEqual(reordered.lists[swapA], expected[swapB])
    assert.deepEqual(reordered.lists[swapB], expected[swapA])
    assert.deepEqual(decodeArtRecord(record(missingId), act, labels), {ok: false, error: 'header'})
  }
  // decode Angel Island art list checks each sequential slot header after checksum verification (angel_island.py)
  const badSlot = Buffer.from(record(2))
  badSlot[12] = 2
  badSlot.writeUInt32BE(artAdler32(badSlot, badSlot.length), 8)
  assert.deepEqual(decodeArtRecord(badSlot, 1, ART_ACT_1_LISTS), {ok: false, error: 'slot'})
})
