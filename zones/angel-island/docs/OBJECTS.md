# Angel Island Zone objects and events

This file describes how the original's Angel Island objects and events behave. The port follows it. It was read from the fidelity reference `reference/s3k/skdisasm/sonic3k.asm`, at the commit the [zone README](../README.md) pins, with RAM names from `sonic3k.constants.asm`. Every label is a `sonic3k.asm` label unless another file is named. Object ids resolve through `Levels/Misc/Object pointers - SK Set 1.asm`. A few deformation and bombership routines live in the Sonic 3 half of the lock-on (`s3.asm` and `Lockon S3/Screen Events.asm`), and the section says so.

- Which file and kind ports each id: [Kinds](../README.md#kinds).
- Where the port differs from the original: [Adaptations](../README.md#adaptations) and [Not modelled](../README.md#not-modelled).
- How the port's rows, states and pools are laid out: [code notes](NOTES.md).

The original's data tables (waits, slopes, touch boxes, animation scripts, offsets) are private inputs. This file names a table by its label and says what it does, but doesn't copy it.

**Conventions**
- Speeds are 8.8 fixed point: `$100` is 1 px a frame. 16.16 longs are marked as such. A tick is one 60 Hz level frame.
- Y points down, as in the original. The port stores negative original Y ([Player physics](../../../engine/README.md#player-physics)), so every source `y_vel`, `y +` or "above" flips sign there.
- "f1" means X-flip and "f2" means Y-flip. They are the layout Y word's bits 13 and 14, which `Load_Sprites` copies into bits 0 and 1 of `status` and `render_flags`.
- `MoveSprite` moves by the old velocity, then adds gravity `$38`. `MoveSprite_LightGravity` adds `$20`. `MoveSprite2` adds none. Several fragments add `$18` themselves.
- `Obj_Wait` counts `$2E` down and calls `$34` when it goes negative, so a timer of N lasts N + 1 frames.
- An `Animate_Raw` script is a delay, then frames, then a command, and each frame shows for delay + 1 frames. `Animate_RawMultiDelay` uses pairs of frame and delay. Both start with timer 0, so the first call shows entry 1. Command `$FC` restarts, `$F8` jumps, and `$F4` clears the timer and calls `$34`.
- "Respawn bit" is bit 7 of the object's `respawn_addr` entry. `Sprite_OnScreen_Test`, `Sprite_OnScreen_Test2` and `Delete_Sprite_If_Not_In_Range` delete an object whose coarse X (`x & $FF80`) is more than `$280` past `Camera_X_pos_coarse_back`. They clear the bit, so the object reloads at its layout place when the loader reaches it again. A bare `Delete_Current_Sprite` leaves the bit set, so the object stays gone until the level reloads.
- "On screen" is `render_flags` bit 7, set by the previous frame's draw.
- `collision_flags` `$00` to `$3F` is an enemy and `$80` to `$BF` hurts. The low 6 bits index `Touch_Sizes`, whose boxes are half-width and half-height. Sonic's touch box is x ±8 and y ±(`y_radius` - 3).
- `SolidObjectFull` takes `d1 = width + $B`, `d2 = height` and `d3 = height + 1` unless stated otherwise.
- In `make_art_tile(addr, pal, pri)`, palette 0 is line 1 and `pri` is the VDP priority bit. `Draw_Sprite` appends each object to its priority level, and an earlier entry wins a pixel. No Angel Island object rewrites `Player_1`'s priority. The port's side is [Draw policy](../README.md#draw-policy).
- No traversal routine tests `Player_mode` or `character_id` unless the section says so. Each runs the same code for `Player_2`. The text says "Sonic" for the player.

## Placements

Placements come from `Levels/AIZ/Object Pos/1.bin` and `2.bin`. The decoded rows, with each row's place, subtype, flips and load-at-any-y flag, are the private inputs `reference/angel-island/decoded/act1/objects.json` and `act2/objects.json`.

The source keeps every placement for every character, so Knuckles-only routes are a property of the layout. Act 2 has a second end-boss arena for Knuckles (`AIZBossKnuxDat`, `AIZ2_KnuxResize1` to `AIZ2_KnuxResize5`), with its own boss, fire log bridge, drawbridge and hidden monitors. The port drops those rows by name. The rocks beside Knuckles' Fire Breath arena stay in Sonic's run as solids, as the source runs them.

The six-hit Fire Breath, the bombership and its children, the drilling and flame children, the sign, the capsule and Knuckles are spawned by events, not placed. No badnik placement is Y-flipped or loads at any y.

---

## 1. Shared source machinery

| mechanism | source | behavior |
| --- | --- | --- |
| Off-screen wait | `Obj_WaitOffscreen` (`loc_85AD2`) | The object does nothing (no init, timers or touch) until it is first on screen. `loc_85AD2` only restores the code pointer on that tick, so init runs the tick after. If its coarse X leaves the `$280` window first, it deletes and clears its respawn bit. |
| Delete and touch | `Sprite_CheckDeleteTouch`, `loc_85088` | Outside the coarse X range the object deletes, clears its respawn bit and sets `status` bit 7. Otherwise it joins `Collision_response_list` and draws. |
| Projectile delete | `Sprite_CheckDeleteTouchXY` | The same X test, plus Y outside `[Camera_Y_pos - $80, Camera_Y_pos + $180]`. No respawn bit. |
| Child lifetime | `Child_Draw_Sprite`, `Child_DrawTouch_Sprite_FlickerMove` (`loc_849D8`) | A child checks `parent3`'s `status` bit 7 each frame. Plain children delete and flicker children scatter. `AllocateObjectAfterCurrent` puts each child after its creator, so children run in the frame that made them. |
| Enemy kill | `Touch_Enemy`, `Touch_EnemyNormal` | The enemy dies when the player is invincible or in the roll or spin-dash animation. Otherwise `Touch_ChkHurt` runs. Only the first overlapping object in list order is handled each frame. A kill sets `status` bit 7 and pays the chain: `Chain_bonus_counter` picks the `Enemy_Points` entry, kept in `objoff_3E`, and the 16th kill onward pays 10,000. The object becomes `Obj_Explosion`, and its respawn bit stays set, so it never reloads in this level life. |
| Harmful | `Touch_ChkHurt` | Invincibility ignores it. With any shield, an object whose `shield_reaction` has bit 3 bounces away at `$800` with `collision_flags` cleared. Everything else hurts and costs the shield. Rolling never protects. |
| Defeat effect | `Obj_Explosion` (`loc_1E5F6`) | `AllocateObject` makes `Obj_Animal` at the explosion, copying `$3E`, and `sfx_Break` plays. The explosion keeps the destroyed object's art priority bit (`andi.w #high_priority`). Monitors enter at `loc_1E61A` and free no animal. |
| Animal | `Obj_Animal` (`loc_2C924`, `loc_2C9E0`, `loc_2CA7C`) | `Random_Number` bit 0 picks one of the zone's pair from `byte_2C7BA`: Blue Flicky or Chicken, both on the hop routine. It faces left and doesn't move on its init frame, when it allocates `Obj_EnemyScore`. It then falls with `MoveSprite`. Once it no longer rises, `ObjCheckFloorDist` with `d1 < 0` snaps it to the floor and sets its type's speeds. The hop is `MoveSprite2` plus `$18`, a landing resets `y_vel`, and the frame toggles every 2 frames once its first timer runs out. It deletes once off screen. |
| Score | `Obj_EnemyScore`, `loc_2CD0C` | High art at priority `$80`. It starts at `y_vel` -`$300` and gains `$18` a frame from its first frame. It deletes on the frame `y_vel` reaches 0. |
| Random numbers | `Random_Number` | The routine and its seed rules are in [Random numbers](../../../engine/README.md#random-numbers). Callers read the high word (`move.w (RNG_seed).w`). |
| Clocks | `Level_frame_counter`, `Oscillating_table`, `AIZ_vine_angle` | `Level_frame_counter` clears on a level load and increments at the top of `LevelLoop`, before objects, so the first object frame reads 1. It runs on through the seamless act change. `OscillateNumDo` runs the oscillators. The two used here, `$0A` and `$1E`, both repeat every 360 frames. `AIZ_vine_angle` gains `$180` a frame after objects (`ChangeRingFrame`), sits outside the cleared RAM and is never reset. |

---

## 2. The hollow tree and its reveal

### `Obj_AIZHollowTree` (03)

**Labels.** `Obj_AIZHollowTree`, `loc_1F752`, `sub_1F7B8`, `sub_1F7CE`, `loc_1F85C`, `loc_1F88C`, `AIZTree_FallOff`, `loc_1F8FE`, `AIZTree_SetPlayerPos`, `AIZTree_PlayerFrames`, `RideObject_SetRide`.

The object has no mappings and never draws. `width_pixels` only sizes the range test, and `Delete_Sprite_If_Not_In_Range` runs every frame. Player 1's state is `$30.l`, a 16.16 climb called `w` below. `$38` is the camera-release countdown. `tx` and `ty` are the tree's place, `px` and `py` Sonic's.

**Capture** (`sub_1F7CE`, standing bit clear). All of these must hold:
- He is grounded and `object_control` is 0.
- `0 <= px + 16 - tx < $40` and -`$5A <= py - ty <= $A0`.
- `x_vel >= $600`. The test is signed, so he must move right at 6 or more.

`RideObject_SetRide` then puts him on the object with angle 0, `y_vel` 0 and `ground_vel = x_vel`. `w` starts at 0. `object_control` bits 6 and 1 turn off the wall check and `Animate_Sonic`. Bit 0 stays clear, so `Sonic_MdNormal` still runs acceleration, friction, jump and roll. The capture allocates `Obj_AIZ1TreeRevealControl`, sets both camera X bounds to centre the screen on the trunk, and loads `$38` with `$3C`.

**Ride** (`loc_1F85C`, every frame while standing):
- `|ground_vel| >= $600` and grounded: while `0 <= py - ty + $90 <= $130`, run `AIZTree_SetPlayerPos`. Otherwise fall off. The upper exit comes once `w > $480`.
- `|ground_vel| >= $600` and airborne (he jumped): keep his x inside the trunk, with `x_vel` `$400` pointing back in from either edge, then fall off.
- `|ground_vel| < $600`: fall off if `w >= $400`. Otherwise run one last `AIZTree_SetPlayerPos`, then fall off.

**`AIZTree_SetPlayerPos`** runs only while he is on the object:
- `w += ground_vel << 8`. A negative `w` falls off.
- At `w >= $400` the camera bounds go back to the level's.
- `x = tx + hi16(sin((w >> 1) & $FF) × $7000)`: radius 112, two turns per `$400`.
- `y = ty + $90 - (w >> 2)`: 256 px per `$400`.
- Each velocity is the step `<< 8`.
- `mapping_frame = AIZTree_PlayerFrames[(w >> 1) / 11]`.

**`AIZTree_FallOff`** makes him airborne and off the object, clears the roll and `object_control` bits 6 and 1, resets his radii, and halves `x_vel` and `y_vel` (arithmetic). `flips_remaining` is 0 and `flip_speed` 4.

**Camera release** (`loc_1F752`, not standing and `$38 > 0`). `$38` counts down, and at 0 both bounds snap to the level's. Until then each bound snaps back once Sonic is on its side of the trunk, and otherwise steps 4 px a frame.

**Timing.** Holding Right keeps Sonic at his Sonic 3 top speed, `$600`. Releasing it lets friction drop him under `$600` on the next frame, which ends the ride.

### The reveal

**Labels.** `Obj_AIZ1TreeRevealControl`, and in `Lockon S3/Screen Events.asm` `AIZ1_ScreenEvent`, `AIZ1SE_ChangeChunk1`-`4`, `AIZ_TreeReveal` and `AIZ_TreeRevealArray`.

**Driver** (`Obj_AIZ1TreeRevealControl`, one per capture). Each frame `$2E` counts down from 0 and `d = (($480 - py) >> 3) + 3`, an unsigned word shift. If `d >= Events_fg_4`, `Events_fg_4` increments. Otherwise it increments only when bit 0 of `$2F` is set, which is every other frame. From its second frame the driver deletes once `Events_fg_4` reads 0.

**Consumer** (`AIZ1_ScreenEvent`, after objects). It does nothing while `Events_fg_4` is 0.
- Once `Camera_X_pos >= $2D30` or the count reaches `$39` (57), `AIZ1SE_ChangeChunk1` falls through the other three, swaps all four chunk rows and clears the count.
- Before that, rows swap from the bottom up as the count passes each row's threshold. `AIZ_TreeReveal` draws pairs of 8 px tile rows of the revealed chunks through the masks in `AIZ_TreeRevealArray`, and moves up 16 px every second count.
- Each `ChangeChunk` copies a pair of hidden layout chunks over the trunk's. The swap lasts until a level reload.
- The collision of each source and target pair is the same except for flip bits on full blocks, so the reveal is only visual.

A count of 0 means both "not started" and "done", so the port keeps a separate done flag. The intake builds the 57 cumulative states as `tree-reveal-1` to `tree-reveal-57`. The reveal has no sound, water or palette logic.

---

## 3. Vines

### `Obj_AIZRideVine` (06, the zipline vine)

**Labels.** `Obj_AIZRideVine`, `sub_21D00`, `loc_21CB8`, `loc_21CD0`, `loc_21D28`, `loc_21D4C`, `loc_21DF2`, `loc_21DC2`, `loc_21E14`, `loc_21E6C`, `loc_21EAC`, `loc_21EC4`, `loc_21EEE`, `loc_21F0A`, `loc_21F38`, `loc_21F52`, `loc_21F80`, `loc_21FBE`, `loc_21FE8`, `loc_22014`, `sub_22040`.

**Art.** `Map_AIZMHZRideVine`. A link's frame follows its angle. The handle and the pulley have their own frames. The breaking pulley switches to `Map_AnimatedStillSprites`.

**Subtype.** `(subtype & $7F) × 16` is the travel, so `$46 = x + travel`. Bit 7 makes the pulley break off at the end.

**Children** (`AllocateObjectAfterCurrent`). Link 1 (`loc_21F80`) sits at the parent. Links 2 to 4 (`loc_22014`) follow through `sub_22040`, and the handle hangs off link 4. `sub_22040` places each child 16 px from its predecessor along `a = (p.angle_hi + 4) & $F8`:
- `dx = (-sin(a) + 8) >> 4` and `dy = (cos(a) + 8) >> 4`, so angle 0 hangs straight down.
- A link's frame is `(angle_hi + 4) >> 3`.
- Link k's angle is `link1.angle + (k - 1) × $3A`, so the chain bends more toward its end.

| state | label | behavior |
| --- | --- | --- |
| idle | `loc_21D28` | Waits for the handle's grab byte. Then the slide starts and link 1's sway restarts from 0. |
| slide | `loc_21D4C` | `x += 8` and `y += 2` a frame until `x >= $46`. Then the pulley breaks (bit 7) or the end spin starts. |
| break | `loc_21DF2` | The pulley keeps the slide's speed and falls with `MoveSprite`, animated. Once it is off screen, its x moves far out of range so the range test deletes the whole vine. At the switch each holder's byte becomes `$81`, a forced release. |
| end spin | `loc_21E14` | Link 1 copies the parent's angle and `$3A` is 0, so the chain is rigid. The handle's `$30` is 1. The angle turns by `$400 - 2 × abs(angle_hi)` a frame. Once nobody holds on and `(angle_hi + 8) & $FF < $10`, it settles. |
| settle | `loc_21E6C` | A damped pendulum on `$42` with velocity `$44` and acceleration `$38.hi`. Each half swing (a sign change of `$42.hi`) applies `vel -= vel >> 4` and lowers `$38` by `$40`. At `$C00` it changes to the idle sway. While settling the angle is `$42`, `$3A = $42 >> 3` and the handle's `$30` is 2. |
| end sway | `loc_21F0A` | `angle = $3A = min(sin($38.hi) × 4, $3FF)` and `$38 += $200`. The vine stays at its end x. |

Before the end, link 1 sways on its own. Idle, `$38 += $200` and `$3A = min(sin($38.hi) × 4, $3FF)`. Sliding, `$38 += $100` and `$3A = sin($38.hi) × 8`.

**Range.** `loc_21F38` tests it. Out of range the vine deletes its children and itself and clears the respawn bit (`loc_21F52`), so it reloads at its start.

### `Obj_AIZGiantRideVine` (0C)

**Labels.** `Obj_AIZGiantRideVine`, `loc_223D2`, `loc_223EA`, `sub_2241A`, `loc_22442`, `loc_2245C`, `loc_2248A`, `loc_224BC`, `loc_224E8`, `loc_224FE`, `loc_2251E`, `sub_2254A`, and the handle's `loc_2257E`.

- `subtype & $F` is the number of links and `subtype & $F0` the phase, link 1's `$42`. The children are the static anchor (`loc_22442`), link 1 at the anchor (`loc_2248A`), the other links (`loc_2251E`, with `sub_2254A`'s 16 px geometry) and the handle, 16 px past the last link.
- Link 1's `angle = sin(AIZ_vine_angle.hi + phase) × $2C`, about ±62°, and `$3A = angle >> 3`. Link k's angle is `angle + (k - 1) × $3A`. All giant vines share the clock and differ only by phase. The period is `$10000 / $180`, about 170.67 frames.
- `loc_224BC`, a damped mode, runs only when the top byte of the code pointer is not zero. No writer exists, so it is dead code.
- The handle's `$30` is never set, so it always uses the hang pose and the half-displacement jump, and always draws.
- `loc_22442` deletes the chain and clears the respawn bit out of range.

### The handle (`Obj_AIZRideVineHandle`, `sub_220C2`, both vines)

**Labels.** `Obj_AIZRideVineHandle`, `sub_220C2`, `loc_22136`, `loc_2215C`, `loc_2217E`, `loc_22190`, `loc_221EC`, `loc_22224`, `loc_22258`, `loc_222F4`, `byte_22248`, `byte_222D4`, `byte_222E4`, `sub_2219E`.

Each frame the handle repositions with `sub_22040`. When x or y changed, it keeps the previous one in `$42` or `$44`. It draws unless a player holds it with `$30` set. Player 1's grab byte is `$32` and his cooldown `$34`. `hx` and `hy` are the handle's place.

**Free** (`loc_222F4`). The cooldown counts down first and blocks a grab. He grabs when `0 <= px - hx + 16 < $20`, `0 <= py - hy < $18`, `object_control` is 0 and he is not hurt or dead. There is no airborne test. The grab clears his velocities and `spin_dash_flag`, hangs him `$14` under the handle, sets `object_control` 3 (touch stays live) and plays `sfx_Grab`.

**Held**, in this order:
1. Off screen, hurt or dead: release (`loc_22190`). `object_control` and the byte clear, and the cooldown becomes `$3C`.
2. Byte `$81`, the pulley broke (`loc_2217E`): he leaves airborne at `x_vel $300`, `y_vel $200`, without a roll.
3. A, B or C pressed: release and launch. `loc_22136` makes him airborne in a jump roll.
   - In the end spin (`$30 = 1`, `loc_2215C`), `x_vel = cos(a) << 3` and `y_vel = sin(a) << 3`, with `a` link 4's angle. That is 8 px a frame along the link.
   - Otherwise `x_vel = (hx - $42) << 7` and `y_vel = (hy - $44) << 7`, half the last step. A held Left or Right replaces `x_vel` with `$200` that way. Then `y_vel` gains -`$380`.

**Posing.** With `$30` 0 (`loc_221EC`) he hangs `$14` under the handle on frame `byte_22248[((a ^ facing) + 8) >> 4]`, with the angle negated facing left. With `$30` set (`loc_22258`) his whole body spins: frame `byte_222D4[((a + $10) >> 5) × 2]`, at the handle plus an offset from `byte_222E4`, with dx negated facing left.

`sub_2219E` is a debug cheat on a hanging player 1. The port leaves it out.

### `Obj_AIZ1ZiplinePeg` (0A)

`loc_1E7DC` with `Map_AIZ1ZiplinePeg`. It has no behavior past `Sprite_OnScreen_Test`. It marks the end of act 1's ride vine.

---

## 4. Platforms and floors

### `Obj_CollapsingPlatform` (04, Angel Island branch)

**Labels.** `Obj_CollapsingPlatform`, `loc_20594`, `sub_205B6`, `ObjPlatformCollapse_CreateFragments`, `ObjPlatformCollapse_SmashObject`, `GetFragmentsSpriteProperties`, `FragmentsDrawAndPlaySfx`, `loc_205CE`, `loc_205DE`, `sub_205FC`, `loc_20620`, `SolidObjectTopSloped2`. Tables: `byte_20CB6` (fragment waits) and `byte_20E9E` (slope).

- Act 1 draws `Map_AIZCollapsingPlatform` and act 2 `Map_AIZCollapsingPlatform2`. The subtype is the frame.
- **Solidity.** `SolidObjectTopSloped2` with `d1 = $3C`. The index is `i = (px - x + 60) >> 1`, and the surface is `y0 - byte_20E9E[i]`. An f1 platform mirrors the index. The landing test flips before the shift, as `119 - dx`. The rider moves with the platform's dx.
- **Latch.** Any standing bit latches `$3A` (`loc_20594`), and stepping off doesn't cancel it. `$38` then counts down from 7, and the platform smashes on the frame it reads 0.
- **Smash.** The frame gains 2, and each piece of the new frame becomes an object. Piece 0 is the parent. Each piece copies the position, flips, priority and size, and takes the next `byte_20CB6` byte as its wait. An f1 platform mirrors the positions but not the waits. `FragmentsDrawAndPlaySfx` clears the respawn bit and plays `sfx_Collapse`.
- **Fall.** The parent stays solid for its own wait (`loc_205DE`), then `sub_205FC` drops any rider. Pieces wait, fall from rest with `MoveSprite` (`loc_20620`) and delete once off screen.
- An intact platform runs `Sprite_OnScreen_Test`. A broken one reloads intact once its x leaves the window and comes back.

### `Obj_FloatingPlatform` (51, Angel Island rows)

**Labels.** `Obj_FloatingPlatform`, `loc_255F4`, `loc_25628`, `FloatingPlatformIndex` (`Platform_Horizontal64`, `Platform_Horizontal128`, `Platform_Vertical64`, `Platform_Vertical128`), `sub_24FDE`, `loc_2500C`, `SolidObjectTop`. The size row is in `byte_254FA`.

The subtype's high nybble picks the size row. The low nybble picks the movement, with O(n) the high byte of `Oscillating_table + n`:

| nybble | movement |
| --- | --- |
| 1 | `x = x0 + O($0A)`, or `x0 + 64 - O` for f1 |
| 2 | `x = x0 + O($1E)`, or `x0 + 128 - O` for f1 |
| 3 | `y = y0 - O($0A)`, or `y0 - (64 - O)` for f1 |
| 4 | `y = y0 - O($1E)`, or `y0 - (128 - O)` for f1 |

`SolidObjectTop` carries the rider by the previous x. The platform is solid only while on screen. Its range test uses the placement x (`$44`), not the moving one.

### `Obj_AIZDisappearingFloor` (29)

**Labels.** `Obj_AIZDisappearingFloor`, `word_2A232`, `loc_2A26C`, `loc_2A2D0`, `loc_2A2D6`, `loc_2A300`, `loc_2A366`, `loc_2A36C`, `loc_2A37E`, `loc_2A394`, `Animate_SpriteIrregularDelay`, `Ani_AIZDisappearingFloor`.

The parent (`Map_AIZDisappearingFloor`) draws the floor filling and emptying, from frame 0 (empty) to 5 (full). Its child (`Map_AIZDisappearingFloor2`) is the solid surface. The intake calls the child `disappearing-floor-splash`.

- With `n = subtype & $F`, the period mask is `$32 = 2^(n + 1) - 1` and the phase is `$34 = (subtype >> 4) << max(n - 3, 0)`. Every placed row has n = 7, a 256-frame period.
- The clock is `(Level_frame_counter + $34) & $32`.
- When the clock wraps to 0, the open animation starts, and `sfx_WaterfallSplash` plays if the floor was drawn last frame. The child spawns once per cycle, on tick 8, as the parent reaches frame 5.
- The floor stays full until tick 200, then closes. The child deletes on the first frame it sees parent frame 3. Nothing shows for the rest of the period.
- A floor that loads mid-cycle, with its clock `p` in `0 < p < $C8`, starts at frame 5 with `200 - p` frames left and spawns its child on its first frame.
- The child is a `SolidObjectFull` at the parent. It steps through its frames every 4 frames and has no respawn entry. Both use `Sprite_OnScreen_Test`.

### `Obj_CorkFloor` (2A, Angel Island branch)

**Labels.** `Obj_CorkFloor`, `loc_2A41A`, `loc_2A4EC`, `loc_2A502`, `loc_2A542`, `loc_2A558`, `loc_2A570`, `sub_2A588`, `sub_2A58E`, `loc_2A5C0`, `loc_2A5D8`, `loc_2A5F8`, `loc_2A618`, `loc_2A650`, `loc_2A68C`, `loc_2A6BC`, `BreakObjectToPieces`. The piece speeds are `word_2A8B0`.

Act 1 draws `Map_AIZCorkFloor` and act 2 `Map_AIZCorkFloor2`. It is a `SolidObjectFull`, including the crush of a grounded player pushed into its bottom face.

- **Subtype not 0, break from above** (`loc_2A502`). Before the solid call it snapshots `Chain_bonus_counter` and each player's `anim`. If Sonic then stands on it and was in the ball before the contact, `sub_2A58E` bounces him at `y_vel` -`$300`, still rolling. `loc_2A5D8` puts back `Chain_bonus_counter`, which the landing had cleared, and the floor breaks. A stander who wasn't rolling does nothing.
- **Two players.** With both standing and either one rolling, both are thrown off and only the rolling one bounces.
- **Subtype 0, break from below** (`loc_2A618`). It snapshots each `y_vel`. A bottom contact gives that player his `y_vel` back, so he keeps rising. Any stander goes airborne, and the floor breaks. No ball is needed.
- **Break** (`BreakObjectToPieces`). `sfx_Collapse` plays, and the 12 pieces of frame 1 fly off to alternating sides at the `word_2A8B0` speeds. They use high-priority art. Each runs `MoveSprite2` plus `$18` and deletes off screen. The floor ends in `Delete_Current_Sprite`, so it stays broken until the level reloads.

---

## 5. Ramps and triggers

### `Obj_TwistedRamp` (0E)

**Labels.** `Obj_TwistedRamp`, `sub_24D9A`, `loc_24D88`. The tumble is `Player_JumpFlip` and `Anim_Tumble` (flip type 5, `loc_129F6`).

It never draws. It launches a player when all of these hold:
- He is grounded and `object_control` is 0.
- `0 <= px + 16 - x < $20` and -`$14 <= py - y <= $20`.
- He moves into the ramp at `$400` or more. An f1 ramp needs leftward speed.

The launch adds `$400` to his `x_vel` in that direction, sets `y_vel` to -`$700` and starts the tumble with `flip_angle` 1. `Player_JumpFlip` adds 4 a frame and stops when the angle wraps, after about 64 frames. `Anim_Tumble` shows frame `$31 + (flip_angle + $B) / $16`. A landing clears `flip_angle` and `flip_type`. The ramp's own range test clears the respawn bit.

### `Obj_AutoSpin` (26)

**Labels.** `Obj_AutoSpin`, `word_1E854`, `loc_1E85C`, `loc_1E896`, `sub_1E8C6`, `loc_1E944`, `loc_1E9B6`, `loc_1E9C0`, `loc_1E9E6`, `sub_1EA14`, `loc_1EAB0`. The player's side is `Sonic_MdRoll`, `Sonic_RollSpeed` and `SonicKnux_Spindash`. It draws only in debug mode.

| bit | meaning |
| --- | --- |
| 0 and 1 | half span `$32`, an index into `word_1E854` |
| 2 | vertical trigger, crossed in y with its span in x |
| 4 | roll only: no speed or flag writes |
| 5 | grounded players only |
| 6 | vertical only: a downward crossing grounds the player on a wall |
| 7 | the forced-roll flag is `$81` instead of 1 |

- **Side latch.** At creation `$34` is 1 if the player is already past the line. When he crosses forward, the latch becomes 1 and the forward action runs if he is within ±`$32` on the other axis. When he crosses back, the latch becomes 0 and the reverse action runs on the same test. The latch updates even when he is out of range.
- **Actions.** Forward on an unflipped trigger, or backward on an f1 one, sets `spin_dash_flag` and starts the roll. A horizontal trigger also sets `ground_vel` to `$580` in that direction. The other crossing clears `spin_dash_flag`.
- **Roll start** (`loc_1E9B6`). Unless he already rolls, he takes the roll radii, `y += 5` and `sfx_Roll`, airborne or not.
- **Forced roll.** With `spin_dash_flag` set, `Sonic_MdRoll` skips `Sonic_Jump`. With bit 7, `Sonic_RollSpeed` also skips input, friction and the unroll test, though the slope force and the ±16 cap still act. With only bit 0, a speed under `$80` resets to `$400` the way he faces. An exit crossing, a hurt landing (`loc_12344`) or death clears the flag.
- **Landing quirk.** A landing clears the roll. The next `SonicKnux_Spindash` sees the flag and, unless Down is held, releases a spin dash at `word_11CF2[spin_dash_counter]` the way he faces, clears the flag and plays `sfx_Dash`. The vertical triggers above cork floors reach this.
- `Delete_Sprite_If_Not_In_Range` unloads it, and a reload sets the latch again from his side.

The port's version is the engine's [forced roll](../../../engine/README.md#forced-roll).

---

## 6. Rocks, walls and buttons

### `Obj_AIZLRZEMZRock` (05)

**Labels.** `Obj_AIZLRZEMZRock`, `byte_1F9D0` (boxes), `loc_1FAF2`, `loc_1FACA`, `loc_1FD08`, `loc_1FF48`, `loc_20002`, `sub_20056`, `sub_200A2`, `sub_200CC`, `sub_1FBA8`, `sub_1FBAE`, `sub_1FE34`, `sub_1FF1E`, `sub_2011E`, `sub_2013A`, `loc_1FC16`, `loc_1FC24`. The piece offsets are `off_2026E` and the top-break speeds `off_202E4`. The LRZ, EMZ and competition branches never run here.

| bits | meaning |
| --- | --- |
| 4 to 6 | the frame, which picks the box in `byte_1F9D0` |
| low nybble `$F` | Knuckles-stand rock (`loc_20002`), overriding the rest |
| 2 | side break (`loc_1FD08`), overriding bits 3, 1 and 0 |
| 3 | bottom break (`loc_1FF48`), not placed here |
| 1 | pushable (ordinary routine) |
| 0 | top break (ordinary routine) |
| 7 | with bit 2: only Knuckles can side-break it |

Act 1 draws `Map_AIZRock` and act 2 `Map_AIZRock2`. An f2 row only mirrors the drawing. The rock runs `SolidObjectFull` every frame and has no touch response. Before the solid call it snapshots `Chain_bonus_counter` and the player's `anim`, `status` and speed. The break tests read those snapshots.

- **Top break.** A stander who was in the ball before the solid breaks it. `sub_1FBAE` bounces a rolling stander at `y_vel` -`$300`, and a stander who wasn't rolling just goes airborne. The chain is put back.
- **Push** (`sub_200CC`). The player must be right of the rock, pushing it, with `Status_Push` set before the solid. The first frame that qualifies moves at once. After that, rock and player move 1 px left every 17 frames and the rock snaps to the floor, up to 64 px in all. The respawn byte keeps the distance, so a reload (`loc_1FACA`) restores the offset and snaps again.
- **Side break.** On a side contact the rock breaks for Super Sonic or Knuckles. It also breaks for a player in the ball whose `x_vel` before the solid was at least `$480` and who has a fire shield or the pushing bit. `sub_1FE34` releases standers, gives him back his `x_vel` and `ground_vel`, moves him 4 px back from the rock and clears the push. The pieces fly away from him.
- **Knuckles-stand.** It breaks only under a standing Knuckles. For Sonic it is a plain solid.
- **Broken.** The parent becomes piece 0 and ends in `Delete_Current_Sprite`, so it stays broken for this level life.
- **Pieces** (`sub_2013A`). The frame sets how many there are. Side breaks take the first entries of `word_202F4` or `word_20314`, by the side he hit. The debris frames advance every 3 frames (`loc_1FC24`). Motion is `MoveSprite2`, then `y_vel += $18`. `sfx_Collapse` plays once per break.

The port adds a cue at the first rocks of each kind and lets more moves break them ([Adaptations](../README.md#adaptations), Rock cue).

### `Obj_BreakableWall` (0D, trigger walls)

**Labels.** `Obj_BreakableWall`, `loc_21340`, `loc_21568`, `sub_2165A`, `loc_21692`, `word_2193A`, `word_2196A`.

It is placed only in act 2, at the drain. `Map_AIZBreakableWall` frame `subtype & $F`. Every row has bit 7. Such a wall deletes itself at init if `Level_trigger_array` byte 0 is set. Each frame it runs `SolidObjectFull`, then deletes itself with `Delete_Current_Sprite` once byte 0 is set.

A bit 7 wall skips the break check, so **no Angel Island wall breaks for anyone**. It only vanishes on the trigger, with no sound, pieces or animation.

### `Obj_Button` (33)

`Obj_Button` and `loc_2C5BE`, which is fully solid. `loc_2C62C` is the unused top-only variant. Both rows are in act 2, use trigger index 0 and latch: bit 4 means the trigger never clears. Init adds 4 to y, and the button runs only on screen.

A stander plays `sfx_Switch` if byte 0 was 0, sets bit 0 of `Level_trigger_array` byte 0 and shows the pressed frame. The frame goes back when nobody stands on it, but the trigger stays. The trigger opens the walls above and starts the [drain](#water-event).

### `Obj_InvisibleBlock` (28, engine)

`Obj_InvisibleBlock` runs `loc_1EC6C` (`SolidObjectFull2`) and unloads through `loc_1EBAA`. Its half width is `((subtype & $F0) + $10) / 2` and its height `((subtype & $F) + 1) × 8`. It sets `status` bit 7, so there is no edge balance, and draws only in debug mode. The blocks beside the drain walls ignore the trigger.

---

## 7. Bridges and logs

### `Obj_AIZFlippingBridge` (2B)

**Labels.** `Obj_AIZFlippingBridge`, `loc_2AA56`, `sub_2AA7E`, `sub_2ABF2`, `sub_2AC08`, `loc_2AC5E`, `loc_2AA78`. The tops are `word_2AAF2` (steep) and `word_2AB72` (shallow).

- **Subtype.** Bit 7 picks the shallow bridge, which isn't placed. The low nybble plus `$10` is the number of frames. Bits 4 to 6 are the step delay. f1 reverses the rotation.
- It has one multi-sprite child of 8 segments. Segment k sits at `x - $70 + $20k` and `y + $20 - 8k`, starting on frame `2k & $F`.
- The first frame steps, then every (delay + 1) frames each segment moves one frame on, or one back for f1. `sfx_GlideLand` plays on a step while on screen if `(Level_frame_counter + 3) & 7` is 0, so it can stay silent when the steps have the wrong phase.
- **Top.** A landing (`loc_2AC5E`) needs `y_vel >= 0`, `dx = px - (x - $80)` in `[0, $100)`, feet within 16 px above the surface `y - table[dx >> 1]`, and frame 5 or more on the segment under him (`dx >> 5`). Riding (`sub_2AC08`) drops him when he leaves the span, goes airborne or his segment's frame falls under 5. Init overwrites `render_flags` with 4, so the slope never mirrors, even on an f1 row.
- The parent uses `Delete_Sprite_If_Not_In_Range` and the child `Sprite_OnScreen_Test`.

### `Obj_AIZCollapsingLogBridge` (2C)

**Labels.** `Obj_AIZCollapsingLogBridge` (log), `loc_2ADA8` (fire, bit 7), `loc_2AE70`, `loc_2AEE2`, `sub_2AFFE`, `loc_2AF70`, `sub_2AF9C`, `loc_2B452`, `loc_2AEBA` (log fragments), `loc_2AF22` (fire fragments).

The low 7 bits of the subtype are the first log's delay. The parent's total `$35` is that delay plus `$30`, and `$34` counts it down. Each bridge has 6 logs.

- **Log bridge.** `Map_AIZCollapsingLogBridge` on a `SolidObjectTop`. A stander starts the collapse with `sfx_Collapse`. Log k waits delay + 8k frames, drawn in place, then falls with `MoveSprite` and deletes off screen.
- **Release.** The parent stops calling `SolidObjectTop` and counts down. A stander on 32 px column c, counted from the left edge and mirrored for f1, is let go once `$34 <= 48 - 8c`. He is also let go at once if he leaves the span or goes airborne. At 0 (`loc_2B452`) any stander left gets anim `$1B`. The parent deletes without clearing its respawn bit, so the bridge never returns in this level life.
- **Fire bridge** (bit 7). `Map_AIZDrawBridgeFire` in high-priority art. It never reacts to standing. It collapses when `_unkFAA2` is set, which the end boss does at `loc_693DC` and undoes at `loc_691D4` (`Obj_AIZEndBossWait`). Its logs wait the same way, then burn through their frames every 4 frames while they fall.

In the port, a collapsing fire bridge shrinks its solid span as its logs fall, so a player can still land on the logs left standing.

### `Obj_AIZFallingLog` (2D)

**Labels.** `Obj_AIZFallingLog`, `loc_2B5D4` (period `word_2B566`), `loc_2B6A0`, `loc_2B6BC`, `loc_2B6D8`, `loc_2B70C`, `loc_2B72C`.

- **Spawner.** Invisible. On each frame where `(Level_frame_counter + phase) & mask` is 0 it makes a log and a splash at its place. The phase follows the level clock, not the frame it loaded on. It unloads through `Delete_Sprite_If_Not_In_Range`.
- **Log.** A `SolidObjectTop` that falls 1 px a frame until `y >= Water_level`. It holds there 60 frames, blinking every 4 and still solid while hidden, then deletes with its splash.
- **Splash.** It follows its log, steps every 4 frames and never hides.
- The log also has a trigger deletion, but no layout places one where it applies, so that branch is dead.

### `Obj_AIZSpikedLog` (2E)

**Labels.** `Obj_AIZSpikedLog`, `loc_2B7B4`, `loc_2B7E8`, `loc_2B81A`, `loc_2B864` (idle frames `byte_2B88E`), `loc_2B896`, `loc_2B8CE`, `loc_2B8EE` (spike side `byte_2B918`).

It sits just under act 2's resting water line. `Map_AIZSpikedLog` has 16 rotation frames.

- The log is a `SolidObjectFull`. Its hurt child has `collision_flags $9C` and follows the log at the height `byte_2B918[frame]`. It hurts above the log while the spikes point up, below while they point down, and nothing on the other frames.
- **Bob.** `y = home + (sin($32) >> 5)`. While someone stands on it or a dip runs, `$32` rises 4 a frame to `$40`. Otherwise it falls 4 a frame to 0.
- **Idle.** Every 24 frames it steps to the next `byte_2B88E` frame, a slow rock.
- **Spin.** A stander starts one full turn. It saves the idle step in `$35`, goes back a frame every 4 frames for 16 steps, then puts the idle step back. The spikes pass the top partway through.
- **Water.** When `Water_entered_counter` changes (`Sonic_InWater`, `Sonic_OutWater`), `$34` becomes `$81`. The log dips and spins without the save, so the spin ends on an old `$35`.
- Out of range it deletes the child and clears the respawn bit.

### `Obj_AIZDrawBridge` (32)

**Labels.** `Obj_AIZDrawBridge`, `loc_2B26C`, `sub_2B386`, `loc_2B304`, `loc_2B2E8`, `loc_2B498`, `loc_2B4AE` (waits `byte_2B548`), `loc_2B42A`, `loc_1E6EC`, `loc_2B452`.

- **Init.** `$30` and `$32` keep the placement as the base. The bridge stands `$68` above it at angle `$38 = $C0`, or below at `$40` for f2. The step is `$200` a frame, negated for f1. Two multi-sprite children hold 8 and 4 segments of 16 px, stacked from the base.
- **Raised.** A wall, `SolidObjectFull2`.
- **Lowering**, on `_unkFAA3` (the end boss's `loc_69482`). `sfx_FlipBridge` plays, the solid box turns flat at once, and the angle steps 2 a frame through a quarter turn. `sub_2B386` places segment i at base + i × 16 × (cos, sin). At the end `sfx_FlipBridge` plays again.
- **Collapse**, on `_unkFAA9` (`Obj_CutsceneButton`, `loc_65C04`). `loc_2B498` turns each segment into a piece with its wait from `byte_2B548`, and puts an explosion on the same wait (`loc_1E6EC`). `sfx_BridgeCollapse` plays. The pieces fall with `MoveSprite`. The parent waits 14 frames, gives a stander anim `$1B`, lets him fall, and deletes without clearing its respawn bit.
- Out of range, by the base x, it deletes both children and clears the respawn bit.

The port's lowered deck sits 8 px lower than the original's, because the engine stands Sonic 8 px lower.

---

## 8. Decorations

None of these has collision.

### `Obj_AIZ1Tree` (09)

`loc_1E7B0` with `Map_AIZ1Tree`. A low-priority trunk that high terrain covers. `Sprite_OnScreen_Test` and nothing else.

### `Obj_StillSprite` (2F)

`loc_2B962` (`Sprite_OnScreen_Test`). The subtype is the frame of `Map_StillSprites` and the row of `word_2B968`, which gives the art, priority and size. Angel Island uses the first six: bridge posts, rope ties, a tie top and a waterfall. `AnPal_AIZ2` cycles the waterfall's palette line. The last bridge post has the priority bit, so it draws over high terrain at the end-of-act bridges.

### `Obj_AnimatedStillSprite` (30)

`loc_2BF5A` runs `Animate_Sprite` with `Ani_AnimatedStillSprites`, then `Sprite_OnScreen_Test`. The subtype picks the script and the row of `word_2BF6C`. Angel Island uses the first two, both 4 ticks a frame.

`Animate_Sprite` starts on the frame a row loads, so rows on screen can be out of step, and a reload starts over. The rows use palette line 4, which `AnPal_AIZ2` cycles, and take the water palette below the line.

### `Obj_AIZForegroundPlant` (35)

`Obj_AIZForegroundPlant`, `word_2C242`, `off_2C24E` (`loc_2C26A`, `loc_2C270`, `loc_2C2A6`, `loc_2C2DC`, `loc_2C312`, `loc_2C348`, `loc_2C37A`). Act 1 only.

The frame is `subtype & $F` and the mode `subtype >> 4`. Each frame the plant draws at:
- `x = home + ((home - 160 - Camera_X_pos) >> s)`
- `y = home + ((home - 112 - Camera_Y_pos) >> s)`

The shifts are arithmetic, and the mode picks `s`. Mode 0 stays put. The plant sits at its home when that is at the centre of the screen, and moves past faster than the level otherwise. Its range test uses the home x (`Sprite_OnScreen_Test2`). It has high-priority art and sprite priority 0, so it covers everything, Sonic included.

---

## 9. Engine objects in Angel Island

Monitors, path swappers, springs, spikes, star posts and giant rings are engine kinds. The [zone README](../README.md) covers what a star post restores across the map swap.

**`Obj_HiddenMonitor` (80).** `Obj_HiddenMonitorMain`, `word_8379E`, `loc_83760`, `loc_8374C`, `ObjDat_HiddenMonitor`. The sign's side is `Obj_EndSignFall`, which sets `$38` bit 0, and `Obj_EndSignLanded` (`loc_838FA`), which bounces the sign at -`$200` if a monitor cleared the bit.

- While it waits, the monitor is hidden and can't be touched. `Delete_Sprite_If_Not_In_Range` applies.
- When `Signpost_addr` holds an `Obj_EndSign` whose landed bit is set, the monitor tests the sign against its `word_8379E` box.
- Inside, it clears the sign's bit, so the sign bounces and can land again. It becomes an `Obj_Monitor` that pops up at `y_vel` -`$500` and falls back, with `sfx_BubbleAttack`.
- Outside, it plays `sfx_GroundSlide` and stays inert for good.
- The monitors in Knuckles' Fire Breath arena are too far from Sonic's sign, so they go inert.

---

## 10. Badniks

Points come from the [standard enemy chain](#1-shared-source-machinery), and every defeat frees an animal and a score. No badnik reads water. Some act 2 rows live under it, and only their palette changes.

### `Obj_Bloominator` (8C)

**Labels.** `Obj_Bloominator`, `Bloominator_Index` (`loc_86D8A`, `loc_86DA2`, `loc_86DC6`), `loc_86DAE`, `loc_86DD8`, `loc_86DFC`, `ObjDat_Bloominator`, `ObjDat3_86E1E`, `ChildObjDat_86E2A`, `byte_86E42`. The shot is `loc_86D4A` and `loc_86D5E`, shared with the coconut.

- It ignores its subtype and never looks for the player. It waits, runs the firing animation `byte_86E42`, which fires twice, and waits again. The first wait is 32 frames and later ones 121. The wait only counts frames it is on screen.
- **Shot** (`loc_86DD8`). `sfx_Projectile` plays and a spike ball leaves from 16 px above, at `x_vel` `$100` and `y_vel` -`$500`, under `MoveSprite` gravity. `$39` counts the balls that spawned, and an odd count negates the x speed. So the first ball of each cycle goes left and the second right.
- The ball hurts, ignores terrain and can be bounced by a shield (`shield_reaction` bit 3). It deletes through `Sprite_CheckDeleteTouchXY` and outlives its parent.
- The body uses `Sprite_CheckDeleteTouch`. A reload starts over with the first wait.

### `Obj_Rhinobot` (8D)

**Labels.** `Obj_Rhinobot`, `Rhinobot_Index` (`loc_86E7E`, `loc_86EC4`, `loc_86EEA`, `loc_86EEE`), `loc_86F40`, `loc_86F58`, `loc_86F74`, `loc_86F92`, `loc_86FCE`, `loc_86FE8`, `sub_86FF8`, `loc_8701C`, `loc_87084`, `sub_870A4`, `sub_870CA`, `ObjSlot_Rhinobot`, `DPLCPtr_AIZRhinobot`. The dust is `loc_86EFC`, `off_86F22`, `loc_86F2C`, `ObjSlot_87110`, `ChildObjDat_87122`, `ChildObjDat_8712A`, `byte_8713A` and `byte_8714A`.

- **Slots.** `SetUp_ObjAttributesSlotted` allows two at once. A third erases itself without clearing its respawn bit. No three placements ever share one load window at rest, so the limit probably never shows.
- **State.** `$38` bit 3 means facing right, bit 2 accelerating toward +x and bit 1 that the skid dust has spawned. `$40` is the acceleration, `$3E` the speed cap (`$300` either way) and `$34` the next turn step. `loc_86F40` reverses the acceleration. `loc_86F58` flips the facing and clears bit 1.
- **Patrol** (routine 2). Each frame it first looks for the nearest player in front, within `$60` in x and `$20` in y (`sub_870A4`). If one is there, the wind-up starts and the frame ends. Otherwise it checks the floor, adds `$40` to `x_vel`, moves with `MoveSprite2` and runs `$34` at speed 0 or at the cap (`sub_86FF8`). Then it picks its frame and skid dust (`loc_8701C`). On flat ground it covers 144 px and comes back.
- **Floor** (`sub_870CA`). `ObjCheckFloorDist2` probes 4 px ahead and `$10` down. A distance `d` in -1 <= d < `$C` snaps it to the floor. Anything else turns it around at once.
- **Frames.** Accelerating forward shows frame 0 above speed `$80`, else 1. Skidding shows 1 above `$280`, then 2. The first frame 2 of a skid plays `sfx_Blast` and spawns the skid dust.
- **Ledge quirk.** A ledge met while accelerating leaves `$40` pointing backward after the turn. It takes one tiny backward step with an extra `sfx_Blast` and dust, turns back, and the ledge then turns it again cleanly.
- **Charge.** `loc_86F92` winds up for 33 frames with `sfx_Blast` and the charge dust. `loc_86FCE` then runs forward at `$400` with the same floor check. A ledge or wall (`loc_86FE8`) sends it back to the patrol, turned around.
- **Dust** (`loc_86EFC`). It follows the body behind the nose, plays its script and deletes at the end or with its parent. It exists only on the act 1 map. When `Current_zone_and_act` is act 2 it deletes on its first frame, and the burnt map counts as act 2.
- `Sprite_CheckDeleteTouchSlotted` frees the slot and the respawn bit off screen. A kill keeps the bit set.

### `Obj_MonkeyDude` (8E)

**Labels.** `Obj_MonkeyDude`, `MonkeyDude_Index` (`loc_87172`, `loc_871BC` to `loc_85652`, `loc_871DA`), `loc_871C2`, `loc_87204`, `loc_87218`, `ObjDat_MonkeyDude`, `byte_876B4`, `byte_876B8`.
- Arm: `loc_87248`, `loc_8724E`, `word_87666`, `ChildObjDat_87680`, `ChildObjDat_87686`.
- Shoulder: `loc_872CC`, `off_872E2` (`loc_872EE`, `loc_8732A`, `loc_87382`, `loc_873B4`, `loc_873EA`, `loc_87330`), `loc_87316`, `loc_8731C`, `loc_87370`, `loc_87374`, `loc_873A6`, `loc_873D8`, `loc_8740E`, `sub_87500`, `sub_87524`, `sub_87540`, `sub_87638`.
- Links and hand: `loc_8741C`, `off_87432`, `loc_8744C`, `off_87462`, `sub_875B4`, `loc_8760A`, `sub_87518`, `loc_8754C`, `sub_8756A`, `sub_87592`, `MoveSprite_CircularSimple`.
- Coconut: `ChildObjDat_8769C`, `ObjDat3_87674`.

**Body.** Only the body can be hit. `subtype >> 2` is the number of climb steps. It idles for 60 frames (`loc_85652`), then climbs (`loc_871DA`) in 8 px steps, one each time the climb animation changes to the right frame. The first descent is one step. After that it goes up three and down three, idling between (`loc_87218` ends each climb). The body never looks for the player.

**Arm.** `CreateChild4_LinkListRepeated` makes five linked children, each with the previous one as `parent3`: the shoulder, three links and the hand, which holds the coconut. None of them can be touched. The shoulder follows the body (`sub_87500`) and owns the swing angle `$3C`. Every `$3A` frames each link copies its `parent3`'s angle, and it sits 8 px along it (`MoveSprite_CircularSimple`; angle 0 points down and `$40` right). So the swing runs down the arm with a delay.

| shoulder routine | label | behavior (unflipped, mirrored for f1) |
| --- | --- | --- |
| 0 raise | `loc_872EE` | The angle steps back 4 a frame until the arm is up, holds, and picks a random sway (`loc_8731C`). |
| 2 watch | `loc_8732A` | `sub_87524`: a player in front within `$80` in x starts the wind-up (`loc_87374`, bit 1). There is no y test. Otherwise it sways. |
| sway | `loc_87330` | The angle moves 1 a frame and turns back at the ends of `[$80, $DF]`. When its wait ends, `sub_87638` draws `Random_Number`: bit 0 of the high word gives the direction and `word & $3C` the next wait. |
| 4 wind-up | `loc_87382` | 4 a frame, down to `$40`. Then routine 6 and bit 2. |
| 6 throw | `loc_873B4` | 8 a frame, up to `$A0`. Then routine 8, and bit 1 clears. |
| 8 follow-through | `loc_873EA` | 2 a frame back to `$80`. Then routine `$A` with a new random sway. |
| `$A` | `loc_87330` | Sways for good, with no player test. |

**Link delays.** When a link sees its parent's bit 1 it sets its own and halves `$3A` (`sub_8756A`), so the throw runs down the arm faster. When the parent's bit clears it doubles `$3A` again (`sub_87592`), but it keeps its own bit. Only the first link ever sees a clear, so the later links keep their halved delays for life.

**Coconut** (`sub_875B4`). The hand throws once in the monkey's life, when the shoulder's bit 2 is set and link 2's angle reaches `$7C` (below `$84` for f1). `loc_8760A` empties the hand, plays `sfx_MissileThrow` and spawns the coconut at the hand at `x_vel` -`$200`, `y_vel` -`$400`, with x negated for f1. It flies under `MoveSprite_LightGravity`, ignores terrain, can be bounced by a shield and deletes through `Sprite_CheckDeleteTouchXY`. The throw frame depends on the phase of the link counters, so the port models every row of the arm each frame.

The body uses `Sprite_CheckDeleteTouch`. A dead body removes the shoulder, then each link as it sees its parent go. A reload brings the coconut back.

### `Obj_CaterKillerJr` (8F)

**Labels.** `Obj_CaterKillerJr`, `CaterKillerJr_Index` (`loc_876EC`, `loc_87728`, `loc_87758`, `loc_8777A`), `loc_87702`, `loc_87738`, `Swing_UpAndDown`, `Swing_UpAndDown_Count`, `ObjDat_CaterKillerJr`, `ChildObjDat_87898`.
- Segments: `loc_8778C`, `off_877A2`, `loc_877AC`, `off_877C6`, `byte_877D2`, `loc_877D8`, `loc_877E0`, `loc_8783E`, `loc_87854`.
- Puffs: `ChildObjDat_878A0`, `loc_8780A`, `loc_8782C`, `word_87892`, `byte_878A8`.
- Scatter: `loc_849D8`, `Set_IndexedVelocity`, `Obj_VelocityIndex`, `Obj_FlickerMove`.

Six segments follow the head: four that use the Caterkiller's own art and two tail pieces that use the Monkey Dude's arm ball. All draw over high terrain.

- **Head path.** `loc_87702` starts a small bob at `y_vel` ±`$80` (`Swing_UpAndDown_Count`). After four reversals comes a big dip at ±`$100`, whose reversal negates `x_vel` and flips the head. A big rise follows, whose reversal goes back to the bob. `x_vel` starts at -`$100` whatever the flip, so the first leg always goes left. The whole path, out and back, repeats every 504 frames.
- **Segments.** Each segment waits at the spawn point for its own time from `byte_877D2`, drawn and harmful. Then `loc_877E0` gives it the head's speed and enters the head's own `loc_87702`. So every segment traces the same path a little later and turns on its own frame.
- **Puffs.** The three torso segments (`loc_8783E`) count `Obj_Wait` only on frames that run `MoveSprite2`. Each expiry spawns a puff (`loc_8780A`), which follows its segment through a short script and can't be touched.
- **Defeat.** Only the head can be destroyed. Segments hurt even a rolling player. An invincible player passes through without destroying them, and a shield absorbs one hit.
- **Scatter.** On the frame a segment sees the head's `status` bit 7, `loc_849D8` clears its touch and launches it by its `Obj_VelocityIndex` entry under `MoveSprite`. It flickers every other frame and deletes outside the `Sprite_CheckDeleteTouchXY` bounds. The bit is set when the head is destroyed, and also when it is deleted off screen (`loc_85088`). Segments run after the head, so a kill that touches the head and a segment in one frame never hurts.
- The head uses `Sprite_CheckDeleteTouch`. Segments have no range test of their own. It plays no sound of its own.

---

## 11. Opening and act 1 story

**Labels.** `Level`, `LevelLoadBlock`, `Get_LevelSizeStart`, `loc_1BE46`, `SpawnLevelMainSprites`, `CheckLevelForWater`, `AIZ1_BackgroundInit`, `Obj_AIZPlaneIntro`, `AIZPlaneIntro_Index`, `sub_679B8`, `sub_67A08`, `loc_67996`, `loc_67712`, `loc_67900`, `Obj_CutsceneKnuckles`, `CutsceneKnux_AIZ1`, `loc_61F60`, `loc_62056`, `loc_61F22`, `AIZ1_Resize`, `word_1C60A`, `AIZ1BGE_Intro`, `AIZ1BGE_Normal`, `Obj_AIZMinibossCutscene`, `AIZ1_AIZ2_Transition`, `AIZ1BGE_FireTransition`, `AIZ1BGE_Finish`, `Obj_AIZTransitionFloor`, `Adjust_AIZ2Layout`, `AIZ2_SonicResize1`, `AIZ2_SonicResize2`, `Obj_AIZMiniboss`, `Obj_AIZMiniboss_Flame`, `loc_68F62`, `loc_68FB6`, `Obj_EndSignControlDoSign`, `AfterBoss_AIZ2`, `Change_Act2Sizes`, `Save_Level_Data`, `Load_Starpost_Settings`, `Player_Boundary_CheckBottom`.

The exact ticks, speeds, screen places and camera locks of these scenes are private inputs. The port's own timing and state are in the README under [Opening](../README.md#opening) and [Resize, fire and map swap](../README.md#fire-and-map-swap).

### Level entry

| case | `Last_star_post_hit` | load | card and HUD | music |
| --- | --- | --- | --- | --- |
| fresh act 1 | 0 | act 1 with the intro palette and tiles | no card, HUD hidden | `mus_AIZ1` |
| act 1 checkpoint | set, saved act 1 | the main level, no intro | "ACT 1" | `mus_AIZ1` |
| burnt-map checkpoint | set, saved act 2 | act 2 with `PalID_AIZFire` | the digit from `Apparent_act` | `mus_AIZ2`, but `mus_AIZ1` when `Last_star_post_hit` is 3 |
| direct act 2, or after the results | 0 | act 2 | "ACT 2" | `mus_AIZ2` |

`AIZ1_BackgroundInit` starts the intro ocean below camera x `$1300`, and the normal background otherwise. Water is on in both acts for Sonic.

### `Obj_AIZPlaneIntro` (the Tornado flight)

A screen-space sprite draws Sonic while the real `Player_1` sits invisible with `object_control $53`. Each frame `sub_67A08` adds the object's `$40` speed to `Events_fg_1`, the ocean scroll, while that is negative. After that it adds it to `Player_1`'s x, and the camera follows `Player_1`.

In order:
1. Sonic's sprite flies in, in his standing pose. The plane (`Map_AIZIntroPlane`) and its parts spawn, and he bobs with `Swing_Setup1`.
2. He jumps off, flickering through the `byte_67A84` frames, falls to the lower part of the screen and slides left.
3. `loc_67996` turns him into Super Sonic. `sub_679B8` runs his flight frames and `PalCycle_SuperSonic`.
4. He crosses the screen to the right with waves behind him, holds off its edge, and comes back while the plane leaves to the left (`loc_67800`).
5. The last routines wait on `Player_1`'s x instead of a timer. They spawn `Obj_CutsceneKnuckles`, raise the sprite and trigger the knockout.

**Knockout** (`loc_67712`). `AnPal_AIZ1`'s line 4 cycle pauses. `Player_1` becomes visible in the hurt routine, airborne, set directly with no ring check, death or invulnerability. Controls lock and Super fades out. `Pal_AIZIntroEmeralds` loads over line 4. Seven emeralds (`loc_67900`, `Map_AIZIntroEmeralds`) fly up at different x speeds under `MoveSprite` and land on the floor. Each one deletes when Knuckles passes it moving its way: the even ones as he runs right, the odd ones as he runs left. The intro object deletes itself, which is what Knuckles watches for.

### `CutsceneKnux_AIZ1` (the ambush)

1. He spawns with a rock child, `cmd_FadeOut` and then `mus_Knuckles`.
2. At the knockout he jumps. The rock breaks at the `word_2A8B0` speeds and `Pal_CutsceneKnux` loads into line 2.
3. He lands, stands for 128 frames, and runs left and then right at `$600`, taking the emeralds.
4. He laughs (`loc_62056`) and runs off to the right while `Obj_Song_Fade_ToLevelMusic` brings back `mus_AIZ1`.
5. Once he is off screen he deletes, and the release runs.

`anim_frame` isn't reset when the run starts, so its first cycle can briefly show a jump frame.

**Release** (`loc_61F22`). The palette cycle resumes and controls unlock. `AfterBoss_AIZ1` restores `Pal_AIZ`. An ordinary "ACT 1" card runs while Sonic can move, the HUD turns on and the clock starts at 0:00.

`AIZ1_Resize` handles the camera bounds, the art changes and the forced checkpoint. `word_1C60A` (`Resize_MaxYFromX`) gives act 1's max Y by camera x.

### `Obj_AIZMinibossCutscene` (90, the Fire Breath encounter)

On load it sets `Boss_flag` and a `collision_property` of `$60`, so its 96 hits never run out. It doesn't draw until its descent. When the camera reaches the locked screen:

1. The camera locks. Six background craft fly over, `Pal_AIZMiniboss` loads and the music fades.
2. The jet, which hurts, the nozzle and three arms spawn. `mus_Miniboss` starts and the body descends.
3. It hovers with `Swing_Setup1` while the arms open and launch their bombs in turn. The bombs are harmless here. One kind rises off the top with `sfx_Projectile` and falls back with `sfx_MissileThrow`. The other lands and explodes with `sfx_MissileExplode`.
4. `Obj_BossExplosionSpecial` sets off explosions around it, and it flies off to the right. As it leaves it sets `Events_fg_5`, which starts the fire.
5. After a wait it clears `Boss_flag`, runs `Restore_LevelMusic` and deletes itself.

Sonic is free the whole time. The body takes hits, with the flash and `sfx_BossHit`.

### The fire and the map swap

1. `AIZ1_AIZ2_Transition` turns part of line 4 into the flame colours and sets the background's start height and target.
2. `AIZ1BGE_FireTransition` eases the flame wall up. The wall wobbles in x by `(counter += 6) & $60`, and its columns wave by `AIZ_FlameVScroll`. Then `AIZ1_FireRise` accelerates it by `$280` a frame, up to 10 px a frame. A dead player stops the rise.
3. At background y `$190` the act 2 data queues, and `Obj_AIZTransitionFloor` spans the locked screen. Plane B isn't redrawn again until step 5.
4. `AIZ1BGE_Finish` sets `Current_zone_and_act` to act 2 and leaves `Apparent_zone_and_act` on act 1. The level reloads with `PalID_AIZFire` and `Adjust_AIZ2Layout`, and players and camera move by a fixed offset (`actShift` in the [manifest](../manifest.json)). Nothing is saved, and the timer, rings, HUD, card and music don't change.
5. The floor deletes itself on the next frame. `AIZ2BGE_FireRedraw` redraws plane A. `AIZ2BGE_WaitFire` keeps the rise going until a background y in the right part of its 128 px cycle, where it re-bases, and `Draw_TileRow` writes act 2's rows below.
6. At background y `$310` line 4 changes to `Pal_AIZFire`'s, the right camera bound opens and `AIZ2_Deform` takes over.

### `Obj_AIZMiniboss` (the six-hit Fire Breath)

`AIZ2_SonicResize1` skips the fight when `Apparent_zone_and_act` is already act 2. Otherwise `AIZ2_SonicResize2` spawns it. The burnt map's first star post is the only checkpoint between the swap and the fight.

- **Start.** `collision_property` is 6. Once the camera locks, the music fades, then `mus_Miniboss` starts, the jet, nozzle and three idle arms spawn, and the body descends.
- **Cycle.** It hovers, fires the flame burst and swings. Then it rises 96 px, crosses the arena at 1 px a frame with the swing, flips its facing partway, and comes back down 96 px to hover and burst again. The next pass goes the other way. The first one goes left.
- **Flame burst** (`loc_68AFE`). `sfx_FlamethrowerQuiet` and four `Obj_AIZMiniboss_Flame` children ahead of the body, mirrored with it. They start one after another. Each shows a flame, then a boss explosion (`byte_69164`). The last one also sends a flame along the ground (`loc_68994`). A fire shield turns them (`shield_reaction` bit 4).
- **No bombs for Sonic.** The arms launch only with `$38` bit 1, which `loc_68ADE` sets only for Knuckles.
- **Hits** (`loc_68F62`). Each hit starts a 32-frame counter and plays `sfx_BossHit` once. Four line 2 colours alternate while it runs, and collision returns at 0.
- **Defeat** (`loc_68FB6`). `Wait_FadeToLevelMusic`, a run of explosions, the clock stops and 1,000 points. The music fades back, `Obj_EndSignControl` takes over, the boss stops drawing and four pieces of debris fall. No Robotnik escape object exists.

### Sign, results and the shown act 2

1. `Boss_flag` clears. `Obj_EndSign` drops at the boss's x from above the camera with `sfx_Signpost`, and `AfterBoss_AIZ2` loads `Pal_AIZFire` into line 2. The sign can reveal the arena's [hidden monitors](#9-engine-objects-in-angel-island).
2. The results show act 1 and play `mus_GotThroughAct`. Nothing is saved.
3. When they end (`loc_2DD06`), `Apparent_act` becomes 1, which is act 2, and `Last_star_post_hit` becomes 0. An in-level "ACT 2" card clears the timer and rings and plays `mus_AIZ2`. Control returns with no reload.
4. `Change_Act2Sizes` eases the bounds toward act 2's sizes. The left bound stays at the arena.

### Checkpoints and the death line

A death restarts `Level`. With `Last_star_post_hit` set, it reloads the saved zone, act and apparent act. `Load_Starpost_Settings` then gives 0 rings and the saved timer, floored to the second.

| death after | map | shown act | music | what runs again |
| --- | --- | --- | --- | --- |
| the opening, before the forced checkpoint | act 1 intro | 1 | `mus_AIZ1` | the opening |
| the forced checkpoint | act 1 | 1 | `mus_AIZ1` | nothing; the clock is 0:00 |
| the act 1 star post | act 1 | 1 | `mus_AIZ1` | nothing |
| the encounter, the fire, the swap, or the burnt map before its star post | green act 1, at the last act 1 checkpoint | 1 | `mus_AIZ1` | the encounter and the fire |
| the burnt map's star post, the fight, the sign or the results | act 2, no fire | 1 | `mus_AIZ1` | the fight |
| the end of the results | act 2 | 2 | `mus_AIZ2` | nothing; `AIZ2_SonicResize1` skips the fight and the clock is 0:00 |

`Player_Boundary_CheckBottom` kills below `Camera_max_Y_pos + $E0`, so the line follows every bound the resize routines write. The port keeps the level through a respawn instead ([Adaptations](../README.md#adaptations), Respawn keeps the level).

---

## 12. Act 2 events

`AIZ2_Resize` moves the camera bounds and starts each scene from the camera's x. Its routines are in the README under [Resize, fire and map swap](../README.md#fire-and-map-swap) and [Act 2's end](../README.md#act-2-end). `AIZ2_SonicResize4` waits until no Kos module is pending. Every act 2 star post sits before the bombership, so a death after the last one replays it.

### Water event

`DynamicWaterHeight_AIZ2` runs each frame while `Water_flag` is set and Sonic isn't dying. The mean level moves toward its target by `Water_speed`.

1. With the camera short of x `$2440`, a lowered target goes back up at `Water_speed` 2. The speed never returns to 1.
2. From `$2440` on, byte 0 of `Level_trigger_array` sets itself once the camera reaches x `$2850`. The buttons can set it earlier.
3. When the byte is set and the target isn't lowered yet, three things happen. If the camera is short of `$2900`, the screen shakes until `Obj_6E6E` stops it 180 frames later. A column of foreground chunks becomes empty. The target drops to `$618`.
4. Going back past the start and returning repeats all three.
5. The trigger walls delete while the byte is set.

Act 2 never calls `Do_ShakeSound`, so the shake is silent. `ShakeScreen_Setup` writes 0 while Sonic dies. A restart clears `Level_trigger_array` and restores the star post's mean level.

**Per-scanline palette** (`HInt3`, `WaterTransition_AIZ2`). `H_int_counter = Water_level - Camera_Y_pos` uses the unshaken camera, so the water line ignores the shake. When the screen is partly under water, VBlank loads the dry palette and the H-int writes `Water_palette` over it, 3 colours a scanline for 19 lines. Each line's first colour and the last three of line 4 stay dry. Near the bottom of the screen fewer batches fit, so the change is cut short. When the screen is fully under water, VBlank loads the whole water palette, so those last three turn wet too. `AnPal_AIZ2`, `Pal_AIZBoss` and the battleship, small-boss and end-boss palettes only write the normal palette.

### Bombership (`Obj_AIZBattleship`)

Some routines and data are in `s3.asm`: `AIZ2_Deform`, `AIZ2_ApplyDeform`, `AIZBattleShip_BobbingMotion`, `AIZBattleship_BombScript`, `AIZBombExplodeDat`, `AIZMakeTreeScript`, `Pal_AIZBossSmall` and the ship's mappings.

1. **Loop.** `AIZ2SE_Normal` sets `Scroll_lock`, and `AIZ2_DoShipLoop` then moves the camera 4 px a frame. At the loop point it sets `Level_repeat_offset` to `$200` and moves the camera and players back by that much. Each player is held between the screen's left edge and its middle, and an edge that pushes him sets his `ground_vel` to `$400`.
2. **Start.** After the redraw, `Obj_AIZBattleship` spawns and clears `Water_flag`. That ends the water, its H-int and its physics, though the frozen line stays for the background. `HInt7` splits the screen at line `$40`.
3. **Ship camera.** `_unkEE98` is the ship's x, 16.16, and falls by a fixed step each frame. `_unkEE9C` is its y: the base plus `AIZBattleShip_BobbingMotion[(EE98 >> 2) & $F]`, until the ship rises off the top. The lines above the split show the ship's part of the layout at that camera, and the lines below show the normal foreground. `sfx_LargeShip` plays every 16 frames.
4. **Bombs.** `AIZBattleship_BombScript` spaces them. Each one lowers from the ship, waits, plays `sfx_MissileThrow` and falls with `y_vel += $2000`, 16.16. At `ObjCheckFloorDist <= -8` it starts a 16-frame shake, plays `sfx_MissileExplode` and spawns eight `Obj_AIZBombExplosion` from `AIZBombExplodeDat`. One of the two explosion animations hurts early on. The other never does.
5. **Loop offset.** Explosions and loose rings subtract `Level_repeat_offset` each frame, so they stay with the screen.
6. **Small boss.** When the ship has passed it becomes `Obj_AIZ2BossSmall`, which uses `Pal_AIZBossSmall` and `sfx_RobotnikSiren`. `Obj_AIZ2MakeTree` spawns the background trees. Both the boss and the trees are screen-space objects. The loop point moves further right. Past screen x `$240` the small boss clears `Scroll_lock`, opens the right bound and deletes.
7. **Propellers.** `Obj_BattleshipPropeller` (`Ani_AIZShipPropeller`) deletes once `Events_routine_fg` is `$C`.

### `Obj_AIZEndBoss` (92)

`AIZBossSonicDat` holds the camera trigger and the arena's origin. `$38` bits: 6 hidden, 3 arms out, 1 attacking, 7 first cycle done, 4 defeated. `collision_property` is 8.

- **Arrival** (`Obj_AIZEndBossWait`). At the trigger the camera locks, the music fades, `Boss_flag` sets, `_unkFAA2` and `_unkFAA3` clear and `Pal_AIZEndBoss` loads. Then `mus_EndBoss` starts.
- **Cycle.** It emerges with `sfx_WaterfallSplash` and a hidden flicker (`byte_69D98`), and swings with the art priority bit set and its touch on. It attacks, stays open to hits for 64 frames, and splashes back down. With the priority bit clear it moves behind the waterfall to a random other spot of `word_69AC8`, always in 128 frames.
- **First cycle only.** The attack sets `_unkFAA2` partway through (`loc_693DC`), which burns the [fire log bridge](#obj_aizcollapsinglogbridge-2c). The first move also slides the arena: both camera bounds move 2 px a frame (`loc_69456`).
- **Attack.** The arms open, and each nozzle aims through `byte_69B0E`, the second one later than the first. Each fires a flame that a fire shield turns. The flame drops a fireball with `sfx_Projectile`, which either rolls along the floor or falls straight down and leaves a trail.
- **Hits.** Each one flashes line 2 for 32 frames with `sfx_BossHit`. The touch comes back only on frame 0.
- **Defeat.** `Wait_FadeToLevelMusic`, 1,000 points, the clock stops and explosions run. The arms flicker off. Then `_unkFAA3` lowers the [drawbridge](#obj_aizdrawbridge-32), the ship rises and six pieces of debris fall. Last, `Boss_flag` clears and the flying `Obj_EggCapsule` spawns.

### Egg capsule, Knuckles and the fall

- **Capsule** (`Obj_EggCapsule` with `render_flags` bit 1). It comes in from above the screen with its button under it and two propellers. It sweeps across the view at 1 px a frame and eases to a set height with a swing. Sonic opens it by moving up into the button's `word_867C2` box. Out come five pieces, nine flying animals that home on him, and boss explosions. Once he is alive and on the ground, `Set_PlayerEndingPose` and `Obj_LevelResults` run. These results save the game. The capsule stays, swinging.
- **Walk.** Controls lock, the right bound eases out and Sonic walks right to a stop, then looks up. `Obj_CutsceneKnuckles` subtype 4 runs `CutsceneKnux_AIZ2` with high-priority art, so Knuckles draws over the waterfall. `mus_Knuckles` plays. He waits, walks left at 2 px a frame, laughs (`byte_666B9`), hops with one bounce, and then laughs for good.
- **`Obj_CutsceneButton` (83).** Knuckles presses it as his hop comes down. That sets `_unkFAA9`, gives Sonic his input back and eases the lower bound down.
- **Collapse.** The lowered [drawbridge](#obj_aizdrawbridge-32) breaks into pieces and explosions with `sfx_BridgeCollapse`.
- **Fall** (`loc_695A8`). Once Sonic falls past the arena's floor, `StartNewLevel($100)` loads Hydrocity act 1. Score, lives and emeralds carry over. Rings and the timer reset.

---

## 13. Deformation and palettes

The band tops are in the tables named here. `intake/intake_world.py` reads them and holds a closed form for most bands' rates. The rest come from a private table.

**Act 1** (`AIZ1_Deform`, `AIZ1_ApplyDeformWater`, bands `AIZ1_DeformArray`). The background's y is `Camera_Y_pos_copy asr 1`. Each band's x is a fraction of camera x - `$1300`. The six cloud bands at the top also add 6 down to 1 times an accumulator that gains `$2000` a frame, so the top band drifts fastest. One band gives every line its own rate. The upper rows draw once and repeat every 512 px, and the rows below show the real layout. Below the water line the background adds `AIZ1_WaterBGDeformDelta`, indexed by `((frame >> 2) + row) & 63`, and the foreground adds `AIZ1_WaterFGDeformDelta`, indexed by `((frame >> 1) + row) & 63`.

**Intro** (`AIZ1_IntroDeform`). The background's y is the camera's own. Its x source is the camera's x, or `Events_fg_1` while that is negative, halved to `h`. From `h >= $580` every band moves at `h`. Before that, the upper rows do, and each four-line band k below them moves a 32nd faster than the one above it: `$580 + (h - $580) × (1 + (k + 1) / 32)`. There is no water deformation.

**Fire** (`AIZTrans_WavyFlame`, `AIZ1_FireRise`, in `s3.asm`). A flat scroll with the `(counter & $60)` wobble. Each 16 px column k shifts in y by `AIZ_FlameVScroll[((frame >> 2) + 2(k + 1)) & 15]`.

**Act 2** (`AIZ2_Deform`, `AIZ2_ApplyDeform`, in `s3.asm`). The background's y is `((camera y - shake) asr 1) + shake`, plus `Events_bg+$16`, which the ship's area sets. With E = `Events_fg_1`, which stays continuous across the ship loop (`Adjust_BGDuringLoop`), `AIZ2_BGDeformMake` gives rate group g the x `floor(E / 2 + g × 3E / 64)`. `AIZ2_BGDeformArray` assigns the groups to bands. Above the water the background adds `AIZ2_ALZ_BGDeformDelta` and the foreground `AIZ2_SOZ1_LRZ3_FGDeformDelta`, the heat haze. Below it both acts use the same ripples.

`AnPal_AIZ1` and `AnPal_AIZ2` cycle on their own clocks, apart from the tile animation. The port's rendering of all this is in the README under [Presentation](../README.md#presentation) and [Adaptations](../README.md#adaptations).

---

## 14. Sounds

`world/audio.py` maps each cue to its rip, and the README's [Audio](../README.md#audio) section covers how the port loads them.

| source symbol | played by |
| --- | --- |
| `sfx_Roll` | the auto-spin's roll start |
| `sfx_Blast` | the Rhinobot's charge and skid |
| `sfx_Grab` | a vine capture |
| `sfx_WaterfallSplash` | the disappearing floor, and the end boss as it emerges and dives |
| `sfx_GlideLand` | a flipping bridge step |
| `sfx_Projectile` | the Bloominator, the Fire Breath encounter's rising bombs and the end boss's fireballs |
| `sfx_MissileThrow` | the Monkey Dude's coconut, and falling bombs from the Fire Breath encounter and the bombership |
| `sfx_MissileExplode` | a landed bomb |
| `sfx_Explode` | boss explosions |
| `sfx_FlamethrowerQuiet` | the Fire Breath's flame burst |
| `sfx_FlipBridge` | the drawbridge, as it starts to turn and as it stops |
| `sfx_BridgeCollapse` | the drawbridge breaking up |
| `sfx_Collapse` | collapsing platforms, rocks, cork floors and log bridges |
| `sfx_Switch` | a button |
| `sfx_BossHit` | a hit on a boss |
| `sfx_Signpost` | the end sign |
| `sfx_GroundSlide` | a hidden monitor that the sign misses |
| `sfx_BubbleAttack` | a hidden monitor that the sign reveals |
| `sfx_LargeShip` | the bombership |
| `sfx_RobotnikSiren` | the small boss after it |
