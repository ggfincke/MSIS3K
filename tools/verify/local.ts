// tools/verify/local.ts
// run private tests and compact packaging inside a single bounded allocation

import {homedir} from 'node:os'
import {join, resolve} from 'node:path'
import {existsSync} from 'node:fs'
import {admit, checkAvailable, exec, preflight} from './entry.ts'

const [mode,...args] = process.argv.slice(2)
if (!['compact','private','test'].includes(mode)) throw Error('Choose compact, private or test')
const toolkit = process.env.SA3_TOOLKIT ?? join(homedir(),'Projects/Tools/agentic-scratch')
const root = resolve(import.meta.dirname, '../..')
checkAvailable('compact')
admit(false)
if (mode === 'compact') {
  preflight('compact')
  exec(['uv','run','--locked','--offline','--project',toolkit,'python','-B','-m','scratch_edition.verification',...args])
}
if (mode === 'private') {
  for (const name of ['hydrocity','icecap']) {
    const key = 'MSIS3_REAL_' + name.toUpperCase()
    const path = process.env[key] ?? join(root,'zones',name)
    if (!existsSync(join(path,'evidence/latest-certification.json'))) {
      throw Error('Missing certification for ' + name + (name === 'icecap' ? ' (requires --continuation)' : ''))
    }
    process.env[key] = path
  }
  preflight('compact')
}
const suites = mode === 'private'
  ? ['tools/compact/compact-records.test.ts','tools/certify/certification-integration.test.ts']
  : ['tools/*/*.test.ts','web/*.test.ts','web/hosting/*.test.ts']
exec([process.execPath,'--test','--test-concurrency=1','--test-timeout=240000',...args,...suites])
