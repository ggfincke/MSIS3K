// tools/verify/player-cases-runtime.ts
// verify keyboard & gamepad pause diagnostics, idle-frame pass counts & broadcast receiver order

import {loadavg} from 'node:os'
import {
  MARKS,
  addCheck,
  clickMenuItem,
  finishCase,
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
  type CaseDefinition,
  type CheckRecord,
  type VerifyContext,
} from './player-runtime.ts'

interface StepSample {
  passes: number
  ticks: number
  frames: number
  mode: string
  smooth: number
}

function summarizePasses(log: StepSample[]) {
  const bucket = (rows: StepSample[]) => {
    const passes = rows.map(row => row.passes).sort((a, b) => a - b)
    if (!passes.length) return null
    const mean = Number((passes.reduce((sum, n) => sum + n, 0) / passes.length).toFixed(2))
    return {
      frames: passes.length,
      min: passes[0],
      median: passes[passes.length >> 1],
      max: passes[passes.length - 1],
      mean,
    }
  }
  return {
    smooth: [...new Set(log.map(row => row.smooth))],
    modes: [...new Set(log.map(row => row.mode))],
    noTick: bucket(log.filter(row => row.ticks === 0)),
    tick: bucket(log.filter(row => row.ticks > 0)),
  }
}

async function attachSequencerWatch(page: any): Promise<boolean> {
  return page.evaluate(() => {
    const v = (window as any).__msis3Verify
    const runtime = v?.vm?.runtime
    const sequencer = runtime?.sequencer
    const stage = runtime?.getTargetForStage()
    if (!sequencer || !stage) return false
    const field = (name: string) => stage.lookupVariableByNameAndType(name, '')
    const tick = field('hfr_tick')
    const mode = field('mode')
    const smooth = field('hfr_smooth')
    const frame = field('hfr_frame')
    if (!tick || !mode || !smooth || !frame) return false

    v.stepLog = [] as StepSample[]
    v.stageLookups = 0
    if (!v.lookupHooked) {
      const origLookup = stage.lookupVariableByNameAndType.bind(stage)
      stage.lookupVariableByNameAndType = (name: string, type: string, ...rest: any[]) => {
        if (name === 'mode' || name === 's3k_over') v.stageLookups++
        return origLookup(name, type, ...rest)
      }
      v.lookupHooked = true
    }
    if (!v.sequencerHooked) {
      const origStepThreads = sequencer.stepThreads.bind(sequencer)
      const origStepThread = sequencer.stepThread.bind(sequencer)
      let counts = new Map<any, number>()
      sequencer.stepThread = (thread: any) => {
        counts.set(thread, (counts.get(thread) ?? 0) + 1)
        return origStepThread(thread)
      }
      sequencer.stepThreads = () => {
        counts = new Map()
        const beforeTick = Number(tick.value)
        const beforeFrame = Number(frame.value)
        const done = origStepThreads()
        v.stepLog.push({
          passes: Math.max(0, ...counts.values()),
          ticks: Number(tick.value) - beforeTick,
          frames: Number(frame.value) - beforeFrame,
          mode: String(mode.value),
          smooth: Number(smooth.value),
        })
        return done
      }
      v.sequencerHooked = true
    }
    return true
  })
}

async function sampleSequencerWindow(page: any, ms: number) {
  await page.evaluate(() => {
    const v = (window as any).__msis3Verify
    v.stepLog = []
    v.stageLookups = 0
  })
  await wait(ms)
  const {log, lookups} = await page.evaluate(() => ({
    log: (window as any).__msis3Verify.stepLog as StepSample[],
    lookups: (window as any).__msis3Verify.stageLookups as number,
  }))
  return {...summarizePasses(log), lookups}
}

export const pauseDiagnosticsCase: CaseDefinition = {
  id: 'pause-diagnostics',
  group: 'runtime',
  summary: 'Verify keyboard (Enter/Escape) and simulated standard gamepad (Start/B) pause & resume reliability at 240 Hz RAF, gamepad poll cadence & worst gap, cached stage variable lookups, and device prompt switching.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'navigator.getGamepads shim', 'stage lookup counter'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Uses an emulated 240 Hz requestAnimationFrame loop (MessageChannel) and synthetic navigator.getGamepads() state rather than physical controller hardware or a 240 Hz monitor.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const evidence: Record<string, unknown> = {
      hosting: ctx.exportServer!.hostingChecks,
      roundsRequested: ctx.options.rounds,
      holdMs: ctx.options.holdMs,
      loadAvgStart: Number(loadavg()[0].toFixed(2)),
    }
    let screenshot: string | undefined

    const session = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      emulate240Hz: true,
      emulateGamepad: true,
      localStorage: {autoPause: false, smooth: true, music: 0, sfx: 0, voice: 0},
    })
    try {
      const {page} = session
      await startActFromTitle(page, 3, 1, ctx.options.timeoutMs)
      await verifyBaseInstrumentation(page, checks)
      const seqReady = await attachSequencerWatch(page)
      requireInstrumentation(checks, 'lookup-counter-hook', seqReady, {seqReady})
      await waitTicksAdvance(page, 80, 25_000)

      // keyboard pause & resume while idle and while moving right
      const keyRounds: Record<string, unknown>[] = []
      for (const trigger of ['Enter', 'Escape'] as const) {
        await page.keyboard.down('ArrowRight')
        await wait(250)
        await page.keyboard.press(trigger, {delay: 70})
        await page.keyboard.up('ArrowRight')
        const paused = await page.waitForSelector('.mm-page-pause', {timeout: 3000}).then(() => true, () => false)
        const promptKey = await page.textContent('.mm-key-select').catch(() => null)
        const pauseState = await readState(page)
        await clickMenuItem(page, 'pause', 0)
        const resumed = await waitPlay(page, {zone: 2, act: 1, timeoutMs: 5000}).then(() => true, () => false)
        const afterState = await readState(page)
        keyRounds.push({trigger, paused, promptKey, pauseMode: pauseState?.mode, resumed, afterMode: afterState?.mode})
        await wait(200)
      }
      const keyOk = keyRounds.every(r => r.paused && r.pauseMode === 'pause' && r.resumed && r.afterMode === 'play' && r.promptKey === 'Enter')
      evidence.keyboardPause = keyRounds
      addCheck(checks, 'keyboard-pause-resume', keyOk, keyRounds)

      // verify web/controls.ts caches stage var lookups during active gamepad polling
      await page.evaluate(() => { (window as any).__msis3Verify.stageLookups = 0 })
      await wait(1200)
      const idleLookups = await page.evaluate(() => (window as any).__msis3Verify.stageLookups as number)
      evidence.stageVarLookupsDuringPolling = idleLookups
      addCheck(checks, 'gamepad-stage-var-lookups-cached', idleLookups <= 4, {idleLookups})

      // gamepad pause/resume rounds w/ diagnostics (reads per press, worst gap, missed rounds, movement between rounds)
      const missed: Record<string, unknown>[] = []
      const readsPerPress: number[] = []
      let worstGapMs = 0
      let padPromptSeen: string | null = null
      const holdPad = (index: number, down: boolean) =>
        page.evaluate(([i, on]: [number, boolean]) => {
          (window as any).__msis3Verify.pad.buttons[i] = {pressed: on, value: on ? 1 : 0}
        }, [index, down])

      for (let round = 0; round < ctx.options.rounds; round++) {
        if (round % 3 === 0) {
          await holdPad(15, true)
          await wait(220)
          await holdPad(15, false)
          await wait(120)
        }
        const before = await readState(page)
        const press: {reads: number; gapMs: number} = await page.evaluate(
          (ms: number) => (window as any).__msis3Verify.pressPad(9, ms),
          ctx.options.holdMs,
        )
        const paused = await page.waitForFunction(
          () => {
            const s = (window as any).__msis3Verify?.read()
            return s?.mode === 'pause' && !s?.menuHidden
          },
          null,
          {timeout: 2500, polling: 25},
        ).then(() => true, () => false)
        readsPerPress.push(press.reads)
        worstGapMs = Math.max(worstGapMs, press.gapMs)
        if (!paused) {
          missed.push({round, phase: 'pause', before, after: await readState(page), ...press})
          continue
        }
        padPromptSeen ??= await page.textContent('.mm-key-select').catch(() => null)
        await wait(120)
        await page.evaluate(() => (window as any).__msis3Verify.pressPad(1, 140))
        const resumed = await page.waitForFunction(
          () => {
            const s = (window as any).__msis3Verify?.read()
            return s?.mode === 'play' && s?.menuHidden
          },
          null,
          {timeout: 4000, polling: 25},
        ).then(() => true, () => false)
        if (!resumed) missed.push({round, phase: 'resume', after: await readState(page)})
        await wait(120)
      }

      const totalPadPolls = await page.evaluate(() => (window as any).__msis3Verify.padPollTotal as number)
      const fewestReads = readsPerPress.length ? Math.min(...readsPerPress) : 0
      requireInstrumentation(checks, 'gamepad-polling-observed', totalPadPolls > 0 && fewestReads > 0, {
        totalPadPolls,
        fewestReads,
      })

      evidence.gamepadPause = {
        rounds: ctx.options.rounds,
        missed,
        fewestReads,
        worstGapMs,
        totalPadPolls,
        padPromptSeen,
        loadAvgEnd: Number(loadavg()[0].toFixed(2)),
      }
      addCheck(
        checks,
        'gamepad-pause-resume-zero-misses',
        missed.length === 0 && padPromptSeen === 'A',
        evidence.gamepadPause,
      )
      errors.push(...session.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, session.page, 'pause-diagnostics')
      errors.push('case failed: ' + shortError(error))
    } finally {
      await session.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}

export const idleFramesBroadcastOrderCase: CaseDefinition = {
  id: 'idle-frames-broadcast-order',
  group: 'runtime',
  summary: 'Verify Smooth motion off performs one sequencer pass on no-tick frames at 240 Hz (no 12.5 ms spin) across play/pause/title, and verify ?check-receivers observes zero broadcast receiver order differences with Smooth motion on.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'sequencer.stepThreads/stepThread', 'window.receiverCheck (?check-receivers)'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Emulates 240 Hz requestAnimationFrame via MessageChannel so headless Chromium generates genuine no-tick frames while keeping TurboWarp frameLoop and sequencer unmodified.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const evidence: Record<string, unknown> = {hosting: ctx.exportServer!.hostingChecks}
    let screenshot: string | undefined

    // sub-run A: Smooth motion OFF -> idle (noTick) frames must stay at 1 pass
    const offSession = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      emulate240Hz: true,
      localStorage: {smooth: false, autoPause: false, music: 0, sfx: 0, voice: 0},
    })
    const patchWarnings: string[] = []
    offSession.page.on('console', (msg: any) => {
      if (msg.type() === 'warning' && /runtime changed|clock changed/i.test(msg.text())) {
        patchWarnings.push(msg.text())
      }
    })
    try {
      const {page} = offSession
      await waitMark(page, MARKS.loaded, ctx.options.timeoutMs)
      await startActFromTitle(page, 3, 1, ctx.options.timeoutMs)
      await verifyBaseInstrumentation(page, checks)
      const hooked = await attachSequencerWatch(page)
      requireInstrumentation(checks, 'sequencer-pass-hook', hooked, {hooked})
      await waitTicksAdvance(page, 60, 20_000)

      const idlePlay = await sampleSequencerWindow(page, 1800)
      await page.keyboard.down('ArrowRight')
      const runningPlay = await sampleSequencerWindow(page, 1200)
      await page.keyboard.up('ArrowRight')

      await openPauseMenu(page)
      const paused = await sampleSequencerWindow(page, 900)
      await clickMenuItem(page, 'pause', 3)
      await page.waitForSelector('.mm-page-confirm', {timeout: 10_000})
      await clickMenuItem(page, 'confirm', 1)
      await page.waitForSelector('.mm-page-title', {timeout: 15_000})
      const titleAfterQuit = await sampleSequencerWindow(page, 900)

      const samples = {idlePlay, runningPlay, paused, titleAfterQuit}
      const noTickSeen = [idlePlay, runningPlay, paused, titleAfterQuit].every(s => (s.noTick?.frames ?? 0) > 0)
      requireInstrumentation(checks, 'no-tick-frames-observed', noTickSeen, samples)

      const passBoundOk = [idlePlay, runningPlay, paused, titleAfterQuit].every(
        s => s.smooth.length === 1 && s.smooth[0] === 0 &&
          (s.noTick?.median ?? 99) === 1 && (s.noTick?.max ?? 99) <= 2,
      )
      evidence.smoothOff = {samples, patchWarnings: [...patchWarnings]}
      addCheck(checks, 'smooth-off-idle-frames-single-pass', passBoundOk && patchWarnings.length === 0, evidence.smoothOff)
      errors.push(...offSession.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, offSession.page, 'idle-frames-off')
      errors.push('smooth-off failed: ' + shortError(error))
    } finally {
      await offSession.close()
    }

    // sub-run B: Smooth motion ON + ?check-receivers -> verify receiverCheck runs & has 0 differences
    const onSession = await openPageSession(ctx, {
      url: ctx.exportServer!.url + '?check-receivers',
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      emulate240Hz: true,
      localStorage: {smooth: true, autoPause: false, music: 0, sfx: 0, voice: 0},
    })
    const onWarnings: string[] = []
    onSession.page.on('console', (msg: any) => {
      if (msg.type() === 'warning' && /runtime changed|clock changed/i.test(msg.text())) {
        onWarnings.push(msg.text())
      }
    })
    try {
      const {page} = onSession
      await startActFromTitle(page, 3, 1, ctx.options.timeoutMs)
      await attachSequencerWatch(page)
      await waitTicksAdvance(page, 50, 20_000)

      await page.keyboard.down('ArrowRight')
      await wait(900)
      await page.keyboard.press('z', {delay: 140})
      await wait(500)
      await page.keyboard.up('ArrowRight')

      // pause, resume, then jump to another zone to exercise cross-zone broadcast sets
      await openPauseMenu(page)
      await wait(250)
      await clickMenuItem(page, 'pause', 0)
      await waitPlay(page, {zone: 2, act: 1, timeoutMs: 15_000})

      await page.evaluate(() => (window as any).__msis3Verify.enterZone(3, 1))
      await waitPlay(page, {zone: 3, act: 1, timeoutMs: ctx.options.timeoutMs})
      await waitTicksAdvance(page, 40, 20_000)

      const smoothOnPlay = await sampleSequencerWindow(page, 900)
      const receiverCheck = await page.evaluate(() => (window as any).receiverCheck ?? null)

      const hasReceiverCheck = Boolean(receiverCheck && receiverCheck.calls > 0 && receiverCheck.receivers > 0)
      requireInstrumentation(checks, 'receiver-check-instrumentation', hasReceiverCheck, {receiverCheck})

      const okOn = hasReceiverCheck && receiverCheck.differences === 0 &&
        onWarnings.length === 0 && smoothOnPlay.smooth.includes(1)
      evidence.smoothOnBroadcastOrder = {receiverCheck, smoothOnPlay, patchWarnings: onWarnings}
      addCheck(checks, 'broadcast-receiver-order-zero-differences', okOn, evidence.smoothOnBroadcastOrder)
      errors.push(...onSession.errors)
    } catch (error) {
      screenshot ??= await saveFailureShot(ctx, onSession.page, 'broadcast-order')
      errors.push('broadcast-order failed: ' + shortError(error))
    } finally {
      await onSession.close()
    }

    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}
