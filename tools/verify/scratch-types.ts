// tools/verify/scratch-types.ts
// shared contracts, size caps, case catalog and static sb3 checks for scratch runtime verification

import {createHash} from 'node:crypto'
import {readFile, stat} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {basename, join, resolve} from 'node:path'
import {TIERS} from '../core/tiers.mjs'
import {toolkit} from '../core/toolkit-root.mjs'
import {scratchExtensionProblems} from '../core/turbowarp-extensions.mjs'

const require = createRequire(join(toolkit, 'package.json'))

// compact 6-zone campaign uses 5,000,000 json & <10,000,000 per asset; hydrocity standalone uses site tier 5 MiB / 10 MiB
export const COMPACT_SAVE_LIMIT = 5_000_000
export const COMPACT_ASSET_LIMIT = 10_000_000
export const HYDROCITY_SAVE_LIMIT = TIERS.site.hostLimits.projectJsonSentBytes ?? 5_242_880
export const HYDROCITY_ASSET_LIMIT = TIERS.site.hostLimits.assetBytes ?? 10_485_760
export const SCRATCH_LIST_LIMIT = 200_000
export const EXPECTED_CAMPAIGN_ACTS = 12
export const EXPECTED_CAMPAIGN_BOSSES = 13
export const SK_EXPECTED_GIANT_RINGS = 11
export const SK_SIMULATION_SPRITE = 'Campaign Simulation'
// minimum sustained-play ticks and displacement required for each stock &k map save
export const SK_PLAYED_MIN_TICKS = 60
export const SK_PLAYED_MIN_MOVE = 24
export const SK_DRIVE_TICKS = 30
export const SK_PLAYABLE_WAIT_STEPS = 2_500
// flight unlocks at age 50, before the same tick increments the stage clock
export const SK_FLIGHT_FIRST_TICK = 49

// 8-character v2 hand-off password codec matching engine/session/progress.py
export const V2_CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
export const V2_CODE_LENGTH = 8
export const V2_CODE_VERSION = 2
export const V2_CODE_SCORE_UNIT = 10_000
export const ZONE_ISSUER_LAUNCH_BASE = 5
export const ZONE_ISSUER_MUSHROOM_HILL = 6

export interface V2PasswordFields {
  issuer: number
  lives: number
  emeralds: number
  score: number
}

export interface EncodedV2Password {
  code: string
  glyphs: number[]
  issuer: number
  lives: number
  emeralds: number
  emeraldCount: number
  scoreUnits: number
  flooredScore: number
}

export interface DecodedV2Password {
  code: string
  valid: boolean
  checksumOk: boolean
  version: number
  issuer: number
  lives: number
  emeralds: number
  emeraldCount: number
  scoreUnits: number
  flooredScore: number
}

export function popcount7(mask: number): number {
  let n = mask & 0x7f
  let count = 0
  for (let i = 0; i < 7; i++) {
    count += n & 1
    n >>= 1
  }
  return count
}

// encode an 8-character v2 progress password matching s3k_code_encode in engine/session/progress.py
export function encodeV2Password(fields: V2PasswordFields): EncodedV2Password {
  const issuer = Math.trunc(fields.issuer)
  if (!Number.isInteger(issuer) || issuer < 0 || issuer > 31) {
    throw new Error('Expected v2 password issuer in 0..31, got ' + fields.issuer)
  }
  const lives = Math.max(1, Math.min(99, Math.trunc(fields.lives)))
  const emeralds = Math.trunc(fields.emeralds) & 0x7f
  const scoreUnits = Math.max(0, Math.min(1023, Math.floor(fields.score / V2_CODE_SCORE_UNIT)))
  const packed = ((((V2_CODE_VERSION * 32 + issuer) * 128 + lives) * 128 + emeralds) * 1024) + scoreUnits
  let n = packed * 256 + (packed % 251)
  const glyphs: number[] = []
  let code = ''
  for (let i = 0; i < V2_CODE_LENGTH; i++) {
    const digit = n % V2_CODE_ALPHABET.length
    n = Math.floor(n / V2_CODE_ALPHABET.length)
    glyphs.unshift(digit + 1)
    code = V2_CODE_ALPHABET[digit] + code
  }
  return {
    code,
    glyphs,
    issuer,
    lives,
    emeralds,
    emeraldCount: popcount7(emeralds),
    scoreUnits,
    flooredScore: scoreUnits * V2_CODE_SCORE_UNIT,
  }
}

// decode an 8-character v2 progress password matching s3k_code_decode in engine/session/progress.py
export function decodeV2Password(code: string): DecodedV2Password {
  const normalized = String(code ?? '').trim().toUpperCase()
  if (normalized.length !== V2_CODE_LENGTH) {
    return {
      code: normalized, valid: false, checksumOk: false, version: -1, issuer: -1,
      lives: 0, emeralds: 0, emeraldCount: 0, scoreUnits: 0, flooredScore: 0,
    }
  }
  let n = 0
  for (let i = 0; i < V2_CODE_LENGTH; i++) {
    const digit = V2_CODE_ALPHABET.indexOf(normalized[i])
    if (digit < 0) {
      return {
        code: normalized, valid: false, checksumOk: false, version: -1, issuer: -1,
        lives: 0, emeralds: 0, emeraldCount: 0, scoreUnits: 0, flooredScore: 0,
      }
    }
    n = n * V2_CODE_ALPHABET.length + digit
  }
  const checksum = n % 256
  n = Math.floor(n / 256)
  const checksumOk = checksum === (n % 251)
  const scoreUnits = n % 1024
  n = Math.floor(n / 1024)
  const emeralds = n % 128
  n = Math.floor(n / 128)
  const lives = n % 128
  n = Math.floor(n / 128)
  const issuer = n % 32
  const version = Math.floor(n / 32)
  const valid = checksumOk && version === V2_CODE_VERSION && lives >= 1 && lives <= 99
  return {
    code: normalized,
    valid,
    checksumOk,
    version,
    issuer,
    lives,
    emeralds,
    emeraldCount: popcount7(emeralds),
    scoreUnits,
    flooredScore: scoreUnits * V2_CODE_SCORE_UNIT,
  }
}

// the stock run and its receipt reader use the same seeds for ordinary exits and earned entry
export const SK_ROUTE_CARRY = {lives: 8, score: 123_450, s3k_next_life: 150_000, s3k_emeralds: 0b0101011, s3k_emerald_count: 4}
export const SK_ROUTE_SEVEN = {...SK_ROUTE_CARRY, s3k_emeralds: 127, s3k_emerald_count: 7}
export const SK_FBZ_HANDOFF = {
  lives: 5, score: 87_650, s3k_character: 1, s3k_next_life: 100_000, s3k_emeralds: 0b0010111, s3k_emerald_count: 4,
}
export const SK_ROUTE_ARENA = {rings: 137, s3k_life_flags: 2, s3k_zone_emerald: 1, s3k_timer_ticks: 4321}
// first placement in the mushroom hill act 1 giant ring diagnostic, including its high bit
export const SK_ROUTE_RING_SUBTYPE = 129
export const SK_TIME_OVER = 10 * 60 * 60 - 1
export const SK_BELOW_SEVEN = encodeV2Password({issuer: 12, emeralds: 0x7e, lives: 5, score: 60_000})

export function skRoutePassword(zone: {issuer: number, requiredEmeralds?: number}) {
  return encodeV2Password({issuer: zone.issuer - 1, emeralds: zone.requiredEmeralds ?? 5, score: 42_200, lives: 6})
}

// compare both sides to the seed so a reset on either side cannot match default progress
export function carriesProgress(before: Record<string, unknown>, after: Record<string, unknown>,
  expected: typeof SK_ROUTE_CARRY & {s3k_character: number}) {
  return Object.entries(expected).every(([name, value]) => Number.isSafeInteger(value)
    && (before?.[name] === value || before?.[name] === String(value)) && after?.[name] === before[name])
}

// 1-based indices inside Stage's `scene registers` list for compact fields not stored as standalone variables
export const COMPACT_SCENE_REGISTERS: Readonly<Record<string, number>> = Object.freeze({
  score: 61,
  obj_boss_hp: 138,
  icz_outro_ready: 762,
})

export const COMPACT_STATE_FIELDS = Object.freeze([
  'campaign phase', 'campaign act index', 'campaign menu pick', 'stage_ticks', 'player_x', 'player_y', 'vx', 'vy',
  'grounded', 'rolling', 'ground_speed', 'camera_x', 'camera_y', 's3k_collision_plane', 'obj_standing',
  'obj_controlled', 's3k_dead', 'deaths', 'rings', 'lives', 's3k_act', 's3k_act_shown', 's3k_display_act',
  's3k_water_visual_y', 'mode', 'score', 's3k_transition_state', 'obj_boss_started', 'obj_boss_hp',
  'obj_boss_defeated', 'icz_outro_ready',
])

export const HYDROCITY_STATE_FIELDS = Object.freeze([
  'mode', 's3k_act', 'stage_ticks', 'player_x', 'player_y', 'vx', 'vy', 'grounded', 'rings', 'score', 'lives',
  'deaths', 's3k_transition_state', 'obj_boss_hp', 'obj_boss_defeated', 'player_pose',
])

export const SK_STATE_FIELDS = Object.freeze([
  's3k_zone_index', 's3k_zone_pick', 's3k_ddz_entry', 's3k_ddz_active', 's3k_respawns', 's3k_saved_act',
  's3k_ending_character', 's3k_ending_complete', 's3k_ending_ticks',
  'sk_resident_map', 'sk_resident_act', 'obj_row_count', 's3k_over_ticks',
  'mode', 'title_row', 'act_row', 's3k_act', 's3k_act_shown', 'stage_ticks', 's3k_timer_ticks',
  's3k_character', 's3k_char', 's3k_char_state', 's3k_char_timer', 's3k_char_attack',
  's3k_sidekick', 's3k_assist', 's3k_p2_player_x', 's3k_p2_player_y', 's3k_p2_grounded',
  'player_x', 'player_y', 'vx', 'vy', 'grounded', 'rolling', 'ground_speed', 'camera_x', 'camera_y',
  'rings', 'lives', 'score', 'deaths', 's3k_dead', 's3k_over', 's3k_time_over',
  's3k_emeralds', 's3k_emerald_count', 's3k_zone_emerald', 's3k_ring_hold',
  's3k_code', 's3k_code_ok', 's3k_code_shake', 's3k_transition_state', 's3k_transition_lock',
  'pending_load', 's3k_ctrl_locked', 's3k_player_hold', 'ddz_flight', 'ddz_fall', 'obj_boss_phase', 'lrz_phase',
  's3k_held_right', 's3k_held_up', 'hurt_active',
  'obj_standing', 'obj_controlled', 'obj_boss_controlled', 'obj_checkpoint_number',
  'checkpoint_x', 'checkpoint_y', 'mhz_season', 'mhz_cap_clock', 'mhz_vine_row',
  'mhz_intro_mode', 'mhz_intro_state', 'mhz_intro_carry', 'mhz2_bg_routine', 'mhz2_custom_active',
])

// keep trace rows in the same order as the comparison reference
export const CAMPAIGN_TRACE_FIELDS = Object.freeze([
  'campaign act index', 'stage_ticks', 'player_x', 'player_y', 'vx', 'vy', 'grounded', 'obj_standing',
  'obj_controlled', 's3k_dead', 'deaths', 'rings', 'lives', 'score', 'obj_boss_hp', 'obj_boss_defeated',
  's3k_transition_state', 's3k_act_shown', 'campaign phase', 'boost', 's3k_hurt_ticks',
])

export type GlMode = 'gl-egl' | 'swiftshader'
export type CampaignProfile = 'default' | 'sk'
export type CaseTarget = 'compact' | 'hydrocity' | 'sk'
export type CaseEngine = 'stock' | 'turbowarp' | 'editor'
export type CaseStatus = 'passed' | 'failed' | 'incomplete'

export interface CaseSpec {
  id: string
  target: CaseTarget
  engine: CaseEngine
  saveLimit: number
  assetLimit: number
  description: string
  requiredFlags: readonly string[]
  optionalFlags: readonly string[]
}

export const CASE_SPECS: readonly CaseSpec[] = Object.freeze([
  {
    id: 'compact-stock-movement',
    target: 'compact',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'real browser stock vm + renderer load, fresh/played 5,000,000 cap, opening movement and green flag restart movement',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'compact-optical-loading',
    target: 'compact',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'real browser stock vm optical loading across all 12 acts, hidden sheets, byte integrity, 5,000,000 mid/post cap and mid-transfer restart recovery',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl', '--cpu-throttle'],
  },
  {
    id: 'compact-save-reopen',
    target: 'compact',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'fresh and played sb3 exports reopened in clean stock vm with persisted state comparison and post-reopen green flag restart movement',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'compact-transition-tally',
    target: 'compact',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'real browser stock vm act boss, results tally and act-handoff optical transition save-size samples against the 5,000,000 cap',
    requiredFlags: ['--compact', '--campaign-keys'],
    optionalFlags: ['--manifest', '--gl', '--transition-act', '--campaign-reference'],
  },
  {
    id: 'compact-campaign-tw',
    target: 'compact',
    engine: 'turbowarp',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'distinct turbowarp route full 12 acts and 13 bosses replay, transition/tally save samples, per-act checkpoints, terminal state and reference comparison',
    requiredFlags: ['--compact', '--campaign-keys', '--campaign-reference'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'compact-editor-graph',
    target: 'compact',
    engine: 'editor',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'toolkit admission/schema/graph/round-trip plus offline scratch-blocks mount, block move edit, sb3 save and clean reopen',
    requiredFlags: ['--compact'],
    optionalFlags: ['--gl'],
  },
  {
    id: 'hydrocity-stock-cover',
    target: 'hydrocity',
    engine: 'stock',
    saveLimit: HYDROCITY_SAVE_LIMIT,
    assetLimit: HYDROCITY_ASSET_LIMIT,
    description: 'real browser stock vm hydrocity standalone cover, 5,242,880 cap, movement, act1-boss-skip tally/transition samples, cover restore, clean reopen and green flag restart',
    requiredFlags: ['--hydrocity'],
    optionalFlags: ['--gl'],
  },
  {
    id: 'hydrocity-editor-graph',
    target: 'hydrocity',
    engine: 'editor',
    saveLimit: HYDROCITY_SAVE_LIMIT,
    assetLimit: HYDROCITY_ASSET_LIMIT,
    description: 'toolkit admission/schema/graph/round-trip plus offline scratch-blocks mount of hydrocity standalone, move edit, 5,242,880 save and clean reopen',
    requiredFlags: ['--hydrocity'],
    optionalFlags: ['--gl'],
  },
])

export const SK_CASE_SPECS: readonly CaseSpec[] = Object.freeze([
  {
    id: 'sk-stock-characters',
    target: 'sk',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'stock scratch &k title character select, all four modes, combined lock-on opening incl knuckles route, movement, abilities, tails sidekick and 5,000,000 cap',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'sk-stock-gameplay',
    target: 'sk',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'stock scratch &k new/password starts (issuer 5->mhz, issuer 6->fbz), both acts, cap, vine, 11 giant rings/emerald, terrain/checkpoint events, end states and limits',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'sk-stock-routes',
    target: 'sk',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'stock &k selector, passwords, private map transfers, terminal routes, sustained play and reopened per-map saves',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'sk-save-reopen',
    target: 'sk',
    engine: 'stock',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'fresh, loading, active and played &k sb3 exports reopened in clean stock vm with persisted state comparison, 5,000,000 cap and green flag restart movement',
    requiredFlags: ['--compact'],
    optionalFlags: ['--manifest', '--gl'],
  },
  {
    id: 'sk-editor-graph',
    target: 'sk',
    engine: 'editor',
    saveLimit: COMPACT_SAVE_LIMIT,
    assetLimit: COMPACT_ASSET_LIMIT,
    description: 'toolkit compact-media admission/schema/graph/round-trip plus offline scratch-blocks mount of &k simulation and characters sprites, move edit, 5,000,000 save and clean reopen',
    requiredFlags: ['--compact'],
    optionalFlags: ['--gl'],
  },
])

export type SlotEntry = [number, number, string]
export type SlotMap = Record<string, SlotEntry>
export type CampaignEdge = [number, string, boolean]

export interface CaseRunContext {
  signal: AbortSignal
  disconnectError?: Error
  stillConnected?: () => boolean
  throwIfAborted: () => void
  trackCleanup: (fn: () => Promise<void> | void) => () => void
}

export interface CliOptions {
  campaign: CampaignProfile
  prototype?: boolean
  cases: string[]
  list: boolean
  out: string
  compact?: string
  hydrocity?: string
  campaignKeys?: string
  campaignReference?: string
  manifest?: string
  gl: GlMode
  cpuThrottle: number
  timeoutMs: number
  transitionAct: number
}

export interface SaveSample {
  label: string
  phase: string
  act: number
  tick: number
  transitionState: number
  bytes: number
  headroom: number
  withinLimit: boolean
}

export interface SkSaveSample extends SaveSample {
  zoneIndex: number
  character: number
}

export interface SkFrameDigest {
  sha256: string
  nonEmpty: boolean
  nonBlackPixels: number
  width: number
  height: number
}

export interface SkPlayedMapSave<TSaved = unknown, TReopened = unknown> {
  key: string
  zone: string
  zoneIndex: number
  mapIndex: number
  act: number
  mode: number
  before: Record<string, unknown>
  driven: Record<string, unknown>
  after: Record<string, unknown>
  frameBefore: SkFrameDigest
  frameAfter: SkFrameDigest
  elapsedTicks: number
  distance: number
  sample: SkSaveSample
  saved: TSaved
  reopened: TReopened
}

const flag = (value: unknown, on: boolean) => value === on || value === Number(on) || value === String(Number(on))
const numeric = (value: unknown) => typeof value === 'number' ||
  (typeof value === 'string' && value.trim() !== '') ? Number(value) : NaN

function stockIdentity(raw: unknown) {
  const value = numeric(raw)
  return Number.isSafeInteger(value) && !Object.is(value, -0) && String(raw) === String(value) ? value : NaN
}

// the stock renderer uses the native stage at device scale 1
export function skStockFrame(frame: SkFrameDigest): boolean {
  return frame?.nonEmpty === true && frame.width === 480 && frame.height === 360
    && typeof frame.sha256 === 'string' && /^[a-f0-9]{64}$/.test(frame.sha256)
    && Number.isSafeInteger(frame.nonBlackPixels) && frame.nonBlackPixels > 0
    && frame.nonBlackPixels <= frame.width * frame.height
}

export function skStockFrames(before: SkFrameDigest, after: SkFrameDigest): boolean {
  return skStockFrame(before) && skStockFrame(after) && before.sha256 !== after.sha256
}

// the launch base password rounds down to 120000. walking right must not reset that progress
export function skSaveProgress(free: Record<string, unknown>, after: Record<string, unknown>) {
  const start = numeric(free.stage_ticks), elapsed = numeric(after.stage_ticks) - start
  return Number.isSafeInteger(start) && start >= 2 && (elapsed === 120 || elapsed === 121)
    && numeric(free.lives) === 7 && numeric(free.score) === 120000
    && [free, after].every(state => {
      const score = numeric(state.score), lives = numeric(state.lives)
      return Number.isSafeInteger(score) && score >= 120000 && score <= 9_999_990
        && Number.isSafeInteger(lives) && lives >= 7 && lives <= 99
        && numeric(state.s3k_next_life) === (Math.floor(score / 50000) + 1) * 50000
        && numeric(state.s3k_emeralds) === 0b0101011 && numeric(state.s3k_emerald_count) === 4
    })
}

// the prototype advances directly from the last played save to the flying battery clear panel
export function skStandaloneExit(row: Record<string, any>, played: Record<string, unknown>, issuer: number): boolean {
  const lives = numeric(played?.lives), score = numeric(played?.score), emeralds = numeric(played?.s3k_emeralds)
  return row?.from === 'flying-battery' && row.issuer === issuer && Number.isInteger(issuer) && issuer >= 0 && issuer <= 31
    && Number.isSafeInteger(lives) && lives > 0 && lives <= 99
    && Number.isSafeInteger(score) && score >= 0 && score <= 9_999_990
    && Number.isSafeInteger(emeralds) && emeralds >= 0 && emeralds <= 127
    && row.standaloneCode === encodeV2Password({issuer, lives, score, emeralds}).code
}

export function skStockCapacity(capacity: Record<string, any>, bound: number): boolean {
  return Number.isSafeInteger(bound) && bound > 0 && bound <= 300 && capacity?.simulationClones === 1
    && Number.isSafeInteger(capacity.clones) && capacity.clones >= 1 && capacity.clones <= bound
    && capacity.overflow === '' && Number.isSafeInteger(capacity.mutations) && capacity.mutations > 0
    && Number.isSafeInteger(capacity.listItems) && capacity.listItems > 0 && capacity.listItems <= SCRATCH_LIST_LIMIT
}

// the saved sprite has no resident map until its new simulation clone opens the archive
export function skStockRestart(restart: Record<string, any>, bound: number, prototype: boolean): boolean {
  const {retained, title, free, driven, after, switchLock, maxList, frame, moved} = restart
  // open level archive runs before the green flag resets the saved session
  if (!Array.isArray(restart.loads) || restart.loads.length !== 1 ||
      restart.loads[0]?.key !== 'mushroom-hill/1') return false
  const {progress, records, batches, items} = restart.loads[0]
  const peak = restart.transferPeak
  // the flag resets the zone and act before the loader runs, but keeps the saved character until reset_session
  const character = stockIdentity(retained?.s3k_character)
  const sameEntry = (sample: SkSaveSample) => sample?.zoneIndex === 1 && sample.act === 1 && Object.is(sample.character, character)
  if (![0, 1, 2, 3].includes(character) || !sameEntry(peak) ||
      !Array.isArray(restart.samples) || !restart.samples.length || !restart.samples.every(sameEntry)) return false
  if (!Array.isArray(records) || !records.length ||
      !records.every((id, i) => Number.isSafeInteger(id) && id > 0 && id === records[0] + i) ||
      !Number.isSafeInteger(restart.records) || restart.records < records.length ||
      !Number.isSafeInteger(batches) || batches < 1 || !Number.isSafeInteger(items) || items < 1 ||
      peak?.withinLimit !== true || !Number.isSafeInteger(peak.bytes) || peak.bytes < 1 ||
      peak.bytes > COMPACT_SAVE_LIMIT || peak.headroom !== COMPACT_SAVE_LIMIT - peak.bytes) return false
  if (!progress || ![progress.lives, progress.score, progress.emeralds].every(Number.isSafeInteger)
      || progress.lives < 1 || progress.lives > 99 || progress.score < 0 || progress.score > 9_999_990
      || progress.emeralds < 0 || progress.emeralds > 127
      || numeric(retained?.s3k_emerald_count) !== progress.emeralds.toString(2).split('1').length - 1
      || progress.lives !== numeric(retained?.lives) || progress.score !== numeric(retained?.score)
      || progress.emeralds !== numeric(retained?.s3k_emeralds)) return false
  const motion = switchLock === undefined ? [free, driven, after] : [free, driven, after, switchLock]
  // the right-only walk to the first switch earns no points, lives or checkpoints
  const cleared = ['score', 's3k_emeralds', 's3k_emerald_count', 's3k_zone_emerald', 's3k_life_flags',
    's3k_saved_timer', 'obj_checkpoint_number']
  // an interrupted chase transfer can retain the entry flag until the green flag resets it
  const entry = retained.s3k_ddz_entry
  if (prototype ? entry !== undefined : !flag(entry, false) && !flag(entry, true)) return false
  for (const state of [title, ...motion]) {
    if (numeric(state?.lives) !== 3 || numeric(state.s3k_next_life) !== 50000 ||
        (prototype ? state.s3k_ddz_entry !== undefined : !flag(state.s3k_ddz_entry, false)) ||
        !cleared.every(name => numeric(state[name]) === 0)) return false
  }
  if (stockIdentity(retained?.sk_resident_map) !== 0 || stockIdentity(retained?.sk_resident_act) !== 0 ||
      title?.mode !== 'title' || stockIdentity(title.s3k_character) !== 0 || ![title, ...motion].every(state =>
        stockIdentity(state?.s3k_zone_index) === 1 && stockIdentity(state.s3k_act) === 1 &&
        stockIdentity(state.sk_resident_map) === 1 && stockIdentity(state.sk_resident_act) === 1)) return false
  if (!motion.every(state => state.mode === 'play' && stockIdentity(state.s3k_character) === 1
      && Number.isSafeInteger(numeric(state.stage_ticks)) && numeric(state.stage_ticks) >= 2
      && Number.isFinite(numeric(state.player_x)) && numeric(state.deaths) === 0
      && [state.s3k_dead, state.s3k_over, state.s3k_transition_state, state.pending_load].every(v => flag(v, false))))
    return false
  // a mid-frame yield can leave one tick before the next full two-tick stock frame
  const driveTicks = numeric(driven.stage_ticks) - numeric(free.stage_ticks)
  if (driveTicks < SK_DRIVE_TICKS || driveTicks > SK_DRIVE_TICKS + 1) return false
  // the switch controller clears the logical pad and pins x at the trigger until handback
  const locked = flag(after.s3k_ctrl_locked, true)
  const elapsed = numeric(after.stage_ticks) - numeric(free.stage_ticks)
  const phase = numeric(after.mhz_a1_phase), x = numeric(after.player_x)
  if (locked ? ![2, 4, 6, 8, 10, 12].includes(phase) || Math.floor(x) !== 0x389 : phase !== 2) return false
  // the VM can yield between setting the lock, clearing the pad and advancing phase 2
  if (phase === 2 && x >= 0x389) {
    const delta = numeric(switchLock?.stage_ticks) - numeric(after.stage_ticks)
    const nextPhase = numeric(switchLock?.mhz_a1_phase)
    // after a post-physics yield in slot two, finish that tick and allow one full stock frame
    const maxDelta = !locked && elapsed === 120 ? 3 : 2
    if (delta < 1 || delta > maxDelta || ![4, 6].includes(nextPhase) ||
        !flag(switchLock.s3k_ctrl_locked, true) || !flag(switchLock.s3k_held_right, false) ||
        Math.floor(numeric(switchLock.player_x)) !== 0x389) return false
  } else if (switchLock !== undefined) return false
  return flag(free.grounded, true) && motion.every(state =>
    [state.mhz_intro_carry, state.obj_controlled, state.obj_boss_controlled, state.s3k_player_hold, state.s3k_held_up]
      .every(v => flag(v, false)))
    && flag(free.s3k_ctrl_locked, false) && flag(driven.s3k_ctrl_locked, false)
    && flag(driven.s3k_held_right, true) && numeric(driven.player_x) > numeric(free.player_x)
    && (locked || flag(after.s3k_ctrl_locked, false))
    && (flag(after.s3k_held_right, !locked) || locked && phase === 2 && flag(after.s3k_held_right, true))
    && elapsed >= 120 && elapsed <= 121
    && numeric(after.player_x) > numeric(free.player_x) + 80 && skStockFrames(frame, moved)
    && skStockCapacity(restart.capacity, bound) && restart.contextLost === false
    && Number.isSafeInteger(restart.bytes) && restart.bytes > 0 && restart.bytes <= COMPACT_SAVE_LIMIT
    && Number.isSafeInteger(maxList?.length) && maxList.length > 0 && maxList.length <= SCRATCH_LIST_LIMIT
    && typeof maxList.target === 'string' && maxList.target.length > 0
    && typeof maxList.list === 'string' && maxList.list.length > 0
}

// progress recorded at the end of a drive must survive export and reopening unchanged
export const SK_PLAYED_PROGRESS = [
  'lives', 'score', 's3k_emeralds', 's3k_emerald_count', 's3k_saved_timer', 's3k_timer_ticks',
  's3k_ring_hold', 's3k_zone_emerald', 'rings', 's3k_life_flags', 's3k_next_life',
] as const

// each score threshold and newly paid ring milestone grants a life unless the counter is full
function playedLives(state: Record<string, unknown>, previous: Record<string, unknown>, next?: Record<string, unknown>) {
  const threshold = stockIdentity(state.s3k_next_life), last = stockIdentity(previous.s3k_next_life)
  const flags = stockIdentity(state.s3k_life_flags), prior = stockIdentity(previous.s3k_life_flags)
  const rings = stockIdentity(state.rings)
  if (![0, 2, 6].includes(flags) || !(rings >= 0 && rings <= 999) ||
      !(threshold >= 50_000 && threshold % 50_000 === 0 && threshold >= last) ||
      threshold > numeric(state.score) + 50_000) return false
  if (state === previous) return true
  // stock can yield before the life procedure finishes. require the next sample to confirm any pending award
  const dueFlags = (rings >= 100 ? 2 : 0) | (rings >= 200 && ((prior & 2) || next) ? 4 : 0)
  const newFlags = (paid: number, old: number) => [2, 4].filter(bit => (paid & bit) && !(old & bit)).length
  const owed = numeric(previous.lives) + (threshold - last) / 50_000 + newFlags(flags, prior)
  if (threshold > numeric(state.score) && !(dueFlags & ~flags) && numeric(state.lives) >= Math.min(99, owed)) return true
  if (!next || numeric(state.lives) < Math.min(99, owed - 1)) return false
  // losing rings clears the flags, but the earlier credit still counts alongside any later score award
  const nextThreshold = stockIdentity(next.s3k_next_life)
  const later = (nextThreshold - threshold) / 50_000 + newFlags(stockIdentity(next.s3k_life_flags) | dueFlags, flags)
  return nextThreshold > numeric(state.score) && numeric(next.lives) >= Math.min(99, owed + later)
}

// a checkpoint can catch up to the live clock, but neither clock can rewind during uninterrupted play
function playedClocks(state: Record<string, unknown>, previous: Record<string, unknown>, frozen = 0) {
  const timer = stockIdentity(state.s3k_timer_ticks), oldTimer = stockIdentity(previous.s3k_timer_ticks)
  const saved = stockIdentity(state.s3k_saved_timer), oldSaved = stockIdentity(previous.s3k_saved_timer)
  const elapsed = numeric(state.stage_ticks) - numeric(previous.stage_ticks)
  return oldSaved >= 0 && oldSaved <= oldTimer && (saved === oldSaved || saved >= oldTimer) && saved <= timer &&
    timer >= oldTimer && timer <= SK_TIME_OVER && timer - oldTimer <= elapsed - frozen
}

// the opening starts with 50 rings. the first of 61 drain steps runs at age 24, before the stage tick advances
function flightRings(state: Record<string, unknown>, previous: Record<string, unknown>) {
  const tick = numeric(state.stage_ticks), elapsed = tick - numeric(previous.stage_ticks)
  const drains = Math.max(0, Math.floor((tick - 23) / 61))
  const possible = Math.min(drains, Math.ceil((elapsed + 1) / 61))
  return stockIdentity(state.rings) >= Math.max(1, 50 - drains, stockIdentity(previous.rings) - possible)
}

// longer waits can span several giant rings. each award fills the lowest free bit
export function skWaitProgress(observed: Record<string, unknown>, before: Record<string, unknown>, flight = false,
  driven?: Record<string, unknown>) {
  let mask = stockIdentity(observed.s3k_emeralds)
  const earned = stockIdentity(before.s3k_emerald_count) - stockIdentity(observed.s3k_emerald_count)
  if (!(mask >= 0 && mask <= 127 && earned >= 0 && earned <= 7)) return false
  const zone = flag(observed.s3k_zone_emerald, true)
  const hold = stockIdentity(observed.s3k_ring_hold)
  if (!(hold >= 0 && hold <= 221) || hold > 0 && (!zone || !mask) || stockIdentity(before.s3k_ring_hold) !== 0)
    return false
  if (flight && (!flightRings(observed, observed) || !flightRings(before, observed))) return false
  // the last hold tick can run the hud clock. each new award freezes its contact tick too
  const frozen = Math.max(0, hold - 1) + 221 * earned
  for (let i = 0; i < earned; i++) mask |= mask + 1
  return mask === stockIdentity(before.s3k_emeralds) && (zone || flag(observed.s3k_zone_emerald, false)) &&
    flag(before.s3k_zone_emerald, zone || earned > 0) && playedClocks(before, observed, frozen) &&
    playedLives(observed, observed) && playedLives(before, observed, driven) &&
    stockIdentity(before.lives) >= stockIdentity(observed.lives) && stockIdentity(before.score) >= stockIdentity(observed.score) &&
    stockIdentity(before.deaths) === stockIdentity(observed.deaths)
}

// a sustained drive never restarts the act or spends lives, points or earned emeralds
function playedProgress(state: Record<string, unknown>, previous: Record<string, unknown>, initial: number,
  next?: Record<string, unknown>) {
  const lives = stockIdentity(state.lives), score = stockIdentity(state.score)
  const mask = stockIdentity(state.s3k_emeralds), prior = stockIdentity(previous.s3k_emeralds)
  const hold = stockIdentity(state.s3k_ring_hold), oldHold = stockIdentity(previous.s3k_ring_hold)
  const elapsed = numeric(state.stage_ticks) - numeric(previous.stage_ticks)
  const zone = flag(state.s3k_zone_emerald, true)
  // a partial award must finish at this position without an intervening hud tick
  const awarding = !!next && zone && hold === 0 && (mask !== prior || !flag(previous.s3k_zone_emerald, true)) &&
    numeric(next.s3k_emeralds) === (prior | (prior + 1)) && numeric(next.player_x) === numeric(state.player_x) &&
    numeric(next.s3k_timer_ticks) === numeric(state.s3k_timer_ticks) &&
    [221, 222].includes(numeric(next.s3k_ring_hold) + numeric(next.stage_ticks) - numeric(state.stage_ticks))
  if (!playedLives(state, previous, next) || !(hold >= 0 && hold <= 221) ||
      (zone ? mask === 0 && !awarding : !flag(state.s3k_zone_emerald, false) || hold > 0)) return false
  // the last hold tick can advance the clock. ticks wholly inside the hold cannot
  const frozen = Math.min(elapsed, Math.max(0, oldHold - 1)) + (mask !== prior && !awarding ? 221 - hold : 0)
  if (!playedClocks(state, previous, frozen) ||
      oldHold > elapsed && numeric(state.player_x) !== numeric(previous.player_x)) return false
  if (mask !== prior) {
    if (oldHold > elapsed || !zone || !awarding && hold < 221 - elapsed + oldHold) return false
  } else if ((!awarding && zone !== flag(previous.s3k_zone_emerald, true)) ||
      hold > Math.max(0, oldHold - elapsed + 1) || hold < oldHold - elapsed - 1) return false
  // the ring hold outlasts the whole drive. only the lowest free bit can be awarded
  return lives >= 1 && lives <= 99 && lives >= numeric(previous.lives)
    && score >= 0 && score <= 9_999_990 && score % 10 === 0 && score >= numeric(previous.score)
    && mask >= 0 && mask <= 127 && (mask & prior) === prior && (mask === initial || mask === (initial | (initial + 1)))
    && (stockIdentity(state.s3k_emerald_count) === mask.toString(2).replaceAll('0', '').length ||
      awarding && mask !== prior && stockIdentity(state.s3k_emerald_count) === stockIdentity(previous.s3k_emerald_count))
}

// check the sampled controls as well as motion. doomsday scrolls horizontally even without a key
export function skPlayedInput(key: string, before: Record<string, unknown>, driven: Record<string, unknown>,
  after: Record<string, unknown>): boolean {
  if (!before || !driven || !after || stockIdentity(before.s3k_ring_hold) !== 0) return false
  const flight = key === 'doomsday/1'
  if (flight) {
    const [first, middle, last] = [before, driven, after].map(state => stockIdentity(state.obj_boss_phase))
    // the opening unlocks flight at phase 1 and the rescue locks it again at phase 7
    if (numeric(before.stage_ticks) < SK_FLIGHT_FIRST_TICK || ![0, 1].includes(stockIdentity(before.s3k_character)) ||
        !(first >= 1 && first <= middle && middle <= last && last <= 6)) return false
  }
  if (key === 'death-egg/1' && numeric(before.ground_speed) !== 0) return false
  if (!flight && (!Number.isFinite(numeric(driven.player_x)) || !(numeric(driven.player_x) > numeric(before.player_x))))
    return false
  if (!flag(driven.s3k_held_right, true) || !flag(driven.s3k_held_up, false)
      || !flag(after.s3k_held_right, false) || !flag(after.s3k_held_up, flight)
      || !Number.isSafeInteger(numeric(before.deaths)) || numeric(before.deaths) < 0) return false
  const identity = ['s3k_zone_index', 's3k_act', 'sk_resident_map', 'sk_resident_act', 's3k_character']
  if (!identity.every(name => {
    const value = stockIdentity(before[name])
    return name === 's3k_character' ? value >= 0 && value <= 3 : value > 0
  })) return false
  let previous = before
  const initialEmeralds = stockIdentity(before.s3k_emeralds)
  for (const state of [before, driven, after]) {
    if (state.mode !== 'play' || !Number.isSafeInteger(numeric(state.stage_ticks)) || numeric(state.stage_ticks) < 0 ||
        !playedProgress(state, previous, initialEmeralds, state === driven ? after : undefined) ||
        numeric(state.deaths) !== numeric(before.deaths) ||
        !identity.every(name => Object.is(state[name], before[name])) ||
        !flag(state.obj_controlled, flight) || !flag(state.obj_boss_controlled, flight) ||
        (flight && (!flightRings(state, previous) || !flightRings(state, before) ||
          !flag(state.ddz_flight, true) || !flag(state.ddz_fall, false) ||
          !flag(state.s3k_ddz_active, true) || !flag(state.s3k_ddz_entry, false) ||
          numeric(state.s3k_emeralds) !== 127 || numeric(state.s3k_emerald_count) !== 7)) ||
        ![state.pending_load, state.hurt_active, state.s3k_dead, state.s3k_over, state.s3k_transition_state,
          state.s3k_transition_lock, state.s3k_ctrl_locked, state.s3k_player_hold].every(v => flag(v, false))) return false
    // if the middle snapshot caught the mask write, the next leg starts with its full hold
    previous = state === driven && numeric(driven.s3k_emeralds) !== initialEmeralds && numeric(driven.s3k_ring_hold) === 0
      ? {...state, s3k_ring_hold: 221} : state
  }
  // each wait stops on the first stock step that reaches its own target, at most one tick late
  const drive = numeric(driven.stage_ticks) - numeric(before.stage_ticks)
  const release = numeric(after.stage_ticks) - numeric(driven.stage_ticks)
  const releaseTarget = SK_PLAYED_MIN_TICKS - SK_DRIVE_TICKS
  const axis = flight ? 'player_y' : 'player_x'
  const start = flight ? driven : before
  return drive >= SK_DRIVE_TICKS && drive <= SK_DRIVE_TICKS + 1 &&
    release >= releaseTarget && release <= releaseTarget + 1 &&
    Number.isFinite(numeric(start[axis])) && Number.isFinite(numeric(after[axis])) &&
    numeric(after[axis]) - numeric(start[axis]) >= SK_PLAYED_MIN_MOVE &&
    (!flight || numeric(after.player_y) - numeric(before.player_y) >= SK_PLAYED_MIN_MOVE)
}

export function skPlayedCharacter(modes: readonly number[]): number {
  return modes.includes(1) ? 1 : modes[0]
}

export function skPlayedSaveName(mapKey: string): string {
  return 'played-' + mapKey.replace('/', '-')
}

export interface StaticArchiveSummary {
  path: string
  sha256: string
  archiveBytes: number
  projectJsonBytes: number
  projectJsonSha256: string
  targetCount: number
  assetCount: number
  largestAsset: {name: string, bytes: number}
  maxListLength: {target: string, list: string, length: number}
  extensionProblems: string[]
  withinSaveLimit: boolean
  withinAssetLimit: boolean
  withinListLimit: boolean
}

export interface CaseResult {
  caseId: string
  target: CaseTarget
  engine: CaseEngine
  status: CaseStatus
  passed: boolean
  incomplete: boolean
  durationMs: number
  saveLimit: number
  assetLimit: number
  archive?: string
  archiveSha256?: string
  errors: string[]
  checks: Record<string, boolean>
  evidence: Record<string, unknown>
}

export interface SuiteReport {
  schemaVersion: 1
  startedAt: string
  finishedAt: string
  durationMs: number
  status: CaseStatus
  passed: boolean
  incomplete: boolean
  requestedCases: string[]
  completedCases: string[]
  failedCases: string[]
  incompleteCases: string[]
  options: Omit<CliOptions, 'list'>
  results: CaseResult[]
}

export function sha256(bytes: Uint8Array | string): string {
  return createHash('sha256').update(bytes).digest('hex')
}

export function parseCampaignProfile(value?: string): CampaignProfile {
  const normalized = value ?? 'default'
  if (normalized === 'default' || normalized === 'sk') return normalized
  throw new Error('Expected --campaign default or sk, got ' + normalized)
}

export function getCaseSpecs(campaign: CampaignProfile = 'default'): readonly CaseSpec[] {
  return campaign === 'sk' ? SK_CASE_SPECS : CASE_SPECS
}

export function getCaseSpec(id: string, campaign: CampaignProfile = 'default'): CaseSpec {
  const spec = getCaseSpecs(campaign).find(item => item.id === id)
  if (!spec) {
    throw new Error(`Unknown verification case for campaign "${campaign}": ${id}`)
  }
  return spec
}

export function resolveCasesForCampaign(rawCases: readonly string[], campaign: CampaignProfile = 'default'): string[] {
  const specs = getCaseSpecs(campaign)
  const cases = rawCases.length ? [...new Set(rawCases)] : specs.map(spec => spec.id)
  for (const id of cases) getCaseSpec(id, campaign)
  return cases
}

// resolve either a standalone hydrocity .sb3 or a release-hydrocity.ts directory containing release.json
export async function resolveHydrocityInput(inputPath: string): Promise<{
  archivePath: string
  releaseJsonPath: string | null
  releaseReceipt: Record<string, any> | null
}> {
  const resolved = resolve(inputPath)
  const info = await stat(resolved)
  if (!info.isDirectory()) {
    return {archivePath: resolved, releaseJsonPath: null, releaseReceipt: null}
  }
  const releaseJsonPath = join(resolved, 'release.json')
  const receipt = JSON.parse(await readFile(releaseJsonPath, 'utf8'))
  const file = receipt?.archive?.file
  if (typeof file !== 'string' || file !== basename(file)) {
    throw new Error('Invalid archive.file in ' + releaseJsonPath)
  }
  const archivePath = join(resolved, file)
  const bytes = await readFile(archivePath)
  if (bytes.length !== receipt.archive.byteLength) {
    throw new Error(`Hydrocity release byteLength mismatch: expected ${receipt.archive.byteLength}, got ${bytes.length}`)
  }
  const actualSha = sha256(bytes)
  if (actualSha !== receipt.archive.sha256) {
    throw new Error(`Hydrocity release sha256 mismatch: expected ${receipt.archive.sha256}, got ${actualSha}`)
  }
  return {archivePath, releaseJsonPath, releaseReceipt: receipt}
}

// read optional compiled.slots manifest and merge with built-in compact scene register bindings
export async function loadCompactSlots(
  archivePath: string,
  archiveSha256: string,
  manifestPath?: string,
): Promise<{slots: SlotMap, manifestUsed: string | null}> {
  const slots: SlotMap = {}
  for (const [name, index] of Object.entries(COMPACT_SCENE_REGISTERS)) {
    slots['builtin_' + name] = [0, index, name]
  }
  const candidate = manifestPath ? resolve(manifestPath) : archivePath.replace(/\.sb3$/i, '.json')
  let raw: string | null = null
  try {
    raw = await readFile(candidate, 'utf8')
  } catch (error: any) {
    if (manifestPath || error?.code !== 'ENOENT') throw error
  }
  if (!raw) return {slots, manifestUsed: null}
  const parsed = JSON.parse(raw)
  if (manifestPath && typeof parsed.sha256 === 'string' && parsed.sha256 !== archiveSha256) {
    throw new Error(`Manifest ${candidate} describes another archive than ${archivePath}`)
  }
  if (parsed?.compiled?.slots && typeof parsed.compiled.slots === 'object') {
    for (const [key, entry] of Object.entries<any>(parsed.compiled.slots)) {
      if (Array.isArray(entry) && entry.length === 3) {
        slots[key] = [Number(entry[0]), Number(entry[1]), String(entry[2])]
      }
    }
  }
  return {slots, manifestUsed: candidate}
}

// inspect sb3 archive limits statically before launching a browser
export async function inspectArchiveStatic(
  archivePath: string,
  options: {saveLimit: number, assetLimit: number, strictAssetLt?: boolean},
): Promise<StaticArchiveSummary> {
  const bytes = await readFile(archivePath)
  const zip = await require('jszip').loadAsync(bytes)
  const projectFile = zip.file('project.json')
  if (!projectFile) throw new Error('Archive missing project.json: ' + archivePath)
  const projectBuf: Buffer = await projectFile.async('nodebuffer')
  const project = JSON.parse(projectBuf.toString('utf8'))
  const extensionProblems = scratchExtensionProblems(project)

  let maxListLength = {target: '', list: '', length: 0}
  const referencedAssets = new Set<string>()
  for (const target of project.targets ?? []) {
    for (const [listName, items] of Object.values<[string, unknown[]]>(target.lists ?? {})) {
      if (Array.isArray(items) && items.length > maxListLength.length) {
        maxListLength = {target: target.name, list: listName, length: items.length}
      }
    }
    for (const item of [...(target.costumes ?? []), ...(target.sounds ?? [])]) {
      if (item.md5ext) referencedAssets.add(item.md5ext)
    }
  }

  let largestAsset = {name: '', bytes: 0}
  for (const name of referencedAssets) {
    const entry = zip.file(name)
    if (!entry) throw new Error('Archive missing referenced asset: ' + name)
    const data: Buffer = await entry.async('nodebuffer')
    const md5 = createHash('md5').update(data).digest('hex')
    if (md5 !== name.split('.')[0]) throw new Error('An asset does not match its MD5 file name in ' + archivePath)
    if (data.length > largestAsset.bytes) largestAsset = {name, bytes: data.length}
  }

  const withinAssetLimit = options.strictAssetLt
    ? largestAsset.bytes < options.assetLimit
    : largestAsset.bytes <= options.assetLimit
  return {
    path: archivePath,
    sha256: sha256(bytes),
    archiveBytes: bytes.length,
    projectJsonBytes: projectBuf.length,
    projectJsonSha256: sha256(projectBuf),
    targetCount: (project.targets ?? []).length,
    assetCount: referencedAssets.size,
    largestAsset,
    maxListLength,
    extensionProblems,
    withinSaveLimit: projectBuf.length <= options.saveLimit,
    withinAssetLimit,
    withinListLimit: maxListLength.length <= SCRATCH_LIST_LIMIT,
  }
}

export function missingRequiredFlags(spec: CaseSpec, opts: CliOptions): string[] {
  const missing: string[] = []
  for (const flag of spec.requiredFlags) {
    if (flag === '--compact' && !opts.compact) missing.push(flag)
    else if (flag === '--hydrocity' && !opts.hydrocity) missing.push(flag)
    else if (flag === '--campaign-keys' && !opts.campaignKeys) missing.push(flag)
    else if (flag === '--campaign-reference' && !opts.campaignReference) missing.push(flag)
  }
  return missing
}
