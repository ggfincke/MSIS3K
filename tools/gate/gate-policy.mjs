// tools/gate/gate-policy.mjs
// pure gate policy validation, designed-difference adjudication, compare-map binding, zip accounting & sonic-only tape projection

import {createHash} from 'node:crypto'
import {isDeepStrictEqual} from 'node:util'

export const MAX_DIFFERENCES = 400
export const POLICY_DEFAULTS = {
  finalTapes: [],
  stepTapes: ['smoke', 'act1-boss', 'act2-boss'],
  soakTapes: [],
  costWindows: [],
  ignorePattern: [],
  hfrBlended: [],
  traceSounds: [],
  traceLocals: [],
  ownTapes: false,
  designed: {},
  intended: [],
}
export const POLICY_KEYS = [...Object.keys(POLICY_DEFAULTS), 'water', 'vanillaPair']
export const DESIGNED_KINDS = ['variable', 'list', 'render', 'picture', 'snapshot', 'expect', 'storage']

const isObject = value => typeof value === 'object' && value !== null && !Array.isArray(value)
const isStrings = value => Array.isArray(value) && value.every(item => typeof item === 'string')
const isExpectValue = value => (typeof value === 'number' && Number.isFinite(value)) || typeof value === 'string'
const isTickKey = (tick, from, to) => /^\d+$/.test(tick) && String(Number(tick)) === tick && Number(tick) >= from && Number(tick) <= to
const isExpectFields = fields => isObject(fields) && Object.keys(fields).length > 0 &&
  Object.entries(fields).every(([name, value]) => name.length > 0 && isExpectValue(value))
const isExpectMap = (map, from, to) => isObject(map) && Object.keys(map).length > 0 &&
  Object.entries(map).every(([tick, fields]) => isTickKey(tick, from, to) && isExpectFields(fields))

// validates one zone's gate.json against its manifest archive ids, tapes & held-zone tapes
export class PolicyCheck {
  constructor (zone, ids, tapes, held) {
    this.zone = zone
    this.ids = ids
    this.tapes = tapes
    this.held = held
    this.problems = []
  }

  shaped (key, value, keys, required) {
    const extra = isObject(value) ? Object.keys(value).filter(name => !keys.includes(name)) : []
    if (!isObject(value) || extra.length || required.some(name => !(name in value))) {
      this.problems.push(key + ' must be an object of ' + keys.join(', ') + (extra.length ? ', not ' + extra.join(', ') : ''))
      return false
    }
    return true
  }

  checkTape (key, name) { if (!this.tapes.includes(name)) this.problems.push(key + ' names no tape ' + name) }

  checkId (key, name) { if (!this.ids.includes(name)) this.problems.push(key + ' names no archive ' + name + ' of zones/' + this.zone + '/manifest.json') }

  tapeLists (policy) {
    for (const key of ['finalTapes', 'stepTapes', 'soakTapes']) {
      if (!(key in policy)) continue
      if (isStrings(policy[key])) policy[key].forEach(name => this.checkTape(key, name))
      else this.problems.push(key + ' must be a list of tape names')
    }
  }

  stringLists (policy) {
    for (const key of ['ignorePattern', 'hfrBlended', 'traceSounds', 'traceLocals']) {
      if (key in policy && !isStrings(policy[key])) this.problems.push(key + ' must be a list of strings')
    }
    for (const source of isStrings(policy.hfrBlended) ? policy.hfrBlended : []) {
      try { new RegExp(source) } catch { this.problems.push('hfrBlended has a bad regex ' + source) }
    }
    for (const name of isStrings(policy.traceLocals) ? policy.traceLocals : []) {
      if (!/^[^.]+\..+$/.test(name)) this.problems.push('traceLocals takes Sprite.variable, not ' + name)
    }
  }

  ownTapes (policy) { if ('ownTapes' in policy && typeof policy.ownTapes !== 'boolean') this.problems.push('ownTapes must be true or false') }

  costWindows (policy) {
    if (!('costWindows' in policy)) return
    if (!Array.isArray(policy.costWindows)) { this.problems.push('costWindows must be a list'); return }
    for (const entry of policy.costWindows) {
      if (this.shaped('a costWindows entry', entry, ['id', 'tape', 'window'], ['id', 'tape'])) {
        this.checkId('costWindows', entry.id)
        this.checkTape('costWindows', entry.tape)
        if ('window' in entry && !/^\d+\.\.\d+$/.test(entry.window)) this.problems.push('a costWindows window must be FROM..TO, not ' + entry.window)
      }
    }
  }

  vanillaPair (policy) {
    if ('vanillaPair' in policy && this.shaped('vanillaPair', policy.vanillaPair, ['id', 'tape'], ['id', 'tape'])) {
      this.checkId('vanillaPair', policy.vanillaPair.id)
      this.checkTape('vanillaPair', policy.vanillaPair.tape)
    }
  }

  water (policy) {
    if (!('water' in policy && this.shaped('water', policy.water, ['reach', 'class'], []))) return
    if ('reach' in policy.water && typeof policy.water.reach !== 'boolean') this.problems.push('water.reach must be true or false')
    if ('class' in policy.water && policy.water.class !== 'water32') this.problems.push('water.class takes water32')
  }

  designed (policy) {
    if (!('designed' in policy)) return
    if (!isObject(policy.designed)) { this.problems.push('designed must be an object of <held zone>/<tape> keys'); return }
    for (const [key, value] of Object.entries(policy.designed)) this.designedKey(key, value)
  }

  designedKey (key, value) {
    const [heldZone, heldTape] = key.split('/')
    if (!this.held[heldZone]?.includes(heldTape)) this.problems.push('designed key ' + key + ' names no tape of a held zone')
    if (Array.isArray(value) && !value.length) this.problems.push('designed ' + key + ' lists no entry')
    if (Array.isArray(value)) {
      const combined = value.filter(item => item?.combinedExpect || item?.traceHashes)
      if (combined.length > 1) this.problems.push('designed ' + key + ' may have at most one combinedExpect window')
      if (combined.length === 1) {
        const dest = combined[0]
        for (const other of value) {
          if (other === dest || !isObject(other)) continue
          if (other.to === undefined || !isStrings(other.kinds) || !other.kinds.length) {
            this.problems.push('designed ' + key + ' sibling windows beside combinedExpect must be bounded with kinds')
          } else if (Number.isInteger(dest.from) && Number.isInteger(dest.to) && Number.isInteger(other.from) && Number.isInteger(other.to) &&
              !(other.to < dest.from || other.from > dest.to)) {
            this.problems.push('designed ' + key + ' sibling windows must not overlap the combinedExpect window')
          }
        }
      }
    }
    for (const entry of [value].flat()) this.designedEntry(key, entry)
  }

  designedEntry (key, entry) {
    if (!this.shaped('designed ' + key, entry, ['why', 'from', 'to', 'kinds', 'targets', 'variables', 'snapshots', 'combinedExpect', 'combinedOverrides', 'traceHashes'], ['why', 'from'])) return
    if (typeof entry.why !== 'string' || !entry.why) this.problems.push('designed ' + key + ' needs a why')
    if (!Number.isInteger(entry.from) || entry.from < 0) this.problems.push('designed ' + key + ' from must be a tick')
    if ('to' in entry && !(Number.isInteger(entry.to) && entry.to >= entry.from)) this.problems.push('designed ' + key + ' to must be a tick at or after from')
    if ('snapshots' in entry && !(entry.kinds?.includes('snapshot') && entry.to !== undefined && isObject(entry.snapshots) &&
        Object.keys(entry.snapshots).length && Object.entries(entry.snapshots).every(([tick, hashes]) =>
          isTickKey(tick, entry.from, entry.to) && isStrings(hashes) &&
          hashes.length === 2 && hashes.every(hash => /^[a-f0-9]{16}$/.test(hash))))) {
      this.problems.push('designed ' + key + ' needs reviewed snapshot pairs inside its window')
    }
    if ('traceHashes' in entry && !entry.combinedExpect) this.problems.push('trace hashes require combined expectations')
    if ('combinedExpect' in entry && 'combinedOverrides' in entry) {
      this.problems.push('designed ' + key + ' cannot combine combinedExpect and combinedOverrides')
    }
    // an omitted pair keeps an unresolved route runnable, but never authorizes its differences
    const checkedPair = isStrings(entry.traceHashes) && entry.traceHashes.length === 2 &&
      entry.traceHashes.every(hash => /^[a-f0-9]{64}$/.test(hash))
    if ('combinedExpect' in entry && !((checkedPair || !('traceHashes' in entry)) && entry.to !== undefined &&
        isExpectMap(entry.combinedExpect, entry.from, entry.to) &&
        [entry.from, entry.to].every(tick => isObject(entry.combinedExpect[tick]) && Object.keys(entry.combinedExpect[tick]).length))) {
      this.problems.push('designed ' + key + ' needs combined expectations at both ends')
    }
    if ('combinedOverrides' in entry && !(entry.to !== undefined && isExpectMap(entry.combinedOverrides, entry.from, entry.to))) {
      this.problems.push('designed ' + key + ' combinedOverrides must map ticks in from..to to non-empty scalar field patches')
    }
    this.designedLists(key, entry)
  }

  designedLists (key, entry) {
    if ('kinds' in entry && !(isStrings(entry.kinds) && entry.kinds.length && entry.kinds.every(kind => DESIGNED_KINDS.includes(kind)))) {
      this.problems.push('designed ' + key + ' kinds takes some of ' + DESIGNED_KINDS.join(', '))
    }
    if ('targets' in entry && !(isStrings(entry.targets) && entry.targets.length && entry.targets.every(Boolean))) {
      this.problems.push('designed ' + key + ' targets must be a list of sprite names')
    }
    if ('variables' in entry && !(entry.kinds?.includes('variable') && isStrings(entry.variables) && entry.variables.length &&
        entry.variables.every(name => name.length > 0 && !name.endsWith(' (list)')))) {
      this.problems.push('designed ' + key + ' variables requires kinds to include variable and a non-empty list of variable names')
    }
  }

  intended (policy) {
    if (!('intended' in policy)) return
    if (!Array.isArray(policy.intended)) { this.problems.push('intended must be a list'); return }
    for (const entry of policy.intended) {
      if (!this.shaped('an intended entry', entry, ['why', 'tapes', 'from', 'names'], ['why', 'tapes', 'from'])) continue
      if (!isNonEmptyString(entry.why)) this.problems.push('an intended entry needs a why')
      if (isStrings(entry.tapes) && entry.tapes.length) entry.tapes.forEach(name => this.checkTape('intended', name))
      else this.problems.push('intended tapes must be a list of tape names')
      if (!Number.isInteger(entry.from) || entry.from < 0) this.problems.push('intended from must be a tick')
      if ('names' in entry && !(isStrings(entry.names) && entry.names.length && entry.names.every(Boolean))) this.problems.push('intended names must be a list of names')
      if (entry.from === 0 && !entry.names) this.problems.push('an intended entry from tick 0 needs names')
    }
  }

  runAll (policy) {
    this.tapeLists(policy)
    this.stringLists(policy)
    this.ownTapes(policy)
    this.costWindows(policy)
    this.vanillaPair(policy)
    this.water(policy)
    this.designed(policy)
    this.intended(policy)
    return this.problems
  }
}

// full destination comparisons can hold over 226k differences after a zone change
// a visual window needs at most a picture, render and snapshot per tick, plus room to detect truncation
export function comparisonLimit (designed) {
  const windows = [designed].flat().filter(Boolean)
  if (windows.some(entry => entry.combinedExpect)) return 250_000
  const visualTicks = windows.reduce((ticks, entry) =>
    ticks + (entry.targets && entry.to !== undefined ? entry.to - entry.from + 1 : 0), 0)
  return Math.max(MAX_DIFFERENCES, Math.min(10_000, 3 * visualTicks + 1))
}
export const hasDesignedChecks = designed => [designed].flat().some(entry => Boolean(entry && (entry.combinedExpect || entry.traceHashes || entry.snapshots)))
const untiedDifferences = d => (d.differences ?? []).filter(x => x.kind !== 'snapshot-tie')
const expectMismatches = d => d.summary.expect?.mismatches ?? []
const differingKind = key => ['render', 'picture', 'snapshot'].includes(key) ? key : key.endsWith(' (list)') ? 'list' : 'variable'
const differingTickKinds = d => Object.keys(d.differingTicks ?? {}).filter(key => key !== 'snapshot-tie').map(differingKind)
const differingVariableNames = d => Object.keys(d.differingTicks ?? {}).filter(key => key !== 'snapshot-tie' && differingKind(key) === 'variable')

// build the combined-side expect map from a standalone tape's expect block and its designed window(s):
// combinedExpect replaces only standalone ticks inside its bounded window; combinedOverrides patches existing ticks
export function applyCombinedExpectations (baseExpect, designed) {
  const expect = Object.fromEntries(Object.entries(baseExpect ?? {}).map(([tick, fields]) => [tick, {...fields}]))
  let changed = false
  for (const entry of [designed].flat().filter(Boolean)) {
    if (entry.combinedExpect) {
      for (const tick of Object.keys(expect)) {
        const at = Number(tick)
        if (at >= entry.from && at <= entry.to) delete expect[tick]
      }
      for (const [tick, fields] of Object.entries(entry.combinedExpect)) expect[tick] = {...fields}
      changed = true
    }
    if (entry.combinedOverrides) {
      for (const [tick, patch] of Object.entries(entry.combinedOverrides)) {
        if (!Object.hasOwn(expect, tick)) throw new Error('combinedOverrides tick ' + tick + ' is not an existing expected tick')
        expect[tick] = {...expect[tick], ...patch}
      }
      changed = true
    }
  }
  return {changed, expect}
}

// why a comparison's required assertions are missing or failed, or null when satisfied
export function assertionProblem (summary, requiredCounts = null) {
  const expect = summary?.expect
  const mismatches = expect?.mismatches ?? []
  if (mismatches.length) {
    const first = mismatches[0]
    return 'expectation mismatch at tick ' + first.tick + ' ' + first.name + ' (run ' + first.run + ')'
  }
  if (!requiredCounts) return null
  const [needA, needB] = requiredCounts
  if (!(needA > 0 || needB > 0)) return null
  if (!expect) return 'missing required assertions'
  if (expect.skipped) return 'required assertions were skipped'
  if (!Array.isArray(expect.checked) || expect.checked.length !== 2) return 'missing required assertion counts for both sides'
  if (expect.checked[0] !== needA || expect.checked[1] !== needB) {
    return 'checked ' + expect.checked[0] + '/' + expect.checked[1] + ' assertions, expected ' + needA + '/' + needB
  }
  return null
}

// why a pair is not a candidate for class water32 (refuses assertion failures and zero qualifying shots), or null
export function waterPolicyRefusal (d, zone, policy) {
  if (expectMismatches(d).length) return 'assertion mismatch at tick ' + expectMismatches(d)[0].tick
  const kinds = Object.keys(d.differingTicks ?? {}).filter(name => name !== 'snapshot' && name !== 'snapshot-tie')
  if (!d.differences || kinds.length) return 'other names differ: ' + kinds.slice(0, 5).join(', ')
  // an expect mismatch or a tie-cap breach is a recorded difference w/o a differing-ticks name
  const others = d.differences.filter(x => !['snapshot', 'snapshot-tie'].includes(x.kind))
  if (others.length) return 'other differences: ' + [...new Set(others.map(x => x.kind))].join(', ')
  const shots = d.differences.filter(x => x.kind === 'snapshot')
  if (!shots.length) return 'no qualifying snapshot differences'
  if (shots.length !== (d.differingTicks?.snapshot ?? 0) || shots.length >= MAX_DIFFERENCES) return 'more snapshot differences than recorded'
  if (policy?.water?.class !== 'water32') return 'zones/' + zone + '/tapes/gate.json names no water32 class'
  return null
}

// why a multi project's designed entry refuses a pair's differences, or null when it accepts
export function designedRefusal (d, entry) {
  const {from, to, kinds, targets, variables, snapshots, combinedExpect} = entry
  const mismatches = expectMismatches(d)
  if (mismatches.length) return combinedExpect ? 'destination assertions failed' : 'assertion mismatch at tick ' + mismatches[0].tick
  if (combinedExpect && (d.summary.ticks !== to || d.summary.expect?.skipped || d.summary.expect?.checked?.length !== 2 ||
      !d.summary.expect.checked.every(n => n > 0))) return 'destination assertions failed'
  if (to === undefined) return 'an open window cannot authorize differences'
  if (combinedExpect && !entry.traceHashes) return 'destination has no reviewed trace pair'
  if (combinedExpect && entry.traceHashes.some((hash, i) => d.summary.runs?.[i]?.traceSha256 !== hash)) {
    return 'destination trace differs from reviewed gameplay'
  }
  const untied = untiedDifferences(d)
  if (snapshots) {
    const shots = untied.filter(row => row.kind === 'snapshot')
    const seen = new Set(shots.map(row => String(row.tick)))
    if (shots.length !== Object.keys(snapshots).length || seen.size !== shots.length ||
        (d.differingTicks?.snapshot !== undefined && d.differingTicks.snapshot !== shots.length) ||
        shots.some(row => snapshots[row.tick]?.[0] !== row.a || snapshots[row.tick]?.[1] !== row.b)) {
      return 'snapshot pair differs from reviewed frames'
    }
  }
  const early = untied.find(x => !(x.tick >= from))
  if (early) return 'a ' + early.kind + ' difference at tick ' + early.tick + ', before ' + from
  if (to !== undefined) {
    if (untied.length >= comparisonLimit(entry)) return 'more differences than recorded'
    const late = untied.find(x => !(x.tick <= to))
    if (late) return 'a ' + late.kind + ' difference at tick ' + late.tick + ', after ' + to
  }
  const other = kinds && [...untied.map(x => x.kind), ...differingTickKinds(d)].find(kind => !kinds.includes(kind))
  if (other) return 'a ' + other + ' difference, not ' + kinds.join(' or ')
  if (!snapshots && !combinedExpect && (untied.some(row => row.kind === 'snapshot') || differingTickKinds(d).includes('snapshot'))) {
    return 'snapshot window has no reviewed frames'
  }
  if (variables) {
    if (untied.length >= comparisonLimit(entry)) return 'more differences than recorded'
    const strayVar = untied.find(row => row.kind === 'variable' && !variables.includes(row.name))
    if (strayVar) return 'a variable difference ' + strayVar.name + ' at tick ' + strayVar.tick + ', not ' + variables.join(' or ')
    const strayTickVar = differingVariableNames(d).find(name => !variables.includes(name))
    if (strayTickVar) return 'a variable difference ' + strayTickVar + ', not ' + variables.join(' or ')
  }
  if (!targets) return null
  if (untied.length >= comparisonLimit(entry)) return 'more differences than recorded'
  for (const row of untied.filter(row => ['render', 'picture'].includes(row.kind))) {
    const projection = row.projections?.find(item => JSON.stringify(item.targets) === JSON.stringify(targets))
    if (!projection) return 'missing complete ' + row.kind + ' rows at tick ' + row.tick
    if (projection.stray !== null) return 'a row of ' + projection.stray + ' at tick ' + row.tick
  }
  return null
}

// validates a multi-window designed policy list against a comparison's differences
export function designedListRefusal (d, entries) {
  const mismatches = expectMismatches(d)
  if (mismatches.length) return entries.some(entry => entry.combinedExpect) ? 'destination assertions failed' : 'assertion mismatch at tick ' + mismatches[0].tick
  const within = entry => x => x.tick >= entry.from && !(x.tick > entry.to), tie = x => x.kind === 'snapshot-tie'
  const kept = untiedDifferences(d)
  if (kept.length >= comparisonLimit(entries)) return 'more differences than recorded'
  const outside = kept.find(x => !entries.some(entry => within(entry)(x)))
  if (outside) return 'a ' + outside.kind + ' difference at tick ' + outside.tick + ', outside every window'
  const kinds = entries.every(entry => entry.kinds) && entries.flatMap(entry => entry.kinds)
  const other = kinds && differingTickKinds(d).find(kind => !kinds.includes(kind))
  if (other) return 'a ' + other + ' difference, not ' + kinds.join(' or ')
  if (entries.every(entry => !entry.combinedExpect && entry.snapshots) &&
      d.differingTicks?.snapshot !== undefined &&
      d.differingTicks.snapshot !== kept.filter(row => row.kind === 'snapshot').length) {
    return 'snapshot pair differs from reviewed frames'
  }
  const variableWindows = entries.filter(entry => !entry.kinds || entry.kinds.includes('variable'))
  if (variableWindows.length && variableWindows.every(entry => entry.variables)) {
    const allowedVars = variableWindows.flatMap(entry => entry.variables)
    const strayTickVar = differingVariableNames(d).find(name => !allowedVars.includes(name))
    if (strayTickVar) return 'a variable difference ' + strayTickVar + ', not ' + allowedVars.join(' or ')
  }
  for (const entry of entries) {
    const windowed = {
      ...d,
      differences: (d.differences ?? []).filter(x => tie(x) || within(entry)(x)),
      differingTicks: {},
      summary: {
        ...d.summary,
        ...(d.summary.expect ? {expect: {...d.summary.expect, mismatches: mismatches.filter(within(entry))}} : {}),
      },
    }
    const refusal = designedRefusal(windowed, entry)
    if (refusal) return refusal
  }
  return null
}

// * an entry the base already holds came w/ an earlier change, so it excuses nothing in this one
export function intendedByTape (entries, before = []) {
  const byTape = {}
  for (const entry of entries.filter(entry => !before.some(old => isDeepStrictEqual(old, entry)))) {
    for (const tape of entry.tapes) {
      if (Object.hasOwn(byTape, tape)) throw new Error('two new intended entries name ' + tape)
      byTape[tape] = entry
    }
  }
  return byTape
}

// a summary w/o the expected values only the old build misses once the intended difference has started
export function withoutOldMisses (summary, {from}) {
  if (!summary.expect?.mismatches) return summary
  return {...summary, expect: {...summary.expect, mismatches: summary.expect.mismatches.filter(x => x.run !== 'b' || x.tick < from)}}
}

// why a new build's difference from the old one isn't the intended one, or null when it is
export function intendedRefusal (d, {from, names}) {
  const found = untiedDifferences(d)
  if (!found.length || !d.differingTicks) return 'no record of what differs'
  // recorded in tick order, so the cap can't hide an early one
  const early = found.find(x => !(x.tick >= from))
  if (early) return 'a ' + early.kind + ' difference at tick ' + early.tick + ', before ' + from
  const other = found.find(x => !['variable', 'list', 'render', 'picture', 'snapshot', 'expect'].includes(x.kind))
  if (other) return 'a ' + other.kind + ' difference'
  const stray = names && Object.keys(d.differingTicks).find(name => name !== 'snapshot-tie' && !names.includes(name))
  return stray ? 'a difference in ' + stray : null
}

const COMPARE_RENAME_KINDS = ['targets', 'variables', 'lists', 'broadcasts', 'procedures']
const COMPARE_NAME_LISTS = {drop: ['variables', 'lists', 'targets'], fill: ['variables', 'lists']}
const ZONE_ENTRY_KEYS = ['id', 'source', 'index', 'preset', 'compare', 'compareSha256', 'compareByteLength']
const ZONE_ENTRY_REQUIRED = ['id', 'index', 'preset', 'compare', 'compareSha256', 'compareByteLength']
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex')
const isSha256 = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value)
const isNonEmptyString = value => typeof value === 'string' && value.length > 0
const isZoneId = value => isNonEmptyString(value) && !/[\\/]/.test(value) && value !== '.' && value !== '..'

// canonical UTF-8 json encoding used by tools/build/build.mjs for zones.json & compare-<zone>.json receipts
export const canonicalJsonBytes = value => Buffer.from(JSON.stringify(value, null, 2) + '\n')

// validate one compare map's rename sections & optional zone-level target consistency against zones.json
export function compareMapProblems (map, {zoneId = '<zone>', renamed = null, shared = null} = {}) {
  if (!isObject(map)) return ['compare map for ' + zoneId + ' must be a JSON object']
  const problems = []
  for (const [section, value] of Object.entries(map)) {
    if (Object.hasOwn(COMPARE_NAME_LISTS, section)) {
      const allowed = COMPARE_NAME_LISTS[section]
      if (!isObject(value) || Object.entries(value).some(([key, names]) => !allowed.includes(key) || !isStrings(names))) {
        problems.push('compare map for ' + zoneId + ' has invalid ' + section + ' section')
      }
    } else if (!COMPARE_RENAME_KINDS.includes(section) || !isObject(value) ||
        Object.entries(value).some(([key, mapped]) => !key || !isNonEmptyString(mapped))) {
      problems.push('compare map for ' + zoneId + ' has invalid ' + section + ' section')
    }
  }
  if (isObject(renamed)) {
    const expectedTargets = Object.fromEntries(Object.entries(renamed).filter(([src, dst]) => src !== dst))
    if (!isDeepStrictEqual(map.targets ?? {}, expectedTargets)) {
      problems.push('compare map for ' + zoneId + ' targets differ from zones.json renamed.' + zoneId)
    }
    const own = new Set([...Object.values(renamed), ...(Array.isArray(shared) ? shared : [])])
    const badDrop = (map.drop?.targets ?? []).find(name => own.has(name))
    if (badDrop) problems.push('compare map for ' + zoneId + ' drops own or shared target ' + badDrop)
  }
  return problems
}

function heldZoneEntriesProblems (held, expectedZones, pointerZones, requirePointer) {
  const problems = []
  if (!Array.isArray(held) || !held.length) return ['zones.json lists no held zones']
  if (requirePointer || pointerZones !== undefined) {
    if (!Array.isArray(pointerZones) || !isDeepStrictEqual(held, pointerZones)) {
      problems.push('zones.json zones list differs from build pointer')
    }
  }
  const seen = new Set()
  for (const [i, entry] of held.entries()) {
    if (!isObject(entry) || Object.keys(entry).some(k => !ZONE_ENTRY_KEYS.includes(k)) ||
        ZONE_ENTRY_REQUIRED.some(k => !(k in entry))) {
      problems.push('zones.json entry ' + i + ' has invalid shape')
      continue
    }
    if (!isZoneId(entry.id) || seen.has(entry.id)) problems.push('zones.json entry ' + i + ' has invalid or duplicate zone id')
    seen.add(entry.id)
    if ('source' in entry && !isZoneId(entry.source)) problems.push('zones.json entry ' + entry.id + ' has invalid source')
    if (entry.index !== i + 1 || !isDeepStrictEqual(entry.preset, {s3k_zone_index: i + 1})) {
      problems.push('zones.json entry ' + entry.id + ' has wrong index or preset')
    }
    if (entry.compare !== 'compare-' + entry.id + '.json') {
      problems.push('zones.json entry ' + entry.id + ' names non-canonical compare file ' + String(entry.compare))
    }
    if (!isSha256(entry.compareSha256) || !Number.isSafeInteger(entry.compareByteLength) || entry.compareByteLength <= 0) {
      problems.push('zones.json entry ' + entry.id + ' lacks compare map digest or byte length')
    }
  }
  if (Array.isArray(expectedZones)) {
    const replicated = held.some(entry => entry?.source !== undefined)
    const badManifest = replicated
      ? (held.length < expectedZones.length ||
          expectedZones.some((name, i) => held[i]?.id !== name || held[i]?.source !== undefined) ||
          held.slice(expectedZones.length).some(entry => !expectedZones.includes(entry?.source)))
      : (held.length !== expectedZones.length || expectedZones.some((name, i) => held[i]?.id !== name))
    if (badManifest) problems.push('zones.json held zones disagree with manifest')
  }
  return problems
}

// bind raw zones.json bytes to canonical exact bytes, archive/profile/zone identity & optional build pointer metadata
export function bindZonesReceipt (zonesBytes, expected) {
  if (!(zonesBytes instanceof Uint8Array) || !zonesBytes.length) {
    return {problems: ['missing zones.json bytes'], receipt: null, zonesReceiptSha256: null, zones: []}
  }
  const raw = Buffer.from(zonesBytes), digest = sha256(raw), problems = []
  const {zone, archiveId, finalSha256, profile, acts, tier, expectedZones, pointerZones, pointerZonesReceiptSha256, requirePointer = false} = expected ?? {}
  if (requirePointer || pointerZonesReceiptSha256 !== undefined) {
    if (!isSha256(pointerZonesReceiptSha256) || pointerZonesReceiptSha256 !== digest) {
      problems.push('zones.json bytes differ from pointer zonesReceiptSha256')
    }
  }
  let receipt
  try { receipt = JSON.parse(raw.toString('utf8')) } catch {
    return {problems: [...problems, 'zones.json is not valid JSON'], receipt: null, zonesReceiptSha256: digest, zones: []}
  }
  if (!isObject(receipt)) return {problems: [...problems, 'zones.json must be a JSON object'], receipt: null, zonesReceiptSha256: digest, zones: []}
  if (!raw.equals(canonicalJsonBytes(receipt))) problems.push('zones.json bytes are not canonical JSON')
  if (!isNonEmptyString(zone) || receipt.zone !== zone) problems.push('zones.json zone identity does not match ' + String(zone))
  if (!isNonEmptyString(archiveId) || receipt.archiveId !== archiveId) problems.push('zones.json archiveId does not match ' + String(archiveId))
  if (!isNonEmptyString(profile) || receipt.profile !== profile) problems.push('zones.json profile does not match ' + String(profile))
  if (!Array.isArray(acts) || !isDeepStrictEqual(receipt.acts, acts)) problems.push('zones.json acts do not match selected archive')
  if (!isNonEmptyString(tier) || receipt.tier !== tier) problems.push('zones.json tier does not match ' + String(tier))
  if (!isSha256(finalSha256) || receipt.finalSha256 !== finalSha256) problems.push('zones.json finalSha256 does not match selected archive')
  problems.push(...heldZoneEntriesProblems(receipt.zones, expectedZones, pointerZones, requirePointer))
  if (!Array.isArray(receipt.shared) || receipt.shared.some(name => !isNonEmptyString(name))) {
    problems.push('zones.json shared must be a list of target names')
  }
  if (!isObject(receipt.renamed) || !Array.isArray(receipt.zones) || Object.keys(receipt.renamed).length !== receipt.zones.length ||
      receipt.zones.some(entry => typeof entry?.id !== 'string' || !isObject(receipt.renamed[entry.id]) ||
        Object.entries(receipt.renamed[entry.id]).some(([src, dst]) => !src || !isNonEmptyString(dst)))) {
    problems.push('zones.json renamed must map every held zone')
  }
  return {problems, receipt, zonesReceiptSha256: digest, zones: Array.isArray(receipt.zones) ? receipt.zones : []}
}

// bind one compare-<zone>.json's raw bytes to its zones.json entry digest, byte length, canonical json & zone identity
export function bindCompareMap (entry, compareBytes, zonesReceipt = null) {
  const file = String(entry?.compare ?? '<compare-map>')
  if (!isObject(entry) || !isZoneId(entry.id) || entry.compare !== 'compare-' + entry.id + '.json' ||
      !isSha256(entry.compareSha256) || !Number.isSafeInteger(entry.compareByteLength) || entry.compareByteLength <= 0) {
    return {problems: ['invalid bound compare map entry for ' + file], map: null, bytes: null, sha256: null, byteLength: 0}
  }
  if (!(compareBytes instanceof Uint8Array) || !compareBytes.length) {
    return {problems: ['missing compare map bytes for ' + file], map: null, bytes: null, sha256: null, byteLength: 0}
  }
  const raw = Buffer.from(compareBytes), digest = sha256(raw), problems = []
  if (raw.length !== entry.compareByteLength || digest !== entry.compareSha256) {
    problems.push(file + ' bytes differ from bound compareSha256 or compareByteLength')
  }
  let map
  try { map = JSON.parse(raw.toString('utf8')) } catch {
    return {problems: [...problems, file + ' is not valid JSON'], map: null, bytes: raw, sha256: digest, byteLength: raw.length}
  }
  if (!raw.equals(canonicalJsonBytes(map))) problems.push(file + ' bytes are not canonical JSON')
  problems.push(...compareMapProblems(map, {
    zoneId: entry.id,
    renamed: zonesReceipt?.renamed?.[entry.id] ?? null,
    shared: zonesReceipt?.shared ?? null,
  }))
  return {problems, map, bytes: raw, sha256: digest, byteLength: raw.length}
}

// count zip entries & total uncompressed encoded asset bytes (excluding project.json), with zip64 support
export function zipEntries (bytes) {
  let end = bytes.length - 22
  while (end >= 0 && (bytes.readUInt32LE(end) !== 0x06054b50 || end + 22 + bytes.readUInt16LE(end + 20) !== bytes.length)) end--
  if (end < 0) throw new Error('Not a zip archive')
  let at = bytes.readUInt32LE(end + 16), size = bytes.readUInt32LE(end + 12)
  if (end >= 20 && bytes.readUInt32LE(end - 20) === 0x07064b50) {
    const record = Number(bytes.readBigUInt64LE(end - 12))
    if (bytes.readUInt32LE(record) !== 0x06064b50) throw new Error('Invalid ZIP64 directory')
    at = Number(bytes.readBigUInt64LE(record + 48))
    size = Number(bytes.readBigUInt64LE(record + 40))
  }
  const until = at + size
  let entries = 0, encoded = 0
  while (at < until) {
    if (bytes.readUInt32LE(at) !== 0x02014b50) throw new Error('Invalid ZIP directory member')
    entries++
    const nameLength = bytes.readUInt16LE(at + 28)
    const extra = at + 46 + nameLength, extraEnd = extra + bytes.readUInt16LE(at + 30)
    if (bytes.toString('utf8', at + 46, extra) !== 'project.json') {
      let length = bytes.readUInt32LE(at + 24)
      if (length === 0xffffffff) {
        let field = extra
        while (field + 4 <= extraEnd && bytes.readUInt16LE(field) !== 1) field += 4 + bytes.readUInt16LE(field + 2)
        if (field + 12 > extraEnd || bytes.readUInt16LE(field + 2) < 8) throw new Error('Missing ZIP64 member size')
        length = Number(bytes.readBigUInt64LE(field + 4))
      }
      encoded += length
    }
    at = extraEnd + bytes.readUInt16LE(at + 32)
  }
  if (at !== until) throw new Error('Invalid ZIP directory size')
  return {entries, encoded}
}

// whether a tape can run on scratch (sonic-only): no character selector assertion and no non-sonic character request
export function isSonicOnlyTape (source) {
  if (Object.values(source.expect ?? {}).some(values => Object.hasOwn(values, 's3k_character'))) return false
  return !(source.inputs ?? []).some(input => Object.hasOwn(input.set ?? {}, 's3k_character') && input.set.s3k_character !== 1)
}

// remove redundant sonic-alone character selector from a tape copy for scratch archives
export function projectSonicOnlyTape (source, file = '<tape>') {
  if (Object.values(source.expect ?? {}).some(values => Object.hasOwn(values, 's3k_character'))) {
    throw new Error('Scratch tape cannot assert a character selector: ' + file)
  }
  let changed = false
  const inputs = source.inputs.flatMap(input => {
    if (!Object.hasOwn(input.set ?? {}, 's3k_character')) return [input]
    if (input.set.s3k_character !== 1) throw new Error('Scratch tape requests a character other than Sonic alone: ' + file)
    const set = {...input.set}
    delete set.s3k_character
    changed = true
    return Object.keys(set).length ? [{...input, set}] : []
  })
  return {changed, tape: changed ? {...source, inputs} : source}
}
