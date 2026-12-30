// web/settings-controls.test.ts
// test settings validation (reserved d-pad & binding collisions) and controls routing across game & menu modes

import assert from 'node:assert/strict'
import test from 'node:test'
import {validate, zones} from './settings.ts'
import {DEFAULT_SETTINGS, menuCommandForKey, resolveGameplayKey} from './controls.ts'

test('settings validate rejects reserved d-pad buttons, untrusted inputs & colliding bindings per prefix', () => {
  const defaults = validate(null)
  assert.equal(defaults.character, 0)
  assert.equal(defaults.padJump, 0)
  assert.equal(defaults.keyJump, 'KeyZ')

  // reserved d-pad indices 12..15 fall back to initial default
  const dpad = validate({padJump: 12, padBoost: 15, padPause: 9})
  assert.equal(dpad.padJump, 0)
  assert.equal(dpad.padBoost, 2)
  assert.equal(dpad.padPause, 9)

  // colliding key bindings reset the entire key group while leaving pad group intact
  const keyCollide = validate({keyJump: 'KeyX', keyBoost: 'KeyX', padJump: 1, padBoost: 3})
  assert.equal(keyCollide.keyJump, 'KeyZ')
  assert.equal(keyCollide.keyBoost, 'KeyX')
  assert.equal(keyCollide.padJump, 1)
  assert.equal(keyCollide.padBoost, 3)

  // colliding pad bindings reset the pad group while keeping valid custom keys
  const padCollide = validate({keyJump: 'KeyJ', keyBoost: 'KeyK', padJump: 4, padBoost: 4})
  assert.equal(padCollide.keyJump, 'KeyJ')
  assert.equal(padCollide.keyBoost, 'KeyK')
  assert.equal(padCollide.padJump, 0)
  assert.equal(padCollide.padBoost, 2)

  // out-of-range choice values & malformed key strings fall back safely
  const bad = validate({resolution: 9999, keyPause: 'bad key!', character: 99})
  assert.equal(bad.resolution, 0)
  assert.equal(bad.keyPause, 'Enter')
  assert.equal(bad.character, 0)

  // mushroom hill (zone 7, acts 13-14) supports remastered overrides but rejects prototype variants
  assert.equal(zones.length, 7)
  assert.equal(zones[6], 'Mushroom Hill')
  assert.equal(defaults.track13, 'inherit')
  assert.equal(defaults.track14, 'inherit')
  const mhzTracks = validate({track11: 'prototype', track12: 'prototype', track13: 'remastered', track14: 'prototype'})
  assert.equal(mhzTracks.track11, 'prototype')
  assert.equal(mhzTracks.track12, 'prototype')
  assert.equal(mhzTracks.track13, 'remastered')
  assert.equal(mhzTracks.track14, 'inherit')
})

test('resolveGameplayKey routes play, game-over, native code & native menu modes and blocks unbound defaults', () => {
  const custom = {...DEFAULT_SETTINGS, keyJump: 'KeyJ', keyBoost: 'KeyK', keyPause: 'KeyP'}

  // play mode: custom bindings map to vm keys; unbound default KeyZ is blocked from scaffolding
  assert.deepEqual(resolveGameplayKey('KeyJ', custom, 'play', false), {kind: 'vm', key: 'z'})
  assert.deepEqual(resolveGameplayKey('KeyK', custom, 'play', false), {kind: 'vm', key: 'x'})
  assert.deepEqual(resolveGameplayKey('KeyP', custom, 'play', false), {kind: 'pause'})
  assert.deepEqual(resolveGameplayKey('Escape', custom, 'play', false), {kind: 'pause'})
  assert.deepEqual(resolveGameplayKey('KeyZ', custom, 'play', false), {kind: 'block'})
  assert.deepEqual(resolveGameplayKey('KeyM', custom, 'play', false), {kind: 'vm', key: 'm'})

  // clear & game-over modes pass confirmation/quit keys straight to vm instead of shell pause
  assert.deepEqual(resolveGameplayKey('KeyQ', custom, 'clear', false), {kind: 'vm', key: 'q'})
  assert.equal(resolveGameplayKey('KeyQ', custom, 'play', false), null)
  assert.deepEqual(resolveGameplayKey('Enter', custom, 'play', true), {kind: 'vm', key: 'Enter'})
  assert.deepEqual(resolveGameplayKey('KeyZ', custom, 'play', true), {kind: 'vm', key: 'z'})

  // native code entry maps Escape -> x and keeps bound keys active
  assert.deepEqual(resolveGameplayKey('Escape', custom, 'code', false), {kind: 'vm', key: 'x'})
  assert.deepEqual(resolveGameplayKey('KeyJ', custom, 'code', false), {kind: 'vm', key: 'z'})

  // native menu modes accept both native keys and custom pause/gameplay bindings
  assert.deepEqual(resolveGameplayKey('KeyP', custom, 'title', false), {kind: 'vm', key: 'Enter'})
  assert.deepEqual(resolveGameplayKey('KeyO', custom, 'options', false), {kind: 'vm', key: 'o'})
})

test('menuCommandForKey maps tabs, directional navigation, accept/back & custom bindings', () => {
  const custom = {...DEFAULT_SETTINGS, keyJump: 'KeyJ', keyBoost: 'KeyK', keyPause: 'KeyP'}
  assert.equal(menuCommandForKey('Tab', false, custom), 'tabNext')
  assert.equal(menuCommandForKey('Tab', true, custom), 'tabPrev')
  assert.equal(menuCommandForKey('KeyW', false, custom), 'up')
  assert.equal(menuCommandForKey('KeyJ', false, custom), 'accept')
  assert.equal(menuCommandForKey('KeyK', false, custom), 'back')
  assert.equal(menuCommandForKey('KeyP', false, custom), 'pause')
  assert.equal(menuCommandForKey('KeyR', false, custom), 'restart')
  assert.equal(menuCommandForKey('KeyQ', false, custom), 'quit')
  assert.equal(menuCommandForKey('F12', false, custom), null)
})
