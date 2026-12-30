// tools/verify/entry.ts
// admit supported heavy commands before loading the toolkit and share a checked allocation with children

import {existsSync, lstatSync, readFileSync, realpathSync} from 'node:fs'
import {join, relative, resolve} from 'node:path'
import {isMainThread} from 'node:worker_threads'
import {spawnSync} from 'node:child_process'

const root = resolve(import.meta.dirname, '../..')
const heavy = new Set([
  'build/build.mjs', 'build/size.mjs', 'certify/certify.mjs', 'gate/gate.mjs', 'capacity/capacity.ts',
  'capacity/web-load.ts', 'replay/observe.mjs', 'replay/observe-worker.mjs', 'replay/web-parity.ts',
  'replay/count-blocks.mjs', 'replay/site-time.mjs', 'replay/reach-check.mjs', 'release/verify-hydrocity-save.ts',
  'release/release-hydrocity.ts', 'export/export-hfr.ts', 'export/export-player.ts',
  'compact/pack-sk.ts', 'compact/pack-compact.ts', 'compact/compact-scratch-upload.ts', 'verify/player.ts', 'verify/scratch.ts',
])

// verify coordinator scope and cgroup resource limits without rejecting an expired deadline yet
export function allocationScope() {
  // macOS has no cgroups to read, so its jobs carry a scope name & a deadline from tools/verify/coordinator.py
  if (process.platform === 'darwin') return process.env.MSIS3_SCOPE === 'macos'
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

export function allocated(options?: {allowExpired?: boolean}) {
  if (!allocationScope()) return false
  if (options?.allowExpired) {
    const raw = process.env.MSIS3_DEADLINE_MS?.trim() ?? ''
    const deadline = /^\d+$/.test(raw) ? Number(raw) : NaN
    if (Number.isSafeInteger(deadline) && deadline > 0) return true
  } else if (Number(process.env.MSIS3_DEADLINE_MS) > Date.now()) return true
  throw Error(process.platform === 'darwin' ? 'MSIS3 workload ran out of time' : 'MSIS3 workload limits unavailable')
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
  delete process.env.MSIS3_VERIFIED_POLICY
  process.env.MSIS3_NODE = process.execPath
  exec(['uv','run','--no-project','--offline','--no-cache','--python','3.14','python','-B',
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

export function admit(gpu: boolean, options?: {allowExpired?: boolean}) {
  if (allocated(options)) return
  process.env.MSIS3_GPU = gpu ? '1' : '0'
  enqueue([process.execPath,...process.execArgv,...process.argv.slice(1)])
}

const descriptor = join(root,'assets.lock.json')

function inspectAssets(selected?: string, full = false) {
  const flags = selected ? ['--zone',selected] : []
  if (full) flags.push('--full')
  let result
  try {
    result = spawnSync('uv',['run','--no-project','--offline','--no-cache','--python','3.14','python','-B',
      join(root,'tools/assets/library.py'),'preflight',...flags],{stdio:'inherit', cwd:root})
  } finally {
    stopIfSpent(selected, 'asset preflight')
  }
  if (result.error) throw result.error
  if (result.status !== 0) process.exit(result.status ?? 1)
}

// read the descriptor alone, which is cheap enough to do before requesting a workload
export function checkDescriptor(selected?: string): unknown {
  if (!existsSync(descriptor)) {
    console.error('Missing asset descriptor. Restore assets.lock.json from the reviewed source tree.')
    stopIfSpent(selected, 'missing asset descriptor')
    process.exit(2)
  }
  try {
    return JSON.parse(readFileSync(descriptor,'utf8'))?.manifest
  } catch {
    console.error('Unreadable asset descriptor. Restore assets.lock.json from the reviewed source tree.')
    stopIfSpent(selected, 'unreadable asset descriptor')
    process.exit(2)
  }
}

function incompleteCheckout(manifest: unknown) {
  return !manifest || !existsSync(join(root,'assets/minimal-hud.json'))
}

// local.ts follows this with admission and a scoped preflight for &K compact builds
export function checkAvailable(selected?: string) {
  const manifest = checkDescriptor(selected)
  if (SK_SCOPES.includes(selected ?? '')) {
    if (allocated({allowExpired:true})) stopIfSpent(selected, 'asset preflight not started')
    return
  }
  if (selected === 'compact' || incompleteCheckout(manifest)) inspectAssets(selected)
}

// only a campaign verification covers a nested standalone build
export function coversScope(verified: string | undefined, requested: string) {
  if (!verified) return false
  if (verified === requested) return true
  const allowed = (verified === 'scratch-sk' ? SK_RUNTIME : verified).split(',')
  const zones = ['angel-island','carnival-night','hydrocity','icecap','launch-base','marble-garden']
  return requested.split(',').every(zone => allowed.includes(zone) || allowed.includes('multi') && zones.includes(zone))
}

export const SK_RUNTIME = 'mushroom-hill,flying-battery,sandopolis,lava-reef,hidden-palace,sky-sanctuary,death-egg,doomsday'
export const SK_PROTOTYPE = 'mushroom-hill,flying-battery,sky-sanctuary'
const SK_SCOPES = [SK_RUNTIME, SK_PROTOTYPE, 'scratch-sk']
const skZones = new Set(SK_RUNTIME.split(','))

// web-parity's quick and all sets include &K, as do the two direct launch base exits
function includesSkTapes(set?: string, raw?: string) {
  const tapes = raw?.split(',').map(id => id.trim()).filter(Boolean) ?? []
  return set === 'quick' || set === 'all' || !tapes.length || tapes.some(id =>
    skZones.has(id.split('/')[0]) || id === 'multi/lbz2-ending-into-mhz1' || id === 'multi/lbz2-glide-into-mhz1-knuckles')
}

// a late &K failure is a spent budget, not a verdict on the assets. other scopes keep their own exits
function stopIfSpent(selected: string | undefined, reason: string) {
  const deadline = Number(process.env.MSIS3_DEADLINE_MS)
  if (!SK_SCOPES.includes(selected ?? '') || !(deadline > 0 && deadline <= Date.now())) return
  console.error('MSIS3 workload ran out of time: ' + reason)
  process.exit(124)
}

export function skBuildScope(args: string[]) {
  if (args.includes('--prototype')) return SK_PROTOTYPE
  return args.includes('--compile-source') || args.includes('--extract') ? SK_RUNTIME : 'scratch-sk'
}

export function campaignOption(args: string[]) {
  const campaigns = args.flatMap((arg, i) => arg === '--campaign' ? [args[i+1] ?? '']
    : arg.startsWith('--campaign=') ? [arg.slice('--campaign='.length)] : [])
  if (campaigns.length>1) throw Error('Specify --campaign at most once')
  return campaigns[0]
}

export function scratchScope(args: string[]) {
  if (campaignOption(args) === 'sk') return args.includes('--prototype') ? SK_PROTOTYPE : 'scratch-sk'
  const selected = args.flatMap((arg, i) => arg === '--case' ? [args[i+1] ?? '']
    : arg.startsWith('--case=') ? [arg.slice(7)] : [])
    .flatMap(value => value.split(',')).map(value => value.trim()).filter(Boolean)
  return !selected.length || selected.some(id => id === 'all' || id.startsWith('compact-')) ? 'compact' : 'hydrocity'
}

export function candidateRoot(base = root, directory: string | null = process.env.MSIS3_ASSET_CANDIDATE ?? null) {
  if (lstatSync(join(base,'candidate.json'),{throwIfNoEntry:false})) return base
  if (!directory) return null
  // python's abspath preserves exactly two leading slashes for the physical path check
  const path = resolve(base,directory)
  return directory.startsWith('//') && !directory.startsWith('///') ? '/' + path : path
}

// share a preflight only under the same asset selection and development flags as the python child
function assetPolicy(full: boolean) {
  const candidate = full ? null : candidateRoot()
  return JSON.stringify([candidate,!!candidate && process.env.MSIS3_SK_INCOMPLETE_AUDIO==='1',
    !full && !candidate && process.env.MSIS3_LOCAL_EDITS==='1'])
}

export function preflight(selected?: string, full = false) {
  if (!existsSync(descriptor)) checkDescriptor(selected)
  if (!allocated({allowExpired: SK_SCOPES.includes(selected ?? '')})) throw Error('Asset verification requires an MSIS3 workload')
  stopIfSpent(selected, 'asset preflight not started')
  const scope = selected ?? 'multi'
  const policy = assetPolicy(full)
  if (!full && process.env.MSIS3_VERIFIED_ROOT === root &&
      process.env.MSIS3_VERIFIED_POLICY === policy &&
      coversScope(process.env.MSIS3_VERIFIED_ZONE, scope)) return
  inspectAssets(selected, full)
  process.env.MSIS3_VERIFIED_ROOT = root
  process.env.MSIS3_VERIFIED_ZONE = scope
  process.env.MSIS3_VERIFIED_POLICY = policy
}

function guard(tool: string) {
  const args = process.argv.slice(2)
  // tools/gate/gate.mjs hands --campaign directly to runSkGate, which owns admission with batch context
  if (tool === 'gate/gate.mjs' && args.some(arg => arg === '--campaign' || arg.startsWith('--campaign='))) return
  const campaign = campaignOption(args)
  const value = (key: string) => args.includes(key) ? args[args.indexOf(key)+1] : args.find(arg=>arg.startsWith(key+'='))?.slice(key.length+1)
  if (args.includes('--help') && ['capacity/capacity.ts','replay/web-parity.ts'].includes(tool)) return
  // a catalog listing reads no assets, whichever scratch campaign it names
  const listing = args.filter((arg, i) => !arg.startsWith('--campaign=') && arg !== '--campaign' &&
    args[i-1] !== '--campaign' && arg !== '--prototype')
  if (listing.length === 1 && listing[0] === '--list' && ['verify/player.ts','verify/scratch.ts'].includes(tool)) return
  const input = ['build/build.mjs','gate/gate.mjs','certify/certify.mjs','release/release-hydrocity.ts']
  const zones = value('--zones')?.split(',').map(item => item.trim()).filter(Boolean).join(',')
  const scoped = ['verify/player.ts','verify/scratch.ts'].includes(tool) && campaign==='sk' ||
    tool==='replay/observe.mjs' && value('--sk-route')!==undefined ||
    tool==='replay/web-parity.ts' && (value('--set')==='sk' || campaign==='sk')
  const selected = tool === 'compact/pack-sk.ts' ? skBuildScope(args)
    : tool.startsWith('compact/') ? 'compact'
    : tool === 'verify/scratch.ts' ? scratchScope(args)
    : tool === 'capacity/web-load.ts' ? SK_RUNTIME
    : scoped ? SK_RUNTIME
    : tool === 'gate/gate.mjs' ? zones
    : value('--zone') ?? (input.includes(tool) ? 'hydrocity' : undefined)
  const sk = SK_SCOPES.includes(selected ?? '')
  const defer = sk || selected?.split(',').some(zone => skZones.has(zone)) ||
    tool === 'replay/web-parity.ts' && includesSkTapes(value('--set'), value('--tapes'))
  let manifest: unknown
  if (defer) manifest = checkDescriptor(selected)
  else checkAvailable(selected)
  const gpu = tool === 'replay/web-parity.ts' ? value('--gl') === 'gl-egl'
    : tool === 'gate/gate.mjs' ? !args.includes('--freeze') && process.env.OBSERVE_GL_BACKEND === 'gl-egl'
    : tool === 'capacity/capacity.ts' ? ['measure','hfr'].includes(args[0]) && !args.includes('--swiftshader')
    : tool.startsWith('replay/observe') ? process.env.OBSERVE_GL_BACKEND === 'gl-egl'
    : (tool === 'replay/site-time.mjs' || ['verify/player.ts','verify/scratch.ts'].includes(tool) && value('--gl') !== 'swiftshader') ||
      tool === 'capacity/web-load.ts' && args.includes('--headed')
  admit(gpu,{allowExpired:sk})
  // existing exports and mixed tape sets only need inspection for an incomplete checkout
  const required = scoped || input.includes(tool) || tool === 'verify/scratch.ts' || tool === 'compact/pack-sk.ts' ||
    selected === 'compact' || defer && incompleteCheckout(manifest)
  if (!required) return stopIfSpent(selected, 'workload not started')
  // * a release & a frozen baseline come from the pinned assets alone, whatever MSIS3_LOCAL_EDITS says
  const pinned = tool === 'release/release-hydrocity.ts' || tool === 'gate/gate.mjs' && value('--freeze') !== undefined
  // compact development builds can use incomplete candidates. direct acceptance runs need complete inputs
  if (scoped && tool.startsWith('verify/')) delete process.env.MSIS3_SK_INCOMPLETE_AUDIO
  preflight(selected, pinned)
}

if (isMainThread && process.argv[1] && existsSync(process.argv[1])) {
  const tool = relative(join(root,'tools'), realpathSync(process.argv[1]))
  if (heavy.has(tool)) guard(tool)
}
