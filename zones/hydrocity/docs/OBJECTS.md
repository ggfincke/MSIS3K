# Hydrocity objects

How Hydrocity's objects behave and where they differ from the original game. [The zone README](../README.md) has the overview, the tapes and the draw policy. [The code notes](NOTES.md) cover the Turbo Spiker, the Mega Chopper, the draw passes and the geyser exit in detail. The object table, the object window and the shared kinds are engine code, documented in [engine/README.md](../../../engine/README.md#objects).

Placements, sprite mappings, boxes, paths and animation scripts are private inputs. The code reads them through `engine/core/tables.py` and the decoded layouts, so this page describes the rules and leaves those tables out.

Routine labels here are `sonic3k.asm` labels from the [Sonic Retro disassembly](https://github.com/sonicretro/skdisasm), and RAM names come from its `sonic3k.constants.asm`. Comments in the code often name the same routine by its `s3.asm` label instead. Where the port keeps Sonic 3's own version and Sonic 3 & Knuckles differs, the text says so.

A tick is one 60 Hz step. Speeds written with `$` are the original's, where `$100` is one pixel a tick.

## Where things are

| File | What it holds |
| --- | --- |
| [`objects/registry.py`](../objects/registry.py) | the zone's kinds, their motion and contacts, the wall chase and the draw policy |
| [`objects/machinery.py`](../objects/machinery.py) | the water currents and the twisting-loop ride |
| [`bosses/big_shaker.py`](../bosses/big_shaker.py), [`bosses/screw_mobile.py`](../bosses/screw_mobile.py) | the two bosses, the egg capsule and the geyser exit |
| [`game.py`](../game.py) | the Knuckles cutscene script, the arena camera and the act switch |

## Badniks

- **Blastoid** (`Obj_Blastoid`). A Sonic within `$80` pixels across starts a volley (`loc_87952`). The volley runs to its end whatever he does (`loc_87976`), and `loc_879A0` re-arms it on the next tick, so staying in range draws one volley after another. It fires as its script steps to the firing frame, and only on screen. The script runs under `Animate_RawMultiDelay`, whose first call steps past the opening entry. Destroying a Blastoid also drops the collapsing bridge linked to its subtype (see [Act 1 machinery](#act-1-machinery)).
- **Buggernaut** (`Obj_Buggernaut`). It hovers for 64 ticks (`loc_87A74`), then chases for 128 (`loc_87A92`), gaining `$10` a tick toward Sonic up to `$200`. Close to the surface it is pushed back up (`sub_87B88`). A chase tick spent off screen does nothing, its timer included. Its child trails it. Once the parent is gone, `loc_87B24` sends the child away from Sonic at `$200`, and it stays gone once it leaves the view. In the original the child can adopt another Buggernaut (`sub_87B56`); here it does not.
- **Turbo Spiker** (`Obj_TurboSpiker`). Its states and its shell are in [the code notes](NOTES.md#_turbo_spiker_motion). It follows the main path's floor, so Sonic's own path and blocks that are solid only from the side never lift it. Homing skips one that is still hidden. The debris of its emergence and its flame are not recreated as separate effects.
- **Mega Chopper** (`Obj_MegaChopper`). See [the code notes](NOTES.md#_mega_chopper_motion).
- **Pointdexter** (`Obj_Poindexter`). It waits off screen, then swims toward Sonic at `$40` (`loc_88298`) and turns each time its timer runs out (`loc_882E6`, `loc_8830E`). `Swing_UpAndDown` bobs it about 2 pixels either way over 126 ticks. Its inflation (`AniRaw_Poindexter`) counts from the tick it came on screen. The inflated pose hurts even an attacking Sonic.
- **Jawz** (`Obj_Jawz`), Act 2 only. It waits until it is on screen, then swims straight at 2 pixels a tick toward the side Sonic was on. If it touches a Sonic who is not attacking, it hurts him and bursts (`loc_878E8`), so it is gone either way.

## Act 1 machinery

**Buttons** (`Obj_Button`) are solid boxes. Standing on the top latches the pressed frame and the effect, and walking into the side only stops Sonic. The opening button lifts the water rush's block, starts the rush and turns on the opening current. The later button starts the two switched fans.

**Moving platforms** (`Obj_FloatingPlatform`) travel 64 or 128 pixels on `Oscillating_table`, and the X flip inverts the phase. A falling Sonic can also land on a platform that is dropping faster than he is. The rising platform is simplified: it climbs a pixel a tick while he stands on it and holds where it stops, so not every crush timing matches. Platforms and collapsing bridges draw on palette line 2, as the original sets them, so the light opening palette leaves them unchanged.

**Collapsing bridges** (`Obj_CollapsingBridge`) fall 30 ticks after Sonic stands on them. A bridge whose subtype has bit 7 set ignores him (`loc_20AF6`). It falls 8 ticks after the Blastoid on it, the one with the same subtype number, is destroyed. The port reads that Blastoid's row where the original reads `Level_trigger_array`. A respawn brings the bridge and its Blastoid back, as the original's level reload does. A bridge falls in one piece here; the original drops each piece after its own delay.

**Fans.**

- A periodic fan coasts for 121 ticks and runs for 181 on its own count (`loc_3066C`). Here the count only runs while the fan is near Sonic.
- Some fans sit on a solid yellow crate. The crate and the rotor slide together at 8 pixels a tick.
- The airflow ignores a hurt Sonic (`loc_3077E`), so he falls and lands instead of hovering with his controls locked.
- The lift is an upward speed between 1.2 and 6 pixels a tick, set by how deep he is in the airflow. The original moves him directly and clears his vertical speed.
- The original clears `double_jump_flag` on every lifted tick. Here the Z action comes back once for each new family of fans, meaning fans at one height within 48 pixels of each other. Sonic can home from one stack to the next, but hovering over one family gives him one dash.

**Hand launchers** (`Obj_HCZHandLauncher`).

1. The hand hides 80 pixels below its placement. While Sonic is within 32 pixels across, at any height, it rises 8 pixels a tick until its palm is flush with the floor. Otherwise it sinks back.
2. Standing within 8 pixels of its centre catches him (`loc_30D4E`). The closed hand holds him for 19 ticks, lifts him 24 pixels, holds him for 60 more and sinks.
3. At floor level it throws him along the ground at 16 pixels a tick (`sub_30C7C`). This sets ground speed and is not a jump.
4. Until the hand starts sinking, a fresh Z jumps clear at 8 across and 4 up (`sub_30CF8`). Landing back on the palm during the 60-tick hold catches him again for the same throw (`loc_30C06`).

A Z release before the hand reaches the top sends it back to idle, which differs from the original. Each hand ignores him for 10 ticks after it lets go. The throw also starts a steering assist, because the port's slope gravity is stronger than Sonic 3's ([Collision planes and objects](../../../engine/README.md#collision-planes-and-objects)). The disc on the hand (`loc_30DEC`) draws only while the hand is up.

**Ceiling conveyors** (`Obj_HCZConveyorBelt`) are invisible, as in the original. Each belt has an upper rail that carries right and a lower rail, 42 pixels below, that carries left, both at 2 pixels a tick. Each rail reaches 8 pixels past the belt at the end where its ride starts. The hang point is 20 pixels below a rail.

- `loc_3132E` catches a Sonic who is not rising and is up to 16 pixels under the hang point.
- `loc_313D6` catches a Sonic lifted by a fan 4 to 20 pixels over the rail, and puts him straight at the hang point.
- Left and Right nudge him a pixel a tick. Reaching either end drops him with no speed, and a hit lets go without changing the knockback.
- The jump off and each rail's cooldown are in [the engine README](../../../engine/README.md#player-and-water-presentation). With those numbers, a wet jump from the lower rail reaches the upper rail at its peak, and a dry one reaches it on the way down. A jump from the upper rail drops him onto the lower one.

**Conveyor spikes** (`Obj_HCZConveryorSpike`, the original's spelling) loop around each belt, 24 pixels from the middle of the gap between its rails. They move at 2 pixels a tick along each side and take 32 ticks for the half circle at each end. An unflipped spike starts on top moving right, and a flipped one runs half a loop behind it.

**Bars** (`Obj_HCZBreakableBar`) catch a Sonic whose centre is more than 20 and at most 36 pixels to the right of the pole. Every Act 1 bar stands in a current that flows right, so that side is always downstream. The window is 16 pixels wide and a current moves him at most 8 pixels a tick, so he cannot skip it. He is then pinned 20 pixels downstream, facing the pole. The catch uses up the Z press, so it cannot also release him. A fresh Z, or the timeout in the bar's subtype, breaks the bar with no speed, and the current takes him again. A broken bar comes back once the object window reloads it (`loc_1EBAA`). The two opening bars stay gone, because a broken one keeps the opening current on.

**Water rush** (`Obj_HCZWaterRush`). A solid block walls off the opening corridor (`loc_2FEB2`) until the opening button is pressed or one of the opening bars breaks. The block then rises 16 pixels a tick and leaves 64 pixels up (`loc_2FEBE`). The rush steps right 32 pixels at a time, with one step up on the way, and does no harm. The original waits on trigger zero of `Level_trigger_array`; the port tests the button and the bars directly. Both stay open across a respawn.

**Geysers** (`Obj_HCZWaterWall`) carry Sonic up for 56 ticks at 8 pixels and 40 at 10, then throw him up at 12. A respawn re-arms them.

**Bubblers** make a bubble every 90 ticks at a phase set by their position, where the original spaces them with `Random_Number`.

## Water currents

[`objects/machinery.py`](../objects/machinery.py) runs both acts' currents from the original's tables, `HCZ1_WaterTunLocs` and `HCZ2_WaterTunLocs`. Each record is a box, a velocity, the axis Sonic can steer on, and the large fan that must be open.

**Steering.** As in `HCZ_WaterTunnels`, a level current takes Up and Down, and a rising one takes Left and Right, one pixel a tick each.

**Speed.** The port applies each table velocity twice. The original does the same in effect: `LevelLoop` runs `Process_Sprites` first, where `Sonic_MdAir` moves Sonic by the velocity stored on the last tick, and then `HCZ_WaterTunnels` stores the table velocity and also adds it to his position. Doubling it once keeps the original pace without a second owner for his movement. The one-pixel steering is not doubled.

**Collision.** The ride moves in steps of at most 4 pixels. Each step runs the path switches, body collision and the water test. Ground support and ceiling attachment stay off.

**Large fans** (`Obj_HCZLargeFan`). Walking past the fan's placement drops it 64 pixels into the duct over eight ticks (`loc_3097E`). Its current starts only when it is fully out. On entry the port centres Sonic at rotor height, once, because his 11-pixel body is smaller than the original's and would skim the floor. After that the table alone steers the route. Act 2's two currents share its single large fan.

**Leaving.** A current that lets go in open air leaves Sonic curled, with the table's own velocity, which is half the ride's pace. If a bar catches him, that is not an exit.

`obj_tunnel` is the number of the current carrying him, with Act 2's numbered after Act 1's. `obj_controlled` says that some machinery owns his movement. `obj_tunnel_entries` and `obj_tunnel_ticks` count rides for observers. A respawn closes the fans and drops any ride.

## Big Shaker

[`bosses/big_shaker.py`](../bosses/big_shaker.py) follows the original's phases and rocket twist table (`Obj_HCZMiniboss`). Each cycle takes the next of eight fixed dive patterns, a number of floor sweeps starting from one side, and then runs the propeller.

- It takes six hits, with 32 ticks between them.
- A touch on the body while it can be hit is the only touch on that tick, so a rocket or the engine cannot hurt Sonic right after his hit lands. `Touch_Process` also stops at the first object in its list.
- It is no homing target while a rocket fires.
- The whirlpool spawns its thirty bubbles as one batch, with no sound. They flicker in for 32 ticks, circle the propeller, then flicker out for 32. Their starting offsets are worked out from each bubble's slot and the boss's cycle, inside the original's random ranges. A defeat or a reset clears them at once.
- At the defeat the rockets fall away at once, drawn every other frame (`Obj_FlickerMove`). The body stays through 64 ticks of explosions, then goes as its debris is thrown and the act clear starts.

## Act 2 objects

Act 2 also uses the Act 1 kinds.

**Eggman monitors** break like any other monitor, then hurt Sonic with the monitor as the source of the hit (`Monitor_Give_Eggman`).

**Breakable walls** (`Obj_BreakableWall`). The README lists [the attacks that break them](../README.md#act-2). An airborne roll at the same speed also works with a fire shield. The wall breaks inside the movement step, before the solid response, so Sonic keeps his speed, as the original restores his saved `x_vel`. Eight pieces of the next mapping frame scatter under `$70` gravity (`BreakObjectToPieces`), and which velocity table they use depends on the side he came from (`word_2199A`, `word_219BA`). The wider subtype 2 wall breaks only for Knuckles (`loc_21818`), so it stays whole for Sonic. Broken walls stay broken across a respawn.

**Doors** (`Obj_Door`) open while Sonic is within 32 pixels of their rest height and up to 512 pixels in front of them. An X flip swaps the side. Once open, a door also counts him up to 24 pixels behind it. The slide itself is a [shared engine kind](../../../engine/README.md#integration).

**Snake blocks** (`Obj_HCZSnakeBlocks`) move in groups of five around a 128-pixel square. Each block steps an angle by 1 a tick, clamps it to `$80..$FF` and sits at a quarter of its cosine along one side. That gives a 128-tick hold and a 128-tick glide on every side. When the angle wraps, the block moves on to the next side, clockwise unless bit 7 of the subtype reverses it. The rest of the subtype is the starting angle, and the flips pick the starting side.

**Spinning columns** (`Obj_HCZSpinningColumn`) change frame every 8 ticks. By subtype they stand still, sweep 112 pixels either side at a pixel a tick, or bob. Standing on one hands Sonic to the column (`sub_32784`): his angle around it advances 2 of 256 units a tick. A fresh Z jumps him straight up, curled, at 6.5 pixels a tick. Two things are adapted. His distance from the column's centre shrinks a pixel a tick, so he winds in to its axis. The bob uses `64 - 64cos` of the stage clock, which stays within 4 pixels of the original oscillator.

**Hurt and kill blocks** are invisible solids sized by subtype, `(high nybble + 1) * 16` by `(low nybble + 1) * 16` pixels. Each acts through one face: the top, both sides when X-flipped, or the bottom when Y-flipped. `Obj_InvisibleHurtBlockHorizontal` hurts (`sub_24280`). `Obj_InvisibleHurtBlockVertical` kills, even an invulnerable Sonic (`sub_1F734`). Most guard pits and crush spots. Act 1's horizontal ones keep a simple touch box.

**Tension bridges** (`Obj_TensionBridge`) have eight 16-pixel logs. The sag eases in while Sonic stands on the bridge and out again when he leaves. The log under him sets how far every other log bends (`BridgeBendData`, `byte_38E2A`). The bridge's own row sits at the bend under him, so the shared landing and carry code works on it unchanged. The `$88` bridge collapses when the Knuckles cutscene presses its button: 14 ticks later Sonic drops, and each log falls after its own delay (`byte_38A78`).

**Water drops** (`Obj_WaterDrop`) fall every `subtype * 4 + 1` ticks while their spot is on screen. A drop forms for 20 ticks, falls, and splashes on the floor or on Sonic. It is harmless.

**Twisting loops** (`Obj_HCZTwistingLoop`) are invisible mouths, a top one and a bottom one for each tube.

- A top mouth (`loc_39102`) takes a Sonic whose centre is within 8 pixels across and less than 48 below, moving the mouth's way.
- A bottom mouth (`loc_39198`) takes him within 16 pixels across and up to 16 above, moving left up the slope.
- During the ride his ground speed gains `(sin * $50) >> 8` a tick up to `$1800`, or a quarter of that gain while he is climbing. Each 96 pixels of depth picks the next stage of the tube, which is either a helix (`-40 * sin`) or a slope.

[The physics notes](PHYSICS.md#twisting-loops) cover how he leaves one.

Snake blocks, spinning columns, waterfall splashes, water drops and conveyor spikes all run on the stage clock from their original starting phase. The original restarts them whenever they load.

## Wall chase

[The README](../README.md#act-2) gives the wall's speeds and where the chase starts and ends. `hcz_wall_chase_tick` runs after the player moves and before object contacts.

- **State.** `s3k_wall_mode` is 1 while the background is in wall mode. A load or respawn at the start of the act turns it on (`HCZ2_BackgroundInit`), and `HCZ2_Resize` ends it once the camera has passed the chase. `s3k_wall_offset` is the original's signed `Events_bg` offset, and the wall's position follows from it (`HCZ2_WallMove`).
- **Contact.** One added row, `wall-chase`, carries the wall as a solid box while the original would set `Background_collision_flag`. Its right face pushes Sonic right (`CheckLeftWallDist`).
- **Shake.** The wall holds the constant `ScreenShakeArray2` shake while it moves, and ends on a 14-tick `ScreenShakeArray` shake and the crash. The shake moves only the drawn camera (`HCZ2_ScreenEvent`), and the SCREEN SHAKE option turns it off.
- **Crush.** The original has no crush rule for this wall. It relies on a general check on Sonic's centre (`sub_F846`) and on the kill blocks beside each step. Here, a push that leaves his centre inside solid foreground kills him, with `s3k_death_cause` set to `crush`.
- **Drawing.** `Hydrocity Background 2` stamps the wall in a `wall_render` pass of its own, in two halves cut at the water line, each with its dry or wet palette.

## Knuckles cutscene

The script is the `knuckles_hcz2` table in [`game.py`](../game.py), which `engine/objects/cutscene_knuckles.py` runs as `s3k_cutscene_tick`. It follows `CutsceneKnux_HCZ2`. `s3k_cutscene` holds the state, from 0 (idle) to 9 (done). States run last to first, so a state entered on one tick starts on the next, as a routine change does in the original.

1. **Arm.** When the camera enters the `word_62150` box, the right bound is capped (`loc_6215E`).
2. **Wait** (`loc_62194`). Until Sonic stands on the bridge, the camera cannot scroll back left or up. His controls are not locked.
3. **Music.** The act track fades, and Knuckles' theme starts 121 ticks later.
4. **Walk.** After 180 ticks he faces left and walks 4 pixels a tick for 32 ticks (`loc_62200`). He stands for 64 (`loc_62216`), turns round and hops (`loc_62232`). His first landing bounces him back, and the second stops him (`loc_620AA`).
5. **Button.** His centre passing within `$18` pixels of the button presses it (`loc_65C04`), which sets `obj_trigger_bridge` and drops the bridge. This happens during the hop. The original has no punch.
6. **Exit** (`loc_62242`). He stays until he is off screen. Then the camera bounds ease back (`Obj_IncLevEndXGradual`, `Obj_DecLevStartYGradual`), and the act track returns after another 121-tick fade.

Adaptations:

- The original's cap keeps Knuckles off its 320-pixel view until he walks. A wider view would show him, so its cap stops the right edge of the view at his left edge. Sonic 3 A.I.R. uses the same idea. The drawn camera takes a moment to ease onto the cap, so he is also not drawn before the walk (`drawnFrom`).
- After he lands he crouches and punches once toward Sonic, in place of the original's laugh.
- The cleanup also releases the left camera bound, which the original leaves frozen.
- The original restarts the level when Sonic dies. Here, a respawn before the button starts the cutscene over. After the button the bridge stays down and Knuckles is gone.

## Screw Mobile

[`bosses/screw_mobile.py`](../bosses/screw_mobile.py) runs `Obj_HCZEndBoss`. Its parts are fixed rows built around the boss's own, in draw order, where the original spawns child objects. It shares Big Shaker's `obj_boss_*` state, its bubble pool and the effect pool, since only one boss is ever live. `hcz_boss2_arena_tick` runs the camera and the bounds, `hcz_boss2_motion` the parts, `hcz_boss2_contacts` the touches, and `hcz_boss2_player_tick` a grabbed Sonic.

1. **Arrival.** The right camera bound closes as the boss loads. Once the camera is in the boss's box the music fades, and the boss waits for three things: its own music, 121 ticks later; the bottom bound, easing 2 pixels a tick to the arena's height; and the left bound, which follows the camera into the arena. `Player_LevelBound` keeps Sonic inside from the load on.
2. **Descent** (`loc_6AF32`, `loc_6AF80`). The boss has eight hit points. It sinks at `$80` for 240 ticks and bobs for 64.
3. **Whirlpool** (`loc_6AFC8`). It sinks for 160 ticks, rises at `$100` for 80 (`loc_6B008`), returns to its saved height and bobs for 256 (`loc_6B01E`). The propeller (`loc_6B1A8`) spins up, runs and winds down, and hurts the whole time. Its spin-up makes a platform at the surface (`loc_6B26E`), which rises a pixel a tick through stages of 16 pixels (`sub_6BC8A`). The whirl column's height and frames follow its stage (`loc_6B3DE`).
4. **Grab.** While the platform is up, the column pulls an underwater Sonic 2 pixels a tick (`sub_6B9AC`) and grabs him when he is close (`sub_6BADA`). He rises 2 pixels a tick into the propeller, swaying toward the centre (`sub_6BA06`). He leaves curled (`sub_6BB02`) once he rises above the column or drifts off its centre, when the platform starts down, or when the boss is beaten. A hit simply lets go of him (`loc_6BAB2`).
5. **Bombing** (`loc_6B03A`). The boss sweeps across, turning after 160 ticks and then every 320. It drops a charge after 192 ticks and then every 96. The ninth call returns it to the whirlpool with its sweep saved.
6. **Depth charges** (`loc_6B5C4`). Three charges ride the boss. The front one slides out and falls, the others move up a slot, and a new one joins at the back. A charge splashes at the surface, sinks, blinks faster and faster on the floor, then explodes (`loc_6B77C`) into a column of five pieces (`sub_6B96C`). For most of its life each piece throws an airborne Sonic up at `$800` (`sub_6BB40`).
7. **Hits.** Any attack costs a hit point. The body then cannot be touched for 32 ticks (`sub_6BBC4`) and flashes on every other one. As with Big Shaker, a touch on the body is the tick's only touch. A respawn resets the boss and gives back the act's camera bounds.
8. **Defeat** (`loc_6BC1C`). The last hit scores 1,000 points, stops the clock, removes the charges, sinks the platform and frees Sonic. Explosions follow Eggman every 3 ticks. After 64 ticks the music fades, he flies up and escapes to the right, and the body, part and propeller fly off. After another 128 the act music returns and the right bound opens on the way to the capsule.

**Sonic 3 or Sonic 3 & Knuckles.** The arrival and the defeat follow Sonic 3. In `sonic3k.asm` the boss sets no bound as it loads, arms on another box (`word_6AE96`), and lets `loc_85CA4` raise the top bound with the camera before locking it. Its defeat waits in `Wait_FadeToLevelMusic`, which brings the level music back by itself, and `loc_6B0E8` then spawns the capsule.

**Adaptations.**

- The shared pool's thirty bubbles stand in for the original's twenty.
- `sfx_FanBig` restarts every 64 ticks in place of `Play_SFX_Continuous`.
- A camera above the arena's height takes it at once. The original slides the bound up from the level's.
- Charges test for the floor only once they are under water, where the arena floor is.
- A propeller spin-up that ends after the last hit makes no platform. In the original it would sink straight away.
- The boss's animation scripts are expanded to one frame a tick at build time (`engine/core/animate.py`).

## Egg capsule

The capsule (`Obj_EggCapsule`, ground form) is a solid with its own button on top. Once the Screw Mobile is beaten, standing on the button presses it 8 pixels and opens the capsule. Five pieces fly off under `$38` gravity (`Obj_VelocityIndex`), eight explosions run 3 ticks apart, and `$40` ticks after the press the act clear starts. Its results wait for Sonic to stand.

This is Sonic 3's capsule. In `sonic3k.asm` the beaten boss spawns it, the button sits `$24` above it instead of `$28` (`ChildObjDat_86B5C`), and a pressed button changes frame instead of moving down (`loc_8672A`). The animals inside are left out.

## Act transition

[The README](../README.md#act-2) describes the switch from Act 1 to Act 2, and [the engine notes](../../../engine/NOTES.md#end_sign) the end sign. Hydrocity's own parts are these.

- **End sign.** It drops at the boss's X. It starts just above this port's taller view, where the original starts it above a 224-line screen. A jumping Sonic can knock it (`EndSign_CheckPlayerHit`), and it turns at walls and at the original screen's edges (`EndSign_CheckWall`).
- **Camera.** The original swaps acts under an identical picture. A wide view centred on the arena would show past Act 2's left map edge, so Act 2 locks the camera at the edge. To avoid a jump, the Act 1 camera pans to the same place while the sign is on its way (`_camera_lock` in [`game.py`](../game.py)). Views narrow enough to need no shift do not pan.
- **Current.** It takes Sonic once he is under water, sways him about the arena's centre and pulls him down 2 pixels a tick. The arena's camera bounds hold until it lets go of him (`loc_6A896`), so he sinks out of view before the camera follows.
- **Bubbles.** The original adds a bubble on each of the current's first 48 ticks (`loc_6A2A0`). The shared 16-slot effect pool takes one every fourth tick, and a fixed byte sequence stands in for `Random_Number`.
- **Clock.** The HUD clock and the time bonus read `s3k_timer_ticks`, which stops when a boss is beaten. `stage_ticks` keeps counting, because every animation and contact stamp runs on it.

## Counters for observers

`obj_enemy_defeats`, `obj_homing_hits`, `obj_fan_ticks`, `obj_conveyor_ticks`, `obj_platform_ticks`, `obj_hand_launches` and `obj_geyser_lifts` only count what happened. Nothing in the simulation depends on them, except that Sonic's voice lines read `obj_enemy_defeats`.
