# tools code notes

Detail kept out of tools/ comments. Each section is named for the symbol whose comment points here.

## CELL

`tools/media/s3k_assets.py`. The terrain catalog contract the cell tiler reads.

the terrain at 32 px cells (the catalog contract the cell tiler reads):
- a cell record is role 'cell': one image per distinct (act, wet, crop, pixels), named <act prefix>cell-NNNN in
  first-use order, w/ rgbaSha256, crop {left, top} and pivot (16 - left, 16 - top) inside its 32x32 cell, so a stamp
  at the cell's centre draws it where the whole cell would sit; a dry cell holding hcz1's intro colours carries
  paletteVariants {intro: name}, a twin on its box
- each act's cellTable maps chunk id -> priority -> variant (dry, wet) -> 16 entries, cell = cy * 4 + cx from the
  chunk's top-left: a static image name, an animated head {bank, animation {periodTicks, frames, durationsTicks}}
  (its one bank's own timeline, every frame on one box, tick 0 at phase 0 of clock mod periodTicks) or null; an
  empty pass or variant has no key
- a cell two or more banks animate is a patched cell {base, patches}: base the frame 0 image w/ every pixel a bank
  changes cut out (null when nothing is left), patches one animated head per bank on the box of the pixels it changes,
  in bank order; banks whose changed pixels overlap share one joint patch (bank 'a+b', the pass's frames on the joint
  period read from the oracle, on the stage clock). hcz & mgz have none (engine/world/terrain.py is_patched)
- every resting water line is a multiple of 32, so a cell is wet or dry whole and no mixed art exists
- a pass emitted w/ extra fields (a second art set the same chunk ids draw w/, e.g. {'artSet': 'bombership'}) files
  its rows in the act's cellSets table w/ those fields, laid out as cellTable, so the tiler keys its slot on them

## mp3_pcm

`tools/media/s3k_assets.py`.

* an mp3's trimmed stereo s16 samples, the same bytes on any host: ffmpeg's fixed-point `mp3` decoder w/ every cpu
extension off (-cpuflags 0) synthesises in integer c. the default mp3float decoder does not (its simd float output &
each arch's float->s16 converter differ between arm64 & x86, and its c float code is open to a compiler's fma
contraction). the fixed synthesis window floors each sample & carries the remainder into the next through one state
both channels share, which alone splits a mono-coded track's channels by up to 1 lsb; a track whose channels never
differ by more is mono-coded (a stereo one differs by far more), so its left channel is written to both, as the float
decode had them

## buildInputs

`tools/build/build-inputs.mjs`. The input closure & the layer rule the walk holds.

the receipt records the build's input closure: code reachable by relative import from tools/build/build.mjs, and by python
import from the composition's entries (engine/compose.py & each held zone's index.py, w/ tools/build/multi_zone.py for the
multi-zone project), the manifest, catalogs and decoded reference data it reads, a zone's row pin & placement patches,
the engine's source tables (tools/build/zone-host.mjs ENGINE_TABLES), the extracted tables as private JSON under
assets/tables/ & each held zone's assets/tables/ (engine/core/tables.py reads them), the art the presentation reads by
path, and the donor pin w/ the prepared donor manifest it names; docs & tools no import reaches stay editable. the
multi-zone project's closure is each zone's plus its own manifest
* the walk holds the layer rule: engine/ imports only engine/, scratch_agent (from the selected SA3_TOOLKIT checkout)
  & the standard library, a zone only engine/, the standard library & its own folder, and tools/ reach a zone only
  through engine/compose.py (and may import scratch_agent from the selected checkout); an edge that breaks it fails
  the build by name
* the rule is checked only on that closure & sees imports, not file reads: the zones' offline intake & prepare scripts
(zones/*/intake/*.py), which import from tools/, sit outside it
* the run id also hashes the toolchain (toolchain: node & its zlib, flac, python, and lame for a zone w/ an archive
whose tier may ship an mp3), which every pointer records beside it, so a run id that moved can be explained
* the data files are listed by hand, so the compose reports what it really read: engine/compose.py hooks every open,
writes reads.json beside the composition (python sources, build outputs & catalog-pinned art left out, the pinned art
once its bytes match its pin) and tools/build/build.mjs checkReads fails w/ `Input closure:` for a path the closure lacks

## COUNT_CACHE_VERSION

`tools/replay/count-blocks.mjs`. The result cache.

the result cache: a tape run's summary is a pure function of its inputs, so a run whose inputs all match a stored run's
is read back instead of stepped; a run w/o --tape steps on the wall clock & is never cached, and --cache off steps every
run. entries live under COUNT_BLOCKS_CACHE, default ~/.cache/msis3/count-blocks, outside every checkout like observe's
trace cache; delete the folder to clear it. only a 60 fps run that met its tape's expect block is stored (a miss throws)
* version 2: version 1 stepped on scratch-vm's wall-clock timers, so a slow step could desync a run & store it
* the key holds every input: the archive's sha, the tape as stepped (renamed), --window, --top, --track, --histogram,
the rename map (the stage names the run reads), this tool & every module it imports by relative path, the toolkit
identity (its scratch-vm), node's version & the host's cpu (msPerStep is wall time, so a hit carries the stored run's);
the summary's two paths are this run's

## byOpcode

`tools/replay/count-blocks.mjs`. How executed blocks are counted.

executed blocks are counted per opcode & per the top-level script holding the running stack block,
so a procedure's own blocks are attributed to its definition rather than to its caller
* w/o a renderer no sprite change requests a redraw, so the sequencer would repeat passes until its 25 ms budget;
a player redraws every frame the game draws, so each executed block requests one & a step stays one pass (a tape run
is also held to one pass by its timer, tools/replay/vanilla-vm.ts stepDeterministically)
inside a --window the step wrapper sets inWindow, & blocks also count toward each entry's windowBlocks, the window's
opcode tally and, for `set --histogram to VALUE`, the window's histogram of VALUE as [value, count] pairs, most frequent
first (an object would reorder integer keys), keeping the value's type

## expectTicks

`tools/replay/count-blocks.mjs`.

* a tape run on a 60 fps archive proves it followed the tape before it reports or caches: each tick through the replay end (TO with --through-window on) of the tape's expect
block (the typed values observe's trace holds there on the 60 fps archive) is read after the step that runs it, & any
miss fails the run. values compare loosely, as the lane 5 vanilla pair does: the interpreter & turbowarp's compiler can
keep one value as the number 3 & the string "3". the block claims nothing about a 30 fps archive (its two-tick frames
shift timers & scores, so gate.mjs runs observe --expect off on one), so such a run checks none & is never cached

## USAGE

`tools/gate/gate.mjs`

```text
usage:
  node tools/gate/gate.mjs --freeze DIR [--zones a,b] [--run-timeout MIN]
    builds every archive of each zone from its working inputs in one build run per zone, certifies the
    zones, copies the archives to DIR/archives/, verifies the copied archive digests & writes DIR/shas.txt
    (`<sha256>  <archive basename>`) and DIR/working-inputs.json (checkout HEAD, dirty status and the build-run ID
    for each archive). a freeze takes every zone, multi included, so --zones may only name them all
  node tools/gate/gate.mjs --label NAME [--pre DIR] [--out DIR] [--new latest|DIR] [--zones a,b] [--tapes a,b]
    [--lanes 1,2,...] [--jobs N] [--class I0|water32] [--final] [--tier-check] [--allow-stale] [--ignore-pattern P]
    [--tier fast|acceptance|soak] [--no-skip-identical] [--ignore-kind K]
    [--ignore-target T] [--rename-map F] [--trace-sounds a,b] [--tie-neighbours 4|8] [--tie-match M]
    [--tie-tolerance T] [--tie-share S] [--tie-run N] [--jitter SEED] [--trace-cache on|off] [--run-timeout MIN]
    [--intended-since CHECKOUT]
    runs the lanes, one comparison at a time (--jobs is capped at 1), against the baseline DIR (a --freeze folder;
    default OUT/pre/g0) into OUT/gate/NAME/ (OUT defaults
    to the folder two above --pre, so WORK/pre/g0 writes WORK/gate/NAME/)
each zone's tapes & lanes follow its gate policy, zones/<zone>/tapes/gate.json (POLICY_DEFAULTS has the keys)
the new archives come from the build pointers (latest, the default) or a folder of archives, where each archive must
match <zone>-<id>-<12 hex>.sb3 exactly once; every summary line names both archives' shas & summary.txt records the
flags & the full shas. exits 1 on any DIFFERS, EXTERNAL, missing archive, build pointers of two build runs, build
pointers of other sources than the checkout holds (w/o lane 8, unless --allow-stale), tie-cap
breach, storage difference, reach hit (or no trace to reach-check), failed build or certify, an observed-digest
mismatch in any mode, a late structural problem under --new latest with lane 8 or --final, a lane --lanes names that
compares nothing, and under --class I0 on any archive of the chosen zones whose bytes changed.
under --new latest --final, final gate acceptance requires current structural certification matching both the final
archive bytes and the active live toolkit even when --allow-stale is passed; use --allow-stale only for intentional
non-final historical comparisons with an explicit --label.
every child run (build, certify, observe, count-blocks, reach-check, size) has a watchdog, --run-timeout minutes
(default 30, run): past it the child's process group is killed & the run fails as timed out; a run that timed out
or crashed (a signal ended it, or observe's browser crash exit) runs once more, & the retry is reported, so a flaky
crash does not fail the gate but still shows. every mismatch observe reported before the accident must be reported again
by the retry, or the run fails & names the first lost one; the normal verdict & policy judge the retry's
* a tape's expect block is a claim about the 60 fps gate archive only, so L1 (and its --final scale 2 runs) checks it
and L2, L3 & L4, whose archives run other clocks, viewports, acts or literal types, pass observe --expect off
```

## insideWaterBand

`tools/gate/gate.mjs`. Class water32 & the band.

class water32: the 32 px cell tiler against the 128 px chunk tiler at a moving water line, for a zone whose policy
names the class. a differing pair passes when every recorded difference is a canvas snapshot taken while the line
sits strictly between two resting levels of its act, and each such sample's dumped canvases differ only inside the
band at the line; the levels come from the zone's water table (engine/compose.py --water), where a snapped line rests
at each level & an eased one at its top & its deepest level
the band: engine/world/terrain.py terrain_passes draws cell row r (depth 32r, level px down) w/ its top at canvas row
s*(32r - T), where T = -camera_y - 180 is the depth at canvas row 0 & s the device scale, and zones/hydrocity/world/world.py
wets a cell once 32r >= L = -s3k_water_visual_y; the chunk tiler wetted a whole chunk row only below its bottom (its
two mixed arts cut at 32 & 96), so the two differ at depths [32*ceil(L/32), 128*floor(L/128) + 128) where terrain is.
a box passes when its rows lie within the canvas rows that band touches; x is unrestricted

## tieMargin

`tools/replay/observe-core.mjs`. Snapshot ties.

a differing sample is a tie candidate when its render camera (either run's x or y) lies within --snapshot-tie-margin
stage pixels of a canvas pixel centre (a half pixel at scale 1, a quarter at scale 2), where nearest sampling flips; a
candidate is a tie only when at least --tie-match of its differing pixels (default 1, every one) each equal one of
their 4 neighbours (--tie-neighbours 8: their 8) in the other run's canvas, both ways (pixelTie has the one-way cases
& --tie-tolerance, the channel levels two colours may differ by & still be equal, default 0); ties are tallied as
snapshotTies, listed as kind snapshot-tie, & fail the comparison as kind snapshot-tie-cap when they pass --tie-share of
the compared samples (default 0.10) or --tie-run in a row (default 12)
* --tie-match below 1 is for quads that meet at a tie: there one canvas shows a texel row (or a gap) the other skips &
a translucent layer over a shifted one blends new colours, so a true tie leaves pixels w/ no neighbour match; a
changed pixel or a resized sprite matches almost none (measured at 4 neighbours: ties 0.58 & up, the controls 0.05 &
below)

## RENAME_KINDS

`tools/gate/gate-policy.mjs`. The rename map.

the compared run's names under a vocabulary rename, {variables, lists, targets, broadcasts, procedures} each mapping an
old name to its new one: run b's tape set & expect names resolve to its old names (tools/replay/tape.mjs archiveNames) & its
expectations are checked on its own trace, then its variables & lists are renamed & its page names sprites & sprite
locals by the new names; broadcasts & procedures never reach a trace
* saved values are never renamed (seeds or end storage): they are the player's browser's, so a rename that moves a
saved key loses the player's options & must show as a difference, not hide behind the map
the map may also drop names one run lacks, {drop: {variables, lists, targets}}, each a list of names left out of both
runs as --ignore & --ignore-target leave them, & name what a build fills at the flag, {fill: {variables, lists}},
skipped at tick 0 as --ignore-initial skips them (the multi-zone project's maps against each zone's archive)

## pixelTie

`tools/replay/observe-core.mjs`.

a tie candidate's verdict from both canvases (rgba rows as readPixels left them): a differing pixel is matched when it
equals one of its neighbours in the other canvas both ways, or one way when it sits on the canvas border or beside a
pixel matched both ways; equal means every channel within tolerance levels; a tie when at least share match of the
differing pixels are matched; at names the first that is not
* the one-way cases are the two halves of a quad seam: where one canvas shows the left quad's last texel column & the
other the right quad's first (or a gap), one pixel of the pair matches both ways & its partner only one way, & at the
canvas border the partner lies off the canvas; the tolerance covers a translucent layer over a shifted one, whose
texels' own alpha varies by a level or two (the lives plate's 215 to 223), so the blend shifts by as little

## comparison

`tools/replay/observe-core.mjs` class Comparison.

rebuild full state at each tick both runs recorded a row for (a 30 fps run records every second tick, a display-rate
run the last tick of each frame); a run's rows in between fold into its state & name what it touched; equal states
can only diverge in names either run touched
w/ max 1 it stops at the first difference; above 1 it runs every compared tick & keeps the names that currently differ,
which change status only on a tick some run touches them, to count the compared ticks each one differs on
* it streams: step compares every row of run a whose partner rows have all arrived (each side's rows grow as its page
hands them over, & a side read from the trace cache arrives whole), so each page can drop the rows & canvases of the
ticks it has passed (settled); lookup fetches both runs' render or picture rows & kept canvases at a tick, & renameB
reads run b's rows in the new vocabulary (the traces themselves are renamed only after the run, as before)

## TRACE_CACHE_VERSION

`tools/replay/observe-engine.mjs`. The trace cache.

the trace cache: a run's trace (its page's run record & end storage) is a pure function of what the page is given &
runs on, so a run whose inputs all match a stored run's is read back instead of played; --trace-cache off (or
--snapshot-dump, whose canvas only a live run draws) plays every run. entries live under OBSERVE_TRACE_CACHE, default
~/.cache/msis3/observe-traces, outside every checkout, so worktrees share a frozen baseline's runs; delete the folder
to clear it
* the key holds every input: the archive's sha, the tape as the page gets it (run b's renamed), the run options w/o
keep (which only holds canvases), the refresh & jitter on a display-rate archive (a fixed-rate clock never reads them),
the storage seed, the device scale, this file's bytes, the page bundle (observer-browser.mjs & everything it imports,
scaffolding included), the page html & extension scripts, the toolkit identity, the browser channel & version & the
host's cpu. A clean capture stores its key and an exact digest of its trace and storage. Both must match on reuse.
A cached run replayed for rows or canvases fails if any replayed row differs. A failed comparison's live traces go to
quarantine/ instead of the cache (tracePlacement in observe-core.mjs), so a real regression plays them again.

## tape ticks

`tools/replay/stepper-browser.mjs`. Which tape tick each step ends on.

a tape tick is one step of the 60 fps archive: a 60 hz simulation tick, or a step its clock thread spends starting
up or waiting inside a tick (an act load's awaited broadcasts); the stepper names the tape tick each step ends on:
- a 60 fps archive applies tick t's events, steps once & ends on t
- a 30 fps archive (two ticks per step, its profile's ticksPerFrame) applies ticks 2k-1 & 2k, steps once & ends on
  2k, so its ticks line up w/ the 60 fps archive's even ticks
- a display-rate archive (framerate 0) steps once per display frame of the run's refresh rate & runs the ticks its own
  clock reads off the project timer (0 to 4); a step counts one tape tick per tick it finishes, plus one when it ends
  before the clock's first frame or inside a tick, as the 60 fps archive spends a step on each; tick n's events apply
  right before it runs, before the step or, inside a frame of several ticks, the moment tick n-1 ends; a step that
  counts any tape tick ends on its last, so a frame's earlier ticks get no row, & a frame that ran no tick ends on
  none (its first frame only starts the clock)

## toolkitIdentity

`tools/core/toolkit.mjs`.

* tools/core/toolkit-pin.json pins the supported merged main commit a5a491dd90867f39446be533831c40829bbdb918 (a5a491d),
  equivalent pre-squash commit 7d22590903a89d5b3ae310379332d60a188c8d10 (7d22590) and base tree
  148ee10e8d8c99529b8521ef984d7db7f3904411; changing HEAD invalidates the distribution stamp and certification/compact
  receipts even when two commits share a tree.
* sdkSha256 covers the local Python package and dependency locks. The doctor checks the distribution stamp.
* dirtyDigest hashes the binary diff against HEAD, then each untracked file's path & bytes; distSha256 hashes the .js
files of the dist directories of the loaded toolkit packages' dependency closure (distHash); packages names every borrowed package &
every outside dependency of that closure (scratch-parser, jsdom, scratch-render, ...)
a process reads it once (the walk & dist hash are its cost): a run that calls it twice sees one state, and a failed
read is retried

## merge_zones

`tools/build/multi_zone.py`. The merge tools/build/multi-zone.mjs mergeZones runs for tools/build/build.mjs buildMulti.

the split:
- python (merge_zones): every block & declaration the merge writes and every choice over the zones' code: messages
  keyed per zone, the held & shared sprites, the layer slots & renames, the stage's union w/ its source lists, each
  simulation's flag defaults, reset & refill, each target's clear script, later zones' prefixed ids, the baseline's
  target records in layer order, & the shared, costume, rename & compare maps
- node: what reads or writes the built archive: the parts' built baselines (their targets in, & tools/build/multi-zone.mjs
  heldCostumes for each zone's compose input), the column layout (tools/build/layout.mjs layoutColumns) of the entries
  placements lists, a zone copy's distinct visual asset bytes (tools/build/build.mjs --replicate; MEDIA_UNION_TARGETS keeps
  audio records shared across copies), and the ProjectIR baseline from the targets w/ the zone pick sprite added
The input index names each part's composition, layout changes and target records by file and SHA-256.
Python resolves the assembly plan, checks each definition against Node's digest and returns references to definitions
and baseline media in merged.json. The loader rejects altered module bytes before reusing them.
The shared `scratch_agent.composition` helpers handle traversal, namespacing and conflicts. MSIS3 owns the campaign
order, carried state, target sharing, initial broadcasts, declaration restoration and comparison maps.

a sprite name w/ the same media, locals & scripts but message receivers in every zone is held once (a sprite
numbered by the held costumes holds their union, so each zone's numbers are the ones it was composed with), any other
sprite is the zone's own, & a later zone's sprite whose name another zone also uses is renamed '<label> <name>'.

## levers

`tools/build/build.mjs` addSounds. How the archive tier's levers (tools/core/tiers.mjs) treat each sound.

- the archive's tier picks each sound's lossy lever (tools/core/tiers.mjs): max ships every intake wav, site encodes a music
  record as mp3 only when its wav would breach scratch.mit.edu's asset cap (a sound's bytes never reach the sent
  project.json, whose record is the same size either way), and laptop encodes all music as mono mp3 & downmixes the
  true-stereo effects; lame writes the gapless delay header, so rate & sampleCount, which count frames, hold
- a turbowarp archive ships each wav as flac (lossless, about half the bytes) labelled mp3: scratch-parser's schema,
  which turbowarp desktop validates against as it loads, takes only wav & mp3, and the browser's decodeAudioData sniffs
  the content, so the flac bytes still decode losslessly (@turbowarp/sb3fix makes the same relabel on turbowarp.org,
  but desktop 1.17.1 refuses a flac dataFormat outright); a scratch archive keeps wav, which scratch.mit.edu's schema &
  player take
- so a turbowarp archive's "mp3" sounds (dataFormat, md5ext & zip entry) are really lossless flac, unless the tier
  asked lame for an mp3

## groupReport

`tools/build/size.mjs`. How each byte counts.

png & audio bytes count each asset once per group; decoded rgba & texture bytes count every costume record, as the
renderer holds a skin for each; decoded pcm is each sound at 48 kHz float32 per channel, as the browser's audio context
holds it. encoded bytes count one file copy per sound record beside the pcm on unpackaged runtimes such as turbowarp.org.
the local play page enables packaged runtime and drops those copies after decoding. targetTextureBytes is each
target's texture bytes, by name

## compileKey

`tools/build/build-cache.mjs`. What the compile key covers.

Normal builds cache the last successful compile by zone and archive ID. Direct native-editor and unstaged
replica builds add `capacity/<buildRunId>/` before the zone so the next normal build can reuse its entry.

the key covers the typed manifest (its baseline sha stands in by the baseline's project json & asset shas, from
which the toolkit packs baseline.sb3), every typed source file, COMPILE_LIMITS & ARCHIVE_LIMITS, the profile's settings &
the source files of every pass a hit skips (settingsPaths, tools/build/build.mjs KEYED_SOURCE_PATHS: the settings pass's
SETTINGS_SOURCE_PATHS, the import closure of tools/build/configure-archive.mjs, and tools/build/build.mjs & tools/build/build-cache.mjs,
which wire the passes), the toolkit identity (its commit, edits, dist & package versions), node's version & zlib and,
only when set, compact (a capped tier's shortened internal ids, tools/build/configure-archive.mjs compactIds), so the other
archives' entries stay valid
* an edit to tools/build/build.mjs therefore compiles every archive again; before, a hit returned the old final archive under
the new run id

## TIERS

`tools/core/tiers.mjs`. The site tier's measured caps.

site's caps: scratch.mit.edu answered 503 to a 10.76 MB asset upload and accepted a 10.02 MB one, and its project.json
save (a PUT) answered 413 to 6.75 MB and took 4.98 MB; the editor re-serializes before it sends, so the build checks
tools/core/costs.mjs sentBytes' estimate of the sent bytes: it warns above the 4.5 MB budget and, as the Scratch
archives are an experiment, warns rather than refuses above the 5 MiB cap

## BUILD_LIMITS

`tools/core/limits.mjs`. The measurements behind the ceilings.

The six-zone reference already needs a 138,845-item list and over four thousand Stage declarations.
The host selects `large-project` and resolves the configured build, edit and archive limits before compilation.

The combined 14-zone capacity workload stores distinct stage tables for synthetic copies. Its measured
9,552,452 slots exceed the initial 8,000,000-slot budget. The large-project profile now allows 10,000,000.
The browser gets a separate ten-minute setup window for this profile. The scenario deadline stays at two minutes.
A certificate records the toolkit's default scenario under `authoringSmoke`. The `smokeTests` field refers to
project smoke tapes, which run separately under the gate. Reusing a certificate checks the retained evaluation
against the archive digest and policy before accepting the smoke result.
The compiler also bounds workspace coordinates. When a stack and its leading note would place the root
past y = 1,000,000, placement continues in a new column to the right of the widest stack or note.
The original 14-zone stress layout exceeded this bound on the last shared character procedure.
Use [the capacity harness](capacity/capacity.ts) for the current workload. More than 65,534 archive entries
uses an entry-count ZIP64 end record. Scratch site restrictions apply independently.

## stepDeterministically

`tools/replay/vanilla-vm.ts`. Why a stepped run replays its tape exactly.

scratch-vm lets wall time decide how much a step runs: its sequencer repeats passes until 75% of the step time has
passed (& skips the step's pass outright if the process stalls before the first check), & a warp procedure's loop
yields to the next step once its thread has run Sequencer.WARP_TIME (500 ms) in that step, so a slow step under load
ends mid-frame & the replay drifts off its tape. a stepped run instead takes exactly one pass per step at the
archive's frame time (tools/core/archive-settings.mjs onePassTimer, as observe steps turbowarp) & warp loops never yield on
time, which turbowarp's stuck check under that timer never does either. the game reads no other clock: observe refuses
an archive w/ a timer, wait or current-time block (tools/replay/stepper-browser.mjs scanArchive), so its route follows the tape

## prepare-tails-assets

`tools/media/prepare-tails-assets.py`. Playable Tails' art, life icon & flight sounds, the tails section of
`assets/characters-catalog.json` (engine/player/characters.py CharacterCatalog). Run `uv run tools/media/prepare-tails-assets.py`;
it rewrites only the `tails` key, so the knuckles section stays its own hunk.

- Art: Advance 3 Tails (the private `reference/marble-garden/polish/tails-advance-3.png`, pinned) at native scale. The
  crop rects come from a separate private sprite curation & live in the private regeneration JSON (`read_original`);
  `curationVerified` checks every rect (`null` w/ `--without-curation`). Every clip but the `hang` grip faces left; the
  other facing's frames are mirrors. Ticks: the curation's 83.3 ms per pose at 60 Hz (`TICKS`).
- Pivots are the characters sprite's foot point (engine/presentation/stage.py `_characters_context` pose stamps a costume
  FOOT_DROP below the player centre), so a standing pose's feet meet the ground as sonic's do. Rules: `face` 9 px
  behind the face's front on the clip's shared floor (idle, walk, run, skid, duck, look_up), `shoes` over the lowest
  rows' middle (fly, fly_tired, hurt, victory), `ball` the compact ball's 36 px sheet grid & floor (roll; its centre
  lands ~0.2 px from the player centre at SONIC_SCALE, as sonic's rev ball), `rev` `SPIN_HALF` behind the rev's front
  (spindash), `body` sonic's death anchor (death).
- The tail: every Advance 3 body draws its own tails except the compact roll ball. `tails_roll` carries
  `tail: tails_tail_directional`: the detached phases (`TAIL`) turned a lossless quarter counterclockwise and
  pivoted on the roll ball's pivot where the sheet's own trailing-tails ball (`TAIL_COMPOSITE`) places them; drawn under
  the ball (stamp the tail first), the pair rebuilds that composite pixel for pixel. Rotating both by one direction
  around the foot point keeps them attached. The other `tails_tail_*` keys hold one blank costume (`blank: true`).
- Fallbacks (not in our catalogs): push -> the walk at S3K's resting push rate (12 ticks), swim -> fly (AniTails25's 8),
  swim_tired -> fly_tired (AniTails27's 5), each `fallbackOf` the real pose & reusing its costumes. skid is the
  backward-fall clip's braced pose, look_up the catalog's uncertain upward-looking pose; `tails_duck` has a
  `loopFrom` (`LOOP_FROM`; the poses before it lower into the crouch).
- Life icon: the hud lives piece (`tools/media/prepare-engine-assets.py` life_icon) on `Tails Life Icon.nem`
  (s3.asm ArtNem_TailsLifeIcon, PLC_07) & Pal_SonicTails line 0.
- Sounds: sfx_Flying `$BA` as `char-flying` & sfx_FlyTired `$BB` as `char-fly-tired`, the rips referenced in place;
  every zone's sounds take them (engine/zone_entry.py, tools/build/zone-host.mjs) & a characters build's S3K SFX plays them
  on `sfx_char_fly` & `sfx_char_fly_tired` (engine/presentation/audio.py CHARACTER_EFFECTS). Marble garden's own `flying` stays.

## KNUCKLES_POSES

`tools/media/prepare-knuckles-assets.py`. The knuckles section of `assets/characters-catalog.json`: what each pose is cut from
and the pivot contract `engine/presentation/knuckles_render.py` draws against.

- Every pose is a genuine Advance 3 frame from the private `reference/hydrocity/polish/advance3-knuckles.png` (sha
  pinned), cut by rects from a separate private sprite curation (sha pinned & checked unless `--without-curation`)
  that live in the private regeneration JSON (`read_original`), native facing left; `right` is the horizontal mirror
  w/ the pivot mirrored. Costume names are `knuckles-<pose>-<facing>-<i>`.
- Pivots are in source px, stamped at the player's feet (engine/presentation/stage.py `pose`: FOOT_DROP 11 below the centre,
  `SONIC_SCALE` 1.0625):
  - foot: the clip's shared sheet floor (its lowest opaque row) under the frame's opaque x-centroid (pixel centres),
    so a cycle keeps one floor & a steady body column (idle walk run skid duck look_up hurt victory fall slide getup)
  - body: the opaque box centre `BODY_LIFT` above the pivot, which lands it on the player centre (roll spindash
    death glide glide_turn ledge)
  - reach: the leftmost opaque column of the top `HAND_ROWS` share of rows, the fists, `PUSH_REACH` (10) px ahead of
    the pivot on the clip floor (`climb_idle` on `climb`'s, `FLOORS`),
    so at the 1.0625 scale they meet a face 11 px (the collision radius) from the player's x, as Sonic's push does
    (push, and climb & climb_idle, whose fists then touch the wall at player_x - 11 facing left, + 11 facing right)
- `glide_turn` holds absolute views (unmirrored `knuckles-glide-turn-0..3`: three-quarter left, front left, front
  right, three-quarter right; S3K's `RawAni_Knuckles_GlideTurn`). Each facing lists them in turn order away
  from that facing (`left` 0..3, `right` 3..0), so frame `floor(progress * 4)` of the facing the turn started from
  shows a turn `progress` of the way round.
- `ledge` is three real poses assembled for `Knuckles_ClimbLedge_Frames`' visible frames (the arm over the top, the
  body pulled over, the crouch on top), body-aligned like S3K's centred mappings, so the renderer steps the player
  by the table's x/y deltas and draws each frame on the centre. `climb` is the climbing cycle, `climb_idle`
  the latch pose. The ledge's first pose repeats a climb frame's pixels as its own costume, since its pivot differs.
- `ticksPerFrame` is the ROM's duration + 1 where the S3K script has a fixed one for the same role. Push spreads
  `AniKnuckles04`'s 132-tick zero-speed cycle over its poses (`PUSH_TICKS`), idle keeps Sonic's adapted breath
  (`TIMELINES`) & the rest take the curation's 83 ms estimate. Walk, run, roll & push are speed-driven in
  `Animate_Knuckles`, so a renderer may scale them.
- Fallbacks, no such pose in our catalogs: spindash reuses the roll ball's costumes; push is the fists-forward
  stepping walk; ledge is assembled as above. `look_up` is a chin-up pair the curation labels a crouch. Not cut: swim &
  balance (no pose key).
- Extra keys beyond `CharacterCatalog`: `sources` (provenance) on the section and `source`, `alignment`,
  `curationClipIds`, `nativeFacing`, `note` on each animation. `lifeIcon` is the hud lives piece decoded from
  `Knuckles Life Icon.nem` on `Pal_Knuckles` as palette line 0.
