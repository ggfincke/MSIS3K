// tools/verify/entry.ts
// admit supported heavy commands before loading the toolkit and share a checked allocation with children

import {existsSync, readFileSync, realpathSync} from 'node:fs'
import {join, relative, resolve} from 'node:path'
import {isMainThread} from 'node:worker_threads'
import {spawnSync} from 'node:child_process'

const root = resolve(import.meta.dirname, '../..')
const heavy = new Set([
  'build/build.mjs', 'build/size.mjs', 'certify/certify.mjs', 'gate/gate.mjs', 'capacity/capacity.ts',
  'capacity/web-load.ts', 'replay/observe.mjs', 'replay/observe-worker.mjs', 'replay/web-parity.ts',
  'replay/count-blocks.mjs', 'replay/site-time.mjs', 'replay/reach-check.mjs', 'release/verify-hydrocity-save.ts',
  'release/release-hydrocity.ts', 'export/export-hfr.ts', 'export/export-player.ts',
  'compact/pack-compact.ts', 'compact/compact-scratch-upload.ts', 'verify/player.ts', 'verify/scratch.ts',
])

export function allocated() {
  if (!existsSync('/proc/self/cgroup')) return false
  const path = readFileSync('/proc/self/cgroup','utf8').trim().split('::').at(-1)!
  if (!path.endsWith('/msis3.slice/msis3-heavy.scope')) return false
  const group = join('/sys/fs/cgroup',path)
  const limit = (file: string) => readFileSync(join(group, file),'utf8').trim()
  const [quota, period] = limit('cpu.max').split(' ').map(Number)
  const gib = 1024 ** 3
  if (group !== process.env.MSIS3_SCOPE || !(quota > 0 && quota <= 4 * period) ||
      !(Number(limit('memory.high')) <= 24 * gib && Number(limit('memory.max')) <= 32 * gib) ||
      limit('memory.swap.max') !== '0') throw Error('MSIS3 workload limits unavailable')
  return true
}

export function exec(command: string[]): never {
  if (!process.execve) throw Error('Local verification requires the pinned Node on Linux')
  process.execve('/usr/bin/env', ['env', ...command], process.env as Record<string,string>)
  throw Error('Unable to start ' + command[0])
}

export function enqueue(command: string[]): never {
  if (allocated()) exec(command)
  delete process.env.MSIS3_VERIFIED_ROOT
  delete process.env.MSIS3_VERIFIED_ZONE
  process.env.MSIS3_NODE = process.execPath
  exec(['uv','run','--no-project','--offline','--python','3.14','python','-B',
    join(root,'tools/verify/coordinator.py'),'run',...command])
}

export function admit(gpu: boolean) {
  if (allocated()) return
  process.env.MSIS3_GPU = gpu ? '1' : '0'
  enqueue([process.execPath,...process.execArgv,...process.argv.slice(1)])
}

const descriptor = join(root,'assets.lock.json')

function inspectAssets(selected?: string, full = false) {
  const flags = selected ? ['--zone',selected] : []
  if (full) flags.push('--full')
  const result = spawnSync('uv',['run','--no-project','--offline','--python','3.14','python','-B',
    join(root,'tools/assets/library.py'),'preflight',...flags],{stdio:'inherit', cwd:root})
  if (result.error) throw result.error
  if (result.status !== 0) process.exit(result.status ?? 1)
}

// reject an incomplete public checkout before requesting a workload or importing the toolkit
export function checkAvailable(selected?: string) {
  if (!existsSync(descriptor)) {
    console.error('Missing asset descriptor. Restore assets.lock.json from the reviewed source tree.')
    process.exit(2)
  }
  let manifest: unknown
  try {
    manifest = JSON.parse(readFileSync(descriptor,'utf8'))?.manifest
  } catch {
    console.error('Unreadable asset descriptor. Restore assets.lock.json from the reviewed source tree.')
    process.exit(2)
  }
  if (!manifest || !existsSync(join(root,'assets/minimal-hud.json'))) inspectAssets(selected)
}

export function preflight(selected?: string, full = false) {
  if (!existsSync(descriptor)) return checkAvailable(selected)
  if (!allocated()) throw Error('Asset verification requires an MSIS3 workload')
  const scope = selected ?? 'multi'
  if (!full && process.env.MSIS3_VERIFIED_ROOT === root &&
      [scope, 'multi'].includes(process.env.MSIS3_VERIFIED_ZONE ?? '')) return
  inspectAssets(selected, full)
  process.env.MSIS3_VERIFIED_ROOT = root
  process.env.MSIS3_VERIFIED_ZONE = scope
}

function guard(tool: string) {
  const args = process.argv.slice(2)
  const value = (key: string) => args.includes(key) ? args[args.indexOf(key)+1] : args.find(arg=>arg.startsWith(key+'='))?.slice(key.length+1)
  if (args.includes('--help') && ['capacity/capacity.ts','replay/web-parity.ts'].includes(tool)) return
  if (args.length === 1 && args[0] === '--list' && ['verify/player.ts','verify/scratch.ts'].includes(tool)) return
  const input = ['build/build.mjs','gate/gate.mjs','certify/certify.mjs','release/release-hydrocity.ts']
  const zones = value('--zones')
  const selected = tool === 'gate/gate.mjs' ? (zones?.includes(',') ? undefined : zones)
    : value('--zone') ?? (input.includes(tool) ? 'hydrocity' : undefined)
  checkAvailable(selected)
  const gpu = tool === 'replay/web-parity.ts' ? value('--gl') === 'gl-egl'
    : tool === 'gate/gate.mjs' ? (!args.includes('--freeze') && process.env.OBSERVE_GL_BACKEND === 'gl-egl') ||
      (!args.includes('--build-focused') && (!value('--zones') || value('--zones')!.split(',').includes('icecap')) &&
        (args.includes('--freeze') || !value('--lanes') || value('--lanes')!.split(',').includes('8')))
    : tool === 'capacity/capacity.ts' ? ['measure','hfr'].includes(args[0]) && !args.includes('--swiftshader')
    : tool.startsWith('replay/observe') ? process.env.OBSERVE_GL_BACKEND === 'gl-egl'
    : (tool === 'replay/site-time.mjs' || ['verify/player.ts','verify/scratch.ts'].includes(tool) && value('--gl') !== 'swiftshader') ||
      tool === 'capacity/web-load.ts' && args.includes('--headed') || args.includes('--continuation')
  admit(gpu)
  if (input.includes(tool)) preflight(selected)
}

if (isMainThread && process.argv[1] && existsSync(process.argv[1])) {
  const tool = relative(join(root,'tools'), realpathSync(process.argv[1]))
  if (heavy.has(tool)) guard(tool)
}
