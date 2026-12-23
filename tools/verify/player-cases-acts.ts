// tools/verify/player-cases-acts.ts
// verify all 12 acts with pause->restart each, and all 5 zone-to-zone transitions under normal scheduling

import {
  ACT_LOOPS,
  addCheck,
  clickMenuItem,
  finishCase,
  openPageSession,
  openPauseMenu,
  quitPlayToTitle,
  readState,
  requireInstrumentation,
  saveFailureShot,
  shortError,
  startActFromTitle,
  verifyBaseInstrumentation,
  wait,
  waitPlay,
  waitTicksAdvance,
  type CaseDefinition,
  type CheckRecord,
  type VerifyContext,
} from './player-runtime.ts'

const ZONE_TRANSITIONS = [
  {fromAct: 2, fromZone: 1, toZone: 2, label: 'aiz2->hcz1'},
  {fromAct: 4, fromZone: 2, toZone: 3, label: 'hcz2->mgz1'},
  {fromAct: 6, fromZone: 3, toZone: 4, label: 'mgz2->cnz1'},
  {fromAct: 8, fromZone: 4, toZone: 5, label: 'cnz2->icz1'},
  {fromAct: 10, fromZone: 5, toZone: 6, label: 'icz2->lbz1'},
] as const

async function restartCurrentAct(page: any, beforeStageTicks: number): Promise<{
  confirmDefaultIndex: string | null
  minStageTicksSeen: number
  after: any
}> {
  await openPauseMenu(page)
  await clickMenuItem(page, 'pause', 1)
  await page.waitForSelector('.mm-page-confirm', {timeout: 10_000})
  const confirmDefaultIndex = await page.evaluate(
    () => (document.querySelector('.mm-page-confirm [aria-current="true"]') as HTMLElement | null)?.dataset.index ?? null,
  )

  // track the minimum stage_ticks observed while the restart reloads the act
  await page.evaluate(() => {
    const v = (window as any).__msis3Verify
    v.restartMinStage = Infinity
    v.watchingRestart = true
    const track = () => {
      const s = v.read()
      if (s && typeof s.stageTicks === 'number') v.restartMinStage = Math.min(v.restartMinStage, s.stageTicks)
      if (v.watchingRestart) requestAnimationFrame(track)
    }
    track()
  })

  await clickMenuItem(page, 'confirm', 1)
  await waitPlay(page, {timeoutMs: 30_000})
  await waitTicksAdvance(page, 25, 20_000)
  const minStageTicksSeen = await page.evaluate(() => {
    const v = (window as any).__msis3Verify
    v.watchingRestart = false
    return v.restartMinStage
  })
  const after = await readState(page)
  // if stage_ticks reset was observed between frames, minStageTicksSeen will be below beforeStageTicks
  return {confirmDefaultIndex, minStageTicksSeen: Number.isFinite(minStageTicksSeen) ? minStageTicksSeen : beforeStageTicks, after}
}

export const allActsRestartCase: CaseDefinition = {
  id: 'all-acts-restart',
  group: 'acts',
  summary: 'Enter every one of the 12 acts through the web Act Select menu, verify live play and zero placeholder skins, execute Pause -> Restart (checking Cancel default & -1 life reset), then Quit to Title.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'renderer.draw placeholder check', 'stage variables'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Runs all 12 acts sequentially in one browser session (after initial cold load) to bound wall time and GPU memory.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const actReports: Record<string, unknown>[] = []
    const evidence: Record<string, unknown> = {hosting: ctx.exportServer!.hostingChecks, acts: actReports}
    let screenshot: string | undefined

    const session = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      localStorage: {autoPause: false},
    })
    try {
      const {page} = session
      for (let act = 1; act <= 12; act++) {
        const expectedZone = Math.ceil(act / 2)
        const expectedActInZone = ((act - 1) % 2) + 1
        await startActFromTitle(page, act, 1, ctx.options.timeoutMs)
        if (act === 1) await verifyBaseInstrumentation(page, checks)

        // wait for live simulation to advance past initial spawn frames
        const before = await waitTicksAdvance(page, 70, 25_000)
        const restart = await restartCurrentAct(page, before.stageTicks)
        const violations = await page.evaluate(() => (window as any).__msis3Verify.placeholderViolations.length)

        const ok = before.mode === 'play' && before.zone === expectedZone && before.act === expectedActInZone &&
          before.canvas[0] > 0 && before.canvas[1] > 0 &&
          restart.confirmDefaultIndex === '0' &&
          restart.after.mode === 'play' && restart.after.zone === expectedZone && restart.after.act === expectedActInZone &&
          restart.after.lives === before.lives - 1 &&
          restart.minStageTicksSeen < before.stageTicks &&
          violations === 0
        const report = {
          act,
          expectedZone,
          expectedActInZone,
          before: {zone: before.zone, act: before.act, lives: before.lives, tick: before.tick, stageTicks: before.stageTicks, canvas: before.canvas},
          confirmDefaultIndex: restart.confirmDefaultIndex,
          minStageTicksSeen: restart.minStageTicksSeen,
          afterRestart: {zone: restart.after.zone, act: restart.after.act, lives: restart.after.lives, tick: restart.after.tick, stageTicks: restart.after.stageTicks},
          placeholderViolations: violations,
        }
        actReports.push(report)
        addCheck(checks, 'act-' + act + '-play-and-restart', ok, report)

        await quitPlayToTitle(page)
      }

      const drawFrames = await page.evaluate(() => (window as any).__msis3Verify.drawFramesChecked)
      requireInstrumentation(checks, 'draw-frames-observed', drawFrames > 0, {drawFrames})
      errors.push(...session.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, session.page, 'all-acts-restart')
      errors.push('case failed: ' + shortError(error))
    } finally {
      await session.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}

export const fiveTransitionsCase: CaseDefinition = {
  id: 'five-transitions',
  group: 'acts',
  summary: 'Verify all five campaign zone-to-zone transitions (AIZ2->HCZ1, HCZ2->MGZ1, MGZ2->CNZ1, CNZ2->ICZ1, ICZ2->LBZ1) carry lives/score/emeralds/next-life, reset per-zone fields, load target zone art w/o placeholders, and start target music.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'AudioBufferSourceNode.start', 'renderer.draw placeholder check'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Triggers each transition through the engine s3k_zone_enter + s3k_zone_carry handoff broadcast after entering each source Act 2 via UI menus and exercising s3k_transition_state = 2 results pre-decode; full boss/cutscene gameplay sequences leading up to s3k_start_new_level are covered by deterministic tape parity runs.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const reports: Record<string, unknown>[] = []
    const evidence: Record<string, unknown> = {hosting: ctx.exportServer!.hostingChecks, transitions: reports}
    let screenshot: string | undefined

    const session = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      localStorage: {autoPause: false},
    })
    try {
      const {page} = session
      const carrySeed = {
        lives: 6,
        score: 63_547,
        s3k_emeralds: 5,
        s3k_emerald_count: 2,
        s3k_next_life: 100_000,
        rings: 14,
        s3k_zone_emerald: 1,
        s3k_timer_ticks: 180,
      }

      for (const [idx, step] of ZONE_TRANSITIONS.entries()) {
        await startActFromTitle(page, step.fromAct, 1, ctx.options.timeoutMs)
        if (idx === 0) await verifyBaseInstrumentation(page, checks)
        await waitTicksAdvance(page, 40, 20_000)

        // seed carry state & briefly enter results state (2) so audio residency pre-decodes next zone's act 1 loop
        const decodesBefore = await page.evaluate(() => (window as any).__msis3Verify.decodeCalls.length)
        await page.evaluate((seed: Record<string, number>) => {
          const v = (window as any).__msis3Verify
          for (const [k, val] of Object.entries(seed)) v.setStageVar(k, val)
          v.setStageVar('s3k_transition_state', 2)
        }, carrySeed)
        await wait(600)
        await page.evaluate(() => {
          const v = (window as any).__msis3Verify
          v.setStageVar('s3k_transition_state', 0)
          v.audioStarts.length = 0
          v.enterZone(v.read().zone + 1, 1)
        })

        await waitPlay(page, {zone: step.toZone, act: 1, timeoutMs: ctx.options.timeoutMs})
        const after = await waitTicksAdvance(page, 35, 20_000)
        await wait(600)

        const targetLoop = ACT_LOOPS[(step.toZone - 1) * 2]
        const diag = await page.evaluate((loopName: string) => {
          const v = (window as any).__msis3Verify
          return {
            starts: v.audioStarts.slice(),
            standInStarts: v.standInStarts,
            decodesTotal: v.decodeCalls.length,
            placeholderViolations: v.placeholderViolations.length,
            targetStarts: v.audioStarts.filter((e: any) => e.name === loopName || e.name === loopName + '-intro'),
          }
        }, targetLoop)

        const ok = after.mode === 'play' && after.zone === step.toZone && after.act === 1 &&
          after.lives === carrySeed.lives && after.score === carrySeed.score &&
          after.emeralds === carrySeed.s3k_emeralds && after.emeraldCount === carrySeed.s3k_emerald_count &&
          after.nextLife === carrySeed.s3k_next_life &&
          after.rings === 0 && after.zoneEmerald === 0 && after.zoneCarry === 0 &&
          diag.targetStarts.length > 0 && diag.standInStarts === 0 && diag.placeholderViolations === 0

        const report = {
          transition: step.label,
          fromZone: step.fromZone,
          toZone: step.toZone,
          decodesDelta: diag.decodesTotal - decodesBefore,
          targetStarts: diag.targetStarts,
          standInStarts: diag.standInStarts,
          placeholderViolations: diag.placeholderViolations,
          after: {
            zone: after.zone,
            act: after.act,
            lives: after.lives,
            score: after.score,
            emeralds: after.emeralds,
            emeraldCount: after.emeraldCount,
            nextLife: after.nextLife,
            rings: after.rings,
            zoneEmerald: after.zoneEmerald,
            zoneCarry: after.zoneCarry,
            stageTicks: after.stageTicks,
          },
        }
        reports.push(report)
        addCheck(checks, 'transition-' + step.label, ok, report)

        await quitPlayToTitle(page)
      }

      const audioObserved = reports.every((r: any) => r.targetStarts.length > 0)
      requireInstrumentation(checks, 'transition-music-starts', audioObserved, {transitions: reports.length})
      errors.push(...session.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, session.page, 'five-transitions')
      errors.push('case failed: ' + shortError(error))
    } finally {
      await session.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}
