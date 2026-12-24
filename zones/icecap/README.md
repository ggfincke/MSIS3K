# IceCap Zone

## Navigation

| Task | Start here |
| --- | --- |
| Follow the zone setup | [Build entry](index.py) · [Zone settings](manifest.json) · [Game loop](game.py) |
| Act 1 | [Snowboard](events/intro.py) · [Map swap](events/triggers.py) · [Miniboss](bosses/miniboss.py) · [Replay](tapes/act1-boss-upper.json) |
| Act 2 | [Boss arena](bosses/arenas.py) · [Boss art](bosses/encounter_visuals.py) · [Snow pile and exit](events/end.py) · [Replay](tapes/act2-boss.json) |
| Edit objects | [Object registry](objects/registry.py) · [Object families](objects/) · [Machinery](objects/machinery.py) |
| Edit the level | [Terrain](world/world.py) · [Presentation](world/presentation.py) · [Sound](world/audio.py) · [Media preparation](intake/) |

Each [replay](tapes/) records inputs and expected results. [The gate](tapes/gate.json) selects which ones to compare across builds. Builds and replays need the private inputs the root [README](../../README.md) describes. Run these from the project root.

```sh
npm run build -- --zone icecap
npm run observe -- --zone icecap --tape zones/icecap/tapes/smoke.json
npm run observe -- --zone icecap --tape zones/icecap/tapes/act1-boss-upper.json
npm run observe -- --zone icecap --tape zones/icecap/tapes/act2-boss.json
```

IceCap is the fifth zone in the combined project. Its two acts also build as one standalone TurboWarp project in fixed 60 Hz and display-rate profiles. In the combined game, Carnival Night's cannon starts IceCap with the current run. The standalone Carnival Night exit displays its IceCap entry code.

## Rebuild

Install the [build prerequisites](../../README.md#prerequisites) and restore the prepared zone catalogs, which are private inputs. From the project root, run the builds in sequence.

```sh
node tools/build/build.mjs --zone icecap
node tools/build/build.mjs --zone multi
```

Run `node tools/play/play.mjs --zone icecap` to open the built standalone project, or use `--zone multi` for the combined game. To play another archive, add `--artifact /path/to/the/project.sb3`.

### Regenerate zone media

The disassembly checkout and the other inputs are listed in the [repository credits](../../CREDITS.md#sonic-the-hedgehog-3-zones-six-zone-preview). The copied data the preparation reads is private JSON under `reference/regeneration/`. To check the imported maps and regenerate the art and sound catalogs, run the following commands before building.

```sh
uv run tools/media/decode-level.py --zone icecap --act 1 --check
uv run tools/media/decode-level.py --zone icecap --act 2 --check
uv run tools/media/prepare-assets.py --zone icecap
uv run tools/media/prepare-oneup-assets.py
node tools/media/flac-pins.mjs --check
```

### Reproduce the ROM music

The two act songs (`mus_ICZ1`, 0x0B, and `mus_ICZ2`, 0x0C) are captures of the lock-on sound driver, each cut where the driver loops it. The captures, the catalog that pins their hashes and loop points, and the capture harness are private inputs and not part of this repository.

## World and gameplay

The layout, collision paths, placements, mapped art and palettes come from lock-on zone table index 5. The player, board, machinery and encounters use the MSIS3 movement and object systems. The two music loops come from captures of the lock-on sound driver.

In Act 1 the push deck breaks near the tall cave shelf and uncovers an upward spring. On the lower path, jump left from the raised swing onto the shelf, then use the right-facing spring to reach the next swing. In Act 2 a tension lift clears the spiked ledge on Knuckles’s lower route. The tension lifts are stronger than the source on purpose, so the act can be finished. Any landing throws the rider, usually at 15 pixels a tick or more (17 at the lower cave lift, 14 at the loop entrance), where the source throws at the lift's own speed, about 4.5 to 7, and lets a slow landing settle.

Sonic's board ride uses the source's slope pull (`Player_SlopeResist`), friction (`loc_11306`) and minimum speed of 16 (`loc_39578`). The extra drag in `loc_39554` is left out because it needs a board frame that no slope before the crash shows on the ground. With Sonic riding alone, the port enters the two ramps within 0.03 pixels a tick of the source. Counted from the pickup, the crash comes 7 ticks early: 4 are gained by the last takeoff and 3 on the landing after it. The port limits falling speed to 24 and keeps its forward speed when it lands, while the source falls faster and lands at the minimum.

Act 1 wraps vertically during the descent. Near the end of its map, the game loads Act 2 terrain and shifts the world by −26752 horizontally and −256 vertically. The HUD continues to show Act 1. The six-hit miniboss, sign and results run on the new terrain. The sign saves a restart on the upper or lower path according to the character. Direct Act 2 selection enters with both act numbers set to 2. The eight-hit end encounter opens the capsule. After results, walking into the last snow pile awards the Launch Base code.

The source runs at most four Penguinators at once (`ObjSlot_Penguinator`). That limit is not ported. Shields do not deflect a Star Pointer's thrown spikes as they do in the source.

## Replay evidence

The [Sonic playthrough](tapes/act1-through-launch-base-code.json) starts at the title and reaches the Launch Base code after both acts, both bosses and a checkpoint death. The [direct Act 2 recording](tapes/act2-direct-to-code.json) runs Sonic and Tails through the final snow pile. [Tails's solo recording](tapes/act2-tails-to-code.json) uses flight, springs and rolling attacks. [Knuckles's playthrough](tapes/act1-knuckles-through-launch-base-code.json) follows the teleporter and lower checkpoint through the flooded route and both bosses. All four recordings use keyboard input throughout.

The [standalone continuation recording](tapes/code-from-cnz.json) enters Carnival Night’s earned code at the title and checks the carried lives and score in IceCap Act 1. The [character menu recording](tapes/menu-characters-both-acts.json) starts both acts in all four modes. The other [recordings](tapes/) describe their setups, including seeded arena approaches, attack contacts and machinery positions. The [full combined recording](../multi/tapes/cnz2-title-through-icecap-to-code.json) uses keyboard input from the title through Carnival Night Act 2, both IceCap acts and entry into Launch Base. The [shorter cannon recording](../multi/tapes/cnz2-cannon-into-icz1.json) starts with a seeded boss and capsule approach and checks the handoff into IceCap.
