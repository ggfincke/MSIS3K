// tools/replay/replay-profile.ts
// MSIS3's replay profile for the toolkit tape runner: the clock, extensions, storage, pad & probe names its archives use

import {fileURLToPath} from 'node:url'
import {VIEW, SETTINGS_MARKER} from '../core/engine.mjs'
import {EXTENSIONS, STORAGE_KEY} from '../core/turbowarp-extensions.mjs'
import {PAD_BUTTONS, PAD_AXES} from './tape.mjs'

const root = new URL('../../', import.meta.url)

// the toolkit's ReplayProfileV1 (packages/runner tape-profile.ts); the runner loads this module's default export
// * values mirror tools/replay/stepper-browser.mjs & tools/replay/observer-browser.mjs, which stay the oracle for every field
export default {
  schemaVersion: 1,
  id: 'msis3',
  tickRate: VIEW.tickRate,
  settingsMarker: SETTINGS_MARKER,
  // fits the widest (21:9, 840x360) stage
  viewport: {width: 880, height: 480},
  extensions: EXTENSIONS.map(entry => ({id: entry.id, url: entry.url, route: entry.route, file: fileURLToPath(new URL(entry.file, root)), sha256: entry.sha256})),
  storageKey: STORAGE_KEY,
  randomSeed: 1,
  pad: {buttons: PAD_BUTTONS, axes: PAD_AXES, id: 'observe tape pad'},
  keys: {left: 'ArrowLeft', right: 'ArrowRight', up: 'ArrowUp', down: 'ArrowDown', space: ' ', enter: 'Enter'},
  // the display-rate clock (engine hfr profiles) & the one custom block allowed to read the project timer
  displayClock: {tick: 'hfr_tick', frame: 'hfr_frame', frameTicks: 'hfr_frame_ticks', swapped: 'hfr_swapped', timerProcedures: ['hfr clock']},
  // a display-rate archive draws at its blended camera, a fixed-rate one at its camera
  cameraVariables: [['hfr_blend_camera_x', 'camera_x'], ['hfr_blend_camera_y', 'camera_y']],
  summaryVariables: ['mode', 'player_x', 'player_y', 'vx', 'vy', 'grounded', 'rings', 'deaths', 'stage_ticks'],
  maxIdleFrames: 1000,
  // observe's window w/o snapshots: 7 ticks a sample over 16 samples
  windowTicks: 112,
}
