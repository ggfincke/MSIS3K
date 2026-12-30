// tools/verify/scratch-sk.ts
// real-browser stock scratch verification cases for the eight-zone &k campaign

import {readFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {join, resolve} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {appendColumn} from '../build/map-budget.ts'
import {checkSkReceipt, SK_ZONES} from './scratch-sk-inventory.ts'
import {toolkit} from '../core/toolkit-root.mjs'
import {scratchExtensionProblems} from '../core/turbowarp-extensions.mjs'
import {bootVmInPage, exportVmSb3, openRuntimeSession, type BrowserSession, type ExportedSb3Info} from './scratch-browser.ts'
import {
  COMPACT_ASSET_LIMIT, COMPACT_SAVE_LIMIT, SCRATCH_LIST_LIMIT, SK_EXPECTED_GIANT_RINGS, SK_PLAYED_MIN_MOVE,
  SK_PLAYABLE_WAIT_STEPS, SK_PLAYED_MIN_TICKS, SK_SIMULATION_SPRITE, SK_STATE_FIELDS, ZONE_ISSUER_LAUNCH_BASE, ZONE_ISSUER_MUSHROOM_HILL,
  SK_DRIVE_TICKS, SK_PLAYED_PROGRESS, encodeV2Password, inspectArchiveStatic, sha256, skPlayedInput, skPlayedSaveName, skStandaloneExit,
  SK_BELOW_SEVEN, SK_FBZ_HANDOFF, SK_ROUTE_ARENA, SK_ROUTE_CARRY, SK_ROUTE_RING_SUBTYPE, SK_ROUTE_SEVEN, SK_TIME_OVER, carriesProgress, skRoutePassword,
  skPlayedCharacter, skSaveProgress, skStockCapacity, skStockFrames, skStockRestart,
  type CaseResult, type CaseRunContext, type CliOptions, type SkSaveSample as SaveSample, type SkFrameDigest,
  type SkPlayedMapSave, type StaticArchiveSummary,
} from './scratch-types.ts'

const require = createRequire(join(toolkit, 'package.json'))
const JSZip = require('jszip')

// * turbowarp-only opcode prefixes that must never appear in a stock scratch &k archive
const TW_OPCODE_RE = /^(?:tw_|lms|ls_|gamepad_|runtime_|sensing_get_gamepad|argument_editor_)/i
const SUPER_EMERALD_RE = /super.?emerald|emerald.?trad/i

export interface SkArchiveStructure {
  simulationSprite: string | null
  hasCharactersSprite: boolean
  characterFrameCount: number
  characterFramesNumeric: boolean
  inventory: Awaited<ReturnType<typeof checkSkReceipt>>
  records: TransferRecord[]
  hasProgressProcedures: boolean
  targetCount: number
  totalBlocks: number
  totalScripts: number
  totalProcedures: number
  totalComments: number
  turboWarpOpcodes: string[]
  superEmeraldNames: string[]
  extensionProblems: string[]
  passed: boolean
}

function getList(target: any, name: string): unknown[] | null {
  for (const entry of Object.values<[string, unknown[]]>(target?.lists ?? {})) {
    if (Array.isArray(entry) && entry[0] === name && Array.isArray(entry[1])) return entry[1]
  }
  return null
}

function collectProcedureNames(target: any): Set<string> {
  const names = new Set<string>()
  for (const block of Object.values<any>(target?.blocks ?? {})) {
    if (block?.opcode === 'procedures_prototype' && typeof block.mutation?.proccode === 'string') {
      names.add(block.mutation.proccode)
    }
  }
  return names
}

type Column = (number | string)[]
type TransferRecord = {
  id: number, kind: string, start: number, size: number,
  fields: [name: string, offset: number, count: number][], digest: string,
}

const TABLE_NAMES = [
  'pack field streams', 'pack field offsets', 'pack lows', 'pack widths', 'pack scales',
  'pack text flags', 'pack counts', 'pack strings', 'pack field names',
]

// decode the verified sheet bytes independently of the clone's live directory and scratch copy loops
function geometryColumn(tables: Column[], slot: number, bytes: Buffer): Column {
  const [streams, offsets, lows, widths, scales, flags, counts, strings] = tables
  const stream = Number(streams[slot]) - 1
  const width = Number(widths[stream]), count = Number(counts[stream])
  const low = Number(lows[stream]), scale = Number(scales[stream]), flag = flags[stream]
  let cursor = Number(offsets[slot]) - 1
  if (!Number.isInteger(count) || count < 0 || count > SCRATCH_LIST_LIMIT || !Number.isInteger(width)
      || width < 0 || !Number.isInteger(cursor) || cursor < 0 || cursor + width > bytes.length)
    throw Error('Invalid geometry stream at slot ' + slot)
  const digits = (length: number) => {
    let value = 0
    for (let i = 0; i < length; i++) value = value * 255 + bytes.readUInt8(cursor++)
    return value
  }
  const values: Column = []
  while (values.length < count) {
    if (width && bytes[cursor] === 255) {
      cursor++
      const length = digits(2), distance = digits(3)
      if (!length || !distance || distance > values.length || values.length + length > count)
        throw Error('Invalid geometry run at slot ' + slot)
      for (let i = 0; i < length; i++) values.push(values[values.length - distance])
    } else {
      const raw = low + digits(width)
      const value = flag === 0 ? raw / scale : flag === 1 ? strings[raw - 1] : Number(strings[raw - 1])
      if (typeof value !== 'string' && !Number.isFinite(value)) throw Error('Invalid geometry value at slot ' + slot)
      values.push(value)
    }
  }
  return values
}

// stored._encode_indices uses one to three base-67 digits for literals and overlapping copies
function commandColumn(row: string, count: number, dictionary: number) {
  const alphabet = " !#$%&'()*+,-./0123456789:;<=>?@[]^_`abcdefghijklmnopqrstuvwxyz{|}~"
  let cursor = 0
  const digit = () => {
    const value = alphabet.indexOf(row[cursor++])
    if (value < 0) throw Error('Invalid command page digit')
    return value
  }
  const values: number[] = []
  while (cursor < row.length) {
    const symbol = digit()
    if (symbol < 34) values.push(symbol + 1)
    else if (symbol < 62) values.push(35 + (symbol - 34) * 67 + digit())
    else if (symbol < 64) values.push(1911 + (symbol - 62) * 4489 + digit() * 67 + digit())
    else {
      let distance = digit()
      for (let i = 64; i < symbol; i++) distance = distance * 67 + digit()
      const length = digit() + (symbol === 66 ? 4 : 3)
      if (distance >= values.length) throw Error('Invalid command page run')
      for (let i = 0; i < length; i++) values.push(values[values.length - distance - 1])
    }
    if (values.length > count) throw Error('Oversized command page')
  }
  if (values.length !== count || values.some(value => value > dictionary)) throw Error('Invalid command page')
  return values
}

function transferRecords(stage: any, sim: any, compact: any, bytes: Buffer): TransferRecord[] {
  const records: TransferRecord[] = compact.records.map((record: any) => ({...record, fields: [], digest: ''}))
  const first = getList(stage, 'pack first records')!, lengthsByMap = getList(stage, 'pack record counts')!
  const addresses = getList(sim, 'record code starts')!, counts = getList(sim, 'record code counts')!
  const tables: Column[] = TABLE_NAMES.map(() => [])
  const dictionary: Column[] = [[], []]
  const payload = (record: TransferRecord) => record.size ? bytes.subarray(record.start, record.start + record.size)
    : bytes.subarray(0, 0)
  for (const record of records) {
    const {id, kind} = record
    if (kind.endsWith('geometry')) continue
    const rows = payload(record).toString('latin1').split('\0')
    if (rows.pop() !== '') throw Error('Truncated optical record ' + id)
    if (kind.endsWith('commands')) {
      const count = Number(counts[id - 1])
      if (rows.length !== 1) throw Error('Unexpected command rows ' + id)
      record.fields.push(['sk_cmd_program', Number(addresses[id - 1]) - 1, count])
      record.digest = sha256(JSON.stringify([commandColumn(rows[0], count, compact.bytecode.dictionaryEntries)]))
      continue
    }
    const directory = kind === 'table archive'
    const columns = directory ? tables : dictionary
    const names = directory ? TABLE_NAMES : ['sk_cmd_ops', 'sk_cmd_operands']
    if (rows.length !== names.length) throw Error('Unexpected optical columns ' + id)
    const slices = columns.map((column, i) => {
      const start = column.length
      appendColumn(rows[i], column)
      record.fields.push([names[i], start, column.length - start])
      return column.slice(start)
    })
    record.digest = sha256(JSON.stringify(slices))
  }

  const names = tables[8]
  const lengths = new Map<string, number>()
  for (const record of records) {
    if (!record.kind.endsWith('geometry')) continue
    if (first.includes(record.id)) lengths.clear()
    const slices: Column[] = []
    let items = 0
    for (const [i, name] of names.entries()) {
      const slot = (record.id - 1) * names.length + i
      if (tables[0][slot] === 0) continue
      const values = geometryColumn(tables, slot, payload(record))
      const offset = lengths.get(String(name)) ?? 0
      items += values.length
      if (items > SCRATCH_LIST_LIMIT || offset + values.length > SCRATCH_LIST_LIMIT)
        throw Error('Oversized decoded geometry record ' + record.id)
      lengths.set(String(name), offset + values.length)
      record.fields.push([String(name), offset, values.length])
      slices.push(values)
    }
    record.digest = sha256(JSON.stringify(slices))
  }
  for (const [i, key] of compact.maps.entries()) {
    const start = Number(first[i]) - 1
    const end = start + Number(lengthsByMap[i])
    const items = records.slice(start, end).flatMap(row => row.fields).reduce((total, field) => total + field[2], 0)
    if (items !== compact.lists.mapItems[key]) throw Error('Incorrect optical map inventory ' + key)
  }
  return records
}

// inspect generated block structure, character table, giant rings and stock scratch constraints
export async function inspectSkArchiveStructure(
  archivePath: string, opts?: CliOptions, info?: StaticArchiveSummary,
): Promise<SkArchiveStructure> {
  const summary = info ?? await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const bytes = await readFile(archivePath)
  if (sha256(bytes) !== summary.sha256) throw Error('SK archive changed during inspection')
  const zip = await JSZip.loadAsync(bytes)
  const projectFile = zip.file('project.json')
  if (!projectFile) throw new Error('Archive missing project.json: ' + archivePath)
  const project = JSON.parse(await projectFile.async('string'))
  const targets: any[] = Array.isArray(project.targets) ? project.targets : []
  const stage = targets.find(t => t.isStage)
  const sim = targets.find(t => t.name === SK_SIMULATION_SPRITE)
  const records: TransferRecord[] = []
  const inventory = await checkSkReceipt(project, summary, name => zip.file(name).async('nodebuffer'),
    opts?.manifest, opts?.prototype, (compact, bytes) => records.push(...transferRecords(stage, sim, compact, bytes)))
  if (Object.keys(zip.files).length !== summary.assetCount + 1) throw Error('Unexpected SK archive members')
  const extensionProblems = scratchExtensionProblems(project)

  let totalBlocks = 0
  let totalScripts = 0
  let totalProcedures = 0
  let totalComments = 0
  const turboWarpOpcodes = new Set<string>()
  const superEmeraldNames: string[] = []
  const allProcedures = new Set<string>()
  let simulationSprite: string | null = null

  for (const target of targets) {
    const blocks = Object.values<any>(target.blocks ?? {})
    totalBlocks += blocks.length
    totalScripts += blocks.filter(b => b?.topLevel).length
    totalComments += Object.keys(target.comments ?? {}).length
    const procs = collectProcedureNames(target)
    totalProcedures += procs.size
    for (const p of procs) allProcedures.add(p)

    for (const b of blocks) {
      if (typeof b?.opcode === 'string' && TW_OPCODE_RE.test(b.opcode)) {
        turboWarpOpcodes.add(b.opcode)
      }
    }
    if (!target.isStage && typeof target.name === 'string') {
      if (target.name === SK_SIMULATION_SPRITE) {
        simulationSprite = target.name
      }
    }
    for (const entry of Object.values<[string, unknown]>(target.variables ?? {})) {
      const name = String(entry?.[0] ?? '')
      if (SUPER_EMERALD_RE.test(name)) superEmeraldNames.push(`${target.name}:var:${name}`)
    }
    for (const entry of Object.values<[string, unknown[]]>(target.lists ?? {})) {
      const name = String(entry?.[0] ?? '')
      if (SUPER_EMERALD_RE.test(name)) superEmeraldNames.push(`${target.name}:list:${name}`)
    }
  }

  const charTarget = targets.find(t => !t.isStage && t.name === 'characters')
  const charFrames = getList(charTarget, 'mhz_character_frames') ?? []
  const costumeCount = Array.isArray(charTarget?.costumes) ? charTarget.costumes.length : 0
  const characterFramesNumeric = charFrames.length > 0 && charFrames.every(item => {
    const num = Number(item)
    return Number.isInteger(num) && num >= 1 && num <= costumeCount
  })

  const hasProgressProcedures = allProcedures.has('s3k code encode') && allProcedures.has('s3k code decode')

  const passed = summary.projectJsonBytes <= COMPACT_SAVE_LIMIT && summary.largestAsset.bytes < COMPACT_ASSET_LIMIT
    && Boolean(simulationSprite)
    && Boolean(charTarget)
    && characterFramesNumeric
    && hasProgressProcedures
    && turboWarpOpcodes.size === 0
    && superEmeraldNames.length === 0
    && extensionProblems.length === 0
    && totalBlocks > 0
    && totalScripts > 0

  return {
    simulationSprite,
    hasCharactersSprite: Boolean(charTarget),
    characterFrameCount: charFrames.length,
    characterFramesNumeric,
    inventory, records,
    hasProgressProcedures,
    targetCount: targets.length,
    totalBlocks,
    totalScripts,
    totalProcedures,
    totalComments,
    turboWarpOpcodes: [...turboWarpOpcodes].sort(),
    superEmeraldNames,
    extensionProblems,
    passed,
  }
}

// install page-side helpers for &k menus, lock-on opening wait, password entry and object queries
async function installSkPageHelpers(page: any, structure: SkArchiveStructure, exportPeak = true): Promise<void> {
  await page.evaluate(({fields, exportPeak}: {fields: readonly string[], exportPeak: boolean}) => {
    const g = (window as any).__msis3

    const snap = () => g.readFields(fields)
    const rt = g.rt
    const registers = g.v('simulation registers').length
    const listPeaks: Record<string, number> = Object.create(null)
    const capacity = {listPeaks, clones: 0, listItems: 0, listName: '', mutations: 0, overflow: '', simulationClones: 0}
    const originalCounter = rt.changeCloneCounter.bind(rt)
    rt.changeCloneCounter = (amount: number) => {
      originalCounter(amount)
      capacity.clones = Math.max(capacity.clones, rt._cloneCounter)
    }
    const available = rt.clonesAvailable.bind(rt)
    rt.clonesAvailable = () => {
      const result = available()
      if (!result) capacity.overflow = 'clone limit'
      return result
    }
    // observe attempted appends before scratch silently drops excess items, even inside a warp block
    for (const opcode of ['data_addtolist', 'data_insertatlist']) {
      const original = rt._primitives[opcode]
      rt._primitives[opcode] = (args: any, util: any) => {
        const list = util.target.lookupVariableById(args.LIST.id)
        if (!list || list.type !== 'list') throw Error('Unresolved Scratch list ' + args.LIST.name)
        const limit = list.name === 'sk_encoded_bytes' ? 199_999 : list.name === 'level page buffer' ? 2048
          : list.name.startsWith('sk_cmd_') || list.name === 'simulation registers' ? 150_000 : 200_000
        if (list.value.length >= limit) capacity.overflow = list.name
        const result = original(args, util)
        capacity.mutations++
        if (list.value.length > (listPeaks[list.name] ?? 0)) listPeaks[list.name] = list.value.length
        if (list.value.length > capacity.listItems) {
          capacity.listName = list.name
          capacity.listItems = list.value.length
        }
        return result
      }
    }
    const measure = () => {
      g.index()
      if (!registers || g.v('simulation registers').length !== registers) throw Error('Register file resized during play')
      const clones = rt.targets.filter((t: any) => !t.isOriginal && t.getName() === 'Campaign Simulation')
      capacity.simulationClones = Math.max(capacity.simulationClones, clones.length)
      if (capacity.overflow || capacity.clones > 300 || capacity.simulationClones > 1 || capacity.listItems > 200_000)
        throw Error('Stock limit exceeded: ' + JSON.stringify(capacity))
      return {...capacity}
    }
    // match stock StringUtil.stringify without coercing strings or booleans
    const savedValue = (value: unknown) => typeof value === 'number' && !Number.isFinite(value) ? 0 : value
    // compare originals directly with the first serialization, including the stage's live register file
    const checkState = (json: string) => {
      const targets = JSON.parse(json).targets
      const originals = rt.targets.filter((target: any) => target.isOriginal)
      const layers = originals.map((target: any) => target.getLayerOrder())
      const sorted = [...layers].sort((a, b) => a - b)
      if (targets.length !== originals.length) throw Error('Lost persistent target')
      for (const [i, target] of originals.entries()) {
        const saved = targets[i]
        if (target.getName() !== saved.name || target.isStage !== saved.isStage
            || Object.keys(target.variables).length !== Object.keys(saved.variables).length
              + Object.keys(saved.lists).length + Object.keys(saved.broadcasts).length)
          throw Error('Changed target or declarations for ' + saved.name)
        // stock ranks only originals, clamps the costume index and writes non-finite numbers as zero
        const properties = target.isStage
          ? ['tempo', 'videoTransparency', 'videoState', 'textToSpeechLanguage']
          : ['visible', 'x', 'y', 'size', 'direction', 'draggable', 'rotationStyle']
        if (saved.layerOrder !== sorted.indexOf(layers[i])
            || saved.currentCostume !== Math.min(Math.max(target.currentCostume, 0), target.getCostumes().length - 1))
          throw Error('Changed layer or costume for ' + saved.name)
        for (const key of ['volume', ...properties]) {
          if (saved[key] !== savedValue(target[key]))
            throw Error('Changed saved property ' + saved.name + '/' + key)
        }
        for (const [id, variable] of Object.entries<any>(target.variables)) {
          const row = variable.type === 'list' ? saved.lists[id] : saved.variables[id]
          const value = variable.value
          if (variable.type === 'broadcast_msg' ? saved.broadcasts[id] !== value
            : row?.[0] !== variable.name || (Array.isArray(value)
              ? !Array.isArray(row[1]) || row[1].length !== value.length
                || value.some((item: unknown, index: number) => savedValue(item) !== row[1][index])
              : savedValue(value) !== row[1]))
            throw Error('Changed saved value for ' + saved.name + '/' + variable.name)
        }
      }
    }
    const peak = {bytes: 0, label: '', json: '', blob: null as Blob | null, pending: null as Promise<Blob> | null}
    const retainPeak = (label: string) => {
      const json = g.vm.toJSON()
      const bytes = new TextEncoder().encode(json).length
      if (bytes > peak.bytes) {
        checkState(json)
        // keep only the peak json in memory so superseded loader steps never queue extra archive zips
        if (exportPeak) {
          peak.blob = null
          peak.pending = null
          peak.json = json
        }
        peak.bytes = bytes
        peak.label = label
      }
      return bytes
    }
    const waitMap = async (zone: number, act: number) => {
      const key = g.v('pack zones')[zone - 1] + '/' + act
      const map = g.v('pack acts').indexOf(key) + 1
      if (!map) throw Error('Missing map ' + key)
      const ready = () => g.v('mode') === 'play' && g.n('s3k_zone_index') === zone && g.n('s3k_act') === act
        && g.n('sk_resident_map') === map && g.n('sk_resident_act') === act
        && g.n('stage_ticks') >= 2 && g.n('pending_load') === 0
      await g.until(ready, 12_000)
      measure()
      return snap()
    }

    const bootToTitle = async (restart = false) => {
      if (restart) {
        g.hold([])
        g.vm.stopAll()
        g.resetSeed(7001)
      }
      g.vm.greenFlag()
      g.step()
      await g.until(() => g.v('mode') === 'title' && g.n('title_ticks') >= 1, 12_000)
      measure()
      if (g.n('sk_resident_map') !== 1 || g.n('s3k_zone_index') !== 1) throw Error('Green flag did not reset to MHZ')
      return snap()
    }

    const selectTitleRow = async (row: number) => {
      await g.until(() => g.v('mode') === 'title', 300)
      for (let i = 0; i < 8 && g.n('title_row') !== row; i++) g.tap('ArrowDown')
      if (g.n('title_row') !== row) {
        throw new Error(`Title menu could not reach row ${row} (at ${g.n('title_row')})`)
      }
    }

    const selectCharacter = async (modeIndex: number) => {
      await selectTitleRow(6)
      for (let i = 0; i < 6 && g.n('s3k_character') !== modeIndex; i++) g.tap('ArrowRight')
      if (g.n('s3k_character') !== modeIndex) {
        throw new Error(`Title menu could not select character mode ${modeIndex} (at ${g.n('s3k_character')})`)
      }
      return g.n('s3k_character')
    }

    const startNewGame = async () => {
      await selectTitleRow(1)
      g.tap('z')
      return waitMap(1, 1)
    }

    const startAct = async (act: number, zone = 1, internal = act) => {
      await selectTitleRow(3)
      g.tap('z')
      await g.until(() => g.v('mode') === 'acts', 600)
      for (let i = 0; i < 8 && g.n('s3k_zone_pick') !== zone; i++) g.tap('ArrowDown')
      if (g.n('s3k_zone_pick') !== zone) throw Error('Selector skipped held zone ' + zone)
      if (g.n('act_row') !== act) g.tap('ArrowRight')
      if (g.n('act_row') !== act) throw new Error(`Act select could not pick act ${act}`)
      g.tap('z')
      return waitMap(zone, internal)
    }

    const enterCodeGlyphs = async (glyphs: number[]) => {
      if (g.v('mode') !== 'code') {
        await selectTitleRow(2)
        g.tap('z')
        await g.until(() => g.v('mode') === 'code_character', 600)
        g.tap('z')
        await g.until(() => g.v('mode') === 'code' && g.n('s3k_code_slot') === 1, 600)
      }
      for (let slot = 1; slot <= glyphs.length; slot++) {
        let guard = 0
        while (g.n('s3k_code_slot') !== slot && guard++ < 10) g.tap('ArrowRight')
        if (g.n('s3k_code_slot') !== slot) throw new Error(`Code screen stuck at slot ${g.n('s3k_code_slot')}`)
        const target = glyphs[slot - 1]
        const cur = Number((g.v('s3k_code_entry') as unknown[])[slot - 1])
        const upSteps = (target - cur + 32) % 32
        const downSteps = (cur - target + 32) % 32
        const key = upSteps <= downSteps ? 'ArrowUp' : 'ArrowDown'
        const steps = Math.min(upSteps, downSteps)
        for (let k = 0; k < steps; k++) g.tap(key)
        const after = Number((g.v('s3k_code_entry') as unknown[])[slot - 1])
        if (after !== target) throw new Error(`Code slot ${slot} expected ${target}, got ${after}`)
      }
      g.tap('z')
      g.step()
      g.step()
      g.index()
      return snap()
    }

    const waitFreePlay = async (maxSteps = 2000) => {
      g.hold([])
      await g.until(
        () => g.v('mode') === 'play'
          && g.n('mhz_intro_carry') === 0
          && g.n('obj_boss_controlled') === 0
          && g.n('obj_controlled') === 0
          && g.n('s3k_ctrl_locked') === 0
          && g.n('s3k_player_hold') === 0
          && g.n('grounded') === 1,
        maxSteps,
      )
      return snap()
    }

    const findActObjects = (kindName: string) => {
      const start = Math.max(1, g.n('obj_row_start') || 1)
      const count = g.n('obj_row_count') || 0
      const kinds = (g.v('obj_kind') as unknown[]) ?? []
      const kindIds = (g.v('obj_kind_id') as unknown[]) ?? []
      const kindNames = (g.v('obj_kind_names') as unknown[]) ?? []
      const xs = (g.v('obj_x') as unknown[]) ?? []
      const ys = (g.v('obj_y') as unknown[]) ?? []
      const actives = (g.v('obj_active') as unknown[]) ?? []
      const subtypes = (g.v('obj_subtype') as unknown[]) ?? []
      const rows: Array<{row: number, x: number, y: number, active: number, subtype: number}> = []
      const end = count > 0 ? start + count - 1 : kinds.length
      for (let row = start; row <= end; row++) {
        const resolved = String(kinds[row - 1] ?? kindNames[Number(kindIds[row - 1]) - 1] ?? '')
        if (resolved !== kindName) continue
        const subtype = subtypes[row - 1]
        rows.push({
          row,
          x: Number(xs[row - 1]),
          y: Number(ys[row - 1]),
          active: Number(actives[row - 1]),
          subtype: typeof subtype === 'number' || (typeof subtype === 'string' && subtype.trim()) ? Number(subtype) : NaN,
        })
      }
      return rows
    }

    const recordSample = (samples: SaveSample[], label: string, limit: number, boundary = false) => {
      if (!boundary) measure()
      if (capacity.overflow || g.v('simulation registers').length !== registers)
        throw Error('Stock capacity changed during ' + label)
      const bytes = retainPeak(label)
      if (!(bytes > 0 && bytes <= limit)) throw Error('Invalid stock save size at ' + label + ': ' + bytes)
      samples.push({
        label,
        phase: String(g.v('mode')),
        zoneIndex: g.n('s3k_zone_index'),
        character: g.n('s3k_character'),
        act: g.n('s3k_act'),
        tick: g.n('stage_ticks'),
        transitionState: g.n('s3k_transition_state'),
        bytes,
        headroom: limit - bytes,
        withinLimit: bytes <= limit,
      })
    }

    ;(window as any).__sk = {
      snap, measure, waitMap, peak, checkState, bootToTitle, selectTitleRow, selectCharacter, startNewGame, startAct,
      enterCodeGlyphs, waitFreePlay, findActObjects, recordSample,
    }
  }, {fields: [...SK_STATE_FIELDS, 's3k_next_life', 's3k_life_flags', 's3k_saved_timer'], exportPeak})
  const {maps, mapItems, commands} = structure.inventory
  await page.evaluate(watchTransfers, {
    maps, mapItems, records: structure.records, programSize: commands.programInstructions, limit: COMPACT_SAVE_LIMIT,
  })
}

// page buffers fill and drain inside a single step. sample only transfer boundaries, even across green flags
function watchTransfers(cfg: {
  maps: string[], mapItems: Record<string, number>, records: TransferRecord[], programSize: number, limit: number,
}) {
  const g = (window as any).__msis3, sk = (window as any).__sk
  const first: number[] = [...g.v('pack first records')]
  const counts: number[] = [...g.v('pack record counts')]
  const samples: SaveSample[] = []
  const progress = () => ({lives: g.n('lives'), score: g.n('score'), emeralds: g.n('s3k_emeralds')})
  const loads: {key: string, records: number[], batches: number, items: number, progress: ReturnType<typeof progress>}[] = []
  const covered = new Set<number>()
  const checks: Promise<number>[] = []
  // open_archive reads the directories and shared code before the shared geometry
  const archive = ['table archive', 'command archive', 'shared commands', 'shared geometry']
    .flatMap(kind => cfg.records.filter(row => row.kind === kind))
  const mapLengths = new Map<string, number>()
  let loading = 0, record = 0, received = 0, archiveIndex = 0, boots = 0
  let emptyRecordStarted = false
  let outgoingMode: string | null = null
  const boundary = (phase: string) => {
    const key = loading ? cfg.maps[loading - 1] : 'archive'
    sk.recordSample(samples, 'loading-' + key + '-' + loads.length + '-' + phase, cfg.limit, true)
  }
  const startRecord = (id: number) => {
    if (outgoingMode !== null) throw Error('Started transfer before sampling outgoing map')
    const row = cfg.records[id - 1]
    if (!row || row.id !== id) throw Error('Unknown optical record ' + id)
    if (row.kind === 'geometry') {
      if (!loading || id !== first[loading - 1] + loads.at(-1)!.records.length)
        throw Error('Unexpected geometry record ' + id)
    } else if (row.kind !== 'act commands' && archive[archiveIndex++]?.id !== id) {
      throw Error('Unexpected archive record ' + id)
    }
    for (const [name, offset] of row.fields) {
      const list = g.v(name)
      if (!Array.isArray(list) || list.length !== (name === 'sk_cmd_program' ? cfg.programSize : offset))
        throw Error('Incorrect destination before record ' + id + ': ' + name)
    }
    record = id
    emptyRecordStarted = false
  }
  const finishRecord = () => {
    if (!record) return
    const row = cfg.records[record - 1]
    if (received !== row.size || (received && g.n('sk_rec_ok') !== 1))
      throw Error('Incomplete optical record ' + record)
    const slices = row.fields.map(([name, offset, count]) => {
      const list = g.v(name)
      const end = offset + count
      if (!Array.isArray(list) || list.length !== (name === 'sk_cmd_program' ? cfg.programSize : end))
        throw Error('Incomplete decoded record ' + record + ': ' + name)
      if (row.kind === 'geometry') mapLengths.set(name, end)
      return list.slice(offset, end)
    })
    // snapshot before subsequent game logic can mutate the destination. credit only verified hashes
    const data = new TextEncoder().encode(JSON.stringify(slices))
    checks.push(g.digestBytes(data).then((digest: string) => digest === row.digest ? row.id : -row.id))
    if (row.kind === 'geometry') {
      const load = loads.at(-1)!
      load.records.push(record)
      load.items += slices.reduce((total, slice) => total + slice.length, 0)
    }
    if (row.kind.endsWith('geometry')) boundary('decoded-' + record)
    record = received = 0
  }
  const resident = (value: number) => {
    if (value === 0) {
      if (loading || archiveIndex !== archive.length) throw Error('Overlapping load or incomplete archive')
      loading = g.n('sk_next_map')
      const key = cfg.maps[loading - 1]
      if (!key) throw Error('Unknown loading map')
      mapLengths.clear()
      loads.push({key, records: [], batches: 0, items: 0, progress: progress()})
      outgoingMode = g.v('mode')
      if (typeof outgoingMode !== 'string' || outgoingMode === 'loading') throw Error('Invalid outgoing mode')
      boundary('begin')
    } else {
      const load = loads.at(-1)
      if (!load || value !== loading || !load.batches || load.records.length !== counts[value - 1]
          || load.items !== cfg.mapItems[load.key])
        throw Error('Incomplete transfer for map ' + value)
      for (const [name, length] of mapLengths) {
        if (g.v(name).length !== length) throw Error('Lost map field ' + name)
      }
      boundary('complete')
      loading = 0
    }
  }
  const primitives = g.rt._primitives
  const setVariable = primitives.data_setvariableto
  primitives.data_setvariableto = (args: any, util: any) => {
    const name = args.VARIABLE.name
    if (name === 'sk_rec_id' || name === 'sk_resident_map') {
      finishRecord()
      if (name === 'sk_rec_id') startRecord(Number(args.VALUE))
      else resident(Number(args.VALUE))
    }
    return setVariable(args, util)
  }
  const clearList = primitives.data_deletealloflist
  primitives.data_deletealloflist = (args: any, util: any) => {
    const name = args.LIST.name
    // load_act has changed the resident ids and mode, but the outgoing lists are still intact
    if (outgoingMode !== null) {
      if (g.v('mode') !== 'loading' || g.v('sk_previous_mode') !== outgoingMode
          || g.n('sk_resident_map') !== 0 || g.n('sk_resident_act') !== 0)
        throw Error('Premature map clear for ' + cfg.maps[loading - 1])
      boundary('before-clear')
      outgoingMode = null
    }
    if (name === 'sk_pack_alpha') {
      if (record || loading || (boots && archiveIndex !== archive.length)) throw Error('Interrupted optical transfer')
      g.index()
      archiveIndex = 0
      boundary('restart-' + ++boots)
    } else if (name === 'level page buffer' && g.v(name).length) {
      // a reopened partial save still holds the last batch until open_archive clears it
      if (!record) boundary('retained-buffer')
      else {
        const row = cfg.records[record - 1]
        const count = g.v(name).length
        const offset = g.n('packed byte start') - row.start
        if (offset === 0) received = 0
        if (offset !== received || count !== g.n('packed byte count') || count !== Math.min(2048, row.size - received))
          throw Error('Unexpected optical batch in record ' + record + ' at ' + offset)
        boundary('record-' + record + '-offset-' + offset)
        if (row.kind === 'geometry') loads.at(-1)!.batches++
        received += count
      }
    } else if (name === 'sk_encoded_bytes' && record && cfg.records[record - 1].kind.endsWith('geometry')) {
      // a constant-only record clears the buffer once at fetch and again after unpacking
      if (!cfg.records[record - 1].size && !emptyRecordStarted) emptyRecordStarted = true
      else if (emptyRecordStarted || (received && g.n('sk_rec_ok') === 1)) finishRecord()
    } else if (name === 'sk_decoded_rows' && record && g.v(name).length) {
      finishRecord()
    }
    return clearList(args, util)
  }
  const finishTransfers = async (all = false) => {
    finishRecord()
    for (const id of await Promise.all(checks)) {
      if (id < 0) throw Error('Changed decoded content in record ' + -id)
      covered.add(id)
    }
    if (!boots || !loads.length || loading || archiveIndex !== archive.length || (all && covered.size !== cfg.records.length))
      throw Error('Incomplete optical directory coverage')
    return covered.size
  }
  const transferPeak = () => samples.reduce((best, cur) => cur.bytes > best.bytes ? cur : best)
  Object.assign(sk, {samples, loads, finishTransfers, transferPeak})
}

// collect browser events through disconnect, including errors raised while another failure is unwinding
export async function closeSkSession(session: BrowserSession, ctx?: CaseRunContext) {
  try {
    await session.close()
  } catch (error) {
    session.errors.push(error instanceof Error ? error.message : String(error))
  }
  ctx?.throwIfAborted()
}

type SkReopenResult = Awaited<ReturnType<typeof verifySkReopen>>
type SkReopenBaseline = {scripts: ReturnType<typeof scriptInventory>, media: ReturnType<typeof mediaIdentity>}

function finiteNumber(value: unknown): number {
  if (typeof value === 'number') return Number.isFinite(value) ? value : NaN
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : NaN
  }
  return NaN
}

function intField(value: unknown): number {
  const num = finiteNumber(value)
  return Number.isSafeInteger(num) ? num : NaN
}

async function loadReopenBaseline(archivePath: string): Promise<SkReopenBaseline> {
  const source = await savedProject(archivePath)
  return {scripts: scriptInventory(source, true, 'peak'), media: mediaIdentity(source)}
}

function peakReopened(peak: SaveSample & {reopened: SkReopenResult}) {
  const retained = peak.reopened.restart?.retained
  return peak.reopened.passed && retained?.mode === peak.phase
    && intField(retained.s3k_zone_index) === peak.zoneIndex && intField(retained.s3k_character) === peak.character
    && intField(retained.s3k_act) === peak.act && intField(retained.stage_ticks) === peak.tick
    && intField(retained.s3k_transition_state) === peak.transitionState
}

// serialize only the single winning peak snapshot to disk and release browser buffers before reopening
async function exportPeakSave(
  session: BrowserSession, opts: CliOptions, caseId: string, samples: SaveSample[], ctx?: CaseRunContext,
): Promise<{sample: SaveSample, saved: ExportedSb3Info}> {
  const sample = samples.reduce((best, cur) => cur.bytes > best.bytes ? cur : best)
  try {
    await session.page.evaluate(async () => {
      const g = (window as any).__msis3
      const peak = (window as any).__sk.peak
      if (!peak.json) throw Error('Missing peak stock VM snapshot')
      const hadOwn = Object.hasOwn(g.vm, 'toJSON')
      const originalToJSON = g.vm.toJSON
      g.vm.toJSON = () => peak.json
      try {
        peak.blob = await g.vm.saveProjectSb3()
      } finally {
        if (hadOwn) g.vm.toJSON = originalToJSON
        else delete g.vm.toJSON
      }
    })
    const saved = await exportVmSb3(session, join(opts.out, caseId, 'peak.sb3'), 'window.__sk.peak', ctx)
    if (!saved.jsonExactMatch || saved.vmJsonBytes !== sample.bytes) {
      throw Error('Peak export differs from the largest stock save sample')
    }
    return {sample, saved}
  } finally {
    await session.page.evaluate(() => {
      const peak = (window as any).__sk?.peak
      if (!peak) return
      peak.blob = null
      peak.pending = null
      peak.json = ''
    }).catch(() => {})
  }
}

// sk-stock-characters: title character select, all four modes, lock-on opening, movement, abilities & tails sidekick
export async function runSkStockCharacters(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const archivePath = resolve(opts.compact!)
  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const structure = await inspectSkArchiveStructure(archivePath, opts, staticInfo)
  const {slots, manifestUsed} = structure.inventory
  ctx?.throwIfAborted()

  const session = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  let boot: Awaited<ReturnType<typeof bootVmInPage>>
  let run: any
  let peakExport: {sample: SaveSample, saved: ExportedSb3Info}
  try {
    boot = await bootVmInPage(session, {
      slots, simSprite: structure.simulationSprite ?? SK_SIMULATION_SPRITE,
    })
    await installSkPageHelpers(session.page, structure)

    run = await session.page.evaluate(async (limit: number) => {
      const g = (window as any).__msis3
      const sk = (window as any).__sk
      const samples: SaveSample[] = sk.samples
      await sk.recordSample(samples, 'fresh', limit)

      const titleState = await sk.bootToTitle(false)
      const titleFrame = await g.frameDigest()

      // exercise title screen character selection cycling forward (0->1->2->3->0) and backward (0->3)
      await sk.selectTitleRow(6)
      const cycleForward: number[] = [g.n('s3k_character')]
      for (let i = 0; i < 4; i++) {
        g.tap('ArrowRight')
        cycleForward.push(g.n('s3k_character'))
      }
      g.tap('ArrowLeft')
      const wrapBack = g.n('s3k_character')
      g.tap('ArrowRight')

      // mode 0: sonic & tails -> combined lock-on opening, sidekick follow, movement & tails assist
      await sk.selectCharacter(0)
      const m0Entry = await sk.startNewGame()
      const m0Free = await sk.waitFreePlay(2000)
      await g.until(() => g.n('s3k_sidekick') === 1 && g.n('mhz_intro_mode') === 0, 1200)
      const m0Before = sk.snap()
      const m0FrameBefore = await g.frameDigest()
      g.press('ArrowRight', true)
      await g.until(() => g.n('stage_ticks') >= Number(m0Before.stage_ticks) + 32
        && g.n('s3k_p2_player_x') > Number(m0Before.s3k_p2_player_x) + 20, 400)
      g.press('ArrowRight', false)
      const m0After = sk.snap()
      const m0FrameAfter = await g.frameDigest()

      // test tails assist (up+z airborne while cpu tails is in reach)
      let m0AssistPeak = 0
      g.hold([])
      for (let i = 0; i < 90 && (g.n('s3k_p2_grounded') !== 1 || g.n('s3k_cpu_routine') !== 6); i++) g.step()
      const p2Close = Math.abs(g.n('s3k_p2_player_x') - g.n('player_x')) < 180
        && Math.abs(g.n('s3k_p2_player_y') - g.n('player_y')) < 120
      if (!p2Close) {
        g.set({
          s3k_p2_player_x: g.n('player_x') - 24, s3k_p2_player_y: g.n('player_y'),
          s3k_p2_grounded: 1, s3k_cpu_routine: 6,
        })
      }
      g.press('z', true)
      for (let i = 0; i < 4; i++) g.step()
      g.press('z', false)
      g.step()
      g.press('ArrowUp', true)
      g.press('z', true)
      for (let i = 0; i < 20; i++) {
        g.step()
        m0AssistPeak = Math.max(m0AssistPeak, g.n('s3k_assist'))
      }
      g.hold([])
      await sk.recordSample(samples, 'mode0-sonic-tails', limit)

      // mode 1: sonic alone -> temporary tails carry & departure, movement & boost ability
      await sk.bootToTitle(true)
      await sk.selectCharacter(1)
      const m1Entry = await sk.startNewGame()
      const m1Free = await sk.waitFreePlay(2000)
      await g.until(() => g.n('s3k_sidekick') === 0 && g.n('mhz_intro_mode') === 0, 1200)
      const m1Before = sk.snap()
      const m1FrameBefore = await g.frameDigest()
      let m1BoostSeen = false
      const m1BoostBefore = g.n('boost')
      g.press('ArrowRight', true)
      g.press('x', true)
      for (let i = 0; i < 45; i++) {
        g.step()
        if (g.n('boost_active') > 0 || g.n('boost') < m1BoostBefore) m1BoostSeen = true
      }
      g.hold([])
      const m1After = sk.snap()
      const m1FrameAfter = await g.frameDigest()
      await sk.recordSample(samples, 'mode1-sonic', limit)

      // mode 2: tails alone -> flight intro, movement & double-jump flight ability
      await sk.bootToTitle(true)
      await sk.selectCharacter(2)
      const m2Entry = await sk.startNewGame()
      const m2Free = await sk.waitFreePlay(2000)
      const m2Before = sk.snap()
      const m2FrameBefore = await g.frameDigest()
      g.press('ArrowRight', true)
      await g.until(() => g.n('stage_ticks') >= Number(m2Before.stage_ticks) + 80, 300)
      g.press('ArrowRight', false)
      const m2AfterMove = sk.snap()
      const m2FrameAfter = await g.frameDigest()
      // jump then tap z once vy drops to jump cutoff to engage tails flight
      g.press('z', true)
      g.step()
      g.press('z', false)
      for (let i = 0; i < 20 && g.n('vy') > 4; i++) g.step()
      g.press('z', true)
      g.step()
      g.press('z', false)
      let m2FlightSeen = false
      let m2FlightTimer = 0
      for (let i = 0; i < 16; i++) {
        g.step()
        if (g.n('s3k_char_state') === 1) {
          m2FlightSeen = true
          m2FlightTimer = Math.max(m2FlightTimer, g.n('s3k_char_timer'))
        }
      }
      g.hold([])
      await sk.recordSample(samples, 'mode2-tails', limit)

      // mode 3: knuckles -> lower knuckles route start, movement & glide ability
      await sk.bootToTitle(true)
      await sk.selectCharacter(3)
      const m3Entry = await sk.startNewGame()
      const m3Free = await sk.waitFreePlay(2000)
      const m3Before = sk.snap()
      const m3FrameBefore = await g.frameDigest()
      g.press('ArrowRight', true)
      await g.until(() => g.n('stage_ticks') >= Number(m3Before.stage_ticks) + 60, 300)
      g.press('ArrowRight', false)
      const m3AfterMove = sk.snap()
      const m3FrameAfter = await g.frameDigest()
      // jump then hold z once vy <= 4 to engage knuckles glide, then release to fall/slide
      g.press('z', true)
      g.step()
      g.press('z', false)
      for (let i = 0; i < 20 && g.n('vy') > 4; i++) g.step()
      g.press('z', true)
      let m3GlideSeen = false
      let m3GlideAttack = 0
      let m3GlideSpeed = 0
      for (let i = 0; i < 20; i++) {
        g.step()
        if (g.n('s3k_char_state') === 1) {
          m3GlideSeen = true
          m3GlideAttack = Math.max(m3GlideAttack, g.n('s3k_char_attack'))
          m3GlideSpeed = Math.max(m3GlideSpeed, g.n('knux_speed'))
        }
      }
      g.press('z', false)
      let m3PostGlideState = 0
      for (let i = 0; i < 12; i++) {
        g.step()
        if (g.n('s3k_char_state') === 2 || g.n('s3k_char_state') === 3) {
          m3PostGlideState = g.n('s3k_char_state')
        }
      }
      g.hold([])
      await sk.recordSample(samples, 'mode3-knuckles', limit)

      // green flag restart in the same vm resets cleanly
      const restartTitle = await sk.bootToTitle(true)
      await sk.selectCharacter(1)
      const restartEntry = await sk.startNewGame()
      const restartFree = await sk.waitFreePlay(2000)
      await sk.recordSample(samples, 'post-restart', limit)

      return {
        titleState, titleFrame, cycleForward, wrapBack,
        mode0: {
          entry: m0Entry, free: m0Free, before: m0Before, after: m0After,
          frameBefore: m0FrameBefore, frameAfter: m0FrameAfter, assistPeak: m0AssistPeak,
        },
        mode1: {
          entry: m1Entry, free: m1Free, before: m1Before, after: m1After,
          frameBefore: m1FrameBefore, frameAfter: m1FrameAfter, boostSeen: m1BoostSeen,
        },
        mode2: {
          entry: m2Entry, free: m2Free, before: m2Before, afterMove: m2AfterMove,
          frameBefore: m2FrameBefore, frameAfter: m2FrameAfter, flightSeen: m2FlightSeen, flightTimer: m2FlightTimer,
        },
        mode3: {
          entry: m3Entry, free: m3Free, before: m3Before, afterMove: m3AfterMove,
          frameBefore: m3FrameBefore, frameAfter: m3FrameAfter,
          glideSeen: m3GlideSeen, glideAttack: m3GlideAttack, glideSpeed: m3GlideSpeed, postGlideState: m3PostGlideState,
        },
        restart: {title: restartTitle, entry: restartEntry, free: restartFree},
        maxList: g.maxListLength(), capacity: sk.measure(),
        samples, loads: sk.loads, records: await sk.finishTransfers(),
        contextLost: g.renderer.gl.isContextLost(),
      }
    }, COMPACT_SAVE_LIMIT)

    peakExport = await exportPeakSave(session, opts, 'sk-stock-characters', run.samples, ctx)
  } finally {
    await closeSkSession(session, ctx)
  }

  ctx?.throwIfAborted()
  const peakSave = {
    ...peakExport.sample,
    saved: peakExport.saved,
    reopened: await verifySkReopen(opts, structure, peakExport.saved, ctx, 'peak'),
  }
  const checks: Record<string, boolean> = {
      peakReopened: peakReopened(peakSave),
      staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit
        && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
      archiveStructureValid: structure.passed,
      noBrokenAssets: boot.brokenAssets.length === 0,
      noWebGlFault: !boot.contextLost && !boot.glError && !run.contextLost,
      titleRendered: run.titleFrame.nonEmpty,
      characterSelectAllFourModes: isDeepStrictEqual(run.cycleForward, [0, 1, 2, 3, 0]) && run.wrapBack === 3,
      mode0LockOnAndSidekick: Number(run.mode0.entry.lives) === 3
        && Number(run.mode0.entry.s3k_emeralds) === 0
        && Number(run.mode0.entry.mhz_intro_mode) === 1
        && Number(run.mode0.before.s3k_sidekick) === 1
        && Number(run.mode0.after.player_x) > Number(run.mode0.before.player_x) + 80
        && Number(run.mode0.after.s3k_p2_player_x) > Number(run.mode0.before.s3k_p2_player_x) + 20
        && run.mode0.frameBefore.sha256 !== run.mode0.frameAfter.sha256
        && run.mode0.assistPeak > 0,
      mode1SonicAloneAndBoost: Number(run.mode1.entry.s3k_char) === 0
        && Number(run.mode1.entry.mhz_intro_mode) === 2
        && Number(run.mode1.before.s3k_sidekick) === 0
        && Number(run.mode1.after.player_x) > Number(run.mode1.before.player_x) + 80
        && run.mode1.frameBefore.sha256 !== run.mode1.frameAfter.sha256
        && run.mode1.boostSeen,
      mode2TailsAndFlight: Number(run.mode2.entry.s3k_char) === 1
        && Number(run.mode2.afterMove.player_x) > Number(run.mode2.before.player_x) + 60
        && run.mode2.frameBefore.sha256 !== run.mode2.frameAfter.sha256
        && run.mode2.flightSeen
        && run.mode2.flightTimer > 0,
      mode3KnucklesRouteAndGlide: Number(run.mode3.entry.s3k_char) === 2
        && Number(run.mode3.entry.player_y) < Number(run.mode1.entry.player_y) - 200
        && Number(run.mode3.afterMove.player_x) > Number(run.mode3.before.player_x) + 40
        && run.mode3.frameBefore.sha256 !== run.mode3.frameAfter.sha256
        && run.mode3.glideSeen
        && run.mode3.glideAttack === 1
        && run.mode3.glideSpeed >= 4,
      greenFlagRestartClean: run.restart.title.mode === 'title'
        && Number(run.restart.entry.stage_ticks) <= 10
        && Number(run.restart.free.grounded) === 1,
      allSavesUnderLimit: boot.freshBytes <= COMPACT_SAVE_LIMIT
        && run.samples.every((s: SaveSample) => s.withinLimit)
        && run.maxList.length <= SCRATCH_LIST_LIMIT
        && run.capacity.clones <= Math.max(...structure.inventory.cloneBounds) && run.capacity.simulationClones === 1,
      cleanBrowser: !session.errors.length && !session.unexpected.length && !peakSave.reopened.errors.length,
    }
  const passed = Object.values(checks).every(Boolean)
  return {
    caseId: 'sk-stock-characters',
    target: 'sk',
    engine: 'stock',
    status: passed ? 'passed' : 'failed',
    passed,
    incomplete: false,
    durationMs: Date.now() - started,
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    archive: archivePath,
    archiveSha256: staticInfo.sha256,
    errors: [...session.errors, ...session.unexpected.map(u => 'unexpected request: ' + u), ...peakSave.reopened.errors],
    checks,
    evidence: {manifestUsed, staticInfo, structure, boot, peakSave, run},
  }
}

// sk-stock-gameplay: passwords, cap, vine, giant rings/emerald, both acts, terrain/checkpoint events, end states & limits
export async function runSkStockGameplay(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const archivePath = resolve(opts.compact!)
  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const structure = await inspectSkArchiveStructure(archivePath, opts, staticInfo)
  const {slots, manifestUsed} = structure.inventory
  ctx?.throwIfAborted()

  const lbCode = encodeV2Password({
    issuer: ZONE_ISSUER_LAUNCH_BASE, lives: 7, emeralds: 0b0101011, score: 123_450,
  })
  const lbAllSevenCode = encodeV2Password({
    issuer: ZONE_ISSUER_LAUNCH_BASE, lives: 5, emeralds: 0x7f, score: 250_900,
  })
  const wrongIssuerCode = encodeV2Password({
    issuer: ZONE_ISSUER_LAUNCH_BASE - 1, lives: 5, emeralds: 0b0010111, score: 80_000,
  })
  const badChecksumGlyphs = [...lbCode.glyphs]
  badChecksumGlyphs[7] = (badChecksumGlyphs[7] % 32) + 1
  const expectedFbzCode = encodeV2Password({
    issuer: ZONE_ISSUER_MUSHROOM_HILL, lives: 5, emeralds: 0b0010111, score: 87_650,
  })

  const session = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  let boot: Awaited<ReturnType<typeof bootVmInPage>>
  let run: any
  let peakExport: {sample: SaveSample, saved: ExportedSb3Info}
  try {
    boot = await bootVmInPage(session, {
      slots, simSprite: structure.simulationSprite ?? SK_SIMULATION_SPRITE,
    })
    await installSkPageHelpers(session.page, structure)

    run = await session.page.evaluate(async (cfg: {
      limit: number
      lbCode: ReturnType<typeof encodeV2Password>
      lbAllSevenCode: ReturnType<typeof encodeV2Password>
      wrongIssuerCode: ReturnType<typeof encodeV2Password>
      badChecksumGlyphs: number[]
      expectedFbzCode: ReturnType<typeof encodeV2Password>
    }) => {
      const g = (window as any).__msis3
      const sk = (window as any).__sk
      const samples: SaveSample[] = sk.samples
      await sk.recordSample(samples, 'fresh', cfg.limit)

      // 1. password validation: mode separately selectable + reject wrong issuer/bad checksum + accept LB issuer 5
      await sk.bootToTitle(false)
      await sk.selectCharacter(3)
      const wrongIssuerState = await sk.enterCodeGlyphs(cfg.wrongIssuerCode.glyphs)
      const badChecksumState = await sk.enterCodeGlyphs(cfg.badChecksumGlyphs)
      await sk.enterCodeGlyphs(cfg.lbCode.glyphs)
      const lbAcceptedState = await sk.waitMap(1, 1)
      const lbFreeState = await sk.waitFreePlay(2000)
      await sk.recordSample(samples, 'password-lb-accepted', cfg.limit)

      // 2. fresh new start (3 lives, 0 emeralds, 0 score) in Sonic mode for act 1 object & giant ring checks
      await sk.bootToTitle(true)
      await sk.selectCharacter(1)
      const freshNewStart = await sk.startNewGame()
      await sk.waitFreePlay(2000)

      // 2a. mushroom cap bounce
      const capClockStart = g.n('mhz_cap_clock')
      const caps = sk.findActObjects('mhz-mushroom-cap').filter((c: any) => c.active === 1)
      const cap = caps.find((c: any) => c.x >= 200 && c.x <= 4000) ?? caps[0]
      let capBounce = {found: false, row: 0, clockMoved: false, stoodOnCap: false, capAnimated: false, peakVy: 0}
      if (cap) {
        g.hold([])
        g.set({
          player_x: cap.x, previous_x: cap.x, player_y: cap.y + 42, previous_y: cap.y + 42,
          camera_x: cap.x, camera_native_x: cap.x, camera_y: cap.y + 32, camera_native_y: cap.y + 32,
          vx: 0, vy: -3, ground_speed: 0, grounded: 0, rolling: 0, obj_standing: 0, obj_controlled: 0,
        })
        let stood = false
        let animated = false
        let peakVy = -99
        for (let i = 0; i < 60; i++) {
          g.step()
          const states = g.v('obj_state') as unknown[]
          if (g.n('obj_standing') === cap.row) stood = true
          if (Number(states[cap.row - 1]) === 1) animated = true
          peakVy = Math.max(peakVy, g.n('vy'))
          if (animated && peakVy >= 6) break
        }
        capBounce = {
          found: true,
          row: cap.row,
          clockMoved: g.n('mhz_cap_clock') !== capClockStart,
          stoodOnCap: stood,
          capAnimated: animated,
          peakVy,
        }
      }

      // teleport beyond the opening switch only after marking the cutscene complete
      g.set({obj_checkpoint_number: 1})
      // 2b. vine grab & jump-off release
      const bars = sk.findActObjects('mhz-horizontal-bar').filter((v: any) => v.active === 1)
      const swings = sk.findActObjects('mhz-swing-vine').filter((v: any) => v.active === 1)
      const vineTarget = bars[0] ? {kind: 'mhz-horizontal-bar', obj: bars[0], dy: -26}
        : swings[0] ? {kind: 'mhz-swing-vine', obj: swings[0], dy: -28} : null
      let vineResult = {found: false, kind: '', grabbed: false, grabbedRow: 0, released: false, releaseVy: 0}
      if (vineTarget) {
        const vx0 = vineTarget.obj.x
        const vy0 = vineTarget.obj.y + vineTarget.dy
        g.hold([])
        g.set({
          player_x: vx0, previous_x: vx0, player_y: vy0, previous_y: vy0,
          camera_x: vx0, camera_native_x: vx0, camera_y: vineTarget.obj.y, camera_native_y: vineTarget.obj.y,
          vx: 0, vy: 0, ground_speed: 0, grounded: 0, rolling: 0, obj_standing: 0, obj_controlled: 0, mhz_vine_row: 0,
        })
        let grabbed = false
        let grabbedRow = 0
        for (let i = 0; i < 20; i++) {
          g.step()
          if (g.n('mhz_vine_row') > 0 && g.n('obj_controlled') === 1) {
            grabbed = true
            grabbedRow = g.n('mhz_vine_row')
            break
          }
        }
        let released = false
        let releaseVy = 0
        if (grabbed) {
          g.tap('z')
          for (let i = 0; i < 6; i++) {
            g.step()
            if (g.n('mhz_vine_row') === 0 && g.n('obj_controlled') === 0) {
              released = true
              releaseVy = Math.max(releaseVy, g.n('vy'))
              break
            }
          }
        }
        vineResult = {found: true, kind: vineTarget.kind, grabbed, grabbedRow, released, releaseVy}
      }
      await sk.recordSample(samples, 'act1-cap-vine', cfg.limit)

      // each untouched placement gives the lowest missing emerald until all seven are held
      const giantRowIds = ((g.v('s3k_giant_rows') as unknown[]) ?? []).map(Number)
      const act1Rings = sk.findActObjects('special-ring').filter((r: any) => r.active === 1)
      const touchGiantRing = async (ring: {row: number, x: number, y: number, subtype: number}) => {
        g.hold([])
        // park near ring until it forms (timer > 40), then move directly into touch range
        g.set({
          player_x: ring.x - 48, previous_x: ring.x - 48, player_y: ring.y, previous_y: ring.y,
          camera_x: ring.x, camera_native_x: ring.x, camera_y: ring.y, camera_native_y: ring.y,
          vx: 0, vy: 0, ground_speed: 0, grounded: 0, obj_standing: 0, obj_controlled: 0,
        })
        for (let i = 0; i < 45; i++) {
          g.set({
            player_x: ring.x - 48, previous_x: ring.x - 48, player_y: ring.y, previous_y: ring.y,
            camera_x: ring.x, camera_native_x: ring.x, camera_y: ring.y, camera_native_y: ring.y,
            vx: 0, vy: 0, grounded: 0,
          })
          g.step()
          const timers = g.v('obj_timer') as unknown[]
          if (Number(timers[ring.row - 1]) > 42) break
        }
        const beforeRings = g.n('rings')
        const beforeEmeralds = g.n('s3k_emeralds')
        const beforeCount = g.n('s3k_emerald_count')
        g.set({player_x: ring.x, previous_x: ring.x, player_y: ring.y, previous_y: ring.y, vx: 0, vy: 0})
        g.step()
        g.step()
        const holdPeak = g.n('s3k_ring_hold')
        if (holdPeak > 0) {
          await sk.recordSample(samples, 'giant-ring-hold', cfg.limit)
          await g.until(() => g.n('s3k_ring_hold') === 0, 500)
        }
        return {
          beforeRings, afterRings: g.n('rings'),
          beforeEmeralds, afterEmeralds: g.n('s3k_emeralds'),
          beforeCount, afterCount: g.n('s3k_emerald_count'),
          zoneEmerald: g.n('s3k_zone_emerald'),
          holdPeak,
          gotCount: ((g.v('s3k_special_got') as unknown[]) ?? []).length,
        }
      }
      const ring1Result = act1Rings[0] ? await touchGiantRing(act1Rings[0]) : null
      const ring2Result = act1Rings[1] ? await touchGiantRing(act1Rings[1]) : null

      // 2d. checkpoint event in act 1
      const checkpoints = sk.findActObjects('checkpoint').filter((cp: any) => cp.active === 1)
      const beforeNum = g.n('obj_checkpoint_number')
      const cp = checkpoints.find((post: any) => post.subtype > beforeNum)
      let checkpointResult = null
      if (cp) {
        g.set({
          player_x: cp.x, previous_x: cp.x, player_y: cp.y, previous_y: cp.y,
          camera_x: cp.x, camera_native_x: cp.x, camera_y: cp.y, camera_native_y: cp.y,
          vx: 0, vy: 0, obj_standing: 0, obj_controlled: 0,
        })
        for (let i = 0; i < 6; i++) g.step()
        const saved = sk.snap()
        const respawns = g.n('s3k_respawns')
        g.set({s3k_timer_ticks: 35_998})
        await g.until(() => g.n('s3k_over') === 2 && g.n('s3k_over_ticks') > 24, 600)
        g.tap('z')
        await g.until(() => g.n('s3k_respawns') === respawns + 1 && g.n('s3k_dead') === 0, 600)
        checkpointResult = {beforeNum, cp, saved, recovered: sk.snap()}
      }

      // 2e. 7-emerald cap check: all 7 chaos emeralds via LB issuer 5 password -> giant ring gives +50 rings, no super emeralds
      await sk.bootToTitle(true)
      await sk.selectCharacter(1)
      await sk.enterCodeGlyphs(cfg.lbAllSevenCode.glyphs)
      const allSevenStart = await sk.waitMap(1, 1)
      await sk.waitFreePlay(2000)
      const act1RingsAllSeven = sk.findActObjects('special-ring').filter((r: any) => r.active === 1)
      const allSevenRingResult = act1RingsAllSeven[0] ? await touchGiantRing(act1RingsAllSeven[0]) : null

      // 3. act 2 via ACT SELECT: movement, season triggers, custom late-arena terrain event & FBZ issuer 6 password
      await sk.bootToTitle(true)
      await sk.selectCharacter(1)
      const act2Start = await sk.startAct(2)
      const act2FrameBefore = await g.frameDigest()
      g.press('ArrowRight', true)
      await g.until(() => g.n('stage_ticks') >= Number(act2Start.stage_ticks) + 80, 300)
      g.press('ArrowRight', false)
      const act2AfterMove = sk.snap()
      const act2FrameAfter = await g.frameDigest()
      const act2RingCount = sk.findActObjects('special-ring').length
      await sk.recordSample(samples, 'act2-play', cfg.limit)

      // 3a. act 2 season transitions (green 0 -> autumn 1 -> gold 2 across SEASON_TRIGGERS)
      const seasonInitial = g.n('mhz_season')
      g.set({player_x: 0x9E0, previous_x: 0x9E0, player_y: -0x7E0, previous_y: -0x7E0, vx: 0, vy: 0})
      g.step(); g.step()
      const seasonAutumn = g.n('mhz_season')
      g.set({player_x: 0x2950, previous_x: 0x2950, player_y: -0x2C0, previous_y: -0x2C0, vx: 0, vy: 0})
      g.step(); g.step()
      const seasonGold = g.n('mhz_season')

      // 3b. act 2 custom late-arena terrain event (state 0 -> 8 -> 16, mhz2_custom_active = 1)
      const customBefore = g.n('mhz2_custom_active')
      g.set({player_x: 0x3740, previous_x: 0x3740, player_y: -0x480, previous_y: -0x480, grounded: 0, vx: 0, vy: 0})
      g.step()
      const routineArmed = g.n('mhz2_bg_routine')
      g.set({player_x: 0x3740, previous_x: 0x3740, player_y: -0x400, previous_y: -0x400, grounded: 1, vx: 0, vy: 0})
      g.step()
      const customAfter = g.n('mhz2_custom_active')
      const routineCommitted = g.n('mhz2_bg_routine')
      await sk.recordSample(samples, 'act2-custom-arena', cfg.limit)

      // diagnostic only. the separate password path below uses controls throughout
      const loadStart = sk.loads.length
      g.set({
        lives: 5, s3k_emeralds: 0b0010111, s3k_emerald_count: 4, score: 87_650, s3k_next_life: 100_000,
        'mhz end phase': 20, 'mhz end wait': 1, s3k_transition_lock: 2, s3k_dead: 0,
      })
      const before = sk.snap()
      const handoff = await sk.waitMap(2, 1)
      if (sk.loads.length !== loadStart + 1 || sk.loads[loadStart].key !== 'flying-battery/1')
        throw Error('Missing seeded Mushroom Hill transfer')
      const seededHandoff = {seeded: true, before, after: handoff, frame: await g.frameDigest(), load: loadStart}
      await sk.recordSample(samples, 'seeded-mhz-to-fbz', cfg.limit)
      await sk.bootToTitle(true)
      await sk.selectCharacter(1)
      await sk.enterCodeGlyphs(cfg.expectedFbzCode.glyphs)
      const fbzFromCode = await sk.waitMap(2, 1)
      await sk.recordSample(samples, 'fbz-from-code', cfg.limit)
      await sk.bootToTitle(true)

      // 4. end states: GAME OVER -> title and TIME OVER -> checkpoint respawn
      await sk.selectCharacter(1)
      await sk.startAct(2)
      g.set({lives: 1})
      g.tap('Enter')
      await g.until(() => g.v('mode') === 'pause', 100)
      g.tap('ArrowDown')
      g.tap('z')
      await g.until(() => g.n('s3k_over') === 1 && g.n('s3k_over_ticks') > 20, 200)
      const gameOverState = sk.snap()
      g.tap('z')
      await g.until(() => g.v('mode') === 'title' && g.n('s3k_over') === 0, 200)
      const afterGameOver = sk.snap()

      await sk.startAct(2)
      g.set({lives: 3, s3k_timer_ticks: 35_998})
      await g.until(() => g.n('s3k_over') === 2 && g.n('s3k_over_ticks') > 20, 600)
      const timeOverState = sk.snap()
      g.tap('z')
      await g.until(() => g.v('mode') === 'play' && g.n('s3k_over') === 0 && g.n('s3k_dead') === 0, 300)
      const afterTimeOver = sk.snap()
      await sk.recordSample(samples, 'after-end-states', cfg.limit)

      return {
        wrongIssuerState, badChecksumState, lbAcceptedState, lbFreeState, freshNewStart,
        capBounce, vineResult,
        giantRowCount: giantRowIds.length, act1RingCount: act1Rings.length, act2RingCount,
        ring1Result, ring2Result, checkpointResult, allSevenStart, allSevenRingResult,
        act2Start, act2AfterMove, act2FrameBefore, act2FrameAfter,
        seasons: {initial: seasonInitial, autumn: seasonAutumn, gold: seasonGold},
        customArena: {before: customBefore, routineArmed, after: customAfter, routineCommitted},
        seededHandoff, fbzFromCode,
        gameOverState, afterGameOver, timeOverState, afterTimeOver,
        maxList: g.maxListLength(), capacity: sk.measure(),
        samples, loads: sk.loads, records: await sk.finishTransfers(),
        contextLost: g.renderer.gl.isContextLost(),
      }
    }, {limit: COMPACT_SAVE_LIMIT, lbCode, lbAllSevenCode, wrongIssuerCode, badChecksumGlyphs, expectedFbzCode})

    peakExport = await exportPeakSave(session, opts, 'sk-stock-gameplay', run.samples, ctx)
  } finally {
    await closeSkSession(session, ctx)
  }

  ctx?.throwIfAborted()
  const post = run.checkpointResult
  const handoff = run.seededHandoff
  const peakSave = {
    ...peakExport.sample,
    saved: peakExport.saved,
    reopened: await verifySkReopen(opts, structure, peakExport.saved, ctx, 'peak'),
  }
  const checks: Record<string, boolean> = {
      peakReopened: peakReopened(peakSave),
      staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit
        && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
      archiveStructureValid: structure.passed,
      noBrokenAssets: boot.brokenAssets.length === 0,
      noWebGlFault: !boot.contextLost && !boot.glError && !run.contextLost,
      rejectsWrongIssuerAndBadChecksum: run.wrongIssuerState.mode === 'code'
        && Number(run.wrongIssuerState.s3k_code_ok) === -1
        && Number(run.wrongIssuerState.s3k_code_shake) > 0
        && run.badChecksumState.mode === 'code'
        && Number(run.badChecksumState.s3k_code_ok) === 0
        && Number(run.badChecksumState.s3k_code_shake) > 0,
      acceptsLaunchBasePasswordWithSelectedMode: run.lbAcceptedState.mode === 'play'
        && Number(run.lbAcceptedState.s3k_code_ok) === 1
        && Number(run.lbAcceptedState.s3k_act) === 1
        && Number(run.lbAcceptedState.lives) === lbCode.lives
        && Number(run.lbAcceptedState.s3k_emeralds) === lbCode.emeralds
        && Number(run.lbAcceptedState.s3k_emerald_count) === lbCode.emeraldCount
        && Number(run.lbAcceptedState.score) === lbCode.flooredScore
        && Number(run.lbAcceptedState.s3k_character) === 3
        && Number(run.lbAcceptedState.s3k_char) === 2
        && Number(run.lbFreeState.grounded) === 1,
      newStartHasThreeLivesNoEmeralds: Number(run.freshNewStart.lives) === 3
        && Number(run.freshNewStart.s3k_emeralds) === 0
        && Number(run.freshNewStart.s3k_emerald_count) === 0
        && Number(run.freshNewStart.score) === 0,
      mushroomCapBounces: run.capBounce.found && run.capBounce.clockMoved
        && run.capBounce.capAnimated && run.capBounce.peakVy >= 6,
      vineGrabsAndReleases: run.vineResult.found && run.vineResult.grabbed
        && run.vineResult.released && run.vineResult.releaseVy > 0,
      distinctGiantRingsAwardDistinctEmeralds: run.giantRowCount === SK_EXPECTED_GIANT_RINGS
        && run.act1RingCount + run.act2RingCount === SK_EXPECTED_GIANT_RINGS
        && run.ring1Result !== null
        && run.ring1Result.afterCount === 1
        && run.ring1Result.afterEmeralds === 1
        && run.ring1Result.zoneEmerald === 1
        && run.ring1Result.holdPeak > 0
        && run.ring2Result !== null
        && run.ring2Result.afterCount === 2 && run.ring2Result.afterEmeralds === 3
        && run.ring2Result.holdPeak > 0 && run.ring2Result.gotCount === 2,
      sevenEmeraldsCapNoSuperEmeralds: Number(run.allSevenStart.s3k_emeralds) === 0x7f
        && Number(run.allSevenStart.s3k_emerald_count) === 7
        && run.allSevenRingResult !== null
        && run.allSevenRingResult.afterEmeralds === 0x7f
        && run.allSevenRingResult.afterCount === 7
        && run.allSevenRingResult.afterRings === run.allSevenRingResult.beforeRings + 50,
      checkpointAdvancesAndRecovers: !!post && post.cp.subtype > post.beforeNum
        && Number(post.saved.obj_checkpoint_number) === post.cp.subtype
        && Number(post.saved.checkpoint_x) === post.cp.x && Number(post.saved.checkpoint_y) === post.cp.y + 24
        && Number(post.recovered.obj_checkpoint_number) === post.cp.subtype
        && Number(post.recovered.checkpoint_x) === post.cp.x && Number(post.recovered.checkpoint_y) === post.cp.y + 24
        && Number(post.recovered.s3k_act) === 1 && Number(post.recovered.s3k_timer_ticks) < 60
        && Math.abs(Number(post.recovered.player_x) - post.cp.x) < 8
        && Math.abs(Number(post.recovered.player_y) - (post.cp.y + 24)) < 12,
      act2PlayableAndMoves: Number(run.act2Start.s3k_act) === 2
        && Number(run.act2AfterMove.player_x) > Number(run.act2Start.player_x) + 60
        && run.act2FrameBefore.nonEmpty && run.act2FrameAfter.nonEmpty
        && run.act2FrameBefore.sha256 !== run.act2FrameAfter.sha256,
      act2SeasonsAndCustomTerrainEvents: run.seasons.autumn === 1 && run.seasons.gold === 2
        && run.customArena.before === 0 && [8, 16].includes(run.customArena.routineArmed)
        && run.customArena.after === 1 && run.customArena.routineCommitted === 16,
      seededFbzCarriesExactScore: handoff.frame.nonEmpty
        && isDeepStrictEqual(run.loads[handoff.load].progress, {
          lives: 5, score: 87_650, emeralds: expectedFbzCode.emeralds,
        })
        && carriesProgress(handoff.before, handoff.after, SK_FBZ_HANDOFF),
      mhzPasswordOpensFbz: Number(run.fbzFromCode.score) === expectedFbzCode.flooredScore
        && Number(run.fbzFromCode.lives) === 5 && Number(run.fbzFromCode.s3k_character) === 1
        && Number(run.fbzFromCode.s3k_emeralds) === expectedFbzCode.emeralds,
      gameOverAndTimeOverEndStates: Number(run.gameOverState.s3k_over) === 1
        && run.afterGameOver.mode === 'title'
        && Number(run.afterGameOver.s3k_over) === 0
        && Number(run.timeOverState.s3k_over) === 2
        && run.afterTimeOver.mode === 'play'
        && Number(run.afterTimeOver.s3k_over) === 0
        && Number(run.afterTimeOver.s3k_timer_ticks) < 60,
      allSavesUnderLimit: boot.freshBytes <= COMPACT_SAVE_LIMIT
        && run.samples.every((s: SaveSample) => s.withinLimit)
        && run.maxList.length <= SCRATCH_LIST_LIMIT
        && run.capacity.clones <= Math.max(...structure.inventory.cloneBounds) && run.capacity.simulationClones === 1,
      cleanBrowser: !session.errors.length && !session.unexpected.length && !peakSave.reopened.errors.length,
    }
  const passed = Object.values(checks).every(Boolean)
  return {
    caseId: 'sk-stock-gameplay',
    target: 'sk',
    engine: 'stock',
    status: passed ? 'passed' : 'failed',
    passed,
    incomplete: false,
    durationMs: Date.now() - started,
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    archive: archivePath,
    archiveSha256: staticInfo.sha256,
    errors: [...session.errors, ...session.unexpected.map(u => 'unexpected request: ' + u), ...peakSave.reopened.errors],
    checks,
    evidence: {
      manifestUsed, staticInfo, structure, boot, peakSave,
      lbCode, lbAllSevenCode, expectedFbzCode, run,
    },
  }
}

type SkRouteMap = {
  act: number
  shown: number
  selectable: boolean
  modes: readonly number[]
  nextAct: number | null
}

type SkRouteZone = {
  id: string
  issuer: number
  successor: string | null
  terminalModes: readonly number[]
  requiredEmeralds?: number
  position: number
  maps: SkRouteMap[]
  code: ReturnType<typeof encodeV2Password>
}

type SkRouteConfig = {
  routes: SkRouteZone[]
  belowSeven: ReturnType<typeof encodeV2Password>
  maps: string[]
  cloneBounds: number[]
  prototype: boolean
  commands: SkArchiveStructure['inventory']['commands']
  carry: typeof SK_ROUTE_CARRY
  arena: typeof SK_ROUTE_ARENA
  ringSubtype: number
  timeOver: number
  seven: typeof SK_ROUTE_SEVEN
  limit: number
  sim: string
  minTicks: number
  minMove: number
  driveTicks: number
  playableWaitSteps: number
}

type PlayedMapDraft = Omit<SkPlayedMapSave<ExportedSb3Info, SkReopenResult>, 'reopened'>

// install route and sustained-play helpers on the page so node can stream each map save straight to disk
async function installSkRouteHelpers(page: any, config: SkRouteConfig): Promise<void> {
  await page.evaluate((cfg: SkRouteConfig) => {
    const g = (window as any).__msis3, sk = (window as any).__sk
    const samples: SaveSample[] = sk.samples
    const loads = sk.loads
    const visited: string[] = []
    const entries: any[] = []
    const handoffs: string[] = []
    const diagnostics: any[] = []
    let collectedRing = 0
    const exits: any[] = []
    const rejected: any[] = []
    const menus: number[][] = []
    const title = async (mode: number) => {
      if (g.v('mode') === 'play') {
        g.tap('Enter')
        await g.until(() => g.v('mode') === 'pause', 100)
        g.tap('ArrowUp')
        g.tap('z')
      } else if (g.v('mode') === 'code') g.tap('q')
      await g.until(() => g.v('mode') === 'title', 300)
      await sk.selectCharacter(mode)
    }
    const observe = async (position: number, act: number, mode: number, path: string) => {
      const state = await sk.waitMap(position, act)
      const key = cfg.routes[position - 1].id + '/' + act
      const index = cfg.maps.indexOf(key)
      const [pc, length] = cfg.commands.pages[key]
      const program = g.v('sk_cmd_program')
      const dictionarySize = cfg.commands.dictionaryEntries
      if (program.length !== cfg.commands.programInstructions || g.v('sk_cmd_ops').length !== dictionarySize
          || g.v('sk_cmd_operands').length !== dictionarySize
          || program.slice(pc - 1, pc - 1 + length).some((value: unknown) =>
            !Number.isInteger(Number(value)) || Number(value) < 1 || Number(value) > dictionarySize))
        throw Error('Incomplete resident command page ' + key)
      const clones = g.rt._cloneCounter
      const frame = await g.frameDigest()
      if (index < 0 || Number(state.s3k_character) !== mode || !frame.nonEmpty
          || !Number.isSafeInteger(clones) || clones < 1 || clones > cfg.cloneBounds[index]
          || Number(state.sk_resident_map) !== index + 1)
        throw Error('Invalid active route ' + key)
      if (key === 'doomsday/1' && (Number(state.s3k_ddz_entry) !== 0 || Number(state.s3k_ddz_active) !== 1
          || Number(state.s3k_emeralds) !== 127)) throw Error('Invalid Doomsday entry')
      if (!collectedRing && key === 'mushroom-hill/1') {
        const ring = sk.findActObjects('special-ring')[0]
        if (!ring || ring.subtype !== cfg.ringSubtype)
          throw Error('Missing diagnostic ring placement')
        collectedRing = (cfg.routes[0].issuer * 256 + act) * 256 + ring.subtype
      }
      visited.push(key)
      const seeded = !['password', 'selector', 'retry'].includes(path)
      entries.push({path, seeded, key, mode, state, clones, frame, pc, length, dictionarySize})
      await sk.recordSample(samples, path + '-' + key, cfg.limit)
      return state
    }
    const invoke = async (name: string) => {
      const sim = g.rt.targets.find((t: any) => !t.isOriginal && t.getName() === cfg.sim)
      const definition = sim.blocks.getProcedureDefinition(name)
      const first = definition && sim.blocks.getBlock(definition)?.next
      if (!first) throw Error('Missing route procedure ' + name)
      const thread = g.rt._pushThread(first, sim)
      await g.until(() => !g.rt.threads.includes(thread), 12_000)
    }
    // wait past each zone's opening intro without seeding state; sandopolis act 1 needs a jump tap out of the sand
    const waitPlayable = async (position: number, act: number, mode: number, key: string) => {
      const index = cfg.maps.indexOf(key) + 1
      if (!index) throw Error('Unknown map for sustained play ' + key)
      const isDoomsday = key === 'doomsday/1'
      const isLavaReef3 = key === 'lava-reef/3'
      const isSandopolis1 = key === 'sandopolis/1'
      const isMushroomHill1 = key === 'mushroom-hill/1'
      const ready = () => {
        if (g.v('mode') !== 'play' || g.n('s3k_zone_index') !== position || g.n('s3k_act') !== act
            || g.n('sk_resident_map') !== index || g.n('sk_resident_act') !== act
            || g.n('s3k_character') !== mode || g.n('pending_load') !== 0
            || g.n('s3k_dead') !== 0 || g.n('s3k_over') !== 0
            || g.n('s3k_transition_state') !== 0 || g.n('s3k_transition_lock') !== 0
            || g.n('s3k_ctrl_locked') !== 0 || g.n('s3k_player_hold') !== 0) return false
        // the boss controller reads flight input in doomsday, including the free-flight phase
        if (isDoomsday) return g.n('obj_controlled') === 1 && g.n('obj_boss_controlled') === 1
          && g.n('ddz_flight') === 1 && g.n('ddz_fall') === 0 && g.n('obj_boss_phase') >= 1
        if (isMushroomHill1 && g.n('mhz_intro_carry') !== 0) return false
        // death egg releases the controls before the forced run has coasted to a stop
        if (key === 'death-egg/1' && g.n('ground_speed') !== 0) return false
        if (isLavaReef3 && !(g.n('lrz_phase') >= 1)) return false
        return g.n('obj_controlled') === 0 && g.n('obj_boss_controlled') === 0 && g.n('grounded') === 1
      }
      g.hold([])
      let steps = 0
      while (!ready() && steps < cfg.playableWaitSteps) {
        if (isSandopolis1 && g.n('s3k_player_hold') === 3) {
          g.tap('z')
          steps += 2
        } else {
          g.step()
          steps++
        }
        if (steps % 20 === 0) await g.sleep()
      }
      if (!ready()) throw Error('Map did not reach playable control: ' + key)
      sk.measure()
      return sk.snap()
    }
    const playSustained = async (position: number, act: number, mode: number, key: string) => {
      const index = cfg.maps.indexOf(key) + 1
      if (!index) throw Error('Unknown map for sustained play ' + key)
      const before = await waitPlayable(position, act, mode, key)
      const frameBefore: SkFrameDigest = await g.frameDigest()
      if (!frameBefore.nonEmpty) throw Error('Blank frame before sustained play on ' + key)
      const beforeTick = Number(before.stage_ticks)
      const holdTarget = beforeTick + cfg.driveTicks
      let driven
      try {
        g.press('ArrowRight', true)
        await g.until(() => g.n('stage_ticks') >= holdTarget, 300)
        driven = sk.snap()
        g.press('ArrowRight', false)
        // let ground motion settle before seeded handoffs. flight needs a separate vertical steering check
        const endTarget = Number(driven.stage_ticks) + cfg.minTicks - cfg.driveTicks
        if (key === 'doomsday/1') g.press('ArrowUp', true)
        await g.until(() => g.n('stage_ticks') >= endTarget, 300)
      } finally {
        g.hold([])
      }
      sk.measure()
      const after = sk.snap()
      const frameAfter: SkFrameDigest = await g.frameDigest()
      const afterTick = Number(after.stage_ticks)
      const elapsedTicks = afterTick - beforeTick
      const distance = Math.hypot(
        Number(after.player_x) - Number(before.player_x),
        Number(after.player_y) - Number(before.player_y),
      )
      if (after.mode !== 'play' || Number(after.s3k_zone_index) !== position || Number(after.s3k_act) !== act
          || Number(after.sk_resident_map) !== index || Number(after.sk_resident_act) !== act
          || Number(after.s3k_character) !== mode || g.n('pending_load') !== 0
          || Number(after.s3k_dead) !== 0 || Number(after.s3k_over) !== 0 || Number(after.s3k_transition_state) !== 0
          || !Number.isSafeInteger(elapsedTicks) || elapsedTicks < cfg.minTicks
          || !Number.isFinite(distance) || distance < cfg.minMove
          || !frameAfter.nonEmpty || frameBefore.sha256 === frameAfter.sha256) {
        throw Error('Incomplete sustained play on ' + key + ': ' + JSON.stringify({
          beforeTick, afterTick, elapsedTicks, distance, mode: after.mode, dead: after.s3k_dead,
          sameFrame: frameBefore.sha256 === frameAfter.sha256,
        }))
      }
      if (key === 'doomsday/1' && (Number(after.s3k_ddz_entry) !== 0 || Number(after.s3k_ddz_active) !== 1
          || Number(after.s3k_emeralds) !== 127)) {
        throw Error('Invalid Doomsday state after sustained play')
      }
      sk.recordSample(samples, 'played-' + key, cfg.limit)
      const sample = samples.at(-1)!
      const liveHash: string = await g.digestBytes(new TextEncoder().encode(g.vm.toJSON()))
      return {
        key, zone: cfg.routes[position - 1].id, zoneIndex: position, mapIndex: index, act, mode,
        before, driven, after, frameBefore, frameAfter, elapsedTicks, distance, sample, liveHash,
      }
    }
    // keep the selector and password observations input-only. seed only after recording those entries
    const seedHandoff = (arena: boolean, seven = false) => {
      const progress = {
        ...(seven ? cfg.seven : cfg.carry),
        ...(arena ? cfg.arena : {}),
      }
      if (!collectedRing) throw Error('Missing prior giant ring')
      g.set({...progress, s3k_special_got: [collectedRing]})
      const fields = Object.keys(progress)
      if (arena) fields.push('stage_ticks', 's3k_saved_timer')
      const read = () => ({...g.readFields(fields), collected: [...g.v('s3k_special_got')]})
      const before = read()
      return (key: string) => {
        const after = read()
        const integer = (value: unknown) => {
          const number = typeof value === 'string' && value.trim() ? Number(value) : value
          if (typeof number !== 'number' || !Number.isSafeInteger(number)) throw Error('Invalid seeded value at ' + key)
          return number
        }
        for (const [name, value] of Object.entries(progress)) {
          if (integer(before[name]) !== value || (name !== 's3k_timer_ticks' && integer(after[name]) !== value))
            throw Error('Lost seeded ' + name + ' at ' + key)
        }
        if (![before, after].every(row => row.collected.length === 1 && integer(row.collected[0]) === collectedRing))
          throw Error('Lost collected ring at ' + key)
        if (arena) {
          // stage ticks continue across private maps. the hud clock can freeze but advances at most once per tick
          const start = integer(before.stage_ticks), elapsed = integer(after.stage_ticks) - start
          const previousTimer = integer(before.s3k_saved_timer)
          const saved = integer(after.s3k_saved_timer), live = integer(after.s3k_timer_ticks)
          const timer = cfg.arena.s3k_timer_ticks
          if (previousTimer < 0 || previousTimer > cfg.timeOver || start < 2 ||
              saved < timer || saved > live || live > cfg.timeOver || live - timer > elapsed)
            throw Error('Invalid private checkpoint time at ' + key)
        }
        diagnostics.push({key, seeded: true, mode: g.n('s3k_character'), before, after})
      }
    }
    // seed the outgoing results, then let the normal clock run s3k transition tick and the zone's own tail
    const crossActs = async (zone: SkRouteConfig['routes'][number], mode: number) => {
      const positions: Record<string, [number, number]> = {
        'mushroom-hill': [17208, -1965], 'flying-battery': [0x2F00, -1516],
        sandopolis: [0x43A0, -0x9F2], 'lava-reef': [0x2CA0, -0x780], 'death-egg': [0x3740, -0x312],
      }
      const [x, y] = positions[zone.id]
      const mushroom = zone.id === 'mushroom-hill'
      if (mushroom) await sk.waitFreePlay()
      const checkProgress = seedHandoff(false)
      const before = sk.snap()
      const start = loads.length
      g.set({
        player_x: x, previous_x: x, camera_x: x, camera_native_x: x,
        player_y: y, previous_y: y, camera_y: y, camera_native_y: y, s3k_camera_follow_y: y,
        vx: 0, vy: 0, ground_speed: 0, grounded: 1, obj_standing: 0, invulnerable_ticks: 600,
        s3k_transition_state: 2, s3k_transition_lock: 1, s3k_transition_ticks: 450,
        s3k_results_time: 0, s3k_results_ring: 0, s3k_results_wait: mushroom ? 85 : 90,
        obj_boss_defeated: 1, s3k_player_hold: 0, s3k_ctrl_locked: 0,
        ...(zone.id === 'sandopolis' ? {soz_door: 0} : {}),
      })
      // mushroom hill changes maps under the act 1 tally, then advances the checkpoint on relabel
      if (mushroom) {
        await g.until(() => g.n('sk_resident_act') === 2 && g.n('mhz_mb_handoff') === 2, 12_000)
        if (g.n('s3k_act_shown') !== 1 || g.n('s3k_transition_state') !== 2)
          throw Error('Mushroom Hill lost the Act 1 tally')
        await sk.recordSample(samples, 'seeded-mhz-tally-' + mode, cfg.limit)
        await g.until(() => g.n('s3k_act_shown') === 2, 300)
      }
      await g.until(() => g.n('s3k_act_clones') === 2 && g.n('s3k_saved_act') === 2
        && (zone.id !== 'death-egg' || g.n('s3k_transition_lock') === 0), 12_000)
      const after = await observe(zone.position, 2, mode, 'seeded-results')
      const key = zone.id + '/2'
      if (Number(before.s3k_act) !== 1 || loads.length !== start + 1 || loads[start].key !== key
          || Number(after.s3k_saved_act) !== 2 || Number(after.s3k_dead) !== 0
          || (['mushroom-hill', 'lava-reef', 'death-egg'].includes(zone.id) && Number(after.s3k_act_shown) !== 2))
        throw Error('Invalid seeded handoff to ' + key + ' mode ' + mode)
      checkProgress(key)
      handoffs.push(zone.id + '/1->2/' + mode)
    }
    const crossZone = async (zone: SkRouteConfig['routes'][number], mode: number, path: string) => {
      // private arenas already carry the verified act 2 seed, including the earned seven-emerald entry
      if (g.n('s3k_act') !== 3) g.set(cfg.carry)
      const before = sk.snap()
      const destination = cfg.routes.find(entry => entry.id === zone.successor)
      const index = cfg.maps.indexOf(zone.id + '/' + before.s3k_act)
      if (!destination || index < 0 || Number(before.s3k_zone_index) !== zone.position
          || Number(before.sk_resident_map) !== index + 1 || Number(before.sk_resident_act) !== Number(before.s3k_act)
          || Number(before.pending_load) !== 0 || (path === 'arena-skip' && Number(before.s3k_transition_state) !== 0))
        throw Error('Invalid exit from ' + zone.id)
      await invoke('s3k start new level')
      const next = await observe(destination.position, 1, mode, path)
      exits.push({from: zone.id, path, seeded: true, mode, before, next})
    }
    const ending = async () => {
      await g.until(() => g.v('mode') === 'ending', 300)
      const state = sk.snap()
      if (state.s3k_code !== '' || g.v('s3k_code_out').length
          || g.n('s3k_ending_character') !== g.n('s3k_character')
          || g.n('s3k_ending_complete') !== Number(g.n('s3k_emeralds') === 127))
        throw Error('Incorrect terminal route or unexpected code')
      await sk.recordSample(samples, 'ending', cfg.limit)
      await g.until(() => g.n('s3k_ending_ticks') >= 60, 300)
      g.tap('z')
      await g.until(() => g.v('mode') === 'title', 300)
      const returned = sk.snap()
      if (returned.s3k_code !== '' || Number(returned.title_row) !== 1
        || ![state, returned].every(row => Number(row.pending_load) === 0
          && ['s3k_ddz_entry', 's3k_ddz_active'].every(key => cfg.prototype ? row[key] === undefined : Number(row[key]) === 0))
        || !['stage_ticks', 's3k_emeralds', 's3k_emerald_count']
        .every(name => Number(returned[name]) === Number(state[name])) ||
        !['s3k_ending_ticks', 's3k_ending_character', 's3k_ending_complete']
        .every(name => returned[name] === 0 || returned[name] === '0'))
        throw Error('Incorrect progress or ending state on title return')
      exits.push({state, returned})
    }
    const runPreflight = async () => {
      await sk.bootToTitle()
      for (const mode of [0, 1, 2, 3]) {
        await title(mode)
        await sk.selectTitleRow(3)
        g.tap('z')
        const picks: number[] = []
        const expected = cfg.routes.filter(zone => cfg.prototype && zone.id === 'sky-sanctuary'
          || zone.maps.some(map => map.selectable) && zone.maps.some(map => map.modes.includes(mode)))
        for (let i = 0; i < expected.length; i++) {
          picks.push(g.n('s3k_zone_pick'))
          g.tap('ArrowDown')
        }
        if (picks.some((pick, i) => pick !== expected[i].position) || g.n('s3k_zone_pick') !== picks[0])
          throw Error('Unexpected held positions for mode ' + mode + ': ' + picks)
        menus.push(picks)
        g.tap('q')
      }
      if (!cfg.prototype) {
        for (const [mode, code] of [
          [3, cfg.routes[6].code], [2, cfg.routes[7].code], [3, cfg.routes[7].code],
          [0, cfg.belowSeven], [1, cfg.belowSeven],
        ] as const) {
          await title(mode)
          const before = sk.snap()
          const state = await sk.enterCodeGlyphs(code.glyphs)
          if (state.mode !== 'code' || Number(state.s3k_code_ok) !== 0 || Number(state.s3k_code_shake) <= 0
              || Number(state.s3k_ddz_entry) !== 0 || state.s3k_zone_index !== before.s3k_zone_index)
            throw Error('Restricted password accepted for mode ' + mode)
          rejected.push({mode, code: code.code, state})
        }
      }
    }
    const enterPassword = async (pos: number, act: number, mode: number) => {
      const zone = cfg.routes[pos - 1]
      await title(mode)
      await sk.enterCodeGlyphs(zone.code.glyphs)
      const state = await observe(zone.position, act, mode, 'password')
      if (Number(state.lives) !== zone.code.lives || Number(state.score) !== zone.code.flooredScore
          || Number(state.s3k_emeralds) !== zone.code.emeralds) throw Error('Lost password state for ' + zone.id)
    }
    const runDoomsdayRetry = async (pos: number, act: number, mode: number) => {
      const lives = g.n('lives')
      g.tap('Enter')
      await g.until(() => g.v('mode') === 'pause', 100)
      g.tap('r')
      const retry = await observe(pos, act, mode, 'retry')
      if (Number(retry.lives) !== lives - 1) throw Error('Doomsday retry did not charge one life')
    }
    const finishDoomsdayEnding = async () => {
      await invoke('s3k start new level')
      await ending()
    }
    const enterSelector = async (pos: number, shown: number, act: number, character: number) => {
      await title(character)
      await sk.startAct(shown, pos, act)
      await observe(pos, act, character, 'selector')
    }
    const runActHandoff = async (pos: number, nextAct: number, shown: number, character: number) => {
      const zone = cfg.routes[pos - 1]
      if (nextAct === 2) {
        await crossActs(zone, character)
      } else if (nextAct === 3) {
        const checkProgress = seedHandoff(true)
        const start = loads.length
        await invoke('s3k next map')
        await g.until(() => g.n('s3k_act_clones') === 3, 12_000)
        const arena = await observe(zone.position, 3, character, 'seeded-private')
        if (loads.length !== start + 1 || loads[start].key !== zone.id + '/3'
            || Number(arena.s3k_act_shown) !== shown || Number(arena.s3k_saved_act) !== 3)
          throw Error('Private map lost shown act or checkpoint')
        checkProgress(zone.id + '/3')
        handoffs.push(zone.id + '/2->3/' + character)
      } else if (nextAct) throw Error('Unknown act handoff')
    }
    const finishZoneExit = async (pos: number, mode: number) => {
      const zone = cfg.routes[pos - 1]
      if (zone.terminalModes.includes(mode) || zone.id === 'death-egg') {
        await invoke('s3k start new level')
        await ending()
      } else if (zone.successor && cfg.routes.some(entry => entry.id === zone.successor)) {
        await crossZone(zone, mode, 'exit')
      } else {
        await invoke('s3k start new level')
        await g.until(() => g.v('mode') === 'clear', 300)
        exits.push({from: zone.id, standaloneCode: g.v('s3k_code'), issuer: zone.issuer})
        await g.until(() => g.n('clear_ticks') > 92, 200)
        g.tap('z')
        await g.until(() => g.v('mode') === 'title', 200)
      }
    }
    const runLateRoutes = async () => {
      if (cfg.prototype) return
      await title(3)
      await sk.startAct(2, 4)
      await crossZone(cfg.routes[3], 3, 'arena-skip')
      for (const mode of [0, 1, 2]) {
        await title(mode)
        await sk.startAct(2, 7)
        const checkProgress = seedHandoff(true, true)
        await invoke('s3k next map')
        await g.until(() => g.n('s3k_act_clones') === 3, 12_000)
        await observe(7, 3, mode, 'seven')
        checkProgress('death-egg/3')
        if (mode === 2) {
          await invoke('s3k start new level')
          await ending()
        } else await crossZone(cfg.routes[6], mode, 'seven-exit')
      }
    }
    const finish = async () => {
      const records = await sk.finishTransfers(true)
      return {entries, exits, menus, rejected, visited, samples, loads, records, seededHandoffs: handoffs, diagnostics,
        peakLabel: sk.peak.label, capacity: sk.measure(), contextLost: g.renderer.gl.isContextLost()}
    }
    ;(window as any).__skRoutes = {
      runPreflight, enterPassword, runDoomsdayRetry, finishDoomsdayEnding, enterSelector,
      runActHandoff, finishZoneExit, runLateRoutes, playSustained, finish,
    }
  }, config)
}

function playedMapValid(
  entry: SkPlayedMapSave<ExportedSb3Info, SkReopenResult> | undefined,
  zone: SkRouteConfig['routes'][number] | undefined,
  map: SkRouteConfig['routes'][number]['maps'][number] | undefined,
  mapIndex: number,
  samples: SaveSample[],
): boolean {
  if (!entry || !zone || !map) return false
  const key = zone.id + '/' + map.act
  const beforeTick = intField(entry.before?.stage_ticks)
  const afterTick = intField(entry.after?.stage_ticks)
  const beforeX = finiteNumber(entry.before?.player_x), beforeY = finiteNumber(entry.before?.player_y)
  const afterX = finiteNumber(entry.after?.player_x), afterY = finiteNumber(entry.after?.player_y)
  const dist = Math.hypot(afterX - beforeX, afterY - beforeY)
  const sampleMatches = samples.filter(s => s.label === 'played-' + key)
  return entry.key === key && entry.zone === zone.id && entry.zoneIndex === zone.position
    && skPlayedInput(key, entry.before, entry.driven, entry.after)
    && entry.mapIndex === mapIndex && entry.act === map.act
    && entry.mode === skPlayedCharacter(map.modes)
    && entry.sample.zoneIndex === zone.position && entry.sample.character === entry.mode
    && entry.before?.mode === 'play' && entry.after?.mode === 'play'
    && intField(entry.before?.s3k_zone_index) === zone.position && intField(entry.after?.s3k_zone_index) === zone.position
    && intField(entry.before?.s3k_act) === map.act && intField(entry.after?.s3k_act) === map.act
    && intField(entry.before?.sk_resident_map) === mapIndex && intField(entry.after?.sk_resident_map) === mapIndex
    && intField(entry.before?.sk_resident_act) === map.act && intField(entry.after?.sk_resident_act) === map.act
    && intField(entry.before?.s3k_character) === entry.mode && intField(entry.after?.s3k_character) === entry.mode
    && intField(entry.before?.s3k_dead) === 0 && intField(entry.after?.s3k_dead) === 0
    && intField(entry.before?.s3k_over) === 0 && intField(entry.after?.s3k_over) === 0
    && intField(entry.before?.s3k_transition_state) === 0 && intField(entry.after?.s3k_transition_state) === 0
    && Number.isSafeInteger(beforeTick) && Number.isSafeInteger(afterTick)
    && beforeTick >= 0 && afterTick >= SK_PLAYED_MIN_TICKS && afterTick - beforeTick >= SK_PLAYED_MIN_TICKS
    && entry.elapsedTicks === afterTick - beforeTick && entry.sample.tick === afterTick
    && Number.isFinite(dist) && dist >= SK_PLAYED_MIN_MOVE && Math.abs(entry.distance - dist) <= 1e-6
    && skStockFrames(entry.frameBefore, entry.frameAfter)
    && (!zone.requiredEmeralds || (intField(entry.after?.s3k_ddz_entry) === 0
      && intField(entry.after?.s3k_ddz_active) === 1 && intField(entry.after?.s3k_emeralds) === zone.requiredEmeralds))
    && sampleMatches.length === 1 && isDeepStrictEqual(entry.sample, sampleMatches[0])
    && entry.sample.phase === 'play' && entry.sample.act === map.act && entry.sample.transitionState === 0
    && entry.sample.withinLimit && entry.sample.bytes > 0 && entry.sample.bytes <= COMPACT_SAVE_LIMIT
    && entry.sample.headroom === COMPACT_SAVE_LIMIT - entry.sample.bytes
}

function playedReopenValid(
  entry: SkPlayedMapSave<ExportedSb3Info, SkReopenResult> | undefined,
  zone: SkRouteConfig['routes'][number] | undefined,
  map: SkRouteConfig['routes'][number]['maps'][number] | undefined,
  info: StaticArchiveSummary,
): boolean {
  if (!entry || !zone || !map) return false
  const retained = entry.reopened?.restart?.retained
  const restartBytes = intField(entry.reopened?.restart?.bytes)
  return entry.saved.jsonExactMatch && entry.saved.vmJsonBytes === entry.sample.bytes
    && entry.saved.vmJsonBytes > 0 && entry.saved.vmJsonBytes <= COMPACT_SAVE_LIMIT
    && entry.saved.archiveSha256 !== info.sha256 && entry.saved.zipJsonSha256 !== info.projectJsonSha256
    && entry.reopened.passed && restartBytes > 0 && restartBytes <= COMPACT_SAVE_LIMIT
    && retained?.mode === 'play' && intField(retained.pending_load) === 0
    && intField(retained?.s3k_zone_index) === zone.position && intField(retained?.s3k_act) === map.act
    && intField(retained?.s3k_character) === entry.mode
    && intField(retained?.stage_ticks) === intField(entry.after?.stage_ticks)
    && SK_PLAYED_PROGRESS.every(name => entry.after[name] !== undefined && retained[name] === entry.after[name])
    && intField(retained?.s3k_dead) === 0 && intField(retained?.s3k_over) === 0
    && intField(retained?.s3k_transition_state) === 0
    && finiteNumber(retained?.player_x) === finiteNumber(entry.after?.player_x)
    && finiteNumber(retained?.player_y) === finiteNumber(entry.after?.player_y)
    && (!zone.requiredEmeralds || (intField(retained?.s3k_ddz_entry) === 0
      && retained?.obj_boss_phase === entry.after?.obj_boss_phase
      && intField(retained?.s3k_ddz_active) === 1 && intField(retained?.s3k_emeralds) === zone.requiredEmeralds))
}

// enter routes through menu and password controls. invoke the actual exit procedures at isolated boundaries
export async function runSkStockRoutes(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  const archivePath = resolve(opts.compact!)
  const info = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const structure = await inspectSkArchiveStructure(archivePath, opts, info)
  const {held, maps, slots, cloneBounds, prototype, commands} = structure.inventory
  const routes = SK_ZONES.filter(zone => held.includes(zone.id)).map(zone => ({
    ...zone, position: held.indexOf(zone.id) + 1,
    maps: zone.maps.filter(map => maps.includes(zone.id + '/' + map.act)),
    code: skRoutePassword(zone),
  }))
  const config: SkRouteConfig = {
    routes, belowSeven: SK_BELOW_SEVEN, maps, cloneBounds, prototype, commands,
    carry: SK_ROUTE_CARRY, seven: SK_ROUTE_SEVEN, arena: SK_ROUTE_ARENA, timeOver: SK_TIME_OVER,
    ringSubtype: SK_ROUTE_RING_SUBTYPE,
    limit: COMPACT_SAVE_LIMIT, sim: SK_SIMULATION_SPRITE,
    minTicks: SK_PLAYED_MIN_TICKS, minMove: SK_PLAYED_MIN_MOVE, driveTicks: SK_DRIVE_TICKS,
    playableWaitSteps: SK_PLAYABLE_WAIT_STEPS,
  }
  const session = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  const playedDrafts = new Map<string, PlayedMapDraft>()
  let boot: Awaited<ReturnType<typeof bootVmInPage>>
  let result: any
  let peakExport: {sample: SaveSample, saved: ExportedSb3Info}
  try {
    boot = await bootVmInPage(session, {slots, simSprite: SK_SIMULATION_SPRITE})
    await installSkPageHelpers(session.page, structure)
    await installSkRouteHelpers(session.page, config)

    const capturePlayed = async (pos: number, act: number, mode: number, key: string) => {
      if (playedDrafts.has(key)) return
      ctx?.throwIfAborted()
      const played = await session.page.evaluate(
        ({pos, act, mode, key}: {pos: number, act: number, mode: number, key: string}) =>
          (window as any).__skRoutes.playSustained(pos, act, mode, key),
        {pos, act, mode, key},
      )
      const {liveHash, ...record} = played
      if (!skPlayedInput(key, record.before, record.driven, record.after))
        throw Error('Unconfirmed player input or movement on ' + key)
      const savePath = join(opts.out, 'sk-stock-routes', skPlayedSaveName(key) + '.sb3')
      const saved = await exportVmSb3(session, savePath, 'window.__msis3.vm', ctx)
      if (!saved.jsonExactMatch || saved.vmJsonBytes !== record.sample.bytes || saved.vmJsonSha256 !== liveHash
          || saved.vmJsonBytes > COMPACT_SAVE_LIMIT) {
        throw Error('Played stock save mismatch for ' + key)
      }
      playedDrafts.set(key, {...record, saved})
    }

    await session.page.evaluate(() => (window as any).__skRoutes.runPreflight())
    for (const zone of routes) {
      for (const map of zone.maps) {
        if (map.act === 3) continue
        ctx?.throwIfAborted()
        const key = zone.id + '/' + map.act
        const mode = skPlayedCharacter(map.modes)
        if (map.shown === 1) {
          await session.page.evaluate(
            ({pos, act, mode}: {pos: number, act: number, mode: number}) =>
              (window as any).__skRoutes.enterPassword(pos, act, mode),
            {pos: zone.position, act: map.act, mode},
          )
        }
        if (zone.requiredEmeralds) {
          await session.page.evaluate(
            ({pos, act, mode}: {pos: number, act: number, mode: number}) =>
              (window as any).__skRoutes.runDoomsdayRetry(pos, act, mode),
            {pos: zone.position, act: map.act, mode},
          )
          await capturePlayed(zone.position, map.act, mode, key)
          await session.page.evaluate(() => (window as any).__skRoutes.finishDoomsdayEnding())
          continue
        }
        const destination = zone.maps.find(entry => entry.act === map.nextAct)
        // leave the normal exit probe in the original mode after the other handoff diagnostics
        const modes = [...(destination?.modes ?? []).filter(value => value !== mode), mode]
        for (const character of modes) {
          await session.page.evaluate(
            ({pos, shown, act, character}: {pos: number, shown: number, act: number, character: number}) =>
              (window as any).__skRoutes.enterSelector(pos, shown, act, character),
            {pos: zone.position, shown: map.shown, act: map.act, character},
          )
          if (character === mode) {
            await capturePlayed(zone.position, map.act, character, key)
          }
          if (map.nextAct) {
            await session.page.evaluate(
              ({pos, nextAct, shown, character}: {pos: number, nextAct: number, shown: number, character: number}) =>
                (window as any).__skRoutes.runActHandoff(pos, nextAct, shown, character),
              {pos: zone.position, nextAct: map.nextAct, shown: map.shown, character},
            )
            if (map.nextAct === 3 && character === mode) {
              await capturePlayed(zone.position, 3, character, zone.id + '/3')
            }
          }
        }
        if (map.nextAct === 2) continue
        await session.page.evaluate(
          ({pos, mode}: {pos: number, mode: number}) =>
            (window as any).__skRoutes.finishZoneExit(pos, mode),
          {pos: zone.position, mode},
        )
      }
    }
    await session.page.evaluate(() => (window as any).__skRoutes.runLateRoutes())
    result = await session.page.evaluate(() => (window as any).__skRoutes.finish())
    peakExport = await exportPeakSave(session, opts, 'sk-stock-routes', result.samples, ctx)
  } finally {
    await closeSkSession(session, ctx)
  }

  ctx?.throwIfAborted()
  // reopen the overall peak and each map's played archive one at a time after closing the main browser
  const baseline = await loadReopenBaseline(archivePath)
  const peakSave = {
    ...peakExport.sample,
    saved: peakExport.saved,
    reopened: await verifySkReopen(opts, structure, peakExport.saved, ctx, 'peak', baseline),
  }
  const playedSaves: Record<string, SkPlayedMapSave<ExportedSb3Info, SkReopenResult>> = {}
  const reopenErrors = [...peakSave.reopened.errors]
  for (const key of maps) {
    ctx?.throwIfAborted()
    const draft = playedDrafts.get(key)
    if (!draft) throw Error('Missing played save for ' + key)
    const reopened = await verifySkReopen(opts, structure, draft.saved, ctx, skPlayedSaveName(key), baseline)
    reopenErrors.push(...reopened.errors)
    playedSaves[key] = {...draft, reopened}
  }
  const expectedHandoffs = routes.flatMap(zone => zone.maps.flatMap(map => {
    if (!map.nextAct) return []
    const destination = zone.maps.find(entry => entry.act === map.nextAct)
    if (!destination) throw Error('Missing handoff destination in ' + zone.id)
    const played = skPlayedCharacter(map.modes)
    return [...destination.modes.filter(mode => mode !== played), played]
      .map(mode => zone.id + '/' + map.act + '->' + map.nextAct + '/' + mode)
  }))
  const zoneById = new Map(routes.map(zone => [zone.id, zone]))
  const sustainedPlay = maps.every((key, index) => {
    const zone = zoneById.get(key.split('/')[0])
    const map = zone?.maps.find(item => zone.id + '/' + item.act === key)
    return playedMapValid(playedSaves[key], zone, map, index + 1, result.samples)
  })
  const mapSavesReopened = maps.every(key => {
    const zone = zoneById.get(key.split('/')[0])
    const map = zone?.maps.find(item => zone.id + '/' + item.act === key)
    return playedReopenValid(playedSaves[key], zone, map, info)
  }) && new Set(maps.map(key => playedSaves[key]?.saved.zipJsonSha256)).size === maps.length
  const checks = {
    peakReopened: peakReopened(peakSave),
    archive: structure.passed && boot.freshBytes <= COMPACT_SAVE_LIMIT && !boot.brokenAssets.length,
    everyMap: maps.every(key => result.visited.includes(key)) && new Set(result.visited).size === maps.length,
    sustainedPlay,
    mapSavesReopened,
    seededHandoffs: isDeepStrictEqual(result.seededHandoffs, expectedHandoffs),
    restrictions: result.menus.length === 4 && result.rejected.length === (prototype ? 0 : 5),
    exits: result.exits.length >= held.length && result.exits.every((row: any) => {
      if (row.next) return row.seeded === true && carriesProgress(row.before, row.next, {
        ...(row.from === 'death-egg' ? SK_ROUTE_SEVEN : SK_ROUTE_CARRY), s3k_character: row.mode,
      })
      if (!('standaloneCode' in row)) return row.returned?.mode === 'title'
      const zone = zoneById.get('flying-battery')
      return prototype && !!zone && skStandaloneExit(row, playedSaves['flying-battery/2']?.after, zone.issuer)
    }),
    transfers: maps.every(key => result.loads.some((load: {key: string, batches: number}) =>
      load.key === key && load.batches > 0)),
    limits: result.samples.length >= maps.length
      && result.samples.some((s: SaveSample) => s.label.startsWith('loading-'))
      && result.samples.every((s: SaveSample) => s.withinLimit && s.bytes > 0 && s.bytes <= COMPACT_SAVE_LIMIT)
      && skStockCapacity(result.capacity, Math.max(...cloneBounds)),
    cleanBrowser: !session.errors.length && !session.unexpected.length && !reopenErrors.length
      && !result.contextLost && !boot.glError,
  }
  const passed = Object.values(checks).every(Boolean)
  return {
    caseId: 'sk-stock-routes', target: 'sk', engine: 'stock', status: passed ? 'passed' : 'failed',
    passed, incomplete: false, durationMs: Date.now() - started,
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, archive: archivePath, archiveSha256: info.sha256,
    errors: [...session.errors, ...session.unexpected, ...reopenErrors], checks,
    evidence: {prototype, info, boot, result, peakSave, playedSaves},
  }
}

// stock sb3.deserializeBlocks removes only the prototype's argument reporters. their bindings live in mutation
function normalizePrototype(blocks: Record<string, any>, id: string, block: any) {
  const definition = blocks[block.parent]
  const socket = definition?.inputs?.custom_block
  if (definition?.opcode !== 'procedures_definition' || socket?.length !== 2
      || ![1, 2].includes(socket[0]) || socket[1] !== id) throw Error('Invalid procedure definition ' + id)
  const ids: string[] = JSON.parse(block.mutation.argumentids)
  const names: string[] = JSON.parse(block.mutation.argumentnames)
  const defaults = JSON.parse(block.mutation.argumentdefaults)
  const params = block.mutation.proccode.match(/%[snb]/g) ?? []
  if (!Array.isArray(ids) || !Array.isArray(names) || !Array.isArray(defaults)
      || ids.length !== names.length || ids.length !== defaults.length || ids.length !== params.length
      || new Set(ids).size !== ids.length || (block.shadow && Object.keys(block.inputs).length !== ids.length))
    throw Error('Invalid argument metadata ' + id)
  definition.inputs.custom_block = [2, id]
  block.shadow = false
  for (const [key, input] of Object.entries<any>(block.inputs ?? {})) {
    const index = ids.indexOf(key)
    const reporter = blocks[input[1]]
    const opcode = params[index] === '%b' ? 'argument_reporter_boolean' : 'argument_reporter_string_number'
    if (index < 0 || input.length !== 2 || input[0] !== 1 || reporter?.opcode !== opcode
        || reporter.parent !== id || !reporter.shadow || reporter.topLevel || reporter.next
        || reporter.comment || reporter.mutation || Object.keys(reporter.inputs ?? {}).length
        || !(isDeepStrictEqual(reporter.fields, {VALUE: [names[index]]})
          || isDeepStrictEqual(reporter.fields, {VALUE: [names[index], null]})))
      throw Error('Invalid prototype argument ' + id + '/' + key)
    delete blocks[input[1]]
  }
  block.inputs = {}
}

// before play only, compare the authored state with stock defaults and sb3.deserialize normalization
function initialProperties(target: any, layerOrder: number, source: boolean) {
  const common = {volume: 100, currentCostume: 0, layerOrder}
  const defaults = target.isStage
    ? {...common, tempo: 60, videoTransparency: 50, videoState: 'on', textToSpeechLanguage: null}
    : {...common, x: 0, y: 0, direction: 90, size: 100, visible: true, draggable: false, rotationStyle: 'all around'}
  const state = Object.fromEntries(Object.entries(defaults).map(([name, fallback]) =>
    [name, source && !Object.hasOwn(target, name) ? fallback : target[name]]))
  if (source) {
    state.layerOrder = layerOrder
    state.currentCostume = Math.min(Math.max(state.currentCostume, 0), target.costumes.length - 1)
    if (!target.isStage) state.direction -= Math.floor((state.direction + 179) / 360) * 360
  }
  return state
}

// compare all operands, shadows, fields and mutations independently of the save
function scriptInventory(project: any, source: boolean, phase: string) {
  const live = phase !== 'fresh' && phase !== 'editor'
  const declarations = (rows: Record<string, [string, unknown, ...unknown[]]>) => live
    ? Object.fromEntries(Object.entries(rows).map(([id, [name, , ...flags]]) => [id, [name, ...flags]]))
    : rows
  const layers = project.targets.toSorted((a: any, b: any) => a.layerOrder - b.layerOrder)
  return project.targets.map((target: any) => {
    const blocks = structuredClone(target.blocks)
    for (const [id, block] of Object.entries<any>(blocks)) {
      if (Array.isArray(block)) continue
      if (!source) continue
      if (block.topLevel) {
        // scratch-editor moves the simulation's single green flag stack by this exact displacement
        const moved = phase === 'editor' && target.name === SK_SIMULATION_SPRITE && block.opcode === 'event_whenflagclicked'
        block.x = Math.round((block.x ?? 0) + (moved ? 48 : 0))
        block.y = Math.round((block.y ?? 0) + (moved ? 24 : 0))
      }
      block.inputs ??= {}
      block.fields ??= {}
      block.topLevel ??= false
      if (block.opcode === 'procedures_prototype') normalizePrototype(blocks, id, block)
      if (block.comment) {
        if (target.comments[block.comment]?.blockId !== id) throw Error('Unbound block comment ' + id)
        block.comment = id + '_comment'
      }
    }
    const comments = Object.fromEntries(Object.entries<any>(target.comments).map(([id, note]) =>
      [source && note.blockId ? note.blockId + '_comment' : id, note]))
    if (Object.keys(comments).length !== Object.keys(target.comments).length) throw Error('Duplicate comment binding')
    return {name: target.name, isStage: target.isStage, broadcasts: target.broadcasts, blocks, comments,
      properties: live ? undefined : initialProperties(target, layers.indexOf(target), source),
      variables: declarations(target.variables), lists: declarations(target.lists)}
  })
}

async function savedProject(path: string) {
  const zip = await JSZip.loadAsync(await readFile(path))
  return JSON.parse(await zip.file('project.json').async('string'))
}

// preserve costume order, pivots and resolution, including different cues sharing an asset
function mediaIdentity(project: any) {
  return project.targets.map((target: any) => ({
    name: target.name,
    costumes: target.costumes.map((c: any) =>
      [c.name, c.assetId, c.dataFormat, c.bitmapResolution, c.rotationCenterX, c.rotationCenterY]),
    sounds: target.sounds.map((s: any) => [s.name, s.assetId, s.dataFormat]),
  }))
}

// replay the editor's single script move against the authored graph when reusing a receipt
export function matchesSkEditorMove(source: any, edited: any, evidence: Record<string, any>) {
  const {sprite, edit} = evidence
  if (sprite !== SK_SIMULATION_SPRITE || !edit?.id || typeof edit.id !== 'string') return false
  const sims = source.targets.filter((target: any) => !target.isStage && target.name === sprite)
  if (sims.length !== 1) return false
  const flags = Object.entries<any>(sims[0].blocks).filter(([, block]) =>
    block.topLevel && block.opcode === 'event_whenflagclicked')
  if (flags.length !== 1 || flags[0][0] !== edit.id) return false
  const {x, y} = flags[0][1]
  const before = [Math.round(x), Math.round(y)]
  const after = [before[0] + 48, before[1] + 24]
  return before.every(Number.isSafeInteger) && isDeepStrictEqual(edit.before, before)
    && isDeepStrictEqual(edit.after, after) && isDeepStrictEqual(edit.expected, after)
    && isDeepStrictEqual(scriptInventory(source, true, 'editor'), scriptInventory(edited, false, 'editor'))
    && isDeepStrictEqual(mediaIdentity(source), mediaIdentity(edited))
}

export async function verifySkReopen(
  opts: CliOptions, structure: SkArchiveStructure, saved: ExportedSb3Info, ctx?: CaseRunContext, phase = 'editor',
  baseline?: SkReopenBaseline,
) {
  ctx?.throwIfAborted()
  try {
    return await inspectSkReopen(opts, structure, saved, ctx, phase, baseline)
  } catch (error) {
    ctx?.throwIfAborted()
    const message = error instanceof Error ? error.message : String(error)
    return {passed: false, restart: null, errors: [phase + ' reopen: ' + message]}
  }
}

async function inspectSkReopen(
  opts: CliOptions, structure: SkArchiveStructure, saved: ExportedSb3Info, ctx: CaseRunContext | undefined, phase: string,
  baseline?: SkReopenBaseline,
) {
  const archivePath = saved.path
  const info = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  if (!saved.jsonExactMatch || saved.archiveSha256 !== info.sha256 || saved.vmJsonBytes !== info.projectJsonBytes
      || saved.vmJsonSha256 !== info.projectJsonSha256 || !info.withinSaveLimit || !info.withinAssetLimit
      || info.projectJsonBytes > COMPACT_SAVE_LIMIT || !info.withinListLimit || info.extensionProblems.length)
    throw Error('Invalid stock save ' + archivePath)
  const expected = await savedProject(archivePath)
  const reuseBaseline = baseline && phase !== 'fresh' && phase !== 'editor'
  const source = reuseBaseline ? null : await savedProject(opts.compact!)
  const expectedScripts = reuseBaseline ? baseline.scripts : scriptInventory(source, true, phase)
  const expectedMedia = reuseBaseline ? baseline.media : mediaIdentity(source)
  ctx?.throwIfAborted()
  const session = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  let result
  try {
    const boot = await bootVmInPage(session, {slots: structure.inventory.slots, simSprite: SK_SIMULATION_SPRITE})
    await installSkPageHelpers(session.page, structure, false)
    const reopened = JSON.parse(await session.page.evaluate(() => {
      const json = (window as any).__msis3.vm.toJSON()
      ;(window as any).__sk.checkState(json)
      return json
    }))
    const sameScripts = isDeepStrictEqual(expectedScripts, scriptInventory(expected, false, phase))
    const sameGraphAndState = isDeepStrictEqual(expected.targets, reopened.targets)
    const sameMedia = isDeepStrictEqual(expectedMedia, mediaIdentity(expected))
    const second = phase === 'played'
      ? await exportVmSb3(session, join(opts.out, 'sk-save-reopen', 'resaved.sb3'), 'window.__msis3.vm', ctx)
      : null
    const restart = await session.page.evaluate(async (driveTicks: number) => {
      const g = (window as any).__msis3, sk = (window as any).__sk
      const retained = sk.snap()
      const title = await sk.bootToTitle()
      await sk.selectCharacter(1)
      await sk.startNewGame()
      const free = await sk.waitFreePlay()
      const frame = await g.frameDigest()
      g.press('ArrowRight', true)
      // sample the live input before the act 1 switch scene can take control
      await g.until(() => g.n('stage_ticks') >= Number(free.stage_ticks) + driveTicks, 400)
      const driven = sk.snap()
      await g.until(() => g.n('stage_ticks') >= Number(free.stage_ticks) + 120, 400)
      const switchState = () => ({...sk.snap(), mhz_a1_phase: g.v('mhz_a1_phase')})
      const after = switchState()
      const moved = await g.frameDigest()
      // physics can cross the trigger after the controller has already run for this tick
      let switchLock
      if (Number(after.mhz_a1_phase) === 2 && Number(after.player_x) >= 0x389) {
        await g.until(() => g.n('stage_ticks') > Number(after.stage_ticks) && g.n('mhz_a1_phase') !== 2, 400)
        switchLock = switchState()
      }
      g.press('ArrowRight', false)
      return {retained, title, free, driven, after, switchLock, frame, moved, capacity: sk.measure(),
        records: await sk.finishTransfers(), loads: sk.loads, transferPeak: sk.transferPeak(),
        samples: sk.samples,
        bytes: g.saveBytes(), maxList: g.maxListLength(), contextLost: g.renderer.gl.isContextLost()}
    }, SK_DRIVE_TICKS)
    const passed = sameScripts && sameGraphAndState && sameMedia
      && (!second || (second.jsonExactMatch && second.vmJsonBytes <= COMPACT_SAVE_LIMIT
        && isDeepStrictEqual((await savedProject(second.path)).targets, expected.targets)))
      && !boot.brokenAssets.length && !boot.contextLost && !boot.glError && boot.freshBytes <= COMPACT_SAVE_LIMIT
      && skStockRestart(restart, structure.inventory.cloneBounds[0], structure.inventory.prototype)
    result = {passed, info, boot, sameScripts, sameGraphAndState, sameMedia, restart, second}
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    session.errors.push(phase + ' reopen: ' + message)
    result = {passed: false, info, restart: null}
  } finally {
    await closeSkSession(session, ctx)
  }
  const errors = [...session.errors, ...session.unexpected]
  return {...result, passed: result.passed && !errors.length, errors}
}

export async function runSkSaveReopen(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  const archivePath = resolve(opts.compact!)
  const info = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const structure = await inspectSkArchiveStructure(archivePath, opts, info)
  const session = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  const dir = join(opts.out, 'sk-save-reopen')
  const save = async (phase: string) => {
    const liveHash = await session.page.evaluate(() => {
      const g = (window as any).__msis3
      const json = g.vm.toJSON()
      ;(window as any).__sk.checkState(json)
      return g.digestBytes(new TextEncoder().encode(json))
    })
    const saved = await exportVmSb3(session, join(dir, phase + '.sb3'), 'window.__msis3.vm', ctx)
    if (saved.vmJsonSha256 !== liveHash) throw Error('Changed VM state during ' + phase + ' save')
    return saved
  }
  const code = encodeV2Password({issuer: ZONE_ISSUER_LAUNCH_BASE, lives: 7, emeralds: 0b0101011, score: 123_450})
  const saves: Record<string, ExportedSb3Info> = {}
  const errors: string[] = []
  let boot, loading, movement
  try {
    boot = await bootVmInPage(session, {slots: structure.inventory.slots, simSprite: SK_SIMULATION_SPRITE})
    await installSkPageHelpers(session.page, structure, false)
    saves.fresh = await save('fresh')
    loading = await session.page.evaluate(async () => {
      const g = (window as any).__msis3, sk = (window as any).__sk
      g.vm.greenFlag()
      await g.until(() => {
        g.index()
        return g.v('mode') === 'boot' && g.n('packed byte count') > 0
          && (g.v('level page buffer').length > 0 || g.v('sk_encoded_bytes').length > 0)
      }, 12_000)
      return {capacity: sk.measure(), buffer: g.v('level page buffer').length, bytes: g.v('sk_encoded_bytes').length}
    })
    saves.loading = await save('loading')
    // a typed launch base code leaves non-default registers in both active and stopped saves
    movement = await session.page.evaluate(async (glyphs: number[]) => {
      const g = (window as any).__msis3, sk = (window as any).__sk
      await g.until(() => g.v('mode') === 'title' && g.n('title_ticks') > 0, 12_000)
      await sk.selectCharacter(0)
      await sk.enterCodeGlyphs(glyphs)
      await sk.waitMap(1, 1)
      const free = await sk.waitFreePlay()
      const before = await g.frameDigest()
      g.press('ArrowRight', true)
      await g.until(() => g.n('stage_ticks') >= Number(free.stage_ticks) + 120, 400)
      g.press('ArrowRight', false)
      return {free, after: sk.snap(), before, frame: await g.frameDigest(), capacity: sk.measure(),
        records: await sk.finishTransfers(), loads: sk.loads, transferPeak: sk.transferPeak()}
    }, code.glyphs)
    saves.active = await save('active')
    await session.page.evaluate(() => (window as any).__msis3.vm.stopAll())
    saves.played = await save('played')
  } finally {
    await closeSkSession(session, ctx)
  }
  errors.push(...session.errors, ...session.unexpected)

  const reopened: Record<string, Awaited<ReturnType<typeof verifySkReopen>>> = {}
  for (const [phase, saved] of Object.entries(saves)) {
    ctx?.throwIfAborted()
    reopened[phase] = await verifySkReopen(opts, structure, saved, ctx, phase)
    errors.push(...reopened[phase].errors)
  }
  const checks = {
    archive: structure.passed && !boot.brokenAssets.length && !boot.contextLost && !boot.glError
      && boot.freshBytes <= COMPACT_SAVE_LIMIT,
    moved: Number(movement.after.player_x) > Number(movement.free.player_x) + 80
      && skStockFrames(movement.before, movement.frame),
    opticalTransfer: loading.buffer <= 2048 && loading.bytes <= 199_999 && loading.buffer + loading.bytes > 0,
    retainedProgress: ['active', 'played'].every(phase => {
      if (!reopened[phase].restart) return false
      const {retained, loads} = reopened[phase].restart
      const expected = {lives: Number(movement.after.lives), score: Number(movement.after.score),
        emeralds: Number(movement.after.s3k_emeralds)}
      return skSaveProgress(movement.free, movement.after) && isDeepStrictEqual(loads[0].progress, expected)
        && Number(retained.lives) === expected.lives && Number(retained.score) === expected.score
        && Number(retained.s3k_emeralds) === expected.emeralds
        && finiteNumber(retained.player_x) === finiteNumber(movement.after.player_x)
        && finiteNumber(retained.player_y) === finiteNumber(movement.after.player_y)
    }),
    cleanSaves: ['fresh', 'loading', 'active', 'played'].every(phase => reopened[phase]?.passed),
    cleanBrowser: errors.length === 0,
  }
  const passed = Object.values(checks).every(Boolean)
  return {
    caseId: 'sk-save-reopen', target: 'sk', engine: 'stock', status: passed ? 'passed' : 'failed',
    passed, incomplete: false, durationMs: Date.now() - started,
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, archive: archivePath, archiveSha256: info.sha256,
    errors, checks, evidence: {structure, info, boot, saves, loading, movement, reopened},
  }
}
