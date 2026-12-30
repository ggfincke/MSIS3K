// web/audio.ts
// swap the player's soundtrack & voice lines into the running game, and mix, gate & caption them

import {ActTracks, type ActTrack, type SoundPlayer} from './act-tracks.ts'
import {stages, zones} from './maps.ts'
import type {SoundtrackTrack} from './soundtrack.ts'

export type MusicTrack = SoundtrackTrack

export interface HfrAudio {
  apply (settings: Record<string, any>): void
  tick (): void
  // resolves once the stage's music (in play order) can start at once, or never will. it comes after the load &
  // apply, which picks the recording
  prepare (act: number): Promise<void>
  setTracks (tracks: Map<string, MusicTrack>): void
  setVoices (files: File[]): Promise<void>
  dispose (): void
}

// the parts of scratch-audio & the vm this file touches
interface EffectChain {
  connect (target: {getInputNode (): AudioNode}): void
}

interface SoundBank {
  effectChainPrime: EffectChain
  soundEffects: Map<string, EffectChain>
  getSoundPlayer (soundId: string): SoundPlayer | undefined
  playSound (target: Target, soundId: string): Promise<void>
  stop (target: Target, soundId: string): void
  stopAllSounds (target?: Target | '*'): void
}

interface Target {
  volume: number
  sprite: {soundBank: SoundBank | null; sounds: {name: string; soundId: string}[]}
}

interface SpriteSounds {
  target: Target
  bank: SoundBank
  names: Map<string, string>
}

type Settings = Record<string, any>
type Report = (message: string) => void
type Decode = (data: Blob) => Promise<AudioBuffer>
type VoiceGroup = 'jump' | 'boost' | 'hurt' | 'other'

// engine/presentation/audio.py's sprites
const MUSIC_SPRITE = 'S3K Music'
const EFFECTS_SPRITE = 'S3K SFX'
const BOOST_LOOP_SPRITE = 'S3K Boost Loop'
const VOICE_SPRITE = 'S3K Voice'
const INTRO_SUFFIX = '-intro'
const VOICE_PREFIX = 'unleashed-voice-'

// settings follow the displayed stage. a shared recording has one packed player, even when two stages use it
const ACT_INDEX = new Map<string, number>()
for (const {audio, stage} of stages) {
  if (!ACT_INDEX.has(audio)) ACT_INDEX.set(audio, stage - 1)
}
const SK_START = stages.findIndex(stage => stage.id === 'mushroom-hill')
const SK_LOOPS = new Set(['miniboss', 'end-boss', 'invincibility', 'knuckles', 'final-boss'])
// common shared cues (~28.4 MiB) stay resident so short intros (200 ms knuckles) never gap; ending-only tracks release
const ENDING_TRACKS = ['final-boss', 'credits'] as const
const ENDING_INDEX = new Map<string, number>(ENDING_TRACKS.map((name, i) => [name, stages.length + i]))
const MANAGED_INDEX = new Map<string, number>([...ACT_INDEX, ...ENDING_INDEX])
const RESIDENT_ON_LOAD = new Set<number>(ENDING_INDEX.values())
const ONE_SHOT_SONGS = new Set(['1-up', 'game-over', 'act-complete', 'emerald', 'credits', 'drowning'])
const FINAL_BOSS_ZONES = new Set(['sky-sanctuary', 'death-egg'])
const ENDING_ZONES = new Set(['sky-sanctuary', 'death-egg', 'doomsday'])
const DOOMSDAY_INDEX = stages.findIndex(stage => stage.id === 'doomsday')
const recording = (index: number) => ACT_INDEX.get(stages[index].audio)!
const siblings = stages.map(({zone}) => stages.filter(stage => stage.zone === zone).map(stage => stage.stage - 1))

interface TrackPick {
  data: Blob
  loopStart: number
  loopEnd?: number
}

const trackPick = ({data, loopStart, loopEnd}: MusicTrack): TrackPick => ({data, loopStart, loopEnd})

// whether two picks play the same. sonic 3's zones compare the recording alone, & only &k acts on new loop bounds
const isSamePick = (index: number, a: TrackPick | null, b: TrackPick | null): boolean =>
  a?.data === b?.data && (index < SK_START || (a?.loopStart === b?.loopStart && a?.loopEnd === b?.loopEnd))

// s3k_transition_state while an act's results are up; Z80 zTempoSpeedup=8 runs 5 updates per 4 frames
const RESULTS = 2
const SPEED_UP_RATE = 1.25

// &k continuous sfx ($bc..$db plus tails' flight), stopped cleanly on death, map changes & leaving play
const CONTINUOUS_SFX = new Set([
  'large-ship', 'robotnik-siren', 'flamethrower-loud', 'gravity-tunnel', 'boss-panic', 'spike-balls',
  'rumble', 'big-rumble', 'death-egg-rise-loud', 'wind-quiet', 'mhz-rising', 'rising', 'death-egg-rise-quiet',
  'turbine-hum', 'lava-fall', 'conveyor-platform', 'magnetic-spike', 'leaf-blower', 'water-skid',
  'slide-skid-quiet', 'fan-large', 'fan-small', 'rumble-2', 'char-flying', 'char-fly-tired',
])

// what each line says; a wordless shout, and any custom recording, gets its group's description instead
const GROUP_CAPTIONS: Record<VoiceGroup, string> = {
  jump: '[Jump shout]', boost: '[Boost shout]', hurt: '[Hurt cry]', other: '[Sonic speaks]',
}
const CAPTIONS = new Map<string, string>(Object.entries({
  'here-we': 'Here we...', 'go': 'Go!', 'lets-go': "Let's go!",
  'jump-1': GROUP_CAPTIONS.jump, 'jump-2': GROUP_CAPTIONS.jump,
  'boost-1': GROUP_CAPTIONS.boost, 'boost-2': 'Woo!',
  'hurt-1': GROUP_CAPTIONS.hurt, 'hurt-2': GROUP_CAPTIONS.hurt, 'hurt-3': GROUP_CAPTIONS.hurt, 'death': '[Scream]',
  'cheer-1': 'Yeah!', 'cheer-2': 'Woo!', 'cheer-3': 'Yeah!', 'feeling-good': 'Whew, feeling good!', 'boss': 'Haha!',
  'result-beautiful': 'Beautiful!', 'result-sweet': 'Sweet!', 'result-not-bad': 'Not bad!', 'result-no-problem': 'No problem!',
}))

// a small compressed file can still decode to minutes, so the decoded length has its own ceiling
const MAX_VOICE_BYTES = 4 * 1024 * 1024
const MAX_VOICE_SECONDS = 15

// about -6 dB under a line; the time constants are in seconds
const DUCK_GAIN = 0.5
const DUCK_ATTACK = 0.03
const DUCK_RELEASE = 0.25
const MASTER_GLIDE = 0.02

const percent = (value: unknown, fallback = 100): number => {
  const number = Number(value ?? fallback)
  return Number.isFinite(number) ? Math.min(100, Math.max(0, number)) : fallback
}

const errorText = (error: unknown): string => error instanceof Error ? error.message : String(error)

const voiceGroup = (cue: string): VoiceGroup => {
  if (cue === 'death') return 'hurt'
  const group = cue.split('-')[0]
  return group === 'jump' || group === 'boost' || group === 'hurt' ? group : 'other'
}

function findSprite (runtime: any, name: string): SpriteSounds | null {
  const target: Target | undefined = runtime.targets.find((target: any) => target.isOriginal && target.getName() === name)
  const bank = target?.sprite.soundBank
  if (!target || !bank) return null
  return {target, bank, names: new Map(target.sprite.sounds.map(sound => [sound.soundId, sound.name]))}
}

function stopSprite (sprite: SpriteSounds): void {
  for (const soundId of sprite.names.keys()) {
    const player = sprite.bank.getSoundPlayer(soundId)
    if (player?.isPlaying) player.stop()
  }
}

// detach the source as scratch's fading stop does, then dispose it before the suspended clock resumes
function cutSound (this: SoundPlayer & {take (): SoundPlayer}): void {
  if (this.isPlaying) this.take().dispose()
}

/** Replaces players' decoded audio, remembering each one's own so it can be put back.
 *
 * A player reads its buffer only as it starts, so a swap never disturbs what is already sounding.
 */
class BufferSwaps {
  #originals = new Map<SoundPlayer, AudioBuffer>()

  set (player: SoundPlayer, buffer: AudioBuffer, original: AudioBuffer = player.buffer): void {
    if (!this.#originals.has(player)) this.#originals.set(player, original)
    player.buffer = buffer
  }

  restore (player: SoundPlayer): void {
    const original = this.#originals.get(player)
    if (!original) return
    // an idle player still retains its last source node, which would keep a released buffer alive
    if (!player.isPlaying) player.dispose()
    player.buffer = original
    this.#originals.delete(player)
  }

  restoreAll (): void {
    for (const player of [...this.#originals.keys()]) this.restore(player)
  }
}

interface PlayingTrack {
  index: number
  soundId: string
  player: SoundPlayer
  // null for the game's own recording
  source: TrackPick | null
}

// a replacement track held decoded, as a song takes 50 MB or more; buffer stays null until it is ready
interface DecodedTrack {
  data: Blob
  loopStart: number
  buffer: AudioBuffer | null
  settled: Promise<void>
}

interface RateHook {
  soundId: string
  base: number
  apply: (rate: number) => void
}

// a game request kept waiting for a decode; retry plays it & release drops it
interface HeldPlay {
  soundId: string
  // the replacement it waits for, or null for the game's own recording
  decoded: DecodedTrack | null
  retry: () => void
  release: () => void
}

/** Plays each act's music, the game's own or a replacement, through the game's own music players.
 *
 * The game still starts, stops, mutes and fades the track. A replacement loops inside its player.
 * Act loops stay packed on load and ending-only tracks release outside ending zones; plays before ready wait.
 * Boss, jingle, invincibility, cutscene and drowning music always stays the game's.
 */
class MusicSwap {
  #sprite: SpriteSounds
  #acts: ActTracks
  #decode: Decode
  #warnOnce: Report
  #swaps = new BufferSwaps()
  #rateHooks = new Map<SoundPlayer, RateHook>()
  #settings: Settings = {}
  #tracks = new Map<string, MusicTrack>()
  #failed = new WeakSet<Blob>()
  #decoded: DecodedTrack | null = null
  // the replacement the &k track now on still waits for while #decoded is kept for #readied; let go once it starts
  #aside: DecodedTrack | null = null
  #held: HeldPlay | null = null
  // the act track the game has on
  #playing: PlayingTrack | null = null
  #predicted = -1
  // an act made ready before its start, until the game plays any act's track or loads it
  #prepared = -1
  // the &k act made ready, which outlasts its load: the last act's track may play on until this one's starts
  #readied = -1
  // an early map load can precede the old stage's results
  #current: () => number
  #isPaused = false
  #tempoSpeedup = false
  #savedSpeedup = false
  #savedCue = ''
  #currentCue = ''
  #oneUpState: 'idle' | 'playing' | 'stopped' | 'completed' = 'idle'
  #oneUpSoundId: string | null = null
  #oneUpToken = 0
  #speedUpSoundId: string | null = null
  #refreshingSoundId: string | null = null
  #introCue = ''
  #introSoundId: string | null = null
  #activeExtra = -1
  #asked = -1
  #bossPhase = false
  #finished = -1
  #available: Set<string>
  #play: SoundBank['playSound']

  constructor (sprite: SpriteSounds, acts: ActTracks, decode: Decode, warnOnce: Report, current: () => number) {
    this.#current = current
    this.#sprite = sprite
    this.#acts = acts
    this.#decode = decode
    this.#warnOnce = warnOnce
    this.#available = new Set(sprite.names.values())
    const {bank} = sprite
    // intercept setPlaybackRate so Scratch's per-frame volume update (PitchEffect) keeps pause & speed-up rates
    for (const soundId of sprite.names.keys()) {
      const player = bank.getSoundPlayer(soundId)
      if (!player || typeof player.setPlaybackRate !== 'function') continue
      const apply = player.setPlaybackRate.bind(player)
      const hook: RateHook = {soundId, base: player.playbackRate ?? 1, apply}
      this.#rateHooks.set(player, hook)
      player.setPlaybackRate = (value: number) => {
        hook.base = value
        apply(this.#effectiveRate(soundId, value))
      }
    }
    const stop = bank.stop.bind(bank), stopAllSounds = bank.stopAllSounds.bind(bank)
    this.#play = bank.playSound.bind(bank)
    bank.playSound = (target, soundId) => this.#playSound(target, soundId)
    bank.stop = (target, soundId) => {
      this.#forget(soundId)
      stop(target, soundId)
      this.#acts.sweep()
    }
    bank.stopAllSounds = target => {
      this.#forget()
      stopAllSounds(target)
      this.#acts.sweep()
    }
  }

  configure (settings: Settings, tracks: Map<string, MusicTrack>): void {
    this.#settings = settings
    this.#tracks = tracks
    this.#predicted = -1
    const data = this.#decoded?.data
    if (!this.#playing && !this.#held && data && ![...tracks.values()].some(track => track.data === data)) this.#drop()
    this.#refresh()
  }

  // each step, w/ the loaded act: keep decoded what the game may play next
  follow (loaded: number, isResults: boolean): void {
    if (this.#prepared === loaded) this.#prepared = -1
    if (this.#prepared < 0 && this.#readied !== loaded) this.#readied = -1
    const index = this.#prepared < 0 ? loaded : this.#prepared
    if (this.#bossPhase && stages[loaded]?.id !== 'sky-sanctuary') this.#bossPhase = false
    const last = siblings[index].at(-1)!
    if (isResults && this.#asked === last) this.#finished = last
    else if (this.#finished !== last) this.#finished = -1
    this.#predict(index)
    this.#keep(index, true)
  }

  // keep credits resident through ending, drop ending cues on title (keeping last zone siblings), release all on clear
  // * a carried zone change passes through title on its way to play, so it keeps the next zone's ending cues too
  settle (mode: unknown, loaded: number, isCarried: boolean): void {
    if (this.#prepared >= 0) return
    if (this.#readied !== loaded) this.#readied = -1
    this.#finished = -1
    this.#bossPhase = false
    if (mode === 'ending') {
      const keep = [ENDING_INDEX.get('credits')!]
      if (this.#activeExtra >= 0) keep.push(this.#activeExtra)
      this.#acts.keep(keep)
      if (!this.#playing && !this.#held) this.#drop()
      return
    }
    if (mode === 'clear') {
      this.#activeExtra = -1
      this.#acts.keep([])
      if (!this.#playing && !this.#held) this.#drop()
      return
    }
    if (mode === 'title') {
      this.#activeExtra = -1
      if (loaded >= 0) this.#keep(loaded, isCarried)
      else if (!isCarried) this.#acts.keep([])
      const current = loaded >= 0 ? this.#upcoming(loaded) : null
      if (!this.#playing && !this.#held && this.#decoded && this.#decoded.data !== current?.data) this.#drop()
    }
  }

  async prepare (index: number): Promise<void> {
    this.#prepared = index
    this.#readied = index >= SK_START ? index : -1
    this.#keep(index, true)
    // a replacement that can't be decoded leaves the game's own recording to wait for
    while (this.#prepared === index) {
      if (!this.#available.has(stages[index].audio)) {
        this.#prepared = this.#readied = -1
        return
      }
      const track = this.#upcoming(index)
      const next = track ? this.#request(track, index) : this.#acts.request(recording(index))
      if (!next?.settled || next.buffer) return
      await next.settled
    }
  }

  // keep the zone ready for respawns, then prefetch its successor during the final tally & needed ending cues
  #keep (index: number, includeEnding: boolean): void {
    const wanted = [index, ...siblings[index]]
    if (this.#finished >= 0 && stages[this.#finished + 1]) wanted.push(this.#finished + 1)
    // the act now on follows the live tempo, & any other the one it will start at
    const on = this.#held || this.#playing ? this.#asked : -1
    const originals = wanted.filter(act => !(act === on ? this.#choose(act).track : this.#upcoming(act))).map(recording)
    if (this.#bossPhase && DOOMSDAY_INDEX >= 0) {
      originals.push(recording(DOOMSDAY_INDEX))
    } else if (on >= 0 && !this.#choose(on).track) {
      originals.push(recording(on))
    }
    if (this.#activeExtra >= 0) originals.push(this.#activeExtra)
    if (includeEnding) {
      const zoneId = stages[index]?.id ?? ''
      if (FINAL_BOSS_ZONES.has(zoneId)) originals.push(ENDING_INDEX.get('final-boss')!)
      if (ENDING_ZONES.has(zoneId)) originals.push(ENDING_INDEX.get('credits')!)
    }
    this.#acts.keep(originals)
  }

  #effectiveRate (soundId: string, base: number): number {
    if (this.#isPaused) return 0
    if (this.#tempoSpeedup && this.#speedUpSoundId === soundId) return base * SPEED_UP_RATE
    return base
  }

  #syncRates (): void {
    for (const hook of this.#rateHooks.values()) {
      hook.apply(this.#effectiveRate(hook.soundId, hook.base))
    }
  }

  // freeze the music sprite's playheads, including waited jingles. the menu still needs the audio context
  pause (paused: boolean): void {
    if (paused === this.#isPaused) return
    this.#isPaused = paused
    this.#syncRates()
  }

  // apply s3k's speed-shoes & doomsday low-ring tempo rule; Change_Music_Tempo writes live state, leaving saved untouched
  setTempoSpeedUp (fast: boolean): void {
    if (fast === this.#tempoSpeedup) return
    this.#tempoSpeedup = fast
    const playing = this.#playing
    if (playing && !this.#bossPhase) {
      const next = this.#choose(playing.index)
      if (!isSamePick(playing.index, next.track, playing.source)) {
        this.#refresh()
        return
      }
      this.#dropStale(playing)
      this.#speedUpSoundId = playing.index >= SK_START && !next.fastTrack ? playing.soundId : null
    }
    this.#syncRates()
    // a waiting request may be on the other tempo's recording, so it picks again
    this.#held?.retry()
  }

  // decode the act's replacement early; only between act tracks, so the one playing keeps its decoded copy
  #predict (index: number): void {
    if (index === this.#predicted || this.#playing || this.#held) return
    this.#predicted = index
    if (!this.#available.has(stages[index].audio)) return
    const track = this.#upcoming(index)
    if (track) this.#request(track, index)
  }

  dispose (stopFrozen = false): void {
    // a sound the pause or hidden suspension froze ends here, or restoring playback would set it going again
    if (this.#isPaused || stopFrozen) stopSprite(this.#sprite)
    this.#isPaused = false
    this.#tempoSpeedup = false
    this.#savedSpeedup = false
    this.#savedCue = ''
    this.#currentCue = ''
    this.#oneUpState = 'idle'
    this.#oneUpSoundId = null
    this.#oneUpToken++
    this.#speedUpSoundId = null
    this.#refreshingSoundId = null
    this.#introCue = ''
    this.#introSoundId = null
    this.#activeExtra = -1
    this.#syncRates()
    for (const player of this.#rateHooks.keys()) delete (player as Partial<SoundPlayer>).setPlaybackRate
    this.#rateHooks.clear()
    const {bank} = this.#sprite
    for (const method of ['playSound', 'stop', 'stopAllSounds'] as const) delete (bank as Partial<SoundBank>)[method]
    const playing = this.#playing, held = this.#held
    this.#playing = null
    this.#prepared = this.#readied = -1
    this.#bossPhase = false
    this.#aside = null
    this.#drop()
    // the game's worker plays its own recording once the replacement's wait ends, or silence where that is packed
    if (playing?.source) playing.player.stop()
    for (const id of this.#sprite.names.keys()) {
      const player = bank.getSoundPlayer(id)
      if (player?.isPlaying && player.outputNode?.loop) player.stop()
    }
    held?.release()
  }

  // the track to play in place of the game's own, or null where that is the pick or the pick is missing or broken
  #choose (
    index: number, report = false, isFast = this.#tempoSpeedup,
  ): {track: MusicTrack | null; fastTrack: boolean} {
    const {audio: name, musicId: id} = stages[index]
    const override = this.#settings['track'+String(index + 1).padStart(2, '0')] ?? 'inherit'
    const source = override === 'inherit' ? this.#settings.soundtrack : override
    if (source !== 'remastered' && source !== 'prototype') return {track: null, fastTrack: false}
    const baseKey = source === 'prototype' ? id+'_proto' : id
    if (isFast && index >= SK_START) {
      const fastTrack = this.#tracks.get(baseKey+'_fast')
      if (fastTrack && !this.#failed.has(fastTrack.data)) return {track: fastTrack, fastTrack: true}
    }
    const track = this.#tracks.get(baseKey)
    if (track && !this.#failed.has(track.data)) return {track, fastTrack: false}
    // a failed decode has already been reported by title
    if (report && !track) this.#warnOnce(this.#tracks.size ? `No ${source} music for ${name}` : 'No remastered soundtrack is loaded')
    return {track: null, fastTrack: false}
  }

  // a fresh start resets the tempo. a resumed cue keeps it through the handoff from intro to loop
  #upcoming (index: number): MusicTrack | null {
    const cue = stages[index].audio
    if (this.#introCue === cue) return this.#choose(index).track
    const isFast = this.#savedCue === cue && (this.#oneUpState === 'completed' ? this.#tempoSpeedup
      : this.#oneUpState === 'playing' && this.#savedSpeedup)
    return this.#choose(index, false, isFast).track
  }

  // whether the decoded track is the one made ready for another &k act than this
  #isReserved (index: number): boolean {
    if (this.#readied < 0 || this.#readied === index || !this.#decoded) return false
    return this.#decoded.data === this.#upcoming(this.#readied)?.data
  }

  #request (track: MusicTrack, index: number): DecodedTrack {
    const {data, loopStart, title} = track
    if (this.#decoded?.data === data) return this.#decoded
    if (this.#aside?.data === data) return this.#aside
    const decoded: DecodedTrack = {data, loopStart, buffer: null, settled: Promise.resolve()}
    const isWanted = () => this.#decoded === decoded || this.#aside === decoded
    decoded.settled = this.#decode(data).then(buffer => {
      if (!isWanted()) return
      if (buffer.length <= 1 || !(buffer.sampleRate > 0)) throw Error('Empty decoded recording')
      decoded.buffer = buffer
    }).catch(error => {
      if (!isWanted()) return
      this.#failed.add(data)
      this.#warnOnce(`Could not decode ${title}: ${errorText(error)}`)
    })
    if (this.#isReserved(index)) {
      this.#aside = decoded
      return decoded
    }
    // a play still waiting for its recording keeps it as the next &k act's comes in
    this.#aside = index >= SK_START ? this.#held?.decoded ?? null : null
    this.#drop()
    this.#decoded = decoded
    return decoded
  }

  // original six zones preserve HEAD behavior (ignoring LoopEnd); &k validates & applies LoopEnd w/ slack
  #loopRange (track: MusicTrack | DecodedTrack, buffer: AudioBuffer, isSk: boolean): {loopStart: number; loopEnd: number} {
    if (!isSk || !('title' in track)) {
      const loopStart = track.loopStart > 0 && track.loopStart < buffer.duration ? track.loopStart : 0
      return {loopStart, loopEnd: buffer.duration}
    }
    const slack = Math.max(8 / buffer.sampleRate, 0.005)
    let loopStart = track.loopStart
    if (!(loopStart >= 0 && loopStart < buffer.duration)) {
      this.#warnOnce(`Ignoring loop start outside ${track.title}`)
      loopStart = 0
    }
    let loopEnd = buffer.duration
    if (track.loopEnd !== undefined) {
      if (track.loopEnd <= loopStart || track.loopEnd > buffer.duration + slack) {
        this.#warnOnce(`Ignoring loop end outside ${track.title}`)
      } else {
        loopEnd = Math.min(track.loopEnd, buffer.duration)
      }
    }
    return {loopStart, loopEnd}
  }

  #drop (): void {
    this.#swaps.restoreAll()
    this.#decoded = null
  }

  // the track playing keeps its recording, so what is decoded stays only for it or for the act made ready
  #dropStale (playing: PlayingTrack): void {
    this.#aside = null
    const next = this.#readied >= 0 ? this.#readied : this.#prepared
    const wanted = next >= 0 ? this.#upcoming(next)?.data : undefined
    if (this.#decoded && this.#decoded.data !== playing.source?.data && this.#decoded.data !== wanted) this.#drop()
  }

  // mirror Z80 zPlayMusic: non-1-up songs clear zTempoSpeedup (zStopAllSound), but the cue a finished 1-up cut keeps the
  // live tempo. zFadeInToPrevious put the saved one back as the jingle ended, & shoes may have changed it since
  // * returns whether this only carries on the &k song already on
  #onSongStart (name: string, soundId: string, isIntro: boolean, cue: string, isSk: boolean): boolean {
    const isRefresh = soundId === this.#refreshingSoundId
    this.#refreshingSoundId = null
    const introStillPlaying = this.#introSoundId !== null &&
      Boolean(this.#sprite.bank.getSoundPlayer(this.#introSoundId)?.isPlaying)
    const isIntroContinuation = !isIntro && this.#introCue === cue && !introStillPlaying
    this.#introCue = isIntro ? cue : ''
    this.#introSoundId = isIntro ? soundId : null
    if (!isSk) {
      this.#oneUpToken++
      this.#tempoSpeedup = false
      this.#savedSpeedup = false
      this.#savedCue = ''
      this.#currentCue = ''
      this.#oneUpState = 'idle'
      this.#oneUpSoundId = null
      return false
    }
    if (name === '1-up') {
      this.#oneUpToken++
      // a repeat goes straight to zBGMLoad, so it leaves the saved & live tempos alone
      if (this.#oneUpState === 'idle' || this.#oneUpState === 'completed') {
        this.#savedSpeedup = this.#tempoSpeedup
        this.#savedCue = this.#currentCue
        this.#tempoSpeedup = false
      }
      this.#oneUpState = 'playing'
      this.#oneUpSoundId = soundId
      return false
    }
    if (isRefresh || isIntroContinuation) {
      if (!ONE_SHOT_SONGS.has(name)) this.#currentCue = cue
      return true
    }
    this.#oneUpToken++
    const isResumed = this.#oneUpState === 'completed' && !ONE_SHOT_SONGS.has(name) &&
      this.#savedCue !== '' && cue === this.#savedCue
    if (!isResumed) this.#tempoSpeedup = false
    this.#savedSpeedup = false
    this.#savedCue = ''
    this.#oneUpState = 'idle'
    this.#oneUpSoundId = null
    this.#currentCue = ONE_SHOT_SONGS.has(name) ? '' : cue
    return false
  }

  #playNonAct (
    target: Target,
    soundId: string,
    player: SoundPlayer | undefined,
    meta: {name: string; cue: string; isIntro: boolean; isSk: boolean},
  ): Promise<void> {
    const {name, cue, isIntro, isSk} = meta
    const extra = ENDING_INDEX.get(cue)
    let loop: ActTrack | undefined
    if (player && extra !== undefined) {
      this.#activeExtra = extra
      loop = this.#acts.request(extra)
      // hold intro as well as loop while an evicted ending track re-decodes, preventing an intro-to-loop gap
      if (loop && !loop.buffer) return this.#hold(target, soundId, loop.settled)
      if (!isIntro && loop?.buffer) player.buffer = loop.buffer
    } else if (name !== '1-up') {
      this.#activeExtra = -1
    }
    this.#speedUpSoundId = isSk ? soundId : null
    this.#syncRates()
    const isBroken = isSk && player !== undefined && player.buffer.length <= 1
    const finished = isBroken ? this.#skipBroken(target, soundId, name) : this.#play(target, soundId)
    if (name === '1-up' && isSk) {
      const token = this.#oneUpToken
      void finished.then(() => {
        if (this.#oneUpToken !== token || this.#oneUpState !== 'playing') return
        this.#oneUpState = 'completed'
        this.#oneUpSoundId = null
        this.#speedUpSoundId = null
        this.#tempoSpeedup = this.#savedSpeedup
      })
    }
    if (player && isSk && SK_LOOPS.has(name)) {
      this.#prepared = -1
      const end = loop ? Math.min(loop.sampleCount / loop.rate, player.buffer.duration) : player.buffer.duration
      this.#loop(player, player.buffer, 0, end)
    } else if (loop && !isIntro) {
      void finished.then(() => this.#acts.sweep())
    }
    return finished
  }

  #playSound (target: Target, soundId: string, isRetry = false): Promise<void> {
    const name = this.#sprite.names.get(soundId) ?? '', isIntro = name.endsWith(INTRO_SUFFIX)
    const cue = isIntro ? name.slice(0, -INTRO_SUFFIX.length) : name
    const loaded = this.#current()
    const index = stages[loaded]?.audio === cue ? loaded : ACT_INDEX.get(cue)
    const isSk = loaded >= SK_START || (index !== undefined && index >= SK_START)
    const player = this.#sprite.bank.getSoundPlayer(soundId)
    this.#held?.release()
    this.#playing = null
    const isCarried = isRetry || this.#onSongStart(name, soundId, isIntro, cue, isSk)
    if (!isCarried) this.#aside = null
    if (index === undefined || !player) return this.#playNonAct(target, soundId, player, {name, cue, isIntro, isSk})
    this.#activeExtra = -1
    // the last track waiting, looping or changing recording leaves the act made ready as it is
    if (!isCarried || this.#readied < 0 || this.#readied === index) this.#prepared = this.#readied = -1
    this.#asked = index
    // mecha sonic borrows the packed doomsday loop, but it is still a boss cue in sky sanctuary
    this.#bossPhase = stages[loaded]?.id === 'sky-sanctuary' && stages[index].id === 'doomsday'
    const chosen = this.#bossPhase ? {track: null, fastTrack: false} : this.#choose(index, true)
    if (!chosen.track) return this.#playOwn(target, {index, soundId, player, source: null}, isIntro)
    const decoded = this.#request(chosen.track, index)
    if (!decoded.buffer) return this.#hold(target, soundId, decoded.settled, decoded)
    // a replacement opens w/ its own intro, so the game goes straight on to the loop
    if (isIntro) return Promise.resolve()
    this.#swaps.set(player, decoded.buffer, this.#acts.standIn(recording(index)))
    this.#playing = {index, soundId, player, source: trackPick(chosen.track)}
    this.#speedUpSoundId = index >= SK_START && !chosen.fastTrack ? soundId : null
    this.#syncRates()
    const finished = this.#play(target, soundId)
    // a sonic 3 zone keeps the bounds its recording was decoded with
    const isSkAct = index >= SK_START
    const {loopStart, loopEnd} = this.#loopRange(isSkAct ? chosen.track : decoded, decoded.buffer, isSkAct)
    this.#loop(player, decoded.buffer, loopStart, loopEnd)
    // its source holds the recording from here, so only the next act's stays decoded
    if (decoded === this.#aside) this.#swaps.restore(player)
    this.#aside = null
    return finished
  }

  // an intro may last only a tenth of a second, so it waits for its loop too
  #playOwn (target: Target, playing: PlayingTrack, isIntro: boolean): Promise<void> {
    this.#aside = null
    if (!this.#isReserved(playing.index)) this.#drop()
    const {index, soundId, player} = playing, loop = this.#acts.request(recording(index))
    if (loop && !loop.buffer) return this.#hold(target, soundId, loop.settled)
    if (loop?.buffer && !isIntro) {
      this.#swaps.restore(player)
      player.buffer = loop.buffer
    }
    if (index >= SK_START && player.buffer.length <= 1) {
      return this.#skipBroken(target, soundId, this.#sprite.names.get(soundId) ?? '')
    }
    this.#playing = playing
    this.#speedUpSoundId = index >= SK_START ? soundId : null
    this.#syncRates()
    const finished = this.#play(target, soundId)
    // the admitted loop is one exact pass. repeat on the audio clock without a VM frame at the seam
    if (!isIntro && index >= SK_START) {
      const end = loop ? Math.min(loop.sampleCount / loop.rate, player.buffer.duration) : player.buffer.duration
      this.#loop(player, player.buffer, 0, end)
    }
    return finished
  }

  // scratch turns a recording it can't decode into one silent sample, which the game's worker would start every frame.
  // an &k loop waits in silence instead, like a failed act track, & an intro or jingle is over at once
  #skipBroken (target: Target, soundId: string, name: string): Promise<void> {
    this.#warnOnce(`Could not decode ${name}`)
    if (name.endsWith(INTRO_SUFFIX) || ONE_SHOT_SONGS.has(name)) return Promise.resolve()
    return this.#hold(target, soundId, null)
  }

  #loop (player: SoundPlayer, buffer: AudioBuffer, loopStart: number, loopEnd = 0): void {
    const source = player.outputNode
    // a player asked twice in its first 25 ms keeps its running source, which may hold the game's recording
    if (!source || buffer.length <= 1 || source.buffer !== buffer) return
    source.loopStart = loopStart
    source.loopEnd = Math.min(loopEnd || buffer.duration, buffer.duration)
    source.loop = true
  }

  // the track starts late rather than starting as the original & switching; a failed replacement plays the original here
  // * settled is null once the original has failed too, which leaves silence until the game or a setting ends it
  #hold (
    target: Target, soundId: string, settled: Promise<void> | null, decoded: DecodedTrack | null = null,
  ): Promise<void> {
    this.#held?.release()
    return new Promise(resolve => {
      const held: HeldPlay = {
        soundId,
        decoded,
        retry: () => {
          if (this.#held !== held) return
          this.#held = null
          resolve(this.#playSound(target, soundId, true))
        },
        release: () => {
          if (this.#held !== held) return
          this.#held = null
          resolve()
        },
      }
      this.#held = held
      void settled?.then(held.retry)
    })
  }

  // the game stopped this sound (every sound w/o an id), so nothing here may bring it back
  #forget (soundId?: string): void {
    const isOn = soundId === undefined || soundId === (this.#held ?? this.#playing)?.soundId
    if (isOn) this.#aside = null
    if (soundId === undefined || this.#held?.soundId === soundId) this.#held?.release()
    if (soundId === undefined || this.#playing?.soundId === soundId) this.#playing = null
    if (soundId === undefined) {
      this.#oneUpToken++
      this.#oneUpState = 'idle'
      this.#oneUpSoundId = null
      this.#savedCue = ''
      this.#savedSpeedup = false
      this.#currentCue = ''
      this.#tempoSpeedup = false
      this.#speedUpSoundId = null
      this.#refreshingSoundId = null
      this.#introCue = ''
      this.#introSoundId = null
      this.#activeExtra = -1
      this.#syncRates()
    } else {
      if (soundId === this.#oneUpSoundId) {
        this.#oneUpToken++
        this.#oneUpState = 'stopped'
        this.#oneUpSoundId = null
      }
      if (soundId === this.#introSoundId) {
        this.#introCue = ''
        this.#introSoundId = null
      }
      if (soundId === this.#speedUpSoundId) this.#speedUpSoundId = null
      if (soundId === this.#refreshingSoundId) this.#refreshingSoundId = null
    }
  }

  // bring the sounding track in line w/ the settings: ending its pass makes the game's worker play it again, which
  // picks the new recording; the old one plays on until the new one is decoded
  #refresh (): void {
    if (this.#bossPhase) return
    if (this.#held) {
      // w/ the held track's recording set aside, the other one is only there for the act made ready
      if (this.#aside && !this.#isReserved(this.#asked)) this.#drop()
      return this.#held.retry()
    }
    const playing = this.#playing
    if (!playing) {
      if (this.#decoded) {
        const target = this.#prepared >= 0 ? this.#prepared : this.#current()
        const wanted = target >= 0 ? this.#upcoming(target) : null
        if (this.#decoded.data !== wanted?.data) this.#drop()
      }
      return
    }
    const {track, fastTrack} = this.#choose(playing.index)
    if (isSamePick(playing.index, track, playing.source)) {
      this.#dropStale(playing)
      this.#speedUpSoundId = playing.index >= SK_START && !fastTrack ? playing.soundId : null
      this.#syncRates()
      return
    }
    if (this.#refreshingSoundId === playing.soundId && !playing.player.isPlaying) return
    const next = track ? this.#request(track, playing.index) : this.#acts.request(recording(playing.index))
    if (next?.settled && !next.buffer) void next.settled.then(() => this.#refresh())
    else {
      this.#refreshingSoundId = playing.soundId
      playing.player.stop()
    }
  }
}

/** Stops lingering &k continuous sound effect loops cleanly on death, map change or leaving play. */
class EffectsGuard {
  #sprite: SpriteSounds
  #continuousIds: string[]

  constructor (sprite: SpriteSounds) {
    this.#sprite = sprite
    this.#continuousIds = []
    for (const [soundId, name] of sprite.names) {
      if (CONTINUOUS_SFX.has(name)) this.#continuousIds.push(soundId)
    }
  }

  stopContinuous (): void {
    for (const soundId of this.#continuousIds) {
      const player = this.#sprite.bank.getSoundPlayer(soundId)
      if (player?.isPlaying) player.stop()
    }
  }

  dispose (stopFrozen = false): void {
    if (stopFrozen) stopSprite(this.#sprite)
    this.#continuousIds = []
  }
}

/** Gates Sonic's lines by group and frequency, plays custom recordings in their place and captions what is heard. */
class VoiceSwap {
  #sprite: SpriteSounds
  #caption: Report
  #warnOnce: Report
  #swaps = new BufferSwaps()
  #settings: Settings = {}
  #recordings = new Map<string, AudioBuffer>()
  #opening = true
  #speakers = new Set<SoundPlayer>()
  #play: SoundBank['playSound']

  constructor (sprite: SpriteSounds, caption: Report, warnOnce: Report) {
    this.#sprite = sprite
    this.#caption = caption
    this.#warnOnce = warnOnce
    this.#play = sprite.bank.playSound.bind(sprite.bank)
    sprite.bank.playSound = (target, soundId) => this.#playSound(target, soundId)
  }

  // whether a line can be heard now; the game mutes the voice sprite outside play
  get speaking (): boolean {
    for (const speaker of this.#speakers) {
      if (!speaker.isPlaying) this.#speakers.delete(speaker)
    }
    return this.#speakers.size > 0 && this.#sprite.target.volume > 0
  }

  configure (settings: Settings, recordings: Map<string, AudioBuffer>): void {
    this.#settings = settings
    this.#recordings = recordings
    // each line picks its recording as it plays, so an old pack isn't held here
    this.#swaps.restoreAll()
  }

  dispose (stopFrozen = false): void {
    if (stopFrozen) stopSprite(this.#sprite)
    delete (this.#sprite.bank as Partial<SoundBank>).playSound
    this.#swaps.restoreAll()
    this.#speakers.clear()
  }

  // the opening's two halves share one roll. the roll is random, as an even count would always drop the same one of
  // the alternating takes
  #allows (cue: string, group: VoiceGroup): boolean {
    const {voicePack, voiceFrequency} = this.#settings
    if (voicePack === 'off' || this.#settings['voice'+group[0].toUpperCase()+group.slice(1)] === false) return false
    const frequency = percent(voiceFrequency)
    if (cue === 'go') return this.#opening && frequency > 0
    const speaks = frequency === 100 || Math.random() * 100 < frequency
    if (cue === 'here-we') this.#opening = speaks
    return speaks
  }

  #playSound (target: Target, soundId: string): Promise<void> {
    const player = this.#sprite.bank.getSoundPlayer(soundId)
    if (!player) return this.#play(target, soundId)
    const cue = (this.#sprite.names.get(soundId) ?? '').replace(VOICE_PREFIX, ''), group = voiceGroup(cue)
    if (!this.#allows(cue, group)) return Promise.resolve()
    const isCustom = this.#settings.voicePack === 'custom', recording = isCustom ? this.#recordings.get(cue) : undefined
    if (isCustom && !this.#recordings.size) this.#warnOnce('No custom voice lines are loaded, so the Unleashed lines play')
    if (recording) this.#swaps.set(player, recording)
    else this.#swaps.restore(player)
    const finished = this.#play(target, soundId)
    this.#speakers.add(player)
    const text = recording ? GROUP_CAPTIONS[group] : CAPTIONS.get(cue)
    if (text && this.#settings.captions !== false) this.#caption(text)
    return finished
  }
}

// the cue a local file stands for, by its name w/o the folder, extension & optional pack prefix
function cueOf (file: File): string | null {
  const cue = file.name.replace(/^.*[\\/]/, '').replace(/\.[^.]*$/, '').trim().toLowerCase().replace(VOICE_PREFIX, '')
  return CAPTIONS.has(cue) ? cue : null
}

// decode one file at a time, so a pack never holds more than one file's working copy
async function decodeVoices (files: File[], decode: Decode, warn: Report): Promise<Map<string, AudioBuffer>> {
  const recordings = new Map<string, AudioBuffer>()
  for (const file of files) {
    const cue = cueOf(file)
    if (!cue) {
      warn(`${file.name} is not named after a voice cue (${[...CAPTIONS.keys()].join(', ')})`)
      continue
    }
    if (file.size > MAX_VOICE_BYTES) {
      warn(`${file.name} is over ${MAX_VOICE_BYTES / 1024 / 1024} MB`)
      continue
    }
    try {
      const buffer = await decode(file)
      if (buffer.duration > MAX_VOICE_SECONDS) warn(`${file.name} is longer than ${MAX_VOICE_SECONDS} seconds`)
      else recordings.set(cue, buffer)
    } catch (error) {
      warn(`Could not decode ${file.name}: ${errorText(error)}`)
    }
  }
  return recordings
}

class GameAudio implements HfrAudio {
  #scaffold: any
  #caption: Report
  #warn: Report
  #warned = new Set<string>()
  #settings: Settings = {}
  #tracks = new Map<string, MusicTrack>()
  #recordings = new Map<string, AudioBuffer>()
  #voiceLoad = 0
  // the loaded project's stage, which a new project replaces
  #stage: any = null
  #music: MusicSwap | null = null
  #effects: EffectsGuard | null = null
  #boostLoop: SpriteSounds | null = null
  #voice: VoiceSwap | null = null
  // the gain every music sound passes through, for ducking
  #musicBus: {bank: SoundBank; gain: GainNode} | null = null
  #acts: ActTracks
  #ducked = false
  #zone: {value: unknown} | null = null
  #act: {value: unknown} | null = null
  #mode: {value: unknown} | null = null
  #transition: {value: unknown} | null = null
  #carry: {value: unknown} | null = null
  #dead: {value: unknown} | null = null
  #shoes: {value: unknown} | null = null
  #rings: {value: unknown} | null = null
  #lastMap = ''
  #wasSk = false
  #wasDead = false
  #wasMode: unknown = null
  #prevShoes = 0
  #ddzLowRings = false
  #hiddenSuspended = false
  // the players whose stops cut while the hidden tab holds the context suspended
  #cutting = new Set<SoundPlayer>()
  #disposed = false

  constructor (scaffold: any, caption: Report, warn: Report) {
    this.#scaffold = scaffold
    this.#caption = caption
    this.#warn = warn
    this.#acts = new ActTracks(MANAGED_INDEX, this.#decode, (name, error) => {
      this.#warnOnce(`Could not decode ${name}: ${errorText(error)}`)
    }, SK_START, RESIDENT_ON_LOAD)
    if (scaffold.audioEngine) this.#acts.watch(scaffold.audioEngine)
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', this.#onVisibility)
  }

  #shouldSuspendHidden (): boolean {
    return typeof document !== 'undefined' && document.hidden &&
      this.#current() >= SK_START && this.#mode?.value !== 'title'
  }

  // a stop fades for 25 ms on the context's clock. a suspended clock stands still, so the fade would sound on resume
  // * scratch stops every sound as it loads a project, so this covers its stops as well as the ones made here
  #cutStops (): void {
    for (const {isOriginal, sprite} of this.#scaffold.vm.runtime.targets) {
      if (!isOriginal || !sprite.soundBank) continue
      for (const {soundId} of sprite.sounds) {
        const player = sprite.soundBank.getSoundPlayer(soundId)
        if (!player) continue
        player.stop = cutSound
        this.#cutting.add(player)
      }
    }
  }

  #restoreStops (): void {
    for (const player of this.#cutting) delete (player as Partial<SoundPlayer>).stop
    this.#cutting.clear()
  }

  #releaseHiddenSuspend (): void {
    if (!this.#hiddenSuspended) return
    this.#hiddenSuspended = false
    this.#restoreStops()
    const context: AudioContext | undefined = this.#scaffold.audioEngine?.audioContext
    if (context && context.state !== 'closed') void context.resume().catch(() => {})
  }

  // freeze web audio across tab switches for &k zones even when auto-pause is off or during endings
  #onVisibility = (): void => {
    const context: AudioContext | undefined = this.#scaffold.audioEngine?.audioContext
    if (!context) return
    if (document.hidden) {
      if (this.#shouldSuspendHidden() && context.state === 'running') {
        this.#hiddenSuspended = true
        this.#cutStops()
        void context.suspend().catch(() => {})
      }
    } else {
      // a project replaced while hidden may not have had its step yet, so its frozen sounds end before the resume
      const stage = this.#scaffold.vm?.runtime?.getTargetForStage() ?? null
      if (this.#hiddenSuspended && stage !== this.#stage) this.#detach(true)
      this.#releaseHiddenSuspend()
    }
  }

  // music, voice & sfx reach the game as stage variables its sprites already apply, so only master is mixed here
  apply (settings: Settings): void {
    if (this.#disposed) return
    this.#settings = {...settings}
    this.#attach()
    this.#mixMaster()
    this.#music?.configure(this.#settings, this.#tracks)
    this.#voice?.configure(this.#settings, this.#recordings)
  }

  #currentMap = () => zones[Number(this.#zone?.value) - 1]?.maps[Number(this.#act?.value) - 1]

  #current = (): number => {
    const map = this.#currentMap()
    return map ? map.stage - 1 : -1
  }

  tick (): void {
    if (this.#disposed) return
    this.#attach()
    const loadedMap = this.#currentMap()
    const index = loadedMap ? loadedMap.stage - 1 : -1
    const mode = this.#mode?.value
    const dead = Number(this.#dead?.value) !== 0
    const transition = Number(this.#transition?.value)
    const mapKey = `${this.#zone?.value ?? ''}:${this.#act?.value ?? ''}`
    if (index >= SK_START || this.#wasSk) {
      const mapChanged = this.#lastMap !== '' && mapKey !== this.#lastMap
      const leftPlay = this.#wasMode === 'play' && mode !== 'play' && mode !== 'ending'
      if ((dead && !this.#wasDead) || mapChanged || leftPlay) this.#effects?.stopContinuous()
    }
    const respawned = this.#wasDead && !dead
    this.#lastMap = mapKey
    this.#wasSk = index >= SK_START
    this.#wasDead = dead
    this.#wasMode = mode
    this.#music?.pause(index >= SK_START && (mode === 'pause' || mode === 'options' || mode === 'controls'))
    if (index < SK_START || mode === 'title' || mode === 'ending' || mode === 'clear') {
      this.#prevShoes = 0
      this.#ddzLowRings = false
    } else if (mode === 'play') {
      const shoes = Number(this.#shoes?.value) || 0
      if (shoes > this.#prevShoes) this.#music?.setTempoSpeedUp(true)
      else if (this.#prevShoes > 0 && shoes === 0) this.#music?.setTempoSpeedUp(false)
      this.#prevShoes = shoes
      if (index === DOOMSDAY_INDEX) {
        if (respawned) this.#ddzLowRings = false
        const rings = Number(this.#rings?.value)
        const lowRings = Number.isFinite(rings) && rings <= 10
        if (lowRings !== this.#ddzLowRings) {
          this.#ddzLowRings = lowRings
          this.#music?.setTempoSpeedUp(lowRings)
        }
      } else {
        this.#ddzLowRings = false
      }
    }
    if (index >= 0 && mode === 'play') {
      this.#music?.follow(index, transition === RESULTS)
    } else if (mode === 'title' || mode === 'ending' || mode === 'clear') {
      this.#music?.settle(mode, index, Boolean(Number(this.#carry?.value)))
    }
    const ducked = Boolean(this.#settings.ducking) && this.#voice !== null && this.#voice.speaking
    if (ducked === this.#ducked) return
    this.#ducked = ducked
    this.#glide(this.#musicBus?.gain, ducked ? DUCK_GAIN : 1, ducked ? DUCK_ATTACK : DUCK_RELEASE)
  }

  async prepare (act: number): Promise<void> {
    if (this.#disposed || !Number.isInteger(act) || !stages[act - 1]) return
    this.#attach()
    const loaded = this.#currentMap()
    // a private map can be playing a resident boss cue under the same displayed stage
    if (this.#mode?.value === 'play' && loaded?.stage === act && loaded.audio !== stages[act - 1].audio) return
    await this.#music?.prepare(act - 1)
  }

  setTracks (tracks: Map<string, MusicTrack>): void {
    if (this.#disposed) return
    this.#tracks = new Map(tracks)
    this.#warned.clear()
    this.#music?.configure(this.#settings, this.#tracks)
  }

  // the files replace the whole pack, unless none of them can be used; an empty list clears it
  async setVoices (files: File[]): Promise<void> {
    if (this.#disposed) return
    const load = ++this.#voiceLoad
    const recordings = await decodeVoices(files, this.#decode, message => {
      if (load === this.#voiceLoad) this.#warn(message)
    })
    if (load !== this.#voiceLoad) return
    if (files.length && !recordings.size) throw Error('No playable clips matched a voice cue.')
    this.#recordings = recordings
    this.#voice?.configure(this.#settings, recordings)
  }

  dispose (): void {
    if (this.#disposed) return
    this.#disposed = true
    this.#voiceLoad++
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', this.#onVisibility)
    this.#glide(this.#scaffold.audioEngine?.inputNode, 1, MASTER_GLIDE)
    this.#detach(this.#hiddenSuspended)
    this.#acts.dispose()
    this.#tracks.clear()
    this.#recordings.clear()
    this.#releaseHiddenSuspend()
  }

  #warnOnce = (message: string): void => {
    if (this.#disposed || this.#warned.has(message)) return
    this.#warned.add(message)
    this.#warn(message)
  }

  #decode = async (data: Blob): Promise<AudioBuffer> => {
    const context: AudioContext | undefined = this.#scaffold.audioEngine?.audioContext
    if (!context) throw new Error('This browser has no audio output')
    return context.decodeAudioData(await data.arrayBuffer())
  }

  #mixMaster (): void {
    this.#glide(this.#scaffold.audioEngine?.inputNode, percent(this.#settings.master) / 100, MASTER_GLIDE)
  }

  #glide (node: GainNode | undefined, value: number, timeConstant: number): void {
    node?.gain.setTargetAtTime(value, node.context.currentTime, timeConstant)
  }

  // the project may load after this is made, or be replaced, so every step checks the stage is still the same one
  #attach (): void {
    const runtime = this.#scaffold.vm?.runtime, engine = this.#scaffold.audioEngine
    const stage = runtime?.getTargetForStage()
    if (!stage || !engine || stage === this.#stage) return
    this.#detach(this.#hiddenSuspended)
    this.#stage = stage
    this.#mixMaster()
    this.#mode = stage.lookupVariableByNameAndType('mode', '')
    this.#zone = stage.lookupVariableByNameAndType('s3k_zone_index', '')
    this.#act = stage.lookupVariableByNameAndType('s3k_act', '')
    this.#transition = stage.lookupVariableByNameAndType('s3k_transition_state', '')
    this.#carry = stage.lookupVariableByNameAndType('s3k_zone_carry', '')
    this.#dead = stage.lookupVariableByNameAndType('s3k_dead', '')
    this.#shoes = stage.lookupVariableByNameAndType('s3k_shoes_ticks', '')
    this.#rings = stage.lookupVariableByNameAndType('rings', '')
    try {
      this.#hook(runtime, engine)
    } catch (error) {
      // the game keeps its own sound, but for packed act loops; holding the stage stops a retry every step
      this.#detach(this.#hiddenSuspended)
      this.#releaseHiddenSuspend()
      this.#stage = stage
      this.#warnOnce('Could not connect the audio settings: '+errorText(error))
      return
    }
    if (!this.#shouldSuspendHidden()) this.#releaseHiddenSuspend()
    else if (this.#hiddenSuspended) this.#cutStops()
  }

  #hook (runtime: any, engine: any): void {
    const music = findSprite(runtime, MUSIC_SPRITE), effects = findSprite(runtime, EFFECTS_SPRITE)
    const boostLoop = findSprite(runtime, BOOST_LOOP_SPRITE), voice = findSprite(runtime, VOICE_SPRITE)
    if (!music || !voice) this.#warnOnce('This project has no music or voice sprite, so some audio settings do nothing')
    if (music) {
      const players = new Set<SoundPlayer>()
      for (const id of music.names.keys()) {
        const player = music.bank.getSoundPlayer(id)
        if (player) players.add(player)
      }
      this.#acts.prune(players)
      const gain: GainNode = engine.audioContext.createGain()
      gain.connect(engine.getInputNode())
      this.#musicBus = {bank: music.bank, gain}
      this.#route(music.bank, {getInputNode: () => gain})
      this.#music = new MusicSwap(music, this.#acts, this.#decode, this.#warnOnce, this.#current)
      this.#music.configure(this.#settings, this.#tracks)
    }
    if (effects) this.#effects = new EffectsGuard(effects)
    if (boostLoop) this.#boostLoop = boostLoop
    if (voice) {
      this.#voice = new VoiceSwap(voice, this.#caption, this.#warnOnce)
      this.#voice.configure(this.#settings, this.#recordings)
    }
  }

  #detach (stopFrozen = false): void {
    this.#music?.dispose(stopFrozen)
    this.#effects?.dispose(stopFrozen)
    if (stopFrozen && this.#boostLoop) stopSprite(this.#boostLoop)
    this.#voice?.dispose(stopFrozen)
    this.#restoreStops()
    if (this.#musicBus) {
      this.#route(this.#musicBus.bank, this.#scaffold.audioEngine)
      this.#musicBus.gain.disconnect()
    }
    this.#music = this.#effects = this.#boostLoop = this.#voice = this.#musicBus = this.#stage = null
    this.#zone = this.#act = this.#mode = this.#transition = this.#carry = null
    this.#dead = this.#shoes = this.#rings = null
    this.#lastMap = ''
    this.#wasSk = false
    this.#wasDead = false
    this.#wasMode = null
    this.#prevShoes = 0
    this.#ddzLowRings = false
    this.#ducked = false
  }

  // a bank clones its prime chain for each sound's first play, so later sounds follow the prime's output
  #route (bank: SoundBank, output: {getInputNode (): AudioNode}): void {
    bank.effectChainPrime.connect(output)
    for (const chain of bank.soundEffects.values()) chain.connect(output)
  }
}

/** Connects the HFR page's audio settings to a scaffolding player.
 *
 * Call `tick` after each VM step. Make this before `loadProject` to keep the act music packed until it is needed.
 * Made after, it still works, with every track already decoded.
 */
export function createAudio (scaffold: any, caption: (s: string) => void, warn: (s: string) => void): HfrAudio {
  const audio = new GameAudio(scaffold, caption, warn)
  // closures, so a caller can pass a method on its own
  return {
    apply: settings => audio.apply(settings),
    tick: () => audio.tick(),
    prepare: act => audio.prepare(act),
    setTracks: tracks => audio.setTracks(tracks),
    setVoices: files => audio.setVoices(files),
    dispose: () => audio.dispose(),
  }
}
