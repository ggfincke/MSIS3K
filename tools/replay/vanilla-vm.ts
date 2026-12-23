// tools/replay/vanilla-vm.ts
// a headless scratch-vm 15.1 in node w/ stubs for the turbowarp gallery extensions, used by count-blocks

import {createRequire} from 'node:module'
import {resolve, dirname, join} from 'node:path'
import {toolkit} from '../core/toolkit-root.mjs'
import {onePassTimer} from '../core/archive-settings.mjs'

const require = createRequire(join(toolkit, 'package.json'))
// the package's node entry is the dist bundle, which throws ENOENT for a stylesheet, so load its source tree instead
const vmSource = resolve(dirname(require.resolve('@scratch/scratch-vm')), '../../src')
const VirtualMachine = require(join(vmSource, 'virtual-machine.js'))
const Sequencer = require(join(vmSource, 'engine/sequencer.js'))
const log = require(join(vmSource, 'util/log.js'))
const BlockType = require(join(vmSource, 'extension-support/block-type.js'))
const JSZip = require('jszip')

// this vm stubs the gallery extensions: no pad, empty storage & no-op clips (rendering is not proven here)
// each opcode lists its block type & the value it reports
const STUBS: Record<string, Record<string, [string, unknown?]>> = {
  Gamepad: {gamepadConnected: [BlockType.BOOLEAN, false], buttonDown: [BlockType.BOOLEAN, false], buttonValue: [BlockType.REPORTER, 0], axisValue: [BlockType.REPORTER, 0], axisDirection: [BlockType.REPORTER, 0], axisMagnitude: [BlockType.REPORTER, 0], rumble: [BlockType.COMMAND], setAxisDeadzone: [BlockType.COMMAND]},
  localstorage: {get: [BlockType.REPORTER, ''], set: [BlockType.COMMAND], remove: [BlockType.COMMAND], removeAll: [BlockType.COMMAND], whenChanged: [BlockType.EVENT], setProjectId: [BlockType.COMMAND]},
  xeltallivclipblend: {setClipbox: [BlockType.COMMAND], clearClipbox: [BlockType.COMMAND]},
}

// a compatibility-mode vm whose extension manager answers the gallery extensions' urls w/ the stubs
export function createVanillaVm () {
  const vm = new VirtualMachine()
  vm.setCompatibilityMode(true)
  const manager = vm.extensionManager, loadExtensionURL = manager.loadExtensionURL.bind(manager)
  manager.loadExtensionURL = (id: string) => {
    if (!Object.hasOwn(STUBS, id)) return loadExtensionURL(id)
    if (manager.isExtensionLoaded(id)) return Promise.resolve()
    const blocks = Object.entries(STUBS[id])
    const stub: Record<string, unknown> = {getInfo: () => ({id, name: id, blocks: blocks.map(([opcode, [blockType]]) => ({opcode, blockType, text: opcode}))})}
    for (const [opcode, [blockType, value]] of blocks) if (blockType !== BlockType.EVENT) stub[opcode] = () => value
    manager._loadedExtensions.set(id, manager._registerInternalExtension(stub))
    return Promise.resolve()
  }
  return vm
}

// * scratch-vm lets wall time decide how much a step runs, so a slow step drifts the replay off its tape; a stepped run
// takes one pass per step at the frame time & warp loops never yield on time. why: tools/NOTES.md#stepDeterministically
// ! WARP_TIME is a static of the vm's one Sequencer class, so this holds for every vm in the process
export function stepDeterministically (runtime: {currentStepTime: number | null, sequencer: {timer: unknown}}, framerate: number) {
  runtime.currentStepTime = 1000 / framerate
  runtime.sequencer.timer = onePassTimer(runtime)
  Object.defineProperty(Sequencer, 'WARP_TIME', {get: () => Infinity, configurable: true})
}

// w/o storage the vm logs a warning per costume & sound, and the pen extension warns per missing translation, so the load
// alone runs w/ the vm logger at error level & console.warn muted
// * this vm has no storage, so it never reads an asset or decodes a sound: it loads project.json alone, each flac sound
// relabelled wav for scratch-parser's schema (archives built before the mp3 label, as the gate's pre ones, ship flac)
export async function loadQuietly (vm: {loadProject: (json: string) => Promise<void>}, bytes: Uint8Array) {
  const file = (await JSZip.loadAsync(bytes)).file('project.json')
  if (!file) throw new Error('The archive holds no project.json')
  const project = JSON.parse(await file.async('string'))
  for (const target of project.targets) for (const sound of target.sounds) if (sound.dataFormat === 'flac') sound.dataFormat = 'wav'
  const minLevel = log.settings.minLevel, warn = console.warn
  log.settings.minLevel = 5
  console.warn = () => {}
  try { await vm.loadProject(JSON.stringify(project)) } finally { log.settings.minLevel = minLevel; console.warn = warn }
}
