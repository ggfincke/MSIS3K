// web/hosting/worker.ts
// stream content-addressed hfr archives from private r2 and delegate all other paths to static assets

export interface AssetsBinding {
  fetch(request: Request): Promise<Response>
}

export interface R2Range {
  offset?: number
  length?: number
  suffix?: number
}

export interface R2Object {
  key: string
  size: number
  etag: string
  httpEtag: string
  uploaded?: Date
  range?: R2Range
  writeHttpMetadata(headers: Headers): void
}

export interface R2ObjectBody extends R2Object {
  body: ReadableStream<Uint8Array> | null
}

export interface R2GetOptions {
  range?: R2Range | Headers
}

export interface R2Bucket {
  head(key: string): Promise<R2Object | null>
  get(key: string, options?: R2GetOptions): Promise<R2ObjectBody | null>
}

export interface Env {
  ASSETS: AssetsBinding
  GAME: R2Bucket
}

type ParsedRange =
  | {kind: 'bounds'; start: number; end: number | null}
  | {kind: 'suffix'; suffix: number}
  | {kind: 'invalid'}

interface ResolvedRange {
  offset: number
  end: number
  length: number
}

const ARCHIVE_PATH = /^\/archives\/([0-9a-f]{64})\.sb3$/
const ARCHIVE_CACHE_CONTROL = 'public, max-age=31536000, immutable'
const DEFAULT_CONTENT_TYPE = 'application/octet-stream'
const ALLOWED_METHODS = 'GET, HEAD'

// parse a single bytes= range spec; non-bytes units & multi-range headers return null so callers serve full 200 ok
function parseSingleByteRange(header: string): ParsedRange | null {
  const trimmed = header.trim()
  if (!/^bytes=/i.test(trimmed)) return null
  const spec = trimmed.slice(6).trim()
  if (spec.includes(',')) return null
  const match = /^(\d*)-(\d*)$/.exec(spec)
  if (!match || (!match[1] && !match[2])) return {kind: 'invalid'}
  if (!match[1]) {
    const suffix = Number(match[2])
    return Number.isSafeInteger(suffix) && suffix > 0 ? {kind: 'suffix', suffix} : {kind: 'invalid'}
  }
  const start = Number(match[1])
  if (!Number.isSafeInteger(start)) return {kind: 'invalid'}
  if (!match[2]) return {kind: 'bounds', start, end: null}
  const end = Number(match[2])
  if (!Number.isSafeInteger(end) || end < start) return {kind: 'invalid'}
  return {kind: 'bounds', start, end}
}

function resolveByteRange(parsed: ParsedRange, size: number): ResolvedRange | null {
  if (size <= 0 || parsed.kind === 'invalid') return null
  if (parsed.kind === 'suffix') {
    const length = Math.min(parsed.suffix, size)
    return {offset: size - length, end: size - 1, length}
  }
  if (parsed.start >= size) return null
  const end = parsed.end === null ? size - 1 : Math.min(parsed.end, size - 1)
  return end < parsed.start ? null : {offset: parsed.start, end, length: end - parsed.start + 1}
}

function etagOf(object: R2Object): string {
  return object.httpEtag || `"${object.etag}"`
}

function uploadedDateOf(object: R2Object): Date | null {
  return object.uploaded instanceof Date && !Number.isNaN(object.uploaded.getTime()) ? object.uploaded : null
}

function stripWeakPrefix(tag: string): string {
  return tag.startsWith('W/') ? tag.slice(2) : tag
}

function etagListMatches(header: string, etag: string): boolean {
  const trimmed = header.trim()
  if (trimmed === '*') return true
  const target = stripWeakPrefix(etag)
  for (const token of trimmed.split(',')) {
    if (stripWeakPrefix(token.trim()) === target) return true
  }
  return false
}

// rfc 9110 §13.1.3: evaluate if-none-match first (weak comparison); fall back to if-modified-since only when absent
function isNotModified(request: Request, object: R2Object): boolean {
  const ifNoneMatch = request.headers.get('if-none-match')
  if (ifNoneMatch !== null) return etagListMatches(ifNoneMatch, etagOf(object))
  const ifModifiedSince = request.headers.get('if-modified-since')
  const uploaded = uploadedDateOf(object)
  if (!ifModifiedSince || !uploaded) return false
  const since = Date.parse(ifModifiedSince)
  if (Number.isNaN(since)) return false
  return Math.floor(uploaded.getTime() / 1000) * 1000 <= since
}

// rfc 9110 §13.1.5: weak etags never match if-range; mismatch ignores range and returns full 200 ok
function matchesIfRange(request: Request, object: R2Object): boolean {
  const ifRange = request.headers.get('if-range')?.trim()
  if (!ifRange) return true
  if (ifRange.startsWith('W/')) return false
  if (ifRange.startsWith('"')) return ifRange === etagOf(object)
  const uploaded = uploadedDateOf(object)
  if (!uploaded) return false
  const parsed = Date.parse(ifRange)
  return !Number.isNaN(parsed) && parsed === Math.floor(uploaded.getTime() / 1000) * 1000
}

function archiveHeaders(object: R2Object, contentLength?: number): Headers {
  const headers = new Headers()
  object.writeHttpMetadata?.(headers)
  if (!headers.has('content-type')) headers.set('content-type', DEFAULT_CONTENT_TYPE)
  headers.set('cache-control', ARCHIVE_CACHE_CONTROL)
  headers.set('etag', etagOf(object))
  headers.set('accept-ranges', 'bytes')
  headers.set('x-content-type-options', 'nosniff')
  const uploaded = uploadedDateOf(object)
  if (uploaded) headers.set('last-modified', uploaded.toUTCString())
  if (contentLength !== undefined) headers.set('content-length', String(contentLength))
  return headers
}

function notModifiedResponse(object: R2Object): Response {
  const headers = new Headers({
    'cache-control': ARCHIVE_CACHE_CONTROL,
    etag: etagOf(object),
    'x-content-type-options': 'nosniff',
  })
  const uploaded = uploadedDateOf(object)
  if (uploaded) headers.set('last-modified', uploaded.toUTCString())
  return new Response(null, {status: 304, headers})
}

function rangeNotSatisfiableResponse(object: R2Object): Response {
  return new Response(null, {
    status: 416,
    headers: {
      'accept-ranges': 'bytes',
      'cache-control': ARCHIVE_CACHE_CONTROL,
      'content-range': `bytes */${object.size}`,
      etag: etagOf(object),
      'x-content-type-options': 'nosniff',
    },
  })
}

function plainError(status: number, body: string | null, extra?: Record<string, string>): Response {
  return new Response(body, {
    status,
    headers: {
      'cache-control': 'no-store',
      'content-type': 'text/plain; charset=utf-8',
      'x-content-type-options': 'nosniff',
      ...extra,
    },
  })
}

// stream a validated archive key from private r2; uncached full gets use one r2 read, head & 304/416 avoid body reads
async function handleArchive(request: Request, env: Env, key: string): Promise<Response> {
  if (request.method === 'HEAD') {
    const head = await env.GAME.head(key)
    if (!head) return plainError(404, null)
    if (isNotModified(request, head)) return notModifiedResponse(head)
    return new Response(null, {status: 200, headers: archiveHeaders(head, head.size)})
  }

  const rawRange = request.headers.get('range')
  const parsedRange = rawRange === null ? null : parseSingleByteRange(rawRange)
  const hasConditional = request.headers.has('if-none-match') || request.headers.has('if-modified-since')

  if (!parsedRange && !hasConditional) {
    const object = await env.GAME.get(key)
    if (!object) return plainError(404, 'Not Found')
    return new Response(object.body, {status: 200, headers: archiveHeaders(object, object.size)})
  }

  const head = await env.GAME.head(key)
  if (!head) return plainError(404, 'Not Found')
  if (hasConditional && isNotModified(request, head)) return notModifiedResponse(head)

  if (parsedRange && matchesIfRange(request, head)) {
    const resolved = resolveByteRange(parsedRange, head.size)
    if (!resolved) return rangeNotSatisfiableResponse(head)
    const partial = await env.GAME.get(key, {range: {offset: resolved.offset, length: resolved.length}})
    if (!partial) return plainError(404, 'Not Found')
    if (partial.size <= resolved.offset) return rangeNotSatisfiableResponse(partial)
    const end = Math.min(resolved.offset + resolved.length - 1, partial.size - 1)
    const length = end - resolved.offset + 1
    const headers = archiveHeaders(partial, length)
    headers.set('content-range', `bytes ${resolved.offset}-${end}/${partial.size}`)
    return new Response(partial.body, {status: 206, headers})
  }

  const object = await env.GAME.get(key)
  if (!object) return plainError(404, 'Not Found')
  return new Response(object.body, {status: 200, headers: archiveHeaders(object, object.size)})
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url)
    if (url.pathname === '/archives' || url.pathname.startsWith('/archives/')) {
      if (request.method !== 'GET' && request.method !== 'HEAD') {
        return plainError(405, 'Method Not Allowed', {allow: ALLOWED_METHODS})
      }
      const match = ARCHIVE_PATH.exec(url.pathname)
      if (!match) return plainError(404, request.method === 'HEAD' ? null : 'Not Found')
      return handleArchive(request, env, `archives/${match[1]}.sb3`)
    }
    return env.ASSETS.fetch(request)
  },
}
