// tools/gate/gate.mjs
// gate a change lane by lane: every archive players get against a frozen baseline, or freeze the current working inputs

import '../verify/entry.ts'
import {spawn, execFileSync} from 'node:child_process'
import {createInterface} from 'node:readline'
import {readFile, writeFile, appendFile, mkdir, readdir, link, access, rename} from 'node:fs/promises'
import {createHash} from 'node:crypto'
import {createRequire} from 'node:module'
import {resolve, join, dirname, basename} from 'node:path'
import {fileURLToPath} from 'node:url'
import {constants} from 'node:os'
import {toolkit,pythonEnv} from '../core/toolkit-root.mjs'
import {PROFILES} from '../core/engine.mjs'
import {ARCHIVE_LIMITS} from '../core/limits.mjs'
import {archiveId, ownedPath, pointerName, readPointer, receiptRoot} from '../core/archives.mjs'
import {OBSERVE_OUT_VERSION, OBSERVE_CRASH_EXIT, OBSERVE_SLOT_WAIT, OBSERVE_SLOT_TAKEN, OBSERVE_MISMATCH} from '../replay/tape.mjs'
import {mixedWebglRecoveryPlan, OBSERVE_CRASH_PREFIX, parseObserveCrashInfo} from '../replay/observe-core.mjs'
import {countOutcome, emptyOutcome, isSmokeTape, observedDigestProblem, certificationProblem as coveringProblem, structuralRequired, lateProblem, structuralVerdict, copyVerified, runTaskPool} from './gate-verification.ts'
import {bindZonesReceipt, bindCompareMap, MAX_DIFFERENCES, POLICY_DEFAULTS, POLICY_KEYS, PolicyCheck, comparisonLimit, hasDesignedChecks, applyCombinedExpectations, assertionProblem, waterPolicyRefusal, designedRefusal, designedListRefusal, zipEntries, isSonicOnlyTape, projectSonicOnlyTape} from './gate-policy.mjs'

// usage: --freeze DIR builds & certifies every archive of each zone from its working inputs into a baseline; --label NAME runs the lanes
// against one into OUT/gate/NAME/. flags, exit rules & the watchdog: tools/NOTES.md#USAGE
// ! every child run has a --run-timeout watchdog (default 30 min) that kills its process group; a run that timed out
//   or crashed runs once more & the retry is reported; every mismatch its first try found must show up again
// * a tape's expect block claims only the 60 fps gate archive: L1 checks it, L2, L3 & L4 pass observe --expect off
const USAGE = 'Use --freeze DIR [--zones a,b], or --label NAME with optional --pre, --out, --new, --zones, --tapes, --lanes, --tier, --jobs, --class, --ignore-pattern, --ignore-kind, --ignore-target, --rename-map, --trace-sounds, --tie-neighbours, --tie-match, --tie-tolerance, --tie-share, --tie-run, --jitter, --trace-cache and --run-timeout pairs and the --final, --tier-check, --allow-stale and --no-skip-identical switches'
const args = {}
const allowed = new Set(['freeze', 'label', 'out', 'pre', 'new', 'zones', 'tapes', 'lanes', 'tier', 'jobs', 'class', 'ignore-pattern', 'ignore-kind', 'ignore-target', 'rename-map', 'trace-sounds', 'tie-neighbours', 'tie-match', 'tie-tolerance', 'tie-share', 'tie-run', 'jitter', 'trace-cache', 'run-timeout'])
const switches = new Set(['build-focused', 'final', 'tier-check', 'allow-stale', 'no-skip-identical'])
for (let i = 2; i < process.argv.length; i += 2) {
  const name = process.argv[i]?.slice(2), value = process.argv[i + 1]
  if (process.argv[i]?.startsWith('--') && switches.has(name) && !Object.hasOwn(args, name)) { args[name] = true; i--; continue }
  if (!process.argv[i]?.startsWith('--') || !allowed.has(name) || value === undefined || value.startsWith('--') || Object.hasOwn(args, name)) throw new Error(USAGE)
  args[name] = value
}
if (Boolean(args.freeze) === Boolean(args.label)) throw new Error(USAGE)
if (args.freeze && Object.keys(args).some(name => !['freeze', 'zones', 'run-timeout'].includes(name))) throw new Error('--freeze takes only --zones and --run-timeout beside it')
const RUN_TIMEOUT_MINUTES = Number(args['run-timeout'] ?? 30)
if (!(RUN_TIMEOUT_MINUTES > 0)) throw new Error('--run-timeout takes a number of minutes above 0')
if (args.label && !/^[A-Za-z0-9._-]+$/.test(args.label)) throw new Error('--label must be a plain folder name')

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const sha = bytes => createHash('sha256').update(bytes).digest('hex')
const list = value => value?.split(',').map(item => item.trim()).filter(Boolean)
// a list flag that names nothing would gate nothing
for (const name of ['zones', 'tapes', 'lanes']) if (args[name] !== undefined && !list(args[name]).length) throw new Error('--' + name + ' names nothing')

// the lanes (the plan's gate table) & what each compares
const LANE_NAMES = {1: 'TW60 every tape', 2: 'scratch under its own clock', 3: 'display rate at 50, 75 & 144 Hz', 4: 'aspect 4:3 & 21:9', 5: 'vanilla scratch-vm tracks', 6: 'water reach', 8: 'build, certify & tiers', 9: 'totals & cost windows'}
// the build-time table names a renderer change may restructure, each zone's terrain tables under its policy's
// ignorePattern prefixes; every other name is compared
const terrainPattern = prefixes => prefixes.length ? '^(' + prefixes.join('|') + ')_terrain_(anim|base|patch|intro)(_|$)' : null
// the values a display-rate archive draws blended one tick behind & the options rows that differ by design
// (zones/hydrocity/README.md), plus the options clone count, excluded vs the 60 fps archive; a zone adds hfrBlended.
// s3k_boost_fx_age ages per drawn frame (engine/game.py boost_view) & s3k_view_[xy] copies the drawn camera, so both blend
// s3k_p2_player_[xy] is the cpu sidekick's blended place in the swap's record (engine/game.py SIDEKICK_BLEND)
const HFR_BLENDED = ['hfr_', 'menu_f_prev$', 'sonic_body_[xy]$', 'camera_[xy]$', 'player_[xy]$', 'obj_player_anchor_[xy]$', 'target_[xy]$', 's3k_water_visual_y$', 's3k_homing_fx_', 'obj_[xy]$', 'options_row$', 's3k_options_(down|up)$', 'clones:S3K Options$', 's3k_boost_fx_age$', 's3k_view_[xy]$', 's3k_p2_player_[xy]$']
// regex sources a name excluded by any of them matches
const either = (...sources) => sources.filter(Boolean).map(source => '(?:' + source + ')').join('|')
// snapshots every 7th tick at device scale 1; a differing sample within 1/16 stage px of a half pixel is a tie candidate
const SNAPSHOT_EVERY = 7, TIE_MARGIN = 0.0625
// a tape fails above this share of tied samples or this many tied samples in a row
const TIE_SHARE = Number(args['tie-share'] ?? 0.1), TIE_RUN = Number(args['tie-run'] ?? 12)
const REFRESH_RATES = [50, 75, 144]
const EXPECT_OFF = ['--expect', 'off']
const TRACKED = 'mode,player_x,player_y,rings,deaths,obj_boss_hp,stage_ticks'

// a manifest archive's id, as tools/build/build.mjs names it (tools/core/archives.mjs archiveId)
const entryId = ({profile, acts, tier, standalone}) => archiveId(PROFILES[profile], acts, tier, standalone)
// a zone folder whose manifest lists zones is the multi-zone project (zones/multi): it is gated only when --zones names
// it, each held zone's tapes on its archive against that zone's own archive under the build's compare map
const zoneDirs = (await readdir(join(root, 'zones'), {withFileTypes: true})).filter(entry => entry.isDirectory()).map(entry => entry.name)
const manifestOf = async zone => JSON.parse(await readFile(join(root, 'zones', zone, 'manifest.json'), 'utf8'))
const multiNames = new Set((await Promise.all(zoneDirs.map(async zone => (await manifestOf(zone)).zones ? [zone] : []))).flat())
const allZones = zoneDirs.filter(zone => !multiNames.has(zone))
const zones = list(args.zones) ?? allZones
for (const zone of zones) if (!zoneDirs.includes(zone)) throw new Error('Unknown zone ' + zone)
const baseManifests = Object.fromEntries(await Promise.all(zones.map(async zone => [zone, await manifestOf(zone)])))
const multis = zones.filter(zone => multiNames.has(zone))
const heldControlZones = [...new Set(multis.flatMap(zone => baseManifests[zone]?.zones?.map(entry => entry.id) ?? []))]
const extraManifestZones = heldControlZones.filter(zone => !baseManifests[zone])
const manifests = {...baseManifests, ...Object.fromEntries(await Promise.all(extraManifestZones.map(async zone => [zone, await manifestOf(zone)])))}
const idsOf = zone => manifests[zone].archives.map(entryId)
const heldOf = zone => manifests[zone]?.zones?.map(entry => entry.id) ?? []
// a multi-zone project's held-zone pairs take the build's own compare maps; --rename-map rides only its own tapes against
// the pre multi archive (a re-baseline of a held zone drops or renames names the project's own tapes see)

// the children running now: each leads its own process group (detached), so a watchdog can kill all it started; the
// gate kills every group it leaves behind when it exits, a signal included (a terminal's ctrl-c reaches the gate alone)
const running = new Set()
process.on('exit', () => { for (const child of running) try { process.kill(-child.pid, 'SIGKILL') } catch {} })
for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, () => process.exit(128 + constants.signals[signal]))
// retried runs' lines, for the summary (the gate's summary.txt once it exists) & the closing verdict
const retries = []
let retryLog = null
// one try of a node process in the checkout root; stdout & stderr go to log, and stdout alone is returned too
// past the watchdog it gets SIGTERM (playwright then closes observe's browser), & SIGKILL 10 s later, on its group
// * observe's wait for a same-user slot (its OBSERVE_SLOT_WAIT line) stops the clock & taking one (its
// OBSERVE_SLOT_TAKEN line) restarts it in full, so a gate beside other observes never times a run out for queueing
function attempt (argv, log) {
  return new Promise(done => {
    const child = spawn(process.execPath, argv, {cwd: root, stdio: ['ignore', 'pipe', 'pipe'], detached: true})
    running.add(child)
    const mismatches = []
    let output = '', stdout = '', partial = '', timer = null, timedOut = false
    const group = signal => { try { process.kill(-child.pid, signal) } catch {} }
    const arm = () => { clearTimeout(timer); timer = setTimeout(() => { timedOut = true; group('SIGTERM'); setTimeout(() => group('SIGKILL'), 10000).unref() }, RUN_TIMEOUT_MINUTES * 60000) }
    // decoded as streams, so a character split between two buffers stays whole
    child.stdout.setEncoding('utf8').on('data', text => { output += text; stdout += text })
    child.stderr.setEncoding('utf8').on('data', text => {
      output += text
      const lines = (partial + text).split('\n')
      partial = lines.pop()
      for (const line of lines) if (line.startsWith(OBSERVE_SLOT_WAIT)) clearTimeout(timer); else if (line.startsWith(OBSERVE_SLOT_TAKEN)) arm(); else if (line.startsWith(OBSERVE_MISMATCH)) mismatches.push(line)
    })
    child.on('error', error => { output += String(error) })
    child.on('close', async (code, signal) => { clearTimeout(timer); running.delete(child); await writeFile(log, output); done({code, signal, timedOut, output, stdout, mismatches}) })
    arm()
  })
}
// why a try failed by accident (a timeout, a signal, observe's browser crash), or null for a result or a real failure
const accident = (argv, {code, signal, timedOut, output}) => timedOut ? 'timeout after ' + RUN_TIMEOUT_MINUTES + ' min'
  : signal ? 'killed by ' + signal : argv[0] === 'tools/replay/observe.mjs' && code === OBSERVE_CRASH_EXIT ? 'browser crashed (' + tail(output) + ')' : null
// mixed live/cached explicit WebGL crashes retry once in a fresh Chromium process w/ --trace-cache off & exact hit check
function retryStrategy (argv, first, digests = null) {
  if (argv[0] !== 'tools/replay/observe.mjs' || first.code !== OBSERVE_CRASH_EXIT || first.timedOut || first.signal) return null
  const plan = mixedWebglRecoveryPlan(argv, first.output, digests)
  if (plan) return plan
  const info = parseObserveCrashInfo(first.output)
  if (info ? info.crashClass === 'webgl' && info.mixed : first.output.includes(OBSERVE_CRASH_PREFIX)) {
    return {refusal: 'Invalid browser crash evidence or mismatched cached archive'}
  }
  return null
}
const readableMismatch = line => { try { return Number.isInteger(JSON.parse(line.slice(OBSERVE_MISMATCH.length)).tick) } catch { return false } }
// why a try's mismatch lines refuse its result, or null. the retry must report every one the first try did, so it can't
// turn one into a pass; the verdict & policy judge any others
function mismatchRefusal ({mismatches, code}, earlier = []) {
  const unreadable = mismatches.findIndex(line => !readableMismatch(line))
  if (unreadable >= 0) return 'unreadable mismatch line: ' + mismatches[unreadable].slice(0, 200)
  const again = new Set(mismatches), lost = earlier.filter(line => !again.has(line))
  if (lost.length) return lost.length + ' of ' + earlier.length + ' mismatches on try 1 did not reproduce, the first ' + lost[0].slice(OBSERVE_MISMATCH.length)
  return mismatches.length && code === 0 ? 'exited as identical after ' + mismatches[0] : null
}
// a run: one try, & one more after an accident, its first log kept as <log>.try1; an accident on the retry too, or a
// refused mismatch report, is the run's reason (failure); a retry is reported either way
async function run (argv, log, digests = null, execute = attempt) {
  async function tryRun (number, runArgv) {
    const send = command => execute(command, log, digests, {fresh: number > 1})
    const outputIndex = runArgv.indexOf('--out') + 1
    if (!outputIndex) return send(runArgv)
    const destination = runArgv[outputIndex], dir = destination + '.try' + number
    await mkdir(dir)
    const path = join(dir, basename(destination)), command = [...runArgv]
    command[outputIndex] = path
    return {...await send(command), path}
  }
  const first = await tryRun(1, argv), why = accident(argv, first), unfit = mismatchRefusal(first)
  if (!why || unfit) return {...first, reason: unfit}
  const recovery = retryStrategy(argv, first, digests)
  if (recovery?.refusal) return {...first, code: 2, reason: recovery.refusal}
  const retryArgv = recovery ? recovery.argv : argv
  await rename(log, log + '.try1')
  const second = await tryRun(2, retryArgv), again = accident(retryArgv, second)
  const refused = mismatchRefusal(second, first.mismatches), kept = first.mismatches.length
  const detail = recovery ? ' [' + recovery.label + ']' : ''
  const line = 'RETRY ' + basename(log, '.log') + ': ' + why + detail + (kept ? ' after ' + kept + ' mismatch(es)' : '') + '; the retry ' + (again ? 'failed too: ' + again : refused ? 'was refused, below' : (kept ? 'found them all & ' : '') + 'ran to its result, below')
  retries.push(line)
  console.log(line)
  if (retryLog) await appendFile(retryLog, line + '\n')
  // a refused retry that also broke names its own error first
  const broke = again ?? (refused && second.code > 1 ? tail(second.output) : null)
  return {...second, reason: [broke, refused].filter(Boolean).join('; ') || null}
}
// a failed run's thrown error line, else its last lines
const tail = (text, lines = 3) => (text.split('\n').findLast(line => /\bError: /.test(line)) ?? text.trim().split('\n').slice(-lines).join(' ')).trim().slice(0, 400)
// a failed run's reason: its accident on the retry, else its own error
const failure = result => result.reason ?? tail(result.output)

// only a completed child promotes its result and any snapshot siblings to the public run paths; an observe result names
// the digests its two runs must report (the selected pair's), so a result of other bytes is never promoted
async function readOutput (result, json, digests, tracesMode = 'none') {
  const observer = digests.length === 2
  if (result.reason || result.timedOut || result.signal || (result.code !== 0 && !(observer && result.code === 1))) throw new Error(failure(result) || 'child exited ' + result.code)
  const raw = await readFile(result.path, 'utf8').catch(error => {
    if (error.code !== 'ENOENT') throw error
    throw new Error('no result from this attempt (' + (failure(result) || 'exit ' + result.code) + ')')
  })
  const data = JSON.parse(raw)
  if (observer && (data.version !== OBSERVE_OUT_VERSION || typeof data.summary?.identical !== 'boolean' || result.code !== Number(!data.summary.identical))) throw new Error('Observer result disagrees with its version or exit status')
  if (!observer && data.archiveSha256 !== digests[0]) throw new Error('Counter archive differs from the selected digest ' + digests[0])
  const moved = observer && observedDigestProblem(data.summary, digests)
  if (moved) throw new Error(moved)
  if (observer) {
    const {ticks, runs: [a, b], terminalReference} = data.summary
    if (!Number.isSafeInteger(ticks) || ticks < 1 || [a,b].some(run => !Number.isSafeInteger(run.lastTick) || run.lastTick < ticks)) {
      throw new Error('Observer run ended before tape end or lacks terminal ticks')
    }
    if (a.lastTick !== b.lastTick || terminalReference) {
      if (a.clock !== 'tick' || a.refresh !== 50 || b.clock !== 'real' || b.ticksPerStep !== 1 ||
          a.lastTick !== ticks + 1 || b.lastTick !== ticks || terminalReference?.tick !== a.lastTick ||
          terminalReference.row?.t !== a.lastTick) throw new Error('Unverified terminal simulation step')
    }
  }
  if (observer && tracesMode !== 'none') {
    const trace = data.traces?.[0]
    if (!trace?.initial?.vars || !Array.isArray(trace.ticks) || !trace.ticks.length) {
      throw new Error('Observer result is missing a complete trace for --traces ' + tracesMode)
    }
    if (typeof data.summary?.ticks === 'number' && !(trace.ticks.at(-1)?.t >= data.summary.ticks)) {
      throw new Error('Observer trace ended at tick ' + trace.ticks.at(-1)?.t + ', before tape end ' + data.summary.ticks)
    }
  }
  const dir = dirname(result.path)
  for (const name of await readdir(dir)) await link(join(dir, name), join(dirname(json), name))
  return data
}

// the archive of one zone & id from a source: the build pointer (readPointer checks schema & sha; returns its run id) or
// a folder of archives (a --freeze folder's archives/) w/ exactly one match & any shas.txt agreeing. an id w/ no file &
// no shas.txt line throws an error marked absent (the folder predates the profile); other failures are unmarked
async function pick (source, zone, id) {
  if (source === 'latest') {
    const {pointer, path} = await readPointer(join(root, 'zones', zone), id)
    return {path, sha256: pointer.sha256, runId: pointer.buildRunId, zones: pointer.zones, zonesReceiptSha256: pointer.zonesReceiptSha256, id}
  }
  const dir = await access(join(source, 'archives')).then(() => join(source, 'archives'), () => source)
  const pattern = new RegExp('^' + zone + '-' + id + '-([0-9a-f]{12})\\.sb3$')
  const names = (await readdir(dir).catch(() => { throw new Error('no archive folder ' + dir) })).filter(name => pattern.test(name))
  const shas = await readFile(join(source, 'shas.txt'), 'utf8').then(text => text.split('\n').map(line => line.split(/\s+/)), () => [])
  if (names.length !== 1) throw Object.assign(new Error((names.length ? names.length + ' archives match ' : 'no archive matches ') + zone + '-' + id + '-<12 hex>.sb3 in ' + dir + (names.length ? ': ' + names.join(', ') : '')), {absent: !names.length && !shas.some(([, name]) => pattern.test(name ?? ''))})
  const path = join(dir, names[0]), sha256 = sha(await readFile(path))
  if (!sha256.startsWith(pattern.exec(names[0])[1])) throw new Error(path + ' does not hash to its name')
  const recorded = shas.find(([, name]) => name === names[0])?.[0]
  if (recorded !== undefined && recorded !== sha256) throw new Error(path + ' differs from ' + join(source, 'shas.txt'))
  return {path, sha256, id}
}

// build a zone (one build run, so every pointer shares its run id), then certify it; certify keeps or restores its own
// structural export & leaves older ones alone
async function buildZone (zone, logs, ids) {
  const flags = ids.flatMap(id => ['--archive', id])
  const built = await run(['tools/build/build.mjs', '--zone', zone, ...flags], join(logs, 'build-' + zone + '.log'))
  return built.code === 0 ? null : 'build ' + zone + ' FAILED: ' + failure(built)
}
async function certifyZone (zone, logs) {
  const certified = await run(['tools/certify/certify.mjs', '--zone', zone], join(logs, 'certify-' + zone + '.log'))
  return certified.code === 0 ? null : 'certify ' + zone + ' FAILED: ' + failure(certified)
}
// each picked archive's structural evidence: the zone's latest certification must be certified, from the archives' build
// run, & hold a verified final record (tools/certify/verify-final.ts) naming the archive's exact bytes; a skipped certify counts
// only when its owned receipt still covers them under the toolkit live now (read afresh, never the process's cached one)
async function certificationProblem (zone, latest, bytes) {
  const rules = await import('../certify/certification-profile.mjs'), {readIdentity} = await import('../core/toolkit.mjs')
  return coveringProblem({zoneRoot: join(root, 'zones', zone), names: idsOf(zone).map(pointerName).sort(), latest, bytes, liveToolkit: await readIdentity()}, rules)
}

async function structuralOf (zone, picked) {
  const bytes = await readFile(join(root, 'zones', zone, 'evidence', 'latest-certification.json')).catch(() => null)
  const latest = bytes && JSON.parse(bytes)
  const stale = latest?.status === 'structurally-certified'
    ? await certificationProblem(zone, latest, bytes).catch(error => 'cannot verify certification: ' + error.message)
    : null
  return Object.fromEntries(Object.entries(picked).map(([id, archive]) => {
    const record = latest?.profileVerification?.[id], cut = value => String(value).slice(0, 12)
    const problem = !latest ? 'no certification receipt' : latest.status !== 'structurally-certified' ? 'latest certification ' + latest.status
      : stale ?? (latest.buildRunId !== archive.runId ? 'certified run ' + cut(latest.buildRunId) + ', archive run ' + cut(archive.runId)
      : !record ? 'no final verification record' : record.status !== 'verified' ? 'final verification ' + record.status
      : record.finalSha256 !== archive.sha256 ? 'certified ' + cut(record.finalSha256) + ', not this archive' : null)
    return [id, problem ? {problem} : {receipt: join(latest.runRoot, 'receipt.json'), finalSha256: record.finalSha256, compiledSha256: record.compiledSha256, graph: record.graph?.counts ?? null, static: record.static?.counts ?? null}]
  }))
}
const structuralLine = entry => entry.problem ?? 'structurally certified, final ' + entry.finalSha256.slice(0, 12) + ' compiled ' + entry.compiledSha256.slice(0, 12) + ', static ' + (entry.static ? entry.static.warning + ' warnings ' + entry.static.info + ' info' : 'not counted')

// a zone whose every build pointer already carries the run id a build would stamp now (tools/build/build-inputs.mjs
// zoneBuildRunId) keeps its archives; a missing or unreadable pointer, a --replicate build's or a run id the closure
// walk cannot compute (the build then fails w/ the reason) rebuilds
async function buildPlan(zone, ids) {
  const {zoneBuildRunId} = await import('../build/build-inputs.mjs')
  const runId = await zoneBuildRunId(zone)
  const missing = []
  for (const id of ids) {
    const picked = await readPointer(join(root,'zones',zone), id).catch(() => null)
    if (!picked || picked.pointer.buildRunId !== runId || picked.pointer.zones?.some(entry => entry.source))
      missing.push(id)
  }
  return {missing, kept: missing.length ? null : runId}
}

async function freshRun(zone, ids = idsOf(zone)) {
  try { return (await buildPlan(zone, ids)).kept } catch { return null }
}

// recheck the owned receipt and every final hash before reusing a certification
async function covered(zone, kept) {
  if (!kept) return false
  const entries = await Promise.all(idsOf(zone).map(async id => {
    const {pointer} = await readPointer(join(root, 'zones', zone), id)
    return [id, {runId: pointer.buildRunId, sha256: pointer.sha256}]
  }))
  const records = await structuralOf(zone, Object.fromEntries(entries))
  return entries.every(([id]) => records[id]?.receipt)
}

// builds and certification share one memory allocation, including on resume
async function buildZones (names, logs) {
  const order = [...names.filter(zone => multiNames.has(zone)), ...names.filter(zone => !multiNames.has(zone))]
  const results = {}, seconds = since => Math.round((Date.now() - since) / 1000)
  for (const zone of order) {
    const started = Date.now(), ids = idsOf(zone)
    const {kept, missing} = await buildPlan(zone, ids).catch(() => ({kept: null, missing: ids}))
    const failure = kept ? null : await buildZone(zone, logs, missing), build = seconds(started)
    if (failure) { results[zone] = {failed: failure, build}; continue }
    const at = Date.now(), reused = await covered(zone, kept).catch(() => false)
    const failed = reused ? null : await certifyZone(zone, logs).catch(error => 'certify ' + zone + ' FAILED: ' + error.message)
    results[zone] = {failed, kept, build, certify: seconds(at), reused}
  }
  return results
}
const timing = ({kept, build, certify, reused}) => (kept ? 'build skipped, pointers at run ' + kept.slice(0, 12) : 'build ' + build + ' s') + (reused ? ', certification verified from receipt' : certify === undefined ? '' : ', certify ' + certify + ' s')

if (args.freeze) {
  const dir = resolve(args.freeze)
  const git = (...argv) => execFileSync('git', argv, {cwd: root, encoding: 'utf8'}).trimEnd()
  const source = {source: 'working-tree', head: git('rev-parse', 'HEAD'), dirty: Boolean(git('status', '--porcelain'))}
  if (await access(join(dir, 'shas.txt')).then(() => true, () => false)) throw new Error(join(dir, 'shas.txt') + ' exists; a baseline is frozen once')
  await mkdir(join(dir, 'archives'), {recursive: true})
  const artifacts = [], shas = [], started = Date.now(), results = await buildZones(zones, dir)
  for (const zone of zones) if (results[zone].failed) console.error(results[zone].failed + ' (' + timing(results[zone]) + ')')
  if (zones.some(zone => results[zone].failed)) process.exit(1)
  // * a frozen archive must be the exact bytes its zone's certification verified; none is copied until all are
  const picks = {}, uncertified = []
  for (const zone of zones) {
    picks[zone] = {}
    for (const id of idsOf(zone)) picks[zone][id] = await pick('latest', zone, id)
    const structural = await structuralOf(zone, picks[zone])
    for (const id of idsOf(zone)) if (structural[id].problem) uncertified.push(zone + '-' + id + ': ' + structural[id].problem); else picks[zone][id].certification = structural[id]
  }
  for (const line of uncertified) console.error('NOT CERTIFIED ' + line)
  if (uncertified.length) process.exit(1)
  for (const zone of zones) {
    console.log('built & certified ' + zone + ' (' + timing(results[zone]) + ')')
    for (const id of idsOf(zone)) {
      const {path, sha256, runId, certification} = picks[zone][id]
      artifacts.push({zone, id, file: basename(path), sha256, buildRunId: runId, certification})
      // * a copy that does not hash to the certified pick throws before shas.txt marks the baseline complete
      await copyVerified(path, join(dir, 'archives', basename(path)), sha256)
      shas.push(sha256 + '  ' + basename(path))
    }
  }
  await writeFile(join(dir, 'working-inputs.json'), JSON.stringify({...source, artifacts}, null, 2) + '\n')
  await writeFile(join(dir, 'shas.txt'), shas.sort((a, b) => a.slice(66) < b.slice(66) ? -1 : 1).join('\n') + '\n')
  console.log(shas.length + ' archives frozen in ' + dir + ' in ' + Math.round((Date.now() - started) / 1000) + ' s')
  process.exit(0)
}

// a zone's tapes (probe tapes are one-off, gate.json is the policy)
const tapesIn = async zone => (await readdir(join(root, 'zones', zone, 'tapes'))).filter(name => name.endsWith('.json') && !name.startsWith('probe-') && name !== 'gate.json').map(name => name.slice(0, -5)).sort()
// what is wrong w/ a policy's values: a value of the wrong shape, an object key it does not take, a tape or archive id
// the zone lacks, or a designed key that names no held zone's tape
async function policyProblems (zone, policy) {
  const manifest = await manifestOf(zone), tapes = await tapesIn(zone), ids = manifest.archives.map(entryId)
  const held = Object.fromEntries(await Promise.all((manifest.zones ?? []).map(async entry => [entry.id, await tapesIn(entry.id)])))
  return new PolicyCheck(zone, ids, tapes, held).runAll(policy)
}

// each chosen zone's & each held zone's policy; a missing file leaves the defaults & a warning
const policyZones = [...new Set([...zones, ...multis.flatMap(heldOf)])], unpoliced = new Set()
const policies = Object.fromEntries(await Promise.all(policyZones.map(async zone => {
  const path = join(root, 'zones', zone, 'tapes', 'gate.json')
  const text = await readFile(path, 'utf8').catch(error => { if (error.code === 'ENOENT') return null; throw error })
  if (text === null) { unpoliced.add(zone); return [zone, {...POLICY_DEFAULTS}] }
  const policy = JSON.parse(text), unknown = Object.keys(policy).filter(key => !POLICY_KEYS.includes(key))
  if (unknown.length) throw new Error(path + ' has unknown keys ' + unknown.join(', '))
  const problems = await policyProblems(zone, policy)
  if (problems.length) throw new Error(path + ': ' + problems.join('; '))
  return [zone, {...POLICY_DEFAULTS, ...policy}]
})))
await (await import('../core/toolkit.mjs')).checkToolkitDistribution()
const policyWarnings = [...unpoliced].map(zone => 'WARNING zones/' + zone + '/tapes/gate.json is missing: ' + zone + ' runs the default step tapes (' + POLICY_DEFAULTS.stepTapes.join(', ') + ') and is not gated on --final scale 2 tapes, cost windows, water reach or the water32 class, a vanilla pair, its terrain or blended names' + (multiNames.has(zone) ? ' or its own tapes' : ''))
// a zone's ignored names: --ignore-pattern, else its terrain tables (a multi-zone project holds its held zones' too)
const patternOf = zone => args['ignore-pattern'] ?? terrainPattern([...policies[zone].ignorePattern, ...heldOf(zone).flatMap(held => policies[held].ignorePattern)])
const hfrPatternOf = zone => '^(' + [...HFR_BLENDED, ...policies[zone].hfrBlended, ...heldOf(zone).flatMap(held => policies[held].hfrBlended)].join('|') + ')'

if (args.tier !== undefined && !['fast', 'acceptance', 'soak'].includes(args.tier)) throw new Error('--tier takes fast, acceptance or soak')
if (args.final && args.tier === 'fast') throw new Error('--final cannot use the fast smoke tier')
const tier = args.tier ?? null
const fullFinal = args.final && tier === null
const skipIdentical = !args['no-skip-identical']
const defaultLanes = tier === 'fast' ? [1, 3, 8, 9] : Object.keys(LANE_NAMES).map(Number)
const lanes = (list(args.lanes) ?? defaultLanes).map(Number)
if (lanes.some(lane => !LANE_NAMES[lane])) throw new Error('--lanes takes ' + Object.keys(LANE_NAMES).join(', '))
const jobs = Math.min(1, Number(args.jobs ?? 1))
if (!Number.isInteger(jobs) || jobs < 1) throw new Error('--jobs must be a positive integer')
if (args.class !== undefined && !['I0', 'water32'].includes(args.class)) throw new Error('--class takes I0 or water32')
// observe's trace cache (tools/replay/observe.mjs) & count-blocks' result cache serve every run whose inputs match a stored
// run, so a frozen baseline's runs play once; --trace-cache off plays every run
if (args['trace-cache'] !== undefined && !['on', 'off'].includes(args['trace-cache'])) throw new Error('--trace-cache takes on or off')
if (!(TIE_SHARE >= 0 && TIE_SHARE <= 1) || !(Number.isInteger(TIE_RUN) && TIE_RUN >= 1)) throw new Error('--tie-share takes a share from 0 to 1 and --tie-run a positive integer')
if (!args.pre && !args.out) throw new Error('--label needs --pre or --out')
const out = resolve(args.out ?? join(args.pre, '..', '..')), pre = resolve(args.pre ?? join(out, 'pre', 'g0'))
const newSource = args.new === undefined || args.new === 'latest' ? 'latest' : resolve(args.new)
const runDir = join(out, 'gate', args.label)
// a run folder holds one run, so reach-check never reads an older run's traces
if ((await readdir(runDir).catch(() => [])).length) throw new Error(runDir + ' already holds a run; pick another --label')
await mkdir(runDir, {recursive: true})
const userKinds = list(args['ignore-kind']) ?? []
// every observe run takes the filters & the observer's tie options as given, and a new-vs-pre pair the rename map (the
// other pairs compare archives of one vocabulary)
// the tie flags ride only with a snapshot run, since observe refuses them without a tie margin (the hfr-vs-60 fps pair takes none)
const passedOf = names => names.flatMap(name => args[name] === undefined ? [] : ['--' + name, args[name]])
const passed = passedOf(['ignore-target', 'trace-sounds', 'trace-cache']), passedTies = passedOf(['tie-neighbours', 'tie-match', 'tie-tolerance', 'tie-share', 'tie-run'])
const renameMap = args['rename-map'] === undefined ? [] : ['--rename-map', resolve(args['rename-map'])]

// the tapes of each zone, limited by --tapes
// a multi-zone project plays its held zones' tapes, and its own when its policy says ownTapes
const tapeZones = [...new Set([...zones.filter(zone => !multiNames.has(zone)), ...multis.flatMap(heldOf)])]
const tapesOf = Object.fromEntries(await Promise.all([...tapeZones.map(async zone => [zone, await tapesIn(zone)]), ...multis.map(async zone => [zone, policies[zone].ownTapes ? await tapesIn(zone) : []])]))
const tapeFilter = list(args.tapes)
for (const name of tapeFilter ?? []) if (!Object.values(tapesOf).some(names => names.includes(name))) throw new Error('No zone has tape ' + name)
const chosen = (zone, names = tapesOf[zone]) => names.filter(name => tapesOf[zone].includes(name) && (!tapeFilter || tapeFilter.includes(name)))
const tapePath = (zone, tape) => join(root, 'zones', zone, 'tapes', tape + '.json')

let failures = 0
const summary = join(runDir, 'summary.txt')
const note = async (line, failed = false) => { if (failed) failures++; console.log(line); await appendFile(summary, line + '\n') }
retryLog = summary
await note('gate ' + args.label + ': ' + JSON.stringify({...args, lanes, zones, jobs, pre, new: newSource, out: runDir, patterns: Object.fromEntries(zones.map(zone => [zone, patternOf(zone)])), ignoreKind: userKinds.join(','), snapshot: SNAPSHOT_EVERY, tieMargin: TIE_MARGIN, tieShare: TIE_SHARE, tieRun: TIE_RUN}))
for (const line of policyWarnings) await note(line)

// L8 first, so the other lanes read the archives it builds when --new is latest: the very picks it checked (selections,
// a failed pick kept as its error), never a second read of the pointers
if (args['build-focused']) {
  if (newSource !== 'latest' || lanes.join(',') !== '1' || zones.length !== 1 || args.final || args['tier-check'])
    throw new Error('Focused rebuild requires one zone and only lane 1')
  const zone = zones[0]
  if (!await freshRun(zone, ['turbowarp'])) {
    const failed = await buildZone(zone, runDir, ['turbowarp'])
    if (failed) throw new Error(failed)
  }
}
const zoneBuilds = lanes.includes(8) ? await buildZones(zones, runDir) : {}, selections = {}
if (lanes.includes(8)) for (const zone of zones) {
  if (zoneBuilds[zone].failed) { await note('L8 ' + zoneBuilds[zone].failed + ' (' + timing(zoneBuilds[zone]) + ')', true); continue }
  await note('L8 build & certify ' + zone + ' ok (' + timing(zoneBuilds[zone]) + ')')
  const certifiable = {}, selected = selections[zone] = {}
  for (const id of idsOf(zone)) {
    const built = selected[id] = await pick('latest', zone, id).catch(error => ({error}))
    if (!built.error) certifiable[id] = built
    const before = await pick(pre, zone, id).catch(error => ({error}))
    if (!built.error && before.error?.absent && multiNames.has(zone)) { await note('L8 ' + zone + '-' + id + ': built ' + built.sha256.slice(0, 12) + ', no pre archive'); continue }
    if (built.error || before.error) { await note('L8 ' + zone + '-' + id + ': MISSING ' + (built.error ?? before.error).message, true); continue }
    const same = built.sha256 === before.sha256
    await note('L8 ' + zone + '-' + id + ': ' + (same ? 'identical' : 'changed') + ' | built ' + built.sha256.slice(0, 12) + ' pre ' + before.sha256.slice(0, 12), !same && args.class === 'I0')
  }
  for (const [id, entry] of Object.entries(await structuralOf(zone, certifiable))) await note('L8 ' + zone + '-' + id + ' structure: ' + (entry.problem ? 'NOT CERTIFIED ' : '') + structuralLine(entry), Boolean(entry.problem))
}

// every archive a chosen lane reads (under --class I0 every archive of the chosen zones), from both sides; a missing one
// stops the gate before any lane runs
const LANE_ARCHIVES = {1: id => id === 'turbowarp', 2: id => id.startsWith('scratch-'), 3: id => id === 'turbowarp-hfr' || id === 'turbowarp', 4: id => id.startsWith('turbowarp-hfr-'), 5: (id, zone) => id === 'turbowarp' || id === policies[zone].vanillaPair?.id, 9: () => true}
const archives = {new: {}, pre: {}}, missing = []
for (const zone of zones) for (const id of idsOf(zone)) {
  if (!lanes.some(lane => LANE_ARCHIVES[lane]?.(id, zone)) && !(args['tier-check'] || lanes.includes(8) || args.class === 'I0')) continue
  for (const [side, source] of [['new', newSource], ['pre', pre]]) {
    try {
      const kept = side === 'new' && source === 'latest' ? selections[zone]?.[id] : undefined
      if (kept?.error) throw kept.error
      const sideArchives = archives[side][zone] ??= {}
      sideArchives[id] = kept ?? await pick(source, zone, id)
    } catch (error) {
      // a profile the zone adds has no pre archive yet (no file & no shas.txt line); its lanes compare it against the
      // zone's own new archives only, & a multi-zone project w/o a pre archive skips its own tapes. any other pre failure
      // (two matches, a hash or shas.txt mismatch) is a missing archive
      if (side === 'pre' && error.absent && multiNames.has(zone)) continue
      if (side === 'pre' && error.absent && id !== 'turbowarp') await note('archive ' + zone + '-' + id + ': no pre archive (a new profile)')
      else missing.push(side + ' ' + error.message)
    }
  }
}
// a multi-zone project's held-zone L1 & L9 comparisons use each held zone's same-build new 60 fps standalone archive
const loadedHeldControls = new Set()
for (const zone of multis) for (const held of heldOf(zone)) {
  if (tier === 'fast' || !lanes.some(lane => [1, 9].includes(lane)) || archives.new[held]?.turbowarp) continue
  try {
    const kept = newSource === 'latest' ? selections[held]?.turbowarp : undefined
    if (kept?.error) throw kept.error
    ;(archives.new[held] ??= {}).turbowarp = kept ?? await pick(newSource, held, 'turbowarp')
    loadedHeldControls.add(held)
  } catch (error) { missing.push('new ' + error.message) }
}
for (const zone of zones) for (const [id, archive] of Object.entries(archives.new[zone] ?? {})) {
  const before = archives.pre[zone]?.[id]
  await note('archive ' + zone + '-' + id + ': new ' + archive.sha256 + ' ' + archive.path + ' | pre ' + (before?.sha256 ?? '-') + ' ' + (before?.path ?? ''))
  if (args.class === 'I0' && before && archive.sha256 !== before.sha256 && !lanes.includes(8)) await note('I0 ' + zone + '-' + id + ': archive changed', true)
}
for (const held of loadedHeldControls) {
  const archive = archives.new[held].turbowarp
  await note('archive ' + held + '-turbowarp (held control): new ' + archive.sha256 + ' ' + archive.path)
}
// * the build pointers the gate reads for a zone must come from one build run (a failed run leaves older ones behind);
//   the run id hashes the build's inputs, so unchanged inputs keep the zone's id & changed ones need a whole build
const mixed = newSource !== 'latest' ? [] : zones.flatMap(zone => {
  const runs = Object.groupBy(Object.entries(archives.new[zone] ?? {}), ([, archive]) => archive.runId ?? 'none')
  return Object.keys(runs).length > 1 ? [zone + ' pointers come from ' + Object.keys(runs).length + ' build runs (build the zone in one run): ' + Object.entries(runs).map(([run, entries]) => entries.map(([id]) => pointerName(id)).join(', ') + ' run ' + run.slice(0, 12)).join('; ')] : []
})
// * w/o lane 8 nothing rebuilt a zone, so its pointers must still carry the run id the checkout's sources hash to now
//   (freshRun); held standalone controls loaded outside --zones are checked even when lane 8 rebuilt multi; --allow-stale opts out
const staleZones = newSource !== 'latest' || lanes.includes(8) || args['allow-stale'] || missing.length || mixed.length ? [] : zones
const staleHeld = newSource !== 'latest' || args['allow-stale'] || missing.length || mixed.length ? [] : [...loadedHeldControls]
const stale = [
  ...(await Promise.all(staleZones.map(async zone => await freshRun(zone, args['build-focused'] ? ['turbowarp'] : idsOf(zone)) ? [] : [zone + ' was built from other sources than the checkout holds now (build the zone, add lane 8 or pass --allow-stale)']))).flat(),
  ...(await Promise.all(staleHeld.map(async held => await freshRun(held, ['turbowarp']) ? [] : [held + ' (held control) was built from other sources than the checkout holds now (build ' + held + ' or pass --allow-stale)']))).flat(),
]
if (missing.length || mixed.length || stale.length) {
  for (const line of missing) await note('MISSING archive: ' + line, true)
  for (const line of mixed) await note('MIXED build runs: ' + line, true)
  for (const line of stale) await note('STALE build: ' + line, true)
  await note('gate ' + args.label + ': FAIL (' + failures + ' failures)')
  process.exit(1)
}
const has = (zone, id) => Boolean(archives.new[zone]?.[id] && archives.pre[zone]?.[id])
const short = archive => archive.sha256.slice(0, 12)

const clip = value => { const text = JSON.stringify(value); return text?.length > 120 ? text.slice(0, 119) + '~' : text }
// the share of tied samples & the longest run of consecutive tied samples, as observe reports them
function tieStats (summaryRecord) {
  const ties = summaryRecord.snapshotTies
  return ties?.count ? {count: ties.count, share: ties.share, longest: ties.longestRun} : null
}

// class water32: the 32 px cell tiler against the 128 px chunk tiler at a moving water line; a differing pair passes
// when every difference is a snapshot taken between two resting levels (engine/compose.py --water) whose canvases
// differ only inside the band at the line. band geometry: tools/NOTES.md#insideWaterBand
function insideWaterBand (box, {line, camera, scale}) {
  const depth = -camera[1] - 180, top = 32 * Math.ceil(line / 32), bottom = 128 * Math.floor(line / 128) + 128
  return box.y0 >= Math.floor(scale * (top - depth)) && box.y1 < Math.ceil(scale * (bottom - depth))
}
// the snapshot differences of a pair
const waterShots = d => d.differences.filter(x => x.kind === 'snapshot')
// why a pair is not a candidate for class water32 (its differences are not all snapshots between two resting levels), or null
const waterRefusal = (d, spec) => waterPolicyRefusal(d, spec.zone, policies[spec.zone])
// the levels an act's water line rests at: every level of a snapped line, else its top & its deepest level
function restingLevels (water, act) {
  const ys = water[act].levels.map(level => level.y)
  return water[act].snap ? ys : [water[act].top ?? Math.min(...ys), Math.max(...ys)]
}
// the box of canvas pixels where two snapshots differ, or null when they match
function differingBox (a, b) {
  let box = null
  for (let y = 0; y < a.height; y++) for (let x = 0; x < a.width; x++) {
    const i = (y * a.width + x) * 4
    if (a.data.readUInt32LE(i) === b.data.readUInt32LE(i)) continue
    box = box ? {x0: Math.min(box.x0, x), y0: Math.min(box.y0, y), x1: Math.max(box.x1, x), y1: Math.max(box.y1, y)} : {x0: x, y0: y, x1: x, y1: y}
  }
  return box
}
// why one snapshot difference is not a resting-level pair differing only in the water band, or null; vars are the values at its tick
async function waterShotRefusal (shot, vars, {water, PNG}, spec) {
  const act = Number(vars.s3k_act ?? 1)
  if (!water[act]) return 'tick ' + shot.tick + ' act ' + act + ' has no water table'
  const line = -Number(vars.s3k_water_visual_y), levels = restingLevels(water, act).toSorted((a, b) => a - b)
  if (!levels.some((level, i) => i && levels[i - 1] < line && line < level)) return 'tick ' + shot.tick + ' water line ' + line + ' rests'
  const dump = join(runDir, 'dump-' + spec.stem + '-' + shot.tick)
  const dumpResult = await observe({...spec, stem: 'dump-' + spec.stem + '-' + shot.tick, extra: [...spec.extra ?? [], '--snapshot-dump', String(shot.tick)]})
  if (dumpResult.error) return dumpResult.error
  const [a, b] = await Promise.all(['a', 'b'].map(async side => PNG.sync.read(await readFile(dump + '.json.' + side + '-' + shot.tick + '.png'))))
  const box = differingBox(a, b)
  if (!box) return 'tick ' + shot.tick + ' snapshot dump had no differing pixels'
  if (!insideWaterBand(box, {line, camera: [Number(vars.camera_x), Number(vars.camera_y)], scale: spec.scale ?? 1})) return 'tick ' + shot.tick + ' differs at ' + JSON.stringify(box) + ' outside the band'
  return null
}
async function water32 (d, spec) {
  const refusal = waterRefusal(d, spec)
  if (refusal) return refusal
  const trace = d.traces?.[0]
  if (!trace?.initial?.vars || !Array.isArray(trace.ticks) || !trace.ticks.length ||
      (typeof d.summary?.ticks === 'number' && !(trace.ticks.at(-1)?.t >= d.summary.ticks))) {
    return 'missing complete trace for water32'
  }
  const {water} = JSON.parse(execFileSync('uv', ['run', 'engine/compose.py', '--water', spec.zone], {env: pythonEnv, cwd: root, encoding: 'utf8', maxBuffer: 2 ** 28}))
  const {PNG} = createRequire(join(toolkit, 'package.json'))('pngjs')
  const vars = {...trace.initial.vars}, at = new Map(trace.ticks.map(row => [row.t, row]))
  let tick = 0
  for (const shot of waterShots(d)) {
    while (tick < shot.tick) Object.assign(vars, at.get(++tick)?.v ?? {})
    const refused = await waterShotRefusal(shot, vars, {water, PNG}, spec)
    if (refused) return refused
  }
  return null
}

const sonicOnlyTapes = new Map()
// scratch already fixes sonic alone; remove only that redundant selector from the generated tape copy
async function tapeForArchive (zone, tape, archive, file = tapePath(zone, tape)) {
  if (!archive.id.startsWith('scratch-')) return file
  if (sonicOnlyTapes.has(file)) return sonicOnlyTapes.get(file)
  const source = JSON.parse(await readFile(file, 'utf8'))
  const {changed, tape: projectedTape} = projectSonicOnlyTape(source, file)
  if (!changed) return file
  const projected = join(runDir, 'tapes', zone + '-' + tape + '-sonic-only.json')
  await mkdir(dirname(projected), {recursive: true})
  await writeFile(projected, JSON.stringify(projectedTape, null, 2) + '\n')
  sonicOnlyTapes.set(file, projected)
  return projected
}

// persistent observe worker pool: reuses one chromium browser & warm loaded archive pages across comparisons, falling
// back transparently to tools/replay/observe.mjs subprocesses when observe-worker.mjs is absent (e.g. unit test stubs)
async function createObservePool (limit) {
  const script = join(root, 'tools', 'replay', 'observe-worker.mjs')
  const enabled = process.env.OBSERVE_SUBPROCESS !== '1' && await access(script).then(() => true, () => false)
  if (!enabled) return null
  const slotCap = Number(process.env.OBSERVE_SLOTS ?? 3)
  const maxWorkers = Math.max(1, Math.min(limit, Number.isInteger(slotCap) && slotCap >= 1 ? slotCap : 3))
  const warmCap = Number(process.env.OBSERVE_WARM_PAGES ?? 2)
  const workers = new Set(), retiring = new Set(), idle = [], waiters = []
  let nextId = 1, reserved = 0, closed = false

  function removeWorker (worker) {
    clearTimeout(worker.idleTimer)
    workers.delete(worker)
    const idx = idle.indexOf(worker)
    if (idx >= 0) idle.splice(idx, 1)
  }

  function killWorker (worker) {
    removeWorker(worker)
    try { process.kill(-worker.child.pid, 'SIGKILL') } catch {}
    running.delete(worker.child)
  }

  function spawnWorker () {
    const child = spawn(process.execPath, ['tools/replay/observe-worker.mjs'], {cwd: root, stdio: ['pipe', 'pipe', 'pipe'], detached: true})
    running.add(child)
    const rl = createInterface({input: child.stdout, crlfDelay: Infinity})
    const worker = {child, rl, warmShas: [], pending: null, stderr: '', dead: false}
    child.stderr.on('data', bytes => { worker.stderr += bytes })
    rl.on('line', line => {
      if (!worker.pending) return
      let reply
      try { reply = JSON.parse(line) } catch { return }
      if (reply.id !== worker.pending.id) return
      if (reply.event === 'mismatch') { worker.pending.mismatches.push(String(reply.line)); return }
      if (reply.event !== undefined) {
        if (reply.line) worker.pending.events.push(reply.line)
        if (reply.event === 'slot-wait') worker.pending.pause()
        else if (reply.event === 'slot-taken') worker.pending.arm()
        return
      }
      const done = worker.pending.resolve
      worker.pending = null
      done({code: reply.code, signal: null, timedOut: false, stdout: reply.stdout ?? '', output: reply.output ?? ''})
    })
    const failPending = (code, signal, reason) => {
      worker.dead = true
      removeWorker(worker)
      running.delete(child)
      if (worker.pending) {
        const done = worker.pending.resolve
        worker.pending = null
        done({code, signal, timedOut: false, stdout: '', output: (worker.stderr + '\n' + reason).trim()})
      }
    }
    // a child that started ends in close, once its last events are read
    child.on('error', error => { if (child.pid === undefined) failPending(OBSERVE_CRASH_EXIT, null, String(error)); else worker.stderr += error + '\n' })
    child.on('close', (code, signal) => failPending(code ?? OBSERVE_CRASH_EXIT, signal, 'observe worker exited unexpectedly'))
    workers.add(worker)
    return worker
  }

  function pickIdle (shas) {
    const match = idle.findIndex(worker => shas.some(hash => worker.warmShas.includes(hash)))
    const worker = idle.splice(match >= 0 ? match : 0, 1)[0]
    clearTimeout(worker.idleTimer)
    return worker
  }

  function acquire (shas, {fresh = false} = {}) {
    if (!fresh && idle.length) return Promise.resolve(pickIdle(shas))
    if (workers.size + reserved < maxWorkers) return Promise.resolve(spawnWorker())
    if (fresh && idle.length) {
      const stale = idle.shift()
      clearTimeout(stale.idleTimer)
      reserved++
      return retire(stale).then(() => { reserved--; return spawnWorker() })
    }
    return new Promise(resolve => waiters.push({shas, fresh, resolve}))
  }

  function release (worker) {
    if (closed || worker.dead) { killWorker(worker); return }
    if (waiters.length) {
      const match = waiters.findIndex(w => !w.fresh && w.shas.some(hash => worker.warmShas.includes(hash)))
      const next = waiters.splice(match >= 0 ? match : 0, 1)[0]
      if (next.fresh) {
        reserved++
        void retire(worker).then(() => { reserved--; next.resolve(spawnWorker()) })
      } else next.resolve(worker)
    } else {
      idle.push(worker)
      // concurrent pools can each hold an idle browser while another worker waits for the last slot
      worker.idleTimer = setTimeout(() => retire(worker), 15000)
    }
  }

  function runAttempt (argv, log, shas, {fresh = false} = {}) {
    return acquire(shas, {fresh}).then(worker => new Promise(done => {
      const id = nextId++
      let timer = null, settled = false
      const events = [], mismatches = []
      worker.stderr = ''
      const finish = async result => {
        if (settled) return
        settled = true
        clearTimeout(timer)
        timer = null
        await writeFile(log, mismatches.slice(0, 400).map(line => line + '\n').join('') + result.output)
        if (result.timedOut || result.signal || result.code === OBSERVE_CRASH_EXIT || result.code === 2 || worker.dead) {
          killWorker(worker)
          if (waiters.length && !closed && workers.size + reserved < maxWorkers) {
            const next = waiters.shift()
            next.resolve(spawnWorker())
          }
        } else {
          for (const hash of shas) {
            const at = worker.warmShas.indexOf(hash)
            if (at >= 0) worker.warmShas.splice(at, 1)
            worker.warmShas.unshift(hash)
          }
          if (worker.warmShas.length > warmCap) worker.warmShas.length = warmCap
          release(worker)
        }
        done({...result, mismatches})
      }
      const pause = () => { clearTimeout(timer); timer = null }
      const arm = () => {
        clearTimeout(timer)
        if (settled) return
        timer = setTimeout(() => {
          if (!worker.pending || worker.pending.id !== id) return
          const timeOut = () => {
            worker.pending = null
            const output = [...events, worker.stderr].filter(Boolean).join('\n')
            finish({code: null, signal: 'SIGTERM', timedOut: true, stdout: '', output})
          }
          // the dead worker's pipe can still hold a mismatch event, so read it to its end first
          worker.pending.resolve = timeOut
          setTimeout(() => {
            if (settled) return
            // ! a pipe still open may hold a mismatch nobody read, so this line refuses the run
            mismatches.push(OBSERVE_MISMATCH + 'the timed-out worker kept its output open, so its mismatches are unknown')
            timeOut()
          }, 5000).unref()
          killWorker(worker)
        }, RUN_TIMEOUT_MINUTES * 60000)
      }
      worker.pending = {id, resolve: finish, pause, arm, events, mismatches}
      arm()
      worker.child.stdin.write(JSON.stringify({id, argv: argv.slice(1)}) + '\n')
    }))
  }

  const exec = (argv, log, shas) => run(argv, log, shas, runAttempt)

  function retire (worker) {
    removeWorker(worker)
    if (worker.dead || worker.child.exitCode !== null || worker.child.signalCode !== null) return Promise.resolve()
    const exit = new Promise(done => {
      const timer = setTimeout(() => { killWorker(worker); done() }, 5000)
      worker.child.once('close', () => { clearTimeout(timer); done() })
      try { worker.child.stdin.end() } catch { killWorker(worker); clearTimeout(timer); done() }
    })
    retiring.add(exit)
    exit.then(() => retiring.delete(exit))
    return exit
  }

  async function close () {
    closed = true
    for (const worker of workers) retire(worker)
    await Promise.all(retiring)
  }

  return {exec, close}
}

const observePool = await createObservePool(jobs)

// a sprite that waits on a sound (sound_playuntildone) gives false sound-start differences: a thread-handoff restart,
// or a waited sound ending near the last tick. each archive's waiting sprites are read once
const waitsOnSound = target => Object.values(target.blocks).some(block => block?.opcode === 'sound_playuntildone')
async function selectedBytes (archive) {
  const bytes = await readFile(archive.path)
  if (sha(bytes) !== archive.sha256) throw new Error('Selected archive changed: ' + archive.path)
  return bytes
}
const waitingOf = new Map()
function waitingSprites (archive) {
  if (!waitingOf.has(archive.path)) waitingOf.set(archive.path, selectedBytes(archive).then(async bytes => {
    const zip = await createRequire(join(toolkit, 'package.json'))('jszip').loadAsync(bytes)
    const json = JSON.parse(await zip.file('project.json').async('string'))
    return new Set(json.targets.filter(target => !target.isStage && waitsOnSound(target)).map(target => target.name))
  }))
  return waitingOf.get(archive.path)
}
// why a pair's --trace-sounds (a zone policy's traceSounds or the flag) is refused: a sprite it names waits on a sound
// in an archive the pair runs; null when none does
async function waitingTraced (options, archives) {
  const at = options.indexOf('--trace-sounds')
  if (at < 0) return null
  const traced = options[at + 1].split(',').map(name => name.trim()).filter(Boolean)
  for (const archive of archives) {
    const waiting = await waitingSprites(archive), named = traced.filter(name => waiting.has(name))
    if (named.length) return 'refused: --trace-sounds names ' + named.join(', ') + ', which waits on a sound (sound_playuntildone) in ' + basename(archive.path)
  }
  return null
}

// one observe comparison -> its json & log; returns the parsed output or an error line
async function observe ({stem, zone, tape, tapeFile, a, b, right, designed, pattern: names = patternOf(zone), kinds = userKinds, snapshot = true, scale = 1, tracesMode = 'none', extra = []}) {
  const refused = await waitingTraced([...passed, ...extra], [a, b]).catch(error => 'trace-sounds check failed: ' + error.message)
  if (refused) return {error: refused}
  const json = join(runDir, stem + '.json')
  const input = await tapeForArchive(zone, tape, a, tapeFile ?? undefined)
  const groups = [designed].flat().flatMap(entry => entry?.targets ? [entry.targets] : [])
  const argv = ['tools/replay/observe.mjs', '--zone', zone, '--tape', input, '--artifact', a.path, '--compare', b.path, '--max-differences', String(comparisonLimit(designed)), '--traces', tracesMode, ...(names ? ['--ignore-pattern', names] : []),
    ...(kinds.length ? ['--ignore-kind', [...new Set(kinds)].join(',')] : []), ...passed, ...(groups.length ? ['--target-groups', JSON.stringify(groups)] : []), ...(right === 'pre' ? renameMap : []), ...extra,
    ...(snapshot ? ['--snapshot', String(SNAPSHOT_EVERY), '--snapshot-scale', String(scale), '--snapshot-tie-margin', String(TIE_MARGIN), ...passedTies] : []), '--out', json]
  const log = join(runDir, stem + '.log')
  const result = observePool ? await observePool.exec(argv, log, [a.sha256, b.sha256]) : await run(argv, log, [a.sha256, b.sha256])
  try { return await readOutput(result, json, [a.sha256, b.sha256], tracesMode) } catch (error) { return {error: 'observe failed: ' + error.message} }
}

const expectDisabled = extra => {
  const at = (extra ?? []).indexOf('--expect')
  return at >= 0 && extra[at + 1] === 'off'
}
const countExpectFields = tape => Object.values(tape?.expect ?? {}).reduce((sum, fields) => sum + Object.keys(fields ?? {}).length, 0)
const expectCountCache = new Map()
function expectCountOf (file) {
  if (!expectCountCache.has(file)) expectCountCache.set(file, readFile(file, 'utf8').then(text => countExpectFields(JSON.parse(text))))
  return expectCountCache.get(file)
}
async function requiredExpectOf (spec) {
  if (expectDisabled(spec.extra)) return null
  const leftFile = spec.tapeFile ?? tapePath(spec.zone, spec.tape)
  const compareAt = (spec.extra ?? []).indexOf('--compare-tape')
  const rightFile = compareAt >= 0 ? spec.extra[compareAt + 1] : leftFile
  return Promise.all([expectCountOf(leftFile), expectCountOf(rightFile)])
}

// the pair's first difference, or 'identical'
function differenceLine (s) {
  const f = s.firstDifference
  return s.identical ? 'identical' : f ? 'DIFFERS at tick ' + f.tick + ' ' + (f.kind ?? '') + ' ' + (f.name ?? 'layer ' + f.layer) + ' ' + clip(f.a) + ' -> ' + clip(f.b) : 'DIFFERS'
}
// the line for a designed tape's differences & whether they fail the pair
function designedPart (d, designed) {
  const refusal = Array.isArray(designed) ? designedListRefusal(d, designed) : designedRefusal(d, designed)
  return {line: refusal ? 'designed refused: ' + refusal : 'designed: ' + [designed].flat().map(entry => entry.why).join('; '), failed: Boolean(refusal)}
}
// the line for class water32's verdict on a differing pair & whether it fails the pair
async function waterPart (d, spec) {
  const reason = await water32(d, spec)
  return {line: reason ? 'water32 refused: ' + reason : 'water32 accepted', failed: Boolean(reason)}
}
// the end state, the names that differ & the snapshot record
function endParts (d) {
  const s = d.summary, end = s.finalState, shot = s.runs[0].snapshot, parts = []
  parts.push('end ' + end.mode + ' deaths ' + end.deaths + ' rings ' + end.rings + ' (' + end.player_x + ',' + end.player_y + ') ticks ' + end.stage_ticks)
  if (!s.identical && d.differingTicks) parts.push(Object.keys(d.differingTicks).length + ' names differ')
  if (shot) parts.push(shot.samples + ' snapshots ' + shot.canvas.join('x') + (shot.hq ? ' hq' : '') + ' at scale ' + shot.scale)
  return parts
}
// the lines for the ties, external requests & a storage difference, & whether any fails the pair
function guardParts (s, spec) {
  const parts = []
  let failed = false
  const ties = tieStats(s)
  if (ties) {
    const capped = ties.share > TIE_SHARE || ties.longest > TIE_RUN
    parts.push((capped ? 'TIE CAP ' : '') + ties.count + ' ties, share ' + ties.share.toFixed(3) + ', longest run ' + ties.longest)
    failed ||= capped
  }
  if (s.externalRequests !== 0) { parts.push('EXTERNAL REQUESTS ' + s.externalRequests); failed = true }
  if (!(spec.kinds ?? userKinds).includes('storage') && JSON.stringify(s.localStorage?.[0] ?? null) !== JSON.stringify(s.localStorage?.[1] ?? null)) { parts.push('STORAGE DIFFERS ' + clip(s.localStorage[0]) + ' -> ' + clip(s.localStorage[1])); failed = true }
  return {parts, failed}
}
// the differences by kind & sprite or variable, for a quick read of what moved
async function classifyDifferences (d, spec) {
  if (!d.differences?.length) return
  const by = {}
  for (const x of d.differences) { const key = x.kind + ':' + (x.kind === 'picture' || x.kind === 'render' ? String(x.a ?? x.b).split('|')[0] : x.name); by[key] = (by[key] ?? 0) + 1 }
  await appendFile(join(runDir, 'classify.txt'), spec.stem + ' | ' + Object.entries(by).map(([key, count]) => key + ' x' + count).join(' ') + '\n')
}
// each archive under test's gated comparisons by its path: the smoke tapes' (an act's included) apart from every other
// tape's; the observer's digests bind each pair to the selected bytes (readOutput)
const outcomes = new Map()
const recordOutcome = (spec, result) => countOutcome(outcomes, spec.a, spec.tape, result)
// one summary line per comparison: the result, the end state, the snapshot record & ties, then both archives' shas
async function pair (spec) {
  const shas = ' | ' + spec.left + ' ' + short(spec.a) + ' ' + spec.right + ' ' + short(spec.b)
  if (skipIdentical && spec.skipIfIdentical && (spec.tracesMode ?? 'none') === 'none' && spec.a.sha256 === spec.b.sha256 && !renameMap.length && !spec.designed) {
    recordLane(spec.lane, 'skipped')
    recordOutcome(spec, 'skipped')
    await note(spec.name + ': skipped (same archive sha)' + shas)
    return {summary: {identical: true, skipped: true}}
  }
  recordLane(spec.lane, 'executed')
  const d = await observe(spec)
  if (d.error) { recordOutcome(spec, 'failed'); await note(spec.name + ': ' + d.error + shas, true); return null }
  const s = d.summary
  const parts = [differenceLine(s)]
  let failed = !s.identical
  const requiredExpect = await requiredExpectOf(spec)
  const assertionError = assertionProblem(s, requiredExpect)
  if (assertionError) {
    parts.push('assertions failed: ' + assertionError)
    failed = true
  } else {
    if (spec.designed && (failed || hasDesignedChecks(spec.designed))) {
      const designed = designedPart(d, spec.designed)
      parts.push(designed.line)
      failed = designed.failed
    }
    if (failed && !spec.designed && args.class === 'water32' && spec.snapshot !== false) {
      const water = await waterPart(d, spec)
      parts.push(water.line)
      failed = water.failed
    }
  }
  const guards = guardParts(s, spec)
  parts.push(...endParts(d), ...guards.parts)
  recordOutcome(spec, failed || guards.failed)
  await note(spec.name + ': ' + parts.join(' | ') + shas, failed || guards.failed)
  await classifyDifferences(d, spec)
  return d
}

// the pre side of a count-blocks pair reads the tape & tracks in the new vocabulary under --rename-map
const preRenamed = side => side === 'pre' ? renameMap : []
// a count-blocks run (vanilla scratch-vm) of one tape on one archive
async function counted (stem, zone, tape, archive, extra, tapeFile = null) {
  const json = join(runDir, stem + '.json')
  const input = await tapeForArchive(zone, tape, archive, tapeFile ?? undefined)
  const result = await run(['tools/replay/count-blocks.mjs', archive.path, '--tape', input, ...extra, ...(args['trace-cache'] === undefined ? [] : ['--cache', args['trace-cache']]), '--out', json], join(runDir, stem + '.log'))
  try { return await readOutput(result, json, [archive.sha256]) } catch (error) { return {error: 'count-blocks failed: ' + error.message} }
}

const refreshOf = rate => ['--refresh', String(rate), ...(args.jitter === undefined ? [] : ['--jitter', args.jitter]), ...EXPECT_OFF]
// a display-rate archive tick for tick against its 60 fps archive, w/o the blended names, drawn rows & saved values;
// title tapes stay out (the SMOOTH MOTION row moves their cursor paths & saved keys), & a multi-zone project plays a
// held zone's tape from a copy that presets the zone (tapeFile)
function icecapSimulation (zone) {
  const index = heldOf(zone).indexOf('icecap') + 1
  if (zone !== 'icecap' && !index) return []
  return ['--simulation-values', 'icz_entry_board_x,icz_entry_board_y,icz_entry_snow_offset',
    ...(index ? ['--simulation-zone', String(index)] : [])]
}
const LANE_PRIORITY = {1: 1, 2: 1, 3: 2, 4: 3, 5: 3, 9: 3}
const tracesModeFor = (zone, id, tape, hostZone = zone) => {
  if (args.class === 'water32') return 'full'
  if (lanes.includes(5) && policies[zone]?.vanillaPair?.id === id && policies[zone]?.vanillaPair?.tape === tape) return 'full'
  if (lanes.includes(6) && [zone, hostZone].some(z => policies[z]?.water?.reach || (multiNames.has(z) && heldOf(z).some(h => policies[h]?.water?.reach)))) return 'reach'
  return 'none'
}
const hfrPair = (zone, tapeZone, tape, rate, {label = '', tapeFile = null} = {}) => ({lane: 3, name: 'L3 ' + zone + '/turbowarp-hfr/' + label + tape + ' @' + rate + ' Hz vs turbowarp', stem: zone + '-turbowarp-hfr-' + label.replace('/', '-') + tape + '-' + rate + '-vs-turbowarp', zone: tapeZone, tape, tapeFile,
  a: archives.new[zone]['turbowarp-hfr'], b: archives.new[zone].turbowarp, left: 'hfr', right: 'tw60', pattern: either(patternOf(zone), hfrPatternOf(zone)), kinds: [...userKinds, 'render', 'picture', 'storage'], snapshot: false,
  tracesMode: tracesModeFor(tapeZone, 'turbowarp-hfr', tape, zone), extra: [...refreshOf(rate), ...icecapSimulation(zone)]})
// the comparisons each lane plans, executes & skips, plus which requested tapes matched any lane
const tasks = []
const laneCounts = Object.fromEntries(Object.keys(LANE_NAMES).map(Number).map(lane => [lane, {planned: 0, executed: 0, skipped: 0}]))
const plannedTapes = new Set()
const planLane = (lane, count = 1) => { laneCounts[lane].planned += count }
const recordLane = (lane, status) => { if (lane && laneCounts[lane]) laneCounts[lane][status]++ }
const planTape = tape => { if (tape) plannedTapes.add(tape) }
const queue = (lane, task) => { planLane(lane, 1); tasks.push({priority: LANE_PRIORITY[lane] ?? 2, steps: task}) }
// w/ trace cache on, a group runs sequentially in one pool slot; w/ cache off, each step queues on its own
const queueGroup = (lane, steps) => {
  if (args['trace-cache'] === 'off') for (const step of steps) queue(lane, step)
  else if (steps.length) { planLane(lane, steps.length); tasks.push({priority: LANE_PRIORITY[lane] ?? 2, steps}) }
}
// work a later lane reports in its own order runs in the pool w/ the comparisons, after them; later(work) queues it &
// returns its result's promise
function later (work) {
  let settle
  const result = new Promise(resolve => { settle = resolve })
  tasks.push({priority: 3, steps: async () => settle(await work())})
  return result
}
// a zone policy's traced sound starts & sprite locals ride w/ its L1 pairs; a held zone's tapes on a multi-zone project
// trace the held zone's sprites under the names the project gives them (its compare map's targets, old -> new, as the
// held zone's run is renamed); --trace-sounds, passed to every run, replaces the policy's sprites
function traceOf (zone, targets = {}) {
  const {traceSounds: sounds, traceLocals: locals} = policies[zone], named = sprite => targets[sprite] ?? sprite
  return [...(args['trace-sounds'] === undefined && sounds.length ? ['--trace-sounds', sounds.map(named).join(',')] : []),
    ...(locals.length ? ['--trace-local', locals.map(local => named(local.slice(0, local.indexOf('.'))) + local.slice(local.indexOf('.'))).join(',')] : [])]
}
const nonSoak = (zone, names = tapesOf[zone]) => tier === 'soak' || tapeFilter ? names : names.filter(name => !policies[zone].soakTapes.includes(name))
const ratesForTier = () => tier === 'fast' ? [144] : REFRESH_RATES
// a scratch archive of two acts runs non-soak tapes (standalone runs smoke/title/code under acceptance); 1-act runs smoke
const actsOf = (zone, id) => manifests[zone].archives.find(entry => entryId(entry) === id).acts
const scratchTapesFor = (zone, id) => {
  if (tier === 'fast' || actsOf(zone, id).length <= 1) return ['smoke']
  const pool = nonSoak(zone)
  if (tier === 'acceptance' && id.endsWith('-standalone')) {
    return pool.filter(name => isSmokeTape(name) || name.startsWith('title-') || name.includes('-code'))
  }
  return pool
}
const l1TapesFor = zone => tier === 'fast'
  ? (multiNames.has(zone) ? nonSoak(zone) : tapesOf[zone].filter(isSmokeTape))
  : nonSoak(zone)
const l3TapesFor = zone => tier === 'fast'
  ? (multiNames.has(zone) ? nonSoak(zone) : tapesOf[zone].filter(isSmokeTape))
  : tier === 'soak'
    ? tapesOf[zone]
    : (fullFinal || multiNames.has(zone) ? nonSoak(zone) : nonSoak(zone, policies[zone].stepTapes))
const l5TapesFor = zone => tier === 'fast'
  ? policies[zone].stepTapes.filter(isSmokeTape)
  : policies[zone].stepTapes
const costWindowsFor = zone => tier === 'fast'
  ? policies[zone].costWindows.filter(entry => isSmokeTape(entry.tape))
  : policies[zone].costWindows
const pairOf = (lane, zone, id, tape, rest = {}) => ({lane, name: 'L' + lane + ' ' + zone + '/' + id + '/' + tape, stem: zone + '-' + id + '-' + tape, zone, tape, a: archives.new[zone][id], b: archives.pre[zone][id], left: 'new', right: 'pre', tracesMode: tracesModeFor(zone, id, tape), ...rest})
// share identical L5 + L9 count-blocks runs on the same (zone, 'turbowarp', tape) when both lanes are active
const l5Windows = new Map(), sharedCounts = new Map()
if (lanes.includes(5) && lanes.includes(9)) {
  for (const zone of zones) {
    const l5Selected = new Set(chosen(zone, l5TapesFor(zone)))
    for (const entry of costWindowsFor(zone)) {
      if (entry.id === 'turbowarp' && l5Selected.has(entry.tape) && !l5Windows.has(zone + '|' + entry.tape)) {
        l5Windows.set(zone + '|' + entry.tape, entry.window ?? '')
      }
    }
  }
}
const runCountPair = (zone, id, tape, stemPrefix, extra) => {
  const same = skipIdentical && archives.new[zone][id].sha256 === archives.pre[zone][id].sha256 && !renameMap.length
  if (same) return counted(stemPrefix + '-new', zone, tape, archives.new[zone][id], extra).then(r => [r, r])
  return Promise.all(['new', 'pre'].map(side => counted(stemPrefix + '-' + side, zone, tape, archives[side][zone][id], [...extra, ...preRenamed(side)])))
}
for (const zone of zones) {
  if (lanes.includes(1) && has(zone, 'turbowarp')) {
    for (const tape of chosen(zone, l1TapesFor(zone))) { planTape(tape); queue(1, () => pair(pairOf(1, zone, 'turbowarp', tape, {extra: traceOf(zone)}))) }
    if ((args.final || tier === 'acceptance' || tier === 'soak') && tier !== 'fast') {
      for (const tape of chosen(zone, policies[zone].finalTapes)) {
        planTape(tape)
        queue(1, () => pair(pairOf(1, zone, 'turbowarp', tape, {name: 'L1 ' + zone + '/turbowarp/' + tape + ' x2', stem: zone + '-turbowarp-' + tape + '-x2', scale: 2, extra: traceOf(zone), skipIfIdentical: true})))
      }
    }
  }
  if (lanes.includes(1) && policies[zone].ownTapes && archives.new[zone]?.turbowarp && !has(zone, 'turbowarp')) await note('L1 ' + zone + ' own tapes: not run, no pre archive')
  // * a 30 fps archive runs as it ships, two simulation ticks per step under the observer's 30 fps stepping
  // * scratch profiles are sonic-only, so skip character tapes that select or assert tails/knuckles/duo
  if (lanes.includes(2)) for (const id of idsOf(zone).filter(id => id.startsWith('scratch-') && has(zone, id))) {
    for (const tape of chosen(zone, scratchTapesFor(zone, id))) {
      const source = JSON.parse(await readFile(tapePath(zone, tape), 'utf8'))
      if (!isSonicOnlyTape(source)) continue
      const needsVanilla = lanes.includes(5) && policies[zone]?.vanillaPair?.id === id && policies[zone]?.vanillaPair?.tape === tape
      planTape(tape)
      queue(2, () => pair(pairOf(2, zone, id, tape, {extra: EXPECT_OFF, skipIfIdentical: !needsVanilla})))
    }
  }
  // a zone w/o a pre display-rate archive (a profile it adds) runs only the pair against its own 60 fps archive;
  // w/ trace cache on, each tape's hfr-vs-tw60 group runs sequentially in one slot so tw60 loads once
  if (lanes.includes(3) && archives.new[zone]?.['turbowarp-hfr'] && archives.new[zone]?.turbowarp) for (const tape of chosen(zone, l3TapesFor(zone))) {
    const rates = ratesForTier()
    const hfrPre = rate => () => pair(pairOf(3, zone, 'turbowarp-hfr', tape, {name: 'L3 ' + zone + '/turbowarp-hfr/' + tape + ' @' + rate + ' Hz', stem: zone + '-turbowarp-hfr-' + tape + '-' + rate, extra: refreshOf(rate), skipIfIdentical: true}))
    const hfrControl = rate => () => pair(hfrPair(zone, zone, tape, rate))
    const hasPre = has(zone, 'turbowarp-hfr'), hasControl = !tape.startsWith('title-')
    if (rates.length && (hasPre || hasControl)) planTape(tape)
    if (args['trace-cache'] === 'off') {
      for (const rate of rates) {
        if (hasPre) queue(3, hfrPre(rate))
        if (hasControl) queue(3, hfrControl(rate))
      }
    } else {
      if (hasControl) queueGroup(3, rates.map(hfrControl))
      if (hasPre) for (const rate of rates) queue(3, hfrPre(rate))
    }
  }
  if (lanes.includes(4)) for (const id of idsOf(zone).filter(id => id.startsWith('turbowarp-hfr-') && has(zone, id))) {
    const l4Tapes = tier === 'fast' ? tapesOf[zone].filter(isSmokeTape) : tapesOf[zone].filter(name => name === 'smoke' || name.endsWith('-tour'))
    for (const tape of chosen(zone, l4Tapes)) {
      planTape(tape)
      queue(4, () => pair(pairOf(4, zone, id, tape, {extra: EXPECT_OFF, skipIfIdentical: true})))
    }
  }
  if (lanes.includes(5) && has(zone, 'turbowarp')) for (const tape of chosen(zone, l5TapesFor(zone))) {
    const winKey = l5Windows.get(zone + '|' + tape)
    const extra = ['--track', TRACKED, ...(winKey ? ['--window', winKey] : [])]
    let settleShared
    if (winKey !== undefined) {
      const promise = new Promise(resolve => { settleShared = resolve })
      sharedCounts.set(zone + '|' + tape + '|' + winKey, promise)
    }
    planTape(tape)
    queue(5, async () => {
      const shas = ' | new ' + short(archives.new[zone].turbowarp) + ' pre ' + short(archives.pre[zone].turbowarp), spec = {a: archives.new[zone].turbowarp, tape}
      const same = skipIdentical && archives.new[zone].turbowarp.sha256 === archives.pre[zone].turbowarp.sha256 && !renameMap.length
      if (same) {
        // the cost window still needs one count, even when there is no distinct L5 comparison
        if (settleShared) settleShared(await runCountPair(zone, 'turbowarp', tape, 'count-' + zone + '-turbowarp-' + tape, extra))
        recordLane(5, 'skipped')
        recordOutcome(spec, 'skipped')
        await note('L5 ' + zone + '/turbowarp/' + tape + ' (vanilla): skipped (same archive sha)' + shas)
        return
      }
      recordLane(5, 'executed')
      const [a, b] = await runCountPair(zone, 'turbowarp', tape, 'count-' + zone + '-turbowarp-' + tape, extra)
      if (settleShared) settleShared([a, b])
      if (a.error || b.error) { recordOutcome(spec, 'failed'); return note('L5 ' + zone + '/turbowarp/' + tape + ' (vanilla): ' + (a.error ?? b.error) + shas, true) }
      const name = Object.keys(a.track).find(key => JSON.stringify(a.track[key]) !== JSON.stringify(b.track[key]))
      const row = name && a.track[name].findIndex((entry, i) => JSON.stringify(entry) !== JSON.stringify(b.track[name][i]))
      recordOutcome(spec, Boolean(name))
      await note('L5 ' + zone + '/turbowarp/' + tape + ' (vanilla): ' + (name ? 'DIFFERS ' + name + ' from tick ' + (a.track[name][row] ?? b.track[name][row])[0] + ' ' + clip(a.track[name][row]) + ' -> ' + clip(b.track[name][row]) : 'identical') + ' | end ' + a.state.mode + ' x ' + a.state.x + ' ticks ' + a.state.ticks + shas, Boolean(name))
    })
  }
}

// the multi-zone project: each held zone's tapes start in that zone on the project's archive (a later zone's preset rides
// at tick 1 of a copy of the tape, as a tape picks an act w/ s3k_act_request) & compare w/ the zone's same-build new
// standalone archive under the build's compare map, which renames the zone's sprites back & drops names it lacks
async function multiZones (zone, archive) {
  const zoneRoot = join(root, 'zones', zone)
  const receipt = receiptRoot(zoneRoot, archive.sha256.slice(0, 12))
  const receiptFile = name => ownedPath(zoneRoot, receipt, join(receipt, name))
  const spec = manifests[zone].archives.find(entry => entryId(entry) === archive.id)
  if (!spec) throw new Error(zone + ' manifest lacks ' + archive.id)
  const bytes = await readFile(await receiptFile('zones.json'))
  const bound = bindZonesReceipt(bytes, {
    zone, archiveId: archive.id, finalSha256: archive.sha256,
    profile: PROFILES[spec.profile].name, acts: spec.acts, tier: spec.tier ?? 'max',
    expectedZones: heldOf(zone), pointerZones: archive.zones,
    pointerZonesReceiptSha256: archive.zonesReceiptSha256, requirePointer: newSource === 'latest' || archive.runId !== undefined,
  })
  if (bound.problems.length) throw new Error(zone + ' invalid zones receipt: ' + bound.problems.join(', '))
  const dir = join(runDir, 'maps', zone, archive.id)
  await mkdir(dir, {recursive: true})
  return Promise.all(bound.zones.map(async entry => {
    const checked = bindCompareMap(entry, await readFile(await receiptFile(entry.compare)), bound.receipt)
    if (checked.problems.length) throw new Error(zone + ' invalid comparison map: ' + checked.problems.join(', '))
    const map = join(dir, entry.compare)
    await writeFile(map, checked.bytes, {flag: 'wx'})
    return {...entry, map, targets: checked.map.targets ?? {}}
  }))
}
async function tapeIn (entry, tape, designed = null) {
  const source = JSON.parse(await readFile(tapePath(entry.id, tape), 'utf8'))
  const {changed, expect} = applyCombinedExpectations(source.expect, designed)
  if (entry.index === 1 && !changed) return null
  const file = join(runDir, 'tapes', entry.id + '-' + entry.index + '-' + tape + (changed ? '-combined' : '') + '.json')
  await mkdir(dirname(file), {recursive: true})
  if (changed) source.expect = expect
  if (entry.index !== 1) source.inputs.unshift({tick: 1, set: entry.preset})
  await writeFile(file, JSON.stringify(source, null, 2) + '\n')
  return file
}
const multiPlan = {}
for (const zone of multis.filter(zone => archives.new[zone]?.turbowarp)) {
  const archive = archives.new[zone].turbowarp
  multiPlan[zone] = await multiZones(zone, archive)
  const hfr = archives.new[zone]['turbowarp-hfr']
  if (lanes.includes(3) && tier !== 'fast' && hfr) await multiZones(zone, hfr)
  if (lanes.includes(2)) await note('L2 ' + zone + ': none (the multi-zone project builds the turbowarp profile only)')
  // a zone copy (tools/build/build.mjs --replicate) plays its source zone's tapes against the source's own new archive
  if (lanes.includes(1) && tier !== 'fast') for (const entry of multiPlan[zone]) {
    const source = entry.source ?? entry.id
    const control = archives.new[source]?.turbowarp
    if (!control) throw new Error('missing new standalone control archive for held zone ' + source)
    const designedTapes = Object.keys(policies[zone].designed).filter(k => k.startsWith(source + '/')).map(k => k.slice(source.length + 1))
    const heldList = tier === 'acceptance'
      ? nonSoak(source, [...new Set([...policies[source].stepTapes, ...designedTapes])])
      : nonSoak(source)
    for (const tape of chosen(source, heldList)) {
      const designed = policies[zone].designed[source + '/' + tape]
      const tapeFile = await tapeIn({...entry, id: source}, tape, designed)
      planTape(tape)
      queue(1, () => pair({lane: 1, name: 'L1 ' + zone + '/turbowarp/' + entry.id + '/' + tape, stem: entry.id + '-' + zone + '-' + tape, zone: source, tape, tapeFile, a: archive, b: control, left: zone, right: entry.id, pattern: patternOf(zone), designed, tracesMode: tracesModeFor(source, 'turbowarp', tape, zone),
        extra: ['--rename-map', entry.map, '--rename-map-sha256', entry.compareSha256, ...(tapeFile ? ['--compare-tape', tapePath(source, tape)] : []), ...traceOf(source, entry.targets)]}))
    }
  }
  if (lanes.includes(3) && tier !== 'fast' && archives.new[zone]['turbowarp-hfr']) for (const entry of multiPlan[zone]) {
    const source = entry.source ?? entry.id
    const heldL3 = fullFinal || tier === 'soak' ? nonSoak(source) : nonSoak(source, policies[source].stepTapes)
    for (const tape of chosen(source, heldL3).filter(name => !name.startsWith('title-'))) {
      const tapeFile = await tapeIn({...entry, id: source}, tape)
      const rates = ratesForTier()
      if (rates.length) planTape(tape)
      queueGroup(3, rates.map(rate => () => pair(hfrPair(zone, source, tape, rate, {label: entry.id + '/', tapeFile}))))
    }
  }
}

// lane 9's totals & cost windows run in the pool after the comparisons (later), a pair's new & pre runs at once as one
// task, & report in their own order after lane 6 (costReports)
const costReports = []
if (lanes.includes(9)) {
  const n = value => value.toLocaleString('en-US')
  const cost = d => { const s = (d.window ?? d).blocksPerStep; return n(s.mean) + ' / ' + n(s.p95) }
  for (const zone of zones) for (const id of idsOf(zone).filter(id => has(zone, id))) {
    planLane(9)
    const same = skipIdentical && archives.new[zone][id].sha256 === archives.pre[zone][id].sha256
    const sizes = later(() => same
      ? totals(archives.new[zone][id], 'size-' + zone + '-' + id + '-new').then(r => [r, r])
      : Promise.all(['new', 'pre'].map(side => totals(archives[side][zone][id], 'size-' + zone + '-' + id + '-' + side))))
    costReports.push(async () => {
      recordLane(9, 'executed')
      const [a, b] = await sizes
      const shas = ' | new ' + short(archives.new[zone][id]) + ' pre ' + short(archives.pre[zone][id])
      if (a.error || b.error) { await note('L9 ' + zone + '-' + id + ': ' + (a.error ?? b.error) + shas, true); return }
      await note('L9 ' + zone + '-' + id + ': ' + Object.keys(a).map(key => key + ' ' + n(a[key]) + (a[key] === b[key] ? '' : ' (pre ' + n(b[key]) + ')')).join(', ') + shas)
    })
  }
  for (const zone of zones) for (const {id, tape, window} of costWindowsFor(zone).filter(entry => has(zone, entry.id) && chosen(zone, [entry.tape]).length)) {
    planTape(tape)
    planLane(9)
    const shared = id === 'turbowarp' ? sharedCounts.get(zone + '|' + tape + '|' + (window ?? '')) : undefined
    const extra = window ? ['--window', window] : []
    const counts = shared ?? later(() => runCountPair(zone, id, tape, 'count-' + zone + '-' + id + '-' + tape + '-window', extra))
    costReports.push(async () => {
      recordLane(9, 'executed')
      const [a, b] = await counts
      const shas = ' | new ' + short(archives.new[zone][id]) + ' pre ' + short(archives.pre[zone][id])
      if (a.error || b.error) { await note('L9 cost ' + zone + '/' + id + '/' + tape + ': ' + (a.error ?? b.error) + shas, true); return }
      await note('L9 cost ' + zone + '/' + id + '/' + tape + (window ? ' ' + window : '') + ' blocks per step mean / p95: new ' + cost(a) + ', pre ' + cost(b) + shas)
    })
  }
  // a multi-zone project's totals beside no older archive, & each held zone's 60 fps cost windows on it against the
  // zone's same-build new standalone archive (a zone copy, tools/build/build.mjs --replicate, takes its source zone's windows)
  for (const zone of multis.filter(zone => multiPlan[zone])) {
    const archive = archives.new[zone].turbowarp
    if (!has(zone, 'turbowarp')) {
      planLane(9)
      const size = later(() => totals(archive, 'size-' + zone + '-turbowarp-new'))
      costReports.push(async () => {
        recordLane(9, 'executed')
        const a = await size
        if (a.error) await note('L9 ' + zone + '-turbowarp: ' + a.error + ' | new ' + short(archive), true)
        else await note('L9 ' + zone + '-turbowarp: ' + Object.keys(a).map(key => key + ' ' + n(a[key])).join(', ') + ' | new ' + short(archive))
      })
    }
    if (tier !== 'fast') for (const entry of multiPlan[zone]) for (const {tape, window} of policies[entry.source ?? entry.id].costWindows.filter(item => item.id === 'turbowarp' && chosen(entry.source ?? entry.id, [item.tape]).length && archives.new[entry.source ?? entry.id]?.turbowarp)) {
      const source = entry.source ?? entry.id, extra = window ? ['--window', window, '--through-window', 'on'] : [], tapeFile = await tapeIn({...entry, id: source}, tape), b = archives.new[source].turbowarp
      planTape(tape)
      planLane(9)
      const counts = later(() => Promise.all([counted('count-' + zone + '-' + entry.id + '-' + tape + '-window-new', source, tape, archive, extra, tapeFile), counted('count-' + zone + '-' + entry.id + '-' + tape + '-window-control', source, tape, b, extra)]))
      costReports.push(async () => {
        recordLane(9, 'executed')
        const [x, y] = await counts
        const shas = ' | ' + zone + ' ' + short(archive) + ' ' + entry.id + ' ' + short(b)
        if (x.error || y.error) { await note('L9 cost ' + zone + '/' + entry.id + '/' + tape + ': ' + (x.error ?? y.error) + shas, true); return }
        await note('L9 cost ' + zone + '/turbowarp/' + entry.id + '/' + tape + (window ? ' ' + window : '') + ' blocks per step mean / p95: ' + zone + ' ' + cost(x) + ', ' + entry.id + ' ' + cost(y) + shas)
      })
    }
  }
}

// the comparisons run --jobs at a time; a tape's L3 fixed-vs-hfr group runs sequentially in one slot
await runTaskPool(tasks, jobs)

// vanilla against turbowarp on the same 30 fps archive & schedule (a zone policy's vanillaPair), loosely (turbowarp
// keeps numeric literals as strings); reported, not gated
const loose = (x, y) => x === y || String(x) === String(y) || (x !== '' && y !== '' && Number(x) === Number(y))
if (lanes.includes(5)) for (const zone of zones.filter(zone => policies[zone].vanillaPair)) {
  const {id, tape} = policies[zone].vanillaPair, stem = zone + '-' + id + '-' + tape
  if (!has(zone, id) || !chosen(zone, [tape]).length) continue
  const observed = lanes.includes(2) ? await readFile(join(runDir, stem + '.json'), 'utf8').then(JSON.parse, () => null) : null
  let line = 'needs the L2 ' + id + ' ' + tape + ' trace'
  if (observed?.version !== undefined && observed.version !== OBSERVE_OUT_VERSION) line = stem + '.json is not a version ' + OBSERVE_OUT_VERSION + ' observe output'
  else if (observed && (!observed.traces?.[0]?.initial?.vars || !Array.isArray(observed.traces[0].ticks) || !observed.traces[0].ticks.length ||
      (typeof observed.summary?.ticks === 'number' && !(observed.traces[0].ticks.at(-1)?.t >= observed.summary.ticks)))) {
    line = stem + '.json is missing a complete trace'
  } else if (observed) {
    const vanilla = await counted('count-' + stem + '-new', zone, tape, archives.new[zone][id], ['--track', TRACKED])
    if (vanilla.error) line = vanilla.error
    else {
      const names = TRACKED.split(','), vars = {...observed.traces[0].initial.vars}, at = new Map()
      for (const row of observed.traces[0].ticks) { Object.assign(vars, row.v ?? {}); at.set(row.t, names.map(name => vars[name])) }
      const first = names.flatMap((name, k) => vanilla.track[name].filter(([, to, value]) => at.has(to) && !loose(value, at.get(to)[k])).slice(0, 1).map(([, to, value]) => ({name, tick: to, vanilla: value, turbowarp: at.get(to)[k]}))).sort((x, y) => x.tick - y.tick)[0]
      line = first ? 'first difference ' + first.name + ' at tick ' + first.tick + ': vanilla ' + first.vanilla + ', turbowarp ' + first.turbowarp : 'loosely equal on every tracked name'
    }
  }
  await note('L5 ' + zone + '/' + id + '/' + tape + ' vanilla vs turbowarp (reported, not gated): ' + line + ' | new ' + short(archives.new[zone][id]))
}

// the water reach over every trace this run wrote of each zone whose policy asks for it, a multi-zone project's
// held zones included (its traces of a held zone's tapes start w/ that zone's name); reach-check fails over no trace
const gameZones = [...new Set(zones.flatMap(zone => multiNames.has(zone) ? heldOf(zone) : [zone]))]
if (lanes.includes(6)) for (const zone of gameZones.filter(zone => policies[zone].water?.reach)) {
  planLane(6)
  recordLane(6, 'executed')
  const result = await run(['tools/replay/reach-check.mjs', '--zone', zone, '--traces', runDir], join(runDir, 'reach-check-' + zone + '.log'))
  const total = result.output.split('\n').find(text => text.startsWith('total: '))
  await note('L6 reach-check ' + zone + ': ' + (result.code === 0 ? (total ?? 'no total') : 'REACH ' + (total ?? failure(result))), result.code !== 0)
}

// the totals each archive carries, new against pre (lane 9): texture & decoded pcm bytes, the encoded asset bytes held
// unless packaged, the project.json a scratch save sends, the archive's zip entries & the most costumes on one target
async function totals (archive, stem) {
  const result = await run(['tools/build/size.mjs', archive.path, '--json'], join(runDir, stem + '.log'))
  if (result.code !== 0) return {error: 'size failed: ' + failure(result)}
  const report = JSON.parse(result.stdout), groups = report.groups.groups, sum = key => groups.reduce((n, g) => n + g[key], 0)
  if (report.archiveSha256 !== archive.sha256) return {error: 'size read a different archive than the selected digest ' + archive.sha256}
  const zip = report.zipEntries !== undefined && report.encodedAssetBytes !== undefined ? {entries: report.zipEntries, encoded: report.encodedAssetBytes} : zipEntries(await selectedBytes(archive))
  return {textures: sum('textureBytes'), pcm: sum('pcmBytes'), ...zip, sent: report.projectJsonBytesSent, costumesPerTarget: Math.max(...report.targets.map(t => t.costumes))}
}
if (lanes.includes(9)) for (const report of costReports) await report()

// a reduced tier against the max archive of its profile (the plan's fidelity tiers): project.json equal once the sound
// records' asset fields are masked (rate & sampleCount stay compared), every costume asset identical, every sound's
// decoded sample count equal, and observe identical in every kind on smoke & the tours tracing each bank that never waits
async function tierCheck (zone) {
  const reduced = manifests[zone].archives.filter(entry => !['max', 'site'].includes(entry.tier ?? 'max'))
  if (!reduced.length) return note('tier-check ' + zone + ': no reduced tier built (pass)')
  const {ir} = await import('../core/toolkit.mjs')
  const masked = json => JSON.stringify({...json, targets: json.targets.map(t => ({...t, sounds: t.sounds.map(({assetId, md5ext, dataFormat, ...sound}) => sound)}))})
  // ffmpeg decodes each sound to mono 16-bit at its own rate, so the byte count halves to its sample frames
  const frames = bytes => execFileSync('ffmpeg', ['-v', 'error', '-i', 'pipe:0', '-f', 's16le', '-ac', '1', 'pipe:1'], {input: bytes, maxBuffer: 1 << 30}).length / 2
  const tierTasks = []
  for (const entry of reduced) {
    const id = entryId(entry), max = manifests[zone].archives.find(other => other.profile === entry.profile && other.acts.join() === entry.acts.join() && (other.tier ?? 'max') === 'max')
    if (!max) { await note('tier-check ' + zone + '-' + id + ': no max archive of profile ' + entry.profile, true); continue }
    // both sides are the archives the gate selected at its start (every id of a zone under tier-check or lane 8)
    const [a, b] = [id, entryId(max)].map(name => archives.new[zone]?.[name] ?? {error: new Error('no selected archive ' + zone + '-' + name)})
    if (a.error || b.error) { await note('tier-check ' + zone + '-' + id + ': MISSING ' + (a.error ?? b.error).message, true); continue }
    const [left, right] = await Promise.all([a, b].map(async archive => ir.ProjectIR.fromSb3(await selectedBytes(archive), {limits: ARCHIVE_LIMITS})))
    const asset = (project, md5ext) => project.assets.find(item => item.path === md5ext)?.bytes
    const problems = []
    if (masked(left.json) !== masked(right.json)) problems.push('project.json differs beyond the sound asset fields')
    const costumes = right.json.targets.flatMap(t => t.costumes.map(c => c.md5ext))
    if (costumes.some(md5ext => !asset(left, md5ext)?.equals(asset(right, md5ext)))) problems.push('a costume asset differs')
    const sounds = (project) => project.json.targets.flatMap(t => t.sounds.map(s => s.md5ext))
    const pairs = sounds(left).map((md5ext, i) => [md5ext, sounds(right)[i]])
    const uneven = pairs.find(([x, y]) => frames(asset(left, x)) !== frames(asset(right, y)))
    if (uneven) problems.push('decoded sample count differs for ' + uneven.join(' vs '))
    await note('tier-check ' + zone + '-' + id + ' against ' + entryId(max) + ': ' + (problems.length ? 'DIFFERS ' + problems.join('; ') : 'archives equal') + ' | reduced ' + short(a) + ' max ' + short(b), problems.length > 0)
    const banks = right.json.targets.filter(t => !t.isStage && t.sounds.length && !waitsOnSound(t)).map(t => t.name).join(',')
    for (const tape of chosen(zone, tapesOf[zone].filter(name => name === 'smoke' || name.endsWith('-tour')))) {
      planTape(tape)
      tierTasks.push(() => pair({name: 'tier-check ' + zone + '/' + id + '/' + tape, stem: zone + '-' + id + '-' + tape + '-vs-max', zone, tape, a, b, left: 'reduced', right: 'max', kinds: [], tracesMode: tracesModeFor(zone, id, tape), extra: banks && !args['trace-sounds'] ? ['--trace-sounds', banks] : []}))
    }
  }
  if (tierTasks.length) await runTaskPool(tierTasks, jobs)
}
if (args['tier-check'] || lanes.includes(8)) for (const zone of zones) await tierCheck(zone)
await observePool?.close()

// each new archive's evidence kept apart: its structural certification (certify's receipt), its smoke comparisons & its
// other tape comparisons. a comparison against pre is no gameplay acceptance, which the gate never claims
// * after the last tape --final or lane 8 needs every latest archive still selected, fresh & certified; an archive folder
//   is a historical comparison & claims no current certification
const tally = count => count.passed + count.failed + count.skipped ? count.passed + ' passed, ' + count.failed + ' failed, ' + count.skipped + ' skipped' : 'not run'
const required = structuralRequired(newSource === 'latest', Boolean(args.final), lanes)
// each latest pick's late problem: its pointer moved off the selected bytes or run, or
// the checkout's build inputs no longer hash to its build run (freshRun)
async function lateProblems (zone, picked) {
  if (!Object.keys(picked).length) return {}
  const fresh = Boolean(await freshRun(zone, Object.keys(picked))), problems = {}
  for (const [id, archive] of Object.entries(picked)) problems[id] = lateProblem(archive, await pick('latest', zone, id).catch(error => ({error})), fresh)
  return problems
}
const verification = {}
for (const zone of new Set([...zones, ...loadedHeldControls])) {
  const picked = archives.new[zone] ?? {}, structural = newSource === 'latest' ? await structuralOf(zone, picked) : {}
  const late = newSource === 'latest' ? await lateProblems(zone, picked) : {}
  for (const [id, archive] of Object.entries(picked)) {
    const tapes = outcomes.get(archive.path) ?? emptyOutcome(), verdict = structuralVerdict(late[id], structural[id], required)
    const planned = tapes.smoke.passed + tapes.smoke.failed + tapes.smoke.skipped + tapes.gameplay.passed + tapes.gameplay.failed + tapes.gameplay.skipped
    const executed = tapes.smoke.passed + tapes.smoke.failed + tapes.gameplay.passed + tapes.gameplay.failed
    const skipped = tapes.smoke.skipped + tapes.gameplay.skipped
    const entry = verification[zone + '-' + id] = {sha256: archive.sha256, structural: verdict.structural, smoke: tapes.smoke, gameplayComparisons: tapes.gameplay, planned, executed, skipped, gameplayAcceptance: false}
    await note('verification ' + zone + '-' + id + ' ' + short(archive) + ': ' + (verdict.failed ? 'NOT CERTIFIED ' : '') + structuralLine(entry.structural) + ' | smoke ' + tally(tapes.smoke) + ' | other tapes ' + tally(tapes.gameplay) + ' | planned ' + planned + ', executed ' + executed + ' | gameplay acceptance not claimed', verdict.failed)
  }
}
await writeFile(join(runDir, 'verification.json'), JSON.stringify(verification, null, 2) + '\n')

const activeCoverageLanes = lanes.filter(lane => lane !== 8)
const totalCoverage = activeCoverageLanes.reduce((sum, lane) => ({
  planned: sum.planned + laneCounts[lane].planned,
  executed: sum.executed + laneCounts[lane].executed,
  skipped: sum.skipped + laneCounts[lane].skipped,
}), {planned: 0, executed: 0, skipped: 0})
if (activeCoverageLanes.length) {
  const laneSummary = activeCoverageLanes.map(lane => 'L' + lane + ' ' + laneCounts[lane].executed + '/' + laneCounts[lane].planned + (laneCounts[lane].skipped ? ' (' + laneCounts[lane].skipped + ' skipped)' : '')).join(', ')
  await note('coverage: planned ' + totalCoverage.planned + ', executed ' + totalCoverage.executed + ', skipped ' + totalCoverage.skipped + ' | ' + laneSummary)
}

// a lane --lanes names that planned no comparison fails; a --tapes filter whose requested tapes match no comparison
// under the active tier and lanes also fails even without explicit --lanes
if (args.lanes !== undefined) {
  for (const lane of activeCoverageLanes.filter(lane => !laneCounts[lane].planned)) {
    await note('L' + lane + ' (' + LANE_NAMES[lane] + '): compared nothing for zones ' + zones.join(', ') + (tapeFilter ? ' and tapes ' + tapeFilter.join(', ') : ''), true)
  }
}
if (tapeFilter) {
  const missingTapes = tapeFilter.filter(name => !plannedTapes.has(name))
  if (missingTapes.length) {
    await note('FILTER EMPTY: requested tape(s) ' + missingTapes.join(', ') + ' selected no comparisons for zones ' + zones.join(', ') + (tier ? ' under --tier ' + tier : '') + ' and lanes ' + lanes.join(','), true)
  }
} else if (args.lanes === undefined && activeCoverageLanes.length && totalCoverage.planned === 0) {
  await note('FILTER EMPTY: planned no comparisons for zones ' + zones.join(', ') + (tier ? ' under --tier ' + tier : '') + ' and lanes ' + lanes.join(','), true)
}

await note('gate ' + args.label + ': ' + (failures ? 'FAIL (' + failures + ' failures)' : 'PASS') + (retries.length ? ' (' + retries.length + (retries.length === 1 ? ' run' : ' runs') + ' retried, RETRY lines above)' : '') + ' | ' + runDir)
process.exitCode = failures ? 1 : 0
