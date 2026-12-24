# Hydrocity physics

Sonic's movement, attacks, water rules, hurt arc and collision are engine code, documented in [engine/README.md](../../../engine/README.md#player-physics). This page covers what Hydrocity adds. [The object notes](OBJECTS.md) describe the machinery itself, and explain the routine labels used here.

## Who moves Sonic

One procedure moves Sonic on each tick. Hydrocity adds these carriers to [the engine's table](../../../engine/README.md#who-moves-sonic):

| Mode | Procedure | Owner | Runs when |
| --- | --- | --- | --- |
| Machinery carrier | `s3k_controlled_tick` | [`objects/machinery.py`](../objects/machinery.py) | `obj_controlled`: a geyser, bar, hand launcher, conveyor, spinning column, water current, twisting loop or the Act 2 exit geyser holds Sonic |
| Boss carrier | `hcz_boss_player_tick` (Act 1), `hcz_boss2_player_tick` (Act 2) | [`bosses/big_shaker.py`](../bosses/big_shaker.py), [`bosses/screw_mobile.py`](../bosses/screw_mobile.py) | `obj_boss_controlled`: the Big Shaker's whirlpool or the Screw Mobile's column holds Sonic |
| Transition carrier | `s3k_transition_player` | `engine/game.py`, with the motion from [`game.py`](../game.py) `_transition_player` | `s3k_transition_lock` above 0: Sonic stands locked through the Act 1 results, then the current carries him down into Act 2 |

Hydrocity's own contact responses also write his position, speed or grounding, beside the engine's. The main ones are:

- **The bosses:** `hcz_boss_motion` and `hcz_boss_release` in Act 1, and `hcz_boss2_motion`, `hcz_boss2_contacts` and `hcz_boss2_release` in Act 2.
- **The arenas:** `hcz_boss_arena_tick` clamps him to Big Shaker's arena, and `hcz_boss2_arena_tick` applies `Player_LevelBound` while the Screw Mobile holds the camera.
- **The wall chase:** `hcz_wall_chase_tick` pushes him out of the wall's right face, and kills him if the push leaves his centre in solid ground ([Wall chase](OBJECTS.md#wall-chase)).

## Two water lines in Act 1

Act 1's first area has water for physics only, because `Handle_Onscreen_Water_Height` skips the underwater palette there. The port keeps two values for this:

- `s3k_water_y` is the real line. Movement, the `water_surface` list and the objects' water rules read it.
- `s3k_water_visual_y` is the drawn line. The surface strip, the wet terrain, background and object art, and the water-run spray read it. In the first area it sits far below the level, so nothing draws as wet.

[Water levels](../README.md#water-levels) gives the rule that brings the drawn line in, and [the code notes](NOTES.md#water) the levels.

`s3k_water_shifted` is 1 on a tick when the real line moved. After the player's update on that tick, the game clears `water_splash_ticks`, so no splash is drawn at the old line. The splash sound still plays, as it does in Sonic 3.

## Opening palette

Act 1 opens in a lighter palette (`s3k_intro_palette`), which follows the native camera as `HCZ1_Resize` does. Once the camera has gone far and deep enough, `s3k_intro_done` latches it off for the act. Sonic 3 runs that routine again after every level reload, so a start, a restart and a respawn all clear both values and work them out again from the new camera. Dying before the first checkpoint therefore brings the light palette back. Every checkpoint is past the opening, so a respawn at one does not.

## Water slides

Act 2's slides are ordinary ground movement with one extra step. `hcz_slide_tick` ([`world/physics.py`](../world/physics.py) `slide`, from `sub_717C`) runs after ground contact in each movement substep, through the `substep` hook of the player physics.

- It applies on collision plane B, to a grounded Sonic whose centre is over one of the slide chunks.
- Ground speed is pushed toward -8 by 0.25 a tick, split across the substeps.
- He faces his travel, steering is held off, and friction is skipped, as the original's infinite inertia does. He is not forced into a roll, and he can still jump or boost.
- Leaving the slide holds steering off for 5 more ticks on the ground (`move_lock`).

## Twisting loops

A ride (`hcz_twist`) places Sonic from the tube's current stage on each tick, with no tile collision, as `object_control` does in the original. Path switches and the water state still update.

- His ground speed lives in `hcz_twist_speed`. `vx` and `vy` hold the original's `x_vel` and `y_vel` at angle `$28`, so the camera leads the right way.
- The bottom exit grounds him on the `$28` slope, and the next ground contact settles him on the real tile.
- Climbing back out of the top lets him go in the air at angle `$70`, with his climbing speed handed back to `ground_speed`. The mouths test `ground_speed`, as the original tests `ground_vel`, which lasts through the air. So a Sonic thrown out of the top still counts as climbing, and the mouth does not take him straight back.
- The mouths use the original's windows, measured from Sonic's centre. The port's 11-pixel body puts a grounded centre 8 pixels lower than the original's 19-pixel standing radius does. A run that the original would catch at the bottom edge of a top mouth can pass under it here.
