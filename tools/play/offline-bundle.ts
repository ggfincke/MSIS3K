// tools/play/offline-bundle.ts
// build and verify the inline offline player bundle, archive completeness, and export hygiene

import {createHash} from 'node:crypto'
import {createReadStream, rmSync} from 'node:fs'
import {readFile, realpath} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {basename, join, resolve, sep} from 'node:path'
import {isDeepStrictEqual} from 'node:util'
import {toolkit} from '../core/toolkit-root.mjs'
import {PROFILES} from '../core/engine.mjs'
import {extensionResources} from '../core/turbowarp-extensions.mjs'
import {zones as campaignZones} from '../../web/maps.ts'
import {zoneOfSprite} from '../../web/art-owners.ts'
import {playerPage} from './player-page.mjs'

const root = resolve(import.meta.dirname, '../..')

export const OFFLINE_FORMAT = 'msis3-offline-player-v1'
export const RUNTIME_PACKAGE_PATH = '@turbowarp/scaffolding/dist/scaffolding-min.js'
export const OFFLINE_TITLE = 'Modern Sonic in Sonic 3 & Knuckles'
export const DEV_INCOMPLETE_TAG = 'dev-incomplete-audio'
export const DEV_INCOMPLETE_SUFFIX = ' (dev, incomplete audio)'
export const OFFLINE_PART_BYTES = 3 * 1024 * 1024
export const OFFLINE_CSP =
  "default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob:; style-src 'unsafe-inline'; " +
  "img-src data: blob:; media-src data: blob:; connect-src data: blob:; worker-src blob:; " +
  "font-src data:; base-uri 'none'; object-src 'none'"

const PART_TAG = '<script type="application/octet-stream" data-msis3-part>'
const PAYLOAD_TAG = '<script id="msis3-payload" type="application/json">'
const ATTRIBUTION_TAG = '<script id="msis3-attribution" type="application/json">'
const END_SCRIPT = '</script>'
const HEX_SHA256 = /^[0-9a-f]{64}$/
const ASSET_ENTRY = /^[0-9a-f]{32}\.(?:png|svg|wav|mp3)$/i
const MAX_SCRIPT_CHUNK = 16 * 1024 * 1024
const offlineProfiles = Object.values(PROFILES as Record<string, {name: string; settings: unknown}>)
  .filter(profile => profile.name !== 'scratch')

// required music tracks across a complete 14-zone campaign (engine/presentation/audio.py SK_MUSIC_IDS + map tracks)
const CAMPAIGN_SHARED_MUSIC = [
  'miniboss', 'end-boss', 'knuckles', 'invincibility', 'final-boss',
  'act-complete', '1-up', 'game-over', 'emerald', 'credits',
] as const

const SK_ZONE_EXTRA_MUSIC: Readonly<Record<string, readonly string[]>> = {
  'mushroom-hill': ['miniboss', 'end-boss', 'knuckles'],
  'flying-battery': ['miniboss', 'end-boss'],
  'sandopolis': ['miniboss', 'end-boss'],
  'lava-reef': ['miniboss', 'end-boss', 'knuckles'],
  'hidden-palace': ['miniboss', 'end-boss', 'knuckles'],
  'sky-sanctuary': ['end-boss', 'final-boss', 'doomsday-act1', 'credits'],
  'death-egg': ['miniboss', 'end-boss', 'final-boss', 'credits'],
  'doomsday': ['doomsday-act1', 'credits'],
}

// patterns that must never appear in exported text files or receipts
const PRIVATE_PATTERNS: ReadonlyArray<readonly [string, RegExp]> = [
  ['local path', /(?<![A-Za-z0-9_])\/(?:home|Users|Volumes|private\/(?:tmp|var)|mnt\/[a-zA-Z]\/Users)\/[A-Za-z0-9._-]+(?:\/|(?=$|[\s'"<>|:,;)]))/],
  ['windows local path', /[A-Za-z]:[/\\]Users[/\\][^/\\\s'"<>|]+/],
  ['file uri', /\bfile:\/\/\//i],
  ['toolkit path', /Projects\/Tools\/agentic-scratch|s3k-capture/i],
  ['private key', /-{5}BEGIN [A-Z0-9 ]*PRIVATE KEY-{5}/],
  ['secret token', /\b(?:gh[pousr]_|github_pat_|xox[baprs]-|npm_|pypi-)[A-Za-z0-9_-]{16,}/],
  ['aws key', /\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/],
  ['candidate manifest', /\bcandidate\.json\b|MSIS3_ASSET_CANDIDATE|\bdev-docs\/|"v3\+candidate"|\bbaseManifest\b/],
  ['source table path', /(?:^|[^A-Za-z0-9_])(?:assets\/tables\/|zones\/[^/\s'"<>]+\/assets\/tables\/|reference\/(?:regeneration|s3k)\/)/],
  ['local recording metadata', /\b(?:music-rom|music-downloads)\.json\b|-drive\.mp3\b|output\/recordings\//],
]

const PRIVATE_MEDIA_NAME = /\b(?:audioremaster|spinnrg|local-only|candidate|music-rom)\b|opck|assets\/tables\//i

export const sha256 = (data: Buffer | Uint8Array | string): string =>
  createHash('sha256').update(data).digest('hex')

export const escapeJsonForScript = (text: string): string => text.replace(/</g, '\\u003c')

// prevent closing </script> or entering html5 script-data escaped state via <!--
export const escapeInlineScript = (text: string): string =>
  text.replace(/<\/script/gi, '<\\/script').replace(/<!--/g, '<\\!--')

// verify under whatwg html5 §13.2.5.6..29 that the inline script never exits <script> early or double-escapes
export function assertSafeInlineScript(script: string): void {
  const lower = script.toLowerCase()
  let state: 'data' | 'escaped' | 'double' = 'data'
  for (let i = 0; i < lower.length; i++) {
    if (state === 'data') {
      if (lower.startsWith('<!--', i)) { state = 'escaped'; i += 3; continue }
      if (lower.startsWith('</script', i) && /[\t\n\f />]/.test(lower[i + 8] ?? '>')) {
        throw new Error('Inline script contains unescaped closing script tag')
      }
    } else if (state === 'escaped') {
      if (lower.startsWith('-->', i)) { state = 'data'; i += 2; continue }
      if (lower.startsWith('<script', i) && /[\t\n\f />]/.test(lower[i + 7] ?? '>')) {
        state = 'double'; i += 6; continue
      }
      if (lower.startsWith('</script', i) && /[\t\n\f />]/.test(lower[i + 8] ?? '>')) {
        throw new Error('Inline script closes inside script-data escaped state')
      }
    } else {
      if (lower.startsWith('-->', i)) { state = 'data'; i += 2; continue }
      if (lower.startsWith('</script', i) && /[\t\n\f />]/.test(lower[i + 8] ?? '>')) {
        state = 'escaped'; i += 7; continue
      }
    }
  }
  if (state !== 'data') throw new Error('Inline script ends in HTML script-data ' + state + ' state')
}

export async function offlineBundle(): Promise<{inputs: string[]; script: string}> {
  const {build} = createRequire(join(toolkit, 'package.json'))('esbuild')
  const constantsPath = await realpath(join(root, 'engine/constants.json'))
  const stripBuildPaths = {
    name: 'msis3-strip-private-build-paths',
    setup(pluginBuild: any) {
      pluginBuild.onLoad({filter: /constants\.json$/}, async (args: {path: string}) => {
        if (await realpath(args.path) !== constantsPath) return null
        const data = JSON.parse(await readFile(constantsPath, 'utf8'))
        delete data.DONOR_PIN
        delete data.ENGINE_CATALOGS
        delete data.ENGINE_TABLES
        return {contents: JSON.stringify(data), loader: 'json'}
      })
    },
  }
  const bundle = await build({
    absWorkingDir: root, entryPoints: [join(root, 'tools/play/player-browser.mjs')],
    bundle: true, write: false, format: 'iife', platform: 'browser', target: 'es2022',
    nodePaths: [join(toolkit, 'node_modules')], external: ['node:*'], logLevel: 'silent',
    legalComments: 'inline', minify: true, metafile: true, plugins: [stripBuildPaths],
  })
  const inputs = Object.keys(bundle.metafile.inputs).filter(path => !path.includes('node_modules')).sort()
  const script = escapeInlineScript(bundle.outputFiles[0].text as string)
  assertSafeInlineScript(script)
  scanPrivateLeaks('offline player script', script)
  return {inputs, script}
}

export async function buildOfflineAttribution(): Promise<{text: string; creditsSha256: string; runtimeLicenseSha256: string}> {
  const credits = await readFile(join(root, 'CREDITS.md'), 'utf8')
  const runtimeLicense = await readFile(join(toolkit, 'node_modules/@turbowarp/scaffolding/LICENSE'), 'utf8')
  const text = `MSIS3&K source: https://github.com/ggfincke/MSIS3K (see CREDITS.md and NOTICE.md for license scope and game assets). TurboWarp scaffolding: https://github.com/TurboWarp/scaffolding (MPL-2.0). Runtime and bundled dependency notices are retained in the script. Gamepad: GarboMuffin (MIT AND MPL-2.0), includes arpruss gamepad work (MIT). Local Storage: infernostars and GarboMuffin (MIT AND MPL-2.0). Clipping & Blending: Vadik1 (MIT), with MSIS3&K's one-line flipped-scissor correction. Upstream extension sources: https://extensions.turbowarp.org/ (local pinned copies live under reference/turbowarp-extensions in restored private build inputs). Bare SB3 files in ordinary TurboWarp fetch the unpatched gallery script; this offline player embeds the corrected pin.\n\n${credits}\n\n${runtimeLicense}`
  return {text, creditsSha256: sha256(credits), runtimeLicenseSha256: sha256(runtimeLicense)}
}

export function scanPrivateLeaks(label: string, text: string): void {
  for (const [kind, pattern] of PRIVATE_PATTERNS) {
    if (pattern.test(text)) throw new Error(`Exported ${label} contains private ${kind}`)
  }
}

// a stop signal skips finally, so remove a half-made export before dying from it. returns the way to stop watching
export function clearOnStop(dir: string): () => void {
  const signals = ['SIGINT', 'SIGTERM'] as const
  const off = () => signals.forEach(signal => process.off(signal, clear))
  const clear = (signal: NodeJS.Signals) => {
    off()
    rmSync(dir, {recursive: true, force: true})
    process.kill(process.pid, signal)
  }
  signals.forEach(signal => process.on(signal, clear))
  return off
}

// verify every referenced media exists in the zip and no extra/unreferenced/directory/private entries ride along
export async function checkArchiveZipEntries(zip: any, project: any): Promise<Set<string>> {
  const referenced = new Set<string>()
  const musicSounds = new Set<string>()
  for (const target of project.targets ?? []) {
    if (typeof target.name === 'string' && PRIVATE_MEDIA_NAME.test(target.name)) {
      throw new Error('Archive target name carries local/private marker: ' + target.name)
    }
    for (const media of [...(target.costumes ?? []), ...(target.sounds ?? [])]) {
      if (typeof media.name === 'string' && PRIVATE_MEDIA_NAME.test(media.name)) {
        throw new Error('Archive media name carries local/private marker: ' + media.name)
      }
      const path = media.md5ext ?? media.assetId + '.' + media.dataFormat
      if (!ASSET_ENTRY.test(path)) throw new Error('Unexpected archive asset path: ' + path)
      const entry = zip.file(path)
      if (!entry || entry.dir) throw new Error('Missing archive asset ' + path)
      referenced.add(path)
    }
    if (target.name === 'S3K Music') {
      for (const sound of target.sounds ?? []) {
        const path = sound.md5ext ?? sound.assetId + '.' + sound.dataFormat
        musicSounds.add(path)
      }
    }
    for (const comment of Object.values<any>(target.comments ?? {})) {
      if (typeof comment?.text === 'string') scanPrivateLeaks('archive comment', comment.text)
    }
    const values = Object.values<any>(target.variables ?? {}).map(([, value]) => value)
    for (const [, list] of Object.values<any>(target.lists ?? {})) values.push(list.filter((value: unknown) => typeof value === 'string').join('\n'))
    scanPrivateLeaks('archive data', values.filter(value => typeof value === 'string').join('\n'))
  }
  for (const [name, entry] of Object.entries<any>(zip.files)) {
    if (entry.dir) throw new Error('Unexpected directory entry in archive: ' + name)
    if (name !== 'project.json' && !referenced.has(name)) {
      throw new Error('Unreferenced entry in archive: ' + name)
    }
  }
  // reject local-only ogg vorbis or opck remaster payloads disguised under a sound md5ext
  for (const path of musicSounds) {
    const data: Buffer = await zip.file(path).async('nodebuffer')
    const head = data.subarray(0, 4).toString('latin1')
    if (head === 'OggS' || head === 'OPCK') {
      throw new Error('Archive music entry contains local-only remaster format: ' + path)
    }
  }
  return referenced
}

function readEqualsVarLiteral(blocks: Record<string, any>, id: unknown, varName: string): string | null {
  if (typeof id !== 'string') return null
  const block = blocks[id]
  if (!block || Array.isArray(block) || block.opcode !== 'operator_equals') return null
  const left = block.inputs?.OPERAND1?.[1], right = block.inputs?.OPERAND2?.[1]
  if (!Array.isArray(left) || !Array.isArray(right)) return null
  const [variable, literal] = left[0] === 12 ? [left, right] : [right, left]
  if (variable[0] !== 12 || variable[1] !== varName || typeof literal[1] !== 'string') return null
  return literal[1]
}

// inspect S3K Music tracks & scripts for missing recordings (works on 14-zone campaigns & single-zone S&K builds)
export function findMissingRecordings(project: any, options: {requireFullCampaign?: boolean} = {}): string[] {
  const music = (project.targets ?? []).find((t: any) => t.name === 'S3K Music')
  const tracks = new Set<string>((music?.sounds ?? []).map((sound: any) => String(sound.name)))
  const missing = new Set<string>()
  const presentZones = new Set<number>()
  for (const target of project.targets ?? []) {
    const zone = zoneOfSprite(target)
    if (zone > 0) presentZones.add(zone)
  }
  const checkZones = options.requireFullCampaign || presentZones.size === campaignZones.length
    ? campaignZones
    : [...presentZones].map(index => campaignZones[index - 1]).filter(Boolean)

  for (const zone of checkZones) {
    for (const map of zone.maps) {
      if (!tracks.has(map.audio)) missing.add(map.audio)
    }
    for (const extra of SK_ZONE_EXTRA_MUSIC[zone.id] ?? []) {
      if (!tracks.has(extra)) missing.add(extra)
    }
  }
  if (options.requireFullCampaign || presentZones.size === campaignZones.length) {
    for (const name of CAMPAIGN_SHARED_MUSIC) {
      if (!tracks.has(name)) missing.add(name)
    }
  }

  // also catch missing-music guards emitted by engine/presentation/audio.py when MSIS3_SK_INCOMPLETE_AUDIO=1
  const blocks: Record<string, any> = music?.blocks ?? {}
  for (const block of Object.values(blocks)) {
    if (!block || Array.isArray(block)) continue
    if (block.opcode === 'control_if') {
      const condId = block.inputs?.CONDITION?.[1]
      const guarded = readEqualsVarLiteral(blocks, condId, 's3k_music_name')
      const subId = block.inputs?.SUBSTACK?.[1]
      const sub = typeof subId === 'string' ? blocks[subId] : null
      if (guarded && sub && !Array.isArray(sub) && sub.opcode === 'control_stop' &&
          sub.fields?.STOP_OPTION?.[0] === 'this script') {
        missing.add(guarded)
      }
      const cond = typeof condId === 'string' ? blocks[condId] : null
      if (cond && !Array.isArray(cond) && cond.opcode === 'operator_not') {
        const onceGuarded = readEqualsVarLiteral(blocks, cond.inputs?.OPERAND?.[1], 's3k_music_once_name')
        if (onceGuarded) missing.add(onceGuarded)
      }
    }
    if (block.opcode === 'data_setvariableto') {
      const name = block.fields?.VARIABLE?.[0]
      const value = block.inputs?.VALUE?.[1]
      if ((name === 's3k_music_requested' || name === 's3k_music_name') &&
          Array.isArray(value) && value[0] === 10 && typeof value[1] === 'string' &&
          value[1] !== '' && value[1] !== 'fade' && !tracks.has(value[1])) {
        missing.add(value[1])
      }
    }
  }
  return [...missing].sort()
}

export interface OfflineReceipt {
  format: string
  artifact: string
  archiveSha256: string
  certified: boolean
  profile: string
  development: boolean
  missingRecordings: string[]
  settings: unknown
  source: {
    head: string
    dirtySha256: string
    files: {path: string; sha256: string}[]
    exporterSha256: string
    pageSha256: string
    bundleSha256: string
    creditsSha256: string
    runtimeLicenseSha256: string
  }
  toolkit: unknown
  runtime: {path: string; sha256: string}
  extensions: {id: string; url: string; sha256: string; bytes: number}[]
  contents: {
    csp: string
    title: string
    archiveBytes: number
    archiveSha256: string
    partBytes: number
    partCount: number
    payloadBytes: number
    payloadSha256: string
    attributionBytes: number
    attributionSha256: string
    playerScriptBytes: number
    playerScriptSha256: string
  }
  html: {path: string; sha256: string; bytes: number}
}

export function receiptFields(value: unknown, names: string[]): boolean {
  return !!value && typeof value === 'object' && !Array.isArray(value) &&
    Object.keys(value).length === names.length && names.every(name => Object.hasOwn(value, name))
}

// build provenance describes the export checkout, which may have moved on since publication
function checkOfflineMetadata(receipt: OfflineReceipt) {
  const gitHead = (value: unknown) => typeof value === 'string' && /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(value)
  const digest = (value: unknown) => typeof value === 'string' && HEX_SHA256.test(value)
  if (!receiptFields(receipt, ['format', 'artifact', 'archiveSha256', 'certified', 'profile', 'development',
    'missingRecordings', 'settings', 'source', 'toolkit', 'runtime', 'extensions', 'contents', 'html']) ||
      typeof receipt.certified !== 'boolean' || typeof receipt.artifact !== 'string' ||
      !receipt.artifact || receipt.artifact !== basename(receipt.artifact) ||
      !receiptFields(receipt.html, ['path', 'sha256', 'bytes']) ||
      !receiptFields(receipt.runtime, ['path', 'sha256']) || receipt.runtime.path !== RUNTIME_PACKAGE_PATH ||
      !receiptFields(receipt.source, ['head', 'dirtySha256', 'files', 'exporterSha256', 'pageSha256',
        'bundleSha256', 'creditsSha256', 'runtimeLicenseSha256']) ||
      !gitHead(receipt.source.head) || !digest(receipt.source.dirtySha256) || !Array.isArray(receipt.source.files)) {
    throw new Error('Invalid offline export metadata')
  }
  const identity = receipt.toolkit as Record<string, unknown>
  if (!receiptFields(identity, ['head', 'dirtyDigest', 'distSha256', 'sdkSha256', 'packages']) ||
      !gitHead(identity.head) || !(identity.dirtyDigest === null || digest(identity.dirtyDigest)) ||
      !digest(identity.distSha256) || !digest(identity.sdkSha256) ||
      !identity.packages || typeof identity.packages !== 'object' || Array.isArray(identity.packages) ||
      !Object.values(identity.packages).every(version => typeof version === 'string' && version.length)) {
    throw new Error('Invalid offline toolkit identity')
  }
}

export interface VerifyOfflineOptions {
  expectedArchiveSha256?: string
  allowDevelopment?: boolean
  bundle?: {inputs: string[]; script: string}
  extensions?: Awaited<ReturnType<typeof extensionResources>>
}

async function* streamOfflineScripts(htmlPath: string, expected: {bytes: number; sha256: string}) {
  const hash = createHash('sha256')
  const decoder = new TextDecoder('utf8', {fatal: true, ignoreBOM: true})
  let bytes = 0, pending = ''
  for await (const chunk of createReadStream(htmlPath, {highWaterMark: 1024 * 1024}) as AsyncIterable<Buffer>) {
    hash.update(chunk)
    bytes += chunk.length
    const start = Math.max(0, pending.length - END_SCRIPT.length + 1)
    pending += decoder.decode(chunk, {stream: true})
    for (let end = pending.indexOf(END_SCRIPT, start); end >= 0; end = pending.indexOf(END_SCRIPT)) {
      yield pending.slice(0, end)
      pending = pending.slice(end + END_SCRIPT.length)
    }
    if (pending.length > MAX_SCRIPT_CHUNK) throw new Error('Oversized or unterminated offline script')
  }
  pending += decoder.decode()
  if (pending !== '</html>' || bytes !== expected.bytes || hash.digest('hex') !== expected.sha256) {
    throw new Error('Incomplete, truncated, or changed offline HTML')
  }
}

// verify an offline html export and its receipt against a fresh build from local sources and certified archive hash
export async function verifyOfflineExport(htmlPath: string, options: VerifyOfflineOptions = {}) {
  const file = resolve(htmlPath)
  const receiptRaw = await readFile(file + '.receipt.json', 'utf8')
  scanPrivateLeaks('offline receipt', receiptRaw)
  const receipt = JSON.parse(receiptRaw) as OfflineReceipt
  checkOfflineMetadata(receipt)
  const extensions = options.extensions ?? await extensionResources()
  const pinned = extensions.map(({id, url, sha256: digest, bytes}) => ({id, url, sha256: digest, bytes: bytes.length}))
  const runtimePath = createRequire(join(toolkit, 'package.json')).resolve('@turbowarp/scaffolding')

  const attributionSpec = await buildOfflineAttribution()
  const expectedAttributionJson = escapeJsonForScript(JSON.stringify(attributionSpec.text))

  if (receipt.format !== OFFLINE_FORMAT || !receipt.html || receipt.html.path !== basename(file) ||
      !offlineProfiles.some(profile => profile.name === receipt.profile &&
        isDeepStrictEqual(profile.settings, receipt.settings)) ||
      !HEX_SHA256.test(receipt.archiveSha256) || !isDeepStrictEqual(receipt.extensions, pinned) ||
      receipt.runtime?.sha256 !== sha256(await readFile(runtimePath)) ||
      receipt.source?.pageSha256 !== sha256(await readFile(join(root, 'tools/play/player-page.mjs'))) ||
      receipt.source?.exporterSha256 !== sha256(await readFile(join(root, 'tools/export/export-player.ts'))) ||
      receipt.source?.bundleSha256 !== sha256(await readFile(join(root, 'tools/play/offline-bundle.ts'))) ||
      receipt.source?.creditsSha256 !== attributionSpec.creditsSha256 ||
      receipt.source?.runtimeLicenseSha256 !== attributionSpec.runtimeLicenseSha256 ||
      !receipt.contents) {
    throw new Error('Missing or changed offline player resources')
  }

  const {missingRecordings: missing, development} = receipt
  if (typeof development !== 'boolean' || !Array.isArray(missing) ||
      missing.some(name => typeof name !== 'string' || !name.trim())) {
    throw new Error('Invalid offline recording inventory')
  }
  const isDev = development || missing.length > 0
  if (isDev) {
    if (!options.allowDevelopment) throw new Error('Refusing development offline export with missing recordings')
    if (!receipt.development || !missing.length || !basename(file).includes(DEV_INCOMPLETE_TAG)) {
      throw new Error('Development offline export must declare missing recordings in name and receipt')
    }
  }

  const bundle = options.bundle ?? await offlineBundle()
  if (receipt.source.files.length !== bundle.inputs.length) {
    throw new Error('Offline player source inventory differs from fresh local build')
  }
  for (const [index, item] of receipt.source.files.entries()) {
    if (!receiptFields(item, ['path', 'sha256']) || item.path !== bundle.inputs[index]) {
      throw new Error('Offline player source inventory differs from fresh local build')
    }
    const resolved = resolve(root, item.path)
    if (!resolved.startsWith(root + sep) || await realpath(resolved) !== resolved ||
        sha256(await readFile(resolved)) !== item.sha256) {
      throw new Error('Invalid or stale offline source ' + item.path)
    }
  }

  const expectedTitle = isDev ? OFFLINE_TITLE + DEV_INCOMPLETE_SUFFIX : OFFLINE_TITLE
  const expectedLabel = isDev ? 'MSIS3' + DEV_INCOMPLETE_SUFFIX : 'MSIS3'
  const expectedHeader = playerPage(expectedTitle, '')
    .replace('<meta charset="utf-8">', `<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${OFFLINE_CSP}">`)
    .slice(0, -'</html>'.length)

  const archiveHash = createHash('sha256')
  let archiveSize = 0, partCount = 0, archiveDigest = '', stage: 'parts' | 'attribution' | 'player' | 'end' = 'parts'
  let payloadText = '', attributionText = '', playerText = ''

  for await (let script of streamOfflineScripts(file, receipt.html)) {
    if (partCount === 0 && stage === 'parts') {
      if (!script.startsWith(expectedHeader)) throw new Error('Invalid offline HTML header or CSP')
      script = script.slice(expectedHeader.length)
    }
    if (stage === 'parts' && script.startsWith(PART_TAG)) {
      const encoded = script.slice(PART_TAG.length)
      const data = Buffer.from(encoded, 'base64')
      if (archiveSize % OFFLINE_PART_BYTES || !data.length || data.length > OFFLINE_PART_BYTES ||
          data.toString('base64') !== encoded) {
        throw new Error('Invalid offline archive part')
      }
      archiveHash.update(data)
      archiveSize += data.length
      partCount++
    } else if (stage === 'parts' && script.startsWith(PAYLOAD_TAG)) {
      if (partCount === 0 || archiveSize === 0) throw new Error('Missing offline archive parts')
      archiveDigest = archiveHash.digest('hex')
      const expectedPayload = {
        archive: {id: 'embedded', label: expectedLabel, profile: receipt.profile, sha256: archiveDigest, audioSampleRate: null},
        size: archiveSize,
        extensions: extensions.map(({id, sha256: digest, bytes}) => ({id, sha256: digest, bytes: bytes.toString('base64')})),
      }
      payloadText = script.slice(PAYLOAD_TAG.length)
      if (archiveDigest !== receipt.archiveSha256 || payloadText !== escapeJsonForScript(JSON.stringify(expectedPayload))) {
        throw new Error('Offline archive or payload differs from receipt')
      }
      stage = 'attribution'
    } else if (stage === 'attribution' && script.startsWith(ATTRIBUTION_TAG)) {
      attributionText = script.slice(ATTRIBUTION_TAG.length)
      if (attributionText !== expectedAttributionJson || attributionText.includes('<')) {
        throw new Error('Offline attribution differs from local credits and runtime license')
      }
      scanPrivateLeaks('offline attribution', JSON.parse(attributionText))
      stage = 'player'
    } else if (stage === 'player' && script.startsWith('<script>')) {
      playerText = script.slice('<script>'.length)
      if (playerText !== bundle.script) {
        throw new Error('Embedded offline player script differs from fresh local build')
      }
      stage = 'end'
    } else {
      throw new Error('Unexpected or tampered offline script section')
    }
  }
  if (stage !== 'end') throw new Error('Incomplete or truncated offline player')

  if (options.expectedArchiveSha256 !== undefined && archiveDigest !== options.expectedArchiveSha256) {
    throw new Error('Offline archive digest differs from certified archive')
  }
  const actualContents = {
    csp: OFFLINE_CSP,
    title: expectedTitle,
    archiveBytes: archiveSize,
    archiveSha256: archiveDigest,
    partBytes: OFFLINE_PART_BYTES,
    partCount,
    payloadBytes: Buffer.byteLength(payloadText),
    payloadSha256: sha256(payloadText),
    attributionBytes: Buffer.byteLength(attributionText),
    attributionSha256: sha256(attributionText),
    playerScriptBytes: Buffer.byteLength(playerText),
    playerScriptSha256: sha256(playerText),
  }
  if (!isDeepStrictEqual(receipt.contents, actualContents)) {
    throw new Error('Offline receipt contents differ from HTML file')
  }
  return {profile: receipt.profile, archiveSha256: archiveDigest, archiveBytes: archiveSize, partCount,
    development: isDev, missingRecordings: missing}
}
