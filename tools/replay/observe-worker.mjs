// tools/replay/observe-worker.mjs
// persistent observe worker reusing one chromium browser, bundle & loaded archive pages across gate comparisons

import '../verify/entry.ts'
import {createInterface} from 'node:readline'
import {createObserveEngine} from './observe-engine.mjs'
import {OBSERVE_SLOT_WAIT, OBSERVE_SLOT_TAKEN, OBSERVE_MISMATCH} from './tape.mjs'

const maxWarmPages = Number(process.env.OBSERVE_WARM_PAGES ?? 2)
const engine = await createObserveEngine({persistent: true, maxWarmPages, mode: 'worker'})

function emitSlotEvents (id, text) {
  for (const entry of String(text).split('\n')) {
    if (entry.startsWith(OBSERVE_SLOT_WAIT)) {
      process.stdout.write(JSON.stringify({id, event: 'slot-wait', line: entry}) + '\n')
    } else if (entry.startsWith(OBSERVE_SLOT_TAKEN)) {
      process.stdout.write(JSON.stringify({id, event: 'slot-taken', line: entry}) + '\n')
    }
  }
}

const rl = createInterface({input: process.stdin, crlfDelay: Infinity})
for await (const line of rl) {
  if (!line.trim()) continue
  let request
  try { request = JSON.parse(line) } catch (error) {
    process.stdout.write(JSON.stringify({id: null, code: 2, stdout: '', output: 'bad worker json: ' + error.message}) + '\n')
    continue
  }
  const stdoutLines = [], allLines = []
  let code = 2
  try {
    const result = await engine.runOne(request.argv ?? [], {
      requestId: request.id,
      onStdout: text => { stdoutLines.push(text); allLines.push(text) },
      onStderr: text => {
        // the gate needs these even if no reply comes. a designed window can have 200k, so the reply doesn't repeat them
        if (text.startsWith(OBSERVE_MISMATCH)) {
          process.stdout.write(JSON.stringify({id: request.id, event: 'mismatch', line: text}) + '\n')
          return
        }
        allLines.push(text)
        emitSlotEvents(request.id, text)
      },
    })
    code = result.code
  } catch (error) {
    allLines.push(String(error?.stack ?? error))
  }
  process.stdout.write(JSON.stringify({
    id: request.id,
    code,
    stdout: stdoutLines.join('\n') + (stdoutLines.length ? '\n' : ''),
    output: allLines.join('\n') + (allLines.length ? '\n' : ''),
  }) + '\n')
}
await engine.dispose()
process.exit(0)
