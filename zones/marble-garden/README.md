# Marble Garden Zone

## Navigation

| Task | Start here |
| --- | --- |
| Follow the zone setup | [Build entry](index.py) · [Zone settings](manifest.json) · [Game loop](game.py) |
| Act 1 | [Drilling miniboss](bosses/miniboss.py) · [Drill movement](bosses/drill.py) · [Replay](tapes/act1-boss.json) |
| Act 2 | [Quakes and rising floor](events/story.py) · [Boss and flying capsule](bosses/end_boss.py) · [Replay](tapes/act2-boss.json) |
| Edit objects | [Object registry](objects/registry.py) · [Object families](objects/) · [Machinery](objects/machinery.py) |
| Edit the level | [Terrain](world/world.py) · [Presentation](world/presentation.py) · [Sound](world/audio.py) · [Media preparation](intake/) |
| Read the design notes | [Notes](docs/NOTES.md) · [Objects](docs/OBJECTS.md) |

Each [replay](tapes/) records inputs and expected results. [The gate](tapes/gate.json) selects which ones to compare across builds. Builds and replays need the private inputs the root [README](../../README.md) describes. Run these from the project root.

```sh
npm run build -- --zone marble-garden
npm run observe -- --zone marble-garden --tape zones/marble-garden/tapes/smoke.json
npm run observe -- --zone marble-garden --tape zones/marble-garden/tapes/act1-boss.json
npm run observe -- --zone marble-garden --tape zones/marble-garden/tapes/act2-boss.json
```

Marble Garden is the third zone, ported in full from the original Sonic 3. The behavior spec is [docs/OBJECTS.md](docs/OBJECTS.md), which describes the original; this file is the port's contract and lists where the port differs. Both acts are complete and live in one TurboWarp archive (and its display-rate twin):

- **Act 1** wraps vertically: Sonic starts in open air at the original's start, falls through the map's bottom onto the opening hill, and runs past platforms, hazards, gates and triggers, spinning tops and their rails, twisting loops, Bubbles, Spiker and the Tunnelbots to the drilling miniboss. Its defeat drops the end sign, which can reveal a hidden monitor; after the results the act switch subtracts (`$2E00`, `$600`) from every world position and loads Act 2 under its title card.
- **Act 2** adds Mantis and the pulleys, the three quakes (each locks the screen while a drilling Robotnik bursts through), the chunk rewrites they trigger, and the rising background floor. The end boss's floor hit collapses the arena; Tails carries Sonic through the second phase, and the flying capsule's button ends the act under a fade.

**Engine and tools.** The zone contract, the engine opt-ins this zone turns on and the game-wide systems are engine code, documented in [engine/README.md](../../engine/README.md); building, observing and gating are in [tools/README.md](../../tools/README.md).

## Kinds

`objects/registry.py` maps every placed id (the Sonic 3 & Knuckles placements, ids from `Object pointers - SK Set 1.asm`) to a kind; an unknown id throws (no `unsupported` rows), and act 2's `Obj_MGZEndBossKnux`, Knuckles' end boss, gets no row.

| id | kind | family (file) | acts |
| --- | --- | --- | --- |
| 0 | `ring` (a stray layout `Obj_Ring`) | engine | 2 |
| 1 | `monitor` | engine | 1, 2 |
| 2 | `path` | engine | 1, 2 |
| 7 | `spring` | engine | 1, 2 |
| 8 | `spikes` | engine | 1, 2 |
| 13 | `breakable-wall` | gates | 1, 2 |
| 15 | `bridge` | gates | 1, 2 |
| 40 | `invisible-block` | engine | 1, 2 |
| 47 | `still-sprite` | platforms | 1, 2 |
| 52 | `checkpoint` | engine | 1, 2 |
| 79 | `mud` | platforms | 1, 2 |
| 80 | `twisting-loop` | carriers | 1, 2 |
| 81 | `platform` | platforms | 1, 2 |
| 82 | `smashing-pillar` | platforms | 1, 2 |
| 83 | `swinging-platform` | platforms | 1, 2 |
| 85 | `head-trigger` | gates | 1, 2 |
| 86 | `spike-platform` | platforms | 1, 2 |
| 87 | `trigger-platform` | gates | 1, 2 |
| 88 | `spike-ball` | platforms | 1, 2 |
| 89 | `dash-trigger` | gates | 1, 2 |
| 90 | `pulley` | carriers | 2 |
| 91 | `top` | carriers | 1, 2 |
| 92 | `top-launcher` | carriers | 1, 2 |
| 107 | `hurt-v` | engine | 1, 2 |
| 128 | `monitor`, hidden (`range` 1) | story | 1 |
| 133 | `special-ring` (giant ring) | engine (`engine/objects/giant_ring.py`) | 1, 2 |
| 155 | `bubbles` | badniks | 1, 2 |
| 156 | `spiker` | badniks | 1, 2 |
| 157 | `mantis` | badniks | 2 |
| 158 | `tunnelbot` | badniks | 1 |
| 159 | `mgz-miniboss` | boss | 1 |
| 162 | none: `Obj_MGZEndBossKnux` gets no row | - | 2 |

A hidden monitor starts and reloads with `active 0, visible 0` (story's `homeResets`), so it is neither a target nor a solid until the landed sign reveals it.

## View mapping

The original screen is 320×224; the view is 640×360. Two rules carry every camera-relative number across:

- **Positions relative to the original camera use the centre transform**: the original screen's centre sits on the view's centre (`engine/core/animate.py` `cx`, `cy`: native camera left/top plus (`$A0`, `$70`), y flipped). Activation boxes, arena bounds, `Player_LevelBound`'s screen edges (`engine/game.py` `bound_left`/`bound_right`, beside `camera_reset`; bosses/miniboss.py keeps its own), the miniboss's dive and rock x, the end sign's landing line, the zoom pass's start and the capsule's sweep all go through it.
- **Checks on the original camera read the native camera** ([engine/README.md](../../engine/README.md#native-camera)), the drawn camera less its lead, fall lead and look: the miniboss's activation box and arena ratchet, the quakes' locks and hold, the BG move's min X and the end boss's arena (whose unlock braking's unwinding lead used to trip).
- **Off-screen thresholds use our view's edges plus the original margin**: a spawn the original places just off its screen starts that far off ours (the end sign and the miniboss's rocks `$20` above our view's top, the flying capsule `$40` above it, Tails' anchor 32 px under its bottom), and a test for "off screen" waits until the object is past our view's edge plus the original's margin (the end boss's exit and re-entry spots, the drill's rock burst).

The backgrounds follow the same rule (world/world.py `NATIVE`): a band's plane x at the view's left is its native scroll from the native camera x (`camera_x - 160`) plus `160 - halfWidth`, and the plane row at the view's top is the native background y `+ 112 - 180`; bands keep their native speeds. Act 2's parallax modes (0 and `$C`) instead put the native screen's bottom row on the view's bottom (plane row at the view's top = native background y `+ 224 - 360`): the plane's rows below what the 224-line screen shows are blank or hold mode 8's floor, and centred they showed through the foreground's open pits (chunk site 1's) as black and a floating ground strip. Mode 8 keeps the centre rule, since its floor is solid ground at world positions; its static rows draw column 1 where the plane's column 0 falls (`piece_row`), since column 0's rows from `$280` down are blank: the 320 px screen never shows them in mode 8, but the wider view reaches 160 px further left and showed them as a black box under the stone.

## Engine opt-ins

Marble Garden turns on the engine opt-ins that Hydrocity leaves off: the vertical wrap (`wrap`, `s3k_wrap_tick`, the per-act kill line and `wrap_rows`), the head triggers as homing targets (`targetKinds`), turned object draws (`draw.turned`) and the top rider's hurt guard (`hurtGuard`). Like Hydrocity and Angel Island it sets `animals` (objects/registry.py). [engine/README.md](../../engine/README.md#engine-opt-ins) lists each with its engine site and effect, beside the S3K helpers in `engine/core/animate.py`.

## Row layout (frozen)

Each placement is followed by its children (`childRows`); the children start at their parent's place and share its window reach.

| parent | children (in order) |
| --- | --- |
| `swinging-platform` | `swing-anchor` (subtype 0, hidden when the placement is Y-flipped), 4 `swing-link` (subtype k, radius 16k) |
| `spike-ball` | `spike-anchor` (frame 1 edge-on, 2 for the subtype ≠ 0 ball), 4 `spike-link` |
| `top-launcher` | 1 `top` (subtype 1, held) |
| `spiker` | 2 `spiker-launcher` (subtype 0 left and X-flipped, 1 right; neither is an enemy) |
| `mantis` | 1 `mantis-claw` |
| `pulley` | 7 `pulley-rope` (subtype 0-6), 1 `pulley-handle` |

| rows | act 1 | act 2 |
| --- | --- | --- |
| placements with a row | 455 | 341 |
| children | 406 | 251 |
| rings | 506 | 352 |
| pools | 16 projectiles, 32 scattered rings, 32 `mgz-piece`, 16 engine `animal` | (shared) |
| tail | - | 39 |

In the combined build (2,446 rows): act 1 objects 1-861 (the miniboss is row 861), rings 862-1367, projectiles 1368-1383, scattered rings 1384-1415, `mgz-piece` 1416-1447, `animal` 1448-1463 (the engine's pool, `engine/objects/animals.py`); act 2 objects 1464-2055, rings 2056-2407, tail 2408-2446. Act 2's range starts at the shared pools (1368).

The act 2 tail rows start inactive and hidden (objects/registry.py `homeResets` puts every row from the first tail row on back to `active 0`); a drill part's `parent` is the drill body and a capsule part's the capsule:

| rows | kind |
| --- | --- |
| 2408-2418 | `drill-boss`, `drill-ship`, `drill-arm`, `drill-tip`, 2 `drill-part`, 2 `drill-flame`, 3 `drill-debris` (one group for the three quake Robotniks and the end boss, which never coexist) |
| 2419-2421 | `egg-capsule`, 2 `capsule-propeller` (the Boss FX sprite draws the capsule's button and the falling columns, which have no rows) |
| 2422 | `mgz-tails` |
| 2423-2442 | 20 `collapse-solid` (upper then lower) |
| 2443-2446 | 4 `bg-floor` |

**The pin.** `rows.pin.json`, a private input, holds every row's `kind source` for the build holding both acts. The entry's `compose` reads it (`read_row_pin`) and passes it to `create_objects` (`pin`), which compares the rows with it at every compose of such a build and throws at the first differing row, so a change that adds, drops or moves a row fails the build. Tape descriptions assert rows by number (`obj_standing 102`, `mgz_top 833`, projectile row 1368), so a re-pin is a deliberate step: `uv run --locked --project "$SA3_TOOLKIT" python engine/compose.py --write-pin marble-garden` rewrites the pin, and every tape that names a moved row is re-authored with it.

**`c.z`** (objects/registry.py `setup`): `minibossRow`, `tunnelbotRows`, `hiddenMonitorRows`, `topRows` (row by top slot), `firstPiece`, `pieceCount`, `firstTail`, `drillBossRow`, `drill` (`ship`, `arm`, `tip`, `parts`, `flames`, `debris`), `capsule` (`body`, `propellers`), `tailsRow`, `collapseSolids`, `bgFloorRows`.

**Retained** (the window never reloads them): `tunnelbot`, `mgz-miniboss`, `top`, `top-launcher`, `pulley` and its rope and handle, slab `trigger-platform`s (high nibble 0), every tail row. A top's slot (its `range`, 1-16 in row order over both acts) indexes the per-top lists.

**Reach**: a row's window reach widens by its family's `travel`: swinging platforms and spike balls by 80, floating platforms by 128, spike platforms by 80, trigger platforms by 128 (a slab moves 128 px), path swappers by their `range`. Children share their parent's reach.

## Families

objects/registry.py joins the families per descriptor field (`join_families` in `engine/objects/runtime.py`, inside `create_mgz_objects`) in this order: platforms, gates, carriers, badniks, boss, story, boss2; the descriptor takes the joined `sets`, `reach` and `motionGate('mgz_motion_kinds')`. The module slots come from objects/machinery.py, bosses/miniboss.py, events/story.py and bosses/end_boss.py, and game.py merges the game fragments of bosses/miniboss.py, events/story.py and bosses/end_boss.py in that order.

| file | kinds | procedures | cross-family interfaces |
| --- | --- | --- | --- |
| `objects/platforms.py` | `still-sprite`, `mud`, `platform`, `smashing-pillar`, `swinging-platform` (+ anchor, links), `spike-platform`, `spike-ball` (+ anchor, links) | none (fragments: `machineryMotion`; the piece pool's flight in `afterWindow`) | exports `spawn_piece`; declares `mgz_piece_slot`, `mgz_piece_next`, `mgz_piece_live`; the mud reads `mgz_top` and writes it 0 |
| `objects/gates.py` | `breakable-wall`, `bridge`, `head-trigger`, `trigger-platform`, `dash-trigger` | none | declares `mgz_triggers`, exports `set_trigger`, `clear_triggers`, `break_wall` and `break_floor` (`objects/machinery.py`'s rider solids break a frame 2 wall and a `$2x` floor with them); writes `s3k_shake_hold`, and clears it when a slab or pillar finishes; calls `spawn_piece` |
| `objects/carriers.py` | `twisting-loop`, `pulley` (+ rope, handle), `top`, `top-launcher` (+ its top) | none (calls `mgz_top_tick` after the window) | captures write `mgz_pulley`, `mgz_top`, `mgz_twist`; uses `objects/machinery.py` `top_put`; `poses` for the hang and twirl (a top rider runs in Sonic's own poses) |
| `objects/machinery.py` | (module) | `s3k_machinery_reset`, `s3k_machinery_controlled`, `s3k_controlled_tick`, `mgz_top_tick` | declares the carrier scalars, the per-top lists, `mgz_top_row` and `mgz_rails`; exports `rider_hurt_guard` and `top_put`; calls `objects/gates.py` `break_wall` and `break_floor` (built with `objects/registry.py`'s `of_zone` context, for the catalog's piece tables) |
| `objects/badniks.py` | `bubbles`, `tunnelbot`, `spiker` (+ 2 shooters), `mantis` (+ claw) | none | the Tunnelbot sets `mgz_triggers` item 9 and shakes through `bosses/drill.py`'s `shake_step` (`s3k_shake_hold`, rocks into the pool) |
| `bosses/miniboss.py` | `mgz-miniboss` | `s3k_boss_reset`, `mgz_boss_motion`, `mgz_boss_contacts`; game: `mgz_boss_arena_tick` | declares the `obj_boss_*` vocabulary; exports `swing_setup` and `swing_tick` (`objects/badniks.py` uses them), and takes `spin`, `drill_frame`, `drill_ceiling`, `shake_step` and `drill_touch` from `bosses/drill.py`, `random_step` from `engine/core/animate.py` and `boss_hit` from `engine/player/physics.py`; marks spires through `mgz_piece_slot` and reads `mgz_piece_live` |
| `bosses/drill.py` | (the drill body) | none | exports the drill body's steps: `spin`, `drill_frame` (the frame step), `drill_ceiling` (`ceiling_hit` with radius 40), `debris`, `shake_step`, `drill_touch` and `turned`; `bosses/miniboss.py` and `objects/badniks.py` take the steps, `objects/registry.py` takes `turned` |
| `events/story.py` | the hidden `monitor` (128), the `bg-floor` tail rows | `mgz_signpost_spawn`, `mgz_act_switch_objects`; `mgz_events_reset`, `mgz_quake_step`, `mgz_bg_floor_tick`; game: `mgz_events_tick`, `mgz_act_switch` | declares `mgz_quake_shake`; uses `engine/game.py`'s `bound_left`, `bound_right`, `level_bound`, `act_bounds`; writes `mgz_drill_request` (clearing `mgz_drill_done`), `mgz2_bg_mode` (0, 8, `$C`), `mgz2_bg_offset`, `mgz2_bg_drift_stop`, `mgz2_chunk_art` and the shake; reads `mgz_drill_done` and `mgz_collapse` |
| `bosses/end_boss.py` | the drill, capsule, Tails and collapse tail rows | `mgz_boss2_reset`, `mgz_boss2_respawn`, `mgz_boss2_motion`, `mgz_drill_motion`, `mgz_collapse_tick`, `mgz_boss2_player_tick`, `mgz_boss2_contacts`; game: `mgz_boss2_arena_tick` | declares `mgz_drill_request`, `mgz_drill_done`, `mgz_collapse`; writes `mgz2_bg_mode` 16, `mgz2_bg_fly_x`, the shake and `kill_y`; uses `engine/game.py`'s bounds and `engine/player/physics.py`'s `boss_hit` |
| `events/story_sprites.py` | (act 2 story sprites) | none | reads `bosses/end_boss.py`'s `mgz_tails*`, `mgz_zoom*`, `mgz_collapse`, `mgz_collapse_offset`, `mgz_capsule*`, `mgz_button_y` |
| `world/world.py` | (terrain and background sprites) | `mgz_shake_tick`'s body (`shake_tick`, pushed by `game.py`) | declares `mgz_anim_ticks` and `mgz_seam_chunks`; reads the shake, `mgz2_bg_*`, `mgz2_chunk_art` and `bosses/end_boss.py`'s `mgz_fade` |

## Procedures (push order)

Objects factory (zone procedures in bold):

`obj_rows_fill`, **`s3k_machinery_reset`, `s3k_machinery_controlled`, `s3k_controlled_tick`, `mgz_top_tick`** (objects/machinery.py), `s3k_player_pose_update`, `s3k_object_home`, `objects_reset`, `s3k_scattered_ring_reset`, `s3k_scatter_rings`, `s3k_scattered_ring_motion`, `s3k_object_delta`, `s3k_shield_object_motion`, `s3k_spawn_projectile`, `s3k_spawn_effect`, **`mgz_signpost_spawn`, `mgz_act_switch_objects`** (events/story.py), `s3k_enemy_motion`, `s3k_machinery_motion`, **`s3k_boss_reset`, `mgz_boss_motion`, `mgz_boss_contacts`** (bosses/miniboss.py), `s3k_object_respawn_sync`, `s3k_object_row`, `objects_motion`, `s3k_directional_face`, `s3k_directional_sweep`, `s3k_directional_solid`, `s3k_platform_contact`, **`mgz_events_reset`, `mgz_quake_step`, `mgz_bg_floor_tick`** (events/story.py), `s3k_target_los`, `choose_target`, **`mgz_boss2_reset`, `mgz_boss2_respawn`, `mgz_boss2_motion`, `mgz_drill_motion`, `mgz_collapse_tick`, `mgz_boss2_player_tick`, `mgz_boss2_contacts`** (bosses/end_boss.py), `s3k_object_defeat`, `s3k_path_reset`, `s3k_path_contact`, `s3k_path_tick`, `s3k_machinery_contact`, `object_contacts`.

Game factory: `camera_limits`, `camera_reset`, `camera_tick`, `s3k_water_tick`, **`mgz_boss_arena_tick`, `mgz_events_tick`, `mgz_boss2_arena_tick`, `mgz_shake_tick`**, `s3k_look_tick`, `s3k_load_act`, `s3k_wrap_tick` (engine, builds holding act 1), `begin_stage`, `stage_clear`, `s3k_act_clear`, `s3k_results_start`, **`mgz_act_switch`**, `s3k_transition_tick`, `s3k_transition_player`, `s3k_cam_ease_tick`, `clock_tick`.

Call sites:

- `afterWindow`: the piece pool's flight (platforms, while `mgz_piece_live > 0`), `mgz_top_tick` (carriers), `mgz_boss_motion` (act 1), then `mgz_boss2_motion`, `mgz_drill_motion`, `mgz_collapse_tick` (act 2).
- `afterContactsP2` checks the miniboss and the ground fight for the partner. The airborne carry remains scripted.
- `afterContacts`: `mgz_boss_contacts` (act 1), `mgz_boss2_contacts` (act 2).
- `resetTail` (`objects_reset`: `begin_stage` and the act switch): gates' `clear_triggers`, `mgz_events_reset`, `mgz_boss2_reset` (builds holding act 2).
- `respawnHead`: badniks send a Tunnelbot still at work back to its home bob (act 1); a finished one stays gone.
- `respawnTail`: carriers home every top and the launcher holding it; `mgz_events_reset`, and in act 1 the end sign and its stub leave their slots and the hidden monitors go home hidden (the engine's `hidden_monitors` `reset`, `engine/objects/end_sign.py`); `mgz_boss2_respawn` (act 2).
- `playTail`: `mgz_boss_arena_tick` (act 1), `mgz_events_tick` (act 2 ticks only), `mgz_boss2_arena_tick` (act 2).
- `cameraLock`: the miniboss arena's clamp (act 1); `cameraTick` ends with `mgz_shake_tick`.
- `bossPlayerTick`: `mgz_boss2_player_tick` (act 2), run in place of Sonic's physics while `obj_boss_controlled`.
- `actClear`: act 1 fades the music and waits for the sign; act 2 starts the results. The miniboss's defeat and the opened capsule call `s3k_act_clear`.
- The sign's `falling` and `landed` hooks are the engine's `hidden_monitors` (`engine/objects/end_sign.py`, `window_gate=False`: the three monitors sit inside the object window whenever the sign lands).
- `transitionSign` (the engine's, `engine/objects/end_sign.py`): `mgz_signpost_spawn` 120 ticks after act 1's clear and `music_start` a tick later; the results start once the sign shows its face (`s3k_transition_sign` 3).
- `resultsDone`: `mgz_act_switch` after act 1's results in a both-act build, otherwise the clear panel.
- `transitionTail`: under act 2's title card Sonic is held in the source's shifted arena, x 16 to 296 (`level_bound` at the shifted Camera_min_X and max_X of 0, not the held view's camera); after 120 ticks `s3k_cam_ease` eases the bounds out to act 2's.
- `loadExtra`: `mgz_anim_ticks` restarts with the stage clock.

Builds holding one act keep fewer procedures: `mgz_quake_step`, `mgz_bg_floor_tick`, the `mgz_boss2_*` procedures, `mgz_drill_motion`, `mgz_collapse_tick` and `mgz_boss2_arena_tick` exist only with act 2; `mgz_signpost_spawn`, `mgz_boss_arena_tick` and `s3k_wrap_tick` only with act 1; `mgz_act_switch` and `mgz_act_switch_objects` only with both. An act 2 build keeps `mgz_boss_motion` and `mgz_boss_contacts` as one-statement shells, an act 1 build keeps `mgz_events_tick` as one, and its `mgz_events_reset` only clears the shake. A family that needs a helper procedure appends it to its own file's procedure list after the procedures named here.

## Interfaces

| name | kind | declared in | written by | read by |
| --- | --- | --- | --- | --- |
| `mgz_triggers` | list, 16 items (item k+1 is trigger k) | gates.py | gates through `set_trigger` (dash triggers hold theirs while the wheel spins, head triggers set theirs for good), badniks (the Tunnelbot sets item 9); cleared by gates' `resetTail` at every `objects_reset` (`begin_stage`, the act switch), kept on a respawn | gates (trigger platforms; a set head trigger is a destroyed one) |
| `mgz_top` | scalar: the ridden top's row (0 none) | objects/machinery.py | carriers (the mount), machinery (the jump-off, a hit in `select`, the reset), platforms (the mud sets 0 when the top's base meets its surface) | machinery (`mgz_top_tick` drops a ridden top whose rider let go), platforms (the mud), carriers (captures), `rider_hurt_guard` |
| `mgz_top_side`, `mgz_top_ceiling` | scalars: the solid row whose side the rider and top column crossed, an underside hit | objects/machinery.py | machinery `_rider_solids` (in `s3k_controlled_tick`); cleared by `select` every tick, and by a frame 2 `breakable-wall` that breaks on the side contact (`loc_2172E` clears bit 6) | machinery `_rider_solids` (a side stops the top; an underside stops the climb) |
| `mgz_pulley`, `mgz_twist` | scalars: the hanging handle row (pulley row + 8), the riding loop row | objects/machinery.py | carriers (captures), machinery (releases) | carriers (the pulley's extension, poses), machinery |
| `mgz_top_gvel`, `mgz_top_angle`, `mgz_top_launched`, `mgz_top_rail`, `mgz_top_rail_phase`, `mgz_top_rail_t`, `mgz_top_spin` | lists by top slot | objects/machinery.py | machinery; carriers' `homeResets` (through `top_put`) | machinery |
| `spawn_piece` with `mgz_piece_slot`, `mgz_piece_next`, `mgz_piece_live` | function and scalars: throw one `mgz-piece` from the 32-row ring; the filled row, the ring's cursor, the ticks a piece may still fly | platforms.py | callers: gates (walls, bridges, floors), bosses/drill.py `debris` (the miniboss's and Tunnelbot's rocks and spires) and the miniboss's defeat pieces, boss2 (the drill's rocks) | platforms (the flight); bosses/miniboss.py (marks a spire `state 1` through `mgz_piece_slot`; `_spire_touch` runs only while `mgz_piece_live > 0`) |
| `s3k_shake_hold` | scalar: a per-tick continuous shake request | objects/registry.py (engine/world/shake.py `shake_scalars`) | 1 each tick from gates (moving slabs and pillars), bosses/drill.py `shake_step` (the miniboss, the Tunnelbot), story (the quake's shake), boss2 (falling columns); 0 from `mgz_shake_tick` after reading it, gates (a finished slab or pillar), story (chunk site 1's end), boss2 (the columns settled), `mgz_events_reset` | engine/world/shake.py `shake_tick` |
| `s3k_shake_timed` | scalar: a timed shake's count | objects/registry.py (engine/world/shake.py `shake_scalars`) | boss2 (20 at the floor hit), story (14 at the rising floor's end); counted down by `mgz_shake_tick`; zeroed by `mgz_events_reset` | engine/world/shake.py `shake_tick` |
| `s3k_shake_mute` | scalar: mutes `sfx_rumble_2` | objects/registry.py (engine/world/shake.py `shake_scalars`) | boss2 (1 at the floor hit); zeroed by `mgz_events_reset` | engine/world/shake.py `shake_tick` |
| `s3k_shake_offset` | scalar: the applied offset | objects/registry.py (engine/world/shake.py `shake_scalars`) | `mgz_shake_tick` only; `mgz_events_reset` zeroes it | engine/world/shake.py `view_shake` (`camera_y -= s3k_shake_offset` on the drawn camera only, unless `opt_shake` is off; `view_restore` takes it back), the background sprites (`s3k_shake_offset * opt_shake`) |
| `mgz_quake_shake` | scalar: the quake's continuous shake | events/story.py (act 2 builds) | story (set by a quake lock; cleared by chunk site 1's end and the rising floor's end), `mgz_events_reset` | story (holds `s3k_shake_hold` each tick while set) |
| `mgz_drill_request` (1-3), `mgz_drill_done` | scalars | bosses/end_boss.py (act 2 builds) | story's `lock(k)` sets the request and clears done; boss2 clears done when the drill comes out, and sets done 1 and the request 0 once the Robotnik leaves; `mgz_boss2_reset` zeroes both | boss2 (a request while no drill is out starts one), story (done 1 releases the lock) |
| `mgz_collapse` | scalar: 0 idle, 1 timed shake, 2 falling, 3 fallen with the background flying | bosses/end_boss.py | boss2 | story (`calm`: the quake, chunk and background phases wait while it is nonzero), story-sprites (the columns while 2) |
| `mgz2_bg_mode` | scalar: 0 normal, 8 rising floor, `$C` frozen after the rise, 16 the end boss's fly-by | objects/registry.py (act 2 builds) | story (0, 8, `$C`; `mgz_events_reset` zeroes it, then re-derives 8 or `$C` from Sonic's place), boss2 (16 once the columns settle) | world (8: floor-tracking y and static x; `$C` and 16: y less `$500`, since the fly-by keeps the arena's `$C` background y and moves only its x source; 0: the normal formula), story's events (16 matches no trigger) |
| `mgz2_bg_offset`, `mgz2_bg_drift_stop`, `mgz2_bg_fly_x` | scalars: the floor's rise (px), the cloud drift stop, the fly-by's x (0 off) | objects/registry.py (act 2 builds) | story (the offset and the drift stop), boss2 (`fly_x` from `camera_x`, plus `mgz2_bg_fly_v` each tick); all zeroed by `mgz_events_reset` | world (a display-rate build blends `fly_x` through game.py's `blend` and, with smooth motion on, keeps the fly-by bands' fraction instead of flooring it); story's `mgz_bg_floor_tick` (the offset) |
| `mgz2_chunk_art` | list: act 2 chunk id -> art group (identity at load) | objects/registry.py (act 2 builds) | story (`mgz_quake_step` points the quake's chunks at its images; resets restore identity) | world (the act 2 terrain cell) |
| `mgz_anim_ticks` | scalar: the terrain animation clock | world/world.py | `mgz_shake_tick` (advances unless `obj_boss_started`), story's `loadExtra` (0 at each act load) | the terrain passes' patch clock |
| `obj_boss_*` | scalars | bosses/miniboss.py | bosses/miniboss.py (the miniboss), boss2 (the drills and the end boss; `obj_boss_controlled` for Tails' hold); `objects_reset` clears `obj_boss_started` and `obj_boss_defeated` | the engine (physics, game, audio, the HUD clock), world |
| `bound_left`, `bound_right`, `level_bound`, `act_bounds` | bound helpers | `engine/game.py`, beside `camera_reset` | | story, boss2 |
| `mgz_signpost_spawn` | procedure | events/story.py | | the act clear (`transitionSign`) |

`objects/machinery.py` also declares the default carrier's vocabulary (`obj_controlled`, `obj_tunnel*`), and `bosses/miniboss.py` the `obj_boss_*` vocabulary the engine reads.

**Resets.** Each piece of state has one owner:

- `objects_reset` homes every row of the live act, clears the engine's `obj_boss_*` flags, runs `s3k_boss_reset`, then `resetTail`.
- `mgz_events_reset` owns the shake (hold, timed, mute), the quake chunks' words and art, the quake, chunk and floor state, the `mgz2_bg_*` scalars, the `bg-floor` rows and the act 2 camera bounds an event moved; it then runs `MGZ2_BackgroundInit` on Sonic's place.
- `mgz_boss2_reset` owns the drill group and its handshake, the arena state, the collapse (layout cells, written back as numbers only once the collapse cleared them, `kill_y`, offsets, `mgz2_bg_fly_v`, solids), Tails, the capsule, the zoom and the fade. `mgz_boss2_respawn` also gives back the act's camera bounds once the arena locked them, restores the level music a drill took, and clears `obj_boss_defeated` and `obj_boss_controlled`. `stageStart` (bosses/end_boss.py `boss2_game`) clears `mgz_boss2_kill_lifted` at every stage start, right after the load set the act's kill line, so a lift left by a run that ended without a reset (the clear panel, a game over, the pause's QUIT) cannot put act 2's line into an act 1 start.
- `s3k_boss_reset` (act 1) reloads the miniboss at home with full hp, clears `obj_boss_defeated` and frees its camera on every respawn, after its defeat too, as the original's level restart reloads it (`Level`, `loc_1B6CA`); with the act clear dropped by the respawn (engine `s3k_transition_clear`), the act ends at its next defeat.
- The act switch itself clears only `s3k_boss_camera_lock`; its `objects_reset` (in `mgz_act_switch_objects`) does the rest, and leaves Sonic's shield and invincibility to the engine, which clears them only in `begin_stage`.

## Draw policy

- `drawAlias`: anchors and links draw their parent kind's art, `spiker-launcher` the spiker's, `mantis-claw` the mantis's, the pulley rows the pulley's; `tunnelbot` draws `mgz-miniboss` (it blinks through `visible` when hit; it never shares a screen with the miniboss, whose flash it would otherwise take); the drill rows draw `h2-mgz-end-boss` (`drill-ship` draws `h2-robotnik-ship`); the capsule rows draw `h2-egg-capsule`, but only the propellers draw through their rows: the body and button rows stay `visible 0` and the Boss FX sprite draws them.
- `invisible`: `mud`, `twisting-loop`, `mgz-tails` (drawn by its story sprite), `collapse-solid`, `bg-floor`.
- `stateKinds` (effect and projectile states, all act 1 art, so a state keeps one sheet in both acts): 0 `explosion` (the default shot), 1 the spiker's shot (it hurts through the engine's `state < 2`), 2 the head trigger's arrow (frame 0; it hurts through `damageKinds`), 6 the head trigger's eyes and sparkle, 10 `signpost`, 11 `signpost-stub`; 3-5 are the engine's. `effectArt` (`head-trigger`, `signpost`, `signpost-stub`) carries those state kinds in an act 2 build without act 1's rows.
- `flashName`/`flashRows`: `mgz-miniboss` swaps to its `boss-flash` palette art off `minibossRow`'s cooldown, `h2-mgz-end-boss` to its `-flash` frames off `drillBossRow`'s.
- `turned` (bosses/drill.py): the miniboss art has no flipped frames, so a row on its sheet with `flip_y -1` (drills down, r`$C` to r`$12`) draws turned 180°, which the left-right symmetric body reads as a y flip; a `mgz-piece` pool row with `flip_y -1` (bosses/miniboss.py `defeat_pieces` of the upside-down miniboss, through `spawn_piece`'s `flip_y`) turns the same way ([Adaptations](#adaptations)).
- Animals (`engine/objects/animals.py`, objects/registry.py `animals`): MGZ's `byte_2C7BA` pair, type 5 with `PLC_Animals_MGZ`'s Blue Flicky and type 1 with its Chicken (both hop, `loc_2CA7C`), drawn as animal states 12 and 13 and the score as 14; `drawPasses` draws the animals in pass 1 (`boss_bubble_rear_render`, behind every object, Obj_Animal's `$300`) and the score in pass 2 (`boss_bubble_front_render`, after the player group and high terrain, Obj_EnemyScore's `$80` with high art); the head triggers draw in pass 2 too (below), and every other row in pass 0.
- Head triggers (objects/registry.py `_front`, the `obj_front` column) and their eyes and hit sparkle (effect state 6) draw in pass 2 too: `Obj_MGZHeadTrigger`'s face and eyes (`$280`) and the sparkle (`loc_34432`, `$200`) carry the art's high bit, so the source shows them over the high-plane pillars they sit in, where pass 0 hid them. Their words put them behind Sonic in the sprite list, which this one front pass cannot place, so they draw over him, as Angel Island's high pass does over a low-priority Sonic. The arrow (`loc_3447C`, `drawing_mask`: low `$300`) stays in pass 0. The drilling Robotnik's ceiling debris (`$100`, high) shares the `mgz-piece` pool with low pieces and stays in pass 0.
- Object art rules: a pool row and every state draw from one sheet in both acts, so all pool and state art is in the act 1 catalog section; only act-2-only rows (the tail) use `h2-` art.

## Audio

`world/audio.py`: `effectNames` is `ENGINE_EFFECTS` (which includes the giant ring's `sfx_big_ring`, played with the zone's own `big-ring` rip) plus the zone cues `sfx_collapse`, `sfx_crash`, `sfx_boss_zoom`, `sfx_boss_hit_floor`, `sfx_boss_hit`, `sfx_rumble_2`, `sfx_big_rumble`, `sfx_pulley_grab`, `sfx_small_bumpers`, `sfx_level_projectile`, `sfx_spike_balls`, `sfx_chain_tick`, `sfx_ground_slide`, `sfx_signpost`, `sfx_boss_explosion`, `sfx_flying`, `sfx_grab` (the top's jump and skid, the spiker's shot and cap, the capsule's switch, the results register, the hidden monitor's pop and act 2's moving spike are engine cues). `actEffects` names the cues only one act sends: act 1's sign and ground slide, and act 2's pulley grab, zoom, floor hit, big rumble, flying, grab and spike move.

The act tracks are `marble-garden-act1` and `marble-garden-act2`. The music sprite's main track is act 1's in a build holding it; `bossTrack` and `bossMusicStart` are the engine's `BOSS_MUSIC` (`engine/presentation/audio.py`, shared with Hydrocity): `bossTrack` is `miniboss` (act 1 builds), and `streamedTracks` holds `act-complete`, `miniboss` (act 1), `marble-garden-act2`, `end-boss-intro` and `end-boss` (act 2). `bossMusicStart` plays the miniboss loop in act 1 and, in act 2, `end-boss` after its intro (`intros`) for every quake Robotnik and the end boss. The miniboss's arena fades the act track and starts `miniboss` 91 ticks later (`sonic3k.asm`'s 90-frame `Obj_Song_Fade_Transition`; `song_fade` in `engine/objects/end_sign.py`), and each drill's `Obj_Wait` of 2 s starts `end-boss` 121 ticks after its fade (the drill comes out after the routine table, so the wait counts from the next tick). The engine (`create_audio`) throws when a held act's track is missing from the sound catalog or from the music sprite, so an act can never play silence. The engine adds the 1-Up, Game Over and Chaos Emerald jingles from `assets/engine-catalog.json` to the music sprite, which holds the one 1-Up record.

Both TurboWarp archives are tier `max` (`tools/core/tiers.mjs`), so every music sound ships as its intake WAV (the lock-on ROM render, cut where the driver loops it), dual-mono ones as lossless mono WAVs, each carried as lossless FLAC labelled MP3 as in every TurboWarp archive ([tools/README.md](../../tools/README.md#build-outputs)); act 1's loop, `assets/sounds/marble-garden-act1.wav` (a private input), keeps its rate and `sampleCount`. A site-tier archive of this zone would encode act 1 as 160 kbps MP3, since its WAV exceeds scratch.mit.edu's 10 MiB asset cap. The tapes never restart the track at its loop point, so the loop seam is checked by ear.

## Presentation

- `objectPoses` is `hang`, `carried`, `twirl`; `create_mgz_presentation` throws when the merged polish catalog lacks one. `load_catalog` (index.py) reads `polish-assets.json` and appends its Sonic art and animations to `assets/player-catalog.json`'s without touching the shared file; it throws when the zone catalog redefines a player animation or costume. The pose branches are the engine's `object_pose_branch` (foot on the anchor, body offset by the pose's facing).
- `events/story_sprites.py` adds two sprites to act 2 builds, both stamping into the pen layer (no clones):
  - "Marble Garden Tails" on `particles_render` (the player group's pass after Sonic): `tailsRise` while arriving, `tailsFly` while carrying, `tailsHover` when let go, at the Tails row and mirrored by its `flip`. The row is hidden from the draw list, so a display-rate build names it in the blend (`bosses/end_boss.py` `blend`'s `rows`, [the display-rate blend](../../engine/README.md#profiles-and-tiers)) and Tails is drawn between ticks with the Sonic he carries.
  - "Marble Garden Boss FX": on `zone_back_render` (between the background and the terrain) the zoom pass's scaled end boss; on `zone_mid_render` (after the low terrain) the ten falling collapse columns while `mgz_collapse` is 2; on `zone_front_render` (after the objects) the flying capsule's body (frame 0, or 1 once open) and button (frame 5), turned 180°.
- The menu shots (`assets/menu/act1.png`, `act2.png`, private inputs) are 640×328 in-game frames of the TurboWarp build with Sonic in them, as Hydrocity's and Angel Island's: paused with the HUD and menus hidden, the camera set to whole pixels, the view drawn at 640×360 and its top 32 rows (the HUD's band) cropped. The intake does not render them, and the catalog has no `menuShots`.
- Terrain media (intake/intake_world.py `prepare_terrain`, world/world.py's hooks to `engine/world/terrain.py` `terrain_acts`, which builds `terrain_passes` for each held act on one sprite per pass, the acts' art merged by image): each chunk pass is cut into 32 px cells, the catalog's `cellTable` (dry only, since Marble Garden has no water), each cell a static image or one image per frame of the `AniPLC_MGZ` bank that animates it, each of the two banks on its own timeline from the catalog. A pass visits only its view row's occupied runs and stamps each cell's costume, or its animation's frame for `mgz_anim_ticks`, from the lists `cell_tables` and `cell_runs` write (`mgz_terrain_low_slot`, `_cell`, `_start`, `_period`, `_frames`, `_run_row` and `_runs`, the same for `mgz_terrain_high_`, and the `mgz2_` sets), and each pass sprite keeps one costume per decoded image (`art_list`). Act 2's quake images get cell slots past the layout's chunk ids, which `mgz2_chunk_art` points the quake's chunks at during a quake. Every PNG costume ships at bitmap resolution 2, since scratch-vm upscales every resolution 1 bitmap 2x at load (16 bytes of texture per source pixel against 4): the terrain passes, both backgrounds, `S3K objects`, `S3K Giant Ring` and the Boss FX draw at size 200 (the zoom through its own `looks_setsizeto`) and Tails at 212.5.

## Game-wide systems

Lives, the death sequence, GAME OVER and TIME OVER, extra lives and chain points, giant rings and emeralds, the hand-off code, key layouts, the gamepad and saved options, and speed shoes are engine code (`engine/session/progress.py`, `engine/objects/giant_ring.py`, `engine/session/input.py` and sites in the other engine modules), documented with their S3K sources and adaptations in [engine/README.md](../../engine/README.md#game-wide-systems). Marble Garden turns on no opt-in for them; it takes part through its data:

- **Eleven giant rings** (`special-ring`, id 133), all live: act 1 subtypes 0 and 2 to 8, act 2 subtypes 9 to 11. The first one touched gives the zone's emerald, every other one 50 rings. The intake emits their art into the act 1 `objects` section (`giant-ring-0..11`, `giant-ring-flash-0..3`, palette line 1, whose ring colours match Hydrocity's), and the engine moves it onto `S3K Giant Ring`, so none of it is on the objects sprite (the collapse columns are on the Boss FX sprite only). Act 1's ring rows form, take touches and draw through the wrap fold (`c.wdy`), like every other row.
- **Two speed-shoes monitors** (subtype 4), one in each act.
- **Five 1-up monitors** (subtype 1): three in act 1, two in act 2. The hidden monitors (id 128) hold rings and shields.
- **The code's predecessor is Hydrocity.** Marble Garden is `ZONE_ORDER` index 2, so its Enter Code screen accepts the codes Hydrocity's Act 2 clear issues (issuer 1) and rejects any other, with CODE FOR ANOTHER ZONE for a well-formed code of another issuer and INVALID CODE for the rest; an accepted code starts act 1 with the carried lives, emeralds and score. Its own act 2 clear issues the code for the next zone under the results card (CODE FOR CARNIVAL NIGHT). In the multi-zone project Marble Garden is the third zone (`s3k_zone_index` 3, after Angel Island and Hydrocity and before Carnival Night), entered by Hydrocity's geyser exit, a Hydrocity code typed on any of the project's titles, or ZONE SELECT; its sprites carry the `Marble Garden` label and the gate plays its tapes with that preset at tick 1. Its act 2 clear there continues into Carnival Night Act 1 (`zones/multi/tapes/mgz2-clear-into-cnz1.json`).
- **Kills**: the smashing pillar's crush, the mud, 0-ring damage and act 2's kill line all run the engine's death sequence; act 1 has no pit death, since its kill line is off (`-1e9`) and a fall wraps. A dead Sonic still wraps with the camera (`s3k_wrap_tick` runs in the dead branch); the camera holds still with no shake offset, while the terrain animation and the cloud drift keep running (see [Adaptations](#adaptations)). The `deaths_before` gates in the zone's contacts keep meaning "killed this tick".
- **Sounds**: `effectNames` takes `sfx_big_ring` from `ENGINE_EFFECTS` and plays the zone's `big-ring` rip.
- **Shared options**: the archive is TurboWarp-only, so the GAMEPAD row is live and the options persist. It loads and saves the same Local Storage namespace, `msis3`, as Hydrocity's archives, so options saved by either zone's project on one site apply to both.

## Adaptations

Each entry names where the port differs from the original and why.

**World and engine**
- **Taller view** (world/world.py `create_world`): the background planes repeat outward to cover 360 lines: act 1's sky strip upward (copies step 2 px less than its height so its dithered cloud tops stay hidden) and its last grass strip downward; act 2's top cloud strip upward and its last static row downward.
- **Shake** (world/world.py `shake_tick`, game.py `viewShake`): the offset is computed and drawn in the same tick (the original applies it the next frame). It moves only the drawn camera, as the original's `Camera_Y_pos_copy`, so objects and events read the unshaken camera. The `opt_shake` option turns the drawn offset off. While Sonic is dead the offset reads 0 and no rumble plays, as `ShakeScreen_Setup` does for a dead player, and the terrain animation clock and the cloud drift keep running.
- **Stage clock** (objects/platforms.py `machineryMotion`, objects/badniks.py Bubbles): swinging platforms, the edge-on spike ball, smashing pillars, the spike platforms' sweep and Bubbles run off `stage_ticks` rather than from each object's load, so the window can reload a row at home without keeping a phase; all pillars therefore crash in step. The floating platforms read the global oscillators, as the original does.
- **Top rider's look** (objects/machinery.py `_rider_look`): the rider keeps S3K's anim 0 on the top, Sonic's own walk, jog and run poses by his lean (his `ground_vel`), with the walk's slowest step (one frame every 9) when still, and anim `$D` as the brake pose; only the top's routine turns him, so the engine's turn on a press is undone. He counts as grounded while the top is, so the camera follows him as it follows a runner rather than leading on the top's slope steps, and the carried runner takes no footsteps.
- **Top rider hits** (objects/machinery.py `rider_hurt_guard`): the engine's shared `physics_damage` takes `HurtCharacter`'s riding branch through the `hurtGuard` opt-in, and `select` drops the top. A shielded rider keeps his shield, a deliberate departure (as Sonic 3 A.I.R. does): `loc_102A8` tests the shield bit first and clears it at `loc_102DA` before the rider test.

**Platforms and hazards** (objects/platforms.py)
- **Smashing pillar crush** (`smashing-pillar`): the engine's solid boxes never push a standing Sonic down onto the placed `hurt-v` blocks, so the pillar's own motion kills a grounded Sonic once its bottom sinks 8 px into him within `|dx| <= width - 5` (SolidObject's grounded-bottom kill), whatever his invulnerability; the bottom face still hurts first.
- **Pendulum spike ball** (`spike-ball`, subtype ≠ 0): integrated per row from home zeros rather than tabled, since its state repeats only after 6,500 ticks; a reload restarts it as the original's does.
- **Piece pool** (`spawn_piece`): the 32 rows are a ring, so a burst past 32 recycles the oldest piece where the original drops the spawn; a piece also retires once 96 px past the view.

**Gates and triggers** (objects/gates.py)
- **Modern breakers** (`_platform_contact_head`): a subtype 0 wall breaks for a boost, air boost, homing attack, stomp, fire dash, or a roll of at least 4.5 px a tick that is grounded or fire-shielded (Hydrocity's set), in place of S3's rolling push; a frame 2 wall, which S3 breaks only for a top rider's ram (`loc_2172E`; the rider's side contact bursts it on that tick, at the face, without stopping the top, in objects/machinery.py's `_rider_solids`), also breaks for those modern abilities (`engine/objects/kinds.py` `_breakable_wall_breaker`, `roll=False`) but not for the roll; the `$10` wall (Knuckles only) never breaks. A stomp landing breaks a `$2x` top-rider floor.
- **Dash trigger** (`dash-trigger`): spin-charging or boosting stands in for anim 9 (the spin dash); one row draws the body and wheel frames 0-3, not the alternating blur frame 4. Its box is `sub_1DD0E`'s sloped solid (the engine's `faceSlopes`, `byte_25F0E`), so Sonic walks up its curve and is stopped by its steep side.
- **Head trigger** (`head-trigger`): one row draws the face (frame 6) all the time; the eye animation rides an effect slot (state 6, subtype 1), and the sparkle draws off the view on its empty frame; the destroyed look is not drawn. A hit turns Sonic's x, y and ground speeds over, as `Touch_Enemy`'s boss path does (`boss_rebound` in `engine/player/physics.py`, which the bosses and the Tunnelbot share); a homing or requested hit keeps the engine's straight-up rebound.
- **The shake's end** (`trigger-platform`, `end_shake`): a finished slab or pillar clears this tick's shake request, as its `Screen_shake_flag = 0` does; a quake's shake holds through it, since `MGZ2_ScreenEvent` sets the flag again every frame while `Events_fg_0` is set and story holds the request after the objects move. Chunk sites 2 and 3 leave the quake's shake on until the rising floor's crash.
- **Pillars measure from player 1** (`pillars_away`): the load check marks a waiting pillar that is outside the row tick's reach, which is Sonic's; when the sidekick's pass lands a head's third hit, the head's contact hands the check Sonic's position from the swap's record (`player_1_position`: `s3k_p1_player_x/_y`), not Tails'.
- **Collapsing bridges** (`bridge`): `spawn_piece` has no delayed start, so each fragment waits as a still piece and the row throws its falling twin when that one ends; the bridge row stays at home, taking no lander, until its last twin falls.

**Carriers** (objects/carriers.py, objects/machinery.py)
- **Twisting loop runs down** (`machineryContact` `twisting-loop`, `twist`): a loop only takes a Sonic running down its wall, since an upward entry ends at once in the original; the helix radius is 32 + `collision_radius` (s3's 32 + `y_radius`), so his feet keep the pillar face.
- **Raised pulley window** (`machineryContact` `pulley`): the grab window tests Sonic's centre raised by `19 - collision_radius` (8 px), since s3's window is for a centre 19 px over the ground and ours stands 11 px over it; without it the act 2 route's handles cannot be reached. The hang still pins the centre on s3's point.
- **Airborne pulley grab from either direction** (`machineryContact` `pulley`): s3 takes only a player moving toward the wheel's side (`x_vel`, negated for a flipped pulley, below zero), so a jump from the platform under act 2's first handle is refused in the original; here an airborne Sonic inside the 24 px window grabs from either direction, while a grounded one keeps the original's rule (the slide back into the lower handle is unchanged).
- **Per-row pulley cooldown**: the 60-tick regrab cooldown lives in each pulley row's `cooldown`, per object as in the original, so letting go of one pulley never blocks the next.
- **Twirl frame** (`poses`): the engine's generic pose branch animates by ticks, so the twirl's cell (from theta, as `byte_33F6C`) is set by priming `obj_previous_pose` and `obj_player_pose_ticks`.
- **Rails** (`RAILS`, `rail_trigger`, `rail_physics`): they follow `sub_35666` and `sub_35868` (the trigger direction and exit reversal from the flags' high byte, phase 1 to `(x2, y2)`).
- **Respawn** (`respawnTail`): a respawn homes every top and the launcher holding it, as the original's level reload brings them back; otherwise a fallen top and a spent launcher stay gone until the stage resets.
- **Idle tops** (`mgz_top_tick` `idle`): a still, unridden top skips its step and only spins.
- **A giant ring takes the rider** (objects/machinery.py `s3k_machinery_reset`, `select`): the original leaves for the special stage and reloads at the ring; here the ring's hold freezes Sonic in place, so its award drops the carriers (the engine calls `s3k_machinery_reset`): the top falls away, a loop rider gets his low priority back, a pulley takes no grab while the hold lasts, and Sonic falls from the ring when the hold ends ([docs/NOTES.md](docs/NOTES.md#create_mgz_machinery)).

**Badniks and the miniboss** (objects/badniks.py, bosses/miniboss.py)
- **Bubbles tabled** (`_bubbles_period`): a build-time emulation of `Animate_RawMultiDelay`, `Swing_UpAndDown` and the dip finds the motion exactly periodic at 1,020 ticks; one period is read by the stage clock. Homing skips a Bubbles with its spikes out (`is_target`).
- **Routine tables** (bosses/miniboss.py `routine_table`): the miniboss, the quake Robotniks and the end boss run the routine their tick began in, so a routine set in an `Obj_Wait` callback first runs next tick and each wait lasts the source's N + 1 ticks ([docs/NOTES.md](docs/NOTES.md#routine_table)). The Tunnelbot still chains its four states in one tick.
- **Mantis landing**: the hop is straight up, so it lands at its own start (`home_y + 24`, where `ObjHitFloor` meets its flat floor) without a probe, which also reproduces S3's 1 px settle.
- **Miniboss camera** (`boss_game.cameraLock`, `mgz_boss_arena_tick`): the bounds ease 2 px a tick into the arena, where the original snaps a camera above `$E10`.
- **Miniboss rocks and spires** (`debris`): x by the centre transform, y `$20` above our view's top; `Random_Number` is a deterministic 16-bit LCG (`random_step`), so tapes replay.
- **Miniboss in the taller view**: during the ceiling shake its body sits in the ceiling but inside our view, so it stays visible except during r`$A`'s 64-tick hidden wait; its defeat pieces do not flicker.
- **Miniboss defeat pieces follow the hanging body** (bosses/miniboss.py `defeat_pieces`, bosses/drill.py `turned`): `loc_565B2`'s five pieces (`ChildObjDat_56900`) leave upright even when the body hangs drills down (`flip_y` -1, the dive to the bob, where most kills land), so they appeared right side up on the wrong side of it. A deliberate departure from the source, as Sonic 3 A.I.R.'s `MoveAndFlipWithParent` fix: a turned body mirrors each piece's dy and draws the pieces turned 180° (`spawn_piece`'s `flip_y`), the side pieces swapping frames (they are mirror images) so the turn reads as a y flip; the drill piece, which has no mirror frame, turns with its spiral mirrored as the body's drills do. Their speeds stay the source's.
- **Boss touches** (`boss_rebound`, which the bosses reach through `boss_hit`): an attack negates Sonic's speeds as `Touch_Enemy`'s boss path does, but a homing hit keeps the engine's straight-up rebound; a boss's own touch keeps him curled with his air action spent until he lands, and its killing homing hit from below pops him off the body ([engine/README.md](../../engine/README.md)). The bosses play `sfx_BossHit` on every hit but the killing one, as `sub_5682E` and `MGZ2_SpecialCheckHit` branch to the defeat first.

**Story** (events/story.py)
- **Sign start and landing** (`mgz_signpost_spawn`, `projectileTail` state 10): the sign drops from `$20` above our view's top and lands only `$50` below the original screen's top (`camera_y + $20`, `Obj_EndSignFall`) while falling, which also keeps it out of the arena's ceiling terrain that the taller view starts it in.
- **Hidden monitors**: at a landing the first waiting monitor whose window holds the sign reveals; the others outside their windows go inert at the same landing.
- **Act switch after the results** (`resultsDone`): the source swaps acts while the results tally; here the swap waits for them to finish, as Hydrocity's does.
- **Camera at the switch** (`mgz_act_switch`): the shifted arena's centre lands half a 320 px screen right of act 2's x 0, so the wider view holds at act 2's left edge (x 320), 160 px right of the shifted arena, while the title card shows. Sonic's bound stays the source's arena, so a clear from its left half keeps his place.
- **Seamless swap** (events/story.py `_transition_tail`, world/world.py `_seam`): S3K's swap is invisible because its 320 px screen shows only the first 320 px of act 2, which repeats act 1's arena. Here, once act 1's results lock Sonic, the arena's camera lock gives way to bounds that walk the camera 2 px a tick (80 ticks) right to `halfWidth - $2E00`, where act 2's camera holds after the shift, and in the arena view's rows and one more each side (26 to 31) act 1 draws act 2's chunks from column 92 (x `$2E00`) through its own right edge (`mgz_seam_chunks`), so the switch changes nothing on screen. Before, the view held on the shifted arena showed bare background left of act 2's x 0 and the camera re-centred on Sonic. The seam needs each of its chunks to draw alike in both acts (some later chunks differ), which `_seam` checks.
- **Act 1 rows at the switch** (`mgz_act_switch_objects`): `objects_reset` loads act 2's range; act 1's rows go home when act 1 next loads.
- **Chunk reset** (`_events`, `mgz_chunk` 4): past x `$2A00` both chunks take the `$5C` entry's reset images and draw through `_identity_art` as the level's own chunks, whose art they match block for block; a reset or respawn (`mgz_events_reset`) writes the level's own words back, as the original's level reload does.
- **Rising floor** (`_events`, `mgz_bg_floor_tick`): four `bg-floor` solid rows stand in for `Background_collision_flag` on the catalog's 14 floor boxes (the four nearest Sonic; box b keeps row `(b - 1) mod 4`). The engine's row tick recomputes `dx`/`dy` before its standing carry reads them, so the rise moves `player_y` itself, as `Obj_MGZ2BGMoveSonic` does.
- **Level bound** (`level_bound`): s3 tests the next x and zeroes the speed; here the speed zeroes only when moving outward.
- **A respawn keeps the triggers** (objects/gates.py `mgz_triggers`): a respawn keeps `mgz_triggers`, and with them the destroyed heads, opened slabs and broken walls; only `begin_stage` and the act switch clear them (`resetTail`). The original clears `Level_trigger_array` at every level start, the restart after a death included (`Level`, `loc_60DE`, clears `Tails_CPU_interact` up to `Sprite_table`). The tops, the quakes, the chunks, the background and the end boss do restart on a respawn, as that level restart does.

**End boss** (bosses/end_boss.py, events/story_sprites.py)
- **Robotnik's head** (`_ride`): the one `drill-ship` row draws Robotnik's head (`AniRaw_RobotnikHead`) instead of the ship's rim (frame 9), since the body art already shows the cockpit; it becomes the egg mobile (frame `$A`) when he escapes.
- **Hidden wait** (`_end_boss_descent` R(1)): the taller view would show the waiting boss under its top edge, so the rows stay hidden until the descent.
- **Drill rocks** (`_drill` R(2)): the burst throws its rocks once the body rises past `$40` below our view's bottom (camera + `$120` on the 224-line screen).
- **Pass and entry margins** (R(14), `_reenter`, R(17)): the boss leaves past our view's right edge plus `$40` (not `$3E00`); the re-entry spots keep the source's margins (`ENTRY_MARGIN`, a private table) from our view's edges; after its 256 ticks a pass continues until the body is off screen too, since a 512 px pass does not cross our 640 px view.
- **Collapse** (`mgz_collapse_tick`): every non-empty cell of the cut (both 3×3 blocks and the floor beside them, see Collapse across the wider view) becomes chunk 0 (act 2's empty chunk) at the start, not the upper block at the end, because the column art already covers those rows. The ten columns draw on the Boss FX sprite: the engine admits a row only within 250 px of the camera centre, which would hide a column hanging from its top-left corner until it had fallen 150 px.
- **Collapse across the wider view** (intake/intake_world.py `prepare_collapse`, the catalog's `collapse.cells`): the original's 320 px screen only ever shows the 3×3 block fall, but our wider view centred on the same camera shows the floor on both sides of it, which left floor stubs standing beside the hole while the background flew. A deliberate departure, as Sonic 3 A.I.R. widens its collapse to its screen: the column art is cut out to the chunk edges past the widest view, the floor left of the block falling with column 0 and right of it with column 9, the buckets `MGZ2_FGVScrollArray` already puts it in, and every non-empty chunk cell of the cut clears at the start. No solids are added: the arena's bound keeps Sonic over the block's own.
- **Display-rate blend** (bosses/end_boss.py `boss2_game` `blend`, objects/platforms.py `unblended`): a display-rate build blends what the story sprites draw from beside the camera and Sonic (Tails' hidden row, the capsule's centre and button, the zoom copy's centre, the ten collapse offsets, the fly-by's x), and draws a row unblended on a tick that changes its frame and its position together (the spike ball's trade with its last link, the Mantis's poses) ([docs/NOTES.md](docs/NOTES.md#boss2_game), [docs/NOTES.md](docs/NOTES.md#unblended)).
- **Flying capsule** (`_capsule`, Boss FX `zone_front_render`): the object pass turns over only spikes, springs, the miniboss sheet and turned pool pieces, so the capsule's body and button draw on the Boss FX sprite turned 180°. It starts `$40` above our view's top, so it eases 164 px (96 in the original) toward camera + `$20`.
- **Tails** (`_tails_motion`, `mgz_boss2_player_tick`): the anchor sits 32 px under our view's bottom and holds a falling Sonic, hurt or not; Tails' climb stops 16 px under the view's top; he stays inside the arena's player bounds and, while carrying, at least `$1C` above the anchor, so a carried Sonic stays over it; a carry that sinks onto that line rises again as from the anchor (the source snaps a sunk Tails to the anchor and lifts anew, `loc_16384`). Let go with Sonic on screen, he steers toward a target speed of (Sonic x - Tails x) / 8, clamped to +-6 (pure bang-bang never settles), in place of the source's still hover and its dive once Sonic falls at `$300`. Once Sonic is off screen (past our view's edges by his `$18` px half size) he dives as the source does (`loc_14330`, `loc_14362`: pulls of a quarter of the x gap and 3/8 of the y gap in 1/256 px a tick, no flaps), and once he passes under the anchor while Sonic waits on it he snaps to it and lifts Sonic again (`loc_16384`). Z lets go, and a second Z homes onto the boss.
- **Character modes** (the title's CHARACTER row, TurboWarp archives only; [docs/NOTES.md](docs/NOTES.md#tails_alone)): Sonic alone, Knuckles and Sonic & Tails keep the carry, since `Obj_MGZ2_BossTransition` brings Tails in for every mode but Tails alone (with Sonic & Tails the CPU sidekick is parked while the carrier flies and comes back on a respawn). Tails alone has no carrier: he waits under the anchor, then Tails CPU `$1A`-`$1E` set him flying with auto flaps up to the arena and give him the controls with a flight timer that never runs out; he presses the capsule's button flying up and counts as standing for the results.
- **Tails stays to the end**: he keeps carrying through the capsule, the results and the fade, since a Sonic held under the view could never reach the capsule's button. During the results he holds still, and a held or carried Sonic counts as standing so they start.
- **Fade** (world/world.py `FADE_STEP`, the act 2 background's `fade` step): the engine shows its clear panel when the results end, so the fade runs under it in `clear` mode. Each of the 16 `Pal_MGZFadeCNZ` steps (`loc_4AE36`) draws the background's pieces (the 30 strips and the static rows' column 0) from the intake's `layer: fade` art, drawn with that step's palette line 4 (`m2-bg-fade-SS-*`), so the background keeps its detail in the dusk colours.

## Not modelled

- Springs on a ridden top (the rider's face sweep skips springs), and a top resting on solid objects (`$2D`): tops collide with terrain only.
- The pulley's off-screen release (a hanging Sonic is always in our view) and its wheel sub-sprite (`$1D`).
- The end sign's sparkles and the knock's score popup (its 100 points are added).
- Knuckles' background mode 4 (`Obj_MGZ2BGMoveKnux`).
- Tails and Knuckles use their roll frames for the twisting loop's twirl. Both use side-view Advance 3 grips on the pulley. [Carrier poses](../../engine/NOTES.md#characters)
- The capsule's pieces and animals, the ship's flame, Robotnik's head on the escaping egg mobile, and the drill's chain-punch children (Sonic's boss never fires them).

**Deferred**: drawing the capsule through `draw.turned`, which needs a row for its button (it has none) and so a re-pin; `tools/build/build.mjs` reports the project.json sent size only for Scratch profiles; no boss fight meets the headless p95 budget of 8 ms per step, mostly from engine row ticking; and an unreproduced risk that `s3k_cam_ease_tick` (easing act 2's bounds out after the act switch's title card) and quake site 1 both write `s3k_cam_max_x`, so the quake loses if Sonic reaches the site within about 355 ticks of the card.

## Files

The pin, the catalogs, `PROVENANCE.json`, `media-validation.json` and `assets/` below are private inputs, not files of this repository. The copied tables of the original's data are private JSON under `assets/tables/`, read through `engine/core/tables.py`.

| File | Purpose |
| --- | --- |
| `manifest.json`, `manifest.py` | Act geometry (act 1 `wrap: true`), the two TurboWarp archives (60 fps and display rate), simulation sprite name, catalogs and the decoded data root. |
| `index.py` | Build entry: `load_catalog`, `compose` (with the row pin), `water` (`null`), `collision_data` and the physics `zone` descriptor (`hurtGuard`). |
| `objects/registry.py` | The object descriptor: kinds, rows, pools, tail, reach, retained, `c.z`, draw policy and the families joined per field (`join_families`). |
| `objects/platforms.py`, `objects/gates.py`, `objects/carriers.py`, `objects/badniks.py` | The kind families. |
| `objects/machinery.py` | The machinery module: the carriers' ride and `mgz_top_tick`. |
| `bosses/drill.py` | The drill body's steps, shared by the miniboss and the Tunnelbot. |
| `bosses/miniboss.py`, `events/story.py`, `bosses/end_boss.py` | The miniboss, story and end-boss families, with their module slots and game fragments. |
| `game.py`, `world/audio.py`, `world/presentation.py`, `events/story_sprites.py`, `world/world.py` | The game, audio and presentation descriptors, the story sprites, and the terrain, backgrounds and shake. |
| `rows.pin.json` | The frozen row layout. |
| `docs/OBJECTS.md`, `docs/NOTES.md` | The original objects' behavior and code notes. |
| `intake/intake.py`, `intake/intake_world.py` | Media passes, run by `tools/media/prepare-assets.py --zone marble-garden`. |
| `media-catalog.json`, `PROVENANCE.json`, `media-validation.json`, `assets/` | Written by the intake. |
| `intake/prepare-polish-assets.py`, `polish-assets.json`, `assets/polish/` | The carrier poses and the Advance 3 Tails clips; the script records the curations its crop rects came from and checks their hashes when they are present. |
| `tapes/` | Observe tapes (below). |

```sh
uv run tools/media/decode-level.py --zone marble-garden --act 1    # and --act 2; --check compares w/o writing
uv run tools/media/prepare-assets.py --zone marble-garden           # --refresh-records re-describes w/o regenerating
uv run zones/marble-garden/intake/prepare-polish-assets.py
node tools/build/build.mjs --zone marble-garden
node tools/certify/certify.mjs --zone marble-garden
node tools/play/play.mjs --zone marble-garden
node tools/replay/observe.mjs --zone marble-garden --tape zones/marble-garden/tapes/smoke.json
node tools/replay/count-blocks.mjs ARCHIVE.sb3 --tape zones/marble-garden/tapes/act2-boss.json --window 700..1300
uv run --locked --project "$SA3_TOOLKIT" python engine/compose.py --snapshot --zone marble-garden --out snapshot.json
```

The commands need the toolkit (`SA3_TOOLKIT`) and the private inputs the root [README](../../README.md) describes. The decoder reads the `sonicretro/skdisasm` disassembly at `reference/s3k/skdisasm`, at the commit pinned in `tools/media/skdisasm_source.py`. The zone is authored in Python (`index.py` composes it; the engine and its DSL are in [engine/README.md](../../engine/README.md#authoring)); `engine/compose.py --snapshot` composes the factories without media in seconds, and `--compare A B` names the first differing paths between two snapshots.

### Tapes

Each tape's `description` states its end-state assertions, and its `expect` block holds the values they name at those ticks, so a single observe run checks them. Every key edge is on an odd tick (a frame start at 30 fps), as in Hydrocity, except the edges before tick 3655 in `act2-tour.json`, which keep their original even ticks (see its row).

| tape | covers |
| --- | --- |
| `smoke.json` | Act 1 from the title down the opening hill, over the pit and up the first hill. |
| `act1-wrap.json` | Act 1's open-air start, the fall through the map's bottom and a pit that wraps out of the top. |
| `act1-platforms.json` | Floating and swinging platforms, a smashing pillar's crash, bottom face and crush, the edge-on spike ball and a mud death, each death followed by the fall, the hold and the respawn. |
| `act1-gates.json` | A collapsing bridge, a boosted wall break, a head trigger's three hits and slab ride, a dash trigger and its pillars. |
| `act1-tops.json` | A placed top: solid side, mount, lean climb and jump-off. |
| `act1-top-walls.json` | A launched top rolling through a frame 2 wall onto act 1 rail 5. |
| `act1-rider-hurt.json` | A 0-ring top rider surviving a Bubbles hit (the hurt guard). |
| `act1-twist.json` | The twisting loop's downward helix and its release on the wall. |
| `act1-badniks.json` | Spiker (shot and cap bounce), a homing kill on Bubbles and a Tunnelbot setting trigger 8. |
| `act1-boss.json` | The miniboss arena, six hits, its defeat and the start of the clear. |
| `act1-sign-knock.json` | Knocking the end sign onto the hidden monitor at x 12000. |
| `act1-transition.json` | The act 1 clear, the sign, the results and the switch into act 2. |
| `act1-tour.json` | Act 1 from the original start to the sign with real inputs: three tops, the twisting loop, the miniboss's defeat. |
| `act1-code-entry.json` | The ENTER CODE screen: a mistyped code rejected, then the code Hydrocity's `act2-code-clear` issues accepted, starting act 1 with its lives, emerald and score (the two tapes are coupled). |
| `code-boundaries.json` | The ENTER CODE screen at the hand-off code's field limits: lives 0 and 100, a version 1 code, a code from the wrong issuer and a checksum one off all rejected, then the all-maximum code (99 lives, all seven emeralds, score bucket 1,023) accepted and its score capped at 9,999,990. |
| `act1-speed-shoes.json` | The speed shoes monitor: ground speed up to 13 without a boost, the 1,200-tick countdown, then the 6.5 cap again. |
| `act1-giant-rings.json` | Two giant rings: the emerald and its hold, then 50 rings that cross 100 for a 1-up. |
| `act1-ring-persist.json` | A giant ring's emerald, then `act1-transition`'s route: the taken ring stays inactive through the act switch. |
| `act2-smoke.json` | Act 2's opening run up to the first pulley's ledge. |
| `act2-start.json` | Act 2's opening route through both pulleys onto the upper hill. |
| `act2-tops-rails.json` | A launcher's top, a relaunch and act 2 rail 5's mirrored spiral. |
| `act2-drill.json` | A quake Robotnik driven by `mgz_drill_request`: burst, rocks, one hit and its exit. |
| `act2-quake1.json` | Quake site 1's lock and release (a boost through the breakable wall before it), chunk site 1 and its reset. |
| `act2-quake2.json` | Quake site 2 (the flipped Robotnik) and chunk site 2; a teleport carries Sonic past Knuckles' wall and trigger 9's pillars, which he cannot pass, so the camera reaches the site's bound. |
| `act2-quake2-after1.json` | Site 2 keeping its lock after a previous site's done flag (`act2-quake2`'s route). |
| `act2-quake3.json` | A dash trigger, quake site 3 and chunk site 3 with real inputs. |
| `act2-rising-floor.json` | The rising background floor carrying Sonic to its crash. |
| `act2-pillar-reload.json` | A trigger platform's pillar reloading at the end of its move (`loc_345E0`): head trigger 13's pillars go home with their trigger set while Sonic is away and come back raised, with no replayed rise or shake. |
| `act2-boss-carry.json` | Tails' carry: climb, steer, release and regrab. |
| `act2-boss.json` | The whole end boss, the capsule, the results and the fade. |
| `act2-tour.json` | Act 2 from the start to the Act 2 Clear with real inputs (13,196 ticks): both pulleys, quake site 1 and chunk event 1, two free tops, dash trigger 4, head trigger 9, quake site 3 and chunk event 3, the rising floor, the end boss, Tails' carry and the capsule. Quake site 2 is skipped: after its lock Sonic can only leave east through head trigger C's slab, which the tape does not drive. The edges before tick 3655 keep their original even ticks; the rest are on odd ones. |
| `act2-quit-act1-start.json` | `act2-boss`'s opening to the end boss's floor hit (the kill line lifted), the pause QUIT and START: act 1 starts with its own kill line and no death. |

The archive keeps the engine's vocabulary: `S3K *` target names and `s3k_*` and `obj_*` ids, including unused copies of Hydrocity's variables.
