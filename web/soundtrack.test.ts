// web/soundtrack.test.ts
// test binary OPCK parsing, comment/trailing-comma metadata cleanup, loop points & ogg vorbis rate probing

import assert from 'node:assert/strict'
import test from 'node:test'
import {openSoundtrack} from './soundtrack.ts'

function oggVorbisFixture (sampleRate: number): Uint8Array {
  // minimal ogg page header (27 bytes) + 1 segment entry + 30-byte vorbis id packet
  const bytes = new Uint8Array(27 + 1 + 30)
  const view = new DataView(bytes.buffer)
  bytes.set(Buffer.from('OggS', 'ascii'), 0)
  bytes[26] = 1
  bytes[27] = 30
  bytes.set(Buffer.from('\x01vorbis', 'ascii'), 28)
  view.setUint32(28 + 12, sampleRate, true)
  return bytes
}

function packOpck (entries: Array<[string, Uint8Array]>, {version = 3, corruptOffset = false} = {}): Blob {
  const enc = new TextEncoder()
  const encoded = entries.map(([path, data]) => ({pathBytes: enc.encode(path), data}))
  const indexBytes = encoded.reduce((n, e) => n + 2 + e.pathBytes.length + 8, 0)
  const contentStart = 20 + indexBytes
  let cursor = contentStart
  const chunks: Uint8Array[] = []

  const header = new Uint8Array(20)
  const hView = new DataView(header.buffer)
  header.set(Buffer.from('OPCK', 'ascii'), 0)
  hView.setUint32(4, version, true)
  hView.setUint32(12, indexBytes, true)
  hView.setUint32(16, encoded.length, true)
  chunks.push(header)

  for (const entry of encoded) {
    const rec = new Uint8Array(2 + entry.pathBytes.length + 8)
    const rView = new DataView(rec.buffer)
    rView.setUint16(0, entry.pathBytes.length, true)
    rec.set(entry.pathBytes, 2)
    rView.setUint32(2 + entry.pathBytes.length, corruptOffset ? cursor + 9999 : cursor, true)
    rView.setUint32(2 + entry.pathBytes.length + 4, entry.data.length, true)
    chunks.push(rec)
    cursor += entry.data.length
  }
  for (const entry of encoded) chunks.push(entry.data)
  return new Blob(chunks)
}

test('openSoundtrack parses OPCK index, strips comments/trailing commas preserving strings & reads loop points', async () => {
  const metadata = `{
    // line comment
    /* block comment */
    "01_aiz": { "File": "aiz1.ogg", "LoopStart": "0x5dc0", "Name": "Angel Island // not a comment, /* kept */", },
    "02_hcz": { "File": "hcz1.ogg", "LoopStart": "48000", "Name": "Hydrocity", },
    "03_missing": { "File": "missing.ogg", "LoopStart": 0 },
  }`
  const blob = packOpck([
    ['Data\\Audio\\Remastered\\audio_replacements.json', new TextEncoder().encode(metadata)],
    ['data/audio/remastered/aiz1.ogg', oggVorbisFixture(48000)],
    ['data/audio/remastered/hcz1.ogg', oggVorbisFixture(44100)],
  ])
  const tracks = await openSoundtrack(blob)
  assert.equal(tracks.size, 2)
  assert.equal(tracks.get('01_aiz')?.loopStart, 0x5dc0 / 48000)
  assert.equal(tracks.get('01_aiz')?.title, 'Angel Island // not a comment, /* kept */')
  assert.equal(tracks.get('02_hcz')?.loopStart, 48000 / 44100)
  assert.equal(tracks.has('03_missing'), false)
})

test('openSoundtrack rejects bad magic, wrong version, out-of-bounds entries & non-vorbis tracks', async () => {
  await assert.rejects(openSoundtrack(new Blob([new TextEncoder().encode('NOPE'.padEnd(24, '\0'))])), /Not a Sonic 3 A\.I\.R\. audio package/)
  await assert.rejects(openSoundtrack(packOpck([], {version: 2})), /Unsupported audio package version: 2/)
  await assert.rejects(
    openSoundtrack(packOpck([['data/audio/remastered/audio_replacements.json', new Uint8Array(4)]], {corruptOffset: true})),
    /out of bounds/,
  )
  const badOgg = packOpck([
    ['data/audio/remastered/audio_replacements.json', new TextEncoder().encode('{"t1":{"File":"t1.ogg"}}')],
    ['data/audio/remastered/t1.ogg', new TextEncoder().encode('NOT_AN_OGG_FILE_PADDING_1234567890')],
  ])
  await assert.rejects(openSoundtrack(badOgg), /not Ogg Vorbis audio/)
})
