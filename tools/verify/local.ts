// tools/verify/local.ts
// run private tests and compact packaging inside a single bounded allocation

import {homedir} from 'node:os'
import {join, resolve} from 'node:path'
import {existsSync} from 'node:fs'
import {admit, checkAvailable, exec, preflight, skBuildScope} from './entry.ts'

function parseCompactCampaign(rawArgs: string[]): {campaign: 's3' | 'sk', forwarded: string[]} {
  let campaign: string | null = null
  const forwarded: string[] = []
  for (let i = 0; i < rawArgs.length; i++) {
    const arg = rawArgs[i]
    if (arg === '--campaign') {
      if (i + 1 >= rawArgs.length) throw Error('Missing value for --campaign (expected s3 or sk)')
      if (campaign !== null) throw Error('Specify --campaign at most once')
      campaign = rawArgs[++i]
    } else if (arg.startsWith('--campaign=')) {
      if (campaign !== null) throw Error('Specify --campaign at most once')
      campaign = arg.slice('--campaign='.length)
    } else {
      forwarded.push(arg)
    }
  }
  const chosen = campaign ?? 's3'
  if (chosen !== 's3' && chosen !== 'sk') throw Error(`Unknown compact campaign ${chosen} (expected s3 or sk)`)
  if (chosen !== 'sk' && forwarded.includes('--prototype')) throw Error('--prototype requires --campaign sk')
  return {campaign: chosen, forwarded}
}

const [mode, ...args] = process.argv.slice(2)
if (!['compact', 'private', 'test'].includes(mode)) throw Error('Choose compact, private or test')
const toolkit = process.env.SA3_TOOLKIT ?? join(homedir(), 'Projects/Tools/agentic-scratch')
const root = resolve(import.meta.dirname, '../..')

if (mode === 'compact') {
  const {campaign, forwarded} = parseCompactCampaign(args)
  const scope = campaign === 'sk' ? skBuildScope(forwarded) : 'compact'
  const moduleName = campaign === 'sk' ? 'scratch_edition.sk.verification' : 'scratch_edition.verification'
  checkAvailable(scope)
  admit(false)
  preflight(scope)
  if (campaign === 'sk') {
    process.env.PYTHONPATH = join(toolkit, 'python')
    process.env.PYTHONNOUSERSITE = '1'
    exec(['uv','run','--no-project','--offline','--no-cache','--python','3.14','python','-B','-m',moduleName,...forwarded])
  }
  exec(['uv', 'run', '--locked', '--offline', '--project', toolkit, 'python', '-B', '-m', moduleName, ...forwarded])
}

checkAvailable('compact')
admit(false)
if (mode === 'private') {
  for (const name of ['hydrocity', 'icecap']) {
    const key = 'MSIS3_REAL_' + name.toUpperCase()
    const path = process.env[key] ?? join(root, 'zones', name)
    if (!existsSync(join(path, 'evidence/latest-certification.json'))) {
      throw Error('Missing certification for ' + name + (name === 'icecap' ? ' (requires --continuation)' : ''))
    }
    process.env[key] = path
  }
  preflight('compact')
}
const suites = mode === 'private'
  ? ['tools/compact/compact-records.test.ts', 'tools/certify/certification-integration.test.ts']
  : ['tools/*/*.test.ts', 'web/*.test.ts', 'web/hosting/*.test.ts']
exec([process.execPath, '--test', '--test-concurrency=1', '--test-timeout=240000', ...args, ...suites])
