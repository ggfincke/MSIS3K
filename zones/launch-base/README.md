# Launch Base Zone

## Navigation

| Task | Start here |
| --- | --- |
| Follow the zone setup | [Build entry](index.py) · [Zone settings](manifest.json) · [Game loop](game.py) |
| Act 1 | [Opening](events/launch_intro.py) · [Tower](events/tower_cutscene.py) · [Hammer miniboss](bosses/miniboss.py) · [Replay](tapes/miniboss-sign-tally-handoff.json) |
| Act 2 | [Beam Rocket](bosses/end_boss.py) · [Big Arms](bosses/final_boss.py) · [Endings](events/end.py) · [Replay](tapes/end-boss-cannon.json) |
| Edit objects | [Object registry](objects/registry.py) · [Object families](objects/) · [Carriers](objects/carriers.py) |
| Edit the level | [Terrain](world/world.py) · [Presentation](world/presentation.py) · [Sound](world/audio.py) · [Media preparation](intake/) |

Each [replay](tapes/) records inputs and expected results. [The gate](tapes/gate.json) selects which ones to compare across builds. Run these from the project root on a checkout with the [private inputs](../../README.md#authorized-local-development) restored.

```sh
npm run build -- --zone launch-base
npm run observe -- --zone launch-base --tape zones/launch-base/tapes/act1-smoke.json
npm run observe -- --zone launch-base --tape zones/launch-base/tapes/miniboss-sign-tally-handoff.json
npm run observe -- --zone launch-base --tape zones/launch-base/tapes/end-boss-cannon.json
```

Launch Base is the sixth and final zone in the combined project. IceCap’s last snow pile carries the run into Launch Base Act 1. In the standalone IceCap project, the same exit gives an entry code for the Launch Base title. Both Launch Base acts share one archive in each TurboWarp profile, fixed 60 Hz and display rate. [Launch Base manifest](manifest.json) · [Combined project manifest](../multi/manifest.json).

## Rebuild

Set `SA3_TOOLKIT` to a built agentic-scratch checkout matching `tools/core/toolkit-pin.json` (merged `main` pin `917c579` / equivalent `1081562`) that supports 150,000 items per list in both edit admission and runtime observation. Launch Base stores 138,845 foreground water color runs in one list. Build and certify with the same toolkit checkout.

The six-zone project has 4,397 Stage declarations and uses about 610 MiB of static PNG samples. Its toolkit must honor the project's configured declaration budget and its 2 GiB decoded-image budget for static PNGs.

Install the [build prerequisites](../../README.md#prerequisites) and restore the prepared zone catalogs and tables, which are [private inputs](../../README.md#authorized-local-development). From the project root, build Launch Base on its own or build the combined project.

```sh
node tools/build/build.mjs --zone launch-base
node tools/build/build.mjs --zone multi
```

Run `node tools/play/play.mjs --zone launch-base` to serve the standalone project, or use `--zone multi` for the six-zone game. The play page lets you select either profile. To serve a project file from elsewhere, add `--artifact /path/to/the/project.sb3`.

### Regenerate zone media

The disassembly checkout and the other inputs are listed in the [repository credits](../../CREDITS.md#sonic-the-hedgehog-3-zones-six-zone-preview). The tools also read their original tables from private files under `reference/regeneration/`. To check the imported maps and regenerate the art and sound catalogs, run the following commands before building.

```sh
uv run tools/media/decode-level.py --zone launch-base --act 1 --check
uv run tools/media/decode-level.py --zone launch-base --act 2 --check
uv run tools/media/prepare-assets.py --zone launch-base
uv run tools/media/prepare-oneup-assets.py
node tools/media/flac-pins.mjs --check
```

When object placement or the generated rows change, regenerate the row pin with `uv run --locked --project "$SA3_TOOLKIT" python engine/compose.py --write-pin launch-base` before building.

### Reproduce the ROM music

The private music catalog pins the capture harness, ROM and emulator core. Each of the zone's two songs is captured in a separate process, then the harness's loop cutter splits it into an intro piece and a loop piece. The harness, the recordings and the catalog are not part of this repository.

## World and gameplay

Act 1 is 160 × 24 chunks and Act 2 is 154 × 24, both with the original lock-on placements. Both acts use the layout, collision paths, art and palettes from zone table index 6. Each act plays its own captured music intro and loop. The private music catalog records their source hashes and sample boundaries.

**Act 1.** A fresh start launches the lead character through the ground. In Sonic & Tails mode, both characters rise together. Tube and cup elevators, grapples, alarms and rolling drums appear along the routes through the construction site. The upper arena has one hammer miniboss. The lower arena has two, and the floor gives way after both are defeated. Once the sign lands and the results take control, the game shifts both players and the camera 14,848 pixels left onto the Act 2 map. The HUD keeps Act 1 through the tally, then shows Act 2.

**Act 2.** The water starts at native Y=1630. Knuckles has his own start and can change the water level at pipe plugs. Sonic, Sonic & Tails and solo Tails take the cannon and Eggmobile route to Beam Rocket. After the results, the Death Egg breaks apart. Knuckles reaches Beam Rocket on the upper route, fights Big Arms, opens the flying capsule from below and glides out after the results. Both endings lead to the clear screen and its eight-character Mushroom Hill code. Launch Base is the last entry in the combined manifest.

## Replay coverage

The two smoke tapes use keyboard input from the title. One follows the ground launch and the opening stretch of Act 1, and the other selects Act 2 directly. The machinery and arena tapes also include seeded setups, such as the post-defeat controller that drops the sign before the Act 1 tally. Those recordings check specific transitions. An uninterrupted playthrough of either ending requires its own evidence. [Act 1 smoke](tapes/act1-smoke.json) · [Act 2 smoke](tapes/act2-smoke.json) · [Miniboss sign and tally](tapes/miniboss-sign-tally-handoff.json).

To check the fixed-rate archive against a tape’s expected values, run `node tools/replay/observe.mjs --zone launch-base --tape zones/launch-base/tapes/act1-smoke.json --expect on`. The zone gate lists its selected tapes and cost windows. Structural certification checks the archive round trip. Gameplay and display-rate timing use separate replay checks. [Launch Base gate](tapes/gate.json) · [Verification tools](../../tools/README.md#the-gate).
