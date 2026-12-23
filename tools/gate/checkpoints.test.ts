// tools/gate/checkpoints.test.ts
// synthetic unit & end-to-end tests for atomic gate checkpoints, trace restore, serialized counts & deadline exit 124

import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {existsSync, readFileSync, readdirSync} from 'node:fs'
import {chmod, copyFile, mkdir, mkdtemp, readFile, rm, symlink, writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {dirname, join, resolve} from 'node:path'
import test, {type TestContext} from 'node:test'
import {fileURLToPath} from 'node:url'
import {gzipSync} from 'node:zlib'
import {writePointer} from '../core/archives.mjs'
import {OBSERVE_OUT_VERSION} from '../replay/tape.mjs'
import {
  ArchiveTamperError,
  CHECKPOINT_VERSION,
  RENDERER_ENV_KEYS,
  SCRIPT_PATHS,
  buildL5CountKey,
  buildL9CountKey,
  buildObserveBaseKey,
  canonicalJson,
  canonicalizeObserveFlags,
  createCheckpointStore,
  hashScripts,
  l5CountPayloadProblem,
  l9CountPayloadProblem,
  observeKeyCandidates,
  observeKeyForTraces,
  probeBrowserRendererIdentity,
  readRendererFingerprint,
  sameRendererFingerprint,
  sha256,
} from './checkpoints.ts'
import type {BrowserRendererIdentity, CheckpointReceipt, GateEnvironmentIdentity} from './checkpoints.ts'

const sha = (value: string | Uint8Array) => createHash('sha256').update(value).digest('hex')
const tools = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const LINKED = [
  'verify/entry.ts',
  'gate/gate-verification.ts',
  'gate/gate-policy.mjs',
  'gate/checkpoints.ts',
  'replay/observe-core.mjs',
  'core/toolkit-root.mjs',
  'core/engine.mjs',
  'core/limits.mjs',
  'core/archives.mjs',
  'replay/tape.mjs',
]
const emptyZip = (comment: string) =>
  Buffer.concat([Buffer.from([0x50, 0x4b, 0x05, 0x06]), Buffer.alloc(16), Buffer.from([comment.length, 0]), Buffer.from(comment)])

const sampleBrowser = (overrides: Partial<BrowserRendererIdentity> = {}): BrowserRendererIdentity => ({
  channel: null,
  version: '136.0.7103.25',
  executable: '/fake/chromium-headless-shell',
  glBackend: 'swiftshader',
  glArgs: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  glSync: 'flush',
  rendererEnv: {
    LIBGL_ALWAYS_SOFTWARE: null,
    __GLX_VENDOR_LIBRARY_NAME: null,
    MESA_GL_VERSION_OVERRIDE: null,
    GALLIUM_DRIVER: null,
    VK_ICD_FILENAMES: null,
    OBSERVE_WARM_PAGES: null,
  },
  ...overrides,
})

const sampleEnv = (overrides: Partial<GateEnvironmentIdentity> = {}): GateEnvironmentIdentity => ({
  version: CHECKPOINT_VERSION,
  scriptsSha256: sha('scripts-v1'),
  scripts: {'tools/gate/gate.mjs': sha('gate-v1')},
  toolkit: {head: 'tk-a', dirtyDigest: null},
  browser: sampleBrowser(),
  node: process.version,
  host: {arch: process.arch, platform: process.platform, cpu: 'test-cpu'},
  ...overrides,
})

// build a fake SA3_TOOLKIT directory whose playwright-core registry points to a synthetic chromium --version script
async function createStubToolkit (dir: string, version = '136.0.7103.25') {
  const pkgDir = join(dir, 'node_modules', 'playwright-core', 'lib')
  await mkdir(pkgDir, {recursive: true})
  await writeFile(join(dir, 'package.json'), JSON.stringify({name: 'stub-toolkit', version: '1.0.0'}) + '\n')
  const binPath = join(dir, 'fake-chromium.sh')
  await writeFile(binPath, '#!/bin/sh\necho "Chromium ' + version + '"\n')
  await chmod(binPath, 0o755)
  await writeFile(
    join(pkgDir, 'coreBundle.js'),
    'module.exports = { registry: { registry: { isChromiumAlias: () => false, findExecutable: () => ({ executablePath: () => ' +
      JSON.stringify(binPath) + ' }) } } }\n',
  )
  return binPath
}

type SyntheticFixture = {
  root: string
  toolkitDir: string
  checkpointDir: string
  builtSha256: string
  preSha256: string
  scratchSha256: string
  same43Sha256: string
  setBrowserVersion: (version: string) => Promise<void>
  setState: (state: Record<string, unknown>) => Promise<void>
}

// throwaway checkout with linked gate/checkpoint modules & stubbed observe/count/size/reach-check tools
async function syntheticFixture (t: TestContext): Promise<SyntheticFixture> {
  const root = await mkdtemp(join(tmpdir(), 'msis3-cp-'))
  t.after(() => rm(root, {recursive: true, force: true}))
  const toolkitDir = join(root, 'fake-toolkit')
  const checkpointDir = join(root, 'checkpoints')
  const zone = join(root, 'zones', 'fixture')
  const built = emptyZip('new-tw'), pre = emptyZip('pre-tw')
  const scratchNew = emptyZip('new-scratch'), scratchPre = emptyZip('pre-scratch')
  const same43 = emptyZip('same-43')
  const builtSha256 = sha(built), preSha256 = sha(pre)
  const scratchSha256 = sha(scratchNew), scratchPreSha = sha(scratchPre), same43Sha256 = sha(same43)

  await createStubToolkit(toolkitDir)
  for (const dir of [
    'tools/verify', 'tools/gate', 'tools/core', 'tools/replay', 'tools/build', 'tools/certify',
    'pre/archives', 'zones/fixture/tapes', 'zones/fixture/builds', 'zones/fixture/evidence',
  ]) await mkdir(join(root, dir), {recursive: true})

  await copyFile(join(tools, 'gate', 'gate.mjs'), join(root, 'tools', 'gate', 'gate.mjs'))
  for (const name of LINKED) await symlink(join(tools, name), join(root, 'tools', name))

  const stateHeader = "import {readFileSync} from 'node:fs'\nconst state=()=>JSON.parse(readFileSync(new URL('../../state.json',import.meta.url),'utf8'))\n"
  await writeFile(join(root, 'tools/core/toolkit.mjs'), stateHeader + 'export const checkToolkitDistribution=async()=>({})\nexport const readIdentity=async()=>state().toolkit\n')
  await writeFile(join(root, 'tools/build/build-inputs.mjs'), stateHeader + 'export const zoneBuildRunId=async(zone)=>(state().zoneRuns?.[zone]??state().runId)+"-"+state().toolkit.head\n')
  await writeFile(join(root, 'tools/gate/archive-reuse.ts'), stateHeader + `import {readPointer} from '../core/archives.mjs'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
const rootDir = fileURLToPath(new URL('../..', import.meta.url))
export async function inspectBuild(zone, ids) {
  const s = state()
  const runId = (s.zoneRuns?.[zone] ?? s.runId) + '-' + s.toolkit.head
  const missing = []
  for (const id of ids) {
    const picked = await readPointer(join(rootDir, 'zones', zone), id).catch(() => null)
    if (!picked || picked.pointer.buildRunId !== runId) missing.push(id)
  }
  return {kept: missing.length ? null : runId, missing, certified: missing.length === 0 && Boolean(s.replays)}
}
export async function certificationClosureProblem() {
  return state().replays ? null : 'stale certification inputs'
}
`)
  await writeFile(join(root, 'tools/certify/certification-profile.mjs'), stateHeader + "export const certificationPolicyHash=async()=>'policy'\nexport const checkCertificationReceipt=async()=>null\nexport const profileReplaysMatch=async()=>state().replays\n")
  await writeFile(join(root, 'tools/certify/certify.mjs'), 'process.exit(0)\n')

  await writeFile(join(root, 'tools/replay/observe.mjs'), `import {appendFileSync,readFileSync,writeFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {basename} from 'node:path'
import {OBSERVE_OUT_VERSION} from './tape.mjs'
const value=name=>{const i=process.argv.indexOf(name);return i>=0?process.argv[i+1]:undefined}
const sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const countExpect=path=>Object.values(JSON.parse(readFileSync(path,'utf8')).expect??{}).reduce((n,fields)=>n+Object.keys(fields??{}).length,0)
const delayMs=Number(process.env.CP_TEST_OBSERVE_DELAY_MS??0)
if(delayMs>0)await new Promise(done=>setTimeout(done,delayMs))
if(process.env.CP_TEST_LOG)appendFileSync(process.env.CP_TEST_LOG,JSON.stringify({tool:'observe',out:basename(value('--out')),traces:value('--traces')})+'\\n')
const paths=[value('--artifact'),value('--compare')]
const runs=paths.map(path=>({path,lastTick:60,clock:'real',ticksPerStep:1,sha256:sha(readFileSync(path))}))
const finalState={mode:'play',deaths:0,rings:0,player_x:10,player_y:20,stage_ticks:60}
const tapeA=value('--tape'),tapeB=value('--compare-tape')??tapeA
const expectOff=value('--expect')==='off'
const needA=countExpect(tapeA),needB=countExpect(tapeB)
const failStem=process.env.CP_TEST_FAIL_STEM
const identical=!(failStem&&basename(value('--out'),'.json')===failStem)
const firstDifference=identical?null:{tick:12,kind:'variable',name:'rings',a:1,b:0}
const expectSummary=!expectOff&&(needA>0||needB>0)?{checked:[needA,needB],mismatches:[]}:undefined
const tracesMode=value('--traces')??'none'
const traces=tracesMode==='none'?undefined:[{
  initial:{vars:{camera_x:0,camera_y:0,s3k_water_visual_y:0,s3k_act:1,mode_active:1,mode:'play',player_x:10,player_y:20,rings:0,deaths:0,obj_boss_hp:0,stage_ticks:60}},
  ticks:[{t:60,v:{mode:'play',player_x:10,player_y:20,rings:0,deaths:0,obj_boss_hp:0,stage_ticks:60}}],
}]
const summary={identical,ticks:60,runs,finalState,externalRequests:0,...(firstDifference?{firstDifference}:{}),...(expectSummary?{expect:expectSummary}:{})}
writeFileSync(value('--out'),JSON.stringify({version:OBSERVE_OUT_VERSION,summary,differences:firstDifference?[firstDifference]:[],differingTicks:firstDifference?{rings:1}:{},...(traces?{traces}:{})}))
process.exit(identical?0:1)
`)

  await writeFile(join(root, 'tools/replay/count-blocks.mjs'), `import {appendFileSync,existsSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {basename} from 'node:path'
const value=name=>{const i=process.argv.indexOf(name);return i>=0?process.argv[i+1]:undefined}
const sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const concFile=process.env.CP_TEST_COUNT_LOCK
if(concFile){
  const activeFile=concFile+'.active',peakFile=concFile+'.peak'
  const cur=(existsSync(activeFile)?Number(readFileSync(activeFile,'utf8')):0)+1
  writeFileSync(activeFile,String(cur))
  const peak=Math.max(cur,existsSync(peakFile)?Number(readFileSync(peakFile,'utf8')):0)
  writeFileSync(peakFile,String(peak))
  await new Promise(done=>setTimeout(done,60))
  writeFileSync(activeFile,String(Math.max(0,Number(readFileSync(activeFile,'utf8'))-1)))
}
if(process.env.CP_TEST_LOG)appendFileSync(process.env.CP_TEST_LOG,JSON.stringify({tool:'count',out:basename(value('--out'))})+'\\n')
const archiveSha256=sha(readFileSync(process.argv[2]))
const winArg=value('--window')
const throughWindow=value('--through-window')==='on'
const winMatch=winArg?/^(\\d+)\\.\\.(\\d+)$/.exec(winArg):null
const tickWindow=winMatch?{from:Number(winMatch[1]),to:Number(winMatch[2])}:null
const ticks=tickWindow&&throughWindow?tickWindow.to:60
const protocol={tape:value('--tape'),ticks,ticksPerStep:1,...(tickWindow?{window:tickWindow}:{}),expectChecked:1}
const windowStats=tickWindow?{...tickWindow,steps:tickWindow.to-tickWindow.from+1,blocksPerStep:{mean:11,p50:10,p95:22,max:30}}:null
const tracked=(value('--track')??'').split(',').map(s=>s.trim()).filter(Boolean)
const track=Object.fromEntries(tracked.map(name=>[name,[[1,ticks,name==='mode'?'play':name==='player_x'?10:name==='player_y'?20:name==='stage_ticks'?ticks:0]]]))
writeFileSync(value('--out'),JSON.stringify({archive:process.argv[2],archiveSha256,protocol,blocksPerStep:{mean:12,p50:11,p95:24,max:32},...(windowStats?{window:windowStats}:{}),state:{mode:'play',x:10,ticks},...(tracked.length?{track}:{})}))
`)

  await writeFile(join(root, 'tools/build/size.mjs'), `import {appendFileSync,readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
if(process.env.CP_TEST_LOG)appendFileSync(process.env.CP_TEST_LOG,JSON.stringify({tool:'size',archive:process.argv[2]})+'\\n')
const bytes=readFileSync(process.argv[2])
console.log(JSON.stringify({archiveSha256:createHash('sha256').update(bytes).digest('hex'),groups:{groups:[{textureBytes:100,pcmBytes:50}]},projectJsonBytesSent:200,targets:[{costumes:3}]}))
`)

  await writeFile(join(root, 'tools/replay/reach-check.mjs'), `import {existsSync,readdirSync,readFileSync} from 'node:fs'
import {join} from 'node:path'
const value=name=>process.argv[process.argv.indexOf(name)+1]
const dir=value('--traces'),zone=value('--zone')
const files=readdirSync(dir).filter(name=>name.startsWith(zone+'-')&&name.endsWith('.json')).sort()
if(!files.length){console.error('no observe trace of '+zone);process.exit(1)}
for(const file of files){
  const data=JSON.parse(readFileSync(join(dir,file),'utf8'))
  if(!data.traces?.[0]?.ticks?.length){console.error(file+' missing trace');process.exit(1)}
  const arcPath=data.summary?.runs?.[0]?.path
  if(!arcPath||!existsSync(arcPath)){console.error(file+' unreadable archive path '+arcPath);process.exit(1)}
}
console.log('total: '+JSON.stringify({files:files.length,ticks:60*files.length,cells:100,wet:0,violations:0,wetSlotsChecked:false}))
`)

  const setState = (state: Record<string, unknown>) => writeFile(join(root, 'state.json'), JSON.stringify(state))
  await setState({runId: 'run-a', toolkit: {head: 'tk-a'}, replays: true})

  await writeFile(join(zone, 'manifest.json'), JSON.stringify({
    archives: [
      {profile: 'turbowarp', acts: [1, 2]},
      {profile: 'scratch', acts: [1, 2]},
      {profile: 'turbowarpHfr43', acts: [1, 2]},
    ],
  }))
  await writeFile(join(zone, 'tapes', 'smoke.json'), JSON.stringify({inputs: [], expect: {'60': {mode: 'play'}}}))
  await writeFile(join(zone, 'tapes', 'act1-boss.json'), JSON.stringify({inputs: [], expect: {'60': {mode: 'play'}}}))
  await writeFile(join(zone, 'tapes', 'long-soak.json'), JSON.stringify({inputs: [], expect: {'60': {mode: 'play'}}}))
  await writeFile(join(zone, 'tapes', 'gate.json'), JSON.stringify({
    stepTapes: ['smoke'],
    soakTapes: ['long-soak'],
    costWindows: [{id: 'turbowarp', tape: 'smoke', window: '10..50'}],
    vanillaPair: {id: 'scratch-act12', tape: 'smoke'},
    water: {reach: true},
  }))

  await writeFile(join(zone, 'builds', 'fixture-turbowarp.sb3'), built)
  await writeFile(join(zone, 'builds', 'fixture-scratch-act12.sb3'), scratchNew)
  await writeFile(join(zone, 'builds', 'fixture-turbowarp-hfr-4x3.sb3'), same43)
  await writeFile(join(root, 'pre', 'archives', 'fixture-turbowarp-' + preSha256.slice(0, 12) + '.sb3'), pre)
  await writeFile(join(root, 'pre', 'archives', 'fixture-scratch-act12-' + scratchPreSha.slice(0, 12) + '.sb3'), scratchPre)
  await writeFile(join(root, 'pre', 'archives', 'fixture-turbowarp-hfr-4x3-' + same43Sha256.slice(0, 12) + '.sb3'), same43)

  const buildRunId = 'run-a-tk-a'
  await writePointer(zone, 'turbowarp', {profile: 'turbowarp', acts: [1, 2], destination: 'builds/fixture-turbowarp.sb3', sha256: builtSha256, buildRunId})
  await writePointer(zone, 'scratch-act12', {profile: 'scratch', acts: [1, 2], destination: 'builds/fixture-scratch-act12.sb3', sha256: scratchSha256, buildRunId})
  await writePointer(zone, 'turbowarp-hfr-4x3', {profile: 'turbowarpHfr43', acts: [1, 2], destination: 'builds/fixture-turbowarp-hfr-4x3.sb3', sha256: same43Sha256, buildRunId})

  const latest = {
    status: 'structurally-certified',
    policySha256: 'policy',
    runRoot: join(zone, 'evidence', 'certify'),
    buildRunId,
    toolkitIdentity: {head: 'tk-a'},
    profileVerification: {
      turbowarp: {status: 'verified', finalSha256: builtSha256, compiledSha256: sha('c-tw')},
      'scratch-act12': {status: 'verified', finalSha256: scratchSha256, compiledSha256: sha('c-sc')},
      'turbowarp-hfr-4x3': {status: 'verified', finalSha256: same43Sha256, compiledSha256: sha('c-43')},
    },
  }
  await writeFile(join(zone, 'evidence', 'latest-certification.json'), JSON.stringify(latest))

  const setBrowserVersion = async (version: string) => {
    await createStubToolkit(toolkitDir, version)
  }

  return {root, toolkitDir, checkpointDir, builtSha256, preSha256, scratchSha256, same43Sha256, setBrowserVersion, setState}
}

function runGate (fix: SyntheticFixture, label: string, flags: string[], env: Record<string, string> = {}, zone = 'fixture') {
  const argv = [
    join(fix.root, 'tools', 'gate', 'gate.mjs'),
    '--label', label,
    '--pre', join(fix.root, 'pre'),
    '--out', join(fix.root, 'out'),
    '--zones', zone,
    ...flags,
  ]
  const res = spawnSync(process.execPath, argv, {
    encoding: 'utf8',
    env: {...process.env, SA3_TOOLKIT: fix.toolkitDir, OBSERVE_SUBPROCESS: '1', ...env},
    timeout: 60_000,
  })
  const runDir = join(fix.root, 'out', 'gate', label)
  const output = res.stdout + res.stderr
  const summary = existsSync(join(runDir, 'summary.txt')) ? readFileSync(join(runDir, 'summary.txt'), 'utf8') : ''
  const verification = existsSync(join(runDir, 'verification.json')) ? JSON.parse(readFileSync(join(runDir, 'verification.json'), 'utf8')) : null
  return {status: res.status, output, summary, verification, runDir}
}

const readCalls = (logFile: string): Array<{tool: string; out?: string; traces?: string; archive?: string}> =>
  existsSync(logFile) ? readFileSync(logFile, 'utf8').trim().split('\n').filter(Boolean).map(line => JSON.parse(line)) : []

test('checkpoint identity covers every effective input, canonicalizes ephemeral paths & enforces tracesMode superset rules', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'msis3-cp-unit-'))
  t.after(() => rm(dir, {recursive: true, force: true}))
  const tapeA = join(dir, 'run-1', 'tapes', 'smoke.json')
  const tapeB = join(dir, 'run-2', 'tapes', 'smoke.json')
  const mapA = join(dir, 'run-1', 'maps', 'compare.json')
  const mapB = join(dir, 'run-2', 'maps', 'compare.json')
  for (const file of [tapeA, tapeB, mapA, mapB]) await mkdir(dirname(file), {recursive: true})
  await writeFile(tapeA, '{"inputs":[],"expect":{"10":{"mode":"play"}}}')
  await writeFile(tapeB, '{"inputs":[],"expect":{"10":{"mode":"play"}}}')
  await writeFile(mapA, '{"targets":{"A":"B"}}')
  await writeFile(mapB, '{"targets":{"A":"B"}}')
  const hashFile = (p: string) => readFile(p).then(sha256)

  const flags1 = await canonicalizeObserveFlags({
    extra: ['--rename-map', mapA, '--rename-map-sha256', await hashFile(mapA), '--compare-tape', tapeA, '--trace-cache', 'on'],
    passed: [],
    leftTapePath: tapeA,
    rightIsPre: false,
    renameMapArgs: [],
    readFileHash: hashFile,
  })
  const flags2 = await canonicalizeObserveFlags({
    extra: ['--rename-map', mapB, '--rename-map-sha256', await hashFile(mapB), '--compare-tape', tapeB],
    passed: [],
    leftTapePath: tapeB,
    rightIsPre: false,
    renameMapArgs: [],
    readFileHash: hashFile,
  })
  assert.equal(canonicalJson(flags1), canonicalJson(flags2))
  assert.equal(canonicalJson({b: 1, a: 2}), canonicalJson({a: 2, b: 1}))

  const base = buildObserveBaseKey({
    env: sampleEnv(),
    lane: 1, zone: 'fixture', hostZone: 'fixture', tape: 'smoke', left: 'new', right: 'pre',
    aSha256: sha('a'), bSha256: sha('b'), flags: flags1, requiredExpect: [1, 1],
    maxDifferences: 400, ignorePattern: null, ignoreKinds: ['render'], targetGroups: [],
    snapshot: {every: 7, scale: 1, tieMargin: 0.0625, tieNeighbours: null, tieMatch: null, tieTolerance: null, tieShare: 0.1, tieRun: 12},
    gateClass: null, designed: null, waterPolicy: null, zonePolicySha256: sha('pol'), hostPolicySha256: sha('pol'),
  })
  const baseHash = observeKeyForTraces(base, 'none').keyHash

  // changing any effective input must change the keyHash
  assert.notEqual(observeKeyForTraces(buildObserveBaseKey({
    env: sampleEnv({scriptsSha256: sha('scripts-v2')}),
    lane: 1, zone: 'fixture', hostZone: 'fixture', tape: 'smoke', left: 'new', right: 'pre',
    aSha256: sha('a'), bSha256: sha('b'), flags: flags1, requiredExpect: [1, 1],
    maxDifferences: 400, ignorePattern: null, ignoreKinds: ['render'], targetGroups: [],
    snapshot: {every: 7, scale: 1, tieMargin: 0.0625, tieNeighbours: null, tieMatch: null, tieTolerance: null, tieShare: 0.1, tieRun: 12},
    gateClass: null, designed: null, waterPolicy: null, zonePolicySha256: sha('pol'), hostPolicySha256: sha('pol'),
  }), 'none').keyHash, baseHash)
  assert.notEqual(observeKeyForTraces({...base, env: {...sampleEnv(), browser: sampleBrowser({glBackend: 'gl-egl'})}}, 'none').keyHash, baseHash)
  assert.notEqual(observeKeyForTraces({...base, env: {...sampleEnv(), browser: sampleBrowser({version: '137.0.0.0'})}}, 'none').keyHash, baseHash)
  assert.notEqual(observeKeyForTraces({...base, bSha256: sha('b2')}, 'none').keyHash, baseHash)
  assert.notEqual(observeKeyForTraces({...base, zonePolicySha256: sha('pol2')}, 'none').keyHash, baseHash)

  // tracesMode superset lookup order
  assert.deepEqual(observeKeyCandidates(base, 'full').map(c => c.tracesMode), ['full'])
  assert.deepEqual(observeKeyCandidates(base, 'reach').map(c => c.tracesMode), ['reach', 'full'])
  assert.deepEqual(observeKeyCandidates(base, 'none').map(c => c.tracesMode), ['none', 'reach', 'full'])

  // relative checkpoint dir fails closed
  assert.throws(() => createCheckpointStore({dir: 'relative/path', resume: true, label: 'x', env: sampleEnv()}), /absolute path/)

  // tampered archive on disk fails closed with ArchiveTamperError, while tampered payload returns null (miss)
  const cpDir = join(dir, 'cp'), runDir = join(dir, 'run-out')
  await mkdir(runDir, {recursive: true})
  const arcA = join(dir, 'a.sb3'), arcB = join(dir, 'b.sb3')
  await writeFile(arcA, 'archive-a')
  await writeFile(arcB, 'archive-b')
  const aRef = {path: arcA, sha256: sha('archive-a')}, bRef = {path: arcB, sha256: sha('archive-b')}
  const key = buildObserveBaseKey({
    env: sampleEnv(), lane: 1, zone: 'fixture', hostZone: 'fixture', tape: 'smoke', left: 'new', right: 'pre',
    aSha256: aRef.sha256, bSha256: bRef.sha256, flags: flags1, requiredExpect: [1, 1],
    maxDifferences: 400, ignorePattern: null, ignoreKinds: [], targetGroups: [],
    snapshot: null, gateClass: null, designed: null, waterPolicy: null, zonePolicySha256: sha('pol'), hostPolicySha256: sha('pol'),
  })
  const store = createCheckpointStore({dir: cpDir, resume: true, label: 'run1', env: sampleEnv()})
  const payload = {
    version: OBSERVE_OUT_VERSION,
    summary: {identical: true, ticks: 60, runs: [{path: '/old/a.sb3', lastTick: 60, sha256: aRef.sha256}, {path: '/old/b.sb3', lastTick: 60, sha256: bRef.sha256}], finalState: {mode: 'play', deaths: 0, rings: 0, player_x: 0, player_y: 0, stage_ticks: 60}, externalRequests: 0},
    differences: [],
    traces: [{initial: {vars: {mode: 'play'}}, ticks: [{t: 60}]}],
  }
  const receipt = await store.saveObserve({
    baseKey: key, tracesMode: 'full',
    meta: {name: 'L1 fixture/turbowarp/smoke', stem: 'fixture-turbowarp-smoke', lane: 1, zone: 'fixture', tape: 'smoke', left: 'new', right: 'pre', aSha256: aRef.sha256, bSha256: bRef.sha256},
    payload,
  })
  // reject when live validator rejects (no automatic acceptance)
  assert.equal(await store.loadObserve({baseKey: key, neededTracesMode: 'full', a: aRef, b: bRef, stem: 'fixture-turbowarp-smoke', runDir, validatePayload: () => false}), null)
  // restore rewrites archive paths & keeps traces
  const restored = await store.loadObserve({baseKey: key, neededTracesMode: 'full', a: aRef, b: bRef, stem: 'fixture-turbowarp-smoke', runDir, validatePayload: () => true})
  assert.ok(restored)
  assert.equal(restored.data.summary.runs[0].path, arcA)
  assert.equal(restored.data.summary.runs[1].path, arcB)
  const written = JSON.parse(await readFile(join(runDir, 'fixture-turbowarp-smoke.json'), 'utf8'))
  assert.equal(written.summary.runs[0].path, arcA)
  assert.equal(written.traces[0].ticks[0].t, 60)

  // tampered payload gzip fails integrity check -> miss
  await writeFile(join(cpDir, receipt.payload.file), Buffer.from('corrupt-gzip'))
  assert.equal(await store.loadObserve({baseKey: key, neededTracesMode: 'full', a: aRef, b: bRef, stem: 'fixture-turbowarp-smoke', runDir, validatePayload: () => true}), null)

  // tampered selected archive on disk throws ArchiveTamperError
  await writeFile(arcA, 'tampered-bytes')
  await assert.rejects(
    store.loadObserve({baseKey: key, neededTracesMode: 'full', a: aRef, b: bRef, stem: 'fixture-turbowarp-smoke', runDir, validatePayload: () => true}),
    ArchiveTamperError,
  )
})

test('first run saves, resume reuses only with MSIS3_RESUME=1 (never --trace-cache off), distinguishes reused vs skipped & restores L2/L6 traces', async t => {
  const fix = await syntheticFixture(t)
  const flags = ['--lanes', '1,2,4,5,6,9', '--tapes', 'smoke']

  // Run 1: saves checkpoints (MSIS3_RESUME unset)
  const log1 = join(fix.root, 'calls-1.ndjson')
  const r1 = runGate(fix, 'run1', flags, {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, CP_TEST_LOG: log1})
  assert.equal(r1.status, 0, r1.output)
  assert.ok(readCalls(log1).some(c => c.tool === 'observe'))
  assert.equal(r1.verification['fixture-turbowarp'].reused, 0)
  assert.match(r1.summary, /^L5 fixture\/scratch-act12\/smoke vanilla vs turbowarp \(reported, not gated\): loosely equal on every tracked name/m)
  assert.match(r1.summary, /^L6 reach-check fixture: total: \{"files":3,/m)

  // Run 2: MSIS3_RESUME unset -> MUST NOT reuse existing checkpoints
  const log2 = join(fix.root, 'calls-2.ndjson')
  const r2 = runGate(fix, 'run2', flags, {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, CP_TEST_LOG: log2})
  assert.equal(r2.status, 0, r2.output)
  assert.equal(readCalls(log2).filter(c => c.tool === 'observe').length, 3)
  assert.equal(r2.verification['fixture-turbowarp'].reused, 0)

  // Run 3: MSIS3_RESUME=1 -> reuses all observe/L5/L9 checkpoints (0 observe calls!), restores L2+L6 traces, runs L5 vanillaPair & L6 reach-check!
  const log3 = join(fix.root, 'calls-3.ndjson')
  const r3 = runGate(fix, 'run3', flags, {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', CP_TEST_LOG: log3})
  assert.equal(r3.status, 0, r3.output)
  const calls3 = readCalls(log3)
  assert.equal(calls3.filter(c => c.tool === 'observe').length, 0, 'expected 0 observe spawns on full resume: ' + JSON.stringify(calls3))
  assert.equal(calls3.filter(c => c.tool === 'size').length, 0, 'expected 0 size spawns on full resume')
  // only the dependent L5 vanillaPair single count-blocks runs fresh against the restored L2 trace
  assert.deepEqual(calls3.map(c => c.out), ['count-fixture-scratch-act12-smoke-new.json'])
  assert.equal(r3.verification['fixture-turbowarp'].executed, 0)
  assert.equal(r3.verification['fixture-turbowarp'].reused, 2)
  assert.equal(r3.verification['fixture-turbowarp'].skipped, 0)
  assert.equal(r3.verification['fixture-scratch-act12'].reused, 1)
  assert.equal(r3.verification['fixture-turbowarp-hfr-4x3'].reused, 1)
  assert.match(r3.summary, /^L1 fixture\/turbowarp\/smoke: identical \| checkpoint reused [0-9a-f]{12}/m)
  assert.match(r3.summary, /^L5 fixture\/scratch-act12\/smoke vanilla vs turbowarp \(reported, not gated\): loosely equal on every tracked name/m)
  assert.match(r3.summary, /^L6 reach-check fixture: total: \{"files":3,/m)
  assert.match(r3.summary, /^coverage: planned 9, executed 1, reused 8, skipped 0 \| L1 0\/1 \(1 reused\), L2 0\/1 \(1 reused\), L4 0\/1 \(1 reused\), L5 0\/1 \(1 reused\), L6 1\/1, L9 0\/4 \(4 reused\)/m)

  // Verify skipped identical stays distinct from reused when L6 is off (L4 same archive sha skips instead of reusing)
  const logSkip = join(fix.root, 'calls-skip.ndjson')
  const rSkip = runGate(fix, 'run-skip', ['--lanes', '1,4', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', CP_TEST_LOG: logSkip})
  assert.equal(rSkip.status, 0, rSkip.output)
  assert.equal(readCalls(logSkip).length, 0)
  assert.equal(rSkip.verification['fixture-turbowarp'].reused, 1)
  assert.equal(rSkip.verification['fixture-turbowarp'].skipped, 0)
  assert.equal(rSkip.verification['fixture-turbowarp-hfr-4x3'].reused, 0)
  assert.equal(rSkip.verification['fixture-turbowarp-hfr-4x3'].skipped, 1)
  assert.match(rSkip.summary, /^coverage: planned 2, executed 0, reused 1, skipped 1 \| L1 0\/1 \(1 reused\), L4 0\/1 \(1 skipped\)/m)

  // Run 4: --trace-cache off MUST disable checkpoint reuse even with MSIS3_RESUME=1
  const logOff = join(fix.root, 'calls-off.ndjson')
  const rOff = runGate(fix, 'run-off', ['--lanes', '1,5', '--tapes', 'smoke', '--trace-cache', 'off'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', CP_TEST_LOG: logOff})
  assert.equal(rOff.status, 0, rOff.output)
  assert.equal(readCalls(logOff).filter(c => c.tool === 'observe').length, 1)
  assert.equal(readCalls(logOff).filter(c => c.tool === 'count').length, 2)
  assert.equal(rOff.verification['fixture-turbowarp'].reused, 0)
  assert.equal(rOff.verification['fixture-turbowarp'].executed, 2)
})

test('acceptance checkpoints reuse in --soak, tracesMode none never satisfies L6 reach, and input/env changes invalidate reuse', async t => {
  const fix = await syntheticFixture(t)

  // Save acceptance L1 (smoke + act1-boss; long-soak excluded)
  const logAcc = join(fix.root, 'calls-acc.ndjson')
  const acc = runGate(fix, 'acc', ['--lanes', '1', '--tier', 'acceptance', '--final'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, CP_TEST_LOG: logAcc})
  assert.equal(acc.status, 0, acc.output)
  assert.equal(readCalls(logAcc).filter(c => c.tool === 'observe').length, 2)

  // Resume under --tier soak --final: reuses smoke & act1-boss, executes ONLY long-soak!
  const logSoak = join(fix.root, 'calls-soak.ndjson')
  const progress = join(fix.root,'progress.json')
  await writeFile(progress,JSON.stringify({remaining:['1/fixture/smoke','1/fixture/act1-boss','1/fixture/long-soak']}))
  const soak = runGate(fix, 'soak', ['--lanes', '1', '--tier', 'soak', '--final'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', MSIS3_PROGRESS: progress, CP_TEST_LOG: logSoak})
  assert.equal(soak.status, 0, soak.output)
  const finished = JSON.parse(await readFile(progress,'utf8'))
  assert.deepEqual(finished.remaining,[])
  assert.deepEqual(finished.coverage[1],{planned:3,executed:1,reused:2,skipped:0})
  assert.deepEqual(readCalls(logSoak).map(c => c.out), ['fixture-turbowarp-long-soak.json'])
  assert.equal(soak.verification['fixture-turbowarp'].planned, 3)
  assert.equal(soak.verification['fixture-turbowarp'].executed, 1)
  assert.equal(soak.verification['fixture-turbowarp'].reused, 2)

  // L1 saved with tracesMode='none' MUST NOT satisfy L1+L6 (needs tracesMode='reach')
  const logL6 = join(fix.root, 'calls-l6.ndjson')
  const withL6 = runGate(fix, 'l6-fresh', ['--lanes', '1,6', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', CP_TEST_LOG: logL6})
  assert.equal(withL6.status, 0, withL6.output)
  assert.deepEqual(readCalls(logL6), [{tool: 'observe', out: 'fixture-turbowarp-smoke.json', traces: 'reach'}])
  assert.equal(withL6.verification['fixture-turbowarp'].reused, 0)
  assert.match(withL6.summary, /^L6 reach-check fixture: total: \{"files":1,/m)

  // Browser version change invalidates observe checkpoint
  await fix.setBrowserVersion('137.0.9999.1')
  const logBr = join(fix.root, 'calls-br.ndjson')
  const br = runGate(fix, 'br-bump', ['--lanes', '1', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', CP_TEST_LOG: logBr})
  assert.equal(br.status, 0, br.output)
  assert.equal(readCalls(logBr).length, 1)
  assert.equal(br.verification['fixture-turbowarp'].reused, 0)

  // GL backend change invalidates observe checkpoint
  const logGl = join(fix.root, 'calls-gl.ndjson')
  const gl = runGate(fix, 'gl-change', ['--lanes', '1', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', OBSERVE_GL_BACKEND: 'gl-egl', CP_TEST_LOG: logGl})
  assert.equal(gl.status, 0, gl.output)
  assert.equal(readCalls(logGl).length, 1)
  assert.equal(gl.verification['fixture-turbowarp'].reused, 0)

  // Renderer env change (LIBGL_ALWAYS_SOFTWARE) invalidates observe checkpoint
  const logEnv = join(fix.root, 'calls-env.ndjson')
  const envRun = runGate(fix, 'env-change', ['--lanes', '1', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', LIBGL_ALWAYS_SOFTWARE: '1', CP_TEST_LOG: logEnv})
  assert.equal(envRun.status, 0, envRun.output)
  assert.equal(readCalls(logEnv).length, 1)
  assert.equal(envRun.verification['fixture-turbowarp'].reused, 0)

  // Editing stepper-browser.mjs or verify/browser.ts invalidates observe checkpoint
  const logStepper = join(fix.root, 'calls-stepper.ndjson')
  await writeFile(join(fix.root, 'tools/replay/stepper-browser.mjs'), '// stepper v1\n')
  const stepRun = runGate(fix, 'stepper-change', ['--lanes', '1', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', CP_TEST_LOG: logStepper})
  assert.equal(stepRun.status, 0, stepRun.output)
  assert.equal(readCalls(logStepper).length, 1)
  assert.equal(stepRun.verification['fixture-turbowarp'].reused, 0)

  const logBrowser = join(fix.root, 'calls-browser-ts.ndjson')
  await writeFile(join(fix.root, 'tools/verify/browser.ts'), '// browser lease v1\n')
  const browserRun = runGate(fix, 'browser-ts-change', ['--lanes', '1', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', CP_TEST_LOG: logBrowser})
  assert.equal(browserRun.status, 0, browserRun.output)
  assert.equal(readCalls(logBrowser).length, 1)
  assert.equal(browserRun.verification['fixture-turbowarp'].reused, 0)

  // Tape expect change invalidates checkpoint
  await writeFile(join(fix.root, 'zones/fixture/tapes/smoke.json'), JSON.stringify({inputs: [], expect: {'60': {mode: 'play', rings: 0}}}))
  const logExpect = join(fix.root, 'calls-expect.ndjson')
  const exp = runGate(fix, 'expect-change', ['--lanes', '1', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1', CP_TEST_LOG: logExpect})
  assert.equal(exp.status, 0, exp.output)
  assert.equal(readCalls(logExpect).length, 1)
  assert.equal(exp.verification['fixture-turbowarp'].reused, 0)

  // Failing run is NEVER saved as a checkpoint (no automatic acceptance)
  const failDir = join(fix.root, 'checkpoints-fail')
  const failed1 = runGate(fix, 'fail1', ['--lanes', '1', '--tapes', 'smoke'], {MSIS3_CHECKPOINT_DIR: failDir, CP_TEST_FAIL_STEM: 'fixture-turbowarp-smoke'})
  assert.equal(failed1.status, 1, failed1.output)
  assert.equal(existsSync(join(failDir, 'entries')), false)

  // Late freshness STILL fails --final even when comparisons are reused (under --allow-stale)
  await fix.setState({runId: 'run-drifted', toolkit: {head: 'tk-a'}, replays: true})
  const late = runGate(fix, 'late-reused', ['--lanes', '1', '--tapes', 'smoke', '--final', '--allow-stale'], {MSIS3_CHECKPOINT_DIR: fix.checkpointDir, MSIS3_RESUME: '1'})
  assert.equal(late.status, 1, late.output)
  assert.equal(late.verification['fixture-turbowarp'].reused, 1)
  assert.match(late.summary, /NOT CERTIFIED the checkout's build inputs changed/)
})

test('paired count-blocks runs are serialized (max concurrency 1)', async t => {
  const fix = await syntheticFixture(t)
  const lockBase = join(fix.root, 'count-conc')
  const res = runGate(fix, 'serial-counts', ['--lanes', '5,9', '--tapes', 'smoke'], {CP_TEST_COUNT_LOCK: lockBase})
  assert.equal(res.status, 0, res.output)
  assert.equal(Number(readFileSync(lockBase + '.peak', 'utf8')), 1)
})

test('MSIS3_DEADLINE_MS stops cleanly with exit 124 (preserving genuine failures as 1) and resumes saved progress', async t => {
  const fix = await syntheticFixture(t)

  // Expired deadline stops before running any comparison with exit 124
  const logExpired = join(fix.root, 'calls-expired.ndjson')
  const expired = runGate(fix, 'deadline-expired', ['--lanes', '1', '--tapes', 'smoke'], {
    MSIS3_CHECKPOINT_DIR: fix.checkpointDir,
    MSIS3_DEADLINE_MS: String(Date.now() - 1000),
    CP_TEST_LOG: logExpired,
  })
  assert.equal(expired.status, 124, expired.output)
  assert.equal(readCalls(logExpired).length, 0)
  assert.match(expired.summary, /^DEADLINE reached /m)
  assert.match(expired.summary, /^gate deadline-expired: STOPPED \(deadline\)/m)

  // Mid-run deadline: first tape finishes & checkpoints, deadline expires before second tape -> exit 124; resume finishes ONLY second tape -> exit 0!
  const logPart = join(fix.root, 'calls-part.ndjson')
  const part = runGate(fix, 'deadline-part', ['--lanes', '1', '--tapes', 'act1-boss,smoke'], {
    MSIS3_CHECKPOINT_DIR: fix.checkpointDir,
    MSIS3_DEADLINE_MS: String(Date.now() + 450),
    CP_TEST_OBSERVE_DELAY_MS: '600',
    CP_TEST_LOG: logPart,
  })
  assert.equal(part.status, 124, part.output)
  assert.equal(readCalls(logPart).length, 1)

  const logResume = join(fix.root, 'calls-resume.ndjson')
  const resumed = runGate(fix, 'deadline-resume', ['--lanes', '1', '--tapes', 'act1-boss,smoke'], {
    MSIS3_CHECKPOINT_DIR: fix.checkpointDir,
    MSIS3_RESUME: '1',
    CP_TEST_LOG: logResume,
  })
  assert.equal(resumed.status, 0, resumed.output)
  assert.equal(readCalls(logResume).length, 1)
  assert.equal(resumed.verification['fixture-turbowarp'].executed, 1)
  assert.equal(resumed.verification['fixture-turbowarp'].reused, 1)
  assert.equal(resumed.verification['fixture-turbowarp'].planned, 2)

  // Genuine failure before deadline exits 1 (never masked as 124)
  const failBeforeDeadline = runGate(fix, 'fail-deadline', ['--lanes', '1', '--tapes', 'act1-boss,smoke'], {
    MSIS3_CHECKPOINT_DIR: join(fix.root, 'cp-fail-dl'),
    MSIS3_DEADLINE_MS: String(Date.now() + 450),
    CP_TEST_OBSERVE_DELAY_MS: '600',
    CP_TEST_FAIL_STEM: 'fixture-turbowarp-act1-boss',
  })
  assert.equal(failBeforeDeadline.status, 1, failBeforeDeadline.output)
  assert.match(failBeforeDeadline.summary, /^gate fail-deadline: FAIL \(1 failures, stopped at deadline\)/m)

  // Worker-pool mid-flight deadline aborts the active worker cleanly without retry and exits 124
  await writeFile(join(fix.root, 'tools/replay/observe-worker.mjs'), `import {createInterface} from 'node:readline'
const rl=createInterface({input:process.stdin,crlfDelay:Infinity})
for await (const line of rl){
  if(!line.trim())continue
  await new Promise(done=>setTimeout(done,30000))
}
`)
  const poolDeadline = runGate(fix, 'pool-deadline', ['--lanes', '1', '--tapes', 'smoke'], {
    OBSERVE_SUBPROCESS: '0',
    MSIS3_DEADLINE_MS: String(Date.now() + 400),
  })
  assert.equal(poolDeadline.status, 124, poolDeadline.output)
  assert.doesNotMatch(poolDeadline.summary, /^RETRY /m)
  assert.match(poolDeadline.summary, /^gate pool-deadline: STOPPED \(deadline\)/m)

  // Verify atomic receipt shape on disk
  const entryDirs = readdirSync(join(fix.checkpointDir, 'entries'))
  assert.ok(entryDirs.length > 0)
  const receiptFile = readdirSync(join(fix.checkpointDir, 'entries', entryDirs[0])).find(name => name.endsWith('.receipt.json'))!
  const receipt = JSON.parse(readFileSync(join(fix.checkpointDir, 'entries', entryDirs[0], receiptFile), 'utf8')) as CheckpointReceipt
  assert.equal(receipt.version, CHECKPOINT_VERSION)
  assert.equal(receipt.status, 'passed')
  assert.equal(receipt.payload.encoding, 'gzip')
  assert.match(receipt.payload.rawSha256, /^[0-9a-f]{64}$/)
  assert.match(receipt.payload.gzipSha256, /^[0-9a-f]{64}$/)
})

test('multi-zone held L1 & L9 serialize counts, reuse across labels despite ephemeral map/tape paths & invalidate on map change', async t => {
  const fix = await syntheticFixture(t)
  const multiZone = join(fix.root, 'zones', 'multi')
  const multiNew = emptyZip('multi-new'), multiNewSha = sha(multiNew)
  const receiptDir = join(multiZone, 'evidence', 'builds', multiNewSha.slice(0, 12))
  for (const dir of [join(multiZone, 'tapes'), join(multiZone, 'builds'), receiptDir]) await mkdir(dir, {recursive: true})
  await writeFile(join(multiZone, 'manifest.json'), JSON.stringify({id: 'multi', zones: [{id: 'fixture'}], archives: [{profile: 'turbowarp', acts: [1, 2]}]}))
  await writeFile(join(multiZone, 'tapes', 'gate.json'), JSON.stringify({stepTapes: [], ownTapes: false}))
  await writeFile(join(multiZone, 'builds', 'multi-turbowarp.sb3'), multiNew)

  const writeMultiMap = async (targets: Record<string, string>) => {
    const map = JSON.stringify({targets}, null, 2) + '\n'
    const zones = [{id: 'fixture', index: 1, preset: {s3k_zone_index: 1}, compare: 'compare-fixture.json', compareSha256: sha(map), compareByteLength: Buffer.byteLength(map)}]
    const identity = {profile: 'turbowarp', acts: [1, 2], tier: 'max', zones}
    const receipt = JSON.stringify({...identity, zone: 'multi', archiveId: 'turbowarp', finalSha256: multiNewSha, shared: [], renamed: {fixture: targets}}, null, 2) + '\n'
    await writePointer(multiZone, 'turbowarp', {...identity, zonesReceiptSha256: sha(receipt), destination: 'builds/multi-turbowarp.sb3', sha256: multiNewSha, buildRunId: 'run-a-tk-a'})
    await writeFile(join(receiptDir, 'zones.json'), receipt)
    await writeFile(join(receiptDir, 'compare-fixture.json'), map)
  }
  await writeMultiMap({})

  const lockBase = join(fix.root, 'multi-count-conc')
  const log1 = join(fix.root, 'multi-1.ndjson')
  const r1 = runGate(fix, 'multi1', ['--lanes', '1,9', '--tapes', 'smoke'], {
    MSIS3_CHECKPOINT_DIR: fix.checkpointDir,
    CP_TEST_COUNT_LOCK: lockBase,
    CP_TEST_LOG: log1,
  }, 'multi')
  assert.equal(r1.status, 0, r1.output)
  assert.equal(Number(readFileSync(lockBase + '.peak', 'utf8')), 1)
  assert.equal(readCalls(log1).filter(c => c.tool === 'observe').length, 1)
  assert.equal(readCalls(log1).filter(c => c.tool === 'count').length, 2)

  // Resume with a new --label: ephemeral runDir/maps/compare-fixture.json & tapes/ paths differ, yet content hashes match -> full reuse!
  const log2 = join(fix.root, 'multi-2.ndjson')
  const r2 = runGate(fix, 'multi2', ['--lanes', '1,9', '--tapes', 'smoke'], {
    MSIS3_CHECKPOINT_DIR: fix.checkpointDir,
    MSIS3_RESUME: '1',
    CP_TEST_LOG: log2,
  }, 'multi')
  assert.equal(r2.status, 0, r2.output)
  assert.equal(readCalls(log2).length, 0)
  assert.equal(r2.verification['multi-turbowarp'].reused, 1)
  assert.match(r2.summary, /^coverage: planned 3, executed 0, reused 3, skipped 0 \| L1 0\/1 \(1 reused\), L9 0\/2 \(2 reused\)/m)

  // Changing the compare map invalidates held L1 observe checkpoint (while L9 size/count still match)
  await writeMultiMap({OldSprite: 'NewSprite'})
  const log3 = join(fix.root, 'multi-3.ndjson')
  const r3 = runGate(fix, 'multi3', ['--lanes', '1', '--tapes', 'smoke'], {
    MSIS3_CHECKPOINT_DIR: fix.checkpointDir,
    MSIS3_RESUME: '1',
    CP_TEST_LOG: log3,
  }, 'multi')
  assert.equal(r3.status, 0, r3.output)
  assert.equal(readCalls(log3).filter(c => c.tool === 'observe').length, 1)
  assert.equal(r3.verification['multi-turbowarp'].reused, 0)
})

test('SCRIPT_PATHS covers stepper-browser.mjs & verify/browser.ts and shared renderer fingerprint guards save/load', async t => {
  assert.ok(SCRIPT_PATHS.includes('tools/replay/stepper-browser.mjs'))
  assert.ok(SCRIPT_PATHS.includes('tools/verify/browser.ts'))

  const dir = await mkdtemp(join(tmpdir(), 'msis3-cp-scripts-'))
  t.after(() => rm(dir, {recursive: true, force: true}))
  await mkdir(join(dir, 'tools/replay'), {recursive: true})
  await mkdir(join(dir, 'tools/verify'), {recursive: true})
  await writeFile(join(dir, 'tools/replay/stepper-browser.mjs'), 'export const v = 1\n')
  await writeFile(join(dir, 'tools/verify/browser.ts'), 'export const lease = 1\n')

  const baseScripts = await hashScripts(dir)
  assert.equal(baseScripts.scripts['tools/replay/stepper-browser.mjs'], sha256('export const v = 1\n'))
  assert.equal(baseScripts.scripts['tools/verify/browser.ts'], sha256('export const lease = 1\n'))

  await writeFile(join(dir, 'tools/replay/stepper-browser.mjs'), 'export const v = 2\n')
  const afterStepper = await hashScripts(dir)
  assert.notEqual(afterStepper.scriptsSha256, baseScripts.scriptsSha256)

  await writeFile(join(dir, 'tools/replay/stepper-browser.mjs'), 'export const v = 1\n')
  await writeFile(join(dir, 'tools/verify/browser.ts'), 'export const lease = 2\n')
  const afterBrowser = await hashScripts(dir)
  assert.notEqual(afterBrowser.scriptsSha256, baseScripts.scriptsSha256)

  // shared renderer fingerprint covers every RENDERER_ENV_KEYS entry & matches probeBrowserRendererIdentity
  const tkDir = join(dir, 'stub-tk')
  await createStubToolkit(tkDir, '136.0.7103.25')
  const fpDefault = readRendererFingerprint({})
  for (const key of RENDERER_ENV_KEYS) {
    const fpChanged = readRendererFingerprint({[key]: 'override-val'})
    assert.equal(sameRendererFingerprint(fpDefault, fpChanged), false, 'expected renderer fingerprint change for ' + key)
  }
  const envSoft = {LIBGL_ALWAYS_SOFTWARE: '1', GALLIUM_DRIVER: 'llvmpipe'}
  const fpSoft = readRendererFingerprint(envSoft)
  const probed = probeBrowserRendererIdentity(tkDir, envSoft)
  assert.equal(sameRendererFingerprint(fpSoft, {
    glBackend: probed.glBackend, glArgs: probed.glArgs, glSync: probed.glSync, rendererEnv: probed.rendererEnv,
  }), true)

  // observe save/load reject stale renderer fingerprint in summary.identity.renderer
  const cpDir = join(dir, 'cp'), runDir = join(dir, 'run')
  await mkdir(runDir, {recursive: true})
  const arcA = join(dir, 'a.sb3'), arcB = join(dir, 'b.sb3')
  await writeFile(arcA, 'arc-a')
  await writeFile(arcB, 'arc-b')
  const aRef = {path: arcA, sha256: sha('arc-a')}, bRef = {path: arcB, sha256: sha('arc-b')}
  const env = sampleEnv({browser: sampleBrowser({...fpSoft})})
  const store = createCheckpointStore({dir: cpDir, resume: true, label: 'fp', env})
  const baseKey = buildObserveBaseKey({
    env, lane: 1, zone: 'fixture', hostZone: 'fixture', tape: 'smoke', left: 'new', right: 'pre',
    aSha256: aRef.sha256, bSha256: bRef.sha256,
    flags: {
      leftTapeSha256: sha('t'), rightTapeSha256: sha('t'), renameMapSha256: null, localStorageSha256: null,
      ignoreTarget: null, traceSounds: null, traceLocal: null, expect: 'on', refresh: null, jitter: null,
      simulationValues: null, simulationZone: null, otherFlags: [],
    },
    requiredExpect: [1, 1], maxDifferences: 400, ignorePattern: null, ignoreKinds: [], targetGroups: [],
    snapshot: null, gateClass: null, designed: null, waterPolicy: null, zonePolicySha256: sha('p'), hostPolicySha256: sha('p'),
  })
  const makeObservePayload = (renderer: unknown) => ({
    version: OBSERVE_OUT_VERSION,
    summary: {
      identical: true, ticks: 60,
      identity: {browser: {channel: 'chromium', version: env.browser.version}, renderer},
      runs: [{path: arcA, lastTick: 60, sha256: aRef.sha256}, {path: arcB, lastTick: 60, sha256: bRef.sha256}],
      finalState: {mode: 'play', deaths: 0, rings: 0, player_x: 0, player_y: 0, stage_ticks: 60},
      externalRequests: 0,
    },
    differences: [],
  })
  const meta = {name: 'L1 fixture/turbowarp/smoke', stem: 'fixture-turbowarp-smoke', lane: 1, zone: 'fixture', tape: 'smoke', left: 'new', right: 'pre', aSha256: aRef.sha256, bSha256: bRef.sha256}
  await assert.rejects(store.saveObserve({baseKey, tracesMode: 'none', meta, payload: makeObservePayload(fpDefault)}), /Invalid observe checkpoint payload/)
  const okReceipt = await store.saveObserve({baseKey, tracesMode: 'none', meta, payload: makeObservePayload(fpSoft)})
  assert.ok(await store.loadObserve({baseKey, neededTracesMode: 'none', a: aRef, b: bRef, stem: 'fixture-turbowarp-smoke', runDir, validatePayload: () => true}))

  // rewrite payload w/ stale renderer & valid hashes -> loadObserve must still reject it
  const staleRaw = Buffer.from(JSON.stringify(makeObservePayload(fpDefault)) + '\n', 'utf8')
  const staleGz = gzipSync(staleRaw)
  await writeFile(join(cpDir, okReceipt.payload.file), staleGz)
  const receiptFile = join(cpDir, 'entries', okReceipt.keyHash.slice(0, 2), okReceipt.keyHash + '.receipt.json')
  await writeFile(receiptFile, JSON.stringify({
    ...okReceipt,
    payload: {...okReceipt.payload, rawSha256: sha256(staleRaw), gzipSha256: sha256(staleGz), rawBytes: staleRaw.length, gzipBytes: staleGz.length},
  }, null, 2) + '\n')
  assert.equal(await store.loadObserve({baseKey, neededTracesMode: 'none', a: aRef, b: bRef, stem: 'fixture-turbowarp-smoke', runDir, validatePayload: () => true}), null)
})

test('L5 and L9 count checkpoints enforce exact tracked keys & matching protocol/window endpoints on both sides at save and load', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'msis3-cp-counts-'))
  t.after(() => rm(dir, {recursive: true, force: true}))
  const cpDir = join(dir, 'cp'), runDir = join(dir, 'run')
  await mkdir(runDir, {recursive: true})
  const arcA = join(dir, 'new.sb3'), arcB = join(dir, 'pre.sb3')
  await writeFile(arcA, 'new-archive')
  await writeFile(arcB, 'pre-archive')
  const aRef = {path: arcA, sha256: sha('new-archive')}, bRef = {path: arcB, sha256: sha('pre-archive')}
  const env = sampleEnv()
  const store = createCheckpointStore({dir: cpDir, resume: true, label: 'counts', env})

  const writeRawCheckpoint = async (kind: 'l5-count' | 'l9-count', key: Record<string, unknown>, keyHash: string, payload: unknown) => {
    const raw = Buffer.from(JSON.stringify(payload) + '\n', 'utf8')
    const gz = gzipSync(raw)
    const rel = join('entries', keyHash.slice(0, 2), keyHash + '.payload.json.gz')
    await mkdir(dirname(join(cpDir, rel)), {recursive: true})
    await writeFile(join(cpDir, rel), gz)
    const receipt: CheckpointReceipt = {
      version: CHECKPOINT_VERSION, kind, status: 'passed', keyHash,
      createdAt: new Date().toISOString(), label: 'tampered', name: kind, stem: kind,
      lane: kind === 'l5-count' ? 5 : 9, zone: 'fixture', tape: 'smoke', tracesMode: null,
      archives: {left: 'new', right: 'pre', aSha256: aRef.sha256, bSha256: bRef.sha256},
      payload: {file: rel, encoding: 'gzip', rawSha256: sha256(raw), gzipSha256: sha256(gz), rawBytes: raw.length, gzipBytes: gz.length},
      key,
    }
    await writeFile(join(cpDir, 'entries', keyHash.slice(0, 2), keyHash + '.receipt.json'), JSON.stringify(receipt, null, 2) + '\n')
  }

  const trackSpec = 'mode,player_x,rings'
  const makeCountSide = (archive: {path: string; sha256: string}, opts: {
    win?: {from: number; to: number} | null
    protoWin?: {from: number; to: number} | null
    ticks?: number
    track?: Record<string, unknown>
    omitWindowStats?: boolean
  } = {}) => {
    const ticks = opts.ticks ?? 60
    const protoWin = opts.protoWin === undefined ? opts.win : opts.protoWin
    return {
      archive: archive.path,
      archiveSha256: archive.sha256,
      protocol: {tape: '/t/smoke.json', ticks, ticksPerStep: 1, ...(protoWin ? {window: protoWin} : {}), expectChecked: 1},
      blocksPerStep: {mean: 12, p50: 11, p95: 24, max: 32},
      ...(opts.win && !opts.omitWindowStats ? {window: {...opts.win, steps: opts.win.to - opts.win.from + 1, blocksPerStep: {mean: 10, p50: 9, p95: 20, max: 28}}} : {}),
      state: {mode: 'play', x: 10, ticks},
      ...(opts.track ? {track: opts.track} : {}),
    }
  }
  const fullTrack = {mode: [[1, 60, 'play']], player_x: [[1, 60, 10]], rings: [[1, 60, 0]]}

  // L5 windowed: valid pair saves & loads; bad track sets or bad window/protocol fail both save and load
  const l5WinKey = buildL5CountKey({
    env, zone: 'fixture', id: 'turbowarp', tape: 'smoke',
    aSha256: aRef.sha256, bSha256: bRef.sha256,
    leftTapeSha256: sha('t'), rightTapeSha256: sha('t'),
    renameMapSha256: null, track: trackSpec, window: '10..50', zonePolicySha256: sha('p'),
  })
  const l5Meta = {name: 'L5 fixture/turbowarp/smoke', stem: 'count-l5', lane: 5, zone: 'fixture', tape: 'smoke', left: 'new', right: 'pre', aSha256: aRef.sha256, bSha256: bRef.sha256}
  const validL5Win = {
    a: makeCountSide(aRef, {win: {from: 10, to: 50}, track: fullTrack}),
    b: makeCountSide(bRef, {win: {from: 10, to: 50}, track: fullTrack}),
  }
  assert.equal(l5CountPayloadProblem(validL5Win, {key: l5WinKey.key, aSha256: aRef.sha256, bSha256: bRef.sha256}), null)

  const badL5Cases: Array<[string, unknown]> = [
    ['subset of tracked vars', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, track: {mode: [[1, 60, 'play']]}}),
      b: makeCountSide(bRef, {win: {from: 10, to: 50}, track: {mode: [[1, 60, 'play']]}}),
    }],
    ['extra tracked var', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, track: {...fullTrack, extra: [[1, 60, 1]]}}),
      b: makeCountSide(bRef, {win: {from: 10, to: 50}, track: {...fullTrack, extra: [[1, 60, 1]]}}),
    }],
    ['differing tracked values', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, track: fullTrack}),
      b: makeCountSide(bRef, {win: {from: 10, to: 50}, track: {...fullTrack, rings: [[1, 60, 5]]}}),
    }],
    ['whole-run stats without window stats on side a', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, omitWindowStats: true, track: fullTrack}),
      b: makeCountSide(bRef, {win: {from: 10, to: 50}, track: fullTrack}),
    }],
    ['mismatched window endpoints on side b', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, track: fullTrack}),
      b: makeCountSide(bRef, {win: {from: 10, to: 49}, protoWin: {from: 10, to: 50}, track: fullTrack}),
    }],
    ['mismatched protocol.window endpoints on side a', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, protoWin: {from: 11, to: 50}, track: fullTrack}),
      b: makeCountSide(bRef, {win: {from: 10, to: 50}, track: fullTrack}),
    }],
  ]
  for (const [label, badPayload] of badL5Cases) {
    await assert.rejects(
      store.save({kind: 'l5-count', ...l5WinKey, tracesMode: null, meta: l5Meta, payload: badPayload}),
      /Invalid l5-count checkpoint payload/,
      'L5 save should reject: ' + label,
    )
    await writeRawCheckpoint('l5-count', l5WinKey.key, l5WinKey.keyHash, badPayload)
    assert.equal(
      await store.loadL5Count({...l5WinKey, a: aRef, b: bRef, stemPrefix: 'l5-bad', runDir, needsWindowStats: true}),
      null,
      'L5 load should reject: ' + label,
    )
  }
  await store.save({kind: 'l5-count', ...l5WinKey, tracesMode: null, meta: l5Meta, payload: validL5Win})
  assert.ok(await store.loadL5Count({...l5WinKey, a: aRef, b: bRef, stemPrefix: 'l5-ok', runDir, needsWindowStats: true}))

  // L5 unwindowed rejects unexpected window
  const l5NoWinKey = buildL5CountKey({
    env, zone: 'fixture', id: 'turbowarp', tape: 'smoke',
    aSha256: aRef.sha256, bSha256: bRef.sha256,
    leftTapeSha256: sha('t'), rightTapeSha256: sha('t'),
    renameMapSha256: null, track: trackSpec, window: null, zonePolicySha256: sha('p'),
  })
  const unexpectedWinL5 = {
    a: makeCountSide(aRef, {win: {from: 10, to: 50}, track: fullTrack}),
    b: makeCountSide(bRef, {win: {from: 10, to: 50}, track: fullTrack}),
  }
  await assert.rejects(store.save({kind: 'l5-count', ...l5NoWinKey, tracesMode: null, meta: l5Meta, payload: unexpectedWinL5}), /Invalid l5-count/)
  await writeRawCheckpoint('l5-count', l5NoWinKey.key, l5NoWinKey.keyHash, unexpectedWinL5)
  assert.equal(await store.loadL5Count({...l5NoWinKey, a: aRef, b: bRef, stemPrefix: 'l5-unwin', runDir}), null)

  // L9 windowed (throughWindow true & false): reject whole-run-only stats & endpoint mismatches on either side
  const l9WinKey = buildL9CountKey({
    env, zone: 'fixture', hostZone: 'fixture', id: 'turbowarp', tape: 'smoke', left: 'new', right: 'pre',
    aSha256: aRef.sha256, bSha256: bRef.sha256,
    leftTapeSha256: sha('t'), rightTapeSha256: sha('t'),
    renameMapSha256: null, window: '10..50', throughWindow: true,
    zonePolicySha256: sha('p'), hostPolicySha256: sha('p'),
  })
  const l9Meta = {name: 'L9 cost fixture/turbowarp/smoke', stem: 'count-l9', lane: 9, zone: 'fixture', tape: 'smoke', left: 'new', right: 'pre', aSha256: aRef.sha256, bSha256: bRef.sha256}
  const validL9Win = {
    a: makeCountSide(aRef, {win: {from: 10, to: 50}, ticks: 50}),
    b: makeCountSide(bRef, {win: {from: 10, to: 50}, ticks: 50}),
  }
  assert.equal(l9CountPayloadProblem(validL9Win, {key: l9WinKey.key, aSha256: aRef.sha256, bSha256: bRef.sha256}), null)

  const badL9Cases: Array<[string, unknown]> = [
    ['whole-run stats without window on side b', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, ticks: 50}),
      b: makeCountSide(bRef, {win: {from: 10, to: 50}, ticks: 50, omitWindowStats: true}),
    }],
    ['missing protocol.window on side a', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, protoWin: null, ticks: 50}),
      b: makeCountSide(bRef, {win: {from: 10, to: 50}, ticks: 50}),
    }],
    ['mismatched window.from on side b', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, ticks: 50}),
      b: makeCountSide(bRef, {win: {from: 12, to: 50}, protoWin: {from: 10, to: 50}, ticks: 50}),
    }],
    ['throughWindow ticks mismatch on side a', {
      a: makeCountSide(aRef, {win: {from: 10, to: 50}, ticks: 60}),
      b: makeCountSide(bRef, {win: {from: 10, to: 50}, ticks: 50}),
    }],
  ]
  for (const [label, badPayload] of badL9Cases) {
    await assert.rejects(
      store.save({kind: 'l9-count', ...l9WinKey, tracesMode: null, meta: l9Meta, payload: badPayload}),
      /Invalid l9-count checkpoint payload/,
      'L9 save should reject: ' + label,
    )
    await writeRawCheckpoint('l9-count', l9WinKey.key, l9WinKey.keyHash, badPayload)
    assert.equal(
      await store.loadL9Count({...l9WinKey, a: aRef, b: bRef, leftStem: 'l9-a', rightStem: 'l9-b', runDir}),
      null,
      'L9 load should reject: ' + label,
    )
  }
  await store.save({kind: 'l9-count', ...l9WinKey, tracesMode: null, meta: l9Meta, payload: validL9Win})
  assert.ok(await store.loadL9Count({...l9WinKey, a: aRef, b: bRef, leftStem: 'l9-a', rightStem: 'l9-b', runDir}))

  // L9 unwindowed: valid whole-run saves & loads, unexpected window rejected at save and load
  const l9NoWinKey = buildL9CountKey({
    env, zone: 'fixture', hostZone: 'fixture', id: 'turbowarp', tape: 'smoke', left: 'new', right: 'pre',
    aSha256: aRef.sha256, bSha256: bRef.sha256,
    leftTapeSha256: sha('t'), rightTapeSha256: sha('t'),
    renameMapSha256: null, window: null, throughWindow: false,
    zonePolicySha256: sha('p'), hostPolicySha256: sha('p'),
  })
  const unexpectedWinL9 = {
    a: makeCountSide(aRef, {win: {from: 10, to: 50}}),
    b: makeCountSide(bRef, {win: {from: 10, to: 50}}),
  }
  await assert.rejects(store.save({kind: 'l9-count', ...l9NoWinKey, tracesMode: null, meta: l9Meta, payload: unexpectedWinL9}), /Invalid l9-count/)
  await writeRawCheckpoint('l9-count', l9NoWinKey.key, l9NoWinKey.keyHash, unexpectedWinL9)
  assert.equal(await store.loadL9Count({...l9NoWinKey, a: aRef, b: bRef, leftStem: 'l9-nw-a', rightStem: 'l9-nw-b', runDir}), null)
  const validL9NoWin = {a: makeCountSide(aRef), b: makeCountSide(bRef)}
  await store.save({kind: 'l9-count', ...l9NoWinKey, tracesMode: null, meta: l9Meta, payload: validL9NoWin})
  assert.ok(await store.loadL9Count({...l9NoWinKey, a: aRef, b: bRef, leftStem: 'l9-nw-a', rightStem: 'l9-nw-b', runDir}))
})
