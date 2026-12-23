// tools/replay/web-parity-late.ts
// deterministic late-art test pacing, visible blank-skin inspection & zone-wait evidence types

export const LATE_ZONES = [1, 2, 3, 4, 5, 6] as const
export const MIN_LATE_BLANK_COSTUMES = 50_000

export interface PaceLike {
  due: () => boolean
  rest: () => Promise<void>
  frame: (budgetMs: number) => void
  hurry: () => void
}

export interface ZoneArtLike {
  pace: PaceLike
  want: (zone: number) => void
  ready: (zone: number) => boolean
  fault: () => string
}

export interface ZoneWait {
  kind: 'entry' | 'handoff'
  zone: number
  fromZone: number | null
  step: number
  tick: number
  wasReady: boolean
  becameReady: boolean
  waitMs: number
  blankBefore: number
  blankAfter: number
  unreadyZonesAfter: number[]
}

export interface LateEvidence {
  initialBlankCostumes: number
  initialUnreadyZones: number[]
  waits: ZoneWait[]
  visibleBlankChecks: number
  visibleBlankHits: number
  stampBlankHits: number
}

export interface BlankSkinHit {
  sprite: string
  clone: boolean
  costume: string
  costumeSkinId: number
  drawableSkinId: number
}

export interface LatePacer {
  onChanged: () => void
  loadZone: (zone: number) => Promise<void>
  loadAll: (targetZones?: readonly number[]) => Promise<void>
  unreadyZones: (targetZones?: readonly number[]) => number[]
}

// hold zone-art work deterministically after shared art & after each requested zone, w/o web/pace.ts timer preloading
export function createLatePacer(art: ZoneArtLike, zones: readonly number[] = LATE_ZONES): LatePacer {
  const origDue = art.pace.due.bind(art.pace)
  const origRest = art.pace.rest.bind(art.pace)
  const origHurry = art.pace.hurry.bind(art.pace)
  const parked: Array<() => void> = []
  const waiters: Array<() => void> = []
  let allowedZone: number | null = null
  let allowAll = false

  // * art.ready(0) becomes true the instant shared art finishes, synchronously before zone-art's pace.due() check
  const holding = () => {
    if (!art.ready(0)) return false
    if (allowAll) return false
    if (allowedZone !== null && !art.ready(allowedZone)) return false
    return true
  }
  const wake = () => {
    for (const resolve of parked.splice(0)) resolve()
  }
  const notify = () => {
    for (const resolve of waiters.splice(0)) resolve()
  }

  art.pace.due = () => holding() || origDue()
  art.pace.rest = () => holding() ? new Promise<void>(resolve => { parked.push(resolve) }) : origRest()
  // suppress pace.frame so web/pace.ts never starts its 500 ms hidden-tab preload timer in late test mode
  art.pace.frame = () => {}
  art.pace.hurry = () => {
    origHurry()
    if (!holding()) wake()
  }

  async function waitUntilReady(zone: number): Promise<void> {
    while (!art.ready(zone)) {
      if (art.fault()) throw new Error(art.fault())
      await new Promise<void>(resolve => {
        let settled = false
        const done = () => {
          if (settled) return
          settled = true
          clearTimeout(timer)
          resolve()
        }
        const timer = setTimeout(done, 5)
        waiters.push(done)
      })
    }
    if (art.fault()) throw new Error(art.fault())
  }

  return {
    onChanged: notify,
    async loadZone(zone: number): Promise<void> {
      if (art.ready(zone)) return
      allowedZone = zone
      try {
        art.want(zone)
        origHurry()
        wake()
        await waitUntilReady(zone)
      } finally {
        allowedZone = null
      }
    },
    async loadAll(targetZones: readonly number[] = zones): Promise<void> {
      allowAll = true
      try {
        for (const zone of targetZones) {
          if (art.ready(zone)) continue
          art.want(zone)
          origHurry()
          wake()
          await waitUntilReady(zone)
        }
      } finally {
        allowAll = false
      }
    },
    unreadyZones: (targetZones: readonly number[] = zones) => targetZones.filter(zone => !art.ready(zone)),
  }
}

// return the first visible target (stage, sprite or clone) whose active costume or bound drawable still uses blankSkin
export function findVisibleBlankSkin(runtime: any, renderer: any, blankSkin: number): BlankSkinHit | null {
  if (blankSkin < 0) return null
  for (const target of runtime.targets) {
    if (!target.visible) continue
    const costume = target.getCostumes()[target.currentCostume]
    const costumeSkinId = costume?.skinId ?? -1
    const drawable = renderer._allDrawables?.[target.drawableID]
    const drawableSkinId = drawable?.skin?.id ?? drawable?._skin?.id ?? -1
    if (costumeSkinId === blankSkin || drawableSkinId === blankSkin) {
      return {
        sprite: target.getName(),
        clone: !target.isOriginal,
        costume: costume?.name ?? 'unknown',
        costumeSkinId,
        drawableSkinId,
      }
    }
  }
  return null
}

// inspect a tape's events at tick for an explicit s3k_zone_index preset
export function presetZoneAtTick(events: Record<string, any[]>, tick: number): number | null {
  let zone: number | null = null
  for (const event of events[String(tick)] ?? []) {
    if (event?.set && Object.hasOwn(event.set, 's3k_zone_index')) {
      const value = Number(event.set.s3k_zone_index)
      if (Number.isSafeInteger(value)) zone = value
    }
  }
  return zone
}
