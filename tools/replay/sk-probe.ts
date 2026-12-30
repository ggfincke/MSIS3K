// tools/replay/sk-probe.ts
// observe the campaign clock and remapped input reads without changing the archive or the tape clock

import {zones} from '../../web/maps.ts'
import {archiveSettings} from '../core/archive-settings.mjs'
import {exactJson} from './observe-core.mjs'
import {
  assertSkEvidence, assertSkMap, internalMapChange, SK_EVIDENCE_VERSION, SK_FIRST, SK_HANDOFFS, SK_PARITY_FIELDS, SK_RATES,
  skCanonicalInt, skCheckpoints, skCrossActValid, skEntryMap, skFingerprint, skIntField, skParityButtons, skSeedsChase, skTapeId,
  type SkEvidence, type SkExpectedIdentities, type SkRoute, type SkSample, type SkState, type SkStop, type SkTick,
} from './sk-replay.ts'

const FIELDS = `mode stage_ticks title_ticks title_row pause_row ddz_left ddz_flight ddz_hull_x pending_load s3k_zone_index s3k_zone_act
s3k_zone_carry s3k_act s3k_act_shown s3k_act_request s3k_map_pending s3k_character s3k_char s3k_char_state
s3k_sidekick s3k_sidekick_was s3k_emeralds s3k_emerald_count s3k_zone_emerald s3k_ddz_entry s3k_ddz_active s3k_code
s3k_transition_state s3k_transition_lock s3k_transition_ticks s3k_ctrl_locked s3k_player_hold
s3k_assist s3k_hud_timer s3k_level_started confirm_edge menu_z_prev menu_space_prev menu_q_prev enter_prev
menu_start_prev menu_left_prev menu_right_prev menu_up_prev menu_down_prev menu_x_prev menu_o_prev
s3k_key_left s3k_key_right s3k_key_up s3k_key_down s3k_key_jump s3k_key_boost s3k_pad_a s3k_pad_b s3k_pad_start s3k_pad_select
s3k_dead s3k_dead_ticks s3k_over s3k_over_ticks s3k_time_over s3k_respawns lives rings ring_loss score s3k_next_life deaths
s3k_death_cause s3k_death_object s3k_timer_ticks s3k_checkpoint_timer obj_checkpoint_number checkpoint_x
checkpoint_y s3k_checkpoint_plane checkpoint_facing s3k_saved_number s3k_saved_act s3k_saved_x s3k_saved_y
s3k_gravity s3k_last_gravity s3k_air_gravity s3k_collision_plane player_x player_y player_pose s3k_jumping vx vy
ground_speed grounded surface_angle facing hurt_active s3k_hurt_ticks invulnerable_ticks obj_invincibility_ticks
obj_shield move_lock obj_standing obj_controlled obj_boss_controlled
obj_boss_started obj_boss_phase obj_boss_defeated s3k_boss_camera_lock edge_z edge_x edge_down
knux_special_raw knux_special_raw_edge tails_fire_held mhz_opening_arm mhz_intro_mode mhz_intro_state
hfr_smooth opt_shake opt_flash opt_timer opt_detail opt_keys opt_pad music_volume sfx_volume opt_voice voice_volume
opt_music_last hfr_web_menu hfr_lead_frames hfr_fall_frames hfr_hud hfr_boost_trails hfr_allow_boost`.split(/\s+/)
// keep the extra movement and eligibility evidence local to the short transformation diagnostics
const FORM_FIELDS = `homing_active boost_active air_boost_ticks air_dash_ticks stomp_active s3k_shield_action
knux_special knux_special_edge knux_dig_active tails_fire_ticks tails_hook_kind tails_hook_age
in_water obj_player_pose obj_tunnel mhz_tails_alone_glide mhz_intro_carry`.split(/\s+/)
const ACTIONS = ['left', 'right', 'up', 'down', 'jump', 'boost']
const PHYSICAL = [
  ...ACTIONS.flatMap(action => ['s3k_sample_' + action, 's3k_pad_' + action]),
  's3k_pad_a', 's3k_pad_b', 's3k_pad_start', 's3k_pad_select',
]
const RESOLVED = ['s3k_input_cancel', 's3k_pair_ready', 's3k_pair_queued', 's3k_super_chord',
  's3k_down_raw', 's3k_down_queued', ...['jump', 'boost'].flatMap(action =>
    ['raw', 'fresh', 'wait', 'queued', 'spent'].map(field => 's3k_' + action + '_' + field))]
const HELD = ACTIONS.map(action => 's3k_held_' + action)
const EXTRA = /^(s3k_(super|giant|ring_|ending|form|bird|retry)|ending_|bird_|tails_bird)/

type Value = SkState[string]
type Variable = {name: string, type: string, value: Value}
export interface SkIdentities extends SkExpectedIdentities {
  inputSha256?: string
  expectNames?: Record<string, string[]>
}
const HEX64 = /^[0-9a-f]{64}$/
const SOUND_SPRITE = 'S3K SFX'

// preserve existing accessors, including the stepper's mid-frame hfr_tick callback
function watch(
  variable: Variable,
  write: (value: Value, old: Value) => void,
  read?: () => void,
  beforeWrite?: (value: Value, old: Value) => void,
) {
  const original = Object.getOwnPropertyDescriptor(variable, 'value')!
  let value = variable.value
  const current = () => original.get ? original.get.call(variable) : value
  Object.defineProperty(variable, 'value', {
    configurable: true, enumerable: original.enumerable,
    get() { read?.(); return current() },
    set(next) {
      const old = current()
      beforeWrite?.(next, old)
      if (original.set) original.set.call(variable, next)
      else value = next
      write(next, old)
    },
  })
  return () => Object.defineProperty(variable, 'value', 'value' in original ? {...original, value} : original)
}

function parseExpectNames(raw: Record<string, string[]> | undefined): Map<number, string[]> {
  const expected = new Map<number, string[]>()
  if (raw === undefined) return expected
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw Error('Invalid scoped replay expectNames')
  }
  for (const [key, list] of Object.entries(raw)) {
    if (!/^[1-9]\d*$/.test(key) || !Array.isArray(list) ||
        list.some(item => typeof item !== 'string' || !item)) {
      throw Error('Invalid scoped replay expectNames at tick ' + key)
    }
    expected.set(Number(key), [...new Set(list)])
  }
  return expected
}

export function attachSkProbe(
  vm: any,
  route: SkRoute,
  refresh: number,
  tapeTick: () => number,
  webParity = false,
  identities?: SkIdentities,
) {
  if (identities) {
    for (const [label, value] of [
      ['archiveSha256', identities.archiveSha256],
      ['tapeSha256', identities.tapeSha256],
      ['inputSha256', identities.inputSha256],
    ] as const) {
      if (value !== undefined && (typeof value !== 'string' || !HEX64.test(value))) {
        throw Error('Invalid scoped replay ' + label)
      }
    }
  }
  if (webParity && (!identities?.archiveSha256 || !identities?.tapeSha256)) {
    throw Error('Missing scoped replay identity digests')
  }
  const expectedByTick = parseExpectNames(identities?.expectNames)
  const runtime = vm.runtime, stage = runtime.getTargetForStage()
  const variables = Object.values<Variable>(stage.variables)
  const fields = new Map(variables.filter(v => v.type === '').map(v => [v.name, v]))
  const lists = new Map(Object.values<{type: string, name: string, value: Value[]}>(stage.variables)
    .filter(v => v.type === 'list').map(v => [v.name, v]))
  const number = (name: string) => Number(fields.get(name)?.value)
  // literal writes can be strings. keep their types in observations and use numbers for map identities
  function rawInt(name: string) {
    const value = fields.get(name)?.value
    if ((typeof value !== 'number' && typeof value !== 'string') || !Number.isSafeInteger(skCanonicalInt(value))) {
      throw Error('Invalid scoped replay integer ' + name)
    }
    return value
  }
  const rawZone = () => route.campaign ? rawInt('s3k_zone_index') : route.zone
  const zone = () => Number(rawZone())
  const {framerate} = archiveSettings(stage)
  const hfr = framerate === 0
  const handoff = SK_HANDOFFS.includes(route.id)
  const owner = zones[route.zone - 1]
  if (!skTapeId(route.id) || !owner || (handoff ? route.zone !== SK_FIRST - 1 || !route.campaign :
      owner.id !== route.id.split('/')[0]) || route.campaign !== fields.has('s3k_zone_index')) {
    throw Error('Wrong replay route or archive')
  }
  if (!route.campaign && !variables.some(v => v.name.startsWith(owner.prefix + '_'))) throw Error('Wrong standalone zone')
  if (hfr ? (webParity ? !(Number.isFinite(refresh) && refresh > 0 && refresh <= 1000) : !SK_RATES.some(rate => rate === refresh)) :
      refresh !== 60 || framerate !== 60 || webParity) {
    throw Error(webParity ? 'Expected HFR refresh in (0, 1000] Hz' : 'Expected fixed 60 Hz or HFR at 50, 75 or 144 Hz')
  }
  const selected = webParity ? [...SK_PARITY_FIELDS] :
    [...new Set([...FIELDS, ...HELD, ...RESOLVED, ...[...fields.keys()].filter(name => EXTRA.test(name))])]
  const buttons = skParityButtons(identities?.events)
  if (webParity && skSeedsChase(identities?.events, route)) selected.push('s3k_ddz_active')
  if (handoff) selected.push('lbz_final_end')
  if (!webParity && route.id.startsWith('mushroom-hill/super-')) selected.push(...FORM_FIELDS)
  if (!webParity && route.id === 'mushroom-hill/act1-star-post') selected.push('s3k_saved_shown')
  const snapshot = (names: string[]) => {
    const state: SkState = {}
    for (const name of names) {
      const variable = fields.get(name)
      if (variable) state[name] = variable.value
    }
    return state
  }
  const state = (): SkState => {
    const got = lists.get('s3k_special_got')?.value ?? []
    // observing the boost binding must not arm the physical poll watcher
    const wasReading = reading
    const result = snapshot(selected)
    reading = wasReading
    result.s3k_zone_index = rawZone()
    if (webParity) return result
    result.s3k_special_count = got.length
    result.s3k_special_last = got.at(-1) ?? ''
    return result
  }
  const stop: SkStop = {
    tapeTick: 0, tick: 0, frame: 0, sample: 0, transfers: 0,
    zone: 0, act: 0, mode: '', fingerprint: 0,
  }
  const evidence: SkEvidence = {
    version: SK_EVIDENCE_VERSION, stop,
    archiveSha256: identities?.archiveSha256 ?? '',
    tapeSha256: identities?.tapeSha256 ?? '',
    ...(identities?.inputSha256 !== undefined ? {inputSha256: identities.inputSha256} : {}),
    route, refresh, steps: 0,
    frames: [], samples: [], ticks: [], transfers: [], checkpoints: [],
  }
  const {ticks, samples, frames, transfers} = evidence
  let running = false, reading = false, payingSlot = false, classify = false, slot = 0, sample = 0
  let pending: SkSample | undefined, active: SkTick | undefined, closeMenuStart: SkTick | undefined
  const frame = () => {
    slot = sample = 0
    frames.push({frame: ++stop.frame, step: evidence.steps, due: hfr ? number('hfr_frame_ticks') : 1, zone: zone()})
  }

  // read_controls ends with the boost binding. the same procedure runs at resets, but only the
  // frame path reads input_cancel immediately afterwards. clears also write sample_boost without reading a key
  function physical(legacy: boolean) {
    if (!reading) return
    reading = false
    if (pending) throw Error('Overlapping physical input samples')
    if (active?.menuReads !== undefined) active.menuReads++
    pending = {
      step: evidence.steps, sample: ++stop.sample, frame: stop.frame, kind: 'reset',
      physical: {...snapshot(legacy ? HELD : webParity ? buttons : PHYSICAL),
        mode: fields.get('mode')!.value, s3k_zone_index: rawZone(), s3k_act: rawInt('s3k_act')},
      resolved: {},
    }
    classify = true
    if (legacy && !active) frameSample()
    if (legacy) resolveSample()
  }

  function frameSample() {
    if (!pending || !classify) return
    classify = false
    if (!hfr) frame()
    pending.kind = 'frame'
    pending.frame = stop.frame
    sample = pending.sample
  }

  function resolveSample() {
    if (!pending) return
    classify = false
    pending.resolved = snapshot(webParity ? ['s3k_pair_queued'] : RESOLVED)
    samples.push(pending)
    pending = undefined
  }

  // confirm_edge is the boolean written just after input polling. zone_reset writes numeric zero
  // to the same scalar. the last common menu key closes clock_tick before any awaited map load
  function begin(value: Value) {
    if (typeof value !== 'boolean') return
    closeMenuStart = undefined
    const current = frames.at(-1)
    if (active || !current || !sample) throw Error('Unpaired simulation tick or missing input sample')
    const before = state()
    if (before.mode === 'play') assertSkMap(zone(), number('s3k_act'), handoff)
    active = {tick: ++stop.tick, step: evidence.steps, frame: current.frame, slot: ++slot,
      due: current.due, sample, tapeTick: tapeTick(), before, after: {}}
    if (webParity && (before.mode === 'pause' || before.mode === 'options')) active.menuReads = 0
  }

  function end() {
    if (!active) return
    active.after = state()
    // a restart can write the displayed act before resolving the character's actual map
    if (Number(active.before.s3k_zone_index) !== zone()) {
      const fromZone = Number(active.before.s3k_zone_index)
      const fromAct = Number(active.before.s3k_act)
      assertSkMap(fromZone, fromAct, handoff)
      const destAct = skEntryMap(zone(), number('s3k_zone_act'), number('s3k_character'))
      if (!skCrossActValid(fromAct, destAct, active.after)) {
        throw Error('Invalid zone crossing act ' + String(active.after.s3k_act))
      }
      transfer(active, destAct)
    } else if (internalMapChange(active)) {
      transfer(active, number('s3k_act'))
    } else if (active.after.mode === 'play' || number('pending_load') === 1) {
      assertSkMap(zone(), number('s3k_act'), handoff)
    }
    const finished = active
    ticks.push(finished)
    active = undefined
    closeMenuStart = !webParity && fields.has('menu_start_prev') ? finished : undefined
  }

  // post contact has not changed the row's active flag yet. scripted checkpoints lack this live object
  function contact(value: Value, old: Value) {
    if (!active || !(Number(value) > Number(old))) return
    const index = number('obj_i') - 1
    const cell = (column: string) => lists.get('obj_' + column)?.value[index]
    if (cell('kind') !== 'checkpoint' || Number(cell('active')) !== 1 || Number(cell('subtype')) !== Number(value)) return
    active.post = {number: Number(value), x: Number(cell('x')), y: Number(cell('y')) + 24 * number('s3k_gravity')}
  }

  function transfer(tick: SkTick, act: number) {
    assertSkMap(zone(), act)
    stop.transfers++
    transfers.push({step: evidence.steps, tick: tick.tick, frame: tick.frame, slot: tick.slot, due: tick.due,
      fromZone: Number(tick.before.s3k_zone_index), fromAct: Number(tick.before.s3k_act), zone: zone(), act})
  }

  const undo: Array<() => void> = []
  let probeSounds = '0:', soundTracked = false
  function readSlotValues(names: string[], nextHfrTick: Value): SkState {
    const result: SkState = {}
    for (const name of names) {
      if (name === 'hfr_tick') {
        result[name] = nextHfrTick
      } else if (fields.has(name)) {
        result[name] = fields.get(name)!.value
      } else if (name.startsWith('clones:')) {
        const sprite = name.slice('clones:'.length)
        const target = runtime.targets?.find(
          (entry: any) => entry.isOriginal && !entry.isStage && entry.getName() === sprite,
        )
        if (target) result[name] = target.sprite.clones.length - 1
      } else if (name === SOUND_SPRITE + '@sound' && soundTracked) {
        result[name] = probeSounds
      }
    }
    return result
  }
  function on(
    name: string,
    write: (value: Value, old: Value) => void,
    read?: () => void,
    beforeWrite?: (value: Value, old: Value) => void,
  ) {
    const variable = fields.get(name)
    if (!variable) throw Error('Missing replay signal ' + name)
    undo.push(watch(
      variable,
      (value, old) => { if (running) write(value, old) },
      read && (() => { if (running) read() }),
      beforeWrite && ((value, old) => { if (running) beforeWrite(value, old) }),
    ))
  }

  const original = runtime._step
  const hats = runtime.startHats
  const dispose = () => {
    runtime._step = original
    for (const restore of undo.splice(0).reverse()) restore()
  }
  try {
    if (hfr) {
      on('hfr_frame', (value, old) => {
        closeMenuStart = undefined
        const next = Number(value), prev = Number(old)
        if (next === prev + 1) {
          if (next === 1 && number('hfr_tick') !== 0) throw Error('HFR tick was not reset before frame 1')
          frame()
        } else if (prev > 0 && next === 0) {
          const change = transfers.at(-1), tick = ticks.at(-1)
          if (active || !change || change.zone === change.fromZone || change.resetStep !== undefined ||
              !tick || tick.tick !== change.tick || tick.paidStep === undefined) {
            throw Error('Unexpected HFR clock reset')
          }
          change.resetStep = evidence.steps
        } else if (!(prev === 0 && next === 0)) {
          throw Error('Unexpected HFR frame jump')
        }
      })
      // record the producer's real frame cap immediately so transfers ending mid-load before payment still bind it
      on('hfr_frame_ticks', value => {
        closeMenuStart = undefined
        if (active) throw Error('Unexpected HFR frame cap inside tick')
        const current = frames.at(-1), tick = ticks.at(-1)
        if (!current || !tick || tick.frame !== current.frame || tick.paidStep) return
        const capped = Number(value)
        if (!Number.isSafeInteger(capped) || capped < tick.slot || capped > current.due) {
          throw Error('Invalid HFR frame cap ' + String(value))
        }
        current.capStep = evidence.steps
        current.cappedAt = capped
        const change = transfers.at(-1)
        if (change?.frame === current.frame && change.tick === tick.tick) {
          change.cappedAt = capped
          if (change.cappedAt !== change.slot) throw Error('Transfer left frame slots open')
        }
      })
      if ([...expectedByTick.values()].some(names => names.includes(SOUND_SPRITE + '@sound'))) {
        const speaker = runtime.targets?.find(
          (entry: any) => entry.isOriginal && !entry.isStage && entry.getName() === SOUND_SPRITE,
        )
        const bank = speaker?.sprite?.soundBank
        if (bank && typeof bank.playSound === 'function') {
          const prevPlay = bank.playSound
          soundTracked = true
          bank.playSound = function (target: any, soundId: string) {
            if (running && target.sprite === speaker.sprite) {
              const name = target.sprite.sounds.find((sound: any) => sound.soundId === soundId)?.name
              probeSounds = (parseInt(probeSounds) + 1) + ':' + name
            }
            return prevPlay.call(this, target, soundId)
          }
          undo.push(() => { bank.playSound = prevPlay })
        }
      }
      on('hfr_tick', (value, old) => {
        closeMenuStart = undefined
        payingSlot = false
        const next = Number(value), prev = Number(old)
        if (next === prev + 1) {
          const current = frames.at(-1), tick = ticks.at(-1)
          if (active || !current || !tick || tick.frame !== current.frame || tick.paidStep) {
            throw Error('Unmatched HFR clock advance')
          }
          tick.paidStep = evidence.steps
          const capped = number('hfr_frame_ticks')
          if (!Number.isSafeInteger(capped) || capped < tick.slot || capped > current.due) {
            throw Error('Invalid HFR frame cap ' + String(capped))
          }
          current.cappedAt = capped
          const change = transfers.at(-1)
          if (change?.frame === current.frame && change.tick === tick.tick) {
            change.cappedAt = current.cappedAt
            if (change.cappedAt !== change.slot) throw Error('Transfer left frame slots open')
          }
        } else if (prev > 0 && next === 0) {
          const change = transfers.at(-1), tick = ticks.at(-1)
          if (active || !change || change.zone === change.fromZone ||
              !tick || tick.tick !== change.tick || tick.paidStep === undefined ||
              (change.resetStep !== undefined && change.resetStep !== evidence.steps)) {
            throw Error('Unexpected HFR tick reset')
          }
        } else if (!(prev === 0 && next === 0)) {
          throw Error('Unexpected HFR tick jump')
        }
      }, undefined, (value, old) => {
        // the stepper reads expectations and applies the next tape writes inside the setter
        payingSlot = true
        reading = false
        closeMenuStart = undefined
        if (!expectedByTick.size || Number(value) !== Number(old) + 1) return
        const current = frames.at(-1), tick = ticks.at(-1)
        if (active || !current || !tick || tick.frame !== current.frame || tick.paidStep) return
        const capped = number('hfr_frame_ticks')
        if (!Number.isSafeInteger(capped) || tick.slot >= capped) return
        const wanted = expectedByTick.get(tick.tapeTick + (evidence.steps - tick.step))
        if (wanted) tick.slotValues = exactJson(readSlotValues(wanted, value))
      })
    }
    on('s3k_key_boost', () => {}, () => { reading = !payingSlot })
    on('s3k_sample_boost', () => physical(false))
    if (handoff) on('s3k_held_boost', () => physical(true))
    on('s3k_input_cancel', () => { classify = false }, frameSample)
    on('s3k_held_left', resolveSample)
    on('confirm_edge', begin)
    on('menu_right_prev', end)
    // s3k_menu_keys_record writes menu_start_prev right after menu_right_prev on pad-enabled builds
    if (!webParity && fields.has('menu_start_prev')) {
      on('menu_start_prev', value => {
        if (!closeMenuStart) return
        closeMenuStart.after.menu_start_prev = value
        closeMenuStart = undefined
      })
    }
    if (!webParity) {
      on('obj_checkpoint_number', contact)
      on('rings', value => {
        if (active && Number(active.before.s3k_dead) && !Number(value) && !number('s3k_dead')) {
          active.spawn = {x: number('player_x'), y: number('player_y')}
        }
      })
    }
    // a deferred arena commit can resume several steps after the tick that requested it
    on('s3k_act', (value, old) => {
      closeMenuStart = undefined
      if (typeof value !== 'number' && typeof value !== 'string') {
        throw Error('Invalid replay act ' + String(value))
      }
      const next = skIntField({s3k_act: value}, 's3k_act')
      const tick = ticks.at(-1)
      if (!active && tick && !tick.commit && !tick.paidStep && Number(old) !== next &&
          Number(tick.before.s3k_zone_index) === zone() &&
          skIntField(tick.after, 's3k_map_pending') === next && next === 3) {
        tick.commit = {step: evidence.steps, act: value}
        transfer(tick, next)
      }
    })
    if (route.campaign) {
      on('s3k_zone_index', (value, old) => {
        closeMenuStart = undefined
        if (Number(value) !== Number(old)) assertSkMap(Number(value), 1)
      })
      // global clear and entry messages intentionally reach every zone. only a zone's own
      // prefixed work has to stop when ownership changes
      runtime.startHats = function (opcode: string, match: any, ...args: unknown[]) {
        if (running && opcode === 'event_whenbroadcastreceived') {
          const name = String(match?.BROADCAST_OPTION).toLowerCase()
          const [prefix, message] = name.split(':')
          if (message && /(_render|^stage_load|^stage_clones|^music_start|^audio_update|^game_init|^presentation_init|^s3k_clock_start|^s3k_zone_start)$/.test(message) &&
              prefix !== zones[zone() - 1]?.prefix) throw Error('Retired zone broadcast ' + name)
        }
        return hats.call(this, opcode, match, ...args)
      }
      undo.push(() => { runtime.startHats = hats })
    }
    runtime._step = function (...args: unknown[]) {
      if (!evidence.steps && zone() !== route.zone) throw Error('Missing scoped zone preset before first step')
      if (zone() !== route.zone && zone() < SK_FIRST) throw Error('Unrelated replay zone')
      evidence.steps++
      running = true
      try {
        const result = original.apply(this, args)
        resolveSample()
        return result
      } finally { running = reading = false; closeMenuStart = undefined }
    }
  } catch (error) {
    dispose()
    throw error
  }

  function finish() {
    dispose()
    if (active) throw Error('Replay ended inside a simulation tick')
    const finalMode = fields.get('mode')?.value
    if (typeof finalMode !== 'string' || !finalMode) throw Error('Missing terminal replay mode')
    // the callback names the next tick even when the last step waited inside a load
    stop.tapeTick = tapeTick() - 1
    stop.zone = rawZone()
    stop.act = rawInt('s3k_act')
    stop.mode = finalMode
    if (route.campaign) stop.carry = rawInt('s3k_zone_carry')
    if (hfr) {
      stop.hfrFrame = rawInt('hfr_frame')
      stop.hfrTick = rawInt('hfr_tick')
      stop.hfrFrameTicks = rawInt('hfr_frame_ticks')
    }
    stop.fingerprint = skFingerprint(evidence)
    evidence.checkpoints = skCheckpoints(ticks)
    assertSkEvidence(evidence, webParity, identities)
    return evidence
  }
  return {finish, dispose, lastTick: () => ticks.at(-1)}
}
