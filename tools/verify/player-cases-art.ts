// tools/verify/player-cases-art.ts
// verify background/hidden loading, slow/broken art hold & retry, and no blank placeholder skins drawn

import {stages} from '../../web/maps.ts'
import {
  MARKS,
  addCheck,
  clickMenuItem,
  finishCase,
  firstFrameReady,
  mapArtInit,
  maxTickBurst,
  openPageSession,
  openPauseMenu,
  readState,
  requireInstrumentation,
  saveFailureShot,
  shortError,
  startActFromTitle,
  verifyBaseInstrumentation,
  wait,
  waitMark,
  waitPlay,
  waitTicksAdvance,
  waitTitle,
  type CaseDefinition,
  type CheckRecord,
  type VerifyContext,
} from './player-runtime.ts'

export const backgroundHiddenCase: CaseDefinition = {
  id: 'background-hidden',
  group: 'art',
  summary: 'Verify a hidden tab (paused requestAnimationFrame) still finishes campaign load and waits cleanly to start until visible, and background zone art keeps filling both in play and while hidden until msis3-art-ready.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'requestAnimationFrame hold/release', 'createBitmapSkin counter', 'msis3-loaded & msis3-art-ready marks'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Simulates hidden-tab animation frame suspension by queueing requestAnimationFrame callbacks; real OS window minimization behavior is approximated by paused RAF.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const evidence: Record<string, unknown> = {hosting: ctx.exportServer!.hostingChecks}
    let screenshot: string | undefined

    // part A: hidden tab during initial load -> load completes, start waits until visible
    const hiddenLoad = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
    })
    try {
      const {page} = hiddenLoad
      await waitTitle(page)
      await clickMenuItem(page, 'title', 0)
      await clickMenuItem(page, 'characters', 0)
      await page.waitForSelector('.mm-page-loading', {timeout: 15_000})
      await page.evaluate(() => (window as any).__msis3Verify.holdRaf())

      const loadedAt = await waitMark(page, MARKS.loaded, ctx.options.timeoutMs)
      await wait(3500)
      const whileHidden = await page.evaluate(() => ({
        state: (window as any).__msis3Verify.read(),
        pages: (window as any).__msis3Verify.pages,
        menuHidden: Boolean(document.getElementById('menu')?.hidden),
      }))
      const releasedCallbacks = await page.evaluate(() => (window as any).__msis3Verify.releaseRaf())
      const afterVisible = await waitPlay(page, {zone: 1, act: 1, timeoutMs: ctx.options.timeoutMs})
      await verifyBaseInstrumentation(page, checks)
      const ticked = await waitTicksAdvance(page, 20, 15_000)

      const okA = loadedAt !== null && !whileHidden.menuHidden && whileHidden.state?.mode !== 'play' &&
        releasedCallbacks > 0 && afterVisible.mode === 'play' && ticked.tick > afterVisible.tick
      evidence.hiddenDuringLoad = {loadedAt, whileHidden, releasedCallbacks, afterVisible, ticked}
      addCheck(checks, 'hidden-load-waits-until-visible', okA, evidence.hiddenDuringLoad)
      errors.push(...hiddenLoad.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, hiddenLoad.page, 'background-hidden-load')
      errors.push('hidden-load failed: ' + shortError(error))
    } finally {
      await hiddenLoad.close()
    }

    // part B: background art loading during play and while hidden, finishing with msis3-art-ready
    const bgSession = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      localStorage: {autoPause: false},
    })
    try {
      const {page} = bgSession
      await startActFromTitle(page, 3, 1, ctx.options.timeoutMs)
      const skinsNow = () => page.evaluate(() => (window as any).__msis3Verify.skinsCreated as number)
      const artReadyNow = () => page.evaluate((m: string) => performance.getEntriesByName(m).length > 0, MARKS.art)

      const startSkins = await skinsNow()
      const startTicks = (await readState(page)).tick
      const t0 = Date.now()
      await wait(2500)
      const playSkins = (await skinsNow()) - startSkins
      const playTicks = (await readState(page)).tick - startTicks
      const playRate = Number((playTicks / ((Date.now() - t0) / 1000)).toFixed(1))

      const readyBeforeHidden = await artReadyNow()
      await page.evaluate(() => (window as any).__msis3Verify.holdRaf())
      await wait(400)
      const hiddenBase = await skinsNow()
      await wait(2500)
      const skinsWhileHidden = (await skinsNow()) - hiddenBase
      await page.evaluate(() => (window as any).__msis3Verify.releaseRaf())

      await wait(300)
      await openPauseMenu(page)
      const artReadyAt = await waitMark(page, MARKS.art, ctx.options.timeoutMs)
      const totalSkins = await skinsNow()

      requireInstrumentation(checks, 'bitmap-skin-counter', totalSkins > 0, {totalSkins})
      const okB = playTicks > 0 && artReadyAt !== null && (skinsWhileHidden > 0 || readyBeforeHidden)
      evidence.backgroundArt = {
        playSkins,
        playTicks,
        playRate,
        readyBeforeHidden,
        skinsWhileHidden,
        artReadyAt,
        totalSkins,
      }
      addCheck(checks, 'background-art-progress-and-ready', okB, evidence.backgroundArt)
      errors.push(...bgSession.errors)
    } catch (error) {
      screenshot ??= await saveFailureShot(ctx, bgSession.page, 'background-hidden-art')
      errors.push('background-art failed: ' + shortError(error))
    } finally {
      await bgSession.close()
    }

    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}

export const artSlowBrokenRetryCase: CaseDefinition = {
  id: 'art-slow-broken-retry',
  group: 'art',
  summary: 'Verify slow zone art holds silently with no Back button and resumes without a tick burst, and broken zone art stops with a fault + Retry button that recovers cleanly once cleared.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'createBitmapSkin fault/slow hook', 'frame tick watcher'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Fault and slow-decode conditions are injected at renderer.createBitmapSkin (matching stage-4/hold-check.ts) rather than mutating the archive bytes on disk.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const evidence: Record<string, unknown> = {hosting: ctx.exportServer!.hostingChecks}
    let screenshot: string | undefined

    // sub-check A: slow zone art hold on zone 5 -> zone 3
    const slowSession = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      localStorage: {autoPause: false},
    })
    try {
      const {page} = slowSession
      await startActFromTitle(page, 9, 1, ctx.options.timeoutMs)
      await verifyBaseInstrumentation(page, checks)
      await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        v.artSlowMs = 4
        v.artMode = 'slow'
      })
      const before = await waitTicksAdvance(page, 20, 15_000)
      const slowBlankBefore = await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        const blank = v.blankCountForZone(3) as number
        v.setStageVar('rings', 17)
        v.watchFrames()
        v.enterZone(3, 1)
        return blank
      })
      await page.waitForSelector('.mm-page-loading', {timeout: 20_000})
      await wait(450)
      const held = await page.evaluate(() => ({
        state: (window as any).__msis3Verify.read(),
        sounds: (window as any).__msis3Verify.playingSprites(),
        backHidden: Boolean((document.querySelector('.mm-back') as HTMLElement | null)?.hidden),
        percent: document.querySelector('.mm-percent')?.textContent ?? null,
      }))
      // Escape and Enter must not dismiss a mid-run zone hold
      await page.keyboard.press('Escape', {delay: 50})
      await page.keyboard.press('Enter', {delay: 50})
      await wait(900)
      const stillHeld = await page.evaluate(() => ({
        state: (window as any).__msis3Verify.read(),
        sounds: (window as any).__msis3Verify.playingSprites(),
        percent: document.querySelector('.mm-percent')?.textContent ?? null,
        screen: document.querySelector('.mm-screen')?.className ?? '',
      }))

      // lift the slow brake and confirm carry consumption & clean release without tick burst
      await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        v.artSlowMs = 0
        v.artMode = 'free'
      })
      const after = await waitPlay(page, {zone: 3, act: 1, timeoutMs: ctx.options.timeoutMs})
      const afterTicks = await waitTicksAdvance(page, 40, 20_000)
      const slowDiag = await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        v.watchingFrames = false
        return {
          frameLog: v.frameLog,
          musicAfter: v.playingSprites(),
          blankAfter: v.blankCountForZone(3) as number,
        }
      })
      const releaseIdx = slowDiag.frameLog.findIndex((row: any[]) => row[4] === 3 && row[5] === true)
      const burst = releaseIdx >= 0 ? maxTickBurst(slowDiag.frameLog.slice(releaseIdx)) : 999

      const okSlow = slowBlankBefore > 0 && held.backHidden && held.sounds.length === 0 &&
        stillHeld.screen.includes('mm-page-loading') && stillHeld.sounds.length === 0 &&
        stillHeld.state.tick === held.state.tick &&
        after.zone === 3 && after.act === 1 && after.mode === 'play' && after.zoneCarry === 0 &&
        afterTicks.zone === 3 && afterTicks.act === 1 && afterTicks.mode === 'play' &&
        afterTicks.menuHidden && afterTicks.zoneCarry === 0 && afterTicks.rings === 0 &&
        afterTicks.tick >= after.tick + 40 && afterTicks.stageTicks > after.stageTicks &&
        slowDiag.blankAfter === 0 && burst <= 4 && slowDiag.musicAfter.includes('S3K Music')
      evidence.slowHold = {
        before,
        slowBlankBefore,
        held,
        stillHeld,
        after,
        afterTicks,
        blankAfter: slowDiag.blankAfter,
        burst,
        musicAfter: slowDiag.musicAfter,
      }
      addCheck(checks, 'slow-art-hold-silent-and-smooth-release', okSlow, evidence.slowHold)
      errors.push(...slowSession.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, slowSession.page, 'art-slow-hold')
      errors.push('slow-hold failed: ' + shortError(error))
    } finally {
      await slowSession.close()
    }

    // sub-check B: broken zone art stops with fault & Retry recovers once cleared
    const brokenSession = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      localStorage: {autoPause: false},
      expectedConsolePatterns: [/Test art fault/i],
    })
    try {
      const {page} = brokenSession
      await startActFromTitle(page, 1, 1, ctx.options.timeoutMs)
      await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        v.artFaultText = 'Test art fault'
        v.artMode = 'broken'
      })
      await waitTicksAdvance(page, 20, 15_000)
      const brokenBlankBefore = await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        const blank = v.blankCountForZone(4) as number
        v.setStageVar('rings', 17)
        v.watchFrames()
        v.enterZone(4, 1)
        return blank
      })
      await page.waitForSelector('.mm-fault', {timeout: 20_000})
      const firstFault = await page.textContent('.mm-fault')
      const faultCarryBefore = await page.evaluate(() => (window as any).__msis3Verify.read()?.zoneCarry ?? -1)

      // retrying while still broken must stay faulted and not advance with blank art
      await page.keyboard.press('Enter', {delay: 60})
      await wait(400)
      const secondFault = await page.textContent('.mm-fault').catch(() => null)

      await page.evaluate(() => { (window as any).__msis3Verify.artMode = 'free' })
      await clickMenuItem(page, 'loading', 0)
      const recovered = await waitPlay(page, {zone: 4, act: 1, timeoutMs: ctx.options.timeoutMs})
      const afterTicks = await waitTicksAdvance(page, 35, 20_000)
      const diag = await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        v.watchingFrames = false
        return {
          frameLog: v.frameLog,
          placeholderViolations: v.placeholderViolations,
          blankAfter: v.blankCountForZone(4) as number,
        }
      })
      const releaseIdx = diag.frameLog.findIndex((row: any[]) => row[4] === 4 && row[5] === true)
      const burst = releaseIdx >= 0 ? maxTickBurst(diag.frameLog.slice(releaseIdx)) : 999

      const okBroken = brokenBlankBefore > 0 &&
        Boolean(firstFault?.includes('Test art fault')) &&
        Boolean(secondFault?.includes('Test art fault')) &&
        recovered.zone === 4 && recovered.act === 1 && recovered.mode === 'play' && recovered.zoneCarry === 0 &&
        afterTicks.zone === 4 && afterTicks.act === 1 && afterTicks.mode === 'play' &&
        afterTicks.menuHidden && afterTicks.zoneCarry === 0 && afterTicks.rings === 0 &&
        afterTicks.tick >= recovered.tick + 35 && afterTicks.stageTicks > recovered.stageTicks &&
        diag.blankAfter === 0 && burst <= 4 && diag.placeholderViolations.length === 0
      evidence.brokenRetry = {
        brokenBlankBefore,
        faultCarryBefore,
        firstFault,
        secondFault,
        recovered,
        afterTicks,
        blankAfter: diag.blankAfter,
        burst,
        placeholderViolations: diag.placeholderViolations.length,
      }
      addCheck(checks, 'broken-art-fault-and-retry-recovery', okBroken, evidence.brokenRetry)
      errors.push(...brokenSession.errors)
    } catch (error) {
      screenshot ??= await saveFailureShot(ctx, brokenSession.page, 'art-broken-retry')
      errors.push('broken-retry failed: ' + shortError(error))
    } finally {
      await brokenSession.close()
    }

    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}

export const noPlaceholderCase: CaseDefinition = {
  id: 'no-placeholder',
  group: 'art',
  summary: 'Verify createArtStore blank 1x1 placeholder skinId is never attached to any visible sprite or drawable during live play across late-zone starts and cross-zone jumps, and no costume the played zone, the next one, or every zone needs stays blank once play settles.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'createBitmapSkin blankId capture', 'renderer.draw per-frame inspection',
      'renderer.penStamp & map ownership in Mushroom Hill', 'msis3-art-ready mark'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Detects unfilled createArtStore placeholder skins by tracking the exact 1x1 transparent ImageData skinId created before costume fill; does not perform pixel-level perceptual diffing against reference renders.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const evidence: Record<string, unknown> = {hosting: ctx.exportServer!.hostingChecks}
    let screenshot: string | undefined
    const launchBase = stages.find(stage => stage.id === 'launch-base')!
    const hill = stages.find(stage => stage.id === 'mushroom-hill')!

    const session = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      localStorage: {autoPause: false},
      extraInit: await mapArtInit(hill.zone, 1),
    })
    try {
      const {page} = session
      // slow the background fill so mushroom hill still needs art at handoff
      await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        v.artSlowMs = 1
        v.artMode = 'slow'
      })
      await startActFromTitle(page, launchBase.stage, 1, ctx.options.timeoutMs)
      await verifyBaseInstrumentation(page, checks)
      await waitTicksAdvance(page, 40, 20_000)

      const hops = [hill.zone, 2, 4, 1]
      const hopResults: Record<string, unknown>[] = []
      for (const zone of hops) {
        // the first hill map can start while the second map's terrain is still blank
        const map = zone === hill.zone ? 1 : undefined
        const launch = await page.evaluate(({z, map}: {z: number, map?: number}) => {
          const v = (window as any).__msis3Verify
          const blankBefore = v.blankCountForZone(z, map) as number
          const pagesBefore = v.pages.length as number
          const beforeState = v.read()
          v.setStageVar('rings', 17)
          v.enterZone(z, 1)
          return {blankBefore, pagesBefore, beforeState}
        }, {z: zone, map})
        // waitPlay requires zoneCarry === 0 so it cannot resolve before s3k_zone_start consumes carry
        const entered = await waitPlay(page, {zone, act: 1, timeoutMs: ctx.options.timeoutMs})
        const after = await waitTicksAdvance(page, 30, 20_000)
        const post = await page.evaluate(({z, map, pagesBefore}: {z: number, map?: number, pagesBefore: number}) => {
          const v = (window as any).__msis3Verify
          const pagesDelta = v.pages.slice(pagesBefore) as [string, number][]
          return {
            pagesDelta,
            sawLoadingHold: pagesDelta.some(([pageName]) => pageName === 'loading'),
            blankAfter: v.blankCountForZone(z, map) as number,
            // counts frozen before the 30 ticks above could fill anything in
            mapArt: map ? {
              firstFrame: v.firstMapFrame,
              stamps: v.mapStamps - v.firstMapFrame?.stamps,
              required: v.mapArt(z, map).required,
            } : undefined,
          }
        }, {z: zone, map, pagesBefore: launch.pagesBefore})

        const carryConsumed = entered.zoneCarry === 0 && after.zoneCarry === 0 && after.rings === 0
        const destBehaviorOk = entered.zone === zone && entered.act === 1 && entered.mode === 'play' && entered.menuHidden &&
          after.zone === zone && after.act === 1 && after.mode === 'play' && after.menuHidden &&
          after.tick >= entered.tick + 30 && after.stageTicks > entered.stageTicks && post.blankAfter === 0 &&
          (map === undefined || firstFrameReady(post.mapArt.firstFrame, map))
        // a zone with > 4 blanks cannot finish in one 4 ms frame slice, so checkZone must show the loading hold
        const holdRequirementOk = launch.blankBefore <= 4 || post.sawLoadingHold
        hopResults.push({
          zone,
          blankBefore: launch.blankBefore,
          blankAfter: post.blankAfter,
          mapArt: post.mapArt,
          sawLoadingHold: post.sawLoadingHold,
          pagesDelta: post.pagesDelta,
          carryConsumed,
          destBehaviorOk,
          holdRequirementOk,
          entered: {zone: entered.zone, act: entered.act, tick: entered.tick, stageTicks: entered.stageTicks, zoneCarry: entered.zoneCarry},
          after: {zone: after.zone, act: after.act, tick: after.tick, stageTicks: after.stageTicks, rings: after.rings, zoneCarry: after.zoneCarry},
        })
      }

      // mushroom hill counts on its own, so one of the other destinations still has to wait for art
      const heldUnloaded = hopResults.filter((h: any) => h.blankBefore > 0 && h.sawLoadingHold)
      const unloadedHopsObserved = heldUnloaded.filter(h => h.zone !== hill.zone).length
      const mushroomHillHoldObserved = heldUnloaded.some(h => h.zone === hill.zone)
      const hopsOk = hopResults.every((h: any) => h.carryConsumed && h.destBehaviorOk && h.holdRequirementOk) &&
        unloadedHopsObserved >= 1 && mushroomHillHoldObserved
      addCheck(checks, 'zone-hops-carry-destination-and-holds', hopsOk, {
        unloadedHopsObserved,
        mushroomHillHoldObserved,
        hops: hopResults,
      })

      await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        v.artSlowMs = 0
        v.artMode = 'free'
      })
      await openPauseMenu(page)
      const artReadyAt = await waitMark(page, MARKS.art, ctx.options.timeoutMs)
      // play keeps shared art, its own zone & the next. the mark came w/ an earlier zone, so wait on the counts
      const last = hops.at(-1)!
      const kept = [0, last, last + 1]
      await page.waitForFunction((zones: number[]) => {
        const counts = (window as any).__msis3Verify.blanksByZone() as number[]
        return zones.every(zone => !counts[zone])
      }, kept, {timeout: ctx.options.timeoutMs}).catch(() => {})

      const summary = await page.evaluate((zones: number[]) => {
        const v = (window as any).__msis3Verify
        const blanksByZone = v.blanksByZone() as number[]
        let totalCostumes = 0
        for (const target of v.vm.runtime.targets) {
          if (target.isOriginal) totalCostumes += target.sprite?.costumes?.length ?? 0
        }
        const remainingBlank = zones.reduce((sum, zone) => sum + blanksByZone[zone], 0)
        return {
          blanksByZone,
          blankSkinIds: v.blankSkinIds,
          skinsCreated: v.skinsCreated,
          drawFramesChecked: v.drawFramesChecked,
          placeholderViolations: v.placeholderViolations,
          totalCostumes,
          remainingBlank,
        }
      }, kept)

      const hillArt = hopResults.find(h => h.zone === hill.zone)?.mapArt as any
      requireInstrumentation(
        checks,
        'blank-skin-and-draw-observer',
        summary.blankSkinIds.length >= 1 && summary.drawFramesChecked > 0 && summary.skinsCreated > 0 && hillArt?.stamps > 0,
        {blankSkinIds: summary.blankSkinIds, drawFramesChecked: summary.drawFramesChecked, skinsCreated: summary.skinsCreated,
          mapStamps: hillArt?.stamps},
      )
      addCheck(
        checks,
        'no-placeholder-drawn-in-play',
        summary.placeholderViolations.length === 0,
        {violations: summary.placeholderViolations, hops: hopResults},
      )
      addCheck(
        checks,
        'zero-blank-costumes-in-kept-zones',
        artReadyAt !== null && summary.remainingBlank === 0 && summary.totalCostumes > 0,
        {artReadyAt, kept, totalCostumes: summary.totalCostumes, remainingBlank: summary.remainingBlank, blanksByZone: summary.blanksByZone},
      )
      evidence.hops = hopResults
      evidence.summary = summary
      errors.push(...session.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, session.page, 'no-placeholder')
      errors.push('case failed: ' + shortError(error))
    } finally {
      await session.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}
