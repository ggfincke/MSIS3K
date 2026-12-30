// tools/verify/player-cases-flow.ts
// verify title interactivity during load, cancel/back, enter code & archive download fault retries

import {stages, zones} from '../../web/maps.ts'
import {
  MARKS,
  STORAGE_KEY,
  addCheck,
  clickMenuItem,
  finishCase,
  makeSyntheticWav,
  openPageSession,
  quitPlayToTitle,
  readState,
  requireInstrumentation,
  saveFailureShot,
  shortError,
  startFaultProxy,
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

const CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
const CODE_VERSION = 2

// exact 40-bit handoff code encoder matching engine/session/progress.py s3k_code_encode
export function encodeZoneCode(issuer: number, lives: number, emeralds: number, score: number): {digits: number[]; text: string} {
  const scoreUnits = Math.floor(score / 10_000)
  const packed = (((BigInt(CODE_VERSION * 32 + issuer) * 128n + BigInt(lives)) * 128n + BigInt(emeralds)) * 1024n) +
    BigInt(scoreUnits)
  let n = packed * 256n + (packed % 251n)
  const digits: number[] = []
  for (let i = 0; i < 8; i++) {
    digits.unshift(Number(n % 32n) + 1)
    n /= 32n
  }
  return {digits, text: digits.map(d => CODE_ALPHABET[d - 1]).join('')}
}

export async function readCodeEntry(page: any): Promise<number[] | null> {
  return page.evaluate(() => {
    const vm = (window as any).__msis3Verify?.vm
    const stage = vm?.runtime?.getTargetForStage()
    const list = stage?.lookupVariableByNameAndType('s3k_code_entry', 'list')
    return list ? list.value.map(Number) : null
  })
}

export async function enterCodeDigits(page: any, digits: number[]): Promise<void> {
  // repeated keys need a released simulation tick to produce another edge
  const release = (latch: string) => page.waitForFunction(
    (name: string) => Number((window as any).__msis3Verify.readVar(name)) === 0,
    latch, {timeout: 3000},
  )
  for (let slot = 1; slot <= digits.length; slot++) {
    const target = digits[slot - 1]
    for (let guard = 0; guard < 40; guard++) {
      const currentList = await readCodeEntry(page)
      if (!currentList) throw new Error('Missing s3k_code_entry list on stage')
      const value = currentList[slot - 1]
      if (value === target) break
      const upSteps = (target - value + 32) % 32
      const downSteps = (value - target + 32) % 32
      const key = upSteps <= downSteps ? 'ArrowUp' : 'ArrowDown'
      await page.keyboard.press(key, {delay: 45})
      await release(key === 'ArrowUp' ? 'menu_up_prev' : 'menu_down_prev')
      await page.waitForFunction(
        ([idx, prev]: [number, number]) => {
          const stage = (window as any).__msis3Verify?.vm?.runtime?.getTargetForStage()
          const list = stage?.lookupVariableByNameAndType('s3k_code_entry', 'list')
          return Number(list?.value?.[idx]) !== prev
        },
        [slot - 1, value] as [number, number],
        {timeout: 3000},
      ).catch(() => {})
    }
    if (slot < digits.length) {
      const nextSlot = slot + 1
      for (let guard = 0; guard < 5; guard++) {
        const curSlot = await page.evaluate(() => (window as any).__msis3Verify?.read()?.codeSlot ?? 0)
        if (curSlot === nextSlot) break
        await page.keyboard.press('ArrowRight', {delay: 45})
        await release('menu_right_prev')
        await page.waitForFunction(
          (want: number) => (window as any).__msis3Verify?.read()?.codeSlot === want,
          nextSlot,
          {timeout: 3000},
        ).catch(() => {})
      }
    }
  }
}

async function runTitleOptionsCredits(ctx: VerifyContext, checks: CheckRecord[], errors: string[]) {
  const session = await openPageSession(ctx, {
    url: ctx.exportServer!.url,
    gl: ctx.options.gl,
    timeoutMs: ctx.options.timeoutMs,
  })
  try {
    const {page} = session
    await waitTitle(page)
    const titleAtMs = await page.evaluate(() => Math.round(performance.now()))
    await clickMenuItem(page, 'title', 3)
    await page.waitForSelector('.op', {timeout: 15_000})
    await page.keyboard.press('ArrowDown', {delay: 50})
    await page.keyboard.press('Escape', {delay: 50})
    await waitTitle(page)

    await clickMenuItem(page, 'title', 5)
    await page.waitForSelector('.credits pre', {timeout: 15_000})
    await page.waitForFunction(
      () => {
        const text = document.querySelector('.credits pre')?.textContent ?? ''
        return text.length > 80 && !text.includes('Loading credits') && !text.includes('unavailable')
      },
      null,
      {timeout: 15_000},
    )
    const creditsLength = await page.evaluate(() => document.querySelector('.credits pre')?.textContent?.length ?? 0)
    await page.keyboard.press('Escape', {delay: 50})
    await waitTitle(page)

    await clickMenuItem(page, 'title', 1)
    await clickMenuItem(page, 'acts', 8)
    await clickMenuItem(page, 'characters', 2)
    await waitPlay(page, {zone: 5, act: 1, timeoutMs: ctx.options.timeoutMs})
    await verifyBaseInstrumentation(page, checks)
    const afterStart = await waitTicksAdvance(page, 20)
    addCheck(checks, 'title-options-credits-and-start', afterStart.zone === 5 && afterStart.character === 2, {
      titleAtMs,
      creditsLength,
      afterStart,
    })

    await quitPlayToTitle(page)
    const pages = await page.evaluate(() => (window as any).__msis3Verify.pages)
    errors.push(...session.errors)
    return {titleAtMs, creditsLength, afterStart, pages}
  } catch (error) {
    await saveFailureShot(ctx, session.page, 'title-options-credits')
    throw error
  } finally {
    await session.close()
  }
}

async function runCancelDuringLoad(ctx: VerifyContext, checks: CheckRecord[], errors: string[]) {
  const session = await openPageSession(ctx, {
    url: ctx.exportServer!.url,
    gl: ctx.options.gl,
    timeoutMs: ctx.options.timeoutMs,
  })
  try {
    const {page} = session
    await waitTitle(page)
    await clickMenuItem(page, 'title', 1)
    await clickMenuItem(page, 'acts', 2)
    await clickMenuItem(page, 'characters', 1)
    const sawLoading = await page.waitForSelector('.mm-page-loading', {timeout: 10_000}).then(() => true, () => false)
    await page.keyboard.press('Escape', {delay: 50})
    await page.waitForSelector('.mm-page-characters', {timeout: 10_000})
    await page.keyboard.press('ArrowRight', {delay: 50})
    await waitMark(page, MARKS.loaded, ctx.options.timeoutMs)
    await wait(1200)

    const settled = await page.evaluate(() => ({
      page: document.querySelector('.mm-screen')?.className ?? '',
      activeIndex: (document.querySelector('[aria-current="true"]') as HTMLElement | null)?.dataset.index ?? null,
      menuHidden: Boolean(document.getElementById('menu')?.hidden),
      state: (window as any).__msis3Verify?.read() ?? null,
    }))
    const stayedOnCharacters = sawLoading && settled.page.includes('mm-page-characters') &&
      settled.activeIndex === '2' && !settled.menuHidden && settled.state?.mode !== 'play'
    addCheck(checks, 'cancel-back-leaves-load-on-characters', stayedOnCharacters, {sawLoading, settled})

    await page.keyboard.press('Enter', {delay: 60})
    const entered = await waitPlay(page, {zone: 2, act: 1, timeoutMs: ctx.options.timeoutMs})
    addCheck(checks, 'confirm-after-cancel-enters-play', entered.zone === 2 && entered.character === 2, entered)
    errors.push(...session.errors)
    return {sawLoading, settled, entered}
  } catch (error) {
    await saveFailureShot(ctx, session.page, 'title-cancel-back')
    throw error
  } finally {
    await session.close()
  }
}

// the vm changes modes before the web menu finishes handing the keyboard back
export async function waitCodeScreen(page: any, timeout: number) {
  await page.waitForFunction(() => {
    const state = (window as any).__msis3Verify?.read()
    return state?.mode === 'code' && state.menuHidden && state.zoneCarry === 0
  }, null, {timeout})
}

async function runCodeScreen(ctx: VerifyContext, checks: CheckRecord[], errors: string[]) {
  const session = await openPageSession(ctx, {
    url: ctx.exportServer!.url,
    gl: ctx.options.gl,
    timeoutMs: ctx.options.timeoutMs,
  })
  try {
    const {page} = session
    await waitTitle(page)
    await clickMenuItem(page, 'title', 2)
    await clickMenuItem(page, 'characters', 1)
    await waitCodeScreen(page, ctx.options.timeoutMs)
    const codeOpened = await readState(page)
    const entryList = await readCodeEntry(page)
    requireInstrumentation(checks, 'code-entry-list', Array.isArray(entryList) && entryList.length === 8, {entryList})

    // submit default AAAAAAAA -> must reject with s3k_code_shake > 0 & stay in code mode
    await page.keyboard.press('z', {delay: 70})
    await page.waitForFunction(() => ((window as any).__msis3Verify?.read()?.codeShake ?? 0) > 0, null, {timeout: 10_000})
    const afterBad = await readState(page)
    addCheck(checks, 'code-invalid-rejected', afterBad.mode === 'code' && afterBad.codeOk === 0 && afterBad.codeShake > 0, afterBad)

    // enter a valid issuer=0 (Angel Island -> Hydrocity) code with distinct lives, emeralds & score
    const want = {issuer: 0, lives: 5, emeralds: 3, score: 70_000}
    const code = encodeZoneCode(want.issuer, want.lives, want.emeralds, want.score)
    await enterCodeDigits(page, code.digits)
    const typed = await readCodeEntry(page)
    addCheck(checks, 'code-digits-entered', JSON.stringify(typed) === JSON.stringify(code.digits), {expected: code, typed})

    await page.keyboard.press('z', {delay: 70})
    const fromCode = await waitPlay(page, {zone: 2, act: 1, timeoutMs: ctx.options.timeoutMs})
    const codeCarried = fromCode.zone === 2 && fromCode.act === 1 &&
      fromCode.lives === want.lives && fromCode.emeralds === want.emeralds &&
      fromCode.emeraldCount === 2 && fromCode.score === want.score
    addCheck(checks, 'code-valid-handoff-hydrocity', codeCarried, {code: code.text, want, fromCode})

    // quit to title, re-enter code screen, verify Escape returns to title
    await quitPlayToTitle(page)
    await clickMenuItem(page, 'title', 2)
    await clickMenuItem(page, 'characters', 1)
    await waitCodeScreen(page, 20_000)
    await page.keyboard.press('Escape', {delay: 70})
    await waitTitle(page, 15_000)
    const backOnTitle = await readState(page)
    addCheck(checks, 'code-escape-returns-title', backOnTitle.mode === 'title' && !backOnTitle.menuHidden, backOnTitle)

    errors.push(...session.errors)
    return {codeOpened, afterBad, code: code.text, fromCode, backOnTitle}
  } catch (error) {
    await saveFailureShot(ctx, session.page, 'title-code-screen')
    throw error
  } finally {
    await session.close()
  }
}

// the opening each mode gets from a code: knuckles drops at his own start, tails carries sonic, or tails flies in alone
// knuckles runs first so the cross-zone entry from zone 1 proves a non-default s3k_character survives zone reset
const MUSHROOM_OPENINGS = [
  {
    character: 3, char: 2, intro: 0, carry: 0, sidekick: 0, glide: 0, startX: 128, startY: -1664,
    progress: {lives: 4, emeralds: 5, emeraldCount: 2, score: 70_000},
  },
  {
    character: 0, char: 0, intro: 1, carry: 1, sidekick: 3, glide: 0, startX: 216, startY: -1280,
    progress: {lives: 6, emeralds: 1, emeraldCount: 1, score: 30_000},
  },
  {
    character: 1, char: 0, intro: 2, carry: 1, sidekick: 3, glide: 0, startX: 216, startY: -1280,
    progress: {lives: 5, emeralds: 21, emeraldCount: 3, score: 120_000},
  },
  {
    character: 2, char: 1, intro: 0, carry: 0, sidekick: 0, glide: 1, startX: 216, startY: -1280,
    progress: {lives: 7, emeralds: 43, emeraldCount: 4, score: 90_000},
  },
] as const

async function runMushroomCodes(ctx: VerifyContext, checks: CheckRecord[], errors: string[]) {
  const session = await openPageSession(ctx, {
    url: ctx.exportServer!.url,
    gl: ctx.options.gl,
    timeoutMs: ctx.options.timeoutMs,
  })
  try {
    const {page} = session
    const entries: Record<string, unknown>[] = []
    const issuer = zones.find(zone => zone.id === 'launch-base')!.issuer
    const hill = stages.find(stage => stage.id === 'mushroom-hill')!
    // quitting keeps the old run in memory, so each entry must replace every progress field
    for (const opening of MUSHROOM_OPENINGS) {
      const want = opening.progress
      const code = encodeZoneCode(issuer, want.lives, want.emeralds, want.score)
      await waitTitle(page)
      await clickMenuItem(page, 'title', 2)
      await clickMenuItem(page, 'characters', opening.character)
      await waitCodeScreen(page, ctx.options.timeoutMs)
      await enterCodeDigits(page, code.digits)
      await page.keyboard.press('z', {delay: 70})
      const entered = await waitPlay(page, {zone: hill.zone, act: 1, timeoutMs: ctx.options.timeoutMs})
      // a few ticks in, the opening is armed & still far from landing
      await waitTicksAdvance(page, 3, 20_000)
      const story = await page.evaluate(() => {
        const v = (window as any).__msis3Verify
        return {
          stageTicks: Number(v.readVar('stage_ticks')),
          openingArm: Number(v.readVar('mhz_opening_arm')),
          char: Number(v.readVar('s3k_char')),
          intro: Number(v.readVar('mhz_intro_mode')),
          carry: Number(v.readVar('mhz_intro_carry')),
          glide: Number(v.readVar('mhz_tails_alone_glide')),
          sidekick: Number(v.readVar('s3k_sidekick')),
          startX: Number(v.readVar('checkpoint_x')),
          startY: Number(v.readVar('checkpoint_y')),
          x: Number(v.readVar('player_x')),
          y: Number(v.readVar('player_y')),
          grounded: Number(v.readVar('grounded')),
        }
      })
      const moved = opening.character === 3
        ? story.x === opening.startX && story.y < opening.startY
        : story.x > opening.startX
      const openingOk = story.stageTicks > 0 && story.openingArm === 0 && story.grounded === 0 &&
        story.char === opening.char && story.intro === opening.intro && story.carry === opening.carry &&
        story.glide === opening.glide && story.sidekick === opening.sidekick &&
        story.startX === opening.startX && story.startY === opening.startY && moved
      const ok = entered.zone === hill.zone && entered.act === 1 &&
        entered.character === opening.character && entered.lives === want.lives && entered.score === want.score &&
        entered.emeralds === want.emeralds && entered.emeraldCount === want.emeraldCount && openingOk
      const entry = {code: code.text, opening, entered, story}
      entries.push(entry)
      addCheck(checks, 'code-valid-handoff-mushroom-hill-' + opening.character, ok, entry)
      await quitPlayToTitle(page)
    }
    errors.push(...session.errors)
    return entries
  } catch (error) {
    await saveFailureShot(ctx, session.page, 'title-mushroom-codes')
    throw error
  } finally {
    await session.close()
  }
}

function installVoiceCueObservers() {
  const w = window as any
  const notices: string[] = (w.__msis3FlowNotices = [])
  const captions: string[] = (w.__msis3FlowCaptions = [])
  const watch = (id: string, list: string[]) => {
    const el = document.getElementById(id)
    if (!el) return
    const record = () => {
      const text = el.textContent?.trim()
      if (!el.hidden && text && list.at(-1) !== text) list.push(text)
    }
    new MutationObserver(record).observe(el, {childList: true, characterData: true, subtree: true, attributes: true})
    record()
  }
  const start = () => {
    watch('notice', notices)
    watch('caption', captions)
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start)
  else start()
}

async function runDownloadFaultRetry(ctx: VerifyContext, checks: CheckRecord[], errors: string[]) {
  const proxy = await startFaultProxy(ctx.exportServer!.port, ctx.exportTarget!.archiveRoute, ['cut', 'flip', 'missing'])
  const session = await openPageSession(ctx, {
    url: proxy.url,
    gl: ctx.options.gl,
    timeoutMs: ctx.options.timeoutMs,
    localStorage: {autoPause: false, captions: true, voiceFrequency: 100},
    extraInit: installVoiceCueObservers,
    expectedRequestFailures: true,
    expectedConsolePatterns: [/interrupted|checksum|HTTP 404|Campaign unavailable|Failed to load resource/i],
  })
  try {
    const {page} = session
    const waitFault = async (needle: string) => {
      await page.waitForFunction(
        (text: string) => document.querySelector('.mm-fault')?.textContent?.toLowerCase().includes(text),
        needle.toLowerCase(),
        {timeout: 60_000},
      )
      return page.textContent('.mm-fault')
    }

    // pick character 1 (Sonic, s3k_char === 0) so S3K Voice lines are enabled on act entry
    await waitTitle(page)
    await clickMenuItem(page, 'title', 1)
    await clickMenuItem(page, 'acts', 11)
    await clickMenuItem(page, 'characters', 1)

    const faults: string[] = []
    faults.push(String(await waitFault('interrupted')))

    // back to title during fault & import a distinctive synthetic here-we.wav voice clip
    await page.keyboard.press('Escape', {delay: 50})
    await page.keyboard.press('Escape', {delay: 50})
    await page.keyboard.press('Escape', {delay: 50})
    await waitTitle(page)
    await clickMenuItem(page, 'title', 3)
    await page.click('.op nav button:has-text("Audio")')
    await page.click('button.op-label:text-is("Advanced")')
    const syntheticVoice = makeSyntheticWav(0.37, 523)
    const expectedVoiceSamples = Math.floor(44_100 * 0.37)
    const decodesBeforeImport = await page.evaluate(() => (window as any).__msis3Verify.decodeCalls.length as number)
    const [chooser] = await Promise.all([
      page.waitForEvent('filechooser'),
      page.click('button.op-label:has-text("voice clips")'),
    ])
    await chooser.setFiles([{name: 'here-we.wav', mimeType: 'audio/wav', buffer: syntheticVoice}])
    await page.waitForFunction(
      () => {
        const notice = document.getElementById('notice')
        return Boolean(notice && !notice.hidden && notice.textContent?.includes('Local media loaded'))
      },
      null,
      {timeout: 15_000},
    )
    const importNotice = await page.textContent('#notice')
    const importedVoiceDecode = await page.evaluate(([fromIdx, expectedBytes]: [number, number]) => {
      const calls = (window as any).__msis3Verify.decodeCalls.slice(fromIdx)
      return calls.find((d: any) => !d.failed && d.packedBytes === expectedBytes) ?? null
    }, [decodesBeforeImport, syntheticVoice.length] as [number, number])
    await page.keyboard.press('Escape', {delay: 50})
    await waitTitle(page)

    await clickMenuItem(page, 'title', 1)
    await clickMenuItem(page, 'acts', 11)
    await clickMenuItem(page, 'characters', 1)
    await page.waitForSelector('.mm-fault', {timeout: 15_000})

    await page.keyboard.press('Enter', {delay: 60})
    faults.push(String(await waitFault('checksum')))
    await clickMenuItem(page, 'loading', 0)
    faults.push(String(await waitFault('404')))
    await page.evaluate(() => {
      (window as any).__msis3Verify.audioStarts.length = 0
      const captions = (window as any).__msis3FlowCaptions
      if (Array.isArray(captions)) captions.length = 0
    })
    await page.keyboard.press('Enter', {delay: 60})

    const recovered = await waitPlay(page, {zone: 6, act: 2, timeoutMs: ctx.options.timeoutMs})
    await waitTicksAdvance(page, 25, 20_000)
    const sawVoiceStart = await page.waitForFunction(
      () => (window as any).__msis3Verify?.readAudioStarts?.().some(
        (s: any) => s.sprite === 'S3K Voice' && s.name === 'unleashed-voice-here-we',
      ),
      null,
      {timeout: 10_000},
    ).then(() => true, () => false)

    const voiceCheck = await page.evaluate(([storageKey, customBufId]: [string, number | null]) => {
      const saved = JSON.parse(localStorage.getItem(storageKey) ?? '{}')
      const v = (window as any).__msis3Verify
      const voice = v?.vm?.runtime?.targets?.find((t: any) => t.isOriginal && t.sprite?.name === 'S3K Voice')
      const starts = v?.readAudioStarts?.() ?? []
      const voiceStarts = starts.filter((s: any) => s.sprite === 'S3K Voice')
      const hereWeStart = voiceStarts.find((s: any) => s.name === 'unleashed-voice-here-we') ?? null
      const captions: string[] = ((window as any).__msis3FlowCaptions ?? []).slice()
      const notices: string[] = ((window as any).__msis3FlowNotices ?? []).slice()
      return {
        voicePack: saved.voicePack ?? null,
        s3kChar: Number(v?.readVar?.('s3k_char')),
        hasVoiceSprite: Boolean(voice),
        voiceStarts,
        hereWeStart,
        matchedCustomBuffer: Boolean(customBufId && hereWeStart && hereWeStart.bufferId === customBufId),
        captions,
        customCaptionSeen: captions.includes('[Sonic speaks]'),
        stockCaptionSeen: captions.includes('Here we...'),
        fallbackWarned: notices.some(n => n.includes('No custom voice lines are loaded')),
      }
    }, [STORAGE_KEY, importedVoiceDecode?.id ?? null] as [string, number | null])

    const customPlayedOk = Boolean(
      importedVoiceDecode &&
      Math.abs(importedVoiceDecode.length - expectedVoiceSamples) <= 4 &&
      sawVoiceStart &&
      voiceCheck.matchedCustomBuffer &&
      voiceCheck.hereWeStart?.length === importedVoiceDecode.length &&
      voiceCheck.hereWeStart?.numberOfChannels === 1 &&
      voiceCheck.customCaptionSeen &&
      !voiceCheck.stockCaptionSeen &&
      !voiceCheck.fallbackWarned,
    )
    addCheck(
      checks,
      'download-fault-retry-and-custom-voice-played',
      faults.length === 3 && proxy.servedFaults.join(',') === 'cut,flip,missing' &&
        recovered.zone === 6 && recovered.act === 2 && recovered.character === 1 &&
        voiceCheck.voicePack === 'custom' && voiceCheck.s3kChar === 0 && customPlayedOk,
      {servedFaults: proxy.servedFaults, faults, importNotice, importedVoiceDecode, recovered, sawVoiceStart, voiceCheck},
    )
    errors.push(...session.errors)
    return {servedFaults: proxy.servedFaults, faults, importNotice, importedVoiceDecode, recovered, sawVoiceStart, voiceCheck}
  } catch (error) {
    await saveFailureShot(ctx, session.page, 'title-download-retry')
    throw error
  } finally {
    await session.close()
    await proxy.close()
  }
}

export const titleCancelCodeCase: CaseDefinition = {
  id: 'title-cancel-code',
  group: 'flow',
  summary: 'Title interactivity during load, Back/cancel during load, Enter Code (invalid + valid cross-zone + Escape, & the Launch Base code into Mushroom Hill for all four characters), and archive download fault retries preserving and playing a synthetic imported voice cue.',
  requirements: {
    inputs: ['export'],
    instrumentation: [
      'Scratch.vm',
      'menu MutationObserver',
      'msis3-loaded mark',
      's3k_code_entry list',
      'AudioBufferSourceNode.start',
      'AudioContext.decodeAudioData',
    ],
    capabilities: ['chromium-webgl', 'loopback-http', 'fault-proxy-over-play-ts'],
  },
  limitations: [
    'Archive download faults (cut, flip, missing) use a loopback proxy in front of the real exported play.ts server; all non-fault responses stream unmodified from play.ts.',
  ],
  async run(ctx) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const evidence: Record<string, unknown> = {hosting: ctx.exportServer!.hostingChecks}
    try {
      evidence.titleAndMenus = await runTitleOptionsCredits(ctx, checks, errors)
      evidence.cancelDuringLoad = await runCancelDuringLoad(ctx, checks, errors)
      evidence.codeScreen = await runCodeScreen(ctx, checks, errors)
      evidence.mushroomCodes = await runMushroomCodes(ctx, checks, errors)
      evidence.downloadFaultRetry = await runDownloadFaultRetry(ctx, checks, errors)
    } catch (error) {
      errors.push('case failed: ' + shortError(error))
    }
    return finishCase(this, startedAt, checks, evidence, errors)
  },
}
