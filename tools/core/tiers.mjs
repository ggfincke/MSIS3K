// tools/core/tiers.mjs
// the fidelity tiers a manifest archive builds at: the host limits each exists to meet & the lossy levers it may apply

import TIERS_JSON from './tiers.json' with {type: 'json'}

/**
 * A host's caps in bytes, which the build checks the archive against.
 * @typedef {Object} HostLimits
 * @property {number} [assetBytes]
 * @property {number} [projectJsonSentWarnBytes]
 * @property {number} [projectJsonSentBytes] under it the build first shortens the archive's block ids (tools/build/configure-archive.mjs
 *   compactIds), a lossless step
 * @property {number} [tabFootprintBytes]
 */
/**
 * A tier's levers, which tools/build/build.mjs reads.
 * @typedef {Object} Tier
 * @property {HostLimits} hostLimits
 * @property {'wav' | 'mp3-where-breaching' | 'mp3'} music wav ships each music record's intake wav,
 *   mp3-where-breaching encodes a record as 160 kbps mp3 only when its wav would breach a host limit, mp3 encodes every
 *   music record
 * @property {boolean} monoMusic downmix the true-stereo music
 * @property {boolean} monoEffects downmix the true-stereo effects
 * @property {boolean} liteArt the lighter art: plain menu backdrops & no spark clones (engine/presentation/stage.py), & no
 *   wet cut parts (engine/objects/draw.py wet_cuts)
 * @property {{audioSampleRate?: number}} [page] the settings a page we host applies, copied into the build pointer
 *   (tools/play/play.mjs reads it)
 */
// site's measured caps: tools/NOTES.md#TIERS. the build checks tools/core/costs.mjs sentBytes' estimate of the sent bytes,
// warning above the 4.5 MB budget & again above the 5 MiB cap, which it reports w/o refusing the archive
// * every asset stays at full fidelity in max, and a lossy lever applies only in a tier that names it, to meet that
// tier's host limits; the lossless levers (a dual-mono wav shipped as mono) apply in every tier
// * the table is tools/core/tiers.json, which engine/compose.py reads too (its snapshot composes each manifest tier): sizes
// are bytes there, site's 10 MiB per asset & 5 MiB of sent project.json
const frozen = value => { if (value && typeof value === 'object') { Object.values(value).forEach(frozen); Object.freeze(value) } return value }
/** @type {Readonly<Object<string, Tier>>} */
export const TIERS = frozen(TIERS_JSON)
