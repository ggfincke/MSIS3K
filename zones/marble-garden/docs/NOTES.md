# marble garden code notes

detail moved out of comments in zones/marble-garden, one section per symbol the code points at.

## carriers

`zones/marble-garden/objects/carriers.py`. objects/registry.py concatenates the families per field. The captures sit in
machineryContact, the pulley's extension in machineryMotion, and the top's once-a-tick move in mgz_top_tick
(objects/machinery.py), called after the window.

Row columns beyond the engine's:

- pulley: timer is its extension ($3C), state the rider's dip countdown ($34).
- top: state is its rider state (0 solid, 2/3 stood on from the left/right, 4 ridden, 6 falling away), timer 1 while
  airborne, vx/vy its speed, subtype 1 while a launcher holds it.
- top launcher: state 1 & timer count its sink.
- twisting loop: timer is the rider's offset below its top, state the phase, vy the carried speed, vx the jump-off ticks.

A held sonic runs no platform contact, so the ridden top's side & ceiling hits (mgz_top_side holding the solid row,
mgz_top_ceiling) come from s3k_controlled_tick's rider solids rather than platformContactHead.

## spawn_piece

`zones/marble-garden/objects/platforms.py`. `spawn_piece(c, x=, y=, frame=, flight=PieceFlight(...))` returns blocks
another family splices into its own fragment. Values are scratch inputs (numbers or reporters) in scratch's y-up
frame.

- x & y: the breaking object's origin (each piece costume's pivot holds its offset from it).
- frame: the piece costume (a catalog pieces group's first + index).
- flight: a PieceFlight, every field optional.
- vx & vy: px/tick. gravity: px/tick^2 off vy each tick (walls, top-rider floors, debris & the miniboss's defeat pieces
  each pass their own).
- lifetime: ticks (default 600); a piece also retires once off screen.
- flip: -1 mirrors the costume. flip_y: -1 draws it turned 180 degrees, through bosses/drill.py's turned hook, for a piece of
  an upside-down parent.

mgz_piece_slot is left holding the filled row, and state is reset to 0 (a caller marks a hurting piece after). c is the
objects context, of which this reads z.

## platforms

`zones/marble-garden/objects/platforms.py`. Periodic motion runs off the stage clock (the window reloads rows at home);
only the stand dip, the mud depth and the circling spike ball integrate, from a home state of zeros. A parent row places
its anchor & links (rows obj_i+1 to obj_i+5), so the children run no motion of their own. The hazards (spike ball,
pillar bottom, spike platform sides) test their touch in the same motion, against sonic's position before this tick's
physics, so the rows of other kinds pay nothing for them in object_contacts.

## create_mgz_machinery

`zones/marble-garden/objects/machinery.py`. Tick order: objects_motion moves the pulleys (their row's machinery motion) and
every top (mgz_top_tick, after the window), then s3k_machinery_controlled drops a hurt sonic's carriers and selects, then
s3k_controlled_tick runs the held sonic: the pulley pins him to its handle, the top takes its rider's input & lean into
next tick's physics and pins him on top, the loop runs its helix. The captures sit in carriers.py's machineryContact.

A giant ring's hold drops the carriers as a hit does. The award (engine/objects/giant_ring.py s3k_ring_award, in the contact
pass) calls s3k_machinery_reset at once, which is allowed only while that reset writes scalars alone
(engine/objects/runtime.py _ring_release); the top then falls away in mgz_top_tick, and a loop rider gets his low priority
back there. The contact pass goes on after the award, w/ the freed sonic still inside a pulley's window, so the
pulley's grab (carriers.py) refuses while s3k_ring_hold is set; the top (state 4) and the loop (his vy is 0) cannot
take him again on that tick. The hold outlasts the pulley's 60-tick cooldown, so none is set.

The top's lean (loc_350C8) is a whole-pixel count. sub_35504 and MoveSprite2 step the rider by his own ground speed
(mgz_top_lean), and sub_35202's pin copies only the x word from the top, so the rider keeps his x sub-pixel
(mgz_top_sub, seeded from his x at the mount): d is floor(sub + ground speed), 0 on most ticks under 1 px a tick,
where the top bleeds 1/256 of speed and stops a rise. The step is taken every ridden tick, launched or not.

c is engine/objects/runtime.py's context w/ the zone's catalog (objects/registry.py of_zone): this reads its acts, view, wdy, act1Count
and z's topRows, and the rider solids' wall break reads rowIs and the catalog's piece tables.

## _rider_solids

`zones/marble-garden/objects/machinery.py`. The rider column runs from the top's bottom (y - 12) to the rider's head;
mgz_carry_row & mgz_carry_y hold the rider's last position.

- Frame 2 breakable wall (range 2, loc_2172E): breaks on the side contact this tick. It clears bit 6 (so the top never
  stops and re-pins the rider next tick), keeps the rider's x_vel (vx follows the top's below) and leaves him at the
  face, 8 px further left from its left side (sub_217EE); the pieces spawn stepped, as BreakObjectToPieces' pieces fly
  (loc_21692) on the break frame.
- $2x top-rider floor (frame 6, loc_209D0): breaks once SolidObjectTop lands the rider on it. He must not be rising (his
  vy is still last tick's, the top's speed copied before it moves), with x - its x in [-$40, $40), and his feet, the
  top's bottom (y_radius $13 + $18 pinned $C + $13 over it), 4 px above to 12 px into its surface $10 up (d0 = top's y
  offset - 32 in [-16, 0]). The landing moves him d0 + 3 px down (scratch: up by -(d0 + 3)) for the tick, and the
  pieces spawn stepped (loc_20A56 on the break frame).

## routine_table

`zones/marble-garden/bosses/miniboss.py`, used by mgz_boss_motion (the miniboss's row state, mgz_boss_step), mgz_boss2_motion
and mgz_drill_motion (mgz_boss2_routine, mgz_boss2_step). The source runs one routine a frame through its index jump,
so a routine set in an Obj_Wait callback first runs on the next frame and a timer of N lasts N + 1 frames. The table
records the routine the tick began in and each case tests that record, so one case runs a tick whatever a case sets.
The spawn blocks (MGZ2_Resize's end boss, a quake's robotnik) sit after their table for the same reason: the 2 s wait
counts from the next tick, and the boss track starts 121 ticks after the fade.

It is flat rather than an if / else-if ladder: the end boss's 19 cases nested pass the toolkit's JSON depth for a
procedure file (128).

The Tunnelbot (objects/badniks.py _tunnelbot_motion) still runs its four states as a chain of sibling tests.

## unblended

`zones/marble-garden/objects/platforms.py`. The display-rate build draws a listed row between its last two tick
positions (engine/game.py hfr_blend), but not its frame. Where one tick changes both, the blend would draw the new
frame sliding in from the old frame's place: the spike ball and its last link trade the ball (frame 3) and 16 px of
radius at each end of the swing, and each of the Mantis's five poses comes w/ a y step of up to 19 px for its frame's
origin. hfr_blend takes a row only when hfr_prev_tick holds the tick before, so writing -1 there on that tick draws
the row where it stands; the next tick's record puts it back. A build w/o the blend emits nothing.

## boss2_game

`zones/marble-garden/bosses/end_boss.py`. stageStart clears mgz_boss2_kill_lifted: the floor hit saves act 2's kill line and
lifts it, and only mgz_boss2_reset gave it back, so a run that left for the title w/o a reset (the clear panel, a game
over, the pause's QUIT) kept the flag, and the next stage's reset wrote act 2's line over the one s3k_load_act had
just set, killing an act 1 start at once.

blend, a display-rate build's: the fly-by's background x (MGZ2SE_MoveBG's Events_bg+$0C), the capsule's centre & its
button's y, the zoom copy's centre and the ten collapse offsets are what the background & the story sprites draw from,
beside the blended camera & sonic; tails' hidden row (c['tailsRow'], game.py) blends as a listed row does. Each
scalar & item snaps on a step of 96 px or more, each on its own, so mgz_boss2_reset zeroes the capsule's and the
zoom's (BLEND_SCALARS): a start after a reset is then far from where the last one was left, as it is after a finished
pass, and no frame draws them sliding in from a stale place.

## mgz_boss2_kind

`zones/marble-garden/bosses/end_boss.py`. The drill group's scalars in create_mgz_boss2: which drill is out (0 none, 1 a quake
robotnik, 2 the end boss), its routine & wait timer, the body's angle ($C up .. 4 down .. 0 left), rocket pose ($3A),
drill spin (bit 3), the drill's animation (0 still, 1 spin, 2 spin-down) & its ticks, the bob's turns ($39), the event
flag $46, the rocks' bit 7, the zoom passes made ($39) & the pass's pattern ($3C/4), the escaping ship (0 riding, 1
rising, 2 flying off, 3 gone) & its timer, and the arena's spawn request (1 asked, 2 done).

## NATIVE

`zones/marble-garden/world/world.py`. The view-mapping rule: the original 320x224 screen's centre maps to the view's centre,
so a band's plane x at the view's left edge is its native scroll (from the native camera x, camera_x - 160) + 160 -
halfWidth, and the plane row at the view's top is the native background y + 112 - 180. The bands keep their native
speeds, and the plane's top & bottom repeat outward to cover the taller view (act 1's sky band up & its last grass strip
down; act 2's top cloud band up & its last static row down); act 2's parallax modes anchor the native screen's bottom
instead (create_world).

## _act2_plane

`zones/marble-garden/world/world.py`. The act 2 background's y & static x per mode:

- mode 8 (the rising floor): background y = shaken camera y - $8F0 + the floor offset & static x = camera x - $3200, so
  the lower plane's floor tracks the world.
- modes 0 & $C: y = (unshaken camera y, less $500 in $C) * 3/16 + the shake & static x = 0.
- the fly-by (16) keeps $C's y, since MGZ2SE_MoveBG moves only the x source and the collapse's _unkEEA2 freezes
  Events_bg+$00, which the arena has at $C.

Adaptation: in modes 0 & $C the native screen's bottom row sits at the view's bottom & the taller view's extra rows go
above it, since the plane's rows below what the 224-line screen shows are blank or hold mode 8's floor (they would show
through the foreground's open pits as black & a floating ground strip).

## prepare_collapse

`zones/marble-garden/intake/intake_world.py`. MGZ2_LevelCollapse clears the lower 3x3 chunks of the arena floor and
scrolls ten screen columns down (MGZ2_FGVScrollArray: all left of the first edge, eight 32 px columns, then the rest);
once all have fallen it clears the 3x3 chunks above. A column's falling content is its rows of both blocks inside the
cut: column 0 is everything from the cut's left edge to the first edge, 1-8 are 32 px each and 9 runs from the last edge
to the cut's right edge. Frame i is column i w/ high over low (what one row draws), frame 10 + i its high pass alone;
both pivot at their top-left corner. cells lists every non-empty chunk cell of the cut (row, column), which the play
clears as the columns start.

Adaptation: the original's 320 px screen only ever shows the 3x3 block fall; a wider view centred on the same camera
would leave the floor beside the block standing, so the cut runs to the chunk edges past the widest view, and the floor
there falls w/ column 0's or 9's delay, the bucket the table already puts it in, as Sonic 3 A.I.R. widens the collapse
to its screen.

## _transition_tail

`zones/marble-garden/events/story.py`. Obj_EndSignControlDoStart: the card holds 120 ticks, then Change_Act2Sizes eases the
bounds out to act 2's size. Sonic_LevelBound keeps sonic on the held screen meanwhile, the source's: loc_51268 shifts the
arena's Camera_min_X & max_X ($2E00) to 0, so he stays in [16, 296], not the view-clamped camera's [176, 456].

Adaptation, the act swap's pan: once act 1's results lock sonic, the arena's camera lock gives way to bounds
that walk the camera 2 px a tick right to where act 2's holds after the shift, half a view right of act 2's x 0, the
drawn & native cameras alike, at the arena's y (the bound eases a drawn camera still off it there). world/world.py's seam draws
act 2's start in act 1's margin there, so the swap changes nothing on screen. S3K's screen never moves, but the wider
view held on the shifted arena would show the 160 px left of act 2's x 0, where act 2 has no level.

## story_sprites

`zones/marble-garden/events/story_sprites.py`. Act 2's story sprites, which world/presentation.py adds to the engine's story slot
(after the homing effects, before the options); each stamps its art into the pen layer, so neither clones.

- "Marble Garden Tails" stamps the advance 3 tails clips at tails_row on particles_render, the player group's pass after
  sonic.
- "Marble Garden Boss FX" draws what the object pass cannot, on the engine's generic zone slots: on zone_back_render,
  between the background and the terrain, the scaled end boss of the zoom pass; on zone_mid_render, after the low
  terrain, the ten falling collapse columns; and on zone_front_render, after the objects, the flying capsule's body &
  button turned upside down (the closing fade is world/world.py's background art).

c is engine/presentation/stage.py's context (view, acts, has, catalog, polish, place, sonicScale, animationLists &
animationCostume), tails_row the objects' tails row.

## tails_alone

`zones/marble-garden/bosses/end_boss.py` `_tails_alone`, `_tails_cpu`, `_characters_reset` & `_tails_results`, turbowarp only
(engine/player/characters.py `characters_live`). The end boss's floor hit runs Obj_MGZ2_BossTransition, which reads
`Player_mode`:

- Sonic & Tails, Sonic alone & Knuckles (modes 0, 1, 3) take the carry (its `Player_mode` test diverts only Tails
  alone, and it spawns `Obj_Tails` as Player_2 for any other mode), so the `mgz-tails` row carries player 1 as it
  always did. Knuckles hangs from him the same way: no Knuckles route is ported, and his own boss
  (`Obj_MGZEndBossKnux`, a placed object on his route) never loads on Sonic's, while a glide alone could not cross
  the collapsed arena.
- In Sonic & Tails the CPU sidekick is parked as `s3k_sidekick` 5 (no tick or draw; the zone's carrier carries) once
  the safety net first holds Sonic under the anchor (loc_16384 puts Player_2 into CPU `$12` there), so the `mgz-tails` row is the only Tails;
  `mgz_boss2_reset` (begin_stage & every respawn, ahead of `s3k_sidekick_spawn`) hands him back as 1.
- Tails alone (mode 2, loc_163D0): no carrier. The anchor (camera + `$40`, `$100`) holds player 1 8 px under it
  until the 360-tick countdown ends, whose last tick sets him on the anchor's x; from then on any fall under the
  anchor sets him on it (routine 2, `object_control` 0) with `Tails_CPU_routine` `$1A`, kept in `s3k_cpu_routine`
  (free w/o a sidekick, as the ROM's own global is). `mgz_tails` stays 1, so the carrier never draws.
- Tails_CPU on player 1 (Tails_Control calls it from `$1A` on), run in mgz_boss2_motion after the input sample and
  before his physics: `$1A` (loc_141F2) sets `s3k_char_state` 1 (flying), `s3k_char_timer` `FLIGHT_TIMER` (240,
  double_jump_property's `(8*60)/2`), in air and still, then `$1C`; `$1C` (loc_1421C) replaces his pad with nothing
  but a flap every 8th frame (jump held & pressed) until he is `$90` under the camera's top, then `$1E`; `$1E`
  (loc_14254) gives the pad back and refills the flight timer every frame, so he never tires through the fight.
- The capsule's button (loc_86770) takes player 1 moving up while rolling or as Tails, and sub_86984 starts the
  results for a Tails player 1 w/o his standing; the engine's results wait for a stand, so a Tails flying himself
  counts as standing once they start (`_tails_results`), as a held or carried Sonic does, and the results' hold
  keeps him in place.

## spiker

`zones/marble-garden/objects/badniks.py` `_enemy_contact` & `_enemy_motion`. Obj_Spiker's cap springs whoever lands on
it: the touch starts the bounce (`vx` counts byte_56C08's ticks) and its third tick launches the player at y_vel `$600`.
The port runs that launch in sonic's motion pass, so in a characters build a cap the cpu tails bounced on would launch
sonic wherever he stood. The sidekick's touch (`s3k_p2_pass` 1) therefore launches tails at once and sets the row's
`cooldown` 4; `s3k_object_row` counts it down every tick, so it is still above 0 when the bounce reaches its launch
three ticks later, which the motion pass then skips. Adaptation: tails leaves the cap two ticks before the source's
frame, with the same speed.
