// web/soundtrack.ts
// read the remastered tracks out of a player-supplied Sonic 3 A.I.R. audioremaster.bin

export interface SoundtrackTrack {
  // an Ogg Vorbis slice of the opened file
  data: Blob
  // seconds
  loopStart: number
  loopEnd?: number
  title: string
}

interface PackedFile {
  offset: number
  length: number
}

const HEADER_BYTES = 20
const FORMAT_VERSION = 3
const AUDIO_FOLDER = 'data/audio/remastered/'
const METADATA_PATH = AUDIO_FOLDER+'audio_replacements.json'

// ceilings on what is read into memory; the official metadata is ~10 KB
const MAX_INDEX_BYTES = 4 * 1024 * 1024
const MAX_METADATA_BYTES = 1024 * 1024
// the u16 path length, u32 offset & u32 length around an empty path
const MIN_ENTRY_BYTES = 10

// an ogg page header w/ a full segment table, then the 30-byte vorbis identification packet
const OGG_PAGE_HEADER_BYTES = 27
const VORBIS_ID_BYTES = 30
const OGG_PROBE_BYTES = OGG_PAGE_HEADER_BYTES + 255 + VORBIS_ID_BYTES

// each alternative also matches when unterminated, so hostile text still scans in linear time
const JSON_STRING = String.raw`"(?:\\[\s\S]|[^"\\])*"?`
const STRINGS_AND_COMMENTS = new RegExp(JSON_STRING+String.raw`|\/\*[\s\S]*?(?:\*\/|$)|\/\/[^\r\n]*`, 'g')
const STRINGS_AND_TRAILING_COMMAS = new RegExp(JSON_STRING+String.raw`|,(?=\s*[}\]])`, 'g')

const readView = async (blob: Blob): Promise<DataView> => new DataView(await blob.arrayBuffer())

const hasAscii = (view: DataView, offset: number, text: string): boolean =>
  offset + text.length <= view.byteLength &&
  [...text].every((char, index) => view.getUint8(offset + index) === char.charCodeAt(0))

// the index writes native paths, so match them w/o regard to case or slash direction
const normalizePath = (path: string): string => path.replaceAll('\\', '/').toLowerCase()

function isRecord (value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

// check the header & every entry's bounds before any content is sliced
async function readIndex (file: Blob): Promise<Map<string, PackedFile>> {
  const header = await readView(file.slice(0, HEADER_BYTES))
  if (header.byteLength < HEADER_BYTES || !hasAscii(header, 0, 'OPCK')) throw new Error('Not a Sonic 3 A.I.R. audio package')
  const version = header.getUint32(4, true), indexBytes = header.getUint32(12, true), count = header.getUint32(16, true)
  if (version !== FORMAT_VERSION) throw new Error('Unsupported audio package version: '+version)
  const contentStart = HEADER_BYTES + indexBytes
  if (indexBytes > MAX_INDEX_BYTES || contentStart > file.size || count * MIN_ENTRY_BYTES > indexBytes) throw new Error('Damaged audio package index')

  const index = await readView(file.slice(HEADER_BYTES, contentStart))
  const decoder = new TextDecoder('utf-8', {fatal:true})
  const files = new Map<string, PackedFile>()
  let cursor = 0
  for (let i = 0; i < count; i++) {
    if (cursor + MIN_ENTRY_BYTES > indexBytes) throw new Error('Damaged audio package index')
    const pathStart = cursor + 2, pathEnd = pathStart + index.getUint16(cursor, true)
    if (pathEnd + 8 > indexBytes) throw new Error('Damaged audio package index')
    const path = decoder.decode(new Uint8Array(index.buffer, pathStart, pathEnd - pathStart))
    const offset = index.getUint32(pathEnd, true), length = index.getUint32(pathEnd + 4, true)
    if (offset < contentStart || offset + length > file.size) throw new Error('Audio package entry is out of bounds: '+path)
    files.set(normalizePath(path), {offset, length})
    cursor = pathEnd + 8
  }
  if (cursor !== indexBytes) throw new Error('Damaged audio package index')
  return files
}

// the game's json reader allows comments & trailing commas, and Blob.text() already drops a BOM
async function readMetadata (blob: Blob): Promise<Record<string, unknown>> {
  if (blob.size > MAX_METADATA_BYTES) throw new Error('Audio package metadata is too large')
  const json = (await blob.text())
    .replace(STRINGS_AND_COMMENTS, match => match.startsWith('"') ? match : ' ')
    .replace(STRINGS_AND_TRAILING_COMMAS, match => match.startsWith('"') ? match : '')
  const metadata: unknown = JSON.parse(json)
  if (!isRecord(metadata)) throw new Error('Audio package metadata is not an object')
  return metadata
}

// preserve explicit zero so a loop end can distinguish it from an omitted boundary
function parseLoopSamples (value: unknown): number | undefined {
  const raw = typeof value === 'string' ? value.trim() : value
  if (raw === undefined || raw === null || raw === '') return undefined
  return typeof raw === 'number' || (typeof raw === 'string' && /^(?:\d+|0x[\da-f]+)$/i.test(raw)) ? Number(raw) : NaN
}

function parseLoopStart (value: unknown, id: string): number {
  const samples = parseLoopSamples(value) ?? 0
  if (!Number.isSafeInteger(samples) || samples < 0) throw new Error('Invalid loop start for track '+id)
  return samples
}

// keep the track playable through the end of the file if its loop end is invalid
function parseLoopEnd (
  value: unknown, startSamples: number, id: string, rate: number, warn: (message: string) => void,
): number | undefined {
  const samples = parseLoopSamples(value)
  if (samples === undefined) return undefined
  if (!Number.isSafeInteger(samples) || samples < 0) {
    warn('Ignoring invalid loop end for track '+id)
    return undefined
  }
  if (samples <= startSamples) {
    warn('Ignoring loop end at or before loop start for track '+id)
    return undefined
  }
  return samples / rate
}

// LoopStart counts samples at the file's own rate, which only its vorbis identification header states
async function readSampleRate (data: Blob, id: string): Promise<number> {
  const view = await readView(data.slice(0, OGG_PROBE_BYTES))
  if (view.byteLength >= OGG_PAGE_HEADER_BYTES && hasAscii(view, 0, 'OggS')) {
    const packet = OGG_PAGE_HEADER_BYTES + view.getUint8(26)
    if (packet + VORBIS_ID_BYTES <= view.byteLength && hasAscii(view, packet, '\x01vorbis')) {
      const sampleRate = view.getUint32(packet + 12, true)
      if (sampleRate > 0) return sampleRate
    }
  }
  throw new Error('Track '+id+' is not Ogg Vorbis audio')
}

/** Opens an audioremaster.bin and maps each lowercase track ID to its audio, loop point and title.
 *
 * Tracks stay lazy slices of `file`. Metadata entries without a packed file are skipped; a damaged package throws.
 */
export async function openSoundtrack (
  file: Blob,
  warn: (message: string) => void = message => console.warn(message),
): Promise<Map<string, SoundtrackTrack>> {
  const files = await readIndex(file)
  const slice = ({offset, length}: PackedFile, type: string): Blob => file.slice(offset, offset + length, type)
  const metadataFile = files.get(METADATA_PATH)
  if (!metadataFile) throw new Error('Audio package has no remastered soundtrack')
  const metadata = await readMetadata(slice(metadataFile, 'application/json'))

  const tracks = new Map<string, SoundtrackTrack>()
  let firstError: unknown
  for (const [id, entry] of Object.entries(metadata)) {
    if (!isRecord(entry) || typeof entry.File !== 'string') continue
    const packed = files.get(normalizePath(AUDIO_FOLDER+entry.File))
    if (!packed) continue
    const data = slice(packed, 'audio/ogg')
    const key = id.toLowerCase()
    try {
      const rate = await readSampleRate(data, id)
      const startSamples = parseLoopStart(entry.LoopStart, id)
      const loopStart = startSamples / rate
      const loopEnd = parseLoopEnd(entry.LoopEnd, startSamples, id, rate, warn)
      const title = typeof entry.Name === 'string' && entry.Name ? entry.Name : id
      tracks.set(key, loopEnd === undefined ? {data, loopStart, title} : {data, loopStart, loopEnd, title})
    } catch (error) {
      // a damaged replacement leaves this cue on the built-in recording
      firstError ??= error
    }
  }
  if (!tracks.size) throw firstError ?? new Error('Audio package has no playable tracks')
  return tracks
}
