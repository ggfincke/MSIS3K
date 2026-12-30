// tools/replay/sk-replay.ts
// bound replay to the full campaign's lock-on maps, individual lock-on archives or the direct launch base exit

import {mapForStage, stageForMap, zones} from '../../web/maps.ts'
import {fnv1a, restore} from './observe-core.mjs'
import type {TapeInput} from './web-parity-browser.ts'

export const SK_EVIDENCE_VERSION = 3 as const
export const SK_PARITY_FIELDS = `mode pending_load s3k_zone_act s3k_zone_carry s3k_act s3k_map_pending s3k_character
s3k_emeralds s3k_dead s3k_over obj_boss_controlled s3k_super_chord s3k_super_active`.split(/\s+/)
export const SK_RATES = [50, 75, 144] as const
const HEX64 = /^[0-9a-f]{64}$/
// final boss setup and the last live ending state before lbz_leave_final_arena
const EXITS = new Map([
  ['multi/lbz2-ending-into-mhz1', {character: 1, phase: 7, ending: 9}],
  ['multi/lbz2-glide-into-mhz1-knuckles', {character: 3, phase: 30, ending: 21}],
])
export const SK_HANDOFFS = [...EXITS.keys()]
export const SK_FIRST = zones.findIndex(zone => zone.id === 'mushroom-hill') + 1
export const SK_ZONES = zones.slice(SK_FIRST - 1).map(zone => zone.id)
export const SK_STANDALONE_END = /^mushroom-hill\/end-boss-to-code-(duo|sonic|tails|knuckles)$/
const COMBINED_ONLY = /^(mushroom-hill\/(act2-into-fbz1-(duo|sonic|tails|knuckles)|campaign-(duo|sonic|tails|knuckles)-(complete|incomplete))|death-egg\/(ending-(duo|sonic)-complete|wrap-retry))$/

function checkArchive(id: string, campaign: boolean) {
  if (campaign ? SK_STANDALONE_END.test(id) : COMBINED_ONLY.test(id)) throw Error('Wrong archive for ' + id)
}

export interface SkRoute {
  id: string
  // stage positions here always refer to the full campaign, even in standalone evidence
  zone: number
  campaign: boolean
}

export function skTapeId(id: string): boolean {
  const [zone, name, extra] = id.split('/')
  return SK_HANDOFFS.includes(id) || (extra === undefined && SK_ZONES.includes(zone) &&
    !!name && name !== 'gate' && /^[a-z0-9][a-z0-9-]*$/.test(name))
}

export function assertSkMap(zone: number, act: number, handoff = false): void {
  if (handoff && zone === SK_FIRST - 1 && act === 2) return
  if (!Number.isSafeInteger(zone) || zone < SK_FIRST || !zones[zone - 1]?.maps.some(map => map.act === act)) {
    throw Error('Outside lock-on replay scope at campaign map ' + zone + '/' + act)
  }
}

export function skEntryMap(zone: number, choice: number, character: number): number {
  assertSkMap(zone, choice)
  if (choice === 3) throw Error('Private arena cannot be selected as a replay entry')
  const entry = zones[zone - 1]
  if (!entry.requiredEmeralds) return mapForStage(stageForMap(zone, choice), character)
  if (!entry.maps[0].modes.includes(character)) throw Error('Unavailable chase character')
  return 1
}

export function skInitialMap(zone: number, tape: TapeInput): number {
  const preset = Object.assign({}, ...(tape.events[1] ?? []).map(event => event.set))
  const choice = Number(preset.s3k_act_request ?? 1)
  if (zone === SK_FIRST - 1) return choice
  const character = Number(preset.s3k_character ?? 0)
  // death egg and doomsday can show the title before the character qualifies to start
  if (skGated(zone) && choice !== 3 && [0, 1, 2, 3].includes(character)) {
    assertSkMap(zone, choice)
    return choice
  }
  return skEntryMap(zone, choice, character)
}

const FORBIDDEN_WRITES = new Set([
  'mode', 'options_return', 'pending_load',
  's3k_zone_act', 's3k_zone_pick', 's3k_zone_carry', 's3k_act', 'lbz_final_end', 'mode_at_tick', 'confirm_edge',
  'menu_right_prev', 'menu_start_prev', 'hfr_tick', 'hfr_frame', 'hfr_frame_ticks', 's3k_act_clones',
])
// wait ticks are always > 1, so s3k_zone_index cannot be written there either
const FORBIDDEN_WAIT_WRITES = new Set(['s3k_zone_index', 's3k_character', ...FORBIDDEN_WRITES])

// call after normalizeTape and the combined archive's receipt preset, before green flag
export function skRoute(id: string, input: TapeInput, archiveZone = 'multi'): SkRoute {
  if (!skTapeId(id)) throw Error('Outside lock-on replay scope: ' + id)
  const [owner] = id.split('/')
  const handoff = EXITS.get(id)
  const zone = handoff ? SK_FIRST - 1 : zones.findIndex(entry => entry.id === owner) + 1
  const campaign = archiveZone === 'multi'
  checkArchive(id, campaign)
  if (!campaign && archiveZone !== owner) throw Error('Replay archive and tape zone differ')
  let preset = false, act = 1, exit = false, character = false
  for (const [tick, events] of Object.entries(input.events)) for (const {set} of events) {
    if (!set) continue
    if (Object.hasOwn(set, 's3k_zone_index')) {
      if (!campaign || tick !== '1' || Number(set.s3k_zone_index) !== zone) throw Error('Invalid campaign preset')
      preset = true
    }
    if (Object.hasOwn(set, 's3k_act_request')) {
      act = Number(set.s3k_act_request)
      if (handoff && (tick !== '1' || act !== 2)) throw Error('Expected direct Launch Base Act 2 exit')
      assertSkMap(zone, act, !!handoff)
      if (act === 3) throw Error('Private arena cannot be requested as a starting act')
    }
    if (handoff && Object.hasOwn(set, 's3k_character')) {
      if (tick !== '1' || Number(set.s3k_character) !== handoff.character) throw Error('Wrong Launch Base character')
      character = true
    }
    if (handoff && Object.hasOwn(set, 'lbz_final_phase')) {
      if (Number(set.lbz_final_phase) !== handoff.phase) throw Error('Wrong Launch Base final phase')
      exit = true
    }
    for (const name of Object.keys(set)) {
      if ((tick === '1' ? FORBIDDEN_WRITES : FORBIDDEN_WAIT_WRITES).has(name)) {
        throw Error('Replay cannot write ' + name)
      }
      if (!campaign && archiveZone !== 'doomsday' && /^(ddz_|s3k_ddz_)/.test(name)) {
        throw Error('Standalone archive cannot write ' + name)
      }
    }
  }
  if (input.physical !== undefined) {
    if (typeof input.physical !== 'object' || input.physical === null || Array.isArray(input.physical)) {
      throw Error('Invalid physical input map')
    }
    for (const [step, events] of Object.entries(input.physical)) {
      if (!/^[1-9]\d*$/.test(step) || !Array.isArray(events) ||
          events.some(event => !event || typeof event !== 'object' || Object.hasOwn(event, 'set'))) {
        throw Error('Physical input takes only key and pad events indexed by VM step')
      }
    }
  }
  if (campaign && !preset) throw Error('Scoped campaign tape needs its zone preset on tick 1')
  if (handoff && (act !== 2 || !character || !exit)) throw Error('Missing direct Launch Base exit setup')
  return {id, zone, campaign}
}

export type SkState = Record<string, number | string | boolean>
export interface SkSample {
  sample: number
  step: number
  frame: number
  kind: 'frame' | 'reset'
  physical: SkState
  resolved: SkState
}

interface Position {
  tick: number
  step: number
  frame: number
  slot: number
  due: number
}

export interface SkTick extends Position {
  sample: number
  tapeTick: number
  paidStep?: number
  // the observed s3k_act write after clock_tick, including commits on the very last step
  commit?: {step: number, act: number | string}
  // exactJson of observed expected fields at mid-frame slot payment, before the next tick's events
  slotValues?: string
  // compact traces omit the menu keys. multiple shortcuts can reset controls in the same tick
  menuReads?: number
  before: SkState
  after: SkState
  post?: {number: number, x: number, y: number}
  spawn?: {x: number, y: number}
}

export interface SkTransfer extends Position {
  fromZone: number
  fromAct: number
  zone: number
  act: number
  cappedAt?: number
  resetStep?: number
}

export function internalMapChange({before, after}: SkTick): boolean {
  return ['play', 'pause', 'clear'].includes(String(before.mode)) &&
    Number(before.s3k_zone_index) === Number(after.s3k_zone_index) && Number(before.s3k_act) !== Number(after.s3k_act)
}

interface Checkpoint {
  zone: number
  act: number
  number: number
  x: number
  y: number
  advanced: number
  death: number | null
  respawn: number | null
  starPost: boolean
}

export interface SkStop {
  tapeTick: number
  tick: number
  frame: number
  sample: number
  transfers: number
  zone: number | string
  act: number | string
  mode: string
  carry?: number | string
  hfrFrame?: number | string
  hfrTick?: number | string
  hfrFrameTicks?: number | string
  fingerprint: number
}

export interface SkExpectedIdentities {
  archiveSha256?: string
  // only standalone comparisons of older traces can infer missing polls
  allowLegacyMenuReads?: boolean
  tapeSha256?: string
  inputSha256?: string | null
  events?: TapeInput['events']
  tapeTicks?: number
  // names every scalar the run showed. its values can be the live ones, so only the names count
  initialVars?: Record<string, unknown>
}

export interface SkSlotCheckOptions {
  step?: number
  localFrame?: number
  localPaid?: number
  previousState?: Record<string, unknown>
  initialFlags?: SkState
  // the next tick's first snapshot, taken after any tape write for that tick
  nextFlags?: SkState
  events?: TapeInput['events']
  tapeTicks?: number
}

export interface SkEvidence {
  version: 1 | 2 | 3
  stop?: SkStop
  archiveSha256: string
  tapeSha256: string
  inputSha256?: string
  route: SkRoute
  refresh: number
  steps: number
  frames: Array<{frame: number, step: number, due: number, zone: number, cappedAt?: number, capStep?: number}>
  ticks: SkTick[]
  samples: SkSample[]
  transfers: SkTransfer[]
  checkpoints: Checkpoint[]
}

// catch same-length splices across sections, identities and live terminal state
export function skFingerprint({
  archiveSha256, tapeSha256, inputSha256, route, refresh, steps, stop, frames, samples, ticks, transfers,
}: SkEvidence): number {
  const terminal = stop ? [
    stop.tapeTick, stop.zone, stop.act, stop.mode,
    stop.carry ?? null, stop.hfrFrame ?? null, stop.hfrTick ?? null, stop.hfrFrameTicks ?? null,
  ] : null
  let hash = fnv1a(JSON.stringify([
    archiveSha256, tapeSha256, inputSha256 ?? null, route, refresh, steps, terminal,
  ]))
  for (const rows of [frames, samples, ticks, transfers]) {
    hash = fnv1a('|' + rows.length, hash)
    for (const row of rows) hash = fnv1a(JSON.stringify(row), hash)
  }
  return hash
}

// physics_reset snaps to the floor after copying the spawn. compare that copy, before contact can move it
export function skCheckpoints(ticks: SkTick[]): Checkpoint[] {
  const results: Checkpoint[] = []
  let active: Checkpoint | undefined
  for (const {before, after, tick, post, spawn} of ticks) {
    const zone = Number(after.s3k_zone_index), act = Number(after.s3k_act)
    const number = Number(after.obj_checkpoint_number), x = Number(after.checkpoint_x), y = Number(after.checkpoint_y)
    if (active && (zone !== active.zone || number !== active.number || x !== active.x || y !== active.y ||
        Number(before.obj_checkpoint_number) !== active.number || Number(before.checkpoint_x) !== active.x ||
        Number(before.checkpoint_y) !== active.y ||
        !['play', 'pause', 'options'].includes(String(after.mode)))) active = undefined
    if (before.mode !== 'play' || after.mode !== 'play' || zone !== Number(before.s3k_zone_index)) continue
    if (zone >= SK_FIRST && act === Number(before.s3k_act) && number > Number(before.obj_checkpoint_number) &&
        (x !== Number(before.checkpoint_x) || y !== Number(before.checkpoint_y)) && Number(before.s3k_dead) === 0) {
      const starPost = post?.number === number && post.x === x && post.y === y
      active = {zone, act, number, x, y, advanced: tick, death: null, respawn: null, starPost}
      results.push(active)
    }
    if (!active || active.respawn !== null || active.advanced === tick) continue
    if (Number(after.deaths) === Number(before.deaths) + 1 && Number(after.s3k_dead) !== 0) active.death = tick
    if (active.death && tick > active.death && Number(before.s3k_dead) !== 0 && Number(after.s3k_dead) === 0 &&
        Number(after.s3k_respawns) === Number(before.s3k_respawns) + 1 && act === active.act &&
        spawn?.x === x && spawn.y === y && Number(after.rings) === 0) active.respawn = tick
  }
  return results
}

export function requireSkCheckpoint(evidence: SkEvidence, starPost = false): Checkpoint {
  const match = skCheckpoints(evidence.ticks).find(post => post.respawn && (!starPost || post.starPost))
  if (!match) throw Error('No new ' + (starPost ? 'star post' : 'checkpoint') + ' followed by death and recovery')
  return match
}

export function skIntField(state: SkState, name: string): number {
  return Object.hasOwn(state, name) ? skInteger(state[name]) : NaN
}

function skInteger(value: unknown): number {
  if (typeof value === 'number') return Number.isSafeInteger(value) ? value : NaN
  if (typeof value === 'string' && /^-?\d+$/.test(value.trim())) {
    const parsed = Number(value)
    return Number.isSafeInteger(parsed) ? parsed : NaN
  }
  return NaN
}

export function skCrossActValid(fromAct: number, destAct: number, after: SkState): boolean {
  const carry = Object.hasOwn(after, 's3k_zone_carry') ? skCanonicalInt(after.s3k_zone_carry) : 0
  return skCrossMapValid(fromAct, destAct, skCanonicalInt(after.s3k_act), carry, after.mode)
}

// act select publishes the zone first. back on the same tick leaves the old act on the title
export function skCrossMapValid(fromAct: number, destAct: number, act: number, carry: number, mode: unknown, reset = false) {
  if (carry !== 0 && carry !== 1) return false
  if (reset) return act === destAct
  if (carry === 0 && mode !== 'acts' && mode !== 'title') return false
  return act === destAct || act === fromAct
}

// strict canonical integer check (rejects padded strings like "00", whitespace, -0 and booleans)
export function skCanonicalInt(value: unknown): number {
  if (typeof value === 'number') return Number.isSafeInteger(value) && !Object.is(value, -0) ? value : NaN
  if (typeof value === 'string' && /^(0|-?[1-9]\d*)$/.test(value)) {
    const parsed = Number(value)
    return Number.isSafeInteger(parsed) ? parsed : NaN
  }
  return NaN
}

// tape set events applied by stepper-browser on wait steps after clock_tick through targetTapeTick
export function skWaitWrites(
  events: TapeInput['events'] | undefined,
  rowTapeTick: number,
  targetTapeTick: number,
  tapeTicks?: number,
): SkState {
  const writes: SkState = {}
  if (!events || targetTapeTick <= rowTapeTick) return writes
  const limit = tapeTicks === undefined ? targetTapeTick : Math.min(targetTapeTick, tapeTicks)
  for (let t = rowTapeTick + 1; t <= limit; t++) {
    const list = events[t]
    if (!Array.isArray(list)) continue
    for (const event of list) {
      if (!event || event.key || event.pad || !event.set || typeof event.set !== 'object') continue
      for (const [name, value] of Object.entries(event.set)) {
        if (FORBIDDEN_WAIT_WRITES.has(name)) {
          throw Error('Replay cannot write ' + name + ' during wait at tape tick ' + t)
        }
        if (typeof value === 'string' || typeof value === 'boolean' ||
            (typeof value === 'number' && Number.isFinite(value))) {
          writes[name] = value
        }
      }
    }
  }
  return writes
}

// begin_stage opens these two only when the character & emeralds allow it. otherwise it returns to the title
export const skGated = (zone: number): boolean => ['death-egg', 'doomsday'].includes(zones[zone - 1]?.id)

// departure & init can both reset input on the title in one step. begin_stage follows the awaited init broadcasts
export function skOpenedStep(samples: SkSample[], crossing: SkTransfer): number | undefined {
  const reset = crossing.resetStep
  if (reset === undefined) return undefined
  return samples.find(row => row.kind === 'reset' && row.frame === crossing.frame && row.step > reset)?.step
}

// what begin_stage leaves in each scalar it resets. doomsday's launch runs after the resets & starts the chase
const CHASE: Record<string, number> = {s3k_super_active: 1, obj_boss_controlled: 1, rings: 50}
export function skArrivalValue(zone: number, key: string): number | undefined {
  const entry = zones[zone - 1]
  if (key === 's3k_ddz_active' && entry?.id === 'doomsday') return 1
  if (!SK_RESETS.includes(key) || (key === 's3k_map_pending' && !entry?.maps.some(map => map.act === 3))) return undefined
  return entry?.id === 'doomsday' ? CHASE[key] ?? 0 : 0
}
// s3k_zone_reset zeroes these w/ the clock
export const SK_RESETS = `pending_load s3k_map_pending s3k_dead s3k_over obj_boss_controlled s3k_super_chord
s3k_super_active rings`.split(/\s+/)

// compute local HFR frame and paid tick counters at a simulated tick's payment across idle frames & resets
export function skSlotClockAt(evidence: SkEvidence, simTick: number): {localFrame: number, localPaid: number} | null {
  const crossByTick = new Map(
    evidence.transfers.filter(change => change.zone !== change.fromZone).map(change => [change.tick, change]),
  )
  const ticksByFrame = new Map<number, SkTick[]>()
  for (const sim of evidence.ticks) {
    const list = ticksByFrame.get(sim.frame)
    if (list) list.push(sim)
    else ticksByFrame.set(sim.frame, [sim])
  }
  let localFrame = 0, localPaid = 0
  for (const frame of evidence.frames) {
    localFrame++
    if (frame.due === 0) continue
    const frameTicks = ticksByFrame.get(frame.frame) ?? []
    for (const sim of frameTicks) {
      if (sim.paidStep !== undefined) localPaid++
      if (sim.tick === simTick) return {localFrame, localPaid}
    }
    const lastInFrame = frameTicks.at(-1)
    if (lastInFrame && crossByTick.get(lastInFrame.tick)?.resetStep !== undefined) {
      localFrame = 0
      localPaid = 0
    }
  }
  return null
}

// require complete deferred-request state so missing fields cannot mask a failed arena commit as cancellation
export function deferredCommit(zone: number, fromAct: number, after: SkState, tick: number): boolean {
  const maps = zones[zone - 1]?.maps
  const hasThird = Boolean(maps?.some(map => map.act === 3))
  if (!Object.hasOwn(after, 's3k_map_pending')) {
    if (hasThird) throw Error('Missing deferred transfer state at tick ' + tick)
    return false
  }
  const pending = skIntField(after, 's3k_map_pending')
  if (!Number.isSafeInteger(pending) || (pending !== 0 && (!hasThird || pending !== 3))) {
    throw Error('Invalid deferred transfer state at tick ' + tick)
  }
  if (pending === 0) return false
  const dead = skIntField(after, 's3k_dead')
  const over = skIntField(after, 's3k_over')
  const afterAct = skIntField(after, 's3k_act')
  const character = skIntField(after, 's3k_character')
  if (typeof after.mode !== 'string' || !after.mode ||
      !Number.isSafeInteger(dead) || !Number.isSafeInteger(over) ||
      !Number.isSafeInteger(afterAct) || !Number.isSafeInteger(character)) {
    throw Error('Missing deferred transfer state at tick ' + tick)
  }
  return after.mode === 'play' && dead === 0 && over === 0 && afterAct === fromAct &&
    maps?.find(map => map.act === fromAct)?.nextAct === 3 &&
    Boolean(maps.find(map => map.act === 3)?.modes.includes(character))
}

function validChaseEntry(entry: SkTransfer, current: SkTick): boolean {
  if (!zones[entry.zone - 1].requiredEmeralds) return true
  if (!earnedEntry(entry.zone, current.after) || skIntField(current.after, 's3k_zone_carry') !== 1) return false
  if (current.before.mode === 'code') return true
  return zones[entry.fromZone - 1].id === 'death-egg' && entry.fromAct === 3 &&
    (current.before.mode === 'play' || current.before.mode === 'clear')
}

function checkGatedEntry(
  entry: SkTransfer, current: SkTick, evidence: SkEvidence, sampled: Map<number, SkSample>, expected?: SkExpectedIdentities,
) {
  if (entry.resetStep === undefined) return
  const opened = skOpenedStep(evidence.samples, entry)
  const first = evidence.frames[current.frame]
  // a refusal skips stage_load and samples the first idle frame in the same step
  const decision = opened ?? first?.step
  if (decision === undefined) return
  const required = zones[entry.zone - 1].requiredEmeralds
  let admitted = true
  if (required) {
    // q on the clear screen can clear the entry flag after advancing the zone
    const flag = current.before.mode === 'clear' && current.after.mode === 'title' ? 0 : 1
    if (Object.hasOwn(current.after, 's3k_ddz_entry') && skIntField(current.after, 's3k_ddz_entry') !== flag) {
      throw Error('Wrong chase entry flag at tick ' + entry.tick)
    }
    // frame zero advances tape time from the first unticked reset step. events apply before begin_stage
    const target = current.tapeTick + decision - Math.max(entry.resetStep, entry.step + 1) + 1
    const writes = skWaitWrites(expected?.events, current.tapeTick, target, expected?.tapeTicks)
    admitted = Number(writes.s3k_ddz_entry ?? flag) === 1 &&
      Number(writes.s3k_emeralds ?? current.after.s3k_emeralds) === required
  }
  const mode = admitted ? 'play' : 'title'
  const next = evidence.ticks[entry.tick]
  // a delayed reset owes no idle row. the next tape input ran before the refusal cleared both flags
  if (!admitted && next && entry.resetStep > current.paidStep! &&
      ['s3k_ddz_active', 's3k_ddz_entry'].some(key =>
        Object.hasOwn(next.before, key) && skIntField(next.before, key) !== 0)) {
    throw Error('Refused chase retained an entry flag at tick ' + entry.tick)
  }
  if (decision < entry.resetStep + 2 || admitted !== (opened !== undefined) ||
      (next && next.before.mode !== mode) || (first && sampled.get(first.frame)?.physical.mode !== mode)) {
    throw Error('Stage admission disagrees with campaign transfer at tick ' + entry.tick)
  }
}

function checkTransfers(evidence: SkEvidence, fixed: boolean, sampled: Map<number, SkSample>, expected?: SkExpectedIdentities) {
  const {route, transfers, ticks, frames, steps} = evidence
  const exit = EXITS.get(route.id)
  let live = route.zone
  let last = 0
  for (const entry of transfers) {
    const current = ticks[entry.tick - 1], next = ticks[entry.tick]
    const frame = current ? frames[current.frame - 1] : undefined
    const nextFrame = current ? frames[current.frame] : undefined
    const maxStep = current?.paidStep ??
      (nextFrame ? Math.min(nextFrame.step - 1, next?.step ?? steps) : (next?.step ?? steps))
    if (!current || entry.tick <= last || entry.fromZone !== live || entry.frame !== current.frame ||
        entry.slot !== current.slot || entry.due !== current.due || !Number.isSafeInteger(entry.step) ||
        entry.step < current.step || entry.step > maxStep ||
        skIntField(current.before, 's3k_zone_index') !== live || skIntField(current.before, 's3k_act') !== entry.fromAct) {
      throw Error('Unbound transfer at simulation tick ' + entry.tick)
    }
    assertSkMap(live, entry.fromAct, !!exit)
    assertSkMap(entry.zone, entry.act)
    if (fixed) {
      if (entry.cappedAt !== undefined) throw Error('Unexpected cap on fixed-rate transfer')
    } else {
      if (entry.cappedAt !== undefined &&
          (!Number.isSafeInteger(entry.cappedAt) || entry.cappedAt !== entry.slot || frame?.cappedAt !== entry.cappedAt)) {
        throw Error('Uncapped map transfer')
      }
      // onePassTimer gives each awaited broadcast with receivers at least one step
      const awaitingCap = route.campaign && current.commit && current.tick === ticks.length &&
        current.paidStep === undefined && frame?.capStep === undefined && entry.cappedAt === undefined
      const waitsForInit = route.campaign && current.commit
      if (!awaitingCap && (entry.cappedAt !== entry.slot || frame?.capStep === undefined ||
          (waitsForInit ? frame.capStep < entry.step + 2 : frame.capStep !== entry.step))) {
        throw Error('Uncapped map transfer')
      }
    }
    if (fixed || live === entry.zone) {
      if (entry.resetStep !== undefined) throw Error('Unexpected HFR clock reset at tick ' + entry.tick)
    } else {
      if (current.paidStep === undefined) throw Error('Unpaid zone transfer at tick ' + entry.tick)
      if (nextFrame) {
        if (!Number.isSafeInteger(entry.resetStep) || entry.resetStep! < current.paidStep ||
            entry.resetStep! >= nextFrame.step || nextFrame.due !== 0) {
          throw Error('Unbound HFR clock reset at tick ' + entry.tick)
        }
      } else if (entry.resetStep !== undefined &&
          (!Number.isSafeInteger(entry.resetStep) || entry.resetStep < current.paidStep || entry.resetStep > steps)) {
        throw Error('Unbound HFR clock reset at tick ' + entry.tick)
      }
    }
    // private 3rd-map arenas only commit after clock_tick through _commit_map (engine/game.py)
    const deferred = entry.zone === live && (entry.act === 3 || !internalMapChange(current))
    if (!deferred && entry.step !== current.step) throw Error('Late transfer at simulation tick ' + entry.tick)
    if (deferred) {
      const {after, commit} = current
      if (commit?.step !== entry.step || skCanonicalInt(commit.act) !== entry.act || entry.act !== 3 ||
          !deferredCommit(live, entry.fromAct, after, entry.tick)) {
        throw Error('Uncommitted arena transfer at tick ' + entry.tick)
      }
    } else if (current.commit) throw Error('Unexpected arena commit at tick ' + entry.tick)
    if (entry.zone === live && (entry.fromAct === entry.act || !deferred && skIntField(current.after, 's3k_act') !== entry.act ||
        (entry.fromAct === 3 && skIntField(current.after, 'pending_load') !== 1) ||
        !zones[live - 1].maps.some(map => map.act === entry.act && map.modes.includes(skIntField(current.after, 's3k_character'))))) {
      throw Error('Unbound internal map change at tick ' + entry.tick)
    }
    if (live !== entry.zone && (!route.campaign || entry.zone !== skIntField(current.after, 's3k_zone_index') ||
        entry.act !== skEntryMap(entry.zone, skIntField(current.after, 's3k_zone_act'), skIntField(current.after, 's3k_character')) ||
        !skCrossActValid(entry.fromAct, entry.act, current.after) || !validChaseEntry(entry, current))) {
      throw Error('Invalid campaign transfer')
    }
    if (!fixed && live !== entry.zone && skGated(entry.zone)) checkGatedEntry(entry, current, evidence, sampled, expected)
    if (live === SK_FIRST - 1 && (!exit || entry.zone !== SK_FIRST || entry.act !== 1 ||
        current.before.mode !== 'play' || current.after.mode !== 'play' || skIntField(current.after, 's3k_zone_carry') !== 1 ||
        skIntField(current.before, 's3k_character') !== exit.character || skIntField(current.before, 'lbz_final_end') !== exit.ending ||
        skIntField(current.after, 'lbz_final_end') !== 22 || next?.before.mode !== 'play' ||
        skIntField(next.before, 's3k_character') !== exit.character)) throw Error('Invalid direct Launch Base exit')
    // the old frame cannot spend its remaining slots, including after awaited load passes
    if (next && (next.frame <= current.frame || skIntField(next.before, 's3k_zone_index') !== entry.zone ||
        skIntField(next.before, 's3k_act') !== entry.act)) throw Error('Outgoing map survived transfer at tick ' + entry.tick)
    live = entry.zone
    last = entry.tick
  }
  if (exit && !transfers.length) throw Error('Missing direct Mushroom Hill entry')
}

function checkIdentities(evidence: SkEvidence, webParity: boolean, expected?: SkExpectedIdentities) {
  const {archiveSha256, tapeSha256, inputSha256} = evidence
  if (typeof archiveSha256 !== 'string' || typeof tapeSha256 !== 'string' ||
      (archiveSha256 !== '' && !HEX64.test(archiveSha256)) ||
      (tapeSha256 !== '' && !HEX64.test(tapeSha256))) {
    throw Error('Invalid scoped replay identity digests')
  }
  if (inputSha256 !== undefined && (typeof inputSha256 !== 'string' || !HEX64.test(inputSha256))) {
    throw Error('Invalid scoped replay physical input digest')
  }
  if (webParity && (!HEX64.test(archiveSha256) || !HEX64.test(tapeSha256))) {
    throw Error('Missing scoped replay identity digests. Re-record scoped replay evidence.')
  }
  if (!expected) return
  for (const [tick, list] of Object.entries(expected.events ?? {})) {
    const forbidden = tick === '1' ? FORBIDDEN_WRITES : FORBIDDEN_WAIT_WRITES
    for (const event of list) for (const name of Object.keys(event.set ?? {})) {
      if (forbidden.has(name)) throw Error('Replay cannot write ' + name)
    }
  }
  if (expected.archiveSha256 !== undefined &&
      (!HEX64.test(expected.archiveSha256) || archiveSha256 !== expected.archiveSha256)) {
    throw Error('Scoped replay archive digest mismatch')
  }
  if (expected.tapeSha256 !== undefined &&
      (!HEX64.test(expected.tapeSha256) || tapeSha256 !== expected.tapeSha256)) {
    throw Error('Scoped replay tape digest mismatch')
  }
  if (expected.inputSha256 !== undefined) {
    if (expected.inputSha256 === null) {
      if (inputSha256 !== undefined) throw Error('Scoped replay physical input digest mismatch')
    } else if (!HEX64.test(expected.inputSha256) || inputSha256 !== expected.inputSha256) {
      throw Error('Scoped replay physical input digest mismatch')
    }
  }
}

function checkSlotValues(
  row: SkTick,
  nextTick: SkTick | undefined,
  fixed: boolean,
  options: SkSlotCheckOptions,
  samples: SkSample[],
  ticks: SkTick[],
) {
  if (fixed || row.slot < 1 || row.slot >= row.due || row.paidStep === undefined || !nextTick ||
      nextTick.frame !== row.frame || nextTick.slot !== row.slot + 1 || nextTick.step !== row.paidStep ||
      nextTick.tapeTick !== row.tapeTick + (row.paidStep - row.step) + 1) {
    throw Error('Unbound first-slot state at simulated tick ' + row.tick)
  }
  const observed = skSlotValues(row, {...options, nextFlags: nextTick.before, step: row.paidStep})
  const keys = SK_SAMPLED.filter(key => Object.hasOwn(observed, key) &&
    Object.hasOwn(samples[row.sample - 1].physical, key))
  // launch base samples the held controls alone
  if (keys.length && !sampledButtons(row, samples, options, ticks, observed, keys)) {
    throw Error('First-slot ' + keys.join('/') + ' disagrees with the physical sample at simulated tick ' + row.tick)
  }
}

// a reset reads the buttons again. between reads, each clock tick consumes its own cancellation
export const SK_SAMPLED = ['s3k_sample_jump', 's3k_sample_boost']

// native blur restores both buttons from the last pad poll, even if that poll was a reset
export function skParityButtons(events?: TapeInput['events']) {
  const restoresPad = Object.values(events ?? {}).some(list =>
    list.some(event => !event.key && !event.pad && Number(event.set?.s3k_input_cancel) === 3))
  return restoresPad ? [...SK_SAMPLED, 's3k_pad_jump', 's3k_pad_boost'] : SK_SAMPLED
}

// null denotes a literal clear, which the VM can store as either zero type
export function skPolledValue(key: string, physical: Record<string, unknown>, writes: SkState[]): unknown {
  const padKey = key.replace('sample','pad')
  let value = physical[key], pad = physical[padKey]
  for (const set of writes) {
    if (Object.hasOwn(set,key)) value = set[key]
    if (Object.hasOwn(set,padKey)) pad = set[padKey]
    const cancel = Number(set.s3k_input_cancel)
    if (cancel > 1) value = cancel === 3 ? pad : null
  }
  return value
}

// the pause shortcuts run in order. enter and confirm can both resume before a retry or quit
function pauseReads(tick: SkTick, load: boolean): string[][] {
  const {after} = tick
  if (load && (skIntField(after, 's3k_dead') !== 0 || skIntField(after, 's3k_over') !== 0)) return []
  const gameOver = skIntField(after, 's3k_over') === 1 && skIntField(after, 's3k_dead') === 2
  const unchanged = ['s3k_dead','s3k_over'].every(key => skIntField(after,key) === skIntField(tick.before,key))
  const chase = zones[skIntField(tick.before, 's3k_zone_index') - 1]?.id === 'doomsday'
  // unseeded compact traces can only pause a live chase
  const inactive = chase && Object.hasOwn(tick.before, 's3k_ddz_active') && Number(tick.before.s3k_ddz_active) !== 1
  const paths: string[][] = []
  for (const enter of [false, true]) {
    const start = enter ? 'play' : 'pause'
    const prefix = enter ? ['play'] : []
    for (const choice of ['none', 'play', 'options', 'title']) {
      const mode = choice === 'none' ? start : choice
      const reads = [...prefix]
      if (choice === 'play') reads.push('play')
      if (choice === 'title') reads.push(start)
      if (load) {
        // quitting clears the active chase before the restart shortcut can load it
        if (chase && (choice === 'title' || inactive)) continue
        // restart reads once before charging a life and once in begin_stage
        if (after.mode === 'play') paths.push([...reads, mode, mode])
        if (after.mode === 'title') paths.push([...reads, mode, mode, 'play'])
      } else if (gameOver) {
        if (after.mode === 'play') paths.push([...reads, mode])
        if (after.mode === 'title') paths.push([...reads, mode, 'play'])
      }
      if (!load && unchanged) {
        if (after.mode === mode) paths.push(reads)
        if (after.mode === 'title') paths.push([...reads, mode])
        // retry after leaving the chase falls back to title. Q can then run again
        if (chase && (choice === 'title' || inactive) && after.mode === 'title') {
          paths.push([...reads, mode, mode], [...reads, mode, mode, 'title'])
        }
      }
    }
  }
  return paths
}

export function skRespawned({before, after}: SkTick): boolean {
  const over = skIntField(before, 's3k_over')
  return before.mode === 'play' && skIntField(after, 's3k_dead') === 0 && skIntField(after, 's3k_over') === 0 &&
    (over > 1 || (over === 0 && skIntField(before, 's3k_dead') > 1))
}

// advance and Q both return to title only if the last shown act refuses the next zone
function refusedClear(before: SkState): boolean {
  const zone = zones[skIntField(before, 's3k_zone_index') - 1]
  if (!zone?.successor || !zone.terminalModes.length) return false
  const act = skIntField(before, 's3k_act'), character = skIntField(before, 's3k_character')
  const shown = zone.maps.find(map => map.act === act)?.shown
  if (shown !== Math.max(...zone.maps.map(map => map.shown))) return false
  const next = zones.find(entry => entry.id === zone.successor)!
  return (zone.id === 'death-egg' && act !== 3) ||
    !next.maps.some(map => map.shown === 1 && map.modes.includes(character)) ||
    (next.requiredEmeralds !== undefined && skIntField(before, 's3k_emeralds') !== next.requiredEmeralds)
}

export function skSlotResets(tick: SkTick): string[][] {
  const {before, after} = tick
  const load = skIntField(after, 'pending_load') === 1
  if (before.mode === 'pause' || before.mode === 'options') {
    // changing the key layout can poll after the menu has already closed
    const paths = before.mode === 'pause' ? pauseReads(tick, load) : [[], [String(after.mode)]]
    const layout = before.mode === 'options' && Object.hasOwn(before, 'opt_keys') && Object.hasOwn(after, 'opt_keys')
      ? Number(!Object.is(before.opt_keys, after.opt_keys)) : undefined
    return paths.filter(path => (layout === undefined || path.length === layout) &&
      (tick.menuReads === undefined || path.length === tick.menuReads))
  }
  if (before.mode === 'play') {
    if (after.mode === 'pause') return [['pause']]
    if (skRespawned(tick)) {
      const chase = zones[skIntField(before, 's3k_zone_index') - 1]?.id === 'doomsday'
      return chase && after.mode === 'title' ? [['play','play']] : [['play']]
    }
    if (after.mode === 'title' || after.mode === 'ending') return [['play']]
    return [[]]
  }
  if (before.mode === 'clear' && after.mode === 'title') {
    if (load) return [['clear','play']]
    return refusedClear(before) ? [['clear'], ['clear','title']] : [['clear']]
  }
  if (load || (before.mode === 'ending' && after.mode === 'title')) return [[String(before.mode)]]
  return [[]]
}

// respawn polls before restoring the checkpoint. begin_stage polls the resolved act, as does a simultaneous quit
export function skResetAct({before, after}: SkTick, count: number, offset: number) {
  const loading = before.mode !== 'play' && skIntField(after, 'pending_load') === 1
  const begin = before.mode === 'pause' ? count - (after.mode === 'title' ? 2 : 1) : 0
  return skCanonicalInt((loading && offset >= begin ? after : before).s3k_act)
}

// match each reset to the clock tick that read it. later slots can disambiguate a layout change
// but their reads cannot contribute to the buttons observed at an earlier payment
export function skPollPositions(ticks: SkTick[], resets: SkSample[], through: number) {
  let positions = [{at: 0, poll: ticks[0].slot === 1 ? 0 : -1, count: 0}]
  for (const [i, tick] of ticks.entries()) {
    const paths = skSlotResets(tick)
    positions = positions.flatMap(({at, poll, count}) => paths.flatMap(path => {
      if (!path.every((mode, j) => {
        const read = resets[at+j]
        return read?.step === tick.step && read.physical.mode === mode &&
          skCanonicalInt(read.physical.s3k_act) === skResetAct(tick, path.length, j)
      })) return []
      const end = at + path.length
      return i < through && path.length ? [{at: end, poll: i, count: end}] : [{at: end, poll, count}]
    }))
  }
  return positions.filter(p => p.at === resets.length)
}

// enter_map polls the outgoing act outside clock_tick. that read cannot pay for a menu reset
export function skFrameResets(ticks: SkTick[], samples: SkSample[]) {
  const first = ticks[0], zone = skIntField(first.before, 's3k_zone_index')
  const final = ticks.at(-1)!
  const resets: SkSample[] = []
  for (let i = first.sample; i < samples.length; i++) {
    const read = samples[i]
    if (read.frame !== first.frame) break
    if (read.kind !== 'reset') return
    if (skCanonicalInt(read.physical.s3k_zone_index) !== zone) {
      // a crossing continues with destination reads, checked separately on arrival
      if (skIntField(final.after, 's3k_zone_index') !== zone) break
      return
    }
    resets.push(read)
  }
  if (final.commit) {
    const read = resets.pop()
    if (read?.step !== final.commit.step || read.physical.mode !== 'play' ||
        skCanonicalInt(read.physical.s3k_act) !== skCanonicalInt(final.after.s3k_act)) return
  }
  return resets
}

function validMenuReads(row: SkTick, live: number, samples: SkSample[]) {
  const count = row.menuReads
  if (count !== undefined && (!Number.isSafeInteger(count) || count < 0 || count > 5)) return false
  if (live >= SK_FIRST) return skSlotResets(row).length > 0
  if (!Number.isSafeInteger(row.sample) || row.sample < 1) return false
  // launch base restores the shown act before either restart poll, including the optional lock release
  const load = skIntField(row.after, 'pending_load') === 1
  if (row.before.mode === 'pause' && !pauseReads(row, load).length) return false
  let seen = 0
  for (let i = row.sample; i < samples.length; i++) {
    const read = samples[i]
    if (read.kind !== 'reset' || read.frame !== row.frame) break
    if (read.step !== row.step || skIntField(read.physical, 's3k_zone_index') !== live ||
        skIntField(read.physical, 's3k_act') !== skIntField(row.after, 's3k_act') ||
        !['pause', 'play', 'options', 'title'].includes(String(read.physical.mode)) ||
        read.physical.mode !== samples[row.sample].physical.mode) return false
    seen++
  }
  return (count === undefined || count === seen) && (load ? seen === 1 || seen === 2 : seen === 0)
}

function sampledButtons(row: SkTick, samples: SkSample[], {events, tapeTicks}: SkSlotCheckOptions,
  ticks: SkTick[], observed: SkState, keys: string[]): boolean {
  const frame = samples[row.sample - 1]
  const start = row.tick - row.slot
  // a respawn reads the outgoing controls inside clock_tick, before a transfer can retire the frame
  const slots = ticks.slice(start, start + row.due).filter(tick => tick.frame === row.frame && tick.step <= row.step &&
    (skRespawned(tick) || skIntField(tick.before, 's3k_zone_index') === skIntField(tick.after, 's3k_zone_index')))
  if (slots.length < row.slot) return false
  const resets: SkSample[] = []
  for (let i = row.sample; i < samples.length; i++) {
    const read = samples[i]
    if (read.frame !== row.frame || read.kind !== 'reset' || read.step > row.step ||
        skCanonicalInt(read.physical.s3k_zone_index) !== skIntField(row.before, 's3k_zone_index')) break
    resets.push(read)
  }
  // a deferred arena commit makes its own read outside clock_tick, after the preceding slots
  const last = slots.at(-1)!
  if (last.commit?.step === row.step) {
    const commit = resets.pop()
    if (commit?.step !== row.step || commit.physical.mode !== 'play' ||
        skCanonicalInt(commit.physical.s3k_act) !== skCanonicalInt(last.after.s3k_act)) return false
  }
  const late = skWaitWrites(events, row.tapeTick, row.tapeTick + (row.paidStep! - row.step), tapeTicks)
  // older compact traces may admit several poll orders. each must support the observed value
  const positions = skPollPositions(slots, resets, row.slot)
  return positions.length > 0 && positions.every(({poll, count}) => {
    const physical = count ? resets[count-1].physical : frame.physical
    const writes = slots.slice(poll+1, row.slot).map(tick =>
      skWaitWrites(events, ticks[tick.tick-2].tapeTick, tick.tapeTick, tapeTicks))
    return keys.every(key => {
      // writes while the slot waits for payment have not been polled yet
      if (Object.hasOwn(late, key)) return Object.is(observed[key], late[key])
      const value = skPolledValue(key, physical, writes)
      return value === null ? skCanonicalInt(observed[key]) === 0 : Object.is(observed[key], value)
    })
  })
}

// a clear writes a literal zero, typed like the engine's own request or an earlier clear. a tape can write either one,
// so only values the engine wrote name the type. null means nothing does & both zeros are possible
export function skClearedFlag(
  row: SkTick,
  key: string,
  events: TapeInput['events'] | undefined,
  ...seen: Array<Record<string, unknown> | undefined>
): 0 | '0' | null {
  const typed = (value: unknown) => typeof value === 'string' ? '0' : 0
  if (!Object.is(row.before[key], row.after[key])) return typed(row.after[key])
  const taped = Object.entries(events ?? {}).some(([tick, list]) => Number(tick) <= row.tapeTick && Array.isArray(list) &&
    list.some(event => event?.set && !event.key && !event.pad && skCanonicalInt(event.set[key]) === 0))
  if (taped) return null
  // the shared arena flag can still hold its numeric declaration in a zone without an arena
  const zero = [row.before, ...seen].find(state => state && skCanonicalInt(state[key]) === 0 &&
    (key !== 's3k_map_pending' || skArrivalValue(Number(state.s3k_zone_index), key) !== undefined))?.[key]
  return zero === undefined ? null : typed(zero)
}

function skSlotValues(row: SkTick, options?: SkSlotCheckOptions): SkState {
  if (typeof row.slotValues !== 'string') {
    throw Error('First-slot assertion at simulated tick ' + row.tick + ' lacks observed tick evidence. Re-record this trace.')
  }
  let parsed: unknown
  try { parsed = JSON.parse(row.slotValues, restore) }
  catch { throw Error('Invalid first-slot state JSON at simulated tick ' + row.tick) }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    throw Error('Invalid first-slot state at simulated tick ' + row.tick)
  }
  const payStep = options?.step ?? row.paidStep
  if (payStep !== undefined && (!Number.isSafeInteger(payStep) || payStep < row.step)) {
    throw Error('Invalid first-slot payment step at simulated tick ' + row.tick)
  }
  const waited = payStep !== undefined && payStep > row.step
  const waitWrites = waited
    ? skWaitWrites(options?.events, row.tapeTick, row.tapeTick + (payStep - row.step), options?.tapeTicks)
    : {}
  const slotState = parsed as SkState
  for (const [key, value] of Object.entries(slotState)) {
    if (typeof value !== 'string' && typeof value !== 'number' && typeof value !== 'boolean') {
      throw Error('Invalid first-slot ' + key + ' at simulated tick ' + row.tick)
    }
    if (key === 'hfr_tick') {
      if (options?.localPaid !== undefined
        ? !Object.is(value, options.localPaid)
        : !(typeof value === 'number' && Number.isSafeInteger(value) && value >= 1 && value <= row.tick)) {
        throw Error('First-slot hfr_tick disagrees with clock at simulated tick ' + row.tick)
      }
      continue
    }
    if (key === 'hfr_frame') {
      if (options?.localFrame !== undefined
        ? !Object.is(value, options.localFrame)
        : !(typeof value === 'number' && Number.isSafeInteger(value) && value >= 1 && value <= row.frame)) {
        throw Error('First-slot hfr_frame disagrees with clock at simulated tick ' + row.tick)
      }
      continue
    }
    if (key === 'hfr_frame_ticks') {
      if (!Object.is(value, row.due) && !(row.due === 4 && value === '4')) {
        throw Error('First-slot hfr_frame_ticks disagrees with clock at simulated tick ' + row.tick)
      }
      continue
    }
    if (Object.hasOwn(waitWrites, key)) {
      if (!Object.is(value, waitWrites[key])) {
        throw Error('First-slot ' + key + ' disagrees with wait event at simulated tick ' + row.tick)
      }
      continue
    }
    // _load_pass and _commit_map clear these after clock_tick, before payment.
    // a committed map caps the frame, so a continuing slot can only have cancelled the request
    if ((key === 'pending_load' && skIntField(row.after, key) === 1) ||
        (key === 's3k_map_pending' && skIntField(row.after, key) === 3 && !row.commit)) {
      const cleared = skClearedFlag(row, key, options?.events, options?.initialFlags, options?.previousState, options?.nextFlags)
      if (cleared === null ? skCanonicalInt(value) !== 0 : !Object.is(value, cleared)) {
        throw Error('First-slot ' + key + ' was not cleared at simulated tick ' + row.tick)
      }
      continue
    }
    if (Object.hasOwn(row.after, key) && !Object.is(value, row.after[key])) {
      throw Error('First-slot ' + key + ' disagrees with simulated tick ' + row.tick)
    }
    // the compact probe omits rings. stage_load leaves the prior wait row's count intact until the next tick
    if (waited && key === 'rings' && options?.previousState && !Object.is(value, options.previousState.rings)) {
      throw Error('First-slot rings disagree with the preceding wait row at simulated tick ' + row.tick)
    }
  }
  return slotState
}

// both live and saved assertions must match the probe before the next tape event
export function assertSkSlotValues(
  row: SkTick,
  names: string[],
  values: Record<string, unknown>,
  options?: SkSlotCheckOptions,
): void {
  const observed = skSlotValues(row, options)
  if (Object.keys(values).length !== names.length || Object.keys(observed).length !== names.length) {
    throw Error('First-slot assertion keys disagree with tape expectations at simulated tick ' + row.tick)
  }
  for (const name of names) {
    if (!Object.hasOwn(values, name) || !Object.hasOwn(observed, name)) {
      throw Error('Missing first-slot observation for ' + name + ' at simulated tick ' + row.tick)
    }
    const value = observed[name]
    if (!Object.is(typeof value === 'number' ? value : String(value), values[name])) {
      throw Error('First-slot assertion for ' + name + ' disagrees with simulated tick ' + row.tick)
    }
  }
}

// after the reset the title & carry stay up until begin_stage opens the stage or refuses it
function resetStopOk(evidence: SkEvidence, crossing: SkTransfer, carry: number): boolean {
  const last = evidence.ticks.at(-1)!, stop = evidence.stop!
  const opened = skOpenedStep(evidence.samples, crossing)
  if (opened !== undefined) return carry === 0 && stop.mode === 'play'
  const waiting = carry === skIntField(last.after, 's3k_zone_carry'), first = evidence.frames[last.frame]
  if (!first && waiting) return stop.mode === 'title'
  // the first idle frame samples the mode after the door has sent the player back to the title
  if (!first || carry !== 0 || !skGated(crossing.zone)) return false
  const sample = evidence.samples.find(row => row.kind === 'frame' && row.frame === first.frame)
  return sample?.physical.mode === 'title' && stop.mode === 'title'
}

interface TerminalClock {
  localFrame: number
  localPaid: number
  expectedHfrFrameTicks: number
  cappedLastFrame: boolean
}

function checkTerminalStop(
  evidence: SkEvidence,
  fixed: boolean,
  clock: TerminalClock,
) {
  const {localFrame, localPaid, expectedHfrFrameTicks, cappedLastFrame} = clock
  const {route, ticks, transfers} = evidence
  const stop = evidence.stop!
  const stopCarry = route.campaign ? skCanonicalInt(stop.carry) : NaN
  if (route.campaign) {
    if (stopCarry !== 0 && stopCarry !== 1) throw Error('Invalid terminal carry state')
  } else if (stop.carry !== undefined) {
    throw Error('Unexpected terminal carry state')
  }
  if (fixed) {
    if (stop.hfrFrame !== undefined || stop.hfrTick !== undefined || stop.hfrFrameTicks !== undefined) {
      throw Error('Unexpected HFR stop counters on fixed-rate replay')
    }
  } else {
    const frameOk = localFrame > 0
      ? Object.is(stop.hfrFrame, localFrame)
      : (Object.is(stop.hfrFrame, 0) || stop.hfrFrame === '0')
    const tickOk = localPaid > 0
      ? Object.is(stop.hfrTick, localPaid)
      : (Object.is(stop.hfrTick, 0) || stop.hfrTick === '0')
    // scratch literal writes (0, max clamp 4, or frame cap) can produce canonical strings; floor() produces numbers
    const canStringFrameTicks = expectedHfrFrameTicks === 0 || expectedHfrFrameTicks === 4 || cappedLastFrame
    const dueOk = Object.is(stop.hfrFrameTicks, expectedHfrFrameTicks) ||
      (canStringFrameTicks && stop.hfrFrameTicks === String(expectedHfrFrameTicks))
    if (!frameOk || !tickOk || !dueOk) {
      throw Error('Terminal HFR stop counters disagree with replay streams')
    }
  }
  const last = ticks.at(-1)!
  const lastTransfer = transfers.at(-1)
  const lastCrossing = lastTransfer?.tick === last.tick && lastTransfer.zone !== lastTransfer.fromZone
    ? lastTransfer : undefined
  if (!lastCrossing) {
    const expectedAct = last.commit ? last.commit.act : last.after.s3k_act
    const modeOk = Object.is(stop.mode, last.after.mode)
    const carryOk = !route.campaign || (stopCarry === 0 &&
      (!Object.hasOwn(last.after, 's3k_zone_carry') || Object.is(stop.carry, last.after.s3k_zone_carry)))
    if (!Object.is(stop.zone, last.after.s3k_zone_index) || !Object.is(stop.act, expectedAct) ||
        !modeOk || !carryOk) {
      throw Error('Terminal stop state disagrees with last simulation tick')
    }
    return
  }
  if (skCanonicalInt(stop.zone) !== lastCrossing.zone) throw Error('Terminal stop zone disagrees with crossing')
  const act = skCanonicalInt(stop.act)
  if (lastCrossing.resetStep !== undefined) {
    if (act !== lastCrossing.act || !resetStopOk(evidence, lastCrossing, stopCarry)) {
      throw Error('Terminal stop state disagrees with crossing reset')
    }
    return
  }
  // the destination resets hfr_frame before changing the act, mode or carry
  if (!fixed) {
    if (!Object.is(stop.act, last.after.s3k_act) || !Object.is(stop.carry, last.after.s3k_zone_carry) ||
        stop.mode !== last.after.mode) throw Error('Terminal stop state changed before crossing reset')
    return
  }
  if (route.campaign && skIntField(last.after, 's3k_zone_carry') === 0 && stopCarry !== 0) {
    throw Error('Terminal stop carry disagrees with crossing')
  }
  const selecting = skIntField(last.after, 's3k_zone_carry') === 0 && stop.mode === last.after.mode &&
    (stop.mode === 'acts' || stop.mode === 'title')
  const validAct = act === lastCrossing.act || (act === lastCrossing.fromAct && (stopCarry === 1 || selecting))
  const validMode = stop.mode === last.after.mode || stop.mode === 'title' || stop.mode === 'play'
  if (!validAct || !validMode) {
    throw Error('Terminal stop state disagrees with crossing')
  }
}

function earnedEntry(zone: number, state: SkState): boolean {
  const required = zones[zone - 1].requiredEmeralds
  return !required || skIntField(state, 's3k_emeralds') === required
}

function checkActiveMap(zone: number, act: number, state: SkState, handoff: boolean) {
  if (!['play', 'pause', 'clear'].includes(String(state.mode))) return
  assertSkMap(zone, act, handoff)
  const character = skIntField(state, 's3k_character')
  if (!zones[zone - 1].maps.some(map => map.act === act && map.modes.includes(character)) || !earnedEntry(zone, state)) {
    throw Error('Unavailable active map for scoped replay at ' + zone + '/' + act)
  }
}

const MENU_EXITS: Record<string, string[]> = {
  title: ['title', 'options', 'controls', 'acts', 'code_character', 'code'],
  controls: ['controls', 'title'],
  acts: ['acts', 'title'],
  code_character: ['code_character', 'code', 'title'],
  code: ['code', 'title'],
  ending: ['ending', 'title'],
}

function checkMenuLoad(row: SkTick, live: number, act: number, campaign: boolean, hasLoad: boolean, optionsReturn: string) {
  const {before, after} = row
  const zone = zones[live - 1]
  const character = skIntField(after, 's3k_character')
  const selecting = before.mode === 'title' || before.mode === 'acts' || before.mode === 'code'
  const active = before.mode === 'play' || before.mode === 'pause' || before.mode === 'clear'
  if (active) return
  if (!hasLoad) {
    const allowed = before.mode === 'options' ? ['options', optionsReturn] : MENU_EXITS[String(before.mode)]
    if (!allowed?.includes(String(after.mode))) throw Error('Invalid menu transition at tick ' + row.tick)
    return
  }
  // code starts the first public act, with sky sanctuary resolving the character's map
  const validMode = after.mode === 'play' || (before.mode === 'acts' && after.mode === 'title')
  if (!selecting || !validMode ||
      !zone.maps.some(map => map.act === act && map.modes.includes(character)) ||
      (before.mode === 'code' && (live < SK_FIRST || act !== skEntryMap(live, 1, character))) ||
      (before.mode !== 'code' && zone.id === 'doomsday') ||
      (before.mode === 'acts' && !campaign && zone.maps.filter(map => map.selectable).length < 2)) {
    throw Error('Invalid menu entry at tick ' + row.tick)
  }
}

// clearing a game over after quitting can also make an inactive chase pausable
export function skSeedsChase(events?: TapeInput['events'], route?: SkRoute): boolean {
  const chase = route?.campaign || (route && zones[route.zone - 1]?.id === 'doomsday')
  return Object.values(events ?? {}).some(list => list.some(event =>
    !event.key && !event.pad && (Object.hasOwn(event.set ?? {}, 's3k_ddz_active') ||
      chase && ['s3k_dead', 's3k_over'].some(key => Object.hasOwn(event.set ?? {}, key)))))
}

// a connected poll writes both pad buttons as booleans and combines each with the keyboard
function validButtons(physical: SkState, padRequired: boolean) {
  if (SK_SAMPLED.some(key => typeof physical[key] !== 'boolean')) return false
  if (!padRequired) return true
  const {s3k_pad_jump: jump, s3k_pad_boost: boost} = physical
  if (typeof jump !== 'boolean') return skCanonicalInt(jump) === 0 && jump === boost
  return typeof boost === 'boolean' && (!jump || physical.s3k_sample_jump) && (!boost || physical.s3k_sample_boost)
}

export function assertSkEvidence(
  evidence: SkEvidence,
  webParity = false,
  expected?: SkExpectedIdentities,
): void {
  const {route, frames, samples, steps, ticks, refresh, transfers, stop} = evidence
  if (evidence.version !== SK_EVIDENCE_VERSION || !stop || typeof stop !== 'object' ||
      ![ticks, frames, samples, transfers].every(Array.isArray) ||
      !Number.isSafeInteger(skCanonicalInt(stop.zone)) || !Number.isSafeInteger(skCanonicalInt(stop.act)) ||
      typeof stop.mode !== 'string' || !stop.mode) {
    throw Error('Missing live stop data or replay streams. Re-record scoped replay evidence.')
  }
  checkIdentities(evidence, webParity, expected)
  if (stop.tick !== ticks.length || stop.frame !== frames.length || stop.sample !== samples.length ||
      stop.transfers !== transfers.length || !Number.isSafeInteger(stop.tapeTick)) {
    throw Error('Scoped replay differs from the live stop counters')
  }
  const handoff = SK_HANDOFFS.includes(route.id)
  checkArchive(route.id, route.campaign)
  const fixed = !webParity && refresh === 60
  const maxDue = Math.min(4, Math.ceil(60 / refresh))
  if (!skTapeId(route.id) || !Number.isSafeInteger(steps) || steps < 1 ||
      !(webParity ? Number.isFinite(refresh) && refresh > 0 && refresh <= 1000 : [60, ...SK_RATES].includes(refresh)) ||
      !ticks.length || !frames.length || !samples.length ||
      (handoff ? route.zone !== SK_FIRST - 1 || !route.campaign : zones[route.zone - 1]?.id !== route.id.split('/')[0])) {
    throw Error('Invalid scoped replay evidence')
  }
  // applying the saved layout polls once at boot in lock-on zones. launch base polls only inside slots
  if (webParity && (samples[0].frame === 0) !== (route.zone >= SK_FIRST))
    throw Error('Missing or unexpected boot input reset')
  const sampled = new Map<number, SkSample>()
  const padRequired = webParity && skParityButtons(expected?.events).includes('s3k_pad_jump')
  for (const [index, row] of samples.entries()) {
    if (row.sample !== index + 1 || !Number.isSafeInteger(row.step) || !Number.isSafeInteger(row.frame) ||
        row.frame < (samples[index - 1]?.frame ?? 0) || row.frame > frames.length ||
        row.step < (samples[index - 1]?.step ?? 1) || row.step > steps ||
        !['frame', 'reset'].includes(row.kind)) throw Error('Invalid input sample ' + row.sample)
    const frame = frames[row.frame - 1]
    if (webParity && skIntField(row.physical, 's3k_zone_index') >= SK_FIRST &&
        !validButtons(row.physical, padRequired)) {
      throw Error('Invalid button or pad reading at sample ' + row.sample)
    }
    if (row.kind === 'reset') {
      if (webParity && frame && !sampled.has(row.frame)) throw Error('Reset before frame poll at sample ' + row.sample)
      if (webParity && frame?.due === 0) throw Error('Reset on idle frame at sample ' + row.sample)
      if (webParity && !frame && (index !== 0 || row.physical.mode !== 'title' ||
          skCanonicalInt(row.physical.s3k_zone_index) !== route.zone || skCanonicalInt(row.physical.s3k_act) !== 1))
        throw Error('Invalid boot reset at sample ' + row.sample)
      if (row.step < (frame?.step ?? 1) || row.step > (frames[row.frame]?.step ?? steps))
        throw Error('Reset outside its frame at sample ' + row.sample)
      continue
    }
    if (!frame || row.step < frame.step || row.step > (frames[row.frame]?.step ?? steps) ||
        skIntField(row.physical, 's3k_zone_index') !== frame.zone) throw Error('Input outside its frame')
    if (frame.zone >= SK_FIRST && (row.step !== frame.step || sampled.has(row.frame) || !Object.hasOwn(row.physical, 's3k_sample_jump') ||
        !Object.hasOwn(row.physical, 's3k_sample_boost'))) throw Error('Invalid physical sample at frame ' + row.frame)
    sampled.set(row.frame, row)
  }
  const counts = new Map<number, number>()
  // the archive determines which optional fields exist. the probe samples that same set at both ends of every tick
  const fields = new Set(Object.keys(ticks[0].before))
  if (webParity && skSeedsChase(expected?.events, route)) fields.add('s3k_ddz_active')
  if (webParity && expected?.initialVars) {
    for (const key of SK_PARITY_FIELDS) if (Object.hasOwn(expected.initialVars, key)) fields.add(key)
    if (handoff && Object.hasOwn(expected.initialVars, 'lbz_final_end')) fields.add('lbz_final_end')
  }
  const ticksByFrame = new Map<number, SkTick[]>()
  const tickMaySpanFixed = new Map<number, boolean>()
  const tickCrossed = new Map<number, boolean>()
  const retired = new Map(transfers.map(change => [change.frame, change.slot]))
  let live = route.zone, act = skIntField(ticks[0].before, 's3k_act'), transferIndex = 0, checkedFrame = 0
  // _init starts the clone pass on act 1. a refused selection can change the act without loading it
  let loadedAct = 1
  // all scoped archives boot on act 1. a preset changes the request, not the live act
  if (act !== 1 || ticks[0].before.mode !== 'title') throw Error('Invalid initial map or mode for scoped replay')
  let optionsReturn = 'title'
  let expectedRan = frames[0].step - 1, expectedOwed = false
  // a frame samples once before its first slot, including frames that run no slots
  function checkFrames(through: number) {
    while (checkedFrame < through) {
      const frame = frames[checkedFrame++]
      const physical = sampled.get(frame.frame)?.physical
      if (frame.zone !== live || (live >= SK_FIRST && (!physical || skIntField(physical, 's3k_act') !== act))) {
        throw Error('Input on a retired map at frame ' + frame.frame)
      }
    }
  }
  const legacyMenus = webParity && expected?.allowLegacyMenuReads && expected.archiveSha256 === undefined &&
    ticks.every(row => row.menuReads === undefined)
  for (const [index, row] of ticks.entries()) {
    const menu = row.before.mode === 'pause' || row.before.mode === 'options'
    if (!legacyMenus && (webParity && menu) !== (row.menuReads !== undefined))
      throw Error('Missing or misplaced menu read count')
    if (webParity && menu && !validMenuReads(row, live, samples)) {
      throw Error('Invalid menu read count at tick ' + row.tick)
    }
    for (const state of [row.before, row.after]) {
      if (typeof state.mode !== 'string' || !state.mode) throw Error('Missing mode at tick ' + row.tick)
      for (const key of fields) {
        if (!Object.hasOwn(state, key)) throw Error('Missing scoped field ' + key + ' at tick ' + row.tick)
      }
      if (Object.keys(state).length !== fields.size) throw Error('Unexpected scoped fields at tick ' + row.tick)
    }
    const frame = frames[row.frame - 1], input = samples[row.sample - 1], prior = ticks[index - 1]
    const nextTick = ticks[index + 1], nextFrame = frames[row.frame]
    const slot = (counts.get(row.frame) ?? 0) + 1
    // mirror stepper-browser's exact ran/owed counters across boot, awaited loads and clock resets
    let validTapeTick: boolean
    if (fixed) {
      validTapeTick = row.tapeTick === row.step
    } else if (!prior) {
      validTapeTick = row.tapeTick === frames[0].step
    } else {
      expectedRan += (prior.paidStep! - prior.step) + 1
      const crossed = skIntField(prior.before, 's3k_zone_index') !== live
      if (crossed) {
        const crossing = transfers[transferIndex - 1]
        const nextPriorFrame = frames[prior.frame]
        const resetStep = crossing?.resetStep
        if (!crossing || crossing.tick !== prior.tick || row.frame <= prior.frame || !nextPriorFrame ||
            nextPriorFrame.due !== 0 || !Number.isSafeInteger(resetStep) ||
            resetStep! < prior.paidStep! || resetStep! >= nextPriorFrame.step) {
          validTapeTick = false
        } else {
          if (resetStep === prior.paidStep!) expectedOwed = true
          expectedRan += Math.max(0, nextPriorFrame.step - Math.max(resetStep!, prior.paidStep! + 1))
          for (let f = prior.frame; f < row.frame - 1; f++) {
            if (expectedOwed && frames[f]?.due === 0) { expectedOwed = false; expectedRan++ }
          }
          validTapeTick = row.tapeTick === expectedRan + 1
        }
      } else {
        for (let f = prior.frame; f < row.frame - 1; f++) {
          if (expectedOwed && frames[f]?.due === 0) { expectedOwed = false; expectedRan++ }
        }
        validTapeTick = row.tapeTick === expectedRan + 1
      }
    }
    const beforeCarry = Object.hasOwn(row.before, 's3k_zone_carry') ? skIntField(row.before, 's3k_zone_carry') : 0
    const afterCarry = Object.hasOwn(row.after, 's3k_zone_carry') ? skIntField(row.after, 's3k_zone_carry') : 0
    if (!frame || frame.zone !== live || row.tick !== index + 1 || !Number.isSafeInteger(row.frame) ||
        row.frame < (prior?.frame ?? 1) || !Number.isSafeInteger(row.step) ||
        !Number.isSafeInteger(row.tapeTick) || !validTapeTick ||
        row.step !== (slot === 1 ? frame.step : prior?.paidStep) ||
        row.step < (prior?.step ?? 1) || row.step > steps || row.slot !== slot || row.due !== frame.due ||
        slot > row.due || input?.kind !== 'frame' || input.sample !== row.sample || input.frame !== row.frame || input.step > row.step ||
        skIntField(row.before, 's3k_zone_index') !== live || skIntField(row.before, 's3k_act') !== act ||
        (live < SK_FIRST && skIntField(input.physical, 's3k_act') !== act) ||
        (prior && skIntField(prior.before, 's3k_zone_index') === live && prior.after.mode !== row.before.mode) ||
        (prior && skIntField(prior.after, 's3k_character') !== skIntField(row.before, 's3k_character')) ||
        (row.before.mode !== 'title' && row.before.mode !== 'code_character' &&
          !Object.is(row.before.s3k_character, row.after.s3k_character)) ||
        (route.campaign && beforeCarry !== 0) ||
        (route.campaign && skIntField(row.before, 's3k_zone_index') === skIntField(row.after, 's3k_zone_index') &&
          afterCarry !== 0)) throw Error('Invalid simulation tick ' + row.tick)
    checkFrames(row.frame)
    counts.set(row.frame, slot)
    const list = ticksByFrame.get(row.frame)
    if (list) list.push(row)
    else ticksByFrame.set(row.frame, [row])
    if (fixed && row.paidStep !== undefined) throw Error('Unexpected HFR clock advance at simulation tick ' + row.tick)
    if (!fixed) {
      if (index < ticks.length - 1 || row.paidStep !== undefined) {
        const maxPaidStep = nextFrame
          ? Math.min(nextFrame.step - 1, nextTick?.step ?? steps)
          : (nextTick?.step ?? steps)
        if (!Number.isSafeInteger(row.paidStep) || row.paidStep! < row.step || row.paidStep! > maxPaidStep) {
          throw Error('Missing HFR clock advance at simulation tick ' + row.tick)
        }
      } else if (nextFrame) {
        throw Error('Missing HFR clock advance at simulation tick ' + row.tick)
      }
    }
    checkActiveMap(live, act, row.before, handoff)
    if (row.after.mode === 'options' && row.before.mode !== 'options') {
      if (row.before.mode !== 'title' && row.before.mode !== 'pause') throw Error('Invalid options entry at tick ' + row.tick)
      optionsReturn = row.before.mode
    }
    const transfer = transfers[transferIndex]
    const crossedHere = transfer?.tick === row.tick && transfer.zone !== live
    if (!crossedHere) checkActiveMap(live, skIntField(row.after, 's3k_act'), row.after, handoff)
    const mustCommit = crossedHere ? false : deferredCommit(live, act, row.after, row.tick)
    const hasLoad = skIntField(row.after, 'pending_load') === 1
    const canAwait = !crossedHere && (hasLoad || Boolean(row.commit) || mustCommit)
    tickCrossed.set(row.tick, crossedHere)
    tickMaySpanFixed.set(row.tick, crossedHere || canAwait)
    if (!fixed && row.paidStep === undefined && !canAwait) {
      throw Error('Missing HFR clock advance at simulation tick ' + row.tick)
    }
    if (!fixed && !canAwait && row.paidStep !== row.step) {
      throw Error('Delayed HFR clock advance without a wait at simulation tick ' + row.tick)
    }
    if (transfer?.tick === row.tick) {
      live = transfer.zone
      act = transfer.act
      const refused = crossedHere && !fixed && skGated(live) && act !== 1 &&
        skOpenedStep(samples, transfer) === undefined
      loadedAct = refused ? 1 : act
      transferIndex++
    } else {
      const afterAct = skIntField(row.after, 's3k_act')
      const selecting = ['title', 'acts', 'code'].includes(String(row.before.mode))
      const playing = ['play', 'pause', 'clear'].includes(String(row.after.mode))
      if (live >= SK_FIRST || playing || hasLoad || afterAct !== 1 || act !== 1) assertSkMap(live, afterAct, handoff)
      const zone = zones[live - 1]
      const character = skIntField(row.after, 's3k_character')
      const refused = !route.campaign && zone.id === 'death-egg' && row.before.mode === 'acts' &&
        character === 3 && row.after.mode === 'title' && !hasLoad
      if (!Number.isSafeInteger(afterAct) || (afterAct !== act && !(selecting && hasLoad || refused)) ||
          row.commit || (afterAct === 3 && (act !== 3 || hasLoad)) ||
          ((fixed ? index < ticks.length - 1 : row.paidStep !== undefined) && mustCommit)) {
        throw Error('Missing map change at tick ' + row.tick)
      }
      checkMenuLoad(row, live, afterAct, route.campaign, hasLoad, optionsReturn)
      // act select can confirm and return to title in one tick. the load still caps this frame
      if (!fixed && hasLoad && live >= SK_FIRST && zone.maps.length > 1 && loadedAct !== afterAct) {
        if (frame.capStep !== row.step || frame.cappedAt !== slot) throw Error('Uncapped menu load at tick ' + row.tick)
        retired.set(row.frame, slot)
      }
      if (hasLoad) loadedAct = afterAct
      act = afterAct
    }
    if (skIntField(row.after, 's3k_zone_index') !== live) throw Error('Unrecorded zone change at tick ' + row.tick)
  }
  if (transferIndex !== transfers.length) throw Error('Unmatched map transfer')
  checkFrames(frames.length)
  const crossByTick = new Map(transfers.filter(change => change.zone !== change.fromZone).map(change => [change.tick, change]))
  let localFrame = 0, localPaid = 0, expectedHfrFrameTicks = 0, cappedLastFrame = false
  for (const [index, frame] of frames.entries()) {
    const frameTicks = ticksByFrame.get(frame.frame) ?? []
    const lastInFrame = frameTicks.at(-1)
    const nextFrame = frames[index + 1]
    if (frame.frame !== index + 1 || !Number.isSafeInteger(frame.step) ||
        frame.step <= (frames[index - 1]?.step ?? 0) || frame.step > steps ||
        !Number.isInteger(frame.due) || frame.due < 0 || frame.due > maxDue || (fixed && frame.due !== 1) ||
        (!fixed && index === 0 && frame.due !== 0) ||
        (frame.zone >= SK_FIRST && !sampled.has(frame.frame)) ||
        (frame.due > 0 && !frameTicks.length) ||
        ((index < frames.length - 1 || lastInFrame?.paidStep !== undefined || fixed) &&
          frameTicks.length !== (retired.get(frame.frame) ?? frame.due))) {
      throw Error('Invalid frame or missing simulation tick at frame ' + frame.frame)
    }
    if (frame.capStep !== undefined && (fixed || !lastInFrame || !retired.has(frame.frame) || !Number.isSafeInteger(frame.capStep) ||
        frame.capStep < lastInFrame.step || frame.capStep > (lastInFrame.paidStep ?? steps) ||
        frame.cappedAt !== lastInFrame.slot || (!lastInFrame.commit && frame.capStep !== lastInFrame.step))) {
      throw Error('Invalid frame cap timing at frame ' + frame.frame)
    }
    // a local cap means the act changed. stage_load and stage_clones both finish before hfr_tick advances
    if (frame.capStep !== undefined && lastInFrame?.paidStep !== undefined &&
        !tickCrossed.get(lastInFrame.tick) && lastInFrame.paidStep < frame.capStep + 2) {
      throw Error('Map load ended before its awaited broadcasts at frame ' + frame.frame)
    }
    if (fixed) {
      if (frame.cappedAt !== undefined) throw Error('Unexpected cap at fixed-rate frame ' + frame.frame)
      for (const sim of frameTicks) {
        if (sim.slotValues !== undefined) {
          checkSlotValues(sim, ticks[sim.tick], fixed, {
            localFrame: 0, localPaid: 0, events: expected?.events, tapeTicks: expected?.tapeTicks,
          }, samples, ticks)
        }
      }
      if (!tickMaySpanFixed.get(lastInFrame!.tick)) {
        if (nextFrame ? nextFrame.step !== frame.step + 1 : frame.step !== steps) {
          throw Error('Observer stopped before terminal step ' + steps)
        }
      }
      continue
    }
    localFrame++
    if (frame.due === 0) {
      if (frame.cappedAt !== undefined) throw Error('Unexpected cap at idle frame ' + frame.frame)
      expectedHfrFrameTicks = 0
      cappedLastFrame = false
      if (nextFrame ? nextFrame.step !== frame.step + 1 : frame.step !== steps) {
        throw Error('Observer stopped before terminal step ' + steps)
      }
      continue
    }
    for (const sim of frameTicks) {
      if (sim.paidStep !== undefined) localPaid++
      if (sim.slotValues !== undefined) {
        checkSlotValues(sim, ticks[sim.tick], fixed, {
          localFrame, localPaid, initialFlags: ticks[0].before, events: expected?.events, tapeTicks: expected?.tapeTicks,
        }, samples, ticks)
      }
    }
    // each paid slot records the current budget, even if a later slot stops inside a load
    const recorded = frame.capStep !== undefined ? lastInFrame!.slot
      : frameTicks[0].paidStep !== undefined ? frame.due : undefined
    if (frame.cappedAt !== recorded) throw Error('Invalid frame cap at frame ' + frame.frame)
    if (lastInFrame!.paidStep !== undefined) {
      if (frame.cappedAt !== (retired.get(frame.frame) ?? frame.due)) {
        throw Error('Invalid frame cap at frame ' + frame.frame)
      }
      if (!tickCrossed.get(lastInFrame!.tick) || (!nextFrame && crossByTick.get(lastInFrame!.tick)?.resetStep === undefined)) {
        if (nextFrame ? nextFrame.step !== lastInFrame!.paidStep + 1 : lastInFrame!.paidStep !== steps) {
          throw Error('Observer stopped before terminal step ' + steps)
        }
      }
    }
    const frameCrossing = crossByTick.get(lastInFrame!.tick)
    // launch base polls at the start of each slot, with no extra frame polls between resets
    if (webParity && frame.zone < SK_FIRST && !frameCrossing && frameTicks.some(tick =>
      tick.before.mode === 'pause' || tick.before.mode === 'options')) {
      const polls = samples.slice(frameTicks[0].sample - 1, sampled.get(frame.frame)?.sample)
        .filter(read => read.kind === 'frame')
      if (polls.length !== frameTicks.length || polls.some((poll, i) => poll.sample !== frameTicks[i].sample ||
          poll.step !== frameTicks[i].step || poll.physical.mode !== frameTicks[i].before.mode) ||
          samples[frameTicks[0].sample - 2]?.frame === frame.frame)
        throw Error('Inconsistent launch base polls at frame ' + frame.frame)
    }
    if (webParity && frame.zone >= SK_FIRST && !frameCrossing) {
      const resets = skFrameResets(frameTicks, samples)
      if (!resets || !skPollPositions(frameTicks, resets, frameTicks.length).length)
        throw Error('Inconsistent control resets at frame ' + frame.frame)
    }
    if (frameCrossing && frameCrossing.resetStep !== undefined) {
      localFrame = 0
      localPaid = 0
      expectedHfrFrameTicks = 0
      cappedLastFrame = false
    } else {
      cappedLastFrame = frame.capStep !== undefined
      expectedHfrFrameTicks = cappedLastFrame ? frame.cappedAt! : frame.due
    }
  }
  checkTransfers(evidence, fixed, sampled, expected)
  checkTerminalStop(evidence, fixed, {localFrame, localPaid, expectedHfrFrameTicks, cappedLastFrame})
  const last = ticks.at(-1)!
  let terminal = fixed ? steps : last.tapeTick + ((last.paidStep ?? steps) - last.step)
  const crossing = transfers.at(-1)
  // only a same-step clock reset owes tape time on the following idle frame
  if (!fixed && frames.at(-1)!.due === 0 && (frames.length !== last.frame + 1 ||
      crossing?.tick !== last.tick || crossing.zone === crossing.fromZone || crossing.resetStep !== last.paidStep)) {
    throw Error('Unexpected idle frames after the final tick')
  }
  if (!fixed && crossing?.tick === last.tick && crossing.resetStep !== undefined) {
    // the old clock idles until reset. frame zero advances tape time, and a same-step reset owes one tick
    const first = frames[last.frame]
    terminal += Math.max(0, (first?.step ?? steps + 1) - Math.max(crossing.resetStep, last.paidStep! + 1))
    if (first && crossing.resetStep === last.paidStep) terminal++
  }
  if (terminal !== stop.tapeTick) throw Error('Replay stopped on the wrong tape tick')
  if (stop.fingerprint !== skFingerprint(evidence)) throw Error('Scoped replay stream fingerprint differs')
  if (JSON.stringify(evidence.checkpoints) !== JSON.stringify(skCheckpoints(ticks))) throw Error('Checkpoint evidence differs')
}
