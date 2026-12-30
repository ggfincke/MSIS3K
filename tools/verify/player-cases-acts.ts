// tools/verify/player-cases-acts.ts
// verify all selectable stages with pause->restart each, and seeded zone transitions under normal scheduling

import {mapForStage, stages, zones} from '../../web/maps.ts'
import {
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

// the title's four choices map to three playable characters, with sonic as the reset default
const SONIC = {pick: 1, actor: 0}
const KNUCKLES = {pick: 3, actor: 2}
const RESTART_PROGRESS = {score: 12_340, s3k_emeralds: 5, s3k_emerald_count: 2}
// a synthetic carry must never admit a gated destination
const ZONE_TRANSITIONS = zones.flatMap(({id, prefix, successor}) => {
  const from = stages.findLast(stage => stage.id === id && stage.selectable)
  const to = stages.find(stage => stage.id === successor && stage.selectable)
  if (!from || !to) return []
  return [{from, to, label: prefix + from.shown + '->' + zones[to.zone - 1].prefix + to.shown}]
})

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
  summary: 'Enter each available stage through the web Act Select menu, verify live play and zero placeholder skins, execute Pause -> Restart (checking Cancel default & -1 life reset), then Quit to Title.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'renderer.draw placeholder check', 'stage variables'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Mushroom Hill restarts use a seeded score and two Emeralds to distinguish preserved progress from a reset.',
    'Runs all selectable stages sequentially in one browser session (after initial cold load) to bound wall time and GPU memory.',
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
      const scoped = ctx.options.campaign === 'sk'
      const first = stages.findIndex(stage => stage.id === 'mushroom-hill')
      for (const stage of stages.slice(scoped ? first : 0).filter(stage => stage.selectable)) {
        const {stage: act, zone: expectedZone, id} = stage
        const character = (id === 'mushroom-hill' && stage.shown === 2) || id === 'sky-sanctuary' ? KNUCKLES : SONIC
        const expectedActInZone = mapForStage(act, character.pick)
        const seed = !scoped && id === 'mushroom-hill'
        await startActFromTitle(page, act, character.pick, ctx.options.timeoutMs)
        if (seed) {
          await page.evaluate((progress: Record<string, number>) => {
            const v = (window as any).__msis3Verify
            for (const [key, value] of Object.entries(progress)) v.setStageVar(key, value)
          }, RESTART_PROGRESS)
        }
        if (!actReports.length) await verifyBaseInstrumentation(page, checks)

        // wait for live simulation to advance past initial spawn frames
        const before = await waitTicksAdvance(page, 70, 25_000)
        const restart = await restartCurrentAct(page, before.stageTicks)
        const violations = await page.evaluate(() => (window as any).__msis3Verify.placeholderViolations.length)

        const ok = before.mode === 'play' && before.zone === expectedZone && before.act === expectedActInZone &&
          before.character === character.pick && before.liveCharacter === character.actor &&
          before.canvas[0] > 0 && before.canvas[1] > 0 &&
          (!seed || (before.score === RESTART_PROGRESS.score &&
            before.emeralds === RESTART_PROGRESS.s3k_emeralds && before.emeraldCount === RESTART_PROGRESS.s3k_emerald_count)) &&
          restart.confirmDefaultIndex === '0' &&
          restart.after.mode === 'play' && restart.after.zone === expectedZone && restart.after.act === expectedActInZone &&
          restart.after.character === before.character && restart.after.liveCharacter === before.liveCharacter &&
          restart.after.lives === before.lives - 1 && restart.after.score === before.score &&
          restart.after.emeralds === before.emeralds && restart.after.emeraldCount === before.emeraldCount &&
          restart.minStageTicksSeen < before.stageTicks &&
          violations === 0
        const report = {
          act,
          expectedZone,
          expectedActInZone,
          before: {zone: before.zone, act: before.act, character: before.character, liveCharacter: before.liveCharacter,
            score: before.score, emeralds: before.emeralds, emeraldCount: before.emeraldCount,
            lives: before.lives, tick: before.tick, stageTicks: before.stageTicks, canvas: before.canvas},
          confirmDefaultIndex: restart.confirmDefaultIndex,
          minStageTicksSeen: restart.minStageTicksSeen,
          afterRestart: {zone: restart.after.zone, act: restart.after.act, character: restart.after.character, liveCharacter: restart.after.liveCharacter,
            score: restart.after.score, emeralds: restart.after.emeralds, emeraldCount: restart.after.emeraldCount,
            lives: restart.after.lives, tick: restart.after.tick, stageTicks: restart.after.stageTicks},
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
      screenshot = await saveFailureShot(ctx, session.page, this.id)
      errors.push('case failed: ' + shortError(error))
    } finally {
      await session.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}

export const zoneTransitionsCase: CaseDefinition = {
  id: 'five-transitions',
  group: 'acts',
  summary: 'Verify seeded handoffs between selectable zones carry character/lives/score/emeralds/next-life, reset per-zone fields, load target zone art w/o placeholders, and start target music.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'AudioBufferSourceNode.start', 'renderer.draw placeholder check'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Enters the last selectable stage of each source zone through the menus, seeds the run and results state for audio pre-decode, then triggers s3k_zone_enter with s3k_zone_carry. This bypasses the boss, score tally and gameplay trigger for the next zone.',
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
        const character = step.to.id === 'mushroom-hill' ? KNUCKLES : SONIC
        await startActFromTitle(page, step.from.stage, character.pick, ctx.options.timeoutMs)
        if (idx === 0) await verifyBaseInstrumentation(page, checks)
        const before = await waitTicksAdvance(page, 40, 20_000)

        // seed carry state & briefly enter results state (2) so audio residency pre-decodes next zone's act 1 loop
        const decodesBefore = await page.evaluate(() => (window as any).__msis3Verify.decodeCalls.length)
        await page.evaluate((seed: Record<string, number>) => {
          const v = (window as any).__msis3Verify
          for (const [k, val] of Object.entries(seed)) v.setStageVar(k, val)
          v.setStageVar('s3k_transition_state', 2)
        }, carrySeed)
        await wait(600)
        await page.evaluate((zone: number) => {
          const v = (window as any).__msis3Verify
          v.setStageVar('s3k_transition_state', 0)
          v.audioStarts.length = 0
          v.enterZone(zone, 1)
        }, step.to.zone)

        await waitPlay(page, {zone: step.to.zone, act: 1, timeoutMs: ctx.options.timeoutMs})
        const after = await waitTicksAdvance(page, 35, 20_000)
        await wait(600)

        const targetLoop = step.to.audio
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

        const ok = before.mode === 'play' && before.zone === step.from.zone && before.map === mapForStage(step.from.stage, character.pick) &&
          before.character === character.pick && before.liveCharacter === character.actor &&
          after.character === before.character && after.liveCharacter === before.liveCharacter &&
          after.timerTicks >= 0 && after.timerTicks < carrySeed.s3k_timer_ticks &&
          after.mode === 'play' && after.zone === step.to.zone && after.act === 1 &&
          after.lives === carrySeed.lives && after.score === carrySeed.score &&
          after.emeralds === carrySeed.s3k_emeralds && after.emeraldCount === carrySeed.s3k_emerald_count &&
          after.nextLife === carrySeed.s3k_next_life &&
          after.rings === 0 && after.zoneEmerald === 0 && after.zoneCarry === 0 &&
          diag.targetStarts.length > 0 && diag.standInStarts === 0 && diag.placeholderViolations === 0

        const report = {
          transition: step.label,
          fromZone: step.from.zone,
          toZone: step.to.zone,
          before: {zone: before.zone, act: before.act, character: before.character, liveCharacter: before.liveCharacter},
          carrySeed,
          decodesDelta: diag.decodesTotal - decodesBefore,
          targetStarts: diag.targetStarts,
          standInStarts: diag.standInStarts,
          placeholderViolations: diag.placeholderViolations,
          after: {
            zone: after.zone,
            act: after.act,
            character: after.character,
            liveCharacter: after.liveCharacter,
            timerTicks: after.timerTicks,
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
