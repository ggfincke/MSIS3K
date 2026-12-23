// tools/core/turbowarp-extensions.mjs
// the turbowarp gallery extensions a build may reference, how the headless pages load them offline, & the scratch archive check

// each extension's gallery url & the sha of its vendored copy (reference/turbowarp-extensions, pinned in downloads.json and
// the toolkit's allowlist); the pages serve the copy at its route
// * pure data apart from extensionResources, so the observer & player pages bundle it
export const EXTENSIONS = Object.freeze([
  {id: 'Gamepad', url: 'https://extensions.turbowarp.org/gamepad.js', file: 'reference/turbowarp-extensions/gamepad.js', sha256: '595b411c4237defb65662ea131be4e10d52129223fdcbf70b5f637b1a20c3c58', route: '/extensions/gamepad.js'},
  {id: 'localstorage', url: 'https://extensions.turbowarp.org/local-storage.js', file: 'reference/turbowarp-extensions/local-storage.js', sha256: '5f1e4d25728b8c2d10886a5d0c4553bfe2d8c7f6818df019a1c0a9493ea8d78c', route: '/extensions/local-storage.js'},
  {id: 'xeltallivclipblend', url: 'https://extensions.turbowarp.org/Xeltalliv/clippingblending.js', file: 'reference/turbowarp-extensions/clippingblending.js', sha256: '7a651dbd215141bc47c115ee00507bcdc94402bec04bd47deb0e0643fa653a90', route: '/extensions/clippingblending.js'},
].map(entry => Object.freeze(entry)))

// the local storage extension keeps a namespace's values as one json key in the page origin's localStorage
export const STORAGE_NAMESPACE = 'msis3'
export const STORAGE_KEY = 'extensions.turbowarp.org/local-storage:' + STORAGE_NAMESPACE

// a project may load only the listed urls, unsandboxed (local storage refuses a sandbox), from the local route
export const securityManager = extensions => ({
  getSandboxMode: () => 'unsandboxed',
  canLoadExtensionFromProject: url => extensions.some(entry => entry.url === url),
  rewriteExtensionURL: url => extensions.find(entry => entry.url === url)?.route ?? url,
})

// the listed extensions whose blocks a project.json uses
export const usedExtensions = json => {
  const opcodes = new Set(json.targets.flatMap(target => Object.values(target.blocks).filter(block => !Array.isArray(block)).map(block => block.opcode)))
  return EXTENSIONS.filter(entry => [...opcodes].some(opcode => opcode.startsWith(entry.id + '_')))
}

// why a project.json could not run on scratch.mit.edu: an extension block, an extension url or storage root, or an
// extension other than pen; empty when it can
export const scratchExtensionProblems = json => [
  ...usedExtensions(json).map(entry => 'uses ' + entry.id + ' blocks'),
  ...['extensionURLs', 'extensionStorage'].filter(key => Object.hasOwn(json, key)).map(key => 'has ' + key),
  ...(json.extensions ?? []).filter(id => id !== 'pen').map(id => 'lists extension ' + id),
]

// why a project.json's extension metadata could break turbowarp: its urls, storage & extension list must name exactly
// the listed extensions its blocks use (local storage under STORAGE_NAMESPACE); empty when they do
// * metadata only: callers check the vendored copies against the toolkit's allowlist (extensionResources) themselves
export const turboWarpExtensionProblems = json => {
  const used = usedExtensions(json), listed = json.extensions ?? []
  const sorted = record => JSON.stringify(Object.entries(record ?? {}).sort(([a], [b]) => a < b ? -1 : 1))
  const storage = used.some(entry => entry.id === 'localstorage') ? {localstorage: {namespace: STORAGE_NAMESPACE}} : {}
  return [
    ...(sorted(json.extensionURLs) !== sorted(Object.fromEntries(used.map(entry => [entry.id, entry.url]))) ? ['extensionURLs differ from the extensions its blocks use'] : []),
    ...(sorted(json.extensionStorage) !== sorted(storage) ? ['extensionStorage differs from the manifest'] : []),
    ...(listed.some(id => id !== 'pen' && !used.some(entry => entry.id === id)) || used.some(entry => !listed.includes(entry.id)) ? ['extensions differ from the blocks it uses'] : []),
  ]
}

// node only: each listed extension w/ its vendored bytes, after checking them against the list & downloads.json
export async function extensionResources () {
  const {readFile} = await import('node:fs/promises')
  const {fileURLToPath} = await import('node:url')
  const {media} = await import(new URL('./toolkit.mjs', import.meta.url).href)
  const root = new URL('../../reference/turbowarp-extensions/', import.meta.url)
  const downloads = JSON.parse(await readFile(new URL('downloads.json', root), 'utf8'))
  const scripts = media.loadPinnedExtensionScriptsV1(fileURLToPath(root))
  if (scripts.length !== EXTENSIONS.length) throw new Error('Unexpected extension allowlist')
  return EXTENSIONS.map(entry => {
    const script = scripts.find(item => item.id === entry.id && item.url === entry.url)
    const download = downloads.files.find(file => file.url === entry.url)
    if (!script || script.scriptSha256 !== entry.sha256 || download?.sha256 !== entry.sha256 ||
        download.bytes !== script.bytes.length || 'reference/' + download.path !== entry.file)
      throw new Error('Vendored extension ' + entry.file + ' differs from its pin')
    return {...entry, bytes: script.bytes}
  })
}
