// tools/core/toolkit-root.mjs
// the installed workbench's checkout, shared by the toolkit loader & the block counter

import {homedir} from 'node:os'
import {join, resolve} from 'node:path'

export const toolkit = resolve(process.env.SA3_TOOLKIT ?? join(homedir(), 'Projects', 'Tools', 'agentic-scratch'))

// resolve the editable python package from the same checkout as the compiler
export const pythonEnv = Object.freeze({
  ...process.env, SA3_TOOLKIT: toolkit, UV_PROJECT: toolkit, UV_LOCKED: '1',
  PYTHONNOUSERSITE: '1', PYTHONHASHSEED: '0', PYTHONPATH: '',
})
