// tools/export/export-player.ts
// export one local archive with the native player and pinned resources as a standalone html file

import '../verify/entry.ts'
import {readFile, writeFile, access} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {execFileSync} from 'node:child_process'
import {resolve, join} from 'node:path'
import {root, toolkit, sha, toolkitIdentity} from '../core/toolkit.mjs'
import {extensionResources, usedExtensions} from '../core/turbowarp-extensions.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {PROFILES} from '../core/engine.mjs'
import {playerPage} from '../play/player-page.mjs'

const args: Record<string, string> = {}
for (let i = 2; i < process.argv.length; i += 2) {
  const name = process.argv[i]?.slice(2), value = process.argv[i+1]
  if (!process.argv[i]?.startsWith('--') || !['artifact','out'].includes(name) || !value || value.startsWith('--') || Object.hasOwn(args,name)) throw new Error('Use --artifact PATH --out NEW.html')
  args[name] = value
}
if (!args.artifact || !args.out || !args.out.endsWith('.html')) throw new Error('Use --artifact PATH --out NEW.html')
const out = resolve(args.out), receiptPath = out+'.receipt.json'
for (const path of [out, receiptPath]) {
  try { await access(path) } catch (error) { if (error.code === 'ENOENT') continue; throw error }
  throw new Error('Refusing existing output: '+path)
}
const require = createRequire(join(toolkit,'package.json'))
const {build} = require('esbuild'), JSZip = require('jszip')
const artifact = resolve(args.artifact), bytes = await readFile(artifact)
const zip = await JSZip.loadAsync(bytes)
const project = JSON.parse(await zip.file('project.json').async('string'))
const settings = archiveSettings(project.targets.find(target => target.isStage))
const profile = Object.values(PROFILES).find(profile => JSON.stringify(profile.settings) === JSON.stringify(settings))
if (!profile || profile.name === 'scratch') throw new Error('Offline player requires a current TurboWarp profile archive')
const resources = await extensionResources()
const allowed = new Map(resources.map(resource => [resource.id,resource.url]))
for (const [id,url] of Object.entries(project.extensionURLs ?? {})) if (allowed.get(id) !== url) throw new Error('Unpinned extension URL: '+id)
for (const entry of usedExtensions(project)) if (project.extensionURLs?.[entry.id] !== entry.url) throw new Error('Missing pinned extension URL: '+entry.id)
const archive = {id:'embedded',label:'MSIS3',profile:profile.name,sha256:sha(bytes),audioSampleRate:null}
const payload = {archive,bytes:bytes.toString('base64'),extensions:resources.map(({id,sha256,bytes}) => ({id,sha256,bytes:bytes.toString('base64')}))}
const bundle = await build({entryPoints:[join(root,'tools/play/player-browser.mjs')],bundle:true,write:false,format:'iife',platform:'browser',target:'es2022',nodePaths:[join(toolkit,'node_modules')],external:['node:*'],logLevel:'silent',legalComments:'inline',metafile:true})
const git = (...args: string[]) => execFileSync('git',['-C',root,...args],{maxBuffer:1<<26}).toString()
const sourceFiles = await Promise.all(Object.keys(bundle.metafile.inputs).filter(path => !path.includes('node_modules')).sort().map(async path => ({path,sha256:sha(await readFile(resolve(path)))})))
const runtimePath = require.resolve('@turbowarp/scaffolding')
const runtimeLicense = await readFile(join(toolkit,'node_modules/@turbowarp/scaffolding/LICENSE'),'utf8')
const escape = (text: string) => text.replace(/</g,'\\u003c')
const attribution = `MSIS3&K source: https://github.com/ggfincke/MSIS3K (see CREDITS.md and NOTICE.md for license scope and game assets). TurboWarp scaffolding: https://github.com/TurboWarp/scaffolding (MPL-2.0). Runtime and bundled dependency notices are retained in the script. Gamepad: GarboMuffin (MIT AND MPL-2.0), includes arpruss gamepad work (MIT). Local Storage: infernostars and GarboMuffin (MIT AND MPL-2.0). Clipping & Blending: Vadik1 (MIT), with MSIS3&K's one-line flipped-scissor correction. Upstream extension sources: https://extensions.turbowarp.org/ (local pinned copies live under reference/turbowarp-extensions in restored private build inputs). Bare SB3 files in ordinary TurboWarp fetch the unpatched gallery script; this offline player embeds the corrected pin.\n\n${await readFile(join(root,'CREDITS.md'),'utf8')}\n\n${runtimeLicense}`
const script = `<script id="msis3-payload" type="application/json">${escape(JSON.stringify(payload))}</script><script id="msis3-attribution" type="application/json">${escape(JSON.stringify(attribution))}</script><script>${bundle.outputFiles[0].text.replace(/<\/script/gi,'<\\/script')}</script>`
// block network access, including any accidental runtime fallback, while allowing the vm compiler and pinned blobs
const csp = "default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob:; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; connect-src data: blob:; worker-src blob:; font-src data:; base-uri 'none'; object-src 'none'"
const html = playerPage('Modern Sonic in Sonic 3 & Knuckles',script).replace('<meta charset="utf-8">',`<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${csp}">`)
const receipt = {format:'msis3-offline-player-v1',artifact,archiveSha256:archive.sha256,profile:profile.name,settings,source:{head:git('rev-parse','HEAD').trim(),dirtySha256:sha(git('diff','--binary','HEAD')),files:sourceFiles,exporterSha256:sha(await readFile(new URL(import.meta.url))),pageSha256:sha(await readFile(join(root,'tools/play/player-page.mjs')))},toolkit:await toolkitIdentity(),runtime:{path:runtimePath,sha256:sha(await readFile(runtimePath))},extensions:resources.map(({id,url,sha256,bytes}) => ({id,url,sha256,bytes:bytes.length})),html:{path:out,sha256:sha(html),bytes:Buffer.byteLength(html)}}
await writeFile(out,html,{flag:'wx'})
await writeFile(receiptPath,JSON.stringify(receipt,null,2)+'\n',{flag:'wx'})
console.log(JSON.stringify({out,receipt:receiptPath,archiveSha256:archive.sha256,htmlSha256:receipt.html.sha256}))
