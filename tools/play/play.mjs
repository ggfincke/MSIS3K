// tools/play/play.mjs
// serve a zone's release & every archive the last build wrote, w/ an archive picker & read-only development diagnostics, & w/ --dev the recording dev play page

import {createServer} from 'node:http'
import {constants} from 'node:fs'
import {open,readFile,readdir,writeFile,mkdir,realpath} from 'node:fs/promises'
import {createRequire} from 'node:module'
import {resolve,join,basename,dirname,relative,isAbsolute,sep} from 'node:path'
import {root,toolkit,sha} from '../core/toolkit.mjs'
import {extensionResources} from '../core/turbowarp-extensions.mjs'
import {pointerId,readPointer} from '../core/archives.mjs'
import {playerPage} from './player-page.mjs'
import {normalizeTape} from '../replay/tape.mjs'

const require = createRequire(join(toolkit,'package.json'))
const {build} = require('esbuild')
// --dev, a bare flag, also serves the dev play page (tools/play/dev-browser.mjs) at /dev
const args = {}
const allowed = new Set(['zone','artifact','port','audio-rate'])
let dev = false
for (let i = 2; i < process.argv.length; i += 2) {
  if (process.argv[i] === '--dev' && !dev) { dev = true; i--; continue }
  const name = process.argv[i]?.slice(2), value = process.argv[i+1]
  if (!process.argv[i]?.startsWith('--') || !allowed.has(name) || value === undefined || value.startsWith('--') || Object.hasOwn(args,name)) throw new Error('Use optional --zone, --artifact, --port and --audio-rate pairs and --dev; --artifact takes a local archive path')
  args[name] = value
}
// a fixed --port keeps the page's origin, and so the options the local storage extension saved there, across restarts
const port = Number(args.port ?? 0)
if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error('--port takes a port number')
// the page's audio context rate in Hz, which web audio supports from 8,000 to 96,000: an archive's pointer or release
// carries its tier's as page.audioSampleRate, else --audio-rate's applies, else the page keeps the device's
const sampleRate = (value,source) => {
  if (value !== undefined && value !== null && !(Number.isInteger(value) && value >= 8000 && value <= 96000)) throw new Error(source+' takes a whole sample rate from 8000 to 96000 Hz')
  return value ?? null
}
const audioRate = sampleRate(args['audio-rate'] === undefined ? undefined : Number(args['audio-rate']),'--audio-rate')
const archiveRate = (receipt,name) => sampleRate(receipt.page?.audioSampleRate,name+' page.audioSampleRate') ?? audioRate
const zoneRoot = join(root,'zones',args.zone ?? 'hydrocity'),evidence = join(zoneRoot,'evidence')
const manifest = JSON.parse(await readFile(join(zoneRoot,'manifest.json'),'utf8'))
const readJson = async path => { try { return JSON.parse(await readFile(path,'utf8')) } catch { return null } }
const PROFILE_LABELS = {'turbowarp':'TurboWarp 60 fps','turbowarp-hfr':'TurboWarp display-rate 16:9','turbowarp-hfr-4x3':'TurboWarp display-rate 4:3','turbowarp-hfr-21x9':'TurboWarp display-rate 21:9','scratch':'scratch.mit.edu'}
const actsLabel = (profile,acts) => profile==='scratch'?' act '+acts.join('+'):', acts '+acts.join('+')
const label = ({profile,acts},note = '') => (PROFILE_LABELS[profile] ?? profile)+note+actsLabel(profile,acts)
const explicit = args.artifact !== undefined
// the release, then every archive the last build pointed at: the turbowarp builds (the gate build first), then scratch's
// a pointer whose archive moved or changed is left out; a bad release stops the server unless --artifact replaces it
// * release.json is local promotion state: a release whose archive is absent (a fresh clone or another checkout) falls
// back to latest-build.json, while a present archive that differs from it still stops the server
const archives = []
const release = await readJson(join(evidence,'release.json'))
const releasePath = release && resolve(root,release.destination)
const releaseBytes = release && await readFile(releasePath).catch(error => {if (error.code === 'ENOENT') return undefined;throw error})
if (release && releaseBytes === undefined) console.error('release.json\'s archive '+release.destination+' is missing; serving latest-build.json first')
// a hand-promoted release must describe one archive throughout; stale hashes mean promotion skipped a field
const releaseProblem = !releaseBytes ? null : sha(releaseBytes) !== release.sha256 ? 'artifact differs from its build receipt'
  : release.hashes && (release.hashes.finalArchive !== release.sha256 || release.hashes.compiled !== release.compiled?.sha256) ? 'release receipt describes more than one archive' : null
if (releaseProblem && !explicit) throw new Error(releaseProblem)
if (releaseBytes && !releaseProblem) {
  const profile = release.profile ?? 'turbowarp',acts = release.acts ?? Object.keys(manifest.acts).map(Number)
  archives.push({id:'release',label:'Release '+release.sha256.slice(0,12)+' · '+label({profile,acts}),profile,acts,sha256:release.sha256,release:true,path:releasePath,bytes:releaseBytes,audioSampleRate:archiveRate(release,'release.json')})
}
const files = await readdir(evidence).catch(error => {
  if (error.code === 'ENOENT') return []
  throw error
})
const pointers = files.filter(name => pointerId(name) !== null).map(name => [pointerId(name),name])
  .sort(([a],[b]) => a.startsWith('scratch')-b.startsWith('scratch') || (a<b?-1:1))
for (const [id,name] of pointers) {
  const read = await readPointer(zoneRoot,id).catch(error => { console.error('skipping '+name+': '+error.message); return null })
  if (!read) continue
  const {pointer,path,bytes} = read
  archives.push({id,label:label(pointer,id==='turbowarp'?' (gate build)':''),profile:pointer.profile,acts:pointer.acts,sha256:pointer.sha256,release:false,path,bytes,audioSampleRate:archiveRate(pointer,name)})
}
// an explicit archive skips the receipt checks and opens by default
if (explicit) {
  const path = resolve(args.artifact),bytes = await readFile(path)
  archives.unshift({id:'artifact',label:'--artifact '+basename(path),profile:null,acts:null,sha256:sha(bytes),release:false,path,bytes,audioSampleRate:audioRate})
}
if (!archives.length) throw new Error('No archive to serve; build first or pass --artifact')
const chosen = archives[0]
const bundle = entry => build({entryPoints:[join(root,entry)],bundle:true,write:false,format:'esm',platform:'browser',target:'es2022',nodePaths:[join(toolkit,'node_modules')],external:['node:*'],logLevel:'silent'})
const bundled = await bundle('tools/play/player-browser.mjs')
// the keyboard hint (#keys) names the first key layout's keys; the page rewrites it to the layout the game picks
const html = playerPage(manifest.name,'<script type="module" src="/player.js"></script>')
// /game.sb3 stays the default archive; the page lists the rest from /archives.json; the vendored extension scripts are served
// at the routes the page's security manager rewrites their urls to
const listing = archives.map(({id,label,profile,acts,sha256,release,audioSampleRate}) => ({id,label,profile,acts,sha256,release,audioSampleRate}))
const escapeHtml = text => String(text).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]))
// the dev play page: the same archive picker over a paced, recordable stepper (tools/play/dev-browser.mjs); its hotkeys
// are the function keys & the backquote, which no key layout reads
const devHtml = `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeHtml(manifest.name)} · MSIS3 dev</title><style>
*{box-sizing:border-box}body{margin:0;height:100dvh;background:#06132f;color:#e7f1fc;font:15px system-ui;display:grid;grid-template-rows:auto auto minmax(0,1fr) auto;gap:8px;padding:12px}
nav{display:flex;flex-wrap:wrap;gap:8px;align-items:center}form{display:contents}#screen{min-height:0;display:grid;place-items:center;background:#020817;overflow:hidden}
#app{pointer-events:none}canvas{image-rendering:crisp-edges;image-rendering:pixelated}
button{font:inherit;border:1px solid #5479a0;background:#144777;color:#fff;padding:6px 12px;cursor:pointer}button:disabled{opacity:.5;cursor:default}
select,input{font:inherit;border:1px solid #5479a0;background:#0b2a4c;color:#fff;padding:5px 8px;max-width:100%}#path{width:28em}#until{width:16em}
button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #f4d53b;outline-offset:2px}#tick{font-variant-numeric:tabular-nums;min-width:7em}small{color:#a4d4f6}
</style><body data-zone="${escapeHtml(args.zone ?? 'hydrocity')}"><nav aria-label="Session"><label for="archive">Archive</label><select id="archive"></select><button id="start" disabled>Start</button><button id="restart">Restart</button><button id="pause">Pause</button><button id="step1">Step 1</button><button id="step10">Step 10</button><label for="rate">Rate</label><select id="rate"></select><b id="tick" role="status">tick 0</b></nav>
<nav aria-label="Recorder"><form id="untilForm"><label for="until">Run until</label><input id="until" placeholder="mode != 'play'" spellcheck="false"><button>Run</button></form><button id="mark">Bookmark</button><input id="note" aria-label="Bookmark note" placeholder="bookmark note"><label for="path">Save to</label><input id="path" spellcheck="false"><button id="save">Save tape</button></nav>
<div id="screen"><div id="app" aria-label="Modern Sonic in Sonic 3 &amp; Knuckles game"></div></div><small><span id="status" role="status">Loading…</span><br>\` pause/resume · F8 step 1 · Shift+F8 step 10 · F2 bookmark (type the note, Enter keeps it) · every other key is the game's and is recorded</small><script type="module" src="/dev.js"></script></body></html>`
const answer = (response,code,text) => response.writeHead(code,{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}).end(text)
// the largest combined campaign tape is under 48 KiB; leave room for longer live recordings
const MAX_SAVE_BYTES = 1024 * 1024
const checkout = await realpath(root)
const refuse = (status, message) => Object.assign(new Error(message), {status})

function contained (path) {
  const from = relative(checkout,path)
  if (from === '..' || from.startsWith('..'+sep) || isAbsolute(from)) throw refuse(400,'Tape path leaves the checkout')
  return path
}
function tapePath (path) {
  if (typeof path !== 'string' || !path.endsWith('.json')) throw refuse(400,'A tape path must name a .json file')
  return contained(resolve(checkout,path))
}
// create each missing directory under its already verified parent, including on concurrent saves
async function saveDirectory (path) {
  try { return contained(await realpath(path)) } catch (error) { if (error.code !== 'ENOENT') throw error }
  const parent = await saveDirectory(dirname(path))
  const child = join(parent,basename(path))
  try { await mkdir(child) } catch (error) { if (error.code !== 'EEXIST') throw error }
  return contained(await realpath(child))
}
function checkRecorderOrigin (request) {
  const host = request.headers.host, port = request.socket.localPort
  const trusted = ['127.0.0.1','localhost'].some(name => host === name+':'+port || (port === 80 && host === name))
  if (!trusted) throw refuse(403,'Recorder requires the local player host')
  if (request.headers.origin !== undefined && request.headers.origin !== new URL('http://'+host).origin) throw refuse(403,'Recorder requires the player origin')
  // a no-cors GET from another site carries no origin, so its fetch metadata refuses it before any file is read
  const site = request.headers['sec-fetch-site']
  if (site !== undefined && site !== 'same-origin' && site !== 'none') throw refuse(403,'Recorder requires the player origin')
}
async function readTape (path) {
  const file = contained(await realpath(path))
  const handle = await open(file,constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
  try {
    const stats = await handle.stat()
    if (!stats.isFile()) throw refuse(400,'A tape path must name a regular file')
    if (stats.size > MAX_SAVE_BYTES) throw refuse(413,'Tape exceeds the save limit')
    const text = await handle.readFile('utf8')
    normalizeTape(JSON.parse(text))
    return text
  } finally { await handle.close() }
}
async function readSave (request) {
  if (request.headers['content-type']?.split(';',1)[0].trim().toLowerCase() !== 'application/json') throw refuse(403,'Save requires application/json')
  const tooLarge = () => refuse(413,'Recording exceeds the save limit')
  if (Number(request.headers['content-length']) > MAX_SAVE_BYTES) throw tooLarge()
  const chunks = []
  let bytes = 0
  for await (const chunk of request.iterator({destroyOnReturn:false})) {
    bytes += chunk.length
    if (bytes > MAX_SAVE_BYTES) throw tooLarge()
    chunks.push(chunk)
  }
  return JSON.parse(Buffer.concat(chunks,bytes).toString('utf8'))
}
// GET reads a validated tape; POST creates a new one and never replaces an existing file
async function devRoute (request,response,pathname) {
  try {
    checkRecorderOrigin(request)
    if (pathname === '/dev/tape' && request.method === 'GET') {
      const path = tapePath(new URL(request.url,'http://localhost').searchParams.get('path'))
      const text = await readTape(path)
      response.writeHead(200,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}).end(text)
      return
    }
    if (pathname === '/dev/save' && request.method === 'POST') {
      const {path,tape} = await readSave(request)
      const full = tapePath(path)
      normalizeTape(tape)
      const dir = await saveDirectory(dirname(full))
      await writeFile(join(dir,basename(full)),JSON.stringify(tape,null,2)+'\n',{flag:'wx'})
      answer(response,200,relative(checkout,full))
      return
    }
    answer(response,404,'No such recorder route')
  } catch (error) {
    if (error.status === 413) response.setHeader('Connection','close')
    if (error.status) answer(response,error.status,error.message)
    else if (error.code === 'ENOENT') answer(response,404,'Tape path not found')
    else if (error.code === 'EEXIST') answer(response,409,'Refusing to overwrite an existing tape')
    else if (error.code) answer(response,500,'Tape file operation failed')
    else answer(response,400,'Invalid recording')
  }
}
const resources = new Map([['/',[html,'text/html; charset=utf-8']],['/player.js',[bundled.outputFiles[0].contents,'text/javascript; charset=utf-8']],['/archives.json',[JSON.stringify(listing),'application/json; charset=utf-8']],['/game.sb3',[chosen.bytes,'application/octet-stream']],
  ...archives.map(archive => ['/archives/'+archive.id+'.sb3',[archive.bytes,'application/octet-stream']]),...(await extensionResources()).map(({route,bytes}) => [route,[bytes,'text/javascript; charset=utf-8']]),
  ...(dev ? [['/dev',[devHtml,'text/html; charset=utf-8']],['/dev.js',[(await bundle('tools/play/dev-browser.mjs')).outputFiles[0].contents,'text/javascript; charset=utf-8']]] : [])])
// a request target that URL cannot parse (such as //[) answers 400 rather than throwing out of the handler and the server
const server = createServer((request,response) => {
  let pathname
  try { pathname = new URL(request.url,'http://localhost').pathname } catch { response.writeHead(400,{'X-Content-Type-Options':'nosniff'}).end(); return }
  if (dev && pathname.startsWith('/dev/')) {void devRoute(request,response,pathname);return}
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.writeHead(405,{Allow:'GET, HEAD','X-Content-Type-Options':'nosniff'}).end()
    return
  }
  const resource = resources.get(pathname)
  if (!resource) {response.writeHead(404,{'X-Content-Type-Options':'nosniff'}).end();return}
  response.writeHead(200,{'Content-Type':resource[1],'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
  if (request.method === 'HEAD') response.end()
  else response.end(resource[0])
})
await new Promise(done => server.listen(port,'127.0.0.1',done))
console.log(JSON.stringify({url:`http://127.0.0.1:${server.address().port}/`,...(dev ? {dev:`http://127.0.0.1:${server.address().port}/dev`} : {}),artifact:chosen.path,sha256:chosen.sha256,archives:archives.map(({id,path}) => ({id,path}))}))
// stop only the http server and sockets this process opened
let closing = false
const close = () => {
  if (closing) return
  closing = true
  server.close(() => { process.exitCode ??= 0 })
  server.closeIdleConnections?.()
  server.closeAllConnections?.()
}
process.once('SIGINT',close)
process.once('SIGTERM',close)
