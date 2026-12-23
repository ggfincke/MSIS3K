// tools/core/compact-options.ts
// lossless id-compaction and deterministic sb3 packing options shared across builds and upload tools

// the fixed date a rewritten project.json is written at, matching the existing compacted archive layout
const ZIP_DATE=new Date('2000-01-01T00:00:00Z')
// initial parity options for msis3 builds: block & declaration compaction w/ reference verification, leaving comments untouched
export const COMPACT_IDS_OPTIONS=Object.freeze({blocks:true,declarations:true,comments:false,arguments:false,verifyReferences:true})
// explicit packing options keeping msis3 compacted archives byte-identical (project.json at ZIP_DATE/level 9, assets at epoch 0/level 6)
export const COMPACT_PACK_OPTIONS=Object.freeze({projectJsonDate:ZIP_DATE,assetDate:new Date(0),projectJsonCompressionLevel:9,assetCompressionLevel:6})
