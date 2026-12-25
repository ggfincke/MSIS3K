// tools/verify/hosted.ts
// gate one zone of this checkout against its base on a hosted machine, whose log anyone can read

import {spawnSync} from 'node:child_process'
import {copyFileSync, existsSync, mkdirSync, openSync, closeSync, readFileSync, readdirSync, writeFileSync} from 'node:fs'
import {basename, join, resolve} from 'node:path'
import {archiveId, pointerId, readPointer} from '../core/archives.mjs'
import {PROFILES} from '../core/engine.mjs'
import {all as ALL} from './plan.ts'
import {CERTIFY, HELD, SHARDS, itemsOf, problems} from './shards.ts'
import type {Shard} from './shards.ts'

const root = resolve(import.meta.dirname,'../..')
const USAGE = 'Use plan BASE_COMMIT [ZONES|all] [TIER], or gate ZONE|JOB --base CHECKOUT|BASELINE --out DIR [--tier fast|acceptance] [--no-skip-identical]'
// every zone's archive depends on these. docs, the web player & the compact campaign don't reach one
const SHARED = /^(engine\/|tools\/(assets|build|certify|core|gate|replay|verify)\/|\.github\/workflows\/gate\.yml$|(assets\.lock|package)\.json$|\.(nvmrc|python-version)$)/
// the gate & its tests never reach an archive. entry.ts does, since every build loads it
const CHECKS = /^tools\/(gate|verify)\/(?!entry\.ts$)|^\.github\/workflows\/gate\.yml$|\.test\.ts$|\/test_\w+\.py$/
const ROUNDS = 10
const DEADLINE_EXIT = 124
// the queue stopped the round itself, mostly for low memory. the next one starts w/ a fresh browser
const QUEUE_EXIT = 75

type Tier = 'fast' | 'acceptance'
type Job = {
  // its name in the log
  id: string
  // what its rounds' folders start with
  label: string
  args: string[]
  // each of these has to play something
  lanes: number[]
  // every comparison it owes, read from the zone files
  items?: string[]
  // whether lane 8 certifies the new archives first
  certifies: boolean
}
type Tally = {played: Set<string>, skipped: number}
type Counts = Record<'planned' | 'executed' | 'reused' | 'skipped', number>

// * from any other base the list of changes can be empty, & the run would pass w/ nothing gated
function checkBase(base: string) {
  const git = (...args: string[]) => spawnSync('git',args,{cwd:root,encoding:'utf8'})
  const same = git('rev-parse',base+'^{commit}').stdout === git('rev-parse','HEAD').stdout
  if (same || git('merge-base','--is-ancestor',base,'HEAD').status !== 0) throw Error('The base has to be an earlier commit of this branch')
}

function plan(base: string) {
  const git = spawnSync('git',['diff','--name-only','--no-renames',base+'...HEAD'],{cwd:root,encoding:'utf8'})
  if (git.status !== 0) throw Error('Unable to compare with '+base)
  const code = git.stdout.split('\n').filter(path => path && !path.endsWith('.md'))
  const reaching = code.filter(path => !CHECKS.test(path))
  if (reaching.some(path => SHARED.test(path))) return ALL
  const changed = new Set(reaching.map(path => /^zones\/([^/]+)\//.exec(path)?.[1]).filter(zone => zone !== undefined))
  // the campaign holds every zone
  if (changed.size) changed.add('multi')
  // one small zone shows that a changed gate still runs
  else if (code.some(path => CHECKS.test(path))) changed.add('icecap')
  return ALL.filter(zone => changed.has(zone))
}

// the campaign's acceptance runs don't fit in one job, so tools/verify/shards.ts splits them
function jobs(zones: string[], tier: Tier) {
  if (tier === 'fast') return zones
  const found = problems()
  if (found.length) throw Error('The jobs do not match the full plan: '+found.slice(0,5).join(', '))
  return SHARDS.filter(shard => zones.includes(shard.zone)).map(shard => shard.id)
}

// a mismatch or a total is json, whose values stay private. so do a missed expectation's values, folders, digests,
// Drive ids & byte sizes
const scrub = (text: string) => text.replace(/\{.*/,'...').replace(/ expected .*, got .*/,' differs').replace(/\/\S*\//g,'').replace(/[0-9a-f]{8,}/gi,'...')
  .replace(/(?=[\w+/-]*\d)(?=[\w+/-]*[A-Z])[\w+/-]{24,}/g,'...').replace(/\d[\d,.]*(?= ?([KMG]i?B|bytes)\b)/g,'#').slice(0,300)

// what the public log may say of a gate line: the check, its verdict & what differs first, never a value or a digest
export function publicLine(line: string) {
  if (/^(coverage|MISSING|MIXED|STALE|FILTER|RETRY)|: no pre archive|NOT CERTIFIED/.test(line)) return scrub(line)
  const end = /^gate \S+: ((PASS|FAIL|STOPPED).*?)(?: \| |$)/.exec(line)
  if (end) return 'gate: '+end[1]
  const check = /^((?:L\d+|tier-check) .+?): (.*)$/.exec(line)
  if (!check) return ''
  const [, name, rest] = check, parts = rest.split(' | ')
  const failed = parts.filter(part => /^(assertions failed|EXTERNAL|\d+ names differ)/.test(part)).map(scrub)
  // these carry values, so only their first words are shown. an expected difference passes
  failed.push(...parts.flatMap(part => /^(designed refused|intended refused|water32 refused|TIE CAP|STORAGE DIFFERS)/.exec(part)?.[0]
    ?? (/^(designed|intended): /.test(part) ? 'expected' : [])))
  const differs = /^DIFFERS at tick \d+ \S+ .+?(?= \S+ -> )/.exec(rest) ?? /^DIFFERS .+? from tick \d+/.exec(rest)
  // a render row names its sprite first, then where & what it draws
  const verdict = differs?.[0].replace(/^(DIFFERS at tick \d+ (?:render|picture) .*?) "([^"|]*)\|.*/,'$1 $2').replace(/ ["[{].*/,'')
    ?? /^(first difference .+? at tick \d+|identical|skipped|archives equal|structurally certified|awaiting review|no reduced tier)/.exec(rest)?.[0]
    // lane 9 prints sizes & costs, which the full summary keeps
    ?? (name.startsWith('L9') && !/failed|Error|expect/.test(rest) ? 'measured' : scrub(parts[0]))
  return [name.replace(/ blocks per step.*/,''),[verdict,...failed].join(' | ')].join(': ')
}

// * a child's own output can name digests & folders, so it goes to a file that never leaves this machine
function run(label: string, cwd: string, log: string, args: string[], env: Record<string,string> = {}) {
  const start = Date.now(), out = openSync(log,'a')
  const {status} = spawnSync(process.execPath,args,{cwd,stdio:['ignore',out,out],
    env:{...process.env,MSIS3_BUDGET_SECONDS:'1800',...env}})
  closeSync(out)
  console.log(label+': exit '+status+' after '+Math.round((Date.now()-start)/1000)+' s')
  return status
}

const linesOf = (path: string) => existsSync(path) ? readFileSync(path,'utf8').split('\n').filter(Boolean) : []
const lastError = (log: string) => scrub(linesOf(log).findLast(line => /\bError: /.test(line)) ?? 'no error line')

// a resumed round repeats what the earlier ones found, so each line is printed once
function report(lines: string[], seen: Set<string>) {
  // a warning names a policy file by its path, which scrub would cut
  const shown = (line: string) => line.startsWith('WARNING ') ? scrub(line.replace(/zones\/(\S+)\/tapes\//,'$1 ')) : publicLine(line)
  for (const line of lines.map(shown)) {
    if (line && !seen.has(line)) console.log('  '+line)
    seen.add(line)
  }
}

// * the gate compares whatever its flags & the policies select, even nothing, so its counts have to add up
function leftOut(path: string, {lanes, items}: Job) {
  if (!existsSync(path)) return ['the gate wrote no coverage']
  const {lanes: counts, remaining} = JSON.parse(readFileSync(path,'utf8')) as {lanes: Record<string,Counts>, remaining: string[]}
  const found = items ? remaining.map(item => 'not compared: '+item.replaceAll('/',' ')) : []
  for (const [lane, {planned, executed, reused, skipped}] of Object.entries(counts)) {
    const owed = items ? items.filter(item => item.startsWith(lane+'/')).length : planned
    if (planned !== owed) found.push('L'+lane+' planned '+planned+' of '+owed+' comparisons')
    if (executed+reused+skipped !== planned) found.push('L'+lane+' finished '+(executed+reused+skipped)+' of '+planned+' comparisons')
  }
  for (const lane of lanes) if (!(counts[lane]?.executed+counts[lane]?.reused > 0)) found.push('L'+lane+' played nothing')
  return found
}

function build(side: string, cwd: string, out: string, zone: string, archive?: string) {
  const log = join(out,'build-'+side+'-'+zone+'.log')
  const args = ['tools/build/build.mjs','--zone',zone,...(archive ? ['--archive',archive] : [])]
  // the base builds under the branch's Node, so a pull request that moves Node can still be compared
  const env: Record<string,string> = side === 'base' ? {MSIS3_ALLOW_NODE:'1'} : {}
  if (run(['build',side,zone,archive].filter(Boolean).join(' '),cwd,log,args,env) === 0) return
  console.log('Build failed: '+lastError(log))
  throw Error('Build failed')
}

function buildZone(side: string, cwd: string, out: string, zone: string) {
  if (zone !== 'multi') return build(side,cwd,out,zone)
  // one campaign archive can take ten minutes on a fast machine, so each gets the whole time limit
  const {archives} = JSON.parse(readFileSync(join(cwd,'zones',zone,'manifest.json'),'utf8'))
  for (const {profile, acts, tier} of archives) build(side,cwd,out,zone,archiveId(PROFILES[profile],acts,tier))
}

// ! only a zone the base doesn't hold at all is new. one that is there w/o its archive has to fail
function isNew(zone: string, base: string) {
  const digests = join(base,'shas.txt')
  if (existsSync(digests)) {
    // a cut list with the archives still there is damage, which the gate itself refuses
    const archives = join(base,'archives'), names = linesOf(digests).map(line => line.split(/\s+/)[1] ?? '')
    return ![...names,...(existsSync(archives) ? readdirSync(archives) : [])].some(name => name.startsWith(zone+'-'))
  }
  return !readdirSync(join(base,'zones')).includes(zone)
}

// a zone's recordings by name, w/o its policy & one-off probes, as gate.mjs lists them
function recordings(checkout: string, zone: string) {
  const dir = join(checkout,'zones',zone,'tapes')
  const names = readdirSync(dir).filter(name => name.endsWith('.json') && !name.startsWith('probe-') && name !== 'gate.json')
  return new Map(names.map(name => [name.slice(0,-5),readFileSync(join(dir,name),'utf8')]))
}

async function buildBase({zone, alone}: Shard, base: string, out: string) {
  // a frozen baseline holds finished archives & their digests, which the gate checks
  if (existsSync(join(base,'shas.txt'))) return base
  const pre = join(out,'pre')
  mkdirSync(join(pre,'archives'),{recursive:true})
  if (alone) return pre
  buildZone('base',base,out,zone)
  // the pointers name this build's archives. a checkout that built before keeps its older ones too
  const zoneRoot = join(base,'zones',zone)
  for (const id of readdirSync(join(zoneRoot,'evidence')).map(pointerId).filter(id => id !== null)) {
    const {path} = await readPointer(zoneRoot,id)
    copyFileSync(path,join(pre,'archives',basename(path)))
  }
  return pre
}

async function certifyNew(zone: string, out: string) {
  const {certifyArgs} = await import('../gate/archive-reuse.ts'), log = join(out,'certify-'+zone+'.log')
  buildZone('branch',root,out,zone)
  const passed = run('certify '+zone,root,log,certifyArgs(zone)) === 0
  console.log(passed ? 'New zone '+zone+': built & certified. The base does not have it, so nothing was compared'
    : 'Not certified: '+lastError(log))
  return passed
}

// what no later round has to repeat: a finished certification & each comparison w/ a saved result
function saved(proof: string, lines: string[], before: Set<string>) {
  const entries = join(proof,'entries'), names = new Set(before)
  if (lines.some(line => /^L8 build & certify \S+ ok\b/.test(line))) names.add('certification')
  const files = existsSync(entries) ? readdirSync(entries,{recursive:true,encoding:'utf8'}) : []
  for (const file of files) if (file.endsWith('.receipt.json')) names.add(JSON.parse(readFileSync(join(entries,file),'utf8')).name)
  return names
}

// the step a stopped round was in: a comparison leaves its try's folder at once & its result file only at the end
function unfinished(dir: string) {
  const files = existsSync(dir) ? readdirSync(dir) : []
  return [...new Set(files.flatMap(file => /^(.+)\.json\.try\d+$/.exec(file)?.[1] ?? []))].filter(stem => !files.includes(stem+'.json'))
}

// names & counts only, since anyone can read this log
function reportSaved(round: number, before: Set<string>, now: Set<string>, dir: string, certifies: boolean) {
  const coverage = join(dir,'coverage.json'), certified = now.has('certification')
  const counts = existsSync(coverage) ? Object.values(JSON.parse(readFileSync(coverage,'utf8')).lanes as Record<string,Counts>) : []
  const owed = counts.reduce((sum,{planned, skipped}) => sum+planned-skipped,0), added = [...now].filter(name => !before.has(name))
  const list = (names: string[]) => names.map(name => scrub(name.replaceAll('/',' '))).join(', ') || 'nothing'
  console.log('  after round '+round+': '+(certified ? 'certified, ' : certifies ? 'not certified, ' : '')+(now.size-Number(certified))+(owed ? ' of '+owed : '')+' comparisons saved')
  console.log('  new in round '+round+': '+list(added)+' | cut off: '+list(certifies && !certified ? ['certification'] : unfinished(dir)))
  return added.length > 0
}

/**
 * Run the gate until a round finishes. It passes only if that round compared all it owes & no round had a failure.
 * A round cut off w/ nothing new saved ends the job, since the next one would only repeat it.
 */
function rounds(job: Job, out: string, tally: Tally) {
  // its own folder, so another job's results don't count as this one's
  const seen = new Set<string>(), progress = join(out,'progress.json'), proof = join(out,'proof',job.label)
  let failed = false, done = new Set<string>()
  for (let round = 1; round <= ROUNDS; round++) {
    const label = job.label+'-'+round, log = join(out,label+'.log'), dir = join(out,'gate',label)
    if (job.items) writeFileSync(progress,JSON.stringify({remaining:job.items}))
    const status = run('gate '+job.id+' '+label,root,log,[...job.args,'--out',out,'--label',label],
      {MSIS3_CHECKPOINT_DIR:proof,MSIS3_RESUME:round > 1 ? '1' : '0',MSIS3_KEEP_FAILURES:'1',
        ...(job.items ? {MSIS3_PROGRESS:progress} : {})})
    const lines = linesOf(join(dir,'summary.txt')), failures = linesOf(join(dir,'failures.txt'))
    report([...lines,...failures],seen)
    // * a failure counts in whichever round it came, even if a later one plays it again & passes
    failed ||= failures.length > 0
    const verdict = lines.findLast(line => /^gate \S+: (PASS|FAIL|STOPPED)\b/.test(line)) ?? ''
    // a gate that stops itself at the limit exits 1 if anything failed by then
    if (status === DEADLINE_EXIT || status === QUEUE_EXIT || verdict.includes('stopped at deadline')) {
      // the queue's own line holds only its rule & a memory reading
      const why = linesOf(log).flatMap(line => /^The (queue|system) .*?, exit \d+\./.exec(line)?.[0] ?? []).at(-1)
      if (why) console.log('  '+why)
      const now = saved(proof,lines,done), further = reportSaved(round,done,now,dir,job.certifies)
      if (further) { done = now; continue }
      console.log('Stopped: round '+round+' was cut off & saved nothing new, so another one would repeat it')
      return false
    }
    const left = leftOut(join(dir,'coverage.json'),job)
    for (const line of left) console.log('  '+scrub(line))
    if (!verdict) console.log('The gate gave no verdict: '+lastError(log))
    if (failed && status === 0) console.log('An earlier round failed')
    notePlayed(lines,join(dir,'coverage.json'),tally)
    return status === 0 && / PASS\b/.test(verdict) && !left.length && !failed
  }
  console.log('The gate did not finish in '+ROUNDS+' rounds')
  return false
}

// a held zone's recording in the campaign keeps its zone's name
function notePlayed(lines: string[], coverage: string, tally: Tally) {
  for (const line of lines) {
    const name = /^L[1-4] [^/ ]+\/[^/ ]+\/([^: ]+)[^:]*: (?!skipped|observe failed)/.exec(line)?.[1]
    if (name) tally.played.add(name)
  }
  if (!existsSync(coverage)) return
  for (const {skipped} of Object.values(JSON.parse(readFileSync(coverage,'utf8')).lanes as Record<string,Counts>)) tally.skipped += skipped
}

async function gate(shard: Shard, base: string, out: string, tier: Tier, flags: string[]) {
  const {id, zone, lanes, tapes} = shard
  mkdirSync(out,{recursive:true})
  if (isNew(zone,base)) return certifyNew(zone,out)
  const now = recordings(root,zone), odd = [...now.keys()].filter(name => !/^[\w-]+$/.test(name))
  // gate.mjs splits its list of recordings at commas, so a name w/ one would play others instead
  if (odd.length) {
    console.log('Recording names may hold only letters, digits, - and _. Not gated: '+odd.map(scrub).join(' '))
    return false
  }
  const pre = await buildBase(shard,base,out)
  buildZone('branch',root,out,zone)
  // the campaign's held recordings compare with each zone's own archive of this same build
  const controls = zone === 'multi' && tier !== 'fast' && (!lanes || lanes.some(lane => HELD.includes(lane)))
  if (controls) for (const held of ALL) if (held !== zone) build('branch',root,out,held,'turbowarp')
  // a frozen baseline holds no policy, so no difference from it can be an intended one
  const since = pre === base ? [] : ['--intended-since',base]
  const args = ['tools/gate/gate.mjs','--pre',pre,'--zones',zone,...since,...flags], tally: Tally = {played:new Set(),skipped:0}
  const required = lanes?.filter(lane => lane !== CERTIFY) ?? [1,3]
  let passed = rounds({id,label:'round',lanes:required,certifies:!lanes || lanes.includes(CERTIFY),items:tier === 'acceptance' ? itemsOf(shard) : undefined,
    args:[...args,'--tier',tier,...(lanes ? ['--lanes',lanes.join(',')] : []),...(tapes ? ['--tapes',tapes.join(',')] : [])]},out,tally)
  // a frozen baseline has archives only, so it can't tell which recordings are new
  const before = pre === base ? now : recordings(base,zone)
  const changed = [...now.keys()].filter(name => now.get(name) !== before.get(name))
  // * the fast tier plays a zone's smoke recordings, which says nothing of another one the branch changed
  if (tier === 'fast' && zone !== 'multi' && changed.length) {
    passed = rounds({id:id+' changed recordings',label:'changed',lanes:[1],certifies:false,
      args:[...args,'--tier','acceptance','--lanes','1','--tapes',changed.join(',')]},out,tally) && passed
  }
  for (const name of before.keys()) if (!now.has(name)) console.log('Removed recording: '+scrub(name))
  if (required.includes(1)) for (const name of changed) if (!tally.played.has(name)) console.log('Changed but not played: '+scrub(name))
  const own = [...tally.played].filter(name => now.has(name)).length, held = tally.played.size-own
  console.log((passed ? 'PASS' : 'FAIL')+' '+id+', '+tier+' tier: played '+own+' of '+now.size+' recordings'+
    (held ? ' & '+held+' of other zones' : '')+', skipped as identical: '+tally.skipped)
  return passed
}

const [action,target,...rest] = process.argv.slice(2)
const value = (name: string) => rest.includes(name) ? rest[rest.indexOf(name)+1] : undefined
const base = value('--base'), out = value('--out'), tier = value('--tier') ?? 'fast'
const isTier = (name: string): name is Tier => name === 'fast' || name === 'acceptance'
if (action === 'plan' && target && isTier(rest[1] ?? 'fast')) {
  if (!target.startsWith('frozen/')) checkBase(target)
  const zones = rest[0] === 'all' ? ALL : rest[0] ? rest[0].split(',').map(zone => zone.trim()) : plan(target)
  if (zones.some(zone => !ALL.includes(zone))) throw Error('Unknown zone in '+rest[0])
  console.log(JSON.stringify(jobs(zones,rest[1] as Tier ?? 'fast')))
}
else if (action === 'gate' && target && base && out && isTier(tier)) {
  const shard = (tier === 'fast' ? ALL.map((zone): Shard => ({id:zone,zone})) : SHARDS).find(shard => shard.id === target)
  if (!shard) throw Error(USAGE)
  let passed = false
  try {
    passed = await gate(shard,resolve(base),resolve(out),tier,rest.filter(flag => flag === '--no-skip-identical'))
  } catch (error) {
    // * node words a file error w/ the archive's name, which holds its digest
    console.log(['Gate stopped',(error as NodeJS.ErrnoException).code].filter(Boolean).join(': '))
  }
  if (!passed) {
    console.log('To see it all: node tools/verify/hosted.ts gate '+shard.id+' --base CHECKOUT --out DIR --tier '+tier)
    process.exitCode = 1
  }
} else throw Error(USAGE)
