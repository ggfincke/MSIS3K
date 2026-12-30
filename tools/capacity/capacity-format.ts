// tools/capacity/capacity-format.ts
// render markdown tables & summaries for workspace/archive budgets, distinct media, lists, memory, hfr & report diffs

import {physicalTrialValid, syntheticTrial} from './capacity-comparison.ts'
import type {
  AssetBaseline,
  ArchiveBudgetReport,
  BudgetEntry,
  CapacityReport,
  ComparisonReport,
  HfrReport,
  MetricDelta,
  WorkspaceBudgetReport,
  ZoneComposition,
} from './capacity-types.ts'

const fmtInt = (value: number) => Math.round(value).toLocaleString('en-US')
const fmtMiB = (bytes: number) => (bytes / 1048576).toFixed(2) + ' MiB'
const fmtPct = (ratio: number | null) => (ratio === null ? '-' : (ratio * 100).toFixed(1) + '%')

function fmtValue(value: number | null, unit: string): string {
  if (value === null) return '-'
  if (unit === 'bytes') return `${fmtMiB(value)} (${fmtInt(value)} B)`
  if (unit === 'ms') return value.toFixed(2) + ' ms'
  if (unit === 'fps') return value.toFixed(1) + ' fps'
  return fmtInt(value)
}

function table(headers: string[], rows: string[][]): string {
  const sep = headers.map((_, i) => (i === 0 ? '---' : '---:'))
  return [
    '| ' + headers.join(' | ') + ' |',
    '| ' + sep.join(' | ') + ' |',
    ...rows.map(row => '| ' + row.join(' | ') + ' |'),
  ].join('\n')
}

function budgetTable(entries: BudgetEntry[]): string {
  const rows = entries.map(entry => [
    entry.metric,
    fmtValue(entry.observed, entry.unit),
    fmtValue(entry.limit, entry.unit),
    fmtValue(entry.hardLimit, entry.unit),
    fmtPct(entry.ratio),
    entry.headroom === null ? '-' : fmtValue(entry.headroom, entry.unit),
    entry.status.toUpperCase(),
  ])
  return table(['metric', 'observed', 'configured limit', 'toolkit hard', 'util', 'headroom', 'status'], rows)
}

// state what a zone count is made of, since real zones and synthetic copies count the same
function formatZones(count: number | null, composition: ZoneComposition | null | undefined): string {
  if (count === null) return 'unknown'
  if (!composition) return `${count} (origin not recorded)`
  const {kind, realZones, copies, missingZones, notes} = composition
  const detail = {
    campaign: 'full campaign, each real zone once',
    partial: `real zones only, without ${missingZones.join(', ')}`,
    replicated: `synthetic scale run, ${realZones.length} real zones and ${copies.length} copies`,
    unverified: 'not verified as the campaign',
  }[kind]
  return `${count} (${[detail, ...notes].join('; ')})`
}

const formatAssets = (assets: AssetBaseline | null | undefined) =>
  assets ? `${assets.source} ${assets.version} (manifest \`${assets.manifestSha256.slice(0, 12)}\`)` : 'not recorded'

const synthetic = (composition: ZoneComposition | null | undefined) =>
  composition?.kind === 'replicated' ? ' (includes synthetic zone copies)' : ''

function formatClones({clones, budgets}: ArchiveBudgetReport): string {
  if (clones?.status === 'unverified') return `- Clone reserve: unverified peak ${clones.peak} (${clones.note})`
  const entry = budgets.find(({metric}) => metric === 'clones')
  if (!clones || !entry) return `- Clone reserve: no evidence, ${clones?.note ?? 'no receipts'}`
  const acts = Object.entries(clones.acts).map(([act, total]) => `${act} ${total}`).join(', ')
  const map = clones.worstMap ? `, worst map ${clones.worstMap}` : ''
  const note = clones.note ? `, ${clones.note}` : ''
  return `- Clone reserve: ${entry.observed} of Scratch's ${entry.limit}, headroom ${entry.headroom} (${acts}${map}${note}). Set at build time, not counted while playing`
}

function formatWorkspace(ws: WorkspaceBudgetReport, composition: CapacityReport['composition']): string {
  const lines = [
    '## Generated workspace budgets' + synthetic(composition),
    '',
    `- Workspace: \`${ws.workspaceDir}\``,
    `- Manifest: ${fmtMiB(ws.manifestBytes)} (${ws.targets} targets, ${ws.scripts} scripts, ${ws.procedures} procedures, ${ws.declarations} declarations: ${ws.variableDeclarations} vars, ${ws.listDeclarations} lists, ${ws.broadcastDeclarations} broadcasts)`,
    `- Baseline: ${ws.baselinePath ? fmtMiB(ws.baselineBytes) : 'missing'}`,
    `- On-disk workspace footprint: ${fmtInt(ws.workspaceDirFiles)} files, ${fmtMiB(ws.workspaceDirBytes)}`,
  ]
  if (ws.largestSourceFile) {
    lines.push(`- Largest source file: \`${ws.largestSourceFile.path}\` (${fmtMiB(ws.largestSourceFile.bytes)})`)
  }
  if (ws.maxListInManifest) {
    const ml = ws.maxListInManifest
    lines.push(`- Largest manifest list: \`${ml.target}.${ml.list}\` (${fmtInt(ml.items)} items)`)
  }
  if (ws.compileLimitChanges?.length) {
    lines.push('- Compiled under other limits: ' + ws.compileLimitChanges
      .map(({limit, compiled, current}) => `${limit} ${fmtInt(compiled)} (now ${fmtInt(current)})`).join(', '))
  }
  lines.push('', budgetTable(ws.budgets))
  return lines.join('\n')
}

function formatArchive(ar: ArchiveBudgetReport, composition: CapacityReport['composition']): string {
  const dm = ar.distinctMedia
  const mem = ar.staticMemory
  const lines = [
    '## Archive budgets' + synthetic(composition),
    '',
    `- Archive: \`${ar.archivePath}\` (sha256 \`${ar.sha256.slice(0, 12)}\`, zones: ${ar.zoneCount ?? 'unknown'}, tier: ${ar.tier ?? 'unknown'})`,
    `- project.json: ${fmtMiB(ar.projectJsonBytes)} on disk, ${fmtMiB(ar.projectJsonBytesSent)} estimated sent (${fmtInt(ar.variableRecords)} var records, ${fmtInt(ar.restoredKeyBytes)} B restored keys)`,
    `- Toolkit edit admission: ${!ar.toolkitAdmission.ran ? 'skipped' : ar.toolkitAdmission.passed ? 'PASS' : `FAIL at ${ar.toolkitAdmission.stage ?? 'unknown'} (${ar.toolkitAdmission.code ?? 'error'}): ${ar.toolkitAdmission.error}`}`,
  ]
  lines.push(formatClones(ar))
  const clamped = Object.entries(ar.toolkitAdmission.clampedLimits)
  if (clamped.length > 0) {
    lines.push(
      '- Configured limits above live toolkit hard ceiling: ' +
        clamped.map(([k, v]) => `${k} (${fmtInt(v.configured)} > ${fmtInt(v.hard)})`).join(', '),
    )
  }
  lines.push('', budgetTable(ar.budgets))

  lines.push(
    '',
    '## Distinct media',
    '',
    `- Costume records: ${fmtInt(dm.costumeRecords)} across ${fmtInt(dm.distinctCostumeFiles)} distinct files (res-1: ${fmtInt(dm.costumeResolutions.resolution1.records)} / ${fmtInt(dm.costumeResolutions.resolution1.distinctFiles)} files; res-2: ${fmtInt(dm.costumeResolutions.resolution2.records)} / ${fmtInt(dm.costumeResolutions.resolution2.distinctFiles)} files; vector: ${fmtInt(dm.costumeResolutions.vector.records)})`,
    `- Sound records: ${fmtInt(dm.soundRecords)} across ${fmtInt(dm.distinctSoundFiles)} distinct files`,
    `- Total media: ${fmtInt(dm.totalRecords)} records -> ${fmtInt(dm.distinctAssetFiles)} distinct files (${dm.recordToFileRatio.toFixed(2)}x record/file), ${fmtMiB(dm.totalDistinctBytes)} distinct asset bytes`,
    `- Unreferenced archive entries: ${fmtInt(dm.unreferencedEntries)} (${fmtMiB(dm.unreferencedBytes)})`,
    '',
    table(
      ['format', 'records', 'distinct files', 'distinct bytes', 'resident bytes'],
      dm.byFormat.map(item => [
        item.format,
        fmtInt(item.records),
        fmtInt(item.distinctFiles),
        fmtMiB(item.distinctBytes),
        fmtMiB(item.residentBytes),
      ]),
    ),
  )

  lines.push(
    '',
    '## Lists & static memory',
    '',
    `- Lists: ${fmtInt(ar.lists.totalLists)} lists, ${fmtInt(ar.lists.totalItems)} total items (${fmtMiB(ar.lists.totalBytes)}), ${fmtInt(ar.lists.runtimeScalarSlots)} runtime scalar slots`,
    `- Largest list: ${ar.lists.maxList ? `\`${ar.lists.maxList.target}.${ar.lists.maxList.list}\` (${fmtInt(ar.lists.maxList.items)} items, ${fmtMiB(ar.lists.maxList.bytes)})` : 'none'}`,
    `- Estimated static runtime media: textures ${fmtMiB(mem.textureBytes)}, decoded image sources ${fmtMiB(mem.decodedImageSourceBytes)}, 48 kHz PCM ${fmtMiB(mem.pcmBytes48k)}, packaged total ${fmtMiB(mem.estimatedPackagedMediaBytes)}, unpackaged encoded sound resident ${fmtMiB(mem.encodedSoundBytesResident)}`,
    `- Node scratch-vm JS heap: ${mem.vanillaVmHeap ? `${fmtMiB(mem.vanillaVmHeap.projectHeapBytes)} (${fmtInt(mem.vanillaVmHeap.bytesPerBlock)} B/block across ${fmtInt(mem.vanillaVmHeap.runtimeBlocks)} runtime blocks)` : 'skipped'}`,
  )
  if (ar.lists.topByItems.length > 0) {
    lines.push(
      '',
      table(
        ['top list (by items)', 'target', 'items', 'json bytes'],
        ar.lists.topByItems.slice(0, 10).map(item => [item.list, item.target, fmtInt(item.items), fmtMiB(item.bytes)]),
      ),
    )
  }
  return lines.join('\n')
}

function formatHfr(hfr: HfrReport): string {
  const disp = hfr.display
  const probeSpan =
    disp.displayProbeSpanMs != null ? `${disp.displayProbeSamples} intervals / ${disp.displayProbeSpanMs} ms` : `${disp.displayProbeSamples} samples`
  const lines = [
    '## HFR runtime performance',
    '',
    `- Display classification: **${disp.mode}** (headless: ${disp.headless}, backend: ${disp.backend}, hardware GPU: ${disp.hardwareGpu}, GL renderer: \`${disp.glRenderer ?? 'unknown'}\`)`,
    `- Display rAF probe: ${disp.measuredDisplayHz !== null ? disp.measuredDisplayHz.toFixed(1) + ' Hz' : 'unavailable'} (p50 ${disp.displayProbeP50Ms ?? '-'} ms, p95 ${disp.displayProbeP95Ms ?? '-'} ms over ${probeSpan}; screen ${disp.screenWidth}x${disp.screenHeight} @ ${disp.devicePixelRatio}x)`,
    `- Scene: ${hfr.scene.scene} (zone ${hfr.scene.zoneIndex}, act ${hfr.scene.act}, char ${hfr.scene.character}, hold \`${hfr.scene.holdKey ?? 'none'}\`, resolution ${hfr.scene.resolution || 'auto'}, packagedRuntime ${hfr.scene.packagedRuntime})`,
    `- GPU probe: ${hfr.gpuProbe.available ? `${hfr.gpuProbe.source} (${hfr.gpuProbe.name ?? 'gpu'}, ${hfr.gpuProbe.vramTotalBytes ? fmtMiB(hfr.gpuProbe.vramTotalBytes) + ' VRAM' : 'VRAM unknown'})` : hfr.gpuProbe.note}`,
    `- Footprint method: ${hfr.footprintMethod}`,
    ...(hfr.loadDiagnostics ? ['- Load diagnostics: enabled (diagnostic-only; do not compare load timings against stock runs)'] : []),
    '',
    '### Cold vs warm load',
    '',
    table(
      ['phase', 'archive response', 'body bytes', 'load ms', 'fetch ms', 'deser ms', 'compile ms', 'js heap delta', 'rss delta', 'footprint delta', 'gpu vram'],
      [hfr.coldLoad, ...hfr.warmLoads].map(run => [
        `${run.kind}#${run.runIndex}`,
        run.transfer,
        fmtInt(run.transferredBytes),
        fmtInt(run.loadMs),
        fmtInt(run.fetchMs),
        fmtInt(run.deserializeMs),
        run.compileAllMs !== null ? fmtInt(run.compileAllMs) : '-',
        fmtMiB(run.jsHeapDeltaBytes),
        fmtMiB(run.processRssDeltaBytes),
        run.processMemoryBefore.rssFallbackCount || run.processMemoryAfter.rssFallbackCount
          ? 'RSS fallback' : fmtMiB(run.processFootprintDeltaBytes),
        run.gpuAfter?.vramUsedBytes != null ? fmtMiB(run.gpuAfter.vramUsedBytes) : '-',
      ]),
    ),
    '',
    '### Normal-scheduling frame times',
    '',
    table(
      [
        'target',
        'effective',
        'cadence',
        'headroom',
        'CSS / backing pixels',
        'display',
        'scheduling',
        'fps',
        'sim/s',
        'frame p50/p95/p99 ms',
        'step p50/p95/max ms',
        'over target budget',
        'js heap',
        'process rss',
        'gpu',
      ],
      hfr.rates.map(rate => [
        rate.targetHz + ' Hz',
        rate.effectiveHz.toFixed(2) + ' Hz',
        rate.rateMatched && (syntheticTrial(hfr, rate) || physicalTrialValid(hfr, rate)) ? 'yes' : 'no',
        syntheticTrial(hfr, rate) ? 'synthetic' : !physicalTrialValid(hfr, rate)
          ? 'incomplete' : rate.headroomPassed ? 'pass' : 'over',
        `${rate.cssWidth}×${rate.cssHeight} / ${rate.backingWidth}×${rate.backingHeight}`,
        rate.displayMode,
        rate.schedulingMode,
        rate.achievedFps.toFixed(1),
        rate.simTicksPerSec.toFixed(1),
        `${rate.frameIntervalMs.p50Ms.toFixed(2)} / ${rate.frameIntervalMs.p95Ms.toFixed(2)} / ${rate.frameIntervalMs.p99Ms.toFixed(2)}`,
        `${rate.stepDurationMs.p50Ms.toFixed(2)} / ${rate.stepDurationMs.p95Ms.toFixed(2)} / ${rate.stepDurationMs.maxMs.toFixed(2)}`,
        `${rate.overBudgetSteps}/${rate.frames} (${(rate.overBudgetShare * 100).toFixed(1)}%)`,
        fmtMiB(rate.jsHeapUsedBytes),
        fmtMiB(rate.processMemory.rssBytes),
        rate.gpu?.vramUsedBytes != null
          ? `${fmtMiB(rate.gpu.vramUsedBytes)}${rate.gpu.gpuUtilPercent != null ? ' ' + rate.gpu.gpuUtilPercent + '%' : ''}`
          : '-',
      ]),
    ),
  ]
  if (hfr.caveats.length > 0) {
    lines.push('', '### Caveats', '', ...hfr.caveats.map(note => '- ' + note))
  }
  return lines.join('\n')
}

function formatMissingEvidence(report: CapacityReport): string {
  const missing = report.summary.missingEvidence
  if (!Array.isArray(missing)) return 'not recorded'
  return missing.length ? missing.join(', ') : 'none'
}

export function formatCapacityMarkdown(report: CapacityReport): string {
  const header = [
    `# MSIS3 Capacity Report: ${report.label}`,
    '',
    `- Generated: ${report.generatedAt}`,
    `- Zones: ${formatZones(report.zoneCount, report.composition)}`,
    `- Assets: ${formatAssets(report.assets)}`,
    `- Over-budget metrics: ${report.summary.overBudgetMetrics.length ? report.summary.overBudgetMetrics.join(', ') : 'none'}`,
    `- Warn (>=80%) metrics: ${report.summary.warnBudgetMetrics.length ? report.summary.warnBudgetMetrics.join(', ') : 'none'}`,
    `- Missing evidence: ${formatMissingEvidence(report)}`,
  ]
  const sections = [header.join('\n')]
  if (report.workspace) sections.push(formatWorkspace(report.workspace, report.composition))
  if (report.archive) sections.push(formatArchive(report.archive, report.composition))
  if (report.hfr) sections.push(formatHfr(report.hfr))
  return sections.join('\n\n') + '\n'
}

function deltaTable(title: string, rows: MetricDelta[]): string {
  const active = rows.filter(row => row.base !== null || row.target !== null)
  if (active.length === 0) return ''
  return [
    `## ${title}`,
    '',
    table(
      ['metric', 'base', 'target', 'delta', 'ratio'],
      active.map(row => [
        row.metric,
        fmtValue(row.base, row.unit) + (row.cloneStatus ? ' (' + row.cloneStatus.base + ')' : ''),
        fmtValue(row.target, row.unit) + (row.cloneStatus ? ' (' + row.cloneStatus.target + ')' : ''),
        row.delta === null ? '-' : (row.delta >= 0 ? '+' : '') + fmtValue(row.delta, row.unit),
        row.ratio === null ? '-' : row.ratio.toFixed(2) + 'x',
      ]),
    ),
  ].join('\n')
}

export function formatComparisonMarkdown(diff: ComparisonReport): string {
  const parts = [
    `# Capacity Comparison: ${diff.baseLabel} vs ${diff.targetLabel}`,
    '',
    `- Zones: ${formatZones(diff.baseZoneCount, diff.baseComposition)} -> ${formatZones(diff.targetZoneCount, diff.targetComposition)}`,
    `- Assets: ${formatAssets(diff.baseAssets)} -> ${formatAssets(diff.targetAssets)}`,
    deltaTable('Workspace deltas', diff.workspaceDeltas),
    deltaTable('Archive deltas', diff.archiveDeltas),
    deltaTable('Distinct media deltas', diff.mediaDeltas),
    deltaTable('Memory deltas', diff.memoryDeltas),
    deltaTable('HFR performance deltas', diff.hfrDeltas),
    ...diff.excludedTrials.map(reason => '- Excluded ' + reason),
  ].filter(Boolean)
  return parts.join('\n\n') + '\n'
}
