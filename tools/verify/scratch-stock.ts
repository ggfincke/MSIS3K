// tools/verify/scratch-stock.ts
// real-browser stock scratch-vm and webgl renderer verification cases for compact and hydrocity archives

import {readFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {join, resolve} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {inflateSync} from 'node:zlib'
import {root} from '../core/toolkit.mjs'
import {toolkit} from '../core/toolkit-root.mjs'
import {projectSonicOnlyTape} from '../gate/gate-policy.mjs'
import {normalizeTape} from '../replay/tape.mjs'
import {bootVmInPage, exportVmSb3, openRuntimeSession} from './scratch-browser.ts'
import {loadReferenceReceipt} from './scratch-campaign.ts'
import {
  COMPACT_ASSET_LIMIT, COMPACT_SAVE_LIMIT, COMPACT_STATE_FIELDS, HYDROCITY_ASSET_LIMIT, HYDROCITY_SAVE_LIMIT,
  HYDROCITY_STATE_FIELDS, inspectArchiveStatic, loadCompactSlots, resolveHydrocityInput, sha256,
  type CampaignEdge, type CaseResult, type CaseRunContext, type CliOptions, type SaveSample,
} from './scratch-types.ts'

const require = createRequire(join(toolkit, 'package.json'))
const JSZip = require('jszip')

// * sheet geometry & 16-colour palette matching scratch_edition/stored.py
const SHEET_WIDTH = 2048
const SHEET_HEIGHT = 1024
const TILE_COLUMNS = 5
const TILE_ROWS = 3
const TILE_WIDTH = 408
const TILE_HEIGHT = 340
const TILE_ROW_BYTES = TILE_WIDTH / 2
const SHEET_BYTES = TILE_COLUMNS * TILE_ROWS * TILE_ROW_BYTES * TILE_HEIGHT
const BLUE_LEVELS = [0, 88, 168, 255] as const
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])

interface OpticalRecordEntry {
  id: number
  start: number
  size: number
  adler: number
}

interface TrustedOpticalSource {
  sheetBank: Buffer
  sheetCount: number
  sheetBankSha256: string
  records: OpticalRecordEntry[]
  directoryValid: boolean
}

interface TransferVerification {
  rangesValid: boolean
  bytesMatch: boolean
  hashMatches: boolean
  requiredRecordsCovered: boolean
  expectedBytes: number
  expectedByteHash: string | null
  spans: [number, number][]
  missingRecords: number[]
}

function adler32(buf: Uint8Array): number {
  let a = 1
  let b = 0
  for (let i = 0; i < buf.length; i++) {
    a = (a + buf[i]) % 65521
    b = (b + a) % 65521
  }
  return ((b << 16) | a) >>> 0
}

// decode one unfiltered 2048x1024 4-bit indexed level data sheet png back to raw tile bytes
function decodeFourbitSheet(png: Buffer): Buffer {
  if (png.length < 8 || !png.subarray(0, 8).equals(PNG_SIGNATURE)) {
    throw new Error('Optical sheet is not a valid PNG')
  }
  let pos = 8
  let sawIhdr = false
  let sawPlte = false
  const idats: Buffer[] = []
  while (pos + 12 <= png.length) {
    const length = png.readUInt32BE(pos)
    const tag = png.toString('ascii', pos + 4, pos + 8)
    const dataStart = pos + 8
    const dataEnd = dataStart + length
    if (dataEnd + 4 > png.length) throw new Error('Truncated PNG chunk in optical sheet: ' + tag)
    if (tag === 'IHDR') {
      if (length !== 13) throw new Error('Invalid IHDR length in optical sheet')
      const width = png.readUInt32BE(dataStart)
      const height = png.readUInt32BE(dataStart + 4)
      const bitDepth = png[dataStart + 8]
      const colorType = png[dataStart + 9]
      const compression = png[dataStart + 10]
      const filter = png[dataStart + 11]
      const interlace = png[dataStart + 12]
      if (
        width !== SHEET_WIDTH || height !== SHEET_HEIGHT || bitDepth !== 4 || colorType !== 3
        || compression !== 0 || filter !== 0 || interlace !== 0
      ) {
        throw new Error(`Unexpected optical sheet IHDR: ${width}x${height} depth=${bitDepth} type=${colorType}`)
      }
      sawIhdr = true
    } else if (tag === 'PLTE') {
      if (length !== 48) throw new Error(`Unexpected optical sheet PLTE length: ${length}`)
      for (let n = 0; n < 16; n++) {
        const r = 255 * ((n >> 3) & 1)
        const g = 255 * ((n >> 2) & 1)
        const b = BLUE_LEVELS[n & 3]
        if (png[dataStart + n * 3] !== r || png[dataStart + n * 3 + 1] !== g || png[dataStart + n * 3 + 2] !== b) {
          throw new Error(`Optical sheet palette mismatch at entry ${n}`)
        }
      }
      sawPlte = true
    } else if (tag === 'IDAT') {
      idats.push(png.subarray(dataStart, dataEnd))
    } else if (tag === 'IEND') {
      break
    }
    pos = dataEnd + 4
  }
  if (!sawIhdr || !sawPlte || !idats.length) {
    throw new Error('Optical sheet PNG missing IHDR, PLTE, or IDAT')
  }
  const raw = inflateSync(Buffer.concat(idats))
  const stride = SHEET_WIDTH / 2 + 1
  if (raw.length !== stride * SHEET_HEIGHT) {
    throw new Error(`Unexpected optical sheet inflated length: ${raw.length}`)
  }
  for (let y = 0; y < SHEET_HEIGHT; y++) {
    if (raw[y * stride] !== 0) throw new Error(`Optical sheet scanline ${y} is filtered`)
  }
  const out = Buffer.allocUnsafe(SHEET_BYTES)
  let writePos = 0
  for (let tileRow = 0; tileRow < TILE_ROWS; tileRow++) {
    for (let tileCol = 0; tileCol < TILE_COLUMNS; tileCol++) {
      const left = 1 + tileCol * TILE_ROW_BYTES
      for (let dy = 0; dy < TILE_HEIGHT; dy++) {
        const row = (tileRow * TILE_HEIGHT + dy) * stride
        raw.copy(out, writePos, row + left, row + left + TILE_ROW_BYTES)
        writePos += TILE_ROW_BYTES
      }
    }
  }
  return out
}

// decode the archive's Level data sheets costumes and validate its Campaign Simulation record directory
async function loadTrustedOpticalSource(archivePath: string): Promise<TrustedOpticalSource> {
  const zip = await JSZip.loadAsync(await readFile(archivePath))
  const projectFile = zip.file('project.json')
  if (!projectFile) throw new Error('Archive missing project.json: ' + archivePath)
  const project = JSON.parse(await projectFile.async('string'))
  const sheetsTarget = (project.targets ?? []).find((t: any) => t.name === 'Level data sheets')
  if (!sheetsTarget || !Array.isArray(sheetsTarget.costumes) || sheetsTarget.costumes.length < 2) {
    throw new Error('Archive missing Level data sheets costumes')
  }
  const decodedSheets: Buffer[] = []
  for (const costume of sheetsTarget.costumes) {
    const entry = zip.file(costume.md5ext)
    if (!entry) throw new Error('Archive missing optical sheet costume: ' + costume.md5ext)
    decodedSheets.push(decodeFourbitSheet(await entry.async('nodebuffer')))
  }
  const sheetBank = Buffer.concat(decodedSheets)

  const simTarget = (project.targets ?? []).find((t: any) => t.name === 'Campaign Simulation')
  const stageTarget = (project.targets ?? []).find((t: any) => t.isStage)
  const listValues = (target: any, name: string): number[] => {
    const found = Object.values<[string, unknown[]]>(target?.lists ?? {}).find(([label]) => label === name)
    if (!found || !Array.isArray(found[1])) throw new Error(`Archive target ${target?.name} missing list ${name}`)
    return found[1].map(Number)
  }
  const starts = listValues(simTarget, 'record start directory')
  const sizes = listValues(simTarget, 'record size directory')
  const adlers = listValues(simTarget, 'record adler directory')
  const packStarts = listValues(stageTarget, 'pack act starts')
  const packSizes = listValues(stageTarget, 'pack act sizes')
  if (starts.length !== sizes.length || starts.length !== adlers.length || starts.length < 53) {
    throw new Error(`Invalid record directory lengths: ${starts.length}/${sizes.length}/${adlers.length}`)
  }

  let directoryValid = packStarts.length === 12 && packSizes.length === 12
  const records: OpticalRecordEntry[] = []
  for (let i = 0; i < starts.length; i++) {
    const rec: OpticalRecordEntry = {id: i + 1, start: starts[i], size: sizes[i], adler: adlers[i] >>> 0}
    records.push(rec)
    if (rec.size > 0) {
      if (rec.start < 0 || rec.start + rec.size > sheetBank.length) {
        directoryValid = false
      } else if (adler32(sheetBank.subarray(rec.start, rec.start + rec.size)) !== rec.adler) {
        directoryValid = false
      }
    }
    if (i < 12 && (packStarts[i] !== rec.start || packSizes[i] !== rec.size)) {
      directoryValid = false
    }
  }
  return {
    sheetBank,
    sheetCount: decodedSheets.length,
    sheetBankSha256: sha256(sheetBank),
    records,
    directoryValid,
  }
}

function coalesceRanges(ranges: [number, number][]): [number, number][] {
  const spans: [number, number][] = []
  for (const [start, length] of ranges) {
    const prev = spans.at(-1)
    if (prev && prev[0] + prev[1] === start) prev[1] += length
    else spans.push([start, length])
  }
  return spans
}

function requiredRecordsForOpticalEntry(
  source: TrustedOpticalSource,
  act: number,
  mode: 'boot' | 'switch' | 'restart',
): OpticalRecordEntry[] {
  // match open shared game archive (51..53), load selected level (act, 13/14) & install active terrain (38+act, 26+act)
  const ids: number[] = []
  if (mode === 'boot' || mode === 'restart') ids.push(51, 52, 53)
  ids.push(act, 38 + act, 26 + act)
  if (act === 1) ids.push(13)
  if (act === 2) ids.push(14)
  return ids
    .map(id => source.records[id - 1])
    .filter((rec): rec is OpticalRecordEntry => Boolean(rec && rec.size > 0))
}

function verifyOpticalTransfer(
  sheetBank: Buffer,
  transfer: {ranges?: unknown, transferBytes?: number, byteHash?: string, numericBytes?: boolean} | null | undefined,
  requiredRecords: OpticalRecordEntry[],
): TransferVerification {
  const rawRanges = transfer?.ranges
  if (!Array.isArray(rawRanges) || rawRanges.length === 0) {
    return {
      rangesValid: false,
      bytesMatch: false,
      hashMatches: false,
      requiredRecordsCovered: false,
      expectedBytes: 0,
      expectedByteHash: null,
      spans: [],
      missingRecords: requiredRecords.map(r => r.id),
    }
  }
  const validRanges: [number, number][] = []
  let rangesValid = true
  for (const pair of rawRanges) {
    if (!Array.isArray(pair) || pair.length !== 2) {
      rangesValid = false
      break
    }
    const start = Number(pair[0])
    const length = Number(pair[1])
    if (!Number.isInteger(start) || !Number.isInteger(length) || start < 0 || length <= 0 || start + length > sheetBank.length) {
      rangesValid = false
      break
    }
    validRanges.push([start, length])
  }
  if (!rangesValid) {
    return {
      rangesValid: false,
      bytesMatch: false,
      hashMatches: false,
      requiredRecordsCovered: false,
      expectedBytes: 0,
      expectedByteHash: null,
      spans: [],
      missingRecords: requiredRecords.map(r => r.id),
    }
  }
  const expectedBuf = Buffer.concat(validRanges.map(([start, length]) => sheetBank.subarray(start, start + length)))
  const expectedBytes = expectedBuf.length
  const expectedByteHash = sha256(expectedBuf)
  const spans = coalesceRanges(validRanges)
  const missingRecords = requiredRecords
    .filter(rec => !spans.some(([s, len]) => s <= rec.start && rec.start + rec.size <= s + len))
    .map(rec => rec.id)
  return {
    rangesValid: true,
    bytesMatch: expectedBytes > 0 && expectedBytes === transfer?.transferBytes && transfer?.numericBytes === true,
    hashMatches: expectedByteHash === transfer?.byteHash,
    requiredRecordsCovered: missingRecords.length === 0,
    expectedBytes,
    expectedByteHash,
    spans,
    missingRecords,
  }
}

function makeSample(
  label: string,
  state: {phase: string, act: number, tick: number, transitionState: number},
  bytes: number,
  limit: number,
): SaveSample {
  return {
    label,
    phase: state.phase,
    act: state.act,
    tick: state.tick,
    transitionState: state.transitionState,
    bytes,
    headroom: limit - bytes,
    withinLimit: bytes <= limit,
  }
}

// the opening moves the player thousands of pixels before the controller is enabled
const ACT1_FIELDS = [...COMPACT_STATE_FIELDS, 's3k_player_hold', 's3k_level_started', 'hurt_active', 's3k_transition_lock']
type Act1State = Record<string, string | number>
type FrameDigest = {sha256: string, nonEmpty: boolean}
interface Act1Move {
  titleState: Act1State
  titleFrame: FrameDigest
  entry: Act1State
  idleStart: Act1State
  start: Act1State
  frameBefore: FrameDigest
  after: Act1State
  frameAfter: FrameDigest
  bytes: number
  contextLost: boolean
}

async function runAct1ControlledMove(page: any, restart = false): Promise<Act1Move> {
  return page.evaluate(async ({fields, restart}: {fields: string[], restart: boolean}) => {
    const g = (window as any).__msis3
    const snap = () => g.readFields(fields)
    if (restart) {
      g.hold([])
      g.vm.stopAll()
      g.resetSeed(7001)
    }
    g.vm.greenFlag()
    await g.until(() => g.v('campaign phase') === 'title', 2000)
    g.index()
    const titleState = snap()
    const titleFrame = await g.frameDigest()
    g.tap('z')
    const playing = () => g.v('campaign phase') === 'play' && g.n('campaign act index') === 1 && g.v('mode') === 'play'
    await g.until(() => playing() && g.n('stage_ticks') >= 2, 3500)
    g.index()
    const entry = snap()

    // the flight ends before the ambush releases input. sample an idle interval after both locks clear
    g.hold([])
    await g.until(() => playing() && g.n('s3k_player_hold') === 0 && g.n('s3k_level_started') > 0
      && g.n('s3k_transition_lock') === 0 && g.n('obj_controlled') === 0 && g.n('grounded') === 1, 3000)
    const idleStart = snap()
    await g.until(() => g.n('stage_ticks') >= Number(idleStart.stage_ticks) + 16, 80)
    const start = snap()
    const frameBefore = await g.frameDigest()
    g.press('ArrowRight', true)
    try {
      await g.until(() => g.n('stage_ticks') >= Number(start.stage_ticks) + 120, 300)
    } finally {
      g.press('ArrowRight', false)
    }
    const after = snap()
    const frameAfter = await g.frameDigest()
    return {
      titleState, titleFrame, entry, idleStart, start, frameBefore, after, frameAfter,
      bytes: g.saveBytes(), contextLost: g.renderer.gl.isContextLost(),
    }
  }, {fields: ACT1_FIELDS, restart})
}

function isControlledAct1Move({entry, idleStart, start, after}: Act1Move) {
  const free = (state: Act1State) => state.mode === 'play' && Number(state['campaign act index']) === 1
    && Number(state.s3k_level_started) > 0 && Number(state.s3k_player_hold) === 0
    && Number(state.s3k_transition_lock) === 0 && Number(state.obj_controlled) === 0
    && Number(state.s3k_dead) === 0 && Number(state.hurt_active) === 0 && Number(state.deaths) === 0
  return Number(entry.s3k_player_hold) === 1 && Number(entry.s3k_level_started) === 0
    && free(start) && free(after) && Number(start.grounded) === 1
    && Number(start.player_x) === Number(idleStart.player_x) && Number(start.ground_speed) === 0 && Number(start.vx) === 0
    && Number(after.player_x) > Number(start.player_x) + 100 && Number(after.camera_x) > Number(start.camera_x) + 50
}

function isCleanAct1Restart(previousAfter: Act1State, {entry, start}: Act1Move) {
  return Number(entry.stage_ticks) <= 10 && Number(entry.player_x) < Number(start.player_x)
    && Number(start.player_x) < Number(previousAfter.player_x)
}

// compact-stock-movement: load in stock browser vm + renderer, move in act 1, green flag restart and move again
export async function runCompactStockMovement(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const archivePath = resolve(opts.compact!)
  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const {slots, manifestUsed} = await loadCompactSlots(archivePath, staticInfo.sha256, opts.manifest)
  ctx?.throwIfAborted()
  const session = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  try {
    const boot = await bootVmInPage(session, {slots})
    const initial = await runAct1ControlledMove(session.page)
    ctx?.throwIfAborted()
    // green flag restart in the same vm must cleanly reset and move again
    const restart = await runAct1ControlledMove(session.page, true)
    const run = {
      titleState: initial.titleState,
      titleFrame: initial.titleFrame,
      playEntry: initial.entry,
      playIdleStart: initial.idleStart,
      playStart: initial.start,
      beforeMoveFrame: initial.frameBefore,
      afterMove: initial.after,
      afterMoveFrame: initial.frameAfter,
      playedBytes: initial.bytes,
      restartEntry: restart.entry,
      restartIdleStart: restart.idleStart,
      restartStart: restart.start,
      restartBeforeFrame: restart.frameBefore,
      restartAfter: restart.after,
      restartAfterFrame: restart.frameAfter,
      postRestartBytes: restart.bytes,
      contextLost: initial.contextLost || restart.contextLost,
    }

    const checks: Record<string, boolean> = {
      staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
      noBrokenAssets: boot.brokenAssets.length === 0,
      noWebGlFault: !boot.contextLost && !boot.glError && !run.contextLost,
      freshUnderLimit: boot.freshBytes <= COMPACT_SAVE_LIMIT,
      playedUnderLimit: run.playedBytes <= COMPACT_SAVE_LIMIT,
      postRestartUnderLimit: run.postRestartBytes <= COMPACT_SAVE_LIMIT,
      titleRendered: run.titleFrame.nonEmpty,
      initialMoved: isControlledAct1Move(initial),
      initialFrameChanged: run.beforeMoveFrame.nonEmpty && run.afterMoveFrame.nonEmpty && run.beforeMoveFrame.sha256 !== run.afterMoveFrame.sha256,
      restartResetCleanly: isCleanAct1Restart(initial.after, restart),
      restartMoved: isControlledAct1Move(restart),
      restartFrameChanged: run.restartBeforeFrame.nonEmpty && run.restartAfterFrame.nonEmpty && run.restartBeforeFrame.sha256 !== run.restartAfterFrame.sha256,
      cleanBrowser: session.errors.length === 0 && session.unexpected.length === 0,
    }
    const passed = Object.values(checks).every(Boolean)
    return {
      caseId: 'compact-stock-movement',
      target: 'compact',
      engine: 'stock',
      status: passed ? 'passed' : 'failed',
      passed,
      incomplete: false,
      durationMs: Date.now() - started,
      saveLimit: COMPACT_SAVE_LIMIT,
      assetLimit: COMPACT_ASSET_LIMIT,
      archive: archivePath,
      archiveSha256: staticInfo.sha256,
      errors: [...session.errors, ...session.unexpected.map(u => 'unexpected request: ' + u)],
      checks,
      evidence: {manifestUsed, staticInfo, boot, run},
    }
  } finally {
    await session.close()
  }
}

// compact-optical-loading: exercise optical sheet reads across all 12 acts and mid-transfer restart recovery
export async function runCompactOpticalLoading(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const archivePath = resolve(opts.compact!)
  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  ctx?.throwIfAborted()
  const opticalSource = await loadTrustedOpticalSource(archivePath)
  const {slots} = await loadCompactSlots(archivePath, staticInfo.sha256, opts.manifest)
  ctx?.throwIfAborted()
  const session = await openRuntimeSession({
    mode: 'stock', archivePath, gl: opts.gl, cpuThrottle: opts.cpuThrottle, ctx,
  })
  try {
    // preserve stock wall-clock scheduler, 500ms WARP_TIME and per-step gl.finish() (scratch-5g/entries.ts)
    const boot = await bootVmInPage(session, {slots, deterministicStep: false, syncGpu: true})
    await session.page.evaluate(() => {
      const g = (window as any).__msis3
      const rt = g.rt
      const renderer = g.renderer
      const target = (name: string, original = true) => rt.targets.find((t: any) => t.isOriginal === original && t.getName() === name)
      const variable = (t: any, name: string) => Object.values<any>(t?.variables ?? {}).find(v => v.name === name)
      const stageVar = (name: string) => variable(rt.getTargetForStage(), name)
      const sim = () => target('Campaign Simulation', false)

      let sheetVisibleDraws = 0
      let batches: {start: number, values: number[]}[] = []
      const origDraw = renderer.draw.bind(renderer)
      renderer.draw = (...args: unknown[]) => {
        if (target('Level data sheets')?.visible) sheetVisibleDraws++
        return origDraw(...args)
      }
      const origCall = rt._primitives.procedures_call
      rt._primitives.procedures_call = function(args: any, util: any) {
        if (args.mutation?.proccode === 'collect level byte batch' && !util.stackFrame.executed) {
          const page = stageVar('level page buffer')?.value ?? []
          const start = Number(stageVar('packed byte start')?.value ?? 0)
          batches.push({start, values: page.slice()})
        }
        return origCall.call(this, args, util)
      }

      const timedStep = () => {
        const t0 = performance.now()
        g.step(false)
        return performance.now() - t0
      }

      const summary = () => ({
        act: Number(stageVar('campaign act index')?.value),
        phase: stageVar('campaign phase')?.value,
        status: variable(sim(), 'level status')?.value,
        ticks: Number(stageVar('stage_ticks')?.value),
        count: Number(stageVar('campaign entry count')?.value),
        hidden: !target('Level data sheets')?.visible,
        batches: batches.length,
        remaining: Number(variable(sim(), 'level transfer remaining')?.value ?? 0),
        threads: rt.threads.length,
      })

      const scan = async (act: number, mode: 'boot' | 'switch' | 'restart') => {
        batches = []
        sheetVisibleDraws = 0
        let midBytes = 0
        let biggestBuffer = 0
        let partial: Record<string, unknown> | null = null
        const t0 = performance.now()
        const stepTimes: number[] = []

        if (mode === 'boot') {
          g.vm.greenFlag()
        } else {
          stageVar('campaign entry request').value = mode === 'restart' ? 2 : act
        }

        if (mode === 'restart') {
          while (batches.length < 2 && stepTimes.length < 240) {
            stepTimes.push(timedStep())
          }
          if (batches.length < 2 || Number(variable(sim(), 'level transfer remaining')?.value ?? 0) <= 0) {
            throw new Error('Could not interrupt active optical transfer: ' + JSON.stringify(summary()))
          }
          const partialRows = batches.flatMap(b => b.values)
          const partialNumeric = partialRows.every((val: unknown) => typeof val === 'number' && Number.isInteger(val) && val >= 0 && val <= 255)
          partial = {
            state: summary(),
            ranges: batches.map(b => [b.start, b.values.length]),
            transferBytes: partialRows.length,
            numericBytes: partialNumeric,
            byteHash: await g.digestBytes(new Uint8Array(partialRows)),
            bytes: g.saveBytes(),
          }
          g.vm.stopAll()
          partial.hiddenAfterStop = !target('Level data sheets')?.visible
          g.vm.greenFlag()
          batches = []
        }

        const prevCount = mode === 'switch' ? summary().count : 0
        const prevFrame = prevCount ? Number(stageVar('campaign frame')?.value ?? 0) : 0
        let done = false
        for (let i = 0; i < 4500 && performance.now() - t0 < 180_000; i++) {
          stepTimes.push(timedStep())
          if (stageVar('campaign phase')?.value === 'title') {
            g.vm.postIOData('keyboard', {key: 'z', isDown: true})
            g.vm.postIOData('keyboard', {key: 'z', isDown: false})
          }
          const bufLen = (stageVar('level page buffer')?.value?.length ?? 0)
            + (stageVar('archive rows')?.value ?? []).reduce((sum: number, row: string) => sum + String(row).length, 0)
          if (bufLen > biggestBuffer) {
            biggestBuffer = bufLen
            midBytes = Math.max(midBytes, g.saveBytes())
          }
          const cur = summary()
          if (cur.phase === 'error' || !rt.threads.length) break
          if (
            cur.phase === 'play'
            && cur.act === act
            && cur.count > prevCount
            && cur.ticks >= 2
            && Number(stageVar('campaign frame')?.value ?? 0) > prevFrame
            && cur.status === 'ready'
            && cur.hidden
            && cur.remaining === 0
          ) {
            const drawing = rt.threads.some((th: any) => {
              if (!th.stack.length || th.status === 4) return false
              const hat = th.target.blocks.getBlock(th.topBlock)
              return /render|stamp|campaign foreground|campaign draw finished/.test(hat?.fields?.BROADCAST_OPTION?.value ?? '')
            })
            if (!drawing) {
              done = true
              break
            }
          }
          if (i % 12 === 11) await g.sleep()
        }

        const rows = batches.flatMap(b => b.values)
        const ranges = batches.map(b => [b.start, b.values.length])
        const postBytes = g.saveBytes()
        const buffersEmpty = !stageVar('level page buffer')?.value?.length
          && !stageVar('archive rows')?.value?.length
          && !variable(sim(), 'level encoded bytes')?.value?.length
        const numericBytes = rows.every((val: unknown) => typeof val === 'number' && Number.isInteger(val) && val >= 0 && val <= 255)
        const byteHash = await g.digestBytes(new Uint8Array(rows))
        const frame = done ? await g.frameDigest() : null
        const maxStepMs = stepTimes.length ? Math.round(Math.max(...stepTimes) * 100) / 100 : 0
        const activeStepMs = Math.round(stepTimes.reduce((sum, ms) => sum + ms, 0) * 100) / 100
        return {
          requestedAct: act,
          mode,
          done,
          ...summary(),
          steps: stepTimes.length,
          maxStepMs,
          activeStepMs,
          elapsedMs: Math.round(performance.now() - t0),
          sheetVisibleDraws,
          midBytes,
          postBytes,
          peakBytes: Math.max(midBytes, postBytes),
          transferBytes: rows.length,
          batchCount: batches.length,
          ranges,
          buffersEmpty,
          numericBytes,
          byteHash,
          frame,
          partial,
        }
      }

      ;(window as any).__optical = {scan}
    })

    const sequence: Array<{act: number, mode: 'boot' | 'switch' | 'restart'}> = [
      {act: 1, mode: 'boot'},
      ...Array.from({length: 11}, (_, i) => ({act: i + 2, mode: 'switch' as const})),
      {act: 1, mode: 'restart'},
    ]
    const entries: any[] = []
    for (const item of sequence) {
      ctx?.throwIfAborted()
      const row = await session.page.evaluate(
        ([act, mode]: [number, 'boot' | 'switch' | 'restart']) => (window as any).__optical.scan(act, mode),
        [item.act, item.mode],
      )
      const required = requiredRecordsForOpticalEntry(opticalSource, item.act, item.mode)
      const verification = verifyOpticalTransfer(opticalSource.sheetBank, row, required)
      let partialVerification: (TransferVerification & {startedAtAct2Geometry: boolean, contiguous: boolean}) | null = null
      if (row.partial) {
        const basePartial = verifyOpticalTransfer(opticalSource.sheetBank, row.partial, [])
        const act2Start = opticalSource.records[1]?.start ?? -1
        const startedAtAct2Geometry = Array.isArray(row.partial.ranges)
          && row.partial.ranges.length >= 2
          && Number(row.partial.ranges[0]?.[0]) === act2Start
        partialVerification = {
          ...basePartial,
          startedAtAct2Geometry,
          contiguous: basePartial.spans.length === 1,
        }
      }
      entries.push({...row, verification, partialVerification})
    }

    const bootEntry = entries[0]
    const restartEntry = entries.at(-1)
    const restartMatchesBoot = Boolean(
      bootEntry
      && restartEntry?.mode === 'restart'
      && restartEntry.transferBytes === bootEntry.transferBytes
      && restartEntry.byteHash === bootEntry.byteHash
      && isDeepStrictEqual(restartEntry.ranges, bootEntry.ranges),
    )
    const partialVerified = Boolean(
      restartEntry?.partialVerification
      && restartEntry.partialVerification.rangesValid
      && restartEntry.partialVerification.bytesMatch
      && restartEntry.partialVerification.hashMatches
      && restartEntry.partialVerification.startedAtAct2Geometry
      && restartEntry.partialVerification.contiguous,
    )
    const allTransfersVerified = entries.every(e =>
      e.verification.rangesValid
      && e.verification.bytesMatch
      && e.verification.hashMatches
      && e.verification.requiredRecordsCovered,
    )

    const peakBytes = Math.max(boot.freshBytes, ...entries.map(e => Math.max(e.peakBytes, e.partial?.bytes ?? 0)))
    const checks: Record<string, boolean> = {
      staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
      noBrokenAssets: boot.brokenAssets.length === 0,
      trustedOpticalSourceValid: opticalSource.directoryValid && opticalSource.sheetCount >= 2,
      allTwelveActsLoaded: entries.filter(e => e.mode !== 'restart').length === 12 && entries.every(e => e.done && e.phase === 'play' && e.status === 'ready'),
      nonzeroOpticalTransfers: entries.every(e => e.transferBytes > 0 && e.numericBytes),
      opticalTransfersMatchSource: allTransfersVerified,
      sheetsAlwaysHidden: entries.every(e => e.sheetVisibleDraws === 0 && e.hidden && (!e.partial || e.partial.hiddenAfterStop === true)),
      buffersClearedAfterLoad: entries.every(e => e.buffersEmpty && e.remaining === 0),
      midAndPostUnderLimit: peakBytes <= COMPACT_SAVE_LIMIT,
      framesRendered: entries.every(e => e.frame?.nonEmpty === true),
      midTransferRestartRecovered: restartEntry?.mode === 'restart'
        && restartEntry.done === true
        && restartEntry.act === 1
        && partialVerified
        && restartMatchesBoot,
      cleanBrowser: session.errors.length === 0 && session.unexpected.length === 0,
    }
    const passed = Object.values(checks).every(Boolean)
    return {
      caseId: 'compact-optical-loading',
      target: 'compact',
      engine: 'stock',
      status: passed ? 'passed' : 'failed',
      passed,
      incomplete: false,
      durationMs: Date.now() - started,
      saveLimit: COMPACT_SAVE_LIMIT,
      assetLimit: COMPACT_ASSET_LIMIT,
      archive: archivePath,
      archiveSha256: staticInfo.sha256,
      errors: [...session.errors, ...session.unexpected.map(u => 'unexpected request: ' + u)],
      checks,
      evidence: {
        boot,
        opticalSource: {
          sheetCount: opticalSource.sheetCount,
          sheetBankBytes: opticalSource.sheetBank.length,
          sheetBankSha256: opticalSource.sheetBankSha256,
          recordCount: opticalSource.records.length,
          directoryValid: opticalSource.directoryValid,
        },
        restartMatchesBoot,
        partialVerified,
        peakBytes,
        headroom: COMPACT_SAVE_LIMIT - peakBytes,
        entries,
      },
    }
  } finally {
    await session.close()
  }
}

// helper: capture all stage scalars and stage list digests (the exact state scratch serializes on save)
async function captureStagePersistence(session: Awaited<ReturnType<typeof openRuntimeSession>>, fields: readonly string[]) {
  return session.page.evaluate(async (fieldNames: readonly string[]) => {
    const g = (window as any).__msis3
    const stage = g.rt.getTargetForStage()
    const encoder = new TextEncoder()
    const scalars: Record<string, unknown> = {}
    for (const v of Object.values<any>(stage.variables)) {
      if (v.type === '') scalars[v.name] = v.value
    }
    const tracked = g.readFields(fieldNames)
    const lists: Record<string, {length: number, sha256: string}> = {}
    for (const v of Object.values<any>(stage.variables)) {
      if (v.type !== 'list') continue
      lists[v.name] = {
        length: v.value.length,
        sha256: await g.digestBytes(encoder.encode(JSON.stringify(v.value))),
      }
    }
    return {bytes: g.saveBytes(), tracked, scalars, lists}
  }, fields)
}

// compact-save-reopen: save fresh and played archives, reopen each in a brand-new clean stock vm, compare state, restart
export async function runCompactSaveReopen(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const archivePath = resolve(opts.compact!)
  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const {slots} = await loadCompactSlots(archivePath, staticInfo.sha256, opts.manifest)
  ctx?.throwIfAborted()
  const caseDir = join(opts.out, 'compact-save-reopen')
  const freshPath = join(caseDir, 'fresh.sb3')
  const playedPath = join(caseDir, 'played.sb3')
  const secondPath = join(caseDir, 'played-second.sb3')
  const errors: string[] = []

  // phase 1: export fresh save and played save from vm 1
  const vm1 = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  let boot1: any
  let freshBefore: any
  let freshExport: any
  let playedMove: Act1Move
  let playedBefore: any
  let playedExport: any
  try {
    boot1 = await bootVmInPage(vm1, {slots})
    freshBefore = await captureStagePersistence(vm1, COMPACT_STATE_FIELDS)
    freshExport = await exportVmSb3(vm1, freshPath, 'window.__msis3.vm', ctx)

    ctx?.throwIfAborted()
    playedMove = await runAct1ControlledMove(vm1.page)
    await vm1.page.evaluate(() => (window as any).__msis3.vm.stopAll())
    playedBefore = await captureStagePersistence(vm1, COMPACT_STATE_FIELDS)
    playedExport = await exportVmSb3(vm1, playedPath, 'window.__msis3.vm', ctx)
    errors.push(...vm1.errors, ...vm1.unexpected.map(u => 'vm1 unexpected: ' + u))
  } finally {
    await vm1.close()
  }

  ctx?.throwIfAborted()
  // phase 2: reopen actual saved fresh.sb3 in a clean stock vm
  const vmFresh = await openRuntimeSession({mode: 'stock', archivePath: freshPath, gl: opts.gl, ctx})
  let freshBoot: any
  let freshAfter: any
  try {
    freshBoot = await bootVmInPage(vmFresh, {slots})
    freshAfter = await captureStagePersistence(vmFresh, COMPACT_STATE_FIELDS)
    errors.push(...vmFresh.errors, ...vmFresh.unexpected.map(u => 'vmFresh unexpected: ' + u))
  } finally {
    await vmFresh.close()
  }

  ctx?.throwIfAborted()
  // phase 3: reopen actual saved played.sb3 in a clean stock vm, compare state, re-save, then green flag restart
  const vmPlayed = await openRuntimeSession({mode: 'stock', archivePath: playedPath, gl: opts.gl, ctx})
  let playedBoot: any
  let playedAfter: any
  let secondExport: any
  let restartCheck: Act1Move
  try {
    playedBoot = await bootVmInPage(vmPlayed, {slots})
    playedAfter = await captureStagePersistence(vmPlayed, COMPACT_STATE_FIELDS)
    secondExport = await exportVmSb3(vmPlayed, secondPath, 'window.__msis3.vm', ctx)

    ctx?.throwIfAborted()
    restartCheck = await runAct1ControlledMove(vmPlayed.page)
    errors.push(...vmPlayed.errors, ...vmPlayed.unexpected.map(u => 'vmPlayed unexpected: ' + u))
  } finally {
    await vmPlayed.close()
  }

  // scratch can return -0 for cos(270). project.json stores either sign of zero as the number 0
  const sameScalar = (a: unknown, b: unknown) => (a === 0 && b === 0) || isDeepStrictEqual(a, b)
  const scalarDiffs = Object.keys(playedBefore.scalars).filter(k => !sameScalar(playedBefore.scalars[k], playedAfter.scalars[k]))
  const listDiffs = Object.keys(playedBefore.lists).filter(k => !isDeepStrictEqual(playedBefore.lists[k], playedAfter.lists[k]))
  const trackedDiffs = Object.keys(playedBefore.tracked).filter(k => !sameScalar(playedBefore.tracked[k], playedAfter.tracked[k]))
  const freshScalarDiffs = Object.keys(freshBefore.scalars).filter(k => !sameScalar(freshBefore.scalars[k], freshAfter.scalars[k]))
  const freshListDiffs = Object.keys(freshBefore.lists).filter(k => !isDeepStrictEqual(freshBefore.lists[k], freshAfter.lists[k]))

  const checks: Record<string, boolean> = {
    staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
    freshSaveUnderLimit: freshExport.vmJsonBytes <= COMPACT_SAVE_LIMIT && freshAfter.bytes <= COMPACT_SAVE_LIMIT && freshExport.jsonExactMatch,
    freshCleanReopenNoBroken: freshBoot.brokenAssets.length === 0 && !freshBoot.contextLost,
    freshStatePreserved: freshScalarDiffs.length === 0 && freshListDiffs.length === 0,
    playedMovedBeforeSave: isControlledAct1Move(playedMove)
      && playedMove.frameBefore.nonEmpty && playedMove.frameAfter.nonEmpty
      && playedMove.frameBefore.sha256 !== playedMove.frameAfter.sha256
      && Number(playedBefore.tracked.player_x) === Number(playedMove.after.player_x)
      && Number(playedBefore.tracked.stage_ticks) === Number(playedMove.after.stage_ticks)
      && !playedMove.contextLost,
    playedSaveUnderLimit: playedExport.vmJsonBytes <= COMPACT_SAVE_LIMIT && playedAfter.bytes <= COMPACT_SAVE_LIMIT && playedExport.jsonExactMatch,
    playedCleanReopenNoBroken: playedBoot.brokenAssets.length === 0 && !playedBoot.contextLost,
    playedScalarsPreserved: scalarDiffs.length === 0 && trackedDiffs.length === 0,
    playedListsPreserved: listDiffs.length === 0,
    secondSaveUnderLimit: secondExport.vmJsonBytes <= COMPACT_SAVE_LIMIT && secondExport.jsonExactMatch,
    reopenedGreenFlagRestartMoved: isCleanAct1Restart(playedAfter.tracked, restartCheck)
      && isControlledAct1Move(restartCheck)
      && restartCheck.frameBefore.nonEmpty && restartCheck.frameAfter.nonEmpty
      && restartCheck.frameBefore.sha256 !== restartCheck.frameAfter.sha256
      && restartCheck.bytes <= COMPACT_SAVE_LIMIT && !restartCheck.contextLost,
    cleanBrowser: errors.length === 0,
  }
  const passed = Object.values(checks).every(Boolean)
  return {
    caseId: 'compact-save-reopen',
    target: 'compact',
    engine: 'stock',
    status: passed ? 'passed' : 'failed',
    passed,
    incomplete: false,
    durationMs: Date.now() - started,
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    archive: archivePath,
    archiveSha256: staticInfo.sha256,
    errors,
    checks,
    evidence: {
      boot1, freshExport, freshBoot, freshScalarDiffs, freshListDiffs,
      playedMove, playedBeforeTracked: playedBefore.tracked, playedAfterTracked: playedAfter.tracked,
      playedExport, playedBoot, secondExport, scalarDiffs, listDiffs, trackedDiffs, restartCheck,
    },
  }
}

// a campaign handoff can start the next act halfway through a two-tick frame. use only the timing from the receipt
async function tallyTicks(path: string, act: number, tape: CampaignEdge[]) {
  const reference = await loadReferenceReceipt(path)
  const edges = reference.applied.filter(row => row[1] === act)
  if (edges.length !== tape.length) throw Error(`Reference input count differs for act ${act}`)
  return edges.map(([, , tick, key, down], i) => {
    const [requested, button, pressed] = tape[i]
    if (key !== button || down !== pressed || (tick !== requested && tick !== requested + 1)) {
      throw Error(`Reference does not match act ${act} input ${i + 1}`)
    }
    return tick
  })
}

// compact-transition-tally: real browser stock vm boss defeat, results tally and act handoff save-size samples
export async function runCompactTransitionTally(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const archivePath = resolve(opts.compact!)
  const keysPath = resolve(opts.campaignKeys!)
  const act = opts.transitionAct
  if (act < 1 || act > 11 || act === 1 || act === 9) {
    // acts 1 and 9 share segments with 2 and 10; act 12 has no next-act handoff
    throw new Error('Choose a standalone-segment --transition-act in {3,4,5,6,7,8,11}, default 7')
  }
  const segmentIndex = act <= 2 ? 0 : act <= 9 ? act - 2 : act - 3
  const keysData = JSON.parse(await readFile(keysPath, 'utf8'))
  const tape: CampaignEdge[] = keysData.keys?.[segmentIndex]
  if (!Array.isArray(tape) || !tape.length) {
    throw new Error(`Missing segment ${segmentIndex} for act ${act} in ${keysPath}`)
  }
  const ticks = opts.campaignReference ? await tallyTicks(opts.campaignReference, act, tape) : null

  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit: COMPACT_SAVE_LIMIT, assetLimit: COMPACT_ASSET_LIMIT, strictAssetLt: true,
  })
  const {slots} = await loadCompactSlots(archivePath, staticInfo.sha256, opts.manifest)
  ctx?.throwIfAborted()
  const session = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  try {
    // recorded key-tape replay requires deterministic one-pass stepping while keeping per-step gl.finish()
    const boot = await bootVmInPage(session, {slots, deterministicStep: true, syncGpu: true})
    await session.page.exposeFunction('tallyProgress', (message: string) => console.error(message))
    const run = await session.page.evaluate(async (cfg: {
      act: number, tape: CampaignEdge[], ticks: number[] | null, limit: number
    }) => {
      const g = (window as any).__msis3
      const samples: SaveSample[] = []
      const record = (label: string) => {
        const bytes = g.saveBytes()
        samples.push({
          label,
          phase: String(g.v('campaign phase')),
          act: g.n('campaign act index'),
          tick: g.n('stage_ticks'),
          transitionState: g.n('s3k_transition_state'),
          bytes,
          headroom: cfg.limit - bytes,
          withinLimit: bytes <= cfg.limit,
        })
      }

      record('fresh')
      g.vm.greenFlag()
      await g.until(() => g.v('campaign phase') === 'title', 2000)
      g.index()
      await g.enterAct(cfg.act)
      record('act-' + cfg.act + '-enter-play')

      let cursor = 0
      let prevPhase = String(g.v('campaign phase'))
      let prevTransition = g.n('s3k_transition_state')
      let prevBossDefeated = g.n('obj_boss_defeated')
      let bossDefeated = false
      let tallyObserved = false
      let transitionObserved = false
      let nextActReached = false
      let cause = 'timeout'
      const lastEdgeTick = cfg.tape.at(-1)![0]
      const applied: number[] = []
      const pressDue = (tick: number) => {
        while (cursor < cfg.tape.length && (cfg.ticks?.[cursor] ?? cfg.tape[cursor][0]) <= tick) {
          const [, key, down] = cfg.tape[cursor++]
          applied.push(tick)
          g.press(key, down)
        }
      }

      // the menu starts on even ticks. deliver mid-frame input at the game's own keyboard poll
      const keyboard = g.vm.runtime.ioDevices.keyboard
      const readKey = keyboard.getKeyIsDown
      if (cfg.ticks) {
        keyboard.getKeyIsDown = function (key: string) {
          if (cursor < cfg.tape.length && g.n('campaign act index') === cfg.act && g.v('campaign phase') === 'play') {
            pressDue(g.n('stage_ticks'))
          }
          return readKey.call(this, key)
        }
      }

      for (let frame = 0; frame < 9000; frame++) {
        const curAct = g.n('campaign act index')
        const phase = String(g.v('campaign phase'))
        const tick = g.n('stage_ticks')
        const trans = g.n('s3k_transition_state')
        const defeated = g.n('obj_boss_defeated')

        if (frame % 240 === 0 || phase !== prevPhase || trans !== prevTransition || defeated > prevBossDefeated) {
          await (window as any).tallyProgress(
            `Tally frame ${frame} act ${curAct} ${phase} tick ${tick} inputs ${cursor}/${cfg.tape.length} boss ${defeated} transition ${trans}`,
          )
        }
        if (phase !== prevPhase) {
          if (phase === 'enter') transitionObserved = true
          record(`phase-${prevPhase}-to-${phase}-act${curAct}`)
          prevPhase = phase
        }
        if (trans !== prevTransition) {
          if (trans > 0) tallyObserved = true
          record(`transition-state-${trans}-act${curAct}`)
          prevTransition = trans
        }
        if (defeated > prevBossDefeated) {
          bossDefeated = true
          record(`boss-defeated-act${curAct}`)
        }
        prevBossDefeated = defeated

        if (phase === 'play' && curAct === cfg.act + 1 && tick >= 2) {
          nextActReached = true
          record('act-' + (cfg.act + 1) + '-play')
          cause = 'handoff'
          break
        }
        if (phase === 'play' && curAct === cfg.act) {
          if (g.n('deaths') || g.n('s3k_dead')) {
            cause = 'death'
            break
          }
          pressDue(tick)
          if (tick > lastEdgeTick + 3900) {
            cause = 'tape-exhausted'
            break
          }
        }
        if (frame > 0 && frame % 240 === 0) record(`busy-frame-${frame}`)
        if (phase === 'enter' && frame % 8 === 0) record(`optical-enter-${frame}`)
        g.step()
        if (frame % 25 === 24) await g.sleep()
      }
      keyboard.getKeyIsDown = readKey
      g.hold([])
      const frameDigest = await g.frameDigest()
      const peak = samples.reduce((best, cur) => (cur.bytes > best.bytes ? cur : best), samples[0])
      return {
        cause, applied, bossDefeated, tallyObserved, transitionObserved, nextActReached,
        deaths: g.n('deaths'), score: g.n('score'), finalAct: g.n('campaign act index'),
        finalPhase: String(g.v('campaign phase')), sampleCount: samples.length, peak, samples, frameDigest,
      }
    }, {act, tape, ticks, limit: COMPACT_SAVE_LIMIT})

    const checks: Record<string, boolean> = {
      staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
      noBrokenAssets: boot.brokenAssets.length === 0,
      bossDefeated: run.bossDefeated,
      inputsApplied: run.applied.length === tape.length && (!ticks || isDeepStrictEqual(run.applied, ticks)),
      tallyObserved: run.tallyObserved,
      transitionObserved: run.transitionObserved,
      nextActReached: run.nextActReached && run.cause === 'handoff' && run.deaths === 0,
      allSamplesUnderLimit: run.samples.length > 0 && run.samples.every((s: SaveSample) => s.withinLimit),
      renderedFrame: run.frameDigest.nonEmpty,
      cleanBrowser: session.errors.length === 0 && session.unexpected.length === 0,
    }
    const incomplete = !run.nextActReached || !run.tallyObserved || !run.transitionObserved
    const passed = !incomplete && Object.values(checks).every(Boolean)
    return {
      caseId: 'compact-transition-tally',
      target: 'compact',
      engine: 'stock',
      status: passed ? 'passed' : incomplete ? 'incomplete' : 'failed',
      passed,
      incomplete,
      durationMs: Date.now() - started,
      saveLimit: COMPACT_SAVE_LIMIT,
      assetLimit: COMPACT_ASSET_LIMIT,
      archive: archivePath,
      archiveSha256: staticInfo.sha256,
      errors: [...session.errors, ...session.unexpected.map(u => 'unexpected request: ' + u)],
      checks,
      evidence: {act, segmentIndex, keysPath, reference: opts.campaignReference, boot, ...run},
    }
  } finally {
    await session.close()
  }
}

// hydrocity-stock-cover: real browser stock vm cover hide/restore, 5,242,880 cap, act1-boss-skip tally/transition, clean reopen & restart
export async function runHydrocityStockCover(opts: CliOptions, ctx?: CaseRunContext): Promise<CaseResult> {
  const started = Date.now()
  ctx?.throwIfAborted()
  const resolvedInput = await resolveHydrocityInput(opts.hydrocity!)
  const archivePath = resolvedInput.archivePath
  const staticInfo = await inspectArchiveStatic(archivePath, {
    saveLimit: HYDROCITY_SAVE_LIMIT, assetLimit: HYDROCITY_ASSET_LIMIT, strictAssetLt: false,
  })
  const rawTape = JSON.parse(await readFile(join(root, 'zones/hydrocity/tapes/act1-boss-skip.json'), 'utf8'))
  const tape = normalizeTape(projectSonicOnlyTape(rawTape, 'act1-boss-skip').tape)
  const caseDir = join(opts.out, 'hydrocity-stock-cover')
  const playedPath = join(caseDir, 'played.sb3')
  const errors: string[] = []
  ctx?.throwIfAborted()

  // phase 1: load standalone archive, verify cover visible, green flag hides cover, movement, tally/transition tape, restore cover & export
  const vm1 = await openRuntimeSession({mode: 'stock', archivePath, gl: opts.gl, ctx})
  let boot1: any
  let coverRun: any
  let preSave: any
  let playedExport: any
  try {
    // act1-boss-skip steps lockstep 2 ticks per call, so phase 1 opts into deterministic stepping with gl.finish()
    boot1 = await bootVmInPage(vm1, {deterministicStep: true, syncGpu: true})
    coverRun = await vm1.page.evaluate(async (cfg: {tape: any, fields: readonly string[], limit: number}) => {
      const g = (window as any).__msis3
      const rt = g.rt
      const stage = rt.getTargetForStage()
      const cover = rt.targets.find((t: any) => t.getName() === 'Thumbnail')
      const coverInitial = cover ? {
        exists: true, visible: Boolean(cover.visible), costume: cover.getCostumes()[0]?.name ?? '',
      } : {exists: false, visible: false, costume: ''}
      const initialFrame = await g.frameDigest()
      const samples: SaveSample[] = []
      const record = (label: string) => {
        const bytes = g.saveBytes()
        samples.push({
          label,
          phase: String(g.v('mode')),
          act: g.n('s3k_act'),
          tick: g.n('stage_ticks'),
          transitionState: g.n('s3k_transition_state'),
          bytes,
          headroom: cfg.limit - bytes,
          withinLimit: bytes <= cfg.limit,
        })
      }
      record('fresh')

      // green flag must hide Thumbnail cover and allow real movement in act 1
      g.vm.greenFlag()
      for (let i = 0; i < 6; i++) g.step(false)
      const coverAfterFlag = Boolean(cover?.visible)
      g.press('z', true)
      for (let i = 0; i < 3; i++) g.step(false)
      g.press('z', false)
      await g.until(() => g.v('mode') === 'play' && g.n('s3k_act') === 1 && g.n('stage_ticks') >= 2, 1200)
      const moveStart = g.readFields(cfg.fields)
      const moveFrameBefore = await g.frameDigest()
      g.press('ArrowRight', true)
      for (let i = 0; i < 90; i++) {
        g.step(false)
        if (i % 20 === 19) await g.sleep()
      }
      g.press('ArrowRight', false)
      const moveAfter = g.readFields(cfg.fields)
      const moveFrameAfter = await g.frameDigest()
      record('opening-move')

      // replay act1-boss-skip tape from tick 1 (zero pre-steps after greenFlag, matching verify-hydrocity-save.ts)
      g.hold([])
      g.vm.stopAll()
      g.resetSeed(7001)
      g.vm.greenFlag()

      const applyEvent = (ev: any) => {
        if (ev.pad) return
        if (ev.key) {
          g.vm.postIOData('keyboard', {key: ev.key, isDown: ev.down})
          return
        }
        if (ev.set) {
          for (const [name, val] of Object.entries(ev.set)) {
            const variable = Object.values<any>(stage.variables).find(c => c.name === name && c.type === '')
            if (!variable) throw new Error('Tape sets unknown Hydrocity variable ' + name)
            variable.value = val
          }
        }
      }

      const actsPlayed = new Set<number>()
      let bossDefeated = false
      let tallyObserved = false
      let prevTransition = 0
      let prevAct = g.n('s3k_act')
      for (let tick = 1; tick <= cfg.tape.ticks; tick += 2) {
        for (const t of [tick, tick + 1]) {
          for (const ev of cfg.tape.events[t] ?? []) applyEvent(ev)
        }
        g.step(false)
        const act = g.n('s3k_act')
        const trans = g.n('s3k_transition_state')
        if (g.v('mode') === 'play') actsPlayed.add(act)
        if (!bossDefeated && g.n('obj_boss_defeated') > 0) {
          bossDefeated = true
          record('act1-boss-defeat')
        }
        if (trans !== prevTransition) {
          if (trans > 0) tallyObserved = true
          record('tally-state-' + trans)
          prevTransition = trans
        }
        if (act !== prevAct) {
          record('act-switch-' + prevAct + '-to-' + act)
          prevAct = act
        }
        if (tick % 400 === 1) await g.sleep()
      }
      g.hold([])
      const tapeEnd = g.readFields(cfg.fields)
      const coverDuringPlay = Boolean(cover?.visible)
      record('act1-boss-skip-end')

      // stop play and run Thumbnail's loose looks_show stack to restore cover before saving
      g.vm.stopAll()
      const showId = cover?.blocks.getScripts().find((id: string) => cover.blocks.getBlock(id)?.opcode === 'looks_show')
      if (!showId) throw new Error('Thumbnail sprite missing loose looks_show cover script')
      rt._pushThread(showId, cover, {stackClick: true})
      rt._step()
      const coverRestored = Boolean(cover?.visible)
      record('covered-played-save')
      const peak = samples.reduce((best, cur) => (cur.bytes > best.bytes ? cur : best), samples[0])
      return {
        coverInitial, initialFrame, coverAfterFlag, moveStart, moveFrameBefore, moveAfter, moveFrameAfter,
        actsPlayed: [...actsPlayed], bossDefeated, tallyObserved, tapeEnd, coverDuringPlay, coverRestored,
        peak, samples, contextLost: g.renderer.gl.isContextLost(),
      }
    }, {tape, fields: HYDROCITY_STATE_FIELDS, limit: HYDROCITY_SAVE_LIMIT})

    preSave = await captureStagePersistence(vm1, HYDROCITY_STATE_FIELDS)
    playedExport = await exportVmSb3(vm1, playedPath, 'window.__msis3.vm', ctx)
    errors.push(...vm1.errors, ...vm1.unexpected.map(u => 'vm1 unexpected: ' + u))
  } finally {
    await vm1.close()
  }

  ctx?.throwIfAborted()
  // phase 2: reopen actual saved played.sb3 in a clean stock vm, verify cover + persisted state, then green flag restart
  const vm2 = await openRuntimeSession({mode: 'stock', archivePath: playedPath, gl: opts.gl, ctx})
  let boot2: any
  let postReopen: any
  let reopenCheck: any
  try {
    boot2 = await bootVmInPage(vm2)
    postReopen = await captureStagePersistence(vm2, HYDROCITY_STATE_FIELDS)
    reopenCheck = await vm2.page.evaluate(async (fields: readonly string[]) => {
      const g = (window as any).__msis3
      const cover = g.rt.targets.find((t: any) => t.getName() === 'Thumbnail')
      const coverOnReopen = cover ? {
        exists: true, visible: Boolean(cover.visible), costume: cover.getCostumes()[0]?.name ?? '',
      } : {exists: false, visible: false, costume: ''}
      const reopenedBytes = g.saveBytes()
      const frameCovered = await g.frameDigest()

      // green flag restart in the clean reopened vm must hide cover and allow fresh movement
      g.vm.greenFlag()
      for (let i = 0; i < 6; i++) g.step(false)
      const coverAfterRestartFlag = Boolean(cover?.visible)
      g.press('z', true)
      for (let i = 0; i < 3; i++) g.step(false)
      g.press('z', false)
      await g.until(() => g.v('mode') === 'play' && g.n('s3k_act') === 1 && g.n('stage_ticks') >= 2, 1200)
      const restartStart = g.readFields(fields)
      const restartFrameBefore = await g.frameDigest()
      g.press('ArrowRight', true)
      for (let i = 0; i < 90; i++) {
        g.step(false)
        if (i % 20 === 19) await g.sleep()
      }
      g.press('ArrowRight', false)
      const restartAfter = g.readFields(fields)
      const restartFrameAfter = await g.frameDigest()
      return {
        coverOnReopen, reopenedBytes, frameCovered, coverAfterRestartFlag,
        restartStart, restartAfter, restartFrameBefore, restartFrameAfter,
        postRestartBytes: g.saveBytes(), contextLost: g.renderer.gl.isContextLost(),
      }
    }, HYDROCITY_STATE_FIELDS)
    errors.push(...vm2.errors, ...vm2.unexpected.map(u => 'vm2 unexpected: ' + u))
  } finally {
    await vm2.close()
  }

  const persistedKeys = ['s3k_act', 'mode', 'score', 'lives', 'deaths', 'rings', 'player_x', 'player_y', 'stage_ticks']
  const persistedDiffs = persistedKeys.filter(k => !isDeepStrictEqual(preSave.tracked[k], postReopen.tracked[k]))
  const checks: Record<string, boolean> = {
    staticWithinLimits: staticInfo.withinSaveLimit && staticInfo.withinAssetLimit && staticInfo.withinListLimit && !staticInfo.extensionProblems.length,
    noBrokenAssets: boot1.brokenAssets.length === 0 && boot2.brokenAssets.length === 0,
    coverVisibleOnLoad: coverRun.coverInitial.exists && coverRun.coverInitial.visible && coverRun.coverInitial.costume === 'Hydrocity cover' && coverRun.initialFrame.nonEmpty,
    coverHidesOnGreenFlag: coverRun.coverAfterFlag === false && coverRun.coverDuringPlay === false,
    openingMoved: Number(coverRun.moveAfter.player_x) > Number(coverRun.moveStart.player_x) + 60
      && coverRun.moveFrameBefore.nonEmpty && coverRun.moveFrameAfter.nonEmpty
      && coverRun.moveFrameBefore.sha256 !== coverRun.moveFrameAfter.sha256,
    tallyAndActTransitionObserved: coverRun.bossDefeated && coverRun.tallyObserved
      && isDeepStrictEqual(coverRun.actsPlayed, [1, 2])
      && Number(coverRun.tapeEnd.s3k_act) === 2 && coverRun.tapeEnd.mode === 'play'
      && Number(coverRun.tapeEnd.deaths) === 0 && Number(coverRun.tapeEnd.score) >= 50000 && Number(coverRun.tapeEnd.lives) >= 4,
    coverRestoredBeforeSave: coverRun.coverRestored === true,
    allSamplesUnderHydrocityLimit: coverRun.samples.every((s: SaveSample) => s.withinLimit)
      && playedExport.vmJsonBytes <= HYDROCITY_SAVE_LIMIT && playedExport.jsonExactMatch
      && reopenCheck.reopenedBytes <= HYDROCITY_SAVE_LIMIT && reopenCheck.postRestartBytes <= HYDROCITY_SAVE_LIMIT,
    reopenedCoverVisible: reopenCheck.coverOnReopen.exists && reopenCheck.coverOnReopen.visible
      && reopenCheck.coverOnReopen.costume === 'Hydrocity cover' && reopenCheck.frameCovered.nonEmpty,
    persistedStateMatched: persistedDiffs.length === 0,
    reopenedGreenFlagRestartMoved: reopenCheck.coverAfterRestartFlag === false
      && Number(reopenCheck.restartAfter.player_x) > Number(reopenCheck.restartStart.player_x) + 60
      && reopenCheck.restartFrameBefore.nonEmpty && reopenCheck.restartFrameAfter.nonEmpty
      && reopenCheck.restartFrameBefore.sha256 !== reopenCheck.restartFrameAfter.sha256,
    noWebGlFault: !boot1.contextLost && !boot2.contextLost && !coverRun.contextLost && !reopenCheck.contextLost,
    cleanBrowser: errors.length === 0,
  }
  const passed = Object.values(checks).every(Boolean)
  return {
    caseId: 'hydrocity-stock-cover',
    target: 'hydrocity',
    engine: 'stock',
    status: passed ? 'passed' : 'failed',
    passed,
    incomplete: false,
    durationMs: Date.now() - started,
    saveLimit: HYDROCITY_SAVE_LIMIT,
    assetLimit: HYDROCITY_ASSET_LIMIT,
    archive: archivePath,
    archiveSha256: staticInfo.sha256,
    errors,
    checks,
    evidence: {
      releaseJsonPath: resolvedInput.releaseJsonPath,
      staticInfo, boot1, coverRun, playedExport, boot2,
      preSaveTracked: preSave.tracked, postReopenTracked: postReopen.tracked,
      persistedDiffs, reopenCheck,
    },
  }
}
