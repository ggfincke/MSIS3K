// tools/release/verify-hydrocity-save.ts
// play the covered release in scratch-vm and check the saved project after reopening

import '../verify/entry.ts'
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {basename, join, resolve} from 'node:path'
import {applyEvent} from '../core/archive-settings.mjs'
import {checkSiteLimits, COMPACT_PACK_OPTIONS, largestAsset} from '../compact/compact-scratch-upload.ts'
import {projectSonicOnlyTape} from '../gate/gate-policy.mjs'
import {ARCHIVE_LIMITS} from '../core/limits.mjs'
import {normalizeTape} from '../replay/tape.mjs'
import {TIERS} from '../core/tiers.mjs'
import {media, root, sha} from '../core/toolkit.mjs'
import {createVanillaVm, loadQuietly, stepDeterministically} from '../replay/vanilla-vm.ts'

if (process.argv.length !== 3) throw Error('Use node tools/release/verify-hydrocity-save.ts RELEASE_DIRECTORY')
const folder = resolve(process.argv[2])
const {archive} = JSON.parse(await readFile(join(folder, 'release.json'), 'utf8'))
assert.equal(archive.file, basename(archive.file))
const bytes = await readFile(join(folder, archive.file))
assert.equal(bytes.length, archive.byteLength)
assert.equal(sha(bytes), archive.sha256)
const {assets} = await media.unpackSb3(bytes, {limits: ARCHIVE_LIMITS})
const largest = largestAsset(assets)
const limit = TIERS.site.hostLimits.projectJsonSentBytes!

async function open (source: Uint8Array) {
  const vm = createVanillaVm()
  await loadQuietly(vm, source)
  const stage = vm.runtime.getTargetForStage()
  const value = (name: string) => stage.lookupVariableByNameAndType(name, '').value
  const cover = vm.runtime.targets.find((target: {getName(): string}) => target.getName() === 'Thumbnail')
  assert.equal(cover?.visible, true)
  assert.equal(cover.getCostumes()[0].name, 'Hydrocity cover')
  return {vm, stage, cover, value}
}

// scratch reuses the installed media and saves the live lists, variables and sprite state
async function checkSave (session: Awaited<ReturnType<typeof open>>) {
  const project = session.vm.toJSON()
  const saved = Buffer.byteLength(project)
  checkSiteLimits(saved, largest)
  const reopened = await open(await media.packSb3(project, assets, COMPACT_PACK_OPTIONS))
  for (const name of ['s3k_act', 'mode', 'score', 'lives', 'deaths']) {
    assert.equal(reopened.value(name), session.value(name), 'reopened ' + name)
  }
  const nextSave = Buffer.byteLength(reopened.vm.toJSON())
  checkSiteLimits(nextSave, largest)
  return {saved, nextSave, headroom: limit - Math.max(saved, nextSave)}
}

async function play (name: string, act: number, mode: string, deaths: number) {
  const source = JSON.parse(await readFile(join(root, 'zones/hydrocity/tapes', name + '.json'), 'utf8'))
  const tape = normalizeTape(projectSonicOnlyTape(source, name).tape)
  const session = await open(bytes)
  const {vm, stage, cover, value} = session
  vm.runtime.start()
  vm.greenFlag()
  vm.runtime.quit()
  stepDeterministically(vm.runtime, 30)
  const played = new Set<number>()
  for (let tick = 1; tick <= tape.ticks; tick += 2) {
    for (const input of [tick, tick + 1]) {
      for (const event of tape.events[input] ?? []) applyEvent(vm, stage, event)
    }
    vm.runtime._step()
    await new Promise<void>(resolve => setImmediate(resolve))
    if (value('mode') === 'play') played.add(Number(value('s3k_act')))
  }
  const result = {name, played: [...played], act: Number(value('s3k_act')), mode: value('mode'), deaths: Number(value('deaths'))}
  assert.ok(played.has(act), JSON.stringify(result))
  assert.equal(result.act, act, JSON.stringify(result))
  assert.equal(result.mode, mode, JSON.stringify(result))
  assert.equal(result.deaths, deaths, JSON.stringify(result))
  assert.equal(cover.visible, false)
  vm.stopAll()
  const show = cover.blocks.getScripts().find((id: string) => cover.blocks.getBlock(id).opcode === 'looks_show')
  assert.ok(show)
  vm.runtime._pushThread(show, cover, {stackClick: true})
  vm.runtime._step()
  return {...result, ...await checkSave(session)}
}

const fresh = await checkSave(await open(bytes))
const samples = [
  await play('act1-death-respawn', 1, 'play', 1),
  await play('act1-boss-skip', 2, 'play', 0),
  await play('act2-boss', 2, 'clear', 0),
  await play('act1-fans', 1, 'play', 0),
  await play('act1-ring-lives', 1, 'play', 0),
  await play('act2-machinery', 2, 'play', 0),
  await play('act2-snake', 2, 'play', 0),
  await play('act2-wall-chase', 2, 'play', 0),
]
assert.deepEqual(samples[1].played, [1, 2])
console.log(JSON.stringify({archive, limit, largest, fresh, samples}, null, 2))
