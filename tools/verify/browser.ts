// tools/verify/browser.ts
// keep a kernel lease for the lifetime of each browser across the replay and capacity launchers

import {closeSync, constants, openSync} from 'node:fs'
import {spawnSync} from 'node:child_process'
import {allocated} from './entry.ts'

type Options = {args?: string[], [key: string]: unknown}

export function reserveBrowser(options: Options) {
  if (!allocated()) throw Error('Browser launch outside MSIS3 allocation')
  if (process.platform === 'darwin') throw Error('Replays and browser checks need Linux. Run them in the hosted gate')
  const path = '/run/user/' + process.getuid!() + '/msis3/browser.lock'
  const fd = openSync(path, constants.O_NOFOLLOW | constants.O_CREAT | constants.O_RDWR, 0o600)
  try {
    const lock = spawnSync('flock', ['-n','3'], {stdio:['ignore','ignore','pipe',fd]})
    if (lock.status !== 0) throw Error('MSIS3 browser already running or browser lease unavailable')
    if (!options.args?.includes('--use-angle=swiftshader')) {
      const gpu = spawnSync('nvidia-smi', ['--query-gpu=memory.free','--format=csv,noheader,nounits'],
        {encoding:'utf8',timeout:5000})
      if (gpu.status !== 0 || !gpu.stdout.trim().split('\n').every(line => Number(line) >= 6144)) {
        throw Error('GPU browser requires 6 GiB free and working NVIDIA telemetry')
      }
    }
    return () => closeSync(fd)
  } catch (error) {
    closeSync(fd)
    throw error
  }
}

async function launch(start: () => Promise<any>, options: Options, event: string) {
  const release = reserveBrowser(options)
  try {
    const browser = await start()
    browser.once(event, release)
    return browser
  } catch (error) {
    release()
    throw error
  }
}

export const launchBrowser = (chromium: any, options: Options) =>
  launch(() => chromium.launch(options), options, 'disconnected')
export const launchServer = (chromium: any, options: Options) =>
  launch(() => chromium.launchServer(options), options, 'close')

// reject silent swiftshader fallback before starting a real player or stock vm case
export async function checkRenderer(page:any, mode:string) {
  const renderer = await page.evaluate(() => {
    const gl = document.createElement('canvas').getContext('webgl')
    const ext = gl?.getExtension('WEBGL_debug_renderer_info')
    if (!gl || !ext) throw Error('Missing WebGL renderer identity')
    const description = String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL))
    gl.getExtension('WEBGL_lose_context')?.loseContext()
    return description
  })
  const software = /swiftshader|llvmpipe|software rasterizer|softpipe/i.test(renderer)
  if (!renderer || (mode==='swiftshader' ? !/swiftshader/i.test(renderer) : software)) {
    throw Error('Unexpected '+mode+' renderer: '+renderer)
  }
  console.error('MSIS3 WebGL renderer',renderer)
}
