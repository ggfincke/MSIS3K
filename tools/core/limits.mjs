// tools/core/limits.mjs
// the admission ceilings every build compiles under & certify admits its archive against, & the site load budget size.mjs reports

const MIB = 1024*1024
// engineering budget for one campaign archive, separate from the scratch site's limits
export const RESOURCE_PROFILE = 'large-project'
export const BUILD_LIMITS = Object.freeze({
  targets: 512,
  blocks: 1_000_000,
  scripts: 8_192,
  declarations: 16_384,
  costumeRecords: 400_000,
  costumesPerTarget: 32_768,
  decodedCostumeBytes: 2048*MIB,
  // the 14-zone workload needs 9,552,452 slots when each zone owns its stored data
  runtimeScalarSlots: 10_000_000,
  sounds: 4_096,
  soundsPerTarget: 1_024,
  indexedRecords: 2_000_000,
  jsonNodes: 32_000_000,
  membersPerContainer: 400_000,
  // launch base's wet foreground stores 138,845 native pixel runs in one list
  listItems: 150_000,
  stringCodeUnits: 16_000_000,
  entries: 400_000,
  bytesPerAsset: 25*MIB,
  projectJsonBytes: 256*MIB,
  sb3Bytes: 512*MIB,
  assetBytes: 1024*MIB,
  sourceBytes: 512*MIB,
  preparedAssets: 4_096,
  sourceFiles: 8_192,
  // scratch's native clone ceiling, which each act's world clones stay under (tools/build/build.mjs, tools/certify/certify.mjs)
  clones: 300,
})

// the compile plan records each key under the compiler's public name
export const COMPILE_LIMITS = Object.freeze({
  maximumTargets: BUILD_LIMITS.targets,
  maximumBlocks: BUILD_LIMITS.blocks,
  maximumScripts: BUILD_LIMITS.scripts,
  maximumDeclarations: BUILD_LIMITS.declarations,
  maximumCostumes: BUILD_LIMITS.costumeRecords,
  maximumCostumesPerTarget: BUILD_LIMITS.costumesPerTarget,
  maximumAssetBytes: BUILD_LIMITS.assetBytes,
  maximumSb3Bytes: BUILD_LIMITS.sb3Bytes,
  maximumProjectJsonBytes: BUILD_LIMITS.projectJsonBytes,
  maximumDecodedCostumeBytes: BUILD_LIMITS.decodedCostumeBytes,
  maximumRuntimeScalarSlots: BUILD_LIMITS.runtimeScalarSlots,
  maximumSounds: BUILD_LIMITS.sounds,
  maximumSoundsPerTarget: BUILD_LIMITS.soundsPerTarget,
  maximumIndexedSemanticRecords: BUILD_LIMITS.indexedRecords,
  maximumJsonNodes: BUILD_LIMITS.jsonNodes,
  maximumMembersPerContainer: BUILD_LIMITS.membersPerContainer,
  maximumListItemsPerList: BUILD_LIMITS.listItems,
  maximumStringCodeUnits: BUILD_LIMITS.stringCodeUnits,
  maximumArchiveEntries: BUILD_LIMITS.entries,
  maximumBytesPerAsset: BUILD_LIMITS.bytesPerAsset,
  maximumSourceBytes: BUILD_LIMITS.sourceBytes,
  maximumPreparedAssets: BUILD_LIMITS.preparedAssets,
  maximumSourceFiles: BUILD_LIMITS.sourceFiles,
})

// the archive admission every tool that reads a built archive back passes the toolkit (ir.ProjectIR.fromSb3's limits)
export const ARCHIVE_LIMITS = Object.freeze({maxCompressedBytes: BUILD_LIMITS.sb3Bytes, maxEntries: BUILD_LIMITS.entries, maxProjectJsonBytes: BUILD_LIMITS.projectJsonBytes, maxAssetBytes: BUILD_LIMITS.bytesPerAsset, maxTotalAssetBytes: BUILD_LIMITS.assetBytes})

// use the same profile and derived pixel limits when inspecting the final bytes
export function admissionLimitsOf(plan, authoring) {
  const limits = authoring.resolveWorkspaceBuildLimitsV2(plan, RESOURCE_PROFILE)
  return {
    resourceProfile: RESOURCE_PROFILE,
    limits: authoring.workspaceArchiveLimitsV2(limits),
    editLimits: authoring.workspaceEditAdmissionLimitsV2(limits, RESOURCE_PROFILE),
  }
}

// certify's authoring host: its one source is the whole final archive, & a compile worker's budget charges the output
// archive & twice the asset bytes beside it, so the retained budget is the toolkit's hard 8 GiB
export const AUTHORING_LIMITS = Object.freeze({maxSourceFiles: BUILD_LIMITS.sourceFiles, maxSourceFileBytes: BUILD_LIMITS.sb3Bytes, maxSourceJsonBytes: 128*MIB, maxTotalSourceBytes: BUILD_LIMITS.sourceBytes, maxRetainedBytes: 8*1024*MIB})

// scratch.mit.edu's asset loader (scratch-storage's HostQueues AssetQueueOptions, since 2025-12) sends a burst of 64
// requests, then 64 a second, one per costume & sound record, a shared file's included; size.mjs warns a site archive
// past warnRequests, about 60 s of load
export const SITE_LOAD = Object.freeze({burstRequests: 64, requestsPerSecond: 64, warnRequests: 3_800})
