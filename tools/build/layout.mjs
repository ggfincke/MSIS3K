// tools/build/layout.mjs
// place each target's top-level stacks in responsibility columns so the editor never piles them at (0,0)

import {TILE_COLLISION} from '../core/engine.mjs'

// rough scratch block metrics; stacks only need generous, non-overlapping slots, not pixel-exact sizes
const ROW = 48, ARM = 24, ELSE = 32, HAT = 80, GAP = 96, COLUMN_GAP = 160, INDENT = 16, CHAR = 8
const REPORTER_LAYER = 16, NOTE_HEIGHT = 180, NOTE_WIDTH = 360, NOTE_GAP = 40
// the workspace parser bounds each root coordinate, including the space reserved for its note
const MAX_WORKSPACE_COORDINATE = 1_000_000
// native editor layout (opt-in): a note grows to show its whole text, NOTE_CHAR px a character & NOTE_LINE px a line
// inside NOTE_CHROME px of title bar & padding
const NOTE_CHAR = 9, NOTE_LINE = 23, NOTE_CHROME = 68, NOTE_MIN_HEIGHT = 156
// the toolkit's WORKSPACE_EDITOR_SOURCE_PATH_V2, the sidecar a native editor build adds to its typed sources
export const EDITOR_SOURCE_PATH = 'workspace-editor.json'

const sequenceOf = (node, name) => node.inputs?.find((input) => input.name === name)?.value?.value?.blocks
const valueWidth = (value, ctx) => {
  if (value?.valueKind === 'literal') return 16 + String(value.value).length * CHAR
  if (value?.valueKind === 'entity') return 24 + String(value.value.id).length * CHAR
  if (value?.valueKind === 'block') return nodeWidth(value.value, ctx)
  return 0
}
const valuesOf = (node) => [...(node.inputs ?? []), ...(node.arguments ?? [])]
// * default mode sizes calls by procedure id & keeps every placement the reference archives hold; native mode
// sizes them by their visible label & names parameter reporters by their signature
const callLabel = (id, ctx) => ctx.native ? ctx.labels.get(id) ?? id : id
const parameterName = (id, ctx) => ctx.native ? ctx.parameters.get(ctx.owner + '\0' + id) ?? id : id
function nodeWidth (node, ctx) {
  if (node.nodeKind === 'parameterReporter') return 24 + parameterName(node.parameterId, ctx).length * CHAR
  if (node.nodeKind === 'procedureCall') return 24 + callLabel(node.procedureId, ctx).length * CHAR + (node.arguments ?? []).reduce((n, argument) => n + valueWidth(argument.value, ctx), 0)
  const fields = (node.fields ?? []).reduce((n, field) => n + valueWidth(field.value.valueKind === 'enum' ? {valueKind: 'literal', value: field.value.value} : field.value, ctx), 0)
  const inputs = (node.inputs ?? []).filter((input) => input.value?.valueKind !== 'statementSequence').reduce((n, input) => n + valueWidth(input.value, ctx), 0)
  return 16 + node.opcode.length * CHAR / 2 + fields + inputs
}

// nested reporter sockets expand the surrounding statement on both sides
function reporterDepth (node) {
  let depth = 0
  for (const {value} of valuesOf(node)) {
    if (value.valueKind === 'block') depth = Math.max(depth, 1 + reporterDepth(value.value))
  }
  return depth
}

// a statement's localAlias & its reporters' all sit at the statement's row offset
function recordAnchors (node, offset, anchors) {
  if (node.localAlias !== undefined && !anchors.has(node.localAlias)) anchors.set(node.localAlias, offset)
  for (const {value} of valuesOf(node)) if (value?.valueKind === 'block') recordAnchors(value.value, offset, anchors)
}

// c-blocks add their arms and nested rows; the widest statement sets the stack width
function measure (blocks, depth, ctx, top = 0) {
  let height = 0, width = 0
  for (const node of blocks) {
    width = Math.max(width, depth * INDENT + nodeWidth(node, ctx))
    if (ctx.anchors) recordAnchors(node, top + height, ctx.anchors)
    height += ROW + REPORTER_LAYER * reporterDepth(node)
    const sequences = ['SUBSTACK', 'SUBSTACK2'].map((name) => sequenceOf(node, name)).filter(Boolean)
    for (const [index, sequence] of sequences.entries()) {
      if (index) height += ELSE
      const size = measure(sequence, depth + 1, ctx, top + height)
      height += size.height
      width = Math.max(width, size.width)
    }
    if (sequences.length) height += ARM
  }
  return {height, width}
}
const stackOf = (entry) => entry.file.kind === 'procedure' ? entry.file.body.blocks : [entry.file.root.hat, ...(entry.file.root.body?.blocks ?? [])]

// a definition hat shows its label fragments & one reporter per parameter
const hatWidth = (signature) => 24 + signature.parts.reduce((n, part) => n + 8 + (part.kind === 'label' ? part.text.length * CHAR : 24 + part.name.length * CHAR), 0)

// the visible call label & parameter names of every procedure among the entries
function signatureContext (entries, native) {
  const labels = new Map(), parameters = new Map()
  for (const entry of entries) {
    if (entry.file.kind !== 'procedure') continue
    labels.set(entry.id, entry.file.signature.parts.filter((part) => part.kind === 'label').map((part) => part.text).join(' '))
    for (const part of entry.file.signature.parts) if (part.kind === 'parameter') parameters.set(entry.id + '\0' + part.localKey, part.name)
  }
  return {native, labels, parameters, owner: null, anchors: null}
}

// an entry's stack size & (native) each anchored note's row offset by localAlias
function sizeOf (entry, ctx) {
  ctx.owner = entry.id
  ctx.anchors = ctx.native && entry.editorAnchoredComments?.length ? new Map() : null
  const size = measure(stackOf(entry), 0, ctx)
  const width = ctx.native && entry.file.kind === 'procedure' ? Math.max(size.width, hatWidth(entry.file.signature)) : size.width
  return {width, height: size.height, anchors: ctx.anchors}
}

// greedy word wrap at the note's width; a word longer than a line takes as many lines as it fills
function wrappedLines (text, perLine) {
  let lines = 0
  for (const paragraph of text.split('\n')) {
    let used = 0
    lines++
    for (const word of paragraph.split(' ').filter(Boolean)) {
      const joined = used ? used + 1 + word.length : word.length
      if (joined <= perLine) { used = joined; continue }
      const extra = Math.ceil(word.length / perLine) - 1
      lines += (used ? 1 : 0) + extra
      used = word.length - extra * perLine
    }
  }
  return lines
}
// a note's stored size: the fixed default, or in native mode tall enough to show its whole text expanded
const noteSize = (text, ctx) => ctx.native ? {width: NOTE_WIDTH, height: Math.max(NOTE_MIN_HEIGHT, NOTE_CHROME + NOTE_LINE * wrappedLines(text, Math.floor((NOTE_WIDTH - 16) / NOTE_CHAR)))} : {width: NOTE_WIDTH, height: NOTE_HEIGHT}

// native notes on body blocks sit right of the stack at their block's row, pushed down past the note above
function placeAnchored (entry, size, x, y, ctx) {
  const left = x + size.width + NOTE_GAP
  let floor = -Infinity, bottom = y
  entry.editorAnchoredWorkspace = entry.editorAnchoredComments.map(({anchor, text}) => {
    const offset = size.anchors.get(anchor)
    if (offset === undefined) throw new Error('Editor note anchor '+anchor+' names no localAlias in '+entry.id)
    const note = noteSize(text, ctx), top = Math.max(y + (entry.file.kind === 'procedure' ? HAT : 0) + offset, floor)
    floor = top + note.height + NOTE_GAP
    bottom = top + note.height
    return {anchor, text, x: left, y: top, ...note}
  })
  return {right: left + NOTE_WIDTH, bottom}
}

// the rightmost edge an already placed entry reaches, its notes included
function rightEdge (entry, ctx) {
  let right = entry.file.workspace.x + sizeOf(entry, ctx).width
  const note = entry.editorCommentWorkspace
  right = Math.max(right, note ? note.x + (ctx.native ? entry.editorCommentSize?.width ?? NOTE_WIDTH : NOTE_WIDTH) : 0)
  if (ctx.native) for (const anchored of entry.editorAnchoredWorkspace ?? []) right = Math.max(right, anchored.x + anchored.width)
  return right
}

// columns run left to right in the given order; each column stacks its entries top to bottom
// * native (opt-in) sizes calls by label, hats by signature & notes by their text, & places notes on body blocks;
// the default keeps the reference placements
export function layoutColumns (columns, retained = [], {native = false} = {}) {
  const ctx = signatureContext([...columns.flat(), ...retained], native)
  let x = 0
  for (const entry of retained) x = Math.max(x, rightEdge(entry, ctx) + COLUMN_GAP)
  for (const entries of columns) {
    let y = 0, width = 0
    for (const entry of entries) {
      const size = sizeOf(entry, ctx)
      const note = entry.editorComment ? noteSize(entry.editorComment, ctx) : null
      if (y + (note ? note.height + NOTE_GAP : 0) > MAX_WORKSPACE_COORDINATE) {
        x += width + COLUMN_GAP
        y = 0
        width = 0
      }
      if (x > MAX_WORKSPACE_COORDINATE) throw new RangeError('No workspace column available for ' + entry.id)
      if (note) {
        entry.editorCommentWorkspace = {x: x + NOTE_GAP, y}
        if (native) entry.editorCommentSize = note
        y += note.height + NOTE_GAP
        width = Math.max(width, NOTE_GAP + note.width)
      }
      entry.file.workspace = {x, y}
      let bottom = y + HAT + size.height
      if (size.anchors) {
        const placed = placeAnchored(entry, size, x, y, ctx)
        bottom = Math.max(bottom, placed.bottom)
        width = Math.max(width, placed.right - x)
      }
      y = bottom + GAP
      width = Math.max(width, size.width)
    }
    if (entries.length) x += width + COLUMN_GAP
  }
}

// one target definition's notes for the editor sidecar, scripts then procedures in source order: a root note per
// entry & (native) each note anchored on a body block, at the places layoutColumns gave them
export function editorNotes (definition) {
  return ['scripts', 'procedures'].flatMap((category) => (definition[category] ?? []).flatMap((entry) => {
    const owner = {targetId: definition.id, ownerKind: category === 'scripts' ? 'script' : 'procedure', ownerId: entry.id}
    const root = entry.editorComment ? [{...owner, text: entry.editorComment, layout: {...entry.editorCommentWorkspace, ...(entry.editorCommentSize ?? {width: NOTE_WIDTH, height: NOTE_HEIGHT}), minimized: false}}] : []
    return [...root, ...(entry.editorAnchoredWorkspace ?? []).map(({anchor, text, x, y, width, height}) => ({...owner, anchor, text, layout: {x, y, width, height, minimized: false}}))]
  }))
}

// the sidecar's bytes: turbowarp's settings (the stage comment the compiler then writes) & every target's notes
export const editorSource = (notes, settings) => Buffer.from(JSON.stringify({schemaVersion: 1, kind: 'workspace-editor', ...(settings ? {turboWarpSettings: {settings}} : {}), ...(notes.length ? {notes} : {})}) + '\n')

// the simulation's columns from its factories: session, camera, player moves, tile collision, objects, machinery & boss;
// an object procedure's group follows its id
const objectGroup = (id) => /boss/.test(id) ? 'boss' : /machinery|controlled|conveyor|player_pose/.test(id) ? 'machinery' : 'objects'
const tileCollision = (p) => TILE_COLLISION.includes(p.id)
export const simulationColumns = ({game, presentation, physics, objects}) => [
  [...game.scripts, ...game.procedures.filter((p) => !p.id.startsWith('camera_'))],
  [...game.procedures.filter((p) => p.id.startsWith('camera_')), ...presentation.procedures],
  physics.procedures.filter((p) => !tileCollision(p)),
  physics.procedures.filter(tileCollision),
  ...['objects', 'machinery', 'boss'].map((group) => objects.procedures.filter((p) => objectGroup(p.id) === group)),
]
