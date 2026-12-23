// tools/compact/compact-records-synthetic.test.ts
// synthetic codec, boundary & refusal checks for scratch_edition.stored without genuine record files

import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {dirname, resolve} from 'node:path'
import {before, test} from 'node:test'
import {fileURLToPath} from 'node:url'
import {pythonEnv} from '../core/toolkit-root.mjs'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')

// reader-side constants copied from the scratch loaders (pack & terrain alphabets, printable ASCII,
// table archive slot order, scratch-vm LIST_ITEM_LIMIT), never from stored.py
const PACK = [..." !#$%&'()*+,-./0123456789:;<=>?@[]^_`abcdefghijklmnopqrstuvwxyz{|}~"]
const HCZ = [..."0123456789abcdefghijklmnopqrstuvwxyz!#$%&'()*+,-./:;<=>?@[]^_`{|~"]
const PRINTABLE = ' !"#$%&\'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~'
const LIST_LIMIT = 200_000
// install stored table archive unpacks rows 7..16 as value-table slots 6..15 into these lists, in order
const TABLE_LISTS = ['traversal row ids', 'traversal row families', 'traversal row expected kinds',
  'pack field streams', 'pack field offsets', 'pack lows', 'pack widths', 'pack scales', 'pack text flags', 'pack counts']

const range = (start: number, stop: number) => Array.from({length: stop - start}, (_, i) => start + i)
const repeat = (value: number, count: number) => Array<number>(count).fill(value)
const json = (value: unknown) => JSON.stringify(value)

// synthetic slot labels matching the 25 shared table slots and 18/24 art slots in level_data.py & angel_island.py
const SYNTHETIC_SHARED_SLOTS: readonly string[] = range(1, 26).map(i => `shared_${String(i).padStart(2, '0')}`)
const SYNTHETIC_ART_ACT_1_SLOTS: readonly string[] = range(1, 19).map(i => `art1_${String(i).padStart(2, '0')}`)
const SYNTHETIC_ART_ACT_2_SLOTS: readonly string[] = range(1, 25).map(i => `art2_${String(i).padStart(2, '0')}`)

type Value = number | string
type Lists = Record<string, Value[]>
type Act = Record<string, Value[]>
type Files = Record<string, string>
type Outcome = {records: Record<string, string>} | {rejected: string}
type ArtDecoded = {ok: true, lists: Record<string, number[]>} | {ok: false, error: string}
type Token = {kind: 'literal' | 'reference', symbols: number, length: number}
type Fixture = {
  acts?: Record<string, Act>, records: {id: number, kind: string, source?: string}[], dictionary?: string[],
  program?: number[], lookups?: {data: number[], tables: number[][]}, hydrocity?: Record<string, number[]>,
}

// --- the scratch readers ---

// scratch-vm's add to list does nothing once the list holds LIST_LIMIT items
function append<T>(list: T[], value: T) {
  if (list.length < LIST_LIMIT) list.push(value)
}

// item n of a list, 1-based; scratch answers '' outside it
const item = (list: readonly Value[], n: number): Value => list[n - 1] ?? ''

// split printable archive records: a 0 byte ends a row, any other byte b is letter b - 31 of the printable text
function splitRows(bytes: Uint8Array) {
  const rows: string[] = []
  let text = ''
  for (const byte of bytes) {
    if (byte === 0) {
      rows.push(text)
      text = ''
      continue
    }
    assert.ok(byte >= 32 && byte <= 126, `byte ${byte} has no printable letter`)
    text += PRINTABLE[byte - 32]
  }
  assert.equal(text, '', 'the reader drops a last row with no 0 byte after it')
  return rows
}

// a pack buf cursor; reading past the row means a token outran it, so the reader's loop would not stop at its end
function packRow(buf: string) {
  let pos = 1
  const letter = () => {
    if (pos > buf.length) throw new Error(`read past the end of a ${buf.length}-symbol row`)
    return buf[pos++ - 1]
  }
  const symbol = () => PACK.indexOf(letter()) + 1
  // read packed int n
  const int = (n: number) => {
    let out = 0
    for (let i = 0; i < n; i++) out = out * 67 + symbol() - 1
    return out
  }
  return {letter, symbol, int, done: () => pos > buf.length}
}

// unpack stored command tables, first loop: one-, two- & three-symbol literal indices, then back-references
function readCommandIndices(buf: string) {
  const row = packRow(buf), indices: Value[] = [], tokens: Token[] = []
  while (!row.done()) {
    const sym = row.symbol()
    if (sym < 35) {
      append(indices, sym)
      tokens.push({kind: 'literal', symbols: 1, length: 1})
    } else if (sym < 63) {
      append(indices, 35 + (sym - 35) * 67 + row.int(1))
      tokens.push({kind: 'literal', symbols: 2, length: 1})
    } else if (sym < 65) {
      append(indices, 1911 + (sym - 63) * 4489 + row.int(2))
      tokens.push({kind: 'literal', symbols: 3, length: 1})
    } else {
      let prev = indices.length - row.int(sym - 64) - 1
      const length = row.int(1) + 3 + (sym === 67 ? 1 : 0)
      for (let i = 0; i < length; i++) append(indices, item(indices, ++prev))
      tokens.push({kind: 'reference', symbols: sym - 64, length})
    }
  }
  return {indices, tokens}
}

// unpack stored value table: deltas, repeat & ramp runs, number literals & text literals
function readValueTable(buf: string) {
  const row = packRow(buf), values: Value[] = []
  let prev = 0
  while (!row.done()) {
    const sym = row.symbol()
    let len = 1, step = 0, val: Value = prev
    if (sym < 46) {
      prev += sym - 23
      val = prev
    } else if (sym < 62) {
      prev += (sym - 46) * 67 + row.int(1) - 535
      val = prev
    } else if (sym < 64) {
      prev += (sym - 62) * 4489 + row.int(2) - 4488
      val = prev
    } else if (sym < 66) {
      len = row.int(1) + 1
      step = sym === 65 ? 1 : 0
    } else {
      const count = row.int(1) + (sym === 66 ? 1 : 0)
      let text = ''
      for (let i = 0; i < count; i++) text += row.letter()
      val = text
      // change pack val by 0 casts a number literal the way scratch does (NaN -> 0)
      if (sym === 66) val = prev = (Number.isNaN(Number(text)) ? 0 : Number(text)) + 0
    }
    for (let i = 0; i < len; i++) {
      if (step === 1) val = ++prev
      append(values, val)
    }
  }
  return values
}

// append level field: width 0 repeats the low value, otherwise base-255 digits w/ 255 opening a back-reference
// copied from the whole level values list; returns the read position after the stream (undefined at width 0)
function appendLevelField(bytes: Uint8Array, values: Value[], offset: number, stream: number, lists: Lists) {
  const width = Number(item(lists['pack widths'], stream)), low = Number(item(lists['pack lows'], stream))
  const count = Number(item(lists['pack counts'], stream)), scale = Number(item(lists['pack scales'], stream))
  const text = Number(item(lists['pack text flags'], stream)) === 1
  const push = (decoded: number) => append(values, text ? item(lists['pack strings'], decoded) : decoded / scale)
  const origin = values.length + count
  if (width === 0) {
    for (let i = 0; i < count; i++) push(low)
    return undefined
  }
  let position = offset
  const digit = () => {
    if (position > bytes.length) throw new Error(`stream ${stream} reads past its act record`)
    return bytes[position++ - 1]
  }
  const readNumber = (digits: number) => {
    let out = 0
    for (let i = 0; i < digits; i++) out = out * 255 + digit()
    return out
  }
  // repeat until length = origin: once past it, or capped short of it, the scratch loop never ends
  while (values.length !== origin) {
    if (values.length > origin || values.length === LIST_LIMIT) throw new Error(`stream ${stream} never stops`)
    const symbol = digit()
    if (symbol === 255) {
      const length = readNumber(2), distance = readNumber(3)
      for (let i = 0; i < length; i++) append(values, item(values, values.length - distance + 1))
      continue
    }
    let decoded = symbol
    for (let i = 1; i < width; i++) decoded = decoded * 255 + digit()
    push(decoded + low)
  }
  return position
}

// unpack active fields: every field of the act, by its row in the act-major field tables, into one list
function unpackActiveFields(bytes: Uint8Array, act: number, lists: Lists) {
  const values: Value[] = [], spans = new Map<number, number>(), placed: [string, number, number][] = []
  const names = lists['pack field names']
  for (let field = 1; field <= names.length; field++) {
    const at = (act - 1) * names.length + field
    const stream = Number(item(lists['pack field streams'], at))
    if (stream <= 0) continue
    const offset = Number(item(lists['pack field offsets'], at)), start = values.length
    const end = appendLevelField(bytes, values, offset, stream, lists)
    if (end !== undefined) {
      assert.equal(spans.get(offset) ?? end, end, `two fields read the stream at ${offset} differently`)
      spans.set(offset, end)
    }
    placed.push([String(names[field - 1]), start, Number(item(lists['pack counts'], stream))])
  }
  const fields = Object.fromEntries(placed.map(([name, start, count]) => [name, values.slice(start, start + count)]))
  return {fields, total: values.length, spans}
}

// the streams an act's fields read cover its record end to end, each read stopping where the next begins
function assertTiled(spans: Map<number, number>, size: number) {
  let next = 1
  for (const [start, end] of [...spans].sort(([a], [b]) => a - b)) {
    assert.equal(start, next, 'an act record holds bytes no field reads')
    next = end
  }
  assert.equal(next, size + 1, 'an act record holds bytes no field reads')
}

// unpack hydrocity terrain tables: four archive rows (widths 2, 2, 2, 3) appended to one table
function unpackHydrocity(rows: readonly string[]) {
  const table: Value[] = [], ends: number[] = []
  for (const [stream, width] of [[1, 2], [2, 2], [3, 2], [4, 3]] as const) {
    const text = String(item(rows, stream))
    let cursor = 1
    const digit = () => {
      if (cursor > text.length) throw new Error(`hydrocity stream ${stream} reads past its row`)
      return HCZ.indexOf(text[cursor++ - 1])
    }
    while (cursor <= text.length) {
      const first = digit()
      if (first === 64) {
        const run = digit()
        for (let i = 0; i < run; i++) append(table, 0)
        continue
      }
      let value = first
      for (let i = 1; i < width; i++) value = value * 64 + digit()
      append(table, value)
    }
    ends.push(table.length)
  }
  return {table, ends}
}

// decode shared numeric tables: 25 sequential tables dispatched by slot (level_data.py)
function decodeSharedTables(bytes: Uint8Array, labels: readonly string[]) {
  const tables: Record<string, number[]> = {}
  let pos = 0
  const byte = (label: string, slot: number) => {
    if (pos >= bytes.length) throw new Error(`shared table slot ${slot} (${label}) reads past record end`)
    return bytes[pos++]
  }
  for (let slot = 1; slot <= labels.length; slot++) {
    const label = labels[slot - 1]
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
  assert.equal(pos, bytes.length, 'shared tables record has trailing bytes past last slot')
  return tables
}

// verify art checksum skips bytes 9..12 (1-based), computing Adler-32 over header 1..8 & payload 13..end
function artAdler32(bytes: Uint8Array, end: number) {
  let s1 = 1, s2 = 0
  for (let i = 0; i < end; i++) {
    if (i >= 8 && i < 12) continue
    s1 = (s1 + bytes[i]) % 65521
    s2 = (s2 + s1) % 65521
  }
  return s2 * 65536 + s1
}

// verify art checksum + decode art list + load active art (angel_island.py)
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

// --- synthetic fixtures ---

// a non-constant width-2 stream whose repeats encode as back-references at their longest length
const periodic = (count: number) => range(0, count).map(i => i % 300)
// printable text w/ the pack alphabet's last symbol, a space, a quote & a backslash, all read back raw
const edgeText = (length: number) => range(0, length).map(i => ' ~"\\az'[i % 6]).join('')

// line n of commands/dictionary.txt is command index n; the first lines carry value-table edge operands
function dictionary(size: number) {
  const edges = ['1 1', '2 ""', `2 ${json(edgeText(66))}`, '3 0.5', '4 -4489']
  return [...edges, ...range(edges.length + 1, size + 1).map(n => `1 ${n}`)]
}

const PROGRAM = [
  // first & last one-symbol, first & last two-symbol, then both three-symbol prefixes up to the last literal index
  1, 34, 35, 1910, 1911, 6399, 6400, 10_888,
  // period 10, so 69 entries copy from distance 10 (one distance symbol, longest length)
  ...range(0, 79).map(i => 501 + i % 10),
  // 69 entries copied from distance 69 (two distance symbols)
  ...range(1001, 1070), ...range(1001, 1070),
  // 70 entries copied from distance 4,570 (three distance symbols, longest length)
  ...range(1101, 1171), ...range(2000, 6399), ...range(6401, 6502), ...range(1101, 1171),
]
// one-, two- & three-symbol delta edges, a delta past them (a number literal), the longest repeat & ramp runs, then
// repeats up to one full scratch list
const LOOKUP_HEAD = [22, 0, 536, 1, 4490, 2, 4492, ...repeat(4492, 67), ...range(4493, 4560)]
const LOOKUP_DATA = LOOKUP_HEAD.concat(repeat(4559, LIST_LIMIT - LOOKUP_HEAD.length))
const TRAVERSAL = {'row ids': [3, 1, 4, 1, 5, 9, 2, 6], 'row families': [0, 0, 1, 2], 'expected kinds': [7, -7, 0]}

const NAMES = range(0, 186).map(i => `f${String(i).padStart(3, '0')}`)
const STRINGS = range(0, 503).map(i => `s${i}`)
const GEOMETRY: Record<string, Act> = {
  // two fields w/ the same values share one stored stream but decode twice: 200,000 values, one full list
  'test/1': {f000: periodic(100_000), f001: periodic(100_000)},
  // text, binary fractions, a constant, a three-digit field & single values make up 186 names and 503 strings
  'test/2': {
    f002: [...STRINGS, ...STRINGS], f003: range(-40, 40).map(k => k / 4), f004: repeat(7, 50),
    f005: [-5000, 70_000, 0, 65_020, -5000], ...Object.fromEntries(NAMES.slice(6).map((name, k) => [name, [k]])),
  },
}

// each stream under one list, LIST_LIMIT entries together (plus extra): the widest values, a lone zero (a literal at
// width 2, a run at width 3) & zero runs at their longest
function hydrocity(extra = 0) {
  return {
    cells: [4095, 0, 1, ...repeat(0, 49_997 + extra)],
    slots: range(0, 50_000).map(i => i % 97 ? 0 : i % 4096),
    'run rows': range(0, 50_000).map(i => i % 1000 === 1 ? 63 : 0),
    runs: [262_143, 0, 5, ...repeat(0, 49_997)],
  }
}

// unique sentinel per synthetic shared slot: s24 literals, repeats, 2-byte & 1-byte deltas & fractional scale
function sharedSentinel(label: string) {
  const slot = SYNTHETIC_SHARED_SLOTS.indexOf(label) + 1
  if (slot === 0) return [-999_999]
  const base = slot * 10_000
  return [base, base, base, base - 200, base - 199, slot % 2 ? slot / 4 : -slot]
}

// unique sentinel per synthetic art slot: ints, half-steps, repeats, ramps & back-references
function artSentinel(act: 1 | 2, label: string) {
  const labels = act === 1 ? SYNTHETIC_ART_ACT_1_SLOTS : SYNTHETIC_ART_ACT_2_SLOTS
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

// synthetic shared-table and art fixtures covering slot ordering, swaps & missing slots w/o touching disk
function syntheticOrderedFiles(): Files {
  return {
    'directory.json': json({
      acts: [],
      records: [
        {id: 1, kind: 'shared tables', source: 'tables/synthetic-shared.json'},
        {id: 2, kind: 'art', source: 'art/synthetic-act1.json'},
        {id: 3, kind: 'art', source: 'art/synthetic-act2.json'},
        {id: 4, kind: 'shared tables', source: 'tables/synthetic-shared-reordered.json'},
        {id: 5, kind: 'shared tables', source: 'tables/synthetic-shared-missing.json'},
        {id: 6, kind: 'art', source: 'art/synthetic-act1-reordered.json'},
        {id: 7, kind: 'art', source: 'art/synthetic-act1-missing.json'},
        {id: 8, kind: 'art', source: 'art/synthetic-act2-reordered.json'},
        {id: 9, kind: 'art', source: 'art/synthetic-act2-missing.json'},
      ],
    }),
    'tables/synthetic-shared.json': json({lists: keyedLists(SYNTHETIC_SHARED_SLOTS, sharedSentinel)}),
    'art/synthetic-act1.json': json({act: 1, lists: keyedLists(SYNTHETIC_ART_ACT_1_SLOTS, label => artSentinel(1, label))}),
    'art/synthetic-act2.json': json({act: 2, lists: keyedLists(SYNTHETIC_ART_ACT_2_SLOTS, label => artSentinel(2, label))}),
    'tables/synthetic-shared-reordered.json': json({
      lists: keyedLists(swapped(SYNTHETIC_SHARED_SLOTS, 'shared_12', 'shared_13'), sharedSentinel),
    }),
    'tables/synthetic-shared-missing.json': json({
      lists: keyedLists(SYNTHETIC_SHARED_SLOTS.filter(label => label !== 'shared_25'), sharedSentinel),
    }),
    'art/synthetic-act1-reordered.json': json({
      act: 1, lists: keyedLists(swapped(SYNTHETIC_ART_ACT_1_SLOTS, 'art1_03', 'art1_04'), label => artSentinel(1, label)),
    }),
    'art/synthetic-act1-missing.json': json({
      act: 1, lists: keyedLists(SYNTHETIC_ART_ACT_1_SLOTS.filter(label => label !== 'art1_18'), label => artSentinel(1, label)),
    }),
    'art/synthetic-act2-reordered.json': json({
      act: 2, lists: keyedLists(swapped(SYNTHETIC_ART_ACT_2_SLOTS, 'art2_16', 'art2_17'), label => artSentinel(2, label)),
    }),
    'art/synthetic-act2-missing.json': json({
      act: 2, lists: keyedLists(SYNTHETIC_ART_ACT_2_SLOTS.filter(label => label !== 'art2_24'), label => artSentinel(2, label)),
    }),
  }
}

// in-memory source files a synthetic fixture's directory feeds to compact_records_fixture.py
function files(fixture: Fixture): Files {
  const {acts = {}, records, dictionary: lines, program = [], lookups, hydrocity: streams} = fixture
  const out: Files = {
    'directory.json': json({acts: Object.keys(acts), records}), 'tables/traversal.json': json({lists: TRAVERSAL}),
  }
  for (const [act, fields] of Object.entries(acts)) {
    out[`geometry/${act.replaceAll('/', '-')}.json`] = json({act, fields})
  }
  if (lines) {
    out['commands/dictionary.txt'] = lines.join('\n')
    out['commands/program.txt'] = program.map(n => lines[n - 1]).join('\n')
    out['commands/lookups.json'] = json({lookups: lookups ?? {data: [1], tables: [[0, 1]]}})
  }
  if (streams) out['terrain/test.json'] = json({streams})
  return out
}

const BOUNDARY: Fixture = {
  acts: GEOMETRY,
  records: [{id: 1, kind: 'geometry'}, {id: 2, kind: 'geometry'}, {id: 3, kind: 'table archive'},
    {id: 4, kind: 'command archive'}, {id: 5, kind: 'hydrocity terrain', source: 'terrain/test.json'}],
  dictionary: dictionary(10_888), program: PROGRAM, lookups: {data: LOOKUP_DATA, tables: [[0, 5], [5, 10]]},
  hydrocity: hydrocity(),
}
const commands = (fixture: Partial<Fixture>): Fixture =>
  ({records: [{id: 1, kind: 'command archive'}], dictionary: dictionary(5), program: [1], ...fixture})
const oneAct = (fields: Act): Fixture => ({acts: {'test/1': fields}, records: [{id: 1, kind: 'geometry'}]})
// one past each last legal value, refused for that reason alone
const REFUSED: Record<string, [Fixture, RegExp]> = {
  'a command index on the back-reference marker': [commands({dictionary: dictionary(10_889), program: [1, 10_889]}),
    /command indices must stay within 1\.\.10888, got 1\.\.10889/],
  'a text operand past one length symbol': [commands({dictionary: [...dictionary(5), `2 ${json(edgeText(67))}`]}),
    /has 67 characters, over 66/],
  'a command program past one list': [commands({program: repeat(1, LIST_LIMIT + 1)}),
    /command program has 200001 entries, over 200000/],
  'a lookup table past one list': [commands({lookups: {data: repeat(0, LIST_LIMIT + 1), tables: [[0, 1]]}}),
    /value table has 200001 items, over 200000/],
  'an act past one list through a repeated field': [oneAct({f000: periodic(100_001), f001: periodic(100_001)}),
    /test\/1 decodes 200002 level values, over 200000/],
  'hydrocity streams past one shared list': [
    {records: [{id: 1, kind: 'hydrocity terrain', source: 'terrain/test.json'}], hydrocity: hydrocity(1)},
    /combined Hydrocity table exceeds 200000 items/],
  'a 187th field name': [{acts: {'test/1': {f000: [1], f001: [1]}, 'test/2': {...GEOMETRY['test/2'], f186: [0]}},
    records: [{id: 1, kind: 'table archive'}]}, /copies 503 strings & 186 field names, not 503 & 187/],
}
const ALONE = 'the repeated field alone'

// --- tests ---

let outcomes: Record<string, Outcome> = {}
before(() => {
  const cases: Record<string, Files> = {
    boundary: files(BOUNDARY), ordered: syntheticOrderedFiles(), [ALONE]: files(oneAct({f000: periodic(100_001)})),
  }
  for (const [name, [fixture]] of Object.entries(REFUSED)) cases[name] = files(fixture)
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

test('command archive reads back tier-edge indices, longest back-references & value-table edges', () => {
  const rows = splitRows(accepted('boundary')(4))
  assert.equal(rows.length, 6)
  const {indices, tokens} = readCommandIndices(rows[0])
  assert.deepEqual(indices, PROGRAM)
  assert.deepEqual(tokens.slice(0, 8).map(token => token.symbols), [1, 1, 2, 2, 3, 3, 3, 3])
  for (const [symbols, length] of [[1, 69], [2, 69], [3, 70]]) {
    const found = tokens.some(token => token.kind === 'reference' && token.symbols === symbols
      && token.length === length)
    assert.ok(found, `no back-reference of ${length} w/ ${symbols} distance symbols`)
  }
  // read stored opcode and field: native command program & operands, both indexed by dictionary line
  const lines = dictionary(10_888)
  assert.deepEqual(readValueTable(rows[1]), lines.map(line => Number(line.slice(0, line.indexOf(' ')))))
  assert.deepEqual(readValueTable(rows[2]), lines.map(line => JSON.parse(line.slice(line.indexOf(' ') + 1))))
  assert.deepEqual(readValueTable(rows[3]), LOOKUP_DATA)
  assert.deepEqual(rows.slice(4).map(row => readValueTable(row)), [[0, 5], [5, 10]])
})

test('table archive & geometry read back 503 strings, 186 names and a full act w/ a repeated field', () => {
  const record = accepted('boundary')
  const rows = splitRows(record(3))
  assert.equal(rows.length, 6 + TABLE_LISTS.length + 503 + 186)
  assert.deepEqual(rows.slice(0, 6), ['0', '0', '0', '0', '0', '0'])
  const lists: Lists = {'pack strings': rows.slice(16, 519), 'pack field names': rows.slice(519)}
  TABLE_LISTS.forEach((name, k) => { lists[name] = readValueTable(rows[6 + k]) })
  assert.deepEqual(TABLE_LISTS.slice(0, 3).map(name => lists[name]), Object.values(TRAVERSAL))
  assert.deepEqual([...lists['pack field names']].sort(), NAMES)
  for (const [index, act] of Object.keys(GEOMETRY).entries()) {
    const bytes = record(index + 1)
    const {fields, total, spans} = unpackActiveFields(bytes, index + 1, lists)
    assert.deepEqual(fields, GEOMETRY[act])
    assertTiled(spans, bytes.length)
    if (index === 0) assert.equal(total, LIST_LIMIT)
  }
  // the repeated field is one stored stream, so the act record holds its bytes once
  const row = (name: string) => lists['pack field names'].indexOf(name) + 1
  for (const table of ['pack field streams', 'pack field offsets']) {
    assert.equal(item(lists[table], row('f000')), item(lists[table], row('f001')))
  }
})

test('hydrocity rows read back four streams filling one shared list, w/ their offsets', () => {
  const rows = splitRows(accepted('boundary')(5))
  assert.equal(rows.length, 4)
  const streams = Object.values(hydrocity())
  const {table, ends} = unpackHydrocity(rows)
  let end = 0
  assert.deepEqual(ends, streams.map(stream => end += stream.length))
  assert.equal(table.length, LIST_LIMIT)
  assert.deepEqual(table, streams.flat())
})

test('shared numeric tables decode 25 synthetic slots in order and catch a swap or missing slot', () => {
  const record = accepted('ordered')
  const expected = keyedLists(SYNTHETIC_SHARED_SLOTS, sharedSentinel)
  assert.deepEqual(decodeSharedTables(record(1), SYNTHETIC_SHARED_SLOTS), expected)
  const reordered = decodeSharedTables(record(4), SYNTHETIC_SHARED_SLOTS)
  assert.equal(Object.keys(reordered).length, SYNTHETIC_SHARED_SLOTS.length)
  assert.notDeepEqual(reordered, expected)
  assert.deepEqual(reordered.shared_12, expected.shared_13)
  assert.deepEqual(reordered.shared_13, expected.shared_12)
  assert.throws(() => decodeSharedTables(record(5), SYNTHETIC_SHARED_SLOTS),
    /shared table slot 25 \(shared_25\) reads past record end/)
})

test('art records decode 18/24 synthetic slots in order and catch swaps, missing lists, bad slots & bad checksums', () => {
  const record = accepted('ordered')
  for (const [act, labels, validId, reorderedId, missingId, swapA, swapB] of [
    [1, SYNTHETIC_ART_ACT_1_SLOTS, 2, 6, 7, 'art1_03', 'art1_04'],
    [2, SYNTHETIC_ART_ACT_2_SLOTS, 3, 8, 9, 'art2_16', 'art2_17'],
  ] as const) {
    const expected = keyedLists(labels, label => artSentinel(act, label))
    assert.deepEqual(decodeArtRecord(record(validId), act, labels), {ok: true, lists: expected})
    const reordered = decodeArtRecord(record(reorderedId), act, labels)
    if (!reordered.ok) assert.fail(`act ${act} reordered record failed wire checks: ${reordered.error}`)
    assert.equal(Object.keys(reordered.lists).length, labels.length)
    assert.notDeepEqual(reordered.lists, expected)
    assert.deepEqual(reordered.lists[swapA], expected[swapB])
    assert.deepEqual(reordered.lists[swapB], expected[swapA])
    assert.deepEqual(decodeArtRecord(record(missingId), act, labels), {ok: false, error: 'header'})
  }
  // corrupting a slot index w/ a recomputed checksum fails slot checks; flipping payload w/o recomputing fails checksum
  const badSlot = Buffer.from(record(2))
  badSlot[12] = 2
  badSlot.writeUInt32BE(artAdler32(badSlot, badSlot.length), 8)
  assert.deepEqual(decodeArtRecord(badSlot, 1, SYNTHETIC_ART_ACT_1_SLOTS), {ok: false, error: 'slot'})
  const badChecksum = Buffer.from(record(2))
  badChecksum[badChecksum.length - 1] ^= 1
  assert.deepEqual(decodeArtRecord(badChecksum, 1, SYNTHETIC_ART_ACT_1_SLOTS), {ok: false, error: 'checksum'})
})

// stored.sheets(), which content.assets() needs before verification packs anything, refuses each case
test('the level data sheets refuse records past what their readers can read', () => {
  for (const [name, [, reason]] of Object.entries(REFUSED)) {
    const outcome = outcomes[name]
    assert.ok(outcome && 'rejected' in outcome, `${name} was accepted`)
    assert.match(outcome.rejected, reason, name)
  }
  // the same stream once is within one list, so the repeated field case was refused for its count
  accepted(ALONE)
})
