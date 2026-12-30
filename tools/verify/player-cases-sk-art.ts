// tools/verify/player-cases-sk-art.ts
// check interrupted loading and offline recovery across the sanctuary routes

import {stages} from '../../web/maps.ts'
import type {Probe} from './player-cases-sk.ts'
import {
  addCheck, clickMenuItem, firstFrameReady, mapArtInit, MARKS, readState, requireInstrumentation,
  waitMark, waitPlay, waitTicksAdvance,
} from './player-runtime.ts'

const sky = stages.find(stage => stage.id === 'sky-sanctuary')!

// install before the archive retry. map fills can start before the loaded mark or even Scratch.vm
function armMapFaults() {
  const v = (window as any).__msis3Verify
  v.watchFrames()
  const faults = v.mapFaults = {
    selected: {hits: 0, blocked: true, asset: ''},
    unrelated: {hits: 0, blocked: true, asset: ''},
    progress: 0,
  }
  v.onMapSources = (project: any, groups: any) => {
    // web/loader.ts reserves the first 57 percent for the download and archive checks
    const artStart = 57
    const meter = new MutationObserver(() => {
      const value = document.querySelector<HTMLProgressElement>('.mm-meter')?.value
      if (value === undefined || value <= artStart) return
      faults.progress = Math.max(faults.progress, 100 * (value - artStart) / (100 - artStart))
      if (faults.progress === 100) meter.disconnect()
    })
    meter.observe(document.getElementById('menu')!, {subtree: true, childList: true, attributes: true})
    // even different costumes can reuse a cached image. fault only paths unique across the whole archive
    const uses = new Map<string, number>()
    for (const target of project.targets) {
      for (const {assetId} of target.costumes) uses.set(assetId, (uses.get(assetId) ?? 0) + 1)
    }
    for (const route of ['selected', 'unrelated'] as const) {
      const fault = faults[route]
      const source = groups[route].findLast((costume: any) => uses.get(costume.assetId) === 1)
      if (!source) throw Error('No unique terrain image for ' + route)
      fault.asset = source.assetId
      const path = source.md5ext ?? source.assetId + '.' + source.dataFormat
      // art-store reads the path once to label the blank. subsequent reads are the actual fill attempts
      let blank = true
      Object.defineProperty(source, 'md5ext', {get() {
        if (!blank && fault.blocked) {
          fault.hits++
          throw Error('Test art fault ' + route)
        }
        blank = false
        return path
      }})
    }
  }
}

function mapStatus(zone: number) {
  const v = (window as any).__msis3Verify
  const {blanks, pending, required} = v.mapArt(zone, 2)
  const frames = v.frameLog.filter((row: any[]) => row[3] === 'play')
  const stale = frames.find((row: any[]) => row[4] !== zone || row[6] !== 2 || row[7] !== 3)
  return {
    ...v.mapFaults, offline: !navigator.onLine,
    selectedBlank: pending.has(v.mapFaults.selected.asset),
    unrelatedBlank: pending.has(v.mapFaults.unrelated.asset),
    blanks, required, firstFrame: v.firstMapFrame, stamps: v.mapStamps - (v.firstMapFrame?.stamps ?? 0),
    playFrames: frames.length, stale, fault: document.querySelector('.mm-fault')?.textContent,
  }
}

export async function loadRetry({page, session, checks, timeoutMs}: Probe) {
  await clickMenuItem(page, 'title', 1)
  await clickMenuItem(page, 'acts', sky.stage - 1)
  await clickMenuItem(page, 'characters', 1)
  await page.waitForSelector('.mm-fault')
  const first = await page.textContent('.mm-fault')
  addCheck(checks, 'interrupted-archive', /interrupted/i.test(first), first)
  // cancel the first route, then retry the archive with a different internal map selected
  await page.keyboard.press('Escape')
  await clickMenuItem(page, 'characters', 3)
  await page.evaluate(await mapArtInit(sky.zone, 2))
  await page.evaluate(armMapFaults)
  await clickMenuItem(page, 'loading', 0)
  await waitMark(page, MARKS.loaded, timeoutMs)
  await session.context.setOffline(true)
  await page.waitForSelector('.mm-fault')
  await page.waitForFunction(() => (window as any).__msis3Verify.mapFaults.unrelated.hits > 0)
  const before = await page.evaluate(mapStatus, sky.zone)
  const blocked = await readState(page)
  addCheck(checks, 'art-failure-before-start', before.selected.hits > 0 && before.selectedBlank &&
    before.unrelatedBlank && before.fault === 'Test art fault selected' &&
    before.progress > 0 && before.progress < 100 && before.offline && !before.playFrames &&
    blocked.mode !== 'play' && !blocked.menuHidden, {before, blocked})
  await page.evaluate(() => { (window as any).__msis3Verify.mapFaults.selected.blocked = false })
  await clickMenuItem(page, 'loading', 0)
  const live = await waitPlay(page, {zone: sky.zone, act: 2, timeoutMs})
  const later = await waitTicksAdvance(page, 30)
  const after = await page.evaluate(mapStatus, sky.zone)
  requireInstrumentation(checks, 'map-stamp-observer', after.stamps > 0, after.stamps)
  addCheck(checks, 'offline-map-retry', after.offline && after.progress === 100 && !after.fault &&
    firstFrameReady(after.firstFrame, 2) &&
    after.blanks.selected === 0 && after.blanks.shared === 0 && after.unrelatedBlank && after.unrelated.blocked &&
    after.playFrames > 0 && !after.stale && [live, later].every(state => state.mode === 'play' && state.menuHidden &&
      state.zone === sky.zone && state.campaignAct === sky.stage && state.character === 3 && state.map === 2) &&
    later.stageTicks > live.stageTicks, {live, later, after})
}
