// tools/core/archive-settings.mjs
// read a loaded archive's turbowarp settings, step it one sequencer pass a step & apply one tape event, shared by the harness tools & their browser pages

import {SETTINGS_MARKER} from './engine.mjs'
import {normalizeTape} from '../replay/tape.mjs'

// timing players can apply key and scalar events only, so reject unsupported routes before loading the player
export function normalizeTimingTape (input, options) {
  const tape = normalizeTape(input, options)
  for (const [tick, events] of Object.entries(tape.events)) {
    if (events.some(event => event.pad)) throw new Error('Timing does not support pad events (tick ' + tick + ')')
  }
  return tape
}

// the settings are the json before the marker on the one stage comment line that ends in it; a stage w/ none or several
// throws, so no tool guesses a viewport or clock. stage is a vm's stage target or a project.json's, both keep comments
// keyed by id w/ their text
export function archiveSettings (stage) {
  const lines = Object.values(stage.comments ?? {}).flatMap(comment => comment.text.split('\n')).filter(line => line.endsWith(SETTINGS_MARKER))
  if (lines.length !== 1) throw new Error('Archive stage holds ' + lines.length + ' TurboWarp settings lines; a built archive holds exactly one')
  return JSON.parse(lines[0].slice(0, -SETTINGS_MARKER.length))
}

// a sequencer timer that makes each runtime step exactly one sequencer pass, the schedule turbowarp uses whenever a frame
// redraws: the pass loop's test reads 0, then exactly its work time, which ends the pass; turbowarp's warp-loop stuck check
// reads the same timer & yields only past 500 ms, which it never sees (runtime.sequencer.timer = onePassTimer(runtime))
export const onePassTimer = runtime => ({start () { this.used = false }, timeElapsed () { const elapsed = this.used ? 0.75 * runtime.currentStepTime : 0; this.used = true; return elapsed }})

// a tape event (tools/replay/tape.mjs normalizeTape) presses or releases a key, or writes stage scalars before the tick's step;
// a pad event is skipped, since the vanilla vm stubs the gamepad extension (observe drives the stub pad)
export function applyEvent (vm, stage, event) {
  if (event.pad) return
  if (event.key) {
    vm.postIOData('keyboard', {key: event.key, isDown: event.down})
    return
  }
  if (!event.set) throw new Error('Cannot apply tape event ' + JSON.stringify(event))
  for (const [name, value] of Object.entries(event.set)) {
    const variable = Object.values(stage.variables).find(candidate => candidate.name === name && candidate.type === '')
    if (!variable) throw new Error('Tape sets unknown variable ' + name)
    variable.value = value
  }
}
