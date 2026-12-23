// tools/core/engine.mjs
// the one place node reads engine data: engine/constants.json (engine/constants.py writes it), every value python's own

import C from '../../engine/constants.json' with {type:'json'}

// the profiles stay frozen through their settings, so no tool can change one
const frozen=value=>{if(value&&typeof value==='object'){Object.values(value).forEach(frozen);Object.freeze(value)}return value}
export const PROFILES=frozen(C.PROFILES)
// play, observe & certify drive the turbowarp build
export const VIEW=PROFILES[C.VIEW]
export const PROJECT_SETTINGS=VIEW.settings
// turbowarp reads an archive's settings from the stage comment line that ends in this marker
export const SETTINGS_MARKER=C.SETTINGS_MARKER
// the donor targets the build copies from the sa3 campaign archive, in order (engine/presentation/stage.py)
export const PRESERVED_TARGETS=Object.freeze(C.PRESERVED_TARGETS)
export const BLANK_COSTUME=C.BLANK_COSTUME
export const HELD_COSTUME_TARGETS=Object.freeze(C.HELD_COSTUME_TARGETS)
// the only sprites whose costume names may read as numbers (engine/presentation/stage.py)
export const NUMERIC_COSTUME_TARGETS=Object.freeze(C.NUMERIC_COSTUME_TARGETS)
// the fence costume a fenced build appends to every fenced sprite (engine/core/fence.py)
// * the browser bundles have no Buffer and never read the bytes
export const fenceCostume={record:C.fenceCostume.record,bytes:globalThis.Buffer?.from(C.fenceCostume.svg)}
export const KEY_LAYOUTS=C.KEY_LAYOUTS
export const ZONE_ORDER=C.ZONE_ORDER
export const BLEND_SNAP=C.BLEND_SNAP
export const TILE_COLLISION=Object.freeze(C.TILE_COLLISION)
// the game-wide donor pin, the engine's own catalogs & the tracked source tables its compose reads (engine/compose.py,
// engine/core/animate.py), each a repo path the build's input closure lists
export const DONOR_PIN=C.DONOR_PIN,ENGINE_CATALOGS=Object.freeze(C.ENGINE_CATALOGS),ENGINE_TABLES=Object.freeze(C.ENGINE_TABLES)

// an act's names from its number & a key layout's names in DEFAULT_KEYS order (the option label, each action's key &
// the controls column), as engine/core/acts.py act_names & engine/presentation/menus.py key_names give them: constants.json holds
// python's own results, so no copy of either rule can drift
export function actNames(act) {
  if(!C.ACT_NAMES[act])throw new Error('No act '+act+' in engine/constants.json ACT_NAMES')
  return C.ACT_NAMES[act]
}
export function keyNames(layout) {
  const at=KEY_LAYOUTS.findIndex(known=>known.join()===layout.join())
  if(at<0)throw new Error('No key layout '+layout.join()+' in engine/constants.json KEY_LAYOUTS')
  return C.KEY_NAMES[at]
}
