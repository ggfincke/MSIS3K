// tools/replay/reach-check.mjs
// check that no observe trace of a zone drew a terrain cell whose wet art the build prunes to its dry entry

import '../verify/entry.ts'
import {pythonEnv} from '../core/toolkit-root.mjs'
import {readFile, readdir} from 'node:fs/promises'
import {join, resolve} from 'node:path'
import {execFileSync} from 'node:child_process'
import {root, ir} from '../core/toolkit.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {OBSERVE_OUT_VERSION} from './tape.mjs'
import {ARCHIVE_LIMITS} from '../core/limits.mjs'
import {BLEND_SNAP,PROFILES} from '../core/engine.mjs'

// usage: node tools/replay/reach-check.mjs --traces DIR [--zone hydrocity] [--cell 32]; reads the new archive's trace
// (traces[0]) of every <zone>-*.json observe output in DIR & exits 1 when any drawn cell picks a pruned slot or no
// active viewport cells were examined. the water tables & chunk layouts come from engine/compose.py --water
const args = {}
const allowed = new Set(['traces', 'zone', 'cell'])
for (let i = 2; i < process.argv.length; i += 2) {
  const name = process.argv[i]?.slice(2), value = process.argv[i + 1]
  if (!process.argv[i]?.startsWith('--') || !allowed.has(name) || value === undefined || value.startsWith('--') || Object.hasOwn(args, name)) throw new Error('Use --traces DIR and optional --zone and --cell pairs')
  args[name] = value
}
if (!args.traces) throw new Error('--traces names the folder of observe outputs')
const zone = args.zone ?? 'hydrocity'
// the terrain grid in px (the cell tables' cellSize): the passes' columns & rows and the wet test follow it, and a cell
// takes its chunk id from the 128 px layout at its chunk row & column
const cell = Number(args.cell ?? 32)
if (!Number.isInteger(cell) || cell < 1 || 128 % cell) throw new Error('--cell must divide 128')
const k = 128 / cell
// * reach is python's own rule (engine/world/water.py water_reach_cells), by view half width & act: the cells chunk id * k +
// cell row that can show wet art, so a trace is checked against what the build pruned by, not a copy of it
const halves = [...new Set(Object.values(PROFILES).map(profile => profile.halfWidth))]
const {water, maps, reach: reachCells} = JSON.parse(execFileSync('uv', ['run', 'engine/compose.py', '--water', zone, '--half-widths', halves.join(','), '--cell', String(cell)], {env: pythonEnv, cwd: root, encoding: 'utf8', maxBuffer: 2 ** 28}))
if (!water) throw new Error('zones/' + zone + ' has no water table')
const reachSets = new Map()
function reachOf (half) {
  if (!reachCells[half]) throw new Error('No profile has a view ' + 2 * half + ' px wide')
  if (!reachSets.has(half)) reachSets.set(half, Object.fromEntries(Object.entries(reachCells[half]).map(([act, cells]) => [act, new Set(cells)])))
  return reachSets.get(half)
}

// an archive's viewport from its turbowarp settings, as the observer reads it
const views = new Map()
async function viewOf (path) {
  if (!views.has(path)) {
    const project = await ir.ProjectIR.fromSb3(await readFile(path), {limits: ARCHIVE_LIMITS})
    const settings = archiveSettings(project.json.targets.find(target => target.isStage))
    views.set(path, {width: settings.width, height: settings.height})
  }
  return views.get(path)
}

const dir = resolve(args.traces)
const multiManifest = await readFile(join(root, 'zones', 'multi', 'manifest.json'), 'utf8').then(JSON.parse, () => null)
const multiZoneIndex = multiManifest?.zones ? multiManifest.zones.findIndex(entry => entry.id === zone) + 1 : 0
// a held tape can cross into another zone before its last tick
const multiPrefixes = ['multi-', ...(multiManifest?.zones ?? []).map(entry => entry.id + '-multi-')]
const isMulti = name => multiPrefixes.some(prefix => name.startsWith(prefix))
const files = (await readdir(dir)).filter(name =>
  (name.startsWith(zone + '-') || (multiZoneIndex > 0 && isMulti(name))) && name.endsWith('.json')).sort()
const total = {files: 0, ticks: 0, cells: 0, wet: 0, violations: 0}
for (const file of files) {
  const {version, summary, traces} = JSON.parse(await readFile(join(dir, file), 'utf8'))
  if (version !== OBSERVE_OUT_VERSION) throw new Error(file + ' is not a version ' + OBSERVE_OUT_VERSION + ' observe output')
  const trace = traces?.[0]
  if (!trace?.initial?.vars || !Array.isArray(trace.ticks) || !trace.ticks.length || !summary?.runs?.[0]?.path) {
    throw new Error(file + ' is missing a complete trace')
  }
  if (typeof summary.ticks === 'number' && !(trace.ticks.at(-1)?.t >= summary.ticks)) {
    throw new Error(file + ' trace ends at tick ' + trace.ticks.at(-1)?.t + ', before tape end ' + summary.ticks)
  }
  const {width, height} = await viewOf(summary.runs[0].path), half = width / 2
  // the passes' own column & row spans (engine/world/terrain.py terrain_passes)
  const columns = Math.ceil(width / cell) + 1, viewRows = Math.ceil(height / cell) + 1
  const reach = reachOf(half)
  const vars = {...trace.initial.vars}
  const seen = {ticks: 0, cells: 0, wet: 0, violations: []}
  const isMultiFile = isMulti(file)
  // * a 30 fps or display-rate trace skips ticks, so each row names its own tick as row.t
  for (const row of trace.ticks) {
    const previous = {...vars}
    Object.assign(vars, row.v ?? {})
    if (vars.mode_active !== undefined && Number(vars.mode_active) !== 1) continue
    if (multiZoneIndex > 0 && vars.s3k_zone_index !== undefined && Number(vars.s3k_zone_index) !== multiZoneIndex) continue
    seen.ticks++
    const act = Number(vars.s3k_act ?? 1), {layout, widthChunks} = maps[act], {fill = []} = water[act]
    const value = (state, name) => Number(state[name])
    // a display-rate archive draws each frame between the last two ticks unless the act changed or a value moved by
    // the blend's snap or more (engine/game.py _interpolation), so a tick's span widens back to the previous tick's
    // camera & water line below it
    const span = name => {
      const now = value(vars, name), before = value(previous, name)
      const sameZone = vars.s3k_zone_index === undefined || Number(previous.s3k_zone_index) === Number(vars.s3k_zone_index)
      return sameZone && Number(previous.s3k_act ?? 1) === act && Math.abs(now - before) < BLEND_SNAP ? [Math.min(now, before), Math.max(now, before)] : [now, now]
    }
    const [xLow, xHigh] = span('camera_x'), [yLow, yHigh] = span('camera_y'), [wLow, wHigh] = span('s3k_water_visual_y')
    if (![xLow, xHigh, yLow, yHigh, wLow, wHigh].every(Number.isFinite)) {
      throw new Error(file + ' tick ' + row.t + ' is missing finite camera/water trace scalars')
    }
    const c0 = Math.floor((xLow - half) / cell), c1 = Math.floor((xHigh - half) / cell) + columns - 1
    const r0 = Math.floor((-yHigh - height / 2) / cell), r1 = Math.floor((-yLow - height / 2) / cell) + viewRows - 1
    const rows = layout.length / widthChunks * k
    for (let r = Math.max(0, r0); r <= Math.min(rows - 1, r1); r++) for (let c = Math.max(0, c0); c <= c1; c++) {
      const chunkRow = Math.floor(r / k), chunkColumn = Math.floor(c / k)
      if (chunkColumn >= widthChunks && !fill.length) continue
      // the columns past the map's edge draw the act's fill chunks, its water table's fill (hydrocity act 1's arena
      // wall bricks, zones/hydrocity/world/world.py)
      const id = chunkColumn >= widthChunks ? fill[(chunkRow + chunkColumn) % fill.length] : layout[chunkRow * widthChunks + chunkColumn]
      seen.cells++
      // the cell is wet at either end of the water line's span (the line sits at y = -s3k_water_visual_y) once its
      // top sits at or below the line; the shallower end wets the most
      if (r * cell < -wHigh) continue
      seen.wet++
      if (!reach[act].has(id * k + r % k)) seen.violations.push({tick: row.t, act, id, row: r, column: c, line: -value(vars, 's3k_water_visual_y')})
    }
  }
  if (isMultiFile && !seen.ticks) continue
  console.log(file + ': ' + seen.ticks + ' ticks, ' + seen.cells + ' cells, ' + seen.wet + ' wet, ' + seen.violations.length + ' pruned slots drawn' + (seen.violations.length ? ' ' + JSON.stringify(seen.violations.slice(0, 5)) : ''))
  total.files++
  for (const key of ['ticks', 'cells', 'wet']) total[key] += seen[key]
  total.violations += seen.violations.length
}
console.log('total: ' + JSON.stringify({...total, wetSlotsChecked: total.wet > 0}))
if (!total.files) console.error('no observe trace of ' + zone + ' in ' + dir)
else if (!total.cells) console.error('no active viewport cells examined')
if (total.violations || !total.cells) process.exitCode = 1
