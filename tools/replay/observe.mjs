// tools/replay/observe.mjs
// replay one input tape on one or two of a zone's archives in headless chromium & compare per-tick traces

import '../verify/entry.ts'
import {createObserveEngine} from './observe-engine.mjs'

const engine = await createObserveEngine({persistent: false, mode: 'subprocess'})
try {
  let result = null
  try {
    result = await engine.runOne(process.argv.slice(2))
  } catch (error) {
    console.error(String(error?.stack ?? error))
    process.exitCode = 2
  }
  if (result) {
    process.exitCode = result.code
    if (result.unclosed) {
      console.error('Observer browser did not close (' + result.unclosed + '); exiting')
      process.exit()
    }
  }
} finally {
  const unclosed = await engine.dispose()
  if (unclosed) {
    console.error('Observer browser did not close (' + unclosed + '); exiting')
    process.exit()
  }
}
