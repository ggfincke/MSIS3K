// web/audio.ts
// swap the player's soundtrack & voice lines into the running game, and mix, gate & caption them

import {ActTracks, type SoundPlayer} from './act-tracks.ts'

export interface MusicTrack {
  data: Blob
  // seconds
  loopStart: number
  title: string
}

export interface HfrAudio {
  apply (settings: Record<string, any>): void
  tick (): void
  // resolves once the act's music (1 to 12, in play order) can start at once, or never will. it comes after the load &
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
const VOICE_SPRITE = 'S3K Voice'
const INTRO_SUFFIX = '-intro'
const VOICE_PREFIX = 'unleashed-voice-'

// each act in play order: its sound name in the game & its sonic 3 & knuckles music id; 09 & 0a are flying battery's
const ACTS = [
  ['angel-island-act1', '01'], ['angel-island-act2', '02'], ['hydrocity-act1', '03'], ['hydrocity-act2', '04'],
  ['marble-garden-act1', '05'], ['marble-garden-act2', '06'], ['carnival-night-act1', '07'], ['carnival-night-act2', '08'],
  ['icecap-act1', '0b'], ['icecap-act2', '0c'], ['launch-base-act1', '0d'], ['launch-base-act2', '0e'],
] as const
const ACT_INDEX = new Map<string, number>(ACTS.map(([name], index) => [name, index]))
// s3k_transition_state while an act's results are up
const RESULTS = 2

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

/** Replaces players' decoded audio, remembering each one's own so it can be put back.
 *
 * A player reads its buffer only as it starts, so a swap never disturbs what is already sounding.
 */
class BufferSwaps {
  #originals = new Map<SoundPlayer, AudioBuffer>()

  set (player: SoundPlayer, buffer: AudioBuffer): void {
    if (!this.#originals.has(player)) this.#originals.set(player, player.buffer)
    player.buffer = buffer
  }

  restore (player: SoundPlayer): void {
    const original = this.#originals.get(player)
    if (!original) return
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
  source: Blob | null
}

// the one replacement track held decoded, as a song takes 50 MB or more; buffer stays null until it is ready
interface DecodedTrack {
  data: Blob
  loopStart: number
  buffer: AudioBuffer | null
  settled: Promise<void>
}

// a game request kept waiting for a decode; retry plays it & release drops it
interface HeldPlay {
  soundId: string
  retry: () => void
  release: () => void
}

/** Plays each act's music, the game's own or a replacement, through the game's own music players.
 *
 * The game still starts, stops, mutes and fades the track. A replacement loops inside its player.
 * Either is decoded only around its use, and a play that comes before it is ready waits.
 * Boss, jingle, invincibility, cutscene and drowning music always stays the game's.
 */
class MusicSwap {
  #sprite: SpriteSounds
  #acts: ActTracks
  #decode: Decode
  #warnOnce: Report
  #swaps = new BufferSwaps()
  #settings: Settings = {}
  #tracks = new Map<string, MusicTrack>()
  #failed = new WeakSet<Blob>()
  #decoded: DecodedTrack | null = null
  #held: HeldPlay | null = null
  // the act track the game has on
  #playing: PlayingTrack | null = null
  #predicted = -1
  // an act made ready before its start, until the game plays any act's track
  #prepared = -1
  // the act whose track the game last asked for, & the first act of the zone whose last results have come up
  #asked = -1
  #finished = -1
  #play: SoundBank['playSound']

  constructor (sprite: SpriteSounds, acts: ActTracks, decode: Decode, warnOnce: Report) {
    this.#sprite = sprite
    this.#acts = acts
    this.#decode = decode
    this.#warnOnce = warnOnce
    const {bank} = sprite
    const stop = bank.stop.bind(bank), stopAllSounds = bank.stopAllSounds.bind(bank)
    this.#play = bank.playSound.bind(bank)
    bank.playSound = (target, soundId) => this.#playSound(target, soundId)
    bank.stop = (target, soundId) => {
      this.#forget(soundId)
      stop(target, soundId)
    }
    bank.stopAllSounds = target => {
      this.#forget()
      stopAllSounds(target)
    }
  }

  configure (settings: Settings, tracks: Map<string, MusicTrack>): void {
    this.#settings = settings
    this.#tracks = tracks
    this.#predicted = -1
    this.#refresh()
  }

  // each step, w/ the loaded act: keep decoded what the game may play next
  follow (loaded: number, isResults: boolean): void {
    const index = this.#prepared < 0 ? loaded : this.#prepared, first = index - index % 2
    // three zones load act 2's map before act 1 is over, so the track tells whose results these are
    if (isResults && this.#asked === first + 1) this.#finished = first
    else if (this.#finished !== first) this.#finished = -1
    this.#predict(index)
    this.#keep(index)
  }

  async prepare (index: number): Promise<void> {
    this.#prepared = index
    this.#keep(index)
    // a replacement that can't be decoded leaves the game's own recording to wait for
    while (this.#prepared === index) {
      const track = this.#choose(index), next = track ? this.#request(track) : this.#acts.request(index)
      if (!next?.settled || next.buffer) return
      await next.settled
    }
  }

  // both acts of the zone, as a respawn or act change gives no notice, & the next zone's first once this one is over
  #keep (index: number): void {
    const first = index - index % 2, wanted = [index, index ^ 1]
    if (this.#finished === first && first + 2 < ACTS.length) wanted.push(first + 2)
    this.#acts.keep(wanted.filter(act => !this.#choose(act)))
  }

  // decode the act's replacement early; only between act tracks, so the one playing keeps its decoded copy
  #predict (index: number): void {
    if (index === this.#predicted || this.#playing || this.#held) return
    this.#predicted = index
    const track = this.#choose(index)
    if (track) this.#request(track)
  }

  dispose (): void {
    const {bank} = this.#sprite
    for (const method of ['playSound', 'stop', 'stopAllSounds'] as const) delete (bank as Partial<SoundBank>)[method]
    const playing = this.#playing, held = this.#held
    this.#playing = null
    this.#prepared = -1
    this.#drop()
    // the game's worker plays its own recording once the replacement's wait ends, or silence where that is packed
    if (playing?.source) playing.player.stop()
    held?.release()
  }

  // the track to play in place of the game's own, or null where that is the pick or the pick is missing or broken
  #choose (index: number, report = false): MusicTrack | null {
    const [name, id] = ACTS[index]
    const override = this.#settings['track'+String(index + 1).padStart(2, '0')] ?? 'inherit'
    const source = override === 'inherit' ? this.#settings.soundtrack : override
    if (source !== 'remastered' && source !== 'prototype') return null
    const track = this.#tracks.get(source === 'prototype' ? id+'_proto' : id)
    if (track && !this.#failed.has(track.data)) return track
    // a failed decode has already been reported by title
    if (report && !track) this.#warnOnce(this.#tracks.size ? `No ${source} music for ${name}` : 'No remastered soundtrack is loaded')
    return null
  }

  #request (track: MusicTrack): DecodedTrack {
    if (this.#decoded?.data === track.data) return this.#decoded
    this.#drop()
    const decoded: DecodedTrack = {data: track.data, loopStart: track.loopStart, buffer: null, settled: Promise.resolve()}
    decoded.settled = this.#decode(track.data).then(buffer => {
      // a track replaced while it decoded is let go here
      if (this.#decoded === decoded) decoded.buffer = buffer
    }, error => {
      this.#failed.add(track.data)
      this.#warnOnce(`Could not decode ${track.title}: ${errorText(error)}`)
    })
    this.#decoded = decoded
    return decoded
  }

  #drop (): void {
    this.#swaps.restoreAll()
    this.#decoded = null
  }

  #playSound (target: Target, soundId: string): Promise<void> {
    const name = this.#sprite.names.get(soundId) ?? '', isIntro = name.endsWith(INTRO_SUFFIX)
    const index = ACT_INDEX.get(isIntro ? name.slice(0, -INTRO_SUFFIX.length) : name)
    const player = this.#sprite.bank.getSoundPlayer(soundId)
    if (index === undefined || !player) return this.#play(target, soundId)
    this.#playing = null
    this.#prepared = -1
    this.#asked = index
    const track = this.#choose(index, true)
    if (!track) return this.#playOwn(target, {index, soundId, player, source: null}, isIntro)
    const decoded = this.#request(track)
    if (!decoded.buffer) return this.#hold(target, soundId, decoded.settled)
    // a replacement opens w/ its own intro, so the game goes straight on to the loop
    if (isIntro) return Promise.resolve()
    this.#swaps.set(player, decoded.buffer)
    this.#playing = {index, soundId, player, source: decoded.data}
    const finished = this.#play(target, soundId)
    this.#loop(player, decoded)
    return finished
  }

  // an intro may last only a tenth of a second, so it waits for its loop too
  #playOwn (target: Target, playing: PlayingTrack, isIntro: boolean): Promise<void> {
    this.#drop()
    const {index, soundId, player} = playing, loop = this.#acts.request(index)
    if (loop && !loop.buffer) return this.#hold(target, soundId, loop.settled)
    if (loop?.buffer && !isIntro) this.#swaps.set(player, loop.buffer)
    this.#playing = playing
    return this.#play(target, soundId)
  }

  #loop (player: SoundPlayer, {buffer, loopStart}: DecodedTrack): void {
    const source = player.outputNode
    // a player asked twice in its first 25 ms keeps its running source, which may hold the game's recording
    if (!source || !buffer || source.buffer !== buffer) return
    source.loopStart = loopStart > 0 && loopStart < buffer.duration ? loopStart : 0
    source.loopEnd = buffer.duration
    source.loop = true
  }

  // the track starts late rather than starting as the original & switching; a failed replacement plays the original here
  // * settled is null once the original has failed too, which leaves silence until the game or a setting ends it
  #hold (target: Target, soundId: string, settled: Promise<void> | null): Promise<void> {
    this.#held?.release()
    return new Promise(resolve => {
      const held: HeldPlay = {
        soundId,
        retry: () => {
          if (this.#held !== held) return
          this.#held = null
          resolve(this.#playSound(target, soundId))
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
    if (soundId === undefined || this.#held?.soundId === soundId) this.#held?.release()
    if (soundId === undefined || this.#playing?.soundId === soundId) this.#playing = null
  }

  // bring the sounding track in line w/ the settings: ending its pass makes the game's worker play it again, which
  // picks the new recording; the old one plays on until the new one is decoded
  #refresh (): void {
    if (this.#held) return this.#held.retry()
    const playing = this.#playing
    if (!playing) return
    const track = this.#choose(playing.index)
    if ((track?.data ?? null) === playing.source) return
    const next = track ? this.#request(track) : this.#acts.request(playing.index)
    if (next?.settled && !next.buffer) void next.settled.then(() => this.#refresh())
    else playing.player.stop()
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

  dispose (): void {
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
  #voice: VoiceSwap | null = null
  // the gain every music sound passes through, for ducking
  #musicBus: {bank: SoundBank; gain: GainNode} | null = null
  #acts: ActTracks
  #ducked = false
  #zone: {value: unknown} | null = null
  #act: {value: unknown} | null = null
  #transition: {value: unknown} | null = null
  #disposed = false

  constructor (scaffold: any, caption: Report, warn: Report) {
    this.#scaffold = scaffold
    this.#caption = caption
    this.#warn = warn
    this.#acts = new ActTracks(ACT_INDEX, this.#decode, (name, error) => {
      this.#warnOnce(`Could not decode ${name}: ${errorText(error)}`)
    })
    if (scaffold.audioEngine) this.#acts.watch(scaffold.audioEngine)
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

  tick (): void {
    if (this.#disposed) return
    this.#attach()
    if (this.#zone && this.#act) {
      const index = (Number(this.#zone.value) - 1) * 2 + Number(this.#act.value) - 1
      if (index >= 0 && index < ACTS.length) this.#music?.follow(index, Number(this.#transition?.value) === RESULTS)
    }
    const ducked = Boolean(this.#settings.ducking) && this.#voice !== null && this.#voice.speaking
    if (ducked === this.#ducked) return
    this.#ducked = ducked
    this.#glide(this.#musicBus?.gain, ducked ? DUCK_GAIN : 1, ducked ? DUCK_ATTACK : DUCK_RELEASE)
  }

  async prepare (act: number): Promise<void> {
    if (this.#disposed) return
    this.#attach()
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
    this.#glide(this.#scaffold.audioEngine?.inputNode, 1, MASTER_GLIDE)
    this.#detach()
    this.#acts.dispose()
    this.#tracks.clear()
    this.#recordings.clear()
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
    this.#detach()
    this.#stage = stage
    this.#mixMaster()
    this.#zone = stage.lookupVariableByNameAndType('s3k_zone_index', '')
    this.#act = stage.lookupVariableByNameAndType('s3k_act', '')
    this.#transition = stage.lookupVariableByNameAndType('s3k_transition_state', '')
    try {
      this.#hook(runtime, engine)
    } catch (error) {
      // the game keeps its own sound, but for packed act loops; holding the stage stops a retry every step
      this.#detach()
      this.#stage = stage
      this.#warnOnce('Could not connect the audio settings: '+errorText(error))
    }
  }

  #hook (runtime: any, engine: any): void {
    const music = findSprite(runtime, MUSIC_SPRITE), voice = findSprite(runtime, VOICE_SPRITE)
    if (!music || !voice) this.#warnOnce('This project has no music or voice sprite, so some audio settings do nothing')
    if (music) {
      const gain: GainNode = engine.audioContext.createGain()
      gain.connect(engine.getInputNode())
      this.#musicBus = {bank: music.bank, gain}
      this.#route(music.bank, {getInputNode: () => gain})
      this.#music = new MusicSwap(music, this.#acts, this.#decode, this.#warnOnce)
      this.#music.configure(this.#settings, this.#tracks)
    }
    if (voice) {
      this.#voice = new VoiceSwap(voice, this.#caption, this.#warnOnce)
      this.#voice.configure(this.#settings, this.#recordings)
    }
  }

  #detach (): void {
    this.#music?.dispose()
    this.#voice?.dispose()
    if (this.#musicBus) {
      this.#route(this.#musicBus.bank, this.#scaffold.audioEngine)
      this.#musicBus.gain.disconnect()
    }
    this.#music = this.#voice = this.#musicBus = this.#stage = this.#zone = this.#act = this.#transition = null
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
