// tools/capacity/capacity-types.ts
// shared report & configuration types for workspace, archive & hfr capacity measurements

export type BudgetStatus = 'ok' | 'warn' | 'over'
export type DisplayMode = 'physical-display' | 'synthetic'
export type SchedulingMode = 'display-raf' | 'display-raf-paced' | 'synthetic-interval'
export type RenderBackend = 'metal' | 'gl-egl' | 'swiftshader'
export type DisplayRequest = 'auto' | 'physical' | 'synthetic'

export interface BudgetEntry {
  // metric identifier matching BUILD_LIMITS / COMPILE_LIMITS names
  metric: string
  // measured count or byte figure
  observed: number
  // configured msis3 build or compile limit
  limit: number | null
  // live toolkit hard ceiling when available
  hardLimit: number | null
  // observed / effective limit, null when unbounded
  ratio: number | null
  // remaining room before hitting the effective limit
  headroom: number | null
  unit: 'count' | 'bytes' | 'pixels' | 'code-units'
  status: BudgetStatus
}

// what an archive's held zones are, read from its receipts & never guessed from the zone count
export interface ZoneComposition {
  // campaign holds every real zone once in order, partial only some of them, replicated any synthetic copy
  kind: 'campaign' | 'partial' | 'replicated' | 'unverified'
  realZones: string[]
  copies: {id: string; source: string; index: number}[]
  // times the real zones are held, 1 when nothing is copied
  replicate: number
  // campaign zones the archive does not hold
  missingZones: string[]
  // why a composition is unverified, or what else its evidence lacks
  notes: string[]
}

// the asset release or private candidate a capacity stage was built from
export interface AssetBaseline {
  source: 'release' | 'candidate'
  version: string
  manifestSha256: string
}

// the clones the build reserved for its worst map. nothing here was counted at runtime
export interface CloneReserve {
  // checked matches the profile and every held map, unverified lacks that evidence, missing has no budget
  status: 'checked' | 'unverified' | 'missing'
  peak: number | null
  acts: Record<string, number>
  worstMap: string | null
  note: string | null
}

export interface WorkspaceBudgetReport {
  workspaceDir: string
  manifestPath: string
  baselinePath: string | null
  receiptsDir: string | null
  // manifest & source file totals charged against COMPILE_LIMITS
  sourceFiles: number
  sourceBytes: number
  manifestBytes: number
  baselineBytes: number
  largestSourceFile: {path: string; bytes: number} | null
  preparedAssets: number
  targets: number
  scripts: number
  procedures: number
  declarations: number
  variableDeclarations: number
  listDeclarations: number
  broadcastDeclarations: number
  // largest initial list declared in scratch-workspace.json
  maxListItemsInManifest: number
  maxListInManifest: {target: string; list: string; items: number} | null
  maxStringCodeUnits: number
  // full on-disk footprint of the generated workspace directory
  workspaceDirFiles: number
  workspaceDirBytes: number
  // authoritative compiler plan costs when receipts/compile.json is present
  compileReceiptCosts: Record<string, number> | null
  compileReceiptLimits: Record<string, number> | null
  // limits the receipt was compiled under that differ from today's COMPILE_LIMITS
  compileLimitChanges?: {limit: string; compiled: number; current: number}[]
  budgets: BudgetEntry[]
}

export interface MediaFormatTotals {
  format: string
  records: number
  distinctFiles: number
  distinctBytes: number
  residentBytes: number
}

export interface DistinctMediaSummary {
  costumeRecords: number
  distinctCostumeFiles: number
  soundRecords: number
  distinctSoundFiles: number
  totalRecords: number
  distinctAssetFiles: number
  // records / distinctAssetFiles ratio (>= 1.0)
  recordToFileRatio: number
  totalDistinctBytes: number
  unreferencedEntries: number
  unreferencedBytes: number
  // png resolution 1 (upscaled 2x at load) vs resolution 2 vs svg vector
  costumeResolutions: {
    resolution1: {records: number; distinctFiles: number; textureBytes: number}
    resolution2: {records: number; distinctFiles: number; textureBytes: number}
    vector: {records: number; distinctFiles: number}
  }
  byFormat: MediaFormatTotals[]
  // runtime texture, decoded image source, 48 khz pcm & encoded sound totals
  textureBytes: number
  decodedImageSourceBytes: number
  pcmBytes48k: number
  encodedSoundBytesUnique: number
  encodedSoundBytesResident: number
  largestAssets: {path: string; format: string; bytes: number; references: number}[]
}

export interface ListEntrySummary {
  target: string
  list: string
  items: number
  bytes: number
}

export interface ListSummary {
  totalLists: number
  totalItems: number
  totalBytes: number
  runtimeScalarSlots: number
  maxItems: number
  maxList: ListEntrySummary | null
  topByItems: ListEntrySummary[]
  topByBytes: ListEntrySummary[]
}

export interface StaticMemorySummary {
  textureBytes: number
  decodedImageSourceBytes: number
  pcmBytes48k: number
  encodedSoundBytesResident: number
  // combined estimated runtime media footprint (textures + image sources + 48k pcm)
  estimatedPackagedMediaBytes: number
  // scratch-vm 15.1 js heap measured in node via tools/replay/vanilla-vm.ts when enabled
  vanillaVmHeap: {
    projectHeapBytes: number
    runtimeBlocks: number
    bytesPerBlock: number
  } | null
}

export interface ToolkitAdmissionSummary {
  ran: boolean
  passed: boolean | null
  stage: string | null
  code: string | null
  error: string | null
  // limits clamped against live toolkit hard ceilings before running admission
  clampedLimits: Record<string, {configured: number; hard: number}>
}

export interface ArchiveBudgetReport {
  archivePath: string
  sha256: string
  zoneCount: number | null
  clones?: CloneReserve
  tier: string | null
  settings: Record<string, unknown> | null
  archiveBytes: number
  entries: number
  projectJsonBytes: number
  projectJsonBytesSent: number
  variableRecords: number
  restoredKeyBytes: number
  // exact edit-admission & json-scanner counts computed non-throwing
  counts: {
    targets: number
    blockRecords: number
    scriptRoots: number
    declarations: number
    listItems: number
    runtimeScalarSlots: number
    comments: number
    monitors: number
    costumes: number
    maxCostumesPerTarget: number
    sounds: number
    maxSoundsPerTarget: number
    indexedSemanticRecords: number
    jsonNodes: number
    jsonDepth: number
    maxMembersPerContainer: number
    maxStringCodeUnits: number
    decodedCostumeBytes: number
    referencePixels: number
    assetBytes: number
    largestAssetBytes: number
    largestAssetPath: string | null
  }
  assetLoad: {
    costumeRecords: number
    soundRecords: number
    assetRequests: number
    uniqueAssets: number
    loadSeconds: number
    site: boolean
    warnRequests: number
    warning: string | null
  }
  groups: {
    group: string
    targets: number
    blocks: number
    blockBytes: number
    listBytes: number
    costumes: number
    textureBytes: number
    sounds: number
    pcmBytes: number
  }[]
  distinctMedia: DistinctMediaSummary
  lists: ListSummary
  staticMemory: StaticMemorySummary
  toolkitAdmission: ToolkitAdmissionSummary
  budgets: BudgetEntry[]
}

export interface ProcessMemoryByType {
  browser: number
  renderer: number
  'gpu-process': number
  other: number
}

export interface ProcessMemorySnapshot {
  // process resident set size (VmRSS on linux, ps rss on macos)
  rssBytes: number
  // proportional set + swap (linux smaps_rollup) or phys_footprint (macos)
  footprintBytes: number
  rssByType: ProcessMemoryByType
  footprintByType: ProcessMemoryByType
  processCount: number
  rssFallbackCount: number
}

export interface GpuSample {
  source: 'nvidia-smi' | 'drm-sysfs'
  name: string | null
  vramUsedBytes: number | null
  vramTotalBytes: number | null
  gpuUtilPercent: number | null
  memUtilPercent: number | null
  temperatureC: number | null
}

export interface GpuProbeMeta {
  available: boolean
  source: 'nvidia-smi' | 'drm-sysfs' | null
  name: string | null
  vramTotalBytes: number | null
  note: string
}

export interface DisplayEnvironment {
  // derived from the completed trials, including synthetic fallback
  mode: DisplayMode | 'mixed' | 'incomplete'
  headless: boolean
  backend: RenderBackend
  glRenderer: string | null
  hardwareGpu: boolean
  measuredDisplayHz: number | null
  displayProbeSamples: number
  displayProbeSpanMs?: number | null
  displayProbeMeanMs?: number | null
  displayProbeP50Ms: number | null
  displayProbeP95Ms: number | null
  screenWidth: number
  screenHeight: number
  devicePixelRatio: number
  displayEnv: string | null
  notes: string[]
}

export interface DeserializeDiagnosticSample {
  elapsedMs: number
  stageMs: number
  requestsStarted: number
  requestsCompleted: number
  assetsCreated: number
  skinsCreated: number
  soundsDecoded: number
  zipReadsCompleted?: number
  imageDecodesCompleted?: number
  jsHeapUsedBytes: number | null
}

export interface DeserializeDiagnostics {
  expectedTargets: number
  expectedCostumes: number
  expectedSounds: number
  assetRequestsStarted: number
  assetRequestsCompleted: number
  assetRequestsFailed: number
  assetsCreated: number
  bitmapSkins: number
  svgSkins: number
  soundsStarted: number
  soundsDecoded: number
  zipLookups: number
  zipRegexFallbacks: number
  zipReadsStarted: number
  zipReadsCompleted: number
  zipReadBytes: number
  imageDecodesStarted: number
  imageDecodesCompleted: number
  imageDecodesFailed: number
  imageDecodeMs: number
  maxImageDecodeMs: number
  milestonesMs: {
    firstRequest: number | null
    requestsQueued: number | null
    firstAsset: number | null
    firstSkin: number | null
    firstComplete: number | null
  }
  samples: DeserializeDiagnosticSample[]
}

export interface TimingStats {
  samples: number
  meanMs: number
  p50Ms: number
  p95Ms: number
  p99Ms: number
  minMs: number
  maxMs: number
}

export interface LoadPhaseReport {
  kind: 'cold' | 'warm'
  runIndex: number
  httpCacheHit: boolean
  transfer: 'no-request' | 'revalidated' | 'full'
  transferredBytes: number
  loadMs: number
  fetchMs: number
  unzipParseMs: number
  deserializeMs: number
  installMs: number
  compileAllMs: number | null
  compileFunctions: number | null
  compileErrors: number | null
  largestFunctionChars: number | null
  largestFunctionName: string | null
  resolution1Encodes: number
  resolution1EncodeMs: number
  pcmBytes: number
  soundPlayers: number
  sampleRate: number
  encodedResidentBytes: number
  jsHeapBeforeBytes: number
  jsHeapAfterBytes: number
  jsHeapDeltaBytes: number
  jsHeapTotalAfterBytes: number
  processMemoryBefore: ProcessMemorySnapshot
  processMemoryAfter: ProcessMemorySnapshot
  processRssDeltaBytes: number
  processFootprintDeltaBytes: number
  gpuBefore: GpuSample | null
  gpuAfter: GpuSample | null
  deserializeDiagnostics?: DeserializeDiagnostics | null
}

export interface Handoff {
  frame: number
  fromZone: number
  fromMap: number
  zone: number
  map: number | null
  previousLiveMs: number | null
  changedMs: number
  endMs: number | null
  elapsedMs: number | null
  status: 'pending' | 'resumed' | 'superseded' | 'timeout' | 'censored'
}

export interface PhysicalMonitor {
  pid: number
  window: string
  monitor: number
  name: string
  connector: string
  driver: string
  edidSha256: string
  width: number
  height: number
  refreshRate: number
}

export interface PhysicalEvidence {
  monitor: PhysicalMonitor
  focusChecks: number
  controlHz: number
  controlMs: number
  controlMissedPercent: number
  renderer: string
  visible: boolean
}

export interface RateRunReport {
  targetHz: number
  effectiveHz: number
  rateMatched: boolean
  headroomPassed?: boolean
  startState: Record<string, string | number | boolean>
  tickField: string
  cssWidth: number
  cssHeight: number
  viewportWidth: number
  viewportHeight: number
  sampleMs: number
  budgetMs: number
  schedulingMode: SchedulingMode
  displayMode: DisplayMode
  resolution: number
  backingWidth: number
  backingHeight: number
  warmupMs: number
  durationMs: number
  frames: number
  achievedFps: number
  frameIntervalMs: TimingStats
  stepDurationMs: TimingStats
  overBudgetSteps: number
  overBudgetShare: number
  droppedIntervals: number
  handoffs?: Handoff[]
  progress?: ReturnType<typeof import('./capacity-rates.ts').simulationProgress>
  physical?: PhysicalEvidence
  tickResets?: number
  simTicks: number
  simTicksPerSec: number
  maxCatchupTicks: number
  jsHeapUsedBytes: number
  jsHeapTotalBytes: number
  processMemory: ProcessMemorySnapshot
  gpu: GpuSample | null
}

export interface HfrSceneConfig {
  scene: 'play' | 'title'
  zoneIndex: number
  act: 1 | 2
  character: number
  holdKey: string | null
  resolution: number
  packagedRuntime: boolean
}

export interface HfrReport {
  archivePath: string
  sha256: string
  settings: Record<string, unknown>
  scene: HfrSceneConfig
  display: DisplayEnvironment
  footprintMethod: string
  gpuProbe: GpuProbeMeta
  loadDiagnostics?: boolean
  coldLoad: LoadPhaseReport
  warmLoads: LoadPhaseReport[]
  warmLoadMedianMs: number | null
  rates: RateRunReport[]
  physicalFailures?: {targetHz: number; reason: string}[]
  caveats: string[]
}

export interface IsolatedBuildResult {
  stageDir: string
  zoneCount: number
  // the factor the held zones use, 1 for a real build
  replicate: number
  composition?: ZoneComposition
  assets?: AssetBaseline
  archiveId: string
  archivePath: string
  workspaceDir: string
  receiptsDir: string
  sha256: string
  durationMs: number
  peakRssBytes: number | null
  stages: Array<{stage: string; durationMs: number; peakRssBytes: number | null}>
  livePointersVerifiedUnchanged: boolean
}

export interface CapacityReport {
  schemaVersion: 1
  generatedAt: string
  label: string
  zoneCount: number | null
  // null when no zones.json describes the archive. absent in reports saved before it was recorded
  composition?: ZoneComposition | null
  assets?: AssetBaseline | null
  isolatedInputs: {
    isolatedRoot: string | null
    workspaceDir: string | null
    archivePath: string | null
    receiptsDir: string | null
  }
  workspace: WorkspaceBudgetReport | null
  archive: ArchiveBudgetReport | null
  hfr: HfrReport | null
  summary: {
    overBudgetMetrics: string[]
    warnBudgetMetrics: string[]
    // budgets & identities this run had no evidence for
    missingEvidence?: string[]
    displayMode: DisplayEnvironment['mode'] | null
  }
}

export interface MetricDelta {
  cloneStatus?: {base: CloneReserve['status']; target: CloneReserve['status']}
  metric: string
  base: number | null
  target: number | null
  delta: number | null
  ratio: number | null
  unit: string
}

export interface ComparisonReport {
  baseLabel: string
  targetLabel: string
  baseZoneCount: number | null
  targetZoneCount: number | null
  baseComposition?: ZoneComposition | null
  targetComposition?: ZoneComposition | null
  baseAssets?: AssetBaseline | null
  targetAssets?: AssetBaseline | null
  workspaceDeltas: MetricDelta[]
  archiveDeltas: MetricDelta[]
  mediaDeltas: MetricDelta[]
  memoryDeltas: MetricDelta[]
  hfrDeltas: MetricDelta[]
  excludedTrials: string[]
}
