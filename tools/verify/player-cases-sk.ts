// tools/verify/player-cases-sk.ts
// exercise the lock-on routes through the player and keep seeded diagnostics separate

import {spawnSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {readFile} from 'node:fs/promises'
import {join} from 'node:path'
import {pathToFileURL} from 'node:url'
import {mapForStage, stages, zones} from '../../web/maps.ts'
import {zones as labels} from '../../web/settings.ts'
import {toolkit} from '../core/toolkit-root.mjs'
import {allActsRestartCase} from './player-cases-acts.ts'
import {loadRetry} from './player-cases-sk-art.ts'
import {encodeZoneCode, enterCodeDigits, readCodeEntry, waitCodeScreen} from './player-cases-flow.ts'
import {
  addCheck, clickMenuItem, finishCase, MARKS, openPageSession, openPauseMenu, quitPlayToTitle,
  readState, requireInstrumentation, saveFailureShot, shortError, startActFromTitle, startFaultProxy,
  verifyBaseInstrumentation, waitMark, waitPlay, waitTicksAdvance, waitTitle,
  type CaseDefinition, type CheckRecord, type PageSession, type VerifyContext,
} from './player-runtime.ts'

const hill = stages.find(stage => stage.id === 'mushroom-hill')!
const lockOn = stages.filter(stage => stage.zone >= hill.zone)
const selectable = lockOn.filter(stage => stage.selectable)
const chase = lockOn.find(stage => stage.id === 'doomsday')!
const sky = selectable.find(stage => stage.id === 'sky-sanctuary')!
const egg = selectable.find(stage => stage.id === 'death-egg')!
const launch = stages.find(stage => stage.id === 'launch-base' && stage.shown === 2)!

export interface Probe {
  ctx: VerifyContext
  session: PageSession
  page: any
  checks: CheckRecord[]
  timeoutMs: number
}

function scenario(id: string, group: CaseDefinition['group'], summary: string, probe: (run: Probe) => Promise<void>,
  limitations: string[] = []): CaseDefinition {
  const offline = id === 'sk-offline-retry'
  return {
    id, group, summary, limitations,
    requirements: {
      inputs: [offline ? 'offline' : 'export'],
      instrumentation: offline ? ['window.sa3.read', 'sa3.clock'] : ['Scratch.vm', 'renderer.draw', 'AudioBufferSourceNode.start',
        ...(id === 'sk-audio' ? ['AudioBufferSourceNode.stop', 'AudioContext.decodeAudioData', 'S3K Music soundPlayers'] : [])],
      capabilities: ['chromium-webgl', offline ? 'file-url-offline-context' : 'loopback-http'],
    },
    async run(ctx) {
      const started = Date.now()
      const {timeoutMs, gl} = ctx.options
      const checks: CheckRecord[] = [], errors: string[] = []
      let session: PageSession | undefined, screenshot: string | undefined
      const proxy = id === 'sk-load-retry'
        ? await startFaultProxy(ctx.exportServer!.port, ctx.exportTarget!.archiveRoute, ['cut']) : undefined
      try {
        session = await openPageSession(ctx, {
          url: offline ? pathToFileURL(ctx.options.offlineHtml!).href : proxy?.url ?? ctx.exportServer!.url,
          timeoutMs, gl, offline, expectedRequestFailures: !!proxy, emulateGamepad: id === 'sk-controls',
          extraInit: id === 'sk-audio' ? observeRecordings : undefined,
          expectedConsolePatterns: proxy ? [/ERR_CONTENT_LENGTH_MISMATCH/, /campaign download was interrupted/i, /Test art fault/] : [],
          localStorage: {autoPause: false, character: id === 'sk-selection' ? 3 : 0, ...(id === 'sk-controls' ?
            {keyJump: 'KeyA', keyBoost: 'KeyS', padJump: 4, padBoost: 5, reduced: true, trails: false, shake: false, flash: true} : {})},
        })
        const {page} = session
        if (!offline) await waitTitle(page, timeoutMs)
        await probe({ctx, session, page, checks, timeoutMs})
        if (proxy) {
          const failures = session.expectedErrors.filter(error => error.startsWith('requestfailed:'))
          requireInstrumentation(checks, 'cut-archive', proxy.servedFaults.join() === 'cut' &&
            failures.length === 1 && failures[0].includes(ctx.exportTarget!.archiveRoute), session.expectedErrors)
        }
        if (!offline) {
          await verifyBaseInstrumentation(page, checks)
          const violations = await page.evaluate(() => (window as any).__msis3Verify.placeholderViolations)
          addCheck(checks, 'no-placeholder-draws', violations.length === 0, violations)
        }
      } catch (error) {
        errors.push(shortError(error))
        if (session) screenshot = await saveFailureShot(ctx, session.page, id)
      } finally {
        await session?.close()
        errors.push(...(session?.errors ?? []))
        await proxy?.close()
      }
      return finishCase(this, started, checks, {
        campaign: 'sk', source: offline ? 'offline' : 'export', seeded: id === 'sk-handoff',
      }, errors, screenshot)
    },
  }
}

async function selection({page, checks, timeoutMs}: Probe) {
  await clickMenuItem(page, 'title', 1)
  const nav = page.getByRole('navigation', {name: 'Act Select'})
  await nav.waitFor()
  addCheck(checks, 'chase-hidden', await nav.locator('[data-index="' + (chase.stage - 1) + '"]').count() === 0 &&
    await nav.getByRole('button', {name: /Doomsday/i}).count() === 0)
  // a stale menu event must not reintroduce a locked stage after the picker was rebuilt
  const stale = await nav.evaluate((node: HTMLElement, index: number) => {
    const button = document.createElement('button')
    button.dataset.index = String(index)
    node.append(button)
    try { button.click() } finally { button.remove() }
    return node.isConnected && !document.querySelector('.mm-page-characters, .mm-page-loading')
  }, chase.stage - 1)
  addCheck(checks, 'reject-stale-doomsday-selection', stale)
  for (const stage of selectable) {
    const name = labels[stage.zone - 1] + (stage.singleton ? '' : ' Act ' + stage.shown)
    await nav.getByRole('button', {name, exact: true}).click()
    await page.waitForSelector('.mm-page-characters')
    const choices = await page.locator('.mm-character').evaluateAll((nodes: HTMLButtonElement[]) =>
      nodes.map(node => ({index: Number(node.dataset.index), text: node.innerText.trim(), enabled: !node.disabled})))
    addCheck(checks, name, choices.length === stage.modes.length && stage.modes.every((mode, i) =>
      choices[i]?.index === mode && choices[i].enabled && choices[i].text.length > 0), choices)
    if (stage.id === 'death-egg') {
      const cursor = await page.locator('.mm-character[aria-current=true]').getAttribute('data-index')
      addCheck(checks, 'reject-stale-knuckles-' + stage.stage, stage.modes.includes(Number(cursor)) && cursor !== '3', cursor)
    }
    await page.keyboard.press('Escape')
    const active = await nav.locator('[aria-current=true]').evaluate((node: HTMLElement) =>
      ({stage: Number(node.dataset.index) + 1, focused: node === document.activeElement, tab: node.tabIndex}))
    addCheck(checks, 'return-focus-' + stage.stage, active.stage === stage.stage && active.focused && active.tab === 0, active)
  }
  await page.keyboard.press('ArrowLeft')
  await page.waitForSelector('.mm-act[data-index="' + (egg.stage - 1) + '"][aria-current=true]')
  await page.keyboard.press('Escape')
  for (const mode of sky.modes) {
    const live = await startActFromTitle(page, sky.stage, mode, timeoutMs)
    addCheck(checks, 'sky-route-' + mode, live.map === (mode === 3 ? 2 : 1) &&
      live.campaignAct === sky.stage && live.character === mode, live)
    await quitPlayToTitle(page)
  }
}

async function progress(page: any) {
  return page.evaluate(() => {
    const v = (window as any).__msis3Verify
    const names = ['s3k_character', 's3k_zone_index', 's3k_zone_pick', 's3k_zone_act', 's3k_zone_carry',
      's3k_act', 's3k_act_request', 'score', 'lives', 'rings', 's3k_emeralds', 's3k_emerald_count',
      's3k_next_life', 's3k_ddz_entry', 's3k_ddz_active', 'checkpoint_x', 'checkpoint_y', 'obj_checkpoint_number']
    return Object.fromEntries(names.map(name => [name, v.readVar(name)]))
  })
}

async function codes({page, checks, timeoutMs}: Probe) {
  // opening code on a running session keeps its title in the lock-on maps
  await startActFromTitle(page, hill.stage, 1, timeoutMs)
  await quitPlayToTitle(page)
  const trials = [
    {issuer: launch, mode: 1, mask: 5, destination: null, corrupt: true},
    ...hill.modes.map(mode => ({issuer: launch, mode, mask: 5, destination: hill})),
    {issuer: hill, mode: 2, mask: 21, destination: selectable.find(stage => stage.id === 'flying-battery')},
    {issuer: sky, mode: 3, mask: 127, destination: null},
    {issuer: egg, mode: 1, mask: 63, destination: null},
    {issuer: egg, mode: 2, mask: 127, destination: null},
    {issuer: egg, mode: 3, mask: 127, destination: null},
    {issuer: chase, mode: 1, mask: 127, destination: null},
    {issuer: sky, mode: 2, mask: 5, destination: egg},
    {issuer: egg, mode: 0, mask: 127, destination: chase},
    {issuer: egg, mode: 1, mask: 127, destination: chase},
  ]
  for (const trial of trials) {
    const {issuer, mode, mask, destination} = trial
    await clickMenuItem(page, 'title', 2)
    await page.waitForSelector('.mm-page-characters')
    await clickMenuItem(page, 'characters', mode)
    await waitCodeScreen(page, timeoutMs)
    const before = await progress(page)
    if (Object.values(before).some(value => value === undefined)) throw Error('Incomplete code-entry instrumentation')
    const code = encodeZoneCode(zones[issuer.zone - 1].issuer, 4, mask, 70_000)
    const corrupt = 'corrupt' in trial && trial.corrupt
    if (corrupt) code.digits[7] = code.digits[7] % 32 + 1
    const tag = code.text + '-' + mode + (corrupt ? '-bad-checksum' : '')
    await enterCodeDigits(page, code.digits)
    const typed = await readCodeEntry(page)
    addCheck(checks, 'character-before-code-' + tag, Number(before.s3k_character) === mode &&
      typed?.join() === code.digits.join() && (issuer !== launch || code.text === 'JWEBJB6V'), {before, typed})
    await page.keyboard.press('z', {delay: 70})
    if (!destination) {
      await page.waitForFunction(() => (window as any).__msis3Verify.read().codeShake > 0)
      const state = await readState(page), after = await progress(page)
      addCheck(checks, 'reject-unchanged-' + tag, state.mode === 'code' && state.codeOk <= 0 &&
        JSON.stringify(before) === JSON.stringify(after), {state, after})
      await page.keyboard.down('Escape')
      try {
        await waitTitle(page, timeoutMs)
      } finally {
        await page.keyboard.up('Escape')
      }
      continue
    }
    const act = destination === chase ? 1 : mapForStage(destination.stage, mode)
    const state = await waitPlay(page, {zone: destination.zone, act, timeoutMs})
    const after = await progress(page)
    addCheck(checks, 'accepted-' + tag, state.character === mode && state.lives === 4 &&
      state.score === 70_000 && state.nextLife === 100_000 && state.emeralds === mask &&
      state.emeraldCount === mask.toString(2).replaceAll('0', '').length &&
      (destination !== chase || Number(after.s3k_ddz_active) === 1 && Number(after.s3k_ddz_entry) === 0), {state, after})
    await quitPlayToTitle(page)
  }
}

async function controls({page, checks, timeoutMs}: Probe) {
  await startActFromTitle(page, hill.stage + 1, 1, timeoutMs)
  const sample = () => page.evaluate(() => {
    const v = (window as any).__msis3Verify
    const read = (name: string) => Number(v.readVar(name))
    return {reduced: document.querySelector('#player')!.classList.contains('reduced'),
      flash: read('opt_flash'), shake: read('opt_shake'), trails: read('hfr_boost_trails'),
      jump: read('s3k_sample_jump'), special: read('s3k_sample_boost'), chord: read('s3k_pair_queued'),
      queued: read('s3k_jump_queued') + read('s3k_boost_queued')}
  })
  await waitTicksAdvance(page, 30)
  const settings = await sample()
  addCheck(checks, 'reduced-effects', settings.reduced && settings.flash === 1 &&
    settings.shake === 0 && settings.trails === 0, settings)
  await page.keyboard.down('a')
  await page.keyboard.down('s')
  await waitTicksAdvance(page, 3)
  const held = await sample()
  await openPauseMenu(page)
  await clickMenuItem(page, 'pause', 0)
  await waitPlay(page, {zone: hill.zone, act: 2})
  await waitTicksAdvance(page, 3)
  const resumed = await sample()
  addCheck(checks, 'suppress-held-on-resume', held.jump === 1 && held.special === 1 &&
    resumed.jump === 0 && resumed.special === 0 && resumed.chord === 0 && resumed.queued === 0, {held, resumed})
  await page.keyboard.up('s')
  await page.keyboard.up('a')
  await page.keyboard.down('s')
  await waitTicksAdvance(page, 3)
  const fresh = await sample()
  addCheck(checks, 'remapped-special-rearmed', fresh.special === 1 && fresh.jump === 0, fresh)
  await page.keyboard.up('s')
  await waitTicksAdvance(page, 3)
  const pad = async (down: boolean) => page.evaluate((down: boolean) => {
    const v = (window as any).__msis3Verify
    for (const index of [4, 5]) v.pad.buttons[index] = {pressed: down, value: Number(down)}
  }, down)
  await pad(true)
  await waitTicksAdvance(page, 4)
  const pressed = await sample()
  await page.evaluate(() => (window as any).__msis3Verify.pressPad(9, 120))
  await page.waitForSelector('.mm-page-pause')
  await clickMenuItem(page, 'pause', 0)
  await waitPlay(page, {zone: hill.zone, act: 2})
  await waitTicksAdvance(page, 4)
  const released = await sample()
  await pad(false)
  addCheck(checks, 'remapped-gamepad-suppression', pressed.jump === 1 && pressed.special === 1 &&
    released.jump === 0 && released.special === 0 && released.queued === 0 && released.chord === 0, {pressed, released})
}

async function handoff({ctx, page, checks, timeoutMs}: Probe) {
  const tape = JSON.parse(await readFile(join(ctx.root, 'zones/multi/tapes/lbz2-ending-into-mhz1.json'), 'utf8'))
  const exit = tape.inputs.find((input: any) => input.set?.lbz_final_phase === 7)?.set
  if (!exit || 's3k_zone_index' in exit) throw Error('Missing direct Launch Base exit seed')
  await startActFromTitle(page, launch.stage, 1, timeoutMs)
  await waitTicksAdvance(page, 40)
  await page.evaluate((seed: Record<string, number>) => {
    const v = (window as any).__msis3Verify
    for (const [name, value] of Object.entries(seed)) v.setStageVar(name, value)
    v.audioStarts.length = 0
  }, exit)
  const state = await waitPlay(page, {zone: hill.zone, act: 1, timeoutMs})
  const entered = await waitTicksAdvance(page, 20)
  addCheck(checks, 'direct-exit-carry', state.character === 1 && state.lives === exit.lives &&
    state.score === exit.score + 100 && state.emeralds === exit.s3k_emeralds && state.emeraldCount === 2 &&
    state.nextLife === exit.s3k_next_life && state.zoneEmerald === 0 && state.rings === 0 &&
    entered.zone === hill.zone && entered.stageTicks > state.stageTicks, {state, entered})
}

async function nativeRetry({page, checks}: Probe) {
  await page.waitForFunction(() => (window as any).sa3?.ready && !document.querySelector<HTMLButtonElement>('#start')?.disabled)
  await page.click('#start')
  const waitField = async (name: string, value: number | string) => page.waitForFunction(
    ([field, expected]: [string, number | string]) => String((window as any).sa3.read()[field]) === String(expected),
    [name, value])
  const press = async (key: string) => {
    await page.keyboard.press(key, {delay: 85})
    if (key.startsWith('Arrow')) {
      await page.waitForFunction((latch: string) => Number((window as any).sa3.read()[latch]) === 0,
        'menu_' + key.slice(5).toLowerCase() + '_prev')
    }
  }
  await waitField('mode', 'title')
  await page.waitForFunction(() => Number((window as any).sa3.read().title_ticks) > 5)
  const initial = await page.evaluate(() => {
    const player = (window as any).sa3
    return {zone: Number(player.read().s3k_zone_index), frames: player.clock().frames, offline: !navigator.onLine}
  })
  requireInstrumentation(checks, 'offline-native-archive', initial.offline && initial.frames > 0 && initial.zone === 1, initial)
  if (initial.zone !== 1) throw Error('Expected the full native campaign HTML')
  await press('ArrowDown')
  await waitField('title_row', 2)
  await press('ArrowDown')
  await waitField('title_row', 3)
  await press('z')
  await waitField('mode', 'acts')
  // wrap backwards through the lock-on choices. never confirm a different zone
  const rows = [...new Set(selectable.map(stage => stage.zone))].reverse()
  for (const zone of rows) {
    await press('ArrowUp')
    await waitField('s3k_zone_pick', zone)
  }
  await press('ArrowRight')
  await waitField('act_row', 2)
  await waitField('s3k_zone_pick', hill.zone)
  await press('z')
  await waitField('s3k_zone_index', hill.zone)
  await waitField('mode', 'play')
  await waitField('s3k_act', 2)
  await press('Enter')
  await waitField('mode', 'pause')
  await press('r')
  await waitField('mode', 'play')
  await waitField('lives', 2)
  await page.waitForFunction(() => Number((window as any).sa3.read().stage_ticks) > 10)
  const result = await page.evaluate(() => {
    const {s3k_zone_index, s3k_act, lives, mode, stage_ticks} = (window as any).sa3.read()
    return {zone: Number(s3k_zone_index), map: Number(s3k_act), lives: Number(lives), mode, stage_ticks}
  })
  addCheck(checks, 'native-retry', result.zone === hill.zone && result.map === 2 &&
    result.mode === 'play' && result.lives === 2, result)
  await page.click('#stop')
}

interface Recording {
  name: string
  path: string
  sha256: string
  sampleCount: number
  sampleRate: number
  part: 'intro' | 'once' | 'loop'
}

interface Piece {
  name: string
  digest: string
  samples: number
  rate: number
  channels: number
  part: Recording['part']
}

// use the composer's cut, song id and intro checks even for the cues shared across zones.
// an incomplete development intake can never supply expectations for acceptance.
const recordingInventory = `
import gzip, json, re
from pathlib import Path
from engine.presentation import audio
from tools.assets import catalog

root = Path.cwd()
engine = catalog.read(root / 'assets/engine-catalog.json')['sounds']
pieces = {}
for zone in catalog.ZONES_SK:
    folder = root / 'zones' / zone
    paths = [folder / ('media-catalog.json' + suffix) for suffix in ('', '.gz')]
    if sum(path.is_file() for path in paths) != 1:
        raise ValueError('Missing or ambiguous music catalog for ' + zone)
    data = catalog.read(paths[0]) if paths[0].is_file() else json.loads(
        gzip.decompress(paths[1].read_bytes()), object_pairs_hook=catalog.unique)
    groups = [data, *(value for key, value in data.items() if re.fullmatch(r'act[0-9]+', key))]
    sounds = [sound for group in groups for sound in group.get('sounds', [])]
    index = audio.sk_sound_index([*sounds, *engine], catalog=data)
    if audio._sk_missing_music(zone, index, ()):
        raise ValueError('Incomplete recording intake for ' + zone)
    for name, row in index.items():
        if name.removesuffix('-intro') not in audio.SK_MUSIC_IDS:
            continue
        if catalog.safe(root, row['path']).parent not in (folder / 'assets/sounds', root / 'assets/engine/sounds'):
            raise ValueError('Unexpected recording path for ' + name)
        if pieces.setdefault(name, row)['sha256'] != row['sha256']:
            raise ValueError('Conflicting recording for ' + name)
names, _ = audio._sk_tracks(audio.SK_MUSIC_IDS, pieces)
pins = catalog.read(root / 'assets/flac-pins.json')['pins']
print(json.dumps(dict(records=[pieces[name] for name in names], pins=pins)))
`

const sha256 = (bytes: Uint8Array) => createHash('sha256').update(bytes).digest('hex')

async function measuredTracks(root: string) {
  const result = spawnSync('uv', ['run', '--no-project', '--offline', '--no-cache', '--python', '3.14', 'python', '-B', '-'], {
    cwd: root, input: recordingInventory, encoding: 'utf8',
    env: {...process.env, PYTHONPATH: join(toolkit, 'python'), PYTHONNOUSERSITE: '1', MSIS3_SK_INCOMPLETE_AUDIO: '0'},
  })
  if (result.error) throw result.error
  if (result.status !== 0) throw Error('Recording intake failed. ' + result.stderr.trim().split('\n').at(-1))
  const {records, pins}: {records: Recording[], pins: Record<string, {flac: string}>} = JSON.parse(result.stdout)
  const {stereoPcm, dualMono, monoWav} = await import('../build/sound-encode.mjs')
  const pieces = new Map<string, Piece>()
  for (const {name, path, sha256: expected, sampleCount, sampleRate, part} of records) {
    const wav = await readFile(join(root, path))
    const pcm = stereoPcm(wav)
    if (sha256(wav) !== expected || !pcm || pcm.rate !== sampleRate || sampleCount <= 1 ||
        pcm.data.byteLength !== sampleCount * 4) throw Error('Changed or invalid recording for ' + name)
    // the build folds identical channels before looking up the encoded bytes by wav digest
    const mono = dualMono(pcm)
    const digest = pins[mono ? sha256(monoWav(pcm, false)) : expected]?.flac
    if (typeof digest !== 'string' || !/^[a-f0-9]{64}$/.test(digest)) throw Error('Missing FLAC pin for ' + name)
    pieces.set(name, {name, digest, samples: sampleCount, rate: sampleRate, channels: mono ? 1 : 2, part})
  }
  return pieces
}

// the packaged vm discards the asset and rewrites sampleCount. hash every byte before decode detaches it.
// extend the runtime's own start entries right after installVerifyRuntime so node, speed and stop state stay bound.
function observeRecordings() {
  const digests = new WeakMap<AudioBuffer, Promise<string | undefined>>()
  const sources = new WeakMap<AudioBufferSourceNode, Start>()
  const params = new WeakMap<AudioParam, {entry: Start, normal: number}>()
  // remember a constant initialization, or null if any automation could change the speed
  const scheduled = new WeakMap<AudioParam, number | null>()
  const constant = (param: AudioParam, normal: number) =>
    param.value === normal && (!scheduled.has(param) || scheduled.get(param) === normal)
  const nodeIds = new WeakMap<AudioBufferSourceNode, number>()
  let nextNodeId = 0, seq = 0
  const idOfNode = (node: AudioBufferSourceNode | null | undefined) => {
    if (!node) return null
    let id = nodeIds.get(node)
    if (!id) nodeIds.set(node, id = ++nextNodeId)
    return id
  }
  const decode = AudioContext.prototype.decodeAudioData
  AudioContext.prototype.decodeAudioData = async function (bytes: ArrayBuffer, ...args) {
    const digest = crypto.subtle.digest('SHA-256', bytes).then(
      hash => Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join(''),
      () => undefined,
    )
    const buffer = await decode.call(this, bytes, ...args)
    digests.set(buffer, digest)
    return buffer
  }
  if (typeof AudioParam === 'function') {
    const desc = Object.getOwnPropertyDescriptor(AudioParam.prototype, 'value')
    if (desc?.configurable && desc.set && desc.get) {
      Object.defineProperty(AudioParam.prototype, 'value', {
        configurable: true, enumerable: desc.enumerable, get: desc.get,
        set(value: number) {
          const watched = params.get(this)
          if (watched && value !== watched.normal) watched.entry.fullSpeed = false
          desc.set!.call(this, value)
        },
      })
    }
    for (const method of ['setValueAtTime', 'linearRampToValueAtTime', 'exponentialRampToValueAtTime',
      'setTargetAtTime', 'setValueCurveAtTime'] as const) {
      const raw = (AudioParam.prototype as any)[method]
      if (typeof raw !== 'function') continue
      ;(AudioParam.prototype as any)[method] = function (...args: any[]) {
        const prior = scheduled.get(this)
        scheduled.set(this, method === 'setValueAtTime' && (prior === undefined || prior === args[0]) ? args[0] : null)
        const watched = params.get(this)
        if (watched && (method !== 'setValueAtTime' || args[0] !== watched.normal)) watched.entry.fullSpeed = false
        return raw.apply(this, args)
      }
    }
  }
  const w = window as any
  const {start, stop} = AudioBufferSourceNode.prototype
  AudioBufferSourceNode.prototype.start = function (...args) {
    const v = w.__msis3Verify, index = v?.audioStarts.length ?? 0, time = this.context.currentTime
    const result = start.apply(this, args)
    const entry = v?.audioStarts[index]
    if (entry?.sprite !== 'S3K Music') return result
    const [when = 0, offset = 0, duration] = args
    entry.nodeId = idOfNode(this)
    entry.seq = ++seq
    entry.clockAt = time * 1000
    entry.interrupted = this.context.state !== 'running'
    const onState = () => {
      if (this.context.state !== 'running') entry.interrupted = true
    }
    this.context.addEventListener('statechange', onState)
    entry.fullSpeed = Number.isFinite(when) && when >= 0 && when <= time && offset === 0 &&
      duration === undefined && constant(this.playbackRate, 1) && constant(this.detune, 0)
    entry.stopped = false
    sources.set(this, entry)
    params.set(this.playbackRate, {entry, normal: 1})
    params.set(this.detune, {entry, normal: 0})
    this.addEventListener('ended', () => {
      onState()
      this.context.removeEventListener('statechange', onState)
      if (this.playbackRate.value !== 1 || this.detune.value !== 0) entry.fullSpeed = false
      entry.endedSeq = ++seq
      entry.endedAt = Math.round(performance.now())
      entry.elapsedMs = (this.context.currentTime - time) * 1000
    }, {once: true})
    return result
  }
  AudioBufferSourceNode.prototype.stop = function (...args) {
    const entry = sources.get(this)
    if (entry && entry.endedAt === undefined) entry.stopped = true
    return stop.apply(this, args)
  }
  w.__skAudio = async (name: string) => {
    const v = w.__msis3Verify, runtime = v.vm.runtime
    const targets = runtime.targets.filter((target: any) => target.isOriginal && target.sprite?.name === 'S3K Music')
    if (targets.length !== 1) throw Error('Expected one music sprite')
    const {sounds, soundBank} = targets[0].sprite
    const matches = sounds.filter((sound: any) => sound.name === name)
    if (!matches.length) return null
    const [sound] = matches
    const player = soundBank.soundPlayers[sound.soundId]
    if (matches.length !== 1 || sound.broken || !sound.assetId || !sound.soundId || !player?.buffer) {
      throw Error('Missing, broken or duplicate music player for ' + name)
    }
    const buffer: AudioBuffer = player.buffer
    const node: AudioBufferSourceNode | null = player.outputNode
    const {bufferId, outputBufferId} = v.actLoopStates([name])[name]
    let audible = false
    for (let channel = 0; channel < buffer.numberOfChannels && !audible; channel++) {
      audible = buffer.getChannelData(channel).some(sample => Number.isFinite(sample) && sample !== 0)
    }
    const digest = await digests.get(buffer)
    return {id: sound.soundId, nodeId: idOfNode(node), bufferId, outputBufferId, audible, digest,
      length: buffer.length, rate: buffer.sampleRate, channels: buffer.numberOfChannels,
      observedAt: performance.now(), clockNow: node && node.context.currentTime * 1000,
      running: node?.context.state === 'running',
      contextRate: runtime.audioEngine.audioContext.sampleRate, playing: player.isPlaying,
      loop: node?.loop, start: node?.loopStart, end: node?.loopEnd, speed: node?.playbackRate.value,
      detune: node?.detune.value}
  }
}

interface Decoded {
  id: string
  nodeId: number | null
  bufferId: number | null
  outputBufferId: number | null
  audible: boolean
  digest?: string
  length: number
  rate: number
  channels: number
  contextRate: number
  observedAt: number
  clockNow: number | null
  running: boolean
  playing: boolean
  loop?: boolean
  start?: number
  end?: number
  speed?: number
  detune?: number
}

function matchesRecording(piece: Piece, buffer: Decoded) {
  const frames = piece.samples * buffer.contextRate / piece.rate
  return buffer.digest === piece.digest && buffer.audible && buffer.length > 1 &&
    buffer.channels === piece.channels && buffer.rate === buffer.contextRate && buffer.rate > 0 &&
    (buffer.length === Math.floor(frames) || buffer.length === Math.ceil(frames))
}

async function checkPlayers({page, checks}: Probe, pieces: Map<string, Piece>) {
  const names = [...pieces.values()].filter(piece => piece.part !== 'intro').map(piece => piece.name)
  const records = await page.evaluate(async (names: string[]) => {
    const inspect = (window as any).__skAudio
    return Promise.all(names.map(async name => ({name, main: await inspect(name), intro: await inspect(name + '-intro')})))
  }, names)
  // separate sound players may legally share a packed asset. only act loops start with a silent sample.
  const players = new Set<string>()
  for (const {name, main, intro} of records) {
    const piece = pieces.get(name)!, opening = pieces.get(name + '-intro')
    for (const player of [main, intro]) {
      if (!player) continue
      if (players.has(player.id)) throw Error('Reused music player for ' + name)
      players.add(player.id)
    }
    const lazy = lockOn.some(stage => stage.audio === name)
    const valid = !!main && !main.playing && (lazy ? main.length === 1 : matchesRecording(piece, main)) &&
      (opening ? !!intro && !intro.playing && matchesRecording(opening, intro) : !intro)
    if (!addCheck(checks, 'loaded-' + name, valid, {piece, opening, main, intro})) {
      throw Error('Unexpected music player for ' + name)
    }
  }
}

interface Start {
  name: string
  at: number
  clockAt: number
  interrupted: boolean
  nodeId: number | null
  bufferId: number | null
  loop: boolean
  fullSpeed: boolean
  stopped: boolean
  seq?: number
  endedSeq?: number
  endedAt?: number
  elapsedMs?: number
}

function matchesSource(piece: Piece, player: Decoded, start: Start) {
  return start.name === piece.name && start.fullSpeed && start.stopped === false && start.interrupted === false &&
    typeof start.nodeId === 'number' && start.nodeId === player.nodeId &&
    typeof start.bufferId === 'number' && start.bufferId === player.bufferId &&
    player.outputBufferId === player.bufferId &&
    player.speed === 1 && player.detune === 0 && matchesRecording(piece, player)
}

// allow clock drift and render quanta without counting time spent suspended as playback
function clocksAgree(wallMs: number, audioMs: number) {
  return audioMs > 0 && Math.abs(wallMs - audioMs) <= 20 + wallMs * 0.01
}

function completed(piece: Piece, player: Decoded, start: Start) {
  if (!matchesSource(piece, player, start) || start.loop || player.loop !== false || player.playing !== false ||
      start.endedAt === undefined || start.elapsedMs === undefined) return false
  const duration = piece.samples * 1000 / piece.rate
  const late = Math.min(250, Math.max(150, duration * 0.75))
  const drift = duration * 0.01
  const wallMs = start.endedAt - start.at
  // keep the audio clock tight; allow 1% wall-clock drift on long cuts like credits
  return clocksAgree(wallMs, start.elapsedMs) && start.elapsedMs >= duration - 20 && start.elapsedMs < duration + late &&
    wallMs >= duration - 20 - drift && wallMs < duration + late + drift
}

function matchesPlayback(piece: Piece, main: Decoded, starts: Start[], intro?: Piece, opening?: Decoded) {
  if (piece.part === 'once') {
    return !intro && !opening && starts.length === 1 && completed(piece, main, starts[0])
  }
  const loop = starts.at(-1)
  if (piece.part !== 'loop' || !loop || !matchesSource(piece, main, loop) || !loop.loop ||
      loop.endedAt !== undefined || !main.playing || !main.loop || main.start !== 0) return false
  const observed = main.observedAt - loop.at
  if (!main.running || main.clockNow === null || observed < 99 ||
      !clocksAgree(observed, main.clockNow - loop.clockAt)) return false
  const lazy = lockOn.some(stage => stage.audio === piece.name)
  const exactEnd = Math.min(piece.samples / piece.rate, main.length / main.rate)
  const endOk = main.end !== undefined && (Math.abs(main.end - exactEnd) * main.rate < 0.5 ||
    (!lazy && Math.abs(main.end - main.length / main.rate) * main.rate < 0.5))
  if (!endOk) return false
  if (!intro) return starts.length === 1 && !opening
  const first = starts[0]
  const introMs = intro.samples * 1000 / intro.rate
  const late = Math.min(250, Math.max(150, introMs * 0.75))
  const drift = introMs * 0.01
  const gap = loop.at - first.at - introMs
  const ordered = first.endedAt !== undefined && first.endedAt <= loop.at && first.at < loop.at &&
    (first.endedSeq === undefined || loop.seq === undefined || first.endedSeq < loop.seq)
  // starts are observed on the main thread. allow one audio quantum plus clock jitter early, or a late vm tick.
  return starts.length === 2 && !!opening && completed(intro, opening, first) && ordered &&
    clocksAgree(loop.at - first.at, loop.clockAt - first.clockAt) &&
    loop.at - first.endedAt! < 250 && gap >= -20 - drift && gap < late + drift
}

async function checkPlayback({page, checks, timeoutMs}: Probe, pieces: Map<string, Piece>, name: string, stage?: number) {
  const piece = pieces.get(name)!, intro = pieces.get(name + '-intro')
  const once = piece.part === 'once'
  const waitMs = once ? piece.samples * 1000 / piece.rate : intro ? intro.samples * 1000 / intro.rate : 0
  // each request clears the log. include the next few frames to catch duplicate starts after the handoff.
  await page.waitForFunction(({name, once}: {name: string, once: boolean}) => {
    const start = (window as any).__msis3Verify.audioStarts.find(
      (entry: any) => entry.sprite === 'S3K Music' && entry.name === name)
    const at = once && !start?.loop ? start?.endedAt : start?.at
    return at !== undefined && performance.now() - at >= 100
  }, {name, once}, {timeout: timeoutMs + Math.ceil(waitMs)})
  const report = await page.evaluate(async (name: string) => {
    const w = window as any, v = w.__msis3Verify
    const starts = v.readAudioStarts().filter((entry: any) => entry.sprite === 'S3K Music')
    return {starts, main: await w.__skAudio(name), opening: await w.__skAudio(name + '-intro'), standIns: v.standInStarts}
  }, name)
  const {main, opening, starts, standIns} = report
  const valid = standIns === 0 && !!main && matchesPlayback(piece, main, starts, intro, opening)
  if (!checks.some(check => check.name === 'recording-' + name)) {
    addCheck(checks, 'recording-' + name, valid, {piece, intro, report})
  }
  if (stage !== undefined) addCheck(checks, 'stage-audio-' + stage, valid, {name, report})
}

async function checkOneShots(run: Probe, pieces: Map<string, Piece>) {
  const message = zones[egg.zone - 1].prefix + ':music_once'
  for (const {name, part} of pieces.values()) {
    if (part !== 'once') continue
    await run.page.evaluate(({name, message}: {name: string, message: string}) => {
      const v = (window as any).__msis3Verify
      // hold the watcher quiet after the jingle so its normal act restart stays outside the observation
      v.setStageVar('s3k_music_override', 'fade')
      v.setStageVar('s3k_music_once_name', name)
      if (v.readVar('s3k_music_override') !== 'fade' || v.readVar('s3k_music_once_name') !== name) {
        throw Error('Missing one-shot stage variables for ' + name)
      }
      v.audioStarts.length = 0
      const started = v.vm.runtime.startHats('event_whenbroadcastreceived', {BROADCAST_OPTION: message})
      if (!started?.length) throw Error('Missing one-shot receiver: ' + message)
    }, {name, message})
    await checkPlayback(run, pieces, name)
  }
}

async function enterChase({page, checks, timeoutMs}: Probe) {
  const code = encodeZoneCode(zones[egg.zone - 1].issuer, 4, 127, 70_000)
  await clickMenuItem(page, 'title', 2)
  await page.waitForSelector('.mm-page-characters')
  await clickMenuItem(page, 'characters', 1)
  await waitCodeScreen(page, timeoutMs)
  await enterCodeDigits(page, code.digits)
  await page.keyboard.press('z', {delay: 70})
  const state = await waitPlay(page, {zone: chase.zone, act: 1, timeoutMs})
  const after = await progress(page)
  addCheck(checks, 'audio-earned-chase', code.text === 'KSE92B8H' && state.character === 1 &&
    state.emeralds === 127 && state.emeraldCount === 7 && Number(after.s3k_ddz_active) === 1 &&
    Number(after.s3k_ddz_entry) === 0, {state, after})
}

async function audio(run: Probe) {
  const {ctx, page, checks, timeoutMs} = run
  const pieces = await measuredTracks(ctx.root)
  await waitMark(page, MARKS.loaded, timeoutMs)
  await checkPlayers(run, pieces)
  // request the resident loops through the zone's normal music watcher without changing progress or boss state
  const overrides = new Map([
    ['flying-battery-act1', ['miniboss', 'invincibility']],
    ['flying-battery-act2', ['end-boss']],
    ['lava-reef-act1', ['knuckles']],
    ['death-egg-act2', ['final-boss']],
  ])
  for (const stage of [...selectable, chase]) {
    await page.evaluate(() => { (window as any).__msis3Verify.audioStarts.length = 0 })
    if (stage === chase) await enterChase(run)
    else await startActFromTitle(page, stage.stage, 1, timeoutMs)
    await checkPlayback(run, pieces, stage.audio, stage.stage)
    if (stage === egg) await checkOneShots(run, pieces)
    for (const name of overrides.get(stage.audio) ?? []) {
      await page.evaluate((name: string) => {
        const v = (window as any).__msis3Verify
        v.audioStarts.length = 0
        v.setStageVar('s3k_music_override', name)
      }, name)
      await checkPlayback(run, pieces, name)
    }
    await quitPlayToTitle(page)
  }
  for (const {name, part} of pieces.values()) {
    if (part !== 'intro' && !checks.some(check => check.name === 'recording-' + name)) {
      throw Error('Unverified recording playback for ' + name)
    }
  }
}

export const skCases: readonly CaseDefinition[] = [
  scenario('sk-selection', 'flow', 'Check accessible stage names, focus return, hidden chase and both Sky Sanctuary maps.', selection,
    ['A synthetic stale menu click probes rejection of direct Doomsday selection.']),
  {...allActsRestartCase, id: 'sk-restart', summary: 'Restart every selectable lock-on stage through pause and check the life cost.',
    limitations: ['Private boss arenas and the earned chase are outside Act Select.']},
  scenario('sk-codes', 'flow', 'Pick the character before v2 code entry and reject invalid routes without changing progress.', codes),
  scenario('sk-controls', 'runtime', 'Check reduced effects and remapped buttons held across pause and resume.', controls),
  scenario('sk-handoff', 'acts', 'Follow the direct Launch Base exit into Mushroom Hill.', handoff,
    ['Seeded exit diagnostic using the supplied Sonic exit state. The boss fight is skipped.']),
  scenario('sk-audio', 'audio', 'Check recording availability, intro timing, decoded identity and loop boundaries.', audio,
    ['Incomplete recordings or pins fail verification. Doomsday requires the seven-emerald Death Egg code.',
      'Boss and power-up loops use music overrides. One-shots use the Death Egg music_once broadcast. Audible seams require listening.']),
  scenario('sk-load-retry', 'art', 'Interrupt loading, change Sky Sanctuary routes and retry art with the network disconnected.', loadRetry),
  scenario('sk-offline-retry', 'smoke', 'Select Mushroom Hill Act 2 and restart in the offline full campaign HTML.', nativeRetry),
]
