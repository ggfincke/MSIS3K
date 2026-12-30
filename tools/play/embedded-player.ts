// tools/play/embedded-player.ts
// decode and verify an offline export's archive and pinned extension blobs for the native player

import {EXTENSIONS} from '../core/turbowarp-extensions.mjs'

interface EmbeddedPayload {
  archive: {id: string; label: string; profile: string; sha256: string; audioSampleRate: number | null}
  size: number
  extensions: {id: string; sha256: string; bytes: string}[]
}

export interface EmbeddedExtension {
  id: string
  url: string
  file: string
  sha256: string
  route: string
}

export interface EmbeddedPlayerData {
  archive: EmbeddedPayload['archive']
  bytes: ArrayBuffer | null
  extensions: EmbeddedExtension[]
  revoke: () => void
}

const HEX_SHA256 = /^[0-9a-f]{64}$/
const SHA_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
])

function toHex(bytes: Uint8Array): string {
  let out = ''
  for (let i = 0; i < bytes.length; i++) out += bytes[i].toString(16).padStart(2, '0')
  return out
}

// pure-js fips 180-4 fallback for safari file:// pages where crypto.subtle is unavailable
export function sha256Fallback(bytes: Uint8Array): string {
  let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a
  let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19
  const w = new Uint32Array(64)
  const block = new Uint8Array(64)
  const view = new DataView(block.buffer)
  const len = bytes.length
  const compress = (src: Uint8Array, off: number) => {
    for (let i = 0; i < 16; i++) {
      const p = off + i * 4
      w[i] = ((src[p] << 24) | (src[p + 1] << 16) | (src[p + 2] << 8) | src[p + 3]) >>> 0
    }
    for (let i = 16; i < 64; i++) {
      const s0 = ((w[i - 15] >>> 7) | (w[i - 15] << 25)) ^ ((w[i - 15] >>> 18) | (w[i - 15] << 14)) ^ (w[i - 15] >>> 3)
      const s1 = ((w[i - 2] >>> 17) | (w[i - 2] << 15)) ^ ((w[i - 2] >>> 19) | (w[i - 2] << 13)) ^ (w[i - 2] >>> 10)
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0
    }
    let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7
    for (let i = 0; i < 64; i++) {
      const s1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7))
      const ch = (e & f) ^ (~e & g)
      const t1 = (h + s1 + ch + SHA_K[i] + w[i]) >>> 0
      const s0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10))
      const maj = (a & b) ^ (a & c) ^ (b & c)
      const t2 = (s0 + maj) >>> 0
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0
    }
    h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0
    h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0
  }
  let pos = 0
  for (; pos + 64 <= len; pos += 64) compress(bytes, pos)
  const rem = len - pos
  block.set(bytes.subarray(pos))
  block[rem] = 0x80
  if (rem >= 56) {
    compress(block, 0)
    block.fill(0)
  }
  const bits = BigInt(len) * 8n
  view.setUint32(56, Number(bits >> 32n), false)
  view.setUint32(60, Number(bits & 0xffffffffn), false)
  compress(block, 0)
  const digest = new Uint8Array(32)
  const out = new DataView(digest.buffer)
  for (const [i, val] of [h0, h1, h2, h3, h4, h5, h6, h7].entries()) out.setUint32(i * 4, val, false)
  return toHex(digest)
}

async function sha256Hex(bytes: Uint8Array<ArrayBuffer>): Promise<string> {
  if (globalThis.crypto?.subtle) {
    return toHex(new Uint8Array(await globalThis.crypto.subtle.digest('SHA-256', bytes)))
  }
  return sha256Fallback(bytes)
}

function decodeBase64(encoded: string): Uint8Array<ArrayBuffer> {
  const data = atob(encoded)
  const bytes = new Uint8Array(new ArrayBuffer(data.length))
  for (let i = 0; i < data.length; i++) bytes[i] = data.charCodeAt(i)
  return bytes
}

// pop one chunk element at a time & clear textContent before remove so a static NodeList never retains all DOM text
function readArchive(size: number): Uint8Array<ArrayBuffer> {
  if (!Number.isSafeInteger(size) || size <= 0) throw new Error('Invalid offline archive size.')
  const bytes = new Uint8Array(new ArrayBuffer(size))
  let offset = 0
  for (;;) {
    const part = document.querySelector('[data-msis3-part]')
    if (!part) break
    const encoded = part.textContent ?? ''
    part.textContent = ''
    part.remove()
    if (!encoded) throw new Error('Empty offline archive part.')
    let data: string
    try { data = atob(encoded) } catch { throw new Error('Corrupt offline archive part.') }
    if (!data.length || offset + data.length > size) throw new Error('Corrupt offline archive size.')
    for (let i = 0; i < data.length; i++) bytes[offset + i] = data.charCodeAt(i)
    offset += data.length
  }
  if (offset !== size) throw new Error('Incomplete offline archive.')
  return bytes
}

export async function embeddedPlayer(): Promise<EmbeddedPlayerData | null> {
  const element = document.getElementById('msis3-payload')
  if (!element) return null
  const payload: EmbeddedPayload = JSON.parse(element.textContent ?? '')
  if (!payload?.archive || !HEX_SHA256.test(payload.archive.sha256)) {
    throw new Error('Invalid offline archive digest.')
  }
  if (!Array.isArray(payload.extensions) || payload.extensions.length !== EXTENSIONS.length) {
    throw new Error('Unexpected offline extension inventory.')
  }
  const urls: string[] = []
  const revoke = () => {
    for (const url of urls) URL.revokeObjectURL(url)
    urls.length = 0
  }
  try {
    const extensions: EmbeddedExtension[] = []
    for (const entry of EXTENSIONS) {
      const matches = payload.extensions.filter(resource => resource.id === entry.id)
      if (matches.length !== 1 || matches[0].sha256 !== entry.sha256) {
        throw new Error('Missing pinned extension: ' + entry.id)
      }
      const extBytes = decodeBase64(matches[0].bytes)
      if (await sha256Hex(extBytes) !== entry.sha256) {
        throw new Error('Tampered pinned extension: ' + entry.id)
      }
      const route = URL.createObjectURL(new Blob([extBytes], {type: 'text/javascript'}))
      urls.push(route)
      extensions.push({...entry, route})
    }
    const bytes = readArchive(payload.size)
    if (await sha256Hex(bytes) !== payload.archive.sha256) {
      throw new Error('Offline archive checksum did not match.')
    }
    return {archive: payload.archive, bytes: bytes.buffer, extensions, revoke}
  } catch (error) {
    revoke()
    throw error
  }
}
