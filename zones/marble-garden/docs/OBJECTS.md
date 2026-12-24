# Marble Garden objects and events

How the objects and level events of Marble Garden work in the original game. This is the behavior the port follows.
Where the port differs, the zone README's [Adaptations](../README.md#adaptations) says so, and [NOTES.md](NOTES.md)
explains the code.

- [Conventions](#conventions)
- [Pulley](#pulley)
- [Spinning tops](#spinning-tops)
- [Floating platforms](#floating-platforms)
- [Swinging platforms](#swinging-platforms)
- [Triggers and trigger platforms](#triggers-and-trigger-platforms)
- [Other level objects](#other-level-objects)
- [Badniks](#badniks)
- [Miniboss](#miniboss)
- [Act switch and act 2 events](#act-switch-and-act-2-events)
- [End boss](#end-boss)
- [Backgrounds, shake and tile animation](#backgrounds-shake-and-tile-animation)
- [Open questions](#open-questions)

## Conventions

**Sources.** The behavior comes from `sonic3k.asm` in the `sonicretro/skdisasm` disassembly, with RAM names from
`sonic3k.constants.asm`. The labels below are from that file. Many comments in the code name the same routine by its
label in `s3.asm`, the Sonic 3 listing. Where the two listings behave differently, the section says so and describes
`sonic3k.asm`.

The zone's background deformation, screen events, mappings and art belong to the Sonic 3 cartridge, and `sonic3k.asm`
reaches them through `Lockon S3/LockOn Pointers.asm`. The routines and arrays are in `Lockon S3/Screen Events.asm` and
`Lockon S3/LockOn Data.asm`.

**What is not here.** Placements, animation scripts, piece speeds and other copied tables are private inputs. The
placements are in `reference/marble-garden/decoded/` and the tables in `zones/marble-garden/assets/tables/`. The
README's [Kinds](../README.md#kinds) table lists the objects each act uses. Touch boxes and child offsets are left out
too, since each object's code has them.

**Numbers.**

- Speeds are 8.8 fixed point, so `$100` is 1 px a frame. Values that are 16.16 say so.
- Y points down, as in the original. The port's own coordinates point up.
- A placement's X-flip and Y-flip come from bits 13 and 14 of its Y word. `Load_Sprites` moves them into bits 0 and 1 of
  `status` and `render_flags`.
- The top two bits of `collision_flags` say what a touch does: `00` is an enemy, `10` hurts and `11` is special.

**Shared routines.**

- `MoveSprite` adds gravity of `$38` a frame, `MoveSprite_LightGravity` adds `$20`, and `MoveSprite2` adds none.
- `SolidObjectFull` normally gets a half width of `width_pixels + $B` and a half height of `height_pixels`.
- `Swing_Setup1` starts a bob with a top speed of `$C0` and an acceleration of `$10`. `Swing_UpAndDown` turns it round
  every 23 frames, which moves the object about 4 px either way.
- `Obj_Wait` counts `$2E` down each frame and jumps to the routine in `$34` once it goes negative, so a timer of N lasts
  N + 1 frames.
- Badniks score through the standard `Touch_EnemyNormal` chain. An object with a `collision_property` count takes hits
  like a boss: the player must be rolling, spin dashing or invincible, the player's speeds are negated, and the object's
  collision is off until its own cooldown ends.

## Pulley

`Obj_MGZPulley`, act 2 only.

**Rope and handle**

- The rest extension (`$40`) is `subtype * 8` px. The current extension is in `$3C`.
- The handle hangs at `x - $26 - ext/2`, `y + $2E + ext`, so the rope runs down and away at a 2:1 slope. An X-flipped
  pulley mirrors x.
- A child object draws the rope as `(ext + $18) / $30` segments that end at the handle.

**Extension** (`loc_34900`)

1. With no rider, the extension moves toward rest by 2 px a frame.
2. When a rider grabs on, it grows by 2 px a frame for 4 frames, up to 8 px past rest. This is the dip.
3. It holds for 12 frames.
4. It winds in by 4 px a frame to 0, and the rider stays at the top.

**Grab** (`sub_349BA`)

- The player must be within 12 px of the handle on both axes, free of other objects, not hurt or dead, and out of debug
  mode. The regrab cooldown must be 0.
- The player's `x_vel` must be negative, or positive for an X-flipped pulley, so only one approach direction works.
- The grab clears the player's speeds, sets `object_control` and the hanging animation, and plays `sfx_PulleyGrab`. From
  then on the player is pinned to the handle.

**Release**

- A, B or C lets go. The player leaves rolling at `x_vel` -`$400` (+`$400` when flipped) and `y_vel` -`$600`. The pulley
  can't be grabbed again for 60 frames.
- The test reads the raw pad, `Ctrl_1`, not `Ctrl_1_logical`, so a control lock doesn't block it.
- A rider who is hurt, dead or off screen is let go with no launch. The cooldown still applies.

## Spinning tops

`Obj_MGZTopPlatform` and `Obj_MGZTopLauncher`. The port's version is in
[create_mgz_machinery](NOTES.md#create_mgz_machinery).

### Getting on

Each player has a state on the top (`$40` for player 1, `$42` for player 2, `sub_34EEC`).

| State | Behavior |
| --- | --- |
| 0 | The top is solid on every side. Standing on it records which side the player came from and moves to state 2. |
| 2 | Still solid. Crossing a 16 px window at the centre mounts the player: `object_control` bit 0 is set, `status_tertiary` becomes `$80`, and the player counts as airborne. Moves to state 4. |
| 4 | Riding. |
| 6 | Cleared on the next frame. |

Subtype 1 means a launcher holds the top, which skips the top's own physics. Placed tops are subtype 0.

### Riding

State 4, `loc_34FBC`.

- **Losing the top.** A rider who is hurt, dead or off screen is released. For player 1 the top also drops
  (`sub_3519A`): it falls under `MoveSprite` gravity and is deleted once off screen. `s3.asm` has no off-screen test.
- **Jumping off.** A, B or C jumps at `y_vel` -`$680` and plays `sfx_Jump`. Player 1's top is dropped the same way, so
  jumping off costs the top.
- **Player 1's own speed** (`sub_35504`). Left and right accelerate by `$C` to a top speed of `$600`. Reversing slows by
  `$80`, with the skid animation and `sfx_Skid` from `$400` up. Friction is `$C`. This speed drives the lean below.
- **Springs.** If a spring launches the rider, the top copies the rider's speed and goes airborne.
- **Signals from solids.** `SolidObject_cont` sets bit 6 of `status_tertiary` when the rider hits a solid's side
  (`loc_1E056`) and bit 5 on a ceiling (`loc_1E10E`). The top clears them and zeroes its own `x_vel` or `y_vel`.

**Lean and lift.** This runs only while the top is not launched (`$34` is 0). Let `d` be the whole pixels the rider
moved ahead of the top this frame. The rider moves by his own `ground_vel` first, and the pin copies only the x word, so
his sub-pixels carry over. `d` is 0 on most frames under 1 px a frame.

- `d` below 0: if the top's `x_vel` is above -`$200`, it changes by `4 * d`. While `x_vel` is negative, `y_vel` drops by
  8, and by another `|x_vel| >> 4` while it is above -`$100`. The top goes airborne.
- `d` above 0: the mirror image, up to `x_vel` `$200`.
- `d` of 0: `x_vel` decays by 1 toward 0, and any upward `y_vel` is zeroed.

So leaning moves a top at up to about 2 px a frame and lifts it at about 1 px a frame. When the input stops, it falls.

**The pin** (`sub_35202`). Every frame the rider is placed on the top at the top's x. If the rider stands on another
object, the top hangs under the rider instead. If that object is `Obj_SinkingMud`, the top is dropped.

**Damage.** `HurtCharacter` skips both the ring loss and the death at 0 rings while `status_tertiary` is negative
(`loc_102A8`). The rider is knocked back and loses the top. A shielded rider loses the shield, because the shield test
comes first (`loc_102DA`).

### Movement

For subtype 0 tops.

- **In the air.** `y_vel` grows by 8 a frame up to `$200`. `sub_3526A` checks walls, ceiling and floor, with the top
  raised by `$13`.
- **Landing.** A landing at `|x_vel|` of `$40` or more launches the top: 8 px a frame, or 12 if `|x_vel|` was at least
  `$100`. Launched tops (`$34` is 1) can't be leaned.
- **On the ground.** The top follows its `ground_vel` along the floor angle, which is clamped to `$1E` either way. A
  wall zeroes `ground_vel` (`sub_34DBC`). Floor following (`sub_34E6E`) snaps the top down by at most `|x_vel| + 4` px,
  up to `$E`. Past that the top goes airborne and stops being launched.
- Input and friction never change `ground_vel`, so a launched top keeps its speed until a wall stops it.

### Rails

`sub_35666` starts a rail and `sub_35868` runs it. Only launched tops use rails. They are in `word_35784` and
`word_357F6`, as `[x, y, flags, x2, y2, dist, x3, y3]`. The port reads them from
`zones/marble-garden/assets/tables/objects-machinery.json`.

- **Flags.** The high byte picks the direction a top must run to take the rail, and its bit 7 reverses `ground_vel` at
  the end. The low byte picks the spiral's direction, and its bit 7 mirrors the spiral.
- **Trigger.** The top is within 16 px of `(x, y)` on both axes and runs the right way.
- **Phase 1.** A straight move to `(x2, y2)` at `|ground_vel|`, or 8 px a frame if that is 0.
- **Phase 2.** A vertical spiral. A counter `t` runs from 0 to `dist`, or back from `dist` to 0, by 2 px a frame, or 3
  when `|ground_vel|` is `$C00`. The top is at `x2 + 88 * sin(2t)` and at `t` below the spiral's upper end. One sine
  cycle takes 128 px of travel.
- **Phase 3.** A straight move to `(x3, y3)`.

### Launcher

- It holds a subtype 1 top at its own position and spins it.
- Once a player mounts, it sinks 1 px a frame for 16 frames. The top follows for the first 11.
- With 4 frames left it lets the top go at `$C00` in the launcher's direction, already launched. At 0 the launcher is
  gone.

### Objects that react to a rider

- A frame 2 [breakable wall](#breakable-walls) breaks when a rider rams its side.
- A `$2x` [collapsing bridge](#collapsing-bridges) breaks when a rider lands on it.
- [Sinking mud](#sinking-mud) drops the top.

## Floating platforms

`Obj_FloatingPlatform`, with the zone's own mappings. Each platform is 64 px wide and solid only from above. Riders are
carried. The low four bits of the subtype pick the movement in `FloatingPlatformIndex`.

| Type | Movement |
| --- | --- |
| 0, stationary | Dips up to 4 px while stood on, with sine easing. The angle in `$3A` rises by 4 a frame to `$40`, then falls back. |
| 1, horizontal | `x0 + O($0A)`, up to 63 px. |
| 2, horizontal | `x0 + O($1E)`, up to 127 px. |
| 3, vertical | `y0 - O($0A)`, so it rises up to 63 px. |
| 4, vertical | `y0 - O($1E)`, so it rises up to 127 px. |

`O(n)` is the high byte of `Oscillating_table + n`. Both of these oscillators have a 360-frame period. An X-flip
replaces the offset with its distance from 64 or 128. The offset always runs from 0 to the maximum, not to both sides of
the placement. Marble Garden places no other type, and none of these fall.

## Swinging platforms

`Obj_MGZSwingingPlatform`.

- The platform is 48 px wide and solid only from above. It hangs 80 px from its pivot, with four chain links at 16 px
  steps.
- The angle starts at the subtype and turns by 1 a frame, or -1 when X-flipped. One turn takes 256 frames. Angle 0
  points right and `$40` points down.
- A Y-flipped platform draws an empty pivot frame (`loc_3406E`), so platforms that share a pivot can show it once.

## Triggers and trigger platforms

`Level_trigger_array` holds 16 one-byte triggers. The low four bits of a trigger's or platform's subtype pick one. Head
triggers, dash triggers and the [Tunnelbot](#tunnelbot) set them. `Clear_Switches` clears them at the act switch.

### Head trigger

`Obj_MGZHeadTrigger`. A stone face that takes three hits.

- **Arrow.** While the player is within `$C0` px in front of the face, from `$80` above to `$40` below it, the eyes take
  aim. The arrow leaves 56 frames later, and the face is ready again after another 24. The arrow (`loc_34518`) flies
  straight at `$400`, hurts, and plays `sfx_LevelProjectile`.
- **Hits.** Only an attacking player can hit it. Any other touch hurts the player. After a hit its collision is off for
  60 frames. The first two hits play `sfx_BossHit` and throw a spark.
- **Third hit.** The face explodes and sets its trigger for good. A face that loads with its trigger set is already
  destroyed.

### Dash trigger

`Obj_MGZDashTrigger`. A wheel that a spin dash turns.

- It is solid with a sloped top (`sub_1DD0E`, height map `byte_25F0E`).
- A player who touches it in the spin dash animation starts a 60-frame timer. While it runs the trigger is set each
  frame. At 0 the trigger is cleared, so it holds only while the wheel spins.
- Anyone standing on it is flung at 7 px a frame, away from a point `$10` to the side of its centre and `$10` below
  (`sub_25EA6`). This plays `sfx_SmallBumpers`.
- The wheel turns forward, or backward when the player's facing and the trigger's flip agree.

### Trigger platform

`Obj_MGZTriggerPlatform`. Solid on every side. The high four bits of the subtype pick a row of `byte_34568`.

- **Slab** (0, `loc_34600`), 128 x 60 px. It moves 2 px sideways on each frame its trigger is set. After 64 such frames
  it is removed and never reloads. It stops if the trigger clears, but every placed slab uses a head trigger, which
  stays set.
- **Pillar** (1 or 2, `loc_3466E`), 64 x 128 px. The first frame its trigger is set latches it. It then moves 1 or 2 px
  a frame for 64 frames, down or, when X-flipped, up.
- Both shake the screen while they move and write 0 to `Screen_shake_flag` when they finish. During a [quake](#quakes)
  that has no effect, because `MGZ2_ScreenEvent` sets the flag again every frame.
- **Reload** (`loc_345E0`). A pillar that loads with its trigger already set starts at the end of its move, still and
  without a shake. `s3.asm` has no such check and replays the move.

## Other level objects

### Breakable walls

`Obj_BreakableWall`, Marble Garden branch `loc_213D6`. The low four bits of the subtype are the frame.

A broken wall throws 20 pieces away from the player (`word_219DA` flies right, `word_21A2A` left). Each piece falls by
`$70` a frame and is deleted off screen. The wall plays `sfx_Collapse`. The player keeps the `x_vel` from before the
push.

- **Subtype 0** (`loc_21568`). It breaks when a player rolls into its side at `$480` or more. Super Sonic breaks it on
  any side contact, and so does Knuckles. Sonic must be pushing the wall unless he has a fire shield. `s3.asm`
  tests the fire shield before Knuckles, so there a Knuckles with one has to roll into it at speed too.
- **Frame 2** (`loc_2172E`). It breaks only when a top rider rams its side, whoever the character is. The solid contact
  sets bit 6 of `status_tertiary`, and the wall clears it on the same frame. The top therefore never sees the hit and
  rolls on. `sub_217EE` moves a rider on the left side 8 px further left.
- **Subtype `$10`** (`loc_21818`). Only Knuckles breaks it, on any side contact or while gliding (`loc_218EE`). `s3.asm`
  needs him to push.

### Collapsing bridges

`Obj_CollapsingBridge`, Marble Garden branch `loc_20752`. Solid only from above. The high four bits of the subtype pick
the kind. A broken bridge clears its respawn bit, so it is whole again when it reloads.

**Kinds 0 and 1** differ in width and in the number of fragments.

- The collapse starts `(subtype & $F) * 16 + 8` frames after a player first stands on the bridge, and plays
  `sfx_Collapse`.
- Each fragment waits its own delay and then falls under `MoveSprite` gravity. The delays are in `byte_20DA9` and
  `byte_20DE9`. If the player stands left of the centre, the flipped tables `byte_20DC9` and `byte_20E01` are used, so
  the collapse always runs away from the player.
- A standing player drops when the fragment under their 16 px column falls (`Check_CollapsePlayerRelease`).

**Kind 2** is the top rider's floor (`loc_209D0`). It has no delay. It bursts when a player lands on it while riding a
[top](#spinning-tops), which it reads from the sign of `status_tertiary`. Its 32 pieces fly up and out (`word_20A76`)
and fall by `$18` a frame. [_rider_solids](NOTES.md#_rider_solids) has the exact landing test.

### Sinking mud

`Obj_SinkingMud`. Invisible, since the mud itself is level art.

- The half width is `subtype * 8` px. The surface starts `$30` above the object.
- While a player stands on it the surface sinks 1 px a frame. After 48 frames it runs `Kill_Character`. Otherwise it
  rises by 2 px a frame back to the start.
- Walking onto the next mud copies the depth, so changing patches doesn't help. Jumping or walking off does.
- Each player sinks at their own depth. Competition mode uses half the depth and never kills.
- A top whose rider stands on mud is dropped.

### Twisting loop

`Obj_MGZTwistingLoop`. An invisible trigger, `subtype * 16` px tall, that carries player 1 down a pillar in a spiral.
Its player 2 code can't be reached.

**Entry** (`sub_33CAC`)

- The player must be on the ground on a vertical wall (`angle & $7F` is `$40`), within `y_radius + $24` px across and
  less than 32 px below the loop's top.
- The player is then attached with `object_control` bits 6 and 1. The starting phase is `$80` on the left side and 0 on
  the right. The walk animation starts, which `s3.asm` doesn't do.

**Ride** (`loc_33D8A`)

- `|ground_vel|` is held between `$400` and `$C00`.
- The offset below the top grows by 0.75 of `y_vel` a frame.
- `theta = (offset * $155) >> 8` plus the phase, which is one turn every 192 px.
- `x = loop.x + cos(theta)/8 + y_radius * cos(theta)/256` with a cosine of up to 256, so the player circles at 32 px
  plus their own radius. `y = loop.y + offset`.
- The player is drawn in front of the pillar while `theta` is below `$80`. The twirl frame comes from `theta` through
  `byte_33F6C`.

**Exit** (`loc_33E7A`)

- At the bottom the player walks on. An X-flipped loop puts them on the opposite wall.
- A, B or C jumps off sideways, away from the pillar, at `x_vel` `$800` and `y_vel` -`$200`. For 8 frames the loop moves
  the player itself, with `$38` gravity, and then gives control back.

Unlike Hydrocity's twisting loop, this one has no entry table or stage scripts. It is one spiral of fixed height.

### Smashing pillar

`Obj_MGZLBZSmashingPillar`.

- It falls with an acceleration of `$80` until it has moved `subtype * 8` px, plays `sfx_Crash` if it is on screen, and
  rises by 1 px a frame. It falls again at once. Every pillar in this zone travels 80 px, so a cycle takes 100 frames.
- Touching the bottom face hurts (`sub_24280`).
- The crush comes from the [hurt block](#hurt-blocks) placed under it, not from the pillar.

### Hurt blocks

`Obj_InvisibleHurtBlockVertical`. The high four bits of the subtype give the width and the low four the height, each
`(n + 1) * 16` px. The top kills by default, both sides kill when X-flipped, and the bottom kills when Y-flipped. It
calls `Kill_Character` through `sub_1F734`, so invulnerability doesn't help.

### Moving spike platform

`Obj_MGZMovingSpikePlatform`. Solid on every side.

- It moves 1 px a frame between 80 px left and 80 px right of its placement, starting right, or left when X-flipped. Its
  y also follows the oscillator `O($12)`, which runs from 0 to 62 px down in 252 frames.
- Its sides hurt (`sub_24280`), except for a band at the top.

### Swinging spike ball

`Obj_MGZSwingingSpikeBall`. The ball hurts. It hangs 80 px from its pivot, with four links at 16 px steps.

- **Subtype 0** circles edge-on. The angle turns by 2 a frame, or -2 when Y-flipped, and only x moves:
  `x = pivot.x + cos(a) * 80`. The ball is drawn behind its chain while the angle byte is `$80` or more.
- **Other subtypes** circle in depth, and only y moves: `y = pivot.y + cos(a) * 80`. The angle word starts at `$8000`
  with a velocity of `$100`. Each frame the velocity changes by `$10` toward angle 0. It never reaches 0, so the ball
  keeps circling instead of swinging back. A turn takes about 99 frames and is fastest through angle 0. The exact state
  only repeats after 6,500 frames.
- `sfx_SpikeBalls` plays twice a turn while the ball is on screen.

### Signs, hidden monitors and special stage rings

- **`Obj_StillSprite`** is decoration with no collision. Its four Marble Garden subtypes are arrow signs that point
  left, right, up and down.
- **`Obj_HiddenMonitor`** stays invisible and untouchable until the end sign lands (`Obj_HiddenMonitorMain`).
  - If the sign lands from `$E` px left to `$E` px right of the monitor, and from `$80` above to `$40` below it, the
    monitor pops up at `$500` and becomes a normal one. This plays `sfx_BubbleAttack`. It also clears the sign's landed
    bit, so the sign goes back up.
  - If the sign lands anywhere else, `sfx_GroundSlide` plays and the monitor stays hidden for good.
  - `s3.asm` draws the waiting monitor and reads a sign that may not exist yet. `sonic3k.asm` fixes both.
- **`Obj_SSEntryRing`** uses its subtype as a bit number in `Collected_special_ring_array`. A ring whose bit is set is
  deleted when it loads. The engine runs these rings ([game-wide systems](../README.md#game-wide-systems)).

## Badniks

### Bubbles

`Obj_BubblesBadnik`.

- It drifts at `$80`, left by default and right when X-flipped. `Swing_UpAndDown` bobs it over about 127 px, with a top
  speed of `$100` and an acceleration of 2.
- It hurts while its spikes are out (frame 4). Otherwise it is a normal enemy.
- It alternates between two scripts. The patrol (`byte_8844D`) has the spikes out for most of its time. The dip
  (`byte_8843E`) keeps them in, and `sfx_ChainTick` plays as it opens. The patrol hands over when the bob's speed
  reaches 0 on the way down.
- It turns round only during the dip, on each reversal of the bob.
- The whole motion repeats every 1,020 frames.

### Tunnelbot

`Obj_Tunnelbot`. It uses the [miniboss](#miniboss)'s body and drills (`ObjDat_Tunnelbot`).

1. It bobs until the nearer player is within `$60` px across.
2. The drills spin up (`Animate_RawGetFaster`, `byte_88B73`).
3. It rises by 1 px a frame until it reaches the ceiling.
4. It drills in for 192 frames and shakes the screen. Its y moves by -2 and +1 on alternate frames. Every 8 frames it
   plays `sfx_Rumble2` and drops a harmless rock (`sub_88A32`).
5. It sets trigger 8 and is deleted.

Its `collision_property` is `$FE`, so it takes 254 hits and in practice can't be killed. Each hit flashes and plays
`sfx_BossHit` (`sub_88A62`). The drills hurt.

### Spiker

`Obj_Spiker`.

- **Body.** It rises 8 px while the nearer player is within `$40` px across, and sinks again when they leave.
- **Cap.** A spring on top of the body, not a hurt box. Landing on it stops the player's fall, plays `sfx_Spring` and
  starts the bounce (`byte_88E4A`), which launches the player upward at `$600` two frames later. The cap ignores touches
  for 17 frames. Nothing can hit the body during the bounce.
- **Side shooters.** One on each side. A shooter works only while the body is up and the player is within `$40` px on
  its side (`byte_88E53`). Its shot leaves up and outward at `$200` on both axes and falls under light gravity. It plays
  `sfx_Projectile`.

### Mantis

`Obj_Mantis`, act 2 only.

- It faces the nearer player. When they come within `$40` px across, it pops up and jumps at `$600` under `MoveSprite`
  gravity. The jump is straight up and peaks at about 82 px after 27 frames.
- After landing (`ObjHitFloor_DoRoutine`) it holds still for a moment and then watches again.
- It hurts only by contact. The claw is a child sprite with no collision of its own.

## Miniboss

`Obj_MGZMiniboss`, act 1. The body is the Tunnelbot's with 6 hits.

**Start**

- It waits until the camera is inside a box around the arena (`Check_CameraInRange`, `word_8859C`).
- It then sets the camera's right and bottom bounds to the arena and fades the music into `mus_Miniboss`
  (`Obj_Song_Fade_Transition`).
- `loc_85C7E` locks the camera. The left bound follows the camera, and the top bound closes once the bottom one arrives.
  The fight starts when the camera reaches the arena.

**Cycle**

| Routine | Behavior |
| --- | --- |
| r2 | Bobs until the camera is locked. |
| r4 | The drills spin up while it bobs. |
| r6 | Rises by 1 px a frame until it touches the ceiling. |
| r8 | Drills into the ceiling for 128 frames with a continuous shake. Its y moves by -2 and +1 on alternate frames. Every 8 frames it plays `sfx_Rumble2` and drops one piece of debris (`sub_88A32`). |
| r`$A` | Out of sight for 64 frames, with no shake. |
| r`$C` | Turns upside down, moves `$40` up and takes one of eight random x positions (`word_886DA`). It drills back down through the ceiling for 128 frames, with the same shake and debris. |
| r`$E` | Drops 4 px a frame for 48 frames, or 24 when player 1 is Knuckles (`loc_88716`). With Knuckles it then skips to r`$12` (`loc_88738`). |
| r`$10` | Rises by 1 px a frame for 64 frames. |
| r`$12` | Bobs for 64 frames, turns upright and bobs for 32 more. Then back to r6. |

**Debris** (`loc_88820`). It falls under light gravity from `$20` above the screen, at a random x that starts `$40` left
of the screen and spans `$200` px, and lasts 96 frames. One in four is a spire that hurts. The rest are harmless rocks.

**Knuckles only.** `loc_8867E` also spawns a rising spike pillar (`loc_88864`) when player 1 is Knuckles. `s3.asm` tests
`_unkFA80+1` for this and for the shorter drop, and nothing in it ever sets that byte.

**Hits.** Standard boss touch, with 32 frames of invulnerability, a palette flash and `sfx_BossHit`.

**Defeat** (`loc_88AB4`)

- The shake and the timer stop, the score gains 1,000, and explosions run for 64 frames (`BossDefeated`). Five pieces
  fly off the body.
- A helper (`loc_887DA`) pushes the camera right by 1 px a frame until it reaches the arena's bound.
- `Obj_EndSignControl` waits 2 seconds and drops `Obj_EndSign` at the boss's x. The landing can reveal a
  [hidden monitor](#signs-hidden-monitors-and-special-stage-rings).
- `s3.asm` waits in `Wait_Draw` instead and doesn't push the camera. It fades the music in `Obj_EndSignControl` and
  brings the level music back as the sign drops, and so does the port.
- After the results, `Change_Act2Sizes` eases the camera bounds out to act 2's size.

## Act switch and act 2 events

**Act switch**

- The results object sets `Events_fg_5` (`loc_2DBDE`). `MGZ1BGE_Normal` then queues act 2's art.
- Once the art is loaded, `MGZ1BGE_Transition` sets act 2, clears the object managers, `Boss_flag`, `Respawn_table_keep`
  and the triggers, and loads act 2's level, solids and palette.
- It then shifts the players, the objects, the camera and its bounds into act 2's coordinates. The
  [README](../README.md) covers the port's switch.

**End boss arena** (`MGZ2_Resize`). When the camera nears the end of the act at the arena's height, the routine locks
its y and its right bound. Going back undoes this. When the camera reaches the right bound, the left bound locks too and
`Obj_MGZEndBoss` appears. `MGZ1_Resize` falls through into this routine, which is a bug. A `FixBugs` build returns
instead.

### Quakes

`MGZ2_QuakeEvent`. Three places in act 2 (`MGZ2_QuakeEventArray`), each used once.

1. Entering the place's box sets the camera's lower bound and one side bound. The first quake drives the player right
   and the other two left. Leaving the way they came undoes it.
2. The second quake then locks the camera's top bound as well (`loc_515B4`), so the screen holds vertically. After the
   fight that bound eases back by 2 px a frame.
3. When the camera reaches the side bound, the screen locks, a continuous shake starts and the
   [drilling Robotnik](#drilling-robotnik) appears. He is X-flipped at the second and third places.
4. When he leaves, the side bound opens. The lower bound opens once the player has moved on.

`MGZ2_ScreenEvent` sets `Screen_shake_flag` again every frame while `Events_fg_0` is set. Only the end of the first
[chunk event](#chunk-events) and the end of the [rising floor](#rising-floor) clear it, so after the second and third
quakes the shake lasts until the floor's crash.

### Drilling Robotnik

`Obj_MGZ2DrillingRobotnik`. He uses the [end boss](#end-boss)'s body with 255 hit points, so he can't be killed. He only
moves vertically.

1. The music fades, and `mus_EndBoss` starts after 2 seconds.
2. He bursts out of the floor with `sfx_Collapse`, at `$800` upward and slowing by `$40` a frame. Ten rocks
   (`loc_6CF9E`) fly off just before he comes into view, under light gravity.
3. He bobs for six turns (`Swing_UpAndDown_Count`), or until he is hit once.
4. He flies up at `$400` for 128 frames and through the ceiling, which throws more rocks.
5. He leaves (`loc_6C200`). `Boss_flag` clears, the level's music, art and palette come back, and `Child6_IncLevX` or
   `Child6_DecLevX` opens the camera bound.

Hits go through `MGZ2_SpecialCheckHit`, with a 32-frame flash and `sfx_BossHit`.

### Chunk events

`MGZ2_ChunkEvent`. In three places in act 2 a part of the level breaks up when the player reaches it. The first one also
needs a quake's continuous shake.

- Every 7 frames `MGZ2_ModifyChunk` copies the next images from `MGZ2_QuakeChunks` over two chunks, in the order of
  `MGZ2_ChunkReplaceArray`. This takes 23 steps. `MGZ2_ScreenRedrawArray` picks the rows to redraw at each step.
- The chunks change everywhere they are placed in the act.
- The end of the first event stops the shake and opens the camera's left bound. Once the player is far enough right, the
  original chunks come back and the events arm again. The other two events open the right bound when they end.

### Rising floor

`MGZ2_BGEventTrigger` and `Obj_MGZ2BGMoveSonic`. Late in act 2 the background plane becomes the ground.

- In the start area the background switches to mode 8 and `Background_collision_flag` turns on.
  [_act2_plane](NOTES.md#_act2_plane) has the formulas.
- When the player is deep enough and far enough right, the camera's left bound locks and the floor starts to rise. It
  rises by a fraction of a pixel a frame, then by 1 px a frame near the end. Both players are carried by the same
  amount.
- It ends with `sfx_Crash` and a 14-frame shake.
- Leaving through the top near the end switches to mode `$C`, where the clouds stop. Going back left near the start
  returns to mode 0.

## End boss

`Obj_MGZEndBoss`, act 2, 8 hits. `$46` marks this instance and keeps its last hit point until phase 2, so phase 1 can't
kill it (`MGZ2_SpecialCheckHit`). The drill's tip hurts, and so do the two rocket flames, which are drawn on alternate
frames. The drill angle counts from 0 (left) through 4 (down) and 8 (right) to `$C` (up).

### Phase 1

1. The music fades, and `mus_EndBoss` starts after 2 seconds.
2. The boss descends at `$80` for 192 frames and bobs for 64.
3. The drill turns from up to down, by 2 every 4 frames, and spins for 96 frames.
4. It dives at `$400` until it hits the floor (`loc_6C4BE`). This plays `sfx_BossHitFloor`, turns the death plane off,
   starts the [collapse](#collapse) and creates `Obj_MGZ2_BossTransition`.
5. It waits 64 frames, rises by 4 px a frame for 24 and waits 128 more without bobbing.
6. The drill turns to the left. After 64 frames the boss rises by 4 px a frame for 32 more.

The body also has a chain punch, but the boss in Sonic's game never sets the flag for it.

### Collapse

`MGZ2SE_Collapse` and `MGZ2_LevelCollapse`.

- A 20-frame shake comes first, then a continuous one while the floor falls. `Events_bg+$16` mutes the rumble from here
  on.
- The arena floor's chunks are cleared, and the floor falls as ten columns. Each has two invisible solids
  (`Obj_MGZ2LevelCollapseSolid`), so a player can stand on it while it falls.
- A column starts after its own delay (`MGZ2_CollapseScrollDelay`), gains `$500` (16.16) a frame and stops after `$2E0`
  px. `sfx_BigRumble` plays every 16 frames.
- When all ten have stopped, the chunks above are cleared too, the shake stops and the solids are deleted.
- `MGZ2SE_MoveBG` then scrolls the background on its own. It gains `$800` (16.16) a frame up to 5 px a frame, so the
  scene seems to fly.

[prepare_collapse](NOTES.md#prepare_collapse) covers how the port cuts the columns.

### Tails' rescue

`Obj_MGZ2_BossTransition`, in Sonic's game. For Tails alone see [tails_alone](NOTES.md#tails_alone).

**Catch**

- An anchor sits just below the screen. Sonic is held there if he falls past it.
- If Tails is off screen, he is moved to the anchor and idles there (CPU routine `$12`). Once 360 frames have passed and
  Sonic is off screen, Tails takes him (`loc_140CE`, `sub_1459E`). He flaps every 8 frames until he is `$90` below the
  top of the screen. After that the player steers (CPU routine `$18`).

**Flight** (`Tails_Move_FlySwim`)

- Left and right steer. Tails flaps by himself every `$58` frames, every `$20` with Up held and every `$C0` with Down
  held.
- A flap gains `$20` a frame upward for up to 30 frames, as long as `y_vel` is at least -`$100`. Gravity is 8 a frame
  otherwise.
- He stops rising `$10` below the camera's top bound.
- Sideways he gains twice `Acceleration_P2` a frame, up to `Max_speed_P2`.

**Carry** (`Tails_Carry_Sonic`)

- Sonic hangs `$1C` below Tails and copies his velocity and facing. His own level collision still runs.
- He lets go when he is hurt, lands (`y_vel` -`$100`), touches a wall or is taken by another object.
- A, B or C jumps off at `y_vel` -`$380`, plus `$200` sideways with a direction held. Tails can't catch him again for 18
  frames, or 60 with a direction.
- Tails catches Sonic again when Sonic is within `$10` px across and `$20` to `$30` px below him (`sfx_Grab`).
- If Sonic falls off the screen, the catch at the anchor runs again.

### Phase 2

The boss can now die (`loc_6C598`).

1. It backs in from the right, about 1 px a frame with a bob, until it is hit or the player passes it. Then it leaves to
   the right at `$200`.
2. It plays `sfx_BossZoom` and waits 160 frames (`loc_6C614`). A scaled copy of the boss (`loc_6CFF4`, `Map_ScaledArt`)
   flies through the background and grows a step every 4 frames. `byte_6D708` picks one of three flight paths in a fixed
   order.
3. After 32 more frames the boss comes back (`loc_6D710`) from the left, from below or from above, to match the path,
   with its drill pointing ahead.
4. It spins the drill and crosses the screen for 256 frames. Then it goes back to step 2.

A hit gives 32 frames of invulnerability, a flash and `sfx_BossHit`.

### Defeat

- At 0 hits (`loc_6D60A`) the timer stops and the score gains 1,000. Three pieces fly off (`loc_6C2BE`).
- `sonic3k.asm` fades the level music back in and waits 2 seconds. `s3.asm` waits in `Wait_Draw`, fades the music out,
  waits `$7F` frames and then restores the level music. The port follows `s3.asm`.
- An upside-down `Obj_EggCapsule` flies in from above (`loc_694AA`). It sweeps from side to side by 1 px a frame, eases
  to a height near the top of the screen and bobs.
- Its button (`loc_8675C`) needs a player moving up into it, either rolling or as Tails. The capsule then opens and the
  results follow.
- After the results, `loc_6D104` fades a palette line through the 16 steps of `Pal_MGZFadeCNZ` and starts Carnival Night
  act 1.

## Backgrounds, shake and tile animation

**Act 1** (`MGZ1_Deform`)

- The background doesn't scroll vertically. It only follows the shake.
- Nine hill bands scroll at `camera x * n / 64`, with `n` from 16 down to 8.
- Five cloud bands scroll at `camera x * (7 + 2j) / 128`, with `j` from 0 to 4. Each adds `j + 1` times a drift that
  grows `$500` (16.16) a frame. The last two bands are swapped.
- `MGZ1_BGDeformArray` holds the band heights.

**Act 2** (`MGZ2_BGDeform`)

- `y = (camera y - shake) * 3/16 + shake`. [_act2_plane](NOTES.md#_act2_plane) has the other modes.
- Eight hill bands scroll at 1/16 to 8/16 of the camera's x.
- Fifteen cloud bands scroll at `camera x * (2 + j) / 128`, plus a drift of `$800` (16.16) a frame that `Events_bg+$0E`
  stops. `MGZ2_BGDeformIndex` places them and `MGZ2_BGDeformOffset` shifts them.
- `MGZ2_BGDeformArray` holds the band heights.
- During the end boss's flight the x comes from `Events_bg+$0C` instead of the camera.

**Shake** (`ShakeScreen_Setup`). A negative `Screen_shake_flag` shakes until it is cleared (`ScreenShakeArray2`). A
positive one counts down (`ScreenShakeArray`). The offset is added to the camera's drawn y. `Do_ShakeSound` plays
`sfx_Rumble2` every 16 frames of a continuous shake, unless the player is dying or `Events_bg+$16` is set.

**Tile animation** (`AniPLC_MGZ`). Two groups of tiles (`ArtUnc_AniMGZ__0` and `ArtUnc_AniMGZ__1`) animate on their own
timelines. Both stop while `Boss_flag` is set.

**Palette.** `Pal_MGZEndBoss` replaces palette line 2 while the drilling Robotnik or the end boss is out. The Robotnik
puts `Pal_MGZ` back when he leaves.

## Open questions

[Adaptations](../README.md#adaptations) has the choices the port made where the original was unclear or didn't fit.

- The pulley reads the raw pad, so it ignores control locks, and it can only be grabbed from one side. Both look
  intended, but that isn't confirmed.
- The `MGZ1_Resize` bug is harmless only if act 1's camera never reaches the end boss arena's range. Act 1's extent
  wasn't checked for this.
- With two hidden monitors under the sign, processing order decides which one appears. The port takes the first in row
  order.
- The end boss isn't hidden while its scaled copy flies. The original relies on it being off screen, and the port waits
  until it is.
- Tails' speed table and air drag during the carry weren't traced.
- The frames of Robotnik's ship and the capsule's button weren't decoded. They are only described by what they do.
