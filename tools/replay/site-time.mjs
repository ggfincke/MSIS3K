// tools/replay/site-time.mjs
// time an archive's steps & frames on scratch.mit.edu's own player under an observe tape & save canvas frames at chosen ticks

import {launchBrowser} from '../verify/browser.ts'
import '../verify/entry.ts'
import {readFile, writeFile, mkdir} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {resolve, join, basename} from 'node:path'
import {root, toolkit, sha} from '../core/toolkit.mjs'
import {normalizeTimingTape} from '../core/archive-settings.mjs'

const require = createRequire(join(toolkit, 'package.json'))
const {chromium} = require('playwright')
const {build} = require('esbuild')

// --shift N drops the tape's first N ticks before the stage starts (tick t applies at run tick t - N), as observe's
// --shift; --window & --screenshot take tape ticks; --rename-map FILE reads a new-vocabulary tape on an older archive
// (tools/replay/tape.mjs archiveNames); w/o --out the output goes under the --zone's evidence folder
const args = {}
const allowed = new Set(['zone', 'artifact', 'tape', 'window', 'screenshot', 'out', 'project', 'shift', 'rename-map'])
const USAGE = 'Use --artifact ARCHIVE.sb3 --tape TAPE.json with --out DIR or --zone NAME, and optional --window FROM..TO, --screenshot TICK,TICK, --shift N, --project URL and --rename-map FILE pairs'
for (let i = 2; i < process.argv.length; i += 2) {
  const name = process.argv[i]?.slice(2), value = process.argv[i + 1]
  if (!process.argv[i]?.startsWith('--') || !allowed.has(name) || value === undefined || value.startsWith('--') || Object.hasOwn(args, name)) throw new Error(USAGE)
  args[name] = value
}
if (!args.artifact || !args.tape || !(args.out || args.zone)) throw new Error(USAGE)
// a public project whose page hosts the player; its project is replaced & nothing is saved
const project = args.project ?? 'https://scratch.mit.edu/projects/60917032/'
if (!/^https:\/\/scratch\.mit\.edu\/projects\/\d+\/?$/.test(project)) throw new Error('--project must be a scratch.mit.edu project page URL')
const rename = args['rename-map'] ? JSON.parse(await readFile(resolve(args['rename-map']), 'utf8')) : null
const tapePath = resolve(args.tape), tape = normalizeTimingTape(JSON.parse(await readFile(tapePath, 'utf8')), {rename})
const artifact = resolve(args.artifact), bytes = await readFile(artifact)
const shift = Number(args.shift ?? 0)
if (!Number.isInteger(shift) || shift < 0 || shift >= tape.ticks) throw new Error('--shift must be a non-negative integer below the tape\'s ' + tape.ticks + ' ticks')
const ticks = tape.ticks - shift, events = {}
for (const [tick, list] of Object.entries(tape.events)) (events[Math.max(1, tick - shift)] ??= []).push(...list)
let tickWindow = null
if (args.window) {
  const [from, to] = args.window.split('..').map(Number)
  if (!Number.isInteger(from) || !Number.isInteger(to) || from <= shift || to < from || to > tape.ticks) throw new Error('--window must be FROM..TO tape ticks inside ' + (shift + 1) + '..' + tape.ticks)
  tickWindow = {from, to}
}
const shotTicks = args.screenshot ? args.screenshot.split(',').map(Number) : []
if (shotTicks.some(tick => !Number.isInteger(tick) || tick <= shift || tick > tape.ticks)) throw new Error('--screenshot takes tape ticks inside ' + (shift + 1) + '..' + tape.ticks)
const out = resolve(args.out ?? join(root, 'zones', args.zone, 'evidence', 'site-time', basename(artifact, '.sb3') + '-' + basename(tapePath, '.json')))
// the page gets the harness's settings reader & event applier as one bundled function, sent as the timing function is,
// so no script tag or eval meets the page's content security policy
const harness = (await build({entryPoints: [join(root, 'tools/core/archive-settings.mjs')], bundle: true, write: false, format: 'iife', globalName: 'harness', platform: 'browser', target: 'es2022', logLevel: 'silent'})).outputFiles[0].text
const installHarness = new Function(harness + '\nwindow.sa3Harness = harness')
// one step in this many also waits on the gpu
const FINISH_EVERY = 30

// headed, w/ the background throttles off: a hidden or throttled page reports bogus step times
const channel = process.env.OBSERVE_BROWSER_CHANNEL ?? 'chrome'
const browser = await launchBrowser(chromium, {headless: false, channel, args: ['--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows', '--window-size=1100,800']})
try {
  const page = await browser.newPage({viewport: {width: 1060, height: 740}})
  await page.goto(project, {waitUntil: 'domcontentloaded'})
  await page.bringToFront()
  // the gui's vm hangs off a react component's props; wait until the page's own project has loaded, so it can't replace ours
  await page.waitForFunction(() => {
    for (const element of document.querySelectorAll('*')) {
      const key = Object.keys(element).find(name => name.startsWith('__reactInternalInstance') || name.startsWith('__reactFiber'))
      if (!key) continue
      let fiber = element[key], depth = 0
      while (fiber && depth < 60) {
        const props = fiber.memoizedProps
        if (props?.vm?.runtime) { window.__siteVm = props.vm; return props.vm.runtime.targets.length >= 1 }
        fiber = fiber.return; depth++
      }
    }
    return false
  }, null, {timeout: 60000})
  await page.evaluate(installHarness)
  const result = await page.evaluate(async ({base64, ticks, events, shotTicks, shift, finishEvery}) => {
    const vm = window.__siteVm, runtime = vm.runtime, {archiveSettings, applyEvent} = window.sa3Harness
    vm.stopAll()
    await vm.loadProject(Uint8Array.from(atob(base64), c => c.charCodeAt(0)).buffer)
    if (!runtime._steppingInterval) vm.start()
    const stage = runtime.getTargetForStage()
    const {framerate} = archiveSettings(stage)
    if (framerate !== 30 && framerate !== 60) throw new Error('site-time needs a 30 or 60 fps archive; a display-rate archive ticks off its own timer')
    // the site steps 30 times a second whatever the archive asks; a step runs the archive's ticks per frame
    const ticksPerStep = 60 / framerate, steps = Math.ceil(ticks / ticksPerStep)
    const mode = Object.values(stage.variables).find(variable => variable.name === 'mode' && variable.type === '')
    let hidden = document.visibilityState !== 'visible'
    document.addEventListener('visibilitychange', () => { if (document.visibilityState !== 'visible') hidden = true })
    const times = [], modes = [], finished = [], frames = [], shots = {}, renderer = runtime.renderer, canvas = renderer.canvas ?? renderer.gl.canvas
    const runStep = runtime._step.bind(runtime)
    let index = 0, failure = null, finish, running = true
    const done = new Promise(resolve => { finish = resolve })
    // tick t's events apply before step ceil(t / ticksPerStep), as count-blocks steps a tape
    // the wrapper times the step alone (the vm's pass & the renderer's draw submission); the canvas is read right after its draw
    // * webgl queues the draw to the gpu, so every finishEvery-th step also waits on gl.finish() and its synced time is a frame sample
    runtime._step = () => {
      if (index >= steps) return
      try {
        index++
        for (let tick = (index - 1) * ticksPerStep + 1; tick <= Math.min(index * ticksPerStep, ticks); tick++) for (const event of events[tick] ?? []) applyEvent(vm, stage, event)
        const started = performance.now()
        runStep()
        times.push(performance.now() - started)
        if (index % finishEvery === 0) { renderer.gl.finish(); finished.push({step: index, ms: performance.now() - started}) }
        modes.push(String(mode?.value))
        for (const tick of shotTicks) if (Math.ceil((tick - shift) / ticksPerStep) === index) shots[tick] = canvas.toDataURL('image/png')
      } catch (error) { failure = String(error?.stack ?? error); index = steps }
      if (index >= steps) { running = false; finish() }
    }
    // the page's frames: each animation frame's timestamp & the steps run by then, so an interval lands in the step it ends after
    const frame = at => { frames.push({at, step: index}); if (running) requestAnimationFrame(frame) }
    requestAnimationFrame(frame)
    vm.greenFlag()
    await done
    runtime._step = runStep
    vm.stopAll()
    if (failure) throw new Error(failure)
    const intervals = frames.slice(1).map((entry, i) => ({step: entry.step, ms: entry.at - frames[i].at}))
    const final = Object.fromEntries(['mode', 's3k_act', 'player_x', 'player_y', 'deaths', 'stage_ticks'].map(name => [name, Object.values(stage.variables).find(variable => variable.name === name && variable.type === '')?.value ?? null]))
    return {ticksPerStep, times, modes, finished, intervals, shots, final, hidden, visibility: document.visibilityState, devicePixelRatio, canvas: {width: canvas.width, height: canvas.height}, userAgent: navigator.userAgent}
  }, {base64: bytes.toString('base64'), ticks, events, shotTicks, shift, finishEvery: FINISH_EVERY})

  const round = value => Math.round(value * 100) / 100
  const stats = (values, count = 'steps') => {
    if (!values.length) return {[count]: 0}
    const sorted = values.slice().sort((a, b) => a - b), at = p => round(sorted[Math.floor(p * (sorted.length - 1))])
    return {[count]: sorted.length, mean: round(values.reduce((a, b) => a + b, 0) / values.length), p50: at(0.5), p95: at(0.95), max: at(1)}
  }
  // frame ms: the rAF-to-rAF intervals, which stretch when the gpu holds the page back, and the gl.finish()-synced steps
  const frameMs = (intervals, finished) => ({interval: stats(intervals.map(entry => entry.ms), 'frames'), finished: {every: FINISH_EVERY, ...stats(finished.map(entry => entry.ms), 'samples')}})
  const byMode = {}
  result.times.forEach((ms, i) => (byMode[result.modes[i]] ??= []).push(ms))
  const perStep = result.ticksPerStep
  // a window keeps the steps whose run ticks overlap FROM..TO less the shift; step i (from 1) runs ticks (i - 1) * perStep + 1 onward
  const inWindow = step => tickWindow && step * perStep >= tickWindow.from - shift && (step - 1) * perStep + 1 <= tickWindow.to - shift
  const windowed = tickWindow && result.times.filter((_, i) => inWindow(i + 1))
  await mkdir(out, {recursive: true})
  const screenshots = {}
  for (const [tick, url] of Object.entries(result.shots)) {
    const path = join(out, 'tick-' + tick + '.png')
    await writeFile(path, Buffer.from(url.slice(url.indexOf(',') + 1), 'base64'))
    screenshots[tick] = path
  }
  const summary = {
    artifact, sha256: sha(bytes), tape: tapePath, ticks: tape.ticks, ...shift && {shift}, project, browser: {channel, userAgent: result.userAgent, devicePixelRatio: result.devicePixelRatio, canvas: result.canvas},
    // a page that was ever hidden gives bogus timings
    visibility: {hiddenDuringRun: result.hidden, atEnd: result.visibility},
    ticksPerStep: perStep,
    stepMs: stats(result.times),
    frameMs: frameMs(result.intervals, result.finished),
    byMode: Object.fromEntries(Object.entries(byMode).map(([name, values]) => [name, stats(values)])),
    ...tickWindow && {window: {...tickWindow, stepMs: stats(windowed), frameMs: frameMs(result.intervals.filter(entry => inWindow(entry.step)), result.finished.filter(entry => inWindow(entry.step)))}},
    final: result.final, screenshots,
  }
  await writeFile(join(out, 'summary.json'), JSON.stringify({...summary, stepTimes: result.times.map(round), stepModes: result.modes, frameIntervals: result.intervals.map(entry => [entry.step, round(entry.ms)])}) + '\n')
  console.log(JSON.stringify(summary, null, 2))
} finally {
  await browser.close()
}
