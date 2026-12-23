// tools/verify/entry.ts
// move direct heavy cli calls into the shared local queue before loading the toolkit

import {existsSync, readFileSync, realpathSync} from 'node:fs'
import {join, relative, resolve} from 'node:path'
import {isMainThread} from 'node:worker_threads'
import {spawnSync} from 'node:child_process'

const root = resolve(import.meta.dirname, '../..')
const heavy = new Set([
  'build/build.mjs', 'certify/certify.mjs', 'gate/gate.mjs', 'capacity/capacity.ts', 'capacity/web-load.ts',
  'replay/observe.mjs', 'replay/observe-worker.mjs', 'replay/web-parity.ts', 'replay/count-blocks.mjs',
  'replay/site-time.mjs', 'replay/reach-check.mjs', 'release/verify-hydrocity-save.ts',
  'export/export-hfr.ts', 'export/export-player.ts', 'compact/pack-compact.ts',
])

export function allocated() {
  if (!process.env.MSIS3_SCOPE || !existsSync('/proc/self/cgroup')) return false
  const path = readFileSync('/proc/self/cgroup','utf8').trim().split('::').at(-1)!
  return path.endsWith('/msis3.slice/msis3-heavy.scope') && join('/sys/fs/cgroup',path) === process.env.MSIS3_SCOPE
}

export function enqueue(command: string[]) {
  if (!process.execve) throw new Error('Local verification requires the pinned Node on Linux')
  process.env.MSIS3_NODE = process.execPath
  const args = ['env','uv','run','--no-project','--offline','--python','3.14','python','-B',
    join(root,'tools/verify/coordinator.py'),'run',...command]
  process.execve('/usr/bin/env', args, process.env as Record<string,string>)
}

// source-only clones get a missing-input report before expensive toolkit imports
export function preflight(selected?: string) {
  if (!existsSync(join(root,'assets.lock.json'))) {
    if (existsSync(join(root,'tools/assets/withheld.txt'))) throw Error('Missing asset descriptor')
    return
  }
  const flags = selected ? ['--zone',selected] : []
  const result = spawnSync('uv',['run','--no-project','--offline','--python','3.14','python','-B',
    join(root,'tools/assets/library.py'),'preflight',...flags],{stdio:'inherit'})
  if (result.error) throw result.error
  if (result.status !== 0) process.exit(result.status ?? 1)
}

if (isMainThread && process.argv[1] && existsSync(process.argv[1])) {
  const tool = relative(join(root,'tools'), realpathSync(process.argv[1]))
  const help = process.argv.includes('--help') && ['capacity/web-load.ts','replay/web-parity.ts'].includes(tool)
  if (heavy.has(tool) && !allocated() && !help) {
    const at = process.argv.indexOf('--zone')
    const zones = process.argv.indexOf('--zones')
    const target = zones < 0 ? undefined : process.argv[zones+1]
    const selection = target?.includes(',') ? undefined : target
    preflight(at >= 0 ? process.argv[at+1] : tool === 'build/build.mjs' ? 'hydrocity' : selection)
    enqueue([process.execPath,...process.execArgv,...process.argv.slice(1)])
  }
}
