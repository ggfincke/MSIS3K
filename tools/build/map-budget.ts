// tools/build/map-budget.ts
// check every loaded map and its clone creators before reducing counts to public acts

import {isDeepStrictEqual} from 'node:util'
import campaign from '../../engine/maps.json' with {type: 'json'}
import {PROFILES} from '../core/engine.mjs'
import {BUILD_LIMITS} from '../core/limits.mjs'

type Json = Record<string, any>
type Zone = {id: string, source?: string, prefix?: string}
type Part = {zone: Zone, mapIds: number[], presentation: Json, objects: Json}
type Archive = {zones?: Zone[], zoneId: string, acts: number[], profile: string, standalone?: boolean}
type Counts = Record<string, number> & {total: number}
const SK_ZONES = campaign.zones.filter(zone => zone.issuer >= 6)
const SK_MAPS = SK_ZONES.flatMap(zone => zone.maps.map(map => zone.id + '/' + map.act))
const PROTOTYPE_MAPS = [...SK_MAPS.slice(0, 4), 'sky-sanctuary/2']

// minimal_hud.Overlay uses three ring digits, three clock digits and four score pairs.
// stage.py adds 6 + 5 + 6 result slots, two lives digits and one clone per live option or code position.
function presentationPools(profile: string, standalone: boolean) {
  const view = Object.values(PROFILES as Record<string, Json>).find(view => view.name === profile)
  if (!view) throw Error('Unknown clone profile ' + profile)
  const options = 9 + Number(view.interpolated) + Number(view.gamepad)
  const pools = {hud: 10, results: 17, lives: 2, options, code: standalone ? 0 : 8}
  return {...pools, total: Object.values(pools).reduce((sum, n) => sum + n, 0)}
}

function selectedMaps(zone: Zone, acts: number[]) {
  const source = campaign.zones.find(entry => entry.id === (zone.source ?? zone.id))
  const maps = source?.maps.filter(map => acts.includes(map.shown))
  if (!source || !maps?.length) throw Error('No maps for ' + zone.id + ' acts ' + acts.join(','))
  if (zone.source) {
    const copy = Number(zone.id.slice(zone.source.length + 1))
    if (!Number.isSafeInteger(copy) || copy < 2 || zone.id !== zone.source + '-' + copy || zone.prefix !== source.prefix + copy)
      throw Error('Invalid clone namespace ' + zone.id)
  }
  // reserve all four stamped birds wherever the held maps enable super tails
  const birds = source.issuer >= 6 && maps.some(map => map.modes.includes(2)) ? 4 : 0
  return {maps, birds, prefix: zone.prefix ?? source.prefix, sk: source.issuer >= 6}
}

function checkPart(part: Part, selected: ReturnType<typeof selectedMaps>, pools: Counts) {
  const {zone, mapIds, presentation, objects} = part
  if (!isDeepStrictEqual(selected.maps.map(map => map.act), mapIds)) throw Error(zone.id + ' composition holds different maps')
  const expected = {...Object.fromEntries(mapIds.map(act => ['act' + act, pools])), peak: pools.total}
  if (!isDeepStrictEqual(presentation.cloneBudget, expected))
    throw Error(zone.id + ' expected clone pools on every map: ' + JSON.stringify(pools))
  if (selected.sk) {
    const accounting = objects?.metadata?.placementAccounting
    if (accounting?.birdSlots !== selected.birds ||
        !isDeepStrictEqual(Object.keys(accounting.maps ?? {}).sort(), mapIds.map(act => 'act' + act).sort()))
      throw Error(zone.id + ' object maps or bird slots disagree with the held routes')
  }
}

// an awaited clear separates zones. reserve one previous population on reload, including stamped birds.
// other effects stamp too. the selector can briefly own both overlays during renewal.
function budgetFor(zones: Zone[], acts: number[], pools: Counts, combined: boolean, simulations: number) {
  if (!acts.length || new Set(acts).size !== acts.length || !zones.length) throw Error('Invalid clone budget coverage')
  const selector = combined ? 2 : 0
  const maps: Record<string, Record<string, Counts>> = {}
  const totals: Record<string, {total: number}> = {}
  for (const zone of zones) {
    if (Object.hasOwn(maps, zone.id)) throw Error('Duplicate held zone ' + zone.id)
    const selected = selectedMaps(zone, acts)
    const transition = pools.total + selected.birds
    maps[zone.id] = {}
    for (const {act, shown, modes} of selected.maps) {
      const birds = modes.includes(2) ? selected.birds : 0
      const total = pools.total + birds + transition + selector + simulations
      if (!Number.isSafeInteger(total) || total > BUILD_LIMITS.clones)
        throw Error(zone.id + ' map ' + act + ' exceeds the native clone limit')
      maps[zone.id]['act' + act] = {...pools, birds, effects: 0, transition, selector, simulations, total}
      const key = 'act' + shown
      totals[key] = {total: Math.max(totals[key]?.total ?? 0, total)}
    }
  }
  if (acts.some(act => !totals['act' + act])) throw Error('Missing public act clone budget')
  return {...totals, maps, peak: Math.max(...Object.values(totals).map(row => row.total))}
}

export function mapBudget(parts: Part[], acts: number[], combined: boolean, profile: string, standalone = false) {
  const pools = presentationPools(profile, standalone)
  for (const part of parts) checkPart(part, selectedMaps(part.zone, acts), pools)
  return budgetFor(parts.map(part => part.zone), acts, pools, combined, combined && profile === 'scratch' ? 1 : 0)
}

const OWNERS = new Map([
  ['SA3 HUD Digits', 'hud'], ['S3K Lives', 'lives'], ['S3K Options', 'options'], ['S3K Code', 'code'],
  ['S3K Zone Select', 'selector'], ['Campaign Simulation', 'simulations'],
])

type Local = [name: string, id: string]
type DeclKind = 'scalar' | 'list' | 'broadcast'
type Decl = {target: Json, rawId: string, id: string, kind: DeclKind, name: string, value: unknown}
type RefInfo = {normId: string, name: unknown, kind: DeclKind}
type TargetBindings = {
  byId: Map<string, Decl>,
  collided: Set<string>,
  reconciledTo: Map<string, Decl>,
  danglingStageMatches: Map<string, Set<Decl>>,
}
type VmBindings = {stage: Json, targets: Map<Json, TargetBindings>}

const UNSAFE_ID_CHARS = /[<>&'"]/g
const UNSAFE_ID_MAP: Record<string, string> = {'<': 'lt', '>': 'gt', '&': 'amp', "'": 'apos', '"': 'quot'}

// mirrors scratch-vm StringUtil.replaceUnsafeChars used on variable, list & broadcast ids at sb3 import
export function normalizeId(raw: unknown): string {
  return String(raw).replace(UNSAFE_ID_CHARS, ch => UNSAFE_ID_MAP[ch])
}

function unusedName(name: string, existing: Set<string>): string {
  if (!existing.has(name)) return name
  const base = name.replace(/\d+$/, '')
  let suffix = 2
  while (existing.has(base + suffix)) suffix++
  return base + suffix
}

function lookupByNameAndType(map: Map<string, Decl>, name: unknown, kind: DeclKind): Decl | undefined {
  if (typeof name !== 'string') return undefined
  for (const decl of map.values()) {
    if (decl.name === name && decl.kind === kind) return decl
  }
  return undefined
}

// collect all variable, list and broadcast refs that sb3.deserializeBlocks + getAllVariableAndListReferences see
function collectTargetRefs(target: Json): RefInfo[] {
  const blocks = target.blocks ?? {}
  const stripped = new Set<string>()
  for (const block of Object.values<Json>(blocks)) {
    if (!block || Array.isArray(block) || block.opcode !== 'procedures_prototype') continue
    for (const slot of Object.values<Json>(block.inputs ?? {})) {
      if (!Array.isArray(slot)) continue
      if (typeof slot[1] === 'string') stripped.add(slot[1])
      if (slot[0] !== 1 && slot[0] !== 2 && typeof slot[2] === 'string') stripped.add(slot[2])
    }
  }
  const refs: RefInfo[] = []
  const pushPrimitive = (prim: unknown) => {
    if (!Array.isArray(prim)) return
    const kind: DeclKind | null = prim[0] === 12 ? 'scalar' : prim[0] === 13 ? 'list' : prim[0] === 11 ? 'broadcast' : null
    if (kind) refs.push({normId: normalizeId(prim.length > 2 ? prim[2] : undefined), name: prim[1], kind})
  }
  for (const [blockId, block] of Object.entries<Json>(blocks)) {
    if (stripped.has(blockId)) continue
    if (Array.isArray(block)) {
      pushPrimitive(block)
      continue
    }
    if (!block || typeof block !== 'object') continue
    const fields = block.fields ?? {}
    if (Object.hasOwn(fields, 'VARIABLE') && Array.isArray(fields.VARIABLE)) {
      const f = fields.VARIABLE
      refs.push({normId: normalizeId(f.length > 1 ? f[1] : undefined), name: f[0], kind: 'scalar'})
    } else if (Object.hasOwn(fields, 'LIST') && Array.isArray(fields.LIST)) {
      const f = fields.LIST
      refs.push({normId: normalizeId(f.length > 1 ? f[1] : undefined), name: f[0], kind: 'list'})
    } else if (Object.hasOwn(fields, 'BROADCAST_OPTION') && Array.isArray(fields.BROADCAST_OPTION)) {
      const f = fields.BROADCAST_OPTION
      refs.push({normId: normalizeId(f.length > 1 ? f[1] : undefined), name: f[0], kind: 'broadcast'})
    }
    if (block.opcode === 'procedures_prototype') continue
    for (const slot of Object.values<Json>(block.inputs ?? {})) {
      if (!Array.isArray(slot)) continue
      pushPrimitive(slot[1])
      if (slot[0] !== 1 && slot[0] !== 2 && slot.length > 2) pushPrimitive(slot[2])
    }
  }
  return refs
}

// simulate sb3.replaceUnsafeCharsInVariableIds and Target.reconcileVariableReferences across all targets
function buildVmBindings(project: Json): VmBindings {
  const stage = project.targets.find((target: Json) => target.isStage)
  const targets = new Map<Json, TargetBindings>()
  for (const target of project.targets) {
    const rawObj: Record<string, Decl> = Object.create(null)
    const counts = new Map<string, number>()
    const addRaw = (rawId: string, kind: DeclKind, name: string, value: unknown) => {
      const norm = normalizeId(rawId)
      counts.set(norm, (counts.get(norm) ?? 0) + 1)
      rawObj[rawId] = {target, rawId, id: rawId, kind, name, value}
    }
    for (const [id, entry] of Object.entries<Json>(target.variables ?? {}))
      addRaw(id, 'scalar', entry?.[0], entry?.[1])
    for (const [id, entry] of Object.entries<Json>(target.lists ?? {}))
      addRaw(id, 'list', entry?.[0], entry?.[1])
    for (const [id, name] of Object.entries<Json>(target.broadcasts ?? {}))
      addRaw(id, 'broadcast', name as unknown as string, name)
    for (const id of Object.keys(rawObj)) {
      const next = normalizeId(id)
      if (next === id) continue
      rawObj[id].id = next
      rawObj[next] = rawObj[id]
      delete rawObj[id]
    }
    const collided = new Set<string>()
    for (const [norm, count] of counts) if (count > 1) collided.add(norm)
    targets.set(target, {
      byId: new Map(Object.entries(rawObj)), collided, reconciledTo: new Map(), danglingStageMatches: new Map(),
    })
  }
  if (!stage) return {stage, targets}
  const stageInitial = targets.get(stage)!.byId
  const stageLive = new Map(stageInitial)
  const namesByKind = (kind: DeclKind) => {
    const names = new Set<string>()
    for (const info of targets.values()) {
      for (const decl of info.byId.values()) if (decl.kind === kind) names.add(decl.name)
    }
    for (const decl of stageLive.values()) if (decl.kind === kind) names.add(decl.name)
    return names
  }
  for (const target of project.targets) {
    const info = targets.get(target)!
    const grouped = new Map<string, RefInfo[]>()
    for (const ref of collectTargetRefs(target)) {
      const list = grouped.get(ref.normId) ?? []
      list.push(ref)
      grouped.set(ref.normId, list)
    }
    const created = new Map<string, Decl>()
    const cachedNames = new Map<DeclKind, Set<string>>()
    for (const [varId, list] of grouped) {
      if (!info.byId.has(varId) && !stageInitial.has(varId)) {
        const matches = new Set<Decl>()
        for (const ref of list) {
          const match = lookupByNameAndType(stageInitial, ref.name, ref.kind)
          if (match) matches.add(match)
        }
        if (matches.size) info.danglingStageMatches.set(varId, matches)
      }
      if (info.byId.has(varId) || stageLive.has(varId)) continue
      const first = list[0]
      const existing = lookupByNameAndType(stageLive, first.name, first.kind)
      if (existing) {
        info.reconciledTo.set(varId, existing)
        continue
      }
      const key = first.kind + '\0' + String(first.name)
      const earlier = created.get(key)
      if (earlier) {
        info.reconciledTo.set(varId, earlier)
        continue
      }
      const pool = cachedNames.get(first.kind) ?? namesByKind(first.kind)
      cachedNames.set(first.kind, pool)
      const freshName = unusedName(String(first.name), pool)
      pool.add(freshName)
      const createdDecl: Decl = {
        target: stage, rawId: varId, id: varId, kind: first.kind, name: freshName,
        value: first.kind === 'list' ? [] : first.kind === 'broadcast' ? freshName : 0,
      }
      stageLive.set(varId, createdDecl)
      created.set(key, createdDecl)
    }
  }
  return {stage, targets}
}

// resolve all declarations a write block can hit under scratch-vm normalization, reconciliation & fallback
function resolveWriteTargets(bindings: VmBindings, target: Json, block: Json, field: string): Decl[] {
  const info = bindings.targets.get(target)!
  const stageInfo = bindings.targets.get(bindings.stage)
  const kind: DeclKind = field === 'VARIABLE' ? 'scalar' : 'list'
  const rawField = block.fields?.[field]
  const label = Array.isArray(rawField) ? rawField[0] : undefined
  const hasKey = Array.isArray(rawField) && rawField.length > 1
  const rawKey = hasKey ? rawField[1] : undefined
  // blocks.js prioritizes VARIABLE over LIST when collecting refs, so an extra VARIABLE skips LIST reconciliation
  const masked = field === 'LIST' && Object.hasOwn(block.fields ?? {}, 'VARIABLE') && Array.isArray(block.fields.VARIABLE)
  const key = masked ? String(rawKey) : normalizeId(rawKey)
  const found = new Set<Decl>()
  const direct = info.byId.get(key) ?? stageInfo?.byId.get(key)
  if (direct) {
    found.add(direct)
  } else {
    if (!masked) {
      const reconciled = info.reconciledTo.get(key)
      if (reconciled) found.add(reconciled)
      for (const match of info.danglingStageMatches.get(key) ?? []) found.add(match)
    }
    const byName = lookupByNameAndType(info.byId, label, kind) ??
      (stageInfo ? lookupByNameAndType(stageInfo.byId, label, kind) : undefined)
    if (byName) found.add(byName)
  }
  return [...found]
}

function sameLocalRef(field: unknown, local: Local) {
  return Array.isArray(field) && field.length === 2 && field[0] === local[0] &&
    typeof field[1] === 'string' && normalizeId(field[1]) === local[1]
}

function sameLocalPrim(prim: unknown, local: Local) {
  return Array.isArray(prim) && prim.length === 3 && prim[0] === 12 && sameLocalRef(prim.slice(1), local)
}

function zeroLocal(target: Json, name: string, bindings?: VmBindings): Local {
  const info = bindings?.targets.get(target)
  if (info) {
    const matches = [...info.byId.values()].filter(decl => decl.kind === 'scalar' && decl.name === name)
    if (matches.length !== 1 || info.collided.has(matches[0].id) ||
        !isDeepStrictEqual(target.variables?.[matches[0].rawId], [name, 0]))
      throw Error('Invalid clone storage ' + name + ' on ' + target.name)
    return [name, matches[0].id]
  }
  const matches = Object.entries<Json>(target.variables).filter(([, variable]) => variable[0] === name)
  if (matches.length !== 1 || !isDeepStrictEqual(matches[0][1], [name, 0]) ||
      Object.hasOwn(target.lists ?? {}, matches[0][0]) || Object.hasOwn(target.broadcasts ?? {}, matches[0][0]))
    throw Error('Invalid clone storage ' + name + ' on ' + target.name)
  return [name, normalizeId(matches[0][0])]
}

function ownerGuard(blocks: Json, parent: Json, owner: Local, zone: number, restoring: boolean) {
  const guard = blocks[parent.next]
  const condition = blocks[guard?.inputs?.CONDITION?.[1]]
  const equals = restoring ? condition?.opcode === 'operator_not' && blocks[condition.inputs?.OPERAND?.[1]] : condition
  const first = blocks[guard?.inputs?.SUBSTACK?.[1]]
  if (guard?.opcode !== 'control_if' || blocks[guard.parent] !== parent || blocks[first?.parent] !== guard ||
      blocks[condition?.parent] !== guard || (restoring && (guard.next || blocks[equals?.parent] !== condition)) ||
      equals?.opcode !== 'operator_equals' ||
      !sameLocalPrim(equals.inputs?.OPERAND1?.[1], owner) ||
      !isDeepStrictEqual(equals.inputs?.OPERAND2, [1, [10, zone]]))
    throw Error('Invalid clone storage guard for zone ' + zone)
  return {guard, first}
}

function localCopy(block: Json, from: Local, to: Local) {
  return block?.opcode === 'data_setvariableto' && sameLocalRef(block.fields?.VARIABLE, to) &&
    Array.isArray(block.inputs?.VALUE) && block.inputs.VALUE[0] === 3 &&
    sameLocalPrim(block.inputs.VALUE[1], from) && isDeepStrictEqual(block.inputs.VALUE[2], [10, '0'])
}

// multi_zone.owner_swaps copies the three code locals in declaration order before changing owner.
// place and chip can change during rendering. only their saved copies are private to the swap.
function codeMarkerSwaps(target: Json, prefixes: string[], marker: Local, bindings: VmBindings) {
  const blocks = target.blocks, all = Object.values<Json>(blocks)
  const swaps: Json[] = []
  const locals = [marker, zeroLocal(target, 's3k code place', bindings), zeroLocal(target, 's3k code chip', bindings)]
  const owner = zeroLocal(target, 's3k_code:s3k_zone_owner', bindings)
  const save = 'save previous zone locals'
  const definitions = all.filter(block => block.topLevel && block.opcode === 'procedures_definition' &&
    blocks[block.inputs?.custom_block?.[1]]?.mutation?.proccode === save)
  const prototype = blocks[definitions[0]?.inputs?.custom_block?.[1]]
  const calls = new Set(all.filter(block => block.opcode === 'procedures_call' && block.mutation?.proccode === save))
  if (marker[0] !== 's3k code clone' || definitions.length !== 1 || definitions[0].parent != null ||
      prototype?.opcode !== 'procedures_prototype' || blocks[prototype.parent] !== definitions[0] ||
      String(prototype.mutation.warp) !== 'true')
    throw Error('Invalid code clone save procedure')
  let previous = definitions[0]
  for (const [index, prefix] of prefixes.entries()) {
    const {guard, first} = ownerGuard(blocks, previous, owner, index + 1, false)
    const hats = all.filter(block => block.topLevel && block.opcode === 'event_whenbroadcastreceived' &&
      block.fields?.BROADCAST_OPTION?.[0] === prefix + 'game_init')
    if (hats.length !== 1 || hats[0].parent != null) throw Error('Invalid code clone receiver for ' + prefix)
    const {first: call} = ownerGuard(blocks, hats[0], owner, index + 1, true)
    if (!calls.delete(call)) throw Error('Invalid code clone save call for ' + prefix)
    let outgoing = guard, incoming = call
    for (const local of locals) {
      const keep = zeroLocal(target, prefix + 'keep:' + local[0].replaceAll(' ', '_'), bindings)
      const store = outgoing === guard ? first : blocks[outgoing.next]
      const restore = blocks[incoming.next]
      if (blocks[store?.parent] !== outgoing || blocks[restore?.parent] !== incoming ||
          !localCopy(store, local, keep) || !localCopy(restore, keep, local))
        throw Error('Invalid code clone swap for ' + prefix + local[0])
      swaps.push(store)
      if (local === marker) swaps.push(restore)
      outgoing = store
      incoming = restore
    }
    const assign = blocks[incoming.next]
    if (outgoing.next) throw Error('Unexpected code clone save tail for ' + prefix)
    if (assign?.opcode !== 'data_setvariableto' || blocks[assign.parent] !== incoming ||
        assign.next || !sameLocalRef(assign.fields?.VARIABLE, owner) ||
        !isDeepStrictEqual(assign.inputs?.VALUE, [1, [10, index + 1]]))
      throw Error('Invalid code clone owner assignment for ' + prefix)
    swaps.push(assign)
    previous = guard
  }
  if (previous.next || calls.size) throw Error('Unexpected code clone save branch or caller')
  return swaps
}

const WRITE_FIELDS = new Map([
  ['data_setvariableto', 'VARIABLE'], ['data_changevariableby', 'VARIABLE'], ['control_for_each', 'VARIABLE'],
  ['data_addtolist', 'LIST'], ['data_deleteoflist', 'LIST'], ['data_deletealloflist', 'LIST'],
  ['data_insertatlist', 'LIST'], ['data_replaceitemoflist', 'LIST'],
])

function checkLocalWrites(bindings: VmBindings, target: Json, writes: Set<Json>, label: string) {
  const info = bindings.targets.get(target)!
  const stageInfo = bindings.targets.get(bindings.stage)
  const owned = new Set<Decl>()
  for (const block of writes) {
    const field = WRITE_FIELDS.get(block.opcode)!
    const [, rawId] = block.fields[field]
    const normId = normalizeId(rawId)
    const decl = info.byId.get(normId) ?? stageInfo?.byId.get(normId)
    if (decl) owned.add(decl)
  }
  for (const block of Object.values<Json>(target.blocks ?? {})) {
    if (!block || Array.isArray(block)) continue
    const field = WRITE_FIELDS.get(block.opcode)
    if (!field || writes.has(block)) continue
    if (resolveWriteTargets(bindings, target, block, field).some(decl => owned.has(decl)))
      throw Error('Unexpected ' + label + ' write on ' + target.name)
  }
}

// only the clone-start warp may set a fresh marker. combined code glyphs also swap zone-local copies.
function cloneMarker(target: Json, start: Json, prefixes: string[], bindings: VmBindings): Local {
  const blocks = target.blocks
  const call = blocks[start.next]
  const code = call?.mutation?.proccode
  const definitions = Object.values<Json>(blocks).filter(block => block.topLevel && block.opcode === 'procedures_definition' &&
    blocks[block.inputs?.custom_block?.[1]]?.mutation?.proccode === code)
  const definition = definitions[0]
  const prototype = blocks[definition?.inputs?.custom_block?.[1]]
  const set = blocks[definition?.next]
  const [name, id] = set?.fields?.VARIABLE ?? []
  const marker = typeof name === 'string' && typeof id === 'string' ? zeroLocal(target, name, bindings) : null
  if (call?.opcode !== 'procedures_call' || !code || call.next || definitions.length !== 1 ||
      String(prototype?.mutation?.warp) !== 'true' || set?.opcode !== 'data_setvariableto' ||
      !marker || normalizeId(id) !== marker[1] || !isDeepStrictEqual(set.inputs?.VALUE, [1, [10, 1]]))
    throw Error('Missing local clone marker initialization on ' + target.name)
  const swaps = target.name === 'S3K Code' && prefixes.length ? codeMarkerSwaps(target, prefixes, marker, bindings) : []
  checkLocalWrites(bindings, target, new Set<Json>([set, ...swaps]), 'clone marker')
  for (const block of Object.values<Json>(blocks)) {
    if (block !== call && block.opcode === 'procedures_call' && block.mutation?.proccode === code)
      throw Error('Unexpected clone marker caller on ' + target.name)
  }
  return marker
}

function checkCloneGuards(target: Json, start: Json, guards: Set<Json>, prefixes: string[], bindings: VmBindings) {
  const marker = cloneMarker(target, start, prefixes, bindings)
  const blocks = target.blocks
  for (const guard of guards) {
    const condition = blocks[guard.inputs?.CONDITION?.[1]]
    // the turbowarp selector has a separate clear hat and renews only on the unmarked template
    const equals = guard.opcode === 'control_if'
      ? condition?.opcode === 'operator_not' && blocks[condition.inputs?.OPERAND?.[1]]
      : condition
    if (equals?.opcode !== 'operator_equals' || !sameLocalPrim(equals.inputs?.OPERAND1?.[1], marker) ||
        !isDeepStrictEqual(equals.inputs?.OPERAND2, [1, [10, 1]]))
      throw Error('Invalid clone reset condition on ' + target.name)
  }
}

// follow the compiled stack back to its event. only the code glyphs use a loop, with a literal bound.
// a reset deletes the old clones in its first branch and spawns replacements in the other.
function cloneSite(target: Json, id: string, compact: boolean) {
  const blocks = target.blocks
  const owner = [...OWNERS.keys()].find(name => target.name === name || target.name.endsWith(' ' + name))
  let pool = owner && OWNERS.get(owner)
  const menu = blocks[blocks[id].inputs?.CLONE_OPTION?.[1]]
  if (!pool || target.isStage || menu?.opcode !== 'control_create_clone_of_menu' || menu.fields?.CLONE_OPTION?.[0] !== '_myself_')
    throw Error('Unexpected clone creator on ' + target.name)
  if (pool === 'hud') {
    const field = blocks[blocks[id].parent]?.fields?.VARIABLE?.[0]
    if (field === 'hud digit result place') pool = 'results'
    else if (field !== 'hud digit slot') throw Error('Unknown digit clone assignment on ' + target.name)
  }
  const seen = new Set<string>()
  let repeat = 0, guard: Json | undefined
  while (!blocks[id].topLevel) {
    const parent = blocks[blocks[id].parent]
    if (!parent || seen.has(id)) throw Error('Broken clone stack on ' + target.name)
    seen.add(id)
    if (parent.next !== id) {
      const first = parent.inputs?.SUBSTACK?.[1]
      if (parent.opcode === 'control_repeat' && first === id && pool === 'code' && !repeat && !guard) {
        const literal = parent.inputs.TIMES?.[1]
        if (!Array.isArray(literal) || ![4, 5, 6, 7, 8, 10].includes(literal[0]) || String(literal[1]) !== '8')
          throw Error('Expected an eight-position code clone loop')
        repeat = 8
      } else if (!compact && !guard && pool === 'selector' && parent.opcode === 'control_if' && first === id) {
        guard = parent
      } else if (!guard && (compact || pool !== 'selector') && parent.opcode === 'control_if_else' &&
                 parent.inputs.SUBSTACK2?.[1] === id && blocks[first]?.opcode === 'control_delete_this_clone') {
        guard = parent
      } else throw Error('Unexpected clone control flow on ' + target.name)
    }
    id = blocks[id].parent
  }
  if ((pool === 'code') !== Boolean(repeat)) throw Error('Expected a repeat only for code glyphs')
  return {root: blocks[id], pool, guard, count: repeat || 1}
}

// engine/world/terrain.py wraps each sprite script in a warp procedure. several keyed hats can
// call one shared definition. the compact simulation instead spawns directly from its green flag.
function cloneEvents(target: Json, root: Json) {
  const blocks = target.blocks
  if (root.opcode === 'event_whenflagclicked' && target.name === 'Campaign Simulation') return ['flag']
  const prototype = blocks[root.inputs?.custom_block?.[1]]
  const code = prototype?.mutation?.proccode
  if (root.opcode !== 'procedures_definition' || !code || String(prototype.mutation.warp) !== 'true')
    throw Error('Expected a warp clone initializer on ' + target.name)
  const events: string[] = []
  for (const id in blocks) {
    const call = blocks[id]
    if (call.opcode !== 'procedures_call' || call.mutation?.proccode !== code) continue
    const hat = blocks[call.parent]
    if (!hat?.topLevel || hat.next !== id || !['event_whenflagclicked', 'event_whenbroadcastreceived'].includes(hat.opcode))
      throw Error('Unexpected caller of ' + code + ' on ' + target.name)
    events.push(hat.opcode === 'event_whenflagclicked' ? 'flag' : 'broadcast:' + hat.fields.BROADCAST_OPTION[0])
  }
  if (!events.length) throw Error('Unused clone initializer on ' + target.name)
  return events
}

// each merged sprite has its own clear receiver. the simulation is the only persistent clone.
function clearsClones(blocks: Json, hat: Json) {
  if (hat.opcode !== 'event_whenbroadcastreceived' || hat.fields.BROADCAST_OPTION[0] !== 's3k_zone_clear') return false
  const stop = blocks[hat.next], hide = blocks[stop?.next]
  return stop?.opcode === 'control_stop' && hide?.opcode === 'looks_hide' &&
    blocks[hide.next]?.opcode === 'control_delete_this_clone'
}

// count every creator, including disconnected or unexpected sites that a known-target lookup would skip
function archivePopulations(project: Json, bindings: VmBindings, combined: boolean, compact: boolean, prefixes: string[]) {
  const actual = new Map<string, number>()
  for (const target of project.targets) {
    const callers = new Map<Json, string[]>()
    const guards = new Set<Json>()
    const starts: Json[] = []
    let creates = 0, clears = 0
    for (const id in target.blocks) {
      const block = target.blocks[id]
      if (block.topLevel && block.opcode === 'control_start_as_clone') starts.push(block)
      if (block.topLevel && clearsClones(target.blocks, block)) clears++
      if (block.opcode !== 'control_create_clone_of') continue
      const {root, pool, guard, count} = cloneSite(target, id, compact)
      if (guard) guards.add(guard)
      const events = callers.get(root) ?? cloneEvents(target, root)
      callers.set(root, events)
      for (const event of events) {
        if (!!guard !== (event !== 'flag')) throw Error('Unexpected clone guard on ' + target.name)
        const key = event + '/' + pool
        actual.set(key, (actual.get(key) ?? 0) + count)
      }
      creates++
    }
    if (starts.length !== Number(creates > 0)) throw Error('Unexpected clone hats on ' + target.name)
    if (creates && target.name !== 'Campaign Simulation') checkCloneGuards(target, starts[0], guards, prefixes, bindings)
    const ownCleanup = compact && ['Campaign Simulation', 'S3K Zone Select'].includes(target.name)
    if (combined && creates && clears !== (ownCleanup ? 0 : 1))
      throw Error('Missing or duplicate clone cleanup on ' + target.name)
  }
  return actual
}

const BIRD_FIELDS = ['bird_x', 'bird_y', 'bird_vx', 'bird_vy', 'bird_target', 'bird_delay']

// compact lists start empty on the stage or simulation and receive their slots from optical records
function checkBirdSlots(project: Json, bindings: VmBindings, slots: number, paged = false) {
  const owners = project.targets.filter((target: Json) => target.isStage || (paged && target.name === 'Campaign Simulation'))
  const sim = owners.find((target: Json) => !target.isStage)
  const simInfo = sim ? bindings.targets.get(sim) : undefined
  const lists: {decl: Decl, info: TargetBindings}[] = owners.flatMap((target: Json) => {
    const info = bindings.targets.get(target)!
    return [...info.byId.values()].filter(decl => decl.kind === 'list').map(decl => ({decl, info}))
  })
  for (const field of BIRD_FIELDS) {
    const matches = lists.filter(({decl}) => decl.name === field)
    const found = matches[0]
    const items = found?.decl.value
    const shadowed = Boolean(found && paged && found.decl.target.isStage && simInfo?.byId.has(found.decl.id))
    if (matches.length !== Number(slots > 0) ||
        (slots && (found.info.collided.has(found.decl.id) || shadowed ||
          !Array.isArray(items) || items.length !== (paged ? 0 : slots))))
      throw Error('Invalid bird list declaration for ' + field)
  }
}

// turbowarp keeps one keyed receiver per zone. compact &k merges the identical reset scripts.
export function checkArchiveClones(project: Json, {zones, zoneId, acts, profile, standalone = false}: Archive) {
  const pools = presentationPools(profile, standalone)
  const compact = !!zones && profile === 'scratch'
  const expected = new Map<string, number>()
  const selected = (zones ?? [{id: zoneId}]).map(zone => selectedMaps(zone, acts))
  const prefixes = !zones || compact ? [] : selected.map(zone => zone.prefix + ':')
  const bindings = buildVmBindings(project)
  const actual = archivePopulations(project, bindings, !!zones, compact, prefixes)
  checkBirdSlots(project, bindings, Math.max(...selected.map(zone => zone.birds)), compact)
  for (const prefix of prefixes.length ? prefixes : ['']) {
    for (const [pool, count] of Object.entries(pools)) {
      if (pool === 'total' || !count) continue
      const message = pool === 'options' ? 'game_init' : 'presentation_init'
      expected.set('broadcast:' + prefix + message + '/' + pool, count)
    }
  }
  if (zones) {
    expected.set('flag/selector', 1)
    expected.set('broadcast:s3k_zone_clear/selector', 1)
  }
  if (compact) expected.set('flag/simulations', 1)
  for (const key of new Set([...expected.keys(), ...actual.keys()])) {
    if (actual.get(key) !== expected.get(key))
      throw Error(key + ' expected ' + (expected.get(key) ?? 0) + ' archive clones, found ' + (actual.get(key) ?? 0))
  }
}

// derive the entire pointer from route metadata and the archive profile, never from its reported pools
export function certifiedClones(pointer: Json, zoneId: string, project: Json, standalone = false) {
  const {clones, acts, zones, profile} = pointer
  if (zones?.some((zone: Zone) => zone.source !== undefined || zone.prefix !== undefined))
    throw Error('Cannot certify synthetic clone namespaces')
  const expected = budgetFor(zones ?? [{id: zoneId}], acts, presentationPools(profile, standalone),
    !!zones, zones && profile === 'scratch' ? 1 : 0)
  if (!isDeepStrictEqual(expected, clones)) throw Error('Map clone budgets disagree with the required populations')
  checkArchiveClones(project, {zones, zoneId, acts, profile, standalone})
  return {...Object.fromEntries(acts.map((act: number) => ['act' + act, clones['act' + act].total])), peak: clones.peak}
}

// scratch_edition/sk/program.py emits flat zone/map keys before the compact simulation is injected.
export function checkCompactPools(reported: Json, prototype = false) {
  const keys = prototype ? PROTOTYPE_MAPS : SK_MAPS
  const pools = presentationPools('scratch', false)
  if (!isDeepStrictEqual(reported, Object.fromEntries(keys.map(key => [key, pools]))))
    throw Error('Incorrect compact &K presentation pools')
}

const PACK_ALPHABET = " !#$%&'()*+,-./0123456789:;<=>?@[]^_`abcdefghijklmnopqrstuvwxyz{|}~"
const DIRECTORY_LISTS = [
  'pack field streams', 'pack field offsets', 'pack lows', 'pack widths', 'pack scales',
  'pack text flags', 'pack counts', 'pack strings', 'pack field names',
]
type Column = (number | string)[]

// scratch_edition/stored.py encodes each slice independently. a new row resets the delta base.
export function appendColumn(row: string, values: Column) {
  let position = 0, previous = 0
  // stored._table_pages caps a single slice at 16,384 items and a complete list at 200,000
  const limit = Math.min(values.length + 16_384, 200_000)
  function digit() {
    const value = PACK_ALPHABET.indexOf(row[position++])
    if (value < 0) throw Error('Invalid optical table digit')
    return value
  }
  while (position < row.length) {
    if (values.length >= limit) throw Error('Oversized optical table slice')
    const symbol = digit()
    if (symbol < 45) previous += symbol - 22
    else if (symbol < 61) previous += (symbol - 45) * 67 + digit() - 535
    else if (symbol < 63) previous += (symbol - 61) * 4489 + digit() * 67 + digit() - 4488
    else if (symbol < 65) {
      const count = digit() + 1
      if (values.length + count > limit) throw Error('Oversized optical table run')
      for (let i = 0; i < count; i++) {
        previous += symbol - 63
        values.push(previous)
      }
      continue
    } else {
      const length = digit() + Number(symbol === 65)
      const text = row.slice(position, position + length)
      if (text.length !== length) throw Error('Truncated optical table literal')
      position += length
      if (symbol === 66) {
        values.push(text)
        continue
      }
      previous = Number(text)
    }
    values.push(previous)
  }
}

// scratch ignores branch-prefixed inputs and treats these input names specially during execution.
const RESERVED_ARGUMENT_IDS = new Set(['custom_block', 'BROADCAST_INPUT', 'mutation', '__proto__'])
const STAGE_SCALARS = new Set(['mode', 'packed byte start', 'packed byte count', 's3k_zone_index', 's3k_act'])
const COMMAND_LISTS = ['sk_cmd_ops', 'sk_cmd_operands']
const PROTECTED_LOADER_LISTS = new Set([
  'sk_decoded_rows', 'sk_pack_alpha', 'sk_field_buf', 'sk_cmd_program', ...COMMAND_LISTS,
])

type NodeOwner = {parent: string | null, slot: string | null}

function validArgumentId(id: string) {
  return Boolean(id) && !id.startsWith('SUBSTACK') && !RESERVED_ARGUMENT_IDS.has(id)
}

function claimNode(owned: Map<string, NodeOwner>, id: string, parent: string | null, slot: string | null, label: string) {
  const existing = owned.get(id)
  if (existing) {
    if (existing.parent === parent && existing.slot === slot) return
    throw Error('Duplicate optical owner in ' + label)
  }
  owned.set(id, {parent, slot})
}

// scratch binds a call's input ids to the prototype's argument names, then looks up reporters by name.
function opticalProcedures(blocks: Json, owned: Map<string, NodeOwner>) {
  const definitions = new Map<string, [string, Json][]>()
  const prototypes = new Map<string, [string, Json][]>()
  const verified = new Map<string, {defId: string, definition: Json, ids: string[], names: string[]}>()
  for (const [id, block] of Object.entries<Json>(blocks)) {
    if (!block || Array.isArray(block)) continue
    if (block.opcode === 'procedures_prototype') {
      const name = block.mutation?.proccode
      const matches = prototypes.get(name) ?? []
      matches.push([id, block])
      prototypes.set(name, matches)
    }
    if (block.opcode !== 'procedures_definition') continue
    const name = blocks[block.inputs?.custom_block?.[1]]?.mutation?.proccode
    const matches = definitions.get(name) ?? []
    matches.push([id, block])
    definitions.set(name, matches)
  }
  return (name: string) => {
    const cached = verified.get(name)
    if (cached) return cached
    const matches = definitions.get(name) ?? []
    const protos = prototypes.get(name) ?? []
    const [defId, definition] = matches[0] ?? []
    const [protoId, prototype] = protos[0] ?? []
    const customSlot = definition?.inputs?.custom_block
    if (matches.length !== 1 || protos.length !== 1 || !defId || !protoId || !definition.topLevel || definition.shadow ||
        definition.parent != null || !Array.isArray(customSlot) || customSlot.length !== 2 ||
        (customSlot[0] !== 1 && customSlot[0] !== 2) || customSlot[1] !== protoId ||
        prototype?.opcode !== 'procedures_prototype' || prototype.topLevel || prototype.parent !== defId ||
        prototype.next != null || !isDeepStrictEqual(Object.keys(definition.inputs ?? {}), ['custom_block']) ||
        Object.keys(definition.fields ?? {}).length || Object.keys(prototype.fields ?? {}).length)
      throw Error('Expected one optical loader for ' + name)
    if (typeof prototype.mutation?.argumentids !== 'string' ||
        typeof prototype.mutation?.argumentnames !== 'string' ||
        typeof prototype.mutation?.argumentdefaults !== 'string')
      throw Error('Invalid optical arguments for ' + name)
    const ids: unknown = JSON.parse(prototype.mutation.argumentids)
    const argNames: unknown = JSON.parse(prototype.mutation.argumentnames)
    const defaults: unknown = JSON.parse(prototype.mutation.argumentdefaults)
    // deferred native procedures can have several arguments in addition to the fixed loader signatures
    const arity = name.match(/%[nsb]/g)?.length ?? 0
    if (!Array.isArray(ids) || !Array.isArray(argNames) || !Array.isArray(defaults) ||
        ids.length !== arity || argNames.length !== arity || defaults.length !== arity ||
        ids.some(id => typeof id !== 'string' || !validArgumentId(id)) || new Set(ids).size !== arity ||
        argNames.some(arg => typeof arg !== 'string' || !arg || arg === '__proto__') ||
        new Set(argNames).size !== arity)
      throw Error('Invalid optical arguments for ' + name)
    claimNode(owned, defId, null, null, name)
    claimNode(owned, protoId, defId, 'input:custom_block', name)
    const inputKeys = Object.keys(prototype.inputs ?? {})
    if (prototype.shadow !== false || inputKeys.length > 0) {
      // numeric ids can enumerate ahead of earlier parameters. the mutation defines their order
      if (inputKeys.length !== arity || ids.some(id => !Object.hasOwn(prototype.inputs, id)))
        throw Error('Invalid optical arguments for ' + name)
      for (const [i, argId] of (ids as string[]).entries()) {
        const slot = prototype.inputs[argId]
        const repId = Array.isArray(slot) && slot.length === 2 && slot[0] === 1 && typeof slot[1] === 'string'
          ? slot[1] : undefined
        const reporter = repId ? blocks[repId] : undefined
        const value = reporter?.fields?.VALUE
        if (!repId || reporter?.opcode !== 'argument_reporter_string_number' || reporter.topLevel || !reporter.shadow ||
            reporter.parent !== protoId || reporter.next != null || Object.keys(reporter.inputs ?? {}).length ||
            !isDeepStrictEqual(Object.keys(reporter.fields ?? {}), ['VALUE']) || !Array.isArray(value) ||
            !(value.length === 1 || (value.length === 2 && value[1] == null)) || value[0] !== argNames[i])
          throw Error('Invalid optical arguments for ' + name)
        claimNode(owned, repId, protoId, 'input:' + argId, name)
      }
    }
    const entry = {defId, definition, ids: ids as string[], names: argNames as string[]}
    verified.set(name, entry)
    return entry
  }
}

type Loader = {
  simulation: Json, stage: Json, bindings: VmBindings, lists: Map<string, Decl>, writes: Set<Json>,
  seen: Set<string>, owned: Map<string, NodeOwner>, procedure: ReturnType<typeof opticalProcedures>,
}

// follow named sockets and ordered stacks, ignoring editor coordinates and generated ids.
function directoryScript(loader: Loader, procedure: string, limit?: number) {
  const {simulation, stage, bindings, lists, writes, seen, owned} = loader
  const simInfo = bindings.targets.get(simulation)!
  const stageInfo = bindings.targets.get(stage)!
  const blocks = simulation.blocks
  const {defId, definition, names: paramNames} = loader.procedure(procedure)
  function stack(parentId: string, id: unknown, firstSlot: string, max?: number) {
    const steps: unknown[][] = []
    let slot = firstSlot
    while (id != null && (max == null || steps.length < max)) {
      if (typeof id !== 'string') throw Error('Broken optical loader for ' + procedure)
      steps.push(read(parentId, id, slot))
      parentId = id
      slot = 'next'
      id = blocks[id].next
    }
    if (max != null && id != null &&
        (typeof id !== 'string' || !blocks[id] || Array.isArray(blocks[id]) ||
          blocks[id].parent !== parentId || blocks[id].topLevel || blocks[id].shadow))
      throw Error('Broken optical tail for ' + procedure)
    return steps
  }
  function scalar(field: unknown) {
    if (!Array.isArray(field) || field.length !== 2 || typeof field[0] !== 'string' || typeof field[1] !== 'string')
      throw Error('Incorrect optical variable in ' + procedure)
    const normId = normalizeId(field[1])
    const resolved = simInfo.byId.get(normId) ?? stageInfo.byId.get(normId)
    if (!resolved || resolved.kind !== 'scalar') throw Error('Incorrect optical variable ' + field[0])
    if (STAGE_SCALARS.has(resolved.name)) {
      const stageMatches = [...stageInfo.byId.values()].filter(decl => decl.kind === 'scalar' && decl.name === resolved.name)
      const shadowed = [...simInfo.byId.values()].some(decl => decl.kind === 'scalar' && decl.name === resolved.name)
      if (resolved.target !== stage || stageMatches.length !== 1 || stageInfo.collided.has(normId) ||
          shadowed || simInfo.byId.has(normId))
        throw Error('Incorrect optical stage variable ' + resolved.name)
      return resolved.name
    }
    if (resolved.target !== simulation || zeroLocal(simulation, resolved.name, bindings)[1] !== normId)
      throw Error('Incorrect optical variable ' + resolved.name)
    return resolved.name
  }
  function broadcast(value: unknown[]) {
    if (value.length !== 3 || typeof value[1] !== 'string' || typeof value[2] !== 'string')
      throw Error('Invalid optical broadcast in ' + procedure)
    const normId = normalizeId(value[2])
    const resolved = stageInfo.byId.get(normId)
    if (!resolved || resolved.kind !== 'broadcast' || stageInfo.collided.has(normId) || resolved.name !== value[1])
      throw Error('Invalid optical broadcast ' + value[1])
    return ['message', resolved.name]
  }
  function read(parentId: string, id: string, edgeSlot: string): unknown[] {
    const block = blocks[id]
    if (typeof id !== 'string' || !block || Array.isArray(block) || seen.has(id) ||
        block.parent !== parentId || block.topLevel || block.shadow)
      throw Error('Broken optical loader for ' + procedure)
    seen.add(id)
    claimNode(owned, id, parentId, edgeSlot, procedure)
    const usedInputs = new Set<string>(), usedFields = new Set<string>()
    function input(key: string) {
      usedInputs.add(key)
      const slot = block.inputs?.[key]
      if (!Array.isArray(slot) ||
          !((slot[0] === 1 && slot.length === 2) ||
            (slot[0] === 2 && slot.length === 2) ||
            (slot[0] === 3 && slot.length === 3 && (slot[2] == null || Array.isArray(slot[2])))))
        throw Error('Invalid optical input ' + procedure + '/' + key)
      const value = slot[1]
      if (typeof value === 'string' && blocks[value]?.next == null) return read(id, value, 'input:' + key)
      if (Array.isArray(value)) {
        if (value[0] === 12) return scalar(value.slice(1))
        if ([4, 10].includes(value[0]) && value.length === 2 && (typeof value[1] === 'number' || value[1] === ''))
          return value[1]
        if (value[0] === 10 && value.length === 2 && typeof value[1] === 'string') return ['text', value[1]]
        if (value[0] === 11 && slot[0] === 1) return broadcast(value)
      }
      throw Error('Invalid optical input ' + procedure + '/' + key)
    }
    const body = (key = 'SUBSTACK') => {
      usedInputs.add(key)
      const slot = block.inputs?.[key]
      if (!Array.isArray(slot) || slot.length !== 2 || (slot[0] !== 1 && slot[0] !== 2) || typeof slot[1] !== 'string')
        throw Error('Invalid optical substack ' + procedure + '/' + key)
      return stack(id, slot[1], 'input:' + key)
    }
    const field = (key: string) => {
      usedFields.add(key)
      return block.fields?.[key]
    }
    const listName = () => {
      const entry = field('LIST')
      if (!Array.isArray(entry) || entry.length !== 2 || typeof entry[0] !== 'string' || typeof entry[1] !== 'string')
        throw Error('Incorrect optical list in ' + procedure)
      const normId = normalizeId(entry[1])
      const resolved = simInfo.byId.get(normId) ?? stageInfo.byId.get(normId)
      if (!resolved || resolved.kind !== 'list' || lists.get(resolved.name) !== resolved)
        throw Error('Incorrect optical list ' + entry[0])
      return resolved.name
    }
    let result: unknown[]
    switch (block.opcode) {
      case 'data_setvariableto':
      case 'data_changevariableby': {
        const name = scalar(field('VARIABLE'))
        if (DIRECTORY_LOCALS.has(name)) writes.add(block)
        result = [block.opcode === 'data_setvariableto' ? 'set' : 'change', name, input('VALUE')]
        break
      }
      case 'data_deletealloflist':
      case 'data_addtolist': {
        const list = listName()
        if (DIRECTORY_LISTS.includes(list) || PROTECTED_LOADER_LISTS.has(list)) writes.add(block)
        result = block.opcode === 'data_deletealloflist' ? ['clear', list] : ['append', list, input('ITEM')]
        break
      }
      case 'data_replaceitemoflist': {
        const list = listName()
        if (list === 'sk_cmd_program') writes.add(block)
        result = ['replace', list, input('INDEX'), input('ITEM')]
        break
      }
      case 'data_itemoflist': result = ['item', listName(), input('INDEX')]; break
      case 'data_itemnumoflist': result = ['index', listName(), input('ITEM')]; break
      case 'data_lengthoflist': result = ['length', listName()]; break
      case 'argument_reporter_string_number': {
        const entry = field('VALUE')
        const argName = Array.isArray(entry) && (entry.length === 1 || (entry.length === 2 && entry[1] == null))
          ? entry[0] : undefined
        const index = typeof argName === 'string' ? paramNames.indexOf(argName) : -1
        if (index < 0) throw Error('Unknown optical argument in ' + procedure)
        result = ['argument', index]
        break
      }
      case 'procedures_call': {
        const name = block.mutation?.proccode
        const {ids} = loader.procedure(name)
        if (typeof block.mutation?.argumentids !== 'string' ||
            !isDeepStrictEqual(JSON.parse(block.mutation.argumentids), ids) ||
            !isDeepStrictEqual(Object.keys(block.inputs ?? {}), ids))
          throw Error('Incorrect optical call arguments for ' + name)
        result = ['call', name, ...ids.map(input)]
        break
      }
      case 'event_broadcastandwait': result = ['wait', input('BROADCAST_INPUT')]; break
      case 'control_stop': result = ['stop', field('STOP_OPTION')?.[0]]; break
      case 'control_repeat': result = ['repeat', input('TIMES'), body()]; break
      case 'control_repeat_until': result = ['until', input('CONDITION'), body()]; break
      case 'control_if': result = ['if', input('CONDITION'), body()]; break
      case 'control_if_else': result = ['if', input('CONDITION'), body(), body('SUBSTACK2')]; break
      case 'operator_equals': result = ['=', input('OPERAND1'), input('OPERAND2')]; break
      case 'operator_lt': result = ['<', input('OPERAND1'), input('OPERAND2')]; break
      case 'operator_gt': result = ['>', input('OPERAND1'), input('OPERAND2')]; break
      case 'operator_and': result = ['and', input('OPERAND1'), input('OPERAND2')]; break
      case 'operator_not': result = ['not', input('OPERAND')]; break
      case 'operator_join': result = ['join', input('STRING1'), input('STRING2')]; break
      case 'operator_letter_of': result = ['letter', input('LETTER'), input('STRING')]; break
      case 'operator_length': result = ['strlen', input('STRING')]; break
      case 'operator_add': result = ['+', input('NUM1'), input('NUM2')]; break
      case 'operator_subtract': result = ['-', input('NUM1'), input('NUM2')]; break
      case 'operator_multiply': result = ['*', input('NUM1'), input('NUM2')]; break
      case 'operator_divide': result = ['/', input('NUM1'), input('NUM2')]; break
      default: throw Error('Unexpected optical block in ' + procedure)
    }
    if (Object.keys(block.inputs ?? {}).some(key => !usedInputs.has(key)) ||
        Object.keys(block.fields ?? {}).some(key => !usedFields.has(key)))
      throw Error('Unexpected optical socket in ' + procedure)
    return result
  }
  return stack(defId, definition.next, 'next', limit)
}

// only the field and command loaders own these values. pages share the byte, copy and run counters.
const DIRECTORY_LOCALS = new Set([
  'sk_next_map', 'sk_map_page', 'sk_map_ready', 'sk_resident_map', 'sk_code_page', 'sk_code_cursor',
  'sk_field_idx', 'sk_dir_slot', 'sk_lvl_stream', 'sk_lvl_offset', 'sk_copy_len',
  'sk_lvl_width', 'sk_lvl_low', 'sk_lvl_count', 'sk_lvl_scale', 'sk_lvl_text', 'sk_lvl_val', 'sk_lvl_out',
])

function fieldDecoder() {
  const size = ['length', 'sk_field_buf']
  const text = ['item', 'pack strings', 'sk_lvl_val']
  function output(operation: string, destination: string) {
    return ['if', ['=', 'sk_lvl_text', 1], [[operation, destination, text]], [
      ['if', ['=', 'sk_lvl_text', 2], [[operation, destination, ['+', text, 0]]],
        [[operation, destination, ['/', 'sk_lvl_val', 'sk_lvl_scale']]]],
    ]]
  }
  const previous = ['item', 'sk_field_buf', ['+', ['-', size, 'sk_lvl_dist'], 1]]
  const run = [
    ['set', 'sk_lvl_digits', 2], ['call', 'read map number'], ['set', 'sk_lvl_len', 'sk_lvl_num'],
    ['set', 'sk_lvl_digits', 3], ['call', 'read map number'], ['set', 'sk_lvl_dist', 'sk_lvl_num'],
    ['repeat', 'sk_lvl_len', [['append', 'sk_field_buf', previous]]],
  ]
  const literal = [
    ['set', 'sk_lvl_val', 'sk_lvl_sym'],
    ['repeat', ['-', 'sk_lvl_width', 1], [
      ['call', 'read next byte'], ['set', 'sk_lvl_val', ['+', ['*', 'sk_lvl_val', 255], 'sk_lvl_sym']],
    ]],
    ['change', 'sk_lvl_val', 'sk_lvl_low'], output('append', 'sk_field_buf'),
  ]
  return [
    ['clear', 'sk_field_buf'],
    ['set', 'sk_lvl_width', ['item', 'pack widths', 'sk_lvl_stream']],
    ['set', 'sk_lvl_low', ['item', 'pack lows', 'sk_lvl_stream']],
    ['set', 'sk_lvl_count', ['item', 'pack counts', 'sk_lvl_stream']],
    ['set', 'sk_lvl_scale', ['item', 'pack scales', 'sk_lvl_stream']],
    ['set', 'sk_lvl_text', ['item', 'pack text flags', 'sk_lvl_stream']],
    ['set', 'sk_lvl_pos', 'sk_lvl_offset'],
    ['if', ['=', 'sk_lvl_width', 0], [
      ['set', 'sk_lvl_val', 'sk_lvl_low'], output('set', 'sk_lvl_out'),
      ['repeat', 'sk_lvl_count', [['append', 'sk_field_buf', 'sk_lvl_out']]],
    ], [
      ['until', ['=', size, 'sk_lvl_count'], [
        ['call', 'read next byte'],
        ['if', ['=', 'sk_lvl_sym', 255], run, literal],
      ]],
    ]],
  ]
}

// the dispatch tree uses one-based field numbers in the order stored on the optical sheets.
function fieldCopies(names: string[], start = 0, end = names.length): unknown[] {
  if (end === start + 1) return [['repeat', 'sk_copy_len', [
    ['append', names[start], ['item', 'sk_field_buf', 'sk_copy_i']], ['change', 'sk_copy_i', 1],
  ]]]
  const middle = Math.floor((start + end) / 2)
  return [['if', ['<', 'sk_field_idx', middle + 1], fieldCopies(names, start, middle), fieldCopies(names, middle, end)]]
}

function checkScript(loader: Loader, procedure: string, expected: unknown[], limit?: number) {
  if (!isDeepStrictEqual(directoryScript(loader, procedure, limit), expected))
    throw Error('Invalid optical directory use in ' + procedure)
}

// each map reload must clear the mutable destinations before copying any new pages.
function sharedFields(loader: Loader, names: string[]) {
  const remaining = new Set(names)
  for (const [action, batch] of directoryScript(loader, 'clear map data')) {
    if (action !== 'call' || typeof batch !== 'string' || !batch.startsWith('clear map '))
      throw Error('Invalid map clearance')
    for (const [operation, field] of directoryScript(loader, batch)) {
      if (operation !== 'clear' || typeof field !== 'string' || !remaining.delete(field))
        throw Error('Invalid map clearance in ' + batch)
    }
  }
  if (BIRD_FIELDS.some(name => remaining.has(name))) throw Error('Incomplete bird list reset')
  return [...remaining]
}

function tableDecoder() {
  const digits = (count: number) => ['call', 'read packed digits %s', count]
  const push = ['append', 'sk_field_buf', 'sk_pack_prev']
  const ch = ['letter', 'sk_pack_pos', 'sk_pack_buf']
  const literal = [
    digits(1), ['if', ['=', 'sk_pack_sym', 66], [['change', 'sk_pack_num', 1]]], ['set', 'sk_row_txt', ''],
    ['repeat', 'sk_pack_num', [['set', 'sk_row_txt', ['join', 'sk_row_txt', ch]], ['change', 'sk_pack_pos', 1]]],
    ['if', ['=', 'sk_pack_sym', 66], [['set', 'sk_pack_prev', ['+', 'sk_row_txt', 0]], push],
      [['append', 'sk_field_buf', 'sk_row_txt']]],
  ]
  const ramp = [digits(1), ['repeat', ['+', 'sk_pack_num', 1], [['change', 'sk_pack_prev', 1], push]]]
  const repeat = [digits(1), ['repeat', ['+', 'sk_pack_num', 1], [push]]]
  const wide = [digits(2), ['change', 'sk_pack_prev', ['-', ['+', ['*', ['-', 'sk_pack_sym', 62], 4489], 'sk_pack_num'], 4488]], push]
  const pair = [digits(1), ['change', 'sk_pack_prev', ['-', ['+', ['*', ['-', 'sk_pack_sym', 46], 67], 'sk_pack_num'], 535]], push]
  return [
    ['clear', 'sk_field_buf'], ['set', 'sk_pack_pos', 1], ['set', 'sk_pack_prev', 0],
    ['until', ['>', 'sk_pack_pos', ['strlen', 'sk_pack_buf']], [
      ['set', 'sk_pack_sym', ['index', 'sk_pack_alpha', ch]], ['change', 'sk_pack_pos', 1],
      ['if', ['<', 'sk_pack_sym', 46], [['change', 'sk_pack_prev', ['-', 'sk_pack_sym', 23]], push], [
        ['if', ['<', 'sk_pack_sym', 62], pair, [
          ['if', ['<', 'sk_pack_sym', 64], wide, [
            ['if', ['=', 'sk_pack_sym', 64], repeat, [
              ['if', ['=', 'sk_pack_sym', 65], ramp, literal],
            ]],
          ]],
        ]],
      ]],
    ]],
  ]
}

function commandPageDecoder() {
  const digits = (count: unknown) => ['call', 'read packed digits %s', count]
  const size = ['length', 'sk_field_buf']
  const ch = ['letter', 'sk_pack_pos', 'sk_pack_buf']
  const reference = [
    digits(['-', 'sk_pack_sym', 64]),
    ['set', 'sk_lvl_dist', ['-', ['-', size, 'sk_pack_num'], 1]],
    digits(1), ['set', 'sk_lvl_len', ['+', 'sk_pack_num', 3]],
    ['if', ['=', 'sk_pack_sym', 67], [['change', 'sk_lvl_len', 1]]],
    ['repeat', 'sk_lvl_len', [['change', 'sk_lvl_dist', 1], ['append', 'sk_field_buf', ['item', 'sk_field_buf', 'sk_lvl_dist']]]],
  ]
  const triple = [
    digits(2), ['append', 'sk_field_buf', ['+', ['+', 1911, ['*', ['-', 'sk_pack_sym', 63], 4489]], 'sk_pack_num']],
  ]
  const pair = [
    digits(1), ['append', 'sk_field_buf', ['+', ['+', 35, ['*', ['-', 'sk_pack_sym', 35], 67]], 'sk_pack_num']],
  ]
  return [
    ['clear', 'sk_field_buf'], ['set', 'sk_pack_buf', ['item', 'sk_decoded_rows', 1]], ['set', 'sk_pack_pos', 1],
    ['until', ['>', 'sk_pack_pos', ['strlen', 'sk_pack_buf']], [
      ['set', 'sk_pack_sym', ['index', 'sk_pack_alpha', ch]], ['change', 'sk_pack_pos', 1],
      ['if', ['<', 'sk_pack_sym', 35], [['append', 'sk_field_buf', 'sk_pack_sym']], [
        ['if', ['<', 'sk_pack_sym', 63], pair, [
          ['if', ['<', 'sk_pack_sym', 65], triple, reference],
        ]],
      ]],
    ]],
    ['set', 'sk_code_cursor', ['item', 'record code starts', 'sk_rec_id']], ['set', 'sk_copy_i', 1],
    ['repeat', size, [
      ['replace', 'sk_cmd_program', 'sk_code_cursor', ['item', 'sk_field_buf', 'sk_copy_i']],
      ['change', 'sk_code_cursor', 1], ['change', 'sk_copy_i', 1],
    ]],
    ['clear', 'sk_field_buf'], ['clear', 'sk_decoded_rows'], ['set', 'sk_pack_buf', ''],
  ]
}

function checkPageLoops(loader: Loader, names: string[], records: Json[]) {
  const page = 'sk_map_page', next = ['change', page, 1]
  const fetch = ['call', 'load checked record %s', page], split = ['call', 'split table rows']
  const geometry = (id: number | string) => [
    ['call', 'load checked record %s', id], ['call', 'unpack field group %s', id], ['clear', 'sk_encoded_bytes'],
  ]
  const columns = (kind: string, reader: string) => [
    ['set', page, kind === 'shared commands' ? records.findLastIndex(record => record.kind === 'command archive') + 2
      : records.findIndex(record => record.kind === kind) + 1],
    ['repeat', records.filter(record => record.kind === kind).length, [fetch, split, ['call', reader], next]],
  ]
  const commands = loader.lists.has('sk_cmd_program')
  const starts = ['item', 'record code starts', page]
  const codeCounts = loader.lists.get('record code counts')?.value
  if (commands && !Array.isArray(codeCounts)) throw Error('Missing command record counts')
  checkScript(loader, 'open level archive', [
    ['clear', 'sk_pack_alpha'], ['set', 'sk_copy_i', 1],
    ['repeat', PACK_ALPHABET.length, [
      ['append', 'sk_pack_alpha', ['letter', 'sk_copy_i', ['text', PACK_ALPHABET]]], ['change', 'sk_copy_i', 1],
    ]],
    ['clear', 'level page buffer'], ['wait', ['message', 'hide level data page']],
    ...sharedFields(loader, names).map(name => ['clear', name]), ['call', 'clear map data'],
    ...columns('table archive', 'read level directory'),
    ...(commands ? [
      ['set', 'sk_vm_pc', 0], ...columns('command archive', 'read command dictionary'),
      ['repeat', (codeCounts as number[]).reduce((sum: number, n: number) => sum + n, 0), [['append', 'sk_cmd_program', 0]]],
      ...columns('shared commands', 'read command page'),
    ] : []),
    ...records.flatMap((record, i) => record.kind === 'shared geometry' ? geometry(i + 1) : []),
    ['call', 'load active map'], ['set', 'sk_map_ready', 1],
  ])
  const range = (name: string) => ['item', name, 'sk_next_map']
  const key = ['join', ['item', 'pack zones', 's3k_zone_index'], ['join', ['text', '/'], 's3k_act']]
  checkScript(loader, 'load active map', [
    ['set', 'sk_next_map', ['index', 'pack acts', key]], ['if', ['=', 'sk_next_map', 0], [['stop', 'all']]],
    ['set', 'sk_resident_map', 0], ['set', 'sk_resident_act', 0],
    ['set', 'sk_previous_mode', 'mode'], ['set', 'mode', ['text', 'loading']], ['call', 'clear map data'],
    ...(commands ? [
      ['set', page, range('pack command records')],
      ['repeat', range('pack command counts'), [
        ['if', ['=', ['item', 'sk_cmd_program', starts], 0], [fetch, split, ['call', 'read command page']]], next,
      ]],
    ] : []),
    ['set', page, range('pack first records')], ['repeat', range('pack record counts'), [...geometry(page), next]],
    ['set', 'packed byte start', 0], ['set', 'packed byte count', 0],
    ['set', 'sk_resident_act', 's3k_act'], ['set', 'sk_resident_map', 'sk_next_map'], ['set', 'mode', 'sk_previous_mode'],
  ])
  checkScript(loader, 'prepare zone data', [
    ['call', 'load active map'], ['set', 'sk_map_ready', 1],
  ], 2)
  checkScript(loader, 's3k load act', [
    ['if', ['not', ['and', ['=', 'sk_map_ready', 1], ['=', ['item', 'pack acts', 'sk_resident_map'], key]]], [
      ['call', 'load active map'],
    ]],
    ['set', 'sk_map_ready', 0],
  ], 2)
  if (commands) {
    const size = ['length', 'sk_field_buf']
    checkScript(loader, 'read command dictionary', [
      ...COMMAND_LISTS.flatMap((name, i) => [
        ['set', 'sk_pack_buf', ['item', 'sk_decoded_rows', i + 1]],
        ['call', 'decode table values'], ['set', 'sk_copy_i', 1],
        ['repeat', size, [['append', name, ['item', 'sk_field_buf', 'sk_copy_i']], ['change', 'sk_copy_i', 1]]],
      ]),
      ['clear', 'sk_field_buf'], ['clear', 'sk_decoded_rows'], ['set', 'sk_pack_buf', ''],
    ])
    checkScript(loader, 'read command page', commandPageDecoder())
    const codeStart = ['item', 'record code starts', 'sk_code_page']
    checkScript(loader, 'find command page', [
      ['set', 'sk_code_page', records.length],
      ['until', ['not', ['>', codeStart, 'sk_vm_pc']], [['change', 'sk_code_page', -1]]],
      ['if', ['<', codeStart, 1], [['stop', 'all']]],
      ['call', 'load checked record %s', 'sk_code_page'], split, ['call', 'read command page'],
    ])
  }
}

function checkDirectoryLists(loader: Loader, names: string[]) {
  const ascii = Array.from({length: 95}, (_, i) => String.fromCharCode(i + 32)).join('')
  const letter = ['letter', ['-', 'sk_row_ch', 31], ['text', ascii]]
  checkScript(loader, 'load checked record %s', [
    ['set', 'sk_rec_id', ['argument', 0]],
    ['if', ['>', ['item', 'record size directory', 'sk_rec_id'], 0], [
      ['set', 'sk_rec_ok', 0],
      ['until', ['=', 'sk_rec_ok', 1], [['call', 'scan record'], ['if', ['=', 'sk_rec_ok', 0], [['clear', 'sk_encoded_bytes']]]]],
    ], [['clear', 'sk_encoded_bytes']]],
  ])
  checkScript(loader, 'split table rows', [
    ['clear', 'sk_decoded_rows'], ['set', 'sk_row_i', 1], ['set', 'sk_row_txt', ''],
    ['repeat', ['length', 'sk_encoded_bytes'], [
      ['set', 'sk_row_ch', ['item', 'sk_encoded_bytes', 'sk_row_i']],
      ['if', ['=', 'sk_row_ch', 0], [
        ['append', 'sk_decoded_rows', 'sk_row_txt'], ['set', 'sk_row_txt', ''],
      ], [['set', 'sk_row_txt', ['join', 'sk_row_txt', letter]]]],
      ['change', 'sk_row_i', 1],
    ]],
    ['clear', 'sk_encoded_bytes'],
  ])
  checkScript(loader, 'read packed digits %s', [
    ['set', 'sk_pack_num', 0],
    ['repeat', ['argument', 0], [
      ['set', 'sk_pack_digit', ['index', 'sk_pack_alpha', ['letter', 'sk_pack_pos', 'sk_pack_buf']]],
      ['change', 'sk_pack_pos', 1],
      ['set', 'sk_pack_num', ['+', ['*', 'sk_pack_num', 67], ['-', 'sk_pack_digit', 1]]],
    ]],
  ])
  checkScript(loader, 'decode table values', tableDecoder())
  const size = ['length', 'sk_field_buf'], fields = ['length', 'pack field names']
  checkScript(loader, 'read level directory', [
    ...DIRECTORY_LISTS.flatMap((name, i) => [
      ['set', 'sk_pack_buf', ['item', 'sk_decoded_rows', i + 1]],
      ['call', 'decode table values'], ['set', 'sk_copy_i', 1],
      ['repeat', size, [['append', name, ['item', 'sk_field_buf', 'sk_copy_i']], ['change', 'sk_copy_i', 1]]],
    ]),
    ['clear', 'sk_field_buf'], ['clear', 'sk_decoded_rows'], ['set', 'sk_pack_buf', ''],
  ])
  checkScript(loader, 'read next byte', [
    ['set', 'sk_lvl_sym', ['item', 'sk_encoded_bytes', 'sk_lvl_pos']], ['change', 'sk_lvl_pos', 1],
  ])
  checkScript(loader, 'read map number', [
    ['set', 'sk_lvl_num', 0],
    ['repeat', 'sk_lvl_digits', [
      ['call', 'read next byte'], ['set', 'sk_lvl_num', ['+', ['*', 'sk_lvl_num', 255], 'sk_lvl_sym']],
    ]],
  ])
  checkScript(loader, 'unpack field group %s', [
    ['set', 'sk_field_idx', 1],
    ['repeat', fields, [
      ['set', 'sk_dir_slot', ['+', ['*', ['-', ['argument', 0], 1], fields], 'sk_field_idx']],
      ['set', 'sk_lvl_stream', ['item', 'pack field streams', 'sk_dir_slot']],
      ['if', ['>', 'sk_lvl_stream', 0], [
        ['set', 'sk_lvl_offset', ['item', 'pack field offsets', 'sk_dir_slot']], ['call', 'decode field'],
        ['set', 'sk_copy_i', 1], ['set', 'sk_copy_len', size], ['call', 'append field to list'], ['clear', 'sk_field_buf'],
      ]],
      ['change', 'sk_field_idx', 1],
    ]],
  ])
  checkScript(loader, 'decode field', fieldDecoder())
  checkScript(loader, 'append field to list', fieldCopies(names))
}

const MAP_RANGES = ['pack acts', 'pack zones', 'pack first records', 'pack record counts']
const COMMAND_RANGES = ['pack command records', 'pack command counts']
const RECORD_TABLES = [
  'record start directory', 'record size directory', 'record adler directory',
  'record code starts', 'record code counts',
]
const READ_ONLY_LISTS = new Set([...MAP_RANGES, ...COMMAND_RANGES, ...RECORD_TABLES])
const RECORD_KINDS = ['geometry', 'shared geometry', 'table archive', 'command archive', 'shared commands', 'act commands']

function opticalLoader(project: Json, names: string[]): Loader {
  const simulation = project.targets.find((target: Json) => !target.isStage && target.name === 'Campaign Simulation')
  const stage = project.targets.find((target: Json) => target.isStage)
  if (!stage || !simulation) throw Error('Missing optical loader targets')
  const bindings = buildVmBindings(project)
  const simInfo = bindings.targets.get(simulation)!
  const lists = new Map<string, Decl>()
  const local = new Set([
    ...DIRECTORY_LISTS, ...RECORD_TABLES, 'sk_field_buf', 'sk_decoded_rows', 'sk_encoded_bytes', 'sk_pack_alpha',
    'sk_cmd_program', ...COMMAND_LISTS,
  ])
  const stageOnly = new Set([...MAP_RANGES, ...COMMAND_RANGES, 'level page buffer'])
  const empty = new Set([
    ...DIRECTORY_LISTS, 'sk_field_buf', 'sk_decoded_rows', 'sk_encoded_bytes', 'sk_pack_alpha', 'sk_cmd_program',
    ...COMMAND_LISTS, ...names,
  ])
  const used = new Set([...empty, ...local, ...stageOnly])
  for (const owner of [stage, simulation]) {
    const info = bindings.targets.get(owner)!
    for (const decl of info.byId.values()) {
      if (decl.kind !== 'list' || !used.has(decl.name)) continue
      const wrongScope = owner === stage ? local.has(decl.name) || simInfo.byId.has(decl.id) : stageOnly.has(decl.name)
      if (lists.has(decl.name) || wrongScope || info.collided.has(decl.id) ||
          (empty.has(decl.name) && !isDeepStrictEqual(decl.value, [])))
        throw Error('Invalid optical list declaration for ' + decl.name)
      lists.set(decl.name, decl)
    }
  }
  const owned = new Map<string, NodeOwner>()
  return {
    simulation, stage, bindings, lists, writes: new Set(), seen: new Set(), owned,
    procedure: opticalProcedures(simulation.blocks, owned),
  }
}

// own every block of a loader procedure whose steps are not compared, so nothing else can link into it
function claimBody({simulation, owned, procedure}: Pick<Loader, 'simulation' | 'owned' | 'procedure'>, name: string) {
  const {blocks} = simulation, {defId, definition} = procedure(name)
  function claim(parent: string, id: unknown, slot: string) {
    const block = typeof id === 'string' ? blocks[id] : undefined
    if (typeof id !== 'string' || !id || !block || Array.isArray(block) || owned.has(id) ||
        block.parent !== parent || block.topLevel || block.shadow) throw Error('Broken optical loader for ' + name)
    claimNode(owned, id, parent, slot, name)
    for (const [key, value] of Object.entries<Json>(block.inputs ?? {})) {
      // the emitter inlines any shadow. never leave a second linked block outside the ownership walk
      if (!Array.isArray(value) || ![1, 2, 3].includes(value[0]) ||
          value.length !== (value[0] === 3 ? 3 : 2) || (value.length === 3 && !Array.isArray(value[2])))
        throw Error('Invalid optical input in ' + name)
      if (!Array.isArray(value[1])) claim(id, value[1], 'input:' + key)
    }
    if (block.next != null) claim(id, block.next, 'next')
  }
  claim(defId, definition.next, 'next')
}

// verify boot ownership, reject any second incoming edge into owned loader nodes, and forbid stray internal calls
function checkLoaderCalls(loader: Loader) {
  const {simulation, owned} = loader
  for (const name of ['scan record', 'check probe bytes']) claimBody(loader, name)
  const internal = new Set([
    'read next byte', 'read map number', 'scan record', 'check probe bytes', 'load checked record %s', 'split table rows',
    'read packed digits %s', 'decode table values', 'read level directory',
    'read command dictionary', 'read command page',
    'unpack field group %s', 'decode field', 'append field to list', 'load active map',
  ])
  const blocks = simulation.blocks
  const hats = Object.entries<Json>(blocks).filter(([, block]) =>
    block && !Array.isArray(block) && block.opcode === 'control_start_as_clone')
  const [hatId, hat] = hats[0] ?? []
  const bootId = hat?.next
  const boot = typeof bootId === 'string' ? blocks[bootId] : undefined
  if (hats.length !== 1 || !hat.topLevel || hat.shadow || hat.parent != null ||
      Object.keys(hat.inputs ?? {}).length || Object.keys(hat.fields ?? {}).length ||
      typeof bootId !== 'string' || !boot || Array.isArray(boot) || boot.topLevel || boot.shadow ||
      boot.parent !== hatId || boot.opcode !== 'procedures_call' || boot.mutation?.proccode !== 'open level archive' ||
      typeof boot.mutation?.argumentids !== 'string' || !isDeepStrictEqual(JSON.parse(boot.mutation.argumentids), []) ||
      Object.keys(boot.inputs ?? {}).length || Object.keys(boot.fields ?? {}).length ||
      (boot.next != null &&
        (typeof boot.next !== 'string' || !blocks[boot.next] || Array.isArray(blocks[boot.next]) ||
          blocks[boot.next].parent !== bootId || blocks[boot.next].topLevel || blocks[boot.next].shadow)))
    throw Error('Invalid optical boot call')
  claimNode(owned, hatId, null, null, 'boot hat')
  claimNode(owned, bootId, hatId, 'next', 'boot call')
  checkLoaderLinks(blocks, owned, internal)
}

// scratch removes prototype inputs on import. a second link could silently remove a map entry block
export function mapProcedures(simulation: Json, names: string[], atomic: Set<string>) {
  const owned = new Map<string, NodeOwner>()
  const resolve = opticalProcedures(simulation.blocks, owned)
  for (const name of [...names, ...atomic]) {
    claimBody({simulation, owned, procedure: resolve}, name)
    const proto = simulation.blocks[resolve(name).definition.inputs.custom_block[1]]
    const warp = atomic.has(name)
    if (proto.mutation.warp !== warp && proto.mutation.warp !== String(warp))
      throw Error('Invalid map refresh mode for ' + name)
  }
  // the dispatcher reveals native targets later. protect their entry blocks before checking incoming links
  function procedure(name: string) {
    const entry = resolve(name)
    const first = entry.definition.next
    if (first != null) {
      const body = simulation.blocks[first]
      if (typeof first !== 'string' || body?.parent !== entry.defId || body.shadow || body.topLevel)
        throw Error('Invalid procedure entry for ' + name)
      claimNode(owned, first, entry.defId, 'next', name)
    }
    return entry
  }
  return {procedure, checkLinks: () => checkLoaderLinks(simulation.blocks, owned)}
}

export function mapLocalId(simulation: Json, name: string) {
  const [, id] = zeroLocal(simulation, name)
  const ids = [simulation.variables, simulation.lists, simulation.broadcasts].flatMap(group => Object.keys(group ?? {}))
  if (ids.filter(raw => normalizeId(raw) === id).length !== 1) throw Error('Ambiguous map variable ' + name)
  return id
}

function checkLoaderLinks(blocks: Json, owned: Map<string, NodeOwner>, internal?: Set<string>) {
  for (const [id, block] of Object.entries<Json>(blocks)) {
    if (!block || Array.isArray(block)) continue
    // scratch looks up links by object key. even compact ids like "-1" can alias a number
    if (block.next != null && typeof block.next !== 'string' && owned.has(String(block.next)))
      throw Error('Invalid optical next reference in ' + id)
    if (typeof block.next === 'string' && owned.has(block.next)) {
      const owner = owned.get(block.next)!
      if (owner.parent !== id || owner.slot !== 'next')
        throw Error('Unexpected optical link into ' + block.next)
    }
    for (const [key, slot] of Object.entries<Json>(block.inputs ?? {})) {
      if (!Array.isArray(slot)) continue
      for (let i = 1; i < slot.length; i++) {
        const ref = slot[i]
        // prototype inputs are deleted by object key, including coerced numeric ids
        if (ref != null && !Array.isArray(ref) && typeof ref !== 'string' &&
            (block.opcode === 'procedures_prototype' || owned.has(String(ref))))
          throw Error('Invalid optical input reference in ' + id)
        if (typeof ref !== 'string' || !owned.has(ref)) continue
        const owner = owned.get(ref)!
        if (i !== 1 || owner.parent !== id || owner.slot !== 'input:' + key)
          throw Error('Unexpected optical link into ' + ref)
      }
    }
    if (!internal || owned.has(id) || block.opcode !== 'procedures_call') continue
    const name = block.mutation?.proccode
    if (name === 'open level archive' || internal.has(name) || name?.startsWith('clear map '))
      throw Error('Unexpected optical call to ' + name)
  }
}

// gameplay replaces individual bird values. only the loader may change the number of slots.
function checkLoaderWrites(project: Json, loader: Loader) {
  const {simulation, stage, bindings, lists, writes, seen} = loader
  checkLocalWrites(bindings, simulation, writes, 'optical directory')
  for (const target of project.targets) {
    for (const [id, block] of Object.entries<Json>(target.blocks ?? {})) {
      if (!block || Array.isArray(block)) continue
      const field = WRITE_FIELDS.get(block.opcode)
      if (!field || (target === simulation && seen.has(id))) continue
      for (const resolved of resolveWriteTargets(bindings, target, block, field)) {
        if (resolved.target === stage && resolved.kind === 'scalar' && field === 'LIST' && STAGE_SCALARS.has(resolved.name))
          throw Error('Unexpected optical scalar list write to ' + resolved.name)
        if (resolved.kind === 'list' && lists.get(resolved.name) === resolved &&
            (field === 'VARIABLE' || READ_ONLY_LISTS.has(resolved.name) ||
              (BIRD_FIELDS.includes(resolved.name) && block.opcode !== 'data_replaceitemoflist')))
          throw Error('Unexpected optical list write to ' + resolved.name)
      }
    }
  }
}

function birdDirectory(project: Json, records: Json[], bytes: Buffer) {
  const streams: Column = [], widths: Column = [], counts: Column = [], names: Column = []
  let geometryCount = 0, groups = 0, previous = 0, tables = 0
  if (!Array.isArray(records) || !records.length) throw Error('Missing optical records')
  for (const [index, record] of records.entries()) {
    const {id, kind, start, size} = record ?? {}
    const order = RECORD_KINDS.indexOf(kind)
    if (id !== index + 1 || order < previous || !Number.isSafeInteger(start) || !Number.isSafeInteger(size) || size < 0)
      throw Error('Invalid optical record order')
    previous = order
    if (kind === 'geometry') geometryCount++
    if (kind === 'geometry' || kind === 'shared geometry') groups++
    if (kind !== 'table archive') continue
    if (start < 0 || size < 1 || start + size > bytes.length) throw Error('Invalid optical field directory')
    const rows = bytes.toString('latin1', start, start + size).split('\0')
    if (rows.length !== 10 || rows[9] !== '') throw Error('Invalid optical field directory')
    appendColumn(rows[0], streams)
    appendColumn(rows[3], widths)
    appendColumn(rows[6], counts)
    appendColumn(rows[8], names)
    tables++
  }
  if (!tables || !names.length || streams.length !== names.length * groups || widths.length !== counts.length ||
      !names.every(name => typeof name === 'string') || names.some((name, i) => i > 0 && name <= names[i - 1]))
    throw Error('Inconsistent optical field directory')
  const loader = opticalLoader(project, names)
  if (loader.lists.has('sk_cmd_program') && !records.some(record => record.kind === 'command archive'))
    throw Error('Missing optical command archive')
  checkDirectoryLists(loader, names)
  checkPageLoops(loader, names, records)
  checkLoaderCalls(loader)
  checkLoaderWrites(project, loader)
  return {streams, widths, counts, names, geometryCount, groups, lists: loader.lists}
}

// bird lists start as four zeroes, encoded as a single constant stream with no payload bytes.
function checkPagedBirds(project: Json, compact: Json, keys: string[], bytes: Buffer) {
  const {streams, widths, counts, names, geometryCount, groups, lists} = birdDirectory(project, compact.records, bytes)
  const first = lists.get('pack first records')?.value as number[] | undefined
  const lengths = lists.get('pack record counts')?.value as number[] | undefined
  const expectedZones = [...new Set(keys.map(key => key.split('/')[0]))]
  if (!isDeepStrictEqual(lists.get('pack acts')?.value, keys) ||
      !isDeepStrictEqual(lists.get('pack zones')?.value, expectedZones) ||
      !first || !lengths || first.length !== keys.length || lengths.length !== keys.length)
    throw Error('Invalid map record ranges')
  // program._stage pages a zone's writable lists on every internal map, including sanctuary map 2
  let next = 1
  const ranges = keys.map((key, i) => {
    const [id] = key.split('/')
    const count = lengths[i]
    if (first[i] !== next || !Number.isSafeInteger(count) || count < 1 || next - 1 + count > geometryCount)
      throw Error('Invalid map record range for ' + key)
    const begin = next - 1
    next += count
    return {key, begin, end: begin + count, expected: selectedMaps({id}, [1, 2]).birds}
  })
  if (next - 1 !== geometryCount) throw Error('Unclaimed geometry records')
  for (const field of BIRD_FIELDS) {
    const column = names.indexOf(field)
    if (column < 0 || compact.lists?.fieldLengths?.[field] !== 4) throw Error('Invalid optical bird field ' + field)
    for (const {key, begin, end, expected} of ranges) {
      let actual = 0
      for (let group = begin; group < end; group++) {
        const stream = streams[group * names.length + column]
        if (stream === 0) continue
        if (typeof stream !== 'number' || widths[stream - 1] !== 0 || counts[stream - 1] !== 4)
          throw Error(key + ' invalid ' + field + ' stream in record ' + (group + 1))
        actual += 4
      }
      if (actual !== expected) throw Error(key + ' expected ' + expected + ' slots in ' + field + ', found ' + actual)
    }
    for (let group = geometryCount; group < groups; group++) {
      if (streams[group * names.length + column] !== 0) throw Error('Unexpected shared bird list ' + field)
    }
  }
}

// compact.py reserves four bird slots on every page. the shared simulation survives page replacement.
export function certifiedCompactClones(project: Json, compaction: Json, prototype: boolean, bytes: Buffer): number[] {
  const keys = prototype ? PROTOTYPE_MAPS : SK_MAPS
  const pools = presentationPools('scratch', false)
  const active = pools.total + 4
  const total = active * 2 + 2 + 1
  const expected = Object.fromEntries(keys.map(key => [key, {pools, active, transition: active, selector: 2, simulations: 1, total}]))
  if (compaction.prototype !== prototype || !isDeepStrictEqual(compaction.maps, keys) ||
      !isDeepStrictEqual(Object.keys(compaction.clones ?? {}), keys) ||
      !isDeepStrictEqual(compaction.clones, expected) || total > BUILD_LIMITS.clones)
    throw Error('Invalid compact &K map clone budgets')
  const zones = SK_ZONES.filter(zone => keys.some(key => key.startsWith(zone.id + '/')))
  checkPagedBirds(project, compaction, keys, bytes)
  checkArchiveClones(project, {zones, zoneId: 'sk', acts: [1, 2], profile: 'scratch'})
  return keys.map(key => expected[key].total)
}
