// tools/verify/typecheck.ts
// run strict typescript checking across repo ts sources with the pinned toolkit

import {existsSync, readdirSync} from 'node:fs'
import {spawnSync} from 'node:child_process'
import {join, relative, resolve} from 'node:path'
import {toolkit} from '../core/toolkit-root.mjs'

const root = resolve(import.meta.dirname, '../..')
const SOURCE_DIRS = ['tools', 'web'] as const
const TS_FILE = /\.[cm]?tsx?$/

// baseline files from .github/workflows/public.yml whose strict coverage must never regress
const REQUIRED_BASELINE = [
  'web/loader-vendor.d.ts',
  'tools/verify/entry.ts',
  'tools/verify/local.ts',
  'tools/verify/public.ts',
  'tools/verify/run.ts',
  'tools/verify/typecheck.ts',
  'tools/replay/web-parity.ts',
  'web/flow.ts',
  'web/zone-art.ts',
  'web/soundtrack.ts',
]

// pre-existing strict errors and clean files that transitively import failing modules; shrink as fixes land
const EXCLUDED = new Set<string>([
  // direct strict errors in non-test sources
  'tools/capacity/capacity-hfr.ts',
  'tools/capacity/capacity-inputs.ts',
  'tools/certify/verify-final.ts',
  'tools/compact/pack-compact.ts',
  'tools/export/export-player.ts',
  'tools/gate/gate-verification.ts',
  'tools/media/presentation-inventory.ts',
  'tools/play/embedded-player.ts',
  'tools/release/hydrocity-thumbnail.ts',
  'web/player.ts',
  // direct strict errors in tests
  'tools/build/build-cache.test.ts',
  'tools/capacity/capacity-inputs.test.ts',
  'tools/gate/gate-policy.test.ts',
  'tools/gate/gate-verification.test.ts',
  'tools/replay/observe-core.test.ts',
  'web/archive-reader.test.ts',
  'web/soundtrack.test.ts',
  // clean files blocked by transitive imports of the four failing library modules above
  'tools/capacity/capacity-browser.test.ts',
  'tools/capacity/capacity-budget.ts',
  'tools/capacity/capacity.ts',
  'tools/capacity/web-load.ts',
  'tools/certify/certification-integration.test.ts',
  'tools/certify/verify-final.test.ts',
])

function collectTypeScriptFiles(): string[] {
  const found: string[] = []
  for (const dir of SOURCE_DIRS) {
    const base = resolve(root, dir)
    if (!existsSync(base)) continue
    for (const entry of readdirSync(base, {recursive: true, withFileTypes: true})) {
      if (!entry.isFile() || !TS_FILE.test(entry.name)) continue
      const rel = relative(root, join(entry.parentPath, entry.name)).replaceAll('\\', '/')
      if (rel.split('/').includes('node_modules')) continue
      found.push(rel)
    }
  }
  return found.sort()
}

function requireToolkitPath(relPath: string): string {
  const full = join(toolkit, relPath)
  if (!existsSync(full)) {
    throw new Error(`Pinned toolkit at ${toolkit} is missing ${relPath} (set SA3_TOOLKIT or install toolkit dependencies)`)
  }
  return full
}

const discovered = collectTypeScriptFiles()
const discoveredSet = new Set(discovered)
for (const excluded of EXCLUDED) {
  if (!discoveredSet.has(excluded)) throw new Error('Remove stale typecheck exclusion: ' + excluded)
}

const files = discovered.filter(file => !EXCLUDED.has(file))
const checkedSet = new Set(files)
for (const required of REQUIRED_BASELINE) {
  if (!checkedSet.has(required)) throw new Error('Baseline strict typecheck file is missing or excluded: ' + required)
}
for (const file of discovered) {
  if (file.startsWith('tools/verify/') && !checkedSet.has(file)) {
    throw new Error('tools/verify file cannot be excluded from strict typecheck: ' + file)
  }
}

const tsc = requireToolkitPath('node_modules/.bin/tsc')
const typeRoots = requireToolkitPath('node_modules/@types')
const scaffoldingTypes = requireToolkitPath('node_modules/@turbowarp/scaffolding/types.d.ts')

const result = spawnSync(
  process.execPath,
  [
    tsc,
    '--noEmit',
    '--strict',
    '--target', 'es2022',
    '--module', 'esnext',
    '--moduleResolution', 'bundler',
    '--allowImportingTsExtensions',
    '--allowJs',
    '--skipLibCheck',
    '--typeRoots', typeRoots,
    '--types', 'node',
    '--lib', 'es2024,dom,dom.iterable',
    scaffoldingTypes,
    ...files,
  ],
  {cwd: root, stdio: 'inherit'},
)
if (result.error) throw result.error
process.exitCode = result.status ?? 1
