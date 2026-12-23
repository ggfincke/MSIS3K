// tools/verify/check-preview.ts
// verify offline diagnostics and refusal before any toolkit or coordinator work

import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {readFileSync} from 'node:fs'

const env = {...process.env, SA3_TOOLKIT: '/unavailable-toolkit', UV_OFFLINE: '1'}
const status = spawnSync('uv', ['run','--no-project','python','-B','tools/assets/library.py',
  'status','--zone','hydrocity','--json'], {encoding: 'utf8', env, maxBuffer: 8 * 1024 * 1024})
assert.equal(status.status, 0, status.stderr)
const report = JSON.parse(status.stdout)
assert.equal(report.toolkitPresent, false)
assert.deepEqual(report.quarantined, [])
assert.ok(report.withheld.includes('engine/compose.py'))
assert.ok(report.missingDependencies.includes('reference/turbowarp-extensions/gamepad.js'))
assert.deepEqual(Object.keys(report.issues).sort(), ['audio','characters','shared','zones/hydrocity'])
for (const [key, errors] of Object.entries(report.issues)) {
  const paths = readFileSync('tools/assets/paths/'+key.replace('/','-')+'.txt','utf8').trim().split('\n')
  assert.deepEqual(Object.keys(errors as object), paths)
  assert.ok(Object.values(errors as object).every(reason => reason === 'missing'))
}
const build = spawnSync(process.execPath, ['tools/build/build.mjs','--zone','hydrocity'],
  {encoding:'utf8', env, timeout:30000})
assert.equal(build.status, 2, build.stderr)
assert.match(build.stdout, /zones\/hydrocity.*missing/)
console.log('Source-only diagnostics and early refusal passed.')
