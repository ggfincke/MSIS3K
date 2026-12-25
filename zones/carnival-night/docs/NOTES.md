# carnival-night code notes

Detail moved out of comments in `zones/carnival-night/`.

## BAND_SPEEDS

`zones/carnival-night/intake/intake_world.py`. CNZ1_Deform runs for both acts (CNZ2_BackgroundInit calls it too).
CNZ1_BGDeformArray holds the bands' heights, the last taking the rest of the plane. HScroll_table builds their speeds
from its last entry back, each a fraction of x floored from 16.16. The plane is drawn at plane x 0 for 512 px
(Draw_TileRow w/ d1 = 0 & $20 columns), so it wraps every 512 px.

## _machinery_contact

`zones/carnival-night/objects/bouncers.py`, the hover fan (sub_31E96 through the engine fan hoist, shift 4). Sonic is
caught inside (subtype & $70) + $18 px either side, w/ d1 = Oscillating_table+$16 + sonic y + H - fan y in 0..H + $30,
where H = ((subtype & $F) + 4) * 16.

- y_pos moves up by d1 asr 4, or by (H - 2(d1 - H) - 2) asr 4 in the bottom $30 band (its hover point), each rounded up
  as the source's asr of the negated sum.
- y_vel 0 (the next tick's gravity is cancelled, so his own move adds nothing), airborne, jumping cleared, ground_vel 1
  and the $7F-flip tumble, the fan pose until he lands.
- sfx_Hoverpad every 32 ticks a player rides it.
- The source clears double_jump_flag every lifted tick. As with hydrocity's fans, homing comes back only on reaching a
  new fan family (fans at one height within 48 px), and the last family is remembered too so two overlapping airflows do
  not pass it back and forth.

## _pole_capture

`zones/carnival-night/objects/carriers.py`. sub_33392 is subtype 0 (the pole's 45 degree run down to the right) and
sub_335C4 subtype 1 (down to the left).

- Window: sonic's feet within $10 under the pole's line. Unmirrored, x - x_radius - px + $40 in 0..$9F and feet y - py
  = that - $61 + 0..$F; mirrored, x + x_radius - px + $60 and feet y - py = $3E - that + 0..$F. He must be free and not
  rising. The tests read his x & y words (floored), as the source's cmp.w does.
- The chain's handoff (loc_3342A / loc_3365A, the source's Status_OnObj branch): already riding another pole whose
  routine is this one's (loc_33376 or loc_335A8, so the same subtype), the same feet test takes him over the pole's
  middle $80 only (x -+ x_radius - px + $30, or + $50 mirrored, in 0..$7F, which is the window's d - $10). Chained
  poles sit $80 apart along one line, so this window starts where the last one's place - x_radius reaches $90: the
  last pole's turn has just clamped at $80 (upright) and the next takes him at its top end, place about $19 (+ the
  tick's step), turn 0; mirrored, place about $86 (- the step) as the last pole's d0 drops under $10. The middle for a handoff is $20..$7F, not $18..$87, so a step of 7 px or more (ground speed
  about 13 and up) can enter it and slide that pole unturned until its end.
- sub_337D8 clears the last pole's standing bit; the port's single carrier scalar cnz_pole simply moves to the new
  row. The source runs the riding pole (loc_334B6) before a later slot's handoff test within one frame; the port's
  ride (objects/machinery.py's s3k_controlled_tick) always runs before object_contacts, so the handoff sees the position the
  last pole just set; in the source a next pole in an earlier slot tests the frame-old position instead, a step
  sooner along, which can flip a fast entry's middle. Two chained windows never overlap, so the contact walk's row
  order picks nothing.
- Not ported: standing on some other object (Status_OnObj w/ a routine that is no pole of this subtype) blocks every
  capture in the source; the port's free capture does not look at obj_standing.
- He stands on it (sub_337D8, a landing if airborne: y_vel 0, ground_vel = x_vel) at angle $20 ($E0 mirrored),
  tumbling (flip_type 2, 3 mirrored).
- cnz_pole_pos holds his place along it (x - px + $40, or + $60 mirrored); cnz_pole_mid whether he boarded in the
  middle ($18..$87 for either subtype, $20..$7F through a handoff).

## cage_ride

`zones/carnival-night/objects/carriers.py`, sub_338C4 for a rider.

- The cage turns him 4 angle units a tick around it (x = cx + cos >> 2 + y_radius * cos >> 8) and carries him 1 px a
  tick up its span (down when x-flipped), stopping $10 from the top. The mapping frame follows the angle (RawAni_33AC6),
  drawn in front for angles $80 and on.
- Running (loc_339A0) he keeps his ground moves (sonic_mdnormal under object_control bits 6 & 1): under $300 he hangs;
  a jump flies him off at $800 away from the cage and $200 up; past the span's foot he runs off.
- Hanging (loc_33ADE, object_control bit 0) a/b/c flies him off the same way; at the foot he steps off at $100 away from
  the cage once his angle is at a side, else turns on.

## pole_ride

`zones/carnival-night/objects/carriers.py`, loc_334B6 / loc_336E4 for a rider. His ground moves run first (sonic_mdnormal
at angle $20 or $E0).

- Out of the middle he slips off under $118; airborne (a jump) he leaves.
- Else his place moves 3/4 of x_vel, and past $A0 (+- x_radius) he runs off. On a chain the next pole takes him
  before that (see _pole_capture), so only the last pole of a chain lets him run off.
- On it, d0 = place -+ x_radius - $10 clamped 0..$80 (the clamp ending the middle) turns him around the pole
  (flip_angle 2 * d0, none in the middle), in front of the high plane under $34 ($4C and over mirrored), and puts him
  on it by the turn's cosine (sub_33392's loc_33518, sub_335C4's loc_33744).
- d0 and d2 come from the word of his place (cnz_carry_w = floor(cnz_pole_pos) -+ x_radius), so he stands on whole
  pixels as in the source. Fractional placement left his x and y floors one apart on a mirrored pole (x grows with
  d2, y falls), which failed the next pole's feet test by a pixel and broke the mirrored chain.
- Speeds: the engine's shared slope gravity (0.32, against the source's $20 slope factor, engine/README.md) speeds
  him up about 2.5 times as fast down a chain as the ROM would, so the handoff's $20 middle (a 7 px step) is met more
  often on a chain's later poles than in S3K; the rule itself is the source's.

## carriers

`zones/carnival-night/objects/carriers.py`, row columns beyond the engine's:

- cylinder: state is the barrel's last standing mask ($3C) or a square orbit's side ($44), timer the barrel's offset
  below home and vy its y_vel (source px, y down), range the angle word, cooldown its anim_frame_timer + 1.
- cannon: state $34 (0 still, 1 sweeping, 2 the launch, 3 sweeping back), timer $36, range the angle, frame
  sub2_mapframe; its light rows' frames are their bank's phase.
- wire cage: timer is the regrab wait (1(a2)).
- giant wheel: state is its latch (engine/objects/kinds.py giant-wheel).

Reloads and respawns (`_home_resets`, `_respawn_tail`):

- A cannon or cylinder the window reloads restarts its angle at 0 (`range`), as `Obj_CNZCannon`'s and
  `Obj_CNZCylinder`'s inits do with cleared object RAM, so a reloaded cannon rests upright and sweeps right first.
- A same-act respawn puts every cannon row that is not at rest with its angle 0 back so (state 0, frame 4, timer 0,
  angle 0), as the level reload a death is in the rom re-creates them. `cannon_ride` writes the row's state 1 on every held tick and only a fire moves it
  on, so a death while the barrel holds sonic (TIME OVER, drowning) left the row sweeping, not solid (`is_platform` is
  state 0 only) and impossible to enter. The row is not put back in `s3k_machinery_reset`: the engine lets a giant ring
  call that reset only while it writes no object row (`engine/objects/runtime.py` `_ring_release`).
- `Obj_CNZCylinder`'s init deletes the barrel at x `$17E0` for knuckles (`Player_mode` 3). The port does the same for
  the KNUCKLES mode (`s3k_character` 3, the act 2 row deactivated on every home), although knuckles runs sonic's route
  here (his own breakable walls past star post 4 stay shut): the barrel hangs under the hover fans as the way back up
  for a sonic who fell into the pool, and knuckles gets out without it by gliding to the right wall, climbing it and
  wall-jumping into the fans' updraft.

## create_cnz_machinery

`zones/carnival-night/objects/machinery.py`. The carrier scalars follow the engine's obj_controlled & obj_tunnel vocabulary
(engine/objects/kinds.py CARRIER_STATE).

Tick order: objects_motion moves the cylinders & cannons (objects/carriers.py machineryMotion, a stander's cylinder
capture there too), then s3k_machinery_controlled drops a hurt sonic's carriers, counts the cannon's last 8 ticks and
selects, then s3k_controlled_tick runs the held sonic's ride. The vacuum tube's hold is objects/bouncers.py tube_carrier,
whose scalars the bouncers family declares; the other captures sit in carriers' machineryContact.
The cannon's blank-frame window reuses the engine's `playerHold`: `cannon_ride` sets `s3k_player_hold` while the
barrel holds him (state 2) and s3k_machinery_controlled clears it first each tick, so the hold never reaches the player
tick, which still runs the ride; it only hides him and closes the contacts, as object_control $81 does.

The cage's running rider and the pole's rider keep their ground moves (sonic_mdnormal still runs under them, as angel
island's tree does); the cylinder ($03), cannon & tube ($81) and the hanging cage rider (bit 0) take every move. A lock
w/o a carrier (a boss's, the act clear's) holds him still, as engine/objects/kinds.py default_carrier does.

## intro

`zones/carnival-night/events/intro.py`, act 1's opening per character mode (turbowarp only,
engine/player/characters.py), from `Tails_CPU_Control` (sonic3k.asm). It arms at the stage's first tick or a respawn
while act 1 sits at its start (`SpawnLevelMainSprites` loc_68D0: no post hit), in physics_sample_input's zone fragment
(sampleInput), player 1's pass only.

- Sonic & Tails (mode 0): `s3k_sidekick` 3 & `s3k_cpu_routine` 0, so the zone drives tails' record (the `s3k_p2_*`
  copies) and the sidekick's own tick leaves him alone. The playTail fragment runs the routines: 0 (loc_13A10) puts him
  at the start in the air, $C (loc_13FC2) sets him flying (double_jump_flag 1, timer 240, x_vel $100) & grabs sonic
  (sub_1459E: obj_boss_controlled, the carried pose), $E (loc_13FFA) glides him (y_vel + 8 a tick, a Right pulse of $18
  when Level_frame_counter & $1F is 0, the timer down on odd counts) w/ sonic hanging $1C under him after the move (the
  second Tails_Carry_Sonic that Tails_FlyingSwimming runs in Player_mode 0). A jump press lets go (loc_14410, through
  physics_launch as marble garden's carry does); sonic's feet reaching the floor let go w/ tails' speed, and sonic's own
  landing next tick hands tails back: routine 6, `s3k_sidekick` 1, speeds 0, still flying (loc_13FFA keeps
  double_jump_flag).
- Tails alone (mode 2): loc_68FC's $20, run at once as loc_1425C: flying, timer 240, x_vel $100, y_vel 0. Until he lands
  his pad is loc_14286's (no input but the Right pulse), then routine 6 w/ his speeds cleared. His flight is the tails
  moveset's (engine/player/tails.py).
- Knuckles (mode 3) starts as sonic, no carry (the port has no knuckles routes). Sonic alone uses the separate actor
  below.
- `s3k_star_post_hit` (the engine's `starPostHit`) is cleared on every stage start (`intro_game`'s `stageStart`): a
  stage start loads the act's own start, so a pause RESTART after a star post plays the opening again, as a title start
  does. A respawn keeps the flag, so a death after a post still skips it.

Adaptations: tails' scripted glide has no terrain collision, so his feet reaching a floor hands him back to the cpu at
once (the rom lands him & waits for sonic); sonic lands 2 ticks after the rom (the port's feet sit 11 px under his
centre, the rom's $13, and the release lets the physics land him), while a jump off lands on the rom's tick; no regrab
window (loc_14534; none is reached), no `sfx_Flying` (only the sonic-alone actor below sends it) and the path plane &
priority copies of loc_14068 are left to the sidekick.
### sonic-alone-actor

`cnz_tails*` state drives the opening of Sonic-alone mode 1 and of builds without character slots. This is a separate
story sprite and scalar actor, with no ordinary P2, CPU, assist or retained object row. Using scalars leaves the
collision/object row contract alone. `starPostHit` is enabled for CNZ; a fresh act 1 entry and a pre-post respawn arm
the actor, and a real checkpoint respawn suppresses it. Codes and combined entry use the same first-play-tick path.
`Special_bonus_entry_flag` has no MSIS3 equivalent.

States are 0 absent, 1 waiting for the next-tick silent grab, 2 carrying, 3 gliding after release, 4 departing in
flight, 5 idle/hopping. Actor age resets on respawn independently of the port's monotonic `stage_ticks`, keeping
the source Right pulse and flying-sound cadence identical on restart. The actor starts on the first play tick;
the combined project's zone-entry card can overlap it. Standalone keeps the existing port opening presentation.
Only Jump releases intentionally, through `engine/player/tails_carry.py` `jump_off` and the MGZ `physics_launch` contract.
Directions choose the release impulse but cannot steer the glide; boost/stomp do not execute under the hold.

`_actor_collision` runs the existing path, airborne body, platform and landing responses at Sonic's hanging position
before Tails moves. It temporarily exempts that collision pass from `obj_controlled` so the ordinary floor response can
establish support, then restores the hold. `carried_tick(clear=False)` preserves that support for the following tick's
release. Floor/horizontal contact sets release `vy` to 1; vertical contact preserves its collision response. The CNZ
object-contact tail records a real checkpoint's changed saved coordinates in `s3k_star_post_hit` before a later respawn.
No shared engine helper or global geometry/gravity changes are needed. The port retains its 11 px player radius, $1C
hang offset, and y-up coordinates; Tails uses a local 16 px foot sensor. These radii differ from the ROM's player radius
and make landing coordinates/timing port observations. They are not forced to the ROM's ticks.

The standalone late actor uses a $680 hop impulse, the next-tick $400 jump-release cut, $38 gravity and $18 airborne
acceleration on the 16-frame Right pulse. It stays idle/hopping after Sonic lands until it leaves the actual view (24 px
visual half-size margin). That margin and the local 16 px actor floor radius are explicit art/body adaptations.
Departure also applies the source's x_vel >> 5 drag while rising at up to 4 px/tick, locally and with the source integer
low-speed floor, without changing player physics. The idle hops come 48 frames apart.

`intake/prepare-polish-assets.py` owns all actor art: it reads MGZ's hash-pinned flight crop table and Tails sheet
without writing MGZ, adds the idle and compact-ball clips from that same sheet, and makes `cnzCarried` from the existing
carried pixels in AniRaw_Tails_Carry order. S&T keeps its original `carried` animation. It writes CNZ's
`polish-assets.json` and PNGs, private inputs that composing reads.

Source impulse, gravity and order are retained; body radii explain the ROM timing offset. The actor's hop uses a
CNZ-owned cue (`sfx_cnz_tails_jump`) for the existing jump asset, avoiding the player's Sonic voice receiver.

## rising_platform

`zones/carnival-night/objects/bouncers.py`, sub_31C0A. The frozen flag (loc_31BD2) is `range`, which `homeResets`
clears: Sprite_OnScreen_Test deletes the resting platform & the layout reloads it fresh, as `s3k_object_home` does on a
window drop or `objects_reset`. A death respawn keeps the rows, so a bottomed platform stays down & the reload comes w/
the window. The sink counts a stander only within `width + 8` of the platform (its landing reach), so a Sonic on the
shaft's terrain edge cannot sink it empty, & one drifting out past it throws it up, as the source's standing bit
clearing does. Engine gap: objects_motion's `still_on` carries a rider out to `width + 12`, so a Sonic 56 to 59 px off
the platform's centre is still nudged by its dy for a few ticks.

## PARTS

`zones/carnival-night/game.py`. Each piece of the acts' events is one game part, so none edits `game.py`:
`events/intro.py` `intro_game` (Tails' intro), `bosses/miniboss.py` `boss_game` (the miniboss, beside its `miniboss`
object family as Marble Garden's `bosses/miniboss.py`), `events/triggers.py` `events_game` (background machine, scroll
controller, copy, sign and act switch), `events/story.py` `story_game` (act 2's story) and `events/end.py` `end_game`
(its end). A part is a dict of `engine/game.py` `GAME_FIELDS` hooks:

- `JOINED` fields, `gameProcedures`, `afterResultsStart`, `loadExtra` (after act 2's `water_load`) and `stageStart`
  (after the zone's own dry line, [stage-start](#stage-start)) join every part's blocks in `PARTS` order.
- `resultsDone` and `transitionPlayer` fold: each part takes the value the part before it returned, so each routes only
  its own act (act 1's results into the act switch, act 2's into the outro).
- `OWNED` fields (`actClear`, `renderOrder`, `actSwap`, `easeTargets`, `autoscroll`) may come from one part
  only; two parts setting one throws. They are left out when no part sets one, as the engine reads some by presence.
- `blend` is the zone's own (`_blend`), since three parts' values meet in it: the sonic-alone tails actor
  (`cnz_tails_x`/`_y`), the arena plane's rise (`cnz_bg_offset`) and the two cutscene knuckles rows, which are
  `invisible` kinds the draw list never holds (`rows`, found by `story_rows` in the objects' row receipt). Each is drawn
  beside a blended sonic or camera on the display-rate archive; `tapes/gate.json` `hfrBlended` names the scalars.
- `stageState` dicts merge after `_interface_state`, so a part declares its own scalars without touching `game.py`.
- The bool opt-ins stay in `ZONE`; `waterState` and `waterTick` stay the zone's (act 2's water rules).

## stage-start

`zones/carnival-night/game.py` `ZONE['stageStart']`, the engine's `begin_stage` slot after `s3k_load_act` (every stage
start in either act, never a respawn or the act switch). It is where act 2's state is kept out of an act 1 start made
in the same session (a quit or game over in act 2, then START; the act select; a pause RESTART):

- `_dry_start`: act 1 has no water, and a dry act's water tick only copies `s3k_water_y` to the drawn line. Act 1's
  start sets `s3k_water_y` to the act data's own line (the engine's far line, the boot's value), or act 2's level (-2704 at rest, up to -848
  after the first button) would draw act 1's rows below it in their wet costumes and reach the checkpoint's saved water
  level, which a respawn writes into `water_surface`.
- `events/story.py`: `story_reset` (the lights, line 2, the water flags, the flash, the music wait, the 2A pin, 2B's forced
  walk `cnz_story_input`, the shake and its offset, the objects' palette set, the 2B layout bytes). It ran from act 2's
  `loadExtra` only, so a quit during 2B's forced walk left act 1 walking sonic by itself.
- `events/intro.py`: `s3k_star_post_hit` ([intro](#intro)).
- `events/end.py`: `cnz_cannon_force`, the outro's forced shot, which `cannon_ride` reads in either act (a quit in the tick or
  two between the forced press and the shot would fire act 1's first cannon by itself).

Not here: the clamers' slot count reads only the loaded act's rows (`objects/badniks.py` `cnz_clamer_slots`), so a clamer
left inited in the other act holds no slot; the end boss's other scalars are read by act 2's blocks only and are reset
with act 2's objects (`cnz_end_reset`).

## STATE_REACH

`zones/carnival-night/intake/intake_world.py` `LIGHTS_REACH`, `LINE2_REACH`. Where act 2's palette states can show, as
native world rects (x0, x1, y0, y1, y down) an 840x360 view around a source camera range sees (`view_rect`: the view's
half width past the 320 px screen, cameraLeadMax 112 and a 16 px margin across; 180 - 112, cameraFallLeadMax 64 and 16
px down).

- Lights: bright at the CNZ2A pin (its `Check_CameraInRange` range) and around the drain button (Sonic up to 432 px off
  it in the flash's ticks); dark anywhere. Both only above $380: while the lights are not lit the line sits at or above
  the flood's jump, so lower cells are wet and never change.
- Line 2: knuckles (`Pal_CutsceneKnux`) at the 2A pin and at CNZ2B; the end boss (`Pal_CNZEndBoss`, never restored) from
  its lock to the act's end; its flash in the fight's camera box.
- A combination is its lights' rects met with its line 2's (the skipped drain's dark + knuckles / boss).

A state row lists only the cells inside its reach whose records the state recolours; `world/world.py` `_prune_variants`
fills every other slot with the dry entry, which is the right art wherever the reach holds.

## arena_rows

`zones/carnival-night/world/world.py` `_arena_rows`, for the miniboss top's holes (events/triggers.py). The arena
floor's 48 low cells are one 32 px image, so the cell tables would share one row among the three floor chunks and their
twins; the build moves each of the nine to its own copy of the row at the end of `cnz_terrain_low_cell`
(`cnz_terrain_low_slot` item chunk + 1 points at it). Lists:

- `cnz_arena_cells`: nine items, the first `cnz_terrain_low_cell` item of each floor chunk, then of their
  Pal_CNZMiniboss twins, then of their flash twins; cell n (row-major, 0-15) of floor chunk i is item
  `cnz_arena_cells[i] + n`, so a hole at floor cell n of chunk i blanks items `cnz_arena_cells[i + 3k] + n` for k = 0,
  1, 2.
- `cnz_arena_blank`: the low pass's blank costume, the value a hole writes.
- `cnz_arena_saved`: the 144 original values in the same order, which a reset writes back.

A write must bump `cnz_arena_art` (act 1's stamp-cache key) or the cached rows keep the old stamps.

## cnz_arena_hole

`zones/carnival-night/events/triggers.py` `_hole`, `CNZ1_ScreenEvent`'s arena removal. A nonzero `cnz_hole_x`/`_y`
(native, y down) names a point; the act 1 layout chunk under it (`act1_layout`) holds the 32 px cell `(x >> 5) & 3`, `(y
>> 5) & 3`. Its 2x2 blocks (words `cell_y * 16 + cell_x * 2` and the next, plus the row below, in `act1_chunk_tiles`)
become 0, so collision opens at once, and its art blanks in the chunk's row and both twins (`cnz_arena_cells`,
[arena_rows](#arena_rows)). The source clears the words of whatever chunk is there; the port touches only the three
floor chunks, the only cells the top reaches, so a reset restores 192 saved words (`cnz_ev_tiles`). Then `loc_51C38`
recounts `cnz_arena_lower`: from line $300 down, each line whose top block row is empty across the three floor chunks
(from col $64, read live from the layout) adds $20, stopping at the first line with a block. `cnz_events_tick` polls the
pair once a tick after the player (the screen event's place in the frame) and clears it; `bosses/miniboss.py` may also
`call('cnz_arena_hole')` right after writing it.

## events_game

`zones/carnival-night/events/triggers.py`, the scroll controller's and sign's handshake with `bosses/miniboss.py`, in
the source's order:

- the fight's start (`Obj_CNZMiniboss` spawns `Obj_CNZMinibossScrollControl`): bosses/miniboss.py sets
  `cnz_scroll_start` 1; events/triggers.py reads it the next tick (the controller's slot runs before the miniboss's),
  clears it, runs `Obj_CNZMinibossScrollInit`'s layout writes and starts Main that tick. events/triggers.py ages an
  unread flag 1 -> 2 at the end of its tick and consumes only 2, so a tape preset set at tick t is read at t+1 too.
- the top's hits on the floor: bosses/miniboss.py writes `cnz_hole_x`/`_y` (native) and reads `cnz_arena_lower`; it spawns the
  block explosion (`CNZMiniboss_BlockExplosion`) itself. `cnz_arena_flash` (0/1) is bosses/miniboss.py's.
- the defeat (its `Events_fg_5`): bosses/miniboss.py sets `cnz_boss_defeated` 1; events/triggers.py's Main reads it a
  tick later (aged as the start's), clears it and moves on to Wait, so Main still advances the plane on the defeat's
  tick.
- the act clear, 64 ticks after the defeat (`Obj_CNZMinibossEnd`): bosses/miniboss.py calls `s3k_act_clear`;
  events/triggers.py's `actClear` (engine/objects/end_sign.py's) sets `s3k_transition_state` 1 and fades the music, and
  its `transitionSign` restarts the level music at transition tick 120 (`Obj_CNZMinibossEndGo`'s `Restore_LevelMusic`),
  so bosses/miniboss.py must not.
- the lock: bosses/miniboss.py writes the source's bounds into `s3k_cam_min_x`/`_max_x`, `s3k_cam_max_y` (top) and
  `s3k_cam_min_y` (bottom) and sets `cnz_bounds_moved` 1 (the events' reset then restores the act's bounds w/
  `camera_reset`); it should not clamp the camera's y each tick, since events/triggers.py eases the bottom to $1000 from
  Wait2 and ratchets the top to $380 after the copy. A drawn x hold is fine; the act switch clears
  `s3k_boss_camera_lock`.
- the act switch's checkpoint: `cnz_act_switch` writes the arena's bounds shifted into act 2 (the eased bottom `$1000`
  + `$200`, far under act 2's own), and the clock's `s3k_checkpoint_save` on that tick would keep that bottom as the
  checkpoint's, which a death before a star post restores with nothing to ease it back. So the switch saves the
  record itself and then writes act 2's own bottom into `s3k_saved_cam_min_y`, as the engine's `act_relabel` does; the
  live bound keeps the source's value until `Change_Act2Sizes`.
- `easeTargets`: `Change_Act2Sizes`' top (`$580`) is `events/story.py` `screen_top`, the top `CNZ2_ScreenEvent` holds that
  tick (`$580` left of `$940`, the act's own right of it). The ease tick runs after the play tail, so a fixed `$580`
  target put the top bound back at `$580` at camera time for as long as an ease ran: through CNZ2A's exit (about 306
  ticks of the view scrolling away from sonic) and after the switch for a sonic already past `$940`.
- effect states 10 and 11 are the end sign's and its stub's; act 2's balloon bubbles sit past the animals' (15-17,
  `events/act2_story.py` `BUBBLE_STATES`) and spawn through their own `s3k_spawn_bubble`. events/triggers.py keeps the
  engine's sign spawn tail (every state past 9) to 10 and 11, so a combined build's bubbles and sign never share a
  state's head, tail or art.
- the kill line: game.py leaves `killFromBound` off, so a fall through a hole before Wait2 drops to the fg floor at $580
  (row 11) rather than dying at the bottom bound + $E0.

## story

`zones/carnival-night/events/story.py` (the `story` game part) and `events/act2_story.py` (the `story` object family),
act 2's story.

- Scalars (events/story.py `SCALARS`, act 2 builds only): `cnz_music_wait`/`cnz_music_next` (Obj_Song_Fade_Transition's and
  Obj_Song_Fade_ToLevelMusic's wait, then `s3k_music_override` = the next track, '' the act's), `cnz_flash`,
  `cnz_flash_index`, `cnz_flash_wait`, `cnz_flash_restore` (loc_62480), `cnz_pin`, `cnz_pin_x`, `cnz_pin_y`,
  `cnz_pin_below`, `cnz_pin_right` (2A's loc_85CA4), `cnz_story_input` (2B's Ctrl_1_logical: 1 right, -1 left, read by
  the physics sampleInput, index.py), `cnz_knux_layout` (2B's layout bytes are written), and the timed shake's
  `s3k_shake_timed`/`s3k_shake_offset` (engine/world/shake.py's names; the list `s3k_shake_array` is declared by the family).
- Rows: Obj_CNZWaterLevelCorkFloor (136) is a `cork-floor` row with `range` 1 (the water flag); knuckles (130) is a
  retained `cutscene-knuckles` row drawn by its own sprite, 2A's followed by its wall (`invisible-block`, `range` 1) and
  2B's by two reserved `vacuum-tube` rows (`range` 1, inactive until the press); the buttons (131) are retained
  `cutscene-button` rows and the drain button (137) a solid `water-button`. `story_rows` finds them by kind, subtype
  and order, in the objects' rows and in the receipt's (world/presentation.py).
- Tick order in the play tail: `cnz_story_before` (music wait, the 2A pin, sonic's box), `cnz_story_press` (both
  cutscene buttons on knuckles' pre-move place: the rom's presses come a tick after his move enters the box),
  `s3k_cutscene_tick`, then `cnz_story_after` (the flash, CNZ2_ScreenEvent's top bound). The drain button's press and
  the cork floors' break test run in the objects' contacts, after the play tail, so the drain's flash steps from the
  next tick.
- The 2A pin runs on the native camera (its sides, ratchets & locks) and is right-anchored (s3air): min = max x at the
  native screen's right edge less `halfWidth`, the drawn camera easing there, so the view's right edge is the native
  screen's and knuckles leaves the view on the rom's tick; y at the pin's top. CNZ2_ScreenEvent then overwrites the top
  bound every tick (x >= `$940`: the act's own), as the rom's does over loc_85CA4's.
- Sonic's box under the pin (`_pin_box`): from the x lock (`cnz_pin_x` 1) to the exit (which clears it, as a respawn and
  a stage start do) `Player_LevelBound` holds him in s3air's wider locked area (`Character.CheckAgainstMoveBorders`): 16
  px inside the view's left edge and 24 px inside its right (`$1E28`, the rom's own). The rom's box is the native 320 px
  screen. At 640 px the level's closed door already stops him near the left edge, so the box moves him only 5 px.
- A playable knuckles (`s3k_char` 2): `CutsceneKnux_CNZ2A` and `_CNZ2B` delete themselves for him (`cmpi.b
  #2,(Player_1+character_id).w`), and so does the port: no actor, pin, wall, palette line 2, music change, lock or
  forced walk (`cnz_story_before`, `cnz_story_press` and `s3k_cutscene_tick` are skipped). He runs sonic's route, which
  needs the buttons, so `cnz_knux_buttons` runs each one's effects on the tick the native camera would have armed its
  cutscene (`ARM_2A`, `ARM_2B`), once (the button's frame 1): 2A's shake, water level and target `$350`, the drain
  armed, `sfx_Geyser` and the lights ending dark; 2B's shake, layout bytes and both vacuum tubes. As Hydrocity act 2's
  bridge and Angel Island act 2's ending do for him.
- Respawn: the rom reloads the level on a death, so the respawn puts both cutscenes back at idle with knuckles home, the
  buttons up, the wall and tubes out, the 2B layout bytes back, the water target `$A90` (StartingWaterHeights; the line
  from the post's saved level drains to it), the lights lit and line 2 `Pal_CNZ`, and clears
  `cnz_water_cork`/`cnz_drain_armed` (clearRAM `_unkFA80`). The two flagged cork floors stand again
  (`s3k_object_home`), so breaking one after the respawn raises the water again. Most other rows persist across a
  respawn (the engine's adaptation), so a plain cork floor (42) stays broken.

## miniboss

`zones/carnival-night/bosses/miniboss.py`, `Obj_CNZMiniboss`. The body's state lives in `cnz_boss*` scalars in native (y
down) units and the rows only mirror it for the draw and the contacts: `cnz_boss` is the code pointer (0 waiting for the
camera, 1 the lock's `Obj_Wait`, 2 `Obj_CNZMinibossStart`, 3 `Wait_FadeToLevelMusic`, 4 the `Obj_Wait` after
`Obj_CNZMinibossEnd`, 5 idle) and `cnz_boss_routine` the source's routine byte (0 init, 2 descent, 4 swing, 6 patrol, 8
opening, $A open, $C closing, $E `CNZMiniboss_MoveDown`'s drop). Each runs one branch a tick, so a routine or mode set
this tick starts on the next, as the source's code pointer does.

- Rows (`_child_rows`, after the body): the light overlay (`cnz-miniboss-light`, frame body * 3 + the palette script's
  colour $A state, hidden at the base), the top (`cnz-miniboss-top`, a solid kind switched on at its launch, drawn w/
  the body's art), the coil's three open sparks, the two timed sparks, the bounce effect and the nine debris (all
  `cnz-miniboss` rows). The coil has no row: its closed box ($1A, an enemy touch like the body's) and open box ($A9, a
  hurt) are computed from the body.
- Clocks: `cnz_boss_motion` runs after the window (so the standing carry reads the top's `dx`/`dy`), body first,
  then the top, the sparks, the effects, the explosion controllers and the row sync; the top's strike sets
  `cnz_boss_struck` for the body's next tick, as the source's later slot does. `cnz_boss_contacts` runs after the
  contacts: the touch that opens the coil (`CNZMiniboss_CheckPlayerHit`) lands the tick it happens, and the body &
  coil then take no touch for 16 ticks (`cnz_boss_guard`).
- Palette scripts: `run_palette_script` runs `Run_PalRotationScript` over `PalSPtr_CNZMinibossNormal`, `Sparks` and
  `Open` at build time; the runtime steps a list (`cnz_boss_pal_normal` from the first `CloseGo`, looping into the
  sparks' period; `cnz_boss_pal_open` from a touch). The custom routine's tick (`cnz_boss_pal_sparks`) spawns the two
  timed sparks. Before the first `CloseGo` the colour stays at its base (S3AIR's fix of the source's stale script).
- The top's probes are `s3k_tile_point` at the probed point (the source's `ObjCheck*Dist` d1 < 0 for whole blocks),
  top solidity for the floor, side solidity for walls and the ceiling, on the main path.
- Explosions: `CreateBossExp06` (a hole's cell centre and the top's end, 3 explosions) and `CreateBossExp00` (the
  defeat, 31) as three scalar controllers stepping every 3 ticks through `s3k_random_number`, effect state 5.
- The flash: `cnz_boss_cooldown` is `$20` before its count on the strike's 32 ticks; it is the body row's `cooldown`
  (the draw's `flashRows`, so the body and top draw their -flash twins on its even values) and drives
  `cnz_arena_flash` (the floor's flash twins), both off under `opt_flash`.
- The drawn camera: from the lock `cnz_boss_cam` eases 2 px a tick to x $32C0 and the part's `cameraLock` holds the
  drawn x there; `playTail` applies `Sonic_LevelBound` against the locked bounds until a restart.

## cnz_end

`zones/carnival-night/bosses/end_boss.py` `END`, the act's end as one scalar shared with `events/end.py`'s `end` game
part, from 0 (open) to 12 (the next zone). The states and what runs in each are in the zone README:
[End boss and outro](../README.md#end-boss-and-outro).
