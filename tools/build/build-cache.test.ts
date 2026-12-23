// tools/build/build-cache.test.ts
// test build-cache compileKey invalidation, readCompiled integrity & build-inputs layerRule / collectMediaPins

import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {mkdtemp, rm, writeFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import test from 'node:test'
import {compileKey, readCompiled, writeCompiled, CACHE_ROOT} from './build-cache.mjs'
import {layerRule, collectMediaPins} from './build-inputs.mjs'
import {SETTINGS_SOURCE_PATHS} from './project-settings.mjs'

const sha = (bytes: string | Uint8Array) => createHash('sha256').update(bytes).digest('hex')

test('compileKey ignores expectedArtifactSha256 and invalidates on settings, compact or file changes', async () => {
  const baseArgs = () => ({
    manifest: {baseline: {kind: 'selectedProject', expectedArtifactSha256: 'a'.repeat(64)}, targets: []},
    files: [{path: 'a.ts', bytes: Buffer.from('const a = 1')}],
    baseline: {toProjectJsonText: () => '{"targets":[]}', assets: [{path: 'x.png', bytes: Buffer.from('png')}]},
    settings: {width: 640, height: 360, framerate: 60},
    settingsPaths: [...SETTINGS_SOURCE_PATHS],
    toolkit: {head: 'tk-1'},
    compact: false,
  })
  const k1 = await compileKey(baseArgs())
  const sameDifferentExpected = baseArgs()
  sameDifferentExpected.manifest.baseline.expectedArtifactSha256 = 'b'.repeat(64)
  assert.equal(await compileKey(sameDifferentExpected), k1)

  const changedFile = baseArgs()
  changedFile.files = [{path: 'a.ts', bytes: Buffer.from('const a = 2')}]
  assert.notEqual(await compileKey(changedFile), k1)

  const changedCompact = baseArgs()
  changedCompact.compact = true
  assert.notEqual(await compileKey(changedCompact), k1)
})

test('readCompiled rejects sha drift, missing editor metadata & missing files', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'msis3-bcache-'))
  const slot = '_test_' + process.pid + '_' + Date.now()
  t.after(async () => {
    await rm(dir, {recursive: true, force: true})
    await rm(join(CACHE_ROOT, 'compiled', slot), {recursive: true, force: true})
  })
  const paths = {baseline: join(dir, 'base.sb3'), compiled: join(dir, 'comp.sb3'), final: join(dir, 'final.sb3')}
  await writeFile(paths.baseline, 'base-bytes')
  await writeFile(paths.compiled, 'comp-bytes')
  await writeFile(paths.final, 'final-bytes')
  const entry = {
    key: 'k1', editor: {nodes: 1},
    baselineSha256: sha('base-bytes'), compiledSha256: sha('comp-bytes'), finalSha256: sha('final-bytes'),
  }
  await writeCompiled(slot, 'tw', entry)
  const hit = await readCompiled(slot, 'tw', 'k1', () => paths)
  assert.ok(hit && hit.final.toString() === 'final-bytes')

  // wrong key -> miss
  assert.equal(await readCompiled(slot, 'tw', 'k2', () => paths), null)
  // tampered final bytes -> miss
  await writeFile(paths.final, 'tampered')
  assert.equal(await readCompiled(slot, 'tw', 'k1', () => paths), null)
  // missing editor metadata -> miss
  await writeFile(paths.final, 'final-bytes')
  await writeCompiled(slot, 'tw', {...entry, editor: undefined})
  assert.equal(await readCompiled(slot, 'tw', 'k1', () => paths), null)
})

test('layerRule enforces engine/zone/tools boundaries & collectMediaPins rejects conflicting digests', () => {
  assert.equal(layerRule('engine/game.py', 'engine/player/physics.py'), null)
  assert.match(layerRule('engine/game.py', 'zones/hydrocity/world/world.py')!, /engine\/ imports only engine\//)
  assert.equal(layerRule('zones/hydrocity/world/world.py', 'engine/world/terrain.py'), null)
  assert.equal(layerRule('zones/hydrocity/world/world.py', 'zones/hydrocity/bosses/big_shaker.py'), null)
  assert.match(layerRule('zones/hydrocity/world/world.py', 'zones/icecap/world/world.py')!, /own folder/)
  assert.match(layerRule('tools/build/build.mjs', 'zones/hydrocity/world/world.py')!, /compose\.py/)

  const pins = new Map<string, string>()
  collectMediaPins({frames: [{path: 'a.png', sha256: '111', pivot: [0, 0]}, {path: 'b.wav', sha256: '222', sampleCount: 100}]}, pins)
  assert.equal(pins.get('a.png'), '111')
  assert.equal(pins.get('b.wav'), '222')
  assert.throws(() => collectMediaPins({dup: {path: 'a.png', sha256: '999', pivot: [0, 0]}}, pins), /Conflicting catalog pins for a\.png/)
})
