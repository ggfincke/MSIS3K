// tools/verify/check-preview.ts
// verify offline diagnostics and refusal before any toolkit or coordinator work

import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'

const env = {...process.env, SA3_TOOLKIT: '/unavailable-toolkit', UV_OFFLINE: '1'}
// a pull request's policy step runs the base catalog, so read the proposed lists w/ the proposed one here
const lists = spawnSync('uv', ['run','--no-project','python','-B','-I','tools/assets/catalog.py'], {encoding: 'utf8', env})
assert.equal(lists.status, 0, lists.stderr)
const status = spawnSync('uv', ['run','--no-project','python','-B','tools/assets/library.py',
  'status','--zone','hydrocity','--json'], {encoding: 'utf8', env, maxBuffer: 8 * 1024 * 1024})
assert.equal(status.status, 0, status.stderr)
const report = JSON.parse(status.stdout)
assert.equal(report.toolkitPresent, false)
assert.deepEqual(report.quarantined, [])
assert.deepEqual(report.withheld, [])
assert.ok(report.missingDependencies.includes('reference/turbowarp-extensions/gamepad.js'))
assert.deepEqual(Object.keys(report.issues).sort(), ['audio','characters','shared','zones/hydrocity'])
for (const [key, errors] of Object.entries(report.issues)) {
  const paths = readFileSync('tools/assets/paths/'+key.replace('/','-')+'.txt','utf8').trim().split('\n')
  assert.deepEqual(Object.keys(errors as object), paths)
  assert.ok(Object.values(errors as object).every(reason => reason === 'missing'))
}
function run(args: string[], expected: number) {
  const result = spawnSync(process.execPath, args, {encoding:'utf8', env, timeout:30000})
  assert.equal(result.status, expected, args.join(' ') + '\n' + result.stderr)
  return result
}

for (const suite of ['player', 'scratch']) {
  const list = run(['tools/verify/cases.ts',suite,'--list'],0)
  const ids = JSON.parse(list.stdout).cases.map((item: {id: string}) => item.id)
  assert.ok(ids.length && new Set(ids).size === ids.length)
}
for (const args of [
  ['tools/build/build.mjs','--zone','hydrocity'],
  ['tools/verify/run.ts','focused','--zones','hydrocity'],
]) {
  const refused = run(args, 2)
  assert.match(refused.stdout, /zones\/hydrocity.*missing/)
  assert.match(refused.stdout, /Missing third-party extension files/)
  assert.doesNotMatch(refused.stdout, /Withheld source modules/)
}
for (const args of [
  ['tools/verify/local.ts','private'],
  ['tools/verify/cases.ts','scratch','--case','all'],
  ['tools/verify/scratch.ts','--case','hydrocity-save-reopen','--case=compact-stock-movement'],
]) {
  const refused = run(args, 2)
  assert.match(refused.stderr, /Compact target .* unavailable in runtime-only release/)
}
const direct = spawnSync('uv', ['run','--no-project','--offline','python','-B','tools/build/multi_zone.py'],
  {encoding:'utf8', env, timeout:30000})
assert.equal(direct.status, 2, direct.stderr)
assert.match(direct.stderr, /Missing third-party extension files/)
assert.doesNotMatch(direct.stderr, /Withheld source modules/)
assert.doesNotMatch(direct.stderr, /Cannot enforce local workload limits/)

const bare = mkdtempSync(join(tmpdir(), 'metadata-check-'))
try {
  // use a disposable module to test missing metadata without modifying the checkout
  mkdirSync(join(bare,'tools/verify'),{recursive:true})
  const launcher = join(bare,'tools/verify/entry.ts')
  copyFileSync('tools/verify/entry.ts', launcher)
  const probe = 'import {checkAvailable} from ' + JSON.stringify(launcher) + '; checkAvailable()'
  assert.match(run(['--input-type=module','-e',probe], 2).stderr, /Missing asset descriptor/)
} finally {
  rmSync(bare,{recursive:true,force:true})
}
console.log('Source-only diagnostics and early refusal passed.')
