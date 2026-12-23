// web/hosting/worker.test.ts
// test r2 archive confinement, byte-range parsing, conditional headers & asset passthrough in worker.ts

import assert from 'node:assert/strict'
import test from 'node:test'
import worker, {type Env, type R2Bucket, type R2GetOptions, type R2Object, type R2ObjectBody} from './worker.ts'

const HASH = 'a'.repeat(64)
const PAYLOAD = new Uint8Array(Array.from({length: 100}, (_, i) => i))
const UPLOADED = new Date('2026-12-01T12:00:00.000Z')
const ETAG = '"etag-100"'

function makeEnv (stored: Record<string, Uint8Array> = {[`archives/${HASH}.sb3`]: PAYLOAD}) {
  const calls = {head: 0, get: 0, assets: 0, ranges: [] as Array<R2GetOptions | undefined>}
  const makeObj = (key: string, bytes: Uint8Array): R2Object => ({
    key, size: bytes.length, etag: 'etag-100', httpEtag: ETAG, uploaded: UPLOADED,
    writeHttpMetadata (headers: Headers) { headers.set('content-type', 'application/octet-stream') },
  })
  const GAME: R2Bucket = {
    async head (key) {
      calls.head++
      const bytes = stored[key]
      return bytes ? makeObj(key, bytes) : null
    },
    async get (key, options) {
      calls.get++
      calls.ranges.push(options)
      const bytes = stored[key]
      if (!bytes) return null
      let slice = bytes
      if (options?.range && !('get' in options.range)) {
        const {offset = 0, length = bytes.length - offset} = options.range
        slice = bytes.subarray(offset, offset + length)
      }
      const body = new ReadableStream<Uint8Array>({
        start (controller) { controller.enqueue(slice); controller.close() },
      })
      return {...makeObj(key, bytes), body} as R2ObjectBody
    },
  }
  const ASSETS = {
    async fetch (request: Request) {
      calls.assets++
      return new Response('asset:' + new URL(request.url).pathname, {status: 200})
    },
  }
  return {env: {ASSETS, GAME} as Env, calls}
}

const req = (path: string, init?: RequestInit) => new Request('https://example.test' + path, init)

test('worker confines /archives/ paths, enforces GET/HEAD and delegates other paths to ASSETS', async () => {
  const {env, calls} = makeEnv()
  const asset = await worker.fetch(req('/index.html'), env)
  assert.equal(asset.status, 200)
  assert.equal(await asset.text(), 'asset:/index.html')
  assert.equal(calls.assets, 1)

  const method = await worker.fetch(req(`/archives/${HASH}.sb3`, {method: 'POST'}), env)
  assert.equal(method.status, 405)
  assert.equal(method.headers.get('allow'), 'GET, HEAD')

  for (const bad of ['/archives', '/archives/', `/archives/sub/${HASH}.sb3`, `/archives/${HASH}.sb3.bak`, `/archives/${'A'.repeat(64)}.sb3`, '/archives/short.sb3']) {
    const res = await worker.fetch(req(bad), env)
    assert.equal(res.status, 404, bad)
  }
  assert.equal(calls.get, 0)
  assert.equal(calls.head, 0)
})

test('worker handles HEAD, full GET, single/suffix/open-ended/multi-range and 416 responses', async () => {
  const {env, calls} = makeEnv()
  const head = await worker.fetch(req(`/archives/${HASH}.sb3`, {method: 'HEAD'}), env)
  assert.equal(head.status, 200)
  assert.equal(head.headers.get('content-length'), '100')
  assert.equal(head.headers.get('accept-ranges'), 'bytes')
  assert.equal(calls.get, 0)

  const full = await worker.fetch(req(`/archives/${HASH}.sb3`), env)
  assert.equal(full.status, 200)
  assert.equal((await full.bytes()).length, 100)
  assert.equal(calls.get, 1)

  const partial = await worker.fetch(req(`/archives/${HASH}.sb3`, {headers: {range: 'bytes=10-19'}}), env)
  assert.equal(partial.status, 206)
  assert.equal(partial.headers.get('content-range'), 'bytes 10-19/100')
  assert.deepEqual([...await partial.bytes()], Array.from({length: 10}, (_, i) => 10 + i))

  const suffix = await worker.fetch(req(`/archives/${HASH}.sb3`, {headers: {range: 'bytes=-5'}}), env)
  assert.equal(suffix.status, 206)
  assert.equal(suffix.headers.get('content-range'), 'bytes 95-99/100')
  assert.deepEqual([...await suffix.bytes()], [95, 96, 97, 98, 99])

  const open = await worker.fetch(req(`/archives/${HASH}.sb3`, {headers: {range: 'bytes=90-'}}), env)
  assert.equal(open.status, 206)
  assert.equal(open.headers.get('content-range'), 'bytes 90-99/100')

  // multi-range falls back to full 200 ok
  const multi = await worker.fetch(req(`/archives/${HASH}.sb3`, {headers: {range: 'bytes=0-1, 5-6'}}), env)
  assert.equal(multi.status, 200)

  // unsatisfiable range returns 416 without calling GAME.get
  const getsBefore = calls.get
  const bad = await worker.fetch(req(`/archives/${HASH}.sb3`, {headers: {range: 'bytes=200-250'}}), env)
  assert.equal(bad.status, 416)
  assert.equal(bad.headers.get('content-range'), 'bytes */100')
  assert.equal(calls.get, getsBefore)
})

test('worker applies If-None-Match over If-Modified-Since and rejects weak ETags in If-Range', async () => {
  const {env, calls} = makeEnv()
  const notMod = await worker.fetch(req(`/archives/${HASH}.sb3`, {headers: {'if-none-match': `W/${ETAG}`}}), env)
  assert.equal(notMod.status, 304)
  assert.equal(calls.get, 0)

  // rfc 9110: if-none-match present & non-matching overrides matching if-modified-since
  const override = await worker.fetch(req(`/archives/${HASH}.sb3`, {
    headers: {'if-none-match': '"other"', 'if-modified-since': UPLOADED.toUTCString()},
  }), env)
  assert.equal(override.status, 200)
  assert.equal(calls.get, 1)

  const ims = await worker.fetch(req(`/archives/${HASH}.sb3`, {headers: {'if-modified-since': UPLOADED.toUTCString()}}), env)
  assert.equal(ims.status, 304)
  assert.equal(calls.get, 1)

  // weak if-range must ignore range and serve full 200 ok
  const weakRange = await worker.fetch(req(`/archives/${HASH}.sb3`, {
    headers: {range: 'bytes=0-9', 'if-range': `W/${ETAG}`},
  }), env)
  assert.equal(weakRange.status, 200)
  assert.equal((await weakRange.bytes()).length, 100)

  // strong matching if-range serves 206
  const strongRange = await worker.fetch(req(`/archives/${HASH}.sb3`, {
    headers: {range: 'bytes=0-9', 'if-range': ETAG},
  }), env)
  assert.equal(strongRange.status, 206)
})
