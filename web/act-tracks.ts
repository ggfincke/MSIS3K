// web/act-tracks.ts
// hold the game's act loops packed & decode them on request, as all twelve take 250 MB decoded

// the parts of scratch-audio this file touches
export interface SoundPlayer {
  buffer: AudioBuffer
  outputNode: AudioBufferSourceNode | null
  isPlaying: boolean
  play (): void
  stop (): void
  dispose (): void
}

interface Sound {
  name: string
  data: Uint8Array<ArrayBuffer>
}

interface AudioEngine {
  decodeSoundPlayer (sound: Sound): Promise<SoundPlayer>
}

type Decode = (data: Blob) => Promise<AudioBuffer>
type Fail = (name: string, error: unknown) => void

export interface ActTrack {
  name: string
  data: Blob
  player: SoundPlayer
  // the one silent sample its player holds while the loop is packed
  standIn: AudioBuffer
  buffer: AudioBuffer | null
  // set only while it decodes, & never rejects
  settled: Promise<void> | null
  failed: boolean
}

/** Keeps each act loop's packed bytes as the game loads, and its decoded audio only while it is wanted.
 *
 * Whoever plays a loop has to put its `buffer` in the player first.
 */
export class ActTracks {
  #indexes: ReadonlyMap<string, number>
  #decode: Decode
  #fail: Fail
  #tracks = new Map<number, ActTrack>()
  #engine: AudioEngine | null = null

  constructor (indexes: ReadonlyMap<string, number>, decode: Decode, fail: Fail) {
    this.#indexes = indexes
    this.#decode = decode
    this.#fail = fail
  }

  // the vm decodes every sound of a project as it loads it, so this has to come before the load
  watch (engine: AudioEngine): void {
    const decode = engine.decodeSoundPlayer.bind(engine)
    engine.decodeSoundPlayer = async sound => {
      const index = this.#indexes.get(sound.name)
      if (index === undefined) return decode(sound)
      // an empty sound decodes to a single silent sample
      const player = await decode({...sound, data: new Uint8Array()})
      this.#tracks.set(index, this.#pack(sound, player))
      return player
    }
    this.#engine = engine
  }

  // the act's loop, decoding if it isn't ready; undefined where the game holds its own decoded copy
  request (index: number): ActTrack | undefined {
    const track = this.#tracks.get(index)
    if (!track || track.buffer || track.settled || track.failed) return track
    track.settled = this.#decode(track.data).then(buffer => {
      track.buffer = buffer
    }, error => {
      track.failed = true
      this.#fail(track.name, error)
    }).finally(() => {
      track.settled = null
    })
    return track
  }

  // decode these acts, the first one first, & let the others go
  keep (wanted: number[]): void {
    for (const [index, track] of this.#tracks) {
      if (!wanted.includes(index)) this.#release(track)
    }
    for (const index of wanted) this.request(index)
  }

  dispose (): void {
    if (this.#engine) delete (this.#engine as Partial<AudioEngine>).decodeSoundPlayer
    this.#engine = null
    this.#tracks.clear()
  }

  #pack ({name, data}: Sound, player: SoundPlayer): ActTrack {
    const standIn = player.buffer, play = player.play.bind(player)
    // ! a stand-in ends at once & the game's worker would start it again every frame, so it stays silent instead
    player.play = () => {
      if (player.buffer !== standIn) play()
    }
    return {name, data: new Blob([data]), player, standIn, buffer: null, settled: null, failed: false}
  }

  // * a loop that is sounding is never let go, as the game's worker would have to wait to play it again
  #release (track: ActTrack): void {
    const {player, buffer} = track
    if (!buffer || (player.isPlaying && player.outputNode?.buffer === buffer)) return
    // an idle player still holds its last source, & that the audio
    if (!player.isPlaying) player.dispose()
    if (player.buffer === buffer) player.buffer = track.standIn
    track.buffer = null
  }
}
