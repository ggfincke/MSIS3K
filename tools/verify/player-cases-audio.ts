// tools/verify/player-cases-audio.ts
// verify lazy act-loop decoding/residency and remastered soundtrack fallback & optional real import

import {existsSync} from 'node:fs'
import {readFile} from 'node:fs/promises'
import {basename, resolve} from 'node:path'
import {stages} from '../../web/maps.ts'
import {
  ACT_LOOPS,
  MARKS,
  addCheck,
  clickMenuItem,
  finishCase,
  makeSyntheticOpck,
  makeUndecodableOggVorbis,
  openPageSession,
  openPauseMenu,
  quitPlayToTitle,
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

function installNoticeRecorder() {
  const w = window as any
  const notices: string[] = (w.__msis3Notices = [])
  const observe = () => {
    const el = document.getElementById('notice')
    if (!el) return
    const record = () => {
      const text = el.textContent?.trim()
      if (!el.hidden && text && notices.at(-1) !== text) notices.push(text)
    }
    new MutationObserver(record).observe(el, {childList: true, characterData: true, subtree: true, attributes: true})
    record()
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', observe)
  else observe()
}

async function openAudioOptions(page: any, fromPause: boolean): Promise<void> {
  if (fromPause) {
    await openPauseMenu(page)
    await clickMenuItem(page, 'pause', 2)
  } else {
    await waitTitle(page)
    await clickMenuItem(page, 'title', 3)
  }
  await page.waitForSelector('.op', {timeout: 15_000})
  await page.click('.op nav button:text-is("Audio")')
}

async function importRemasterFile(page: any, file: {name: string; mimeType: string; buffer: Buffer}): Promise<void> {
  const adv = page.locator('button.op-label:text-is("Advanced")')
  const importBtn = page.locator('button.op-label:text-is("Import remaster")')
  if (!await importBtn.isVisible().catch(() => false)) await adv.click()
  const [chooser] = await Promise.all([page.waitForEvent('filechooser'), importBtn.click()])
  await chooser.setFiles([file])
}

interface ActLoopState {
  length: number
  bufferId: number | null
  isPlaying: boolean
  outputLoop: boolean | null
  outputLoopStart: number | null
  outputLoopEnd: number | null
  outputBufferId: number | null
}

interface DecodeEntry {
  id: number | null
  packedBytes: number
  fingerprint: string
  length: number
  numberOfChannels: number
  pcmBytes: number
  duration: number
  failed: boolean
  at: number
}

interface AudioSnapshot {
  states: Record<string, ActLoopState> | null
  playerAttachedLoops: string[]
  standInLoops: string[]
  playerAttachedPcmMb: number
  starts: any[]
  standInStarts: number
  decodeLog: DecodeEntry[]
  decodeCalls: number
  notices: string[]
}

async function readAudioSnapshot(page: any): Promise<AudioSnapshot> {
  return page.evaluate((loops: readonly string[]) => {
    const v = (window as any).__msis3Verify
    const states = v.actLoopStates(loops) as Record<string, ActLoopState> | null
    const playerAttachedLoops = states ? Object.entries(states).filter(([, s]) => s.length > 1).map(([name]) => name) : []
    const standInLoops = states ? Object.entries(states).filter(([, s]) => s.length === 1).map(([name]) => name) : []
    return {
      states,
      playerAttachedLoops,
      standInLoops,
      playerAttachedPcmMb: v.pcmMb() as number,
      starts: (v.readAudioStarts ? v.readAudioStarts() : v.audioStarts.slice()) as any[],
      standInStarts: v.standInStarts as number,
      decodeLog: v.decodeCalls.slice() as DecodeEntry[],
      decodeCalls: v.decodeCalls.length as number,
      notices: ((window as any).__msis3Notices ?? []).slice() as string[],
    }
  }, ACT_LOOPS)
}

export const audioLazyDecodeCase: CaseDefinition = {
  id: 'audio-lazy-decode',
  group: 'audio',
  summary: 'Verify all distinct original act loops stay packed (1-sample stand-in) at load, decode lazily via decodeAudioData on act entry, reuse resident track.buffer on in-zone Restart without re-decoding, and evict distant-zone track.buffer as proven by fresh re-decode & new AudioBuffer identity on revisit.',
  requirements: {
    inputs: ['export'],
    instrumentation: ['Scratch.vm', 'S3K Music soundPlayers', 'AudioBufferSourceNode.start', 'AudioContext.decodeAudioData'],
    capabilities: ['chromium-webgl', 'loopback-http'],
  },
  limitations: [
    'Unobservable directly: private ActTracks.#tracks (track.buffer) and MusicSwap.#decoded fields cannot be enumerated from outside production code, so eviction is proven behaviorally via fresh decodeAudioData + distinct AudioBuffer identity on distant-zone revisit (with in-zone Restart as the resident-reuse control).',
    'Unobservable directly: exact instantaneous total decoded PCM across unplayed sibling track.buffer references and browser GC reclamation timing of released AudioBuffer objects; playerAttachedPcmMb only measures buffers attached to VM soundPlayers.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const checkpoints: Record<string, unknown>[] = []
    const unobservable = [
      'Direct inspection of private ActTracks.#tracks and MusicSwap.#decoded fields',
      'Instantaneous total decoded PCM across unplayed sibling track.buffer references',
      'Browser GC reclamation timing of evicted AudioBuffer objects',
    ]
    const evidence: Record<string, unknown> = {hosting: ctx.exportServer!.hostingChecks, checkpoints, unobservable}
    let screenshot: string | undefined

    const session = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      localStorage: {autoPause: false, soundtrack: 'original', music: 95},
      extraInit: installNoticeRecorder,
    })
    try {
      const {page} = session
      await waitTitle(page)
      await waitMark(page, MARKS.loaded, ctx.options.timeoutMs)
      await verifyBaseInstrumentation(page, checks)

      // before starting any act, all distinct act loops must still hold their 1-sample stand-in buffer
      const atLoad = await readAudioSnapshot(page)
      requireInstrumentation(checks, 'music-sound-bank-present', Boolean(atLoad.states), {
        trackedLoops: atLoad.states ? Object.keys(atLoad.states).length : 0,
      })
      addCheck(
        checks,
        'all-act-loops-packed-at-load',
        atLoad.standInLoops.length === ACT_LOOPS.length && atLoad.playerAttachedLoops.length === 0 && atLoad.standInStarts === 0,
        {
          standInCount: atLoad.standInLoops.length,
          playerAttachedLoops: atLoad.playerAttachedLoops,
          playerAttachedPcmMb: atLoad.playerAttachedPcmMb,
          decodeCallsAtLoad: atLoad.decodeCalls,
        },
      )
      checkpoints.push({
        stage: 'at-load',
        playerAttachedPcmMb: atLoad.playerAttachedPcmMb,
        playerAttachedLoops: atLoad.playerAttachedLoops,
        decodeCalls: atLoad.decodeCalls,
      })

      // mushroom hill keeps both loops after first entry, so verify the second against the first entry's decodes
      const [hillOne, hillTwo] = stages.filter(stage => stage.id === 'mushroom-hill').map(stage => stage.stage)
      const visited = [1, 4, 8, 11, hillOne, hillTwo]
      let mushroomDecodeStart = -1
      let peakPlayerAttachedPcmMb = atLoad.playerAttachedPcmMb
      let act1FirstStart: any = null
      let act1FirstDecode: any = null
      let decodesAfterWalk = atLoad.decodeCalls

      for (const act of visited) {
        const decodesBeforeAct = await page.evaluate(() => {
          const v = (window as any).__msis3Verify
          v.audioStarts.length = 0
          return v.decodeCalls.length as number
        })
        if (act === hillOne) mushroomDecodeStart = decodesBeforeAct
        await startActFromTitle(page, act, 1, ctx.options.timeoutMs)
        await waitTicksAdvance(page, 60, 20_000)
        const loopName = stages[act - 1].audio
        if (act === hillOne || act === hillTwo) {
          await page.waitForFunction((name: string) => (window as any).__msis3Verify.audioStarts.some(
            (start: any) => start.sprite === 'S3K Music' && start.name === name && start.length > 1,
          ), loopName, {timeout: 15_000})
        } else {
          await wait(1200)
        }
        const snap = await readAudioSnapshot(page)
        peakPlayerAttachedPcmMb = Math.max(peakPlayerAttachedPcmMb, snap.playerAttachedPcmMb)

        const loopStart = snap.starts.find((s: any) => s.sprite === 'S3K Music' && s.name === loopName && s.length > 44_100 * 5) ?? null
        const introStart = snap.starts.find((s: any) => s.sprite === 'S3K Music' && s.name === loopName + '-intro' && s.length > 1) ?? null
        const expectedStartOk = act === 4 || act === hillOne || act === hillTwo
          ? Boolean(introStart && loopStart && snap.starts.indexOf(introStart) < snap.starts.indexOf(loopStart))
          : act === 11
            ? Boolean(introStart || loopStart)
            : Boolean(loopStart)

        // verify the act loop was decoded lazily after entering this zone, not eagerly during initial load
        const loopDecodeIdx = loopStart?.bufferId
          ? snap.decodeLog.findIndex(d => !d.failed && d.id === loopStart.bufferId)
          : -1
        const loopDecode = loopDecodeIdx >= 0 ? snap.decodeLog[loopDecodeIdx] : null
        const newActDecodes = snap.decodeLog.slice(decodesBeforeAct).filter(d => !d.failed && d.length > 44_100 * 5)
        const lazyDecodeProven = act === hillTwo
          ? mushroomDecodeStart >= 0 && loopDecodeIdx >= mushroomDecodeStart && loopDecodeIdx < decodesBeforeAct
          : loopStart ? loopDecodeIdx >= decodesBeforeAct : newActDecodes.length > 0

        if (act === 1) {
          act1FirstStart = loopStart
          act1FirstDecode = loopDecode
        }
        decodesAfterWalk = snap.decodeCalls

        const playerBoundOk = snap.playerAttachedLoops.length <= 1 && snap.standInStarts === 0 && snap.playerAttachedPcmMb < 200
        const point = {
          stage: 'act-' + act,
          loopName,
          starts: snap.starts,
          loopBufferId: loopStart?.bufferId ?? null,
          loopDecodeIdx,
          loopFingerprint: loopDecode?.fingerprint,
          decodesBeforeAct,
          ...(act === hillTwo ? {mushroomDecodeStart} : {}),
          newActDecodeCount: newActDecodes.length,
          lazyDecodeProven,
          playerAttachedLoops: snap.playerAttachedLoops,
          playerAttachedPcmMb: snap.playerAttachedPcmMb,
          standInStarts: snap.standInStarts,
        }
        checkpoints.push(point)
        addCheck(checks, 'lazy-decode-act-' + act, expectedStartOk && lazyDecodeProven && playerBoundOk, point)

        // positive residency control: Restart on act 4 reuses resident track.buffer w/ same bufferId & no re-decode
        if (act === 4) {
          const act4FirstBufId = loopStart?.bufferId ?? null
          const act4FirstFp = loopDecode?.fingerprint ?? null
          const decodesBeforeRestart = snap.decodeCalls
          await page.evaluate(() => { (window as any).__msis3Verify.audioStarts.length = 0 })
          await openPauseMenu(page)
          await clickMenuItem(page, 'pause', 1)
          await page.waitForSelector('.mm-page-confirm', {timeout: 10_000})
          await clickMenuItem(page, 'confirm', 1)
          await waitPlay(page, {zone: 2, act: 2, timeoutMs: 25_000})
          await wait(1200)
          const afterRestart = await readAudioSnapshot(page)
          const restartStart = afterRestart.starts.find(
            (s: any) => s.sprite === 'S3K Music' && s.name === loopName && s.length > 44_100 * 5,
          ) ?? null
          const act4Redecoded = Boolean(
            act4FirstFp && afterRestart.decodeLog.slice(decodesBeforeRestart).some(d => !d.failed && d.fingerprint === act4FirstFp),
          )
          const restartResidentOk = Boolean(
            act4FirstBufId && restartStart && restartStart.bufferId === act4FirstBufId && !act4Redecoded && afterRestart.standInStarts === 0,
          )
          addCheck(checks, 'restart-reuses-resident-track-buffer', restartResidentOk, {
            act4FirstBufId,
            restartBufId: restartStart?.bufferId ?? null,
            act4Redecoded,
            starts: afterRestart.starts,
            standInStarts: afterRestart.standInStarts,
          })
        }

        await quitPlayToTitle(page)
      }

      // behavioral proof of ActTracks track.buffer eviction: revisiting Act 1 after distant zones must re-decode fresh
      await page.evaluate(() => { (window as any).__msis3Verify.audioStarts.length = 0 })
      await startActFromTitle(page, 1, 1, ctx.options.timeoutMs)
      await waitTicksAdvance(page, 60, 20_000)
      await wait(1200)
      const revisitSnap = await readAudioSnapshot(page)
      peakPlayerAttachedPcmMb = Math.max(peakPlayerAttachedPcmMb, revisitSnap.playerAttachedPcmMb)
      const revisitStart = revisitSnap.starts.find(
        (s: any) => s.sprite === 'S3K Music' && s.name === 'angel-island-act1' && s.length > 44_100 * 5,
      ) ?? null
      const revisitDecode = revisitStart?.bufferId
        ? revisitSnap.decodeLog.slice(decodesAfterWalk).find(d => !d.failed && d.id === revisitStart.bufferId) ?? null
        : null
      const evictionProven = Boolean(
        act1FirstStart?.bufferId &&
        act1FirstDecode &&
        revisitStart?.bufferId &&
        revisitStart.bufferId !== act1FirstStart.bufferId &&
        revisitDecode &&
        revisitDecode.fingerprint === act1FirstDecode.fingerprint &&
        revisitDecode.packedBytes === act1FirstDecode.packedBytes &&
        revisitSnap.standInStarts === 0,
      )
      const revisitPoint = {
        stage: 'act-1-revisit',
        firstBufferId: act1FirstStart?.bufferId ?? null,
        revisitBufferId: revisitStart?.bufferId ?? null,
        firstFingerprint: act1FirstDecode?.fingerprint ?? null,
        revisitFingerprint: revisitDecode?.fingerprint ?? null,
        decodesAfterWalk,
        totalDecodes: revisitSnap.decodeCalls,
        standInStarts: revisitSnap.standInStarts,
      }
      checkpoints.push(revisitPoint)
      addCheck(checks, 'distant-zone-eviction-verified-by-redecode', evictionProven, revisitPoint)

      requireInstrumentation(
        checks,
        'audio-decode-and-start-observed',
        revisitSnap.decodeCalls > atLoad.decodeCalls && checkpoints.length === visited.length + 2,
        {decodeCalls: revisitSnap.decodeCalls, peakPlayerAttachedPcmMb},
      )
      addCheck(
        checks,
        'zero-standin-starts-and-bounded-player-pcm',
        revisitSnap.standInStarts === 0 && peakPlayerAttachedPcmMb < 200,
        {standInStarts: revisitSnap.standInStarts, peakPlayerAttachedPcmMb},
      )
      evidence.peakPlayerAttachedPcmMb = peakPlayerAttachedPcmMb
      evidence.decodeCalls = revisitSnap.decodeCalls
      errors.push(...session.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, session.page, 'audio-lazy-decode')
      errors.push('case failed: ' + shortError(error))
    } finally {
      await session.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}

export const audioRemasterFallbackCase: CaseDefinition = {
  id: 'audio-remaster-fallback',
  group: 'audio',
  summary: 'Verify remastered soundtrack fallback when no pack is loaded, rejection of invalid OPCK files, graceful fallback to original loops for undecodable and missing tracks in a synthetic OPCK v3 pack, and optional real remaster playback when --remaster is provided.',
  requirements: {
    inputs: ['export'],
    optionalInputs: ['remaster'],
    instrumentation: ['Scratch.vm', 'AudioBufferSourceNode.start', 'AudioContext.decodeAudioData', '#notice MutationObserver'],
    capabilities: ['chromium-webgl', 'loopback-http', 'file-chooser'],
  },
  limitations: [
    'Without a user-supplied --remaster audioremaster.bin (copyrighted third-party audio not shipped in this repository), synthetic OPCK v3 verifies package parsing, UI import, undecodable-track fallback, and missing-track fallback; real Vorbis remaster playback & loopStart verification requires --remaster PATH.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const evidence: Record<string, unknown> = {
      hosting: ctx.exportServer!.hostingChecks,
      realRemasterRequested: Boolean(ctx.options.remasterPath),
    }
    let screenshot: string | undefined

    const session = await openPageSession(ctx, {
      url: ctx.exportServer!.url,
      gl: ctx.options.gl,
      timeoutMs: ctx.options.timeoutMs,
      localStorage: {autoPause: false, soundtrack: 'original', music: 95},
      extraInit: installNoticeRecorder,
    })
    try {
      const {page} = session
      await waitTitle(page)
      await waitMark(page, MARKS.loaded, ctx.options.timeoutMs)
      await verifyBaseInstrumentation(page, checks)

      // 1. select Remastered with no package imported -> shows '*' & falls back to original in play
      await openAudioOptions(page, false)
      await page.click('button.op-label:text-is("Soundtrack")')
      const unimportedLabel = await page.locator('button.op-value[aria-label^="Soundtrack "]').textContent()
      const footerHelp = await page.locator('.op footer p').textContent()
      await page.keyboard.press('Escape', {delay: 50})
      await waitTitle(page)

      await page.evaluate(() => { (window as any).__msis3Verify.audioStarts.length = 0 })
      await startActFromTitle(page, 1, 1, ctx.options.timeoutMs)
      await waitTicksAdvance(page, 50, 20_000)
      await wait(1000)
      const noPackSnap = await readAudioSnapshot(page)
      const noPackFallbackOk = Boolean(unimportedLabel?.includes('Remastered *')) &&
        Boolean(footerHelp?.includes('Original media plays until then')) &&
        noPackSnap.notices.some(n => n.includes('No remastered soundtrack is loaded')) &&
        noPackSnap.starts.some((s: any) => s.name === 'angel-island-act1' && s.length > 44_100 * 5) &&
        noPackSnap.standInStarts === 0
      evidence.noPackFallback = {unimportedLabel, footerHelp, notices: noPackSnap.notices, starts: noPackSnap.starts}
      addCheck(checks, 'remaster-missing-pack-falls-back-to-original', noPackFallbackOk, evidence.noPackFallback)

      // 2. invalid non-OPCK file rejected cleanly with notice
      await quitPlayToTitle(page)
      await openAudioOptions(page, false)
      await importRemasterFile(page, {
        name: 'corrupt.bin',
        mimeType: 'application/octet-stream',
        buffer: Buffer.from('NOT_AN_OPCK_ARCHIVE_000000000000'),
      })
      await page.waitForFunction(
        () => ((window as any).__msis3Notices ?? []).some((n: string) => n.includes('Not a Sonic 3 A.I.R. audio package')),
        null,
        {timeout: 15_000},
      )
      const afterBadFile = await readAudioSnapshot(page)
      addCheck(
        checks,
        'invalid-opck-file-rejected',
        afterBadFile.notices.some(n => n.includes('Not a Sonic 3 A.I.R. audio package')),
        {notices: afterBadFile.notices},
      )

      // 3. valid OPCK v3 w/ undecodable track 01 & omitted track 02 -> import succeeds, both acts fall back to original
      const metadata = JSON.stringify({
        '01': {File: 'aiz1_broken.ogg', LoopStart: 44100, Name: 'Synthetic Broken AIZ1'},
      })
      const syntheticOpck = makeSyntheticOpck([
        ['data/audio/remastered/audio_replacements.json', new TextEncoder().encode(metadata)],
        ['data/audio/remastered/aiz1_broken.ogg', makeUndecodableOggVorbis(44_100)],
      ])
      await importRemasterFile(page, {
        name: 'synthetic-audioremaster.bin',
        mimeType: 'application/octet-stream',
        buffer: syntheticOpck,
      })
      await page.waitForFunction(
        () => ((window as any).__msis3Notices ?? []).some((n: string) => n.includes('Local media loaded')),
        null,
        {timeout: 15_000},
      )
      await page.keyboard.press('Escape', {delay: 50})
      await waitTitle(page)

      // start Act 1 -> track 01 decode fails -> warns & plays original angel-island-act1
      await page.evaluate(() => { (window as any).__msis3Verify.audioStarts.length = 0 })
      await startActFromTitle(page, 1, 1, ctx.options.timeoutMs)
      await waitTicksAdvance(page, 50, 20_000)
      await wait(1200)
      const act1Snap = await readAudioSnapshot(page)
      const decodeFailedOk = act1Snap.notices.some(n => n.includes('Could not decode Synthetic Broken AIZ1')) &&
        act1Snap.starts.some((s: any) => s.name === 'angel-island-act1' && s.length > 44_100 * 5) &&
        act1Snap.standInStarts === 0
      evidence.undecodableTrackFallback = {notices: act1Snap.notices, starts: act1Snap.starts, standInStarts: act1Snap.standInStarts}
      addCheck(checks, 'undecodable-remaster-track-falls-back-to-original', decodeFailedOk, evidence.undecodableTrackFallback)

      // start Act 2 -> track 02 absent from OPCK -> warns & plays original angel-island-act2
      await quitPlayToTitle(page)
      await page.evaluate(() => { (window as any).__msis3Verify.audioStarts.length = 0 })
      await startActFromTitle(page, 2, 1, ctx.options.timeoutMs)
      await waitTicksAdvance(page, 50, 20_000)
      await wait(1200)
      const act2Snap = await readAudioSnapshot(page)
      const missingTrackOk = act2Snap.notices.some(n => n.includes('No remastered music for angel-island-act2')) &&
        act2Snap.starts.some((s: any) => s.name === 'angel-island-act2' && s.length > 44_100 * 5) &&
        act2Snap.standInStarts === 0
      evidence.missingTrackFallback = {notices: act2Snap.notices, starts: act2Snap.starts, standInStarts: act2Snap.standInStarts}
      addCheck(checks, 'missing-remaster-track-falls-back-to-original', missingTrackOk, evidence.missingTrackFallback)

      // 4. optional real remaster playback & switch back to original when --remaster PATH is supplied
      if (ctx.options.remasterPath) {
        const remasterFile = resolve(ctx.options.remasterPath)
        if (!existsSync(remasterFile)) throw new Error('Missing --remaster file: ' + remasterFile)
        await quitPlayToTitle(page)
        await openAudioOptions(page, false)
        await importRemasterFile(page, {
          name: basename(remasterFile),
          mimeType: 'application/octet-stream',
          buffer: await readFile(remasterFile),
        })
        await wait(600)
        await page.keyboard.press('Escape', {delay: 50})
        await waitTitle(page)

        await page.evaluate(() => { (window as any).__msis3Verify.audioStarts.length = 0 })
        await startActFromTitle(page, 1, 1, ctx.options.timeoutMs)
        await waitTicksAdvance(page, 50, 20_000)
        await wait(1200)
        const realSnap = await readAudioSnapshot(page)
        const remasterStart = realSnap.starts.find(
          (s: any) => s.sprite === 'S3K Music' && s.name === 'angel-island-act1' && s.length > 44_100,
        ) ?? null
        const remasterLive = realSnap.states?.['angel-island-act1'] ?? null
        // check live loop on the actual started AudioBufferSourceNode (set by web/audio.ts after start())
        const remasterPlayed = Boolean(
          remasterStart &&
          remasterStart.loop === true &&
          remasterStart.loopEnd > 0 &&
          remasterLive?.isPlaying === true &&
          remasterLive?.outputLoop === true &&
          remasterLive?.outputBufferId === remasterStart.bufferId,
        )

        // switch Soundtrack back to Original from Pause -> Options and confirm original resumes
        await page.evaluate(() => { (window as any).__msis3Verify.audioStarts.length = 0 })
        await openAudioOptions(page, true)
        await page.click('button.op-label:text-is("Soundtrack")')
        await page.keyboard.press('Escape', {delay: 50})
        await page.waitForSelector('.mm-page-pause', {timeout: 10_000})
        await clickMenuItem(page, 'pause', 0)
        await waitPlay(page, {zone: 1, act: 1, timeoutMs: 20_000})
        await wait(1200)
        const backSnap = await readAudioSnapshot(page)
        const restoredStart = backSnap.starts.find(
          (s: any) => s.sprite === 'S3K Music' && s.name === 'angel-island-act1' && s.length > 44_100 * 5,
        ) ?? null
        const restoredLive = backSnap.states?.['angel-island-act1'] ?? null
        const originalRestored = Boolean(
          restoredStart &&
          restoredStart.loop === false &&
          restoredStart.bufferId !== remasterStart?.bufferId &&
          (!restoredLive?.isPlaying || restoredLive?.outputLoop === false),
        )

        evidence.realRemaster = {
          file: remasterFile,
          remasterStart,
          remasterLive,
          restoredStart,
          restoredLive,
          remasterStarts: realSnap.starts,
          restoredStarts: backSnap.starts,
          standInStarts: backSnap.standInStarts,
        }
        addCheck(checks, 'real-remaster-playback-and-original-restore', remasterPlayed && originalRestored && backSnap.standInStarts === 0, evidence.realRemaster)
      } else {
        evidence.realRemaster = {tested: false, reason: 'No --remaster audioremaster.bin provided'}
      }

      const finalSnap = await readAudioSnapshot(page)
      requireInstrumentation(checks, 'audio-fallback-instrumentation', finalSnap.decodeCalls > 0 && finalSnap.notices.length >= 3, {
        decodeCalls: finalSnap.decodeCalls,
        noticeCount: finalSnap.notices.length,
      })
      errors.push(...session.errors)
    } catch (error) {
      screenshot = await saveFailureShot(ctx, session.page, 'audio-remaster-fallback')
      errors.push('case failed: ' + shortError(error))
    } finally {
      await session.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}
