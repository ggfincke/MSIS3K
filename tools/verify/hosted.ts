// tools/verify/hosted.ts
// gate one zone of this checkout against its base on a hosted machine, whose log anyone can read

import {spawnSync} from 'node:child_process'
import {copyFileSync, existsSync, mkdirSync, openSync, closeSync, readFileSync, readdirSync} from 'node:fs'
import {basename, join, resolve} from 'node:path'
import {archiveId, pointerId, readPointer} from '../core/archives.mjs'
import {PROFILES} from '../core/engine.mjs'

const root = resolve(import.meta.dirname,'../..')
const USAGE = 'Use plan BASE_COMMIT [ZONES], or gate ZONE --base CHECKOUT --out DIR [--tier fast|acceptance]'
const ALL = ['angel-island','carnival-night','hydrocity','icecap','launch-base','marble-garden','multi']
// every zone's archive depends on these. docs, the web player & the compact campaign don't reach one
const SHARED = /^(engine\/|tools\/(assets|build|certify|core|gate|replay|verify)\/|\.github\/workflows\/gate\.yml$|(assets\.lock|package)\.json$|\.(nvmrc|python-version)$)/
const ROUNDS = 10
const DEADLINE_EXIT = 124

type Tier = 'fast' | 'acceptance'

function plan(base: string) {
  const git = spawnSync('git',['diff','--name-only','--no-renames',base+'...HEAD'],{cwd:root,encoding:'utf8'})
  if (git.status !== 0) throw Error('Unable to compare with '+base)
  const code = git.stdout.split('\n').filter(path => path && !path.endsWith('.md'))
  if (code.some(path => SHARED.test(path))) return ALL
  const changed = new Set(code.map(path => /^zones\/([^/]+)\//.exec(path)?.[1]).filter(zone => zone !== undefined))
  // the campaign holds every zone
  if (changed.size) changed.add('multi')
  return ALL.filter(zone => changed.has(zone))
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
  failed.push(...parts.flatMap(part => /^(designed refused|water32 refused|TIE CAP|STORAGE DIFFERS)/.exec(part)?.[0]
    ?? (part.startsWith('designed: ') ? 'expected' : [])))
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

function report(path: string) {
  const lines = (existsSync(path) ? readFileSync(path,'utf8') : '').split('\n').map(publicLine).filter(Boolean)
  for (const line of lines) console.log('  '+line)
}

function build(side: string, cwd: string, out: string, zone: string, archive?: string) {
  const log = join(out,'build-'+side+'-'+zone+'.log')
  const args = ['tools/build/build.mjs','--zone',zone,...(archive ? ['--archive',archive] : [])]
  if (run(['build',side,zone,archive].filter(Boolean).join(' '),cwd,log,args) === 0) return
  const error = readFileSync(log,'utf8').split('\n').findLast(line => /\bError: /.test(line))
  console.log('Build failed: '+scrub(error ?? 'no error line'))
  throw Error('Build failed')
}

function buildZone(side: string, cwd: string, out: string, zone: string) {
  if (zone !== 'multi') return build(side,cwd,out,zone)
  // one campaign archive can take ten minutes on a fast machine, so each gets the whole time limit
  const {archives} = JSON.parse(readFileSync(join(cwd,'zones',zone,'manifest.json'),'utf8'))
  for (const {profile, acts, tier} of archives) build(side,cwd,out,zone,archiveId(PROFILES[profile],acts,tier))
}

async function gate(zone: string, base: string, out: string, tier: Tier) {
  const pre = join(out,'pre')
  mkdirSync(join(pre,'archives'),{recursive:true})
  buildZone('base',base,out,zone)
  // the pointers name this build's archives. a checkout that built before keeps its older ones too
  const zoneRoot = join(base,'zones',zone)
  for (const id of readdirSync(join(zoneRoot,'evidence')).map(pointerId).filter(id => id !== null)) {
    const {path} = await readPointer(zoneRoot,id)
    copyFileSync(path,join(pre,'archives',basename(path)))
  }
  buildZone('branch',root,out,zone)
  // the campaign's held recordings compare with each zone's own archive of this same build
  if (zone === 'multi' && tier !== 'fast') for (const held of ALL) if (held !== zone) build('branch',root,out,held,'turbowarp')
  const args = ['tools/gate/gate.mjs','--pre',pre,'--out',out,'--zones',zone,'--tier',tier]
  for (let round = 1; round <= ROUNDS; round++) {
    const label = 'round-'+round
    const status = run('gate '+zone+' '+label,root,join(out,label+'.log'),[...args,'--label',label],
      {MSIS3_CHECKPOINT_DIR:join(out,'proof'),MSIS3_RESUME:round > 1 ? '1' : '0'})
    if (status === DEADLINE_EXIT) continue
    report(join(out,'gate',label,'summary.txt'))
    return status === 0
  }
  console.log('The gate did not finish in '+ROUNDS+' rounds')
  return false
}

const [action,target,...rest] = process.argv.slice(2)
const value = (name: string) => rest.includes(name) ? rest[rest.indexOf(name)+1] : undefined
const base = value('--base'), out = value('--out'), tier = value('--tier') ?? 'fast'
if (action === 'plan' && target) {
  const zones = rest[0] ? rest[0].split(',').map(zone => zone.trim()) : plan(target)
  if (zones.some(zone => !ALL.includes(zone))) throw Error('Unknown zone in '+rest[0])
  console.log(JSON.stringify(zones))
}
else if (action === 'gate' && ALL.includes(target) && base && out && (tier === 'fast' || tier === 'acceptance')) {
  try {
    if (!await gate(target,resolve(base),resolve(out),tier)) process.exitCode = 1
  } catch (error) {
    // * node words a file error w/ the archive's name, which holds its digest
    console.log(['Gate stopped',(error as NodeJS.ErrnoException).code].filter(Boolean).join(': '))
    process.exitCode = 1
  }
} else throw Error(USAGE)
