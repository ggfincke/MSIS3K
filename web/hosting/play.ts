// web/hosting/play.ts
// serve the exported player and its pinned campaign on loopback

import {createReadStream, readFileSync} from 'node:fs'
import {createServer} from 'node:http'
import {join, extname} from 'node:path'
import {pipeline} from 'node:stream'

const root = import.meta.dirname
const receipt = JSON.parse(readFileSync(join(root, 'receipt.json'), 'utf8'))
const port = Number(process.env.PORT ?? 4173)
if (!Number.isInteger(port) || port < 1 || port > 65535) throw Error('Invalid PORT')
const host = '127.0.0.1:' + port
const types: Record<string, string> = {
  '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css',
  '.png': 'image/png', '.txt': 'text/plain', '.sb3': 'application/octet-stream',
}
const routes = new Map<string, string>()
for (const name of Object.keys(receipt.files)) {
  if (name.startsWith('public/')) routes.set(name.slice('public'.length), name)
  if (name === receipt.archive) routes.set('/' + name, name)
}
routes.set('/', 'public/index.html')

const server = createServer((request, response) => {
  if (request.headers.host !== host) return response.writeHead(403).end()
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return response.writeHead(405, {Allow: 'GET, HEAD'}).end()
  }
  const name = routes.get(request.url?.split('?')[0] ?? '')
  if (!name) return response.writeHead(404).end()
  const {bytes, sha256} = receipt.files[name]
  const etag = '"' + sha256 + '"'
  response.setHeader('ETag', etag)
  response.setHeader('Cache-Control', 'no-cache')
  response.setHeader('X-Content-Type-Options', 'nosniff')
  if (request.headers['if-none-match'] === etag) return response.writeHead(304).end()
  response.writeHead(200, {'Content-Type': types[extname(name)], 'Content-Length': bytes})
  if (request.method === 'HEAD') return response.end()
  pipeline(createReadStream(join(root, name)), response, error => {
    if (error && error.code !== 'ERR_STREAM_PREMATURE_CLOSE') console.error(error.message)
  })
})
server.on('error', error => {
  console.error(error.message, 'To change port, set PORT before running this command.')
  process.exitCode = 1
})
server.listen(port, '127.0.0.1', () => console.log('Open http://' + host + '/   •   Ctrl+C to stop'))
