// tools/play/player-browser.mjs
// inspect a zone's archive while keeping gameplay input native

import * as ScaffoldingNS from '@turbowarp/scaffolding'
import {PROFILES,KEY_LAYOUTS,keyNames} from '../core/engine.mjs'
import {archiveSettings} from '../core/archive-settings.mjs'
import {EXTENSIONS,securityManager} from '../core/turbowarp-extensions.mjs'
import {useArchiveLoader} from '../../web/project-loader.ts'
import {embeddedPlayer} from './embedded-player.ts'

// builds scaffolding for the selected archive & mounts it on #app
function createScaffold (selected, embedded) {
  const Scaffolding = ScaffoldingNS.Scaffolding ?? ScaffoldingNS.default
  const Packages = ScaffoldingNS.Packages ?? ScaffoldingNS.default.Packages
  const scaffold = new Scaffolding()
  // keep scaffolding's 480x360 defaults so archive metadata must establish the logical view
  scaffold.resizeMode = 'preserve-ratio'
  scaffold.shouldConnectPeripherals = false
  scaffold.editableLists = false
  // the packaged runtime drops each asset's encoded bytes once it is decoded, as a packaged app does; observe keeps them
  scaffold.usePackagedRuntime = true
  // an archive served w/ a sample rate (its tier's or --audio-rate's) decodes & plays every sound on a context at that rate;
  // setup builds & attaches the audio engine, before loadProject decodes the sounds, so it gets the page's engine for setup
  // * an engine swapped in after setup would leave scaffolding's own context behind, which its autoplay loop keeps resuming
  const {AudioEngine} = Packages
  if (selected.audioSampleRate) Packages.AudioEngine = function () { return new AudioEngine(new AudioContext({sampleRate:selected.audioSampleRate})) }
  try { scaffold.setup() }
  finally { Packages.AudioEngine = AudioEngine }
  // a project may load only the allowlisted turbowarp extensions, unsandboxed from the server's vendored copies
  scaffold.setExtensionSecurityManager(securityManager(embedded?.extensions ?? EXTENSIONS))
  scaffold._startDragging = () => {}
  scaffold.appendTo(document.getElementById('app'))
  return scaffold
}

// the archive picker lists every archive & reloads the page on the one chosen; an embedded player has just the one
function fillPicker (archives, selected, embedded) {
  const picker = document.getElementById('archive')
  for(const archive of archives)picker.append(new Option(archive.label,archive.id,false,archive===selected))
  picker.hidden = Boolean(embedded)
  if (embedded) document.querySelector('label[for=archive]').hidden = true
  picker.addEventListener('change',()=>{location.search='?archive='+encodeURIComponent(picker.value)})
}

// an embedded player's bytes, or the selected archive fetched from the play server
async function fetchArchiveBytes (selected, embedded, signal) {
  if (embedded?.bytes) {
    const bytes = embedded.bytes
    embedded.bytes = null
    return bytes
  }
  const response = await fetch('/archives/'+selected.id+'.sb3',{signal})
  if(!response.ok)throw new Error('Game archive failed to load: '+response.status)
  return response.arrayBuffer()
}

// a built archive must carry its profile's settings; every archive must establish the viewport & clock it names
// * archives built before the stamped world (the release among them) carry the same settings w/o the hq pen layer
function checkArchiveSettings (vm, selected, archivedSettings) {
  const expected = Object.values(PROFILES).find(profile=>profile.name===selected.profile)?.settings
  const withoutHq = ({hq,...rest}) => rest
  const settingsMatch = expected&&(JSON.stringify(archivedSettings)===JSON.stringify(expected)||JSON.stringify(archivedSettings)===JSON.stringify(withoutHq(expected)))
  if((expected&&!settingsMatch)||vm.runtime.stageWidth!==archivedSettings.width||vm.runtime.stageHeight!==archivedSettings.height||vm.runtime.runtimeOptions.fencing!==archivedSettings.runtimeOptions.fencing||vm.runtime.frameLoop.framerate!==archivedSettings.framerate)throw new Error('Game archive did not establish the expected TurboWarp viewport and clock')
}

// the footer's keyboard hint follows the key layout the game picks (the stage's opt_keys, read every 30 steps), in the
// names engine/presentation/menus.py key_names gives the controls screen, arrows & down in the page's case; an archive w/o opt_keys
// keeps the page's first-layout hint
function trackKeysHint (vm) {
  const keysHint = document.getElementById('keys')
  const keysVariable = vm.runtime.getTargetForStage().lookupVariableByNameAndType('opt_keys','')
  const pageCase = name => name.replace(/ARROWS|DOWN/g,word => word[0]+word.slice(1).toLowerCase())
  let keysShown = 1, steps = 0
  const showKeys = () => {
    const picked = Number(keysVariable.value),layout = KEY_LAYOUTS[picked-1]
    if (picked === keysShown || !layout) return
    const {move,jump,boost,down,spin} = keyNames(layout)
    keysHint.textContent = `${pageCase(move)} move · ${jump} jump/homing · ${boost} boost · ${pageCase(down)} roll/stomp · ${pageCase(spin)} spin dash · Enter pause · M music`
    keysShown = picked
  }
  return () => { if (keysVariable && ++steps % 30 === 0) showKeys() }
}

// each runtime step's wall time (the vm's ticks & the renderer's draw) and start, the last 600 of them, for sa3.clock()
// * the step time leaves out gpu work the browser runs later, so a page held back by its renderer shows a fine p50 at a
// low rate; fps, the steps per wall second across the sample, shows it
function timeSteps (vm) {
  const stepTimes = [], stepStarts = []
  const afterStep = trackKeysHint(vm)
  const runStep = vm.runtime._step.bind(vm.runtime)
  vm.runtime._step = () => {
    const started = performance.now()
    runStep()
    stepTimes.push(performance.now() - started)
    stepStarts.push(started)
    if (stepTimes.length > 600) { stepTimes.shift(); stepStarts.shift() }
    afterStep()
  }
  return {stepTimes,stepStarts}
}

// keys held down are released to the game when the page loses focus
function releaseHeldKeysOnBlur (vm) {
  const held = new Set()
  const onDown = event => held.add(event.key)
  const onUp = event => held.delete(event.key)
  const releaseKeys = () => {
    const cancel = vm.runtime.getTargetForStage()?.lookupVariableByNameAndType('s3k_input_cancel', '')
    // native blur leaves the gamepad held, unlike the web shell's full release (2)
    if (cancel) cancel.value = 3
    for (const key of held) vm.postIOData('keyboard', {key,isDown:false})
    held.clear()
  }
  const onVisibility = () => { if (document.hidden) releaseKeys() }
  window.addEventListener('keydown', onDown)
  window.addEventListener('keyup', onUp)
  window.addEventListener('blur', releaseKeys)
  document.addEventListener('visibilitychange', onVisibility)
  return () => {
    window.removeEventListener('keydown', onDown)
    window.removeEventListener('keyup', onUp)
    window.removeEventListener('blur', releaseKeys)
    document.removeEventListener('visibilitychange', onVisibility)
    held.clear()
  }
}

// start (resuming audio first) runs the green flag & becomes restart; stop halts every script
function wireStartStop (scaffold, vm) {
  const start = document.getElementById('start')
  start.disabled = false
  start.addEventListener('click', async () => {
    await scaffold.audioEngine?.audioContext?.resume()
    vm.greenFlag()
    start.textContent = 'Restart game'
    start.blur()
  })
  document.getElementById('stop').addEventListener('click', () => vm.stopAll())
}

const fullscreenElement = () => document.fullscreenElement || document.webkitFullscreenElement || null

// fullscreen toggles the player & relays out on every change; a refusal shows in the status line
function wireFullscreen (scaffold, player, status) {
  const fullscreen = document.getElementById('fullscreen')
  fullscreen.disabled = !(document.fullscreenEnabled || document.webkitFullscreenEnabled)
  fullscreen.addEventListener('click',async()=>{
    try
    {
      if (fullscreenElement()) {
        const exit = document.exitFullscreen ?? document.webkitExitFullscreen
        if (!exit) throw new Error('Fullscreen exit unavailable')
        await exit.call(document)
      } else {
        const enter = player.requestFullscreen ?? player.webkitRequestFullscreen
        if (!enter) throw new Error('Fullscreen entry unavailable')
        await enter.call(player)
      }
      fullscreen.blur()
    }
    catch{status.textContent='Fullscreen unavailable in this browser'}
  })
  const onChange = () => {
    fullscreen.textContent = fullscreenElement() ? 'Exit fullscreen' : 'Fullscreen'
    scaffold.relayout()
  }
  document.addEventListener('fullscreenchange', onChange)
  document.addEventListener('webkitfullscreenchange', onChange)
  return () => {
    document.removeEventListener('fullscreenchange', onChange)
    document.removeEventListener('webkitfullscreenchange', onChange)
  }
}

const stepQuantile = (sorted, p) => sorted.length ? Math.round(sorted[Math.floor(p * (sorted.length - 1))] * 100) / 100 : null

// the audio context's rate & state, and the first music sound's decoded buffer, which a reduced-rate context decodes
// at its own rate over the same duration
function readAudio (scaffold, vm) {
  const context=scaffold.audioEngine?.audioContext
  const music=vm.runtime.targets.find(target=>target.isOriginal&&target.getName().endsWith('Music'))
  const sound=music?.sprite.sounds[0],buffer=sound&&music.sprite.soundBank.soundPlayers[sound.soundId]?.buffer
  return {sampleRate:context?.sampleRate??null,state:context?.state??null,
    firstMusic:buffer?{name:sound.name,sampleRate:buffer.sampleRate,length:buffer.length,duration:buffer.duration}:null}
}

// the step time, frame rate & step-duration quantiles over the recorded steps, w/ a reset for a fresh window
function readClock (vm, {stepTimes,stepStarts}) {
  const sorted=[...stepTimes].sort((a,b)=>a-b)
  const span=stepStarts.length>1?(stepStarts.at(-1)-stepStarts[0])/1000:0
  return {stepMs:vm.runtime.currentStepTime,frames:sorted.length,fps:span?Math.round((stepStarts.length-1)/span*10)/10:null,p50:stepQuantile(sorted,0.5),p95:stepQuantile(sorted,0.95),max:stepQuantile(sorted,1),reset:()=>{stepTimes.length=0;stepStarts.length=0}}
}

// live clones by target name & in total
function readCloneCounts (vm) {
  const byTarget={}
  let total=0
  for(const target of vm.runtime.targets)if(!target.isOriginal)
  {
    const name=target.getName()
    byTarget[name]=(byTarget[name]??0)+1
    total++
  }
  return {total,byTarget}
}

// the canvas as laid out now, against the stage & archive settings, plus what was true before the archive loaded
function readViewport (session) {
  const {app,player,scaffold,vm,archivedSettings,viewportBeforeLoad} = session
  const canvas=app.querySelector('canvas'),rect=canvas.getBoundingClientRect()
  return {beforeLoad:structuredClone(viewportBeforeLoad),settings:structuredClone(archivedSettings),
    logical:{width:vm.runtime.stageWidth,height:vm.runtime.stageHeight},native:[...scaffold.renderer.getNativeSize()],
    display:{x:rect.x,y:rect.y,width:rect.width,height:rect.height,scaleX:rect.width/vm.runtime.stageWidth,scaleY:rect.height/vm.runtime.stageHeight},
    canvas:{width:canvas.width,height:canvas.height},window:{width:innerWidth,height:innerHeight,devicePixelRatio},
    fullscreen:fullscreenElement()===player,fencing:vm.runtime.runtimeOptions.fencing,stepMs:vm.runtime.currentStepTime,cloneCounts:readCloneCounts(vm)}
}

// expose read-only state for native scheduling acceptance and troubleshooting
function exposeProbes (session, steps) {
  const {selected,scaffold,vm} = session
  Object.defineProperty(window,'sa3',{value:Object.freeze({
    ready:true,
    archive:() => structuredClone(selected),
    sprites:() => vm.runtime.targets.map(target=>({name:target.getName(),clone:!target.isOriginal,visible:target.visible,x:target.x,y:target.y,direction:target.direction,size:target.size,costume:target.getCostumes?.()[target.currentCostume]?.name,layer:target.getLayerOrder?.()})),
    clock:() => readClock(vm,steps),
    audio:() => readAudio(scaffold,vm),
    cloneCounts:() => readCloneCounts(vm),
    read:() => Object.fromEntries(Object.values(vm.runtime.getTargetForStage().variables).map(variable => [variable.name,structuredClone(variable.value)])),
    viewport:() => readViewport(session),
  }),writable:false,configurable:false})
}

const cleanups = []
const dispose = () => {
  while (cleanups.length) {
    try { cleanups.pop()() } catch {}
  }
}

async function fetchArchives (signal) {
  const response = await fetch('/archives.json', {signal})
  if (!response.ok) throw new Error('Archive list failed to load: ' + response.status)
  return response.json()
}

async function runPlayer (signal) {
const embedded = await embeddedPlayer()
if (embedded) cleanups.push(() => embedded.revoke())
// the server lists every archive it holds; ?archive=ID picks one and the first is the default
const archives = embedded ? [embedded.archive] : await fetchArchives(signal)
signal.throwIfAborted()
const selected = archives.find(archive=>archive.id===new URL(location.href).searchParams.get('archive'))??archives[0]
const scaffold = createScaffold(selected,embedded)
const vm = scaffold.vm
cleanups.push(() => {
  vm.stopAll()
  void scaffold.audioEngine?.audioContext?.close?.()
})
const viewportBeforeLoad = {width:vm.runtime.stageWidth,height:vm.runtime.stageHeight,native:[...scaffold.renderer.getNativeSize()],framerate:vm.runtime.frameLoop.framerate,stepMs:vm.runtime.currentStepTime,fencing:vm.runtime.runtimeOptions.fencing}
vm.runtime.compilerOptions.enabled = true
vm.setTurboMode(false)
await vm.setLocale('en-US')
signal.throwIfAborted()
fillPicker(archives,selected,embedded)
const archiveBytes = await fetchArchiveBytes(selected,embedded,signal)
signal.throwIfAborted()
useArchiveLoader(vm)
await scaffold.loadProject(archiveBytes)
// scaffolding's loader cannot be cancelled; a late completion must leave the scheduler and controls idle
signal.throwIfAborted()
const archivedSettings = archiveSettings(vm.runtime.getTargetForStage())
checkArchiveSettings(vm,selected,archivedSettings)
const steps = timeSteps(vm)
vm.start()
cleanups.push(releaseHeldKeysOnBlur(vm))
const app = document.getElementById('app')
const resize = new ResizeObserver(()=>scaffold.relayout())
resize.observe(app)
cleanups.push(() => resize.disconnect())
wireStartStop(scaffold,vm)
const player = document.getElementById('player')
const status = document.getElementById('status')
status.textContent = 'TurboWarp · '+(archivedSettings.framerate?archivedSettings.framerate+' Hz':'display rate')
cleanups.push(wireFullscreen(scaffold,player,status))
exposeProbes({selected,scaffold,vm,app,player,archivedSettings,viewportBeforeLoad},steps)
}
function failLoad (error) {
  document.getElementById('status').textContent = 'Game failed to load: '+error.message
  document.getElementById('start').disabled = true
  console.error(error)
}
const loading = new AbortController()
// larger multi-zone offline exports unpack synchronously in the page and need more time than a single zone
const timeoutMs = document.getElementById('msis3-payload') ? 300000 : 120000
const loadingTimer = setTimeout(() => {
  const error = new Error('Loading timed out; reopen the player or try another browser')
  loading.abort(error)
  dispose()
  failLoad(error)
}, timeoutMs)
window.addEventListener('pagehide', event => {
  if (event.persisted) return
  loading.abort()
  clearTimeout(loadingTimer)
  dispose()
})
runPlayer(loading.signal).catch(error => {
  dispose()
  if (!loading.signal.aborted) failLoad(error)
}).finally(()=>clearTimeout(loadingTimer))
