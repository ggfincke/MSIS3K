// tools/replay/web-parity-plan.ts
// deterministic duration-aware tape grouping & MSIS3_DEADLINE_MS budget helpers for web parity

import type {Loader} from './web-parity-browser.ts'

export type GlMode = 'swiftshader' | 'gl-egl'

export const GL_ARGS: Record<GlMode, string[]> = {
  swiftshader: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  'gl-egl': ['--use-gl=angle', '--use-angle=gl-egl', '--ignore-gpu-blocklist', '--enable-gpu'],
}

// bind playwright launch to the exact binary path measured & hashed in the side key, avoiding headless-shell drift
export function browserLaunchOptions(glMode: GlMode, executablePath: string): {
  headless: true
  executablePath: string
  args: string[]
} {
  if (!executablePath || !executablePath.trim()) {
    throw new Error('browser executablePath must be a non-empty path')
  }
  return {
    headless: true,
    executablePath,
    args: [...GL_ARGS[glMode], '--enable-precise-memory-info'],
  }
}

export interface GroupPlanPolicy {
  version: number
  targetGroupMs: number
  maxTapesPerGroup: number
  maxTapesPerLateGroup: number
  tapeOverheadMs: number
  latePageLoadMs: number
  texturesOverheadMs: number
  loaderBaseMs: Record<Loader, number>
  msPerTick: Record<Loader, number>
}

export interface TapeGroup<T extends {id: string, input: {ticks: number}}> {
  index: number
  tapes: T[]
  totalTicks: number
  estimatedMs: number
}

export interface DeadlineReserves {
  launchMs: number
  tapeMs: number
  chunkMs: number
  shutdownMs: number
}

// * grouping depends only on tape ticks, loaders & textures so resumed runs produce identical group ids
export const GROUP_PLAN_POLICY: GroupPlanPolicy = {
  version: 1,
  targetGroupMs: 360_000,
  maxTapesPerGroup: 12,
  maxTapesPerLateGroup: 6,
  tapeOverheadMs: 3_000,
  latePageLoadMs: 25_000,
  texturesOverheadMs: 45_000,
  loaderBaseMs: {stock: 75_000, web: 30_000, late: 0},
  msPerTick: {stock: 40, web: 25, late: 30},
}

// matches tools/verify/coordinator.py incomplete-budget exit code
export const DEADLINE_EXIT_CODE = 124

export const DEFAULT_RESERVES: DeadlineReserves = {
  launchMs: 20_000,
  tapeMs: 10_000,
  chunkMs: 5_000,
  shutdownMs: 5_000,
}

export class DeadlineError extends Error {
  readonly phase: string
  readonly deadlineMs: number
  readonly remainingMs: number

  constructor(phase: string, deadlineMs: number, remainingMs: number) {
    super('MSIS3_DEADLINE_MS reached before ' + phase + ' (' + remainingMs + ' ms left)')
    this.name = 'DeadlineError'
    this.phase = phase
    this.deadlineMs = deadlineMs
    this.remainingMs = remainingMs
  }
}

export function estimateGroupOverheadMs(
  aLoader: Loader,
  bLoader: Loader,
  textures: boolean,
  policy: GroupPlanPolicy = GROUP_PLAN_POLICY,
): number {
  return policy.loaderBaseMs[aLoader] + policy.loaderBaseMs[bLoader] + (textures ? policy.texturesOverheadMs : 0)
}

export function estimateTapeMs(
  ticks: number,
  aLoader: Loader,
  bLoader: Loader,
  policy: GroupPlanPolicy = GROUP_PLAN_POLICY,
): number {
  const safeTicks = Math.max(1, ticks)
  const replayMs = safeTicks * (policy.msPerTick[aLoader] + policy.msPerTick[bLoader])
  const coldLateMs = (aLoader === 'late' ? policy.latePageLoadMs : 0) + (bLoader === 'late' ? policy.latePageLoadMs : 0)
  return policy.tapeOverheadMs + coldLateMs + replayMs
}

// pack ordered tapes greedily by deterministic cost, preserving exact order & browser semantics
export function planTapeGroups<T extends {id: string, input: {ticks: number}}>(
  tapes: readonly T[],
  options: {aLoader: Loader, bLoader: Loader, textures: boolean, policy?: GroupPlanPolicy},
): TapeGroup<T>[] {
  if (!tapes.length) return []
  const policy = options.policy ?? GROUP_PLAN_POLICY
  const baseMs = estimateGroupOverheadMs(options.aLoader, options.bLoader, options.textures, policy)
  const maxTapes = options.aLoader === 'late' || options.bLoader === 'late'
    ? policy.maxTapesPerLateGroup
    : policy.maxTapesPerGroup
  const groups: TapeGroup<T>[] = []
  let current: TapeGroup<T> | null = null
  for (const tape of tapes) {
    const tapeMs = estimateTapeMs(tape.input.ticks, options.aLoader, options.bLoader, policy)
    if (current && current.tapes.length < maxTapes && current.estimatedMs + tapeMs <= policy.targetGroupMs) {
      current.tapes.push(tape)
      current.totalTicks += tape.input.ticks
      current.estimatedMs += tapeMs
      continue
    }
    current = {index: groups.length, tapes: [tape], totalTicks: tape.input.ticks, estimatedMs: baseMs + tapeMs}
    groups.push(current)
  }
  return groups
}

export function parseDeadlineMs(raw: string | undefined): number | null {
  if (raw === undefined || raw.trim() === '') return null
  const text = raw.trim()
  if (!/^\d+$/.test(text)) throw new Error('MSIS3_DEADLINE_MS must be an epoch millisecond timestamp, not ' + JSON.stringify(raw))
  const value = Number(text)
  if (!Number.isSafeInteger(value) || value <= 0) throw new Error('MSIS3_DEADLINE_MS must be a positive integer epoch timestamp')
  return value
}

export function remainingBudgetMs(deadlineMs: number | null, now: () => number = Date.now): number | null {
  return deadlineMs === null ? null : deadlineMs - now()
}

export function assertBudget(
  deadlineMs: number | null,
  reserveMs: number,
  phase: string,
  now: () => number = Date.now,
): number | null {
  if (deadlineMs === null) return null
  const left = deadlineMs - now()
  if (left <= reserveMs) throw new DeadlineError(phase, deadlineMs, left)
  return left
}

export function callTimeoutMs(
  defaultMs: number,
  deadlineMs: number | null,
  shutdownMs: number = DEFAULT_RESERVES.shutdownMs,
  now: () => number = Date.now,
): {timeoutMs: number, byDeadline: boolean} {
  if (deadlineMs === null) return {timeoutMs: defaultMs, byDeadline: false}
  const left = deadlineMs - now()
  const available = left - shutdownMs
  if (available <= 0) throw new DeadlineError('browser call', deadlineMs, left)
  if (available < defaultMs) return {timeoutMs: available, byDeadline: true}
  return {timeoutMs: defaultMs, byDeadline: false}
}
