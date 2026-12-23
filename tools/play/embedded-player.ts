// tools/play/embedded-player.ts
// decode an offline export's archive and pinned extension blobs for the native player

import {EXTENSIONS} from '../core/turbowarp-extensions.mjs'

interface EmbeddedPayload {
  archive: {id: string; label: string; profile: string; sha256: string; audioSampleRate: number | null}
  bytes: string
  extensions: {id: string; sha256: string; bytes: string}[]
}

const decode = (encoded: string): Uint8Array => Uint8Array.from(atob(encoded), char => char.charCodeAt(0))

export function embeddedPlayer () {
  const element = document.getElementById('msis3-payload')
  if (!element) return null
  const payload: EmbeddedPayload = JSON.parse(element.textContent ?? '')
  const extensions = EXTENSIONS.map(entry => {
    const resource = payload.extensions.find(resource => resource.id === entry.id && resource.sha256 === entry.sha256)
    if (!resource) throw new Error('Missing pinned extension: '+entry.id)
    return {...entry, route: URL.createObjectURL(new Blob([decode(resource.bytes)], {type:'text/javascript'}))}
  })
  return {archive:payload.archive, bytes:decode(payload.bytes).buffer, extensions}
}
