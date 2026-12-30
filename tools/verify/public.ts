// tools/verify/public.ts
// keep genuine fixtures out of the public unit suite and flag new tests for review

import {readdirSync} from 'node:fs'
import {spawnSync} from 'node:child_process'
import {resolve} from 'node:path'

const root = resolve(import.meta.dirname,'../..')
const groups = {
  'tools/build':['build-cache','multi-zone'],
  'tools/capacity':['capacity-browser','capacity-inputs'],
  'tools/certify':['verify-final'],
  'tools/compact':['compact-records-synthetic'],
  'tools/gate':['gate-policy','gate-verification','archive-reuse','checkpoints','sk-routes'],
  'tools/replay':['observe-core','web-parity-checkpoint'],
  'tools/verify':['plan'],
  'web':['archive-reader','flow','settings-controls','soundtrack','zone-art'],
  'web/hosting':['worker'],
}
const files = Object.entries(groups).flatMap(([dir,names])=>names.map(name=>dir+'/'+name+'.test.ts'))
const local = ['tools/compact/compact-records.test.ts','tools/certify/certification-integration.test.ts']
for (const dir of ['tools','web']) {
  for (const file of readdirSync(resolve(root,dir),{recursive:true,encoding:'utf8'})) {
    const normalized = file.replaceAll('\\','/')
    if (normalized.endsWith('.test.ts') && ![...files,...local].includes(dir+'/'+normalized))
      throw Error('Classify new test before CI: '+normalized)
  }
}
const result = spawnSync(process.execPath,['--test','--test-concurrency=2','--test-timeout=240000',...files],{cwd:root,stdio:'inherit'})
if (result.error) throw result.error
process.exitCode = result.status ?? 1
