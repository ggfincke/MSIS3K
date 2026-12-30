// tools/export/export-hfr.ts
// stage the web player separately from its immutable campaign archive

import '../verify/entry.ts'
import {existsSync, realpathSync} from 'node:fs'
import {access, lstat, mkdir, mkdtemp, readdir, readFile, rename, rm, writeFile} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {basename, dirname, extname, join, relative, resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {isDeepStrictEqual, parseArgs} from 'node:util'
import {root, toolkit, sha, media} from '../core/toolkit.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {extensionResources, turboWarpExtensionProblems, usedExtensions} from '../core/turbowarp-extensions.mjs'
import {PROFILES} from '../core/engine.mjs'
import {stages, zones as campaignZones} from '../../web/maps.ts'
import {zoneOfSprite} from '../../web/art-owners.ts'
import {
  DEV_INCOMPLETE_SUFFIX,
  DEV_INCOMPLETE_TAG,
  checkArchiveZipEntries,
  clearOnStop,
  findMissingRecordings,
  receiptFields,
  scanPrivateLeaks,
} from '../play/offline-bundle.ts'

export interface ExportHfrOptions {
  artifact: string
  out: string
  devIncompleteAudio?: boolean
  certifiedSha256?: string
}

export interface ExportedFileInfo {
  sha256: string
  bytes: number
  contentType: string
}

export interface ExportHfrResult {
  out: string
  archive: string
  bytes: number
  assets: number
  targets: number
  files: number
  development: boolean
  missingRecordings: string[]
}

const HEX_SHA256 = /^[0-9a-f]{64}$/
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
const PNG_IEND = Buffer.from([0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82])
const CONTENT_TYPES: Readonly<Record<string, string>> = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.png': 'image/png',
  '.txt': 'text/plain; charset=utf-8',
  '.sb3': 'application/octet-stream',
  '.ts': 'text/plain; charset=utf-8',
  '.jsonc': 'application/json; charset=utf-8',
  '.md': 'text/markdown; charset=utf-8',
}
const TEXT_EXTENSIONS = new Set(['.html', '.js', '.css', '.txt', '.ts', '.jsonc', '.md'])
const REQUIRED_STAGE_VARS = [
  's3k_zone_index', 's3k_zone_pick', 's3k_zone_act', 's3k_act', 's3k_character',
  's3k_ddz_entry', 's3k_ddz_active', 'hfr_tick', 'hfr_web_menu', 'hfr_hud', 'hfr_allow_boost',
] as const

async function assertAbsent(path: string): Promise<void> {
  try {
    await lstat(path)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return
    throw error
  }
  throw new Error('Refusing existing output: ' + path)
}

function assertValidPng(name: string, data: Buffer): void {
  if (data.length < PNG_SIGNATURE.length + PNG_IEND.length ||
      !data.subarray(0, PNG_SIGNATURE.length).equals(PNG_SIGNATURE) ||
      !data.subarray(data.length - PNG_IEND.length).equals(PNG_IEND)) {
    throw new Error('Invalid PNG image for exported asset: ' + name)
  }
}

function contentTypeFor(name: string): string {
  const type = CONTENT_TYPES[extname(name)]
  if (!type) throw new Error('Unsupported exported file type: ' + name)
  return type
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

// the player fills in a zone's art late, so nothing may show it before the zone runs or depend on what an image looks like
function checkZoneArt(project: any): void {
  const senses = /^(sensing_(touching|coloris|of$|distanceto)|looks_size$)/
  const own = /^(looks_show|looks_costumenumbername|control_create_clone_of)$/
  const zones = new Set<number>()
  for (const target of project.targets) {
    const zone = zoneOfSprite(target)
    zones.add(zone)
    for (const block of Object.values<any>(target.blocks ?? {})) {
      if (!block || Array.isArray(block)) continue
      const clones = block.fields?.CLONE_OPTION?.[0] ?? '_myself_'
      if (senses.test(block.opcode) || (zone && own.test(block.opcode)) || clones !== '_myself_') {
        throw new Error(target.name + ' uses ' + block.opcode + ', which late zone art would change.')
      }
    }
    if (zone && target.visible) throw new Error(target.name + ' starts on screen before its zone art is in.')
  }
  if (zones.size !== campaignZones.length + 1) {
    throw new Error('Expected art for ' + campaignZones.length + ' zones & shared art.')
  }
}

async function stagePreview(name: string, id: string, preview: number) {
  try {
    return await readFile(join(root, 'web/art', name + '.png'))
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
    return readFile(join(root, 'zones', id, 'assets', 'menu', 'act' + preview + '.png'))
  }
}

async function archiveProject(bytes: Buffer) {
  const JSZip = createRequire(join(toolkit, 'package.json'))('jszip')
  const zip = await JSZip.loadAsync(bytes)
  const projectFile = zip.file('project.json')
  if (!projectFile) throw new Error('Archive is missing project.json')
  const project = JSON.parse(await projectFile.async('string'))
  return {zip, project}
}

async function checkArchive(
  bytes: Buffer,
  resources: Awaited<ReturnType<typeof extensionResources>>,
) {
  const {zip, project} = await archiveProject(bytes)
  const stage = (project.targets ?? []).find((target: any) => target.isStage)
  if (!stage) throw new Error('Archive is missing stage target')
  const settings = archiveSettings(stage)
  if (JSON.stringify(settings) !== JSON.stringify(PROFILES.turbowarpHfr.settings)) {
    throw new Error('Expected the 16:9 HFR profile')
  }
  checkZoneArt(project)
  const names = new Set(Object.values(stage.variables ?? {}).map((pair: any) => pair[0]))
  for (const name of REQUIRED_STAGE_VARS) {
    if (!names.has(name)) throw new Error('Rebuild the HFR campaign. Missing ' + name)
  }
  const hud = project.targets.find((target: any) => target.name === 'SA3 HUD')
  if (!hud?.costumes.some((frame: any) => frame.name === 'minimal-labels')) {
    throw new Error('Rebuild the HFR campaign with the minimal HUD before exporting.')
  }
  const problems = turboWarpExtensionProblems(project)
  if (problems.length) throw new Error('Invalid TurboWarp extension metadata: ' + problems.join('; '))
  const allow = new Map(resources.map(resource => [resource.id, resource.url]))
  for (const [id, url] of Object.entries(project.extensionURLs ?? {})) {
    if (allow.get(id) !== url) throw new Error('Unknown extension URL for ' + id)
  }
  for (const extension of usedExtensions(project)) {
    if (project.extensionURLs?.[extension.id] !== extension.url) throw new Error('Missing extension ' + extension.id)
  }
  const checked = await checkArchiveZipEntries(zip, project)
  const missingRecordings = findMissingRecordings(project, {requireFullCampaign: true})
  const images = await menuImages(zip, project)
  return {images, settings, assets: checked.size, targets: project.targets.length, missingRecordings}
}

async function menuImages(zip: any, project: any) {
  const costumes = new Map<string, string>()
  for (const target of project.targets) {
    if (target.name !== 'S3K Menu' && target.name !== 'sonic' && target.name !== 'characters') continue
    for (const mediaItem of target.costumes ?? []) {
      costumes.set(mediaItem.name, mediaItem.md5ext ?? mediaItem.assetId + '.' + mediaItem.dataFormat)
    }
  }
  const source = join(root, 'web')
  const choices = stages.filter(stageItem => stageItem.selectable)
  const images = new Map<string, Buffer>()
  const portraits = [
    'hydro-polish-victory-right-4', 'hydro-polish-victory-right-1',
    'tails-victory-right-1', 'knuckles-victory-right-0',
  ]
  const picks: [string, string][] = portraits.map((pose, index) => ['character-' + index, pose])
  picks.push(['title-1', 'hydro-title-sonic-1'])
  for (const {zone, stage: stageNum, shown, id, preview} of choices) {
    const {prefix} = campaignZones[zone - 1]
    // the first zone's menu art keeps its plain names
    picks.push(['card-' + stageNum, (zone === 1 ? '' : prefix + ':') + 'hydro-title-card-' + shown])
    const name = 'act-' + stageNum
    const shot = await stagePreview(name, id, preview)
    assertValidPng(name, shot)
    images.set(name, shot)
  }
  const loopPng = await readFile(join(source, 'art', 'loop.png'))
  assertValidPng('loop', loopPng)
  images.set('loop', loopPng)
  for (const [name, pose] of picks) {
    const ref = costumes.get(pose)
    const entry = ref?.endsWith('.png') && zip.file(ref)
    if (!entry) throw new Error('Missing menu art ' + pose)
    const png: Buffer = await entry.async('nodebuffer')
    assertValidPng(name, png)
    images.set(name, png)
  }
  return images
}

async function buildCreditsText(): Promise<string> {
  const license = await readFile(join(toolkit, 'node_modules/@turbowarp/scaffolding/LICENSE'), 'utf8')
  const credits = await readFile(join(root, 'CREDITS.md'), 'utf8')
  return [
    'MSIS3&K • HFR Edition', 'https://github.com/ggfincke/MSIS3K',
    'Optional music import • Sonic 3 A.I.R. remastered soundtrack by SpinnRG. Supplied locally by the player.',
    'Menu navigation inspired by Sonic 3 A.I.R. • https://github.com/Eukaryot/sonic3air',
    'TurboWarp Scaffolding • MPL-2.0 • https://github.com/TurboWarp/scaffolding',
    'Gamepad by GarboMuffin (MIT AND MPL-2.0), including arpruss gamepad work (MIT).',
    'Local Storage by infernostars and GarboMuffin (MIT AND MPL-2.0).',
    'Clipping & Blending by Vadik1 (MIT), with the MSIS3 flipped-scissor correction.',
    'Extension sources at https://extensions.turbowarp.org/ and reference/turbowarp-extensions in MSIS3.',
    credits.replace(/^#+ /gm, '').replaceAll('**', '').replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1 ($2)'),
    license,
  ].join('\n\n')
}

function replaceOnce(text: string, target: string, replacement: string, label: string): string {
  const index = text.indexOf(target)
  if (index < 0 || text.indexOf(target, index + target.length) >= 0) {
    throw new Error('Expected one occurrence of ' + label + ' while rewriting exported web player')
  }
  return text.slice(0, index) + replacement + text.slice(index + target.length)
}

interface BundleParams {
  archive: string
  archiveBytes: number
  archiveHash: string
  artUrls: Record<string, string>
  extUrls: Record<string, string>
  creditsUrl: string
  resources: Awaited<ReturnType<typeof extensionResources>>
  isDev: boolean
}

// bundle web/player.ts with subfolder-safe, content-hashed relative urls for art, credits, extensions, and archive
async function bundlePlayer(params: BundleParams) {
  const {build} = createRequire(join(toolkit, 'package.json'))('esbuild')
  const source = join(root, 'web')
  const menusPath = realpathSync(join(source, 'menus.ts'))
  const pagesPath = realpathSync(join(source, 'pages.ts'))
  const extPath = realpathSync(join(root, 'tools/core/turbowarp-extensions.mjs'))
  const rewrites = {menus: 0, pages: 0, extensions: 0}

  const rewritePlugin = {
    name: 'msis3-hfr-hashed-urls',
    setup(pluginBuild: any) {
      pluginBuild.onLoad({filter: /(?:menus\.ts|pages\.ts|turbowarp-extensions\.mjs)$/}, async (args: {path: string}) => {
        const canonical = realpathSync(args.path)
        if (canonical === menusPath) {
          let contents = await readFile(canonical, 'utf8')
          contents = replaceOnce(contents, "image.src = './art/'+name+'.png'", 'image.src = __HFR_ART__[name]', 'menus.ts art()')
          rewrites.menus++
          contents = replaceOnce(contents, "source = './art/act-'+act+'.png'", "source = __HFR_ART__['act-'+act]", 'menus.ts patch()')
          rewrites.menus++
          return {contents, loader: 'ts'}
        }
        if (canonical === pagesPath) {
          let contents = await readFile(canonical, 'utf8')
          contents = replaceOnce(contents, "fetch('./credits.txt')", 'fetch(__HFR_CREDITS__)', 'pages.ts credits fetch')
          rewrites.pages++
          return {contents, loader: 'ts'}
        }
        if (canonical === extPath) {
          let contents = await readFile(canonical, 'utf8')
          for (const resource of params.resources) {
            contents = replaceOnce(
              contents,
              `route: '${resource.route}'`,
              `route: '${params.extUrls[resource.id]}'`,
              'turbowarp-extensions.mjs ' + resource.id,
            )
            rewrites.extensions++
          }
          return {contents, loader: 'js'}
        }
        return null
      })
    },
  }

  const built = await build({
    entryPoints: [join(source, 'player.ts')],
    bundle: true,
    write: false,
    format: 'iife',
    platform: 'browser',
    target: 'es2022',
    nodePaths: [join(toolkit, 'node_modules')],
    external: ['node:*'],
    loader: {'.png': 'dataurl', '.svg': 'dataurl', '.ttf': 'dataurl'},
    legalComments: 'inline',
    logLevel: 'silent',
    outfile: 'player.js',
    minify: true,
    plugins: [rewritePlugin],
    define: {
      __CAMPAIGN__: JSON.stringify({path: './' + params.archive, size: params.archiveBytes, sha256: params.archiveHash}),
      __HFR_ART__: JSON.stringify(params.artUrls),
      __HFR_CREDITS__: JSON.stringify(params.creditsUrl),
    },
  })
  if (rewrites.menus !== 2 || rewrites.pages !== 1 || rewrites.extensions !== params.resources.length) {
    throw new Error('Failed to rewrite all exported web asset references to hashed relative URLs')
  }

  let jsFile: {name: string; contents: Buffer} | null = null
  let cssFile: {name: string; contents: Buffer} | null = null
  for (const file of built.outputFiles as {path: string; contents: Uint8Array; text: string}[]) {
    const ext = file.path.endsWith('.css') ? 'css' : 'js'
    const contents = Buffer.from(file.contents)
    const name = 'player-' + sha(contents).slice(0, 16) + '.' + ext
    if (ext === 'js') {
      if (/["']\/(?:extensions|archives)\//.test(file.text) || file.text.includes('./credits.txt')) {
        throw new Error('Bundled web player retains root-anchored or unhashed asset URL')
      }
      jsFile = {name, contents}
    } else {
      cssFile = {name, contents}
    }
  }
  if (!jsFile || !cssFile) throw new Error('Expected both player JS and CSS bundle outputs')

  let page = await readFile(join(source, 'index.html'), 'utf8')
  page = replaceOnce(
    page,
    '<link rel="icon" href="./art/title-1.png">',
    `<link rel="icon" type="image/png" href="${params.artUrls['title-1']}">`,
    'index.html icon',
  )
  page = replaceOnce(page, 'href="./player.css"', `href="./${cssFile.name}"`, 'index.html stylesheet')
  page = replaceOnce(page, 'src="./player.js"', `src="./${jsFile.name}"`, 'index.html script')
  if (params.isDev) {
    page = replaceOnce(
      page,
      '<title>MSIS3 • HFR Edition</title>',
      `<title>MSIS3 • HFR Edition${DEV_INCOMPLETE_SUFFIX}</title>`,
      'index.html title',
    )
  }
  if (/\b(?:href|src)="\//.test(page) || page.includes('./player.js') || page.includes('./player.css') || page.includes('./art/title-1.png')) {
    throw new Error('Exported index.html retains root-anchored or unhashed URL')
  }
  return {jsFile, cssFile, page}
}

// verify the staged folder holds only files recorded in receipt.files + receipt.json, with no links or stray files
async function verifyStagedTree(stageDir: string, expectedFiles: Record<string, ExportedFileInfo>): Promise<void> {
  const actual = new Set<string>()
  async function walk(dir: string): Promise<void> {
    for (const entry of await readdir(dir, {withFileTypes: true})) {
      const full = join(dir, entry.name)
      const stat = await lstat(full)
      if (stat.isDirectory()) {
        await walk(full)
      } else if (stat.isFile()) {
        actual.add(relative(stageDir, full).replaceAll('\\', '/'))
      } else {
        throw new Error('Unexpected link or special file in staged export: ' + entry.name)
      }
    }
  }
  await walk(stageDir)
  const expected = new Set([...Object.keys(expectedFiles), 'receipt.json'])
  for (const name of actual) {
    if (!expected.has(name)) throw new Error('Unexpected file in staged export: ' + name)
  }
  for (const name of expected) {
    if (!actual.has(name)) throw new Error('Missing file in staged export: ' + name)
  }
}

const hostingFiles = ['worker.ts', 'wrangler.jsonc', 'play.ts', 'README.md']
const exporterHash = async () => sha(await readFile(new URL(import.meta.url)))

// finish with the archive and project graph before bundling the player or hashing the staged files
async function verifyArchiveArt(
  path: string, receipt: {archiveBytes: number; archiveSha256: string; assets: number; targets: number},
  art: Record<string, string>, check: (name: string, bytes: Buffer) => void,
) {
  const bytes = await readFile(path)
  if (bytes.length !== receipt.archiveBytes || sha(bytes) !== receipt.archiveSha256) throw Error('Changed exported archive')
  const {zip, project} = await archiveProject(bytes)
  // checkArchiveZipEntries allows exactly one non-asset entry, project.json
  if (!Array.isArray(project?.targets) || project.targets.length !== receipt.targets ||
      Object.keys(zip.files).length !== receipt.assets + 1) throw Error('Changed HFR archive inventory')
  const urls: Record<string, string> = {}
  for (const [key, image] of await menuImages(zip, project)) {
    const name = 'public/art/' + key + '-' + sha(image).slice(0, 16) + '.png'
    if (art[key] !== name) throw Error('Invalid HFR artwork: ' + key)
    check(name, image)
    urls[key] = './' + name.slice('public/'.length)
  }
  return urls
}

// rebuild the shell using the checkout's previews and the exported archive's actual menu costumes
export async function verifyHfrSources(dir: string, resources: BundleParams['resources']) {
  const text = await readFile(join(dir, 'receipt.json'), 'utf8')
  scanPrivateLeaks('receipt.json', text)
  const receipt = JSON.parse(text)
  if (!receiptFields(receipt, ['format', 'exporterSha256', 'archive', 'archiveSha256', 'archiveBytes',
    'certified', 'development', 'missingRecordings', 'settings', 'assets', 'targets', 'publicAssets', 'files']) ||
      typeof receipt.certified !== 'boolean' || !receipt.files ||
      !receiptFields(receipt.publicAssets, ['entry', 'script', 'style', 'credits', 'extensions', 'art']) ||
      !receipt.publicAssets.art || !receipt.publicAssets.extensions) throw Error('Invalid HFR receipt')
  const {publicAssets, files, archive, archiveBytes, archiveSha256} = receipt
  if (receipt.development === true) throw Error('Refusing development player export')
  if (receipt.format !== 'msis3-hfr-web-v1' || receipt.development !== false ||
      !isDeepStrictEqual(receipt.missingRecordings, []) || typeof archiveSha256 !== 'string' || !HEX_SHA256.test(archiveSha256) ||
      archive !== 'archives/' + archiveSha256 + '.sb3' ||
      !Number.isSafeInteger(archiveBytes) || archiveBytes <= 0 ||
      !isDeepStrictEqual(receipt.settings, PROFILES.turbowarpHfr.settings) ||
      receipt.exporterSha256 !== await exporterHash() ||
      !isDeepStrictEqual(files[archive], {sha256: archiveSha256, bytes: archiveBytes, contentType: contentTypeFor(archive)})) {
    throw Error('Stale HFR exporter, settings or archive size')
  }
  const expected = new Set<string>()
  function check(name: string, bytes: Buffer | string) {
    if (!isDeepStrictEqual(files[name], {sha256: sha(bytes), bytes: Buffer.byteLength(bytes), contentType: contentTypeFor(name)})) {
      throw Error('Stale web export: ' + name)
    }
    expected.add(name)
  }
  const artUrls = await verifyArchiveArt(join(dir, archive), receipt, publicAssets.art, check)
  const extUrls: Record<string, string> = {}
  for (const resource of resources) {
    const name = 'public/extensions/' + basename(resource.route, '.js') + '-' + resource.sha256.slice(0, 16) + '.js'
    if (publicAssets.extensions[resource.id] !== name) throw Error('Changed player extension ' + resource.id)
    check(name, resource.bytes)
    extUrls[resource.id] = './' + name.slice('public/'.length)
  }
  const credits = await buildCreditsText()
  const creditsFile = 'credits-' + sha(credits).slice(0, 16) + '.txt'
  check('public/' + creditsFile, credits)
  const {jsFile, cssFile, page} = await bundlePlayer({
    archive, archiveBytes, archiveHash: archiveSha256, artUrls, extUrls, creditsUrl: './' + creditsFile,
    resources, isDev: false,
  })
  check('public/' + jsFile.name, jsFile.contents)
  check('public/' + cssFile.name, cssFile.contents)
  check('public/index.html', page)
  for (const name of hostingFiles) check(name, await readFile(join(root, 'web/hosting', name)))
  check('PLAYER.md', await readFile(join(root, 'tools/export/export-hfr.README.md')))
  if (publicAssets.entry !== 'public/index.html' || publicAssets.script !== 'public/' + jsFile.name ||
      publicAssets.style !== 'public/' + cssFile.name || publicAssets.credits !== 'public/' + creditsFile ||
      Object.keys(publicAssets.art).length !== Object.keys(artUrls).length ||
      Object.keys(publicAssets.extensions).length !== resources.length || Object.keys(files).length !== expected.size + 1) {
    throw Error('Unexpected HFR web inventory')
  }
  for (const name of expected) {
    if (sha(await readFile(join(dir, name))) !== files[name].sha256) throw Error('Changed web export: ' + name)
  }
  return archiveSha256 as string
}

export async function exportHfr(options: ExportHfrOptions): Promise<ExportHfrResult> {
  if (!options.artifact || !options.out) {
    throw new Error('Use --artifact CAMPAIGN.sb3 --out NEW_DIRECTORY [--dev-incomplete-audio] [--certified-sha256 HEX64]')
  }
  const out = resolve(options.out)
  await access(dirname(out))
  await assertAbsent(out)

  const resources = await extensionResources()
  checkExtensionAllowlist(resources)
  const bytes = await readFile(resolve(options.artifact))
  const archiveHash = sha(bytes)
  if (options.certifiedSha256 !== undefined) {
    if (!HEX_SHA256.test(options.certifiedSha256)) throw new Error('--certified-sha256 must be 64 lowercase hex digits')
    if (archiveHash !== options.certifiedSha256) throw new Error('Archive digest differs from --certified-sha256')
  }

  const {images, settings, assets, targets, missingRecordings} = await checkArchive(bytes, resources)
  const isDev = Boolean(options.devIncompleteAudio)
  if (missingRecordings.length > 0 && !isDev) {
    throw new Error(
      `Refusing campaign archive with missing recordings (${missingRecordings.join(', ')}); pass --dev-incomplete-audio for an explicitly named dev build`,
    )
  }
  if (isDev && missingRecordings.length === 0) {
    throw new Error('--dev-incomplete-audio requires an archive with missing recordings')
  }
  if (isDev && !basename(out).includes(DEV_INCOMPLETE_TAG)) {
    throw new Error(`Development export with missing recordings must include "${DEV_INCOMPLETE_TAG}" in its output folder name`)
  }

  const archive = 'archives/' + archiveHash + '.sb3'
  const stageDir = await mkdtemp(join(dirname(out), '.msis3-export-hfr-'))
  const unwatch = clearOnStop(stageDir)
  let published = false
  try {
    const web = join(stageDir, 'public')
    for (const dir of [web, join(web, 'art'), join(web, 'extensions'), join(stageDir, 'archives')]) {
      await mkdir(dir)
    }
    const files: Record<string, ExportedFileInfo> = {}
    async function save(name: string, data: Buffer | string): Promise<void> {
      const contentType = contentTypeFor(name)
      if (TEXT_EXTENSIONS.has(extname(name))) {
        scanPrivateLeaks(name, typeof data === 'string' ? data : data.toString('utf8'))
      }
      await writeFile(join(stageDir, name), data, {flag: 'wx'})
      files[name] = {sha256: sha(data), bytes: Buffer.byteLength(data), contentType}
    }

    await save(archive, bytes)

    const artUrls: Record<string, string> = {}
    const publicArt: Record<string, string> = {}
    for (const [name, data] of images) {
      const hashed = name + '-' + sha(data).slice(0, 16) + '.png'
      const rel = 'public/art/' + hashed
      await save(rel, data)
      artUrls[name] = './art/' + hashed
      publicArt[name] = rel
    }

    const extUrls: Record<string, string> = {}
    const publicExtensions: Record<string, string> = {}
    for (const resource of resources) {
      const stem = basename(resource.route, '.js')
      const hashed = stem + '-' + resource.sha256.slice(0, 16) + '.js'
      const rel = 'public/extensions/' + hashed
      await save(rel, resource.bytes)
      extUrls[resource.id] = './extensions/' + hashed
      publicExtensions[resource.id] = rel
    }

    const creditsText = await buildCreditsText()
    const creditsFile = 'credits-' + sha(creditsText).slice(0, 16) + '.txt'
    const creditsRel = 'public/' + creditsFile
    await save(creditsRel, creditsText)

    const bundled = await bundlePlayer({
      archive,
      archiveBytes: bytes.length,
      archiveHash,
      artUrls,
      extUrls,
      creditsUrl: './' + creditsFile,
      resources,
      isDev,
    })
    await save('public/' + bundled.jsFile.name, bundled.jsFile.contents)
    await save('public/' + bundled.cssFile.name, bundled.cssFile.contents)
    await save('public/index.html', bundled.page)

    const hosting = join(root, 'web/hosting')
    for (const name of hostingFiles) {
      await save(name, await readFile(join(hosting, name)))
    }
    await save('PLAYER.md', await readFile(join(root, 'tools/export/export-hfr.README.md')))

    const receipt = {
      format: 'msis3-hfr-web-v1',
      exporterSha256: await exporterHash(),
      archive,
      archiveSha256: archiveHash,
      archiveBytes: bytes.length,
      certified: options.certifiedSha256 !== undefined,
      development: isDev,
      missingRecordings,
      settings,
      assets,
      targets,
      publicAssets: {
        entry: 'public/index.html',
        script: 'public/' + bundled.jsFile.name,
        style: 'public/' + bundled.cssFile.name,
        credits: creditsRel,
        extensions: publicExtensions,
        art: publicArt,
      },
      files,
    }
    const receiptText = JSON.stringify(receipt, null, 2) + '\n'
    scanPrivateLeaks('receipt.json', receiptText)
    await writeFile(join(stageDir, 'receipt.json'), receiptText, {flag: 'wx'})
    await verifyStagedTree(stageDir, files)

    // ensure target is still absent before moving the fully verified stage directory into place
    await assertAbsent(out)
    await rename(stageDir, out)
    published = true

    return {
      out,
      archive,
      bytes: bytes.length,
      assets,
      targets,
      files: Object.keys(files).length,
      development: isDev,
      missingRecordings,
    }
  } finally {
    unwatch()
    if (!published) await rm(stageDir, {recursive: true, force: true}).catch(() => {})
  }
}

const isMain = Boolean(
  process.argv[1] && existsSync(process.argv[1]) &&
  realpathSync(resolve(process.argv[1])) === realpathSync(fileURLToPath(import.meta.url)),
)
if (isMain) {
  const {values} = parseArgs({
    strict: true,
    allowPositionals: false,
    options: {
      artifact: {type: 'string'},
      out: {type: 'string'},
      'dev-incomplete-audio': {type: 'boolean', default: false},
      'certified-sha256': {type: 'string'},
    },
  })
  const result = await exportHfr({
    artifact: values.artifact ?? '',
    out: values.out ?? '',
    devIncompleteAudio: values['dev-incomplete-audio'],
    certifiedSha256: values['certified-sha256'],
  })
  console.log(JSON.stringify(result))
}
