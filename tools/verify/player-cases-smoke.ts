// tools/verify/player-cases-smoke.ts
// verify disconnected standalone offline html export and npm run play local server smoke

import {spawn, type ChildProcess} from 'node:child_process'
import {existsSync, statSync} from 'node:fs'
import {hashFile} from './batch.ts'
import {readFile} from 'node:fs/promises'
import {dirname, resolve} from 'node:path'
import {pathToFileURL} from 'node:url'
import {
  addCheck,
  finishCase,
  httpProbe,
  openPageSession,
  requireInstrumentation,
  saveFailureShot,
  shortError,
  stopChildProcess,
  wait,
  type CaseDefinition,
  type CheckRecord,
  type VerifyContext,
} from './player-runtime.ts'

async function verifyNativePlayerPage(
  page: any,
  checks: CheckRecord[],
  timeoutMs: number,
  expectPickerVisible: boolean,
): Promise<Record<string, unknown>> {
  await page.waitForFunction(
    () => {
      const start = document.getElementById('start') as HTMLButtonElement | null
      const status = document.getElementById('status')?.textContent ?? ''
      return Boolean((start && !start.disabled) || status.includes('failed'))
    },
    null,
    {timeout: timeoutMs},
  )

  const loaded = await page.evaluate(() => {
    const sa3 = (window as any).sa3
    const status = document.getElementById('status')?.textContent ?? ''
    const start = document.getElementById('start') as HTMLButtonElement | null
    const picker = document.getElementById('archive') as HTMLSelectElement | null
    return {
      hasSa3: Boolean(sa3 && sa3.ready === true),
      status,
      startDisabled: Boolean(start?.disabled),
      pickerHidden: Boolean(picker?.hidden),
      pickerCount: picker?.options.length ?? 0,
      archive: sa3?.archive?.() ?? null,
      viewport: sa3?.viewport?.() ?? null,
      audio: sa3?.audio?.() ?? null,
    }
  })

  requireInstrumentation(checks, 'native-player-sa3-probe', loaded.hasSa3, {
    hasSa3: loaded.hasSa3,
    status: loaded.status,
  })
  const bootOk = loaded.hasSa3 && !loaded.startDisabled && loaded.status.startsWith('TurboWarp') &&
    loaded.pickerHidden === !expectPickerVisible &&
    (loaded.viewport?.canvas?.width ?? 0) > 0 && (loaded.viewport?.canvas?.height ?? 0) > 0
  addCheck(checks, 'native-player-boot-and-viewport', bootOk, loaded)

  await page.click('#start')
  await page.waitForFunction(
    () => {
      const state = (window as any).sa3?.read?.()
      if (!state) return false
      return Number(state.title_ticks ?? 0) > 5 || Number(state.stage_ticks ?? 0) > 5 || Number(state.hfr_tick ?? 0) > 5
    },
    null,
    {timeout: 30_000},
  )
  await wait(800)

  // send confirm key to advance from title into gameplay if on native title screen
  await page.keyboard.press('z', {delay: 80})
  await wait(800)

  const running = await page.evaluate(() => {
    const sa3 = (window as any).sa3
    const state = sa3?.read?.() ?? {}
    const clock = sa3?.clock?.() ?? null
    const sprites = sa3?.sprites?.() ?? []
    return {
      mode: state.mode ?? null,
      titleTicks: Number(state.title_ticks ?? 0),
      stageTicks: Number(state.stage_ticks ?? 0),
      hfrTick: Number(state.hfr_tick ?? 0),
      clock: clock ? {frames: clock.frames, fps: clock.fps, p50: clock.p50} : null,
      spriteCount: sprites.length,
      startLabel: document.getElementById('start')?.textContent ?? '',
    }
  })
  const runningOk = (running.clock?.frames ?? 0) > 0 && running.spriteCount > 0 &&
    (running.titleTicks > 0 || running.stageTicks > 0 || running.hfrTick > 0)
  addCheck(checks, 'native-player-start-and-ticks', runningOk, running)

  await page.click('#stop')
  await wait(250)
  return {loaded, running}
}

export const offlineHtmlSmokeCase: CaseDefinition = {
  id: 'offline-html-smoke',
  group: 'smoke',
  summary: 'Open a standalone offline export HTML file via file:// in an offline browser context blocking all http/https/ws requests, verify window.sa3 instrumentation, viewport, audio context, Start, live ticks, and Stop.',
  requirements: {
    inputs: ['offline'],
    instrumentation: ['window.sa3.ready', 'sa3.clock()', 'sa3.read()', 'sa3.viewport()'],
    capabilities: ['chromium-webgl', 'file-url-offline-context'],
  },
  limitations: [
    'Verifies standalone offline player boot, CSP/offline isolation, Start, ticks, and Stop; does not replay full campaign acts in the offline single-file wrapper.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const htmlPath = resolve(ctx.options.offlineHtml!)
    const evidence: Record<string, unknown> = {offlineHtml: htmlPath}
    let screenshot: string | undefined

    if (!existsSync(htmlPath)) {
      errors.push('Missing --offline HTML file: ' + htmlPath)
      return finishCase(this, startedAt, checks, evidence, errors)
    }

    const receiptPath = htmlPath + '.receipt.json'
    if (existsSync(receiptPath)) {
      const receipt = JSON.parse(await readFile(receiptPath, 'utf8'))
      evidence.receipt = {format: receipt.format, profile: receipt.profile, archiveSha256: receipt.archiveSha256}
      addCheck(checks, 'offline-receipt-format', receipt.format === 'msis3-offline-player-v1', evidence.receipt)
      addCheck(checks, 'offline-html-hash', receipt.html?.bytes === statSync(htmlPath).size &&
        receipt.html.sha256 === await hashFile(htmlPath))
    }

    let session: Awaited<ReturnType<typeof openPageSession>> | null = null
    try {
      session = await openPageSession(ctx, {
        url: pathToFileURL(htmlPath).href,
        allowedOrigin: null,
        offline: true,
        gl: ctx.options.gl,
        timeoutMs: ctx.options.timeoutMs,
      })
      evidence.player = await verifyNativePlayerPage(session.page, checks, ctx.options.timeoutMs, false)
      errors.push(...session.errors)
    } catch (error) {
      if (session) screenshot = await saveFailureShot(ctx, session.page, 'offline-html-smoke')
      errors.push('case failed: ' + shortError(error))
    } finally {
      await session?.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}

interface NpmPlayInfo {
  url: string
  artifact: string
  sha256: string
  archives: {id: string; path: string}[]
}

async function startNpmPlay(ctx: VerifyContext): Promise<{
  info: NpmPlayInfo
  httpChecks: {indexStatus: number; archivesStatus: number}
  close: () => Promise<void>
}> {
  const npmBin = process.platform === 'win32' ? 'npm.cmd' : 'npm'
  const playArgs = ['run', 'play', '--', '--port', '0', '--zone', ctx.options.zone]
  if (ctx.options.playArtifact) playArgs.push('--artifact', resolve(ctx.options.playArtifact))

  const readinessMs = Math.min(ctx.options.timeoutMs, 45_000)
  const deadline = Date.now() + readinessMs
  const nodeBinDir = dirname(process.execPath)
  const child: ChildProcess = spawn(npmBin, playArgs, {
    cwd: ctx.root,
    detached: process.platform !== 'win32',
    env: {...process.env, PATH: nodeBinDir + ':' + (process.env.PATH ?? '')},
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  const close = () => stopChildProcess(child, true)

  let stderr = ''
  let stdout = ''
  child.stderr?.on('data', chunk => { stderr += String(chunk) })

  try {
    const info = await new Promise<NpmPlayInfo>((resolveReady, rejectReady) => {
      let settled = false
      const done = (fn: () => void) => {
        if (settled) return
        settled = true
        clearTimeout(timer)
        child.stdout?.off('data', onStdout)
        child.off('exit', onExit)
        child.off('error', onError)
        fn()
      }
      const onStdout = (chunk: Buffer | string) => {
        stdout += String(chunk)
        for (const line of stdout.split('\n')) {
          const trimmed = line.trim()
          if (!trimmed.startsWith('{') || !trimmed.endsWith('}')) continue
          try {
            const parsed = JSON.parse(trimmed)
            if (typeof parsed.url === 'string' && parsed.url.startsWith('http://127.0.0.1:') && Array.isArray(parsed.archives)) {
              done(() => resolveReady(parsed as NpmPlayInfo))
              return
            }
          } catch {}
        }
      }
      const onExit = (code: number | null, signal: NodeJS.Signals | null) => {
        const why = code !== null ? String(code) : String(signal)
        done(() => rejectReady(new Error('npm run play exited early (' + why + '): ' + (stderr || stdout).trim().slice(0, 400))))
      }
      const onError = (error: Error) => {
        done(() => rejectReady(new Error('npm run play spawn error: ' + shortError(error))))
      }
      const timer = setTimeout(() => {
        done(() => rejectReady(
          new Error('npm run play readiness timed out after ' + readinessMs + ' ms: ' + (stderr || stdout).trim().slice(0, 400)),
        ))
      }, readinessMs)
      child.stdout?.on('data', onStdout)
      child.once('exit', onExit)
      child.once('error', onError)
    })

    const probeBudget = () => Math.min(10_000, deadline - Date.now())
    const indexRes = await httpProbe(info.url, 'GET', probeBudget())
    const archivesRes = await httpProbe(new URL('/archives.json', info.url).href, 'GET', probeBudget())
    const httpChecks = {indexStatus: indexRes.status, archivesStatus: archivesRes.status}
    if (httpChecks.indexStatus !== 200 || httpChecks.archivesStatus !== 200) {
      throw new Error('npm run play HTTP readiness probe failed: ' + JSON.stringify(httpChecks))
    }
    return {info, httpChecks, close}
  } catch (error) {
    await close()
    throw error
  }
}

export const npmPlaySmokeCase: CaseDefinition = {
  id: 'npm-play-smoke',
  group: 'smoke',
  summary: 'Launch npm run play -- --port 0 (with --zone and optional --play-artifact), load the served native player in Chromium, verify archive picker, window.sa3 instrumentation, Start, live ticks, and Stop.',
  requirements: {
    inputs: ['play'],
    optionalInputs: ['zone', 'play-artifact'],
    instrumentation: ['npm play JSON url stdout', 'window.sa3.ready', 'sa3.clock()', 'sa3.read()'],
    capabilities: ['chromium-webgl', 'loopback-http', 'npm-cli'],
  },
  limitations: [
    'Requires either a built archive pointer for --zone (default hydrocity) or an explicit --play-artifact PATH; covers server boot and native player smoke rather than full gameplay parity.',
  ],
  async run(ctx: VerifyContext) {
    const startedAt = Date.now()
    const checks: CheckRecord[] = []
    const errors: string[] = []
    const evidence: Record<string, unknown> = {
      zone: ctx.options.zone,
      playArtifact: ctx.options.playArtifact ? resolve(ctx.options.playArtifact) : null,
    }
    let screenshot: string | undefined
    let server: Awaited<ReturnType<typeof startNpmPlay>> | null = null
    let session: Awaited<ReturnType<typeof openPageSession>> | null = null

    try {
      server = await startNpmPlay(ctx)
      evidence.server = server.info
      evidence.httpChecks = server.httpChecks
      addCheck(
        checks,
        'npm-play-server-ready',
        server.info.archives.length > 0 && server.httpChecks.indexStatus === 200 && server.httpChecks.archivesStatus === 200,
        {server: server.info, httpChecks: server.httpChecks},
      )

      session = await openPageSession(ctx, {
        url: server.info.url,
        gl: ctx.options.gl,
        timeoutMs: ctx.options.timeoutMs,
      })
      evidence.player = await verifyNativePlayerPage(session.page, checks, ctx.options.timeoutMs, true)
      errors.push(...session.errors)
    } catch (error) {
      if (session) screenshot = await saveFailureShot(ctx, session.page, 'npm-play-smoke')
      errors.push((server ? 'case failed: ' : 'npm play failed to start: ') + shortError(error))
    } finally {
      await session?.close()
      await server?.close()
    }
    return finishCase(this, startedAt, checks, evidence, errors, screenshot)
  },
}
