// tools/verify/local.ts
// check compact media before loading the generator or the genuine-record tests

import {homedir} from 'node:os'
import {join} from 'node:path'
import {enqueue,preflight} from './entry.ts'

const [mode,...args] = process.argv.slice(2)
if (!['compact','private'].includes(mode)) throw Error('Choose compact or private')
const toolkit = process.env.SA3_TOOLKIT ?? join(homedir(),'Projects/Tools/agentic-scratch')
preflight('compact')
enqueue(mode === 'compact'
  ? ['uv','run','--locked','--offline','--project',toolkit,'python','-B','-m','scratch_edition.verification',...args]
  : [process.execPath,'--test','--test-timeout=240000','tools/compact/compact-records.test.ts',
    'tools/certify/certification-integration.test.ts',...args])
