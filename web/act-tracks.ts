// web/act-tracks.ts
// keep the campaign loops packed until the active zone requests them

// the parts of scratch-audio this file touches
export interface SoundPlayer {
  buffer: AudioBuffer
  outputNode: AudioBufferSourceNode | null
  isPlaying: boolean
  playbackRate?: number
  play (): void
  stop (): void
  dispose (): void
  setPlaybackRate? (value: number): void
}

interface Sound {
  name: string
  data: Uint8Array<ArrayBuffer>
  rate: number
  sampleCount: number
}

interface AudioEngine {
  audioContext: AudioContext
  decodeSoundPlayer (sound: Sound): Promise<SoundPlayer>
}

type Decode = (data: Blob) => Promise<AudioBuffer>
type Fail = (name: string, error: unknown) => void

export interface ActTrack {
  name: string
  data: Blob
  rate: number
  sampleCount: number
  lossless: boolean
  player: SoundPlayer
  // the one silent sample its player holds while the loop is packed
  standIn: AudioBuffer
  buffer: AudioBuffer | null
  // set only while it decodes, & never rejects
  settled: Promise<void> | null
  failed: boolean
}

// check for fLaC or RIFF headers so lossless loops keep tight length bounds while MP3 tiers allow frame padding
const isLosslessHeader = (data: Uint8Array): boolean =>
  data.length >= 4 && (
    (data[0] === 0x66 && data[1] === 0x4c && data[2] === 0x61 && data[3] === 0x43) ||
    (data[0] === 0x52 && data[1] === 0x49 && data[2] === 0x46 && data[3] === 0x46)
  )

// decodeAudioData resamples across browser decoders & codecs w/ small filter-tail rounding differences
function checkPass ({rate, sampleCount, lossless}: ActTrack, buffer: AudioBuffer, outputRate: number): void {
  if (rate !== 44_100 || !Number.isSafeInteger(sampleCount) || sampleCount <= 1) {
    throw Error('Invalid project loop rate or length')
  }
  if (!Number.isFinite(outputRate) || outputRate <= 0 || buffer.sampleRate !== outputRate) {
    throw Error('Unexpected decoded sample rate')
  }
  const frames = sampleCount * outputRate / rate
  const slack = !lossless ? Math.max(16, Math.ceil(outputRate * 0.1))
    : outputRate === rate ? 4 : Math.max(8, Math.ceil(outputRate * 0.002))
  if (Math.abs(buffer.length - frames) > slack) {
    throw Error('Decoded length differs from the measured loop')
  }
}

/** Keeps campaign act loops packed as bytes on load, and releases ending-only tracks outside ending zones.
 *
 * Whoever plays a packed track has to put its `buffer` in the player first.
 */
export class ActTracks {
  #indexes: ReadonlyMap<string, number>
  #decode: Decode
  #fail: Fail
  #firstMeasured: number
  #residentOnLoad: ReadonlySet<number>
  #tracks = new Map<number, ActTrack>()
  #wanted: number[] = []
  #engine: AudioEngine | null = null
  #epoch = 0
  #slotTokens = new Map<number, number>()

  constructor (
    indexes: ReadonlyMap<string, number>,
    decode: Decode,
    fail: Fail,
    firstMeasured = 0,
    residentOnLoad: ReadonlySet<number> = new Set(),
  ) {
    this.#indexes = indexes
    this.#decode = decode
    this.#fail = fail
    this.#firstMeasured = firstMeasured
    this.#residentOnLoad = residentOnLoad
  }

  // the vm decodes every sound of a project as it loads it, so this has to come before the load
  watch (engine: AudioEngine): void {
    this.#epoch++
    this.#slotTokens.clear()
    const decode = engine.decodeSoundPlayer.bind(engine)
    engine.decodeSoundPlayer = async sound => {
      const index = this.#indexes.get(sound.name)
      if (index === undefined) return decode(sound)
      const epoch = this.#epoch
      const slotToken = (this.#slotTokens.get(index) ?? 0) + 1
      this.#slotTokens.set(index, slotToken)
      const resident = this.#residentOnLoad.has(index)
      const lossless = isLosslessHeader(sound.data)
      const data = new Blob([sound.data])
      // act loops decode to a silent sample on load; resident-on-load tracks keep their full buffer until evicted
      const player = await decode(resident ? sound : {...sound, data: new Uint8Array()})
      if (this.#engine === engine && this.#epoch === epoch && this.#slotTokens.get(index) === slotToken) {
        const previous = this.#tracks.get(index)
        if (previous) this.#release(previous, true)
        const buffer = resident && player.buffer.length > 1 ? player.buffer : null
        const standIn = buffer
          ? engine.audioContext.createBuffer(1, 1, engine.audioContext.sampleRate)
          : player.buffer
        this.#tracks.set(index, this.#pack(sound, {data, lossless, standIn, buffer}, player))
      }
      return player
    }
    this.#engine = engine
  }

  standIn (index: number): AudioBuffer | undefined {
    return this.#tracks.get(index)?.standIn
  }

  // drop entries left over from a previously loaded project whose players are no longer attached
  prune (activePlayers: Set<SoundPlayer>): void {
    this.#epoch++
    this.#slotTokens.clear()
    for (const [index, track] of [...this.#tracks]) {
      if (activePlayers.has(track.player)) continue
      this.#release(track, true)
      this.#tracks.delete(index)
    }
  }

  // the track's buffer, decoding if it isn't ready; undefined where the game holds its own decoded copy
  request (index: number): ActTrack | undefined {
    const track = this.#tracks.get(index)
    if (!track || track.buffer || track.settled || track.failed) return track
    const pending = this.#decode(track.data).then(buffer => {
      if (track.settled !== pending || !this.#engine) return
      if (buffer.length <= 1 || !buffer.sampleRate) throw Error('Empty decoded recording')
      if (index >= this.#firstMeasured) checkPass(track, buffer, this.#engine.audioContext.sampleRate)
      track.buffer = buffer
    }).catch(error => {
      if (track.settled !== pending) return
      track.failed = true
      this.#fail(track.name, error)
    }).finally(() => {
      if (track.settled === pending) {
        track.settled = null
        this.#pump()
      }
    })
    track.settled = pending
    return track
  }

  // decode these tracks in order, one background decode at a time, & let the others go
  keep (wanted: number[]): void {
    const unique = [...new Set(wanted)]
    this.#wanted = unique
    const keepSet = new Set(unique)
    for (const [index, track] of this.#tracks) {
      if (!keepSet.has(index)) this.#release(track)
    }
    this.#pump()
  }

  // release any evicted buffers whose players have now gone idle
  sweep (): void {
    const keepSet = new Set(this.#wanted)
    for (const [index, track] of this.#tracks) {
      if (!keepSet.has(index) && track.buffer) this.#release(track)
    }
  }

  dispose (): void {
    this.#epoch++
    this.#slotTokens.clear()
    if (this.#engine) delete (this.#engine as Partial<AudioEngine>).decodeSoundPlayer
    this.#engine = null
    this.#wanted = []
    for (const track of this.#tracks.values()) this.#release(track, true)
    this.#tracks.clear()
  }

  // serialize background prefetches so an entering act never contends w/ its sibling's decodeAudioData
  #pump (): void {
    for (const index of this.#wanted) {
      const track = this.#tracks.get(index)
      if (!track || track.buffer || track.failed) continue
      if (track.settled) return
      this.request(index)
      return
    }
  }

  #pack (
    {name, rate, sampleCount}: Sound,
    packed: {data: Blob; lossless: boolean; standIn: AudioBuffer; buffer: AudioBuffer | null},
    player: SoundPlayer,
  ): ActTrack {
    const {data, lossless, standIn, buffer} = packed
    const play = player.play.bind(player)
    // ! a stand-in ends at once & the game's worker would start it again every frame, so it stays silent instead
    player.play = () => {
      if (player.buffer !== standIn) play()
    }
    return {name, data, rate, sampleCount, lossless, player, standIn, buffer, settled: null, failed: false}
  }

  // * a loop that is sounding is never let go during play, unless force=true on dispose/reload
  #release (track: ActTrack, force = false): void {
    // decodeAudioData cannot be aborted. discard the completion even if a new request is already pending
    track.settled = null
    const {player, buffer} = track
    if (!buffer) return
    if (player.isPlaying && player.outputNode?.buffer === buffer) {
      if (!force) return
      player.stop()
    }
    // an idle player still holds its last source, & that the audio
    if (!player.isPlaying) player.dispose()
    if (player.buffer === buffer) player.buffer = track.standIn
    track.buffer = null
  }
}
