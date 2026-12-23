// tools/replay/tape.mjs
// turn an observe input tape into the key, pad & state events each tick applies, its storage seed & its expectations

// the layout version of observe's --out file (tools/replay/observe.mjs ObserveOut), which tools/gate/gate.mjs &
// tools/replay/reach-check.mjs refuse in any other version
export const OBSERVE_OUT_VERSION = 3
// observe's exit code when a page crashed or its browser was lost (not a comparison's verdict), which tools/gate/gate.mjs
// retries once, & the stderr lines it writes when it has to wait for a machine-wide slot & when it takes one after
// waiting, between which the gate's watchdog stops its clock
export const OBSERVE_CRASH_EXIT = 3
export const OBSERVE_SLOT_WAIT = 'observe: waiting for a slot', OBSERVE_SLOT_TAKEN = 'observe: took slot'
// one line per mismatch the verdict keeps, printed as it is found; the gate holds a retry to every one of them
export const OBSERVE_MISMATCH = 'observe: mismatch '

/**
 * A key hold: presses at from & releases at to.
 * @typedef {Object} KeyHold
 * @property {string} key a KEYS name, else the key itself
 * @property {number} from
 * @property {number} to
 */
/**
 * A set: writes stage variables before that tick's step.
 * @typedef {Object} SetInput
 * @property {number} tick
 * @property {Object<string, number | string | boolean>} set
 */
/**
 * A pad event: changes the one stub pad from that tick on.
 * @typedef {Object} PadInput
 * @property {number} tick
 * @property {{buttons?: Object<string, boolean | number>, axes?: Object<string, number>}} pad numbered from 1, e.g.
 *   {buttons: {1: true}, axes: {1: -0.8}}
 */
/**
 * An observe input tape.
 * @typedef {Object} Tape
 * @property {1} schemaVersion
 * @property {number} ticks
 * @property {Array<KeyHold | SetInput | PadInput>} inputs
 * @property {Object<string, *>} [localStorage] saved values a run starts w/
 * @property {Object<string, Object<string, number | string>>} [expect] typed trace values,
 *   {"<tick>": {"<name>": value}}
 */
/**
 * A tape as each tick applies it, its set & expect names the archive's own.
 * @typedef {Object} TapeEvents
 * @property {number} ticks
 * @property {Object<string, Array<{set: Object<string, *>} | {pad: PadInput['pad']} | {key: string, down: boolean}>>}
 *   events by tick
 * @property {Object<string, *>} [localStorage]
 * @property {Object<string, Object<string, number | string>>} expect
 */
const KEYS = {left: 'ArrowLeft', right: 'ArrowRight', up: 'ArrowUp', down: 'ArrowDown', space: ' ', enter: 'Enter'}
const isObject = value => typeof value === 'object' && value !== null && !Array.isArray(value)
// the standard mapping's 17 buttons & 4 axes, which tools/replay/stepper-browser.mjs gives its stub pad
export const PAD_BUTTONS = 17, PAD_AXES = 4
const indexed = (entries, count, valid) => isObject(entries) && Object.entries(entries).every(([index, value]) => /^[1-9]\d*$/.test(index) && Number(index) <= count && valid(value))
const scalar = value => Number.isFinite(value) || typeof value === 'string' || typeof value === 'boolean'
const button = value => typeof value === 'boolean' || (Number.isFinite(value) && value >= 0 && value <= 1)
const axis = value => Number.isFinite(value) && value >= -1 && value <= 1
// an archive older than a vocabulary rename reads a tape's set & expect names through the rename map backwards: each
// new name resolves to the old name that archive declares, any other to itself
// * localStorage keys stay as written (the saving archive's names), so a rename that moves one shows as a difference
export function archiveNames (rename) {
  const old = new Map()
  for (const [from, to] of Object.entries(rename?.variables ?? {})) {
    if (old.has(to)) throw new Error('Rename map variables ' + old.get(to) + ' and ' + from + ' both become ' + to)
    old.set(to, from)
  }
  return name => old.get(name) ?? name
}
const renamedKeys = (object, name) => Object.fromEntries(Object.entries(object).map(([key, value]) => [name(key), value]))
// an input's events as [tick, event] pairs, the tick not yet checked against the tape's length
function inputEvents (input, name) {
  if (!isObject(input)) throw new Error('A tape input must be an object')
  const fields = Object.keys(input).length
  const tickEvent = fields === 2 && Object.hasOwn(input, 'tick')
  if (Object.hasOwn(input, 'set')) {
    if (!tickEvent || !isObject(input.set)) throw new Error('A set event takes tick and a set object')
    if (!Object.entries(input.set).every(([key, value]) => key.length && scalar(value))) throw new Error('A set event writes named scalar values')
    return [[input.tick, {set: renamedKeys(input.set, name)}]]
  }
  if (Object.hasOwn(input, 'pad')) {
    if (!tickEvent || !isObject(input.pad)) throw new Error('A pad event takes tick and a pad object')
    const {buttons = {}, axes = {}, ...rest} = input.pad
    if (Object.keys(rest).length || !indexed(buttons, PAD_BUTTONS, button) || !indexed(axes, PAD_AXES, axis)) throw new Error('A pad event takes buttons (1..' + PAD_BUTTONS + ': true, false or 0..1) and axes (1..' + PAD_AXES + ': -1..1)')
    return [[input.tick, {pad: {buttons, axes}}]]
  }
  if (fields !== 3 || !Object.hasOwn(input, 'from') || !Object.hasOwn(input, 'to') || typeof input.key !== 'string' || input.key.length === 0) throw new Error('A key hold takes a nonempty key, from and to')
  if (!(input.to > input.from)) throw new Error('A key hold must release after it presses')
  const key = Object.hasOwn(KEYS, input.key) ? KEYS[input.key] : input.key
  return [[input.from, {key, down: true}], [input.to, {key, down: false}]]
}
const insideTape = (tape, tick) => Number.isInteger(tick) && tick >= 1 && tick <= tape.ticks
// a tape's expect block w/ its names read through name, or a refusal when it is not {tick: {name: number or string}}
function renamedExpect (tape, name) {
  const expect = tape.expect ?? {}
  if (!isObject(expect) || !Object.entries(expect).every(([tick, names]) => insideTape(tape, Number(tick)) && String(Number(tick)) === tick && isObject(names) && Object.values(names).every(value => typeof value === 'number' || typeof value === 'string'))) throw new Error('A tape\'s expect maps ticks in 1..' + tape.ticks + ' to {name: number or string}')
  return Object.fromEntries(Object.entries(expect).map(([tick, names]) => [tick, renamedKeys(names, name)]))
}
/**
 * @param {Tape} tape
 * @param {{rename?: import('./observe.mjs').RenameMap | null}} [options]
 * @returns {TapeEvents}
 */
export function normalizeTape (tape, {rename = null} = {}) {
  const name = archiveNames(rename)
  if (tape.schemaVersion !== 1 || !Number.isInteger(tape.ticks) || tape.ticks < 1 || !Array.isArray(tape.inputs)) throw new Error('Tape needs schemaVersion 1, positive integer ticks and an inputs array')
  const events = {}
  for (const input of tape.inputs) for (const [tick, event] of inputEvents(input, name)) {
    if (!insideTape(tape, tick)) throw new Error('Tape event tick outside 1..' + tape.ticks)
    ;(events[tick] ??= []).push(event)
  }
  if (tape.localStorage !== undefined && !isObject(tape.localStorage)) throw new Error('A tape\'s localStorage is a JSON object of saved values')
  return {ticks: tape.ticks, events, ...(tape.localStorage === undefined ? {} : {localStorage: tape.localStorage}), expect: renamedExpect(tape, name)}
}
