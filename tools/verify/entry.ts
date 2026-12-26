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
  // macOS has no cgroups to read, so its jobs carry a scope name & a deadline from tools/verify/coordinator.py
  if (process.platform === 'darwin') {
    if (process.env.MSIS3_SCOPE !== 'macos') return false
    if (!(Number(process.env.MSIS3_DEADLINE_MS) > Date.now())) throw Error('MSIS3 workload ran out of time')
    return true
  }
  if (!existsSync('/proc/self/cgroup')) return false
  const path = readFileSync('/proc/self/cgroup','utf8').trim().split('::').at(-1)!
  if (!path.endsWith('/msis3.slice/msis3-heavy.scope')) return false
  const group = join('/sys/fs/cgroup',path)
  const limit = (file: string) => readFileSync(join(group, file),'utf8').trim()
  const [quota, period] = limit('cpu.max').split(' ').map(Number)
  const gib = 1024 ** 3
  if (group !== process.env.MSIS3_SCOPE || !(quota > 0 && quota <= 4 * period) ||
      !(Number(process.env.MSIS3_DEADLINE_MS) > Date.now()) ||
      !(Number(limit('memory.high')) <= 24 * gib && Number(limit('memory.max')) <= 32 * gib) ||
      limit('memory.swap.max') !== '0') throw Error('MSIS3 workload limits unavailable')
  return true
}

export function exec(command: string[]): never {
  if (!process.execve) throw Error('Local verification requires the pinned Node on Linux or macOS')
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

// an explicit tier may narrow an existing budget but never reset it
export function limitBudget(seconds: number) {
  const deadline = process.env.MSIS3_DEADLINE_MS
  const current = process.env.MSIS3_BUDGET_SECONDS
  if (current === undefined || Number(current) > seconds && Number(current) <= 1800) {
    process.env.MSIS3_BUDGET_SECONDS = String(seconds)
  }
  if (deadline !== undefined) {
    const budget = Number(process.env.MSIS3_BUDGET_SECONDS)
    process.env.MSIS3_DEADLINE_MS = String(Math.min(Number(deadline), Date.now() + budget * 1000))
  }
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
  if (selected === 'compact' || !manifest || !existsSync(join(root,'assets/minimal-hud.json'))) inspectAssets(selected)
}

// only a campaign verification covers a nested standalone build
export function coversScope(verified: string | undefined, requested: string) {
  if (!verified) return false
  if (verified === requested) return true
  const allowed = verified.split(',')
  const zones = ['angel-island','carnival-night','hydrocity','icecap','launch-base','marble-garden']
  return requested.split(',').every(zone => allowed.includes(zone) || allowed.includes('multi') && zones.includes(zone))
}

export function scratchScope(args: string[]) {
  const selected = args.flatMap((arg, i) => arg === '--case' ? [args[i+1] ?? '']
    : arg.startsWith('--case=') ? [arg.slice(7)] : [])
    .flatMap(value => value.split(',')).map(value => value.trim()).filter(Boolean)
  return !selected.length || selected.some(id => id === 'all' || id.startsWith('compact-')) ? 'compact' : 'hydrocity'
}

export function preflight(selected?: string, full = false) {
  if (!existsSync(descriptor)) return checkAvailable(selected)
  if (!allocated()) throw Error('Asset verification requires an MSIS3 workload')
  const scope = selected ?? 'multi'
  if (!full && process.env.MSIS3_VERIFIED_ROOT === root &&
      coversScope(process.env.MSIS3_VERIFIED_ZONE, scope)) return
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
  const zones = value('--zones')?.split(',').map(item => item.trim()).filter(Boolean).join(',')
  const selected = tool.startsWith('compact/') ? 'compact'
    : tool === 'verify/scratch.ts' ? scratchScope(args)
    : tool === 'gate/gate.mjs' ? zones
    : value('--zone') ?? (input.includes(tool) ? 'hydrocity' : undefined)
  checkAvailable(selected)
  const gpu = tool === 'replay/web-parity.ts' ? value('--gl') === 'gl-egl'
    : tool === 'gate/gate.mjs' ? !args.includes('--freeze') && process.env.OBSERVE_GL_BACKEND === 'gl-egl'
    : tool === 'capacity/capacity.ts' ? ['measure','hfr'].includes(args[0]) && !args.includes('--swiftshader')
    : tool.startsWith('replay/observe') ? process.env.OBSERVE_GL_BACKEND === 'gl-egl'
    : (tool === 'replay/site-time.mjs' || ['verify/player.ts','verify/scratch.ts'].includes(tool) && value('--gl') !== 'swiftshader') ||
      tool === 'capacity/web-load.ts' && args.includes('--headed')
  admit(gpu)
  // * a release & a frozen baseline come from the pinned assets alone, whatever MSIS3_LOCAL_EDITS says
  const pinned = tool === 'release/release-hydrocity.ts' || tool === 'gate/gate.mjs' && value('--freeze') !== undefined
  if (input.includes(tool) || tool === 'verify/scratch.ts' || selected === 'compact') preflight(selected, pinned)
}

if (isMainThread && process.argv[1] && existsSync(process.argv[1])) {
  const tool = relative(join(root,'tools'), realpathSync(process.argv[1]))
  if (heavy.has(tool)) guard(tool)
}
