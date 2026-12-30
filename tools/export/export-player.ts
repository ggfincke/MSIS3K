// tools/export/export-player.ts
// export one local archive with the native player and pinned resources as a standalone html file

import '../verify/entry.ts'
import {createHash} from 'node:crypto'
import {existsSync, realpathSync} from 'node:fs'
import {access, link, mkdtemp, open, readFile, rm, unlink, writeFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {execFileSync} from 'node:child_process'
import {basename, dirname, join, resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {root, toolkit, sha, media, toolkitIdentity} from '../core/toolkit.mjs'
import {extensionResources, turboWarpExtensionProblems, usedExtensions} from '../core/turbowarp-extensions.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {PROFILES} from '../core/engine.mjs'
import {playerPage} from '../play/player-page.mjs'
import {
  DEV_INCOMPLETE_SUFFIX,
  DEV_INCOMPLETE_TAG,
  OFFLINE_CSP,
  OFFLINE_FORMAT,
  OFFLINE_PART_BYTES,
  OFFLINE_TITLE,
  RUNTIME_PACKAGE_PATH,
  buildOfflineAttribution,
  checkArchiveZipEntries,
  clearOnStop,
  escapeJsonForScript,
  findMissingRecordings,
  offlineBundle,
  scanPrivateLeaks,
  verifyOfflineExport,
} from '../play/offline-bundle.ts'

export interface ExportPlayerOptions {
  artifact: string
  out: string
  devIncompleteAudio?: boolean
  certifiedSha256?: string
}

export interface ExportPlayerResult {
  out: string
  receipt: string
  archiveSha256: string
  htmlSha256: string
  development: boolean
  missingRecordings: string[]
}

const HEX_SHA256 = /^[0-9a-f]{64}$/

async function assertAbsent(path: string): Promise<void> {
  try {
    await access(path)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return
    throw error
  }
  throw new Error('Refusing existing output: ' + path)
}

function checkExtensionAllowlist(resources: Awaited<ReturnType<typeof extensionResources>>): void {
  const allowlist = media.TURBOWARP_EXTENSION_ALLOWLIST_V1 as {id: string; url: string; scriptSha256: string}[]
  if (allowlist.length !== resources.length) throw new Error('Pinned extensions differ from toolkit allowlist')
  for (const resource of resources) {
    const pinned = allowlist.find(item => item.id === resource.id)
    if (!pinned || pinned.url !== resource.url || pinned.scriptSha256 !== resource.sha256) {
      throw new Error('Pinned extension differs from toolkit allowlist: ' + resource.id)
    }
  }
}

async function computeDirtySha256(): Promise<string> {
  const git = (...args: string[]) => execFileSync('git', ['-C', root, ...args], {maxBuffer: 1 << 26})
  const hash = createHash('sha256').update(git('diff', '--binary', 'HEAD'))
  const untracked = git('ls-files', '--others', '--exclude-standard', '-z').toString('utf8').split('\0').filter(Boolean).sort()
  for (const rel of untracked) {
    try {
      const data = await readFile(join(root, rel))
      hash.update(rel + '\0' + data.length + '\0').update(data)
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
    }
  }
  return hash.digest('hex')
}

async function validateOfflineArchive(bytes: Buffer, resources: Awaited<ReturnType<typeof extensionResources>>) {
  const JSZip = createRequire(join(toolkit, 'package.json'))('jszip')
  const zip = await JSZip.loadAsync(bytes)
  const projectFile = zip.file('project.json')
  if (!projectFile) throw new Error('Archive is missing project.json')
  const project = JSON.parse(await projectFile.async('string'))
  const stage = (project.targets ?? []).find((target: {isStage: boolean}) => target.isStage)
  if (!stage) throw new Error('Archive is missing stage target')
  const settings = archiveSettings(stage)
  const profiles: {name: string; settings: unknown}[] = Object.values(PROFILES)
  const profile = profiles.find(candidate => JSON.stringify(candidate.settings) === JSON.stringify(settings))
  if (!profile || profile.name === 'scratch') {
    throw new Error('Offline player requires a current TurboWarp profile archive')
  }
  const problems = turboWarpExtensionProblems(project)
  if (problems.length) throw new Error('Invalid TurboWarp extension metadata: ' + problems.join('; '))
  const allowed = new Map(resources.map(resource => [resource.id, resource.url]))
  for (const [id, url] of Object.entries(project.extensionURLs ?? {})) {
    if (allowed.get(id) !== url) throw new Error('Unpinned extension URL: ' + id)
  }
  for (const entry of usedExtensions(project)) {
    if (project.extensionURLs?.[entry.id] !== entry.url) throw new Error('Missing pinned extension URL: ' + entry.id)
  }
  await checkArchiveZipEntries(zip, project)
  const missingRecordings = findMissingRecordings(project)
  return {profile, settings, missingRecordings}
}

// stream base64 archive parts so node never allocates one full base64 string or json parse of the archive
async function writeStagedHtml(dest: string, page: string, bytes: Buffer, tailScripts: string) {
  const file = await open(dest, 'wx')
  const hash = createHash('sha256')
  let length = 0
  let partCount = 0
  async function append(text: string) {
    const data = Buffer.from(text)
    await file.writeFile(data)
    hash.update(data)
    length += data.length
  }
  try {
    const split = page.split('<!--archive-->')
    if (split.length !== 2) throw new Error('Invalid offline page template')
    const [before, after] = split
    await append(before)
    for (let offset = 0; offset < bytes.length; offset += OFFLINE_PART_BYTES) {
      const data = bytes.subarray(offset, offset + OFFLINE_PART_BYTES).toString('base64')
      await append('<script type="application/octet-stream" data-msis3-part>' + data + '</script>')
      partCount++
    }
    await append(tailScripts + after)
  } finally {
    await file.close()
  }
  return {sha256: hash.digest('hex'), bytes: length, partCount}
}

export async function exportPlayer(options: ExportPlayerOptions): Promise<ExportPlayerResult> {
  if (!options.artifact || !options.out || !options.out.endsWith('.html')) {
    throw new Error('Use --artifact PATH --out NEW.html [--dev-incomplete-audio] [--certified-sha256 HEX64]')
  }
  const out = resolve(options.out), receiptPath = out + '.receipt.json'
  await access(dirname(out))
  await assertAbsent(out)
  await assertAbsent(receiptPath)

  const artifact = resolve(options.artifact)
  const bytes = await readFile(artifact)
  const archiveSha = sha(bytes)
  if (options.certifiedSha256 !== undefined) {
    if (!HEX_SHA256.test(options.certifiedSha256)) throw new Error('--certified-sha256 must be 64 lowercase hex digits')
    if (archiveSha !== options.certifiedSha256) throw new Error('Archive digest differs from --certified-sha256')
  }

  const resources = await extensionResources()
  checkExtensionAllowlist(resources)
  const {profile, settings, missingRecordings} = await validateOfflineArchive(bytes, resources)

  const isDev = Boolean(options.devIncompleteAudio)
  if (missingRecordings.length > 0 && !isDev) {
    throw new Error(
      `Refusing archive with missing recordings (${missingRecordings.join(', ')}); pass --dev-incomplete-audio for an explicitly named dev build`,
    )
  }
  if (isDev && missingRecordings.length === 0) {
    throw new Error('--dev-incomplete-audio requires an archive with missing recordings')
  }
  if (isDev && !basename(out).includes(DEV_INCOMPLETE_TAG)) {
    throw new Error(`Development export with missing recordings must include "${DEV_INCOMPLETE_TAG}" in its output filename`)
  }

  const title = isDev ? OFFLINE_TITLE + DEV_INCOMPLETE_SUFFIX : OFFLINE_TITLE
  const label = isDev ? 'MSIS3' + DEV_INCOMPLETE_SUFFIX : 'MSIS3'
  const archive = {id: 'embedded', label, profile: profile.name, sha256: archiveSha, audioSampleRate: null}
  const payload = {
    archive,
    size: bytes.length,
    extensions: resources.map(({id, sha256: digest, bytes: ext}) => ({id, sha256: digest, bytes: ext.toString('base64')})),
  }
  const payloadJson = escapeJsonForScript(JSON.stringify(payload))
  const attributionSpec = await buildOfflineAttribution()
  scanPrivateLeaks('offline attribution', attributionSpec.text)
  const attributionJson = escapeJsonForScript(JSON.stringify(attributionSpec.text))
  const bundle = await offlineBundle()
  const tailScripts =
    `<script id="msis3-payload" type="application/json">${payloadJson}</script>` +
    `<script id="msis3-attribution" type="application/json">${attributionJson}</script>` +
    `<script>${bundle.script}</script>`
  const page = playerPage(title, '<!--archive-->').replace(
    '<meta charset="utf-8">',
    `<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${OFFLINE_CSP}">`,
  )

  const head = execFileSync('git', ['-C', root, 'rev-parse', 'HEAD'], {encoding: 'utf8'}).trim()
  const dirtySha256 = await computeDirtySha256()
  const sourceFiles = await Promise.all(
    bundle.inputs.map(async path => ({path, sha256: sha(await readFile(resolve(root, path)))})),
  )
  const runtimePath = createRequire(join(toolkit, 'package.json')).resolve('@turbowarp/scaffolding')
  const runtimeSha256 = sha(await readFile(runtimePath))

  const stageDir = await mkdtemp(join(dirname(out), '.msis3-export-player-'))
  const unwatch = clearOnStop(stageDir)
  try {
    const stageHtml = join(stageDir, basename(out))
    const stageReceipt = stageHtml + '.receipt.json'
    const written = await writeStagedHtml(stageHtml, page, bytes, tailScripts)
    const receipt = {
      format: OFFLINE_FORMAT,
      artifact: basename(artifact),
      archiveSha256: archiveSha,
      certified: options.certifiedSha256 !== undefined,
      profile: profile.name,
      development: isDev,
      missingRecordings,
      settings,
      source: {
        head,
        dirtySha256,
        files: sourceFiles,
        exporterSha256: sha(await readFile(new URL(import.meta.url))),
        pageSha256: sha(await readFile(join(root, 'tools/play/player-page.mjs'))),
        bundleSha256: sha(await readFile(join(root, 'tools/play/offline-bundle.ts'))),
        creditsSha256: attributionSpec.creditsSha256,
        runtimeLicenseSha256: attributionSpec.runtimeLicenseSha256,
      },
      toolkit: await toolkitIdentity(),
      runtime: {path: RUNTIME_PACKAGE_PATH, sha256: runtimeSha256},
      extensions: resources.map(({id, url, sha256: digest, bytes: ext}) => ({id, url, sha256: digest, bytes: ext.length})),
      contents: {
        csp: OFFLINE_CSP,
        title,
        archiveBytes: bytes.length,
        archiveSha256: archiveSha,
        partBytes: OFFLINE_PART_BYTES,
        partCount: written.partCount,
        payloadBytes: Buffer.byteLength(payloadJson),
        payloadSha256: sha(payloadJson),
        attributionBytes: Buffer.byteLength(attributionJson),
        attributionSha256: sha(attributionJson),
        playerScriptBytes: Buffer.byteLength(bundle.script),
        playerScriptSha256: sha(bundle.script),
      },
      html: {path: basename(out), sha256: written.sha256, bytes: written.bytes},
    }
    const receiptText = JSON.stringify(receipt, null, 2) + '\n'
    scanPrivateLeaks('offline receipt', receiptText)
    await writeFile(stageReceipt, receiptText, {flag: 'wx'})
    await verifyOfflineExport(stageHtml, {
      expectedArchiveSha256: archiveSha,
      allowDevelopment: isDev,
      bundle,
      extensions: resources,
    })

    // publish atomically via link so an existing good export can never be overwritten or half-written
    await link(stageHtml, out)
    try {
      await link(stageReceipt, receiptPath)
    } catch (error) {
      await unlink(out).catch(() => {})
      throw error
    }
    return {out, receipt: receiptPath, archiveSha256: archiveSha, htmlSha256: written.sha256, development: isDev, missingRecordings}
  } finally {
    unwatch()
    await rm(stageDir, {recursive: true, force: true}).catch(() => {})
  }
}

function parseCliArgs(argv: string[]): ExportPlayerOptions {
  const args: Record<string, string> = {}
  let devIncompleteAudio = false
  for (let i = 0; i < argv.length; i += 2) {
    if (argv[i] === '--dev-incomplete-audio' && !devIncompleteAudio) {
      devIncompleteAudio = true
      i--
      continue
    }
    const name = argv[i]?.slice(2), value = argv[i + 1]
    if (!argv[i]?.startsWith('--') || !['artifact', 'out', 'certified-sha256'].includes(name) ||
        !value || value.startsWith('--') || Object.hasOwn(args, name)) {
      throw new Error('Use --artifact PATH --out NEW.html [--dev-incomplete-audio] [--certified-sha256 HEX64]')
    }
    args[name] = value
  }
  return {
    artifact: args.artifact,
    out: args.out,
    devIncompleteAudio,
    certifiedSha256: args['certified-sha256'],
  }
}

const isMain = Boolean(
  process.argv[1] && existsSync(process.argv[1]) &&
  realpathSync(resolve(process.argv[1])) === realpathSync(fileURLToPath(import.meta.url)),
)
if (isMain) {
  const result = await exportPlayer(parseCliArgs(process.argv.slice(2)))
  console.log(JSON.stringify(result))
}
