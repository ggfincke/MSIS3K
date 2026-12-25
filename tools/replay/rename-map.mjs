// tools/replay/rename-map.mjs
// generate a vocabulary rename map from frozen archives' declarations, a source revision's provenance & a rules file

import {execFileSync} from 'node:child_process'
import {readFileSync, readdirSync, writeFileSync} from 'node:fs'
import {join, resolve, dirname} from 'node:path'
import {fileURLToPath} from 'node:url'

// usage: node tools/replay/rename-map.mjs --archives DIR --source REV --rules FILE --out FILE
// reads every .sb3 in DIR, the engine & zone modules at REV & the rules, writes the map observe --rename-map takes &
// prints per-class counts & each unplaced name's decision. the rules file is RenameRules
const args = {}
for (let i = 2; i < process.argv.length; i += 2) {
  const name = process.argv[i]?.slice(2), value = process.argv[i + 1]
  if (!process.argv[i]?.startsWith('--') || !['archives', 'source', 'rules', 'out'].includes(name) || value === undefined || value.startsWith('--') || Object.hasOwn(args, name)) throw new Error('Use --archives DIR, --source REV, --rules FILE and --out FILE')
  args[name] = value
}
if (!(args.archives && args.source && args.rules && args.out)) throw new Error('Use --archives DIR, --source REV, --rules FILE and --out FILE')
/**
 * A forms rule: an id's new form under its owner.
 * @typedef {Object} RenameForm
 * @property {string} [prefix] when given, the id's prefix must be it
 * @property {string} [needs] when given, the kind must declare <needs>_<the id's rest>
 * @property {string} to the new prefix the id's rest follows
 * @property {string} class the count class it reports under
 */
/**
 * The rules file.
 * @typedef {Object} RenameRules
 * @property {string[]} zones an archive's zone is the one its file name starts w/, then '-'
 * @property {Array<[string, string]>} owners [path prefix, owner] for the modules that name ids
 * @property {string} home the zone whose ids are renamed
 * @property {string} shared the owner of an id another zone declares or another owner names
 * @property {string} idPrefix the regex alternatives an id to rename starts w/, then '_'
 * @property {string[]} bare the prefixes that alone say nothing
 * @property {string} embedding a regex whose two groups split an id that embeds another
 * @property {Object<string, [string, string]>} decided id -> [owner, reason], for ids the rule cannot place
 * @property {Array<{pattern: string, owner: string, reason: string}>} decidedPatterns as decided, by regex
 * @property {Object<string, RenameForm[]>} forms by owner; the first rule that fits wins & no rule leaves the id
 *   unplaced
 * @property {{renamed: Object<string, string>, zoneWord: string, kept: Object<string, string>, sharedTo: string}}
 *   targets renamed old -> new name, zoneWord a regex, kept name -> reason, sharedTo the shared word
 * @property {string} zoneWord the regex a new name must not match
 */
/** @type {RenameRules} */
const rules = JSON.parse(readFileSync(resolve(args.rules), 'utf8'))
const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const git = (...argv) => execFileSync('git', ['-C', root, ...argv], {maxBuffer: 1 << 28}).toString()

// every declared name of every archive: variables (stage & sprite locals), lists, broadcasts, targets & procedure
// prototypes, w/ the zones whose archives declare it
const KINDS = ['variables', 'lists', 'broadcasts', 'targets', 'procedures']
const declared = Object.fromEntries(KINDS.map(kind => [kind, new Map()]))
const archives = readdirSync(resolve(args.archives)).filter(name => name.endsWith('.sb3')).sort()
if (!archives.length) throw new Error(args.archives + ' holds no .sb3 archives')
for (const file of archives) {
  const zone = rules.zones.find(name => file.startsWith(name + '-'))
  if (!zone) throw new Error(file + ' starts w/ none of the rules\' zones')
  const project = JSON.parse(execFileSync('unzip', ['-p', join(resolve(args.archives), file), 'project.json'], {maxBuffer: 1 << 30}))
  const note = (kind, name) => { if (!declared[kind].has(name)) declared[kind].set(name, new Set()); declared[kind].get(name).add(zone) }
  for (const target of project.targets) {
    note('targets', target.name)
    for (const [name] of Object.values(target.variables ?? {})) note('variables', name)
    for (const [name] of Object.values(target.lists ?? {})) note('lists', name)
    for (const name of Object.values(target.broadcasts ?? {})) note('broadcasts', name)
    for (const block of Object.values(target.blocks ?? {})) if (block?.opcode === 'procedures_prototype') note('procedures', block.mutation.proccode)
  }
}

// provenance: who names an id in code (comments stripped) at REV: the whole id as a literal, else a dynamic prefix
// ('x_'+..., `x_${...}`, f'x_{...}') or a literal the id extends at an underscore; the bare prefixes say nothing
// the authoring modules are .mjs before the python cutover & .py after, so either revision reads
const BARE = new Set(rules.bare)
const literal = new Map(), prefixes = []
// js drops block comments & // comments; python drops docstrings & # comments (whole-line, or after whitespace & before
// a space, so a '#' inside a string such as 'bset #1' stays)
const stripComments = (path, text) => path.endsWith('.py')
  ? text.replace(/("""|''')[\s\S]*?\1/g, '').replace(/^[ \t]*#.*$/gm, '').replace(/[ \t]+#[ \t].*$/gm, '')
  : text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:'"`\\])\/\/.*$/gm, '$1')
for (const path of git('ls-tree', '-r', '--name-only', args.source, '--', ...new Set(rules.owners.map(([prefix]) => prefix.split('/')[0]))).split('\n').filter(path => path.endsWith('.mjs') || path.endsWith('.py'))) {
  const owner = rules.owners.find(([prefix]) => path.startsWith(prefix))?.[1]
  if (!owner) continue
  const code = stripComments(path, git('show', args.source + ':' + path))
  // a python f-string's interpolation opens w/ a bare '{' where a js template literal's opens w/ '${'
  const interpolated = path.endsWith('.py') ? '{' : '${'
  for (const match of code.matchAll(new RegExp('\\b(?:' + rules.idPrefix + ')_[A-Za-z0-9_]*', 'g'))) {
    const token = match[0], after = code.slice(match.index + token.length, match.index + token.length + 6)
    if (!literal.has(token)) literal.set(token, new Set())
    literal.get(token).add(owner)
    if ((/^['"`]\s*\+/.test(after) || after.startsWith(interpolated)) && !BARE.has(token)) prefixes.push({token, owner})
  }
}
function ownersOf (id) {
  if (literal.has(id)) return {owners: literal.get(id), via: 'literal'}
  const dynamic = prefixes.filter(({token}) => id.startsWith(token))
  if (dynamic.length) return {owners: new Set(dynamic.map(({owner}) => owner)), via: 'prefix ' + [...new Set(dynamic.map(({token}) => token))].join(',')}
  const extended = [...literal.keys()].filter(token => !BARE.has(token) && id.startsWith(token + '_')).sort((a, b) => b.length - a.length)[0]
  if (extended) return {owners: literal.get(extended), via: 'extends ' + extended}
  return {owners: new Set(), via: 'none'}
}

// an id's owner, from the rules' decisions, else its provenance & the zones that declare it (an id the home zone alone
// names & declares stays the home zone's), then its new form by owner
const embedding = new RegExp(rules.embedding), idPattern = new RegExp('^(' + rules.idPrefix + ')_(.+)$')
const decidedPatterns = rules.decidedPatterns.map(({pattern, owner, reason}) => ({pattern: new RegExp(pattern), owner, reason}))
const placed = [], unplaced = [], counts = {}
const count = (kind, cls) => { counts[kind] ??= {}; counts[kind][cls] = (counts[kind][cls] ?? 0) + 1 }
function renameId (id, kind) {
  const embedded = embedding.exec(id)
  if (embedded) { const inner = renameId(embedded[2], kind); return inner && {...inner, id: embedded[1] + inner.id, cls: 'embedding ' + inner.cls} }
  const match = idPattern.exec(id)
  if (!match) return null
  const [, prefix, rest] = match
  const decided = rules.decided[id] ? {owner: rules.decided[id][0], reason: rules.decided[id][1]} : decidedPatterns.find(({pattern}) => pattern.test(id))
  let owner, via
  if (decided) [owner, via] = [decided.owner, 'decided: ' + decided.reason]
  else {
    const found = ownersOf(id), zones = declared[kind].get(id.replaceAll('_', ' ')) ?? declared[kind].get(id)
    if ([...zones ?? []].some(zone => zone !== rules.home) || [...found.owners].some(name => name !== rules.home)) [owner, via] = [rules.shared, found.owners.size ? found.via : 'declared in other zones']
    else if (found.owners.has(rules.home)) [owner, via] = [rules.home, found.via]
    else return {unplaced: true}
  }
  const form = rules.forms[owner].find(rule => (rule.prefix === undefined || rule.prefix === prefix) && (rule.needs === undefined || declared[kind].has(rule.needs + '_' + rest)))
  return form ? {id: form.to + rest, cls: form.class, via} : {unplaced: true}
}

const map = Object.fromEntries(KINDS.map(kind => [kind, {}]))
for (const kind of KINDS.filter(kind => kind !== 'targets')) for (const name of [...declared[kind].keys()].sort()) {
  // spaced names are sprite locals & procedures, whose ids the DSL spaces (engine/core/blocks.py declare & procedure)
  const spaced = name.includes(' '), id = name.replaceAll(' ', '_'), result = renameId(id, kind)
  if (!result) { count(kind, 'kept (no zone word)'); continue }
  if (result.unplaced) { unplaced.push(kind + ' ' + name); continue }
  const renamed = spaced ? result.id.replaceAll('_', ' ') : result.id
  map[kind][name] = renamed
  count(kind, result.cls)
  if (result.via.startsWith('decided')) placed.push(kind + ' ' + name + ' -> ' + renamed + ': ' + result.via.slice(9))
}
// a target is renamed by name, kept w/o the zone word or when listed, renamed to the shared word when another zone
// declares it & kept otherwise
const zoneTarget = new RegExp(rules.targets.zoneWord)
for (const name of [...declared.targets.keys()].sort()) {
  if (rules.targets.renamed[name]) { map.targets[name] = rules.targets.renamed[name]; count('targets', 'renamed by name'); continue }
  if (!zoneTarget.test(name)) { count('targets', 'kept (no zone word)'); continue }
  if (rules.targets.kept[name]) { count('targets', 'kept zone name (listed)'); placed.push('targets ' + name + ' kept: ' + rules.targets.kept[name]); continue }
  if ([...declared.targets.get(name)].some(zone => zone !== rules.home)) { map.targets[name] = name.replace(zoneTarget, rules.targets.sharedTo); count('targets', 'shared sprite'); continue }
  count('targets', 'kept zone name (one zone)')
}

// the map must be one to one & total: no two old names share a new one, no new name is an old name, and no new name
// carries a zone word; every name w/ a zone word is placed
const problems = [...unplaced.map(name => 'unplaced ' + name)], zoneWord = new RegExp(rules.zoneWord)
for (const kind of KINDS) {
  const seen = new Map()
  for (const [from, to] of Object.entries(map[kind])) {
    if (seen.has(to)) problems.push(kind + ' ' + from + ' & ' + seen.get(to) + ' both -> ' + to)
    seen.set(to, from)
    if (declared[kind].has(to)) problems.push(kind + ' ' + from + ' -> ' + to + ', an existing name')
    if (zoneWord.test(to)) problems.push(kind + ' ' + to + ' keeps a zone word')
  }
}
// the source ids (spaces as underscores) are one namespace for the source rewrite, so they must stay one to one too
const ids = new Map()
for (const kind of KINDS.filter(kind => kind !== 'targets')) for (const [from, to] of Object.entries(map[kind])) {
  const a = from.replaceAll(' ', '_'), b = to.replaceAll(' ', '_')
  if (ids.has(a) && ids.get(a) !== b) problems.push('id ' + a + ' -> ' + ids.get(a) + ' & ' + b)
  ids.set(a, b)
}
const inverse = new Map()
for (const [a, b] of ids) { if (inverse.has(b) && inverse.get(b) !== a) problems.push('ids ' + a + ' & ' + inverse.get(b) + ' both -> ' + b); inverse.set(b, a) }
if (problems.length) { console.error(problems.join('\n')); process.exit(1) }

writeFileSync(resolve(args.out), JSON.stringify(map, null, 1) + '\n')
console.log('wrote ' + args.out)
for (const kind of KINDS) console.log(kind + ': ' + declared[kind].size + ' declared, ' + Object.keys(map[kind]).length + ' renamed | ' + Object.entries(counts[kind] ?? {}).map(([cls, n]) => cls + ' ' + n).join(', '))
// the decisions grouped by reason, w/ the names each covers
const reasons = new Map()
for (const line of placed) { const [name, reason] = line.split(/: (.*)/s); reasons.set(reason, [...reasons.get(reason) ?? [], name]) }
console.log('decided (' + placed.length + ' names):')
for (const [reason, names] of reasons) console.log('  ' + reason + ' (' + names.length + '): ' + names.join('; '))
