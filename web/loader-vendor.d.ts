// web/loader-vendor.d.ts
// describe the loader's runtime hooks missing from the pinned packages' declarations

// esbuild emits the player's stylesheet alongside the script
declare module '*.css' {}

declare module 'pako/lib/zlib/zstream.js' {
  export default class ZStream {
    avail_in: number
    avail_out: number
  }
}
declare module 'pako/lib/zlib/inflate.js' {
  import type ZStream from 'pako/lib/zlib/zstream.js'
  export function inflateInit2(stream: ZStream, windowBits: number): number
  export function inflate(stream: ZStream, flush: number): number
}

declare module '@turbowarp/scaffolding' {
  export interface Scaffolding {
    setExtensionSecurityManager(manager: unknown): void
    _startDragging(): void
  }
  export const Packages: {AudioEngine: new (context?: AudioContext) => object}
  const fallback: typeof Scaffolding & {Packages: typeof Packages}
  export default fallback
}
