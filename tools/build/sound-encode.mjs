// tools/build/sound-encode.mjs
// the build's wav & flac handling: thin wrapper over @scratch-agent/sb3's pcm codec & verified flac encoder

import {createRequire} from 'node:module'
import {join} from 'node:path'
import {toolkit} from '../core/toolkit-root.mjs'

// load only the toolkit's media package, not all of tools/core/toolkit.mjs
const require=createRequire(join(toolkit,'package.json'))
const media=await import(require.resolve('@scratch-agent/sb3'))

// a 16-bit stereo pcm wav's rate & sample data, or null for any other wav
export const stereoPcm=bytes=>media.readStereoPcm16Wav(bytes)
export const dualMono=pcm=>media.isDualMonoPcm16(pcm)
// a mono 16-bit wav of the left channel (lossless for dual mono) or, w/ mix, of the two channels' rounded mean
export const monoWav=(pcm,mix)=>media.foldStereoPcm16ToMonoWav(pcm,mix?'mean':'left')

// the encoder settings every shipped flac is written w/, & the encoder's own version line
export const FLAC_FLAGS=[...media.FLAC_ENCODE_FLAGS_V1]
export const flacVersion=()=>media.getFlacEncoderVersionV1()

// a 16-bit pcm wav as flac at --best, w/ streaminfo & sample checks; label names the wav in the encoder's errors
// * the bytes stay in memory: a published file would refuse a corrected or re-pinned encode on retry
export async function flacOf(wav,label) {
  const {bytes}=await media.encodeVerifiedFlacV1(wav,{label})
  return bytes
}
