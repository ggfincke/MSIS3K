# Credits

MSIS3&K (Modern Sonic in Sonic 3 & Knuckles, `https://github.com/ggfincke/MSIS3K`) is a non-commercial fan project. This public source preview covers the current six Sonic 3 zones and twelve acts only (Angel Island, Hydrocity, Marble Garden, Carnival Night, IceCap, and Launch Base); the & Knuckles campaign is not part of this preview.

Sonic the Hedgehog, its characters, and all original game art, music, sound effects, and voices belong to SEGA and Sonic Team (with Sega Technical Institute and Dimps where credited below). This public source repository contains source code, documentation, zone settings, replay inputs with expected results, and lists of private file names. Game art, audio recordings, ROM renders, donor archives, extracted game tables, and playable builds are excluded from this repository and from the MIT license in [LICENSE](LICENSE) (see [NOTICE.md](NOTICE.md)). Listing a source, rip, or tool here is for attribution only and assumes no permission, endorsement, or redistribution rights from any rights holder or author.

## Where the project started

MSIS3&K comes from a line of Scratch and TurboWarp Sonic engines:

1. MrLog's **360 sonic engine test** (2013)
2. piggeh's **Modern Sonic Engine**, a remix of MrLog's engine
3. sfgarrettf's **Sonic Adventure 3 Demo v1.9.5** (2014), built on piggeh's engine
4. The **Sonic Adventure 3** TurboWarp campaign (2026), which combined SA3 with Tolu18944's **Sonic Pyramid Panic**
5. MSIS3&K, split out of that campaign

### MrLog: 360 sonic engine test

[Scratch project 16064469](https://scratch.mit.edu/projects/16064469/), shared December 2013. A remixable Sonic engine with full 360° slope and loop movement, rolling, a tap-to-charge spin dash, and springs. Scratch records it as the remix root of Sonic Adventure 3.

**Used in MSIS3&K:** none of its blocks or assets. It is the engine the rest of this line grew from.

### piggeh: Modern Sonic Engine

[Scratch project 17659288](https://scratch.mit.edu/projects/17659288/), a remix of MrLog's engine. It turned the classic engine into a modern one with a homing attack, air dash, stomp, slide, ground and air boost, and a pause menu.

Sonic Adventure 3's engine is a fork of this one. Scratch lists SA3's direct parent as project 25138980, which is no longer public, so Scratch itself cannot show the link. SA3's control instructions match the Modern Sonic Engine's almost word for word.

**Used in MSIS3&K:** none of its blocks directly. Its move set (boost, air boost, homing attack, air dash, and stomp) is the core of MSIS3&K's Sonic. It reached MSIS3&K through SA3.

### sfgarrettf: Sonic Adventure 3 Demo v1.9.5

[Scratch project 25830327](https://scratch.mit.edu/projects/25830327/), shared September 2014. It built a playable demo on the forked engine and added speed shoes. Its v1.8.2 update also added Sammyelise88's level and backdrop, which MSIS3&K does not use.

**Used in MSIS3&K:** full builds built with private inputs draw the following art from a private donor archive derived from the 2014 original (omitted from this public repository):

- All 152 costumes of the `sonic` sprite: idle, running, falling, stomp, spin, and braking poses, facing both ways. MSIS3&K's Sonic renderer draws them next to the Advance 3 poses listed below, and its boost art is cut from them.
- The boost aura and boost trail (4 costumes in the `boost` sprite).
- The 132-frame boost gauge (`boostgauge`).
- The move design: ground and air boost on a ring-refilled gauge, the homing attack, the short air dash, the stomp, and run animations that change with speed. The SA3 campaign rebuilt these moves in typed code, and MSIS3&K forked that code into `engine/player/physics.py`.

### Tolu18944 and sfgarrettf: Sonic Pyramid Panic

[Scratch project 188852550](https://scratch.mit.edu/projects/188852550/), "Tolu18944's Sonic Pyramid Panic" V2.8. The game is by Tolu18944, and sfgarrettf preserved it as a remix in 2020. Its notes say that all credit goes to Tolu18944. They also say sfgarrettf built the game's scrolling engine ([project 90620945](https://scratch.mit.edu/projects/90620945/)), added the homing attack, boost, and stomp to it, and made the Frosty Endeavor and Tropical Trouble stages. Scratch lists its remix parents (157770082, root 63383840) as no longer public.

**Used in MSIS3&K:** no assets. Pyramid Panic was the second starting point of the SA3 campaign, providing its opening, dialogue, voices, and two of its stages. Full MSIS3&K builds take only the SA3 sprites listed above and the HUD and skid dust art listed below, and no donor archive is included in this repository.

### The Sonic Adventure 3 TurboWarp campaign

The `sonic-adventure-3` project (2026), also by Garrett Fincke, rebuilt both Scratch projects into a four-stage TurboWarp campaign with typed authoring code, and MSIS3&K split out of it.

**Used in MSIS3&K:** the view settings and base player physics in `engine/`, and the original Scratch block DSL, which Agentic Scratch's block builders have since replaced; the toolkit loader and TurboWarp settings transform in `tools/`; and the HUD panel, HUD digits, and skid dust generated for the donor archive (used in private build inputs, not committed here). The gameplay HUD labels, digits, and lives badge come from the compact edition's HUD art, which is also a private build input. Its other content, including Fresh Hill, the Sunset Hill art, and the Pyramid Panic scenes, is not in MSIS3&K builds and is credited in that project.

## Sonic the Hedgehog 3 zones (six-zone preview)

Original Sonic the Hedgehog 3 game art, level data, and audio belong to SEGA, Sonic Team, and Sega Technical Institute. The extracted game tables, sprite rips, sound effects, ROM files, and rendered music tracks are not distributed in this public source repository; they live only in private build inputs. Some individual values from the game, such as coordinates, timings, speeds, object numbers, and water heights, remain in the source, guides and zone manifests.

Across all six current Sonic 3 zones (Angel Island, Hydrocity, Marble Garden, Carnival Night, IceCap, and Launch Base):

- **Level geometry, art, palettes, and behavior reference:** derived from the [Sonic Retro `skdisasm`](https://github.com/sonicretro/skdisasm/tree/044fa46725c71187399e13f5ddb70e11d32dc024) disassembly of Sonic 3 & Knuckles (external reference; not committed in this repository). This covers act layouts, collision paths, tile art, blocks, chunks, palettes, tile and palette animations, background deformation tables, object and ring placements, common sprites (giant rings, monitors, springs, Robotnik ship, egg capsule, end sign, HUD life icons for Sonic, Tails, and Knuckles), zone badniks, minibosses, end bosses, and cutscene sprites.
- **Sound effects:** captured by Mr Lange from [The Sounds Resource](https://sounds.spriters-resource.com/sega_genesis/sonicth3/asset/396157/page-1/) (Sonic Sounds Complete). Selected effects across all six zones and shared/character abilities (including shield pickups and attacks, boss hits and explosions, giant rings, Tails' flight and tired-flight cues, and zone gimmicks) are used in private build inputs.
- **Music:** act themes and shared tracks (Miniboss, End Boss/Robotnik, Invincibility, Knuckles' Theme, Act Complete, 1-Up, Game Over, and Chaos Emerald jingles) are rendered offline in private build inputs from the Sonic 3 & Knuckles lock-on ROM with [Genesis Plus GX](https://github.com/libretro/Genesis-Plus-GX) (libretro core, Nuked YM2612) using the lock-on sound driver so shared tracks match the combined game. Per-track composer attribution remains unverified.
- **Historical music reference:** earlier Sonic 3 music rips by Dark Pulse and Hendricks266 via [Zophar's Domain](https://www.zophar.net/music/sega-mega-drive-genesis/sonic-the-hedgehog-3) were consulted historically. They are not included in this repository and are not used in current builds.

Zone-specific supplementary art used in private build inputs:

- **Angel Island Zone:** uses Sonic Advance 3 Sonic, Super Sonic, and Knuckles poses listed in the character art table below for the opening, Tornado flight, knockout, vines, hollow-tree climb, and Knuckles scenes.
- **Hydrocity Zone:** uses Sonic Advance 3 Sonic and Knuckles poses, Sonic Rush boost effects, Sonic Unleashed sounds and voices, and a custom hand-edited spinning-column twirl derived from the Advance 3 Sonic sheet.
- **Marble Garden Zone:** uses Sonic Advance 3 Sonic and Tails poses for the pulley, carried pose, spinning-top ride, twisting-loop twirl, and Act 2 Tails carry.
- **Carnival Night Zone:** uses Sonic Advance 3 Sonic and Tails poses for the Act 1 carry-in, wire-cage turn, hover-fan rotation, carried hang, and spinning-column twirl.
- **IceCap Zone:** uses Sonic's snowboard poses from the [Sonic Advance 3 Sonic sheet](https://www.spriters-resource.com/game_boy_advance/sonicadv3/asset/7143/) (SEGA / Sonic Team; ripped by Ren "Foxx" Ramos) and the loose red board from the [Sonic Advance special stage sheet](https://www.spriters-resource.com/game_boy_advance/sonicadv/asset/6583/) (SEGA / Sonic Team / Dimps; ripped by AsuharaMoon).
- **Launch Base Zone:** uses a Sonic Advance 3 Sonic pose for the hang, the hand-edited spinning-column twirl for the lift turn, and the twisted-ramp redraws for the rotating drums, along with the Sonic 3 & Knuckles disassembly data, Mr Lange sound effects, and Genesis Plus GX lock-on music renders listed above.

## Character art, effects, sounds, and voices

These third-party rips supplement the Sonic 3 inputs in private builds and are not included in this public source repository. Design notes on how Hydrocity's supplementary animations were adapted are in [Hydrocity polish assets](zones/hydrocity/docs/POLISH-ASSETS.md).

Custom redraws for the twisted-ramp tumble and vine spin, as well as the hand-edited ten-pose spinning-column twirl, derive from the credited Sonic Advance 3 Sonic sheet and Sonic 3 & Knuckles motion and are held with private build inputs rather than in this public repository.

| Source | Credit | Use in full builds |
|---|---|---|
| [Sonic Advance 3: Sonic the Hedgehog](https://www.spriters-resource.com/game_boy_advance/sonicadv3/asset/7143/) | Original sprites: SEGA / Sonic Team. Sheet ripped by Ren "Foxx" Ramos, as credited in its footer. | Overhead hanging and one-handed grip poses, geyser rises, standing idle loop, delayed idle, act-clear raised-thumb gesture, duck and look-up poses, spin-dash rev ball, drop-dash charge, five-pose hurt tumble, front-facing death fall pose, dry-fan turn poses, wet-fan rotation poses, and horizontal-current poses. In Marble Garden: pulley hang, carried pose, spinning-top ride, and twisting-loop twirl. In Angel Island: vine grip, hollow-tree climb, opening flight and landing poses, Tornado stance and spin ball, and knockout tumble. In Carnival Night: wire-cage turn, hover-fan rotation, and carried hang. In IceCap: snowboard poses. In Launch Base: hang. |
| [Sonic Advance 3: Super Sonic and Dr. Eggman](https://www.sonicgalaxy.net/sprites-gba-sa-3/) | Original sprites: SEGA / Sonic Team / Dimps. Ripped by Bonzai, as credited on the sheet ("Ripped by Bonzai, Credit would be nice"). Sonic Galaxy mirror. | Angel Island opening: Super Sonic's horizontal flight and curled recoil when Knuckles knocks him out. |
| [Sonic Advance 3: Tails](https://www.sonicgalaxy.net/sprites-gba-sa-3/) | Original sprites: SEGA / Sonic Team / Dimps. Ripped by Ren "Foxx" Ramos. Sonic Galaxy mirror. | Marble Garden Act 2 and Carnival Night Act 1 Tails carry/flight, and playable Tails poses across TurboWarp builds (idle, walk, run, spin ball and trailing tails, spin-dash rev, crouch, look-up, propeller and tired flight, hurt, death, and victory poses). |
| [Sonic Advance 3: Knuckles (complete sheet)](https://www.sonicgalaxy.net/sprites-gba-sa-3/) | Original sprites: SEGA / Sonic Team. Ripped by Ren "Foxx" Ramos, as credited on the sheet. Sonic Galaxy mirror. | Hydrocity Act 2 and Angel Island Knuckles cutscene poses (walk, folded-arm stand, turn, spin ball, landing crouch, and punch) and playable Knuckles poses. |
| [Sonic Advance: Special Stage](https://www.spriters-resource.com/game_boy_advance/sonicadv/asset/6583/) | Original sprites: SEGA / Sonic Team / Dimps. Ripped by AsuharaMoon. | IceCap opening loose red snowboard. |
| [Sonic Rush: Boost Effects](https://www.spriters-resource.com/ds_dsi/sonicrush/asset/145937/) | Original effects: SEGA / Sonic Team / Dimps. Uploaded by Chor64 ("Ripped using a custom tool"). | Three blue boost poses. |
| [Sonic Unleashed (Xbox 360): Player Sounds](https://sounds.spriters-resource.com/xbox_360/sonicunleashed/asset/427199/) | Original sounds: SEGA / Sonic Team. Ripped by Random Talking Bush (The Sounds Resource). | Modern Sonic's move sounds: jump, homing attack, boost-on roar, boost jet loop, stomp and stomp landing, and walk footsteps on concrete, metal plate, and water. |
| [Sonic Unleashed (Xbox 360): Sonic the Hedgehog voices](https://sounds.spriters-resource.com/xbox_360/sonicunleashed/asset/395240/) | Original voice: Jason Griffith for SEGA / Sonic Team. Ripped by Random Talking Bush with Chaofanatic (The Sounds Resource). | Nineteen English gameplay and results lines (act start, jump grunts, boost shouts, enemy-defeat cheers, defeat streak, hurt and death, beaten boss, Act 2 arrival, and results rank lines). |
| [Sonic Retro `skdisasm`](https://github.com/sonicretro/skdisasm/tree/044fa46725c71187399e13f5ddb70e11d32dc024) | Original game: SEGA / Sonic Team. Preserved by Sonic Retro disassembly contributors. | Original HCZ wave art and timing; original Dash Dust, elemental shields, lightning sparks, and invincibility stars with their mappings, DPLCs, and native palettes; HUD life icons for Sonic, Tails, and Knuckles. |

The jump highlight, homing reticle, beam, impact ring, sparkles, boost cone rings, and speed lines are original procedurally generated art inspired by Sonic Unleashed; they contain no Unleashed or Advance pixels. The drop dash, with faster speeds, and the delayed camera pan when looking up or down follow Sonic Mania (SEGA).

## Format references, runtime, and TurboWarp extensions

- **SonLVL and KensSharp:** Sonic Retro's SonLVL level editor API and FraGag's KensSharp compression library (a C# port of KENS based on flamewing's C++ port design, GNU LGPL-3.0) were consulted as format references for Kosinski, Nemesis, mapping, layout, object, and ring formats. None of their code is included in this repository or run by MSIS3&K.
- **TurboWarp Scaffolding:** [TurboWarp Scaffolding](https://github.com/TurboWarp/scaffolding) (`@turbowarp/scaffolding`, MPL-2.0) powers the local player, HFR web player, and offline HTML export. It is an independent dependency retaining its own copyright and license notices.
- **TurboWarp gallery extensions:** TurboWarp builds use three independent [TurboWarp gallery](https://extensions.turbowarp.org/) extensions:
  - `Gamepad` (`gamepad.js`, id `Gamepad`) by GarboMuffin (`MIT AND MPL-2.0`), incorporating MIT-licensed work from `arpruss.github.io/gamepad.js`.
  - `Local Storage` (`local-storage.js`, id `localstorage`) by infernostars and GarboMuffin (`MIT AND MPL-2.0`).
  - `Clipping & Blending` (`Xeltalliv/clippingblending.js`, id `xeltallivclipblend`) by Vadik1 (`MIT`). The local install keeps the upstream script alongside a one-line flipped-scissor correction (`y = height - y2`) used by local tools and exported players. That patch does not relicense the upstream extension, and bare `.sb3` archives opened in ordinary TurboWarp fetch the unpatched upstream gallery script.
  - Pinned extension scripts are supplied separately from the private asset library, installed into `reference/turbowarp-extensions` by `tools/assets/extensions.py`, and not committed to this public source repository. The standalone Hydrocity Scratch archive uses Scratch's built-in Pen extension only.

## Optional HFR soundtrack

The HFR web player (`web/soundtrack.ts`) can read a local `audioremaster.bin` copy of SpinnRG's remastered soundtrack for [Sonic 3 A.I.R.](https://github.com/Eukaryot/sonic3air). The package is strictly player-supplied locally in the browser. MSIS3&K includes and distributes no soundtrack files, recordings, or Sonic 3 A.I.R. assets, and assumes no permission or affiliation. Missing or undecodable tracks fall back to the campaign score. Menu navigation takes inspiration from Sonic 3 A.I.R., the Tails Assist in `engine/player/assist.py` follows the rules of its hybrid style, and several zone and boss fixes follow its behavior.

## Tools and outside dependencies

All outside tools and dependencies remain separate works under their respective upstream licenses:

- [Agentic Scratch](https://github.com/ggfincke/agentic-scratch) handles project intake, authoring, validation, and runtime observation (separate pinned checkout).
- [TurboWarp](https://turbowarp.org/) is the main Scratch runtime target.
- Runtime, bundling, testing, and optional hosting dependencies include Node.js, Python (`uv`), `esbuild`, `JSZip`, `pako`, Playwright, and Cloudflare Workers / Wrangler templates.
- Private local media preparation uses [Genesis Plus GX](https://github.com/libretro/Genesis-Plus-GX) (libretro core, Nuked YM2612) for offline lock-on ROM music renders, [FLAC](https://xiph.org/flac/) for lossless audio encoding, [FFmpeg](https://ffmpeg.org/) for decoding during media intake, [LAME](https://lame.sourceforge.io/) for site-tier MP3 encoding (`tools/build/build.mjs`), and Whisper (`mlx-community/whisper-base.en-mlx`) for local transcription of unlabeled Unleashed voice clips.

## Provenance records

Detailed per-file hashes, crop rectangles, pivots, ROM-render spans, and asset manifests are stored alongside the private build inputs and are excluded from this public source repository.
