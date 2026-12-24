# Hydrocity polish assets

How Hydrocity's extra poses and the player effects around them were chosen, timed and placed. Sources and rippers are listed in [CREDITS.md](../../../CREDITS.md#character-art-effects-sounds-and-voices). What each pose looks like in play is in [engine/README.md](../../../engine/README.md#player-and-water-presentation), and the water edge is in [the zone README](../README.md#water-presentation). Routine labels are `sonic3k.asm` labels, as in [the object notes](OBJECTS.md).

The art, crop boxes, pivots and per-file records are private inputs. The crop boxes live under `reference/regeneration/`, and the finished records are in `polish-assets.json` and `assets/player-catalog.json`.

## Rebuilding them

These steps need the private originals and FFmpeg:

1. `uv run tools/media/prepare-player-assets.py` writes the shared Sonic poses, effects and Unleashed sounds. The sounds only come out identical where they were first cut, because FFmpeg's float filters differ between machines. After an art change elsewhere, pass `--art-only`, which keeps the sound records and writes no audio.
2. `uv run zones/hydrocity/intake/prepare-polish-assets.py` writes Hydrocity's own poses and water surface. It reads the shared catalog, so it runs second. `--refresh-records` rewrites its records and the spinning-column poses, and leaves the other art alone.

[Asset preparation](../../../tools/README.md#asset-preparation) lists the other intake tools.

## Sonic's Hydrocity poses

The poses are native Advance 3 frames, chosen because they match what Sonic 3 shows at the same spot. The sheet names no animations and has no timing table, so the timings are this project's own.

| Pose | Used by | Timing | Placement |
| --- | --- | --- | --- |
| `conveyor` | ceiling conveyors | 6 ticks a pose | hands on the belt |
| `bar` | breakable bars | 2 ticks a pose, after the original's pole grip (`AniSonic11`) | hand on the pole across, feet for height, so he is not drawn through the floor |
| `fan` | every fan and geyser, and a boss's whirlpool | 8 ticks a pose | body centred on the player |
| `current` | horizontal currents | 5 ticks a pose | body centred on the player |
| `column` | spinning columns | 6 ticks a pose | one shared axis and foot baseline |

Three more sets stay in the intake but are not drawn:

- `hand`, because the hand launcher shows Sonic upright in his run frames, as Sonic 3 does (`loc_30D4E`).
- `geyser` and `fanSpin`, because every geyser and fan holds the `fan` pose (`UNUSED_POSES` in [`world/presentation.py`](../world/presentation.py)).

`column` is the one custom set. Its ten poses are pixel edits made from the Advance 3 sheet, with new front and quarter views, so they are not frames from the original game. They play the same way whichever way he faces.

## Shared standing poses

`tools/media/prepare-player-assets.py` cuts these for every zone.

- **Feet.** The breath loop, duck and look-up poses share the sheet's baseline, and their leading toes line up on its 36-pixel grid. The pivot is on that baseline, 11 pixels behind the toe, where the ordinary idle frame has its feet. Changing between these poses never moves them.
- **Spin-dash rev.** The balls share one floor. The pivot puts the tallest ball's centre 10.5 pixels up, and at the 1.0625 player scale that lands within 0.2 pixels of the player's centre.
- **Long idle.** Sonic sits and reclines once at 8 ticks a pose. The thought-bubble poses then repeat at 24 ticks each.

## Knuckles

The cutscene uses six roles from the Advance 3 Knuckles sheet: walk, stand, turn, jump, land and punch. They face left on the sheet and are mirrored for right. Each keeps its bottom-centre anchor through the crop. Five ticks a pose is an estimate, since this sheet has no timing table either. The folded-arm stand is the exception: it holds with his eyes open, then blinks.

## Water edge

The surface is cut from `Levels/HCZ/Nemesis Art/Wave Splash.nem` and `Levels/HCZ/Misc Object Data/Map - Wave Splash.asm`. In the original (`Obj_HCZWaveSplash`), the moving poses have gaps that fill on alternate ticks, and the poses shown while paused have none. The port animates the paused poses at the original ten ticks each, which keeps the water line unbroken and easy to read.

The dry palette colours the art above the line and the wet palette the art below it. The art uses palette line 0. The opening palette changes only line 3, so the surface needs no second version.

## Original effects

The dust, shields, sparks and stars are Sonic 3 art from `General/Sprites/Dash Dust` and `General/Sprites/Shields`, in the dry palette.

- **Shields** follow the order and timing in their own animation files. The fire dash and the bubble bounce reuse shield frames, timed to fit this game's moves.
- **Dust** plays at two ticks a pose and is mirrored for left.
- **Lightning sparks** are four particles that live for 20 ticks. Each starts at 2 pixels a tick across and 2 up or down, and is blank every third tick. They keep going from where they started, however long the shield jump lasts.
- **Invincibility** is four stars orbiting Sonic, at two ticks a pose. The original's trail through his past positions is not recreated.

## Generated effects

[`engine/presentation/raster.py`](../../../engine/presentation/raster.py) draws these from code, with no Unleashed or Advance pixels.

| Function | Effect |
| --- | --- |
| `jump_highlight` | the rim around the jump ball |
| `homing_reticle`, `homing_trail` | the lock-on ring and the beam: pixel art at stage resolution, with dithered fades |
| `homing_impact`, `homing_spark` | the shock ring and the sparkles: smooth art at twice the stage resolution |
| `boost_ring` | three rings that leave Sonic's heels a few ticks apart and drift back at different speeds, so they open into a cone |
| `speed_line_stamps` | speed lines, shown at 12 pixels a tick or more and during any boost |

The speed lines fade in over 8 ticks and out over 12. The lighter Scratch art leaves out the sparkles.

## Sounds and voice

- **Move sounds** are trimmed to their attack and lowered 4 dB to sit with the Sonic 3 effects. The boost roar and jet keep their full level. The jet keeps only the loop marked in the rip's notes, and repeats while the boost holds.
- **Footsteps** have five takes each for concrete, metal plate and water, played in order. A step plays as each foot lands in the walk, jog and run cycles: water while he runs on the surface, metal on an object, concrete on the ground. Under water there are none. The water takes are quieter in the rip, so they are not lowered, and their long splash tail is cut.
- **Voice clips** are only numbered in the rip. They were transcribed with Whisper on the local machine and named by what Sonic says, then raised 5 dB through a limiter.
- **When he speaks** is set in `_voice_sprite` in [`engine/presentation/audio.py`](../../../engine/presentation/audio.py). He speaks at the start of an act, on every other jump, on a boost, on a defeated enemy or boss, when hurt and on death. A third defeat, each within 2 seconds of the last, has its own line. The results line follows the rank. Jump, boost and cheer lines wait for a short cooldown, while hurt and death lines always play. Hydrocity adds one line, for when the current lets go of him in Act 2 (`_voice_extras` in [`world/audio.py`](../world/audio.py)).
